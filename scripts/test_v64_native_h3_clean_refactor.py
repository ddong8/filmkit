#!/usr/bin/env python3
"""FilmKit v6.4.0 清理负优化与纯净原生 MiniMax-H3 主链路全栈回归测试。

验证：
1) 跨模型 LoRA 架构硬护栏：FL2V Turbo LoRA 严禁加载到 Ref2VA 主干（杜绝 34 处 adaln_proj shape invalid）；
2) 纯净原生模式（h3_pure_native=True）：无论残留多少旧加速开关，图构建严格做到 0 LoRA / 0 稀疏注意力 / 0 特征缓存；
3) 演播台 DEFAULT_SETTINGS、compile_episode_config 与 _animate_via_comfy_h3 全线默认纯净原生 24 步直出；
4) 运镜与提示词不再静默覆盖锁机位，提供 build_native_h3_scene_prompt 纯净官方整场多镜头构造器；
5) 合成 TTS 音色锚点拦截（is_synthetic_tts_voice_anchor）+ 原生声纹多角色切片提取（extract_native_speaker_voices_from_clip）；
6) 默认禁用低质 musicgen-small 回落配乐，纯净原生模式保留原片真实声场。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import graphs, production as prod, video as vid
from filmkit.pipeline import audio_sync
from filmkit.serve import compute_models, compute_scripts, engines
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore, resolve_h3_speed_tier


def test_cross_model_lora_guard_and_pure_native_zero_patches() -> None:
    ref_model = "minimax_h3_ref2va_pruned_bf16.safetensors"
    fl_model = "minimax_h3_fl2va_pruned_bf16.safetensors"
    fl_turbo = "minimax_h3_fl2v_turbo_8step_v1.2_768p_comfyui_bf16.safetensors"
    shared_real = "h3-realism-people-t2v-i2v-r2v.safetensors"

    # FL2V 专属 Turbo LoRA 严禁挂到 Ref2VA
    assert not graphs.is_h3_lora_compatible(fl_turbo, ref_model)
    assert graphs.is_h3_lora_compatible(fl_turbo, fl_model)
    assert graphs.is_h3_lora_compatible(shared_real, ref_model)
    assert graphs.is_h3_lora_compatible(shared_real, fl_model)

    models_ref = {
        "diffusion": ref_model,
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    # 即使非原生模式显式传了 fl2v_turbo 给 ref2va，也必须被硬拦截
    g_guarded = graphs.h3_reference_graph(
        {
            "width": 768, "height": 1344, "fps": 24, "steps": 24,
            "loras": [{"name": fl_turbo, "strength": 1.0}],
        },
        models_ref, "test prompt", 12345, 141, ["a.jpg"], "guard_test",
    )
    assert not any(n.get("class_type") == "LoraLoaderModelOnly" for n in g_guarded.values())

    # 纯净原生模式：即使残留所有加速开关和 LoRA，图里严格 0 LoRA、0 注意力补丁、0 缓存节点
    poisoned_cfg = {
        **graphs.H3_PURE_NATIVE_CFG,
        "h3_pure_native": True,
        "loras": [{"name": shared_real, "strength": 0.45}],
        "h3_sched_sol_attn": True,
        "h3_sol_attn": True,
        "h3_safe_sage_attention": True,
        "h3_teacache": True,
        "h3_liteca": True,
        "h3_spectrum": True,
    }
    g_pure = graphs.h3_reference_graph(
        poisoned_cfg, models_ref, "pure prompt", 202701, 277, ["a.jpg"], "pure_test",
    )
    forbidden = {
        "LoraLoaderModelOnly",
        "MiniMaxH3ScheduledSolAttentionPatch",
        "SolAttentionPatch",
        "LiaowuMiniMaxH3SafeSageAttentionPatch",
        "TeaCache",
        "LiteCaFeatureCache",
        "SpectrumApplyMiniMaxH3",
    }
    used_types = {n.get("class_type") for n in g_pure.values()}
    assert used_types.isdisjoint(forbidden), used_types & forbidden
    assert g_pure["9"]["inputs"]["steps"] == 24
    assert g_pure["16"]["inputs"]["shift_video"] == 12.0
    assert g_pure["16"]["inputs"]["shift_audio"] == 3.0


def test_default_settings_and_native_bundle_clean() -> None:
    assert DEFAULT_SETTINGS["h3_pure_native"] is True
    assert DEFAULT_SETTINGS["h3_steps"] == 24
    assert DEFAULT_SETTINGS["compute_h3_safe_sage_attention"] is False
    assert DEFAULT_SETTINGS["h3_realism_loras"] is False
    assert DEFAULT_SETTINGS["h3_fl2va_turbo8_enabled"] is False
    assert DEFAULT_SETTINGS["h3_sched_sol_attn_enabled"] is False
    assert DEFAULT_SETTINGS["h3_liteca_enabled"] is False
    assert DEFAULT_SETTINGS["h3_spectrum_enabled"] is False
    assert DEFAULT_SETTINGS["h3_sol_vae_enabled"] is False
    assert DEFAULT_SETTINGS["true_lcut_enabled"] is False
    assert DEFAULT_SETTINGS["neural_foley"] is False
    assert "h3_ref2va_native_bf16" in DEFAULT_SETTINGS["compute_models"]

    native_items = compute_models.resolve_bundle_items(["h3_ref2va_native_bf16"])
    native_paths = [x[2] for x in native_items]
    assert len(native_paths) == 4
    assert all("loras/" not in p for p in native_paths)
    assert resolve_h3_speed_tier({"h3_pure_native": True, "h3_speed_tier": "fast", "h3_steps": 24}) == (24, False, 0.10)


def test_camera_lock_respected_and_native_scene_prompt_clean() -> None:
    # 显式 locked_static 绝不被悄悄改写成抖镜/推近
    assert cine.resolve_camera_move_key({"shot_scale": "closeup", "speaker": "zhou", "camera_move": "locked_static"}) == "locked_static"
    studio_static = engines.build_h3_multimodal_prompt(
        "Zhou argues across the piano", motion="locked_static", dialogue="周：凭什么？",
    )
    assert "static shot on a locked tripod" in studio_static
    assert "shakes slightly" not in studio_static

    # 纯净官方整场提示词直接透传不被二次包装
    native_p = cine.build_native_h3_scene_prompt(
        ref_descriptions=[
            ("shenzhi", "Shen Zhi, shot on ARRI Alexa 35"),
            ("zhou", "Zhou Yanshen"),
        ],
        voice_speakers=[("shenzhi", "Shen Zhi")],
        beats=[
            {"staging": "Shen Zhi presses a white piano key", "line": "周先生，琴胆被人换过了。"},
            {"staging": "Zhou looks back in disbelief", "line": "这不可能！"},
        ],
        soundscape="Muted wooden piano key clack in a sunlit room.",
    )
    assert "<Audio 1> is the natural Mandarin voice of Shen Zhi." in native_p
    assert "<Audio 2>" not in native_p  # 静默或未传参考音的角色不强行挂 Audio 标签
    assert "ARRI" not in native_p and "r34l1sm" not in native_p
    assert "<d>[Chinese] 周先生，琴胆被人换过了。 </d>" in native_p
    assert "non_diegetic_music: None." in native_p
    passed = engines.build_h3_multimodal_prompt(native_p, has_first_frame=False)
    assert passed == native_p

    # build_multishot_scene_prompt 默认保留导演写的静态机位，仅显式 motivate_camera=True 才改写
    sc = {
        "refs": ["zhou", "lu"],
        "cast_names": {"zhou": "Zhou", "lu": "Lu"},
        "location": "atelier",
        "beats": [
            {
                "scale": "ots", "speaker": "zhou", "listener": "lu", "line": "你换的？",
                "camera": "Strictly static locked tripod 50mm OTS of {zhou}",
                "action": "{zhou} speaks calmly",
            }
        ],
    }
    p_default = cine.build_multishot_scene_prompt(sc)
    assert "Strictly static locked tripod 50mm OTS" in p_default
    p_mot = cine.build_multishot_scene_prompt(sc, motivate_camera=True)
    assert "Strictly static locked tripod" not in p_mot


def test_synthetic_tts_anchor_blocked_and_native_voice_extraction(tmp_path: Path) -> None:
    assert audio_sync.is_synthetic_tts_voice_anchor(tmp_path / "edge_tts_xiaoxiao.wav") is True
    assert audio_sync.is_synthetic_tts_voice_anchor(tmp_path / "char_zhou_yunxi.wav") is True
    assert audio_sync.is_synthetic_tts_voice_anchor(tmp_path / "shenzhi_native.wav") is False

    meta_synth = tmp_path / "actor_a.wav"
    meta_synth.write_bytes(b"RIFF" + b"\x00" * 100)
    meta_synth.with_suffix(".wav.meta.json").write_text(json.dumps({"source": "edge_tts"}), encoding="utf-8")
    assert audio_sync.is_synthetic_tts_voice_anchor(meta_synth) is True

    meta_native = tmp_path / "actor_b.wav"
    meta_native.write_bytes(b"RIFF" + b"\x00" * 100)
    meta_native.with_suffix(".wav.meta.json").write_text(json.dumps({"source": "native_h3"}), encoding="utf-8")
    assert audio_sync.is_synthetic_tts_voice_anchor(meta_native) is False

    # 用真实 FFmpeg 造一段 6 秒双人轮流发声测试片，验证 extract_native_speaker_voices_from_clip 切出两份 24kHz 单声道原生声纹
    ff = vid.find_ffmpeg(None)
    clip = tmp_path / "scene_01.mp4"
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=160x160:d=6:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "32000",
            str(clip),
        ],
        check=True,
    )
    out_dir = tmp_path / "voices"
    segs = [
        {"start": 0.2, "end": 2.6, "text": "周先生琴胆被人换过了"},
        {"start": 3.0, "end": 5.6, "text": "这不可能二十年都在琴房里"},
    ]
    extracted = audio_sync.extract_native_speaker_voices_from_clip(
        ff, clip, [("shenzhi", "周先生琴胆被人换过了"), ("zhou", "这不可能二十年都在琴房里")],
        out_dir, whisper_segments=segs,
    )
    assert set(extracted.keys()) == {"shenzhi", "zhou"}
    for k, wp in extracted.items():
        assert wp.is_file() and wp.stat().st_size > 16_000
        assert audio_sync.is_synthetic_tts_voice_anchor(wp) is False
        m = json.loads(wp.with_suffix(".wav.meta.json").read_text(encoding="utf-8"))
        assert m["source"] == "native_h3" and m["speaker"] == k


def test_musicgen_small_disabled_by_default_and_studio_compile_pure(tmp_path: Path) -> None:
    launch_src = compute_scripts._build_launch_code("tok123", with_indextts=False, dual_worker=False)
    assert "musicgen_small_disabled_by_default" in launch_src

    spec = prod.FilmSpec(
        slug="pure_test",
        title="Pure Test",
        shots=[],
        ref_files={},
        h3_prompt=lambda *a, **k: "",
        film_dir=tmp_path,
        bgm_file=tmp_path / "score.mp3",
        bgm_prompt="",
        pure_native=True,
    )
    ff = vid.find_ffmpeg(None)
    assert prod._ensure_bgm(spec, api_key="", ff=ff, total=60.0) is None

    st = StudioStore(tmp_path / "studio.db")
    try:
        proj = st.create_project("纯净原生对照测试", preset="live_action_drama")
        ep = st.create_episode(proj["id"], "第1集", engine="h3", story_text="测试剧情")
        shots = st.replace_episode_shots(ep["id"], [{"prompt": "两人对峙", "dialogue": "沈：开始吧。", "duration": 11.5}])
        img_rel = "assets/v64/shot_01.jpg"
        img_abs = tmp_path / img_rel
        img_abs.parent.mkdir(parents=True, exist_ok=True)
        img_abs.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 128)
        st.add_shot_candidate(shots[0]["id"], path=img_rel, kind="image", source="test")
        cfg, _ = st.compile_episode_config(tmp_path, ep["id"])
        assert cfg["h3_pure_native"] is True
        assert cfg["steps"] == 24
        assert cfg["h3_safe_sage_attention"] is False
        assert cfg["h3_teacache"] is False
    finally:
        st.close()


if __name__ == "__main__":
    test_cross_model_lora_guard_and_pure_native_zero_patches()
    test_default_settings_and_native_bundle_clean()
    test_camera_lock_respected_and_native_scene_prompt_clean()
    print("OK: test_v64_native_h3_clean_refactor basic checks passed")
