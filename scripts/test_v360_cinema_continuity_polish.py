#!/usr/bin/env python3
"""v3.6.0 电影连贯性与动作打磨全链路回归测试：
1) 无脸微距提示词人物词剥离 + H3 FL2VA 首尾双帧自动锁定与棚拍白底参考跳过；
2) SCENE_BIBLE 无人场景母图生成 + 同场景首帧背景锁定与相邻镜头连贯接续；
3) 动作因果审计 audit_action_causality + VLM 5 帧高密抽样与必达物理动作门禁（must_show_events）+ 重拍 fix_hint 自动注入；
4) 真实 FFmpeg 废帧自动裁切（人声窗口 + 运动能量）、8 种硬核动作 Foley 合成与毫秒级排轨、rain_night_epic/historical_drama 影调母带；
5) 真实 FFmpeg 端到端 production._assemble（trim_dead_air + 跨场景 xfade + Foley 混音 + 电影母带调色 + 成片自检）。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import production as prod
from filmkit import sfx as sfx_mod
from filmkit import video as vid
from filmkit.pipeline import vlm_qc
from filmkit.pipeline.verify import verify as verify_film


def test_no_face_macro_sanitization_and_fl2va_lock() -> None:
    style = (
        "Epic high-budget Chinese historical cinema atop a rain-drenched stone city wall "
        "(100% realistic dry-matte textured skin with zero plastic smoothing and zero artificial glossy studio shine)"
    )
    cleaned = cine.strip_human_skin_clauses(style)
    assert "skin" not in cleaned.lower() and "plastic smoothing" not in cleaned.lower()
    assert "stone city wall" in cleaned

    macro_shot = {
        "idx": 3, "seed": 98103, "speaker": "", "refs": [], "prop_refs": ["prop_sniper"],
        "arcface_ref": "", "no_face": True, "length": 49, "duration": 2.04,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static",
        "eyeline": "at_prop", "weapon_action": True, "line": "",
        "action": "Gloved hand cycles steel bolt on wet stone battlement.",
        "must_show_events": ["gloved hand cycling steel bolt handle"],
    }
    assert cine.is_no_face_shot(macro_shot) is True
    prompt = cine.build_cinema_h3_prompt(macro_shot, style_base=style, action_physics=True)
    for forbidden in ("facial", "skin", "forehead", "oily", "eyes focused"):
        assert forbidden not in prompt.lower(), f"无脸微距提示词不应包含 {forbidden}: {prompt}"
    assert "Mandatory peak physical action" in prompt
    assert "gloved hand cycling steel bolt handle" in prompt

    # 验证 render() 对 no_face + first_frame 自动首尾双帧同锁（FL2VA）且跳过棚拍 prop_refs
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        prop_img = td_p / "prop_sniper.jpg"
        ff_img = td_p / "shot_03_ff.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x222831:s=256x256:d=0.1", "-frames:v", "1", str(prop_img)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1b263b:s=256x256:d=0.1", "-frames:v", "1", str(ff_img)])
        shot_copy = dict(macro_shot, first_frame=str(ff_img))
        spec = prod.FilmSpec(
            slug="test_macro", title="测试微距", shots=[shot_copy], ref_files={},
            h3_prompt=lambda s, has_voice_anchor=False: cine.build_cinema_h3_prompt(s, style_base=style, action_physics=True),
            film_dir=td_p / "film",
            prop_bible={"prop_sniper": {"name": "狙击枪", "path": prop_img}},
            max_tries=1,
        )
        submitted_graphs: list[dict] = []

        class FakeComfy:
            def __init__(self, host, timeout=180):
                self.host = host
            def system_stats(self):
                return {"system": {}}
            def busy(self):
                return False
            def free(self):
                return None
            def has_node(self, name):
                return False
            def upload(self, p):
                return {"name": Path(p).name}
            def submit(self, g):
                submitted_graphs.append(g)
                return "pid-macro"
            def wait(self, pid, timeout=1800):
                return {"outputs": {"18": {"videos": [{"filename": "out.mp4"}]}}}
            def outputs(self, entry, kinds=()):
                return [{"filename": "out.mp4"}]
            def download(self, item, dst):
                vid.run([
                    ff, "-y", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=0x1b263b:s=256x256:d=1.2",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=1.2",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dst),
                ])

        with mock.patch("filmkit.production.ComfyClient", FakeComfy), \
             mock.patch("filmkit.production.load_gemini_credentials", return_value=("", "", "")), \
             mock.patch("filmkit.graphs.resolve_ref2va_model", return_value="ref2va.safetensors"), \
             mock.patch("filmkit.graphs.resolve_all", return_value=({"diffusion": "ref2va.safetensors", "encoder": "qwen.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}, [])), \
             mock.patch("filmkit.pipeline.vlm_qc.evaluate_shot_clip", return_value={
                 "passed": True, "events_ok": True, "overall_score": 8.2, "issues": [],
                 "events_verified": [{"event": "gloved hand cycling steel bolt handle", "present": True}],
             }):
            res = prod.render(spec, comfy_url="http://127.0.0.1:8188")

        assert len(res) == 1 and res[0]["qc_failed"] is False
        assert len(submitted_graphs) == 1
        g = submitted_graphs[0]
        assert "41" in g and g["41"]["inputs"]["frame_idx"] == 0, "应绑定首帧导引"
        assert "43" in g and g["43"]["inputs"]["frame_idx"] == -1, "无脸微距应自动绑定同图尾帧导引（FL2VA）"
        assert g["40"]["inputs"]["image"] == g["42"]["inputs"]["image"]
        assert "20" not in g, "已锁首帧的无脸微距应跳过白底/棚拍道具参考图"
    print("[PASS] 1) 无脸微距人物词剥离 + H3 FL2VA 首尾同锁与棚拍参考跳过全通")


def test_scene_bible_and_adjacent_keyframe_chaining() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        char_a = td_p / "char_a.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "nullsrc=s=512x512:d=0.1,geq=random(1)*255:128:128", "-frames:v", "1", "-q:v", "2", str(char_a)])
        scene_plate = td_p / "scene_wall.jpg"
        bgm = td_p / "score.mp3"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=2.0", "-c:a", "libmp3lame", str(bgm)])

        spec = prod.FilmSpec(
            slug="test_scene_bible", title="场景母图测试",
            shots=[
                {
                    "idx": 1, "seed": 11, "speaker": "a", "refs": ["a"], "scene_id": "wall_rain",
                    "shot_scale": "wide", "camera_angle": "low_angle", "eyeline": "off_right",
                    "duration": 4.0, "length": 97, "line": "", "action": "Walks on wall",
                    "first_frame_prompt": "Rainy city wall establishing shot",
                },
                {
                    "idx": 2, "seed": 12, "speaker": "a", "refs": ["a"], "scene_id": "wall_rain",
                    "shot_scale": "ots", "camera_angle": "over_shoulder", "eyeline": "off_left",
                    "duration": 4.8, "length": 115, "line": "守住城墙！", "action": "Speaks in OTS",
                    "first_frame_prompt": "OTS shot on the same wall",
                },
                {
                    "idx": 3, "seed": 13, "speaker": "a", "refs": ["a"], "scene_id": "wall_rain",
                    "shot_scale": "closeup", "camera_angle": "eye_level", "eyeline": "off_right",
                    "duration": 3.0, "length": 73, "line": "稳住！", "action": "Closeup",
                    "break_continuity": True, "first_frame_prompt": "Fresh angle closeup",
                },
                {
                    "idx": 4, "seed": 14, "speaker": "", "refs": [], "scene_id": "wall_rain",
                    "no_face": True, "shot_scale": "extreme_closeup", "camera_angle": "high_angle",
                    "duration": 2.0, "length": 49, "line": "", "action": "Macro bolt",
                    "first_frame_prompt": "Macro rifle on stone",
                },
            ],
            ref_files={"a": char_a},
            h3_prompt=lambda s, has_voice_anchor=False: cine.build_cinema_h3_prompt(s),
            film_dir=td_p / "film",
            artifact_dir=td_p / "film",
            bgm_file=bgm,
            auto_first_frame=True,
            chain_scene_keyframes=True,
            scene_bible={
                "wall_rain": {
                    "name": "北宋雨夜城墙", "path": scene_plate,
                    "description": "Dark grey Song stone battlements with iron fire braziers",
                    "lighting": "cool moonlight and warm orange braziers",
                    "weather": "steady night rain",
                },
            },
        )

        gen_calls: list[dict] = []

        def fake_gen(prompt, ref_paths, settings, out_path, aspect="vertical"):
            gen_calls.append({"prompt": prompt, "refs": [Path(p).name for p in ref_paths], "out": Path(out_path).name})
            # 生成 > 10KB 的真实 JPEG（噪点保证文件体积超过 10KB 缓存门槛）
            vid.run([
                ff, "-y", "-v", "error", "-f", "lavfi",
                "-i", "nullsrc=s=512x512:d=0.1,geq=random(1)*255:128:128",
                "-frames:v", "1", "-q:v", "2", str(out_path),
            ])
            return Path(out_path)

        with mock.patch("filmkit.production.load_gemini_credentials", return_value=("", "", "fake-key")), \
             mock.patch("filmkit.serve.engines._generate_via_gemini_image", side_effect=fake_gen), \
             mock.patch("filmkit.pipeline.face_lock.resolve_facefusion_env", return_value="/fake/ff"):
            prod.preflight(spec)

        assert scene_plate.is_file()
        assert len(gen_calls) == 5, f"应生成 1 张场景母图 + 4 张分镜首帧，实际 {len(gen_calls)}"
        assert "UNINHABITED empty location master plate" in gen_calls[0]["prompt"]
        assert "ZERO people" in gen_calls[0]["prompt"]
        # 镜 1 首帧必须注入 scene_wall.jpg
        assert "scene_wall.jpg" in gen_calls[1]["refs"]
        assert "SCENE BIBLE ARCHITECTURAL LOCK" in gen_calls[1]["prompt"]
        # 镜 2（同场景续接）必须同时注入 scene_wall.jpg 与 shot_01_ff.jpg
        assert "scene_wall.jpg" in gen_calls[2]["refs"]
        assert "shot_01_ff.jpg" in gen_calls[2]["refs"]
        assert "ADJACENT-SHOT CONTINUITY" in gen_calls[2]["prompt"]
        # 镜 3 声明 break_continuity=True -> 有场景母图，不链上一镜首帧
        assert "scene_wall.jpg" in gen_calls[3]["refs"]
        assert "shot_02_ff.jpg" not in gen_calls[3]["refs"]
        # 镜 4 无脸微距 -> 使用纯物镜提示词且零人物皮肤描述
        assert "ZERO human faces" in gen_calls[4]["prompt"]
    print("[PASS] 2) SCENE_BIBLE 无人场景母图 + 同场首帧锁定与相邻镜头连贯接续全通")


def test_action_causality_audit_and_must_show_events_vlm_gate() -> None:
    # 1) 动作因果过载审计
    shots_overload = [
        {
            "idx": 1, "duration": 4.8, "weapon_action": True,
            "line": "三百米风偏修正完毕，目标已锁定，现在开火！",
            "action": "Sniper fires with bright muzzle flash and recoil",
            "must_show_events": ["bright muzzle flash"],
        },
        {
            "idx": 2, "duration": 2.0, "weapon_action": True, "line": "",
            "shot_scale": "extreme_closeup", "action": "Gloved hand cycles rifle bolt",
        },
    ]
    ac = cine.audit_action_causality(shots_overload)
    assert ac["passed"] is False and len(ac["overloaded_shots"]) == 1
    assert ac["fast_action_beats"] == 1 and ac["recommendations"]

    # 2) VLM 5 帧高密抽样 + 必达物理动作硬门禁
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        mp4 = td_p / "shot5.mp4"
        ff_img = td_p / "ff.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=320x568:d=2.4", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(mp4)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=320x568:d=0.1", "-frames:v", "1", str(ff_img)])

        captured_widths: list[int] = []
        captured_ctxs: list[str] = []

        def fake_vlm_missing(strip_jpg: Path, ctx: str) -> str:
            w, _ = vid.probe_resolution(strip_jpg, ff, fp)
            captured_widths.append(w)
            captured_ctxs.append(ctx)
            return json.dumps({
                "identity_score": 8.6, "style_score": 8.4, "framing_score": 8.5,
                "artifact_score": 8.2, "performance_score": 8.4,
                "all_events_present": False,
                "events_verified": [{"event": "bright sniper muzzle flash", "present": False, "evidence": "speaker only talks, no flash"}],
                "issues": [], "fix_hint": "",
            })

        res_miss = vlm_qc.evaluate_shot_clip(
            mp4, first_frame_path=ff_img,
            prompt_context="Sniper shouts and fires rifle",
            must_show_events=["bright sniper muzzle flash"],
            min_score=7.0, settings={"vlm_qc_enabled": True, "face_id_qc_enabled": False},
            vision_caller=fake_vlm_missing,
        )
        # 1 首帧 + 5 采样帧 = 6 格 * 320px = 1920px 宽
        assert captured_widths[0] == 320 * 6, f"带必达动作时应抽 5 帧拼 6 格(1920px)，实际 {captured_widths[0]}"
        assert "[Mandatory Visual Action Verification]" in captured_ctxs[0]
        assert res_miss["passed"] is False and res_miss["events_ok"] is False
        assert res_miss["missing_events"] == ["bright sniper muzzle flash"]
        assert any("未演出必达物理动作" in x for x in res_miss["issues"])
        assert "bright sniper muzzle flash" in res_miss["fix_hint"]

        # judge_candidate 同步拦截
        j_fail = prod.judge_candidate(
            {"idx": 5, "shot_scale": "medium_wide"},
            {"skipped": True, "per_ref": []}, [],
            vlm_ok=True, asr_ok=True, events_ok=False, missing_events=["bright sniper muzzle flash"],
        )
        assert j_fail["passed"] is False
        assert any("未演出必达物理动作" in r for r in j_fail["reasons"])

        def fake_vlm_ok(strip_jpg: Path, ctx: str) -> str:
            return json.dumps({
                "identity_score": 8.6, "style_score": 8.4, "framing_score": 8.5,
                "artifact_score": 8.2, "performance_score": 8.4,
                "all_events_present": True,
                "events_verified": [{"event": "bright sniper muzzle flash", "present": True, "evidence": "visible flash in panel 5"}],
                "issues": [], "fix_hint": "",
            })

        res_ok = vlm_qc.evaluate_shot_clip(
            mp4, first_frame_path=ff_img,
            must_show_events=["bright sniper muzzle flash"],
            min_score=7.0, settings={"vlm_qc_enabled": True, "face_id_qc_enabled": False},
            vision_caller=fake_vlm_ok,
        )
        assert res_ok["passed"] is True and res_ok["events_ok"] is True and res_ok["missing_events"] == []
    print("[PASS] 3) 动作因果过载审计 + VLM 5 帧高密抽样与必达物理动作门禁全通")


def test_real_ffmpeg_dead_air_trim_foley_track_and_film_finish() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        # 1) 有台词镜：0.7s 静音 + 1.4s 讲话 + 1.9s 尾静音（共 4.0s）-> 裁后应显著收紧且不切丢台词
        spoken_src = td_p / "spoken.mp4"
        spoken_dst = td_p / "spoken_trim.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x263238:s=320x568:r=30:d=4.0",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.4",
            "-filter_complex", "[1:a]adelay=700|700,apad=whole_dur=4.0,atrim=0:4.0,aformat=sample_rates=48000:channel_layouts=stereo[a]",
            "-map", "0:v", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(spoken_src),
        ])
        _, new_d, info = vid.trim_shot_dead_air(
            ff, fp, spoken_src, spoken_dst,
            is_spoken=True, speech_start=0.70, speech_end=2.10,
            max_head_trim=0.45, max_tail_trim=0.75, min_duration=1.8,
        )
        assert info["trimmed"] is True and info["mode"] == "speech_window"
        assert info["head_cut"] >= 0.40 and info["tail_cut"] >= 0.70
        assert 2.6 <= new_d <= 3.0, f"预期裁后约 2.8s，实际 {new_d}"

        # 2) 无台词动作镜：1.0s 静止 + 1.6s 移动色块 + 1.4s 静止（共 4.0s）-> 运动能量自动裁去首尾停顿
        silent_src = td_p / "silent.mp4"
        silent_dst = td_p / "silent_trim.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x101820:s=320x320:r=24:d=4.0",
            "-f", "lavfi", "-i", "color=c=white:s=80x80:r=24:d=4.0",
            "-filter_complex", "[0:v][1:v]overlay=x='if(between(t,1.0,2.6),(t-1.0)*140,20)':y=100:shortest=1[v]",
            "-map", "[v]", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(silent_src),
        ])
        _, new_s, sinfo = vid.trim_shot_dead_air(ff, fp, silent_src, silent_dst, is_spoken=False, min_duration=1.6)
        assert sinfo["trimmed"] is True and sinfo["mode"] == "motion_energy"
        assert new_s < 3.6, f"静态首尾应被裁短，实际 {new_s}"

        # 3) 8 种硬核动作 Foley 配方全部真实 FFmpeg 合成 + 毫秒时间轴混轨
        sfx_dir = td_p / "_sfx"
        for recipe_name in ("bolt_rack", "sniper_shot", "rifle_burst", "banner_snap", "sword_draw", "armor_clang", "thunder_crack", "battle_horn"):
            wav = sfx_mod.ensure_sfx(ff, recipe_name, sfx_dir)
            assert wav is not None and wav.is_file() and wav.stat().st_size > 4_000, f"Foley {recipe_name} 合成失败"
        assert sfx_mod.ensure_sfx(ff, "gunshot", sfx_dir).name == "sniper_shot.wav"
        assert sfx_mod.ensure_sfx(ff, "lightning", sfx_dir).name == "thunder_crack.wav"

        foley_m4a = sfx_mod.build_foley_track(
            ff,
            [
                {"type": "bolt_rack", "time_sec": 0.25, "gain": 0.9},
                {"type": "sniper_shot", "time_sec": 1.10, "gain": 0.95},
                {"type": "banner_snap", "time_sec": 1.65, "gain": 0.85},
                {"type": "thunder_crack", "time_sec": 2.20, "gain": 0.70},
            ],
            total_sec=3.5, out_path=td_p / "foley.m4a", sfx_dir=sfx_dir,
        )
        assert foley_m4a is not None and foley_m4a.is_file()
        assert abs(vid.probe_duration(foley_m4a, ff, fp) - 3.5) < 0.25

        # 4) rain_night_epic & historical_drama 电影调色母带滤镜真实压制 + 成片自检
        assert vid.build_film_mastering_filter("rain_night_epic") is not None
        assert vid.build_film_mastering_filter("historical_drama") is not None
        out_mp4 = vid.finalize(
            ff, td_p, spoken_dst.name, "graded_final.mp4",
            native_audio=spoken_dst.name, sfx_audio=str(foley_m4a),
            total=new_d, crf=22, preset="ultrafast", loudnorm=True,
            film_finish=False, film_mastering="rain_night_epic", output_fps=30, strip_metadata=True,
        )
        ok, errs, warns = verify_film(out_mp4, ff, fp)
        assert ok and not errs, f"rain_night_epic 成片自检失败: {errs} {warns}"
    print("[PASS] 4) 真实 FFmpeg 废帧自动裁切 + 8 种动作 Foley 排轨 + rain_night_epic 电影母带全通")


def test_production_assemble_e2e_with_trim_foley_xfade_and_iron_song_spec() -> None:
    # 1) 验证升级后的 render_iron_song_ep01_h3.py 完整声明了 v3.6 能力
    pilot = ROOT / "scripts" / "productions" / "render_iron_song_ep01_h3.py"
    spec_pilot, _ = prod.load_spec(pilot)
    assert len(spec_pilot.scene_bible) == 2
    assert spec_pilot.film_finish == "rain_night_epic"
    assert spec_pilot.trim_dead_air is True
    assert spec_pilot.chain_scene_keyframes is True
    assert any(s.get("foley_cues") for s in spec_pilot.shots)
    assert any(s.get("must_show_events") for s in spec_pilot.shots)
    # 镜 3 无脸微距提示词零皮肤词污染
    p3 = spec_pilot.h3_prompt(spec_pilot.shots[2], has_voice_anchor=False)
    assert "skin" not in p3.lower() and "facial" not in p3.lower()

    # 2) 真实 FFmpeg 跑通 production._assemble（多场景 + trim_dead_air + xfade + foley_cues + rain_night_epic）
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        film_dir = td_p / "mini_film"
        raw_dir = film_dir / "clips_raw"
        raw_dir.mkdir(parents=True)
        bgm = film_dir / "score.mp3"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=12", "-af", "volume=0.15", "-c:a", "libmp3lame", str(bgm)])

        sources: list[Path] = []
        for idx, (col, scene_id) in enumerate((("0x1a2634", "wall"), ("0x2c1d18", "field"), ("0x1a2634", "wall")), 1):
            clip = raw_dir / f"shot_{idx:02d}_raw.mp4"
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c={col}:s=360x640:r=24:d=2.8",
                "-f", "lavfi", "-i", "color=c=orange:s=70x70:r=24:d=2.8",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=2.8",
                "-filter_complex", "[0:v][1:v]overlay=x='if(between(t,0.5,2.0),(t-0.5)*150,15)':y=200:shortest=1[v]",
                "-map", "[v]", "-map", "2:a", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip),
            ])
            sources.append(clip)

        mini_spec = prod.FilmSpec(
            slug="mini_v36", title="测试成片",
            shots=[
                {"idx": 1, "scene_id": "wall", "line": "", "emotion": "setup", "foley_cues": [{"type": "bolt_rack", "at": 0.25, "gain": 0.85}]},
                {"idx": 2, "scene_id": "field", "line": "", "emotion": "climax", "foley_cues": [{"type": "sniper_shot", "at": 0.5, "gain": 0.90}]},
                {"idx": 3, "scene_id": "wall", "line": "", "emotion": "heal", "outro": "第一集完", "foley_cues": [{"type": "thunder_crack", "at": 0.4, "gain": 0.70}]},
            ],
            ref_files={},
            h3_prompt=lambda s, has_voice_anchor=False: "",
            film_dir=film_dir,
            bgm_file=bgm,
            room_tone="rain_battlefield",
            film_finish="rain_night_epic",
            trim_dead_air=True,
            scene_transition="dissolve",
        )
        with mock.patch("filmkit.production.load_gemini_credentials", return_value=("", "", "")):
            out_mp4, total = prod._assemble(
                mini_spec, sources, w_out=360, h_out=640,
                work=film_dir / "_work", out_name="mini_v36.mp4", crf=22, sub_outline=6,
            )
        assert out_mp4.is_file() and (film_dir / "_work" / "_foley_track.m4a").is_file()
        assert total < 8.4, f"裁废帧 + 跨场景 xfade 后总时长应短于原始 8.4s，实际 {total:.2f}s"
        ok, errs, _ = verify_film(out_mp4, ff, fp)
        assert ok and not errs, f"端到端封装自检失败: {errs}"
    print(f"[PASS] 5) 端到端 production._assemble（裁废帧+跨场景xfade+Foley+rain_night_epic）全通 ({total:.2f}s)")


if __name__ == "__main__":
    test_no_face_macro_sanitization_and_fl2va_lock()
    test_scene_bible_and_adjacent_keyframe_chaining()
    test_action_causality_audit_and_must_show_events_vlm_gate()
    test_real_ffmpeg_dead_air_trim_foley_track_and_film_finish()
    test_production_assemble_e2e_with_trim_foley_xfade_and_iron_song_spec()
    print("=== ALL v3.6.0 CINEMA CONTINUITY & ACTION POLISH TESTS PASSED ===")
