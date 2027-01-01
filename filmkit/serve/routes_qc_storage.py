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

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from filmkit import sfx as sfx_mod, video as vid
from filmkit.pipeline import audio_sync, direction, keyframes as kf_mod
from filmkit.pipeline.render_cache import file_digest, lock_output, publish_verified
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

    @router.post("/shots/{sid}/product-overlay")
    async def upload_shot_product_overlay(sid: str, request: Request, position: str = "bottom_right"):
        """上传商业广告/带货单镜的透明 PNG 产品/Logo/价格贴片，在合成与快封阶段像素级清晰叠加（零 AI 乱码）。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        slug = f"{proj['slug']}_{ep['slug']}" if (proj and ep) else shot["episode_id"]

        ctype = (request.headers.get("content-type") or "").lower()
        if "multipart/form-data" in ctype:
            form = await request.form()
            up = form.get("file")
            if up is None or not hasattr(up, "read"):
                raise HTTPException(status_code=400, detail="缺少上传文件字段 file")
            data = await up.read()
            fname = getattr(up, "filename", "") or "overlay.png"
            pos_form = form.get("position")
            if isinstance(pos_form, str) and pos_form.strip():
                position = pos_form.strip()
        else:
            data = await request.body()
            fname = request.query_params.get("filename") or "overlay.png"
        if not data or len(data) > 20 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="叠加图大小须在 1B ~ 20MB 之间")
        suf = Path(fname).suffix.lower()
        if suf not in (".png", ".webp", ".jpg", ".jpeg"):
            suf = ".png"
        rel = f"assets/{slug}/overlay_{sid}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        updated = studio.update_shot(sid, product_overlay_path=rel, product_overlay_pos=position)
        return {"shot": updated, "path": rel, "url": f"/api/assets?path={rel}"}

    @router.post("/episodes/{eid}/detect-bpm")
    def detect_episode_bpm(eid: str, apply: bool = True):
        """对当前剧集（或项目）绑定的 BGM 音频自动探测拍速 BPM（纯标准库包络自相关，毫秒级可用）并可一键写回剧集。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        bgm_rel = (ep.get("bgm_path") or (proj.get("bgm_path") if proj else "") or "").strip()
        if not bgm_rel:
            raise HTTPException(status_code=400, detail="当前剧集尚未绑定背景音乐 BGM，请先上传或 AI 生成配乐")
        bgm_abs = (srv.root / bgm_rel.lstrip("/")).resolve()
        if not bgm_abs.is_file():
            raise HTTPException(status_code=404, detail="绑定的 BGM 音频文件不存在")
        ff = vid.find_ffmpeg(None)
        bpm, conf = vid.detect_audio_bpm(ff, bgm_abs)
        if bpm <= 0.0:
            raise HTTPException(status_code=400, detail="未从该音频中检测到清晰稳定节拍（可能为纯氛围铺底或静音），请手动填写 BPM")
        updated_ep = studio.update_episode(eid, bpm=round(bpm)) if apply else ep
        return {
            "ok": True,
            "bpm": round(bpm, 1),
            "applied_bpm": round(bpm) if apply else float(ep.get("bpm") or 0.0),
            "confidence": conf,
            "episode": updated_ep,
        }

    @router.post("/episodes/{eid}/sync-bpm-durations")
    def sync_episode_bpm_durations(eid: str):
        """生视频前按 BPM 拍点网格一键对齐全集分镜时长：让 AI 模型在生成阶段就把动作高潮演在拍点上，避免成片后硬裁尾帧。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="该剧集还没有分镜")

        bpm = max(0.0, float(ep.get("bpm") or 0.0))
        auto_detected = False
        if bpm <= 0.0:
            bgm_rel = (ep.get("bgm_path") or (proj.get("bgm_path") if proj else "") or "").strip()
            if bgm_rel:
                bgm_abs = (srv.root / bgm_rel.lstrip("/")).resolve()
                if bgm_abs.is_file():
                    ff = vid.find_ffmpeg(None)
                    det_bpm, _ = vid.detect_audio_bpm(ff, bgm_abs)
                    if det_bpm > 0.0:
                        bpm = float(round(det_bpm))
                        studio.update_episode(eid, bpm=bpm)
                        auto_detected = True
        if bpm <= 0.0:
            raise HTTPException(status_code=400, detail="请先设置本集 BPM 拍速，或绑定带节拍的 BGM 后再按拍对齐分镜时长")

        adjusted: list[dict[str, Any]] = []
        for s in shots:
            old_dur = float(s.get("duration") or 3.5)
            # 已规划对白的镜头不得因吸附节拍缩短，尤其是超过 8 秒的整场戏。
            min_dur = old_dur if str(s.get("dialogue") or "").strip() else 1.5
            new_dur = round(vid.snap_duration_to_bpm(old_dur, bpm, min_sec=min_dur, max_sec=max(8.0, old_dur), trim_only=False), 2)
            if abs(new_dur - old_dur) >= 0.02:
                studio.update_shot(s["id"], duration=new_dur)
            adjusted.append({
                "shot_id": s["id"],
                "sort_order": s["sort_order"],
                "old_duration": round(old_dur, 2),
                "duration": new_dur,
            })
        return {
            "ok": True,
            "bpm": bpm,
            "auto_detected": auto_detected,
            "adjusted": adjusted,
            "shots": studio.list_shots(eid),
        }

    @router.post("/episodes/{eid}/fast-repack")
    def fast_repack_episode(eid: str):
        """改字幕/换配乐/调光色秒级快封：按源文件指纹缓存已标准化的分镜段，跳过未改动分镜重编码；支持词句级对齐字幕、跨镜色彩锚点对齐、BPM 踩点裁切与透明产品叠加。"""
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
        try:
            guard = lock_output(film_dir)
        except SystemExit as exc:
            raise HTTPException(status_code=409, detail="本集正在合成，请稍后再快封") from exc
        with guard:
            return _repack_locked(eid, proj, ep, shots, ff, fp, st, slug, film_dir, cache_dir)

    def _repack_locked(eid, proj, ep, shots, ff, fp, st, slug, film_dir, cache_dir):
        asr_cache: dict[str, Any] = {}
        asr_cache_file = (srv.root / "assets" / slug / "qc_asr_cache.json").resolve()
        if asr_cache_file.is_file():
            try:
                loaded = json.loads(asr_cache_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    asr_cache = loaded
            except Exception:
                asr_cache = {}

        # 检测已有动态片段的分辨率（复用 1080p 或 768p，不降质）
        clip_paths: list[tuple[dict[str, Any], Path, str]] = []
        for idx, s in enumerate(shots, 1):
            act = s.get("active_candidate") or {}
            rp = str(act.get("path") or "")
            ap = (srv.root / rp.lstrip("/")).resolve() if rp else None
            if not ap or not ap.is_file() or ap.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
                raise HTTPException(
                    status_code=400,
                    detail=f"第 {idx} 镜尚未生成动态视频，秒级快封仅适用于全部已出动态片段的剧集",
                )
            clip_paths.append((s, ap, rp))

        spoken = any(str(s.get("dialogue") or "").strip() or s.get("dialogue_lines") for s in shots)
        if spoken:
            try:
                cfg, _ = studio.compile_episode_config(srv.root, eid)
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            if cfg.get("tts") != "none" or cfg.get("redrive_dubbed_lips"):
                raise HTTPException(status_code=409, detail="本集使用独立配音，快封无法保留配音和口型。请使用完整渲染，原成片已保留。")

        w0, h0 = vid.probe_resolution(clip_paths[0][1], ff, fp)
        w_out = w0 if w0 >= 320 else (768 if (ep.get("aspect") or "vertical") == "vertical" else 1344)
        h_out = h0 if h0 >= 320 else (1344 if (ep.get("aspect") or "vertical") == "vertical" else 768)
        w_out -= w_out % 2
        h_out -= h_out % 2

        ep_bpm = max(0.0, float(ep.get("bpm") or 0.0))
        proj_preset = str(proj.get("preset") or "chinese_viral_skit").strip()
        use_color_match = bool(st.get("scene_color_match", False))
        export_profile = str(ep.get("export_profile") or "standard").strip().lower()
        if export_profile not in ("viral_skit", "clean_film", "standard"):
            export_profile = "standard"
        is_clean_film = export_profile == "clean_film"
        is_viral_skit = export_profile == "viral_skit"
        target_fps = 30 if is_viral_skit else int(st.get("output_fps") or 24)

        t0 = time.time()
        reused_segs = 0
        encoded_segs = 0
        overlays_applied = 0
        bpm_snapped = 0
        keyframes_applied = 0
        color_matched_segments = 0
        clause_aligned_subs = 0

        # 阶段一：标准化 + 首尾裁帧 + BPM 踩点 + 透明产品叠加 + 关键帧曲线与独立音频增益（按指纹缓存）
        norm_entries: list[tuple[dict[str, Any], Path, str, str]] = []
        for idx, (s, ap, rp) in enumerate(clip_paths, 1):
            ts_cut = max(0.0, float(s.get("trim_start") or 0.0))
            te_cut = max(0.0, float(s.get("trim_end") or 0.0))
            shot_kfs = kf_mod.normalize_keyframes(s.get("keyframes") or s.get("keyframes_json"))
            has_kf = kf_mod.has_active_keyframes(shot_kfs)
            ov_rel = str(s.get("product_overlay_path") or "").strip()
            ov_pos = str(s.get("product_overlay_pos") or "bottom_right").strip()
            ov_abs = (srv.root / ov_rel.lstrip("/")).resolve() if ov_rel else None
            has_ov = bool(ov_abs and ov_abs.is_file())
            ov_sig = ""
            if has_ov and ov_abs is not None:
                ov_sig = f":{ov_abs}:{file_digest(ov_abs)}:{ov_pos}"
            kf_sig = f":kf3={json.dumps(shot_kfs, separators=(',', ':'))}" if has_kf else ""
            has_dialogue = bool(str(s.get("dialogue") or "").strip() or s.get("dialogue_lines"))
            # 启用踩点的旧缓存可能已把超过 8 秒的镜头或对白尾音裁掉。
            allow_snap = ep_bpm > 0 and not direction.protected_timing(s)
            bpm_sig = f"bpm-v3:{ep_bpm:.3f}:dialogue={int(has_dialogue)}" if allow_snap else "bpm0.0"
            sig = hashlib.sha256(
                f"{ap}:{file_digest(ap)}:{w_out}x{h_out}:{target_fps}fps:{ts_cut:.3f}:{te_cut:.3f}:{bpm_sig}{ov_sig}{kf_sig}".encode("utf-8")
            ).hexdigest()[:16]
            seg = cache_dir / f"seg_{idx:02d}_{sig}.mp4"
            bpm_tmp = cache_dir / f"bpm_{idx:02d}_{sig}.mp4"
            if seg.is_file() and seg.stat().st_size > 8192:
                reused_segs += 1
                if has_ov:
                    overlays_applied += 1
                if allow_snap and bpm_tmp.is_file():
                    bpm_snapped += 1
                if has_kf:
                    keyframes_applied += 1
            else:
                src_for_norm = ap
                if ts_cut > 0.01 or te_cut > 0.01:
                    cut_tmp = cache_dir / f"cut_{idx:02d}_{sig}.mp4"
                    cut_p, _, did = vid.trim_clip_bounds(
                        ff, ap, cut_tmp, trim_start=ts_cut, trim_end=te_cut, ffprobe=fp, crf=16, preset="fast", threads=4,
                    )
                    if did:
                        src_for_norm = cut_p
                if allow_snap:
                    cur_d = float(vid.probe_duration(src_for_norm, ff, fp) or 0.0)
                    snap_d = vid.snap_duration_to_bpm(cur_d, ep_bpm, max_sec=cur_d, trim_only=True)
                    if has_dialogue and snap_d < cur_d - 0.08:
                        # 用已裁首尾的实际音轨判断余量。无可用波形时保留完整对白镜。
                        _, voice_end, _ = audio_sync.detect_speech_window(ff, src_for_norm, cur_d, fallback_tail=0.0)
                        if snap_d < voice_end:
                            snap_d = cur_d
                    if cur_d > 0.5 and snap_d < cur_d - 0.08:
                        bpm_p, _, did_bpm = vid.trim_clip_bounds(
                            ff, src_for_norm, bpm_tmp, trim_start=0.0, trim_end=max(0.0, cur_d - snap_d),
                            ffprobe=fp, crf=16, preset="fast", threads=4,
                        )
                        if did_bpm:
                            src_for_norm = bpm_p
                            bpm_snapped += 1
                if has_ov and ov_abs is not None:
                    norm_tmp = cache_dir / f"norm_{idx:02d}_{sig}.mp4"
                    vid.normalize_clip(ff, src_for_norm, norm_tmp, w_out, h_out, target_fps, crf=16, preset="fast", threads=4)
                    _, did_ov = vid.apply_product_overlay(
                        ff, norm_tmp, ov_abs, seg, position=ov_pos, ffprobe=fp, crf=16, preset="fast", threads=4,
                    )
                    if did_ov:
                        overlays_applied += 1
                    else:
                        shutil.copy2(norm_tmp, seg)
                    norm_tmp.unlink(missing_ok=True)
                else:
                    vid.normalize_clip(ff, src_for_norm, seg, w_out, h_out, target_fps, crf=16, preset="fast", threads=4)
                if has_kf:
                    kf_tmp = cache_dir / f"kf_{idx:02d}_{sig}.mp4"
                    try:
                        edited = kf_mod.apply_keyframes(ff, fp, seg, kf_tmp, shot_kfs)
                        if edited != seg:
                            edited.replace(seg)
                            keyframes_applied += 1
                    except Exception:
                        # 不能将失败前的未应用曲线片段误作缓存命中。
                        seg.unlink(missing_ok=True)
                        raise
                encoded_segs += 1
            norm_entries.append((s, seg, sig, rp))

        # 阶段二：同场景跨镜色彩锚点对齐 + 词句级字幕波形对齐
        segments: list[str] = []
        durations: list[float] = []
        subs: list[tuple[float, float, str]] = []
        overlays: list[tuple[float, float, str]] = []
        cur_t = 0.0
        scene_anchors: dict[str, tuple[Path, str]] = {}
        has_any_scene_id = any(str(s_it.get("scene_id") or "").strip() for s_it, *_ in norm_entries)

        for idx, (s, seg, sig, rp) in enumerate(norm_entries, 1):
            final_seg = seg
            if use_color_match:
                raw_sc = str(s.get("scene_id") or "").strip()
                sc_key = raw_sc if has_any_scene_id else "_default"
                if sc_key:
                    if sc_key not in scene_anchors:
                        scene_anchors[sc_key] = (seg, sig)
                    else:
                        anchor_p, anchor_sig = scene_anchors[sc_key]
                        cm_seg = cache_dir / f"cm_{idx:02d}_{anchor_sig[:8]}_{sig[:8]}.mp4"
                        cm_skip = cache_dir / f"cm_{idx:02d}_{anchor_sig[:8]}_{sig[:8]}.skip"
                        if cm_seg.is_file() and cm_seg.stat().st_size > 8192:
                            final_seg = cm_seg
                            color_matched_segments += 1
                        elif not cm_skip.is_file():
                            matched_p, did_cm = vid.match_scene_color_anchor(
                                ff, anchor_p, seg, cm_seg, ffprobe=fp, strength=0.45, crf=16, preset="fast", threads=4,
                            )
                            if did_cm and matched_p.is_file():
                                final_seg = matched_p
                                color_matched_segments += 1
                            else:
                                cm_skip.write_text("ok", encoding="utf-8")

            dur = float(vid.probe_duration(final_seg, ff, fp) or 4.0)
            raw_sub = (s.get("subtitle") or s.get("dialogue") or "").strip()
            if raw_sub:
                from filmkit.serve import engines
                _, clean_txt = engines._split_dialogue_speaker(raw_sub)
                txt = (clean_txt or raw_sub).strip()
                if txt:
                    cached_asr = asr_cache.get(f"{s['id']}:{rp}")
                    if not isinstance(cached_asr, dict):
                        cached_asr = None
                    try:
                        aligned = audio_sync.align_clauses_to_audio(
                            ff, final_seg, dur, expected_line=txt, asr_result=cached_asr, offset=cur_t,
                        )
                    except Exception:
                        aligned = []
                    if aligned:
                        subs.extend(aligned)
                        clause_aligned_subs += len(aligned)
                    else:
                        subs.append((round(cur_t + 0.12, 3), round(cur_t + max(0.5, dur - 0.15), 3), txt))
            if (s.get("overlay_text") or "").strip():
                overlays.append((round(cur_t + 0.2, 3), round(cur_t + max(0.6, dur - 0.2), 3), str(s["overlay_text"]).strip()))
            if (s.get("dialogue") or "").strip() or s.get("dialogue_lines"):
                # 检查实际裁切后的片段，包括有音轨但整轨数字静音的情况。
                volume = vid.probe_mean_volume_db(ff, final_seg)
                if volume is None or volume <= -90.0:
                    raise HTTPException(status_code=409, detail=f"第 {idx} 镜有对白但缺少有效原声。请换用有声素材或配音后完整渲染，原成片已保留。")
            segments.append(final_seg.name)
            durations.append(dur)
            cur_t += dur

        # 按照常规合成同样的时序判断与实际语音尾点裁画面，保留原始音轨。
        audio_segments = list(segments)
        audio_durations = list(durations)
        lcut_applied = 0
        if st.get("true_lcut_enabled", True) and len(segments) >= 2:
            lcut_applied = len(direction.cut_to_reactions(
                ff, fp, cache_dir, direction.timeline_shots(shots, len(segments)), segments, durations,
                direction.relative_subtitles(subs, durations), target_fps, 16, cache=True, preset="fast", threads=4,
            ))

        end_card_text = "" if (is_clean_film or is_viral_skit) else (ep.get("end_card") or "").strip()
        end_card_dur = 2.4
        end_card_start: float | None = None
        if end_card_text:
            ec_sig = hashlib.sha256(f"{w_out}x{h_out}:{target_fps}fps:{end_card_text}".encode("utf-8")).hexdigest()[:12]
            ec_name = f"_endcard_{ec_sig}.mp4"
            if not (cache_dir / ec_name).is_file():
                vid.make_end_card(
                    ff, cache_dir, ec_name,
                    width=w_out, height=h_out, fps=target_fps, duration=end_card_dur,
                    text=end_card_text, crf=16, preset="fast", threads=4,
                )
            end_card_start = sum(durations)
            segments.append(ec_name)
            durations.append(end_card_dur)
            audio_segments.append(ec_name)
            audio_durations.append(end_card_dur)

        total = sum(durations)
        shot_transitions = [str(s.get("transition") or "").strip().lower() or None for s in shots]
        if end_card_start is not None:
            shot_transitions.append("cut")
        has_custom_tr = any(shot_transitions)
        default_tr = str(ep.get("transition") or "cut").strip().lower()
        tr_dur = max(0.1, min(1.5, float(ep.get("transition_duration") or 0.30)))
        use_xfade = (
            len(segments) >= 2
            and (
                default_tr in vid.XFADE_TRANSITIONS
                or any((t or "") in vid.XFADE_TRANSITIONS for t in shot_transitions)
            )
        )
        cat_sig = hashlib.sha256(",".join(segments).encode("utf-8")).hexdigest()[:16]
        transition_filter = None
        transition_mode = default_tr
        raw_vid_durations = list(durations)
        xfade_overlaps = [0.0] * len(durations)
        if use_xfade:
            tr_sig = hashlib.sha256(f"timeline2:{default_tr}:{tr_dur:.3f}:{shot_transitions}".encode("utf-8")).hexdigest()[:10]
            cat_name = f"_cat_xf_{cat_sig}_{tr_sig}.mp4"
            meta_p = cache_dir / f"_cat_xf_{cat_sig}_{tr_sig}.json"
            if (cache_dir / cat_name).is_file() and meta_p.is_file():
                xf_meta = json.loads(meta_p.read_text(encoding="utf-8"))
                adjusted_durs = [float(x) for x in xf_meta["durations"]]
                xfade_overlaps = [float(x) for x in xf_meta["overlaps"]]
            else:
                _, adjusted_durs, xfade_overlaps = vid.concat_video_xfade(
                    ff, cache_dir, segments, durations, cat_name,
                    shot_transitions=shot_transitions if has_custom_tr else None,
                    default_transition=default_tr,
                    xfade_dur=tr_dur, crf=16, preset="fast", threads=4,
                )
                meta_p.write_text(json.dumps({"durations": adjusted_durs, "overlaps": xfade_overlaps}), encoding="utf-8")
            durations = adjusted_durs
            total = sum(durations)
            transition_mode = f"xfade:{default_tr}"
        else:
            cat_name = f"_cat_{cat_sig}.mp4"
            if not (cache_dir / cat_name).is_file():
                vid.concat_video(ff, cache_dir, segments, cat_name)
        transition_filter = vid.build_transition_filter(
            durations, default_tr, tr_dur,
            shot_transitions=shot_transitions if has_custom_tr else None,
        )

        subs, _ = direction.retime_cues(subs, audio_durations, durations)
        overlays, _ = direction.retime_cues(overlays, audio_durations, durations)

        is_mv_no_speech = proj_preset == "music_video_rhythm" and not spoken
        rt_tone = str(st.get("room_tone") or "none").strip()
        will_build_rt = (not is_mv_no_speech) and bool(rt_tone) and rt_tone.lower() not in ("none", "off", "false", "0")

        shot_audio_bridges = [str(s.get("audio_bridge") or "") for s in shots] + ([""] if end_card_start is not None else [])
        lip_flags = [bool(s.get("lip_sync", True)) for s in shots] + ([True] if end_card_start is not None else [])
        native_audio = vid.concat_audio(
            ff, cache_dir, segments, raw_vid_durations, f"_aud_{cat_sig}.wav", fp,
            room_tone=False, jcut_sec=float(st.get("audio_jcut_sec", 0.0) or 0.0),
            lcut_sec=float(st.get("audio_lcut_sec", 0.0) or 0.0),
            shot_audio_bridges=shot_audio_bridges,
            lip_sync_flags=lip_flags,
            audio_segments=audio_segments,
            audio_durations=audio_durations,
            cut_overlaps=xfade_overlaps,
            normalize_shots=bool(st.get("shot_loudness_match", True)),
            shot_gains=[s.get("audio_gain") for s in shots],
        )

        # 点状 SFX 音效排轨（对齐完整渲染管线）
        sfx_track = None
        sfx_items: list[tuple[float, Path, float]] = []
        sfx_dir = (srv.root / "assets" / "_sfx").resolve()
        sfx_clock = 0.0
        for s_item, d_item in zip(shots, durations):
            raw_sfx = str(s_item.get("sfx") or "").strip()
            if raw_sfx:
                for nm in [x.strip() for x in raw_sfx.split(",") if x.strip()]:
                    p_sfx = sfx_mod.ensure_sfx(ff, nm, sfx_dir)
                    if p_sfx:
                        sfx_items.append((sfx_clock, p_sfx, 0.85))
            sfx_clock += float(d_item)
        if end_card_start is not None:
            p_slam = sfx_mod.ensure_sfx(ff, "end_slam", sfx_dir)
            if p_slam:
                sfx_items.append((max(0.0, total - end_card_dur), p_slam, 0.92))
        if sfx_items:
            sfx_track = vid.make_sfx_track(ff, cache_dir, sfx_items, f"_sfx_{cat_sig}.m4a", total=total)

        top_badge = (ep.get("title_banner") or "").strip() if is_viral_skit else ""
        outro_badge_text = (ep.get("end_card") or "").strip() if is_viral_skit else ""
        outro_badge = (
            (max(0.0, total - 2.3), max(0.4, total - 0.1), outro_badge_text)
            if (is_viral_skit and outro_badge_text and total >= 3.0)
            else None
        )
        use_karaoke = True if is_viral_skit else (False if is_clean_film else bool(st.get("subtitle_karaoke", False)))
        # 全片只保留单一对白字幕，不再默认叠加剧情解说贴片（overlays）或片头标题横幅
        show_extra_overlays = bool(ep.get("show_overlays", False))
        title_banner = (ep.get("title_banner") or "").strip() or None if (not is_clean_film and not is_viral_skit) else None

        sub_preset = (ep.get("subtitle_preset") or st.get("default_subtitle_preset") or "cinema_sub").strip()
        ass_name = f"{slug}_fast_{int(time.time())}.ass"
        ass_path = cache_dir / ass_name
        vid.write_ass(
            ass_path, subs, width=w_out, height=h_out, preset=sub_preset,
            title_banner=title_banner, split_sentences=False,
            strip_speaker=True, karaoke=use_karaoke,
            overlays=overlays if (show_extra_overlays and not is_clean_film and not is_viral_skit) else [],
            top_badge=top_badge or None,
            outro_badge=outro_badge,
        )

        bgm_rel = ep.get("bgm_path") or proj.get("bgm_path") or ""
        bgm_abs = (srv.root / bgm_rel.lstrip("/")).resolve() if bgm_rel else None
        bgm_str = str(bgm_abs) if (bgm_abs and bgm_abs.is_file()) else None
        bgm_vol = float(ep.get("bgm_volume") if ep.get("bgm_volume") is not None else 0.24)
        if is_mv_no_speech:
            bgm_vol = max(bgm_vol, 0.78)
        eff_duck_bgm = False if is_mv_no_speech else bool(ep.get("duck_bgm", True))
        bgm_flt = (
            vid.build_emotion_bgm_filter(durations[: len(shots)], [s.get("emotion") or "" for s in shots], auto_arc=True)
            if (bool(st.get("bgm_emotion_curve", False)) and not is_mv_no_speech)
            else None
        )

        rt_str = None
        if will_build_rt:
            resolved_rt = sfx_mod.infer_room_tone_for_episode(shots, preset=proj_preset, explicit_tone=rt_tone) or "warm_indoor"
            rt_p = cache_dir / f"_rt_{resolved_rt}.m4a"
            sfx_mod.build_continuous_room_tone(ff, rt_p, tone=resolved_rt, total_sec=total + 2.0)
            if rt_p.is_file():
                rt_str = str(rt_p)

        from filmkit.serve import engines as _eng
        eff_mastering = str(st.get("film_mastering") or "none").strip()
        if eff_mastering == "auto":
            eff_mastering = str((_eng.PROJECT_PRESETS.get(proj_preset) or {}).get("default_mastering") or "none")

        out_name = f"{slug}_final.mp4"
        shot_emotions = [str(s.get("emotion") or "") for s in shots]
        if is_viral_skit:
            fast_vfade, fast_afade = 0.0, 0.8
        else:
            fast_vfade, fast_afade, _ = vid.resolve_ending_fade(
                str(ep.get("ending_style") or "auto"),
                shot_emotions,
                default_video_fade=0.5,
                default_audio_fade=1.0,
            )
        out_mp4 = vid.finalize(
            ff, cache_dir, cat_name, out_name,
            subtitle_filter=vid.build_ass_filter(ass_name),
            transition_filter=transition_filter,
            native_audio=native_audio,
            sfx_audio=sfx_track,
            bgm=bgm_str, bgm_volume=bgm_vol, native_volume=(0.35 if is_mv_no_speech and bgm_str else 1.0),
            duck_bgm=eff_duck_bgm,
            bgm_emotion_filter=bgm_flt if (bgm_str and not is_mv_no_speech) else None,
            bgm_vocal_pocket=(False if is_mv_no_speech else bool(st.get("bgm_vocal_pocket", True))),
            room_tone_audio=rt_str, room_tone_volume=0.04,
            fade_out=fast_afade, video_fade_out=fast_vfade, total=total,
            crf=16, preset="fast", threads=4, loudnorm=True, target_lufs=-15.0,
            film_finish=False, film_mastering=eff_mastering,
            output_fps=target_fps, strip_metadata=True,
            ai_label=vid.resolve_ai_label_config(st.get("ai_label", True), text=st.get("ai_label_text")),
        )
        ok, errs, warns = verify_film(
            out_mp4, ff, fp, require_ai_label=bool(vid.resolve_ai_label_config(st.get("ai_label", True))["enabled"]) or None,
        )
        if not ok:
            raise HTTPException(status_code=500, detail=f"快封成片自检失败: {errs}")

        final_dst = film_dir / out_name
        if (spoken or (final_dst.is_file() and vid.has_audio(final_dst, ff, fp))) and not vid.has_audio(out_mp4, ff, fp):
            raise HTTPException(status_code=409, detail="快封结果缺少音轨，已保留原片。请使用完整渲染。")
        publish_verified(out_mp4, final_dst)
        try:
            studio.update_episode(eid, title=ep["title"])
        except Exception:
            pass
        # 清理本次瞬态快封字幕、旧流缓存与过量历史中间拼接缓存，防止 PVC 长期膨胀或旧流残留
        try:
            (film_dir / "_cdn_manifest.json").unlink(missing_ok=True)
            shutil.rmtree(film_dir / "_hls", ignore_errors=True)
            shutil.rmtree(film_dir / ".stream", ignore_errors=True)
            ass_path.unlink(missing_ok=True)
            for pat in ("_cat_*.mp4", "_aud_*.wav", "_aud_*.m4a", "_sfx_*.m4a", f"{slug}_fast_*.ass"):
                stale = sorted(cache_dir.glob(pat), key=lambda p: p.stat().st_mtime, reverse=True)
                for old_f in stale[3:]:
                    old_f.unlink(missing_ok=True)
        except OSError:
            pass
        cdn_synced = False
        if bool(st.get("cdn_auto_upload", False)):
            try:
                from filmkit.serve import media_cdn
                if media_cdn.S3Config.from_settings(st) is not None:
                    media_cdn.sync_episode_to_cdn(srv.root, proj, ep, final_dst, st, ffmpeg=ff)
                    cdn_synced = True
            except Exception:
                cdn_synced = False
        elapsed = round(time.time() - t0, 2)
        return {
            "ok": True,
            "path": f"films/{slug}/{out_name}",
            "video_url": f"/api/studio/episodes/{eid}/video?t={int(time.time())}",
            "hls_url": f"/api/studio/episodes/{eid}/hls/master.m3u8",
            "cdn_synced": cdn_synced,
            "duration_sec": round(total, 2),
            "resolution": f"{w_out}x{h_out}",
            "reused_segments": reused_segs,
            "encoded_segments": encoded_segs,
            "clause_aligned_subs": clause_aligned_subs,
            "color_matched_segments": color_matched_segments,
            "overlays_applied": overlays_applied,
            "bpm_snapped": bpm_snapped,
            "keyframes_applied": keyframes_applied,
            "sfx_applied": len(sfx_items),
            "film_mastering": eff_mastering,
            "transition": transition_mode,
            "karaoke_subs": use_karaoke,
            "lcut_applied": lcut_applied,
            "end_card_added": end_card_start is not None,
            "top_badge": top_badge,
            "elapsed_sec": elapsed,
            "warnings": warns,
        }

    @router.get("/storage/health")
    def get_storage_health(request: Request, retention_days: int = 7):
        """查看演播台磁盘容量水位、各目录占用与可安全回收临时缓存体积（仅管理员可查宿主机路径与存储详情）。"""
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "") != "admin":
            raise HTTPException(status_code=403, detail="仅管理员可查看服务器存储健康详情")
        return storage_gc.inspect_storage(srv.root, studio, retention_days=retention_days)

    @router.post("/storage/cleanup")
    def run_storage_cleanup(request: Request, body: StorageCleanupReq):
        """安全清理临时工作目录与过期预览缓存（仅管理员可执行，默认 dry_run=True 预览，绝不触碰 filmkit-backups/、数据库与成片）。"""
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "") != "admin":
            raise HTTPException(status_code=403, detail="仅管理员可执行服务器存储清理")
        return storage_gc.cleanup_storage(
            srv.root, studio, retention_days=int(body.retention_days), dry_run=bool(body.dry_run),
        )

    @router.post("/storage/backup")
    def run_storage_backup(request: Request, keep_latest: int = 7):
        """对 studio.db 与 queue.db 执行在线一致性热备（SQLite Online Backup + quick_check + 自动保留最近 N 份）。"""
        user = getattr(request.state, "user", None)
        if not isinstance(user, dict) or str(user.get("role") or "") != "admin":
            raise HTTPException(status_code=403, detail="仅管理员可执行数据库在线热备")
        keep = max(1, min(30, int(keep_latest)))
        ts = time.strftime("%Y%m%d_%H%M%S")
        bak_dir = srv.root / ".filmkit_serve" / "backups"
        bak_dir.mkdir(parents=True, exist_ok=True)
        studio_dst = bak_dir / f"studio_{ts}.db"
        if getattr(studio, "is_postgres", False):
            from filmkit.serve.db_backend import export_pg_snapshot_to_sqlite
            studio_bak = export_pg_snapshot_to_sqlite(studio._conn, studio_dst, lock=studio._lock)
        else:
            from filmkit.serve.security import sqlite_online_backup
            studio_bak = sqlite_online_backup(
                studio._conn,
                studio_dst,
                lock=studio._lock,
                keep_latest=keep,
                prune_prefix="studio_",
            )
        queue_bak = None
        if hasattr(srv, "store") and srv.store is not None and hasattr(srv.store, "_conn"):
            queue_dst = bak_dir / f"queue_{ts}.db"
            if getattr(srv.store, "is_postgres", False):
                from filmkit.serve.db_backend import export_pg_snapshot_to_sqlite
                queue_bak = export_pg_snapshot_to_sqlite(
                    srv.store._conn, queue_dst, lock=getattr(srv.store, "_lock", None),
                )
            else:
                from filmkit.serve.security import sqlite_online_backup
                queue_bak = sqlite_online_backup(
                    srv.store._conn,
                    queue_dst,
                    lock=getattr(srv.store, "_lock", None),
                    keep_latest=keep,
                    prune_prefix="queue_",
                )
        return {"ok": True, "timestamp": ts, "studio": studio_bak, "queue": queue_bak}

    @router.get("/storage/status")
    def get_storage_status():
        """返回媒体存储后端模式（本地卷 / S3 镜像热缓存）、磁盘水位、独立 PG 备份数及集群选主状态。"""
        from filmkit.serve.db_backend import resolve_database_config
        from filmkit.serve.storage_backend import MediaStorageBackend

        st_cfg = studio.get_settings()
        backend = MediaStorageBackend.from_settings(srv.root, st_cfg)
        coord = getattr(srv, "coordinator", None)
        return {
            "media_storage": backend.describe(),
            "database": resolve_database_config(srv.root / ".filmkit_serve" / "studio.db"),
            "cluster": coord.status() if coord is not None else {"mode": "local_single", "leader_roles": []},
        }
