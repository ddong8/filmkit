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
import random
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .packager import PLATFORMS, sanitize_weixin_copy

DEFAULT_PROFILES_ROOT = Path.home() / ".filmkit" / "publisher_profiles"

# 各可见 Chrome 平台的真实登录会话 Cookie 判据（仅检查关键登录态 Cookie，不把普通访客 Cookie 误判为已登录）
# 每条规则为 (域名后缀, 需同时存在或任一存在的 Cookie 名集合, 是否全部要求)
_AUTH_COOKIE_RULES: dict[str, tuple[str, tuple[str, ...], bool]] = {
    "weixin_channels": ("channels.weixin.qq.com", ("sessionid", "wxuin"), True),
    "douyin": ("douyin.com", ("sessionid", "sessionid_ss", "sid_tt"), False),
    "xiaohongshu": ("xiaohongshu.com", ("web_session",), True),
    "kuaishou": ("kuaishou.com", ("passToken", "kuaishou.web.cp.api_st"), False),
}

# 各平台创作者后台已登录页面特征文案（防止像微信视频号登录后仍停留在 /platform/login URL 被误判为未登录）
_LOGGED_IN_MARKERS: dict[str, tuple[str, ...]] = {
    "weixin_channels": ("视频号ID", "发表视频", "发表动态", "昨日数据", "视频管理"),
    "douyin": ("发布视频", "作品管理", "创作者服务平台"),
    "xiaohongshu": ("发布笔记", "上传视频", "笔记管理"),
    "kuaishou": ("发布视频", "作品管理", "创作者服务平台"),
}


def _has_auth_cookies(platform: str, pdir: Path) -> bool:
    """只读检查本机 Chrome Profile 的 Cookies SQLite 是否已有该平台未过期的真实登录态 Cookie。"""
    rule = _AUTH_COOKIE_RULES.get(platform)
    if not rule:
        return False
    domain_suffix, cookie_names, require_all = rule
    cookies_db = pdir / "Default" / "Cookies"
    if not cookies_db.is_file() or cookies_db.stat().st_size == 0:
        return False
    # Chromium expires_utc: microseconds since 1601-01-01 UTC (0 = session cookie)
    now_webkit_us = int((time.time() + 11644473600) * 1_000_000)
    try:
        conn = sqlite3.connect(f"file:{cookies_db}?mode=ro", uri=True, timeout=1.5)
        try:
            rows = conn.execute(
                "SELECT host_key, name, expires_utc, length(encrypted_value), length(value) FROM cookies"
            ).fetchall()
        finally:
            conn.close()
    except Exception:
        return False
    found: set[str] = set()
    for host_key, name, expires_utc, enc_len, val_len in rows:
        host = str(host_key or "").lstrip(".").lower()
        if not (host == domain_suffix or host.endswith("." + domain_suffix)):
            continue
        if name not in cookie_names:
            continue
        if (enc_len or 0) <= 0 and (val_len or 0) <= 0:
            continue
        if expires_utc and int(expires_utc) < now_webkit_us:
            continue
        found.add(name)
    if require_all:
        return all(n in found for n in cookie_names)
    return bool(found)


def _ctx_has_auth_cookies(ctx: Any, platform: str) -> bool:
    """检查运行中的 Playwright BrowserContext 内存 Cookie 是否已写入该平台登录态。"""
    rule = _AUTH_COOKIE_RULES.get(platform)
    if not rule:
        return False
    domain_suffix, cookie_names, require_all = rule
    try:
        cookies = ctx.cookies()
    except Exception:
        return False
    now = time.time()
    found: set[str] = set()
    for ck in cookies:
        host = str(ck.get("domain") or "").lstrip(".").lower()
        if not (host == domain_suffix or host.endswith("." + domain_suffix)):
            continue
        name = str(ck.get("name") or "")
        if name not in cookie_names or not ck.get("value"):
            continue
        exp = float(ck.get("expires") or -1)
        if exp > 0 and exp < now:
            continue
        found.add(name)
    if require_all:
        return all(n in found for n in cookie_names)
    return bool(found)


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


def _has_patchright() -> bool:
    import importlib.util
    return importlib.util.find_spec("patchright") is not None


def _has_playwright() -> bool:
    import importlib.util
    return _has_patchright() or importlib.util.find_spec("playwright") is not None


def _active_browser_engine() -> str:
    if _has_patchright():
        return "patchright"
    import importlib.util
    if importlib.util.find_spec("playwright") is not None:
        return "playwright"
    return "none"


def _load_sync_playwright():
    """优先加载 Patchright（更贴近真实桌面 Chrome 指纹），未安装时无缝回退 Playwright。"""
    if _has_patchright():
        from patchright.sync_api import sync_playwright
        return sync_playwright, "patchright"
    from playwright.sync_api import sync_playwright
    return sync_playwright, "playwright"


def _human_pause(min_s: float = 0.35, max_s: float = 0.95) -> None:
    """温和的自然操作停顿，避免机械瞬时连点。"""
    time.sleep(random.uniform(min_s, max_s))


def _inspect_cookie_health(platform: str, pdir: Path) -> dict[str, Any]:
    """只读检查各平台 Cookie / OAuth Token 有效期与健康度，用于提前预警重登。"""
    meta = PLATFORMS[platform]
    adapter = meta["adapter"]
    now = time.time()

    if adapter == "biliup":
        cfile = pdir / "cookies.json"
        if not cfile.is_file() or cfile.stat().st_size <= 20:
            return {"cookie_age_days": None, "cookie_health": "missing", "expires_in_hours": None, "engine": "biliup"}
        age_days = round(max(0.0, (now - cfile.stat().st_mtime) / 86400.0), 1)
        health = "expiring" if age_days >= 25.0 else "healthy"
        return {"cookie_age_days": age_days, "cookie_health": health, "expires_in_hours": None, "engine": "biliup"}

    if adapter in ("youtube_api", "tiktok_api"):
        tfile = pdir / "token.json"
        if not tfile.is_file() or tfile.stat().st_size <= 20:
            return {"cookie_age_days": None, "cookie_health": "missing", "expires_in_hours": None, "engine": adapter}
        age_days = round(max(0.0, (now - tfile.stat().st_mtime) / 86400.0), 1)
        try:
            td = json.loads(tfile.read_text(encoding="utf-8"))
        except Exception:
            return {"cookie_age_days": age_days, "cookie_health": "expired", "expires_in_hours": 0.0, "engine": adapter}
        has_refresh = bool((td.get("refresh_token") or "").strip())
        exp_at = float(td.get("expires_at") or 0.0)
        if exp_at > 0:
            hrs = round((exp_at - now) / 3600.0, 1)
            if hrs <= 0 and not has_refresh:
                return {"cookie_age_days": age_days, "cookie_health": "expired", "expires_in_hours": 0.0, "engine": adapter}
            if hrs < 24 and not has_refresh:
                return {"cookie_age_days": age_days, "cookie_health": "expiring", "expires_in_hours": max(0.0, hrs), "engine": adapter}
            return {"cookie_age_days": age_days, "cookie_health": "healthy", "expires_in_hours": hrs if hrs > 0 else None, "engine": adapter}
        return {"cookie_age_days": age_days, "cookie_health": "healthy", "expires_in_hours": None, "engine": adapter}

    engine = _active_browser_engine()
    login_marker = pdir / "login_ok.json"
    cookies_db = pdir / "Default" / "Cookies"
    rule = _AUTH_COOKIE_RULES.get(platform)
    age_days: float | None = None
    if login_marker.is_file():
        age_days = round(max(0.0, (now - login_marker.stat().st_mtime) / 86400.0), 1)
    elif cookies_db.is_file():
        age_days = round(max(0.0, (now - cookies_db.stat().st_mtime) / 86400.0), 1)

    has_live_auth = _has_auth_cookies(platform, pdir)
    min_exp_hours: float | None = None
    saw_any_auth_cookie = False
    if rule and cookies_db.is_file() and cookies_db.stat().st_size > 0:
        domain_suffix, cookie_names, _ = rule
        now_webkit_us = int((now + 11644473600) * 1_000_000)
        try:
            conn = sqlite3.connect(f"file:{cookies_db}?mode=ro", uri=True, timeout=1.5)
            try:
                rows = conn.execute(
                    "SELECT host_key, name, expires_utc, length(encrypted_value), length(value) FROM cookies"
                ).fetchall()
            finally:
                conn.close()
            for host_key, name, expires_utc, enc_len, val_len in rows:
                host = str(host_key or "").lstrip(".").lower()
                if not (host == domain_suffix or host.endswith("." + domain_suffix)):
                    continue
                if name not in cookie_names:
                    continue
                if (enc_len or 0) <= 0 and (val_len or 0) <= 0:
                    continue
                saw_any_auth_cookie = True
                if expires_utc and int(expires_utc) > 0:
                    hrs = (int(expires_utc) - now_webkit_us) / 3_600_000_000.0
                    if min_exp_hours is None or hrs < min_exp_hours:
                        min_exp_hours = round(hrs, 1)
        except Exception:
            pass

    if not login_marker.is_file() and not has_live_auth:
        if saw_any_auth_cookie and min_exp_hours is not None and min_exp_hours <= 0:
            return {"cookie_age_days": age_days, "cookie_health": "expired", "expires_in_hours": 0.0, "engine": engine}
        return {"cookie_age_days": None, "cookie_health": "missing", "expires_in_hours": None, "engine": engine}

    if saw_any_auth_cookie and not has_live_auth:
        return {"cookie_age_days": age_days, "cookie_health": "expired", "expires_in_hours": 0.0, "engine": engine}
    if min_exp_hours is not None and min_exp_hours < 48.0:
        return {"cookie_age_days": age_days, "cookie_health": "expiring", "expires_in_hours": max(0.0, min_exp_hours), "engine": engine}
    if age_days is not None and age_days >= 20.0:
        return {"cookie_age_days": age_days, "cookie_health": "expiring", "expires_in_hours": min_exp_hours, "engine": engine}
    return {"cookie_age_days": age_days, "cookie_health": "healthy", "expires_in_hours": min_exp_hours, "engine": engine}


def detect_platform_status(platform: str, profiles_root: Path | None = None) -> dict[str, Any]:
    meta = PLATFORMS[platform]
    pdir = profile_dir_for(platform, profiles_root)
    adapter = meta["adapter"]
    health_meta = _inspect_cookie_health(platform, pdir)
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
            **health_meta,
            "note": "已检测到 B站 cookies.json" if cookie_file.is_file() else "待执行一次 biliup 扫码登录",
        }
    if adapter in ("youtube_api", "tiktok_api"):
        tok_file = pdir / "token.json"
        api_label = "TikTok Content Posting API v2" if adapter == "tiktok_api" else "YouTube OAuth"
        return {
            "platform": platform,
            "name": meta["name"],
            "adapter": adapter,
            "ready": True,
            "logged_in": tok_file.is_file() and tok_file.stat().st_size > 20 and health_meta["cookie_health"] != "expired",
            "profile_dir": str(pdir),
            **health_meta,
            "note": f"已检测到 {api_label} token.json" if tok_file.is_file() else f"待放入官方 {api_label} token.json",
        }
    # Playwright / Patchright headed Chrome persistent profile
    has_pw = _has_playwright()
    has_chrome = bool(find_chrome_binary())
    cookies_marker = (pdir / "login_ok.json").is_file() or _has_auth_cookies(platform, pdir)
    logged_ok = bool(cookies_marker) and health_meta["cookie_health"] != "expired"
    note = (
        "登录态已过期，请重新扫码登录"
        if health_meta["cookie_health"] == "expired"
        else ("登录态即将到期，建议提前扫码续期" if health_meta["cookie_health"] == "expiring"
              else (f"本机 Chrome 会话已缓存 ({health_meta['engine']})" if logged_ok else "首次推送前需点击「扫码登录」在可见 Chrome 登一次"))
    )
    return {
        "platform": platform,
        "name": meta["name"],
        "adapter": adapter,
        "ready": has_pw,
        "chrome_available": has_chrome,
        "logged_in": logged_ok,
        "profile_dir": str(pdir),
        **health_meta,
        "note": note,
    }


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


# 正开着登录窗口的平台：同一个 Chrome 用户目录不能同时被登录窗口和上传任务打开
_LOGIN_WINDOWS: set[str] = set()
_LOGIN_WINDOWS_LOCK = threading.Lock()


def login_window_open(platform: str) -> bool:
    with _LOGIN_WINDOWS_LOCK:
        return platform in _LOGIN_WINDOWS


def launch_interactive_login(
    platform: str,
    *,
    profiles_root: Path | None = None,
    timeout_sec: int = 300,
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
        # biliup 在终端里显示二维码，后台进程里没人看得见：Mac 上写成 .command 用「终端」打开
        if sys.platform == "darwin":
            script = pdir / "bilibili_login.command"
            script.write_text(
                "#!/bin/bash\n"
                f"cd {shlex.quote(str(pdir))}\n"
                "echo '用 B站 App 扫下面的二维码（选「扫码登录」），完成后关闭这个窗口'\n"
                f"{shlex.quote(bili_bin)} -u {shlex.quote(str(cookie_file))} login\n",
                encoding="utf-8",
            )
            os.chmod(script, 0o700)
            subprocess.Popen(["open", "-a", "Terminal", str(script)])
        else:
            subprocess.Popen([bili_bin, "-u", str(cookie_file), "login"], cwd=str(pdir))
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

    if meta["adapter"] == "tiktok_api":
        return {
            "ok": True,
            "platform": platform,
            "message": (
                f"请将 TikTok Content Posting API v2 OAuth2 令牌 JSON 放置到 {pdir / 'token.json'}"
                "（含 access_token，建议同时提供 refresh_token / client_key / client_secret 以便自动续期）"
            ),
            "profile_dir": str(pdir),
        }

    if not _has_playwright():
        raise RuntimeError("本机未安装 playwright，请先运行 pip install playwright")

    with _LOGIN_WINDOWS_LOCK:
        if platform in _LOGIN_WINDOWS:
            return {
                "ok": True,
                "platform": platform,
                "message": f"{meta['name']} 登录窗口已经开着，请在 Mac 上扫码",
                "profile_dir": str(pdir),
            }
        _LOGIN_WINDOWS.add(platform)

    def _open_login_browser():
        try:
            _open_login_browser_inner()
        except Exception as e:
            print(f"  {meta['name']} 登录窗口出错: {e}", flush=True)
        finally:
            with _LOGIN_WINDOWS_LOCK:
                _LOGIN_WINDOWS.discard(platform)

    def _open_login_browser_inner():
        sync_playwright, _eng = _load_sync_playwright()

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
                ok_streak = 0
                last_url = meta["login_url"]
                while time.time() < deadline:
                    if not ctx.pages:
                        break
                    try:
                        cur_url = (page.url or "").lower()
                        last_url = page.url or last_url
                        logged = (
                            cur_url.startswith("http")
                            and (not _page_has_challenge_or_login(page, platform) or _ctx_has_auth_cookies(ctx, platform))
                        )
                    except Exception:
                        break  # 用户关了窗口
                    ok_streak = ok_streak + 1 if logged else 0
                    if ok_streak >= 2:
                        # 连续确认已进入创作者后台或拿到真实登录态 Cookie：记下来后自动关窗口，让排队的任务马上开始
                        (pdir / "login_ok.json").write_text(
                            json.dumps({"platform": platform, "url": last_url, "ts": time.time()}, ensure_ascii=False),
                            encoding="utf-8",
                        )
                        time.sleep(1.5)
                        break
                    time.sleep(1.5)
            finally:
                try:
                    ctx.close()
                except Exception:
                    pass
                # 兜底：若用户扫完码立刻手动关闭了窗口，Chrome 落盘后只要已有真实登录态 Cookie 也补写 login_ok.json
                if not (pdir / "login_ok.json").is_file() and _has_auth_cookies(platform, pdir):
                    (pdir / "login_ok.json").write_text(
                        json.dumps({"platform": platform, "url": meta["login_url"], "ts": time.time(), "via": "cookies"}, ensure_ascii=False),
                        encoding="utf-8",
                    )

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
    if dtime:
        # B站要求定时发布距提交大于 4 小时
        if dtime <= int(time.time()) + 4 * 3600:
            raise RuntimeError("B站定时发布时间要比现在晚 4 小时以上，请调整定时时间或清空后直接发布")
        cmd += ["--dtime", str(dtime)]

    if mode == "draft":
        # biliup 只能直接投稿或定时投稿，B站没有可用的草稿接口；不假装存了草稿
        on_log("B站不支持存草稿：把这条任务改成「直接/定时发布」再推送")
        return {
            "status": "needs_publish_mode",
            "published_url": "",
            "detail": "B站没有草稿箱接口，未上传；改成直接或定时发布后重新推送",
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
def _youtube_access_token(tok_data: dict[str, Any], tok_file: Path, on_log: Callable[[str], None]) -> str:
    """access_token 一小时就过期：token.json 里有 refresh_token + client_id/secret 时按官方 OAuth 接口换新的并写回。"""
    access_token = (tok_data.get("access_token") or "").strip()
    expires_at = float(tok_data.get("expires_at") or 0)
    refresh = (tok_data.get("refresh_token") or "").strip()
    cid = (tok_data.get("client_id") or "").strip()
    csec = (tok_data.get("client_secret") or "").strip()
    if refresh and cid and csec and (not access_token or time.time() > expires_at - 120):
        from urllib.parse import urlencode
        req = urllib.request.Request(
            str(tok_data.get("token_uri") or "https://oauth2.googleapis.com/token"),
            data=urlencode({
                "grant_type": "refresh_token", "refresh_token": refresh, "client_id": cid, "client_secret": csec,
            }).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            fresh = json.loads(r.read().decode("utf-8"))
        access_token = str(fresh.get("access_token") or "").strip()
        tok_data["access_token"] = access_token
        tok_data["expires_at"] = time.time() + float(fresh.get("expires_in") or 3600)
        tok_file.write_text(json.dumps(tok_data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tok_file, 0o600)
        except OSError:
            pass
        on_log("已用 refresh_token 换到新的 YouTube 访问令牌")
    if not access_token:
        raise RuntimeError("token.json 缺少 access_token，且没有可用的 refresh_token + client_id/client_secret")
    return access_token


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
    access_token = _youtube_access_token(tok_data, tok_file, on_log)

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
    video_size = video_path.stat().st_size

    on_log(f"发起 YouTube Data API v3 官方可恢复上传 ({video_size // 1024} KB, privacy={privacy})…")
    init_req = urllib.request.Request(
        "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
        data=raw_meta,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(video_size),
            "X-Upload-Content-Type": "video/mp4",
        },
        method="POST",
    )
    with urllib.request.urlopen(init_req, timeout=60) as r:
        upload_url = r.headers.get("Location")
    if not upload_url:
        raise RuntimeError("YouTube Resumable Upload 未返回 Location 上传地址")

    with open(video_path, "rb") as fh:
        up_req = urllib.request.Request(
            upload_url,
            data=fh,
            headers={"Content-Type": "video/mp4", "Content-Length": str(video_size)},
            method="PUT",
        )
        with urllib.request.urlopen(up_req, timeout=1800) as r2:
            res = json.loads(r2.read().decode("utf-8"))
    vid_id = res.get("id", "")
    url = f"https://youtube.com/watch?v={vid_id}" if vid_id else "https://studio.youtube.com"
    on_log(f"YouTube 上传完成：{url}")
    return {
        "status": "draft_saved" if mode == "draft" else "published",
        "published_url": url,
        "detail": f"video_id={vid_id}",
    }


# ---------- TikTok Content Posting API v2 官方适配器 ----------
def _tiktok_access_token(tok_data: dict[str, Any], tok_file: Path, on_log: Callable[[str], None]) -> str:
    """TikTok OAuth2 access_token 过期时自动用 refresh_token + client_key/client_secret 按官方接口换新并落盘。"""
    access_token = (tok_data.get("access_token") or "").strip()
    expires_at = float(tok_data.get("expires_at") or 0)
    refresh = (tok_data.get("refresh_token") or "").strip()
    ckey = (tok_data.get("client_key") or "").strip()
    csec = (tok_data.get("client_secret") or "").strip()
    if refresh and ckey and csec and (not access_token or (expires_at > 0 and time.time() > expires_at - 120)):
        from urllib.parse import urlencode
        req = urllib.request.Request(
            str(tok_data.get("token_uri") or "https://open.tiktokapis.com/v2/oauth/token/"),
            data=urlencode({
                "client_key": ckey,
                "client_secret": csec,
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            }).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            fresh = json.loads(r.read().decode("utf-8"))
        access_token = str(fresh.get("access_token") or "").strip()
        if not access_token:
            raise RuntimeError(f"TikTok 令牌续期未返回 access_token: {fresh}")
        tok_data["access_token"] = access_token
        if fresh.get("refresh_token"):
            tok_data["refresh_token"] = str(fresh["refresh_token"]).strip()
        tok_data["expires_at"] = time.time() + float(fresh.get("expires_in") or 86400)
        tok_file.write_text(json.dumps(tok_data, ensure_ascii=False, indent=2), encoding="utf-8")
        try:
            os.chmod(tok_file, 0o600)
        except OSError:
            pass
        on_log("已用 refresh_token 换到新的 TikTok Content Posting API 访问令牌")
    if not access_token:
        raise RuntimeError("TikTok token.json 缺少 access_token，且没有可用的 refresh_token + client_key/client_secret")
    return access_token


def publish_via_tiktok_api(
    job: dict[str, Any],
    video_path: Path,
    cover_path: Path | None,
    *,
    profiles_root: Path | None = None,
    on_log: Callable[[str], None] = lambda _m: None,
) -> dict[str, Any]:
    """调用 TikTok 官方 Content Posting API v2（草稿走 Inbox 接口、发布走 Direct Post 接口，官方分片直传）。"""
    pdir = profile_dir_for("tiktok", profiles_root)
    tok_file = pdir / "token.json"
    if not tok_file.is_file():
        raise RuntimeError(f"尚未配置 TikTok Content Posting API v2 令牌：{tok_file}")
    tok_data = json.loads(tok_file.read_text(encoding="utf-8"))
    access_token = _tiktok_access_token(tok_data, tok_file, on_log)

    mode = str(job.get("mode") or "draft").strip().lower()
    is_draft = mode != "publish"
    video_size = video_path.stat().st_size
    if video_size <= 0:
        raise RuntimeError("待上传视频文件为空")
    # TikTok FILE_UPLOAD 要求单片 5MB~64MB（小于 10MB 直接单片上传）
    chunk_size = video_size if video_size <= 10 * 1024 * 1024 else 10 * 1024 * 1024
    total_chunks = max(1, (video_size + chunk_size - 1) // chunk_size)

    title_raw = str(job.get("title") or video_path.stem).strip()
    tags = [str(t).lstrip("#").strip() for t in (job.get("tags") or []) if str(t).strip()][:8]
    tags_str = (" " + " ".join(f"#{t}" for t in tags)) if tags else ""
    caption = (title_raw + tags_str).strip()[:2200]

    init_url = (
        "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/"
        if is_draft
        else "https://open.tiktokapis.com/v2/post/publish/video/init/"
    )
    payload: dict[str, Any] = {
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        }
    }
    if not is_draft:
        payload["post_info"] = {
            "title": caption,
            "privacy_level": str(tok_data.get("privacy_level") or "PUBLIC_TO_EVERYONE"),
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
            "is_aigc": True,
        }

    on_log(f"发起 TikTok Content Posting API v2 上传 ({video_size // 1024} KB, {'草稿箱 Inbox' if is_draft else '直接发布'})…")
    init_req = urllib.request.Request(
        init_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(init_req, timeout=60) as r:
        init_res = json.loads(r.read().decode("utf-8"))
    err_obj = init_res.get("error") or {}
    if err_obj.get("code") and err_obj.get("code") != "ok":
        raise RuntimeError(f"TikTok 初始化上传失败: {err_obj.get('code')} - {err_obj.get('message')}")
    data_obj = init_res.get("data") or {}
    upload_url = str(data_obj.get("upload_url") or "").strip()
    publish_id = str(data_obj.get("publish_id") or "").strip()
    if not upload_url or not publish_id:
        raise RuntimeError(f"TikTok 初始化响应缺少 upload_url 或 publish_id: {init_res}")

    with open(video_path, "rb") as fh:
        for idx in range(total_chunks):
            start = idx * chunk_size
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            end = start + len(chunk) - 1
            put_req = urllib.request.Request(
                upload_url,
                data=chunk,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {start}-{end}/{video_size}",
                },
                method="PUT",
            )
            with urllib.request.urlopen(put_req, timeout=600) as pr:
                if pr.status not in (200, 201, 206):
                    raise RuntimeError(f"TikTok 分片 {idx + 1}/{total_chunks} 上传异常 HTTP {pr.status}")

    # 轮询 TikTok 官方任务状态
    status_url = "https://open.tiktokapis.com/v2/post/publish/status/fetch/"
    final_state = "PROCESSING_UPLOAD"
    for _ in range(12):
        st_req = urllib.request.Request(
            status_url,
            data=json.dumps({"publish_id": publish_id}).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json; charset=UTF-8",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(st_req, timeout=30) as sr:
                st_res = json.loads(sr.read().decode("utf-8"))
            final_state = str((st_res.get("data") or {}).get("status") or final_state)
            if final_state in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX"):
                break
            if final_state == "FAILED":
                reason = (st_res.get("data") or {}).get("fail_reason") or "unknown"
                raise RuntimeError(f"TikTok 发布审核/转码失败: {reason}")
        except urllib.error.URLError:
            break
        time.sleep(2.5)

    on_log(f"TikTok 上传完成：publish_id={publish_id}, status={final_state}")
    return {
        "status": "draft_saved" if is_draft else "published",
        "published_url": "https://www.tiktok.com/tiktokstudio/content",
        "detail": f"publish_id={publish_id} ({final_state})",
    }


# ---------- 国内四大平台本机可见 Chrome (Playwright) 诚实半自动适配器 ----------
_PLATFORM_SELECTORS: dict[str, dict[str, Any]] = {
    "weixin_channels": {
        "entry_buttons": ["button:has-text('发表视频')"],
        "file_input": "input[type='file'][accept*='video'], input[type='file']",
        "title_inputs": [
            "input[placeholder*='短标题']",
            "input[placeholder*='标题']",
        ],
        "desc_inputs": [
            "div.input-editor[contenteditable]",
            "div[data-placeholder*='添加描述']",
            "div.input-editor",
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


_WEIXIN_AI_LABEL_TRIGGERS: tuple[str, ...] = (
    "text=选择视频标注",
    "input[placeholder*='视频标注']",
    "[placeholder*='视频标注']",
    "text=添加标注",
    "text=内容声明",
    "text=添加声明",
)

_WEIXIN_AI_OPTION_KEYWORDS: tuple[str, ...] = (
    "内容由AI生成",
    "含有AI生成内容",
    "含AI生成内容",
    "作品由AI生成",
    "由AI生成",
    "使用AI创作",
    "AI生成",
)


def _select_weixin_ai_declaration(
    page: Any,
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """尝试在微信视频号发表页底部「视频标注」下拉框自动勾选「内容由AI生成」（兼容 <wujie-app> Shadow DOM）。"""
    # 1) 若页面已在标注栏选中 AI 声明则直接跳过
    try:
        already = page.evaluate("""(kws) => {
            function walk(root, depth) {
                if (!root || depth > 5) return false;
                const els = root.querySelectorAll ? root.querySelectorAll('div, span, input') : [];
                for (const el of els) {
                    const txt = (el.innerText || el.value || '').trim();
                    if (txt && txt.includes('视频标注') && txt.length < 120) {
                        for (const k of kws) {
                            if (txt.includes(k)) return true;
                        }
                    }
                    if (el.shadowRoot && walk(el.shadowRoot, depth + 1)) return true;
                }
                return false;
            }
            return walk(document, 0);
        }""", list(_WEIXIN_AI_OPTION_KEYWORDS))
        if already:
            on_log("微信视频号「视频标注」已包含 AI 生成声明")
            return True
    except Exception:
        pass

    # 2) 找到并点击「选择视频标注」触发器展开下拉菜单
    opened = False
    for sel in _WEIXIN_AI_LABEL_TRIGGERS:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1500):
                try:
                    loc.scroll_into_view_if_needed(timeout=2000)
                except Exception:
                    pass
                loc.click(timeout=2500)
                opened = True
                break
        except Exception:
            continue

    if not opened:
        # 兜底：穿透 Shadow DOM 查找含「视频标注」行内的下拉控件
        try:
            opened = bool(page.evaluate("""() => {
                function walk(root, depth) {
                    if (!root || depth > 5) return false;
                    const nodes = root.querySelectorAll ? root.querySelectorAll('*') : [];
                    for (const el of nodes) {
                        const txt = (el.innerText || '').trim();
                        if (txt === '选择视频标注' || txt === '添加标注') {
                            el.scrollIntoView({block: 'center'});
                            el.click();
                            return true;
                        }
                        if (el.shadowRoot && walk(el.shadowRoot, depth + 1)) return true;
                    }
                    return false;
                }
                return walk(document, 0);
            }"""))
        except Exception:
            opened = False

    if not opened:
        on_log("未在发表页定位到「视频标注」下拉框，请在草稿箱发表前手动勾选「内容由AI生成」")
        return False

    time.sleep(0.8)

    # 3) 在展开的下拉列表中按优先级点击 AI 生成声明选项
    picked_label = ""
    for kw in _WEIXIN_AI_OPTION_KEYWORDS:
        for opt_sel in (
            f"li:has-text('{kw}')",
            f"[role='option']:has-text('{kw}')",
            f".weui-desktop-dropdown__list-ele:has-text('{kw}')",
            f"label:has-text('{kw}')",
            f"span:has-text('{kw}')",
            f"div:text-is('{kw}')",
        ):
            try:
                opt = page.locator(opt_sel).first
                if opt.count() > 0 and opt.is_visible(timeout=900):
                    opt.click(timeout=2000)
                    picked_label = kw
                    break
            except Exception:
                continue
        if picked_label:
            break

    if not picked_label:
        # 兜底：穿透 Shadow DOM 点击最短匹配项
        try:
            picked_label = str(page.evaluate("""(kws) => {
                function walk(root, depth, out) {
                    if (!root || depth > 5) return;
                    const els = root.querySelectorAll ? root.querySelectorAll('li, label, span, div') : [];
                    for (const el of els) {
                        const r = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                        if (!r || r.width === 0 || r.height === 0) continue;
                        const txt = (el.innerText || '').trim();
                        if (txt && txt.length <= 40) {
                            for (const k of kws) {
                                if (txt.includes(k)) {
                                    out.push({el, len: txt.length, kw: k});
                                    break;
                                }
                            }
                        }
                    }
                    const all = root.querySelectorAll ? root.querySelectorAll('*') : [];
                    for (const el of all) if (el.shadowRoot) walk(el.shadowRoot, depth + 1, out);
                }
                const matches = [];
                walk(document, 0, matches);
                matches.sort((a, b) => a.len - b.len);
                if (matches.length > 0) {
                    matches[0].el.click();
                    return matches[0].kw;
                }
                return '';
            }""", list(_WEIXIN_AI_OPTION_KEYWORDS)) or "")
        except Exception:
            picked_label = ""

    if not picked_label:
        on_log("展开「视频标注」后未找到 AI 声明选项，请在草稿箱发表前手动勾选「内容由AI生成」")
        return False

    time.sleep(0.5)
    # 若勾选后弹出二级确认框（「确定」/「完成」），顺手点确认
    for confirm_sel in ("button:text-is('确定')", "button:text-is('完成')"):
        try:
            cbtn = page.locator(confirm_sel).first
            if cbtn.count() > 0 and cbtn.is_visible(timeout=500):
                cbtn.click(timeout=1500)
                time.sleep(0.4)
                break
        except Exception:
            continue

    on_log(
        f"已自动勾选微信视频号官方「视频标注 -> {picked_label}」"
        "（未勾选声明原创，在草稿箱发表前也请勿手动勾选声明原创，避免 AI 视频触发原创复核扣分）"
    )
    return True


def _sanitize_weixin_short_title(title: str) -> str:
    """微信视频号短标题要求 6~16 字且仅支持中英文、数字及少量符号（《》“”:+?%°）；超长时优先在分句边界完整截断，避免拦腰截成半句话。"""
    raw = str(title or "").strip()
    if not raw:
        return ""
    # 优先按中文分句标点拆段，保留 6~16 字的完整前置短句
    segs = [re.sub(r"[^\u4e00-\u9fffA-Za-z0-9《》“”:+?%°\s]", " ", s).strip() for s in re.split(r"[，,。！？；：:|｜\n]+", raw)]
    segs = [re.sub(r"\s+", " ", s).strip() for s in segs if s.strip()]
    best = ""
    for seg in segs:
        cand = f"{best} {seg}".strip() if best else seg
        if len(cand) <= 16:
            best = cand
        elif not best:
            best = seg[:16].strip()
            break
        else:
            break
    cleaned = best or re.sub(r"\s+", " ", re.sub(r"[^\u4e00-\u9fffA-Za-z0-9《》“”:+?%°\s]", " ", raw)).strip()
    if len(cleaned) > 16:
        cleaned = cleaned[:16].strip()
    if len(cleaned) < 6:
        return ""
    return cleaned


def _page_has_challenge_or_login(page: Any, platform: str = "") -> str:
    url = (page.url or "").lower()
    body_txt = _body_text(page)[:2500]
    if any(k in body_txt for k in ("请完成安全验证", "滑块验证", "验证手机号")):
        return "challenge"
    if any(k in body_txt for k in ("扫码登录", "微信扫码", "请使用微信扫描", "手机扫码")):
        return "login"
    # 微信视频号等平台登录后可能仍保留 /platform/login 地址但已渲染创作者后台主界面
    markers = _LOGGED_IN_MARKERS.get(platform) or (
        _LOGGED_IN_MARKERS["weixin_channels"] if "channels.weixin.qq.com" in url else ()
    )
    if markers and any(m in body_txt for m in markers):
        return ""
    if any(k in url for k in ("login", "passport", "auth", "signin")):
        return "login"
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
                    loc.type(value, delay=10, timeout=20_000)
                return True
        except Exception:
            continue
    return False


_UPLOADING_MARKERS = ("上传中", "正在上传", "上传进度", "视频上传中", "取消上传", "转码中", "视频解析中")
_SUCCESS_MARKERS = ("发布成功", "发表成功", "保存成功", "已保存", "草稿保存成功", "已存草稿", "提交成功", "已存入草稿箱")


def _body_text(page: Any) -> str:
    """采集页面可见文本，同时穿透 <wujie-app> 等开放 Shadow DOM。"""
    try:
        txt = page.evaluate("""() => {
            const parts = [];
            function walk(root, depth) {
                if (!root || depth > 5) return;
                if (root.body && root.body.innerText) parts.push(root.body.innerText);
                else if (root.host && root.textContent) {
                    const container = root.querySelector('body, #app, main, .main') || root;
                    if (container.innerText) parts.push(container.innerText);
                }
                const hosts = root.querySelectorAll ? root.querySelectorAll('*') : [];
                for (const el of hosts) {
                    if (el.shadowRoot) walk(el.shadowRoot, depth + 1);
                }
            }
            walk(document, 0);
            return parts.join('\\n');
        }""")
        if isinstance(txt, str) and txt.strip():
            return txt
    except Exception:
        pass
    try:
        return page.inner_text("body") or ""
    except Exception:
        return ""


def _button_really_enabled(btn: Any) -> bool:
    """除原生 disabled 属性外，同时排除 weui-desktop-btn_disabled / is-disabled / aria-disabled 等前端视觉禁用态。"""
    try:
        if not btn.is_visible(timeout=800) or not btn.is_enabled(timeout=800):
            return False
        return bool(btn.evaluate("""el => {
            if (el.disabled) return false;
            if (el.getAttribute('aria-disabled') === 'true') return false;
            const cls = (el.className || '').toString();
            if (/(^|[\\s_-])disabled($|[\\s_-])/i.test(cls)) return false;
            const st = window.getComputedStyle(el);
            if (st && st.pointerEvents === 'none') return false;
            return true;
        }"""))
    except Exception:
        return False


def _first_enabled_button(page: Any, selectors: list[str]) -> Any | None:
    for bsel in selectors:
        try:
            locs = page.locator(bsel)
            cnt = min(locs.count(), 6)
            for idx in range(cnt):
                btn = locs.nth(idx)
                if _button_really_enabled(btn):
                    return btn
        except Exception:
            continue
    return None


def _wait_upload_done(page: Any, buttons: list[str], timeout_sec: float, on_log: Callable[[str], None]) -> bool:
    """等视频真正传完：页面不再显示上传中，且目标按钮可点，连续两次都满足才算。"""
    deadline = time.time() + timeout_sec
    stable = 0
    last_note = 0.0
    while time.time() < deadline:
        txt = _body_text(page)
        busy = any(m in txt for m in _UPLOADING_MARKERS)
        if not busy and _first_enabled_button(page, buttons) is not None:
            stable += 1
            if stable >= 2:
                return True
        else:
            stable = 0
        if time.time() - last_note > 30:
            on_log("视频仍在上传，继续等待…")
            last_note = time.time()
        time.sleep(3.0)
    return False


def _wait_success(page: Any, upload_url: str, timeout_sec: float) -> bool:
    """点了按钮后确认平台真的收下：离开上传页，或出现成功提示。"""
    base = upload_url.split("?")[0]
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        try:
            if page.is_closed():
                return False
            if base not in (page.url or ""):
                return True
        except Exception:
            return False
        if any(m in _body_text(page) for m in _SUCCESS_MARKERS):
            return True
        time.sleep(1.5)
    return False


def _upload_cover_image(
    page: Any,
    platform: str,
    cover_path: Path | None,
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """尝试自动上传差异化封面图到各创作者后台（不干扰已上传视频输入框）。"""
    if not cover_path or not cover_path.is_file():
        return False
    img_inputs = [
        "input[type='file'][accept*='image']",
        "input[type='file'][accept*='jpg']",
        "input[type='file'][accept*='png']",
    ]
    for sel in img_inputs:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0:
                loc.set_input_files(str(cover_path), timeout=5000)
                _human_pause(0.8, 1.4)
                for confirm_sel in ("button:text-is('完成')", "button:text-is('确定')", "button:has-text('确认使用')"):
                    try:
                        cb = page.locator(confirm_sel).first
                        if cb.count() > 0 and cb.is_visible(timeout=800):
                            cb.click(timeout=2000)
                            _human_pause(0.4, 0.8)
                            break
                    except Exception:
                        continue
                on_log(f"已自动上传封面图：{cover_path.name}")
                return True
        except Exception:
            continue
    return False


def _fill_hashtags_native(
    page: Any,
    platform: str,
    desc_selectors: list[str],
    tags: list[str],
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """在抖音/小红书/快手正文区用 #话题 + Enter 触发原生话题联想绑定，避免纯文本标签无流量加权。"""
    if not tags or platform == "weixin_channels":
        return False
    target_loc = None
    for sel in desc_selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1200):
                target_loc = loc
                break
        except Exception:
            continue
    if target_loc is None:
        return False
    bound = 0
    try:
        target_loc.click(timeout=2000)
        page.keyboard.press("End")
        for tag in tags:
            clean_t = str(tag).lstrip("#").strip()
            if not clean_t:
                continue
            page.keyboard.type(f" #{clean_t}", delay=25)
            _human_pause(0.45, 0.85)
            page.keyboard.press("Enter")
            _human_pause(0.25, 0.5)
            bound += 1
        if bound > 0:
            on_log(f"已通过原生话题联想绑定 {bound} 个 #标签")
            return True
    except Exception:
        return False
    return False


def _select_platform_ai_declaration(
    page: Any,
    platform: str,
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """全平台 AI 生成内容合规声明（微信视频号 / 抖音 / 小红书 / 快手），绝不误勾声明原创。"""
    if platform == "weixin_channels":
        return _select_weixin_ai_declaration(page, on_log)

    trigger_map: dict[str, tuple[str, ...]] = {
        "douyin": ("text=自主声明", "text=内容声明", "text=添加声明", "text=声明内容"),
        "xiaohongshu": ("text=内容声明", "text=自主声明", "text=作品声明", "text=添加声明"),
        "kuaishou": ("text=内容声明", "text=AI生成", "text=作品声明", "text=自主声明"),
    }
    option_kws = ("内容由AI生成", "由AI生成", "AI生成内容", "含有AI生成", "使用AI创作", "AI生成")
    opened = False
    for sel in trigger_map.get(platform, ()):
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1200):
                try:
                    loc.scroll_into_view_if_needed(timeout=1500)
                except Exception:
                    pass
                loc.click(timeout=2000)
                opened = True
                _human_pause(0.4, 0.8)
                break
        except Exception:
            continue
    for kw in option_kws:
        for opt_sel in (
            f"label:has-text('{kw}')",
            f"li:has-text('{kw}')",
            f"[role='option']:has-text('{kw}')",
            f"span:has-text('{kw}')",
        ):
            try:
                opt = page.locator(opt_sel).first
                if opt.count() > 0 and opt.is_visible(timeout=800):
                    opt.click(timeout=2000)
                    _human_pause(0.3, 0.6)
                    for csel in ("button:text-is('确定')", "button:text-is('完成')"):
                        try:
                            cb = page.locator(csel).first
                            if cb.count() > 0 and cb.is_visible(timeout=500):
                                cb.click(timeout=1500)
                                break
                        except Exception:
                            continue
                    on_log(f"已自动勾选 {PLATFORMS[platform]['name']} 合规声明「{kw}」")
                    return True
            except Exception:
                continue
    if opened:
        on_log(f"已展开 {PLATFORMS[platform]['name']} 声明区但未匹配到 AI 选项，请在发布前确认 AI 标识")
    return False


def _select_platform_collection(
    page: Any,
    platform: str,
    collection_name: str,
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """将连续剧集自动归入平台已有合集（如「调香室暗战」），拉升完播与追更连播率。"""
    cname = str(collection_name or "").strip()
    if not cname:
        return False
    triggers = (
        "text=添加到合集",
        "text=选择合集",
        "text=加入合集",
        "input[placeholder*='合集']",
        "[placeholder*='请选择合集']",
    )
    opened = False
    for sel in triggers:
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1200):
                try:
                    loc.scroll_into_view_if_needed(timeout=1500)
                except Exception:
                    pass
                loc.click(timeout=2000)
                opened = True
                _human_pause(0.4, 0.8)
                break
        except Exception:
            continue
    if not opened:
        return False
    for opt_sel in (f"li:has-text('{cname}')", f"[role='option']:has-text('{cname}')", f"span:has-text('{cname}')"):
        try:
            opt = page.locator(opt_sel).first
            if opt.count() > 0 and opt.is_visible(timeout=1000):
                opt.click(timeout=2000)
                _human_pause(0.3, 0.6)
                on_log(f"已自动关联平台合集：{cname}")
                return True
        except Exception:
            continue
    on_log(f"未在下拉列表中找到合集「{cname}」，请确认平台后台已创建该合集")
    return False


def _fill_platform_schedule(
    page: Any,
    platform: str,
    scheduled_at: str,
    on_log: Callable[[str], None] = lambda _m: None,
) -> bool:
    """当任务配置了 scheduled_at 时，自动勾选平台「定时发布」并填入格式化日期时间。"""
    ts = _parse_schedule_ts(scheduled_at)
    if not ts:
        return False
    dt_str = datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    toggled = False
    for sel in ("label:has-text('定时发布')", "span:text-is('定时发布')", "text=定时发表", "text=定时发布"):
        try:
            loc = page.locator(sel).first
            if loc.count() > 0 and loc.is_visible(timeout=1200):
                try:
                    loc.scroll_into_view_if_needed(timeout=1500)
                except Exception:
                    pass
                loc.click(timeout=2000)
                toggled = True
                _human_pause(0.5, 0.9)
                break
        except Exception:
            continue
    if not toggled:
        return False
    for inp_sel in (
        "input[placeholder*='日期']",
        "input[placeholder*='时间']",
        "input[placeholder*='选择发布时间']",
        "input[placeholder*='定时']",
    ):
        try:
            inp = page.locator(inp_sel).first
            if inp.count() > 0 and inp.is_visible(timeout=1200):
                inp.click(timeout=1500)
                inp.fill(dt_str, timeout=2500)
                page.keyboard.press("Enter")
                _human_pause(0.3, 0.6)
                on_log(f"已填入平台定时发布时间：{dt_str}")
                return True
        except Exception:
            continue
    on_log(f"已开启定时发布开关，但未能自动写入时间 {dt_str}，请在发布前核对")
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
    """使用本机真实可见 Chrome (优先 Patchright，自动回退 Playwright) 自动填表上传，遇登录/验证码主动暂停等待用户亲自处理（绝不绕过任何风控或验证码）。"""
    if not _has_playwright():
        raise RuntimeError("本机未安装 playwright/patchright，请先在 Mac 运行 pip install patchright 或 pip install playwright")
    sync_playwright, browser_engine = _load_sync_playwright()

    meta = PLATFORMS[platform]
    sels = _PLATFORM_SELECTORS[platform]
    pdir = profile_dir_for(platform, profiles_root)
    mode = str(job.get("mode") or "draft").strip().lower()
    # 默认向后兼容：未传 auto_submit 时 publish 模式在无风控弹窗下直接点击提交；显式传 auto_submit=False 则在点击前暂停由用户复核
    auto_submit = bool(job.get("auto_submit", True))
    collection_name = str(job.get("collection_name") or "").strip()
    scheduled_at = str(job.get("scheduled_at") or "").strip()
    title = str(job.get("title") or "")[: meta["max_title"]]
    raw_desc = str(job.get("description") or "").strip()
    tags = list(job.get("tags") or [])[: meta["max_tags"]]
    if platform == "weixin_channels":
        title, raw_desc, tags, removed_tags = sanitize_weixin_copy(
            title,
            raw_desc,
            job.get("tags") or [],
            max_title=meta["max_title"],
            max_desc=meta["max_desc"],
            max_tags=meta["max_tags"],
        )
        if removed_tags:
            on_log(f"视频号防限流校验：已自动剔除易触发短剧限流的高敏话题 {' '.join('#' + t for t in removed_tags)}")
    tags_suffix = (" " + " ".join(f"#{t}" for t in tags)) if (tags and platform == "weixin_channels") else ""
    full_desc = (raw_desc + tags_suffix).strip()[: meta["max_desc"]]

    shot_path = pdir / f"last_publish_{job.get('id', 'job')}.png"
    on_log(f"正在本机启动可见 Chrome ({browser_engine}) 打开 {meta['name']} 官方创作者后台…")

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
            _human_pause(2.0, 3.0)

            # 1) 若需要扫码登录或平台安全验证，暂停等待用户在可见 Chrome 中亲自完成
            blocker = _page_has_challenge_or_login(page, platform)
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
                    if not _page_has_challenge_or_login(page, platform):
                        break
                    time.sleep(2.0)
                if _page_has_challenge_or_login(page, platform):
                    raise RuntimeError(f"等待用户在可见 Chrome 完成 {meta['name']} 登录/验证超时 (180s)")
                if meta["upload_url"].split("?")[0] not in (page.url or ""):
                    page.goto(meta["upload_url"], wait_until="domcontentloaded", timeout=45_000)
                    _human_pause(2.0, 3.0)

            # 确认登录有效后补齐 login_ok.json
            if not (pdir / "login_ok.json").is_file():
                (pdir / "login_ok.json").write_text(
                    json.dumps({"platform": platform, "url": page.url, "ts": time.time()}, ensure_ascii=False),
                    encoding="utf-8",
                )

            # 1.5) 部分平台（如微信视频号）直达 upload_url 会先落在首页，需等 SPA 渲染后点击「发表视频」才加载上传表单
            if sels.get("entry_buttons"):
                entry_deadline = time.time() + 15.0
                while time.time() < entry_deadline:
                    if page.locator(sels["file_input"]).count() > 0:
                        break
                    entry_btn = _first_enabled_button(page, sels["entry_buttons"])
                    if entry_btn is not None:
                        on_log(f"点击入口按钮进入 {meta['name']} 视频上传表单…")
                        entry_btn.click(timeout=5000)
                        _human_pause(3.0, 4.0)
                        break
                    time.sleep(1.0)

            # 2) 上传差异化去重视频
            on_status("uploading", f"正在上传视频至 {meta['name']} ({video_path.name})…")
            on_log(f"定位上传输入框并选择视频：{video_path.name}")
            file_loc = page.locator(sels["file_input"]).first
            file_loc.wait_for(state="attached", timeout=30_000)
            file_loc.set_input_files(str(video_path))
            _human_pause(3.5, 4.5)

            # 2.5) 自动上传差异化封面图
            if cover_path and cover_path.is_file():
                _upload_cover_image(page, platform, cover_path, on_log)

            # 3) 填入标题、简介与原生 #话题绑定
            fill_title = _sanitize_weixin_short_title(title) if platform == "weixin_channels" else title
            if platform == "weixin_channels" and title and title not in full_desc:
                full_desc = f"{title}\n{full_desc}".strip()[: meta["max_desc"]]
            if platform == "weixin_channels" and tags and not full_desc.endswith(" "):
                full_desc = full_desc + " "
            if fill_title and _fill_first_matching(page, sels["title_inputs"], fill_title):
                on_log(f"已填入标题：{fill_title}")
                _human_pause(0.4, 0.8)
            if full_desc and _fill_first_matching(page, sels["desc_inputs"], full_desc):
                on_log(f"已填入简介正文")
                _human_pause(0.4, 0.8)
            if tags and platform != "weixin_channels":
                if not _fill_hashtags_native(page, platform, sels["desc_inputs"], tags, on_log):
                    fallback_tags = " " + " ".join(f"#{t}" for t in tags)
                    _fill_first_matching(page, sels["desc_inputs"], (full_desc + fallback_tags).strip()[: meta["max_desc"]])
                    on_log(f"已以文本方式填入 {len(tags)} 个话题标签")
            _human_pause(0.8, 1.3)

            # 3.5) 全平台 AI 生成内容合规声明（绝不误勾声明原创）
            _select_platform_ai_declaration(page, platform, on_log)
            _human_pause(0.4, 0.8)

            # 3.6) 连续剧自动关联平台合集 + 原生定时发布时间填充
            if collection_name:
                _select_platform_collection(page, platform, collection_name, on_log)
                _human_pause(0.4, 0.8)
            if scheduled_at:
                _fill_platform_schedule(page, platform, scheduled_at, on_log)
                _human_pause(0.4, 0.8)

            # 4) 二次检测是否有弹窗验证（绝不尝试绕过验证码/短信风控）
            if _page_has_challenge_or_login(page, platform):
                msg = f"{meta['name']} 弹出安全校验，请在可见 Chrome 中亲自完成"
                on_status("awaiting_user", msg)
                on_log(msg)
                deadline = time.time() + 180
                while time.time() < deadline and _page_has_challenge_or_login(page, platform):
                    time.sleep(2.0)
                on_status("uploading", "安全校验已通过，继续")

            # 5) 等视频真正传完再点存草稿/发布（大文件要几分钟，按钮在传完前不可点）
            btn_list = sels["draft_buttons"] if mode == "draft" else sels["publish_buttons"]
            action = "保存草稿" if mode == "draft" else "发布"
            size_mb = max(1, video_path.stat().st_size // (1024 * 1024))
            upload_wait = min(3600.0, 180.0 + size_mb * 6.0)
            ready = _wait_upload_done(page, btn_list, upload_wait, on_log)
            clicked = False
            manual_review_pause = (mode == "publish" and not auto_submit)
            if ready and not manual_review_pause:
                # 点击前再做一次安全挑战检查，确保无弹窗拦截
                if not _page_has_challenge_or_login(page, platform):
                    btn = _first_enabled_button(page, btn_list)
                    if btn is not None:
                        try:
                            btn.click(timeout=3000)
                            clicked = True
                            on_log(f"已自动点击「{action}」按钮")
                        except Exception as ce:
                            on_log(f"点击「{action}」失败：{ce}")
            confirmed = clicked and _wait_success(page, meta["upload_url"], 25.0)

            if not confirmed:
                if manual_review_pause and ready:
                    why = "已自动填完视频/封面/文案/标签/AI声明（半自动复核模式，未勾选自动提交）"
                else:
                    why = "上传未在预期时间内完成" if not ready else (f"没找到可点的「{action}」按钮" if not clicked else "点了按钮但没看到平台的成功提示")
                msg = f"{meta['name']}：{why}，请在 Mac 弹出的 Chrome 窗口里检查并手动{action}（10 分钟内）"
                on_status("awaiting_user", msg)
                confirmed = _wait_success(page, meta["upload_url"], 600.0)
                if confirmed:
                    on_log(f"检测到已在窗口里完成{action}")

            try:
                page.screenshot(path=str(shot_path))
            except Exception:
                pass

            if not confirmed:
                raise RuntimeError(
                    f"{meta['name']} 未确认{action}成功（截图 {shot_path.name}）；重推前请先到创作者后台核对，避免重复发布"
                )
            final_status = "draft_saved" if mode == "draft" else "published"
            note = (
                "已上传并填好文案存为草稿，可在创作者后台复核后发布"
                if final_status == "draft_saved"
                else "已提交发布，请在创作者后台查看审核状态"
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
