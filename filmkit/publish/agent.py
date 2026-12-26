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
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel, Field

from .adapters import (
    login_window_open,
    DEFAULT_PROFILES_ROOT,
    _has_patchright,
    detect_platform_status,
    find_biliup_binary,
    find_chrome_binary,
    launch_interactive_login,
    publish_via_biliup,
    publish_via_playwright,
    publish_via_tiktok_api,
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
    collection_name: str = ""
    auto_submit: bool = False
    video_path: str = ""
    video_url: str = ""
    cover_path: str = ""
    cover_url: str = ""
    download_headers: dict[str, str] = Field(default_factory=dict)
    bilibili_tid: str = "183"
    video_sha256: str = ""
    # 优先尝试的下载地址（局域网直连），失败再用 video_url / cover_url：[{"video_url","cover_url","headers"}]
    alt_sources: list[dict[str, Any]] = Field(default_factory=list)


class JobCancelled(Exception):
    """认领已失效（被重新推送/重排），这一份不再继续。"""


def _sha256_file(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _download_media(
    url: str,
    dst: Path,
    headers: dict[str, str] | None = None,
    *,
    on_progress: Callable[[int, int, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    """下载到 dst；断了接着 .part 续传（Range），每过约 10% 回调一次进度。"""
    from filmkit.serve.security import validate_outbound_url

    validate_outbound_url(url)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    have = tmp.stat().st_size if tmp.is_file() else 0
    req_headers = {"User-Agent": "filmkit-publisher/1.1"}
    if headers:
        req_headers.update(headers)
    if have:
        req_headers["Range"] = f"bytes={have}-"
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=300) as r:
        if have and r.status != 206:
            have = 0  # 服务端不支持续传，从头来
        remain = int(r.headers.get("Content-Length") or 0)
        total = have + remain if remain else 0
        done = have
        t0 = time.time()
        next_mark = 0.1
        with open(tmp, "ab" if have else "wb") as f:
            while True:
                if cancelled and cancelled():
                    raise JobCancelled()
                chunk = r.read(1024 * 512)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if on_progress and total and done / total >= next_mark:
                    speed = (done - have) / max(0.001, time.time() - t0)
                    on_progress(done, total, speed)
                    while next_mark <= done / total:
                        next_mark += 0.1
    if total and done < total:
        raise RuntimeError(f"下载不完整（{done}/{total} 字节），下次领取时续传")
    os.replace(tmp, dst)
    return dst


def _download_with_retry(
    url: str,
    dst: Path,
    headers: dict[str, str] | None,
    *,
    on_progress: Callable[[int, int, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    on_retry: Callable[[str], None] | None = None,
    max_wait_sec: float = 600.0,
) -> Path:
    """演播台更新重启、网络抖动时原地等一会儿再从断点续传，最多等 max_wait_sec；4xx 直接失败。"""
    deadline = time.time() + max_wait_sec
    delay = 5.0
    while True:
        try:
            return _download_media(url, dst, headers, on_progress=on_progress, cancelled=cancelled)
        except JobCancelled:
            raise
        except urllib.error.HTTPError as he:
            if he.code < 500 or time.time() + delay > deadline:
                raise
            reason = f"HTTP {he.code}"
        except Exception as e:
            if time.time() + delay > deadline:
                raise
            reason = str(e)[:120]
        if on_retry:
            on_retry(f"拉取中断（{reason}），{int(delay)} 秒后从断点续传")
        end = time.time() + delay
        while time.time() < end:
            if cancelled and cancelled():
                raise JobCancelled()
            time.sleep(0.5)
        delay = min(delay * 2, 60.0)


def execute_publish_job(
    body: DispatchJobReq,
    state: dict[str, Any],
    lock: threading.RLock,
    ev: threading.Event,
    *,
    profiles_root: Path,
    staging_root: Path,
    adapter_override: dict[str, Any] | None = None,
) -> None:
    """在本机执行一条分发任务：拉成片与封面 → 调对应平台适配器；状态和日志写进 state（推、拉两种模式共用）。"""
    jid = state["id"]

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

    def _cancelled() -> bool:
        with lock:
            return bool(state.get("cancelled"))

    def _progress(done: int, total: int, speed: float) -> None:
        mb = 1024 * 1024
        left = (total - done) / speed if speed > 0 else 0
        _log(f"拉取成片 {done * 100 // total}%（{done // mb}/{total // mb} MB，{speed / mb:.1f} MB/s，约剩 {int(left // 60)} 分 {int(left % 60)} 秒）")

    from filmkit.serve.security import validate_safe_id

    try:
        safe_jid = validate_safe_id(jid, field_name="job_id")
        job_dir = (staging_root / safe_jid).resolve()
        if not job_dir.is_relative_to(Path(staging_root).resolve()):
            raise ValueError("非法任务暂存目录")
        job_dir.mkdir(parents=True, exist_ok=True)
        vpath: Path | None = None
        want_sha = str(getattr(body, "video_sha256", "") or "").lower()
        cached = job_dir / f"{body.platform}.mp4"
        if body.video_path and Path(body.video_path).is_file():
            vpath = Path(body.video_path).resolve()
        elif want_sha and cached.is_file() and _sha256_file(cached) == want_sha:
            vpath = cached
            _log(f"本机已有同一份成片（{cached.stat().st_size // 1024 // 1024} MB），不再重复拉取")
        elif body.video_url:
            _set_status("downloading", "正在从演播台拉取成片至本机缓存…")
            if cached.is_file():
                cached.unlink()
            vpath = None
            for alt in body.alt_sources:
                if not alt.get("video_url"):
                    continue
                try:
                    vpath = _download_media(
                        alt["video_url"], cached, {**body.download_headers, **(alt.get("headers") or {})},
                        on_progress=_progress, cancelled=_cancelled,
                    )
                    _log("经家里局域网直连拉取")
                    break
                except JobCancelled:
                    raise
                except Exception as le:
                    _log(f"局域网直连拉取中断（{le}），改走公网续传")
            if vpath is None:
                vpath = _download_with_retry(
                    body.video_url, cached, body.download_headers,
                    on_progress=_progress, cancelled=_cancelled, on_retry=_log,
                )
            _log(f"成片已拉到本机（{vpath.stat().st_size // 1024 // 1024} MB）")
            if want_sha and _sha256_file(vpath) != want_sha:
                vpath.unlink(missing_ok=True)
                raise RuntimeError("拉到的成片校验不一致（SHA256 不符），已删除，请重新推送")
        if not vpath or not vpath.is_file():
            raise RuntimeError("无法获取待发布视频文件")

        cpath: Path | None = None
        if body.cover_path and Path(body.cover_path).is_file():
            cpath = Path(body.cover_path).resolve()
        elif body.cover_url:
            for alt in [*body.alt_sources, {"cover_url": body.cover_url, "headers": {}}]:
                if not alt.get("cover_url"):
                    continue
                try:
                    cpath = _download_media(
                        alt["cover_url"], job_dir / "cover.jpg", {**body.download_headers, **(alt.get("headers") or {})},
                    )
                    break
                except Exception as ce:
                    cpath = None
                    _log(f"封面拉取失败：{ce}")

        if _cancelled():
            raise JobCancelled()
        login_wait_until = time.time() + 600
        while login_window_open(body.platform):
            # 登录窗口和上传任务用同一个 Chrome 用户目录，等登录窗口关了再开始
            if time.time() > login_wait_until:
                raise RuntimeError("登录窗口一直没关，任务没开始；关掉登录窗口后重新推送")
            if _cancelled():
                raise JobCancelled()
            time.sleep(2)
        payload = body.model_dump()
        payload["id"] = jid
        _set_status("uploading", f"开始执行 {PLATFORMS[body.platform]['name']} 适配器…")

        if adapter_override and body.platform in adapter_override:
            res = adapter_override[body.platform](payload, vpath, cpath, on_log=_log, on_status=_set_status)
        else:
            adapter_kind = PLATFORMS[body.platform]["adapter"]
            if adapter_kind == "biliup":
                res = publish_via_biliup(payload, vpath, cpath, profiles_root=profiles_root, on_log=_log)
            elif adapter_kind == "youtube_api":
                res = publish_via_youtube_api(payload, vpath, cpath, profiles_root=profiles_root, on_log=_log)
            elif adapter_kind == "tiktok_api":
                res = publish_via_tiktok_api(payload, vpath, cpath, profiles_root=profiles_root, on_log=_log)
            else:
                res = publish_via_playwright(
                    body.platform, payload, vpath, cpath,
                    profiles_root=profiles_root, on_log=_log, on_status=_set_status, confirm_event=ev,
                )
        with lock:
            state["status"] = res.get("status") or "failed"
            state["published_url"] = res.get("published_url") or ""
            state["screenshot_path"] = res.get("screenshot_path") or ""
            if res.get("detail"):
                state["logs"].append(f"[{time.strftime('%H:%M:%S')}] {res['detail']}")
            state["updated_at"] = time.time()
    except JobCancelled:
        with lock:
            state["status"] = "cancelled"
            state["updated_at"] = time.time()
    except Exception as e:
        with lock:
            state["status"] = "failed"
            state["error"] = str(e)
            state["logs"].append(f"[{time.strftime('%H:%M:%S')}] 失败: {e}")
            state["updated_at"] = time.time()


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
    def health(request: Request):
        import importlib.util
        auth = (request.headers.get("authorization") or "").strip()
        authed = (not token) or (auth.startswith("Bearer ") and hmac.compare_digest(auth[7:].strip(), token))
        base_info: dict[str, Any] = {
            "ok": True,
            "service": "filmkit-publisher",
        }
        if not authed:
            return base_info
        return {
            **base_info,
            "playwright": bool(importlib.util.find_spec("playwright")) or _has_patchright(),
            "patchright": _has_patchright(),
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
        from filmkit.serve.security import validate_safe_id

        raw_jid = (body.job_id or "").strip() or f"pub_{uuid.uuid4().hex[:10]}"
        try:
            jid = validate_safe_id(raw_jid, field_name="job_id")
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))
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
            if len(jobs) >= 200:
                terminal_ids = sorted(
                    (k for k, v in jobs.items() if v.get("status") not in ("queued", "downloading", "uploading", "waiting_confirm")),
                    key=lambda k: float(jobs[k].get("updated_at") or 0.0),
                )
                for old_id in terminal_ids[: max(1, len(jobs) - 180)]:
                    jobs.pop(old_id, None)
                    confirm_events.pop(old_id, None)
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
            execute_publish_job(
                body, state, lock, ev,
                profiles_root=prof_root, staging_root=stage_root, adapter_override=adapter_override,
            )

        threading.Thread(target=_worker, daemon=True).start()
        return {"job": dict(state)}

    return app


def run_publisher_agent(host: str = "127.0.0.1", port: int = 8776, *, with_tunnel: bool = False):
    tok = resolve_agent_token()
    app = create_publisher_app(token=tok)
    tunnel_proc = None
    tunnel_url = ""
    tunnel_fh = None
    if with_tunnel:
        if not shutil.which("cloudflared"):
            print("  ! 未找到 cloudflared，跳过隧道（仅本地监听）", flush=True)
        else:
            log_file = _STAGING_ROOT / "publisher_tunnel.log"
            log_file.parent.mkdir(parents=True, exist_ok=True)
            tunnel_fh = open(log_file, "w", encoding="utf-8")
            tunnel_proc = subprocess.Popen(
                ["cloudflared", "tunnel", "--url", f"http://{host}:{port}", "--no-autoupdate"],
                stdout=tunnel_fh,
                stderr=subprocess.STDOUT,
            )
            for _ in range(25):
                txt = log_file.read_text(errors="ignore")
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", txt)
                if m:
                    tunnel_url = m.group(0)
                    break
                time.sleep(1.0)
    masked_tok = f"{tok[:4]}...{tok[-4:]}" if len(tok) > 10 else "***"
    print("=== filmkit 本机多平台分发代理已启动 ===", flush=True)
    print(f"  本地地址: http://{host}:{port}", flush=True)
    if tunnel_url:
        print(f"  加密隧道: {tunnel_url}  (填到线上演播台「引擎设置 -> 本机分发代理地址」)", flush=True)
    print(f"  鉴权 Token 文件: {_TOKEN_FILE} (摘要: {masked_tok})", flush=True)
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        if tunnel_proc:
            tunnel_proc.terminate()
        if tunnel_fh:
            try:
                tunnel_fh.close()
            except OSError:
                pass


_TERMINAL = ("published", "draft_saved", "failed", "needs_publish_mode")


def _memento_credentials() -> tuple[str, str]:
    """沿用本机 memento 客户端的服务器地址与设备令牌（~/.memento/collector.json），不另建账号。"""
    cfg = json.loads((Path.home() / ".memento" / "collector.json").read_text(encoding="utf-8"))
    base = str(cfg.get("server_url") or "").strip().rstrip("/")
    tok = str(cfg.get("token") or "").strip()
    if not base or not tok:
        raise RuntimeError("~/.memento/collector.json 缺 server_url 或 token，先登录 memento 客户端")
    return base, tok


def _api(
    base: str, tok: str, path: str, payload: dict[str, Any], timeout: float = 20.0,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    headers = {"Content-Type": "application/json", "X-Collector-Token": tok, "User-Agent": "filmkit-publisher/1.2"}
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(
        f"{base}{path}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def _load_lan_url() -> str:
    """家里局域网直连集群入口的地址（如 http://192.168.1.53:8088）：环境变量 FILMKIT_LAN_URL 或 ~/.filmkit/publisher.json 的 lan_url。"""
    env = (os.environ.get("FILMKIT_LAN_URL") or "").strip()
    if env:
        return env.rstrip("/")
    cfg = Path.home() / ".filmkit" / "publisher.json"
    try:
        return str(json.loads(cfg.read_text(encoding="utf-8")).get("lan_url") or "").strip().rstrip("/")
    except Exception:
        return ""


class _Routes:
    """先走局域网直连（同一个 memento 入口，只是不绕阿里云），不通就回落公网，60 秒后再试局域网。"""

    def __init__(self, public_url: str, lan_url: str = "") -> None:
        from urllib.parse import urlparse

        self.public = public_url.rstrip("/")
        self.lan = lan_url.rstrip("/")
        self.host = urlparse(self.public).netloc
        self._lan_ok_until = 0.0
        self._lan_bad_until = 0.0
        self._announced = ""

    def _lan_alive(self) -> bool:
        if not self.lan:
            return False
        now = time.time()
        if now < self._lan_ok_until:
            return True
        if now < self._lan_bad_until:
            return False
        try:
            req = urllib.request.Request(f"{self.lan}/health", headers={"Host": self.host})
            with urllib.request.urlopen(req, timeout=2.5) as r:
                ok = r.status == 200 and b'"ok"' in r.read(512)
        except Exception:
            ok = False
        if ok:
            self._lan_ok_until = now + 60
        else:
            self._lan_bad_until = now + 60
        state = "lan" if ok else "public"
        if state != self._announced:
            self._announced = state
            print(f"  线路：{'局域网直连 ' + self.lan if ok else '公网 ' + self.public}", flush=True)
        return ok

    def mark_lan_bad(self) -> None:
        self._lan_ok_until = 0.0
        self._lan_bad_until = time.time() + 60

    def candidates(self) -> list[tuple[str, dict[str, str]]]:
        """[(base_url, 额外请求头)]，按优先级。"""
        out: list[tuple[str, dict[str, str]]] = []
        if self._lan_alive():
            out.append((self.lan, {"Host": self.host}))
        out.append((self.public, {}))
        return out


def run_pull_agent(
    *,
    server_url: str = "",
    token: str = "",
    agent_id: str = "mac",
    asset_base: str = "",
    poll_sec: float = 5.0,
    heartbeat_sec: float = 20.0,
    profiles_root: Path | None = None,
    staging_root: Path | None = None,
    stop_event: threading.Event | None = None,
    adapter_override: dict[str, Any] | None = None,
    lan_url: str | None = None,
) -> None:
    """拉模式：本机主动经 memento 心跳、领取任务、回报进度，集群不需要能连到这台 Mac。
    一次只跑一条（同一个 Chrome 用户目录不能被两个任务同时打开）。"""
    import importlib.util

    if not server_url or not token:
        server_url, token = _memento_credentials()
    routes = _Routes(server_url, _load_lan_url() if lan_url is None else lan_url)
    agent_path = "/api/studio/publish/agent"
    asset_base = asset_base or (server_url.rstrip("/") + "/api/studio/assets")
    from urllib.parse import urlparse as _urlparse

    asset_path = _urlparse(asset_base).path or "/api/studio/assets"

    def _call(path: str, payload: dict[str, Any], timeout: float = 20.0) -> dict[str, Any]:
        cands = routes.candidates()
        for i, (b, hdr) in enumerate(cands):
            try:
                return _api(b + agent_path, token, path, payload, timeout=timeout, extra_headers=hdr)
            except urllib.error.HTTPError:
                raise  # 服务端明确答复（409/404 等）不换线路
            except Exception:
                if i == len(cands) - 1:
                    raise
                routes.mark_lan_bad()
        raise RuntimeError("no route")
    prof_root = Path(profiles_root or DEFAULT_PROFILES_ROOT)
    stage_root = Path(staging_root or _STAGING_ROOT)
    prof_root.mkdir(parents=True, exist_ok=True)
    stage_root.mkdir(parents=True, exist_ok=True)
    stop = stop_event or threading.Event()
    lock = threading.RLock()
    current: dict[str, Any] = {}
    last_hb = 0.0
    last_report = 0.0
    last_ready_set: tuple[str, ...] = ()
    print(f"=== filmkit 本机分发代理（拉模式）已启动，服务器 {server_url} ===", flush=True)

    def _report(state: dict[str, Any]) -> None:
        with lock:
            snap = dict(state)
            snap["logs"] = list(state["logs"])
        _call("/report", {
            "job_id": snap["id"], "claim_tag": snap.get("claim_tag") or "", "status": snap["status"], "published_url": snap.get("published_url") or "",
            "error": snap.get("error") or "", "logs": snap["logs"], "screenshot_path": snap.get("screenshot_path") or "",
        })

    while not stop.is_set():
        now = time.time()
        try:
            if now - last_hb >= heartbeat_sec:
                hb = _call("/heartbeat", {
                    "agent_id": agent_id,
                    "playwright": bool(importlib.util.find_spec("playwright")) or _has_patchright(),
                    "patchright": _has_patchright(),
                    "biliup": bool(find_biliup_binary()),
                    "chrome": bool(find_chrome_binary()),
                    "platforms": [detect_platform_status(p, prof_root) for p in PLATFORM_ORDER],
                    "active_job_ids": [current["state"]["id"]] if current else [],
                })
                last_hb = now
                for plat in hb.get("logins") or []:
                    try:
                        launch_interactive_login(plat, profiles_root=prof_root)
                        print(f"  已弹出 {plat} 登录窗口", flush=True)
                    except Exception as le:
                        print(f"  打开 {plat} 登录失败: {le}", flush=True)

            if current:
                state = current["state"]
                done = not current["thread"].is_alive()
                with lock:
                    dropped = bool(state.get("cancelled"))
                if dropped:
                    if done:
                        current.clear()
                        last_hb = 0.0
                    stop.wait(1.0)
                    continue
                if done or now - last_report >= 3.0:
                    try:
                        _report(state)
                    except urllib.error.HTTPError as he:
                        if he.code not in (404, 409):
                            raise
                        # 任务被重新推送/删除，这份认领作废：停掉本机这一份，别再回报，也别去平台上传
                        with lock:
                            state["cancelled"] = True
                            if state["status"] not in _TERMINAL:
                                state["status"] = "cancelled"
                        print(f"  任务 {state['id']} 的认领已失效（HTTP {he.code}），本机放弃这一份", flush=True)
                        last_hb = 0.0
                        continue
                    last_report = now
                if done:
                    print(f"  任务 {state['id']} 结束：{state['status']}", flush=True)
                    current.clear()
                    last_hb = 0.0
            else:
                ready = [
                    p for p in PLATFORM_ORDER
                    if detect_platform_status(p, prof_root).get("logged_in") and not login_window_open(p)
                ]
                ready_tuple = tuple(ready)
                if ready_tuple != last_ready_set:
                    last_ready_set = ready_tuple
                    last_hb = 0.0  # 登录状态刚变化时立刻上报心跳，让前端秒级刷新为「已登录」
                got = _call("/claim", {"agent_id": agent_id, "platforms": ready}).get("job")
                if got:
                    from urllib.parse import quote
                    body = DispatchJobReq(
                        job_id=got["job_id"], platform=got["platform"], mode=got.get("mode") or "draft",
                        title=got.get("title") or "", description=got.get("description") or "",
                        tags=list(got.get("tags") or []), scheduled_at=got.get("scheduled_at") or "",
                        collection_name=got.get("collection_name") or "",
                        auto_submit=bool(got.get("auto_submit", False)),
                        video_url=f"{asset_base}?path={quote(got['video_rel'], safe='/')}",
                        cover_url=f"{asset_base}?path={quote(got['cover_rel'], safe='/')}" if got.get("cover_rel") else "",
                        download_headers={"X-Collector-Token": token},
                        video_sha256=got.get("video_sha256") or "",
                        alt_sources=[
                            {
                                "video_url": f"{lan_b}{asset_path}?path={quote(got['video_rel'], safe='/')}",
                                "cover_url": f"{lan_b}{asset_path}?path={quote(got['cover_rel'], safe='/')}" if got.get("cover_rel") else "",
                                "headers": hdr,
                            }
                            for lan_b, hdr in routes.candidates() if hdr
                        ],
                    )
                    state = {
                        "id": body.job_id, "platform": body.platform, "mode": body.mode, "title": body.title,
                        "status": "dispatched", "published_url": "", "screenshot_path": "", "error": "",
                        "claim_tag": got.get("claim_tag") or "",
                        "logs": list(got.get("logs") or []) + [f"[{time.strftime('%H:%M:%S')}] Mac 已领取任务（{PLATFORMS[body.platform]['name']}，{'存草稿' if body.mode == 'draft' else '发布'}）"],
                        "created_at": now, "updated_at": now,
                    }
                    th = threading.Thread(
                        target=execute_publish_job,
                        args=(body, state, lock, threading.Event()),
                        kwargs={"profiles_root": prof_root, "staging_root": stage_root, "adapter_override": adapter_override},
                        daemon=True,
                    )
                    current.update(state=state, thread=th)
                    th.start()
                    print(f"  领取任务 {body.job_id} → {body.platform}", flush=True)
                    continue
        except Exception as e:  # 网络抖动、服务器重启：下一轮重试
            print(f"  [{time.strftime('%H:%M:%S')}] 与服务器通信失败: {e}", flush=True)
        stop.wait(poll_sec)
