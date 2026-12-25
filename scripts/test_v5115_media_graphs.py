#!/usr/bin/env python3
"""v5.11.5 媒体管线与 ComfyUI 图拓扑深度去负优化回归测试（零 Pillow 依赖，真实 FFmpeg 实证）。"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ffprobe_stream(ffprobe: str, path: Path, select: str = "v:0") -> dict:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error", "-select_streams", select,
            "-show_entries", "stream=width,height,codec_name,pix_fmt,color_space,color_primaries,color_transfer,nb_frames,r_frame_rate,avg_frame_rate",
            "-of", "json", str(path),
        ],
        text=True,
    )
    streams = (json.loads(out or "{}") or {}).get("streams") or []
    return streams[0] if streams else {}


def _count_frames(ffprobe: str, path: Path) -> int:
    out = subprocess.check_output(
        [
            ffprobe, "-v", "error", "-count_frames", "-select_streams", "v:0",
            "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path),
        ],
        text=True,
    ).strip()
    return int(out)


def test_1_no_pil_in_round2_and_ffmpeg_fallback_align() -> None:
    from filmkit import video as vid

    r2_src = (ROOT / "scripts" / "test_v5114_debloat_round2.py").read_text(encoding="utf-8")
    assert "from PIL" not in r2_src and "import PIL" not in r2_src

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        src = d / "ff_756.jpg"
        dst = d / "ff_768.jpg"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "color=c=0x8899aa:s=756x1344:d=0.1",
            "-frames:v", "1", "-q:v", "2", str(src),
        ])
        with mock.patch.dict(sys.modules, {"PIL": None, "PIL.Image": None}):
            out = vid.normalize_first_frame_image(ff, src, dst, 768, 1344, ffprobe=fp)
        assert out == dst.resolve() and dst.is_file()
        assert vid.probe_resolution(dst, ff, fp) == (768, 1344)


def test_2_and_3_hw_encoder_args_software_default_and_bt709_metadata() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)

    # NVENC 必须带 -b:v 0 防 2Mbps 锁死；VideoToolbox 带 high + cabac + 100-crf 高质映射
    nv = vid.h264_encode_args(ff, crf=16, hw_encoder="h264_nvenc")
    assert nv[:12] == ["-c:v", "h264_nvenc", "-rc", "vbr", "-cq", "16", "-b:v", "0", "-preset", "p4", "-pix_fmt", "yuv420p"]
    assert "-colorspace" in nv and "bt709" in nv and "-color_primaries" in nv and "-color_trc" in nv

    vt = vid.h264_encode_args(ff, crf=18, hw_encoder="h264_videotoolbox")
    assert "-profile:v" in vt and vt[vt.index("-profile:v") + 1] == "high"
    assert "-coder" in vt and vt[vt.index("-coder") + 1] == "cabac"
    assert vt[vt.index("-q:v") + 1] == "82"
    assert vid.h264_encode_args(ff, crf=40, hw_encoder="h264_videotoolbox")[vt.index("-q:v") + 1] == "68"
    assert vid.h264_encode_args(ff, crf=2, hw_encoder="h264_videotoolbox")[vt.index("-q:v") + 1] == "92"

    # 未显式设 FILMKIT_HW_ENCODE 时默认走纯净 libx264；残留 auto 对母带仍回落 off
    with mock.patch.dict(os.environ, {}, clear=False):
        os.environ.pop("FILMKIT_HW_ENCODE", None)
        assert vid.detect_hw_h264_encoder(ff) is None
        assert vid._resolve_master_hw_mode() == "off"
    with mock.patch.dict(os.environ, {"FILMKIT_HW_ENCODE": "auto"}):
        assert vid._resolve_master_hw_mode() == "off"
    for explicit in ("on", "videotoolbox", "nvenc", "force"):
        with mock.patch.dict(os.environ, {"FILMKIT_HW_ENCODE": explicit}):
            assert vid._resolve_master_hw_mode() == explicit

    # BT.709 注入不重复，且真实编码 MP4 含完整 bt709 元数据
    captured: list[list[str]] = []
    orig_run = vid.run

    def _spy_run(cmd, **kw):
        captured.append(list(cmd))
        return orig_run(cmd, **kw)

    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        out_mp4 = d / "bt709.mp4"
        with mock.patch.dict(os.environ, {"FILMKIT_HW_ENCODE": "off"}), mock.patch.object(vid, "run", side_effect=_spy_run):
            vid.run_h264_encode(
                ff,
                [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x446688:s=160x160:d=0.4:r=24", "-colorspace", "bt709"],
                ["-movflags", "+faststart", str(out_mp4)],
                crf=20, preset="ultrafast",
            )
        assert captured and captured[0].count("-colorspace") == 1
        assert captured[0].count("-color_primaries") == 1 and captured[0].count("-color_trc") == 1
        assert "libx264" in captured[0]
        st = _ffprobe_stream(fp, out_mp4)
        assert st["color_space"] == "bt709" and st["color_primaries"] == "bt709" and st["color_transfer"] == "bt709", st


def test_4_normalize_clip_fast_path_lanczos_and_audio_copy() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        src = d / "same.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=24:duration=0.6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=0.6:sample_rate=48000",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-shortest", str(src),
        ])

        # 1) 同规格零重编码直拷 fast-path：绝不调用 ffmpeg
        dst_same = d / "same_out.mp4"
        with mock.patch.object(vid, "run", side_effect=AssertionError("同规格直拷不应触发 ffmpeg 重编码")):
            vid.normalize_clip(ff, src, dst_same, 320, 568, 24)
        assert dst_same.read_bytes() == src.read_bytes()

        # 2) 异分辨率缩放：强制 :flags=lanczos + BT.709 + 优先 -c:a copy + 默认软件 libx264
        dst_scaled = d / "scaled.mp4"
        seen_cmds: list[list[str]] = []
        orig_run = vid.run

        def _spy(cmd, **kw):
            seen_cmds.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.dict(os.environ, {"FILMKIT_HW_ENCODE": "auto"}), mock.patch.object(vid, "run", side_effect=_spy):
            vid.normalize_clip(ff, src, dst_scaled, 360, 640, 24, preset="ultrafast")
        assert len(seen_cmds) == 1
        cmd = seen_cmds[0]
        vf_val = cmd[cmd.index("-vf") + 1]
        assert ":flags=lanczos" in vf_val, vf_val
        assert "libx264" in cmd and "h264_videotoolbox" not in cmd
        assert "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "copy"
        assert "-colorspace" in cmd and "bt709" in cmd
        st = _ffprobe_stream(fp, dst_scaled)
        assert (st["width"], st["height"]) == (360, 640) and st["color_space"] == "bt709"

        # 3) 源音频为不支持 mp4 stream-copy 的封装异常时自动回退 aac 256k
        dst_fb = d / "fallback.mp4"
        fb_cmds: list[list[str]] = []

        def _fail_copy_then_ok(cmd, **kw):
            fb_cmds.append(list(cmd))
            if "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "copy":
                raise vid.FFmpegError("simulated muxer reject")
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_fail_copy_then_ok):
            vid.normalize_clip(ff, src, dst_fb, 360, 640, 24, preset="ultrafast")
        assert len(fb_cmds) == 2
        assert fb_cmds[1][fb_cmds[1].index("-c:a") + 1] == "aac"
        assert fb_cmds[1][fb_cmds[1].index("-b:a") + 1] == "256k"


def test_5_concat_audio_lip_sync_lufs_guard_short_fade_and_no_ghost_echo() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 构造：镜 1 有声对白 (-25 LUFS)，镜 2 无词反应镜微弱环境音 (-24 LUFS, lip_sync=False)，镜 3 纯安静底噪 (-34 LUFS, 无 lip_sync 标记)
        def _mk(name: str, vol_db: float):
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x333333:s=160x160:r=24:d=1.2",
                "-f", "lavfi", "-i", "sine=frequency=600:sample_rate=48000:duration=1.2",
                "-af", f"volume={vol_db:+.1f}dB",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", str(d / name),
            ])

        _mk("speech_low.mp4", -8.0)    # 显式标记有声对白 -> 温和提亮 <= +5.5dB
        _mk("nospeech_amb.mp4", -6.0)  # lip_sync=False -> 跳过响度拉齐
        _mk("very_quiet.mp4", -18.0)   # ~-42 LUFS (< -38.0) -> 即使有声标记也不暴力提噪

        amb_before = vid.probe_mean_volume_db(ff, d / "nospeech_amb.mp4")
        vq_before = vid.probe_mean_volume_db(ff, d / "very_quiet.mp4")
        sp_before = vid.probe_mean_volume_db(ff, d / "speech_low.mp4")
        assert amb_before is not None and vq_before is not None and sp_before is not None

        seen_cmds: list[list[str]] = []
        orig_run = vid.run

        def _spy(cmd, **kw):
            seen_cmds.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_spy):
            out_wav = vid.concat_audio(
                ff, d,
                ["speech_low.mp4", "nospeech_amb.mp4", "very_quiet.mp4"],
                [1.2, 1.2, 1.2],
                "_cat.wav", fp,
                normalize_shots=True,
                shot_target_lufs=-16.0,
                lip_sync_flags=[True, False, True],
                jcut_sec=0.25,
                lcut_sec=0.30,
            )
        assert out_wav == "_cat.wav" and (d / "_cat.wav").is_file()

        # 校验淡入淡出已收紧为 0.008 / 0.010，且绝无低通复播台词的鬼影回声
        all_joined = "\n".join(" ".join(map(str, c)) for c in seen_cmds)
        assert "afade=t=in:st=0:d=0.008" in all_joined and ":d=0.010" in all_joined
        assert "afade=t=in:st=0:d=0.030" not in all_joined
        assert "lowpass=f=3800" not in all_joined and "lowpass=f=4200" not in all_joined

        # 校验：有声镜被温和提升不超过 +5.5dB；无词镜 (False) 与 <-28 LUFS 底噪镜原样保持不动
        sp_after = vid.probe_mean_volume_db(ff, d / "_a00.wav")
        amb_after = vid.probe_mean_volume_db(ff, d / "_a01.wav")
        vq_after = vid.probe_mean_volume_db(ff, d / "_a02.wav")
        assert sp_after is not None and 3.0 < (sp_after - sp_before) <= 6.2, (sp_before, sp_after)
        assert amb_after is not None and abs(amb_after - amb_before) < 1.2, (amb_before, amb_after)
        assert vq_after is not None and abs(vq_after - vq_before) < 1.2, (vq_before, vq_after)


def test_6_finalize_tail_click_fade_duck_threshold_and_acrossfade_bgm_loop() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        v_in = d / "clip.mp4"
        a_in = d / "native.wav"
        short_bgm = d / "bgm2s.wav"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x223344:s=160x288:d=5.0:r=24",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(v_in),
        ])
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=500:duration=5.0:sample_rate=48000",
            "-af", "volume=-16dB", "-c:a", "pcm_s16le", "-ac", "2", str(a_in),
        ])
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=2.0:sample_rate=48000",
            "-af", "volume=-14dB", "-c:a", "pcm_s16le", "-ac", "2", str(short_bgm),
        ])

        captured: list[list[str]] = []
        orig_enc = vid.run_h264_encode

        def _spy_enc(ffmpeg_bin, prefix, suffix, **kw):
            captured.append(list(prefix))
            return orig_enc(ffmpeg_bin, prefix, suffix, **kw)

        with mock.patch.object(vid, "run_h264_encode", side_effect=_spy_enc):
            out = vid.finalize(
                ff, d, v_in.name, "final.mp4",
                native_audio=a_in.name, bgm=short_bgm.name,
                total=5.0, video_fade_out=0.0, fade_out=0.5,
                crf=23, preset="ultrafast", loudnorm=False,
            )
        assert out.is_file() and vid.mp4_valid(out, ff, fp)
        assert captured
        prefix = captured[0]
        # 短 BGM 走 acrossfade 平滑循环轨，不再使用 -stream_loop -1
        assert "-stream_loop" not in prefix, prefix
        fc = prefix[prefix.index("-filter_complex") + 1]
        assert "afade=t=out:st=4.960:d=0.04" in fc, fc
        assert "sidechaincompress=threshold=0.08:" in fc, fc
        # 临时循环轨必须自动清理
        assert not list(d.glob("._bgm_loop_*.wav"))
        # 成片元数据含 BT.709
        st = _ffprobe_stream(fp, out)
        assert st["color_space"] == "bt709"


def test_7_dialogue_default_dry_wav_and_color_anchor_luma_mask() -> None:
    from filmkit import video as vid

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        line = d / "line.wav"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi",
            "-i", "sine=frequency=480:sample_rate=48000:duration=0.8",
            "-c:a", "pcm_s16le", str(line),
        ])

        # 7a) make_dialogue_track 默认 space="none" 无 aecho，且 .wav 输出 pcm_s16le
        seen_dlg: list[list[str]] = []
        orig_run = vid.run

        def _spy_dlg(cmd, **kw):
            seen_dlg.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_spy_dlg):
            out_wav = vid.make_dialogue_track(ff, d, [(0.0, "line.wav")], "_dlg.wav", total=1.0)
        assert out_wav == "_dlg.wav"
        fc_dlg = seen_dlg[0][seen_dlg[0].index("-filter_complex") + 1]
        assert "aecho=" not in fc_dlg, fc_dlg
        st_a = _ffprobe_stream(fp, d / "_dlg.wav", select="a:0")
        assert st_a["codec_name"] == "pcm_s16le", st_a

        # 7b) match_scene_color_anchor：纯黑 (Y=16) 和纯白 (Y=235) 严禁 U/V 色偏与抬灰
        ref_warm = d / "ref_warm.mp4"
        blk = d / "pure_black.mp4"
        wht = d / "pure_white.mp4"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xaa7040:s=160x160:d=1.2:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(ref_warm)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x160:d=1.2:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(blk)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=160x160:d=1.2:r=24", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(wht)])

        blk_out, app_b = vid.match_scene_color_anchor(ff, ref_warm, blk, d / "blk_cm.mp4", ffprobe=fp, strength=0.8, preset="ultrafast")
        wht_out, app_w = vid.match_scene_color_anchor(ff, ref_warm, wht, d / "wht_cm.mp4", ffprobe=fp, strength=0.8, preset="ultrafast")
        assert app_b and app_w
        sb = vid.probe_clip_yuv_stats(ff, blk_out)
        sw = vid.probe_clip_yuv_stats(ff, wht_out)
        assert sb is not None and abs(sb[0] - 16.0) <= 1.0 and abs(sb[1] - 128.0) <= 1.0 and abs(sb[2] - 128.0) <= 1.0, sb
        assert sw is not None and abs(sw[0] - 235.0) <= 1.0 and abs(sw[1] - 128.0) <= 1.0 and abs(sw[2] - 128.0) <= 1.0, sw

        # 7c) harmonize_portrait_to_anchor：锚定纯黑不抬灰，保守限幅，JPEG 输出带 -q:v 2
        anc_jpg = d / "anc.jpg"
        blk_jpg = d / "blk.jpg"
        mid_jpg = d / "mid.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xe0b080:s=256x320:d=0.1", "-frames:v", "1", "-q:v", "2", str(anc_jpg)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x320:d=0.1", "-frames:v", "1", "-q:v", "2", str(blk_jpg)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x506090:s=256x320:d=0.1", "-frames:v", "1", "-q:v", "2", str(mid_jpg)])

        seen_harm: list[list[str]] = []

        def _spy_harm(cmd, **kw):
            seen_harm.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_spy_harm):
            out_mid, app_m = vid.harmonize_portrait_to_anchor(ff, anc_jpg, mid_jpg, d / "mid_h.jpg", strength=0.8)
            out_blk, app_hb = vid.harmonize_portrait_to_anchor(ff, anc_jpg, blk_jpg, d / "blk_h.jpg", strength=0.8)
        assert app_m and app_hb
        assert any("-q:v" in c and c[c.index("-q:v") + 1] == "2" for c in seen_harm)
        sh_blk = vid.probe_portrait_yuv_stats(ff, out_blk)
        assert sh_blk is not None and sh_blk[0] <= 18.0 and abs(sh_blk[1] - 128.0) <= 1.5 and abs(sh_blk[2] - 128.0) <= 1.5, sh_blk
        before_mid = vid.probe_portrait_yuv_stats(ff, mid_jpg)
        after_mid = vid.probe_portrait_yuv_stats(ff, out_mid)
        assert before_mid and after_mid
        assert 0.5 < (after_mid[0] - before_mid[0]) <= 12.0, (before_mid, after_mid)
        assert abs(after_mid[1] - before_mid[1]) <= 6.0 and abs(after_mid[2] - before_mid[2]) <= 6.0


def test_8_graphs_wiring_sigma_shift_spectrum_sol_attn_seedvr2_and_lips_fps() -> None:
    from filmkit import graphs

    models = {
        "diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors",
        "encoder": "enc.safetensors",
        "video_vae": "vvae.safetensors",
        "audio_vae": "avae.safetensors",
        "h3_latent_upscaler": "minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors",
        "upscale": "seedvr2_7b_fp16.safetensors",
        "upscale_vae": "ema_vae.safetensors",
    }

    # 8a) h3_graph: SolAttentionPatch 对齐 + SigmaShift 缺省 12.0/3.0 + Spectrum 接在 SigmaShift 之后且 warmup=2, tail=2
    g_fl = graphs.h3_graph(
        {"width": 768, "height": 1344, "fps": 24, "steps": 20, "shift_video": 12.0,
         "h3_sol_attn": True, "h3_safe_sage_attention": True, "h3_spectrum": True},
        models, "p", 1, 124, "pref",
    )
    assert g_fl["15sol"]["class_type"] == "SolAttentionPatch" and "15b" not in g_fl
    assert g_fl["15"]["inputs"]["shift_video"] == 12.0 and g_fl["15"]["inputs"]["shift_audio"] == 3.0
    assert g_fl["15s"]["inputs"]["model"] == ["15", 0]
    assert g_fl["15s"]["inputs"]["warmup_steps"] == 2 and g_fl["15s"]["inputs"]["tail_actual_steps"] == 2
    assert g_fl["8"]["inputs"]["model"] == ["15s", 0] and g_fl["9"]["inputs"]["model"] == ["15s", 0]

    # 8b) h3_reference_graph: Spectrum 接在 SigmaShift 之后，且 20 步 * 0.4 denoise = 8 eff_steps 时不误挂 Spectrum
    g_ref_full = graphs.h3_reference_graph(
        {"width": 768, "height": 1344, "fps": 24, "steps": 20, "shift_audio": 3.0, "h3_spectrum": True},
        models, "p", 1, 141, ["a.jpg"], "pref_ref",
    )
    assert g_ref_full["16"]["inputs"]["shift_video"] == 12.0 and g_ref_full["16"]["inputs"]["shift_audio"] == 3.0
    assert g_ref_full["16s"]["inputs"]["model"] == ["16", 0]
    assert g_ref_full["16s"]["inputs"]["warmup_steps"] == 2 and g_ref_full["16s"]["inputs"]["tail_actual_steps"] == 2

    g_ref_low = graphs.h3_reference_graph(
        {"width": 768, "height": 1344, "fps": 24, "steps": 20, "shift_video": 12.0, "h3_spectrum": True},
        models, "p", 1, 141, ["a.jpg"], "pref_low",
        init_video_name="draft.mp4", refine_denoise=0.4,
    )
    assert g_ref_low["9"]["inputs"]["steps"] == 8
    assert "16s" not in g_ref_low, "8 步低噪精修绝不能误挂 SpectrumApplyMiniMaxH3"

    # 8c) infinitetalk_lips_graph 不再硬编码 fps=25
    g_lips, _ = graphs.infinitetalk_lips_graph({"width": 480, "height": 832, "length": 81}, "v.mp4", "a.wav", 1, "p", 24)
    assert g_lips["11"]["inputs"]["fps"] == 24.0

    # 8d) seedvr2_graph 默认 chunk_overlap=4, tile_size=768
    g_sr = graphs.seedvr2_graph({"upscale_res": 1080}, models, "in.mp4", "sr_p")
    assert g_sr["8"]["inputs"]["temporal_overlap"] == 4
    assert g_sr["7"]["inputs"]["tile_size"] == 768 and g_sr["12"]["inputs"]["tile_size"] == 768

    # 8e) h3_latent_upscale_graph 无 Turbo LoRA 自动扩展安全多步 sigmas；有 Turbo LoRA 保留 3 步
    g_up_noturbo = graphs.h3_latent_upscale_graph(
        {"fps": 24}, models, "p", 7, "in.mp4", "up0", length=141,
    )
    sig_list = [x.strip() for x in g_up_noturbo["9"]["inputs"]["sigmas"].split(",") if x.strip()]
    assert len(sig_list) >= 8 and sig_list[0] == "0.55" and sig_list[-1] == "0.0000", sig_list
    assert g_up_noturbo["8"]["inputs"]["sampler_name"] == "res_multistep"

    g_up_turbo = graphs.h3_latent_upscale_graph(
        {"fps": 24, "lora": "minimax_h3_turbo_fusion.safetensors"}, models, "p", 7, "in.mp4", "up1", length=141,
    )
    assert g_up_turbo["9"]["inputs"]["sigmas"] == graphs.H3_LATENT_REFINE_SIGMAS


def test_9_upscale_real_fps_split_exact_frames_mux_copy_and_make_film_defaults() -> None:
    import make_film
    from filmkit import video as vid
    from filmkit.pipeline import shots as shots_mod

    assert make_film.DEFAULTS["upscale_segment_frames"] == 160
    assert "vid.normalize_first_frame_image(" in inspect.getsource(make_film.main)

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 生成 30fps 3.0s = 90 帧测试片（含音轨）
        src30 = d / "src30.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=30:duration=3.0",
            "-f", "lavfi", "-i", "sine=frequency=520:duration=3.0:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-shortest", str(src30),
        ])
        orig_frames = _count_frames(fp, src30)
        assert orig_frames == 90, orig_frames

        # split_by_frames 按 40 帧切段 -> 40 + 50 = 90 帧精确无缝、零重复零丢帧、纯软件 libx264 crf=12
        parts_dir = d / "parts"
        parts_dir.mkdir()
        seen_split: list[list[str]] = []
        orig_run = vid.run

        def _spy_split(cmd, **kw):
            seen_split.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.dict(os.environ, {"FILMKIT_HW_ENCODE": "auto"}), mock.patch.object(vid, "run", side_effect=_spy_split):
            parts, total_f = vid.split_by_frames(ff, src30, parts_dir, "s", 40, fps=24)
        assert total_f == 90 and len(parts) == 2
        assert sum(_count_frames(fp, parts_dir / p) for p in parts) == orig_frames
        assert all("libx264" in c and "h264_videotoolbox" not in c and "trim=start_frame=" in " ".join(c) for c in seen_split)

        # mux_audio_from 默认 -c:a copy 零损直拷
        v_only = d / "v_only.mp4"
        vid.run([ff, "-y", "-v", "error", "-i", str(src30), "-an", "-c:v", "copy", str(v_only)])
        mux_cmds: list[list[str]] = []

        def _spy_mux(cmd, **kw):
            mux_cmds.append(list(cmd))
            return orig_run(cmd, **kw)

        with mock.patch.object(vid, "run", side_effect=_spy_mux):
            muxed = vid.mux_audio_from(ff, d, v_only.name, src30, "muxed.mp4")
        assert muxed.is_file() and vid.has_audio(muxed, ff, fp)
        assert mux_cmds[0][mux_cmds[0].index("-c:a") + 1] == "copy"

        # upscale_shot：cfg.fps=24 但源片实际为 30fps（90 帧），seg_frames=60 时按真实 30fps 识别 90>60 触发 2 段切分（60+30）！
        up_dst = d / "up_out.mp4"
        called_once: list[int | None] = []

        def _fake_upscale_once(_client, _cfg, _models, _idx, src_p, dst_p, _ff, seg=None, label_tag=""):
            called_once.append(seg)
            Path(dst_p).write_bytes(Path(src_p).read_bytes())

        with mock.patch.object(shots_mod, "_upscale_once", side_effect=_fake_upscale_once):
            shots_mod.upscale_shot(
                mock.MagicMock(),
                {"title": "t", "fps": 24, "upscale_res": 1080, "upscale_segment_frames": 60},
                {"upscale": "seedvr2_7b_fp16.safetensors"},
                1, src30, up_dst, ffmpeg=ff,
            )
        assert len(called_once) == 2 and up_dst.is_file()

        # trim_clip_video_end：24fps 毫秒下舍入值 5.083 (122/24=5.083333) 必须精确裁出 122 帧（消除 1 帧欠裁异常）
        src24 = d / "src24_6s.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x223344:s=160x288:r=24:d=5.875",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(src24),
        ])
        trimmed_lcut = vid.trim_clip_video_end(ff, src24, d / "lcut_5083.mp4", 5.083, crf=23, preset="ultrafast")
        assert _count_frames(fp, trimmed_lcut) == 122
        actual_lcut = float(vid.probe_duration(trimmed_lcut, ff, fp) or 0.0)
        assert abs(actual_lcut - 5.083) < 0.002, actual_lcut


def test_10_assemble_probes_upscaled_res_and_lossless_wav_intermediates() -> None:
    from filmkit import video as vid
    from filmkit.pipeline import assemble as asm_mod

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        # 模拟：cfg 仍标着 360x640，但实际待拼片源已超分至 540x960（不同宽高）
        seg = d / "shot01_up.mp4"
        bgm = d / "bgm.wav"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=540x960:rate=24:duration=1.6",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.6:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(seg),
        ])
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=8.0:sample_rate=48000",
            "-c:a", "pcm_s16le", "-ac", "2", str(bgm),
        ])

        captured_endcard: dict = {}
        orig_endcard = vid.make_end_card

        def _spy_endcard(*a, **kw):
            captured_endcard.update(kw)
            return orig_endcard(*a, **kw)

        captured_finalize_kw: dict = {}
        orig_finalize = vid.finalize

        def _spy_finalize(*a, **kw):
            captured_finalize_kw.update(kw)
            return orig_finalize(*a, **kw)

        cfg = {
            "title": "up_res_demo",
            "width": 360, "height": 640, "fps": 24,
            "crf": 23, "preset": "ultrafast",
            "audio_mode": "mix",
            "bgm": str(bgm), "bgm_start": 0.5,
            "room_tone": "warm_indoor",
            "subtitle_preset": "cinema_sub",
            "end_card": "第一集 完|真相揭晓|关注追更",
            "end_card_duration": 1.3,
            "shots": [{"dialogue": "测试超分分辨率对齐。", "sfx": "sub_impact"}],
        }
        with mock.patch.object(vid, "make_end_card", side_effect=_spy_endcard), \
             mock.patch.object(vid, "finalize", side_effect=_spy_finalize):
            out = asm_mod.assemble(
                cfg, d, ff, fp, [seg.name], [1.6], [(0.1, 1.4, "测试超分分辨率对齐。")],
            )
        assert out.is_file() and vid.mp4_valid(out, ff, fp)
        # 1) 片尾卡与 ASS PlayRes 必须按实际片源探测宽高 (540x960)，而非 cfg 的 360x640
        assert (captured_endcard["width"], captured_endcard["height"]) == (540, 960), captured_endcard
        ass_txt = (d / "up_res_demo.ass").read_text(encoding="utf-8")
        assert "PlayResX: 540" in ass_txt and "PlayResY: 960" in ass_txt, ass_txt[:400]
        assert vid.probe_resolution(out, ff, fp) == (540, 960)
        # 2) 中间音轨全部为无损 .wav（_bgm_trim.wav / _sfx.wav / _room_tone.wav / _cat_audio.wav）
        assert str(captured_finalize_kw.get("bgm", "")).endswith("_bgm_trim.wav"), captured_finalize_kw
        assert str(captured_finalize_kw.get("sfx_audio", "")).endswith("_sfx.wav"), captured_finalize_kw
        assert str(captured_finalize_kw.get("room_tone_audio", "")).endswith("_room_tone.wav"), captured_finalize_kw
        assert str(captured_finalize_kw.get("native_audio", "")).endswith("_cat_audio.wav"), captured_finalize_kw
        # 校验神经拟音混音中间文件源码同样改用 _cat_audio_nf.wav
        asm_src = (ROOT / "filmkit" / "pipeline" / "assemble.py").read_text(encoding="utf-8")
        assert "_cat_audio_nf.wav" in asm_src and "_cat_audio_nf.m4a" not in asm_src


if __name__ == "__main__":
    test_1_no_pil_in_round2_and_ffmpeg_fallback_align()
    test_2_and_3_hw_encoder_args_software_default_and_bt709_metadata()
    test_4_normalize_clip_fast_path_lanczos_and_audio_copy()
    test_5_concat_audio_lip_sync_lufs_guard_short_fade_and_no_ghost_echo()
    test_6_finalize_tail_click_fade_duck_threshold_and_acrossfade_bgm_loop()
    test_7_dialogue_default_dry_wav_and_color_anchor_luma_mask()
    test_8_graphs_wiring_sigma_shift_spectrum_sol_attn_seedvr2_and_lips_fps()
    test_9_upscale_real_fps_split_exact_frames_mux_copy_and_make_film_defaults()
    test_10_assemble_probes_upscaled_res_and_lossless_wav_intermediates()
    print("[PASS] all v5.11.5 media & graphs negative-optimization cleanup tests passed!")
