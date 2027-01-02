"""原生音频人声区间检测、ASR 逐字听审与字幕毫秒对齐模块。

解决 AI 原生有声视频（Gemini Omni / MiniMax-H3 等）两大常见失步根因：
1. 人声起止与字幕错位：人物前奏动作 1~2 秒未开口，字幕却在 0.14s 提前弹出，或按字数均分切句偏离真实停顿。
2. 原生台词丢句/截断/口音漂移：模型在 5 秒内未说完长句或漏读中间分句，成片却仍把原剧本完整烧成字幕。

本模块仅依赖 Python 标准库 + FFmpeg：
- 离线模式：`detect_vocal_intervals` / `detect_speech_window` 对 220–3200Hz 人声频段计算 20ms RMS 能量包络，
  精确提取每镜真实开口、分句气口停顿与收声时间点。
- 在线增强：`asr_audit_clip` 调用 Gemini Flash 逐字听写，与原定台词比对完整度与声调口音问题，
  再由 `align_clauses_to_audio` 将听写分句锚定到真实人声波形起止与气口，做到“口型、人声、字幕三合一”。
"""
from __future__ import annotations

import array
import base64
import difflib
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any


_PUNCT_RE = re.compile(r"[\s，,。\.！？!?\-—…·、；;：:\"'“”‘’（）()《》【】\[\]]+")
# 吞并连用终止/分句标点（如 "？！"、"！？"、"！！"），杜绝下一条字幕行首出现孤立标点
_CLAUSE_DELIM_RE = re.compile(r"(?:……|\.{3}|——|—|[，,。！？!?；;])+[”’」』）\)]*")
_LEADING_ORPHAN_PUNCT_RE = re.compile(r"^[，,。！？!?；;、]+")
_NON_ZH_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_LOCAL_ASR_MODEL_CACHE: dict[str, Any] = {}


def _strip_punct(text: str) -> str:
    return _PUNCT_RE.sub("", (text or "").strip())


def _split_clauses(text: str) -> list[str]:
    """按中文自然分句标点（含省略号、破折号、分号及连用标点）拆句，避免长句整块折成 3 行大字幕遮挡人脸。"""
    s = (text or "").strip()
    if not s:
        return []
    parts: list[str] = []
    start = 0
    for m in _CLAUSE_DELIM_RE.finditer(s):
        end = m.end()
        chunk = _LEADING_ORPHAN_PUNCT_RE.sub("", s[start:end].strip()).strip()
        if chunk and _strip_punct(chunk):
            parts.append(chunk)
            start = end
    tail = _LEADING_ORPHAN_PUNCT_RE.sub("", s[start:].strip()).strip()
    if tail:
        if parts and not _strip_punct(tail):
            parts[-1] = parts[-1] + tail
        else:
            parts.append(tail)
    return parts or [s]


def local_asr_available() -> str | None:
    """探测本机可用的零成本离线中文 ASR 后端。

    默认仅在显式开启 `FILMKIT_LOCAL_ASR=1` 时启用（或在 auto 模式下确认对应模型缓存已就绪），
    避免制片热跑中途向 HuggingFace 发起 GB 级在线拉模导致超时或误标 ASR=0.0。
    """
    flag = os.environ.get("FILMKIT_LOCAL_ASR", "auto").strip().lower()
    if flag in ("0", "false", "off", "no", "disabled"):
        return None
    explicit_on = flag in ("1", "true", "on", "yes", "force")
    import importlib.util

    preferred = os.environ.get("FILMKIT_LOCAL_ASR_BACKEND", "").strip().lower()
    order = [preferred] if preferred in ("mlx_whisper", "faster_whisper", "whisper", "whisper_cli", "funasr") else [
        "mlx_whisper", "faster_whisper", "whisper", "whisper_cli", "funasr",
    ]
    import shutil as _shutil
    for mod in order:
        try:
            if mod == "whisper_cli":
                if not (explicit_on or preferred == "whisper_cli"):
                    continue
                cli_bin = _shutil.which("whisper") or (
                    "/opt/homebrew/bin/whisper" if Path("/opt/homebrew/bin/whisper").is_file() else ""
                )
                if cli_bin:
                    return mod
                continue
            if importlib.util.find_spec(mod) is None:
                continue
            if explicit_on:
                return mod
            # auto 模式只在本地权重已缓存时静默启用，绝不在渲染中途在线下载大模型
            if mod == "faster_whisper":
                model_name = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "small").strip()
                hf_cache = Path.home() / ".cache" / "huggingface" / "hub"
                slug = model_name.replace("/", "--")
                if Path(model_name).is_dir() or (hf_cache.is_dir() and any(slug in p.name for p in hf_cache.iterdir())):
                    return mod
            elif mod == "whisper":
                w_cache = Path.home() / ".cache" / "whisper"
                if w_cache.is_dir() and any(w_cache.glob("*.pt")):
                    return mod
        except Exception:
            continue
    return None


def _run_local_asr_backend(backend: str, wav_path: Path, expected_line: str) -> dict[str, Any]:
    """调用具体本地 ASR 引擎听写 16kHz 单声道 WAV，返回 {spoken_text, segments, language}。"""
    if backend == "mlx_whisper":
        import mlx_whisper  # type: ignore[import-not-found]

        repo = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "mlx-community/whisper-large-v3-turbo").strip()
        out = mlx_whisper.transcribe(
            str(wav_path),
            path_or_hf_repo=repo,
            language="zh",
            initial_prompt=(expected_line or "以下为标准中文普通话对白。")[:160],
            condition_on_previous_text=False,
        ) or {}
        raw_segs = out.get("segments") or []
        segs = [
            {"start": round(float(x.get("start") or 0.0), 3), "end": round(float(x.get("end") or 0.0), 3), "text": str(x.get("text") or "").strip()}
            for x in raw_segs if isinstance(x, dict) and str(x.get("text") or "").strip()
        ]
        spoken = str(out.get("text") or "").strip() or "".join(x["text"] for x in segs)
        return {"spoken_text": spoken, "segments": segs, "language": str(out.get("language") or "zh")}

    if backend == "faster_whisper":
        from faster_whisper import WhisperModel  # type: ignore[import-not-found]

        model_name = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "small").strip()
        device = os.environ.get("FILMKIT_LOCAL_ASR_DEVICE", "cpu").strip()
        compute_type = os.environ.get("FILMKIT_LOCAL_ASR_COMPUTE", "int8").strip()
        cache_key = f"fw:{model_name}:{device}:{compute_type}"
        mdl = _LOCAL_ASR_MODEL_CACHE.get(cache_key)
        if mdl is None:
            mdl = WhisperModel(model_name, device=device, compute_type=compute_type)
            _LOCAL_ASR_MODEL_CACHE[cache_key] = mdl
        seg_iter, info = mdl.transcribe(
            str(wav_path),
            language="zh",
            vad_filter=True,
            initial_prompt=(expected_line or "以下为标准中文普通话对白。")[:160],
        )
        segs = []
        for x in seg_iter:
            txt = str(getattr(x, "text", "") or "").strip()
            if txt:
                segs.append({"start": round(float(x.start), 3), "end": round(float(x.end), 3), "text": txt})
        spoken = "".join(x["text"] for x in segs)
        return {"spoken_text": spoken, "segments": segs, "language": str(getattr(info, "language", "zh") or "zh")}

    if backend == "whisper":
        import whisper  # type: ignore[import-not-found]

        model_name = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "turbo").strip()
        cache_key = f"oai:{model_name}"
        mdl = _LOCAL_ASR_MODEL_CACHE.get(cache_key)
        if mdl is None:
            mdl = whisper.load_model(model_name)
            _LOCAL_ASR_MODEL_CACHE[cache_key] = mdl
        out = mdl.transcribe(str(wav_path), language="zh", initial_prompt=(expected_line or "")[:160]) or {}
        segs = [
            {"start": round(float(x.get("start") or 0.0), 3), "end": round(float(x.get("end") or 0.0), 3), "text": str(x.get("text") or "").strip()}
            for x in (out.get("segments") or []) if isinstance(x, dict) and str(x.get("text") or "").strip()
        ]
        spoken = str(out.get("text") or "").strip() or "".join(x["text"] for x in segs)
        return {"spoken_text": spoken, "segments": segs, "language": str(out.get("language") or "zh")}

    if backend == "whisper_cli":
        import shutil as _shutil

        cli_bin = _shutil.which("whisper") or (
            "/opt/homebrew/bin/whisper" if Path("/opt/homebrew/bin/whisper").is_file() else ""
        )
        if not cli_bin:
            raise RuntimeError("未找到本机 whisper CLI 可执行文件")
        w_cache = Path.home() / ".cache" / "whisper"
        model_name = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "").strip()
        if not model_name and w_cache.is_dir():
            for cand_m in ("small", "base", "medium", "turbo", "large-v3"):
                if (w_cache / f"{cand_m}.pt").is_file():
                    model_name = cand_m
                    break
        model_name = model_name or "small"
        with tempfile.TemporaryDirectory(prefix="filmkit_wcli_") as td:
            cmd = [
                cli_bin, str(wav_path),
                "--language", "zh",
                "--model", model_name,
                "--output_format", "json",
                "--output_dir", td,
            ]
            if expected_line:
                cmd.extend(["--initial_prompt", expected_line[:160]])
            subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=180)
            jpath = Path(td) / f"{wav_path.stem}.json"
            data = json.loads(jpath.read_text(encoding="utf-8")) if jpath.is_file() else {}
        segs = [
            {"start": round(float(x.get("start") or 0.0), 3), "end": round(float(x.get("end") or 0.0), 3), "text": str(x.get("text") or "").strip()}
            for x in (data.get("segments") or []) if isinstance(x, dict) and str(x.get("text") or "").strip()
        ]
        spoken = str(data.get("text") or "").strip() or "".join(x["text"] for x in segs)
        return {"spoken_text": spoken, "segments": segs, "language": str(data.get("language") or "zh")}

    if backend == "funasr":
        from funasr import AutoModel  # type: ignore[import-not-found]

        model_name = os.environ.get("FILMKIT_LOCAL_ASR_MODEL", "iic/SenseVoiceSmall").strip()
        cache_key = f"fun:{model_name}"
        mdl = _LOCAL_ASR_MODEL_CACHE.get(cache_key)
        if mdl is None:
            mdl = AutoModel(model=model_name, disable_update=True)
            _LOCAL_ASR_MODEL_CACHE[cache_key] = mdl
        res = mdl.generate(input=str(wav_path), language="zh", use_itn=True) or []
        raw_txt = str((res[0] or {}).get("text") or "") if res and isinstance(res[0], dict) else ""
        # 剔除 SenseVoice 情绪/语种控制标签 <|zh|><|NEUTRAL|> 等
        spoken = re.sub(r"<\|[^|>]+\|>", "", raw_txt).strip()
        lang_m = re.search(r"<\|([a-z]{2})\|>", raw_txt)
        return {"spoken_text": spoken, "segments": [], "language": (lang_m.group(1) if lang_m else "zh")}

    raise RuntimeError(f"不支持的本地 ASR 后端: {backend}")


_SYNTH_TTS_ANCHOR_RE = re.compile(
    r"(?:edge[_-]?tts|edgetts|xiaoxiao|yunxi|yunjian|yunyang|xiaoyi|cosyvoice|indextts|synth[_-]?voice|tts[_-]?anchor)",
    re.I,
)


def is_synthetic_tts_voice_anchor(path: Path | str | None, meta: dict[str, Any] | None = None) -> bool:
    """判断音频是否为合成 TTS 音色（如 edge-tts/CosyVoice/IndexTTS）。

    v6.4.0 实测结论：将合成 TTS 作为 MiniMax-H3 ref_audio 会强行克隆出播音腔/客服腔；
    H3 默认应仅接受真人原声或从 H3 首场自然演艺原片中切出的原生声纹。
    """
    if isinstance(meta, dict):
        src = str(meta.get("source") or meta.get("engine") or "").strip().lower()
        if src in ("native_h3", "human", "real_voice", "recorded"):
            return False
        if any(k in src for k in ("edge_tts", "edgetts", "tts", "cosyvoice", "indextts", "synthetic")):
            return True
    if not path:
        return False
    p = Path(path)
    if _SYNTH_TTS_ANCHOR_RE.search(p.name):
        return True
    for sidecar in (p.with_suffix(p.suffix + ".meta.json"), p.with_suffix(".meta.json")):
        if sidecar.is_file():
            try:
                sc = json.loads(sidecar.read_text(encoding="utf-8"))
                if isinstance(sc, dict):
                    src = str(sc.get("source") or sc.get("engine") or "").strip().lower()
                    if src in ("native_h3", "human", "real_voice", "recorded"):
                        return False
                    if any(k in src for k in ("edge_tts", "edgetts", "tts", "cosyvoice", "indextts", "synthetic")):
                        return True
            except Exception:
                pass
    return False


def extract_native_speaker_voices_from_clip(
    ffmpeg: str,
    clip_path: Path | str,
    speaker_turns: list[tuple[str, str]],
    out_dir: Path | str,
    *,
    whisper_segments: list[dict[str, Any]] | None = None,
    min_clip_sec: float = 1.6,
    max_clip_sec: float = 6.5,
) -> dict[str, Path]:
    """从原生 H3 多镜头成片中按说话顺序自动切取纯净单人 24kHz 单声道 WAV 声纹锚点（零 edge-tts）。

    speaker_turns: [(speaker_key, expected_line_text), ...] 按开口先后排序。
    优先使用 Whisper 精确分句时间戳；离线无 Whisper 时自动回落至 220-3200Hz 人声包络区间。
    """
    src = Path(clip_path)
    dst_root = Path(out_dir)
    if not src.is_file() or not speaker_turns:
        return {}
    dst_root.mkdir(parents=True, exist_ok=True)
    segs = list(whisper_segments or [])
    if not segs:
        _asr_be = local_asr_available()
        if not _asr_be:
            import shutil as _shutil
            _wcli = _shutil.which("whisper") or (
                "/opt/homebrew/bin/whisper" if Path("/opt/homebrew/bin/whisper").is_file() else ""
            )
            _wcache = Path.home() / ".cache" / "whisper"
            if _wcli and _wcache.is_dir() and any(_wcache.glob("*.pt")):
                _asr_be = "whisper_cli"
        if _asr_be:
            try:
                asr = local_asr_audit_clip(ffmpeg, src, " ".join(ln for _, ln in speaker_turns), backend=_asr_be)
                segs = list(asr.get("segments") or [])
            except Exception:
                segs = []

    windows: list[tuple[float, float]] = []
    if segs and len(segs) >= len(speaker_turns):
        # 按每位说话人的台词字数把 Whisper 连续语音段归并切分，避免跨角色串音
        weights = [max(1, len(_strip_punct(ln))) for _, ln in speaker_turns]
        total_w = float(sum(weights))
        seg_idx = 0
        cum_w = 0.0
        for ti, w in enumerate(weights):
            cum_w += w
            target_end_idx = len(segs) if ti == len(weights) - 1 else max(
                seg_idx + 1, min(len(segs) - (len(weights) - 1 - ti), round(len(segs) * (cum_w / total_w)))
            )
            grp = segs[seg_idx:target_end_idx]
            seg_idx = target_end_idx
            if grp:
                windows.append((float(grp[0]["start"]), float(grp[-1]["end"])))
    elif segs:
        span_start = float(segs[0]["start"])
        span_end = float(segs[-1]["end"])
        weights = [max(1, len(_strip_punct(ln))) for _, ln in speaker_turns]
        total_w = float(sum(weights))
        cur = span_start
        for w in weights:
            piece = max(0.8, (span_end - span_start) * (w / total_w))
            windows.append((cur, min(span_end, cur + piece)))
            cur += piece
    else:
        intervals = detect_vocal_intervals(ffmpeg, src)
        if intervals and len(intervals) >= len(speaker_turns):
            windows = [(float(a), float(b)) for a, b in intervals[:len(speaker_turns)]]
        elif intervals:
            span_start = float(intervals[0][0])
            span_end = float(intervals[-1][1])
            weights = [max(1, len(_strip_punct(ln))) for _, ln in speaker_turns]
            total_w = float(sum(weights))
            cur = span_start
            for w in weights:
                piece = max(0.8, (span_end - span_start) * (w / total_w))
                windows.append((cur, min(span_end, cur + piece)))
                cur += piece

    extracted: dict[str, Path] = {}
    for (spk, _ln), (st, en) in zip(speaker_turns, windows):
        key = str(spk or "").strip()
        if not key or key in extracted:
            continue
        dur = en - st
        if dur < min_clip_sec:
            continue
        if dur > max_clip_sec:
            en = st + max_clip_sec
        out_wav = dst_root / f"{key}_native.wav"
        subprocess.run(
            [
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{max(0.0, st):.2f}", "-to", f"{en:.2f}",
                "-i", str(src),
                "-vn", "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                str(out_wav),
            ],
            check=True,
            timeout=30,
        )
        if out_wav.is_file() and out_wav.stat().st_size > 16_000:
            meta_p = out_wav.with_suffix(".wav.meta.json")
            meta_p.write_text(
                json.dumps(
                    {"source": "native_h3", "speaker": key, "clip": src.name, "start": round(st, 2), "end": round(en, 2)},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            extracted[key] = out_wav
    return extracted


def local_asr_audit_clip(
    ffmpeg: str,
    media_path: Path | str,
    expected_line: str = "",
    *,
    backend: str | None = None,
    runner: Any = None,
) -> dict[str, Any]:
    """零成本本地离线中文语音听写 + 外语漏出检测，输出与 asr_audit_clip 完全一致的结构。"""
    eff_backend = backend or (None if runner is not None else local_asr_available())
    if runner is None and not eff_backend:
        raise RuntimeError("未安装本地 ASR 引擎（可安装 faster-whisper / mlx-whisper / funasr）")
    p = Path(media_path)
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
        tmp_wav = Path(tf.name)
    try:
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", "16000", str(tmp_wav)],
            check=True,
            timeout=30,
        )
        raw = runner(tmp_wav, expected_line) if runner is not None else _run_local_asr_backend(str(eff_backend), tmp_wav, expected_line)
    finally:
        tmp_wav.unlink(missing_ok=True)

    spoken = str((raw or {}).get("spoken_text") or "").strip()
    segs = [x for x in ((raw or {}).get("segments") or []) if isinstance(x, dict) and str(x.get("text") or "").strip()]
    lang = str((raw or {}).get("language") or "zh").strip().lower()
    ratio = char_coverage_ratio(spoken, expected_line) if expected_line else 1.0
    accent_issues = "无"
    if _NON_ZH_KANA_RE.search(spoken):
        accent_issues = "检出日语假名混入，请重抽标准普通话"
    elif lang and not lang.startswith("zh") and lang not in ("cmn", "yue", "auto"):
        accent_issues = f"检出非中文语种({lang})"
    complete = (ratio >= 0.85) and (accent_issues == "无")
    missing = "" if complete else (f"覆盖率{ratio:.2f}" if expected_line else "")
    return {
        "spoken_text": spoken,
        "segments": segs,
        "expected_line": expected_line,
        "match_ratio": ratio,
        "complete": complete,
        "missing": missing,
        "accent_issues": accent_issues,
        "backend": f"local_{eff_backend or 'custom'}",
    }


def _map_asr_segments_to_expected(
    raw_segs: list[tuple[float, float, str]],
    expected_line: str,
) -> list[tuple[float, float, str]]:
    """保留 Gemini ASR 分句起止时间戳，并将各分句文字精准映射回剧本标准汉字（消除同音字错别字与多读角色名）。"""
    exp = (expected_line or "").strip()
    if not raw_segs or not exp:
        return raw_segs
    if len(raw_segs) == 1:
        return [(raw_segs[0][0], raw_segs[0][1], exp)]

    s_clean = "".join(_strip_punct(txt) for _, _, txt in raw_segs)
    e_clean = _strip_punct(exp)
    if not s_clean or not e_clean:
        return [(raw_segs[0][0], raw_segs[-1][1], exp)]

    # 建立 s_clean 下标 -> e_clean 下标的连续单调映射
    s_to_e = [0] * (len(s_clean) + 1)
    sm = difflib.SequenceMatcher(None, s_clean, e_clean)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for d in range(i2 - i1):
                s_to_e[i1 + d] = j1 + d
            s_to_e[i2] = j2
        elif tag == "replace":
            slen = max(1, i2 - i1)
            elen = j2 - j1
            for d in range(i2 - i1):
                s_to_e[i1 + d] = j1 + int(round(d * elen / slen))
            s_to_e[i2] = j2
        elif tag == "delete":
            for d in range(i2 - i1):
                s_to_e[i1 + d] = j1
            s_to_e[i2] = j1
        elif tag == "insert":
            s_to_e[i1] = j2

    # 建立 e_clean 字符终点下标 (0..len(e_clean)) -> expected_line 原始字符串切分点（附带紧邻后置标点）
    e_raw_end = [0] * (len(e_clean) + 1)
    ci = 0
    pos = 0
    n_exp = len(exp)
    while pos < n_exp and ci < len(e_clean):
        if _PUNCT_RE.match(exp[pos]):
            pos += 1
            continue
        ci += 1
        pos += 1
        # 将紧跟在本字后的标点归属到当前分句末尾（避免句首悬空标点）
        end_pos = pos
        while end_pos < n_exp and _PUNCT_RE.match(exp[end_pos]):
            if exp[end_pos] in "“‘（(《【[":
                break
            end_pos += 1
        e_raw_end[ci] = end_pos
    e_raw_end[len(e_clean)] = n_exp

    mapped: list[tuple[float, float, str]] = []
    s_cursor = 0
    prev_raw = 0
    for idx_s, (s_t, e_t, txt) in enumerate(raw_segs):
        s_cursor += len(_strip_punct(txt))
        if idx_s == len(raw_segs) - 1:
            raw_end = n_exp
        else:
            e_idx = max(0, min(len(e_clean), s_to_e[min(s_cursor, len(s_clean))]))
            raw_end = max(prev_raw, e_raw_end[e_idx])
        piece = exp[prev_raw:raw_end].strip()
        if piece:
            mapped.append((s_t, e_t, piece))
            prev_raw = raw_end
    if prev_raw < n_exp:
        rem = exp[prev_raw:].strip()
        if rem:
            if mapped:
                st_l, en_l, txt_l = mapped[-1]
                mapped[-1] = (st_l, en_l, txt_l + rem)
            else:
                mapped.append((raw_segs[0][0], raw_segs[-1][1], rem))
    return mapped or [(raw_segs[0][0], raw_segs[-1][1], exp)]


def char_coverage_ratio(spoken: str, expected: str) -> float:
    """计算实际听写文本对原定台词的有序字符覆盖率（忽略标点，范围 0.0~1.0）。"""
    s = _strip_punct(spoken)
    e = _strip_punct(expected)
    if not e:
        return 1.0 if not s else 0.0
    if not s:
        return 0.0
    # 对较长的一侧归一化，同时捕捉漏句和擅自加词（包括把角色名读出来）。
    m, n = len(e), len(s)
    prev = [0] * (n + 1)
    for i in range(1, m + 1):
        cur = [0] * (n + 1)
        ei = e[i - 1]
        for j in range(1, n + 1):
            if ei == s[j - 1]:
                cur[j] = prev[j - 1] + 1
            else:
                cur[j] = prev[j] if prev[j] >= cur[j - 1] else cur[j - 1]
        prev = cur
    return round(prev[n] / max(m, n), 3)


def detect_vocal_intervals(
    ffmpeg: str,
    media_path: Path | str,
    *,
    sr: int = 16000,
    frame_ms: int = 20,
    min_speech_s: float = 0.14,
    merge_gap_s: float = 0.22,
    band: tuple[int, int] = (220, 3200),
) -> tuple[list[tuple[float, float]], list[float]]:
    """对媒体音轨做 220–3200Hz 人声带通滤波 + 20ms 帧 RMS 包络检测。

    返回:
        intervals: 活跃人声区间列表 [(start_sec, end_sec), ...]
        pause_midpoints: 相邻人声区间之间的真实气口停顿中点列表 [t_sec, ...]
    """
    p = Path(media_path)
    if not p.is_file():
        return [], []
    cmd = [
        ffmpeg, "-v", "error", "-i", str(p),
        "-vn", "-af", f"highpass=f={int(band[0])},lowpass=f={int(band[1])}",
        "-ac", "1", "-ar", str(sr), "-f", "s16le", "pipe:1",
    ]
    res = subprocess.run(cmd, capture_output=True)
    if res.returncode != 0 or not res.stdout:
        return [], []

    raw = res.stdout
    usable = len(raw) - (len(raw) % 2)
    if usable <= 0:
        return [], []
    samples = array.array("h")
    samples.frombytes(raw[:usable])
    if sys.byteorder != "little":
        samples.byteswap()

    frame_len = max(1, int(sr * frame_ms / 1000))
    n_frames = len(samples) // frame_len
    if n_frames <= 0:
        return [], []

    rms_list: list[float] = []
    for fi in range(n_frames):
        seg = samples[fi * frame_len : (fi + 1) * frame_len]
        acc = 0.0
        for v in seg:
            acc += v * v
        rms_list.append(math.sqrt(acc / frame_len))

    peak = max(rms_list) if rms_list else 0.0
    if peak < 320.0:
        return [], []

    sorted_rms = sorted(rms_list)
    noise_floor = sorted_rms[max(0, int(len(sorted_rms) * 0.15))]
    # 自适应人声门限：压制背景风声/脚步低噪，同时保住轻声收尾辅音
    thresh = max(peak * 0.13, noise_floor * 2.6, 360.0)
    thresh = min(thresh, peak * 0.45)

    frame_sec = frame_len / sr
    raw_spans: list[tuple[float, float]] = []
    in_seg = False
    seg_s = 0.0
    for fi, val in enumerate(rms_list):
        t = fi * frame_sec
        if val >= thresh and not in_seg:
            in_seg = True
            seg_s = t
        elif val < thresh and in_seg:
            in_seg = False
            raw_spans.append((seg_s, t))
    if in_seg:
        raw_spans.append((seg_s, n_frames * frame_sec))

    if not raw_spans:
        return [], []

    # 合并音节间微小闭塞停顿 (< merge_gap_s)
    merged: list[tuple[float, float]] = [raw_spans[0]]
    for st, en in raw_spans[1:]:
        prev_s, prev_e = merged[-1]
        if st - prev_e <= merge_gap_s:
            merged[-1] = (prev_s, en)
        else:
            merged.append((st, en))

    # 过滤极短瞬态杂音（翻纸/杯子轻响）
    cleaned = [(round(st, 3), round(en, 3)) for st, en in merged if (en - st) >= min_speech_s]
    if not cleaned:
        cleaned = [(round(merged[0][0], 3), round(merged[-1][1], 3))]

    pauses: list[float] = []
    for i in range(len(cleaned) - 1):
        gap_s = cleaned[i + 1][0] - cleaned[i][1]
        if gap_s >= 0.14:
            pauses.append(round((cleaned[i][1] + cleaned[i + 1][0]) * 0.5, 3))
    return cleaned, pauses


def detect_speech_window(
    ffmpeg: str,
    media_path: Path | str,
    duration: float,
    *,
    fallback_lead: float = 0.14,
    fallback_tail: float = 0.14,
) -> tuple[float, float, list[float]]:
    """离线检测单个有声镜头的真实人声起止窗口与分句气口。"""
    dur = max(0.4, float(duration or 0.0))
    intervals, pauses = detect_vocal_intervals(ffmpeg, media_path)
    if not intervals:
        s0 = min(fallback_lead, dur * 0.2)
        e0 = max(s0 + 0.3, dur - fallback_tail)
        return round(s0, 3), round(e0, 3), []
    st = max(0.04, intervals[0][0] - 0.06)
    en = min(dur - 0.04, intervals[-1][1] + 0.14)
    if en - st < 0.45:
        st = max(0.04, min(st, dur - 0.5))
        en = min(dur - 0.04, st + 0.5)
    return round(st, 3), round(en, 3), pauses


def asr_audit_clip(
    ffmpeg: str,
    media_path: Path | str,
    expected_line: str = "",
    *,
    api_key: str | None = None,
    api_base: str | None = None,
    proxy_secret: str | None = None,
    model: str = "",
    timeout: int = 60,
) -> dict[str, Any]:
    """用最新 Gemini Flash（动态优先 gemini-3.8-flash）对单镜音轨做严格逐字听写 + 完整性与声调口音审计。"""
    from filmkit import google_models as gm

    if gm.zero_gemini_mode():
        if local_asr_available():
            return local_asr_audit_clip(ffmpeg, media_path, expected_line)
        raise RuntimeError("FILMKIT_ZERO_GEMINI=1 已启用，跳过 Gemini ASR 在线听写")
    fatal = gm.gemini_fatal_error()
    if fatal is not None:
        raise RuntimeError(fatal["message"])

    key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("asr_audit_clip 缺少 GEMINI_API_KEY")
    base = (api_base or os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").rstrip("/")
    sec = (proxy_secret if proxy_secret is not None else os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    eff_model = gm.pick_best_model("asr", key, explicit=(model or "").strip(), api_base=base, proxy_secret=sec)
    hdrs = {"User-Agent": "filmkit/1.0", "Content-Type": "application/json"}
    if sec:
        hdrs["X-Proxy-Secret"] = sec

    p = Path(media_path)
    clip_dur = 0.0
    try:
        from filmkit import video as _vid
        clip_dur = float(_vid.probe_duration(p, ffmpeg, _vid.find_ffprobe(ffmpeg)) or 0.0)
    except Exception:
        clip_dur = 0.0
    dur_hint = f"约{clip_dur:.1f}秒" if clip_dur > 0.5 else "数秒至十五秒"
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
        tmp_mp3 = Path(tf.name)
    try:
        subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-i", str(p), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(tmp_mp3)],
            check=True,
        )
        b64 = base64.b64encode(tmp_mp3.read_bytes()).decode("ascii")
    finally:
        tmp_mp3.unlink(missing_ok=True)

    ref_hint = f"原定剧本台词：{expected_line}\n" if expected_line else ""
    prompt = (
        f"请逐字严格听写这段{dur_hint}的中文视频音轨，只记录真实听到的语音，严禁脑补未说出的字！\n"
        f"{ref_hint}"
        "请严格返回JSON对象，包含字段：\n"
        "- spoken_text: 实际听到的完整逐字中文（无说话则为空字符串）\n"
        "- segments: 分句数组，每项含 {\"start\": 秒数浮点, \"end\": 秒数浮点, \"text\": \"该短句中文\"}\n"
        "- complete: 布尔值，原定台词是否全部清晰说完（无漏句、无截断）\n"
        "- missing: 漏说或被截断的文字（若完整则为空字符串）\n"
        "- accent_issues: 指出明显的声调错读、洋腔、平翘舌怪异、吞字含糊或口音违和的字词（自然清晰则写\"无\"）"
    )
    body = {
        "contents": [{
            "parts": [
                {"inline_data": {"mime_type": "audio/mp3", "data": b64}},
                {"text": prompt},
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.0},
    }
    url = f"{base}/v1beta/models/{eff_model}:generateContent?key={key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=hdrs, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception as exc:
        fatal_err = gm.check_and_trip_gemini_http_error(exc)
        if fatal_err is not None:
            raise RuntimeError(fatal_err["message"]) from exc
        raise
    raw_txt = (gm.extract_gemini_text(data) or "").strip()
    if not raw_txt:
        raise ValueError("ASR 返回空响应")
    try:
        parsed = json.loads(raw_txt)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw_txt, re.S)
        if not m:
            raise
        parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        parsed = {}
    spoken = str(parsed.get("spoken_text") or "").strip()
    ratio = char_coverage_ratio(spoken, expected_line) if expected_line else 1.0
    parsed["spoken_text"] = spoken
    parsed["expected_line"] = expected_line
    parsed["match_ratio"] = ratio
    if expected_line and ratio < 0.85:
        parsed["complete"] = False
    return parsed


def align_clauses_to_audio(
    ffmpeg: str,
    media_path: Path | str,
    duration: float,
    *,
    expected_line: str = "",
    asr_result: dict[str, Any] | None = None,
    offset: float = 0.0,
) -> list[tuple[float, float, str]]:
    """将听写/剧本分句与真实人声带通 RMS 波形对齐，返回绝对时间轴字幕列表 [(abs_start, abs_end, text), ...]。"""
    dur = max(0.4, float(duration or 0.0))
    intervals, pauses = detect_vocal_intervals(ffmpeg, media_path)

    # 1. 提取分句文本与先验时间
    segs: list[tuple[float, float, str]] = []
    # 字幕以剧本为准：只要 ASR 文本与原剧本相似度 >= 0.85（允许少量同音字如 的/得、他/她、哪/那、落槌/落锤），
    # 即保留 Gemini ASR 的精准分句起止时间戳，并将各分句汉字映射回剧本标准文本；相似度 < 0.85 才弃用降级。
    asr_needs_remap = False
    if asr_result and expected_line:
        words = "".join(str(x.get("text") or "") for x in (asr_result.get("segments") or []) if isinstance(x, dict))
        s_clean = _strip_punct(words or asr_result.get("spoken_text") or "")
        e_clean = _strip_punct(expected_line)
        if s_clean != e_clean:
            sim_ratio = max(
                difflib.SequenceMatcher(None, s_clean, e_clean).ratio() if (s_clean and e_clean) else 0.0,
                char_coverage_ratio(s_clean, e_clean) if (s_clean and e_clean) else 0.0,
            )
            if sim_ratio < 0.85:
                asr_result = None
            else:
                asr_needs_remap = True
    if asr_result and isinstance(asr_result.get("segments"), list):
        for item in asr_result["segments"]:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("text") or "").strip()
            if not txt:
                continue
            s_t = max(0.0, min(dur, float(item.get("start") or 0.0)))
            e_t = max(s_t + 0.2, min(dur, float(item.get("end") or dur)))
            segs.append((s_t, e_t, txt))
        if segs and expected_line and asr_needs_remap:
            segs = _map_asr_segments_to_expected(segs, expected_line)

    if not segs:
        fallback_txt = str(expected_line or (asr_result or {}).get("spoken_text") or "").strip()
        if not fallback_txt:
            return []
        # 按中文自然标点（含省略号、破折号、分号）拆分
        parts = _split_clauses(fallback_txt)
        st0, en0, _ = detect_speech_window(ffmpeg, media_path, dur)
        weights = [max(1, len(_strip_punct(x))) for x in parts]
        total_w = sum(weights) or 1
        cur = st0
        span = max(0.4, en0 - st0)
        for idx_p, part in enumerate(parts):
            seg_len = span * (weights[idx_p] / total_w)
            nxt = en0 if idx_p == len(parts) - 1 else cur + seg_len
            segs.append((cur, nxt, part))
            cur = nxt

    # 2. 用人声带通包络精准锚定总体起止点（过滤开头非人声瞬响，同时消除 ASR ±0.4s 偏移）
    asr_first = segs[0][0]
    asr_last = segs[-1][1]
    if intervals:
        # 选出最接近 ASR 起始时间的真实人声段（排除 0.0s 处的翻书/倒水瞬响）
        cand_starts = [iv[0] for iv in intervals if iv[0] <= asr_first + 1.0 and iv[1] >= max(0.0, asr_first - 0.5)]
        speech_start = cand_starts[0] if cand_starts else intervals[0][0]
        if abs(speech_start - asr_first) > 1.1:
            speech_start = asr_first

        cand_ends = [iv[1] for iv in intervals if iv[1] >= asr_last - 1.0 and iv[0] <= min(dur, asr_last + 0.5)]
        speech_end = cand_ends[-1] if cand_ends else intervals[-1][1]
        if abs(speech_end - asr_last) > 1.1:
            speech_end = asr_last
    else:
        speech_start, speech_end = asr_first, asr_last

    speech_start = max(0.04, min(dur - 0.4, speech_start))
    speech_end = max(speech_start + 0.4, min(dur - 0.04, speech_end))

    # 3. 逐分句锚定切点：优先吸附到真实波形气口停顿中点，否则按字符权重平滑映射
    n = len(segs)
    if n == 1:
        bounds = [speech_start, speech_end]
    else:
        bounds = [speech_start]
        asr_span = max(0.2, asr_last - asr_first)
        real_span = speech_end - speech_start
        used_pauses: set[float] = set()
        for k in range(1, n):
            # 以 ASR 边界按比例投影到真实语音窗口作为基准（保留首尾短句的真实比例，不再被 0.15~0.85 硬推偏移）
            rel = (segs[k][0] - asr_first) / asr_span
            est = speech_start + max(0.03, min(0.97, rel)) * real_span
            best_p = None
            best_dist = 0.65
            for pt in pauses:
                if pt in used_pauses or pt <= bounds[-1] + 0.35 or pt >= speech_end - 0.35:
                    continue
                dist = abs(pt - est)
                if dist < best_dist:
                    best_dist = dist
                    best_p = pt
            if best_p is not None:
                used_pauses.add(best_p)
                bounds.append(best_p)
            else:
                bounds.append(max(bounds[-1] + 0.35, min(speech_end - 0.35, est)))
        bounds.append(speech_end)

    # 4. 加微量视觉可读缓冲（前 0.06s 淡入、尾 0.14s 驻留）；
    # <1.25s 的句内自然换气停顿保持前后分句无缝衔接防闪烁；>=1.25s 的真实无声反应镜空窗严格在人声结束处收起字幕、下一句开口前再浮现！
    silent_gaps: list[tuple[float, float]] = []
    for gi in range(len(intervals) - 1):
        g_st, g_en = float(intervals[gi][1]), float(intervals[gi + 1][0])
        if g_en - g_st >= 1.25:
            silent_gaps.append((g_st, g_en))
    if len(segs) >= 2:
        for gi in range(len(segs) - 1):
            g_st, g_en = float(segs[gi][1]), float(segs[gi + 1][0])
            if g_en - g_st >= 1.35 and not any(min(g_en, eg_en) > max(g_st, eg_st) for eg_st, eg_en in silent_gaps):
                silent_gaps.append((g_st, g_en))
        silent_gaps.sort(key=lambda gp: gp[0])

    aligned: list[tuple[float, float, str]] = []
    next_forced_start: float | None = None
    for k, (_, _, txt) in enumerate(segs):
        raw_st = next_forced_start if next_forced_start is not None else (bounds[k] - (0.06 if k == 0 else 0.0))
        next_forced_start = None
        raw_en = bounds[k + 1] + (0.14 if k == n - 1 else 0.0)
        if k < n - 1:
            b_cut = bounds[k + 1]
            hit_gap = next((gp for gp in silent_gaps if gp[0] - 0.15 <= b_cut <= gp[1] + 0.15), None)
            if hit_gap is not None and hit_gap[0] > raw_st + 0.22:
                raw_en = min(raw_en, hit_gap[0] + 0.14)
                next_forced_start = max(raw_en + 0.15, hit_gap[1] - 0.06)
        s_t = max(0.04, min(dur - 0.2, raw_st))
        e_t = max(s_t + 0.25, min(dur - 0.04, raw_en))
        if aligned and s_t < aligned[-1][1] - offset:
            s_t = aligned[-1][1] - offset
            e_t = max(s_t + 0.22, min(dur - 0.04, e_t))
        aligned.append((round(offset + s_t, 3), round(offset + e_t, 3), txt))
    return aligned


_ACCENT_OK_VALUES = {
    "", "无", "无异常", "无问题", "正常", "自然", "自然清晰", "标准", "标准普通话", "普通话标准",
    "普通话自然清晰", "none", "no", "ok", "n/a", "no accent", "standard mandarin",
}


def _accent_has_issue(accent_text: Any) -> bool:
    s = str(accent_text or "").strip().lower().strip("。.，,；;！! ")
    # 每个判断都必须肯定正常，防止“不是标准普通话”或“无明显口音，但有方言腔”误过。
    for clause in re.split(r"[。.，,；;！!、]+", s):
        clause = clause.strip()
        if clause not in _ACCENT_OK_VALUES and not re.fullmatch(
            r"(?:无|没有)(?:明显)?(?:的)?(?:地方|地区|地域|方言|外语|外国)?(?:口音|方言|方言腔|异常|问题)", clause
        ):
            return True
    return False


def _load_gemini_key(explicit: str = "") -> str:
    k = (explicit or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if k:
        return k
    sec_file = Path.home() / ".secrets" / "gemini_api_key"
    if sec_file.is_file():
        try:
            return sec_file.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
    return ""


DEFAULT_VOICE_SIM_MIN = 0.62
_VOICE_MEL_FREQS = (
    100.0, 140.0, 190.0, 250.0, 320.0, 410.0, 520.0, 650.0, 810.0, 1000.0,
    1230.0, 1500.0, 1820.0, 2200.0, 2650.0, 3180.0, 3800.0, 4520.0, 5350.0, 6300.0,
)


def _extract_voice_timbre_signature(ffmpeg: str, media_path: Path | str, *, max_sec: float = 8.0) -> dict[str, Any] | None:
    """用纯标准库 + FFmpeg 提取说话人音色向量（20 带梅尔 DCT-II MFCC C1..C13 + YIN CMNDF 基频 F0），零第三方依赖。"""
    p = Path(media_path)
    if not p.is_file():
        return None
    sr = 16000
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "error", "-t", f"{max_sec:.1f}", "-i", str(p),
            "-vn", "-af", "highpass=f=75,lowpass=f=6800", "-ac", "1", "-ar", str(sr),
            "-f", "s16le", "pipe:1",
        ],
        capture_output=True,
        timeout=25,
    )
    raw = proc.stdout or b""
    n_samples = len(raw) // 2
    if n_samples < sr // 4:
        return None
    samples = struct.unpack(f"<{n_samples}h", raw[: n_samples * 2])
    win = 512
    hop = 256
    frames: list[tuple[float, int]] = []
    for pos in range(0, n_samples - win, hop):
        sq = 0.0
        for s in samples[pos : pos + win : 2]:
            v = s / 32768.0
            sq += v * v
        frames.append((math.sqrt(sq / (win // 2)), pos))
    if not frames:
        return None
    rms_sorted = sorted(r for r, _ in frames)
    p90 = rms_sorted[int(0.9 * (len(rms_sorted) - 1))]
    thr = max(0.015, p90 * 0.28)
    voiced = [pos for r, pos in frames if r >= thr]
    if len(voiced) < 4:
        return None
    step = max(1, len(voiced) // 48)
    picked = voiced[::step][:48]
    hann = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (win - 1)) for i in range(win)]
    nb = len(_VOICE_MEL_FREQS)
    coeffs = [2.0 * math.cos(2.0 * math.pi * f / sr) for f in _VOICE_MEL_FREQS]
    # 预计算 DCT-II 基矩阵（C1..C13，丢弃 C0 音量分量，纯保留声道共振峰形态）
    n_mfcc = 13
    dct = [[math.cos(math.pi * k * (m + 0.5) / nb) for m in range(nb)] for k in range(1, n_mfcc + 1)]
    mfcc_sums = [0.0] * n_mfcc
    f0s: list[float] = []
    lag_min, lag_max = sr // 360, sr // 75  # 44..213 (75Hz..360Hz)

    for pos in picked:
        # 预加重 0.97 凸显高频共振峰细节
        seg = [
            ((samples[pos + i] - 0.97 * (samples[pos + i - 1] if pos + i > 0 else 0)) / 32768.0) * hann[i]
            for i in range(win)
        ]
        log_e: list[float] = []
        for c in coeffs:
            s0 = s1 = s2 = 0.0
            for x in seg:
                s0 = x + c * s1 - s2
                s2 = s1
                s1 = s0
            log_e.append(math.log(max(1e-12, s1 * s1 + s2 * s2 - c * s1 * s2)))
        for k in range(n_mfcc):
            mfcc_sums[k] += sum(log_e[m] * dct[k][m] for m in range(nb))

        # YIN 差分函数 + 累计均值归一化 (CMNDF) 基频估计（消除八度倍频误判）
        raw_seg = [samples[pos + i] / 32768.0 for i in range(win)]
        half = win // 2
        running = 0.0
        chosen_lag = 0
        min_cmndf = 1.0
        for tau in range(1, min(lag_max, half), 2):
            diff = 0.0
            for j in range(0, half, 2):
                d = raw_seg[j] - raw_seg[j + tau]
                diff += d * d
            running += diff
            if tau >= lag_min and running > 1e-9:
                cmndf = diff * ((tau + 1) / 2.0) / running
                if cmndf < min_cmndf:
                    min_cmndf = cmndf
                    chosen_lag = tau
                if cmndf < 0.18:
                    chosen_lag = tau
                    break
        if chosen_lag > 0 and min_cmndf < 0.35:
            f0s.append(sr / float(chosen_lag))

    nf = float(len(picked))
    mfcc_mean = [s / nf for s in mfcc_sums]
    f0_med = sorted(f0s)[len(f0s) // 2] if f0s else 0.0
    return {"mfcc": mfcc_mean, "f0_hz": round(f0_med, 1), "voiced_frames": len(picked)}


def compute_voice_timbre_similarity(
    ffmpeg: str,
    anchor_audio: Path | str,
    clip_path: Path | str,
    *,
    min_sim: float = DEFAULT_VOICE_SIM_MIN,
) -> dict[str, Any]:
    """跨镜声纹音色一致性评分（0~1）：综合 MFCC 共振峰余弦相似度 + YIN 基频音区吻合度，拦截同角色跨镜音色漂移。"""
    s1 = _extract_voice_timbre_signature(ffmpeg, anchor_audio)
    s2 = _extract_voice_timbre_signature(ffmpeg, clip_path)
    if not s1 or not s2:
        return {"passed": True, "skipped": True, "similarity": 1.0, "min_sim": float(min_sim), "reason": "insufficient_voiced_audio"}
    v1 = s1["mfcc"]
    v2 = s2["mfcc"]
    dot = sum(a * b for a, b in zip(v1, v2))
    n1 = math.sqrt(sum(a * a for a in v1)) or 1e-8
    n2 = math.sqrt(sum(b * b for b in v2)) or 1e-8
    # 原始余弦截断到 [0, 1]（不压缩到 0.5..1.0，保持不同说话人区分度）
    mfcc_cos = max(0.0, min(1.0, dot / (n1 * n2)))
    f1, f2 = float(s1.get("f0_hz") or 0.0), float(s2.get("f0_hz") or 0.0)
    if f1 > 50.0 and f2 > 50.0:
        oct_diff = abs(math.log2(f1 / f2))
        pitch_sim = math.exp(-oct_diff * 1.4)
        # 实测 13 维 MFCC 声道共振峰对同人/异人区分度最高（同人情绪起伏基频可差 40~60Hz，故基频只给 12% 轻权重）
        sim = 0.88 * mfcc_cos + 0.12 * pitch_sim
    else:
        pitch_sim = 1.0
        sim = mfcc_cos
    return {
        "passed": sim >= float(min_sim),
        "skipped": False,
        "similarity": round(sim, 4),
        "spec_similarity": round(mfcc_cos, 4),
        "pitch_similarity": round(pitch_sim, 4),
        "anchor_f0_hz": f1,
        "clip_f0_hz": f2,
        "min_sim": float(min_sim),
        "method": "mfcc13_yin_f0",
    }


def evaluate_shot_audio(
    clip_path: Path | str,
    expected_line: str,
    *,
    settings: dict[str, Any] | None = None,
    ffmpeg: str | None = None,
    asr_caller: Any = None,
    voice_anchor_path: Path | str | None = None,
    log: Any = None,
) -> dict[str, Any]:
    """热卡单镜原生音轨 ASR 听写质检：校验标准普通话清晰度、吞字漏句与文字覆盖率。

    - 无对白、主动关闭或无密钥可跳过。已启用但接口异常须记录待复核。
    - 可注入 `asr_caller(clip_path, expected_line)` 用于离线单测。
    """
    st = settings or {}
    from ..speech import split_dialogue_speaker
    from .dialogue import sanitize_mandarin_dialogue_text

    _, clean_line = split_dialogue_speaker(str(expected_line or ""))
    clean_line = sanitize_mandarin_dialogue_text(clean_line)
    if not clean_line or not bool(st.get("asr_qc_enabled", True)):
        return {"passed": True, "skipped": True, "reason": "disabled_or_silent", "match_ratio": 1.0}

    min_ratio = max(0.5, min(1.0, float(st.get("asr_qc_min_ratio") or 0.85)))
    from filmkit import video as vid
    ff = ffmpeg or vid.find_ffmpeg(None)
    use_local_asr = False
    if asr_caller is None:
        from filmkit import google_models as gm

        if gm.zero_gemini_mode():
            if local_asr_available():
                use_local_asr = True
            else:
                return {"passed": True, "skipped": True, "reason": "zero_gemini_mode", "match_ratio": 1.0}
        if not use_local_asr:
            fatal = gm.gemini_fatal_error()
            if fatal is not None:
                if local_asr_available():
                    use_local_asr = True
                else:
                    return {
                        "passed": False,
                        "skipped": True,
                        "degraded": True,
                        "reason": f"circuit_open_http_{fatal['code']}",
                        "degraded_reason": fatal["message"],
                        "match_ratio": 0.0,
                    }
        key = ""
        if not use_local_asr:
            key = _load_gemini_key(str(st.get("asr_api_key") or st.get("gemini_api_key") or ""))
            if not key:
                if local_asr_available():
                    use_local_asr = True
                else:
                    return {"passed": True, "skipped": True, "reason": "no_api_key", "match_ratio": 1.0}
        ffp = vid.find_ffprobe(ff)
        if not vid.has_audio(clip_path, ff, ffp):
            return {"passed": False, "skipped": False, "reason": "no_audio_stream", "match_ratio": 0.0, "issues": ["对白片段缺少音轨"]}
    try:
        if asr_caller is not None:
            raw = asr_caller(Path(clip_path), clean_line)
        elif use_local_asr:
            raw = local_asr_audit_clip(ff, clip_path, clean_line)
        else:
            model = str(st.get("asr_qc_model") or "").strip()
            raw = asr_audit_clip(ff, clip_path, clean_line, api_key=key, model=model)
    except Exception as exc:
        if use_local_asr:
            # 本地离线 ASR 加载或模型缺失时平滑回落跳过，绝不因缺权重阻断热机拍摄或误报台词失败
            if log:
                log(f"  [asr-qc] 本地离线 ASR 不可用，已回落波形对齐 ({type(exc).__name__}: {str(exc)[:100]})")
            return {"passed": True, "skipped": True, "reason": f"local_asr_unavailable:{type(exc).__name__}", "match_ratio": 1.0}
        from filmkit import google_models as gm

        fatal = gm.check_and_trip_gemini_http_error(exc) if asr_caller is None else None
        if log:
            if fatal is not None:
                log(f"  [asr-qc] {fatal['message']}")
            else:
                log(f"  [asr-qc] 听写异常，待复核 ({type(exc).__name__})")
        return {
            "passed": False,
            "skipped": True,
            "degraded": True,
            "reason": (f"circuit_open_http_{fatal['code']}" if fatal is not None else f"error:{type(exc).__name__}"),
            "degraded_reason": (fatal["message"] if fatal is not None else str(exc)[:200]),
            "match_ratio": 0.0,
        }

    if not isinstance(raw, dict) or not isinstance(raw.get("spoken_text"), str):
        return {"passed": False, "skipped": True, "degraded": True, "reason": "invalid_payload", "match_ratio": 0.0}

    spoken = str(raw.get("spoken_text") or "").strip()
    ratio = char_coverage_ratio(spoken, clean_line)
    if isinstance(raw.get("match_ratio"), (float, int)):
        ratio = min(ratio, float(raw["match_ratio"]))
    extra = len(_strip_punct(spoken)) - len(_strip_punct(clean_line))
    # 对较长句，即使多读一个人名仍可能达到比例门槛。
    extra_phrase = extra >= 2 and _strip_punct(clean_line) in _strip_punct(spoken)
    complete = bool(raw.get("complete", ratio >= min_ratio)) and ratio >= min_ratio and not extra_phrase
    accent_txt = str(raw.get("accent_issues") or "无").strip()
    accent_bad = _accent_has_issue(accent_txt)
    missing = str(raw.get("missing") or "").strip()

    issues: list[str] = []
    if ratio < min_ratio:
        issues.append(f"覆盖率偏低({ratio:.2f}<{min_ratio:.2f})")
    if extra_phrase or (extra > 0 and ratio < min_ratio):
        issues.append(f"疑似多读{extra}字，请核对额外人名或台词")
    elif not complete:
        issues.append(f"台词截断或漏读({missing or '未说完'})")
    if accent_bad:
        issues.append(f"口音/发音异常({accent_txt[:40]})")

    passed = (ratio >= min_ratio) and complete and (not accent_bad)
    voice_res: dict[str, Any] | None = None
    if voice_anchor_path and Path(voice_anchor_path).is_file() and bool(st.get("voice_qc_enabled", True)):
        v_min = float(st.get("voice_qc_min_sim") or DEFAULT_VOICE_SIM_MIN)
        try:
            voice_res = compute_voice_timbre_similarity(ff, voice_anchor_path, clip_path, min_sim=v_min)
            if not voice_res.get("skipped") and not voice_res.get("passed", True):
                issues.append(
                    f"跨镜声纹漂移({voice_res['similarity']:.2f}<{v_min:.2f}, F0 {voice_res.get('clip_f0_hz')}Hz vs {voice_res.get('anchor_f0_hz')}Hz)"
                )
                passed = False
        except Exception:
            voice_res = None

    fix_hint = ""
    if not passed:
        hints = [
            "Speak in crisp, natural standard Mainland Mandarin Chinese (普通话) with accurate four tones and zero regional/foreign accent.",
            "Start speaking within 0.4s at a steady, natural pace and finish every single word completely before the clip ends.",
        ]
        if extra > 0:
            hints.append("Speak only the quoted dialogue. Never read speaker labels or add introductions.")
        if missing:
            hints.append(f"Do not omit or clip: {missing}.")
        if voice_res and not voice_res.get("passed", True):
            hints.append("Match only the speaker's vocal timbre from <Audio 1>. Use fresh phrasing and standard Mandarin tones.")
        fix_hint = " ".join(hints)

    out = {
        "passed": passed,
        "skipped": False,
        "match_ratio": round(ratio, 3),
        "complete": complete,
        "accent_issues": accent_txt,
        "missing": missing,
        "spoken_text": spoken,
        "segments": raw.get("segments") if isinstance(raw.get("segments"), list) else [],
        "issues": issues,
        "fix_hint": fix_hint,
    }
    if voice_res is not None:
        out["voice_timbre"] = voice_res
    return out


def build_audio_reroll_prompt(base_prompt: str, asr_result: dict[str, Any]) -> str:
    """在热卡 ASR 质检未通过时，将标准普通话与完整读完的发声约束追加到重抽提示词末尾。"""
    hint = str((asr_result or {}).get("fix_hint") or "").strip()
    if not hint:
        hint = (
            "Speak clearly in standard Mainland Mandarin Chinese with accurate tones; "
            "begin speaking promptly at 0.4s and deliver every single character completely without cutoff."
        )
    guard = f"\n\n[Audio Reroll Fix] {hint}"
    if guard.strip() in (base_prompt or ""):
        return base_prompt
    return (base_prompt or "").rstrip() + guard
