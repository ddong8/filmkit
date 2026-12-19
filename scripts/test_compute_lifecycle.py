#!/usr/bin/env python3
"""验证按需云算力全生命周期 (Colab Pro 托管 / 远程控制通道 / 自动回填 / 闲置自动关机 / 重启恢复):
1) settings 中 compute_* 配置读写
2) 一键启动算力 -> 自动回填 settings.comfy_host -> 重绑排队中 ComfyUI 任务
3) 真实 HTTP 模拟云端 control_url (/health 显存心跳刷新 + Bearer Token 校验 + /shutdown 远程释放)
4) Web 服务重启后从 compute_state.json 自动恢复并接管云端算力
5) 手动一键关闭 & 闲置超时自动关机 + usage_logs 计费审计写入
6) 剧集 render_episode 开启 compute_auto_start 后自动唤醒云算力
"""
import http.cookiejar
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit.serve.compute import ColabComputeManager
from filmkit.serve.server import FilmServer


def _req(op, url, method="GET", body=None):
    hdrs = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with op.open(r, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class _MockCloudServer:
    """本地模拟云端 ComfyUI (/system_stats) 与控制通道 (/health, /shutdown)。"""

    def __init__(self, token: str):
        self.token = token
        self.shutdown_called = threading.Event()
        self.health_hits = 0

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                return

            def _send(self, code, payload):
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path == "/system_stats":
                    return self._send(200, {
                        "system": {"comfyui_version": "0.46.0"},
                        "devices": [{"name": "NVIDIA A100-SXM4-40GB", "vram_total": 40 * 1024**3, "vram_free": 38 * 1024**3}],
                    })
                if path == "/health":
                    if self.headers.get("Authorization") != f"Bearer {parent.token}":
                        return self._send(401, {"error": "unauthorized"})
                    if parent.shutdown_called.is_set():
                        return self._send(503, {"error": "runtime unassigned"})
                    parent.health_hits += 1
                    return self._send(200, {
                        "ok": True,
                        "comfy_alive": True,
                        "gpu": "NVIDIA A100-SXM4-40GB",
                        "vram_total_gb": 40.0,
                        "vram_free_gb": 37.5,
                        "gpu_util": 42,
                    })
                return self._send(404, {"error": "not found"})

            def do_POST(self):
                path = self.path.split("?", 1)[0]
                if path == "/shutdown":
                    if self.headers.get("Authorization") != f"Bearer {parent.token}":
                        return self._send(401, {"error": "unauthorized"})
                    parent.shutdown_called.set()
                    return self._send(200, {"ok": True, "unassigning": True})
                return self._send(404, {"error": "not found"})

        class Reusable(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._srv = Reusable(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
        self._thread.start()

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


class _FakeDriver:
    def __init__(self, cloud: _MockCloudServer):
        self.cloud = cloud
        self.starts = 0
        self.stops = 0

    def start(self, model_keys, on_stage, cancel_event):
        self.starts += 1
        on_stage("booting", f"mock 部署模型: {','.join(model_keys)}")
        time.sleep(0.05)
        return {
            "comfy_url": self.cloud.url,
            "control_url": self.cloud.url,
            "control_token": self.cloud.token,
            "comfy_version": "0.46.0",
            "gpu": "NVIDIA A100-SXM4-40GB",
            "vram_total_gb": 40.0,
            "vram_free_gb": 39.1,
        }

    def stop(self):
        self.stops += 1


def main():
    cloud = _MockCloudServer(token="secret-ctrl-tok")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "configs").mkdir()
            (root / "assets").mkdir()

            srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=True, auth_password="pw")
            driver = _FakeDriver(cloud)
            srv.compute._driver = driver
            srv.start()
            t = threading.Thread(target=srv.run_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{srv.port}"
            try:
                op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
                _req(op, f"{base}/api/login", "POST", {"password": "pw"})

                # 1. 设置保存与读取
                st, sres = _req(op, f"{base}/api/studio/settings", "PUT", {
                    "compute_provider": "colab_mcp",
                    "compute_models": "seedvr2",
                    "compute_auto_shutdown_min": 10,
                    "compute_auto_start": True,
                    "compute_hourly_cu_rate": 12.5,
                })
                assert st == 200
                cfg = sres["settings"]
                assert cfg["compute_models"] == "seedvr2"
                assert cfg["compute_auto_shutdown_min"] == 10
                assert cfg["compute_auto_start"] is True
                print("[PASS] compute settings persisted")

                # 提前塞一个旧地址的 ComfyUI 排队任务，验证新算力上线自动重绑
                queued_task = srv.store.add_task(
                    "pending_h3",
                    "title: pending_h3\nengine: h3\nshots:\n  - prompt: test\n",
                    "https://expired-old.trycloudflare.com",
                    "films/pending_h3",
                )

                # 2. 一键启动算力 -> ready -> 自动回填 comfy_host -> 重绑排队任务
                st, cres = _req(op, f"{base}/api/studio/compute/start", "POST", {"models": "h3,seedvr2"})
                assert st == 200
                deadline = time.time() + 5
                while time.time() < deadline:
                    _, cur = _req(op, f"{base}/api/studio/compute/status")
                    if cur["compute"]["status"] == "ready":
                        break
                    time.sleep(0.05)
                assert cur["compute"]["status"] == "ready", cur
                assert cur["compute"]["comfy_url"] == cloud.url
                assert cur["compute"]["has_control_channel"] is True
                _, s2 = _req(op, f"{base}/api/studio/settings")
                assert s2["settings"]["comfy_host"] == cloud.url
                assert srv.store.get(queued_task["id"])["host"] == cloud.url
                print("[PASS] start compute -> auto comfy_host -> rebind queued task")

                # 取消掉这个测试占位任务，测试空闲状态与顺延
                srv.store.cancel(queued_task["id"])

                # 3. 验证持久化恢复：模拟重启后新建 ColabComputeManager 接管运行中的云端会话
                recovered = ColabComputeManager(root, srv.studio, srv.scheduler)
                assert recovered.get_status()["status"] == "ready"
                assert recovered.get_status()["comfy_url"] == cloud.url
                # 触发一次真实 HTTP /health 心跳
                recovered._watchdog_tick()
                assert cloud.health_hits >= 1
                assert recovered.get_status()["vram_free_gb"] == 37.5
                assert recovered.get_status()["gpu_util"] == 42
                print("[PASS] restart state recovery & live /health heartbeat")

                # 4. 顺延闲置计时 & 真实远程 /shutdown 关机验证 (使用真实 HTTP 通道)
                _, ext = _req(op, f"{base}/api/studio/compute/extend", "POST", {"minutes": 30})
                assert ext["compute"]["auto_shutdown_in_sec"] >= 29 * 60
                recovered.stop(reason="manual")
                assert cloud.shutdown_called.wait(timeout=2), "未收到远程 /shutdown 请求"
                assert recovered.get_status()["status"] == "offline"
                print("[PASS] extend idle & remote Bearer /shutdown verified")

                # 5. 通过 Web API 手动关闭主实例并验证 usage_logs 写入
                _, stopped = _req(op, f"{base}/api/studio/compute/stop", "POST")
                assert stopped["compute"]["status"] == "offline"
                assert driver.stops == 1
                _, analytics = _req(op, f"{base}/api/studio/analytics")
                assert any(r["action"] == "compute_session" for r in analytics["recent"])
                print("[PASS] API stop & usage_logs audit recorded")

                # 6. 验证闲置超时自动关机
                srv.compute.start(models="seedvr2")
                deadline = time.time() + 5
                while time.time() < deadline and srv.compute.get_status()["status"] != "ready":
                    time.sleep(0.05)
                assert srv.compute.get_status()["status"] == "ready"
                with srv.compute._lock:
                    srv.compute._state["started_at"] = time.time() - 3600
                    srv.compute._state["ready_at"] = time.time() - 3600
                    srv.compute._state["last_active_at"] = time.time() - 3600
                srv.compute._watchdog_tick()
                assert srv.compute.get_status()["status"] == "offline"
                assert "闲置超时自动关机" in srv.compute.get_status()["stage"]
                print("[PASS] idle timeout auto-shutdown verified")

                # 7. 验证手动绑定已有隧道 (/api/studio/compute/bind)
                _, bound = _req(op, f"{base}/api/studio/compute/bind", "POST", {
                    "comfy_url": cloud.url,
                    "control_url": cloud.url,
                    "control_token": cloud.token,
                })
                assert bound["compute"]["status"] == "ready"
                assert bound["compute"]["has_control_channel"] is True
                _req(op, f"{base}/api/studio/compute/stop", "POST")
                print("[PASS] manual bind & stop verified")

                # 8. 验证 render_episode 开启 compute_auto_start 后自动拉起算力
                _, pres = _req(op, f"{base}/api/studio/projects", "POST", {"name": "自动拉起测试"})
                eid = pres["default_episode"]["id"]
                _req(op, f"{base}/api/studio/episodes/{eid}", "PATCH", {"engine": "h3"})
                _req(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                    "shot_type": "comfy", "prompt": "a flying sword over misty mountain"
                })
                st, rres = _req(op, f"{base}/api/studio/episodes/{eid}/render", "POST")
                assert st == 201
                assert rres["compute_started"] is True
                deadline = time.time() + 5
                while time.time() < deadline and srv.compute.get_status()["status"] != "ready":
                    time.sleep(0.05)
                assert srv.compute.get_status()["status"] == "ready"
                _req(op, f"{base}/api/studio/compute/stop", "POST")
                print("[PASS] render_episode compute_auto_start verified")
            finally:
                srv.stop()
    finally:
        cloud.close()
    print("ALL COMPUTE LIFECYCLE TESTS PASSED!")


def test_suite():
    main()


if __name__ == "__main__":
    main()
