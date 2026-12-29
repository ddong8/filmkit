"""主力生产流水线纯函数质检与候选评判模块（v6.2.1 从 production.py 拆分独立）。"""
from __future__ import annotations

from typing import Any

# ---------------------------------------------------------------- 质检选片（纯函数，便于测试）
def judge_candidate(
    shot: dict[str, Any],
    identity: dict[str, Any],
    face_keys: list[str],
    *,
    vlm_ok: bool,
    asr_ok: bool,
    events_ok: bool = True,
    missing_events: list[str] | None = None,
    costar_min_id: float = 0.50,
    presence_min: float = 0.60,
    allow_cinematic_push_in: bool | None = None,
) -> dict[str, Any]:
    """判一条候选是否合格：ASR、画面质检都过，主角色像本人，同框配角也像且在画合理。

    景别自适应与双人同框智能区分（v3.2.1）：
    - 无脸道具大特写（extreme_closeup / no_face / face_keys 为空）：跳过人脸相似度校验，避免误杀插入特写；
    - 广角全景/中远景（wide / medium_wide）：小脸自动放宽至 min(min_id, 0.52) 与 presence >= 0.40；
    - 过肩正反打（ots）：忽略 ots_foreground_refs 前景背影，3/4 侧脸主讲人门禁放宽至 min(min_id, 0.62)；
    - 双人顺滑推近：未设置 lock_two_shot=True 时，开场副角色清晰入画且主讲人稳健在画，则视为电影感推近放行。
    """
    from filmkit import cinematography as cine

    scale = cine.infer_shot_scale(shot)
    per_ref = identity.get("per_ref") or []
    by_key = {face_keys[i]: per_ref[i] for i in range(min(len(face_keys), len(per_ref)))}
    reasons: list[str] = []
    primary = by_key.get(face_keys[0]) if face_keys else None
    primary_mean = float((primary or {}).get("mean") or 0.0)
    primary_pres = float((primary or {}).get("presence") or 0.0)
    skip_face_for_scale = (
        bool(shot.get("no_face"))
        or bool(shot.get("offscreen") or shot.get("voice_over"))
        or (scale == "extreme_closeup" and not shot.get("arcface_ref"))
        or (not face_keys)
    )
    id_no_face = bool(identity.get("no_face_detected")) or (
        not bool(identity.get("skipped"))
        and identity.get("detected_frames") is not None
        and int(identity.get("detected_frames") or 0) == 0
    )
    id_skipped = (bool(identity.get("skipped")) and not id_no_face) or skip_face_for_scale
    base_min_id = float(shot.get("min_id", 0.72))
    if scale in ("wide", "medium_wide"):
        min_id = min(base_min_id, 0.52)
        eff_presence_min = min(presence_min, 0.40)
        eff_costar_min = min(costar_min_id, 0.42)
    elif scale == "two_shot":
        min_id = min(base_min_id, 0.55)
        eff_presence_min = min(presence_min, 0.45)
        eff_costar_min = min(costar_min_id, 0.44)
    elif scale == "ots":
        min_id = min(base_min_id, 0.62)
        eff_presence_min = min(presence_min, 0.55)
        eff_costar_min = min(costar_min_id, 0.45)
    else:
        min_id = base_min_id
        eff_presence_min = presence_min
        eff_costar_min = costar_min_id

    lock_two_shot = bool(shot.get("lock_two_shot", False))
    if allow_cinematic_push_in is None:
        allow_cinematic_push_in = (not lock_two_shot) and bool(shot.get("allow_push_in", True))
    cinematic_push_in = False

    if not asr_ok:
        reasons.append("ASR 台词未达标")
    if not events_ok:
        miss_list = [str(x).strip() for x in (missing_events or []) if str(x).strip()]
        reasons.append("未演出必达物理动作：" + "、".join(miss_list) if miss_list else "未演出必达物理动作")
    if not vlm_ok:
        reasons.append("画面质检未通过")
    if not id_skipped and primary is not None:
        if primary_mean < min_id:
            reasons.append(f"主角色[{face_keys[0]}]相似度 {primary_mean:.3f} < {min_id:.2f}")
        for k in face_keys:
            pr = by_key.get(k) or {}
            if pr.get("no_face_detected") or (not pr.get("skipped") and pr.get("detected_frames") == 0):
                reasons.append(f"角色[{k}]0帧检出人脸")
                continue
            if pr.get("skipped"):
                reasons.append(f"角色[{k}]没检测到脸")
                continue
            mean_v = float(pr.get("mean") or 0.0)
            pres_v = float(pr.get("presence") or 0.0)
            if k != face_keys[0]:
                # 检查是否属于「开场双人建立 + 后半段顺滑推近主讲人特写」
                per_frame = [float(x) for x in (pr.get("per_frame") or []) if x is not None]
                opening_peak = max(per_frame[:2]) if per_frame else float(pr.get("max") or 0.0)
                is_push_in = (
                    allow_cinematic_push_in
                    and primary_mean >= min_id
                    and primary_pres >= 0.80
                    and opening_peak >= eff_costar_min
                    and pres_v >= 0.20
                )
                if is_push_in:
                    cinematic_push_in = True
                    continue
                if mean_v < eff_costar_min:
                    reasons.append(f"同框角色[{k}]相似度 {mean_v:.3f} < {eff_costar_min:.2f}")
            if pres_v < eff_presence_min:
                reasons.append(f"角色[{k}]只在 {pres_v * 100:.0f}% 的抽帧里出现（被挤出画面）")
    return {
        "passed": not reasons,
        "reasons": reasons,
        "primary_mean": round(primary_mean, 4),
        "cinematic_push_in": cinematic_push_in,
        "shot_scale": scale,
    }


def _beat_for_pb(shot: dict[str, Any], pb: dict[str, Any]) -> dict[str, Any]:
    beats = list(shot.get("beats") or [])
    bi = int(pb.get("beat") or 0)
    return beats[bi - 1] if 1 <= bi <= len(beats) else {}


def _is_beat_face_exempt(shot: dict[str, Any], pb: dict[str, Any]) -> bool:
    """无脸镜、远景/中远景或画外音/内心独白豁免正脸 ArcFace 硬否决。"""
    beat = _beat_for_pb(shot, pb)
    scale = str(pb.get("scale") or beat.get("scale") or shot.get("shot_scale") or "").strip().lower()
    if scale in ("wide", "medium_wide"):
        return True
    if bool(pb.get("no_face") or beat.get("no_face") or shot.get("no_face")):
        return True
    if bool(
        pb.get("offscreen") or beat.get("offscreen") or shot.get("offscreen")
        or pb.get("voice_over") or beat.get("voice_over") or shot.get("voice_over")
    ):
        return True
    return False


def _pb_is_no_face_detected(pb: dict[str, Any]) -> bool:
    return bool(pb.get("no_face_detected")) or (
        not bool(pb.get("skipped"))
        and pb.get("detected_frames") is not None
        and int(pb.get("detected_frames") or 0) == 0
    )


def judge_scene_candidate(
    shot: dict[str, Any],
    scene_ident: dict[str, Any],
    *,
    vlm_ok: bool,
    asr_ok: bool,
    events_ok: bool = True,
    missing_events: list[str] | None = None,
) -> dict[str, Any]:
    """整场戏判定：按镜头分段查脸（每段只查该镜的主体角色），远景小脸自动放宽；0 帧检出人脸必须拦截；全部镜头达标 + ASR + 画面质检才算合格。"""
    reasons: list[str] = []
    if not asr_ok:
        reasons.append("ASR 台词未达标")
    if not events_ok:
        miss = [str(x).strip() for x in (missing_events or []) if str(x).strip()]
        reasons.append("未演出必达物理动作：" + "、".join(miss) if miss else "未演出必达物理动作")
    if not vlm_ok:
        reasons.append("画面质检未通过")
    base_min = float(shot.get("min_id", 0.65))
    means: list[float] = []
    for pb in scene_ident.get("per_beat") or []:
        pb_no_face_det = _pb_is_no_face_detected(pb)
        if pb.get("skipped") and not pb_no_face_det:
            continue
        scale = str(pb.get("scale") or "").strip().lower()
        eyeline = str(pb.get("eyeline") or "").strip().lower()
        mean_v = float(pb.get("mean") or 0.0)
        pres_v = float(pb.get("presence") or 0.0)
        if mean_v > 0.0:
            means.append(mean_v)
        # 28mm/35mm 远景/中远景、无脸道具镜或画外音镜不做正脸 ArcFace 硬否决
        if _is_beat_face_exempt(shot, pb):
            continue
        if pb_no_face_det:
            means.append(0.0)
            reasons.append(f"镜{pb['beat']}[{pb['key']}]0帧检出人脸（presence=0.0，无人或严重脱画）")
            continue
        min_id = float(pb.get("min_id") or base_min)
        pres_min = 0.5
        if scale == "two_shot":
            min_id = min(min_id, 0.38)
            pres_min = 0.34
        elif scale == "ots" or eyeline in ("off_left", "off_right", "profile_left", "profile_right", "each_other", "near_axis"):
            # 3/4 侧脸与过肩反打比对正面定妆照时 ArcFace 天然低 0.12~0.18，避免偏袒僵硬正脸死盯镜头
            min_id = min(min_id, 0.48)
        elif scale == "medium":
            min_id = min(min_id, 0.54)
        if pres_v < pres_min:
            reasons.append(f"镜{pb['beat']}[{pb['key']}]只在 {pres_v * 100:.0f}% 的抽帧里露脸")
        elif mean_v < min_id:
            reasons.append(f"镜{pb['beat']}[{pb['key']}]相似度 {mean_v:.3f} < {min_id:.2f}")
        cs_id_floor = 0.32 if scale == "two_shot" else 0.40
        for cs in pb.get("costars") or []:
            cs_no_face_det = _pb_is_no_face_detected(cs)
            if cs.get("skipped") and not cs_no_face_det:
                continue
            if cs_no_face_det:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]0帧检出人脸")
                continue
            cs_pres = float(cs.get("presence") or 0.0)
            cs_mean = float(cs.get("mean") or 0.0)
            if cs_pres < 0.34:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]只在 {cs_pres * 100:.0f}% 的抽帧里露脸")
            elif cs_mean < cs_id_floor:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]相似度 {cs_mean:.3f} < {cs_id_floor:.2f}")
    return {
        "passed": not reasons,
        "reasons": reasons,
        "primary_mean": round(min(means), 4) if means else 0.0,
        "beat_mean": round(sum(means) / len(means), 4) if means else 0.0,
        "cinematic_push_in": False,
        "shot_scale": "scene",
    }


