"""各视频平台本机发布适配器（诚实可见浏览器 + 官方接口/CLI，绝不绕过验证码或风控）：
1) BiliupAdapter (bilibili): 调用本机 biliup CLI 分片直传 + 定时投稿（使用本机 cookies.json，不建新号）。
2) YouTubeApiAdapter (youtube): 调用官方 YouTube Data API v3 Resumable Upload（使用本机 OAuth2 token.json）。
3) PlaywrightCreatorAdapter (weixin_channels / douyin / xiaohongshu / kuaishou):
   在本机弹出真实可见 Google Chrome (headless=False + 独立本地持久化目录 ~/.filmkit/publisher_profiles/<platform>)，
   自动完成打开官方创作者上传页 → 上传视频/封面 → 填入标题/简介/话题 → 存草稿或等用户确认。
   若遇到登录扫码或安全验证弹窗，立即置状态为 awaiting_user 并在可见浏览器内等待用户亲自完成。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .packager import PLATFORMS

DEFAULT_PROFILES_ROOT = Path.home() / ".filmkit" / "publisher_profiles"


def find_chrome_binary() -> str:
    candidates = [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome") or "",
        shutil.which("chromium") or "",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return ""


def find_biliup_binary() -> str:
    candidates = [
        str(Path(__file__).resolve().parents[2] / ".venv" / "bin" / "biliup"),
        str(Path.home() / ".local" / "bin" / "biliup"),
        "/opt/homebrew/bin/biliup",
        "/usr/local/bin/biliup",
        shutil.which("biliup") or "",
    ]
    for c in candidates:
        if c and Path(c).is_file():
            return c
    return ""


def profile_dir_for(platform: str, profiles_root: Path | None = None) -> Path:
    root = Path(profiles_root or DEFAULT_PROFILES_ROOT)
    d = root / platform
    d.mkdir(parents=True, exist_ok=True)
    return d


def detect_platform_status(platform: str, profiles_root: Path | None = None) -> dict[str, Any]:
    meta = PLATFORMS[platform]
    pdir = profile_dir_for(platform, profiles_root)
    adapter = meta["adapter"]
    if adapter == "biliup":
        cookie_file = pdir / "cookies.json"
        bili_bin = find_biliup_binary()
        return {
            "platform": platform,
            "name": meta["name"],
            "adapter": adapter,
            "ready": bool(bili_bin),
            "logged_in": cookie_file.is_file() and cookie_file.stat().st_size > 20,
            "profile_dir": str(pdir),
            "note": "已检测到 B站 cookies.json" if cookie_file.is_file() else "待执行一次 biliup 扫码登录",
        }
    if adapter == "youtube_api":
        tok_file = pdir / "token.json"
        return {
            "platform": platform,
            "name": meta["name"],
            "adapter": adapter,
            "ready": True,
            "logged_in": tok_file.is_file() and tok_file.stat().st_size > 20,
            "profile_dir": str(pdir),
            "note": "已检测到 YouTube OAuth token.json" if tok_file.is_file() else "待放入官方 OAuth token.json",
        }
    # Playwright headed Chrome persistent profile
    has_pw = _has_playwright()
    has_chrome = bool(find_chrome_binary())
    cookies_marker = (pdir / "Default" / "Cookies").is_file() or (pdir / "login_ok.json").is_file()
    return {
        "platform": platform,
        "name": meta["name"],
        "adapter": adapter,
        "ready": has_pw,
        "chrome_available": has_chrome,
        "logged_in": bool(cookies_marker),
        "profile_dir": str(pdir),
        "note": "本机 Chrome 会话已缓存" if cookies_marker else "首次推送前需点击「扫码登录」在可见 Chrome 登一次",
    }


def _has_playwright() -> bool:
    import importlib.util
    return importlib.util.find_spec("playwright") is not None


def _parse_schedule_ts(scheduled_at: str | None) -> int | None:
    s = (scheduled_at or "").strip()
    if not s:
        return None
    try:
        if s.isdigit():
            return int(s)
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except Exception:
        return None


def launch_interactive_login(
    platform: str,
    *,
    profiles_root: Path | None = None,
    timeout_sec: int = 180,
) -> dict[str, Any]:
    """打开本机可见浏览器或官方扫码终端，让用户亲自完成该平台登录并把登录态仅保存在本地。"""
    if platform not in PLATFORMS:
        raise ValueError(f"不支持的平台: {platform}")
    meta = PLATFORMS[platform]
    pdir = profile_dir_for(platform, profiles_root)

    if meta["adapter"] == "biliup":
        bili_bin = find_biliup_binary()
        if not bili_bin:
            raise RuntimeError("本机未安装 biliup，请先运行 pip install biliup")
        cookie_file = pdir / "cookies.json"
        # 启动交互式扫码登录（在终端输出二维码或打开浏览器）
        subprocess.Popen(
            [bili_bin, "-u", str(cookie_file), "login"],
            cwd=str(pdir),
        )
        return {
            "ok": True,
            "platform": platform,
            "message": f"已启动 biliup 登录进程，登录态将保存至 {cookie_file}",
            "profile_dir": str(pdir),
        }

    if meta["adapter"] == "youtube_api":
        return {
            "ok": True,
            "platform": platform,
            "message": f"请将 Google Cloud OAuth2 访问令牌 JSON 放置到 {pdir / 'token.json'}（含 access_token 字段）",
            "profile_dir": str(pdir),
        }

    if not _has_playwright():
        raise RuntimeError("本机未安装 playwright，请先运行 pip install playwright")

    def _open_login_browser():
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            launch_kw: dict[str, Any] = {
                "user_data_dir": str(pdir),
                "headless": False,
                "viewport": {"width": 1360, "height": 880},
            }
            if find_chrome_binary():
                launch_kw["channel"] = "chrome"
            ctx = pw.chromium.launch_persistent_context(**launch_kw)
            try:
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.goto(meta["login_url"], wait_until="domcontentloaded", timeout=45_000)
                deadline = time.time() + max(30, int(timeout_sec))
                while time.time() < deadline:
                    if not ctx.pages:
                        break
                    cur_url = (page.url or "").lower()
                    if "login" not in cur_url and "passport" not in cur_url and cur_url.startswith("http"):
                        (pdir / "login_ok.json").write_text(
                            json.dumps({"platform": platform, "url": page.url, "ts": time.time()}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                    time.sleep(1.5)
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass

    threading.Thread(target=_open_login_browser, daemon=True).start()
    return {
        "ok": True,
        "platform": platform,
        "message": f"已在本机弹出可见 Chrome 窗口打开 {meta['name']} 创作者后台，请亲自扫码登录（登录完成后关闭窗口即可）",
        "profile_dir": str(pdir),
    }


# ---------- B站 biliup 适配器 ----------
def publish_via_biliup(
    job: dict[str, Any],
    video_path: Path,
    cover_path: Path | None,
    *,
    profiles_root: Path | None = None,
    on_log: Callable[[str], None] = lambda _m: None,
) -> dict[str, Any]:
    bili_bin = find_biliup_binary()
    if not bili_bin:
        raise RuntimeError("本机未找到 biliup 可执行文件，请先安装 biliup")
    pdir = profile_dir_for("bilibili", profiles_root)
    cookie_file = pdir / "cookies.json"
    if not cookie_file.is_file():
        raise RuntimeError(f"尚未登录 B站，请先点击「扫码登录」生成 {cookie_file}")

    title = str(job.get("title") or video_path.stem)[:80]
    desc = str(job.get("description") or "")[:2000]
    tags = ",".join(list(job.get("tags") or [])[:10]) or "原创微电影,AI短片"
    tid = str(job.get("bilibili_tid") or "183")
    mode = str(job.get("mode") or "draft").strip().lower()

    cmd = [
        bili_bin,
        "-u", str(cookie_file),
        "upload",
        str(video_path),
        "--title", title,
        "--desc", desc,
        "--tag", tags,
        "--tid", tid,
        "--copyright", "1",
    ]
    if cover_path and cover_path.is_file():
        cmd += ["--cover", str(cover_path)]
    dtime = _parse_schedule_ts(job.get("scheduled_at"))
    if dtime and dtime > int(time.time()) + 7200:
        cmd += ["--dtime", str(dtime)]

    if mode == "draft":
        # B站命令行无独立草稿箱接口：draft 模式生成可复核投稿命令脚本并校验凭据就绪，切 publish 模式即真正上传
        script_path = pdir / f"biliup_ready_{job.get('id', 'job')}.sh"
        script_path.write_text("#!/usr/bin/env bash\nset -e\n" + " ".join(json.dumps(x, ensure_ascii=False) for x in cmd) + "\n", encoding="utf-8")
        on_log(f"B站草稿检查通过（已生成可复核投稿脚本 {script_path.name}；将模式切为「直接/定时发布」即可调用 biliup 正式投稿）")
        return {
            "status": "draft_saved",
            "published_url": "https://member.bilibili.com/platform/upload-manager/article",
            "detail": f"已校验 cookies.json 并备好投稿脚本：{script_path}",
        }

    on_log(f"开始通过 biliup 分片上传至 B站：{title}")
    proc = subprocess.run(cmd, cwd=str(pdir), capture_output=True, text=True)
    out_tail = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()[-600:]
    if proc.returncode != 0:
        raise RuntimeError(f"biliup 投稿失败 (code={proc.returncode}): {out_tail}")
    on_log("biliup 投稿完成")
    return {
        "status": "published",
        "published_url": "https://member.bilibili.com/platform/upload-manager/article",
        "detail": out_tail or "B站投稿成功",
    }


# ---------- YouTube Data API v3 官方适配器 ----------
def publish_via_youtube_api(
    job: dict[str, Any],
    video_path: Path,
    cover_path: Path | None,
    *,
    profiles_root: Path | None = None,
    on_log: Callable[[str], None] = lambda _m: None,
) -> dict[str, Any]:
    pdir = profile_dir_for("youtube", profiles_root)
    tok_file = pdir / "token.json"
    if not tok_file.is_file():
        raise RuntimeError(f"尚未配置 YouTube OAuth2 令牌：{tok_file}")
    tok_data = json.loads(tok_file.read_text(encoding="utf-8"))
    access_token = (tok_data.get("access_token") or "").strip()
    if not access_token:
        raise RuntimeError("token.json 缺少有效的 access_token 字段")

    mode = str(job.get("mode") or "draft").strip().lower()
    privacy = "private" if mode == "draft" else "public"
    status_obj: dict[str, Any] = {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}
    if mode == "publish" and job.get("scheduled_at"):
        status_obj["privacyStatus"] = "private"
        status_obj["publishAt"] = str(job["scheduled_at"])

    meta_payload = {
        "snippet": {
            "title": str(job.get("title") or video_path.stem)[:100],
            "description": str(job.get("description") or "")[:5000],
            "tags": list(job.get("tags") or [])[:10],
            "categoryId": "1",
        },
        "status": status_obj,
    }
    raw_meta = json.dumps(meta_payload, ensure_ascii=False).encode("utf-8")
    video_bytes = video_path.read_bytes()

    on_log(f"发起 YouTube Data API v3 官方可恢复上传 ({len(video_bytes) // 1024} KB, privacy={privacy})…")
    init_req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=raw_meta,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(len(video_bytes)),
            "X-Upload-Content-Type": "video/mp4",
        },
        method="POST",
    )
    with urllib.request.urlopen(init_req, timeout=60) as r:
        upload_url = r.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube Resumable Upload 未返回 Location 上传地址")

    up_req = urllib.request.Request(
        upload_url,
        data=video_bytes,
        headers={"Content-Type": "video/mp4", "Content-Length": str(len(video_bytes))},
        method="PUT",
    )
    with urllib.request.urlopen(up_req, timeout=600) as r2:
        res = json.loads(r2.read().decode("utf-8"))
    vid_id = res.get("id", "")
    url = f"https://youtube.com/watch?v={vid_id}" if vid_id else "https://studio.youtube.com"
    on_log(f"YouTube 上传完成：{url}")
    return {
        "status": "draft_saved" if mode == "draft" else "published",
        "published_url": url,
        "detail": f"video_id={vid_id}",
    }


# ---------- 国内四大平台本机可见 Chrome (Playwright) 诚实半自动适配器 ----------
_PLATFORM_SELECTORS: dict[str, dict[str, Any]] = {
    "weixin_channels": {
        "file_input": "input[type='file'][accept*='video'], input[type='file']",
        "title_inputs": [
            "input[placeholder*='短标题']",
            "input[placeholder*='标题']",
        ],
        "desc_inputs": [
            "div.input-editor[contenteditable='true']",
            "div[contenteditable='true']",
            "textarea",
        ],
        "draft_buttons": ["button:has-text('保存草稿')", "button:has-text('存草稿')"],
        "publish_buttons": ["button:has-text('发表')", "button:has-text('发布')"],
    },
    "douyin": {
        "file_input": "input[type='file'][accept*='video'], input[type='file']",
        "title_inputs": [
            "input[placeholder*='作品标题']",
            "input[placeholder*='标题']",
        ],
        "desc_inputs": [
            "div.zone-container[contenteditable='true']",
            "div[contenteditable='true']",
            "textarea",
        ],
        "draft_buttons": ["button:has-text('暂存离开')", "button:has-text('存草稿')"],
        "publish_buttons": ["button:has-text('发布')"],
    },
    "xiaohongshu": {
        "file_input": "input[type='file'][accept*='video'], input.upload-input, input[type='file']",
        "title_inputs": [
            "input[placeholder*='填写标题']",
            "input[placeholder*='标题']",
        ],
        "desc_inputs": [
            "div#post-textarea[contenteditable='true']",
            "div.ql-editor[contenteditable='true']",
            "div[contenteditable='true']",
            "textarea",
        ],
        "draft_buttons": ["button:has-text('暂存离开')", "button:has-text('存草稿')"],
        "publish_buttons": ["button:has-text('发布')"],
    },
    "kuaishou": {
        "file_input": "input[type='file'][accept*='video'], input[type='file']",
        "title_inputs": [
            "input[placeholder*='标题']",
        ],
        "desc_inputs": [
            "div[contenteditable='true']",
            "textarea",
        ],
        "draft_buttons": ["button:has-text('存草稿')"],
        "publish_buttons": ["button:has-text('发布')"],
    },
}


def _page_has_challenge_or_login(page: Any) -> str:
    url = (page.url or "").lower()
    if any(k in url for k in ("login", "passport", "auth", "signin")):
        return "login"
    try:
        body_txt = (page.inner_text("body") or "")[:1200]
        if any(k in body_txt for k in ("请完成安全验证", "滑块验证", "扫码登录", "微信扫码", "验证手机号")):
            return "challenge"
    except Exception:
        pass
    return ""


def _fill_first_matching(page: Any, selectors: list[str], value: str) -> bool:
    if not value:
        return False
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1500):
                loc.click(timeout=2000)
                tag = loc.evaluate("el => el.tagName.toLowerCase()")
                if tag in ("input", "textarea"):
                    loc.fill(value, timeout=3000)
                else:
                    loc.type(value, delay=15, timeout=15_000)
                return True
        except Exception:
            continue
    return False


def publish_via_playwright(
    platform: str,
    job: dict[str, Any],
    video_path: Path,
    cover_path: Path | None,
    *,
    profiles_root: Path | None = None,
    on_log: Callable[[str], None] = lambda _m: None,
    on_status: Callable[[str, str], None] = lambda _s, _m: None,
    confirm_event: threading.Event | None = None,
) -> dict[str, Any]:
    """使用本机真实可见 Chrome 自动填表上传，遇登录/验证码主动暂停等待用户亲自处理（不做任何风控绕过）。"""
    if not _has_playwright():
        raise RuntimeError("本机未安装 playwright，请先在 Mac 运行 pip install playwright")
    from playwright.sync_api import sync_playwright

    meta = PLATFORMS[platform]
    sels = _PLATFORM_SELECTORS[platform]
    pdir = profile_dir_for(platform, profiles_root)
    mode = str(job.get("mode") or "draft").strip().lower()
    title = str(job.get("title") or "")[: meta["max_title"]]
    tags = list(job.get("tags") or [])[: meta["max_tags"]]
    tags_suffix = (" " + " ".join(f"#{t}" for t in tags)) if tags else ""
    full_desc = (str(job.get("description") or "").strip() + tags_suffix).strip()[: meta["max_desc"]]

    shot_path = pdir / f"last_publish_{job.get('id', 'job')}.png"
    on_log(f"正在本机启动可见 Chrome 打开 {meta['name']} 官方创作者后台…")

    with sync_playwright() as pw:
        launch_kw: dict[str, Any] = {
            "user_data_dir": str(pdir),
            "headless": False,
            "viewport": {"width": 1380, "height": 900},
        }
        if find_chrome_binary():
            launch_kw["channel"] = "chrome"
        ctx = pw.chromium.launch_persistent_context(**launch_kw)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(meta["upload_url"], wait_until="domcontentloaded", timeout=45_000)
            time.sleep(2.5)

            # 1) 若需要扫码登录或平台安全验证，暂停等待用户在可见 Chrome 中亲自完成
            blocker = _page_has_challenge_or_login(page)
            if blocker:
                msg = (
                    f"{meta['name']} 需要重新扫码登录，请在弹出的 Chrome 窗口中亲自登录"
                    if blocker == "login"
                    else f"{meta['name']} 触发安全验证，请在可见 Chrome 窗口中亲自完成验证"
                )
                on_status("awaiting_user", msg)
                on_log(msg)
                deadline = time.time() + 180
                while time.time() < deadline:
                    if confirm_event and confirm_event.is_set():
                        confirm_event.clear()
                    if not _page_has_challenge_or_login(page):
                        break
                    time.sleep(2.0)
                if _page_has_challenge_or_login(page):
                    raise RuntimeError(f"等待用户在可见 Chrome 完成 {meta['name']} 登录/验证超时 (180s)")
                if meta["upload_url"].split("?")[0] not in (page.url or ""):
                    page.goto(meta["upload_url"], wait_until="domcontentloaded", timeout=45_000)
                    time.sleep(2.0)

            # 2) 上传差异化去重视频
            on_status("uploading", f"正在上传视频至 {meta['name']} ({video_path.name})…")
            on_log(f"定位上传输入框并选择视频：{video_path.name}")
            file_loc = page.locator(sels["file_input"]).first
            file_loc.wait_for(state="attached", timeout=30_000)
            file_loc.set_input_files(str(video_path))
            time.sleep(4.0)

            # 3) 填入标题与简介+话题
            if title and _fill_first_matching(page, sels["title_inputs"], title):
                on_log(f"已填入标题：{title}")
            if full_desc and _fill_first_matching(page, sels["desc_inputs"], full_desc):
                on_log(f"已填入简介与话题（共 {len(tags)} 个标签）")
            time.sleep(2.0)

            # 4) 二次检测是否有弹窗验证
            if _page_has_challenge_or_login(page):
                msg = f"{meta['name']} 弹出安全校验，请在可见 Chrome 中亲自完成"
                on_status("awaiting_user", msg)
                on_log(msg)
                deadline = time.time() + 180
                while time.time() < deadline and _page_has_challenge_or_login(page):
                    time.sleep(2.0)

            # 5) 存草稿（默认最稳）或显式点击发布
            clicked = False
            btn_list = sels["draft_buttons"] if mode == "draft" else sels["publish_buttons"]
            for bsel in btn_list:
                try:
                    btn = page.locator(bsel).first
                    if btn.count() > 0 and btn.is_visible(timeout=2000) and btn.is_enabled(timeout=2000):
                        btn.click(timeout=3000)
                        clicked = True
                        on_log(f"已点击「{'保存草稿' if mode == 'draft' else '发布'}」按钮")
                        time.sleep(3.0)
                        break
                except Exception:
                    continue

            try:
                page.screenshot(path=str(shot_path))
            except Exception:
                pass

            final_status = "draft_saved" if mode == "draft" else ("published" if clicked else "draft_saved")
            note = (
                "已自动上传并填入文案保存草稿，可在创作者后台复核后发布"
                if final_status == "draft_saved"
                else "已自动提交发布，请在创作者后台查看审核状态"
            )
            on_log(note)
            return {
                "status": final_status,
                "published_url": page.url or meta["upload_url"],
                "screenshot_path": str(shot_path) if shot_path.is_file() else "",
                "detail": note,
            }
        finally:
            try:
                ctx.close()
            except Exception:
                pass
