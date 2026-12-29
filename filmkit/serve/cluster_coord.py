"""多副本分布式协同底座（v6.2.0）：
1) 基于 PostgreSQL 会话级 Advisory Lock 的单活选主（ClusterCoordinator），确保多副本下
   公开目录/R2 预热、Colab 算力看门狗与定时发布任务严格单活执行，主节点故障秒级自动接管；
2) 基于 PostgreSQL LISTEN/NOTIFY 的跨副本 SSE 实时日志广播总线（ClusterSSEHub），
   无论渲染任务被哪一个副本领取，浏览器连到任意副本都能零延迟收到实时日志流；
3) 跨副本分布式批次互斥锁（PgAdvisoryGuard），突破单机文件锁限制，支持跨物理节点水平扩容。
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import socket
import struct
import threading
import time
import uuid
from typing import Any


def build_instance_id() -> str:
    explicit = str(os.environ.get("FILMKIT_INSTANCE_ID") or "").strip()
    if explicit:
        return explicit[:80]
    host = socket.gethostname()[:32] or "filmkit"
    return f"{host}-{os.getpid()}-{uuid.uuid4().hex[:6]}"


INSTANCE_ID = build_instance_id()

_SSE_CHANNEL = "filmkit_sse"


def advisory_lock_key(namespace: str, name: str) -> int:
    """将 (namespace, name) 稳定映射为 PostgreSQL signed int64 Advisory Lock 键。"""
    digest = hashlib.blake2b(f"filmkit:{namespace}:{name}".encode("utf-8"), digest_size=8).digest()
    return struct.unpack(">q", digest)[0]


class PgAdvisoryGuard:
    """兼容 file-lock guard 接口（支持 with 与 .close()）的 PostgreSQL 分布式锁句柄。"""

    def __init__(self, dsn: str, lock_key: int, *, connect_timeout: int = 8):
        self.dsn = dsn
        self.lock_key = int(lock_key)
        self._conn: Any = None
        self._acquired = False
        import psycopg  # type: ignore

        conn = psycopg.connect(
            dsn,
            connect_timeout=connect_timeout,
            autocommit=True,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )
        try:
            row = conn.execute("SELECT pg_try_advisory_lock(%s)", (self.lock_key,)).fetchone()
            if row and bool(row[0]):
                self._conn = conn
                self._acquired = True
            else:
                conn.close()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            raise

    @property
    def acquired(self) -> bool:
        return self._acquired

    def close(self) -> None:
        conn = self._conn
        self._conn = None
        if conn is not None and not getattr(conn, "closed", False):
            try:
                conn.execute("SELECT pg_advisory_unlock(%s)", (self.lock_key,))
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass
        self._acquired = False

    def __enter__(self) -> "PgAdvisoryGuard":
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()


class ClusterCoordinator:
    """多副本单活选主器：
    - PostgreSQL 模式：使用单条长连会话执行 pg_try_advisory_lock，Pod 宕机由 PG 自动回收锁；
    - SQLite 单机模式：本进程默认全部角色为主节点，保持零开销单机兼容。
    """

    def __init__(self, pg_url: str = "", *, instance_id: str | None = None, log=None):
        self.pg_url = str(pg_url or "").strip()
        self.is_postgres = self.pg_url.startswith(("postgres://", "postgresql://"))
        self.instance_id = str(instance_id or INSTANCE_ID)
        self._log = log or (lambda *a, **k: None)
        self._lock = threading.RLock()
        self._conn: Any = None
        self._held_roles: dict[str, int] = {}
        self._closed = False

    def _ensure_conn(self):
        if not self.is_postgres or self._closed:
            return None
        if self._conn is not None and not getattr(self._conn, "closed", False):
            return self._conn
        import psycopg  # type: ignore

        self._conn = psycopg.connect(
            self.pg_url,
            connect_timeout=8,
            autocommit=True,
            keepalives=1,
            keepalives_idle=30,
            keepalives_interval=10,
            keepalives_count=3,
        )
        # 重连后先前会话锁已由 PG 自动释放，清空本地持锁缓存以便重新公平竞选
        self._held_roles.clear()
        return self._conn

    def try_acquire_leader(self, role: str) -> bool:
        """尝试以非阻塞方式获取指定后台角色的主节点领导权。"""
        role_key = str(role or "").strip()
        if not role_key:
            return False
        if not self.is_postgres:
            with self._lock:
                self._held_roles[role_key] = advisory_lock_key("leader", role_key)
            return True
        with self._lock:
            if self._closed:
                return False
            if role_key in self._held_roles and self._conn is not None and not getattr(self._conn, "closed", False):
                try:
                    self._conn.execute("SELECT 1").fetchone()
                    return True
                except Exception:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    self._held_roles.clear()
            lock_id = advisory_lock_key("leader", role_key)
            try:
                conn = self._ensure_conn()
                if conn is None:
                    return False
                row = conn.execute("SELECT pg_try_advisory_lock(%s)", (lock_id,)).fetchone()
                if row and bool(row[0]):
                    self._held_roles[role_key] = lock_id
                    return True
                return False
            except Exception:
                try:
                    if self._conn is not None:
                        self._conn.close()
                except Exception:
                    pass
                self._conn = None
                self._held_roles.clear()
                return False

    def is_leader(self, role: str) -> bool:
        with self._lock:
            return str(role or "").strip() in self._held_roles

    def release_leader(self, role: str) -> None:
        role_key = str(role or "").strip()
        with self._lock:
            lock_id = self._held_roles.pop(role_key, None)
            if lock_id is not None and self.is_postgres and self._conn is not None and not getattr(self._conn, "closed", False):
                try:
                    self._conn.execute("SELECT pg_advisory_unlock(%s)", (lock_id,))
                except Exception:
                    pass

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "instance_id": self.instance_id,
                "mode": "postgresql_advisory" if self.is_postgres else "local_single",
                "leader_roles": sorted(self._held_roles.keys()),
            }

    def close(self) -> None:
        with self._lock:
            self._closed = True
            conn = self._conn
            self._conn = None
            self._held_roles.clear()
            if conn is not None and not getattr(conn, "closed", False):
                try:
                    conn.execute("SELECT pg_advisory_unlock_all()")
                except Exception:
                    pass
                try:
                    conn.close()
                except Exception:
                    pass


class ClusterSSEHub:
    """线程安全且支持跨副本 PostgreSQL LISTEN/NOTIFY 中继的实时日志广播中心。"""

    def __init__(self, pg_url: str = "", *, instance_id: str | None = None):
        self._subs: dict[str, set[queue.Queue[str]]] = {}
        self._lock = threading.Lock()
        self.pg_url = str(pg_url or "").strip()
        self.is_postgres = self.pg_url.startswith(("postgres://", "postgresql://"))
        self.instance_id = str(instance_id or INSTANCE_ID)
        self._stop_ev = threading.Event()
        self._listener_thread: threading.Thread | None = None
        self._pub_lock = threading.Lock()
        self._pub_conn: Any = None
        self._listen_conn: Any = None

    def start(self) -> None:
        if not self.is_postgres:
            return
        if self._listener_thread is not None and self._listener_thread.is_alive():
            return
        self._stop_ev.clear()
        self._listener_thread = threading.Thread(
            target=self._listen_loop,
            name="filmkit-pg-sse-listener",
            daemon=True,
        )
        self._listener_thread.start()

    def stop(self) -> None:
        self._stop_ev.set()
        for attr in ("_listen_conn", "_pub_conn"):
            c = getattr(self, attr, None)
            setattr(self, attr, None)
            if c is not None and not getattr(c, "closed", False):
                try:
                    c.close()
                except Exception:
                    pass
        th = self._listener_thread
        if th is not None and th.is_alive():
            th.join(timeout=1.5)

    def subscribe(self, task_id: str) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=1000)
        with self._lock:
            self._subs.setdefault(task_id, set()).add(q)
        return q

    def unsubscribe(self, task_id: str, q: queue.Queue[str]) -> None:
        with self._lock:
            s = self._subs.get(task_id)
            if s:
                s.discard(q)
                if not s:
                    self._subs.pop(task_id, None)

    def _fanout_local(self, task_id: str, text: str) -> None:
        with self._lock:
            subs = list(self._subs.get(task_id, ()))
        for q in subs:
            try:
                q.put_nowait(text)
            except queue.Full:
                pass

    def _notify_pg(self, task_id: str, text: str) -> None:
        if not self.is_postgres or self._stop_ev.is_set():
            return
        # PostgreSQL NOTIFY 单条负载上限 8000 字节，安全截断保护
        msg = str(text or "")
        if len(msg.encode("utf-8")) > 6000:
            msg = msg[:1800] + " ...[truncated]"
        payload = json.dumps(
            {"o": self.instance_id, "t": str(task_id), "m": msg},
            ensure_ascii=False,
        )
        with self._pub_lock:
            for attempt in range(2):
                try:
                    if self._pub_conn is None or getattr(self._pub_conn, "closed", False):
                        import psycopg  # type: ignore

                        self._pub_conn = psycopg.connect(
                            self.pg_url,
                            connect_timeout=5,
                            autocommit=True,
                            keepalives=1,
                            keepalives_idle=30,
                            keepalives_interval=10,
                            keepalives_count=3,
                        )
                    self._pub_conn.execute("SELECT pg_notify(%s, %s)", (_SSE_CHANNEL, payload))
                    return
                except Exception:
                    try:
                        if self._pub_conn is not None:
                            self._pub_conn.close()
                    except Exception:
                        pass
                    self._pub_conn = None
                    if attempt == 1:
                        return

    def publish(self, task_id: str, text: str) -> None:
        self._fanout_local(task_id, text)
        if self.is_postgres:
            self._notify_pg(task_id, text)

    def _listen_loop(self) -> None:
        import psycopg  # type: ignore

        while not self._stop_ev.is_set():
            conn = None
            try:
                conn = psycopg.connect(
                    self.pg_url,
                    connect_timeout=8,
                    autocommit=True,
                    keepalives=1,
                    keepalives_idle=30,
                    keepalives_interval=10,
                    keepalives_count=3,
                )
                self._listen_conn = conn
                conn.execute(f"LISTEN {_SSE_CHANNEL}")
                for notify in conn.notifies(timeout=1.0):
                    if self._stop_ev.is_set():
                        break
                    try:
                        data = json.loads(notify.payload or "{}")
                    except Exception:
                        continue
                    if not isinstance(data, dict):
                        continue
                    if str(data.get("o") or "") == self.instance_id:
                        continue
                    tid = str(data.get("t") or "")
                    msg = str(data.get("m") or "")
                    if tid:
                        self._fanout_local(tid, msg)
                # notifies(timeout=1.0) 返回后循环继续保持监听
                while not self._stop_ev.is_set() and not getattr(conn, "closed", False):
                    for notify in conn.notifies(timeout=1.0):
                        if self._stop_ev.is_set():
                            break
                        try:
                            data = json.loads(notify.payload or "{}")
                        except Exception:
                            continue
                        if isinstance(data, dict) and str(data.get("o") or "") != self.instance_id:
                            tid = str(data.get("t") or "")
                            if tid:
                                self._fanout_local(tid, str(data.get("m") or ""))
            except Exception:
                if not self._stop_ev.is_set():
                    self._stop_ev.wait(2.0)
            finally:
                self._listen_conn = None
                if conn is not None and not getattr(conn, "closed", False):
                    try:
                        conn.close()
                    except Exception:
                        pass
