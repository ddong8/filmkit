"""受邀试映离线回归。真实声画、临时 SQLite、应用内请求，不启动服务器。"""
import os
import subprocess
from contextlib import closing
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

from filmkit import video
from filmkit.serve import screenings
from filmkit.serve.routes_public import create_public_router
from filmkit.serve.server import _stream_file_response
from filmkit.serve.studio_api import create_studio_router
from filmkit.serve.studio_store import StudioStore


def _ffmpeg(*args):
    return subprocess.run([video.find_ffmpeg(None), "-nostdin", "-v", "error", *args],
                          capture_output=True, check=True, timeout=60).stdout


@pytest.fixture(scope="module")
def master(tmp_path_factory):
    # 每段由一种颜色和一个校准音组成，能够独立验证音轨与视频顺序。
    path = tmp_path_factory.mktemp("master") / "master.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i",
        "color=red:s=96x160:r=10:d=2[r];color=lime:s=96x160:r=10:d=2[g];"
        "color=blue:s=96x160:r=10:d=28[b];[r][g][b]concat=n=3:v=1:a=0",
        "-f", "lavfi", "-i",
        "sine=f=330:d=2[r];sine=f=550:d=2[g];sine=f=770:d=28[b];[r][g][b]concat=n=3:v=0:a=1",
        "-r", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    )
    return path.read_bytes()


@pytest.fixture
def trial(tmp_path, master):
    with closing(StudioStore(tmp_path / ".filmkit_serve" / "studio.db", db_url="")) as store:
        project = store.create_project("试映", slug="trial", tenant_id="team", owner_id="director")
        pid = project["id"]
        episode = store.create_episode(pid, "开场", slug="opening")
        sequel = store.create_episode(pid, "续集", slug="sequel")
        sources = []
        for ep in (episode, sequel):
            slug = f"{project['slug']}_{ep['slug']}"
            path = tmp_path / "films" / slug / f"{slug}_final.mp4"
            path.parent.mkdir(parents=True)
            path.write_bytes(master)
            sources.append(path)

        def auth(request: Request):
            uid = request.headers.get("X-Actor")
            if not uid:
                raise HTTPException(401)
            request.state.user = {"id": uid, "tenant_id": "other" if uid == "outsider" else "team",
                                  "role": "editor"}

        srv = SimpleNamespace(root=tmp_path, studio=store, store={})
        app = FastAPI()
        app.include_router(create_studio_router(srv, store, auth))
        app.include_router(create_public_router(srv, store, _stream_file_response))
        with TestClient(app, base_url="https://testserver") as client:
            yield SimpleNamespace(
                client=client, store=store, pid=pid, sources=sources, root=tmp_path,
                collection=f"/api/studio/projects/{pid}/screenings",
                recipe=dict(episode_id=episode["id"], next_id=sequel["id"], start=2, end=4, minimum=30),
            )


OWNER = {"X-Actor": "director"}
OTHER = {"X-Actor": "outsider"}
VIEWER = {"visitor_id": "viewer-00001"}


def _prepare(trial):
    response = trial.client.post(trial.collection, json=trial.recipe, headers=OWNER)
    assert response.status_code == 200, response.text
    draft = response.json()
    assert draft["state"] == "draft" and draft["duration"] == pytest.approx(32, abs=0.1)
    trial.sid = draft["id"]
    trial.manage = f"/api/studio/screenings/{trial.sid}"
    trial.public = f"/api/public/screenings/{trial.sid}"


def _history(trial):
    items = trial.client.get(trial.collection, headers=OWNER).json()["items"]
    return next(item for item in items if item["id"] == trial.sid)


def _state(trial, state):
    response = trial.client.post(f"{trial.manage}/{state}", headers=OWNER)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == state
    return response.json()


def _assert_av(path, order):
    ff = video.find_ffmpeg(None)
    assert video.probe_duration(path, ff, video.find_ffprobe(ff)) == pytest.approx(32, abs=0.15)
    pixels = _ffmpeg("-i", str(path), "-vf", "fps=1,scale=2:2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    channels = np.frombuffer(pixels, np.uint8).reshape(-1, 4, 3).mean(axis=1).argmax(axis=1)
    assert channels.tolist() == order
    samples = _ffmpeg("-i", str(path), "-ar", "8000", "-ac", "1", "-f", "s16le", "-")
    # 每秒中间半秒取样，避开 AAC 编码器延迟和切点。
    windows = np.frombuffer(samples, "<i2")[:32 * 8000].reshape(32, 8000)[:, 2000:6000]
    peaks = np.abs(np.fft.rfft(windows)).argmax(axis=1) * 2
    assert peaks == pytest.approx(np.array([330, 550, 770])[order], abs=3)


def test_same_master_reorder_and_preview_do_not_create_plays(trial, master):
    _prepare(trial)
    client = trial.client
    assert client.post(trial.public + "/join", json=VIEWER).status_code == 404
    assert client.post(trial.manage + "/closed", headers=OWNER).status_code == 409
    for arm, prefix in (("A", [0, 0, 1, 1]), ("B", [1, 1, 0, 0])):
        preview = client.get(f"{trial.manage}/preview/{arm}", headers=OWNER)
        assert preview.status_code == 200 and preview.headers["content-type"] == "video/mp4"
        out = trial.root / f"{arm}.mp4"
        out.write_bytes(preview.content)
        _assert_av(out, prefix + [2] * 28)
    assert all(path.read_bytes() == master for path in trial.sources)
    assert all(arm["n"] == 0 for arm in _history(trial)["arms"])
    assert not trial.store.get_episode(trial.recipe["episode_id"])["story_confirmed"]


def test_fractional_cut_does_not_pad_dialogue_with_silence(trial):
    # 10 fps 素材的非整帧切点。声画合并 concat 会按最长段补静音，整集声轨随之偏移。
    trial.recipe.update(start=2.01, end=4.02)
    _prepare(trial)
    folder = trial.root / ".screenings" / trial.sid
    tracks = [_ffmpeg("-i", str(folder / f"{arm}.mp4"), "-vn", "-ar", "8000", "-ac", "1",
                      "-f", "s16le", "-") for arm in ("A", "B")]
    assert len(tracks[0]) == len(tracks[1])


def test_access_episode_ownership_and_private_withdrawal(trial):
    client = trial.client
    assert client.get(trial.collection).status_code == 401
    assert client.get(trial.collection, headers=OTHER).status_code == 403
    assert client.post(trial.collection, json=trial.recipe, headers=OTHER).status_code == 403
    foreign = trial.store.create_project("他剧", slug="foreign", tenant_id="other")
    foreign_ep = trial.store.create_episode(foreign["id"], "另一集", slug="other")
    for fields, expected in [
        (dict(episode_id=foreign_ep["id"]), 404), (dict(next_id=foreign_ep["id"]), 404),
        (dict(next_id=trial.recipe["episode_id"]), 400), (dict(minimum=29), 422),
        (dict(start=3.8), 422), (dict(start=27, end=31.8), 422),
    ]:
        assert client.post(trial.collection, json={**trial.recipe, **fields}, headers=OWNER).status_code == expected
    assert client.get(trial.collection, headers=OWNER).json()["items"] == []
    _prepare(trial)
    assert client.get(trial.manage + "/preview/B", headers=OTHER).status_code == 403
    assert client.post(trial.manage + "/open", headers=OTHER).status_code == 403
    _state(trial, "open")
    url = client.post(trial.public + "/join", json=VIEWER).json()["url"]
    trial.store.update_project(trial.pid, visibility="private")
    assert client.get(trial.collection, headers={"X-Actor": "colleague"}).status_code == 403
    assert client.post(trial.collection, json=trial.recipe, headers=OWNER).status_code == 404
    assert client.post(trial.public + "/join", json=VIEWER).status_code == 404
    assert client.get(url).status_code == 404
    assert client.post(trial.public + "/progress", json={**VIEWER, "event": "start"}).status_code == 404
    _state(trial, "closed")


@pytest.mark.parametrize("index", [0, 1], ids=["master", "sequel"])
def test_media_replacement_invalidates_existing_trial(trial, index):
    _prepare(trial)
    _state(trial, "open")
    url = trial.client.post(trial.public + "/join", json=VIEWER).json()["url"]
    path = trial.sources[index]
    stamp = path.stat()
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
    assert trial.client.get(url).status_code == 409
    assert trial.client.get(trial.manage + "/preview/A", headers=OWNER).status_code == 409
    assert trial.client.post(trial.public + "/join", json=VIEWER).status_code == 409
    _state(trial, "closed")


def test_viewer_assignment_elapsed_time_deduplication_and_close(trial, monkeypatch):
    _prepare(trial)
    _state(trial, "open")
    client = trial.client
    assert client.post(trial.manage + "/open", headers=OWNER).status_code == 409
    now = 1_800_000_000
    monkeypatch.setattr(screenings, "time", SimpleNamespace(time=lambda: now))

    def event(name, seconds=0, viewer=VIEWER):
        return client.post(trial.public + "/progress", json={**viewer, "event": name, "seconds": seconds}).status_code

    assert event("start") == 403
    assert client.get(trial.public + "/play/A").status_code == 403
    join = client.post(trial.public + "/join", json=VIEWER)
    cookie = join.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and f"path={trial.public}/" in cookie
    url = join.json()["url"]
    assert client.post(trial.public + "/join", json=VIEWER).json()["url"] == url
    arm = url.rsplit("/", 1)[1]
    assert arm in ("A", "B")
    assert client.get(url[:-1] + ("B" if arm == "A" else "A")).status_code == 403
    assert client.head(url).status_code == 200
    stream = client.get(url, headers={"Range": "bytes=0-127"})
    assert stream.status_code == 206 and len(stream.content) == 128
    assert "no-store" in stream.headers["cache-control"]
    assert event("start", viewer={"visitor_id": "viewer-00002"}) == 403
    assert event("watch", 3) == 409
    assert all(a["n"] == 0 for a in _history(trial)["arms"])

    def counts():
        arms = _history(trial)["arms"]
        assert sum(a["n"] for a in arms) == 1
        record = next(a for a in arms if a["arm"] == arm)
        return tuple(record[k] for k in ("hook", "stay", "finishes", "follows"))

    assert event("start") == event("start") == 200
    assert event("finish", 32) == 200
    assert counts() == (0, 0, 0, 0)
    now += 4
    assert event("watch", 4) == event("watch", 1) == 200
    assert counts() == (1, 0, 0, 0)
    now += 28
    assert event("watch", 30) == 200
    assert counts() == (1, 1, 0, 0)
    assert event("next", 3) == 409
    assert event("finish", 32) == 200
    assert counts() == (1, 1, 1, 0)
    assert event("next", 3) == 409
    now += 4
    assert event("next", 2) == 409
    assert event("next", 3) == event("next", 3) == 200
    assert counts() == (1, 1, 1, 1)
    now += 86401
    assert event("finish", 32) == 200
    assert event("next", 3) == 409
    with trial.store._lock:
        for table in ("watch_events", "watch_progress"):
            assert trial.store._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert trial.store._conn.execute("SELECT viewer FROM screening_plays").fetchone()[0] != VIEWER["visitor_id"]
    result = _state(trial, "closed")
    assert result["winner"] == "" and "样本不足" in result["note"]
    assert client.get(url).status_code == 404
    assert event("start") == 404
    assert client.post(trial.public + "/join", json=VIEWER).status_code == 404
    assert client.post(trial.manage + "/open", headers=OWNER).status_code == 409
    assert client.post(trial.manage + "/closed", headers=OWNER).status_code == 409


@pytest.mark.parametrize("sizes,finishes,follows,winner,reason", [
    ((30, 29), (0, 29), (0, 0), "", "样本不足"),
    ((30, 30), (15, 16), (1, 1), "", "尚不明确"),
    ((30, 30), (3, 28), (3, 1), "", "续看偏低"),
    ((30, 30), (3, 28), (1, 5), "B", "复核"),
    ((30, 30), (28, 3), (5, 1), "A", "复核"),
])
def test_closed_trial_decision_and_writers_room(trial, sizes, finishes, follows, winner, reason):
    _prepare(trial)
    _state(trial, "open")
    # 固定各组分母，避免真实随机分流恰好达不到某一组的边界。
    with trial.store._lock, trial.store._conn:
        trial.store._conn.executemany(
            "INSERT INTO screening_plays(screening_id,viewer,arm,started_at,watched,finished_at,followed) "
            "VALUES(?,?,?,?,?,?,?)",
            [(trial.sid, f"{arm}-{i}", arm, 100, 32 if i < finishes[k] else 5,
              132 if i < finishes[k] else 0, int(i < follows[k]))
             for k, arm in enumerate(("A", "B")) for i in range(sizes[k])],
        )
    assert _history(trial)["winner"] == ""
    assert screenings.creation_context(trial.store, trial.pid, "故事") == "故事"
    result = _state(trial, "closed")
    assert result["winner"] == winner and reason in result["note"]
    assert _history(trial) == result
    context = screenings.creation_context(trial.store, trial.pid, "故事")
    if winner:
        assert ("保留原场次顺序" if winner == "A" else "第2至4秒") in context
    else:
        assert context == "故事"


def test_screening_arm_duration_silent_video_proxy_cookie_and_cleanup(trial, monkeypatch):
    # 1) 模拟 B 版重编码比原片短 0.30s（在 0.35s 容差内），按该版实测时长仍应正常判定完播。
    _prepare(trial)
    _state(trial, "open")
    with trial.store._lock, trial.store._conn:
        row = trial.store._conn.execute("SELECT recipe FROM screenings WHERE id=?", (trial.sid,)).fetchone()
        rec = screenings.json.loads(row["recipe"])
        rec["arm_durations"] = {"A": rec["duration"], "B": round(rec["duration"] - 0.30, 3)}
        trial.store._conn.execute("UPDATE screenings SET recipe=? WHERE id=?", (screenings.json.dumps(rec), trial.sid))
    # 找一个稳定分到 B 版的访客，并用 http + X-Forwarded-Proto: https 验证反代 Cookie Secure
    b_viewer = None
    for i in range(1, 50):
        vid = f"proxy-viewer-{i:04d}"
        j = trial.client.post(
            trial.public + "/join",
            json={"visitor_id": vid},
            headers={"X-Forwarded-Proto": "https"},
        )
        assert j.status_code == 200 and "secure" in j.headers["set-cookie"].lower()
        if j.json()["url"].endswith("/B"):
            b_viewer = (vid, j.json()["duration"])
            break
    assert b_viewer is not None
    vid, b_dur = b_viewer
    assert b_dur == pytest.approx(rec["duration"] - 0.30, abs=0.01)
    now = 1_800_000_000
    monkeypatch.setattr(screenings, "time", SimpleNamespace(time=lambda: now))
    assert trial.client.post(trial.public + "/progress", json={"visitor_id": vid, "event": "start", "seconds": 0}).status_code == 200
    now += 40
    assert trial.client.post(trial.public + "/progress", json={"visitor_id": vid, "event": "finish", "seconds": b_dur}).status_code == 200
    b_arm = next(a for a in _history(trial)["arms"] if a["arm"] == "B")
    assert b_arm["finishes"] == 1
    # 2) 结束试映后自动清理临时试剪目录，预览返回 410。
    media_dir = trial.root / ".screenings" / trial.sid
    assert media_dir.is_dir()
    _state(trial, "closed")
    assert not media_dir.exists()
    assert trial.client.get(trial.manage + "/preview/A", headers=OWNER).status_code == 410
    # 3) 无音轨视频也能正常生成 A/B 试映。
    silent = trial.root / "silent_src.mp4"
    _ffmpeg("-f", "lavfi", "-i", "color=black:s=96x160:r=10:d=8", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(silent))
    out_dir = trial.root / "silent_out"
    dur = screenings.render_openings(silent, out_dir, screenings.Trial(episode_id="e1", start=2, end=4))
    assert dur == pytest.approx(8.0, abs=0.2)
    assert (out_dir / "A.mp4").is_file() and (out_dir / "B.mp4").is_file()
