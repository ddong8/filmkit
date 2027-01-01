"""调度、取消和剧集复核的离线回归，不连接真实算力。"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from io import StringIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import call, patch

import pytest
import yaml
from fastapi import HTTPException

from filmkit.comfy import ComfyClient
from filmkit.pipeline import budget
from filmkit.pipeline import render_cache
from filmkit.serve.routes_series_workflow import ConfirmAndUpscaleReq
from filmkit.serve.scheduler import Scheduler
from filmkit.serve.store import TaskStore
from filmkit.serve.studio_api import create_studio_router
from filmkit.serve.studio_schemas import ConfirmStoryReq
from filmkit.serve.studio_store import StudioStore
from filmkit.serve.worker import Worker

GPU = "engine: h3\nshots: [{prompt: demo}]"
LOCAL = "engine: external\nshots: [{clip: fixture.mp4}]"


@pytest.fixture
def queue(tmp_path):
    with closing(TaskStore(tmp_path / "queue.db")) as store:
        yield Scheduler(store, tmp_path, python=sys.executable, vram_check=False)


@pytest.fixture
def studio(tmp_path):
    with closing(StudioStore(tmp_path / "studio.db")) as db:
        yield db


def endpoints(studio, queue):
    compute = SimpleNamespace(get_status=lambda: {"status": "ready", "comfy_url": "https://gpu.invalid"})
    # 只调用同步路由，不启动生产后台的批量续跑轮询，避免污染 SQL 次数与临时库生命周期。
    srv = SimpleNamespace(root=queue.root, studio=studio, scheduler=queue, compute=compute,
                          public_task=lambda t: t, _stopping=True)
    router = create_studio_router(srv, studio, lambda: None)
    return {(r.path, m): r.endpoint for r in router.routes if hasattr(r, "methods") for m in r.methods}


@pytest.mark.parametrize("n", [199, 200, 1000])
def test_free_gpu_visible_behind_busy_host(queue, n):
    queue._active["busy"] = {"slot": "A", "host": "A"}
    for i in range(n):
        queue.submit(str(i), GPU, "A", str(i), priority=1)
    b = queue.submit("b", GPU, "B", "b")
    with patch.object(queue, "_spawn") as spawn:
        queue._dispatch_once()
    assert queue.store.get(b["id"])["status"] == "running"
    assert spawn.call_count == 1 and spawn.call_args.args[2] == "B"


def test_rebind_and_keepalive_beyond_first_page(queue):
    for i in range(201):
        queue.submit(str(i), LOCAL, "local", str(i))
    assert not queue.has_active_comfy_tasks()
    task = queue.submit("last", GPU, "auto", "last")
    assert queue.has_active_comfy_tasks()
    assert queue.rebind_queued_comfy_host("B") == 1
    assert queue.store.get(task["id"])["host"] == "B"
    assert not queue.store.claim(task["id"], slot="auto", expected_host="auto")
    assert queue.store.claim(task["id"], slot="B", expected_host="B")
    with closing(TaskStore(queue.store.db_path)) as db:
        other = Scheduler(db, queue.root, python=sys.executable)
        assert other.has_active_comfy_tasks()
        assert queue.store.finish(task["id"], "succeeded", attempt=1)
        assert not other.has_active_comfy_tasks()


def test_cursor_ties_and_queue_shrinking(queue):
    with patch("filmkit.serve.store.time.time", return_value=42):
        for i in range(18):
            queue.submit(str(i), GPU, f"h{i}", str(i), priority=i % 3 - 1)
    expected = [t["id"] for t in queue.store.list_tasks(status="queued")]
    actual = []
    for task in queue.store.iter_queued(page_size=3):
        assert queue.store.claim(task["id"], slot=task["host"])
        actual.append(task["id"])
    assert actual == expected


def test_studio_redrive_routing_and_vram(studio, queue):
    from filmkit.serve.routes_script_review import check_shoot_review

    pid = studio.create_project("route")["id"]
    eid = studio.create_episode(pid, "clip")["id"]
    sid = studio.add_shot(eid, shot_type="clip", dialogue="甲：你好")["id"]
    (queue.root / "clip.mp4").write_bytes(b"fixture")
    studio.add_shot_candidate(sid, path="clip.mp4", kind="clip", source="h3")
    studio.update_settings({"tts_engine": "cosyvoice", "lip_redrive_mode": "auto", "upscale_enabled": False})
    render = endpoints(studio, queue)["/api/studio/episodes/{eid}/render", "POST"]
    # 既有成片允许只重驱口型，无动作描述时仍不可重拍，也不能绕过明确的审定要求。
    with pytest.raises(HTTPException, match="缺少画面动作描述"):
        check_shoot_review(studio, eid)
    with pytest.raises(HTTPException, match="缺少画面动作描述"):
        check_shoot_review(studio, eid, compiled_shots=[{"clip": "../other.mp4"}])
    studio.update_settings({"require_script_approval_before_shoot": True})
    with pytest.raises(HTTPException, match="审定通过"):
        render(eid)
    assert not queue.store.list_tasks()
    studio.update_settings({"require_script_approval_before_shoot": False})
    task = render(eid)["task"]
    assert task["host"] == "https://gpu.invalid"
    assert budget.needs_lips(yaml.safe_load(task["config_text"]))
    assert queue._est_peak(task) == budget.LIPS_PEAK_GB
    queue.vram_check = True
    with patch.object(queue, "_probe_free_vram", return_value=0) as probe:
        assert not queue._vram_ok(task)
        probe.assert_called_once_with(task["host"])
    studio.update_settings({"lip_redrive_mode": "off"})
    local = render(eid)["task"]
    assert local["host"] == "local" and not queue._task_needs_comfy(local)
    assert not budget.needs_lips({"redrive_dubbed_lips": True, "shots": [{"clip": "silent.mp4"}]})


def test_cloud_only_and_mixed_route_budget(queue, studio, monkeypatch):
    import make_film
    from filmkit.pipeline.preflight import preflight

    pid = studio.create_project("cloud")["id"]
    eid = studio.create_episode(pid, "cloud", engine="h3")["id"]
    studio.add_shot(eid, shot_type="comfy", prompt="outdoor", engine_override="openai_compat")
    api = endpoints(studio, queue)
    task = api["/api/studio/episodes/{eid}/render", "POST"](eid)["task"]
    assert task["host"] == "local" and queue._est_peak(task) == 0
    cfg = yaml.safe_load(task["config_text"])
    cfg["shots"][0]["dialogue"] = ["甲：你好", "乙：早上好"]
    cfg_path = queue.root / "cloud.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    with patch.object(ComfyClient, "discover", side_effect=AssertionError("云端生成不应连接本地显卡")), \
         patch.object(sys, "argv", ["make_film.py", str(cfg_path), "--check"]):
        make_film.main()
    cfg.update(redrive_dubbed_lips=True)
    # 本镜最初是空镜，后加台词仍保留剪辑台关闭口型的选择。
    assert cfg["shots"][0]["lip_sync"] is False and budget.queued_peak_gb(cfg) == 0
    cfg["shots"][0]["lip_sync"] = True
    assert budget.queued_peak_gb(cfg) == budget.LIPS_PEAK_GB
    client = SimpleNamespace(has_node=lambda node: True, combo_options=lambda *args: [])
    with patch("filmkit.pipeline.preflight._check_lips_models") as lips:
        assert preflight(client, cfg, False, True)[0] == {}
        lips.assert_called_once()
    cfg["shots"].append({"engine_override": "comfy_h3", "prompt": "portrait"})
    assert budget.needs_lips(cfg, {1}) and not budget.needs_lips(cfg, {2})
    assert not budget.needs_generation(cfg, {1}) and budget.needs_generation(cfg, {2})
    assert budget.queued_peak_gb(cfg) == budget.H3_BF16_PEAK_GB
    monkeypatch.setenv("VIDEO_API_BASE_URL", "https://cloud.invalid")
    monkeypatch.setenv("VIDEO_API_KEY", "test")
    auto = {"video_i2v_engine": "auto", "shots": [{"shot_scale": "wide"}]}
    assert not budget.needs_generation(auto)
    assert make_film._resolve_cli_shot_engine(auto, auto["shots"][0])[0] == "openai_compat"


def test_budget_precision_and_quantized_fallback(queue):
    cfg = {"engine": "h3", "shots": [{"prompt": "portrait"}], "diffusion": "pruned_bf16",
           "width": 768, "height": 1344, "length": 124, "upscale": True}
    task = queue.submit("fallback", yaml.safe_dump(cfg), "gpu", "draft")
    assert queue._est_peak(task) == budget.estimate(cfg, True, False, 0)[1] == budget.H3_BF16_PEAK_GB
    queue.vram_check = True
    light = ["minimax_h3_fl2va_pruned_int8.safetensors"]
    with patch.object(queue, "_probe_free_vram", return_value=24), \
         patch.object(ComfyClient, "combo_options", side_effect=[
             light, light + ["minimax_h3_fl2va_pruned_bf16.safetensors"], [],
         ]) as weights:
        assert queue._vram_ok(task) and queue._vram_ok(task)
        assert weights.call_count == 1
        assert not queue._vram_ok(dict(task, host="both"))
        assert not queue._vram_ok(dict(task, host="unknown"))
        with patch.object(queue, "_probe_free_vram", return_value=22):
            assert not queue._vram_ok(task)  # 量化可用，但后续超分还要保留余量。
    cfg.update(engine="ltx25", width=832, height=448)
    assert budget.queued_peak_gb(cfg) == budget.estimate(cfg, True, False, 0)[1]


@pytest.mark.parametrize("config", [LOCAL, GPU])
def test_worker_cancel_only_own_prompts(queue, config):
    task = queue.submit("cancel", config, "https://shared.invalid", "clip")
    task["log_path"] = str(queue.root / "log")
    worker = Worker(task, queue.root, None)
    client_id = worker._comfy_id

    def start(*args, **kwargs):
        if config == GPU:
            assert kwargs["env"]["FILMKIT_COMFY_CLIENT_ID"] == client_id
        worker.request_cancel()
        return SimpleNamespace(pid=42, returncode=-1, stdout=StringIO(""))

    mine = [1, "own", {}, {"client_id": client_id}]
    other = [2, "other", {}, {"client_id": "unrelated"}]
    pending = [3, "queued", {}, {"client_id": client_id}]
    before = {"queue_running": [other], "queue_pending": [mine, pending, other]}
    after = {"queue_running": [mine, other, [0, "unknown"]]}
    with patch("filmkit.serve.worker.subprocess.Popen", start), patch("filmkit.serve.worker._kill_tree") as kill, \
         patch.object(ComfyClient, "get", side_effect=[before, after]) as get, patch.object(ComfyClient, "post") as post:
        assert worker.run()["status"] == "canceled"
    kill.assert_called_once()
    if config == LOCAL:
        get.assert_not_called()
        post.assert_not_called()
    else:
        assert post.call_args_list == [
            call("/queue", {"delete": ["own", "queued"]}), call("/interrupt", {"prompt_id": "own"}),
        ]


def test_queue_owner_set_in_child(monkeypatch):
    monkeypatch.setenv("FILMKIT_COMFY_CLIENT_ID", "owner")
    client = ComfyClient("https://fixture.invalid")
    with patch.object(client, "post", return_value={"prompt_id": "p"}) as submit:
        assert client.submit({}) == "p"
    assert submit.call_args.args[1]["client_id"] == "owner"


def test_review_content_and_derived_clip(studio, tmp_path):
    pid = studio.create_project("assets")["id"]
    eid = studio.create_episode(pid, "review")["id"]
    sid = studio.add_shot(eid, shot_type="clip")["id"]
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"first")
    first = studio.add_shot_candidate(sid, path=clip.name, kind="clip", source="upload")["active_candidate_id"]

    def check(expected):
        assert studio.get_episode(eid)["story_confirmed"]
        assert studio.get_episode(eid)["media_confirmed"] is expected
        assert studio.list_episodes(pid)[0]["media_confirmed"] is expected
        assert studio.media_reviewed(eid, verify_files=True) is expected

    studio.confirm_episode_story(eid)
    with patch("filmkit.pipeline.render_cache.file_digest", side_effect=AssertionError("列表不应重读未变视频")):
        assert studio.list_episodes(pid)[0]["media_confirmed"]
    original = clip.stat()
    clip.write_bytes(b"other")
    os.utime(clip, ns=(original.st_atime_ns, original.st_mtime_ns))
    check(False)
    studio.confirm_episode_story(eid)
    check(True)
    (tmp_path / "up.mp4").write_bytes(b"upscaled")
    studio.add_shot_candidate(sid, path="up.mp4", kind="clip", source="seedvr2", derived_from=first)
    check(True)
    studio.update_shot(sid, active_candidate_id=first)
    check(True)
    clip.unlink()
    check(False)
    studio.confirm_episode_story(eid)
    check(False)


def test_stale_preview_never_confirms_an_unseen_clip(studio, queue):
    pid = studio.create_project("project")["id"]
    eid = studio.create_episode(pid, "preview")["id"]
    sid = studio.add_shot(eid, shot_type="clip")["id"]
    path = queue.root / "review.mp4"
    path.write_bytes(b"old")
    studio.add_shot_candidate(sid, path=path.name, kind="clip", source="upload")
    api = endpoints(studio, queue)
    req = SimpleNamespace(state=SimpleNamespace(user=None))
    detail = api["/api/studio/episodes/{eid}", "GET"]
    confirm = api["/api/studio/episodes/{eid}/confirm-story", "POST"]
    upscale = api["/api/studio/episodes/{eid}/confirm-and-upscale", "POST"]
    old = detail(req, eid)
    assert "revision" not in studio.get_shot(sid)["active_candidate"]
    path.write_bytes(b"replacement")
    new = detail(req, eid)
    assert old["shots"][0]["active_candidate"]["revision"] != new["shots"][0]["active_candidate"]["revision"]
    version = old["preview_version"]
    with pytest.raises(HTTPException) as stale:
        confirm(req, eid, ConfirmStoryReq(preview_version=version))
    assert stale.value.status_code == 409
    with pytest.raises(HTTPException) as stale:
        upscale(eid, ConfirmAndUpscaleReq(preview_version=version))
    assert stale.value.status_code == 409
    assert not studio.get_episode(eid)["story_confirmed"]
    studio.update_shot(sid, tts_preview_path="preview.mp3")
    assert new["preview_version"] == detail(req, eid)["preview_version"]
    assert confirm(req, eid, ConfirmStoryReq(preview_version=new["preview_version"]))["episode"]["media_confirmed"]
    studio.update_shot(sid, dialogue="甲：新的对白")
    with pytest.raises(HTTPException) as stale:
        confirm(req, eid, ConfirmStoryReq(preview_version=new["preview_version"]))
    assert stale.value.status_code == 409 and not studio.get_episode(eid)["story_confirmed"]
    path.unlink()
    assert detail(req, eid)["shots"][0]["active_candidate"]["revision"] == "missing"
    assert studio.list_episodes(pid, with_stats=True)[0]["ready_count"] == 0
    path.touch()
    assert detail(req, eid)["shots"][0]["active_candidate"]["revision"] == "missing"
    with pytest.raises(HTTPException) as missing:
        api["/api/studio/episodes/{eid}/render", "POST"](eid)
    assert missing.value.status_code == 400 and "素材缺失" in missing.value.detail


@pytest.mark.parametrize("action", ["dialogue", "replace", "revoke"])
def test_concurrent_edits_do_not_wait_for_or_get_overwritten_by_review(studio, tmp_path, action):
    pid = studio.create_project("project")["id"]
    eid = studio.create_episode(pid, "cut")["id"]
    shots = studio.replace_episode_shots(eid, [{"shot_type": "clip"}] * 2)
    for i, shot in enumerate(shots):
        path = tmp_path / f"{i}.mp4"
        path.write_bytes(b"original")
        studio.add_shot_candidate(shot["id"], path=path.name, kind="clip", source="upload")
    if action == "revoke":
        studio.confirm_episode_story(eid)
    reading, proceed = Event(), Event()
    original_digest = render_cache.file_digest

    def slow_digest(path):
        if path.name == "1.mp4":
            reading.set()
            assert proceed.wait(8)
        return original_digest(path)

    with patch.object(render_cache, "file_digest", slow_digest), ThreadPoolExecutor(2) as pool:
        review = pool.submit(studio.confirm_episode_story, eid)
        try:
            assert reading.wait(5)
            assert pool.submit(studio.get_episode, eid).result(timeout=3)
            if action == "replace":
                (tmp_path / "0.mp4").write_bytes(b"unseen")
            elif action == "revoke":
                pool.submit(studio.confirm_episode_story, eid, False).result(timeout=3)
            else:
                pool.submit(studio.update_shot, shots[0]["id"], dialogue="新对白").result(timeout=3)
        finally:
            proceed.set()
        with pytest.raises(ValueError, match="复核期间"):
            review.result(timeout=5)
    assert not studio.get_episode(eid)["story_confirmed"]
    if action == "dialogue":
        assert studio.get_shot(shots[0]["id"])["dialogue"] == "新对白"


def test_legacy_review_preview_cache_never_bypasses_strict_checks(studio, tmp_path):
    pid = studio.create_project("project")["id"]
    eid = studio.create_episode(pid, "old")["id"]
    sid = studio.add_shot(eid, shot_type="clip")["id"]
    path = tmp_path / "old.mp4"
    path.write_bytes(b"old")
    studio.add_shot_candidate(sid, path=path.name, kind="clip", source="upload")
    studio.confirm_episode_story(eid)
    selection = studio._review_snapshot(studio._selection_rows(eid))
    del selection[sid]["stamps"]
    with studio._conn:
        studio._conn.execute("UPDATE episode_reviews SET selection_json=? WHERE episode_id=?", (json.dumps(selection), eid))
    with patch.object(render_cache, "file_digest", wraps=render_cache.file_digest) as read:
        assert studio.get_episode(eid)["media_confirmed"]
        assert studio.list_episodes(pid)[0]["media_confirmed"]
        assert read.call_count == 1
        assert studio.media_reviewed(eid, verify_files=True)
        assert read.call_count == 2
        path.write_bytes(b"new file")
        assert not studio.media_reviewed(eid)
        assert read.call_count == 3
    for damaged in ("{", json.dumps({sid: "invalid"})):
        with studio._conn:
            studio._conn.execute("UPDATE episode_reviews SET selection_json=? WHERE episode_id=?", (damaged, eid))
        assert not studio.media_reviewed(eid)
        assert not studio.list_episodes(pid)[0]["media_confirmed"]


def test_lists_constant_queries_and_visibility(studio, queue):
    pid = studio.create_project("public", tenant_id="team")["id"]
    studio.create_project("private", tenant_id="team", visibility="private", owner_id="other")
    studio.create_project("other", tenant_id="another")
    studio.create_character(pid, "甲")
    studio.create_scene(pid, "街道")
    empty = studio.create_episode(pid, "empty")["id"]
    (queue.root / "s.mp4").write_bytes(b"fixture")
    for i in range(12):
        eid = studio.create_episode(pid, str(i))["id"]
        shots = studio.replace_episode_shots(eid, [
            {"shot_type": "comfy", "duration": 2.3}, {"shot_type": "image", "duration": 3.4},
            {"shot_type": "clip", "duration": 1.5},
        ])
        studio.add_shot_candidate(shots[2]["id"], path="s.mp4", kind="clip", source="upload")
        studio.confirm_episode_story(eid)
    api = endpoints(studio, queue)
    req = SimpleNamespace(state=SimpleNamespace(user={"role": "member", "tenant_id": "team", "id": "me"}))
    queries = []
    studio._conn.set_trace_callback(queries.append)
    projects = api["/api/studio/projects", "GET"](req)["projects"]
    assert len(queries) == 1 and [p["id"] for p in projects] == [pid]
    assert [projects[0][k] for k in ("episode_count", "character_count", "scene_count")] == [13, 1, 1]
    queries.clear()
    get = api["/api/studio/projects/{pid}/episodes", "GET"]
    with patch.object(studio, "list_shots", side_effect=AssertionError("不应逐集加载")):
        episodes = get(req, pid)["episodes"]
    assert len(queries) <= 3 and len(episodes) == 13
    for ep in episodes:
        assert "_review" not in ep and "selection_json" not in ep
        expected = (0, 0, 0.0) if ep["id"] == empty else (3, 2, 7.2)
        assert (ep["shot_count"], ep["ready_count"], ep["total_duration"]) == expected
    (queue.root / "s.mp4").unlink()
    for ep in get(req, pid)["episodes"]:
        if ep["id"] != empty:
            assert not ep["media_confirmed"] and ep["ready_count"] == 1
    req.state.user["tenant_id"] = "another"
    with pytest.raises(HTTPException) as error:
        get(req, pid)
    assert error.value.status_code == 403


def test_review_fixes_external_engine_patch_409_and_worker_hosts(studio, queue):
    """回归校验：external 缺素材不误连 ComfyUI、PATCH 并发确认返 409、Worker 过滤空串与 local/auto 占位。"""
    from filmkit.serve.studio_schemas import EpisodePatchReq

    # 1) engine=external 即使某镜漏写 clip/image，needs_generation 仍为 False
    assert not budget.needs_generation({"engine": "external", "shots": [{"prompt": "missing asset"}]})

    # 2) PATCH /episodes/{eid} 在并发确认抛出 ValueError 时返回 409 而非 500
    pid = studio.create_project("patch409")["id"]
    eid = studio.create_episode(pid, "ep1")["id"]
    api = endpoints(studio, queue)
    patch_ep = api["/api/studio/episodes/{eid}", "PATCH"]
    req = SimpleNamespace(state=SimpleNamespace(user={"role": "admin", "tenant_id": "default", "id": "root"}))
    with patch.object(studio, "update_episode", side_effect=ValueError("复核期间分镜已变化")):
        with pytest.raises(HTTPException) as exc_info:
            patch_ep(req, eid, EpisodePatchReq(story_confirmed=True))
    assert exc_info.value.status_code == 409

    # 3) Worker._comfy_hosts 忽略空串/local/auto，并规范化裸 host:port
    cfg_yaml = "engine: h3\nupscale: true\ncomfy_hosts: ['', '  ', 'local', 'auto', '127.0.0.1:8188']\nshots: [{prompt: demo}]\n"
    task = queue.submit("hosts", cfg_yaml, "local", "w_hosts")
    task["log_path"] = str(queue.root / "hosts.log")
    w = Worker(task, queue.root, None)

    def _start(*args, **kwargs):
        w.request_cancel()
        return SimpleNamespace(pid=99, returncode=-1, stdout=StringIO(""))

    with patch("filmkit.serve.worker.subprocess.Popen", _start), \
         patch("filmkit.serve.worker._kill_tree"), \
         patch.object(ComfyClient, "cancel_owned") as cancel_mock:
        w.run()
    assert "" not in w._comfy_hosts
    assert "local" not in w._comfy_hosts and "auto" not in w._comfy_hosts
    assert "http://127.0.0.1:8188" in w._comfy_hosts
    assert cancel_mock.call_count == 1

