"""常驻独立 GPU 集群池探活与负载感知调度器：
支持同时接入多台 AutoDL / RunPod / 内网独立 GPU 节点（RTX 4090 / A100 / H100 / L40S），
实时探测 ComfyUI /system_stats 显存水位与 /queue 队列深度，按能力标签与最低队列深度自动分发 H3 / SeedVR2 / OmniVoice / LatentSync 任务。
"""
from __future__ import annotations

import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any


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
        with urllib.request.urlopen(f"{url}/system_stats", timeout=timeout) as r:
            stats = json.loads(r.read().decode("utf-8"))
        devs = stats.get("devices") or []
        d0 = devs[0] if devs and isinstance(devs[0], dict) else {}
        gpu_model = str(d0.get("name") or node.get("gpu_model") or "GPU").strip()
        vram_tot = round(float(d0.get("vram_total") or 0.0) / (1024 ** 3), 1)
        vram_free = round(float(d0.get("vram_free") or 0.0) / (1024 ** 3), 1)

        q_depth = 0
        try:
            with urllib.request.urlopen(f"{url}/queue", timeout=timeout) as qr:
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


def probe_all_gpu_nodes(studio: Any, *, timeout: float = 2.5) -> list[dict[str, Any]]:
    """并发探活集群池中所有已登记 GPU 节点，并把最新显存/队列深度回写 SQLite。"""
    nodes = studio.list_gpu_nodes(enabled_only=False)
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
