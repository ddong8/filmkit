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


def test_migration_and_batches(root):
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


def test_stage_cache(root):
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


def test_queue_handoff(root):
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


def test_stop_during_render(root):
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


# 此用例要求整份 MP4 逐字节一致。VideoToolbox 可写入随运行变化的 SEI，
# 即使解码后的每一帧都一致。仅为该用例固定软件编码，保留文件摘要断言。
@patch.dict("os.environ", FILMKIT_HW_ENCODE="off")
def test_render(root):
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
    blocked = subprocess.run(cli + ["--upscale"], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert blocked.returncode and "--confirm-story" in blocked.stderr, blocked.stderr
    assert run(3) == a, "换回相同的片源后成片应逐字节一致"
    assert keep == second.stat().st_mtime_ns, "未变镜头不应重新编码"
    st.update_shot(shots[0], subtitle="新字幕")
    assert not st.get_episode(eid)["story_confirmed"]
    before = (work / "video/probe_cut_shot01_gen.mp4").stat().st_mtime_ns
    run(4)
    assert (work / "video/probe_cut_shot01_gen.mp4").stat().st_mtime_ns == before
    st.close()
    print("[PASS] Worker 换片、同名替换、仅改字幕、未变镜头复用、画面复核、CLI 确认失效")


def test_story_version_tracks_ref_images_and_character_portraits(root):
    cfg_dir = root / "sv_case"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    ref_img = cfg_dir / "ref1.png"
    inline_char = cfg_dir / "hero.png"
    ext_char = cfg_dir / "villain.png"
    ref_img.write_bytes(b"ref-v1")
    inline_char.write_bytes(b"hero-v1")
    ext_char.write_bytes(b"villain-v1")
    chars_yaml = cfg_dir / "chars.yaml"
    chars_yaml.write_text("characters:\n  反派:\n    reference: villain.png\n", encoding="utf-8")
    cfg_path = cfg_dir / "ep.yaml"
    cfg_path.write_text("title: sv\n", encoding="utf-8")
    cfg = {
        "title": "sv",
        "engine": "h3",
        "shots": [{"prompt": "{主角} 与 {反派}", "cast": ["主角", "反派"]}],
        "reference_images": [{"path": "ref1.png", "label": "参考图"}],
        "characters_file": "chars.yaml",
        "characters": {"主角": {"reference": "hero.png", "look": "白衣"}},
    }
    v0 = story_version(cfg, cfg_path)
    ref_img.write_bytes(b"ref-v2")
    v1 = story_version(cfg, cfg_path)
    assert v1 != v0, "reference_images 同名替换后 story_version 必须变化"
    inline_char.write_bytes(b"hero-v2")
    v2 = story_version(cfg, cfg_path)
    assert v2 != v1, "内联角色定妆照同名替换后 story_version 必须变化"
    ext_char.write_bytes(b"villain-v2")
    v3 = story_version(cfg, cfg_path)
    assert v3 != v2, "characters_file 角色定妆照同名替换后 story_version 必须变化"
    print("[PASS] story_version 完整追踪 reference_images 字典列表与内联/外部角色定妆照")


def test_production_cache_key_and_shots_anchor(root):
    from filmkit import production as prod
    from filmkit.pipeline.render_cache import digest, read_record, write_record

    film_dir = root / "prod_case"
    (film_dir / "keyframes").mkdir(parents=True)
    ref_p = film_dir / "hero.jpg"
    ref_p.write_bytes(b"R" * 12_000)
    ff_p = film_dir / "keyframes" / "shot_01_ff.jpg"
    ff_p.write_bytes(b"F" * 12_000)

    shot1 = {"idx": 1, "seed": 101, "speaker": "甲", "refs": ["hero"], "arcface_ref": "hero",
             "min_id": 0.5, "line": "台词一", "action": "挥剑", "extract_anchor": "甲", "shot_scale": "wide"}
    shot2 = {"idx": 2, "seed": 202, "speaker": "甲", "refs": ["hero"], "arcface_ref": "hero",
             "min_id": 0.5, "line": "台词二", "action": "回眸", "use_anchor": "甲"}
    spec = prod.FilmSpec(
        slug="case1", title="测试片", shots=[dict(shot1), dict(shot2)],
        ref_files={"hero": ref_p}, h3_prompt=lambda s, has_voice_anchor=False: f"p:{s['idx']}:{has_voice_anchor}",
        film_dir=film_dir, auto_first_frame=True, max_tries=1,
    )
    spec.raw_dir.mkdir(parents=True, exist_ok=True)
    spec.cand_dir.mkdir(parents=True, exist_ok=True)
    spec.anchor_dir.mkdir(parents=True, exist_ok=True)
    # 1) _resolve_shot_first_frame + _shot_cache_spec: 无论 dict 是否带 first_frame，缓存键完全一致且不篡改原 dict
    ff_resolved = prod._resolve_shot_first_frame(spec, spec.shots[0])
    assert ff_resolved == ff_p and "first_frame" not in spec.shots[0]
    with_ff_dict = {**spec.shots[0], "first_frame": ff_p}
    k_clean = digest((prod._shot_cache_spec(spec.shots[0]), file_digest(ff_resolved)))
    k_preflight_like = digest((prod._shot_cache_spec(with_ff_dict), file_digest(prod._resolve_shot_first_frame(spec, with_ff_dict))))
    assert k_clean == k_preflight_like
    ff_p.write_bytes(b"G" * 12_000)
    k_changed = digest((prod._shot_cache_spec(spec.shots[0]), file_digest(prod._resolve_shot_first_frame(spec, spec.shots[0]))))
    assert k_changed != k_clean

    # 2) --shots 单镜重拍 shot 2 时，跳过的 shot 1 仍会提取声纹锚点并传给 shot 2
    shot1_raw = spec.raw_dir / "shot_01_raw.mp4"
    shot1_raw.write_bytes(b"fake-mp4-shot1")
    write_record(spec.raw_dir / "shot_01_meta.json",
                 {"shot": 1, "qc_failed": False, "raw_digest": file_digest(shot1_raw)})
    captured_graph_calls = []

    class _FakeClient:
        def __init__(self, *a, **k):
            self.uploads = []
        def system_stats(self): return {"devices": []}
        def busy(self): return False
        def free(self): return None
        def has_node(self, name): return False
        def upload_image(self, p, name):
            self.uploads.append(name)
            return name
        def outputs(self, entry, kinds=()): return [{"filename": "out.mp4"}]
        def download(self, out, dst):
            Path(dst).write_bytes(b"fake-mp4-shot2")

    def _fake_extract(ff, clip, ap, duration=4.0, ffprobe=None):
        Path(ap).write_bytes(b"W" * 20_000)
        return True

    def _fake_graph(*a, **k):
        captured_graph_calls.append(k)
        return {"5": {}}

    with patch.object(prod, "load_gemini_credentials", return_value=("", "", "k")), \
         patch.object(prod, "ComfyClient", _FakeClient), \
         patch.object(prod.graphs, "resolve_ref2va_model", return_value="ref2va.safetensors"), \
         patch.object(prod.graphs, "resolve_all", return_value=({"diffusion": "d", "encoder": "e"}, {})), \
         patch.object(prod.graphs, "h3_reference_graph", side_effect=_fake_graph), \
         patch.object(prod, "_upload", side_effect=lambda sp, cl, p, name: name), \
         patch.object(prod, "_submit_with_retry", return_value="pid-1"), \
         patch.object(prod, "_wait_with_heal", return_value={"outputs": {}}), \
         patch.object(prod.vid, "find_ffmpeg", return_value="ffmpeg"), \
         patch.object(prod.vid, "find_ffprobe", return_value="ffprobe"), \
         patch.object(prod.vid, "mp4_valid", return_value=True), \
         patch.object(prod.vid, "probe_resolution", return_value=(768, 1344)), \
         patch.object(prod.vid, "extract_voice_anchor", side_effect=_fake_extract), \
         patch("filmkit.pipeline.vlm_qc.score_clip_identity_multi", return_value={"per_ref": [{"mean": 0.8, "presence": 1.0}]}), \
         patch("filmkit.pipeline.vlm_qc.evaluate_shot_clip", return_value={"passed": True, "score": 8.5}), \
         patch("filmkit.pipeline.audio_sync.evaluate_shot_audio", return_value={"passed": True, "match_ratio": 1.0}):
        res = prod.render(spec, comfy_url="http://127.0.0.1:8188", only={2})
    assert len(res) == 2 and (spec.anchor_dir / "甲_voice_anchor.wav").is_file()
    assert captured_graph_calls and captured_graph_calls[0]["ref_audio_names"] == ["case1_anchor_甲.wav"], captured_graph_calls
    assert read_record(spec.raw_dir / "shot_02_meta.json").get("shot") == 2
    print("[PASS] production 缓存键在 all/render 间一致，且 --shots 跳过前序镜仍提取声纹锚点")


def test_legacy_migration_1080p_confirm_and_no_n_plus_1(root):
    # 1) 存量已确认剧集迁移回填：从无 episode_reviews 表的旧库升级后保持 media_confirmed=True
    legacy_root = root / "legacy_upgrade"
    (legacy_root / "assets").mkdir(parents=True)
    clip = legacy_root / "assets" / "s1.mp4"
    clip.write_bytes(b"clip-v1")
    db = legacy_root / ".filmkit_serve" / "studio.db"
    st0 = StudioStore(db)
    proj = st0.create_project("旧项目")
    ep = st0.create_episode(proj["id"], "旧已确认集")
    sh = st0.add_shot(ep["id"], shot_type="clip", duration=3.0)
    st0.add_shot_candidate(sh["id"], path="assets/s1.mp4", kind="clip", source="upload")
    st0.confirm_episode_story(ep["id"], confirmed=True)
    st0.close()
    # 模拟旧版库（删掉 episode_reviews 表，仅保留 episodes.story_confirmed=1）
    with closing(sqlite3.connect(db)) as conn:
        conn.execute("DROP TABLE episode_reviews")
        conn.commit()
    st1 = StudioStore(db)
    upgraded = st1.get_episode(ep["id"])
    assert upgraded["story_confirmed"] is True and upgraded["media_confirmed"] is True, upgraded
    assert st1.media_reviewed(ep["id"], verify_files=True) is True

    # 2) 外部同步 1080P 终极母带自动确认，768P 剧情版保持未确认
    (legacy_root / "films" / "ext_ep01").mkdir(parents=True)
    m1080 = legacy_root / "films" / "ext_ep01" / "final_1080p.mp4"
    m1080.write_bytes(b"final-1080p")
    r_1080 = st1.register_external_film(
        project_slug="ext", episode_slug="ep01", title="第1集（1080P终极母带）",
        rel_path="films/ext_ep01/final_1080p.mp4",
        shots_meta=[{"idx": 1, "duration": 3.0, "clip_rel_path": "films/ext_ep01/final_1080p.mp4", "source": "h3_1080p_matte"}],
    )
    assert r_1080["episode"]["story_confirmed"] is True and r_1080["episode"]["media_confirmed"] is True
    r_768 = st1.register_external_film(
        project_slug="ext", episode_slug="ep02", title="第2集（768P剧情版）",
        rel_path="films/ext_ep01/final_1080p.mp4",
        shots_meta=[{"idx": 1, "duration": 3.0, "clip_rel_path": "films/ext_ep01/final_1080p.mp4", "source": "h3_768p_raw"}],
    )
    assert r_768["episode"]["story_confirmed"] is False and r_768["episode"]["media_confirmed"] is False

    # 3) list_episodes 多集不产生 N+1 查询
    proj2 = st1.create_project("多集性能")
    eids = []
    for i in range(12):
        e = st1.create_episode(proj2["id"], f"第{i+1}集")
        s_row = st1.add_shot(e["id"], shot_type="clip", duration=2.0)
        st1.add_shot_candidate(s_row["id"], path="assets/s1.mp4", kind="clip", source="upload")
        st1.confirm_episode_story(e["id"], confirmed=True)
        eids.append((e["id"], s_row["id"]))
    # 故意改掉第 5 集选用素材，验证批量结果同样精确区分
    st1.add_shot_candidate(eids[4][1], path="assets/s1.mp4", kind="clip", source="upload2")
    sql_log = []
    st1._conn.set_trace_callback(sql_log.append)
    try:
        listed = st1.list_episodes(proj2["id"])
    finally:
        st1._conn.set_trace_callback(None)
    assert len(listed) == 12
    assert len(sql_log) <= 4, f"list_episodes 存在 N+1 查询，共执行 {len(sql_log)} 条 SQL"
    by_id = {x["id"]: x for x in listed}
    for idx, (eid_i, _) in enumerate(eids):
        expected = (idx != 4)
        assert by_id[eid_i]["media_confirmed"] is expected, (idx, by_id[eid_i])
    st1.close()
    print(f"[PASS] 存量迁移回填、1080P 自动确认及 list_episodes 常量查询({len(sql_log)} SQL/12集)")


def test_batch_startup_exception_releases_lock_and_non_retryable_scheduler(root):
    import threading
    from fastapi import FastAPI
    from filmkit.serve.studio_api import create_studio_router
    from filmkit.serve.studio_schemas import BatchAnimateReq, BatchGenerateReq

    # 1) 批量接口拿锁后、起线程前抛异常必须自动置 running=False 并释放文件锁
    api_root = root / "batch_guard"
    (api_root / ".filmkit_serve").mkdir(parents=True)
    studio = StudioStore(api_root / ".filmkit_serve" / "studio.db")
    proj = studio.create_project("锁测试")
    ep = studio.create_episode(proj["id"], "第1集")
    studio.add_shot(ep["id"], shot_type="image", duration=2.0, prompt="test prompt")

    class _DummySrv:
        def __init__(self, r, st):
            self.root = r
            self.studio = st
            self._stopping = True
        def log(self, msg): pass

    try:
        srv = _DummySrv(api_root, studio)
        router = create_studio_router(srv, studio, lambda: None)
        app = FastAPI()
        app.include_router(router)
        endpoints = {r.path: r.endpoint for r in router.routes if hasattr(r, "endpoint")}
        # 开拍审查也要读取项目，让它正常完成，精确模拟拿锁后的启动失败。
        get_project = studio.get_project

        def fail_after_lock(pid):
            job = studio.get_batch_job(f"episode:{ep['id']}")
            if job and job["running"]:
                raise RuntimeError("boom-during-setup")
            return get_project(pid)

        with patch.object(studio, "get_project", side_effect=fail_after_lock):
            with TestCase().assertRaisesRegex(RuntimeError, "boom-during-setup"):
                endpoints["/api/studio/episodes/{eid}/batch-generate"](ep["id"], BatchGenerateReq())
        job = studio.get_batch_job(f"episode:{ep['id']}")
        assert job and job["running"] is False, job
        guard = studio.lock_batch(f"episode:{ep['id']}")
        assert guard is not None, "批量启动异常后文件锁未被释放"
        guard.close()

        with patch.object(threading.Thread, "start", side_effect=RuntimeError("thread-start-fail")):
            with TestCase().assertRaisesRegex(RuntimeError, "thread-start-fail"):
                endpoints["/api/studio/episodes/{eid}/batch-animate"](ep["id"], BatchAnimateReq())
        job2 = studio.get_batch_job(f"episode:{ep['id']}")
        assert job2 and job2["running"] is False, job2
        guard2 = studio.lock_batch(f"episode:{ep['id']}")
        assert guard2 is not None, "线程启动异常后文件锁未被释放"
        guard2.close()
    finally:
        studio.close()

    # 2) 排队期间剧情确认变化 -> 调度器直接失败，不再无意义重试至 max_attempts
    sched_root = root / "non_retryable"
    (sched_root / ".filmkit_serve" / "logs").mkdir(parents=True)
    (sched_root / "assets").mkdir(parents=True)
    (sched_root / "assets" / "a.mp4").write_bytes(b"clip-a")
    (sched_root / "assets" / "b.mp4").write_bytes(b"clip-b")
    st_s = StudioStore(sched_root / ".filmkit_serve" / "studio.db")
    p_s = st_s.create_project("重试测试")
    e_s = st_s.create_episode(p_s["id"], "第1集")
    s_s = st_s.add_shot(e_s["id"], shot_type="clip", duration=2.0)
    st_s.add_shot_candidate(s_s["id"], path="assets/a.mp4", kind="clip", source="upload")
    st_s.confirm_episode_story(e_s["id"], confirmed=True)
    st_s.update_settings({"upscale_enabled": True})
    _, y_txt = st_s.compile_episode_config(sched_root, e_s["id"])
    # 排队期间换片使确认失效
    st_s.add_shot_candidate(s_s["id"], path="assets/b.mp4", kind="clip", source="upload")
    st_s.close()

    qstore = TaskStore(sched_root / ".filmkit_serve" / "queue.db")
    sched = Scheduler(qstore, sched_root, max_attempts=3, vram_check=False)
    tid = sched.submit("stale_ep", y_txt, "local", str(sched_root / "films" / "stale"))["id"]
    sched._dispatch_once()
    deadline = time.time() + 10
    while time.time() < deadline:
        t_cur = qstore.get(tid)
        if t_cur["status"] == "failed":
            break
        time.sleep(0.05)
    t_final = qstore.get(tid)
    assert t_final["status"] == "failed" and t_final["attempts"] == 1, t_final
    assert "排队期间剧情确认已改变" in (t_final.get("error") or ""), t_final
    assert "worker 崩溃" not in (t_final.get("error") or ""), t_final
    sched.stop()
    qstore.close()
    print("[PASS] 批量启动异常自动解锁，终态确认校验失败不触发无意义重试")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        test_migration_and_batches(Path(td))
        test_stage_cache(Path(td))
        test_queue_handoff(Path(td))
        test_stop_during_render(Path(td) / "handoff")
        test_render(Path(td))
        test_story_version_tracks_ref_images_and_character_portraits(Path(td))
        test_production_cache_key_and_shots_anchor(Path(td))
        test_legacy_migration_1080p_confirm_and_no_n_plus_1(Path(td))
        test_batch_startup_exception_releases_lock_and_non_retryable_scheduler(Path(td))
