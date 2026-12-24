#!/usr/bin/env python3
"""v5.3.0 院线短剧六大维度深度优化全链路回归测试（含真实 FFmpeg 音频包络/音效/声学混响/砸黑成片实测）。

覆盖：
1) 反转前音乐抽空（Audio Vacuum 0.65~0.85s 骤降 >16dB + 爆点 1.18x 推起）与逐拍动作音效自动卡点（desk_slam / door_burst / glass_shatter 等）；
2) 悬念硬切砸黑（smash_black vs 温情 fade）与情绪自适应呼吸停顿裁边留白；
3) 3D 场景光源方位地理锁（跨正反打不翻光）；
4) 逐场景声学空间混响匹配（大殿/戈壁户外/窄厢/书房/客厅真实 FFmpeg 滤波实测）；
5) 复杂动作遮丑快切审计与带字信物防乱码提示词守卫；
6) 多角色高频配角 LoRA 自动发现与已成片剧集采集规划器。
"""
from __future__ import annotations

import json
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook
from filmkit import production as prod
from filmkit import sfx as sfx_mod
from filmkit import video as vid
from filmkit.pipeline import audio_post
from filmkit.pipeline import h3_lora_trainer as hlt


def test_1_audio_vacuum_and_impact_sfx_real_ffmpeg() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v53_sfx_") as td:
        td_p = Path(td)
        sfx_dir = td_p / "_sfx"

        # 1a) 新增三大高张力物理音效真实 FFmpeg 合成 + 别名映射
        for name, alias in (
            ("desk_slam", "table_slam"),
            ("door_burst", "kick_door"),
            ("glass_shatter", "cup_break"),
        ):
            p1 = sfx_mod.ensure_sfx(ff, name, sfx_dir)
            p2 = sfx_mod.ensure_sfx(ff, alias, sfx_dir)
            assert p1 and p1.is_file() and p1.stat().st_size > 4096, f"{name} 合成失败"
            assert p2 == p1, f"别名 {alias} 未映射到 {name}: {p2} vs {p1}"
            vol_db = vid.probe_mean_volume_db(ff, p1)
            assert vol_db is not None and vol_db > -45.0, f"{name} 音频电平过低: {vol_db}"

        # 1b) H3 多节拍场景动作音效自动推导（去重手写 cue + 最小间隔 + 悬念砸黑 end_slam）
        shots = [
            {
                "idx": 1, "emotion": "tension", "location": "Han post station hall",
                "sound": "wooden hall ambience",
                "beats": [
                    {"at": 0.0, "action": "Shen unrolls the bamboo slip carefully across the table"},
                    {"at": 3.5, "action": "Zhao slams his palm onto the wooden desk in fury"},
                    {"at": 7.0, "action": "Guards kick open the heavy wooden door and storm in"},
                ],
            },
            {
                "idx": 2, "emotion": "twist", "location": "Han post station hall",
                "sound": "tense silence",
                "beats": [
                    {"at": 0.0, "action": "Suhe draws a steel blade with a cold glint"},
                    {"at": 4.2, "action": "The porcelain wine cup shatters on the stone floor"},
                    {"at": 7.5, "action": "Shen looks straight into the lens with a chilling revelation"},
                ],
            },
        ]
        starts = [0.0, 10.0]
        durs = [10.0, 10.0]
        existing = [{"type": "paper_rustle", "file": "", "time_sec": 0.2, "gain": 0.6}]
        inferred = sfx_mod.infer_beat_impact_sfx_timeline(
            shots, starts, durs, existing_cues=existing, ending_style="auto",
        )
        types_found = [c["type"] for c in inferred]
        assert "desk_slam" in types_found, types_found
        assert "door_burst" in types_found, types_found
        assert "sword_draw" in types_found, types_found
        assert "glass_shatter" in types_found, types_found
        assert "end_slam" in types_found, types_found
        # 已有 0.2s 处的 paper_rustle 不应重复生成
        assert not any(c["type"] == "paper_rustle" and abs(c["time_sec"] - 0.2) < 1.2 for c in inferred), inferred
        # 相邻自动音效间隔 >= 2.0s
        times = [float(c["time_sec"]) for c in inferred]
        for a, b in zip(times, times[1:]):
            assert b - a >= 1.99, f"相邻音效间距过密: {inferred}"

        # 真实合成整条 Foley 音轨
        foley_m4a = sfx_mod.build_foley_track(ff, inferred, 20.0, td_p / "_foley.m4a", sfx_dir)
        assert foley_m4a and foley_m4a.is_file() and float(vid.probe_duration(foley_m4a, ff, fp) or 0) >= 19.5

        # 1c) 反转前音乐抽空（Audio Vacuum）：真实 FFmpeg 跑连续正弦波验证真空区骤降 >16dB 且爆点回升
        vac_pts = vid.infer_bgm_vacuum_points(shots, starts, durs)
        assert vac_pts == [17.5], f"应识别第 2 场 twist 末拍爆点 17.5s: {vac_pts}"
        flt = vid.build_emotion_bgm_filter(
            [4.0, 4.0], ["tension", "twist"], vacuum_points=[4.0], vacuum_sec=0.75, vacuum_gain=0.04,
        )
        assert flt and "between(t," in flt and "0.040" in flt, flt

        raw_tone = td_p / "bgm_flat.wav"
        shaped_tone = td_p / "bgm_vac.wav"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=8.0",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(raw_tone),
        ])
        vid.run([
            ff, "-y", "-v", "error", "-i", str(raw_tone), "-af", flt,
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(shaped_tone),
        ])

        def _window_db(st: float, du: float) -> float:
            seg_w = td_p / f"w_{st:.2f}.wav"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{st:.3f}", "-t", f"{du:.3f}", "-i", str(shaped_tone), "-c:a", "pcm_s16le", str(seg_w)])
            v = vid.probe_mean_volume_db(ff, seg_w)
            assert v is not None
            return v

        db_before = _window_db(1.5, 1.0)
        db_vacuum = _window_db(3.40, 0.45)  # 4.0s 前 0.75s 抽空核心区 [3.33, 3.94]
        db_surge = _window_db(4.05, 0.35)   # 4.0s 爆发瞬起区
        assert db_before - db_vacuum >= 16.0, f"抽空区音量下降不足: before={db_before}dB vacuum={db_vacuum}dB"
        assert db_surge - db_vacuum >= 18.0, f"爆发区回升不足: surge={db_surge}dB vacuum={db_vacuum}dB"
        assert db_surge > db_before + 1.0, f"爆点瞬起应高于前期铺垫: surge={db_surge}dB before={db_before}dB"
    print("[PASS] 1) 反转前音乐抽空(真实衰减>16dB+爆点推起)与动作音效自动卡点全通")


def test_2_smash_black_ending_and_breath_pads() -> None:
    # 2a) 悬念硬切砸黑 vs 温情淡出判定
    vf_c, af_c, mode_c = vid.resolve_ending_fade("auto", ["setup", "tension", "twist"])
    assert mode_c == "smash_black" and vf_c <= 0.10 and af_c <= 0.40, (vf_c, af_c, mode_c)

    vf_w, af_w, mode_w = vid.resolve_ending_fade("auto", ["setup", "tension", "warm"])
    assert mode_w == "fade" and vf_w >= 0.60 and af_w >= 1.0, (vf_w, af_w, mode_w)

    vf_o, af_o, mode_o = vid.resolve_ending_fade("smash_black", ["warm"])
    assert mode_o == "smash_black" and vf_o <= 0.10, (vf_o, af_o, mode_o)

    vf_f, af_f, mode_f = vid.resolve_ending_fade("fade", ["climax"])
    assert mode_f == "fade" and vf_f >= 0.60, (vf_f, af_f, mode_f)

    # 2b) 情绪自适应呼吸留白裁边参数
    lead_rev, tail_rev = vid.resolve_trim_breath_pads("reveal")
    lead_warm, tail_warm = vid.resolve_trim_breath_pads("warm")
    lead_conf, tail_conf = vid.resolve_trim_breath_pads("confrontation")
    assert lead_rev >= 0.40 and tail_rev >= 0.40
    assert lead_warm >= 0.40 and tail_warm >= 0.40
    assert lead_conf <= 0.20 and tail_conf <= 0.22
    assert lead_rev > lead_conf and tail_rev > tail_conf

    # 2c) 真实 FFmpeg finalize 走 smash_black 快速收口成片有效
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v53_end_") as td:
        td_p = Path(td)
        v_in = td_p / "cat.mp4"
        a_in = td_p / "aud.m4a"
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x2a3b4c:size=160x288:rate=24:duration=2.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(v_in),
        ])
        vid.run([
            ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=320:duration=2.0",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(a_in),
        ])
        out = vid.finalize(
            ff, td_p, v_in.name, "smash_out.mp4",
            native_audio=a_in.name, total=2.0,
            fade_out=af_c, video_fade_out=vf_c,
            crf=23, preset="ultrafast", threads=2,
            film_finish=False, loudnorm=False,
        )
        assert out.is_file() and vid.mp4_valid(out, ff, fp)
    print("[PASS] 2) 悬念硬切砸黑收口与情绪自适应呼吸留白全通")


def test_3_lighting_geography_lock_and_action_prop_guards() -> None:
    # 3a) 3D 光源方位地理锁自动推导
    g_lamp = cine.infer_lighting_geography("dim Han timber chamber with flickering oil lamp")
    g_desert = cine.infer_lighting_geography("sunlit Gobi desert courtyard at dusk")
    g_office = cine.infer_lighting_geography("bright modern glass office by floor-to-ceiling window")
    g_neon = cine.infer_lighting_geography("rainy night alley with neon streetlamp")
    assert "lamp" in g_lamp.lower() and "camera-left" in g_lamp.lower(), g_lamp
    assert "daylight" in g_desert.lower() and "camera-left" in g_desert.lower(), g_desert
    assert "window" in g_office.lower() and "camera-left" in g_office.lower(), g_office
    assert "neon" in g_neon.lower() and "camera-left" in g_neon.lower(), g_neon

    # 3b) 带字信物与复杂动作检测 + 长打斗预警审计
    scene_shot = {
        "idx": 3,
        "length": 311,
        "refs": ["shen", "zhao"],
        "cast_names": {"shen": "Shen Ming", "zhao": "Zhao"},
        "location": "Han timber office with warm oil lamp on wooden desk",
        "lighting": "warm practical lamp lighting",
        "beats": [
            {
                "at": 0.0, "scale": "medium", "speaker": "shen",
                "camera": "50mm locked-off tripod medium shot with zero forward push-in",
                "action": "{shen} lifts the sealed bamboo slip and official bronze seal steady under the lamp.",
                "line": "账册上少了一百石军粮。",
            },
            {
                "at": 4.0, "scale": "medium", "speaker": "zhao",
                "camera": "35mm lateral truck right at constant distance with zero push-in",
                "action": "{zhao} draws his steel sword and lunges to grab {shen}'s wrist across the desk.",
                "line": "你敢翻旧账？",
            },
            {
                "at": 10.5, "scale": "closeup", "speaker": "shen",
                "camera": "85mm locked-off close-up holding stationary camera distance",
                "action": "{shen} stands composed, eyeing {zhao} calmly.",
                "line": "账不是我翻的。",
            },
        ],
    }
    assert cine.detect_text_prop_beats(scene_shot) == [1]
    assert cine.detect_complex_physical_action(scene_shot) == [2]
    audit = cine.audit_action_and_prop_safety([scene_shot])
    assert audit["passed"] is False and len(audit["warnings"]) == 1, audit  # 4.0s -> 10.5s = 6.5s > 5.5s

    # 3c) build_multishot_scene_prompt 与 build_cinema_h3_prompt 精准注入且不污染普通拍
    ms_prompt = cine.build_multishot_scene_prompt(scene_shot)
    assert "Consistent lighting:" in ms_prompt, ms_prompt
    assert "Hero prop stability" in ms_prompt, ms_prompt
    assert "Keep crisp distinct hands and rigid straight prop geometry" in ms_prompt, ms_prompt
    # 普通第 3 拍（无带字信物也无打斗）不应冗余注入道具/打斗守卫
    shot3_part = ms_prompt.split("[Shot 3]")[1]
    assert "Hero prop stability" not in shot3_part and "Keep crisp distinct hands" not in shot3_part, shot3_part

    # 自定义 light_geography 优先采用
    custom_geo = "custom 3D key light strictly from camera-right high window, soft fill on camera-left"
    single_prompt = cine.build_cinema_h3_prompt({
        "idx": 1, "location": "modern studio", "light_geography": custom_geo,
        "action": "She holds a signed contract steady in frame.", "line": "签字吧。",
    })
    assert custom_geo in single_prompt and "Hero prop stability" in single_prompt, single_prompt
    print("[PASS] 3) 3D 场景光源地理锁、带字信物防乱码与复杂动作遮丑快切审计全通")


def test_4_scene_acoustic_space_real_ffmpeg() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert audio_post.infer_scene_acoustic_space("疏勒官仓大殿") == "hall_reverb"
    assert audio_post.infer_scene_acoustic_space("Gobi desert courtyard", "gusty sand wind") == "outdoor_wind"
    assert audio_post.infer_scene_acoustic_space("narrow wooden carriage interior") == "tight_cabin"
    assert audio_post.infer_scene_acoustic_space("悬泉置官房书房") == "indoor_room"
    assert audio_post.infer_scene_acoustic_space("现代客厅茶室") == "warm_living_room"
    assert audio_post.infer_scene_acoustic_space("", "", explicit_space="car_interior") == "tight_cabin"
    assert audio_post.infer_scene_acoustic_space("") == "dry"

    with tempfile.TemporaryDirectory(prefix="filmkit_v53_ac_") as td:
        td_p = Path(td)
        src_mp4 = td_p / "seg.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=black:size=128x128:rate=24:duration=1.5",
            "-f", "lavfi", "-i", "sine=frequency=420:duration=1.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", str(src_mp4),
        ])
        for sp in ("hall_reverb", "outdoor_wind", "tight_cabin", "indoor_room", "warm_living_room"):
            out_a = td_p / f"ac_{sp}.m4a"
            res = audio_post.apply_scene_acoustic_space(ff, src_mp4, out_a, sp, ffprobe=fp)
            assert res["applied"] is True and out_a.is_file() and float(vid.probe_duration(out_a, ff, fp) or 0) >= 1.4, (sp, res)
        dry_res = audio_post.apply_scene_acoustic_space(ff, src_mp4, td_p / "ac_dry.m4a", "dry", ffprobe=fp)
        assert dry_res["applied"] is False and dry_res["space"] == "dry"
    print("[PASS] 4) 逐场景声学空间混响推导与真实 FFmpeg 五档声场滤波全通")


def test_5_multi_character_lora_discovery_and_harvest_plan() -> None:
    with tempfile.TemporaryDirectory(prefix="filmkit_v53_lora_") as td:
        td_p = Path(td)
        ld = td_p / "_loras"
        ld.mkdir()
        (ld / "xqz_shen_h3_r16.safetensors").write_bytes(b"0" * 64)
        (ld / "xqz_suhe_h3_r16.safetensors").write_bytes(b"0" * 64)
        (ld / "xqz_kang_h3_r16.safetensors").write_bytes(b"0" * 64)

        discovered = lorebook.discover_character_loras("xuanquan_zhi", ["shen", "suhe", "kang", "unknown"], loras_dir=ld)
        assert set(discovered.keys()) == {"shen", "suhe", "kang"}, discovered
        assert discovered["suhe"][0] == "xqz_suhe_h3_r16.safetensors"
        assert discovered["kang"][0] == "xqz_kang_h3_r16.safetensors"

        # 跨项目同名角色键（如现代剧 day30_deed_reversal 也有 shen=沈知意）严禁误挂古装剧 xqz_shen LoRA
        other_proj = lorebook.discover_character_loras("day30_deed_reversal", ["shen", "lu", "lin"], loras_dir=ld)
        assert other_proj == {}, f"跨项目 LoRA 串剧污染: {other_proj}"

        # 构建多集已成片假目录并检验毫秒级只读采集规划器
        ep1 = td_p / "xqz_ep01"
        ep2 = td_p / "xqz_ep02"
        for ep_i, ep_d in enumerate((ep1, ep2), 1):
            raw = ep_d / "clips_raw"
            raw.mkdir(parents=True)
            for s_i in range(1, 5):
                (raw / f"shot_{s_i:02d}_raw.mp4").write_bytes(b"MP4")
                meta = {
                    "shot": s_i,
                    "identity": {
                        "per_beat": [
                            {"beat": 1, "key": "suhe", "mean": 0.78 + 0.01 * s_i, "presence": 0.92, "start": 0.0, "end": 4.0},
                            {"beat": 2, "key": "kang", "mean": 0.75 if ep_i == 1 else 0.62, "presence": 0.88, "start": 4.0, "end": 8.0},
                        ],
                    },
                }
                (raw / f"shot_{s_i:02d}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

        plan = hlt.build_cast_lora_harvest_plan([ep1, ep2], min_sim=0.72, min_clips_ready=6, project_prefix="xqz")
        assert plan["ready_characters"] == ["suhe"], plan
        assert plan["characters"]["suhe"]["status"] == "ready_to_train"
        assert plan["characters"]["suhe"]["eligible_clips"] == 8
        assert plan["characters"]["suhe"]["recommended_lora"] == "xqz_suhe_h3_r16.safetensors"
        assert plan["characters"]["kang"]["status"] == "collecting"
        assert plan["characters"]["kang"]["eligible_clips"] == 4
    print("[PASS] 5) 多角色高频配角 LoRA 自动发现与已成片高速采集规划器全通")


def test_6_filmspec_v53_defaults_and_overrides() -> None:
    mod = types.SimpleNamespace(
        FILM_SLUG="demo_v53",
        FILM_TITLE="v5.3 测试片",
        SHOTS=[{"idx": 1, "line": "测试", "emotion": "twist"}],
        REF_FILES={},
        h3_prompt=lambda *_a, **_k: "prompt",
    )
    spec_def = prod.FilmSpec.from_module(mod)
    assert spec_def.ending_style == "fade"
    assert spec_def.auto_impact_sfx is False
    assert spec_def.audio_vacuum is False
    assert spec_def.acoustic_space_match is False

    mod_ov = types.SimpleNamespace(
        FILM_SLUG="demo_v53_ov",
        FILM_TITLE="v5.3 覆盖测试",
        SHOTS=[{"idx": 1, "line": "测试", "emotion": "twist"}],
        REF_FILES={},
        h3_prompt=lambda *_a, **_k: "prompt",
        ENDING_STYLE="smash_black",
        AUTO_IMPACT_SFX=True,
        AUDIO_VACUUM=True,
        ACOUSTIC_SPACE_MATCH=True,
    )
    spec_ov = prod.FilmSpec.from_module(mod_ov)
    assert spec_ov.ending_style == "smash_black"
    assert spec_ov.auto_impact_sfx is True
    assert spec_ov.audio_vacuum is True
    assert spec_ov.acoustic_space_match is True
    print("[PASS] 6) FilmSpec v5.3 四项默认开关与脚本覆写全通")


if __name__ == "__main__":
    test_1_audio_vacuum_and_impact_sfx_real_ffmpeg()
    test_2_smash_black_ending_and_breath_pads()
    test_3_lighting_geography_lock_and_action_prop_guards()
    test_4_scene_acoustic_space_real_ffmpeg()
    test_5_multi_character_lora_discovery_and_harvest_plan()
    test_6_filmspec_v53_defaults_and_overrides()
    print("\nALL v5.3.0 CINEMA SOUND/LIGHTING/PROPS/LORA TESTS PASSED!")
