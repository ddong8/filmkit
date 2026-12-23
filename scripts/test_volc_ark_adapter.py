"""火山方舟 Ark (Seedance 2.0 / 2.5) 适配层与演播台全链路单元测试（零网络、纯 Mock、跨平台 CI 兼容）。"""
import http.cookiejar
import io
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from filmkit.serve import engines
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import StudioStore


class _FakeResp:
    def __init__(self, payload):
        if isinstance(payload, (dict, list)):
            self._raw = json.dumps(payload).encode("utf-8")
        else:
            self._raw = bytes(payload)

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_resolve_endpoint_versions():
    assert engines._resolve_endpoint("https://llm.textmind-gz.com/v1", "/chat/completions") == (
        "https://llm.textmind-gz.com/v1/chat/completions"
    )
    assert engines._resolve_endpoint("https://ark.cn-beijing.volces.com/api/v3", "/images/generations") == (
        "https://ark.cn-beijing.volces.com/api/v3/images/generations"
    )
    assert engines._resolve_endpoint("https://oneapi.example.com", "/models") == (
        "https://oneapi.example.com/v1/models"
    )


def test_is_volc_ark_detection():
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
    }) is True
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://ark.ap-southeast.bytepluses.com/api/v3",
    }) is True
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://proxy.example.com/api/v3",
        "video_api_model": "doubao-seedance-2-0-mini-260615",
    }) is True
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://proxy.example.com/api/v3/contents/generations/tasks",
        "video_api_model": "custom-endpoint-id",
    }) is True
    # 非火山方舟的 /api/v3 商业网关（如 Kling）不得误判为火山方舟
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://api.klingai.com/api/v3",
        "video_api_model": "kling-3.0",
    }) is False
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "openai_compat",
        "video_api_base_url": "https://oneapi.example.com/v1",
    }) is False
    assert engines.is_volc_ark_video_settings({
        "video_i2v_engine": "comfy_h3",
        "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
    }) is False


def test_volc_ark_no_first_frame_and_audio_compile():
    captured_reqs = []
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + (b"\x00" * 16000)

    def fake_urlopen(req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        body = json.loads(req.data.decode("utf-8")) if getattr(req, "data", None) else None
        captured_reqs.append((method, url, body))
        if url.endswith("/contents/generations/tasks") and method == "POST":
            return _FakeResp({"id": "cgt-test-001", "status": "queued"})
        if url.endswith("/contents/generations/tasks/cgt-test-001") and method == "GET":
            if len([r for r in captured_reqs if r[0] == "GET"]) == 1:
                return _FakeResp({"id": "cgt-test-001", "status": "running"})
            return _FakeResp({
                "id": "cgt-test-001",
                "status": "succeeded",
                "content": {"video_url": "https://cdn.example.invalid/out.mp4"},
            })
        if url == "https://cdn.example.invalid/out.mp4":
            return _FakeResp(fake_mp4)
        raise AssertionError(f"Unexpected request: {method} {url}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        out_mp4 = td_path / "assets" / "demo_ep" / "shot_01.mp4"
        st = {
            "video_i2v_engine": "openai_compat",
            "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
            "video_api_key": "dummy-key-never-logged",
            "video_api_model": "doubao-seedance-2-0-mini-260615",
            "volc_seedance_resolution": "720p",
        }
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), mock.patch("time.sleep", return_value=None):
            p, src = engines.animate_shot_i2v(
                None,
                "Warm sunlit tea table in a Beijing apartment",
                "vertical",
                4.0,
                st,
                out_mp4,
                dialogue="小明：今天天气真不错！",
            )
        assert p.is_file() and p.stat().st_size == len(fake_mp4)
        assert src == "volc_ark_audio:doubao-seedance-2-0-mini-260615"
        post_body = captured_reqs[0][2]
        assert post_body["model"] == "doubao-seedance-2-0-mini-260615"
        assert post_body["ratio"] == "9:16"
        assert post_body["resolution"] == "720p"
        assert post_body["duration"] == 4
        assert post_body["generate_audio"] is True
        assert len(post_body["content"]) == 1 and post_body["content"][0]["type"] == "text"
        prompt_text = post_body["content"][0]["text"]
        assert "standard Mainland Mandarin Chinese" in prompt_text
        assert "luminous skin" in prompt_text.lower() and "zero beauty filter" not in prompt_text.lower()

        # Verify studio_store treats volc_ark_audio as native dialogue (tts: none)
        store = StudioStore(td_path / "studio.db")
        try:
            store.update_settings({"tts_engine": "edge_tts", "upscale_enabled": False})
            proj = store.create_project("Test", slug="demo", default_engine="external")
            ep = store.create_episode(proj["id"], "Ep1", slug="ep1", engine="external")
            shot = store.add_shot(ep["id"], dialogue="小明：今天天气真不错！", subtitle="今天天气真不错！", duration=4.0)
            store.add_shot_candidate(shot["id"], path="assets/demo_ep/shot_01.mp4", kind="clip", source=src)
            cfg, _ = store.compile_episode_config(td_path, ep["id"])
            assert cfg.get("tts") == "none", f"Expected tts=none for volc_ark_audio, got {cfg.get('tts')}"
            assert cfg.get("upscale") is False
        finally:
            store.close()


def test_volc_ark_first_frame_silent_and_seedance_25_duration():
    captured_bodies = []
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + (b"\x00" * 16000)

    def fake_urlopen(req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        if getattr(req, "data", None):
            captured_bodies.append(json.loads(req.data.decode("utf-8")))
        if url.endswith("/contents/generations/tasks") and method == "POST":
            return _FakeResp({"id": "cgt-test-002", "status": "succeeded", "content": {"video_url": "https://cdn.example.invalid/out2.mp4"}})
        if url == "https://cdn.example.invalid/out2.mp4":
            return _FakeResp(fake_mp4)
        raise AssertionError(f"Unexpected request: {method} {url}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        img_path = td_path / "first.png"
        img_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 128)
        out_mp4 = td_path / "out2.mp4"
        st = {
            "video_i2v_engine": "openai_compat",
            "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
            "video_api_key": "dummy-key",
            "video_api_model": "doubao-seedance-2-5-260628",
        }
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            p, src = engines.animate_shot_i2v(
                img_path,
                "Macro product showcase on wooden desk",
                "landscape",
                25.0,
                st,
                out_mp4,
                dialogue="",
            )
        assert p.is_file() and p.stat().st_size == len(fake_mp4)
        assert src == "volc_ark:doubao-seedance-2-5-260628"
        body = captured_bodies[0]
        assert body["ratio"] == "16:9"
        assert body["duration"] == 25
        assert body["generate_audio"] is False
        assert len(body["content"]) == 2
        assert body["content"][1]["type"] == "image_url"
        assert body["content"][1]["role"] == "first_frame"


def test_volc_ark_poll_transient_retry_and_url_scheme_guard():
    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + (b"\x00" * 16000)
    poll_calls = {"n": 0}

    def fake_urlopen_retry(req, timeout=30):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        method = req.get_method() if hasattr(req, "get_method") else "GET"
        if url.endswith("/contents/generations/tasks") and method == "POST":
            return _FakeResp({"id": "cgt-retry-001", "status": "queued"})
        if url.endswith("/contents/generations/tasks/cgt-retry-001") and method == "GET":
            poll_calls["n"] += 1
            if poll_calls["n"] == 1:
                raise urllib.error.HTTPError(url, 502, "Bad Gateway", {}, io.BytesIO(b"upstream busy"))
            if poll_calls["n"] == 2:
                raise urllib.error.URLError("temporary dns glitch")
            return _FakeResp({
                "id": "cgt-retry-001",
                "status": "succeeded",
                "content": {"video_url": "https://cdn.example.invalid/recovered.mp4"},
            })
        if url == "https://cdn.example.invalid/recovered.mp4":
            return _FakeResp(fake_mp4)
        raise AssertionError(f"Unexpected request: {method} {url}")

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        st = {
            "video_i2v_engine": "openai_compat",
            "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
            "video_api_key": "dummy-key",
            "video_api_model": "doubao-seedance-2-0-mini-260615",
        }
        out_mp4 = td_path / "recovered.mp4"
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen_retry), mock.patch("time.sleep", return_value=None):
            p, src = engines.animate_shot_i2v(
                None, "Quiet alley at dusk", "vertical", 5.0, st, out_mp4, dialogue="", preset="suspense_anime"
            )
        assert poll_calls["n"] == 3
        assert p.is_file() and src == "volc_ark:doubao-seedance-2-0-mini-260615"

        # 拒绝非 http(s) 成片地址（防 file:// SSRF）
        def fake_urlopen_bad_scheme(req, timeout=30):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("/contents/generations/tasks"):
                return _FakeResp({
                    "id": "cgt-bad-001",
                    "status": "succeeded",
                    "content": {"video_url": "file:///etc/passwd"},
                })
            raise AssertionError(f"Should not fetch non-http URL: {url}")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen_bad_scheme):
            try:
                engines.animate_shot_i2v(None, "test", "vertical", 5.0, st, td_path / "bad.mp4")
                raise AssertionError("Expected RuntimeError for file:// video_url")
            except RuntimeError as e:
                assert "非法" in str(e)


def test_volc_ark_studio_api_settings_and_no_first_frame_batch():
    def _api(op, url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        hdrs = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        with op.open(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    fake_mp4 = b"\x00\x00\x00\x18ftypmp42" + (b"\x00" * 16000)
    seen_resolutions = []

    def fake_animate(image_path, prompt, aspect, duration, settings, out_path, **kw):
        assert image_path is None, f"Expected no first frame image, got {image_path}"
        seen_resolutions.append(settings.get("volc_seedance_resolution"))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(fake_mp4)
        model = settings.get("video_api_model") or "doubao-seedance-2-0-mini-260615"
        tag = "volc_ark_audio" if (kw.get("dialogue") or kw.get("sfx")) else "volc_ark"
        return out_path, f"{tag}:{model}"

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="pw")
        srv.start()
        t = threading.Thread(target=srv.run_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _api(op, f"{base}/api/login", "POST", {"password": "pw"})

            # 1) volc_seedance_resolution 可通过设置接口持久化
            code, sres = _api(op, f"{base}/api/studio/settings", "PUT", {
                "video_i2v_engine": "openai_compat",
                "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
                "video_api_key": "dummy-ark-key",
                "video_api_model": "doubao-seedance-2-0-mini-260615",
                "volc_seedance_resolution": "1080p",
            })
            assert code == 200
            assert sres["settings"]["volc_seedance_resolution"] == "1080p"

            # 2) 无静态首帧图单镜直出 + 整集并发批量直出
            _, pres = _api(op, f"{base}/api/studio/projects", "POST", {"name": "火山直出测试"})
            eid = pres["default_episode"]["id"]
            _, s1 = _api(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                "prompt": "Beijing courtyard in warm morning light",
                "dialogue": "爷爷：这天气真好。",
                "duration": 5.0,
            })
            _, s2 = _api(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                "prompt": "Warm tea poured into ceramic cup",
                "dialogue": "奶奶：快趁热喝。",
                "duration": 5.0,
            })
            _, s3 = _api(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                "prompt": "Cat sleeping on windowsill",
                "dialogue": "",
                "duration": 4.0,
            })
            with mock.patch.object(engines, "animate_shot_i2v", side_effect=fake_animate):
                code_a, ares = _api(op, f"{base}/api/studio/shots/{s1['shot']['id']}/animate", "POST")
                assert code_a == 200
                assert ares["source"] == "volc_ark_audio:doubao-seedance-2-0-mini-260615"

                code_b, _ = _api(op, f"{base}/api/studio/episodes/{eid}/batch-animate", "POST", {
                    "force": False,
                    "chain_frames": True,
                })
                assert code_b == 200
                deadline = time.time() + 15
                batch = {}
                while time.time() < deadline:
                    _, bst = _api(op, f"{base}/api/studio/episodes/{eid}/batch-status")
                    batch = bst["batch"]
                    if not batch.get("running"):
                        break
                    time.sleep(0.1)
                assert batch.get("succeeded") == 2 and batch.get("failed") == 0, batch
            assert seen_resolutions == ["1080p", "1080p", "1080p"]
            cfg, _ = srv.studio.compile_episode_config(root, eid)
            assert cfg.get("tts") == "none"
            assert cfg.get("upscale") is False
        finally:
            srv.stop()


if __name__ == "__main__":
    test_resolve_endpoint_versions()
    test_is_volc_ark_detection()
    test_volc_ark_no_first_frame_and_audio_compile()
    test_volc_ark_first_frame_silent_and_seedance_25_duration()
    test_volc_ark_poll_transient_retry_and_url_scheme_guard()
    test_volc_ark_studio_api_settings_and_no_first_frame_batch()
    print("ALL_VOLC_ARK_ADAPTER_TESTS_PASSED")
