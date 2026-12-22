"""渲染脚本共用的 Colab GPU 会话：原来 4 个剧集脚本各复制一份「连浏览器 Colab、等人手动切 GPU、跑单元格」。

优先用官方 Colab 命令行（google-colab-cli）：直接按顺序申请 A100/H100/G4，显存不够就换下一个，全程不用浏览器；
没装或没授权时回落到原来的浏览器 colab-mcp 方式（仍需在 Chrome 里切 GPU）。
用法和原来的脚本内函数一致：

    sess = open_gpu_session(log=print)
    try:
        env = sess.wait_for_gpu(env_code, min_vram_gb=38)
        info = sess.run_cell(1, setup_code, "FILMKIT_SETUP:", 1500)
    finally:
        sess.close()

命令行会话名记在 ~/.filmkit/colab_cli_session，停机时 colab_release.release_colab 会用 `colab stop` 释放并核实。
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable

from filmkit.serve import compute
from filmkit.serve.colab_cli import ColabCli

SESSION_MARKER = Path(os.environ.get("FILMKIT_COLAB_SESSION_FILE") or (Path.home() / ".filmkit" / "colab_cli_session"))
BIG_GPU_ORDER = "G4,A100,H100"
DEFAULT_KEEPALIVE_INTERVAL_SEC = 180.0
KEEPALIVE_DIR = Path.home() / ".filmkit"


def _keepalive_dir() -> Path:
    env = (os.environ.get("FILMKIT_KEEPALIVE_DIR") or "").strip()
    return Path(env) if env else KEEPALIVE_DIR


def _record(name: str) -> None:
    SESSION_MARKER.parent.mkdir(parents=True, exist_ok=True)
    SESSION_MARKER.write_text(name, encoding="utf-8")


def release_recorded_cli_session(*, log: Callable[[str], None] = print) -> bool:
    """停掉记录在案的命令行会话并核实；没有记录或没装命令行返回 False（交给控制通道）。"""
    if not SESSION_MARKER.is_file():
        return False
    name = SESSION_MARKER.read_text(encoding="utf-8").strip()
    cli = ColabCli(log=log)
    if not name or not cli.installed:
        return False
    if cli.stop(name, verify_sec=90):
        SESSION_MARKER.unlink(missing_ok=True)
        return True
    log(f"[colab] !!! colab stop 后会话 {name} 仍在，可能仍在计费")
    return False


class GpuSession:
    def __init__(self, *, log: Callable[[str], None] = print, gpu_order: str = "", session: str = "",
                 prefer: str = "") -> None:
        self.log = log
        self.gpu_order = gpu_order or os.environ.get("FILMKIT_COLAB_GPUS") or BIG_GPU_ORDER
        self.session = session or os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-render"
        prefer = (prefer or os.environ.get("FILMKIT_COLAB_PROVIDER") or "auto").strip()
        self.cli = ColabCli(log=log)
        self.mode = "mcp"
        if prefer in ("auto", "colab_cli") and self.cli.installed and self.cli.authorized():
            self.mode = "cli"
        elif prefer == "colab_cli":
            raise RuntimeError("Colab 命令行工具未安装或未授权：在 Mac 上双击 ~/.filmkit/colab_login.command 授权一次")
        self._mcp: Any = None
        self._cells: list[dict[str, Any]] = []
        self._cli_started = False
        if self.mode == "mcp":
            self.log("[colab] 命令行工具不可用，改用浏览器 colab-mcp（需在 Chrome 里把运行时切到大显存 GPU）")
            self._mcp = compute.McpStdioClient(compute.resolve_colab_mcp_cmd(""), on_log=log)
            self._mcp.start(timeout=25.0)
            conn = compute._extract_mcp_text(self._mcp.call_tool("open_colab_browser_connection", {}, timeout=120.0))
            if "true" not in conn.lower():
                self._mcp.close()
                raise RuntimeError(f"Colab browser connect failed: {conn}")
            self._refresh_cells()

    # ---------- 浏览器 MCP ----------
    def _refresh_cells(self) -> None:
        res = self._mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0)
        self._cells = json.loads(compute._extract_mcp_text(res)).get("cells") or []

    def _mcp_run(self, idx: int, code: str, marker: str, timeout: float) -> dict[str, Any]:
        mcp = self._mcp
        if idx < len(self._cells) and self._cells[idx].get("cell_type") == "code" and self._cells[idx].get("id"):
            cid = self._cells[idx]["id"]
            mcp.call_tool("update_cell", {"cellId": cid, "content": code}, timeout=20.0)
        else:
            res = mcp.call_tool("add_code_cell", {"cellIndex": idx, "language": "python", "code": code}, timeout=20.0)
            cid = json.loads(compute._extract_mcp_text(res))["newCellId"]
            self._cells.append({"id": cid, "cell_type": "code"})
        r = mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=timeout)
        out, err = compute._extract_cell_stdout(r)
        if err:
            raise RuntimeError(f"Colab cell error: {err}\n{out[-600:]}")
        parsed = compute._parse_marker_json(out, marker)
        if parsed is None:
            raise RuntimeError(f"Marker {marker} missing.\nSTDOUT:\n{out[-800:]}\nRAW:\n{compute._extract_mcp_text(r)[-800:]}")
        return parsed

    # ---------- 公共接口 ----------
    def _cli_exec_short(self, code: str, *, retries: int = 3, timeout: float = 90.0) -> str:
        last_exc: Exception | None = None
        for attempt in range(retries):
            try:
                return self.cli.exec_code(self.session, code, idle_timeout=timeout, overall_timeout=timeout + 30)
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < retries:
                    time.sleep(3.0 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    def _cli_run_detached(self, idx: int, code: str, marker: str, timeout: float) -> dict[str, Any]:
        """将长耗时单元格放到 Colab 后台独立进程执行，用短连接轮询日志与完成标记，彻底免疫 WebSocket 断连。"""
        run_id = f"{idx}_{int(time.time())}"
        b64 = base64.b64encode(code.encode("utf-8")).decode("ascii")
        base_path = f"/tmp/filmkit_bg_{run_id}"
        log_path = f"{base_path}.log"
        done_path = f"{base_path}.done"
        launch_py = (
            "import base64, json, subprocess, sys\n"
            "from pathlib import Path\n"
            f"script = Path({base_path + '.py'!r})\n"
            f"runner = Path({base_path + '_run.py'!r})\n"
            f"log_p = Path({log_path!r})\n"
            f"done_p = Path({done_path!r})\n"
            f"script.write_bytes(base64.b64decode({b64!r}))\n"
            "runner.write_text(\n"
            "    'import json, subprocess, sys\\n'\n"
            "    'from pathlib import Path\\n'\n"
            "    f'with open({str(log_p)!r}, \"wb\") as f:\\n'\n"
            "    f'    p = subprocess.run([sys.executable, \"-u\", {str(script)!r}], stdout=f, stderr=subprocess.STDOUT)\\n'\n"
            "    f'Path({str(done_p)!r}).write_text(json.dumps({{\"rc\": p.returncode}}), encoding=\"utf-8\")\\n',\n"
            "    encoding='utf-8',\n"
            ")\n"
            "p = subprocess.Popen([sys.executable, '-u', str(runner)], start_new_session=True, "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
            "print('FILMKIT_BG_START:' + json.dumps({'pid': p.pid}), flush=True)\n"
        )
        start_out = self._cli_exec_short(launch_py, retries=3, timeout=90.0)
        start_info = compute._parse_marker_json(start_out, "FILMKIT_BG_START:")
        if not start_info or not start_info.get("pid"):
            raise RuntimeError(f"Detached cell {idx} failed to start.\nSTDOUT:\n{start_out[-600:]}")
        pid = int(start_info["pid"])
        self.log(f"[colab] 后台任务 cell#{idx} 已启动（pid={pid}，短连接轮询防断线）")

        deadline = time.time() + timeout
        offset = 0
        collected: list[str] = []
        consec_err = 0
        while True:
            if time.time() > deadline:
                raise RuntimeError(f"Detached cell {idx} timed out after {timeout:.0f}s.\nTAIL:\n{''.join(collected)[-1000:]}")
            poll_py = (
                "import json, os\n"
                "from pathlib import Path\n"
                f"lp = Path({log_path!r})\n"
                f"dp = Path({done_path!r})\n"
                f"off = {offset}\n"
                "chunk = ''\n"
                "new_off = off\n"
                "if lp.is_file():\n"
                "    size = lp.stat().st_size\n"
                "    if size > off:\n"
                "        with open(lp, 'rb') as f:\n"
                "            f.seek(off)\n"
                "            raw = f.read(65536)\n"
                "        new_off = off + len(raw)\n"
                "        chunk = raw.decode('utf-8', errors='replace')\n"
                "done = None\n"
                "if dp.is_file():\n"
                "    try:\n"
                "        done = json.loads(dp.read_text(encoding='utf-8'))\n"
                "    except Exception:\n"
                "        done = None\n"
                "alive = True\n"
                "try:\n"
                f"    os.kill({pid}, 0)\n"
                "except OSError:\n"
                "    alive = False\n"
                "print('FILMKIT_BG_POLL:' + json.dumps({'offset': new_off, 'chunk': chunk, 'done': done, 'alive': alive}, ensure_ascii=False), flush=True)\n"
            )
            try:
                poll_out = self.cli.exec_code(self.session, poll_py, idle_timeout=45.0, overall_timeout=75.0)
                info = compute._parse_marker_json(poll_out, "FILMKIT_BG_POLL:")
                if info is None:
                    raise RuntimeError(f"Missing FILMKIT_BG_POLL marker: {poll_out[-300:]}")
                consec_err = 0
            except Exception as exc:
                consec_err += 1
                self.log(f"[colab] cell#{idx} 轮询网络波动（{consec_err}/12），后台任务不受影响，5s 后重试：{str(exc)[:140]}")
                if consec_err >= 12:
                    raise
                time.sleep(5.0)
                continue

            offset = int(info.get("offset") or offset)
            chunk = str(info.get("chunk") or "")
            if chunk:
                collected.append(chunk)
                for line in chunk.splitlines():
                    s = line.strip()
                    if s and not s.startswith(marker):
                        self.log(f"[colab:bg] {s[:200]}")

            done = info.get("done")
            if isinstance(done, dict):
                # 若日志单次超过 64KB，先读尽余下内容再解析标记
                if len(chunk) >= 65536:
                    continue
                full_out = "".join(collected)
                rc = int(done.get("rc", 1))
                if rc != 0:
                    raise RuntimeError(f"Colab detached cell {idx} failed (rc={rc}):\n{full_out[-1500:]}")
                parsed = compute._parse_marker_json(full_out, marker)
                if parsed is None:
                    raise RuntimeError(f"Marker {marker} missing.\nSTDOUT:\n{full_out[-1000:]}")
                return parsed

            if not info.get("alive") and not chunk:
                # 进程已结束但 .done 未落盘，再等一轮确认
                time.sleep(2.0)
                continue
            time.sleep(10.0)

    def run_cell(self, idx: int, code: str, marker: str, timeout: float, *, detach: bool = False) -> dict[str, Any]:
        if self.mode == "mcp":
            return self._mcp_run(idx, code, marker, timeout)
        if detach:
            return self._cli_run_detached(idx, code, marker, timeout)
        idle = 0 if timeout > 600 else max(60.0, timeout)
        out = self.cli.exec_code(self.session, code, idle_timeout=idle, overall_timeout=timeout + 120)
        parsed = compute._parse_marker_json(out, marker)
        if parsed is None:
            raise RuntimeError(f"Marker {marker} missing.\nSTDOUT:\n{out[-800:]}")
        return parsed

    def wait_for_gpu(self, env_code: str, *, min_vram_gb: float = 0.0, max_wait_sec: float = 900.0) -> dict[str, Any]:
        """拿到显存不小于 min_vram_gb 的 GPU 后返回环境信息。"""
        if self.mode == "cli":
            return self._cli_acquire(env_code, min_vram_gb)
        cur = self._mcp_run(0, env_code, "FILMKIT_ENV:", 180.0)
        self.log(f"[colab] ENV: {cur}")
        deadline = time.time() + max_wait_sec
        while not (cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= min_vram_gb):
            if time.time() > deadline:
                raise RuntimeError(f"AWAITING_GPU_TIMEOUT: 请在 Colab 切换为 >= {min_vram_gb:.0f}GB GPU 后重试。")
            self.log(f"[colab] AWAITING_GPU: 当前 {cur.get('gpu') or 'CPU'}（{cur.get('vram_total_gb') or 0}GB），"
                     f"请在 Chrome 把运行时切到 >= {min_vram_gb:.0f}GB 的 GPU，每 5 秒自动接管…")
            time.sleep(5.0)
            try:
                self._refresh_cells()
                cur = self._mcp_run(0, env_code, "FILMKIT_ENV:", 90.0)
            except Exception as exc:
                self.log(f"[colab] WAIT_GPU_RETRY: {exc}")
                cur = {"has_gpu": False, "vram_total_gb": 0.0}
        self.log(f"[colab] GPU_DETECTED: {cur}")
        return cur

    def _cli_acquire(self, env_code: str, min_vram_gb: float) -> dict[str, Any]:
        try:
            attached_or_exists = self.cli.session_exists(self.session)
            if not attached_or_exists and hasattr(self.cli, "attach_existing_assignment"):
                attached = self.cli.attach_existing_assignment(self.session, preferred_gpus=self.gpu_order)
                attached_or_exists = bool(attached)
            if attached_or_exists:
                env = self.run_cell(0, env_code, "FILMKIT_ENV:", 180.0)
                if env.get("has_gpu") and float(env.get("vram_total_gb") or 0) >= min_vram_gb:
                    self.log(f"[colab] 复用已开着的会话 {self.session}: {env.get('gpu')}")
                    _record(self.session)
                    return env
                self.cli.stop(self.session, verify_sec=60)
        except Exception as e:
            self.log(f"[colab] 检查已有会话失败，重新申请：{e}")
        errors: list[str] = []
        for gpu in [g.strip().upper() for g in self.gpu_order.split(",") if g.strip()]:
            try:
                self.cli.new(self.session, gpu, high_mem=True)
            except Exception as e:
                errors.append(str(e)[-200:])
                continue
            _record(self.session)
            env = self.run_cell(0, env_code, "FILMKIT_ENV:", 180.0)
            vram = float(env.get("vram_total_gb") or 0.0)
            if env.get("has_gpu") and vram >= min_vram_gb:
                self.log(f"[colab] GPU_DETECTED: {env}")
                return env
            self.log(f"[colab] {gpu} 只有 {vram}GB 显存（要 >= {min_vram_gb:.0f}GB），释放后换下一个")
            self.cli.stop(self.session, verify_sec=60)
        SESSION_MARKER.unlink(missing_ok=True)
        raise RuntimeError(f"没有申请到 >= {min_vram_gb:.0f}GB 显存的 GPU（顺序 {self.gpu_order}）：" + "；".join(errors))

    @property
    def cli_session_name(self) -> str:
        return self.session if self.mode == "cli" else ""

    @property
    def cli_endpoint(self) -> str:
        return self.cli.get_session_endpoint(self.session) if self.mode == "cli" else ""

    def start_keepalive(self, *, interval_sec: float | None = None, ping_timeout: float = 45.0) -> "ColabKeepalive":
        """启动后台 Colab 内核保活线程（仅 CLI 模式有效），防止长时间通过隧道跑 ComfyUI 时触发 90 分钟闲置回收。"""
        ka = keepalive(
            self.cli_session_name,
            interval_sec=interval_sec,
            log=self.log,
            cli=self.cli,
            ping_timeout=ping_timeout,
        )
        ka.start()
        return ka

    def close(self) -> None:
        """只断开本地连接；机器继续跑守护进程，停机走 shutdown_colab / release_colab。"""
        if self._mcp is not None:
            self._mcp.close()
            self._mcp = None


class ColabKeepalive:
    """后台定期向 Colab 会话内核发送保活心跳（续期 1 小时 proxy token + 重置 90 分钟闲置计时）。

    支持上下文管理器，退出时立即唤醒并停止线程，确保在 release_colab 停机前彻底结束，绝不干扰释放停表。
    """

    def __init__(
        self,
        session: str,
        *,
        interval_sec: float | None = None,
        log: Callable[[str], None] = print,
        cli: ColabCli | None = None,
        ping_timeout: float = 45.0,
    ) -> None:
        self.session = (session or "").strip()
        if interval_sec is None:
            raw_env = (os.environ.get("FILMKIT_COLAB_KEEPALIVE_SEC") or "").strip()
            try:
                interval_sec = float(raw_env) if raw_env else DEFAULT_KEEPALIVE_INTERVAL_SEC
            except ValueError:
                interval_sec = DEFAULT_KEEPALIVE_INTERVAL_SEC
        self.interval_sec = max(0.05, float(interval_sec))
        self.ping_timeout = max(5.0, float(ping_timeout))
        self.log = log
        self.cli = cli or ColabCli(log=log)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.ok_count = 0
        self.fail_count = 0
        self.consec_fail = 0
        self.last_ok_at = 0.0

    def start(self) -> "ColabKeepalive":
        if not self.session or not self.cli.installed:
            return self
        if self._thread and self._thread.is_alive():
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"colab-ka-{self.session}")
        self._thread.start()
        self.log(f"[colab] 保活心跳已启动（会话 {self.session}，每 {self.interval_sec:.0f}s 续期 proxy token 并唤醒内核）")
        return self

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_sec):
            ok = False
            try:
                ok = self.cli.keepalive(self.session, timeout=self.ping_timeout)
            except Exception as exc:
                self.log(f"[colab] 保活心跳异常（会话 {self.session}）：{str(exc)[-160:]}")
            if self._stop.is_set():
                break
            if ok:
                self.ok_count += 1
                self.consec_fail = 0
                self.last_ok_at = time.time()
                self.log(f"[colab] 保活心跳正常 (#{self.ok_count}，会话 {self.session})")
            else:
                self.fail_count += 1
                self.consec_fail += 1
                self.log(f"[colab] 保活心跳失败（连续 {self.consec_fail} 次，会话 {self.session}）")

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)
        self._thread = None

    def __enter__(self) -> "ColabKeepalive":
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


def keepalive(
    session: str,
    *,
    interval_sec: float | None = None,
    log: Callable[[str], None] = print,
    cli: ColabCli | None = None,
    ping_timeout: float = 45.0,
) -> ColabKeepalive:
    return ColabKeepalive(session, interval_sec=interval_sec, log=log, cli=cli, ping_timeout=ping_timeout)


def _keepalive_state_path(session: str) -> Path:
    safe = "".join(ch if (ch.isalnum() or ch in "-_") else "_" for ch in (session or "default").strip()) or "default"
    return _keepalive_dir() / f"keepalive_{safe}.json"


def stop_detached_keepalive(session: str = "", *, log: Callable[[str], None] = print) -> int:
    """停止指定（或全部）脱离主进程的 Colab 持久保活守护进程，供 release_colab 停机前清理。"""
    import signal

    ka_dir = _keepalive_dir()
    ka_dir.mkdir(parents=True, exist_ok=True)
    targets = [_keepalive_state_path(session)] if (session or "").strip() else list(ka_dir.glob("keepalive_*.json"))
    stopped = 0
    for p in targets:
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            pid = int(data.get("pid") or 0)
            if pid > 1:
                try:
                    os.kill(pid, signal.SIGTERM)
                    stopped += 1
                    log(f"[colab] 已停止后台持久保活守护进程 (session={data.get('session')}, pid={pid})")
                except ProcessLookupError:
                    pass
                except Exception:
                    pass
        except Exception:
            pass
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return stopped


_TUNNEL_HEAL_CODE = r'''
import json, re, shutil, socket, subprocess, time
from pathlib import Path

def _port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1.5):
            return True
    except Exception:
        return False

def _start_tunnel(port, log_file):
    lp = Path(log_file)
    if not shutil.which("cloudflared"):
        subprocess.run(
            "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
            shell=True, check=True,
        )
    last_log = ""
    for attempt, proto in enumerate(("http2", "auto", "http2"), 1):
        cmd = ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"]
        if proto != "auto":
            cmd.extend(["--protocol", proto])
        fh = open(lp, "w")
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(40):
            txt = lp.read_text(errors="ignore")
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", txt)
            if m:
                time.sleep(1.2)
                if proc.poll() is None:
                    return m.group(0)
            if proc.poll() is not None:
                break
            time.sleep(1)
        last_log = lp.read_text(errors="ignore")[-400:]
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        fh.close()
        time.sleep(2 * attempt)
    raise RuntimeError(f"tunnel port {port} failed: {last_log}")

subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1.0)
res = {"comfy_url": "", "comfy_url_2": "", "control_url": "", "tts_url": ""}
if _port_open(8188):
    res["comfy_url"] = _start_tunnel(8188, "/tmp/cloudflared_comfy.log")
if _port_open(8189):
    res["comfy_url_2"] = _start_tunnel(8189, "/tmp/cloudflared_comfy2.log")
if _port_open(8199):
    res["control_url"] = _start_tunnel(8199, "/tmp/cloudflared_ctrl.log")
if _port_open(8766):
    res["tts_url"] = _start_tunnel(8766, "/tmp/cloudflared_tts.log")
print("FILMKIT_TUNNELS:" + json.dumps(res), flush=True)
'''


def restart_tunnels_on_session(
    session: str,
    *,
    session_file: str | Path | None = None,
    cli: ColabCli | None = None,
    timeout: float = 120.0,
    log: Callable[[str], None] = print,
) -> dict[str, Any] | None:
    """仅重建云端 cloudflared 隧道，不重启 ComfyUI、不卸显存、不中断进行中任务。

    当免费 trycloudflare.com 隧道过期或持续 530 而 Colab GPU 仍存活时调用。
    成功返回 {comfy_url, comfy_worker_urls, control_url, tts_url} 并同步更新 session_file；
    若 Colab 会话本身已失联或 8188 未监听，返回 None。
    """
    sess = (session or "").strip()
    if not sess:
        return None
    runner = cli or ColabCli(log=log)
    try:
        out = runner.exec_code(sess, _TUNNEL_HEAL_CODE, idle_timeout=timeout, overall_timeout=timeout + 30.0)
    except Exception as exc:
        log(f"[colab] 隧道重建失败（会话 {sess} 可能已离线）: {str(exc)[-200:]}")
        return None
    parsed: dict[str, Any] | None = None
    for line in reversed((out or "").splitlines()):
        if "FILMKIT_TUNNELS:" in line:
            try:
                parsed = json.loads(line.split("FILMKIT_TUNNELS:", 1)[1].strip())
                break
            except Exception:
                continue
    if not parsed or not parsed.get("comfy_url"):
        log(f"[colab] 隧道重建未获得有效 comfy_url（ComfyUI 8188 未监听）: {parsed}")
        return None
    workers = [u for u in (parsed.get("comfy_url"), parsed.get("comfy_url_2")) if u]
    result = {
        "comfy_url": str(parsed["comfy_url"]).rstrip("/"),
        "comfy_worker_urls": [str(u).rstrip("/") for u in workers],
        "control_url": str(parsed.get("control_url") or "").rstrip("/"),
        "tts_url": str(parsed.get("tts_url") or "").rstrip("/"),
    }
    if session_file:
        sf = Path(session_file)
        try:
            cur = json.loads(sf.read_text(encoding="utf-8")) if sf.is_file() else {}
            cur.update(result)
            tmp = sf.with_suffix(sf.suffix + ".tmp")
            tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, sf)
        except Exception as exc:
            log(f"[colab] 回写会话文件 {sf} 失败: {exc}")
    log(f"[colab] 隧道已原地重建自愈 -> comfy={result['comfy_url']} (共 {len(workers)} 路)")
    return result


def start_detached_keepalive(
    session: str,
    *,
    interval_sec: float = DEFAULT_KEEPALIVE_INTERVAL_SEC,
    max_hours: float = 12.0,
    session_file: str | Path | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """启动脱离当前脚本生命周期的独立后台持久保活进程（用于 FILMKIT_KEEP_GPU=1 保卡场景）。

    脚本退出后持续按 interval_sec 发送内核 + 极轻 GPU 脉冲心跳，彻底杜绝看图等待期间被 Colab 闲置回收；
    默认最长保活 12 小时（传 max_hours=0 表示不设上限，仅在显式停表或连续 3 次会话失联时退出）；
    传入 session_file 时同步巡检 comfy_url 隧道健康，隧道连续 2 次失联而 GPU 仍活时自动重建隧道并回写新地址。
    """
    import subprocess
    import sys

    sess = (session or "").strip()
    if not sess:
        return {"started": False, "reason": "empty_session"}
    stop_detached_keepalive(sess, log=lambda _m: None)
    _keepalive_dir().mkdir(parents=True, exist_ok=True)
    state_p = _keepalive_state_path(sess)
    log_p = state_p.with_suffix(".log")
    repo_root = str(Path(__file__).resolve().parents[1])
    iv = max(30.0, float(interval_sec or DEFAULT_KEEPALIVE_INTERVAL_SEC))
    max_h = float(max_hours) if max_hours is not None else 12.0
    max_sec = 0.0 if max_h <= 0 else max(600.0, max_h * 3600.0)
    sf_str = str(Path(session_file).resolve()) if session_file else ""
    daemon_code = (
        "import json, os, sys, time, urllib.request\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {repo_root!r})\n"
        "from filmkit.serve.colab_cli import ColabCli\n"
        "from filmkit.colab_session import restart_tunnels_on_session\n"
        f"sess = {sess!r}\n"
        f"iv = {iv!r}\n"
        f"max_sec = {max_sec!r}\n"
        "deadline = (time.time() + max_sec) if max_sec > 0 else 0.0\n"
        f"state_p = Path({str(state_p)!r})\n"
        f"sf_path = Path({sf_str!r}) if {bool(sf_str)!r} else None\n"
        "cli = ColabCli(log=lambda m: print(time.strftime('%H:%M:%S'), m, flush=True))\n"
        "print(f'{time.strftime(\"%H:%M:%S\")} [daemon-ka] started session={sess} interval={iv:.0f}s max_h={max_sec/3600:.1f}', flush=True)\n"
        "consec_fail = 0\n"
        "tunnel_miss = 0\n"
        "ok_cnt = 0\n"
        "while (deadline <= 0) or (time.time() < deadline):\n"
        "    ok = cli.keepalive(sess, timeout=45.0, gpu_touch=True)\n"
        "    if ok:\n"
        "        ok_cnt += 1\n"
        "        consec_fail = 0\n"
        "        print(f'{time.strftime(\"%H:%M:%S\")} [daemon-ka] ok #{ok_cnt} session={sess}', flush=True)\n"
        "        if sf_path and sf_path.is_file():\n"
        "            try:\n"
        "                cu = str(json.loads(sf_path.read_text(encoding='utf-8')).get('comfy_url') or '').rstrip('/')\n"
        "                if cu:\n"
        "                    with urllib.request.urlopen(cu + '/system_stats', timeout=8) as _r:\n"
        "                        _ = _r.read(64)\n"
        "                    tunnel_miss = 0\n"
        "            except Exception:\n"
        "                tunnel_miss += 1\n"
        "                print(f'{time.strftime(\"%H:%M:%S\")} [daemon-ka] tunnel miss #{tunnel_miss}', flush=True)\n"
        "                if tunnel_miss >= 2:\n"
        "                    healed = restart_tunnels_on_session(sess, session_file=sf_path, cli=cli, log=lambda m: print(time.strftime('%H:%M:%S'), m, flush=True))\n"
        "                    if healed:\n"
        "                        tunnel_miss = 0\n"
        "    else:\n"
        "        consec_fail += 1\n"
        "        print(f'{time.strftime(\"%H:%M:%S\")} [daemon-ka] fail #{consec_fail} session={sess}', flush=True)\n"
        "        if consec_fail >= 3:\n"
        "            print(f'{time.strftime(\"%H:%M:%S\")} [daemon-ka] 3 consecutive failures, exiting', flush=True)\n"
        "            break\n"
        "    time.sleep(iv)\n"
        "state_p.unlink(missing_ok=True)\n"
    )
    lf = open(log_p, "a", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            [sys.executable, "-u", "-c", daemon_code],
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
    finally:
        lf.close()
    meta = {
        "started": True,
        "session": sess,
        "pid": proc.pid,
        "interval_sec": iv,
        "max_hours": max_h,
        "session_file": sf_str,
        "log_path": str(log_p),
        "started_at": time.time(),
    }
    state_p.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    lim_txt = "不限时长" if max_h <= 0 else f"上限 {max_h:g}h"
    log(f"[colab] 已启动独立后台持久保活守护（session={sess}, pid={proc.pid}, 每 {iv:.0f}s 续期 + 隧道自愈, {lim_txt}）")
    return meta


def open_gpu_session(**kw: Any) -> GpuSession:
    return GpuSession(**kw)
