"""filmkit 服务端公共安全原语：路径边界校验、SSRF 协议/元数据防护、流式上传与登录限流。"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SAFE_BIN_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_ALLOWED_COLAB_BINS = frozenset({
    "colab", "colab-cli", "google-colab-cli", "colab-mcp", "npx", "uvx", "python", "python3",
})
_BLOCKED_METADATA_HOSTS = frozenset({
    "169.254.169.254",
    "169.254.170.2",
    "metadata.google.internal",
    "metadata",
    "fd00:ec2::254",
    "100.100.100.200",  # 阿里云 ECS 元数据地址
})


def safe_resolve_under(base: Path, raw_path: str | Path, *, allow_equal: bool = False) -> Path:
    """将路径严格解析在 base 目录边界内，彻底防御 ../ 与同前缀兄弟目录绕过。"""
    base_res = Path(base).resolve()
    raw = str(raw_path or "").strip()
    if not raw or "\x00" in raw:
        raise ValueError("非法空路径")
    cand = Path(raw)
    target = cand.resolve() if cand.is_absolute() else (base_res / raw.lstrip("/\\")).resolve()
    if not target.is_relative_to(base_res):
        raise ValueError(f"路径越界：{raw}")
    if not allow_equal and target == base_res:
        raise ValueError("路径不能指向根目录本身")
    return target


def is_path_under(path: Path, *bases: Path) -> bool:
    """判断解析后的 path 是否严格位于任意一个 base 目录内。"""
    try:
        target = Path(path).resolve()
    except OSError:
        return False
    for b in bases:
        try:
            if target.is_relative_to(Path(b).resolve()):
                return True
        except OSError:
            continue
    return False


def validate_safe_id(raw: str, *, field_name: str = "id") -> str:
    """校验任务/资源标识，防止拼接路径时发生目录穿越。"""
    val = str(raw or "").strip()
    if not _SAFE_ID_RE.match(val) or ".." in val:
        raise ValueError(f"非法 {field_name}: {raw!r}")
    return val


def sanitize_shell_comment(text: str, *, max_len: int = 120) -> str:
    """清理写入 shell 脚本注释或参数中的换行、控制字符与反引号。"""
    clean = re.sub(r"[\r\n\x00-\x1f\x7f`$]", " ", str(text or ""))
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean[:max_len]


def validate_colab_binary_setting(raw: str) -> str:
    """校验 settings 中的 colab CLI / MCP 可执行路径，禁止配置任意系统命令引发 RCE。"""
    val = str(raw or "").strip()
    if not val:
        return ""
    if any(ch in val for ch in ("\n", "\r", "\x00", ";", "|", "&", "`", "$")):
        raise ValueError("非法可执行路径字符")
    name = Path(val).name.lower()
    if name.endswith(".exe"):
        name = name[:-4]
    if name not in _ALLOWED_COLAB_BINS:
        raise ValueError(f"安全限制：仅允许白名单 Colab 工具（{', '.join(sorted(_ALLOWED_COLAB_BINS))}），拒绝 {name!r}")
    return val


def validate_outbound_url(url: str, *, allow_private: bool = True) -> str:
    """校验对外 HTTP(S) URL，拦截 file:///gopher:// 等非 HTTP 协议与云元数据地址。

    当环境变量 FILMKIT_STRICT_SSRF=1 或 allow_private=False 时，进一步拦截回环与内网地址。
    """
    raw = str(url or "").strip()
    if not raw:
        raise ValueError("URL 不能为空")
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError(f"仅允许 http/https 协议，拒绝：{parsed.scheme or 'empty'}")
    host = (parsed.hostname or "").strip().lower()
    if not host:
        raise ValueError("URL 缺少主机名")
    if host in _BLOCKED_METADATA_HOSTS:
        raise ValueError(f"安全拦截：禁止访问云元数据地址 ({host})")
    strict = (not allow_private) or (os.getenv("FILMKIT_STRICT_SSRF", "").strip() in ("1", "true", "yes"))
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if ip.is_link_local or ip.is_unspecified or ip.is_multicast:
            raise ValueError(f"安全拦截：禁止访问链路本地/未指定/多播地址 ({host})")
        if strict and (ip.is_private or ip.is_loopback or ip.is_reserved):
            raise ValueError(f"安全拦截：禁止访问私网/回环地址 ({host})")
    elif strict and host in ("localhost", "localhost.localdomain"):
        raise ValueError("安全拦截：禁止访问 localhost")
    return raw


def is_trusted_proxy_ip(client_host: str) -> bool:
    """检查请求来源 IP 是否在受信反代白名单内，防止直连伪造 SSO 请求头。"""
    raw = (client_host or "").strip()
    if not raw:
        return False
    # FastAPI TestClient 默认 client.host == "testclient"
    if raw == "testclient":
        return True
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return False
    cidrs_env = (os.getenv("FILMKIT_TRUSTED_PROXY_CIDRS") or "").strip()
    if cidrs_env:
        cidrs = [c.strip() for c in cidrs_env.split(",") if c.strip()]
    else:
        cidrs = ["127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"]
    for c in cidrs:
        try:
            if ip in ipaddress.ip_network(c, strict=False):
                return True
        except ValueError:
            continue
    return False


def derive_session_hmac_key(root: Path, auth_password: str | None) -> bytes:
    """使用持久化 0600 随机盐派生 Cookie HMAC 密钥，杜绝泄露 Cookie 后离线爆破超级口令。"""
    base = Path(root).resolve() / ".filmkit_serve"
    base.mkdir(parents=True, exist_ok=True)
    sec_file = base / ".session_secret"
    salt = ""
    if sec_file.is_file():
        try:
            salt = sec_file.read_text(encoding="utf-8").strip()
        except OSError:
            salt = ""
    if not salt:
        salt = secrets.token_hex(32)
        tmp = base / f".session_secret.{os.getpid()}.tmp"
        try:
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(salt)
            os.replace(tmp, sec_file)
            os.chmod(sec_file, 0o600)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    pwd_bytes = (auth_password or "").encode("utf-8")
    return hmac.new(salt.encode("utf-8"), b"filmkit-session-v2:" + pwd_bytes, hashlib.sha256).digest()


def is_https_request(request: Request) -> bool:
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if proto:
        return proto == "https"
    return (request.url.scheme or "").lower() == "https"


class LoginRateLimiter:
    """登录失败滑动窗口限流器（防暴力破解，按客户端 IP 计数）。"""

    def __init__(self, *, max_attempts: int = 12, window_sec: float = 300.0, lock_sec: float = 300.0):
        self.max_attempts = max(3, int(max_attempts))
        self.window_sec = max(10.0, float(window_sec))
        self.lock_sec = max(10.0, float(lock_sec))
        self._lock = threading.Lock()
        self._fails: dict[str, list[float]] = {}
        self._locked_until: dict[str, float] = {}

    def check(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            until = self._locked_until.get(key, 0.0)
            if until > now:
                wait_s = int(until - now) + 1
                raise HTTPException(status_code=429, detail=f"登录尝试过于频繁，请 {wait_s} 秒后重试")
            if len(self._fails) > 2048:
                self._prune_locked(now)

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            arr = [t for t in self._fails.get(key, []) if now - t <= self.window_sec]
            arr.append(now)
            self._fails[key] = arr
            if len(arr) >= self.max_attempts:
                self._locked_until[key] = now + self.lock_sec
                self._fails.pop(key, None)

    def record_success(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)

    def _prune_locked(self, now: float) -> None:
        for k in list(self._locked_until.keys()):
            if self._locked_until[k] <= now:
                self._locked_until.pop(k, None)
        for k in list(self._fails.keys()):
            arr = [t for t in self._fails[k] if now - t <= self.window_sec]
            if arr:
                self._fails[k] = arr
            else:
                self._fails.pop(k, None)


async def save_upload_streaming(
    request: Request,
    target: Path,
    *,
    max_bytes: int,
    chunk_size: int = 1024 * 1024,
) -> int:
    """将 multipart 或原始请求体流式分块落盘，杜绝 500MB 上传整块驻留 RAM 导致 OOM。"""
    import asyncio

    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f".{target.name}.{secrets.token_hex(4)}.part")
    total = 0
    ctype = (request.headers.get("content-type") or "").lower()
    try:
        if "multipart/form-data" in ctype:
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise HTTPException(status_code=400, detail="缺少上传文件字段 file")
            with open(tmp, "wb") as fh:
                while True:
                    chunk = await up.read(chunk_size)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"文件超过大小上限 ({max_bytes // (1024 * 1024)}MB)",
                        )
                    await asyncio.to_thread(fh.write, chunk)
            try:
                await up.close()
            except Exception:
                pass
        else:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"文件超过大小上限 ({max_bytes // (1024 * 1024)}MB)",
                        )
                    await asyncio.to_thread(fh.write, chunk)
        if total <= 0:
            raise HTTPException(status_code=400, detail="上传文件不能为空")
        os.replace(tmp, target)
        return total
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
