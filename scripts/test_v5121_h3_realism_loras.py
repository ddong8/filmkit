#!/usr/bin/env python3
"""v5.12.1 写实去油 LoRA + Motion_Repair_V2 自动挂载、模型套餐与重复集号标题清洗回归测试。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs
from filmkit.serve import compute_models, routes_public


class _MockComfyClient:
    def __init__(self, loras: list[str], *, has_lora_node: bool = True):
        self._loras = list(loras)
        self._has_lora_node = has_lora_node

    def has_node(self, name: str) -> bool:
        return self._has_lora_node if name == "LoraLoaderModelOnly" else True

    def combo_options(self, node: str, inp: str) -> list[str]:
        if node == "LoraLoaderModelOnly" and inp == "lora_name":
            return list(self._loras)
        return []


def test_compute_models_bundles_include_realism_and_2d_latent() -> None:
    bf16 = compute_models.resolve_bundle_items(["h3_bf16"])
    bf16_locals = [x[2] for x in bf16]
    assert "loras/h3-realism-people-t2v-i2v-r2v.safetensors" in bf16_locals
    assert "loras/Motion_Repair_V2.safetensors" in bf16_locals

    r2v = compute_models.resolve_bundle_items(["h3_ref2va_bf16"])
    r2v_locals = [x[2] for x in r2v]
    assert "loras/h3-realism-people-t2v-i2v-r2v.safetensors" in r2v_locals
    assert "loras/Motion_Repair_V2.safetensors" in r2v_locals

    standalone = compute_models.resolve_bundle_items(["h3_realism_loras", "h3_latent_2d"])
    st_locals = [x[2] for x in standalone]
    assert "loras/h3-realism-people-t2v-i2v-r2v.safetensors" in st_locals
    assert "loras/Motion_Repair_V2.safetensors" in st_locals
    assert "latent_upscale_models/minimax_h3_latent_upscaler_2d_conv_v1_bf16.safetensors" in st_locals


def test_resolve_and_apply_h3_realism_loras_gates() -> None:
    full_client = _MockComfyClient([
        "h3-realism-people-t2v-i2v-r2v.safetensors",
        "Motion_Repair_V2.safetensors",
    ])
    loras, trigs = graphs.resolve_h3_realism_loras(full_client, enabled=True, preset="live_action_drama")
    assert len(loras) == 2
    assert loras[0] == {"name": "h3-realism-people-t2v-i2v-r2v.safetensors", "strength": 0.45}
    assert loras[1] == {"name": "Motion_Repair_V2.safetensors", "strength": 0.40}
    assert trigs == ["r34l1sm"]

    # Non-realistic anime presets must NEVER receive realistic skin de-oil LoRA
    for non_real in ("anime", "2d_anime", "cel_shaded", "ink_wash", "manga_epic"):
        assert graphs.resolve_h3_realism_loras(full_client, enabled=True, preset=non_real) == ([], [])

    # Explicit disable & env toggle must opt out cleanly
    assert graphs.resolve_h3_realism_loras(full_client, enabled=False, preset="live_action_drama") == ([], [])
    old_env = os.environ.get("FILMKIT_H3_REALISM_LORAS")
    try:
        os.environ["FILMKIT_H3_REALISM_LORAS"] = "0"
        assert graphs.resolve_h3_realism_loras(full_client, enabled=True, preset="live_action_drama") == ([], [])
    finally:
        if old_env is None:
            os.environ.pop("FILMKIT_H3_REALISM_LORAS", None)
        else:
            os.environ["FILMKIT_H3_REALISM_LORAS"] = old_env

    # Servers without the LoRAs installed degrade gracefully to empty
    empty_client = _MockComfyClient([])
    assert graphs.resolve_h3_realism_loras(empty_client, enabled=True, preset="live_action_drama") == ([], [])

    # Merge deduplication & trigger prepend idempotency
    cfg0 = {"loras": [{"name": "h3-realism-people-t2v-i2v-r2v.safetensors", "strength": 0.35}]}
    cfg1, p1 = graphs.apply_h3_realism_loras(cfg0, "85mm portrait", loras=loras, triggers=trigs)
    assert len(cfg1["loras"]) == 2
    assert cfg1["loras"][0]["strength"] == 0.35  # caller override preserved
    assert cfg1["loras"][1]["name"] == "Motion_Repair_V2.safetensors"
    assert p1.startswith("r34l1sm, ")
    cfg2, p2 = graphs.apply_h3_realism_loras(cfg1, p1, loras=loras, triggers=trigs)
    assert len(cfg2["loras"]) == 2
    assert p2.count("r34l1sm") == 1


def test_h3_graph_chains_realism_and_motion_loras() -> None:
    cfg = {
        "width": 768,
        "height": 1344,
        "steps": 18,
        "fps": 24,
        "crf": 16,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "shift_video": 12.0,
        "shift_audio": 3.0,
    }
    models = {
        "diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    full_client = _MockComfyClient([
        "h3-realism-people-t2v-i2v-r2v.safetensors",
        "Motion_Repair_V2.safetensors",
    ])
    loras, trigs = graphs.resolve_h3_realism_loras(full_client, preset="live_action_drama")
    eff_cfg, eff_prompt = graphs.apply_h3_realism_loras(cfg, "test prompt", loras=loras, triggers=trigs)
    g = graphs.h3_graph(eff_cfg, models, eff_prompt, 91003, 141, "test_out", first_frame="ff.jpg")
    lora_nodes = [n for n in g.values() if n.get("class_type") == "LoraLoaderModelOnly"]
    assert len(lora_nodes) == 2
    assert lora_nodes[0]["inputs"]["lora_name"] == "h3-realism-people-t2v-i2v-r2v.safetensors"
    assert lora_nodes[0]["inputs"]["strength_model"] == 0.45
    assert lora_nodes[1]["inputs"]["lora_name"] == "Motion_Repair_V2.safetensors"
    assert lora_nodes[1]["inputs"]["strength_model"] == 0.40
    assert g["5"]["inputs"]["prompt"].startswith("r34l1sm, ")
    assert graphs.H3_LATENT_REFINE_SIGMAS_LOW_DENOISE.startswith("0.22")


def test_clean_public_title_deduplicates_double_episode_prefix() -> None:
    raw = "第1集：第1集：亿元高奢香水爆雷全网过敏（1080P终极母带）"
    cleaned = routes_public._clean_public_title(raw, 1)
    assert cleaned == "第1集 · 亿元高奢香水爆雷全网过敏", cleaned
    assert routes_public._clean_public_title("第2集 · 第2集：测试标题", 2) == "第2集 · 测试标题"
    assert routes_public._clean_public_title("第3集：正常标题", 3) == "第3集 · 正常标题"


if __name__ == "__main__":
    test_compute_models_bundles_include_realism_and_2d_latent()
    test_resolve_and_apply_h3_realism_loras_gates()
    test_h3_graph_chains_realism_and_motion_loras()
    test_clean_public_title_deduplicates_double_episode_prefix()
    print("OK: test_v5121_h3_realism_loras passed all checks")
