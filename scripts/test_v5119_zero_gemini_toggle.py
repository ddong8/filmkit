#!/usr/bin/env python3
"""v5.11.9 回归测试：FILMKIT_ZERO_GEMINI=1 双渠道零扣费开关（完整保留 Gemini API 渠道随时切回）。
1) FILMKIT_ZERO_GEMINI=1 时：_ensure_bgm 跳过 Lyria 自动改走自有云端 GPU 开源配乐（ACE-Step/MusicGen），零 Gemini HTTP 调用；
2) FILMKIT_ZERO_GEMINI=1 时：vlm_qc 与 audio_sync 秒级跳过 Gemini 在线扣费，但本地人脸硬门禁仍完整生效；
3) FILMKIT_ZERO_GEMINI=0（默认）时：Gemini API 渠道完整保留可用。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_01_zero_gemini_bgm_routes_to_remote_gpu_and_preserves_lyria_when_off() -> None:
    from filmkit import google_models as gm
    from filmkit import production as prod

    gm.reset_gemini_fatal_error()
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        sess_file = td_p / "g4_sess.json"
        sess_file.write_text(json.dumps({"control_url": "https://fake-ctrl.example", "control_token": "tok123"}), encoding="utf-8")
        bgm_path = td_p / "score.mp3"

        spec = SimpleNamespace(
            bgm_file=bgm_path,
            bgm_prompt="Modern prestige medical suspense underscore",
            shots=[{"idx": 1, "emotion": "tension"}],
            session_file=sess_file,
        )

        lyria_calls = {"n": 0}
        gpu_calls = {"n": 0}

        def fake_lyria(prompt, dst, **_kw):
            lyria_calls["n"] += 1
            Path(dst).write_bytes(b"ID3" + b"\x00" * 20000)
            return {"model": "lyria-4", "bytes": 20003}

        def fake_gpu_bgm(ctrl_url, ctrl_tok, prompt, dst, **_kw):
            gpu_calls["n"] += 1
            assert ctrl_url == "https://fake-ctrl.example" and ctrl_tok == "tok123"
            Path(dst).write_bytes(b"ID3" + b"\x00" * 20000)
            return {"engine": "acestep", "model": "ACE-Step-v1-3.5B", "bytes": 20003}

        # 1a) FILMKIT_ZERO_GEMINI=1 -> 0 次 Lyria，直接走自有 GPU 开源配乐
        with mock.patch.dict(os.environ, {"FILMKIT_ZERO_GEMINI": "1"}, clear=False), \
             mock.patch("filmkit.sfx.generate_lyria_bgm", side_effect=fake_lyria), \
             mock.patch("filmkit.sfx.generate_remote_gpu_bgm", side_effect=fake_gpu_bgm), \
             mock.patch("filmkit.video.find_ffprobe", return_value="ffprobe"), \
             mock.patch("filmkit.video.probe_duration", return_value=0.0):
            assert gm.zero_gemini_mode()
            out = prod._ensure_bgm(spec, "fake-gemini-key", "ffmpeg", 60.0)
            assert out == bgm_path and lyria_calls["n"] == 0 and gpu_calls["n"] == 1

        # 1b) FILMKIT_ZERO_GEMINI=0 -> Gemini Lyria 渠道完整保留可用
        bgm_path.unlink(missing_ok=True)
        bgm_path.with_suffix(".mp3.meta.json").unlink(missing_ok=True)
        with mock.patch.dict(os.environ, {"FILMKIT_ZERO_GEMINI": "0"}, clear=False), \
             mock.patch("filmkit.sfx.generate_lyria_bgm", side_effect=fake_lyria), \
             mock.patch("filmkit.sfx.generate_remote_gpu_bgm", side_effect=fake_gpu_bgm), \
             mock.patch("filmkit.video.find_ffprobe", return_value="ffprobe"), \
             mock.patch("filmkit.video.probe_duration", return_value=0.0):
            assert not gm.zero_gemini_mode()
            out = prod._ensure_bgm(spec, "fake-gemini-key", "ffmpeg", 60.0)
            assert out == bgm_path and lyria_calls["n"] == 1 and gpu_calls["n"] == 1

    print("[PASS] 1) FILMKIT_ZERO_GEMINI=1 自动切云端 GPU 开源配乐，关闭后 Lyria 渠道无缝恢复")


def test_02_zero_gemini_skips_vlm_and_asr_but_keeps_local_face_gate() -> None:
    from filmkit import google_models as gm
    from filmkit.pipeline import audio_sync, vlm_qc

    gm.reset_gemini_fatal_error()
    with tempfile.TemporaryDirectory() as td:
        fake_clip = Path(td) / "clip.mp4"
        fake_clip.write_bytes(b"fake")
        fake_ref = Path(td) / "ref.jpg"
        fake_ref.write_bytes(b"\xff\xd8\xff\xd9")

        http_calls = {"n": 0}

        def fail_if_called(*_a, **_kw):
            http_calls["n"] += 1
            raise AssertionError("FILMKIT_ZERO_GEMINI=1 时不应发起 Gemini HTTP 请求")

        with mock.patch.dict(os.environ, {"FILMKIT_ZERO_GEMINI": "1"}, clear=False), \
             mock.patch("urllib.request.urlopen", side_effect=fail_if_called), \
             mock.patch("filmkit.pipeline.vlm_qc.resolve_vlm_credentials", return_value=("gemini", "test-key", "", "gemini-4-helium")), \
             mock.patch("filmkit.pipeline.vlm_qc.compute_face_identity_similarity", return_value={"passed": False, "similarity": 0.21, "min_sim": 0.48, "method": "arcface_512d"}):
            # 2a) 本地人脸不通过仍被拦下，且 0 次 Gemini HTTP 请求
            r_vlm = vlm_qc.evaluate_shot_clip(
                fake_clip,
                ref_face_path=fake_ref,
                settings={"vlm_qc_enabled": True},
            )
            assert r_vlm["passed"] is False and r_vlm["reason"] == "zero_gemini_mode"
            assert http_calls["n"] == 0

            # 2b) ASR 直接跳过且 0 次 Gemini HTTP 请求
            r_asr = audio_sync.evaluate_shot_audio(
                fake_clip,
                "正常普通话测试台词",
                settings={"asr_qc_enabled": True, "gemini_api_key": "test-key"},
            )
            assert r_asr["passed"] is True and r_asr["skipped"] is True and r_asr["reason"] == "zero_gemini_mode"
            assert http_calls["n"] == 0

    print("[PASS] 2) FILMKIT_ZERO_GEMINI=1 跳过 Gemini VLM/ASR 扣费并保留本地 ArcFace 人脸硬门禁")


def main() -> None:
    test_01_zero_gemini_bgm_routes_to_remote_gpu_and_preserves_lyria_when_off()
    test_02_zero_gemini_skips_vlm_and_asr_but_keeps_local_face_gate()
    print("=== ALL V5.11.9 TESTS PASSED ===")


if __name__ == "__main__":
    main()
