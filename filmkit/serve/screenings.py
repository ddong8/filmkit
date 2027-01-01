"""同一成片的两种开场。制作预览与受邀试映分开，统计不进入公开站播放量。"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Literal

from fastapi import HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field

from filmkit import video
from filmkit.publish.packager import resolve_episode_video
from filmkit.serve.security import is_https_request

_render_slot = threading.BoundedSemaphore(1)
ASYNC_RENDER_THRESHOLD_SEC = 90.0


class Trial(BaseModel):
    episode_id: str
    start: float = Field(gt=0, le=30)
    end: float = Field(gt=0, le=40)
    minimum: int = Field(default=100, ge=30, le=50000)
    next_id: str = ""
    async_render: bool | None = None


class Viewer(BaseModel):
    visitor_id: str = Field(min_length=8, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")


class Progress(Viewer):
    event: Literal["start", "watch", "finish", "next"]
    seconds: float = Field(default=0, ge=0, le=600)


def _source(srv, studio, pid: str, eid: str):
    project = studio.get_project(pid)
    ep = studio.get_episode(eid)
    if not project or project.get("visibility") == "private" or not ep or ep["project_id"] != pid:
        raise HTTPException(404, "作品未公开或已移除")
    task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
    src = resolve_episode_video(srv.root, project, ep, task)
    if not src or not src.is_file():
        raise HTTPException(409, "请先在放映厅准备好可播放的剧情版")
    stat = src.stat()
    return src, f"{src.name}:{stat.st_mtime_ns}:{stat.st_size}"


def _version(srv, studio, pid, eid, next_id):
    src, version = _source(srv, studio, pid, eid)
    if next_id:
        if next_id == eid:
            raise HTTPException(400, "续集不能是同一集")
        version += "|" + _source(srv, studio, pid, next_id)[1]
    return src, version


def render_openings(src: Path, dest: Path, trial: Trial) -> float:
    """从同一母版等参数编码。B 把指定片段前置，其余顺序不变，全部声画仅出现一次。"""
    ff = video.find_ffmpeg(None)
    fp = video.find_ffprobe(ff)
    duration = float(video.probe_duration(src, ff, fp) or 0)
    if not 4 <= duration <= 600 or not 0.6 <= trial.end - trial.start <= 12 or trial.end > duration - 1:
        raise HTTPException(422, "选择片尾前至少一秒的片段，片段长 0.6 至 12 秒，原片长 4 至 600 秒")
    has_audio = video.has_audio(src, ff, fp)
    dest.parent.mkdir(parents=True, exist_ok=True)
    filters = []
    for i, (a, b) in enumerate(((trial.start, trial.end), (0, trial.start), (trial.end, duration))):
        filters.append(f"[0:v]trim=start={a}:end={b},setpts=PTS-STARTPTS[v{i}]")
        if has_audio:
            filters.append(f"[0:a]atrim=start={a}:end={b},asetpts=PTS-STARTPTS[a{i}]")
    size = "scale='min(720,iw)':-2,setsar=1"
    # 分轨拼接，避免非整帧切点按较长的视频段填入静音，导致后续对白逐段延迟。
    filters.append("[v0][v1][v2]concat=n=3:v=1:a=0[v]")
    if has_audio:
        filters.append("[a0][a1][a2]concat=n=3:v=0:a=1[a]")
    filters.append(f"[v]{size}[out]")
    audio_enc = ["-c:a", "aac", "-b:a", "160k"] if has_audio else []
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        for key in ("A", "B"):
            out = Path(tmp) / f"{key}.mp4"
            if key == "A":
                edit = ["-vf", size, "-map", "0:v:0", *(["-map", "0:a:0"] if has_audio else ["-an"])]
            else:
                edit = ["-filter_complex", ";".join(filters), "-map", "[out]", *(["-map", "[a]"] if has_audio else ["-an"])]
            subprocess.run([ff, "-nostdin", "-v", "error", "-threads", "2", "-i", str(src), *edit,
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-threads", "2",
                            "-pix_fmt", "yuv420p", *audio_enc, "-movflags", "+faststart",
                            str(out)], capture_output=True, check=True, timeout=240)
            if abs(float(video.probe_duration(out, ff, fp) or 0) - duration) > 0.35:
                raise HTTPException(422, "试剪后时长异常，请检查原片的声画同步")
        dest.mkdir()
        for item in Path(tmp).glob("*.mp4"):
            item.replace(dest / item.name)
    return duration


def _arm_durations(dest: Path, fallback: float) -> dict[str, float]:
    ff = video.find_ffmpeg(None)
    fp = video.find_ffprobe(ff)
    out: dict[str, float] = {}
    for arm in ("A", "B"):
        clip = dest / f"{arm}.mp4"
        dur = float(video.probe_duration(clip, ff, fp) or 0) if clip.is_file() else 0.0
        out[arm] = round(dur if dur > 0 else fallback, 3)
    return out


def _arm_duration(recipe: dict, arm: str) -> float:
    arm_durs = recipe.get("arm_durations")
    if isinstance(arm_durs, dict):
        val = float(arm_durs.get(arm) or 0)
        if val > 0:
            return val
    return float(recipe["duration"])


def _cleanup_screening_media(root: Path, sid: str, studio=None) -> None:
    folder = root / ".screenings" / sid
    cdn_manifest = folder / "_cdn.json"
    cdn_keys: list[str] = []
    if cdn_manifest.is_file():
        try:
            data = json.loads(cdn_manifest.read_text(encoding="utf-8"))
            cdn_keys = [str(k) for k in (data.get("keys") or []) if k]
        except Exception:
            cdn_keys = []
    shutil.rmtree(folder, ignore_errors=True)
    if cdn_keys and studio is not None:
        def _del_remote():
            try:
                from filmkit.serve.media_cdn import S3Config, s3_delete_object

                cfg = S3Config.from_settings(studio.get_settings())
                if cfg is not None:
                    for key in cdn_keys:
                        s3_delete_object(cfg, key)
            except Exception:
                pass
        threading.Thread(target=_del_remote, daemon=True, name=f"screening-cdn-del-{sid[:8]}").start()


def _sync_screening_to_cdn_async(root: Path, studio, sid: str) -> None:
    """若已配置公网 S3/R2 CDN，开启试映时在后台把 A/B 两版推送到边缘节点，加速外网受邀观众播放。"""
    folder = root / ".screenings" / sid
    if not folder.is_dir():
        return
    try:
        from filmkit.serve.media_cdn import S3Config, s3_put_file

        cfg = S3Config.from_settings(studio.get_settings())
    except Exception:
        return
    if cfg is None or not cfg.public_base_url:
        return

    def _upload():
        try:
            urls: dict[str, str] = {}
            keys: list[str] = []
            for arm in ("A", "B"):
                clip = folder / f"{arm}.mp4"
                if not clip.is_file():
                    return
                key = f"{cfg.prefix}/_screenings/{sid}/{arm}.mp4"
                s3_put_file(cfg, clip, key)
                urls[arm] = f"{cfg.public_base_url}/{key}"
                keys.append(key)
            if folder.is_dir():
                tmp = folder / "_cdn.json.part"
                tmp.write_text(json.dumps({"urls": urls, "keys": keys}, ensure_ascii=False), encoding="utf-8")
                tmp.replace(folder / "_cdn.json")
        except Exception:
            pass

    threading.Thread(target=_upload, daemon=True, name=f"screening-cdn-{sid[:8]}").start()


def _screening_cdn_url(root: Path, sid: str, arm: str) -> str:
    manifest = root / ".screenings" / sid / "_cdn.json"
    if not manifest.is_file():
        return ""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        url = str((data.get("urls") or {}).get(arm) or "").strip()
        return url if url.startswith("https://") else ""
    except Exception:
        return ""


def _prune_stale_screening_media(root: Path, studio) -> None:
    base = root / ".screenings"
    if not base.is_dir():
        return
    with studio._lock:
        active_ids = {
            str(r["id"])
            for r in studio._conn.execute("SELECT id FROM screenings WHERE state NOT IN ('closed', 'failed')").fetchall()
        }
    now = time.time()
    for entry in base.iterdir():
        if not entry.is_dir() or entry.name in active_ids:
            continue
        try:
            if entry.name.startswith("tmp") and (now - entry.stat().st_mtime) < 3600:
                continue
        except OSError:
            continue
        shutil.rmtree(entry, ignore_errors=True)


def _one(studio, sid):
    with studio._lock:
        row = studio._conn.execute("SELECT * FROM screenings WHERE id=?", (sid,)).fetchone()
    if not row:
        raise HTTPException(404, "未找到试映")
    return dict(row)


def _valid(srv, studio, row):
    rec = json.loads(row["recipe"])
    _, ver = _version(srv, studio, row["project_id"], row["episode_id"], rec["next_id"])
    if ver != row["source_version"]:
        raise HTTPException(409, "原片或续集已更换，请重新试剪")
    return rec


def _bounds(n, hits):
    # Wilson 区间。保守地要求两组的区间不重叠，且只在结束后给复剪建议。
    p = hits / n
    z = 1.96
    delta = z * math.sqrt(p * (1 - p) / n + z**2 / (4 * n**2))
    center = p + z**2 / (2 * n)
    return tuple((center + sign * delta) / (1 + z**2 / n) for sign in (-1, 1))


def summarize(studio, row):
    recipe = json.loads(row["recipe"])
    with studio._lock:
        records = studio._conn.execute(
            "SELECT arm, COUNT(*) AS n, SUM(CASE WHEN watched>=3 THEN 1 ELSE 0 END) AS hook, "
            "SUM(CASE WHEN watched>=30 THEN 1 ELSE 0 END) AS stay, "
            "SUM(CASE WHEN finished_at>0 THEN 1 ELSE 0 END) AS finishes, SUM(followed) AS follows, "
            "AVG(watched) AS avg_watch_sec "
            "FROM screening_plays WHERE screening_id=? GROUP BY arm", (row["id"],),
        ).fetchall()
    counts = {}
    for r in records:
        d = dict(r)
        d["avg_watch_sec"] = round(float(d.get("avg_watch_sec") or 0.0), 1)
        counts[d["arm"]] = d
    arms = [
        counts.get(key, dict(arm=key, n=0, hook=0, stay=0, finishes=0, follows=0, avg_watch_sec=0.0))
        for key in ("A", "B")
    ]
    winner = ""
    if row["state"] == "preparing":
        note = "正在后台生成 A/B 两版试剪，稍候自动就绪"
    elif row["state"] == "failed":
        note = str(recipe.get("error") or "试剪生成失败，请检查原片音画完整性后重试")
    elif min(a["n"] for a in arms) < recipe["minimum"]:
        note = "样本不足，本轮不判胜负" if row["state"] == "closed" else "样本不足，保留两版继续观察"
    else:
        note = "完播差异尚不明确，保留两版"
        for best, other in (arms, arms[::-1]):
            if _bounds(best["n"], best["finishes"])[0] <= _bounds(other["n"], other["finishes"])[1]:
                continue
            if recipe["next_id"] and best["follows"] * other["n"] < other["follows"] * best["n"]:
                note = "完播较好的一版续看偏低，请复核结尾与续集衔接"
            elif row["state"] == "closed":
                winner = best["arm"]
                note = f"{winner} 版完播表现更好，建议复核该剪法并用下一集验证"
            else:
                note = "达到计划样本量，结束试映后再评估"
            break
    return {**recipe, "id": row["id"], "state": row["state"], "arms": arms, "note": note, "winner": winner}


def _history(studio, pid):
    with studio._lock:
        rows = studio._conn.execute(
            "SELECT * FROM screenings WHERE project_id=? ORDER BY created_at DESC LIMIT 30", (pid,)
        ).fetchall()
    return [summarize(studio, dict(row)) for row in rows]


def creation_context(studio, pid, story, audience="", comparables=(), *, quick=False):
    from filmkit.serve.analytics_feedback import build_retention_feedback_for_writers_room

    parts = [story]
    if quick:
        if audience.strip():
            parts.append("目标观众：" + audience.strip())
        parts.extend("对标作品（仅用于避开雷同）：" + s.strip()[:500] for s in comparables if s.strip())
    report = build_retention_feedback_for_writers_room(studio, pid, days=90)
    if report.get("sample_sufficient") and report.get("prompt_block"):
        parts.append(report["prompt_block"])
    for result in _history(studio, pid):
        if result["winner"]:
            treatment = "保留原场次顺序" if result["winner"] == "A" else (
                f"将第{result['start']:g}至{result['end']:g}秒的动作或台词提前")
            parts.append(f"本剧已结束的对照试映中，{treatment}的版本完播表现较好。"
                         "仅作参考，结合本集独有的角色困境设计不同的开头，不照抄镜头。")
            break
    return "\n\n".join(parts)


def register_studio_screenings(router, srv, studio, access):
    @router.get("/projects/{pid}/screenings")
    def history(request: Request, pid: str):
        access(request, pid)
        return {"items": _history(studio, pid)}

    @router.post("/projects/{pid}/screenings")
    def prepare(request: Request, pid: str, body: Trial):
        access(request, pid)
        src, version = _version(srv, studio, pid, body.episode_id, body.next_id)
        ff = video.find_ffmpeg(None)
        fp = video.find_ffprobe(ff)
        src_dur = float(video.probe_duration(src, ff, fp) or 0)
        if not 4 <= src_dur <= 600 or not 0.6 <= body.end - body.start <= 12 or body.end > src_dur - 1:
            raise HTTPException(422, "选择片尾前至少一秒的片段，片段长 0.6 至 12 秒，原片长 4 至 600 秒")
        sid = secrets.token_hex(16)
        dest = srv.root / ".screenings" / sid
        dist_guard = studio.lock_batch(f"screening_render:{pid}") if hasattr(studio, "lock_batch") else None
        if hasattr(studio, "lock_batch") and dist_guard is None:
            raise HTTPException(409, "正在准备本剧试映，请稍后再试")
        if not _render_slot.acquire(blocking=False):
            if dist_guard is not None:
                dist_guard.__exit__(None, None, None)
            raise HTTPException(409, "正在准备其他试映，请稍后再试")

        run_async = (body.async_render is True) or (body.async_render is None and src_dur > ASYNC_RENDER_THRESHOLD_SEC)
        base_recipe = {**body.model_dump(exclude={"async_render"}), "duration": src_dur}

        if run_async:
            with studio._lock, studio._conn:
                studio._conn.execute(
                    "INSERT INTO screenings(id,project_id,episode_id,source_version,recipe,state,created_at) "
                    "VALUES(?,?,?,?,?,'preparing',?)",
                    (sid, pid, body.episode_id, version, json.dumps(base_recipe), time.time()),
                )

            def _bg_render():
                try:
                    _prune_stale_screening_media(srv.root, studio)
                    duration = render_openings(src, dest, body)
                    arm_durs = _arm_durations(dest, duration)
                    done_recipe = {**base_recipe, "duration": duration, "arm_durations": arm_durs}
                    with studio._lock, studio._conn:
                        studio._conn.execute(
                            "UPDATE screenings SET state='draft', recipe=? WHERE id=? AND state='preparing'",
                            (json.dumps(done_recipe), sid),
                        )
                except Exception as exc:
                    _cleanup_screening_media(srv.root, sid, studio)
                    err_recipe = {**base_recipe, "error": f"试剪生成失败: {str(exc)[:180]}"}
                    with studio._lock, studio._conn:
                        studio._conn.execute(
                            "UPDATE screenings SET state='failed', recipe=? WHERE id=? AND state='preparing'",
                            (json.dumps(err_recipe, ensure_ascii=False), sid),
                        )
                finally:
                    _render_slot.release()
                    if dist_guard is not None:
                        dist_guard.__exit__(None, None, None)

            threading.Thread(target=_bg_render, daemon=True, name=f"screening-render-{sid[:8]}").start()
            return summarize(studio, _one(studio, sid))

        try:
            _prune_stale_screening_media(srv.root, studio)
            duration = render_openings(src, dest, body)
            arm_durs = _arm_durations(dest, duration)
        except (subprocess.SubprocessError, OSError) as exc:
            _cleanup_screening_media(srv.root, sid, studio)
            raise HTTPException(422, "无法生成试剪，请核对视频和音轨是否完整") from exc
        finally:
            _render_slot.release()
            if dist_guard is not None:
                dist_guard.__exit__(None, None, None)
        recipe = json.dumps({**base_recipe, "duration": duration, "arm_durations": arm_durs})
        with studio._lock, studio._conn:
            studio._conn.execute("INSERT INTO screenings(id,project_id,episode_id,source_version,recipe,state,created_at) "
                                 "VALUES(?,?,?,?,?,'draft',?)", (sid, pid, body.episode_id, version, recipe, time.time()))
        return summarize(studio, _one(studio, sid))

    @router.get("/screenings/{sid}/preview/{arm}")
    def preview(request: Request, sid: str, arm: Literal["A", "B"]):
        row = _one(studio, sid)
        access(request, row["project_id"])
        _valid(srv, studio, row)
        if row["state"] == "preparing":
            raise HTTPException(409, "试剪正在后台生成中，请稍候")
        clip = srv.root / ".screenings" / row["id"] / f"{arm}.mp4"
        if row["state"] in ("closed", "failed") or not clip.is_file():
            raise HTTPException(410, "试映已结束，预览视频已清理")
        return FileResponse(clip, media_type="video/mp4",
                            headers={"Cache-Control": "private, no-store"})

    @router.post("/screenings/{sid}/{action}")
    def change_state(request: Request, sid: str, action: Literal["open", "closed"]):
        row = _one(studio, sid)
        access(request, row["project_id"])
        if action == "open":
            _valid(srv, studio, row)
        with studio._lock, studio._conn:
            changed = studio._conn.execute(
                "UPDATE screenings SET state=? WHERE id=? AND state=?",
                (action, sid, "draft" if action == "open" else "open"),
            ).rowcount
        if not changed:
            raise HTTPException(409, "试映状态已变化，请刷新")
        if action == "open":
            _sync_screening_to_cdn_async(srv.root, studio, sid)
        elif action == "closed":
            _cleanup_screening_media(srv.root, sid, studio)
        return summarize(studio, _one(studio, sid))


def register_public_screenings(router, srv, studio, stream, visitor_hash):
    def active(sid):
        row = _one(studio, sid)
        if row["state"] != "open":
            raise HTTPException(404, "试映尚未开始或已结束")
        return row, _valid(srv, studio, row)

    def assign(request, sid, visitor):
        viewer = visitor_hash(request, visitor)
        return viewer, "AB"[hashlib.sha256(f"{sid}:{viewer}".encode()).digest()[0] % 2]

    @router.post("/screenings/{sid}/join")
    def join(request: Request, response: Response, sid: str, body: Viewer):
        _, recipe = active(sid)
        _, arm = assign(request, sid, body.visitor_id)
        response.set_cookie("fk_trial", body.visitor_id, max_age=86400, httponly=True, samesite="lax",
                            secure=is_https_request(request), path=f"/api/public/screenings/{sid}/")
        return {"url": f"/api/public/screenings/{sid}/play/{arm}", "duration": _arm_duration(recipe, arm),
                "next_id": recipe["next_id"]}

    @router.api_route("/screenings/{sid}/play/{arm}", methods=["GET", "HEAD"])
    def play(request: Request, sid: str, arm: Literal["A", "B"]):
        row, _ = active(sid)
        cid = request.cookies.get("fk_trial")
        if not cid or assign(request, sid, cid)[1] != arm:
            raise HTTPException(403, "请通过试映链接观看分配的版本")
        if request.query_params.get("direct") != "1":
            cdn_url = _screening_cdn_url(srv.root, row["id"], arm)
            if cdn_url:
                return RedirectResponse(cdn_url, status_code=302, headers={"Cache-Control": "private, no-store"})
        response = stream(request, srv.root / ".screenings" / row["id"] / f"{arm}.mp4", "video/mp4")
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @router.post("/screenings/{sid}/progress")
    def progress(request: Request, sid: str, body: Progress):
        _, recipe = active(sid)
        if request.cookies.get("fk_trial") != body.visitor_id:
            raise HTTPException(403, "请先进入试映")
        viewer, arm = assign(request, sid, body.visitor_id)
        now = time.time()
        with studio._lock, studio._conn:
            # 与结束试映的 UPDATE 串行化，避免另一副本在结算后写入迟到事件。
            lock = " FOR SHARE" if studio.is_postgres else ""
            status = studio._conn.execute("SELECT state FROM screenings WHERE id=?" + lock, (sid,)).fetchone()
            if not status or status["state"] != "open":
                raise HTTPException(404, "试映尚未开始或已结束")
            if body.event == "start":
                studio._conn.execute(
                    "INSERT INTO screening_plays(screening_id, viewer, arm, started_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(screening_id,viewer) DO NOTHING", (sid, viewer, arm, now))
            else:
                prev = studio._conn.execute(
                    "SELECT started_at,finished_at FROM screening_plays WHERE screening_id=? AND viewer=?",
                    (sid, viewer)).fetchone()
                if not prev:
                    raise HTTPException(409, "请先开始播放")
                elapsed = now - prev["started_at"]
                if body.event == "next":
                    if not recipe["next_id"] or not prev["finished_at"] or not (
                        1 <= now - prev["finished_at"] <= 86400 and body.seconds >= 3
                    ):
                        raise HTTPException(409, "不满足主动续看条件")
                    studio._conn.execute("UPDATE screening_plays SET followed=1 WHERE screening_id=? AND viewer=?",
                                         (sid, viewer))
                else:
                    duration = _arm_duration(recipe, arm)
                    actual = min(body.seconds, duration, max(0, elapsed) * 2 + 1)
                    finish = now if body.event == "finish" and actual >= duration - 0.25 else 0
                    studio._conn.execute(
                        "UPDATE screening_plays SET watched=MAX(watched, ?), "
                        "finished_at=CASE WHEN finished_at=0 THEN ? ELSE finished_at END "
                        "WHERE screening_id=? AND viewer=?", (actual, finish, sid, viewer))
        return {"ok": True}
