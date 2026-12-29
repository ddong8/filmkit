"""v6.0.0 工业化能力统一路由模块：
1) 开拍前镜头级混合模型路由与预算预览（/episodes/{eid}/route-preview）
2) 单集实测成本、耗时、引擎分布与重拍率看板（/episodes/{eid}/production-metrics）
3) 公开站观众留存数据反哺编剧室诊断简报（/projects/{pid}/retention-feedback）
4) 数据驱动剧集规格双向导入导出（/episodes/{eid}/export-spec 与 /projects/{pid}/import-spec）
5) 一键场景配置套餐预设（/settings/presets）
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from filmkit.production_spec import dump_spec_yaml, export_episode_to_spec, normalize_spec_dict
from filmkit.serve.analytics_feedback import (
    build_retention_feedback_for_writers_room,
    compute_episode_production_metrics,
)
from filmkit.serve.engine_adapters.hybrid_router import plan_draft_to_hero_upgrade, plan_episode_routes
from filmkit.serve.studio_store import StudioStore

SETTINGS_PRESETS: list[dict[str, Any]] = [
    {
        "id": "viral_fast",
        "name": "商业爆梗速出档",
        "summary": "768P 黄金节奏 + FL2VA Turbo 8 步自动加速 + 先定剧情后超分 + 混合路由提速省钱",
        "badge": "推荐日常",
        "patch": {
            "video_i2v_engine": "auto",
            "hybrid_routing_enabled": True,
            "hybrid_routing_policy": "balanced",
            "h3_resolution": "768p",
            "h3_steps": 18,
            "h3_scene_mode": True,
            "upscale_enabled": False,
            "vlm_qc_enabled": True,
            "asr_qc_enabled": True,
            "qc_fail_policy": "block_render",
            "film_mastering": "none",
            "portrait_look": "auto",
            "true_lcut_enabled": True,
            "shot_loudness_match": True,
            "output_fps": 24,
        },
    },
    {
        "id": "cinema_master",
        "name": "电影级精品档",
        "summary": "画质优先路由 + 768P BF16 + 3D Latent 超分 + 严苛质检与锁脸，适合头部精品剧",
        "badge": "高质旗舰",
        "patch": {
            "video_i2v_engine": "comfy_h3",
            "hybrid_routing_enabled": True,
            "hybrid_routing_policy": "quality_first",
            "h3_precision": "bf16",
            "h3_resolution": "768p",
            "h3_steps": 24,
            "h3_scene_mode": True,
            "h3_upscale_engine": "h3_latent",
            "upscale_enabled": False,
            "vlm_qc_enabled": True,
            "vlm_qc_min_score": 7.0,
            "vlm_qc_max_retries": 2,
            "asr_qc_enabled": True,
            "voice_qc_enabled": True,
            "face_id_qc_enabled": True,
            "qc_fail_policy": "block_render",
            "output_fps": 24,
        },
    },
    {
        "id": "cloud_no_gpu",
        "name": "免抢卡云 API 档",
        "summary": "火山方舟 Seedance 2.5 / 商业视频网关并发直出，免首帧图免抢 Colab GPU 卡",
        "badge": "零卡并发",
        "patch": {
            "video_i2v_engine": "openai_compat",
            "hybrid_routing_enabled": True,
            "hybrid_routing_policy": "quality_first",
            "multi_shot_enabled": True,
            "volc_seedance_resolution": "720p",
            "upscale_enabled": False,
            "vlm_qc_enabled": True,
            "asr_qc_enabled": True,
            "qc_fail_policy": "block_render",
            "portrait_look": "luminous_fair",
        },
    },
    {
        "id": "zero_cost_local",
        "name": "零扣费纯开源档",
        "summary": "纯本地/自有 GPU（H3 + LTX-2.5 + Wan 2.2）配合本机 Antigravity 编剧，不耗外部 API 费用",
        "badge": "极致省钱",
        "patch": {
            "llm_provider": "antigravity",
            "video_i2v_engine": "auto",
            "hybrid_routing_enabled": True,
            "hybrid_routing_policy": "speed_economy",
            "preferred_broll_engine": "comfy_ltx25",
            "h3_resolution": "576p",
            "upscale_enabled": False,
            "tts_engine": "native_h3",
            "tts_fallback_engine": "edge_tts",
            "vlm_qc_enabled": False,
            "face_id_qc_enabled": True,
        },
    },
]


class ImportSpecReq(BaseModel):
    spec: dict[str, Any] | None = None
    yaml_text: str = ""
    episode_id: str = ""
    create_missing_assets: bool = True


class RoutePreviewReq(BaseModel):
    policy: str = ""
    hybrid_enabled: bool | None = None


class ApplyPresetReq(BaseModel):
    preset_id: str = Field(..., min_length=1, max_length=64)


class ExternalMetricItemReq(BaseModel):
    platform: str = Field(..., min_length=1, max_length=40)
    episode_id: str = ""
    views: int = Field(0, ge=0)
    hook_3s_rate: float = Field(0.0, ge=0.0, le=100.0)
    retention_30s_rate: float = Field(0.0, ge=0.0, le=100.0)
    completion_rate: float = Field(0.0, ge=0.0, le=100.0)
    avg_watch_sec: float = Field(0.0, ge=0.0)
    likes: int = Field(0, ge=0)
    shares: int = Field(0, ge=0)
    comments: int = Field(0, ge=0)
    note: str = ""


class ExternalMetricsBatchReq(BaseModel):
    items: list[ExternalMetricItemReq] | None = None
    platform: str = ""
    episode_id: str = ""
    views: int = 0
    hook_3s_rate: float = 0.0
    retention_30s_rate: float = 0.0
    completion_rate: float = 0.0
    avg_watch_sec: float = 0.0
    likes: int = 0
    shares: int = 0
    comments: int = 0
    note: str = ""


class RerollQcFailedReq(BaseModel):
    auto_heal: bool = False
    min_qc_score: float = Field(7.5, ge=5.0, le=9.5)
    max_attempts: int = Field(2, ge=1, le=3)
    sync_run: bool = False


class UpgradeDraftToHeroReq(BaseModel):
    apply_spatial_guardrail: bool = True
    only_draft_or_hero_tier: bool = True
    launch_batch: bool = False
    require_story_confirmed: bool = True


def register_optimization_routes(
    router: APIRouter,
    srv: Any,
    studio: StudioStore,
    *,
    batch_animate_fn: Any = None,
    batch_coord: Any = None,
) -> None:
    @router.get("/settings/presets")
    def list_settings_presets():
        return {"presets": SETTINGS_PRESETS}

    @router.post("/settings/presets/apply")
    def apply_settings_preset(body: ApplyPresetReq):
        preset = next((p for p in SETTINGS_PRESETS if p["id"] == body.preset_id.strip()), None)
        if not preset:
            raise HTTPException(status_code=404, detail=f"未找到配置套餐: {body.preset_id}")
        updated = studio.update_settings(dict(preset["patch"]))
        return {"preset": preset, "settings": updated}

    @router.get("/episodes/{eid}/route-preview")
    def preview_episode_routes(eid: str, policy: str = "", hybrid_enabled: bool | None = None):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        st = dict(studio.get_settings())
        if policy:
            st["hybrid_routing_policy"] = policy
        if hybrid_enabled is not None:
            st["hybrid_routing_enabled"] = bool(hybrid_enabled)
        return plan_episode_routes(shots, st)

    @router.get("/episodes/{eid}/production-metrics")
    def get_episode_production_metrics(eid: str):
        metrics = compute_episode_production_metrics(studio, eid)
        if not metrics:
            raise HTTPException(status_code=404, detail="剧集不存在")
        return metrics

    @router.get("/projects/{pid}/retention-feedback")
    def get_project_retention_feedback(pid: str, days: int = 30):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        return build_retention_feedback_for_writers_room(studio, pid, days=days)

    @router.get("/projects/{pid}/external-metrics")
    def list_project_external_metrics(pid: str, days: int = 90):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        sync_meta = studio.get_shared_runtime_kv("publish_agent_metrics_sync") if hasattr(studio, "get_shared_runtime_kv") else None
        return {
            "project_id": pid,
            "items": studio.list_external_platform_metrics(pid, days=days),
            "agent_last_sync": sync_meta,
        }

    @router.post("/projects/{pid}/external-metrics", status_code=201)
    def add_project_external_metrics(pid: str, body: ExternalMetricsBatchReq):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        raw_items = list(body.items or [])
        if not raw_items and body.platform.strip():
            raw_items = [
                ExternalMetricItemReq(
                    platform=body.platform.strip(),
                    episode_id=body.episode_id,
                    views=body.views,
                    hook_3s_rate=body.hook_3s_rate,
                    retention_30s_rate=body.retention_30s_rate,
                    completion_rate=body.completion_rate,
                    avg_watch_sec=body.avg_watch_sec,
                    likes=body.likes,
                    shares=body.shares,
                    comments=body.comments,
                    note=body.note,
                )
            ]
        if not raw_items:
            raise HTTPException(status_code=400, detail="请填写至少一条外部平台播放留存战报")
        saved = [
            studio.record_external_platform_metric(
                pid,
                platform=it.platform,
                episode_id=it.episode_id,
                views=it.views,
                hook_3s_rate=it.hook_3s_rate,
                retention_30s_rate=it.retention_30s_rate,
                completion_rate=it.completion_rate,
                avg_watch_sec=it.avg_watch_sec,
                likes=it.likes,
                shares=it.shares,
                comments=it.comments,
                note=it.note,
            )
            for it in raw_items
        ]
        return {
            "project_id": pid,
            "saved_count": len(saved),
            "items": saved,
            "feedback": build_retention_feedback_for_writers_room(studio, pid, days=90),
        }

    @router.post("/episodes/{eid}/reroll-qc-failed")
    def reroll_episode_qc_failed_shots(eid: str, body: RerollQcFailedReq | None = Body(default=None)):
        """一键筛出本集全部质检未通过（标红 !）或低于评分门槛的瑕疵镜并定向重拍；
        当 auto_heal=True 时真实挂接 qc_autoheal.run_episode_qc_autoheal 执行
        「受控重试 -> 统一质检复核 -> 仅更优自动上位、绝不降级已有候选」闭环（支持跨副本取消与进度追踪）。
        """
        import threading
        import time as _time
        from filmkit.serve.qc_autoheal import (
            build_live_autoheal_reroll_fn,
            needs_autoheal,
            run_episode_qc_autoheal,
        )
        from filmkit.serve.studio_schemas import BatchAnimateReq

        req_b = body or RerollQcFailedReq()
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        failed = [s for s in shots if needs_autoheal(s, min_score=req_b.min_qc_score)]
        if not failed:
            return {
                "episode_id": eid,
                "failed_count": 0,
                "shot_ids": [],
                "shot_orders": [],
                "auto_heal": bool(req_b.auto_heal),
                "batch": None,
            }
        failed_ids = [str(s["id"]) for s in failed]
        failed_orders = [int(s["sort_order"]) for s in failed]

        if req_b.auto_heal:
            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
            reroll_cb = getattr(srv, "_autoheal_reroll_fn", None) or build_live_autoheal_reroll_fn(srv, studio, ep, proj)
            qc_cb = getattr(srv, "_autoheal_qc_fn", None)

            state: dict[str, Any] = {
                "running": True,
                "mode": "autoheal",
                "total": len(failed_ids),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "healed_count": 0,
                "promoted_shots": [],
                "still_failed": [],
                "attempts_used": 0,
                "current_shot": failed_orders[0] if failed_orders else 0,
                "errors": [],
                "updated_at": _time.time(),
            }
            if batch_coord is not None:
                batch_coord.begin("episode", eid, state)
            else:
                studio.save_batch_job(f"episode:{eid}", "episode", state)

            def _exec_autoheal() -> dict[str, Any]:
                def _on_done(shot_res: dict[str, Any], done_n: int, _tot: int) -> None:
                    state["done"] = done_n
                    state["current_shot"] = int(shot_res.get("sort_order") or 0)
                    if shot_res.get("healed"):
                        state["succeeded"] = int(state.get("succeeded") or 0) + 1
                        state["healed_count"] = int(state.get("healed_count") or 0) + 1
                    else:
                        state["failed"] = int(state.get("failed") or 0) + 1
                        if shot_res.get("issues"):
                            state["errors"].append(f"#{shot_res.get('sort_order')}: {'; '.join(shot_res['issues'][:2])}")
                    state["updated_at"] = _time.time()
                    if batch_coord is not None:
                        batch_coord.persist("episode", eid, state)
                    else:
                        studio.save_batch_job(f"episode:{eid}", "episode", state)

                try:
                    report = run_episode_qc_autoheal(
                        studio,
                        srv.root,
                        eid,
                        min_score=float(req_b.min_qc_score),
                        max_attempts=int(req_b.max_attempts),
                        shot_ids=failed_ids,
                        reroll_fn=reroll_cb,
                        qc_fn=qc_cb,
                        on_shot_done=_on_done,
                        is_canceled=(lambda: batch_coord.is_canceled("episode", eid)) if batch_coord is not None else None,
                    )
                    state["healed_count"] = int(report.get("healed_count") or 0)
                    state["promoted_shots"] = list(report.get("promoted_shots") or [])
                    state["still_failed"] = list(report.get("still_failed") or [])
                    state["attempts_used"] = int(report.get("attempts_used") or 0)
                    return report
                except Exception as exc:
                    state["errors"].append(f"自愈异常: {str(exc)[:140]}")
                    return {
                        "episode_id": eid,
                        "target_count": len(failed_ids),
                        "healed_count": int(state.get("healed_count") or 0),
                        "promoted_shots": list(state.get("promoted_shots") or []),
                        "still_failed": failed_ids,
                        "attempts_used": int(state.get("attempts_used") or 0),
                        "results": [],
                    }
                finally:
                    state["running"] = False
                    state["updated_at"] = _time.time()
                    if batch_coord is not None:
                        batch_coord.persist("episode", eid, state)
                    else:
                        studio.save_batch_job(f"episode:{eid}", "episode", state)

            if req_b.sync_run:
                report = _exec_autoheal()
                return {
                    "episode_id": eid,
                    "failed_count": len(failed_ids),
                    "shot_ids": failed_ids,
                    "shot_orders": failed_orders,
                    "auto_heal": True,
                    "min_qc_score": float(req_b.min_qc_score),
                    "max_attempts": int(req_b.max_attempts),
                    "report": report,
                    "batch": dict(state),
                }

            threading.Thread(target=_exec_autoheal, daemon=True, name=f"autoheal-{eid[:8]}").start()
            return {
                "episode_id": eid,
                "failed_count": len(failed_ids),
                "shot_ids": failed_ids,
                "shot_orders": failed_orders,
                "auto_heal": True,
                "min_qc_score": float(req_b.min_qc_score),
                "max_attempts": int(req_b.max_attempts),
                "batch": dict(state),
            }

        if batch_animate_fn is None:
            raise HTTPException(status_code=500, detail="批量重拍引擎未注册")
        res = batch_animate_fn(eid, BatchAnimateReq(force=True, shot_ids=failed_ids, only_qc_failed=True))
        return {
            "episode_id": eid,
            "failed_count": len(failed_ids),
            "shot_ids": failed_ids,
            "shot_orders": failed_orders,
            "auto_heal": False,
            "min_qc_score": float(req_b.min_qc_score),
            "max_attempts": int(req_b.max_attempts),
            **res,
        }

    @router.post("/episodes/{eid}/upgrade-draft-to-hero")
    def upgrade_episode_draft_to_hero(eid: str, body: UpgradeDraftToHeroReq | None = Body(default=None)):
        """两段式创作（低成本草稿确认剧情 -> 一键升级旗舰模型精拍）：
        校验剧情确认状态，按 quality_first 为草稿/主角镜生成旗舰路由升级方案并自动注入多人 180° 空间轴线护栏。
        """
        from filmkit.serve.studio_schemas import BatchAnimateReq

        req_b = body or UpgradeDraftToHeroReq()
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        if req_b.require_story_confirmed and not bool(ep.get("story_confirmed")):
            raise HTTPException(
                status_code=409,
                detail="遵循「先确认剧情再精拍/超分」铁律：请先确认本集剧情无误，再一键升级旗舰模型精拍",
            )
        shots = studio.list_shots(eid)
        st_cfg = studio.get_settings()
        plan = plan_draft_to_hero_upgrade(
            shots,
            st_cfg,
            only_draft_or_hero_tier=bool(req_b.only_draft_or_hero_tier),
        )
        updated_guardrails = 0
        if req_b.apply_spatial_guardrail:
            by_id = {s["id"]: s for s in shots}
            for item in plan["shots"]:
                g = str(item.get("spatial_guardrail") or "").strip()
                sid = item["shot_id"]
                if not g or sid not in by_id:
                    continue
                cur_prompt = str(by_id[sid].get("prompt") or "").strip()
                if "180-degree" not in cur_prompt.lower():
                    new_prompt = f"{cur_prompt}\n{g}".strip() if cur_prompt else g
                    studio.update_shot(sid, prompt=new_prompt, engine_override=item["target_engine"])
                    updated_guardrails += 1
                else:
                    studio.update_shot(sid, engine_override=item["target_engine"])
            else:
                for item in plan["shots"]:
                    sid = item["shot_id"]
                    if not item.get("spatial_guardrail") and sid in by_id:
                        studio.update_shot(sid, engine_override=item["target_engine"])

        batch_res = None
        if req_b.launch_batch and plan["shot_ids"]:
            if batch_animate_fn is None:
                raise HTTPException(status_code=500, detail="批量渲染引擎未注册")
            batch_res = batch_animate_fn(eid, BatchAnimateReq(force=True, shot_ids=plan["shot_ids"]))

        return {
            "episode_id": eid,
            "guardrails_applied": updated_guardrails,
            "plan": plan,
            "batch": batch_res,
        }

    @router.get("/episodes/{eid}/export-spec")
    def export_episode_spec(eid: str, fmt: str = "json"):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        chars = studio.list_characters(proj["id"])
        scenes = studio.list_scenes(proj["id"])
        spec = export_episode_to_spec(proj, ep, shots, chars, scenes)
        if fmt.strip().lower() == "yaml":
            return PlainTextResponse(dump_spec_yaml(spec), media_type="text/yaml; charset=utf-8")
        return {"spec": spec, "yaml": dump_spec_yaml(spec)}

    @router.post("/projects/{pid}/import-spec", status_code=201)
    def import_project_spec(pid: str, body: ImportSpecReq):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        raw: dict[str, Any] | None = body.spec
        if raw is None and body.yaml_text.strip():
            import yaml
            try:
                loaded = yaml.safe_load(body.yaml_text)
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"YAML 解析失败: {exc}") from exc
            if not isinstance(loaded, dict):
                raise HTTPException(status_code=400, detail="YAML 顶层必须是对象结构")
            raw = loaded
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail="请提供 spec 对象或 yaml_text")
        try:
            spec = normalize_spec_dict(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"剧集规格校验失败: {exc}") from exc

        scene_name_to_id: dict[str, str] = {
            str(sc.get("name") or "").strip(): str(sc["id"])
            for sc in studio.list_scenes(pid)
            if sc.get("name")
        }
        created_chars = 0
        created_scenes = 0
        if body.create_missing_assets:
            existing_chars = {str(c.get("name") or "").strip() for c in studio.list_characters(pid)}
            for c in spec["characters"]:
                if c["name"] not in existing_chars:
                    studio.create_character(
                        pid,
                        name=c["name"],
                        role=c.get("role", ""),
                        look=c.get("look", ""),
                        voice=c.get("voice", "zh-CN-YunxiNeural"),
                    )
                    existing_chars.add(c["name"])
                    created_chars += 1
            for sc in spec["scenes"]:
                if sc["name"] not in scene_name_to_id:
                    created_sc = studio.create_scene(
                        pid,
                        name=sc["name"],
                        description=sc.get("description", ""),
                    )
                    scene_name_to_id[sc["name"]] = str(created_sc["id"])
                    created_scenes += 1

        target_ep = studio.get_episode(body.episode_id) if body.episode_id else None
        if target_ep and target_ep.get("project_id") != pid:
            raise HTTPException(status_code=400, detail="目标剧集不属于当前项目")
        if not target_ep:
            target_ep = studio.create_episode(
                pid,
                title=spec["title"],
                aspect=spec["aspect"],
                engine=spec["engine"],
                story_text=spec["story_text"],
            )
        else:
            studio.update_episode(
                target_ep["id"],
                title=spec["title"] or target_ep["title"],
                story_text=spec["story_text"] or target_ep.get("story_text", ""),
            )

        shots_payload = []
        for s in spec["shots"]:
            sname = str(s.get("scene_name") or "").strip()
            shots_payload.append({
                "shot_type": s["shot_type"],
                "duration": s["duration"],
                "motion": s["motion"],
                "shot_scale": s["shot_scale"],
                "camera_angle": s["camera_angle"],
                "eyeline": s["eyeline"],
                "acting": s["acting"],
                "emotion": s["emotion"],
                "audio_bridge": s["audio_bridge"],
                "speaker_side": s["speaker_side"],
                "voice_space": s["voice_space"],
                "transition": s["transition"],
                "sfx": s["sfx"],
                "cast": s["cast"],
                "dialogue": s["dialogue"],
                "subtitle": s["subtitle"],
                "prompt": s["prompt"],
                "scene_id": scene_name_to_id.get(sname, ""),
                "link_prev": s["link_prev"],
                "lip_sync": s["lip_sync"],
            })
        new_shots = studio.replace_episode_shots(target_ep["id"], shots_payload)
        return {
            "episode": studio.get_episode(target_ep["id"]),
            "shots": new_shots,
            "created_characters": created_chars,
            "created_scenes": created_scenes,
            "schema_version": spec["schema_version"],
        }
