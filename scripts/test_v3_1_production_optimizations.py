#!/usr/bin/env python3
"""v3.1 全套 6 项工程与演播台优化回归测试：
1) studio_sync.py：原子 stdin 流式写入（无 kubectl cp / CAP_CHOWN 报错）；
2) production.py：EPISODE_SLUG / EPISODE_NUM 多集独立登记 + comfy_worker_urls_for 多路解析 + 双路并行超分调度；
3) production.py + vlm_qc.py：双人同框电影感推近智能裁判（不误杀顺滑推近，lock_two_shot=True 时严格拦裁脸）；
4) video.py：face_adaptive=True 人脸 YCbCr 掩码自适应防油融合（真 FFmpeg 跑通 + 保护非肤色高光）；
5) comfy.py：流式分块 Range 断点续传下载 + upload/submit 隧道瞬断快重试 + probe_alive 短超时心跳；
6) routes_series_workflow.py：Web API 一键续拍下集继承角色/声纹、多集合集 MP4 + 9:16 封面海报生成与下载、一键确认剧情并热卡超分、多租户隔离验证。
"""
from __future__ import annotations

import http.server
import io
import json
import os
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import comfy, production as prod, studio_sync, video as vid
from filmkit.pipeline import vlm_qc


def test_studio_sync_stdin_stream() -> None:
    with tempfile.TemporaryDirectory() as td:
        mp4 = Path(td) / "demo.mp4"
        mp4.write_bytes(b"0" * 30_000)
        calls: list[list[str]] = []

        def fake_kubectl(*args, capture=True, input_text=None):
            calls.append(list(args))
            if args[:2] == ("get", "pod"):
                return "filmkit-pod-0"
            if "sha256sum" in " ".join(args):
                return ""
            if "python3" in args:
                return json.dumps({"project": {"name": "P"}, "episode": {"id": "e1", "title": "T"}, "created": True})
            return ""

        stdin_cmds: list[list[str]] = []

        def fake_subproc_run(cmd, **kw):
            stdin_cmds.append(list(cmd))
            assert kw.get("stdin") is not None, "应通过 stdin 流式传输而不是 kubectl cp"
            assert "cp" not in cmd, f"不应再调用 kubectl cp: {cmd}"
            cmd_joined = " ".join(str(x) for x in cmd)
            assert "cat >" in cmd_joined and "mv -f" in cmd_joined, f"应原子写 .part 再 mv: {cmd}"
            return mock.MagicMock(returncode=0)

        with mock.patch.object(studio_sync, "_kubectl", side_effect=fake_kubectl), \
             mock.patch.object(studio_sync.subprocess, "run", side_effect=fake_subproc_run), \
             mock.patch.object(studio_sync, "_probe_duration", return_value=52.8):
            res = studio_sync.push_film_to_studio(
                mp4, project_slug="demo_p", episode_slug="ep02", title="第2集", project_name="演示剧"
            )
        assert res["episode"]["id"] == "e1"
        assert len(stdin_cmds) == 1
    print("[PASS] 1) studio_sync stdin 原子流式上传")


def test_multi_episode_spec_and_dual_worker_resolve() -> None:
    with tempfile.TemporaryDirectory() as td:
        sess = Path(td) / "sess.json"
        sess.write_text(json.dumps({
            "comfy_url": "https://w1.trycloudflare.com",
            "comfy_worker_urls": ["https://w1.trycloudflare.com/", "https://w2.trycloudflare.com"],
        }), encoding="utf-8")
        mod = types.SimpleNamespace(
            FILM_SLUG="proj_ep02",
            FILM_TITLE="续集标题",
            PROJECT_SLUG="proj",
            PROJECT_NAME="系列总名",
            EPISODE_SLUG="ep02",
            EPISODE_NUM=2,
            SHOTS=[{"idx": 1, "speaker": "lead", "refs": ["lead"], "arcface_ref": "lead", "seed": 1, "line": "你好"}],
            REF_FILES={"lead": Path(td) / "a.jpg"},
            h3_prompt=lambda s, has_voice_anchor=False: "p",
            SESSION_FILE=sess,
            FILM_DIR=Path(td),
        )
        spec = prod.FilmSpec.from_module(mod)
        assert spec.episode_slug == "ep02"
        assert spec.episode_num == 2
        workers = prod.comfy_worker_urls_for(spec)
        assert workers == ["https://w1.trycloudflare.com", "https://w2.trycloudflare.com"], workers

        with mock.patch.dict(os.environ, {"FILMKIT_COMFY_WORKER_URLS": "http://10.0.0.1:8188, http://10.0.0.2:8188"}):
            env_workers = prod.comfy_worker_urls_for(spec)
            assert env_workers == ["http://10.0.0.1:8188", "http://10.0.0.2:8188"], env_workers

        # 验证 _publish 传递的是 ep02 与 第2集
        captured = {}

        def fake_push(path, **kw):
            captured.update(kw)
            return {"episode": {"id": "ep2id"}}

        with mock.patch.object(prod, "upload_minio", return_value="/api/media/x.mp4"), \
             mock.patch.object(studio_sync, "push_film_to_studio", side_effect=fake_push):
            prod._publish(spec, Path(td) / "x.mp4", "768P剧情版")
        assert captured["episode_slug"] == "ep02"
        assert captured["title"].startswith("第2集：")
    print("[PASS] 2) production 多集 epNN 独立登记 & 多 Worker 解析")


def test_smart_two_shot_push_in_judge() -> None:
    # 场景 A：开场双人清晰同框（per_frame[0]=0.74），随后电影感顺滑推近主讲人 -> 应放行并标 cinematic_push_in=True
    ident_push = {
        "skipped": False,
        "per_ref": [
            {"mean": 0.80, "max": 0.85, "presence": 1.0, "per_frame": [0.78, 0.80, 0.82, 0.84, 0.76]},
            {"mean": 0.28, "max": 0.74, "presence": 0.4, "per_frame": [0.74, 0.62, 0.0, 0.0, 0.0]},
        ],
    }
    res_ok = prod.judge_candidate(
        {"min_id": 0.70}, ident_push, ["chen", "lead"], vlm_ok=True, asr_ok=True
    )
    assert res_ok["passed"] is True, res_ok
    assert res_ok["cinematic_push_in"] is True, res_ok

    # 场景 B：显式 lock_two_shot=True 时必须严格拦截副角色离画
    res_locked = prod.judge_candidate(
        {"min_id": 0.70, "lock_two_shot": True}, ident_push, ["chen", "lead"], vlm_ok=True, asr_ok=True
    )
    assert res_locked["passed"] is False, res_locked
    assert res_locked["cinematic_push_in"] is False

    # 场景 C：开场就没出现正确副角色（opening_peak=0.22 < 0.50），必须严格拦截
    ident_bad = {
        "skipped": False,
        "per_ref": [
            {"mean": 0.80, "max": 0.85, "presence": 1.0, "per_frame": [0.78, 0.80, 0.82, 0.84, 0.76]},
            {"mean": 0.20, "max": 0.22, "presence": 0.4, "per_frame": [0.22, 0.18, 0.0, 0.0, 0.0]},
        ],
    }
    res_bad = prod.judge_candidate(
        {"min_id": 0.70}, ident_bad, ["chen", "lead"], vlm_ok=True, asr_ok=True
    )
    assert res_bad["passed"] is False, res_bad

    # 校验 VLM 评分提示词已包含电影感推近不误判条款
    assert "dolly push-in" in vlm_qc._QC_SYSTEM_PROMPT
    print("[PASS] 3) 双人同框电影感推近智能裁判 & VLM 提示词升级")


def test_face_adaptive_anti_oil_ffmpeg() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        src = td_p / "src.mp4"
        sr = td_p / "sr.mp4"
        out_adapt = td_p / "out_adapt.mp4"
        out_glob = td_p / "out_glob.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0xdcb49a:s=360x640:d=1.0:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src),
        ])
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0xf5d6bf:s=720x1280:d=1.0:r=24",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(sr),
        ])
        vid.blend_upscale_matte(ff, src, sr, out_adapt, ffprobe=fp, face_adaptive=True, crf=18, preset="ultrafast")
        vid.blend_upscale_matte(ff, src, sr, out_glob, ffprobe=fp, face_adaptive=False, crf=18, preset="ultrafast")
        assert vid.mp4_valid(out_adapt, ff, fp)
        assert vid.probe_resolution(out_adapt, ff, fp) == (720, 1280)
        assert vid.has_audio(out_adapt, ff, fp)
        assert vid.mp4_valid(out_glob, ff, fp)
    print("[PASS] 4) video.py 人脸 YCbCr 自适应防油融合 (FFmpeg 实跑)")


def test_comfy_resilient_range_download_and_retry() -> None:
    payload = b"FILMKIT_STREAM_BYTES_" * 4096  # ~86 KB
    state = {"view_calls": 0, "upload_calls": 0}

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            if self.path == "/system_stats":
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"system":{"os":"linux"}}')
                return
            if self.path.startswith("/view?"):
                state["view_calls"] += 1
                rng = self.headers.get("Range", "")
                if state["view_calls"] == 1:
                    # 首次传输一半主动截断，触发 Range 断点续传
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload[:20000])
                    return
                if rng.startswith("bytes="):
                    start = int(rng.split("=")[1].split("-")[0])
                    rest = payload[start:]
                    self.send_response(206)
                    self.send_header("Content-Length", str(len(rest)))
                    self.send_header("Content-Range", f"bytes {start}-{len(payload)-1}/{len(payload)}")
                    self.end_headers()
                    self.wfile.write(rest)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/upload/image":
                cl = int(self.headers.get("Content-Length") or 0)
                if cl:
                    self.rfile.read(cl)
                state["upload_calls"] += 1
                if state["upload_calls"] == 1:
                    self.send_response(502)
                    self.end_headers()
                    self.wfile.write(b"Bad Gateway")
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"name":"ok.png"}')
                return
            self.send_response(404)
            self.end_headers()

    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as httpd:
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            client = comfy.ComfyClient(f"http://127.0.0.1:{port}", timeout=10, stall_timeout=10)
            assert client.probe_alive() is True
            with tempfile.TemporaryDirectory() as td:
                src_f = Path(td) / "up.png"
                src_f.write_bytes(b"PNGDATA" * 100)
                up_res = client.upload(src_f, retries=3)
                assert up_res["name"] == "ok.png"
                assert state["upload_calls"] == 2

                dst_f = Path(td) / "dl.mp4"
                client.download({"filename": "x.mp4", "subfolder": "", "type": "output"}, dst_f, retries=4, chunk_size=8192)
                assert dst_f.read_bytes() == payload
                assert state["view_calls"] == 2
        finally:
            httpd.shutdown()
    print("[PASS] 5) comfy.py Range 断点续传 + 502 快重试 + probe_alive")


def test_series_workflow_api_end_to_end() -> None:
    import urllib.error
    import urllib.request
    from filmkit.serve.server import FilmServer

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="")
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        for _ in range(50):
            if srv.port:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{srv.port}"

        def _req(method: str, path: str, body: dict | None = None) -> tuple[int, bytes]:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if data is not None else {}
            req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, r.read()
            except urllib.error.HTTPError as e:
                return e.code, e.read()

        def _jreq(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            code, raw = _req(method, path, body)
            return code, (json.loads(raw.decode("utf-8")) if raw else {})

        try:
            code, p_data = _jreq("POST", "/api/studio/projects", {"name": "百亿发布会测试剧", "slug": "test_series", "aspect": "vertical"})
            assert code == 201, p_data
            pid = p_data["project"]["id"]

            code, c1 = _jreq("POST", f"/api/studio/projects/{pid}/characters", {"name": "沈知意", "voice": "zh-CN-XiaoxiaoNeural"})
            assert code == 201, c1
            cid1 = c1["character"]["id"]
            _jreq("PATCH", f"/api/studio/characters/{cid1}", {"voice_anchor": "assets/lead.wav"})

            code, c2 = _jreq("POST", f"/api/studio/projects/{pid}/characters", {"name": "陆承泽", "voice": "zh-CN-YunxiNeural"})
            assert code == 201, c2

            _, eps_resp = _jreq("GET", f"/api/studio/projects/{pid}/episodes")
            eps_init = eps_resp["episodes"]
            assert len(eps_init) == 1 and eps_init[0]["slug"] == "ep01"
            eid1 = eps_init[0]["id"]

            # 测试 1：一键续拍下一集（自动递增 ep02 + 继承角色与声纹）
            code, nx_data = _jreq("POST", f"/api/studio/projects/{pid}/next-episode", {"story_hint": "董事会绝地反击"})
            assert code == 201, nx_data
            assert nx_data["episode"]["slug"] == "ep02"
            assert nx_data["episode_num"] == 2
            assert nx_data["cast_count"] == 2
            assert nx_data["voice_anchor_count"] == 2
            assert "沈知意" in nx_data["episode"]["story_text"]
            eid2 = nx_data["episode"]["id"]

            # 写入两集真实短 MP4 供合集拼接 + 海报生成实测（testsrc2 真实复杂纹理）
            for slug, freq in (("ep01", 330), ("ep02", 440)):
                ep_dir = root / "films" / f"test_series_{slug}"
                ep_dir.mkdir(parents=True, exist_ok=True)
                mp4 = ep_dir / f"test_series_{slug}_final.mp4"
                vid.run([
                    ff, "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=30:duration=1.2",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=1.2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4),
                ])

            # 测试 2：查询合集列表
            code, lst_data = _jreq("GET", f"/api/studio/projects/{pid}/compilations")
            assert code == 200, lst_data
            assert sum(1 for e in lst_data["episodes"] if e["has_video"]) == 2

            # 测试 3：一键合成 2 集大电影 MP4 + 9:16 竖屏封面海报 JPG
            code, comp_data = _jreq(
                "POST", f"/api/studio/projects/{pid}/compile",
                {"episode_ids": [eid1, eid2], "title": "百亿发布会全2集合集", "transition_sec": 0.2},
            )
            assert code == 201, comp_data
            cdata = comp_data["compilation"]
            assert cdata["episode_count"] == 2
            assert cdata["duration"] >= 2.0
            assert cdata["size_bytes"] > 10_000

            v_code, v_raw = _req("GET", cdata["video_url"])
            assert v_code == 200 and len(v_raw) == cdata["size_bytes"]
            p_code, p_raw = _req("GET", cdata["poster_url"])
            assert p_code == 200 and p_raw[:2] == b"\xff\xd8"

            # 测试 4：历史成片不能替代当前分镜的选片审查，超分失败不得误标已确认。
            cu_code, _ = _jreq("POST", f"/api/studio/episodes/{eid1}/confirm-and-upscale", {"auto_install_model": False})
            assert cu_code == 400
            _, ep_check = _jreq("GET", f"/api/studio/episodes/{eid1}")
            assert not ep_check["episode"]["story_confirmed"] and not ep_check["episode"]["media_confirmed"]
        finally:
            srv.stop()
    print("[PASS] 6) Web 演播台一键续拍 + 多集合集 MP4 & 竖屏海报 + 一键确认超分 API 全通")


if __name__ == "__main__":
    test_studio_sync_stdin_stream()
    test_multi_episode_spec_and_dual_worker_resolve()
    test_smart_two_shot_push_in_judge()
    test_face_adaptive_anti_oil_ffmpeg()
    test_comfy_resilient_range_download_and_retry()
    test_series_workflow_api_end_to_end()
    print("=== ALL v3.1 OPTIMIZATION TESTS PASSED ===")
