#!/usr/bin/env python3
"""v5.11.4 第二轮深度去负优化回归测试：
1) 1080P 超分默认 upscale_matte_blend=False 时直接无损保留 SeedVR2 输出，绝不混回 768P 糊高光或叠加人造噪点；
2) 首帧图 756x1344 自动等比居中裁切至精确 768x1344，消灭 H3 顶部细黑边；
3) 无脸道具微距镜（no_face=True）正确遵守 reaction_cut / reaction_duration 精裁，且最短允许落至 90 帧（3.75s）；
4) finalize() 默认启用 2-pass linear=true 线性响度校准，杜绝单遍动态 AGC 抽吸底噪；
5) assemble.py / video.py / make_film.py / lorebook.py / engines.py 全部对齐纯净原生直出默认，未知模式安全返回 None。
"""
from __future__ import annotations

import inspect
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_normalize_first_frame_image_exact_canvas() -> None:
    import cv2
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        src = d / "shot_03_ff.jpg"
        subprocess.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "color=c=0x788ca0:s=756x1344:d=0.1",
            "-frames:v", "1", "-q:v", "2", str(src),
        ], check=True)
        dst = d / "aligned.jpg"
        out = vid.normalize_first_frame_image(ff, src, dst, 768, 1344, ffprobe=fp)
        assert out == dst.resolve() and dst.is_file()
        assert vid.probe_resolution(dst, ff, fp) == (768, 1344)
        im = cv2.imread(str(dst))
        assert im is not None and (im.shape[1], im.shape[0]) == (768, 1344), im.shape if im is not None else None
        # 尺寸已一致时零拷贝直接返回原图
        same = vid.normalize_first_frame_image(ff, dst, d / "again.jpg", 768, 1344, ffprobe=fp)
        assert same == dst.resolve() and not (d / "again.jpg").exists()


def test_silent_no_face_insert_90f_grid_and_reaction_hold() -> None:
    from filmkit import production as prod

    silent_insert = prod.normalize_scene_shot({
        "idx": 9, "length": 90, "refs": [], "no_face": True,
        "reaction_cut": True, "reaction_duration": 2.9,
        "beats": [{"at": 0.0, "scale": "extreme_closeup", "no_face": True, "action": "UV light on roller"}],
    })
    assert silent_insert["length"] == 90, silent_insert
    assert silent_insert["duration"] == 3.75, silent_insert

    spoken_shot = prod.normalize_scene_shot({
        "idx": 1, "length": 90, "refs": ["shen"],
        "beats": [{"at": 0.0, "scale": "closeup", "speaker": "shen", "line": "请看这里"}],
    })
    # 有声戏仍维持 124 帧底线保护台词完整性
    assert spoken_shot["length"] == 124, spoken_shot


def test_production_upscale_skips_matte_blend_by_default() -> None:
    from filmkit import production as prod

    sig = inspect.signature(prod.upscale)
    assert "upscale_matte_blend" in sig.parameters
    src_code = inspect.getsource(prod.upscale)
    assert "if not do_matte:" in src_code
    assert "direct_upscale" in src_code
    assert prod.FilmSpec.__dataclass_fields__["upscale_matte_blend"].default is False


def test_finalize_two_pass_linear_loudnorm_real_ffmpeg() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v_in = d / "clip.mp4"
        a_in = d / "tone.wav"
        subprocess.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=320x180:d=1.5:r=24",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v_in),
        ], check=True)
        subprocess.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.5",
            "-af", "volume=-22dB", "-ar", "48000", "-ac", "2", str(a_in),
        ], check=True)

        captured_args: list[list[str]] = []
        orig_enc = vid.run_h264_encode

        def _spy_enc(ffmpeg_bin, base_args, *a, **kw):
            captured_args.append(list(base_args))
            return orig_enc(ffmpeg_bin, base_args, *a, **kw)

        with patch.object(vid, "run_h264_encode", side_effect=_spy_enc):
            out = vid.finalize(
                ff, d, v_in.name, "final.mp4",
                native_audio=a_in.name, total=1.5, crf=23, preset="ultrafast",
                loudnorm=True, target_lufs=-15.0,
            )
        assert out.is_file() and out.stat().st_size > 2048
        fc_idx = captured_args[0].index("-filter_complex")
        fc_str = captured_args[0][fc_idx + 1]
        assert "linear=true" in fc_str and "measured_I=" in fc_str, fc_str


def test_clean_native_defaults_across_all_entrypoints() -> None:
    import make_film
    from filmkit import video as vid
    from filmkit.pipeline import assemble
    from filmkit.serve import engines

    assert inspect.signature(vid.finalize).parameters["film_finish"].default is False
    assert vid.build_film_mastering_filter("unknown_nonexistent_mode") is None
    assert vid.build_film_mastering_filter("cinematic") is not None
    assert 'cfg.get("film_finish", False)' in inspect.getsource(assemble.assemble)
    assert make_film.DEFAULTS["film_finish"] == "none"
    assert make_film.DEFAULTS["natural_audio_glue"] is False
    assert make_film.DEFAULTS["color_correction"] == "wavelet"
    assert "organic grain" not in engines.PROJECT_PRESETS["cinematic_documentary"]["style"].lower()
    for k, v in engines.PROJECT_PRESETS.items():
        if "default_mastering" in v:
            assert v["default_mastering"] == "none", f"{k}: {v['default_mastering']}"


def test_first_frame_only_preserves_lighting_and_vocal_prep_removed() -> None:
    from filmkit import cinematography as cine

    # 首帧直驱镜头不再硬注 "key light from camera-left" 与首帧布光打架
    p_ff = cine.build_multishot_scene_prompt({
        "idx": 5, "length": 141, "refs": ["lin"], "cast_names": {"lin": "Lin"},
        "location": "bright art gallery with skylight", "lighting": "bright overhead museum lighting",
        "_first_frame_only": True,
        "beats": [{"at": 0.0, "scale": "medium", "speaker": "lin", "line": "画心有问题。"}],
    })
    assert "preserve the exact lighting direction" in p_ff.lower(), p_ff
    assert "from camera-left" not in p_ff.lower(), p_ff

    p_single_ff = cine.build_cinema_h3_prompt({
        "idx": 2, "first_frame": "shot_02_ff.jpg", "location": "modern office", "lighting": "bright",
        "action": "Lin looks down at the painting.", "line": "请看这里。",
    })
    assert "preserve the exact lighting direction" in p_single_ff.lower(), p_single_ff
    assert "from camera-left" not in p_single_ff.lower(), p_single_ff

    # 所有情绪档位均不再强塞起嘴前喘气/叹气抢占 5.8s 短镜时间
    for tone in ("furious", "panicked", "whisper", "mocking", "cold", "commanding", "natural"):
        prep, style, _ = cine._compile_expressive_vocal_direction(tone, "warm natural Mandarin voice")
        assert prep == "", (tone, prep)
        assert "explosive pitch spikes" not in style.lower() and "stretched irony" not in style.lower()


def test_qc_strip_zero_phantom_black_bars_on_4_to_7_clip() -> None:
    import cv2
    from filmkit import video as vid
    from filmkit.pipeline import vlm_qc

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        ff_img = d / "ff.jpg"
        subprocess.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "color=c=0xb4afaa:s=756x1344:d=0.1",
            "-frames:v", "1", "-q:v", "2", str(ff_img),
        ], check=True)
        clip = d / "clip.mp4"
        subprocess.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xb4afa8:s=768x1344:d=1.2:r=24",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(clip),
        ], check=True)
        strip = d / "strip.jpg"
        vlm_qc.build_qc_strip(clip, strip, first_frame_path=ff_img, ffmpeg=ff)
        arr = cv2.imread(str(strip))
        assert arr is not None, "未能读取 QC strip 图片"
        # 4:7 源视频按真实比例落到 320x560，顶行与底行必须是浅灰实像素而非 4px 假黑边
        assert vid.probe_resolution(strip, ff, fp)[1] == 560
        assert arr.shape[0] == 560, arr.shape
        assert float(arr[:4, :, :].mean()) > 120.0, f"顶部出现假黑边: {arr[:4, :, :].mean()}"
        assert float(arr[-4:, :, :].mean()) > 120.0, f"底部出现假黑边: {arr[-4:, :, :].mean()}"


def test_motion_qc_calm_tripod_not_stiff_and_dynamics_bonus_capped() -> None:
    from filmkit import production as prod, video as vid
    from filmkit.pipeline import motion_qc, vlm_qc

    # 1) 稳健三脚架画面（仅人物微动、其余静态）绝不被误杀为 stiff_flag=True
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        tripod = d / "tripod.mp4"
        # 在浅灰静态背景中间用 overlay 驱动一个温和微动的人物纹理块，模拟三脚架中全景对话镜（仅中心人物动、背景静止）
        subprocess.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0xc8c8c8:s=256x448:d=1.5:r=24",
            "-f", "lavfi", "-i", "testsrc2=size=64x96:rate=24:duration=1.5",
            "-filter_complex", "[0:v][1:v]overlay=x='96+8*sin(2*PI*t)':y=130[v]",
            "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(tripod),
        ], check=True)
        res = motion_qc.evaluate_clip_dynamics(tripod, ffmpeg=ff, has_speech=False, use_gnm=False)
        assert not res["skipped"] and res["stiff_flag"] is False, res
        assert res["face_flow_px"] > res["mean_flow_px"], res

    # 2) 复现裱画局 Ep05 s09：稳健构图 fast1 (VLM=6.2, dyn=0.61) 必须赢过乱推镜 fast0 (VLM=5.6, dyn=0.90)
    b_wild = prod._dynamics_rank_bonus({"skipped": False, "dynamics_score": 0.90, "stiff_flag": False})
    b_calm = prod._dynamics_rank_bonus({"skipped": False, "dynamics_score": 0.75, "stiff_flag": False})
    assert b_wild == b_calm, (b_wild, b_calm)

    fast0_wild = {
        "tag": "fast0", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": True, "primary_mean": 0.72},
        "vlm": {"overall_score": 5.6, "scores": {"performance": 5.5, "framing": 5.5}},
        "dynamics": {"skipped": False, "dynamics_score": 0.85, "stiff_flag": False},
    }
    fast1_steady = {
        "tag": "fast1", "asr_ok": True, "vlm_ok": True,
        "judge": {"passed": True, "primary_mean": 0.72},
        "vlm": {"overall_score": 6.2, "scores": {"performance": 6.4, "framing": 6.5}},
        "dynamics": {"skipped": False, "dynamics_score": 0.68, "stiff_flag": False},
    }
    assert prod.pick_best([fast0_wild, fast1_steady])["tag"] == "fast1"

    # review_candidate 同样封顶高动态分正向加权
    dec_wild = vlm_qc.review_candidate({"overall_score": 7.0, "passed": True}, {"skipped": True, "passed": True}, {"skipped": False, "dynamics_score": 0.95})
    dec_calm = vlm_qc.review_candidate({"overall_score": 7.0, "passed": True}, {"skipped": True, "passed": True}, {"skipped": False, "dynamics_score": 0.75})
    assert dec_wild.score == dec_calm.score, (dec_wild, dec_calm)


if __name__ == "__main__":
    test_normalize_first_frame_image_exact_canvas()
    test_silent_no_face_insert_90f_grid_and_reaction_hold()
    test_production_upscale_skips_matte_blend_by_default()
    test_finalize_two_pass_linear_loudnorm_real_ffmpeg()
    test_clean_native_defaults_across_all_entrypoints()
    test_first_frame_only_preserves_lighting_and_vocal_prep_removed()
    test_qc_strip_zero_phantom_black_bars_on_4_to_7_clip()
    test_motion_qc_calm_tripod_not_stiff_and_dynamics_bonus_capped()
    print("[PASS] all v5.11.4 round-2 negative-optimization cleanup tests passed!")
