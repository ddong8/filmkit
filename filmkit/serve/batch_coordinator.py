"""跨副本批量任务协调器（v6.2.0 从 studio_api.py 拆分独立）：
统一封装批量互斥锁、数据库进度与归属心跳持久化、启动异常回滚及跨副本取消信号检查。
"""
from __future__ import annotations

import threading
import time
from typing import Any

from fastapi import HTTPException


class BatchCoordinator:
    """管理单集/跨集批量作业的分布式互斥、心跳落库与跨副本取消。"""

    def __init__(self, studio: Any, log_fn: Any):
        self.studio = studio
        self.log = log_fn
        self.lock = threading.Lock()
        self.guards: dict[str, Any] = {}
        self.local_cancels: dict[str, threading.Event] = {}

    def load_persisted(self, kind: str) -> dict[str, dict[str, Any]]:
        prefix = f"{kind}:"
        raw = self.studio.list_batch_jobs(kind)
        out: dict[str, dict[str, Any]] = {}
        for sk, val in raw.items():
            key = sk[len(prefix):] if sk.startswith(prefix) else sk
            out[key] = val
        return out

    def begin(self, kind: str, key: str, state: dict[str, Any]) -> None:
        scope = f"{kind}:{key}"
        guard = self.studio.lock_batch(scope)
        if guard is None:
            raise HTTPException(status_code=409, detail="其他演播台实例正在处理该批次")
        self.guards[scope] = guard
        self.local_cancels[scope] = threading.Event()
        state["cancel_requested"] = False
        try:
            self.persist(kind, key, state)
        except BaseException:
            g = self.guards.pop(scope, None)
            self.local_cancels.pop(scope, None)
            if g:
                g.close()
            raise

    def persist(self, kind: str, key: str, st_obj: dict[str, Any]) -> None:
        scope = f"{kind}:{key}"
        try:
            self.studio.save_batch_job(scope, kind, st_obj)
        except Exception as exc:
            self.log(f"批量进度保存失败 {scope}: {exc}")
        finally:
            if not st_obj.get("running"):
                guard = self.guards.pop(scope, None)
                self.local_cancels.pop(scope, None)
                if guard:
                    guard.close()

    def fail_startup(self, kind: str, key: str, state: dict[str, Any], exc: BaseException) -> None:
        with self.lock:
            if state.get("running"):
                state["running"] = False
                state["updated_at"] = time.time()
                errs = list(state.get("errors") or [])
                errs.append(f"启动失败: {str(exc)[:120]}")
                state["errors"] = errs[-50:]
                self.persist(kind, key, state)

    def request_cancel(self, kind: str, key: str) -> dict[str, Any] | None:
        scope = f"{kind}:{key}"
        ev = self.local_cancels.get(scope)
        if ev is not None:
            ev.set()
        return self.studio.request_batch_cancel(scope)

    def is_canceled(self, kind: str, key: str) -> bool:
        scope = f"{kind}:{key}"
        ev = self.local_cancels.get(scope)
        if ev is not None and ev.is_set():
            return True
        try:
            return bool(self.studio.is_batch_cancel_requested(scope))
        except Exception:
            return False
