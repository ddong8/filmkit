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
    PublishSeriesScheduleReq,
)
from filmkit.serve.studio_store import StudioStore
from pydantic import BaseModel as _OverseasBaseModel


class OverseasDubReq(_OverseasBaseModel):
    target_lang: str = "en"
    srt_text: str = ""
    use_llm: bool = True
    render_video: bool = False
    enable_lip_sync: bool = False
    per_shot_lip_sync: bool = True
    burn_subtitles: bool = True


class PublishAgentMetricEntry(_OverseasBaseModel):
    project_id: str = ""
    episode_id: str = ""
    platform: str
    views: int = 0
    hook_3s_rate: float = 0.0
    retention_30s_rate: float = 0.0
    completion_rate: float = 0.0
    avg_watch_sec: float = 0.0
    likes: int = 0
    shares: int = 0
    comments: int = 0
    note: str = ""


class PublishAgentMetricsReportReq(_OverseasBaseModel):
    agent_id: str = "local-agent"
    items: list[PublishAgentMetricEntry] = []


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
    # v6.0.0：心跳与登录指令同步持久化到 DB 内部状态键，确保零停机滚动更新及多副本切换期间零丢失。
    _AGENT_STATE_KEY = "_internal_publish_agent_state"
    agent_state: dict[str, Any] = {"heartbeat": None, "pending_logins": []}
    agent_lock = threading.Lock()
    AGENT_ONLINE_SEC = 60.0
    PUBLISH_ACTIVE = ("dispatched", "downloading", "uploading", "awaiting_user")
    from filmkit.publish.packager import PLATFORMS as PLATFORMS_META

    def _load_persisted_agent_state() -> dict[str, Any]:
        try:
            with studio._lock:
                row = studio._conn.execute(
                    "SELECT value_json FROM settings WHERE key = ?", (_AGENT_STATE_KEY,)
                ).fetchone()
            if row and row["value_json"]:
                data = _json.loads(row["value_json"])
                if isinstance(data, dict):
                    return {
                        "heartbeat": data.get("heartbeat"),
                        "pending_logins": list(data.get("pending_logins") or []),
                    }
        except Exception:
            pass
        return {"heartbeat": None, "pending_logins": []}

    def _save_persisted_agent_state(st_obj: dict[str, Any]) -> None:
        try:
            raw = _json.dumps(st_obj, ensure_ascii=False)
            with studio._lock:
                studio._conn.execute(
                    "INSERT INTO settings (key, value_json) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json",
                    (_AGENT_STATE_KEY, raw),
                )
                studio._conn.commit()
        except Exception:
            pass

    agent_state.update(_load_persisted_agent_state())

    def _agent_platform_logged_in(hb: dict[str, Any] | None, platform: str) -> bool:
        for p in (hb or {}).get("platforms") or []:
            if p.get("platform") == platform:
                return bool(p.get("logged_in"))
        return False

    def _pull_agent_online() -> dict[str, Any] | None:
        with agent_lock:
            persisted = _load_persisted_agent_state()
            hb_mem = agent_state.get("heartbeat")
            hb_db = persisted.get("heartbeat")
            hb = hb_db if (hb_db and (not hb_mem or float(hb_db.get("ts") or 0) >= float(hb_mem.get("ts") or 0))) else hb_mem
            agent_state["heartbeat"] = hb
        if hb and time.time() - float(hb.get("ts") or 0) < AGENT_ONLINE_SEC:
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
            cur_db = _load_persisted_agent_state()
            merged_logins = list(dict.fromkeys(list(agent_state.get("pending_logins") or []) + list(cur_db.get("pending_logins") or [])))
            agent_state["heartbeat"] = {**body.model_dump(), "ts": now}
            agent_state["pending_logins"] = []
            _save_persisted_agent_state(agent_state)
            logins = merged_logins
        return {"ok": True, "logins": logins}

    @router.post("/publish/agent/metrics-report")
    def publish_agent_metrics_report(request: Request, body: PublishAgentMetricsReportReq):
        """分发代理自动回采外部平台（视频号/抖音/小红书/B站/YouTube/TikTok）真实播放留存战报，实现零人工数据飞轮。"""
        _require_publish_agent_or_admin(request)
        if not body.items:
            raise HTTPException(status_code=400, detail="战报条目不能为空")
        saved: list[dict[str, Any]] = []
        touched_projects: set[str] = set()
        for it in body.items:
            pid = str(it.project_id or "").strip()
            eid = str(it.episode_id or "").strip()
            if not pid and eid:
                ep_row = studio.get_episode(eid)
                if ep_row:
                    pid = str(ep_row.get("project_id") or "")
            if not pid or not studio.get_project(pid):
                continue
            rec = studio.record_external_platform_metric(
                pid,
                platform=it.platform,
                episode_id=eid,
                views=it.views,
                hook_3s_rate=it.hook_3s_rate,
                retention_30s_rate=it.retention_30s_rate,
                completion_rate=it.completion_rate,
                avg_watch_sec=it.avg_watch_sec,
                likes=it.likes,
                shares=it.shares,
                comments=it.comments,
                note=it.note or f"agent:{body.agent_id}",
            )
            saved.append(rec)
            touched_projects.add(pid)
        now_ts = time.time()
        try:
            studio.set_shared_runtime_kv(
                "publish_agent_metrics_sync",
                {
                    "agent_id": body.agent_id,
                    "synced_at": now_ts,
                    "saved_count": len(saved),
                    "projects": sorted(touched_projects),
                },
            )
        except Exception:
            pass
        return {
            "ok": True,
            "agent_id": body.agent_id,
            "saved_count": len(saved),
            "projects_updated": sorted(touched_projects),
            "synced_at": now_ts,
        }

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
            "collection_name": j.get("collection_name") or "",
            "auto_submit": bool(j.get("auto_submit", False)),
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
            "patchright": False,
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
            agent_info["patchright"] = bool(res.get("patchright"))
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

    @router.get("/publish/cookie-health")
    def get_publish_cookie_health():
        """汇总本机 Mac 分发代理各平台 Cookie / OAuth 令牌有效期与预警，提前提醒续登。"""
        info = get_publish_platforms()
        agent_info = info["agent"]
        items: list[dict[str, Any]] = []
        warnings: list[str] = []
        for p in info["platforms"]:
            st = p.get("agent_status") or {}
            health = str(st.get("cookie_health") or ("healthy" if st.get("logged_in") else "missing"))
            age_days = st.get("cookie_age_days")
            exp_hrs = st.get("expires_in_hours")
            engine = str(st.get("engine") or p.get("adapter") or "")
            logged_in = bool(st.get("logged_in"))
            items.append({
                "platform": p["id"],
                "name": p["name"],
                "logged_in": logged_in,
                "cookie_health": health,
                "cookie_age_days": age_days,
                "expires_in_hours": exp_hrs,
                "engine": engine,
                "note": str(st.get("note") or ""),
            })
            if agent_info.get("online"):
                if health == "expired":
                    warnings.append(f"{p['name']} 登录态已过期，请重新扫码/刷新令牌")
                elif health == "expiring":
                    warnings.append(f"{p['name']} 登录态即将到期（建议提前扫码续期，避免排期中断）")
        return {
            "agent_online": bool(agent_info.get("online")),
            "patchright": bool(agent_info.get("patchright")),
            "platforms": items,
            "warnings": warnings,
        }

    @router.post("/publish/agent/login")
    def trigger_publish_agent_login(body: PublishAgentLoginReq):
        from filmkit.publish.packager import PLATFORMS

        if body.platform not in PLATFORMS:
            raise HTTPException(status_code=400, detail=f"不支持的平台: {body.platform}")
        if _pull_agent_online():
            with agent_lock:
                if body.platform not in agent_state["pending_logins"]:
                    agent_state["pending_logins"].append(body.platform)
                _save_persisted_agent_state(agent_state)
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
            col_name = str(body.collection_name or "").strip()
            auto_sub = bool(body.auto_submit)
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
                    collection_name=col_name or prev_job.get("collection_name") or "",
                    auto_submit=auto_sub,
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
                    collection_name=col_name,
                    auto_submit=auto_sub,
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
                    collection_name=col_name,
                    auto_submit=auto_sub,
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
            "collection_name": j.get("collection_name") or "",
            "auto_submit": bool(j.get("auto_submit", False)),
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

    @router.post("/projects/{pid}/publish/batch-series")
    def batch_schedule_project_series(pid: str, request: Request, body: PublishSeriesScheduleReq):
        """整剧一键定时排期连发：按集数顺序错峰排期生成全集多平台差异化发布包（合集绑定 + 可选自动排队分发）。"""
        from datetime import datetime, timedelta, timezone
        from filmkit import video as vid
        from filmkit.publish.packager import (
            PLATFORMS,
            build_publish_zip,
            dedup_remux_video,
            extract_cover_candidates,
            generate_platform_copy,
            resolve_episode_video,
        )
        from filmkit.serve.routes_public import _extract_episode_num

        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        selected = [p for p in (body.platforms or []) if p in PLATFORMS]
        if not selected:
            raise HTTPException(status_code=400, detail="请至少选择一个目标发布平台")

        all_eps = studio.list_episodes(pid)
        wanted_ids = set(body.episode_ids or [])
        cand_eps = [e for e in all_eps if (not wanted_ids or e["id"] in wanted_ids)]
        # 按自然集数升序排期
        cand_eps.sort(key=lambda e: (_extract_episode_num(str(e.get("slug") or ""), str(e.get("title") or ""), 999), str(e.get("slug") or "")))

        ready_eps: list[tuple[dict[str, Any], Path]] = []
        skipped_eps: list[dict[str, str]] = []
        for ep in cand_eps:
            last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
            vp = resolve_episode_video(srv.root, proj, ep, last_task)
            if vp and vp.is_file():
                ready_eps.append((ep, vp))
            else:
                skipped_eps.append({"episode_id": ep["id"], "title": ep["title"], "reason": "尚未渲染成片"})

        if not ready_eps:
            raise HTTPException(status_code=400, detail="该项目所选剧集均尚未生成成片 MP4，无法排期发布")

        base_dt: datetime | None = None
        if (body.start_at or "").strip():
            try:
                base_dt = datetime.fromisoformat(body.start_at.strip().replace("Z", "+00:00"))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"排期起始时间格式无效（需 ISO 8601）：{e}") from e
        elif float(body.interval_hours or 0.0) > 0:
            # 未指定起始时间但设置了错峰间隔时，默认从 5 小时后起步（同时满足 B站 >=4h 定时要求）
            tz_cn = timezone(timedelta(hours=8))
            base_dt = (datetime.now(tz_cn) + timedelta(hours=5)).replace(minute=0, second=0, microsecond=0)

        st_cfg = studio.get_settings()
        mode = body.mode if body.mode in ("draft", "publish") else (st_cfg.get("publish_default_mode") or "draft")
        enable_dedup = bool(st_cfg.get("publish_dedup_remux", True))
        col_name = (body.collection_name or proj.get("name") or "").strip()[:80]
        auto_sub = bool(body.auto_submit)
        interval_h = max(0.0, float(body.interval_hours or 0.0))

        ffmpeg = vid.find_ffmpeg(None)
        ffprobe = vid.find_ffprobe(ffmpeg)

        all_jobs: list[dict[str, Any]] = []
        dispatched_jobs: list[dict[str, Any]] = []
        dispatch_errors: list[dict[str, Any]] = []
        schedule_plan: list[dict[str, Any]] = []

        for idx_ep, (ep, vp) in enumerate(ready_eps):
            eid = ep["id"]
            shots = studio.list_shots(eid)
            slug_name = f"{proj['slug']}_{ep['slug']}"
            pub_root = (srv.root / "films" / slug_name / "publish").resolve()
            covers_dir = pub_root / "covers"
            cover_paths = extract_cover_candidates(vp, covers_dir, ffmpeg=ffmpeg, ffprobe=ffprobe, count=3)
            cover_rels = [p.relative_to(srv.root.resolve()).as_posix() for p in cover_paths]
            default_cover_rel = cover_rels[0] if cover_rels else ""
            copies = generate_platform_copy(proj, ep, shots, selected, st_cfg)

            sched_iso = ""
            if base_dt is not None:
                dt_ep = base_dt + timedelta(hours=interval_h * idx_ep)
                sched_iso = dt_ep.isoformat(timespec="seconds")

            existing = {
                j["platform"]: j
                for j in studio.list_publish_jobs(episode_id=eid)
                if j.get("status") == "prepared"
            }
            ep_jobs: list[dict[str, Any]] = []
            for idx_p, plat in enumerate(selected):
                plat_dir = pub_root / plat
                dst_mp4 = plat_dir / f"{slug_name}_{plat}.mp4"
                remux_info = dedup_remux_video(
                    vp, dst_mp4, plat, slug_name,
                    ffmpeg=ffmpeg, ffprobe=ffprobe, enable_dedup=enable_dedup,
                )
                vid_rel = dst_mp4.relative_to(srv.root.resolve()).as_posix()
                pick_cover = cover_rels[idx_p % len(cover_rels)] if cover_rels else default_cover_rel
                cp = copies.get(plat) or {"title": ep["title"], "description": ep.get("story_text") or "", "tags": []}
                plat_sched = sched_iso if PLATFORMS[plat].get("supports_schedule", False) else ""

                prev = existing.get(plat)
                if prev and not body.force_copy:
                    job = studio.update_publish_job(
                        prev["id"],
                        mode=mode,
                        title=prev["title"] or cp["title"],
                        description=prev["description"] or cp["description"],
                        tags=prev["tags"] or cp["tags"],
                        cover_path=prev["cover_path"] or pick_cover,
                        video_path=vid_rel,
                        video_sha256=remux_info["sha256"],
                        scheduled_at=plat_sched,
                        collection_name=col_name,
                        auto_submit=auto_sub,
                    )
                elif prev:
                    job = studio.update_publish_job(
                        prev["id"],
                        mode=mode,
                        title=cp["title"],
                        description=cp["description"],
                        tags=cp["tags"],
                        cover_path=pick_cover,
                        video_path=vid_rel,
                        video_sha256=remux_info["sha256"],
                        scheduled_at=plat_sched,
                        collection_name=col_name,
                        auto_submit=auto_sub,
                    )
                else:
                    job = studio.create_publish_job(
                        project_id=pid,
                        episode_id=eid,
                        platform=plat,
                        mode=mode,
                        title=cp["title"],
                        description=cp["description"],
                        tags=cp["tags"],
                        cover_path=pick_cover,
                        video_path=vid_rel,
                        video_sha256=remux_info["sha256"],
                        scheduled_at=plat_sched,
                        collection_name=col_name,
                        auto_submit=auto_sub,
                    )
                if job:
                    ep_jobs.append(job)
                    all_jobs.append(job)
                    if body.auto_dispatch:
                        try:
                            dispatched_jobs.append(_dispatch_single_publish_job(job["id"], request, force=False))
                        except HTTPException as he:
                            dispatch_errors.append({
                                "episode_id": eid, "job_id": job["id"], "platform": plat, "detail": he.detail,
                            })

            if ep_jobs:
                zip_path = pub_root / f"{slug_name}_publish_bundle.zip"
                build_publish_zip(srv.root, ep_jobs, zip_path)
            schedule_plan.append({
                "episode_id": eid,
                "title": ep["title"],
                "scheduled_at": sched_iso,
                "job_count": len(ep_jobs),
            })

        return {
            "project_id": pid,
            "collection_name": col_name,
            "scheduled_episodes": len(ready_eps),
            "skipped_episodes": skipped_eps,
            "schedule_plan": schedule_plan,
            "total_jobs": len(all_jobs),
            "dispatched_count": len(dispatched_jobs),
            "errors": dispatch_errors,
            "jobs": all_jobs,
        }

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

    # ---------- v6.0.0/v6.1.0 多语种一键出海译制（接入 filmkit/publish/overseas_dub.py）----------
    @router.get("/publish/overseas/languages")
    def list_overseas_dub_languages():
        from filmkit.publish.overseas_dub import LANG_SPEAKING_BUDGET

        return {
            "languages": [
                {"code": code, **meta}
                for code, meta in LANG_SPEAKING_BUDGET.items()
            ]
        }

    @router.post("/episodes/{eid}/overseas-dub")
    def generate_episode_overseas_dub(eid: str, body: OverseasDubReq | None = None):
        from filmkit.publish.overseas_dub import (
            LANG_SPEAKING_BUDGET,
            DubCue,
            export_localized_package,
            measure_cue_pace,
            parse_srt,
            synthesize_overseas_dub_video,
        )

        req_b = body or OverseasDubReq()
        lang = str(req_b.target_lang or "en").strip().lower()
        if lang not in LANG_SPEAKING_BUDGET:
            raise HTTPException(
                status_code=400,
                detail=f"不支持的目标语种: {lang}（可选: {', '.join(sorted(LANG_SPEAKING_BUDGET))}）",
            )
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")

        cues: list[DubCue] = []
        if req_b.srt_text.strip():
            cues = parse_srt(req_b.srt_text)
        else:
            shots = studio.list_shots(eid)
            cursor = 0.0
            for idx, s in enumerate(shots, 1):
                dur = max(0.8, float(s.get("duration") or 3.5))
                txt = str(s.get("subtitle") or s.get("dialogue") or "").strip()
                if txt:
                    cast_list = list(s.get("cast") or [])
                    cues.append(
                        DubCue(
                            idx=len(cues) + 1,
                            start_sec=round(cursor, 3),
                            end_sec=round(cursor + dur, 3),
                            source_text=txt,
                            speaker=str(cast_list[0]) if cast_list else "",
                        )
                    )
                cursor += dur
        if not cues:
            raise HTTPException(status_code=400, detail="当前剧集没有可译制的对白或字幕条目")

        st_cfg = studio.get_settings()
        lang_label = LANG_SPEAKING_BUDGET[lang]["label"]
        translation_mode = "template_passthrough"

        def _translator(lines: list[str], target_code: str) -> list[str]:
            nonlocal translation_mode
            if req_b.use_llm:
                try:
                    from filmkit.serve import engines as eng_mod

                    prompt_lines = "\n".join(f"{i + 1}. {ln}" for i, ln in enumerate(lines))
                    sys_prompt = (
                        f"You are a senior short-drama localization director. Translate each numbered Chinese subtitle "
                        f"into natural, punchy spoken {lang_label} ({target_code}) that fits lip-sync speaking duration. "
                        f"Return ONLY a JSON array of strings with exact length {len(lines)}, no explanations."
                    )
                    raw_out = eng_mod.call_llm_text(
                        f"{sys_prompt}\n\nSubtitles:\n{prompt_lines}",
                        st_cfg,
                        max_tokens=2048,
                    )
                    m_start = raw_out.find("[")
                    m_end = raw_out.rfind("]")
                    if m_start >= 0 and m_end > m_start:
                        parsed = _json.loads(raw_out[m_start : m_end + 1])
                        if isinstance(parsed, list) and len(parsed) == len(lines):
                            translation_mode = "llm"
                            return [str(x or "").strip() or orig for x, orig in zip(parsed, lines)]
                except Exception:
                    pass
            return [f"[{target_code.upper()}] {ln}" for ln in lines]

        slug_name = f"{proj['slug']}_{ep['slug']}"
        out_dir = (srv.root / "films" / slug_name / "publish" / "overseas" / lang).resolve()
        pkg = export_localized_package(cues, lang, out_dir, translator=_translator)
        srt_path = Path(pkg["srt_path"])
        srt_text = srt_path.read_text(encoding="utf-8") if srt_path.is_file() else ""
        parsed_out = parse_srt(srt_text)

        localized_cues: list[DubCue] = []
        cue_items = []
        for orig_c, loc_c in zip(cues, parsed_out):
            rate, over = measure_cue_pace(loc_c.source_text, max(0.35, orig_c.end_sec - orig_c.start_sec), lang)
            localized_cues.append(
                DubCue(
                    idx=orig_c.idx,
                    start_sec=orig_c.start_sec,
                    end_sec=orig_c.end_sec,
                    source_text=orig_c.source_text,
                    target_text=loc_c.source_text,
                    speaker=orig_c.speaker,
                    pace_ratio=rate,
                    over_budget=over,
                )
            )
            cue_items.append({
                "idx": orig_c.idx,
                "start_sec": orig_c.start_sec,
                "end_sec": orig_c.end_sec,
                "speaker": orig_c.speaker,
                "source_text": orig_c.source_text,
                "target_text": loc_c.source_text,
                "pace_ratio": rate,
                "over_budget": over,
            })

        dubbed_video_url = ""
        lip_synced = False
        video_note = ""
        if req_b.render_video:
            final_mp4 = (srv.root / "films" / slug_name / f"{slug_name}_final.mp4").resolve()
            if not final_mp4.is_file():
                raise HTTPException(status_code=400, detail="当前剧集尚未合成正片，请先合成成片后再压制外语配音成片")

            lip_runner = None
            lip_sync_provider = ""
            if req_b.enable_lip_sync:
                from filmkit.serve.engine_adapters.lipsync_cloud import resolve_cloud_lipsync_config, run_cloud_lipsync

                if str(st_cfg.get("comfy_host") or "").strip():
                    lip_sync_provider = "comfy_infinitetalk"

                    def _run_lip_local(src_v: Path, dub_wav: Path, _lc: str) -> Path:
                        from filmkit.serve import engines as eng_mod

                        lip_out = out_dir / f"lipsynced_{lang}_{uuid.uuid4().hex[:6]}.mp4"
                        eng_mod.lipsync_shot_video(
                            src_v, dub_wav, ep.get("aspect") or "vertical", st_cfg, lip_out, is_image=False,
                        )
                        return lip_out

                    lip_runner = _run_lip_local
                elif resolve_cloud_lipsync_config(st_cfg) is not None:
                    cloud_cfg = resolve_cloud_lipsync_config(st_cfg) or {}
                    lip_sync_provider = str(cloud_cfg.get("provider") or "cloud_lipsync")

                    def _run_lip_cloud(src_v: Path, dub_wav: Path, _lc: str) -> Path:
                        lip_out = out_dir / f"lipsynced_{lang}_{uuid.uuid4().hex[:6]}.mp4"
                        run_cloud_lipsync(src_v, dub_wav, lip_out, lang=_lc, settings=st_cfg)
                        return lip_out

                    lip_runner = _run_lip_cloud
                else:
                    video_note = "已勾选对口型但未检测到本地 GPU 或云端对口型配置，已自动降级为外语配音成片"

            lip_synced_segments = 0
            try:
                vid_pkg = synthesize_overseas_dub_video(
                    final_mp4,
                    localized_cues,
                    lang,
                    out_dir,
                    srt_path=srt_path,
                    lip_sync_runner=lip_runner,
                    per_shot_lip_sync=bool(req_b.per_shot_lip_sync),
                    burn_subtitles=bool(req_b.burn_subtitles),
                )
                dubbed_video_url = f"/api/studio/episodes/{eid}/overseas-dub/{lang}/video"
                lip_synced = bool(vid_pkg.get("lip_synced"))
                lip_synced_segments = int(vid_pkg.get("lip_synced_segments") or 0)
            except Exception as exc:
                video_note = f"外语配音成片压制失败（字幕已保存）: {str(exc)[:180]}"

        return {
            "episode_id": eid,
            "target_lang": lang,
            "language_label": lang_label,
            "translation_mode": translation_mode,
            "cue_count": pkg["cue_count"],
            "over_budget_count": pkg["over_budget_count"],
            "srt_url": f"/api/studio/episodes/{eid}/overseas-dub/{lang}/srt",
            "dubbed_video_url": dubbed_video_url,
            "lip_synced": lip_synced,
            "lip_sync_provider": lip_sync_provider if req_b.render_video else "",
            "lip_synced_segments": lip_synced_segments if req_b.render_video else 0,
            "video_note": video_note,
            "srt_text": srt_text,
            "cues": cue_items,
        }

    @router.get("/episodes/{eid}/overseas-dub/{lang}/srt")
    def download_episode_overseas_srt(eid: str, lang: str):
        from filmkit.publish.overseas_dub import LANG_SPEAKING_BUDGET

        code = str(lang or "").strip().lower()
        if code not in LANG_SPEAKING_BUDGET:
            raise HTTPException(status_code=400, detail="非法语种代码")
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        slug_name = f"{proj['slug']}_{ep['slug']}"
        srt_p = (srv.root / "films" / slug_name / "publish" / "overseas" / code / f"subtitles_{code}.srt").resolve()
        if not is_path_under(srt_p, srv.root) or not srt_p.is_file():
            raise HTTPException(status_code=404, detail="尚未生成该语种译制字幕，请先执行一键出海译制")
        return FileResponse(
            path=str(srt_p),
            media_type="text/plain; charset=utf-8",
            filename=f"{slug_name}_{code}.srt",
        )

    @router.get("/episodes/{eid}/overseas-dub/{lang}/video")
    def download_episode_overseas_video(eid: str, lang: str):
        from filmkit.publish.overseas_dub import LANG_SPEAKING_BUDGET

        code = str(lang or "").strip().lower()
        if code not in LANG_SPEAKING_BUDGET:
            raise HTTPException(status_code=400, detail="非法语种代码")
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        slug_name = f"{proj['slug']}_{ep['slug']}"
        vid_p = (srv.root / "films" / slug_name / "publish" / "overseas" / code / f"dubbed_{code}.mp4").resolve()
        if not is_path_under(vid_p, srv.root) or not vid_p.is_file():
            raise HTTPException(status_code=404, detail="尚未压制该语种配音成片")
        return FileResponse(
            path=str(vid_p),
            media_type="video/mp4",
            filename=f"{slug_name}_{code}_dubbed.mp4",
        )
