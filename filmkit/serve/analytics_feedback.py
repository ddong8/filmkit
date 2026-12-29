"""单集制作成本/耗时/重拍率核算与「观众留存 -> 编剧室」数据反哺引擎（v6.0.0）。"""
from __future__ import annotations

from typing import Any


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
    overview = studio.get_watch_analytics_overview(days=days)
    proj_overview = studio.get_watch_analytics_overview(days=days, allowed_project_ids={project_id})
    ext_proj = studio.list_external_platform_metrics(project_id, days=days) if hasattr(studio, "list_external_platform_metrics") else []
    ext_all = studio.list_external_platform_metrics(None, days=days) if hasattr(studio, "list_external_platform_metrics") else []

    g_sum = overview.get("summary") or {}
    p_sum = proj_overview.get("summary") or {}
    p_site_views = int(p_sum.get("total_views") or 0)
    g_site_views = int(g_sum.get("total_views") or 0)
    p_ext_views = sum(int(m.get("views") or 0) for m in ext_proj)
    g_ext_views = sum(int(m.get("views") or 0) for m in ext_all)

    def _blend_metrics(site_sum: dict[str, Any], ext_rows: list[dict[str, Any]]) -> tuple[dict[str, float], int, list[str]]:
        s_v = max(0, int(site_sum.get("total_views") or 0))
        e_v = sum(max(0, int(m.get("views") or 0)) for m in ext_rows)
        tot = s_v + e_v
        if tot <= 0:
            return {
                "hook_3s_rate": 0.0, "retention_30s_rate": 0.0, "retention_50pct_rate": 0.0,
                "avg_completion_rate": 0.0, "ep1_to_ep2_rate": 0.0, "avg_watch_sec": 0.0,
            }, 0, []

        def _wavg(site_key: str, ext_key: str) -> float:
            num = s_v * float(site_sum.get(site_key) or 0.0)
            den = s_v
            for m in ext_rows:
                w = max(0, int(m.get("views") or 0))
                val = float(m.get(ext_key) or 0.0)
                if w > 0 and val > 0:
                    num += w * val
                    den += w
            return round(num / den, 1) if den > 0 else 0.0

        plats = sorted({str(m.get("platform") or "") for m in ext_rows if m.get("platform")})
        return {
            "hook_3s_rate": _wavg("hook_3s_rate", "hook_3s_rate"),
            "retention_30s_rate": _wavg("retention_30s_rate", "retention_30s_rate"),
            "retention_50pct_rate": round(float(site_sum.get("retention_50pct_rate") or 0.0), 1),
            "avg_completion_rate": _wavg("avg_completion_rate", "completion_rate"),
            "ep1_to_ep2_rate": round(float(site_sum.get("ep1_to_ep2_rate") or 0.0), 1),
            "avg_watch_sec": _wavg("avg_watch_sec", "avg_watch_sec"),
        }, tot, plats

    use_proj = (p_site_views + p_ext_views) >= 3
    if use_proj:
        blended, sample_views, ext_platforms = _blend_metrics(p_sum, ext_proj)
        scope = "project_blended" if p_ext_views > 0 else "project"
    elif (g_site_views + g_ext_views) > 0:
        blended, sample_views, ext_platforms = _blend_metrics(g_sum, ext_all)
        scope = "global_blended" if g_ext_views > 0 else "global"
    else:
        blended, sample_views, ext_platforms = _blend_metrics({}, [])
        scope = "cold_start"

    hook_3s = float(blended["hook_3s_rate"])
    stay_30s = float(blended["retention_30s_rate"])
    mid_50 = float(blended["retention_50pct_rate"])
    comp = float(blended["avg_completion_rate"])
    ep1_to_ep2 = float(blended["ep1_to_ep2_rate"])
    avg_sec = float(blended["avg_watch_sec"])

    directives: list[str] = []
    bottleneck = "none"

    if scope == "cold_start":
        directives.append("当前暂无足够观众留存样本，默认执行黄金 3 秒强冲突动作开场与 20~30 秒切场节奏。")
    else:
        if hook_3s < 65.0:
            bottleneck = "golden_3s_drop"
            directives.append(
                f"前 3 秒留存仅 {hook_3s:.1f}%（偏低）：下一集第 1 镜必须在 2.5 秒内直接抛出强冲突动作或核心物证特写，禁止铺垫空镜与寒暄对白。"
            )
        if stay_30s < 42.0 or (mid_50 > 0 and mid_50 < 38.0):
            if bottleneck == "none":
                bottleneck = "mid_pacing_drop"
            directives.append(
                f"中段留存偏弱（30s={stay_30s:.1f}%）：缩短单场对话至 2~3 个回合，每 20 秒必须插入一次信息反转或空间场景切换。"
            )
        if comp < 28.0:
            if bottleneck == "none":
                bottleneck = "ending_fatigue"
            directives.append(
                f"平均完播率 {comp:.1f}%：压缩全集总时长在 65~95 秒内，删掉重复解释剧情的台词，把高潮反杀提前到 70% 处。"
            )
        if ep1_to_ep2 > 0 and ep1_to_ep2 < 35.0:
            directives.append(
                f"跨集追更率 {ep1_to_ep2:.1f}%：集尾最后 5 秒必须留高悬念动作钩子（Cliffhanger），不把冲突在本集全部摊平。"
            )
        if not directives:
            directives.append(
                f"当前留存表现稳健（3s={hook_3s:.1f}%、完播={comp:.1f}%、均看={avg_sec:.1f}s）：保持现有开场钩子密度与双人对峙节奏。"
            )

    top_dramas = [
        {
            "name": str(d.get("project_name") or ""),
            "views": int(d.get("views_count") or d.get("views") or 0),
            "completion_rate": float(d.get("completion_rate") or 0.0),
        }
        for d in list(overview.get("by_drama") or [])[:3]
        if int(d.get("views_count") or d.get("views") or 0) > 0
    ]

    prompt_block = ""
    if scope != "cold_start" and directives:
        src_label = (
            f"本项目多渠道融合实测（含外部平台: {','.join(ext_platforms)}）"
            if ext_platforms and use_proj
            else ("全站多渠道融合实测" if ext_platforms else ("本项目实测" if use_proj else "全站实测"))
        )
        lines = ["[真实观众留存数据反哺指令 — 必须在本集结构与前 3 秒钩子中落地]"]
        lines.append(
            f"- 数据口径：{src_label}（播放={sample_views}，3s留存={hook_3s:.1f}%，30s留存={stay_30s:.1f}%，完播率={comp:.1f}%）"
        )
        for idx, d_txt in enumerate(directives, 1):
            lines.append(f"{idx}) {d_txt}")
        prompt_block = "\n".join(lines)

    return {
        "project_id": project_id,
        "scope": scope,
        "sample_views": sample_views,
        "external_views": p_ext_views if use_proj else g_ext_views,
        "external_platforms": ext_platforms,
        "bottleneck": bottleneck,
        "metrics": {
            "hook_3s_rate": hook_3s,
            "retention_30s_rate": stay_30s,
            "retention_50pct_rate": mid_50,
            "avg_completion_rate": comp,
            "ep1_to_ep2_rate": ep1_to_ep2,
            "avg_watch_sec": avg_sec,
        },
        "directives": directives,
        "top_dramas": top_dramas,
        "prompt_block": prompt_block,
    }
