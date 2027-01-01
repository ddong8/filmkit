"""离线核对：分镜到制片脚本、提示词和镜间依赖。"""
from __future__ import annotations

import ast

import pytest

from filmkit import cinematography as cine
from filmkit.lorebook import export_h3_production_script


def _export(beats, *, focused=True, **options):
    scene = {
        "cast": ["沈知意", "陆景川"], "location": "签约厅", "sound": "整场摔包声",
        "beats": beats, **options,
    }
    src, _ = export_h3_production_script(
        {"director_spec": {"h3_scenes": [scene]}},
        project_slug="drama", project_name="剧集", episode_num=1,
        characters=[{"name": "沈知意", "ref_key": "shen"}, {"name": "陆景川", "ref_key": "lu"}],
        shot_granularity="focused_shots" if focused else "multishot_scenes",
    )
    return next(ast.literal_eval(node.value) for node in ast.parse(src).body
                if isinstance(node, ast.AnnAssign) and node.target.id == "_RAW_SHOTS")


@pytest.mark.parametrize("focused", [True, False])
def test_complete_lines_with_breath_and_stable_shot_ids(focused):
    lines = ["你苦等的宏泰买方就是我，你公司的银行债权，我一块钱收了。",
             "至于那八十万对公刷卡属职务侵占，这只包按律全额追缴。"]
    shots = _export([{"speaker": "沈知意", "line": line} for line in lines], focused=focused)
    assert [cine.scene_line_text(s) for s in shots] == lines
    assert len({s["scene_id"] for s in shots}) == 2
    assert len({s["continuity_id"] for s in shots}) == 1
    assert [s["beats"][0]["source_beat_idx"] for s in shots] == [1, 2]
    cps = 3.2 if focused else 2.4
    for shot, line in zip(shots, lines):
        assert shot["length"] <= 362 and (shot["length"] - 5) % 17 == 0
        assert shot["length"] / 24 >= cine.count_spoken_cn_chars(line) / cps + 0.55
        old = {**shot, "length": 175, "_audio_speakers": ["shen"]}
        prompt = cine.build_multishot_scene_prompt(old)
        assert "2.0-2.5" not in prompt and "<d>[Chinese]" in prompt
        assert old["length"] == 175


def test_long_single_beat_never_silently_clips():
    line = "甲" * 55
    shot, = _export([{"speaker": "沈知意", "line": line}])
    assert shot["context_windows"] and 362 < shot["length"] <= 719
    assert cine.scene_line_text(shot) == line
    with pytest.raises(ValueError, match="完整句"):
        _export([{"speaker": "沈知意", "line": line}], context_windows=False)
    with pytest.raises(ValueError, match="完整句"):
        _export([{"speaker": "沈知意", "line": line * 2}])


def test_directed_reaction_insert_and_sound_do_not_leak():
    beats = [
        {"speaker": "沈知意", "line": "这枚章是你盖的？", "listener": "陆景川", "scale": "ots",
         "reaction": "手停在半空", "sound": "纸张翻动", "prop_state": "红印朝上"},
        {"no_face": True, "focus": "陆景川", "scale": "extreme_closeup", "action": "手伸向协议",
         "sound": "笔尖轻响", "prop_state": "笔尖压在红印旁", "must_show_events": ["合同被按住"]},
        {"focus": "陆景川", "scale": "closeup", "reaction_cut": False, "action": "松开手指"},
    ]
    first, insert, last = _export(beats)
    assert first["refs"] == ["shen", "lu"] and first["beats"][0]["listener"] == "lu"
    assert first["sound"] == "纸张翻动" and insert["sound"] == "笔尖轻响" and "摔包声" not in last["sound"]
    assert insert["must_show_events"] == ["合同被按住"] and "must_show_events" not in first
    assert insert["no_face"] and not insert["refs"] and insert["reaction_cut"]
    assert not last["reaction_cut"] and last["previous_prop_state"] == "笔尖压在红印旁"
    reaction, = _export([{**beats[2], "reaction_cut": True, "reaction_duration": 1.8}])
    assert reaction["reaction_duration"] == 1.8
    p1 = cine.build_multishot_scene_prompt(first)
    assert "over-the-shoulder" in p1.lower() and "手停在半空" in p1 and "both eyes aligned" not in p1
    p2 = cine.build_multishot_scene_prompt(insert)
    assert "Macro detail shot" in p2 and "红印朝上" in p2 and "笔尖压在红印旁" in p2
    assert "front-facing framing" not in p2 and "纸张翻动" not in p2
    whole, = _export(beats, focused=False)
    prompt = cine.build_multishot_scene_prompt(whole)
    assert prompt.count("纸张翻动") == prompt.count("笔尖轻响") == 1 and "摔包声" not in prompt
    assert whole["must_show_events"] == ["合同被按住"]


def test_tail_only_for_continuing_actions_same_axis():
    beat = {"speaker": "沈知意", "scale": "medium", "camera": "Locked-off eye level",
            "action": "沈知意落笔", "line": "我签就是了。"}
    continued = {**beat, "continue_action": True, "action": "笔尖停住"}
    first, second = _export([beat, continued])
    assert first["chain_tail_frames"] == 0 and second["chain_tail_frames"] == 5
    # v6.3：有脸对白镜的锁机位改写成有动机运镜，机位其余描述保留
    first_prompt = cine.build_multishot_scene_prompt(first)
    assert "Eye level" in first_prompt and "Locked-off" not in first_prompt
    for override in ({"speaker": "陆景川"}, {"scale": "ots"}, {"scale": "closeup"},
                     {"chain_tail": False}, {"continue_action": False}, {"chain_tail_frames": 0},
                     {"break_continuity": True}, {"no_face": True}):
        assert _export([beat, {**continued, **override}])[1]["chain_tail_frames"] == 0


def test_legacy_focused_sounds_and_empty_cast_graph():
    from filmkit.graphs import h3_reference_graph

    shot = {"scene_id": "drama_ep04_s05_b04", "refs": [], "length": 124, "sound": "shoe heels running away",
            "beats": [{"at": 0, "scale": "extreme_closeup", "no_face": True, "action": "paper on the table"}]}
    prompt = cine.build_multishot_scene_prompt(shot)
    assert "shoe heels" not in prompt and "visible movement" in prompt
    shot["beats"][0]["sound"] = "paper rustles"
    assert "paper rustles" in cine.build_multishot_scene_prompt(shot)
    graph = h3_reference_graph(
        {"width": 768, "height": 1344, "fps": 24, "steps": 20},
        {"diffusion": "d", "encoder": "e", "video_vae": "v", "audio_vae": "a"},
        prompt, 42, shot["length"], shot["refs"], "test",
    )
    assert "5" in graph and not any(node["class_type"] == "LoadImage" for node in graph.values())


def test_existing_prop_references_scoped_to_project(tmp_path):
    import cv2
    import numpy as np

    from filmkit.lorebook import resolve_prop_assets

    previous = tmp_path / "films" / "deed_ep03"
    assets = previous / "assets"
    assets.mkdir(parents=True)
    pixels = np.random.default_rng(42).integers(0, 256, (192, 192, 3), dtype=np.uint8)
    assert cv2.imwrite(str(assets / "prop_seal.jpg"), pixels)
    (assets / "prop_paper.jpg").write_bytes(b"wrong format" * 1300)
    props = {"seal": "印章", "paper": "协议", "../other": "非法路径"}
    assert not resolve_prop_assets(tmp_path, "other", [previous], props)
    assert list(resolve_prop_assets(tmp_path, "deed", [previous], props)) == ["seal"]
    shot, = _export([{"no_face": True, "prop_refs": ["seal", "shen", "../other"], "action": "印章"}])
    assert shot["prop_refs"] == ["seal"]
