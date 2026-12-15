"""剧集级可视化质检面板后端：逐镜接触表拼接 + 分辨率/时长/超分/锁脸/ASR 体检报告。"""
from __future__ import annotations

import json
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


def inspect_episode_qc(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    settings: dict[str, Any],
    *,
    run_asr: bool = False,
    rebuild_sheet: bool = False,
    asr_caller: Any = None,
) -> dict[str, Any]:
    """返回整集质检概览：接触表 URL + 逐镜分辨率/时长/超分/锁脸/VLM/ASR 体检状态。"""
    from filmkit import video as vid
    from filmkit.pipeline import audio_sync

    slug = f"{proj['slug']}_{ep['slug']}"
    cache_file = (root / "assets" / slug / "qc_asr_cache.json").resolve()
    asr_cache: dict[str, Any] = {}
    if cache_file.is_file():
        try:
            asr_cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            asr_cache = {}

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)

    shot_items: list[dict[str, Any]] = []
    ready_clips = 0
    upscaled_cnt = 0
    facelocked_cnt = 0
    asr_checked = 0
    asr_passed = 0
    cache_dirty = False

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
        if is_up:
            upscaled_cnt += 1
        if is_fl:
            facelocked_cnt += 1

        dial = str(s.get("dialogue") or "").strip()
        cache_key = f"{s['id']}:{rel_p}"
        asr_info = asr_cache.get(cache_key)
        if run_asr and is_vid and abs_p and dial:
            asr_info = audio_sync.evaluate_shot_audio(
                abs_p, dial, settings=settings, ffmpeg=ffmpeg, asr_caller=asr_caller,
            )
            if not asr_info.get("skipped"):
                asr_cache[cache_key] = asr_info
                cache_dirty = True
        if isinstance(asr_info, dict) and not asr_info.get("skipped"):
            asr_checked += 1
            if asr_info.get("passed"):
                asr_passed += 1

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
            "dialogue": dial,
            "asr": asr_info if isinstance(asr_info, dict) else None,
        })

    if cache_dirty:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(asr_cache, ensure_ascii=False, indent=2), encoding="utf-8")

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
            "asr_checked": asr_checked,
            "asr_passed": asr_passed,
        },
        "shots": shot_items,
    }
