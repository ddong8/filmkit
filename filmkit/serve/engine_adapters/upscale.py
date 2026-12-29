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


def _try_run_h3_latent_upscale(
    client: Any,
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    ffmpeg: str,
    ffprobe: str | None,
    upscale_res: int,
) -> tuple[Path, str] | None:
    """尝试使用 MiniMax-H3 原生潜在空间 3D 超分（与 production.py 共享同一图与无损原音轨透传，无权重时返回 None 自动回退 SeedVR2）。"""
    from filmkit import graphs, video as vid

    lat_up = graphs.resolve_h3_latent_upscaler(client)
    if not lat_up:
        return None
    ref2va_up = graphs.resolve_ref2va_model(client, wanted="ref2va_bf16") or graphs.resolve_ref2va_model(client)
    if not ref2va_up:
        return None
    m_h3, _ = graphs.resolve_all(
        client,
        {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_up, "encoder": "int8"},
        with_upscale=False,
    )
    m_h3["h3_latent_upscaler"] = lat_up
    src_w, src_h = vid.probe_resolution(clip_path, ffmpeg, ffprobe)
    if src_w > 0 and src_h > 0:
        if src_w <= src_h:
            w_tgt = upscale_res
            h_tgt = int(round(upscale_res * src_h / src_w / 2.0)) * 2
        else:
            h_tgt = upscale_res
            w_tgt = int(round(upscale_res * src_w / src_h / 2.0)) * 2
    else:
        w_tgt, h_tgt = upscale_res, int(round(upscale_res * 16 / 9 / 2.0)) * 2

    fps = int(round(float(settings.get("upscale_fps") or 24)))
    dur = float(vid.probe_duration(clip_path, ffmpeg, ffprobe) or 5.0)
    length = max(39, int(round(dur * fps)))

    if hasattr(client, "ensure_model_clean"):
        client.ensure_model_clean(f"upscale:h3_latent:{lat_up}")

    up_vid = client.upload(clip_path)
    v_remote = up_vid["name"] if isinstance(up_vid, dict) else str(up_vid)
    lat_remote: str | None = None
    lat_local = clip_path.with_suffix(".latent")
    if lat_local.is_file() and lat_local.stat().st_size > 1024 and hasattr(client, "has_node") and client.has_node("LoadLatent"):
        up_lat = client.upload(lat_local)
        lat_remote = up_lat["name"] if isinstance(up_lat, dict) else str(up_lat)

    turbo_up = graphs.resolve_lora_model(client, wanted="turbo_fusion")
    l_cfg: dict[str, Any] = {
        "fps": fps,
        "sampler": "euler",
        "ref_image_size": "max",
        "upscale_crf": int(settings.get("upscale_crf") or 14),
        "shift_video": 12.0,
        "shift_audio": 3.0,
        "h3_safe_sage_attention": bool(hasattr(client, "has_node") and client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")),
    }
    if turbo_up:
        l_cfg["loras"] = [{"name": turbo_up, "strength": 1.0}]

    prompt_txt = str(settings.get("_upscale_prompt") or "High fidelity natural live-action cinema refinement.").strip()
    prefix = f"filmkit_h3lat_{uuid.uuid4().hex[:8]}"
    graph = graphs.h3_latent_upscale_graph(
        l_cfg,
        m_h3,
        prompt_txt,
        int(settings.get("_upscale_seed") or 42),
        v_remote,
        prefix,
        length=length,
        target_w=w_tgt,
        target_h=h_tgt,
        source_latent_name=lat_remote,
    )
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=2400)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError("ComfyUI H3 3D Latent 超分已完成但未产出视频文件。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[-1], out_path)
    return out_path, f"h3_latent:{lat_up}"


def upscale_clip_via_seedvr2_impl(
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    flashvsr_fn: Callable[..., tuple[Path, str]] | None = None,
    client: Any = None,
    models: dict[str, Any] | None = None,
) -> tuple[Path, str]:
    """用 ComfyUI SeedVR2（或按配置自动路由 MiniMax-H3 3D Latent Upscaler / FlashVSR）做原生音轨保真 1080P 超分。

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
            raise RuntimeError("尚未配置 ComfyUI 地址，无法执行超分")
        client = ComfyClient(host, timeout=60)

    # 三轨统一：Studio 设置 h3_upscale_engine="h3_latent" 时直接复用 production.py 同款 3D Latent Upscaler，
    # 未安装 3D 权重时优雅回退 SeedVR2 7B
    req_up_engine = str(settings.get("h3_upscale_engine") or "seedvr2").strip().lower()
    if req_up_engine in ("h3_latent", "latent_3d", "h3_3d"):
        h3_res = _try_run_h3_latent_upscale(
            client, clip_path, settings, out_path,
            ffmpeg=ffmpeg, ffprobe=ffprobe, upscale_res=upscale_res,
        )
        if h3_res is not None:
            return h3_res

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
