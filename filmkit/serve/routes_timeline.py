"""多轨可视化时间轴后端路由：
提供逐镜真实音频波形包络、3 帧画轨缩略图条、BPM 节拍标尺、字幕块与 SFX 坐标，以及时间轴批量保存与一键快封接口。
"""
from __future__ import annotations

import array
import hashlib
import json
import math
import subprocess
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from filmkit import video as vid
from filmkit.pipeline import audio_sync


class TimelineClipEdit(BaseModel):
    shot_id: str
    trim_start: float | None = None
    trim_end: float | None = None
    duration: float | None = None
    subtitle: str | None = None
    transition: str | None = None
    sfx: str | None = None
    keyframes: list[dict[str, Any]] | None = None
    audio_gain: float | None = None


class TimelineApplyReq(BaseModel):
    clips: list[TimelineClipEdit] = Field(default_factory=list)
    shot_order: list[str] = Field(default_factory=list)
    bpm: float | None = None
    bgm_volume: float | None = None
    duck_bgm: bool | None = None


def extract_audio_waveform_peaks(
    ffmpeg: str,
    media_path: Path,
    *,
    bars: int = 36,
    cache_path: Path | None = None,
) -> list[float]:
    """用纯标准库 + FFmpeg 提取音轨归一化振幅包络数组（0.0~1.0），供多轨时间轴实时绘制真实声波。"""
    n_bars = max(8, min(160, int(bars)))
    if cache_path and cache_path.is_file():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(cached, list) and len(cached) == n_bars:
                return [float(x) for x in cached]
        except Exception:
            pass

    src = Path(media_path)
    if not src.is_file():
        return [0.0] * n_bars
    sr = 1000
    cmd = [
        str(ffmpeg), "-v", "error", "-i", str(src),
        "-vn", "-ac", "1", "-ar", str(sr),
        "-f", "s16le", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=12)
    except Exception:
        return [0.0] * n_bars
    raw = proc.stdout or b""
    if len(raw) < 40:
        peaks = [0.0] * n_bars
    else:
        samples = array.array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
        total_n = len(samples)
        raw_rms: list[float] = []
        for i in range(n_bars):
            lo = int(i * total_n / n_bars)
            hi = max(lo + 1, int((i + 1) * total_n / n_bars))
            seg = samples[lo:hi]
            if not seg:
                raw_rms.append(0.0)
                continue
            acc = 0.0
            for v in seg:
                acc += v * v
            raw_rms.append(math.sqrt(acc / len(seg)))
        mx = max(raw_rms) if raw_rms else 0.0
        if mx < 40.0:
            peaks = [0.0] * n_bars
        else:
            peaks = [round(min(1.0, v / mx), 3) for v in raw_rms]

    if cache_path:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(peaks), encoding="utf-8")
        except Exception:
            pass
    return peaks


def build_shot_filmstrip_jpg(
    ffmpeg: str,
    ffprobe: str | None,
    media_path: Path,
    out_jpg: Path,
    *,
    tiles: int = 3,
) -> Path | None:
    """为视频/静图分镜生成轻量横排缩略图胶片条（默认 3 帧拼接，单张 <25KB），供时间轴视频轨渲染。"""
    src = Path(media_path)
    if not src.is_file():
        return None
    if out_jpg.is_file() and out_jpg.stat().st_size > 1024:
        return out_jpg
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    is_vid = src.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
    tmp = out_jpg.with_name(f".{out_jpg.stem}_tmp.jpg")
    try:
        if not is_vid:
            vid.run([
                str(ffmpeg), "-y", "-v", "error", "-i", str(src),
                "-vf", "scale=160:90:force_original_aspect_ratio=increase,crop=160:90",
                "-q:v", "5", str(tmp),
            ])
        else:
            dur = float(vid.probe_duration(src, ffmpeg, ffprobe) or 2.0)
            n = max(1, min(5, int(tiles)))
            fps_sel = max(0.2, n / max(0.5, dur))
            vf = (
                f"fps={fps_sel:.4f},scale=160:90:force_original_aspect_ratio=increase,"
                f"crop=160:90,tile={n}x1"
            )
            vid.run([
                str(ffmpeg), "-y", "-v", "error", "-i", str(src),
                "-frames:v", "1", "-vf", vf, "-q:v", "5", str(tmp),
            ])
        if tmp.is_file() and tmp.stat().st_size > 200:
            tmp.replace(out_jpg)
            return out_jpg
    except Exception:
        pass
    finally:
        tmp.unlink(missing_ok=True)
    return None


def register_timeline_routes(router: APIRouter, srv: Any, studio: Any) -> None:
    """挂载多轨时间轴数据、画轨胶片条及批量编辑保存路由。"""

    @router.get("/shots/{sid}/filmstrip")
    def get_shot_filmstrip(sid: str):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        active = shot.get("active_candidate") or {}
        rp = str(active.get("path") or "")
        if not rp:
            raise HTTPException(status_code=404, detail="该分镜尚无画面素材")
        ap = (srv.root / rp.lstrip("/")).resolve()
        if not ap.is_file():
            raise HTTPException(status_code=404, detail="素材文件不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        slug = f"{proj['slug']}_{ep['slug']}" if (proj and ep) else shot["episode_id"]
        cache_dir = (srv.root / "films" / slug / "_fast_cache").resolve()
        st_f = ap.stat()
        sig = hashlib.sha256(f"{ap}:{st_f.st_size}:{int(st_f.st_mtime)}".encode("utf-8")).hexdigest()[:12]
        out_jpg = cache_dir / f"_fs_{sid}_{sig}.jpg"
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        built = build_shot_filmstrip_jpg(ff, fp, ap, out_jpg)
        if not built:
            raise HTTPException(status_code=500, detail="无法抽取分镜缩略图条")
        return FileResponse(str(built), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})

    @router.get("/episodes/{eid}/timeline")
    def get_episode_timeline(eid: str):
        """返回剪映/达芬奇式多轨时间轴完整数据（视频画轨+真实波形+词句字幕轨+BPM节拍标尺+SFX标记）。"""
        from filmkit.publish.packager import resolve_episode_video
        from filmkit.serve import engines

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        slug = f"{proj['slug']}_{ep['slug']}"
        film_dir = (srv.root / "films" / slug).resolve()
        cache_dir = film_dir / "_fast_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        asr_cache: dict[str, Any] = {}
        asr_file = (srv.root / "assets" / slug / "qc_asr_cache.json").resolve()
        if asr_file.is_file():
            try:
                loaded = json.loads(asr_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    asr_cache = loaded
            except Exception:
                asr_cache = {}

        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)

        clips: list[dict[str, Any]] = []
        subtitles: list[dict[str, Any]] = []
        sfx_markers: list[dict[str, Any]] = []
        cur_t = 0.0

        for s in shots:
            act = s.get("active_candidate") or {}
            rp = str(act.get("path") or "")
            ap = (srv.root / rp.lstrip("/")).resolve() if rp else None
            exists = bool(ap and ap.is_file())
            is_clip = bool(exists and ap and ap.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"))
            ts = max(0.0, float(s.get("trim_start") or 0.0))
            te = max(0.0, float(s.get("trim_end") or 0.0))

            if is_clip and ap is not None:
                orig_dur = float(vid.probe_duration(ap, ff, fp) or float(s.get("duration") or 3.5))
                eff_dur = max(0.4, orig_dur - ts - te)
                st_f = ap.stat()
                wf_sig = hashlib.sha256(f"{ap}:{st_f.st_size}:{int(st_f.st_mtime)}".encode("utf-8")).hexdigest()[:12]
                waveform = extract_audio_waveform_peaks(ff, ap, bars=36, cache_path=cache_dir / f"_wf_{s['id']}_{wf_sig}.json")
            else:
                orig_dur = max(0.5, float(s.get("duration") or 3.5))
                eff_dur = orig_dur
                waveform = [0.0] * 36

            raw_sub = (s.get("subtitle") or s.get("dialogue") or "").strip()
            if raw_sub:
                _, clean_txt = engines._split_dialogue_speaker(raw_sub)
                txt = (clean_txt or raw_sub).strip()
                if txt:
                    cached_asr = asr_cache.get(f"{s['id']}:{rp}")
                    aligned = []
                    if is_clip and ap is not None and isinstance(cached_asr, dict):
                        try:
                            aligned = audio_sync.align_clauses_to_audio(
                                ff, ap, eff_dur, expected_line=txt, asr_result=cached_asr, offset=cur_t,
                            )
                        except Exception:
                            aligned = []
                    if aligned:
                        for st_s, ed_s, sub_txt in aligned:
                            subtitles.append({
                                "shot_id": s["id"],
                                "sort_order": s["sort_order"],
                                "start": round(st_s, 3),
                                "end": round(ed_s, 3),
                                "text": sub_txt,
                            })
                    else:
                        subtitles.append({
                            "shot_id": s["id"],
                            "sort_order": s["sort_order"],
                            "start": round(cur_t + 0.1, 3),
                            "end": round(cur_t + max(0.4, eff_dur - 0.1), 3),
                            "text": txt,
                        })

            raw_sfx = str(s.get("sfx") or "").strip()
            if raw_sfx:
                for nm in [x.strip() for x in raw_sfx.split(",") if x.strip()]:
                    sfx_markers.append({
                        "shot_id": s["id"],
                        "sort_order": s["sort_order"],
                        "time": round(cur_t, 3),
                        "name": nm,
                    })

            clips.append({
                "shot_id": s["id"],
                "sort_order": s["sort_order"],
                "start": round(cur_t, 3),
                "duration": round(eff_dur, 3),
                "orig_duration": round(orig_dur, 3),
                "trim_start": round(ts, 3),
                "trim_end": round(te, 3),
                "has_media": exists,
                "has_clip": is_clip,
                "filmstrip_url": f"/api/studio/shots/{s['id']}/filmstrip" if exists else "",
                "media_url": f"/api/assets?path={rp}" if exists else "",
                "waveform": waveform,
                "transition": s.get("transition") or "",
                "sfx": raw_sfx,
                "emotion": s.get("emotion") or "",
                "engine_override": s.get("engine_override") or "",
                "lip_sync": bool(s.get("lip_sync", False)),
                "dialogue": s.get("dialogue") or "",
                "subtitle": s.get("subtitle") or "",
                "product_overlay_path": s.get("product_overlay_path") or "",
                "keyframes": s.get("keyframes") or [],
                "audio_gain": float(s.get("audio_gain") if s.get("audio_gain") is not None else 1.0),
                "driving_video_path": s.get("driving_video_path") or "",
            })
            cur_t += eff_dur

        total_dur = round(cur_t, 3)
        bpm = max(0.0, float(ep.get("bpm") or 0.0))
        beats: list[float] = []
        if bpm > 0.0 and total_dur > 0.0:
            step = 60.0 / bpm
            t_b = 0.0
            while t_b <= total_dur + 0.001 and len(beats) < 600:
                beats.append(round(t_b, 3))
                t_b += step

        bgm_rel = (ep.get("bgm_path") or proj.get("bgm_path") or "").strip()
        bgm_abs = (srv.root / bgm_rel.lstrip("/")).resolve() if bgm_rel else None
        bgm_wf: list[float] = []
        if bgm_abs and bgm_abs.is_file():
            b_st = bgm_abs.stat()
            b_sig = hashlib.sha256(f"{bgm_abs}:{b_st.st_size}:{int(b_st.st_mtime)}".encode("utf-8")).hexdigest()[:12]
            bgm_wf = extract_audio_waveform_peaks(ff, bgm_abs, bars=96, cache_path=cache_dir / f"_wf_bgm_{b_sig}.json")

        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        final_vid = resolve_episode_video(srv.root, proj, ep, last_task)
        has_video = bool(final_vid and final_vid.is_file())
        hls_master = film_dir / "_hls" / "master.m3u8"

        return {
            "episode_id": eid,
            "project_id": proj["id"],
            "title": ep.get("title") or "",
            "total_duration": total_dur,
            "bpm": bpm,
            "beats": beats,
            "transition": ep.get("transition") or "cut",
            "has_video": has_video,
            "video_url": f"/api/studio/episodes/{eid}/video" if has_video else "",
            "hls_ready": hls_master.is_file(),
            "hls_url": f"/api/studio/episodes/{eid}/hls/master.m3u8" if has_video else "",
            "clips": clips,
            "subtitles": subtitles,
            "sfx_markers": sfx_markers,
            "bgm": {
                "path": bgm_rel,
                "name": Path(bgm_rel).name if bgm_rel else "",
                "volume": float(ep.get("bgm_volume") if ep.get("bgm_volume") is not None else 0.32),
                "duck_bgm": bool(ep.get("duck_bgm", True)),
                "waveform": bgm_wf,
            },
        }

    @router.post("/episodes/{eid}/timeline/apply")
    def apply_episode_timeline(eid: str, body: TimelineApplyReq):
        """将时间轴上可视拖拽修改的裁切、字幕、转场、SFX、拍速与分镜顺序一次性原子保存。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")

        ep_patch: dict[str, Any] = {}
        if body.bpm is not None:
            ep_patch["bpm"] = max(0.0, min(240.0, float(body.bpm)))
        if body.bgm_volume is not None:
            ep_patch["bgm_volume"] = max(0.0, min(1.5, float(body.bgm_volume)))
        if body.duck_bgm is not None:
            ep_patch["duck_bgm"] = bool(body.duck_bgm)
        changes: dict[str, dict[str, Any]] = {}
        for item in body.clips:
            if item.shot_id in changes:
                raise HTTPException(status_code=400, detail="同一分镜不能重复提交")
            fields: dict[str, Any] = {}
            if item.trim_start is not None:
                fields["trim_start"] = max(0.0, float(item.trim_start))
            if item.trim_end is not None:
                fields["trim_end"] = max(0.0, float(item.trim_end))
            if item.duration is not None:
                fields["duration"] = max(0.4, float(item.duration))
            if item.subtitle is not None:
                fields["subtitle"] = item.subtitle
            if item.transition is not None:
                fields["transition"] = item.transition
            if item.sfx is not None:
                fields["sfx"] = item.sfx
            if item.keyframes is not None:
                fields["keyframes"] = item.keyframes
            if item.audio_gain is not None:
                fields["audio_gain"] = max(0.0, min(2.0, float(item.audio_gain)))
            changes[item.shot_id] = fields

        updated_cnt = 0
        with studio.edit_transaction():
            if not studio.get_episode(eid):
                raise HTTPException(status_code=404, detail="剧集不存在")
            current = [s["id"] for s in studio.list_shots(eid)]
            ids = set(current)
            if not changes.keys() <= ids:
                raise HTTPException(status_code=403, detail="包含已删除或不属于当前剧集的分镜")
            if body.shot_order and (set(body.shot_order) != ids or len(body.shot_order) != len(ids)):
                raise HTTPException(status_code=409, detail="镜头顺序与当前分镜不符，请刷新后再保存")
            if ep_patch:
                studio.update_episode(eid, **ep_patch)
            for sid, fields in changes.items():
                if fields:
                    studio.update_shot(sid, **fields)
                    updated_cnt += 1
            if body.shot_order and body.shot_order != current:
                studio.reorder_shots(eid, body.shot_order)

        return {
            "ok": True,
            "updated_clips": updated_cnt,
            "reordered": bool(body.shot_order),
            "episode": studio.get_episode(eid),
            "shots": studio.list_shots(eid),
        }
