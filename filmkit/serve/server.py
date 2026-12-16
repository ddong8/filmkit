"""Web 后端服务(FastAPI + Uvicorn + Pydantic):
提供口令鉴权、Gemini AI 分镜生成、Google Flow 素材上传、任务队列调度、SSE 实时日志、Range 视频流及 React 前端托管。
"""
import asyncio
import hashlib
import hmac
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

from filmkit.serve.compute import ColabComputeManager
from filmkit.serve.scheduler import Scheduler
from filmkit.serve.store import TaskStore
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


class SSEHub:
    """线程安全的日志广播中心。"""

    def __init__(self):
        self._subs: dict[str, set[queue.Queue[str]]] = {}
        self._lock = threading.Lock()

    def subscribe(self, task_id: str) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=1000)
        with self._lock:
            self._subs.setdefault(task_id, set()).add(q)
        return q

    def unsubscribe(self, task_id: str, q: queue.Queue[str]):
        with self._lock:
            s = self._subs.get(task_id)
            if s:
                s.discard(q)

    def publish(self, task_id: str, text: str):
        with self._lock:
            subs = list(self._subs.get(task_id, ()))
        for q in subs:
            try:
                q.put_nowait(text)
            except queue.Full:
                pass


class LoginReq(BaseModel):
    password: str = ""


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


def _stream_file_response(request: Request, p: Path, ctype: str, download_name: str | None = None):
    size = p.stat().st_size
    rng = request.headers.get("range")
    start, end = 0, max(0, size - 1)
    status = 200
    if rng and rng.startswith("bytes=") and size > 0:
        spec = rng[6:].split(",")[0].strip()
        if "-" in spec:
            lo, hi = spec.split("-", 1)
            if lo:
                start = max(0, int(lo))
            elif hi:
                start = max(0, size - int(hi))
            if hi and lo:
                end = min(size - 1, int(hi))
            if start > end or start >= size:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            status = 206

    length = (end - start + 1) if size > 0 else 0
    headers = {"Accept-Ranges": "bytes", "Content-Length": str(length)}
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    if download_name:
        headers["Content-Disposition"] = f'attachment; filename="{download_name}"'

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
    app = FastAPI(title="filmkit AI 漫剧工作台", version="2.0.0")

    def require_auth(request: Request):
        if not srv.auth_password:
            return
        auth = (request.headers.get("authorization") or "").strip()
        if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), srv.auth_password):
            return
        token = request.cookies.get("filmkit_session")
        if token and srv.verify_session_token(token):
            return
        raise HTTPException(status_code=401, detail="请先登录")

    @app.exception_handler(HTTPException)
    async def _http_err(_req: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/auth/status")
    def auth_status(request: Request):
        ok = False
        if not srv.auth_password:
            ok = True
        else:
            auth = (request.headers.get("authorization") or "").strip()
            if auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), srv.auth_password):
                ok = True
            elif srv.verify_session_token(request.cookies.get("filmkit_session") or ""):
                ok = True
        return {"auth_required": bool(srv.auth_password), "authenticated": ok}

    @app.post("/api/login")
    def login(body: LoginReq):
        if not srv.auth_password:
            return {"ok": True, "auth_required": False}
        if not hmac.compare_digest(body.password, srv.auth_password):
            raise HTTPException(status_code=401, detail="口令错误")
        resp = JSONResponse({"ok": True})
        resp.set_cookie(
            "filmkit_session",
            srv.make_session_token(),
            max_age=_SESSION_TTL,
            path="/",
            httponly=True,
            samesite="lax",
        )
        return resp

    @app.post("/api/logout")
    def logout():
        resp = JSONResponse({"ok": True})
        resp.delete_cookie("filmkit_session", path="/")
        return resp

    @app.get("/api/tasks", dependencies=[Depends(require_auth)])
    def list_tasks():
        return {"tasks": [srv.public_task(t) for t in srv.store.list_tasks()]}

    @app.get("/api/task", dependencies=[Depends(require_auth)])
    def get_task(id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(id)
        if not t:
            raise HTTPException(status_code=404, detail="没有这个任务")
        out = srv.public_task(t)
        out["config_text"] = t["config_text"]
        return out

    @app.get("/api/tasks/{task_id}", dependencies=[Depends(require_auth)])
    def get_task_by_id(task_id: str):
        if not _ID.match(task_id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(task_id)
        if not t:
            raise HTTPException(status_code=404, detail="没有这个任务")
        return {"task": srv.public_task(t)}

    @app.get("/api/tasks/{task_id}/video", dependencies=[Depends(require_auth)])
    def serve_task_video(request: Request, task_id: str, download: int = Query(0)):
        return serve_film(request, id=task_id, download=download)

    @app.post("/api/tasks", status_code=201, dependencies=[Depends(require_auth)])
    def submit_task(body: SubmitTaskReq):
        if not body.config_text.strip():
            raise HTTPException(status_code=400, detail="config 不能空")
        docs, err = _split_configs(body.config_text)
        if err:
            raise HTTPException(status_code=400, detail=err)
        host = body.host.strip() or "local"
        if len(docs) == 1:
            title = docs[0][0]
            wd = body.workdir.strip() or f"films/{title}"
            task = srv.scheduler.submit(title, body.config_text, host, wd, body.priority)
            return {"task": srv.public_task(task)}
        created, failed = srv.scheduler.submit_many([
            {"title": t, "config_text": _doc_config_text(d), "host": host,
             "workdir": body.workdir.strip() or f"films/{t}", "priority": body.priority}
            for t, d in docs
        ])
        return {"tasks": [srv.public_task(t) for t in created], "failed": failed,
                "created": len(created), "total": len(docs)}

    @app.post("/api/tasks/batch", status_code=201, dependencies=[Depends(require_auth)])
    def submit_batch(body: SubmitBatchReq):
        if not body.items:
            raise HTTPException(status_code=400, detail="items 必须是非空数组")
        created, failed = srv.scheduler.submit_many(body.items)
        return {"tasks": [srv.public_task(t) for t in created], "failed": failed,
                "created": len(created), "total": len(body.items)}

    @app.post("/api/cancel", dependencies=[Depends(require_auth)])
    def cancel_task(id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.scheduler.cancel(id)
        return {"task": srv.public_task(t) if t else None, "error": None if t else "没有这个任务"}

    @app.post("/api/retry", dependencies=[Depends(require_auth)])
    def retry_task(id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        ok = srv.store.retry(id)
        if not ok:
            raise HTTPException(status_code=404, detail="没有这个任务或状态不符")
        return {"ok": True}

    @app.delete("/api/delete", dependencies=[Depends(require_auth)])
    @app.post("/api/delete", dependencies=[Depends(require_auth)])
    def delete_task(id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        ok = srv.store.delete(id)
        if not ok:
            raise HTTPException(status_code=404, detail="没有这个任务或状态不符")
        return {"ok": True}

    @app.get("/api/log", dependencies=[Depends(require_auth)])
    async def sse_log(request: Request, id: str = Query("")):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(id)
        if not t:
            raise HTTPException(status_code=404, detail="没有这个任务")

        async def gen():
            lp = Path(t.get("log_path") or "")
            if lp.is_file():
                for line in lp.read_text(encoding="utf-8", errors="replace").splitlines():
                    yield f"data: {line}\n\n"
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
                            yield f"data: {line}\n\n"
                            sent = True
                        except queue.Empty:
                            break
                    cur = srv.store.get(id)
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

    @app.get("/api/film", dependencies=[Depends(require_auth)])
    def serve_film(request: Request, id: str = Query(""), download: int = Query(0)):
        if not _ID.match(id):
            raise HTTPException(status_code=400, detail="需要合法 id")
        t = srv.store.get(id)
        out = t.get("final_output") if t else None
        if not out:
            raise HTTPException(status_code=404, detail="这个任务没有成片")
        p = (srv.root / out).resolve()
        if not str(p).startswith(str(srv.root)) or not p.is_file():
            raise HTTPException(status_code=404, detail="成片不存在")
        return _stream_file_response(request, p, "video/mp4", download_name=p.name if download == 1 else None)

    @app.get("/api/configs", dependencies=[Depends(require_auth)])
    def configs(file: str = Query("")):
        cfg_dir = srv.root / "configs"
        if file:
            p = (cfg_dir / file).resolve()
            if not str(p).startswith(str(cfg_dir)) or not p.is_file():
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
        if not str(target).startswith(str(cfg_dir)):
            raise HTTPException(status_code=400, detail="非法文件名")
        target.write_text(body.config_text, encoding="utf-8")
        return {"file": target.name}

    @app.post("/api/storyboard/generate", dependencies=[Depends(require_auth)])
    def storyboard_generate(body: StoryboardGenReq):
        import yaml
        from scripts import gen_storyboard as gs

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
            if str(cp).startswith(str(srv.root)) and cp.is_file():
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
        if not str(target_dir).startswith(str(assets_root)):
            raise HTTPException(status_code=400, detail="非法目录")
        target_dir.mkdir(parents=True, exist_ok=True)
        target = (target_dir / fname).resolve()
        if not str(target).startswith(str(target_dir)):
            raise HTTPException(status_code=400, detail="非法文件名")

        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in ctype:
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise HTTPException(status_code=400, detail="缺少上传文件字段 file")
            data = await up.read()
        else:
            data = await request.body()

        if not data or len(data) > _MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail=f"文件大小须在 1B ~ {_MAX_UPLOAD_BYTES // (1024 * 1024)}MB 之间")
        target.write_bytes(data)
        rel_from_cfg = f"../assets/{safe_title}/{fname}"
        rel_from_root = f"assets/{safe_title}/{fname}"
        return {
            "path": rel_from_cfg,
            "root_path": rel_from_root,
            "url": f"/api/assets?path={rel_from_root}",
            "size": target.stat().st_size,
        }

    @app.get("/api/assets", dependencies=[Depends(require_auth)])
    def serve_asset(request: Request, path: str = Query("")):
        rel = path.lstrip("/")
        if not rel:
            raise HTTPException(status_code=400, detail="缺少 path")
        p = (srv.root / "configs" / rel).resolve()
        if not p.is_file():
            p = (srv.root / rel).resolve()
        allowed = (
            str((srv.root / "assets").resolve()),
            str((srv.root / "references").resolve()),
            str((srv.root / "films").resolve()),
        )
        if not any(str(p).startswith(base) for base in allowed) or not p.is_file():
            raise HTTPException(status_code=404, detail="素材不存在")
        ctype = _CTYPES.get(p.suffix.lower()) or mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        return _stream_file_response(request, p, ctype)

    app.include_router(create_studio_router(srv, srv.studio, require_auth))

    dist_dir = Path(__file__).with_name("web_dist")
    assets_dir = dist_dir / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="web-assets")

    @app.get("/")
    def index():
        dist_index = dist_dir / "index.html"
        if dist_index.is_file():
            return FileResponse(str(dist_index), media_type="text/html; charset=utf-8")
        return HTMLResponse(Path(__file__).with_name("ui.html").read_text(encoding="utf-8"))

    return app


class FilmServer:
    def __init__(self, root, port=8765, workers=2, max_attempts=3,
                 vram_check=True, vram_margin_gb=2.0, db_name="queue.db",
                 auth_password=None, log=None):
        self.root = Path(root).resolve()
        self.port = int(port)
        self.log = log or (lambda *a, **k: None)
        self.auth_password = _resolve_auth_password(auth_password)
        self._hmac_key = hashlib.sha256(
            (self.auth_password or secrets.token_hex(16)).encode("utf-8")
        ).digest()
        base = self.root / ".filmkit_serve"
        self.store = TaskStore(base / db_name)
        self.studio = StudioStore(base / "studio.db")
        self.hub = SSEHub()
        self.scheduler = Scheduler(self.store, self.root, workers=workers,
                                   max_attempts=max_attempts, vram_check=vram_check,
                                   vram_margin_gb=vram_margin_gb, log=self.log)
        self.scheduler._sse = self.hub.publish
        self.compute = ColabComputeManager(self.root, self.studio, self.scheduler, log=self.log)
        self.app = create_app(self)
        self._sock: socket.socket | None = None
        self._server: uvicorn.Server | None = None
        self._httpd: Any = None

    def make_session_token(self) -> str:
        exp = str(int(time.time()) + _SESSION_TTL)
        sig = hmac.new(self._hmac_key, exp.encode("utf-8"), hashlib.sha256).hexdigest()
        return f"{exp}.{sig}"

    def verify_session_token(self, token: str) -> bool:
        if not token or "." not in token:
            return False
        exp, sig = token.split(".", 1)
        if not exp.isdigit() or int(exp) < int(time.time()):
            return False
        expected = hmac.new(self._hmac_key, exp.encode("utf-8"), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, expected)

    def start(self):
        self.scheduler.start()
        self.compute.start_watchdog()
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

    def stop(self):
        self._stopping = True
        self.compute.shutdown_local()
        self.scheduler.stop()
        if self._server:
            self._server.should_exit = True
        else:
            if self._sock:
                try:
                    self._sock.close()
                except OSError:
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
