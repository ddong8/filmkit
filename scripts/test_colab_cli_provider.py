#!/usr/bin/env python3
"""官方 Colab 命令行工具算力托管回归（用假 colab 程序模拟，不花计算单元）：
1) auto 模式优先用命令行：A100 没容量自动换 L4，装好 ComfyUI、拿到隧道地址、回填 comfy_host
2) 关闭时 colab stop 后在会话列表里核实已释放，才说「停止计费」
3) 释放核实不了：如实报「可能仍在计费」，不假装成功
4) 启动到一半失败：已分到的机器自动释放
5) 服务在启动中途重启：遗留会话在恢复时被释放
6) 未授权时 auto 回落到 colab-mcp，colab_cli 模式直接报授权指引
7) 渲染脚本共用的 GpuSession：显存不够自动换下一个 GPU；release_colab 用 colab stop 释放并核实
"""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import stat
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("FILMKIT_KEEPALIVE_DIR", str(Path(tempfile.gettempdir()) / f"filmkit_test_ka_cli_{os.getpid()}"))

from filmkit.serve.compute import ColabComputeManager
from filmkit.serve.studio_store import StudioStore

FAKE_COLAB = r'''#!/usr/bin/env python3
import json, os, sys
state_path = os.environ["FAKE_COLAB_STATE"]
st = json.load(open(state_path)) if os.path.exists(state_path) else {"sessions": [], "calls": []}
args = sys.argv[1:]
st["calls"].append(args)
st["https_proxy"] = os.environ.get("HTTPS_PROXY", "")
mode = st.get("mode", {})
def save():
    tmp = f"{state_path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh)
    os.replace(tmp, state_path)
def opt(name):
    return args[args.index(name) + 1] if name in args else ""
cfg_path = ""
if len(args) >= 2 and args[0] == "--config":
    cfg_path = args[1]
    args = args[2:]
cmd = args[0] if args else ""
if not st.get("authorized", True):
    print("To authorize colab-cli, visit this URL in any browser:"); print("Enter the authorization code:"); save(); sys.exit(1)
if cmd == "sessions":
    print("NAME  ACCELERATOR")
    for s in st["sessions"]:
        print(f"{s}  GPU")
    save(); sys.exit(0)
if cmd == "new":
    gpu = opt("--gpu")
    if gpu in mode.get("no_capacity", []):
        print("FAILED_PRECONDITION: no capacity for " + gpu, file=sys.stderr); save(); sys.exit(2)
    st["sessions"].append(opt("-s")); st["gpu"] = gpu; save(); print("created"); sys.exit(0)
if cmd == "exec":
    code = open(opt("-f"), encoding="utf-8").read()
    if "FILMKIT_ENV:" in code:
        print("FILMKIT_ENV:" + json.dumps({"has_gpu": True, "gpu": "NVIDIA " + st.get("gpu", "L4"), "vram_total_gb": {"A100": 80.0, "H100": 80.0, "G4": 96.0}.get(st.get("gpu", "L4"), 22.5), "vram_free_gb": 22.0, "ram_gb": 53, "disk_free_gb": 180}))
    elif "FILMKIT_SETUP:" in code:
        if mode.get("setup_fail"):
            print("Traceback: pip exploded", file=sys.stderr); save(); sys.exit(1)
        print("FILMKIT_SETUP:" + json.dumps({"models": ["a", "b"], "cache_hits": 1, "gdrive_mounted": False, "elapsed_s": 3}))
    elif "FILMKIT_READY:" in code:
        print("FILMKIT_READY:" + json.dumps({"comfy_url": os.environ["FAKE_COMFY_URL"], "control_url": "", "gpu": "NVIDIA L4"}))
    elif "FILMKIT_KEEPALIVE:" in code:
        if mode.get("keepalive_fail"):
            print("RuntimeError: Connection was lost.", file=sys.stderr); save(); sys.exit(1)
        st["keepalive_hits"] = int(st.get("keepalive_hits", 0)) + 1
        print("FILMKIT_KEEPALIVE:1700000000")
    save(); sys.exit(0)
if cmd == "drivemount":
    save(); print("mounted"); sys.exit(0)
if cmd == "usage":
    act = len(st["sessions"])
    rate = 11.9 * act
    print(f"Current balance: 896.56 compute units\nUsage rate: {rate:.2f}/hr\nActive assignments: {act}")
    save(); sys.exit(0)
if cmd == "stop":
    name = opt("-s")
    if cfg_path and os.path.isfile(cfg_path):
        entry = json.load(open(cfg_path, encoding="utf-8")).get(name) or {}
        ep = entry.get("endpoint", "")
        if ep and not mode.get("stop_noop"):
            st["sessions"] = [s for s in st["sessions"] if ep not in s]
        save(); print("stopped endpoint " + ep); sys.exit(0)
    if name in mode.get("not_found", []):
        save(); print(f"[colab] Session '{name}' not found."); sys.exit(0)
    if not mode.get("stop_noop"):
        st["sessions"] = [s for s in st["sessions"] if s != name]
    save(); print("stopped"); sys.exit(0)
save(); sys.exit(0)
'''


class _FakeComfy:
    def __init__(self):
        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path.startswith("/object_info/UNETLoader"):
                    body = {"UNETLoader": {"input": {"required": {"unet_name": [["wan.safetensors"]]}}}}
                else:
                    body = {"system": {"comfyui_version": "test"}, "devices": [{"vram_total": 1, "vram_free": 1}]}
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.httpd = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
        self.httpd.daemon_threads = True
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _setup(td: Path, mode: dict, authorized: bool = True):
    fake = td / "colab"
    fake.write_text(FAKE_COLAB, encoding="utf-8")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    state = td / "colab_state.json"
    state.write_text(json.dumps({"sessions": [], "calls": [], "mode": mode, "authorized": authorized}), encoding="utf-8")
    os.environ["FAKE_COLAB_STATE"] = str(state)
    os.environ["FILMKIT_COLAB_CLI"] = str(fake)
    studio = StudioStore(td / ".filmkit_serve" / "studio.db")
    studio.update_settings({"compute_provider": "auto", "compute_gdrive_cache": True, "compute_colab_gpus": "A100,L4"})
    return studio, state


def _wait(fn, timeout=20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("等待超时")


def _logs(cm) -> str:
    return "\n".join(x["message"] if isinstance(x, dict) else str(x) for x in cm._logs)


def test_full_lifecycle_with_gpu_fallback():
    comfy = _FakeComfy()
    os.environ["FAKE_COMFY_URL"] = comfy.url
    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {"no_capacity": ["A100"]})
        cm = ColabComputeManager(td, studio)
        try:
            cm.start()
            st = _wait(lambda: (lambda s: s if s["status"] in ("ready", "error") else None)(cm.get_status()))
            assert st["status"] == "ready", (st, _logs(cm))
            assert st["provider"] == "colab_cli" and st["comfy_url"] == comfy.url, st
            assert studio.get_settings()["comfy_host"] == comfy.url
            calls = json.loads(state.read_text())["calls"]
            news = [c for c in calls if c[0] == "new"]
            assert [c[c.index("--gpu") + 1] for c in news] == ["A100", "L4"], news
            assert "--high-mem" in news[0] and "--high-mem" not in news[1]
            assert any(c[0] == "drivemount" for c in calls)
            persisted = json.loads((td / ".filmkit_serve" / "compute_state.json").read_text())
            assert persisted["cli_session"] == "filmkit"

            st2 = cm.stop()
            assert st2["status"] == "offline" and not st2["error"], st2
            assert json.loads(state.read_text())["sessions"] == []
            assert "已核实 Colab 会话 filmkit 已释放" in _logs(cm) and "云算力已释放并停止计费" in _logs(cm)
        finally:
            cm.shutdown_local()
            comfy.close()
    print("[PASS] colab cli: A100->L4 fallback, ready, verified release")


def test_unverified_release_is_reported():
    comfy = _FakeComfy()
    os.environ["FAKE_COMFY_URL"] = comfy.url
    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {"stop_noop": True})
        import filmkit.serve.colab_cli as cc

        orig_stop = cc.ColabCli.stop
        cc.ColabCli.stop = lambda self, name, endpoint="", verify_sec=60, poll_sec=5: orig_stop(self, name, endpoint=endpoint, verify_sec=1, poll_sec=0.2)
        cm = ColabComputeManager(td, studio)
        try:
            cm.start()
            _wait(lambda: cm.get_status()["status"] == "ready")
            st = cm.stop()
            assert "可能仍在计费" in st["error"], st
            assert "可能仍在计费" in _logs(cm) and "云算力已释放并停止计费" not in _logs(cm)
            assert st["cli_session"] == "filmkit"
        finally:
            cc.ColabCli.stop = orig_stop
            cm.shutdown_local()
            comfy.close()
    print("[PASS] colab cli: unverified release reported honestly")


def test_boot_failure_releases_machine():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {"setup_fail": True})
        cm = ColabComputeManager(td, studio)
        try:
            cm.start()
            st = _wait(lambda: (lambda s: s if s["status"] == "error" else None)(cm.get_status()))
            assert "pip exploded" in st["error"], st
            _wait(lambda: json.loads(state.read_text())["sessions"] == [])
            assert any(c[0] == "stop" for c in json.loads(state.read_text())["calls"])
        finally:
            cm.shutdown_local()
            for attr in ("_boot_thread", "_watchdog_thread"):
                th = getattr(cm, attr, None)
                if th is not None and th.is_alive():
                    th.join(timeout=2.0)
    print("[PASS] colab cli: boot failure releases the allocated machine")


def test_restart_mid_boot_releases_orphan():
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {})
        st = json.loads(state.read_text())
        st["sessions"] = ["filmkit"]
        state.write_text(json.dumps(st))
        (td / ".filmkit_serve" / "compute_state.json").write_text(json.dumps({"provider": "colab_cli", "cli_session": "filmkit"}))
        cm = ColabComputeManager(td, studio)
        try:
            _wait(lambda: json.loads(state.read_text())["sessions"] == [])
            assert cm.get_status()["status"] == "offline"
        finally:
            cm.shutdown_local()
            for attr in ("_boot_thread", "_watchdog_thread"):
                th = getattr(cm, attr, None)
                if th is not None and th.is_alive():
                    th.join(timeout=2.0)
    print("[PASS] colab cli: orphan session from an interrupted boot is released on restart")


def test_unauthorized_falls_back_or_explains():
    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        studio, _ = _setup(td, {}, authorized=False)
        studio.update_settings({"compute_provider": "colab_cli"})
        cm = ColabComputeManager(td, studio)
        try:
            cm.start()
            st = _wait(lambda: (lambda s: s if s["status"] == "error" else None)(cm.get_status()))
            assert "colab_login.command" in st["error"], st
        finally:
            cm.shutdown_local()
    print("[PASS] colab cli: unauthorized -> clear login instruction")


def test_render_gpu_session_and_release():
    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        _, state = _setup(td, {})
        os.environ["FILMKIT_COLAB_SESSION_FILE"] = str(td / "colab_cli_session")
        import importlib

        import filmkit.colab_session as cs
        importlib.reload(cs)
        sess = cs.open_gpu_session(log=lambda m: None, gpu_order="L4,A100", session="render-x")
        assert sess.mode == "cli"
        env = sess.wait_for_gpu("print('FILMKIT_ENV:')", min_vram_gb=38)
        assert env["vram_total_gb"] == 80.0, env
        calls = json.loads(state.read_text())["calls"]
        assert [c[c.index("--gpu") + 1] for c in calls if c[0] == "new"] == ["L4", "A100"]
        assert any(c[0] == "stop" for c in calls)  # L4 显存不够被释放
        out = sess.run_cell(1, "print('FILMKIT_SETUP:')", "FILMKIT_SETUP:", 1500)
        assert out["cache_hits"] == 1
        assert (td / "colab_cli_session").read_text() == "render-x"

        import filmkit.serve.colab_cli as cc
        orig_stop = cc.ColabCli.stop
        cc.ColabCli.stop = lambda self, name, endpoint="", verify_sec=60, poll_sec=5: orig_stop(self, name, endpoint=endpoint, verify_sec=2, poll_sec=0.2)
        try:
            from filmkit.serve.colab_release import release_colab
            assert release_colab("", "", log=lambda m: None) is True
        finally:
            cc.ColabCli.stop = orig_stop
        assert json.loads(state.read_text())["sessions"] == []
        assert not (td / "colab_cli_session").exists()
    print("[PASS] render GpuSession: VRAM-based GPU fallback and verified release via colab stop")


def test_keyring_symlink_defaults_and_cross_host_release():
    from filmkit.colab_session import BIG_GPU_ORDER
    from filmkit.serve.colab_cli import GPU_FALLBACK_DEFAULT, ColabCli
    from filmkit.serve.colab_keyring import FileKeyring, ensure_colab_config_dir
    from filmkit.serve.colab_release import release_colab
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    # 1) 默认 GPU 顺序统一为 G4,A100,H100
    assert GPU_FALLBACK_DEFAULT == "G4,A100,H100"
    assert BIG_GPU_ORDER == "G4,A100,H100"
    assert DEFAULT_SETTINGS["compute_colab_gpus"] == "G4,A100,H100"

    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        # 2) 悬空软链接自动补建目标目录（不再触发 FileExistsError）
        target = td / "pvc" / "colab-cli"
        link = td / "home_config" / "colab-cli"
        link.parent.mkdir(parents=True)
        link.symlink_to(target)
        assert link.is_symlink() and not target.exists()
        resolved = ensure_colab_config_dir(link)
        assert resolved == target and target.is_dir()

        # 3) FileKeyring 读写删 + 0600 权限
        old_dir = os.environ.get("FILMKIT_COLAB_CLI_DIR")
        os.environ["FILMKIT_COLAB_CLI_DIR"] = str(link)
        try:
            kr = FileKeyring()
            kr.set_password("google-colab-cli", "oauth_token", '{"token":"abc"}')
            assert kr.get_password("google-colab-cli", "oauth_token") == '{"token":"abc"}'
            kf = target / "keyring.json"
            assert (kf.stat().st_mode & 0o777) == 0o600
            kr.delete_password("google-colab-cli", "oauth_token")
            assert kr.get_password("google-colab-cli", "oauth_token") is None
        finally:
            if old_dir is None:
                os.environ.pop("FILMKIT_COLAB_CLI_DIR", None)
            else:
                os.environ["FILMKIT_COLAB_CLI_DIR"] = old_dir

        # 4) 跨主机停机：本地 not found 不误判成功；给了云端 endpoint 则通过 --config 精准释放并核实；FILMKIT_COLAB_PROXY 透传
        _, state = _setup(td, {"not_found": ["filmkit-render"]})
        st = json.loads(state.read_text())
        st["sessions"] = ["? | m-s-crosshost99 | G4"]
        state.write_text(json.dumps(st))
        old_px = os.environ.get("FILMKIT_COLAB_PROXY")
        os.environ["FILMKIT_COLAB_PROXY"] = "http://fleet-proxy.test:10809"
        try:
            cli = ColabCli(log=lambda m: None)
            assert cli.stop("filmkit-render", verify_sec=1, poll_sec=0.2) is False
            assert json.loads(state.read_text())["sessions"] == ["? | m-s-crosshost99 | G4"]
            ok = release_colab("", "", cli_session="filmkit-render", cli_endpoint="m-s-crosshost99", log=lambda m: None, verify_sec=2, poll_sec=0.2)
            assert ok is True
            final_st = json.loads(state.read_text())
            assert final_st["sessions"] == []
            assert final_st["https_proxy"] == "http://fleet-proxy.test:10809"
        finally:
            if old_px is None:
                os.environ.pop("FILMKIT_COLAB_PROXY", None)
            else:
                os.environ["FILMKIT_COLAB_PROXY"] = old_px
    print("[PASS] dangling symlink heal + FileKeyring 0600 + G4,A100,H100 default + cross-host endpoint stop verified")


def test_account_overview_parsers_and_session_stop():
    from filmkit.serve.colab_cli import ColabCli, parse_sessions_text, parse_usage_text

    u = parse_usage_text("Current balance: 896.56 compute units\nUsage rate: 0.00/hr\nActive assignments: 0\n")
    assert u["balance_cu"] == 896.56 and u["usage_rate_per_hr"] == 0.0 and u["active_assignments"] == 0, u

    s = parse_sessions_text(
        "[filmkit] m-s-abc123 | Hardware: G4 | Shape: High-RAM | Variant: GPU\n"
        "[?] m-s-orphan99 | Hardware: A100 | Shape: High-RAM | Variant: GPU\n"
    )
    assert len(s) == 2, s
    assert s[0]["name"] == "filmkit" and s[0]["endpoint"] == "m-s-abc123" and s[0]["hardware"] == "G4"
    assert s[1]["name"] == "" and s[1]["endpoint"] == "m-s-orphan99" and s[1]["hardware"] == "A100"
    assert parse_sessions_text("[colab] No active sessions found on server.") == []

    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {"not_found": ["orphan-alias"]})
        st = json.loads(state.read_text())
        st["sessions"] = ["[?] m-s-orphan99 | Hardware: G4 | Shape: High-RAM | Variant: GPU"]
        state.write_text(json.dumps(st))

        cli = ColabCli(log=lambda m: None)
        assert cli.session_exists("m-s-orphan99") is True
        cm = ColabComputeManager(td, studio)
        try:
            acc = cm.get_account_overview(force=True)
            assert acc["cli_authorized"] is True and acc["balance_cu"] == 896.56 and acc["active_assignments"] == 1, acc
            assert len(acc["sessions"]) == 1 and acc["sessions"][0]["endpoint"] == "m-s-orphan99"

            res = cm.stop_cloud_session(name="orphan-alias", endpoint="m-s-orphan99")
            assert res["ok"] is True and res["account"]["active_assignments"] == 0 and res["account"]["sessions"] == [], res
        finally:
            cm.shutdown_local()
    print("[PASS] colab account quota parser, bracketed sessions, and 1-click cloud session stop verified")


def test_single_shape_gpus_omit_high_mem_and_retry_without_hm():
    from filmkit.serve.colab_cli import ColabCli, SINGLE_SHAPE_GPUS

    assert {"G4", "H100", "L4"}.issubset(SINGLE_SHAPE_GPUS)
    calls: list[list[str]] = []

    cli = ColabCli("/usr/bin/true", log=lambda _m: None)
    def _fake_run(args, *, timeout=120, input_text=None):
        calls.append(list(args))
        if "--gpu" in args and args[args.index("--gpu") + 1] == "G4":
            assert "--high-mem" not in args, f"G4 must not pass --high-mem: {args}"
            return 0, "ok"
        if "--gpu" in args and args[args.index("--gpu") + 1] == "A100":
            if "--high-mem" in args:
                return 1, "[colab] Backend rejected accelerator 'A100' shape."
            return 0, "ok"
        return 1, "fail"

    cli._run = _fake_run  # type: ignore[method-assign]
    assert cli.new("filmkit", "G4,A100", high_mem=True) == "G4"
    calls.clear()
    assert cli.new("filmkit", "A100", high_mem=True) == "A100"
    assert len(calls) == 2 and "--high-mem" in calls[0] and "--high-mem" not in calls[1], calls
    print("[PASS] single-shape GPUs (G4/H100/L4) omit --high-mem; A100 retries without --high-mem on failure")


def test_colab_keepalive_cli_session_and_watchdog():
    from filmkit.colab_session import keepalive as session_keepalive
    from filmkit.serve.colab_cli import ColabCli

    with tempfile.TemporaryDirectory() as tdir:
        td = Path(tdir)
        studio, state = _setup(td, {})
        cli = ColabCli(os.environ["FILMKIT_COLAB_CLI"], log=lambda _m: None)

        # 1) ColabCli.keepalive 成功与失败均不抛异常
        assert cli.keepalive("filmkit", timeout=10.0) is True
        st_data = json.loads(state.read_text())
        assert st_data.get("keepalive_hits", 0) == 1, st_data

        st_data["mode"] = {"keepalive_fail": True}
        state.write_text(json.dumps(st_data))
        assert cli.keepalive("filmkit", timeout=10.0) is False

        st_data["mode"] = {}
        state.write_text(json.dumps(st_data))

        # 2) colab_session.keepalive 后台上下文管理器定时心跳，退出即停不卡释放
        with session_keepalive("filmkit", interval_sec=0.15, log=lambda _m: None, cli=cli, ping_timeout=10.0) as ka:
            _wait(lambda: ka.ok_count >= 2 or None, timeout=6.0)
            assert ka.ok_count >= 2 and ka.last_ok_at > 0
        t_after = time.time()
        assert ka._thread is None and (time.time() - t_after) < 1.0

        # 3) ColabComputeManager 守卫线程在 ready 状态自动保活，且不影响空闲自动关机
        comfy = _FakeComfy()
        os.environ["FAKE_COMFY_URL"] = comfy.url
        studio.update_settings({"compute_auto_shutdown_min": 0})
        cm = ColabComputeManager(td, studio)
        cm._keepalive_interval_sec = 0.2
        try:
            cm.start()
            _wait(lambda: (lambda s: s if s["status"] == "ready" else None)(cm.get_status()), timeout=15.0)
            cm._last_colab_keepalive_at = 0.0
            cm._watchdog_tick()
            st_ok = _wait(
                lambda: (lambda s: s if s.get("colab_keepalive_count", 0) >= 1 else None)(cm.get_status()),
                timeout=8.0,
            )
            assert st_ok["colab_keepalive_count"] >= 1 and st_ok["last_colab_keepalive_at"] > 0, st_ok

            # 开启空闲自动关机后仍能正常触发 idle_timeout 释放，不被保活阻断
            studio.update_settings({"compute_auto_shutdown_min": 1})
            with cm._lock:
                cm._state["last_active_at"] = time.time() - 120.0
                cm._state["ready_at"] = time.time() - 120.0
                cm._state["started_at"] = time.time() - 120.0
            cm._watchdog_tick()
            assert cm.get_status()["status"] == "offline", cm.get_status()
        finally:
            cm.shutdown_local()
            comfy.close()
    print("[PASS] colab keepalive: ColabCli + colab_session context + ComputeManager watchdog & idle_timeout safety")


if __name__ == "__main__":
    test_full_lifecycle_with_gpu_fallback()
    test_unverified_release_is_reported()
    test_boot_failure_releases_machine()
    test_restart_mid_boot_releases_orphan()
    test_unauthorized_falls_back_or_explains()
    test_render_gpu_session_and_release()
    test_keyring_symlink_defaults_and_cross_host_release()
    test_account_overview_parsers_and_session_stop()
    test_single_shape_gpus_omit_high_mem_and_retry_without_hm()
    test_colab_keepalive_cli_session_and_watchdog()
    print("ALL_COLAB_CLI_PROVIDER_TESTS_PASSED")
