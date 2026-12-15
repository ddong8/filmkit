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
) -> str:
    parts: list[str] = []
    clean_prompt = (prompt or "").strip()
    if clean_prompt:
        parts.append(clean_prompt)
    if not has_first_frame and speaker_info:
        look = str(speaker_info.get("look") or "").strip()
        name = str(speaker_info.get("name") or "").strip()
        if look:
            parts.append(f"Character appearance anchor ({name or 'lead'}): {look[:200]}.")
    if (motion or "").strip():
        parts.append(f"Camera movement: {motion.strip()}.")
    if (acting or "").strip():
        parts.append(f"Performance & expression: {acting.strip()}.")
    spk_name, spoken_line = split_speaker_fn(dialogue)
    if spoken_line:
        who = spk_name or "The speaker"
        parts.append(
            f"{who} speaks naturally in clear standard Mainland Mandarin Chinese with accurate four tones, "
            f"crisp enunciation, and synchronized lip movement, completing every word cleanly before the clip ends: \"{spoken_line}\""
        )
        listeners = [c for c in (other_cast or []) if c and c != spk_name]
        if listeners:
            parts.append(f"{', '.join(listeners)} listen silently without speaking.")
    if (sfx or "").strip():
        parts.append(f"Ambient foley sound: {sfx.strip()}.")
    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized:
        parts.append("Consistent art direction across all frames, no text, no subtitles, no watermark.")
    else:
        parts.append(
            "Authentic live-action cinematography, natural skin texture, zero beauty filter, "
            "no background music, no text, no subtitles, no watermark."
            if not has_bgm
            else "Authentic live-action cinematography, natural skin texture, zero beauty filter, no text, no subtitles, no watermark."
        )
    return " ".join(p for p in parts if p).strip() or "Cinematic shot, natural movement."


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
    model = (settings.get("video_api_model") or "doubao-seedance-2-0-mini-260615").strip()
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
    )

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
    dur = max(4, min(max_dur, int(round(float(duration or 5.0)))))
    resolution = (
        str(settings.get("volc_seedance_resolution") or os.environ.get("VOLC_SEEDANCE_RESOLUTION") or "720p").strip()
        or "720p"
    )
    _, spoken_line = split_speaker_fn(dialogue)
    want_audio = bool(spoken_line or (sfx or "").strip())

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
        applied, _ = face_lock_mod.apply_shot_face_lock(out_path, char_items, settings)
        if applied:
            fl_suffix = "+fl"

    tag_prefix = "volc_ark_audio" if want_audio else "volc_ark"
    return out_path, f"{tag_prefix}{fl_suffix}:{model}"
