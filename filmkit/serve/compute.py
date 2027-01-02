"""按需云算力托管层 (Colab Pro via colab-mcp + 远程控制通道 + 闲置自动关机):
1) 通过本地 colab-mcp (Stdio JSON-RPC) 桥接本机 Chrome 登录态，自动部署 ComfyUI + 模型 + Cloudflare 隧道。
2) 云端同进程后台线程起轻量安全控制服务 (Bearer Token 鉴权)，提供 /health 显存心跳与 /shutdown 远程释放。
3) 双保险关机 (control_url/shutdown + colab-mcp runtime.unassign)，结合闲置自动关机守卫防止空转烧计算单元。
4) 会话状态持久化到 .filmkit_serve/compute_state.json，Web 服务重启后可无缝接管运行中的云端实例。
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from filmkit.serve.compute_models import MODEL_BUNDLES, resolve_bundle_items


def resolve_colab_mcp_cmd(configured: str = "") -> list[str]:
    """解析本机 colab-mcp 启动命令，兼容绝对路径、~/.local/bin 和 uvx 回退。"""
    cand = (configured or "").strip()
    if cand:
        p = Path(cand).expanduser()
        if p.is_file():
            return [str(p)]
        found = shutil.which(cand)
        if found:
            return [found]

    default_bin = Path.home() / ".local" / "bin" / "colab-mcp"
    if default_bin.is_file():
        return [str(default_bin)]
    which_bin = shutil.which("colab-mcp")
    if which_bin:
        return [which_bin]
    for uvx_cand in ("/opt/homebrew/bin/uvx", "/usr/local/bin/uvx", shutil.which("uvx") or ""):
        if uvx_cand and Path(uvx_cand).is_file():
            return [uvx_cand, "--from", "git+https://github.com/googlecolab/colab-mcp", "colab-mcp"]
    raise RuntimeError(
        "本机未找到 colab-mcp 或 uvx。请先执行: uv tool install git+https://github.com/googlecolab/colab-mcp"
    )


class McpStdioClient:
    """纯标准库实现的轻量 MCP Stdio JSON-RPC 2.0 客户端，用于驱动本地 colab-mcp。"""

    def __init__(self, cmd: list[str], on_log=None):
        self.cmd = list(cmd)
        self.on_log = on_log or (lambda msg: None)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._next_id = 1
        self._reader: threading.Thread | None = None
        self._closed = False

    def start(self, timeout: float = 20.0) -> dict[str, Any]:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        self._proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        resp = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "filmkit-compute", "version": "1.0"},
            },
            timeout=timeout,
        )
        self.notify("notifications/initialized")
        return resp

    def _read_loop(self):
        assert self._proc and self._proc.stdout
        try:
            for raw in self._proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "id" in msg and ("result" in msg or "error" in msg):
                    req_id = msg["id"]
                    with self._lock:
                        q = self._pending.pop(req_id, None)
                    if q is not None:
                        q.put(msg)
                elif msg.get("method") == "notifications/progress":
                    p = (msg.get("params") or {}).get("message")
                    if p:
                        self.on_log(f"[colab-mcp] {p}")
        finally:
            with self._lock:
                for q in self._pending.values():
                    q.put({"error": {"message": "colab-mcp 进程连接已关闭"}})
                self._pending.clear()

    def notify(self, method: str, params: dict[str, Any] | None = None):
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise RuntimeError("colab-mcp 进程未运行")
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        with self._lock:
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 120.0) -> Any:
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise RuntimeError("colab-mcp 进程未运行")
        q: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
            self._pending[req_id] = q
            payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty as e:
            with self._lock:
                self._pending.pop(req_id, None)
            raise TimeoutError(f"MCP 调用 {method} 超时 ({timeout}s)") from e
        if "error" in msg:
            err = msg["error"]
            detail = err.get("message") if isinstance(err, dict) else str(err)
            raise RuntimeError(f"MCP 错误 ({method}): {detail}")
        return msg.get("result")

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 300.0) -> Any:
        res = self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        if isinstance(res, dict) and res.get("isError"):
            txt = _extract_mcp_text(res)
            raise RuntimeError(f"Colab 工具 {name} 执行失败: {txt}")
        return res

    def is_alive(self) -> bool:
        return bool(self._proc and self._proc.poll() is None and not self._closed)

    def close(self):
        self._closed = True
        proc = self._proc
        self._proc = None
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def _extract_mcp_text(res: Any) -> str:
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        content = res.get("content")
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("text") is not None:
                    parts.append(str(item["text"]))
            if parts:
                return "\n".join(parts)
        return json.dumps(res, ensure_ascii=False)
    return str(res)


def _extract_cell_stdout(res: Any) -> tuple[str, str]:
    """解析 colab-mcp run_code_cell 的返回 JSON，提取 (stdout_text, error_text)。"""
    raw = _extract_mcp_text(res)
    try:
        data = json.loads(raw)
    except Exception:
        return raw, ""
    stdout_parts: list[str] = []
    err_parts: list[str] = []
    for out in data.get("outputs") or []:
        otype = out.get("output_type")
        if otype == "stream":
            txt = out.get("text") or ""
            stdout_parts.append("".join(txt) if isinstance(txt, list) else str(txt))
        elif otype == "error":
            ename = out.get("ename") or "Error"
            evalue = out.get("evalue") or ""
            err_parts.append(f"{ename}: {evalue}")
        elif otype == "execute_result":
            plain = (out.get("data") or {}).get("text/plain")
            if plain:
                stdout_parts.append("".join(plain) if isinstance(plain, list) else str(plain))
    return "".join(stdout_parts), "\n".join(err_parts)


def _parse_marker_json(stdout: str, marker: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        if marker in line:
            idx = line.find(marker) + len(marker)
            try:
                return json.loads(line[idx:].strip())
            except Exception:
                pass
    return None


from filmkit.serve.compute_scripts import (
    _COLAB_INDEXTTS_SERVER_CODE,
    _WAV2VEC2_PATCH_HELPER,
    _build_env_check_code,
    _build_launch_code,
    _build_setup_code as _build_setup_code_impl,
    _build_shutdown_code,
)


def _build_colab_cell_code(control_token: str = "tok") -> str:
    return _build_launch_code(control_token)


def _build_setup_code(
    model_keys: list[str],
    *,
    use_gdrive_cache: bool = True,
    gdrive_cache_dir: str = "/content/drive/MyDrive/filmkit_models",
    with_indextts: bool = True,
    enable_h3_safe_sage: bool = False,
    enable_teacache: bool = False,
) -> str:
    return _build_setup_code_impl(
        model_keys,
        resolve_bundle_items,
        use_gdrive_cache=use_gdrive_cache,
        gdrive_cache_dir=gdrive_cache_dir,
        with_indextts=with_indextts,
        enable_h3_safe_sage=enable_h3_safe_sage,
        enable_teacache=enable_teacache,
    )


class ColabComputeManager:
    """管理按需云算力全生命周期：一键启动、GPU 检测、自动回填 comfy_host、实时监控、一键关闭与闲置自动停表。"""

    def __init__(self, root: Path, studio: Any, scheduler: Any = None, log=None, driver=None, coordinator: Any = None):
        self.root = Path(root)
        self.studio = studio
        self.scheduler = scheduler
        self.coordinator = coordinator
        self.log = log or (lambda *a, **k: None)
        self._driver = driver  # 测试可注入假驱动
        self._state_file = self.root / ".filmkit_serve" / "compute_state.json"
        self._local_updated_at: float = 0.0

        self._lock = threading.RLock()
        self._stop_watchdog = threading.Event()
        self._cancel_boot = threading.Event()
        self._check_gpu_now = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._boot_thread: threading.Thread | None = None
        self._mcp: McpStdioClient | None = None

        self._state: dict[str, Any] = {
            "status": "offline",          # offline | connecting | awaiting_gpu | booting | ready | stopping | error
            "stage": "",
            "provider": "colab_mcp",
            "gpu": "",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "gpu_util": 0,
            "ram_gb": 0.0,
            "disk_free_gb": 0.0,
            "comfy_version": "",
            "comfy_url": "",
            "comfy_worker_urls": [],
            "tts_url": "",
            "control_url": "",
            "control_token": "",
            "models": [],
            "started_at": 0.0,
            "ready_at": 0.0,
            "last_active_at": 0.0,
            "last_health_at": 0.0,
            "last_colab_keepalive_at": 0.0,
            "colab_keepalive_count": 0,
            "error": "",
            "cli_session": "",            # 官方 Colab 命令行工具的会话名（provider=colab_cli 时）
        }
        self._logs: list[dict[str, Any]] = []
        self._missed_health = 0
        self._last_colab_keepalive_at = 0.0
        self._keepalive_inflight = threading.Event()
        raw_ka = (os.environ.get("FILMKIT_COLAB_KEEPALIVE_SEC") or "").strip()
        try:
            self._keepalive_interval_sec = max(15.0, float(raw_ka)) if raw_ka else 360.0
        except ValueError:
            self._keepalive_interval_sec = 360.0
        self._account_lock = threading.Lock()
        self._account_cache: tuple[float, dict[str, Any]] | None = None
        self._boot_gpus_override: str = ""
        self._ssh_proc: subprocess.Popen | None = None
        self._ssh_local_comfy_port: int = 0
        self._ssh_local_ctrl_port: int = 0

        try:
            from filmkit.serve.colab_keyring import ensure_colab_config_dir
            ensure_colab_config_dir()
        except Exception as exc:
            self._append_log(f"初始化 Colab 配置目录异常: {exc}", "warn")
        self._restore_persisted()

    # ---------- 持久化 & 日志 ----------
    def _append_log(self, message: str, level: str = "info"):
        ts = time.time()
        entry = {"ts": ts, "level": level, "message": message}
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 200:
                self._logs = self._logs[-200:]
        self.log(f"  [compute] {message}")

    def _save_persisted(self):
        with self._lock:
            st = self._state
            if st["status"] in ("ready", "booting", "stopping", "stopping_unverified", "connecting", "awaiting_gpu") and (
                st["comfy_url"] or st["control_url"] or st.get("cli_session")
            ):
                data = {
                    "status": st["status"],
                    "provider": st["provider"],
                    "gpu": st["gpu"],
                    "vram_total_gb": st["vram_total_gb"],
                    "vram_free_gb": st["vram_free_gb"],
                    "comfy_version": st["comfy_version"],
                    "comfy_url": st["comfy_url"],
                    "comfy_worker_urls": st.get("comfy_worker_urls") or ([st["comfy_url"]] if st["comfy_url"] else []),
                    "tts_url": st["tts_url"],
                    "control_url": st["control_url"],
                    "control_token": st["control_token"],
                    "models": st["models"],
                    "started_at": st["started_at"],
                    "ready_at": st["ready_at"],
                    "last_active_at": st["last_active_at"],
                    "cli_session": st.get("cli_session") or "",
                }
                self._state_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self._state_file.with_name(f".{self._state_file.name}.{os.getpid()}.tmp")
                fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                try:
                    with os.fdopen(fd, "w", encoding="utf-8") as fh:
                        json.dump(data, fh, ensure_ascii=False, indent=2)
                    os.replace(tmp, self._state_file)
                    os.chmod(self._state_file, 0o600)
                except OSError:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
            else:
                try:
                    if self._state_file.exists():
                        self._state_file.unlink()
                except OSError:
                    pass
            # 多副本同步：将当前算力状态与最新日志写入共享数据库，确保任意副本查询 /compute/status 完全一致
            self._local_updated_at = time.time()
            if self.studio is not None and hasattr(self.studio, "set_shared_runtime_kv"):
                try:
                    from filmkit.serve.cluster_coord import INSTANCE_ID

                    self.studio.set_shared_runtime_kv(
                        "compute_live_state",
                        {
                            "owner_instance": INSTANCE_ID,
                            "updated_at": self._local_updated_at,
                            "state": dict(st),
                            "logs": list(self._logs[-40:]),
                        },
                    )
                except Exception:
                    pass

    def _restore_persisted(self):
        if not self._state_file.is_file():
            return
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        comfy_url = (data.get("comfy_url") or "").strip()
        control_url = (data.get("control_url") or "").strip()
        cli_session = (data.get("cli_session") or "").strip()
        if cli_session and not comfy_url:
            # 上次启动到一半服务就重启了：机器可能已经分到、在计费，却没人管，直接释放
            self._append_log(f"上次启动中途中断，正在释放遗留的 Colab 会话 {cli_session} 以免空转计费", "warn")
            threading.Thread(target=self._release_orphan_cli_session, args=(cli_session,), daemon=True).start()
            return
        if not comfy_url and not control_url:
            return
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": "已恢复历史云端会话，正在核验连通性",
                "provider": data.get("provider") or "colab_mcp",
                "gpu": data.get("gpu") or "",
                "vram_total_gb": float(data.get("vram_total_gb") or 0.0),
                "vram_free_gb": float(data.get("vram_free_gb") or 0.0),
                "comfy_version": data.get("comfy_version") or "",
                "comfy_url": comfy_url,
                "comfy_worker_urls": list(data.get("comfy_worker_urls") or ([comfy_url] if comfy_url else [])),
                "tts_url": (data.get("tts_url") or "").strip(),
                "control_url": control_url,
                "control_token": data.get("control_token") or "",
                "models": list(data.get("models") or []),
                "started_at": float(data.get("started_at") or time.time()),
                "ready_at": float(data.get("ready_at") or time.time()),
                "last_active_at": float(data.get("last_active_at") or time.time()),
                "cli_session": cli_session,
            })
        self._append_log(f"检测到上次未关闭的云端算力 ({comfy_url})，已接管监控")

    # ---------- 生命周期 ----------
    def start_watchdog(self):
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._stop_watchdog.clear()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self._watchdog_thread.start()

    def shutdown_local(self):
        """仅停止本地守护线程与本地 SSH 转发进程，不主动误杀正在出片的云端实例（重启后自动恢复接管）。"""
        self._stop_watchdog.set()
        self._cancel_boot.set()
        self._check_gpu_now.set()
        if self._watchdog_thread:
            self._watchdog_thread.join(timeout=2)
        if self._mcp:
            self._mcp.close()
            self._mcp = None
        self._stop_ssh_tunnel()

    # ---------- 对外 API ----------
    def get_status(self) -> dict[str, Any]:
        st_cfg = self.studio.get_settings() if self.studio else {}
        auto_min = max(0, int(st_cfg.get("compute_auto_shutdown_min") or 0))
        hourly_cu = float(st_cfg.get("compute_hourly_cu_rate") or 12.0)
        now = time.time()
        with self._lock:
            s = dict(self._state)
            logs = list(self._logs[-80:])
            local_ts = self._local_updated_at

        # 多副本 PostgreSQL 下若另一副本持有最新活跃算力状态，透明合并展示，消除双副本算力状态割裂
        if (
            self.studio is not None
            and getattr(self.studio, "is_postgres", False)
            and hasattr(self.studio, "get_shared_runtime_kv")
        ):
            try:
                from filmkit.serve.cluster_coord import INSTANCE_ID

                shared = self.studio.get_shared_runtime_kv("compute_live_state")
                if isinstance(shared, dict):
                    rem_owner = str(shared.get("owner_instance") or "")
                    rem_ts = float(shared.get("updated_at") or 0.0)
                    rem_state = shared.get("state")
                    if (
                        isinstance(rem_state, dict)
                        and rem_owner != INSTANCE_ID
                        and (s["status"] == "offline" or rem_ts > local_ts)
                    ):
                        s = {**s, **rem_state}
                        if isinstance(shared.get("logs"), list) and shared["logs"]:
                            logs = list(shared["logs"])[-80:]
            except Exception:
                pass

        uptime_sec = max(0.0, now - s["started_at"]) if s["started_at"] > 0 and s["status"] != "offline" else 0.0
        est_cu = round((uptime_sec / 3600.0) * hourly_cu, 2) if uptime_sec > 0 else 0.0
        busy = self._has_active_comfy_tasks()
        idle_sec = 0.0
        auto_shutdown_in_sec: int | None = None
        if s["status"] == "ready":
            base_ts = max(s["last_active_at"], s["ready_at"], s["started_at"])
            if busy:
                idle_sec = 0.0
                if auto_min > 0:
                    auto_shutdown_in_sec = auto_min * 60
            else:
                idle_sec = max(0.0, now - base_ts) if base_ts > 0 else 0.0
                if auto_min > 0:
                    auto_shutdown_in_sec = max(0, int((base_ts + auto_min * 60) - now)) if base_ts > 0 else auto_min * 60

        return {
            "status": s["status"],
            "stage": s["stage"],
            "provider": s["provider"],
            "cli_session": s.get("cli_session") or "",
            "gpu": s["gpu"],
            "vram_total_gb": s["vram_total_gb"],
            "vram_free_gb": s["vram_free_gb"],
            "gpu_util": s["gpu_util"],
            "ram_gb": s["ram_gb"],
            "disk_free_gb": s["disk_free_gb"],
            "comfy_version": s["comfy_version"],
            "comfy_url": s["comfy_url"],
            "comfy_worker_urls": list(s.get("comfy_worker_urls") or ([s["comfy_url"]] if s["comfy_url"] else [])),
            "tts_url": s["tts_url"],
            "has_control_channel": bool(s["control_url"] and s["control_token"]),
            "models": s["models"],
            "started_at": s["started_at"],
            "uptime_sec": int(uptime_sec),
            "est_cu_used": est_cu,
            "hourly_cu_rate": hourly_cu,
            "busy": busy,
            "idle_sec": int(idle_sec),
            "auto_shutdown_min": auto_min,
            "auto_shutdown_in_sec": auto_shutdown_in_sec,
            "last_colab_keepalive_at": float(s.get("last_colab_keepalive_at") or 0.0),
            "colab_keepalive_count": int(s.get("colab_keepalive_count") or 0),
            "error": s["error"],
            "logs": logs,
        }

    def start(self, models: str | None = None, gpus: str | None = None) -> dict[str, Any]:
        with self._lock:
            cur = self._state["status"]
            if cur in ("connecting", "awaiting_gpu", "booting", "ready"):
                return self.get_status()
            if cur == "stopping":
                raise RuntimeError("云算力正在关闭中，请稍候再启动")
            st_cfg = self.studio.get_settings() if self.studio else {}
            provider = (st_cfg.get("compute_provider") or "auto").strip()
            if provider == "manual":
                raise RuntimeError("当前算力模式为「手动固定 ComfyUI」，请先在算力配置中切回自动或 Colab CLI 模式")
            raw_models = (models or st_cfg.get("compute_models") or "h3_bf16,h3_ref2va_bf16,seedvr2_fp16").strip()
            model_keys = [m.strip().lower() for m in raw_models.split(",") if m.strip().lower() in MODEL_BUNDLES]
            if not model_keys:
                model_keys = ["h3_bf16", "h3_ref2va_bf16", "seedvr2_fp16"]

            self._boot_gpus_override = (gpus or "").strip()
            self._cancel_boot.clear()
            self._check_gpu_now.clear()
            self._missed_health = 0
            now = time.time()
            self._state.update({
                "status": "connecting",
                "stage": "正在准备并连接 Colab 云端算力…",
                "provider": provider,
                "gpu": "",
                "vram_total_gb": 0.0,
                "vram_free_gb": 0.0,
                "gpu_util": 0,
                "comfy_url": "",
                "comfy_worker_urls": [],
                "tts_url": "",
                "control_url": "",
                "control_token": "",
                "models": model_keys,
                "started_at": now,
                "ready_at": 0.0,
                "last_active_at": now,
                "error": "",
            })
            self._logs = []

        self.invalidate_account_cache()
        self._append_log(f"开始按需拉起 Colab 云算力 (模型包: {', '.join(model_keys)})")
        self._boot_thread = threading.Thread(target=self._boot_worker, args=(model_keys,), daemon=True)
        self._boot_thread.start()
        return self.get_status()

    def invalidate_account_cache(self) -> None:
        with self._account_lock:
            self._account_cache = None

    def get_account_overview(self, *, force: bool = False, cache_ttl: float = 20.0) -> dict[str, Any]:
        """从官方 Colab CLI 查询真实账号计算单元余额、当前消耗速率与全部云端活跃实例（带短缓存）。"""
        now = time.time()
        if not force:
            with self._account_lock:
                if self._account_cache and (now - self._account_cache[0]) < cache_ttl:
                    return dict(self._account_cache[1])
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=lambda _m: None)
        info = cli.account_overview()
        with self._account_lock:
            self._account_cache = (time.time(), dict(info))
        return info

    def stop_cloud_session(self, name: str = "", endpoint: str = "") -> dict[str, Any]:
        """在工作台直接释放指定云端 Colab 实例（支持清理外部脚本遗留的孤立实例），返回核实后的账户概览。"""
        name = (name or "").strip()
        endpoint = (endpoint or "").strip()
        if not name and not endpoint:
            raise ValueError("必须提供会话名或云端 endpoint ID")
        with self._lock:
            cur_cli_session = self._state.get("cli_session") or ""
            cur_status = self._state.get("status") or "offline"
        if cur_cli_session and name == cur_cli_session and cur_status != "offline":
            st = self.stop(reason="manual")
            self.invalidate_account_cache()
            acc = self.get_account_overview(force=True)
            return {"ok": not bool(st.get("error")), "compute": st, "account": acc}
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
        if not cli.installed or not cli.authorized():
            raise RuntimeError("Colab CLI 未安装或未授权，无法远程释放云端实例")
        self._append_log(f"手动释放云端 Colab 实例（name={name or '-'}, endpoint={endpoint or '-'}）…")
        ok = cli.stop(name, endpoint=endpoint, verify_sec=60, poll_sec=3)
        self.invalidate_account_cache()
        acc = self.get_account_overview(force=True)
        return {"ok": bool(ok), "compute": self.get_status(), "account": acc}

    def trigger_gpu_check(self) -> dict[str, Any]:
        self._check_gpu_now.set()
        return self.get_status()

    def get_control_channel(self) -> tuple[str, str]:
        """返回当前就绪云算力的 (control_url, control_token)，未就绪或无控制通道返回空串对。"""
        with self._lock:
            if self._state.get("status") != "ready":
                return "", ""
            return str(self._state.get("control_url") or "").strip(), str(self._state.get("control_token") or "").strip()

    def install_models(self, models: str | list[str], *, timeout: float = 900.0) -> dict[str, Any]:
        """在当前运行中的云算力热卡上免重启增量补装模型权重（如剧情确认后按需热补装 SeedVR2 7B FP16）。

        优先走控制通道 POST /install-models；若远端实例为旧版控制端且存在 cli_session，自动回退 colab_cli exec。
        """
        if isinstance(models, str):
            req_keys = [m.strip().lower() for m in models.split(",") if m.strip().lower() in MODEL_BUNDLES]
        else:
            req_keys = [str(m).strip().lower() for m in (models or []) if str(m).strip().lower() in MODEL_BUNDLES]
        if not req_keys:
            raise ValueError(f"未识别的模型套餐，可选: {', '.join(sorted(MODEL_BUNDLES.keys()))}")

        items = resolve_bundle_items(req_keys)
        with self._lock:
            if self._state.get("status") != "ready":
                raise RuntimeError("当前云算力未就绪，请先启动或绑定运行中的 GPU 实例")
            control_url = str(self._state.get("control_url") or "").strip().rstrip("/")
            control_token = str(self._state.get("control_token") or "").strip()
            cli_session = str(self._state.get("cli_session") or "").strip()
            existing = list(self._state.get("models") or [])

        st_cfg = self.studio.get_settings() if self.studio else {}
        gd_dir = str(st_cfg.get("compute_gdrive_dir") or "/content/drive/MyDrive/filmkit_models").strip()
        self._append_log(f"开始热卡增量补装模型权重: {', '.join(req_keys)} ({len(items)} 个文件)…")
        installed: list[dict[str, Any]] = []
        via = ""

        if control_url and control_token:
            payload = json.dumps(
                {"items": [list(x) for x in items], "gdrive_cache_dir": gd_dir},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{control_url}/install-models",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {control_token}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = json.loads(r.read().decode("utf-8"))
                if not data.get("ok"):
                    raise RuntimeError(data.get("error") or "远端热补装返回失败")
                installed = list(data.get("installed") or [])
                via = "control_channel"
            except urllib.error.HTTPError as e:
                if e.code != 404 or not cli_session:
                    detail = e.read().decode("utf-8", errors="replace")[:300]
                    raise RuntimeError(f"热卡补装模型失败 (HTTP {e.code}): {detail}") from e
            except Exception as e:
                if not cli_session:
                    raise RuntimeError(f"热卡补装模型连接控制通道失败: {e}") from e

        if not via and cli_session:
            from filmkit.serve.colab_cli import ColabCli

            cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
            dl_code = (
                "import concurrent.futures, json, shutil, subprocess\n"
                "from pathlib import Path\n"
                f"items = {json.dumps([list(x) for x in items], ensure_ascii=False)}\n"
                "root = Path('/content/ComfyUI/models')\n"
                "def one(it):\n"
                "    repo, rrel, lrel = it\n"
                "    dst = root / lrel; dst.parent.mkdir(parents=True, exist_ok=True)\n"
                "    if dst.is_file() and dst.stat().st_size > 10*1024*1024:\n"
                "        return {'file': dst.name, 'gb': round(dst.stat().st_size/1024**3, 2), 'cached': True, 'source': 'local'}\n"
                "    url = f'https://huggingface.co/{repo}/resolve/main/{rrel}'\n"
                "    subprocess.run(['aria2c','-x','16','-s','16','-k','4M','--continue=true','--auto-file-renaming=false',"
                "'--summary-interval=0','--console-log-level=warn','-d',str(dst.parent),'-o',dst.name,url], check=True)\n"
                "    return {'file': dst.name, 'gb': round(dst.stat().st_size/1024**3, 2), 'cached': False, 'source': 'hf_cli'}\n"
                "with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:\n"
                "    res = list(ex.map(one, items))\n"
                "print('FILMKIT_HOT_INSTALL:' + json.dumps(res, ensure_ascii=False))\n"
            )
            stdout = cli.exec_code(cli_session, dl_code, overall_timeout=int(timeout))
            parsed = _parse_marker_json(stdout or "", "FILMKIT_HOT_INSTALL:")
            installed = list(parsed) if isinstance(parsed, list) else []
            via = "colab_cli"

        if not via:
            raise RuntimeError("当前云算力缺少控制通道和 Colab CLI 会话，无法在线热补装模型")

        merged_models = list(existing)
        for k in req_keys:
            if k not in merged_models:
                merged_models.append(k)
        with self._lock:
            self._state["models"] = merged_models
            self._state["last_active_at"] = time.time()
            self._save_persisted()
        self._append_log(f"热卡增量补装完成 ({via}): {', '.join(req_keys)}")
        return {"ok": True, "via": via, "models": merged_models, "installed": installed, "compute": self.get_status()}

    def extend_idle(self, minutes: int = 15) -> dict[str, Any]:
        with self._lock:
            if self._state["status"] == "ready":
                st_cfg = self.studio.get_settings() if self.studio else {}
                auto_min = max(1, int(st_cfg.get("compute_auto_shutdown_min") or 15))
                now = time.time()
                base_ts = max(self._state["last_active_at"], self._state["ready_at"], self._state["started_at"], now)
                cur_deadline = max(now, base_ts + auto_min * 60)
                new_deadline = max(now + minutes * 60, cur_deadline + minutes * 60)
                self._state["last_active_at"] = new_deadline - auto_min * 60
                self._save_persisted()
                self._append_log(f"已重置/顺延闲置自动关机计时 (+{minutes} 分钟)")
        return self.get_status()

    def bind_manual(
        self,
        comfy_url: str,
        control_url: str = "",
        control_token: str = "",
        tts_url: str = "",
        comfy_worker_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        url = (comfy_url or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("ComfyUI 地址必须以 http:// 或 https:// 开头")
        info = self._probe_comfy_direct(url)
        if not info.get("ok"):
            raise RuntimeError(f"无法连接目标 ComfyUI: {info.get('error', '不可达')}")
        clean_tts = (tts_url or "").strip().rstrip("/")
        workers: list[str] = [url]
        for wu in (comfy_worker_urls or []):
            cu = (wu or "").strip().rstrip("/")
            if cu and cu.startswith(("http://", "https://")) and cu not in workers:
                workers.append(cu)
        now = time.time()
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": f"已接入远端 ComfyUI 算力 ({len(workers)} 路 Worker)" if len(workers) > 1 else "已接入远端 ComfyUI 算力",
                "provider": "manual",
                "gpu": info.get("gpu", ""),
                "vram_total_gb": float(info.get("vram_total_gb", 0.0)),
                "vram_free_gb": float(info.get("vram_free_gb", 0.0)),
                "comfy_version": info.get("comfy_version", ""),
                "comfy_url": url,
                "comfy_worker_urls": workers,
                "tts_url": clean_tts,
                "control_url": (control_url or "").strip().rstrip("/"),
                "control_token": (control_token or "").strip(),
                "started_at": now,
                "ready_at": now,
                "last_active_at": now,
                "last_health_at": now,
                "last_colab_keepalive_at": now,
                "colab_keepalive_count": 0,
                "error": "",
            })
            self._missed_health = 0
            self._last_colab_keepalive_at = now
        self._apply_comfy_host(url, worker_urls=workers)
        if clean_tts:
            self._apply_colab_tts(clean_tts)
        self._save_persisted()
        self._append_log(f"已绑定远端算力: {url} ({info.get('gpu', 'GPU')})")
        return self.get_status()

    def stop(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            prev_status = self._state["status"]
            if prev_status == "offline":
                # 多副本场景：本副本无本地算力会话但另一副本处于活跃状态时，写入跨副本关机指令供归属副本立刻执行
                if (
                    self.studio is not None
                    and getattr(self.studio, "is_postgres", False)
                    and hasattr(self.studio, "get_shared_runtime_kv")
                ):
                    try:
                        from filmkit.serve.cluster_coord import INSTANCE_ID

                        shared = self.studio.get_shared_runtime_kv("compute_live_state")
                        rem_st = (shared or {}).get("state") if isinstance(shared, dict) else None
                        if isinstance(rem_st, dict) and rem_st.get("status") not in (None, "", "offline"):
                            self.studio.set_shared_runtime_kv(
                                "compute_stop_cmd",
                                {
                                    "requested_by": INSTANCE_ID,
                                    "reason": reason,
                                    "ts": time.time(),
                                },
                            )
                            self._append_log(f"已向归属副本投递跨节点关机指令 ({reason})")
                    except Exception:
                        pass
                return self.get_status()
            self._cancel_boot.set()
            self._check_gpu_now.set()
            control_url = self._state["control_url"]
            control_token = self._state["control_token"]
            comfy_url = self._state["comfy_url"]
            old_tts_url = self._state["tts_url"]
            started_at = self._state["started_at"]
            gpu_name = self._state["gpu"]
            cli_session = self._state.get("cli_session") or ""
            self._state["status"] = "stopping"
            self._state["stage"] = "正在停止 ComfyUI / IndexTTS-2 并释放 Colab 运行时…"

        reason_label = "闲置超时自动关机" if reason == "idle_timeout" else "手动一键关闭"
        self._append_log(f"触发关闭云算力 ({reason_label})…")

        stopped_via = []
        release_verified: bool | None = None  # None：这条通道没法核实
        if self._ssh_proc is not None:
            self._stop_ssh_tunnel()
            stopped_via.append("ssh_gpu")
            release_verified = True
        if cli_session and self._driver is None:
            # 官方命令行：colab stop 后在会话列表里核实机器已经没了，这是最可靠的释放方式
            from filmkit.serve.colab_cli import ColabCli

            cli = ColabCli((self.studio.get_settings() if self.studio else {}).get("compute_colab_cli_bin", ""),
                           log=self._append_log)
            try:
                release_verified = cli.stop(cli_session, verify_sec=90)
            except Exception as e:
                release_verified = False
                self._append_log(f"colab stop 出错: {e}", "warn")
            if release_verified:
                stopped_via.append("colab_cli")
                control_url = control_token = ""  # 机器已没了，不用再走控制通道
        if self._driver is not None:
            try:
                self._driver.stop()
                stopped_via.append("driver")
            except Exception as e:
                self._append_log(f"驱动关机异常: {e}", "warn")
        else:
            # 保险 1: 通过云端控制通道远程触发 runtime.unassign()，并核实机器真的释放了
            if control_url and control_token:
                from filmkit.serve.colab_release import release_colab

                try:
                    if release_colab(control_url, control_token, log=self._append_log, attempts=2, verify_sec=45.0):
                        stopped_via.append("control_channel")
                        if release_verified is None or cli_session:
                            release_verified = True
                    elif release_verified is None:
                        release_verified = False
                except Exception as e:
                    if release_verified is None:
                        release_verified = False
                    self._append_log(f"云端控制通道关闭回退: {e}", "warn")

            # 保险 2: 通过仍在线的本地 colab-mcp 执行释放单元格
            mcp = self._mcp
            if mcp and mcp.is_alive():
                try:
                    added = mcp.call_tool("add_code_cell", {"cellIndex": 0, "language": "python", "code": _build_shutdown_code()}, timeout=15)
                    cid = json.loads(_extract_mcp_text(added)).get("newCellId")
                    if cid:
                        mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=20)
                        stopped_via.append("colab_mcp")
                        self._append_log("已通过 colab-mcp 调用 runtime.unassign() 释放运行时")
                except Exception as e:
                    self._append_log(f"colab-mcp 兜底关闭返回: {e}", "info")
                finally:
                    mcp.close()
                    self._mcp = None

        uptime_ms = int(max(0.0, time.time() - started_at) * 1000) if started_at else 0
        st_cfg = self.studio.get_settings() if self.studio else {}
        hourly_cu = float(st_cfg.get("compute_hourly_cu_rate") or 12.0)
        est_cu = round((uptime_ms / 3600000.0) * hourly_cu, 3)

        if self.studio and prev_status in ("ready", "booting"):
            try:
                self.studio.record_usage(
                    action="compute_session",
                    engine=self._state.get("provider", "colab_mcp"),
                    model=gpu_name or "colab_gpu",
                    target_id=comfy_url[:64],
                    duration_ms=uptime_ms,
                    status="ok",
                    est_cost_usd=round(est_cu * 0.10, 4),
                    compute_units=est_cu,
                    detail=f"{reason_label} | 约 {est_cu} CU | 通道: {','.join(stopped_via) or 'local'}",
                )
            except Exception:
                pass

        with self._lock:
            if release_verified is False:
                # 核实释放失败时保留 stopping_unverified 态与连接/会话凭证，绝不删 compute_state.json，允许用户在 UI 再次重试停表
                self._state.update({
                    "status": "stopping_unverified",
                    "stage": "停表未核实（可能仍在计费，请重试停止或前往 Colab 手动断开）",
                    "error": "没能确认 Colab 已释放，可能仍在计费",
                    "control_url": control_url,
                    "control_token": control_token,
                    "cli_session": cli_session,
                })
            else:
                self._state.update({
                    "status": "offline",
                    "stage": f"已关闭并释放 ({reason_label})",
                    "gpu": "",
                    "vram_total_gb": 0.0,
                    "vram_free_gb": 0.0,
                    "gpu_util": 0,
                    "comfy_url": "",
                    "comfy_worker_urls": [],
                    "tts_url": "",
                    "control_url": "",
                    "control_token": "",
                    "started_at": 0.0,
                    "ready_at": 0.0,
                    "last_active_at": 0.0,
                    "last_colab_keepalive_at": 0.0,
                    "colab_keepalive_count": 0,
                    "error": "",
                    "cli_session": "",
                })
            self._last_colab_keepalive_at = 0.0
        self._restore_fallback_tts(old_tts_url)
        self._save_persisted()
        self.invalidate_account_cache()
        if release_verified is False:
            self._append_log(
                f"!!! 没能确认 Colab 会话 {cli_session or ''} 已释放，可能仍在计费：请到 colab.research.google.com 手动断开，"
                "或在 Mac 上运行 colab stop -s " + (cli_session or "filmkit"), "error",
            )
        else:
            self._append_log("云算力已释放并停止计费")
        return self.get_status()

    # ---------- 后台启动工作线程 ----------
    def _boot_worker(self, model_keys: list[str]):
        try:
            if self._driver is not None:
                self._boot_via_custom_driver(model_keys)
                return
            st_cfg = self.studio.get_settings() if self.studio else {}
            provider = (st_cfg.get("compute_provider") or "auto").strip()
            if provider == "ssh_gpu":
                self._boot_via_ssh_gpu(st_cfg)
                return
            if provider in ("auto", "colab_cli"):
                from filmkit.serve.colab_cli import ColabCli

                cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
                if cli.installed and cli.authorized():
                    self._boot_via_colab_cli(cli, model_keys)
                    return
                if provider == "colab_cli":
                    raise RuntimeError(
                        "Colab 命令行工具未授权：Mac 请双击 ~/.filmkit/colab_login.command 授权，或容器内执行 colab sessions 完成一次 OAuth 授权"
                        if cli.installed else "没有安装 Colab 命令行工具：uv tool install google-colab-cli"
                    )
                self._append_log("Colab 命令行工具不可用（未安装或未授权），改用浏览器 colab-mcp 方式")
            self._boot_via_colab_mcp(model_keys)
        except Exception as e:
            if self._cancel_boot.is_set():
                return
            msg = str(e)
            self._append_log(f"启动失败: {msg}", "error")
            with self._lock:
                self._state["status"] = "error"
                self._state["stage"] = "启动失败"
                self._state["error"] = msg
                orphan = self._state.get("cli_session") or ""
            if orphan:
                # 机器可能已经分到并在计费：启动失败也要释放
                self._release_orphan_cli_session(orphan)
                with self._lock:
                    self._state["cli_session"] = ""
            if self._mcp:
                self._mcp.close()
                self._mcp = None

    def _boot_via_custom_driver(self, model_keys: list[str]):
        """供单元测试或未来扩展 Provider (如 Official Colab API / RunPod) 接入的标准钩子。"""
        info = self._driver.start(model_keys, on_stage=self._set_stage, cancel_event=self._cancel_boot)
        if self._cancel_boot.is_set():
            return
        self._mark_ready(info)

    def _set_stage(self, status: str, stage: str):
        with self._lock:
            if self._state["status"] != "stopping":
                self._state["status"] = status
                self._state["stage"] = stage
        self._append_log(stage)

    def _release_orphan_cli_session(self, name: str) -> None:
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
        try:
            ok = cli.stop(name, verify_sec=90)
        except Exception as e:
            ok = False
            self._append_log(f"释放遗留 Colab 会话出错: {e}", "error")
        if not ok:
            self._append_log(f"!!! 没能确认遗留的 Colab 会话 {name} 已释放，可能仍在计费，请到 Colab 页面手动断开", "error")
        self._save_persisted()

    def _boot_via_colab_cli(self, cli: Any, model_keys: list[str]):
        """官方命令行工具：直接要 GPU 机器、不经浏览器，全程无人值守。"""
        st_cfg = self.studio.get_settings() if self.studio else {}
        name = (st_cfg.get("compute_colab_session") or "filmkit").strip() or "filmkit"
        gpu_order = (self._boot_gpus_override or st_cfg.get("compute_colab_gpus") or "G4,A100,H100").strip()
        high_mem = bool(st_cfg.get("compute_colab_high_mem", True))
        with self._lock:
            self._state["provider"] = "colab_cli"
            self._state["cli_session"] = name
        auto_attach = bool(st_cfg.get("compute_colab_auto_attach", True))
        reused_existing = False
        try:
            if cli.session_exists(name):
                if auto_attach:
                    self._append_log(f"检测到已有 Colab 会话 {name}，直接复用以节省冷启与重下时间")
                    reused_existing = True
                else:
                    self._append_log(f"发现同名 Colab 会话 {name} 还开着，先释放再重新申请", "warn")
                    cli.stop(name, verify_sec=60)
            elif auto_attach and hasattr(cli, "attach_existing_assignment"):
                attached = cli.attach_existing_assignment(name, preferred_gpus=gpu_order)
                if attached:
                    self._append_log(
                        f"自动接管云端活跃 GPU 实例: {attached.get('hardware') or 'GPU'} "
                        f"({attached.get('endpoint')}) -> 会话 {name}"
                    )
                    reused_existing = True
        except Exception as exc:
            self._append_log(f"检查既有 Colab 会话 {name} 异常（将继续谨慎申请，避免忽略错误）: {exc}", "warn")
        if not reused_existing:
            self._set_stage("connecting", f"正在通过 Colab 命令行申请 GPU（优先顺序 {gpu_order}）…")
            got = cli.new(name, gpu_order, high_mem=high_mem, cancelled=self._cancel_boot.is_set)
        else:
            got = "REUSED"
        self._save_persisted()  # 机器一到手就记下来：服务中途重启也能把它释放掉
        if self._cancel_boot.is_set():
            # 申请过程中用户点了关闭：stop() 当时机器还没到手，这里补一次释放，免得刚分到的机器空转计费
            self._release_orphan_cli_session(name)
            return

        env_out = cli.exec_code(name, _build_env_check_code(), idle_timeout=120, overall_timeout=300)
        env_info = _parse_marker_json(env_out, "FILMKIT_ENV:") or {}
        if not env_info.get("has_gpu"):
            raise RuntimeError(f"申请到的 {got} 运行时里没检测到 GPU：{env_out.strip()[-300:]}")
        with self._lock:
            self._state["gpu"] = env_info.get("gpu", got)
            self._state["vram_total_gb"] = float(env_info.get("vram_total_gb") or 0.0)
            self._state["vram_free_gb"] = float(env_info.get("vram_free_gb") or 0.0)
            self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
            self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
        self._append_log(
            f"检测到云端 GPU: {env_info.get('gpu')} ({env_info.get('vram_total_gb')} GB 显存 / {env_info.get('ram_gb')} GB 内存)"
        )

        use_gdrive = bool(st_cfg.get("compute_gdrive_cache", True))
        gdrive_dir = (st_cfg.get("compute_gdrive_dir") or "/content/drive/MyDrive/filmkit_models").strip()
        if use_gdrive:
            use_gdrive = cli.drivemount(name)
        with_indextts = bool(st_cfg.get("compute_with_indextts", False)) or (
            (st_cfg.get("tts_engine") or "").strip() == "indextts"
        )
        dual_worker = bool(st_cfg.get("compute_dual_worker", True))
        pure_native_gpu = bool(st_cfg.get("h3_pure_native", True))
        enable_h3_safe_sage = False if pure_native_gpu else bool(st_cfg.get("compute_h3_safe_sage_attention", False))
        enable_teacache = False if pure_native_gpu else bool(st_cfg.get("compute_h3_teacache", False))
        self._set_stage("booting", f"正在云端安装 ComfyUI 并拉取模型 ({', '.join(model_keys)})…")
        setup_out = cli.exec_code(
            name,
            _build_setup_code(model_keys, use_gdrive_cache=use_gdrive, gdrive_cache_dir=gdrive_dir,
                              with_indextts=with_indextts, enable_h3_safe_sage=enable_h3_safe_sage,
                              enable_teacache=enable_teacache),
            idle_timeout=0, overall_timeout=2400,
        )
        setup_info = _parse_marker_json(setup_out, "FILMKIT_SETUP:")
        if setup_info is None:
            raise RuntimeError(f"云端安装没有返回完成标记：{setup_out.strip()[-400:]}")
        if self._cancel_boot.is_set():
            return
        self._append_log(
            f"ComfyUI 与 {len(setup_info.get('models') or [])} 个模型就绪（命中缓存 {setup_info.get('cache_hits', 0)}，"
            f"{'Google Drive 缓存' if setup_info.get('gdrive_mounted') else '临时盘'}，耗时 {setup_info.get('elapsed_s', 0)}s）"
        )

        self._set_stage("booting", "正在启动 ComfyUI 服务与 Cloudflare 加密隧道…")
        control_token = secrets.token_urlsafe(24)
        launch_out = cli.exec_code(
            name, _build_launch_code(control_token, with_indextts=with_indextts, dual_worker=dual_worker),
            idle_timeout=240, overall_timeout=600,
        )
        ready_info = _parse_marker_json(launch_out, "FILMKIT_READY:")
        if ready_info is None:
            raise RuntimeError(f"ComfyUI 启动没有返回就绪标记：{launch_out.strip()[-400:]}")
        if self._cancel_boot.is_set():
            return
        ready_info["control_token"] = control_token
        comfy_url = (ready_info.get("comfy_url") or "").strip().rstrip("/")
        if comfy_url:
            self._set_stage("booting", "等待 Cloudflare 隧道生效并校验模型列表…")
            self._wait_tunnel_ready(comfy_url, expect_models=bool(model_keys), timeout=60.0)
        for extra_url in (ready_info.get("comfy_worker_urls") or [])[1:]:
            eu = (extra_url or "").strip().rstrip("/")
            if eu:
                self._wait_tunnel_ready(eu, expect_models=False, timeout=25.0)
        self._mark_ready(ready_info)

    def _boot_via_colab_mcp(self, model_keys: list[str]):
        st_cfg = self.studio.get_settings() if self.studio else {}
        cmd = resolve_colab_mcp_cmd(st_cfg.get("compute_colab_mcp_bin", ""))
        self._append_log(f"拉起本地 MCP 进程: {' '.join(cmd)}")
        if self._mcp:
            self._mcp.close()
        mcp = McpStdioClient(cmd, on_log=self._append_log)
        self._mcp = mcp
        mcp.start(timeout=25.0)
        if self._cancel_boot.is_set():
            mcp.close()
            self._mcp = None
            return

        self._set_stage("connecting", "正在打开 Chrome 中的 Google Colab 并等待连接…")
        conn_res = mcp.call_tool("open_colab_browser_connection", {}, timeout=75.0)
        conn_txt = _extract_mcp_text(conn_res).strip().lower()
        if "true" not in conn_txt:
            raise RuntimeError("未能在 60 秒内连接到 Chrome 中的 Google Colab，请确认 Chrome 已登录 Google 账号后重试")
        self._append_log("已成功建立 Colab 浏览器会话连接")

        # 探测 GPU：若默认落在 CPU 运行时，进入 awaiting_gpu 轮询等待用户切到 A100/L4
        env_cell_id = self._ensure_cell(mcp, 0, _build_env_check_code())
        env_info = self._run_and_parse(mcp, env_cell_id, "FILMKIT_ENV:", timeout=60.0)
        wait_deadline = time.time() + 600
        while not env_info.get("has_gpu"):
            if self._cancel_boot.is_set():
                return
            if time.time() > wait_deadline:
                raise RuntimeError("等待切换 GPU 超时 (10 分钟)，请在 Colab 切换为 A100 或 L4 后重新启动")
            with self._lock:
                self._state["status"] = "awaiting_gpu"
                self._state["stage"] = "已连上 Colab（当前为 CPU 运行时），请在 Chrome 切换为 A100 / L4 后系统将自动接管部署"
                self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
                self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
            self._check_gpu_now.clear()
            self._check_gpu_now.wait(timeout=3.5)
            if self._cancel_boot.is_set():
                return
            try:
                env_cell_id = self._ensure_cell(mcp, 0, _build_env_check_code())
                env_info = self._run_and_parse(mcp, env_cell_id, "FILMKIT_ENV:", timeout=45.0)
            except Exception:
                # 切运行时瞬间 kernel 重启会抛短暂异常，继续等待即可
                env_info = {"has_gpu": False}

        with self._lock:
            self._state["gpu"] = env_info.get("gpu", "")
            self._state["vram_total_gb"] = float(env_info.get("vram_total_gb") or 0.0)
            self._state["vram_free_gb"] = float(env_info.get("vram_free_gb") or 0.0)
            self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
            self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
        self._append_log(
            f"检测到云端 GPU: {env_info['gpu']} ({env_info['vram_total_gb']} GB 显存 / {env_info['ram_gb']} GB 内存)"
        )

        # 阶段 1 & 2: 安装 ComfyUI + 可选 IndexTTS-2 + Google Drive 缓存复用 / 并发拉取所选模型 + 自动环境补丁
        use_gdrive = bool(st_cfg.get("compute_gdrive_cache", True))
        gdrive_dir = (st_cfg.get("compute_gdrive_dir") or "/content/drive/MyDrive/filmkit_models").strip()
        with_indextts = bool(st_cfg.get("compute_with_indextts", False)) or (
            (st_cfg.get("tts_engine") or "").strip() == "indextts"
        )
        dual_worker = bool(st_cfg.get("compute_dual_worker", True))
        pure_native_gpu = bool(st_cfg.get("h3_pure_native", True))
        enable_h3_safe_sage = False if pure_native_gpu else bool(st_cfg.get("compute_h3_safe_sage_attention", False))
        enable_teacache = False if pure_native_gpu else bool(st_cfg.get("compute_h3_teacache", False))
        tts_tag = " + IndexTTS-2 配音引擎" if with_indextts else ""
        self._set_stage(
            "booting",
            f"正在云端安装 ComfyUI{tts_tag}并复用 Google Drive 缓存 / 拉取模型 ({', '.join(model_keys)})…"
            if use_gdrive else f"正在云端安装 ComfyUI{tts_tag}并高速拉取模型 ({', '.join(model_keys)})…",
        )
        setup_cid = self._add_cell(
            mcp, 1,
            _build_setup_code(
                model_keys,
                use_gdrive_cache=use_gdrive,
                gdrive_cache_dir=gdrive_dir,
                with_indextts=with_indextts,
                enable_h3_safe_sage=enable_h3_safe_sage,
                enable_teacache=enable_teacache,
            ),
        )
        setup_info = self._run_and_parse(mcp, setup_cid, "FILMKIT_SETUP:", timeout=1200.0)
        if self._cancel_boot.is_set():
            return
        cache_hits = int(setup_info.get("cache_hits") or 0)
        total_models = len(setup_info.get("models") or [])
        patches = setup_info.get("patches_applied") or []
        gd_tag = "Google Drive 缓存已挂载" if setup_info.get("gdrive_mounted") else "本地临时盘模式"
        patch_tag = f"，已应用补丁: {', '.join(patches)}" if patches else ""
        tts_status_tag = (
            "，IndexTTS-2 已就绪"
            if setup_info.get("indextts_ready")
            else (f"，IndexTTS-2 跳过: {setup_info.get('indextts_error')}" if with_indextts and setup_info.get("indextts_error") else "")
        )
        self._append_log(
            f"ComfyUI 与 {total_models} 个模型权重就绪 (命中缓存 {cache_hits}/{total_models}，{gd_tag}{patch_tag}{tts_status_tag}，耗时 {setup_info.get('elapsed_s', 0)}s)"
        )

        # 阶段 3: 拉起 ComfyUI (+ >=75GB 大显存双路 Worker) + IndexTTS-2 + 安全控制通道 + Cloudflare 隧道
        self._set_stage("booting", "正在启动 ComfyUI、IndexTTS-2 服务与 Cloudflare 加密隧道…" if with_indextts else "正在启动 ComfyUI 服务与 Cloudflare 加密隧道…")
        control_token = secrets.token_urlsafe(24)
        launch_cid = self._add_cell(
            mcp, 2,
            _build_launch_code(control_token, with_indextts=with_indextts, dual_worker=dual_worker),
        )
        ready_info = self._run_and_parse(mcp, launch_cid, "FILMKIT_READY:", timeout=180.0)
        if self._cancel_boot.is_set():
            return
        ready_info["control_token"] = control_token
        comfy_url = (ready_info.get("comfy_url") or "").strip().rstrip("/")
        if comfy_url:
            self._set_stage("booting", "等待 Cloudflare 隧道 DNS 生效并校验模型列表…")
            self._wait_tunnel_ready(comfy_url, expect_models=bool(model_keys), timeout=45.0)
        for extra_url in (ready_info.get("comfy_worker_urls") or [])[1:]:
            eu = (extra_url or "").strip().rstrip("/")
            if eu:
                self._wait_tunnel_ready(eu, expect_models=False, timeout=25.0)
        self._mark_ready(ready_info)

    def _wait_tunnel_ready(self, comfy_url: str, *, expect_models: bool = True, timeout: float = 45.0) -> bool:
        """等待 trycloudflare 隧道 DNS 生效且 ComfyUI /object_info/UNETLoader 正常返回模型列表。"""
        deadline = time.time() + max(5.0, float(timeout))
        url_obj = f"{comfy_url.rstrip('/')}/object_info/UNETLoader"
        url_stats = f"{comfy_url.rstrip('/')}/system_stats"
        while time.time() < deadline:
            if self._cancel_boot.is_set():
                return False
            try:
                with urllib.request.urlopen(url_obj, timeout=6) as r:
                    if r.status == 200:
                        data = json.loads(r.read().decode("utf-8"))
                        unets = (
                            (((data.get("UNETLoader") or {}).get("input") or {}).get("required") or {}).get("unet_name")
                            or [[]]
                        )[0]
                        if not expect_models or (isinstance(unets, list) and len(unets) > 0):
                            self._append_log(f"隧道校验通过，已识别 {len(unets) if isinstance(unets, list) else 0} 个扩散权重")
                            return True
            except Exception:
                try:
                    with urllib.request.urlopen(url_stats, timeout=4) as r2:
                        if r2.status == 200 and not expect_models:
                            return True
                except Exception:
                    pass
            time.sleep(2.5)
        self._append_log("隧道预热校验达到等待上限，继续标记就绪（下游请求会自动重试）", "warn")
        return False

    def _mark_ready(self, info: dict[str, Any]):
        comfy_url = (info.get("comfy_url") or "").strip().rstrip("/")
        if not comfy_url:
            raise RuntimeError("启动脚本未返回有效的 ComfyUI 隧道地址")
        raw_workers = info.get("comfy_worker_urls") or [comfy_url]
        worker_urls: list[str] = []
        for u in [comfy_url, *raw_workers]:
            cu = (u or "").strip().rstrip("/")
            if cu and cu not in worker_urls:
                worker_urls.append(cu)
        tts_url = (info.get("tts_url") or "").strip().rstrip("/")
        now = time.time()
        dual_tag = f"（{len(worker_urls)} 路并行 Worker）" if len(worker_urls) > 1 else ""
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": f"云端 GPU 算力{dual_tag}（含 IndexTTS-2 配音）就绪，可直接出片" if tts_url else f"云端 GPU 算力{dual_tag}就绪，可直接提交出片任务",
                "gpu": info.get("gpu") or self._state["gpu"],
                "vram_total_gb": float(info.get("vram_total_gb") or self._state["vram_total_gb"] or 0.0),
                "vram_free_gb": float(info.get("vram_free_gb") or self._state["vram_free_gb"] or 0.0),
                "comfy_version": info.get("comfy_version") or "",
                "comfy_url": comfy_url,
                "comfy_worker_urls": worker_urls,
                "tts_url": tts_url,
                "control_url": (info.get("control_url") or "").strip().rstrip("/"),
                "control_token": (info.get("control_token") or "").strip(),
                "ready_at": now,
                "last_active_at": now,
                "last_health_at": now,
                "last_colab_keepalive_at": now,
                "colab_keepalive_count": 0,
                "error": "",
            })
            self._missed_health = 0
            self._last_colab_keepalive_at = now
        self._apply_comfy_host(comfy_url, worker_urls=worker_urls)
        if tts_url:
            self._apply_colab_tts(tts_url)
        self._save_persisted()
        self._append_log(f"云算力已就绪并自动回填 comfy_host -> {comfy_url}" + (f" (共 {len(worker_urls)} 路 Worker)" if len(worker_urls) > 1 else ""))

    def _apply_colab_tts(self, tts_url: str):
        if not self.studio or not tts_url:
            return
        try:
            self.studio.update_settings({
                "tts_engine": "indextts",
                "tts_base_url": f"{tts_url.rstrip('/')}/v1",
                "tts_model": "indextts-2",
            })
            self._append_log(f"云端 IndexTTS-2 已自动接入演播台 -> {tts_url}/v1 (CUDA FP16 + 闲置自动释显存)")
        except Exception as e:
            self._append_log(f"写回云端 IndexTTS-2 地址失败: {e}", "warn")

    def _restore_fallback_tts(self, old_tts_url: str = ""):
        if not self.studio:
            return
        try:
            st = self.studio.get_settings()
            cur_base = (st.get("tts_base_url") or "").strip().rstrip("/")
            cur_eng = (st.get("tts_engine") or "").strip()
            old_clean = (old_tts_url or "").strip().rstrip("/")
            is_dead_colab = bool(
                cur_eng == "indextts"
                and cur_base
                and ((old_clean and cur_base.startswith(old_clean)) or ".trycloudflare.com" in cur_base)
            )
            if is_dead_colab:
                fallback = (st.get("tts_fallback_engine") or "edge_tts").strip() or "edge_tts"
                self.studio.update_settings({
                    "tts_engine": fallback,
                    "tts_base_url": "",
                })
                self._append_log(f"云算力已关闭，演播台离线试听已自动回退为 {fallback}")
        except Exception as e:
            self._append_log(f"回退离线 TTS 配置失败: {e}", "warn")

    def _apply_comfy_host(self, comfy_url: str, worker_urls: list[str] | None = None):
        if self.studio:
            try:
                patch: dict[str, Any] = {"comfy_host": comfy_url}
                if worker_urls is not None:
                    patch["comfy_worker_hosts"] = ",".join(u for u in worker_urls if u)
                self.studio.update_settings(patch)
            except Exception as e:
                self._append_log(f"写回 comfy_host 失败: {e}", "warn")
        if self.scheduler:
            try:
                self.scheduler._vram_cache.clear()
                if hasattr(self.scheduler, "rebind_queued_comfy_host"):
                    rebound = self.scheduler.rebind_queued_comfy_host(comfy_url)
                    if rebound:
                        self._append_log(f"已将队列中 {rebound} 个待跑渲染任务自动指向新算力地址")
            except Exception:
                pass

    def _ensure_cell(self, mcp: McpStdioClient, idx: int, code: str) -> str:
        cells_res = mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0)
        try:
            cells = json.loads(_extract_mcp_text(cells_res)).get("cells") or []
        except Exception:
            cells = []
        if idx < len(cells) and cells[idx].get("cell_type") == "code" and cells[idx].get("id"):
            cid = cells[idx]["id"]
            mcp.call_tool("update_cell", {"cellId": cid, "content": code}, timeout=20.0)
            return cid
        return self._add_cell(mcp, idx, code)

    def _add_cell(self, mcp: McpStdioClient, idx: int, code: str) -> str:
        res = mcp.call_tool("add_code_cell", {"cellIndex": idx, "language": "python", "code": code}, timeout=20.0)
        data = json.loads(_extract_mcp_text(res))
        cid = data.get("newCellId")
        if not cid:
            raise RuntimeError("未能获取新创建的 Colab 单元格 ID")
        return cid

    def _run_and_parse(self, mcp: McpStdioClient, cell_id: str, marker: str, timeout: float = 300.0) -> dict[str, Any]:
        res = mcp.call_tool("run_code_cell", {"cellId": cell_id}, timeout=timeout)
        stdout, err = _extract_cell_stdout(res)
        if err:
            raise RuntimeError(f"云端单元格执行异常: {err}")
        parsed = _parse_marker_json(stdout, marker)
        if parsed is None:
            tail = (stdout or "").strip()[-400:]
            raise RuntimeError(f"未收到预期输出标记 {marker}，云端输出: {tail}")
        return parsed

    # ---------- 后台监控 & 闲置自动关机 ----------
    def touch_activity(self) -> None:
        now = time.time()
        with self._lock:
            if now > self._state.get("last_active_at", 0.0):
                self._state["last_active_at"] = now

    def _has_active_comfy_tasks(self) -> bool:
        if self.scheduler:
            if hasattr(self.scheduler, "has_active_comfy_tasks"):
                try:
                    if bool(self.scheduler.has_active_comfy_tasks()):
                        return True
                except Exception:
                    pass
            elif bool(self.scheduler.running_tasks()):
                return True
        # 同时检查演播台 batch_jobs（单集批量转动态/批量超分/项目跨集连拍均在线程池直连 ComfyUI，不进 queue.db）
        if self.studio and hasattr(self.studio, "list_batch_jobs"):
            try:
                for kind in ("episode", "project"):
                    jobs = self.studio.list_batch_jobs(kind) or {}
                    if any(isinstance(v, dict) and v.get("running") for v in jobs.values()):
                        return True
            except Exception:
                pass
        # 仅在即将做闲置判定且配置了真实远端 comfy_url 时，顺带核对远端 ComfyUI /queue 是否有在跑工作流，防误杀外部脚本连拍
        with self._lock:
            comfy_url = str(self._state.get("comfy_url") or "").strip().rstrip("/")
        if comfy_url and self._driver is None:
            try:
                with urllib.request.urlopen(f"{comfy_url}/queue", timeout=4) as r:
                    if r.status == 200:
                        q = json.loads(r.read().decode("utf-8"))
                        if (q.get("queue_running") or []) or (q.get("queue_pending") or []):
                            return True
            except Exception:
                pass
        return False

    def _probe_health(self) -> dict[str, Any] | None:
        with self._lock:
            ctrl_url = self._state["control_url"]
            ctrl_tok = self._state["control_token"]
            comfy_url = self._state["comfy_url"]
        if self._driver is not None and hasattr(self._driver, "health"):
            return self._driver.health()
        if ctrl_url and ctrl_tok:
            try:
                req = urllib.request.Request(
                    f"{ctrl_url}/health",
                    headers={"Authorization": f"Bearer {ctrl_tok}"},
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=6) as r:
                    if r.status == 200:
                        return json.loads(r.read().decode("utf-8"))
            except Exception:
                pass
        if comfy_url:
            res = self._probe_comfy_direct(comfy_url)
            if res.get("ok"):
                return res
        return None

    def _probe_comfy_direct(self, comfy_url: str) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(f"{comfy_url.rstrip('/')}/system_stats", timeout=6) as r:
                data = json.loads(r.read().decode("utf-8"))
            dev = (data.get("devices") or [{}])[0]
            return {
                "ok": True,
                "comfy_version": (data.get("system") or {}).get("comfyui_version", ""),
                "gpu": dev.get("name", ""),
                "vram_total_gb": round(dev.get("vram_total", 0) / (1024**3), 1),
                "vram_free_gb": round(dev.get("vram_free", 0) / (1024**3), 1),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _watchdog_loop(self):
        while not self._stop_watchdog.is_set():
            try:
                self._watchdog_tick()
            except Exception as e:
                self._append_log(f"守卫检测异常: {e}", "warn")
            self._stop_watchdog.wait(15.0)

    def _watchdog_tick(self):
        # 1) 响应跨副本投递的远程关机指令
        if (
            self.studio is not None
            and getattr(self.studio, "is_postgres", False)
            and hasattr(self.studio, "get_shared_runtime_kv")
        ):
            try:
                cmd = self.studio.get_shared_runtime_kv("compute_stop_cmd")
                if isinstance(cmd, dict) and float(cmd.get("ts") or 0.0) > 0:
                    with self._lock:
                        local_active = self._state["status"] not in ("offline", "stopping")
                    if local_active:
                        self.studio.set_shared_runtime_kv("compute_stop_cmd", {"ts": 0.0})
                        self.stop(reason=str(cmd.get("reason") or "remote_manual"))
                        return
            except Exception:
                pass

        with self._lock:
            status = self._state["status"]
        if status != "ready":
            return

        # 2) 多副本选主保护：仅主看门狗或算力归属副本执行健康巡检与自动停表，杜绝重复保活或误关机
        if self.coordinator is not None and hasattr(self.coordinator, "try_acquire_leader"):
            if not self.coordinator.try_acquire_leader("compute_watchdog"):
                return

        now = time.time()
        health = self._probe_health()
        if health:
            self._missed_health = 0
            with self._lock:
                if health.get("gpu"):
                    self._state["gpu"] = health["gpu"]
                if health.get("vram_total_gb"):
                    self._state["vram_total_gb"] = float(health["vram_total_gb"])
                if health.get("vram_free_gb") is not None:
                    self._state["vram_free_gb"] = float(health["vram_free_gb"])
                if health.get("gpu_util") is not None:
                    self._state["gpu_util"] = int(health["gpu_util"])
                self._state["last_health_at"] = now
        else:
            self._missed_health += 1
            if self._missed_health >= 3:
                with self._lock:
                    prov = self._state.get("provider", "")
                    cli_sess = (self._state.get("cli_session") or "").strip()
                if prov == "colab_cli" and cli_sess and self._driver is None:
                    if self._try_heal_colab_tunnels(cli_sess):
                        self._missed_health = 0
                        return
                    # 隧道重建失败时，先用 Colab CLI 尝试安全释放并核实，避免隧道抖动导致云端卡无人看管持续计费
                    self._append_log(f"隧道重建失败，尝试通过 Colab CLI 释放会话 {cli_sess} 以防空转计费…", "warn")
                    from filmkit.serve.colab_cli import ColabCli
                    st_cfg = self.studio.get_settings() if self.studio else {}
                    cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
                    released = False
                    try:
                        released = cli.stop(cli_sess, verify_sec=30)
                    except Exception as se:
                        self._append_log(f"看门狗兜底停表失败: {se}", "error")
                    if not released:
                        with self._lock:
                            self._state.update({
                                "status": "stopping_unverified",
                                "stage": "云端心跳与隧道失联且停表未核实，请立即重试停止或前往 Colab 手动断开",
                                "error": f"Colab 会话 {cli_sess} 失联且未能确认释放，可能仍在计费",
                            })
                        self._save_persisted()
                        return
                if prov == "ssh_gpu" and self._driver is None:
                    if self._try_heal_ssh_tunnel():
                        self._missed_health = 0
                        return
                self._append_log("云端实例连续 3 次心跳不可达，判定已离线并同步状态", "warn")
                with self._lock:
                    old_tts = self._state.get("tts_url", "")
                    self._state.update({
                        "status": "offline",
                        "stage": "云端实例已断开",
                        "comfy_url": "",
                        "comfy_worker_urls": [],
                        "tts_url": "",
                        "control_url": "",
                        "control_token": "",
                        "started_at": 0.0,
                        "ready_at": 0.0,
                        "last_active_at": 0.0,
                        "last_colab_keepalive_at": 0.0,
                        "colab_keepalive_count": 0,
                    })
                    self._last_colab_keepalive_at = 0.0
                self._restore_fallback_tts(old_tts)
                self._save_persisted()
                return

        if self._has_active_comfy_tasks():
            with self._lock:
                if now > self._state["last_active_at"]:
                    self._state["last_active_at"] = now
            self._maybe_colab_keepalive(now)
            return

        st_cfg = self.studio.get_settings() if self.studio else {}
        auto_min = max(0, int(st_cfg.get("compute_auto_shutdown_min") or 0))
        if auto_min <= 0:
            self._maybe_colab_keepalive(now)
            return
        with self._lock:
            base_ts = max(self._state["last_active_at"], self._state["ready_at"], self._state["started_at"])
        if base_ts > 0 and (now - base_ts) >= auto_min * 60:
            self._append_log(f"队列已连续空闲超过 {auto_min} 分钟，触发自动关机释放算力")
            self.stop(reason="idle_timeout")
            return
        self._maybe_colab_keepalive(now)

    def _maybe_colab_keepalive(self, now: float):
        """每隔 _keepalive_interval_sec（默认 6 分钟）通过 Colab CLI 续期 proxy token 并唤醒内核，避免 90 分钟闲置回收。"""
        if self._driver is not None or self._stop_watchdog.is_set() or self._keepalive_inflight.is_set():
            return
        with self._lock:
            if self._state["status"] != "ready":
                return
            if self._state.get("provider") != "colab_cli":
                return
            cli_session = (self._state.get("cli_session") or "").strip()
            if not cli_session:
                return
            if (now - self._last_colab_keepalive_at) < self._keepalive_interval_sec:
                return
            self._last_colab_keepalive_at = now
        self._keepalive_inflight.set()
        threading.Thread(
            target=self._run_colab_keepalive,
            args=(cli_session,),
            daemon=True,
            name=f"compute-ka-{cli_session}",
        ).start()

    def _run_colab_keepalive(self, cli_session: str):
        try:
            from filmkit.serve.colab_cli import ColabCli

            st_cfg = self.studio.get_settings() if self.studio else {}
            cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=lambda m: self._append_log(m, "warn"))
            ok = cli.keepalive(cli_session, timeout=45.0)
            if ok:
                ts = time.time()
                with self._lock:
                    if self._state["status"] == "ready" and (self._state.get("cli_session") or "").strip() == cli_session:
                        self._state["last_colab_keepalive_at"] = ts
                        self._state["colab_keepalive_count"] = int(self._state.get("colab_keepalive_count") or 0) + 1
                        cnt = self._state["colab_keepalive_count"]
                    else:
                        cnt = 0
                if cnt == 1 or (cnt > 0 and cnt % 5 == 0):
                    self._append_log(f"Colab 内核保活心跳正常（累计第 {cnt} 次，会话 {cli_session}）")
        except Exception as e:
            self._append_log(f"Colab 保活线程异常: {e}", "warn")
        finally:
            self._keepalive_inflight.clear()

    def _try_heal_colab_tunnels(self, cli_session: str) -> bool:
        """心跳连续 3 次失联时，在判离线前先核查 Colab 会话是否仍活；若仅免费隧道断开则原地重建隧道。"""
        try:
            from filmkit.colab_session import restart_tunnels_on_session
            from filmkit.serve.colab_cli import ColabCli

            st_cfg = self.studio.get_settings() if self.studio else {}
            cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=lambda m: self._append_log(m, "warn"))
            self._append_log(f"隧道连续失联，尝试通过 Colab 会话 {cli_session} 原地重建 cloudflared…", "warn")
            healed = restart_tunnels_on_session(cli_session, cli=cli, log=lambda m: self._append_log(m))
            if not healed or not healed.get("comfy_url"):
                return False
            new_comfy = healed["comfy_url"]
            new_workers = healed.get("comfy_worker_urls") or [new_comfy]
            new_ctrl = healed.get("control_url") or ""
            new_tts = healed.get("tts_url") or ""
            self._wait_tunnel_ready(new_comfy, timeout=35.0)
            now = time.time()
            with self._lock:
                self._state["comfy_url"] = new_comfy
                self._state["comfy_worker_urls"] = new_workers
                if new_ctrl:
                    self._state["control_url"] = new_ctrl
                if new_tts:
                    self._state["tts_url"] = new_tts
                self._state["last_health_at"] = now
            self._apply_comfy_host(new_comfy, new_workers)
            if new_tts:
                self._apply_colab_tts(new_tts)
            self._save_persisted()
            self._append_log(f"Cloudflare 隧道已自动重建自愈 -> {new_comfy}（未中断 GPU 与队列）")
            return True
        except Exception as e:
            self._append_log(f"尝试重建隧道未成功: {e}", "warn")
            return False

    # ---------- 常驻独立 GPU (SSH 固定端口转发，AutoDL / RunPod / 自有内网 GPU) ----------
    @staticmethod
    def _alloc_free_port() -> int:
        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def _stop_ssh_tunnel(self) -> None:
        proc = self._ssh_proc
        self._ssh_proc = None
        if proc is None:
            return
        try:
            proc.terminate()
            proc.wait(timeout=4)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _start_ssh_tunnel(self, st_cfg: dict[str, Any]) -> tuple[str, str]:
        host = str(st_cfg.get("compute_ssh_host") or "").strip()
        if not host:
            raise RuntimeError("请先在「设置 → 云算力」填写常驻 GPU 的 SSH 主机地址（compute_ssh_host）")
        port = int(st_cfg.get("compute_ssh_port") or 22)
        user = str(st_cfg.get("compute_ssh_user") or "root").strip() or "root"
        if host.startswith("-") or user.startswith("-"):
            raise RuntimeError("非法 SSH 主机或用户名（不得以 '-' 开头）")
        key_path = str(st_cfg.get("compute_ssh_key_path") or "").strip()
        rem_comfy = int(st_cfg.get("compute_ssh_remote_comfy_port") or 8188)
        rem_ctrl = int(st_cfg.get("compute_ssh_remote_ctrl_port") or 0)

        self._stop_ssh_tunnel()
        local_comfy = self._alloc_free_port()
        local_ctrl = self._alloc_free_port() if rem_ctrl > 0 else 0
        cmd = [
            "ssh", "-N",
            "-o", "BatchMode=yes",
            "-o", "ExitOnForwardFailure=yes",
            "-o", "ServerAliveInterval=30",
            "-o", "ServerAliveCountMax=3",
            "-o", "StrictHostKeyChecking=accept-new",
            "-p", str(port),
            "-L", f"127.0.0.1:{local_comfy}:127.0.0.1:{rem_comfy}",
        ]
        if local_ctrl and rem_ctrl > 0:
            cmd += ["-L", f"127.0.0.1:{local_ctrl}:127.0.0.1:{rem_ctrl}"]
        if key_path:
            cmd += ["-i", os.path.expanduser(key_path)]
        cmd += ["--", f"{user}@{host}"]
        self._ssh_proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        self._ssh_local_comfy_port = local_comfy
        self._ssh_local_ctrl_port = local_ctrl
        return f"http://127.0.0.1:{local_comfy}", (f"http://127.0.0.1:{local_ctrl}" if local_ctrl else "")

    def _boot_via_ssh_gpu(self, st_cfg: dict[str, Any]) -> None:
        self._set_stage("booting", "正在建立常驻 GPU SSH 隧道…")
        comfy_url, ctrl_url = self._start_ssh_tunnel(st_cfg)
        deadline = time.time() + 25.0
        probe: dict[str, Any] = {}
        while time.time() < deadline:
            if self._cancel_boot.is_set():
                self._stop_ssh_tunnel()
                return
            if self._ssh_proc and self._ssh_proc.poll() is not None:
                err = (self._ssh_proc.stderr.read() if self._ssh_proc.stderr else "").strip()[-300:]
                raise RuntimeError(f"SSH 隧道提前退出: {err or '请检查主机、端口与公钥免密登录'}")
            probe = self._probe_comfy_direct(comfy_url)
            if probe.get("ok"):
                break
            time.sleep(1.0)
        if not probe.get("ok"):
            self._stop_ssh_tunnel()
            raise RuntimeError(f"SSH 隧道已连上但远端 ComfyUI 无响应: {probe.get('error') or 'timeout'}")
        with self._lock:
            self._state["provider"] = "ssh_gpu"
        self._mark_ready({
            "comfy_url": comfy_url,
            "comfy_worker_urls": [comfy_url],
            "control_url": ctrl_url,
            "control_token": "",
            "gpu": probe.get("gpu") or f"SSH GPU ({st_cfg.get('compute_ssh_host')})",
            "vram_total_gb": probe.get("vram_total_gb", 0.0),
            "vram_free_gb": probe.get("vram_free_gb", 0.0),
            "comfy_version": probe.get("comfy_version", ""),
        })

    def _try_heal_ssh_tunnel(self) -> bool:
        try:
            st_cfg = self.studio.get_settings() if self.studio else {}
            self._append_log("常驻 GPU SSH 隧道心跳中断，尝试自动重建转发…", "warn")
            comfy_url, ctrl_url = self._start_ssh_tunnel(st_cfg)
            for _ in range(15):
                probe = self._probe_comfy_direct(comfy_url)
                if probe.get("ok"):
                    now = time.time()
                    with self._lock:
                        self._state["comfy_url"] = comfy_url
                        self._state["comfy_worker_urls"] = [comfy_url]
                        self._state["control_url"] = ctrl_url
                        self._state["last_health_at"] = now
                    self._apply_comfy_host(comfy_url, [comfy_url])
                    self._save_persisted()
                    self._append_log(f"常驻 GPU SSH 隧道已自愈 -> {comfy_url}")
                    return True
                time.sleep(1.0)
        except Exception as e:
            self._append_log(f"SSH 隧道自愈失败: {e}", "warn")
        return False
