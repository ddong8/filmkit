"""轻量零额外依赖 Prometheus / OpenMetrics 可观测性指标引擎（v6.2.0）：
提供 HTTP 请求计数与延迟直方图、在途并发数、数据库健康与业务存量指标、渲染任务状态分布及集群选主状态。
自动做路由模板归一化，严格控制标签基数，避免高并发下内存膨胀。
"""
from __future__ import annotations

import re
import threading
import time
from typing import Any

_LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_ID_SEG_RE = re.compile(r"^[0-9a-f]{6,32}$|^[a-zA-Z0-9_-]{8,}$")
_FIXED_SEGMENTS = frozenset({
    "api", "studio", "public", "health", "readyz", "metrics", "auth", "status", "me", "login", "logout",
    "projects", "episodes", "shots", "characters", "scenes", "props", "tasks", "configs", "assets",
    "catalog", "watch", "drama", "analytics", "publish", "agent", "heartbeat", "metrics-report",
    "overseas-dub", "external-metrics", "retention-feedback", "reroll-qc-failed", "upgrade-draft-to-hero",
    "batch-generate", "batch-animate", "batch-status", "batch-cancel", "storage", "backup", "compute",
    "routing-preview", "spec", "video", "srt", "hls", "poster", "backdrop", "play", "log", "film",
    "storyboard", "parse", "generate", "writers-room", "script-review", "confirm-story", "lipsync",
})


def normalize_route_label(path: str) -> str:
    """将动态资源 ID 折叠为 :id，防止 Prometheus 时间序列基数爆炸。"""
    raw = str(path or "/").split("?", 1)[0]
    if raw.startswith("/assets/"):
        return "/assets/:file"
    parts = [p for p in raw.split("/") if p]
    if not parts:
        return "/"
    norm: list[str] = []
    for p in parts:
        if p in _FIXED_SEGMENTS or len(p) <= 3:
            norm.append(p)
        elif _ID_SEG_RE.match(p) or any(ch.isdigit() for ch in p):
            norm.append(":id")
        else:
            norm.append(p[:32])
    return "/" + "/".join(norm[:6])


def _esc_label(val: Any) -> str:
    return str(val or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


class MetricsRegistry:
    """线程安全的轻量指标注册表与 Prometheus 文本格式渲染器。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._started_at = time.time()
        self._in_flight = 0
        self._req_counts: dict[tuple[str, str, str], int] = {}
        self._dur_buckets: dict[tuple[str, str], list[int]] = {}
        self._dur_sum: dict[tuple[str, str], float] = {}
        self._dur_count: dict[tuple[str, str], int] = {}
        self._snap_ts = 0.0
        self._snap_cache: dict[str, Any] = {}

    def enter_request(self) -> None:
        with self._lock:
            self._in_flight += 1

    def exit_request(self, method: str, path: str, status_code: int, duration_sec: float) -> None:
        m = str(method or "GET").upper()
        p = normalize_route_label(path)
        s_cls = f"{int(status_code) // 100}xx"
        dur = max(0.0, float(duration_sec))
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            ck = (m, p, s_cls)
            self._req_counts[ck] = self._req_counts.get(ck, 0) + 1
            hk = (m, p)
            b_arr = self._dur_buckets.get(hk)
            if b_arr is None:
                b_arr = [0] * (len(_LATENCY_BUCKETS) + 1)
                self._dur_buckets[hk] = b_arr
            for idx, bound in enumerate(_LATENCY_BUCKETS):
                if dur <= bound:
                    b_arr[idx] += 1
            b_arr[-1] += 1
            self._dur_sum[hk] = self._dur_sum.get(hk, 0.0) + dur
            self._dur_count[hk] = self._dur_count.get(hk, 0) + 1

    def _collect_server_snapshot(self, srv: Any) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            if self._snap_cache and (now - self._snap_ts) < 3.0:
                return dict(self._snap_cache)

        snap: dict[str, Any] = {
            "db_up": 0,
            "backend": "sqlite",
            "projects": 0,
            "episodes": 0,
            "shots": 0,
            "watch_views": 0,
            "batch_running": 0,
            "tasks_by_status": {},
            "leader_roles": [],
            "instance_id": "",
        }
        try:
            studio = getattr(srv, "studio", None)
            if studio is not None:
                snap["backend"] = "postgresql" if getattr(studio, "is_postgres", False) else "sqlite"
                with studio._lock:
                    row = studio._conn.execute(
                        "SELECT "
                        "(SELECT COUNT(*) FROM projects), "
                        "(SELECT COUNT(*) FROM episodes), "
                        "(SELECT COUNT(*) FROM shots), "
                        "(SELECT COUNT(*) FROM watch_events)"
                    ).fetchone()
                if row:
                    snap["projects"] = int(row[0] or 0)
                    snap["episodes"] = int(row[1] or 0)
                    snap["shots"] = int(row[2] or 0)
                    snap["watch_views"] = int(row[3] or 0)
                running_batches = sum(
                    1 for v in (studio.list_batch_jobs() or {}).values()
                    if isinstance(v, dict) and v.get("running")
                )
                snap["batch_running"] = running_batches
                snap["db_up"] = 1
        except Exception:
            snap["db_up"] = 0

        try:
            store = getattr(srv, "store", None)
            if store is not None:
                with store._lock:
                    rows = store._conn.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
                snap["tasks_by_status"] = {str(r[0]): int(r[1] or 0) for r in rows}
        except Exception:
            pass

        coord = getattr(srv, "coordinator", None)
        if coord is not None and hasattr(coord, "status"):
            try:
                cst = coord.status()
                snap["leader_roles"] = list(cst.get("leader_roles") or [])
                snap["instance_id"] = str(cst.get("instance_id") or "")
            except Exception:
                pass

        with self._lock:
            self._snap_ts = now
            self._snap_cache = dict(snap)
        return snap

    def render_prometheus(self, srv: Any = None, *, version: str = "6.2.0") -> str:
        snap = self._collect_server_snapshot(srv) if srv is not None else {}
        uptime = max(0.0, time.time() - self._started_at)
        lines: list[str] = [
            "# HELP filmkit_up FilmKit service liveness (1=up).",
            "# TYPE filmkit_up gauge",
            f'filmkit_up{{version="{_esc_label(version)}",backend="{_esc_label(snap.get("backend", "sqlite"))}"}} 1',
            "# HELP filmkit_process_uptime_seconds Process uptime in seconds.",
            "# TYPE filmkit_process_uptime_seconds gauge",
            f"filmkit_process_uptime_seconds {uptime:.2f}",
            "# HELP filmkit_db_up Database connectivity health (1=ok).",
            "# TYPE filmkit_db_up gauge",
            f"filmkit_db_up {int(snap.get('db_up', 1))}",
            "# HELP filmkit_inventory_total Total business entities stored in FilmKit.",
            "# TYPE filmkit_inventory_total gauge",
            f'filmkit_inventory_total{{entity="projects"}} {int(snap.get("projects", 0))}',
            f'filmkit_inventory_total{{entity="episodes"}} {int(snap.get("episodes", 0))}',
            f'filmkit_inventory_total{{entity="shots"}} {int(snap.get("shots", 0))}',
            f'filmkit_inventory_total{{entity="watch_views"}} {int(snap.get("watch_views", 0))}',
            "# HELP filmkit_batch_jobs_running Currently running batch production jobs.",
            "# TYPE filmkit_batch_jobs_running gauge",
            f"filmkit_batch_jobs_running {int(snap.get('batch_running', 0))}",
            "# HELP filmkit_render_tasks_total Render queue tasks grouped by status.",
            "# TYPE filmkit_render_tasks_total gauge",
        ]
        for st_name, cnt in sorted((snap.get("tasks_by_status") or {}).items()):
            lines.append(f'filmkit_render_tasks_total{{status="{_esc_label(st_name)}"}} {int(cnt)}')

        lines.extend([
            "# HELP filmkit_cluster_leader Distributed advisory lock leadership status (1=leader).",
            "# TYPE filmkit_cluster_leader gauge",
        ])
        held = set(snap.get("leader_roles") or [])
        for role in sorted(held | {"prewarm_cdn", "compute_watchdog"}):
            lines.append(f'filmkit_cluster_leader{{role="{_esc_label(role)}"}} {1 if role in held else 0}')

        with self._lock:
            in_flight = self._in_flight
            req_items = sorted(self._req_counts.items())
            hist_keys = sorted(self._dur_count.keys())
            hist_data = {
                k: (list(self._dur_buckets[k]), self._dur_sum[k], self._dur_count[k])
                for k in hist_keys
            }

        lines.extend([
            "# HELP filmkit_http_in_flight_requests Currently in-flight HTTP requests.",
            "# TYPE filmkit_http_in_flight_requests gauge",
            f"filmkit_http_in_flight_requests {in_flight}",
            "# HELP filmkit_http_requests_total Total HTTP requests handled.",
            "# TYPE filmkit_http_requests_total counter",
        ])
        for (m, p, s_cls), cnt in req_items:
            lines.append(
                f'filmkit_http_requests_total{{method="{_esc_label(m)}",route="{_esc_label(p)}",status_class="{_esc_label(s_cls)}"}} {cnt}'
            )

        lines.extend([
            "# HELP filmkit_http_request_duration_seconds HTTP request latency histogram.",
            "# TYPE filmkit_http_request_duration_seconds histogram",
        ])
        for (m, p), (b_arr, d_sum, d_cnt) in hist_data.items():
            lbl_base = f'method="{_esc_label(m)}",route="{_esc_label(p)}"'
            for idx, bound in enumerate(_LATENCY_BUCKETS):
                lines.append(
                    f'filmkit_http_request_duration_seconds_bucket{{{lbl_base},le="{bound}"}} {b_arr[idx]}'
                )
            lines.append(f'filmkit_http_request_duration_seconds_bucket{{{lbl_base},le="+Inf"}} {b_arr[-1]}')
            lines.append(f'filmkit_http_request_duration_seconds_sum{{{lbl_base}}} {d_sum:.6f}')
            lines.append(f'filmkit_http_request_duration_seconds_count{{{lbl_base}}} {d_cnt}')

        return "\n".join(lines) + "\n"
