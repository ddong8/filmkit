"""质检瑕疵全自动自愈闭环引擎（v6.2.0）：
针对未通过质检（标记 !）或低于评分阈值的分镜，按受控重试次数上限自动执行：
「差异化种子/策略重拍 -> 统一质检复核 -> 择优自动上位（绝不降级已有更优候选）」。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

_QC_SCORE_RE = re.compile(r"\+qc(\d+(?:\.\d+)?)(!)?", re.I)


def extract_qc_score(source: str | None) -> tuple[float | None, bool]:
    """从候选 source 标记中解析质检分数与是否失败（! / pending!）。"""
    src = str(source or "")
    failed = "!" in src
    m = _QC_SCORE_RE.search(src)
    if not m:
        return None, failed
    try:
        score = float(m.group(1))
    except ValueError:
        score = None
    return score, bool(m.group(2)) or failed


def needs_autoheal(shot: dict[str, Any], *, min_score: float = 7.5) -> bool:
    """判断单个分镜当前激活候选是否需要自动自愈重拍。"""
    active = shot.get("active_candidate") or {}
    src = str(active.get("source") or "")
    if not src:
        return False
    score, failed = extract_qc_score(src)
    if failed:
        return True
    if score is not None and score < float(min_score):
        return True
    return False


def _default_offline_qc(video_path: Path, shot: dict[str, Any]) -> dict[str, Any]:
    """离线零外网统一质检：复用 vlm_qc 烧死字幕 + 内部跳剪硬规则评估。"""
    from filmkit.pipeline.vlm_qc import detect_burned_subtitle_artifact, detect_internal_jump_cut

    issues: list[str] = []
    score = 8.6
    if not video_path.is_file() or video_path.stat().st_size < 1024:
        return {"passed": False, "score": 2.0, "issues": ["视频文件缺失或损坏"]}
    sub_chk = detect_burned_subtitle_artifact(video_path)
    if sub_chk.get("detected"):
        issues.append(str(sub_chk.get("reason") or "检测到烧死伪字幕"))
        score -= 3.5
    jump_chk = detect_internal_jump_cut(video_path)
    if jump_chk.get("detected"):
        issues.append(str(jump_chk.get("reason") or "检测到异常跳剪/闪帧"))
        score -= 2.5
    final_score = round(max(1.0, min(10.0, score)), 1)
    return {"passed": len(issues) == 0, "score": final_score, "issues": issues}


def run_episode_qc_autoheal(
    studio: Any,
    root: Path,
    eid: str,
    *,
    min_score: float = 7.5,
    max_attempts: int = 2,
    shot_ids: list[str] | None = None,
    reroll_fn: Callable[[dict[str, Any], int, dict[str, Any]], tuple[str, str]] | None = None,
    qc_fn: Callable[[Path, dict[str, Any]], dict[str, Any]] | None = None,
    on_shot_done: Callable[[dict[str, Any], int, int], None] | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """对单集全部瑕疵镜执行受控闭环自愈（重拍 -> 复检 -> 仅在更优时自动上位）。"""
    shots = studio.list_shots(eid)
    id_filter = {str(x).strip() for x in (shot_ids or []) if str(x).strip()}
    targets = [
        s for s in shots
        if (not id_filter or s["id"] in id_filter) and needs_autoheal(s, min_score=min_score)
    ]
    bounded_attempts = max(1, min(3, int(max_attempts or 2)))
    threshold = max(5.0, min(9.5, float(min_score or 7.5)))
    eval_qc = qc_fn or _default_offline_qc

    if not targets:
        return {
            "episode_id": eid,
            "target_count": 0,
            "healed_count": 0,
            "promoted_shots": [],
            "still_failed": [],
            "attempts_used": 0,
            "results": [],
        }
    if reroll_fn is None:
        raise ValueError("autoheal 需要提供 reroll_fn 重拍执行回调")

    healed_count = 0
    promoted_shots: list[str] = []
    still_failed: list[str] = []
    total_attempts = 0
    results: list[dict[str, Any]] = []

    for idx_s, shot in enumerate(targets, 1):
        if is_canceled is not None and is_canceled():
            break
        orig_active = shot.get("active_candidate") or {}
        orig_cid = str(orig_active.get("id") or "")
        orig_score, orig_failed = extract_qc_score(orig_active.get("source"))
        best_score = -1.0 if orig_failed else float(orig_score or 0.0)
        best_cid = orig_cid
        shot_healed = False
        shot_attempts = 0
        last_issues: list[str] = []

        for attempt in range(1, bounded_attempts + 1):
            shot_attempts += 1
            total_attempts += 1
            strategy = {
                "seed_offset": attempt * 7919,
                "strict_negative": True,
                "fallback_engine": attempt >= 2,
            }
            try:
                rel_path, base_source = reroll_fn(shot, attempt, strategy)
            except Exception as exc:
                last_issues = [f"重拍异常: {str(exc)[:120]}"]
                continue

            abs_path = (Path(root).resolve() / str(rel_path).lstrip("/")).resolve()
            qc_res = eval_qc(abs_path, shot)
            q_score = float(qc_res.get("score") or 0.0)
            q_pass = bool(qc_res.get("passed")) and q_score >= threshold
            last_issues = [str(x) for x in (qc_res.get("issues") or [])]

            tagged_src = f"{base_source}+qc{q_score:.1f}" + ("" if q_pass else "!")
            updated_shot = studio.add_shot_candidate(
                shot["id"], path=rel_path, kind="clip", source=tagged_src
            )
            new_cands = list((updated_shot or {}).get("candidates") or [])
            new_cid = str(new_cands[-1]["id"]) if new_cands else ""

            effective_rank = q_score if q_pass else (q_score - 5.0)
            if new_cid and (effective_rank > best_score or (orig_failed and q_pass)):
                best_score = effective_rank
                best_cid = new_cid
            elif best_cid:
                # 新候选未优于已有最佳候选，立即回退保持原最佳激活，绝不降级
                studio.update_shot(shot["id"], active_candidate_id=best_cid)
            if q_pass:
                shot_healed = True
                break

        if shot_healed:
            healed_count += 1
        else:
            still_failed.append(shot["id"])
        if best_cid and best_cid != orig_cid:
            promoted_shots.append(shot["id"])

        shot_res = {
            "shot_id": shot["id"],
            "sort_order": shot.get("sort_order"),
            "healed": shot_healed,
            "promoted": bool(best_cid and best_cid != orig_cid),
            "active_candidate_id": best_cid,
            "attempts": shot_attempts,
            "issues": last_issues,
        }
        results.append(shot_res)
        if on_shot_done is not None:
            try:
                on_shot_done(shot_res, idx_s, len(targets))
            except Exception:
                pass

    return {
        "episode_id": eid,
        "target_count": len(targets),
        "healed_count": healed_count,
        "promoted_shots": promoted_shots,
        "still_failed": still_failed,
        "attempts_used": total_attempts,
        "results": results,
    }


def build_live_autoheal_reroll_fn(srv: Any, studio: Any, ep: dict[str, Any], proj: dict[str, Any]):
    """构造生产级自愈重拍回调：调用 engines.animate_shot_i2v，按尝试轮次变换随机种子并支持二轮回落引擎。"""
    import uuid
    from filmkit.serve import engines

    def _reroll(shot: dict[str, Any], attempt: int, strategy: dict[str, Any]) -> tuple[str, str]:
        st_cfg = dict(studio.get_settings())
        if strategy.get("fallback_engine"):
            st_cfg["hybrid_routing_enabled"] = True
            st_cfg["hybrid_routing_policy"] = "quality_first"
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        active = shot.get("active_candidate") or {}
        src_img: Path | None = None
        for cand in reversed(list(shot.get("candidates") or [])):
            if cand.get("kind") == "image" and cand.get("path"):
                p_cand = (srv.root / str(cand["path"]).lstrip("/")).resolve()
                if p_cand.is_file():
                    src_img = p_cand
                    break
        if src_img is None and active.get("path"):
            p_act = (srv.root / str(active["path"]).lstrip("/")).resolve()
            if p_act.is_file():
                src_img = p_act

        cast_refs: list[tuple[str, Path]] = []
        for cname in (shot.get("cast") or []):
            ci = chars.get(cname) or {}
            rp = str(ci.get("reference_path") or "").strip()
            if rp:
                p_ref = (srv.root / rp.lstrip("/")).resolve()
                if p_ref.is_file():
                    cast_refs.append((cname, p_ref))

        prompt = str(shot.get("prompt") or "").strip()
        if strategy.get("strict_negative") and "no burned-in subtitles" not in prompt.lower():
            prompt = f"{prompt}, clean natural cinema frame, no burned-in subtitles, no jump cut".strip(", ")

        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{int(shot.get('sort_order') or 1):02d}_heal_t{attempt}_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / rel).resolve()
        out_abs.parent.mkdir(parents=True, exist_ok=True)
        seed = 1000 + int(shot.get("sort_order") or 1) * 31 + int(strategy.get("seed_offset") or 0)
        _, src_tag = engines.animate_shot_i2v(
            src_img,
            prompt,
            ep.get("aspect") or "vertical",
            float(shot.get("duration") or 3.5),
            st_cfg,
            out_abs,
            dialogue=str(shot.get("dialogue") or ""),
            cast=list(shot.get("cast") or []),
            cast_refs=cast_refs,
            seed=seed,
        )
        if hasattr(srv, "mirror_media_async"):
            srv.mirror_media_async(rel, out_abs)
        return rel, str(src_tag or "autoheal")

    return _reroll
