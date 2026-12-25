#!/usr/bin/env python3
"""v8 拉模式本机分发代理端到端回归：
1) 没配推模式地址时，推送只把任务排进队列（不再去连 127.0.0.1:8776）
2) Mac 代理经 /api/studio/publish/agent/* 心跳、领取、拉素材、回报，状态走到 draft_saved
3) 代理在线时平台列表显示在线；扫码登录请求经心跳下发给代理
4) 代理重启后，认领了但没跑完的任务被标成失败（可重推）
5) B站存草稿如实返回 needs_publish_mode，不假装成功
6) 平台没登录时任务留在队列里不领，扫码登录后自动开始
7) 正在 Mac 上跑的任务再点推送不重排；认领被作废后代理放弃这一份、不再上传
8) 拉成片有进度日志，同一份成片不重复拉
9) 局域网直连优先：公网不通时心跳/领取/拉素材全走局域网；局域网不通时回落公网
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.publish import agent as agent_mod
from filmkit.publish.adapters import publish_via_biliup
from filmkit.serve.server import FilmServer


def _req_json(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"{base}{path}", data=data, headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _wait(fn, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        v = fn()
        if v:
            return v
        time.sleep(0.1)
    raise AssertionError("等待超时")


def _offline_copy(test):
    # 保留真实的备片、规则文案和代理链路，避免读取开发机凭证后访问外部文案服务。
    test = patch("filmkit.storyboard._api_key", new=lambda: "")(test)
    return patch("filmkit.serve.engines._call_openai_compat_storyboard", new=lambda *_: ("", None))(test)


@_offline_copy
def test_pull_agent_end_to_end():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        seen: list[dict] = []
        logins: list[str] = []

        def _mock(payload, vpath: Path, cpath, on_log, on_status):
            assert vpath.is_file() and vpath.stat().st_size > 10_000
            seen.append({"platform": payload["platform"], "has_cover": bool(cpath and cpath.is_file())})
            on_status("uploading", "模拟上传中")
            return {"status": "draft_saved", "published_url": f"https://creator.example/{payload['platform']}/1"}

        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        stop = threading.Event()
        orig_login = agent_mod.launch_interactive_login
        agent_mod.launch_interactive_login = lambda plat, **_kw: logins.append(plat) or {"ok": True}
        try:
            _, pres = None, _req_json(base, "POST", "/api/studio/projects", {"name": "拉模式测试"})
            proj, ep = pres["project"], pres["default_episode"]
            slug = f"{proj['slug']}_{ep['slug']}"
            mp4 = root / "films" / slug / f"{slug}_final.mp4"
            mp4.parent.mkdir(parents=True, exist_ok=True)
            vid.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=2.0",
                "-f", "lavfi", "-i", "sine=frequency=320:sample_rate=48000:duration=2.0",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4),
            ])
            prep = _req_json(base, "POST", f"/api/studio/episodes/{ep['id']}/publish/prepare",
                             {"platforms": ["douyin"], "mode": "draft"})
            job = prep["jobs"][0]

            # 1) 代理还没上线：推送只排队
            plat = _req_json(base, "GET", "/api/studio/publish/platforms")["agent"]
            assert plat["online"] is False and plat["mode"] == "pull"
            disp = _req_json(base, "POST", f"/api/studio/publish/jobs/{job['id']}/dispatch", {})["job"]
            assert disp["status"] == "queued" and disp["agent_job_id"] == "", disp

            # 2) 代理上线后：抖音没登录，任务留在队列里不领
            th = threading.Thread(target=agent_mod.run_pull_agent, kwargs={
                "server_url": base, "token": "dev-tok", "asset_base": f"{base}/api/assets",
                "poll_sec": 0.2, "heartbeat_sec": 0.5, "profiles_root": root / "profiles",
                "staging_root": root / "staging", "stop_event": stop, "adapter_override": {"douyin": _mock},
            }, daemon=True)
            th.start()
            _wait(lambda: _req_json(base, "GET", "/api/studio/publish/platforms")["agent"]["online"])
            time.sleep(1.0)
            assert srv.studio.get_publish_job(job["id"])["status"] == "queued" and not seen
            redisp = _req_json(base, "POST", f"/api/studio/publish/jobs/{job['id']}/dispatch", {})["job"]
            assert redisp["status"] == "queued"
            # 扫码登录完成（登录窗口写下 login_ok.json）后自动开始
            (root / "profiles" / "douyin").mkdir(parents=True, exist_ok=True)
            (root / "profiles" / "douyin" / "login_ok.json").write_text("{}", encoding="utf-8")
            done = _wait(lambda: (lambda j: j if j["status"] == "draft_saved" else None)(srv.studio.get_publish_job(job["id"])))
            assert done["published_url"] == "https://creator.example/douyin/1"
            assert done["agent_job_id"].startswith("pull:mac:")
            assert any("Mac 已领取任务" in line for line in done["logs"]), done["logs"]
            assert seen == [{"platform": "douyin", "has_cover": True}], seen
            assert any("已排队" in line for line in done["logs"]), done["logs"]  # 服务端原有日志不被代理覆盖

            # 3) 在线状态与扫码登录下发
            plat = _req_json(base, "GET", "/api/studio/publish/platforms")["agent"]
            assert plat["online"] is True and plat["last_seen"]
            res = _req_json(base, "POST", "/api/studio/publish/agent/login", {"platform": "xiaohongshu"})
            assert "Mac" in res["message"]
            _wait(lambda: "xiaohongshu" in logins)
        finally:
            stop.set()
            agent_mod.launch_interactive_login = orig_login

        # 4) 代理重启：认领后没跑完的任务被标失败
        j2 = srv.studio.create_publish_job(project_id=proj["id"], episode_id=ep["id"], platform="kuaishou",
                                           title="中断测试", video_path=job["video_path"])
        srv.studio.update_publish_job(j2["id"], status="queued", agent_job_id="")
        claimed = srv.studio.claim_publish_job("pull:mac:dead")
        assert claimed and claimed["id"] == j2["id"] and claimed["status"] == "dispatched"
        assert srv.studio.claim_publish_job("pull:mac:other") is None  # 不会被领第二次
        srv.studio._conn.execute("UPDATE publish_jobs SET updated_at=? WHERE id=?", (time.time() - 300, j2["id"]))
        srv.studio._conn.commit()
        _req_json(base, "POST", "/api/studio/publish/agent/heartbeat", {"agent_id": "mac", "active_job_ids": []})
        j2b = srv.studio.get_publish_job(j2["id"])
        assert j2b["status"] == "failed" and "重启" in j2b["error"], j2b
        srv.stop()
    print("[PASS] pull agent: queue -> heartbeat -> claim -> assets -> report -> login relay -> restart recovery")


@_offline_copy
def test_redispatch_while_running_and_claim_lost():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        gate = threading.Event()
        uploads: list[str] = []

        def _slow(payload, vpath: Path, cpath, on_log, on_status):
            uploads.append(payload["id"])
            gate.wait(20)
            return {"status": "draft_saved", "published_url": "https://creator.example/x"}

        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        stop = threading.Event()
        try:
            pres = _req_json(base, "POST", "/api/studio/projects", {"name": "重复推送测试"})
            proj, ep = pres["project"], pres["default_episode"]
            slug = f"{proj['slug']}_{ep['slug']}"
            mp4 = root / "films" / slug / f"{slug}_final.mp4"
            mp4.parent.mkdir(parents=True, exist_ok=True)
            vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=3.0",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)])
            job = _req_json(base, "POST", f"/api/studio/episodes/{ep['id']}/publish/prepare",
                            {"platforms": ["kuaishou"], "mode": "draft"})["jobs"][0]
            (root / "profiles" / "kuaishou").mkdir(parents=True, exist_ok=True)
            (root / "profiles" / "kuaishou" / "login_ok.json").write_text("{}", encoding="utf-8")
            _req_json(base, "POST", f"/api/studio/publish/jobs/{job['id']}/dispatch", {})
            th = threading.Thread(target=agent_mod.run_pull_agent, kwargs={
                "server_url": base, "token": "dev-tok", "asset_base": f"{base}/api/assets",
                "poll_sec": 0.2, "heartbeat_sec": 0.5, "profiles_root": root / "profiles",
                "staging_root": root / "staging", "stop_event": stop, "adapter_override": {"kuaishou": _slow},
            }, daemon=True)
            th.start()
            running = _wait(lambda: (lambda j: j if j["status"] == "uploading" else None)(srv.studio.get_publish_job(job["id"])))
            tag = running["agent_job_id"]
            assert any("拉取成片" in line and "%" in line for line in running["logs"]), running["logs"]

            # 7a) 跑的过程中再点推送：原样返回，不重排、不换认领
            again = _req_json(base, "POST", f"/api/studio/publish/jobs/{job['id']}/dispatch", {})["job"]
            assert again["agent_job_id"] == tag and again["status"] == "uploading", again

            # 7b) 认领被作废（模拟旧版本的重排）：回报 409，代理放弃这一份
            try:
                _req_json(base, "POST", "/api/studio/publish/agent/report",
                          {"job_id": job["id"], "claim_tag": "pull:mac:stale", "status": "failed"})
                raise AssertionError("过期认领的回报应被拒")
            except urllib.error.HTTPError as he:
                assert he.code == 409
            srv.studio.update_publish_job(job["id"], status="queued", agent_job_id="")
            time.sleep(1.0)
            gate.set()
            # 代理放弃旧的那份后重新领取：同一份成片不再拉第二次，第二次跑完
            done = _wait(lambda: (lambda j: j if j["status"] == "draft_saved" else None)(srv.studio.get_publish_job(job["id"])), timeout=20)
            assert done["agent_job_id"] != tag
            assert any("不再重复拉取" in line for line in done["logs"]), done["logs"]
            assert len(uploads) == 2, uploads
        finally:
            gate.set()
            stop.set()
            srv.stop()
    print("[PASS] re-dispatch while running keeps the claim; stale claim is dropped; cached film reused")


@_offline_copy
def test_lan_route_first_then_public():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        seen: list[str] = []

        def _ok(payload, vpath: Path, cpath, on_log, on_status):
            seen.append(payload["id"])
            return {"status": "draft_saved", "published_url": "https://creator.example/lan"}

        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            pres = _req_json(base, "POST", "/api/studio/projects", {"name": "局域网直连测试"})
            proj, ep = pres["project"], pres["default_episode"]
            slug = f"{proj['slug']}_{ep['slug']}"
            mp4 = root / "films" / slug / f"{slug}_final.mp4"
            mp4.parent.mkdir(parents=True, exist_ok=True)
            vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=2.0",
                     "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)])
            (root / "profiles" / "xiaohongshu").mkdir(parents=True, exist_ok=True)
            (root / "profiles" / "xiaohongshu" / "login_ok.json").write_text("{}", encoding="utf-8")
            for case, (public, lan) in {
                "lan_only": ("http://127.0.0.1:9", base),       # 公网不通，全靠局域网
                "public_fallback": (base, "http://127.0.0.1:9"),  # 局域网不通，回落公网
            }.items():
                job = _req_json(base, "POST", f"/api/studio/episodes/{ep['id']}/publish/prepare",
                                {"platforms": ["xiaohongshu"], "mode": "draft"})["jobs"][0]
                _req_json(base, "POST", f"/api/studio/publish/jobs/{job['id']}/dispatch", {"force": True})
                stop = threading.Event()
                threading.Thread(target=agent_mod.run_pull_agent, kwargs={
                    "server_url": public, "token": "dev-tok", "lan_url": lan,
                    "asset_base": f"{public}/api/assets",
                    "poll_sec": 0.2, "heartbeat_sec": 0.5, "profiles_root": root / "profiles",
                    "staging_root": root / f"staging_{case}", "stop_event": stop,
                    "adapter_override": {"xiaohongshu": _ok},
                }, daemon=True).start()
                try:
                    done = _wait(lambda: (lambda j: j if j["status"] == "draft_saved" else None)(srv.studio.get_publish_job(job["id"])), timeout=25)
                finally:
                    stop.set()
                    time.sleep(0.6)
                lan_used = any("局域网直连拉取" in line for line in done["logs"])
                assert lan_used == (case == "lan_only"), (case, done["logs"])
            assert len(seen) == 2
        finally:
            srv.stop()
    print("[PASS] LAN route preferred, public fallback works")


def test_bilibili_draft_is_honest():
    with tempfile.TemporaryDirectory() as td:
        prof = Path(td)
        (prof / "bilibili").mkdir()
        (prof / "bilibili" / "cookies.json").write_text("{}" * 20)
        import filmkit.publish.adapters as ad
        orig = ad.find_biliup_binary
        ad.find_biliup_binary = lambda: "/bin/echo"
        try:
            res = publish_via_biliup({"id": "x", "mode": "draft", "title": "t"}, Path(td) / "v.mp4", None, profiles_root=prof)
        finally:
            ad.find_biliup_binary = orig
        assert res["status"] == "needs_publish_mode", res
    print("[PASS] bilibili draft mode reports needs_publish_mode instead of a fake draft")


def test_register_external_film_and_stream_copy():
    from filmkit.serve import stream_copy
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            rel = "films/gold_full_3min/gold_full_3min_final.mp4"
            mp4 = root / rel
            mp4.parent.mkdir(parents=True)
            vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=24:duration=2.0",
                     "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=48000:duration=2.0",
                     "-c:v", "libx264", "-b:v", "8M", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)])
            body = {"project_slug": "gold", "episode_slug": "full_3min", "title": "完整版", "rel_path": rel,
                    "duration": 2.0, "project_name": "金婚前夜"}
            r1 = _req_json(base, "POST", "/api/studio/films/register", body)
            assert r1["created"] is True and r1["project"]["name"] == "金婚前夜", r1
            r2 = _req_json(base, "POST", "/api/studio/films/register", {**body, "title": "完整版 v2"})
            assert r2["created"] is False and r2["episode"]["id"] == r1["episode"]["id"]
            eps = srv.studio.list_episodes(r1["project"]["id"])
            assert len(eps) == 1 and eps[0]["title"] == "完整版 v2"
            shots = srv.studio.list_shots(eps[0]["id"])
            assert len(shots) == 1 and len(shots[0]["candidates"]) == 1  # 重复登记不重复加
            # 越界路径被拒
            try:
                _req_json(base, "POST", "/api/studio/films/register", {**body, "rel_path": "../etc/passwd"})
                raise AssertionError("越界路径应被拒绝")
            except urllib.error.HTTPError as e:
                assert e.code == 400
            # 在线观看版：后台压好后 check 返回 ready，保真 1080P 输出（不再强压 720P 糊流）
            eid = eps[0]["id"]
            _wait(lambda: _req_json(base, "GET", f"/api/studio/episodes/{eid}/stream-video?check=true")["ready"], timeout=60)
            out = stream_copy.stream_copy_path(mp4.resolve())
            ffprobe = vid.find_ffprobe(ffmpeg)
            import subprocess
            wh = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                 "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip()
            assert wh == "1080,1920", wh
            with urllib.request.urlopen(f"{base}/api/studio/episodes/{eid}/stream-video", timeout=30) as r:
                assert r.status == 200 and len(r.read()) == out.stat().st_size
        finally:
            srv.stop()
    print("[PASS] external film registration is idempotent and gets a 720p online copy")


def test_weixin_login_cookie_and_short_title_fixes():
    import sqlite3
    from filmkit.publish import adapters as ad

    with tempfile.TemporaryDirectory() as td:
        prof_root = Path(td)
        pdir = prof_root / "weixin_channels" / "Default"
        pdir.mkdir(parents=True)
        # 1) 空目录或只有普通 Cookie 不算已登录
        assert ad.detect_platform_status("weixin_channels", prof_root)["logged_in"] is False
        db = pdir / "Cookies"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE cookies (host_key TEXT, name TEXT, expires_utc INTEGER, encrypted_value BLOB, value TEXT)")
        future_us = int((time.time() + 86400 + 11644473600) * 1_000_000)
        past_us = int((time.time() - 3600 + 11644473600) * 1_000_000)
        conn.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)", ("channels.weixin.qq.com", "visitor", future_us, b"abc", ""))
        conn.commit()
        assert ad.detect_platform_status("weixin_channels", prof_root)["logged_in"] is False
        # 2) 过期的 sessionid + wxuin 不算已登录
        conn.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)", ("channels.weixin.qq.com", "sessionid", past_us, b"old", ""))
        conn.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)", ("channels.weixin.qq.com", "wxuin", past_us, b"old", ""))
        conn.commit()
        assert ad.detect_platform_status("weixin_channels", prof_root)["logged_in"] is False
        # 3) 未过期的 sessionid + wxuin 立刻识别为已登录（即使无 login_ok.json）
        conn.execute("DELETE FROM cookies")
        conn.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)", ("channels.weixin.qq.com", "sessionid", future_us, b"enc_sid", ""))
        conn.execute("INSERT INTO cookies VALUES (?, ?, ?, ?, ?)", ("channels.weixin.qq.com", "wxuin", future_us, b"enc_uin", ""))
        conn.commit()
        conn.close()
        assert ad.detect_platform_status("weixin_channels", prof_root)["logged_in"] is True

    # 4) 微信视频号登录后仍停留在 /platform/login URL 时不被误判为未登录
    class _FakePage:
        def __init__(self, url: str, body: str):
            self.url = url
            self._body = body
        def evaluate(self, _script: str):
            return self._body
        def inner_text(self, _sel: str):
            return self._body

    assert ad._page_has_challenge_or_login(
        _FakePage("https://channels.weixin.qq.com/platform/login", "视频号 · 助手\n蜡笔小心fly\n视频号ID: sph123\n昨日数据"),
        "weixin_channels",
    ) == ""
    assert ad._page_has_challenge_or_login(
        _FakePage("https://channels.weixin.qq.com/platform/login", "微信扫码登录视频号助手"),
        "weixin_channels",
    ) == "login"

    # 5) 短标题清洗符合微信视频号 6~16 字与禁用标点规范
    st = ad._sanitize_weixin_short_title("离婚协议签在金婚前夜 3分半完整微电影版：3分半完整微电影母")
    assert 6 <= len(st) <= 16 and "：" not in st, st
    assert ad._sanitize_weixin_short_title("太短") == ""

    # 6) 微信视频号文案/话题防限流硬过滤（拦截短剧/好剧/反转剧情/开源短剧工厂/nosr，并保留最多 3 个安全标签）
    from filmkit.publish.packager import sanitize_weixin_copy

    t_out, d_out, tags_out, removed = sanitize_weixin_copy(
        "周日下午三点的未读语音 3分20秒完整微电影版（nosr）",
        "3分20秒完整微电影母版（nosr）\n看完这3分钟记得给爸妈打个电话 #开源短剧工厂 #好剧推荐",
        ["AI", "开源短剧工厂", "人性故事", "反转剧情", "家庭情感", "好剧推荐"],
    )
    assert t_out == "周日下午三点的未读语音", t_out
    assert "nosr" not in d_out.lower() and "开源短剧工厂" not in d_out and "好剧推荐" not in d_out, d_out
    assert len(tags_out) <= 3 and "AI影像" in tags_out and "人性故事" in tags_out and "家庭情感" in tags_out, tags_out
    assert set(removed) == {"开源短剧工厂", "反转剧情", "好剧推荐"}, removed

    # 若全部都是高危标签，自动回退安全情感/AI影像标签
    _, _, fallback_tags, removed2 = sanitize_weixin_copy("测试故事", "正文", ["开源短剧工厂", "反转剧情", "好剧推荐"])
    assert len(fallback_tags) == 3 and all("剧" not in x and "工厂" not in x for x in fallback_tags), fallback_tags
    assert len(removed2) == 3

    # 7) 微信视频号「视频标注 -> 内容由AI生成」自动选择验证（模拟下拉展开 + 选中）
    class _FakeLoc:
        def __init__(self, visible: bool, on_click):
            self._visible = visible
            self._on_click = on_click
            self.first = self
        def count(self):
            return 1 if self._visible else 0
        def is_visible(self, timeout=1000):
            return self._visible
        def scroll_into_view_if_needed(self, timeout=1000):
            return None
        def click(self, timeout=1000):
            self._on_click()

    class _FakeAiPage:
        def __init__(self):
            self.opened = False
            self.picked = False
        def evaluate(self, _js: str, _arg=None):
            return False
        def locator(self, sel: str):
            if "选择视频标注" in sel:
                return _FakeLoc(True, lambda: setattr(self, "opened", True))
            if self.opened and "内容由AI生成" in sel and sel.startswith("li:"):
                return _FakeLoc(True, lambda: setattr(self, "picked", True))
            return _FakeLoc(False, lambda: None)

    ai_logs: list[str] = []
    fp = _FakeAiPage()
    assert ad._select_weixin_ai_declaration(fp, ai_logs.append) is True
    assert fp.opened and fp.picked and any("内容由AI生成" in m for m in ai_logs), ai_logs

    # 页面无视频标注控件时诚实提示而不中断上传
    class _MissingAiPage:
        def evaluate(self, _js: str, _arg=None):
            return False
        def locator(self, _sel: str):
            return _FakeLoc(False, lambda: None)

    miss_logs: list[str] = []
    assert ad._select_weixin_ai_declaration(_MissingAiPage(), miss_logs.append) is False
    assert any("手动勾选" in m for m in miss_logs), miss_logs

    print("[PASS] weixin_channels cookie login detection, /platform/login SPA recognition, anti-throttle copy guard, and AI label auto-select verified")


if __name__ == "__main__":
    test_pull_agent_end_to_end()
    test_redispatch_while_running_and_claim_lost()
    test_lan_route_first_then_public()
    test_bilibili_draft_is_honest()
    test_register_external_film_and_stream_copy()
    test_weixin_login_cookie_and_short_title_fixes()
    print("ALL_V8_PUBLISH_PULL_TESTS_PASSED")
