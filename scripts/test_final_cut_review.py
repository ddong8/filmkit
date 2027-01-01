"""剧本时间估计、成片字幕证据及分版本开拍批准。全程离线。"""
import json
from unittest.mock import Mock

import pytest

from filmkit import cut_review, production as prod, production_spec, script_review
from filmkit.pipeline.render_cache import digest, read_record, write_record


def test_ass_dialogue_is_authoritative_over_untrimmed_shots():
    ass = (
        "Dialogue: 2,0:00:00.00,0:00:03.00,TitleCard,,0,0,0,,预告\n"
        "Dialogue: 0,0:00:03.47,0:00:04.47,Default,,0,0,0,,{\\fad(0,100)}沈先生\n"
        "Dialogue: 0,0:00:06.40,0:00:07.65,Default,,0,0,0,,根本不是\\N你妹妹\n"
    )
    plan = {
        "total": 78.7, "starts": [0.0, 2.208, 7.958],
        "clips": [{"subtitles": []}, {"subtitles": [[0.9, 2, "不能提取这行"]]}, {"subtitles": []}],
        "dialogue_cues": cut_review.ass_dialogue_cues(ass),
    }
    result = cut_review.review_edit_plan(plan)
    metrics = result["metrics"]
    assert metrics["opening_basis"] == "rendered_ass" and metrics["subtitle_count"] == 2
    assert metrics["opening_text"] == ""
    assert metrics["first_subtitle_sec"] == 3.47 and metrics["first_signal_sec"] == 6.40
    assert result["opening_candidates"][0]["shot_idx"] == 2
    assert "根本不是你妹妹" in result["findings"][0]["suggestion"]
    assert result["status"] == "review" and "score" not in result


def test_old_edit_plan_uses_final_starts_and_keeps_cliffhanger():
    report = cut_review.review_edit_plan({
        "total": 24.0, "starts": [0.0, 2.20833, 19.0],
        "clips": [{"duration": 3.04, "subtitles": []},
                  {"subtitles": [[.96, 2.95, "开盘只剩十五分钟"], [2.95, 5.62, "签了五百万背锅函立刻滚蛋！"]]},
                  {"subtitles": [[1, 3, "原来是你！"]]}],
    })
    assert report["metrics"]["opening_basis"] == "edit_plan"
    assert report["metrics"]["first_signal_sec"] == 5.158
    assert [c["kind"] for c in report["opening_candidates"]] == ["pressure"]


@pytest.mark.parametrize("subtitles", [
    "字幕", [{}], [[-1, 1, "台词"]], [[0, float("nan"), "台词"]], [[0, 1, 42]], [[4, 5, "台词"]]
])
def test_bad_subtitle_input_rejected(subtitles):
    with pytest.raises(ValueError):
        cut_review.review_final_cut(subtitles, total_sec=4)


def test_silent_opening_needs_visual_review():
    report = cut_review.review_final_cut([], total_sec=8)
    assert report["status"] == "visual_review"
    assert report["metrics"]["first_subtitle_sec"] is None
    timed = cut_review.review_final_cut([{"start": 3, "end": 4, "text": "你是谁？"}], total_sec=8)
    assert timed["metrics"]["opening_text"] == ""


def test_late_shot_does_not_contribute_full_dialogue():
    shots = [{"duration": 2.9, "action": "空走廊"},
             {"duration": 7, "cast": ["女主"], "emotion": "shock", "action": "她拔刀对峙", "line": "你到底是谁？"}]
    audit = script_review.audit_viral_hooks(shots)["metrics"]
    assert audit["opening_basis"] == "script_estimate"
    assert audit["opening_text"] == "" and not audit["hook_types"]
    assert audit["weak_opening"]
    shots[1]["speech_start"] = 3.2
    assert any("6 秒内" in f["title"] for f in script_review.audit_viral_hooks(shots)["findings"])


def test_trimmed_insert_estimate_respects_protected_timing():
    prop = {"idx": 1, "length": 73, "reaction_cut": True, "reaction_duration": 2.2,
            "beats": [{"at": 0, "action": "录音笔", "no_face": True}]}
    answer = {"idx": 2, "duration": 4, "line": "住手！", "action": "她拦住对方"}
    projected = prod.expand_scene_beats_for_review([prop, answer])
    assert projected[0]["duration"] == 2.2
    assert script_review.audit_viral_hooks(projected)["metrics"]["opening_text"] == "住手！"
    prop["must_show_events"] = ["按下录音键"]
    assert prod.expand_scene_beats_for_review([prop])[0]["duration"] == 3.04


def test_pre_shoot_approval_is_bound_to_reviewed_version(tmp_path, monkeypatch):
    raw = {
        "title": "雨巷", "script_review_policy": "required", "story_text": "她要拿回父亲遗失的伞。",
        "shots": [{"duration": 5, "dialogue": "交出来！", "prompt": "两人争夺伞柄", "payoff_type": "spectacle"}],
    }
    spec = production_spec.spec_to_film_spec(raw, root_dir=tmp_path)
    assert spec.story_text == raw["story_text"] and spec.shots[0]["payoff_type"] == "spectacle"
    credentials = Mock(side_effect=AssertionError("审批前不得获取凭据或启动生成"))
    monkeypatch.setattr(prod, "load_gemini_credentials", credentials)
    with pytest.raises(SystemExit, match="开拍前"):
        prod.preflight(spec)
    with pytest.raises(SystemExit, match="开拍前"):
        prod.render(spec, only={1})
    credentials.assert_not_called()
    report = prod.review_script(spec)
    with pytest.raises(SystemExit, match="审阅意见"):
        prod.approve_script(spec, review_id=report["review_id"], note="   ")
    prod.approve_script(spec, review_id=report["review_id"], note="已试读并核对动作")
    prod.ensure_script_reviewed(spec)
    assert read_record(spec.film_dir / "pre_shoot_review.json")["approved"]
    assert not (spec.film_dir / prod.STORY_CONFIRMED_MARK).exists()
    spec.shots[0]["prompt"] = "两人转身分开"
    with pytest.raises(SystemExit, match="剧本已变化"):
        prod.approve_script(spec, review_id=report["review_id"], note="旧版本已过期")
    with pytest.raises(SystemExit, match="开拍前"):
        prod.ensure_script_reviewed(spec)


def test_policy_targets_errors_and_combined_risks_not_numeric_score(tmp_path):
    low_score = {"overall_score": 12, "metrics": {"spoken_shots": 3, "viral": {"weak_opening": True}}}
    assert not script_review.review_risks(low_score)
    low_score["metrics"]["viral"]["jargon_stacked_lines"] = 3
    assert script_review.review_risks(low_score)
    # 开场本身不弱（仅未命中关键词四型）且有长句时不应误拦截高分剧本。
    non_weak = {
        "overall_score": 87,
        "metrics": {"spoken_shots": 10, "viral": {"weak_opening": False, "hook_types": [], "long_sentence_count": 7}},
    }
    assert not script_review.review_risks(non_weak)
    spec = prod.FilmSpec("trial", "试拍", [{"idx": 1, "duration": 3}], {}, Mock(), film_dir=tmp_path,
                         script_review_policy="risk")
    with pytest.raises(SystemExit, match="缺少画面动作"):
        prod.ensure_script_reviewed(spec)
    spec.script_review_policy = "warn"
    assert prod.ensure_script_reviewed(spec)["review_risks"]
    spec.script_review_policy = "typo"
    with pytest.raises(ValueError, match="不支持"):
        prod.ensure_script_reviewed(spec)


def test_story_review_is_bound_to_cut_without_confirming(tmp_path, monkeypatch):
    spec = prod.FilmSpec("trial", "试拍", [{"idx": 1, "action": "甲伸手拦住乙"}], {}, Mock(),
                         film_dir=tmp_path, artifact_dir=tmp_path)
    spec.raw_dir.mkdir()
    (spec.raw_dir / "shot_01_raw.mp4").write_bytes(b"take")
    output = tmp_path / "cut.mp4"
    output.write_bytes(b"cut")
    monkeypatch.setattr(prod, "collect_failed", lambda *_: [])
    monkeypatch.setattr(prod, "_assemble", lambda *_a, **_kw: (output, 8.0))
    monkeypatch.setattr(prod, "build_sheets", Mock())
    work = spec.work_dir("768p")
    work.mkdir()
    plan = {"starts": [0], "total": 8.0, "clips": [{"subtitles": [[3.4, 6, "原来是你！"]]}]}
    write_record(work / "edit_plan.json", plan)
    prod.master(spec, publish=False)
    review = json.loads((tmp_path / "story_review_report.json").read_text())
    assert review["version_hash"] == digest(read_record(tmp_path / ".story_draft.json"))
    assert review["metrics"]["first_signal_sec"] == 3.4
    assert not (tmp_path / prod.STORY_CONFIRMED_MARK).exists()
