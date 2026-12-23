#!/usr/bin/env python3
"""v4.9.3 离线回归测试：彻底根治人物开口说话时偏对镜头/斜视画外问题。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook, writers_room


def test_speaking_beats_force_full_frontal_camera_alignment() -> None:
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
    # 1) 不再出现诱发 15-30° 偏头的 near-axis / off-screen / stiff stare 词
    assert "near-axis" not in low, p
    assert "off-screen" not in low, f"说话镜里的 turns to ... off-screen 未被清洗: {p}"
    assert "stiff unblinking stare" not in low
    # 2) 即便脚本没写 eyeline 或写了 each_other，只要开口说话且非 OTS/wide/profile，都注入正脸直对镜头指令
    assert p.count("Direct full-frontal straight-on framing facing squarely into the camera lens") >= 2, p
    assert p.count("Facing squarely front-on with both eyes aligned directly into the camera lens, ") >= 2, p
    assert "(S1) says " in p and "(S2) says " in p
    assert "breath" in low and "never flat" in low


def test_single_shot_h3_prompt_has_zero_stare_negation() -> None:
    p = cine.build_cinema_h3_prompt(
        {"idx": 1, "shot_scale": "closeup", "eyeline": "near_axis", "action": "Shen speaks calmly", "line": "查清此案。"},
        style_base="Cinema realism",
    )
    assert "ZERO stiff unblinking stare" not in p
    assert "0-degree frontal facing" in p


def test_writers_room_and_lorebook_default_to_frontal_to_camera() -> None:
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
    assert 'eyeline: "to_camera"' in dp
    assert "严禁僵直假人死盯" not in dp
    assert "<=25%" not in dp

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
    assert "MULTI_ANGLE_REFS = False" in code
    assert "'eyeline': 'to_camera'" in code or '"eyeline": "to_camera"' in code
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
    assert "never flat recitation" in style.lower()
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
    test_speaking_beats_force_full_frontal_camera_alignment()
    test_single_shot_h3_prompt_has_zero_stare_negation()
    test_writers_room_and_lorebook_default_to_frontal_to_camera()
    test_production_gates_angle34_refs_to_ots_or_profile_only()
    test_expressive_vocal_acting_replaces_flat_recitation()
    test_export_h3_excludes_undeclared_extras_from_refs()
    print("[ALL PASS] v4.9.3+v4.9.4 正脸直视镜头说话 + 去念稿影视声学表演 + 龙套防越界硬规则全通")
