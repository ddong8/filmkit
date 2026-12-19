"""调度器:把 queued 任务派给 worker 子进程跑。

并发规则(核心):
- **同一个 ComfyUI 实例(同 host)最多 1 个任务并行** —— 同一张卡不能同时跑两个
  出片任务,否则显存互踩 OOM。不同 host(不同机器/实例)可并行。
- `--workers N` 封顶同时跑的 worker 总数(N 默认 2,足够双实例)。

调度循环是后台线程,轮询 store:按 优先级/提交时间 取 queued 任务,满足上面两条
才 claim + 起 worker。worker 结束释放 host 槽。纯逻辑可单测(用假 worker)。

解释器:worker 子进程需要一个**装有 pyyaml** 的 python(出片链路依赖它)。
`pick_python()` 优先用当前解释器,缺 pyyaml 时自动找候选(如 anaconda)。
"""
import hashlib
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path

from filmkit.serve import SERVE_BASE
from filmkit.serve.worker import NonRetryableTaskError, Worker
from filmkit.pipeline import budget as _budget

# 找备用解释器时优先试这些常见位置(按序)
_FALLBACK_PYTHONS = [
    os.path.expanduser(r"~\anaconda3\python.exe"),
    os.path.expanduser(r"~\miniconda3\python.exe"),
    "python", "python3",
]


def _has_yaml(py):
    try:
        res = subprocess.run([py, "-c", "import yaml"], capture_output=True, timeout=15)
        return res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pick_python(prefer=None, log=None):
    """挑一个装有 pyyaml 的解释器给 worker 子进程用。"""
    def ok(py):
        if not py:
            return False
        if Path(py).name == "python" or not Path(py).suffix:
            path = shutil.which(py)
            if not path:
                return False
            return _has_yaml(path)
        return Path(py).is_file() and _has_yaml(py)

    candidates = list(dict.fromkeys([prefer, sys.executable, *_FALLBACK_PYTHONS]))
    for py in candidates:
        if ok(py):
            if log and py != sys.executable:
                log(f"  worker 解释器: {py}(当前解释器缺 pyyaml,已自动切换)")
            return py
    if log:
        log("  ! 没找到带 pyyaml 的解释器,worker 用当前解释器(出片时若报缺 yaml 请换)")
    return sys.executable


class Scheduler:
    def __init__(self, store, root, python=None, workers=2, max_attempts=3,
                 vram_check=True, vram_margin_gb=2.0, log=None):
        self.store = store
        self.root = Path(root)
        self.python = python or pick_python(log=log)
        self.workers = max(1, int(workers))
        self.max_attempts = max(1, int(max_attempts))   # 一个任务最多跑几次(含首次)
        self.vram_check = bool(vram_check)               # 调度前探目标实例空闲显存,不够不派
        self.vram_margin_gb = max(0.0, float(vram_margin_gb))
        self._vram_cache = {}                            # host -> (free_gb, ts)
        self._quantized_cache = {}                       # 只装有量化权重的主机可沿用自动降档
        self._peak_cache = OrderedDict()                # 只保留配置摘要及预算，避免反复解析长队列 YAML
        self.log = log or (lambda *a, **k: None)
        self._active = {}          # task_id -> {"worker": Worker, "thread": Thread, "host": str}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    # ---------- 生命周期 ----------
    def start(self):
        recovered = self.store.recover()
        if recovered:
            self.log(f"  重启回收: {len(recovered)} 个任务回到排队,重新跑")
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self, timeout=15.0):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        # 先停止派发并等待所有执行线程在有限超时内写回，避免阻塞 SIGTERM
        with self._lock:
            threads = [item["thread"] for item in self._active.values()]
        deadline = time.monotonic() + max(1.0, float(timeout))
        for thread in threads:
            left = max(0.1, deadline - time.monotonic())
            thread.join(timeout=left)

    # ---------- 对外 ----------
    def submit(self, title, config_text, host, workdir, priority=0, tenant_id="default"):
        return self.store.add_task(title, config_text, host, workdir, priority, tenant_id=tenant_id)

    def submit_many(self, items, tenant_id="default"):
        """批量入队。items=[{title, config_text, host, workdir, priority}, ...]。
        返回 (created, failed):failed 带原因,一份坏不拖累其余(部分成功)。"""
        created, failed = [], []
        for i, it in enumerate(items, 1):
            title = (it.get("title") or "").strip()
            config_text = it.get("config_text") or ""
            host = (it.get("host") or "").strip() or "http://127.0.0.1:8188"
            workdir = (it.get("workdir") or "").strip() or f"films/{title or f'task{i}'}"
            priority = int(it.get("priority") or 0)
            if not title or not config_text.strip():
                failed.append({"index": i, "title": title or f"#{i}",
                               "error": "title 和 config 都不能空"})
                continue
            task = self.store.add_task(title, config_text, host, workdir, priority, tenant_id=str(it.get("tenant_id") or tenant_id))
            created.append(task)
        return created, failed

    def cancel(self, tid):
        """取消任务。running 的让 worker 优雅终止(它自己 finish 成 canceled);
        queued 的直接置 canceled。返回更新后的 task,或 None(没有/状态不符)。"""
        task = self.store.get(tid)
        if not task:
            return None
        with self._lock:
            active = self._active.get(tid)
        if task["status"] == "running":
            if active:
                active["worker"].request_cancel()
                return self.store.get(tid)   # worker 会把它置为 canceled
            # 可能由另一实例执行，撤销租约后原 worker 会终止子进程。
            self.store.cancel(tid)
            return self.store.get(tid)
        if task["status"] == "queued":
            if self.store.cancel(tid):
                return self.store.get(tid)
        return None

    def running_tasks(self):
        with self._lock:
            return list(self._active.keys())

    def active_host_count(self):
        with self._lock:
            hosts = {a["host"] for a in self._active.values()}
        return len(hosts)

    def has_active_comfy_tasks(self):
        """判断当前是否有运行中或排队中的、需要 ComfyUI GPU 算力的任务。"""
        # 先查排队再查运行中，避免漏掉分页过程中刚被其他实例领取的任务。
        return (any(self._task_needs_comfy(t) for t in self.store.iter_queued()) or
                any(self._task_needs_comfy(t) for t in self.store.running_configs()))

    def rebind_queued_comfy_host(self, new_host):
        """新云算力就绪时，把队列中需要 ComfyUI 且原地址不可达/占位(auto)的排队任务自动切到新地址。"""
        if not new_host or not hasattr(self.store, "update_host"):
            return 0
        updated = 0
        for t in self.store.iter_queued():
            if not self._task_needs_comfy(t):
                continue
            cur_host = (t.get("host") or "").strip()
            if cur_host == new_host:
                continue
            if cur_host in ("", "auto", "local") or "trycloudflare.com" in cur_host or self._probe_free_vram(cur_host) is None:
                if self.store.update_host(t["id"], new_host):
                    updated += 1
        return updated

    # ---------- 显存感知 ----------
    def _probe_free_vram(self, host):
        """查 host 实例空闲显存(GB)。实例不可达/没显卡返回 None。30s 缓存,
        调度循环 1.5s 轮询,别每次都打一次 HTTP。"""
        now = time.time()
        cached = self._vram_cache.get(host)
        if cached and now - cached[1] < 30:
            return cached[0]
        free = None
        try:
            from filmkit.comfy import ComfyClient
            stats = ComfyClient(host, timeout=3).system_stats() or {}
            for device in stats.get("devices", []):
                total_gb = device.get("vram_total", 0) / 1024 ** 3
                if total_gb > 0:
                    free = device.get("vram_free", 0) / 1024 ** 3
                    break
        except Exception:
            free = None
        self._vram_cache[host] = (free, now)
        return free

    def _task_needs_comfy(self, task):
        return self._est_peak(task) > 0

    def _slot_key(self, task):
        """需要 ComfyUI 的按 host 互斥;纯本地 external 任务不占用 ComfyUI 槽。"""
        return task["host"].rstrip("/") if self._task_needs_comfy(task) else f"local:{task['id']}"

    def _est_peak(self, task):
        return self._estimates(task)[0]

    def _estimates(self, task):
        """缓存配置对应的显存峰值和可能的量化降档峰值，不缓存原文。"""
        import yaml
        raw = task.get("config_text")
        if not isinstance(raw, str):
            return _budget.LTX_PEAK_DEFAULT, None
        key = hashlib.sha256(raw.encode()).digest()
        with self._lock:
            if key in self._peak_cache:
                self._peak_cache.move_to_end(key)
                return self._peak_cache[key]
        fallback = None
        try:
            cfg = yaml.safe_load(raw) or {}
            peak = _budget.queued_peak_gb(cfg)
            if peak == _budget.H3_BF16_PEAK_GB:
                fallback = max(_budget.H3_PEAK_GB, _budget.UPSCALE_PEAK_GB if cfg.get("upscale") else 0)
        except Exception:
            peak = _budget.LTX_PEAK_DEFAULT   # 保留不完整配置原有的保守预算
        with self._lock:
            self._peak_cache[key] = (peak, fallback)
            if len(self._peak_cache) > 4096:
                self._peak_cache.popitem(last=False)
        return peak, fallback

    def _only_quantized_h3(self, host):
        """沿用渲染器的模型选择顺序。无法确认量化回退时，不低估 BF16 预算。"""
        from filmkit import graphs
        from filmkit.comfy import ComfyClient, ComfyError
        now = time.monotonic()
        cached = self._quantized_cache.get(host)
        if cached and now - cached[1] < 30:
            return cached[0]
        try:
            options = ComfyClient(host, timeout=3).combo_options("UNETLoader", "unet_name")
            chosen, _ = graphs.resolve_model("diffusion", None, options)
            quantized = any(tag in chosen.lower() for tag in ("int8", "fp8")) and not any(
                "ref2va" in name.lower() and "bf16" in name.lower() for name in options
            )
        except (ComfyError, graphs.ModelMissing, OSError, TypeError, ValueError):
            quantized = False
        if len(self._quantized_cache) >= 128:
            self._quantized_cache.pop(next(iter(self._quantized_cache)))
        self._quantized_cache[host] = (quantized, now)
        return quantized

    def _vram_ok(self, task):
        """显存门:纯 external 任务免探显存直接放行;其余探空闲显存,不够暂缓。"""
        if not self.vram_check:
            return True
        peak, fallback = self._estimates(task)
        if not peak:
            return True
        free = self._probe_free_vram(task["host"])
        if free is None:
            return False
        available = free - self.vram_margin_gb
        return available >= peak or (
            fallback is not None and available >= fallback and self._only_quantized_h3(task["host"])
        )

    # ---------- 调度循环 ----------
    def _loop(self):
        next_recovery = 0
        while not self._stop.is_set():
            try:
                if time.monotonic() >= next_recovery:
                    self.store.recover()
                    next_recovery = time.monotonic() + 15
                self._dispatch_once()
            except Exception as e:   # 循环不能因一次异常死掉
                self.log(f"  ! 调度异常(已忽略,继续): {e}")
            self._stop.wait(1.5)

    def _dispatch_once(self):
        with self._lock:
            n_active = len(self._active)
            busy_slots = {a["slot"] for a in self._active.values()}
        if n_active >= self.workers:
            return
        for task in self.store.iter_queued():
            if self._stop.is_set() or n_active >= self.workers:
                break
            slot = self._slot_key(task)
            if slot in busy_slots:
                continue        # 同 ComfyUI 实例已有任务在跑,跳过
            if not self._vram_ok(task):
                continue        # 显存不够(或实例不可达),暂缓,下一轮再试
            if self._stop.is_set() or not self.store.claim(
                task["id"], root=self.root, slot=slot, expected_host=task["host"]
            ):
                continue        # 被别处抢了
            lp = self.store.log_file(task["id"], str(self.root / SERVE_BASE / "logs"))
            self.store.set_log_path(task["id"], lp)
            self._spawn(task["id"], lp, slot)
            busy_slots.add(slot)
            n_active += 1

    def _spawn(self, tid, log_path, slot=None):
        task = self.store.get(tid)
        worker = Worker(task, self.root, self._broadcast, python=self.python)
        attempt = task["attempts"]
        worker.renew_lease = lambda: self.store.renew(tid, attempt)
        worker.on_pid = lambda pid: self.store.set_running_pid(tid, pid)
        worker.stop_event = self._stop
        self.store.set_running_pid(tid, None)

        def execute():
            try:
                result = worker.run()
            except NonRetryableTaskError as e:
                result = {"status": "failed", "exit_code": -1, "final_output": None,
                          "error": str(e), "retryable": False}
            except Exception as e:
                result = {"status": "failed", "exit_code": -1, "final_output": None,
                          "error": f"worker 崩溃: {e}"}
            if result["status"] == "failed" and self._stop.is_set():
                self.store.requeue(tid, error="演播台停止，等待续跑", attempt=attempt)
                return
            if result["status"] == "failed" and result.get("retryable", True):
                attempts = (self.store.get(tid) or {}).get("attempts", 1) or 1
                if attempts < self.max_attempts:
                    # 瞬态故障(0xC0000005 拼接崩 / 缺 moov / 服务抖动)重跑即愈,自动再派一次
                    if not self.store.requeue(tid, error=result.get("error"), attempt=attempt):
                        return
                    self.log(f"  task {tid[:8]} 第 {attempts} 次失败,自动重试 "
                             f"({attempts}/{self.max_attempts})…")
                    return
            if not self.store.finish(tid, result["status"], result["exit_code"],
                                     result["final_output"], result["error"], attempt=attempt):
                return
            self.log(f"  task {tid[:8]} -> {result['status']}"
                     + (f" | {result['final_output']}" if result.get("final_output") else ""))

        def run():
            try:
                execute()
            finally:
                with self._lock:
                    current = self._active.get(tid)
                    if current and current["worker"] is worker:
                        self._active.pop(tid)

        thread = threading.Thread(target=run, daemon=True)
        with self._lock:
            self._active[tid] = {"worker": worker, "thread": thread,
                                 "host": task["host"], "slot": slot or task["host"]}
        thread.start()

    def _broadcast(self, task_id, text):
        """worker 的日志行 -> 给 server 的回调(转 SSE)。"""
        if getattr(self, "_sse", None):
            try:
                self._sse(task_id, text)
            except Exception:
                pass
