"""观看归因、样本隔离和累计战报的离线回归。"""
from __future__ import annotations

import time
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from filmkit.serve.analytics_feedback import build_retention_feedback_for_writers_room as feedback
from filmkit.serve.routes_optimization import ExternalMetricsBatchReq
from filmkit.serve.routes_publish import PublishAgentMetricEntry
from filmkit.serve.studio_store import StudioStore


@pytest.fixture()
def project(tmp_path):
    store = StudioStore(tmp_path / "studio.db")
    pid = store.create_project(name="试映", slug="preview")["id"]
    eps = [store.create_episode(pid, title=f"第{i}集", slug=f"ep0{i}")["id"] for i in (1, 2, 3)]
    return store, pid, eps


def test_cutoff_real_seconds_and_actual_end(project):
    store, pid, (e1, _, _) = project
    now = time.time()

    def play(visitor, seconds, duration):
        args = dict(visitor_hash=visitor, project_id=pid, episode_id=e1)
        store.record_watch_view(**args)
        store.record_watch_progress(**args, watched_sec=seconds, duration_sec=duration)

    with patch("filmkit.serve.store_analytics.time.time", return_value=now - 172800):
        play("old", 60, 60)
        play("repeat", 60, 60)
    play("short", 2, 3)
    play("nearly", 9, 10)
    play("done", 10, 10)
    store.record_watch_view(project_id=pid, episode_id=e1, visitor_hash="repeat")
    data = store.get_watch_analytics_overview(days=1)
    summary = data["summary"]
    assert summary["total_views"] == 4
    assert summary["hook_3s_rate"] == 50
    assert summary["retention_30s_rate"] == 0
    assert summary["avg_completion_rate"] == 50
    assert summary["full_watch_rate"] == 25
    assert data["by_episode"][0]["full_watch_rate"] == data["by_drama"][0]["full_watch_rate"] == 25
    assert data["retention_funnel"][3]["count"] == 1
    assert store.get_watch_analytics_overview(allowed_project_ids=set())["summary"]["total_views"] == 0


def test_only_ordered_second_episode_and_24h_after_finish(project):
    store, pid, (e1, e2, e3) = project
    start = time.time() - 3 * 86400

    def play(eid, vis, delta, seconds=60):
        args = dict(project_id=pid, episode_id=eid, visitor_hash=vis)
        with patch("filmkit.serve.store_analytics.time.time", return_value=start + delta):
            store.record_watch_view(**args)
        with patch("filmkit.serve.store_analytics.time.time", return_value=start + delta + seconds):
            store.record_watch_progress(**args, watched_sec=seconds, duration_sec=60)

    for visitor in ("hit", "late", "skip", "reverse", "abandon"):
        play(e1, visitor, 100)
    play(e2, "reverse", 0)
    play(e3, "skip", 180)
    play(e2, "late", 160 + 86401)
    play(e2, "abandon", 200, 1)
    play(e2, "hit", 160 + 86400, 3)
    data = store.get_watch_analytics_overview()
    for summary in (data["summary"], data["by_drama"][0]):
        assert summary["ep1_to_ep2_rate"] == 60
        assert summary["ep1_finished_uv"] == 5
        assert summary["ep2_after_finish_24h_uv"] == 1
        assert summary["ep2_after_finish_24h_rate"] == 20


def test_duration_thresholds_and_short_film_feedback(project, monkeypatch):
    store, pid, (short, tiny, long) = project
    monkeypatch.setenv("FILMKIT_RETENTION_MIN_SAMPLE", "3")
    for episode_id, duration in ((short, 20), (tiny, 2)):
        for vis in ("a", "b", "c"):
            args = dict(project_id=pid, episode_id=episode_id, visitor_hash=vis)
            store.record_watch_view(**args)
            store.record_watch_progress(**args, watched_sec=duration, duration_sec=duration)
    report = feedback(store, pid)
    assert report["metric_samples"]["hook_3s_rate"] == 3
    assert report["metrics"]["hook_3s_rate"] == 100
    assert report["metric_samples"]["retention_30s_rate"] == 0
    assert not report["metric_sufficient"]["retention_30s_rate"]
    assert "30 秒留存" not in report["prompt_block"]

    # 同集只上报开播的观众也算在适用的分母里，片长等于门槛时该项有效。
    store.record_watch_view(project_id=pid, episode_id=short, visitor_hash="early")
    for vis in ("a", "early"):
        args = dict(project_id=pid, episode_id=long, visitor_hash=vis)
        store.record_watch_view(**args)
        if vis == "a":
            store.record_watch_progress(**args, watched_sec=30, duration_sec=30)
    data = store.get_watch_analytics_overview()
    for stats in (data["summary"], data["by_drama"][0]):
        assert stats["hook_3s_samples"] == 6 and stats["hook_3s_rate"] == 66.7
        assert stats["retention_30s_samples"] == 2 and stats["retention_30s_rate"] == 50
    assert data["retention_funnel"][1]["base"] == 6
    assert data["retention_funnel"][2]["base"] == 2
    rows = {r["episode_id"]: r for r in data["by_episode"]}
    assert rows[tiny]["hook_3s_samples"] == rows[short]["retention_30s_samples"] == 0
    assert rows[long]["retention_30s_samples"] == 2
    store.record_external_platform_metric(pid, platform="douyin", views=3, retention_30s_rate=100)
    report = feedback(store, pid)
    assert report["metric_samples"]["retention_30s_rate"] == 5
    assert report["metrics"]["retention_30s_rate"] == 80


def test_legacy_missing_duration_and_eligible_visitors(project, monkeypatch):
    store, pid, eps = project
    monkeypatch.setenv("FILMKIT_RETENTION_MIN_SAMPLE", "3")
    for vis in ("a", "b", "c"):
        store.record_watch_view(project_id=pid, episode_id=eps[0], visitor_hash=vis)
    for key in ("hook_3s_rate", "retention_30s_rate"):
        assert feedback(store, pid)["metric_samples"][key] == 0
    for eid in eps[1:]:
        for vis in ("a", "b"):
            args = dict(project_id=pid, episode_id=eid, visitor_hash=vis)
            store.record_watch_view(**args)
            store.record_watch_progress(**args, watched_sec=30 if vis == "a" else 1)
    report = feedback(store, pid)
    for key in ("hook_3s_rate", "retention_30s_rate"):
        assert report["metric_samples"][key] == 4 and report["metrics"][key] == 50
        assert not report["metric_sufficient"][key]


def test_report_identity_window_and_missing_not_zero(project):
    store, pid, (e1, _, _) = project
    base = dict(platform="douyin", episode_id=e1, version="A")
    first = store.record_external_platform_metric(pid, **base, views=400, completion_rate=1, note="原备注")
    duplicate = store.record_external_platform_metric(pid, **base, views=400, completion_rate=1, note="重复录入")
    assert duplicate["duplicate"] and duplicate["id"] == first["id"] and duplicate["note"] == "原备注"
    store.record_external_platform_metric(pid, **base, views=500, completion_rate=0, window="7d")
    store.record_external_platform_metric(pid, **dict(base, version="B"), views=500, hook_3s_rate=80, completion_rate=40)
    store.record_external_platform_metric(pid, platform="douyin", views=1000, hook_3s_rate=8)
    assert len(store.list_external_platform_metrics(pid)) == 4
    fb = feedback(store, pid)
    assert fb["external_views"] == 1000
    assert fb["metric_samples"]["hook_3s_rate"] == 500
    assert fb["metrics"]["hook_3s_rate"] == 80
    assert fb["metrics"]["avg_completion_rate"] == 20
    assert fb["metric_samples"]["retention_30s_rate"] == 0
    a = next(row for row in fb["segments"] if row["version"] == "A")
    assert a["hook_3s_rate"] is None and a["completion_rate"] == 0
    assert a["window"] == "7d"
    assert "30 秒留存" not in fb["prompt_block"]


def test_no_global_fallback_or_cross_project_records(project, monkeypatch):
    store, pid, (e1, _, _) = project
    other = store.create_project(name="禁止串用", slug="other")["id"]
    store.record_external_platform_metric(other, platform="douyin", views=123456, hook_3s_rate=12)
    with pytest.raises(ValueError):
        store.record_external_platform_metric(other, platform="douyin", episode_id=e1, views=100)
    assert feedback(store, pid)["scope"] == "cold_start"
    store.record_external_platform_metric(pid, platform="douyin", views=4, hook_3s_rate=10)
    monkeypatch.setenv("FILMKIT_RETENTION_MIN_SAMPLE", "50")
    fb = feedback(store, pid)
    assert fb["sample_views"] == 4 and not fb["sample_sufficient"] and fb["minimum_sample"] == 50
    assert fb["top_dramas"] == [] and "样本不足" in fb["prompt_block"]
    assert "禁止串用" not in str(fb)
    store.record_external_platform_metric(pid, platform="douyin", views=50, hook_3s_rate=0)
    assert feedback(store, pid)["sample_sufficient"]


def test_shared_validation_and_batch():
    for model in (ExternalMetricsBatchReq, PublishAgentMetricEntry):
        with pytest.raises(ValidationError):
            model(platform="douyin", completion_rate=-1)
        with pytest.raises(ValidationError):
            model(platform="douyin", window="z" * 65)
        assert model(platform="douyin", views=123).completion_rate is None
    item = ExternalMetricsBatchReq(items=[{"platform": " douyin ", "completion_rate": 0}]).items[0]
    assert item.platform == "douyin" and item.completion_rate == 0
    explicit_empty = ExternalMetricsBatchReq(items=[{"platform": "douyin", "views": 10}], platform="")
    assert explicit_empty.platform == "" and len(explicit_empty.items) == 1


def test_sequel_conversion_survives_ep1_rewatch_and_flush_race(project):
    store, pid, (e1, e2, _) = project
    start = time.time() - 3 * 86400
    # 1) 观众第 1 天完播第 1 集并立刻追看第 2 集，第 2 天重温第 1 集覆盖 updated_at，不应抹掉首次完播转化。
    for ts, eid, w in (
        (start + 10, e1, None),
        (start + 70, e1, 60),
        (start + 80, e2, None),
        (start + 95, e2, 15),
        (start + 90000, e1, None),
        (start + 90060, e1, 60),
    ):
        with patch("filmkit.serve.store_analytics.time.time", return_value=ts):
            if w is None:
                store.record_watch_view(project_id=pid, episode_id=eid, visitor_hash="rewatcher")
            else:
                store.record_watch_progress(project_id=pid, episode_id=eid, visitor_hash="rewatcher", watched_sec=w, duration_sec=60)
    # 2) 观众播完瞬间秒切第 2 集，第 1 集尾帧进度比第 2 集开播晚 0.2s 到达，仍应记入续看转化。
    for ts, eid, w in (
        (start + 200, e1, None),
        (start + 260.0, e2, None),
        (start + 260.2, e1, 60),
        (start + 275.0, e2, 15),
    ):
        with patch("filmkit.serve.store_analytics.time.time", return_value=ts):
            if w is None:
                store.record_watch_view(project_id=pid, episode_id=eid, visitor_hash="fast_switch")
            else:
                store.record_watch_progress(project_id=pid, episode_id=eid, visitor_hash="fast_switch", watched_sec=w, duration_sec=60)
    summary = store.get_watch_analytics_overview()["summary"]
    assert summary["ep1_finished_uv"] == 2
    assert summary["ep2_after_finish_24h_uv"] == 2
    assert summary["ep2_after_finish_24h_rate"] == 100.0
