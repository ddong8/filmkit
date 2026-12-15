"""SQLite 任务队列存储。

一个任务 = 一份分镜配置(config yaml 的文本/路径)。状态机:
    queued -> running -> succeeded | failed | canceled
重启时把上次没跑完的 running 回收成 queued(幂等,产物已存盘的镜头会被 make_film 跳过)。

只依赖标准库,线程安全(WAL + 全局锁,单进程内串行),纯逻辑可单测。
"""
import sqlite3
import threading
import time
import uuid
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
    attempts    INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, priority, created_at);
"""


class TaskStore:
    def __init__(self, db_path):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False, timeout=15.0)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=15000")
        self._conn.execute("PRAGMA cache_size=-16000")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._conn.commit()

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except sqlite3.Error:
                pass

    # ---------- 建 / 查 ----------
    def add_task(self, title, config_text, host, workdir, priority=0):
        now = time.time()
        tid = uuid.uuid4().hex[:12]
        row = {
            "id": tid, "title": title, "config_text": config_text, "host": host,
            "workdir": workdir, "priority": int(priority), "status": "queued",
            "created_at": now, "updated_at": now,
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO tasks(id,title,config_text,host,workdir,priority,status,"
                "created_at,updated_at) VALUES(:id,:title,:config_text,:host,:workdir,"
                ":priority,:status,:created_at,:updated_at)", row)
            self._conn.commit()
        return self.get(tid)

    def get(self, tid):
        with self._lock:
            cur = self._conn.execute("SELECT * FROM tasks WHERE id=?", (tid,))
            row = cur.fetchone()
        return dict(row) if row else None

    def list_tasks(self, status=None, limit=200):
        """按 状态(可选)过滤;同状态内 优先级高在前、先提交在前。"""
        q = "SELECT * FROM tasks"
        args = []
        if status:
            q += " WHERE status=?"
            args.append(status)
        q += " ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 ELSE 2 END," \
             " priority DESC, created_at ASC LIMIT ?"
        args.append(int(limit))
        with self._lock:
            cur = self._conn.execute(q, args)
            return [dict(r) for r in cur.fetchall()]

    def count(self, status=None):
        q = "SELECT COUNT(*) AS n FROM tasks"
        args = []
        if status:
            q += " WHERE status=?"
            args.append(status)
        with self._lock:
            cur = self._conn.execute(q, args)
            return dict(cur.fetchone())["n"]

    # ---------- 状态迁移 ----------
    def _set(self, tid, **fields):
        fields["updated_at"] = time.time()
        keys = ", ".join(f"{k}=?" for k in fields)
        with self._lock:
            self._conn.execute(f"UPDATE tasks SET {keys} WHERE id=?",
                               (*fields.values(), tid))
            self._conn.commit()

    def claim(self, tid):
        """queued -> running(原子:仅当当前还是 queued 才成功)。返回是否抢到。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='running', started_at=?, attempts=attempts+1,"
                " updated_at=? WHERE id=? AND status='queued'",
                (time.time(), time.time(), tid))
            self._conn.commit()
            return cur.rowcount > 0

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

    def requeue(self, tid, error=None):
        """running -> queued(自动重试用)。保留 attempts(claim 时会再 +1),
        清掉残留的 pid,把这次失败原因记到 error 里方便排查。返回是否改到。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='queued', exit_code=NULL, final_output=NULL,"
                " error=?, updated_at=?, pid=NULL WHERE id=? AND status='running'",
                (error, time.time(), tid))
            self._conn.commit()
            return cur.rowcount > 0

    def set_log_path(self, tid, log_path):
        self._set(tid, log_path=str(log_path))

    def finish(self, tid, status, exit_code=None, final_output=None, error=None):
        """running -> 终态。status 必须是 succeeded/failed/canceled 之一。"""
        if status not in TERMINAL:
            raise ValueError(f"finish 只接受终态,收到 {status!r}")
        self._set(tid, status=status, exit_code=exit_code, final_output=final_output,
                  error=error, finished_at=time.time())

    def cancel(self, tid):
        """queued/running -> canceled(标记;running 的实际终止由 worker 完成)。返回是否改到。"""
        with self._lock:
            cur = self._conn.execute(
                "UPDATE tasks SET status='canceled', updated_at=?,"
                " finished_at=CASE WHEN status='running' THEN ? ELSE finished_at END,"
                " error='canceled by user' WHERE id=? AND status IN ('queued','running')",
                (time.time(), time.time(), tid))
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
            cur = self._conn.execute("DELETE FROM tasks WHERE id=?", (tid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- 重启恢复 ----------
    def recover(self):
        """进程重启:上次 running 的任务(可能没跑完)回收成 queued,让调度器重新跑。
        幂等——make_film 会跳过已存盘的镜头,所以重跑不会白烧。返回回收的任务 id 列表。"""
        with self._lock:
            cur = self._conn.execute(
                "SELECT id FROM tasks WHERE status='running'")
            ids = [r["id"] for r in cur.fetchall()]
            self._conn.execute(
                "UPDATE tasks SET status='queued', error='recovered after restart', "
                "updated_at=?, pid=NULL WHERE status='running'", (time.time(),))
            self._conn.commit()
        return ids

    # ---------- 小工具 ----------
    def log_file(self, tid, log_dir):
        """每个任务一个日志文件,worker 往里追加。"""
        log_dir = Path(log_dir)
        log_dir.mkdir(parents=True, exist_ok=True)
        return log_dir / f"{tid}.log"
