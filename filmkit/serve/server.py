"""Web 后端服务(FastAPI + Uvicorn + Pydantic):
提供口令鉴权、Gemini AI 分镜生成、Google Flow 素材上传、任务队列调度、SSE 实时日志、Range 视频流及 React 前端托管。
"""
import asyncio
import base64
import email.utils
import gzip
import hashlib
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import socket
import threading
import time
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from filmkit.serve.cluster_coord import ClusterCoordinator, ClusterSSEHub
from filmkit.serve.compute import ColabComputeManager
from filmkit.serve.gpu_pool import GpuPoolMonitor
from filmkit.serve.metrics import MetricsRegistry
from filmkit.serve.pg_compat import effective_database_url
from filmkit.serve.scheduler import Scheduler
from filmkit.serve.security import (
    LoginRateLimiter,
    derive_session_hmac_key,
    is_https_request,
    is_path_under,
    is_trusted_proxy_ip,
    safe_resolve_under,
    save_upload_streaming,
    validate_outbound_url,
)
from filmkit.serve.store import TaskStore
from filmkit.serve.routes_public import create_public_router
from filmkit.serve.studio_api import create_studio_router
from filmkit.serve.studio_store import StudioStore

_ID = re.compile(r"^[0-9a-f]{8,}$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")
_AUTH_SECRET_FILE = Path.home() / ".secrets" / "filmkit_web_password"
_MAX_UPLOAD_BYTES = 500 * 1024 * 1024
_SESSION_TTL = 30 * 86400

_CTYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
}


def _safe_slug(text: str, fallback: str = "item") -> str:
    cleaned = _SAFE_NAME.sub("_", (text or "").strip()).strip("._")
    return cleaned or fallback


def _resolve_auth_password(explicit: str | None = None) -> str:
    if explicit is not None:
        return explicit.strip()
    env = (os.getenv("FILMKIT_WEB_PASSWORD") or "").strip()
    if env:
        return env
    if _AUTH_SECRET_FILE.is_file():
        return _AUTH_SECRET_FILE.read_text(encoding="utf-8").strip()
    return ""


def _split_configs(text: str):
    import yaml
    try:
        raw_docs = list(yaml.safe_load_all(text))
    except yaml.YAMLError as e:
        return None, f"config 不是合法 yaml: {e}"
    docs, empty = [], 0
    for d in raw_docs:
        if not d or not isinstance(d, dict):
            continue
        shots = d.get("shots")
        if not shots:
            return None, "config 里必须有非空的 shots 列表"
        title = str(d.get("title") or "").strip()
        empty += 1
        if not title:
            return None, f"第 {empty} 份配置缺 title"
        docs.append((title, d))
    if not docs:
        return None, "config 为空或没有有效的 shots"
    return docs, None


def _doc_config_text(doc: dict[str, Any]) -> str:
    import yaml
    return yaml.safe_dump(doc, allow_unicode=True, sort_keys=False)


def _inspect_storyboard(root: Path, yaml_text: str) -> dict[str, Any]:
    import yaml
    data = yaml.safe_load(yaml_text) or {}
    if not isinstance(data, dict):
        raise ValueError("YAML 顶层必须是对象")
    title = str(data.get("title") or "").strip()
    engine = str(data.get("engine") or "h3")
    style = str(data.get("style") or "")
    shots = []
    for idx, s in enumerate(data.get("shots") or [], 1):
        if not isinstance(s, dict):
            continue
        if s.get("clip"):
            kind, asset = "clip", str(s["clip"])
        elif s.get("image"):
            kind, asset = "image", str(s["image"])
        else:
            kind, asset = "comfy", ""
        exists = False
        if asset:
            p = Path(asset)
            resolved = p if p.is_absolute() else (root / "configs" / p).resolve()
            if not resolved.is_file():
                resolved = (root / p).resolve()
            exists = resolved.is_file()
        shots.append({
            "index": idx,
            "kind": kind,
            "asset": asset,
            "exists": exists,
            "motion": s.get("motion") or "",
            "duration": s.get("duration"),
            "cast": s.get("cast") or [],
            "dialogue": s.get("dialogue") or "",
            "subtitle": s.get("subtitle") or "",
            "prompt": s.get("prompt") or "",
        })
    return {"title": title, "engine": engine, "style": style, "shots": shots}


# 兼容导出：底层已升级为支持 PostgreSQL LISTEN/NOTIFY 跨副本中继的 ClusterSSEHub
SSEHub = ClusterSSEHub


class LoginReq(BaseModel):
    password: str
    username: str = ""


class SubmitTaskReq(BaseModel):
    config_text: str
    host: str = "local"
    workdir: str = ""
    priority: int = 0


class SubmitBatchReq(BaseModel):
    items: list[dict[str, Any]] = Field(default_factory=list)


class StoryboardGenReq(BaseModel):
    title: str = "ep01"
    topic: str = ""
    story_text: str = ""
    aspect: str = "vertical"
    engine: str = "external"
    shots: int = 8
    model: str | None = None
    characters_file: str = ""


class StoryboardParseReq(BaseModel):
    yaml: str


class SaveConfigReq(BaseModel):
    config_text: str
    title: str = ""


_COMPRESSIBLE_CTYPES = (
    "application/json",
    "text/html",
    "text/css",
    "text/plain",
    "application/javascript",
    "text/javascript",
    "image/svg+xml",
)


class _SecurityAndGZipMiddleware:
    """统一注入安全响应头，记录 Prometheus 延迟与计数指标，并对大体积文本响应做透明 GZip 压缩。"""

    def __init__(self, app, *, minimum_size: int = 1024, metrics: MetricsRegistry | None = None):
        self.app = app
        self.minimum_size = minimum_size
        self.metrics = metrics

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        t0 = time.monotonic()
        method = str(scope.get("method") or "GET")
        path = str(scope.get("path") or "")
        status_holder = [200]
        if self.metrics is not None and path != "/metrics":
            self.metrics.enter_request()

        req_headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers") or []}
        accepts_gzip = "gzip" in req_headers.get("accept-encoding", "").lower()
        # SSE 长连接与媒体流不做整包缓存压缩，确保零延迟流式推送与 Range 拖动
        skip_gzip = (
            (not accepts_gzip)
            or path in ("/api/log", "/metrics")
            or path.endswith(("/video", "/api/film", "/play", "/poster", "/backdrop", ".ts"))
        )

        def _inject_sec_headers(raw_headers: list[tuple[bytes, bytes]]) -> list[tuple[bytes, bytes]]:
            existing = {k.lower() for k, _ in raw_headers}
            out = list(raw_headers)
            for hk, hv in (
                (b"x-content-type-options", b"nosniff"),
                (b"x-frame-options", b"SAMEORIGIN"),
                (b"referrer-policy", b"strict-origin-when-cross-origin"),
                (b"permissions-policy", b"camera=(self), microphone=(self), geolocation=()"),
            ):
                if hk not in existing:
                    out.append((hk, hv))
            if path.startswith("/assets/") and b"cache-control" not in existing:
                out.append((b"cache-control", b"public, max-age=31536000, immutable"))
            return out

        try:
            if skip_gzip:
                async def send_sec(message):
                    if message["type"] == "http.response.start":
                        status_holder[0] = int(message.get("status", 200))
                        message = {**message, "headers": _inject_sec_headers(message.get("headers") or [])}
                    await send(message)

                await self.app(scope, receive, send_sec)
                return

            should_gzip = False
            start_msg: dict[str, Any] = {}
            body_chunks: list[bytes] = []

            async def send_wrapper(message):
                nonlocal should_gzip, start_msg
                if message["type"] == "http.response.start":
                    hdrs = _inject_sec_headers(message.get("headers") or [])
                    hdr_map = {k.lower(): v.decode("latin-1") for k, v in hdrs}
                    ctype = hdr_map.get(b"content-type", "").split(";", 1)[0].strip().lower()
                    has_enc = b"content-encoding" in hdr_map
                    status_code = int(message.get("status", 200))
                    status_holder[0] = status_code
                    if (
                        status_code == 200
                        and not has_enc
                        and ctype in _COMPRESSIBLE_CTYPES
                    ):
                        should_gzip = True
                        start_msg = {**message, "headers": hdrs}
                        return
                    await send({**message, "headers": hdrs})
                    return

                if message["type"] == "http.response.body":
                    if not should_gzip:
                        await send(message)
                        return
                    chunk = message.get("body") or b""
                    if chunk:
                        body_chunks.append(chunk)
                    if message.get("more_body", False):
                        return
                    raw = b"".join(body_chunks)
                    hdrs = list(start_msg.get("headers") or [])
                    if len(raw) >= self.minimum_size:
                        gz = gzip.compress(raw, compresslevel=6)
                        if len(gz) < len(raw):
                            hdrs = [(k, v) for k, v in hdrs if k.lower() != b"content-length"]
                            hdrs.append((b"content-encoding", b"gzip"))
                            hdrs.append((b"content-length", str(len(gz)).encode("ascii")))
                            if not any(k.lower() == b"vary" for k, _ in hdrs):
                                hdrs.append((b"vary", b"Accept-Encoding"))
                            raw = gz
                    await send({**start_msg, "headers": hdrs})
                    await send({"type": "http.response.body", "body": raw, "more_body": False})
                    return

                await send(message)

            await self.app(scope, receive, send_wrapper)
        except BaseException:
            status_holder[0] = 500
            raise
        finally:
            if self.metrics is not None and path != "/metrics":
                self.metrics.exit_request(method, path, status_holder[0], time.monotonic() - t0)


def _stream_file_response(request: Request, p: Path, ctype: str, download_name: str | None = None):
    st = p.stat()
    size = st.st_size
    etag = f'"{st.st_mtime_ns:x}-{size:x}"'
    weak_etag = f"W/{etag}"
    last_mod = email.utils.formatdate(st.st_mtime, usegmt=True)
    rng = request.headers.get("range")
    # RFC 9110 If-Range 校验：若底层视频已重新转码或覆盖（ETag/Last-Modified 变化），回退 200 返回完整新文件防错位解码崩溃
    if rng:
        if_range = (request.headers.get("if-range") or "").strip()
        if if_range and if_range not in (etag, weak_etag, last_mod):
            rng = None
    # 非 Range 请求支持 ETag / If-Modified-Since 304 协商缓存，大幅节省移动端重复预览带宽
    if not rng and download_name is None:
        inm = (request.headers.get("if-none-match") or "").strip()
        if inm and (inm in (etag, weak_etag, "*")):
            return Response(
                status_code=304,
                headers={"ETag": etag, "Last-Modified": last_mod, "Cache-Control": "private, max-age=300, must-revalidate"},
            )
    start, end = 0, max(0, size - 1)
    status = 200
    if rng and rng.startswith("bytes=") and size > 0:
        spec = rng[6:].split(",")[0].strip()
        if "-" in spec:
            lo, hi = spec.split("-", 1)
            try:
                if lo:
                    start = max(0, int(lo))
                elif hi:
                    start = max(0, size - int(hi))
                if hi and lo:
                    end = min(size - 1, int(hi))
            except ValueError:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            if start > end or start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206

    length = (end - start + 1) if size > 0 else 0
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "ETag": etag,
        "Last-Modified": last_mod,
        "Cache-Control": "private, max-age=300, must-revalidate",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    if download_name:
        headers["Content-Disposition"] = f'attachment; filename="{download_name}"'

    if request.method == "HEAD":
        return Response(status_code=status, media_type=ctype, headers=headers)

    def iter_chunks():
        with open(p, "rb") as f:
            f.seek(start)
            left = length
            while left > 0:
                chunk = f.read(min(65536, left))
                if not chunk:
                    break
                left -= len(chunk)
                yield chunk

    return StreamingResponse(iter_chunks(), status_code=status, media_type=ctype, headers=headers)


def create_app(srv: "FilmServer") -> FastAPI:
    app = FastAPI(title="filmkit AI 影视创作工作台", version="6.3.0")
    app.add_middleware(_SecurityAndGZipMiddleware, minimum_size=1024, metrics=getattr(srv, "metrics", None))
    login_limiter = LoginRateLimiter()

    def resolve_request_user(request: Request) -> dict[str, Any] | None:
        """解析当前请求身份：支持受信反代 SSO 头、Bearer 超级口令、多用户签名 Cookie 及兼容旧单口令模式。"""
        default_admin = {
            "id": "root",
            "username": "admin",
            "display_name": "超级管理员",
            "role": "admin",
            "tenant_id": "default",
        }
        # 1) 可选受信 SSO 网关反代头（默认关闭；开启后须同时验证客户端来源位于受信反代网段）
        client_host = request.client.host if request.client else ""
        if (
            os.getenv("FILMKIT_TRUST_SSO_HEADER", "").strip() in ("1", "true", "yes")
            and is_trusted_proxy_ip(client_host)
        ):
            sso_user = (request.headers.get("x-filmkit-user") or "").strip().lower()
            if sso_user:
                found = srv.studio.get_user_by_username(sso_user)
                if found and found.get("active"):
                    return found
                sso_role = (request.headers.get("x-filmkit-role") or "editor").strip().lower()
                sso_tenant = (request.headers.get("x-filmkit-tenant") or "default").strip() or "default"
                return {
                    "id": f"sso_{sso_user}",
                    "username": sso_user,
                    "display_name": (request.headers.get("x-filmkit-name") or sso_user).strip(),
                    "role": sso_role if sso_role in ("admin", "editor", "viewer") else "editor",
                    "tenant_id": sso_tenant,
                }
        # 2) Bearer 超级口令
        auth = (request.headers.get("authorization") or "").strip()
        if srv.auth_password and auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), srv.auth_password):
            return default_admin
        # 3) 会话 Cookie（支持 v2 多用户载荷与旧版单口令 Cookie）
        token = request.cookies.get("filmkit_session") or ""
        if token:
            parsed = srv.parse_session_token(token)
            if parsed is not None:
                uid = str(parsed.get("id") or "root")
                if uid == "root":
                    return default_admin
                if uid == "pub_dl" and request.method in ("GET", "HEAD") and request.url.path.startswith("/api/assets"):
                    return {
                        "id": "pub_dl",
                        "username": "pub_dl",
                        "display_name": "发布代理只读拉取令牌",
                        "role": "viewer",
                        "tenant_id": str(parsed.get("tid") or "default"),
                    }
                live_u = srv.studio.get_user(uid)
                if live_u and live_u.get("active"):
                    return live_u
        # 4) 未设全局口令且未建任何多用户账号时（本地单机/测试免密模式）放行
        if not srv.auth_password and not srv.studio.list_users():
            return default_admin
        return None

    def require_auth(request: Request):
        user = resolve_request_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="请先登录")
        request.state.user = user
        # viewer 角色仅允许只读查询，禁止写操作（除退出登录）
        if (
            str(user.get("role") or "") == "viewer"
            and request.method in ("POST", "PUT", "PATCH", "DELETE")
            and not request.url.path.endswith("/logout")
        ):
            raise HTTPException(status_code=403, detail="当前为只读观察者账号，无修改权限")
        return user

    @app.exception_handler(HTTPException)
    async def _http_err(_req: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    def _check_task_tenant(request: Request, task: dict[str, Any] | None) -> None:
        if not task:
            return
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "admin") == "admin":
            return
        u_tid = str(user.get("tenant_id") or "default")
        t_tid = str(task.get("tenant_id") or "default")
        if t_tid != u_tid:
            raise HTTPException(status_code=403, detail="无权访问其他租户的渲染任务")

    def _safe_task_workdir(raw_wd: str, fallback_title: str) -> str:
        safe_title = _safe_slug(fallback_title, fallback="film")
        rel = (raw_wd or "").strip() or f"films/{safe_title}"
        try:
            resolved = safe_resolve_under(srv.root, rel)
            return resolved.relative_to(srv.root).as_posix()
        except ValueError:
            raise HTTPException(status_code=400, detail=f"非法 workdir（必须位于项目数据目录内）：{rel}")

    def _safe_task_host(raw_host: str) -> str:
        h = (raw_host or "").strip() or "local"
        if h.lower() in ("local", "auto", "external"):
            return h
        try:
            return validate_outbound_url(h)
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=f"非法任务算力地址: {ve}")

    @app.get("/health")
    async def health():
        """异步真探活（K8s livenessProbe）：探测数据卷与队列库并返回构建版本。"""
        def _probe_db():
            srv.store.count()
            return srv.root.is_dir()

        ver = (os.getenv("FILMKIT_VERSION") or "6.3.0").strip()
        sha = (os.getenv("FILMKIT_GIT_SHA") or "").strip()
        try:
            ok = await asyncio.to_thread(_probe_db)
            if not ok:
                return JSONResponse({"status": "degraded", "version": ver, "git_sha": sha, "error": "root missing"}, status_code=503)
            return {"status": "ok", "version": ver, "git_sha": sha}
        except Exception as exc:
            return JSONResponse({"status": "error", "version": ver, "git_sha": sha, "error": str(exc)[:160]}, status_code=503)

    @app.get("/readyz")
    async def readyz():
        """精细化就绪探针（K8s readinessProbe）：校验优雅停机排空状态、双库健康与持久卷可写性，实现真零停机切换。"""
        from filmkit.serve.db_backend import probe_sqlite_connection, probe_storage_writable, resolve_database_config

        ver = (os.getenv("FILMKIT_VERSION") or "6.3.0").strip()
        sha = (os.getenv("FILMKIT_GIT_SHA") or "").strip()
        if getattr(srv, "_draining", False) or getattr(srv, "_stopping", False):
            return JSONResponse(
                {"status": "draining", "ready": False, "version": ver, "git_sha": sha},
                status_code=503,
            )

        def _probe_ready():
            srv.store.count()
            with srv.studio._lock:
                st_probe = probe_sqlite_connection(srv.studio._conn)
            writable = probe_storage_writable(srv.root)
            db_cfg = resolve_database_config(srv.root / ".filmkit_serve" / "studio.db")
            return st_probe, writable, db_cfg

        try:
            st_probe, writable, db_cfg = await asyncio.to_thread(_probe_ready)
            if not (st_probe.get("ok") and writable):
                return JSONResponse(
                    {
                        "status": "not_ready",
                        "ready": False,
                        "version": ver,
                        "git_sha": sha,
                        "db": st_probe,
                        "storage_writable": writable,
                    },
                    status_code=503,
                )
            coord = getattr(srv, "coordinator", None)
            return {
                "status": "ready",
                "ready": True,
                "version": ver,
                "git_sha": sha,
                "db": {**db_cfg, **st_probe},
                "cluster": coord.status() if coord is not None else {"mode": "local_single", "leader_roles": []},
                "storage_writable": True,
            }
        except Exception as exc:
            return JSONResponse(
                {"status": "error", "ready": False, "version": ver, "git_sha": sha, "error": str(exc)[:160]},
                status_code=503,
            )

    @app.get("/metrics")
    async def prometheus_metrics():
        """Prometheus / OpenMetrics 抓取端点（v6.2.1）。"""
        ver = (os.getenv("FILMKIT_VERSION") or "6.3.0").strip()
        reg = getattr(srv, "metrics", None)
        if reg is None:
            reg = MetricsRegistry()
        body = await asyncio.to_thread(reg.render_prometheus, srv, version=ver)
        return Response(content=body, media_type="text/plain; version=0.0.4; charset=utf-8")

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        user = resolve_request_user(request)
        has_users = bool(srv.studio.list_users())
        auth_req = bool(srv.auth_password) or has_users
        return {
            "auth_required": auth_req,
            "authenticated": user is not None,
            "multi_user_enabled": has_users,
            "user": user,
        }

    @app.get("/api/auth/me")
    def auth_me(request: Request):
        user = resolve_request_user(request)
        if user is None:
            raise HTTPException(status_code=401, detail="请先登录")
        return {"user": user, "multi_user_enabled": bool(srv.studio.list_users())}

    @app.post("/api/login")
    def login(request: Request, body: LoginReq):
        has_users = bool(srv.studio.list_users())
        if not srv.auth_password and not has_users:
            return {"ok": True, "auth_required": False}
        client_ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (
            request.client.host if request.client else "unknown"
        )
        login_limiter.check(client_ip)
        uname = (body.username or "").strip().lower()
        user_obj: dict[str, Any] | None = None
        if uname:
            user_obj = srv.studio.authenticate_user(uname, body.password)
            if not user_obj:
                # 兼容 username="admin" 配合全局超级口令登录
                if uname == "admin" and srv.auth_password and hmac.compare_digest(body.password, srv.auth_password):
                    user_obj = {"id": "root", "username": "admin", "display_name": "超级管理员", "role": "admin", "tenant_id": "default"}
                else:
                    login_limiter.record_failure(client_ip)
                    raise HTTPException(status_code=401, detail="用户名或密码错误")
        else:
            if srv.auth_password and hmac.compare_digest(body.password, srv.auth_password):
                user_obj = {"id": "root", "username": "admin", "display_name": "超级管理员", "role": "admin", "tenant_id": "default"}
            else:
                login_limiter.record_failure(client_ip)
                raise HTTPException(status_code=401, detail="口令错误（团队账号请同时填写用户名）")
        login_limiter.record_success(client_ip)
        resp = JSONResponse({"ok": True, "user": user_obj})
        resp.set_cookie(
            "filmkit_session",
            srv.make_session_token(user_obj),
            max_age=_SESSION_TTL,
            path="/",
            httponly=True,
            secure=is_https_request(request),
            samesite="lax",
        )
        return resp

    @app.post("/api/logout")
    def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie("filmkit_session", path="/")
        return resp

    @app.get("/api/tasks", dependencies=[Depends(require_auth)])
    def list_tasks(request: Request):
        user = getattr(request.state, "user", None)
        tid_filter = None if (not isinstance(user, dict) or str(user.get("role") or "admin") == "admin") else str(user.get("tenant_id") or "default")
        return {"tasks": [srv.public_task(t) for t in srv.store.list_tasks(tenant_id=tid_filter)]}

    @app.get("/api/task", dependencies=[Depends(require_auth)])
    def get_task(request: Request, id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(id)
        if not t:
            raise HTTPException(status_code=404, detail="没有这个任务")
        _check_task_tenant(request, t)
        out = srv.public_task(t)
        out["config_text"] = t["config_text"]
        return out

    @app.post("/api/tasks", status_code=201, dependencies=[Depends(require_auth)])
    def submit_task(request: Request, body: SubmitTaskReq):
        if not body.config_text.strip():
            raise HTTPException(status_code=400, detail="config 不能空")
        docs, err = _split_configs(body.config_text)
        if err:
            raise HTTPException(status_code=400, detail=err)
        host = _safe_task_host(body.host)
        user = getattr(request.state, "user", None)
        u_tenant = str(user.get("tenant_id") or "default") if isinstance(user, dict) else "default"
        if len(docs) == 1:
            title = _safe_slug(docs[0][0], fallback="film")
            wd = _safe_task_workdir(body.workdir, title)
            task = srv.scheduler.submit(title, body.config_text, host, wd, body.priority, tenant_id=u_tenant)
            return {"task": srv.public_task(task)}
        created, failed = srv.scheduler.submit_many([
            {"title": _safe_slug(t, fallback="film"), "config_text": _doc_config_text(d), "host": host,
             "workdir": _safe_task_workdir(body.workdir, t), "priority": body.priority, "tenant_id": u_tenant}
            for t, d in docs
        ], tenant_id=u_tenant)
        return {"tasks": [srv.public_task(t) for t in created], "failed": failed,
                "created": len(created), "total": len(docs)}

    @app.post("/api/tasks/batch", status_code=201, dependencies=[Depends(require_auth)])
    def submit_batch(request: Request, body: SubmitBatchReq):
        if not body.items:
            raise HTTPException(status_code=400, detail="items 必须是非空数组")
        user = getattr(request.state, "user", None)
        u_tenant = str(user.get("tenant_id") or "default") if isinstance(user, dict) else "default"
        safe_items = []
        for it in body.items:
            title = _safe_slug(str(it.get("title") or ""), fallback="")
            wd = _safe_task_workdir(str(it.get("workdir") or ""), title or "film") if it.get("workdir") else (f"films/{title}" if title else "")
            host = _safe_task_host(str(it.get("host") or "http://127.0.0.1:8188"))
            safe_items.append({**it, "title": title, "workdir": wd, "host": host, "tenant_id": u_tenant})
        created, failed = srv.scheduler.submit_many(safe_items, tenant_id=u_tenant)
        return {"tasks": [srv.public_task(t) for t in created], "failed": failed,
                "created": len(created), "total": len(body.items)}

    @app.post("/api/cancel", dependencies=[Depends(require_auth)])
    def cancel_task(request: Request, id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        _check_task_tenant(request, srv.store.get(id))
        t = srv.scheduler.cancel(id)
        return {"task": srv.public_task(t) if t else None, "error": None if t else "没有这个任务"}

    @app.post("/api/retry", dependencies=[Depends(require_auth)])
    def retry_task(request: Request, id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        _check_task_tenant(request, srv.store.get(id))
        ok = srv.store.retry(id)
        if not ok:
            raise HTTPException(status_code=404, detail="没有这个任务或状态不符")
        return {"ok": True}

    @app.delete("/api/delete", dependencies=[Depends(require_auth)])
    @app.post("/api/delete", dependencies=[Depends(require_auth)])
    def delete_task(request: Request, id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        _check_task_tenant(request, srv.store.get(id))
        ok = srv.store.delete(id)
        if not ok:
            raise HTTPException(status_code=404, detail="没有这个任务或状态不符")
        return {"ok": True}

    @app.get("/api/log", dependencies=[Depends(require_auth)])
    async def sse_log(request: Request, id: str = Query(""), after: int = Query(0, ge=0)):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = await asyncio.to_thread(srv.store.get, id)
        if not t:
            raise HTTPException(status_code=404, detail="没有这个任务")
        _check_task_tenant(request, t)
        # 支持标准 SSE Last-Event-ID 头或 after 查询参数按行号增量续传，断线重连不重复灌入历史日志
        raw_last = (request.headers.get("last-event-id") or "").strip()
        resume_after = after
        if raw_last.isdigit():
            resume_after = max(resume_after, int(raw_last))

        async def gen():
            yield "retry: 3000\n\n"
            seq = 0
            lp = Path(t.get("log_path") or "")
            if lp.is_file():
                hist = await asyncio.to_thread(lambda: lp.read_text(encoding="utf-8", errors="replace").splitlines())
                for line in hist:
                    seq += 1
                    if seq <= resume_after:
                        continue
                    yield f"id: {seq}\ndata: {line}\n\n"
            q = srv.hub.subscribe(id)
            last_ping = time.time()
            try:
                while True:
                    if await request.is_disconnected():
                        break
                    sent = False
                    while True:
                        try:
                            line = q.get_nowait()
                            seq += 1
                            yield f"id: {seq}\ndata: {line}\n\n"
                            sent = True
                        except queue.Empty:
                            break
                    cur = await asyncio.to_thread(srv.store.get, id)
                    if cur and cur["status"] in ("succeeded", "failed", "canceled"):
                        yield "data: __DONE__\n\n"
                        break
                    if not sent and time.time() - last_ping >= 15:
                        yield ": keep-alive\n\n"
                        last_ping = time.time()
                    await asyncio.sleep(0.15)
            finally:
                srv.hub.unsubscribe(id, q)

        return StreamingResponse(
            gen(),
            media_type="text/event-stream; charset=utf-8",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    @app.api_route("/api/film", methods=["GET", "HEAD"], dependencies=[Depends(require_auth)])
    def serve_film(request: Request, id: str = Query(""), download: int = Query(0)):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(id)
        _check_task_tenant(request, t)
        out = t.get("final_output") if t else None
        if not out:
            raise HTTPException(status_code=404, detail="这个任务没有成片")
        p = (srv.root / out).resolve()
        if not p.is_file() and is_path_under(p, srv.root):
            pulled = srv.ensure_media_local(out)
            if pulled is not None:
                p = pulled
        if not is_path_under(p, srv.root) or not p.is_file():
            raise HTTPException(status_code=404, detail="成片不存在")
        return _stream_file_response(request, p, "video/mp4", download_name=p.name if download == 1 else None)

    @app.get("/api/configs", dependencies=[Depends(require_auth)])
    def configs(file: str = Query("")):
        cfg_dir = (srv.root / "configs").resolve()
        if file:
            p = (cfg_dir / file).resolve()
            if not is_path_under(p, cfg_dir) or not p.is_file():
                raise HTTPException(status_code=404, detail="没有这个配置")
            text = p.read_text(encoding="utf-8")
            title = ""
            try:
                import yaml
                title = (yaml.safe_load(text) or {}).get("title", "")
            except Exception:
                pass
            return {"file": file, "title": title, "content": text}
        files = sorted(p.name for p in cfg_dir.glob("*.yaml")) if cfg_dir.is_dir() else []
        files += sorted(p.name for p in cfg_dir.glob("*.yml")) if cfg_dir.is_dir() else []
        return {"files": files}

    @app.post("/api/configs/save", dependencies=[Depends(require_auth)])
    def save_config(body: SaveConfigReq):
        docs, err = _split_configs(body.config_text)
        if err:
            raise HTTPException(status_code=400, detail=err)
        title = _safe_slug(body.title or docs[0][0], fallback="episode")
        cfg_dir = (srv.root / "configs").resolve()
        cfg_dir.mkdir(parents=True, exist_ok=True)
        target = (cfg_dir / f"{title}.yaml").resolve()
        if not is_path_under(target, cfg_dir):
            raise HTTPException(status_code=400, detail="非法文件名")
        target.write_text(body.config_text, encoding="utf-8")
        return {"file": target.name}

    @app.post("/api/storyboard/generate", dependencies=[Depends(require_auth)])
    def storyboard_generate(body: StoryboardGenReq):
        import yaml
        from filmkit import storyboard as gs

        story = (body.story_text or body.topic).strip()
        if not story:
            raise HTTPException(status_code=400, detail="请输入故事梗概或小说正文")
        title = _safe_slug(body.title, fallback="ep01")
        aspect = body.aspect if body.aspect in ("vertical", "square", "landscape") else "vertical"
        engine = body.engine if body.engine in ("external", "h3", "ltx25") else "external"
        num_shots = max(1, min(30, body.shots))

        try:
            key = gs._api_key()
        except gs.MissingApiKey as e:
            raise HTTPException(status_code=400, detail=str(e))
        models = gs.rank_gemini_models(key, body.model or None)
        chars = {}
        if body.characters_file.strip():
            cp = (srv.root / body.characters_file.strip()).resolve()
            if is_path_under(cp, srv.root) and cp.is_file():
                chars = gs._load_characters_summary(cp)

        prompt = gs._build_prompt(story, num_shots, chars, engine, aspect)
        used_model, spec = gs.call_gemini_storyboard(key, models, prompt)

        cfg_dir = srv.root / "configs"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        rel_char = os.path.relpath((srv.root / body.characters_file.strip()).resolve(), cfg_dir.resolve()) if chars else None
        cfg = gs.build_storyboard_config(
            spec, title=title, engine=engine, aspect=aspect,
            characters_file=rel_char, asset_dir=f"../assets/{title}",
        )
        yaml_text = yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)
        (cfg_dir / f"{title}.yaml").write_text(yaml_text, encoding="utf-8")
        flow_sheet = gs.render_flow_prompt_sheet(cfg)
        (cfg_dir / f"{title}_flow_prompts.md").write_text(flow_sheet, encoding="utf-8")
        return {
            "title": title,
            "model": used_model,
            "config_file": f"{title}.yaml",
            "yaml": yaml_text,
            "flow_prompts": flow_sheet,
            "parsed": _inspect_storyboard(srv.root, yaml_text),
        }

    @app.post("/api/storyboard/parse", dependencies=[Depends(require_auth)])
    def storyboard_parse(body: StoryboardParseReq):
        if not body.yaml.strip():
            raise HTTPException(status_code=400, detail="yaml 不能为空")
        try:
            return _inspect_storyboard(srv.root, body.yaml)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"YAML 解析失败: {e}")

    @app.post("/api/assets/upload", dependencies=[Depends(require_auth)])
    async def upload_asset(request: Request, title: str = Query("default"), filename: str = Query("asset.bin")):
        safe_title = _safe_slug(title, fallback="default")
        fname = _safe_slug(Path(filename).name, fallback="asset.bin")
        assets_root = (srv.root / "assets").resolve()
        target_dir = (assets_root / safe_title).resolve()
        if not is_path_under(target_dir, assets_root):
            raise HTTPException(status_code=400, detail="非法目录")
        target_dir.mkdir(parents=True, exist_ok=True)
        target = (target_dir / fname).resolve()
        if not is_path_under(target, target_dir):
            raise HTTPException(status_code=400, detail="非法文件名")

        size = await save_upload_streaming(request, target, max_bytes=_MAX_UPLOAD_BYTES)
        rel_from_cfg = f"../assets/{safe_title}/{fname}"
        rel_from_root = f"assets/{safe_title}/{fname}"
        srv.mirror_media_async(rel_from_root, target)
        return {
            "path": rel_from_cfg,
            "root_path": rel_from_root,
            "url": f"/api/assets?path={rel_from_root}",
            "size": size,
        }

    @app.api_route("/api/assets", methods=["GET", "HEAD"], dependencies=[Depends(require_auth)])
    def serve_asset(request: Request, path: str = Query("")):
        rel = path.lstrip("/")
        if not rel:
            raise HTTPException(status_code=400, detail="缺少 path")
        p = (srv.root / "configs" / rel).resolve()
        if not p.is_file():
            p = (srv.root / rel).resolve()
        allowed = (
            (srv.root / "assets").resolve(),
            (srv.root / "references").resolve(),
            (srv.root / "films").resolve(),
        )
        if not is_path_under(p, *allowed):
            raise HTTPException(status_code=404, detail="素材不存在")
        if not p.is_file():
            rel_norm = str(p.relative_to(srv.root.resolve())).replace("\\", "/")
            pulled = srv.ensure_media_local(rel_norm)
            if pulled is not None and is_path_under(pulled, *allowed):
                p = pulled
        if not p.is_file():
            raise HTTPException(status_code=404, detail="素材不存在")
        ctype = _CTYPES.get(p.suffix.lower()) or mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        return _stream_file_response(request, p, ctype)

    app.include_router(create_public_router(srv, srv.studio, _stream_file_response))
    app.include_router(create_studio_router(srv, srv.studio, require_auth))

    dist_dir = Path(__file__).with_name("web_dist")
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

    def _inject_og_meta(html_text: str, *, title: str, description: str, image: str, url: str) -> str:
        """为 /watch/{eid} 与 /drama/{slug} 动态注入 OpenGraph 与 Twitter Card，分享微信/X/Telegram 即现电影海报大图。"""
        import html as _html

        t_esc = _html.escape(title[:120], quote=True)
        d_esc = _html.escape(description[:220], quote=True)
        i_esc = _html.escape(image, quote=True)
        u_esc = _html.escape(url, quote=True)
        tags = (
            f'<meta property="og:type" content="video.episode" />'
            f'<meta property="og:title" content="{t_esc}" />'
            f'<meta property="og:description" content="{d_esc}" />'
            + (f'<meta property="og:image" content="{i_esc}" />' if i_esc else "")
            + (f'<meta property="og:url" content="{u_esc}" />' if u_esc else "")
            + f'<meta name="twitter:card" content="summary_large_image" />'
            f'<meta name="twitter:title" content="{t_esc}" />'
            f'<meta name="twitter:description" content="{d_esc}" />'
            + (f'<meta name="twitter:image" content="{i_esc}" />' if i_esc else "")
        )
        out = re.sub(r"<title>.*?</title>", f"<title>{t_esc}</title>", html_text, count=1, flags=re.S | re.I)
        if "</head>" in out:
            return out.replace("</head>", f"  {tags}\n  </head>", 1)
        return tags + out

    def _serve_spa_index(og_meta: dict[str, str] | None = None):
        no_cache = {
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        }
        dist_index = dist_dir / "index.html"
        if dist_index.is_file():
            if og_meta:
                raw_html = dist_index.read_text(encoding="utf-8")
                return HTMLResponse(
                    _inject_og_meta(
                        raw_html,
                        title=og_meta.get("title", "FilmKit"),
                        description=og_meta.get("description", ""),
                        image=og_meta.get("image", ""),
                        url=og_meta.get("url", ""),
                    ),
                    headers=no_cache,
                )
            return FileResponse(str(dist_index), media_type="text/html; charset=utf-8", headers=no_cache)
        raw_ui = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")
        if og_meta:
            raw_ui = _inject_og_meta(
                raw_ui,
                title=og_meta.get("title", "FilmKit"),
                description=og_meta.get("description", ""),
                image=og_meta.get("image", ""),
                url=og_meta.get("url", ""),
            )
        return HTMLResponse(raw_ui, headers=no_cache)

    def _resolve_share_og_meta(request: Request, kind: str, rest: str) -> dict[str, str] | None:
        key = (rest or "").strip().strip("/").split("/")[0]
        if not key:
            return None
        try:
            base = str(request.base_url).rstrip("/")
            if kind == "watch":
                ep = srv.studio.get_episode(key)
                if not ep:
                    return None
                proj = srv.studio.get_project(ep["project_id"]) or {}
                p_name = str(proj.get("name") or "FilmKit 原创剧场")
                ep_title = str(ep.get("title") or "")
                desc = str(ep.get("story_text") or proj.get("description") or f"{p_name} · {ep_title}").strip()
                return {
                    "title": f"{p_name} - {ep_title}" if ep_title else p_name,
                    "description": desc,
                    "image": f"{base}/api/public/episodes/{ep['id']}/poster?hero=1",
                    "url": f"{base}/watch/{ep['id']}",
                }
            if kind == "drama":
                projs = srv.studio.list_projects()
                proj = next((p for p in projs if p.get("slug") == key or p.get("id") == key), None)
                if not proj:
                    return None
                eps = srv.studio.list_episodes(proj["id"])
                poster_u = f"{base}/api/public/episodes/{eps[0]['id']}/poster?hero=1" if eps else ""
                p_name = str(proj.get("name") or key)
                desc = str(proj.get("description") or f"在线免费观看原创 AI 精品短剧《{p_name}》全集").strip()
                return {
                    "title": f"{p_name} - FilmKit 放映厅",
                    "description": desc,
                    "image": poster_u,
                    "url": f"{base}/drama/{proj.get('slug') or key}",
                }
        except Exception:
            return None
        return None

    @app.api_route("/", methods=["GET", "HEAD"])
    def index():
        return _serve_spa_index()

    @app.api_route("/studio", methods=["GET", "HEAD"])
    @app.api_route("/studio/{rest:path}", methods=["GET", "HEAD"])
    def spa_studio_routes(rest: str = ""):
        return _serve_spa_index()

    @app.api_route("/drama/{rest:path}", methods=["GET", "HEAD"])
    def spa_drama_routes(request: Request, rest: str = ""):
        return _serve_spa_index(_resolve_share_og_meta(request, "drama", rest))

    @app.api_route("/watch/{rest:path}", methods=["GET", "HEAD"])
    def spa_watch_routes(request: Request, rest: str = ""):
        return _serve_spa_index(_resolve_share_og_meta(request, "watch", rest))

    return app


class FilmServer:
    def __init__(self, root, port=8765, workers=2, max_attempts=3,
                 vram_check=True, vram_margin_gb=2.0, db_name="queue.db",
                 auth_password=None, log=None):
        self.root = Path(root).resolve()
        self.port = int(port)
        self.log = log or (lambda *a, **k: None)
        self.auth_password = _resolve_auth_password(auth_password)
        base = self.root / ".filmkit_serve"
        base.mkdir(parents=True, exist_ok=True)
        self._hmac_key = derive_session_hmac_key(self.root, self.auth_password)
        pg_url = effective_database_url()
        self.metrics = MetricsRegistry()
        self.coordinator = ClusterCoordinator(pg_url=pg_url, log=self.log)
        self.store = TaskStore(base / db_name)
        self.studio = StudioStore(base / "studio.db")
        self.hub = ClusterSSEHub(pg_url=pg_url, instance_id=self.coordinator.instance_id)
        self.scheduler = Scheduler(self.store, self.root, workers=workers,
                                   max_attempts=max_attempts, vram_check=vram_check,
                                   vram_margin_gb=vram_margin_gb, log=self.log)
        self.scheduler._sse = self.hub.publish
        self.compute = ColabComputeManager(
            self.root, self.studio, self.scheduler, log=self.log, coordinator=self.coordinator
        )
        self.gpu_monitor = GpuPoolMonitor(self.studio)
        self.app = create_app(self)
        self._sock: socket.socket | None = None
        self._server: uvicorn.Server | None = None
        self._httpd: Any = None
        self._draining: bool = False
        self._stopping: bool = False
        self._media_storage_override: Any = None
        self._media_storage_cache: tuple[float, Any] = (0.0, None)
        self._media_storage_lock = threading.Lock()

    def get_media_storage(self):
        """获取当前生效的媒体存储后端（10s 缓存防高频查库；支持测试注入覆盖）。"""
        if self._media_storage_override is not None:
            return self._media_storage_override
        now = time.monotonic()
        with self._media_storage_lock:
            ts, cached = self._media_storage_cache
            if cached is not None and (now - ts) < 10.0:
                return cached
        from filmkit.serve.storage_backend import MediaStorageBackend

        backend = MediaStorageBackend.from_settings(self.root, self.studio.get_settings())
        with self._media_storage_lock:
            self._media_storage_cache = (now, backend)
        return backend

    def mirror_media_async(self, rel_path: str, local_path: Path | None = None) -> bool:
        """对象存储就绪时在后台异步镜像已落盘素材（零阻塞上传/生成响应）。"""
        try:
            backend = self.get_media_storage()
            if not backend.multi_node_ready:
                return False
        except Exception:
            return False

        def _bg():
            try:
                backend.mirror_to_remote(rel_path, local_path)
            except Exception as exc:
                self.log(f"  [media-storage] 远端镜像跳过 {rel_path}: {exc}")

        threading.Thread(target=_bg, daemon=True, name="filmkit-media-mirror").start()
        return True

    def ensure_media_local(self, rel_path: str) -> Path | None:
        """冷节点本地缺失素材时透明从对象存储拉回本地热缓存（本地已存在或未启用 S3 时微秒级返回）。"""
        clean = str(rel_path or "").strip().lstrip("/\\")
        if not clean or ".." in Path(clean).parts:
            return None
        cand = (self.root / clean).resolve()
        if cand.is_relative_to(self.root) and cand.is_file():
            return cand
        try:
            backend = self.get_media_storage()
            if not backend.multi_node_ready:
                return None
            return backend.ensure_local(clean)
        except Exception:
            return None

    def make_session_token(self, user: dict[str, Any] | None = None) -> str:
        exp = int(time.time()) + _SESSION_TTL
        if not user or str(user.get("id") or "root") == "root":
            exp_s = str(exp)
            sig = hmac.new(self._hmac_key, exp_s.encode("utf-8"), hashlib.sha256).hexdigest()
            return f"{exp_s}.{sig}"
        payload = json.dumps({
            "id": str(user.get("id") or ""),
            "username": str(user.get("username") or ""),
            "display_name": str(user.get("display_name") or ""),
            "role": str(user.get("role") or "editor"),
            "tenant_id": str(user.get("tenant_id") or "default"),
            "exp": exp,
        }, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        b64 = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        sig = hmac.new(self._hmac_key, f"v2.{b64}".encode("utf-8"), hashlib.sha256).hexdigest()
        return f"v2.{b64}.{sig}"

    def parse_session_token(self, token: str) -> dict[str, Any] | None:
        if not token or "." not in token:
            return None
        if token.startswith("v2."):
            parts = token.split(".")
            if len(parts) != 3:
                return None
            _, b64, sig = parts
            expected = hmac.new(self._hmac_key, f"v2.{b64}".encode("utf-8"), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return None
            try:
                pad = "=" * (-len(b64) % 4)
                data = json.loads(base64.urlsafe_b64decode(b64 + pad).decode("utf-8"))
                if not isinstance(data, dict) or int(data.get("exp") or 0) < int(time.time()):
                    return None
                return data
            except Exception:
                return None
        exp, sig = token.split(".", 1)
        if not exp.isdigit() or int(exp) < int(time.time()):
            return None
        expected = hmac.new(self._hmac_key, exp.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        return {"id": "root", "username": "admin", "display_name": "超级管理员", "role": "admin", "tenant_id": "default", "exp": int(exp)}

    def verify_session_token(self, token: str) -> bool:
        return self.parse_session_token(token) is not None

    def start(self):
        self.hub.start()
        self.scheduler.start()
        self.compute.start_watchdog()
        self.gpu_monitor.start()
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", self.port))
        sock.listen(128)
        self._sock = sock
        self.port = sock.getsockname()[1]
        self._httpd = type("_Addr", (), {"server_address": ("0.0.0.0", self.port)})()
        cfg = uvicorn.Config(self.app, host="0.0.0.0", port=self.port, log_level="warning")
        self._server = uvicorn.Server(cfg)
        self.log(f"  Web 面板(FastAPI + React): http://127.0.0.1:{self.port}")
        self.log(f"  队列库: {self.store.db_path}")
        self.log(f"  登录鉴权: {'已开启' if self.auth_password else '未配置口令(仅建议本机使用)'}")

    def run_forever(self):
        if not self._server or not self._sock:
            raise RuntimeError("请先调用 start()")
        if threading.current_thread() is not threading.main_thread():
            self._server.install_signal_handlers = lambda: None
        asyncio.run(self._server.serve(sockets=[self._sock]))

    def begin_drain(self):
        """标记服务进入优雅排空状态：/readyz 立即返回 503 让上游摘流，保障零停机滚动更新。"""
        self._draining = True

    def stop(self):
        self._draining = True
        self._stopping = True
        self.gpu_monitor.stop()
        self.compute.shutdown_local()
        self.scheduler.stop()
        try:
            self.hub.stop()
        except Exception:
            pass
        try:
            self.coordinator.close()
        except Exception:
            pass
        if self._server:
            self._server.should_exit = True
        else:
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
                    pass
        try:
            from filmkit.serve.db_backend import checkpoint_sqlite_wal
            if not getattr(self.studio, "is_postgres", False):
                with self.studio._lock:
                    checkpoint_sqlite_wal(self.studio._conn, mode="PASSIVE")
            if not getattr(self.store, "is_postgres", False):
                with self.store._lock:
                    checkpoint_sqlite_wal(self.store._conn, mode="PASSIVE")
        except Exception:
            pass
        self.store.close()
        self.studio.close()

    def public_task(self, t):
        d = dict(t)
        d.pop("config_text", None)
        return d


def serve(root, port=8765, workers=2, max_attempts=3, vram_check=True,
          vram_margin_gb=2.0, auth_password=None, log=print):
    """起服务并阻塞运行(Ctrl-C 退出)。返回 server 句柄(测试可用)。"""
    vram_note = "显存感知开" if vram_check else "显存感知关"
    log(f"=== filmkit AI 漫剧工作台 (FastAPI + React, workers={workers}, "
        f"失败自动重试到 {max_attempts} 次, {vram_note}) ===")
    srv = FilmServer(root, port=port, workers=workers, max_attempts=max_attempts,
                     vram_check=vram_check, vram_margin_gb=vram_margin_gb,
                     auth_password=auth_password, log=log)
    srv.start()
    try:
        srv.run_forever()
    except KeyboardInterrupt:
        log("\n关闭中…")
    finally:
        srv.stop()
    return srv
