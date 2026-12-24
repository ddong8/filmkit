#!/usr/bin/env python3
"""v5.11 离线回归测试：自然影视 180 度对话视线 + 禁止强制盯镜头与正则删改侧拍 + 高信噪比精简提示词。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook, writers_room


def test_speaking_beats_preserve_natural_cinema_eyelines_and_blocking() -> None:
    shot = {
        "idx": 1,
        "refs": ["shen", "zhao"],
        "cast_names": {"shen": "Shen Gui", "zhao": "Zhao Hu"},
        "voices": {"shen": "calm deep Mandarin voice", "zhao": "earnest young Mandarin voice"},
        "location": "Dunhuang Xuanquan courier post hall",
        "lighting": "warm golden sunlight",
        "beats": [
            {
                "at": 0.0,
                "speaker": "zhao",
                "focus": "zhao",
                "eyeline": "off_right",
                "camera": "Chest-up close-up of {zhao}",
                "action": "{zhao} glances down at the seal, then turns to his magistrate off-screen, anxious",
                "line": "啬夫，印泥都不假！",
                "tone": "urgent",
            },
            {
                "at": 4.5,
                "speaker": "shen",
                "focus": "shen",
                "scale": "medium",
                "eyeline": "each_other",
                "camera": "50mm medium shot of {shen}",
                "action": "{shen} lifts the bronze knife calmly",
                "line": "敦煌封泥干得快，这泥怎么还潮着？",
                "tone": "calm, sharp",
            },
            {
                "at": 9.0,
                "no_face": True,
                "scale": "extreme_closeup",
                "camera": "100mm macro insert on clay seal",
                "action": "bronze knife cracks the seal",
            },
        ],
    }
    p = cine.build_multishot_scene_prompt(shot)
    low = p.lower()
    # 1) 不再强制把全剧所有说话镜焊死成“0度正脸盯镜头”，也不再用正则暴力篡改剧本里的转头/画外调度
    assert "0-degree frontal" not in low, p
    assert "squarely into the camera lens" not in low, p
    assert "facing squarely front-on" not in low, p
    assert "turns to his magistrate off-screen" in p, p
    assert "screen-right at their scene partner" in low, p
    assert "look directly at each other" in low, p
    assert "(S1) says " in p and "(S2) says " in p
    assert "breath" in low


def test_single_shot_h3_prompt_uses_natural_eyeline_and_clean_acting() -> None:
    p = cine.build_cinema_h3_prompt(
        {"idx": 1, "shot_scale": "closeup", "eyeline": "near_axis", "action": "Shen speaks calmly", "line": "查清此案。"},
        style_base="Cinema realism",
    )
    assert "ZERO stiff unblinking stare" not in p
    assert "0-degree frontal facing" not in p
    assert "zero artificial O-shaped mouth" not in p
    assert "off-camera scene partner" in p.lower()


def test_writers_room_and_lorebook_default_to_natural_180_eyelines() -> None:
    dp = writers_room._build_director_prompt(
        locked_draft={"title": "测试", "scenes": []},
        characters=[{"name": "沈归", "look": "汉代驿长"}],
        output_format="h3_scenes",
        engine="h3",
        aspect="vertical",
        num_shots=4,
        preset="live_action_drama",
        continuity_summary="",
    )
    assert "180 度视线轴线" in dp
    assert "严禁把整部剧拍成全员盯着镜头播报" in dp

    code, _ = lorebook.export_h3_production_script(
        {
            "episode_title": "双节对堂",
            "overall_score": 90,
            "director_spec": {
                "style": "Cinema realism",
                "h3_scenes": [{
                    "idx": 1,
                    "length": 277,
                    "location": "Courier hall",
                    "cast": ["沈归", "陆正使"],
                    "beats": [{"at": 0.0, "speaker": "沈归", "focus": "沈归", "scale": "closeup", "camera": "85mm closeup", "action": "speaks", "line": "请验汉节。"}],
                }],
            },
        },
        project_slug="xuanquan_zhi",
        project_name="悬泉置",
        episode_num=11,
        characters=[
            {"name": "沈归", "ref_key": "shen", "look": "Han clerk"},
            {"name": "陆正使", "ref_key": "lu", "look": "Han envoy"},
        ],
    )
    assert "MULTI_ANGLE_REFS = True" in code
    assert "'eyeline': 'to_camera'" not in code and '"eyeline": "to_camera"' not in code
    assert '"lu": "陆正使"' in code


def test_production_gates_angle34_refs_to_ots_or_profile_only() -> None:
    src = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert "_scene_needs_side_ref" in src


def test_expressive_vocal_acting_replaces_flat_recitation() -> None:
    prep, style, vs = cine._compile_expressive_vocal_direction(
        "icy, razor-sharp",
        "deep, calm, measured voice speaking crisp standard Mainland Mandarin with unhurried understated authority",
    )
    assert "exhale" in prep.lower()
    assert "sharp emphasis" in style.lower()
    for flat_w in ("unhurried", "understated", "measured", "crisp standard"):
        assert flat_w not in vs.lower(), vs

    prep_ang, style_ang, _ = cine._compile_expressive_vocal_direction("furious, barked", "booming voice")
    assert "intake of breath" in prep_ang.lower() and "explosive pitch spikes" in style_ang.lower()

    dp_dlg = writers_room._build_dialogue_prompt(
        architect_plan={"title": "测试", "scenes": []},
        characters=[{"name": "沈归"}],
        story_ledger={},
    )
    assert "反平淡与去念稿铁律" in dp_dlg and "具体声学表演指示" in dp_dlg


def test_export_h3_excludes_undeclared_extras_from_refs() -> None:
    code, _ = lorebook.export_h3_production_script(
        {
            "episode_title": "袖底毒信",
            "overall_score": 88,
            "director_spec": {
                "style": "Cinema realism",
                "h3_scenes": [{
                    "idx": 1,
                    "length": 277,
                    "location": "Courtyard",
                    "cast": ["沈归", "随行书佐"],
                    "beats": [
                        {"at": 0.0, "speaker": "沈归", "focus": "沈归", "scale": "closeup", "camera": "50mm", "action": "speaks", "line": "褪右袖！"},
                        {"at": 4.0, "speaker": "随行书佐", "focus": "随行书佐", "scale": "closeup", "camera": "50mm", "action": "retorts", "line": "岂容小吏羞辱？"},
                    ],
                }],
            },
        },
        project_slug="xuanquan_zhi",
        project_name="悬泉置",
        episode_num=14,
        characters=[{"name": "沈归", "ref_key": "shen", "look": "Han clerk"}],
    )
    assert "_REF_KEYS = ['shen']" in code, code
    assert "'refs': ['shen']" in code or '"refs": ["shen"]' in code, code
    assert "'no_face': True" in code, code
    # 关键：确认导出的 Python 脚本能被合法编译且不含裸 JSON true/false 导致的 NameError
    ns: dict[str, object] = {"__file__": str(ROOT / "scripts" / "productions" / "test_ep14.py")}
    exec(compile(code, "<test_ep14>", "exec"), ns)
    assert ns["SHOTS"][0]["refs"] == ["shen"]
    assert ns["SHOTS"][0]["beats"][1]["no_face"] is True


if __name__ == "__main__":
    test_speaking_beats_preserve_natural_cinema_eyelines_and_blocking()
    test_single_shot_h3_prompt_uses_natural_eyeline_and_clean_acting()
    test_writers_room_and_lorebook_default_to_natural_180_eyelines()
    test_production_gates_angle34_refs_to_ots_or_profile_only()
    test_expressive_vocal_acting_replaces_flat_recitation()
    test_export_h3_excludes_undeclared_extras_from_refs()
    print("[ALL PASS] v5.11 自然影视多视角视线 + 精简正向提示词 + 去念稿表演回归全通")
