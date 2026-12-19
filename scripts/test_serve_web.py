#!/usr/bin/env python3
"""验证 filmkit Web 工作台完整链路:
1) 鉴权拦截(401) + 口令登录(Set-Cookie) + 带 Cookie 访问
2) 素材上传 (/api/assets/upload) + 分镜解析 (/api/storyboard/parse) + 素材预览 (/api/assets)
3) 提交 engine: external 任务 -> 调度器免 ComfyUI 自动出片 -> HTTP Range 206 流式拉取成片 MP4
"""
import http.cookiejar
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve.server import FilmServer


def _opener(cj):
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def main():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        (tmp_root / "configs").mkdir()
        (tmp_root / "assets").mkdir()
        # 把 make_film.py 和 filmkit 软链到临时 root,让 worker 子进程完整跑起来
        (tmp_root / "make_film.py").symlink_to(ROOT / "make_film.py")
        (tmp_root / "filmkit").symlink_to(ROOT / "filmkit")
        (tmp_root / "scripts").symlink_to(ROOT / "scripts")
        # 复刻真实 ui.html
        srv = FilmServer(tmp_root, port=0, workers=1, max_attempts=1,
                         vram_check=True, auth_password="test-secret-pw")
        srv.start()
        http_thread = threading.Thread(target=srv.run_forever, daemon=True)
        http_thread.start()
        port = srv._httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        try:
            cj = http.cookiejar.CookieJar()
            op = _opener(cj)

            # 1. 未登录访问 /api/tasks 必须返回 401
            try:
                op.open(f"{base}/api/tasks", timeout=5)
                raise AssertionError("未登录应该 401")
            except urllib.error.HTTPError as e:
                assert e.code == 401, f"期望 401, 实际 {e.code}"

            # 2. 登录
            req = urllib.request.Request(
                f"{base}/api/login",
                data=json.dumps({"password": "test-secret-pw"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with op.open(req, timeout=5) as r:
                assert r.status == 200
            with op.open(f"{base}/api/auth/status", timeout=5) as r:
                st = json.loads(r.read().decode())
                assert st["auth_required"] and st["authenticated"]
            print("[PASS] auth login & cookie guard")

            # 3. 上传两张测试图
            img_bytes_path = tmp_root / "sample.png"
            vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=480x854:rate=24",
                     "-frames:v", "1", str(img_bytes_path)])
            raw_png = img_bytes_path.read_bytes()
            for idx in (1, 2):
                up_req = urllib.request.Request(
                    f"{base}/api/assets/upload?title=web_demo&filename=shot{idx:02d}.png",
                    data=raw_png,
                    headers={"Content-Type": "image/png"},
                    method="POST",
                )
                with op.open(up_req, timeout=5) as r:
                    up_res = json.loads(r.read().decode())
                    assert up_res["size"] == len(raw_png)

            # 4. 解析 YAML 检查素材就绪
            yaml_text = """title: web_demo
engine: external
width: 480
height: 854
fps: 24
upscale: false
transition: fade
transition_duration: 0.25
shots:
  - image: ../assets/web_demo/shot01.png
    duration: 2.2
    motion: zoom_in
    subtitle: "第一镜测试字幕"
  - image: ../assets/web_demo/shot02.png
    duration: 2.2
    motion: pan_right
    subtitle: "第二镜测试字幕"
"""
            parse_req = urllib.request.Request(
                f"{base}/api/storyboard/parse",
                data=json.dumps({"yaml": yaml_text}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with op.open(parse_req, timeout=5) as r:
                parsed = json.loads(r.read().decode())
                assert len(parsed["shots"]) == 2
                assert all(s["exists"] for s in parsed["shots"]), parsed
            print("[PASS] asset upload & storyboard parse")

            # 5. 提交出片任务并轮询到完成
            sub_req = urllib.request.Request(
                f"{base}/api/tasks",
                data=json.dumps({"config_text": yaml_text, "host": "local"}).encode(),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with op.open(sub_req, timeout=5) as r:
                tid = json.loads(r.read().decode())["task"]["id"]

            deadline = time.time() + 60
            task = None
            while time.time() < deadline:
                with op.open(f"{base}/api/task?id={tid}", timeout=5) as r:
                    task = json.loads(r.read().decode())
                if task["status"] in ("succeeded", "failed", "canceled"):
                    break
                time.sleep(0.5)
            assert task and task["status"] == "succeeded", f"任务未成功: {task}"

            # 6. 测试 HTTP Range 206 成片流式拉取
            rng_req = urllib.request.Request(
                f"{base}/api/film?id={tid}",
                headers={"Range": "bytes=0-1023"},
            )
            with op.open(rng_req, timeout=5) as r:
                assert r.status == 206, f"期望 206, 实际 {r.status}"
                chunk = r.read()
                assert len(chunk) == 1024
            print("[PASS] external task dispatch & HTTP 206 video stream")
        finally:
            srv.stop()

    print("ALL WEB WORKBENCH TESTS PASSED")


def test_suite():
    main()


if __name__ == "__main__":
    main()
