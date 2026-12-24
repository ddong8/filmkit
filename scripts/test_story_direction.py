"""断言针对最终交给制片层的数据，无网络与生成调用。"""
from filmkit import writers_room as wr
from filmkit.serve import engines


def test_scene_duration_uses_real_line_length_but_retains_short_mode():
    line = "沈知意：你苦等的宏泰买方就是我，你公司的银行债权，我一块钱收了。"
    frames = engines.estimate_h3_frame_length(7.29, line, scene_mode=True)
    assert (frames - 5) % 17 == 0 and frames / 24 > 25 / 2.4
    assert engines.estimate_h3_frame_length(round(frames / 24, 2), line, scene_mode=True) == frames
    assert engines.estimate_h3_frame_length(7.29, line) <= 192


def _draft() -> dict:
    return {"scenes": [{
        "scene_idx": 1, "location": "签约厅", "cast": ["沈", "周", "陆"],
        "duel": ["沈", "陆"], "emotion": "reveal", "twist": "旧章作废",
        "beats": [
            {"speaker": "沈", "line": "这枚章是今天盖的？", "physical_tell": "笔尖按住纸角",
             "prop_state": "米色链条包仍在陆的左手", "sound": "pen taps paper"},
            {"speaker": "陆", "line": "我亲手盖的。", "physical_tell": "手缩回去"},
        ],
    }]}


def test_director_preserves_actual_opponent_and_restores_dropped_dialogue():
    draft = _draft()
    partial = {"h3_scenes": [{"cast": ["沈"], "beats": [{"speaker": "沈", "line": "我改过剧本。"}]}]}
    result = wr._finalize_direction(draft, partial, "h3_scenes")
    scene = result["h3_scenes"][0]
    a, r, b = scene["beats"]
    assert [a["line"], b["line"]] == ["这枚章是今天盖的？", "我亲手盖的。"]
    assert a["listener"] == "陆" and a["scale"] == "two_shot"
    assert r["focus"] == "陆" and r["reaction_cut"] and not r["line"]
    assert a["at"] < r["at"] < b["at"]
    assert result["direction_audit"]["restored_scenes"] == [1]
    shots = wr.h3_scenes_to_studio([scene])
    assert shots[0]["cast"] == ["沈", "陆"] and shots[0]["audio_bridge"] == "lcut"
    assert shots[0]["sfx"] == "pen taps paper" and "米色链条包" in shots[0]["prompt"]
    assert shots[1]["cast"] == ["陆"] and not shots[1]["lip_sync"]
    back = wr.studio_shots_to_scenes(shots, draft)[0]["beats"]
    assert back[0]["listener"] == "陆" and back[1]["reaction_cut"] and back[2]["speaker"] == "陆"
    a["audio_bridge"] = "none"
    assert wr.h3_scenes_to_studio([scene])[0]["audio_bridge"] == "none"
    assert draft == _draft()


def test_director_respects_silent_insert_and_absent_listener():
    draft = _draft()
    scene = draft["scenes"][0]
    scene["beats"].insert(1, {"line": "", "no_face": True, "physical_tell": "印泥被纸吸干"})
    result = wr._draft_to_fallback_shots(draft, output_format="studio_shots")
    assert len(result["shots"]) == 3
    assert result["shots"][1]["no_face"] and result["shots"][1]["cast"] == []
    scene["cast"] = ["沈"]
    scene["beats"] = [scene["beats"][0]]
    scene["beats"][0]["listener"] = "不存在的角色"
    solo = wr._draft_to_fallback_shots(draft, output_format="studio_shots")
    assert solo["shots"][0]["cast"] == ["沈"] and not solo["shots"][0]["listener"]


def test_new_reverse_angle_does_not_shift_prop_continuity():
    draft = _draft()
    last = draft["scenes"][0]["beats"][-1]
    last.update({"prop_refs": ["seal"], "prop_state": "印章仍在右手"})
    result = wr._finalize_direction(draft, {"h3_scenes": [{"beats": [
        {"speaker": "沈", "line": "这枚章是今天盖的？"},
        {"line": "", "focus": "陆", "action": "Looks down."},
        {"speaker": "陆", "line": "我亲手盖的。", "prop_refs": [], "prop_state": ""},
    ]}]}, "h3_scenes")
    first, reply, final = result["h3_scenes"][0]["beats"]
    assert first["sound"] == "pen taps paper"
    assert reply["reaction_cut"] and not reply.get("prop_refs")
    assert final["prop_refs"] == ["seal"] and final["prop_state"] == "印章仍在右手"


def test_direction_respects_disabled_cut_and_locked_silent_insert():
    draft = _draft()
    first, last = draft["scenes"][0]["beats"]
    draft["scenes"][0]["beats"].insert(1, {"no_face": True, "prop_refs": ["seal"], "reaction_cut": False})
    candidate = {"beats": [first, {"focus": "陆"}, {"no_face": True}, last]}
    scene = wr._stage_scene(draft["scenes"][0], candidate, 1)
    assert not scene["restored_from_script"]
    _, reaction, insert, ending = scene["beats"]
    assert reaction["focus"] == "陆" and reaction["reaction_cut"] and not reaction.get("prop_refs")
    assert insert["no_face"] and insert["prop_refs"] == ["seal"] and not insert["reaction_cut"]
    assert ending["speaker"] == "陆"


def test_director_keeps_studio_coverage_and_release_information():
    draft = _draft()
    raw = [
        {"scene_idx": 1, "shot_scale": "ots", "cast": ["沈", "陆"], "speaker_side": "right",
         "dialogue": "沈：这枚章是今天盖的？", "prompt": "Cut across Lu's shoulder.", "voice_space": "hall_reverb"},
        {"scene_idx": 1, "shot_scale": "medium", "cast": ["陆"], "dialogue": "陆：我亲手盖的。"},
    ]
    result = wr._finalize_direction(draft, {"shots": raw}, "studio_shots")
    shot = result["shots"][0]
    assert shot["voice_space"] == "hall_reverb" and shot["speaker_side"] == "right"
    assert shot["shot_scale"] == "ots" and "Lu's shoulder" in shot["prompt"]
    assert result["h3_scenes"][0]["beats"][0]["listener"] == "陆"
    assert result["direction_audit"]["restored_scenes"] == []


def test_continuous_speeches_trigger_structural_revision_even_if_someone_speaks_twice():
    draft = _draft()
    scene = draft["scenes"][0]
    scene["beats"] = [{"speaker": speaker, "line": "一切终究都会按我们商量的规矩办。"} for speaker in "沈陆沈沈陆陆"]
    issues = wr.audit_narrative_watchability(draft)
    codes = {f.get("code") for f in issues}
    assert {"unbroken_dialogue", "unstaged_reversal", "closing_sermon"} <= codes
    assert wr._needs_structural_revision({"findings": issues})
    scene["beats"].insert(2, {"line": "", "physical_tell": "她按住了他正要抽回的纸"})
    assert "unbroken_dialogue" not in {f.get("code") for f in wr.audit_narrative_watchability(draft)}
