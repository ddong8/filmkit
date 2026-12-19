"""局部穿帮重绘（Video Inpainting）与真人视频表演驱动（LivePortrait + Wan VACE）执行模块：
1) 纯标准库 + FFmpeg 将前端画板框选/笔刷坐标渲染为带羽化边缘的灰度蒙版 PNG（零 PIL/cv2 依赖）；
2) 支持两种局部修复模式：
   - wan_vace：调用 ComfyUI Wan VACE 14B/1.3B 生成式视频局部重绘，仅重绘标红穿帮区域（畸形手、错道具、乱码招牌），完整保留未遮罩画面与原声；
   - delogo_clean：离线无 GPU 秒级局部擦除（FFmpeg delogo + 羽化平滑），适合去除水印、角落杂物与穿帮亮点；
3) 真人视频表演驱动：调用 ComfyUI-LivePortraitKJ 将用户自拍驱动视频的微表情、眨眼、头态 1:1 迁移到角色首帧/定妆照，并支持可选 Wan VACE 皮肤光影精修。
"""
from __future__ import annotations

import random
import uuid
from pathlib import Path
from typing import Any

from filmkit import graphs, video as vid


def normalize_mask_boxes(boxes: Any) -> list[dict[str, float]]:
    """清洗归一化矩形框列表 [{x, y, w, h}]（全部归一化到 0.0~1.0）。"""
    out: list[dict[str, float]] = []
    for b in (boxes or []):
        if not isinstance(b, dict):
            continue
        try:
            x = max(0.0, min(0.98, float(b.get("x", 0.0))))
            y = max(0.0, min(0.98, float(b.get("y", 0.0))))
            w = max(0.01, min(1.0 - x, float(b.get("w", 0.0))))
            h = max(0.01, min(1.0 - y, float(b.get("h", 0.0))))
        except (TypeError, ValueError):
            continue
        out.append({"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)})
    return out[:24]


def render_mask_png(
    ffmpeg: str,
    width: int,
    height: int,
    boxes: list[dict[str, float]],
    out_png: Path,
    *,
    strokes: list[dict[str, Any]] | None = None,
    feather: int = 10,
) -> Path:
    """用纯 FFmpeg 将归一化框选区与笔刷路径渲染为白底黑背景的羽化灰度蒙版 PNG（零 PIL/cv2 依赖）。"""
    w = max(64, int(width) - (int(width) % 2))
    h = max(64, int(height) - (int(height) % 2))
    norm_boxes = normalize_mask_boxes(boxes)

    # 把笔刷轨迹点离散为方形印章（每点一个半径框），统一交给 FFmpeg drawbox 高效光栅化
    stamp_boxes: list[tuple[int, int, int, int]] = []
    for b in norm_boxes:
        bx = max(0, int(round(b["x"] * w)))
        by = max(0, int(round(b["y"] * h)))
        bw = max(4, min(w - bx, int(round(b["w"] * w))))
        bh = max(4, min(h - by, int(round(b["h"] * h))))
        stamp_boxes.append((bx, by, bw, bh))

    for st in (strokes or [])[:16]:
        if not isinstance(st, dict):
            continue
        pts = st.get("points") or []
        rad = max(0.01, min(0.15, float(st.get("radius", 0.035))))
        rw = max(6, int(round(rad * w * 2)))
        rh = max(6, int(round(rad * h * 2)))
        for pt in pts[:60]:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                px = max(0, min(w - 2, int(round(float(pt[0]) * w)) - rw // 2))
                py = max(0, min(h - 2, int(round(float(pt[1]) * h)) - rh // 2))
                stamp_boxes.append((px, py, min(rw, w - px), min(rh, h - py)))

    if not stamp_boxes:
        raise ValueError("请先在画面上框选或涂抹需要修复/重绘的局部区域")

    vf_parts = [f"drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=white:t=fill" for bx, by, bw, bh in stamp_boxes]
    ft = max(0, min(40, int(feather)))
    if ft > 0:
        vf_parts.append(f"gblur=sigma={max(1.0, ft * 0.45):.1f}")
    vf_parts.append("format=rgb24")

    out_png.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        str(ffmpeg), "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=black:s={w}x{h}:d=0.1",
        "-frames:v", "1",
        "-vf", ",".join(vf_parts),
        str(out_png),
    ])
    return out_png


def inpaint_video_delogo_clean(
    ffmpeg: str,
    src_video: Path,
    boxes: list[dict[str, float]],
    out_video: Path,
    *,
    ffprobe: str | None = None,
) -> Path:
    """无 GPU 秒级局部擦除（FFmpeg delogo 边界插值修复，保留原音轨，适合去水印/Logo/小穿帮杂物）。"""
    src = Path(src_video)
    if not src.is_file():
        raise FileNotFoundError(f"原视频不存在: {src}")
    norm_boxes = normalize_mask_boxes(boxes)
    if not norm_boxes:
        raise ValueError("极速局部擦除需要至少 1 个矩形框选区域")

    fp = ffprobe or vid.find_ffprobe(ffmpeg)
    w, h = vid.probe_resolution(src, ffmpeg, fp)
    if w < 32 or h < 32:
        raise RuntimeError("无法探测原视频分辨率")

    filters: list[str] = []
    for b in norm_boxes:
        # delogo 要求严格在画幅内缩 >=1px 边界，否则 FFmpeg 会报参数越界
        bx = max(1, min(w - 6, int(round(b["x"] * w))))
        by = max(1, min(h - 6, int(round(b["y"] * h))))
        bw = max(4, min(w - bx - 1, int(round(b["w"] * w))))
        bh = max(4, min(h - by - 1, int(round(b["h"] * h))))
        filters.append(f"delogo=x={bx}:y={by}:w={bw}:h={bh}:show=0")

    out_video.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        str(ffmpeg), "-y", "-v", "error", "-i", str(src),
        "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-movflags", "+faststart",
        str(out_video),
    ])
    return out_video


def inpaint_video_wan_vace(
    comfy_host: str,
    src_video: Path,
    mask_png: Path,
    prompt_text: str,
    out_video: Path,
    *,
    denoise: float = 0.72,
    strength: float = 1.0,
    loras: list[dict[str, Any]] | None = None,
    ffmpeg: str | None = None,
) -> tuple[Path, str]:
    """GPU 生成式局部视频重绘（ComfyUI Wan VACE Video Inpainting，仅重绘蒙版区域并保留原声）。"""
    from filmkit.comfy import ComfyClient

    host = (comfy_host or "").strip()
    if not host:
        raise RuntimeError("请先连接 ComfyUI GPU 节点或登记常驻 GPU 集群节点")
    client = ComfyClient(host)
    if not client.has_node("WanVaceToVideo"):
        raise RuntimeError("当前 ComfyUI 节点未安装 WanVaceToVideo 节点，无法执行生成式局部重绘（可改选「极速局部擦除」或升级 ComfyUI）")

    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    w, h = vid.probe_resolution(src_video, ff, fp)
    dur = float(vid.probe_duration(src_video, ff, fp) or 3.5)
    fps = 16.0
    length = graphs.snap_len(max(17, int(round(dur * fps)) + 1), engine="wan22")

    models, _ = graphs.resolve_wan22_models(client, {})
    if not models.get("wan_vace"):
        raise RuntimeError("ComfyUI 缺少 Wan VACE 模型权重（wan2.1_vace_14B_fp8_e4m3fn.safetensors），请先在 GPU 节点下载")

    vid_up = client.upload(src_video)
    vid_ref = vid_up["name"] if isinstance(vid_up, dict) else str(vid_up)
    mask_up = client.upload(mask_png)
    mask_ref = mask_up["name"] if isinstance(mask_up, dict) else str(mask_up)
    seed = random.randint(1, 2**31 - 1)
    g = graphs.wan_vace_inpaint_graph(
        {"fps": fps, "gen_crf": 18},
        models,
        vid_ref,
        mask_ref,
        prompt_text.strip() or "clean natural seamless restoration matching surrounding lighting and texture",
        seed,
        length,
        filename_prefix=f"filmkit_vace_inpaint_{uuid.uuid4().hex[:6]}",
        width=w or 768,
        height=h or 1280,
        fps=fps,
        denoise=denoise,
        strength=strength,
        loras=loras,
    )
    pid = client.submit(g)
    entry = client.wait(pid, timeout=1800)
    outs = ComfyClient.outputs(entry, kinds=("videos", "gifs"))
    if not outs:
        raise RuntimeError("Wan VACE 局部重绘完成但未返回视频输出")
    out_video.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[-1], out_video)
    return out_video, "wan_vace:inpaint"


def drive_performance_liveportrait(
    comfy_host: str,
    source_image: Path,
    driving_video: Path,
    out_video: Path,
    *,
    driving_multiplier: float = 1.0,
    eye_retargeting: bool = True,
    lip_retargeting: bool = True,
    relative_motion: bool = True,
    stitching: bool = True,
    use_vace_refine: bool = False,
    refine_prompt: str = "",
    denoise: float = 0.40,
    ffmpeg: str | None = None,
) -> tuple[Path, str]:
    """真人自拍视频表演驱动（ComfyUI-LivePortraitKJ 1:1 表情/眨眼/头态迁移 + 可选 Wan VACE 皮肤光影精修）。"""
    from filmkit.comfy import ComfyClient

    host = (comfy_host or "").strip()
    if not host:
        raise RuntimeError("请先连接 ComfyUI GPU 节点或登记常驻 GPU 集群节点")
    client = ComfyClient(host)
    if not client.has_node("LivePortraitProcess"):
        raise RuntimeError(
            "当前 ComfyUI 节点未安装 ComfyUI-LivePortraitKJ 插件，请在常驻 GPU 节点重新运行 setup_permanent_gpu.sh 安装"
        )

    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    w, h = vid.probe_resolution(source_image, ff, fp)
    dur = float(vid.probe_duration(driving_video, ff, fp) or 4.0)
    fps = 24.0

    vace_models = None
    actually_vace = False
    if use_vace_refine and client.has_node("WanVaceToVideo"):
        try:
            vm, _ = graphs.resolve_wan22_models(client, {})
            if vm.get("wan_vace"):
                vace_models = vm
                actually_vace = True
        except Exception:
            vace_models = None

    src_up = client.upload(source_image)
    src_ref = src_up["name"] if isinstance(src_up, dict) else str(src_up)
    drv_up = client.upload(driving_video)
    drv_ref = drv_up["name"] if isinstance(drv_up, dict) else str(drv_up)
    seed = random.randint(1, 2**31 - 1)
    g = graphs.liveportrait_driving_graph(
        {"fps": fps, "width": w or 768, "height": h or 1280, "length": int(round(dur * 16)) + 1, "gen_crf": 18},
        src_ref,
        drv_ref,
        filename_prefix=f"filmkit_liveportrait_{uuid.uuid4().hex[:6]}",
        fps=fps,
        driving_multiplier=driving_multiplier,
        eye_retargeting=eye_retargeting,
        lip_retargeting=lip_retargeting,
        relative_motion=relative_motion,
        stitching=stitching,
        use_vace_refine=actually_vace,
        vace_models=vace_models,
        refine_prompt=refine_prompt,
        denoise=denoise,
        seed=seed,
    )
    pid = client.submit(g)
    entry = client.wait(pid, timeout=1800)
    outs = ComfyClient.outputs(entry, kinds=("videos", "gifs"))
    if not outs:
        raise RuntimeError("LivePortrait 表演驱动完成但未返回视频输出")
    out_video.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[-1], out_video)
    return out_video, ("liveportrait+vace" if actually_vace else "liveportrait:driving")
