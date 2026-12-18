"""演播台拆分路由：秒级快封（仅改字幕/配乐/裁帧）、单镜 5 时刻动态连拍条、单镜首尾裁剪与存储健康治理。

从单体 studio_api.py 拆出独立子路由模块，降低耦合与回归风险。
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from filmkit import sfx as sfx_mod, video as vid
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import storage_gc, studio_qc
from filmkit.serve.studio_schemas import ShotTrimReq, StorageCleanupReq


def register_qc_storage_routes(
    router: APIRouter,
    srv: Any,
    studio: Any,
    guard_qc_failed: Callable[[str, str], None],
) -> None:
    """将快封、连拍条、首尾裁帧、存储治理等路由挂到 Studio API router。"""

    @router.get("/shots/{sid}/motion-strip")
    def shot_motion_strip(sid: str, force: bool = False):
        """单镜 5 时刻动态表情连拍图（10%/30%/50%/72%/90%），直接在浏览器查表情是否自然。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        if not ep or not proj:
            raise HTTPException(status_code=404, detail="所属剧集不存在")
        rel = studio_qc.build_shot_motion_strip(srv.root, proj, ep, shot, force=bool(force))
        if not rel:
            raise HTTPException(status_code=400, detail="当前分镜尚未生成动态视频片段，无法抽取 5 时刻连拍图")
        return FileResponse(str((srv.root / rel).resolve()), media_type="image/jpeg")

    @router.post("/shots/{sid}/trim")
    def trim_shot_clip(sid: str, body: ShotTrimReq):
        """2 秒内对单镜当前动态片段执行首尾裁帧（去开头/结尾瑕疵帧），生成新候选并立即切换。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ts = max(0.0, float(body.trim_start or 0.0))
        te = max(0.0, float(body.trim_end or 0.0))
        if ts <= 0.01 and te <= 0.01:
            updated = studio.update_shot(sid, trim_start=0.0, trim_end=0.0)
            return {"shot": updated, "trimmed": False, "duration": float((shot or {}).get("duration") or 0.0)}

        active = shot.get("active_candidate") or {}
        rel_p = str(active.get("path") or "")
        src = (srv.root / rel_p.lstrip("/")).resolve() if rel_p else None
        if not src or not src.is_file() or src.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
            raise HTTPException(status_code=400, detail="当前分镜没有可裁剪的动态视频候选")

        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        slug = f"{proj['slug']}_{ep['slug']}" if (proj and ep) else shot["episode_id"]
        out_rel = f"assets/{slug}/shot_{int(shot['sort_order']):02d}_trim_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / out_rel).resolve()

        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        _, new_dur, applied = vid.trim_clip_bounds(
            ff, src, out_abs, trim_start=ts, trim_end=te, ffprobe=fp, crf=16, preset="fast", threads=4,
        )
        if not applied or not out_abs.is_file():
            raise HTTPException(status_code=400, detail="裁剪幅度过小或视频时长不足，未产生新片段")

        orig_src = str(active.get("source") or "clip").split("+trim")[0]
        new_source = f"{orig_src}+trim({ts:.1f},{te:.1f})"
        studio.add_shot_candidate(sid, path=out_rel, kind="clip", source=new_source)
        updated = studio.update_shot(sid, trim_start=0.0, trim_end=0.0, duration=round(new_dur, 2))
        return {"shot": updated, "trimmed": True, "duration": round(new_dur, 2), "path": out_rel}

    @router.post("/episodes/{eid}/fast-repack")
    def fast_repack_episode(eid: str):
        """改字幕/换配乐/调光色秒级快封：按源文件指纹缓存已标准化的分镜段，跳过未改动分镜重编码，仅重混音轨与烧录字幕。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        guard_qc_failed(eid, "秒级快封")

        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="该剧集还没有分镜")

        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        st = studio.get_settings()
        slug = f"{proj['slug']}_{ep['slug']}"
        film_dir = (srv.root / "films" / slug).resolve()
        cache_dir = film_dir / "_fast_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)

        # 检测已有动态片段的分辨率（复用 1080p 或 768p，不降质）
        clip_paths: list[tuple[dict[str, Any], Path]] = []
        for idx, s in enumerate(shots, 1):
            act = s.get("active_candidate") or {}
            rp = str(act.get("path") or "")
            ap = (srv.root / rp.lstrip("/")).resolve() if rp else None
            if not ap or not ap.is_file() or ap.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
                raise HTTPException(
                    status_code=400,
                    detail=f"第 {idx} 镜尚未生成动态视频，秒级快封仅适用于全部已出动态片段的剧集",
                )
            clip_paths.append((s, ap))

        w0, h0 = vid.probe_resolution(clip_paths[0][1], ff, fp)
        w_out = w0 if w0 >= 320 else (768 if (ep.get("aspect") or "vertical") == "vertical" else 1344)
        h_out = h0 if h0 >= 320 else (1344 if (ep.get("aspect") or "vertical") == "vertical" else 768)
        w_out -= w_out % 2
        h_out -= h_out % 2

        t0 = time.time()
        reused_segs = 0
        encoded_segs = 0
        segments: list[str] = []
        durations: list[float] = []
        subs: list[tuple[float, float, str]] = []
        overlays: list[tuple[float, float, str]] = []
        cur_t = 0.0

        for idx, (s, ap) in enumerate(clip_paths, 1):
            ts_cut = max(0.0, float(s.get("trim_start") or 0.0))
            te_cut = max(0.0, float(s.get("trim_end") or 0.0))
            stat = ap.stat()
            sig = hashlib.sha256(
                f"{ap}:{stat.st_size}:{int(stat.st_mtime)}:{w_out}x{h_out}:{ts_cut:.2f}:{te_cut:.2f}".encode("utf-8")
            ).hexdigest()[:16]
            seg = cache_dir / f"seg_{idx:02d}_{sig}.mp4"
            if seg.is_file() and seg.stat().st_size > 8192:
                reused_segs += 1
            else:
                src_for_norm = ap
                if ts_cut > 0.01 or te_cut > 0.01:
                    cut_tmp = cache_dir / f"cut_{idx:02d}_{sig}.mp4"
                    cut_p, _, did = vid.trim_clip_bounds(
                        ff, ap, cut_tmp, trim_start=ts_cut, trim_end=te_cut, ffprobe=fp, crf=16, preset="fast", threads=4,
                    )
                    if did:
                        src_for_norm = cut_p
                vid.normalize_clip(ff, src_for_norm, seg, w_out, h_out, 30, crf=16, preset="fast", threads=4)
                encoded_segs += 1

            dur = float(vid.probe_duration(seg, ff, fp) or 4.0)
            raw_sub = (s.get("subtitle") or s.get("dialogue") or "").strip()
            if raw_sub:
                from filmkit.serve import engines
                _, clean_txt = engines._split_dialogue_speaker(raw_sub)
                txt = (clean_txt or raw_sub).strip()
                if txt:
                    subs.append((round(cur_t + 0.12, 3), round(cur_t + max(0.5, dur - 0.15), 3), txt))
            if (s.get("overlay_text") or "").strip():
                overlays.append((round(cur_t + 0.2, 3), round(cur_t + max(0.6, dur - 0.2), 3), str(s["overlay_text"]).strip()))
            segments.append(seg.name)
            durations.append(dur)
            cur_t += dur

        total = sum(durations)
        cat_sig = hashlib.sha256(",".join(segments).encode("utf-8")).hexdigest()[:16]
        cat_name = f"_cat_{cat_sig}.mp4"
        if not (cache_dir / cat_name).is_file():
            vid.concat_video(ff, cache_dir, segments, cat_name)
        native_audio = vid.concat_audio(
            ff, cache_dir, segments, durations, f"_aud_{cat_sig}.m4a", fp,
            room_tone=True, jcut_sec=float(st.get("audio_jcut_sec", 0.10) or 0.0),
            lcut_sec=float(st.get("audio_lcut_sec", 0.14) or 0.0),
            lip_sync_flags=[True] * len(segments), normalize_shots=True,
        )

        sub_preset = (ep.get("subtitle_preset") or st.get("default_subtitle_preset") or "cinema_sub").strip()
        ass_name = f"{slug}_fast_{int(time.time())}.ass"
        ass_path = cache_dir / ass_name
        vid.write_ass(
            ass_path, subs, width=w_out, height=h_out, preset=sub_preset,
            title_banner=(ep.get("title_banner") or ""), split_sentences=False,
            strip_speaker=True, karaoke=False, overlays=overlays,
        )

        bgm_rel = ep.get("bgm_path") or proj.get("bgm_path") or ""
        bgm_abs = (srv.root / bgm_rel.lstrip("/")).resolve() if bgm_rel else None
        bgm_str = str(bgm_abs) if (bgm_abs and bgm_abs.is_file()) else None
        bgm_vol = float(ep.get("bgm_volume") if ep.get("bgm_volume") is not None else 0.24)
        bgm_flt = vid.build_emotion_bgm_filter(durations, [s.get("emotion") or "" for s in shots], auto_arc=True)

        rt_tone = str(st.get("room_tone") or "warm_indoor").strip()
        rt_str = None
        if rt_tone and rt_tone != "none":
            rt_p = cache_dir / f"_rt_{rt_tone}.m4a"
            sfx_mod.build_continuous_room_tone(ff, rt_p, tone=("warm_indoor" if rt_tone == "auto" else rt_tone), total_sec=total + 2.0)
            if rt_p.is_file():
                rt_str = str(rt_p)

        out_name = f"{slug}_final.mp4"
        out_mp4 = vid.finalize(
            ff, cache_dir, cat_name, out_name,
            subtitle_filter=vid.build_ass_filter(ass_name),
            native_audio=native_audio,
            bgm=bgm_str, bgm_volume=bgm_vol, native_volume=1.0,
            duck_bgm=bool(ep.get("duck_bgm", True)),
            bgm_emotion_filter=bgm_flt if bgm_str else None,
            bgm_vocal_pocket=bool(st.get("bgm_vocal_pocket", True)),
            room_tone_audio=rt_str, room_tone_volume=0.04,
            fade_out=1.0, video_fade_out=0.5, total=total,
            crf=16, preset="fast", threads=4, loudnorm=True, target_lufs=-15.0,
            film_finish=False, film_mastering="none", output_fps=30, strip_metadata=True,
        )
        ok, errs, warns = verify_film(out_mp4, ff, fp)
        if not ok:
            raise HTTPException(status_code=500, detail=f"快封成片自检失败: {errs}")

        final_dst = film_dir / out_name
        shutil.copy2(out_mp4, final_dst)
        elapsed = round(time.time() - t0, 2)
        return {
            "ok": True,
            "path": f"films/{slug}/{out_name}",
            "video_url": f"/api/studio/episodes/{eid}/video?t={int(time.time())}",
            "duration_sec": round(total, 2),
            "resolution": f"{w_out}x{h_out}",
            "reused_segments": reused_segs,
            "encoded_segments": encoded_segs,
            "elapsed_sec": elapsed,
            "warnings": warns,
        }

    @router.get("/storage/health")
    def get_storage_health(retention_days: int = 7):
        """查看演播台磁盘容量水位、各目录占用与可安全回收临时缓存体积。"""
        return storage_gc.inspect_storage(srv.root, studio, retention_days=retention_days)

    @router.post("/storage/cleanup")
    def run_storage_cleanup(body: StorageCleanupReq):
        """安全清理临时工作目录与过期预览缓存（默认 dry_run=True 预览，绝不触碰 filmkit-backups/、数据库与成片）。"""
        return storage_gc.cleanup_storage(
            srv.root, studio, retention_days=int(body.retention_days), dry_run=bool(body.dry_run),
        )
