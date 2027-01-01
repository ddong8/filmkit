"""单集制作成本/耗时/重拍率核算与「观众留存 -> 编剧室」数据反哺引擎（v6.0.0）。"""
from __future__ import annotations

import os
from typing import Any

from filmkit.serve.audience_signal import latest_segments


def compute_episode_production_metrics(studio: Any, episode_id: str) -> dict[str, Any]:
    """汇总单集真实制作指标：实测成本、总耗时、分引擎占比、分镜重拍率、质检一次通过率与超分覆盖率。"""
    ep = studio.get_episode(episode_id)
    if not ep:
        return {}
    shots = studio.list_shots(episode_id)
    shot_ids = {str(s["id"]) for s in shots}
    target_ids = shot_ids | {str(episode_id)}

    with studio._lock:
        rows = [
            dict(r)
            for r in studio._conn.execute(
                "SELECT action, engine, model, target_id, duration_ms, status, est_cost_usd, detail, created_at "
                "FROM usage_logs ORDER BY created_at DESC LIMIT 2000"
            ).fetchall()
        ]

    ep_logs = [
        r for r in rows
        if str(r.get("target_id") or "") in target_ids
        or str(episode_id) in str(r.get("detail") or "")
    ]

    total_cost = 0.0
    total_duration_ms = 0
    by_engine: dict[str, dict[str, Any]] = {}
    by_action: dict[str, dict[str, Any]] = {}
    error_count = 0

    for r in ep_logs:
        cost = float(r.get("est_cost_usd") or 0.0)
        dur_ms = int(r.get("duration_ms") or 0)
        eng = str(r.get("engine") or "unknown").strip() or "unknown"
        act = str(r.get("action") or "other").strip() or "other"
        st_v = str(r.get("status") or "ok")
        total_cost += cost
        total_duration_ms += dur_ms
        if st_v != "ok":
            error_count += 1

        e_item = by_engine.setdefault(eng, {"calls": 0, "cost_usd": 0.0, "duration_sec": 0.0})
        e_item["calls"] += 1
        e_item["cost_usd"] = round(e_item["cost_usd"] + cost, 4)
        e_item["duration_sec"] = round(e_item["duration_sec"] + dur_ms / 1000.0, 1)

        a_item = by_action.setdefault(act, {"calls": 0, "cost_usd": 0.0, "duration_sec": 0.0})
        a_item["calls"] += 1
        a_item["cost_usd"] = round(a_item["cost_usd"] + cost, 4)
        a_item["duration_sec"] = round(a_item["duration_sec"] + dur_ms / 1000.0, 1)

    total_shots = len(shots)
    video_shots = 0
    upscaled_shots = 0
    total_video_candidates = 0
    reroll_shots = 0
    qc_failed_shots = 0

    from filmkit.pipeline.vlm_qc import is_qc_failed_source

    for s in shots:
        cands = list(s.get("candidates") or [])
        vid_cands = [c for c in cands if str(c.get("kind") or "") in ("clip", "video")]
        if vid_cands:
            video_shots += 1
            total_video_candidates += len(vid_cands)
            if len(vid_cands) > 1:
                reroll_shots += 1
        act_c = s.get("active_candidate") or {}
        src_tag = str(act_c.get("source") or "").lower()
        if any(tok in src_tag for tok in ("seedvr2", "flashvsr", "h3_latent", "upscale")):
            upscaled_shots += 1
        if act_c and is_qc_failed_source(act_c.get("source")):
            qc_failed_shots += 1

    avg_takes = round(total_video_candidates / video_shots, 2) if video_shots > 0 else 0.0
    reroll_rate = round((reroll_shots / video_shots) * 100.0, 1) if video_shots > 0 else 0.0
    first_pass_rate = round(((video_shots - reroll_shots) / video_shots) * 100.0, 1) if video_shots > 0 else 0.0
    upscale_coverage = round((upscaled_shots / total_shots) * 100.0, 1) if total_shots > 0 else 0.0

    return {
        "episode_id": episode_id,
        "episode_title": str(ep.get("title") or ""),
        "shot_count": total_shots,
        "video_ready_shots": video_shots,
        "upscaled_shots": upscaled_shots,
        "upscale_coverage_pct": upscale_coverage,
        "qc_failed_shots": qc_failed_shots,
        "avg_takes_per_shot": avg_takes,
        "reroll_rate_pct": reroll_rate,
        "first_pass_rate_pct": first_pass_rate,
        "total_cost_usd": round(total_cost, 4),
        "total_duration_sec": round(total_duration_ms / 1000.0, 1),
        "log_calls": len(ep_logs),
        "error_calls": error_count,
        "by_engine": by_engine,
        "by_action": by_action,
    }


def build_retention_feedback_for_writers_room(
    studio: Any,
    project_id: str,
    *,
    days: int = 30,
) -> dict[str, Any]:
    """基于公开站真实观众观看与留存漏斗，生成面向下一集编剧室的数据驱动优化简报。"""
    if not project_id:
        raise ValueError("必须指定剧目")
    days = max(1, min(90, int(days or 30)))
    overview = studio.get_watch_analytics_overview(days=days, allowed_project_ids={project_id})
    site = overview.get("summary") or {}
    site_views = int(site.get("total_views") or 0)
    site_n = int(site.get("progress_samples", site_views))
    viewers = int(site.get("unique_viewers", site_n))
    if hasattr(studio, "list_external_platform_metrics"):
        external = studio.list_external_platform_metrics(project_id, days=days, limit=None)
    else:
        external = []
    segments = latest_segments([row for row in external if row["project_id"] == project_id])
    ext_views = sum(item["views"] for item in segments)
    platforms = sorted({item["platform"] for item in segments if item["views"]})
    try:
        minimum = max(3, int(os.environ.get("FILMKIT_RETENTION_MIN_SAMPLE", "100")))
    except ValueError:
        minimum = 100

    # 聚合保留兼容字段；每个指标独立计算分母，外部零值和没有上报分开处理。
    samples: dict[str, int] = {}
    metrics: dict[str, float] = {}
    reliable: dict[str, bool] = {}
    for key, site_key, ext_key in (
        ("hook_3s_rate", "hook_3s_rate", "hook_3s_rate"),
        ("retention_30s_rate", "retention_30s_rate", "retention_30s_rate"),
        ("retention_50pct_rate", "retention_50pct_rate", None),
        ("avg_completion_rate", "full_watch_rate", "completion_rate"),
        ("ep1_to_ep2_rate", "ep1_to_ep2_rate", None),
        ("avg_watch_sec", "avg_watch_sec", "avg_watch_sec"),
    ):
        site_weight = site_n
        site_viewers = viewers
        if key in ("hook_3s_rate", "retention_30s_rate"):
            prefix = key.removesuffix("_rate")
            site_weight = int(site.get(f"{prefix}_samples", site_n))
            site_viewers = int(site.get(f"{prefix}_uv", viewers))
        elif key == "ep1_to_ep2_rate":
            site_weight = int(site.get("ep1_uv", 0))
        if site.get(site_key) is None:
            site_weight = 0
        numerator = site_weight * float(site.get(site_key) or 0.0)
        denominator = site_weight
        if ext_key:
            for seg in segments:
                if seg[ext_key] is not None:
                    numerator += seg["views"] * seg[ext_key]
                    denominator += seg["views"]
        samples[key] = denominator
        metrics[key] = round(numerator / denominator, 1) if denominator else 0.0
        # 同一访客看多集不能被当作多个独立观众满足最低样本。
        reliable[key] = min(site_viewers, site_weight) + denominator - site_weight >= minimum

    scope = "project_blended" if ext_views else ("project" if site_views else "cold_start")
    sample_views = site_views + ext_views
    checks = (
        ("hook_3s_rate", 65, "golden_3s_drop", "前 3 秒留存", "试剪人物抉择先行的开场，比较观众反应。"),
        ("retention_30s_rate", 42, "mid_pacing_drop", "30 秒留存", "检查中段是否重复解释，把观众已知的信息改成行动。"),
        ("avg_completion_rate", 28, "ending_fatigue", "完播率", "检查核心冲突是否得到回应，比较收尾长短不同的剪辑。"),
        ("ep1_to_ep2_rate", 35, "sequel_drop", "首集到次集转化", "检查首集兑现承诺后，是否留下具体且值得追问的问题。"),
    )
    sample_sufficient = any(reliable[key] for key, *_ in checks)
    directives = []
    bottleneck = "none"
    for key, threshold, code, label, advice in checks:
        if samples[key] and metrics[key] < threshold:
            if reliable[key]:
                if bottleneck == "none":
                    bottleneck = code
                directives.append(f"{label} {metrics[key]:.1f}%（样本 {samples[key]}）。{advice}")
            elif not sample_sufficient and bottleneck == "none":
                # 兼容旧看板诊断键，样本不足时不下发调稿指令。
                bottleneck = code

    if not sample_sufficient:
        directives = [f"本剧留存样本不足，单项至少积累 {minimum} 个有效样本后再评估。当前无需据此改稿。"]
    elif not directives:
        directives.append("已有数据未出现明确的薄弱环节。按平台、剧集和版本继续对照试映。")

    prompt_block = ""
    if sample_sufficient:
        source_label = "、".join(platforms) if platforms else "站内"
        prompt_block = "\n".join([
            f"[本剧近 {days} 天留存参考，渠道含 {source_label}。不同平台统计口径可能不同，仅作为试拍假设。]",
            *[f"{i}) {line}" for i, line in enumerate(directives, 1)],
        ])
    elif site_views or ext_views:
        prompt_block = "前 3 秒留存等有效样本不足，禁止据此改稿。"

    return {
        "project_id": project_id,
        "scope": scope,
        "sample_views": sample_views,
        "minimum_sample": minimum,
        "sample_sufficient": sample_sufficient,
        "metric_samples": samples,
        "metric_sufficient": reliable,
        "segments": segments,
        "external_views": ext_views,
        "external_platforms": platforms,
        "bottleneck": bottleneck,
        "metrics": metrics,
        "directives": directives,
        "top_dramas": [
            {"name": row["project_name"], "views": row["views_count"], "completion_rate": row["full_watch_rate"]}
            for row in overview.get("by_drama", []) if row["project_id"] == project_id
        ],
        "prompt_block": prompt_block,
    }
