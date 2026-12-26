"""Google Gemini / Nano Banana / Lyria / Omni 全栈模型动态发现与最优分级路由层。

设计铁律：
1) 零硬编码死版本：在有 API Key 时实时探测 `/v1beta/models`（按 `(api_base, key_hash)` 进程内缓存 10 分钟），
   结合语义版本号与家族阶梯动态选出当前官方最高代次模型，未来发布新版本自动顺延升级；
2) 按业务场景精准分级（基于 2026-12 真接口实测与官方定位）：
   - 深度编剧 / 剧本审定 / 跨集连戏圣经 (`script`): Gemini 4 Carbon > Neon > Helium > 3.8 Flash
   - AI 拆镜 / 审稿自动改稿 (`breakdown`): Gemini 4 Neon > Carbon > Helium > 3.8 Flash
   - 在线视觉质检 (`vlm_qc`) 与普通话 ASR 口音校验 (`asr`): Gemini 3.8 Flash（5s 内低延迟且原生支持严格 JSON，避开 transcribe-1 无 JSON mode 400）> Gemini 4 Helium > Flash Latest
   - 图像生成 (`image`): Nano Banana 3 (`gemini-nano-banana-3`) > 3 Pro Image > Nano Banana 2.1 > 3.1 Flash Image
   - 电影原声 (`lyria`): Lyria 4 (`lyria-4`) > Lyria 3.5 > Lyria 3 Pro > Lyria 3 Clip
   - 外置语音合成 (`tts`): Gemini 3.8 Flash TTS (`gemini-3.8-flash-tts`) > 3.8 Flash Lite TTS > 3.1 Flash TTS
   - 原生有声视频 (`omni`): Gemini Omni 1.2 Flash > 1.1 Flash
3) 尊重用户配置：设置项填了显式模型 ID（非空且非 `auto`）时永远排第一位；网络/Key 不可用时安全退回最新已知高代次候选链，永不报错阻塞。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import urllib.request
from typing import Any

# 当在线目录拉取失败或未配 Key 时的默认推荐候选顺序（均为 2026-12 真接口实测可用的最新代次）
DEFAULT_SCRIPT_MODEL = "gemini-4-carbon"
DEFAULT_BREAKDOWN_MODEL = "gemini-4-neon"
DEFAULT_FAST_MODEL = "gemini-3.8-flash"
DEFAULT_VLM_QC_MODEL = "gemini-4-helium"
DEFAULT_ASR_MODEL = "gemini-3.8-flash"
DEFAULT_IMAGE_MODEL = "gemini-nano-banana-3"
DEFAULT_LYRIA_MODEL = "lyria-4"
DEFAULT_TTS_MODEL = "gemini-3.8-flash-tts"
DEFAULT_OMNI_MODEL = "gemini-omni-1.2-flash"


def extract_gemini_text(resp: dict[str, Any]) -> str:
    """安全提取 Gemini generateContent 回包文本：自动过滤 Gemini 4 思考段 (`thought=True`)，防 JSON 解析污染。"""
    if not isinstance(resp, dict):
        return ""
    cands = resp.get("candidates") or []
    if not cands or not isinstance(cands[0], dict):
        return ""
    parts = (cands[0].get("content") or {}).get("parts") or []
    answer = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text") and not p.get("thought")]
    if answer:
        return "\n".join(answer).strip()
    fallback = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
    return "\n".join(fallback).strip()

# 历史旧默认值别名：仅用于判断某项配置是否仍停留在旧版默认值（不覆盖用户主动改配的新模型）
_LEGACY_AUTO_TOKENS = frozenset({"", "auto", "default", "latest"})

_CACHE_LOCK = threading.Lock()
_MODELS_CACHE: dict[str, tuple[float, list[str]]] = {}
_FATAL_HTTP_LOCK = threading.Lock()
_FATAL_HTTP_STATE: dict[str, Any] | None = None
_DETERMINISTIC_FATAL_HTTP_CODES = frozenset({401, 402, 403})


def _format_fatal_http_hint(status_code: int, detail: str = "") -> str:
    low = (detail or "").lower()
    if status_code == 402 or "prepayment" in low or "billing" in low or "depleted" in low:
        return (
            "Gemini API HTTP 402：Google AI Studio 预付额度已耗尽，"
            "请前往 https://aistudio.google.com/billing 补充余额，"
            "或将编剧引擎切换为 antigravity / openai_compat（本次进程内已自动熔断，后续镜头直接走离线质检与气口对齐）"
        )
    if status_code in (401, 403):
        return (
            f"Gemini API HTTP {status_code}：API Key 无效、过期或缺少权限，"
            "请核对 GEMINI_API_KEY / 代理网关密钥，或将编剧引擎切换为 antigravity / openai_compat"
            "（本次进程内已自动熔断）"
        )
    return f"Gemini API HTTP {status_code}: {detail[:200]}"


def gemini_fatal_error() -> dict[str, Any] | None:
    """查询当前进程内是否已触发 Gemini 确定性计费/鉴权熔断（401/402/403）。"""
    with _FATAL_HTTP_LOCK:
        return dict(_FATAL_HTTP_STATE) if _FATAL_HTTP_STATE else None


def trip_gemini_fatal_error(status_code: int, detail: str = "") -> dict[str, Any]:
    """记录确定性计费/鉴权故障并熔断同进程后续无效 Gemini 请求。"""
    global _FATAL_HTTP_STATE
    rec = {
        "code": int(status_code),
        "detail": (detail or "")[:300],
        "message": _format_fatal_http_hint(int(status_code), detail),
        "tripped_at": time.time(),
    }
    with _FATAL_HTTP_LOCK:
        if _FATAL_HTTP_STATE is None:
            _FATAL_HTTP_STATE = rec
        return dict(_FATAL_HTTP_STATE)


def check_and_trip_gemini_http_error(exc: BaseException) -> dict[str, Any] | None:
    """识别 urllib HTTPError 或带 status_code 的 401/402/403 故障并触发进程级熔断。"""
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if code is None:
        m = re.search(r"HTTP\s+Error\s+(401|402|403)\b", str(exc), re.I)
        if m:
            code = int(m.group(1))
    try:
        code_int = int(code) if code is not None else 0
    except (TypeError, ValueError):
        code_int = 0
    if code_int not in _DETERMINISTIC_FATAL_HTTP_CODES:
        return None
    detail = str(exc)
    read_fn = getattr(exc, "read", None)
    if callable(read_fn):
        try:
            body = read_fn()
            if isinstance(body, bytes):
                body = body.decode("utf-8", errors="ignore")
            if body:
                detail = str(body)[:300]
        except Exception:
            pass
    return trip_gemini_fatal_error(code_int, detail)


def reset_gemini_fatal_error() -> None:
    """重置进程级 Gemini 熔断状态（主要供单元测试与切换密钥后调用）。"""
    global _FATAL_HTTP_STATE
    with _FATAL_HTTP_LOCK:
        _FATAL_HTTP_STATE = None


def zero_gemini_mode() -> bool:
    """当环境变量 FILMKIT_ZERO_GEMINI=1 时主动跳过所有 Gemini API 扣费调用（同时完整保留 API 渠道供随时切回）。"""
    return os.environ.get("FILMKIT_ZERO_GEMINI", "0").strip().lower() in ("1", "true", "on", "yes")


def _api_root(api_base: str = "") -> str:
    return (api_base or os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")


def _ver_tuple(name: str, pattern: str) -> tuple[int, ...]:
    m = re.search(pattern, name, re.I)
    if not m:
        return (0,)
    return tuple(int(p) for p in re.findall(r"\d+", m.group(1))) or (0,)


def fetch_live_google_models(
    api_key: str = "",
    *,
    api_base: str = "",
    proxy_secret: str = "",
    ttl_sec: float = 600.0,
    timeout: float = 12.0,
) -> list[str]:
    """查询 `/v1beta/models` 获取当前 Key 可调用的全部模型短名（带进程内 TTL 缓存，失败返回空列表）。"""
    key = (api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if not key:
        return []
    base = _api_root(api_base)
    ck = f"{base}:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:12]}"
    now = time.time()
    with _CACHE_LOCK:
        hit = _MODELS_CACHE.get(ck)
        if hit and (now - hit[0]) < max(10.0, float(ttl_sec)):
            return list(hit[1])

    hdrs = {"x-goog-api-key": key, "User-Agent": "filmkit/1.0"}
    ps = (proxy_secret or os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    if ps:
        hdrs["X-Proxy-Secret"] = ps
    names: list[str] = []
    try:
        req = urllib.request.Request(f"{base}/v1beta/models?pageSize=200", headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for item in data.get("models") or []:
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            raw = str(item.get("name") or "").strip()
            short = raw[len("models/"):] if raw.startswith("models/") else raw
            if short:
                names.append(short)
    except Exception:
        with _CACHE_LOCK:
            _MODELS_CACHE[ck] = (now - max(10.0, float(ttl_sec)) + 45.0, [])
        return []

    if names:
        with _CACHE_LOCK:
            _MODELS_CACHE[ck] = (now, list(names))
    return names


def clear_models_cache() -> None:
    with _CACHE_LOCK:
        _MODELS_CACHE.clear()


def _dedup(seq: list[str]) -> list[str]:
    out: list[str] = []
    for x in seq:
        s = (x or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def _explicit_head(explicit: str) -> list[str]:
    ex = (explicit or "").strip()
    return [] if ex.lower() in _LEGACY_AUTO_TOKENS else [ex]


def _filter_general_gemini(models: list[str]) -> list[str]:
    bad_tokens = (
        "image", "banana", "tts", "audio", "live", "transcribe", "embedding",
        "veo", "lyria", "omni", "imagen", "computer-use", "customtools", "robotics",
    )
    return [
        m for m in models
        if m.lower().startswith("gemini-") and not any(b in m.lower() for b in bad_tokens)
    ]


def rank_reasoning_models(
    api_key: str = "",
    *,
    explicit: str = "",
    role: str = "script",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> list[str]:
    """按任务角色动态排序 Gemini 文本/多模态推理模型。

    role:
      - "script":    深度编剧/剧本审定/跨集连戏（Carbon 最高智力 > Neon > Helium > Hydrogen > 3.8 Flash）
      - "breakdown": AI 拆镜/自动改稿/工具结构化输出（Neon 速度智力甜点 > Carbon > Helium > Hydrogen > 3.8 Flash）
      - "fast":      高频低延迟质检/ASR/文案包装（3.8 Flash GA > Helium > 最新 Flash > Flash Latest）
    """
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret,
    )
    gen = _filter_general_gemini(live)
    role_k = (role or "script").strip().lower()

    if role_k == "vlm_qc":
        def _vlm_key(m: str) -> tuple[int, tuple[int, ...], int, str]:
            low = m.lower()
            is_preview = 1 if ("preview" in low or "exp" in low) else 0
            is_lite = 1 if "lite" in low else 0
            if "helium" in low:
                ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
                if ver == (0,):
                    ver = (4,)
                return (6, ver, -is_preview, low)
            if "flash" in low and "latest" not in low:
                ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
                return (5, ver, -is_preview * 2 - is_lite, low)
            if "neon" in low:
                return (4, _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)"), -is_preview, low)
            if "hydrogen" in low:
                return (3, _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)"), -is_preview, low)
            if low == "gemini-flash-latest":
                return (2, (0,), 0, low)
            return (1, _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)"), -is_preview, low)

        ranked_live = sorted(gen, key=_vlm_key, reverse=True)
        defaults = [DEFAULT_VLM_QC_MODEL, DEFAULT_FAST_MODEL, DEFAULT_BREAKDOWN_MODEL, "gemini-flash-latest", "gemini-2.5-flash"]
        return _dedup(_explicit_head(explicit) + ranked_live + defaults)

    if role_k == "fast":
        def _fast_key(m: str) -> tuple[int, tuple[int, ...], int, str]:
            low = m.lower()
            is_preview = 1 if ("preview" in low or "exp" in low) else 0
            is_lite = 1 if "lite" in low else 0
            if "flash" in low and "latest" not in low:
                ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
                return (5, ver, -is_preview * 2 - is_lite, low)
            if "helium" in low:
                ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
                return (4, ver, -is_preview, low)
            if "hydrogen" in low:
                ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
                return (3, ver, -is_preview, low)
            if low == "gemini-flash-latest":
                return (2, (0,), 0, low)
            return (1, _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)"), -is_preview, low)

        ranked_live = sorted(gen, key=_fast_key, reverse=True)
        defaults = [DEFAULT_FAST_MODEL, "gemini-4-helium", "gemini-flash-latest", "gemini-3.7-flash", "gemini-2.5-flash"]
        return _dedup(_explicit_head(explicit) + ranked_live + defaults)

    # script / breakdown：优先 Gemini 4+ 旗舰元素代次（支持未来 gemini-5+ 自动置顶）
    tier_map = (
        {"carbon": 40, "neon": 35, "helium": 25, "hydrogen": 22, "argon": 18}
        if role_k == "script"
        else {"neon": 40, "carbon": 35, "helium": 28, "hydrogen": 24, "argon": 18}
    )

    def _reason_key(m: str) -> tuple[tuple[int, ...], int, int, str]:
        low = m.lower()
        is_preview = 1 if ("preview" in low or "exp" in low) else 0
        is_lite = 1 if "lite" in low else 0
        ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
        if ver == (0,) and "helium" in low:
            ver = (4,)
        sub = 10
        for tok, score in tier_map.items():
            if tok in low:
                sub = score
                break
        else:
            if "pro" in low and "latest" not in low:
                sub = 30
            elif "flash" in low and "latest" not in low:
                sub = 20
            elif low == "gemini-pro-latest":
                sub = 16
            elif low == "gemini-flash-latest":
                sub = 12
        return (ver, sub, -is_preview * 2 - is_lite, low)

    ranked_live = sorted(gen, key=_reason_key, reverse=True)
    defaults = (
        [DEFAULT_SCRIPT_MODEL, DEFAULT_BREAKDOWN_MODEL, "gemini-4-helium", "gemini-4-hydrogen", DEFAULT_FAST_MODEL, "gemini-pro-latest", "gemini-flash-latest"]
        if role_k == "script"
        else [DEFAULT_BREAKDOWN_MODEL, DEFAULT_SCRIPT_MODEL, "gemini-4-helium", "gemini-4-hydrogen", DEFAULT_FAST_MODEL, "gemini-flash-latest"]
    )
    return _dedup(_explicit_head(explicit) + ranked_live + defaults)


def rank_image_models(
    api_key: str = "",
    *,
    explicit: str = "",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> list[str]:
    """按代次动态排序原生图像生成模型：Nano Banana 3+ > 3 Pro Image > Nano Banana 2.1 > 3.1 Flash Image。"""
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret,
    )
    cands: list[tuple[tuple[int, ...], int, int, str]] = []
    for m in live:
        low = m.lower()
        if not ("image" in low or "banana" in low):
            continue
        if any(bad in low for bad in ("imagen-", "embedding", "veo", "lyria", "lite")):
            continue
        is_preview = 1 if ("preview" in low or "exp" in low) else 0
        if "banana" in low:
            bver = _ver_tuple(low, r"banana-(\d+(?:\.\d+)?)")
            if bver == (0,) and "pro" in low:
                bver = (2, 5)
            # 统一补齐为两位版本号 (major, minor) 防止 (3,) < (3, 1) 的 tuple 错位
            b_norm = (bver[0], bver[1] if len(bver) > 1 else 0)
            cands.append((b_norm, 30, -is_preview, m))
        else:
            gver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
            g_major = gver[0]
            g_minor = gver[1] if len(gver) > 1 else 0
            # 官方映射：gemini-3-pro-image ≈ Nano Banana Pro (2.8)，gemini-3.1-flash-image = Nano Banana 2 (2.0)
            if "pro" in low:
                eff_ver = (g_major - 1, 8) if g_major == 3 else (g_major, g_minor)
                cands.append((eff_ver, 25, -is_preview, m))
            else:
                eff_ver = (g_major - 1, g_minor) if g_major == 3 else (g_major - 1, g_minor)
                cands.append((eff_ver, 15, -is_preview, m))
    cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    ranked_live = [m for _, _, _, m in cands]
    defaults = [
        DEFAULT_IMAGE_MODEL,
        "gemini-3-pro-image",
        "nano-banana-pro-preview",
        "gemini-nano-banana-2.1",
        "gemini-3.1-flash-image",
        "gemini-2.5-flash-image",
    ]
    return _dedup(_explicit_head(explicit) + ranked_live + defaults)


def rank_lyria_models(
    api_key: str = "",
    *,
    explicit: str = "",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> list[str]:
    """按代次动态排序 Google Lyria 电影原声模型：lyria-4+ > lyria-3.5 > lyria-3-pro-preview > lyria-3-clip-preview。"""
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret,
    )
    cands: list[tuple[tuple[int, ...], int, int, str]] = []
    for m in live:
        low = m.lower()
        if not low.startswith("lyria-"):
            continue
        ver = _ver_tuple(low, r"lyria-(\d+(?:\.\d+)?)")
        is_preview = 1 if ("preview" in low or "exp" in low) else 0
        is_clip = 1 if "clip" in low else 0
        is_pro = 1 if "pro" in low else 0
        cands.append((ver, is_pro * 2 - is_clip * 3, -is_preview, m))
    cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    ranked_live = [m for _, _, _, m in cands]
    defaults = [DEFAULT_LYRIA_MODEL, "lyria-3.5", "lyria-3-pro-preview", "lyria-3-clip-preview"]
    return _dedup(_explicit_head(explicit) + ranked_live + defaults)


def rank_tts_models(
    api_key: str = "",
    *,
    explicit: str = "",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> list[str]:
    """按代次动态排序 Gemini TTS 语音合成模型：3.8 Flash TTS > 3.8 Flash Lite TTS > 3.1 Flash TTS。"""
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret,
    )
    cands: list[tuple[tuple[int, ...], int, int, str]] = []
    for m in live:
        low = m.lower()
        if "tts" not in low or not low.startswith("gemini-"):
            continue
        ver = _ver_tuple(low, r"gemini-(\d+(?:\.\d+)?)")
        is_preview = 1 if ("preview" in low or "exp" in low) else 0
        is_lite = 1 if "lite" in low else 0
        is_pro = 1 if "pro" in low else 0
        cands.append((ver, is_pro - is_lite * 2, -is_preview * 2, m))
    cands.sort(key=lambda x: (x[0], x[1], x[2], x[3]), reverse=True)
    ranked_live = [m for _, _, _, m in cands]
    defaults = [
        DEFAULT_TTS_MODEL,
        "gemini-3.8-flash-lite-tts",
        "gemini-3.1-flash-tts-preview",
        "gemini-2.5-pro-preview-tts",
        "gemini-2.5-flash-preview-tts",
    ]
    ex = [m for m in _explicit_head(explicit) if "tts" in m.lower()]
    return _dedup(ex + ranked_live + defaults)


def rank_omni_models(
    api_key: str = "",
    *,
    explicit: str = "",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> list[str]:
    """按代次动态排序 Gemini Omni 原生音画视频直出模型。"""
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret,
    )
    cands: list[tuple[tuple[int, ...], int, str]] = []
    for m in live:
        low = m.lower()
        if not low.startswith("gemini-omni"):
            continue
        ver = _ver_tuple(low, r"gemini-omni-(\d+(?:\.\d+)?)")
        is_preview = 1 if ("preview" in low or "exp" in low) else 0
        cands.append((ver, -is_preview, m))
    cands.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    ranked_live = [m for _, _, m in cands]
    defaults = [DEFAULT_OMNI_MODEL, "gemini-omni-1.1-flash", "gemini-omni-flash-preview"]
    return _dedup(_explicit_head(explicit) + ranked_live + defaults)


def pick_best_model(
    capability: str,
    api_key: str = "",
    *,
    explicit: str = "",
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
) -> str:
    """统一入口：按能力域动态返回当前最优模型 ID。"""
    cap = (capability or "fast").strip().lower()
    if cap == "script":
        return rank_reasoning_models(api_key, explicit=explicit, role="script", api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "breakdown":
        return rank_reasoning_models(api_key, explicit=explicit, role="breakdown", api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "vlm_qc":
        return rank_reasoning_models(api_key, explicit=explicit, role="vlm_qc", api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap in ("asr", "fast"):
        return rank_reasoning_models(api_key, explicit=explicit, role="fast", api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "image":
        return rank_image_models(api_key, explicit=explicit, api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "lyria":
        return rank_lyria_models(api_key, explicit=explicit, api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "tts":
        return rank_tts_models(api_key, explicit=explicit, api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    if cap == "omni":
        return rank_omni_models(api_key, explicit=explicit, api_base=api_base, proxy_secret=proxy_secret, available=available)[0]
    return rank_reasoning_models(api_key, explicit=explicit, role="fast", api_base=api_base, proxy_secret=proxy_secret, available=available)[0]


def write_gemini_tts_audio_bytes(raw_bytes: bytes, raw_wav_path: Any, *, mime_type: str = "") -> None:
    """兼容写入 Gemini TTS 音频字节：3.8+ 返回完整 RIFF WAV，旧版返回裸 24kHz 16bit PCM。"""
    import wave
    from pathlib import Path

    dst = Path(raw_wav_path)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if raw_bytes[:4] == b"RIFF" or "wav" in (mime_type or "").lower():
        dst.write_bytes(raw_bytes)
        return
    with wave.open(str(dst), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(24000)
        wf.writeframes(raw_bytes)


def active_google_stack_summary(
    api_key: str = "",
    *,
    api_base: str = "",
    proxy_secret: str = "",
    available: list[str] | None = None,
    timeout: float = 5.0,
) -> dict[str, str]:
    """返回当前环境动态选中的 Google 全栈最优模型摘要（供前端设置页与健康诊断展示）。"""
    live = list(available) if available is not None else fetch_live_google_models(
        api_key, api_base=api_base, proxy_secret=proxy_secret, timeout=timeout,
    )
    return {
        "script": pick_best_model("script", api_key, available=live),
        "breakdown": pick_best_model("breakdown", api_key, available=live),
        "vlm_qc": pick_best_model("vlm_qc", api_key, available=live),
        "asr": pick_best_model("asr", api_key, available=live),
        "image": pick_best_model("image", api_key, available=live),
        "lyria": pick_best_model("lyria", api_key, available=live),
        "tts": pick_best_model("tts", api_key, available=live),
        "omni": pick_best_model("omni", api_key, available=live),
    }
