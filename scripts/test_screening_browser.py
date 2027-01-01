#!/usr/bin/env python3
"""双开场试映浏览器验收。构建 web_dist 后手动运行，本脚本不注册 pytest 用例。

python scripts/test_screening_browser.py --output /tmp/filmkit-screening
"""
from __future__ import annotations

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urljoin

ROOT = Path(__file__).resolve().parents[1]


def _sample(srv):
    from filmkit import video

    project = srv.studio.create_project(
        name="开窑十二时辰", slug="kiln", aspect="vertical", visibility="team", preset="chinese_viral_skit",
    )
    episode = srv.studio.create_episode(
        project["id"], title="第1集：青釉裂纹", slug="ep01", story_text="夜半窑变，账本现裂纹。",
    )
    slug = f"{project['slug']}_{episode['slug']}"
    target = srv.root / "films" / slug / f"{slug}_final.mp4"
    target.parent.mkdir(parents=True, exist_ok=True)
    # 动态测试图使两版首帧有肉眼可辨的差异，附带独立音轨以覆盖实际剪辑路径。
    subprocess.run([
        video.find_ffmpeg(None), "-nostdin", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=8",
        "-f", "lavfi", "-i", "sine=frequency=360:sample_rate=48000:duration=8",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-movflags", "+faststart", str(target),
    ], check=True, timeout=60)
    return project["id"], episode["id"]


@contextmanager
def _server():
    import uvicorn
    from filmkit.serve.server import FilmServer

    # 仅在回环端口运行实际 ASGI 应用，不需要启动任务调度、算力巡检或外部数据库。
    with tempfile.TemporaryDirectory(prefix="fk_screening_") as root, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        srv = FilmServer(Path(root), port=port, workers=1, auth_password="")
        try:
            pid, eid = _sample(srv)
            http = uvicorn.Server(uvicorn.Config(srv.app, log_level="warning", timeout_graceful_shutdown=3))
            thread = threading.Thread(target=http.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if http.started or not thread.is_alive():
                        break
                    time.sleep(0.1)
                assert http.started, "临时放映服务未启动"
                with urllib.request.urlopen(base + "/readyz", timeout=5) as ready:
                    assert ready.status == 200
                yield base, pid, eid
            finally:
                http.should_exit = True
                thread.join(timeout=6)
        finally:
            srv.stop()


def _capture(page, path: Path):
    page.screenshot(path=path, animations="disabled")
    width, viewport = page.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
    assert width <= viewport + 1, f"{path.name} 横向溢出，内容宽 {width}，视口宽 {viewport}"


def _open_screening(page, base, pid, eid, mobile, capture):
    page.goto(base + "/studio")
    page.get_by_role("button", name="数据" if mobile else "数据与成本", exact=True).click()
    page.get_by_role("button", name="双开场试映").click()
    submit = page.get_by_role("button", name="生成两版预览")
    form = page.locator("form").filter(has=submit)
    form.get_by_label("试映剧集").select_option(value=eid)
    form.get_by_label("片段起点（秒）").fill("1")
    form.get_by_label("片段终点（秒）").fill("3")
    form.evaluate("form => form.scrollIntoView({block: 'center'})")
    capture("form")
    with page.expect_response(
        lambda r: r.request.method == "POST" and r.url == f"{base}/api/studio/projects/{pid}/screenings",
        timeout=90_000,
    ) as creation:
        submit.click()
    response = creation.value
    assert response.ok, f"试剪失败 {response.status} {response.text()}"
    trial = response.json()
    assert (trial["episode_id"], trial["start"], trial["end"], trial["state"]) == (eid, 1, 3, "draft")
    sid = trial["id"]
    start = page.get_by_role("button", name="开启试映")
    start.wait_for()
    for arm in ("B", "A"):
        if arm == "A":
            page.get_by_role("button", name="A · 原剪 预览").click()
        preview = page.locator(f'video[src="/api/studio/screenings/{sid}/preview/{arm}"]')
        preview.wait_for()
        duration = preview.evaluate("async v => { await v.play(); v.pause(); return v.duration }")
        assert abs(duration - 8) < 0.35, (arm, duration)
    start.scroll_into_view_if_needed()
    capture("preview")
    start.click()
    link = page.get_by_label("试映链接", exact=True)
    link.wait_for()
    assert link.evaluate("input => input.readOnly"), "试映链接应只读"
    url = urljoin(base, link.input_value())
    assert url == f"{base}/?screening={sid}", url
    link.scroll_into_view_if_needed()
    capture("invitation")
    return url, sid


def _watch(page, base, pid, url, sid, capture):
    page.goto(url)
    video = page.locator("video")
    video.wait_for()
    playback = f"{base}/api/public/screenings/{sid}"
    # 先拖到片尾，再从头看完。跳过内容不计完播，也不能阻止后续正常完播。
    with page.expect_response(
        lambda r: r.url == playback + "/progress" and r.request.post_data_json["event"] == "watch",
        timeout=10_000,
    ) as skipped:
        video.evaluate("async v => { await v.play(); v.currentTime = v.duration - 0.4 }")
    assert skipped.value.ok and skipped.value.request.post_data_json["seconds"] < 3
    result, = page.request.get(f"{base}/api/studio/projects/{pid}/screenings").json()["items"]
    assert sum(arm["n"] for arm in result["arms"]) == 1
    assert all(arm["finishes"] == arm["hook"] == 0 for arm in result["arms"])
    video.evaluate("v => { v.currentTime = 0 }")
    with page.expect_response(
        lambda r: r.url == playback + "/progress" and r.request.post_data_json["event"] == "finish",
        timeout=25_000,
    ) as completion:
        video.evaluate("async video => { await video.play() }")
        page.wait_for_function("() => document.querySelector('video').currentTime >= 1")
        src, width, height, duration = video.evaluate("v => [v.currentSrc, v.videoWidth, v.videoHeight, v.duration]")
        assert src in {f"{playback}/play/A", f"{playback}/play/B"}, src
        assert 0 < width < height and abs(duration - 8) < 0.35, (width, height, duration)
        capture("player")
    assert completion.value.ok, completion.value.status
    assert completion.value.request.post_data_json["seconds"] >= 7.75, "实际播放不足 8 秒"
    response = page.request.get(f"{base}/api/studio/projects/{pid}/screenings")
    assert response.ok, response.status
    result, = response.json()["items"]
    assert result["id"] == sid and result["state"] == "open"
    assert {arm["arm"] for arm in result["arms"]} == {"A", "B"}
    for arm in result["arms"]:
        count = int(arm["arm"] == src.rsplit("/", 1)[-1])
        assert (arm["n"], arm["hook"], arm["finishes"]) == (count, count, count), arm
    assert not result["winner"], "单次播放不能判定胜出版本"


def _check(browser, output, name, width, height):
    mobile = name == "mobile"
    with _server() as (base, pid, eid):
        ctx = browser.new_context(viewport={"width": width, "height": height}, is_mobile=mobile, has_touch=mobile)
        page = ctx.new_page()
        page.set_default_timeout(15_000)
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.on("response", lambda r: errors.append(f"{r.status} {r.url}") if r.status >= 500 else None)

        def capture(stage):
            _capture(page, output / f"{name}-{stage}.png")

        try:
            url, sid = _open_screening(page, base, pid, eid, mobile, capture)
            _watch(page, base, pid, url, sid, capture)
            assert not errors, errors
        except Exception:
            page.screenshot(path=output / f"{name}-error.png", timeout=5_000)
            print(f"{name} 验收未通过，浏览器错误 {errors}", file=sys.stderr)
            raise
        finally:
            ctx.close()
    print(f"{name} 双开场试剪、邀请、播放与完播统计通过，截图已写入 {output}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(tempfile.gettempdir()) / "filmkit-screening")
    args = parser.parse_args()
    if not (ROOT / "filmkit/serve/web_dist/index.html").is_file():
        parser.error("请先构建 web_dist")
    args.output.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT))
    os.environ["FILMKIT_DATABASE_URL"] = ""
    from playwright.sync_api import sync_playwright

    paths = ("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/usr/bin/google-chrome", "/usr/bin/chromium")
    chrome = next((p for p in paths if Path(p).is_file()), None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chrome, headless=True)
        try:
            _check(browser, args.output, "desktop", 1440, 900)
            _check(browser, args.output, "mobile", 390, 844)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
