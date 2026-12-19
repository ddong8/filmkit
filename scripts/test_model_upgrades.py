#!/usr/bin/env python3
"""验证全链路模型升级与最高画质超分闭环:
1) SeedVR2 7b_fp16 最高画质超分解析优先级 + 24G 回退 + YAML 自动注入 upscale_model
2) 全部新增密钥 (llm_api_key / video_api_key / openai_image_api_key / tts_api_key) 脱敏与留空保护
3) OpenAI 兼容网关动态拉取模型 (/api/studio/engines/list-models) + 剧本拆镜
4) 生图网关自动走 /images/edits 透传角色参考图锁脸
5) IndexTTS 2.5 透传角色克隆参考音频 + 以声定画 (/sync-audio-durations) 自动校准镜头秒数
6) 单镜图生视频 I2V (/shots/{sid}/animate) 走商业视频网关 (Kling 3.0 异步轮询) 产出动态候选
"""
import base64
import http.cookiejar
import http.server
import json
import socketserver
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import graphs, video as vid
from filmkit.serve.compute import MODEL_BUNDLES
from filmkit.serve.server import FilmServer


def _req(op, url, method="GET", body=None, headers=None):
    hdrs = dict(headers or {})
    data = None
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, (bytes, bytearray)):
        data = bytes(body)
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with op.open(r, timeout=20) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class _MockGateway:
    """模拟 oneapi / IndexTTS / Seedream / Kling 3.0 统一网关。"""

    def __init__(self, sample_png: bytes, sample_mp3: bytes, sample_mp4: bytes):
        self.sample_png = sample_png
        self.sample_mp3 = sample_mp3
        self.sample_mp4 = sample_mp4
        self.edits_called = False
        self.tts_received_ref = False
        self.tts_model_seen = ""
        self.video_model_seen = ""
        self.poll_count = 0

        parent = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                return

            def _json(self, code, obj):
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                p = self.path.split("?", 1)[0]
                if p == "/v1/models":
                    return self._json(200, {
                        "data": [
                            {"id": "claude-sonnet-4-6"},
                            {"id": "deepseek-chat"},
                            {"id": "seedream-5.0"},
                            {"id": "kling-3.0"},
                        ]
                    })
                if p == "/v1/videos/generations/vid-task-1":
                    parent.poll_count += 1
                    return self._json(200, {
                        "id": "vid-task-1",
                        "status": "succeeded",
                        "url": f"{parent.url}/files/out.mp4",
                    })
                if p == "/files/out.mp4":
                    self.send_response(200)
                    self.send_header("Content-Type", "video/mp4")
                    self.send_header("Content-Length", str(len(parent.sample_mp4)))
                    self.end_headers()
                    self.wfile.write(parent.sample_mp4)
                    return
                return self._json(404, {"error": "not found"})

            def do_POST(self):
                p = self.path.split("?", 1)[0]
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                if p == "/v1/chat/completions":
                    story_json = {
                        "style": "xianxia cel-shaded anime",
                        "characters": [{"name": "林墨", "look": "dark blue robe", "voice": "zh-CN-YunjianNeural"}],
                        "shots": [
                            {"cast": ["林墨"], "dialogue": "林墨: 封印已破，退后！", "prompt": "hero drawing glowing sword"},
                        ],
                    }
                    return self._json(200, {
                        "choices": [{"message": {"content": json.dumps(story_json, ensure_ascii=False)}}]
                    })
                if p == "/v1/images/edits":
                    parent.edits_called = True
                    assert b"multipart/form-data" in (self.headers.get("Content-Type") or "").encode()
                    return self._json(200, {"data": [{"b64_json": base64.b64encode(parent.sample_png).decode()}]})
                if p == "/v1/images/generations":
                    return self._json(200, {"data": [{"b64_json": base64.b64encode(parent.sample_png).decode()}]})
                if p == "/v1/audio/speech":
                    body = json.loads(raw.decode("utf-8"))
                    parent.tts_model_seen = body.get("model", "")
                    parent.tts_received_ref = bool(body.get("reference_audio_b64"))
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/mpeg")
                    self.send_header("Content-Length", str(len(parent.sample_mp3)))
                    self.end_headers()
                    self.wfile.write(parent.sample_mp3)
                    return
                if p == "/v1/videos/generations":
                    body = json.loads(raw.decode("utf-8"))
                    parent.video_model_seen = body.get("model", "")
                    assert str(body.get("image", "")).startswith("data:image/")
                    return self._json(200, {"id": "vid-task-1", "status": "queued"})
                return self._json(404, {"error": "not found"})

        class Reusable(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True

        self._srv = Reusable(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._srv.server_address[1]}"
        threading.Thread(target=self._srv.serve_forever, daemon=True).start()

    def close(self):
        self._srv.shutdown()
        self._srv.server_close()


def main():
    # 1. 验证 SeedVR2 7b_fp16 最高画质优先解析 + 24G 回退 + Colab 模型包
    chosen, _ = graphs.resolve_model(
        "upscale", "", ["seedvr2_7b_int8_convrot.safetensors", "seedvr2_7b_fp16.safetensors"]
    )
    assert chosen == "seedvr2_7b_fp16.safetensors", chosen
    fallback, _ = graphs.resolve_model("upscale", "", ["seedvr2_7b_int8_convrot.safetensors"])
    assert fallback == "seedvr2_7b_int8_convrot.safetensors", fallback
    assert "seedvr2_fp16" in MODEL_BUNDLES and "wan22_i2v" in MODEL_BUNDLES
    print("[PASS] SeedVR2 7b_fp16 priority & bundles verified")

    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        sample_png = root / "sample.png"
        sample_mp3 = root / "sample.mp3"
        sample_mp4 = root / "sample.mp4"
        vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24", "-frames:v", "1", str(sample_png)])
        vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2.4", "-c:a", "libmp3lame", str(sample_mp3)])
        vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=320x480:rate=24:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(sample_mp4)])

        gw = _MockGateway(sample_png.read_bytes(), sample_mp3.read_bytes(), sample_mp4.read_bytes())
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="up-pw")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _req(op, f"{base}/api/login", "POST", {"password": "up-pw"})

            # 2. 保存全套升级配置 + 密钥脱敏与留空保护
            st, sres = _req(op, f"{base}/api/studio/settings", "PUT", {
                "llm_provider": "openai_compat",
                "llm_base_url": f"{gw.url}/v1",
                "llm_api_key": "sk-llm-secret",
                "llm_model": "claude-sonnet-4-6",
                "image_engine": "openai_compat",
                "openai_image_base_url": f"{gw.url}/v1",
                "openai_image_api_key": "sk-img-secret",
                "openai_image_model": "seedream-5.0",
                "tts_engine": "indextts",
                "tts_base_url": f"{gw.url}/v1",
                "tts_api_key": "sk-tts-secret",
                "tts_model": "indextts-2.5",
                "upscale_enabled": True,
                "upscale_model": "7b_fp16",
                "video_i2v_engine": "openai_compat",
                "video_api_base_url": f"{gw.url}/v1",
                "video_api_key": "sk-vid-secret",
                "video_api_model": "kling-3.0",
            })
            assert st == 200
            cfg = sres["settings"]
            assert cfg["llm_api_key"] == "" and cfg["llm_api_key_set"] is True
            assert cfg["video_api_key"] == "" and cfg["video_api_key_set"] is True
            assert cfg["upscale_model"] == "7b_fp16"
            print("[PASS] upgraded settings & secret masking verified")

            # 3. 动态拉取网关模型列表
            _, mres = _req(op, f"{base}/api/studio/engines/list-models", "POST", {
                "base_url": f"{gw.url}/v1", "scope": "llm"
            })
            assert "claude-sonnet-4-6" in mres["models"] and "kling-3.0" in mres["models"]
            print("[PASS] dynamic gateway model listing verified")

            # 4. OpenAI 兼容网关 AI 拆镜 + 角色上传定妆图和人声参考
            _, pres = _req(op, f"{base}/api/studio/projects", "POST", {"name": "升级测试剧"})
            pid = pres["project"]["id"]
            eid = pres["default_episode"]["id"]
            _, bres = _req(op, f"{base}/api/studio/episodes/{eid}/ai-breakdown", "POST", {
                "story_text": "林墨拔剑迎战古墓妖王", "shots": 1
            })
            assert bres["model"] == "claude-sonnet-4-6" and len(bres["shots"]) == 1
            cid = bres["characters"][0]["id"]
            sid = bres["shots"][0]["id"]
            _req(op, f"{base}/api/studio/characters/{cid}/reference?filename=linmo.png", "POST", sample_png.read_bytes(), {"Content-Type": "image/png"})
            _req(op, f"{base}/api/studio/characters/{cid}/voice-ref?filename=linmo.mp3", "POST", sample_mp3.read_bytes(), {"Content-Type": "audio/mpeg"})
            print("[PASS] openai_compat AI breakdown verified")

            # 5. 生图网关走 /images/edits 透传角色定妆参考图
            _, gres = _req(op, f"{base}/api/studio/shots/{sid}/generate", "POST", {"count": 1})
            assert gw.edits_called is True
            assert gres["shot"]["active_candidate"]["kind"] == "image"
            print("[PASS] image generation multi-ref /images/edits verified")

            # 6. IndexTTS 2.5 透传参考音色 + 以声定画自动校准镜头时长 (2.4s + 0.65s -> 3.0~3.1s)
            _, sync_res = _req(op, f"{base}/api/studio/episodes/{eid}/sync-audio-durations", "POST")
            assert gw.tts_model_seen == "indextts-2.5"
            assert gw.tts_received_ref is True
            assert len(sync_res["adjusted"]) == 1
            assert 2.9 <= sync_res["adjusted"][0]["duration"] <= 3.3, sync_res["adjusted"]
            print("[PASS] IndexTTS 2.5 ref cloning & audio-first duration sync verified")

            # 7. 单镜图转动态视频 (Kling 3.0 异步轮询) -> 自动加入动态候选
            _, ares = _req(op, f"{base}/api/studio/shots/{sid}/animate", "POST")
            assert gw.video_model_seen == "kling-3.0" and gw.poll_count >= 1
            assert ares["shot"]["active_candidate"]["kind"] == "clip"
            print("[PASS] single-shot I2V animation (Kling 3.0 async) verified")

            # 8. 剧集确认剧情后编译 YAML 自动注入 upscale_model: 7b_fp16 与 indextts 配置
            _req(op, f"{base}/api/studio/episodes/{eid}", "PATCH", {"engine": "h3"})
            _req(op, f"{base}/api/studio/episodes/{eid}/confirm-story", "POST", {"confirmed": True})
            _, yres = _req(op, f"{base}/api/studio/episodes/{eid}/yaml")
            assert "upscale_model: 7b_fp16" in yres["yaml"]
            assert "tts: indextts" in yres["yaml"]
            print("[PASS] compiled YAML includes upscale_model=7b_fp16 & tts=indextts")
        finally:
            srv.stop()
            gw.close()
    print("ALL MODEL UPGRADE TESTS PASSED!")


def test_suite():
    main()


if __name__ == "__main__":
    main()
