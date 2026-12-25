"""火山方舟 Ark (Seedance 2.0 / 2.5) 异步视频任务适配器（含可选质检与统一真人锁脸钩子）。"""
from __future__ import annotations

import base64
import json
import mimetypes
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from filmkit.speech import resolve_speaker
from filmkit.pipeline.dialogue import sanitize_mandarin_dialogue_text

MOTION_NATURAL_MAP: dict[str, str] = {
    "locked_static": "locked-off static camera",
    "static": "steady static tripod camera",
    "rack_focus": "stationary camera executing a crisp shallow-depth rack focus",
    "truck_left": "smooth lateral tracking left",
    "truck_right": "smooth lateral tracking right",
    "dolly_out": "smooth backward dolly pull widening the frame",
    "pull_out": "smooth backward dolly pull widening the frame",
    "zoom_out": "smooth backward pull widening the frame",
    "pan_left": "smooth horizontal pan left on a fluid head",
    "pan_right": "smooth horizontal pan right on a fluid head",
    "pan": "smooth horizontal pan on a fluid head",
    "pedestal_up": "smooth upward pedestal rise",
    "pedestal_down": "smooth downward pedestal movement",
    "tilt_up": "smooth upward camera tilt",
    "tilt_down": "smooth downward camera tilt",
    "arc_orbit": "gentle constant-distance arc around the subject",
    "orbit": "gentle constant-distance arc around the subject",
    "tracking": "smooth lateral Steadicam tracking shot",
    "handheld": "grounded eye-level handheld camera with subtle organic breathing",
    "whip_pan": "crisp motivated horizontal whip-pan",
    "dolly_in": "gentle slow dolly push-in",
    "push_in": "gentle slow push-in",
    "zoom_in": "gentle slow push-in",
    "zoom_in_handheld": "gentle handheld push-in with subtle organic breathing",
    "shock_zoom": "decisive dramatic push-in",
}

SCALE_NATURAL_MAP: dict[str, str] = {
    "wide": "wide establishing shot",
    "medium_wide": "medium-wide shot",
    "two_shot": "two-shot",
    "medium": "medium shot",
    "ots": "over-the-shoulder shot",
    "closeup": "close-up shot",
    "extreme_closeup": "extreme macro close-up",
}

ANGLE_NATURAL_MAP: dict[str, str] = {
    "eye_level": "eye-level angle",
    "low_angle": "low-angle perspective",
    "high_angle": "high-angle perspective",
    "over_shoulder": "over-the-shoulder perspective",
    "dutch": "subtle Dutch tilt angle",
}


def naturalize_camera_enum(raw_val: str, table: dict[str, str]) -> str:
    """将代码下划线摄影枚举转译为自然电影语言，防止原始标识符直出到视频模型。"""
    raw = str(raw_val or "").strip()
    if not raw:
        return ""
    key = raw.lower()
    if key in table:
        return table[key]
    if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", key):
        return key.replace("_", " ")
    return raw


def _encode_data_url(img_path: Path) -> str:
    mime = mimetypes.guess_type(str(img_path))[0] or "image/png"
    b64_img = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64_img}"


def extract_ark_video_url(data: dict[str, Any]) -> str:
    content = data.get("content")
    if isinstance(content, dict):
        u = content.get("video_url") or content.get("url")
        if isinstance(u, str) and u.strip():
            return u.strip()
        if isinstance(u, dict) and isinstance(u.get("url"), str):
            return u["url"].strip()
    elif isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            u = item.get("video_url") or item.get("url")
            if isinstance(u, str) and u.strip():
                return u.strip()
            if isinstance(u, dict) and isinstance(u.get("url"), str):
                return u["url"].strip()
    for k in ("video_url", "url"):
        val = data.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    arr = data.get("data")
    if isinstance(arr, list) and arr and isinstance(arr[0], dict):
        u = arr[0].get("video_url") or arr[0].get("url")
        if isinstance(u, str) and u.strip():
            return u.strip()
    return ""


def build_volc_ark_prompt(
    prompt: str,
    split_speaker_fn: Callable[[str], tuple[str, str]],
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    motion: str = "",
    preset: str = "",
    has_bgm: bool = False,
    has_first_frame: bool = False,
    portrait_look: str = "auto",
) -> str:
    parts: list[str] = []
    clean_prompt = (prompt or "").strip()
    insert_only = "Insert detail only" in clean_prompt
    if clean_prompt:
        parts.append(clean_prompt)
    if not has_first_frame and speaker_info and not insert_only:
        look = str(speaker_info.get("look") or "").strip()
        name = str(speaker_info.get("name") or "").strip()
        if look:
            parts.append(f"Character appearance anchor ({name or 'lead'}): {look[:200]}.")
    if (motion or "").strip():
        parts.append(f"Camera movement: {naturalize_camera_enum(motion, MOTION_NATURAL_MAP)}.")
    if (acting or "").strip() and not insert_only:
        parts.append(f"Performance & expression: {acting.strip()}.")
    spk_name, spoken_line = split_speaker_fn(dialogue)
    spoken_line = sanitize_mandarin_dialogue_text(spoken_line)
    spk_name = resolve_speaker(spk_name or (speaker_info or {}).get("name"), other_cast)
    if spoken_line and insert_only:
        parts.append(f'{spk_name or "The speaker"} speaks off-screen in standard Mainland Mandarin Chinese: "{spoken_line}"')
    elif spoken_line:
        who = spk_name or "The speaker"
        parts.append(
            f"{who} speaks naturally in clear standard Mainland Mandarin Chinese with accurate four tones, "
            f"crisp enunciation, and synchronized lip movement, completing every word cleanly before the clip ends: \"{spoken_line}\""
        )
        listeners = [c.strip() for c in (other_cast or []) if spk_name and c and c.strip() != spk_name]
        if listeners:
            parts.append(f"{', '.join(listeners)} listen silently without speaking.")
    if (sfx or "").strip():
        parts.append(f"Ambient foley sound: {sfx.strip()}.")
    from filmkit.serve import engines as _eng
    genre_rule = (_eng.GENRE_DIRECTING_RULES.get((preset or "").strip(), {}) or {}).get("shot")
    if genre_rule and not insert_only:
        parts.append(genre_rule)
    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized or insert_only:
        parts.append("Consistent art direction across all frames, no text, no subtitles, no watermark.")
    else:
        from filmkit import cinematography as _cine
        skin_txt = _cine.video_skin_look_clause(portrait_look, preset=preset, commercial_native=True)
        tail = f"{skin_txt}, " if skin_txt else ""
        tail += "no background music, no text, no subtitles, no watermark." if not has_bgm else "no text, no subtitles, no watermark."
        parts.append(tail)
    return " ".join(p for p in parts if p).strip() or "Cinematic shot, natural movement."


def group_shots_for_multishot(
    shots: list[dict[str, Any]],
    *,
    max_duration: float = 15.0,
    max_cuts: int = 4,
) -> list[list[dict[str, Any]]]:
    """将相邻同场景且适合连续演出的分镜自动编组为原生多镜块（供 Seedance 2.0/2.5 与 Kling 3.0 Multi-Shot 使用）。

    编组条件：
    1) 后续分镜显式标记 link_prev=True，或与前一镜共享同一非空 scene_id；
    2) 组内累计时长不超过 max_duration（Seedance 2.0 / Kling 3.0 默认 15s，Seedance 2.5 可到 30s）；
    3) 单组最多 max_cuts 个切镜（默认 4 镜，Kling 3.0 最高支持 6 镜），防止单次生成过度拥挤。
    """
    if not shots:
        return []
    cap_dur = max(5.0, float(max_duration or 15.0))
    cap_cuts = max(1, int(max_cuts or 4))
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_dur = 0.0

    for sh in shots:
        sh_dur = max(1.5, float(sh.get("duration") or 4.0))
        if not cur:
            cur = [sh]
            cur_dur = sh_dur
            continue
        prev = cur[-1]
        prev_scene = str(prev.get("scene_id") or "").strip()
        cur_scene = str(sh.get("scene_id") or "").strip()
        same_scene = bool(sh.get("link_prev")) or (bool(prev_scene) and prev_scene == cur_scene)
        if same_scene and len(cur) < cap_cuts and (cur_dur + sh_dur) <= cap_dur + 0.01:
            cur.append(sh)
            cur_dur += sh_dur
        else:
            groups.append(cur)
            cur = [sh]
            cur_dur = sh_dur
    if cur:
        groups.append(cur)
    return groups


def build_volc_ark_multishot_prompt(
    sub_shots: list[dict[str, Any]],
    split_speaker_fn: Callable[[str], tuple[str, str]],
    *,
    preset: str = "",
    has_bgm: bool = False,
    portrait_look: str = "auto",
) -> tuple[str, float, bool]:
    """构造火山方舟 Seedance 2.0 / 2.5 原生多镜连续世界提示词，返回 (prompt, total_duration, want_audio)。

    在单次潜空间视频生成内完成多角度正反打/反应切镜，从根本上消除逐镜拼接产生的环境光漂移与“每 5 秒重绘世界”割裂感。
    """
    parts: list[str] = [
        "Multi-shot continuous cinema sequence in ONE unified physical world: "
        "maintain 100% identical character faces, hairstyles, outfits, props, room layout, "
        "practical light direction, and strict 180-degree eye-line axis across every internal cut."
    ]
    from filmkit.serve import engines as _eng
    clock = 0.0
    want_audio = False
    for idx, seg in enumerate(sub_shots, 1):
        seg_dur = max(1.5, float(seg.get("duration") or 4.0))
        t0, t1 = clock, clock + seg_dur
        clock = t1
        scale = naturalize_camera_enum(str(seg.get("shot_scale") or ""), SCALE_NATURAL_MAP)
        angle = naturalize_camera_enum(str(seg.get("camera_angle") or ""), ANGLE_NATURAL_MAP)
        cam_tag = ", ".join(x for x in (scale, angle) if x)
        header = f"[Shot {idx} | {t0:.1f}s-{t1:.1f}s" + (f" | {cam_tag}]" if cam_tag else "]")
        seg_bits: list[str] = [header]
        p_txt = _eng.directed_action(seg)
        if p_txt:
            seg_bits.append(p_txt)
        motion = str(seg.get("motion") or "").strip()
        if motion:
            seg_bits.append(f"Camera: {naturalize_camera_enum(motion, MOTION_NATURAL_MAP)}.")
        acting = str(seg.get("acting") or "").strip()
        if acting and "Insert detail only" not in p_txt:
            seg_bits.append(f"Acting: {acting}.")
        dial = str(seg.get("dialogue") or "").strip()
        spk, line = split_speaker_fn(dial)
        spk = resolve_speaker(spk, seg.get("cast"))
        line = sanitize_mandarin_dialogue_text(line)
        if line:
            want_audio = True
            who = spk or "Speaker"
            delivery = "off-screen" if "Insert detail only" in p_txt else "with synced lips"
            seg_bits.append(f'{who} speaks naturally in clear standard Mainland Mandarin Chinese {delivery}: "{line}"')
            others = [c.strip() for c in (seg.get("cast") or []) if spk and c and c.strip() != spk]
            if others and delivery != "off-screen":
                seg_bits.append(f"{', '.join(others)} listen silently with closed lips.")
        sfx = str(seg.get("sfx") or "").strip()
        if sfx:
            want_audio = True
            seg_bits.append(f"Foley: {sfx}.")
        parts.append(" ".join(seg_bits))

    genre_rule = (_eng.GENRE_DIRECTING_RULES.get((preset or "").strip(), {}) or {}).get("shot")
    if genre_rule:
        parts.append(genre_rule)
    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized:
        parts.append("Consistent art direction across all cuts, no text, no subtitles, no watermark.")
    else:
        from filmkit import cinematography as _cine
        skin_txt = _cine.video_skin_look_clause(portrait_look, preset=preset, commercial_native=True)
        tail = f"{skin_txt}, " if skin_txt else ""
        tail += "no background music, no text, no subtitles, no watermark." if not has_bgm else "no text, no subtitles, no watermark."
        parts.append(tail)
    return "\n".join(parts), clock, want_audio


def animate_via_volc_ark(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    split_speaker_fn: Callable[[str], tuple[str, str]],
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    motion: str = "",
    preset: str = "",
    has_bgm: bool = False,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    multi_shot_segments: list[dict[str, Any]] | None = None,
    shot_scale: str = "",
) -> tuple[Path, str]:
    """火山方舟 Ark (Seedance 2.0 / 2.5) 异步视频任务协议:
    - 创建: POST {base_url}/contents/generations/tasks
    - 轮询: GET  {base_url}/contents/generations/tasks/{task_id}
    - 鉴权: Authorization: Bearer <VOLC_ARK_API_KEY>
    - 支持无首帧图直接文本/场景参考出片（规避个人实名账号传人脸图隐私风控 400）、原生音画同出与可选真人锁脸。
    """
    from filmkit.pipeline import face_lock as face_lock_mod

    base_url = (settings.get("video_api_base_url") or "").strip().rstrip("/")
    api_key = (settings.get("video_api_key") or "").strip()
    model = (settings.get("video_api_model") or "doubao-seedance-2-5-flash-261115").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置火山方舟 Ark Base URL 或 API Key，请先在「系统设置」填写。")

    if base_url.endswith("/contents/generations/tasks"):
        create_url = base_url
    elif re.search(r"/v\d+$", base_url):
        create_url = f"{base_url}/contents/generations/tasks"
    else:
        create_url = f"{base_url}/api/v3/contents/generations/tasks"

    has_first = bool(image_path and Path(image_path).is_file())
    has_last = bool(last_frame_path and Path(last_frame_path).is_file())
    has_scene = bool(scene_ref_path and Path(scene_ref_path).is_file())
    is_multishot = bool(multi_shot_segments and len(multi_shot_segments) >= 2)

    portrait_look = str(settings.get("portrait_look") or "auto")
    if is_multishot:
        ark_prompt, ms_dur, want_audio = build_volc_ark_multishot_prompt(
            list(multi_shot_segments or []),
            split_speaker_fn,
            preset=preset,
            has_bgm=has_bgm,
            portrait_look=portrait_look,
        )
        eff_duration = ms_dur if ms_dur > 0 else float(duration or 10.0)
    else:
        ark_prompt = build_volc_ark_prompt(
            prompt,
            split_speaker_fn,
            dialogue=dialogue,
            acting=acting,
            speaker_info=speaker_info,
            other_cast=other_cast,
            sfx=sfx,
            motion=motion,
            preset=preset,
            has_bgm=has_bgm,
            has_first_frame=has_first,
            portrait_look=portrait_look,
        )
        eff_duration = float(duration or 5.0)
        _, spoken_line = split_speaker_fn(dialogue)
        want_audio = bool(spoken_line or (sfx or "").strip())

    content_items: list[dict[str, Any]] = [{"type": "text", "text": ark_prompt}]
    if has_first and image_path is not None:
        content_items.append({
            "type": "image_url",
            "image_url": {"url": _encode_data_url(Path(image_path))},
            "role": "first_frame",
        })
        if has_last and last_frame_path is not None:
            content_items.append({
                "type": "image_url",
                "image_url": {"url": _encode_data_url(Path(last_frame_path))},
                "role": "last_frame",
            })
    elif has_scene and scene_ref_path is not None:
        content_items.append({
            "type": "image_url",
            "image_url": {"url": _encode_data_url(Path(scene_ref_path))},
            "role": "reference_image",
        })

    ratio = {"vertical": "9:16", "square": "1:1", "landscape": "16:9"}.get(aspect, "9:16")
    max_dur = 30 if "2-5" in model.lower() or "2.5" in model.lower() else 15
    dur = max(4, min(max_dur, int(round(eff_duration))))
    resolution = (
        str(settings.get("volc_seedance_resolution") or os.environ.get("VOLC_SEEDANCE_RESOLUTION") or "720p").strip()
        or "720p"
    )

    payload: dict[str, Any] = {
        "model": model,
        "content": content_items,
        "ratio": ratio,
        "resolution": resolution,
        "duration": dur,
        "generate_audio": want_audio,
    }
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    req = urllib.request.Request(
        create_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:320]
        raise RuntimeError(f"火山方舟视频任务提交失败 ({e.code}): {body}") from e

    video_url = extract_ark_video_url(res)
    task_id = str(res.get("id") or res.get("task_id") or "").strip()
    if not video_url:
        if not task_id:
            raise RuntimeError(f"火山方舟未返回任务 ID: {str(res)[:240]}")
        poll_url = f"{create_url}/{task_id}"
        deadline = time.time() + 600
        transient_errs = 0
        while time.time() < deadline:
            time.sleep(3)
            preq = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {api_key}"}, method="GET")
            try:
                with urllib.request.urlopen(preq, timeout=45) as pr:
                    pres = json.loads(pr.read().decode("utf-8"))
                transient_errs = 0
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")[:300]
                if e.code in (429, 500, 502, 503, 504) and transient_errs < 3:
                    transient_errs += 1
                    time.sleep(min(10, 2 * transient_errs))
                    continue
                raise RuntimeError(f"火山方舟任务轮询失败 ({e.code}): {body}") from e
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
                if transient_errs < 3:
                    transient_errs += 1
                    time.sleep(min(10, 2 * transient_errs))
                    continue
                raise RuntimeError(f"火山方舟任务轮询网络异常: {e}") from e
            status = str(pres.get("status") or "").lower()
            if status in ("failed", "error", "canceled", "cancelled", "expired"):
                err_obj = pres.get("error") or pres
                raise RuntimeError(f"火山方舟视频生成失败 ({status}): {str(err_obj)[:320]}")
            video_url = extract_ark_video_url(pres)
            if video_url or status in ("succeeded", "completed", "done"):
                break
        if not video_url:
            raise RuntimeError(f"火山方舟任务超时或未返回成片链接 (task_id={task_id})")

    if not video_url.lower().startswith(("http://", "https://")):
        raise RuntimeError(f"火山方舟返回了非法的成片下载地址: {video_url[:120]}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    last_dl_err: Exception | None = None
    for dl_attempt in range(2):
        try:
            with urllib.request.urlopen(video_url, timeout=180) as vr:
                out_path.write_bytes(vr.read())
            last_dl_err = None
            break
        except urllib.error.HTTPError as e:
            last_dl_err = e
            if e.code in (429, 500, 502, 503, 504) and dl_attempt == 0:
                time.sleep(2)
                continue
            raise RuntimeError(f"火山方舟下载成片失败 ({e.code})") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_dl_err = e
            if dl_attempt == 0:
                time.sleep(2)
                continue
            raise RuntimeError(f"火山方舟下载成片网络异常: {e}") from e
    if last_dl_err is not None:
        raise RuntimeError(f"火山方舟下载成片失败: {last_dl_err}") from last_dl_err
    if not out_path.is_file() or out_path.stat().st_size < 10_000:
        raise RuntimeError("火山方舟下载的成片文件为空或损坏。")

    fl_suffix = ""
    if settings.get("face_lock_enabled", False) and ref_image_paths:
        labels_in = list(ref_image_labels or [])
        char_items = [
            (Path(rp), (labels_in[i] if i < len(labels_in) else "").strip() or Path(rp).stem)
            for i, rp in enumerate(ref_image_paths)
            if Path(rp).is_file()
        ]
        applied, _ = face_lock_mod.apply_shot_face_lock(
            out_path, char_items, settings, shot_scale=shot_scale,
        )
        if applied:
            fl_suffix = "+fl"

    if is_multishot:
        tag_prefix = "volc_ark_multishot_audio" if want_audio else "volc_ark_multishot"
    else:
        tag_prefix = "volc_ark_audio" if want_audio else "volc_ark"
    return out_path, f"{tag_prefix}{fl_suffix}:{model}"
