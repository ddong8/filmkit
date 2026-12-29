"""v6.0.0 桌面 + 手机双视口 Playwright 真浏览器端到端回归测试。

验证点：
1) 桌面 1440x900 与手机 390x844 双视口下公开放映主页、演播台分镜台、混合路由与规格弹窗、
   设置页一键套餐与高级折叠、分发中心多语种出海译制、数据看板留存反哺均正常渲染；
2) 零 console.error、零未捕获 pageerror、零 HTTP 5xx 响应；
3) 全部核心视图满足 document.documentElement.scrollWidth <= window.innerWidth（零横向溢出）。
注：无浏览器环境（如默认无头 CI 容器）自动跳过，本机与专用浏览器巡检环境全量实测。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.serve.server import FilmServer


def _launch_browser(pw):
    if os.environ.get("CI"):
        return pw.chromium.launch(headless=True)
    chrome_paths = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
    ]
    for cp in chrome_paths:
        if Path(cp).is_file():
            return pw.chromium.launch(executable_path=cp, headless=True)
    return pw.chromium.launch(headless=True)


def _assert_no_horizontal_overflow(page, label: str):
    dims = page.evaluate(
        "() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, title: document.title })"
    )
    assert dims["sw"] <= dims["iw"] + 1, f"[{label}] 横向溢出: scrollWidth={dims['sw']} > innerWidth={dims['iw']}"


def test_v600_playwright_desktop_and_mobile_ui_regression():
    if os.environ.get("FILMKIT_SKIP_BROWSER_TESTS") == "1":
        pytest.skip("显式跳过浏览器测试")
    dist_idx = ROOT / "filmkit" / "serve" / "web_dist" / "index.html"
    if not dist_idx.is_file():
        pytest.skip("尚未构建 web_dist，跳过真浏览器测试")
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        pytest.skip("未安装 playwright，跳过真浏览器测试")

    with tempfile.TemporaryDirectory(prefix="fk_v6_pw_") as td_s:
        td = Path(td_s)
        srv = FilmServer(td, port=0, auth_password="")
        proj = srv.studio.create_project("开窑十二时辰", preset="chinese_viral_skit", style="古装电影写实")
        ep = srv.studio.create_episode(proj["id"], title="第1集：青釉裂纹", story_text="夜半窑变，账本现裂纹。")
        srv.studio.create_character(proj["id"], name="周砚", role="窑主", look="粗布长衫")
        shots = srv.studio.replace_episode_shots(ep["id"], [
            {
                "duration": 3.5, "shot_scale": "closeup", "cast": ["周砚"],
                "dialogue": "这炉釉色被人动过手脚。", "subtitle": "这炉釉色被人动过手脚。",
                "prompt": "close-up porcelain crack under kiln glow",
            },
            {
                "duration": 3.0, "shot_scale": "wide", "cast": [],
                "dialogue": "", "subtitle": "", "prompt": "wide rainy kiln courtyard at night",
            },
        ])
        srv.studio.add_shot_candidate(shots[0]["id"], kind="clip", path="assets/mock_fail.mp4", source="comfy_h3+qc4.8!")
        for i in range(3):
            srv.studio.record_watch_view(project_id=proj["id"], episode_id=ep["id"], visitor_hash=f"v{i}")
            srv.studio.record_watch_progress(
                project_id=proj["id"], episode_id=ep["id"], visitor_hash=f"v{i}",
                watched_sec=2.0 if i < 2 else 45.0, duration_sec=60.0, pct=3.3 if i < 2 else 75.0,
            )

        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{srv.port}"

        # 等待端口真正接受 HTTP
        import urllib.request
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"{base}/readyz", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.1)

        try:
            with sync_playwright() as pw:
                try:
                    browser = _launch_browser(pw)
                except Exception as exc:
                    pytest.skip(f"当前环境无法启动浏览器: {exc}")

                try:
                    for vp_name, vp in [("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 390, "height": 844})]:
                        ctx = browser.new_context(viewport=vp)
                        page = ctx.new_page()
                        console_errs: list[str] = []
                        page_errs: list[str] = []
                        http_5xx: list[str] = []
                        page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                        page.on("pageerror", lambda e: page_errs.append(str(e)))
                        page.on("response", lambda r: http_5xx.append(f"{r.status} {r.url}") if r.status >= 500 else None)

                        # 1) 公开放映主页
                        page.goto(f"{base}/", wait_until="networkidle", timeout=20000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:home")

                        # 2) 演播台分镜台 + 瑕疵镜重拍按钮 + 路由与规格弹窗
                        page.goto(f"{base}/studio", wait_until="networkidle", timeout=20000)
                        page.wait_for_selector("text=路由与规格", timeout=15000)
                        page.wait_for_selector("text=重拍瑕疵镜 (1)", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:studio_storyboard")

                        page.get_by_role("button", name="路由与规格").click()
                        page.wait_for_selector("text=预计整集费用", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:route_modal")
                        page.get_by_role("button", name="剧集 YAML 规格双向导入导出").click()
                        page.wait_for_selector("text=filmkit.spec/v6", timeout=10000)
                        page.locator("div.fixed button").first.click()

                        # 3) 多平台分发中心 + 多语种出海译制（含真实点击生成校验）
                        pub_btn = "多平台分发" if vp_name == "desktop" else "分发"
                        page.get_by_role("button", name=pub_btn, exact=True).click()
                        page.wait_for_selector("text=多语种一键出海译制", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:publish_center")
                        page.get_by_role("button", name="生成海外译制包").click()
                        page.wait_for_selector("text=下载 SRT", timeout=15000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:overseas_dub_result")

                        # 4) 数据与成本看板 + 观众留存反哺编剧室 + 外部平台战报录入
                        ana_btn = "数据与成本" if vp_name == "desktop" else "数据"
                        page.get_by_role("button", name=ana_btn, exact=True).click()
                        page.wait_for_selector("text=观众留存数据反哺编剧室", timeout=10000)
                        page.get_by_role("button", name="录入外部平台战报").click()
                        page.wait_for_selector("text=保存并反哺", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:analytics")

                        # 5) 引擎设置 + 一键场景套餐 + 高级折叠展开
                        set_btn = "引擎设置" if vp_name == "desktop" else "设置"
                        page.get_by_role("button", name=set_btn, exact=True).click()
                        page.wait_for_selector("text=一键场景套餐与智能混合模型路由", timeout=10000)
                        page.wait_for_selector("text=展开全部高级微调", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:settings_collapsed")
                        page.get_by_role("button", name="展开全部高级微调").click()
                        page.wait_for_selector("text=收起全部高级微调", timeout=10000)
                        _assert_no_horizontal_overflow(page, f"{vp_name}:settings_expanded")

                        assert not page_errs, f"[{vp_name}] 页面未捕获异常: {page_errs}"
                        assert not http_5xx, f"[{vp_name}] 出现 HTTP 5xx: {http_5xx}"
                        assert not console_errs, f"[{vp_name}] 控制台报错: {console_errs}"
                        ctx.close()
                finally:
                    browser.close()
        finally:
            srv.stop()


if __name__ == "__main__":
    test_v600_playwright_desktop_and_mobile_ui_regression()
    print("Playwright desktop + mobile UI regression PASSED")
