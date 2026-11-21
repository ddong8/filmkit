#!/usr/bin/env python3
"""验证:
1) Colab Google Drive 模型缓存 + wav2vec2/clip_vision 环境补丁 + InfiniteTalk Single/Multi 套餐生成与语法正确性
2) 多人同框说话人空间掩码 (filmkit/speaker_mask.py): PNG 零依赖编解码、居中裁切坐标对齐、互斥掩码分区、纯静音 WAV
3) InfiniteTalk V2V / I2V 单人与多人隔离 ComfyUI API 图结构完整性
4) Studio Settings 持久化 compute_gdrive_cache / compute_gdrive_dir
"""
from __future__ import annotations

import struct
import sys
import tempfile
import wave
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, speaker_mask
from filmkit.serve.compute import MODEL_BUNDLES, _build_setup_code, resolve_bundle_items
from filmkit.serve.studio_store import StudioStore


def _make_dummy_png(path: Path, width: int, height: int) -> Path:
    grid = bytearray(width * height)
    return speaker_mask.write_binary_mask_png(width, height, grid, path)


def _decode_gray_png(path: Path) -> tuple[int, int, bytes]:
    raw = path.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    w, h = struct.unpack(">II", raw[16:24])
    idx = 8
    idat = bytearray()
    while idx < len(raw):
        clen = struct.unpack(">I", raw[idx : idx + 4])[0]
        ctype = raw[idx + 4 : idx + 8]
        cdata = raw[idx + 8 : idx + 8 + clen]
        if ctype == b"IDAT":
            idat.extend(cdata)
        idx += 12 + clen
    decompressed = zlib.decompress(bytes(idat))
    out = bytearray()
    stride = w + 1
    for y in range(h):
        assert decompressed[y * stride] == 0
        out.extend(decompressed[y * stride + 1 : (y + 1) * stride])
    return w, h, bytes(out)


def test_compute_bundles_and_setup_script():
    assert "infinitetalk" in MODEL_BUNDLES
    items = resolve_bundle_items(["infinitetalk", "seedvr2_fp16"])
    local_rels = [x[2] for x in items]
    assert "diffusion_models/Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors" in local_rels
    assert "diffusion_models/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors" in local_rels
    assert "diffusion_models/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors" in local_rels
    assert "clip_vision/clip_vision_h.safetensors" in local_rels
    assert "wav2vec2/wav2vec2-chinese-base_fp16.safetensors" in local_rels
    assert "diffusion_models/seedvr2_7b_fp16.safetensors" in local_rels
    # 校验 clip_vision_h 来源为 Comfy-Org 标准 HF 格式
    clip_entry = [x for x in items if x[2] == "clip_vision/clip_vision_h.safetensors"][0]
    assert clip_entry[0] == "Comfy-Org/Wan_2.1_ComfyUI_repackaged", clip_entry

    code = _build_setup_code(
        ["infinitetalk", "seedvr2_fp16"],
        use_gdrive_cache=True,
        gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
    )
    compile(code, "<colab_setup>", "exec")
    assert "drive.mount" in code
    assert "/content/drive/MyDrive/filmkit_models" in code
    assert "_run_encoder_with_hidden_states" in code
    assert "vision_model." in code
    assert "ComfyUI-WanVideoWrapper" in code
    assert "pyloudnorm" in code
    print("[PASS] Colab Google Drive cache & environment patches verified")


def test_speaker_mask_geometry_and_partition():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        # 构造 1024x1536 (2:3) 竖屏首帧 -> center-crop 到 480x832 (9:15.6)
        img = _make_dummy_png(root / "frame.png", 1024, 1536)
        assert speaker_mask.read_image_size(img) == (1024, 1536)

        # 左边说话人 (李世民), 右边静默人 (沈砚)
        res = speaker_mask.prepare_multi_speaker_assets(
            img,
            audio_duration_sec=5.2,
            target_w=480,
            target_h=832,
            work_dir=root,
            prefix="s08",
            manual_speaker_box=[180, 120, 760, 480],
            manual_other_boxes=[[200, 520, 780, 880]],
        )
        assert res is not None
        w1, h1, sp = _decode_gray_png(res["speaker_mask"])
        w2, h2, ot = _decode_gray_png(res["others_mask"])
        w3, h3, bg = _decode_gray_png(res["bg_mask"])
        assert (w1, h1) == (w2, h2) == (w3, h3) == (480, 832)

        # 校验三张掩码严格互斥且完整覆盖全部像素 (sp + ot + bg == 255)
        sp_px = sum(1 for v in sp if v == 255)
        ot_px = sum(1 for v in ot if v == 255)
        bg_px = sum(1 for v in bg if v == 255)
        assert sp_px > 10000 and ot_px > 10000 and bg_px > 10000
        assert sp_px + ot_px + bg_px == 480 * 832
        for a, b, c in zip(sp, ot, bg):
            assert (a == 255) + (b == 255) + (c == 255) == 1

        # 校验纯静音 WAV
        with wave.open(str(res["silence_wav"]), "rb") as wf:
            assert wf.getnchannels() == 1
            assert wf.getsampwidth() == 2
            assert wf.getframerate() == 16000
            dur = wf.getnframes() / 16000.0
            assert 5.6 <= dur <= 5.8
            frames = wf.readframes(wf.getnframes())
            assert set(frames) == {0}
    print("[PASS] speaker_mask center-crop alignment, non-overlapping partition & silence WAV verified")


def test_infinitetalk_single_and_multi_graphs():
    cfg = {"title": "t", "fps": 24, "width": 480, "height": 832, "length": 81}
    g_single, _ = graphs.infinitetalk_lips_graph(cfg, "v.mp4", "a.wav", 1001, "p", 24)
    assert g_single["14"]["inputs"]["model"] == graphs.INFINITETALK_MODELS["talk"]
    assert "audio_2" not in g_single["11"]["inputs"]
    assert "ref_target_masks" not in g_single["11"]["inputs"]

    g_multi, _ = graphs.infinitetalk_lips_graph(
        cfg, "v.mp4", "a.wav", 1001, "p", 24,
        silent_audio_name="sil.wav",
        speaker_mask_name="sp.png",
        others_mask_name="ot.png",
        bg_mask_name="bg.png",
    )
    assert g_multi["14"]["inputs"]["model"] == graphs.INFINITETALK_MODELS["talk_multi"]
    assert g_multi["11"]["inputs"]["audio_2"] == ["9b", 0]
    assert g_multi["11"]["inputs"]["ref_target_masks"] == ["26", 0]
    assert g_multi["9b"]["inputs"]["audio"] == "sil.wav"
    assert g_multi["26"]["class_type"] == "ImageToMask"

    gi_multi = graphs.infinitetalk_i2v_graph(
        "f.png", "a.wav", "prompt", 120, 25, 2108, "s08",
        silent_audio_name="sil.wav",
        speaker_mask_name="sp.png",
        others_mask_name="ot.png",
        bg_mask_name="bg.png",
    )
    assert gi_multi["14"]["inputs"]["model"] == graphs.INFINITETALK_MODELS["talk_multi"]
    assert gi_multi["11"]["inputs"]["audio_2"] == ["9b", 0]
    assert gi_multi["11"]["inputs"]["ref_target_masks"] == ["26", 0]
    print("[PASS] InfiniteTalk V2V & I2V single/multi graph wiring verified")


def test_studio_settings_gdrive_defaults():
    with tempfile.TemporaryDirectory() as tmp:
        store = StudioStore(Path(tmp) / "studio.db")
        st = store.get_settings()
        assert st["compute_gdrive_cache"] is True
        assert st["compute_gdrive_dir"] == "/content/drive/MyDrive/filmkit_models"
        assert "h3" in st["compute_models"] and "seedvr2_fp16" in st["compute_models"]
        st2 = store.update_settings({"compute_gdrive_cache": False, "compute_gdrive_dir": "/content/drive/MyDrive/custom"})
        assert st2["compute_gdrive_cache"] is False
        assert st2["compute_gdrive_dir"] == "/content/drive/MyDrive/custom"
    print("[PASS] StudioStore Google Drive cache settings persistence verified")


if __name__ == "__main__":
    test_compute_bundles_and_setup_script()
    test_speaker_mask_geometry_and_partition()
    test_infinitetalk_single_and_multi_graphs()
    test_studio_settings_gdrive_defaults()
    print("ALL TESTS PASSED!")
