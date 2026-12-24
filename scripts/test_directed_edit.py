"""使用离线记录核对选片、单镜表演和对白反应剪辑。"""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from filmkit import production as prod
from filmkit.pipeline import audio_sync, direction, gnm_face_qc


def test_added_words_and_outage_cannot_pass_as_complete(monkeypatch):
    line = "那林小姐这只八十万的新包，刷的也是你公司对公账户？"
    wrong = "沈知意，" + line
    raw = {"spoken_text": wrong, "segments": [{"text": wrong}], "complete": True, "match_ratio": 1}
    result = audio_sync.evaluate_shot_audio("raw.mp4", line, asr_caller=lambda *_: raw, ffmpeg="ffmpeg")
    assert not result["passed"] and result["match_ratio"] < .90
    assert "多读" in str(result["issues"])
    outage = audio_sync.evaluate_shot_audio("raw.mp4", line, asr_caller=Mock(side_effect=TimeoutError), ffmpeg="ffmpeg")
    assert not outage["passed"] and outage["degraded"]
    monkeypatch.setattr(audio_sync, "detect_vocal_intervals", lambda *_: ([(.2, 5.2)], []))
    chunks = audio_sync.align_clauses_to_audio("ffmpeg", "raw.mp4", 6, expected_line=line, asr_result=raw)
    assert "".join(part[2] for part in chunks) == line


def test_historical_timeout_never_wins_or_auto_publishes(tmp_path, monkeypatch):
    take = {"shot": 1, "judge": {"passed": True, "primary_mean": .85, "reasons": []},
            "asr_ok": True, "vlm_ok": True, "qc_failed": False,
            "vlm": {"skipped": True, "passed": True, "degraded": True, "overall_score": 10}}
    verified = {**take, "vlm": {"passed": True, "overall_score": 7.5}}
    assert prod.pick_best([take, verified]) is verified
    spec = prod.FilmSpec(slug="test", title="审片", shots=[{"idx": 1}], ref_files={}, h3_prompt=Mock(), film_dir=tmp_path)
    spec.raw_dir.mkdir()
    (spec.raw_dir / "shot_01_raw.mp4").write_bytes(b"raw")
    (spec.raw_dir / "shot_01_meta.json").write_text(json.dumps(take))
    assert prod.collect_failed(spec)[0]["review_pending"]
    with pytest.raises(SystemExit, match="待复核"):
        prod.master(spec)
    output = tmp_path / "test.mp4"
    output.write_bytes(b"preview")
    spec.artifact_dir = tmp_path
    monkeypatch.setattr(prod, "_assemble", lambda *_a, **_kw: (output, 2.5))
    monkeypatch.setattr(prod, "build_sheets", Mock())
    send = Mock()
    monkeypatch.setattr(prod, "_publish", send)
    prod.master(spec, allow_qc_fail=True)
    send.assert_not_called()
    with pytest.raises(SystemExit, match="人工复核"):
        prod.confirm_story(spec)
    prod.confirm_story(spec, note="已人工复核第 1 镜")
    prod._check_story_confirmed(spec)
    (spec.raw_dir / "shot_01_meta.json").unlink()
    with pytest.raises(SystemExit, match="未经人工确认"):
        prod._check_story_confirmed(spec)


@pytest.mark.parametrize("raw", ["{", "{}", '{"shot":2,"qc_failed":false}', '{"judge":"unknown"}'])
def test_incomplete_or_mismatched_metadata_is_pending(tmp_path, raw):
    spec = SimpleNamespace(shots=[{"idx": 1}], raw_dir=tmp_path)
    (tmp_path / "shot_01_meta.json").write_text(raw)
    issue, = prod.collect_failed(spec)
    assert issue["shot"] == 1 and issue["review_pending"] and issue["qc_failed"]
    assert prod._review_exceptions([issue])[0]["reasons"]
    assert not direction.review_take({"idx": 1}, {"qc_failed": False})["qc_failed"]


def test_moving_camera_and_listener_are_not_scored_as_locked_speech():
    beat = {"scale": "medium", "line": "是我盖的。", "focus": "陆", "speaker": "陆", "camera": "locked-off tripod"}
    dyn = {"gnm_face": {"face_scale_change": 2.7}}
    assert direction.acting_faults(beat, dyn)
    assert not direction.acting_faults({**beat, "camera": "slow push in"}, dyn)
    dyn["gnm_face"]["lip_frozen_flag"] = True
    assert not direction.acting_faults({**beat, "focus": "沈"}, dyn)
    assert not direction.acting_faults({**beat, "scale": "two_shot"}, dyn)
    assert direction.review_take(beat, {"judge": {"passed": True}, "dynamics": dyn})["qc_failed"]


def test_face_scale_not_measured_across_planned_cut():
    metric = dict(face_visible=True, core_sigma_px=.4, median_sigma_px=.4, lip_open=.02,
                  mouth_width=.4, ear=.2, brow_height=.2, yaw_proxy=.1, pitch_proxy=.1, gaze_x=0, gaze_y=0)
    samples = [{**metric, "face_width_ratio": w} for w in [.2]*14 + [.8]*14]
    check = gnm_face_qc.aggregate_gnm_face_sequence
    assert check(samples, eff_fps=8, cut_indices={14})["face_scale_change"] == 1
    assert check(samples, eff_fps=8)["face_scale_change"] == 4


def test_lcut_keeps_speech_and_respects_scene_boundaries(tmp_path, monkeypatch):
    current = {"idx": 13, "scene_id": "demo_s04_b03", "line": "我一块钱收了。", "speaker": "沈"}
    following = {"idx": 14, "scene_id": "demo_s04_b04", "beats": [{"focus": "陆", "scale": "closeup"}]}
    for override in ({"break_continuity": True}, {"reaction_cut": False}, {"line": "等等。"}, {"scene_id": "demo_s05_b01"}):
        assert direction.reaction_shift(current, {**following, **override}, 7.29, 2.4, 6.94, 24) == 0
    assert not direction.reaction_shift({**current, "audio_bridge": "hard"}, following, 7.29, 2.4, 6.94, 24)
    original = ["speech.mp4", "reaction.mp4"]
    segments, durations = original.copy(), [7.29, 2.4]
    trim = Mock()
    monkeypatch.setattr(direction, "vid", SimpleNamespace(has_audio=lambda *_: True,
                        trim_clip_video_end=trim, probe_duration=lambda *_: 6.5))
    subtitles = [[(5.73, 6.94, "我一块钱收了")], []]
    edits = direction.cut_to_reactions("ffmpeg", "ffprobe", tmp_path, [current, following],
                                      segments, durations, subtitles, 24, 16)
    trim.assert_called_once()
    assert edits[0]["cut_sec"] < subtitles[0][0][1] == 6.94
    assert segments[0] != original[0] and durations == [6.5, 2.4]
