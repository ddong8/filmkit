#!/usr/bin/env python3
"""V11 工作流深度优化回归测试（0 GPU）：
1) 热卡在线 VLM 视觉质检（4 格质检条抽取、严格单项熔断打分、fail-open 降级、防漂移重抽提示词）
2) MiniMax-H3 首尾双帧锚定（first_frame + last_frame / MiniMaxH3AddGuide frame_idx=-1）与场景参考注入
3) 推理加速补丁（--highvram 自动探测、SafeSageAttention FP8 CUDA、TeaCache 可选节点与回退、http2 隧道重试）
4) Colab 云端活跃实例自动接管（attach_existing_assignment -> GpuSession._cli_acquire 复用免重开）
5) Studio SettingsPatchReq + StudioStore + compile_episode_config + engines._animate_via_comfy_h3 全路径一致性
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import colab_session, graphs, video as vid
from filmkit.pipeline import shots as shots_mod
from filmkit.pipeline import vlm_qc
from filmkit.serve import colab_cli, compute, engines
from filmkit.serve.studio_api import SettingsPatchReq
from filmkit.serve.studio_store import StudioStore


def _make_tiny_media(tmp: Path) -> tuple[Path, Path]:
    ff = vid.find_ffmpeg(None)
    img = tmp / "kf.jpg"
    mp4 = tmp / "clip.mp4"
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=384x672:d=0.1", "-vframes", "1", str(img)],
        check=True,
    )
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x1e293b:s=384x672:d=1.2:r=24",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(mp4),
        ],
        check=True,
    )
    return img, mp4


def test_vlm_qc_strip_scoring_and_fail_open() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v11_qc_") as td:
        tmp = Path(td)
        img, mp4 = _make_tiny_media(tmp)

        # 1) 无 Key 时 fail-open 跳过，绝不阻断渲染
        with mock.patch.object(vlm_qc, "resolve_vlm_credentials", return_value=("", "", "", "gemini-2.5-flash")):
            skipped = vlm_qc.evaluate_shot_clip(mp4, first_frame_path=img, settings={})
            assert skipped["skipped"] is True and skipped["passed"] is True

        # 2) 单项严重穿帮（人物出画 framing_score=3.0）即使均分接近也必须熔断不通过
        def _bad_vision(strip_jpg: Path, ctx: str) -> str:
            assert strip_jpg.is_file() and strip_jpg.stat().st_size > 1500
            return json.dumps({
                "identity_score": 8.5,
                "style_score": 6.5,
                "framing_score": 3.0,
                "artifact_score": 9.0,
                "issues": ["character walked out of frame leaving empty chair"],
                "fix_hint": "keep subject centered in tight close-up, locked tripod camera",
            })

        bad = vlm_qc.evaluate_shot_clip(mp4, first_frame_path=img, min_score=7.0, vision_caller=_bad_vision)
        assert bad["skipped"] is False and bad["passed"] is False
        assert bad["min_subscore"] == 3.0
        assert "empty chair" in bad["issues"][0]

        # 3) 重抽提示词拼接且幂等
        p1 = vlm_qc.build_reroll_prompt("Close-up portrait", bad["fix_hint"])
        assert "Strictly lock camera framing" in p1 and "locked tripod camera" in p1
        assert vlm_qc.build_reroll_prompt(p1, bad["fix_hint"]) == p1

        # 4) 表情呆滞（只动嘴、全程同一僵硬头位）即使其余四项高分也必须熔断重抽
        def _frozen_vision(strip_jpg: Path, ctx: str) -> str:
            return json.dumps({
                "identity_score": 9.5, "style_score": 9.0, "framing_score": 9.0, "artifact_score": 9.0,
                "performance_score": 4.0,
                "issues": ["frozen blank face, only the mouth moves"],
                "fix_hint": "natural blinking, shifting gaze, expressive brows and head turns",
            })

        frozen = vlm_qc.evaluate_shot_clip(mp4, first_frame_path=img, min_score=7.0, vision_caller=_frozen_vision)
        assert frozen["passed"] is False and frozen["scores"]["performance"] == 4.0
        assert "QC correction: natural blinking" in vlm_qc.build_reroll_prompt("Portrait", frozen["fix_hint"])
        assert "performance_score" in vlm_qc._QC_SYSTEM_PROMPT and "table tennis racket" in vlm_qc._QC_SYSTEM_PROMPT

        # 5) 旧回包没有 performance_score 时按 8.0 兼容，不误判
        legacy = vlm_qc._score_dict_to_result(
            {"identity_score": 9.0, "style_score": 9.0, "framing_score": 9.0, "artifact_score": 9.0}, 7.0,
        )
        assert legacy["passed"] is True and legacy["scores"]["performance"] == 8.0
    print("[PASS] VLM QC strip, subscore meltdown gate, frozen-performance gate, fail-open & reroll prompt verified")


def test_h3_dual_frame_teacache_and_shots_hot_reroll() -> None:
    models = {
        "diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae.safetensors",
        "audio_vae": "minimax_h3_audio_vae.safetensors",
    }
    cfg = {
        "title": "v11_test",
        "engine": "h3",
        "width": 768,
        "height": 1344,
        "fps": 24,
        "steps": 24,
        "timeout_generate": 120,
        "h3_safe_sage_attention": True,
        "h3_teacache": True,
        "h3_teacache_thresh": 0.11,
        "vlm_qc_enabled": True,
        "vlm_qc_min_score": 7.0,
        "vlm_qc_max_retries": 1,
    }
    g_fl = graphs.h3_graph(cfg, models, "hero portrait", 1001, 90, "p", first_frame="f0.jpg", last_frame="f1.jpg")
    assert g_fl["5"]["inputs"]["first_frame"] == ["50", 0]
    assert g_fl["5"]["inputs"]["last_frame"] == ["51", 0]
    assert g_fl["15b"]["class_type"] == "LiaowuMiniMaxH3SafeSageAttentionPatch"
    assert g_fl["15c"]["class_type"] == "TeaCache" and g_fl["15c"]["inputs"]["rel_l1_thresh"] == 0.11

    g_ref = graphs.h3_reference_graph(
        cfg, models, "hero portrait <Audio 1>", 1001, 90, ["scene.jpg"], "p",
        ref_audio_names=["voice.wav"], first_frame="f0.jpg", last_frame="f1.jpg",
    )
    assert g_ref["41"]["inputs"]["frame_idx"] == 0
    assert g_ref["43"]["inputs"]["frame_idx"] == -1
    assert g_ref["43"]["inputs"]["positive"] == ["41", 0]
    assert g_ref["11"]["inputs"]["conditioning"] == ["43", 0]
    assert g_ref["16c"]["class_type"] == "TeaCache"

    with tempfile.TemporaryDirectory(prefix="test_v11_shots_") as td:
        tmp = Path(td)
        img, sample_mp4 = _make_tiny_media(tmp)
        submitted_graphs: list[dict] = []

        class _FakeClient:
            def has_node(self, name: str) -> bool:
                return name in ("LiaowuMiniMaxH3SafeSageAttentionPatch", "TeaCache")

            def submit(self, g: dict) -> str:
                submitted_graphs.append(g)
                return f"pid_{len(submitted_graphs)}"

            def wait(self, pid: str, timeout: int = 60, on_tick=None) -> dict:
                return {"outputs": {"14": {"videos": [{"filename": f"{pid}.mp4"}]}}}

            def outputs(self, entry: dict, kinds=()) -> list[dict]:
                return [{"filename": "out.mp4"}]

            def download(self, item: dict, dest: Path) -> None:
                Path(dest).parent.mkdir(parents=True, exist_ok=True)
                Path(dest).write_bytes(sample_mp4.read_bytes())

        call_no = {"n": 0}

        def _vision_sequence(strip: Path, ctx: str) -> str:
            call_no["n"] += 1
            if call_no["n"] == 1:
                return json.dumps({
                    "identity_score": 5.0, "style_score": 4.5, "framing_score": 4.0, "artifact_score": 8.0,
                    "issues": ["background shifted to green screen"],
                    "fix_hint": "keep dark monochrome ink screen",
                })
            return json.dumps({
                "identity_score": 9.2, "style_score": 9.0, "framing_score": 9.1, "artifact_score": 9.3,
                "issues": [], "fix_hint": "",
            })

        dest = tmp / "shot01_gen.mp4"
        shots_mod.generate_shot(
            _FakeClient(), cfg, models, 1,
            {"prompt": "Shen Yan seated at desk", "seed": 2001},
            90, dest, first_frame="f0.jpg", last_frame="f1.jpg",
            first_frame_local=img, vlm_qc_caller=_vision_sequence,
        )
        assert dest.is_file() and len(submitted_graphs) == 2
        assert submitted_graphs[0]["6"]["inputs"]["noise_seed"] == 2001
        assert submitted_graphs[1]["6"]["inputs"]["noise_seed"] == 2001 + 7919
        assert "keep dark monochrome ink screen" in submitted_graphs[1]["5"]["inputs"]["prompt"]
        assert submitted_graphs[0]["5"]["inputs"]["last_frame"] == ["51", 0]
    print("[PASS] H3 dual-frame (first+last), TeaCache/SafeSage & hot-GPU VLM QC reroll verified")


def test_engines_animate_h3_scene_ref_last_frame_and_vlm_qc() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v11_eng_") as td:
        tmp = Path(td)
        img, sample_mp4 = _make_tiny_media(tmp)
        scene_img = tmp / "scene_ink_study.jpg"
        last_img = tmp / "shot_end.jpg"
        scene_img.write_bytes(img.read_bytes())
        last_img.write_bytes(img.read_bytes())
        out_mp4 = tmp / "out.mp4"

        submitted: list[dict] = []

        class _FakeComfy:
            def __init__(self, host: str, timeout: int = 60):
                self.host = host

            def has_node(self, name: str) -> bool:
                return name in (
                    "MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide",
                    "LiaowuMiniMaxH3SafeSageAttentionPatch", "TeaCache",
                )

            def combo_options(self, node: str, field: str) -> list[str]:
                if node == "UNETLoader":
                    return ["minimax_h3_fl2va_pruned_bf16.safetensors", "minimax_h3_ref2va_pruned_bf16.safetensors"]
                if node == "CLIPLoader":
                    return ["qwen3vl_32b_minimax_h3_int8_convrot.safetensors"]
                if node == "VAELoader":
                    return ["minimax_h3_video_vae.safetensors", "minimax_h3_audio_vae.safetensors"]
                return []

            def upload(self, path: Path) -> dict:
                return {"name": Path(path).name}

            def submit(self, g: dict) -> str:
                submitted.append(g)
                return f"p{len(submitted)}"

            def wait(self, pid: str, timeout: int = 1800) -> dict:
                return {"outputs": {}}

            def outputs(self, entry: dict, kinds=()) -> list[dict]:
                return [{"filename": "x.mp4"}]

            def download(self, item: dict, dest: Path) -> None:
                Path(dest).write_bytes(sample_mp4.read_bytes())

        qc_calls = {"n": 0}

        def _fake_eval(*args, **kwargs):
            qc_calls["n"] += 1
            if qc_calls["n"] == 1:
                return {"passed": False, "skipped": False, "overall_score": 5.2, "issues": ["drift"], "fix_hint": "freeze camera"}
            return {"passed": True, "skipped": False, "overall_score": 9.1, "issues": [], "fix_hint": ""}

        st = {
            "comfy_host": "http://127.0.0.1:8188",
            "h3_precision": "bf16",
            "h3_resolution": "768p",
            "h3_steps": 24,
            "compute_h3_safe_sage_attention": True,
            "compute_h3_teacache": True,
            "compute_h3_teacache_thresh": 0.10,
            "vlm_qc_enabled": True,
            "vlm_qc_max_retries": 1,
            "keep_ref_images_with_first_frame": True,
        }
        with mock.patch("filmkit.comfy.ComfyClient", _FakeComfy), \
             mock.patch.object(vlm_qc, "evaluate_shot_clip", side_effect=_fake_eval):
            _, tag = engines.animate_shot_i2v(
                img, "Shen Yan pours tea", "vertical", 4.0, st, out_mp4,
                last_frame_path=last_img, scene_ref_path=scene_img, upscale=False,
            )
        assert out_mp4.is_file()
        assert len(submitted) == 2
        assert "+qc9.1r1" in tag and tag.startswith("comfy_h3_ref2va")
        assert submitted[0]["5"]["class_type"] == "MiniMaxH3ReferenceToVideo"
        assert submitted[0]["20"]["inputs"]["image"] == "scene_ink_study.jpg"
        assert submitted[0]["41"]["inputs"]["frame_idx"] == 0
        assert submitted[0]["43"]["inputs"]["frame_idx"] == -1
        assert "freeze camera" in submitted[1]["5"]["inputs"]["prompt"]
    print("[PASS] Studio engines.animate_shot_i2v scene_ref, last_frame & hot VLM QC reroll verified")


def test_compute_launch_highvram_teacache_and_colab_auto_attach() -> None:
    setup_src = compute._build_setup_code(
        ["h3_bf16", "h3_ref2va_bf16"],
        use_gdrive_cache=False,
        with_indextts=False,
        enable_h3_safe_sage=True,
        enable_teacache=True,
    )
    ast.parse(setup_src)
    assert "ComfyUI-TeaCache" in setup_src
    assert "sageattn_qk_int8_pv_fp8_cuda" in setup_src

    launch_src = compute._build_launch_code("tok123", with_indextts=False, dual_worker=False)
    ast.parse(launch_src)
    assert "--highvram" in launch_src
    assert "--protocol" in launch_src and "http2" in launch_src

    # 测试 GpuSession._cli_acquire 自动接管云端活跃 GPU 实例而不必调 cli.new
    class _FakeCli:
        installed = True

        def __init__(self):
            self.attached = False
            self.new_called = False

        def authorized(self) -> bool:
            return True

        def session_exists(self, name: str) -> bool:
            return self.attached

        def attach_existing_assignment(self, name: str, *, preferred_gpus: str = ""):
            self.attached = True
            return {"name": name, "endpoint": "gpu-g4-test", "hardware": "G4", "shape": "STANDARD"}

        def new(self, *a, **k):
            self.new_called = True
            raise AssertionError("should not allocate new GPU when active cloud GPU was attached")

        def exec_code(self, name: str, code: str, **k) -> str:
            return 'FILMKIT_ENV:{"has_gpu": true, "gpu": "RTX PRO 6000 Blackwell", "vram_total_gb": 95.6}'

        def get_session_endpoint(self, name: str) -> str:
            return "gpu-g4-test"

    fake_cli = _FakeCli()
    with mock.patch.object(colab_session, "ColabCli", return_value=fake_cli), \
         mock.patch.object(colab_session, "_record"):
        sess = colab_session.GpuSession(session="test-auto-attach", gpu_order="G4,A100", prefer="colab_cli")
        env = sess.wait_for_gpu("print('env')", min_vram_gb=65.0)
        assert env["has_gpu"] is True and env["vram_total_gb"] == 95.6
        assert fake_cli.attached is True and fake_cli.new_called is False
    print("[PASS] Compute --highvram, TeaCache, http2 tunnel & Colab auto-attach verified")


def test_studio_settings_schema_and_compile_passthrough() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v11_store_") as td:
        tmp = Path(td)
        store = StudioStore(tmp / "studio.db")
        try:
            req = SettingsPatchReq(
                compute_h3_teacache=True,
                compute_h3_teacache_thresh=0.12,
                compute_colab_auto_attach=False,
                vlm_qc_enabled=True,
                vlm_qc_model="gemini-2.5-flash",
                vlm_qc_min_score=7.5,
                vlm_qc_max_retries=2,
            )
            patch = {k: v for k, v in req.model_dump().items() if v is not None}
            st = store.update_settings(patch)
            assert st["compute_h3_teacache"] is True
            assert st["compute_h3_teacache_thresh"] == 0.12
            assert st["compute_colab_auto_attach"] is False
            assert st["vlm_qc_enabled"] is True
            assert st["vlm_qc_min_score"] == 7.5
            assert st["vlm_qc_max_retries"] == 2

            proj = store.create_project("测试项目", slug="v11_proj", preset="guofeng_3d_dark")
            ep = store.create_episode(proj["id"], title="测试集", slug="ep01", engine="h3")
            img_rel = "assets/v11/shot_01.jpg"
            img_abs = tmp / img_rel
            img_abs.parent.mkdir(parents=True, exist_ok=True)
            img_abs.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 100)
            shots = store.replace_episode_shots(ep["id"], [{"prompt": "dark study", "dialogue": "沈砚：落子吧。", "duration": 4.0}])
            store.add_shot_candidate(shots[0]["id"], path=img_rel, kind="image", source="test")

            cfg, _ = store.compile_episode_config(tmp, ep["id"])
            assert cfg["h3_teacache"] is True
            assert cfg["h3_teacache_thresh"] == 0.12
            assert cfg["vlm_qc_enabled"] is True
            assert cfg["vlm_qc_min_score"] == 7.5
            assert cfg["vlm_qc_max_retries"] == 2
            assert cfg["h3_safe_sage_attention"] is False
        finally:
            store.close()
    print("[PASS] StudioStore + SettingsPatchReq + compile_episode_config V11 passthrough verified")


if __name__ == "__main__":
    test_vlm_qc_strip_scoring_and_fail_open()
    test_h3_dual_frame_teacache_and_shots_hot_reroll()
    test_engines_animate_h3_scene_ref_last_frame_and_vlm_qc()
    test_compute_launch_highvram_teacache_and_colab_auto_attach()
    test_studio_settings_schema_and_compile_passthrough()
    print("ALL V11 WORKFLOW OPTIMIZATION TESTS PASSED!")
