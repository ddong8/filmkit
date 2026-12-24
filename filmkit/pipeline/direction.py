"""同场接续、单镜表演复核与对白反应剪辑。"""
from __future__ import annotations

import re
from pathlib import Path

from filmkit import video as vid
from filmkit.pipeline import vlm_qc


def continuity_key(shot: dict) -> str:
    """兼容旧导出脚本的 ..._s01_b03，地点相同不等于同一场。"""
    if shot.get("continuity_id"):
        return str(shot["continuity_id"]).strip()
    return re.sub(r"(_s\d+)_b\d+$", r"\1", str(shot.get("scene_id") or "").strip())


def same_scene(left: dict, right: dict) -> bool:
    if right.get("break_continuity") or right.get("chain_prev") is False:
        return False
    first, second = continuity_key(left), continuity_key(right)
    if (first or second) and first != second:
        return False
    for key in ("location", "color_group"):
        if left.get(key) and right.get(key) and left[key] != right[key]:
            return False
    return True


def acting_faults(shot: dict, dynamics: dict) -> list[str]:
    """单人近景才可把跟踪到的口型归于发言人，双人和反打不套用。"""
    beats = shot.get("beats") or [shot]
    if len(beats) != 1 or dynamics.get("skipped"):
        return []
    beat = beats[0]
    if beat.get("no_face") or beat.get("scale", shot.get("shot_scale")) in {
        "ots", "profile", "wide", "two_shot", "extreme_closeup", "insert",
    }:
        return []
    if beat.get("focus") and beat.get("speaker") and beat["focus"] != beat["speaker"]:
        return []
    gnm = dynamics.get("gnm_face") or {}
    if gnm.get("skipped"):
        gnm = {}
    faults = []
    spoken = bool(beat.get("line") or shot.get("line") or shot.get("dialogue"))
    if gnm.get("face_distortion_flag"):
        faults.append("面部几何失真")
    if spoken and gnm.get("lip_frozen_flag"):
        faults.append("对白口型冻结")
    if spoken and (dynamics.get("stiff_flag") or gnm.get("dead_stare_flag")
                   or (gnm.get("flat_expression_flag") and float(gnm.get("expression_liveliness", 1)) < 0.18)):
        faults.append("说话人表演僵硬")
    camera = str(beat.get("camera") or shot.get("camera_move") or "")
    locked = re.search(r"locked[- ]off|stationary distance|固定机位|^static$", camera, re.I)
    limit = float(shot.get("max_face_scale_change", 2.0))
    ratio = gnm.get("face_scale_change")
    if locked and ratio and limit > 1 and ratio > limit and not shot.get("allow_scale_change"):
        faults.append(f"固定机位人脸占宽变化 {ratio:.2f} 倍，需复核")
    return faults


def review_take(shot: dict, record: dict) -> dict:
    """对历史/新素材统一认定待复核，原始评分保留在 vlm/asr 供审计。"""
    idx = shot.get("idx", record.get("shot"))
    vision = record.get("vlm") or {}
    audio = record.get("asr") or {}
    judge = record.get("judge") or {}
    dynamics = record.get("dynamics") or {}
    valid = all(isinstance(item, dict) for item in (vision, audio, judge, dynamics))
    reasons = (judge.get("reasons") or []) if valid else []
    # 旧版可以只有 qc_failed 布尔值。没有明确结论的空记录不能沿用缺省通过。
    if (not valid or not isinstance(judge.get("passed", record.get("qc_failed")), bool)
            or not isinstance(dynamics.get("gnm_face") or {}, dict)
            or not isinstance(reasons, list) or not all(isinstance(reason, str) for reason in reasons)
            or str(record.get("shot", idx)) != str(idx)):
        return {**record, "shot": idx, "qc_failed": True, "review_pending": True,
                "judge": {"passed": False, "reasons": ["质检记录缺失、损坏或镜号不符，待复核"]}}
    reasons = list(reasons)
    pending = vlm_qc.review_pending(vision) or vlm_qc.review_pending(audio)
    if pending:
        reasons.append("在线质检未完成，待复核")
    if vision and not vlm_qc.review_passed(vision):
        reasons.append("画面质检未通过")
    if audio and not vlm_qc.review_passed(audio):
        reasons.append("ASR 台词未达标")
    reasons.extend(acting_faults(shot, dynamics))
    passed = bool(judge.get("passed", not record.get("qc_failed"))) and not reasons
    return {**record, "shot": idx, "qc_failed": not passed, "review_pending": pending,
            "judge": {**judge, "passed": passed, "reasons": list(dict.fromkeys(reasons))}}


def correction(record: dict) -> str:
    parts = [str((record.get(k) or {}).get("fix_hint") or "") for k in ("vlm", "asr")]
    reasons = " ".join(record.get("judge", {}).get("reasons") or [])
    if "固定机位" in reasons:
        parts.append("Keep the subject at a constant distance and size, both shoulders in frame throughout.")
    if "口型冻结" in reasons or "表演僵硬" in reasons:
        parts.append("Articulate each word visibly. React to the other person's action with a natural change in expression.")
    return " ".join(p for p in parts if p)


def reaction_shift(current: dict, following: dict, duration: float, next_duration: float,
                   speech_end: float | None, fps: float) -> float:
    """在最后一个词结束前换画面，原声音轨从原起点完整播放。"""
    if not same_scene(current, following) or min(duration, next_duration) < 1.2:
        return 0.0
    if str(current.get("audio_bridge", "")).lower() in ("hard", "none", "jcut"):
        return 0.0
    if following.get("reaction_cut") is False or len(following.get("beats") or []) > 1:
        return 0.0
    if following.get("line") or following.get("dialogue") or following.get("lip_sync"):
        return 0.0
    if not (current.get("line") or current.get("dialogue") or current.get("lip_sync")):
        return 0.0
    if speech_end is not None and not 0 < speech_end <= duration + 0.1:
        return 0.0
    pad = max(0.0, duration - (speech_end or duration))
    shift = min(pad + float(current.get("lcut_sec", 0.42)), duration * 0.32, next_duration * 0.55)
    if shift < pad + 0.12:
        return 0.0
    return round(shift * fps) / fps


def cut_to_reactions(ff: str, fp: str, work: Path, shots: list[dict], segments: list[str],
                     durations: list[float], subtitles: list, fps: int, crf: int) -> list[dict]:
    """仅裁画面，调用端保留对白段原音轨、原声长。返回镜号与时间供复核。"""
    edits = []
    for i, (cur, nxt) in enumerate(zip(shots, shots[1:])):
        beat = (nxt.get("beats") or [nxt])[0]
        if not (nxt.get("reaction_cut") or cur.get("audio_bridge") in ("lcut", "jlcut")
                or (beat.get("focus") and beat.get("focus") != cur.get("speaker") and beat.get("scale") in ("closeup", "medium"))):
            continue
        if len(cur.get("beats") or []) > 1 or nxt.get("foley_cues") or cur.get("foley_cues"):
            continue
        end = subtitles[i][-1][1] if subtitles[i] else None
        if end is None:
            continue
        shift = reaction_shift(cur, nxt, durations[i], durations[i + 1], end, fps)
        if not shift or not vid.has_audio(work / segments[i], ff, fp):
            continue
        original = durations[i]
        dest = work / f"reaction_{i:03d}.mp4"
        vid.trim_clip_video_end(ff, work / segments[i], dest, original - shift, crf=crf)
        actual = float(vid.probe_duration(dest, ff, fp) or 0)
        if abs(actual - (original - shift)) > 1.5 / fps:
            raise RuntimeError(f"镜{cur['idx']} 反应剪辑帧长异常")
        durations[i], segments[i] = actual, dest.name
        edits.append({"from": cur["idx"], "to": nxt["idx"], "cut_sec": round(actual, 3),
                      "voice_end_sec": round(end, 3), "overlap_sec": round(original - actual, 3)})
    return edits
