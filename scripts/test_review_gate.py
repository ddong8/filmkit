"""从视觉评分异常到实际选片、复用缓存及演播台准入的离线回归。"""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from make_film import _best_qc_candidate, _candidate_request
from filmkit.pipeline import shots, vlm_qc as qc
from filmkit.pipeline.render_cache import RenderCache, digest
from filmkit.serve import studio_store


GOOD = {"passed": True, "skipped": False, "overall_score": 8.4}
LEGACY_TIMEOUT = {"passed": True, "skipped": True, "overall_score": 10.0, "degraded": True}
SILENT = {"passed": True, "skipped": True, "reason": "disabled_or_silent"}


@pytest.fixture
def clip(tmp_path, monkeypatch):
    path = tmp_path / "shot_01.mp4"
    path.write_bytes(b"clip")
    monkeypatch.setattr(qc, "resolve_vlm_credentials", lambda _: ("", "", "", ""))
    monkeypatch.setattr(qc, "build_qc_strip", Mock())
    return path


def test_http_timeout_retries_same_strip_without_video_reroll(clip, monkeypatch):
    resolver = Mock(side_effect=AssertionError("注入评分器后不得读取宿主机凭据"))
    monkeypatch.setattr(qc, "resolve_vlm_credentials", resolver)
    call = Mock(side_effect=TimeoutError("timed out"))
    report = qc.evaluate_shot_clip(clip, vision_caller=call)
    assert call.call_count == 2
    assert call.call_args_list[0] == call.call_args_list[1]
    assert qc.review_pending(report) and not qc.review_passed(report)
    assert report["skipped"] and report["overall_score"] == 0
    assert qc.review_score(LEGACY_TIMEOUT) == 0
    assert not qc.review_passed(LEGACY_TIMEOUT)
    scores = json.dumps({k + "_score": 8.0 for k in ("identity", "style", "framing", "artifact")})
    recovered = qc.evaluate_shot_clip(clip, vision_caller=Mock(side_effect=[TimeoutError(), scores]))
    assert qc.review_passed(recovered) and qc.review_score(recovered) == 8
    resolver.assert_not_called()


@pytest.mark.parametrize("text", ["{}", "unavailable", '{"identity_score": 10}', '{"identity_score": "NaN"}'])
def test_missing_or_invalid_visual_response_is_not_a_passing_score(clip, text):
    report = qc.evaluate_shot_clip(clip, vision_caller=lambda *_: text)
    assert qc.review_pending(report) and not report["passed"]
    assert qc.review_score(report) == 0


@pytest.mark.parametrize("enabled, reason", [(False, "disabled"), (True, "no_api_key")])
def test_offline_or_disabled_not_rejected_or_high_scored(clip, enabled, reason):
    report = qc.evaluate_shot_clip(clip, settings={"vlm_qc_enabled": enabled})
    assert report["reason"] == reason and report["skipped"]
    assert qc.review_passed(report) and not qc.review_pending(report)
    assert qc.review_score(report) == 0
    decision = qc.review_candidate(report, SILENT)
    assert decision.passed and not decision.suffix


def test_same_gate_for_gnm_and_asr_and_legacy_vision():
    measured = qc.review_candidate(GOOD, SILENT)
    pending = qc.review_candidate(LEGACY_TIMEOUT, {"passed": True, "match_ratio": 1})
    pending_audio = qc.review_candidate(GOOD, {"skipped": True, "passed": True, "reason": "error:timeout"})
    gnm = qc.review_candidate(GOOD, SILENT, {"gnm_face": {"dead_stare_flag": True, "gnm_face_score": .43}})
    assert measured.rank > gnm.rank > pending.rank
    assert not gnm.passed and gnm.suffix.endswith("+gnm0.43!")
    assert pending.suffix.endswith("+pending!") and pending_audio.suffix.endswith("+pending!")
    records = [
        {"active_candidate": {"source": "comfy_h3" + decision.suffix + "+fl:diffusion"}}
        for decision in [measured, pending, gnm, pending_audio]
    ]
    assert studio_store.qc_failed_shot_numbers(records) == [2, 3, 4]
    assert qc.review_candidate(GOOD, {"passed": False, "match_ratio": 0}).score == 5.04


def test_visual_reroll_keeps_all_fixes_outside_soundscape():
    face = {"dead_stare_flag": True, "lip_frozen_flag": True}
    dyn = {"stiff_flag": True, "gnm_face": face}
    hint = qc.motion_reroll_hint(dyn, has_speech=False)
    assert "blink" in hint and "speaker" not in hint
    assert "speaker" in qc.motion_reroll_hint(dyn, has_speech=True)
    base = "Slow dolly in.\noverall_soundscape: rain"
    fixed = qc.build_reroll_prompt(base, "Preserve the key prop")
    fixed = qc.build_reroll_prompt(fixed, hint)
    assert qc.build_reroll_prompt(fixed, hint) == fixed
    assert fixed.count("QC correction:") == 2
    assert fixed.count("Never cut away to an empty background") == 1
    assert "Slow dolly in." in fixed and fixed.endswith("overall_soundscape: rain")


def test_incomplete_check_is_not_a_reason_to_generate_again(clip, monkeypatch):
    def render(client, graph, destination, *args, **kwargs):
        Path(destination).write_bytes(b"take")

    run = Mock(side_effect=render)
    monkeypatch.setattr(shots, "run_graph", run)
    monkeypatch.setattr(shots.graphs, "h3_graph", Mock())
    cfg = {"title": "test", "width": 768, "height": 1344, "timeout_generate": 10,
           "vlm_qc_enabled": True, "vlm_qc_max_retries": 2, "vlm_qc_network_retries": 0}
    vision = Mock(side_effect=TimeoutError())
    shots.generate_shot(object(), cfg, {}, 1, {"prompt": "two actors"}, 124, clip, vlm_qc_caller=vision)
    assert run.call_count == vision.call_count == 1
    [failure] = shots.collect_qc_failures([clip])
    assert failure["review_pending"] and failure["qc_failed"] and not failure["passed"]
    assert clip.read_bytes() == b"take"


def test_cached_legacy_timeout_and_missing_review_report(clip, tmp_path):
    report = shots.qc_report_path(clip)
    report.write_text(json.dumps({"qc_failed": False, "passed": True, "vlm": LEGACY_TIMEOUT}), encoding="utf-8")
    [failure] = shots.collect_qc_failures([clip])
    assert failure["review_pending"] and failure["qc_failed"]
    cache = RenderCache({}, tmp_path / "cfg", tmp_path, Path.is_file, False)
    cache.keys[clip] = "version"
    cache.commit(clip)
    assert cache.check(clip, "version")
    report.write_text("broken", encoding="utf-8")
    assert shots.collect_qc_failures([clip])[0]["review_pending"]
    with pytest.raises(SystemExit, match="质检报告"):
        cache.check(clip, "version")
    report.unlink()
    with pytest.raises(SystemExit, match="质检报告"):
        cache.check(clip, "version")


def test_cli_auto_pick_reuses_cached_takes_and_preserves_order(tmp_path):
    cfg = {"candidates": 5, "vlm_qc_enabled": True}
    gen = tmp_path / "shot_gen.mp4"
    cache = RenderCache(cfg, tmp_path / "cfg", tmp_path, Path.is_file, False)
    reports = [
        LEGACY_TIMEOUT,
        {"passed": False, "overall_score": 9.7},
        {"passed": True, "overall_score": 7.4},
        GOOD,
        GOOD,
    ]
    candidates = {}
    for k, visual in enumerate(reports, 1):
        path = tmp_path / f"shot_c{k}.mp4"
        candidates[k] = path
        assert not cache.check(path, digest(("base", k)))
        path.write_bytes(bytes([k]))
        shots.write_qc_report(path, {"passed": visual["passed"], "vlm": visual, "asr": SILENT})
        cache.commit(path)
    pick, key = _candidate_request(cfg, {}, "base", gen)
    assert pick is None and _best_qc_candidate(candidates) == 4
    assert not cache.check(gen, key)
    gen.write_bytes(candidates[4].read_bytes())
    cache.commit(gen)
    assert cache.check(gen, _candidate_request(cfg, {}, "base", gen, preserve_selection=True)[1], required=True)
    explicit, manual_key = _candidate_request(cfg, {"pick": 1}, "base", gen)
    assert explicit == 1 and not cache.check(gen, manual_key)
    assert all(cache.check(c, digest(("base", k))) for k, c in candidates.items())
    assert _candidate_request(cfg, {"pick": 3}, "base", gen)[0] == 3


def test_cli_approved_legacy_selection_and_disabled_checks_unchanged(tmp_path):
    gen = tmp_path / "shot_gen.mp4"
    cfg = {"candidates": 2, "vlm_qc_enabled": True}
    legacy_key = digest(("base", 1, 2))
    cache = RenderCache(cfg, tmp_path / "cfg", tmp_path, Path.is_file, False)
    cache.keys[gen] = legacy_key
    gen.write_bytes(b"approved")
    cache.commit(gen)
    assert _candidate_request(cfg, {}, "base", gen, preserve_selection=True) == (1, legacy_key)
    assert cache.check(gen, legacy_key, required=True)
    assert _candidate_request({"candidates": 2}, {}, "base", gen) == (1, legacy_key)
    asr_only = {"candidates": 2, "asr_qc_enabled": True}
    assert _candidate_request(asr_only, {}, "base", gen) == (1, legacy_key)
    assert _candidate_request(asr_only, {"dialogue": "等一下。"}, "base", gen)[0] is None
    assert _best_qc_candidate({2: gen, 3: gen}) == 2
