"""剧集级可视化质检面板后端：逐镜接触表拼接 + 分辨率/时长/超分/锁脸/ASR 体检报告。"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any


def _is_video_path(p: Path) -> bool:
    return p.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")


def build_episode_contact_sheet(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    force: bool = False,
) -> str:
    """为整集所有已产出分镜拼出 3 帧/镜的网格接触表，返回相对于 root 的路径（失败返回空串）。"""
    from filmkit import video as vid

    slug = f"{proj['slug']}_{ep['slug']}"
    rel = f"assets/{slug}/qc_contact_sheet.jpg"
    out_jpg = (root / rel).resolve()
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    sources: list[tuple[int, Path]] = []
    latest_mtime = 0.0
    for s in shots:
        active = s.get("active_candidate")
        if not active or not active.get("path"):
            continue
        p = (root / active["path"].lstrip("/")).resolve()
        if p.is_file():
            sources.append((int(s["sort_order"]), p))
            latest_mtime = max(latest_mtime, p.stat().st_mtime)

    if not sources:
        return ""
    if not force and out_jpg.is_file() and out_jpg.stat().st_size > 2048 and out_jpg.stat().st_mtime >= latest_mtime:
        return rel

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    cell_w, cell_h = (220, 390) if (ep.get("aspect") or "vertical") == "vertical" else (320, 180)

    with tempfile.TemporaryDirectory(prefix="filmkit_qc_sheet_") as td_s:
        td = Path(td_s)
        row_strips: list[Path] = []
        for order, src in sources:
            frames: list[Path] = []
            if _is_video_path(src):
                dur = max(0.6, float(vid.probe_duration(src, ffmpeg, ffprobe) or 3.0))
                for k, ratio in enumerate((0.12, 0.50, 0.86)):
                    f_out = td / f"s{order:02d}_{k}.jpg"
                    ts = max(0.05, min(dur - 0.08, dur * ratio))
                    r = subprocess.run(
                        [
                            ffmpeg, "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(src),
                            "-vf", f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
                                   f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:black",
                            "-frames:v", "1", "-q:v", "4", str(f_out),
                        ],
                        capture_output=True,
                    )
                    if r.returncode == 0 and f_out.is_file():
                        frames.append(f_out)
            else:
                f_out = td / f"s{order:02d}_0.jpg"
                r = subprocess.run(
                    [
                        ffmpeg, "-y", "-v", "error", "-i", str(src),
                        "-vf", f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,"
                               f"pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2:black",
                        "-frames:v", "1", "-q:v", "4", str(f_out),
                    ],
                    capture_output=True,
                )
                if r.returncode == 0 and f_out.is_file():
                    frames = [f_out, f_out, f_out]

            if not frames:
                continue
            while len(frames) < 3:
                frames.append(frames[-1])
            strip = td / f"row_{order:02d}.jpg"
            cmd = [ffmpeg, "-y", "-v", "error"]
            for fr in frames[:3]:
                cmd += ["-i", str(fr)]
            cmd += ["-filter_complex", "hstack=inputs=3", "-q:v", "4", str(strip)]
            r = subprocess.run(cmd, capture_output=True)
            if r.returncode == 0 and strip.is_file():
                row_strips.append(strip)

        if not row_strips:
            return ""
        if len(row_strips) == 1:
            out_jpg.write_bytes(row_strips[0].read_bytes())
            return rel

        # 每列最多 5 镜，超过 5 镜按 2 列并排更适合屏幕和移动端一屏浏览
        cols = 2 if len(row_strips) >= 6 else 1
        rows_per_col = (len(row_strips) + cols - 1) // cols
        col_imgs: list[Path] = []
        for ci in range(cols):
            chunk = row_strips[ci * rows_per_col : (ci + 1) * rows_per_col]
            if not chunk:
                continue
            if len(chunk) == 1:
                col_imgs.append(chunk[0])
                continue
            c_out = td / f"col_{ci}.jpg"
            cmd = [ffmpeg, "-y", "-v", "error"]
            for st_p in chunk:
                cmd += ["-i", str(st_p)]
            cmd += ["-filter_complex", f"vstack=inputs={len(chunk)}", "-q:v", "4", str(c_out)]
            if subprocess.run(cmd, capture_output=True).returncode == 0 and c_out.is_file():
                col_imgs.append(c_out)

        if len(col_imgs) == 1:
            out_jpg.write_bytes(col_imgs[0].read_bytes())
        elif len(col_imgs) >= 2:
            cmd = [ffmpeg, "-y", "-v", "error"]
            for c_p in col_imgs:
                cmd += ["-i", str(c_p)]
            cmd += ["-filter_complex", f"hstack=inputs={len(col_imgs)}", "-q:v", "3", str(out_jpg)]
            subprocess.run(cmd, capture_output=True)
    return rel if out_jpg.is_file() and out_jpg.stat().st_size > 2048 else ""


def build_shot_motion_strip(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    shot: dict[str, Any],
    *,
    force: bool = False,
) -> str:
    """为单个动态分镜拼出 5 时刻横向动态表情连拍条（10%/30%/50%/72%/90%），便于肉眼一眼查表情是否僵硬呆滞。"""
    from filmkit import video as vid

    active = shot.get("active_candidate") or {}
    rel_p = str(active.get("path") or "")
    if not rel_p:
        return ""
    src = (root / rel_p.lstrip("/")).resolve()
    if not src.is_file() or not _is_video_path(src):
        return ""
    slug = f"{proj['slug']}_{ep['slug']}"
    out_rel = f"assets/{slug}/motion_strip_{shot['id']}.jpg"
    out_jpg = (root / out_rel).resolve()
    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    if not force and out_jpg.is_file() and out_jpg.stat().st_size > 2048 and out_jpg.stat().st_mtime >= src.stat().st_mtime:
        return out_rel

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    dur = max(0.8, float(vid.probe_duration(src, ffmpeg, ffprobe) or 4.0))
    cell_w, cell_h = (220, 300) if (ep.get("aspect") or "vertical") == "vertical" else (300, 180)
    with tempfile.TemporaryDirectory(prefix="filmkit_mstrip_") as td_s:
        td = Path(td_s)
        frames: list[Path] = []
        for k, ratio in enumerate((0.10, 0.30, 0.50, 0.72, 0.90)):
            ts = max(0.05, min(dur - 0.08, dur * ratio))
            im = td / f"m_{k}.jpg"
            r = subprocess.run(
                [
                    ffmpeg, "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(src),
                    "-vf", f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=increase,crop={cell_w}:{cell_h}",
                    "-frames:v", "1", "-q:v", "3", str(im),
                ],
                capture_output=True,
            )
            if r.returncode == 0 and im.is_file():
                frames.append(im)
        if not frames:
            return ""
        while len(frames) < 5:
            frames.append(frames[-1])
        cmd = [ffmpeg, "-y", "-v", "error"]
        for fr in frames[:5]:
            cmd += ["-i", str(fr)]
        cmd += ["-filter_complex", "hstack=inputs=5", "-q:v", "3", str(out_jpg)]
        subprocess.run(cmd, capture_output=True)
    return out_rel if out_jpg.is_file() and out_jpg.stat().st_size > 2048 else ""


def inspect_episode_qc(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    settings: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    run_asr: bool = False,
    run_face: bool = False,
    run_voice: bool = False,
    rebuild_sheet: bool = False,
    asr_caller: Any = None,
) -> dict[str, Any]:
    """返回整集质检概览：接触表 URL + 逐镜分辨率/时长/超分/锁脸/VLM/ASR/多角色 ArcFace 相似度/跨镜声纹一致性。"""
    from filmkit import video as vid
    from filmkit.pipeline import audio_sync, vlm_qc
    from filmkit.serve import engines
    from filmkit.serve.studio_store import is_qc_failed_source

    slug = f"{proj['slug']}_{ep['slug']}"
    cache_file = (root / "assets" / slug / "qc_asr_cache.json").resolve()
    asr_cache: dict[str, Any] = {}
    if cache_file.is_file():
        try:
            asr_cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            asr_cache = {}
    extra_cache_file = (root / "assets" / slug / "qc_biometric_cache.json").resolve()
    bio_cache: dict[str, Any] = {}
    if extra_cache_file.is_file():
        try:
            bio_cache = json.loads(extra_cache_file.read_text(encoding="utf-8"))
        except Exception:
            bio_cache = {}

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    chars_by_name = {str(c.get("name") or "").strip(): c for c in (characters or []) if c.get("name")}
    # 角色声纹基准：优先用角色资产里的 voice_ref_path，否则自动用该角色在本集第一镜有声动态片作为基准
    from filmkit.pipeline.voice_source import studio_voice
    from filmkit.pipeline.render_cache import read_record
    speaker_anchors: dict[str, Path] = {}
    anchor_origins: dict[str, str] = {}
    for nm, c in chars_by_name.items():
        vp = studio_voice(root, c)
        if vp and vp.is_file():
            speaker_anchors[nm] = vp
            anchor_origins[nm] = read_record(vp.with_suffix(".anchor.json")).get("shot", "")

    shot_items: list[dict[str, Any]] = []
    ready_clips = 0
    upscaled_cnt = 0
    facelocked_cnt = 0
    qc_failed_cnt = 0
    asr_checked = 0
    asr_passed = 0
    voice_checked = 0
    voice_passed = 0
    cache_dirty = False
    bio_dirty = False

    for s in shots:
        active = s.get("active_candidate") or {}
        rel_p = str(active.get("path") or "")
        src_tag = str(active.get("source") or "")
        abs_p = (root / rel_p.lstrip("/")).resolve() if rel_p else None
        exists = bool(abs_p and abs_p.is_file())
        is_vid = bool(exists and abs_p and _is_video_path(abs_p))
        w, h, dur = 0, 0, 0.0
        if is_vid and abs_p:
            ready_clips += 1
            try:
                w, h = vid.probe_resolution(abs_p, ffmpeg, ffprobe)
                dur = round(float(vid.probe_duration(abs_p, ffmpeg, ffprobe) or 0.0), 2)
            except Exception:
                pass
        is_up = ("seedvr2:" in src_tag or "flashvsr:" in src_tag or (min(w, h) >= 1080 and w > 0))
        is_fl = ("+fl" in src_tag)
        qc_failed = is_qc_failed_source(src_tag)
        if is_up:
            upscaled_cnt += 1
        if is_fl:
            facelocked_cnt += 1
        if qc_failed:
            qc_failed_cnt += 1

        dial = str(s.get("dialogue") or "").strip()
        spk_name, line = engines._split_dialogue_speaker(dial, s.get("cast"))
        anchor = speaker_anchors.get(spk_name)
        if anchor == abs_p or anchor_origins.get(spk_name) == s["id"]:
            anchor = None

        cache_key = f"{s['id']}:{rel_p}"
        asr_info = asr_cache.get(cache_key)
        if run_asr and is_vid and abs_p and dial:
            asr_info = audio_sync.evaluate_shot_audio(
                abs_p, dial, settings=settings, ffmpeg=ffmpeg, asr_caller=asr_caller,
                voice_anchor_path=anchor,
            )
            if not asr_info.get("skipped"):
                asr_cache[cache_key] = asr_info
                cache_dirty = True
        if isinstance(asr_info, dict) and not asr_info.get("skipped"):
            asr_checked += 1
            if asr_info.get("passed"):
                asr_passed += 1

        if (is_vid and abs_p and spk_name and line and spk_name not in speaker_anchors and not qc_failed
                and (not asr_info or (not asr_info.get("skipped") and vlm_qc.review_passed(asr_info)))):
            speaker_anchors[spk_name] = abs_p
        bio_entry = dict(bio_cache.get(cache_key) or {})
        # 多角色 ArcFace 相似度 + 在画率检查（按需触发，无 FaceFusion 环境时 fail-open）
        if run_face and is_vid and abs_p:
            cast_names = [str(x).strip() for x in (s.get("cast") or []) if str(x).strip()]
            if spk_name and spk_name not in cast_names:
                cast_names.insert(0, spk_name)
            ref_pairs: list[tuple[str, Path]] = []
            for nm in cast_names:
                ch = chars_by_name.get(nm)
                rp = str((ch or {}).get("reference_path") or "").strip()
                if rp:
                    ap = (root / rp.lstrip("/")).resolve()
                    if ap.is_file():
                        ref_pairs.append((nm, ap))
            if ref_pairs:
                ident = vlm_qc.score_clip_identity_multi(
                    [p for _, p in ref_pairs], abs_p, frames=5, ffmpeg=ffmpeg, ffprobe=ffprobe, settings=settings,
                )
                if not ident.get("skipped"):
                    bio_entry["faces"] = [
                        {
                            "name": ref_pairs[i][0],
                            "mean": pr.get("mean", 0.0),
                            "min": pr.get("min", 0.0),
                            "presence": pr.get("presence", 0.0),
                            "passed": float(pr.get("mean") or 0.0) >= 0.55 and float(pr.get("presence") or 0.0) >= 0.60,
                        }
                        for i, pr in enumerate(ident.get("per_ref") or [])
                        if i < len(ref_pairs)
                    ]
                    bio_dirty = True

        # 跨镜声纹一致性检查（零外置大模型，几十毫秒级）
        if run_voice and is_vid and abs_p and spk_name:
            anc = anchor
            bio_entry.pop("voice_timbre", None)
            if anc and anc.is_file() and anc != abs_p:
                v_min = float(settings.get("voice_qc_min_sim") or audio_sync.DEFAULT_VOICE_SIM_MIN)
                vt = audio_sync.compute_voice_timbre_similarity(ffmpeg, anc, abs_p, min_sim=v_min)
                if not vt.get("skipped"):
                    bio_entry["voice_timbre"] = vt
                    bio_dirty = True

        # 0-GPU 致密光流 + Google GNM v4 729 点口型/表情/盯镜质检（按需随深度体检触发并落盘缓存）
        if (run_face or run_voice) and is_vid and abs_p and not bio_entry.get("dynamics"):
            try:
                from filmkit.pipeline import motion_qc as _mqc

                dyn_res = _mqc.evaluate_clip_dynamics(abs_p, ffmpeg=ffmpeg, has_speech=bool(dial))
                if not dyn_res.get("skipped"):
                    bio_entry["dynamics"] = dyn_res
                    bio_dirty = True
            except Exception:
                pass

        if bio_entry:
            bio_cache[cache_key] = bio_entry
        vt_info = bio_entry.get("voice_timbre")
        if isinstance(vt_info, dict) and not vt_info.get("skipped"):
            voice_checked += 1
            if vt_info.get("passed"):
                voice_passed += 1
        dyn_info = bio_entry.get("dynamics") if isinstance(bio_entry.get("dynamics"), dict) else None
        gnm_info = (dyn_info.get("gnm_face") if isinstance(dyn_info, dict) else None)
        if not isinstance(gnm_info, dict):
            gnm_info = None

        shot_items.append({
            "shot_id": s["id"],
            "sort_order": s["sort_order"],
            "has_media": exists,
            "is_video": is_vid,
            "width": w,
            "height": h,
            "duration": dur,
            "source": src_tag,
            "upscaled": is_up,
            "face_locked": is_fl,
            "qc_failed": qc_failed,
            "trim_start": float(s.get("trim_start") or 0.0),
            "trim_end": float(s.get("trim_end") or 0.0),
            "candidate_count": len(s.get("candidates") or []),
            "dialogue": dial,
            "asr": asr_info if isinstance(asr_info, dict) else None,
            "faces": bio_entry.get("faces") or [],
            "voice_timbre": vt_info if isinstance(vt_info, dict) else None,
            "dynamics": dyn_info,
            "gnm_face": gnm_info,
            "motion_strip_url": f"/api/studio/shots/{s['id']}/motion-strip" if is_vid else "",
        })

    def _atomic_write_json(path: Path, payload: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    if cache_dirty:
        _atomic_write_json(cache_file, asr_cache)
    if bio_dirty:
        _atomic_write_json(extra_cache_file, bio_cache)

    sheet_rel = build_episode_contact_sheet(root, proj, ep, shots, force=rebuild_sheet)
    sheet_url = f"/api/assets?path={sheet_rel}&t={int(time.time())}" if sheet_rel else ""

    return {
        "episode_id": ep["id"],
        "story_confirmed": bool(ep.get("story_confirmed")),
        "contact_sheet_path": sheet_rel,
        "contact_sheet_url": sheet_url,
        "totals": {
            "shots": len(shots),
            "ready_clips": ready_clips,
            "upscaled": upscaled_cnt,
            "face_locked": facelocked_cnt,
            "qc_failed": qc_failed_cnt,
            "asr_checked": asr_checked,
            "asr_passed": asr_passed,
            "voice_checked": voice_checked,
            "voice_passed": voice_passed,
        },
        "shots": shot_items,
    }
