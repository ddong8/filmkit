#!/usr/bin/env python3
"""停 Colab 计费的核实逻辑：
1) 停机后控制通道连不上 → 确认释放（True）
2) runtime.unassign() 失败、/health 报 shutdown_error → 重试后仍失败返回 False 并大声提示
3) 没有控制通道地址 → False，提示手动断开
4) 生成的控制通道代码：unassign 失败会记进 shutdown_error，且不再先关隧道
"""
from __future__ import annotations

import http.server
import json
import os
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

os.environ["FILMKIT_COLAB_SESSION_FILE"] = str(Path(tempfile.gettempdir()) / f"filmkit_test_no_session_{os.getpid()}")
os.environ["FILMKIT_KEEPALIVE_DIR"] = str(Path(tempfile.gettempdir()) / f"filmkit_test_ka_{os.getpid()}")

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.serve import compute
from filmkit.serve.colab_release import release_colab


def _serve(behaviour: str):
    state = {"shutdowns": 0}

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def _json(self, code, data):
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            err = "RuntimeError('quota')" if behaviour == "unassign_fails" and state["shutdowns"] else ""
            self._json(200, {"ok": True, "shutdown_error": err})

        def do_POST(self):
            state["shutdowns"] += 1
            self._json(200, {"ok": True})
            if behaviour == "released":
                def _gone():  # 机器释放：端口直接关掉
                    srv.shutdown()
                    srv.server_close()
                threading.Thread(target=_gone, daemon=True).start()

    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, state


def main():
    logs: list[str] = []
    srv, st = _serve("released")
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    ok = release_colab(url, "tok", log=logs.append, verify_sec=5, poll_sec=0.2)
    assert ok is True and st["shutdowns"] == 1, (ok, st, logs)
    assert any("已确认" in m for m in logs), logs
    print("[PASS] released runtime is confirmed")

    logs.clear()
    srv, st = _serve("unassign_fails")
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    ok = release_colab(url, "tok", log=logs.append, attempts=2, verify_sec=2, poll_sec=0.2)
    srv.shutdown(); srv.server_close()
    assert ok is False and st["shutdowns"] == 2, (ok, st)
    assert any("可能仍在计费" in m for m in logs), logs
    print("[PASS] failed unassign is retried and reported, not assumed stopped")

    logs.clear()
    # 验证空释放调用（无目标 session 且无 control_url）绝不误删/误杀其他活跃保活守护进程
    ka_dir = Path(os.environ["FILMKIT_KEEPALIVE_DIR"])
    ka_dir.mkdir(parents=True, exist_ok=True)
    sentinel_ka = ka_dir / "keepalive_live-g4-sentinel.json"
    sentinel_ka.write_text(json.dumps({"session": "live-g4-sentinel", "pid": 99999999}), encoding="utf-8")
    assert release_colab("", "", log=logs.append) is False and "手动" in logs[0]
    assert sentinel_ka.is_file(), "空释放调用绝不能误删其他活跃会话的保活状态文件"
    sentinel_ka.unlink(missing_ok=True)
    print("[PASS] missing control channel asks for manual disconnect & preserves unrelated keepalive")

    code = compute._build_colab_cell_code() if hasattr(compute, "_build_colab_cell_code") else Path(compute.__file__).read_text()
    assert 'SHUTDOWN_STATE["error"] = repr(e)' in code
    handler = code[code.index("def _do_shutdown"):code.index("threading.Thread(target=_do_shutdown")]
    assert "cloudflared" not in handler, "停机时不能先关隧道，否则 unassign 失败就没人知道"
    print("[PASS] control channel keeps the tunnel until unassign succeeds")
    print("ALL_COLAB_RELEASE_TESTS_PASSED")


def test_suite():
    main()


if __name__ == "__main__":
    main()
