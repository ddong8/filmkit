"""多平台视频分发中心路由（一期差异化包装 + 二期本机 Mac 分发代理拉/推桥接）。"""
from __future__ import annotations

import hmac
import json as _json
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from filmkit.serve.security import is_path_under, is_trusted_proxy_ip, validate_outbound_url
from filmkit.serve.studio_schemas import (
    PublishAgentClaimReq,
    PublishAgentHeartbeatReq,
    PublishAgentLoginReq,
    PublishAgentReportReq,
    PublishBatchDispatchReq,
    PublishDispatchReq,
    PublishJobPatchReq,
    PublishPrepareReq,
)
from filmkit.serve.studio_store import StudioStore


def register_publish_routes(router: APIRouter, srv: Any, studio: StudioStore) -> None:
    def _agent_request(
        method: str,
        path: str,
        st_cfg: dict[str, Any],
        payload: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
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
