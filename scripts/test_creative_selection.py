"""同稿跨入口的受众输入、择优、改稿和导演交付。全部使用离线输入。"""
from copy import deepcopy
import json

import pytest

from filmkit import writers_room as room
from filmkit import writers_room_selection as selection


def _pitches():
    return [
        {"id": "A", "score": 99, "angle": "契约反击", "logline": "经理用支票逼修伞匠签合同",
         "hook_3s": "老板推过一张支票逼她当场签字"},
        {"id": "B", "score": 79, "angle": "反常的力气", "logline": "孩子轻松提走了壮汉拔不动的纸伞",
         "hook_3s": "壮汉的手发抖，红伞纹丝不动", "opening_action": "修伞匠松手，壮汉却被红伞拖倒",
         "choice": "他放弃赔偿护住孩子", "payoff": "纸伞在孩子手里自己撑开，雨停了",
         "audience_fit": "爱解谜的观众想知道伞认谁", "midpoint_twist": "孩子能拿起伞",
         "cliffhanger": "伞骨少了一根", "anti_formula_edge": "让孩子先行动"},
        {"id": "C", "score": 100, "angle": "借力", "logline": "壮汉搬不动伞", "hook_3s": "壮汉的手发抖，红伞纹丝不动！"},
    ]


def test_supplied_market_examples_and_history_override_model_vote():
    pitches = _pitches()
    topic, brief = selection.prepare_brief(
        "雨夜伞铺\n目标观众：爱解谜的人\n对标作品：《旧铺》 老板推过一张支票，逼她当场签字",
        comparables=["《旧铺》 老板推过一张支票，逼她当场签字"],
    )
    assert topic == "雨夜伞铺" and len(brief.comparables) == 1
    winner, report = selection.select_pitch({"winner_id": "A", "pitches": pitches}, brief, 3)
    assert winner["id"] == "B" and report["shortlist"] == ["B"]
    assert report["suggested_id"] == "A" and report["audience"] == "爱解谜的人"
    assert "对标作品 1" in report["pitches"][0]["excluded"][0]
    assert "方案 B" in report["pitches"][2]["excluded"][0]
    assert pitches == _pitches()
    _, history = selection.prepare_brief("雨夜伞铺", ledger={"episode_log": [pitches[0]["logline"]]})
    winner, rejected = selection.select_pitch({"winner_id": "A", "pitches": pitches[:1]}, history, 1)
    assert not winner and not rejected["winner_id"] and "本剧历史" in rejected["pitches"][0]["excluded"][0]
    assert "未提供市场" in rejected["selection_reason"]


def test_malformed_inputs_do_not_create_market_evidence_or_repeat_identifiers():
    with pytest.raises(ValueError):
        selection.prepare_brief("雨夜", comparables="一部剧")
    _, brief = selection.prepare_brief("雨夜")
    candidates = [None, {"score": "nan", "id": "A"}, {**_pitches()[1], "id": "A", "score": {}}]
    winner, report = selection.select_pitch({"pitches": candidates}, brief, 3)
    assert winner["id"] == "B" and winner["score"] == 0
    assert not report["comparables"] and not report["history_count"]
    many = [{"logline": f"第{i}条完全不同的冲突脉络与抉择", "hook_3s": f"第{i}秒突然发生完全不同的意外事件"} for i in range(5)]
    winner5, report5 = selection.select_pitch({"pitches": many}, brief, 5)
    assert winner5 is not None and [p["id"] for p in report5["pitches"]] == ["A", "B", "C", "D", "E"]


def test_writers_room_passes_winning_pitch_to_architect_and_rechecks_actual_opening():
    calls = []
    pitches = _pitches()
    repeated = pitches[0]["hook_3s"]
    fp = room.extract_episode_structure_fingerprint({}, [{"beats": [{"action": repeated, "scale": "two_shot"}]}])

    def fake(stage, prompt, settings):
        calls.append((stage, prompt))
        if stage == "architect" and "差异化要求" in prompt:
            value = {"pitches": pitches, "winner_id": "A"}
        elif stage in ("architect", "dialogue"):
            value = {"episode_title": "雨夜", "hook_3s": "红伞拽倒保镖，孩子伸手", "cliffhanger": "伞骨底下钻出一只眼",
                     "scenes": [{"scene_idx": 1, "cast": ["师傅", "孩子"], "duel": ["师傅", "孩子"],
                                 "beats": [{"speaker": "师傅", "line": "收好伞，别让他再碰。", "objective": "护住孩子",
                                            "subtext": "担心孩子受伤", "physical_tell": repeated}]}]}
        elif stage == "critic":
            value = {"scores": {"hook": 100}, "findings": []}
        else:
            value = {}
        return json.dumps(value, ensure_ascii=False)

    result = room.run_writers_room("雨夜", audience="解谜爱好者", pitch_count=3, prev_fingerprint=fp,
                                   enable_blind_attribution=False, llm_caller=fake, max_rounds=2)
    architect_calls = [prompt for stage, prompt in calls if stage == "architect"]
    assert len(architect_calls) == 3
    assert "解谜爱好者" in architect_calls[0] and pitches[1]["payoff"] in architect_calls[1]
    assert "与本剧历史高度相似" in architect_calls[2]
    assert result["pitch_selection"]["winner_id"] == "B" and not result["review_passed"]
    assert any(f.get("code") == "repeated_opening" for f in result["findings"])
    assert result["director_spec"]["shots"][0]["shot_scale"] == "ots"
    assert pitches[1]["payoff"] in room.render_writers_room_markdown(result)


@pytest.mark.parametrize("output", ["h3_scenes", "studio_shots"])
def test_director_drops_only_unplanned_lead_ins_and_preserves_motivated_actions(output):
    first = {"speaker": "甲", "line": "这把伞由我来拿。", "physical_tell": "甲快步追上乙"}
    source = {"scenes": [{"scene_idx": 1, "cast": ["甲", "乙"], "beats": [first]}]}
    extra = {"no_face": True, "action": "desk", "line": ""}
    proposal = {"h3_scenes": [{"beats": [extra, first]}]}
    before = deepcopy(proposal)
    spec = room._finalize_direction(source, proposal, output)
    assert proposal == before
    assert spec["direction_audit"]["trimmed_leading_inserts"] == 1
    assert spec["h3_scenes"][0]["beats"][0]["line"] == first["line"]
    if output == "studio_shots":
        assert spec["shots"][0]["motion"] == "tracking" and spec["shots"][0]["cast"] == ["甲", "乙"]
    extra["prop_refs"] = ["seal"]
    kept = room._finalize_direction(source, proposal, output)
    assert kept["h3_scenes"][0]["beats"][0]["prop_refs"] == ["seal"]
    extra.pop("prop_refs")
    source["scenes"][0]["beats"].insert(0, extra)
    assert room._finalize_direction(source, proposal, output)["direction_audit"]["trimmed_leading_inserts"] == 0
