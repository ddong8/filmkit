"""用同一场戏检查独白复审、反应时机、改词和摄影指令的一致性。"""

from copy import deepcopy

from filmkit import cinematography as cine
from filmkit import writers_room as wr


def _scene():
    return {
        "scene_idx": 4, "emotion": "reveal", "location": "签约厅", "cast": ["沈", "陆"],
        "duel": ["沈", "陆"], "twist": "买方现身",
        "beats": [
            {"speaker": "沈", "action": "按住协议", "line": "你看这份合同上的公章，去年就已经作废了。"},
            {"speaker": "沈", "action": "递出凭证", "line": "你替她刷的八十万，走的也是公司账户。"},
            {"speaker": "沈", "action": "举起文件", "line": "你苦等的买方就是我，债权我一块钱收了。"},
            {"focus": "陆", "action": "松开手里的纸", "line": "", "reaction_cut": True},
        ],
    }


def test_one_actor_gets_structural_review_even_without_another_speaker():
    for lines in (["这次我改主意了。"] * 6, ["甲" * 40]):
        draft = {"scenes": [{"scene_idx": 1, "cast": ["沈"], "beats": [
            {"speaker": "沈", "line": line, "physical_tell": "按住文件"} for line in lines
        ]}]}
        findings = wr.audit_narrative_watchability(draft)
        assert any(f.get("code") in ("unbroken_dialogue", "long_monologue") for f in findings)
        assert wr._needs_structural_revision({"findings": findings})
        shots = wr._draft_to_fallback_shots(draft, output_format="studio_shots")["shots"]
        assert all(s["cast"] == ["沈"] and not s["listener"] for s in shots)


def test_final_reaction_cannot_hide_three_long_lines():
    original = _scene()
    draft = {"scenes": [original]}
    findings = wr.audit_narrative_watchability(draft)
    assert any(f.get("code") == "long_monologue" and f["scene_idx"] == 4 for f in findings)
    for proposal in (None, {"h3_scenes": [deepcopy(original)]}):
        result = wr._finalize_direction(draft, proposal, "h3_scenes")
        beats = result["h3_scenes"][0]["beats"]
        assert [b["line"] for b in beats if b["line"]] == [b["line"] for b in original["beats"][:3]]
        assert len(beats) == 5 and [b["focus"] for b in beats if b["reaction_cut"]] == ["陆", "陆"]
        assert beats[1]["reaction_cut"] and "hand" in beats[1]["action"]
        assert beats[1]["at"] < beats[2]["at"] < beats[3]["at"] < beats[4]["at"]
        assert beats[-1]["action"] == "松开手里的纸"
        assert {b["scale"] for b in beats} >= {"medium", "closeup", "two_shot"}
        assert not wr.audit_narrative_watchability({"scenes": result["h3_scenes"]})
    assert original == _scene()


def test_no_duplicate_reaction_or_interruption_of_director_marks():
    for mark in ({"continue_action": True}, {"break_continuity": True}, {"chain_tail": True}):
        scene = _scene()
        scene["beats"][1].update(mark)
        assert len(wr._stage_scene(scene, {}, 4)["beats"]) == 4
    scene = _scene()
    scene["reaction_cut"] = False
    assert len(wr._stage_scene(scene, {}, 4)["beats"]) == 4
    scene = _scene()
    scene["beats"][0].update({"listener": "陆", "reaction": "手停在半空"})
    assert len(wr._stage_scene(scene, {}, 4)["beats"]) == 4
    assert not wr.audit_narrative_watchability({"scenes": [scene]})


def test_camera_rewrite_survives_structured_fields_and_studio_roundtrip():
    source = _scene()
    for b in source["beats"]:
        b.update(scale="medium", camera="50mm, the camera pushes in deliberately with small amplitude",
                 motion="dolly_in", camera_move="push_in")
    source["beats"][0]["must_show_events"] = ["协议被按住"]
    fixed = cine.enforce_camera_choreography([source])
    assert cine.audit_camera_choreography(fixed)["push_in_count"] == 1
    assert sum("camera pushes in" in b["camera"] for b in fixed[0]["beats"]) == 1
    rows = wr.h3_scenes_to_studio(fixed)
    assert sum(s["motion"] == "dolly_in" for s in rows) == 1
    rows[0].update(dialogue="陆：谁说的？", line="旧台词", focus="沈", speaker="沈")
    rows[1].update(dialogue="", line="被删掉的台词")
    back = wr.studio_shots_to_scenes(rows, {"scenes": [source]})
    assert cine.audit_camera_choreography(back)["push_in_count"] == 1
    first, deleted = back[0]["beats"][:2]
    assert back[0]["location"] == "签约厅" and back[0]["idx"] == 4
    assert first["speaker"] == first["focus"] == "陆" and first["line"] == "谁说的？"
    assert first["must_show_events"] == ["协议被按住"] and first["action"] == "按住协议"
    assert not deleted["speaker"] and not deleted["line"]


def test_stable_frame_does_not_override_intentional_movement():
    shot = {"refs": ["沈"], "beats": [
        {"speaker": "沈", "line": "我说的。", "scale": "closeup", "camera": "locked-off tripod", "lock_camera": True},
    ]}
    prompt = cine.build_multishot_scene_prompt(shot)
    # v6.3：有脸镜头只有显式 lock_camera 才保留锁机位原文
    assert "locked-off tripod" in prompt and "both eyes aligned" not in prompt
    shot["beats"][0]["camera"] = "camera pulls steadily backward"
    assert "camera pulls steadily backward" in cine.build_multishot_scene_prompt(shot)
