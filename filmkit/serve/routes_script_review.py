"""前期剧情与分镜审定工作台路由（v3.7.0 · 0-GPU 剧本审校、逐镜批注、一键修订、版本回滚与有声动态分镜预演）。"""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from filmkit import script_review as sr_mod
from filmkit import video as vid
from filmkit.serve import engines


class ScriptAuditReq(BaseModel):
    use_llm: bool = True


class ScriptDecisionReq(BaseModel):
    status: str = Field(..., description="draft | reviewing | changes_requested | approved")
    reviewer: str = ""
    note: str = ""


class ScriptAnnotationCreateReq(BaseModel):
    comment: str = Field(..., min_length=1, max_length=1500)
    shot_id: str = ""
    shot_idx: int | None = None
    severity: str = "warn"
    author: str = "导演"


class ScriptAnnotationPatchReq(BaseModel):
    status: str | None = None
    comment: str | None = None


class ScriptReviseReq(BaseModel):
    instruction: str = ""
    use_llm: bool = True
    dry_run: bool = False
    resolve_annotations: bool = True


class AnimaticReq(BaseModel):
    synth_tts: bool = True
    with_bgm: bool = True


def _animatic_path(root: Path, eid: str) -> Path:
    safe = "".join(ch for ch in str(eid or "") if ch.isalnum() or ch in "-_")
    return (root / "films" / "_animatics" / f"{safe}_animatic.mp4").resolve()


def _aspect_dims_animatic(aspect: str) -> tuple[int, int]:
    a = (aspect or "vertical").strip().lower()
    if a == "landscape":
        return 960, 540
    if a == "square":
        return 640, 640
    return 540, 960


def _collect_project_context(studio: Any, project_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
    chars = studio.list_characters(project_id) if hasattr(studio, "list_characters") else []
    scenes = studio.list_scenes(project_id) if hasattr(studio, "list_scenes") else []
    props = studio.list_props(project_id) if hasattr(studio, "list_props") else []
    cont = studio.get_project_continuity(project_id) if hasattr(studio, "get_project_continuity") else {}
    season = studio.get_season_plan(project_id) if hasattr(studio, "get_season_plan") else {}
    return chars, scenes, props, cont, season


async def build_zero_gpu_animatic(
    root: Path,
    studio: Any,
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    synth_tts: bool = True,
    with_bgm: bool = True,
) -> dict[str, Any]:
    """纯 CPU 0-GPU 有声动态分镜预演（Animatic）：开卡烧 GPU 前直接播放全片首帧/分镜卡 + 临时配音 + 字幕 + 配乐。"""
    if not shots:
        raise ValueError("当前剧集还没有分镜，无法生成 0-GPU 分镜预演")
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    w, h = _aspect_dims_animatic(ep.get("aspect", "vertical"))
    out_mp4 = _animatic_path(root, ep["id"])
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    st_cfg = studio.get_settings()
    proj = studio.get_project(ep["project_id"]) or {}
    chars = {c["name"]: c for c in (studio.list_characters(ep["project_id"]) or [])}

    with tempfile.TemporaryDirectory(prefix="filmkit_animatic_") as td:
        work = Path(td)
        seg_names: list[str] = []
        durs: list[float] = []
        subs: list[tuple[float, float, str]] = []
        overlays: list[tuple[float, float, str]] = []
        tts_count = 0
        cur_t = 0.0

        for idx, s in enumerate(shots, 1):
            base_dur = max(1.2, min(8.0, float(s.get("duration") or 3.5)))
            line = str(s.get("dialogue") or "").strip()
            sub_txt = str(s.get("subtitle") or line or "").strip()
            audio_p: Path | None = None

            # 1) 优先复用已有试听配音；开启 synth_tts 时按需快速合成（失败安全回落静音，绝不阻塞预演）
            prev_rel = str(s.get("tts_preview_path") or "").strip()
            if prev_rel:
                cand_a = (root / prev_rel.lstrip("/")).resolve()
                if cand_a.is_file() and cand_a.stat().st_size > 1024:
                    audio_p = cand_a
            if audio_p is None and synth_tts and line:
                spk, spoken = engines._split_dialogue_speaker(line)
                if spoken:
                    cinfo = chars.get(spk) or (chars.get((s.get("cast") or [""])[0]) if s.get("cast") else None) or {}
                    voice_id = str(cinfo.get("voice") or "zh-CN-YunxiNeural")
                    tts_out = work / f"tts_{idx:02d}.mp3"
                    try:
                        await asyncio.wait_for(
                            engines.synth_preview_tts(
                                spoken, voice_id, st_cfg, tts_out,
                                rate=str(cinfo.get("rate") or "+0%"),
                                pitch=str(cinfo.get("pitch") or "+0Hz"),
                            ),
                            timeout=18.0,
                        )
                        if tts_out.is_file() and tts_out.stat().st_size > 1024:
                            audio_p = tts_out
                            tts_count += 1
                    except Exception:
                        audio_p = None

            dur = base_dur
            if audio_p is not None:
                a_dur = float(vid.probe_duration(audio_p, ff, fp) or 0.0)
                if a_dur > 0.2:
                    dur = max(base_dur, min(9.5, round(a_dur + 0.35, 2)))

            # 2) 视频底图：有已生成候选则直接用（图走轻推镜，视频直裁），无图则生成深炭灰纯分镜卡
            seg = work / f"seg_{idx:02d}.mp4"
            act = s.get("active_candidate") or {}
            act_rel = str(act.get("path") or "").strip()
            act_file = (root / act_rel.lstrip("/")).resolve() if act_rel else None
            has_visual = bool(act_file and act_file.is_file() and act_file.stat().st_size > 1024)

            if has_visual and act.get("kind") == "clip":
                cmd = [
                    ff, "-y", "-v", "error", "-i", str(act_file),
                    "-t", f"{dur:.3f}",
                    "-vf", f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=24,format=yuv420p",
                ]
                if audio_p is not None:
                    cmd += ["-i", str(audio_p), "-map", "0:v", "-map", "1:a",
                            "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo"]
                elif vid.has_audio(act_file, ff, fp):
                    cmd += ["-map", "0:v", "-map", "0:a",
                            "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo"]
                else:
                    cmd += ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.3f}", "-map", "0:v", "-map", "1:a"]
                cmd += ["-c:v", "libx264", "-crf", "24", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "128k", "-shortest", str(seg)]
                vid.run(cmd)
            else:
                if has_visual and act_file is not None:
                    v_inp = ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(act_file)]
                    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=24,format=yuv420p"
                else:
                    # 纯 0-GPU 无图分镜卡底板（深石板蓝背景）
                    v_inp = ["-f", "lavfi", "-i", f"color=c=0x0f172a:s={w}x{h}:r=24:d={dur:.3f}"]
                    vf = "format=yuv420p"
                cmd = [ff, "-y", "-v", "error", *v_inp]
                if audio_p is not None:
                    cmd += [
                        "-i", str(audio_p), "-map", "0:v", "-map", "1:a",
                        "-af", f"adelay=120|120,apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo",
                    ]
                else:
                    cmd += ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.3f}", "-map", "0:v", "-map", "1:a"]
                cmd += ["-vf", vf, "-c:v", "libx264", "-crf", "24", "-preset", "ultrafast", "-c:a", "aac", "-b:a", "128k", "-shortest", str(seg)]
                vid.run(cmd)

            real_d = float(vid.probe_duration(seg, ff, fp) or dur)
            seg_names.append(seg.name)
            durs.append(real_d)

            scale_tag = str(s.get("shot_scale") or "medium")
            angle_tag = str(s.get("camera_angle") or "eye_level")
            cast_tag = " / ".join(str(x) for x in (s.get("cast") or [])[:3])
            card_head = f"镜#{idx} · {scale_tag}/{angle_tag}" + (f" · {cast_tag}" if cast_tag else "")
            if not has_visual:
                p_brief = str(s.get("prompt") or "")[:36]
                if p_brief:
                    card_head += f" | {p_brief}"
            overlays.append((round(cur_t + 0.08, 3), round(cur_t + max(0.3, real_d - 0.08), 3), card_head))
            if sub_txt:
                subs.append((round(cur_t + 0.12, 3), round(cur_t + max(0.35, real_d - 0.10), 3), sub_txt))
            cur_t += real_d

        vid.concat_video(ff, work, seg_names, "_cat.mp4")
        cat_audio = vid.concat_audio(ff, work, seg_names, durs, "_cat_audio.m4a", fp, room_tone=False, normalize_shots=False)
        ass_name = "animatic.ass"
        vid.write_ass(
            work / ass_name, subs, width=w, height=h, preset="cinema_sub",
            title_banner="", split_sentences=False, strip_speaker=False, karaoke=False,
            overlays=overlays,
        )
        bgm_file: str | None = None
        if with_bgm:
            bgm_rel = str(ep.get("bgm_path") or proj.get("bgm_path") or "").strip()
            if bgm_rel:
                bp = (root / bgm_rel.lstrip("/")).resolve()
                if bp.is_file() and bp.stat().st_size > 1024:
                    bgm_file = str(bp)

        sub_flt = vid.build_ass_filter(ass_name) if vid.has_subtitles_filter(ff) else None
        rendered = vid.finalize(
            ff, work, "_cat.mp4", "animatic_out.mp4",
            subtitle_filter=sub_flt,
            native_audio=cat_audio,
            bgm=bgm_file,
            bgm_volume=0.16,
            native_volume=1.0,
            duck_bgm=bool(bgm_file),
            fade_out=0.8,
            video_fade_out=0.35,
            total=cur_t,
            crf=23,
            preset="ultrafast",
            threads=4,
            loudnorm=False,
            film_finish=False,
            film_mastering="none",
            output_fps=24,
            strip_metadata=True,
        )
        tmp_dst = out_mp4.with_suffix(".tmp.mp4")
        tmp_dst.write_bytes(Path(rendered).read_bytes())
        tmp_dst.replace(out_mp4)

    return {
        "path": str(out_mp4),
        "url": f"/api/studio/episodes/{ep['id']}/script-review/animatic/video?t={int(time.time())}",
        "duration_sec": round(cur_t, 2),
        "shot_count": len(shots),
        "tts_synthesized": tts_count,
        "size_bytes": out_mp4.stat().st_size,
        "updated_at": time.time(),
    }


def register_script_review_routes(router: APIRouter, srv: Any, studio: Any) -> None:
    """将前期剧情审定、逐镜批注、一键智能修订、历史回滚与 0-GPU 有声分镜预演挂载到 Studio 路由。"""

    def _build_state_payload(eid: str) -> dict[str, Any]:
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        cur_hash = studio.episode_script_hash(eid)
        latest = studio.get_latest_script_review(eid)
        ann = studio.list_script_annotations(eid)
        revs = studio.list_script_revisions(eid, limit=12)
        st_cfg = studio.get_settings()
        approved_fresh = studio.is_script_approved_fresh(eid)
        review_stale = bool(latest and latest.get("script_hash") and latest["script_hash"] != cur_hash)
        anim_p = _animatic_path(srv.root, eid)
        anim_info = None
        if anim_p.is_file() and anim_p.stat().st_size > 4096:
            st_stat = anim_p.stat()
            anim_info = {
                "url": f"/api/studio/episodes/{eid}/script-review/animatic/video?t={int(st_stat.st_mtime)}",
                "size_bytes": st_stat.st_size,
                "updated_at": st_stat.st_mtime,
            }
        return {
            "episode_id": eid,
            "script_review_status": ep.get("script_review_status") or "draft",
            "script_approved_at": float(ep.get("script_approved_at") or 0.0),
            "script_approved_by": str(ep.get("script_approved_by") or ""),
            "script_approved_fresh": approved_fresh,
            "script_hash": cur_hash,
            "review_stale": review_stale,
            "require_gate": bool(st_cfg.get("require_script_approval_before_shoot", False)),
            "latest_review": latest,
            "annotations": ann,
            "open_annotations": sum(1 for a in ann if a.get("status") == "open"),
            "revisions": revs,
            "animatic": anim_info,
        }

    @router.get("/episodes/{eid}/script-review")
    def get_script_review_state(eid: str):
        return _build_state_payload(eid)

    @router.post("/episodes/{eid}/script-review/audit")
    def run_script_review_audit(eid: str, body: ScriptAuditReq | None = None):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        chars, scenes, props, cont, season = _collect_project_context(studio, ep["project_id"])
        st_cfg = studio.get_settings()
        use_llm = True if body is None else bool(body.use_llm)
        report = sr_mod.audit_script_smart(
            ep, shots,
            characters=chars, scenes=scenes, props=props,
            continuity=cont, season_plan=season,
            settings=st_cfg, use_llm=use_llm,
        )
        saved = studio.save_script_review(eid, report)
        payload = _build_state_payload(eid)
        payload["review"] = saved
        return payload

    @router.post("/episodes/{eid}/script-review/decision")
    def decide_script_review(eid: str, body: ScriptDecisionReq):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        try:
            updated = studio.set_script_review_decision(
                eid, body.status, reviewer=body.reviewer, note=body.note,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not updated:
            raise HTTPException(status_code=404, detail="剧集不存在")
        payload = _build_state_payload(eid)
        payload["episode"] = updated
        return payload

    @router.post("/episodes/{eid}/script-review/annotations", status_code=201)
    def create_script_annotation(eid: str, body: ScriptAnnotationCreateReq):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        ann = studio.add_script_annotation(
            eid, body.comment,
            shot_id=body.shot_id, shot_idx=body.shot_idx,
            severity=body.severity, author=body.author,
        )
        return {"annotation": ann, "state": _build_state_payload(eid)}

    @router.patch("/script-annotations/{aid}")
    def patch_script_annotation(aid: str, body: ScriptAnnotationPatchReq):
        ann = studio.update_script_annotation(aid, status=body.status, comment=body.comment)
        if not ann:
            raise HTTPException(status_code=404, detail="批注不存在")
        return {"annotation": ann}

    @router.delete("/script-annotations/{aid}")
    def remove_script_annotation(aid: str):
        if not studio.delete_script_annotation(aid):
            raise HTTPException(status_code=404, detail="批注不存在")
        return {"ok": True}

    @router.post("/episodes/{eid}/script-review/revise")
    def revise_episode_script(eid: str, body: ScriptReviseReq | None = None):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        req_b = body or ScriptReviseReq()
        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="请先拆解或添加至少 1 条分镜后再执行修订")
        chars = studio.list_characters(ep["project_id"])
        latest = studio.get_latest_script_review(eid)
        anns = studio.list_script_annotations(eid)
        st_cfg = studio.get_settings()

        revised = sr_mod.revise_script_with_feedback(
            ep, shots,
            findings=(latest or {}).get("findings") or [],
            annotations=anns,
            instruction=req_b.instruction,
            characters=chars,
            settings=st_cfg,
            use_llm=req_b.use_llm,
        )
        if req_b.dry_run:
            return {
                "dry_run": True,
                "method": revised["method"],
                "summary": revised["summary"],
                "story_text": revised["story_text"],
                "shots": revised["shots"],
                "diff": revised["diff"],
            }

        # 先保存修改前快照供随时对比与一键回滚
        rev_rec = studio.save_script_revision(
            eid,
            method=revised["method"],
            summary=revised["summary"],
            story_text=ep.get("story_text", ""),
            shots=shots,
            diff=revised["diff"],
        )
        if revised["story_text"] != ep.get("story_text", ""):
            studio.update_episode(eid, story_text=revised["story_text"])
        new_shots = studio.replace_episode_shots(eid, revised["shots"])
        studio.set_script_review_decision(eid, "reviewing")
        if req_b.resolve_annotations:
            for a in anns:
                if a.get("status") == "open":
                    studio.update_script_annotation(a["id"], status="resolved")

        return {
            "dry_run": False,
            "method": revised["method"],
            "summary": revised["summary"],
            "diff": revised["diff"],
            "revision": rev_rec,
            "shots": new_shots,
            "state": _build_state_payload(eid),
        }

    @router.post("/episodes/{eid}/script-review/rollback/{rev_id}")
    def rollback_episode_script(eid: str, rev_id: str):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        rev = studio.get_script_revision(rev_id)
        if not rev or rev.get("episode_id") != eid:
            raise HTTPException(status_code=404, detail="修订快照不存在")
        cur_shots = studio.list_shots(eid)
        # 回滚前自动备份当前版本，确保非破坏性操作
        studio.save_script_revision(
            eid,
            method="rollback_backup",
            summary=f"回滚至 {rev_id} 前的自动备份",
            story_text=ep.get("story_text", ""),
            shots=cur_shots,
            diff=sr_mod.compute_script_diff(ep.get("story_text", ""), cur_shots, rev["story_text"], rev["shots"]),
        )
        studio.update_episode(eid, story_text=rev["story_text"])
        restored = studio.replace_episode_shots(eid, rev["shots"])
        studio.set_script_review_decision(eid, "reviewing")
        return {
            "ok": True,
            "rolled_back_to": rev_id,
            "shots": restored,
            "state": _build_state_payload(eid),
        }

    @router.post("/episodes/{eid}/script-review/animatic")
    async def generate_episode_animatic(eid: str, body: AnimaticReq | None = None):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="请先拆解分镜后再生成 0-GPU 有声分镜预演")
        req_b = body or AnimaticReq()
        try:
            info = await build_zero_gpu_animatic(
                srv.root, studio, ep, shots,
                synth_tts=bool(req_b.synth_tts),
                with_bgm=bool(req_b.with_bgm),
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"生成 0-GPU 分镜预演失败: {str(exc)[:200]}") from exc
        return {"animatic": info, "state": _build_state_payload(eid)}

    @router.get("/episodes/{eid}/script-review/animatic/video")
    def stream_episode_animatic(eid: str):
        p = _animatic_path(srv.root, eid)
        if not p.is_file() or p.stat().st_size < 4096:
            raise HTTPException(status_code=404, detail="尚未生成 0-GPU 有声分镜预演")
        return FileResponse(path=str(p), media_type="video/mp4", filename=p.name)
