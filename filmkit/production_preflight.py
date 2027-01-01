"""主力生产流水线验片图、开拍前预检、台词润色与命令行入口模块（v6.2.1 从 production.py 拆分独立）。"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from filmkit import comfy, graphs, video as vid
from filmkit.pipeline import direction
from filmkit.pipeline.render_cache import digest, file_digest, lock_output, read_record, write_record
from filmkit.production_qc import judge_candidate, judge_scene_candidate

if TYPE_CHECKING:
    from filmkit.production import FilmSpec


def _p():
    from filmkit import production as _prod
    return _prod


def build_sheets(spec: FilmSpec, final_mp4: Path) -> None:
    """三张验片图：角色定妆照 vs 每镜 3 帧、成片九宫格、指定角色的 5 时刻动态表情连拍。"""
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = spec.work_dir("768p") / "_sheets"
    tmp.mkdir(parents=True, exist_ok=True)
    cell = "scale=260:340:force_original_aspect_ratio=increase,crop=260:340"
    rows = []
    for s in spec.shots:
        idx = int(s["idx"])
        raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        d = float(vid.probe_duration(raw, ff, fp) or 5.8)
        ref_im = tmp / f"ref_{idx}.jpg"
        arc_k = str(s.get("arcface_ref") or "").strip()
        ref_src = spec.ref_files.get(arc_k) if arc_k else None
        if ref_src and ref_src.is_file():
            vid.run([ff, "-y", "-v", "error", "-i", str(ref_src), "-vf", cell, "-q:v", "2", str(ref_im)])
        else:
            # 无脸道具大特写或纯空镜：用镜头首帧作为对照列，绝不因缺 arcface_ref 崩溃
            vid.run([ff, "-y", "-v", "error", "-ss", "0.10", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(ref_im)])
        imgs = [ref_im]
        from filmkit import cinematography as _cine_sh
        if _cine_sh.is_scene_shot(s):
            wins = _cine_sh.scene_beat_windows(s, d)
            sample_ts = [round(max(0.08, min(d - 0.08, (a + b) / 2.0)), 2) for a, b in wins]
            # 统一 3 列展示（4~6 镜长场戏等距抽 3 个代表镜头中点，保证整张表每行同宽对齐）
            if len(sample_ts) > 3:
                picks = [sample_ts[0], sample_ts[len(sample_ts) // 2], sample_ts[-1]]
            elif len(sample_ts) < 3:
                picks = [round(d * fr, 2) for fr in (0.20, 0.52, 0.85)]
            else:
                picks = sample_ts
        else:
            picks = [round(d * fr, 2) for fr in (0.25, 0.55, 0.85)]
        for k, ts in enumerate(picks):
            im = tmp / f"s{idx}_{k}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(im)])
            imgs.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in imgs for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(row)])
        rows.append(row)
    cast_sheet = spec.artifact_dir / f"{spec.slug}_cast_vs_shots.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "3", str(cast_sheet)])
    total = float(vid.probe_duration(final_mp4, ff, fp) or 50.0)
    fin = _p()._final_sheet(spec, final_mp4, total, f"{spec.slug}_final_check.jpg", tmp)
    sheets = [cast_sheet, fin]
    spk = spec.motion_strip_speaker or next((str(s.get("speaker") or "") for s in spec.shots if str(s.get("speaker") or "")), "")
    m_shots = [s for s in spec.shots if str(s.get("speaker") or "") == spk] if spk else []
    if m_shots:
        m_rows = []
        for s in m_shots:
            idx = int(s["idx"])
            raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
            d = max(0.4, float(vid.probe_duration(raw, ff, fp) or 5.8))
            ims = []
            for k, fr in enumerate((0.10, 0.28, 0.50, 0.72, 0.90)):
                ts = max(0.05, min(d - 0.08, d * fr))
                im = tmp / f"lm_{idx}_{k}.jpg"
                vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(im)])
                ims.append(im)
            mr = tmp / f"lm_row_{idx}.jpg"
            vid.run([ff, "-y", "-v", "error", *[x for p in ims for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=5", "-q:v", "2", str(mr)])
            m_rows.append(mr)
        motion = spec.artifact_dir / f"{spec.slug}_{spk}_motion_strip.jpg"
        if len(m_rows) == 1:
            shutil.copy2(m_rows[0], motion)
        else:
            vid.run([ff, "-y", "-v", "error", *[x for r in m_rows for x in ("-i", str(r))], "-filter_complex", f"vstack=inputs={len(m_rows)}", "-q:v", "2", str(motion)])
        sheets.append(motion)
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        for sh in sheets:
            shutil.copy2(sh, spec.film_dir / sh.name)
    _p().log("[SHEETS] " + " | ".join(str(x) for x in sheets))


def _deoil_compare_sheet(spec: FilmSpec, up_raw: Path, up_matte: Path, work: Path) -> Path:
    """每镜一行：768P 原片 | SeedVR2 裸超分 | 防油融合，同位置 1:1 裁脸对比。"""
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = work / "_cmp"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    for s in spec.shots:
        idx = int(s["idx"])
        src = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        sr = up_raw / f"shot_{idx:02d}_sr1080_raw.mp4"
        mt = up_matte / f"shot_{idx:02d}_sr1080_matte.mp4"
        w1, h1 = vid.probe_resolution(mt, ff, fp)
        d_mt = max(0.4, float(vid.probe_duration(mt, ff, fp) or 4.0))
        seek_s = max(0.08, min(d_mt * 0.5, d_mt - 0.12))
        cw = min(720, w1, h1)
        cx, cy = max(0, (w1 - cw) // 2), max(0, int(h1 * 0.08))
        if cy + cw > h1:
            cy = max(0, (h1 - cw) // 2)
        crop = f"crop={cw}:{cw}:{cx}:{cy},scale=340:340"
        ims = []
        for tag, p, vf in (("768", src, f"scale={w1}:{h1}:flags=lanczos,{crop}"), ("sr", sr, crop), ("mt", mt, crop)):
            im = tmp / f"s{idx}_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{seek_s:.2f}", "-i", str(p), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(im)])
            ims.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in ims for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=3", "-q:v", "2", str(row)])
        rows.append(row)
    out = spec.artifact_dir / f"{spec.slug}_1080p_deoil_compare.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for r in rows for x in ("-i", str(r))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "2", str(out)])
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        shutil.copy2(out, spec.film_dir / out.name)
    _p().log(f"[1080P CMP SHEET] {out}")
    return out


# ---------------------------------------------------------------- 预检与重新评分
def preflight(spec: FilmSpec) -> None:
    from filmkit import cinematography as cine
    from filmkit.pipeline import face_lock

    _p().log(f"=== [{spec.slug} PREFLIGHT 0-GPU] ===")
    ensure_script_reviewed(spec)
    api_base, proxy_secret, api_key = _p().load_gemini_credentials()
    assert api_key, "缺少 GEMINI_API_KEY"

    # 0) 若声明了核心道具/武器圣经 PROP_BIBLE 且道具参考图尚未生成，先生成干净无杂物的道具标准照
    for pk, pinfo in (spec.prop_bible or {}).items():
        pp = Path(pinfo["path"])
        if not pp.is_file() or pp.stat().st_size <= 10_000:
            _p().log(f"  [PROP BIBLE] 生成武器/道具标准参考照 -> {pp.name}")
            cine.generate_prop_reference_sheet(
                pp,
                prop_name=str(pinfo.get("name") or pk),
                prop_desc=str(pinfo.get("description") or pinfo.get("desc") or pk),
                category=str(pinfo.get("category") or "weapon"),
                aspect=str(pinfo.get("aspect") or "square"),
            )

    # 0.5) 若声明了场景母图圣经 SCENE_BIBLE，先生成纯无人建筑/光影基准空景板（锁死跨镜空间与色温连贯性）
    scene_plate_map: dict[str, list[Path]] = {}
    for sk, sinfo in (spec.scene_bible or {}).items():
        s_key = str(sk).strip().lower()
        plates: list[Path] = []
        views = sinfo.get("views")
        if isinstance(views, dict) and views:
            for vk, vp_raw in views.items():
                vp = Path(vp_raw)
                if not vp.is_file() or vp.stat().st_size <= 10_000:
                    _p().log(f"  [SCENE BIBLE] 生成场景基准空景母图 ({s_key}/{vk}) -> {vp.name}")
                    cine.generate_scene_master_plate(
                        vp,
                        scene_name=str(sinfo.get("name") or s_key),
                        scene_desc=str(sinfo.get("description") or sinfo.get("desc") or s_key),
                        lighting=str(sinfo.get("lighting") or ""),
                        weather=str(sinfo.get("weather") or ""),
                        view=str(vk),
                        aspect=str(sinfo.get("aspect") or spec.aspect),
                    )
                if vp.is_file():
                    plates.append(vp)
        elif sinfo.get("path"):
            vp = Path(sinfo["path"])
            if not vp.is_file() or vp.stat().st_size <= 10_000:
                _p().log(f"  [SCENE BIBLE] 生成场景基准空景母图 ({s_key}) -> {vp.name}")
                cine.generate_scene_master_plate(
                    vp,
                    scene_name=str(sinfo.get("name") or s_key),
                    scene_desc=str(sinfo.get("description") or sinfo.get("desc") or s_key),
                    lighting=str(sinfo.get("lighting") or ""),
                    weather=str(sinfo.get("weather") or ""),
                    view=str(sinfo.get("view") or "wide"),
                    aspect=str(sinfo.get("aspect") or spec.aspect),
                )
            if vp.is_file():
                plates.append(vp)
        if plates:
            scene_plate_map[s_key] = plates

    # 1) 若声明了跨集换装计划 WARDROBE_PLAN 且目标新造型图尚未生成，先用纯面部参考照解耦生成新装定妆照（支持自动肤色对齐）
    for ref_key, plan in (spec.wardrobe_plan or {}).items():
        dst = spec.ref_files.get(ref_key)
        if dst and (not dst.is_file() or dst.stat().st_size <= 10_000):
            face_src = Path(plan["face_crop"]) if plan.get("face_crop") else None
            harm_anc = plan.get("harmonize_anchor")
            if harm_anc and str(harm_anc) in spec.ref_files:
                harm_anc = spec.ref_files[str(harm_anc)]
            if face_src and face_src.is_file():
                _p().log(f"  [WARDROBE] 基于纯面部照 {face_src.name} 生成跨集新造型 ({spec.aspect}) -> {dst.name}")
                cine.generate_wardrobe_identity_ref(
                    face_src, dst,
                    character_desc=str(plan.get("character_desc") or ref_key),
                    outfit_desc=str(plan["outfit_desc"]),
                    scene_lighting=str(plan.get("scene_lighting") or "clean neutral 5200K diffused natural daylight"),
                    aspect=spec.aspect,
                    harmonize_anchor=harm_anc,
                    harmonize_strength=float(plan.get("harmonize_strength", 0.50)),
                )
            else:
                # 全新原创角色（尚无原照）：直接按剧本造型生成 5200K 电影写实定妆照（可联动 PROP_BIBLE 锁盔甲/装备）
                from filmkit.serve import engines as srv_engines
                _p().log(f"  [CAST GEN] 生成全新角色写实定妆照 ({spec.aspect}) -> {dst.name}")
                cast_prop_refs: list[Path] = []
                for pk in (plan.get("prop_refs") or []):
                    pinfo = (spec.prop_bible or {}).get(pk)
                    if pinfo and Path(pinfo["path"]).is_file():
                        cast_prop_refs.append(Path(pinfo["path"]))
                look_clause = cine.portrait_casting_look_clause(
                    str(plan.get("portrait_look") or getattr(spec, "portrait_look", "auto") or "auto"),
                    style_base=str(plan.get("character_desc") or ""),
                )
                c_prompt = (
                    f"Photorealistic high-budget Chinese cinema character portrait of {plan.get('character_desc') or ref_key}, "
                    f"wearing {plan['outfit_desc']}. Lighting: {plan.get('scene_lighting') or 'clean soft diffused 5400K natural frontal daylight'}. "
                    f"{look_clause}, 50mm cinema portrait prime lens, zero text or watermark."
                )
                dst.parent.mkdir(parents=True, exist_ok=True)
                srv_engines._generate_via_gemini_image(c_prompt, cast_prop_refs, {}, dst, aspect=spec.aspect)
                if harm_anc and Path(harm_anc).is_file() and Path(harm_anc).resolve() != dst.resolve():
                    vid.harmonize_portrait_to_anchor(vid.find_ffmpeg(None), harm_anc, dst, dst, strength=float(plan.get("harmonize_strength", 0.50)))

    # 2) 若单镜声明了 first_frame + first_frame_prompt（或启用了 AUTO_FIRST_FRAME），自动预生多机位/全景/OTS/武器动作精准画幅首帧锚定图
    keyframes_dir = spec.film_dir / "keyframes"
    ff_imgs: list[Path] = []
    last_ff_by_scene: dict[str, Path] = {}
    last_cast_by_scene: dict[str, set[str]] = {}
    for s in spec.shots:
        idx = int(s["idx"])
        sc = cine.infer_shot_scale(s)
        sk = str(s.get("scene_id") or "").strip().lower()
        cur_cast = {str(k).strip() for k in (s.get("keyframe_refs") or s.get("refs") or []) if str(k).strip()}
        beats_list = list(s.get("beats") or [])
        b0 = beats_list[0] if len(beats_list) == 1 else {}
        ff_shot = (
            {
                **s,
                "shot_scale": b0.get("scale") or b0.get("shot_scale") or s.get("shot_scale") or sc,
                "camera_angle": b0.get("camera_angle") or s.get("camera_angle") or "",
                "eyeline": b0.get("eyeline") or s.get("eyeline") or "",
                "action": b0.get("action") or s.get("action") or "",
                "camera": b0.get("camera") or s.get("camera") or "",
            }
            if b0 else s
        )
        want_ff = (bool(s.get("first_frame")) and s.get("first_frame") is not False) or (
            (spec.auto_first_frame or bool(s.get("auto_first_frame")))
            and len(beats_list) <= 1
        )
        ff_p = Path(s["first_frame"]) if (s.get("first_frame") and s.get("first_frame") is not False) else (
            (keyframes_dir / f"shot_{idx:02d}_ff.jpg") if want_ff else None
        )
        if ff_p and not s.get("first_frame"):
            keyframes_dir.mkdir(parents=True, exist_ok=True)
        scene_plates = scene_plate_map.get(sk) or []
        prev_cast = last_cast_by_scene.get(sk, set())
        # 防跨角色串脸：不同单人角色切镜时只吃场景母图（SCENE_BIBLE），绝不把角色 A 的近景脸图喂给角色 B
        same_subject_ok = (not cur_cast) or (not prev_cast) or bool(cur_cast & prev_cast)
        prev_scene_ff = (
            last_ff_by_scene.get(sk)
            if (
                sk
                and spec.chain_scene_keyframes
                and s.get("chain_prev") is not False
                and not bool(s.get("break_continuity"))
                and same_subject_ok
            )
            else None
        )
        if ff_p and (not ff_p.is_file() or ff_p.stat().st_size <= 10_000):
            scene_hint = str(s.get("first_frame_prompt") or s.get("location") or ff_shot.get("action") or "").strip()
            ref_ps: list[Path] = []
            for k in (s.get("keyframe_refs") or s.get("refs") or []):
                if k in spec.ref_files and spec.ref_files[k].is_file():
                    ref_ps.append(spec.ref_files[k])
            for pk in (s.get("prop_refs") or []):
                pinfo = (spec.prop_bible or {}).get(pk)
                if pinfo and Path(pinfo["path"]).is_file():
                    ref_ps.append(Path(pinfo["path"]))
            if scene_hint:
                _p().log(
                    f"  [KEYFRAME s{idx:02d}] 生成电影机位首帧 ({sc}, {spec.aspect}, refs={len(ref_ps)}, "
                    f"scene_plates={len(scene_plates)}, chain_prev={bool(prev_scene_ff)}) -> {ff_p.name}"
                )
                if ref_ps or scene_plates or prev_scene_ff:
                    cine.generate_scene_first_frame(
                        ref_ps, ff_p, shot=ff_shot, scene_desc=scene_hint, aspect=spec.aspect,
                        scene_plate_paths=scene_plates, prev_frame_path=prev_scene_ff,
                    )
                else:
                    from filmkit.serve import engines as srv_engines
                    cine_dir = cine.compile_shot_cinematography(ff_shot)
                    srv_engines._generate_via_gemini_image(
                        f"Single crisp high-budget Chinese cinema movie still frame. {cine_dir}. {scene_hint}. {ff_shot.get('action', '')}. Strictly zero text or watermark.",
                        [], {}, ff_p, aspect=spec.aspect,
                    )
        if ff_p and ff_p.is_file() and ff_p.stat().st_size > 10_000:
            ff_imgs.append(ff_p)
            if sk and not cine.is_no_face_shot(s):
                last_ff_by_scene[sk] = ff_p
                last_cast_by_scene[sk] = cur_cast

    # 若生成了 >= 2 张电影首帧图，自动拼出 0-GPU 视觉分镜九宫格预览图供开卡前审片！
    if len(ff_imgs) >= 2:
        ff_bin = vid.find_ffmpeg(None)
        prev_tmp = spec.film_dir / "_storyboard_tmp"
        prev_tmp.mkdir(parents=True, exist_ok=True)
        scaled = []
        w_cell = 360 if spec.aspect != "landscape" else 480
        h_cell = 640 if spec.aspect == "vertical" else (270 if spec.aspect == "landscape" else 360)
        for fi, img in enumerate(ff_imgs):
            out_i = prev_tmp / f"cell_{fi:02d}.jpg"
            vid.run([ff_bin, "-y", "-v", "error", "-i", str(img), "-vf", f"scale={w_cell}:{h_cell}:force_original_aspect_ratio=increase,crop={w_cell}:{h_cell}", "-q:v", "2", str(out_i)])
            scaled.append(out_i)
        preview_out = spec.artifact_dir / f"{spec.slug}_storyboard_preview.jpg"
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        _p()._grid(ff_bin, scaled, 3, preview_out, prev_tmp)
        if spec.artifact_dir.resolve() != spec.film_dir.resolve():
            shutil.copy2(preview_out, spec.film_dir / preview_out.name)
        _p().log(f"  [0-GPU STORYBOARD PREVIEW] 已生成视觉分镜预演九宫格 -> {preview_out}")

    for k, p in spec.ref_files.items():
        assert p.is_file() and p.stat().st_size > 10_000, f"缺少参考照 {k}: {p}"
    if spec.auto_angle_refs and api_key:
        for k, p in spec.ref_files.items():
            ang_p = spec.film_dir / "assets" / f"{k}_angle34.jpg"
            if ang_p.is_file() and ang_p.stat().st_size > 10_000:
                continue
            ch_desc = ""
            for s in spec.shots:
                if k in (s.get("cast_desc") or {}):
                    ch_desc = str(s["cast_desc"][k])
                    break
            res_ang = cine.generate_character_angle_ref(p, ang_p, character_desc=ch_desc)
            if res_ang and res_ang.is_file():
                _p().log(f"  [ANGLE34] {k} 3/4侧脸参考图就绪 -> {ang_p.name}")
    for spk, ap in spec.initial_anchors.items():
        if not _p().initial_anchor_ok(spec.anchor_dir, spk, Path(ap)):
            continue
        assert Path(ap).is_file() and Path(ap).stat().st_size > 16_000, f"缺少声纹锚点 {spk}: {ap}"
    ff = vid.find_ffmpeg(None)
    assert vid.has_subtitles_filter(ff), "ffmpeg 不带 libass 字幕滤镜"
    assert face_lock.resolve_facefusion_env() is not None, "本机没有 FaceFusion 环境，无法做多角色查脸"

    # 2.5) 同剧不同角色 ArcFace 区分度硬门禁（防两位主角/正反派撞脸同模，导致多角色同框 H3 融脸）
    from filmkit.pipeline import vlm_qc as _vlm_qc

    cast_audit = _vlm_qc.audit_cast_distinctiveness(spec.ref_files, person_of=spec.person_of)
    if cast_audit.get("checked"):
        pair_summary = ", ".join(f"{p['a']}/{p['b']}={p['similarity']:.3f}" for p in cast_audit.get("pairs") or [])
        _p().log(f"  [CAST DISTINCT] 同剧角色人脸区分度 max_sim={cast_audit['max_sim']:.4f} | {pair_summary}")
        for w in cast_audit.get("warnings") or []:
            _p().log(f"  [CAST WARN] {w}")
        for c in cast_audit.get("collisions") or []:
            _p().log(f"  [CAST COLLISION] {c}")
        if not cast_audit.get("passed") and os.environ.get("FILMKIT_ALLOW_TWIN_CAST", "0") not in ("1", "true", "on"):
            raise SystemExit(
                "同剧不同角色严重撞脸（ArcFace >= 0.55），已阻断开拍以防多角色融脸：\n  "
                + "\n  ".join(cast_audit.get("collisions") or [])
                + "\n  请先拉大角色年龄/五官/胡须/帽饰与服装色系重绘定妆照（若确定要豁免可设 FILMKIT_ALLOW_TWIN_CAST=1）"
            )

    # 3) 电影分镜多样性、商业多场景快节奏、动作因果拆分与跨集防复刻审计（防 85mm 平视站桩套路）
    div = cine.audit_storyboard_diversity(spec.shots)
    viral = cine.audit_viral_pacing_and_scenes(spec.shots)
    act_audit = cine.audit_action_causality(spec.shots)
    vm = viral.get("metrics") or {}
    _p().log(
        f"  [CINEMA AUDIT] 分镜多样性评分 {div['score']}/100 | 景别={div['metrics'].get('distinct_scales')} | "
        f"角度={div['metrics'].get('distinct_angles')} | 时长极差={div['metrics'].get('duration_spread_sec')}s | "
        f"快切动作拍={act_audit['fast_action_beats']} | 过载镜={len(act_audit['overloaded_shots'])}"
    )
    _p().log(
        f"  [VIRAL PACING] 商业短剧节奏评分 {viral['score']}/100 | 独立场景={vm.get('distinct_scene_spaces', 0)} "
        f"(切场{vm.get('scene_switches', 0)}次) | 镜数={vm.get('shot_count', 0)} | 均镜={vm.get('avg_shot_duration_sec', 0)}s | "
        f"首镜节奏估计={vm.get('opening_hook_sec', 0)}s，冲突以审稿及成片为准 | "
        f"J/L-Cut桥接={vm.get('jcut_lcut_bridges', 0)} | 尾帧锚定={vm.get('last_frame_pins', 0)}"
    )
    for iss in div["issues"]:
        _p().log(f"  [CINEMA WARN] {iss}")
    for vw in viral.get("warnings") or []:
        _p().log(f"  [VIRAL PACING HINT] {vw}")
    for rec in act_audit["recommendations"]:
        _p().log(f"  [ACTION CAUSALITY HINT] {rec}")
    if spec.strict_cinematography and div["score"] < 70:
        raise SystemExit("严格电影分镜门禁未通过（得分 < 70，疑似站桩报幕模板）：\n  " + "\n  ".join(div["issues"]))
    if spec.prev_episode_script and Path(spec.prev_episode_script).is_file():
        prev_spec, _ = _p().load_spec(spec.prev_episode_script)
        cmp_res = cine.compare_episode_blueprints(prev_spec.shots, spec.shots)
        if not cmp_res["passed"]:
            for iss in cmp_res["issues"]:
                _p().log(f"  [SERIES WARN] {iss}")
            if spec.strict_cinematography:
                raise SystemExit("跨集防套路门禁拦截：\n  " + "\n  ".join(cmp_res["issues"]))

    dummy = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors", "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors", "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = dict(_p().DEFAULT_H3_CFG, **spec.h3_cfg)
    for s in spec.shots:
        for k in s.get("refs") or []:
            assert k in spec.ref_files, f"镜{s['idx']} 引用了不存在的参考照 {k}"
        for pk in s.get("prop_refs") or []:
            assert pk in spec.prop_bible, f"镜{s['idx']} 引用了不存在的道具圣经 {pk}"
        all_ref_keys = list(s.get("refs") or []) + [pk for pk in (s.get("prop_refs") or []) if pk not in (s.get("refs") or [])]
        mrefs = list(s.get("motion_refs") or [])
        for mr in mrefs:
            mp = Path(str(mr.get("path") or ""))
            if not mp.is_file():
                _p().log(f"  [WARN] 镜{s['idx']} 动作参考视频不存在: {mp}")
        g = graphs.h3_reference_graph(
            cfg, dummy, spec.h3_prompt(s, has_voice_anchor=bool(s.get("use_anchor"))), s["seed"], int(s.get("length", 141)),
            [f"{k}.jpg" for k in all_ref_keys], f"{spec.slug}_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s.get("use_anchor") else None),
            first_frame=("ff.jpg" if (_p()._resolve_shot_first_frame(spec, s) or s.get("first_frame")) else None),
            last_frame=("lf.jpg" if (_p()._resolve_shot_last_frame(spec, s) or s.get("last_frame") or s.get("last_frame_path")) else None),
            ref_video_names=([f"motion_{mi}.mp4" for mi in range(len(mrefs))] if mrefs else None),
        )
        assert "5" in g
    _p().log(f"  [OK] {len(spec.ref_files)} 张参考照、{len(spec.shots)} 镜 H3 图校验通过")
    _p()._ensure_bgm(spec, api_key, ff, 60.0)
    _p().log("=== [PREFLIGHT PASSED] ===")


def rescore(spec: FilmSpec) -> list[dict[str, Any]]:
    """不占 GPU：用新的多角色查脸逻辑给已拍好的镜头重新评分并更新 qc_failed 标记（画面/ASR 结论沿用拍摄时的记录）。"""
    from filmkit.pipeline import vlm_qc

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    out = []
    for s in spec.shots:
        idx = int(s["idx"])
        raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        mf = spec.raw_dir / f"shot_{idx:02d}_meta.json"
        if not raw.is_file():
            continue
        m = read_record(mf)
        raw_digest = file_digest(raw)
        checked = _p()._review_raw(s, m, raw, actual=raw_digest)
        if checked.get("raw_mismatch"):
            _p().log(f"[s{idx:02d}] 无法核实原片，不能沿用旧画面和台词质检结果，仅重新查脸无法放行")
            out.append(checked)
            continue
        keys = spec.face_refs_for(s)
        vision = m.get("vlm") or {}
        vlm_ok = vlm_qc.review_passed(vision)
        asr_ok = bool(m.get("asr_ok", not s.get("line"))) and not vlm_qc.review_pending(m.get("asr"))
        checks = dict(vlm_ok=vlm_ok, asr_ok=asr_ok, events_ok=vision.get("events_ok", True),
                      missing_events=vision.get("missing_events"))
        if s.get("beats"):
            ident = _p().score_scene_identity(spec, s, raw, ff, fp)
            judge = judge_scene_candidate(s, ident, **checks)
        else:
            ident = vlm_qc.score_clip_identity_multi([spec.ref_files[k] for k in keys], raw, frames=5, ffmpeg=ff, ffprobe=fp)
            judge = judge_candidate(s, ident, keys, **checks, costar_min_id=spec.costar_min_id, presence_min=spec.presence_min)
        # 仅显式重新评分可替换旧的综合结论，在线检查状态从保留的原始记录重新判定。
        m.pop("qc_failed", None)
        m.pop("review_pending", None)
        m.update({"shot": idx, "raw_digest": raw_digest, "identity": ident, "face_keys": keys,
                  "judge": judge, "vlm_ok": vlm_ok, "asr_ok": asr_ok})
        m = direction.review_take(s, m)
        judge = m["judge"]
        if mf.is_file():
            backup = spec.film_dir / ".versions" / f"rescore-{time.time_ns()}"
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mf, backup / mf.name)
        write_record(mf, m)
        per = " ".join(f"{keys[i]}={float(p.get('mean') or 0):.3f}/在画{float(p.get('presence') or 0) * 100:.0f}%" for i, p in enumerate(ident.get("per_ref") or []))
        _p().log(f"[s{idx:02d}] {per} | VLM通过={vlm_ok} ASR通过={asr_ok} | {'合格' if judge['passed'] else '未过: ' + '；'.join(judge['reasons'])}")
        out.append(m)
    if out:
        report = spec.film_dir / "gen_qc_report.json"
        if report.exists():
            archive = spec.film_dir / ".versions"
            archive.mkdir(exist_ok=True)
            shutil.copy2(report, archive / f"qc-{time.time_ns()}.json")
        report.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def reaction_hold_sec(shot: dict[str, Any], duration: float) -> float:
    """预检、审稿和合成共用同一无词插镜剪辑规则，实际成片仍按剪后切点复核。"""
    beats = shot.get("beats") or []
    if (not shot.get("reaction_cut") or len(beats) != 1 or direction.protected_timing(shot)
            or str(shot.get("line") or shot.get("dialogue") or beats[0].get("line") or "").strip()):
        return 0.0
    default = "2.6" if beats[0].get("no_face") else "2.2"
    requested = float(shot.get("reaction_duration", os.environ.get("FILMKIT_REACTION_HOLD_SEC", default)))
    return requested if 1.2 <= requested < duration - 0.1 else 0.0


def expand_scene_beats_for_review(shots: list[dict[str, Any]], cn_names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """审稿时把整场戏按 beats 展开成虚拟分镜（画面描述 = 运镜 + 动作，时长 = 镜头时间窗），让五维审稿按真实镜头节奏打分。"""
    from filmkit import cinematography as cine

    out: list[dict[str, Any]] = []
    n = 0
    for s in shots:
        if not cine.is_scene_shot(s):
            n += 1
            out.append({**s, "idx": n})
            continue
        names = dict(s.get("cast_names") or {})
        cn = dict(cn_names or {})
        source_duration = float(s["length"]) / 24.0 if s.get("length") else cine.infer_duration_sec(s)
        projected = reaction_hold_sec(s, source_duration) or source_duration
        for b, (st, en) in zip(s.get("beats") or [], cine.scene_beat_windows(s, projected)):
            n += 1
            raw_cam = str(b.get("camera") or "")
            raw_act = str(b.get("action") or "")
            cam, act = raw_cam, raw_act
            in_beat_keys: list[str] = []
            for k in list(s.get("refs") or []):
                if ("{" + k + "}") in raw_cam or ("{" + k + "}") in raw_act:
                    in_beat_keys.append(k)
            for k, nm in names.items():
                cam = cam.replace("{" + k + "}", nm)
                act = act.replace("{" + k + "}", nm)
            spk = str(b.get("speaker") or "")
            focus = str(b.get("focus") or spk)
            for k in (str(b.get("listener") or ""), focus, spk):
                if k and k not in in_beat_keys and not b.get("no_face"):
                    in_beat_keys.insert(0, k)
            cast_list = [] if b.get("no_face") else [cn.get(k) or names.get(k, k) for k in in_beat_keys]
            out.append({
                "idx": n, "speaker": cn.get(spk) or names.get(spk, spk), "line": str(b.get("line") or ""), "tone": str(b.get("tone") or ""),
                "listener": cn.get(b.get("listener")) or names.get(b.get("listener"), b.get("listener") or ""),
                "reaction": b.get("reaction") or "", "prop_state": b.get("prop_state") or s.get("prop_state") or "",
                "action": f"{cam}. {act}".strip(". "), "duration": round(en - st, 2),
                "shot_scale": str(b.get("scale") or "") or cine.infer_shot_scale({"action": cam}),
                "eyeline": str(b.get("eyeline") or "") or ("at_prop" if b.get("no_face") else ("each_other" if len(cast_list) >= 2 else "off_right")),
                "cast": cast_list, "refs": ([] if b.get("no_face") else in_beat_keys),
                "scene_id": s.get("scene_id"), "location": s.get("location"), "no_face": bool(b.get("no_face")),
                "emotion": b.get("emotion") or s.get("emotion"),
                "camera_angle": b.get("camera_angle") or s.get("camera_angle") or "",
                "speech_start": b.get("speech_start", s.get("speech_start", 0) if len(s["beats"]) == 1 else 0),
                "hook_type": b.get("hook_type") or (s.get("hook_type") if st == 0 else ""),
                "payoff_type": b.get("payoff_type") or (s.get("payoff_type") if b is s["beats"][-1] else ""),
            })
    return out


def _script_report(spec: FilmSpec, *, use_llm: bool = False) -> dict[str, Any]:
    """按实际剧本与预计剪辑节奏做六维审定。"""
    from filmkit import script_review as sr_mod

    ep_meta = {"title": spec.title, "story_text": spec.story_text or f"{spec.project_name} 第{spec.episode_num}集《{spec.title}》"}
    props_meta = [
        {"name": str(v.get("name") or k), "category": str(v.get("category") or "weapon"), "description": str(v.get("description") or "")}
        for k, v in (spec.prop_bible or {}).items()
    ]
    scenes_meta = [
        {"name": str(v.get("name") or k), "description": str(v.get("description") or "")}
        for k, v in (spec.scene_bible or {}).items()
    ]
    if use_llm:
        _p().load_gemini_credentials()
    # 整场戏的角色 key → 角色圣经中文名（按定妆描述对齐），避免审稿把英文名误报为未建档角色
    cn_names = _p()._cast_labels(spec)
    report = sr_mod.audit_script_smart(
        ep_meta, expand_scene_beats_for_review(spec.shots, cn_names),
        characters=spec.characters_meta or None,
        scenes=scenes_meta or None,
        props=props_meta or None,
        use_llm=use_llm,
    )
    report["review_risks"] = sr_mod.review_risks(report)
    # 版本同时绑定多拍动作、台词、出场角色、剧集身份和预计剪辑。生成素材不会变更剧本批准记录。
    report["review_id"] = digest({
        "slug": spec.slug, "title": spec.title, "story": ep_meta["story_text"],
        "shots": [_p()._shot_cache_spec(s) for s in spec.shots], "characters": spec.characters_meta,
        "props": props_meta, "scenes": scenes_meta, "script_hash": report["script_hash"],
    })
    return report


def review_script(spec: FilmSpec, *, use_llm: bool = False) -> dict[str, Any]:
    report = _script_report(spec, use_llm=use_llm)
    spec.film_dir.mkdir(parents=True, exist_ok=True)
    out_p = spec.film_dir / "script_review_report.json"
    write_record(out_p, report)
    _p().log(f"=== [SCRIPT REVIEW ({report['method']})] {spec.slug} 综合评分 {report['overall_score']}/100 | verdict={report['verdict']} ===")
    _p().log(f"  {report['summary']}")
    for f in report.get("findings") or []:
        tag = f"镜#{f['shot_idx']}" if f.get("shot_idx") else "全集"
        _p().log(f"  [{f['severity'].upper()}][{f['category']}][{tag}] {f['title']} -> {f['suggestion']}")
    _p().log(f"  审稿版本 {report['review_id']}，报告已保存 -> {out_p}")
    return report


SCRIPT_REVIEW_POLICIES = ("risk", "required", "warn")


def approve_script(spec: FilmSpec, *, review_id: str, note: str) -> None:
    """剧本批准独立于成片确认，仅匹配显式审阅的版本。"""
    report = _script_report(spec)
    if not note.strip():
        raise SystemExit("请填写人工审阅意见 --note")
    if review_id != report["review_id"] or not spec.shots:
        raise SystemExit("审稿版本缺失或剧本已变化，先运行 review 复核当前版本")
    saved = read_record(spec.film_dir / "script_review_report.json")
    if saved.get("review_id") != review_id:
        raise SystemExit("没有对应版本的审稿报告，先运行 review")
    decision = {
        "review_id": review_id, "note": note.strip(), "approved_at": time.time(),
        "risks": _combined_risks(report, saved), "review": saved,
    }
    history = spec.film_dir / ".versions" / "script_approvals"
    history.mkdir(parents=True, exist_ok=True)
    write_record(history / f"{digest(decision)}.json", decision)
    write_record(spec.film_dir / ".script_approved.json", decision)
    _p().log(f"已记录剧本审阅意见，版本 {review_id}")


def _combined_risks(report, saved):
    """同版深度审稿新增的阻断项需要一并复核；旧报告不能抵消本次规则结果。"""
    from filmkit.script_review import review_risks

    risks = list(report["review_risks"])
    if saved.get("review_id") == report["review_id"] and saved.get("method") == "llm+rules":
        risks.extend(review_risks(saved))
    return list(dict.fromkeys(risks))


def ensure_script_reviewed(spec: FilmSpec) -> dict[str, Any]:
    """统一脚本、规格与直接调用。始终从输入重算，历史高分报告不能替代人工批准。"""
    policy = (spec.script_review_policy or os.environ.get("FILMKIT_SCRIPT_REVIEW_POLICY") or "risk").strip().lower()
    if policy not in SCRIPT_REVIEW_POLICIES:
        raise ValueError(f"不支持的审稿设置 {policy}，请选择 risk、required 或 warn")
    if not spec.shots:
        raise SystemExit("没有可拍分镜")
    report = _script_report(spec)
    saved = read_record(spec.film_dir / "script_review_report.json")
    risks = report["review_risks"] = _combined_risks(report, saved)
    approval = read_record(spec.film_dir / ".script_approved.json")
    approved = (
        approval.get("review_id") == report["review_id"] and approval.get("risks") == risks
        and isinstance(approval.get("note"), str) and bool(approval["note"].strip())
        and isinstance(approval.get("review"), dict) and approval["review"].get("review_id") == report["review_id"]
    )
    spec.film_dir.mkdir(parents=True, exist_ok=True)
    # 不覆盖手工触发的深度审稿，单独保存本次开拍判断及逐镜建议。
    write_record(spec.film_dir / "pre_shoot_review.json", {**report, "approved": approved, "policy": policy})
    _p().log(f"[开拍审稿] {report['summary']} 复核事项 {len(risks)} 项，已批准={approved}")
    if not approved and (policy == "required" or (policy == "risk" and risks)):
        reasons = "\n".join(risks[:6]) or "当前要求人工审阅剧本"
        raise SystemExit(f"开拍前请复核剧本\n{reasons}\n运行 review 查看修改建议。"
                         "改稿重审或经人工复核后运行 approve-script 并填写 --review-id 和 --note。")
    return report


def polish_script(spec: FilmSpec, *, max_rounds: int = 2, target_score: int = 85) -> dict[str, Any]:
    """开拍前 0-GPU 多智能体编剧室真多轮打磨：审稿 -> 机械语态卡+潜台词定向重写 -> 重审打分闭环（保留历史最高分版本并产出可拍脚本）。"""
    from filmkit import writers_room as wr_mod

    _p().load_gemini_credentials()
    report = review_script(spec, use_llm=bool(os.environ.get("GEMINI_API_KEY")))
    total_sec = report["metrics"]["total_duration_sec"]

    # 把现有分场脚本规整为编剧室 initial_draft，直入 Stage 3 真多轮审稿-改稿闭环
    init_scenes = []
    for s in spec.shots:
        names = {**spec.person_of, **(s.get("cast_names") or {})}
        init_scenes.append({
            "scene_idx": int(s.get("idx") or len(init_scenes) + 1),
            "location": str(s.get("location") or ""),
            "cast": [str(names.get(k) or k) for k in (s.get("cast") or s.get("refs") or [])],
            "emotion": str(s.get("emotion") or "tension"),
            "conflict": str(s.get("conflict") or ""),
            "twist": str(s.get("twist") or ""),
            "sound_cue": str(s.get("sound") or ""),
            "beats": [
                {
                    "at": float(b.get("at") or 0.0),
                    "speaker": str(names.get(b.get("speaker") or "") or b.get("speaker") or ""),
                    "objective": str(b.get("objective") or ""),
                    "subtext": str(b.get("subtext") or ""),
                    "physical_tell": str(b.get("micro_acting") or b.get("action") or b.get("prompt") or ""),
                    "line": str(b.get("line") or b.get("dialogue") or ""),
                    "tone": str(b.get("tone") or ""),
                    "eyeline_hint": str(b.get("eyeline") or "near_axis"),
                }
                for b in (s.get("beats") or [s])
            ],
        })
    initial_draft = {
        "episode_title": spec.title,
        "logline": spec.story_text or f"{spec.project_name} 第{spec.episode_num}集《{spec.title}》",
        "revision_notes": [
            {"shot_idx": f["shot_idx"], "issue": f["title"], "rewrite_directive": f["suggestion"]}
            for f in report["findings"] if f["severity"] in ("error", "warn")
        ],
        "opening_candidates": report["metrics"]["viral"].get("opening_candidates", []),
        "hook_3s": str((init_scenes[0]["beats"][0].get("physical_tell") or init_scenes[0]["beats"][0].get("line")) if init_scenes and init_scenes[0].get("beats") else ""),
        "cliffhanger": str((init_scenes[-1]["beats"][-1].get("line") or init_scenes[-1]["beats"][-1].get("physical_tell")) if init_scenes and init_scenes[-1].get("beats") else ""),
        "scenes": init_scenes,
    }

    ledger_path = spec.film_dir.parent / f"_{spec.project_slug}_story_ledger.json"
    cur_ledger = {}
    if ledger_path.is_file():
        try:
            cur_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except Exception:
            cur_ledger = {}

    wr_result: dict[str, Any] | None = None
    if os.environ.get("GEMINI_API_KEY"):
        try:
            wr_result = wr_mod.run_writers_room(
                initial_draft["logline"],
                title=spec.title,
                episode_num=int(spec.episode_num or 1),
                genre=str(getattr(spec, "preset", "") or "古装历史悬疑精品短剧"),
                num_scenes=max(2, len(init_scenes)),
                characters=list(spec.characters_meta or []),
                story_ledger=cur_ledger,
                output_format="h3_scenes",
                max_rounds=max(1, int(max_rounds)),
                target_score=int(target_score),
                initial_draft=initial_draft,
                log_fn=_p().log,
            )
            ledger_path.write_text(json.dumps(wr_result["updated_story_ledger"], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            _p().log(f"[POLISH] 多智能体编剧室改稿跳过: {exc}")

    out_json = spec.film_dir / "script_polish_report.json"
    out_md = spec.film_dir / "script_polish_report.md"
    result: dict[str, Any] = {
        "slug": spec.slug,
        "title": spec.title,
        "total_duration_sec": total_sec,
        "initial_review": report,
        "rounds": (wr_result.get("rounds") if wr_result else [{"round": 1, "overall_score": report["overall_score"], "verdict": report["verdict"], "findings": report.get("findings") or []}]),
        "writers_room": wr_result,
    }
    spec.film_dir.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if wr_result:
        out_md.write_text(wr_mod.render_writers_room_markdown(wr_result), encoding="utf-8")
        h3_out = spec.film_dir / "polished_h3_scenes.json"
        h3_out.write_text(json.dumps(wr_result.get("director_spec") or {}, ensure_ascii=False, indent=2), encoding="utf-8")
        _p().log(f"[POLISH DONE] 多智能体编剧室终审 {wr_result['overall_score']}/100 ({len(wr_result['rounds'])} 轮) -> {out_md} | {h3_out}")
    else:
        notes = [f"- {f['issue']}。{f['rewrite_directive']}" for f in initial_draft["revision_notes"]]
        out_md.write_text(
            f"# 剧本打磨报告 · {spec.title}\n\n初审评分 {report['overall_score']}/100。未生成新稿，保留原稿与修改建议。\n\n"
            + "\n".join(notes) + "\n",
            encoding="utf-8",
        )
        _p().log(f"[POLISH DONE] 剧本打磨报告 -> {out_md} | {out_json}")
    return result


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m filmkit.production", description="单片制片公共流水线")
    ap.add_argument("script", help="制片脚本路径（只声明分镜/参考照/风格）")
    ap.add_argument("cmd", choices=["review", "approve-script", "polish", "preflight", "render", "rescore", "face-lock", "master", "confirm", "upscale", "all"])
    ap.add_argument("--script-review-policy", choices=SCRIPT_REVIEW_POLICIES, help="风险复核、逐稿批准或仅警告")
    ap.add_argument("--review-id", default="", help="已审阅的剧本版本")
    ap.add_argument("--shots", default="", help="只重拍这些镜号，逗号分隔（render 用）")
    ap.add_argument("--allow-qc-fail", action="store_true", help="仅封装本地审片版，含异常时禁止自动发布")
    ap.add_argument("--no-publish", action="store_true", help="不上传 MinIO、不同步演播台")
    ap.add_argument("--no-face-refine", action="store_true", help="upscale 时关闭超分后定向低分镜人脸精修")
    ap.add_argument("--engine", default="", choices=["", "seedvr2", "h3_latent"], help="upscale 超分后端（seedvr2 或 MiniMax-H3 原生 h3_latent）")
    ap.add_argument("--rounds", type=int, default=2, help="polish 多轮打磨轮数")
    ap.add_argument("--llm", action="store_true", help="review 时启用 LLM 深度编剧语义审稿")
    ap.add_argument("--fast", action="store_true", help="启用快速版 8 步 Turbo+SolAttn 单遍直拍（台词错读自动快补 1 遍）")
    ap.add_argument("--note", default="", help="剧本批准或成片确认时记录的意见")
    args = ap.parse_args(argv)
    if args.fast:
        os.environ["FILMKIT_FAST_TURBO"] = "1"
    spec, _ = _p().load_spec(args.script)
    if args.script_review_policy:
        spec.script_review_policy = args.script_review_policy
    if args.cmd not in ("preflight", "review", "polish"):
        spec.film_dir.mkdir(parents=True, exist_ok=True)
        _output_guard = lock_output(spec.film_dir)
    only = {int(x) for x in args.shots.split(",") if x.strip()} or None
    if args.cmd == "review":
        review_script(spec, use_llm=bool(args.llm))
    elif args.cmd == "approve-script":
        approve_script(spec, review_id=args.review_id, note=args.note)
    elif args.cmd == "polish":
        polish_script(spec, max_rounds=int(args.rounds))
    elif args.cmd == "preflight":
        preflight(spec)
    elif args.cmd == "render":
        _p().render(spec, only=only)
    elif args.cmd == "rescore":
        rescore(spec)
    elif args.cmd == "face-lock":
        _p().face_lock_raw(spec, only=only)
    elif args.cmd == "master":
        _p().master(spec, allow_qc_fail=args.allow_qc_fail, publish=not args.no_publish)
    elif args.cmd == "confirm":
        _p().confirm_story(spec, note=args.note)
    elif args.cmd == "upscale":
        _p().upscale(
            spec,
            publish=not args.no_publish,
            selective_face_refine=(False if args.no_face_refine else None),
            upscale_engine=(args.engine or None),
        )
    elif args.cmd == "all":
        preflight(spec)
        _p().render(spec, only=only)
        _p().master(spec, allow_qc_fail=args.allow_qc_fail, publish=not args.no_publish)


