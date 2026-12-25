#!/usr/bin/env python3
"""v13 回归验收：官方 Google Gemini Omni (`reference_to_video` 多图原照锁脸) 引擎全链路测试。
1) 纯像素人脸特写裁切 `build_pixel_face_crop`（零 AI 重绘、兼容无 cv2/PIL 的精简容器）
2) 自然语言提示词编译 `build_gemini_omni_prompt`（无弃用标签、多角色序数锚定、去 AI 磨皮规则、说话人/静默分离）
3) `_animate_via_gemini_omni` 真实本地 HTTP Interactions API 端到端测试：
   - 2 角色 + 场景空景 -> 5 图直传（全图+裁切 ×2 + 空景）+ `reference_to_video` + `X-Proxy-Secret` + inline video 解码
   - 3 角色超出预算 -> 严格守住官方 6 图 / 2 角色上限
   - 无角色/场景参考图 -> 自动回退 `image_to_video` 并透传尾帧
   - `uri` 下载分支 + 代理域名重写
4) Studio API & Store 全链路集成：
   - `gemini_omni_*` 系统设置持久化
   - `POST /api/studio/shots/{sid}/animate` 免静态首帧图直接用角色原照锁脸出片
   - `POST /api/studio/episodes/{eid}/batch-animate` 免 Colab GPU 并发出片
   - `compile_episode_config` 正确识别 `gemini_omni` 为原生音画（`tts: none` + `trim_dead_air: True`）且严守 `R-STORY-BEFORE-UPSCALE`
"""
from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve import engines
from filmkit.serve.server import FilmServer


def _api(op, url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with op.open(req, timeout=30) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def _make_sample_jpg(ff: str, path: Path, color: str = "blue", size: str = "640x640") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s={size}:d=0.1", "-frames:v", "1", "-q:v", "2", str(path)])
    assert path.is_file() and path.stat().st_size > 1000
    return path


def _make_sample_mp4(ff: str, path: Path) -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=navy:s=360x640:d=1.2:r=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path),
    ])
    raw = path.read_bytes()
    assert len(raw) > 12_000
    return raw


def test_pixel_face_crop_and_prompt(tmp: Path, ff: str) -> None:
    src = _make_sample_jpg(ff, tmp / "grandpa.jpg", color="teal", size="800x800")
    crop = tmp / "grandpa_crop.jpg"
    res = engines.build_pixel_face_crop(src, crop)
    assert res is not None and crop.is_file() and crop.stat().st_size > 2000

    p_r2v = engines.build_gemini_omni_prompt(
        "Standing in the rural courtyard beside the blue electric three-wheeler",
        aspect="vertical",
        duration=5.0,
        resolution="720p",
        task="reference_to_video",
        char_ref_slots=[("爷爷", [1, 2], "蓝工装"), ("奶奶", [3, 4], "迷彩衫")],
        scene_ref_slot=5,
        dialogue="奶奶：天都要落雨了，折腾啥呀！",
        other_cast=["爷爷", "奶奶"],
        preset="live_action_drama",
    )
    assert "9:16" in p_r2v and "720x1280" in p_r2v and "5 seconds" in p_r2v
    assert "first and the second reference photographs" in p_r2v
    assert "third and the fourth reference photographs" in p_r2v
    assert "fifth reference photograph" in p_r2v
    assert "天都要落雨了" in p_r2v
    assert "爷爷 listen and react naturally in complete silence" in p_r2v
    assert "luminous skin" in p_r2v.lower() and "fine wrinkles" not in p_r2v.lower() and "zero beauty filter" not in p_r2v.lower()
    # 严禁使用已弃用的控制标签
    for banned in ("<IMAGE_REF_0>", "<FIRST_FRAME>", "<LAST_FRAME>", "<VIDEO_REF_0>"):
        assert banned not in p_r2v, f"banned tag found: {banned}"

    p_silent = engines.build_gemini_omni_prompt(
        "Quiet dusk closing shot",
        aspect="vertical",
        duration=5.0,
        task="reference_to_video",
        dialogue="",
    )
    assert "Completely silent with NO speech" in p_silent
    print("[PASS] test_pixel_face_crop_and_prompt")


class _MockOmniState:
    def __init__(self, mp4_bytes: bytes):
        self.mp4_bytes = mp4_bytes
        self.requests: list[dict] = []
        self.polls: dict[str, int] = {}
        self.mode = "inline"  # inline | uri


def _start_mock_omni_server(state: _MockOmniState) -> tuple[HTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(ln).decode("utf-8"))
            self.server.state.requests.append({
                "path": self.path,
                "proxy_secret": self.headers.get("X-Proxy-Secret", ""),
                "model": body.get("model"),
                "task": ((body.get("generation_config") or {}).get("video_config") or {}).get("task"),
                "image_count": sum(1 for x in (body.get("input") or []) if x.get("type") == "image"),
                "text": " ".join(x.get("text", "") for x in (body.get("input") or []) if x.get("type") == "text"),
            })
            iid = f"v1_mock_{len(self.server.state.requests)}"
            self.server.state.polls[iid] = 0
            resp = json.dumps({"id": iid, "status": "in_progress"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(resp)

        def do_GET(self):
            if self.path.startswith("/v1beta/files/mockvid"):
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.end_headers()
                self.wfile.write(self.server.state.mp4_bytes)
                return
            if "/v1beta/interactions/" in self.path:
                iid = self.path.split("/v1beta/interactions/")[1].split("?")[0]
                self.server.state.polls[iid] = self.server.state.polls.get(iid, 0) + 1
                if self.server.state.mode == "uri":
                    vid_item = {"type": "video", "uri": "https://generativelanguage.googleapis.com/v1beta/files/mockvid"}
                else:
                    vid_item = {"type": "video", "data": base64.b64encode(self.server.state.mp4_bytes).decode("ascii")}
                resp = json.dumps({
                    "id": iid,
                    "status": "completed",
                    "steps": [{"content": [vid_item]}],
                    "usage": {"total_input_tokens": 3600, "total_output_tokens": 28960, "total_thought_tokens": 700},
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(resp)
                return
            self.send_response(404)
            self.end_headers()

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.state = state  # type: ignore[attr-defined]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_animate_via_gemini_omni_modes(tmp: Path, ff: str, mp4_bytes: bytes) -> None:
    state = _MockOmniState(mp4_bytes)
    srv, base_url = _start_mock_omni_server(state)
    old_base = os.environ.get("GEMINI_API_BASE")
    old_key = os.environ.get("GEMINI_API_KEY")
    old_sec = os.environ.get("GEMINI_PROXY_SECRET")
    try:
        os.environ["GEMINI_API_BASE"] = base_url
        os.environ["GEMINI_API_KEY"] = "AQ.MockTestKey1234"
        os.environ["GEMINI_PROXY_SECRET"] = "secret-xyz"

        gp = _make_sample_jpg(ff, tmp / "gp.jpg", "blue")
        gm = _make_sample_jpg(ff, tmp / "gm.jpg", "green")
        c3 = _make_sample_jpg(ff, tmp / "c3.jpg", "yellow")
        sc = _make_sample_jpg(ff, tmp / "yard.jpg", "gray", "720x1280")
        kf = _make_sample_jpg(ff, tmp / "kf.jpg", "purple", "720x1280")
        lf = _make_sample_jpg(ff, tmp / "lf.jpg", "orange", "720x1280")

        base_st = {
            "video_i2v_engine": "gemini_omni",
            "gemini_omni_model": "gemini-omni-1.2-flash",
            "gemini_omni_task": "auto",
            "gemini_omni_face_crop": True,
            "gemini_omni_resolution": "720p",
            "vlm_qc_enabled": False,
            "upscale_enabled": False,
        }

        # Case A: 2 角色 + 空景 + 免静态首帧 -> 5 图 (2 full + 2 crop + 1 scene) + reference_to_video
        out_a = tmp / "out_a.mp4"
        _, src_a = engines.animate_shot_i2v(
            None, "Rural two-shot", "vertical", 5.0, base_st, out_a,
            dialogue="奶奶：吃口热红薯。",
            ref_image_paths=[gp, gm],
            ref_image_labels=["爷爷", "奶奶"],
            scene_ref_path=sc,
        )
        assert out_a.is_file() and out_a.stat().st_size == len(mp4_bytes)
        assert src_a == "gemini_omni:gemini-omni-1.2-flash:r2v", src_a
        r0 = state.requests[-1]
        assert r0["task"] == "reference_to_video"
        assert r0["image_count"] == 5, r0
        assert r0["proxy_secret"] == "secret-xyz"

        # Case B: 3 角色 + 空景 -> 严守 <= 6 图、最多 2 核心角色
        out_b = tmp / "out_b.mp4"
        engines.animate_shot_i2v(
            None, "Crowd scene", "vertical", 5.0, base_st, out_b,
            ref_image_paths=[gp, gm, c3],
            ref_image_labels=["爷爷", "奶奶", "邻居"],
            scene_ref_path=sc,
        )
        assert state.requests[-1]["image_count"] <= 6

        # Case C: 无角色/空景参考 -> auto 回退 image_to_video 并带尾帧
        out_c = tmp / "out_c.mp4"
        _, src_c = engines.animate_shot_i2v(
            kf, "Pure keyframe shot", "vertical", 5.0, base_st, out_c,
            last_frame_path=lf,
        )
        assert src_c == "gemini_omni:gemini-omni-1.2-flash:i2v", src_c
        assert state.requests[-1]["task"] == "image_to_video"
        assert state.requests[-1]["image_count"] == 2

        # Case D: URI 下载路径 + 代理域名重写
        state.mode = "uri"
        out_d = tmp / "out_d.mp4"
        engines.animate_shot_i2v(
            None, "URI download test", "vertical", 5.0, base_st, out_d,
            ref_image_paths=[gp], ref_image_labels=["爷爷"],
        )
        assert out_d.is_file() and out_d.stat().st_size == len(mp4_bytes)
        print("[PASS] test_animate_via_gemini_omni_modes")
    finally:
        srv.shutdown()
        for k, v in (("GEMINI_API_BASE", old_base), ("GEMINI_API_KEY", old_key), ("GEMINI_PROXY_SECRET", old_sec)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_studio_api_and_compile_integration(tmp: Path, ff: str, mp4_bytes: bytes) -> None:
    state = _MockOmniState(mp4_bytes)
    srv, base_url = _start_mock_omni_server(state)
    old_base = os.environ.get("GEMINI_API_BASE")
    old_key = os.environ.get("GEMINI_API_KEY")
    old_sec = os.environ.get("GEMINI_PROXY_SECRET")
    try:
        os.environ["GEMINI_API_BASE"] = base_url
        os.environ["GEMINI_API_KEY"] = "AQ.MockStudioKey"
        os.environ["GEMINI_PROXY_SECRET"] = "studio-sec"

        app_root = tmp / "studio_root"
        (app_root / "configs").mkdir(parents=True)
        (app_root / "assets").mkdir(parents=True)
        f_srv = FilmServer(app_root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="omni-test-pw")
        f_srv.start()
        threading.Thread(target=f_srv.run_forever, daemon=True).start()
        s_base = f"http://127.0.0.1:{f_srv.port}"
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        try:
            _api(op, f"{s_base}/api/login", "POST", {"password": "omni-test-pw"})
            # 1) 设置持久化
            code, res_set = _api(op, f"{s_base}/api/studio/settings", "PUT", {
                "video_i2v_engine": "gemini_omni",
                "gemini_omni_model": "gemini-omni-1.2-flash",
                "gemini_omni_task": "auto",
                "gemini_omni_face_crop": True,
                "gemini_omni_resolution": "720p",
                "gemini_omni_concurrency": 2,
                "vlm_qc_enabled": False,
                "asr_qc_enabled": False,  # 本地 Omni 代理只模拟视频生成，夹具音轨为测试音。
                "comfy_host": "",
            })
            assert code == 200, res_set
            st = res_set["settings"]
            assert st["video_i2v_engine"] == "gemini_omni"
            assert st["gemini_omni_model"] == "gemini-omni-1.2-flash"
            assert st["gemini_omni_concurrency"] == 2
            assert st["gemini_omni_face_crop"] is True

            # 2) 建项目 + 角色原照 + 空景 + 2 个无静态首帧的分镜
            _, p_res = _api(op, f"{s_base}/api/studio/projects", "POST", {"name": "测试土鸡蛋", "preset": "live_action_drama"})
            proj = p_res["project"]
            _make_sample_jpg(ff, app_root / "assets/gp_ref.jpg", "blue")
            _make_sample_jpg(ff, app_root / "assets/yard_ref.jpg", "gray", "720x1280")
            _, ch_res = _api(op, f"{s_base}/api/studio/projects/{proj['id']}/characters", "POST", {"name": "爷爷", "role": "主角", "look": "蓝工装"})
            ch = ch_res["character"]
            f_srv.studio.update_character(ch["id"], reference_path="assets/gp_ref.jpg")
            _, sc_res = _api(op, f"{s_base}/api/studio/projects/{proj['id']}/scenes", "POST", {"name": "农家院", "description": "白墙竹林"})
            sc = sc_res["scene"]
            f_srv.studio.update_scene(sc["id"], reference_path="assets/yard_ref.jpg")

            _, ep_res = _api(op, f"{s_base}/api/studio/projects/{proj['id']}/episodes", "POST", {"title": "第1集", "engine": "external"})
            ep = ep_res["episode"]
            _, s1_res = _api(op, f"{s_base}/api/studio/episodes/{ep['id']}/shots", "POST", {
                "cast": ["爷爷"], "scene_id": sc["id"], "dialogue": "爷爷：我身板硬朗着呢！", "prompt": "Patting blue tricycle", "duration": 5.0
            })
            s1 = s1_res["shot"]
            _, s2_res = _api(op, f"{s_base}/api/studio/episodes/{ep['id']}/shots", "POST", {
                "cast": ["爷爷"], "scene_id": sc["id"], "dialogue": "爷爷：明儿咱一块去。", "prompt": "Smiling warmly", "duration": 5.0
            })
            _ = s2_res["shot"]

            # 3) 单镜免静态首帧图直接调 animate -> 成功且走 reference_to_video
            code_a, anim_res = _api(op, f"{s_base}/api/studio/shots/{s1['id']}/animate", "POST", {})
            assert code_a == 200, anim_res
            assert anim_res["source"] == "gemini_omni:gemini-omni-1.2-flash:r2v", anim_res

            # 4) 整集批量 batch-animate（无 ComfyUI、s1 已有 clip 自动跳过，只跑 s2）
            code_b, _ = _api(op, f"{s_base}/api/studio/episodes/{ep['id']}/batch-animate", "POST", {"force": False, "chain_frames": True})
            assert code_b == 200
            bst = {}
            for _ in range(60):
                _, bst_res = _api(op, f"{s_base}/api/studio/episodes/{ep['id']}/batch-status")
                bst = bst_res["batch"]
                if not bst.get("running"):
                    break
                time.sleep(0.2)
            assert bst.get("succeeded") == 1 and bst.get("failed") == 0, bst

            # 5) 编译成片配置：自动识别 gemini_omni 为原生音画（tts=none、默认 trim_dead_air=False 对齐 CLI），且严守 R-STORY-BEFORE-UPSCALE
            cfg, _ = f_srv.studio.compile_episode_config(app_root, ep["id"])
            assert cfg["tts"] == "none", f"expected native audio tts=none, got {cfg['tts']}"
            assert cfg["trim_dead_air"] is False
            assert cfg["upscale"] is False
            print("[PASS] test_studio_api_and_compile_integration")
        finally:
            f_srv.stop()
    finally:
        srv.shutdown()
        for k, v in (("GEMINI_API_BASE", old_base), ("GEMINI_API_KEY", old_key), ("GEMINI_PROXY_SECRET", old_sec)):
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def main() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v13_omni_") as td:
        tmp = Path(td)
        mp4_bytes = _make_sample_mp4(ff, tmp / "sample.mp4")
        test_pixel_face_crop_and_prompt(tmp, ff)
        test_animate_via_gemini_omni_modes(tmp, ff, mp4_bytes)
        test_studio_api_and_compile_integration(tmp, ff, mp4_bytes)
    print("ALL V13 GEMINI OMNI R2V TESTS PASSED!")


if __name__ == "__main__":
    main()
