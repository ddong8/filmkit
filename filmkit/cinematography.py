"""电影级多景别分镜语法、反站桩质检门禁与跨集换装/多场景首帧解耦引擎（v3.2.0）。

根治“每集都是 85mm 平视正脸站桩念词、同套西装穿到底、暗墙背景拍到底”的模板化问题：
1) audit_storyboard_diversity(shots): 量化审计单集分镜的景别多样性、机位角度变化、长短镜节奏变化、
   非正脸/过肩视线比例、以及连续重复景别拦截；
2) compare_episode_blueprints(prev_shots, cur_shots): 跨集防套路检测，拦截续集照抄上一集角色出场顺序、
   景别节奏或同服装同场景；
3) compile_shot_cinematography(shot): 把结构化字段（shot_scale / camera_angle / camera_move / eyeline /
   lens_mm / location / outfit / lighting）编译成精确的电影摄影指令，杜绝所有镜头退化成 85mm 站桩报幕；
4) enforce_storyboard_diversity(shots): 对 AI 拆镜输出做确定性反站桩纠偏（若连续 3 镜相同景别或全员等长 5s，
   自动插入 wide 建立 / ots 过肩 / closeup 反应 / extreme_closeup 道具特写与长短镜节奏）。
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

SHOT_SCALE_LENS: dict[str, tuple[str, str]] = {
    "wide": (
        "28mm wide-angle cinema prime lens",
        "wide establishing composition revealing architectural depth, full body blocking, foreground-to-background spatial staging and real environmental atmosphere",
    ),
    "medium_wide": (
        "35mm cinema prime lens",
        "medium-wide 3/4 framing showing character body posture, surrounding space, doorway/corridor depth and purposeful movement",
    ),
    "two_shot": (
        "35mm cinema prime lens at f/2.2",
        "dynamic vertical two-shot staging two characters together in the same frame with authentic physical interaction while angling the active speaker's face clearly toward the camera",
    ),
    "medium": (
        "50mm cinema prime lens",
        "natural cinema medium shot from waist up with organic spatial depth and authentic blocking",
    ),
    "ots": (
        "50mm cinema prime lens at f/2.0",
        "authentic Over-The-Shoulder (OTS) film coverage anchored by the listener's softly defocused shoulder/back-of-head on the foreground frame edge while sharp focus locks onto the speaking character across the 180-degree axis",
    ),
    "closeup": (
        "85mm telephoto cinema prime lens at f/1.8",
        "intimate dramatic close-up focusing on micro-expressions, subtle eye shifts and authentic emotional nuance",
    ),
    "extreme_closeup": (
        "100mm macro cinema prime lens at f/2.8",
        "tactile cinematic insert extreme close-up highlighting hands, props, eyes, or decisive physical action (strictly zero garbled text)",
    ),
}

CAMERA_ANGLE_DIRECTIVES: dict[str, str] = {
    "eye_level": "natural eye-level camera placement",
    "low_angle": "subtle heroic low-angle camera tilted gently upward to convey commanding power and stature",
    "high_angle": "slight high-angle camera looking subtly downward to convey vulnerability, isolation, or cornered pressure",
    "dutch": "subtle 8-degree Dutch tilt framing to heighten psychological tension and shock",
    "over_shoulder": "angled 45-degree Over-The-Shoulder conversational camera placement",
}

CAMERA_MOVE_DIRECTIVES: dict[str, str] = {
    "locked_static": "locked-off tripod shot with zero forward push-in or zoom, holding completely stationary camera distance from first to last frame while character blocking carries the tension",
    "static": "locked-off steady tripod framing with zero forward push-in or zoom drift, keeping identical framing distance from start to finish",
    "rack_focus": "stationary camera with zero forward push-in, executing a crisp shallow-depth rack focus shifting smoothly from foreground prop or silhouette onto the character's eyes",
    "truck_left": "the camera trucks smoothly left with medium amplitude at steady speed parallel to the subject, revealing background depth while maintaining constant distance with zero push-in",
    "truck_right": "the camera trucks smoothly right with medium amplitude at steady speed parallel to the subject, passing foreground elements to open the space while maintaining constant distance with zero push-in",
    "dolly_out": "the camera pulls steadily backward with medium amplitude at measured speed, widening from the character to reveal the surrounding space and physical stakes",
    "pull_out": "the camera pulls steadily backward with medium amplitude at measured speed, widening from the character to reveal the surrounding space and physical stakes",
    "zoom_out": "the camera pulls steadily backward with medium amplitude at measured speed, widening the composition to reveal environmental context",
    "pan_left": "the camera pans smoothly left with medium amplitude at steady speed on a fluid tripod head, following action across the frame with zero forward zoom",
    "pan_right": "the camera pans smoothly right with medium amplitude at steady speed on a fluid tripod head, sweeping across the room to land on the reaction with zero forward zoom",
    "pan": "the camera pans smoothly horizontally with medium amplitude at steady speed on a fluid head, connecting characters across the space with zero forward push-in",
    "pedestal_up": "the camera pedestals smoothly upward with medium amplitude at steady speed, rising from low detail to eye-level framing with zero forward push-in",
    "pedestal_down": "the camera pedestals smoothly downward with medium amplitude at steady speed, descending from the space onto decisive hand action or props without zooming forward",
    "arc_orbit": "the camera orbits smoothly in a subtle constant-distance arc around the subject with small amplitude at steady speed, shifting background parallax without pushing closer",
    "tracking": "fluid Steadicam lateral tracking shot matching the character's stride with constant framing distance and zero creeping zoom-in",
    "handheld": "grounded eye-level handheld camera holding consistent distance with subtle organic breathing and zero creeping forward push-in",
    "whip_pan": "crisp motivated horizontal whip-pan snapping cleanly across the room onto the decisive reaction without zooming in",
    "dolly_in": "the camera pushes in deliberately with small amplitude at slow speed toward the character's eyes for peak dramatic emphasis",
}

EYELINE_DIRECTIVES: dict[str, str] = {
    "near_axis": "direct front-facing camera alignment: character's full front face, nose bridge, shoulders and both eyes face squarely straight toward the camera lens (0-degree frontal facing while speaking), with bright eye catchlights, living micro-expressions and natural blinking",
    "off_left": "character looks naturally toward screen-left at their scene partner along the 180-degree axis with clear 3/4-front facial readability, vivid eye catchlights and natural blinking",
    "off_right": "character looks naturally toward screen-right at their scene partner along the 180-degree axis with clear 3/4-front facial readability, vivid eye catchlights and natural blinking",
    "profile_left": "3/4 side-angle facing screen-left engaging their opponent in space with clear jawline and eye readability",
    "profile_right": "3/4 side-angle facing screen-right engaging their opponent in space with clear jawline and eye readability",
    "at_prop": "eyes focused naturally downward on the physical prop/action before glancing squarely up toward the camera with a sharp reaction",
    "to_camera": "direct confident front-facing eye contact looking squarely straight into the camera lens (0-degree straight-on full front face and both eyes aligned directly onto the camera lens), bright eye catchlights, vivid living micro-expressions and natural blinking",
    "each_other": "characters engage in genuine dramatic confrontation while keeping clear frontal facial readability toward the camera lens",
}

# 建议景别对应的 H3 推荐帧数（24fps）：打破全员死板 141 帧（5.8s）
RECOMMENDED_LENGTH_BY_SCALE: dict[str, int] = {
    "wide": 97,             # ~4.0s 环境建立 / 出场走位
    "medium_wide": 121,     # ~5.0s 中远景动作推进
    "two_shot": 141,        # ~5.9s 双人同框飙戏交锋
    "ots": 121,             # ~5.0s 过肩对切交锋
    "medium": 133,          # ~5.5s 标准对白
    "closeup": 109,         # ~4.5s 紧迫情绪特写
    "extreme_closeup": 73,  # ~3.0s 凌厉动作/道具/反应快切
}


def infer_shot_scale(shot: dict[str, Any]) -> str:
    raw = str(shot.get("shot_scale") or "").strip().lower()
    if raw in SHOT_SCALE_LENS:
        return raw
    txt = (str(shot.get("action") or "") + " " + str(shot.get("prompt") or "")).lower()
    if any(k in txt for k in ("two-shot", "two shot", "双人同框", "二人同框", "同框")):
        return "two_shot"
    if any(k in txt for k in ("over-the-shoulder", "over the shoulder", "ots", "过肩")):
        return "ots"
    if any(k in txt for k in ("extreme close-up", "macro insert", "detail insert", "大特写", "道具特写")):
        return "extreme_closeup"
    if any(k in txt for k in ("wide establishing", "wide shot", "28mm", "24mm", "全景", "远景")):
        return "wide"
    if any(k in txt for k in ("medium-wide", "35mm", "中远景")):
        return "medium_wide"
    if any(k in txt for k in ("close-up", "closeup", "特写", "近景")):
        return "closeup"
    return "medium"


def infer_camera_angle(shot: dict[str, Any]) -> str:
    raw = str(shot.get("camera_angle") or "").strip().lower()
    if raw in CAMERA_ANGLE_DIRECTIVES:
        return raw
    txt = (str(shot.get("action") or "") + " " + str(shot.get("prompt") or "")).lower()
    if any(k in txt for k in ("low-angle", "low angle", "仰拍")):
        return "low_angle"
    if any(k in txt for k in ("high-angle", "high angle", "俯拍")):
        return "high_angle"
    if any(k in txt for k in ("dutch", "倾斜")):
        return "dutch"
    if any(k in txt for k in ("over-the-shoulder", "ots", "过肩")):
        return "over_shoulder"
    return "eye_level"


def infer_eyeline(shot: dict[str, Any]) -> str:
    raw = str(shot.get("eyeline") or "").strip().lower()
    if raw in EYELINE_DIRECTIVES:
        return raw
    txt = (str(shot.get("action") or "") + " " + str(shot.get("prompt") or "")).lower()
    if any(k in txt for k in ("near-axis", "near axis", "off-lens", "近轴", "贴轴")):
        return "near_axis"
    if any(k in txt for k in ("toward camera-left", "screen-left", "off-camera left")):
        return "off_left"
    if any(k in txt for k in ("toward camera-right", "screen-right", "off-camera right")):
        return "off_right"
    if any(k in txt for k in ("each other", "facing each other", "snap his head", "turns toward her")):
        return "each_other"
    if any(k in txt for k in ("toward camera", "at camera", "into camera")):
        return "to_camera"
    sc = infer_shot_scale(shot)
    ang = infer_camera_angle(shot)
    if sc == "extreme_closeup":
        return "at_prop"
    if sc == "ots" or ang == "over_shoulder":
        return "off_right"
    if sc in ("wide", "medium_wide"):
        return "off_left"
    if sc == "closeup":
        return "near_axis"
    return "to_camera"


def infer_duration_sec(shot: dict[str, Any]) -> float:
    if shot.get("duration") is not None:
        try:
            v = float(shot["duration"])
            if v > 0:
                return round(v, 2)
        except Exception:
            pass
    length = int(shot.get("length") or 141)
    return round(length / 24.0, 2)


def is_no_face_shot(shot: dict[str, Any]) -> bool:
    """判定镜头是否为无脸道具/动作微距插入镜（避免人物皮肤/眼神词汇污染导致 H3 擅自切到人脸）。"""
    if bool(shot.get("no_face")):
        return True
    line = str(shot.get("line") or shot.get("dialogue") or "").strip()
    return (
        infer_shot_scale(shot) == "extreme_closeup"
        and not str(shot.get("speaker") or "").strip()
        and not str(shot.get("arcface_ref") or "").strip()
        and not line
    )


_HUMAN_SKIN_PAREN_RE = re.compile(
    r"\([^)]*(?:skin|facial|face|forehead|oily|plastic smoothing|beauty filter|expression)[^)]*\)",
    re.IGNORECASE,
)
_HUMAN_SKIN_CLAUSE_RE = re.compile(
    r"(?:^|,\s*)[^,]*(?:\bskin\b|\bfacial\b|\bforehead\b|\bplastic smoothing\b|\bbeauty filter\b|\bmicro-expressions?\b)[^,]*",
    re.IGNORECASE,
)

# 人物肤质与光影审美档位（彻底解绑此前全局硬编码的 dry matte + real pores 暗哑写实锁）
PORTRAIT_LOOK_MODES = ("auto", "luminous_fair", "natural_balanced", "gritty_cinema")
_STYLIZED_PRESETS = frozenset({"guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime"})
_GRITTY_STYLE_KWS = (
    "gritty", "weathered", "sun-weathered", "sun-tanned", "bronze skin", "frontier realism",
    "desert storm", "dry matte", "battlefield", "warfare", "粗粝", "边塞", "战损", "泥泞",
)
_BALANCED_PRESETS = frozenset({"costume_drama", "cinematic_documentary", "action_scifi_blockbuster", "feature_film_trailer"})
_HISTORICAL_GENRE_KWS = ("古装", "汉", "唐", "宋", "明", "清", "历史", "边塞", "武侠", "权谋", "战国", "三国", "historical", "costume", "dynasty")


def resolve_portrait_look(
    mode: str = "auto",
    *,
    preset: str = "",
    genre: str = "",
    style_base: str = "",
) -> str:
    """将 portrait_look（auto / luminous_fair / natural_balanced / gritty_cinema）解析为生效档位。

    - 动漫/3D 风格化预设返回 ""（不注入任何真人皮肤词）；
    - auto 模式下：若 style_base 明确要求边塞/粗粝/战损/哑光，自动尊重原片风格走 gritty_cinema；
      古装/纪录片/科幻大片走 natural_balanced；其余现代都市/情感/治愈/爆梗/商业片默认走 luminous_fair（白皙通透柔光审美）。
    """
    p = str(preset or "").strip().lower()
    if p in _STYLIZED_PRESETS:
        return ""
    m = str(mode or "auto").strip().lower()
    if m in ("luminous_fair", "luminous", "porcelain", "fair", "seedance", "kling"):
        return "luminous_fair"
    if m in ("natural_balanced", "natural", "balanced"):
        return "natural_balanced"
    if m in ("gritty_cinema", "gritty", "matte", "raw"):
        return "gritty_cinema"
    sb = str(style_base or "").lower()
    if any(k in sb for k in _GRITTY_STYLE_KWS):
        return "gritty_cinema"
    if p in _BALANCED_PRESETS:
        return "natural_balanced"
    g = str(genre or "").lower()
    if any(k in g for k in _HISTORICAL_GENRE_KWS):
        return "natural_balanced"
    return "luminous_fair"


def video_skin_look_clause(
    mode: str = "auto",
    *,
    preset: str = "",
    genre: str = "",
    style_base: str = "",
    commercial_native: bool = False,
) -> str:
    """按肤质/光影审美档位返回视频提示词中的面光与肤质指令，彻底消除全局硬塞 dry matte + real pores 导致的发灰发糙。"""
    eff = resolve_portrait_look(mode, preset=preset, genre=genre, style_base=style_base)
    if not eff:
        return ""
    if eff == "luminous_fair":
        if commercial_native:
            return (
                "Clean soft diffused frontal beauty key light with gentle fill bounce, "
                "fair clear translucent luminous skin glow, bright sparkling eye catchlights, "
                "refined commercial live-action cinematography"
            )
        return (
            "Clean soft diffused frontal beauty key light with gentle bounce fill removing harsh facial shadows, "
            "fair clear translucent luminous East Asian complexion with delicate natural subsurface glow and smooth even healthy skin "
            "(never muddy, chalky, blotchy or overly dry), bright sparkling eye catchlights, refined high-clarity commercial cinema lens depth"
        )
    if eff == "gritty_cinema":
        return (
            "Authentic lived-in cinema skin texture with natural pores and grounded environmental realism, "
            "motivated dramatic practical lighting and natural lens depth"
        )
    return (
        "Flattering soft motivated cinema key light keeping facial features clear and evenly illuminated, "
        "healthy clear natural skin tone with refined realistic texture (never muddy or plastic), bright eye catchlights and natural lens depth"
    )


def portrait_casting_look_clause(
    mode: str = "auto",
    *,
    preset: str = "",
    genre: str = "",
    style_base: str = "",
) -> str:
    """按肤质/光影审美档位返回角色定妆照/换装照/转面照生图提示词，从参考照源头保证通透白皙底色。"""
    eff = resolve_portrait_look(mode, preset=preset, genre=genre, style_base=style_base)
    if eff == "luminous_fair" or not eff:
        return (
            "high-clarity East Asian commercial cinema portrait casting photo, "
            "clean soft diffused 5400K frontal beauty-dish daylight illuminating a fair, clear, luminous translucent complexion "
            "with delicate natural subsurface glow, bright sparkling eye catchlights, harmonious photogenic facial features, "
            "smooth even healthy natural skin without muddy shadows or harsh blotches"
        )
    if eff == "gritty_cinema":
        return (
            "candid authentic cinema character casting portrait, grounded natural skin texture with realistic pores and weathered environmental realism, "
            "motivated cinema key lighting"
        )
    return (
        "clean natural cinema character casting portrait, well-balanced soft diffused 5400K front daylight, "
        "healthy clear natural East Asian skin with refined realistic texture and bright eye catchlights"
    )


def recommended_mastering_for_look(
    mode: str = "auto",
    *,
    preset: str = "",
    genre: str = "",
    style_base: str = "",
) -> str:
    """按肤质/光影审美档位推荐默认后期母带（现代默认清透白皙零颗粒，边塞粗粝走 Kodak 2383）。"""
    eff = resolve_portrait_look(mode, preset=preset, genre=genre, style_base=style_base)
    if eff == "luminous_fair":
        return "luminous_porcelain"
    if eff == "gritty_cinema":
        return "natural_2383"
    if eff == "natural_balanced":
        return "clean_digital"
    return "cinema_35mm"


def strip_human_skin_clauses(text: str) -> str:
    """从通用影调描述中剔除皮肤/面部/表情词汇，供无脸道具微距镜保持纯物镜语义。"""
    s = _HUMAN_SKIN_PAREN_RE.sub("", str(text or ""))
    s = _HUMAN_SKIN_CLAUSE_RE.sub("", s)
    s = re.sub(r"\s*,\s*,+", ", ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,.;")
    return s


def compile_shot_cinematography(shot: dict[str, Any]) -> str:
    """将单镜结构化电影语言（景别/机位/运镜/视线/服装/场景）编译为可直接拼进 H3/Wan/Gemini 的专业摄影指令。"""
    scale = infer_shot_scale(shot)
    angle = infer_camera_angle(shot)
    move = str(shot.get("camera_move") or shot.get("motion") or "locked_static").strip().lower()
    no_face = is_no_face_shot(shot)
    eyeline = "" if no_face else infer_eyeline(shot)
    if no_face and scale not in ("wide", "extreme_closeup"):
        scale = "extreme_closeup"
    if no_face and angle == "over_shoulder":
        angle = "high_angle"

    lens_default, scale_desc = SHOT_SCALE_LENS.get(scale, SHOT_SCALE_LENS["medium"])
    if no_face and scale == "extreme_closeup":
        scale_desc = (
            "tactile cinematic macro insert extreme close-up highlighting hands, mechanical props, "
            "metal/wood/stone textures or decisive physical action (strictly zero garbled text)"
        )
    lens_str = f"{shot['lens_mm']}mm cinema prime lens" if shot.get("lens_mm") else lens_default
    angle_desc = CAMERA_ANGLE_DIRECTIVES.get(angle, CAMERA_ANGLE_DIRECTIVES["eye_level"])
    move_desc = CAMERA_MOVE_DIRECTIVES.get(move, CAMERA_MOVE_DIRECTIVES["static"])
    eye_desc = EYELINE_DIRECTIVES.get(eyeline, "") if eyeline else ""

    parts = [
        f"ARRI Alexa 35 cinematography shot on {lens_str}",
        scale_desc,
        angle_desc,
        move_desc,
    ]
    if eye_desc:
        parts.append(eye_desc)
    if shot.get("location"):
        parts.append(f"location setting: {str(shot['location']).strip()}")
    if shot.get("lighting"):
        parts.append(f"lighting atmosphere: {str(shot['lighting']).strip()}")
    if shot.get("outfit"):
        parts.append(f"wardrobe styling: {str(shot['outfit']).strip()}")
    return ", ".join(p for p in parts if p)


_EXPLOSIVE_ACTION_KWS = (
    "muzzle flash", "muzzle", "recoil", "fires", "trigger", "gunshot", "explode", "explosion",
    "banner snaps", "snaps in sparks", "shatter", "slash", "impact", "horse falls", "dismount",
    "枪口焰", "开火", "后坐力", "断旗", "炸裂", "爆炸", "中弹", "落马", "拔刀", "劈砍",
)


def audit_action_causality(shots: list[dict[str, Any]]) -> dict[str, Any]:
    """审计动作短剧的物理动作因果与「台词+爆点动作过载」风险：
    当单镜时长 >= 4.0s 且同时塞入长台词（>=10 字）与高难度爆发物理动作（开火/枪口焰/断旗/爆炸）时，
    单一视频模型极易只顾对口型而漏演物理爆点；建议拆分为 1.5-2.4s 纯无声动作爆点短镜 + 反应镜。
    """
    from filmkit.pipeline.vlm_qc import required_events
    shots = _flatten_scene_beats_for_audit(list(shots or []))
    overloaded: list[dict[str, Any]] = []
    fast_action_beats = 0
    recs: list[str] = []
    for i, s in enumerate(shots):
        idx = int(s.get("idx") or (i + 1))
        line = str(s.get("line") or s.get("dialogue") or "").strip()
        clean_chars = re.sub(r"[\s，。！？、；：,.!?;:\"'（）()《》\-—…]+", "", line)
        dur = infer_duration_sec(s)
        events = required_events(s.get("must_show_events"))
        blob = " ".join([
            str(s.get("action") or s.get("prompt") or ""),
            *events,
        ]).lower()
        has_explosive = bool(events) or (
            bool(s.get("weapon_action")) and any(k in blob for k in _EXPLOSIVE_ACTION_KWS)
        )
        if not line and dur <= 3.2 and (has_explosive or bool(s.get("weapon_action")) or infer_shot_scale(s) == "extreme_closeup"):
            fast_action_beats += 1
        if has_explosive and len(clean_chars) >= 10 and dur >= 4.0:
            overloaded.append({
                "idx": idx,
                "duration": dur,
                "dialogue_chars": len(clean_chars),
                "must_show_events": events,
            })
            recs.append(
                f"镜{idx}（{dur:.1f}s）同时塞入 {len(clean_chars)} 字台词与爆发物理动作，建议拆为「对白镜 + 1.5-2.2s 无台词纯动作爆点短镜」或缩短台词"
            )
    return {
        "passed": len(overloaded) == 0,
        "overloaded_shots": overloaded,
        "fast_action_beats": fast_action_beats,
        "recommendations": recs,
    }


def _flatten_scene_beats_for_audit(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """若输入包含整场戏条目（含 beats），按 beats 展开为逐镜头视图供多样性/因果审计，避免把 15s 多镜头整场误判为单一 medium 镜。"""
    if not any(is_scene_shot(s) for s in shots):
        return shots
    flat: list[dict[str, Any]] = []
    n = 0
    for s in shots:
        if not is_scene_shot(s):
            n += 1
            flat.append({**s, "idx": n})
            continue
        for b, (st, en) in zip(s.get("beats") or [], scene_beat_windows(s)):
            n += 1
            cam = str(b.get("camera") or "")
            act = str(b.get("action") or "")
            flat.append({
                "idx": n,
                "speaker": str(b.get("speaker") or ""),
                "line": str(b.get("line") or ""),
                "action": f"{cam}. {act}".strip(". "),
                "duration": round(max(0.5, en - st), 2),
                "shot_scale": str(b.get("scale") or "") or infer_shot_scale({"action": cam}),
                "camera_angle": str(b.get("camera_angle") or "") or infer_camera_angle({"action": cam}),
                "eyeline": str(b.get("eyeline") or "") or ("each_other" if len(s.get("refs") or []) >= 2 else "off_right"),
                "location": s.get("location"),
                "outfit": s.get("outfit"),
                "weapon_action": bool(b.get("weapon_action") or s.get("weapon_action")),
                "must_show_events": b.get("must_show_events") or [],
            })
    return flat


def audit_storyboard_diversity(
    shots: list[dict[str, Any]],
    *,
    max_consecutive_same_scale: int = 2,
    min_distinct_scales: int = 3,
    min_distinct_angles: int = 2,
    min_duration_spread_sec: float = 1.2,
    max_to_camera_ratio: float = 1.0,
) -> dict[str, Any]:
    """审计整集分镜是否陷入「站桩报幕模板」，返回 0-100 电影分镜多样性评分与具体缺陷列表。"""
    shots = _flatten_scene_beats_for_audit(list(shots or []))
    n = len(shots)
    if n == 0:
        return {"passed": False, "score": 0, "issues": ["分镜列表为空"], "metrics": {}}

    scales = [infer_shot_scale(s) for s in shots]
    angles = [infer_camera_angle(s) for s in shots]
    eyelines = [infer_eyeline(s) for s in shots]
    durs = [infer_duration_sec(s) for s in shots]
    locations = [str(s.get("location") or "").strip().lower() for s in shots if str(s.get("location") or "").strip()]
    outfits = [str(s.get("outfit") or "").strip().lower() for s in shots if str(s.get("outfit") or "").strip()]

    # 最长连续同景别+同角度段
    max_run = 1
    cur_run = 1
    for i in range(1, n):
        if scales[i] == scales[i - 1] and angles[i] == angles[i - 1]:
            cur_run += 1
            max_run = max(max_run, cur_run)
        else:
            cur_run = 1

    distinct_scales = sorted(set(scales))
    distinct_angles = sorted(set(angles))
    dur_spread = round(max(durs) - min(durs), 2) if len(durs) >= 2 else 0.0
    to_cam_count = sum(1 for e in eyelines if e == "to_camera")
    to_cam_ratio = round(to_cam_count / n, 3)
    has_wide_or_mw = any(s in ("wide", "medium_wide") for s in scales)
    has_ots_or_off = any(s == "ots" or e in ("near_axis", "off_left", "off_right", "profile_left", "profile_right", "each_other") for s, e in zip(scales, eyelines))
    has_insert_or_reaction = any(
        (s == "extreme_closeup") or (not str(sh.get("line") or sh.get("dialogue") or "").strip()) or (d <= 3.5)
        for s, sh, d in zip(scales, shots, durs)
    )

    issues: list[str] = []
    score = 100

    if n >= 4 and len(distinct_scales) < min_distinct_scales:
        issues.append(f"景别过于单一（仅 {len(distinct_scales)} 种：{', '.join(distinct_scales)}，需至少 {min_distinct_scales} 种如 wide/ots/closeup）")
        score -= 22
    if n >= 4 and max_run > max_consecutive_same_scale:
        issues.append(f"连续 {max_run} 镜采用相同景别与机位（上限 {max_consecutive_same_scale} 镜），易产生站桩感")
        score -= 18
    if n >= 4 and len(distinct_angles) < min_distinct_angles:
        issues.append(f"机位角度缺乏变化（全片仅 {', '.join(distinct_angles)}，建议穿插仰拍/俯拍/过肩角度）")
        score -= 16
    if n >= 4 and dur_spread < min_duration_spread_sec:
        issues.append(f"节奏过于均质（镜头时长极差仅 {dur_spread:.1f}s < {min_duration_spread_sec:.1f}s，需长短镜错落快切）")
        score -= 16
    if n >= 4 and to_cam_ratio > max_to_camera_ratio:
        issues.append(f"直视镜头站桩比例过高（{to_cam_count}/{n} 镜，应多用 180 度过肩/斜侧视线对戏）")
        score -= 18
    if n >= 5 and not has_wide_or_mw:
        issues.append("缺少广角全景/中远景空间建立镜头（wide / medium_wide），观众缺乏环境代入感")
        score -= 10
    if n >= 5 and not has_ots_or_off:
        issues.append("缺少过肩正反打（OTS）或斜侧对话视线，人物像轮流对镜头报幕")
        score -= 10
    if n >= 6 and not has_insert_or_reaction:
        issues.append("缺少 2-3.5 秒快切反应镜或动作/道具大特写插镜（extreme_closeup）")
        score -= 8

    action_audit = audit_action_causality(shots)
    score = max(0, min(100, score))
    return {
        "passed": len(issues) == 0,
        "score": score,
        "issues": issues,
        "metrics": {
            "shot_count": n,
            "distinct_scales": distinct_scales,
            "distinct_angles": distinct_angles,
            "max_consecutive_same": max_run,
            "duration_spread_sec": dur_spread,
            "to_camera_ratio": to_cam_ratio,
            "has_wide": has_wide_or_mw,
            "has_ots_or_off_eyeline": has_ots_or_off,
            "has_insert_or_fast_beat": has_insert_or_reaction,
            "distinct_locations": len(set(locations)),
            "distinct_outfits": len(set(outfits)),
            "overloaded_action_shots": len(action_audit["overloaded_shots"]),
            "fast_action_beats": action_audit["fast_action_beats"],
        },
    }


def compare_episode_blueprints(
    prev_shots: list[dict[str, Any]],
    cur_shots: list[dict[str, Any]],
    *,
    max_pattern_overlap: float = 0.65,
) -> dict[str, Any]:
    """跨集防模板复刻检查：比对上一集与当前集的说话人顺序、景别序列、服装与场景重合度。"""
    n = min(len(prev_shots), len(cur_shots))
    if n == 0:
        return {"passed": True, "overlap": 0.0, "issues": []}

    spk_matches = sum(
        1 for i in range(n)
        if str(prev_shots[i].get("speaker") or "") == str(cur_shots[i].get("speaker") or "")
        and str(cur_shots[i].get("speaker") or "") != ""
    )
    scale_matches = sum(1 for i in range(n) if infer_shot_scale(prev_shots[i]) == infer_shot_scale(cur_shots[i]))
    prev_locs = {str(s.get("location") or "").strip().lower() for s in prev_shots if str(s.get("location") or "").strip()}
    cur_locs = {str(s.get("location") or "").strip().lower() for s in cur_shots if str(s.get("location") or "").strip()}
    prev_outfits = {str(s.get("outfit") or "").strip().lower() for s in prev_shots if str(s.get("outfit") or "").strip()}
    cur_outfits = {str(s.get("outfit") or "").strip().lower() for s in cur_shots if str(s.get("outfit") or "").strip()}

    spk_ratio = round(spk_matches / n, 3)
    scale_ratio = round(scale_matches / n, 3)
    issues: list[str] = []
    if spk_ratio > max_pattern_overlap and scale_ratio > max_pattern_overlap:
        issues.append(f"续集与上集节拍结构高度雷同（说话人序列重合 {spk_ratio*100:.0f}%、景别重合 {scale_ratio*100:.0f}%）")
    if prev_locs and cur_locs and cur_locs.issubset(prev_locs):
        issues.append("续集未开辟全新大场景，完全沿用了上一集空间")
    if prev_outfits and cur_outfits and cur_outfits.issubset(prev_outfits):
        issues.append("续集主角未换装，服装造型与上一集完全雷同")
    return {
        "passed": len(issues) == 0,
        "speaker_overlap": spk_ratio,
        "scale_overlap": scale_ratio,
        "issues": issues,
    }


def enforce_storyboard_diversity(shots: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """对 AI 拆镜输出做温和而确定的反站桩电影化纠偏，保证多景别、多机位、非全员正脸与长短镜节奏。"""
    if len(shots) < 4:
        return shots
    out = [dict(s) for s in shots]
    audit = audit_storyboard_diversity(out)
    if audit["passed"]:
        return out

    n = len(out)
    # 1) 首镜若仍是平庸 medium，改为 wide 空间建立镜头（默认横向滑轨而非盲目推近）
    if infer_shot_scale(out[0]) == "medium":
        out[0]["shot_scale"] = "wide"
        out[0]["camera_angle"] = out[0].get("camera_angle") or "eye_level"
        out[0]["camera_move"] = out[0].get("camera_move") or "truck_right"

    # 2) 中段打散连续相同景别并注入 OTS / 仰拍 / 俯拍 / 快切特写节奏；
    # 尊重用户「眼神与正脸对准镜头」规则，不再把显式设定的 to_camera 强行改偏为斜侧视线
    cycle_scales = ["ots", "closeup", "medium_wide", "extreme_closeup", "ots", "closeup", "medium"]
    cycle_angles = ["over_shoulder", "low_angle", "eye_level", "high_angle", "over_shoulder", "low_angle"]
    cycle_eyes = ["to_camera", "to_camera", "at_prop", "to_camera", "to_camera", "to_camera"]

    for i in range(1, n - 1):
        prev_sc = infer_shot_scale(out[i - 1])
        cur_sc = infer_shot_scale(out[i])
        need_rebalance = (
            cur_sc == prev_sc
            or cur_sc == "medium"
            or (i >= 2 and cur_sc == infer_shot_scale(out[i - 2]))
        )
        if need_rebalance:
            cand_sc = cycle_scales[(i - 1) % len(cycle_scales)]
            if cand_sc == prev_sc:
                cand_sc = "closeup" if prev_sc != "closeup" else "ots"
            out[i]["shot_scale"] = cand_sc
        if not out[i].get("camera_angle") or out[i].get("camera_angle") == "eye_level":
            out[i]["camera_angle"] = cycle_angles[(i - 1) % len(cycle_angles)]
        cur_eye = str(out[i].get("eyeline") or "").strip().lower()
        if not cur_eye:
            out[i]["eyeline"] = cycle_eyes[(i - 1) % len(cycle_eyes)]

    # 确保至少包含 1 个 OTS 过肩镜与 1 个快切特写/反应节拍（即使数据库只持久化 shot_scale/camera_angle/duration）
    if not any(infer_shot_scale(s) == "ots" for s in out) and n >= 3:
        out[1]["shot_scale"] = "ots"
        out[1]["camera_angle"] = "over_shoulder"
        out[1]["eyeline"] = "off_right"
    if n >= 6 and not any(infer_shot_scale(s) == "extreme_closeup" or infer_duration_sec(s) <= 3.5 for s in out):
        ins_i = min(n - 2, max(2, n // 2))
        out[ins_i]["shot_scale"] = "extreme_closeup"
        out[ins_i]["duration"] = 2.8
        out[ins_i]["eyeline"] = "at_prop"

    # 3) 若所有镜头时长过于平均（极差 < 1.2s），按景别微调出真实长短镜节奏
    durs = [infer_duration_sec(s) for s in out]
    if max(durs) - min(durs) < 1.2:
        for i, s in enumerate(out):
            sc = infer_shot_scale(s)
            if sc == "extreme_closeup":
                s["duration"] = 2.8
            elif sc == "wide":
                s["duration"] = 3.8
            elif sc == "closeup":
                s["duration"] = 3.4 if i % 2 == 0 else 4.2
            elif sc == "ots":
                s["duration"] = 4.6
            else:
                s["duration"] = 5.4
    return out


# =====================================================================
# 2026 SOTA 运镜编排审计与防「由远及近」推近泛滥自动纠偏器
# 参考：MiniMax-H3 官方三段式运镜语法 + Camera Artist / FilmFlow / ShotVerse 运镜预算制
# =====================================================================
_CAM_PUSH_IN_RE = re.compile(
    r"\b(?:push(?:es|ing)?\s+(?:(?!backward\b)\w+\s+)?(?:in(?!\s+front\b)|forward|tightly|closer)|"
    r"push[- ]?in|dolly[- ]?in|zoom[- ]?in|zoom_in|zoom_in_handheld|shock_zoom|"
    r"creep(?:s|ing)?\s+(?:(?!backward\b)\w+\s+)?(?:in(?!\s+front\b)|closer|forward)|"
    r"glid(?:e|es|ing)\s+(?:(?!backward\b)\w+\s+)?(?:forward|closer)|"
    r"clos(?:e|es|ing)\s+in(?!\s+front\b)|tighten(?:s|ing)\s+(?:(?!backward\b)\w+\s+)?(?:in(?!\s+front\b)|onto|toward)|"
    r"mov(?:e|es|ing)\s+(?:(?!backward\b)\w+\s+)?closer|"
    r"slow\s+(?:forward\s+)?dolly\s+toward)\b",
    re.IGNORECASE,
)
_CAM_ANTI_PUSH_PHRASE_RE = re.compile(
    r"\b(?:zero|no|without)\s+(?:forward\s+|creeping\s+)?(?:push[- ]?in|zoom(?:[- ]?in)?|dolly[- ]?in|pushing\s+closer|drifting\s+closer)\b",
    re.IGNORECASE,
)
_CAM_PULL_OUT_RE = re.compile(
    r"\b(?:pull(?:s|ing)?\s+(?:\w+\s+)?(?:out|back|backward|away)|pull[- ]?out|pull[- ]?back|dolly[- ]?(?:out|back)|zoom[- ]?out|"
    r"glid(?:e|es|ing)\s+(?:\w+\s+)?backward|retreat(?:s|ing)?\s+(?:\w+\s+)?back)\b",
    re.IGNORECASE,
)
_CAM_RACK_FOCUS_RE = re.compile(r"\b(?:rack(?:s|ing)?\s+(?:\w+\s+)?focus|focus\s+pull|shift(?:s|ing)?\s+(?:\w+\s+){0,2}focus)\b", re.IGNORECASE)
_CAM_TRUCK_RE = re.compile(
    r"\b(?:truck(?:s|ing)?\s+(?:\w+\s+)?(?:left|right|laterally)|lateral\s+(?:slide|track|dolly|truck|drift|glide)|sideways\s+(?:track|dolly|glide)|glid(?:e|es|ing)\s+(?:\w+\s+)?(?:sideways|alongside|parallel))\b",
    re.IGNORECASE,
)
_CAM_ARC_RE = re.compile(r"\b(?:orbit(?:s|ing)?|arc(?:s|ing)?\s+(?:\w+\s+)?(?:around|left|right)|constant[- ]distance\s+arc)\b", re.IGNORECASE)
_CAM_PAN_RE = re.compile(r"\b(?:whip[- ]?pan|pan(?:s|ning)?\s+(?:\w+\s+)?(?:left|right|across|horizontally|to|from)|sweeping\s+pan|tracking\s+pan)\b", re.IGNORECASE)
_CAM_PEDESTAL_RE = re.compile(r"\b(?:pedestal(?:s|ing)?\s+(?:\w+\s+)?(?:up|down|upward|downward)|crane\s+(?:\w+\s+)?(?:up|down)|boom\s+(?:\w+\s+)?(?:up|down)|tilt(?:s|ing)?\s+(?:\w+\s+)?(?:up|down|upward|downward)|drop[- ]?track|rising\s+smoothly)\b", re.IGNORECASE)
_CAM_STATIC_RE = re.compile(r"\b(?:locked[- ]?off|static|tripod|stationary|rock[- ]?steady|holds?\s+steady|motionless\s+framing)\b", re.IGNORECASE)

_PUSH_CLAUSE_STRIP_RE = re.compile(
    r",?\s*(?:with\s+)?(?:a\s+)?(?:slow|subtle|quick|brisk|aggressive|smooth|measured|disciplined|decisive|motivated|gradual|imperceptible|gentle|cold|sharp)?\s*"
    r"(?:slow|subtle|decisive|motivated|disciplined|sharp|cold|aggressive|smooth)?\s*"
    r"(?:(?:the\s+)?camera\s+)?(?:(?:dolly|push|zoom)[- _]?in\b|push(?:es|ing)\s+(?:(?!backward\b)[a-z]+\s+)?(?:in(?!\s+front\b)|forward|closer|toward)[^,.;]*|"
    r"creeping\s+(?:(?!backward\b)[a-z]+\s+)?(?:closer|in(?!\s+front\b)|forward)[^,.;]*|"
    r"gliding\s+(?:(?!backward\b)[a-z]+\s+)?forward[^,.;]*|moving\s+(?:(?!backward\b)[a-z]+\s+)?closer[^,.;]*|"
    r"tightening\s+(?:(?!backward\b)[a-z]+\s+)?(?:in(?!\s+front\b)|onto|toward)[^,.;]*)",
    re.IGNORECASE,
)

# 符合 MiniMax-H3 官方 2026「运动动词 + 幅度速度 + 终点揭示 + 防前推锚点」三段式运镜句库
_H3_REPLACEMENT_MOVES_BY_SCALE: dict[str, tuple[tuple[str, str], ...]] = {
    "wide": (
        ("truck_left", "the camera trucks smoothly left with medium amplitude at steady speed parallel to the scene, revealing spatial depth while maintaining constant distance with zero forward push-in"),
        ("pull_out", "the camera pulls steadily backward with medium amplitude at measured speed, widening to reveal the full room architecture and surrounding stakes"),
        ("pan_right", "the camera pans smoothly right with medium amplitude at steady speed on a fluid tripod head, sweeping across the environment with zero forward zoom"),
        ("locked_static", "locked-off tripod shot with zero forward push-in or zoom, holding completely stationary framing while actors move through the space"),
    ),
    "medium_wide": (
        ("truck_right", "the camera trucks smoothly right with medium amplitude at steady speed parallel to the characters, passing foreground elements at constant distance with zero push-in"),
        ("pan_left", "the camera pans smoothly left with medium amplitude at steady speed on a fluid head, tracking movement across the space with zero forward zoom"),
        ("pull_out", "the camera pulls steadily backward with small amplitude at measured speed, opening up the room around the characters"),
        ("locked_static", "locked-off tripod shot with zero forward push-in or zoom, holding steady distance as staging unfolds cleanly within the frame"),
    ),
    "extreme_closeup": (
        ("locked_static", "locked-off macro tripod shot with zero forward push-in or zoom, holding rock-steady framing so every physical detail reads sharply"),
        ("rack_focus", "stationary camera with zero forward push-in, executing a crisp shallow-depth rack focus across the key prop detail onto the reaction"),
        ("pedestal_up", "the camera pedestals smoothly upward with small amplitude at steady speed from the prop detail without zooming forward"),
    ),
    "ots": (
        ("locked_static", "locked-off over-the-shoulder tripod shot with zero forward push-in or zoom, letting the blurred foreground shoulder anchor depth while focus stays crisp on the speaker"),
        ("rack_focus", "stationary camera with zero forward push-in, racking crisp focus from the foreground shoulder onto the speaker's eyes"),
        ("truck_left", "the camera trucks subtly left with small amplitude at steady speed behind the foreground shoulder, shifting parallax at constant distance with zero push-in"),
    ),
    "closeup": (
        ("locked_static", "locked-off tripod close-up with zero forward push-in or zoom, holding completely stationary camera distance so subtle eye and facial micro-acting dominate"),
        ("rack_focus", "stationary close-up camera with zero forward push-in, shifting crisp shallow-depth focus from foreground prop edge directly onto the character's eyes"),
        ("arc_orbit", "the camera orbits smoothly in a subtle constant-distance arc with small amplitude at steady speed, shifting background light parallax without pushing closer"),
        ("truck_left", "the camera trucks smoothly left with small amplitude at steady speed parallel to the speaker, keeping constant distance with zero forward push-in"),
        ("pedestal_up", "the camera pedestals subtly upward with small amplitude at slow speed to eye level, keeping constant framing distance with zero push-in"),
    ),
    "medium": (
        ("locked_static", "locked-off tripod medium shot with zero forward push-in or zoom, holding identical camera distance while the character's posture and gesture carry the beat"),
        ("truck_right", "the camera trucks smoothly right with medium amplitude at steady speed parallel to the subject, maintaining constant distance with zero forward push-in"),
        ("rack_focus", "stationary camera with zero forward push-in, executing a crisp rack focus from foreground framing element onto the character's face"),
        ("pull_out", "the camera pulls steadily backward with small amplitude at measured speed, subtly widening to reveal the surrounding tension"),
        ("pan_right", "the camera pans smoothly right with small amplitude at steady speed on a fluid tripod head, landing cleanly on the character with zero forward zoom"),
        ("arc_orbit", "the camera orbits smoothly in a gentle constant-distance arc with small amplitude at steady speed without creeping closer"),
    ),
}

_FLAT_NON_PUSH_ROTATION: tuple[str, ...] = (
    "locked_static", "rack_focus", "truck_left", "dolly_out", "pan_right", "truck_right", "pedestal_up", "arc_orbit",
)


def classify_camera_move(camera_text: str, explicit_move: str = "") -> str:
    """将英文镜头描述或结构化运镜字段归类为 9 类标准运镜向量（含 unanchored 缺方向风险识别）。"""
    em = str(explicit_move or "").strip().lower()
    if em in ("dolly_in", "zoom_in", "zoom_in_handheld", "shock_zoom", "push_in"):
        return "push_in"
    if em in ("dolly_out", "pull_out", "zoom_out"):
        return "pull_out"
    if em in ("truck_left", "truck_right", "tracking"):
        return "truck_lateral"
    if em in ("pan", "pan_left", "pan_right", "whip_pan"):
        return "pan"
    if em in ("pedestal_up", "pedestal_down", "tilt_up", "tilt_down", "crane_up", "crane_down"):
        return "pedestal_tilt"
    if em in ("rack_focus",):
        return "rack_focus"
    if em in ("arc_orbit", "orbit", "arc"):
        return "arc_orbit"
    if em in ("locked_static", "static"):
        return "locked_static"

    raw = str(camera_text or "").strip()
    if not raw:
        return "unanchored"
    cleaned = _CAM_ANTI_PUSH_PHRASE_RE.sub("", raw)
    if _CAM_PULL_OUT_RE.search(cleaned):
        return "pull_out"
    if _CAM_RACK_FOCUS_RE.search(cleaned):
        return "rack_focus"
    if _CAM_TRUCK_RE.search(cleaned):
        return "truck_lateral"
    if _CAM_ARC_RE.search(cleaned):
        return "arc_orbit"
    if _CAM_PAN_RE.search(cleaned):
        return "pan"
    if _CAM_PEDESTAL_RE.search(cleaned):
        return "pedestal_tilt"
    if _CAM_PUSH_IN_RE.search(cleaned):
        return "push_in"
    if _CAM_STATIC_RE.search(cleaned):
        return "locked_static"
    return "unanchored"


def audit_camera_choreography(
    shots: list[dict[str, Any]],
    *,
    max_push_in_ratio: float = 0.22,
    max_push_per_scene: int = 1,
) -> dict[str, Any]:
    """审计整集运镜编排是否存在「由远及近推近泛滥」或「缺方向锚点导致模型偷飘前推」问题。"""
    items: list[tuple[int, str]] = []
    per_scene_push: dict[int, int] = {}
    for si, s in enumerate(shots or [], 1):
        if not isinstance(s, dict):
            continue
        beats = s.get("beats")
        if isinstance(beats, list) and beats:
            for b in beats:
                if not isinstance(b, dict):
                    continue
                mv = classify_camera_move(str(b.get("camera") or ""), str(b.get("camera_move") or b.get("motion") or ""))
                items.append((si, mv))
                if mv == "push_in":
                    per_scene_push[si] = per_scene_push.get(si, 0) + 1
        else:
            mv = classify_camera_move(str(s.get("camera") or s.get("prompt") or ""), str(s.get("camera_move") or s.get("motion") or ""))
            items.append((si, mv))
            if mv == "push_in":
                per_scene_push[si] = per_scene_push.get(si, 0) + 1

    total = len(items)
    if total == 0:
        return {"passed": True, "total_beats": 0, "push_in_count": 0, "push_in_ratio": 0.0, "consecutive_push_in": 0, "unanchored_count": 0, "distinct_move_types": 0, "distribution": {}, "issues": []}

    dist: dict[str, int] = {}
    consec_push = 0
    for idx, (_, mv) in enumerate(items):
        dist[mv] = dist.get(mv, 0) + 1
        if idx > 0 and mv == "push_in" and items[idx - 1][1] == "push_in":
            consec_push += 1

    push_cnt = dist.get("push_in", 0)
    push_ratio = round(push_cnt / total, 3)
    unanchored = dist.get("unanchored", 0)
    real_types = sorted(k for k in dist if k != "unanchored")
    scene_over = [si for si, cnt in per_scene_push.items() if cnt > max_push_per_scene]

    issues: list[str] = []
    if total >= 4 and push_cnt > 1 and push_ratio > max_push_in_ratio:
        issues.append(f"由远及近推近（push-in）占比过高：{push_cnt}/{total} ({push_ratio * 100:.0f}% > {max_push_in_ratio * 100:.0f}%)")
    if consec_push > 0:
        issues.append(f"存在 {consec_push} 处连续两拍同向推近（push-in）")
    if scene_over:
        issues.append(f"第 {scene_over} 场内单场推近次数超过上限 {max_push_per_scene} 次")
    if total >= 4 and unanchored > 0:
        issues.append(f"共有 {unanchored}/{total} 拍未声明明确运镜方向/锁定锚点，易被视频模型本能飘成前推")
    if total >= 6 and len(real_types) < 3:
        issues.append(f"全集运镜语汇过于单调（仅 {len(real_types)} 种：{', '.join(real_types)}），缺少锁机位/移焦/横移/后拉交替")

    return {
        "passed": len(issues) == 0,
        "total_beats": total,
        "push_in_count": push_cnt,
        "push_in_ratio": push_ratio,
        "consecutive_push_in": consec_push,
        "unanchored_count": unanchored,
        "distinct_move_types": len(real_types),
        "distribution": dist,
        "issues": issues,
    }


def _rewrite_camera_clause_to_move(camera_text: str, scale: str, move_phrase: str, *, replace_push: bool) -> str:
    """无损保留焦段/景别/光影与人物机位，仅把冗余 push-in 或未锚定运镜升级为显式 H3 三段式运镜指令（幂等不重复追加）。"""
    base = str(camera_text or "").strip()
    if replace_push and base:
        base = _PUSH_CLAUSE_STRIP_RE.sub("", base)
        base = re.sub(r"\s*,\s*,+", ", ", base)
        base = re.sub(r"\s{2,}", " ", base).strip(" ,.;")
    if move_phrase.lower() in base.lower():
        return base
    if not base:
        sc_label = scale or "medium"
        return f"9:16 vertical 50mm {sc_label} shot, {move_phrase}"
    return f"{base.rstrip(' ,.;')}, {move_phrase}"


def enforce_camera_choreography(
    shots: list[dict[str, Any]],
    *,
    max_push_in_ratio: float = 0.22,
    max_push_per_scene: int = 1,
) -> list[dict[str, Any]]:
    """确定性运镜多样性与防「由远及近」推近泛滥编排器（同时支持 H3 整场戏 beats 与演播台平铺分镜）。"""
    if not shots:
        return shots
    is_h3 = any(isinstance(s, dict) and isinstance(s.get("beats"), list) and s.get("beats") for s in shots)
    if not is_h3:
        out = [dict(s) for s in shots]
        n = len(out)
        max_push_global = max(1, int(n * max_push_in_ratio)) if n >= 4 else n
        push_indices = [
            i for i, s in enumerate(out)
            if classify_camera_move(str(s.get("camera") or ""), str(s.get("camera_move") or s.get("motion") or "")) == "push_in"
        ]

        def _flat_prio(idx: int) -> tuple[int, int]:
            emo = str(out[idx].get("emotion") or "").lower()
            return (1 if emo in ("climax", "twist", "reveal") else 0, idx)

        ranked = sorted(push_indices, key=_flat_prio, reverse=True)
        keep_push: set[int] = set()
        for idx in ranked:
            if len(keep_push) >= max_push_global:
                break
            if (idx - 1) in keep_push or (idx + 1) in keep_push:
                continue
            keep_push.add(idx)

        rot_i = 0
        for i, s in enumerate(out):
            cur_mv = classify_camera_move(str(s.get("camera") or ""), str(s.get("camera_move") or s.get("motion") or ""))
            if (cur_mv == "push_in" and i not in keep_push) or cur_mv == "unanchored":
                chosen = _FLAT_NON_PUSH_ROTATION[rot_i % len(_FLAT_NON_PUSH_ROTATION)]
                rot_i += 1
                s["camera_move"] = chosen
                s["motion"] = chosen
                if cur_mv == "push_in" and s.get("camera"):
                    s["camera"] = _rewrite_camera_clause_to_move(
                        s["camera"], s.get("shot_scale", "medium"), CAMERA_MOVE_DIRECTIVES[chosen], replace_push=True,
                    )
        return out

    out_scenes: list[dict[str, Any]] = []
    flat_refs: list[tuple[int, int, str, str, str]] = []
    for si, s in enumerate(shots):
        sc_copy = dict(s)
        beats_copy = [dict(b) for b in (s.get("beats") or []) if isinstance(b, dict)]
        sc_copy["beats"] = beats_copy
        out_scenes.append(sc_copy)
        emo = str(s.get("emotion") or "").strip().lower()
        for bi, b in enumerate(beats_copy):
            sc_name = str(b.get("scale") or b.get("shot_scale") or infer_shot_scale(b)).strip().lower()
            mv_cls = classify_camera_move(str(b.get("camera") or ""), str(b.get("camera_move") or b.get("motion") or ""))
            flat_refs.append((si, bi, emo, sc_name, mv_cls))

    total_beats = len(flat_refs)
    if total_beats == 0:
        return out_scenes
    max_push_global = max(1, int(total_beats * max_push_in_ratio)) if total_beats >= 4 else total_beats

    push_positions = [idx for idx, row in enumerate(flat_refs) if row[4] == "push_in"]
    emo_weight = {"climax": 4, "twist": 3, "reveal": 3, "confrontation": 2, "tension": 1}

    def _beat_prio(pos: int) -> tuple[int, int, int]:
        si, bi, emo, _sc_name, _ = flat_refs[pos]
        is_last_in_scene = 1 if bi == len(out_scenes[si]["beats"]) - 1 else 0
        return (emo_weight.get(emo, 0), is_last_in_scene, pos)

    keep_pos: set[int] = set()
    kept_per_scene: dict[int, int] = {}
    for pos in sorted(push_positions, key=_beat_prio, reverse=True):
        if len(keep_pos) >= max_push_global:
            break
        si = flat_refs[pos][0]
        if kept_per_scene.get(si, 0) >= max_push_per_scene:
            continue
        if (pos - 1) in keep_pos or (pos + 1) in keep_pos:
            continue
        keep_pos.add(pos)
        kept_per_scene[si] = kept_per_scene.get(si, 0) + 1

    prev_move_kind = ""
    rot_cursor = 0
    for pos, (si, bi, _emo, sc_name, mv_cls) in enumerate(flat_refs):
        b = out_scenes[si]["beats"][bi]
        cam_txt = str(b.get("camera") or "").strip()
        palette = _H3_REPLACEMENT_MOVES_BY_SCALE.get(sc_name, _H3_REPLACEMENT_MOVES_BY_SCALE["medium"])

        if (mv_cls == "push_in" and pos not in keep_pos) or mv_cls == "unanchored":
            picked_kind, picked_phrase = palette[rot_cursor % len(palette)]
            if picked_kind == prev_move_kind and len(palette) > 1:
                rot_cursor += 1
                picked_kind, picked_phrase = palette[rot_cursor % len(palette)]
            rot_cursor += 1
            b["camera"] = _rewrite_camera_clause_to_move(cam_txt, sc_name, picked_phrase, replace_push=mv_cls == "push_in")
            # 只改英文机位会被更高优先级的 motion 或 camera_move 重新覆盖，尤其在 Studio 往返时。
            if mv_cls == "push_in":
                for key in ("motion", "camera_move"):
                    if key in b:
                        b[key] = "dolly_out" if picked_kind == "pull_out" else picked_kind
            prev_move_kind = picked_kind
        elif mv_cls == "locked_static":
            if not _CAM_ANTI_PUSH_PHRASE_RE.search(cam_txt):
                b["camera"] = f"{cam_txt.rstrip(' ,.;')}, holding locked-off stationary camera distance with zero forward push-in or zoom"
            prev_move_kind = "locked_static"
        else:
            prev_move_kind = mv_cls

    return out_scenes


def is_scene_shot(shot: dict[str, Any]) -> bool:
    """整场戏模式：一个条目内含多个 beats（同一段生成里原生多镜头切换、多人同框对戏）。"""
    beats = shot.get("beats")
    return isinstance(beats, list) and len(beats) >= 1 and all(isinstance(b, dict) for b in beats)


def scene_beat_windows(shot: dict[str, Any], total_sec: float | None = None) -> list[tuple[float, float]]:
    """按 beats[i].at 计算每个镜头在整段里的起止秒（最后一镜到片尾）。"""
    beats = list(shot.get("beats") or [])
    tot = float(total_sec if total_sec is not None else (int(shot.get("length") or 243) / 24.0))
    starts = [max(0.0, float(b.get("at") or 0.0)) for b in beats]
    if starts:
        starts[0] = 0.0
    out: list[tuple[float, float]] = []
    for i, st in enumerate(starts):
        en = starts[i + 1] if i + 1 < len(starts) else tot
        out.append((round(st, 3), round(max(st + 0.2, en), 3)))
    return out


def scene_line_text(shot: dict[str, Any]) -> str:
    """整场戏全部台词按出场顺序拼接（供 ASR 校验与字幕对齐）。"""
    return "".join(str(b.get("line") or "").strip() for b in (shot.get("beats") or []) if str(b.get("line") or "").strip())


def _fmt_ts(sec: float) -> str:
    sec = max(0.0, float(sec))
    return f"{int(sec // 60):02d}:{sec % 60:06.3f}"


_FLAT_VOICE_ADJS_RE = re.compile(
    r"\b(?:unhurried|understated|measured|monotone|even[- ]?toned|poised|crisp\s+standard)\b",
    re.IGNORECASE,
)


def _compile_expressive_vocal_direction(tone: str, voice_spec: str) -> tuple[str, str, str]:
    """把泛化情绪词与播音腔人声描述转译为 MiniMax-H3 原生影视级声学表演指令（杜绝念稿/读台词感）。

    返回 (vocal_prep, vocal_style, clean_voice_spec)：
    - vocal_prep：放在 (S1) 之前的自然呼吸/停顿/肢体发声准备；
    - vocal_style：紧跟在 (S1) says 后的声学起伏、重音、语速与停顿指示；
    - clean_voice_spec：剔除 unhurried/measured/understated/poised 等诱发播音腔的扁平修饰词后的声线描述。
    """
    t = str(tone or "").strip()
    tl = t.lower()
    clean_vs = _FLAT_VOICE_ADJS_RE.sub("natural conversational", str(voice_spec or "").strip())
    # 剥离全集跨场情绪转折弧线子句（如 "arrogant early on cracking into hoarse panic later"），避免单句同时收到两种矛盾声线指令
    clean_vs = re.sub(
        r",?\s*[^,;.]*?\b(?:early\s+on|at\s+first)\b[^,;.]*?\b(?:cracking|snapping|shifting|turning|breaking)\s+into\b[^,;.]*?(?=,|;|$)",
        "",
        clean_vs,
        flags=re.IGNORECASE,
    )
    clean_vs = re.sub(r"\s{2,}", " ", clean_vs).strip(" ,")
    if not clean_vs:
        clean_vs = "expressive mainland Chinese film actor voice speaking natural conversational Mandarin, zero regional accent"

    if any(k in tl for k in ("angry", "roar", "furious", "bark", "savage", "rage", "fury", "snarl", "暴躁", "怒", "吼", "厉喝", "咆哮")):
        return (
            "Jaw clenching with a sharp audible intake of breath, ",
            "with raw surging volume, gravelly vocal grit, heavy dramatic weight on key words, deliberate half-beat pauses and explosive pitch spikes — never rushed gabbling",
            clean_vs,
        )
    if any(k in tl for k in ("panic", "terrif", "frantic", "urgent", "breathless", "anxious", "trembl", "crack", "shriek", "squeak", "stutter", "慌", "急", "惊恐", "发颤", "破音", "喘")):
        return (
            "Catching a tight audible breath with a half-beat pause, ",
            "with trembling emotional pitch shifts, uneven live-action cadence, slight vocal crack and clear natural pauses between phrases — never rushed rapid-fire speech",
            clean_vs,
        )
    if any(k in tl for k in ("whisper", "hush", "eerie", "ominous", "venom", "低语", "气声", "耳语", "阴森", "压低")):
        return (
            "Dropping breathily into a tight hushed register, ",
            "with gravelly close-mic whisper dynamics, tense micro-pauses and sudden chilling vocal weight",
            clean_vs,
        )
    if any(k in tl for k in ("mock", "sarcas", "scoff", "smug", "oily", "bait", "ironic", "sly", "冷笑", "嘲讽", "讥讽", "笑里藏刀", "戏谑")):
        return (
            "Letting out a faint dry scoff under the breath, ",
            "with sly fluctuating pitch, stretched biting irony on key words and sharp conversational pauses",
            clean_vs,
        )
    if any(k in tl for k in ("cold", "icy", "arctic", "razor", "cutting", "pierc", "chilling", "deadpan", "冷", "森冷", "锋利", "逼问", "质问")):
        return (
            "Taking a short tight exhale and pausing half a beat, ",
            "with low steel-edged vocal tension, deliberate uneven pauses and sharp piercing emphasis on the decisive words — never flat recitation",
            clean_vs,
        )
    if any(k in tl for k in ("command", "decisive", "stern", "authorit", "warning", "defiant", "威严", "果断", "厉声", "震慑")):
        return (
            "Drawing a grounded breath with rising intensity, ",
            "with resonant theatrical weight, crisp dramatic pauses and hammering vocal stress on the final words",
            clean_vs,
        )
    return (
        "Taking a natural subtle breath before speaking, ",
        "with rich live-action conversational prosody, fluctuating pitch, organic micro-pauses and authentic emotional cadence — never flat news-anchor reading",
        clean_vs,
    )


_TEXT_PROP_RE = re.compile(
    r"(?:bamboo\s+slips?|wooden\s+slips?|scroll|sealed\s+letter|secret\s+letter|official\s+seal|jade\s+seal|bronze\s+seal|"
    r"wax\s+seal|tally|token|ledger|account\s+book|contract|document|resume|certificate|phone\s+screen|handwritten\s+note|newspaper|"
    r"\b(?:portfolio|booklet|folder|paperwork|deed|receipt|invoice|(?:transaction|payment|bank|deposit)\s+slip)s?\b|"
    r"竹简|木牍|密信|官印|印章|虎符|令牌|账册|账本|合同|契约|休书|圣旨|名片|手机屏|书信|公文|证书|房产证|产权证|通知书|文件夹|回执|回单|凭条|收据|发票)",
    re.IGNORECASE,
)


def text_prop_direction(visual: str) -> str:
    """把道具的形状和动作用作叙事线索，避免诱导模型把伪字排在正面。"""
    visible = re.sub(r"<d>.*?</d>", "", visual, flags=re.I | re.S)
    if "Hero prop stability:" in visible or not _TEXT_PROP_RE.search(visible):
        return ""
    return (
        "Hero prop stability: keep the object's shape, color, edges and hand contact steady. "
        "Preserve any supplied artwork exactly. Otherwise show the plain reverse or tilt the printed face "
        "away, keeping the required action visible. Never invent lettering, logos or glyphs."
    )


_COMPLEX_ACTION_RE = re.compile(
    r"(?:sword\s*fight|grappl|wrestl|brawl|punch(?:es|ing)?|kick(?:s|ing)?|slash(?:es|ing)?|stab(?:s|bing)?|"
    r"draw(?:s|ing)?\s+(?:[a-z]+\s+){0,3}(?:sword|blade|dagger|knife|saber)|unsheath|blade\s+clash|"
    r"grab(?:s|bing)?\s+[^,.;]{1,28}\b(?:wrist|collar|throat|arm|shoulder|sleeve)|"
    r"chok(?:e|es|ing)|throw(?:s|ing)?\s+(?:[a-z]+\s+){0,3}(?:cup|chair|table|knife|him|her)|"
    r"slam(?:s|ming)?\s+(?:down|against|onto)|kick(?:s|ing)?\s+open\s+(?:[a-z]+\s+){0,3}door|"
    r"拔刀|拔剑|出鞘|挥刀|劈砍|格斗|搏斗|扭打|擒拿|夺刀|掐住|推搡|摔杯|掀桌|踹门|近身肉搏)",
    re.IGNORECASE,
)


def infer_lighting_geography(location: str = "", lighting: str = "", style_base: str = "") -> str:
    """为同一场景内所有切镜生成 3D 主光/辅光方位地理锁，防止正反打/切镜时左右受光面胡乱翻转。"""
    blob = f"{location or ''} {lighting or ''} {style_base or ''}".lower()
    if any(k in blob for k in (
        "oil lamp", "candle", "brazier", "torch", "firelight", "hearth", "lantern", "campfire",
        "油灯", "烛火", "蜡烛", "火盆", "炭火", "火把", "灯笼", "篝火",
    )):
        return (
            "3D lighting geography locked across every cut in this scene: warm amber practical lamp/firelight key "
            "anchored consistently on camera-left 3/4 side with cool dim shadow fill on camera-right; "
            "key-light direction and cast-shadow side never flip between cuts"
        )
    if any(k in blob for k in (
        "neon", "streetlamp", "street lamp", "rainy night", "night street", "alley", "cyber", "club", "bar",
        "霓虹", "路灯", "雨夜", "夜街", "夜市", "酒吧", "深夜街头",
    )):
        return (
            "3D lighting geography locked across every cut in this scene: primary practical street/neon key fixed "
            "on camera-left with clean rim separation and controlled ambient fill on camera-right; "
            "directional highlight side never flips between cuts"
        )
    if any(k in blob for k in (
        "desert", "gobi", "courtyard", "outdoor", "street", "road", "plaza", "wall", "gate", "rooftop", "sunlight", "daylight", "dawn", "dusk", "sunset",
        "戈壁", "沙漠", "大漠", "庭院", "院中", "户外", "室外", "城墙", "城门", "天台", "驿道", "阳光", "日景", "黄昏", "清晨",
    )):
        return (
            "3D lighting geography locked across every cut in this scene: primary directional sky/sunlight raking "
            "consistently from camera-left 45-degree key side with soft natural environmental bounce fill on camera-right; "
            "sun angle and shadow fall never flip between cuts"
        )
    if any(k in blob for k in (
        "window", "office", "apartment", "living room", "bedroom", "cafe", "studio", "conference", "hospital", "classroom",
        "窗", "办公室", "客厅", "卧室", "咖啡馆", "会议室", "教室", "医院", "书房",
    )):
        return (
            "3D lighting geography locked across every cut in this scene: soft diffused window/practical key light "
            "entering consistently from camera-left with clean balanced bounce fill on camera-right; "
            "facial key-to-fill side stays locked across every shot and reverse-shot"
        )
    return (
        "3D lighting geography locked across every cut in this scene: primary cinema key light anchored consistently "
        "on camera-left 3/4 side with gentle balanced fill on camera-right; "
        "light direction and shadow fall never flip between cuts"
    )


def detect_text_prop_beats(shot: dict[str, Any]) -> list[int]:
    """检测整场戏或单镜中涉及带字信物/竹简/密信/印章/合同/手机屏的 1-based 节拍编号列表。"""
    if not isinstance(shot, dict):
        return []
    beats = [b for b in (shot.get("beats") or []) if isinstance(b, dict)]
    if beats:
        hits: list[int] = []
        for bi, b in enumerate(beats, 1):
            blob = " ".join(str(b.get(k) or "") for k in ("action", "micro_acting", "camera", "subtext", "prop_state"))
            if _TEXT_PROP_RE.search(blob):
                hits.append(bi)
        return hits
    blob = " ".join(str(shot.get(k) or "") for k in ("action", "prompt", "camera", "first_frame_prompt", "prop_state"))
    return [1] if _TEXT_PROP_RE.search(blob) else []


def detect_complex_physical_action(shot: dict[str, Any]) -> list[int]:
    """检测整场戏或单镜中涉及近身格斗/拔刀/擒拿/摔物等高风险肢体交互的 1-based 节拍编号列表。"""
    if not isinstance(shot, dict):
        return []
    beats = [b for b in (shot.get("beats") or []) if isinstance(b, dict)]
    if beats:
        hits: list[int] = []
        for bi, b in enumerate(beats, 1):
            blob = " ".join(str(b.get(k) or "") for k in ("action", "micro_acting", "camera"))
            if _COMPLEX_ACTION_RE.search(blob):
                hits.append(bi)
        return hits
    blob = " ".join(str(shot.get(k) or "") for k in ("action", "prompt", "camera"))
    return [1] if _COMPLEX_ACTION_RE.search(blob) else []


def audit_action_and_prop_safety(shots: list[dict[str, Any]]) -> dict[str, Any]:
    """巡检全集镜头中带字信物与复杂动作的风险点（如单拍复杂格斗持续 >5.5s 建议按动作撞击点遮丑快切）。"""
    text_prop_hits: list[dict[str, Any]] = []
    complex_action_hits: list[dict[str, Any]] = []
    long_action_warnings: list[str] = []
    for si, s in enumerate(shots or [], 1):
        if not isinstance(s, dict):
            continue
        tp_beats = detect_text_prop_beats(s)
        if tp_beats:
            text_prop_hits.append({"scene": int(s.get("idx") or si), "beats": tp_beats})
        ca_beats = detect_complex_physical_action(s)
        if ca_beats:
            complex_action_hits.append({"scene": int(s.get("idx") or si), "beats": ca_beats})
            if is_scene_shot(s):
                wins = scene_beat_windows(s)
                for bi in ca_beats:
                    if 1 <= bi <= len(wins):
                        dur = wins[bi - 1][1] - wins[bi - 1][0]
                        if dur > 5.5:
                            long_action_warnings.append(
                                f"第 {int(s.get('idx') or si)} 场第 {bi} 拍复杂动作持续 {dur:.1f}s (>5.5s)，建议按动作撞击点拆成起势+反应快切"
                            )
            else:
                dur = infer_duration_sec(s)
                if dur > 5.5:
                    long_action_warnings.append(
                        f"第 {int(s.get('idx') or si)} 镜复杂动作持续 {dur:.1f}s (>5.5s)，建议拆成撞击快切"
                    )
    return {
        "passed": len(long_action_warnings) == 0,
        "text_prop_scenes": text_prop_hits,
        "complex_action_scenes": complex_action_hits,
        "warnings": long_action_warnings,
    }


_CN_SPOKEN_STRIP_RE = re.compile(r"[\s，。！？、；：“”‘’…—\-,.!?;:（）()\[\]【】<>《》·]+")

_CLINICAL_STAGE_PREFIX_RE = re.compile(
    r"\b(?:Baseline|Gaze\s+shift|Physiological\s+reaction|Micro[- ]?acting|Phase\s*\d+|Beat\s*\d+)\s*:\s*",
    re.IGNORECASE,
)
_GADGET_HALLUCINATION_SUBS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"\b(?:discreet\s+|miniature\s+|tiny\s+|hidden\s+|clip[- ]on\s+)?lapel\s+(?:evidence\s+)?(?:camera|recorder|mic(?:rophone)?|device)(?:\s+(?:indicator|light|clip))?\b",
            re.IGNORECASE,
        ),
        "tailored blazer lapel",
    ),
    (
        re.compile(r"\b(?:police\s+|tactical\s+)?body[- ]?cam(?:era)?(?:\s+recorder)?\b", re.IGNORECASE),
        "tailored jacket front",
    ),
)


def clean_micro_acting_and_gadgets(text: str, *, allow_tactical: bool = False) -> str:
    """清除表演标签和附带的衣襟设备提示，保留剧情中明确使用的录音笔、对讲机等道具。"""
    s = str(text or "").strip()
    if not s:
        return ""
    s = _CLINICAL_STAGE_PREFIX_RE.sub("", s)
    clinical = bool(_CLINICAL_STAGE_PREFIX_RE.search(str(text)))
    if clinical and not allow_tactical:
        for pat, rep in _GADGET_HALLUCINATION_SUBS:
            s = pat.sub(rep, s)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _compact_tone_hint(tone: str, max_words: int = 18) -> str:
    """压缩过长的英文声学小作文，防止 40 词 tone 淹没实际中文台词 <d>[Chinese] ... </d>。"""
    s = re.sub(r"\s+", " ", str(tone or "").strip())
    if not s:
        return "natural"
    words = s.split(" ")
    if len(words) <= max_words:
        return s.rstrip(" ,.;:")
    return " ".join(words[:max_words]).rstrip(" ,.;:")


def count_spoken_cn_chars(text: str) -> int:
    """统计中文台词实际需要发声的字数（剔除标点、空格与破折号）。"""
    return len(_CN_SPOKEN_STRIP_RE.sub("", str(text or "")))


def _beat_weight(
    beat: dict[str, Any], target_cps: float, min_spoken_sec: float, min_silent_sec: float,
) -> float:
    line = str(beat.get("line") or beat.get("dialogue") or "").strip()
    chars = count_spoken_cn_chars(line)
    if not chars:
        return min_silent_sec
    # 首尾起落与句内停顿占用真实时间（2.4 字/秒已包含常规停顿，仅追加紧凑句内气口缓冲避免单镜被过度拉长诱发后段漂移）。
    pauses = len(re.findall(r"[，、；。！？,;!?…—]+(?=.+)", line))
    return max(min_spoken_sec, chars / max(1.6, target_cps) + 0.65 + min(0.24, pauses * 0.08))


def plan_scene_takes(
    beats: list[dict[str, Any]], *, focused: bool = False, requested_frames: int = 0, allow_long: bool = True,
) -> list[dict[str, Any]]:
    """按原有拍的边界分段。保留完整台词，只有单拍本身放不下时才启用长场节点。"""
    groups: list[list[dict[str, Any]]] = []
    spent = 0.0
    for idx, beat in enumerate(beats, 1):
        seconds = _beat_weight(beat, 2.4, 3.2, 2.0)
        if seconds * 24 > (719 if allow_long else 362):
            raise ValueError(f"第 {idx} 拍需要约 {seconds:.1f} 秒，超过可用的视频时长，请在完整句之间拆拍")
        if not groups or focused or (spent + seconds) * 24 > 362:
            groups.append([])
            spent = 0.0
        groups[-1].append(beat)
        spent += seconds
    takes = []
    for group in groups:
        # 原场长只约束未拆分的整场。自动分段后不能把整场时长复制到每个小段。
        length = max(124, min(362, requested_frames)) if len(groups) == 1 and not focused else 124
        long_take = len(group) == 1 and _beat_weight(group[0], 2.4, 3.2, 2.0) * 24 > 362
        planned, _ = rebalance_scene_pacing(
            [{"length": length, "beats": group}], min_silent_sec=2.0, max_clip_frames=719 if long_take else 362,
        )
        if long_take:
            planned[0]["context_windows"] = True
        takes.append(planned[0])
    return takes


def can_chain_scene_tail(previous: dict[str, Any] | None, current: dict[str, Any]) -> bool:
    """只让同一段表演的连续动作复用尾帧，反打、换人和证物插镜不能借前一镜构图。"""
    if not previous or not previous.get("beats") or not current.get("beats"):
        return False
    key = current.get("continuity_id") or current.get("scene_id")
    if not key or key != (previous.get("continuity_id") or previous.get("scene_id")):
        return False
    if not current.get("location") or current.get("location") != previous.get("location"):
        return False
    if not previous.get("refs") or previous.get("refs") != current.get("refs"):
        return False
    before, after = previous["beats"][-1], current["beats"][0]
    for item in (current, after):
        if item.get("break_continuity") or item.get("chain_tail") is False or item.get("chain_tail_frames") == 0:
            return False
    for beat in (before, after):
        if beat.get("no_face") or beat.get("eyeline") in ("at_prop", "profile_left", "profile_right"):
            return False
        if beat.get("scale") not in ("medium", "medium_wide", "closeup", "two_shot"):
            return False
        if re.search(r"over[- ]the[- ]shoulder|\bots\b|reverse shot|过肩|反打", str(beat.get("camera") or ""), re.I):
            return False
    focus = after.get("focus") or after.get("speaker")
    if not focus or focus != (before.get("focus") or before.get("speaker")):
        return False
    if before.get("scale") != after.get("scale") or before.get("speaker") != after.get("speaker"):
        return False
    if "continue_action" in after:
        return bool(after["continue_action"])
    return bool(current.get("chain_tail") or after.get("chain_tail") or re.search(
        r"\b(?:continues?|resumes?|still holding|picks up where)\b|接上|继续|延续|接着|紧接|仍握",
        str(after.get("action") or ""), re.I,
    ))


def audit_dialogue_pacing(
    shots: list[dict[str, Any]],
    *,
    max_scene_chars: int = 48,
    max_beat_cps: float = 3.1,
    min_silent_ratio: float = 0.18,
) -> dict[str, Any]:
    """审计整集 H3 整场戏的对白密度、逐拍语速（字/秒）与无声留白占比，检出「台词发赶/机关枪抢拍」风险。"""
    total_chars = 0
    total_sec = 0.0
    silent_sec = 0.0
    overloaded_scenes: list[dict[str, Any]] = []
    rushed_beats: list[dict[str, Any]] = []
    max_observed_cps = 0.0

    for si, s in enumerate(shots or [], 1):
        if not isinstance(s, dict):
            continue
        beats = [b for b in (s.get("beats") or []) if isinstance(b, dict)]
        sc_idx = int(s.get("idx") or si)
        if not beats:
            dur = infer_duration_sec(s)
            c = count_spoken_cn_chars(str(s.get("line") or s.get("dialogue") or ""))
            total_sec += dur
            total_chars += c
            if c == 0:
                silent_sec += dur
            continue
        tot = float(int(s.get("length") or 345) / 24.0)
        wins = scene_beat_windows(s, tot)
        sc_chars = 0
        sc_spoken_beats = 0
        for bi, (b, (st, en)) in enumerate(zip(beats, wins), 1):
            bdur = max(0.3, en - st)
            c = count_spoken_cn_chars(str(b.get("line") or b.get("dialogue") or ""))
            sc_chars += c
            if c == 0:
                silent_sec += bdur
            else:
                sc_spoken_beats += 1
                cps = c / bdur
                if cps > max_observed_cps:
                    max_observed_cps = cps
                if cps > max_beat_cps:
                    rushed_beats.append({
                        "scene": sc_idx,
                        "beat": bi,
                        "chars": c,
                        "window_sec": round(bdur, 2),
                        "cps": round(cps, 2),
                    })
        total_sec += tot
        total_chars += sc_chars
        if sc_chars > max_scene_chars or sc_spoken_beats >= 4:
            overloaded_scenes.append({
                "scene": sc_idx,
                "chars": sc_chars,
                "spoken_beats": sc_spoken_beats,
                "duration_sec": round(tot, 2),
                "cps": round(sc_chars / max(1.0, tot), 2),
            })

    avg_cps = round(total_chars / max(1.0, total_sec), 2)
    silent_ratio = round(silent_sec / max(1.0, total_sec), 3)
    issues: list[str] = []
    if overloaded_scenes:
        issues.append(
            f"{len(overloaded_scenes)} 场对白过密（>{max_scene_chars} 字或 >=4 句连续开口），15 秒内易赶台词"
        )
    if rushed_beats:
        worst = max(rushed_beats, key=lambda x: x["cps"])
        issues.append(
            f"{len(rushed_beats)} 个对白拍窗口偏挤（最高第 {worst['scene']} 场第 {worst['beat']} 拍 {worst['chars']} 字/{worst['window_sec']}s = {worst['cps']} 字/秒）"
        )
    if total_sec > 0 and silent_ratio < min_silent_ratio:
        issues.append(
            f"无声动作/眼神留白占比仅 {silent_ratio * 100:.0f}%（低于 {min_silent_ratio * 100:.0f}% 电影呼吸下限）"
        )
    return {
        "passed": len(issues) == 0,
        "total_chars": total_chars,
        "total_sec": round(total_sec, 2),
        "avg_cps": avg_cps,
        "max_beat_cps": round(max_observed_cps, 2),
        "silent_ratio": silent_ratio,
        "overloaded_scenes": overloaded_scenes,
        "rushed_beats": rushed_beats,
        "issues": issues,
    }


def rebalance_scene_pacing(
    shots: list[dict[str, Any]],
    *,
    target_cps: float = 2.4,
    min_spoken_sec: float = 3.2,
    min_silent_sec: float = 2.8,
    max_clip_frames: int = 362,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """确定性电影节奏呼吸重排器：
    1) 当某场对白需要更多气口时，自动将单场帧长沿 MiniMax-H3 17k+5 网格扩足至 362 帧（15.08s），不白白浪费 1~2 秒留白；
    2) 按每拍真实发声字数 + 句间呼吸气口与无声反应拍权重按比例重分配 `beats[i].at`，
       彻底消除「17 字塞进 2.8 秒抢拍、9 字却占 4.5 秒」的时间窗失衡。
    """
    out: list[dict[str, Any]] = []
    expanded_scenes = 0
    rebalanced_beats = 0
    for s in shots or []:
        if not isinstance(s, dict):
            continue
        sc = dict(s)
        beats = [dict(b) for b in (sc.get("beats") or []) if isinstance(b, dict)]
        if not beats:
            out.append(sc)
            continue

        weights = [_beat_weight(b, target_cps, min_spoken_sec, min_silent_sec) for b in beats]

        ideal_sec = sum(weights)
        old_len = int(sc.get("length") or 328)
        # 若有台词或理想节奏超过当前帧长，主动拉满到 17k+5 网格（最高 362f = 15.08s）换取真实呼吸留白
        want_frames = max(old_len, math.ceil(ideal_sec * 24.0))
        max_k = max(7, (int(max_clip_frames) - 5) // 17)
        k_grid = max(7, min(max_k, int((want_frames - 5 + 16) // 17)))
        new_len = 17 * k_grid + 5
        if new_len > old_len:
            expanded_scenes += 1
        sc["length"] = new_len
        clip_sec = new_len / 24.0

        # 按权重重新分配每一拍的起止时间，保证句长越长窗口越宽、末拍至少留足发声+尾韵窗
        w_sum = sum(weights) or 1.0
        cur_t = 0.0
        changed_here = False
        for idx_b, (b, w) in enumerate(zip(beats, weights)):
            new_at = 0.0 if idx_b == 0 else round(cur_t, 2)
            old_at = round(float(b.get("at") or 0.0), 2)
            if abs(new_at - old_at) >= 0.05:
                changed_here = True
            b["at"] = new_at
            cur_t += clip_sec * (w / w_sum)
        if changed_here:
            rebalanced_beats += len(beats)
        sc["beats"] = beats
        out.append(sc)
    return out, {
        "expanded_scenes": expanded_scenes,
        "rebalanced_beats": rebalanced_beats,
        "total_scenes": len(out),
    }


def build_multishot_scene_prompt(
    shot: dict[str, Any],
    *,
    style_base: str = "",
    portrait_look: str = "auto",
    preset: str = "",
) -> str:
    """整场戏 MiniMax-H3 原生多镜头提示词（官方 [Shot N] + 时间点硬切 + (S1)/(S2) 说话人 + <Picture>/<Audio> 引用）。

    与单镜模式的根本区别：不再写死「锁机位 / ZERO zoom / ONLY ONE human」，而是让同一段生成里
    多个角色同框对戏、按镜头设计做跟拍 / 过肩推近 / 环绕等有动机的运镜，并用具体肢体动作描述表演。
    """
    refs = [str(k).strip() for k in (shot.get("refs") or []) if str(k).strip()]
    cast_desc = dict(shot.get("cast_desc") or {})
    names = dict(shot.get("cast_names") or {})
    voices = dict(shot.get("voices") or {})
    audio_spk = [str(k) for k in (shot.get("_audio_speakers") or [])]
    pic_of = {k: i + 1 for i, k in enumerate(refs)}
    scene_pic = int(shot.get("_scene_ref_index") or 0)
    beats = list(shot.get("beats") or [])
    spk_order: list[str] = []
    inserts_only = bool(beats) and all(b.get("no_face") for b in beats)
    for b in beats:
        sk = str(b.get("speaker") or "").strip()
        if sk and sk not in spk_order:
            spk_order.append(sk)
    sid = {k: i + 1 for i, k in enumerate(spk_order)}

    def who(k: str) -> str:
        nm = names.get(k) or k
        tag = f"<Picture {pic_of[k]}>" if k in pic_of else ""
        s_tag = f"S{sid[k]}" if k in sid else ""
        inner = ", ".join(x for x in (tag, s_tag) if x)
        return f"{nm} ({inner})" if inner else nm

    head: list[str] = []
    for k in refs:
        head.append(f"<Picture {pic_of[k]}> is {names.get(k) or k}" + (f" ({cast_desc[k]})" if cast_desc.get(k) else "") + ".")
    face_of = {str(k): int(v) for k, v in dict(shot.get("_face_ref_index") or {}).items() if k in pic_of}
    for k, j in face_of.items():
        head.append(f"<Picture {j}> is a close-up of {names.get(k) or k}'s face — the same person as <Picture {pic_of[k]}>; match these exact facial features.")
    angle_of = {str(k): int(v) for k, v in dict(shot.get("_angle_ref_index") or {}).items() if k in pic_of}
    for k, j in angle_of.items():
        head.append(f"<Picture {j}> is a 3/4 side-profile view of {names.get(k) or k} — the same person as <Picture {pic_of[k]}>; preserve their exact nose bridge, jawline and hairstyle from angled and over-the-shoulder shots.")
    for vi, vdesc in enumerate(list(shot.get("_motion_ref_descs") or []), start=1):
        head.append(f"<Video {vi}> is a motion reference: {vdesc}. Follow its body movement, timing and camera motion, but keep the characters, costumes and location described here.")
    if shot.get("_has_tail_guide"):
        head.append(
            "Continue seamlessly from the opening guide frames' exact lighting, color temperature, wardrobe, framing momentum, and ambient sound with zero flash or jump cut."
        )
    location = str(shot.get("location_desc") or shot.get("location") or "").strip()
    lighting = str(shot.get("lighting") or "").strip()
    light_geo = str(shot.get("light_geography") or "").strip() or infer_lighting_geography(location, lighting, style_base)
    if scene_pic:
        head.append(
            f"<Picture {scene_pic}> is the exact location of this scene" + (f" ({location})" if location else "") + "; "
            f"ALL shots take place in this same place of <Picture {scene_pic}>" + (f" under the same {lighting}" if lighting else "") + "."
        )
    elif location:
        # 实测：场景母图当参考图会稀释人脸权重（特写 0.80 -> 0.46），默认改用文字锁定同一地点与光线
        head.append(
            f"ALL shots take place in the same location ({location})" + (f" under the same {lighting}" if lighting else "")
            + " — never cut to a different room, indoors elsewhere, or a different time of day."
        )
    if light_geo:
        head.append(light_geo.rstrip(".") + ".")
    if refs and not inserts_only:
        head.append(
            "Every character's face must match their reference picture exactly in every shot; "
            "ignore any room wall, window, candle, oil lamp, or background behind the person inside the reference pictures and stage every character strictly in the scene location below."
        )
    windows = scene_beat_windows(shot)
    # 旧制片脚本已锁帧且可能有缓存，不能原地扩拍。只有窗口容纳得下时才指定慢语速。
    spoken = [(b, end - start) for b, (start, end) in zip(beats, windows) if b.get("line")]
    relaxed = all(_beat_weight(b, 2.5, 0.0, 0.0) <= span for b, span in spoken)
    rhythm = ""
    if spoken:
        rhythm = (
            "Use conversational Mandarin (~2.0-2.5 Chinese characters per second), breathing at punctuation. "
            if relaxed else
            "Match each line to its allotted time. Begin speaking promptly and preserve every syllable. "
        ) + "Use natural emphasis, never rushed or monotone. "
    for j, k in enumerate(audio_spk):
        if k in sid:
            head.append(
                f"The exact standard Mainland Mandarin voice timbre of <Audio {j + 1}> is strictly matched for (S{sid[k]}) {names.get(k) or k}, "
                "matching ONLY the vocal timbre, with natural breath and pitch variation."
            )

    same_place = ""
    if location or scene_pic:
        same_place = " in the same location" + (f" of <Picture {scene_pic}>" if scene_pic else "") + (f" ({lighting})" if lighting else "")
    parts: list[str] = []
    style = (style_base or "").strip()
    if inserts_only:
        style = strip_human_skin_clauses(style)
    eyeline_intro = "" if not spoken or inserts_only else (
        "Direct full-frontal camera-aligned cinematography on every speaking close-up and medium shot: "
        "place the lens at the scene partner's eye position for dialogue, with bright eye catchlights. "
        "Preserve screen direction across reverse angles. "
    )
    eff_look = str(shot.get("portrait_look") or portrait_look or "auto")
    skin_clause = "" if inserts_only else video_skin_look_clause(eff_look, preset=preset, style_base=style)
    intro = (
        f"{style + '. ' if style else ''}"
        + (f"Location: {location}" + (f", {lighting}" if lighting else "") + ". " if location else "")
        + ("" if inserts_only else "A gesture starts in response to what was just heard or seen, then settles. ")
        + eyeline_intro
        + (f"{skin_clause}. " if skin_clause else "")
        + "Execute only the specified camera move. NEVER add unprompted forward push-in or zoom drift. "
        + rhythm
        + "Strictly no on-screen text, subtitles, captions, logos or watermark. "
    )
    _oblique_re = re.compile(
        r"\b(?:turns?\s+to\s+[^,.;]{1,36}\s+off[- ]?(?:screen|camera)|looking\s+off[- ]?(?:screen|camera)|"
        r"glances?\s+off[- ]?(?:screen|camera)|in\s+(?:a\s+)?(?:3/4|three[- ]quarter|side)[- ]?profile)\b",
        re.IGNORECASE,
    )
    # 清洗容易被视频模型字面涂成亮色块的局部脸部发红描述（如 nose flushing pink -> 桃红鼻尖），不影响任何剧情与人物创作自由
    _face_stain_re = re.compile(
        r"\b(?:the\s+tip\s+of\s+(?:her|his|their)\s+nose\s+(?:flushing|turning)\s+(?:pink|red|crimson)|"
        r"(?:her|his|their)\s+nose\s+tip\s+(?:reddens?|flushes?\s+(?:pink|red)|turns?\s+(?:pink|red))|"
        r"nose\s+(?:flushing|turning)\s+(?:bright\s+)?(?:pink|red|crimson))\b",
        re.IGNORECASE,
    )
    allow_tac = bool(shot.get("weapon_action") or shot.get("allow_tactical_gadgets"))
    previous_prop = str(shot.get("previous_prop_state") or "").strip()
    from filmkit.pipeline.vlm_qc import required_events
    scene_events = required_events(shot.get("must_show_events"))
    if scene_events:
        head.append("Show these required actions in the scene: " + "; ".join(scene_events) + ".")
    if previous_prop and not shot.get("break_continuity"):
        head.append(f"At the cut, preserve this prior prop state if visible: {previous_prop}.")
    for i, b in enumerate(beats):
        cam = clean_micro_acting_and_gadgets(str(b.get("camera") or "").strip(), allow_tactical=allow_tac)
        raw_act = clean_micro_acting_and_gadgets(str(b.get("action") or "").strip(), allow_tactical=True)
        raw_micro = clean_micro_acting_and_gadgets(str(b.get("micro_acting") or "").strip(), allow_tactical=allow_tac)
        reaction = clean_micro_acting_and_gadgets(str(b.get("reaction") or "").strip(), allow_tactical=allow_tac)
        act = _face_stain_re.sub("eyes glistening softly with natural even skin tone", raw_act)
        micro = _face_stain_re.sub("eyes glisten softly with natural even skin tone", raw_micro)
        all_char_keys = list(dict.fromkeys([*refs, *spk_order, *list(names.keys())]))
        for k in all_char_keys:
            act = act.replace("{" + k + "}", who(k))
            cam = cam.replace("{" + k + "}", who(k))
            micro = micro.replace("{" + k + "}", who(k))
            reaction = reaction.replace("{" + k + "}", who(k))
        seg = f"[Shot {i + 1}] "
        if i > 0:
            seg += f"At {_fmt_ts(windows[i][0])}, hard cut to "
        cam_cls = classify_camera_move(cam, str(b.get("camera_move") or b.get("motion") or ""))
        if cam and cam_cls in ("unanchored", "locked_static") and not _CAM_ANTI_PUSH_PHRASE_RE.search(cam):
            cam = f"{cam.rstrip(' ,.;')}, holding stationary camera distance with zero forward push-in or zoom"
        seg += (cam[0].lower() + cam[1:] if (i > 0 and cam) else cam)
        seg += (same_place if (i > 0 and same_place and "same location" not in cam) else "") + ". "
        b_eye = str(b.get("eyeline") or "").strip().lower()
        b_scale = str(b.get("scale") or b.get("shot_scale") or "").strip().lower()
        if len(beats) == 1:
            seg += "Single continuous unbroken camera take from first frame to final frame with zero mid-shot jump cuts or sudden scale jumps. "
        if cam_cls in ("locked_static", "unanchored", "rack_focus"):
            seg += "Keep the same field of view, frame edges and background landmarks at the start, midpoint and end. "
            if not b.get("no_face"):
                seg += "Keep headroom and subject size stable; let the gesture carry the change. "
        if not b.get("no_face") and b_scale in ("medium", "closeup", "two_shot"):
            if cam_cls in ("locked_static", "unanchored", "rack_focus", "truck_lateral", "pan", "pedestal_tilt", "arc_orbit"):
                frame = {"medium": "waist-up", "closeup": "head and shoulders", "two_shot": "both people waist-up"}[b_scale]
                seg += f"Open already framed on {frame}. Retain this crop and apparent size through the final frame. "
            elif cam_cls == "push_in":
                seg += "Begin at the specified framing and move only slightly. Stop before cropping the chin or hairline. "
        if b_scale == "two_shot" and not b.get("no_face"):
            seg += (
                "Two-character same-frame staging: keep both characters visibly together in the same 35mm vertical frame throughout the entire shot "
                "interacting naturally in shared space while the speaking character's face and eyes face clearly toward the camera lens. "
            )
        line = str(b.get("line") or "").strip()
        spk = str(b.get("speaker") or "").strip()
        cam_low = cam.lower()
        is_explicit_non_frontal = (
            bool(b.get("no_face"))
            or b_eye in ("profile_left", "profile_right", "at_prop")
            or b_scale in ("wide", "ots", "extreme_closeup", "two_shot")
            or "over-the-shoulder" in cam_low
            or "over the shoulder" in cam_low
            or "profile" in cam_low
        )
        want_frontal_speak = bool(line and spk and not is_explicit_non_frontal)
        listener = str(b.get("listener") or "").strip()
        if b.get("no_face"):
            seg += "Insert detail only: show the object and contact point, keeping faces outside the frame. "
        elif b_scale == "ots" or "over-the-shoulder" in cam_low or "over the shoulder" in cam_low:
            partner = who(listener) if listener and listener != spk else "the listener"
            seg += f"Frame over the shoulder of {partner}, using the near shoulder as a soft foreground edge. "
            if spk and line:
                seg += f"{who(spk)} speaks frontally with both eyes aligned directly into the camera lens. "
        elif b_scale == "two_shot":
            if (b_eye == "to_camera" or (line and spk)) and not b.get("no_face"):
                seg += (
                    "Natural dual-character frontal clarity within the 35mm two-shot: active speaker's face and eyes face clearly toward the camera lens "
                    "with bright catchlights and natural blinking while the co-star listens and reacts dynamically with natural breathing and living micro-expressions "
                    "in the same frame without cropping to a solo close-up. "
                )
        elif not is_explicit_non_frontal and (b_eye == "to_camera" or want_frontal_speak):
            seg += "Direct full-frontal straight-on framing facing squarely into the camera lens: full front face symmetrical to the lens and both eyes aligned directly straight at the camera while speaking, bright eye catchlights, vivid living micro-expressions and natural blinking. "
            if act and want_frontal_speak:
                act = _oblique_re.sub("faces squarely straight toward the camera", act)
        elif b_eye == "at_prop":
            seg += EYELINE_DIRECTIVES["at_prop"].rstrip(".") + ". "
        elif b_eye == "near_axis" and not is_explicit_non_frontal:
            seg += "Direct front-facing framing: full front face angled squarely toward the camera with both eyes aligned straight toward the lens, bright catchlights and vivid facial micro-expressions. "
        elif b_eye in EYELINE_DIRECTIVES and b_eye not in ("each_other", "at_prop", "to_camera"):
            seg += EYELINE_DIRECTIVES[b_eye].rstrip(".") + ". "
        elif b_scale == "closeup" and not b.get("no_face") and "profile" not in cam_low and "over-the-shoulder" not in cam_low:
            seg += "Direct front-facing clarity with full front face and both eyes facing squarely toward the camera lens. "
        if listener and listener != spk and not b.get("no_face"):
            if reaction and reaction not in act:
                seg += f"Silent reaction from {who(listener)}: {reaction.rstrip('.')}. "
            elif not reaction and b_scale != "ots":
                seg += f"{who(listener)} stays silent; let the speaker's last words interrupt the listener's gesture before the cut. "
        if act:
            seg += act.rstrip(".") + ". "
        if micro and not b.get("no_face"):
            seg += micro.rstrip(".") + ". "
        for event in required_events(b.get("must_show_events")):
            if event not in seg:
                seg += f"Show this action in this beat: {event}. "
        prop = str(b.get("prop_state") or (shot.get("prop_state") if len(beats) == 1 else "") or "").strip()
        if prop:
            seg += f"Visible prop continuity: {prop}. Preserve its design, material and color through any handover. "
        if b.get("sound") and len(beats) > 1:
            seg += f"Sync this sound only to the visible action in this beat: {b['sound']}. "
        beat_blob = f"{cam} {act} {micro} {prop}"
        if prop_guard := text_prop_direction(beat_blob):
            seg += prop_guard + " "
        if _COMPLEX_ACTION_RE.search(beat_blob):
            seg += (
                "Action cut-on-impact clarity: preserve crisp distinct hand silhouettes, natural five-finger anatomy, "
                "and rigid straight weapon/prop geometry through the decisive impact pose — zero rubbery bending or fused limbs. "
            )
        if line and spk:
            tone = _compact_tone_hint(str(b.get("tone") or "natural").strip())
            vspec = str(voices.get(spk) or "natural voice speaking standard Mainland Mandarin with accurate four tones, zero regional accent").strip()
            vocal_prep, vocal_style, clean_vspec = _compile_expressive_vocal_direction(tone, vspec)
            span = windows[i][1] - windows[i][0]
            seg += f"Complete this line within {span:.2f}s. "
            frontal_prefix = "Facing squarely front-on with both eyes aligned directly into the camera lens, " if want_frontal_speak else ""
            seg += f"{frontal_prefix}{vocal_prep}(S{sid[spk]}) says {vocal_style} in a {clean_vspec}, {tone}: <d>[Chinese] {line} </d> "
        else:
            seg += "Silent visual breathing beat with zero spoken dialogue. Complete the visible action and let the resulting change register. "
        parts.append(seg.strip())
    own_sound = beats[0].get("sound") if len(beats) == 1 else None
    sound = str(own_sound or shot.get("sound") or "Authentic realistic on-location ambience and natural foley.").strip()
    if (len(beats) == 1 and not own_sound and not shot.get("continuity_id")
            and re.search(r"_s\d+_b\d+$", str(shot.get("scene_id") or ""))):
        # 早期聚焦脚本每拍都带着同一段整场拟音，不能让夹在中间的听者镜也响起摔包、脚步等冲击声。
        sound = str(shot.get("ambience") or "Natural location ambience; synchronize foley only to visible movement in this take.")
    music = str(shot.get("music") or "None.").strip()
    head_txt = " ".join(head)
    return (
        (f"{head_txt}\n\n" if head_txt else "")
        + f"integrated_multimodal_description: {intro}{' '.join(parts)}\n"
        + f"overall_soundscape: {sound}\n"
        + f"non_diegetic_music: {music}"
    )


def generate_character_angle_ref(
    portrait_path: Path,
    dst_path: Path,
    *,
    character_desc: str = "",
    angle: str = "three_quarter",
    aspect: str = "vertical",
    min_arcface: float = 0.52,
    portrait_look: str = "auto",
    preset: str = "",
) -> Path | None:
    """基于角色正面定妆照生成同光影、同服化的 3/4 侧脸参考照，并用 512 维 ArcFace 拦截变脸废图。"""
    src, dst = Path(portrait_path), Path(dst_path)
    if not src.is_file():
        return None
    if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size > 10_000:
        return dst
    from filmkit.pipeline import vlm_qc
    from filmkit.serve import engines as srv_engines

    ang_desc = (
        "three-quarter 45-degree side-profile chest-up portrait turning slightly to the side (not staring into the camera)"
        if angle == "three_quarter"
        else "clean side-profile chest-up portrait"
    )
    look_txt = portrait_casting_look_clause(portrait_look, preset=preset, style_base=character_desc)
    prompt = (
        f"Photorealistic high-budget Chinese cinema character turnaround reference of the EXACT same person in the reference image ({character_desc}). "
        f"Show a {ang_desc}. Preserve the exact same facial bone structure, nose bridge, jawline, age, hair, headwear, and wardrobe as the reference portrait. "
        "Place the subject against a clean, plain, soft out-of-focus neutral backdrop with strictly ZERO windows, ZERO oil lamps, ZERO candles, ZERO room furniture or architecture behind them. "
        f"{look_txt}, 50mm portrait prime lens, zero text or watermark."
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dst.with_suffix(".tmp.jpg")
    for attempt in range(2):
        try:
            srv_engines._generate_via_gemini_image(prompt, [src], {}, tmp_out, aspect=aspect)
            if not tmp_out.is_file() or tmp_out.stat().st_size < 10_000:
                continue
            sim = vlm_qc._compute_arcface_via_local_facefusion(src, tmp_out, min_sim=float(min_arcface))
            if sim is None or sim.get("passed"):
                tmp_out.replace(dst)
                return dst
        except Exception:
            continue
        finally:
            tmp_out.unlink(missing_ok=True)
    return None


def build_cinema_h3_prompt(
    shot: dict[str, Any],
    *,
    style_base: str = "",
    voice_spec: str = "",
    has_voice_anchor: bool = False,
    ref_desc: str = "",
    action_physics: bool = False,
    portrait_look: str = "auto",
    preset: str = "",
) -> str:
    """标准电影级 MiniMax-H3 多模态提示词构造器：
    - 自动注入 28mm/35mm/50mm OTS/85mm/100mm 电影景别、机位角度、运镜与正脸视线；
    - 按 portrait_look（auto / luminous_fair / natural_balanced / gritty_cinema）自动匹配肤质与布光审美；
    - 正确区分「有对白镜」与「无台词空镜/反应镜/道具大特写」（无台词时彻底省略 <d>...</d> 并禁说胡话）；
    - action_physics=True 或镜头标注 weapon_action=True 时自动追加武器几何刚体锁与实战物理约束（杜绝软枪管/错乱扳机）。
    """
    eff_look = str(shot.get("portrait_look") or portrait_look or "auto")
    if is_scene_shot(shot):
        return build_multishot_scene_prompt(shot, style_base=style_base, portrait_look=eff_look, preset=preset)
    cinema = compile_shot_cinematography(shot)
    no_face = is_no_face_shot(shot)
    refs = (ref_desc or str(shot.get("ref_desc") or "")).strip()
    line = str(shot.get("line") or shot.get("dialogue") or "").strip()
    if line and has_voice_anchor:
        refs = (refs + " The exact standard Mainland Mandarin voice timbre of <Audio 1> is strictly matched for (S1).").strip()

    action = clean_micro_acting_and_gadgets(
        str(shot.get("action") or shot.get("prompt") or "").strip(),
        allow_tactical=True,
    )
    if not no_face and action:
        action = re.sub(r"\bwithout\s+blinking\b", "with calm natural blinks", action, flags=re.I)
        action = re.sub(r"\bunblinking\b", "composed steady", action, flags=re.I)
    sound = str(shot.get("sound") or "Authentic realistic on-location ambient room tone and natural foley.").strip()
    eff_style = strip_human_skin_clauses(style_base) if no_face else style_base.strip()
    style_part = f"{eff_style}. " if eff_style else ""
    loc_str = str(shot.get("location_desc") or shot.get("location") or "").strip()
    light_str = str(shot.get("lighting") or "").strip()
    explicit_geo = str(shot.get("light_geography") or "").strip()
    light_geo_part = ""
    if explicit_geo:
        light_geo_part = explicit_geo.rstrip(".") + ". "
    elif loc_str or light_str:
        light_geo_part = infer_lighting_geography(loc_str, light_str, style_base).rstrip(".") + ". "
    weapon_guard = ""
    if action_physics or shot.get("weapon_action"):
        weapon_guard = (
            "Strictly preserve rigid straight steel barrel, optical scope, tactical rail, stock, armor plates and exact prop geometry from the reference images and first frame — "
            "zero rubbery bending, zero warping barrels, zero extra weapons or mangled hands; "
            "render authentic physical recoil, crisp realistic muzzle flash, rain mist, firelight sparks and grounded live-action weight. "
        )
    elif shot.get("prop_refs"):
        weapon_guard = (
            "Strictly preserve the exact rigid geometry, material texture, proportions and steady placement of every featured prop from the reference images and first frame — "
            "zero warping, zero morphing, zero unprompted fire, flames, smoke or sparks, zero duplicate objects or mangled hands. "
        )
    if prop_guard := text_prop_direction(f"{action} {shot.get('prop_state') or ''}"):
        weapon_guard += prop_guard + " "
    if not (action_physics or shot.get("weapon_action")) and _COMPLEX_ACTION_RE.search(action):
        weapon_guard += (
            "Action cut-on-impact clarity: keep crisp distinct hand silhouettes, natural five-finger anatomy, "
            "and rigid straight weapon geometry — zero rubbery bending or fused limbs. "
        )
    from filmkit.pipeline.vlm_qc import required_events
    events = required_events(shot.get("must_show_events"))
    events_guard = (
        f"Mandatory peak physical action that MUST visibly occur on screen before the clip ends: {'; '.join(events)}. "
        if events else ""
    )

    if line:
        tone = _compact_tone_hint(str(shot.get("tone") or shot.get("acting") or "natural expressive live-action cadence").strip())
        vspec = (voice_spec or "natural mainland Chinese voice speaking conversational Mainland Mandarin with accurate four tones, zero regional accent").strip()
        vocal_prep, vocal_style, clean_vspec = _compile_expressive_vocal_direction(tone, vspec)
        speech_block = (
            f"Starting smoothly around 0.35 seconds and finishing every single Chinese character cleanly before the clip ends, "
            f"{vocal_prep}(S1) says {vocal_style} in a {clean_vspec}, {tone}: <d>[Chinese] {line} </d>"
        )
    else:
        speech_block = (
            "Pure wordless visual cinema beat and authentic on-location foley sound only — "
            "strictly ZERO speech, ZERO dialogue, ZERO mumbling, ZERO voiceover."
        )

    if no_face:
        surface_guard = (
            "Continuous locked-off single-take macro detail cinematography from frame 1 to final frame — "
            "focus purely on tactile materials and authentic environmental physics matching the first frame, "
            "strictly NO camera cuts, NO on-screen text, NO subtitles, NO captions, NO readable logos, NO watermark. "
        )
    else:
        skin_clause = video_skin_look_clause(eff_look, preset=preset, style_base=style_base)
        surface_guard = (
            "Single continuous unbroken camera take seamlessly continuing from frame 1 to final frame with ZERO mid-shot jump cuts, "
            "ZERO sudden zoom-in crop jumps, ZERO abrupt angle switches, ZERO posture teleporting, and ZERO invented background walls or paintings. "
            "Restrained authentic prestige-cinema human acting: full front face and both eyes aligned squarely toward the camera lens while speaking, natural blinking, subtle living eye micro-movements, organic breathing pauses, relaxed realistic mouth articulation — "
            "zero exaggerated theatrical mugging, zero locked sorrowful furrowed brows, zero artificial O-shaped mouth, and zero abrupt mask-like mood snaps. "
            + (f"{skin_clause} " if skin_clause else "")
            + "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text or logos on props, NO watermark). "
        )

    body = (
        f"integrated_multimodal_description: [Shot 1] {style_part}{light_geo_part}{cinema}. {action} "
        f"{weapon_guard}{events_guard}{surface_guard}{speech_block}\n"
    )
    prefix = f"{refs}\n\n" if refs else ""
    return (
        f"{prefix}{body}"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure authentic on-location foley sound only, zero background music."
    )


def generate_scene_master_plate(
    out_path: str | Path,
    *,
    scene_name: str,
    scene_desc: str,
    lighting: str = "",
    weather: str = "",
    view: str = "wide",
    aspect: str = "vertical",
    settings: dict[str, Any] | None = None,
) -> Path:
    """生成「场景母图圣经（Scene Bible）」纯无人空景基准板，锁死同一场景跨镜头的建筑布局、砖石材质、光源与色温。"""
    from filmkit.serve import engines as srv_engines

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    view_hint = {
        "wide": "28mm wide establishing architectural plate revealing full spatial layout, wall/floor texture, horizon landmarks and light sources",
        "reverse": "35mm reverse-angle architectural plate of the exact same location looking from the opposite side of the 180-degree axis",
        "high_angle": "35mm dramatic high-angle master environment plate showing ground texture, perimeter walls and spatial depth",
        "medium": "50mm mid-distance architectural environment plate showing foreground crenellations/props and background structure",
    }.get(str(view or "wide").strip().lower(), "28mm wide establishing architectural environment plate")
    light_part = f"Lighting & color palette: {lighting.strip()}. " if (lighting or "").strip() else ""
    weather_part = f"Weather & atmosphere: {weather.strip()}. " if (weather or "").strip() else ""
    prompt = (
        f"High-budget Chinese cinema UNINHABITED empty location master plate for Scene Bible: {scene_name} — {scene_desc}. "
        f"Camera framing: {view_hint}. {light_part}{weather_part}"
        "ARRI Alexa 35 photorealistic set photography, authentic tactile materials matching the scene setting and era, grounded lighting continuity, "
        "strictly ZERO people, ZERO humans, ZERO faces, ZERO silhouettes, ZERO text, ZERO watermarks."
    )
    st = dict(settings or {})
    return srv_engines._generate_via_gemini_image(prompt, [], st, out_p, aspect=aspect)


def generate_prop_reference_sheet(
    out_path: str | Path,
    *,
    prop_name: str,
    prop_desc: str,
    category: str = "weapon",
    aspect: str = "square",
    settings: dict[str, Any] | None = None,
) -> Path:
    """生成「道具/武器/装备圣经（Prop Bible）」标准工业参考照，用于跨镜锁死枪械、盔甲、载具与关键信物外形。"""
    from filmkit.serve import engines as srv_engines

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cat_hint = {
        "weapon": "authentic military tactical firearm / historical weapon prop studio product reference photograph",
        "gear": "authentic tactical armor / historical lamellar armor & field equipment prop reference photograph",
        "vehicle": "authentic cinematic vehicle / warhorse tack prop reference photograph",
        "artifact": "authentic tactile close-up cinema hero prop reference photograph",
    }.get(str(category or "weapon").strip().lower(), "authentic cinema hero prop reference photograph")

    prompt = (
        f"High-resolution photorealistic {cat_hint} of: {prop_name} — {prop_desc}. "
        "Clean 3/4 side hero angle resting clearly centered on a matte dark charcoal-slate studio table under soft neutral 5200K diffused studio lighting, "
        "razor-sharp metallic/leather/polymer/ceramic micro-textures, authentic cinema hero-prop realism matching its era and condition, "
        "strictly NO human hands, NO background clutter, NO text labels, NO callout arrows, NO watermarks."
    )
    st = dict(settings or {})
    return srv_engines._generate_via_gemini_image(prompt, [], st, out_p, aspect=aspect)


def generate_wardrobe_identity_ref(
    face_crop_path: str | Path,
    out_path: str | Path,
    *,
    character_desc: str,
    outfit_desc: str,
    scene_lighting: str = "clean soft diffused 5400K natural frontal daylight",
    aspect: str = "vertical",
    harmonize_anchor: str | Path | None = None,
    harmonize_strength: float = 0.50,
    portrait_look: str = "auto",
    preset: str = "",
    settings: dict[str, Any] | None = None,
) -> Path:
    """身份与服装解耦换装生图：仅输入纯脸部特写（只锁五官）+ 新服装/新光影描述，生成跨集新造型定妆照。

    支持按 aspect（vertical/landscape/square）输出精准画幅，并在传入 harmonize_anchor（同场景女主定妆照）时
    自动做肤色与色温对齐，杜绝配角与女主跨场肤色割裂。
    """
    from filmkit import video as vid
    from filmkit.serve import engines as srv_engines

    face_p = Path(face_crop_path).resolve()
    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    if not face_p.is_file():
        raise FileNotFoundError(f"纯面部身份参考照不存在: {face_p}")
    eff_look = portrait_look if portrait_look != "auto" else str((settings or {}).get("portrait_look") or "auto")
    look_txt = portrait_casting_look_clause(eff_look, preset=preset, style_base=character_desc)
    prompt = (
        f"Photorealistic Chinese cinema medium-portrait still of the EXACT same person from the reference face photo ({character_desc}). "
        f"Preserve 100% of their exact facial bone structure, eyes, eyebrows, nose and lips, "
        f"while dressing them in a BRAND-NEW outfit: {outfit_desc}. "
        f"Lighting and atmosphere: {scene_lighting}. "
        f"{look_txt}; shot on 50mm portrait cinema prime lens, zero text or watermark."
    )
    st = dict(settings or {})
    res = srv_engines._generate_via_gemini_image(prompt, [face_p], st, out_p, aspect=aspect)
    if harmonize_anchor:
        anc_p = Path(harmonize_anchor).resolve()
        if anc_p.is_file() and anc_p != out_p:
            vid.harmonize_portrait_to_anchor(vid.find_ffmpeg(None), anc_p, res, res, strength=float(harmonize_strength))
    return res


def generate_scene_first_frame(
    ref_paths: list[str | Path],
    out_path: str | Path,
    *,
    shot: dict[str, Any],
    scene_desc: str,
    aspect: str = "vertical",
    scene_plate_paths: list[str | Path] | None = None,
    prev_frame_path: str | Path | None = None,
    settings: dict[str, Any] | None = None,
) -> Path:
    """为全景 / 过肩（OTS）/ 多人站位 / 无脸微距镜头生成锁定画幅、机位、场景母图与服装的电影首帧图（供 H3 first_frame 锚定）。"""
    from filmkit.serve import engines as srv_engines

    ordered_refs: list[Path] = []
    seen_refs: set[Path] = set()
    scene_plates: list[Path] = []
    for p in list(scene_plate_paths or []):
        rp = Path(p).resolve()
        if rp.is_file() and rp not in seen_refs:
            ordered_refs.append(rp)
            scene_plates.append(rp)
            seen_refs.add(rp)
    prev_p: Path | None = None
    if prev_frame_path:
        cand_prev = Path(prev_frame_path).resolve()
        if cand_prev.is_file() and cand_prev not in seen_refs:
            ordered_refs.append(cand_prev)
            prev_p = cand_prev
            seen_refs.add(cand_prev)
    for p in list(ref_paths or []):
        rp = Path(p).resolve()
        if rp.is_file() and rp not in seen_refs:
            ordered_refs.append(rp)
            seen_refs.add(rp)
    if not ordered_refs:
        raise FileNotFoundError("至少需要 1 张有效角色、道具或场景参考照用于生成场景首帧")

    out_p = Path(out_path).resolve()
    out_p.parent.mkdir(parents=True, exist_ok=True)
    no_face = is_no_face_shot(shot)
    cinema_dir = compile_shot_cinematography(shot)
    action = str(shot.get("action") or shot.get("prompt") or "").strip()
    has_explicit_ff = bool(str(shot.get("first_frame_prompt") or "").strip())
    moment_clause = (
        "This is the OPENING FRAME (t=0.0s) right before peak action: strictly depict the exact initial posture/setup described above, with ZERO premature muzzle flash, explosion, or climax motion blur."
        if has_explicit_ff
        else f"Opening moment (t=0.0s): {action}."
    )
    scene_lock_clause = (
        "SCENE BIBLE ARCHITECTURAL LOCK: Match the exact background walls, masonry brick texture, watchtower/landmark silhouettes, "
        "light source placement, rain/atmosphere and color temperature from the provided uninhabited Scene Bible plate(s) — zero teleporting architecture or palette drift. "
        if scene_plates else ""
    )
    prev_lock_clause = (
        "ADJACENT-SHOT CONTINUITY: Maintain consistent lighting direction, wet surface sheen, smoke/rain density and set dressing from the preceding shot in the same scene while framing the new camera angle cleanly. "
        if prev_p else ""
    )
    if no_face:
        subject_clause = (
            "Pure tactile macro prop/detail still frame with ZERO human faces: preserve 100% of every referenced weapon/prop's exact rigid geometry, "
            "metallic finish, optics and fasteners on the exact wet surface from the scene reference, strictly NO on-screen text, subtitles, or watermarks."
        )
    else:
        eff_look = str(shot.get("portrait_look") or (settings or {}).get("portrait_look") or "auto")
        skin_txt = video_skin_look_clause(eff_look, style_base=scene_desc)
        subject_clause = (
            "Preserve 100% of each referenced character's exact facial identity and every referenced weapon/prop's exact rigid geometry while staging them in natural live-action blocking "
            + (f"({skin_txt}, " if skin_txt else "(")
            + "strictly NO on-screen text, subtitles, or watermarks)."
        )
    prompt = (
        f"Single crisp high-budget Chinese cinema movie still frame. {cinema_dir}. "
        f"Opening frame scene & blocking: {scene_desc}. "
        f"{scene_lock_clause}{prev_lock_clause}{moment_clause} {subject_clause}"
    )
    st = dict(settings or {})
    return srv_engines._generate_via_gemini_image(prompt, ordered_refs, st, out_p, aspect=aspect)
