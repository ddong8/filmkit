"""v16 全链路电影级升级回归测试（纯离线 + 真实 FFmpeg 实测，兼容 CI `python -I` 隔离模式）：
1) 电影级剪辑与动态声画引擎：6 种现代剧情 SFX、J/L-Cut 声画桥接、xfade 真叠化、BGM 动态情绪包络、原生音轨 BGM 侧链闪避与 assemble 端到端拼片；
2) 原生多镜引擎：Seedance 2.0/2.5 多镜编组与提示词构造、Kling 3.0 Custom Multi-Shot 请求体构造；
3) AI 导演拆镜提示词：变节奏时长、双人正反打 180 度轴线、emotion / audio_bridge 与哑光写实光学描述；
4) 后期配音像素级口型重驱动：LatentSync / MuseTalk / InfiniteTalk 自动探测、构图与 redrive_dubbed_lips 端到端封装；
5) 真人锁脸升级：景别自适应权重衰减、region+occlusion 掩码、真实 FFmpeg 光影色温对齐与时序抗闪烁；
6) StudioStore + Schemas + compile_episode_config 配置持久化与编译闭环。
"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, sfx, video as vid
from filmkit.pipeline import assemble as assemble_mod, face_lock, lips
from filmkit.serve import engines
from filmkit.serve.engine_adapters.volc_ark import (
    build_volc_ark_multishot_prompt,
    group_shots_for_multishot,
)
from filmkit.serve.studio_schemas import SettingsPatchReq, ShotPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_av_clip(ffmpeg: str, out: Path, color: str, freq: int, dur: float = 2.0) -> Path:
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=24:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
        str(out),
    ])
    return out


def test_cinema_editing_jcut_lcut_xfade_emotion_bgm_and_native_duck():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v16_edit_") as td:
        tmp = Path(td)
        # 1) 验证 6 种新增现代剧情 SFX 配方全部可真实合成 48kHz 立体声 WAV
        sfx_dir = tmp / "_sfx"
        for name in ("soft_whoosh", "sub_impact", "warm_chime", "paper_rustle", "door_open", "camera_shutter"):
            p = sfx.ensure_sfx(ffmpeg, name, sfx_dir)
            assert p is not None and p.is_file() and p.stat().st_size > 2000, f"SFX {name} 合成失败"

        # 2) 生成 3 段含人声频段音轨的测试镜头 + 1 条连续 BGM
        c1 = _make_av_clip(ffmpeg, tmp / "s1.mp4", "0x554433", 820, 2.0)
        c2 = _make_av_clip(ffmpeg, tmp / "s2.mp4", "0x334455", 640, 2.2)
        c3 = _make_av_clip(ffmpeg, tmp / "s3.mp4", "0x445544", 510, 2.0)
        bgm = tmp / "bgm.mp3"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=180:sample_rate=48000:duration=8.0",
            "-c:a", "libmp3lame", "-b:a", "128k", str(bgm),
        ])

        # 3) J-Cut / L-Cut + room_tone 实测拼接（含 lip_sync=True 零漂移前导 + lip_sync=False 真前导）
        out_aud = vid.concat_audio(
            ffmpeg, tmp, ["s1.mp4", "s2.mp4", "s3.mp4"], [2.0, 2.2, 2.0], "_jl.m4a", ffprobe,
            room_tone=True, jcut_sec=0.25, lcut_sec=0.30,
            shot_audio_bridges=["", "jcut", "lcut"],
            lip_sync_flags=[True, False, True],
        )
        assert out_aud == "_jl.m4a" and (tmp / "_jl.m4a").is_file()
        aud_dur = vid.probe_duration(tmp / "_jl.m4a", ffmpeg, ffprobe)
        assert 5.9 <= aud_dur <= 6.5, f"J/L-Cut 音轨时长偏移异常: {aud_dur}"

        # 4) xfade 真叠化拼接实测
        out_vid, adj_durs, overlaps = vid.concat_video_xfade(
            ffmpeg, tmp, ["s1.mp4", "s2.mp4", "s3.mp4"], [2.0, 2.2, 2.0], "_xf.mp4",
            shot_transitions=[None, "dissolve", "cut"], xfade_dur=0.30,
        )
        assert out_vid == "_xf.mp4" and vid.mp4_valid(tmp / "_xf.mp4", ffmpeg, ffprobe)
        assert overlaps[0] == 0.0 and overlaps[1] > 0.25 and overlaps[2] == 0.0
        xf_dur = vid.probe_duration(tmp / "_xf.mp4", ffmpeg, ffprobe)
        assert abs(xf_dur - sum(adj_durs)) < 0.25, f"xfade 实际时长 {xf_dur} 与计算 {sum(adj_durs)} 不符"

        # 5) 动态情绪 BGM 包络表达式 + 原生音轨侧链闪避实测
        em_flt = vid.build_emotion_bgm_filter([2.0, 2.2, 2.0, 1.8], ["setup", "pause", "twist", "heal"])
        assert em_flt and "volume=" in em_flt and "eval=frame" in em_flt
        auto_flt = vid.build_emotion_bgm_filter([2.0, 2.0, 2.0, 2.0], None, auto_arc=True)
        assert auto_flt and "volume=" in auto_flt

        # 6) 完整 assemble 端到端测试（native_audio + bgm + emotion_curve + J/L-Cut + xfade + SFX）
        work = tmp / "work"
        work.mkdir()
        for nm in ("s1.mp4", "s2.mp4", "s3.mp4"):
            shutil.copy2(tmp / nm, work / nm)
        cfg = {
            "title": "v16_cinema_demo",
            "width": 320,
            "height": 568,
            "fps": 24,
            "crf": 23,
            "preset": "ultrafast",
            "audio_mode": "mix",
            "bgm": str(bgm),
            "bgm_volume": 0.35,
            "duck_bgm": True,
            "bgm_emotion_curve": True,
            "natural_audio_glue": True,
            "audio_jcut_sec": 0.25,
            "audio_lcut_sec": 0.30,
            "transition": "cut",
            "transition_duration": 0.28,
            "film_finish": "natural",
            "export_profile": "clean_film",
            "shots": [
                {"emotion": "setup", "audio_bridge": "lcut", "lip_sync": True, "sfx": ""},
                {"emotion": "pause", "audio_bridge": "jcut", "lip_sync": False, "transition": "dissolve", "sfx": "soft_whoosh"},
                {"emotion": "twist", "audio_bridge": "jlcut", "lip_sync": True, "transition": "cut", "sfx": "sub_impact"},
            ],
        }
        final_mp4 = assemble_mod.assemble(
            cfg, work, ffmpeg, ffprobe,
            ["s1.mp4", "s2.mp4", "s3.mp4"],
            [2.0, 2.2, 2.0],
            [(0.2, 1.8, "第一句测试台词"), (2.3, 3.8, "第二句反转台词")],
        )
        assert final_mp4.is_file() and vid.mp4_valid(final_mp4, ffmpeg, ffprobe)
        assert vid.has_audio(final_mp4, ffmpeg, ffprobe)
        print("PASS: cinema editing (6 SFX + J/L-Cut + xfade + emotion BGM + native ducking + assemble)")


def test_multishot_seedance_and_kling3():
    shots = [
        {"id": "1", "scene_id": "sc_office", "duration": 4.0, "shot_scale": "ots", "camera_angle": "eye_level",
         "prompt": "面试官抬头打量简历", "dialogue": "林薇：这份简历有问题吗？", "cast": ["林薇", "陈总"], "link_prev": False},
        {"id": "2", "scene_id": "sc_office", "duration": 3.5, "shot_scale": "closeup", "camera_angle": "eye_level",
         "prompt": "陈总目光定在照片角落", "dialogue": "", "cast": ["陈总"], "sfx": "paper_rustle", "link_prev": True},
        {"id": "3", "scene_id": "sc_office", "duration": 4.5, "shot_scale": "closeup", "camera_angle": "eye_level",
         "prompt": "陈总声音发颤反问", "dialogue": "陈总：这张合照你从哪儿来的？", "cast": ["陈总", "林薇"], "link_prev": True},
        {"id": "4", "scene_id": "sc_hallway", "duration": 4.0, "shot_scale": "wide",
         "prompt": "走廊阳光洒下", "dialogue": "", "link_prev": False},
    ]
    groups = group_shots_for_multishot(shots, max_duration=15.0, max_cuts=4)
    assert len(groups) == 2, f"应按场景分为 2 组，实际 {len(groups)}"
    assert len(groups[0]) == 3 and len(groups[1]) == 1

    # Seedance 2.0/2.5 多镜连续提示词
    ms_prompt, ms_dur, want_aud = build_volc_ark_multishot_prompt(
        groups[0], engines._split_dialogue_speaker, preset="live_action_drama", has_bgm=False
    )
    assert "[Shot 1 | 0.0s-4.0s" in ms_prompt
    assert "[Shot 3 | 7.5s-12.0s" in ms_prompt
    assert "180-degree eye-line" in ms_prompt
    assert "luminous skin" in ms_prompt.lower() and "dry matte natural skin" not in ms_prompt.lower()
    assert abs(ms_dur - 12.0) < 0.01 and want_aud is True

    # Kling 3.0 Custom Multi-Shot 载荷
    k_payload = engines.build_kling_multishot_payload(
        "kling-3.0", "", "9:16", 12.0,
        image_data_url="data:image/jpeg;base64,AAAA",
        multi_shot_segments=groups[0],
        has_audio=True,
    )
    assert k_payload["multi_shot"] is True
    assert k_payload["shot_type"] == "customize"
    assert k_payload["sound"] == "on"
    assert len(k_payload["multi_prompt"]) == 3
    assert sum(int(x["duration"]) for x in k_payload["multi_prompt"]) == k_payload["duration"]

    # 单镜回退兼容性
    s_payload = engines.build_kling_multishot_payload(
        "kling-3.0", "单镜提示词", "9:16", 5.0, image_data_url="data:image/jpeg;base64,AAAA", has_audio=True
    )
    assert "multi_shot" not in s_payload and s_payload["duration"] == 5 and s_payload["sound"] == "on"
    print("PASS: multi-shot Seedance 2.0/2.5 + Kling 3.0 Custom Multi-Shot")


def test_ai_director_breakdown_prompt_upgrade():
    captured = {}

    def _fake_openai_breakdown(prompt, settings):
        captured["prompt"] = prompt
        return "mock-llm", {"shots": []}

    with patch.object(engines, "_call_openai_compat_storyboard", side_effect=_fake_openai_breakdown):
        engines.run_ai_breakdown(
            "老同学重逢反转故事", 6,
            [{"name": "林薇", "look": "30岁普通中国女性", "voice": "Despina"}],
            "h3", "vertical", {"llm_provider": "openai_compat"}, preset="live_action_drama",
        )
    p = captured["prompt"]
    for kw in ("emotion", "audio_bridge", "jcut", "lcut", "soft_whoosh", "to_camera", "eye catchlights"):
        assert kw in p, f"AI 导演拆镜提示词缺少关键规则: {kw}"
    print("PASS: AI director breakdown prompt upgrade")


def test_lip_redrive_engines_and_dubbed_mux():
    class _FakeClient:
        def __init__(self, nodes):
            self._nodes = nodes
            self.submitted = None

        def object_info(self, node=None):
            return self._nodes

        def upload(self, p):
            return {"name": Path(p).name}

    assert graphs.detect_available_lip_engine(_FakeClient({"LatentSyncNode": {}})) == "latentsync"
    assert graphs.detect_available_lip_engine(_FakeClient({"MuseTalkRun": {}})) == "musetalk"
    assert graphs.detect_available_lip_engine(_FakeClient({"MultiTalkModelLoader": {}})) == "infinitetalk"

    g_ls = graphs.latentsync_lips_graph({"fps": 24}, "v.mp4", "a.wav", 42, "out_ls", 24)
    assert g_ls["3"]["class_type"] == "LatentSyncNode" and g_ls["3"]["inputs"]["seed"] == 42
    g_mt = graphs.musetalk_lips_graph({"fps": 24}, "v.mp4", "a.wav", 42, "out_mt", 24)
    assert g_mt["3"]["class_type"] == "MuseTalkRun" and g_mt["3"]["inputs"]["fps"] == 24

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v16_lips_") as td:
        tmp = Path(td)
        v_in = _make_av_clip(ffmpeg, tmp / "orig.mp4", "0x334455", 440, 1.5)
        dub_wav = tmp / "dub.wav"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=960:sample_rate=48000:duration=1.5",
            "-c:a", "pcm_s16le", str(dub_wav),
        ])

        # mode="off" 安全跳过
        out_off, meta_off = lips.redrive_dubbed_lips(None, v_in, dub_wav, tmp / "off.mp4", mode="off")
        assert out_off == v_in and meta_off["applied"] is False

        # LatentSync 自动调度 + 无损封装克隆音轨
        fc = _FakeClient({"LatentSyncNode": {}})

        def _fake_run_graph(client, graph, dst, timeout, label, ffmpeg=None):
            fc.submitted = graph
            shutil.copy2(v_in, dst)

        with patch.object(lips, "run_graph", side_effect=_fake_run_graph):
            out_ok, meta_ok = lips.redrive_dubbed_lips(
                fc, v_in, dub_wav, tmp / "redriven.mp4", mode="auto", ffmpeg=ffmpeg, ffprobe=ffprobe
            )
        assert meta_ok["applied"] is True and meta_ok["engine"] == "latentsync"
        assert fc.submitted is not None and fc.submitted["3"]["class_type"] == "LatentSyncNode"
        assert out_ok.is_file() and vid.mp4_valid(out_ok, ffmpeg, ffprobe) and vid.has_audio(out_ok, ffmpeg, ffprobe)
    print("PASS: post-dub lip-sync redrive (LatentSync / MuseTalk / InfiniteTalk + dubbed audio mux)")


def test_face_lock_angle_adaptive_and_color_stabilize():
    assert face_lock.resolve_adaptive_enhancer_blend(65, "wide", angle_adaptive=True) == 45
    assert face_lock.resolve_adaptive_enhancer_blend(65, "medium", angle_adaptive=True) == 58
    assert face_lock.resolve_adaptive_enhancer_blend(65, "closeup", angle_adaptive=True) == 65
    assert face_lock.resolve_adaptive_enhancer_blend(65, "wide", angle_adaptive=False) == 65

    cmd = face_lock.build_facefusion_cmd(
        Path("/tmp/ff"), Path("/usr/bin/python3"),
        Path("/tmp/src.jpg"), Path("/tmp/in.mp4"), Path("/tmp/out.mp4"),
        angle_adaptive=True, shot_scale="wide",
    )
    assert "region" in cmd and "--face-mask-regions" in cmd
    idx_blend = cmd.index("--face-enhancer-blend")
    assert cmd[idx_blend + 1] == "45"
    idx_blur = cmd.index("--face-mask-blur")
    assert float(cmd[idx_blur + 1]) >= 0.40

    # 真实 FFmpeg 光影色温对齐 + 亮部防油光 + 时序抗闪烁实测
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v16_fl_") as td:
        tmp = Path(td)
        orig = _make_av_clip(ffmpeg, tmp / "orig.mp4", "0x80664d", 500, 1.2)
        locked = _make_av_clip(ffmpeg, tmp / "locked.mp4", "0xd8dce8", 500, 1.2)
        out = tmp / "matched.mp4"
        vid.match_face_lock_color_and_stabilize(
            ffmpeg, orig, locked, out, ffprobe=ffprobe, color_match=True, temporal_blend=0.15, matte_protect=True,
        )
        assert out.is_file() and vid.mp4_valid(out, ffmpeg, ffprobe) and vid.has_audio(out, ffmpeg, ffprobe)
    print("PASS: biometric face-lock (angle-adaptive mask + blend + FFmpeg color/matte/temporal stabilization)")


def test_studio_settings_schema_and_compile_roundtrip():
    with tempfile.TemporaryDirectory(prefix="fk_v16_store_") as td:
        tmp = Path(td)
        st_store = StudioStore(tmp / "studio.db")
        try:
            # 确认默认配置包含全部 v16 新键
            for k in (
                "upscale_color_correction", "upscale_matte_blend",
                "face_lock_color_match", "face_lock_temporal_blend", "face_lock_angle_adaptive",
                "audio_jcut_sec", "audio_lcut_sec", "bgm_emotion_curve",
                "multi_shot_enabled", "lip_redrive_mode",
            ):
                assert k in DEFAULT_SETTINGS, f"DEFAULT_SETTINGS 缺少 {k}"

            # 校验 Pydantic Schema
            patch_req = SettingsPatchReq(
                audio_jcut_sec=0.30,
                audio_lcut_sec=0.35,
                bgm_emotion_curve=True,
                multi_shot_enabled=True,
                lip_redrive_mode="latentsync",
                face_lock_color_match=True,
                face_lock_temporal_blend=0.20,
                face_lock_angle_adaptive=True,
            )
            st_store.update_settings(patch_req.model_dump(exclude_none=True))
            saved = st_store.get_settings()
            assert saved["audio_jcut_sec"] == 0.30
            assert saved["lip_redrive_mode"] == "latentsync"
            assert saved["face_lock_temporal_blend"] == 0.20

            shot_patch = ShotPatchReq(emotion="pause", audio_bridge="jcut")
            assert shot_patch.emotion == "pause" and shot_patch.audio_bridge == "jcut"

            proj = st_store.create_project("测试剧集", slug="v16_proj")
            ep = st_store.create_episode(proj["id"], "第1集", slug="ep01", engine="h3")
            shots = st_store.replace_episode_shots(ep["id"], [{
                "shot_type": "comfy",
                "duration": 4.0,
                "dialogue": "林薇：你终于来了。",
                "prompt": "室内暖光写实中景",
                "emotion": "twist",
                "audio_bridge": "jlcut",
                "lip_sync": True,
            }])
            assert shots[0]["emotion"] == "twist" and shots[0]["audio_bridge"] == "jlcut"

            cfg, yml = st_store.compile_episode_config(tmp, ep["id"])
            assert cfg["audio_jcut_sec"] == 0.30
            assert cfg["audio_lcut_sec"] == 0.35
            assert cfg["bgm_emotion_curve"] is True
            assert cfg["multi_shot_enabled"] is True
            assert cfg["lip_redrive_mode"] == "latentsync"
            assert cfg["face_lock_color_match"] is True
            assert cfg["face_lock_angle_adaptive"] is True
            assert cfg["shots"][0]["emotion"] == "twist"
            assert cfg["shots"][0]["audio_bridge"] == "jlcut"
            assert "audio_jcut_sec:" in yml and "lip_redrive_mode:" in yml
        finally:
            st_store.close()
    print("PASS: studio settings, schema, SQLite migration & compile_episode_config roundtrip")


if __name__ == "__main__":
    test_cinema_editing_jcut_lcut_xfade_emotion_bgm_and_native_duck()
    test_multishot_seedance_and_kling3()
    test_ai_director_breakdown_prompt_upgrade()
    test_lip_redrive_engines_and_dubbed_mux()
    test_face_lock_angle_adaptive_and_color_stabilize()
    test_studio_settings_schema_and_compile_roundtrip()
    print("ALL v16 market-leading upgrade tests passed.")
