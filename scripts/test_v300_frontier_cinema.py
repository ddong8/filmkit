"""v3.0 Frontier Cinema 全链路回归测试（纯 Python 标准库 + FFmpeg + 本地 Mock ComfyUI）：
1) 本地开源 Wan 2.2（14B 高低噪双模 / 5B TI2V 单模 / 首尾帧 / LoraLoaderModelOnly 角色注入 / 多引擎 auto 路由）
2) 单角色专属 LoRA 身份训练（多角度样本上传 / 规范化裁切与标注 / musubi-tuner dataset.toml & train_lora.sh / bundle.zip / .safetensors 头校验上传）
3) 真人视频表演驱动（上传自拍驱动视频 / LivePortrait + Wan VACE 二阶段精修端到端提交与候选写入）
4) 时间轴关键帧动画曲线 + 独立人声增益快封实渲染 + 局部穿帮重绘（羽化蒙版 / 无卡秒级 delogo / GPU Wan VACE 生成式重绘）+ 新路由多租户 IDOR 拦截
"""
from __future__ import annotations

import http.cookiejar
import io
import json
import struct
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, video as vid
from filmkit.serve import engines
from filmkit.serve.server import FilmServer


def _make_client():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
    )


def _req(opener, base: str, method: str, path: str, body=None, headers: dict | None = None):
    hdrs = dict(headers or {})
    data = None
    if isinstance(body, (bytes, bytearray)):
        data = bytes(body)
    elif body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=45) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
            return int(resp.status), parsed
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = raw
        return int(e.code), parsed


def _multipart_upload(opener, base: str, path: str, filename: str, file_bytes: bytes, mime: str = "application/octet-stream"):
    boundary = "----FilmkitV3TestBoundary99"
    payload = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + file_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
    return _req(
        opener, base, "POST", path, body=payload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )


def _make_fake_safetensors() -> bytes:
    header = json.dumps({
        "__metadata__": {"format": "pt", "trainer": "musubi-tuner"},
        "lora_unet_down.weight": {"dtype": "BF16", "shape": [4, 4], "data_offsets": [0, 32]},
    }).encode("utf-8")
    return struct.pack("<Q", len(header)) + header + (b"\x00" * 32)


def _gen_png(ff: str, out_png: Path, color: str = "0x3a6ea5") -> None:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=360x640:d=0.1",
        "-frames:v", "1", str(out_png),
    ])


def _gen_clip(ff: str, out_mp4: Path, freq: int = 440, dur: float = 2.0) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size=360x640:rate=24:duration={dur}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={dur}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", str(out_mp4),
    ])


def _start_mock_v3_comfy(sample_mp4_bytes: bytes):
    submitted_graphs: list[dict] = []
    uploaded_names: list[str] = []

    object_info_map = {
        "UNETLoader": {
            "input": {
                "required": {
                    "unet_name": [[
                        "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
                        "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
                        "wan2.1_vace_14B_fp8_e4m3fn.safetensors",
                    ]]
                }
            }
        },
        "CLIPLoader": {"input": {"required": {"clip_name": [["umt5_xxl_fp8_e4m3fn_scaled.safetensors"]]}}},
        "VAELoader": {"input": {"required": {"vae_name": [["wan_2.1_vae.safetensors", "wan2.2_vae.safetensors"]]}}},
        "WanImageToVideo": {"input": {"required": {}}},
        "WanFirstLastFrameToVideo": {"input": {"required": {}}},
        "WanVaceToVideo": {"input": {"required": {}}},
        "LivePortraitProcess": {"input": {"required": {}}},
        "LoraLoaderModelOnly": {"input": {"required": {}}},
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, code: int, obj: dict):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            p = parsed.path
            if p == "/system_stats":
                return self._send_json(200, {"devices": [{"name": "NVIDIA RTX 4090", "vram_total": 24 * 1024**3, "vram_free": 20 * 1024**3}]})
            if p == "/queue":
                return self._send_json(200, {"queue_running": [], "queue_pending": []})
            if p == "/object_info":
                return self._send_json(200, object_info_map)
            if p.startswith("/object_info/"):
                node = p.split("/object_info/", 1)[1]
                if node in object_info_map:
                    return self._send_json(200, {node: object_info_map[node]})
                return self._send_json(200, {})
            if p.startswith("/history/"):
                pid = p.split("/history/", 1)[1]
                return self._send_json(200, {
                    pid: {
                        "status": {"completed": True, "status_str": "success"},
                        "outputs": {
                            "14": {"videos": [{"filename": "mock_out.mp4", "subfolder": "", "type": "output"}]}
                        },
                    }
                })
            if p == "/view":
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", str(len(sample_mp4_bytes)))
                self.end_headers()
                self.wfile.write(sample_mp4_bytes)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            ln = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(ln) if ln > 0 else b""
            if self.path.startswith("/upload/"):
                name = f"uploaded_{len(uploaded_names) + 1}.bin"
                uploaded_names.append(name)
                return self._send_json(200, {"name": name, "subfolder": "", "type": "input"})
            if self.path == "/prompt":
                data = json.loads(body.decode("utf-8"))
                submitted_graphs.append(data.get("prompt") or {})
                return self._send_json(200, {"prompt_id": f"pid_{len(submitted_graphs)}"})
            self.send_response(404)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", submitted_graphs


def test_wan22_graphs_and_routing():
    assert graphs.snap_len(80, "wan22") == 81
    assert graphs.snap_dim(760, "wan22") == 768

    # 14B 双噪声模型 + 首尾帧 + 角色 LoRA 注入
    g_dual = graphs.wan22_i2v_graph(
        {"width": 768, "height": 1280, "wan_steps": 20},
        {
            "wan_high_noise": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors",
            "wan_low_noise": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors",
            "wan_encoder": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            "wan_vae": "wan_2.1_vae.safetensors",
        },
        "ohwx_linzhixia, walking in Beijing rain", 123, 81, "wan_dual",
        first_frame="f1.png", last_frame="f2.png",
        loras=[{"name": "linzhixia_wan22.safetensors", "strength": 0.9}],
    )
    types = {n["class_type"] for n in g_dual.values()}
    assert {"UNETLoader", "WanFirstLastFrameToVideo", "KSamplerAdvanced", "LoraLoaderModelOnly"}.issubset(types)
    assert "wan_hi_lora_1" in g_dual and "wan_lo_lora_1" in g_dual

    # 5B 单模 TI2V
    g_5b = graphs.wan22_i2v_graph(
        {"width": 768, "height": 1280},
        {
            "wan_diffusion": "wan2.2_ti2v_5B_fp16.safetensors",
            "wan_encoder": "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
            "wan_vae": "wan2.2_vae.safetensors",
        },
        "cinematic wide shot", 99, 65, "wan_5b", first_frame="f1.png",
    )
    assert g_5b["6"]["class_type"] == "WanImageToVideo" and g_5b["10"]["class_type"] == "KSampler"

    # auto 路由验证：无云端 Key 且 wan22 就绪时，动作/大场面自动路由 comfy_wan22
    eng = engines.resolve_shot_video_engine(
        {"shot_scale": "wide", "prompt": "epic car chase explosion"},
        {"preset": "action_scifi_blockbuster"},
        {"video_i2v_engine": "auto"},
        comfy_ready=True,
        wan22_ready=True,
    )
    assert eng == "comfy_wan22", f"期望 comfy_wan22，实际 {eng}"
    print("  [PASS] Wan 2.2 14B双模 / 5B单模 / LoRA 串联图谱与 auto 多引擎路由全部通过")


def test_full_v3_studio_pipeline():
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        sample_mp4 = root / "_mock_out.mp4"
        _gen_clip(ff, sample_mp4, freq=520, dur=2.0)
        mock_srv, mock_comfy_url, submitted_graphs = _start_mock_v3_comfy(sample_mp4.read_bytes())

        srv = FilmServer(root, port=0, workers=0, auth_password="admin_secret")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"

        try:
            admin = _make_client()
            code, _ = _req(admin, base, "POST", "/api/login", {"password": "admin_secret"})
            assert code == 200

            # 建两个租户用户，验证 v3.0 新路由自动受 IDOR 跨租户拦截保护
            _req(admin, base, "POST", "/api/studio/users", {
                "username": "dir_a", "password": "pass_a123", "role": "editor", "tenant_id": "tenant_a",
            })
            _req(admin, base, "POST", "/api/studio/users", {
                "username": "dir_b", "password": "pass_b123", "role": "editor", "tenant_id": "tenant_b",
            })
            ed_a = _make_client()
            _req(ed_a, base, "POST", "/api/login", {"username": "dir_a", "password": "pass_a123"})
            ed_b = _make_client()
            _req(ed_b, base, "POST", "/api/login", {"username": "dir_b", "password": "pass_b123"})

            # 配置 Mock ComfyUI 节点为常驻 GPU 集群并探活上线
            _req(admin, base, "PUT", "/api/studio/settings", {"comfy_host": mock_comfy_url, "video_i2v_engine": "comfy_wan22"})
            code, _ = _req(admin, base, "POST", "/api/studio/gpu-nodes", {
                "name": "mock-4090-v3", "comfy_url": mock_comfy_url,
                "capabilities": ["h3", "wan22", "liveportrait", "seedvr2"],
            })
            assert code == 201
            _req(admin, base, "POST", "/api/studio/gpu-nodes/probe")

            # 创建项目、角色、分镜
            code, pr = _req(ed_a, base, "POST", "/api/studio/projects", {"name": "v3前沿测试片", "preset": "chinese_viral_skit"})
            assert code == 201
            pid = pr["project"]["id"]
            eid = pr["default_episode"]["id"]

            code, cr = _req(ed_a, base, "POST", f"/api/studio/projects/{pid}/characters", {
                "name": "林知夏", "role": "女主", "look": "26yo Chinese woman, natural black hair",
            })
            assert code == 201
            cid = cr["character"]["id"]

            # 1) 角色专属 LoRA 训练全流程
            p1, p2 = root / "_p1.png", root / "_p2.png"
            _gen_png(ff, p1, "0x335577")
            _gen_png(ff, p2, "0x557799")
            code, _ = _multipart_upload(ed_a, base, f"/api/studio/characters/{cid}/reference", "ref.png", p1.read_bytes(), "image/png")
            assert code == 200
            code, ph = _multipart_upload(ed_a, base, f"/api/studio/characters/{cid}/lora/photos", "angle2.png", p2.read_bytes(), "image/png")
            assert code == 201 and len(ph["dataset_photos"]) == 1

            code, tr = _req(ed_a, base, "POST", f"/api/studio/characters/{cid}/lora/train", {
                "base_model": "wan22", "trigger_word": "ohwx_linzhixia", "rank": 32, "epochs": 10, "dispatch_remote": False,
            })
            assert code == 201 and tr["job"]["sample_count"] == 2
            assert "wan_train_network.py" in tr["command_script"]

            # 下载训练集 bundle.zip 并校验内部结构
            code, zip_bytes = _req(ed_a, base, "GET", f"/api/studio/characters/{cid}/lora/bundle.zip")
            assert code == 200 and isinstance(zip_bytes, (bytes, bytearray))
            with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                names = set(zf.namelist())
                assert {"dataset.toml", "train_lora.sh", "images/sample_001.png", "images/sample_001.txt"}.issubset(names)

            # 拦截伪造权重，放行合法 safetensors 权重
            code, _ = _multipart_upload(ed_a, base, f"/api/studio/characters/{cid}/lora/upload", "bad.safetensors", b"not_a_safetensor")
            assert code == 400
            code, up_w = _multipart_upload(ed_a, base, f"/api/studio/characters/{cid}/lora/upload", "linzhixia_wan22.safetensors", _make_fake_safetensors())
            assert code == 201 and up_w["character"]["lora_status"] == "ready" and up_w["meta"]["tensors"] == 1
            print("  [PASS] 单角色 LoRA 多角度训练集构建、ZIP 打包与 safetensors 校验上传全部通过")

            # 2) 本地 Wan 2.2 生成单镜并自动挂载角色专属 LoRA + 触发词
            code, sr = _req(ed_a, base, "POST", f"/api/studio/episodes/{eid}/shots", {
                "shot_type": "image", "duration": 2.5, "cast": ["林知夏"], "dialogue": "林知夏: 欢迎来到新世界",
                "prompt": "medium shot in warm cafe", "engine_override": "comfy_wan22",
            })
            assert code == 201
            sid = sr["shot"]["id"]
            code, _ = _multipart_upload(ed_a, base, f"/api/studio/shots/{sid}/upload", "first.png", p1.read_bytes(), "image/png")
            assert code == 200

            code, anim = _req(ed_a, base, "POST", f"/api/studio/shots/{sid}/animate")
            assert code == 200 and "comfy_wan22:dual_14b+lora(1)" in anim["source"], f"Wan22 生成结果异常: {code} {anim}"
            last_g = submitted_graphs[-1]
            assert "wan_hi_lora_1" in last_g and "ohwx_linzhixia" in last_g["4"]["inputs"]["text"]
            print("  [PASS] 本地 Wan 2.2 端到端出片与角色专属 LoRA 触发词自动注入全部通过")

            # 3) 真人视频表演驱动（LivePortrait + Wan VACE 二阶段精修）
            drv_mp4 = root / "_selfie_drive.mp4"
            _gen_clip(ff, drv_mp4, freq=380, dur=1.8)
            code, drv_up = _multipart_upload(ed_a, base, f"/api/studio/shots/{sid}/driving-video", "selfie.mp4", drv_mp4.read_bytes(), "video/mp4")
            assert code == 201 and drv_up["duration"] > 1.0

            code, perf = _req(ed_a, base, "POST", f"/api/studio/shots/{sid}/performance-drive", {
                "driving_multiplier": 1.1, "eye_retargeting": True, "lip_retargeting": True, "use_vace_refine": True,
            })
            assert code == 201 and perf["source"] == "liveportrait+vace", f"表演驱动异常: {code} {perf}"
            perf_g = submitted_graphs[-1]
            assert any(n["class_type"] == "LivePortraitProcess" for n in perf_g.values())
            assert any(n["class_type"] == "WanVaceToVideo" for n in perf_g.values())
            print("  [PASS] 真人视频表演驱动（自拍上传 + LivePortrait + Wan VACE 精修）全部通过")

            # 4) 时间轴关键帧动画曲线 + 独立人声增益快封实渲染
            kfs = [
                {"t": 0.0, "scale": 1.0, "x": 0.0, "y": 0.0, "opacity": 0.0, "easing": "ease_in_out"},
                {"t": 0.5, "scale": 1.22, "x": 0.05, "y": -0.03, "opacity": 1.0, "easing": "ease_in_out"},
                {"t": 1.0, "scale": 1.12, "x": 0.0, "y": 0.0, "opacity": 1.0, "easing": "ease_out"},
            ]
            code, ap_tl = _req(ed_a, base, "POST", f"/api/studio/episodes/{eid}/timeline/apply", {
                "clips": [{"shot_id": sid, "keyframes": kfs, "audio_gain": 1.35}],
            })
            assert code == 200 and ap_tl["ok"]
            code, tl = _req(ed_a, base, "GET", f"/api/studio/episodes/{eid}/timeline")
            assert code == 200 and len(tl["clips"][0]["keyframes"]) == 3 and abs(tl["clips"][0]["audio_gain"] - 1.35) < 0.01

            code, fr = _req(ed_a, base, "POST", f"/api/studio/episodes/{eid}/fast-repack")
            assert code == 200 and fr["ok"] and fr.get("keyframes_applied") == 1, f"关键帧快封异常: {code} {fr}"
            print("  [PASS] 时间轴多点关键帧曲线与独立人声增益快封实渲染全部通过")

            # 5) 局部穿帮重绘（高清底图抽帧 + 无卡秒级 delogo + GPU Wan VACE 生成式重绘）
            code, frame_jpg = _req(ed_a, base, "GET", f"/api/studio/shots/{sid}/frame-preview?pos=0.5")
            assert code == 200 and isinstance(frame_jpg, (bytes, bytearray)) and frame_jpg[:2] == b"\xff\xd8"

            code, dl = _req(ed_a, base, "POST", f"/api/studio/shots/{sid}/inpaint", {
                "mode": "delogo_clean",
                "boxes": [{"x": 0.15, "y": 0.2, "w": 0.25, "h": 0.15}],
                "feather": 8,
            })
            assert code == 201 and dl["source"] == "inpaint:delogo_clean", f"delogo 异常: {code} {dl}"

            code, vc = _req(ed_a, base, "POST", f"/api/studio/shots/{sid}/inpaint", {
                "mode": "wan_vace",
                "boxes": [{"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.25}],
                "strokes": [{"points": [[0.4, 0.45], [0.45, 0.48]], "radius": 0.04}],
                "prompt": "natural five-finger right hand holding teacup",
                "denoise": 0.72,
            })
            assert code == 201 and vc["source"] == "wan_vace:inpaint", f"Wan VACE 重绘异常: {code} {vc}"
            vace_g = submitted_graphs[-1]
            assert any(n["class_type"] == "WanVaceToVideo" for n in vace_g.values())
            assert any(n["class_type"] == "ImageCompositeMasked" for n in vace_g.values())
            assert "vace_lora_1" in vace_g
            print("  [PASS] 局部穿帮重绘（抽帧底图 / 无卡 delogo / GPU Wan VACE + LoRA 注入）全部通过")

            # 6) 新路由多租户 IDOR 拦截复核
            for m, p_bad, b_bad in [
                ("GET", f"/api/studio/characters/{cid}/lora", None),
                ("GET", f"/api/studio/shots/{sid}/frame-preview", None),
                ("POST", f"/api/studio/shots/{sid}/inpaint", {"mode": "delogo_clean", "boxes": [{"x": 0.1, "y": 0.1, "w": 0.2, "h": 0.2}]}),
                ("POST", f"/api/studio/shots/{sid}/performance-drive", {}),
            ]:
                c_bad, _ = _req(ed_b, base, m, p_bad, b_bad)
                assert c_bad == 403, f"跨租户访问 {m} {p_bad} 应 403，实际 {c_bad}"
            print("  [PASS] v3.0 全部新增路由自动受全站多租户 IDOR 403 拦截保护")

        finally:
            srv.stop()
            mock_srv.shutdown()


if __name__ == "__main__":
    print("Running v3.0 Frontier Cinema regression suite...")
    test_wan22_graphs_and_routing()
    test_full_v3_studio_pipeline()
    print("ALL v3.0 FRONTIER CINEMA TESTS PASSED!")
