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
    for key in ("location", "color_group", "scene_idx", "source_scene_idx"):
        if left.get(key) and right.get(key) and left[key] != right[key]:
            return False
    return True


def framing_fault(shot: dict, dynamics: dict) -> str:
    """只拦截明确固定机位上的极端镜头失控变焦（>2.2倍），不再误杀正常人物前倾、走近或影视运镜。"""
    beats = shot.get("beats") or [shot]
    gnm = dynamics.get("gnm_face") or {}
    if len(beats) != 1 or dynamics.get("skipped") or gnm.get("skipped"):
        return ""
    beat = beats[0]
    if (shot.get("allow_scale_change") or beat.get("allow_scale_change") or beat.get("no_face")
            or beat.get("scale", shot.get("shot_scale")) in {"two_shot", "ots", "insert", "wide", "medium_wide", "profile", "extreme_closeup"}
            or (beat.get("focus") and beat.get("speaker") and beat["focus"] != beat["speaker"])):
        return ""
    camera = str(beat.get("camera") or beat.get("motion") or shot.get("camera_move") or shot.get("motion") or "")
    explicit = beat.get("max_face_scale_change", shot.get("max_face_scale_change"))
    if re.search(r"locked[-_ ](?:off|static)|固定机位|^static$", camera, re.I):
        mode = "固定机位"
    elif explicit is not None:
        mode = "指定景别"
    else:
        return ""
    limit = float(explicit if explicit is not None else 2.20)
    ratio = float(gnm.get("face_scale_change") or 0)
    if limit > 1 and ratio > limit:
        return f"{mode}人脸占宽变化 {ratio:.2f} 倍，超过 {limit:.2f} 倍，需复核"
    return ""


def lip_frozen_exempt(shot: dict | None) -> bool:
    """画外音/内心独白、无脸镜、双人同框/过肩反打或焦点在倾听者时，单脸口型跟踪不可归罪于当前发言人。"""
    if not isinstance(shot, dict) or not shot:
        return False
    beats = shot.get("beats") or [shot]
    if len(beats) > 1:
        return True
    beat = beats[0] if isinstance(beats[0], dict) else {}
    if (beat.get("no_face") or shot.get("no_face")
            or beat.get("offscreen") or shot.get("offscreen")
            or beat.get("voice_over") or shot.get("voice_over")):
        return True
    scale = str(beat.get("scale") or shot.get("shot_scale") or "").strip().lower()
    if scale in {"ots", "profile", "wide", "medium_wide", "two_shot", "extreme_closeup", "insert"}:
        return True
    cam = str(beat.get("camera") or shot.get("camera") or shot.get("prompt") or "").lower()
    if re.search(r"\b(?:two[- ]shot|over[- ]the[- ]shoulder|ots)\b", cam):
        return True
    if beat.get("focus") and beat.get("speaker") and beat["focus"] != beat["speaker"]:
        return True
    if shot.get("focus") and shot.get("speaker") and shot["focus"] != shot["speaker"]:
        return True
    return False


def acting_faults(shot: dict, dynamics: dict) -> list[str]:
    """单人近景才可把跟踪到的口型归于发言人，双人、反打及画外音/内心独白不套用口型冻结拦截。"""
    beats = shot.get("beats") or [shot]
    if len(beats) != 1 or dynamics.get("skipped"):
        return []
    beat = beats[0]
    scale = str(beat.get("scale") or shot.get("shot_scale") or "").strip().lower()
    if beat.get("no_face") or shot.get("no_face") or scale in {
        "ots", "profile", "wide", "medium_wide", "two_shot", "extreme_closeup", "insert",
    }:
        return []
    if beat.get("focus") and beat.get("speaker") and beat["focus"] != beat["speaker"]:
        return []
    gnm = dynamics.get("gnm_face") or {}
    if gnm.get("skipped"):
        gnm = {}
    faults = []
    spoken = bool(beat.get("line") or shot.get("line") or shot.get("dialogue"))
    lip_exempt = lip_frozen_exempt(shot)
    if gnm.get("face_distortion_flag"):
        faults.append("面部几何失真")
    if spoken and not lip_exempt and gnm.get("lip_frozen_flag"):
        faults.append("对白口型冻结")
    if spoken and (dynamics.get("stiff_flag") or gnm.get("dead_stare_flag")
                   or (gnm.get("flat_expression_flag") and float(gnm.get("expression_liveliness", 1)) < 0.18)):
        faults.append("说话人表演僵硬")
    framing = framing_fault(shot, dynamics)
    if framing:
        faults.append(framing)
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
    pending = bool(record.get("review_pending")) or vlm_qc.review_pending(vision) or vlm_qc.review_pending(audio)
    if pending:
        reasons.append("在线质检未完成，待复核")
    missing = vlm_qc.unverified_events(shot, vision)
    if missing:
        # 新评明确判失败时允许自动重拍；旧报告没有逐项证据时只能待复核。
        reasons.append("缺少必达动作证据：" + "、".join(missing))
        if vision.get("events_ok") is not False:
            pending = True
    if vision and not vlm_qc.review_passed(vision):
        reasons.append("画面质检未通过")
    if audio and not vlm_qc.review_passed(audio):
        reasons.append("ASR 台词未达标")
    reasons.extend(acting_faults(shot, dynamics))
    if record.get("qc_failed") and not reasons:
        reasons.append("原质检标记未通过，需重新评分")
    passed = bool(judge.get("passed", not record.get("qc_failed"))) and not reasons
    return {**record, "shot": idx, "qc_failed": not passed, "review_pending": pending,
            "judge": {**judge, "passed": passed, "reasons": list(dict.fromkeys(reasons))}}


def correction(record: dict) -> str:
    parts = [str((record.get(k) or {}).get("fix_hint") or "") for k in ("vlm", "asr")]
    reasons = " ".join(record.get("judge", {}).get("reasons") or [])
    if "人脸占宽变化" in reasons:
        parts.append(vlm_qc.FRAMING_CORRECTION)
    if "口型冻结" in reasons or "表演僵硬" in reasons:
        parts.append("Articulate each word visibly. React to the other person's action with a natural change in expression.")
    return " ".join(p for p in parts if p)


def protected_timing(shot: dict) -> bool:
    """已指定时序或镜尾必须展示动作时，自动剪辑与踩点都不抢画面。"""
    beats = shot.get("beats") or []
    if len(beats) > 1:
        return True
    for item in [shot, *beats]:
        if any(item.get(k) for k in ("must_show_events", "prop_state", "foley_cues", "continue_action")):
            return True
        if any(float(item.get(k) or 0) > 0 for k in ("trim_head", "trim_tail", "trim_start", "trim_end")):
            return True
    return False


def reaction_shift(current: dict, following: dict, duration: float, next_duration: float,
                   speech_end: float | None, fps: float) -> float:
    """只在确认有尾音的同场对白上提前切入无词反应，不移动原音。"""
    if not same_scene(current, following) or min(duration, next_duration) < 1.2:
        return 0.0
    if protected_timing(current) or protected_timing(following):
        return 0.0
    bridge = str(current.get("audio_bridge") or "").strip().lower()
    if bridge in ("hard", "none", "jcut"):
        return 0.0
    beat = (following.get("beats") or [following])[0]
    if following.get("reaction_cut") is False or beat.get("reaction_cut") is False:
        return 0.0
    if following.get("no_face") or beat.get("no_face"):
        return 0.0
    if any(x.get("line") or x.get("dialogue") or x.get("dialogue_lines") or x.get("lip_sync")
           for x in (following, beat)):
        return 0.0
    if not (current.get("line") or current.get("dialogue") or current.get("lip_sync")):
        return 0.0
    listener = (beat.get("focus") and beat.get("focus") != current.get("speaker")
                and beat.get("scale") in ("closeup", "medium"))
    if not (following.get("reaction_cut") or beat.get("reaction_cut") or listener
            or bridge in ("lcut", "jlcut") or following.get("lip_sync") is False):
        return 0.0
    if speech_end is None or not 0 < speech_end <= duration + 0.1 or fps <= 0:
        return 0.0
    pad = max(0.0, duration - speech_end)
    shift = min(pad + float(current.get("lcut_sec", 0.42)), duration * 0.32, next_duration * 0.55)
    if shift < pad + 0.12:
        return 0.0
    return round(shift * fps) / fps


def _approved_reactions(edits: list[dict], shots: list[dict], durations: list[float], fps: int) -> dict:
    """先校验完整清单，防止错镜、重复或不合法的时间被局部应用。"""
    if not isinstance(edits, list):
        raise ValueError("剧情版反应剪辑清单损坏")
    pairs = {(a["idx"], b["idx"]): i for i, (a, b) in enumerate(zip(shots, shots[1:]))}
    planned = {}
    last = -2
    for edit in edits:
        try:
            i = pairs[(edit["from"], edit["to"])]
            cut, end, overlap = (float(edit[k]) for k in ("cut_sec", "voice_end_sec", "overlap_sec"))
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError("剧情版反应剪辑镜号或时间不匹配") from exc
        if (i <= last + 1 or not 0.5 <= cut < end <= durations[i] + 0.1
                or not 0 < overlap < durations[i + 1]
                or abs(cut + overlap - durations[i]) > 1 / fps + 0.001):
            raise ValueError(f"镜{edit['from']} 与剧情版反应剪辑切点不一致")
        planned[i] = (cut, end)
        last = i
    return planned


def cut_to_reactions(ff: str, fp: str, work: Path, shots: list[dict], segments: list[str],
                     durations: list[float], subtitles: list, fps: int, crf: int,
                     approved_edits: list[dict] | None = None, *, cache=False, preset="medium",
                     threads=2, audio_segments=None) -> list[dict]:
    """仅裁画面。确认版按原切点逐帧重放，包括完全没有切点的版本。"""
    import hashlib

    edits = []
    approved = None if approved_edits is None else _approved_reactions(approved_edits, shots, durations, fps)
    for i, (cur, nxt) in enumerate(zip(shots, shots[1:])):
        original = durations[i]
        if approved is not None:
            if i not in approved:
                continue
            target, end = approved[i]
        else:
            end = subtitles[i][-1][1] if subtitles[i] else None
            shift = reaction_shift(cur, nxt, original, durations[i + 1], end, fps)
            if not shift:
                continue
            target = original - shift
        if not vid.has_audio(work / (audio_segments or segments)[i], ff, fp):
            if approved is not None:
                raise ValueError(f"镜{cur['idx']} 缺少剧情版反应剪辑的原声")
            continue
        dest = work / f"reaction_{i:03d}.mp4"
        if cache:
            sig = hashlib.sha256(f"{segments[i]}:{target:.3f}:{fps}:{crf}".encode()).hexdigest()[:16]
            dest = work / f"_lcutv_{i:02d}_{sig}.mp4"
        if not cache or not dest.is_file() or dest.stat().st_size <= 8192:
            vid.trim_clip_video_end(ff, work / segments[i], dest, target, crf=crf, preset=preset, threads=threads)
        actual = float(vid.probe_duration(dest, ff, fp) or 0)
        if not 0 < actual < original or abs(actual - target) > (0.5 if approved is not None else 1.5) / fps:
            raise RuntimeError(f"镜{cur['idx']} 反应剪辑帧长异常")
        durations[i], segments[i] = actual, dest.name
        edits.append({"from": cur["idx"], "to": nxt["idx"], "cut_sec": round(actual, 3),
                      "voice_end_sec": round(end, 3), "overlap_sec": round(original - actual, 3)})
    return edits


def timeline_shots(shots: list[dict], count: int, kept_indices=None) -> list[dict]:
    """给缺少制片镜号的演播台分镜编号，不跨过缺片拼接对白。"""
    out = []
    for i in range(count):
        idx = int(kept_indices[i]) if kept_indices else i + 1
        shot = shots[idx - 1] if 1 <= idx <= len(shots) else {}
        item = {**(shot if isinstance(shot, dict) else {}), "idx": idx}
        if i and idx != out[-1]["idx"] + 1:
            item["break_continuity"] = True
        out.append(item)
    return out


def relative_subtitles(subtitles, durations):
    """把未剪前的全局字幕按原镜头分组，尾词作为反应剪辑的时间依据。"""
    from bisect import bisect_right
    from itertools import accumulate

    starts = list(accumulate(durations, initial=0.0))
    groups = [[] for _ in durations]
    for start, end, text in subtitles or []:
        i = bisect_right(starts, start + 0.001) - 1
        if 0 <= i < len(groups):
            groups[i].append((start - starts[i], end - starts[i], text))
    return groups


def retime_cues(cues, before, after, pauses=None):
    """原镜头归属只判定一次，字幕、停顿点和贴片跟随实际切点等量前移。"""
    from bisect import bisect_right
    from itertools import accumulate

    if not cues or before == after:
        return cues, pauses
    starts = list(accumulate(before, initial=0.0))[:-1]
    offsets = list(accumulate((old - new for old, new in zip(before, after)), initial=0.0))
    out = []
    shifted = [] if pauses is not None else None
    for n, (start, end, text) in enumerate(cues):
        i = max(0, bisect_right(starts, start + 0.001) - 1)
        delta = offsets[i]
        out.append((max(0.0, start - delta), max(0.1, end - delta), text))
        if shifted is not None:
            times = pauses[n] if n < len(pauses) else []
            shifted.append([max(0.0, t - delta) for t in times or []])
    return out, shifted
