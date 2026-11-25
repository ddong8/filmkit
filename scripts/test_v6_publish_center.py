#!/usr/bin/env python3
"""v6 多平台视频分发中心端到端回归测试：
1) 封面抽帧 (3张) + FFmpeg 无损去重重封（验证跨平台 MP4 SHA-256 完全不同且均可正常播放）
2) 多平台差异化文案生成（含字数上限与视频号去分集词）
3) Studio HTTP API 全闭环：prepare -> 编辑文案 -> 下载 ZIP 验证 -> 真实本机 Agent HTTP 派发与鉴权 -> sync 同步状态 -> 重复分发 HTTP 409 防重保护 -> Token 脱敏保护
"""
from __future__ import annotations

import io
import json
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.publish.agent import create_publisher_app
from filmkit.publish.packager import (
    _fallback_platform_copy,
    dedup_remux_video,
    extract_cover_candidates,
    generate_platform_copy,
)
from filmkit.serve.server import FilmServer


def _req(base: str, method: str, path: str, body=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read()


def _req_json(base: str, method: str, path: str, body=None):
    st, raw = _req(base, method, path, body=body)
    return st, json.loads(raw.decode("utf-8"))


def _req_err(base: str, method: str, path: str, body=None):
    try:
        st, raw = _req(base, method, path, body=body)
        return st, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"detail": raw}


def test_packager_dedup_covers_and_copy():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        src = work / "master.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=4.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src),
        ])
        covers = extract_cover_candidates(src, work / "covers", ffmpeg=ffmpeg, ffprobe=ffprobe, count=3)
        assert len(covers) == 3 and all(c.stat().st_size > 1024 for c in covers)

        hashes = {}
        for pid in ("weixin_channels", "douyin", "xiaohongshu"):
            out_mp4 = work / f"{pid}.mp4"
            info = dedup_remux_video(
                src, out_mp4, pid, "notary_ep01",
                ffmpeg=ffmpeg, ffprobe=ffprobe, enable_dedup=True,
            )
            assert info["size_bytes"] > 10_000 and info["duration"] >= 3.5
            hashes[pid] = info["sha256"]
            # 容器元数据净身校验：绝不得残留 filmkit / ep01 / 平台标识
            import subprocess
            meta_json = json.loads(subprocess.check_output(
                [ffprobe, "-v", "error", "-show_format", "-of", "json", str(out_mp4)], text=True
            ))
            tags_str = json.dumps((meta_json.get("format") or {}).get("tags") or {}, ensure_ascii=False).lower()
            assert "filmkit" not in tags_str and "ep01" not in tags_str and pid not in tags_str, tags_str
        assert len(set(hashes.values())) == 3, f"Per-platform dedup hashes must be unique: {hashes}"

        # 视频号短标题智能分句边界截断校验（不得拦腰截成半句话）
        from filmkit.publish.adapters import _sanitize_weixin_short_title
        st_full = _sanitize_weixin_short_title("家宴被二姑催婚，我掏出相亲供应商招标书现场打分")
        assert st_full == "家宴被二姑催婚", f"Unexpected truncated short title: {st_full!r}"
        st_ok = _sanitize_weixin_short_title("二姑催婚我掏招标书，亲妈拍200块")
        assert 6 <= len(st_ok) <= 16 and "亲妈" not in st_ok, st_ok

        copies = generate_platform_copy(
            {"name": "上午十点的公证处"},
            {"title": "第1集 完整微电影", "story_text": "公证员当众拆开遗嘱，揭穿贪婪兄嫂的谎言。"},
            [{"dialogue": "沈清岚：现在上午十点整，正式拆封公证遗嘱。"}],
            ["weixin_channels", "douyin", "xiaohongshu", "bilibili"],
            {"llm_provider": "openai_compat", "llm_base_url": "", "llm_api_key": ""},
        )
        assert len(copies) == 4
        assert len(copies["xiaohongshu"]["title"]) <= 20
        assert "第1集" not in copies["weixin_channels"]["title"]
        assert "微电影" not in copies["weixin_channels"]["title"]
        assert len(copies["weixin_channels"]["tags"]) <= 3
        for forbidden in ("短剧", "好剧", "反转剧情", "微电影", "工厂"):
            assert forbidden not in " ".join(copies["weixin_channels"]["tags"]), copies["weixin_channels"]["tags"]
        assert copies["weixin_channels"]["title"] != copies["douyin"]["title"]

        # 1) 规则兜底文案验证：登记完整母版（含 nosr 内部字样）时不得把内部文件名/nosr 泄露进任何平台文案
        fb_copies = _fallback_platform_copy(
            {"name": "周日下午三点的未读语音"},
            {"title": "3分20秒完整微电影版（无分集 · 视频号纯净版）", "story_text": ""},
            [{"dialogue": "3分20秒完整微电影母版（nosr）"}],
            ["weixin_channels", "douyin"],
        )
        wx_fb = fb_copies["weixin_channels"]
        assert "nosr" not in wx_fb["title"].lower() and "nosr" not in wx_fb["description"].lower(), wx_fb
        assert "母版" not in wx_fb["title"] and "母版" not in wx_fb["description"], wx_fb
        assert "周日下午三点的未读语音" in wx_fb["title"], wx_fb
        assert len(wx_fb["tags"]) <= 3

        # 2) generate_platform_copy 全链路验证（无论走 LLM 还是规则兜底均须满足去短剧化与去 nosr 硬约束）
        clean_copies = generate_platform_copy(
            {"name": "周日下午三点的未读语音"},
            {"title": "3分20秒完整微电影版（无分集 · 视频号纯净版）", "story_text": ""},
            [{"dialogue": "3分20秒完整微电影母版（nosr）"}],
            ["weixin_channels", "douyin"],
            {"llm_provider": "openai_compat", "llm_base_url": "", "llm_api_key": ""},
        )
        wx_c = clean_copies["weixin_channels"]
        assert len(wx_c["title"]) >= 4, wx_c
        assert "nosr" not in wx_c["title"].lower() and "nosr" not in wx_c["description"].lower(), wx_c
        assert "母版" not in wx_c["title"] and "母版" not in wx_c["description"], wx_c
        assert "欢迎在评论区聊聊" not in wx_c["description"], wx_c
        assert "完整" in wx_c["description"], wx_c
        assert len(wx_c["tags"]) <= 3, wx_c
        for forbidden in ("短剧", "好剧", "反转剧情", "微电影", "工厂"):
            assert forbidden not in wx_c["title"] and forbidden not in " ".join(wx_c["tags"]), wx_c
    print("[PASS] packager covers + lossless per-platform SHA-256 dedup + differentiated copy verified")


def test_publish_center_e2e_with_real_agent():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        agent_tok = "pub-secret-tok-123"
        dispatched_seen: list[dict] = []

        def _mock_adapter(payload, vpath: Path, cpath: Path | None, on_log, on_status):
            assert vpath.is_file() and vpath.stat().st_size > 10_000
            dispatched_seen.append({
                "platform": payload["platform"],
                "title": payload["title"],
                "mode": payload["mode"],
                "video": str(vpath),
                "has_cover": bool(cpath and cpath.is_file()),
            })
            on_log(f"模拟本机上传完成 ({payload['platform']})")
            return {
                "status": "draft_saved" if payload["mode"] == "draft" else "published",
                "published_url": f"https://creator.example/{payload['platform']}/draft/1",
            }

        # 启动真实本机分发代理 HTTP 服务（挂载 mock adapter 测试全链路 HTTP + 鉴权 + 素材拉取）
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        agent_port = sock.getsockname()[1]
        sock.close()
        agent_app = create_publisher_app(
            token=agent_tok,
            profiles_root=root / "profiles",
            staging_root=root / "staging",
            adapter_override={
                "weixin_channels": _mock_adapter,
                "douyin": _mock_adapter,
                "bilibili": _mock_adapter,
            },
        )
        agent_cfg = uvicorn.Config(agent_app, host="127.0.0.1", port=agent_port, log_level="error")
        agent_srv = uvicorn.Server(agent_cfg)
        threading.Thread(target=agent_srv.run, daemon=True).start()
        for _ in range(30):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{agent_port}/health", timeout=1)
                break
            except Exception:
                time.sleep(0.1)

        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"

        try:
            # 1) 保存代理设置并验证 Token 脱敏保护
            _, sres = _req_json(base, "PUT", "/api/studio/settings", {
                "publish_agent_url": f"http://127.0.0.1:{agent_port}",
                "publish_agent_token": agent_tok,
                "publish_default_mode": "draft",
                "publish_dedup_remux": True,
                "llm_provider": "openai_compat",
                "llm_base_url": "",
            })
            assert sres["settings"]["publish_agent_token"] == ""
            assert sres["settings"]["publish_agent_token_set"] is True

            # 2) 探测平台列表与代理在线状态
            _, pres_plat = _req_json(base, "GET", "/api/studio/publish/platforms")
            assert pres_plat["agent"]["online"] is True
            assert len(pres_plat["platforms"]) == 6

            # 3) 创建项目、剧集并写入成片 MP4
            _, pres = _req_json(base, "POST", "/api/studio/projects", {"name": "分发测试微电影"})
            proj = pres["project"]
            ep = pres["default_episode"]
            eid = ep["id"]
            slug_name = f"{proj['slug']}_{ep['slug']}"
            final_mp4 = root / "films" / slug_name / f"{slug_name}_final.mp4"
            final_mp4.parent.mkdir(parents=True, exist_ok=True)
            vid.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=3.0",
                "-f", "lavfi", "-i", "sine=frequency=320:sample_rate=48000:duration=3.0",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(final_mp4),
            ])

            # 4) 一键生成差异化发布包
            _, prep = _req_json(base, "POST", f"/api/studio/episodes/{eid}/publish/prepare", {
                "platforms": ["weixin_channels", "douyin", "bilibili"],
                "mode": "draft",
            })
            assert len(prep["covers"]) == 3
            assert len(prep["jobs"]) == 3
            hashes = {j["video_sha256"] for j in prep["jobs"]}
            assert len(hashes) == 3

            # 验证封面可通过 /api/assets 正常读取
            c_status, c_bytes = _req(base, "GET", prep["covers"][0]["url"])
            assert c_status == 200 and len(c_bytes) > 1024

            # 5) 编辑标题并下载 ZIP 发布包校验内容完整
            job_wx = next(j for j in prep["jobs"] if j["platform"] == "weixin_channels")
            _, patched = _req_json(base, "PATCH", f"/api/studio/publish/jobs/{job_wx['id']}", {
                "title": "手动微调后的视频号微电影标题",
                "tags": ["微电影", "亲情反转"],
            })
            assert patched["job"]["title"] == "手动微调后的视频号微电影标题"

            z_status, z_bytes = _req(base, "GET", f"/api/studio/episodes/{eid}/publish/bundle.zip")
            assert z_status == 200
            with zipfile.ZipFile(io.BytesIO(z_bytes), "r") as zf:
                names = set(zf.namelist())
                assert "manifest.json" in names
                assert "weixin_channels/copy.txt" in names
                assert any(n.startswith("douyin/") and n.endswith(".mp4") for n in names)
                assert "手动微调后的视频号微电影标题" in zf.read("weixin_channels/copy.txt").decode("utf-8")

            # 6) 派发至真实本机代理 HTTP 服务并轮询同步状态至 draft_saved
            _, disp = _req_json(base, "POST", f"/api/studio/publish/jobs/{job_wx['id']}/dispatch", {})
            assert disp["job"]["agent_job_id"]
            synced_job = disp["job"]
            for _ in range(40):
                _, sdata = _req_json(base, "GET", f"/api/studio/publish/jobs/{job_wx['id']}/sync")
                synced_job = sdata["job"]
                if synced_job["status"] in ("draft_saved", "published", "failed"):
                    break
                time.sleep(0.1)
            assert synced_job["status"] == "draft_saved", synced_job
            assert synced_job["published_url"].startswith("https://creator.example/weixin_channels")
            assert len(dispatched_seen) == 1 and dispatched_seen[0]["has_cover"] is True

            # 7) 同集同平台防重复推送保护：新建一个同平台任务不带 force 必须返回 HTTP 409
            dup_job = srv.studio.create_publish_job(
                project_id=proj["id"], episode_id=eid, platform="weixin_channels",
                title="重复测试", video_path=job_wx["video_path"],
            )
            code_dup, _ = _req_err(base, "POST", f"/api/studio/publish/jobs/{dup_job['id']}/dispatch", {})
            assert code_dup == 409, f"Expected 409 duplicate guard, got {code_dup}"
            # 带 force=True 允许重发
            st_force, _ = _req_json(base, "POST", f"/api/studio/publish/jobs/{dup_job['id']}/dispatch", {"force": True})
            assert st_force == 200
        finally:
            srv.stop()
            agent_srv.should_exit = True
    print("[PASS] publish center E2E (prepare -> edit -> zip -> real agent HTTP dispatch -> sync -> 409 guard) verified")


if __name__ == "__main__":
    test_packager_dedup_covers_and_copy()
    test_publish_center_e2e_with_real_agent()
    print("ALL_V6_PUBLISH_CENTER_TESTS_PASSED")
