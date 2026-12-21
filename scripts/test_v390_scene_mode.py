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
    assert "never into the camera lens" in p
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


if __name__ == "__main__":
    test_multishot_prompt_and_normalize()
    test_scene_judge_and_reroll()
    test_ref2va_graph_multi_audio_scene_ref()
    print("=== ALL v3.9.0 SCENE MODE TESTS PASSED ===")
