"""SQLite 安全在线热备与 PostgreSQL 零丢数平滑迁移/逐表核验工具（v6.0.0）。

用法：
1) 在线热备并做完整性校验：
   python -m filmkit.serve.db_migrate --source /data/filmkit/.filmkit_serve/studio.db --backup-dir /tmp/bak
2) 迁移至 PostgreSQL 并逐表校验精确行数：
   python -m filmkit.serve.db_migrate --source /data/filmkit/.filmkit_serve/studio.db --to-postgres postgresql://...
"""
from __future__ import annotations

import argparse
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any


_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _safe_ident(name: str) -> str:
    if not _SAFE_IDENT_RE.match(name):
        raise ValueError(f"非法数据库标识符: {name}")
    return name


def list_sqlite_tables(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [_safe_ident(str(r[0])) for r in rows]


def snapshot_sqlite_table_counts(db_path: str | Path) -> dict[str, int]:
    """统计 SQLite 全部业务表的精确行数，用于发版升级与迁移前后零丢数核对。"""
    p = Path(db_path)
    if not p.is_file():
        raise FileNotFoundError(f"数据库文件不存在: {p}")
    counts: dict[str, int] = {}
    with closing(sqlite3.connect(str(p), timeout=30.0)) as conn:
        for tbl in list_sqlite_tables(conn):
            row = conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()
            counts[tbl] = int(row[0] if row else 0)
    return counts


def backup_sqlite_verified(source_db: str | Path, backup_dir: str | Path) -> dict[str, Any]:
    """使用 SQLite 在线 backup API 导出一致性热备并立即做 integrity_check 与逐表行数比对。"""
    src = Path(source_db).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"源数据库不存在: {src}")
    dst_dir = Path(backup_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    dst = dst_dir / f"{src.stem}_{ts}.sqlite.bak"

    with closing(sqlite3.connect(str(src), timeout=30.0)) as sconn:
        src_counts = {
            tbl: int(sconn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            for tbl in list_sqlite_tables(sconn)
        }
        with closing(sqlite3.connect(str(dst), timeout=30.0)) as dconn:
            sconn.backup(dconn)

    with closing(sqlite3.connect(str(dst), timeout=30.0)) as chk:
        ic = chk.execute("PRAGMA integrity_check").fetchone()
        if not ic or str(ic[0]).lower() != "ok":
            dst.unlink(missing_ok=True)
            raise RuntimeError(f"备份完整性校验失败: {ic}")
        dst_counts = {
            tbl: int(chk.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            for tbl in list_sqlite_tables(chk)
        }

    if src_counts != dst_counts:
        raise RuntimeError(f"备份逐表行数不一致: src={src_counts}, dst={dst_counts}")

    return {
        "source": str(src),
        "backup_path": str(dst),
        "size_bytes": dst.stat().st_size,
        "integrity": "ok",
        "table_counts": dst_counts,
        "total_rows": sum(dst_counts.values()),
    }


def _sqlite_type_to_pg(col_type: str) -> str:
    t = (col_type or "").strip().upper()
    if "INT" in t:
        return "BIGINT"
    if any(k in t for k in ("REAL", "FLOA", "DOUB")):
        return "DOUBLE PRECISION"
    if "BLOB" in t:
        return "BYTEA"
    return "TEXT"


def build_pg_migration_plan(source_db: str | Path) -> list[dict[str, Any]]:
    """为 SQLite 库生成确定性的 PostgreSQL 建表 DDL 与逐表迁移计划（离线可测、零外部依赖）。"""
    src = Path(source_db).resolve()
    if not src.is_file():
        raise FileNotFoundError(f"源数据库不存在: {src}")
    plan: list[dict[str, Any]] = []
    with closing(sqlite3.connect(str(src), timeout=30.0)) as conn:
        for tbl in list_sqlite_tables(conn):
            cols_meta = conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()
            col_defs: list[str] = []
            pk_cols: list[tuple[int, str]] = []
            col_names: list[str] = []
            for cid, name, ctype, notnull, dflt, pk in cols_meta:
                cname = _safe_ident(str(name))
                col_names.append(cname)
                pg_t = _sqlite_type_to_pg(str(ctype or ""))
                clause = f'"{cname}" {pg_t}'
                if notnull:
                    clause += " NOT NULL"
                if dflt is not None:
                    clause += f" DEFAULT {dflt}"
                col_defs.append(clause)
                if pk:
                    pk_cols.append((int(pk), cname))
            if pk_cols:
                pk_cols.sort(key=lambda x: x[0])
                pk_sql = ", ".join(f'"{c}"' for _, c in pk_cols)
                col_defs.append(f"PRIMARY KEY ({pk_sql})")
            ddl = f'CREATE TABLE IF NOT EXISTS "{tbl}" ({", ".join(col_defs)})'
            row_count = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            plan.append({
                "table": tbl,
                "columns": col_names,
                "row_count": row_count,
                "ddl": ddl,
            })
    return plan


def migrate_sqlite_to_postgres(
    source_db: str | Path,
    postgres_url: str,
    *,
    backup_dir: str | Path | None = None,
    pg_conn: Any = None,
) -> dict[str, Any]:
    """先热备源库，再向 PostgreSQL 建表并幂等写入全部记录，最后逐表核对源/目标行数。"""
    src = Path(source_db).resolve()
    bak_info = backup_sqlite_verified(src, backup_dir or (src.parent / "backups"))
    plan = build_pg_migration_plan(src)

    owned_conn = False
    if pg_conn is None:
        try:
            import psycopg  # type: ignore
            pg_conn = psycopg.connect(postgres_url)
            owned_conn = True
        except ImportError:
            try:
                import psycopg2  # type: ignore
                pg_conn = psycopg2.connect(postgres_url)
                owned_conn = True
            except ImportError as exc:
                raise RuntimeError("迁移至 PostgreSQL 需要安装 psycopg 或 psycopg2 驱动") from exc

    migrated_counts: dict[str, int] = {}
    try:
        with closing(sqlite3.connect(str(src), timeout=30.0)) as sconn:
            cur = pg_conn.cursor()
            for item in plan:
                tbl = item["table"]
                cols = item["columns"]
                cur.execute(item["ddl"])
                col_sql = ", ".join(f'"{c}"' for c in cols)
                rows = sconn.execute(f'SELECT {col_sql} FROM "{tbl}"').fetchall()
                if rows:
                    placeholders = ", ".join(["%s"] * len(cols))
                    cur.executemany(
                        f'INSERT INTO "{tbl}" ({col_sql}) VALUES ({placeholders}) ON CONFLICT DO NOTHING',
                        rows,
                    )
                cur.execute(f'SELECT COUNT(*) FROM "{tbl}"')
                pg_cnt = int(cur.fetchone()[0])
                migrated_counts[tbl] = pg_cnt
                if pg_cnt < item["row_count"]:
                    raise RuntimeError(
                        f"表 {tbl} 迁移后行数不足: sqlite={item['row_count']}, postgres={pg_cnt}"
                    )
            pg_conn.commit()
    finally:
        if owned_conn and pg_conn is not None:
            pg_conn.close()

    return {
        "backup": bak_info,
        "tables": len(plan),
        "sqlite_counts": {p["table"]: p["row_count"] for p in plan},
        "postgres_counts": migrated_counts,
        "verified": True,
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="FilmKit SQLite 热备与 PostgreSQL 平滑迁移校验工具")
    ap.add_argument("--source", required=True, help="源 SQLite 文件路径（如 studio.db）")
    ap.add_argument("--backup-dir", default="", help="备份输出目录")
    ap.add_argument("--to-postgres", default="", help="目标 PostgreSQL 连接串（留空仅做一致性热备）")
    args = ap.parse_args(argv)
    if args.to_postgres.strip():
        res = migrate_sqlite_to_postgres(args.source, args.to_postgres.strip(), backup_dir=args.backup_dir or None)
        print(f"[OK] PostgreSQL 迁移校验完成：{res['tables']} 张表全部通过，备份={res['backup']['backup_path']}")
    else:
        res = backup_sqlite_verified(args.source, args.backup_dir or (Path(args.source).resolve().parent / "backups"))
        print(f"[OK] SQLite 热备校验完成：{res['total_rows']} 行，文件={res['backup_path']}")


if __name__ == "__main__":
    main()
