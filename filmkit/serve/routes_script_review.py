"""前期剧情与分镜审定工作台路由（v3.7.0 · 0-GPU 剧本审校、逐镜批注、一键修订、版本回滚与有声动态分镜预演）。"""
from __future__ import annotations

import asyncio
import json
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from filmkit import lorebook as lb_mod
from filmkit import script_review as sr_mod
from filmkit import video as vid
from filmkit import writers_room as wr_mod
from filmkit.pipeline.voice_source import studio_voice
from filmkit.serve import engines
from filmkit.serve.studio_schemas import ExportScriptReq, LorebookEntryReq, StoryLedgerPatchReq, WritersRoomReq, shot_direction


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
    preview_token: str | None = None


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
        warnings: list[str] = []
        cur_t = 0.0

        for idx, s in enumerate(shots, 1):
            base_dur = max(0.4, float(s.get("duration") or 3.5))
            line = str(s.get("dialogue") or "").strip()
            sub_txt = str(s.get("subtitle") or line or "").strip()
            audio_p: Path | None = None

            # 1) 优先复用已有试听配音；开启 synth_tts 时按需快速合成（失败安全回落静音，绝不阻塞预演）
            prev_rel = str(s.get("tts_preview_path") or "").strip()
            if prev_rel and line:
                cand_a = (root / prev_rel.lstrip("/")).resolve()
                if cand_a.is_file() and cand_a.stat().st_size > 1024:
                    audio_p = cand_a
            if audio_p is None and synth_tts and line:
                spk, spoken = engines._split_dialogue_speaker(line, s.get("cast"))
                if spoken:
                    cinfo = chars.get(spk) or {}
                    voice_id = str(cinfo.get("voice") or "zh-CN-YunxiNeural")
                    tts_out = work / f"tts_{idx:02d}.mp3"
                    try:
                        await asyncio.wait_for(
                            engines.synth_preview_tts(
                                spoken,
                                voice_id,
                                tts_out,
                                rate=str(cinfo.get("rate") or "+0%"),
                                pitch=str(cinfo.get("pitch") or "+0Hz"),
                                settings=st_cfg,
                                voice_ref_path=studio_voice(root, cinfo),
                                voice_ref_text=str(cinfo.get("voice_ref_text") or ""),
                                emotion=str(s.get("acting") or s.get("emotion") or ""),
                            ),
                            timeout=18.0,
                        )
                        if tts_out.is_file() and tts_out.stat().st_size > 1024:
                            audio_p = tts_out
                    except Exception:
                        audio_p = None

            if audio_p is not None:
                try:
                    a_dur = float(vid.probe_duration(audio_p, ff, fp) or 0.0)
                    if a_dur <= 0.0:
                        audio_p = None
                except (OSError, ValueError, vid.FFmpegError):
                    audio_p = None
            dur = base_dur
            if audio_p is not None:
                if audio_p.parent == work:
                    tts_count += 1
                if a_dur > 0.2:
                    dur = max(base_dur, round(a_dur + 0.35, 2))

            # 2) 视频底图：有已生成候选则直接用（图走轻推镜，视频直裁），无图则生成深炭灰纯分镜卡
            seg = work / f"seg_{idx:02d}.mp4"
            act = s.get("active_candidate") or {}
            act_rel = str(act.get("path") or "").strip()
            act_file = (root / act_rel.lstrip("/")).resolve() if act_rel else None
            has_visual = bool(act_file and act_file.is_file() and act_file.stat().st_size > 1024)

            clip = has_visual and act.get("kind") in ("clip", "video")
            native_audio = clip and audio_p is None and vid.has_audio(act_file, ff, fp)
            if synth_tts and line and audio_p is None:
                fallback = "沿用原声" if native_audio else "本镜静音"
                warnings.append(f"第 {idx} 镜配音不可用，{fallback}")
            if act_rel and not has_visual:
                warnings.append(f"第 {idx} 镜素材不可用，已用分镜卡代替")
            if clip:
                start, keep = vid.clip_window(float(vid.probe_duration(act_file, ff, fp) or 0),
                                              s.get("trim_start"), s.get("trim_end"))
                cmd = [ff, "-y", "-v", "error"]
                if keep:
                    cmd += ["-ss", f"{start:.3f}", "-t", f"{keep:.3f}"]
                cmd += ["-i", str(act_file)]
                if audio_p is not None:
                    cmd += ["-i", str(audio_p), "-map", "0:v", "-map", "1:a",
                            "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo"]
                elif native_audio:
                    cmd += ["-map", "0:v", "-map", "0:a",
                            "-af", f"apad=whole_dur={dur:.3f},atrim=0:{dur:.3f},aformat=sample_rates=48000:channel_layouts=stereo"]
                else:
                    cmd += ["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.3f}", "-map", "0:v", "-map", "1:a"]
                vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},fps=24,"
                      f"tpad=stop_mode=clone:stop_duration={dur:.3f},format=yuv420p")
                cmd += ["-t", f"{dur:.3f}", "-vf", vf, "-c:v", "libx264", "-crf", "24",
                        "-preset", "ultrafast", "-c:a", "aac", "-b:a", "128k", "-shortest", str(seg)]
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
        if not sub_flt:
            warnings.append("当前 FFmpeg 缺少字幕滤镜，预演未烧录字幕和镜号")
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
        "warnings": warnings,
        "size_bytes": out_mp4.stat().st_size,
        "updated_at": time.time(),
    }


def _current_director(doc: dict, shots: list[dict], style: str) -> dict:
    """始终取当前镜序和对白，只用绑定同一镜的导演原稿补足机位和调度。"""
    spec = doc.get("director_spec") or {}
    source = spec.get("h3_scenes") or []
    pairs = [(scene, beat) for scene in source for beat in scene.get("beats") or []]
    baseline = list(spec.get("shots") or []) or wr_mod.h3_scenes_to_studio(source)
    origins = {sid: i for i, sid in enumerate(doc.get("applied_shot_ids") or [])}
    linked: dict[int, tuple[dict, dict, dict]] = {}
    rows = []
    for pos, shot in enumerate(shots):
        row = dict(shot)
        index = origins.get(shot.get("id")) if origins else pos
        if index is not None and index < len(baseline) and index < len(pairs):
            old = baseline[index]
            # 历史报告没有绑定镜号。只有镜数、位置和对白一致时才沿用导演细节。
            if origins or (len(baseline) == len(shots) and old.get("dialogue") == row.get("dialogue")):
                scene, beat = pairs[index]
                linked[pos] = (scene, beat, old)
                row = {**shot_direction(old), **row}
        if row.get("scene_id"):
            # 手动更换场景后按实际场景分组，不被旧 scene_idx 合并。
            row.pop("scene_idx", None)
        rows.append(row)

    scenes = wr_mod.studio_shots_to_scenes(rows, doc.get("literary_script") or {})
    for i, scene in enumerate(scenes):
        first = linked.get(scene["beats"][0]["studio_index"])
        if first:
            original = first[0]
            # 当前场次覆盖原稿，保留仅 H3 支持的布光、调度、物件与长场参数。
            scene = scenes[i] = {**original, **scene}
            if not scene.get("sound"):
                scene["sound"] = original.get("sound", "")
        for j, beat in enumerate(scene["beats"]):
            pos = beat["studio_index"]
            if pos not in linked:
                continue
            _, source_beat, old = linked[pos]
            row = rows[pos]
            merged = {**source_beat, **beat}
            if row.get("prompt") == old.get("prompt") and source_beat.get("action"):
                merged["action"] = source_beat["action"]
            if row.get("motion") == old.get("motion") and row.get("shot_scale") == old.get("shot_scale"):
                merged["camera"] = beat.get("camera") or source_beat.get("camera") or ""
            else:
                merged.pop("camera_move", None)
                if row.get("camera") == old.get("camera"):
                    merged["camera"] = ""
            merged.pop("dialogue", None)
            scene["beats"][j] = merged
    return {**spec, "style": spec.get("style") or style, "shots": rows, "h3_scenes": scenes}


def check_shoot_review(studio: Any, eid: str, *, compiled_shots=()) -> None:
    """单镜、整集与跨集使用同一版本门槛。单纯慢叙事不阻断。"""
    settings = studio.get_settings()
    if studio.is_script_approved_fresh(eid):
        return
    ep = studio.get_episode(eid)
    if not ep:
        raise HTTPException(404, "剧集不存在")
    if settings.get("require_script_approval_before_shoot") or ep.get("script_review_status") == "changes_requested":
        raise HTTPException(409, "开拍前请在「前期剧情审定」面板完成审稿并点击「审定通过」，改稿后需重新审定")
    if not settings.get("review_story_risks_before_shoot", True):
        return
    shots = studio.list_shots(eid)
    if not shots:
        return
    # 仅成片合成传入已过素材校验的编译结果。新拍、强制重拍仍要求动作描述。
    reused_clip_ids = set()
    for shot, compiled in zip(shots, compiled_shots):
        path = (shot.get("active_candidate") or {}).get("path")
        if path and compiled.get("clip") == f"../{path.lstrip('/')}":
            reused_clip_ids.add(shot["id"])
    chars, scenes, props, cont, season = _collect_project_context(studio, ep["project_id"])
    report = sr_mod.audit_script_deterministic(ep, shots, characters=chars, scenes=scenes, props=props,
                                               continuity=cont, season_plan=season, reused_clip_ids=frozenset(reused_clip_ids))
    risks = sr_mod.review_risks(report)
    if risks:
        raise HTTPException(409, f"请先在「前期剧情审定」复核当前版本。{risks[0]}")


def register_script_review_routes(router: APIRouter, srv: Any, studio: Any, *, ensure_project_access=None) -> None:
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
            "writers_room_report": ep.get("writers_room_report"),
            "story_ledger": studio.get_story_ledger(ep["project_id"]),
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
        from filmkit.pipeline.render_cache import digest

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        req_b = body or ScriptReviseReq()
        shots = studio.list_shots(eid)
        if not shots:
            raise HTTPException(status_code=400, detail="请先拆解或添加至少 1 条分镜后再执行修订")
        latest = studio.get_latest_script_review(eid)
        anns = studio.list_script_annotations(eid)
        def version(episode, rows, latest_review, annotations):
            return digest([episode, rows, latest_review, annotations, req_b.instruction, req_b.use_llm])

        source_hash = version(ep, shots, latest, anns)
        revised = None
        if req_b.preview_token is None:
            # 直接修订兼容旧客户端，耗时模型调用始终在写事务外。
            revised = sr_mod.revise_script_with_feedback(
                ep, shots, findings=(latest or {}).get("findings") or [], annotations=anns,
                instruction=req_b.instruction, characters=studio.list_characters(ep["project_id"]),
                settings=studio.get_settings(), use_llm=req_b.use_llm,
            )
        with studio.edit_transaction():
            current = version(studio.get_episode(eid), studio.list_shots(eid),
                              studio.get_latest_script_review(eid), studio.list_script_annotations(eid))
            if current != source_hash:
                raise HTTPException(status_code=409, detail="修订期间原稿或批注已变化，请重新预览")
            if req_b.preview_token is not None:
                revised = studio.take_revision_preview(eid, req_b.preview_token, source_hash)
                if not revised:
                    raise HTTPException(status_code=409, detail="修订预览已过期或原稿已变化，请重新预览")
            if req_b.dry_run:
                token = studio.save_revision_preview(eid, source_hash, revised)
                return {"dry_run": True, "preview_token": token, **revised}

            rev_rec = studio.save_script_revision(
                eid, method=revised["method"], summary=revised["summary"],
                story_text=ep.get("story_text", ""), shots=shots, diff=revised["diff"],
            )
            if revised["story_text"] != ep.get("story_text", ""):
                studio.update_episode(eid, story_text=revised["story_text"])
            new_shots = studio.replace_episode_shots(eid, revised["shots"], restore_state=True)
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
        with studio.edit_transaction():
            ep = studio.get_episode(eid)
            if not ep:
                raise HTTPException(status_code=404, detail="剧集不存在")
            cur_shots = studio.list_shots(eid)
            studio.save_script_revision(
                eid, method="rollback_backup", summary=f"回滚至 {rev_id} 前的自动备份",
                story_text=ep.get("story_text", ""), shots=cur_shots,
                diff=sr_mod.compute_script_diff(ep.get("story_text", ""), cur_shots, rev["story_text"], rev["shots"]),
            )
            studio.update_episode(eid, story_text=rev["story_text"])
            restored = studio.replace_episode_shots(eid, rev["shots"], restore_state=True)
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

    @router.post("/episodes/{eid}/writers-room")
    def run_episode_writers_room(request: Request, eid: str, body: WritersRoomReq | None = None):
        """运行 4 阶段多智能体编剧室（故事结构师 -> 语态卡潜台词对白 -> 真多轮裁判改稿 -> 视听导演转译）。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        if ensure_project_access:
            ensure_project_access(request, proj["id"])
        req_b = body or WritersRoomReq()
        story_in = (req_b.story_text or ep.get("story_text") or "").strip()
        if not story_in:
            raise HTTPException(status_code=400, detail="请先填写本集故事梗概或续写方向")
        chars = studio.list_characters(proj["id"])
        st_cfg = studio.get_settings()
        ledger = studio.get_story_ledger(proj["id"])
        context, latest_episode = studio.writing_context(ep)
        out_fmt = "h3_scenes" if req_b.output_format == "h3_scenes" else "studio_shots"

        from filmkit.serve.screenings import creation_context

        story_for_room = creation_context(studio, proj["id"], story_in)

        t0 = time.time()
        try:
            res = wr_mod.run_writers_room(
                story_for_room, audience=req_b.audience, comparables=req_b.comparables,
                title=(req_b.title or ep.get("title") or "").strip(),
                **context,
                genre=str(proj.get("preset") or proj.get("style") or ""),
                num_scenes=max(2, min(8, int(req_b.num_scenes or 5))),
                num_shots=max(4, min(24, int(req_b.shots or 18))),
                pitch_count=req_b.pitch_count,
                characters=chars,
                engine=ep.get("engine") or "h3",
                aspect=ep.get("aspect") or "vertical",
                output_format=out_fmt,
                max_rounds=int(req_b.max_rounds or st_cfg.get("writers_room_max_rounds") or 2),
                target_score=int(req_b.target_score or st_cfg.get("writers_room_target_score") or 85),
                settings=st_cfg,
            )
        except Exception as exc:
            studio.record_usage(
                action="writers_room", engine="llm", model=str(st_cfg.get("gemini_model") or "auto"),
                target_id=eid, project_id=proj["id"], episode_id=eid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(exc)[:240],
            )
            raise HTTPException(status_code=400, detail=f"多智能体编剧室运行失败: {exc}") from exc

        studio.record_usage(
            action="writers_room", engine="llm",
            model=str(res["models_used"].get("dialogue") or res["models_used"].get("architect") or "auto"),
            target_id=eid, project_id=proj["id"], episode_id=eid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.012,
            detail=f"score={res['overall_score']} rounds={len(res['rounds'])}",
        )

        wr_summary_doc = {
            "episode_title": res["episode_title"],
            "logline": res["logline"],
            "hook_3s": res["hook_3s"],
            "cliffhanger": res["cliffhanger"],
            "overall_score": res["overall_score"],
            "scores": res["scores"],
            "summary": res["summary"],
            "findings": res["findings"],
            "rounds": res["rounds"],
            "pitch_selection": res.get("pitch_selection"),
            "review_passed": res.get("review_passed", True),
            "blind_attribution": res.get("blind_attribution"),
            "spatial_blocking": res.get("spatial_blocking"),
            "lorebook_hits": res.get("lorebook_hits") or [],
            "models_used": res["models_used"],
            "elapsed_sec": res["elapsed_sec"],
            "literary_script": res["literary_script"],
            "director_spec": res.get("director_spec") or {},
            "output_format": out_fmt,
        }

        updated_ledger = ledger
        new_shots = studio.list_shots(eid)
        if req_b.apply_to_episode and wr_summary_doc["review_passed"]:
            old_shots = list(new_shots)
            dir_spec = res.get("director_spec") or {}
            raw_shots = list(dir_spec.get("shots") or [])
            if not raw_shots and dir_spec.get("h3_scenes"):
                raw_shots = wr_mod.h3_scenes_to_studio(dir_spec["h3_scenes"])
            if not raw_shots:
                raise HTTPException(status_code=400, detail="编剧室未返回有效分镜，已保留原稿")
            if old_shots and raw_shots:
                studio.save_script_revision(
                    eid,
                    method="writers_room",
                    summary=f"多智能体编剧室精写（{res['overall_score']}/100，{len(res['rounds'])}轮）",
                    story_text=ep.get("story_text") or "",
                    shots=old_shots,
                    diff=sr_mod.compute_script_diff(ep.get("story_text") or "", old_shots, story_in, raw_shots),
                )
            if dir_spec.get("style") and not (proj.get("style") or "").strip():
                studio.update_project(proj["id"], style=str(dir_spec["style"]).strip())
            voices_spec = dir_spec.get("voices") or {}
            for cname, voice in voices_spec.items():
                studio.upsert_character_by_name(proj["id"], cname, voice=str(voice or ""))
            shots_payload = []
            scales = ("wide", "medium_wide", "two_shot", "medium", "closeup", "extreme_closeup", "ots")
            angles = ("eye_level", "low_angle", "high_angle", "dutch", "over_shoulder")
            for idx, raw in enumerate(raw_shots, 1):
                cast = list(raw.get("cast") or [])
                for cname in cast:
                    studio.upsert_character_by_name(proj["id"], cname, voice=str(voices_spec.get(cname, "")))
                dial = str(raw.get("dialogue") or "").strip()
                sc_v = raw.get("shot_scale") if raw.get("shot_scale") in scales else "medium"
                an_v = raw.get("camera_angle") if raw.get("camera_angle") in angles else "eye_level"
                raw_dur = float(raw.get("duration") or 4.0)
                if dial:
                    try:
                        est_f = engines.estimate_h3_frame_length(
                            raw_dur, dialogue=dial, fps=24, allow_long=True,
                            scene_mode=ep.get("engine") == "h3" and bool(st_cfg.get("h3_scene_mode", True)),
                        )
                    except ValueError as exc:
                        raise HTTPException(status_code=400, detail=f"第 {idx} 镜：{exc}") from exc
                    cal_dur = round(est_f / 24.0, 2)
                else:
                    cal_dur = round(max(0.4, min(10.0, raw_dur)), 2)
                shots_payload.append({
                    **shot_direction(raw),
                    "scene_id": str(raw.get("scene_id") or ""),
                    "shot_type": "clip" if bool(raw.get("hero")) else "image",
                    "duration": cal_dur,
                    "motion": str(raw.get("motion") or "locked_static"),
                    "shot_scale": sc_v,
                    "camera_angle": an_v,
                    "eyeline": str(raw.get("eyeline") or "").strip().lower(),
                    "lip_sync": bool(raw.get("lip_sync", bool(dial))),
                    "link_prev": bool(raw.get("link_prev", False)),
                    "acting": str(raw.get("acting") or "").strip(),
                    "voice_space": str(raw.get("voice_space") or "indoor_room").strip(),
                    "transition": str(raw.get("transition") or ("cut" if idx > 1 else "")).strip(),
                    "emotion": str(raw.get("emotion") or "").strip(),
                    "audio_bridge": str(raw.get("audio_bridge") or "").strip(),
                    "speaker_side": str(raw.get("speaker_side") or "").strip(),
                    "sfx": str(raw.get("sfx") or "").strip(),
                    "cast": cast,
                    "dialogue": dial,
                    "subtitle": str(raw.get("subtitle") or dial).strip(),
                    "prompt": str(raw.get("prompt") or "").strip(),
                })
            ep_patch: dict[str, Any] = {"story_text": story_in}
            if res.get("episode_title") and (not ep.get("title") or ep.get("title", "").startswith("第")):
                ep_patch["title"] = res["episode_title"]
            studio.update_episode(eid, **ep_patch)
            if req_b.update_ledger:
                wr_summary_doc.update(ledger_before=context["story_ledger"], ledger_after=res["updated_story_ledger"])
            new_shots = studio.replace_episode_shots(eid, shots_payload, writers_room_report=wr_summary_doc)
            studio.set_script_review_decision(eid, "reviewing")
            if req_b.update_ledger:
                if latest_episode:
                    updated_ledger = studio.update_story_ledger(proj["id"], res["updated_story_ledger"], merge=False) or ledger
                new_lore = res.get("new_lore_entries") or []
                if new_lore and hasattr(studio, "update_lorebook"):
                    studio.update_lorebook(proj["id"], new_lore, merge=True)

        return {
            "writers_room": wr_summary_doc,
            "director_spec": res["director_spec"],
            "story_ledger": updated_ledger,
            "shots": new_shots,
            "state": _build_state_payload(eid),
        }

    @router.get("/projects/{pid}/story-ledger")
    def get_project_story_ledger(pid: str):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        ld = studio.get_story_ledger(pid)
        return {
            "project_id": pid,
            "story_ledger": ld,
            "prompt_summary": wr_mod.format_story_ledger_prompt(ld),
        }

    @router.put("/projects/{pid}/story-ledger")
    def put_project_story_ledger(pid: str, body: StoryLedgerPatchReq):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        data = {k: v for k, v in body.model_dump().items() if k != "merge" and v is not None}
        updated = studio.update_story_ledger(pid, data, merge=bool(body.merge))
        return {
            "project_id": pid,
            "story_ledger": updated,
            "prompt_summary": wr_mod.format_story_ledger_prompt(updated),
        }

    @router.get("/projects/{pid}/lorebook")
    def get_project_lorebook(pid: str, q: str = "", entities: str = "", current_ep: int = 99, top_k: int = 30):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        all_entries = studio.get_lorebook(pid)
        ent_list = [x.strip() for x in str(entities or "").replace("，", ",").split(",") if x.strip()]
        hits = studio.query_lorebook(
            pid, q, entities=ent_list or None, current_ep=max(1, int(current_ep or 99)), top_k=max(1, min(100, int(top_k or 30))),
        )
        return {
            "project_id": pid,
            "total": len(all_entries),
            "query": q,
            "entries": hits,
        }

    @router.post("/projects/{pid}/lorebook", status_code=201)
    def add_project_lorebook_entry(pid: str, body: LorebookEntryReq):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        if not (body.title.strip() or body.content.strip()):
            raise HTTPException(status_code=400, detail="标题与内容不能同时为空")
        merged = studio.update_lorebook(pid, [body.model_dump()], merge=True) or []
        return {"project_id": pid, "total": len(merged), "entries": merged}

    @router.post("/projects/{pid}/lorebook/rebuild")
    def rebuild_project_lorebook(pid: str):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        merged = studio.rebuild_lorebook(pid) or []
        return {"project_id": pid, "total": len(merged), "entries": merged}

    @router.post("/episodes/{eid}/writers-room/export-script")
    def export_episode_h3_script(eid: str, body: ExportScriptReq | None = None):
        """一键将本集编剧室定稿（或既有分镜）编译为可执行 MiniMax-H3 Python 制片脚本。"""
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        req_b = body or ExportScriptReq()
        previous, _ = studio.episode_history(proj["id"], eid)
        inferred_num = len(previous) + 1
        ep_num = max(1, int(req_b.episode_num or inferred_num))
        chars = studio.list_characters(proj["id"])
        wr_doc = ep.get("writers_room_report") if isinstance(ep.get("writers_room_report"), dict) else {}

        shots = studio.list_shots(eid)
        if shots:
            wr_doc = {
                **wr_doc,
                "episode_title": ep.get("title") or wr_doc.get("episode_title") or f"第{ep_num}集",
                "logline": wr_doc.get("logline") or (ep.get("story_text") or "")[:120],
                "director_spec": _current_director(wr_doc, shots, proj.get("style") or ""),
            }
        elif wr_doc.get("applied_shot_ids") or not (
            (wr_doc.get("literary_script") or {}).get("scenes") or (wr_doc.get("director_spec") or {}).get("h3_scenes")
        ):
            raise HTTPException(status_code=400, detail="本集没有可导出的有效分镜")

        # 自动查找同项目最新一集模板脚本复用角色定妆照与声纹
        prod_dir = srv.root / "scripts" / "productions"
        tpl_path: Path | None = None
        if prod_dir.is_dir():
            cands = sorted(prod_dir.glob(f"render_{proj['slug']}_ep*_h3.py"))
            if cands:
                tpl_path = cands[-1]

        out_path = (prod_dir / f"render_{proj['slug']}_ep{ep_num:02d}_h3.py") if req_b.save_to_disk else None
        try:
            code, saved = lb_mod.export_h3_production_script(
                wr_doc,
                project_slug=proj["slug"],
                project_name=proj["name"],
                episode_num=ep_num,
                characters=chars,
                out_path=out_path,
                template_script_path=tpl_path,
                aspect=(req_b.aspect or ep.get("aspect") or proj.get("aspect") or "vertical"),
                shot_granularity=req_b.shot_granularity,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"导出 H3 制片脚本失败: {exc}") from exc

        scene_cnt = len((wr_doc.get("director_spec") or {}).get("h3_scenes")
                        or (wr_doc.get("literary_script") or {}).get("scenes") or [])
        return {
            "filename": f"render_{proj['slug']}_ep{ep_num:02d}_h3.py",
            "episode_num": ep_num,
            "scene_count": scene_cnt,
            "saved_path": str(saved) if saved else "",
            "script_code": code,
        }
