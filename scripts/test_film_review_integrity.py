"""跨镜声纹、运镜、重拍和审片后的时间轴一致性。"""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from filmkit import production as prod
from filmkit.pipeline import direction, vlm_qc
from filmkit.pipeline.render_cache import RenderCache, write_record


def test_script_gentle_fade_takes_precedence_over_cliffhanger_emotion():
    fade = prod.vid.resolve_ending_fade
    assert fade("gentle_fade", ["reveal"]) == fade("fade", ["reveal"])
    assert fade("gentle_fade", ["reveal"])[2] == "fade"


def test_prop_visual_guard_and_qc_veto():
    from filmkit import cinematography as cine
    from filmkit.serve import engines

    for action in ["她把产权证递给对方", "He holds a dark crimson certificate booklet.",
                   "She slides a stamped bank transaction slip across the table.",
                   "She holds open a gold-embossed burgundy acquisition portfolio."]:
        for text in (cine.build_cinema_h3_prompt({"action": action}),
                     cine.build_multishot_scene_prompt({"beats": [{"action": action, "at": 0}]}),
                     engines.directed_action({"prompt": action}),
                     engines.build_h3_multimodal_prompt(action)):
            assert text.count("plain reverse") == 1
            assert engines.directed_action({"prompt": text}).count("plain reverse") == 1
    assert not cine.text_prop_direction("<d>[Chinese] 我把合同放在家里了。</d>")
    scores = {name + "_score": 9.5 for name in ("artifact", "framing", "identity", "style")}
    assert vlm_qc._score_dict_to_result(scores, 7)["passed"]
    result = vlm_qc._score_dict_to_result({**scores, "garbled_prop_text": True}, 7)
    assert not result["passed"] and "plain reverse" in result["fix_hint"]


@pytest.mark.parametrize("camera,ratio", [
    ("locked-off tripod close-up", 2.67),
    ("camera trucks smoothly left with small amplitude at steady speed", 1.89),
    ("camera pushes in deliberately with small amplitude", 2.72),
    ("locked_static", 4.0),
])
def test_scale_guard_in_review_and_selection(camera, ratio):
    shot = {"idx": 1, "camera": camera, "shot_scale": "medium"}
    dyn = {"gnm_face": {"face_scale_change": ratio}}
    good = {"passed": True}
    decision = vlm_qc.review_candidate(good, good, dyn, shot=shot)
    assert decision.face_failed and not decision.passed
    checked = direction.review_take(shot, {"judge": good, "dynamics": dyn})
    assert checked["qc_failed"] and "zoom" in direction.correction(checked)
    assert "zoom" in vlm_qc.motion_reroll_hint(dyn, has_speech=False, shot=shot)
    for override in ({"allow_scale_change": True}, {"max_face_scale_change": 5},
                     {"shot_scale": "two_shot"}, {"camera": "dolly_out"}, {"beats": [{}, {}]}):
        assert vlm_qc.review_candidate(good, good, dyn, shot={**shot, **override}).passed


def test_new_upload_and_bound_latent(tmp_path):
    spec = SimpleNamespace(stage_dir=tmp_path / "stage")
    client = SimpleNamespace(upload=lambda src: {"name": src.read_text()})
    video = tmp_path / "shot.mp4"
    lat = video.with_suffix(".latent")
    for value in [b"old", b"new"]:
        video.write_bytes(value)
        assert prod._upload(spec, client, video, "same.mp4") == value.decode()
    cache = RenderCache({}, None, tmp_path, lambda p: p.is_file(), True)
    cache.keys[video] = "one"
    lat.write_bytes(b"x" * 1025)
    cache.commit(video, with_latent=True)
    assert cache.verified_latent(video) == lat
    lat.write_bytes(b"y" * 1025)
    assert cache.verified_latent(video) is None
    lat.write_bytes(b"x" * 1025)
    video.write_bytes(b"v02")
    assert cache.verified_latent(video) is None
    assert not cache.check(video, "two")
    assert not lat.exists() and (cache.archive / lat.name).exists()
    video.write_bytes(b"v03")
    cache.commit(video)
    assert cache.verified_latent(video) is None


def test_voice_sample_cannot_follow_rejected_or_replaced_material(tmp_path, monkeypatch):
    clip = tmp_path / "shot.mp4"
    clip.write_bytes(b"v01")
    approved = {"shot": 1, "judge": {"passed": True}, "asr": {"passed": True}}
    shot = {"idx": 1}
    assert not prod._anchor_source_ok(shot, approved, clip)
    approved["raw_digest"] = prod.file_digest(clip)
    assert prod._anchor_source_ok(shot, approved, clip)
    for change in ({"asr_ok": False}, {"asr": {"passed": True, "degraded": True}},
                   {"judge": {"passed": False}}, {"asr": {"passed": True, "skipped": True}},
                   {"qc_failed": True}, {"review_pending": True}, {"voice_timbre": "invalid"},
                   {"voice_timbre": {"passed": False}}):
        assert not prod._anchor_source_ok(shot, {**approved, **change}, clip)
    voice = tmp_path / "v.wav"
    extract = Mock(side_effect=lambda ff, src, dest, **kw: dest.write_bytes(src.read_bytes()*6000))
    monkeypatch.setattr(prod.vid, "extract_voice_anchor", extract)
    assert prod._voice_sample("", "", clip, voice)
    assert prod._voice_sample("", "", clip, voice)
    extract.assert_called_once()
    write_record(RenderCache.record(clip), {"output": prod.file_digest(clip)})
    clip.write_bytes(b"v02")
    assert not prod._anchor_source_ok(shot, approved, clip)
    assert prod._voice_sample("", "", clip, voice)
    assert voice.read_bytes() == b"v02"*6000 and extract.call_count == 2
    monkeypatch.setattr(prod.vid, "extract_voice_anchor", Mock(return_value=True))
    assert not prod._voice_sample("", "", clip, tmp_path / "missing.wav")


def test_story_edit_decisions_bound_to_review(tmp_path):
    spec = prod.FilmSpec(slug="story", title="对白", shots=[{"idx": 1}], ref_files={},
                         h3_prompt=Mock(), film_dir=tmp_path)
    spec.raw_dir.mkdir()
    (spec.raw_dir / "shot_01_raw.mp4").write_bytes(b"video")
    write_record(spec.raw_dir / "shot_01_meta.json", {"shot": 1, "qc_failed": False,
                                                     "raw_digest": prod.file_digest(spec.raw_dir / "shot_01_raw.mp4")})
    story = prod._story_mp4_path(spec)
    story.write_bytes(b"story")
    plan = {"version": 1, "fps": 24, "transition": "", "clips": [{"idx": 1}], "edits": []}
    edit_file = tmp_path / ".story_edit.json"
    write_record(edit_file, plan)
    write_record(tmp_path / ".story_draft.json", prod._story_snapshot(spec, story))
    prod.confirm_story(spec)
    prod._check_story_confirmed(spec)
    spec.scene_transition = "dissolve"
    with pytest.raises(SystemExit, match="转场"):
        prod._validate_edit_plan(spec, plan)
    edit_file.write_text(json.dumps({**plan, "edits": [{"cut_sec": 1.2}]}))
    with pytest.raises(SystemExit, match="剧情版本"):
        prod._check_story_confirmed(spec)
