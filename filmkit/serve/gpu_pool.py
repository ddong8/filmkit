"""常驻独立 GPU 集群池探活与负载感知调度器：
支持同时接入多台 AutoDL / RunPod / 内网独立 GPU 节点（RTX 4090 / A100 / H100 / L40S），
实时探测 ComfyUI /system_stats 显存水位与 /queue 队列深度，按能力标签与最低队列深度自动分发 H3 / SeedVR2 / OmniVoice / LatentSync 任务。
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from filmkit.serve.security import validate_outbound_url

_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _open_url(url: str, timeout: float):
    validate_outbound_url(url)
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return _DIRECT_OPENER.open(url, timeout=timeout)
    return urllib.request.urlopen(url, timeout=timeout)


def probe_gpu_node(node: dict[str, Any], *, timeout: float = 2.5) -> dict[str, Any]:
    """实时探测单个常驻 GPU 节点的 ComfyUI /system_stats 与 /queue 状态。"""
    url = str(node.get("comfy_url") or "").strip().rstrip("/")
    now = time.time()
    if not url:
        return {
            "status": "offline",
            "gpu_model": str(node.get("gpu_model") or ""),
            "vram_gb": float(node.get("vram_gb") or 0.0),
            "vram_free_gb": 0.0,
            "queue_depth": 0,
            "last_seen": float(node.get("last_seen") or 0.0),
            "last_error": "缺少 ComfyUI 地址",
        }
    try:
        with _open_url(f"{url}/system_stats", timeout=timeout) as r:
            stats = json.loads(r.read().decode("utf-8"))
        devs = stats.get("devices") or []
        d0 = devs[0] if devs and isinstance(devs[0], dict) else {}
        gpu_model = str(d0.get("name") or node.get("gpu_model") or "GPU").strip()
        vram_tot = round(float(d0.get("vram_total") or 0.0) / (1024 ** 3), 1)
        vram_free = round(float(d0.get("vram_free") or 0.0) / (1024 ** 3), 1)

        q_depth = 0
        try:
            with _open_url(f"{url}/queue", timeout=timeout) as qr:
                qdata = json.loads(qr.read().decode("utf-8"))
            q_depth = len(qdata.get("queue_running") or []) + len(qdata.get("queue_pending") or [])
        except Exception:
            q_depth = 0

        return {
            "status": "online",
            "gpu_model": gpu_model,
            "vram_gb": vram_tot if vram_tot > 0 else float(node.get("vram_gb") or 0.0),
            "vram_free_gb": vram_free,
            "queue_depth": q_depth,
            "last_seen": now,
            "last_error": "",
        }
    except Exception as exc:
        return {
            "status": "offline",
            "gpu_model": str(node.get("gpu_model") or ""),
            "vram_gb": float(node.get("vram_gb") or 0.0),
            "vram_free_gb": 0.0,
            "queue_depth": 0,
            "last_seen": float(node.get("last_seen") or 0.0),
            "last_error": str(exc)[:180],
        }


def probe_all_gpu_nodes(studio: Any, *, timeout: float = 2.5, enabled_only: bool = False) -> list[dict[str, Any]]:
    """并发探活集群池中所有已登记 GPU 节点，并把最新显存/队列深度回写 SQLite。"""
    nodes = studio.list_gpu_nodes(enabled_only=enabled_only)
    if not nodes:
        return []
    results: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=min(8, len(nodes))) as pool:
        futs = {pool.submit(probe_gpu_node, n, timeout=timeout): n["id"] for n in nodes}
        for fut in as_completed(futs):
            nid = futs[fut]
            try:
                results[nid] = fut.result()
            except Exception as e:
                results[nid] = {"status": "offline", "last_error": str(e)[:180]}
    out: list[dict[str, Any]] = []
    for n in nodes:
        tel = results.get(n["id"])
        if tel:
            updated = studio.update_gpu_node(n["id"], **tel)
            if updated:
                updated["control_token"] = ""
                out.append(updated)
                continue
        n["control_token"] = ""
        out.append(n)
    return out


class GpuPoolMonitor:
    """常驻 GPU 集群池后台定时心跳巡检器：
    无启用节点时零网络开销；存在已启用节点时按固定周期（默认 30s）并发探活，
    自动摘除宕机/失联节点并在节点恢复后自动重新纳入负载调度队列。
    """

    def __init__(self, studio: Any, *, interval_sec: float | None = None, timeout: float = 2.5):
        self.studio = studio
        if interval_sec is None:
            raw = (os.getenv("FILMKIT_GPU_POOL_POLL_SEC") or "30").strip()
            try:
                interval_sec = float(raw)
            except ValueError:
                interval_sec = 30.0
        self.interval_sec = max(0.0, float(interval_sec))
        self.timeout = max(0.5, float(timeout))
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._last_tick: float = 0.0
        self._probe_count: int = 0
        self._online_count: int = 0
        self._total_enabled: int = 0

    def start(self) -> None:
        if self.interval_sec <= 0:
            return
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(
                target=self._loop, name="filmkit-gpu-pool-monitor", daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=2.5)

    def probe_once(self) -> list[dict[str, Any]]:
        try:
            enabled = self.studio.list_gpu_nodes(enabled_only=True)
        except Exception:
            return []
        if not enabled:
            with self._lock:
                self._last_tick = time.time()
                self._total_enabled = 0
                self._online_count = 0
            return []
        probed = probe_all_gpu_nodes(self.studio, timeout=self.timeout, enabled_only=True)
        online = sum(1 for n in probed if str(n.get("status") or "") == "online")
        with self._lock:
            self._last_tick = time.time()
            self._probe_count += 1
            self._total_enabled = len(probed)
            self._online_count = online
        return probed

    def _loop(self) -> None:
        # 首次启动稍作延后，避免阻塞冷启动
        wait_first = min(self.interval_sec, 3.0)
        if self._stop_evt.wait(wait_first):
            return
        while not self._stop_evt.is_set():
            try:
                self.probe_once()
            except Exception as exc:
                with self._lock:
                    self._last_error = str(exc)[:200]
            if self._stop_evt.wait(self.interval_sec):
                break

    def status(self) -> dict[str, Any]:
        with self._lock:
            alive = bool(self._thread and self._thread.is_alive())
            return {
                "running": alive,
                "interval_sec": self.interval_sec,
                "last_tick": self._last_tick,
                "probe_count": self._probe_count,
                "online_count": self._online_count,
                "total_enabled": self._total_enabled,
            }


def select_cluster_worker_urls(
    studio: Any,
    *,
    capability: str = "h3",
    max_nodes: int = 4,
    include_unknown: bool = False,
) -> list[str]:
    """按能力标签、最低队列深度、优先级与剩余显存挑选最空闲的常驻 GPU 节点列表。"""
    cap = (capability or "").strip().lower()
    nodes = studio.list_gpu_nodes(enabled_only=True)
    eligible: list[dict[str, Any]] = []
    for n in nodes:
        st = str(n.get("status") or "unknown").lower()
        if st != "online" and not (include_unknown and st == "unknown"):
            continue
        caps = [str(x).lower() for x in (n.get("capabilities") or [])]
        if cap and caps and cap not in caps:
            continue
        eligible.append(n)
    eligible.sort(key=lambda x: (
        int(x.get("queue_depth") or 0),
        int(x.get("priority") or 100),
        -float(x.get("vram_free_gb") or 0.0),
    ))
    return [str(n["comfy_url"]).rstrip("/") for n in eligible[: max(1, int(max_nodes))]]
