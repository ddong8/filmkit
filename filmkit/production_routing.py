"""主力生产流水线路由与多人空间轴线护栏模块（v6.2.0 从 production.py 拆分独立）。"""
from __future__ import annotations

from typing import Any

from filmkit.serve.engine_adapters.hybrid_router import build_180_spatial_guardrail, select_shot_engine


def resolve_production_shot_engine(
    spec: Any,
    shot: dict[str, Any],
    comfy_url: str | None = None,
) -> dict[str, Any]:
    """为 production.py 单镜决定执行引擎：默认 comfy_h3，开启混合路由或单镜覆盖时走 hybrid_router 统一分流。"""
    ov = str(shot.get("engine_override") or "").strip().lower()
    if not getattr(spec, "hybrid_routing_enabled", False) and not ov:
        return {"engine": "comfy_h3", "reason": "production_default_h3"}
    st = {
        "comfy_host": (comfy_url or "").strip(),
        "video_i2v_engine": "auto",
        "hybrid_routing_enabled": True,
        "hybrid_routing_policy": str(getattr(spec, "hybrid_routing_policy", "balanced") or "balanced"),
        **(getattr(spec, "hybrid_settings", None) or {}),
    }
    return select_shot_engine(shot, st)


def apply_spatial_guardrail_to_prompt(prompt: str, shot: dict[str, Any]) -> str:
    """为多人同框镜头自动附加 180° 空间轴线与站位护栏（幂等不重复追加）。"""
    base = str(prompt or "").strip()
    if "180-degree" in base.lower():
        return base
    guard = build_180_spatial_guardrail(shot)
    if not guard:
        return base
    return f"{base}\n{guard}".strip() if base else guard
