#!/usr/bin/env python3
"""v8 拉模式本机分发代理端到端回归：
1) 没配推模式地址时，推送只把任务排进队列（不再去连 127.0.0.1:8776）
2) Mac 代理经 /api/studio/publish/agent/* 心跳、领取、拉素材、回报，状态走到 draft_saved
3) 代理在线时平台列表显示在线；扫码登录请求经心跳下发给代理
4) 代理重启后，认领了但没跑完的任务被标成失败（可重推）
5) B站存草稿如实返回 needs_publish_mode，不假装成功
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

            # 2) 代理上线后领取并跑完
            th = threading.Thread(target=agent_mod.run_pull_agent, kwargs={
                "server_url": base, "token": "dev-tok", "asset_base": f"{base}/api/assets",
                "poll_sec": 0.2, "heartbeat_sec": 0.5, "profiles_root": root / "profiles",
                "staging_root": root / "staging", "stop_event": stop, "adapter_override": {"douyin": _mock},
            }, daemon=True)
            th.start()
            done = _wait(lambda: (lambda j: j if j["status"] == "draft_saved" else None)(srv.studio.get_publish_job(job["id"])))
            assert done["published_url"] == "https://creator.example/douyin/1"
            assert done["agent_job_id"].startswith("pull:mac:")
            assert any("Mac 已领取任务" in line for line in done["logs"]), done["logs"]
            assert seen == [{"platform": "douyin", "has_cover": True}], seen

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
            # 在线观看版：后台压好后 check 返回 ready，短边 720
            eid = eps[0]["id"]
            _wait(lambda: _req_json(base, "GET", f"/api/studio/episodes/{eid}/stream-video?check=true")["ready"], timeout=60)
            out = stream_copy.stream_copy_path(mp4.resolve())
            ffprobe = vid.find_ffprobe(ffmpeg)
            import subprocess
            wh = subprocess.run([ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                                 "-of", "csv=p=0", str(out)], capture_output=True, text=True).stdout.strip()
            assert wh == "720,1280", wh
            with urllib.request.urlopen(f"{base}/api/studio/episodes/{eid}/stream-video", timeout=30) as r:
                assert r.status == 200 and len(r.read()) == out.stat().st_size
        finally:
            srv.stop()
    print("[PASS] external film registration is idempotent and gets a 720p online copy")


if __name__ == "__main__":
    test_pull_agent_end_to_end()
    test_bilibili_draft_is_honest()
    test_register_external_film_and_stream_copy()
    print("ALL_V8_PUBLISH_PULL_TESTS_PASSED")
