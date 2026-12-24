"""离线检查从台词到出片的角色、原词、物镜和动作约束。"""
from unittest.mock import patch

import pytest

from filmkit import cinematography as cine, video
from filmkit.pipeline import audio_sync, dialogue, lips, shots, vlm_qc
from filmkit.serve import engines
from filmkit.serve.engine_adapters.volc_ark import build_volc_ark_multishot_prompt
from filmkit.speech import split_dialogue_speaker


def test_single_actor_uses_own_voice_and_is_never_a_listener():
    line = "我签的。"
    shot = {"dialogue": line, "cast": ["沈知意"]}
    assert dialogue._collect_dialogue_lines([shot]) == [(1, line, "沈知意", {})]
    assert lips._extract_speaker_hint(shot) == "沈知意"
    assert split_dialogue_speaker("旁白：再等等。", shot["cast"]) == ("旁白", "再等等。")
    assert split_dialogue_speaker(line, ["甲", "乙"]) == ("", line)
    assert split_dialogue_speaker("", shot["cast"]) == ("", "")
    args = dict(dialogue=line, other_cast=shot["cast"], speaker_info={"look": "32-year-old woman"})
    h3 = engines.build_h3_multimodal_prompt("She signs.", **args)
    assert "沈知意 (S1)" in h3 and "32-year-old female" in h3 and "(S2)" not in h3
    ark, _, _ = build_volc_ark_multishot_prompt([shot], split_dialogue_speaker)
    for prompt in (ark, engines.build_gemini_omni_prompt("She signs.", **args),
                   engines._build_volc_ark_prompt("She signs.", **args)):
        assert "沈知意" in prompt and line in prompt and "沈知意 listen" not in prompt


@pytest.mark.parametrize("info,expected", [
    ({"look": "23-year-old Chinese man wearing gold glasses"}, "23-year-old male"),
    ({"look": "75-year-old woman"}, "75-year-old female"),
    ({"role": "女主的丈夫", "age": 34}, "34-year-old male"),
    ({"role": "男主的母亲", "age": "63岁"}, "63-year-old female"),
    ({"gender": "female", "voice": "zh-CN-YunxiNeural"}, "age-appropriate female"),
])
def test_voice_profile(info, expected):
    assert expected in engines._derive_h3_voice_anchor("", info)


@pytest.mark.parametrize("line", ["今晚8:30见。", "比分是2：1。", "18:30，老地方。", "时间：08:45。"])
def test_non_speaker_colons_survive_all_stages(line):
    assert split_dialogue_speaker(line) == ("", line)
    assert video.strip_speaker_prefix(line) == line
    assert video.strip_speaker_prefix("林夏:" + line) == line
    assert dialogue._collect_dialogue_lines([{"dialogue": line}])[0][1] == line
    result = audio_sync.evaluate_shot_audio(
        "sample", line, ffmpeg="unused", asr_caller=lambda _, expected: {"spoken_text": expected if expected == line else ""},
    )
    assert result["passed"]


def test_standard_mandarin_preserves_words_and_checks_every_accent_clause():
    line = "这有什么稀罕的？咱们说的是孤儿、花儿和宝贝儿。"
    assert dialogue.sanitize_mandarin_dialogue_text("（东北口音）" + line) == line
    assert dialogue._collect_dialogue_lines([{"dialogue": "甲：（冷笑）"}]) == []
    assert dialogue._resolve_gemini_voice("23-year-old man", "老板") == "Orus"
    assert dialogue._resolve_gemini_voice("73-year-old man", "老板") == "Algenib"
    assert dialogue._resolve_gemini_voice("75-year-old woman", "老太太") == "Achernar"
    assert not audio_sync._accent_has_issue("标准普通话，无明显地方口音。")
    for issue in ("不是标准普通话", "并非标准普通话，发音不清", "无明显口音，但声调异常", "自然清晰，带粤语腔"):
        assert audio_sync._accent_has_issue(issue)


def test_insert_preserves_props_without_face_direction():
    action = "A handheld voice recorder rests beside a black walkie-talkie."
    shot = {"no_face": True, "eyeline": "at_prop", "shot_scale": "closeup", "prompt": action}
    studio = engines.compose_studio_prompt("natural skin texture, soft lighting", shot)
    for prompt in (studio, engines.build_h3_multimodal_prompt(studio), cine.build_cinema_h3_prompt(shot)):
        assert action in prompt
        assert "glancing squarely up" not in prompt and "expressive eyes" not in prompt
        assert "leather document folder" not in prompt and "official stamped document" not in prompt


def test_events_need_individual_results_even_with_positive_summary():
    scores = {k + "_score": 9.5 for k in ("identity", "style", "framing", "performance", "artifact")}
    events = ["合上盒盖", "按下录音键"]
    first, second = [{"event": event, "present": True} for event in events]

    def score(items, summary=True):
        data = dict(scores, all_events_present=summary, events_verified=items)
        return vlm_qc._score_dict_to_result(data, 7, must_show_events=events)

    assert score([second, first])["passed"]
    assert score([first])["missing_events"] == [events[1]]
    assert not score([first, second], False)["passed"]
    for items in ([], None, [first, first], [first, dict(second, present="true")],
                  [first, dict(second, present=False)], [first, dict(second, event="抬起手")]):
        assert not score(items)["passed"]
    assert vlm_qc._score_dict_to_result(scores, 7)["passed"]


def test_actions_isolated_per_shot_and_unavailable_qc_is_pending(tmp_path):
    base = {"vlm_qc_enabled": False}
    shot = {"must_show_events": "打开录音笔"}
    st = engines.shot_settings(base, shot)
    assert st["must_show_events"] == ["打开录音笔"] and "must_show_events" not in base
    clip = tmp_path / "shot.mp4"
    result = vlm_qc.evaluate_shot_clip(clip, settings=st)
    assert not result["passed"] and result["missing_events"] == ["打开录音笔"]
    assert vlm_qc.review_pending(result)
    with patch.object(vlm_qc, "resolve_vlm_credentials", return_value=("", "", "", "")):
        unavailable = vlm_qc.evaluate_shot_clip(clip, settings={**st, "vlm_qc_enabled": True})
        assert not unavailable["passed"] and vlm_qc.review_pending(unavailable)
    _, tag = engines.verify_required_actions(clip, "cloud", st, prompt="桌面")
    assert tag.endswith("+pending!")
    with pytest.raises(RuntimeError, match="必达动作"):
        engines.verify_required_actions(clip, "cloud", {**st, "qc_fail_policy": "block"}, prompt="桌面")


def test_cached_take_requires_full_beat_evidence(tmp_path):
    clip = tmp_path / "shot.mp4"
    scene = {"must_show_events": ["打开录音笔"], "beats": [{"must_show_events": "按下录音键"}]}
    events = vlm_qc.shot_events(scene)
    assert events == ["打开录音笔", "按下录音键"]
    assert shots.collect_qc_failures([clip], shot=scene)[0]["review_pending"]
    old = {"passed": True, "events_ok": True, "events_verified": [{"event": events[0], "present": True}]}
    shots.write_qc_report(clip, {"passed": True, "vlm": old})
    assert shots.collect_qc_failures([clip], shot=scene)[0]["review_pending"]
    assert vlm_qc.review_candidate(old, {"passed": True}, shot=scene).pending
    old["events_verified"].append({"event": events[1], "present": True})
    with patch.object(vlm_qc, "evaluate_shot_clip", return_value=old) as check:
        engines.verify_required_actions(clip, "cloud", engines.shot_settings({}, scene), prompt="桌面")
        assert check.call_args.kwargs["must_show_events"] == events
    assert shots.collect_qc_failures([clip], shot=scene) == []
