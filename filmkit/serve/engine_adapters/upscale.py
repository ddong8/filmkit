"""SeedVR2 / FlashVSR 统一分段超分适配器（CLI 与 Studio 共享长镜防 OOM 分段保护）。"""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable


def _run_seedvr2_single(
    client: Any,
    cfg: dict[str, Any],
    models: dict[str, Any],
    src_path: Path,
    dst_path: Path,
    prefix: str,
) -> None:
    from filmkit import graphs

    up_res = client.upload(src_path)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)
    graph = graphs.seedvr2_graph(cfg, models, uploaded, prefix)
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=2400)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError("ComfyUI SeedVR2 超分已完成但未产出视频文件。")
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[0], dst_path)


def upscale_clip_via_seedvr2_impl(
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    flashvsr_fn: Callable[..., tuple[Path, str]] | None = None,
    client: Any = None,
    models: dict[str, Any] | None = None,
) -> tuple[Path, str]:
    """用 ComfyUI SeedVR2（或在 upscale_model='flashvsr_*' 时自动路由 FlashVSR）做原生音轨保真 1080P 超分。

    自动对超过 `upscale_segment_frames`（默认 121 帧，约 5 秒）的长镜头做按帧切段超分再无损回挂原音轨，
    防止 Seedance 10–15 秒长镜或 24GB 显卡在 Studio 侧单次超分触发 CPU/VRAM 内存墙。
    """
    from filmkit import graphs, video as vid
    from filmkit.comfy import ComfyClient

    if graphs.is_flashvsr_upscale(settings):
        if flashvsr_fn is None:
            from filmkit.serve.engines import upscale_clip_via_flashvsr
            flashvsr_fn = upscale_clip_via_flashvsr
        return flashvsr_fn(clip_path, settings, out_path, client=client)

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    upscale_res = int(settings.get("upscale_res") or 1080)
    src_w, src_h = vid.probe_resolution(clip_path, ffmpeg, ffprobe)
    if src_w > 0 and src_h > 0 and min(src_w, src_h) >= upscale_res:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if clip_path.resolve() != out_path.resolve():
            shutil.copy2(clip_path, out_path)
        return out_path, f"seedvr2:already_{src_w}x{src_h}"

    if client is None:
        host = (settings.get("comfy_host") or "").strip()
        if not host:
            raise RuntimeError("尚未配置 ComfyUI 地址，无法执行 SeedVR2 超分")
        client = ComfyClient(host, timeout=60)

    up_model = (settings.get("upscale_model") or "7b_fp16").strip()
    if models is None or "upscale" not in models:
        models, _ = graphs.resolve_all(client, {"engine": "external", "upscale_model": up_model}, with_upscale=True)

    if hasattr(client, "ensure_model_clean"):
        client.ensure_model_clean(f"upscale:{models.get('upscale', up_model)}")

    fps = float(settings.get("upscale_fps") or 24)
    seg_frames = int(settings.get("upscale_segment_frames", 121) or 0)
    total_frames = 0
    if seg_frames > 0:
        try:
            dur = vid.probe_duration(clip_path, ffmpeg, ffprobe)
            total_frames = int(round(dur * fps))
        except Exception:
            total_frames = 0

    color_corr = str(settings.get("upscale_color_correction") or "wavelet").strip().lower()
    if color_corr not in ("wavelet", "lab", "adain", "none"):
        color_corr = "wavelet"
    matte_blend = bool(settings.get("upscale_matte_blend", False))

    cfg = {
        "fps": int(round(fps)),
        "upscale_model": up_model,
        "upscale_res": upscale_res,
        "keep_native_audio": True,
        "color_correction": color_corr,
        "upscale_crf": int(settings.get("upscale_crf") or 14),
    }
    prefix_base = f"filmkit_sr_{uuid.uuid4().hex[:8]}"

    def _maybe_matte_blend(sr_file: Path) -> None:
        if not matte_blend:
            return
        try:
            vid.blend_upscale_matte(ffmpeg, clip_path, sr_file, sr_file, ffprobe=ffprobe)
        except Exception:
            pass

    if seg_frames <= 0 or total_frames <= seg_frames:
        _run_seedvr2_single(client, cfg, models, clip_path, out_path, prefix_base)
        _maybe_matte_blend(out_path)
        return out_path, f"seedvr2:{models.get('upscale', up_model)}"

    # 长镜按帧切段超分再无损拼接并回挂原片音轨
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="filmkit_sr_seg_") as td_s:
        td = Path(td_s)
        parts, _ = vid.split_by_frames(ffmpeg, clip_path, td, prefix_base, seg_frames, fps)
        up_parts: list[str] = []
        for idx, part_name in enumerate(parts):
            up_name = f"{prefix_base}_seg{idx:02d}_up.mp4"
            _run_seedvr2_single(
                client,
                cfg,
                models,
                td / part_name,
                td / up_name,
                f"{prefix_base}_seg{idx:02d}",
            )
            up_parts.append(up_name)
        merged = f"{prefix_base}_upcat.mp4"
        vid.concat_video(ffmpeg, td, up_parts, merged)
        final_tmp = f"{prefix_base}_final.mp4"
        vid.mux_audio_from(ffmpeg, td, merged, Path(clip_path).resolve(), final_tmp)
        shutil.move(str(td / final_tmp), str(out_path))
        _maybe_matte_blend(out_path)

    return out_path, f"seedvr2:{models.get('upscale', up_model)}"
