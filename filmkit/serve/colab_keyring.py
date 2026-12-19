"""无头 Linux 容器专用的 Colab CLI 持久化文件 Keyring 后端。

背景：google-colab-cli >= 0.8.0 已将 OAuth 令牌从明文 ~/.config/colab-cli/token.json 迁移至系统 keyring；
macOS 上默认使用原生 Keychain，但无头 Linux 容器（如 k3s-nas 上的 python:3.12-slim）中 keyring 默认落到
keyring.backends.fail.Keyring，导致无法保存或读取 OAuth 令牌。

通过设置环境变量 PYTHON_KEYRING_BACKEND=filmkit.serve.colab_keyring.FileKeyring，
可将 OAuth 令牌安全持久化在数据卷（/data/filmkit/.filmkit_serve/colab-cli/keyring.json，权限 0600），
同时不改动 macOS 本机原生 Keychain 行为。
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
import threading
from pathlib import Path

try:
    import fcntl as _fcntl
except ImportError:  # Windows 无 fcntl
    _fcntl = None  # type: ignore[assignment]

try:
    from keyring.backend import KeyringBackend as _KeyringBase
except Exception:  # pragma: no cover - 离线单测环境未装 keyring 时仍可安全导入
    class _KeyringBase:  # type: ignore[no-redef]
        priority = 1.0

_LOCK = threading.Lock()


def ensure_colab_config_dir(config_dir: Path | None = None) -> Path:
    """确保 ~/.config/colab-cli（及其软链接指向的数据卷目标目录）存在且权限为 0700。

    注意：Dockerfile 中 ~/.config/colab-cli 是指向 /data/filmkit/.filmkit_serve/colab-cli 的软链接；
    当数据卷首次挂载且目标目录不存在时，os.makedirs(symlink, exist_ok=True) 会抛 FileExistsError。
    这里先解析软链接真实目标并创建目标目录，彻底消除悬空软链接崩溃。
    """
    p = config_dir or Path(os.environ.get("FILMKIT_COLAB_CLI_DIR") or (Path.home() / ".config" / "colab-cli"))
    if p.is_symlink():
        raw_target = os.readlink(p)
        target = Path(raw_target)
        if not target.is_absolute():
            target = (p.parent / target).resolve()
        target.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(target, 0o700)
        except OSError:
            pass
        return target
    p.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(p, 0o700)
    except OSError:
        pass
    return p


def resolve_keyring_file() -> Path:
    explicit = (os.environ.get("FILMKIT_COLAB_KEYRING_FILE") or "").strip()
    if explicit:
        p = Path(explicit).expanduser()
        p.parent.mkdir(parents=True, exist_ok=True)
        return p
    return ensure_colab_config_dir() / "keyring.json"


class FileKeyring(_KeyringBase):
    """基于本地 0600 JSON 文件的极简 Keyring 后端（原子写，无外部依赖）。"""

    priority = 1.0

    def _path(self) -> Path:
        return resolve_keyring_file()

    def _load(self) -> dict[str, dict[str, str]]:
        p = self._path()
        if not p.is_file():
            return {}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save(self, data: dict[str, dict[str, str]]) -> None:
        p = self._path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.replace(tmp, p)
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass

    @contextmanager
    def _file_lock(self):
        """跨进程互斥文件锁，防止 filmkit 进程与 colab CLI 子进程并发刷新 OAuth 令牌覆盖丢失。"""
        lock_p = self._path().with_suffix(".lock")
        lock_p.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            if _fcntl is None:
                yield
                return
            fd = os.open(str(lock_p), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    _fcntl.flock(fd, _fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def get_password(self, service: str, username: str) -> str | None:
        with self._file_lock():
            svc = self._load().get(service)
            if isinstance(svc, dict):
                val = svc.get(username)
                return val if isinstance(val, str) else None
            return None

    def set_password(self, service: str, username: str, password: str) -> None:
        with self._file_lock():
            data = self._load()
            svc = data.get(service)
            if not isinstance(svc, dict):
                svc = {}
            svc[username] = str(password)
            data[service] = svc
            self._save(data)

    def delete_password(self, service: str, username: str) -> None:
        with self._file_lock():
            data = self._load()
            svc = data.get(service)
            if isinstance(svc, dict) and username in svc:
                del svc[username]
                if not svc:
                    del data[service]
                self._save(data)
