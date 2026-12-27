"""爆款短剧多语种一键出海译制管线（v5.13.0）：
支持将中文原版剧集分镜字幕一键本地化为英/西/日/印尼/韩语字幕清单，做语速时长校验，
并通过可插拔 TTS + LatentSync/InfiniteTalk 唇形重同步回调产出海外发行版音轨与外语硬字幕成片。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# 各语种商业短剧自然语速上限（按字符/词每计），防翻译过长导致口型与画面爆时
LANG_SPEAKING_BUDGET: dict[str, dict[str, Any]] = {
    "en": {"label": "English", "unit": "words", "max_per_sec": 2.9},
    "es": {"label": "Español", "unit": "words", "max_per_sec": 3.1},
    "id": {"label": "Bahasa Indonesia", "unit": "words", "max_per_sec": 2.8},
    "ja": {"label": "日本語", "unit": "chars", "max_per_sec": 5.2},
    "ko": {"label": "한국어", "unit": "chars", "max_per_sec": 4.8},
}

_SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


@dataclass
class DubCue:
    idx: int
    start_sec: float
    end_sec: float
    source_text: str
    target_text: str = ""
    speaker: str = ""
    pace_ratio: float = 0.0
    over_budget: bool = False


def parse_srt(srt_text: str) -> list[DubCue]:
    """解析标准 SRT 字幕文本为结构化 DubCue 列表。"""
    cues: list[DubCue] = []
    blocks = re.split(r"\r?\n\r?\n+", (srt_text or "").strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = _SRT_TIME_RE.search(lines[1] if len(lines) >= 2 and lines[0].isdigit() else lines[0])
        if not m:
            continue
        t_line_idx = 1 if (len(lines) >= 2 and lines[0].isdigit()) else 0
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        st = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        en = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        txt = " ".join(lines[t_line_idx + 1 :]).strip()
        if txt:
            cues.append(DubCue(idx=len(cues) + 1, start_sec=round(st, 3), end_sec=round(en, 3), source_text=txt))
    return cues


def _fmt_srt_ts(sec: float) -> str:
    ms_total = max(0, int(round(float(sec) * 1000.0)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_srt(cues: list[DubCue], *, use_target: bool = True) -> str:
    """将 DubCue 列表序列化为标准 UTF-8 SRT 字幕。"""
    out: list[str] = []
    for i, c in enumerate(cues, 1):
        txt = (c.target_text if use_target and c.target_text else c.source_text).strip()
        if not txt:
            continue
        out.append(f"{i}\n{_fmt_srt_ts(c.start_sec)} --> {_fmt_srt_ts(c.end_sec)}\n{txt}\n")
    return "\n".join(out)


def measure_cue_pace(text: str, duration_sec: float, target_lang: str) -> tuple[float, bool]:
    """核算目标语种单条台词在对应镜头时长内的语速载荷，返回 (rate_per_sec, over_budget)。"""
    spec = LANG_SPEAKING_BUDGET.get(target_lang.lower(), {"unit": "words", "max_per_sec": 3.0})
    dur = max(0.35, float(duration_sec or 0.35))
    s = (text or "").strip()
    if not s:
        return 0.0, False
    if spec["unit"] == "words":
        units = len(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9']+", s))
    else:
        units = len(re.sub(r"[\s,.;:!?。，！？、—…\-]+", "", s))
    rate = round(units / dur, 2)
    return rate, rate > float(spec["max_per_sec"])


def localize_episode_cues(
    cues: list[DubCue],
    target_lang: str,
    *,
    translator: Callable[[list[str], str], list[str]],
) -> dict[str, Any]:
    """批量调用可插拔译制器生成目标语种短剧对白，并自动逐条校验语速与口型时长兼容性。"""
    lang = str(target_lang or "en").strip().lower()
    if lang not in LANG_SPEAKING_BUDGET:
        raise ValueError(f"不支持的出海目标语种: {target_lang}（可选: {', '.join(sorted(LANG_SPEAKING_BUDGET))}）")
    if not cues:
        return {"target_lang": lang, "cues": [], "over_budget_count": 0, "srt_text": ""}
    translated = translator([c.source_text for c in cues], lang)
    if len(translated) != len(cues):
        raise ValueError(f"译文条数不匹配: 期望 {len(cues)} 条，实得 {len(translated)} 条")
    out_cues: list[DubCue] = []
    over_cnt = 0
    for c, tgt in zip(cues, translated):
        rate, over = measure_cue_pace(tgt, max(0.35, c.end_sec - c.start_sec), lang)
        if over:
            over_cnt += 1
        out_cues.append(
            DubCue(
                idx=c.idx,
                start_sec=c.start_sec,
                end_sec=c.end_sec,
                source_text=c.source_text,
                target_text=str(tgt or "").strip(),
                speaker=c.speaker,
                pace_ratio=rate,
                over_budget=over,
            )
        )
    return {
        "target_lang": lang,
        "language_label": LANG_SPEAKING_BUDGET[lang]["label"],
        "cues": out_cues,
        "over_budget_count": over_cnt,
        "srt_text": format_srt(out_cues, use_target=True),
    }


def export_localized_package(
    cues: list[DubCue],
    target_lang: str,
    out_dir: str | Path,
    *,
    translator: Callable[[list[str], str], list[str]],
    lip_sync_runner: Callable[[Path, Path, str], Path] | None = None,
    source_video: str | Path | None = None,
) -> dict[str, Any]:
    """导出目标语种出海译制包（含标准 SRT 字幕清单；传入 source_video + lip_sync_runner 时串联唇形重同步）。"""
    res = localize_episode_cues(cues, target_lang, translator=translator)
    dst = Path(out_dir)
    dst.mkdir(parents=True, exist_ok=True)
    srt_path = dst / f"subtitles_{res['target_lang']}.srt"
    srt_path.write_text(res["srt_text"], encoding="utf-8")
    out: dict[str, Any] = {
        "target_lang": res["target_lang"],
        "srt_path": str(srt_path),
        "cue_count": len(res["cues"]),
        "over_budget_count": res["over_budget_count"],
        "dubbed_video": "",
    }
    if source_video and lip_sync_runner is not None:
        src_v = Path(source_video)
        if src_v.is_file():
            dub_out = lip_sync_runner(src_v, srt_path, res["target_lang"])
            out["dubbed_video"] = str(dub_out)
    return out
