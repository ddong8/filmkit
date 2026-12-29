"""v6.0.0 工业化能力统一路由模块：
1) 开拍前镜头级混合模型路由与预算预览（/episodes/{eid}/route-preview）
2) 单集实测成本、耗时、引擎分布与重拍率看板（/episodes/{eid}/production-metrics）
3) 公开站观众留存数据反哺编剧室诊断简报（/projects/{pid}/retention-feedback）
4) 数据驱动剧集规格双向导入导出（/episodes/{eid}/export-spec 与 /projects/{pid}/import-spec）
5) 一键场景配置套餐预设（/settings/presets）
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from filmkit.production_spec import dump_spec_yaml, export_episode_to_spec, normalize_spec_dict
from filmkit.serve.analytics_feedback import (
    build_retention_feedback_for_writers_room,
    compute_episode_production_metrics,
)
from filmkit.serve.engine_adapters.hybrid_router import plan_episode_routes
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


def register_optimization_routes(router: APIRouter, srv: Any, studio: StudioStore) -> None:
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
