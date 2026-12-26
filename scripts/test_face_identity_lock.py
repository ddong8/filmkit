#!/usr/bin/env python3
"""角色原照锁脸全链路 + 真人生物特征锁脸后处理回归测试（0 GPU）：
1) graphs.h3_reference_graph 默认 ref_image_size="max"（2048px 短边保五官细节）
2) pipeline.shots.generate_shot 在同时有 first_frame 与 ref_names 时仍走 ref2va（不再丢弃角色原照）
3) serve.engines.animate_shot_i2v 角色原照排在 scene_ref 前（<Picture 1..K>）并写入明确身份锁脸约束，支持 face_lock_enabled 后处理
4) studio_store / studio_api 设置透传与 _resolve_shot_cast_refs 角色原照自动透传
5) pipeline.face_lock 命令构造、多人串联参数与未安装 FaceFusion 时的 fail_open 安全降级
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import graphs, video as vid
from filmkit.pipeline import face_lock, shots as shots_mod
from filmkit.serve import engines
from filmkit.serve.studio_api import SettingsPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_tiny_media(tmp: Path) -> tuple[Path, Path]:
    ff = vid.find_ffmpeg(None)
    img = tmp / "frame.jpg"
    mp4 = tmp / "clip.mp4"
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "color=c=gray:s=256x256:d=0.2", "-frames:v", "1", str(img)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [ff, "-y", "-f", "lavfi", "-i", "color=c=gray:s=256x256:d=0.6:r=24",
         "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "0.6",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    return img, mp4


def test_graphs_and_shots_keep_ref_images_with_first_frame() -> None:
    models = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
    g = graphs.h3_reference_graph(
        cfg, models, "<Picture 1> portrait", 101, 107, ["char_grandpa.jpg"], "tih", first_frame="kf.jpg",
    )
    assert g["5"]["inputs"]["ref_image_size"] == "max", g["5"]["inputs"]
    assert g["20"]["inputs"]["image"] == "char_grandpa.jpg"
    assert g["41"]["inputs"]["frame_idx"] == 0

    with tempfile.TemporaryDirectory(prefix="test_fl_shots_") as td:
        tmp = Path(td)
        img, sample_mp4 = _make_tiny_media(tmp)
        submitted: list[dict] = []

        class _FakeClient:
            def submit(self, graph: dict) -> str:
                submitted.append(graph)
                return "pid-1"

            def wait(self, pid: str, timeout: int = 1800, **kw) -> dict:
                return {"outputs": {}}

            def outputs(self, entry: dict, kinds=("videos", "gifs", "images")) -> list[dict]:
                return [{"filename": "out.mp4"}]

            def download(self, item: dict, dest: Path) -> None:
                dest.write_bytes(sample_mp4.read_bytes())

            def has_node(self, name: str) -> bool:
                return name in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide")

        dest = tmp / "shot_gen.mp4"
        shots_mod.generate_shot(
            _FakeClient(),
            {"engine": "h3", "title": "test", "width": 768, "height": 1344, "fps": 24, "steps": 24,
             "sampler": "res_multistep", "scheduler": "simple", "timeout_generate": 60, "vlm_qc_enabled": False},
            models, 1, {"prompt": "Grandpa smiles warmly", "seed": 42}, 107, dest,
            ref_names=["char_grandpa.jpg"], first_frame="shot_04.jpg",
        )
        assert dest.is_file() and len(submitted) == 1
        assert submitted[0]["5"]["class_type"] == "MiniMaxH3ReferenceToVideo"
        assert submitted[0]["5"]["inputs"]["ref_image_size"] == "max"
        assert submitted[0]["20"]["inputs"]["image"] == "char_grandpa.jpg"
        assert submitted[0]["41"]["inputs"]["frame_idx"] == 0
    print("[PASS] graphs ref_image_size='max' & shots.generate_shot preserves ref_names alongside first_frame")


def test_engines_cast_ref_priority_and_optional_face_lock() -> None:
    with tempfile.TemporaryDirectory(prefix="test_fl_eng_") as td:
        tmp = Path(td)
        img, sample_mp4 = _make_tiny_media(tmp)
        grandpa = tmp / "char_grandpa.jpg"
        grandma = tmp / "char_grandma.jpg"
        scene = tmp / "scene_livingroom.jpg"
        for p in (grandpa, grandma, scene):
            p.write_bytes(img.read_bytes())
        out_mp4 = tmp / "out.mp4"

        submitted: list[dict] = []

        class _FakeComfy:
            def __init__(self, host: str, timeout: int = 60):
                self.host = host

            def has_node(self, name: str) -> bool:
                return name in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide")

            def combo_options(self, node: str, input_name: str) -> list[str]:
                if node == "UNETLoader":
                    return [
                        "minimax_h3_fl2va_pruned_bf16.safetensors",
                        "minimax_h3_ref2va_pruned_bf16.safetensors",
                    ]
                if node == "CLIPLoader":
                    return ["qwen3vl_32b_minimax_h3_int8_convrot.safetensors"]
                if node == "VAELoader":
                    return [
                        "minimax_h3_video_vae_fp16.safetensors",
                        "minimax_h3_audio_vae_fp32.safetensors",
                    ]
                return []

            def upload(self, path: Path) -> dict:
                return {"name": Path(path).name}

            def submit(self, graph: dict) -> str:
                submitted.append(graph)
                return "pid-fl"

            def wait(self, pid: str, timeout: int = 1800, **kw) -> dict:
                return {"outputs": {}}

            def outputs(self, entry: dict, kinds=("videos", "gifs", "images")) -> list[dict]:
                return [{"filename": "gen.mp4"}]

            def download(self, item: dict, dest: Path) -> None:
                dest.write_bytes(sample_mp4.read_bytes())

        fl_calls: list[dict] = []

        def _fake_lock(video_path: Path, out_p: Path, *, targets, settings=None, fail_open=True, **kw):
            fl_calls.append({"targets": targets, "settings": settings})
            out_p.write_bytes(video_path.read_bytes())
            return out_p, {"applied": True, "labels": [t["label"] for t in targets]}

        st = {
            "comfy_host": "http://127.0.0.1:8188",
            "h3_precision": "bf16",
            "h3_resolution": "768p",
            "h3_steps": 24,
            "h3_ref_image_size": "max",
            "vlm_qc_enabled": False,
            "face_lock_enabled": True,
            "face_lock_model": "hyperswap_1b_256",
            "keep_ref_images_with_first_frame": True,
        }
        with mock.patch("filmkit.comfy.ComfyClient", _FakeComfy), \
             mock.patch.object(face_lock, "match_reference_face_positions", return_value=None), \
             mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
            _, tag = engines.animate_shot_i2v(
                img, "Grandpa hands paper bag to Grandma", "vertical", 4.0, st, out_mp4,
                ref_image_paths=[grandpa, grandma],
                ref_image_labels=["爷爷", "奶奶"],
                scene_ref_path=scene,
                upscale=False,
            )
        assert out_mp4.is_file() and len(submitted) == 1
        g = submitted[0]
        assert g["5"]["class_type"] == "MiniMaxH3ReferenceToVideo"
        assert g["5"]["inputs"]["ref_image_size"] == "max"
        # 角色原照优先排在 <Picture 1>/<Picture 2>，场景空景板排在 <Picture 3>
        assert g["20"]["inputs"]["image"] == "char_grandpa.jpg"
        assert g["21"]["inputs"]["image"] == "char_grandma.jpg"
        assert g["22"]["inputs"]["image"] == "scene_livingroom.jpg"
        prompt_sent = g["5"]["inputs"]["prompt"]
        assert "<Picture 1>" in prompt_sent and "爷爷" in prompt_sent
        assert "<Picture 2>" in prompt_sent and "奶奶" in prompt_sent
        assert "<Picture 3>" in prompt_sent
        assert "at 0.00 seconds into the target video, <Picture 1>" not in prompt_sent
        assert "+fl" in tag and len(fl_calls) == 1
        assert [t["label"] for t in fl_calls[0]["targets"]] == ["爷爷", "奶奶"]
    print("[PASS] engines.animate_shot_i2v binds cast portraits <Picture 1..2> + max ref size + face_lock hook")


def test_face_lock_cmd_builder_and_fail_open() -> None:
    cmd_single = face_lock.build_facefusion_cmd(
        Path("/tmp/ff"), Path("/tmp/ff/.venv/bin/python"),
        Path("/tmp/grandpa.jpg"), Path("/tmp/in.mp4"), Path("/tmp/out.mp4"),
        swapper_model="hyperswap_1b_256", enhancer_model="gpen_bfr_512", enhancer_blend=65,
        selector_mode="one", providers=["coreml"],
    )
    assert "headless-run" in cmd_single
    assert "hyperswap_1b_256" in cmd_single
    assert "gpen_bfr_512" in cmd_single
    assert "occlusion" in cmd_single and "xseg_3" in cmd_single
    assert "coreml" in cmd_single

    cmd_multi = face_lock.build_facefusion_cmd(
        Path("/tmp/ff"), Path("/tmp/ff/.venv/bin/python"),
        Path("/tmp/grandma.jpg"), Path("/tmp/in.mp4"), Path("/tmp/out.mp4"),
        selector_mode="reference", selector_order="left-right", reference_position=1,
        selector_gender="female", reference_distance=0.8, providers=["coreml"],
    )
    assert "--face-selector-mode" in cmd_multi and "reference" in cmd_multi
    assert "--reference-face-position" in cmd_multi and "1" in cmd_multi
    assert "--face-selector-gender" in cmd_multi and "female" in cmd_multi

    with tempfile.TemporaryDirectory(prefix="test_fl_skip_") as td:
        tmp = Path(td)
        img, mp4 = _make_tiny_media(tmp)
        with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=None):
            res_p, meta = face_lock.lock_video_faces(
                mp4, tmp / "locked.mp4", targets=[{"source": img, "label": "爷爷"}], fail_open=True,
            )
        assert res_p == mp4 and meta["applied"] is False and meta["reason"] == "facefusion_not_installed"
    print("[PASS] face_lock CLI builder (single & multi-person reference/gender) & fail_open verified")


def test_settings_schema_and_compile_passthrough() -> None:
    assert DEFAULT_SETTINGS["h3_ref_image_size"] == "max"
    assert DEFAULT_SETTINGS["face_lock_enabled"] is False
    assert DEFAULT_SETTINGS["face_lock_model"] == "hyperswap_1b_256"
    req = SettingsPatchReq(
        h3_ref_image_size="max",
        face_lock_enabled=True,
        face_lock_model="hyperswap_1b_256",
        face_lock_enhancer="gpen_bfr_512",
        face_lock_enhancer_blend=70,
    )
    dumped = req.model_dump(exclude_none=True)
    assert dumped["h3_ref_image_size"] == "max" and dumped["face_lock_enabled"] is True

    with tempfile.TemporaryDirectory(prefix="test_fl_store_") as td:
        tmp = Path(td)
        store = StudioStore(tmp / "studio.db")
        try:
            store.update_settings(dumped)
            proj = store.create_project("Test", aspect="vertical", default_engine="h3")
            ep = store.create_episode(proj["id"], "EP01", engine="h3", aspect="vertical")
            store.add_shot(ep["id"], prompt="Close-up", duration=4.0)
            cfg, _ = store.compile_episode_config(tmp, ep["id"])
            assert cfg["ref_image_size"] == "max"
        finally:
            store.close()
    print("[PASS] StudioStore + SettingsPatchReq + compile_episode_config face-lock settings verified")


if __name__ == "__main__":
    test_graphs_and_shots_keep_ref_images_with_first_frame()
    test_engines_cast_ref_priority_and_optional_face_lock()
    test_face_lock_cmd_builder_and_fail_open()
    test_settings_schema_and_compile_passthrough()
    print("ALL_FACE_IDENTITY_LOCK_TESTS_PASSED")
