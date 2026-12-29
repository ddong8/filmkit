"""演播台批量生产、首尾帧串联、单镜对口型、批量超分与重启自动续跑路由模块（v6.2.1 从 studio_api.py 拆分独立）。"""
from __future__ import annotations

import json as _json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from filmkit.pipeline.vlm_qc import is_qc_failed_source
from filmkit.serve import engines
from filmkit.serve.studio_schemas import (
    BatchAnimateReq,
    BatchGenerateReq,
    BatchUpscaleReq,
    ProjectBatchAnimateReq,
)
from filmkit.serve.studio_store import StudioStore, normalize_qc_fail_policy, studio_voice


def register_batch_ops_routes(
    router: APIRouter,
    srv: Any,
    studio: StudioStore,
    helpers: dict[str, Any],
) -> tuple[Any, Any, Any]:
    """注册批量生图/转动态/跨集连拍/批量超分/单镜对口型与跨副本批量取消路由，返回 (batch_coord, batch_animate_episode, batch_upscale_episode)。"""
    _guard_qc_failed_shots = helpers["_guard_qc_failed_shots"]
    _append_continuity_hint = helpers["_append_continuity_hint"]
    _is_comfy_ready = helpers["_is_comfy_ready"]
    _maybe_capture_voice_anchor = helpers["_maybe_capture_voice_anchor"]
    _resolve_h3_worker_hosts = helpers["_resolve_h3_worker_hosts"]
    _resolve_shot_cast_refs = helpers["_resolve_shot_cast_refs"]
    _resolve_shot_engine_for = helpers["_resolve_shot_engine_for"]
    _resolve_shot_scene_and_last_frame = helpers["_resolve_shot_scene_and_last_frame"]
    _resolve_worker_hosts = helpers["_resolve_worker_hosts"]
    _save_preview = helpers["_save_preview"]
    _with_compute_channel = helpers["_with_compute_channel"]

    # ---------- Short-Drama Production Tools (首尾帧串联 / 单镜对口型 / 并发批量生图与批量 I2V) ----------
    from filmkit.serve.batch_coordinator import BatchCoordinator

    batch_coord = BatchCoordinator(studio, getattr(srv, "log", lambda *a, **k: None))
    batch_guards = batch_coord.guards
    batch_lock = batch_coord.lock

    def _load_persisted_batches(kind: str) -> dict[str, dict[str, Any]]:
        return batch_coord.load_persisted(kind)

    def _begin_batch(kind, key, state):
        batch_coord.begin(kind, key, state)

    def _persist_batch(kind: str, key: str, st_obj: dict[str, Any]) -> None:
        batch_coord.persist(kind, key, st_obj)

    def _fail_batch_startup(kind: str, key: str, state: dict[str, Any], exc: BaseException) -> None:
        """拿锁后、后台线程启动前发生异常时，立刻回落 running=False 并释放锁，防止永久 409 死锁。"""
        batch_coord.fail_startup(kind, key, state, exc)

    def _start_batch_thread(
        kind: str,
        key: str,
        state: dict[str, Any],
        fn_name: str,
        body: Any,
        target: Any,
    ) -> None:
        try:
            _track_resume(state, fn_name, body)
            _persist_batch(kind, key, state)
            threading.Thread(target=target, daemon=True).start()
        except BaseException as exc:
            _fail_batch_startup(kind, key, state, exc)
            raise

    batch_jobs: dict[str, dict[str, Any]] = _load_persisted_batches("episode")
    resume_file = srv.root / ".filmkit_serve" / "batch_resume.json"

    def _track_resume(state: dict[str, Any], fn_name: str, body: Any) -> None:
        """记下怎么重新发起这个批量：filmkit 更新重启后自动续跑（已完成的分镜会被跳过）。"""
        state["resume"] = {"fn": fn_name, "body": body.model_dump() if body is not None else {}}

    def _extract_prev_frame_for_shot(shot: dict[str, Any], ep: dict[str, Any], proj: dict[str, Any]) -> tuple[dict[str, Any], str]:
        import shutil
        from filmkit import video as vid

        all_shots = studio.list_shots(ep["id"])
        idx = next((i for i, s in enumerate(all_shots) if s["id"] == shot["id"]), -1)
        if idx <= 0:
            raise HTTPException(status_code=400, detail="第 1 镜没有上一镜，无法提取上一镜尾帧")
        prev_shot = all_shots[idx - 1]
        prev_cand = prev_shot.get("active_candidate")
        if not prev_cand or not prev_cand.get("path"):
            raise HTTPException(status_code=400, detail=f"第 {prev_shot['sort_order']} 镜尚无素材，请先生成上一镜")
        if is_qc_failed_source(prev_cand.get("source")) and normalize_qc_fail_policy(studio.get_settings().get("qc_fail_policy")) != "warn":
            raise HTTPException(status_code=400, detail="上一镜未通过质检或待复核，请先改选素材再提取尾帧")
        src = (srv.root / prev_cand["path"].lstrip("/")).resolve()
        if not src.is_file():
            raise HTTPException(status_code=404, detail="上一镜素材文件不存在")

        rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_linkprev_{uuid.uuid4().hex[:6]}.jpg"
        dst = (srv.root / rel).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        if prev_cand.get("kind") in ("clip", "video"):
            ffmpeg = vid.find_ffmpeg(None)
            vid.extract_last_frame(ffmpeg, src, dst, trim_start=prev_shot.get("trim_start") or 0,
                                   trim_end=prev_shot.get("trim_end") or 0)
        else:
            shutil.copyfile(src, dst)
        updated = studio.add_shot_candidate(shot["id"], path=rel, kind="image", source="prev_last_frame")
        return updated, rel

    @router.post("/shots/{sid}/use-prev-last-frame")
    def use_prev_last_frame(sid: str):
        """提取上一镜（视频尾帧或静帧）作为本镜首帧候选，确保相邻镜头人物站位、光影与服装连续。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        updated, rel = _extract_prev_frame_for_shot(shot, ep, proj)
        return {"shot": updated, "url": f"/api/assets?path={rel}"}

    @router.post("/shots/{sid}/lipsync")
    async def lipsync_shot(sid: str):
        """单镜音画对口型 (InfiniteTalk V2V): 自动合成该镜情感配音并驱动近景嘴型动作。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        text = (shot.get("dialogue") or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="该分镜没有台词，无法执行对口型")
        active = shot.get("active_candidate")
        if not active or not active.get("path"):
            raise HTTPException(status_code=400, detail="该分镜尚未生成画面，请先生成画面再执行对口型")

        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"])
        st = studio.get_settings()
        chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
        speaker, _ = engines._split_dialogue_speaker(text, shot.get("cast"))
        c_info = chars.get(speaker) or {}
        voice = c_info.get("voice") or "zh-CN-YunxiNeural"
        rate = c_info.get("rate") or "+0%"
        pitch = c_info.get("pitch") or "+0Hz"
        voice_ref_abs = studio_voice(srv.root, c_info)

        # 复用已有试听音频或现合成一条配音
        audio_rel = (shot.get("tts_preview_path") or "").strip()
        audio_abs = (srv.root / audio_rel.lstrip("/")).resolve() if audio_rel else None
        if not audio_abs or not audio_abs.is_file():
            audio_rel = f"assets/{proj['slug']}_{ep['slug']}/tts_{sid}_{uuid.uuid4().hex[:6]}.mp3"
            audio_abs = (srv.root / audio_rel).resolve()
            await engines.synth_preview_tts(
                text, voice, audio_abs, rate=rate, pitch=pitch, settings=st,
                voice_ref_path=voice_ref_abs, voice_ref_text=c_info.get("voice_ref_text") or "",
                emotion=shot.get("acting") or "",
            )
            _save_preview(shot, audio_rel)

        src_media = (srv.root / active["path"].lstrip("/")).resolve()
        out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{shot['sort_order']:02d}_lipsync_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / out_rel).resolve()
        t0 = time.time()
        try:
            _, source = await __import__("asyncio").to_thread(
                engines.lipsync_shot_video,
                src_media,
                audio_abs,
                ep["aspect"],
                st,
                out_abs,
                is_image=(active.get("kind") != "clip"),
                seed=1000 + int(shot.get("sort_order") or 1),
                speaker=speaker,
                speaker_look=(c_info.get("look") or "").strip(),
            )
        except Exception as e:
            studio.record_usage(
                action="shot_lipsync", engine="infinitetalk", target_id=sid,
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=str(e))

        if is_qc_failed_source(active.get("source")):
            source += "+pending!"
        studio.record_usage(
            action="shot_lipsync", engine="infinitetalk", model=source, target_id=sid,
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.12,
        )
        updated = studio.add_shot_candidate(sid, path=out_rel, kind="clip", source=source)
        return {"shot": updated, "source": source, "url": f"/api/assets?path={out_rel}"}

    @router.get("/episodes/{eid}/batch-status")
    def get_batch_status(eid: str):
        with batch_lock:
            st = dict(studio.get_batch_job(f"episode:{eid}") or {"running": False, "mode": "", "total": 0, "done": 0, "succeeded": 0, "failed": 0, "errors": []})
        return {"batch": st}

    @router.post("/episodes/{eid}/batch-cancel")
    def cancel_episode_batch(eid: str):
        """跨副本安全取消当前剧集正在运行的批量任务。"""
        updated = batch_coord.request_cancel("episode", eid)
        if not updated:
            return {"ok": True, "canceled": False, "batch": None}
        return {"ok": True, "canceled": True, "batch": updated}

    @router.post("/projects/{pid}/batch-cancel")
    def cancel_project_batch(pid: str):
        """跨副本安全取消当前项目正在运行的跨集连拍任务。"""
        updated = batch_coord.request_cancel("project", pid)
        if not updated:
            return {"ok": True, "canceled": False, "batch": None}
        return {"ok": True, "canceled": True, "batch": updated}

    def _enforce_script_approval_gate(eid: str) -> None:
        st_cfg = studio.get_settings()
        if not bool(st_cfg.get("require_script_approval_before_shoot", False)):
            return
        if not studio.is_script_approved_fresh(eid):
            raise HTTPException(
                status_code=409,
                detail="已启用开拍前剧本审定门禁：请先在「前期剧情审定」面板完成审稿并点击「审定通过」解锁开拍（若刚改过剧本/分镜需重新审定）",
            )

    @router.post("/episodes/{eid}/batch-generate")
    def batch_generate_episode(eid: str, body: BatchGenerateReq):
        """后台并发批量为全集缺失画面的分镜生成首帧剧照，不阻塞页面。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _enforce_script_approval_gate(eid)
        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            shots = studio.list_shots(eid)
            targets = [s for s in shots if body.force or not s.get("active_candidate")]
            state = {
                "running": True,
                "mode": "generate",
                "total": len(targets),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not targets:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": batch_jobs[eid]}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
            st_cfg = studio.get_settings()
            workers = max(1, min(4, int(body.max_workers or 3)))
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _gen_one(s: dict[str, Any]):
            if batch_coord.is_canceled("episode", eid):
                raise RuntimeError("已收到取消指令，跳过剩余分镜")
            scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(s, proj)
            ref_paths: list[Path] = []
            if scene_ref_abs:
                ref_paths.append(scene_ref_abs)
            for name in (s.get("cast") or []):
                if name in chars and chars[name].get("reference_path"):
                    rp = (srv.root / chars[name]["reference_path"]).resolve()
                    if rp.is_file() and rp not in ref_paths:
                        ref_paths.append(rp)
            full_prompt = engines.compose_studio_prompt(proj.get("style", ""), s)
            if not full_prompt:
                raise RuntimeError(f"第 {s['sort_order']} 镜缺少提示词 Prompt")
            rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{s['sort_order']:02d}_batch_{uuid.uuid4().hex[:6]}.png"
            target = (srv.root / rel).resolve()
            _, source = engines.generate_image_asset(full_prompt, ep["aspect"], ref_paths, st_cfg, target)
            studio.add_shot_candidate(s["id"], path=rel, kind="image", source=source)

        def _runner():
            try:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futs = {pool.submit(_gen_one, s): s for s in targets}
                    for fut in as_completed(futs):
                        s = futs[fut]
                        with batch_lock:
                            state["done"] += 1
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            fut.result()
                            with batch_lock:
                                state["succeeded"] += 1
                                _persist_batch("episode", eid, state)
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                _persist_batch("episode", eid, state)
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_generate_episode", body, _runner)
        return {"batch": dict(state)}

    @router.post("/episodes/{eid}/batch-animate")
    def batch_animate_episode(eid: str, body: BatchAnimateReq):
        """后台批量将全集分镜转为动态视频 (I2V)：商业网关支持并发加速；开启首尾帧衔接或单卡 ComfyUI 时自动顺序抽尾帧串联。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        _enforce_script_approval_gate(eid)
        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            shots = studio.list_shots(eid)
            from filmkit.pipeline.vlm_qc import is_qc_failed_source

            wanted_ids = {str(x).strip() for x in (body.shot_ids or []) if str(x).strip()}
            if body.only_qc_failed:
                targets = [
                    s for s in shots
                    if (s.get("active_candidate") and is_qc_failed_source(s["active_candidate"].get("source")))
                ]
            elif wanted_ids:
                targets = [s for s in shots if str(s["id"]) in wanted_ids]
            else:
                targets = [
                    s for s in shots
                    if body.force or not (s.get("active_candidate") and s["active_candidate"].get("kind") == "clip")
                ]
            state = {
                "running": True,
                "mode": "animate",
                "total": len(targets),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not targets:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": batch_jobs[eid]}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
            bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
            has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
            st_cfg = studio.get_settings()
            i2v_engine = (st_cfg.get("video_i2v_engine") or "comfy_h3").strip()
            comfy_ready_cache: list[bool | None] = [None]
            resolved_engines: dict[str, str] = {}
            for _s in targets:
                _dial = (_s.get("dialogue") or "").strip()
                _spk, _ = engines._split_dialogue_speaker(_dial, _s.get("cast"))
                _crefs, _ = _resolve_shot_cast_refs(_s, chars, _spk)
                resolved_engines[_s["id"]] = _resolve_shot_engine_for(
                    _s, proj, st_cfg,
                    has_cast_refs=bool(_crefs),
                    has_dialogue=bool(_dial),
                    comfy_ready_cache=comfy_ready_cache,
                )
            all_cloud = bool(targets) and all(e in ("openai_compat", "gemini_omni") for e in resolved_engines.values())
            any_cloud = any(e in ("openai_compat", "gemini_omni") for e in resolved_engines.values())
            any_comfy = any(e in ("comfy_h3", "comfy_ltx25", "comfy_wan22") for e in resolved_engines.values())
            is_cloud_api = all_cloud
            # Gemini Omni / 火山方舟等云端 API 仅在存在显式 link_prev 时才串行衔接上一镜尾帧，否则启用并发提速
            has_explicit_link = any(bool(s.get("link_prev")) for s in targets)
            use_chain = (
                (has_explicit_link and (st_cfg.get("gemini_omni_task") or "auto") == "image_to_video")
                if all(e == "gemini_omni" for e in resolved_engines.values())
                else (bool(body.chain_frames) and has_explicit_link)
            )
            comfy_workers = _resolve_h3_worker_hosts(st_cfg) if any_comfy else []
            use_dual_comfy_h3 = any_comfy and (not any_cloud) and (not use_chain) and len(comfy_workers) >= 2
            use_mixed_parallel = any_comfy and any_cloud and (not use_chain)
            omni_conc = max(1, min(4, int(st_cfg.get("gemini_omni_concurrency") or body.max_workers or 3)))
            cloud_workers = omni_conc if any(e == "gemini_omni" for e in resolved_engines.values()) else max(1, min(3, int(body.max_workers or 3)))
            workers = (
                len(comfy_workers)
                if use_dual_comfy_h3
                else (1 if (use_chain or not is_cloud_api) else cloud_workers)
            )
            use_cloud_multishot = (
                bool(targets)
                and all(e == "openai_compat" for e in resolved_engines.values())
                and bool(st_cfg.get("multi_shot_enabled", True))
                and len(targets) >= 2
            )
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _anim_one(s: dict[str, Any], host_override: str | None = None) -> tuple[str, Path, str]:
            fresh = studio.get_shot(s["id"]) or s
            if (use_chain and body.chain_frames and fresh.get("link_prev")) and fresh["sort_order"] > 1:
                try:
                    fresh, _ = _extract_prev_frame_for_shot(fresh, ep, proj)
                except Exception:
                    pass
            dial = (fresh.get("dialogue") or "").strip()
            spk_name, _ = engines._split_dialogue_speaker(dial, fresh.get("cast"))
            spk_char = chars.get(spk_name)
            voice_ref_abs = studio_voice(srv.root, spk_char, shot_id=fresh["id"])
            scene_ref_abs, last_frame_abs = _resolve_shot_scene_and_last_frame(fresh, proj)
            cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(fresh, chars, spk_name)
            active = fresh.get("active_candidate")
            img_cand = active if (active and active.get("kind") == "image") else next(
                (c for c in reversed(fresh.get("candidates") or []) if c.get("kind") == "image"), None
            )
            st_exec = _with_compute_channel(st_cfg)
            shot_eng = _resolve_shot_engine_for(
                fresh, proj, st_exec,
                has_cast_refs=bool(cast_ref_paths),
                has_dialogue=bool(dial),
                host_override=host_override,
                comfy_ready_cache=comfy_ready_cache,
            )
            st_exec["video_i2v_engine"] = shot_eng
            st_exec["project_slug"] = proj.get("slug") or ""
            st_exec["style_base"] = proj.get("style") or ""
            src_img: Path | None = (srv.root / img_cand["path"].lstrip("/")).resolve() if (img_cand and img_cand.get("path")) else None
            if not src_img or not src_img.is_file():
                if not (
                    (shot_eng == "gemini_omni" and (cast_ref_paths or scene_ref_abs))
                    or engines.is_volc_ark_video_settings(st_exec)
                ):
                    raise RuntimeError(f"第 {fresh['sort_order']} 镜缺少静态首帧图，请先批量生图（或在 Gemini Omni / 火山方舟模式下直接转动态）")
                src_img = None
            full_prompt = _append_continuity_hint(
                engines.compose_studio_prompt(proj.get("style", ""), fresh),
                studio,
                proj["id"],
            )
            cast_set = set(fresh.get("cast") or [])
            shot_char_loras = [
                c for c in chars.values()
                if c.get("lora_status") == "ready" and c.get("lora_path") and (not cast_set or c["name"] in cast_set)
            ]
            out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{fresh['sort_order']:02d}_bi2v_{uuid.uuid4().hex[:6]}.mp4"
            out_abs = (srv.root / out_rel).resolve()
            # 阶段一严格只出原分辨率原生音画（不逐镜切换 SeedVR2）；若已确认剧情则阶段二集中多路并发超分
            t_shot = time.time()
            dur_s = float(fresh.get("duration") or 4.0)
            _, source = engines.animate_shot_i2v(
                src_img, full_prompt, ep["aspect"], dur_s, engines.shot_settings(st_exec, fresh), out_abs,
                dialogue=dial,
                acting=fresh.get("acting") or "",
                speaker_info=spk_char,
                other_cast=fresh.get("cast") or [],
                sfx=fresh.get("sfx") or "",
                voice_space=fresh.get("voice_space") or "",
                preset=proj.get("preset") or "chinese_viral_skit",
                motion=fresh.get("motion") or "",
                has_bgm=has_bgm,
                upscale=False,
                voice_ref_path=voice_ref_abs,
                ref_image_paths=cast_ref_paths,
                ref_image_labels=cast_ref_labels,
                scene_ref_path=scene_ref_abs,
                last_frame_path=last_frame_abs,
                comfy_host=host_override,
                shot_scale=fresh.get("shot_scale") or "",
                character_loras=shot_char_loras,
            )
            _maybe_capture_voice_anchor(fresh, out_abs, source, proj, chars, st_cfg)
            studio.add_shot_candidate(fresh["id"], path=out_rel, kind="clip", source=source)
            est_c = round(0.072 * max(3.0, min(15.0, dur_s)), 3) if shot_eng == "gemini_omni" else (0.08 if "volc_ark" in source else 0.12)
            studio.record_usage(
                action="shot_i2v", engine=source.split(":")[0], model=source, target_id=fresh["id"],
                project_id=proj["id"], episode_id=eid,
                duration_ms=int((time.time() - t_shot) * 1000), status="ok", est_cost_usd=est_c,
                detail=f"batch #{fresh['sort_order']}",
            )
            return fresh["id"], out_abs, source

        def _anim_multishot_group(group: list[dict[str, Any]]) -> list[tuple[dict[str, Any], Path, str]]:
            """将同场景多镜打包交给 Seedance 2.0/2.5 或 Kling 3.0 一次生成连续视频，再自动按时长比例切分回写各分镜。"""
            from filmkit import video as vid

            first = studio.get_shot(group[0]["id"]) or group[0]
            scene_ref_abs, _ = _resolve_shot_scene_and_last_frame(first, proj)
            cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(first, chars, "")
            active = first.get("active_candidate")
            img_cand = active if (active and active.get("kind") == "image") else next(
                (c for c in reversed(first.get("candidates") or []) if c.get("kind") == "image"), None
            )
            src_img: Path | None = (
                (srv.root / img_cand["path"].lstrip("/")).resolve()
                if (img_cand and img_cand.get("path")) else None
            )
            if src_img and not src_img.is_file():
                src_img = None
            seg_payloads = []
            for seg in group:
                fr = studio.get_shot(seg["id"]) or seg
                seg_payloads.append({
                    "duration": float(fr.get("duration") or 4.0),
                    "prompt": engines.compose_studio_prompt(proj.get("style", ""), fr),
                    "dialogue": (fr.get("dialogue") or "").strip(),
                    "acting": fr.get("acting") or "",
                    "sfx": fr.get("sfx") or "",
                    "motion": fr.get("motion") or "",
                    "shot_scale": fr.get("shot_scale") or "",
                    "camera_angle": fr.get("camera_angle") or "",
                    "cast": fr.get("cast") or [],
                    "must_show_events": fr.get("must_show_events") or [],
                })
            total_dur = sum(x["duration"] for x in seg_payloads)
            ms_rel = f"assets/{proj['slug']}_{ep['slug']}/ms_{first['sort_order']:02d}_{len(group)}_{uuid.uuid4().hex[:6]}.mp4"
            ms_abs = (srv.root / ms_rel).resolve()
            st_exec = _with_compute_channel(st_cfg)
            t_ms = time.time()
            _, source = engines.animate_shot_i2v(
                src_img, seg_payloads[0]["prompt"], ep["aspect"], total_dur, st_exec, ms_abs,
                preset=proj.get("preset") or "chinese_viral_skit",
                has_bgm=has_bgm,
                upscale=False,
                ref_image_paths=cast_ref_paths,
                ref_image_labels=cast_ref_labels,
                scene_ref_path=scene_ref_abs,
                multi_shot_segments=seg_payloads,
                shot_scale=first.get("shot_scale") or "",
            )
            ff = vid.find_ffmpeg(None)
            fp = vid.find_ffprobe(ff)
            slice_rels = [
                f"assets/{proj['slug']}_{ep['slug']}/shot_{seg['sort_order']:02d}_ms_{uuid.uuid4().hex[:6]}.mp4"
                for seg in group
            ]
            slice_abs = [(srv.root / r).resolve() for r in slice_rels]
            try:
                vid.split_multishot_clip(
                    ff, ms_abs, [x["duration"] for x in seg_payloads], slice_abs, ffprobe=fp,
                )
            finally:
                ms_abs.unlink(missing_ok=True)
            results: list[tuple[dict[str, Any], Path, str]] = []
            # 同场镜头的道具可能相似，只允许本镜切片证明本镜的必达动作。
            source_tags = [
                engines.verify_required_actions(
                    clip, f"{source}+ms{len(group)}", engines.shot_settings(st_exec, payload),
                    prompt=payload["prompt"], preset=proj.get("preset") or "chinese_viral_skit",
                )[1]
                for clip, payload in zip(slice_abs, seg_payloads)
            ]
            per_ms_ms = int(((time.time() - t_ms) * 1000) / max(1, len(group)))
            for seg, rel_p, abs_p, src_tagged in zip(group, slice_rels, slice_abs, source_tags):
                studio.add_shot_candidate(seg["id"], path=rel_p, kind="clip", source=src_tagged)
                studio.record_usage(
                    action="shot_i2v", engine=source.split(":")[0], model=src_tagged, target_id=seg["id"],
                    project_id=proj["id"], episode_id=eid,
                    duration_ms=per_ms_ms, status="ok", est_cost_usd=0.06,
                    detail=f"multishot #{seg['sort_order']}",
                )
                results.append((seg, abs_p, src_tagged))
            return results

        def _runner():
            try:
                if use_cloud_multishot:
                    from filmkit.serve.engine_adapters.volc_ark import group_shots_for_multishot

                    m_low = str(st_cfg.get("video_api_model") or "").strip().lower()
                    ms_max_dur = 30.0 if ("2-5" in m_low or "2.5" in m_low) else 15.0
                    ms_max_cuts = 6 if "kling" in m_low else 4
                    groups = group_shots_for_multishot(targets, max_duration=ms_max_dur, max_cuts=ms_max_cuts)
                    for grp in groups:
                        if len(grp) >= 2:
                            with batch_lock:
                                state["current_shot"] = grp[0]["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                grp_out = _anim_multishot_group(grp)
                                with batch_lock:
                                    state["succeeded"] += len(grp_out)
                                    state["done"] += len(grp_out)
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                                continue
                            except Exception:
                                # 多镜打包偶发受网关限制时无缝降级逐镜单出，绝不阻塞全集渲染
                                pass
                        for s in grp:
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s)
                                with batch_lock:
                                    state["succeeded"] += 1
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                            finally:
                                with batch_lock:
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                elif use_mixed_parallel:
                    # 混排模式：云端镜头并发池与本地 ComfyUI (H3 / LTX-2.5 / Wan 2.2) 队列同时并行，互不阻塞
                    cloud_targets = [s for s in targets if resolved_engines.get(s["id"]) not in ("comfy_h3", "comfy_ltx25", "comfy_wan22")]
                    comfy_targets = [s for s in targets if resolved_engines.get(s["id"]) in ("comfy_h3", "comfy_ltx25", "comfy_wan22")]
                    with batch_lock:
                        state["workers"] = min(len(cloud_targets), cloud_workers) + max(1, len(comfy_workers))

                    def _run_cloud_one(s: dict[str, Any]):
                        if batch_coord.is_canceled("episode", eid):
                            return
                        try:
                            _anim_one(s)
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)

                    def _run_comfy_seq():
                        host_use = comfy_workers[0] if comfy_workers else None
                        for s in comfy_targets:
                            if batch_coord.is_canceled("episode", eid):
                                break
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s, host_override=host_use)
                                with batch_lock:
                                    state["succeeded"] += 1
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                            finally:
                                with batch_lock:
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)

                    with ThreadPoolExecutor(max_workers=max(1, cloud_workers) + 1) as mix_pool:
                        futs = [mix_pool.submit(_run_cloud_one, s) for s in cloud_targets]
                        if comfy_targets:
                            futs.append(mix_pool.submit(_run_comfy_seq))
                        for fut in as_completed(futs):
                            fut.result()
                elif use_dual_comfy_h3:
                    # 提速档 A：同集非首尾帧串联场景下，把分镜分发到多路 ComfyUI Worker（8188 + 8189）并发跑 H3，OOM 时 W2 自动退回 W1
                    import queue as _q
                    active_hosts = comfy_workers[:max(1, len(targets))]
                    with batch_lock:
                        state["workers"] = len(active_hosts)
                    shot_q: _q.Queue[dict[str, Any]] = _q.Queue()
                    for s in targets:
                        shot_q.put(s)
                    w2_disabled = threading.Event()
                    h3_done_ev = threading.Event()
                    aux_inflight = {"count": 0}
                    aux_cond = threading.Condition()

                    def _h3_worker(wi: int, host_url: str):
                        if wi > 0:
                            h3_done_ev.wait(timeout=6.0)
                        while True:
                            if wi > 0 and w2_disabled.is_set():
                                return
                            try:
                                s = shot_q.get_nowait()
                            except _q.Empty:
                                if wi == 0:
                                    # 等待仍在运行的副 worker 结束或 OOM 放回任务，杜绝回退丢镜竞态
                                    with aux_cond:
                                        if aux_inflight["count"] > 0:
                                            aux_cond.wait(timeout=1.0)
                                            continue
                                h3_done_ev.set()
                                return
                            if wi > 0:
                                with aux_cond:
                                    aux_inflight["count"] += 1
                            with batch_lock:
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                _anim_one(s, host_override=host_url)
                                with batch_lock:
                                    state["succeeded"] += 1
                                    state["done"] += 1
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                            except Exception as e:
                                if wi > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                                    w2_disabled.set()
                                    shot_q.put(s)
                                    return
                                with batch_lock:
                                    state["failed"] += 1
                                    state["done"] += 1
                                    if len(state["errors"]) < 100:
                                        state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                    state["updated_at"] = time.time()
                                    _persist_batch("episode", eid, state)
                            finally:
                                if wi > 0:
                                    with aux_cond:
                                        aux_inflight["count"] = max(0, aux_inflight["count"] - 1)
                                        aux_cond.notify_all()

                    with ThreadPoolExecutor(max_workers=len(active_hosts)) as pool:
                        futs = [pool.submit(_h3_worker, wi, h) for wi, h in enumerate(active_hosts)]
                        for fut in as_completed(futs):
                            fut.result()
                elif workers == 1:
                    for s in targets:
                        with batch_lock:
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            _anim_one(s)
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)
                else:
                    with ThreadPoolExecutor(max_workers=workers) as pool:
                        futs = {pool.submit(_anim_one, s): s for s in targets}
                        for fut in as_completed(futs):
                            s = futs[fut]
                            with batch_lock:
                                state["done"] += 1
                                state["current_shot"] = s["sort_order"]
                                state["updated_at"] = time.time()
                            try:
                                fut.result()
                                with batch_lock:
                                    state["succeeded"] += 1
                                    _persist_batch("episode", eid, state)
                            except Exception as e:
                                with batch_lock:
                                    state["failed"] += 1
                                    state["errors"].append(f"#{s['sort_order']}: {str(e)[:120]}")
                                    _persist_batch("episode", eid, state)

            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_animate_episode", body, _runner)
        return {"batch": dict(state)}

    project_batch_jobs: dict[str, dict[str, Any]] = _load_persisted_batches("project")

    @router.get("/projects/{pid}/batch-animate-status")
    def get_project_batch_animate_status(pid: str):
        with batch_lock:
            st = dict(studio.get_batch_job(f"project:{pid}") or {
                "running": False, "mode": "", "workers": 1,
                "total_episodes": 0, "done_episodes": 0,
                "total_shots": 0, "done_shots": 0,
                "succeeded": 0, "failed": 0, "errors": [],
            })
        return {"batch": st}

    @router.post("/projects/{pid}/batch-animate-episodes")
    def batch_animate_project_episodes(pid: str, body: ProjectBatchAnimateReq | None = None):
        """提速档 A：跨集双路并发 H3（大显存 G4 96GB / A100 80GB 将不同剧集分配到 W1(8188) + W2(8189) 同时跑，每集内保持首尾帧衔接与声纹锁，OOM 自动退回单路）。"""
        import queue as _q
        from concurrent.futures import ThreadPoolExecutor, as_completed

        proj = studio.get_project(pid)
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        all_eps = studio.list_episodes(pid)
        wanted = set(body.episode_ids) if (body and body.episode_ids) else set()
        target_eps = [e for e in all_eps if (not wanted or e["id"] in wanted)]
        if not target_eps:
            raise HTTPException(status_code=400, detail="没有可执行的剧集")

        force = bool(body and body.force)
        chain_frames = bool(body and body.chain_frames)
        st_cfg = studio.get_settings()
        i2v_engine = (st_cfg.get("video_i2v_engine") or "comfy_h3").strip()
        chars_init = {c["name"]: c for c in studio.list_characters(proj["id"])}
        comfy_ready_cache: list[bool | None] = [None]

        ep_plans: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
        total_shots = 0
        planned_engines: list[str] = []
        for ep in target_eps:
            _enforce_script_approval_gate(ep["id"])
            shots = studio.list_shots(ep["id"])
            todo = [
                s for s in shots
                if force or not (s.get("active_candidate") and s["active_candidate"].get("kind") == "clip")
            ]
            if todo:
                ep_plans.append((ep, todo))
                total_shots += len(todo)
                for _s in todo:
                    _d = (_s.get("dialogue") or "").strip()
                    _sp, _ = engines._split_dialogue_speaker(_d, _s.get("cast"))
                    _cr, _ = _resolve_shot_cast_refs(_s, chars_init, _sp)
                    planned_engines.append(_resolve_shot_engine_for(
                        _s, proj, st_cfg,
                        has_cast_refs=bool(_cr),
                        has_dialogue=bool(_d),
                        comfy_ready_cache=comfy_ready_cache,
                    ))

        all_cloud = bool(planned_engines) and all(e in ("openai_compat", "gemini_omni") for e in planned_engines)
        is_cloud_api = all_cloud or i2v_engine in ("openai_compat", "gemini_omni")
        omni_conc = max(1, min(4, int(st_cfg.get("gemini_omni_concurrency") or 3)))
        worker_hosts = (
            [""] * (omni_conc if (i2v_engine == "gemini_omni" or any(e == "gemini_omni" for e in planned_engines)) else 2)
            if is_cloud_api
            else _resolve_h3_worker_hosts(st_cfg)
        )
        if not worker_hosts and ep_plans:
            raise HTTPException(status_code=400, detail="尚未配置或启动 ComfyUI 云算力")
        active_hosts = (worker_hosts or [""])[:max(1, len(target_eps))]

        with batch_lock:
            cur = studio.get_batch_job(f"project:{pid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该项目已有跨集批量任务正在运行")
            state: dict[str, Any] = {
                "running": bool(ep_plans),
                "mode": "project_animate",
                "workers": len(active_hosts),
                "total_episodes": len(ep_plans),
                "done_episodes": 0,
                "total_shots": total_shots,
                "done_shots": 0,
                "succeeded": 0,
                "failed": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("project", pid, state)
            project_batch_jobs[pid] = state

        if not ep_plans:
            return {"batch": dict(state)}

        try:
            ep_q: _q.Queue[tuple[dict[str, Any], list[dict[str, Any]]]] = _q.Queue()
            for plan in ep_plans:
                ep_q.put(plan)
            w2_disabled = threading.Event()
            ep_done_ev = threading.Event()
            chars_lock = threading.Lock()
        except BaseException as exc:
            _fail_batch_startup("project", pid, state, exc)
            raise

        def _ep_worker(wi: int, host_url: str):
            if wi > 0:
                ep_done_ev.wait(timeout=6.0)
            while True:
                if wi > 0 and w2_disabled.is_set():
                    return
                try:
                    ep, todo = ep_q.get_nowait()
                except _q.Empty:
                    ep_done_ev.set()
                    return
                bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
                has_bgm = bool(bgm_rel and (srv.root / bgm_rel.lstrip("/")).resolve().is_file())
                remaining = list(todo)
                for idx_pos, s in enumerate(remaining):
                    if wi > 0 and w2_disabled.is_set():
                        ep_q.put((ep, remaining[idx_pos:]))
                        return
                    try:
                        fresh = studio.get_shot(s["id"]) or s
                        if (chain_frames and fresh.get("link_prev")) and fresh["sort_order"] > 1:
                            try:
                                fresh, _ = _extract_prev_frame_for_shot(fresh, ep, proj)
                            except Exception:
                                pass
                        dial = (fresh.get("dialogue") or "").strip()
                        spk_name, _ = engines._split_dialogue_speaker(dial, fresh.get("cast"))
                        with chars_lock:
                            chars = {c["name"]: c for c in studio.list_characters(proj["id"])}
                            spk_char = chars.get(spk_name)
                        voice_ref_abs = studio_voice(srv.root, spk_char, shot_id=fresh["id"])
                        scene_ref_abs, last_frame_abs = _resolve_shot_scene_and_last_frame(fresh, proj)
                        cast_ref_paths, cast_ref_labels = _resolve_shot_cast_refs(fresh, chars, spk_name)
                        active = fresh.get("active_candidate")
                        img_cand = active if (active and active.get("kind") == "image") else next(
                            (c for c in reversed(fresh.get("candidates") or []) if c.get("kind") == "image"), None
                        )
                        st_exec = _with_compute_channel(st_cfg)
                        shot_eng = _resolve_shot_engine_for(
                            fresh, proj, st_exec,
                            has_cast_refs=bool(cast_ref_paths),
                            has_dialogue=bool(dial),
                            host_override=host_url or None,
                            comfy_ready_cache=comfy_ready_cache,
                        )
                        st_exec["video_i2v_engine"] = shot_eng
                        st_exec["project_slug"] = proj.get("slug") or ""
                        st_exec["style_base"] = proj.get("style") or ""
                        src_img: Path | None = (srv.root / img_cand["path"].lstrip("/")).resolve() if (img_cand and img_cand.get("path")) else None
                        if not src_img or not src_img.is_file():
                            if not (
                                (shot_eng == "gemini_omni" and (cast_ref_paths or scene_ref_abs))
                                or engines.is_volc_ark_video_settings(st_exec)
                            ):
                                raise RuntimeError(f"{ep['slug']} #{fresh['sort_order']} 缺少静态首帧图")
                            src_img = None
                        full_prompt = _append_continuity_hint(
                            engines.compose_studio_prompt(proj.get("style", ""), fresh),
                            studio,
                            proj["id"],
                        )
                        cast_set = set(fresh.get("cast") or [])
                        shot_char_loras = [
                            c for c in chars.values()
                            if c.get("lora_status") == "ready" and c.get("lora_path") and (not cast_set or c["name"] in cast_set)
                        ]
                        out_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{fresh['sort_order']:02d}_bi2v_{uuid.uuid4().hex[:6]}.mp4"
                        out_abs = (srv.root / out_rel).resolve()
                        t_ps = time.time()
                        dur_ps = float(fresh.get("duration") or 4.0)
                        _, source = engines.animate_shot_i2v(
                            src_img, full_prompt, ep["aspect"], dur_ps, engines.shot_settings(st_exec, fresh), out_abs,
                            dialogue=dial,
                            acting=fresh.get("acting") or "",
                            speaker_info=spk_char,
                            other_cast=fresh.get("cast") or [],
                            sfx=fresh.get("sfx") or "",
                            voice_space=fresh.get("voice_space") or "",
                            preset=proj.get("preset") or "chinese_viral_skit",
                            motion=fresh.get("motion") or "",
                            has_bgm=has_bgm,
                            upscale=False,
                            voice_ref_path=voice_ref_abs,
                            ref_image_paths=cast_ref_paths,
                            ref_image_labels=cast_ref_labels,
                            scene_ref_path=scene_ref_abs,
                            last_frame_path=last_frame_abs,
                            comfy_host=host_url or None,
                            shot_scale=fresh.get("shot_scale") or "",
                            character_loras=shot_char_loras,
                        )
                        with chars_lock:
                            chars_latest = {c["name"]: c for c in studio.list_characters(proj["id"])}
                            _maybe_capture_voice_anchor(fresh, out_abs, source, proj, chars_latest, st_cfg)
                        studio.add_shot_candidate(fresh["id"], path=out_rel, kind="clip", source=source)
                        est_pc = round(0.072 * max(3.0, min(15.0, dur_ps)), 3) if shot_eng == "gemini_omni" else (0.08 if "volc_ark" in source else 0.12)
                        studio.record_usage(
                            action="shot_i2v", engine=source.split(":")[0], model=source, target_id=fresh["id"],
                            project_id=proj["id"], episode_id=ep["id"],
                            duration_ms=int((time.time() - t_ps) * 1000), status="ok", est_cost_usd=est_pc,
                            detail=f"project_batch {ep['slug']} #{fresh['sort_order']}",
                        )
                        with batch_lock:
                            state["succeeded"] += 1
                            state["done_shots"] += 1
                            state["updated_at"] = time.time()
                            _persist_batch("project", pid, state)
                    except Exception as e:
                        if wi > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                            w2_disabled.set()
                            ep_q.put((ep, remaining[idx_pos:]))
                            return
                        with batch_lock:
                            state["failed"] += 1
                            state["done_shots"] += 1
                            state["errors"].append(f"{ep['slug']} #{s['sort_order']}: {str(e)[:100]}")
                            state["updated_at"] = time.time()
                            _persist_batch("project", pid, state)
                with batch_lock:
                    state["done_episodes"] += 1
                    state["updated_at"] = time.time()
                    _persist_batch("project", pid, state)

        def _proj_runner():
            try:
                with ThreadPoolExecutor(max_workers=len(active_hosts)) as pool:
                    futs = [pool.submit(_ep_worker, wi, h) for wi, h in enumerate(active_hosts)]
                    for fut in as_completed(futs):
                        fut.result()
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("project", pid, state)

        _start_batch_thread("project", pid, state, "batch_animate_project_episodes", body, _proj_runner)
        return {"batch": dict(state)}

    @router.post("/episodes/{eid}/batch-upscale")
    def batch_upscale_episode(eid: str, body: BatchUpscaleReq | None = None):
        """确认剧情后的一键批量 1080P 超分入口：直接复用已选动态片段（不重新生成视频），大显存 GPU 自动双路并发超分。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from filmkit.comfy import ComfyClient

        force = bool(body.force) if body else False
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        if not ep.get("story_confirmed"):
            raise HTTPException(
                status_code=400,
                detail="请先确认本集剧情无误后再执行批量 1080P 超分（可在顶栏点击「确认剧情」）",
            )
        if not studio.media_reviewed(eid, verify_files=True):
            raise HTTPException(status_code=400, detail="选用画面已变化，请复核新画面后再超分")
        _guard_qc_failed_shots(eid, "批量 1080P 超分")
        st_cfg = studio.get_settings()
        worker_hosts = _resolve_worker_hosts(st_cfg)
        if not worker_hosts:
            raise HTTPException(status_code=400, detail="尚未配置或启动 ComfyUI 云算力，无法执行 1080P 超分")

        with batch_lock:
            cur = studio.get_batch_job(f"episode:{eid}")
            if cur and cur.get("running"):
                raise HTTPException(status_code=409, detail="该剧集已有批量任务正在运行，请等待完成")
            from filmkit import video as _vid

            ff_up = _vid.find_ffmpeg(None)
            fp_up = _vid.find_ffprobe(ff_up)
            shots = studio.list_shots(eid)
            items: list[tuple[dict[str, Any], Path, str]] = []
            skipped_already_1080p = 0
            for s in shots:
                active = s.get("active_candidate")
                if not active or not active.get("path"):
                    continue
                is_clip = (
                    active.get("kind") in ("clip", "video")
                    or Path(active["path"]).suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
                )
                if not is_clip:
                    continue
                src_tag = str(active.get("source") or "")
                if not force and ("seedvr2:" in src_tag or "flashvsr:" in src_tag):
                    continue
                clip_abs = (srv.root / active["path"].lstrip("/")).resolve()
                if not clip_abs.is_file():
                    continue
                if not force:
                    try:
                        w_c, h_c = _vid.probe_resolution(clip_abs, ff_up, fp_up)
                        if min(w_c, h_c) >= 1080:
                            skipped_already_1080p += 1
                            continue
                    except Exception:
                        pass
                items.append((s, clip_abs, src_tag))

            active_hosts = worker_hosts[:max(1, len(items))]
            state = {
                "running": True,
                "mode": "upscale",
                "total": len(items),
                "done": 0,
                "succeeded": 0,
                "failed": 0,
                "skipped_already_1080p": skipped_already_1080p,
                "workers": len(active_hosts),
                "current_shot": 0,
                "errors": [],
                "updated_at": time.time(),
            }
            _begin_batch("episode", eid, state)
            batch_jobs[eid] = state

        try:
            if not items:
                with batch_lock:
                    batch_jobs[eid]["running"] = False
                    _persist_batch("episode", eid, batch_jobs[eid])
                return {"batch": dict(batch_jobs[eid])}

            proj = studio.get_project(ep["project_id"])
            if not proj:
                raise HTTPException(status_code=404, detail="项目不存在")
        except BaseException as exc:
            _fail_batch_startup("episode", eid, state, exc)
            raise

        def _runner():
            try:
                # 若云算力已热启动但未预装当前超分权重，自动免重启热补装
                if hasattr(srv, "compute") and hasattr(srv.compute, "install_models"):
                    cst = srv.compute.get_status()
                    if cst.get("status") == "ready" and cst.get("has_control_channel"):
                        loaded_models = [str(m).lower() for m in (cst.get("models") or [])]
                        up_m = str(st_cfg.get("upscale_model") or "7b_fp16").strip().lower()
                        want_bundle = (
                            "flashvsr" if up_m.startswith("flashvsr")
                            else ("seedvr2_sharp_fp16" if "sharp" in up_m else ("seedvr2" if "int8" in up_m else "seedvr2_fp16"))
                        )
                        if want_bundle not in loaded_models and not any(
                            ("flashvsr" in m if want_bundle == "flashvsr" else "seedvr2" in m) for m in loaded_models
                        ):
                            try:
                                srv.compute.install_models(want_bundle)
                            except Exception as _he:
                                with batch_lock:
                                    state["errors"].append(f"热补装超分权重警告: {str(_he)[:100]}")
                buckets: list[list[tuple[dict[str, Any], Path, str]]] = [[] for _ in active_hosts]
                for idx_it, it in enumerate(items):
                    buckets[idx_it % len(active_hosts)].append(it)

                def _worker_fn(host_url: str, bucket: list[tuple[dict[str, Any], Path, str]]):
                    sr_client = ComfyClient(host_url, timeout=60)
                    try:
                        sr_client.free()
                    except Exception:
                        pass
                    for s, raw_abs, src_tag in bucket:
                        with batch_lock:
                            state["current_shot"] = s["sort_order"]
                            state["updated_at"] = time.time()
                        try:
                            sr_rel = f"assets/{proj['slug']}_{ep['slug']}/shot_{s['sort_order']:02d}_1080p_{uuid.uuid4().hex[:6]}.mp4"
                            t_sr = time.time()
                            sr_abs = (srv.root / sr_rel).resolve()
                            if not studio.media_reviewed(eid):
                                raise ValueError("剧情或素材已变化，停止超分")
                            _, sr_tag = engines.upscale_clip_via_seedvr2(raw_abs, st_cfg, sr_abs, client=sr_client)
                            # 保留源候选已有的 +qc/+asr/+fl 质检与锁脸标签，避免覆盖丢状态
                            src_clean = (src_tag or "clip").strip()
                            new_src = src_clean if sr_tag in src_clean else f"{src_clean}+{sr_tag}"
                            studio.add_shot_candidate(s["id"], path=sr_rel, kind="clip", source=new_src,
                                                      derived_from=s["active_candidate_id"])
                            studio.record_usage(
                                action="shot_upscale", engine=sr_tag.split(":")[0], model=sr_tag, target_id=s["id"],
                                project_id=proj["id"], episode_id=eid,
                                duration_ms=int((time.time() - t_sr) * 1000), status="ok", est_cost_usd=0.05,
                                detail=f"1080p #{s['sort_order']}",
                            )
                            with batch_lock:
                                state["succeeded"] += 1
                        except Exception as e:
                            with batch_lock:
                                state["failed"] += 1
                                state["errors"].append(f"#{s['sort_order']} 超分: {str(e)[:100]}")
                        finally:
                            with batch_lock:
                                state["done"] += 1
                                state["updated_at"] = time.time()
                                _persist_batch("episode", eid, state)

                if len(active_hosts) == 1:
                    _worker_fn(active_hosts[0], buckets[0])
                else:
                    with ThreadPoolExecutor(max_workers=len(active_hosts)) as up_pool:
                        futs = [up_pool.submit(_worker_fn, h, b) for h, b in zip(active_hosts, buckets) if b]
                        for fut in as_completed(futs):
                            fut.result()
            finally:
                with batch_lock:
                    state["running"] = False
                    state["updated_at"] = time.time()
                    _persist_batch("episode", eid, state)

        _start_batch_thread("episode", eid, state, "batch_upscale_episode", body, _runner)
        return {"batch": dict(state)}

    # ---------- 批量任务跨重启续跑 ----------
    resume_fns: dict[str, Any] = {
        "batch_generate_episode": (batch_generate_episode, BatchGenerateReq),
        "batch_animate_episode": (batch_animate_episode, BatchAnimateReq),
        "batch_upscale_episode": (batch_upscale_episode, BatchUpscaleReq),
        "batch_animate_project_episodes": (batch_animate_project_episodes, ProjectBatchAnimateReq),
    }

    def _running_resume_entries() -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        with batch_lock:
            for scope, jobs in (("episode", batch_jobs), ("project", project_batch_jobs)):
                for key, st in jobs.items():
                    if f"{scope}:{key}" in batch_guards and st.get("running") and st.get("resume"):
                        out[f"{scope}:{key}"] = {"scope": scope, "id": key, **st["resume"]}
        return out

    resume_boot_done = threading.Event()

    def _resume_sync_loop() -> None:
        last = None
        while not getattr(srv, "_stopping", False):
            try:
                cur = _running_resume_entries()
                persisted = studio.list_batch_jobs()
                with batch_lock:
                    owned_guards = set(batch_guards.keys())
                foreign_running = any(v.get("running") and k not in owned_guards for k, v in persisted.items())
                if foreign_running and studio.recover_abandoned_batches():
                    abandoned = {k: v for k, v in studio.list_batch_jobs().items()
                                 if v.get("interrupted") and persisted.get(k, {}).get("running")}
                    entries = {k: {"scope": k.split(":", 1)[0], "id": k.split(":", 1)[1], **v["resume"]}
                               for k, v in abandoned.items() if v.get("resume")}
                    if entries:
                        _resume_after_restart(entries, 0)
                if cur != last and not foreign_running and (resume_boot_done.is_set() or bool(cur)):
                    resume_file.parent.mkdir(parents=True, exist_ok=True)
                    tmp = resume_file.with_suffix(f".{uuid.uuid4().hex}.tmp")
                    tmp.write_text(_json.dumps(cur, ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, resume_file)
                    last = cur
            except Exception as exc:
                if "closed database" in str(exc).lower():
                    return
                log_fn = getattr(srv, "log", None)
                if callable(log_fn):
                    log_fn(f"  ! 批量续跑同步循环异常: {exc}")
            for _ in range(10):
                if getattr(srv, "_stopping", False):
                    return
                time.sleep(0.5)

    def _resume_after_restart(entries: dict[str, dict[str, Any]], wait_sec: float) -> None:
        try:
            time.sleep(wait_sec)  # 等云算力状态从持久化文件接回来
            try:
                ready = _is_comfy_ready(studio.get_settings()) or (srv.compute.get_status() or {}).get("status") == "ready"
            except Exception:
                ready = False
            cur_i2v = (studio.get_settings().get("video_i2v_engine") or "comfy_h3").strip()
            for ent in entries.values():
                scope = f"{ent.get('scope')}:{ent.get('id')}"
                current = studio.get_batch_job(scope)
                if current and not current.get("interrupted"):
                    continue
                fn_name = ent.get("fn") or ""
                fn_body = resume_fns.get(fn_name)
                if not fn_body:
                    continue
                fn, model = fn_body
                body_d = {**(ent.get("body") or {}), "force": False}
                jobs = batch_jobs if ent.get("scope") == "episode" else project_batch_jobs
                cur_t2i = (studio.get_settings().get("t2i_engine") or "").strip()
                cloud_no_gpu = (
                    (fn_name == "batch_generate_episode" and cur_t2i in ("gemini_imagen", "openai_compat"))
                    or (
                        fn_name in ("batch_animate_episode", "batch_animate_project_episodes")
                        and cur_i2v in ("gemini_omni", "openai_compat")
                    )
                )
                if not ready and not cloud_no_gpu:
                    scope_kind = "episode" if ent.get("scope") == "episode" else "project"
                    prev_st = dict(current or {})
                    prev_errs = list(prev_st.get("errors") or [])
                    msg_offline = "上次批量因演播台更新中断，云算力未就绪没有自动续跑；启动算力后再点一次批量即可接着做（已完成的会跳过）"
                    if msg_offline not in prev_errs:
                        prev_errs.append(msg_offline)
                    with batch_lock:
                        jobs[ent["id"]] = {
                            "mode": "",
                            "total": 0,
                            "done": 0,
                            "succeeded": 0,
                            "failed": 0,
                            **prev_st,
                            "running": False,
                            "errors": prev_errs[-50:],
                            "interrupted": True,
                            "updated_at": time.time(),
                        }
                        _persist_batch(scope_kind, ent["id"], jobs[ent["id"]])
                    continue
                try:
                    fn(ent["id"], model(**body_d))
                    srv.log(f"  已自动续跑更新前中断的批量任务 {ent['fn']} {ent['id']}")
                except Exception as e:
                    srv.log(f"  续跑批量任务 {ent['fn']} {ent['id']} 失败: {e}")
        finally:
            resume_boot_done.set()

    try:
        pending_resume = _json.loads(resume_file.read_text(encoding="utf-8")) if resume_file.is_file() else {}
    except Exception:
        pending_resume = {}
    if pending_resume:
        threading.Thread(
            target=_resume_after_restart,
            args=(pending_resume, float(os.environ.get("FILMKIT_RESUME_WAIT_SEC") or 45)),
            daemon=True,
        ).start()
    else:
        resume_boot_done.set()
    threading.Thread(target=_resume_sync_loop, daemon=True).start()


    return batch_coord, batch_animate_episode, batch_upscale_episode
