"""镜头级混合模型智能路由引擎与成本估算器（v6.0.0）：
依据镜头特征（景别、对白、出场人数、必达动作、空镜/反应镜类型）与当前可用引擎状态，
在 H3 / LTX-2.5 / Wan 2.2 / Seedance 2.5 (Volc Ark) / Kling 3.0 (OpenAI Compat) / Gemini Omni 之间智能分流，
并输出透明的单镜耗时与成本预估，兼顾画质上限、生成速度与 API/算力预算。
"""
from __future__ import annotations

from typing import Any

# 各引擎参考基准（用于开拍前预算预览与实测 usage_logs 估算，单位：USD / 秒 与 墙钟耗时秒 / 秒视频）
ENGINE_PROFILES: dict[str, dict[str, Any]] = {
    "comfy_h3": {
        "label": "MiniMax-H3 (ComfyUI)",
        "cost_per_sec_usd": 0.018,
        "wall_sec_per_video_sec": 22.0,
        "native_audio": True,
        "strengths": ("hero_dialogue", "multi_character", "complex_physics", "face_lock"),
    },
    "comfy_ltx25": {
        "label": "LTX-2.5 (ComfyUI 高速多镜)",
        "cost_per_sec_usd": 0.005,
        "wall_sec_per_video_sec": 4.5,
        "native_audio": True,
        "strengths": ("broll_atmosphere", "fast_draft", "multi_shot"),
    },
    "comfy_wan22": {
        "label": "Wan 2.2 (ComfyUI 商免开源)",
        "cost_per_sec_usd": 0.009,
        "wall_sec_per_video_sec": 12.0,
        "native_audio": False,
        "strengths": ("broll_atmosphere", "stylized_action", "lora_flex"),
    },
    "volc_ark": {
        "label": "Seedance 2.5 (火山方舟免抢卡)",
        "cost_per_sec_usd": 0.042,
        "wall_sec_per_video_sec": 8.0,
        "native_audio": True,
        "strengths": ("hero_dialogue", "multi_character", "luminous_portrait", "no_gpu_queue"),
    },
    "openai_compat": {
        "label": "商业网关 (Kling 3.0 / Veo)",
        "cost_per_sec_usd": 0.065,
        "wall_sec_per_video_sec": 10.0,
        "native_audio": True,
        "strengths": ("hero_dialogue", "multi_character", "complex_physics", "no_gpu_queue"),
    },
    "gemini_omni": {
        "label": "Google Gemini Omni (多图锁脸)",
        "cost_per_sec_usd": 0.050,
        "wall_sec_per_video_sec": 9.0,
        "native_audio": True,
        "strengths": ("hero_dialogue", "face_lock", "no_gpu_queue"),
    },
}

VALID_ROUTING_POLICIES = ("quality_first", "balanced", "speed_economy", "draft_fast")


def build_180_spatial_guardrail(shot: dict[str, Any]) -> str:
    """为多人同框/正反打对白镜头生成 180 度轴线与左右站位空间护栏，防止身份互换与穿帮。"""
    cast = [str(x).strip() for x in (shot.get("cast") or []) if str(x).strip()]
    if len(cast) < 2:
        return ""
    scale = str(shot.get("shot_scale") or "medium").strip().lower()
    if scale in ("two_shot", "ots", "medium", "wide"):
        return (
            f"180-degree camera axis locked: keep {cast[0]} consistently on screen-left facing right, "
            f"{cast[1]} consistently on screen-right facing left, stable eyeline match and wardrobe identity."
        )
    return (
        f"180-degree spatial continuity locked between {cast[0]} and {cast[1]}; "
        "preserve consistent facing direction, wardrobe and facial identity."
    )


def _is_volc_ark_configured(st: dict[str, Any]) -> bool:
    """判断当前是否配置了火山方舟 Ark / Seedance 视频接口（不受 video_i2v_engine='auto' 限制）。"""
    base = str(st.get("video_api_base_url") or "").strip().lower()
    if not base:
        return False
    if any(tok in base for tok in ("volces.com", "volcengine.com", "bytepluses.com", "/contents/generations/tasks")):
        return True
    if "/api/v3" in base:
        model = str(st.get("video_api_model") or "").strip().lower()
        return (not model) or any(k in model for k in ("seedance", "doubao", "dreamina"))
    return False


def detect_available_engines(settings: dict[str, Any]) -> list[str]:
    """根据当前系统设置识别所有已配置且可调度的视频引擎（只读不发起网络请求）。"""
    st = settings or {}
    avail: list[str] = []
    comfy_host = str(st.get("comfy_host") or "").strip()
    if comfy_host:
        avail.append("comfy_h3")
        avail.append("comfy_ltx25")
        avail.append("comfy_wan22")
    if _is_volc_ark_configured(st) and str(st.get("video_api_key") or "").strip():
        avail.append("volc_ark")
    elif str(st.get("video_api_base_url") or "").strip() and str(st.get("video_api_key") or "").strip():
        avail.append("openai_compat")
    if str(st.get("gemini_api_key") or "").strip() or bool(st.get("gemini_key_set")):
        avail.append("gemini_omni")
    if not avail:
        fallback = str(st.get("video_i2v_engine") or "comfy_h3").strip().lower()
        if fallback == "auto":
            fallback = "comfy_h3"
        avail.append(fallback)
    return avail


def classify_shot_tier(shot: dict[str, Any]) -> tuple[str, str]:
    """按画面复杂度与叙事权重将单镜分为 hero_dialogue / multi_character / broll_atmosphere 三档。"""
    cast = [str(x).strip() for x in (shot.get("cast") or []) if str(x).strip()]
    dialogue = str(shot.get("dialogue") or "").strip()
    scale = str(shot.get("shot_scale") or "medium").strip().lower()
    events = [str(x).strip() for x in (shot.get("must_show_events") or []) if str(x).strip()]
    prompt = str(shot.get("prompt") or "").lower()

    complex_kw = ("grab", "slap", "fight", "throw", "spill", "pour", "smash", "sword", "chase", "hand over", "抢", "推", "摔", "打")
    has_complex = bool(events) or any(k in prompt for k in complex_kw)

    if len(cast) >= 2 and (dialogue or has_complex or scale in ("two_shot", "ots")):
        return "multi_character", "多人同框交互/对峙镜头"
    if dialogue or scale in ("closeup", "extreme_closeup") or has_complex:
        return "hero_dialogue", "主角近景/对白口型/关键动作镜头"
    return "broll_atmosphere", "空镜/氛围过渡/无词反应镜头"


def estimate_shot_cost_usd(engine: str, duration_sec: float, *, resolution: str = "768p") -> float:
    """估算单镜生成成本（USD）。"""
    key = str(engine or "comfy_h3").strip().lower()
    prof = ENGINE_PROFILES.get(key, ENGINE_PROFILES["comfy_h3"])
    dur = max(1.0, float(duration_sec or 4.0))
    res_mult = 1.25 if "1080" in str(resolution or "").lower() else 1.0
    return round(float(prof["cost_per_sec_usd"]) * dur * res_mult, 4)


def estimate_shot_wall_sec(engine: str, duration_sec: float) -> int:
    """估算单镜渲染耗时（秒）。"""
    key = str(engine or "comfy_h3").strip().lower()
    prof = ENGINE_PROFILES.get(key, ENGINE_PROFILES["comfy_h3"])
    dur = max(1.0, float(duration_sec or 4.0))
    return max(5, int(round(float(prof["wall_sec_per_video_sec"]) * dur)))


def select_shot_engine(
    shot: dict[str, Any],
    settings: dict[str, Any],
    *,
    available: list[str] | None = None,
) -> dict[str, Any]:
    """为单个分镜决定最优执行引擎并返回完整可解释决策。"""
    st = settings or {}
    avail = list(available) if available is not None else detect_available_engines(st)
    policy = str(st.get("hybrid_routing_policy") or "balanced").strip().lower()
    if policy not in VALID_ROUTING_POLICIES:
        policy = "balanced"

    # 单镜显式指定覆盖最高优先
    explicit = str(shot.get("engine_override") or "").strip().lower()
    if explicit and explicit != "auto" and explicit in ENGINE_PROFILES:
        dur = float(shot.get("duration") or 4.0)
        return {
            "engine": explicit,
            "label": ENGINE_PROFILES[explicit]["label"],
            "tier": "explicit_override",
            "reason": f"单镜手动指定 {ENGINE_PROFILES[explicit]['label']}",
            "policy": policy,
            "est_cost_usd": estimate_shot_cost_usd(explicit, dur),
            "est_wall_sec": estimate_shot_wall_sec(explicit, dur),
        }

    tier, tier_desc = classify_shot_tier(shot)
    pref_hero = str(st.get("preferred_hero_engine") or "auto").strip().lower()
    pref_broll = str(st.get("preferred_broll_engine") or "auto").strip().lower()

    if tier in ("hero_dialogue", "multi_character"):
        if policy == "draft_fast":
            order = ["comfy_ltx25", "comfy_wan22", "volc_ark", "comfy_h3", "gemini_omni", "openai_compat"]
        elif policy == "quality_first":
            order = ["volc_ark", "openai_compat", "comfy_h3", "gemini_omni", "comfy_ltx25", "comfy_wan22"]
        elif policy == "speed_economy":
            order = ["comfy_ltx25", "comfy_h3", "volc_ark", "gemini_omni", "openai_compat", "comfy_wan22"]
        else:  # balanced
            order = ["comfy_h3", "volc_ark", "openai_compat", "gemini_omni", "comfy_ltx25", "comfy_wan22"]
        if pref_hero and pref_hero != "auto" and pref_hero in avail and policy != "draft_fast":
            order = [pref_hero] + [x for x in order if x != pref_hero]
    else:  # broll_atmosphere
        if policy == "draft_fast":
            order = ["comfy_ltx25", "comfy_wan22", "comfy_h3", "volc_ark", "gemini_omni", "openai_compat"]
        elif policy == "quality_first":
            order = ["comfy_h3", "volc_ark", "comfy_ltx25", "comfy_wan22", "openai_compat", "gemini_omni"]
        else:  # balanced or speed_economy: 空镜/反应镜优先高速低成本引擎
            order = ["comfy_ltx25", "comfy_wan22", "comfy_h3", "volc_ark", "gemini_omni", "openai_compat"]
        if pref_broll and pref_broll != "auto" and pref_broll in avail and policy != "draft_fast":
            order = [pref_broll] + [x for x in order if x != pref_broll]

    picked = next((e for e in order if e in avail), avail[0] if avail else "comfy_h3")
    dur = float(shot.get("duration") or 4.0)
    prof = ENGINE_PROFILES.get(picked, ENGINE_PROFILES["comfy_h3"])
    return {
        "engine": picked,
        "label": prof["label"],
        "tier": tier,
        "reason": f"{tier_desc}（策略={policy}）-> {prof['label']}",
        "policy": policy,
        "est_cost_usd": estimate_shot_cost_usd(picked, dur),
        "est_wall_sec": estimate_shot_wall_sec(picked, dur),
    }


def plan_episode_routes(
    shots: list[dict[str, Any]],
    settings: dict[str, Any],
) -> dict[str, Any]:
    """开拍前预览整集逐镜混合路由方案、成本分布、预计总耗时及对比纯高配单引擎的节省比例。"""
    st = settings or {}
    avail = detect_available_engines(st)
    policy = str(st.get("hybrid_routing_policy") or "balanced").strip().lower()
    if policy not in VALID_ROUTING_POLICIES:
        policy = "balanced"
    hybrid_on = bool(st.get("hybrid_routing_enabled", False)) or str(st.get("video_i2v_engine") or "").strip().lower() == "auto"
    fixed_engine = str(st.get("video_i2v_engine") or "comfy_h3").strip().lower()
    if fixed_engine == "auto":
        fixed_engine = avail[0] if avail else "comfy_h3"

    items: list[dict[str, Any]] = []
    engine_counts: dict[str, int] = {}
    total_cost = 0.0
    total_wall = 0
    baseline_cost = 0.0
    baseline_wall = 0
    baseline_engine = "volc_ark" if "volc_ark" in avail else ("openai_compat" if "openai_compat" in avail else "comfy_h3")

    for idx, s in enumerate(shots, 1):
        dur = float(s.get("duration") or 4.0)
        if hybrid_on:
            dec = select_shot_engine(s, st, available=avail)
        else:
            tier, tier_desc = classify_shot_tier(s)
            prof = ENGINE_PROFILES.get(fixed_engine, ENGINE_PROFILES["comfy_h3"])
            dec = {
                "engine": fixed_engine,
                "label": prof["label"],
                "tier": tier,
                "reason": f"全局锁定单一引擎（{tier_desc}）",
                "policy": "fixed",
                "est_cost_usd": estimate_shot_cost_usd(fixed_engine, dur),
                "est_wall_sec": estimate_shot_wall_sec(fixed_engine, dur),
            }
        eng = dec["engine"]
        engine_counts[eng] = engine_counts.get(eng, 0) + 1
        total_cost += float(dec["est_cost_usd"])
        total_wall += int(dec["est_wall_sec"])
        baseline_cost += estimate_shot_cost_usd(baseline_engine, dur)
        baseline_wall += estimate_shot_wall_sec(baseline_engine, dur)
        items.append({
            "shot_id": str(s.get("id") or f"s{idx:02d}"),
            "sort_order": int(s.get("sort_order") or idx),
            "duration": round(dur, 2),
            "shot_scale": str(s.get("shot_scale") or "medium"),
            "has_dialogue": bool(str(s.get("dialogue") or "").strip()),
            **dec,
        })

    cost_saved_pct = round(max(0.0, (baseline_cost - total_cost) / baseline_cost * 100.0), 1) if baseline_cost > 0 else 0.0
    time_saved_pct = round(max(0.0, (baseline_wall - total_wall) / baseline_wall * 100.0), 1) if baseline_wall > 0 else 0.0

    return {
        "hybrid_enabled": hybrid_on,
        "policy": policy,
        "available_engines": avail,
        "shot_count": len(items),
        "engine_breakdown": engine_counts,
        "total_est_cost_usd": round(total_cost, 4),
        "total_est_wall_sec": total_wall,
        "baseline_engine": baseline_engine,
        "cost_saved_pct": cost_saved_pct,
        "time_saved_pct": time_saved_pct,
        "shots": items,
    }


def plan_draft_to_hero_upgrade(
    shots: list[dict[str, Any]],
    settings: dict[str, Any],
    *,
    only_draft_or_hero_tier: bool = True,
) -> dict[str, Any]:
    """两段式创作（低成本草稿验证剧情 -> 锁定剧情后一键升级旗舰模型精拍）的升级计划与 180° 空间护栏生成。"""
    hero_settings = {**(settings or {}), "hybrid_routing_enabled": True, "hybrid_routing_policy": "quality_first"}
    avail = detect_available_engines(hero_settings)
    draft_sources = ("ltx25", "wan22", "draft", "kenburns")
    upgrade_shots: list[dict[str, Any]] = []
    skipped_ids: list[str] = []
    total_cost = 0.0
    total_wall = 0

    for idx, s in enumerate(shots, 1):
        sid = str(s.get("id") or f"s{idx:02d}")
        tier, _ = classify_shot_tier(s)
        active = s.get("active_candidate") or {}
        src_low = str(active.get("source") or "").lower()
        is_draft = (not active) or active.get("kind") != "clip" or any(tok in src_low for tok in draft_sources)
        should_upgrade = (not only_draft_or_hero_tier) or is_draft or tier in ("hero_dialogue", "multi_character")
        if not should_upgrade:
            skipped_ids.append(sid)
            continue
        dec = select_shot_engine(s, hero_settings, available=avail)
        guardrail = build_180_spatial_guardrail(s)
        total_cost += float(dec["est_cost_usd"])
        total_wall += int(dec["est_wall_sec"])
        upgrade_shots.append({
            "shot_id": sid,
            "sort_order": int(s.get("sort_order") or idx),
            "tier": tier,
            "was_draft": is_draft,
            "target_engine": dec["engine"],
            "target_label": dec["label"],
            "est_cost_usd": dec["est_cost_usd"],
            "est_wall_sec": dec["est_wall_sec"],
            "spatial_guardrail": guardrail,
        })

    return {
        "stage": "hero_flagship",
        "upgrade_count": len(upgrade_shots),
        "skipped_count": len(skipped_ids),
        "shot_ids": [x["shot_id"] for x in upgrade_shots],
        "total_est_cost_usd": round(total_cost, 4),
        "total_est_wall_sec": total_wall,
        "available_engines": avail,
        "shots": upgrade_shots,
    }
