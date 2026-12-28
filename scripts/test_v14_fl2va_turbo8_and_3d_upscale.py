#!/usr/bin/env python3
"""v5.14.0 回归测试：FL2VA Turbo 8 步 v1.2 自动加速 + 官方 3D 潜空间放大器优先级 + Scheduled SolAttention 接线。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs
from filmkit.serve import compute_models


class _FakeClient:
    def __init__(self, nodes: set[str], combos: dict[tuple[str, str], list[str]]):
        self._nodes = set(nodes)
        self._combos = dict(combos)

    def has_node(self, name: str) -> bool:
        return name in self._nodes

    def combo_options(self, node: str, field: str) -> list[str]:
        return list(self._combos.get((node, field), []))


def test_resolve_h3_fl2va_turbo8_lora_priority_and_filters() -> None:
    cl = _FakeClient(
        {"LoraLoaderModelOnly"},
        {
            ("LoraLoaderModelOnly", "lora_name"): [
                "Motion_Repair_V2.safetensors",
                "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors",
                "minimax_h3_ref2v_turbo_8step_v1.2_comfyui_bf16.safetensors",
                "minimax_h3_fl2v_turbo_8step_v1.0_768p_comfyui_bf16.safetensors",
                "minimax_h3_fl2v_turbo_8step_v1.2_768p_bf16.safetensors",
                "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors",
            ]
        },
    )
    assert graphs.resolve_h3_fl2va_turbo8_lora(cl) == "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors"
    assert graphs.resolve_h3_fl2va_turbo8_lora(cl, enabled=False) is None

    # Only 4step / ref2v present -> MUST return None
    cl_no8 = _FakeClient(
        {"LoraLoaderModelOnly"},
        {
            ("LoraLoaderModelOnly", "lora_name"): [
                "minimax_h3_fl2v_turbo_4step_v1.3_768p_comfyui_bf16.safetensors",
                "minimax_h3_ref2v_turbo_8step_v1.2_comfyui_bf16.safetensors",
            ]
        },
    )
    assert graphs.resolve_h3_fl2va_turbo8_lora(cl_no8) is None

    # Env overrides
    prev_t8 = os.environ.get("FILMKIT_H3_FL2VA_TURBO8")
    prev_full = os.environ.get("FILMKIT_H3_FULL_STEPS")
    try:
        os.environ["FILMKIT_H3_FL2VA_TURBO8"] = "0"
        assert graphs.resolve_h3_fl2va_turbo8_lora(cl) is None
        os.environ["FILMKIT_H3_FL2VA_TURBO8"] = "1"
        os.environ["FILMKIT_H3_FULL_STEPS"] = "1"
        assert graphs.resolve_h3_fl2va_turbo8_lora(cl) is None
    finally:
        if prev_t8 is None:
            os.environ.pop("FILMKIT_H3_FL2VA_TURBO8", None)
        else:
            os.environ["FILMKIT_H3_FL2VA_TURBO8"] = prev_t8
        if prev_full is None:
            os.environ.pop("FILMKIT_H3_FULL_STEPS", None)
        else:
            os.environ["FILMKIT_H3_FULL_STEPS"] = prev_full


def test_apply_h3_fl2va_turbo8_and_graph_wiring() -> None:
    cfg = {
        "width": 768,
        "height": 1344,
        "fps": 24,
        "steps": 18,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "shift_video": 12.0,
        "shift_audio": 3.0,
        "loras": [{"name": "h3-realism-people-t2v-i2v-r2v.safetensors", "strength": 0.45}],
        "h3_sched_sol_attn": dict(graphs.H3_SCHED_SOL_ATTN_DEFAULTS),
        "h3_liteca": dict(graphs.H3_LITECA_DEFAULTS),
        "h3_spectrum": True,
    }
    lora = "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors"
    out = graphs.apply_h3_fl2va_turbo8(cfg, lora)
    assert out["steps"] == 8
    assert out["sampler"] == "euler"
    assert out["scheduler"] == "simple"
    assert out["h3_liteca"] is False
    assert out["h3_spectrum"] is False
    assert out["h3_sched_sol_attn"]["dense_percent"] == 0.25
    assert len(out["loras"]) == 2
    # Idempotent deduplication
    out2 = graphs.apply_h3_fl2va_turbo8(out, lora)
    assert len(out2["loras"]) == 2

    models = {
        "diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    g = graphs.h3_graph(out, models, "test prompt", 42, 141, "t_fl2va_t8", first_frame="ff.jpg")
    classes = {v["class_type"] for v in g.values()}
    assert "LoraLoaderModelOnly" in classes
    assert "MiniMaxH3ScheduledSolAttentionPatch" in classes
    assert "LiteCaFeatureCache" not in classes
    assert "SpectrumApplyMiniMaxH3" not in classes
    assert g["15ssol"]["inputs"]["dense_percent"] == 0.25


def test_3d_latent_upscaler_priority_sched_sol_and_bundles() -> None:
    cl = _FakeClient(
        {"LatentUpscaleModelLoader", "MiniMaxH3LatentUpscaleWithModel"},
        {
            ("LatentUpscaleModelLoader", "model_name"): [
                "minimax_h3_latent_upscaler_2d_conv_v1_bf16.safetensors",
                "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors",
                "minimax_h3_latent_upscaler_3d_v1_bf16.safetensors",
            ]
        },
    )
    assert graphs.resolve_h3_latent_upscaler(cl) == "minimax_h3_latent_upscaler_3d_v1_bf16.safetensors"

    models = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
        "h3_latent_upscaler": "minimax_h3_latent_upscaler_3d_v1_bf16.safetensors",
    }
    g = graphs.h3_latent_upscale_graph(
        {"h3_sched_sol_attn": True, "shift_video": 12.0, "shift_audio": 3.0},
        models,
        "test",
        42,
        "in.mp4",
        "up_test",
        length=141,
        source_latent_name="in.latent",
    )
    assert "16ssol" in g
    assert g["16ssol"]["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch"

    bundles = compute_models.MODEL_BUNDLES
    assert "h3_turbo_loras" in bundles
    assert "h3_latent_3d" in bundles
    assert any("fl2v_turbo_8step_v1.2" in str(item) for item in bundles["h3_bf16"])


if __name__ == "__main__":
    test_resolve_h3_fl2va_turbo8_lora_priority_and_filters()
    test_apply_h3_fl2va_turbo8_and_graph_wiring()
    test_3d_latent_upscaler_priority_sched_sol_and_bundles()
    print("OK: v5.14.0 FL2VA Turbo 8-step v1.2 & 3D Latent Upscaler tests passed!")
