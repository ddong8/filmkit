"""本机 Mac 多平台视频分发轻量 HTTP 代理 (filmkit-publisher):
- 运行在用户本机 Mac（真实家庭宽带 IP + 本机 Google Chrome / biliup，Cookie 永不上传公网集群）
- 支持直接接收本地文件路径或从远程 Studio URL 下载成片/封面到 ~/.filmkit/publish_staging/
- 可选 --tunnel 启动 Cloudflare 临时加密隧道，让线上 https://mem.ihasy.com/studio 直接派发任务到本机 Mac
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from .adapters import (
    DEFAULT_PROFILES_ROOT,
    detect_platform_status,
    find_biliup_binary,
    find_chrome_binary,
    launch_interactive_login,
    publish_via_biliup,
    publish_via_playwright,
    publish_via_youtube_api,
)
from .packager import PLATFORM_ORDER, PLATFORMS

_TOKEN_FILE = Path.home() / ".secrets" / "filmkit_publish_token"
_STAGING_ROOT = Path.home() / ".filmkit" / "publish_staging"


def resolve_agent_token(explicit: str | None = None) -> str:
    if explicit is not None and explicit.strip():
        return explicit.strip()
    env = (os.getenv("FILMKIT_PUBLISH_TOKEN") or "").strip()
    if env:
        return env
    if _TOKEN_FILE.is_file():
        tok = _TOKEN_FILE.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(24)
    _TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    _TOKEN_FILE.write_text(tok + "\n", encoding="utf-8")
    try:
        os.chmod(_TOKEN_FILE, 0o600)
    except OSError:
        pass
    return tok


class DispatchJobReq(BaseModel):
    job_id: str = ""
    platform: str
    mode: str = "draft"  # draft | publish
    title: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    scheduled_at: str = ""
    video_path: str = ""
    video_url: str = ""
    cover_path: str = ""
    cover_url: str = ""
    download_headers: dict[str, str] = Field(default_factory=dict)
    bilibili_tid: str = "183"


def _download_media(url: str, dst: Path, headers: dict[str, str] | None = None) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    req_headers = {"User-Agent": "filmkit-publisher/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=300) as r:
        tmp = dst.with_suffix(dst.suffix + ".part")
        with open(tmp, "wb") as f:
            shutil.copyfileobj(r, f, length=1024 * 512)
        os.replace(tmp, dst)
    return dst


def create_publisher_app(
    *,
    token: str = "",
    profiles_root: Path | None = None,
    staging_root: Path | None = None,
    adapter_override: dict[str, Any] | None = None,
) -> FastAPI:
    app = FastAPI(title="filmkit 本机多平台分发代理", version="1.0.0")
    prof_root = Path(profiles_root or DEFAULT_PROFILES_ROOT)
    stage_root = Path(staging_root or _STAGING_ROOT)
    prof_root.mkdir(parents=True, exist_ok=True)
    stage_root.mkdir(parents=True, exist_ok=True)

    jobs: dict[str, dict[str, Any]] = {}
    confirm_events: dict[str, threading.Event] = {}
    lock = threading.RLock()

    def require_token(request: Request):
        if not token:
            return
        auth = (request.headers.get("authorization") or "").strip()
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), token):
            return
        raise HTTPException(status_code=401, detail="本机分发代理鉴权失败，请核对 publish_agent_token")

    @app.get("/health")
    def health():
        import importlib.util
        return {
            "ok": True,
            "service": "filmkit-publisher",
            "playwright": bool(importlib.util.find_spec("playwright")),
            "biliup": bool(find_biliup_binary()),
            "chrome": bool(find_chrome_binary()),
            "profiles_root": str(prof_root),
            "platforms": [detect_platform_status(p, prof_root) for p in PLATFORM_ORDER],
        }

    @app.get("/platforms/status", dependencies=[Depends(require_token)])
    def platforms_status():
        return {"platforms": [detect_platform_status(p, prof_root) for p in PLATFORM_ORDER]}

    @app.post("/platforms/{platform}/login", dependencies=[Depends(require_token)])
    def trigger_login(platform: str):
        if platform not in PLATFORMS:
            raise HTTPException(status_code=404, detail=f"不支持的平台: {platform}")
        try:
            return launch_interactive_login(platform, profiles_root=prof_root)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    @app.get("/jobs", dependencies=[Depends(require_token)])
    def list_jobs():
        with lock:
            items = sorted(jobs.values(), key=lambda x: x["created_at"], reverse=True)
            return {"jobs": [dict(x) for x in items[:50]]}

    @app.get("/jobs/{job_id}", dependencies=[Depends(require_token)])
    def get_job(job_id: str):
        with lock:
            j = jobs.get(job_id)
            if not j:
                raise HTTPException(status_code=404, detail="分发任务不存在")
            return {"job": dict(j)}

    @app.post("/jobs/{job_id}/confirm", dependencies=[Depends(require_token)])
    def confirm_job(job_id: str):
        ev = confirm_events.get(job_id)
        if ev:
            ev.set()
        with lock:
            j = jobs.get(job_id)
            if not j:
                raise HTTPException(status_code=404, detail="分发任务不存在")
            j["logs"].append(f"[{time.strftime('%H:%M:%S')}] 收到用户继续确认信号")
            j["updated_at"] = time.time()
            return {"job": dict(j)}

    @app.post("/jobs", status_code=201, dependencies=[Depends(require_token)])
    def submit_job(body: DispatchJobReq):
        if body.platform not in PLATFORMS:
            raise HTTPException(status_code=400, detail=f"不支持的平台: {body.platform}")
        if not body.video_path and not body.video_url:
            raise HTTPException(status_code=400, detail="必须提供 video_path 或 video_url")
        jid = (body.job_id or "").strip() or f"pub_{uuid.uuid4().hex[:10]}"
        now = time.time()
        state: dict[str, Any] = {
            "id": jid,
            "platform": body.platform,
            "mode": body.mode if body.mode in ("draft", "publish") else "draft",
            "title": body.title,
            "status": "queued",
            "published_url": "",
            "screenshot_path": "",
            "error": "",
            "logs": [f"[{time.strftime('%H:%M:%S')}] 任务已接收 ({PLATFORMS[body.platform]['name']}, mode={body.mode})"],
            "created_at": now,
            "updated_at": now,
        }
        ev = threading.Event()
        with lock:
            jobs[jid] = state
            confirm_events[jid] = ev

        def _log(msg: str):
            with lock:
                state["logs"].append(f"[{time.strftime('%H:%M:%S')}] {msg}")
                state["updated_at"] = time.time()

        def _set_status(st_name: str, msg: str = ""):
            with lock:
                state["status"] = st_name
                if msg:
                    state["logs"].append(f"[{time.strftime('%H:%M:%S')}] {msg}")
                state["updated_at"] = time.time()

        def _worker():
            try:
                job_dir = stage_root / jid
                job_dir.mkdir(parents=True, exist_ok=True)
                vpath: Path | None = None
                if body.video_path and Path(body.video_path).is_file():
                    vpath = Path(body.video_path).resolve()
                elif body.video_url:
                    _set_status("downloading", f"正在从演播台拉取成片至本机缓存…")
                    vpath = _download_media(body.video_url, job_dir / f"{body.platform}.mp4", body.download_headers)
                if not vpath or not vpath.is_file():
                    raise RuntimeError("无法获取待发布视频文件")

                cpath: Path | None = None
                if body.cover_path and Path(body.cover_path).is_file():
                    cpath = Path(body.cover_path).resolve()
                elif body.cover_url:
                    try:
                        cpath = _download_media(body.cover_url, job_dir / "cover.jpg", body.download_headers)
                    except Exception as ce:
                        _log(f"封面拉取跳过：{ce}")

                payload = body.model_dump()
                payload["id"] = jid
                _set_status("uploading", f"开始执行 {PLATFORMS[body.platform]['name']} 适配器…")

                if adapter_override and body.platform in adapter_override:
                    res = adapter_override[body.platform](payload, vpath, cpath, on_log=_log, on_status=_set_status)
                else:
                    adapter_kind = PLATFORMS[body.platform]["adapter"]
                    if adapter_kind == "biliup":
                        res = publish_via_biliup(payload, vpath, cpath, profiles_root=prof_root, on_log=_log)
                    elif adapter_kind == "youtube_api":
                        res = publish_via_youtube_api(payload, vpath, cpath, profiles_root=prof_root, on_log=_log)
                    else:
                        res = publish_via_playwright(
                            body.platform,
                            payload,
                            vpath,
                            cpath,
                            profiles_root=prof_root,
                            on_log=_log,
                            on_status=_set_status,
                            confirm_event=ev,
                        )
                with lock:
                    state["status"] = res.get("status") or "draft_saved"
                    state["published_url"] = res.get("published_url") or ""
                    state["screenshot_path"] = res.get("screenshot_path") or ""
                    state["updated_at"] = time.time()
            except Exception as e:
                with lock:
                    state["status"] = "failed"
                    state["error"] = str(e)
                    state["logs"].append(f"[{time.strftime('%H:%M:%S')}] 失败: {e}")
                    state["updated_at"] = time.time()

        threading.Thread(target=_worker, daemon=True).start()
        return {"job": dict(state)}

    return app


def run_publisher_agent(host: str = "127.0.0.1", port: int = 8776, *, with_tunnel: bool = False):
    tok = resolve_agent_token()
    app = create_publisher_app(token=tok)
    tunnel_proc = None
    tunnel_url = ""
    if with_tunnel:
        if not shutil.which("cloudflared"):
            print("  ! 未找到 cloudflared，跳过隧道（仅本地监听）", flush=True)
        else:
            log_file = Path("/tmp/filmkit_publisher_tunnel.log")
            fh = open(log_file, "w")
            tunnel_proc = subprocess.Popen(
                ["cloudflared", "tunnel", "--url", f"http://{host}:{port}", "--no-autoupdate"],
                stdout=fh,
                stderr=subprocess.STDOUT,
            )
            for _ in range(25):
                txt = log_file.read_text(errors="ignore")
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", txt)
                if m:
                    tunnel_url = m.group(0)
                    break
                time.sleep(1.0)
    print(f"=== filmkit 本机多平台分发代理已启动 ===", flush=True)
    print(f"  本地地址: http://{host}:{port}", flush=True)
    if tunnel_url:
        print(f"  加密隧道: {tunnel_url}  (填到线上演播台「引擎设置 -> 本机分发代理地址」)", flush=True)
    print(f"  鉴权 Token 文件: {_TOKEN_FILE}", flush=True)
    print(f"  Bearer Token: {tok}", flush=True)
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        if tunnel_proc:
            tunnel_proc.terminate()
