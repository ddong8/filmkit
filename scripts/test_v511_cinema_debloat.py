#!/usr/bin/env python3
"""v5.11.0 负优化全面瘦身回正回归测试。

验证全部 12 项核心回正不变量：
1) 自然 180 度影视视线（不强迫全员 0 度盯镜头，不篡改侧拍动作）；
2) 单拍 beats 镜正常解析 cinema first_frame，且宽景/双人/过肩首帧镜不塞冲突的大脸裁切图；
3) 3/4 侧脸与过肩反打 ArcFace 门禁自适应放宽至 0.48，不暗中偏袒死盯镜头正脸；
4) VLM 默认及格线校准至 6.3（仍硬拦截乱码与必达动作缺失）；
5) AUTO_IMPACT_SFX / AUDIO_VACUUM / ACOUSTIC_SPACE_MATCH 默认关闭，ending_style 默认平滑 fade；
6) sfx.py 的 glass_shatter 不再误匹配 'shattering behind his glasses'（眼镜）；
7) 竖屏字幕 MarginV 落入底部 14% 安全区且描边为 4px，不压胸口浅色衣服；
8) _COMPLEX_ACTION_RE 不再把 'establishing shot' 误匹配成 'stab'；
9) 单镜聚焦节奏保持 5.2~8.0 秒黄金窗口，演播台 engines.py 与 writers_room.py 同步清理旧锁机位模板。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import production as prod
from filmkit import sfx as sfx_mod
from filmkit import video as vid
from filmkit.pipeline import direction, vlm_qc
from filmkit.serve import engines


def test_first_frame_resolution_and_side_angle_arcface_floor() -> None:
    kf = ROOT / "films" / "loop_train_0915_ab4" / "keyframes" / "shot_03_ff.jpg"
    spec = prod.FilmSpec(
        slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "",
        auto_first_frame=True,
    )
    # 1) 单拍 beats 镜支持显式 first_frame（不再被 beats 一刀切拦截）
    if kf.is_file():
        s_explicit = {"idx": 1, "first_frame": str(kf), "beats": [{"at": 0.0, "scale": "ots"}]}
        assert prod._resolve_shot_first_frame(spec, s_explicit) == kf
    # 2) 默认关闭合成假音效、突兀抽空、人工回声，默认平滑渐隐收口
    assert spec.auto_impact_sfx is False
    assert spec.audio_vacuum is False
    assert spec.acoustic_space_match is False
    assert spec.ending_style == "fade"

    # 3) 3/4 侧脸与过肩反打 ArcFace 0.509 正常放行，真正换脸（0.35）仍拦截
    shot = {"idx": 4, "min_id": 0.65, "beats": [{"at": 0.0, "scale": "closeup", "eyeline": "off_right"}]}
    side_ok = prod.judge_scene_candidate(
        shot,
        {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.509, "presence": 1.0, "scale": "closeup", "eyeline": "off_right"}]},
        vlm_ok=True, asr_ok=True,
    )
    assert side_ok["passed"] is True, side_ok
    swap_bad = prod.judge_scene_candidate(
        shot,
        {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.35, "presence": 1.0, "scale": "closeup", "eyeline": "off_right"}]},
        vlm_ok=True, asr_ok=True,
    )
    assert swap_bad["passed"] is False, swap_bad


def test_vlm_default_threshold_and_framing_fault_tolerance() -> None:
    assert vlm_qc.DEFAULT_VLM_QC_MIN_SCORE == 6.3
    # 固定机位轻微自然前倾（1.85x）不再误杀；极端失控推近（2.45x）仍拦截
    shot = {"idx": 1, "beats": [{"at": 0.0, "scale": "closeup", "camera": "85mm locked-off tripod"}]}
    assert direction.framing_fault(shot, {"skipped": False, "gnm_face": {"skipped": False, "face_scale_change": 1.85}}) == ""
    assert "人脸占宽变化" in direction.framing_fault(shot, {"skipped": False, "gnm_face": {"skipped": False, "face_scale_change": 2.45}})


def test_glass_shatter_no_eyeglasses_false_positive_and_no_stab_in_establishing() -> None:
    shots = [{
        "idx": 1,
        "emotion": "tension",
        "beats": [{
            "at": 0.0,
            "camera": "28mm wide establishing shot",
            "action": "Every trace of composure shattering behind his glasses as he grips the briefcase.",
            "line": "不能开！",
        }],
    }]
    cues = sfx_mod.infer_beat_impact_sfx_timeline(shots, [0.0], [6.0], ending_style="fade")
    assert all(c["type"] != "glass_shatter" for c in cues), cues
    assert cine.detect_complex_physical_action(shots[0]) == []


def test_vertical_subtitle_margin_and_studio_motion_hints_debloated(tmp_path: Path) -> None:
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    ass_p = tmp_path / "sub.ass"
    vid.write_ass(ass_p, [(0.5, 3.0, "高教授，普通八音盒需要双层橡胶圈吗？")], width=768, height=1344, preset="cinema_sub")
    txt = ass_p.read_text(encoding="utf-8")
    # 1344 * 0.14 = 188，且 outline_w=4
    assert ",1,4,2,2," in txt and ",188,1" in txt, txt
    assert "zero forward push-in" not in engines._H3_MOTION_HINTS["locked_static"].lower()
    assert "no push-in" not in engines.MULTI_CAST_FRAMING_CLAUSE.lower()
    assert "speaker frontal" not in engines._SCALE_PROMPT_MAP["two_shot"].lower()
    assert DEFAULT_SETTINGS["vlm_qc_min_score"] == 6.3
    assert DEFAULT_SETTINGS["audio_jcut_sec"] == 0.0 and DEFAULT_SETTINGS["audio_lcut_sec"] == 0.0
    assert DEFAULT_SETTINGS["room_tone"] == "none" and DEFAULT_SETTINGS["subtitle_karaoke"] is False


def test_first_frame_only_mode_drops_competing_portrait_refs_and_keeps_audio_lock() -> None:
    from filmkit import graphs
    from filmkit.pipeline import film_lut
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    shot = {
        "idx": 1,
        "refs": ["lin", "chen"],
        "cast_names": {"lin": "林知夏", "chen": "陈屿"},
        "voices": {"lin": "crisp female voice", "chen": "calm male voice"},
        "location": "Sunlit CRH cabin",
        "lighting": "golden morning sunlight",
        "_first_frame_only": True,
        "_audio_speakers": ["lin"],
        "beats": [{
            "at": 0.0, "scale": "wide", "eyeline": "each_other",
            "camera": "28mm wide establishing shot",
            "action": "{lin} looks at her watch then turns to {chen}",
            "speaker": "lin", "focus": "lin", "listener": "chen",
            "line": "九点十二分！三分钟后会出事！", "tone": "urgent",
        }],
    }
    p = cine.build_multishot_scene_prompt(shot)
    assert "at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced." in p
    assert "<Picture 2>" not in p
    assert "<Audio 1> is strictly matched for (S1) 林知夏" in p
    assert "林知夏 (S1)" in p and "陈屿" in p
    # 彻底剔除容易触发“粉红大象”画面画字幕的否定词与单拍机械字速教学句
    assert "subtitles" not in p.lower()
    assert "2.0-2.5 chinese characters" not in p.lower()
    # 默认关闭非必要后期二次加工
    spec = prod.FilmSpec(slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "")
    assert spec.room_tone == "none"
    assert spec.scene_color_match is False
    assert spec.cinema_audio_polish is False
    assert DEFAULT_SETTINGS["scene_color_match"] is False
    assert DEFAULT_SETTINGS["cinema_audio_polish"] is False
    assert DEFAULT_SETTINGS["bgm_emotion_curve"] is False
    # fl2va 原生首帧图同时支持 Spectrum 无损加速与原始 Latent 落盘
    g_fl = graphs.h3_graph(
        {"width": 768, "height": 1344, "fps": 24, "steps": 18, "h3_spectrum": True},
        {"diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors", "encoder": "enc", "video_vae": "vvae", "audio_vae": "avae"},
        p, 42, 141, "test_fl", first_frame="ff.jpg", save_video_latent=True,
    )
    assert g_fl["5"]["class_type"] == "MiniMaxH3ImageToVideo"
    assert g_fl["15s"]["class_type"] == "SpectrumApplyMiniMaxH3"
    assert g_fl["19"]["class_type"] == "SaveLatent"
    # luminous_porcelain 默认不叠加糊画面柔焦光晕
    lp_chains = film_lut.build_luminous_porcelain_chains("[0:v]", "[out]")
    assert all("gblur" not in c for c in lp_chains), lp_chains
    # v5.11.2 全部 5 项尾段负优化收口校验
    assert spec.selective_face_refine is False
    # 1) 远景与斜角双人镜不再被正脸 ArcFace 假误杀
    wide_ok = prod.judge_scene_candidate(
        {"idx": 1, "min_id": 0.65, "beats": [{"at": 0.0, "scale": "wide", "eyeline": "each_other"}]},
        {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.252, "presence": 0.0, "scale": "wide", "eyeline": "each_other"}]},
        vlm_ok=True, asr_ok=True,
    )
    assert wide_ok["passed"] is True, wide_ok
    two_ok = prod.judge_scene_candidate(
        {"idx": 2, "min_id": 0.65, "beats": [{"at": 0.0, "scale": "two_shot", "eyeline": "each_other"}]},
        {"per_beat": [{"beat": 1, "key": "chen", "mean": 0.439, "presence": 1.0, "scale": "two_shot", "eyeline": "each_other",
                       "costars": [{"key": "lin", "mean": 0.369, "presence": 0.67, "skipped": False}]}]},
        vlm_ok=True, asr_ok=True,
    )
    assert two_ok["passed"] is True, two_ok
    # 2) video_skin_look_clause 去掉 frontal 强绑正面打光
    assert "frontal" not in cine.video_skin_look_clause("luminous_fair", commercial_native=True).lower()
    assert "frontal" not in cine.video_skin_look_clause("luminous_fair", commercial_native=False).lower()
    # 3) assemble.py 默认值与 production.py / studio_store.py 全面同步
    asm_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
    assert 'cfg.get("scene_color_match", False)' in asm_src
    assert 'cfg.get("cinema_audio_polish", False)' in asm_src
    assert 'cfg.get("bgm_emotion_curve", False)' in asm_src
    assert 'cfg.get("room_tone", "none")' in asm_src
    # 4) engines.py 不再强推正面平光与全员 to_camera 盯镜
    eng_src = (ROOT / "filmkit" / "serve" / "engines.py").read_text(encoding="utf-8")
    assert "frontal beauty key light" not in eng_src.lower()
    assert "direct frontal eye-line clarity" not in eng_src.lower()
    assert 'default to `eyeline: "to_camera"`' not in eng_src.lower()
    assert "animated eyebrows" not in engines.NATURAL_ACTING_CLAUSE.lower()


def test_v5113_remaining_negative_optimizations_eliminated() -> None:
    """v5.11.3 全部 6 项漏网负优化回归验证。"""
    from filmkit.serve.studio_store import DEFAULT_SETTINGS, H3_SPEED_TIERS, resolve_h3_speed_tier

    # 1) 演播台快封导出与 assemble.py 不再在 room_tone="none" 时偷偷灌粉红底噪或 J/L-Cut 抢话
    qcs_src = (ROOT / "filmkit" / "serve" / "routes_qc_storage.py").read_text(encoding="utf-8")
    assert "room_tone=not will_build_rt" not in qcs_src
    assert 'st.get("room_tone") or "none"' in qcs_src
    assert 'st.get("audio_jcut_sec", 0.0)' in qcs_src and 'st.get("audio_lcut_sec", 0.0)' in qcs_src
    asm_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
    assert "explicit_room_tone_off" in asm_src
    assert 'cfg.get("transition") or "cut"' in asm_src

    # 2) _candidate_rank_key 不再因 0.495 vs 0.534 的 0.005 门槛悬崖错选炫光差片（还原 Ep05 s12 真实场景）
    clean_fast0 = {
        "tag": "fast0", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.4954, "beat_mean": 0.4954},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.4954, "scale": "closeup", "skipped": False}]},
        "vlm": {"overall_score": 6.20, "scores": {"framing": 6.5, "style": 6.5, "performance": 6.2}},
        "asr": {"passed": True},
        "dynamics": {"skipped": False, "dynamics_score": 0.78},
    }
    flared_fast1 = {
        "tag": "fast1", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.5345, "beat_mean": 0.5345},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.5345, "scale": "closeup", "skipped": False}]},
        "vlm": {"overall_score": 5.46, "scores": {"framing": 5.0, "style": 4.8, "performance": 5.2}},
        "asr": {"passed": True},
        "dynamics": {"skipped": False, "dynamics_score": 0.78},
    }
    assert prod._candidate_rank_key(clean_fast0) > prod._candidate_rank_key(flared_fast1)
    # 真正换脸（0.28）仍被硬门槛挡在下面
    face_swap = {
        **clean_fast0,
        "judge": {"passed": False, "primary_mean": 0.28, "beat_mean": 0.28},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.28, "scale": "closeup", "skipped": False}]},
        "vlm": {"overall_score": 7.5, "scores": {"framing": 8.0, "style": 8.0, "performance": 8.0}},
    }
    assert prod._candidate_rank_key(clean_fast0) > prod._candidate_rank_key(face_swap)

    # 3) 单拍重抽锁连续单机位防跳切，多拍整场保留计划切镜
    rr_single = prod.build_scene_reroll_prompt("desc\noverall_soundscape: wind", "jump cut", single_beat=True)
    rr_multi = prod.build_scene_reroll_prompt("desc\noverall_soundscape: wind", "jump cut", single_beat=False)
    assert "ONE unbroken continuous camera take" in rr_single
    assert "ONE unbroken continuous camera take" not in rr_multi

    # 4) 单拍首帧远景/双人镜自带防跳切连续单镜提示
    wide_shot = {
        "idx": 1, "refs": ["lin", "chen"], "cast_names": {"lin": "林知夏", "chen": "陈屿"},
        "location": "Sunlit cabin", "_first_frame_only": True,
        "beats": [{"at": 0.0, "scale": "wide", "eyeline": "each_other", "camera": "28mm wide shot", "action": "smile", "speaker": "lin", "line": "好了"}],
    }
    assert "without mid-shot jump cuts" in cine.build_multishot_scene_prompt(wide_shot)

    # 5) 全局默认净身：无强制胶片滤镜/二次哑光压制/默认淡入淡出/默认 TeaCache
    spec = prod.FilmSpec(slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "")
    assert spec.film_finish == "none"
    assert DEFAULT_SETTINGS["film_mastering"] == "none"
    assert DEFAULT_SETTINGS["upscale_matte_blend"] is False
    assert DEFAULT_SETTINGS["default_transition"] == "cut"
    assert DEFAULT_SETTINGS["h3_steps"] == 24
    assert DEFAULT_SETTINGS["h3_pure_native"] is True
    assert DEFAULT_SETTINGS["h3_turbo_draft_takes"] == 0
    for tier in ("quality", "balanced", "fast"):
        assert H3_SPEED_TIERS[tier]["teacache"] is False
    assert resolve_h3_speed_tier({"h3_speed_tier": "balanced"}) == (18, False, 0.08)


if __name__ == "__main__":
    test_first_frame_resolution_and_side_angle_arcface_floor()
    test_vlm_default_threshold_and_framing_fault_tolerance()
    test_glass_shatter_no_eyeglasses_false_positive_and_no_stab_in_establishing()
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        test_vertical_subtitle_margin_and_studio_motion_hints_debloated(Path(td))
    test_first_frame_only_mode_drops_competing_portrait_refs_and_keeps_audio_lock()
    test_v5113_remaining_negative_optimizations_eliminated()
    print("[ALL PASS] v5.11.3 全部负优化瘦身回正回归通过")
