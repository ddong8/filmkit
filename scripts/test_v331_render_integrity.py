"""离线回归：真实 Worker 换片、剧情确认、目录互斥和过期交接。"""
import subprocess
import sqlite3
from contextlib import closing
from unittest import TestCase
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from filmkit import video
from filmkit.pipeline.render_cache import RenderCache, dialogue_tracks, file_digest, lock_output, story_version
from filmkit.serve.store import TaskStore
from filmkit.serve.studio_store import StudioStore
from filmkit.serve.worker import Worker
from filmkit.serve.scheduler import Scheduler
from make_film import load_config


def migration_and_batches(root):
    db = root / "legacy.db"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("CREATE TABLE example(id INTEGER PRIMARY KEY)")
        conn.execute("INSERT INTO example VALUES(7)")
        conn.commit()
    a = StudioStore(db)
    guard = a.lock_batch("episode:test")
    assert guard
    with guard:
        a.save_batch_job("episode:test", "episode", {"running": True})
        b = StudioStore(db)
        assert b.get_batch_job("episode:test")["running"] and b.lock_batch("episode:test") is None
    assert b.recover_abandoned_batches() == 1
    assert b.get_batch_job("episode:test")["interrupted"]
    a.close()
    b.close()
    backup, = (root / "backups").glob("*.bak")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("SELECT id FROM example").fetchone() == (7,)
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='episode_reviews'").fetchone()
    print("[PASS] 旧库升级备份可读，活跃批量不抢占，异常退出可回收")


def stage_cache(root):
    cfg = {"title": "voice", "shots": [{"dialogue": "甲：你好"}]}
    wav = root / "sample.wav"
    wav.write_bytes(b"voice")
    lines = [(1, "你好", "甲", {})]
    dialogue_tracks(root, cfg, "", False, lambda: (lines, [wav]))
    assert dialogue_tracks(root, cfg, "", True, None)[1] == [wav]
    wav.write_bytes(b"new")
    with TestCase().assertRaises(SystemExit):
        dialogue_tracks(root, cfg, "", True, None)
    cache = RenderCache(cfg, "", root, Path.is_file, False)
    gen = root / "gen.mp4"
    assert not cache.check(gen, "original")
    gen.write_bytes(b"gen")
    cache.commit(gen)
    lip = cache.downstream("lips", gen, "voice")
    up = cache.downstream("upscale", gen)
    cfg["upscale_model"] = "alternate"
    assert cache.downstream("lips", gen, "voice") == lip
    assert cache.downstream("upscale", gen) != up
    gen.write_bytes(b"bad")
    cache = RenderCache(cfg, "", root, Path.is_file, False)
    assert not cache.check(gen, "original")
    print("[PASS] 已审对白复用与篡改拦截、超分参数仅影响超分、损坏产物隔离")


def queue_handoff(root):
    a, b = [TaskStore(root / "queue.db") for _ in range(2)]
    task = a.add_task("film", "x", "local", "films/cut")["id"]
    other = a.add_task("film", "y", "local", "films/./cut")["id"]
    assert a.claim(task) and not b.claim(task)
    assert not b.recover() and not b.claim(other)
    now = time.time()
    with patch("filmkit.serve.store.time.time", return_value=now + 60):
        assert a.renew(task, 1)
    with patch("filmkit.serve.store.time.time", return_value=now + 100):
        assert not b.recover()
    with patch("filmkit.serve.store.time.time", return_value=now + 160):
        assert b.recover() == [task] and b.claim(task)
        assert not a.finish(task, "failed", attempt=1)
        assert not a.requeue(task, attempt=1)
        assert not b.finish(task, "failed", attempt=1)
        assert b.finish(task, "succeeded", attempt=2) and b.claim(other)
    a.close()
    b.close()
    with lock_output(root):
        try:
            lock_output(root)
        except SystemExit:
            pass
        else:
            raise AssertionError("同目录应只允许一个进程写入")
    print("[PASS] 独占目录、续约、过期接管和迟到写回")


def stop_during_render(root):
    db = root / "stop.db"
    store = TaskStore(db)
    scheduler = Scheduler(store, root, vram_check=False)
    tid = scheduler.submit("stop", "engine: external", "local", "stop")["id"]

    def wait_for_stop(worker):
        assert worker.stop_event.wait(5)
        return {"status": "failed", "error": "interrupted"}

    with patch.object(Worker, "run", wait_for_stop):
        scheduler._dispatch_once()
        scheduler.stop()
    store.close()
    successor = TaskStore(db)
    assert successor.get(tid)["status"] == "queued" and successor.claim(tid)
    successor.close()
    print("[PASS] 停服等待写回，接班实例可立即领取")


def render(root):
    logs = root / ".filmkit_serve/logs"
    logs.mkdir(parents=True)
    assets = root / "assets"
    assets.mkdir()
    st = StudioStore(logs.parent / "studio.db")
    project = st.create_project("probe")
    eid = st.create_episode(project["id"], "cut")["id"]
    shots = [st.add_shot(eid, shot_type="clip", duration=2)["id"] for _ in range(2)]
    ff = video.find_ffmpeg(None)
    for n in (1, 2):
        video.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=432x768:rate=24:duration=2",
                   "-vf", f"hue=h={100*n}", "-c:v", "libx264", str(assets / f"{n}.mp4")])
    for sid in shots:
        st.add_shot_candidate(sid, path="assets/1.mp4", kind="clip", source="upload")
    first = st.get_shot(shots[0])["active_candidate_id"]
    work = root / "films/probe_cut"

    def run(n):
        _, y = st.compile_episode_config(root, eid)
        result = Worker(dict(id=str(n), config_text=y, host="local", workdir=str(work),
                             log_path=str(logs / f"{n}.log")), root, None).run()
        assert result["status"] == "succeeded", result
        return file_digest(result["final_output"])

    a = run(1)
    second = work / "video/probe_cut_shot02_gen.mp4"
    keep = second.stat().st_mtime_ns
    assert st.confirm_episode_story(eid)["media_confirmed"]
    changed = st.add_shot_candidate(shots[0], path="assets/2.mp4", kind="clip", source="upload")
    assert st.get_episode(eid)["story_confirmed"] and not st.media_reviewed(eid)
    b = run(2)
    assert a != b and keep == second.stat().st_mtime_ns
    assert list((work / ".versions").glob("*/probe_cut_shot01_gen.mp4"))
    st.update_shot(shots[0], active_candidate_id=first, shot_type="clip")
    assert st.media_reviewed(eid)
    st.update_shot(shots[0], active_candidate_id=changed["active_candidate_id"], shot_type="clip")
    assert st.get_episode(eid)["story_confirmed"] and not st.media_reviewed(eid)
    st.confirm_episode_story(eid)
    st.update_settings({"upscale_enabled": True})
    _, y = st.compile_episode_config(root, eid)
    path = logs / "check.yaml"
    path.write_text(y, encoding="utf-8")
    cfg = load_config(path)
    assert cfg["upscale"]
    assert cfg["studio_review"] == story_version(cfg, path)
    st.update_shot(shots[0], active_candidate_id=first, shot_type="clip")
    with TestCase().assertRaisesRegex(RuntimeError, "排队期间"):
        Worker(dict(id="stale", config_text=y, host="local", workdir=str(work),
                    log_path=str(logs / "stale.log")), root, None).run()
    st.update_shot(shots[0], active_candidate_id=changed["active_candidate_id"], shot_type="clip")
    st.update_settings({"upscale_enabled": False})
    cli = [sys.executable, str(ROOT / "make_film.py"), str(logs / "2.config.yaml"), "--workdir", str(work)]
    subprocess.run(cli + ["--confirm-story"], cwd=root, check=True)
    (assets / "2.mp4").write_bytes((assets / "1.mp4").read_bytes())
    assert not st.media_reviewed(eid, verify_files=True)
    blocked = subprocess.run(cli + ["--upscale"], cwd=root, capture_output=True, text=True)
    assert blocked.returncode and "--confirm-story" in blocked.stderr, blocked.stderr
    assert run(3) == a and keep == second.stat().st_mtime_ns
    st.update_shot(shots[0], subtitle="新字幕")
    assert not st.get_episode(eid)["story_confirmed"]
    before = (work / "video/probe_cut_shot01_gen.mp4").stat().st_mtime_ns
    run(4)
    assert (work / "video/probe_cut_shot01_gen.mp4").stat().st_mtime_ns == before
    st.close()
    print("[PASS] Worker 换片、同名替换、仅改字幕、未变镜头复用、画面复核、CLI 确认失效")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        migration_and_batches(Path(td))
        stage_cache(Path(td))
        queue_handoff(Path(td))
        stop_during_render(Path(td) / "handoff")
        render(Path(td))
