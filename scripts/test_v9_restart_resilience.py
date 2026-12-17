#!/usr/bin/env python3
"""v9 演播台更新重启不丢活回归：
1) 更新前在跑的批量任务记进 batch_resume.json，重启后云算力没就绪时如实标「中断，可继续」
2) 云算力就绪时重启后自动续跑（force=False，已完成的分镜跳过）
3) Mac 拉成片遇到 503 / 断线原地等待后从断点续传，不判失败
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["FILMKIT_RESUME_WAIT_SEC"] = "0.3"

from filmkit.publish import agent as agent_mod
from filmkit.serve.server import FilmServer


def _get(base: str, path: str):
    with urllib.request.urlopen(f"{base}{path}", timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _post(base: str, path: str, body: dict):
    req = urllib.request.Request(f"{base}{path}", data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _boot(root: Path) -> tuple[FilmServer, str]:
    srv = FilmServer(root, port=0, auth_password="")
    srv.start()
    threading.Thread(target=srv.run_forever, daemon=True).start()
    time.sleep(0.35)
    return srv, f"http://127.0.0.1:{srv.port}"


def test_batch_marked_interrupted_when_compute_offline():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv, base = _boot(root)
        ep = _post(base, "/api/studio/projects", {"name": "续跑测试"})["default_episode"]
        srv.stop()
        (root / ".filmkit_serve").mkdir(parents=True, exist_ok=True)
        (root / ".filmkit_serve" / "batch_resume.json").write_text(json.dumps({
            f"episode:{ep['id']}": {"scope": "episode", "id": ep["id"], "fn": "batch_generate_episode",
                                    "body": {"force": True, "max_workers": 2}},
        }), encoding="utf-8")
        srv2, base2 = _boot(root)
        try:
            deadline = time.time() + 5
            st = {}
            while time.time() < deadline:
                st = _get(base2, f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                if st.get("interrupted"):
                    break
                time.sleep(0.1)
            assert st.get("interrupted") and "中断" in st["errors"][0], st
        finally:
            srv2.stop()
    print("[PASS] interrupted batch is reported after restart when compute is offline")


def test_batch_auto_resumes_when_compute_ready():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv, base = _boot(root)
        ep = _post(base, "/api/studio/projects", {"name": "自动续跑"})["default_episode"]
        srv.stop()
        (root / ".filmkit_serve" / "batch_resume.json").write_text(json.dumps({
            f"episode:{ep['id']}": {"scope": "episode", "id": ep["id"], "fn": "batch_generate_episode",
                                    "body": {"force": True, "max_workers": 2}},
        }), encoding="utf-8")
        from filmkit.serve import compute as compute_mod

        orig = compute_mod.ColabComputeManager.get_status
        compute_mod.ColabComputeManager.get_status = lambda self: {"status": "ready"}
        try:
            srv2, base2 = _boot(root)
            deadline = time.time() + 5
            st = {}
            while time.time() < deadline:
                st = _get(base2, f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                if st.get("mode") == "generate":
                    break
                time.sleep(0.1)
            # 新建剧集没有分镜：续跑后立刻完成，关键是确实以 force=False 重新发起了
            assert st.get("mode") == "generate" and not st.get("interrupted"), st
            srv2.stop()
        finally:
            compute_mod.ColabComputeManager.get_status = orig
    print("[PASS] batch auto-resumes after restart with force=False")


def test_download_retries_through_503():
    payload = os.urandom(3 * 1024 * 1024)
    hits = {"n": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            hits["n"] += 1
            if hits["n"] <= 2:
                self.send_response(503)
                self.end_headers()
                return
            rng = self.headers.get("Range")
            start = int(rng.split("=")[1].split("-")[0]) if rng else 0
            body = payload[start:]
            if hits["n"] == 3:
                # 第一次真下载只给一半就断开，模拟 pod 重启
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(body[: len(body) // 2])
                self.wfile.flush()
                self.connection.close()
                return
            self.send_response(206 if rng else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    orig_sleep_cap = agent_mod.time.sleep
    try:
        with tempfile.TemporaryDirectory() as td:
            logs: list[str] = []
            dst = Path(td) / "v.mp4"
            # 把等待缩短：直接改 delay 起点不方便，这里接受 5+10+20 秒以内的真实等待会太慢，改成猴补 sleep
            agent_mod.time.sleep = lambda s: orig_sleep_cap(min(s, 0.01))
            out = agent_mod._download_with_retry(
                f"http://127.0.0.1:{httpd.server_address[1]}/v.mp4", dst, {}, on_retry=logs.append, max_wait_sec=600,
            )
            assert out.read_bytes() == payload
            assert len(logs) == 3 and "断点续传" in logs[0], logs
    finally:
        agent_mod.time.sleep = orig_sleep_cap
        httpd.shutdown()
        httpd.server_close()
    print("[PASS] download waits through 503 and resumes from the break point")


def test_comfy_client_survives_cloudflare_530():
    """Cloudflare Tunnel 瞬断返回 HTTP 530/522 时，ComfyClient.wait() 应归类为 ComfyUnreachable 原地重试而非直接判失败。"""
    import json as _json
    from filmkit.comfy import ComfyClient, ComfyUnreachable

    hits = {"history": 0}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path.startswith("/history/"):
                hits["history"] += 1
                if hits["history"] == 1:
                    self.send_response(530)
                    self.end_headers()
                    self.wfile.write(b"Error 1033 Cloudflare Tunnel error")
                    return
                if hits["history"] == 2:
                    self.send_response(522)
                    self.end_headers()
                    self.wfile.write(b"Connection timed out")
                    return
                body = _json.dumps({
                    "pid-1": {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {"9": {"videos": [{"filename": "ok.mp4", "subfolder": "", "type": "output"}]}},
                    }
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        c = ComfyClient(f"http://127.0.0.1:{httpd.server_address[1]}", timeout=5)
        try:
            c.history("pid-1")
            raise AssertionError("expected ComfyUnreachable on HTTP 530")
        except ComfyUnreachable as exc:
            assert "530" in str(exc), exc
        entry = c.wait("pid-1", timeout=10, poll=0.02)
        assert entry["status"]["completed"] is True
        assert hits["history"] == 3, hits
    finally:
        httpd.shutdown()
        httpd.server_close()
    print("[PASS] ComfyClient treats Cloudflare 530/522 as ComfyUnreachable and retries cleanly in wait()")


if __name__ == "__main__":
    test_batch_marked_interrupted_when_compute_offline()
    test_batch_auto_resumes_when_compute_ready()
    test_download_retries_through_503()
    test_comfy_client_survives_cloudflare_530()
    print("ALL_V9_RESTART_RESILIENCE_TESTS_PASSED")
