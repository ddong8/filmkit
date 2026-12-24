"""在无网络和无 GPU 环境核对正式剪辑、常规合成、快封共用的决策与时间轴。"""
from unittest.mock import Mock

import pytest

from filmkit import video as vid
from filmkit.pipeline import assemble as assembly
from filmkit.pipeline import dialogue, direction


def _shots():
    return [
        {"idx": 13, "line": "一块钱收了。", "speaker": "沈", "scene_id": "film_s04_b03"},
        {"idx": 14, "reaction_cut": True, "scene_id": "film_s04_b04", "lip_sync": False},
    ]


@pytest.mark.parametrize("which,change", [
    (0, {"audio_bridge": "jcut"}),
    (0, {"audio_bridge": "none"}),
    (0, {"must_show_events": ["最后半秒落印"]}),
    (0, {"beats": [{"prop_state": "章落在合同上"}]}),
    (0, {"trim_tail": 0.1}),
    (0, {"trim_end": 0.15}),
    (0, {"foley_cues": [{"at": 0.9}]}),
    (0, {"beats": [{}, {}]}),
    (1, {"beats": [{"line": "等等。"}]}),
    (1, {"dialogue_lines": ["等等。"]}),
    (1, {"scene_id": "film_s05_b01"}),
    (1, {"reaction_cut": False}),
    (1, {"break_continuity": True}),
    (1, {"lip_sync": True}),
])
def test_all_assembly_paths_protect_story_beats(which, change):
    shots = _shots()
    shots[which].update(change)
    assert not direction.reaction_shift(*shots, 175 / 24, 2.4, 6.94, 24)


def test_approved_timeline_replays_cut_even_when_new_transcript_changed(tmp_path, monkeypatch):
    trim = Mock()
    monkeypatch.setattr(vid, "trim_clip_video_end", trim)
    monkeypatch.setattr(vid, "has_audio", lambda *_: True)
    monkeypatch.setattr(vid, "probe_duration", lambda *_: 6.5)

    def cut(edits, subtitles):
        return direction.cut_to_reactions(
            "ffmpeg", "ffprobe", tmp_path, _shots(), ["speech.mp4", "reaction.mp4"], [175 / 24, 2.4],
            subtitles, 24, 16, approved_edits=edits,
        )

    cues = [[(5.7, 6.94, "一块钱收了。")], []]
    approved = cut(None, cues)
    assert approved[0]["cut_sec"] == 6.5
    assert cut([], cues) == [] and trim.call_count == 1
    assert cut(approved, [[(4, 5.1, "一块钱收了。")], []]) == approved
    assert trim.call_args.args[3] == 6.5
    for issue in ({"from": 1}, {"to": 16}, {"cut_sec": 4}, {"cut_sec": 9}, {"overlap_sec": 0}):
        with pytest.raises(ValueError):
            cut([{**approved[0], **issue}], [])
    with pytest.raises(ValueError):
        cut(approved * 2, [])
    assert trim.call_count == 2


def test_silent_listener_and_kept_indices():
    line, listener = _shots()
    data = [line, {}, listener]
    selected = direction.timeline_shots(data, 2, [1, 3])
    assert not direction.reaction_shift(*selected, 7.29, 2.4, 6.94, 24)
    assert not direction.reaction_shift(line, listener, 7.29, 2.4, None, 24)
    assert direction.reaction_shift(line, {"lip_sync": False, "scene_id": "film_s04_b05"}, 7.29, 2.4, 6.94, 24)
    assert "break_continuity" not in listener


def test_retiming_uses_original_shot_for_subtitle_and_pause():
    captions = [(0.2, 4.95, "甲"), (5.18, 9.8, "乙"), (10.18, 14.8, "丙")]
    durations = [5.0, 5.0, 5.0]
    groups = direction.relative_subtitles(captions, durations)
    assert groups[-1][0][0] == pytest.approx(0.18)
    shifted, pauses = direction.retime_cues(captions, durations, [4.7, 4.7, 5.0], [[2.0], [6.0], [12.0]])
    assert shifted[0] == captions[0]
    assert shifted[2][0] == pytest.approx(9.58)
    assert pauses[-1] == pytest.approx([11.4])


def test_hard_cut_before_dissolve_preserves_timebase(tmp_path):
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    sample = tmp_path / "sample.mp4"
    vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=size=160x96:rate=24:duration=1",
             "-an", "-c:v", "libx264", "-preset", "ultrafast", str(sample)])
    name, adjusted, overlaps = vid.concat_video_xfade(
        ff, tmp_path, [sample.name] * 3, [1.0] * 3, "out.mp4", preset="ultrafast",
        shot_transitions=[None, None, "dissolve"], default_transition="none", xfade_dur=0.25,
    )
    assert overlaps == [0, 0, 0.25]
    assert vid.probe_duration(tmp_path / name, ff, fp) == pytest.approx(sum(adjusted), abs=1 / 24)


def test_still_image_obeys_static_and_reverse_camera_moves(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(vid, "run", run)

    def effect(mode):
        vid.image_to_clip("ffmpeg", tmp_path / "face.jpg", tmp_path / "shot.mp4", 320, 568, 24, 3, motion=mode)
        args = run.call_args.args[0]
        return args[args.index("-vf") + 1]

    assert effect("locked_static") == effect("static")
    assert "zoompan" not in effect("locked_static")
    assert effect("dolly_out") == effect("zoom_out") != effect("zoom_in")
    assert effect("truck_left") == effect("pan_left")


def test_mixed_hard_cuts_and_dissolves_keep_independent_voice_in_sync(tmp_path, monkeypatch):
    encode = Mock()
    monkeypatch.setattr(vid, "run_h264_encode", encode)
    _, adjusted, overlaps = vid.concat_video_xfade(
        "ffmpeg", tmp_path, ["1.mp4", "2.mp4", "3.mp4"], [5, 5, 5], "_cat.mp4",
        shot_transitions=[None, "dissolve", None], default_transition="cut", xfade_dur=0.3,
    )
    assert overlaps == [0, 0.3, 0] and adjusted == [4.7, 5, 5]
    assert "concat=n=2" in " ".join(encode.call_args.args[1])
    monkeypatch.setattr(vid, "probe_duration", lambda *_: 4.7)
    mix = Mock(return_value="mix.m4a")
    monkeypatch.setattr(vid, "make_dialogue_track", mix)
    lines = [(i, "台词", "甲", {}) for i in range(1, 4)]
    files = [tmp_path / f"{i}.wav" for i in range(1, 4)]
    monkeypatch.setattr(vid, "default_font", lambda: "Sans")
    monkeypatch.setattr(vid, "cleanup", Mock())
    finalize = Mock(return_value=tmp_path / "film.mp4")
    monkeypatch.setattr(vid, "finalize", finalize)

    def mix_at(actual_overlaps):
        return dialogue.build_dialogue_track(lines, files, [5, 5, 5], [1, 2, 3], tmp_path,
                                             "ffmpeg", "ffprobe", cut_overlaps=actual_overlaps)

    assembly.assemble(
        {"title": "demo", "transition": "dissolve", "transition_duration": 0.3, "audio_mode": "off",
         "scene_color_match": False, "room_tone": "off", "shots": [{}, {}, {}]},
        tmp_path, "ffmpeg", "ffprobe", ["1.mp4", "2.mp4", "3.mp4"], [5, 5, 5], [], dialogue_builder=mix_at,
    )
    items = mix.call_args.args[2]
    assert [item[0] for item in items] == pytest.approx(
        [t + dialogue.SPEECH_LEAD_IN_SEC for t in (0.0, 4.7, 9.4)])
    assert all(item[-1] == 1 for item in items)
    assert mix.call_args.kwargs["total"] == pytest.approx(14.4)
    assert finalize.call_args.kwargs["dialogue_audio"] == "mix.m4a"
