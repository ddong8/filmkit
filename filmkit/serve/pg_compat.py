"""SQLite / PostgreSQL 统一运行时兼容层（v6.1.0）：
提供与 sqlite3.Connection / sqlite3.Row 行为完全等价的 PostgreSQL (psycopg v3) 包装器，
让 StudioStore、TaskStore 与 Worker 在默认单机 SQLite WAL 与生产多副本 PostgreSQL 之间无缝切换。
"""
from __future__ import annotations

from decimal import Decimal
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Sequence


def _normalize_pg_val(v: Any) -> Any:
    """将 PostgreSQL 返回的 Decimal 规整为与 SQLite 一致的 int/float，保证 JSON 序列化与类型兼容。"""
    if isinstance(v, Decimal):
        exp = v.as_tuple().exponent
        if isinstance(exp, int) and exp >= 0:
            return int(v)
        return float(v)
    return v


class CompatRow:
    """同时支持 row['col']、row[0]、dict(row) 与 list(row)，行为与 sqlite3.Row 等价。"""

    __slots__ = ("_cols", "_vals", "_map")

    def __init__(self, cols: Sequence[str], vals: Sequence[Any]):
        self._cols = tuple(cols)
        self._vals = tuple(vals)
        self._map = {c: v for c, v in zip(self._cols, self._vals)}

    def keys(self) -> tuple[str, ...]:
        return self._cols

    def __getitem__(self, key: str | int) -> Any:
        if isinstance(key, int):
            return self._vals[key]
        return self._map[key]

    def __iter__(self):
        return iter(self._vals)

    def __len__(self) -> int:
        return len(self._vals)

    def __contains__(self, key: object) -> bool:
        return key in self._map

    def __eq__(self, other: object) -> bool:
        if isinstance(other, CompatRow):
            return self._vals == other._vals
        if isinstance(other, tuple):
            return self._vals == other
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self._vals)

    def __repr__(self) -> str:
        return f"CompatRow({self._map!r})"


class CompatCursor:
    """轻量游标结果封装：支持 fetchone/fetchall/迭代与 rowcount。"""

    def __init__(self, rows: list[CompatRow], rowcount: int = -1):
        self._rows = rows
        self._pos = 0
        self.rowcount = rowcount

    def fetchone(self) -> CompatRow | None:
        if self._pos >= len(self._rows):
            return None
        r = self._rows[self._pos]
        self._pos += 1
        return r

    def fetchall(self) -> list[CompatRow]:
        rest = self._rows[self._pos :]
        self._pos = len(self._rows)
        return rest

    def __iter__(self):
        while self._pos < len(self._rows):
            yield self._rows[self._pos]
            self._pos += 1

    def close(self) -> None:
        return None


def _split_top_level_args(expr: str) -> list[str]:
    """按顶层逗号切分函数实参列表（忽略嵌套括号与单引号字面量）。"""
    args: list[str] = []
    buf: list[str] = []
    depth = 0
    in_single = False
    i = 0
    n = len(expr)
    while i < n:
        ch = expr[i]
        if ch == "'":
            buf.append(ch)
            if in_single and i + 1 < n and expr[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
            continue
        if not in_single:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                args.append("".join(buf).strip())
                buf = []
                i += 1
                continue
        buf.append(ch)
        i += 1
    args.append("".join(buf).strip())
    return args


def _rewrite_sqlite_functions(sql: str) -> str:
    """将 SQLite 方言函数与语法无损重写为 PostgreSQL 语法（跳过单引号字面量，支持任意括号嵌套）：
    - 多参标量 MAX(a, b) / MIN(a, b) -> GREATEST(a, b) / LEAST(a, b)（严格保留单参聚合 MAX(col)/MIN(col)）
    - IFNULL(a, b) -> COALESCE(a, b)
    - GROUP_CONCAT([DISTINCT] expr) -> STRING_AGG([DISTINCT] CAST(expr AS TEXT), ',')
    - ROUND(expr, n) -> ROUND(CAST((expr) AS numeric), n)
    - LIMIT -1 -> LIMIT ALL
    """
    target_funcs = {"max", "min", "ifnull", "group_concat", "round"}
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
            continue
        if not in_single and (ch.isalpha() or ch == "_"):
            j = i
            while j < n and (sql[j].isalnum() or sql[j] == "_"):
                j += 1
            ident = sql[i:j]
            ident_low = ident.lower()
            # LIMIT -1 -> LIMIT ALL
            if ident_low == "limit":
                m_neg = re.match(r"\s+-\s*1\b", sql[j:])
                if m_neg:
                    out.append(ident + " ALL")
                    i = j + m_neg.end()
                    continue
            # 检查函数调用
            if ident_low in target_funcs and j < n and sql[j] == "(":
                # 定位匹配的右括号
                depth = 1
                k = j + 1
                sub_single = False
                while k < n and depth > 0:
                    c2 = sql[k]
                    if c2 == "'":
                        if sub_single and k + 1 < n and sql[k + 1] == "'":
                            k += 2
                            continue
                        sub_single = not sub_single
                    elif not sub_single:
                        if c2 == "(":
                            depth += 1
                        elif c2 == ")":
                            depth -= 1
                    k += 1
                if depth == 0:
                    inner = sql[j + 1 : k - 1]
                    rewritten_inner = _rewrite_sqlite_functions(inner)
                    args = _split_top_level_args(rewritten_inner)
                    if ident_low == "max" and len(args) >= 2:
                        out.append(f"GREATEST({', '.join(args)})")
                    elif ident_low == "min" and len(args) >= 2:
                        out.append(f"LEAST({', '.join(args)})")
                    elif ident_low == "ifnull" and len(args) == 2:
                        out.append(f"COALESCE({args[0]}, {args[1]})")
                    elif ident_low == "group_concat" and len(args) >= 1:
                        raw_arg = args[0]
                        sep = args[1] if len(args) >= 2 else "','"
                        m_dist = re.match(r"^DISTINCT\s+(.+)$", raw_arg, re.I | re.S)
                        if m_dist:
                            out.append(f"STRING_AGG(DISTINCT CAST({m_dist.group(1)} AS TEXT), {sep})")
                        else:
                            out.append(f"STRING_AGG(CAST({raw_arg} AS TEXT), {sep})")
                    elif ident_low == "round" and len(args) == 2:
                        out.append(f"ROUND(CAST(({args[0]}) AS numeric), {args[1]})")
                    else:
                        out.append(f"{ident}({rewritten_inner})")
                    i = k
                    continue
            out.append(ident)
            i = j
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _replace_qmarks_and_escape_percent(sql: str, *, is_mapping: bool = False) -> str:
    """将 SQL 中非字符串字面量区域的 `?` 替换为 `%s`（或将 `:name` 替换为 `%(name)s`），并转义原有 `%`。"""
    out: list[str] = []
    in_single = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_single and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
            continue
        if ch == "%":
            out.append("%%")
            i += 1
            continue
        if not in_single and is_mapping and ch == ":":
            if i + 1 < n and sql[i + 1] == ":":
                out.append("::")
                i += 2
                continue
            j = i + 1
            if j < n and (sql[j].isalpha() or sql[j] == "_"):
                while j < n and (sql[j].isalnum() or sql[j] == "_"):
                    j += 1
                name = sql[i + 1 : j]
                out.append(f"%({name})s")
                i = j
                continue
        if ch == "?" and not in_single and not is_mapping:
            out.append("%s")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


_PRAGMA_TABLE_INFO_RE = re.compile(r'^\s*PRAGMA\s+table_info\(\s*["\']?([A-Za-z_][A-Za-z0-9_]*)["\']?\s*\)\s*;?\s*$', re.I)
_PRAGMA_NOOP_RE = re.compile(
    r"^\s*PRAGMA\s+(synchronous|busy_timeout|cache_size|temp_store|foreign_keys|wal_checkpoint)\b", re.I
)
_INSERT_OR_REPLACE_EP_REV_RE = re.compile(
    r"^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+episode_reviews\s+VALUES\s*\(\s*\?\s*,\s*\?\s*\)\s*;?\s*$",
    re.I,
)
_INSERT_OR_IGNORE_RE = re.compile(r"^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+", re.I)


def translate_sqlite_to_pg(sql: str, *, is_mapping: bool = False) -> tuple[str | None, list[CompatRow] | None]:
    """将单条 SQLite SQL 精准翻译为 PostgreSQL SQL。
    若为可直接在客户端模拟的 PRAGMA，返回 (None, static_rows)。
    """
    s = (sql or "").strip()
    if not s:
        return None, []

    low = s.lower().rstrip(";").strip()
    if low in ("pragma journal_mode=wal", "pragma journal_mode"):
        return None, [CompatRow(("journal_mode",), ("postgresql",))]
    if low in ("pragma quick_check", "pragma integrity_check"):
        return None, [CompatRow(("integrity_check",), ("ok",))]
    if _PRAGMA_NOOP_RE.match(s):
        return None, [CompatRow(("ok",), (0,))]

    m_ti = _PRAGMA_TABLE_INFO_RE.match(s)
    if m_ti:
        tbl = m_ti.group(1)
        pg_sql = (
            "SELECT (ordinal_position - 1) AS cid, column_name AS name, data_type AS type, "
            "CASE WHEN is_nullable = 'NO' THEN 1 ELSE 0 END AS notnull, "
            "column_default AS dflt_value, 0 AS pk "
            "FROM information_schema.columns "
            f"WHERE table_schema = 'public' AND table_name = '{tbl}' "
            "ORDER BY ordinal_position"
        )
        return pg_sql, None

    if low == "begin immediate":
        return "BEGIN", None

    if "sqlite_master" in low:
        if "and name=?" in low or "and name = ?" in low:
            return (
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = %s",
                None,
            )
        if "and name='episode_reviews'" in low:
            return (
                "SELECT 1 FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name = 'episode_reviews'",
                None,
            )
        if "select name from sqlite_master" in low:
            return (
                "SELECT table_name AS name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY table_name",
                None,
            )
        return (
            "SELECT 1 FROM information_schema.tables WHERE table_schema = 'public' LIMIT 1",
            None,
        )

    if _INSERT_OR_REPLACE_EP_REV_RE.match(s):
        return (
            "INSERT INTO episode_reviews (episode_id, selection_json) VALUES (%s, %s) "
            "ON CONFLICT (episode_id) DO UPDATE SET selection_json = excluded.selection_json",
            None,
        )

    if _INSERT_OR_IGNORE_RE.match(s):
        body = _INSERT_OR_IGNORE_RE.sub("INSERT INTO ", s, count=1).rstrip(";")
        body = _rewrite_sqlite_functions(body)
        return _replace_qmarks_and_escape_percent(body, is_mapping=is_mapping) + " ON CONFLICT DO NOTHING", None

    # DDL 列类型适配（SQLite INTEGER/REAL/BLOB -> PostgreSQL BIGINT/DOUBLE PRECISION/BYTEA）
    if low.startswith(("create table", "alter table")):
        ddl = re.sub(r"\bINTEGER\b", "BIGINT", s)
        ddl = re.sub(r"\bREAL\b", "DOUBLE PRECISION", ddl)
        ddl = re.sub(r"\bBLOB\b", "BYTEA", ddl)
        return _replace_qmarks_and_escape_percent(ddl, is_mapping=is_mapping), None

    rewritten = _rewrite_sqlite_functions(s)
    return _replace_qmarks_and_escape_percent(rewritten, is_mapping=is_mapping), None


def _split_sql_script(script: str) -> list[str]:
    """安全按分号切分多语句 DDL 脚本（忽略单引号字面量与 -- 行注释）。"""
    stmts: list[str] = []
    buf: list[str] = []
    in_single = False
    i = 0
    n = len(script)
    while i < n:
        ch = script[i]
        if not in_single and ch == "-" and i + 1 < n and script[i + 1] == "-":
            while i < n and script[i] != "\n":
                i += 1
            continue
        if ch == "'":
            buf.append(ch)
            if in_single and i + 1 < n and script[i + 1] == "'":
                buf.append("'")
                i += 2
                continue
            in_single = not in_single
            i += 1
            continue
        if ch == ";" and not in_single:
            piece = "".join(buf).strip()
            if piece:
                stmts.append(piece)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        stmts.append(tail)
    return stmts


class PgCompatConnection:
    """PostgreSQL 连接包装器：对外暴露与 sqlite3.Connection 一致的同步接口，支持断线自动重连。"""

    is_postgres = True

    def __init__(self, dsn: str, *, connect_timeout: int = 10, raw_conn: Any = None):
        self.dsn = dsn
        self.connect_timeout = connect_timeout
        self._in_explicit_tx = False
        self._conn = raw_conn if raw_conn is not None else self._open_raw()

    def _open_raw(self):
        try:
            import psycopg  # type: ignore
        except ImportError as exc:
            raise RuntimeError("启用 PostgreSQL 运行时后端需要安装 psycopg[binary]") from exc
        return psycopg.connect(
            self.dsn,
            connect_timeout=self.connect_timeout,
            autocommit=False,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )

    def _ensure_conn(self):
        if self._conn is None or getattr(self._conn, "closed", False):
            self._in_explicit_tx = False
            self._conn = self._open_raw()
        return self._conn

    @staticmethod
    def _is_idle(conn: Any) -> bool:
        try:
            return int(getattr(getattr(conn, "info", None), "transaction_status", 0)) == 0
        except Exception:
            return True

    def execute(self, sql: str, params: Any = None) -> CompatCursor:
        is_map = isinstance(params, dict)
        pg_sql, static_rows = translate_sqlite_to_pg(sql, is_mapping=is_map)
        if pg_sql is None:
            return CompatCursor(static_rows or [], rowcount=len(static_rows or []))
        conn = self._ensure_conn()
        if pg_sql == "BEGIN":
            self._in_explicit_tx = True
            if not self._is_idle(conn):
                return CompatCursor([], rowcount=-1)

        was_idle = self._is_idle(conn)
        is_read_only = pg_sql.lstrip().lower().startswith(("select ", "show "))

        for attempt in range(2):
            try:
                with conn.cursor() as cur:
                    if params is None or (not is_map and len(params) == 0):
                        cur.execute(pg_sql)
                    elif is_map:
                        cur.execute(pg_sql, params)
                    else:
                        cur.execute(pg_sql, tuple(params))
                    rc = int(cur.rowcount) if cur.rowcount is not None else -1
                    if cur.description:
                        cols = [str(d[0]) for d in cur.description]
                        raw_rows = cur.fetchall()
                        rows = [CompatRow(cols, tuple(_normalize_pg_val(v) for v in r)) for r in raw_rows]
                    else:
                        rows = []
                # 纯读查询（从 IDLE 发起且不在显式事务中）立即结束只读事务，避免产生 idle in transaction 长锁
                if was_idle and is_read_only and not self._in_explicit_tx:
                    try:
                        conn.commit()
                    except Exception:
                        pass
                return CompatCursor(rows, rowcount=rc)
            except Exception as exc:
                cls_name = type(exc).__name__
                is_conn_drop = cls_name in ("OperationalError", "InterfaceError") or getattr(conn, "closed", False)
                if attempt == 0 and was_idle and is_conn_drop:
                    try:
                        conn.close()
                    except Exception:
                        pass
                    self._in_explicit_tx = False
                    conn = self._open_raw()
                    self._conn = conn
                    continue
                try:
                    conn.rollback()
                except Exception:
                    pass
                self._in_explicit_tx = False
                raise
        return CompatCursor([], rowcount=-1)

    def executemany(self, sql: str, seq_of_params: Iterable[Sequence[Any]]) -> CompatCursor:
        pg_sql, static_rows = translate_sqlite_to_pg(sql)
        if pg_sql is None:
            return CompatCursor(static_rows or [], rowcount=0)
        conn = self._ensure_conn()
        rows_list = [tuple(p) for p in seq_of_params]
        if not rows_list:
            return CompatCursor([], rowcount=0)
        try:
            with conn.cursor() as cur:
                cur.executemany(pg_sql, rows_list)
                rc = int(cur.rowcount) if cur.rowcount is not None else len(rows_list)
                return CompatCursor([], rowcount=rc)
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            self._in_explicit_tx = False
            raise

    def executescript(self, script: str) -> None:
        for stmt in _split_sql_script(script):
            self.execute(stmt)
        self.commit()

    def commit(self) -> None:
        self._in_explicit_tx = False
        if self._conn is not None and not getattr(self._conn, "closed", False):
            self._conn.commit()

    def rollback(self) -> None:
        self._in_explicit_tx = False
        if self._conn is not None and not getattr(self._conn, "closed", False):
            self._conn.rollback()

    def __enter__(self) -> "PgCompatConnection":
        self._ensure_conn()
        self._in_explicit_tx = True
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is None:
            self.commit()
        else:
            self.rollback()

    def close(self) -> None:
        if self._conn is not None and not getattr(self._conn, "closed", False):
            try:
                self._conn.commit()
            except Exception:
                pass
            try:
                self._conn.close()
            except Exception:
                pass


def effective_database_url(explicit_url: str | None = None) -> str:
    url = str(explicit_url if explicit_url is not None else (os.environ.get("FILMKIT_DATABASE_URL") or "")).strip()
    if url.startswith(("postgres://", "postgresql://")):
        return url
    return ""


def open_filmkit_db(
    sqlite_path: Path,
    *,
    db_url: str | None = None,
    timeout: float = 15.0,
    readonly: bool = False,
):
    """统一数据库连接工厂：存在有效 PostgreSQL URL 时返回 PgCompatConnection，否则返回调优后的 SQLite WAL 连接。"""
    pg_url = effective_database_url(db_url)
    if pg_url:
        return PgCompatConnection(pg_url)
    if readonly:
        conn = sqlite3.connect(sqlite_path.resolve().as_uri() + "?mode=ro", uri=True, timeout=timeout)
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        return conn
    from filmkit.serve.db_backend import tune_sqlite_connection

    sqlite_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(sqlite_path), check_same_thread=False, timeout=timeout)
    conn.row_factory = sqlite3.Row
    tune_sqlite_connection(conn)
    return conn
