#!/usr/bin/env python3
"""验证 MiniMax-H3 ref2va 角色声纹锁定（<Audio 1> + MiniMaxH3AddGuide 首帧锚定）与 FlashVSR v1.1 1080P 超分后端。"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs
from filmkit.serve import compute, engines


class _FakeComfyClient:
    def __init__(self, unets, clips, vaes, nodes=None):
        self._unets = list(unets)
        self._clips = list(clips)
        self._vaes = list(vaes)
        self._nodes = set(nodes or [])

    def combo_options(self, node, input_name):
        if node == "UNETLoader" and input_name == "unet_name":
            return list(self._unets)
        if node == "CLIPLoader" and input_name == "clip_name":
            return list(self._clips)
        if node == "VAELoader" and input_name == "vae_name":
            return list(self._vaes)
        return []

    def has_node(self, node):
        return node in self._nodes


def test_h3_ref2va_graph_voice_and_first_frame_lock():
    models = {
        "diffusion": "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
    g = graphs.h3_reference_graph(
        cfg,
        models,
        "test prompt with <Picture 1> and <Audio 1>",
        seed=42,
        length=175,
        ref_image_names=["char_shen.jpg"],
        filename_prefix="test_ref2va",
        ref_audio_names=["voice_ref_shen.wav"],
        first_frame="shot_05_kf.jpg",
    )
    assert g["5"]["class_type"] == "MiniMaxH3ReferenceToVideo"
    assert g["5"]["inputs"]["ref_images.ref_image_0"] == ["20", 0]
    assert g["5"]["inputs"]["ref_audios.ref_audio_0"] == ["30", 0]
    assert g["20"] == {"class_type": "LoadImage", "inputs": {"image": "char_shen.jpg"}}
    assert g["30"] == {"class_type": "LoadAudio", "inputs": {"audio": "voice_ref_shen.wav"}}
    # 首帧通过 MiniMaxH3AddGuide(frame_idx=0) 联结到 BasicGuider
    assert g["40"] == {"class_type": "LoadImage", "inputs": {"image": "shot_05_kf.jpg"}}
    assert g["41"]["class_type"] == "MiniMaxH3AddGuide"
    assert g["41"]["inputs"]["positive"] == ["5", 0]
    assert g["41"]["inputs"]["latent"] == ["5", 1]
    assert g["41"]["inputs"]["frame_idx"] == 0
    assert g["11"]["inputs"]["conditioning"] == ["41", 0]

    # 不带 first_frame 时直接把 MiniMaxH3ReferenceToVideo 输出接给 BasicGuider（向后兼容）
    g_noff = graphs.h3_reference_graph(
        cfg, models, "prompt", 42, 175, ["char_shen.jpg"], "test_noff", ref_audio_names=["voice_ref_shen.wav"]
    )
    assert "40" not in g_noff and "41" not in g_noff
    assert g_noff["11"]["inputs"]["conditioning"] == ["5", 0]


def test_flashvsr_graph_and_model_resolution():
    cfg_tiny = {"upscale_model": "flashvsr_tiny", "upscale_res": 1080, "keep_native_audio": True}
    assert graphs.is_flashvsr_upscale(cfg_tiny) is True
    assert graphs.is_flashvsr_upscale({"upscale_model": "7b_fp16"}) is False

    g_tiny = graphs.flashvsr_graph(cfg_tiny, "raw_shot.mp4", "ab_flashvsr_tiny")
    assert g_tiny["1"]["class_type"] == "LoadVideo"
    assert g_tiny["3"]["class_type"] == "AILab_FlashVSR_Advanced"
    assert g_tiny["3"]["inputs"]["model_version"] == "Tiny (Fast)"
    assert g_tiny["3"]["inputs"]["scale"] == 2
    assert g_tiny["3"]["inputs"]["sageattention"] == "disable"
    assert g_tiny["3"]["inputs"]["precision"] == "bf16"
    assert g_tiny["3"]["inputs"]["seed"] >= 1
    assert g_tiny["3"]["inputs"]["audio"] == ["2", 1]
    assert g_tiny["4"]["class_type"] == "ResizeImageMaskNode"
    assert g_tiny["4"]["inputs"]["resize_type.shorter_size"] == 1080
    assert g_tiny["5"]["inputs"]["audio"] == ["3", 1]

    g_full = graphs.flashvsr_graph({"upscale_model": "flashvsr_full", "keep_native_audio": False}, "raw.mp4", "ab_full")
    assert g_full["3"]["inputs"]["model_version"] == "Full (Best Quality)"
    assert "audio" not in g_full["3"]["inputs"]
    assert "audio" not in g_full["5"]["inputs"]

    # resolve_all 在 flashvsr 模式下不要求 SeedVR2 权重；ref2va 模式下准确解析 ref2va 权重
    fake = _FakeComfyClient(
        unets=[
            "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
            "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
        ],
        clips=["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"],
        vaes=[
            "minimax_h3_video_vae_fp16.safetensors",
            "minimax_h3_audio_vae_fp32.safetensors",
        ],
        nodes=["MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide", "AILab_FlashVSR_Advanced"],
    )
    assert graphs.resolve_ref2va_model(fake) == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
    models, _ = graphs.resolve_all(
        fake,
        {"engine": "h3", "use_ref2va": True, "upscale_model": "flashvsr_tiny"},
        with_upscale=True,
    )
    assert models["diffusion"] == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"
    assert models["upscale"] == "flashvsr_tiny"
    assert "upscale_vae" not in models


def test_compute_bundles_and_voice_ref_prompt():
    assert "h3_ref2va" in compute.MODEL_BUNDLES
    assert "flashvsr" in compute.MODEL_BUNDLES
    resolved = compute.resolve_bundle_items(["h3", "h3_ref2va", "seedvr2_fp16", "flashvsr"])
    local_rels = [r[2] for r in resolved]
    assert "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors" in local_rels
    assert "FlashVSR/FlashVSR1_1.safetensors" in local_rels
    assert "FlashVSR/Prompt.safetensors" in local_rels

    code = compute._build_setup_code(["h3_ref2va", "flashvsr", "seedvr2_fp16"], use_gdrive_cache=False, with_indextts=False)
    ast.parse(code)
    assert "ComfyUI-FlashVSR" in code
    assert "Prompt.safetensors" in code

    p = engines.build_h3_multimodal_prompt(
        "Bright sunlit notary conference room medium close-up",
        dialogue="沈清岚：现在上午十点整，正式拆封公证遗嘱。",
        has_first_frame=True,
        has_voice_ref=True,
    )
    assert "<Picture 1>" in p and "<Audio 1>" in p
    assert "Match only the voice timbre of <Audio 1>" in p
    assert "standard Mainland Mandarin Chinese" in p and "zero regional dialect or accent" in p
    assert "timbre and cadence" not in p


if __name__ == "__main__":
    test_h3_ref2va_graph_voice_and_first_frame_lock()
    test_flashvsr_graph_and_model_resolution()
    test_compute_bundles_and_voice_ref_prompt()
    print("ALL_V4_REF2VA_AND_FLASHVSR_TESTS_PASSED")
