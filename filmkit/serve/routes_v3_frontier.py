"""v3.0 前沿制片能力子路由：
1) 单角色专属身份 LoRA 训练（Soul ID 路线）：多角度训练集管理、自动标注 + dataset.toml + train_lora.sh 打包、SSH GPU 实训派发与 .safetensors 权重校验上传
2) 真人视频表演驱动（LivePortrait + 可选 Wan VACE 皮肤光影精修）：上传自拍表演驱动视频，1:1 驱动角色微表情/眨眼/头态
3) 局部穿帮框选重绘（Video Inpainting）：首帧/中帧画板底图抽取、纯标准库羽化蒙版渲染、Wan VACE 生成式局部重绘与无卡秒级 delogo 擦除
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from filmkit import video as vid
from filmkit.pipeline import inpaint as inpaint_mod
from filmkit.serve import gpu_pool, lora_trainer
from filmkit.serve.studio_store import is_qc_failed_source, make_slug


class LoraTrainReq(BaseModel):
    base_model: str = "wan22"
    trigger_word: str = ""
    rank: int = 32
    epochs: int = 12
    learning_rate: float = 1e-4
    resolution: int = 768
    dispatch_remote: bool = True


class PerformanceDriveReq(BaseModel):
    driving_multiplier: float = 1.0
    eye_retargeting: bool = True
    lip_retargeting: bool = True
    relative_motion: bool = True
    stitching: bool = True
    use_vace_refine: bool = False
    refine_prompt: str = ""
    denoise: float = 0.40


class ShotInpaintReq(BaseModel):
    mode: str = "auto"  # auto | wan_vace | delogo_clean
    boxes: list[dict[str, float]] = Field(default_factory=list)
    strokes: list[dict[str, Any]] = Field(default_factory=list)
    feather: int = 10
    prompt: str = ""
    denoise: float = 0.72
    strength: float = 1.0


def _pick_comfy_host(srv: Any, studio: Any, capability: str = "") -> str:
    """优先从常驻 GPU 集群池挑最空闲节点，其次活跃算力通道，最后回退 settings.comfy_host。"""
    urls = gpu_pool.select_cluster_worker_urls(studio, capability=capability, max_nodes=1)
    if not urls and capability:
        urls = gpu_pool.select_cluster_worker_urls(studio, capability="", max_nodes=1)
    if urls:
        return urls[0]
    st_c = srv.compute.get_status() if hasattr(srv, "compute") and srv.compute is not None else {}
    if st_c.get("status") == "ready" and st_c.get("comfy_url"):
        return str(st_c["comfy_url"]).strip()
    return str(studio.get_settings().get("comfy_host") or "").strip()


def register_v3_frontier_routes(
    router: APIRouter,
    srv: Any,
    studio: Any,
    read_upload: Callable,
    safe_suffix: Callable,
) -> None:
    """挂载角色专属 LoRA 训练、真人视频表演驱动与局部视频重绘路由（自动继承 router 的登录与多租户隔离依赖）。"""

    # ---------- 1) 单角色专属 LoRA 身份训练（Soul ID 路线） ----------
    @router.get("/characters/{cid}/lora")
    def get_character_lora(cid: str):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(ch["project_id"])
        jobs = studio.list_lora_jobs(cid, limit=8)
        trigger = ch.get("lora_trigger") or lora_trainer.make_trigger_word(ch.get("name", ""), cid)
        ds_dir = (srv.root / "assets" / (proj["slug"] if proj else "proj") / "lora_datasets" / cid).resolve()
        return {
            "character": ch,
            "recommended_trigger": trigger,
            "dataset_photos": list(ch.get("lora_dataset") or []),
            "dataset_ready": (ds_dir / "dataset.toml").is_file(),
            "bundle_url": f"/api/studio/characters/{cid}/lora/bundle.zip",
            "jobs": jobs,
        }

    @router.post("/characters/{cid}/lora/photos", status_code=201)
    async def upload_character_lora_photo(cid: str, request: Request):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(ch["project_id"])
        data, fname = await read_upload(request)
        suf = safe_suffix(fname, ".png")
        if suf not in (".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(status_code=400, detail="训练照仅支持 png / jpg / jpeg / webp 格式")
        rel = f"assets/{proj['slug']}/lora_photos/{make_slug(ch['name'], cid)}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        photos = list(ch.get("lora_dataset") or [])
        if rel not in photos:
            photos.append(rel)
        updated = studio.update_character(cid, lora_dataset=photos)
        return {"character": updated, "path": rel, "url": f"/api/assets?path={rel}", "dataset_photos": photos}

    @router.delete("/characters/{cid}/lora/photos")
    def remove_character_lora_photo(cid: str, path: str = Query("")):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        clean = (path or "").strip()
        photos = [p for p in (ch.get("lora_dataset") or []) if p != clean]
        updated = studio.update_character(cid, lora_dataset=photos)
        return {"character": updated, "dataset_photos": photos}

    @router.post("/characters/{cid}/lora/train", status_code=201)
    def start_character_lora_train(cid: str, body: LoraTrainReq):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(ch["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")

        try:
            prep = lora_trainer.prepare_lora_dataset(
                srv.root, proj, ch,
                base_model=body.base_model,
                trigger_word=body.trigger_word,
                rank=body.rank,
                epochs=body.epochs,
                learning_rate=body.learning_rate,
                resolution=body.resolution,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        studio.update_character(
            cid,
            lora_trigger=prep["trigger_word"],
            lora_base_model=prep["base_model"],
            lora_status="dataset_ready",
        )
        job = studio.create_lora_job(
            cid, proj["id"],
            base_model=prep["base_model"],
            trigger_word=prep["trigger_word"],
            rank=prep["rank"],
            epochs=prep["epochs"],
            learning_rate=prep["learning_rate"],
            sample_count=prep["sample_count"],
            status="dataset_ready",
            dataset_dir=prep["dataset_dir"],
            output_lora_name=prep["output_lora_name"],
            command_script=prep["command_script"],
            log_text=f"已完成 {prep['sample_count']} 张多角度训练照规范化与 musubi-tuner 配置生成。",
        )

        # 若配置了常驻 SSH GPU 主机且允许远端派发，则后台拉起实训
        st = studio.get_settings()
        ssh_node = next(
            (n for n in studio.list_gpu_nodes(enabled_only=True) if (n.get("ssh_host") or "").strip()),
            None,
        )
        ssh_host = (ssh_node.get("ssh_host") if ssh_node else st.get("compute_ssh_host") or "").strip()
        ssh_user = (ssh_node.get("ssh_user") if ssh_node else st.get("compute_ssh_user") or "root").strip()
        ssh_port = int((ssh_node.get("ssh_port") if ssh_node else st.get("compute_ssh_port") or 22) or 22)
        ssh_key = str(st.get("compute_ssh_key_path") or "").strip()

        dispatched = False
        if body.dispatch_remote and ssh_host:
            dispatched = True
            studio.update_lora_job(job["id"], status="training", progress=10, log_text=f"已向远端 GPU ({ssh_user}@{ssh_host}:{ssh_port}) 派发 musubi-tuner 实训任务…")
            studio.update_character(cid, lora_status="training")
            local_lora_rel = f"assets/{proj['slug']}/loras/{prep['output_lora_name']}"
            local_lora_abs = (srv.root / local_lora_rel).resolve()

            def _bg_train():
                ok, log_out = lora_trainer.try_remote_ssh_train(
                    ssh_host, ssh_user, ssh_port,
                    Path(prep["abs_dir"]), prep["output_lora_name"], local_lora_abs,
                    ssh_key_path=ssh_key,
                )
                if ok and local_lora_abs.is_file():
                    studio.update_lora_job(job["id"], status="ready", progress=100, log_text=log_out)
                    studio.update_character(cid, lora_path=local_lora_rel, lora_status="ready")
                else:
                    studio.update_lora_job(job["id"], status="failed", log_text=log_out)
                    studio.update_character(cid, lora_status="dataset_ready")

            threading.Thread(target=_bg_train, daemon=True, name=f"lora-train-{cid}").start()
            job = studio.get_lora_job(job["id"]) or job

        return {
            "ok": True,
            "dispatched_remote": dispatched,
            "job": job,
            "character": studio.get_character(cid),
            "bundle_url": f"/api/studio/characters/{cid}/lora/bundle.zip",
            "command_script": prep["command_script"],
        }

    @router.get("/characters/{cid}/lora/bundle.zip")
    def download_character_lora_bundle(cid: str):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(ch["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        ds_dir = (srv.root / "assets" / proj["slug"] / "lora_datasets" / cid).resolve()
        if not (ds_dir / "dataset.toml").is_file():
            try:
                lora_trainer.prepare_lora_dataset(srv.root, proj, ch)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
        zip_path = ds_dir / f"{make_slug(ch['name'], cid)}_lora_bundle.zip"
        lora_trainer.build_lora_bundle_zip(ds_dir, zip_path)
        return FileResponse(str(zip_path), media_type="application/zip", filename=zip_path.name)

    @router.post("/characters/{cid}/lora/upload", status_code=201)
    async def upload_character_lora_weight(cid: str, request: Request):
        ch = studio.get_character(cid)
        if not ch:
            raise HTTPException(status_code=404, detail="角色不存在")
        proj = studio.get_project(ch["project_id"])
        data, fname = await read_upload(request)
        suf = safe_suffix(fname, ".safetensors")
        if suf != ".safetensors":
            raise HTTPException(status_code=400, detail="角色专属 LoRA 权重仅支持 .safetensors 格式")
        try:
            meta = lora_trainer.validate_safetensors_bytes(data)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        clean_stem = make_slug(Path(fname).stem, f"{cid}_lora")
        rel = f"assets/{proj['slug']}/loras/{clean_stem}_{uuid.uuid4().hex[:6]}.safetensors"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        trig = ch.get("lora_trigger") or lora_trainer.make_trigger_word(ch.get("name", ""), cid)
        updated = studio.update_character(cid, lora_path=rel, lora_trigger=trig, lora_status="ready")
        return {
            "ok": True,
            "character": updated,
            "lora_path": rel,
            "meta": meta,
        }

    # ---------- 2) 真人视频表演驱动（LivePortrait + Wan VACE） ----------
    @router.post("/shots/{sid}/driving-video", status_code=201)
    async def upload_shot_driving_video(sid: str, request: Request):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        data, fname = await read_upload(request)
        suf = safe_suffix(fname, ".mp4")
        if suf not in (".mp4", ".mov", ".webm", ".mkv"):
            raise HTTPException(status_code=400, detail="表演驱动视频仅支持 mp4 / mov / webm / mkv 格式")
        slug = f"{proj['slug']}_{ep['slug']}" if (proj and ep) else shot["episode_id"]
        rel = f"assets/{slug}/driving/drv_{sid}_{uuid.uuid4().hex[:6]}{suf}"
        target = (srv.root / rel).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        dur = round(float(vid.probe_duration(target, ff, fp) or 0.0), 2)
        updated = studio.update_shot(sid, driving_video_path=rel)
        return {
            "ok": True,
            "shot": updated,
            "driving_video_path": rel,
            "url": f"/api/assets?path={rel}",
            "duration": dur,
        }

    @router.post("/shots/{sid}/performance-drive", status_code=201)
    def run_shot_performance_drive(sid: str, body: PerformanceDriveReq):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        if not ep or not proj:
            raise HTTPException(status_code=404, detail="剧集或项目不存在")

        drv_rel = str(shot.get("driving_video_path") or "").strip()
        drv_abs = (srv.root / drv_rel.lstrip("/")).resolve() if drv_rel else None
        if not drv_abs or not drv_abs.is_file():
            raise HTTPException(status_code=400, detail="请先为该分镜上传或录制一段真人自拍表演驱动视频")

        # 源肖像图：优先取当前分镜首帧图；若当前为视频则抽取第 1 帧；若都没有则取主演定妆照
        src_img: Path | None = None
        act = shot.get("active_candidate") or {}
        if act.get("path"):
            cand_p = (srv.root / str(act["path"]).lstrip("/")).resolve()
            if cand_p.is_file():
                if cand_p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                    src_img = cand_p
                else:
                    ff = vid.find_ffmpeg(None)
                    ext_p = srv.root / "assets" / f"{proj['slug']}_{ep['slug']}" / f"_drv_src_{sid}.png"
                    ext_p.parent.mkdir(parents=True, exist_ok=True)
                    vid.run([ff, "-y", "-v", "error", "-i", str(cand_p), "-frames:v", "1", str(ext_p)])
                    if ext_p.is_file():
                        src_img = ext_p
        if src_img is None:
            chars = studio.list_characters(proj["id"])
            cast_names = set(shot.get("cast") or [])
            lead = next((c for c in chars if c["name"] in cast_names and c.get("reference_path")), None) or next(
                (c for c in chars if c.get("reference_path")), None
            )
            if lead:
                cp = (srv.root / str(lead["reference_path"]).lstrip("/")).resolve()
                if cp.is_file():
                    src_img = cp
        if src_img is None:
            raise HTTPException(status_code=400, detail="该分镜既无首帧画面也无主演参考照，请先生成首帧或上传角色定妆照")

        host = _pick_comfy_host(srv, studio, capability="liveportrait")
        slug = f"{proj['slug']}_{ep['slug']}"
        out_rel = f"assets/{slug}/perf_{sid}_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / out_rel).resolve()
        t0 = time.time()
        try:
            _, src_tag = inpaint_mod.drive_performance_liveportrait(
                host, src_img, drv_abs, out_abs,
                driving_multiplier=body.driving_multiplier,
                eye_retargeting=body.eye_retargeting,
                lip_retargeting=body.lip_retargeting,
                relative_motion=body.relative_motion,
                stitching=body.stitching,
                use_vace_refine=body.use_vace_refine,
                refine_prompt=body.refine_prompt or shot.get("prompt") or "",
                denoise=body.denoise,
            )
        except Exception as e:
            studio.record_usage(
                action="performance_drive", engine="liveportrait", model="liveportrait_kj",
                target_id=sid, project_id=proj["id"], episode_id=ep["id"],
                duration_ms=int((time.time() - t0) * 1000), status="error", detail=str(e),
            )
            raise HTTPException(status_code=400, detail=f"真人表演驱动失败: {e}")

        studio.record_usage(
            action="performance_drive", engine="liveportrait", model=src_tag,
            target_id=sid, project_id=proj["id"], episode_id=ep["id"],
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.0,
        )
        updated = studio.add_shot_candidate(sid, path=out_rel, kind="clip", source=src_tag)
        return {
            "ok": True,
            "shot": updated,
            "source": src_tag,
            "path": out_rel,
            "url": f"/api/assets?path={out_rel}",
        }

    # ---------- 3) 局部穿帮框选重绘（Video Inpainting / 无卡极速擦除） ----------
    @router.get("/shots/{sid}/frame-preview")
    def get_shot_frame_preview(sid: str, pos: float = Query(0.5, ge=0.0, le=1.0)):
        """抽取分镜指定位置帧（默认中点 0.5）作为前端局部重绘画板的高清底图。"""
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        act = shot.get("active_candidate") or {}
        rp = str(act.get("path") or "").strip()
        if not rp:
            raise HTTPException(status_code=404, detail="该分镜尚无画面素材")
        ap = (srv.root / rp.lstrip("/")).resolve()
        if not ap.is_file():
            raise HTTPException(status_code=404, detail="素材文件不存在")
        if ap.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return FileResponse(str(ap))

        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        slug = f"{proj['slug']}_{ep['slug']}" if (proj and ep) else shot["episode_id"]
        cache_dir = (srv.root / "films" / slug / "_fast_cache").resolve()
        cache_dir.mkdir(parents=True, exist_ok=True)
        st_f = ap.stat()
        sig = hashlib.sha256(f"{ap}:{st_f.st_size}:{int(st_f.st_mtime)}:{pos:.2f}".encode("utf-8")).hexdigest()[:12]
        out_jpg = cache_dir / f"_frame_{sid}_{sig}.jpg"
        if not out_jpg.is_file() or out_jpg.stat().st_size < 512:
            ff = vid.find_ffmpeg(None)
            fp = vid.find_ffprobe(ff)
            dur = float(vid.probe_duration(ap, ff, fp) or 2.0)
            ts = max(0.0, min(max(0.0, dur - 0.1), dur * float(pos)))
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(ap), "-frames:v", "1", "-q:v", "3", str(out_jpg)])
        return FileResponse(str(out_jpg), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})

    @router.post("/shots/{sid}/inpaint", status_code=201)
    def run_shot_inpaint(sid: str, body: ShotInpaintReq):
        shot = studio.get_shot(sid)
        if not shot:
            raise HTTPException(status_code=404, detail="分镜不存在")
        ep = studio.get_episode(shot["episode_id"])
        proj = studio.get_project(ep["project_id"]) if ep else None
        if not ep or not proj:
            raise HTTPException(status_code=404, detail="剧集或项目不存在")
        act = shot.get("active_candidate") or {}
        rp = str(act.get("path") or "").strip()
        ap = (srv.root / rp.lstrip("/")).resolve() if rp else None
        if not ap or not ap.is_file() or ap.suffix.lower() not in (".mp4", ".mov", ".webm", ".mkv"):
            raise HTTPException(status_code=400, detail="局部视频重绘需要该分镜已有动态视频片段")

        norm_boxes = inpaint_mod.normalize_mask_boxes(body.boxes)
        if not norm_boxes and not body.strokes:
            raise HTTPException(status_code=400, detail="请先在画面画板上框选或涂抹需要修复的局部穿帮区域")

        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        w, h = vid.probe_resolution(ap, ff, fp)
        slug = f"{proj['slug']}_{ep['slug']}"
        mask_rel = f"assets/{slug}/masks/mask_{sid}_{uuid.uuid4().hex[:6]}.png"
        mask_abs = (srv.root / mask_rel).resolve()
        try:
            inpaint_mod.render_mask_png(ff, w or 768, h or 1280, norm_boxes, mask_abs, strokes=body.strokes, feather=body.feather)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

        studio.update_shot(
            sid,
            inpaint_mask_json=json.dumps({"boxes": norm_boxes, "feather": body.feather, "prompt": body.prompt}, ensure_ascii=False),
        )

        mode = (body.mode or "auto").strip().lower()
        out_rel = f"assets/{slug}/inpaint_{sid}_{uuid.uuid4().hex[:6]}.mp4"
        out_abs = (srv.root / out_rel).resolve()
        t0 = time.time()

        if mode == "delogo_clean":
            if not norm_boxes:
                raise HTTPException(status_code=400, detail="极速局部擦除模式请使用矩形框选区域")
            try:
                inpaint_mod.inpaint_video_delogo_clean(ff, ap, norm_boxes, out_abs, ffprobe=fp)
                src_tag = "inpaint:delogo_clean"
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"极速局部擦除失败: {e}")
        else:
            # 收集本镜参演角色的已就绪专属 LoRA，一并注入 Wan VACE 保证重绘人物脸部/衣饰不漂移
            chars = studio.list_characters(proj["id"])
            cast_set = set(shot.get("cast") or [])
            char_loras = [
                {"name": Path(c["lora_path"]).name, "strength": float(c.get("lora_strength") or 0.85)}
                for c in chars
                if c.get("lora_status") == "ready" and c.get("lora_path") and (not cast_set or c["name"] in cast_set)
            ]
            host = _pick_comfy_host(srv, studio, capability="wan22")
            try:
                _, src_tag = inpaint_mod.inpaint_video_wan_vace(
                    host, ap, mask_abs,
                    body.prompt or shot.get("prompt") or "",
                    out_abs,
                    denoise=body.denoise,
                    strength=body.strength,
                    loras=char_loras,
                    ffmpeg=ff,
                )
            except Exception as e:
                if mode == "auto" and norm_boxes:
                    # auto 模式下若无 GPU/VACE，明确报错引导用户改选 delogo_clean 或接入 GPU，绝不静默以模糊糊弄生成式重绘
                    raise HTTPException(
                        status_code=400,
                        detail=f"Wan VACE 生成式重绘不可用（{e}）。若仅需去除水印/小杂物可切换「极速局部擦除（无卡秒级）」模式。",
                    )
                raise HTTPException(status_code=400, detail=f"Wan VACE 局部重绘失败: {e}")

        if is_qc_failed_source(act.get("source")):
            src_tag += "+pending!"
        studio.record_usage(
            action="shot_inpaint", engine=src_tag.split(":")[0], model=src_tag,
            target_id=sid, project_id=proj["id"], episode_id=ep["id"],
            duration_ms=int((time.time() - t0) * 1000), status="ok", est_cost_usd=0.0,
        )
        updated = studio.add_shot_candidate(sid, path=out_rel, kind="clip", source=src_tag)
        return {
            "ok": True,
            "shot": updated,
            "source": src_tag,
            "path": out_rel,
            "mask_path": mask_rel,
            "url": f"/api/assets?path={out_rel}",
        }
