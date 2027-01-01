"""FastAPI APIRouter: 商业级 AI 漫剧工作室接口 (/api/studio/*)。"""
import asyncio
import json as _json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from filmkit.pipeline.budget import queued_peak_gb
from filmkit.pipeline.voice_source import bind_studio_voice, studio_voice
from filmkit.serve import engines
from filmkit.serve.routes_script_review import check_shoot_review
from filmkit.serve.studio_store import StudioStore, is_qc_failed_source, make_slug, normalize_qc_fail_policy, qc_failed_shot_numbers

_MAX_UPLOAD_BYTES = 500 * 1024 * 1024
_SAFE_EXT = re.compile(r"^\.[a-z0-9]{1,6}$")
_CDN_SYNC_INFLIGHT: set[str] = set()
_CDN_SYNC_INFLIGHT_LOCK = threading.Lock()


from filmkit.serve.studio_schemas import (  # noqa: E402
    BatchAnimateReq,
    BatchGenerateReq,
    BatchUpscaleReq,
    BgmGenerateReq,
    BreakdownReq,
    CharacterCreateReq,
    CharacterPatchReq,
    ComfyProbeReq,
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
    RegisterFilmReq,
    ReorderReq,
    SceneCreateReq,
    ScenePatchReq,
    SettingsPatchReq,
    ShotCreateReq,
    ShotPatchReq,
    shot_direction,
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
    """将项目级跨集纯视觉物理连续性状态（时段/天气/服装/道具/伤情）精炼注入单镜提示词末尾，剥离中文伏笔账本元指令。"""
    summary = studio.format_continuity_prompt(proj_id, include_ledger=False)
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
            res = sfx_mod.generate_lyria_bgm(body.prompt, target, model=body.model or "")
        except Exception as e:
            studio.record_usage(
                action="bgm_generate", engine="lyria", model=body.model or "lyria-4",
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
        used_model = "lyria-4"
        from filmkit import google_models as _gm
        try:
            if _gm.zero_gemini_mode() or _gm.gemini_fatal_error() is not None:
                raise RuntimeError("skip_lyria_zero_gemini")
            res = sfx_mod.generate_lyria_bgm(prompt, target, model="")
            used_model = res.get("model") or used_model
            est_cost = 0.06
        except Exception as _bgm_exc:
            if "skip_lyria_zero_gemini" not in str(_bgm_exc):
                _gm.check_and_trip_gemini_http_error(_bgm_exc)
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
    def get_analytics(request: Request, limit: int = Query(default=40, ge=5, le=200), days: int = Query(default=30, ge=1, le=90)):
        user = getattr(request.state, "user", None)
        is_admin = not isinstance(user, dict) or str(user.get("role") or "admin") == "admin"
        tenant_id = None if is_admin else str(user.get("tenant_id") or "default")
        allowed_pids: set[str] | None = None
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
        watch_analytics = studio.get_watch_analytics_overview(days=days, allowed_project_ids=allowed_pids)
        return {**summary, "render_tasks": task_stats, "watch_analytics": watch_analytics}

    @router.get("/analytics/watch")
    def get_watch_analytics(request: Request, days: int = Query(default=30, ge=1, le=90)):
        user = getattr(request.state, "user", None)
        is_admin = not isinstance(user, dict) or str(user.get("role") or "admin") == "admin"
        allowed_pids = None if is_admin else {p["id"] for p in studio.list_projects(user=user)}
        return studio.get_watch_analytics_overview(days=days, allowed_project_ids=allowed_pids)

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

    @router.get("/google-models")
    def get_google_models(live: bool = True):
        """返回当前环境动态发现的 Google 全栈最优模型摘要（不硬编码版本，随官方发布自动升级）。"""
        from filmkit import google_models as gm
        from filmkit.pipeline.dialogue import _resolve_gemini_api_key

        st = studio.get_settings()
        key = _resolve_gemini_api_key(st) if live else ""
        stack = gm.active_google_stack_summary(key, available=([] if not live else None), timeout=4.0)
        return {"stack": stack}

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
            "writers_room_dialogue_api_key",
            "publish_agent_token", "cdn_s3_access_key", "cdn_s3_secret_key",
        ):
            safe[f"{sk}_set"] = bool(safe.get(sk))
            safe[sk] = ""
        safe["gemini_key_set"] = gemini_key_set
        from filmkit.antigravity_llm import antigravity_available
        safe["antigravity_cli_available"] = antigravity_available()
        return {"settings": safe}

    @router.put("/settings")
    def update_settings(request: Request, body: SettingsPatchReq):
        from filmkit.serve import media_cdn

        _require_admin_user(request)
        patch = {k: v for k, v in body.model_dump().items() if v is not None}
        # 留空表示不覆盖已有密钥
        for secret_key in (
            "llm_api_key", "openai_image_api_key", "tts_api_key", "video_api_key",
            "writers_room_dialogue_api_key",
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
        for url_key in ("llm_base_url", "writers_room_dialogue_base_url", "openai_image_base_url", "tts_base_url", "video_api_base_url", "comfy_host", "publish_agent_url", "cdn_s3_endpoint"):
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

    # ---------- Projects ----------
    @router.get("/presets")
    def list_presets():
        return {"presets": engines.PROJECT_PRESETS}

    @router.get("/projects")
    def list_projects(request: Request):
        user = getattr(request.state, "user", None)
        return {"projects": studio.list_projects(user=user, with_counts=True)}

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
            voice_card=body.voice_card,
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
        if hasattr(srv, "mirror_media_async"):
            srv.mirror_media_async(rel, target)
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
        rel = f"assets/{proj['slug']}/voices/manual_{make_slug(c['name'], cid)}_{uuid.uuid4().hex[:6]}{suf}"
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
            from filmkit import cinematography as _cine
            look_clause = _cine.portrait_casting_look_clause(
                str(st.get("portrait_look") or "auto"),
                preset=str(proj.get("preset") or ""),
                style_base=str(proj.get("style") or ""),
            )
            prompt = (
                f"{proj['style']}, {look_clause}, "
                f"waist-up clean front-facing portrait view against a softly defocused uncluttered backdrop, "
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
        if hasattr(srv, "mirror_media_async"):
            srv.mirror_media_async(rel, target)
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
            "photorealistic real-world architectural photography with natural daylight or motivated interior lighting matching the story setting, "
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
        return {"episodes": studio.list_episodes(pid, with_stats=True)}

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
        try:
            ep = studio.confirm_episode_story(eid, confirmed=confirmed, expected_version=body.preview_version if body else None)
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=409, detail="预览后分镜或选用素材已变化，请复核新画面后再确认") from exc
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
        # 同路径换片后浏览器必须请求新文件。版本只附加到本次响应，不写回候选记录。
        stamps = {}
        for shot in shots:
            for candidate in shot["candidates"]:
                candidate["revision"] = studio.candidate_revision(studio.candidate_stamp(candidate, stamps))
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        video_file = resolve_episode_video(srv.root, proj, ep, last_task) if proj else None
        return {
            "project": proj,
            "episode": ep,
            "characters": chars,
            "scenes": scenes,
            "shots": shots,
            "preview_version": studio.preview_version(((s, s["active_candidate"] or {}) for s in shots), ep["story_text"]),
            "last_task": srv.public_task(last_task) if last_task else None,
            "has_video": bool(video_file and video_file.is_file()),
        }

    @router.patch("/episodes/{eid}")
    def patch_episode(request: Request, eid: str, body: EpisodePatchReq):
        cur = studio.get_episode(eid)
        if not cur:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _ensure_project_access(request, cur["project_id"])
        try:
            ep = studio.update_episode(eid, **body.model_dump())
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=409, detail="预览后分镜或选用素材已变化，请复核新画面后再确认") from exc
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
    def ai_breakdown(request: Request, eid: str, body: BreakdownReq):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        if not body.story_text.strip():
            raise HTTPException(status_code=400, detail="请输入故事梗概或小说章节")
        proj = _ensure_project_access(request, ep["project_id"])
        chars = studio.list_characters(proj["id"])
        st = studio.get_settings()
        num_shots = max(2, min(24, int(body.shots)))
        from filmkit.serve.screenings import creation_context
        brief = creation_context(studio, proj["id"], body.story_text, body.audience, body.comparables,
                                 quick=not body.use_writers_room)
        context, latest_episode = studio.writing_context(ep)
        t0 = time.time()
        wr_report: dict[str, Any] | None = None
        try:
            if body.use_writers_room is True:
                from filmkit import writers_room as _wr
                wr_res = _wr.run_writers_room(
                    brief, audience=body.audience, comparables=body.comparables,
                    title=str(ep.get("title") or ""),
                    **context,
                    genre=str(proj.get("preset") or proj.get("style") or ""),
                    num_scenes=max(3, min(6, (num_shots + 1) // 2)),
                    num_shots=num_shots,
                    characters=chars,
                    engine=ep["engine"],
                    aspect=ep["aspect"],
                    output_format="studio_shots",
                    max_rounds=int(body.max_rounds or st.get("writers_room_max_rounds") or 2),
                    target_score=int(body.target_score or st.get("writers_room_target_score") or 85),
                    settings=st,
                )
                if wr_res.get("review_passed") is False:
                    raise ValueError("编剧室未通过终审，保留原稿。" + str(wr_res.get("summary") or "请复核提案"))
                spec = wr_res["director_spec"]
                used_model = f"writers_room({wr_res['models_used'].get('dialogue') or wr_res['models_used'].get('architect') or 'auto'})"
                wr_report = {
                    "episode_title": wr_res["episode_title"],
                    "logline": wr_res["logline"],
                    "hook_3s": wr_res["hook_3s"],
                    "cliffhanger": wr_res["cliffhanger"],
                    "overall_score": wr_res["overall_score"],
                    "scores": wr_res["scores"],
                    "summary": wr_res["summary"],
                    "rounds": wr_res["rounds"],
                    "pitch_selection": wr_res.get("pitch_selection"),
                    "ibsen_improvisation": wr_res.get("ibsen_improvisation"),
                    "humanizer": wr_res.get("humanizer"),
                    "ai_flavor_audit": wr_res.get("ai_flavor_audit"),
                    "storygraph_audit": wr_res.get("storygraph_audit"),
                    "blind_attribution": wr_res.get("blind_attribution"),
                    "spatial_blocking": wr_res.get("spatial_blocking"),
                    "models_used": wr_res["models_used"],
                    "elapsed_sec": wr_res["elapsed_sec"],
                    "literary_script": wr_res["literary_script"],
                    "director_spec": spec,
                    "output_format": "studio_shots",
                    "ledger_before": context["story_ledger"],
                    "ledger_after": wr_res["updated_story_ledger"],
                }
            else:
                used_model, spec = engines.run_ai_breakdown(
                    brief, num_shots, chars, ep["engine"], ep["aspect"], st,
                    preset=proj.get("preset", ""),
                    continuity_summary=context["continuity_summary"],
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
        motions = ("zoom_in", "zoom_in_handheld", "shock_zoom", "zoom_out", "pan_left", "pan_right", "static",
                   "locked_static", "rack_focus", "truck_left", "truck_right", "dolly_out", "dolly_in",
                   "pedestal_up", "pedestal_down", "arc_orbit")
        scales = ("wide", "medium_wide", "two_shot", "medium", "closeup", "extreme_closeup", "ots")
        angles = ("eye_level", "low_angle", "high_angle", "dutch", "over_shoulder")
        default_scales = ("wide", "medium", "ots", "closeup", "ots", "closeup", "medium", "extreme_closeup")
        for idx, raw in enumerate(spec.get("shots") or [], 1):
            hero = bool(raw.get("hero"))
            cast = list(raw.get("cast") or [])
            for cname in cast:
                studio.upsert_character_by_name(proj["id"], cname, voice=str(voices_spec.get(cname, "")))
            scale = raw.get("shot_scale") if raw.get("shot_scale") in scales else default_scales[(idx - 1) % len(default_scales)]
            angle = raw.get("camera_angle") if raw.get("camera_angle") in angles else "eye_level"
            dial = str(raw.get("dialogue") or "").strip()
            lip_sync = bool(raw.get("lip_sync")) if "lip_sync" in raw else bool(dial and scale in ("closeup", "medium", "two_shot", "ots"))
            raw_dur = float(raw.get("duration") or 4.0)
            if dial:
                try:
                    est_frames = engines.estimate_h3_frame_length(
                        raw_dur, dialogue=dial, fps=24, allow_long=True,
                        scene_mode=ep.get("engine") == "h3" and bool(st.get("h3_scene_mode", True)),
                    )
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail=f"第 {idx} 镜：{exc}") from exc
                cal_dur = round(est_frames / 24.0, 2)
            else:
                cal_dur = round(max(0.4, min(10.0, raw_dur)), 2)
            shots_payload.append({
                **shot_direction(raw),
                "scene_id": str(raw.get("scene_id") or ""),
                "shot_type": "clip" if hero else "image",
                "duration": cal_dur,
                "motion": raw.get("motion") if raw.get("motion") in motions else "locked_static",
                "shot_scale": scale,
                "camera_angle": angle,
                "eyeline": str(raw.get("eyeline") or "").strip().lower(),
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

        if not shots_payload:
            raise HTTPException(status_code=400, detail="未生成有效分镜，已保留原稿")
        with studio.edit_transaction():
            old_shots = studio.list_shots(eid)
            if old_shots:
                studio.save_script_revision(eid, method="ai_breakdown", summary="重新拆镜前的自动备份",
                                            story_text=ep.get("story_text") or "", shots=old_shots)
            studio.update_episode(eid, story_text=body.story_text)
            shots = studio.replace_episode_shots(eid, shots_payload, writers_room_report=wr_report or {})
        if wr_report and latest_episode:
            studio.update_story_ledger(proj["id"], wr_report["ledger_after"], merge=False)
        out_payload = {
            "model": used_model,
            "project": studio.get_project(proj["id"]),
            "characters": studio.list_characters(proj["id"]),
            "shots": shots,
        }
        if wr_report is not None:
            out_payload["writers_room"] = wr_report
            out_payload["story_ledger"] = studio.get_story_ledger(proj["id"])
        return out_payload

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
        if hasattr(srv, "mirror_media_async"):
            srv.mirror_media_async(rel, target)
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
        if hasattr(srv, "mirror_media_async"):
            srv.mirror_media_async(rel, target)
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
        check_shoot_review(studio, ep["id"])
        scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(shot, proj)
        ref_paths: list[Path] = []
        if scene_ref_abs:
            ref_paths.append(scene_ref_abs)
        for name in (shot.get("cast") or []):
            if name in chars and chars[name].get("reference_path"):
                rp = (srv.root / chars[name]["reference_path"]).resolve()
                if rp.is_file() and rp not in ref_paths:
                    ref_paths.append(rp)
        full_prompt = engines.compose_studio_prompt(proj.get("style", ""), shot)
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

    def _save_preview(shot, path, **changes):
        with studio.edit_transaction():
            current = studio.get_shot(shot["id"])
            if not current or any(current.get(k) != shot.get(k) for k in ("dialogue", "acting", "emotion", "cast")):
                raise HTTPException(status_code=409, detail="生成配音期间台词或表演已修改，请重新试听")
            return studio.update_shot(shot["id"], tts_preview_path=path, **changes)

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
        speaker, _ = engines._split_dialogue_speaker(text, shot.get("cast"))
        c_info = chars.get(speaker) or {}
        voice = c_info.get("voice") or "zh-CN-YunxiNeural"
        rate = c_info.get("rate") or "+0%"
        pitch = c_info.get("pitch") or "+0Hz"
        voice_ref_abs = studio_voice(srv.root, c_info)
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
        updated = _save_preview(shot, rel)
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
        if not st_cfg.get("auto_voice_anchor", True) or is_qc_failed_source(source):
            return ""
        src_low = (source or "").lower()
        if not any(k in src_low for k in ("h3", "gemini_omni", "omni", "volc_ark_audio")):
            return ""
        dial = (shot.get("dialogue") or "").strip()
        if not dial:
            return ""
        spk_name, line = engines._split_dialogue_speaker(dial, shot.get("cast"))
        if not line:
            return ""
        c_info = chars.get(spk_name)
        if not c_info or studio_voice(srv.root, c_info, shot_id=shot["id"]):
            return ""
        previous = c_info.get("voice_ref_path") or ""
        try:
            from filmkit import video as vid
            ffmpeg = vid.find_ffmpeg(None)
            ffprobe = vid.find_ffprobe(ffmpeg)
            rel = f"assets/{proj['slug']}/voices/auto_{make_slug(spk_name, c_info['id'])}_{uuid.uuid4().hex[:10]}.wav"
            dst = (srv.root / rel).resolve()
            extracted = vid.extract_voice_anchor(ffmpeg, clip_abs, dst, ffprobe=ffprobe)
            if extracted:
                bind_studio_voice(srv.root, dst, clip_abs, c_info, shot)
                if not studio.capture_character_voice(c_info["id"], previous, rel):
                    c_info.update(studio.get_character(c_info["id"]) or {})
                    return ""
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
        check_shoot_review(studio, ep["id"])
        dial = (shot.get("dialogue") or "").strip()
        spk_name, _ = engines._split_dialogue_speaker(dial, shot.get("cast"))
        bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
        has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
        full_prompt = _append_continuity_hint(
            engines.compose_studio_prompt(proj.get("style", ""), shot),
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
        st_exec["project_slug"] = proj.get("slug") or ""
        st_exec["style_base"] = proj.get("style") or ""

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
        voice_ref_abs = studio_voice(srv.root, spk_char, shot_id=shot["id"])
        cast_set = set(shot.get("cast") or [])
        shot_char_loras = [
            c for c in chars.values()
            if c.get("lora_status") == "ready" and c.get("lora_path") and (not cast_set or c["name"] in cast_set)
        ]
        dur_val = float(shot.get("duration") or 5.0)
        t0 = time.time()
        try:
            _, source = engines.animate_shot_i2v(
                src_img, full_prompt, ep["aspect"], dur_val, engines.shot_settings(st_exec, shot), target,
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
            speaker, _ = engines._split_dialogue_speaker(text, s.get("cast"))
            c_info = chars.get(speaker) or {}
            voice = c_info.get("voice") or "zh-CN-YunxiNeural"
            rate = c_info.get("rate") or "+0%"
            pitch = c_info.get("pitch") or "+0Hz"
            voice_ref_abs = studio_voice(srv.root, c_info)
            rel = f"assets/{proj['slug']}_{ep['slug']}/tts_{s['id']}_{uuid.uuid4().hex[:6]}.mp3"
            target = (srv.root / rel).resolve()
            try:
                await engines.synth_preview_tts(
                    text, voice, target, rate=rate, pitch=pitch, settings=st,
                    voice_ref_path=voice_ref_abs, voice_ref_text=c_info.get("voice_ref_text") or "",
                    emotion=s.get("acting") or s.get("emotion") or "",
                )
                audio_sec = float(await asyncio.to_thread(vid.probe_duration, target, ffmpeg, ffprobe))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"第 {s['sort_order']} 镜配音失败: {e}")
            # 开头 0.2s 缓冲 + 人声 + 尾部 0.45s 呼吸留白，至少 2.0s
            new_dur = max(2.0, round(audio_sec + 0.65, 1))
            _save_preview(s, rel, duration=new_dur)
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
        shots = studio.list_shots(eid)
        stamps = {}
        missing = [str(shot["sort_order"]) for shot in shots if shot.get("active_candidate")
                   and not studio.candidate_stamp(shot["active_candidate"], stamps)]
        if missing:
            raise HTTPException(status_code=400, detail=f"第 {'、'.join(missing)} 镜素材缺失，请重新上传或切换候选")
        if normalize_qc_fail_policy(studio.get_settings().get("qc_fail_policy")) == "warn":
            return
        bad = qc_failed_shot_numbers(shots)
        if bad:
            nums = "、".join(str(n) for n in bad)
            raise HTTPException(
                status_code=400,
                detail=(
                    f"第 {nums} 镜当前选用的素材未通过质检或待复核，已拦截{action}。"
                    "请检查素材或改选合格候选。人工复核后确需使用，可在「设置 → 未通过或待复核的素材」改为「只提示」。"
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
        needs_comfy = queued_peak_gb(cfg) > 0
        if needs_comfy:
            check_shoot_review(studio, eid, compiled_shots=cfg["shots"])
        cfg_dir = srv.root / "configs"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / f"{cfg['title']}.yaml").write_text(yaml_text, encoding="utf-8")

        st = studio.get_settings()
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
        if not cand.is_file() and hasattr(srv, "ensure_media_local"):
            pulled = srv.ensure_media_local(f"films/{slug_name}/{slug_name}_final.mp4")
            if pulled is not None:
                cand = pulled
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
        # 若覆盖更新已有剧集成片，自动清理早于新成片 mtime 的旧 CDN 跳转清单与旧 HLS 切片，确保公网第一秒即播最新版
        try:
            src_mtime = abs_path.stat().st_mtime
            cdn_man = abs_path.parent / "_cdn_manifest.json"
            if cdn_man.is_file() and cdn_man.stat().st_mtime < src_mtime:
                cdn_man.unlink(missing_ok=True)
            hls_dir = abs_path.parent / "_hls"
            m3u8 = hls_dir / "master.m3u8"
            if m3u8.is_file() and m3u8.stat().st_mtime < src_mtime:
                import shutil as _shutil
                _shutil.rmtree(hls_dir, ignore_errors=True)
        except OSError:
            pass
        ensure_stream_copy(abs_path)
        cdn_sync_scheduled = False
        try:
            st_cfg = studio.get_settings()
            if bool(st_cfg.get("cdn_auto_upload", False)):
                from filmkit.serve import media_cdn
                if media_cdn.S3Config.from_settings(st_cfg) is not None:
                    proj_obj = res.get("project") if isinstance(res, dict) else None
                    ep_obj = res.get("episode") if isinstance(res, dict) else None
                    ep_id_sync = str((ep_obj or {}).get("id") or "")
                    if proj_obj and ep_obj and ep_id_sync:
                        with _CDN_SYNC_INFLIGHT_LOCK:
                            already_running = ep_id_sync in _CDN_SYNC_INFLIGHT
                            if not already_running:
                                _CDN_SYNC_INFLIGHT.add(ep_id_sync)
                        if not already_running:
                            def _bg_cdn_sync(
                                _root=srv.root, _proj=dict(proj_obj), _ep=dict(ep_obj),
                                _src=abs_path, _st=dict(st_cfg), _eid=ep_id_sync,
                            ) -> None:
                                try:
                                    from filmkit import video as _vid_mod
                                    ff_bin = _vid_mod.find_ffmpeg(None)
                                    media_cdn.sync_episode_to_cdn(_root, _proj, _ep, _src, _st, ffmpeg=ff_bin)
                                    try:
                                        studio.update_episode(_eid)
                                    except Exception:
                                        pass
                                except Exception:
                                    pass
                                finally:
                                    with _CDN_SYNC_INFLIGHT_LOCK:
                                        _CDN_SYNC_INFLIGHT.discard(_eid)

                            threading.Thread(target=_bg_cdn_sync, daemon=True, name=f"cdn-sync-{ep_id_sync[:8]}").start()
                        cdn_sync_scheduled = True
        except Exception:
            cdn_sync_scheduled = False
        if isinstance(res, dict):
            res = {**res, "cdn_sync_scheduled": cdn_sync_scheduled}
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

    from filmkit.serve.routes_batch_ops import register_batch_ops_routes

    batch_coord, batch_animate_episode, batch_upscale_episode = register_batch_ops_routes(
        router,
        srv,
        studio,
        {
            "_append_continuity_hint": _append_continuity_hint,
            "_guard_qc_failed_shots": _guard_qc_failed_shots,
            "_is_comfy_ready": _is_comfy_ready,
            "_maybe_capture_voice_anchor": _maybe_capture_voice_anchor,
            "_resolve_h3_worker_hosts": _resolve_h3_worker_hosts,
            "_resolve_shot_cast_refs": _resolve_shot_cast_refs,
            "_resolve_shot_engine_for": _resolve_shot_engine_for,
            "_resolve_shot_scene_and_last_frame": _resolve_shot_scene_and_last_frame,
            "_resolve_worker_hosts": _resolve_worker_hosts,
            "_save_preview": _save_preview,
            "_with_compute_channel": _with_compute_channel,
        },
    )

    from filmkit.serve.routes_admin import register_admin_routes
    from filmkit.serve.routes_compute import register_compute_routes
    from filmkit.serve.routes_continuity import register_continuity_routes
    from filmkit.serve.routes_optimization import register_optimization_routes
    from filmkit.serve.routes_publish import register_publish_routes
    from filmkit.serve.routes_qc_storage import register_qc_storage_routes
    from filmkit.serve.routes_script_review import register_script_review_routes
    from filmkit.serve.routes_series_workflow import register_series_workflow_routes
    from filmkit.serve.routes_timeline import register_timeline_routes
    from filmkit.serve.routes_v3_frontier import register_v3_frontier_routes

    register_compute_routes(router, srv, studio, _require_admin_user)
    register_publish_routes(router, srv, studio)
    register_continuity_routes(router, studio)
    from filmkit.serve.screenings import register_studio_screenings

    register_studio_screenings(router, srv, studio, _ensure_project_access)
    register_script_review_routes(router, srv, studio, ensure_project_access=_ensure_project_access)
    register_qc_storage_routes(router, srv, studio, _guard_qc_failed_shots)
    register_timeline_routes(router, srv, studio)
    register_admin_routes(router, srv, studio)
    register_optimization_routes(router, srv, studio, batch_animate_fn=batch_animate_episode, batch_coord=batch_coord,
                                 ensure_project_access=_ensure_project_access)
    register_v3_frontier_routes(router, srv, studio, _read_upload, _safe_suffix)
    register_series_workflow_routes(router, srv, studio, batch_upscale_episode, _read_upload, _safe_suffix)

    return router
