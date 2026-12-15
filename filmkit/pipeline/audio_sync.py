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
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any


_PUNCT_RE = re.compile(r"[\s，,。\.！？!?\-—…·、；;：:\"'“”‘’（）()《》【】\[\]]+")


def _strip_punct(text: str) -> str:
    return _PUNCT_RE.sub("", (text or "").strip())


def char_coverage_ratio(spoken: str, expected: str) -> float:
    """计算实际听写文本对原定台词的有序字符覆盖率（忽略标点，范围 0.0~1.0）。"""
    s = _strip_punct(spoken)
    e = _strip_punct(expected)
    if not e:
        return 1.0 if not s else 0.0
    if not s:
        return 0.0
    # LCS 长度 / 原定字数，能准确捕捉中间漏句或尾部截断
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
    return round(prev[n] / m, 3)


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
    model: str = "gemini-flash-latest",
    timeout: int = 60,
) -> dict[str, Any]:
    """用 Gemini Flash 对单镜音轨做严格逐字听写 + 完整性与声调口音审计。"""
    key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("asr_audit_clip 缺少 GEMINI_API_KEY")
    base = (api_base or os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").rstrip("/")
    sec = (proxy_secret if proxy_secret is not None else os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    hdrs = {"User-Agent": "filmkit/1.0", "Content-Type": "application/json"}
    if sec:
        hdrs["X-Proxy-Secret"] = sec

    p = Path(media_path)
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
        "请逐字严格听写这段约5秒的中文视频音轨，只记录真实听到的语音，严禁脑补未说出的字！\n"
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
    url = f"{base}/v1beta/models/{model}:generateContent?key={key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    raw_txt = data["candidates"][0]["content"]["parts"][0]["text"]
    parsed = json.loads(raw_txt)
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

    if not segs:
        fallback_txt = str((asr_result or {}).get("spoken_text") or expected_line or "").strip()
        if not fallback_txt:
            return []
        # 按中文自然句号/逗号/问号/叹号拆分
        parts = [x.strip() for x in re.split(r"(?<=[，,。！？!?])", fallback_txt) if x.strip()]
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
            # 以 ASR 边界按比例投影到真实语音窗口作为基准
            rel = (segs[k][0] - asr_first) / asr_span
            est = speech_start + max(0.15, min(0.85, rel)) * real_span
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

    # 4. 加微量视觉可读缓冲（前 0.06s 淡入、尾 0.14s 驻留，相邻分句无缝衔接无重叠）
    aligned: list[tuple[float, float, str]] = []
    for k, (_, _, txt) in enumerate(segs):
        s_t = bounds[k] - (0.06 if k == 0 else 0.0)
        e_t = bounds[k + 1] + (0.14 if k == n - 1 else 0.0)
        s_t = max(0.04, min(dur - 0.2, s_t))
        e_t = max(s_t + 0.25, min(dur - 0.04, e_t))
        if aligned and s_t < aligned[-1][1] - offset:
            s_t = aligned[-1][1] - offset
        aligned.append((round(offset + s_t, 3), round(offset + e_t, 3), txt))
    return aligned


_ACCENT_OK_VALUES = {"", "无", "无异常", "无明显口音", "正常", "自然", "标准", "none", "no", "ok", "n/a"}


def _accent_has_issue(accent_text: Any) -> bool:
    s = str(accent_text or "").strip().lower().strip("。.，,；;！! ")
    if s in _ACCENT_OK_VALUES:
        return False
    if any(tok in s for tok in ("无明显", "无口音", "无异常", "无问题", "没有明显", "自然清晰", "标准普通话")):
        return False
    return bool(s)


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


def evaluate_shot_audio(
    clip_path: Path | str,
    expected_line: str,
    *,
    settings: dict[str, Any] | None = None,
    ffmpeg: str | None = None,
    asr_caller: Any = None,
    log: Any = None,
) -> dict[str, Any]:
    """热卡单镜原生音轨 ASR 听写质检：校验标准普通话清晰度、吞字漏句与文字覆盖率。

    - 无对白、关闭 `asr_qc_enabled`、无 Gemini Key 或接口瞬断时一律 fail-open 跳过，绝不阻塞出片。
    - 可注入 `asr_caller(clip_path, expected_line)` 用于离线单测。
    """
    st = settings or {}
    clean_line = str(expected_line or "").strip()
    if ":" in clean_line or "：" in clean_line:
        parts = re.split(r"[:：]", clean_line, maxsplit=1)
        if len(parts) == 2 and len(parts[0].strip()) <= 8:
            clean_line = parts[1].strip()
    if not clean_line or not bool(st.get("asr_qc_enabled", True)):
        return {"passed": True, "skipped": True, "reason": "disabled_or_silent", "match_ratio": 1.0}

    min_ratio = max(0.5, min(1.0, float(st.get("asr_qc_min_ratio") or 0.85)))
    from filmkit import video as vid
    ff = ffmpeg or vid.find_ffmpeg(None)
    if asr_caller is None:
        key = _load_gemini_key(str(st.get("asr_api_key") or st.get("gemini_api_key") or ""))
        if not key:
            return {"passed": True, "skipped": True, "reason": "no_api_key", "match_ratio": 1.0}
        ffp = vid.find_ffprobe(ff)
        if not vid.has_audio(clip_path, ff, ffp):
            return {"passed": True, "skipped": True, "reason": "no_audio_stream", "match_ratio": 1.0}
    try:
        if asr_caller is not None:
            raw = asr_caller(Path(clip_path), clean_line)
        else:
            model = str(st.get("asr_qc_model") or st.get("vlm_qc_model") or "gemini-2.5-flash").strip()
            raw = asr_audit_clip(ff, clip_path, clean_line, api_key=key, model=model)
    except Exception as exc:
        if log:
            log(f"  [asr-qc] 听写质检失败跳过 (fail-open): {exc}")
        return {"passed": True, "skipped": True, "reason": f"error:{str(exc)[:120]}", "match_ratio": 1.0}

    if not isinstance(raw, dict):
        return {"passed": True, "skipped": True, "reason": "invalid_payload", "match_ratio": 1.0}

    spoken = str(raw.get("spoken_text") or "").strip()
    ratio = float(raw.get("match_ratio") if raw.get("match_ratio") is not None else char_coverage_ratio(spoken, clean_line))
    complete = bool(raw.get("complete", ratio >= min_ratio)) and ratio >= min_ratio
    accent_txt = str(raw.get("accent_issues") or "无").strip()
    accent_bad = _accent_has_issue(accent_txt)
    missing = str(raw.get("missing") or "").strip()

    issues: list[str] = []
    if ratio < min_ratio:
        issues.append(f"覆盖率偏低({ratio:.2f}<{min_ratio:.2f})")
    if not complete:
        issues.append(f"台词截断或漏读({missing or '未说完'})")
    if accent_bad:
        issues.append(f"口音/发音异常({accent_txt[:40]})")

    passed = (ratio >= min_ratio) and complete and (not accent_bad)
    fix_hint = ""
    if not passed:
        hints = [
            "Speak in crisp, natural standard Mainland Mandarin Chinese (普通话) with accurate four tones and zero regional/foreign accent.",
            "Start speaking within 0.4s at a steady, natural pace and finish every single word completely before the clip ends.",
        ]
        if missing:
            hints.append(f"Do not omit or clip: {missing}.")
        fix_hint = " ".join(hints)

    return {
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
