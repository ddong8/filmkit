"""统一媒体对象存储抽象层（v6.2.0）：
默认本地持久卷零延迟读写；当配置 S3 / Cloudflare R2 / MinIO 凭据时，自动支持
素材双写镜像与冷节点按需拉回本地热缓存（pull-through cache），彻底打通跨物理节点多副本扩容前提。
"""
from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from filmkit.serve import media_cdn


class MediaStorageBackend:
    """统一媒体存储抽象：透明管理本地热缓存 + 可选远端对象存储镜像（S3/R2/MinIO）。"""

    def __init__(self, root: Path, *, s3_cfg: media_cdn.S3Config | None = None, s3_client: Any = None):
        self.root = Path(root).resolve()
        self.s3_cfg = s3_cfg
        self._s3_client = s3_client

    @classmethod
    def from_settings(cls, root: Path, settings: dict[str, Any] | None = None) -> "MediaStorageBackend":
        cfg = media_cdn.S3Config.from_settings(settings or {})
        return cls(root, s3_cfg=cfg)

    @property
    def mode(self) -> str:
        return "s3_mirror_hot_cache" if self.s3_cfg is not None else "local_pvc"

    @property
    def multi_node_ready(self) -> bool:
        return self.s3_cfg is not None

    def _safe_local(self, rel_path: str) -> Path:
        clean = str(rel_path or "").lstrip("/\\")
        if not clean or ".." in Path(clean).parts:
            raise ValueError(f"非法相对媒体路径: {rel_path!r}")
        p = (self.root / clean).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError(f"媒体路径越界: {rel_path!r}")
        return p

    def _object_key(self, rel_path: str) -> str:
        clean = str(rel_path or "").strip().lstrip("/")
        prefix = (self.s3_cfg.prefix if self.s3_cfg else "filmkit").strip("/")
        return f"{prefix}/media/{clean}" if prefix else f"media/{clean}"

    def _client(self):
        if self._s3_client is not None:
            return self._s3_client
        if self.s3_cfg is None:
            return None
        return media_cdn._s3_client(self.s3_cfg)

    def mirror_to_remote(self, rel_path: str, local_path: Path | None = None) -> dict[str, Any]:
        """将已落盘的媒体文件幂等镜像到 S3/R2/MinIO（未配置对象存储时静默跳过并返回 local）。"""
        src = Path(local_path).resolve() if local_path is not None else self._safe_local(rel_path)
        if not src.is_file():
            raise FileNotFoundError(f"本地媒体文件不存在: {src}")
        if self.s3_cfg is None:
            return {"mirrored": False, "mode": self.mode, "local_path": str(src)}
        key = self._object_key(rel_path)
        client = self._client()
        client.upload_file(str(src), self.s3_cfg.bucket, key)
        pub_url = ""
        if self.s3_cfg.public_base_url:
            pub_url = f"{self.s3_cfg.public_base_url.rstrip('/')}/{key}"
        return {
            "mirrored": True,
            "mode": self.mode,
            "bucket": self.s3_cfg.bucket,
            "key": key,
            "public_url": pub_url,
            "size_bytes": src.stat().st_size,
        }

    def ensure_local(self, rel_path: str) -> Path | None:
        """确保指定相对媒体路径在本地热缓存可用；若本地缺失且启用对象存储，自动从远端拉回。"""
        dst = self._safe_local(rel_path)
        if dst.is_file():
            return dst
        if self.s3_cfg is None:
            return None
        key = self._object_key(rel_path)
        client = self._client()
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.name}.pull.tmp")
        try:
            client.download_file(self.s3_cfg.bucket, key, str(tmp))
            tmp.replace(dst)
            return dst
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            return None

    def describe(self) -> dict[str, Any]:
        disk = shutil.disk_usage(self.root) if self.root.exists() else None
        pg_bak_dir = self.root / ".filmkit_serve" / "backups" / "pg"
        pg_backups = sorted(
            (p for p in pg_bak_dir.glob("filmkit_*.dump") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ) if pg_bak_dir.is_dir() else []
        return {
            "mode": self.mode,
            "multi_node_ready": self.multi_node_ready,
            "bucket": self.s3_cfg.bucket if self.s3_cfg else "",
            "public_base_url": self.s3_cfg.public_base_url if self.s3_cfg else "",
            "disk_total_gb": round(disk.total / (1024 ** 3), 2) if disk else 0.0,
            "disk_free_gb": round(disk.free / (1024 ** 3), 2) if disk else 0.0,
            "disk_used_pct": round((disk.used / disk.total) * 100.0, 1) if disk and disk.total else 0.0,
            "pg_backup_count": len(pg_backups),
            "latest_pg_backup": pg_backups[0].name if pg_backups else "",
        }
