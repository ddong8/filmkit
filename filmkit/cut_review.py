"""按最终字幕时间轴复核对白入口。只给剪辑建议，不推断观众反应或替代人工审片。"""
from __future__ import annotations

from bisect import bisect_right
import math
import re
from typing import Any


def _seconds(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("时间码需为非负、有限的秒数")
    return float(value)


def _ass_sec(timestamp: str) -> float:
    hour, minute, seconds = timestamp.split(":")
    return round(int(hour) * 3600 + int(minute) * 60 + float(seconds), 2)


def ass_dialogue_cues(ass: str) -> list[tuple[float, float, str]]:
    """只读成片实际烧录的对白层，排除片名、贴片、样式标签。"""
    cues = []
    for line in ass.splitlines():
        if not line.startswith("Dialogue:"):
            continue
        parts = line.split(",", 9)
        if len(parts) != 10 or parts[3].strip() != "Default":
            continue
        text = re.sub(r"\{\\[^}]*\}", "", parts[9]).replace(r"\N", "").strip()
        if text:
            cues.append((_ass_sec(parts[1]), _ass_sec(parts[2]), text))
    return cues


def opening_candidates(cues: list[dict[str, Any]], total: float) -> list[dict[str, Any]]:
    """选择现有对白中的试剪素材，保留原文和来源，不直接改变时间轴。"""
    ranked = []
    for cue in cues:
        # 保护片尾的悬念和答案，短片只考虑前半段。
        if cue["start_sec"] >= min(30.0, max(total / 2, total - 5.0)):
            continue
        text = cue["text"]
        if re.search(r"根本不是|没想到|原来|竟然|假的|不可能|明明|居然|哪来|怎么会|不对劲", text):
            kind, reason, priority = "reveal", "认知反差，先让观众看到听者的反应", 3
        elif re.search(r"不许|休想|别动|住手|滚|交出|拿不走|砸|逼|杀|还钱|背锅|否则|跪下|要么", text):
            kind, reason, priority = "pressure", "对手施压，保留被迫选择的动作", 2
        elif re.search(r"[?？]|凭什么|为什么|到底|是谁|什么人", text):
            kind, reason, priority = "question", "提出疑问，留出对方作答前的停顿", 1
        else:
            continue
        ranked.append((priority, {**cue, "kind": kind, "reason": reason}))
    chosen: list[dict[str, Any]] = []
    for _, cue in sorted(ranked, key=lambda pair: (-pair[0], pair[1]["start_sec"])):
        if any(prev["kind"] == cue["kind"] or prev["text"] == cue["text"] for prev in chosen):
            continue
        chosen.append(cue)
    return chosen


def review_final_cut(subtitles, *, total_sec: float, shot_starts=()) -> dict[str, Any]:
    """绝对时间（秒）的字幕三元组或 start/end/text 字典；重叠镜头以最终时间轴为准。"""
    total = _seconds(total_sec)
    if total <= 0 or not isinstance(subtitles, (list, tuple)) or not isinstance(shot_starts, (list, tuple)):
        raise ValueError("需要有效的成片时长、字幕列表和切点列表")
    starts = [_seconds(t) for t in shot_starts]
    if starts and (starts[-1] >= total or any(b <= a for a, b in zip(starts, starts[1:]))):
        raise ValueError("成片切点必须按时间递增且位于片内")
    cues = []
    for item in subtitles:
        if isinstance(item, dict):
            a, b, text = item.get("start"), item.get("end"), item.get("text")
        elif isinstance(item, (list, tuple)) and len(item) == 3:
            a, b, text = item
        else:
            raise ValueError("字幕缺少起止时间或文本")
        start, end = _seconds(a), _seconds(b)
        if start >= end or start >= total or not isinstance(text, str) or not text.strip():
            raise ValueError("字幕时间范围或文本无效")
        cues.append({
            "start_sec": round(start, 3), "end_sec": round(min(total, end), 3),
            "shot_idx": bisect_right(starts, start) or None, "text": text.strip(),
        })
    cues.sort(key=lambda cue: cue["start_sec"])
    candidates = opening_candidates(cues, total)
    first = cues[0]["start_sec"] if cues else None
    signal = min(candidates, key=lambda item: item["start_sec"], default=None)
    first_signal = signal["start_sec"] if signal else None
    findings = []
    if first is None:
        findings.append({"code": "visual_review", "severity": "info", "title": "没有可用的对白字幕",
                         "suggestion": "请直接核对画面动作与声音能否交代人物困境。"})
    elif first >= 3 or (first_signal is not None and first_signal >= 6):
        alt = candidates[0] if candidates else None
        suggestion = (
            f"试剪一版把 {alt['start_sec']:.2f} 秒的「{alt['text']}」提前，检查上下文和对手反应是否连贯。"
            if alt else "先静音看前三秒能否看懂人物困境，再试剪对白提前版。"
        )
        findings.append({"code": "late_opening", "severity": "warn", "title": "开场对白或冲突线索偏晚",
                         "shot_idx": cues[0]["shot_idx"], "suggestion": suggestion})
    if cues and total >= 10 and cues[-1]["end_sec"] <= total - 5:
        findings.append({"code": "visual_ending", "severity": "info", "title": "片尾五秒无对白字幕",
                         "suggestion": "核对最后一个动作是否兑现本集问题并留下下一集线索。"})
    return {
        "status": "visual_review" if not cues else ("review" if findings else "measured"),
        "metrics": {
            "opening_basis": "subtitle_timeline", "total_duration_sec": round(total, 3),
            "first_subtitle_sec": first, "first_signal_sec": first_signal,
            "opening_text": " ".join(x["text"] for x in cues if x["start_sec"] < 3),
            "first_cut_sec": starts[1] if len(starts) > 1 else None,
            "subtitle_count": len(cues),
        },
        "findings": findings, "opening_candidates": candidates,
    }


def review_edit_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """旧版没有保存最终 ASS 对白时，按剪辑记录的绝对起点还原字幕时码。"""
    if not isinstance(plan, dict):
        raise ValueError("剪辑记录格式无效")
    starts, clips = plan.get("starts"), plan.get("clips")
    if not isinstance(starts, list) or not isinstance(clips, list) or not clips or len(starts) != len(clips):
        raise ValueError("剪辑记录缺失或切点数量与镜头不一致")
    cues = plan.get("dialogue_cues")
    if cues is None:
        cues = []
        for offset, clip in zip(starts, clips):
            if not isinstance(clip, dict) or not isinstance(clip.get("subtitles"), list):
                raise ValueError("缺少分镜字幕记录")
            for pair in clip["subtitles"]:
                if not isinstance(pair, (list, tuple)) or len(pair) != 3:
                    raise ValueError("分镜字幕格式错误")
                a, b, text = pair
                cues.append((_seconds(offset) + _seconds(a), offset + _seconds(b), text))
    report = review_final_cut(cues, total_sec=plan.get("total"), shot_starts=starts)
    report["metrics"]["opening_basis"] = "rendered_ass" if "dialogue_cues" in plan else "edit_plan"
    return report
