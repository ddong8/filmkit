"""火山方舟 Ark (Seedance 2.0 / 2.5) 最小适配层单元测试（零网络、纯 Mock、跨平台 CI 兼容）。"""
import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

APP_ROOT = Path(__file__).resolve().parents[1]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from filmkit.serve import engines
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


if __name__ == "__main__":
    test_resolve_endpoint_versions()
    test_is_volc_ark_detection()
    test_volc_ark_no_first_frame_and_audio_compile()
    test_volc_ark_first_frame_silent_and_seedance_25_duration()
    print("ALL_VOLC_ARK_ADAPTER_TESTS_PASSED")
