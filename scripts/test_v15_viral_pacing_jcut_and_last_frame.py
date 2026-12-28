"""v5.15.0 商业爆款微短剧多场景快节奏、J/L-Cut 声画桥接与整场戏首尾双锚（last_frame）离线回归测试。"""
from __future__ import annotations

import inspect
import math
import struct
import tempfile
import types
import wave
from pathlib import Path

from filmkit import cinematography as cine
from filmkit import graphs
from filmkit import production as prod
from filmkit import video as vid
from filmkit import writers_room as wr
from filmkit.serve import engines as srv_engines
from filmkit.serve.studio_schemas import WritersRoomReq


def _make_tone_mp4(ff: str, out_mp4: Path, *, dur: float, freq: int, amp: float = 0.25) -> None:
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x1a1a1a:s=320x180:r=24:d={dur:.3f}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur:.3f}",
        "-af", f"volume={amp:.3f},aformat=channel_layouts=stereo",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
        "-shortest", str(out_mp4),
    ])


def _wav_window_rms(wav_path: Path, t0: float, t1: float) -> float:
    with wave.open(str(wav_path), "rb") as w:
        sr = w.getframerate()
        ch = w.getnchannels()
        sw = w.getsampwidth()
        assert sw == 2
        i0 = max(0, int(round(t0 * sr)))
        i1 = min(w.getnframes(), int(round(t1 * sr)))
        w.setpos(i0)
        raw = w.readframes(max(0, i1 - i0))
    if not raw:
        return 0.0
    samples = struct.unpack(f"<{len(raw) // 2}h", raw)
    if not samples:
        return 0.0
    mean_sq = sum((s / 32768.0) ** 2 for s in samples) / len(samples)
    return math.sqrt(mean_sq)


def test_audit_viral_pacing_and_scenes_slow_single_vs_commercial_multi_scene() -> None:
    slow_single = [
        {
            "idx": i + 1,
            "scene_id": "single_room",
            "location": "dim timber room",
            "length": 141,
            "duration": 5.88,
            "beats": [{
                "at": 0.0,
                "scale": "wide" if i == 0 else ("closeup" if i % 2 else "ots"),
                "camera_angle": "eye_level" if i % 2 == 0 else "low_angle",
                "eyeline": "off_right" if i % 2 == 0 else "off_left",
                "speaker": "lin" if i % 2 == 0 else "gu",
                "line": f"第{i + 1}句对白测试内容。",
            }],
        }
        for i in range(12)
    ]
    bad = cine.audit_viral_pacing_and_scenes(slow_single)
    assert not bad["passed"], bad
    assert bad["score"] < 40, bad
    bm = bad["metrics"]
    assert bm["distinct_scene_spaces"] == 1
    assert bm["avg_shot_duration_sec"] > 5.0
    assert bm["opening_hook_ok"] is False
    assert bm["jcut_lcut_bridges"] == 0
    assert len(bad["warnings"]) >= 4

    scales = ["extreme_closeup", "closeup", "ots", "two_shot", "medium", "wide"]
    angles = ["low_angle", "eye_level", "high_angle", "over_shoulder"]
    spaces = ["mountain_road", "kiln_yard", "mobile_lab"]
    fast_multi = []
    for i in range(18):
        sp = spaces[i // 6]
        is_hook_or_insert = i in (0, 3, 6, 9, 12, 15)
        sh = {
            "idx": i + 1,
            "scene_id": sp,
            "location": f"{sp} cinematic space",
            "length": 73 if is_hook_or_insert else 90,
            "duration": 3.04 if is_hook_or_insert else 3.75,
            "fast_cut": not is_hook_or_insert,
            "reaction_cut": is_hook_or_insert,
            "reaction_duration": 2.3 if is_hook_or_insert else None,
            "no_face": i in (0, 6, 12),
            "emotion": "shock" if i == 0 else ("tension" if i % 2 else "conflict"),
            "audio_bridge": "jcut" if i in (6, 12) else ("lcut" if i in (2, 8, 14) else ""),
            "last_frame": f"lf_{i + 1:02d}.jpg" if i in (0, 11) else "",
            "beats": [{
                "at": 0.0,
                "scale": scales[i % len(scales)],
                "camera_angle": angles[i % len(angles)],
                "eyeline": "at_prop" if is_hook_or_insert else ("off_right" if i % 2 else "off_left"),
                "speaker": "" if is_hook_or_insert else ("lin" if i % 2 else "gu"),
                "line": "" if is_hook_or_insert else "把账本交出来。",
                "no_face": i in (0, 6, 12),
            }],
        }
        fast_multi.append(sh)

    good = cine.audit_viral_pacing_and_scenes(fast_multi)
    assert good["passed"], good
    assert good["score"] == 100, good
    gm = good["metrics"]
    assert gm["distinct_scene_spaces"] == 3
    assert gm["scene_switches"] == 2
    assert gm["shot_count"] == 18
    assert gm["avg_shot_duration_sec"] <= 3.5
    assert gm["opening_hook_ok"] is True
    assert gm["opening_hook_sec"] == 2.3
    assert gm["jcut_lcut_bridges"] >= 5
    assert gm["last_frame_pins"] == 2

    # 同步确认 audit_storyboard_diversity 向下兼容且新增了多场景与均镜指标
    div = cine.audit_storyboard_diversity(fast_multi)
    assert div["metrics"]["distinct_scene_spaces"] == 3
    assert div["metrics"]["avg_shot_duration_sec"] <= 3.5


def test_normalize_scene_shot_fast_grids_and_backward_compat() -> None:
    # 73f (k=4, 3.04s) 无脸/反应短插镜直通
    hook_73 = prod.normalize_scene_shot({
        "idx": 1, "length": 73, "no_face": True, "reaction_cut": True,
        "beats": [{"at": 0.0, "scale": "extreme_closeup", "no_face": True, "action": "Porcelain bowl cracks"}],
    })
    assert hook_73["length"] == 73 and hook_73["duration"] == 3.04, hook_73

    # 90f (k=5, 3.75s) 旧版静默插镜保持完全兼容
    ins_90 = prod.normalize_scene_shot({
        "idx": 2, "length": 90, "no_face": True, "reaction_cut": True,
        "beats": [{"at": 0.0, "scale": "extreme_closeup", "no_face": True, "action": "Glaze crack closeup"}],
    })
    assert ins_90["length"] == 90 and ins_90["duration"] == 3.75, ins_90

    # fast_cut=True 商业快切短台词镜允许 90f (3.75s) / 107f (4.46s)
    fast_sp = prod.normalize_scene_shot({
        "idx": 3, "length": 90, "fast_cut": True,
        "beats": [{"at": 0.0, "scale": "closeup", "speaker": "lin", "line": "立刻停窑！"}],
    })
    assert fast_sp["length"] == 90 and fast_sp["duration"] == 3.75, fast_sp

    # 未开 fast_cut 的普通有声戏仍维持 124f (5.17s) 底线保护历史脚本与测试
    legacy_sp = prod.normalize_scene_shot({
        "idx": 4, "length": 90,
        "beats": [{"at": 0.0, "scale": "closeup", "speaker": "lin", "line": "请看这里"}],
    })
    assert legacy_sp["length"] == 124, legacy_sp


def test_production_last_frame_and_audio_bridge_spec_wiring() -> None:
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ff_img = root / "ff.jpg"
        lf_img = root / "lf.jpg"
        ref_img = root / "char.jpg"
        for p in (ff_img, lf_img, ref_img):
            p.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 4096)

        mod = types.ModuleType("dummy_v15_prod")
        mod.FILM_SLUG = "dummy_v15"
        mod.FILM_TITLE = "测试v15"
        mod.FILM_DIR = root
        mod.REF_FILES = {"lin": ref_img}
        mod.SHOTS = [{"idx": 1, "seed": 42, "refs": ["lin"], "first_frame": str(ff_img), "last_frame": "lf.jpg", "beats": [{"at": 0.0, "speaker": "lin", "line": "别动。"}]}]
        mod.h3_prompt = lambda s, has_voice_anchor=False: "test prompt"
        mod.AUDIO_JCUT_SEC = 0.24
        mod.AUDIO_LCUT_SEC = 0.20

        spec = prod.FilmSpec.from_module(mod)
        assert spec.audio_jcut_sec == 0.24
        assert spec.audio_lcut_sec == 0.20
        assert prod._resolve_shot_last_frame(spec, spec.shots[0]) == lf_img
        assert prod._resolve_shot_last_frame(spec, {"idx": 2, "last_frame": False}) is None
        cache_dict = prod._shot_cache_spec(spec.shots[0])
        assert "first_frame" not in cache_dict and "last_frame" not in cache_dict

    # 验证 production 源码已全链路接入 last_frame 与 audio_jcut_sec/audio_lcut_sec
    render_src = inspect.getsource(prod.render)
    assert "_resolve_shot_last_frame" in render_src
    assert "last_frame=lf_remote" in render_src
    assert "{'+lf' if lf_remote else ''}" in render_src
    assemble_src = inspect.getsource(prod._assemble)
    assert "jcut_sec=spec.audio_jcut_sec" in assemble_src
    assert "lcut_sec=spec.audio_lcut_sec" in assemble_src

    # 验证 H3 图构建器对 FL2VA 与 Ref2VA 均正确接入 last_frame
    dummy_models = {
        "diffusion": "minimax_h3_fl2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 8, "sampler": "euler", "scheduler": "simple"}
    g_fl2va = graphs.h3_graph(cfg, dummy_models, "test", 42, 73, "p_fl", first_frame="ff.jpg", last_frame="lf.jpg")
    assert any(
        n.get("class_type") == "LoadImage" and n.get("inputs", {}).get("image") == "lf.jpg"
        for n in g_fl2va.values()
    ), "FL2VA h3_graph 未挂载 last_frame"

    g_ref2va = graphs.h3_reference_graph(
        cfg, dummy_models, "test", 42, 73, ["ff.jpg"], "p_ref",
        first_frame="ff.jpg", last_frame="lf.jpg",
    )
    assert any(
        n.get("class_type") == "LoadImage" and n.get("inputs", {}).get("image") == "lf.jpg"
        for n in g_ref2va.values()
    ), "Ref2VA h3_reference_graph 未挂载 last_frame"


def test_real_ffmpeg_concat_audio_jcut_non_lipsync_preserves_lipsync_lock() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        wd = Path(td)
        # 镜1: 有声口型镜 (3.0s，前段有声、末 0.6s 静音以便测 J-Cut 入侵)
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:s=320x180:r=24:d=3.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2.0",
            "-af", "apad=whole_dur=3.0,atrim=0:3.0,volume=0.25,aformat=channel_layouts=stereo",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
            "-shortest", str(wd / "s1.mp4"),
        ])
        # 镜2: 无对白跨场切镜 (2.5s，显式 audio_bridge="jcut"，期望声音提前 ~0.28s 在 t=2.72s 抢先入画)
        _make_tone_mp4(ff, wd / "s2.mp4", dur=2.5, freq=880, amp=0.30)
        # 镜3: 有声口型镜 (3.0s，显式 jcut 也不得移动口型起点，0ms 漂移)
        _make_tone_mp4(ff, wd / "s3.mp4", dur=3.0, freq=523, amp=0.25)

        out = vid.concat_audio(
            ff, wd, ["s1.mp4", "s2.mp4", "s3.mp4"], [3.0, 2.5, 3.0], "_jcut_test.wav", fp,
            room_tone=False, jcut_sec=0.0, lcut_sec=0.0,
            lip_sync_flags=[True, False, True],
            shot_audio_bridges=["", "jcut", "jcut"],
            normalize_shots=False,
        )
        assert out == "_jcut_test.wav"
        wav_p = wd / out
        assert wav_p.is_file() and wav_p.stat().st_size > 100_000
        dur_out = float(vid.probe_duration(wav_p, ff, fp) or 0.0)
        assert abs(dur_out - 8.5) <= 0.06, f"总时长偏离: {dur_out}"

        # 镜1末段 2.15~2.65s 应保持静音（J-Cut 仅提前 0.28s 到 2.72s）
        rms_quiet = _wav_window_rms(wav_p, 2.15, 2.65)
        # 2.76~2.95s 应已清晰听到镜2的 J-Cut 先导声（FFmpeg sine 默认振幅 0.125 * 0.30 -> RMS ~0.0187）
        rms_jcut_prelap = _wav_window_rms(wav_p, 2.76, 2.95)
        # 镜2 声音结束于 5.22s；5.28~5.45s 应静音，证明镜3 (lip_sync=True) 即使写了 jcut 仍严锁 5.50s 零口型漂移！
        rms_before_s3 = _wav_window_rms(wav_p, 5.28, 5.45)
        rms_in_s3 = _wav_window_rms(wav_p, 5.55, 5.85)
        assert rms_quiet < 0.001, f"静音窗异常有声: {rms_quiet}"
        assert rms_jcut_prelap > 0.012, f"J-Cut 声音未提前 0.28s 入画: {rms_jcut_prelap}"
        assert rms_before_s3 < 0.001, f"口型镜3不应提前抢画造成口型漂移: {rms_before_s3}"
        assert rms_in_s3 > 0.010, f"镜3主音轨未在 5.50s 正常起音: {rms_in_s3}"


def test_writers_room_and_engines_v15_multi_scene_hook_contracts() -> None:
    arch = wr._build_architect_prompt(
        topic="陶瓷秘方危机", title="测试集", genre="悬疑短剧", num_scenes=5,
        characters=[], story_ledger={}, continuity_summary="", episode_num=1,
    )
    assert "2~4 个有光影与材质反差的独立物理空间" in arch

    dir_h3 = wr._build_director_prompt(
        locked_draft={"scenes": []}, characters=[], engine="h3", aspect="vertical",
        output_format="h3_scenes", num_shots=18, preset="live_action_drama", continuity_summary="",
    )
    assert "黄金 3 秒钩子" in dir_h3 and 'audio_bridge: "jcut"' in dir_h3

    dir_studio = wr._build_director_prompt(
        locked_draft={"scenes": []}, characters=[], engine="h3", aspect="vertical",
        output_format="studio_shots", num_shots=18, preset="live_action_drama", continuity_summary="",
    )
    assert "2026 商业爆款节奏铁律" in dir_studio and "16~20 镜" in dir_studio

    eng_src = inspect.getsource(srv_engines.run_ai_breakdown)
    assert "2026 Commercial Micro-Drama Multi-Scene & Golden-3s Hook Standard" in eng_src
    assert "viral_pacing_audit" in eng_src

    assert WritersRoomReq().shots == 18
    assert inspect.signature(wr.run_writers_room).parameters["num_shots"].default == 18
