"""成片字幕排版、字级对齐、卡拉 OK 高亮与 ASS/SRT 滤镜生成模块（v6.2.1 从 video.py 拆分独立）。"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any


def _v():
    from filmkit import video as _mod
    return _mod


SUBTITLE_PRESETS = {
    "manga_gold": {
        "primary": "&H00FFFFFF",
        "accent": "&H0038D4FF",      # 亮金角色标签 (ASS BGR 顺序)
        "outline": "&H00120B08",
        "shadow": "&H90000000",
        "outline_w": 5,
        "shadow_w": 2,
        "bold": -1,
        "anim": r"{\fad(80,100)\fscx90\fscy90\t(0,110,\fscx100\fscy100)}",
    },
    "cinema_sub": {
        "primary": "&H00F4F6FA",
        "accent": "&H00CBE0FF",
        "outline": "&H00101010",
        "shadow": "&HA8000000",
        "outline_w": 4,
        "shadow_w": 2,
        "bold": 0,
        "anim": r"{\fad(160,160)}",
    },
    "skit_variety": {
        "primary": "&H00FFFFFF",
        "accent": "&H0038D4FF",      # 轻综艺暖金高光 (ASS BGR)
        "outline": "&H0016100C",
        "shadow": "&H88000000",
        "outline_w": 5,
        "shadow_w": 2,
        "bold": -1,
        "anim": r"{\fad(60,80)\fscx94\fscy94\t(0,90,\fscx100\fscy100)}",
    },
    "cyber_neon": {
        "primary": "&H00FFFFFF",
        "accent": "&H00FFF04A",      # 赛博青色高光
        "outline": "&H00662000",
        "shadow": "&H90000000",
        "outline_w": 5,
        "shadow_w": 3,
        "bold": -1,
        "anim": r"{\fad(70,90)\fscx92\fscy92\t(0,100,\fscx100\fscy100)}",
    },
}


def _escape_ass(text):
    return (text or "").replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


_DEFAULT_HIGHLIGHT_KEYWORDS = (
    "破一条", "陪葬", "没有活人", "绝不开门", "离地三寸", "悬空", "滑开了",
    "死", "杀", "铁律", "禁忌", "封印", "血", "别回头", "闭眼",
)


def _highlight_ass_body(text, base_color, hi_color="&H003A4BFF", keywords=_DEFAULT_HIGHLIGHT_KEYWORDS):
    """给高能关键词加猩红/暖橙高亮与微放大，提升漫剧视觉抓眼力。"""
    escaped = _escape_ass(text)
    if not keywords:
        return escaped
    for kw in sorted({k for k in keywords if k}, key=len, reverse=True):
        ek = _escape_ass(kw)
        if ek in escaped:
            escaped = escaped.replace(
                ek, f"{{\\c{hi_color}\\fscx110\\fscy110}}{ek}{{\\c{base_color}\\fscx100\\fscy100}}"
            )
    return escaped


_CLAUSE_END_CHARS = set("，。！？；…!?,;")
_TRAIL_PUNCT_CHARS = set("，。！？；…!?,;”’」』》）\"')]")


def _split_punctuation_clauses(text, min_len=5):
    """按标点拆句，并将连续标点/闭引号（如 `？！`、`……`、`。”`）整体粘在前句末尾，杜绝下一句开头出现孤立标点。"""
    s = (text or "").strip()
    if not s:
        return []
    segs, buf = [], ""
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        buf += ch
        i += 1
        if ch in _CLAUSE_END_CHARS:
            # 吸收紧随其后的连续标点或闭引号，避免把 `？！` 或 `……` 从中间劈开
            while i < n and s[i] in _TRAIL_PUNCT_CHARS:
                buf += s[i]
                i += 1
            if len(buf.strip()) >= min_len:
                segs.append(buf.strip())
                buf = ""
    if buf.strip():
        if segs and len(buf.strip()) <= 4:
            segs[-1] += buf.strip()
        else:
            segs.append(buf.strip())
    return segs


def _wrap_title_banner_line(line, max_chars=10):
    """把过长的中文片头标题自动按标点/中点平衡折行，防止竖屏 1080px 左右裁切。"""
    s = (line or "").strip()
    if len(s) <= max_chars:
        return [s] if s else []
    # 优先在标点或空格处靠近中点切分
    mid = len(s) / 2.0
    best_idx = -1
    best_dist = 1e9
    for idx, ch in enumerate(s):
        if ch in "，。、：；！？ ·—" and 2 <= idx + 1 <= len(s) - 2:
            dist = abs((idx + 1) - mid)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx + 1
    if best_idx > 0:
        left = s[:best_idx].strip()
        right = s[best_idx:].strip()
        if left and right:
            return _wrap_title_banner_line(left, max_chars) + _wrap_title_banner_line(right, max_chars)
    # 无标点时按均衡行宽切分
    n_lines = max(2, (len(s) + max_chars - 1) // max_chars)
    chunk = (len(s) + n_lines - 1) // n_lines
    return [s[j : j + chunk] for j in range(0, len(s), chunk) if s[j : j + chunk]]


def _split_subtitle_chunks(text, start, end, pause_points=None):
    """将超长单镜字幕按换行或标点拆成 2~3 段 1.4~3.0s 逐句卡点弹入，避免整段死挂屏幕。
    若提供 pause_points（由音频 silencedetect 检出的真实气口停顿绝对时间），
    自动将切分点吸附到最接近的真实停顿，实现音画毫秒级同步。
    """
    dur = max(0.1, float(end) - float(start))
    raw = (text or "").strip()
    if dur < 3.0 or len(raw.replace("\n", "")) <= 13:
        return [(start, end, raw)]

    # 提取开头角色名（如有），仅在第一句高亮显示，后续句保持干净紧凑
    spk, body = _v().split_dialogue_speaker(raw)
    speaker_prefix = f"{spk}：" if spk else ""

    # 优先按显式换行拆；若只有一行则按中文标点簇拆（不劈开 `？！` / `……`）
    parts = [p.strip() for p in body.splitlines() if p.strip()]
    if len(parts) == 1:
        segs = _split_punctuation_clauses(parts[0], min_len=5)
        if len(segs) >= 2:
            parts = segs

    if len(parts) <= 1:
        return [(start, end, raw)]

    # 最多合并到 3 句，保证每句有充足阅读时间
    while len(parts) > 3:
        parts[-2] = parts[-2] + " " + parts[-1]
        parts.pop()

    weights = [max(4, len(p)) for p in parts]
    total_w = float(sum(weights))
    # 先按字数算出理想切分点，再吸附到真实语音气口停顿
    cuts = [float(start)]
    acc_w = 0.0
    pauses = sorted(float(t) for t in (pause_points or []) if float(start) + 0.5 < float(t) < float(end) - 0.5)
    used_pauses = set()
    for w in weights[:-1]:
        acc_w += w
        ideal = float(start) + dur * (acc_w / total_w)
        best = ideal
        best_dist = 0.75
        for pi, pt in enumerate(pauses):
            if pi in used_pauses or pt <= cuts[-1] + 0.55:
                continue
            dist = abs(pt - ideal)
            if dist < best_dist:
                best_dist = dist
                best = pt
                chosen_idx = pi
        if best != ideal:
            used_pauses.add(chosen_idx)
        cuts.append(min(float(end) - 0.4, max(cuts[-1] + 0.55, best)))
    cuts.append(float(end))

    out = []
    for i, seg in enumerate(parts):
        label = (speaker_prefix + seg) if (i == 0 and speaker_prefix) else seg
        out.append((cuts[i], cuts[i + 1], label))
    return out


def align_subtitle_words(
    text: str,
    start_sec: float,
    end_sec: float,
    *,
    audio_path=None,
    control_url: str = "",
    control_token: str = "",
    timeout: float = 30.0,
) -> list[tuple[float, float, str]]:
    """为单句字幕生成词级时间戳 [(w_start, w_end, token), ...]：
    1) 当提供 audio_path + 云端 GPU 控制端时，优先调用 /align-words（Whisper 词级强制对齐）；
    2) 离线/零依赖时按中文词素韵律权重与标点停顿自然切分，保证卡拉 OK 逐词高亮流畅跟嘴。
    """
    clean = (text or "").strip()
    st = float(start_sec)
    ed = max(st + 0.12, float(end_sec))
    if not clean:
        return []

    # 1) 可选云端 GPU Whisper 词级对齐（安全 fail-open，绝不阻塞出片）
    if audio_path and control_url and control_token:
        try:
            import base64
            import json
            import urllib.request
            ap = Path(audio_path)
            if ap.is_file() and ap.stat().st_size > 256:
                url = f"{str(control_url).strip().rstrip('/')}/align-words"
                payload = json.dumps({
                    "audio_b64": base64.b64encode(ap.read_bytes()).decode("ascii"),
                    "text": clean,
                    "language": "zh",
                }).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {str(control_token).strip()}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                words = data.get("words") or []
                if isinstance(words, list) and words:
                    parsed: list[tuple[float, float, str]] = []
                    span = ed - st
                    raw_end = max((float(w.get("end") or 0.0) for w in words), default=0.0)
                    scale = (span / raw_end) if raw_end > 0.1 else 1.0
                    for w in words:
                        tok = str(w.get("word") or w.get("text") or "")
                        if not tok:
                            continue
                        ws = st + max(0.0, float(w.get("start") or 0.0) * scale)
                        we = st + max(ws - st + 0.04, float(w.get("end") or (ws - st + 0.15)) * scale)
                        parsed.append((min(ed, ws), min(ed, we), tok))
                    if parsed:
                        return parsed
        except Exception:
            pass

    # 2) 零依赖韵律词素切分：中文按 1~2 字自然节拍、英文/数字按词整块，标点给合理气口停顿权重
    tokens: list[tuple[str, float]] = []
    i = 0
    n = len(clean)
    punct_pause = set("，,、；;。！？!?…：:")
    while i < n:
        ch = clean[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isascii() and (ch.isalnum() or ch in "'_-"):
            j = i + 1
            while j < n and clean[j].isascii() and (clean[j].isalnum() or clean[j] in "'_-"):
                j += 1
            word = clean[i:j]
            tokens.append((word, max(1.0, len(word) * 0.42)))
            i = j
            continue
        if ch in punct_pause:
            if tokens:
                prev_tok, prev_w = tokens[-1]
                tokens[-1] = (prev_tok + ch, prev_w + (0.95 if ch in "。！？!?…" else 0.55))
            else:
                tokens.append((ch, 0.45))
            i += 1
            continue
        # 中文字符：凑成 2 字词组（末尾落单保持 1 字），避免单字跳闪太碎
        if i + 1 < n and (not clean[i + 1].isascii()) and (clean[i + 1] not in punct_pause) and (not clean[i + 1].isspace()):
            tokens.append((clean[i:i + 2], 2.0))
            i += 2
        else:
            tokens.append((ch, 1.05))
            i += 1

    if not tokens:
        return [(st, ed, clean)]
    total_w = sum(w for _, w in tokens) or 1.0
    dur = ed - st
    cur = st
    out: list[tuple[float, float, str]] = []
    for idx_t, (tok, w) in enumerate(tokens):
        nxt = ed if idx_t == len(tokens) - 1 else min(ed, cur + dur * (w / total_w))
        out.append((cur, max(cur + 0.03, nxt), tok))
        cur = nxt
    return out


def _build_karaoke_ass_line(line_text: str, start_sec: float, end_sec: float, *, word_timings=None) -> str:
    """把单行字幕编译成标准 ASS \\kf 逐词渐亮高亮语句。"""
    spans = word_timings if word_timings else align_subtitle_words(line_text, start_sec, end_sec)
    if not spans:
        return _escape_ass(line_text)
    parts: list[str] = []
    for ws, we, tok in spans:
        cs = max(4, int(round((float(we) - float(ws)) * 100.0)))
        parts.append(f"{{\\kf{cs}}}{_escape_ass(tok)}")
    return "".join(parts)


def write_ass(path, entries, *, width=1080, height=1920, preset="manga_gold",
              font=None, title_banner=None, split_sentences=True,
              highlight_keywords=None, subtitle_pauses=None, overlays=None,
              strip_speaker=False, top_badge=None, top_badge_dur=6.0,
              outro_badge=None, karaoke=False, word_timings=None):
    """生成商业漫剧/纯净电影/轻综艺段子风格的动态 ASS 字幕(安全区避让、音频气口对齐逐句弹入、可选词级 \\kf 卡点高亮、去说话人前缀与顶部/片尾花字)。"""
    p = SUBTITLE_PRESETS.get(preset, SUBTITLE_PRESETS["manga_gold"])
    font_name = font or _v().default_font()
    vertical = height > width
    font_size = int(round((width * 0.058) if vertical else (height * 0.052)))
    title_size = int(round(font_size * 1.38))
    badge_size = int(round(font_size * 0.78))
    top_pill_size = int(round(font_size * 0.92))
    outro_size = int(round(font_size * 1.05))
    # 竖屏抬高到画面下 21% 黄金视觉区，避开抖音/小红书底部标题栏与进度条
    margin_v = int(round((height * 0.14) if vertical else (height * 0.08)))
    margin_lr = int(round(width * 0.07))
    kw_list = _DEFAULT_HIGHLIGHT_KEYWORDS if highlight_keywords is None else highlight_keywords
    # ASS \kf 卡拉 OK 规范：未读完时显示 SecondaryColour，读到对应词素平滑推进到 PrimaryColour
    def_primary = p['accent'] if karaoke else p['primary']
    def_secondary = p['primary'] if karaoke else "&H000000FF"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {int(width)}
PlayResY: {int(height)}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{def_primary},{def_secondary},{p['outline']},{p['shadow']},{p['bold']},0,0,0,100,100,1,0,1,{p['outline_w']},{p['shadow_w']},2,{margin_lr},{margin_lr},{margin_v},1
Style: TitleCard,{font_name},{title_size},{p['accent']},&H000000FF,{p['outline']},{p['shadow']},-1,0,0,0,100,100,4,0,1,{p['outline_w'] + 1},3,8,{margin_lr},{margin_lr},{int(round(height * 0.13))},1
Style: RuleStamp,{font_name},{badge_size},&H00E8EEFF,&H000000FF,&H0012082A,&HC8080412,-1,0,0,0,100,100,2,0,3,14,0,8,{margin_lr},{margin_lr},{int(round(height * 0.15))},1
Style: TopSkitBadge,{font_name},{top_pill_size},&H0038D4FF,&H000000FF,&H00181210,&HB416100C,-1,0,0,0,100,100,2,0,3,12,0,8,{margin_lr},{margin_lr},{int(round(height * 0.075))},1
Style: OutroStamp,{font_name},{outro_size},&H0038D4FF,&H000000FF,&H00140E0A,&HCC140E0A,-1,0,0,0,100,100,3,0,3,14,0,5,{margin_lr},{margin_lr},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev_lines = []
    if top_badge and str(top_badge).strip():
        tb_lines = _wrap_title_banner_line(str(top_badge).strip(), 11 if vertical else 18)
        tb_txt = r"\N".join(_escape_ass(x) for x in tb_lines)
        tb_end = max(2.5, float(top_badge_dur or 6.0))
        ev_lines.append(
            f"Dialogue: 2,{_v().ass_timestamp(0.15)},{_v().ass_timestamp(tb_end)},TopSkitBadge,,0,0,0,,"
            f"{{\\fad(180,260)\\fscx95\\fscy95\\t(0,140,\\fscx100\\fscy100)}}{tb_txt}"
        )
    if outro_badge and isinstance(outro_badge, (list, tuple)) and len(outro_badge) == 3:
        ob_st, ob_en, ob_raw = float(outro_badge[0]), float(outro_badge[1]), str(outro_badge[2] or "").strip()
        if ob_raw and ob_en > ob_st + 0.3:
            ob_lines = _wrap_title_banner_line(ob_raw, 11 if vertical else 18)
            ob_txt = r"\N".join(_escape_ass(x) for x in ob_lines)
            ev_lines.append(
                f"Dialogue: 2,{_v().ass_timestamp(max(0.0, ob_st))},{_v().ass_timestamp(ob_en)},OutroStamp,,0,0,0,,"
                f"{{\\fad(140,180)\\fscx110\\fscy110\\t(0,140,\\fscx100\\fscy100)}}{ob_txt}"
            )
    if title_banner:
        max_title_chars = 10 if vertical else 16
        if "|" in title_banner:
            main_raw, sub_raw = [x.strip() for x in title_banner.split("|", 1)]
            wrapped_main = []
            for ml in main_raw.splitlines():
                wrapped_main.extend(_wrap_title_banner_line(ml, max_title_chars))
            main_escaped = r"\N".join(_escape_ass(x) for x in wrapped_main) if wrapped_main else _escape_ass(main_raw)
            fs_prefix = f"{{\\fs{int(round(title_size * 0.86))}}}" if len(wrapped_main) >= 2 else ""
            t_txt = (
                f"{fs_prefix}{main_escaped}\\N"
                f"{{\\fs{int(round(title_size * 0.56))}\\c&H00E0E8FF&\\fsp6}}{_escape_ass(sub_raw)}"
            )
        else:
            wrapped_all = []
            for ml in title_banner.splitlines():
                wrapped_all.extend(_wrap_title_banner_line(ml, max_title_chars))
            t_body = r"\N".join(_escape_ass(x) for x in wrapped_all) if wrapped_all else _escape_ass(title_banner)
            fs_prefix = f"{{\\fs{int(round(title_size * 0.86))}}}" if len(wrapped_all) >= 2 else ""
            t_txt = f"{fs_prefix}{t_body}"
        ev_lines.append(
            f"Dialogue: 2,{_v().ass_timestamp(0.25)},{_v().ass_timestamp(3.0)},TitleCard,,0,0,0,,"
            f"{{\\fad(260,380)\\fscx90\\fscy90\\t(0,220,\\fscx100\\fscy100)}}{t_txt}"
        )

    for ov_start, ov_end, ov_text in (overlays or []):
        if not (ov_text or "").strip():
            continue
        ov_styled = _highlight_ass_body(ov_text.strip(), "&H00E8EEFF", hi_color="&H003A4BFF", keywords=("铁律", "第一条", "绝不开门", "高能", "警告", "离地三寸", "悬空", "滑开"))
        ev_lines.append(
            f"Dialogue: 1,{_v().ass_timestamp(ov_start)},{_v().ass_timestamp(ov_end)},RuleStamp,,0,0,0,,"
            f"{{\\fad(160,220)\\fscx112\\fscy112\\t(0,140,\\fscx100\\fscy100)}}{ov_styled}"
        )

    expanded = []
    for ei, (start, end, text) in enumerate(entries):
        cleaned = _v().strip_speaker_prefix(text) if strip_speaker else text
        if not cleaned:
            continue
        pauses = subtitle_pauses[ei] if (subtitle_pauses and ei < len(subtitle_pauses)) else None
        if split_sentences:
            expanded.extend(_split_subtitle_chunks(cleaned, start, end, pause_points=pauses))
        else:
            expanded.append((start, end, cleaned))

    max_sub_chars = 14 if vertical else 24
    for exp_idx, (start, end, text) in enumerate(expanded):
        raw_lines = (text or "").splitlines()
        styled_lines = []
        ext_timings = (
            word_timings[exp_idx]
            if (word_timings and exp_idx < len(word_timings))
            else None
        )
        # 逐行折行并在 karaoke 模式下按行字符权重切分起止时间，使多行逐词顺序平滑高亮
        flat_wrapped: list[tuple[int, str]] = []
        for raw_ln in raw_lines:
            w_lns = _wrap_title_banner_line(raw_ln, max_chars=max_sub_chars) or [raw_ln]
            for wi, ln in enumerate(w_lns):
                flat_wrapped.append((wi, ln))
        total_chars = sum(max(1, len(ln)) for _, ln in flat_wrapped) or 1
        line_cur = float(start)
        span_dur = max(0.12, float(end) - float(start))
        for li, (wi, ln) in enumerate(flat_wrapped):
            line_end = float(end) if li == len(flat_wrapped) - 1 else min(
                float(end), line_cur + span_dur * (max(1, len(ln)) / total_chars)
            )
            spk, body = _v().split_dialogue_speaker(ln) if wi == 0 and not strip_speaker else ("", ln)
            if karaoke:
                use_wt = ext_timings if (ext_timings and len(flat_wrapped) == 1) else None
                prefix_ass = f"{{\\kf8}}{_escape_ass(spk)}：" if spk else ""
                styled_lines.append(
                    prefix_ass + _build_karaoke_ass_line(body, line_cur, line_end, word_timings=use_wt)
                )
            elif spk:
                styled_lines.append(
                    f"{{\\c{p['accent']}}}{_escape_ass(spk)}：{{\\c{p['primary']}}}"
                    f"{_highlight_ass_body(body, p['primary'], keywords=kw_list)}"
                )
            else:
                styled_lines.append(_highlight_ass_body(ln, p['primary'], keywords=kw_list))
            line_cur = line_end
        joined = r"\N".join(styled_lines)
        ev_lines.append(
            f"Dialogue: 0,{_v().ass_timestamp(start)},{_v().ass_timestamp(end)},Default,,0,0,0,,{p['anim']}{joined}"
        )

    Path(path).write_text(header + "\n".join(ev_lines) + "\n", encoding="utf-8")
    return path


def escape_filter_path(path):
    """滤镜参数里的路径:反斜杠转正斜杠,再转义冒号、单引号及 FFmpeg 滤镜特殊符号。"""
    s = str(path).replace("\\", "/")
    for ch in (":", "'", "[", "]", ",", ";", "="):
        s = s.replace(ch, "\\" + ch)
    return s


def build_subtitle_filter(srt_name, style, fontsdir=None):
    parts = [f"subtitles={escape_filter_path(srt_name)}"]
    if fontsdir:
        parts.append(f"fontsdir={escape_filter_path(fontsdir)}")
    if style:
        parts.append("force_style='" + style.replace("'", "") + "'")
    return ":".join(parts)


def build_ass_filter(ass_name, fontsdir=None):
    parts = [f"ass={escape_filter_path(ass_name)}"]
    if fontsdir:
        parts.append(f"fontsdir={escape_filter_path(fontsdir)}")
    return ":".join(parts)


