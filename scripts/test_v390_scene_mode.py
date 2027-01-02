#!/usr/bin/env python3
"""v3.9.0 整场戏模式（一次生成 10~15 秒原生多镜头、多人同框、动态运镜）离线回归测试。

1) 多镜头提示词：官方 [Shot N] + 时间点硬切 + (S1)/(S2) + <Picture>/<Audio> 引用，且不含锁机位/单人限制；
2) 条目规范化：台词合并、17k+5 帧网格、默认不裁剪、首帧默认不锁；
3) 分段查脸判定：远景小脸放宽、特写严格；重抽提示词不追加锁机位；
4) ref2va 图支持多段声纹与场景母图参考。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine, graphs  # noqa: E402
from filmkit import production as prod  # noqa: E402


def _scene() -> dict:
    return {
        "idx": 1, "seed": 1, "scene_id": "stable", "duration": 10.1,
        "refs": ["feng", "shen"],
        "cast_names": {"feng": "Feng Biao", "shen": "Shen Gui"},
        "cast_desc": {"feng": "burly escort captain in leather armor", "shen": "calm magistrate in charcoal robe"},
        "voices": {"feng": "gruff booming male voice speaking standard Mainland Mandarin",
                   "shen": "calm measured male voice speaking standard Mainland Mandarin"},
        "location": "dusty golden-dusk stable courtyard of Xuanquan Post",
        "lighting": "warm golden-dusk light and bronze lanterns",
        "beats": [
            {"at": 0.0, "speaker": "feng", "focus": "feng", "scale": "medium_wide",
             "camera": "Medium-wide handheld tracking shot; the camera tracks right at medium speed",
             "action": "{feng} strides past the fallen horse and stops face-to-face with {shen}",
             "line": "汗血贡马一进驿就倒！是不是你投的毒？！", "tone": "furious"},
            {"at": 4.0, "speaker": "shen", "focus": "shen",
             "camera": "Over-the-shoulder shot from behind Feng Biao onto {shen}; the camera pushes in slowly with small amplitude",
             "action": "{shen} glances down at the red clay, then lifts his calm eyes to Feng",
             "line": "马蹄底下的赤泥，从哪沾的？", "tone": "measured"},
            {"at": 8.2, "focus": "feng", "camera": "Handheld close-up of {feng}; the camera arcs slowly left",
             "action": "his brows unknit and his eyes widen in stunned realization"},
        ],
    }


def test_multishot_prompt_and_normalize() -> None:
    s = prod.normalize_scene_shot(_scene())
    assert cine.is_scene_shot(s)
    assert s["line"] == "汗血贡马一进驿就倒！是不是你投的毒？！马蹄底下的赤泥，从哪沾的？"
    assert (s["length"] - 5) % 17 == 0 and 230 <= s["length"] <= 260, s["length"]
    assert s["no_trim"] is True and s["speaker"] == "feng" and s["arcface_ref"] == "feng"
    p = cine.build_cinema_h3_prompt({**s, "_audio_speakers": ["feng", "shen"], "_scene_ref_index": 3}, style_base="Prestige cinema")
    for must in ("[Shot 1]", "[Shot 2] At 00:04.000, hard cut to", "[Shot 3] At 00:08.200, hard cut to",
                 "<Picture 1> is Feng Biao", "<Picture 2> is Shen Gui", "<Picture 3> is the exact location",
                 "<Audio 1> is strictly matched for (S1) Feng Biao", "<Audio 2> is strictly matched for (S2) Shen Gui",
                 "(S1) says", "(S2) says", "<d>[Chinese] 马蹄底下的赤泥，从哪沾的？ </d>",
                 "Feng Biao (<Picture 1>, S1)", "overall_soundscape:", "non_diegetic_music:"):
        assert must in p, (must, p)
    for banned in ("ZERO zoom", "Locked", "ONLY ONE human", "holding exact framing", "ZERO sudden zoom"):
        assert banned not in p, banned
    p_noplate = cine.build_cinema_h3_prompt({**s, "_audio_speakers": ["feng", "shen"], "_scene_ref_index": 0})
    assert "<Picture 3>" not in p_noplate and "ALL shots take place in the same location (dusty golden-dusk stable courtyard" in p_noplate
    assert "never cut to a different room" in p_noplate
    p_face = cine.build_cinema_h3_prompt({**s, "_audio_speakers": [], "_scene_ref_index": 0, "_face_ref_index": {"feng": 3, "shen": 4}})
    assert "<Picture 3> is a close-up of Feng Biao's face — the same person as <Picture 1>" in p_face
    assert "<Picture 4> is a close-up of Shen Gui's face — the same person as <Picture 2>" in p_face
    assert prod._resolve_shot_first_frame(prod.FilmSpec(slug="x", title="x", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: ""), s) is None
    _spec_default = prod.FilmSpec(slug="x", title="x", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "")
    assert _spec_default.face_closeup_refs is True and _spec_default.min_takes >= 3, "整场戏默认须开启大脸特写锁脸并每场至少抽 3 次"
    assert "bright sparkling eye catchlights" in p
    assert "never into the camera lens" not in p and "NO stiff blank" not in p
    assert "Direct full-frontal camera-aligned cinematography" not in p
    # 显式 eyeline="to_camera" 时仍支持主观直视镜头，且 enforce 不得清洗 <=25% 预算内的显式直视镜
    s_cam = _scene()
    s_cam["beats"][-1]["eyeline"] = "to_camera"
    s_cam["beats"][1]["eyeline"] = "near_axis"
    p_cam = cine.build_cinema_h3_prompt({**prod.normalize_scene_shot(s_cam), "_audio_speakers": ["feng", "shen"], "_scene_ref_index": 0})
    assert "deliberate direct eye contact into the camera lens" in p_cam
    assert "over-the-shoulder" in p_cam.lower()
    deliberate_sb = [
        {"idx": 1, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_right", "duration": 4.0},
        {"idx": 2, "speaker": "b", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_left", "duration": 4.0},
        {"idx": 3, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "near_axis", "duration": 4.0},
        {"idx": 4, "speaker": "b", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "to_camera", "duration": 4.0},
        {"idx": 5, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_right", "duration": 4.0},
    ]
    fixed_sb = cine.enforce_storyboard_diversity(deliberate_sb)
    assert fixed_sb[3]["eyeline"] == "to_camera", f"<=25% 预算内的显式 to_camera 高光镜应被保留: {fixed_sb}"
    wins = cine.scene_beat_windows(s, 10.12)
    assert wins[0][0] == 0.0 and wins[1][0] == 4.0 and wins[2] == (8.2, 10.12)
    print("[PASS] 1) 多镜头提示词、条目规范化与首帧默认不锁")


def test_scene_judge_and_reroll() -> None:
    s = prod.normalize_scene_shot(_scene())
    good = {"per_beat": [
        {"beat": 1, "key": "feng", "mean": 0.53, "presence": 1.0, "scale": "medium_wide"},
        {"beat": 2, "key": "shen", "mean": 0.80, "presence": 1.0, "scale": ""},
        {"beat": 3, "key": "feng", "mean": 0.84, "presence": 1.0, "scale": ""},
    ]}
    j = prod.judge_scene_candidate(s, good, vlm_ok=True, asr_ok=True)
    assert j["passed"] and abs(j["primary_mean"] - 0.53) < 1e-6, j
    bad = {"per_beat": [
        {"beat": 1, "key": "feng", "mean": 0.53, "presence": 1.0, "scale": "medium_wide"},
        {"beat": 2, "key": "shen", "mean": 0.599, "presence": 1.0, "scale": ""},
        {"beat": 3, "key": "feng", "mean": 0.70, "presence": 0.2, "scale": ""},
    ]}
    jb = prod.judge_scene_candidate(s, bad, vlm_ok=True, asr_ok=True)
    assert not jb["passed"] and any("镜2[shen]" in r for r in jb["reasons"]) and any("镜3[feng]" in r for r in jb["reasons"]), jb
    base = cine.build_cinema_h3_prompt({**s, "_audio_speakers": [], "_scene_ref_index": 0})
    rr = prod.build_scene_reroll_prompt(base, "Shot 2 jumped indoors")
    assert "Strictly lock camera framing" not in rr and "QC correction: Shot 2 jumped indoors." in rr
    assert rr.index("QC correction") < rr.index("overall_soundscape:")
    ctx = prod.scene_qc_context(s)
    assert "planned hard cuts at 4.0s, 8.2s" in ctx and "do NOT lower framing_score" in ctx and len(ctx) <= 1750
    print("[PASS] 2) 分段查脸判定（远景放宽、特写严格）、重抽不锁机位、质检知晓计划切点")


def test_ref2va_graph_multi_audio_scene_ref() -> None:
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "ref_image_size": "max"}
    models = {"diffusion": "ref2va.safetensors", "encoder": "enc.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
    g = graphs.h3_reference_graph(cfg, models, "p", 1, 243, ["feng.jpg", "shen.jpg", "scene.jpg"], "x",
                                  ref_audio_names=["feng.wav", "shen.wav"], first_frame=None, last_frame=None)
    inputs = g["5"]["inputs"]
    assert inputs["length"] == 243 and inputs["ref_image_size"] == "max"
    assert {"ref_images.ref_image_0", "ref_images.ref_image_1", "ref_images.ref_image_2"} <= set(inputs)
    assert {"ref_audios.ref_audio_0", "ref_audios.ref_audio_1"} <= set(inputs)
    assert "41" not in g and "43" not in g, "整场戏默认不应挂首尾帧锚定"
    print("[PASS] 3) ref2va 图支持两段声纹 + 场景母图参考 + 243 帧整场戏")


def test_v400_motion_ref_15s_hybrid_turbo_and_selective_refine() -> None:
    # 4a) 参考视频动作/运镜驱动（LoadVideo + GetVideoComponents -> ref_videos + <Video 1> 提示词）
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "ref_image_size": "max"}
    models = {"diffusion": "ref2va.safetensors", "encoder": "enc.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
    gm = graphs.h3_reference_graph(
        {**cfg, **graphs.H3_TURBO_PRESET, "lora": "minimax_h3_ref2v_turbo_fusion_8step_v1.0_pruned_comfyui.safetensors"},
        models, "p", 7, 362, ["feng.jpg", "shen.jpg"], "x_v4",
        ref_audio_names=["feng.wav"], ref_video_names=["motion_a.mp4", "motion_b.mp4"],
    )
    assert gm["50"]["class_type"] == "LoadVideo" and gm["50"]["inputs"]["file"] == "motion_a.mp4"
    assert gm["51"]["class_type"] == "GetVideoComponents" and gm["51"]["inputs"]["video"] == ["50", 0]
    assert gm["5"]["inputs"]["ref_videos.ref_video_0"] == ["51", 0]
    assert gm["5"]["inputs"]["ref_videos.ref_video_1"] == ["53", 0]
    assert gm["5"]["inputs"]["length"] == 362
    assert gm["15l"]["class_type"] == "LoraLoaderModelOnly"
    assert gm["15l"]["inputs"]["strength_model"] == 1.0
    assert gm["16"]["class_type"] == "MiniMaxH3SigmaShift" and gm["16"]["inputs"]["shift_video"] == 12.0 and gm["16"]["inputs"]["shift_audio"] == 3.0
    assert gm["8"]["inputs"]["sampler_name"] == "euler" and gm["9"]["inputs"]["steps"] == 8

    s = prod.normalize_scene_shot(_scene())
    pm = cine.build_cinema_h3_prompt({**s, "_motion_ref_descs": ["rapid sword draw tracking arc"], "_scene_ref_index": 0})
    assert "<Video 1> is a motion reference: rapid sword draw tracking arc." in pm

    # 4b) 混合权重 & Turbo LoRA 自动解析（不改动默认 ref2va 优先级，显式 hybrid 命中混合权重）
    class _FakeClient:
        def has_node(self, name: str) -> bool:
            return name in ("UNETLoader", "LoraLoaderModelOnly")

        def combo_options(self, node: str, field: str) -> list[str]:
            if node == "UNETLoader":
                return [
                    "minimax_h3_fl2va_pruned_bf16.safetensors",
                    "minimax_h3_ref2va_pruned_bf16.safetensors",
                    "minimax_h3_hybrid_fl2va_ref2va_b30-49_bf16.safetensors",
                ]
            if node == "LoraLoaderModelOnly":
                return [
                    "minimax_h3_ref2v_turbo_fusion_8step_v1.0_comfyui.safetensors",
                    "minimax_h3_ref2v_turbo_fusion_8step_v1.0_pruned_comfyui.safetensors",
                ]
            return []

    fc = _FakeClient()
    assert graphs.resolve_ref2va_model(fc, wanted="ref2va_bf16") == "minimax_h3_ref2va_pruned_bf16.safetensors"
    assert graphs.resolve_ref2va_model(fc, wanted="hybrid") == "minimax_h3_hybrid_fl2va_ref2va_b30-49_bf16.safetensors"
    assert graphs.resolve_lora_model(fc, wanted="turbo_fusion") == "minimax_h3_ref2v_turbo_fusion_8step_v1.0_pruned_comfyui.safetensors"

    # 4c) 15 秒整场戏（124~362 帧 17k+5 网格）与多镜多样性审计展开
    s15 = prod.normalize_scene_shot({
        **_scene(),
        "duration": 15.0,
        "beats": [
            {"at": 0.0, "speaker": "feng", "focus": "feng", "scale": "wide", "camera": "Wide low-angle tracking shot", "action": "{feng} storms in"},
            {"at": 3.0, "speaker": "shen", "focus": "shen", "scale": "ots", "camera": "Over-the-shoulder push-in onto {shen}", "action": "{shen} raises hand", "line": "且慢。"},
            {"at": 6.2, "no_face": True, "scale": "extreme_closeup", "camera": "100mm macro high-angle close-up", "action": "red clay crumbles off the hoof"},
            {"at": 8.6, "speaker": "feng", "focus": "feng", "scale": "closeup", "camera": "Tight handheld close-up arcing around {feng}", "action": "{feng} freezes", "line": "这泥……"},
            {"at": 11.8, "speaker": "shen", "focus": "shen", "scale": "medium", "camera": "Medium two-shot drifting right", "action": "{shen} steps closer", "line": "是你自己带来的。"},
        ],
    })
    assert s15["length"] == 362 and abs(s15["duration"] - 15.08) < 0.02, s15
    assert prod.normalize_scene_shot({**_scene(), "duration": 22.0})["length"] == 362
    assert prod.normalize_scene_shot({**_scene(), "duration": 3.0})["length"] == 124
    ctx15 = prod.scene_qc_context(s15)
    assert "Shot 5 (11.8-" in ctx15 and "planned hard cuts at 3.0s, 6.2s, 8.6s, 11.8s" in ctx15
    div15 = cine.audit_storyboard_diversity([s15])
    assert div15["score"] >= 80, div15

    # 4d) 超分后定向人脸精修筛选：只挑非远景且 ArcFace < 0.72 的镜头段，绝不动已经很像（>=0.72）的镜头
    targets = prod.select_beats_for_face_refine(
        s15,
        {"per_beat": [
            {"beat": 1, "key": "feng", "mean": 0.55, "scale": "wide", "start": 0.0, "end": 3.0},
            {"beat": 2, "key": "shen", "mean": 0.84, "scale": "ots", "start": 3.0, "end": 6.2},
            {"beat": 3, "key": "", "skipped": True},
            {"beat": 4, "key": "feng", "mean": 0.64, "scale": "closeup", "start": 8.6, "end": 11.8},
            {"beat": 5, "key": "shen", "mean": 0.75, "scale": "medium", "start": 11.8, "end": 15.08},
        ]},
        min_sim=0.72,
    )
    assert [t["beat"] for t in targets] == [4] and targets[0]["key"] == "feng", targets

    # 4e) 真实 FFmpeg 动作参考视频规整（24fps、短边<=768、无音轨、时长截断 2~15s）+ 审稿展开带多角色与非直视视线
    import tempfile
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_mref_test_") as td:
        td_p = Path(td)
        src_v = td_p / "src.mp4"
        norm_v = td_p / "norm.mp4"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1080x1920:rate=30:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(src_v)])
        out_v = prod._normalize_motion_ref_video(ff, src_v, norm_v, start=0.0, duration=2.5)
        assert out_v.is_file() and vid.mp4_valid(out_v, ff, fp)
        w, h = vid.probe_resolution(out_v, ff, fp)
        assert min(w, h) <= 768 and vid.probe_duration(out_v, ff, fp) >= 2.0, (w, h)
    exp = prod.expand_scene_beats_for_review([s15], {"feng": "冯彪", "shen": "沈归"})
    assert len(exp) == 5 and all(e["eyeline"] != "to_camera" for e in exp), exp
    print("[PASS] 4) 参考视频真实规整 + 混合/Turbo LoRA 图解析 + 15 秒 362 帧整场 + 定向低分镜精修筛选")


def test_v410_tail_guide_latent_upscale_controlnet_context_windows_and_lora_trainer() -> None:
    import tempfile
    from filmkit import video as vid
    from filmkit.pipeline import h3_lora_trainer as hlt

    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 20, "ref_image_size": "max",
           "loras": [{"name": "xqz_shen_r16.safetensors", "strength": 0.75}],
           "lora": "minimax_h3_ref2v_turbo_fusion_8step_v1.0_pruned_comfyui.safetensors",
           "hybrid_merge": {"base": "fl2va.safetensors", "overlay": "ref2va.safetensors", "overlay_blocks": (45, 49)}}
    models = {"diffusion": "ref2va.safetensors", "encoder": "enc.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors",
              "h3_latent_upscaler": "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors"}

    # 5a) 5帧真实尾段续拍 + FunControlNet + 多LoRA叠加 + ModelMergeMiniMaxH3(blocks 45-49) + ContextWindows(>15s) + ref_video_audios
    g = graphs.h3_reference_graph(
        cfg, models, "p", 99, 447, ["shen.jpg"], "x_v41",
        ref_audio_names=["shen.wav"], ref_video_names=["ref_act.mp4"], ref_video_audio_names=[True],
        guide_video_name="prev_tail5.mp4", guide_frame_idx=0, guide_with_audio=True,
        control_video_name="pose.mp4", control_model_patch="MiniMax-H3-Fun-Controlnet-Union.safetensors",
        control_strength=0.85, inpaint_source_video="src.mp4", inpaint_mask_video="mask.mp4",
    )
    assert g["1m"]["class_type"] == "ModelMergeMiniMaxH3"
    assert g["1m"]["inputs"]["blocks.44."] == 1.0 and g["1m"]["inputs"]["blocks.45."] == 0.0 and g["1m"]["inputs"]["final_layer.video_out."] == 1.0
    assert g["44"]["class_type"] == "LoadVideo" and g["46"]["class_type"] == "MiniMaxH3AddGuide" and g["46"]["inputs"]["audio"] == ["45", 1]
    assert g["15l_0"]["class_type"] == "LoraLoaderModelOnly" and g["15l_1"]["class_type"] == "LoraLoaderModelOnly"
    assert g["60"]["class_type"] == "ModelPatchLoader" and g["65"]["class_type"] == "MiniMaxH3FunControlNetApply"
    assert g["65"]["inputs"]["control_video"] == ["62", 0] and g["65"]["inputs"]["source_video"] == ["64", 0] and g["65"]["inputs"]["mask"] == ["68", 0]
    assert g["16w"]["class_type"] == "MiniMaxH3ContextWindows" and g["16w"]["inputs"]["context_length"] == 243
    assert g["5"]["inputs"]["ref_video_audios.ref_video_audio_0"] == ["51", 1]

    # 5b) MiniMax-H3 原生潜在空间 3D 超分 + 3 步低噪精修图（保留确认版原音轨 ["21", 1]）
    gu = graphs.h3_latent_upscale_graph(
        {"fps": 24, "lora": "turbo.safetensors", "h3_safe_sage_attention": True},
        models, "p", 7, "confirmed_768p.mp4", "up1080",
        length=260, target_w=1080, target_h=1920, ref_image_names=["shen.jpg"],
    )
    assert gu["22"]["class_type"] == "LatentUpscaleModelLoader"
    assert gu["24"]["class_type"] == "VAEEncodeAudio" and "vae" in gu["24"]["inputs"]
    assert gu["25"]["class_type"] == "LTXVConcatAVLatent"
    assert gu["26"]["class_type"] == "MiniMaxH3LatentUpscaleWithModel" and gu["26"]["inputs"]["width"] == 1088 and gu["26"]["inputs"]["height"] == 1920
    assert gu["9"]["class_type"] == "ManualSigmas" and gu["17"]["inputs"]["audio"] == ["21", 1]

    # 5c) 超长 25 秒整场（启用 context_windows）对齐 17k+5 网格 + 微表演提示词 + 真实 FFmpeg 5 帧尾段裁剪
    s_long = prod.normalize_scene_shot({**_scene(), "duration": 25.0, "context_windows": True})
    assert s_long["length"] > 362 and (s_long["length"] - 5) % 17 == 0, s_long
    s_micro = {**_scene(), "_has_tail_guide": True}
    s_micro["beats"] = [{**s_micro["beats"][0], "micro_acting": "{feng} pauses 0.5s, blinks slowly, then narrows his eyes"}]
    pm = cine.build_cinema_h3_prompt(s_micro)
    assert "Continue seamlessly from the opening guide frames" in pm and "blinks slowly, then narrows his eyes" in pm

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v41_test_") as td:
        td_p = Path(td)
        prev_v = td_p / "prev.mp4"
        tail_v = td_p / "tail5.mp4"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=768x1344:rate=24:duration=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(prev_v)])
        out_t = prod._extract_tail_guide_clip(ff, fp, prev_v, tail_v, tail_frames=5)
        assert out_t is not None and out_t.is_file() and vid.mp4_valid(out_t, ff, fp)
        # LoRA 训练素材规整与 dataset.toml / musubi-tuner 命令生成校验
        tr_v, tr_f = hlt.normalize_training_video(ff, fp, prev_v, td_p / "vids/clip1.mp4", max_sec=1.6, short_edge=576)
        assert tr_v.is_file() and (tr_f - 5) % 17 == 0 and tr_f >= 22
        toml_p = hlt.write_musubi_dataset_toml(td_p / "dataset.toml", video_dir=td_p / "vids")
        assert toml_p.is_file() and "target_frames = [22, 39, 56, 73, 90, 124]" in toml_p.read_text()
        plan = hlt.build_musubi_train_plan(toml_p, td_p / "out", "xqz_shen_r16")
        train_s = " ".join(plan["train_cmd"])
        cache_l_s = " ".join(plan["cache_latents_cmd"])
        cache_t_s = " ".join(plan["cache_text_cmd"])
        assert "minimax_h3_train_network.py" in train_s and "--task ref2va" in train_s
        assert "--h3_guidance_loss_scale 4.0" in train_s and "--timestep_sampling uniform" in train_s and "--discrete_flow_shift 1.0" in train_s
        assert "--allow_experimental_duration" not in train_s and "--video_vae" in cache_l_s and "--uncond_output" in cache_t_s
    print("[PASS] 5) v4.1 5帧续拍 + 原生Latent3D超分 + FunControlNet + 滑窗 + 多LoRA + H3 LoRA训练管线全通")


def test_v420_kodak2383_halation_24fps_audio_adr_multi_angle_and_studio_parity() -> None:
    import subprocess
    import tempfile
    from filmkit import video as vid
    from filmkit.pipeline import audio_post, film_lut
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    # 6a) 真实生成 Kodak 2383 33x33x33 .cube 3D LUT + 真实 FFmpeg Halation + 24fps 原生电影帧率 + ADR 人声精修与拟音侧链混音
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v42_test_") as td:
        td_p = Path(td)
        lut_p = film_lut.ensure_kodak_2383_lut(td_p / "k2383.cube", size=17)
        assert lut_p.is_file() and "LUT_3D_SIZE 17" in lut_p.read_text()
        src_v = td_p / "src24.mp4"
        src_a = td_p / "src_a.m4a"
        fl_a = td_p / "foley.m4a"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=320x576:rate=24:duration=1.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src_v)])
        vid.run([ff, "-y", "-v", "error", "-i", str(src_v), "-vn", "-c:a", "aac", str(src_a)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=1.5", "-c:a", "aac", str(fl_a)])

        adr_a = td_p / "adr.m4a"
        ap = audio_post.polish_cinema_dialogue_audio(ff, src_a, adr_a, use_demucs="off")
        assert ap["applied"] and adr_a.is_file()
        # 校验 .wav 后缀写真实 PCM（不向 .wav 误写 AAC 裸流）
        adr_wav = td_p / "adr.wav"
        ap_w = audio_post.polish_cinema_dialogue_audio(ff, src_a, adr_wav, use_demucs="off")
        assert ap_w["applied"] and adr_wav.is_file()
        wav_codec = subprocess.check_output(
            [fp, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "default=nw=1:nk=1", str(adr_wav)]
        ).decode().strip()
        assert wav_codec == "pcm_s16le", f".wav 输出必须为 pcm_s16le，实得 {wav_codec}"
        mix_a = audio_post.mix_foley_under_dialogue(ff, adr_a, fl_a, td_p / "mix.m4a")
        assert mix_a.is_file() and mix_a.stat().st_size > 2048

        out_24 = vid.finalize(
            ff, td_p, "src24.mp4", "out24.mp4",
            native_audio=str(mix_a), total=1.5, crf=20, preset="ultrafast",
            film_finish=False, film_mastering="natural_2383", output_fps=24, strip_metadata=True,
        )
        assert Path(out_24).is_file() and vid.mp4_valid(Path(out_24), ff, fp)
        fps_out = vid.probe_fps(Path(out_24), ff, fp)
        assert abs(fps_out - 24.0) < 0.2, f"期望原生 24fps，实得 {fps_out}"

    # 6b) 3/4 侧脸参考照提示词注入 + 神经拟音图（HunyuanVideo-Foley & MMAudio）+ Studio 默认设置对齐
    s = prod.normalize_scene_shot(_scene())
    p_ang = cine.build_cinema_h3_prompt({**s, "_face_ref_index": {"feng": 3}, "_angle_ref_index": {"feng": 4}})
    assert "<Picture 4> is a 3/4 side-profile view of Feng Biao" in p_ang
    gf1 = audio_post.build_foley_graph("hunyuan_foley", "clip.mp4", "sword steel ring and horse hooves")
    gf2 = audio_post.build_foley_graph("mmaudio", "clip.mp4", "sword steel ring and horse hooves")
    assert gf1["3"]["class_type"] == "HunyuanVideoFoleySampler" and gf2["5"]["class_type"] == "MMAudioSampler"
    spec_def = prod.FilmSpec(slug="x", title="x", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "")
    assert spec_def.output_fps == 24 and spec_def.cinema_audio_polish is False and spec_def.multi_angle_refs is True
    assert DEFAULT_SETTINGS["output_fps"] == 24 and DEFAULT_SETTINGS["h3_scene_mode"] is True and DEFAULT_SETTINGS["h3_upscale_engine"] == "seedvr2"
    print("[PASS] 6) v4.2 Kodak2383+Halation真实渲染 + 原生24fps + ADR人声精修&拟音侧链 + 3/4侧脸 + Studio整场设置全通")


def test_v430_spectrum_zero_loss_latent_clearvoice_and_mmaudio_foley() -> None:
    import base64
    import http.server
    import json
    import tempfile
    import threading
    from filmkit import video as vid
    from filmkit.pipeline import audio_post
    from filmkit.serve import compute_scripts

    dummy = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
        "h3_latent_upscaler": "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors",
    }
    # 7a) SpectrumApplyMiniMaxH3 仅在 >=13 步全精度时挂载（音频零漂移配置），8 步 Turbo 草稿自动跳过
    g_sp = graphs.h3_reference_graph(
        {**prod.DEFAULT_H3_CFG, "steps": 20, "h3_spectrum": True}, dummy, "p", 11, 243, ["a.jpg"], "s_sp",
        save_video_latent=True,
    )
    assert g_sp["16s"]["class_type"] == "SpectrumApplyMiniMaxH3"
    assert g_sp["16s"]["inputs"]["offline_smoothing_replay"] is True and g_sp["16s"]["inputs"]["audio_blend_weight"] == 0.0
    assert g_sp["12s"]["class_type"] == "LTXVSeparateAVLatent" and g_sp["19"]["class_type"] == "SaveLatent"
    assert g_sp["19"]["inputs"]["samples"] == ["12s", 0]

    g_tb = graphs.h3_reference_graph(
        {**prod.DEFAULT_H3_CFG, **graphs.H3_TURBO_PRESET, "h3_spectrum": True}, dummy, "p", 11, 243, ["a.jpg"], "s_tb",
    )
    assert "16s" not in g_tb, "8步 Turbo 草稿绝不能叠加 Spectrum"

    # 7b) 零二次编码 LoadLatent 直超 1080P + 0.55 低噪精修锁口型
    assert graphs.H3_LATENT_REFINE_SIGMAS.startswith("0.55")
    g_up = graphs.h3_latent_upscale_graph(
        {"fps": 24, "sampler": "euler", "lora": "turbo.safetensors"}, dummy, "p", 42, "clip.mp4", "up0",
        length=243, target_w=1080, target_h=1920, ref_image_names=["a.jpg"], source_latent_name="shot_01.latent",
    )
    assert g_up["23"]["class_type"] == "LoadLatent" and g_up["23"]["inputs"]["latent"] == "shot_01.latent"
    assert g_up["25"]["inputs"]["video_latent"] == ["23", 0] and g_up["17"]["inputs"]["audio"] == ["21", 1]

    # 7c) 远端 Colab GPU /enhance-dialogue (ClearerVoice 48kHz) 闭环 + compute_scripts 语法校验 + MMAudio 图
    src_script = compute_scripts._build_launch_code(control_token="tok123")
    assert "/enhance-dialogue" in src_script and "_run_remote_enhance_dialogue" in src_script
    compile(src_script, "<colab_launch>", "exec")

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v43_cv_") as td:
        td_p = Path(td)
        src_a = td_p / "src32k.m4a"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=32000:duration=1.2", "-c:a", "aac", str(src_a)])

        class _H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                return

            def do_POST(self):
                assert self.headers.get("Authorization") == "Bearer tok_v43"
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or "0")).decode())
                raw_wav = base64.b64decode(body["audio_b64"])
                resp = json.dumps({"ok": True, "model": "MossFormer2_SE_48K", "audio_b64": base64.b64encode(raw_wav).decode()}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        srv = http.server.HTTPServer(("127.0.0.1", 0), _H)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.handle_request, daemon=True)
        t.start()
        out_a = td_p / "adr48k.m4a"
        res = audio_post.polish_cinema_dialogue_audio(
            ff, src_a, out_a, control_url=f"http://127.0.0.1:{port}", control_token="tok_v43",
        )
        t.join(timeout=5)
        srv.server_close()
        assert res["applied"] and res["method"] == "remote_MossFormer2_SE_48K" and out_a.is_file()
    print("[PASS] 7) v4.3 Spectrum无损加速 + 零编码损耗SaveLatent/LoadLatent + 0.55锁口型超分 + 远端GPU ClearerVoice 48K闭环全通")


def test_v440_motion_qc_luma_grain_shutter_solattn_tara_acestep15_and_novasr() -> None:
    import tempfile
    from filmkit import video as vid
    from filmkit.pipeline import audio_post, motion_qc
    from filmkit.serve import compute_scripts

    dummy = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_sol_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    # 8a) SolAttentionPatch（含 ComfyUI 必填 int8_qk/int8_pv）与 SafeSageAttention 互斥 + TARA-H3 时序对齐参考视频 + ACE-Step 1.5 分幕配乐图
    g_sol = graphs.h3_reference_graph(
        {**prod.DEFAULT_H3_CFG, "h3_sol_attn": True, "h3_safe_sage_attention": True, "h3_tara": True},
        dummy, "p", 7, 243, ["a.jpg"], "s_sol", ref_video_names=["mot.mp4"],
    )
    assert g_sol["16sol"]["class_type"] == "SolAttentionPatch" and "16b" not in g_sol
    assert g_sol["16sol"]["inputs"]["tau"] == 1.0
    assert g_sol["16sol"]["inputs"]["int8_qk"] is False and g_sol["16sol"]["inputs"]["int8_pv"] is False
    g_sol_i8 = graphs.h3_reference_graph(
        {**prod.DEFAULT_H3_CFG, "h3_sol_attn": {"int8_qk": True, "int8_pv": False, "tau": 1.3}},
        dummy, "p", 7, 243, ["a.jpg"], "s_sol_i8",
    )
    assert g_sol_i8["16sol"]["inputs"]["int8_qk"] is True and g_sol_i8["16sol"]["inputs"]["int8_pv"] is False
    assert g_sol["16t"]["class_type"] == "TARAH3TemporalAlignment" and g_sol["16t"]["inputs"]["motion_video_index"] == 1
    # 8a-2) MMAudio 神经拟音双端防呆：中文声音词转英文 CLIP 提示词、production.py 用 _resolve_work_audio(seg_i)、assemble.py 调用真实 mix_foley_under_dialogue
    en_fp = audio_post.normalize_foley_prompt("呼啸风沙、马蹄急停、火把噼啪、木门吱呀")
    assert "horse hooves" in en_fp and "desert wind" in en_fp and "wooden door" in en_fp, en_fp
    asm_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
    assert "mix_neural_foley" not in asm_src and "mix_foley_under_dialogue(" in asm_src
    prod_src_foley = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert "audio_post.generate_neural_foley_clip(\n                        _fc, ff, Path(seg_i)" not in prod_src_foley
    assert "seg_path = _resolve_work_audio(seg_i)" in prod_src_foley

    act_bgm = audio_post.build_act_structured_score_prompt(
        [{"duration": 10.0, "emotion": "setup"}, {"duration": 12.0, "emotion": "confrontation"}, {"duration": 14.0, "emotion": "climax"}],
        "Western Han Dunhuang historical suspense",
    )
    assert "[Intro 0s-10s" in act_bgm["lyrics_structure"] and "[Climax 22s-36s" in act_bgm["lyrics_structure"] and act_bgm["bpm"] == 104
    g_ace = graphs.acestep15_bgm_graph(
        {"acestep_diffusion": "ace.safetensors", "acestep_encoder": "qwen.safetensors", "acestep_vae": "vae.safetensors"},
        act_bgm["prompt"], act_bgm["lyrics_structure"], duration_sec=act_bgm["total_sec"], bpm=act_bgm["bpm"], keyscale=act_bgm["keyscale"],
    )
    assert g_ace["4"]["class_type"] == "TextEncodeAceStepAudio1.5" and g_ace["5"]["class_type"] == "EmptyAceStep1.5LatentAudio"

    # 8b) compute_scripts 含 NovaSR 两段式 48kHz 超分、仅 >=120GB 卡自动 --highvram（80~96GB 卡走 SmartVRAM 防多 LoRA+Qwen3-VL OOM）并通过编译
    src_script = compute_scripts._build_launch_code(control_token="tok44")
    assert "NovaSR" in src_script and "MossFormer2_SE_48K" in src_script
    assert "_pre_vram_gb >= 120.0" in src_script and "_pre_vram_gb >= 60.0" not in src_script
    compile(src_script, "<colab_launch_v44>", "exec")
    # 8b-2) production.py CUDA OOM 自愈必须调用真实存在的 ComfyClient.free(unload_models=True, free_memory=True)
    import inspect
    from filmkit.comfy import ComfyClient
    prod_src = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert "client.free_memory(" not in prod_src
    assert "client.free(unload_models=True, free_memory=True)" in prod_src
    sig = inspect.signature(ComfyClient.free)
    assert "unload_models" in sig.parameters and "free_memory" in sig.parameters

    # 8c) 真实 Farneback 致密光流：精准区分呆板静止片 vs 动态流畅片，且 pick_best 淘汰僵死抽卡；真实 FFmpeg 亮度响应有机颗粒 + 180° 快门模糊
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v44_test_") as td:
        td_p = Path(td)
        static_v = td_p / "static.mp4"
        moving_v = td_p / "moving.mp4"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:size=256x256:rate=24:duration=1.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(static_v)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=256x256:rate=24:duration=1.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(moving_v)])
        d_st = motion_qc.evaluate_clip_dynamics(static_v, ffmpeg=ff, has_speech=True)
        d_mv = motion_qc.evaluate_clip_dynamics(moving_v, ffmpeg=ff, has_speech=True)
        assert not d_st["skipped"] and d_st["stiff_flag"] is True, f"静止僵片应标 stiff_flag=True: {d_st}"
        assert not d_mv["skipped"] and d_mv["stiff_flag"] is False and d_mv["dynamics_score"] > d_st["dynamics_score"], f"动态片得分应显著高于静止片: {d_mv} vs {d_st}"

        # 同 VLM/ArcFace 分数下，pick_best 必须淘汰呆板僵片、选中流畅动态片
        t_stiff = {"judge": {"passed": True, "primary_mean": 0.78}, "asr_ok": True, "vlm_ok": True, "vlm": {"overall_score": 7.5, "scores": {"performance": 7.5}}, "dynamics": d_st, "tag": "stiff"}
        t_fluid = {"judge": {"passed": True, "primary_mean": 0.78}, "asr_ok": True, "vlm_ok": True, "vlm": {"overall_score": 7.5, "scores": {"performance": 7.5}}, "dynamics": d_mv, "tag": "fluid"}
        assert prod.pick_best([t_stiff, t_fluid])["tag"] == "fluid"

        # 亮度响应 35mm 银盐有机颗粒 + 180° 快门模糊真实渲染校验
        out_cin = vid.finalize(
            ff, td_p, "moving.mp4", "out_cinema24.mp4", total=1.5, crf=20, preset="ultrafast",
            film_finish=False, film_mastering="natural_2383_cinema", output_fps=24, strip_metadata=True,
        )
        assert Path(out_cin).is_file() and vid.mp4_valid(Path(out_cin), ff, fp) and abs(vid.probe_fps(Path(out_cin), ff, fp) - 24.0) < 0.2
    print("[PASS] 8) v4.4 致密光流防呆板+口型同步选片 + SolAttn/TARA-H3 + ACE-Step1.5分幕配乐 + NovaSR 48K + 亮度响应35mm颗粒与180°快门全通")


def test_v460_latent_refine_lip_weight_early_stop_cast_lora_and_lufs() -> None:
    import tempfile
    from filmkit import video as vid
    from filmkit.pipeline import h3_lora_trainer as hlt

    # 9a) 二阶段草稿 Latent 低噪精修图（保留草稿好表演与原声 0ms 零漂移，denoise=0.52）
    dummy = {"diffusion": "ref2va.safetensors", "encoder": "enc.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
    g_ref = graphs.h3_reference_graph(
        {**prod.DEFAULT_H3_CFG, "steps": 20, "h3_spectrum": True},
        dummy, "p", 42, 328, ["a.jpg"], "s_latref",
        init_video_name="draft_win.mp4", init_latent_name="draft_win.latent", refine_denoise=0.52,
    )
    assert g_ref["70"]["class_type"] == "LoadVideo" and g_ref["72"]["class_type"] == "LoadLatent"
    assert g_ref["74"]["class_type"] == "LTXVConcatAVLatent"
    assert g_ref["9"]["inputs"]["denoise"] == 0.52
    assert g_ref["12"]["inputs"]["latent_image"] == ["74", 0]
    assert g_ref["17"]["inputs"]["audio"] == ["71", 1]

    # 9b) 选片口型权重：复现 ep07 s01 draft2（真口型 0.88 / DYN 0.94 / VLM 6.60）必须击败 draft3（弱口型 0.44 / VLM 6.66）
    d2_good_lip = {
        "tag": "draft2", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.619},
        "vlm": {"overall_score": 6.60, "scores": {"performance": 6.8, "framing": 6.6, "style": 6.6}},
        "dynamics": {
            "skipped": False, "dynamics_score": 0.94, "stiff_flag": False,
            "gnm_face": {"skipped": False, "lip_sync_score": 0.88, "gnm_face_score": 0.94, "lip_frozen_flag": False, "dead_stare_flag": False},
        },
    }
    d3_weak_lip = {
        "tag": "draft3", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.652},
        "vlm": {"overall_score": 6.66, "scores": {"performance": 6.7, "framing": 6.6, "style": 6.7}},
        "dynamics": {
            "skipped": False, "dynamics_score": 0.81, "stiff_flag": False,
            "gnm_face": {"skipped": False, "lip_sync_score": 0.44, "gnm_face_score": 0.78, "lip_frozen_flag": False, "dead_stare_flag": False},
        },
    }
    assert prod.pick_best([d3_weak_lip, d2_good_lip])["tag"] == "draft2"

    # 9c) 草稿高分早停门禁
    hi = {
        "asr_ok": True, "vlm_ok": True,
        "judge": {"passed": True, "primary_mean": 0.76},
        "vlm": {"overall_score": 7.5},
        "dynamics": {"skipped": False, "stiff_flag": False, "gnm_face": {"skipped": False, "gnm_face_score": 0.92}},
    }
    assert prod._is_high_score_draft(hi) is True
    assert prod._is_high_score_draft({**hi, "vlm": {"overall_score": 6.9}}) is False
    assert prod._is_high_score_draft({**hi, "dynamics": {"skipped": False, "stiff_flag": False, "gnm_face": {"skipped": False, "gnm_face_score": 0.82}}}) is False

    # 9d) 多角色 H3 Ref2VA LoRA 自动挖掘与自动装配 + 跨场 EBU R128 LUFS 测量与对齐
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v46_test_") as td:
        td_p = Path(td)
        lora_dir = td_p / "loras"
        lora_dir.mkdir()
        (lora_dir / "xqz_shen_h3_r16.safetensors").write_bytes(b"0" * 64)
        (lora_dir / "xqz_feng_h3_r16.safetensors").write_bytes(b"0" * 64)
        l_stack, trigs = hlt.resolve_auto_character_loras(["shen", "qian", "feng"], lora_dir, "xqz", strength=0.72)
        assert l_stack == [("xqz_shen_h3_r16.safetensors", 0.72), ("xqz_feng_h3_r16.safetensors", 0.72)], l_stack
        assert trigs == ["xqz_shen", "xqz_feng"], trigs

        # 真实 FFmpeg EBU R128 响度测量 + 跨场 -16 LUFS 对齐
        c_quiet = td_p / "quiet.mp4"
        c_loud = td_p / "loud.mp4"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:size=128x128:rate=24:duration=1.2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2", "-af", "volume=-18dB",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(c_quiet)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:size=128x128:rate=24:duration=1.2",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2", "-af", "volume=-4dB",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(c_loud)])
        l_q = vid.probe_integrated_lufs(ff, c_quiet)
        l_l = vid.probe_integrated_lufs(ff, c_loud)
        assert l_q is not None and l_l is not None and l_l > l_q + 8.0, (l_q, l_l)
        cat_a = vid.concat_audio(ff, td_p, ["quiet.mp4", "loud.mp4"], [1.2, 1.2], "cat_lufs.m4a", fp, normalize_shots=True, shot_target_lufs=-16.0)
        assert cat_a and (td_p / cat_a).is_file() and vid.probe_duration(td_p / cat_a, ff, fp) >= 2.2
    print("[PASS] 9) v4.6 二阶段草稿 Latent 精修 + 真口型选片加权 + 高分早停 + 多角色 LoRA 自动装配 + EBU R128 跨场响度对齐全通")


def test_v470_studio_full_parity_scene_voice_timbre_color_match_and_auto_lora() -> None:
    import tempfile
    from filmkit import video as vid
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    # 10a) 演播台 DEFAULT_SETTINGS v6.4.0 对齐纯净原生默认（SaveLatent 保持开启，Sol-VAE/自动角色LoRA/神经拟音/ADR均默认关闭，按需开启）
    assert DEFAULT_SETTINGS["h3_pure_native"] is True
    assert DEFAULT_SETTINGS["h3_save_video_latent"] is True
    for k in ("h3_sol_vae_enabled", "h3_auto_character_loras", "neural_foley", "cinema_audio_polish"):
        assert DEFAULT_SETTINGS[k] is False, f"DEFAULT_SETTINGS[{k}] 应默认为 False（纯净原生按需开启）"

    # 10b) 多角色 LoRA 零手写自动挂载（仅挂载本地与远端均存在的 LoRA，自动识别项目缩写前缀 xqz 并防重复叠加）
    class _FakeClient:
        def object_info(self, node: str):
            return {"LoraLoaderModelOnly": {"input": {"required": {"lora_name": [["xqz_shen_h3_r16.safetensors", "xqz_feng_h3_r16.safetensors"]]}}}}

    with tempfile.TemporaryDirectory(prefix="filmkit_v47_test_") as td:
        td_p = Path(td)
        ld = td_p / "loras"
        ld.mkdir()
        (ld / "xqz_shen_h3_r16.safetensors").write_bytes(b"0" * 64)
        (ld / "xqz_feng_h3_r16.safetensors").write_bytes(b"0" * 64)
        (ld / "xqz_zhao_h3_r16.safetensors").write_bytes(b"0" * 64)  # 远端 ComfyUI 尚未同步，不应误挂
        spec = prod.FilmSpec(
            slug="xuanquan_zhi_ep08", title="test", project_slug="xuanquan_zhi",
            shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "", lora_dir=ld,
        )
        assert spec.scene_color_match is False and abs(spec.scene_color_match_strength - 0.38) < 1e-6
        cfg_out, pr_out = prod._apply_auto_character_loras(spec, _FakeClient(), ["shen", "feng", "zhao"], {}, "Han courtyard")
        names = [x["name"] for x in (cfg_out.get("loras") or [])]
        assert names == ["xqz_shen_h3_r16.safetensors", "xqz_feng_h3_r16.safetensors"], names
        assert "xqz_shen" in pr_out and "xqz_feng" in pr_out and "xqz_zhao" not in pr_out, pr_out

        # 10c) 整场戏逐角色声纹相似度门禁（同声源高分通过，换频异声源识别偏差）
        ff = vid.find_ffmpeg(None)
        anc_a = td_p / "anc_a.wav"
        anc_b = td_p / "anc_b.wav"
        clip_m = td_p / "scene.mp4"
        # 生成两段频谱迥异的合成人声模拟（低沉男声 140Hz 谐波 vs 高亮声 520Hz 谐波）
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.4*sin(2*PI*140*t)+0.25*sin(2*PI*280*t)+0.15*sin(2*PI*420*t):d=2.2:s=16000", "-c:a", "pcm_s16le", str(anc_a)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.4*sin(2*PI*520*t)+0.25*sin(2*PI*1040*t)+0.15*sin(2*PI*1560*t):d=2.2:s=16000", "-c:a", "pcm_s16le", str(anc_b)])
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:size=128x128:rate=24:duration=4.4",
            "-i", str(anc_a), "-i", str(anc_b),
            "-filter_complex", "[1:a][2:a]concat=n=2:v=0:a=1[aout]",
            "-map", "0:v", "-map", "[aout]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip_m),
        ])
        shot_vt = {
            "length": 107,
            "beats": [
                {"at": 0.0, "speaker": "shen", "line": "马蹄红泥从何而来？"},
                {"at": 2.2, "speaker": "feng", "line": "老子一刀劈开！"},
            ],
        }
        vt_ok = prod.score_scene_voice_timbre(ff, clip_m, shot_vt, 4.4, {"shen": anc_a, "feng": anc_b}, min_sim=0.55)
        assert not vt_ok["skipped"] and vt_ok["passed"] is True and vt_ok["min_sim"] >= 0.70, vt_ok
        vt_swap = prod.score_scene_voice_timbre(ff, clip_m, shot_vt, 4.4, {"shen": anc_b, "feng": anc_a}, min_sim=0.75)
        assert not vt_swap["skipped"] and vt_swap["min_sim"] < vt_ok["min_sim"] - 0.15, (vt_swap, vt_ok)

        # 10d) 演播台单镜 eyeline SQLite 持久化 + Prompt 注入 + 前端 v4.7 开关与 GNM 展示核对
        from filmkit.serve.studio_store import StudioStore
        from filmkit.serve import engines as srv_eng
        st = StudioStore(td_p / "studio.db")
        p_row = st.create_project("测试剧", style="Western Han cinema")
        e_row = st.create_episode(p_row["id"], "第1集")
        shs = st.replace_episode_shots(e_row["id"], [{"prompt": "Shen Gui", "shot_scale": "closeup", "camera_angle": "eye_level", "eyeline": "near_axis", "duration": 4.0}])
        assert shs[0]["eyeline"] == "near_axis"
        patched = st.update_shot(shs[0]["id"], eyeline="to_camera")
        assert patched and patched["eyeline"] == "to_camera"
        p_h3 = srv_eng.build_h3_multimodal_prompt("Shen Gui", shot_scale="closeup", eyeline="to_camera")
        assert "deliberate direct eye contact into the camera lens" in p_h3.lower()
        assert "not a stiff blank" not in p_h3.lower() and "no stiff blank" not in p_h3.lower()
        settings_files = [ROOT / "web" / "src" / "components" / "SettingsView.tsx"] + sorted(
            (ROOT / "web" / "src" / "components" / "settings").glob("*.tsx")
        )
        sv_src = "\n".join(p.read_text(encoding="utf-8") for p in settings_files if p.is_file())
        for ui_k in ("h3_scene_mode", "h3_sol_vae_enabled", "h3_save_video_latent", "h3_auto_character_loras", "cinema_audio_polish", "neural_foley", "output_fps"):
            assert ui_k in sv_src, f"SettingsView/settings 子组件缺少 {ui_k}"
        sb_files = [ROOT / "web" / "src" / "components" / "StoryboardStudio.tsx"] + sorted(
            (ROOT / "web" / "src" / "components" / "studio").glob("*.tsx")
        )
        sb_src = "\n".join(p.read_text(encoding="utf-8") for p in sb_files if p.is_file())
        assert "EYELINE_OPTIONS" in sb_src and "shot.eyeline" in sb_src
        qc_src = (ROOT / "web" / "src" / "components" / "studio" / "EpisodeQcPanel.tsx").read_text(encoding="utf-8")
        assert "sh.gnm_face" in qc_src and "lip_sync_score" in qc_src
    print("[PASS] 10) v4.7 演播台全栈拉齐 + 多角色 LoRA 自动探测防未同步误挂 + 整场逐角色声纹门禁 + 同场景自动温和匀色 + 前端UI全通")


if __name__ == "__main__":
    test_multishot_prompt_and_normalize()
    test_scene_judge_and_reroll()
    test_ref2va_graph_multi_audio_scene_ref()
    test_v400_motion_ref_15s_hybrid_turbo_and_selective_refine()
    test_v410_tail_guide_latent_upscale_controlnet_context_windows_and_lora_trainer()
    test_v420_kodak2383_halation_24fps_audio_adr_multi_angle_and_studio_parity()
    test_v430_spectrum_zero_loss_latent_clearvoice_and_mmaudio_foley()
    test_v440_motion_qc_luma_grain_shutter_solattn_tara_acestep15_and_novasr()
    test_v460_latent_refine_lip_weight_early_stop_cast_lora_and_lufs()
    test_v470_studio_full_parity_scene_voice_timbre_color_match_and_auto_lora()
    print("=== ALL v4.7 FULL-STACK PARITY CINEMA PIPELINE TESTS PASSED ===")
