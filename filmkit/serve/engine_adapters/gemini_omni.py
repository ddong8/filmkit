"""Google Gemini Omni Interactions API 多图原照锁脸视频适配器（含 VLM + ASR 联合质检与真人锁脸）。"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import shutil
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Callable


def build_pixel_face_crop(src_img: Path, out_path: Path) -> Path | None:
    """从真人/角色原照直接做纯像素级高清晰人脸特写裁切（零 AI 重绘），为 Gemini Omni reference_to_video 提供高分辨率五官细节。"""
    src = Path(src_img)
    if not src.is_file():
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        import cv2  # type: ignore

        img = cv2.imread(str(src))
        if img is not None and img.size > 0:
            h, w = img.shape[:2]
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if xml.is_file():
                det = cv2.CascadeClassifier(str(xml))
                faces = det.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(48, 48))
                if len(faces) > 0:
                    fx, fy, fw, fh = max(faces, key=lambda r: int(r[2]) * int(r[3]))
                    side = int(round(max(fw, fh) * 1.95))
                    side = max(128, min(side, min(w, h)))
                    cx = int(fx + fw * 0.5)
                    cy = int(fy + fh * 0.48)
                    x1 = max(0, min(w - side, cx - side // 2))
                    y1 = max(0, min(h - side, cy - side // 2))
                    crop = img[y1 : y1 + side, x1 : x1 + side]
                    if crop.size > 0 and cv2.imwrite(str(out_path), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95]):
                        return out_path
    except Exception:
        pass

    try:
        from filmkit import video as vid

        ff = vid.find_ffmpeg(None)
        vf = r"crop=min(iw\,ih)*0.56:min(iw\,ih)*0.56:(iw-min(iw\,ih)*0.56)/2:ih*0.10"
        vid.run([ff, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_path)])
        if out_path.is_file() and out_path.stat().st_size > 512:
            return out_path
    except Exception:
        pass
    return None


def _ordinal_word(idx: int) -> str:
    words = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth"}
    return words.get(idx, f"#{idx}")


def build_gemini_omni_prompt(
    prompt: str,
    split_speaker_fn: Callable[[str], tuple[str, str]],
    *,
    aspect: str = "vertical",
    duration: float = 5.0,
    resolution: str = "720p",
    task: str = "reference_to_video",
    char_ref_slots: list[tuple[str, list[int], str]] | None = None,
    scene_ref_slot: int | None = None,
    has_last_frame: bool = False,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
    portrait_look: str = "auto",
) -> str:
    """构造贴合 Google Gemini Omni Interactions API 最佳实践的自然语言提示词。"""
    ratio_map = {
        "vertical": ("9:16", "vertical portrait", "720x1280" if resolution == "720p" else "1080x1920" if resolution == "1080p" else "360x640"),
        "square": ("1:1", "square", "720x720" if resolution == "720p" else "1080x1080" if resolution == "1080p" else "360x360"),
        "landscape": ("16:9", "horizontal widescreen", "1280x720" if resolution == "720p" else "1920x1080" if resolution == "1080p" else "640x360"),
    }
    ratio_str, orient_str, dims_str = ratio_map.get((aspect or "vertical").strip().lower(), ratio_map["vertical"])
    dur_sec = max(3, min(15, int(round(float(duration or 5.0)))))
    res_clean = resolution if resolution in ("360p", "720p", "1080p") else "720p"

    parts: list[str] = [
        f"Format: strictly {orient_str} {ratio_str} video ({dims_str}, {res_clean}), {dur_sec} seconds, 24fps."
    ]
    if task == "image_to_video":
        if has_last_frame:
            parts.append("Use the first provided image strictly as the exact starting frame and transition smoothly into the second provided image as the ending frame.")
        else:
            parts.append("Use the provided image strictly as the exact first frame throughout, preserving the subject identity, clothing, and background layout.")
    else:
        for label, slots, look in (char_ref_slots or []):
            if not slots:
                continue
            if len(slots) == 1:
                slot_phrase = f"the {_ordinal_word(slots[0])} reference photograph"
            else:
                slot_phrase = " and ".join(f"the {_ordinal_word(s)}" for s in slots) + " reference photographs"
            look_clause = f" ({look.strip()[:160]})" if (look or "").strip() else ""
            parts.append(
                f"Feature the EXACT person '{label}' from {slot_phrase}{look_clause} — preserve 100% of their real facial bone structure, "
                "eyes, nose, mouth, hairline, wrinkles, skin texture, age, and exact clothing details across every frame with zero identity drift."
            )
        if scene_ref_slot:
            parts.append(
                f"Set the action inside the exact real environment, architecture, lighting, and props from the {_ordinal_word(scene_ref_slot)} reference photograph."
            )

    clean_prompt = (prompt or "").strip()
    if clean_prompt:
        parts.append(clean_prompt)
    if (acting or "").strip():
        parts.append(f"Performance & facial expression: {acting.strip()}.")
    if (motion or "").strip():
        parts.append(f"Camera movement: {motion.strip()}, subtle organic handheld breathing.")

    spk_name, spoken_line = split_speaker_fn(dialogue)
    if spoken_line:
        v_desc = ""
        if speaker_info and (speaker_info.get("look") or speaker_info.get("role")):
            v_desc = f" matching {speaker_info.get('role') or speaker_info.get('name') or spk_name}"
        space_clause = f" ({voice_space.strip()} acoustics)" if (voice_space or "").strip() else ""
        spk_who = f"{spk_name}" if spk_name else "The speaking character"
        parts.append(
            f"{spk_who} starts speaking promptly around 0.4 seconds and finishes cleanly before the clip ends, "
            f"speaking in clear, natural standard Mainland Mandarin Chinese with accurate four tones, steady crisp enunciation, "
            f"zero foreign accent, and zero slurred dialect{v_desc}{space_clause}, with crisp synchronized lip movement: \"{spoken_line}\" "
            "Speak EVERY single Chinese character completely and clearly with no dropped or truncated words."
        )
        listeners = [c for c in (other_cast or []) if c and c != spk_name]
        if listeners:
            parts.append(
                f"{', '.join(listeners)} listen and react naturally in complete silence without speaking."
            )
    else:
        parts.append("Completely silent with NO speech, NO dialogue, and NO narration.")

    if (sfx or "").strip():
        parts.append(f"Only realistic live ambient sound: {sfx.strip()}.")
    elif not has_bgm:
        parts.append("Only realistic live on-set ambient sound matching the environment.")

    from filmkit.serve import engines as _eng
    genre_rule = (_eng.GENRE_DIRECTING_RULES.get((preset or "").strip(), {}) or {}).get("shot")
    if genre_rule:
        parts.append(genre_rule)

    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized:
        parts.append("Consistent art direction across all frames, no text, no subtitles, no watermark.")
    else:
        from filmkit import cinematography as _cine
        skin_txt = _cine.video_skin_look_clause(portrait_look, preset=preset, commercial_native=True)
        tail = f"{skin_txt}, " if skin_txt else ""
        parts.append(f"{tail}no background music, no text, no subtitles, no watermark.")
    return " ".join(parts)


def animate_via_gemini_omni(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    split_speaker_fn: Callable[[str], tuple[str, str]],
    upscale_fn: Callable[..., tuple[Path, str]],
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
    upscale: bool | None = None,
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
    vlm_qc: bool | None = None,
    shot_scale: str = "",
) -> tuple[Path, str]:
    """官方 Google Gemini Omni (Interactions API `POST /v1beta/interactions`) 原照多图锁脸视频引擎。"""
    from filmkit.pipeline import audio_sync as audio_sync_mod, face_lock as face_lock_mod, vlm_qc as vlm_qc_mod
    from filmkit.pipeline.dialogue import _resolve_gemini_api_key

    api_key = (settings.get("video_api_key") or "").strip() or _resolve_gemini_api_key(settings)
    if not api_key:
        raise RuntimeError("Gemini Omni 缺少 Gemini API Key（请在环境变量 GEMINI_API_KEY 或设置中配置）。")
    api_base = (
        (settings.get("video_api_base_url") or "").strip()
        if (settings.get("video_api_base_url") or "").strip() and (settings.get("video_i2v_engine") == "gemini_omni")
        else ""
    ) or (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip()
    api_base = api_base.rstrip("/")
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    from filmkit import google_models as gm

    raw_omni = (settings.get("gemini_omni_model") or "").strip()
    model = gm.pick_best_model("omni", api_key, explicit=raw_omni, api_base=api_base, proxy_secret=proxy_secret)
    task_pref = (settings.get("gemini_omni_task") or "auto").strip().lower()
    do_face_crop = bool(settings.get("gemini_omni_face_crop", True))
    resolution = (settings.get("gemini_omni_resolution") or "720p").strip().lower()
    if resolution not in ("360p", "720p", "1080p"):
        resolution = "720p"

    char_items: list[tuple[Path, str]] = []
    seen_p: set[Path] = set()
    labels_in = list(ref_image_labels or [])
    for idx_r, rp in enumerate(ref_image_paths or []):
        p = Path(rp)
        if p.is_file() and p not in seen_p:
            seen_p.add(p)
            lbl = (labels_in[idx_r] if idx_r < len(labels_in) else "").strip() or p.stem
            char_items.append((p, lbl))
    scene_p = Path(scene_ref_path) if (scene_ref_path and Path(scene_ref_path).is_file()) else None
    has_first = bool(image_path and Path(image_path).is_file())
    has_last = bool(last_frame_path and Path(last_frame_path).is_file())

    if task_pref == "image_to_video":
        effective_task = "image_to_video"
    elif task_pref == "reference_to_video":
        effective_task = "reference_to_video"
    else:
        effective_task = "reference_to_video" if (char_items or scene_p) else "image_to_video"

    if effective_task == "image_to_video" and not has_first:
        if char_items or scene_p:
            effective_task = "reference_to_video"
        else:
            raise RuntimeError("Gemini Omni 图生视频模式需要静态首帧图，或为角色/场景上传参考原照以使用多图锁脸。")

    temp_crops: list[Path] = []
    input_images: list[Path] = []
    char_ref_slots: list[tuple[str, list[int], str]] = []
    scene_ref_slot: int | None = None

    try:
        if effective_task == "reference_to_video":
            chosen_chars = char_items[:2]
            reserve_for_scene = 1 if scene_p else 0
            max_char_slots = 6 - reserve_for_scene
            allow_crop = do_face_crop and (len(chosen_chars) * 2 <= max_char_slots)
            for ci, (cp, lbl) in enumerate(chosen_chars):
                if len(input_images) >= max_char_slots:
                    break
                slots: list[int] = []
                input_images.append(cp)
                slots.append(len(input_images))
                if allow_crop and len(input_images) < max_char_slots:
                    crop_tmp = out_path.with_suffix(f".omni_fc{ci}_{uuid.uuid4().hex[:5]}.jpg")
                    made = build_pixel_face_crop(cp, crop_tmp)
                    if made and made.is_file():
                        temp_crops.append(made)
                        input_images.append(made)
                        slots.append(len(input_images))
                look_hint = ""
                if speaker_info and (speaker_info.get("name") == lbl):
                    look_hint = str(speaker_info.get("look") or "")
                char_ref_slots.append((lbl, slots, look_hint))
            if scene_p and len(input_images) < 6:
                input_images.append(scene_p)
                scene_ref_slot = len(input_images)
            if not input_images and has_first and image_path:
                input_images.append(Path(image_path))
                effective_task = "image_to_video"
        else:
            assert image_path is not None
            input_images.append(Path(image_path))
            if has_last and last_frame_path:
                input_images.append(Path(last_frame_path))

        if not input_images:
            raise RuntimeError("Gemini Omni 缺少可用参考图，请上传角色原照、场景空景图或静态首帧图。")

        base_prompt = build_gemini_omni_prompt(
            prompt,
            split_speaker_fn,
            aspect=aspect,
            duration=duration,
            resolution=resolution,
            task=effective_task,
            char_ref_slots=char_ref_slots,
            scene_ref_slot=scene_ref_slot,
            has_last_frame=(effective_task == "image_to_video" and has_last),
            dialogue=dialogue,
            acting=acting,
            speaker_info=speaker_info,
            other_cast=other_cast,
            sfx=sfx,
            voice_space=voice_space,
            preset=preset,
            motion=motion,
            has_bgm=has_bgm,
            portrait_look=str(settings.get("portrait_look") or "auto"),
        )

        img_parts: list[dict[str, str]] = []
        for ip in input_images:
            mime = mimetypes.guess_type(str(ip))[0] or "image/jpeg"
            img_parts.append({
                "type": "image",
                "mime_type": mime,
                "data": base64.b64encode(ip.read_bytes()).decode("ascii"),
            })

        hdrs = {"User-Agent": "filmkit/1.0", "Content-Type": "application/json"}
        if proxy_secret:
            hdrs["X-Proxy-Secret"] = proxy_secret
        get_hdrs = {k: v for k, v in hdrs.items() if k != "Content-Type"}

        def _invoke_once(cur_prompt: str, dst_file: Path) -> None:
            body = {
                "model": model,
                "input": [*img_parts, {"type": "text", "text": cur_prompt}],
                "generation_config": {"video_config": {"task": effective_task}},
                "background": True,
            }
            payload = json.dumps(body).encode("utf-8")
            last_err: Exception | None = None
            for attempt in range(3):
                t0 = time.time()
                try:
                    req = urllib.request.Request(
                        f"{api_base}/v1beta/interactions?key={api_key}",
                        data=payload,
                        headers=hdrs,
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=180) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    iid = data.get("id")
                    if not iid:
                        raise RuntimeError(f"Gemini Omni 未返回 interaction id: {str(data)[:240]}")
                    while data.get("status") in ("in_progress", "queued", "running", "pending", None):
                        if time.time() - t0 > 300:
                            raise RuntimeError("Gemini Omni 生成轮询超时 (300s)")
                        time.sleep(4.0)
                        greq = urllib.request.Request(
                            f"{api_base}/v1beta/interactions/{iid}?key={api_key}",
                            headers=get_hdrs,
                            method="GET",
                        )
                        with urllib.request.urlopen(greq, timeout=120) as gr:
                            data = json.loads(gr.read().decode("utf-8"))
                    if data.get("status") != "completed":
                        err_obj = data.get("error") or data
                        raise RuntimeError(f"Gemini Omni 任务未完成 ({data.get('status')}): {json.dumps(err_obj, ensure_ascii=False)[:320]}")

                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    saved = False
                    for st_item in (data.get("steps") or []):
                        for c in (st_item.get("content") or []):
                            if isinstance(c, dict) and c.get("type") == "video":
                                if c.get("data"):
                                    dst_file.write_bytes(base64.b64decode(c["data"]))
                                    saved = True
                                    break
                                if c.get("uri"):
                                    uri = str(c["uri"])
                                    g_prefix = "https://generativelanguage.googleapis.com"
                                    dl_url = (api_base + uri[len(g_prefix):]) if uri.startswith(g_prefix) else uri
                                    sep = "&" if "?" in dl_url else "?"
                                    if "key=" not in dl_url:
                                        dl_url = f"{dl_url}{sep}key={api_key}"
                                    if "alt=media" not in dl_url:
                                        dl_url += "&alt=media"
                                    dreq = urllib.request.Request(dl_url, headers=get_hdrs, method="GET")
                                    with urllib.request.urlopen(dreq, timeout=180) as dr:
                                        dst_file.write_bytes(dr.read())
                                    saved = True
                                    break
                        if saved:
                            break
                    if not saved or not dst_file.is_file() or dst_file.stat().st_size < 10_000:
                        raise RuntimeError(f"Gemini Omni 已完成但未返回有效视频内容: {list(data.keys())}")
                    return
                except urllib.error.HTTPError as e:
                    err_body = e.read().decode("utf-8", errors="replace")[:320]
                    last_err = RuntimeError(f"Gemini Omni API 错误 ({e.code}): {err_body}")
                    if e.code in (400, 401, 403, 404):
                        raise last_err from e
                except Exception as e:
                    last_err = e
                    if "INVALID_ARGUMENT" in str(e) or "SAFETY" in str(e).upper():
                        raise
                if attempt < 2:
                    time.sleep(5.0 * (attempt + 1))
            assert last_err is not None
            raise last_err

        do_vlm_qc = bool(settings.get("vlm_qc_enabled", True)) if vlm_qc is None else bool(vlm_qc)
        _, spoken_line = split_speaker_fn(dialogue)
        do_asr_qc = bool(settings.get("asr_qc_enabled", do_vlm_qc)) and bool(spoken_line) and (vlm_qc is not False)
        max_qc_retries = max(0, min(2, int(settings.get("vlm_qc_max_retries", 1)))) if (do_vlm_qc or do_asr_qc) else 0
        do_upscale = bool(settings.get("upscale_enabled", False)) if upscale is None else bool(upscale)
        can_upscale = do_upscale and bool((settings.get("comfy_host") or "").strip())
        raw_best = out_path.with_suffix(".omni_raw.mp4") if can_upscale else out_path
        qc_ref_img = input_images[0] if input_images else None

        cur_prompt = base_prompt
        best_score = -1.0
        best_rank: tuple[int, float] = (-1, -1.0)
        best_tmp: Path | None = None
        best_issues: list[str] = []
        qc_suffix = ""
        try:
            for attempt in range(max_qc_retries + 1):
                cand_file = raw_best if attempt == 0 else out_path.with_suffix(f".omni_qcr{attempt}.mp4")
                _invoke_once(cur_prompt, cand_file)
                if not do_vlm_qc and not do_asr_qc:
                    best_tmp = cand_file
                    break
                qc = (
                    vlm_qc_mod.evaluate_shot_clip(
                        cand_file,
                        first_frame_path=qc_ref_img,
                        ref_face_paths=[Path(it[0]) for it in (char_items or []) if it and it[0]],
                        prompt_context=prompt,
                        preset=preset,
                        settings=settings,
                    )
                    if do_vlm_qc
                    else {"passed": True, "skipped": True, "overall_score": 10.0}
                )
                asr = (
                    audio_sync_mod.evaluate_shot_audio(cand_file, spoken_line, settings=settings)
                    if do_asr_qc
                    else {"passed": True, "skipped": True, "match_ratio": 1.0}
                )
                from filmkit.pipeline import motion_qc as motion_qc_mod

                dyn = (
                    motion_qc_mod.evaluate_clip_dynamics(cand_file, has_speech=bool(spoken_line))
                    if do_vlm_qc
                    else {"ok": True, "skipped": True, "dynamics_score": 0.75}
                )
                gnm_info = (dyn.get("gnm_face") or {}) if not dyn.get("skipped") else {}
                gnm_active = bool(gnm_info and not gnm_info.get("skipped"))
                gnm_hard_fail = bool(
                    gnm_active and (
                        gnm_info.get("lip_frozen_flag")
                        or gnm_info.get("dead_stare_flag")
                        or gnm_info.get("face_distortion_flag")
                    )
                )
                v_score = float(qc.get("overall_score") or (10.0 if qc.get("passed") else 0.0))
                a_score = float(asr.get("match_ratio") or 1.0) * 10.0
                score = v_score if asr.get("skipped") else (a_score if qc.get("skipped") else round(0.6 * v_score + 0.4 * a_score, 2))
                if not dyn.get("skipped"):
                    dyn_delta = (float(dyn.get("dynamics_score") or 0.75) - 0.72) * 2.0
                    if dyn.get("stiff_flag"):
                        dyn_delta -= 1.2
                    if gnm_hard_fail:
                        dyn_delta -= 1.2
                    score = round(score + dyn_delta, 2)
                all_passed = bool(qc.get("passed", True)) and bool(asr.get("passed", True)) and (not gnm_hard_fail) and (not bool(dyn.get("stiff_flag")))
                all_skipped = bool(qc.get("skipped", True)) and bool(asr.get("skipped", True)) and bool(dyn.get("skipped", True))
                rank = (1 if all_passed else 0, score)
                if best_tmp is None or rank >= best_rank:
                    best_rank = rank
                    best_score = score
                    if best_tmp and best_tmp != cand_file and best_tmp != raw_best:
                        best_tmp.unlink(missing_ok=True)
                    best_tmp = cand_file
                    tags: list[str] = []
                    if not qc.get("skipped"):
                        tags.append(f"+qc{v_score:.1f}" + (f"r{attempt}" if attempt > 0 else ""))
                    if not asr.get("skipped"):
                        tags.append(f"+asr{float(asr.get('match_ratio') or 0):.2f}")
                    if gnm_active:
                        tags.append(f"+gnm{float(gnm_info.get('gnm_face_score') or 0):.2f}")
                    qc_suffix = "".join(tags) + ("" if (all_passed or all_skipped) else "!")
                    best_issues = list(qc.get("issues") or []) + list(asr.get("issues") or []) + (list(dyn.get("issues") or []) if not dyn.get("skipped") else [])
                if all_passed or all_skipped or attempt >= max_qc_retries:
                    break
                next_prompt = base_prompt
                if not qc.get("passed") and not qc.get("skipped"):
                    next_prompt = vlm_qc_mod.build_reroll_prompt(next_prompt, str(qc.get("fix_hint") or ""))
                if not asr.get("passed") and not asr.get("skipped"):
                    next_prompt = audio_sync_mod.build_audio_reroll_prompt(next_prompt, asr)
                if gnm_hard_fail or bool(dyn.get("stiff_flag")):
                    gnm_hint = "Confident expressive eye gaze with near-axis front-facing clarity, bright eye catchlights, vivid facial micro-expressions, natural blinking, clear mouth articulation synced to spoken Chinese dialogue, organic head and body motion."
                    next_prompt = vlm_qc_mod.build_reroll_prompt(next_prompt, gnm_hint)
                cur_prompt = next_prompt
            if best_tmp and best_tmp != raw_best and best_tmp.is_file():
                shutil.move(str(best_tmp), str(raw_best))
            if qc_suffix.endswith("!") and str(settings.get("qc_fail_policy") or "warn").strip().lower() == "block":
                raw_best.unlink(missing_ok=True)
                raise RuntimeError(
                    f"该镜重抽 {max_qc_retries + 1} 次仍未通过质检（{'; '.join(map(str, best_issues))[:240]}），"
                    "已按「质检不合格不入片」策略丢弃，请调整描述后重拍"
                )
        finally:
            for attempt in range(1, max_qc_retries + 1):
                leftover = out_path.with_suffix(f".omni_qcr{attempt}.mp4")
                if leftover != raw_best:
                    leftover.unlink(missing_ok=True)

        fl_suffix = ""
        if char_items and raw_best.is_file():
            applied, _ = face_lock_mod.apply_shot_face_lock(
                raw_best, char_items, settings, shot_scale=shot_scale,
            )
            if applied:
                fl_suffix = "+fl"

        mode_short = "r2v" if effective_task == "reference_to_video" else "i2v"
        base_tag = f"gemini_omni:{model}:{mode_short}{qc_suffix}{fl_suffix}"
        if can_upscale:
            try:
                _, sr_tag = upscale_fn(raw_best, settings, out_path)
                return out_path, f"{base_tag}+{sr_tag}"
            finally:
                raw_best.unlink(missing_ok=True)
        return out_path, base_tag
    finally:
        for tc in temp_crops:
            tc.unlink(missing_ok=True)
