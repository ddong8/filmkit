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

import json
import os
import time
from pathlib import Path
from typing import Any, Callable

from filmkit.serve import compute
from filmkit.serve.colab_cli import ColabCli

SESSION_MARKER = Path(os.environ.get("FILMKIT_COLAB_SESSION_FILE") or (Path.home() / ".filmkit" / "colab_cli_session"))
BIG_GPU_ORDER = "G4,A100,H100"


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
    def run_cell(self, idx: int, code: str, marker: str, timeout: float) -> dict[str, Any]:
        if self.mode == "mcp":
            return self._mcp_run(idx, code, marker, timeout)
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

    def close(self) -> None:
        """只断开本地连接；机器继续跑守护进程，停机走 shutdown_colab / release_colab。"""
        if self._mcp is not None:
            self._mcp.close()
            self._mcp = None


def open_gpu_session(**kw: Any) -> GpuSession:
    return GpuSession(**kw)
