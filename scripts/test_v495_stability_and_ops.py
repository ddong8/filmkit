#!/usr/bin/env python3
"""v4.9.5 离线回归测试：显存碎片预防、>80MB 大文件分片上传、演播台重拍自动刷流、鼻尖字面涂色清洗。"""
from __future__ import annotations

import hashlib
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit.comfy import ComfyClient


def test_free_cache_if_idle_respects_busy_and_preserves_loaded_model() -> None:
    c = ComfyClient("http://127.0.0.1:18188")
    calls: list[tuple[str, dict]] = []
    c._active_model_key = "h3:ref2va"
    c.post = lambda path, data, **kw: calls.append((path, dict(data))) or {}  # type: ignore[method-assign]

    # 后端繁忙时绝不调用 /free（严守 R-NO-FREE-BUSY-BACKEND）
    c.busy = lambda: True  # type: ignore[method-assign]
    assert c.free_cache_if_idle() is False
    assert calls == []
    assert c._active_model_key == "h3:ref2va"

    # 后端空闲时轻量清碎片且保留已加载主权重标记
    c.busy = lambda: False  # type: ignore[method-assign]
    assert c.free_cache_if_idle() is True
    assert calls == [("/free", {"unload_models": False, "free_memory": True})]
    assert c._active_model_key == "h3:ref2va"


def test_upload_chunked_to_remote_splits_large_file_and_verifies_sha256() -> None:
    c = ComfyClient("http://127.0.0.1:18188")
    uploaded: dict[str, bytes] = {}

    def fake_upload(path, overwrite=True, **kw):
        p = Path(path)
        uploaded[p.name] = p.read_bytes()
        return {"name": p.name}

    c.upload = fake_upload  # type: ignore[method-assign]

    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        big = td_p / "xqz_shen_test.safetensors"
        payload = (b"FILMKIT_LORA_CHUNK_TEST_" * 120_000)  # ~2.88 MB
        big.write_bytes(payload)
        expected_sha = hashlib.sha256(payload).hexdigest()

        # 以 1MB 分片阈值测试真实分片与远端合并 SHA256 校验
        remote_out = td_p / "reassembled.safetensors"

        def fake_exec(code: str) -> str:
            # 将远端 /content/ComfyUI/input 指向本地内存字典模拟远端文件
            in_dir = td_p / "input"
            in_dir.mkdir(exist_ok=True)
            for nm, b in uploaded.items():
                (in_dir / nm).write_bytes(b)
            patched = code.replace("'/content/ComfyUI/input'", repr(str(in_dir)))
            ns: dict[str, object] = {}
            exec(compile(patched, "<fake_remote>", "exec"), ns)
            return f"CHUNK_REASM_OK {remote_out.stat().st_size} {expected_sha[:12]}"

        res = c.upload_chunked_to_remote(big, str(remote_out), fake_exec, chunk_mb=1, threshold_mb=1)
        assert res["chunks"] == 3, res
        assert res["bytes"] == len(payload)
        assert res["sha256"] == expected_sha
        assert remote_out.read_bytes() == payload


def test_cinematography_sanitizes_literal_nose_stain_without_limiting_creativity() -> None:
    shot = {
        "idx": 2,
        "refs": ["adult", "kid"],
        "cast_names": {"adult": "Lin Wan", "kid": "Little Lin Wan"},
        "voices": {"adult": "warm female Mandarin voice", "kid": "bright girl Mandarin voice"},
        "location": "Warm sunset alley",
        "beats": [
            {
                "at": 0.0,
                "speaker": "adult",
                "focus": "adult",
                "scale": "closeup",
                "camera": "65mm closeup",
                "action": "{adult} lifts her eyes straight into the lens, the tip of her nose flushing pink",
                "micro_acting": "slow exhale as her nose tip reddens and lips curve softly",
                "line": "阳台还没有，就是常吃泡面。",
                "tone": "soft choked warmth",
            }
        ],
    }
    p = cine.build_multishot_scene_prompt(shot)
    low = p.lower()
    assert "flushing pink" not in low, p
    assert "nose tip reddens" not in low, p
    assert "natural even skin tone" in low, p


def test_studio_frontend_reloads_video_when_episode_updated() -> None:
    src = (ROOT / "web" / "src" / "components" / "StoryboardStudio.tsx").read_text(encoding="utf-8")
    assert "episodeVideoRev" in src
    assert "episode?.updated_at" in src
    assert "[episode?.id, hasEpisodeVideo, episodeVideoRev]" in src


if __name__ == "__main__":
    test_free_cache_if_idle_respects_busy_and_preserves_loaded_model()
    test_upload_chunked_to_remote_splits_large_file_and_verifies_sha256()
    test_cinematography_sanitizes_literal_nose_stain_without_limiting_creativity()
    test_studio_frontend_reloads_video_when_episode_updated()
    print("[ALL PASS] v4.9.5 显存碎片预防 + 分片上传 + 演播台自动刷流 + 字面色块清洗全通")
