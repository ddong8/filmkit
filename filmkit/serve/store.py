"""SQLite 任务队列存储。

一个任务 = 一份分镜配置(config yaml 的文本/路径)。状态机:
    queued -> running -> succeeded | failed | canceled
只回收过期租约，滚动更新期间仍在续约的任务继续由原进程负责。

只依赖标准库,线程安全(WAL + 全局锁,单进程内串行),纯逻辑可单测。
"""
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

# 状态机允许的迁移;cancel 只对 queued/running 有意义
TERMINAL = {"succeeded", "failed", "canceled"}
STATUSES = ("queued", "running", "succeeded", "failed", "canceled")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    config_text TEXT NOT NULL,
    host        TEXT NOT NULL,
    workdir     TEXT NOT NULL,
    priority    INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'queued',
    exit_code   INTEGER,
    final_output TEXT,
    error       TEXT,
    log_path    TEXT,
    pid         INTEGER,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    started_at  REAL,
    finished_at REAL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    tenant_id   TEXT NOT NULL DEFAULT 'default'
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, priority, created_at);
CREATE INDEX IF NOT EXISTS idx_queued_order ON tasks(status, priority DESC, created_at, id) WHERE status='queued';
CREATE TABLE IF NOT EXISTS render_leases (
    task_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    directory TEXT NOT NULL UNIQUE,
    slot TEXT NOT NULL UNIQUE,
    expires REAL NOT NULL
);
"""


def backup_before_schema(conn, db_path, table):
    """首次引入租约或审核记录前，用 SQLite 在线备份包含 WAL 的完整旧库。"""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
        return
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return
    directory = db_path.parent / "backups"
    directory.mkdir(mode=0o700, exist_ok=True)
    dest = directory / f"{db_path.name}.before-{table}-{uuid.uuid4().hex}.bak"
    tmp = dest.with_suffix(".tmp")
    tmp.touch(mode=0o600, exist_ok=False)
    with closing(sqlite3.connect(tmp)) as backup:
        conn.backup(backup)
        if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise RuntimeError("数据库备份校验失败，已中止升级")
    tmp.replace(dest)


class TaskStore:
    LEASE_SECONDS = 90

    def __init__(self, db_path, *, db_url: str | None = None):
        self.owner = uuid.uuid4().hex
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.RLock()
        from filmkit.serve.pg_compat import open_filmkit_db
        self._conn = open_filmkit_db(db_path, db_url=db_url, timeout=15.0)
        self.is_postgres = bool(getattr(self._conn, "is_postgres", False))
        if not self.is_postgres:
            backup_before_schema(self._conn, db_path, "render_leases")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            cols = {r[1] for r in self._conn.execute("PRAGMA table_info(tasks)").fetchall()}
            if "tenant_id" not in cols:
                self._conn.execute("ALTER TABLE tasks ADD COLUMN tenant_id TEXT NOT NULL DEFAULT 'default'")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_tasks_tenant_created ON tasks(tenant_id, created_at DESC)")
            self._conn.commit()

    def backup_to(self, dst_path: Path, *, keep_latest: int = 7, prune_prefix: str = "") -> dict:
        if self.is_postgres:
            from filmkit.serve.db_backend import export_pg_snapshot_to_sqlite
            return export_pg_snapshot_to_sqlite(self._conn, Path(dst_path), lock=self._lock)
        from filmkit.serve.security import sqlite_online_backup
        return sqlite_online_backup(
            self._conn, Path(dst_path), lock=self._lock, keep_latest=keep_latest, prune_prefix=prune_prefix,
        )

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except Exception:
                pass

    # ---------- 建 / 查 ----------
    def add_task(self, title, config_text, host, workdir, priority=0, tenant_id="default"):
        now = time.time()
        tid = uuid.uuid4().hex[:12]
        row = {
            "id": tid, "title": title, "config_text": config_text, "host": host,
            "workdir": workdir, "priority": int(priority), "status": "queued",
            "created_at": now, "updated_at": now, "tenant_id": str(tenant_id or "default"),
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO tasks(id,title,config_text,host,workdir,priority,status,"
                "created_at,updated_at,tenant_id) VALUES(:id,:title,:config_text,:host,:workdir,"
                ":priority,:status,:created_at,:updated_at,:tenant_id)", row)
            self._conn.commit()
        return self.get(tid)

    def get(self, tid):
        with self._lock:
            cur = self._conn.execute("SELECT * FROM tasks WHERE id=?", (tid,))
            row = cur.fetchone()
        return dict(row) if row else None

    def list_tasks(self, status=None, limit=200, tenant_id=None):
        """按 状态(可选)与租户(可选)过滤;同状态内 优先级高在前、先提交在前。"""
        q = "SELECT * FROM tasks"
        where = []
        args = []
        if status:
            where.append("status=?")
            args.append(status)
        if tenant_id:
            where.append("tenant_id=?")
            args.append(str(tenant_id))
        if where:
            q += " WHERE " + " AND ".join(where)
        q += " ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END," \
             " priority DESC, created_at ASC, id ASC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            cur = self._conn.execute(q, args)
            return [dict(r) for r in cur.fetchall()]

    def iter_queued(self, page_size=128):
        """按优先级、提交时间、ID 分页。领取会使队列缩短，不能按行数跳页。"""
        if page_size < 1:
            raise ValueError("page_size 必须为正数")
        cursor = None
        query = "SELECT id, host, config_text, priority, created_at FROM tasks WHERE status='queued'"
        order = " ORDER BY priority DESC, created_at, id LIMIT ?"
        while True:
            # 优先级倒序、时间正序。分两个连续索引区间查，避免每页从队头重扫同优先级任务。
            with self._lock:
                if cursor is None:
                    rows = self._conn.execute(query + order, (page_size,)).fetchall()
                else:
                    rows = self._conn.execute(
                        query + " AND priority=? AND (created_at, id) > (?, ?)" + order, (*cursor, page_size)
                    ).fetchall()
                    if len(rows) < page_size:
                        rows.extend(self._conn.execute(
                            query + " AND priority<?" + order, (cursor[0], page_size - len(rows))
                        ).fetchall())
            # 释放数据库锁之后才能探测远程显存或派发任务。
            for row in rows:
                yield dict(row)
            if len(rows) < page_size:
                return
            last = rows[-1]
            cursor = (last["priority"], last["created_at"], last["id"])

    def count(self, status=None):
        q = "SELECT COUNT(*) AS n FROM tasks"
        args = []
        if status:
            q += " WHERE status=?"
            args.append(status)
        with self._lock:
            cur = self._conn.execute(q, args)
            return dict(cur.fetchone())["n"]

    def running_configs(self):
        """包括其他调度实例持有的任务，避免交接时把正在出片的机器判为空闲。"""
        with self._lock:
            return [dict(row) for row in self._conn.execute("SELECT config_text FROM tasks WHERE status='running'")]

    # ---------- 状态迁移 ----------
    def _set(self, tid, **fields):
        fields["updated_at"] = time.time()
        keys = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._conn.execute(f"UPDATE tasks SET {keys} WHERE id=?",
                               (*fields.values(), tid))
            self._conn.commit()

    def claim(self, tid, *, root=None, slot=None, expected_host=None):
        """同一事务内抢占任务、输出目录和算力槽位。"""
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute(
                "SELECT workdir, attempts, host FROM tasks WHERE id=? AND status='queued'", (tid,)
            ).fetchone()
            if not row or (expected_host is not None and row["host"] != expected_host):
                return False
            now = time.time()
            directory = str((Path(root or self.db_path.parent) / row["workdir"]).resolve())
            acquired = self._conn.execute(
                "INSERT OR IGNORE INTO render_leases VALUES (?,?,?,?,?,?)",
                (tid, self.owner, row["attempts"] + 1, directory, slot or tid, now + self.LEASE_SECONDS))
            if not acquired.rowcount:
                return False
            self._conn.execute(
                "UPDATE tasks SET status='running', started_at=?, attempts=attempts+1, updated_at=? WHERE id=?",
                (now, now, tid))
            return True

    def renew(self, tid, attempt):
        with self._lock, self._conn:
            now = time.time()
            return bool(self._conn.execute(
                "UPDATE render_leases SET expires=? WHERE task_id=? AND owner=? AND attempt=? AND expires>?",
                (now + self.LEASE_SECONDS, tid, self.owner, attempt, now)).rowcount)

    def _complete(self, tid, attempt, **values):
        with self._lock, self._conn:
            now = time.time()
            if attempt is None:
                released = self._conn.execute(
                    "DELETE FROM render_leases WHERE task_id=? AND owner=? AND expires>?",
                    (tid, self.owner, now),
                )
            else:
                released = self._conn.execute(
                    "DELETE FROM render_leases WHERE task_id=? AND owner=? AND expires>? AND attempt=?",
                    (tid, self.owner, now, attempt),
                )
            if not released.rowcount:
                return False
            keys = ", ".join(f"{key}=?" for key in values)
            return bool(self._conn.execute(
                f"UPDATE tasks SET {keys}, updated_at=?, pid=NULL WHERE id=? AND status='running'",
                (*values.values(), now, tid)).rowcount)

    def set_running_pid(self, tid, pid):
        self._set(tid, pid=pid)

    def update_host(self, tid, host):
        """仅更新仍在排队的任务目标 ComfyUI 地址(例如新云算力就绪后自动回填)。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET host=?, updated_at=? WHERE id=? AND status='queued'",
                (host, time.time(), tid),
            )
            self._conn.commit()
            return cur.rowcount > 0

    def requeue(self, tid, error=None, *, attempt=None):
        """running -> queued(自动重试用)。保留 attempts(claim 时会再 +1),
        清掉残留的 pid,把这次失败原因记到 error 里方便排查。返回是否改到。"""
        return self._complete(tid, attempt, status="queued", exit_code=None, final_output=None, error=error)

    def set_log_path(self, tid, log_path):
        self._set(tid, log_path=str(log_path))

    def finish(self, tid, status, exit_code=None, final_output=None, error=None, *, attempt=None):
        """running -> 终态。status 必须是 succeeded/failed/canceled 之一。"""
        if status not in TERMINAL:
            raise ValueError(f"finish 只接受终态,收到 {status!r}")
        return self._complete(tid, attempt, status=status, exit_code=exit_code, final_output=final_output,
                              error=error, finished_at=time.time())

    def cancel(self, tid):
        """queued/running -> canceled(标记;running 的实际终止由 worker 完成)。返回是否改到。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='canceled', updated_at=?,"
                " finished_at=CASE WHEN status='running' THEN ? ELSE finished_at END,"
                " error='canceled by user' WHERE id=? AND status IN ('queued','running')",
                (time.time(), time.time(), tid))
            if cur.rowcount:
                self._conn.execute("DELETE FROM render_leases WHERE task_id=?", (tid,))
            self._conn.commit()
            return cur.rowcount > 0

    def retry(self, tid):
        """终态 -> queued(清掉上次的结果,重跑)。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='queued', exit_code=NULL, final_output=NULL,"
                " error=NULL, finished_at=NULL, updated_at=? WHERE id=? AND status IN "
                "('succeeded','failed','canceled')",
                (time.time(), tid))
            self._conn.commit()
            return cur.rowcount > 0

    def delete(self, tid):
        """删任务(只删记录,不动产物文件)。返回是否删到。"""
        with self._lock:
            cur = self._conn.execute("DELETE FROM tasks WHERE id=? AND status!='running'", (tid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- 重启恢复 ----------
    def recover(self):
        """旧版未持有租约的任务仅在升级交接窗口结束后回收。"""
        with self._lock, self._conn:
            now = time.time()
            self._conn.execute("DELETE FROM render_leases WHERE expires<=?", (now,))
            rows = self._conn.execute(
                "UPDATE tasks SET status='queued', error='lease expired', updated_at=?, pid=NULL "
                "WHERE status='running' AND updated_at<=? AND NOT EXISTS "
                "(SELECT 1 FROM render_leases WHERE task_id=tasks.id) RETURNING id",
                (now, now - self.LEASE_SECONDS))
            return [r["id"] for r in rows]

    # ---------- 小工具 ----------
    def log_file(self, tid, log_dir):
        """每个任务一个日志文件,worker 往里追加。"""
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / f"{tid}.log"
