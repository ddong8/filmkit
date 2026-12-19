"""FastAPI APIRouter: 商业级 AI 漫剧工作室接口 (/api/studio/*)。"""
import asyncio
import hmac
import json as _json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from filmkit.serve import engines
from filmkit.serve.studio_store import StudioStore, make_slug, normalize_qc_fail_policy, qc_failed_shot_numbers

_MAX_UPLOAD_BYTES = 500 * 1024 * 1024
_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,6}$")


from filmkit.serve.studio_schemas import (
    BatchAnimateReq,
    BatchGenerateReq,
    BatchUpscaleReq,
    BgmGenerateReq,
    BreakdownReq,
    CharacterCreateReq,
    CharacterPatchReq,
    ComfyProbeReq,
    ComputeBindReq,
    ComputeExtendReq,
    ComputeInstallModelsReq,
    ComputeStartReq,
    ComputeStopSessionReq,
    ConfirmStoryReq,
    ContinuityPatchReq,
    EpisodeCreateReq,
    EpisodePatchReq,
    EpisodeQcAuditReq,
    GenerateShotReq,
    ListGatewayModelsReq,
    PickCandidateReq,
    ProjectBatchAnimateReq,
    ProjectCreateReq,
    ProjectPatchReq,
    PublishAgentClaimReq,
    PublishAgentHeartbeatReq,
    PublishAgentLoginReq,
    PublishAgentReportReq,
    PublishBatchDispatchReq,
    PublishDispatchReq,
    PublishJobPatchReq,
    PublishPrepareReq,
    RegisterFilmReq,
    ReorderReq,
    SceneCreateReq,
    ScenePatchReq,
    SettingsPatchReq,
    ShotCreateReq,
    ShotPatchReq,
    TtsTestReq,
)

async def _read_upload(request: Request) -> tuple[bytes, str]:
    ctype = (request.headers.get("content-type") or "").lower()
    buf = bytearray()
    if "multipart/form-data" in ctype:
        form = await request.form()
        up = form.get("file")
        if up is None or not hasattr(up, "read"):
            raise HTTPException(status_code=400, detail="缺少上传文件字段 file")
        fname = getattr(up, "filename", "") or "upload.bin"
        try:
            while True:
                chunk = await up.read(1024 * 1024)
                if not chunk:
                    break
                if len(buf) + len(chunk) > _MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=413, detail="文件大小超过 500MB 上限")
                buf.extend(chunk)
        finally:
            try:
                await up.close()
            except Exception:
                pass
    else:
        fname = request.query_params.get("filename") or "upload.bin"
        async for chunk in request.stream():
            if not chunk:
                continue
            if len(buf) + len(chunk) > _MAX_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="文件大小超过 500MB 上限")
            buf.extend(chunk)
    if not buf:
        raise HTTPException(status_code=400, detail="文件大小须在 1B ~ 500MB 之间")
    return bytes(buf), fname


def _safe_suffix(filename: str, default: str = ".png") -> str:
    suf = Path(filename).suffix.lower()
    return suf if _SAFE_EXT.match(suf) else default


_LIVE_ACTION_PRESETS = frozenset({
    "chinese_viral_skit",
    "live_action_drama",
    "urban_romance",
    "costume_drama",
    "action_scifi_blockbuster",
    "product_commercial",
    "cinematic_documentary",
    "music_video_rhythm",
    "feature_film_trailer",
})


def _append_continuity_hint(prompt: str, studio: StudioStore, proj_id: str) -> str:
    """将项目级跨集连续性状态（服装/道具/伤情/时段）精炼注入单镜提示词末尾，防跨集穿帮。"""
    summary = studio.format_continuity_prompt(proj_id)
    if not summary:
        return prompt
    compact = "; ".join(line.lstrip("- ").strip() for line in summary.splitlines() if line.strip())
    if not compact:
        return prompt
    if len(compact) > 260:
        compact = compact[:257].rstrip() + "..."
    return f"{prompt}, continuity lock: {compact}" if prompt else f"continuity lock: {compact}"


def create_studio_router(srv: Any, studio: StudioStore, require_auth: Any) -> APIRouter:
    def _require_admin_user(request: Request) -> dict[str, Any]:
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "") != "admin":
            raise HTTPException(status_code=403, detail="仅管理员可执行该操作")
        return user

    def _enforce_tenant_isolation(request: Request) -> None:
        """全路由统一多租户与私有项目越权封口（覆盖主路由与时间轴/HLS/CDN/快封/连续性/分镜/角色/场景/分发子路由）。"""
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "admin") == "admin":
            return
        params = request.path_params or {}
        project_id = ""
        if params.get("pid"):
            project_id = str(params["pid"])
        elif params.get("eid"):
            ep = studio.get_episode(str(params["eid"]))
            if ep:
                project_id = str(ep.get("project_id") or "")
        elif params.get("sid"):
            shot = studio.get_shot(str(params["sid"]))
            if shot:
                ep = studio.get_episode(str(shot.get("episode_id") or ""))
                if ep:
                    project_id = str(ep.get("project_id") or "")
        elif params.get("cid"):
            ch = studio.get_character(str(params["cid"]))
            if ch:
                project_id = str(ch.get("project_id") or "")
        elif params.get("scid"):
            sc = studio.get_scene(str(params["scid"]))
            if sc:
                project_id = str(sc.get("project_id") or "")
        elif params.get("prid"):
            pr = studio.get_prop(str(params["prid"]))
            if pr:
                project_id = str(pr.get("project_id") or "")
        elif params.get("jid"):
            job = studio.get_publish_job(str(params["jid"]))
            if job:
                project_id = str(job.get("project_id") or "")
        if not project_id:
            return
        proj = studio.get_project(project_id)
        if not proj:
            return
        uid = str(user.get("id") or "")
        tid = str(user.get("tenant_id") or "default")
        p_tid = str(proj.get("tenant_id") or "default")
        p_vis = str(proj.get("visibility") or "team")
        p_own = str(proj.get("owner_id") or "")
        if p_tid != tid or (p_vis == "private" and p_own and p_own != uid):
            raise HTTPException(status_code=403, detail="无权访问其他租户或私有项目")

    router = APIRouter(
        prefix="/api/studio",
        dependencies=[Depends(require_auth), Depends(_enforce_tenant_isolation)],
    )

    # ---------- Voices, BGM, Analytics & Settings ----------
    @router.get("/voices")
    def list_voices():
        return {"voices": engines.CURATED_VOICES}

    @router.post("/voices/preview")
    async def preview_voice(body: TtsTestReq):
        out_rel = f"assets/_tts_preview/voice_{uuid.uuid4().hex[:8]}.mp3"
        out_abs = (srv.root / out_rel).resolve()
        st = studio.get_settings()
        t0 = time.time()
        try:
            _, used_engine = await engines.synth_preview_tts(
                body.text, body.voice, out_abs, rate=body.rate, pitch=body.pitch, settings=st
            )
        except Exception as e:
            studio.record_usage(
                action="tts_preview", engine=st.get("tts_engine", "edge_tts"), model=body.voice,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e)
            )
            raise HTTPException(status_code=400, detail=f"配音试听失败: {e}")
        studio.record_usage(
            action="tts_preview", engine=used_engine.split(":")[0], model=body.voice,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.0
        )
        return {"url": f"/api/assets?path={out_rel}&t={int(time.time())}", "path": out_rel, "engine": used_engine}

    @router.get("/bgm")
    def list_bgm():
        bgm_dir = (srv.root / "assets" / "_bgm").resolve()
        items = []
        if bgm_dir.is_dir():
            for p in sorted(bgm_dir.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
                if p.is_file() and p.suffix.lower() in (".mp3", ".wav", ".m4a", ".flac", ".ogg"):
                    rel = f"assets/_bgm/{p.name}"
                    items.append({
                        "name": p.name,
                        "path": rel,
                        "size": p.stat().st_size,
                        "url": f"/api/assets?path={rel}",
                    })
        return {"items": items}

    @router.post("/bgm/upload", status_code=201)
    async def upload_bgm(request: Request):
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".mp3")
        if suf not in (".mp3", ".wav", ".m4a", ".flac", ".ogg"):
            raise HTTPException(status_code=400, detail="BGM 仅支持 mp3 / wav / m4a / flac / ogg 音频格式")
        stem = make_slug(Path(fname).stem, "bgm")
        rel = f"assets/_bgm/{stem}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return {
            "item": {
                "name": target.name,
                "path": rel,
                "size": len(data),
                "url": f"/api/assets?path={rel}",
            }
        }

    @router.post("/bgm/generate", status_code=201)
    def generate_bgm(body: BgmGenerateReq):
        from filmkit import sfx as sfx_mod
        stem = make_slug(body.name or "lyria_score", "lyria")
        rel = f"assets/_bgm/{stem}_{uuid.uuid4().hex[:6]}.mp3"
        target = (srv.root / rel).resolve()
        t0 = time.time()
        try:
            res = sfx_mod.generate_lyria_bgm(body.prompt, target, model=body.model or "lyria-3-pro-preview")
        except Exception as e:
            studio.record_usage(
                action="bgm_generate", engine="lyria", model=body.model,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=f"AI 电影配乐生成失败: {e}")
        studio.record_usage(
            action="bgm_generate", engine="lyria", model=res["model"],
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.06,
        )
        return {
            "item": {
                "name": target.name,
                "path": rel,
                "size": res["bytes"],
                "url": f"/api/assets?path={rel}",
                "model": res["model"],
            }
        }

    @router.post("/episodes/{eid}/auto-bgm", status_code=201)
    def auto_generate_episode_bgm(eid: str):
        """一键按本集剧情与分镜情绪弧线自动谱写并绑定电影纯器乐配乐（优先 Lyria 3 Pro，无 Key 时自动降级内置电影情绪合成器）。"""
        from filmkit import sfx as sfx_mod, video as vid

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        shots = studio.list_shots(eid)
        total_sec = max(30.0, sum(float(s.get("duration") or 4.0) for s in shots) + 4.0)
        prompt, mood = sfx_mod.compose_episode_bgm_prompt(
            (proj or {}).get("preset") or "live_action_drama",
            ep.get("story_text") or "",
            shots,
            total_sec=total_sec,
        )
        stem = make_slug(f"{(proj or {}).get('slug') or 'ep'}_{ep['slug']}_score", "score")
        rel = f"assets/_bgm/{stem}_{uuid.uuid4().hex[:6]}.mp3"
        target = (srv.root / rel).resolve()
        t0 = time.time()
        used_engine = "lyria"
        used_model = "lyria-3-pro-preview"
        try:
            res = sfx_mod.generate_lyria_bgm(prompt, target, model=used_model)
            used_model = res.get("model") or used_model
            est_cost = 0.06
        except Exception:
            # 二级兜底：若用户已启动自有云端 GPU 控制端，优先调用开源商用音乐模型 (/generate-bgm: ACE-Step / MusicGen)
            st_cur = studio.get_settings()
            ctrl_url = str(st_cur.get("face_lock_control_url") or st_cur.get("_compute_control_url") or "").strip()
            ctrl_tok = str(st_cur.get("face_lock_control_token") or st_cur.get("_compute_control_token") or "").strip()
            if not ctrl_url and hasattr(srv, "compute") and srv.compute is not None:
                c_st = srv.compute.get_status()
                ctrl_url = str(c_st.get("control_url") or "").strip()
                with srv.compute._lock:
                    ctrl_tok = str(srv.compute._state.get("control_token") or "").strip()
            remote_ok = False
            if ctrl_url and ctrl_tok:
                try:
                    r_bgm = sfx_mod.generate_remote_gpu_bgm(
                        ctrl_url, ctrl_tok, prompt, target, duration_sec=total_sec, mood=mood,
                    )
                    used_engine = str(r_bgm.get("engine") or "remote_gpu")
                    used_model = str(r_bgm.get("model") or "acestep")
                    est_cost = 0.0
                    remote_ok = True
                except Exception:
                    remote_ok = False
            if not remote_ok:
                ff = vid.find_ffmpeg(None)
                sfx_mod.build_cinematic_bgm(ff, target, mood=mood, total_sec=total_sec)
                used_engine = "cinema_synth"
                used_model = f"cinema_synth:{mood}"
                est_cost = 0.0

        studio.update_episode(eid, bgm_path=rel)
        studio.record_usage(
            action="bgm_auto_generate", engine=used_engine, model=used_model, target_id=eid,
            project_id=ep["project_id"], episode_id=eid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=est_cost,
            detail=f"mood={mood}",
        )
        return {
            "item": {
                "name": target.name,
                "path": rel,
                "size": target.stat().st_size if target.is_file() else 0,
                "url": f"/api/assets?path={rel}",
                "model": used_model,
                "engine": used_engine,
                "mood": mood,
                "prompt": prompt,
            },
            "episode": studio.get_episode(eid),
        }

    @router.get("/analytics")
    def get_analytics(request: Request, limit: int = Query(default=40, ge=5, le=200)):
        user = getattr(request.state, "user", None)
        is_admin = not isinstance(user, dict) or str(user.get("role") or "admin") == "admin"
        tenant_id = None if is_admin else str(user.get("tenant_id") or "default")
        summary = studio.get_usage_summary(limit=limit)
        if not is_admin:
            allowed_pids = {p["id"] for p in studio.list_projects(user=user)}
            summary = dict(summary)
            summary["recent"] = [
                r for r in (summary.get("recent") or [])
                if not r.get("project_id") or r.get("project_id") in allowed_pids
            ]
        tasks = srv.store.list_tasks(tenant_id=tenant_id) if hasattr(srv, "store") else []
        task_stats = {
            "total": len(tasks),
            "done": sum(1 for t in tasks if t.get("status") in ("succeeded", "done")),
            "failed": sum(1 for t in tasks if t.get("status") == "failed"),
            "running": sum(1 for t in tasks if t.get("status") in ("running", "queued")),
        }
        return {**summary, "render_tasks": task_stats}

    def _with_compute_channel(st_cfg: dict[str, Any]) -> dict[str, Any]:
        """将当前在线云算力或常驻 GPU 集群池节点地址与控制通道注入临时配置字典。"""
        from filmkit.serve import gpu_pool

        out_cfg = dict(st_cfg)
        pool_nodes = [
            n for n in studio.list_gpu_nodes(enabled_only=True)
            if str(n.get("status") or "").lower() == "online"
        ]
        if pool_nodes:
            pool_nodes.sort(key=lambda x: (int(x.get("queue_depth") or 0), int(x.get("priority") or 100), -float(x.get("vram_free_gb") or 0.0)))
            best = pool_nodes[0]
            out_cfg["comfy_host"] = str(best["comfy_url"]).rstrip("/")
            if best.get("control_url") and best.get("control_token"):
                out_cfg.setdefault("_compute_control_url", best["control_url"])
                out_cfg.setdefault("_compute_control_token", best["control_token"])
            return out_cfg
        if hasattr(srv, "compute") and hasattr(srv.compute, "get_control_channel"):
            cu, ct = srv.compute.get_control_channel()
            if cu and ct:
                out_cfg.setdefault("_compute_control_url", cu)
                out_cfg.setdefault("_compute_control_token", ct)
        return out_cfg

    def _is_comfy_ready(st_cfg: dict[str, Any], host_override: str | None = None) -> bool:
        """真实判定 ComfyUI 算力是否在线：优先常驻 GPU 集群池，其次算力管理器，最后极速探测 /system_stats。"""
        from filmkit.serve import gpu_pool

        if not host_override and gpu_pool.select_cluster_worker_urls(studio, capability="h3", max_nodes=1):
            return True
        c_state = srv.compute.get_status() if hasattr(srv, "compute") else {}
        if c_state.get("status") == "ready" and (host_override or c_state.get("comfy_url") or st_cfg.get("comfy_host")):
            return True
        host = (host_override or st_cfg.get("comfy_host") or "").strip().rstrip("/")
        if not host:
            return False
        import urllib.request as _ur
        try:
            with _ur.urlopen(f"{host}/system_stats", timeout=1.2) as r:
                return 200 <= int(getattr(r, "status", 0) or 0) < 300
        except Exception:
            return False

    def _resolve_shot_engine_for(
        shot: dict[str, Any],
        proj: dict[str, Any] | None,
        st_cfg: dict[str, Any],
        *,
        has_cast_refs: bool = False,
        has_dialogue: bool = False,
        host_override: str | None = None,
        comfy_ready_cache: list[bool | None] | None = None,
    ) -> str:
        """解析单镜目标视频引擎；仅在 auto 混排路径才按需执行一次真实 ComfyUI 探活（零额外开销）。"""
        raw_ov = str((shot or {}).get("engine_override") or "").strip().lower()
        global_eng = (st_cfg.get("video_i2v_engine") or "comfy_h3").strip().lower()
        need_probe = raw_ov == "auto" or (raw_ov == "" and global_eng == "auto")
        if need_probe:
            if comfy_ready_cache is not None and comfy_ready_cache[0] is not None:
                c_ready = bool(comfy_ready_cache[0])
            else:
                c_ready = _is_comfy_ready(st_cfg, host_override=host_override)
                if comfy_ready_cache is not None:
                    comfy_ready_cache[0] = c_ready
        else:
            c_ready = True
        return engines.resolve_shot_video_engine(
            shot, proj, st_cfg,
            has_cast_refs=has_cast_refs,
            has_dialogue=has_dialogue,
            comfy_ready=c_ready,
        )

    @router.get("/storage/backup")
    def download_studio_db_backup(request: Request):
        """基于 SQLite Online Backup API 导出零停机一致性热备份文件（仅管理员可用，防止跨租户泄露）。"""
        from fastapi.responses import FileResponse

        _require_admin_user(request)
        bk_dir = srv.root / ".filmkit_serve" / "backups"
        bk_file = bk_dir / f"studio_backup_{time.strftime('%Y%m%d_%H%M%S')}.db"
        studio.backup_to(bk_file)
        return FileResponse(path=str(bk_file), media_type="application/octet-stream", filename=bk_file.name)

    @router.get("/settings")
    def get_settings():
        st = studio.get_settings()
        from filmkit import storyboard as gs
        gemini_key_set = bool(
            (gs.SECRET_FILE.is_file() and gs.SECRET_FILE.read_text(encoding="utf-8").strip())
            or __import__("os").getenv("GEMINI_API_KEY")
            or __import__("os").getenv("GOOGLE_API_KEY")
        )
        safe = dict(st)
        for sk in (
            "llm_api_key", "openai_image_api_key", "tts_api_key", "video_api_key",
            "publish_agent_token", "cdn_s3_access_key", "cdn_s3_secret_key",
        ):
            safe[f"{sk}_set"] = bool(safe.get(sk))
            safe[sk] = ""
        safe["gemini_key_set"] = gemini_key_set
        return {"settings": safe}

    @router.put("/settings")
    def update_settings(request: Request, body: SettingsPatchReq):
        from filmkit.serve import media_cdn

        _require_admin_user(request)
        patch = {k: v for k, v in body.model_dump().items() if v is not None}
        # 留空表示不覆盖已有密钥
        for secret_key in (
            "llm_api_key", "openai_image_api_key", "tts_api_key", "video_api_key",
            "publish_agent_token", "cdn_s3_access_key", "cdn_s3_secret_key",
        ):
            if patch.get(secret_key) == "":
                patch.pop(secret_key, None)
        if "cdn_s3_prefix" in patch:
            try:
                patch["cdn_s3_prefix"] = media_cdn.sanitize_cdn_prefix(str(patch["cdn_s3_prefix"]))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        if "qc_fail_policy" in patch:
            patch["qc_fail_policy"] = normalize_qc_fail_policy(patch["qc_fail_policy"])
        from filmkit.serve.security import validate_colab_binary_setting, validate_outbound_url

        for bin_key in ("compute_colab_mcp_bin", "compute_colab_cli_bin"):
            if bin_key in patch and patch[bin_key]:
                try:
                    patch[bin_key] = validate_colab_binary_setting(str(patch[bin_key]))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=str(e))
        for url_key in ("llm_base_url", "openai_image_base_url", "tts_base_url", "video_api_base_url", "comfy_host", "publish_agent_url", "cdn_s3_endpoint"):
            if url_key in patch and str(patch[url_key] or "").strip():
                try:
                    validate_outbound_url(str(patch[url_key]))
                except ValueError as e:
                    raise HTTPException(status_code=400, detail=f"{url_key}: {e}")
        studio.update_settings(patch)
        return get_settings()

    @router.post("/engines/probe-comfy")
    def probe_comfy(request: Request, body: ComfyProbeReq):
        from filmkit.serve.security import validate_outbound_url
        _require_admin_user(request)
        try:
            validate_outbound_url(body.host)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return engines.probe_comfyui(body.host)

    @router.post("/engines/list-models")
    def list_gateway_models(request: Request, body: ListGatewayModelsReq):
        from filmkit.serve.security import validate_outbound_url

        _require_admin_user(request)
        try:
            validate_outbound_url(body.base_url)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        st = studio.get_settings()
        api_key = (body.api_key or "").strip()
        if not api_key and body.scope:
            key_map = {
                "llm": "llm_api_key",
                "image": "openai_image_api_key",
                "tts": "tts_api_key",
                "video": "video_api_key",
            }
            api_key = (st.get(key_map.get(body.scope, "")) or "").strip()
        try:
            models = engines.list_openai_models(body.base_url, api_key)
            return {"models": models}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ---------- On-Demand Cloud Compute (Colab Pro) ----------
    @router.get("/compute/status")
    def get_compute_status():
        return {"compute": srv.compute.get_status()}

    @router.get("/compute/account")
    def get_compute_account(request: Request, refresh: bool = False):
        _require_admin_user(request)
        st_cfg = studio.get_settings()
        return {
            "account": srv.compute.get_account_overview(force=bool(refresh)),
            "compute": srv.compute.get_status(),
            "config": {
                "compute_provider": st_cfg.get("compute_provider") or "auto",
                "compute_colab_gpus": st_cfg.get("compute_colab_gpus") or "G4,A100,H100",
                "compute_colab_high_mem": bool(st_cfg.get("compute_colab_high_mem", True)),
                "compute_colab_session": st_cfg.get("compute_colab_session") or "filmkit",
                "compute_models": st_cfg.get("compute_models") or "h3_bf16,h3_ref2va_bf16,seedvr2_fp16",
                "compute_auto_shutdown_min": int(st_cfg.get("compute_auto_shutdown_min") or 0),
                "compute_dual_worker": bool(st_cfg.get("compute_dual_worker", True)),
                "compute_gdrive_cache": bool(st_cfg.get("compute_gdrive_cache", True)),
                "compute_hourly_cu_rate": float(st_cfg.get("compute_hourly_cu_rate") or 12.0),
                "h3_precision": (st_cfg.get("h3_precision") or "bf16").strip().lower(),
                "h3_resolution": (st_cfg.get("h3_resolution") or "768p").strip().lower(),
                "h3_steps": max(12, min(30, int(st_cfg.get("h3_steps") or 24))),
            },
        }

    @router.post("/compute/sessions/stop")
    def stop_compute_session(request: Request, body: ComputeStopSessionReq):
        _require_admin_user(request)
        try:
            return srv.compute.stop_cloud_session(name=body.name, endpoint=body.endpoint)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/start")
    def start_compute(request: Request, body: ComputeStartReq | None = None):
        _require_admin_user(request)
        try:
            models = body.models if body else None
            gpus = body.gpus if body else None
            return {"compute": srv.compute.start(models=models, gpus=gpus)}
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/install-models")
    def install_compute_models(request: Request, body: ComputeInstallModelsReq):
        """在已启动的热卡上免重启按需补装权重（如剧情确认后补装 SeedVR2 7B FP16）。"""
        _require_admin_user(request)
        try:
            return srv.compute.install_models(body.models)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/stop")
    def stop_compute(request: Request):
        _require_admin_user(request)
        return {"compute": srv.compute.stop(reason="manual")}

    @router.post("/compute/check-gpu")
    def check_compute_gpu(request: Request):
        _require_admin_user(request)
        return {"compute": srv.compute.trigger_gpu_check()}

    @router.post("/compute/extend")
    def extend_compute_idle(request: Request, body: ComputeExtendReq | None = None):
        _require_admin_user(request)
        mins = max(1, min(240, int(body.minutes if body else 15)))
        return {"compute": srv.compute.extend_idle(minutes=mins)}

    @router.post("/compute/bind")
    def bind_compute_manual(request: Request, body: ComputeBindReq):
        from filmkit.serve.security import validate_outbound_url

        _require_admin_user(request)
        try:
            validate_outbound_url(body.comfy_url)
            if body.control_url:
                validate_outbound_url(body.control_url)
            if body.tts_url:
                validate_outbound_url(body.tts_url)
            return {
                "compute": srv.compute.bind_manual(
                    body.comfy_url, body.control_url, body.control_token,
                    tts_url=body.tts_url, comfy_worker_urls=body.comfy_worker_urls,
                )
            }
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    # ---------- Projects ----------
    @router.get("/presets")
    def list_presets():
        return {"presets": engines.PROJECT_PRESETS}

    @router.get("/projects")
    def list_projects(request: Request):
        user = getattr(request.state, "user", None)
        projects = studio.list_projects(user=user)
        for p in projects:
            p["episode_count"] = len(studio.list_episodes(p["id"]))
            p["character_count"] = len(studio.list_characters(p["id"]))
            p["scene_count"] = len(studio.list_scenes(p["id"]))
        return {"projects": projects}

    @router.post("/projects", status_code=201)
    def create_project(request: Request, body: ProjectCreateReq):
        if not body.name.strip():
            raise HTTPException(status_code=400, detail="项目名称不能为空")
        user = getattr(request.state, "user", None) or {}
        preset_key = (body.preset or "chinese_viral_skit").strip()
        preset_meta = engines.PROJECT_PRESETS.get(preset_key) or {}
        resolved_style = body.style.strip() or preset_meta.get("style", "")
        proj = studio.create_project(
            body.name, body.slug, resolved_style, body.aspect, body.default_engine,
            preset=preset_key,
            owner_id=str(user.get("id") or ""),
            tenant_id=str(user.get("tenant_id") or "default"),
            visibility=body.visibility,
        )
        ep = studio.create_episode(
            proj["id"],
            title="第1集",
            slug="ep01",
            aspect=body.aspect,
            engine=body.default_engine,
            subtitle_preset=str(preset_meta.get("subtitle_preset") or ""),
            export_profile=str(preset_meta.get("default_export_profile") or ""),
            bpm=float(preset_meta.get("default_bpm") or 0.0),
        )
        ep_patch: dict[str, Any] = {}
        if preset_meta.get("default_transition"):
            ep_patch["transition"] = str(preset_meta["default_transition"])
        if "default_duck_bgm" in preset_meta:
            ep_patch["duck_bgm"] = bool(preset_meta["default_duck_bgm"])
        if preset_meta.get("default_bgm_volume") is not None:
            ep_patch["bgm_volume"] = float(preset_meta["default_bgm_volume"])
        if ep_patch:
            ep = studio.update_episode(ep["id"], **ep_patch) or ep
        return {"project": proj, "default_episode": ep}

    def _ensure_project_access(request: Request, pid: str) -> dict[str, Any]:
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        user = getattr(request.state, "user", None)
        if not user or str(user.get("role") or "admin") == "admin":
            return proj
        uid = str(user.get("id") or "")
        tid = str(user.get("tenant_id") or "default")
        p_tid = str(proj.get("tenant_id") or "default")
        p_vis = str(proj.get("visibility") or "team")
        p_own = str(proj.get("owner_id") or "")
        if p_tid != tid or (p_vis == "private" and p_own and p_own != uid):
            raise HTTPException(status_code=403, detail="无权访问其他租户或私有项目")
        return proj

    @router.patch("/projects/{pid}")
    def patch_project(request: Request, pid: str, body: ProjectPatchReq):
        _ensure_project_access(request, pid)
        fields = body.model_dump()
        apply_style = bool(fields.pop("apply_preset_style", False))
        if apply_style and fields.get("preset") and fields.get("style") is None:
            preset_meta = engines.PROJECT_PRESETS.get(str(fields["preset"]).strip()) or {}
            if preset_meta.get("style"):
                fields["style"] = preset_meta["style"]
        proj = studio.update_project(pid, **fields)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"project": proj}

    @router.delete("/projects/{pid}")
    def delete_project(request: Request, pid: str):
        _ensure_project_access(request, pid)
        if not studio.delete_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        return {"ok": True}

    # ---------- Characters ----------
    @router.get("/projects/{pid}/characters")
    def list_characters(pid: str):
        return {"characters": studio.list_characters(pid)}

    @router.post("/projects/{pid}/characters", status_code=201)
    def create_character(pid: str, body: CharacterCreateReq):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        if not body.name.strip():
            raise HTTPException(status_code=400, detail="角色名不能为空")
        c = studio.create_character(
            pid, body.name, body.role, body.look, body.voice,
            rate=body.rate, pitch=body.pitch, voice_ref_text=body.voice_ref_text,
        )
        return {"character": c}

    @router.patch("/characters/{cid}")
    def patch_character(cid: str, body: CharacterPatchReq):
        c = studio.update_character(cid, **body.model_dump())
        if not c:
            raise HTTPException(status_code=404, detail="角色不存在")
        return {"character": c}

    @router.delete("/characters/{cid}")
    def delete_character(cid: str):
        if not studio.delete_character(cid):
            raise HTTPException(status_code=404, detail="角色不存在")
        return {"ok": True}

    @router.post("/characters/{cid}/reference")
    async def upload_character_ref(cid: str, request: Request):
        c = studio.get_character(cid)
        if not c:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(c["project_id"])
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".png")
        rel = f"assets/{proj['slug']}/characters/{make_slug(c['name'], cid)}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.update_character(cid, reference_path=rel)
        return {"character": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/characters/{cid}/voice-ref")
    async def upload_character_voice_ref(cid: str, request: Request):
        c = studio.get_character(cid)
        if not c:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(c["project_id"])
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".wav")
        if suf not in (".wav", ".mp3", ".m4a", ".flac", ".ogg"):
            raise HTTPException(status_code=400, detail="参考人声仅支持 wav / mp3 / m4a / flac / ogg 格式")
        rel = f"assets/{proj['slug']}/voices/{make_slug(c['name'], cid)}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.update_character(cid, voice_ref_path=rel)
        return {"character": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/characters/{cid}/generate-ref")
    def generate_character_ref(cid: str):
        c = studio.get_character(cid)
        if not c:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(c["project_id"])
        st = studio.get_settings()
        is_live = (proj.get("preset") or "chinese_viral_skit") in _LIVE_ACTION_PRESETS
        if is_live:
            prompt = (
                f"{proj['style']}, candid natural mainland Chinese character casting photo, "
                f"ordinary relatable native Han Chinese facial bone structure (natural monolid or inner-double eyelids, "
                f"soft brow ridge, moderate nose bridge, clean neutral 5200K natural skin tone with subtle real pores "
                f"and 100% dry velvety powder-set matte finish, strictly zero oily glare, zero sweat shine, everyday Chinese hairstyle and domestic attire, "
                f"zero Eurasian mixed-race features, zero Korean plastic-surgery V-chin idol face, zero beauty-filter smoothing), "
                f"waist-up three-quarter natural view, clean neutral 5200K diffused soft front daylight in an everyday mainland Chinese room, "
                f"{c['look'] or c['name']}"
            ).strip(", ")
        else:
            prompt = (
                f"{proj['style']}, character design turnaround portrait, full body front view, clean neutral background, "
                f"{c['look'] or c['name']}"
            ).strip(", ")
        rel = f"assets/{proj['slug']}/characters/{make_slug(c['name'], cid)}_{uuid.uuid4().hex[:6]}.png"
        target = (srv.root / rel).resolve()
        t0 = time.time()
        try:
            _, source = engines.generate_image_asset(prompt, "vertical", [], st, target)
        except Exception as e:
            studio.record_usage(
                action="char_ref_image", engine=st.get("image_engine", ""), target_id=cid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e)
            )
            raise HTTPException(status_code=400, detail=str(e))
        # 真人剧配角定妆照自动向同项目已上传/首个主角基准照对齐 5200K 亮度与白平衡，消除肤色割裂
        harmonized = False
        if is_live and target.is_file():
            try:
                cast_list = studio.list_characters(c["project_id"])
                anchor_p = None
                for other in cast_list:
                    if other["id"] == cid:
                        continue
                    oref = (other.get("reference_path") or "").strip()
                    if oref:
                        cand_a = (srv.root / oref.lstrip("/")).resolve()
                        if cand_a.is_file():
                            anchor_p = cand_a
                            break
                if anchor_p is not None:
                    from filmkit import video as vid

                    ff = vid.find_ffmpeg(None)
                    _, harmonized = vid.harmonize_portrait_to_anchor(ff, anchor_p, target, target, strength=0.55)
            except Exception:
                harmonized = False
        studio.record_usage(
            action="char_ref_image", engine=source.split(":")[0], model=source, target_id=cid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.04
        )
        updated = studio.update_character(cid, reference_path=rel)
        return {"character": updated, "source": source, "harmonized": harmonized, "url": f"/api/assets?path={rel}"}

    # ---------- Scenes (常驻场景空景库 Scene Bible) ----------
    @router.get("/projects/{pid}/scenes")
    def list_scenes(pid: str):
        return {"scenes": studio.list_scenes(pid)}

    @router.post("/projects/{pid}/scenes", status_code=201)
    def create_scene(pid: str, body: SceneCreateReq):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        if not body.name.strip():
            raise HTTPException(status_code=400, detail="场景名称不能为空")
        sc = studio.create_scene(pid, body.name, body.description)
        return {"scene": sc}

    @router.patch("/scenes/{scid}")
    def patch_scene(scid: str, body: ScenePatchReq):
        sc = studio.update_scene(scid, **body.model_dump())
        if not sc:
            raise HTTPException(status_code=404, detail="场景不存在")
        return {"scene": sc}

    @router.delete("/scenes/{scid}")
    def delete_scene(scid: str):
        if not studio.delete_scene(scid):
            raise HTTPException(status_code=404, detail="场景不存在")
        return {"ok": True}

    @router.post("/scenes/{scid}/reference")
    async def upload_scene_ref(scid: str, request: Request):
        sc = studio.get_scene(scid)
        if not sc:
            raise HTTPException(status_code=404, detail="场景不存在")
        proj = studio.get_project(sc["project_id"])
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".png")
        if suf not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail="场景空景图仅支持 png / jpg / jpeg / webp 格式")
        rel = f"assets/{proj['slug']}/scenes/{make_slug(sc['name'], scid)}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.update_scene(scid, reference_path=rel)
        return {"scene": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/scenes/{scid}/generate-ref")
    def generate_scene_ref(scid: str):
        """AI 生成纯空景环境板（严禁传入任何角色定妆图，提示词强制无人、无剪影，杜绝人物污染）。"""
        sc = studio.get_scene(scid)
        if not sc:
            raise HTTPException(status_code=404, detail="场景不存在")
        proj = studio.get_project(sc["project_id"])
        st = studio.get_settings()
        is_live = (proj.get("preset") or "chinese_viral_skit") in _LIVE_ACTION_PRESETS
        loc_hint = (
            "authentic everyday mainland Chinese real-life architecture, natural daylight or practical indoor lighting, "
            if is_live else ""
        )
        prompt = (
            f"{proj['style']}, {loc_hint}"
            f"empty atmospheric environment establishing plate, architectural set design reference, "
            f"strictly empty scene with ZERO people, NO human figures, NO characters, NO silhouettes, NO faces, "
            f"{sc['description'] or sc['name']}"
        ).strip(", ")
        rel = f"assets/{proj['slug']}/scenes/{make_slug(sc['name'], scid)}_{uuid.uuid4().hex[:6]}.png"
        target = (srv.root / rel).resolve()
        t0 = time.time()
        try:
            # 刻意传入空参考图列表 []，绝不带入角色定妆图
            _, source = engines.generate_image_asset(prompt, proj.get("aspect") or "vertical", [], st, target)
        except Exception as e:
            studio.record_usage(
                action="scene_ref_image", engine=st.get("image_engine", ""), target_id=scid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=str(e))
        studio.record_usage(
            action="scene_ref_image", engine=source.split(":")[0], model=source, target_id=scid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.04,
        )
        updated = studio.update_scene(scid, reference_path=rel)
        return {"scene": updated, "source": source, "url": f"/api/assets?path={rel}"}

    # ---------- Episodes ----------
    @router.get("/projects/{pid}/episodes")
    def list_episodes(request: Request, pid: str):
        _ensure_project_access(request, pid)
        eps = studio.list_episodes(pid)
        for ep in eps:
            shots = studio.list_shots(ep["id"])
            ep["shot_count"] = len(shots)
            ep["ready_count"] = sum(
                1 for s in shots if s.get("shot_type") == "comfy" or (s.get("active_candidate") is not None)
            )
            ep["total_duration"] = round(sum(float(s.get("duration") or 0) for s in shots), 1)
        return {"episodes": eps}

    @router.post("/projects/{pid}/episodes", status_code=201)
    def create_episode(request: Request, pid: str, body: EpisodeCreateReq):
        _ensure_project_access(request, pid)
        ep = studio.create_episode(
            pid, body.title, body.slug, body.aspect, body.engine, body.story_text,
            subtitle_preset=body.subtitle_preset, title_banner=body.title_banner,
            export_profile=body.export_profile, bpm=body.bpm,
        )
        return {"episode": ep}

    @router.post("/episodes/{eid}/confirm-story")
    def confirm_episode_story(request: Request, eid: str, body: ConfirmStoryReq | None = None):
        """确认/撤销本集剧情无误（R-STORY-BEFORE-UPSCALE：确认后才解锁 1080P 超分入口）。"""
        cur = studio.get_episode(eid)
        if not cur:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _ensure_project_access(request, cur["project_id"])
        confirmed = True if body is None else bool(body.confirmed)
        ep = studio.confirm_episode_story(eid, confirmed=confirmed)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        return {"episode": ep}

    @router.get("/episodes/{eid}")
    def get_episode_detail(request: Request, eid: str):
        from filmkit.publish.packager import resolve_episode_video

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = _ensure_project_access(request, ep["project_id"])
        chars = studio.list_characters(ep["project_id"])
        scenes = studio.list_scenes(ep["project_id"])
        shots = studio.list_shots(eid)
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        video_file = resolve_episode_video(srv.root, proj, ep, last_task) if proj else None
        return {
            "project": proj,
            "episode": ep,
            "characters": chars,
            "scenes": scenes,
            "shots": shots,
            "last_task": srv.public_task(last_task) if last_task else None,
            "has_video": bool(video_file and video_file.is_file()),
        }

    @router.patch("/episodes/{eid}")
    def patch_episode(request: Request, eid: str, body: EpisodePatchReq):
        cur = studio.get_episode(eid)
        if not cur:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _ensure_project_access(request, cur["project_id"])
        ep = studio.update_episode(eid, **body.model_dump())
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        return {"episode": ep}

    @router.delete("/episodes/{eid}")
    def delete_episode(request: Request, eid: str):
        cur = studio.get_episode(eid)
        if not cur:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _ensure_project_access(request, cur["project_id"])
        if not studio.delete_episode(eid):
            raise HTTPException(status_code=404, detail="剧集不存在")
        return {"ok": True}

    @router.post("/episodes/{eid}/ai-breakdown")
    def ai_breakdown(eid: str, body: BreakdownReq):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        if not body.story_text.strip():
            raise HTTPException(status_code=400, detail="请输入故事梗概或小说章节")
        proj = studio.get_project(ep["project_id"])
        chars = studio.list_characters(proj["id"])
        st = studio.get_settings()
        num_shots = max(2, min(24, int(body.shots)))
        cont_summary = studio.format_continuity_prompt(proj["id"])
        t0 = time.time()
        try:
            used_model, spec = engines.run_ai_breakdown(
                body.story_text, num_shots, chars, ep["engine"], ep["aspect"], st,
                preset=proj.get("preset", ""),
                continuity_summary=cont_summary,
            )
        except Exception as e:
            studio.record_usage(
                action="ai_breakdown", engine="gemini", model=st.get("gemini_model") or "auto",
                target_id=eid, duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e)
            )
            raise HTTPException(status_code=400, detail=f"AI 拆镜失败: {e}")
        studio.record_usage(
            action="ai_breakdown", engine="gemini", model=used_model, target_id=eid,
            project_id=proj["id"], episode_id=eid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.002,
            detail=f"{len(spec.get('shots') or [])} shots",
        )

        # 仅在项目未设定自定义画风时回填模型生成的画风，防止真人写实短剧被覆盖成漫画风
        if spec.get("style") and not (proj.get("style") or "").strip():
            studio.update_project(proj["id"], style=str(spec["style"]).strip())

        voices_spec = spec.get("voices") or {}
        for cname, voice in voices_spec.items():
            studio.upsert_character_by_name(proj["id"], cname, voice=str(voice or ""))

        shots_payload = []
        motions = ("zoom_in", "zoom_in_handheld", "shock_zoom", "zoom_out", "pan_left", "pan_right", "static")
        scales = ("wide", "medium", "closeup", "extreme_closeup", "ots")
        angles = ("eye_level", "low_angle", "high_angle", "dutch")
        default_scales = ("wide", "medium", "ots", "closeup", "ots", "closeup", "medium", "extreme_closeup")
        for idx, raw in enumerate(spec.get("shots") or [], 1):
            hero = bool(raw.get("hero"))
            cast = list(raw.get("cast") or [])
            for cname in cast:
                studio.upsert_character_by_name(proj["id"], cname, voice=str(voices_spec.get(cname, "")))
            scale = raw.get("shot_scale") if raw.get("shot_scale") in scales else default_scales[(idx - 1) % len(default_scales)]
            angle = raw.get("camera_angle") if raw.get("camera_angle") in angles else "eye_level"
            dial = str(raw.get("dialogue") or "").strip()
            lip_sync = bool(raw.get("lip_sync")) if "lip_sync" in raw else bool(dial and scale in ("closeup", "medium", "ots"))
            raw_dur = float(raw.get("duration") or 4.0)
            if dial:
                est_frames = engines.estimate_h3_frame_length(raw_dur, dialogue=dial, fps=24)
                cal_dur = round(est_frames / 24.0, 2)
            else:
                cal_dur = round(max(2.5, min(8.0, raw_dur)), 2)
            shots_payload.append({
                "shot_type": "clip" if hero else "image",
                "duration": cal_dur,
                "motion": raw.get("motion") if raw.get("motion") in motions else motions[(idx - 1) % 4],
                "shot_scale": scale,
                "camera_angle": angle,
                "lip_sync": lip_sync,
                "link_prev": bool(raw.get("link_prev", False)),
                "acting": str(raw.get("acting") or "").strip(),
                "voice_space": str(raw.get("voice_space") or "indoor_room").strip(),
                "transition": str(raw.get("transition") or ("cut" if idx > 1 else "")).strip(),
                "emotion": str(raw.get("emotion") or "").strip(),
                "audio_bridge": str(raw.get("audio_bridge") or "").strip(),
                "speaker_side": str(raw.get("speaker_side") or "").strip().lower() if str(raw.get("speaker_side") or "").strip().lower() in ("left", "right", "center") else "",
                "engine_override": str(raw.get("engine_override") or "").strip().lower(),
                "sfx": str(raw.get("sfx") or "").strip(),
                "cast": cast,
                "dialogue": dial,
                "subtitle": str(raw.get("subtitle") or "").strip(),
                "prompt": str(raw.get("prompt") or "").strip(),
            })

        studio.update_episode(eid, story_text=body.story_text)
        shots = studio.replace_episode_shots(eid, shots_payload)
        return {
            "model": used_model,
            "project": studio.get_project(proj["id"]),
            "characters": studio.list_characters(proj["id"]),
            "shots": shots,
        }

    @router.get("/episodes/{eid}/qc-summary")
    def episode_qc_summary(eid: str, rebuild: bool = False):
        """返回整集 3 帧/镜质检接触表与逐镜分辨率/时长/超分/锁脸/ASR 体检报告。"""
        from filmkit.serve.studio_qc import inspect_episode_qc

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        chars = studio.list_characters(proj["id"])
        return inspect_episode_qc(
            srv.root, proj, ep, shots, studio.get_settings(),
            characters=chars, run_asr=False, rebuild_sheet=rebuild,
        )

    @router.post("/episodes/{eid}/qc-audit")
    def episode_qc_audit(eid: str, body: EpisodeQcAuditReq | None = None):
        """主动触发整集接触表重建、逐镜原生对白 ASR 听写、多角色 ArcFace 查脸与跨镜声纹一致性体检。"""
        from filmkit.serve.studio_qc import inspect_episode_qc

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        chars = studio.list_characters(proj["id"])
        req = body or EpisodeQcAuditReq()
        return inspect_episode_qc(
            srv.root, proj, ep, shots, studio.get_settings(),
            characters=chars,
            run_asr=bool(req.run_asr),
            run_face=bool(req.run_face),
            run_voice=bool(req.run_voice),
            rebuild_sheet=bool(req.rebuild_sheet),
        )

    # ---------- Shots ----------
    @router.post("/episodes/{eid}/shots", status_code=201)
    def add_shot(eid: str, body: ShotCreateReq):
        if not studio.get_episode(eid):
            raise HTTPException(status_code=404, detail="剧集不存在")
        return {"shot": studio.add_shot(eid, **body.model_dump())}

    @router.patch("/shots/{sid}")
    def patch_shot(sid: str, body: ShotPatchReq):
        shot = studio.update_shot(sid, **body.model_dump())
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        return {"shot": shot}

    @router.delete("/shots/{sid}")
    def delete_shot(sid: str):
        if not studio.delete_shot(sid):
            raise HTTPException(status_code=404, detail="分镜不存在")
        return {"ok": True}

    @router.post("/episodes/{eid}/shots/reorder")
    def reorder_shots(eid: str, body: ReorderReq):
        if not studio.get_episode(eid):
            raise HTTPException(status_code=404, detail="剧集不存在")
        return {"shots": studio.reorder_shots(eid, body.shot_ids)}

    def _resolve_shot_scene_and_last_frame(shot: dict[str, Any], proj: dict[str, Any]) -> tuple[Path | None, Path | None]:
        scene_ref_abs: Path | None = None
        scid = (shot.get("scene_id") or "").strip()
        if scid:
            sc = studio.get_scene(scid)
            if sc and sc.get("project_id") == proj["id"] and sc.get("reference_path"):
                cand = (srv.root / sc["reference_path"].lstrip("/")).resolve()
                if cand.is_file():
                    scene_ref_abs = cand
        last_frame_abs: Path | None = None
        lf_rel = (shot.get("last_frame_path") or "").strip()
        if lf_rel:
            cand_lf = (srv.root / lf_rel.lstrip("/")).resolve()
            if cand_lf.is_file():
                last_frame_abs = cand_lf
        return scene_ref_abs, last_frame_abs

    def _resolve_shot_cast_refs(
        shot: dict[str, Any], chars: dict[str, dict[str, Any]], spk_name: str = ""
    ) -> tuple[list[Path], list[str]]:
        """解析分镜出镜角色的原始参考照路径与角色名列表，用于 MiniMax-H3 ref2va (<Picture 1..K>) 与真人锁脸后处理。"""
        ordered_names: list[str] = []
        for nm in [*(shot.get("cast") or []), spk_name]:
            s = (nm or "").strip()
            if s and s not in ordered_names:
                ordered_names.append(s)
        paths: list[Path] = []
        labels: list[str] = []
        seen: set[Path] = set()
        for nm in ordered_names:
            ch = chars.get(nm)
            rel_img = (ch.get("reference_path") or ch.get("ref_image_path") or "").strip() if ch else ""
            if not rel_img:
                continue
            cand = (srv.root / rel_img.lstrip("/")).resolve()
            if cand.is_file() and cand not in seen:
                seen.add(cand)
                paths.append(cand)
                labels.append(nm)
        return paths, labels

    @router.post("/shots/{sid}/last-frame")
    async def upload_shot_last_frame(sid: str, request: Request):
        """上传镜头尾帧锚定图（首尾双帧锁定，防止后半段人物出画或画风漂移）。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".png")
        if suf not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail="尾帧锚定图仅支持 png / jpg / jpeg / webp 格式")
        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_lastframe_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.update_shot(sid, last_frame_path=rel)
        return {"shot": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/shots/{sid}/upload")
    async def upload_shot_candidate(sid: str, request: Request):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        data, fname = await _read_upload(request)
        suf = _safe_suffix(fname, ".png")
        kind = "clip" if suf in (".mp4", ".mov", ".webm", ".mkv") else "image"
        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.add_shot_candidate(sid, path=rel, kind=kind, source="upload")
        return {"shot": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/shots/{sid}/generate")
    def generate_shot_candidates(sid: str, body: GenerateShotReq):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(shot, proj)
        ref_paths: list[Path] = []
        if scene_ref_abs:
            ref_paths.append(scene_ref_abs)
        for name in (shot.get("cast") or []):
            if name in chars and chars[name].get("reference_path"):
                rp = (srv.root / chars[name]["reference_path"]).resolve()
                if rp.is_file() and rp not in ref_paths:
                    ref_paths.append(rp)
        full_prompt = engines.compose_shot_prompt(
            proj.get("style", ""), shot.get("prompt", ""),
            shot.get("shot_scale", ""), shot.get("camera_angle", ""),
        )
        if not full_prompt.strip():
            raise HTTPException(status_code=400, detail="请先填写分镜英文提示词 Prompt")

        st = studio.get_settings()
        count = max(1, min(4, int(body.count)))
        updated = shot
        for _ in range(count):
            rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_ai_{uuid.uuid4().hex[:6]}.png"
            target = (srv.root / rel).resolve()
            t0 = time.time()
            try:
                _, source = engines.generate_image_asset(full_prompt, ep["aspect"], ref_paths, st, target)
            except Exception as e:
                studio.record_usage(
                    action="shot_image", engine=st.get("image_engine", ""), target_id=sid,
                    duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e)
                )
                raise HTTPException(status_code=400, detail=str(e))
            studio.record_usage(
                action="shot_image", engine=source.split(":")[0], model=source, target_id=sid,
                duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.04
            )
            updated = studio.add_shot_candidate(sid, path=rel, kind="image", source=source)
        return {"shot": updated}

    @router.post("/shots/{sid}/pick")
    def pick_shot_candidate(sid: str, body: PickCandidateReq):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        cand = next((c for c in shot["candidates"] if c["id"] == body.candidate_id), None)
        if not cand:
            raise HTTPException(status_code=404, detail="候选素材不存在")
        updated = studio.update_shot(
            sid,
            active_candidate_id=cand["id"],
            shot_type="clip" if cand["kind"] == "clip" else "image",
        )
        return {"shot": updated}

    @router.post("/shots/{sid}/tts-preview")
    async def shot_tts_preview(sid: str):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        text = (shot.get("dialogue") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="该分镜没有台词")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        speaker = ""
        for sep in ("：", ":"):
            if sep in text:
                speaker = text.split(sep, 1)[0].strip()
                break
        c_info = chars.get(speaker) or {}
        voice = c_info.get("voice") or "zh-CN-YunxiNeural"
        rate = c_info.get("rate") or "+0%"
        pitch = c_info.get("pitch") or "+0Hz"
        voice_ref_abs = (
            (srv.root / c_info["voice_ref_path"].lstrip("/")).resolve()
            if c_info.get("voice_ref_path")
            else None
        )
        st = studio.get_settings()
        rel = f"assets/{proj['slug']}_{ep['slug']}/tts_{sid}_{uuid.uuid4().hex[:6]}.mp3"
        target = (srv.root / rel).resolve()
        t0 = time.time()
        try:
            _, used_engine = await engines.synth_preview_tts(
                text, voice, target, rate=rate, pitch=pitch, settings=st,
                voice_ref_path=voice_ref_abs, voice_ref_text=c_info.get("voice_ref_text") or "",
                emotion=shot.get("acting") or "",
            )
        except Exception as e:
            studio.record_usage(
                action="shot_tts", engine=st.get("tts_engine", "edge_tts"), model=voice, target_id=sid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e)
            )
            raise HTTPException(status_code=400, detail=f"配音生成失败: {e}")
        studio.record_usage(
            action="shot_tts", engine=used_engine.split(":")[0], model=voice, target_id=sid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.0
        )
        updated = studio.update_shot(sid, tts_preview_path=rel)
        return {"shot": updated, "voice": voice, "engine": used_engine, "url": f"/api/assets?path={rel}&t={int(time.time())}"}

    def _resolve_worker_hosts(st_cfg: dict[str, Any]) -> list[str]:
        from filmkit.serve import gpu_pool

        hosts: list[str] = []
        # 1) 优先路由常驻独立 GPU 集群池在线节点（按队列深度 + 优先级自动负载均衡）
        for u in gpu_pool.select_cluster_worker_urls(studio, capability="", max_nodes=8):
            if u and u not in hosts:
                hosts.append(u)
        if hosts:
            return hosts
        # 2) 其次读取按需云算力管理器
        c_state = srv.compute.get_status() if hasattr(srv, "compute") else {}
        if c_state.get("status") == "ready":
            for u in c_state.get("comfy_worker_urls") or []:
                cu = (u or "").strip().rstrip("/")
                if cu and cu not in hosts:
                    hosts.append(cu)
            cu0 = (c_state.get("comfy_url") or "").strip().rstrip("/")
            if cu0 and cu0 not in hosts:
                hosts.append(cu0)
            if hosts:
                return hosts
        for raw_u in str(st_cfg.get("comfy_worker_hosts") or "").split(","):
            cu = raw_u.strip().rstrip("/")
            if cu and cu not in hosts:
                hosts.append(cu)
        primary = (st_cfg.get("comfy_host") or "").strip().rstrip("/")
        if primary and primary not in hosts:
            hosts.append(primary)
        return hosts

    def _resolve_h3_worker_hosts(st_cfg: dict[str, Any]) -> list[str]:
        """H3 BF16 高精权重（40.2GB + 768P 激活 ≈ 55GB/路）在单张 <130GB GPU 上强制单路运行防 OOM；
        SeedVR2 超分阶段仍走 _resolve_worker_hosts 保持 2x 双路并发。
        """
        hosts = _resolve_worker_hosts(st_cfg)
        if len(hosts) <= 1:
            return hosts
        prec = (st_cfg.get("h3_precision") or "bf16").strip().lower()
        is_bf16 = prec not in ("int8", "pruned_int8", "fast", "low_vram")
        c_state = srv.compute.get_status() if hasattr(srv, "compute") else {}
        vram_gb = float(c_state.get("vram_total_gb") or 0.0)
        if is_bf16 and c_state.get("status") == "ready" and 0.0 < vram_gb < 130.0:
            return hosts[:1]
        return hosts

    def _maybe_capture_voice_anchor(
        shot: dict[str, Any],
        clip_abs: Path,
        source: str,
        proj: dict[str, Any],
        chars: dict[str, dict[str, Any]],
        st_cfg: dict[str, Any],
    ) -> str:
        """若启用自动声纹锚点提取且该说话角色尚无参考音色，从首个干净 H3 说话片截出 3~4.5s WAV 回写角色库。"""
        if not st_cfg.get("auto_voice_anchor", True):
            return ""
        src_low = (source or "").lower()
        if not any(k in src_low for k in ("h3", "gemini_omni", "omni", "volc_ark_audio")):
            return ""
        dial = (shot.get("dialogue") or "").strip()
        if not dial:
            return ""
        spk_name, line = engines._split_dialogue_speaker(dial)
        if not line:
            return ""
        if not spk_name and len(shot.get("cast") or []) == 1:
            spk_name = str(shot["cast"][0]).strip()
        c_info = chars.get(spk_name)
        if not c_info or c_info.get("voice_ref_path"):
            return ""
        try:
            from filmkit import video as vid
            ffmpeg = vid.find_ffmpeg(None)
            ffprobe = vid.find_ffprobe(ffmpeg)
            rel = f"assets/{proj['slug']}/voices/auto_{make_slug(spk_name, c_info['id'])}_{c_info['id'][:6]}.wav"
            dst = (srv.root / rel).resolve()
            extracted = vid.extract_voice_anchor(ffmpeg, clip_abs, dst, ffprobe=ffprobe)
            if extracted:
                studio.update_character(c_info["id"], voice_ref_path=rel)
                c_info["voice_ref_path"] = rel
                return rel
        except Exception:
            pass
        return ""

    @router.post("/shots/{sid}/animate")
    def animate_shot(sid: str):
        """单镜转动态视频: 支持 ComfyUI MiniMax-H3 / Google Gemini Omni 多图原照锁脸 (免首帧图直出) / 商业网关；仅剧情已确认时才叠加超分。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        dial = (shot.get("dialogue") or "").strip()
        spk_name, _ = engines._split_dialogue_speaker(dial)
        bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
        has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
        full_prompt = _append_continuity_hint(
            engines.compose_shot_prompt(
                proj.get("style", ""), shot.get("prompt", ""),
                shot.get("shot_scale", ""), shot.get("camera_angle", ""),
            ),
            studio,
            proj["id"],
        )
        st = studio.get_settings()
        scene_ref_abs, last_frame_abs = _resolve_shot_scene_and_last_frame(shot, proj)
        cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(shot, chars, spk_name)
        st_exec = _with_compute_channel(st)
        i2v_engine = _resolve_shot_engine_for(
            shot, proj, st_exec,
            has_cast_refs=bool(cast_ref_paths),
            has_dialogue=bool(dial),
        )
        st_exec["video_i2v_engine"] = i2v_engine

        active = shot.get("active_candidate")
        img_cand = active if (active and active.get("kind") == "image") else next(
            (c for c in reversed(shot.get("candidates") or []) if c.get("kind") == "image"), None
        )
        src_img: Path | None = (srv.root / img_cand["path"].lstrip("/")).resolve() if (img_cand and img_cand.get("path")) else None
        if not src_img or not src_img.is_file():
            if not (
                (i2v_engine == "gemini_omni" and (cast_ref_paths or scene_ref_abs))
                or engines.is_volc_ark_video_settings(st_exec)
            ):
                raise HTTPException(status_code=400, detail="请先为该分镜生成或上传一张静态首帧图（或在 Gemini Omni / 火山方舟模式下直接转动态），再执行转动态视频")
            src_img = None

        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_i2v_{uuid.uuid4().hex[:6]}.mp4"
        target = (srv.root / rel).resolve()
        spk_char = chars.get(spk_name)
        voice_ref_abs = (
            (srv.root / spk_char["voice_ref_path"].lstrip("/")).resolve()
            if (spk_char and spk_char.get("voice_ref_path")) else None
        )
        cast_set = set(shot.get("cast") or [])
        shot_char_loras = [
            c for c in chars.values()
            if c.get("lora_status") == "ready" and c.get("lora_path") and (not cast_set or c["name"] in cast_set)
        ]
        dur_val = float(shot.get("duration") or 5.0)
        t0 = time.time()
        try:
            _, source = engines.animate_shot_i2v(
                src_img, full_prompt, ep["aspect"], dur_val, st_exec, target,
                dialogue=dial,
                acting=shot.get("acting") or "",
                speaker_info=spk_char,
                other_cast=shot.get("cast") or [],
                sfx=shot.get("sfx") or "",
                voice_space=shot.get("voice_space") or "",
                preset=proj.get("preset") or "chinese_viral_skit",
                motion=shot.get("motion") or "",
                has_bgm=has_bgm,
                upscale=False,
                voice_ref_path=voice_ref_abs,
                ref_image_paths=cast_ref_paths,
                ref_image_labels=cast_ref_labels,
                scene_ref_path=scene_ref_abs,
                last_frame_path=last_frame_abs,
                shot_scale=shot.get("shot_scale") or "",
                character_loras=shot_char_loras,
            )
        except Exception as e:
            studio.record_usage(
                action="shot_i2v", engine=i2v_engine, target_id=sid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=str(e))
        est_cost = (
            round(0.072 * max(3.0, min(15.0, dur_val)), 3)
            if i2v_engine == "gemini_omni"
            else (0.08 if "volc_ark" in source else 0.15)
        )
        studio.record_usage(
            action="shot_i2v", engine=source.split(":")[0], model=source, target_id=sid,
            project_id=proj["id"], episode_id=ep["id"],
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=est_cost,
        )
        captured_vref = _maybe_capture_voice_anchor(shot, target, source, proj, chars, st)
        updated = studio.add_shot_candidate(sid, path=rel, kind="clip", source=source)
        return {
            "shot": updated,
            "source": source,
            "resolved_engine": i2v_engine,
            "url": f"/api/assets?path={rel}",
            "voice_anchor_captured": captured_vref,
        }

    @router.post("/episodes/{eid}/sync-audio-durations")
    async def sync_episode_audio_durations(eid: str):
        """以声定画: 为全集有对白的镜头批量合成配音、实测人声时长，自动把镜头时长调整为 (人声时长 + 0.5s 呼吸留白)，避免片尾声音硬切。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        shots = studio.list_shots(eid)
        st = studio.get_settings()

        from filmkit import video as vid
        ffmpeg = vid.find_ffmpeg(None)
        ffprobe = vid.find_ffprobe(ffmpeg)

        adjusted = []
        for s in shots:
            text = (s.get("dialogue") or "").strip()
            if not text:
                continue
            speaker = ""
            for sep in ("：", ":"):
                if sep in text:
                    speaker = text.split(sep, 1)[0].strip()
                    break
            c_info = chars.get(speaker) or {}
            voice = c_info.get("voice") or "zh-CN-YunxiNeural"
            rate = c_info.get("rate") or "+0%"
            pitch = c_info.get("pitch") or "+0Hz"
            voice_ref_abs = (
                (srv.root / c_info["voice_ref_path"].lstrip("/")).resolve()
                if c_info.get("voice_ref_path")
                else None
            )
            rel = f"assets/{proj['slug']}_{ep['slug']}/tts_{s['id']}_{uuid.uuid4().hex[:6]}.mp3"
            target = (srv.root / rel).resolve()
            try:
                await engines.synth_preview_tts(
                    text, voice, target, rate=rate, pitch=pitch, settings=st,
                    voice_ref_path=voice_ref_abs, voice_ref_text=c_info.get("voice_ref_text") or "",
                )
                audio_sec = float(await asyncio.to_thread(vid.probe_duration, target, ffmpeg, ffprobe))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"第 {s['sort_order']} 镜配音失败: {e}")
            # 开头 0.2s 缓冲 + 人声 + 尾部 0.45s 呼吸留白，至少 2.0s
            new_dur = max(2.0, round(audio_sec + 0.65, 1))
            studio.update_shot(s["id"], duration=new_dur, tts_preview_path=rel)
            adjusted.append({
                "shot_id": s["id"],
                "sort_order": s["sort_order"],
                "audio_sec": round(audio_sec, 2),
                "duration": new_dur,
            })
        return {"adjusted": adjusted, "shots": studio.list_shots(eid)}

    # ---------- Render & Export ----------
    @router.get("/episodes/{eid}/yaml")
    def get_episode_yaml(eid: str):
        try:
            cfg, yaml_text = studio.compile_episode_config(srv.root, eid)
            return {"title": cfg["title"], "yaml": yaml_text}
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    def _guard_qc_failed_shots(eid: str, action: str) -> None:
        """质检不合格不入片：当前选用的候选里有重抽后仍未通过质检的镜头时，拦截合成成片 / 批量超分。"""
        if normalize_qc_fail_policy(studio.get_settings().get("qc_fail_policy")) == "warn":
            return
        bad = qc_failed_shot_numbers(studio.list_shots(eid))
        if bad:
            nums = "、".join(str(n) for n in bad)
            raise HTTPException(
                status_code=400,
                detail=(
                    f"第 {nums} 镜当前选用的画面未通过质检（卡片上标红「质检未过」），已拦截{action}。"
                    "请重拍或换一个合格候选；确需使用可在「设置 → 质检不合格处理」改为「只提示」。"
                ),
            )

    @router.post("/episodes/{eid}/render", status_code=201)
    def render_episode(eid: str):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _guard_qc_failed_shots(eid, "合成成片")
        try:
            cfg, yaml_text = studio.compile_episode_config(srv.root, eid)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        cfg_dir = srv.root / "configs"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / f"{cfg['title']}.yaml").write_text(yaml_text, encoding="utf-8")

        st = studio.get_settings()
        needs_comfy = cfg.get("engine") != "external" or bool(cfg.get("upscale")) or bool(cfg.get("lip_sync"))
        compute_started = False
        if not needs_comfy:
            host = "local"
        else:
            c_state = srv.compute.get_status() if hasattr(srv, "compute") else {}
            if c_state.get("status") == "ready" and c_state.get("comfy_url"):
                host = c_state["comfy_url"]
            else:
                host = st.get("comfy_host") or "http://127.0.0.1:8188"
                if (
                    hasattr(srv, "compute")
                    and bool(st.get("compute_auto_start"))
                    and c_state.get("status") == "offline"
                    and (st.get("compute_provider") or "auto") != "manual"
                ):
                    try:
                        srv.compute.start()
                        compute_started = True
                    except Exception as exc:
                        srv.log(f"  ! 自动启动云算力失败: {exc}")
        proj_for_task = studio.get_project(ep["project_id"]) or {}
        task = srv.scheduler.submit(
            cfg["title"], yaml_text, host, f"films/{cfg['title']}", priority=0,
            tenant_id=str(proj_for_task.get("tenant_id") or "default"),
        )
        studio.update_episode(eid, last_task_id=task["id"])
        studio.record_usage(
            action="render_submit", engine=cfg.get("engine", "external"),
            model=cfg.get("subtitle_preset", "manga_gold"), target_id=task["id"],
            project_id=ep["project_id"], episode_id=eid,
            duration_ms=0, status="ok", est_cost_usd=0.0,
            detail=f"{cfg['title']} ({len(cfg.get('shots') or [])} shots)",
        )
        return {"task": srv.public_task(task), "yaml": yaml_text, "compute_started": compute_started}

    @router.get("/episodes/{eid}/video")
    def episode_video(eid: str):
        """直出该剧集最新落地母带 MP4（支持 HTTP 206 Range 拖动，兼容 CLI 与队列任务产物）。"""
        from fastapi.responses import FileResponse
        from filmkit.publish.packager import resolve_episode_video

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        slug_name = f"{proj['slug']}_{ep['slug']}"
        cand = (srv.root / "films" / slug_name / f"{slug_name}_final.mp4").resolve()
        if not cand.is_file():
            last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
            resolved = resolve_episode_video(srv.root, proj, ep, last_task)
            if not resolved:
                raise HTTPException(status_code=404, detail="该剧集尚未渲染出成片")
            cand = resolved
        return FileResponse(path=str(cand), media_type="video/mp4", filename=cand.name)

    @router.post("/films/register")
    def register_film(request: Request, body: RegisterFilmReq):
        """命令行脚本出片后统一走这一步登记成剧集，并在后台压在线观看版。"""
        from filmkit.serve.security import is_path_under
        from filmkit.serve.stream_copy import ensure_stream_copy

        rel = body.rel_path.lstrip("/")
        abs_path = (srv.root / rel).resolve()
        if not is_path_under(abs_path, (srv.root / "films").resolve()) or not abs_path.is_file():
            raise HTTPException(status_code=400, detail=f"成片不在 films/ 下或不存在: {rel}")
        if body.aspect not in ("vertical", "landscape"):
            raise HTTPException(status_code=400, detail="aspect 只能是 vertical 或 landscape")
        user = getattr(request.state, "user", None)
        u_tid = str(user.get("tenant_id") or "default") if isinstance(user, dict) else "default"
        u_uid = str(user.get("id") or "") if isinstance(user, dict) else ""
        res = studio.register_external_film(
            project_slug=make_slug(body.project_slug, "proj"), episode_slug=make_slug(body.episode_slug, "ep"),
            title=body.title, rel_path=rel, duration=body.duration, aspect=body.aspect,
            project_name=body.project_name, note=body.note,
            shots_meta=body.shots or None,
            characters_meta=body.characters or None,
            tenant_id=u_tid,
            owner_id=u_uid,
        )
        ensure_stream_copy(abs_path)
        return res

    @router.get("/episodes/{eid}/stream-video")
    def episode_stream_video(eid: str, check: bool = Query(False), redirect: bool = Query(False)):
        """在线观看版（短边 720、约 1.4 Mbps；若已同步至公网 CDN 则支持 302 边缘直出加速）。"""
        from fastapi.responses import FileResponse, RedirectResponse

        from filmkit.publish.packager import resolve_episode_video
        from filmkit.serve.stream_copy import ensure_stream_copy

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        slug = f"{proj['slug']}_{ep['slug']}"
        man_p = (srv.root / "films" / slug / "_cdn_manifest.json").resolve()
        if redirect and not check and man_p.is_file():
            try:
                man = _json.loads(man_p.read_text(encoding="utf-8"))
                mp4_u = str(man.get("mp4_url") or "").strip()
                if mp4_u:
                    return RedirectResponse(url=mp4_u, status_code=302)
            except Exception:
                pass
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        src = resolve_episode_video(srv.root, proj, ep, last_task)
        if not src:
            raise HTTPException(status_code=404, detail="该剧集尚未渲染出成片")
        ready = ensure_stream_copy(src)
        if check:
            # 播放页先问一次再定用哪个地址，避免同一个地址播到一半换成另一份文件
            return {
                "ready": bool(ready),
                "variant": ("original" if ready == src else "stream") if ready else "",
                "hls_url": f"/api/studio/episodes/{eid}/hls/master.m3u8",
                "cdn_synced": man_p.is_file(),
            }
        if not ready:
            raise HTTPException(status_code=404, detail="在线观看版生成中，先播原片")
        return FileResponse(path=str(ready), media_type="video/mp4", filename=ready.name)

    # ---------- Short-Drama Production Tools (首尾帧串联 / 单镜对口型 / 并发批量生图与批量 I2V) ----------
    def _load_persisted_batches(kind: str) -> dict[str, dict[str, Any]]:
        prefix = f"{kind}:"
        raw = studio.list_batch_jobs(kind)
        out: dict[str, dict[str, Any]] = {}
        for sk, val in raw.items():
            key = sk[len(prefix):] if sk.startswith(prefix) else sk
            out[key] = val
        return out

    batch_guards = {}

    def _begin_batch(kind, key, state):
        scope = f"{kind}:{key}"
        guard = studio.lock_batch(scope)
        if guard is None:
            raise HTTPException(status_code=409, detail="其他演播台实例正在处理该批次")
        batch_guards[scope] = guard
        try:
            _persist_batch(kind, key, state)
        except BaseException:
            g = batch_guards.pop(scope, None)
            if g:
                g.close()
            raise

    def _persist_batch(kind: str, key: str, st_obj: dict[str, Any]) -> None:
        scope = f"{kind}:{key}"
        try:
            studio.save_batch_job(scope, kind, st_obj)
        except Exception as exc:
            srv.log(f"批量进度保存失败 {scope}: {exc}")
        finally:
            if not st_obj.get("running"):
                guard = batch_guards.pop(scope, None)
                if guard:
                    guard.close()

    def _fail_batch_startup(kind: str, key: str, state: dict[str, Any], exc: BaseException) -> None:
        """拿锁后、后台线程启动前发生异常时，立刻回落 running=False 并释放文件锁，防止永久 409 死锁。"""
        with batch_lock:
            if state.get("running"):
                state["running"] = False
                state["updated_at"] = time.time()
                errs = list(state.get("errors") or [])
                errs.append(f"启动失败: {str(exc)[:120]}")
                state["errors"] = errs[-50:]
                _persist_batch(kind, key, state)

    def _start_batch_thread(
        kind: str,
        key: str,
        state: dict[str, Any],
        fn_name: str,
        body: Any,
        target: Any,
    ) -> None:
        try:
            _track_resume(state, fn_name, body)
            threading.Thread(target=target, daemon=True).start()
        except BaseException as exc:
            _fail_batch_startup(kind, key, state, exc)
            raise

    batch_jobs: dict[str, dict[str, Any]] = _load_persisted_batches("episode")
    batch_lock = threading.Lock()
    resume_file = srv.root / ".filmkit_serve" / "batch_resume.json"

    def _track_resume(state: dict[str, Any], fn_name: str, body: Any) -> None:
        """记下怎么重新发起这个批量：filmkit 更新重启后自动续跑（已完成的分镜会被跳过）。"""
        state["resume"] = {"fn": fn_name, "body": body.model_dump() if body is not None else {}}

    def _extract_prev_frame_for_shot(shot: dict[str, Any], ep: dict[str, Any], proj: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import shutil
        from filmkit import video as vid

        all_shots = studio.list_shots(ep["id"])
        idx = next((i for i, s in enumerate(all_shots) if s["id"] == shot["id"]), -1)
        if idx <= 0:
            raise HTTPException(status_code=400, detail="第 1 镜没有上一镜，无法提取上一镜尾帧")
        prev_shot = all_shots[idx - 1]
        prev_cand = prev_shot.get("active_candidate")
        if not prev_cand or not prev_cand.get("path"):
            raise HTTPException(status_code=400, detail=f"第 {prev_shot['sort_order']} 镜尚无素材，请先生成上一镜")
        src = (srv.root / prev_cand["path"].lstrip("/")).resolve()
        if not src.is_file():
            raise HTTPException(status_code=404, detail="上一镜素材文件不存在")

        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_linkprev_{uuid.uuid4().hex[:6]}.jpg"
        dst = (srv.root / rel).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        if prev_cand.get("kind") == "clip":
            ffmpeg = vid.find_ffmpeg(None)
            vid.extract_last_frame(ffmpeg, src, dst)
        else:
            shutil.copyfile(src, dst)
        updated = studio.add_shot_candidate(shot["id"], path=rel, kind="image", source="prev_last_frame")
        return updated, rel

    @router.post("/shots/{sid}/use-prev-last-frame")
    def use_prev_last_frame(sid: str):
        """提取上一镜（视频尾帧或静帧）作为本镜首帧候选，确保相邻镜头人物站位、光影与服装连续。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        updated, rel = _extract_prev_frame_for_shot(shot, ep, proj)
        return {"shot": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/shots/{sid}/lipsync")
    async def lipsync_shot(sid: str):
        """单镜音画对口型 (InfiniteTalk V2V): 自动合成该镜情感配音并驱动近景嘴型动作。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        text = (shot.get("dialogue") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="该分镜没有台词，无法执行对口型")
        active = shot.get("active_candidate")
        if not active or not active.get("path"):
            raise HTTPException(status_code=400, detail="该分镜尚未生成画面，请先生成画面再执行对口型")

        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        st = studio.get_settings()
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        speaker = ""
        for sep in ("：", ":"):
            if sep in text:
                speaker = text.split(sep, 1)[0].strip()
                break
        c_info = chars.get(speaker) or {}
        voice = c_info.get("voice") or "zh-CN-YunxiNeural"
        rate = c_info.get("rate") or "+0%"
        pitch = c_info.get("pitch") or "+0Hz"
        voice_ref_abs = (
            (srv.root / c_info["voice_ref_path"].lstrip("/")).resolve()
            if c_info.get("voice_ref_path") else None
        )

        # 复用已有试听音频或现合成一条配音
        audio_rel = (shot.get("tts_preview_path") or "").strip()
        audio_abs = (srv.root / audio_rel.lstrip("/")).resolve() if audio_rel else None
        if not audio_abs or not audio_abs.is_file():
            audio_rel = f"assets/{proj['slug']}_{ep['slug']}/tts_{sid}_{uuid.uuid4().hex[:6]}.mp3"
            audio_abs = (srv.root / audio_rel).resolve()
            await engines.synth_preview_tts(
                text, voice, audio_abs, rate=rate, pitch=pitch, settings=st,
                voice_ref_path=voice_ref_abs, voice_ref_text=c_info.get("voice_ref_text") or "",
                emotion=shot.get("acting") or "",
            )
            studio.update_shot(sid, tts_preview_path=audio_rel)

        src_media = (srv.root / active["path"].lstrip("/")).resolve()
        out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_lipsync_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / out_rel).resolve()
        t0 = time.time()
        try:
            _, source = await __import__("asyncio").to_thread(
                engines.lipsync_shot_video,
                src_media,
                audio_abs,
                ep["aspect"],
                st,
                out_abs,
                is_image=(active.get("kind") != "clip"),
                seed=1000 + int(shot.get("sort_order") or 1),
                speaker=speaker,
                speaker_look=(c_info.get("look") or "").strip(),
            )
        except Exception as e:
            studio.record_usage(
                action="shot_lipsync", engine="infinitetalk", target_id=sid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=str(e))

        studio.record_usage(
            action="shot_lipsync", engine="infinitetalk", model=source, target_id=sid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.12,
        )
        updated = studio.add_shot_candidate(sid, path=out_rel, kind="clip", source=source)
        return {"shot": updated, "source": source, "url": f"/api/assets?path={out_rel}"}

    @router.get("/episodes/{eid}/batch-status")
    def get_batch_status(eid: str):
        with batch_lock:
            st = dict(studio.get_batch_job(f"episode:{eid}") or {"running": False, "mode": "", "total": 0, "done": 0, "succeeded": 0, "failed": 0, "errors": []})
        return {"batch": st}

    @router.post("/episodes/{eid}/batch-generate")
    def batch_generate_episode(eid: str, body: BatchGenerateReq):
        """后台并发批量为全集缺失画面的分镜生成首帧剧照，不阻塞页面。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            shots = studio.list_shots(eid)
            targets = [s for s in shots if body.force or not s.get("active_candidate")]
            state = {
                "running": True,
                "mode": "generate",
                "total": len(targets),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not targets:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": batch_jobs[eid]}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
            st_cfg = studio.get_settings()
            workers = max(1, min(4, int(body.max_workers or 3)))
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _gen_one(s: dict[str, Any]):
            scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(s, proj)
            ref_paths: list[Path] = []
            if scene_ref_abs:
                ref_paths.append(scene_ref_abs)
            for name in (s.get("cast") or []):
                if name in chars and chars[name].get("reference_path"):
                    rp = (srv.root / chars[name]["reference_path"]).resolve()
                    if rp.is_file() and rp not in ref_paths:
                        ref_paths.append(rp)
            full_prompt = engines.compose_shot_prompt(
                proj.get("style", ""), s.get("prompt", ""),
                s.get("shot_scale", ""), s.get("camera_angle", ""),
            )
            if not full_prompt:
                raise RuntimeError(f"第 {s['sort_order']} 镜缺少提示词 Prompt")
            rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{s['sort_order']:02d}_batch_{uuid.uuid4().hex[:6]}.png"
            target = (srv.root / rel).resolve()
            _, source = engines.generate_image_asset(full_prompt, ep["aspect"], ref_paths, st_cfg, target)
            studio.add_shot_candidate(s["id"], path=rel, kind="image", source=source)

        def _runner():
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = {pool.submit(_gen_one, s): s for s in targets}
                    for fut in as_completed(futs):
                        s = futs[fut]
                        with batch_lock:
                            state["done"] += 1
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            fut.result()
                            with batch_lock:
                                state["succeeded"] += 1
                                _persist_batch("episode", eid, state)
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                _persist_batch("episode", eid, state)
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_generate_episode", body, _runner)
        return {"batch": dict(state)}

    @router.post("/episodes/{eid}/batch-animate")
    def batch_animate_episode(eid: str, body: BatchAnimateReq):
        """后台批量将全集分镜转为动态视频 (I2V)：商业网关支持并发加速；开启首尾帧衔接或单卡 ComfyUI 时自动顺序抽尾帧串联。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            shots = studio.list_shots(eid)
            targets = [
                s for s in shots
                if body.force or not (s.get("active_candidate") and s["active_candidate"].get("kind") == "clip")
            ]
            state = {
                "running": True,
                "mode": "animate",
                "total": len(targets),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not targets:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": batch_jobs[eid]}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
            bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
            has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
            st_cfg = studio.get_settings()
            i2v_engine = (st_cfg.get("video_i2v_engine") or "comfy_h3").strip()
            comfy_ready_cache: list[bool | None] = [None]
            resolved_engines: dict[str, str] = {}
            for _s in targets:
                _dial = (_s.get("dialogue") or "").strip()
                _spk, _ = engines._split_dialogue_speaker(_dial)
                _crefs, _ = _resolve_shot_cast_refs(_s, chars, _spk)
                resolved_engines[_s["id"]] = _resolve_shot_engine_for(
                    _s, proj, st_cfg,
                    has_cast_refs=bool(_crefs),
                    has_dialogue=bool(_dial),
                    comfy_ready_cache=comfy_ready_cache,
                )
            all_cloud = bool(targets) and all(e in ("openai_compat", "gemini_omni") for e in resolved_engines.values())
            any_cloud = any(e in ("openai_compat", "gemini_omni") for e in resolved_engines.values())
            any_comfy = any(e in ("comfy_h3", "comfy_wan22") for e in resolved_engines.values())
            is_cloud_api = all_cloud
            # Gemini Omni / 火山方舟等云端 API 仅在存在显式 link_prev 时才串行衔接上一镜尾帧，否则启用并发提速
            has_explicit_link = any(bool(s.get("link_prev")) for s in targets)
            use_chain = (
                (has_explicit_link and (st_cfg.get("gemini_omni_task") or "auto") == "image_to_video")
                if all(e == "gemini_omni" for e in resolved_engines.values())
                else (bool(body.chain_frames) and has_explicit_link)
            )
            comfy_workers = _resolve_h3_worker_hosts(st_cfg) if any_comfy else []
            use_dual_comfy_h3 = any_comfy and (not any_cloud) and (not use_chain) and len(comfy_workers) >= 2
            use_mixed_parallel = any_comfy and any_cloud and (not use_chain)
            omni_conc = max(1, min(4, int(st_cfg.get("gemini_omni_concurrency") or body.max_workers or 3)))
            cloud_workers = omni_conc if any(e == "gemini_omni" for e in resolved_engines.values()) else max(1, min(3, int(body.max_workers or 3)))
            workers = (
                len(comfy_workers)
                if use_dual_comfy_h3
                else (1 if (use_chain or not is_cloud_api) else cloud_workers)
            )
            use_cloud_multishot = (
                bool(targets)
                and all(e == "openai_compat" for e in resolved_engines.values())
                and bool(st_cfg.get("multi_shot_enabled", True))
                and len(targets) >= 2
            )
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _anim_one(s: dict[str, Any], host_override: str | None = None) -> tuple[str, Path, str]:
            fresh = studio.get_shot(s["id"]) or s
            if (use_chain and body.chain_frames and fresh.get("link_prev")) and fresh["sort_order"] > 1:
                try:
                    fresh, _ = _extract_prev_frame_for_shot(fresh, ep, proj)
                except Exception:
                    pass
            dial = (fresh.get("dialogue") or "").strip()
            spk_name, _ = engines._split_dialogue_speaker(dial)
            spk_char = chars.get(spk_name)
            voice_ref_abs = (
                (srv.root / spk_char["voice_ref_path"].lstrip("/")).resolve()
                if (spk_char and spk_char.get("voice_ref_path")) else None
            )
            scene_ref_abs, last_frame_abs = _resolve_shot_scene_and_last_frame(fresh, proj)
            cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(fresh, chars, spk_name)
            active = fresh.get("active_candidate")
            img_cand = active if (active and active.get("kind") == "image") else next(
                (c for c in reversed(fresh.get("candidates") or []) if c.get("kind") == "image"), None
            )
            st_exec = _with_compute_channel(st_cfg)
            shot_eng = _resolve_shot_engine_for(
                fresh, proj, st_exec,
                has_cast_refs=bool(cast_ref_paths),
                has_dialogue=bool(dial),
                host_override=host_override,
                comfy_ready_cache=comfy_ready_cache,
            )
            st_exec["video_i2v_engine"] = shot_eng
            src_img: Path | None = (srv.root / img_cand["path"].lstrip("/")).resolve() if (img_cand and img_cand.get("path")) else None
            if not src_img or not src_img.is_file():
                if not (
                    (shot_eng == "gemini_omni" and (cast_ref_paths or scene_ref_abs))
                    or engines.is_volc_ark_video_settings(st_exec)
                ):
                    raise RuntimeError(f"第 {fresh['sort_order']} 镜缺少静态首帧图，请先批量生图（或在 Gemini Omni / 火山方舟模式下直接转动态）")
                src_img = None
            full_prompt = _append_continuity_hint(
                engines.compose_shot_prompt(
                    proj.get("style", ""), fresh.get("prompt", ""),
                    fresh.get("shot_scale", ""), fresh.get("camera_angle", ""),
                ),
                studio,
                proj["id"],
            )
            out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{fresh['sort_order']:02d}_bi2v_{uuid.uuid4().hex[:6]}.mp4"
            out_abs = (srv.root / out_rel).resolve()
            # 阶段一严格只出原分辨率原生音画（不逐镜切换 SeedVR2）；若已确认剧情则阶段二集中多路并发超分
            t_shot = time.time()
            dur_s = float(fresh.get("duration") or 4.0)
            _, source = engines.animate_shot_i2v(
                src_img, full_prompt, ep["aspect"], dur_s, st_exec, out_abs,
                dialogue=dial,
                acting=fresh.get("acting") or "",
                speaker_info=spk_char,
                other_cast=fresh.get("cast") or [],
                sfx=fresh.get("sfx") or "",
                voice_space=fresh.get("voice_space") or "",
                preset=proj.get("preset") or "chinese_viral_skit",
                motion=fresh.get("motion") or "",
                has_bgm=has_bgm,
                upscale=False,
                voice_ref_path=voice_ref_abs,
                ref_image_paths=cast_ref_paths,
                ref_image_labels=cast_ref_labels,
                scene_ref_path=scene_ref_abs,
                last_frame_path=last_frame_abs,
                comfy_host=host_override,
                shot_scale=fresh.get("shot_scale") or "",
            )
            _maybe_capture_voice_anchor(fresh, out_abs, source, proj, chars, st_cfg)
            studio.add_shot_candidate(fresh["id"], path=out_rel, kind="clip", source=source)
            est_c = round(0.072 * max(3.0, min(15.0, dur_s)), 3) if shot_eng == "gemini_omni" else (0.08 if "volc_ark" in source else 0.12)
            studio.record_usage(
                action="shot_i2v", engine=source.split(":")[0], model=source, target_id=fresh["id"],
                project_id=proj["id"], episode_id=eid,
                duration_ms=int((time.time() - t_shot) * 1000), status="ok", est_cost_usd=est_c,
                detail=f"batch #{fresh['sort_order']}",
            )
            return fresh["id"], out_abs, source

        def _anim_multishot_group(group: list[dict[str, Any]]) -> list[tuple[dict[str, Any], Path, str]]:
            """将同场景多镜打包交给 Seedance 2.0/2.5 或 Kling 3.0 一次生成连续视频，再自动按时长比例切分回写各分镜。"""
            from filmkit import video as vid

            first = studio.get_shot(group[0]["id"]) or group[0]
            scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(first, proj)
            cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(first, chars, "")
            active = first.get("active_candidate")
            img_cand = active if (active and active.get("kind") == "image") else next(
                (c for c in reversed(first.get("candidates") or []) if c.get("kind") == "image"), None
            )
            src_img: Path | None = (
                (srv.root / img_cand["path"].lstrip("/")).resolve()
                if (img_cand and img_cand.get("path")) else None
            )
            if src_img and not src_img.is_file():
                src_img = None
            seg_payloads = []
            for seg in group:
                fr = studio.get_shot(seg["id"]) or seg
                seg_payloads.append({
                    "duration": float(fr.get("duration") or 4.0),
                    "prompt": engines.compose_shot_prompt(
                        proj.get("style", ""), fr.get("prompt", ""),
                        fr.get("shot_scale", ""), fr.get("camera_angle", ""),
                    ),
                    "dialogue": (fr.get("dialogue") or "").strip(),
                    "acting": fr.get("acting") or "",
                    "sfx": fr.get("sfx") or "",
                    "motion": fr.get("motion") or "",
                    "shot_scale": fr.get("shot_scale") or "",
                    "camera_angle": fr.get("camera_angle") or "",
                    "cast": fr.get("cast") or [],
                })
            total_dur = sum(x["duration"] for x in seg_payloads)
            ms_rel = f"assets/{proj['slug']}_{ep['slug']}/ms_{first['sort_order']:02d}_{len(group)}_{uuid.uuid4().hex[:6]}.mp4"
            ms_abs = (srv.root / ms_rel).resolve()
            st_exec = _with_compute_channel(st_cfg)
            t_ms = time.time()
            _, source = engines.animate_shot_i2v(
                src_img, seg_payloads[0]["prompt"], ep["aspect"], total_dur, st_exec, ms_abs,
                preset=proj.get("preset") or "chinese_viral_skit",
                has_bgm=has_bgm,
                upscale=False,
                ref_image_paths=cast_ref_paths,
                ref_image_labels=cast_ref_labels,
                scene_ref_path=scene_ref_abs,
                multi_shot_segments=seg_payloads,
                shot_scale=first.get("shot_scale") or "",
            )
            ff = vid.find_ffmpeg(None)
            fp = vid.find_ffprobe(ff)
            slice_rels = [
                f"assets/{proj['slug']}_{ep['slug']}/shot_{seg['sort_order']:02d}_ms_{uuid.uuid4().hex[:6]}.mp4"
                for seg in group
            ]
            slice_abs = [(srv.root / r).resolve() for r in slice_rels]
            try:
                vid.split_multishot_clip(
                    ff, ms_abs, [x["duration"] for x in seg_payloads], slice_abs, ffprobe=fp,
                )
            finally:
                ms_abs.unlink(missing_ok=True)
            results: list[tuple[dict[str, Any], Path, str]] = []
            src_tagged = f"{source}+ms{len(group)}"
            per_ms_ms = int(((time.time() - t_ms) * 1000) / max(1, len(group)))
            for seg, rel_p, abs_p in zip(group, slice_rels, slice_abs):
                studio.add_shot_candidate(seg["id"], path=rel_p, kind="clip", source=src_tagged)
                studio.record_usage(
                    action="shot_i2v", engine=source.split(":")[0], model=src_tagged, target_id=seg["id"],
                    project_id=proj["id"], episode_id=eid,
                    duration_ms=per_ms_ms, status="ok", est_cost_usd=0.06,
                    detail=f"multishot #{seg['sort_order']}",
                )
                results.append((seg, abs_p, src_tagged))
            return results

        def _runner():
            try:
                if use_cloud_multishot:
                    from filmkit.serve.engine_adapters.volc_ark import group_shots_for_multishot

                    m_low = str(st_cfg.get("video_api_model") or "").strip().lower()
                    ms_max_dur = 30.0 if ("2-5" in m_low or "2.5" in m_low) else 15.0
                    ms_max_cuts = 6 if "kling" in m_low else 4
                    groups = group_shots_for_multishot(targets, max_duration=ms_max_dur, max_cuts=ms_max_cuts)
                    for grp in groups:
                        if len(grp) >= 2:
                            with batch_lock:
                                state["current_shot"] = grp[0]["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                grp_out = _anim_multishot_group(grp)
                                with batch_lock:
                                    state["succeeded"] += len(grp_out)
                                    state["done"] += len(grp_out)
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                                continue
                            except Exception:
                                # 多镜打包偶发受网关限制时无缝降级逐镜单出，绝不阻塞全集渲染
                                pass
                        for s in grp:
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s)
                                with batch_lock:
                                    state["succeeded"] += 1
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                            finally:
                                with batch_lock:
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                elif use_mixed_parallel:
                    # 混排模式：云端镜头并发池与本地 ComfyUI (H3 / Wan 2.2) 队列同时并行，互不阻塞
                    cloud_targets = [s for s in targets if resolved_engines.get(s["id"]) not in ("comfy_h3", "comfy_wan22")]
                    comfy_targets = [s for s in targets if resolved_engines.get(s["id"]) in ("comfy_h3", "comfy_wan22")]
                    with batch_lock:
                        state["workers"] = min(len(cloud_targets), cloud_workers) + max(1, len(comfy_workers))

                    def _run_cloud_one(s: dict[str, Any]):
                        try:
                            _anim_one(s)
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)

                    def _run_comfy_seq():
                        host_use = comfy_workers[0] if comfy_workers else None
                        for s in comfy_targets:
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s, host_override=host_use)
                                with batch_lock:
                                    state["succeeded"] += 1
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                            finally:
                                with batch_lock:
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)

                    with ThreadPoolExecutor(max_workers=max(1, cloud_workers) + 1) as mix_pool:
                        futs = [mix_pool.submit(_run_cloud_one, s) for s in cloud_targets]
                        if comfy_targets:
                            futs.append(mix_pool.submit(_run_comfy_seq))
                        for fut in as_completed(futs):
                            fut.result()
                elif use_dual_comfy_h3:
                    # 提速档 A：同集非首尾帧串联场景下，把分镜分发到多路 ComfyUI Worker（8188 + 8189）并发跑 H3，OOM 时 W2 自动退回 W1
                    import queue as _q
                    active_hosts = comfy_workers[:max(1, len(targets))]
                    with batch_lock:
                        state["workers"] = len(active_hosts)
                    shot_q: _q.Queue[dict[str, Any]] = _q.Queue()
                    for s in targets:
                        shot_q.put(s)
                    w2_disabled = threading.Event()
                    h3_done_ev = threading.Event()
                    aux_inflight = {"count": 0}
                    aux_cond = threading.Condition()

                    def _h3_worker(wi: int, host_url: str):
                        if wi > 0:
                            h3_done_ev.wait(timeout=6.0)
                        while True:
                            if wi > 0 and w2_disabled.is_set():
                                return
                            try:
                                s = shot_q.get_nowait()
                            except _q.Empty:
                                if wi == 0:
                                    # 等待仍在运行的副 worker 结束或 OOM 放回任务，杜绝回退丢镜竞态
                                    with aux_cond:
                                        if aux_inflight["count"] > 0:
                                            aux_cond.wait(timeout=1.0)
                                            continue
                                h3_done_ev.set()
                                return
                            if wi > 0:
                                with aux_cond:
                                    aux_inflight["count"] += 1
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s, host_override=host_url)
                                with batch_lock:
                                    state["succeeded"] += 1
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                            except Exception as e:
                                if wi > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                                    w2_disabled.set()
                                    shot_q.put(s)
                                    return
                                with batch_lock:
                                    state["failed"] += 1
                                    state["done"] += 1
                                    if len(state["errors"]) < 100:
                                        state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                            finally:
                                if wi > 0:
                                    with aux_cond:
                                        aux_inflight["count"] = max(0, aux_inflight["count"] - 1)
                                        aux_cond.notify_all()

                    with ThreadPoolExecutor(max_workers=len(active_hosts)) as pool:
                        futs = [pool.submit(_h3_worker, wi, h) for wi, h in enumerate(active_hosts)]
                        for fut in as_completed(futs):
                            fut.result()
                elif workers == 1:
                    for s in targets:
                        with batch_lock:
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            _anim_one(s)
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = {pool.submit(_anim_one, s): s for s in targets}
                        for fut in as_completed(futs):
                            s = futs[fut]
                            with batch_lock:
                                state["done"] += 1
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                fut.result()
                                with batch_lock:
                                    state["succeeded"] += 1
                                    _persist_batch("episode", eid, state)
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                    _persist_batch("episode", eid, state)

            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_animate_episode", body, _runner)
        return {"batch": dict(state)}

    project_batch_jobs: dict[str, dict[str, Any]] = _load_persisted_batches("project")

    @router.get("/projects/{pid}/batch-animate-status")
    def get_project_batch_animate_status(pid: str):
        with batch_lock:
            st = dict(studio.get_batch_job(f"project:{pid}") or {
                "running": False, "mode": "", "workers": 1,
                "total_episodes": 0, "done_episodes": 0,
                "total_shots": 0, "done_shots": 0,
                "succeeded": 0, "failed": 0, "errors": [],
            })
        return {"batch": st}

    @router.post("/projects/{pid}/batch-animate-episodes")
    def batch_animate_project_episodes(pid: str, body: ProjectBatchAnimateReq | None = None):
        """提速档 A：跨集双路并发 H3（大显存 G4 96GB / A100 80GB 将不同剧集分配到 W1(8188) + W2(8189) 同时跑，每集内保持首尾帧衔接与声纹锁，OOM 自动退回单路）。"""
        import queue as _q
        from concurrent.futures import ThreadPoolExecutor, as_completed

        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        all_eps = studio.list_episodes(pid)
        wanted = set(body.episode_ids) if (body and body.episode_ids) else set()
        target_eps = [e for e in all_eps if (not wanted or e["id"] in wanted)]
        if not target_eps:
            raise HTTPException(status_code=400, detail="没有可执行的剧集")

        force = bool(body and body.force)
        chain_frames = bool(body and body.chain_frames)
        st_cfg = studio.get_settings()
        i2v_engine = (st_cfg.get("video_i2v_engine") or "comfy_h3").strip()
        chars_init = {c["name"]: c for c in studio.list_characters(proj["id"])}
        comfy_ready_cache: list[bool | None] = [None]

        ep_plans: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        total_shots = 0
        planned_engines: list[str] = []
        for ep in target_eps:
            shots = studio.list_shots(ep["id"])
            todo = [
                s for s in shots
                if force or not (s.get("active_candidate") and s["active_candidate"].get("kind") == "clip")
            ]
            if todo:
                ep_plans.append((ep, todo))
                total_shots += len(todo)
                for _s in todo:
                    _d = (_s.get("dialogue") or "").strip()
                    _sp, _ = engines._split_dialogue_speaker(_d)
                    _cr, _ = _resolve_shot_cast_refs(_s, chars_init, _sp)
                    planned_engines.append(_resolve_shot_engine_for(
                        _s, proj, st_cfg,
                        has_cast_refs=bool(_cr),
                        has_dialogue=bool(_d),
                        comfy_ready_cache=comfy_ready_cache,
                    ))

        all_cloud = bool(planned_engines) and all(e in ("openai_compat", "gemini_omni") for e in planned_engines)
        is_cloud_api = all_cloud or i2v_engine in ("openai_compat", "gemini_omni")
        omni_conc = max(1, min(4, int(st_cfg.get("gemini_omni_concurrency") or 3)))
        worker_hosts = (
            [""] * (omni_conc if (i2v_engine == "gemini_omni" or any(e == "gemini_omni" for e in planned_engines)) else 2)
            if is_cloud_api
            else _resolve_h3_worker_hosts(st_cfg)
        )
        if not worker_hosts and ep_plans:
            raise HTTPException(status_code=400, detail="尚未配置或启动 ComfyUI 云算力")
        active_hosts = (worker_hosts or [""])[:max(1, len(target_eps))]

        with batch_lock:
            cur = studio.get_batch_job(f"project:{pid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该项目已有跨集批量任务正在运行")
            state: dict[str, Any] = {
                "running": bool(ep_plans),
                "mode": "project_animate",
                "workers": len(active_hosts),
                "total_episodes": len(ep_plans),
                "done_episodes": 0,
                "total_shots": total_shots,
                "done_shots": 0,
                "succeeded": 0,
                "failed": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("project", pid, state)
            project_batch_jobs[pid] = state

        if not ep_plans:
            return {"batch": dict(state)}

        try:
            ep_q: _q.Queue[tuple[dict[str, Any], list[dict[str, Any]]]] = _q.Queue()
            for plan in ep_plans:
                ep_q.put(plan)
            w2_disabled = threading.Event()
            ep_done_ev = threading.Event()
            chars_lock = threading.Lock()
        except BaseException as exc:
            _fail_batch_startup("project", pid, state, exc)
            raise

        def _ep_worker(wi: int, host_url: str):
            if wi > 0:
                ep_done_ev.wait(timeout=6.0)
            while True:
                if wi > 0 and w2_disabled.is_set():
                    return
                try:
                    ep, todo = ep_q.get_nowait()
                except _q.Empty:
                    ep_done_ev.set()
                    return
                bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
                has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
                remaining = list(todo)
                for idx_pos, s in enumerate(remaining):
                    if wi > 0 and w2_disabled.is_set():
                        ep_q.put((ep, remaining[idx_pos:]))
                        return
                    try:
                        fresh = studio.get_shot(s["id"]) or s
                        if (chain_frames and fresh.get("link_prev")) and fresh["sort_order"] > 1:
                            try:
                                fresh, _ = _extract_prev_frame_for_shot(fresh, ep, proj)
                            except Exception:
                                pass
                        dial = (fresh.get("dialogue") or "").strip()
                        spk_name, _ = engines._split_dialogue_speaker(dial)
                        with chars_lock:
                            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
                            spk_char = chars.get(spk_name)
                        voice_ref_abs = (
                            (srv.root / spk_char["voice_ref_path"].lstrip("/")).resolve()
                            if (spk_char and spk_char.get("voice_ref_path")) else None
                        )
                        scene_ref_abs, last_frame_abs = _resolve_shot_scene_and_last_frame(fresh, proj)
                        cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(fresh, chars, spk_name)
                        active = fresh.get("active_candidate")
                        img_cand = active if (active and active.get("kind") == "image") else next(
                            (c for c in reversed(fresh.get("candidates") or []) if c.get("kind") == "image"), None
                        )
                        st_exec = _with_compute_channel(st_cfg)
                        shot_eng = _resolve_shot_engine_for(
                            fresh, proj, st_exec,
                            has_cast_refs=bool(cast_ref_paths),
                            has_dialogue=bool(dial),
                            host_override=host_url or None,
                            comfy_ready_cache=comfy_ready_cache,
                        )
                        st_exec["video_i2v_engine"] = shot_eng
                        src_img: Path | None = (srv.root / img_cand["path"].lstrip("/")).resolve() if (img_cand and img_cand.get("path")) else None
                        if not src_img or not src_img.is_file():
                            if not (
                                (shot_eng == "gemini_omni" and (cast_ref_paths or scene_ref_abs))
                                or engines.is_volc_ark_video_settings(st_exec)
                            ):
                                raise RuntimeError(f"{ep['slug']} #{fresh['sort_order']} 缺少静态首帧图")
                            src_img = None
                        full_prompt = _append_continuity_hint(
                            engines.compose_shot_prompt(
                                proj.get("style", ""), fresh.get("prompt", ""),
                                fresh.get("shot_scale", ""), fresh.get("camera_angle", ""),
                            ),
                            studio,
                            proj["id"],
                        )
                        out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{fresh['sort_order']:02d}_bi2v_{uuid.uuid4().hex[:6]}.mp4"
                        out_abs = (srv.root / out_rel).resolve()
                        t_ps = time.time()
                        dur_ps = float(fresh.get("duration") or 4.0)
                        _, source = engines.animate_shot_i2v(
                            src_img, full_prompt, ep["aspect"], dur_ps, st_exec, out_abs,
                            dialogue=dial,
                            acting=fresh.get("acting") or "",
                            speaker_info=spk_char,
                            other_cast=fresh.get("cast") or [],
                            sfx=fresh.get("sfx") or "",
                            voice_space=fresh.get("voice_space") or "",
                            preset=proj.get("preset") or "chinese_viral_skit",
                            motion=fresh.get("motion") or "",
                            has_bgm=has_bgm,
                            upscale=False,
                            voice_ref_path=voice_ref_abs,
                            ref_image_paths=cast_ref_paths,
                            ref_image_labels=cast_ref_labels,
                            scene_ref_path=scene_ref_abs,
                            last_frame_path=last_frame_abs,
                            comfy_host=host_url or None,
                            shot_scale=fresh.get("shot_scale") or "",
                        )
                        with chars_lock:
                            chars_latest = {c["name"]: c for c in studio.list_characters(proj["id"])}
                            _maybe_capture_voice_anchor(fresh, out_abs, source, proj, chars_latest, st_cfg)
                        studio.add_shot_candidate(fresh["id"], path=out_rel, kind="clip", source=source)
                        est_pc = round(0.072 * max(3.0, min(15.0, dur_ps)), 3) if shot_eng == "gemini_omni" else (0.08 if "volc_ark" in source else 0.12)
                        studio.record_usage(
                            action="shot_i2v", engine=source.split(":")[0], model=source, target_id=fresh["id"],
                            project_id=proj["id"], episode_id=ep["id"],
                            duration_ms=int((time.time() - t_ps) * 1000), status="ok", est_cost_usd=est_pc,
                            detail=f"project_batch {ep['slug']} #{fresh['sort_order']}",
                        )
                        with batch_lock:
                            state["succeeded"] += 1
                            state["done_shots"] += 1
                            state["updated_at"] = time.time()
                            _persist_batch("project", pid, state)
                    except Exception as e:
                        if wi > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                            w2_disabled.set()
                            ep_q.put((ep, remaining[idx_pos:]))
                            return
                        with batch_lock:
                            state["failed"] += 1
                            state["done_shots"] += 1
                            state["errors"].append(f"{ep['slug']} #{s['sort_order']}: {str(e)[:100]}")
                            state["updated_at"] = time.time()
                            _persist_batch("project", pid, state)
                with batch_lock:
                    state["done_episodes"] += 1
                    state["updated_at"] = time.time()
                    _persist_batch("project", pid, state)

        def _proj_runner():
            try:
                with ThreadPoolExecutor(max_workers=len(active_hosts)) as pool:
                    futs = [pool.submit(_ep_worker, wi, h) for wi, h in enumerate(active_hosts)]
                    for fut in as_completed(futs):
                        fut.result()
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("project", pid, state)

        _start_batch_thread("project", pid, state, "batch_animate_project_episodes", body, _proj_runner)
        return {"batch": dict(state)}

    @router.post("/episodes/{eid}/batch-upscale")
    def batch_upscale_episode(eid: str, body: BatchUpscaleReq | None = None):
        """确认剧情后的一键批量 1080P 超分入口：直接复用已选动态片段（不重新生成视频），大显存 GPU 自动双路并发超分。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from filmkit.comfy import ComfyClient

        force = bool(body.force) if body else False
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        if not ep.get("story_confirmed"):
            raise HTTPException(
                status_code=400,
                detail="请先确认本集剧情无误后再执行批量 1080P 超分（可在顶栏点击「确认剧情」）",
            )
        if not studio.media_reviewed(eid, verify_files=True):
            raise HTTPException(status_code=400, detail="选用画面已变化，请复核新画面后再超分")
        _guard_qc_failed_shots(eid, "批量 1080P 超分")
        st_cfg = studio.get_settings()
        worker_hosts = _resolve_worker_hosts(st_cfg)
        if not worker_hosts:
            raise HTTPException(status_code=400, detail="尚未配置或启动 ComfyUI 云算力，无法执行 1080P 超分")

        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            from filmkit import video as _vid

            ff_up = _vid.find_ffmpeg(None)
            fp_up = _vid.find_ffprobe(ff_up)
            shots = studio.list_shots(eid)
            items: list[tuple[dict[str, Any], Path, str]] = []
            skipped_already_1080p = 0
            for s in shots:
                active = s.get("active_candidate")
                if not active or not active.get("path"):
                    continue
                is_clip = (
                    active.get("kind") in ("clip", "video")
                    or Path(active["path"]).suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
                )
                if not is_clip:
                    continue
                src_tag = str(active.get("source") or "")
                if not force and ("seedvr2:" in src_tag or "flashvsr:" in src_tag):
                    continue
                clip_abs = (srv.root / active["path"].lstrip("/")).resolve()
                if not clip_abs.is_file():
                    continue
                if not force:
                    try:
                        w_c, h_c = _vid.probe_resolution(clip_abs, ff_up, fp_up)
                        if min(w_c, h_c) >= 1080:
                            skipped_already_1080p += 1
                            continue
                    except Exception:
                        pass
                items.append((s, clip_abs, src_tag))

            active_hosts = worker_hosts[:max(1, len(items))]
            state = {
                "running": True,
                "mode": "upscale",
                "total": len(items),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "skipped_already_1080p": skipped_already_1080p,
                "workers": len(active_hosts),
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not items:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": dict(batch_jobs[eid])}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _runner():
            try:
                # 若云算力已热启动但未预装当前超分权重，自动免重启热补装
                if hasattr(srv, "compute") and hasattr(srv.compute, "install_models"):
                    cst = srv.compute.get_status()
                    if cst.get("status") == "ready" and cst.get("has_control_channel"):
                        loaded_models = [str(m).lower() for m in (cst.get("models") or [])]
                        up_m = str(st_cfg.get("upscale_model") or "7b_fp16").strip().lower()
                        want_bundle = (
                            "flashvsr" if up_m.startswith("flashvsr")
                            else ("seedvr2_sharp_fp16" if "sharp" in up_m else ("seedvr2" if "int8" in up_m else "seedvr2_fp16"))
                        )
                        if want_bundle not in loaded_models and not any(
                            ("flashvsr" in m if want_bundle == "flashvsr" else "seedvr2" in m) for m in loaded_models
                        ):
                            try:
                                srv.compute.install_models(want_bundle)
                            except Exception as _he:
                                with batch_lock:
                                    state["errors"].append(f"热补装超分权重警告: {str(_he)[:100]}")
                buckets: list[list[tuple[dict[str, Any], Path, str]]] = [[] for _ in active_hosts]
                for idx_it, it in enumerate(items):
                    buckets[idx_it % len(active_hosts)].append(it)

                def _worker_fn(host_url: str, bucket: list[tuple[dict[str, Any], Path, str]]):
                    sr_client = ComfyClient(host_url, timeout=60)
                    try:
                        sr_client.free()
                    except Exception:
                        pass
                    for s, raw_abs, src_tag in bucket:
                        with batch_lock:
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            sr_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{s['sort_order']:02d}_1080p_{uuid.uuid4().hex[:6]}.mp4"
                            t_sr = time.time()
                            sr_abs = (srv.root / sr_rel).resolve()
                            if not studio.media_reviewed(eid):
                                raise ValueError("剧情或素材已变化，停止超分")
                            _, sr_tag = engines.upscale_clip_via_seedvr2(raw_abs, st_cfg, sr_abs, client=sr_client)
                            # 保留源候选已有的 +qc/+asr/+fl 质检与锁脸标签，避免覆盖丢状态
                            src_clean = (src_tag or "clip").strip()
                            new_src = src_clean if sr_tag in src_clean else f"{src_clean}+{sr_tag}"
                            studio.add_shot_candidate(s["id"], path=sr_rel, kind="clip", source=new_src,
                                                      derived_from=s["active_candidate_id"])
                            studio.record_usage(
                                action="shot_upscale", engine=sr_tag.split(":")[0], model=sr_tag, target_id=s["id"],
                                project_id=proj["id"], episode_id=eid,
                                duration_ms=int((time.time() - t_sr) * 1000), status="ok", est_cost_usd=0.05,
                                detail=f"1080p #{s['sort_order']}",
                            )
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']} 超分: {str(e)[:100]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)

                if len(active_hosts) == 1:
                    _worker_fn(active_hosts[0], buckets[0])
                else:
                    with ThreadPoolExecutor(max_workers=len(active_hosts)) as up_pool:
                        futs = [up_pool.submit(_worker_fn, h, b) for h, b in zip(active_hosts, buckets) if b]
                        for fut in as_completed(futs):
                            fut.result()
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_upscale_episode", body, _runner)
        return {"batch": dict(state)}

    # ---------- Multi-Platform Video Publish Center (一期差异化包装 + 二期本机 Mac 分发代理桥接) ----------
    def _agent_request(
        method: str,
        path: str,
        st_cfg: dict[str, Any],
        payload: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        import json as _json
        import urllib.error
        import urllib.request

        base = (st_cfg.get("publish_agent_url") or "").strip().rstrip("/")
        if not base:
            raise RuntimeError("尚未配置本机分发代理地址 (publish_agent_url)")
        headers: dict[str, str] = {}
        tok = (st_cfg.get("publish_agent_token") or "").strip()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        data = None
        if payload is not None:
            data = _json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return _json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"本机分发代理返回 HTTP {e.code}: {raw}") from e
        except Exception as e:
            raise RuntimeError(f"无法连接本机分发代理 ({base}): {e}") from e

    # 拉模式：本机 Mac 分发代理经 memento 主动来心跳、认领任务、回报进度（不需要集群能连到 Mac）。
    # filmkit 只有一个副本，代理在线状态放进程内即可（丢了下一次心跳 20 秒内补回）。
    agent_state: dict[str, Any] = {"heartbeat": None, "pending_logins": []}
    agent_lock = threading.Lock()
    AGENT_ONLINE_SEC = 60.0
    PUBLISH_ACTIVE = ("dispatched", "downloading", "uploading", "awaiting_user")
    from filmkit.publish.packager import PLATFORMS as PLATFORMS_META

    def _agent_platform_logged_in(hb: dict[str, Any] | None, platform: str) -> bool:
        for p in (hb or {}).get("platforms") or []:
            if p.get("platform") == platform:
                return bool(p.get("logged_in"))
        return False

    def _pull_agent_online() -> dict[str, Any] | None:
        with agent_lock:
            hb = agent_state["heartbeat"]
        if hb and time.time() - hb["ts"] < AGENT_ONLINE_SEC:
            return hb
        return None

    def _require_publish_agent_or_admin(request: Request) -> None:
        user = getattr(request.state, "user", None)
        if isinstance(user, dict) and str(user.get("role") or "") == "admin":
            return
        st_cfg = studio.get_settings()
        exp_tok = (st_cfg.get("publish_agent_token") or "").strip()
        got_tok = (request.headers.get("x-publish-agent-token") or "").strip()
        if exp_tok and got_tok and hmac.compare_digest(got_tok, exp_tok):
            return
        raise HTTPException(status_code=403, detail="仅管理员或授权本机分发代理可执行此操作")

    @router.post("/publish/agent/heartbeat")
    def publish_agent_heartbeat(request: Request, body: PublishAgentHeartbeatReq):
        _require_publish_agent_or_admin(request)
        now = time.time()
        claim_tag = f"pull:{body.agent_id}:"
        # 代理重启后，原来认领、还没跑完的任务不会再有人回报：标成失败，用户可重新推送
        active = set(body.active_job_ids)
        for j in studio.list_claimed_publish_jobs(claim_tag):
            if j["id"] not in active and now - float(j.get("updated_at") or 0) > 90:
                studio.update_publish_job(
                    j["id"], status="failed",
                    error="本机分发代理重启，任务中断；可重新推送",
                    logs=(j.get("logs") or []) + [f"[{time.strftime('%H:%M:%S')}] 本机分发代理重启，任务中断"],
                )
        with agent_lock:
            agent_state["heartbeat"] = {**body.model_dump(), "ts": now}
            logins = list(agent_state["pending_logins"])
            agent_state["pending_logins"] = []
        return {"ok": True, "logins": logins}

    @router.post("/publish/agent/claim")
    def publish_agent_claim(request: Request, body: PublishAgentClaimReq):
        _require_publish_agent_or_admin(request)
        claim_tag = f"pull:{body.agent_id}:{uuid.uuid4().hex[:8]}"
        j = studio.claim_publish_job(claim_tag, platforms=body.platforms)
        if not j:
            return {"job": None}
        vrel = (j.get("video_path") or "").lstrip("/")
        crel = (j.get("cover_path") or "").lstrip("/")
        cabs = (srv.root / crel).resolve() if crel else None
        studio.update_publish_job(
            j["id"], logs=(j.get("logs") or []) + [f"[{time.strftime('%H:%M:%S')}] 本机分发代理已领取任务"],
        )
        return {"job": {
            "job_id": j["id"],
            "claim_tag": claim_tag,
            "logs": (j.get("logs") or []) + [f"[{time.strftime('%H:%M:%S')}] 本机分发代理已领取任务"],
            "video_sha256": j.get("video_sha256") or "",
            "platform": j["platform"],
            "mode": j.get("mode") or "draft",
            "title": j.get("title") or "",
            "description": j.get("description") or "",
            "tags": j.get("tags") or [],
            "scheduled_at": j.get("scheduled_at") or "",
            "video_rel": vrel,
            "cover_rel": crel if (cabs and cabs.is_file()) else "",
        }}

    @router.post("/publish/agent/report")
    def publish_agent_report(request: Request, body: PublishAgentReportReq):
        _require_publish_agent_or_admin(request)
        j = studio.get_publish_job(body.job_id)
        if not j:
            raise HTTPException(status_code=404, detail="发布任务不存在")
        ajid = str(j.get("agent_job_id") or "")
        if not ajid.startswith("pull:"):
            raise HTTPException(status_code=409, detail="该任务不是由本机分发代理认领的")
        if body.claim_tag and body.claim_tag != ajid:
            # 认领已失效（被重新推送/重排过）：让代理放弃这一份，别再回报，也别去平台上传
            raise HTTPException(status_code=409, detail="claim_lost")
        updated = studio.update_publish_job(
            body.job_id,
            status=body.status,
            published_url=body.published_url,
            error=body.error,
            logs=body.logs,
        )
        return {"job": updated}

    @router.get("/publish/platforms")
    def get_publish_platforms():
        from filmkit.publish.packager import PLATFORM_ORDER, PLATFORMS

        st_cfg = studio.get_settings()
        agent_url = (st_cfg.get("publish_agent_url") or "").strip().rstrip("/")
        agent_info: dict[str, Any] = {
            "online": False,
            "mode": "pull",
            "url": agent_url,
            "playwright": False,
            "biliup": False,
            "chrome": False,
            "error": "",
            "last_seen": None,
            "platform_status": {},
        }
        hb = _pull_agent_online()
        res: dict[str, Any] | None = hb
        if not hb and agent_url:
            agent_info["mode"] = "push"
            try:
                res = _agent_request("GET", "/health", st_cfg, timeout=4.0)
            except Exception as e:
                agent_info["error"] = str(e)
        if res:
            agent_info["online"] = bool(hb) or bool(res.get("ok"))
            agent_info["playwright"] = bool(res.get("playwright"))
            agent_info["biliup"] = bool(res.get("biliup"))
            agent_info["chrome"] = bool(res.get("chrome"))
            agent_info["last_seen"] = hb["ts"] if hb else None
            for ps in res.get("platforms") or []:
                if isinstance(ps, dict) and ps.get("platform"):
                    agent_info["platform_status"][ps["platform"]] = ps
        elif not agent_url:
            agent_info["error"] = "本机分发代理不在线：在 Mac 上运行 make_film.py publish-agent --pull（已装成开机自启时会自动连上）"

        platforms_out = []
        for pid in PLATFORM_ORDER:
            meta = dict(PLATFORMS[pid])
            meta["agent_status"] = agent_info["platform_status"].get(pid) or None
            platforms_out.append(meta)
        return {"platforms": platforms_out, "agent": agent_info}

    @router.post("/publish/agent/login")
    def trigger_publish_agent_login(body: PublishAgentLoginReq):
        from filmkit.publish.packager import PLATFORMS

        if body.platform not in PLATFORMS:
            raise HTTPException(status_code=400, detail=f"不支持的平台: {body.platform}")
        if _pull_agent_online():
            with agent_lock:
                if body.platform not in agent_state["pending_logins"]:
                    agent_state["pending_logins"].append(body.platform)
            return {
                "ok": True,
                "platform": body.platform,
                "message": f"已通知 Mac 打开 {PLATFORMS[body.platform]['name']} 登录窗口（20 秒内弹出），请在 Mac 上扫码",
            }
        st_cfg = studio.get_settings()
        try:
            return _agent_request("POST", f"/platforms/{body.platform}/login", st_cfg, payload={}, timeout=15.0)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/episodes/{eid}/publish")
    def get_episode_publish_overview(eid: str):
        from filmkit.publish.packager import resolve_episode_video

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        vid_path = resolve_episode_video(srv.root, proj, ep, last_task)
        slug_name = f"{proj['slug']}_{ep['slug']}"
        covers_dir = (srv.root / "films" / slug_name / "publish" / "covers").resolve()
        covers = []
        if covers_dir.is_dir():
            for p in sorted(covers_dir.glob("cover_*.jpg")):
                rel = p.relative_to(srv.root.resolve()).as_posix()
                covers.append({"name": p.name, "path": rel, "url": f"/api/assets?path={rel}"})
        zip_path = (srv.root / "films" / slug_name / "publish" / f"{slug_name}_publish_bundle.zip").resolve()
        jobs = studio.list_publish_jobs(episode_id=eid)
        for j in jobs:
            j["already_published"] = bool(studio.has_completed_publish(eid, j["platform"]))
        video_info = None
        if vid_path:
            try:
                vrel = vid_path.relative_to(srv.root.resolve()).as_posix()
            except ValueError:
                vrel = ""
            video_info = {
                "name": vid_path.name,
                "path": vrel,
                "size_bytes": vid_path.stat().st_size,
                "url": f"/api/studio/episodes/{eid}/video",
            }
        return {
            "episode": ep,
            "video": video_info,
            "covers": covers,
            "jobs": jobs,
            "has_zip": zip_path.is_file(),
            "zip_url": f"/api/studio/episodes/{eid}/publish/bundle.zip" if zip_path.is_file() else "",
        }

    @router.post("/episodes/{eid}/publish/prepare")
    def prepare_episode_publish(eid: str, body: PublishPrepareReq):
        """一键为剧集成片抽取候选封面、AI 生成各平台差异化标题/文案/标签、执行 FFmpeg 无损去重重封并打包 ZIP。"""
        from filmkit import video as vid
        from filmkit.publish.packager import (
            PLATFORMS,
            build_publish_zip,
            dedup_remux_video,
            extract_cover_candidates,
            generate_platform_copy,
            resolve_episode_video,
        )

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        shots = studio.list_shots(eid)
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        vid_path = resolve_episode_video(srv.root, proj, ep, last_task)
        if not vid_path:
            raise HTTPException(status_code=400, detail="该剧集尚未渲染出成片 MP4，请先完成渲染后再生成多平台发布包")

        selected = [p for p in (body.platforms or []) if p in PLATFORMS]
        if not selected:
            raise HTTPException(status_code=400, detail="请至少选择一个目标发布平台")

        st_cfg = studio.get_settings()
        mode = (body.mode or st_cfg.get("publish_default_mode") or "draft").strip()
        if mode not in ("draft", "publish"):
            mode = "draft"
        enable_dedup = bool(st_cfg.get("publish_dedup_remux", True))

        slug_name = f"{proj['slug']}_{ep['slug']}"
        pub_root = (srv.root / "films" / slug_name / "publish").resolve()
        covers_dir = pub_root / "covers"
        ffmpeg = vid.find_ffmpeg(None)
        ffprobe = vid.find_ffprobe(ffmpeg)

        cover_paths = extract_cover_candidates(vid_path, covers_dir, ffmpeg=ffmpeg, ffprobe=ffprobe, count=3)
        cover_rels = [p.relative_to(srv.root.resolve()).as_posix() for p in cover_paths]
        default_cover_rel = cover_rels[0] if cover_rels else ""

        copies = generate_platform_copy(proj, ep, shots, selected, st_cfg)

        existing = {
            j["platform"]: j
            for j in studio.list_publish_jobs(episode_id=eid)
            if j.get("status") == "prepared"
        }

        created_or_updated: list[dict[str, Any]] = []
        for idx_p, pid in enumerate(selected):
            plat_dir = pub_root / pid
            dst_mp4 = plat_dir / f"{slug_name}_{pid}.mp4"
            remux_info = dedup_remux_video(
                vid_path, dst_mp4, pid, slug_name,
                ffmpeg=ffmpeg, ffprobe=ffprobe, enable_dedup=enable_dedup,
            )
            vid_rel = dst_mp4.relative_to(srv.root.resolve()).as_posix()
            # 不同平台默认轮换不同候选封面，进一步降低跨平台封面撞脸
            pick_cover = cover_rels[idx_p % len(cover_rels)] if cover_rels else default_cover_rel
            cp = copies.get(pid) or {"title": ep["title"], "description": ep.get("story_text") or "", "tags": []}

            prev_job = existing.get(pid)
            if prev_job and not body.force_copy:
                j = studio.update_publish_job(
                    prev_job["id"],
                    mode=mode,
                    title=prev_job["title"] or cp["title"],
                    description=prev_job["description"] or cp["description"],
                    tags=prev_job["tags"] or cp["tags"],
                    cover_path=prev_job["cover_path"] or pick_cover,
                    video_path=vid_rel,
                    video_sha256=remux_info["sha256"],
                )
            elif prev_job:
                j = studio.update_publish_job(
                    prev_job["id"],
                    mode=mode,
                    title=cp["title"],
                    description=cp["description"],
                    tags=cp["tags"],
                    cover_path=pick_cover,
                    video_path=vid_rel,
                    video_sha256=remux_info["sha256"],
                )
            else:
                j = studio.create_publish_job(
                    project_id=proj["id"],
                    episode_id=eid,
                    platform=pid,
                    mode=mode,
                    title=cp["title"],
                    description=cp["description"],
                    tags=cp["tags"],
                    cover_path=pick_cover,
                    video_path=vid_rel,
                    video_sha256=remux_info["sha256"],
                )
            if j:
                j["already_published"] = bool(studio.has_completed_publish(eid, pid))
                created_or_updated.append(j)

        zip_path = pub_root / f"{slug_name}_publish_bundle.zip"
        build_publish_zip(srv.root, created_or_updated, zip_path)

        return {
            "covers": [{"name": Path(r).name, "path": r, "url": f"/api/assets?path={r}"} for r in cover_rels],
            "jobs": created_or_updated,
            "zip_url": f"/api/studio/episodes/{eid}/publish/bundle.zip",
            "dedup_remux": enable_dedup,
        }

    @router.patch("/publish/jobs/{jid}")
    def patch_publish_job(jid: str, body: PublishJobPatchReq):
        from filmkit.serve.security import is_path_under

        patch = body.model_dump()
        if patch.get("cover_path"):
            raw_cov = str(patch["cover_path"]).strip()
            cabs = Path(raw_cov).resolve() if Path(raw_cov).is_absolute() else (srv.root / raw_cov.lstrip("/\\")).resolve()
            if not is_path_under(cabs, (srv.root / "films").resolve(), (srv.root / "assets").resolve()):
                raise HTTPException(status_code=400, detail="封面路径必须位于项目 films/ 或 assets/ 目录内")
            patch["cover_path"] = cabs.relative_to(srv.root).as_posix()
        j = studio.update_publish_job(jid, **patch)
        if not j:
            raise HTTPException(status_code=404, detail="发布任务不存在")
        return {"job": j}

    @router.delete("/publish/jobs/{jid}")
    def delete_publish_job(jid: str):
        if not studio.delete_publish_job(jid):
            raise HTTPException(status_code=404, detail="发布任务不存在")
        return {"ok": True}

    def _dispatch_single_publish_job(jid: str, request: Request, force: bool = False) -> dict[str, Any]:
        j = studio.get_publish_job(jid)
        if not j:
            raise HTTPException(status_code=404, detail="发布任务不存在")
        prior = studio.has_completed_publish(j["episode_id"], j["platform"])
        if prior and prior["id"] != jid and not force:
            raise HTTPException(
                status_code=409,
                detail=f"该剧集已在 {j['platform']} 存在已保存草稿/已发布记录 ({prior['id']})，如需重复推送请勾选强制重发",
            )
        st_cfg = studio.get_settings()
        vrel = (j.get("video_path") or "").lstrip("/")
        vabs = (srv.root / vrel).resolve() if vrel else None
        if not vabs or not vabs.is_file():
            raise HTTPException(status_code=400, detail="待发布视频文件不存在，请先点击「生成差异化发布包」")
        hb_now = _pull_agent_online()
        ajid_now = str(j.get("agent_job_id") or "")
        if ajid_now.startswith("pull:") and j["status"] in PUBLISH_ACTIVE:
            # 已经在 Mac 上跑（拉成片/上传/等确认）：重复点推送不重排，否则正在跑的那份回报不进来、平台上还会重复上传
            if hb_now and j["id"] in (hb_now.get("active_job_ids") or []):
                return j
            if time.time() - float(j.get("updated_at") or 0) < 90:
                return j
        if j["status"] == "queued" and not ajid_now:
            if hb_now and _agent_platform_logged_in(hb_now, j["platform"]):
                logs_now = list(j.get("logs") or [])
                if not logs_now or "还没登录" in logs_now[-1]:
                    return studio.update_publish_job(
                        jid,
                        logs=logs_now + [f"[{time.strftime('%H:%M:%S')}] 已排队，本机分发代理几秒内领取"],
                    )
            return j
        if hb_now or not (st_cfg.get("publish_agent_url") or "").strip():
            # 拉模式：排进队列，Mac 上的分发代理几秒内来领；代理不在线时任务留在队列里，上线后自动执行
            online = bool(hb_now)
            pname = PLATFORMS_META.get(j["platform"], {}).get("name", j["platform"])
            if not online:
                note = "已排队，等待 Mac 上的本机分发代理上线后自动执行"
            elif not _agent_platform_logged_in(hb_now, j["platform"]):
                note = f"已排队；Mac 上{pname}还没登录，点该平台的「扫码登录」扫完后自动开始"
            else:
                note = "已排队，本机分发代理几秒内领取"
            return studio.update_publish_job(
                jid, status="queued", agent_job_id="", error="",
                logs=(j.get("logs") or []) + [f"[{time.strftime('%H:%M:%S')}] {note}"],
            )
        crel = (j.get("cover_path") or "").lstrip("/")
        cabs = (srv.root / crel).resolve() if crel else None

        from urllib.parse import quote
        from filmkit.serve.security import is_trusted_proxy_ip, validate_outbound_url

        client_host = request.client.host if request.client else ""
        pub_asset_base = (request.headers.get("x-public-asset-base") or "").strip().rstrip("/") if is_trusted_proxy_ip(client_host) else ""
        pub_asset_auth = (request.headers.get("x-public-asset-auth") or "").strip() if is_trusted_proxy_ip(client_host) else ""
        if pub_asset_base:
            validate_outbound_url(pub_asset_base)
            asset_base = pub_asset_base
            dl_headers: dict[str, str] = {"Authorization": pub_asset_auth} if pub_asset_auth else {}
            local_vpath = ""
            local_cpath = ""
        else:
            base_url = str(request.base_url).rstrip("/")
            asset_base = f"{base_url}/api/assets"
            # 不向外发全局超级口令 srv.auth_password；改发独立短期签名会话令牌（仅 viewer 只读权限）
            dl_tok = srv.make_session_token({"id": "pub_dl", "username": "publisher", "role": "viewer", "tenant_id": "default"}) if srv.auth_password else ""
            dl_headers = {"Cookie": f"filmkit_session={dl_tok}"} if dl_tok else {}
            local_vpath = str(vabs)
            local_cpath = str(cabs) if (cabs and cabs.is_file()) else ""
        payload = {
            "job_id": j["id"],
            "platform": j["platform"],
            "mode": j.get("mode") or "draft",
            "title": j.get("title") or "",
            "description": j.get("description") or "",
            "tags": j.get("tags") or [],
            "scheduled_at": j.get("scheduled_at") or "",
            "video_path": local_vpath,
            "video_url": f"{asset_base}?path={quote(vrel, safe='/')}",
            "cover_path": local_cpath,
            "cover_url": f"{asset_base}?path={quote(crel, safe='/')}" if (crel and cabs and cabs.is_file()) else "",
            "download_headers": dl_headers,
        }
        try:
            res = _agent_request("POST", "/jobs", st_cfg, payload=payload, timeout=20.0)
        except Exception as e:
            studio.update_publish_job(jid, status="failed", error=str(e))
            raise HTTPException(status_code=400, detail=str(e))
        aj = res.get("job") or {}
        updated = studio.update_publish_job(
            jid,
            status=aj.get("status") or "queued",
            agent_job_id=aj.get("id") or j["id"],
            error="",
            logs=aj.get("logs") or [],
        )
        return updated

    @router.post("/publish/jobs/{jid}/dispatch")
    def dispatch_publish_job(jid: str, request: Request, body: PublishDispatchReq | None = None):
        updated = _dispatch_single_publish_job(jid, request, force=bool(body and body.force))
        return {"job": updated}

    @router.post("/episodes/{eid}/publish/dispatch-batch")
    def dispatch_batch_publish(eid: str, request: Request, body: PublishBatchDispatchReq | None = None):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        all_jobs = studio.list_publish_jobs(episode_id=eid)
        if body and body.job_ids:
            wanted_ids = set(body.job_ids)
            targets = [j for j in all_jobs if j["id"] in wanted_ids]
        else:
            targets = [j for j in all_jobs if j["status"] == "prepared"]
        if not targets:
            raise HTTPException(status_code=400, detail="没有可推送的待发任务，请先生成差异化发布包")
        dispatched, errors = [], []
        for j in targets:
            try:
                dispatched.append(_dispatch_single_publish_job(j["id"], request, force=bool(body and body.force)))
            except HTTPException as he:
                errors.append({"job_id": j["id"], "platform": j["platform"], "detail": he.detail})
        return {"dispatched": dispatched, "errors": errors}

    @router.get("/publish/jobs/{jid}/sync")
    def sync_publish_job(jid: str):
        j = studio.get_publish_job(jid)
        if not j:
            raise HTTPException(status_code=404, detail="发布任务不存在")
        ajid = (j.get("agent_job_id") or "").strip()
        if not ajid or ajid.startswith("pull:"):
            return {"job": j}
        st_cfg = studio.get_settings()
        try:
            res = _agent_request("GET", f"/jobs/{ajid}", st_cfg, timeout=10.0)
        except Exception as e:
            return {"job": j, "sync_error": str(e)}
        aj = res.get("job") or {}
        updated = studio.update_publish_job(
            jid,
            status=aj.get("status") or j["status"],
            published_url=aj.get("published_url") if aj.get("published_url") is not None else j["published_url"],
            error=aj.get("error") if aj.get("error") is not None else j["error"],
            logs=aj.get("logs") if aj.get("logs") is not None else j["logs"],
        )
        return {"job": updated}

    @router.post("/publish/jobs/{jid}/confirm")
    def confirm_publish_job(jid: str):
        j = studio.get_publish_job(jid)
        if not j:
            raise HTTPException(status_code=404, detail="发布任务不存在")
        ajid = (j.get("agent_job_id") or j["id"]).strip()
        if ajid.startswith("pull:"):
            return {"job": j}
        st_cfg = studio.get_settings()
        try:
            res = _agent_request("POST", f"/jobs/{ajid}/confirm", st_cfg, payload={}, timeout=10.0)
            aj = res.get("job") or {}
            updated = studio.update_publish_job(jid, logs=aj.get("logs") or j["logs"])
            return {"job": updated}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.get("/episodes/{eid}/publish/bundle.zip")
    def download_publish_bundle(eid: str):
        from fastapi.responses import FileResponse
        from filmkit.publish.packager import build_publish_zip

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        slug_name = f"{proj['slug']}_{ep['slug']}"
        zip_path = (srv.root / "films" / slug_name / "publish" / f"{slug_name}_publish_bundle.zip").resolve()
        jobs = studio.list_publish_jobs(episode_id=eid)
        if jobs:
            # 每次下载前按最新编辑的标题/标签/封面重新封装 manifest 与文案，确保所见即所得
            latest_by_plat: dict[str, dict[str, Any]] = {}
            for j in jobs:
                latest_by_plat.setdefault(j["platform"], j)
            build_publish_zip(srv.root, list(latest_by_plat.values()), zip_path)
        if not zip_path.is_file():
            raise HTTPException(status_code=404, detail="尚未生成多平台发布包，请先点击「生成差异化发布包」")
        return FileResponse(path=str(zip_path), media_type="application/zip", filename=zip_path.name)

    # ---------- 批量任务跨重启续跑 ----------
    resume_fns: dict[str, Any] = {
        "batch_generate_episode": (batch_generate_episode, BatchGenerateReq),
        "batch_animate_episode": (batch_animate_episode, BatchAnimateReq),
        "batch_upscale_episode": (batch_upscale_episode, BatchUpscaleReq),
        "batch_animate_project_episodes": (batch_animate_project_episodes, ProjectBatchAnimateReq),
    }

    def _running_resume_entries() -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        with batch_lock:
            for scope, jobs in (("episode", batch_jobs), ("project", project_batch_jobs)):
                for key, st in jobs.items():
                    if f"{scope}:{key}" in batch_guards and st.get("running") and st.get("resume"):
                        out[f"{scope}:{key}"] = {"scope": scope, "id": key, **st["resume"]}
        return out

    def _resume_sync_loop() -> None:
        last = None
        while not getattr(srv, "_stopping", False):
            try:
                cur = _running_resume_entries()
                persisted = studio.list_batch_jobs()
                with batch_lock:
                    owned_guards = set(batch_guards.keys())
                foreign_running = any(v.get("running") and k not in owned_guards for k, v in persisted.items())
                if foreign_running and studio.recover_abandoned_batches():
                    abandoned = {k: v for k, v in studio.list_batch_jobs().items()
                                 if v.get("interrupted") and persisted.get(k, {}).get("running")}
                    entries = {k: {"scope": k.split(":", 1)[0], "id": k.split(":", 1)[1], **v["resume"]}
                               for k, v in abandoned.items() if v.get("resume")}
                    if entries:
                        _resume_after_restart(entries, 0)
                if cur != last and not foreign_running:
                    resume_file.parent.mkdir(parents=True, exist_ok=True)
                    tmp = resume_file.with_suffix(f".{uuid.uuid4().hex}.tmp")
                    tmp.write_text(_json.dumps(cur, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, resume_file)
                    last = cur
            except Exception as exc:
                if "closed database" in str(exc).lower():
                    return
                log_fn = getattr(srv, "log", None)
                if callable(log_fn):
                    log_fn(f"  ! 批量续跑同步循环异常: {exc}")
            for _ in range(10):
                if getattr(srv, "_stopping", False):
                    return
                time.sleep(0.5)

    def _resume_after_restart(entries: dict[str, dict[str, Any]], wait_sec: float) -> None:
        time.sleep(wait_sec)  # 等云算力状态从持久化文件接回来
        try:
            ready = (srv.compute.get_status() or {}).get("status") == "ready"
        except Exception:
            ready = False
        cur_i2v = (studio.get_settings().get("video_i2v_engine") or "comfy_h3").strip()
        for ent in entries.values():
            scope = f"{ent.get('scope')}:{ent.get('id')}"
            current = studio.get_batch_job(scope)
            if current and not current.get("interrupted"):
                continue
            fn_name = ent.get("fn") or ""
            fn_body = resume_fns.get(fn_name)
            if not fn_body:
                continue
            fn, model = fn_body
            body_d = {**(ent.get("body") or {}), "force": False}
            jobs = batch_jobs if ent.get("scope") == "episode" else project_batch_jobs
            cloud_no_gpu = (
                fn_name in ("batch_animate_episode", "batch_animate_project_episodes")
                and cur_i2v in ("gemini_omni", "openai_compat")
            )
            if not ready and not cloud_no_gpu:
                scope_kind = "episode" if ent.get("scope") == "episode" else "project"
                with batch_lock:
                    jobs[ent["id"]] = {
                        "running": False, "mode": "", "total": 0, "done": 0, "succeeded": 0, "failed": 0,
                        "errors": ["上次批量因演播台更新中断，云算力未就绪没有自动续跑；启动算力后再点一次批量即可接着做（已完成的会跳过）"],
                        "interrupted": True, "updated_at": time.time(),
                    }
                    _persist_batch(scope_kind, ent["id"], jobs[ent["id"]])
                continue
            try:
                fn(ent["id"], model(**body_d))
                srv.log(f"  已自动续跑更新前中断的批量任务 {ent['fn']} {ent['id']}")
            except Exception as e:
                srv.log(f"  续跑批量任务 {ent['fn']} {ent['id']} 失败: {e}")

    try:
        pending_resume = _json.loads(resume_file.read_text(encoding="utf-8")) if resume_file.is_file() else {}
    except Exception:
        pending_resume = {}
    if pending_resume:
        threading.Thread(
            target=_resume_after_restart,
            args=(pending_resume, float(os.environ.get("FILMKIT_RESUME_WAIT_SEC") or 45)),
            daemon=True,
        ).start()
    threading.Thread(target=_resume_sync_loop, daemon=True).start()

    from filmkit.serve.routes_admin import register_admin_routes
    from filmkit.serve.routes_continuity import register_continuity_routes
    from filmkit.serve.routes_qc_storage import register_qc_storage_routes
    from filmkit.serve.routes_series_workflow import register_series_workflow_routes
    from filmkit.serve.routes_timeline import register_timeline_routes
    from filmkit.serve.routes_v3_frontier import register_v3_frontier_routes

    register_continuity_routes(router, studio)
    register_qc_storage_routes(router, srv, studio, _guard_qc_failed_shots)
    register_timeline_routes(router, srv, studio)
    register_admin_routes(router, srv, studio)
    register_v3_frontier_routes(router, srv, studio, _read_upload, _safe_suffix)
    register_series_workflow_routes(router, srv, studio, batch_upscale_episode, _read_upload, _safe_suffix)

    return router
