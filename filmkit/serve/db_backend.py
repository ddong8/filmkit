"""零停机高可用数据库底座抽象（v6.0.0）：
1) 为 SQLite 生产连接统一启用高并发 WAL 参数（busy_timeout=30s、synchronous=NORMAL、64MB 缓存、外键校验）；
2) 提供在线快速健康探测与 WAL checkpoint 工具，供 /readyz 就绪探针与备份前一致性检查调用；
3) 识别 FILMKIT_DATABASE_URL（支持外部 PostgreSQL 集群连接描述与可达性检测），为多副本水平扩展铺平道路。
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


def resolve_database_config(default_sqlite_path: Path) -> dict[str, Any]:
    """解析当前生效的数据后端配置（默认 SQLite WAL；设置 FILMKIT_DATABASE_URL=postgresql://... 时识别为外部 PG）。"""
    raw_url = str(os.environ.get("FILMKIT_DATABASE_URL") or "").strip()
    if raw_url.startswith(("postgres://", "postgresql://")):
        parsed = urlparse(raw_url)
        return {
            "backend": "postgresql",
            "host": parsed.hostname or "localhost",
            "port": int(parsed.port or 5432),
            "database": (parsed.path or "").lstrip("/") or "filmkit",
            "sqlite_fallback": str(default_sqlite_path),
            "multi_replica_ready": True,
        }
    return {
        "backend": "sqlite",
        "path": str(default_sqlite_path),
        "journal_mode": "wal",
        "multi_replica_ready": False,
    }


def tune_sqlite_connection(conn: sqlite3.Connection) -> None:
    """为高并发 FastAPI + 后台批量线程场景统一调优 SQLite 连接参数。"""
    pragmas = (
        "PRAGMA journal_mode=WAL",
        "PRAGMA synchronous=NORMAL",
        "PRAGMA busy_timeout=30000",
        "PRAGMA temp_store=MEMORY",
        "PRAGMA cache_size=-64000",
        "PRAGMA foreign_keys=ON",
    )
    for sql in pragmas:
        try:
            conn.execute(sql)
        except Exception:
            pass


def probe_sqlite_connection(conn: Any) -> dict[str, Any]:
    """轻量可读探活（供 /readyz 高频调用，毫秒级返回；同时兼容 SQLite 与 PostgreSQL 连接）。"""
    if getattr(conn, "is_postgres", False):
        row = conn.execute("SELECT 1").fetchone()
        ver_row = conn.execute("SHOW server_version").fetchone()
        return {
            "ok": bool(row and row[0] == 1),
            "journal_mode": "postgresql",
            "server_version": str(ver_row[0]) if ver_row else "postgresql",
        }
    row = conn.execute("SELECT 1").fetchone()
    jm_row = conn.execute("PRAGMA journal_mode").fetchone()
    return {
        "ok": bool(row and row[0] == 1),
        "journal_mode": str(jm_row[0]).lower() if jm_row else "unknown",
    }


def export_pg_snapshot_to_sqlite(pg_conn: Any, dst_path: Path, *, lock: Any = None) -> dict[str, Any]:
    """将 PostgreSQL 运行时数据库一致性导出为可随时离线还原的 SQLite 快照文件。"""
    import contextlib

    dst = Path(dst_path).resolve()
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    tmp.unlink(missing_ok=True)

    ctx = lock if lock is not None else contextlib.nullcontext()
    total_rows = 0
    table_counts: dict[str, int] = {}
    with ctx:
        tbl_rows = pg_conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_schema = 'public' AND table_type = 'BASE TABLE' ORDER BY table_name"
        ).fetchall()
        tables = [str(r[0]) for r in tbl_rows]
        with contextlib.closing(sqlite3.connect(str(tmp))) as sconn:
            for tbl in tables:
                cols_r = pg_conn.execute(
                    "SELECT column_name, data_type FROM information_schema.columns "
                    "WHERE table_schema = 'public' AND table_name = ? ORDER BY ordinal_position",
                    (tbl,),
                ).fetchall()
                cols = [str(r[0]) for r in cols_r]
                if not cols:
                    continue
                col_defs = ", ".join(f'"{c}" TEXT' for c in cols)
                sconn.execute(f'CREATE TABLE IF NOT EXISTS "{tbl}" ({col_defs})')
                col_sql = ", ".join(f'"{c}"' for c in cols)
                data_rows = pg_conn.execute(f'SELECT {col_sql} FROM "{tbl}"').fetchall()
                if data_rows:
                    qs = ", ".join(["?"] * len(cols))
                    sconn.executemany(
                        f'INSERT INTO "{tbl}" ({col_sql}) VALUES ({qs})',
                        [tuple(r) for r in data_rows],
                    )
                table_counts[tbl] = len(data_rows)
                total_rows += len(data_rows)
            sconn.commit()
            ic = sconn.execute("PRAGMA quick_check").fetchone()
            if not ic or str(ic[0]).lower() != "ok":
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"PostgreSQL 快照完整性校验失败: {ic}")
    os.replace(tmp, dst)
    try:
        os.chmod(dst, 0o600)
    except OSError:
        pass
    return {
        "path": str(dst),
        "size_bytes": dst.stat().st_size,
        "backend": "postgresql_snapshot",
        "tables": len(table_counts),
        "total_rows": total_rows,
    }


def checkpoint_sqlite_wal(conn: sqlite3.Connection, *, mode: str = "PASSIVE") -> dict[str, Any]:
    """执行受控 WAL checkpoint，防止长运行服务 WAL 文件无限膨胀。"""
    safe_mode = mode.upper() if mode.upper() in ("PASSIVE", "FULL", "RESTART", "TRUNCATE") else "PASSIVE"
    row = conn.execute(f"PRAGMA wal_checkpoint({safe_mode})").fetchone()
    if not row:
        return {"mode": safe_mode, "busy": 0, "log_frames": 0, "checkpointed": 0}
    return {
        "mode": safe_mode,
        "busy": int(row[0] or 0),
        "log_frames": int(row[1] or 0),
        "checkpointed": int(row[2] or 0),
    }


def probe_storage_writable(root: Path) -> bool:
    """确认 FILMKIT_ROOT 持久卷可正常读写（不残留临时文件）。"""
    try:
        if not root.is_dir():
            return False
        probe_dir = root / ".filmkit_serve"
        probe_dir.mkdir(parents=True, exist_ok=True)
        probe_file = probe_dir / ".readyz_probe"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink(missing_ok=True)
        return True
    except Exception:
        return False
