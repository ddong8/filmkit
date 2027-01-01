"""v3.1 系列剧全流程自动化与合集导出路由：
1) POST /projects/{pid}/next-episode — 一键续拍下一集：自动按序递增 epNN，完整继承项目角色定妆照、声纹锚点、LoRA、连续性圣经及上一集画幅/引擎/字幕/配乐配置；
2) POST /projects/{pid}/compile — 多集合集大电影一键合成 + 9:16 竖屏（或匹配画幅）商业级封面海报自动生成（纯 FFmpeg + libass CJK 渲染，零额外依赖）；
3) GET /projects/{pid}/compilations 与 /{cid}/video、/{cid}/poster — 查询并下载/在线预览已生成的系列合集与封面海报；
4) POST /episodes/{eid}/confirm-and-upscale — 确认剧情 + 可选热卡自动补装 SeedVR2 7B FP16 权重 + 一键启动 1080P 防油超分。
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from filmkit import video as vid
from filmkit.publish.packager import resolve_episode_video
from filmkit.serve import gpu_pool
from filmkit.serve.studio_store import make_slug


class PropCreateReq(BaseModel):
    name: str
    category: str = "weapon"  # weapon | gear | vehicle | artifact
    description: str = ""
    reference_path: str = ""


class PropPatchReq(BaseModel):
    name: str | None = None
    category: str | None = None
    description: str | None = None
    reference_path: str | None = None


class SeasonPlanSaveReq(BaseModel):
    title: str = ""
    worldview: str = ""
    episodes: list[dict[str, Any]] = Field(default_factory=list)


class NextEpisodeReq(BaseModel):
    title: str = ""
    story_hint: str = ""
    inherit_bgm: bool = True


class CompileSeriesReq(BaseModel):
    episode_ids: list[str] = Field(default_factory=list)
    title: str = ""
    subtitle_badge: str = ""
    transition_sec: float = 0.25
    poster_episode_id: str = ""


class ConfirmAndUpscaleReq(BaseModel):
    force: bool = False
    auto_install_model: bool = True
    preview_version: str | None = None


def _episode_sort_key(ep: dict[str, Any]) -> tuple[int, float]:
    slug = str(ep.get("slug") or "")
    m = re.search(r"(\d+)", slug)
    num = int(m.group(1)) if m else 9999
    return (num, float(ep.get("created_at") or 0.0))


def _resolve_ep_mp4(srv: Any, proj: dict[str, Any], ep: dict[str, Any]) -> Path | None:
    slug_name = f"{proj['slug']}_{ep['slug']}"
    cand = (srv.root / "films" / slug_name / f"{slug_name}_final.mp4").resolve()
    if cand.is_file() and cand.stat().st_size > 4_096:
        return cand
    last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
    p = resolve_episode_video(srv.root, proj, ep, last_task)
    if p and Path(p).is_file() and Path(p).stat().st_size > 4_096:
        return Path(p).resolve()
    return None


def _series_dir(srv: Any, proj: dict[str, Any]) -> Path:
    d = (srv.root / "films" / f"{proj['slug']}_series").resolve()
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_compilations(series_dir: Path) -> list[dict[str, Any]]:
    meta = series_dir / "compilations.json"
    if not meta.is_file():
        return []
    try:
        data = json.loads(meta.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_compilations(series_dir: Path, items: list[dict[str, Any]]) -> None:
    meta = series_dir / "compilations.json"
    tmp = series_dir / ".compilations.json.tmp"
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(meta)


def _ass_escape(text: str) -> str:
    return str(text or "").replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def _generate_cover_poster(
    ff: str,
    fp: str,
    source_video: Path,
    out_jpg: Path,
    *,
    title: str,
    badge: str,
    aspect: str = "vertical",
) -> Path:
    """生成商业级竖屏（1080x1920）或横屏（1920x1080）系列合集封面海报（纯色暗蓝底条 + 金色细线 + libass 清晰中文字体）。"""
    w, h = (1920, 1080) if aspect == "landscape" else ((1080, 1080) if aspect == "square" else (1080, 1920))
    dur = float(vid.probe_duration(source_video, ff, fp) or 10.0)
    seek_s = max(0.5, min(dur * 0.35, max(0.5, dur - 1.0)))
    font_name = vid.default_font()

    title_clean = _ass_escape((title or "系列合集").strip()[:28])
    badge_clean = _ass_escape((badge or "完整版合集").strip()[:36])

    band_y = int(h * 0.74)
    band_h = h - band_y
    title_fs = 74 if aspect == "vertical" else 64
    badge_fs = 38 if aspect == "vertical" else 34
    margin_v_title = int(band_h * 0.44)
    margin_v_badge = int(band_h * 0.18)

    ass_text = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Title,{font_name},{title_fs},&H00F8FAFC,&H00F8FAFC,&H000B1220,&H80000000,-1,0,0,0,100,100,2,0,1,3,1,2,64,64,{margin_v_title},1\n"
        f"Style: Badge,{font_name},{badge_fs},&H0064D2FF,&H0064D2FF,&H000B1220,&H80000000,0,0,0,0,100,100,2,0,1,2,0,2,64,64,{margin_v_badge},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 0,0:00:00.00,0:00:05.00,Title,,0,0,0,,{title_clean}\n"
        f"Dialogue: 0,0:00:00.00,0:00:05.00,Badge,,0,0,0,,{badge_clean}\n"
    )

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="filmkit_poster_") as td:
        ass_path = Path(td) / "poster.ass"
        ass_path.write_text(ass_text, encoding="utf-8")
        base_vf = (
            f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"drawbox=x=0:y={band_y}:w={w}:h={band_h}:color=0x0B1220@0.88:t=fill,"
            f"drawbox=x=72:y={band_y}:w={w - 144}:h=3:color=0x38BDF8@0.92:t=fill"
        )
        if vid.has_subtitles_filter(ff):
            ass_escaped = str(ass_path).replace("\\", "/").replace(":", r"\:")
            vf = f"{base_vf},ass='{ass_escaped}'"
        else:
            vf = base_vf
        vid.run([
            ff, "-y", "-v", "error",
            "-ss", f"{seek_s:.2f}",
            "-i", str(source_video),
            "-frames:v", "1",
            "-vf", vf,
            "-q:v", "2",
            str(out_jpg),
        ])
    return out_jpg


def _compile_episodes_mp4(
    ff: str,
    fp: str,
    inputs: list[Path],
    out_mp4: Path,
    *,
    aspect: str = "vertical",
    transition_sec: float = 0.25,
    output_fps: int | None = None,
    default_fps: int = 24,
) -> float:
    """将多集 MP4 统一分辨率、帧率与 48kHz 立体声音轨，附平滑转场呼吸并无损拼接为完整合集大电影。"""
    w, h = (1920, 1080) if aspect == "landscape" else ((1080, 1080) if aspect == "square" else (1080, 1920))
    fade_s = max(0.0, min(0.6, float(transition_sec)))
    eff_fps = int(output_fps) if (output_fps is not None and int(output_fps) > 0) else 0
    if eff_fps <= 0 and inputs:
        probed_fps = vid.probe_fps(inputs[0], ff, fp)
        if probed_fps and 12.0 <= probed_fps <= 120.0:
            eff_fps = int(round(probed_fps))
    if eff_fps <= 0:
        eff_fps = max(12, int(default_fps or 24))
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_mp4.with_name(f".{out_mp4.stem}_tmp{out_mp4.suffix}")

    with tempfile.TemporaryDirectory(prefix="filmkit_compile_") as td:
        td_path = Path(td)
        norm_clips: list[Path] = []
        for idx, src in enumerate(inputs):
            dur = float(vid.probe_duration(src, ff, fp) or 0.0)
            aligned_dur = max(1, int(round(max(0.5, dur) * eff_fps))) / float(eff_fps)
            norm = td_path / f"ep_{idx:02d}.mp4"
            vf_parts = [
                f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos",
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:color=black",
                f"fps={eff_fps}",
                "format=yuv420p",
            ]
            af_parts = [
                "aresample=48000",
                "aformat=sample_fmts=fltp:channel_layouts=stereo",
                f"apad=whole_dur={aligned_dur:.4f}",
                f"atrim=0:{aligned_dur:.4f}",
                "asetpts=PTS-STARTPTS",
            ]
            if fade_s > 0 and aligned_dur > fade_s * 3:
                if idx > 0:
                    vf_parts.append(f"fade=t=in:st=0:d={fade_s:.2f}")
                    af_parts.append(f"afade=t=in:st=0:d={fade_s:.2f}")
                if idx + 1 < len(inputs):
                    st_out = max(0.0, aligned_dur - fade_s)
                    vf_parts.append(f"fade=t=out:st={st_out:.2f}:d={fade_s:.2f}")
                    af_parts.append(f"afade=t=out:st={st_out:.2f}:d={fade_s:.2f}")
            cmd = [ff, "-y", "-v", "error", "-i", str(src)]
            has_aud = vid.has_audio(src, ff, fp)
            if not has_aud:
                cmd += ["-f", "lavfi", "-t", f"{aligned_dur:.4f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
            # 单集已带 AI 生成标识就原样缩放拼接；历史单集缺标识时在这次规整转码里补上（不额外多转一次）
            ep_vf, _ep_label = vid.ai_label_vf_for_reencode(src, w, h, base_vf=",".join(vf_parts), ffmpeg=ff, ffprobe=fp)
            cmd += [
                "-vf", ep_vf or ",".join(vf_parts),
                "-af" if has_aud else "-filter_complex",
                ",".join(af_parts) if has_aud else f"[1:a]{','.join(af_parts)}[aout]",
            ]
            if not has_aud:
                cmd += ["-map", "0:v:0", "-map", "[aout]"]
            cmd += [
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
                "-r", str(eff_fps), "-fps_mode", "cfr", "-video_track_timescale", str(eff_fps * 1000),
                *vid._bt709_color_args(),
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-t", f"{aligned_dur:.4f}",
                str(norm),
            ]
            vid.run(cmd)
            norm_clips.append(norm)

        lst = td_path / "concat.txt"
        lst.write_text("\n".join(f"file '{p.as_posix()}'" for p in norm_clips) + "\n", encoding="utf-8")
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "concat", "-safe", "0",
            "-i", str(lst),
            "-c", "copy",
            "-video_track_timescale", str(eff_fps * 1000),
            "-movflags", "+faststart",
            str(tmp_out),
        ])
    tmp_out.replace(out_mp4)
    return float(vid.probe_duration(out_mp4, ff, fp) or 0.0)


def register_series_workflow_routes(
    router: APIRouter,
    srv: Any,
    studio: Any,
    batch_upscale_fn: Callable[[str, Any], dict[str, Any]] | None = None,
    read_upload: Callable | None = None,
    safe_suffix: Callable | None = None,
) -> None:
    """挂载系列剧一键续拍、多集合集导出与封面海报、剧情确认一键热卡超分路由。"""

    @router.post("/projects/{pid}/next-episode", status_code=201)
    def create_next_series_episode(pid: str, body: NextEpisodeReq | None = None):
        """一键续拍下一集：自动递增 epNN，完整继承项目角色定妆照、声纹锚点、LoRA 与上一集画幅/引擎/配乐配置。"""
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        eps = sorted(studio.list_episodes(pid), key=_episode_sort_key)
        max_num = 0
        for e in eps:
            m = re.search(r"(\d+)", str(e.get("slug") or ""))
            if m:
                max_num = max(max_num, int(m.group(1)))
        next_num = max(max_num + 1, len(eps) + 1)
        prev = eps[-1] if eps else {}

        req = body or NextEpisodeReq()
        ep_slug = f"ep{next_num:02d}"
        ep_title = (req.title or "").strip() or f"第 {next_num} 集 · 续集"

        chars = studio.list_characters(pid)
        inherited_cast = [
            {
                "id": c["id"],
                "name": c["name"],
                "portrait_path": c.get("reference_path") or "",
                "voice_anchor": c.get("voice_ref_path") or c.get("voice") or "",
                "lora_trigger": c.get("lora_trigger") or "",
                "lora_path": c.get("lora_path") or "",
            }
            for c in chars
        ]

        cast_lines = [f"- {c['name']}（沿用已有定妆照与声纹锚点）" for c in inherited_cast]
        story_parts: list[str] = []
        if prev.get("title"):
            story_parts.append(f"【承接上集】{prev['title']}")
        if cast_lines:
            story_parts.append("【继承角色与声纹库】\n" + "\n".join(cast_lines))
        from filmkit import writers_room as _wr
        ledger = studio.get_story_ledger(pid)
        ledger_txt = _wr.format_story_ledger_prompt(ledger)
        if ledger_txt:
            story_parts.append(ledger_txt)
        if (req.story_hint or "").strip():
            story_parts.append("【本集剧情大纲】\n" + req.story_hint.strip())
        story_text = "\n\n".join(story_parts)

        new_ep = studio.create_episode(
            project_id=pid,
            title=ep_title,
            slug=ep_slug,
            aspect=str(prev.get("aspect") or proj.get("aspect") or "vertical"),
            engine=str(prev.get("engine") or proj.get("default_engine") or "external"),
            story_text=story_text,
            subtitle_preset=str(prev.get("subtitle_preset") or ""),
            export_profile=str(prev.get("export_profile") or ""),
            bpm=float(prev.get("bpm") or 0.0),
        )
        patch_fields: dict[str, Any] = {}
        if prev.get("transition"):
            patch_fields["transition"] = prev["transition"]
        if prev.get("transition_duration") is not None:
            patch_fields["transition_duration"] = float(prev["transition_duration"])
        if req.inherit_bgm and prev.get("bgm_path"):
            patch_fields["bgm_path"] = prev["bgm_path"]
            patch_fields["bgm_volume"] = float(prev.get("bgm_volume") or 0.24)
            patch_fields["duck_bgm"] = bool(prev.get("duck_bgm", True))
        if patch_fields:
            new_ep = studio.update_episode(new_ep["id"], **patch_fields) or new_ep

        return {
            "episode": new_ep,
            "episode_num": next_num,
            "inherited_from": prev.get("id") or "",
            "inherited_cast": inherited_cast,
            "cast_count": len(inherited_cast),
            "voice_anchor_count": sum(1 for c in inherited_cast if c["voice_anchor"]),
            "story_ledger": ledger,
        }

    @router.get("/projects/{pid}/compilations")
    def list_project_compilations(pid: str):
        """返回项目内可合集的剧集列表（含成片就绪状态）及历史已生成的合集与海报。"""
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        eps = sorted(studio.list_episodes(pid), key=_episode_sort_key)
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        ep_items = []
        for e in eps:
            mp4 = _resolve_ep_mp4(srv, proj, e)
            ep_items.append({
                "id": e["id"],
                "slug": e["slug"],
                "title": e["title"],
                "story_confirmed": bool(e.get("story_confirmed")),
                "has_video": mp4 is not None,
                "size_mb": round(mp4.stat().st_size / (1024 * 1024), 2) if mp4 else 0.0,
                "duration": round(float(vid.probe_duration(mp4, ff, fp) or 0.0), 2) if mp4 else 0.0,
                "video_url": f"/api/studio/episodes/{e['id']}/video" if mp4 else "",
            })
        sdir = _series_dir(srv, proj)
        comps = []
        for item in _load_compilations(sdir):
            vpath = (srv.root / item.get("video_rel", "")).resolve()
            if not vpath.is_file():
                continue
            cid = item["id"]
            ppath = (srv.root / item.get("poster_rel", "")).resolve() if item.get("poster_rel") else None
            comps.append({
                **item,
                "video_url": f"/api/studio/projects/{pid}/compilations/{cid}/video",
                "poster_url": f"/api/studio/projects/{pid}/compilations/{cid}/poster" if (ppath and ppath.is_file()) else "",
            })
        return {"project": proj, "episodes": ep_items, "compilations": comps}

    @router.post("/projects/{pid}/compile", status_code=201)
    def compile_project_series(pid: str, body: CompileSeriesReq | None = None):
        """一键将选中多集无缝合成为完整合集大电影 MP4，并自动生成对应画幅的封面海报 JPG。"""
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        req = body or CompileSeriesReq()
        all_eps = sorted(studio.list_episodes(pid), key=_episode_sort_key)
        ep_by_id = {e["id"]: e for e in all_eps}

        if req.episode_ids:
            chosen = [ep_by_id[eid] for eid in req.episode_ids if eid in ep_by_id]
        else:
            chosen = all_eps

        resolved: list[tuple[dict[str, Any], Path]] = []
        for e in chosen:
            mp4 = _resolve_ep_mp4(srv, proj, e)
            if mp4:
                resolved.append((e, mp4))
        if not resolved:
            raise HTTPException(status_code=400, detail="当前没有可用的成片 MP4 可供合成合集，请先完成至少 1 集渲染")

        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        aspect = str(proj.get("aspect") or resolved[0][0].get("aspect") or "vertical")
        sdir = _series_dir(srv, proj)
        cid = uuid.uuid4().hex[:10]
        stamp = time.strftime("%Y%m%d_%H%M%S")
        out_mp4 = sdir / f"{proj['slug']}_compilation_{stamp}_{cid}.mp4"
        out_poster = sdir / f"{proj['slug']}_poster_{stamp}_{cid}.jpg"

        st = studio.get_settings()
        total_dur = _compile_episodes_mp4(
            ff, fp, [p for _, p in resolved], out_mp4,
            aspect=aspect, transition_sec=req.transition_sec,
            default_fps=int(st.get("output_fps") or 24),
        )
        comp_title = (req.title or "").strip() or f"{proj['name']}（全{len(resolved)}集完整合集）"
        mins = int(total_dur // 60)
        secs = int(round(total_dur % 60))
        dur_label = f"{mins}分{secs:02d}秒" if mins > 0 else f"{secs}秒"
        badge = (req.subtitle_badge or "").strip() or f"全 {len(resolved)} 集完整版合集 · {dur_label}"

        poster_src = resolved[0][1]
        if req.poster_episode_id:
            for e, p in resolved:
                if e["id"] == req.poster_episode_id:
                    poster_src = p
                    break
        _generate_cover_poster(ff, fp, poster_src, out_poster, title=proj["name"], badge=badge, aspect=aspect)

        record = {
            "id": cid,
            "title": comp_title,
            "badge": badge,
            "aspect": aspect,
            "episode_ids": [e["id"] for e, _ in resolved],
            "episode_titles": [e["title"] for e, _ in resolved],
            "episode_count": len(resolved),
            "duration": round(total_dur, 2),
            "size_bytes": out_mp4.stat().st_size,
            "size_mb": round(out_mp4.stat().st_size / (1024 * 1024), 2),
            "video_rel": str(out_mp4.relative_to(srv.root)),
            "poster_rel": str(out_poster.relative_to(srv.root)),
            "created_at": time.time(),
        }
        existing = _load_compilations(sdir)
        existing.insert(0, record)
        _save_compilations(sdir, existing[:30])

        return {
            "compilation": {
                **record,
                "video_url": f"/api/studio/projects/{pid}/compilations/{cid}/video",
                "poster_url": f"/api/studio/projects/{pid}/compilations/{cid}/poster",
            }
        }

    @router.get("/projects/{pid}/compilations/{cid}/video")
    def download_compilation_video(pid: str, cid: str):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        sdir = _series_dir(srv, proj)
        rec = next((x for x in _load_compilations(sdir) if x.get("id") == cid), None)
        if not rec:
            raise HTTPException(status_code=404, detail="合集不存在")
        vpath = (srv.root / rec["video_rel"]).resolve()
        if not vpath.is_file():
            raise HTTPException(status_code=404, detail="合集视频文件不存在")
        return FileResponse(vpath, media_type="video/mp4", filename=vpath.name)

    @router.get("/projects/{pid}/compilations/{cid}/poster")
    def download_compilation_poster(pid: str, cid: str):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        sdir = _series_dir(srv, proj)
        rec = next((x for x in _load_compilations(sdir) if x.get("id") == cid), None)
        if not rec or not rec.get("poster_rel"):
            raise HTTPException(status_code=404, detail="封面海报不存在")
        ppath = (srv.root / rec["poster_rel"]).resolve()
        if not ppath.is_file():
            raise HTTPException(status_code=404, detail="封面海报文件不存在")
        return FileResponse(ppath, media_type="image/jpeg", filename=ppath.name)

    @router.post("/episodes/{eid}/confirm-and-upscale")
    def confirm_and_upscale_episode(eid: str, body: ConfirmAndUpscaleReq | None = None):
        """一键确认剧情并启动热卡 1080P 防油超分：
        1) 自动打上 story_confirmed=True 标记；
        2) 若活跃热卡缺少 SeedVR2 权重且 auto_install_model=True，先自动热补装 seedvr2_fp16；
        3) 立即调用批量双路 1080P 防油超分，减少手工两步点击。
        """
        req = body or ConfirmAndUpscaleReq()
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        # 一键超分只用当前所选动态片。旧成片或未选候选均不能代替当前分镜。
        shots_now = studio.list_shots(eid)
        if not shots_now or any(
            (s.get("active_candidate") or {}).get("kind") not in ("clip", "video")
            or s["active_candidate"]["id"] != s["active_candidate_id"]
            for s in shots_now
        ):
            raise HTTPException(status_code=400, detail="请为每一镜选择动态视频并审看后再执行 1080P 超分")
        try:
            ep = studio.confirm_episode_story(eid, confirmed=True, expected_version=req.preview_version, require_media=True) or ep
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=409, detail="预览后分镜或选用素材已变化，请复核新画面后再确认") from exc
        if not ep.get("media_confirmed"):
            raise HTTPException(status_code=400, detail="选用素材缺失或已变化，请检查分镜并重新复核画面")

        installed_models: dict[str, Any] | None = None
        if req.auto_install_model and hasattr(srv, "compute") and srv.compute is not None:
            try:
                c_state = srv.compute.get_status() or {}
                cur_models = [str(m).lower() for m in (c_state.get("models") or [])]
                if c_state.get("status") == "ready" and not any("seedvr2" in m for m in cur_models):
                    installed_models = srv.compute.install_models("seedvr2_fp16")
            except Exception as exc:
                installed_models = {"ok": False, "warning": str(exc)}

        if batch_upscale_fn is None:
            return {"episode": ep, "installed_models": installed_models, "started": False}

        class _UpscaleProxy:
            force = req.force

            def model_dump(self):
                return {"force": self.force}

        res = batch_upscale_fn(eid, _UpscaleProxy())
        return {
            "episode": ep,
            "installed_models": installed_models,
            "started": True,
            **(res if isinstance(res, dict) else {"result": res}),
        }

    @router.get("/episodes/{eid}/storyboard-audit")
    def audit_episode_storyboard(eid: str):
        """审计本集分镜的电影语言多样性（景别/机位/时长节奏/防站桩）并与同项目上一集做跨集防复刻比对。"""
        from filmkit import cinematography as cine

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        audit = cine.audit_storyboard_diversity(shots)

        eps = sorted(studio.list_episodes(ep["project_id"]), key=_episode_sort_key)
        idx = next((i for i, e in enumerate(eps) if e["id"] == eid), -1)
        cross: dict[str, Any] = {"passed": True, "issues": [], "prev_episode_id": ""}
        if idx > 0:
            prev_ep = eps[idx - 1]
            prev_shots = studio.list_shots(prev_ep["id"])
            if prev_shots:
                cmp_res = cine.compare_episode_blueprints(prev_shots, shots)
                cross = {**cmp_res, "prev_episode_id": prev_ep["id"], "prev_episode_title": prev_ep["title"]}
        return {"episode_id": eid, "audit": audit, "cross_episode": cross}

    @router.post("/episodes/{eid}/diversify-storyboard")
    def diversify_episode_storyboard(eid: str):
        """一键将站桩重复分镜升级为多景别（wide/ots/closeup/extreme_closeup）、多机位角度与长短镜电影节奏（不丢失已渲染候选）。"""
        from filmkit import cinematography as cine

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="当前剧集暂无分镜")
        before = cine.audit_storyboard_diversity(shots)
        upgraded = cine.enforce_storyboard_diversity(shots)
        changed = 0
        for orig, nxt in zip(shots, upgraded):
            patch: dict[str, Any] = {}
            for k in ("shot_scale", "camera_angle", "eyeline", "duration"):
                if nxt.get(k) != orig.get(k) and nxt.get(k) not in (None, ""):
                    patch[k] = nxt[k]
            if nxt.get("camera_move") and nxt["camera_move"] != orig.get("motion"):
                patch["motion"] = nxt["camera_move"]
            if patch:
                studio.update_shot(orig["id"], **patch)
                changed += 1
        fresh = studio.list_shots(eid)
        after = cine.audit_storyboard_diversity(fresh)
        return {
            "episode_id": eid,
            "changed_shots": changed,
            "before": before,
            "after": after,
            "shots": fresh,
        }

    # ---------- v3.3 道具/武器/装备圣经（Prop Bible） ----------
    @router.get("/projects/{pid}/props")
    def list_project_props(pid: str):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        props = studio.list_props(pid)
        return {
            "props": [
                {**p, "reference_url": (f"/api/assets?path={p['reference_path']}" if p.get("reference_path") else "")}
                for p in props
            ]
        }

    @router.post("/projects/{pid}/props", status_code=201)
    def create_project_prop(pid: str, body: PropCreateReq):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        if not body.name.strip():
            raise HTTPException(status_code=400, detail="道具/武器名称不能为空")
        p = studio.create_prop(pid, name=body.name, category=body.category, description=body.description, reference_path=body.reference_path)
        return {"prop": {**p, "reference_url": (f"/api/assets?path={p['reference_path']}" if p.get("reference_path") else "")}}

    @router.patch("/props/{prid}")
    def patch_project_prop(prid: str, body: PropPatchReq):
        cur = studio.get_prop(prid)
        if not cur:
            raise HTTPException(status_code=404, detail="道具不存在")
        p = studio.update_prop(prid, **body.model_dump())
        return {"prop": {**p, "reference_url": (f"/api/assets?path={p['reference_path']}" if p.get("reference_path") else "")}}

    @router.delete("/props/{prid}")
    def delete_project_prop(prid: str):
        if not studio.delete_prop(prid):
            raise HTTPException(status_code=404, detail="道具不存在")
        return {"ok": True}

    @router.post("/props/{prid}/generate-ref")
    def generate_prop_ref_image(prid: str):
        """一键用 Nano Banana / Gemini 生图生成标准中性光影武器/装备参考照，锁死跨镜外形一致。"""
        from filmkit import cinematography as cine

        pr = studio.get_prop(prid)
        if not pr:
            raise HTTPException(status_code=404, detail="道具不存在")
        proj = studio.get_project(pr["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        rel = f"assets/{proj['slug']}/props/{make_slug(pr['name'], prid)}_{uuid.uuid4().hex[:6]}.jpg"
        dst = (srv.root / rel).resolve()
        st = studio.get_settings()
        try:
            cine.generate_prop_reference_sheet(
                dst,
                prop_name=pr["name"],
                prop_desc=pr.get("description") or pr["name"],
                category=pr.get("category") or "weapon",
                aspect="square",
                settings=st,
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"生成道具参考图失败: {exc}") from exc
        updated = studio.update_prop(prid, reference_path=rel)
        return {"prop": {**updated, "reference_url": f"/api/assets?path={rel}"}}

    @router.post("/props/{prid}/upload-ref", status_code=201)
    async def upload_prop_ref_image(prid: str, request: Request):
        pr = studio.get_prop(prid)
        if not pr:
            raise HTTPException(status_code=404, detail="道具不存在")
        proj = studio.get_project(pr["project_id"])
        if not proj or read_upload is None or safe_suffix is None:
            raise HTTPException(status_code=400, detail="上传处理器未初始化")
        data, fname = await read_upload(request)
        suf = safe_suffix(fname, ".jpg")
        if suf not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail="道具参考图仅支持 png / jpg / jpeg / webp")
        rel = f"assets/{proj['slug']}/props/{make_slug(pr['name'], prid)}_{uuid.uuid4().hex[:6]}{suf}"
        dst = (srv.root / rel).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        updated = studio.update_prop(prid, reference_path=rel)
        return {"prop": {**updated, "reference_url": f"/api/assets?path={rel}"}}

    # ---------- v3.3 多季连续剧大纲与装备/人物状态账本 ----------
    def _season_plan_path(proj: dict[str, Any]) -> Path:
        return _series_dir(srv, proj) / "season_plan.json"

    @router.get("/projects/{pid}/season-plan")
    def get_season_plan(pid: str):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        pf = _season_plan_path(proj)
        if pf.is_file():
            try:
                plan = json.loads(pf.read_text(encoding="utf-8"))
            except Exception:
                plan = {}
        else:
            plan = {"title": proj["name"], "worldview": "", "episodes": []}
        return {"project_id": pid, "plan": plan}

    @router.put("/projects/{pid}/season-plan")
    def save_season_plan(pid: str, body: SeasonPlanSaveReq):
        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        plan = {
            "title": (body.title or proj["name"]).strip(),
            "worldview": (body.worldview or "").strip(),
            "episodes": list(body.episodes or []),
            "updated_at": time.time(),
        }
        pf = _season_plan_path(proj)
        pf.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"project_id": pid, "plan": plan}
