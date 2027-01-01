"""真人生物特征逐帧锁脸后处理模块（FaceFusion 3.x + HyperSwap 256 + GPEN-BFR-512 + XSeg 遮挡蒙版）。

解决纯视频扩散模型在生成真实人物（尤其亲属/熟人）时中后段变脸、远景五官漂移的问题：
- 默认模型 `hyperswap_1b_256`（256px 原生高保真，比 128px inswapper 更好保留皱纹与侧脸角度）+ `512x512` pixel boost；
- 默认配合 `gpen_bfr_512`（blend=65）还原真实皮肤毛孔与年龄皱纹，避免磨皮塑料感；
- 默认开启 `box + occlusion`（`xseg_3`）遮挡蒙版，防止筷子、水杯、手部遮挡穿模；
- 支持单人单通道锁脸与多人分通道串联锁脸（按 left-right 位置或 gender 精准区分角色，互不串脸）；
- 自动复用原始视频无损音轨，确保原生对白与环境声零损失；未安装 FaceFusion 环境时可按 fail_open 安全降级跳过。
"""
from __future__ import annotations

import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from filmkit import video as vid

DEFAULT_FACE_LOCK_MODEL = "hyperswap_1b_256"
DEFAULT_FACE_LOCK_PIXEL_BOOST = "512x512"
DEFAULT_FACE_LOCK_ENHANCER = "gpen_bfr_512"
DEFAULT_FACE_LOCK_ENHANCER_BLEND = 65
DEFAULT_FACE_LOCK_OCCLUDER = "xseg_3"
DEFAULT_FACE_LOCK_MASK_BLUR = 0.30
DEFAULT_FACE_LOCK_COLOR_MATCH = True
DEFAULT_FACE_LOCK_TEMPORAL_BLEND = 0.0
DEFAULT_FACE_LOCK_ANGLE_ADAPTIVE = True
DEFAULT_FACE_LOCK_SKIP_SIM = 0.62
DEFAULT_FACE_LOCK_REF_DISTANCE = 0.60

_FACE_LOCK_REGION_LIST = (
    "skin", "left-eyebrow", "right-eyebrow", "left-eye", "right-eye",
    "nose", "mouth", "upper-lip", "lower-lip",
)


def resolve_adaptive_enhancer_blend(base_blend: int, shot_scale: str = "", *, angle_adaptive: bool = True) -> int:
    """按景别适度收敛面部增强权重：特写保留高清晰五官与眼神光，中/远景温和收敛防过锐但不发糊。"""
    blend = max(0, min(100, int(base_blend)))
    if not angle_adaptive:
        return blend
    sc = (shot_scale or "").strip().lower()
    if sc in ("wide", "long", "establishing"):
        return min(blend, 45)
    if sc in ("medium", "medium_wide", "ots"):
        return min(blend, 58)
    return blend


_FACE_BBOX_PROBE = r'''
import json, os, sys
sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1])
from facefusion import state_manager
from facefusion.vision import read_static_image
for k, v in (('execution_providers', ['cpu']), ('execution_device_ids', ['0']), ('execution_thread_count', 4),
    ('download_providers', ['github', 'huggingface']), ('download_scope', 'lite'),
    ('face_detector_model', 'yolo_face'), ('face_detector_size', '640x640'), ('face_detector_score', 0.35),
    ('face_detector_angles', [0]), ('face_detector_margin', [0, 0, 0, 0]),
    ('face_landmarker_model', '2dfan4'), ('face_landmarker_score', 0.35)):
    state_manager.init_item(k, v)
from facefusion.face_creator import get_many_faces
out = {}
for p in sys.argv[2:]:
    fs = list(get_many_faces([read_static_image(p)]) or [])
    if not fs:
        out[p] = None
        continue
    f = max(fs, key=lambda x: float((x.bounding_box[2] - x.bounding_box[0]) * (x.bounding_box[3] - x.bounding_box[1])))
    out[p] = [float(x) for x in f.bounding_box]
print(json.dumps(out))
'''


def detect_largest_face_bbox(image_paths: list[Path], facefusion_dir: str = "") -> dict[str, list[float] | None]:
    """用本机 FaceFusion yolo_face 检测每张图里最大的人脸框 [x1, y1, x2, y2]；环境缺失或异常时返回空字典。"""
    env_pair = resolve_facefusion_env(facefusion_dir)
    paths = [str(Path(p).resolve()) for p in image_paths if Path(p).is_file()]
    if env_pair is None or not paths:
        return {}
    ff_dir, py_bin = env_pair
    try:
        r = subprocess.run([str(py_bin), "-c", _FACE_BBOX_PROBE, str(ff_dir), *paths], cwd=str(ff_dir),
                           capture_output=True, text=True, timeout=60 + 20 * len(paths))
        lines = [ln for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
        return json.loads(lines[-1]) if (r.returncode == 0 and lines) else {}
    except Exception:
        return {}


def make_face_closeup_ref(
    src: Path,
    dst: Path,
    *,
    bbox: list[float] | None = None,
    context: float = 2.2,
    out_size: int = 1024,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
) -> Path | None:
    """从角色定妆照直接裁出头肩大脸特写参考图（只裁剪放大、不重新生成，身份零漂移）。

    实测：定妆照里脸越小，MiniMax-H3 在整场戏里锁脸越差（脸高 262px 的角色 ArcFace 0.80+，185px 的只有 0.53），
    把大脸特写与全身照一起作为同一人的参考传入可补足五官细节。
    """
    src, dst = Path(src), Path(dst)
    if not src.is_file():
        return None
    if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size > 10_000:
        return dst
    if bbox is None:
        bbox = (detect_largest_face_bbox([src]) or {}).get(str(src.resolve()))
    if not bbox:
        return None
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    iw, ih = vid.probe_resolution(src, ff, fp)
    x1, y1, x2, y2 = [float(v) for v in bbox]
    fw, fh = x2 - x1, y2 - y1
    side = min(float(iw), float(ih), max(fw, fh) * float(context))
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0 + fh * 0.18  # 略往下带上脖颈与衣领，保留服装轮廓线索
    left = int(round(max(0.0, min(iw - side, cx - side / 2.0))))
    top = int(round(max(0.0, min(ih - side, cy - side / 2.0))))
    s = int(round(side))
    dst.parent.mkdir(parents=True, exist_ok=True)
    vid.run([ff, "-y", "-v", "error", "-i", str(src), "-vf",
             f"crop={s}:{s}:{left}:{top},scale={out_size}:{out_size}:flags=lanczos", "-q:v", "2", str(dst)])
    return dst if dst.is_file() and dst.stat().st_size > 10_000 else None


def default_execution_providers() -> list[str]:
    """按运行平台自动选择最稳定高速的推理后端：NVIDIA 用 cuda，其余（含 macOS Apple Silicon）用 cpu（规避 CoreML 编译 gpen_bfr_512 失败）。"""
    if shutil.which("nvidia-smi"):
        return ["cuda"]
    return ["cpu"]


def resolve_facefusion_env(facefusion_dir: str = "") -> tuple[Path, Path] | None:
    """定位本机 FaceFusion 3.x 安装目录与对应 Python 解释器。"""
    candidates: list[Path] = []
    for raw in (
        facefusion_dir,
        os.environ.get("FILMKIT_FACEFUSION_DIR") or "",
        str(Path.home() / ".filmkit" / "facefusion"),
    ):
        s = (raw or "").strip()
        if s:
            candidates.append(Path(s).expanduser())
    for d in candidates:
        entry = d / "facefusion.py"
        if not entry.is_file():
            continue
        for py in (d / ".venv" / "bin" / "python", d / ".venv" / "Scripts" / "python.exe", Path(sys.executable)):
            if py.is_file():
                return d, py
    return None


def build_facefusion_cmd(
    ff_dir: Path,
    py_bin: Path,
    source_path: Path,
    target_path: Path,
    out_path: Path,
    *,
    swapper_model: str = DEFAULT_FACE_LOCK_MODEL,
    pixel_boost: str = DEFAULT_FACE_LOCK_PIXEL_BOOST,
    enhancer_model: str = DEFAULT_FACE_LOCK_ENHANCER,
    enhancer_blend: int = DEFAULT_FACE_LOCK_ENHANCER_BLEND,
    selector_mode: str = "one",
    selector_order: str = "left-right",
    selector_gender: str = "auto",
    reference_position: int | None = None,
    reference_frame: int = 0,
    reference_distance: float = DEFAULT_FACE_LOCK_REF_DISTANCE,
    occluder_model: str = DEFAULT_FACE_LOCK_OCCLUDER,
    mask_blur: float = DEFAULT_FACE_LOCK_MASK_BLUR,
    angle_adaptive: bool = DEFAULT_FACE_LOCK_ANGLE_ADAPTIVE,
    shot_scale: str = "",
    providers: list[str] | None = None,
    threads: int = 4,
    video_quality: int = 92,
) -> list[str]:
    """构造 FaceFusion 3.x headless-run 命令行参数（纯函数，便于单测验证）。"""
    enh = (enhancer_model or "").strip()
    use_enh = bool(enh and enh.lower() not in ("none", "off", "false"))
    processors = ["face_swapper", "face_enhancer"] if use_enh else ["face_swapper"]

    cmd: list[str] = [
        str(py_bin),
        str(ff_dir / "facefusion.py"),
        "headless-run",
        "-s", str(source_path),
        "-t", str(target_path),
        "-o", str(out_path),
        "--processors", *processors,
        "--face-swapper-model", (swapper_model or DEFAULT_FACE_LOCK_MODEL).strip(),
        "--face-swapper-pixel-boost", (pixel_boost or DEFAULT_FACE_LOCK_PIXEL_BOOST).strip(),
    ]
    if use_enh:
        blend = resolve_adaptive_enhancer_blend(int(enhancer_blend), shot_scale=shot_scale, angle_adaptive=angle_adaptive)
        cmd += [
            "--face-enhancer-model", enh,
            "--face-enhancer-blend", str(blend),
        ]

    mode = (selector_mode or "one").strip().lower()
    if mode not in ("one", "many", "reference"):
        mode = "one"
    cmd += [
        "--face-selector-mode", mode,
        "--face-selector-order", (selector_order or "left-right").strip(),
    ]
    gender = (selector_gender or "auto").strip().lower()
    if gender in ("male", "female"):
        cmd += ["--face-selector-gender", gender]
    if mode == "reference":
        pos = max(0, int(reference_position or 0))
        dist = max(0.05, min(1.0, round(float(reference_distance) / 0.05) * 0.05))
        cmd += [
            "--reference-face-position", str(pos),
            "--reference-frame-number", str(max(0, int(reference_frame))),
            "--reference-face-distance", f"{dist:.2f}",
        ]

    eff_blur = max(float(mask_blur), 0.40) if angle_adaptive else float(mask_blur)
    blur = max(0.0, min(1.0, round(eff_blur / 0.05) * 0.05))
    if angle_adaptive:
        cmd += [
            "--face-mask-types", "box", "occlusion", "region",
            "--face-mask-regions", *_FACE_LOCK_REGION_LIST,
        ]
    else:
        cmd += ["--face-mask-types", "box", "occlusion"]
    cmd += [
        "--face-occluder-model", (occluder_model or DEFAULT_FACE_LOCK_OCCLUDER).strip(),
        "--face-mask-blur", f"{blur:.2f}",
        "--output-video-encoder", "libx264",
        "--output-video-quality", str(max(50, min(100, int(video_quality)))),
        "--execution-providers", *(providers or default_execution_providers()),
        "--execution-thread-count", str(max(1, min(16, int(threads)))),
        "--log-level", "warn",
    ]
    return cmd


def _apply_post_color_and_stabilize(
    ffmpeg: str | None,
    ffprobe: str | None,
    orig_video: Path,
    locked_video: Path,
    st: dict[str, Any],
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """对锁脸产物执行原片环境光色温对齐 + 亮部防油光 + 温和时序防闪烁，原地安全替换。"""
    color_match = bool(st.get("face_lock_color_match", DEFAULT_FACE_LOCK_COLOR_MATCH))
    tb = float(st.get("face_lock_temporal_blend", DEFAULT_FACE_LOCK_TEMPORAL_BLEND) or 0.0)
    if not ffmpeg or (not color_match and tb <= 0.01):
        return {"color_match": False, "temporal_blend": 0.0}
    tmp_post = locked_video.with_name(f".{locked_video.stem}_postmatch{locked_video.suffix}")
    try:
        vid.match_face_lock_color_and_stabilize(
            ffmpeg,
            orig_video,
            locked_video,
            tmp_post,
            ffprobe=ffprobe,
            color_match=color_match,
            temporal_blend=tb,
            matte_protect=True,
        )
        if tmp_post.is_file() and tmp_post.stat().st_size > 10_000:
            shutil.move(str(tmp_post), str(locked_video))
            return {"color_match": color_match, "temporal_blend": round(tb, 3)}
    except Exception as exc:
        log(f"[face-lock] 光影对齐后处理失败，保留锁脸原产物: {exc}")
    finally:
        tmp_post.unlink(missing_ok=True)
    return {"color_match": False, "temporal_blend": 0.0}


def _remux_original_audio(ffmpeg: str, locked_video: Path, original_video: Path, dst: Path) -> None:
    """将锁脸后的视频画面与原片无损音轨封装在一起，保证原声对白与环境声 0 衰减。"""
    tmp = dst.with_suffix(".remux.mp4")
    cmd = [
        ffmpeg, "-y",
        "-i", str(locked_video),
        "-i", str(original_video),
        "-map", "0:v:0",
        "-map", "1:a?",
        "-c:v", "copy",
        "-c:a", "copy",
        "-shortest",
        "-movflags", "+faststart",
        str(tmp),
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size > 10_000:
        shutil.move(str(tmp), str(dst))
    else:
        tmp.unlink(missing_ok=True)
        if locked_video.resolve() != dst.resolve():
            shutil.copy2(locked_video, dst)


def lock_video_faces_remote(
    video_path: Path,
    out_path: Path,
    *,
    targets: list[dict[str, Any]],
    control_url: str,
    control_token: str,
    settings: dict[str, Any] | None = None,
    fail_open: bool = True,
    timeout_sec: float = 600.0,
    log: Callable[[str], None] = print,
) -> tuple[Path, dict[str, Any]]:
    """通过运行中的 Colab GPU 控制通道 POST /face-lock 在远端 CUDA GPU 执行真人锁脸（A100 约 3–8 秒/镜，免大文件回传本机 CPU）。"""
    st = settings or {}
    video_abs = Path(video_path).resolve()
    out_abs = Path(out_path).resolve()
    valid_targets = [t for t in (targets or []) if t.get("source") and Path(t["source"]).is_file()]
    if not valid_targets:
        return video_abs, {"applied": False, "reason": "no_source_faces"}

    base = (control_url or "").strip().rstrip("/")
    tok = (control_token or "").strip()
    if not base or not tok:
        if fail_open:
            return video_abs, {"applied": False, "reason": "no_remote_control_channel"}
        raise RuntimeError("未配置远端 GPU 控制通道，无法执行远端锁脸")

    encoded_targets = []
    for idx, tgt in enumerate(valid_targets):
        src_img = Path(tgt["source"]).resolve()
        encoded_targets.append({
            "image_b64": base64.b64encode(src_img.read_bytes()).decode("ascii"),
            "ext": src_img.suffix or ".jpg",
            "label": str(tgt.get("label") or src_img.stem),
            "mode": str(tgt.get("mode") or ("one" if len(valid_targets) == 1 else "reference")),
            "order": str(tgt.get("order") or "left-right"),
            "gender": str(tgt.get("gender") or "auto"),
            "position": int(tgt.get("position", idx)),
            "frame": int(tgt.get("frame", 0)),
            "distance": float(tgt.get("distance", DEFAULT_FACE_LOCK_REF_DISTANCE)),
        })

    raw_blur = float(st.get("face_lock_mask_blur", DEFAULT_FACE_LOCK_MASK_BLUR))
    quant_blur = round(max(0.0, min(1.0, round(raw_blur / 0.05) * 0.05)), 2)
    payload = {
        "video_b64": base64.b64encode(video_abs.read_bytes()).decode("ascii"),
        "targets": encoded_targets,
        "swapper_model": str(st.get("face_lock_model") or DEFAULT_FACE_LOCK_MODEL).strip(),
        "pixel_boost": str(st.get("face_lock_pixel_boost") or DEFAULT_FACE_LOCK_PIXEL_BOOST).strip(),
        "enhancer_model": str(st.get("face_lock_enhancer") or DEFAULT_FACE_LOCK_ENHANCER).strip(),
        "enhancer_blend": int(st.get("face_lock_enhancer_blend", DEFAULT_FACE_LOCK_ENHANCER_BLEND)),
        "occluder_model": str(st.get("face_lock_occluder") or DEFAULT_FACE_LOCK_OCCLUDER).strip(),
        "mask_blur": quant_blur,
        "angle_adaptive": bool(st.get("face_lock_angle_adaptive", DEFAULT_FACE_LOCK_ANGLE_ADAPTIVE)),
        "shot_scale": str(st.get("_shot_scale") or "").strip(),
        "threads": int(st.get("face_lock_threads") or 4),
        "video_quality": int(st.get("face_lock_video_quality") or 92),
    }
    req = urllib.request.Request(
        f"{base}/face-lock",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {tok}",
        },
        method="POST",
    )
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok") or not data.get("video_b64"):
            raise RuntimeError(str(data.get("error") or "远端锁脸未返回视频数据"))
        out_bytes = base64.b64decode(data["video_b64"])
        if len(out_bytes) < 10_000:
            raise RuntimeError(f"远端锁脸返回视频过小 ({len(out_bytes)} bytes)")
        out_abs.parent.mkdir(parents=True, exist_ok=True)
        tmp = out_abs.with_suffix(out_abs.suffix + ".part")
        tmp.write_bytes(out_bytes)
        os.replace(tmp, out_abs)
    except Exception as exc:
        if fail_open:
            log(f"[face-lock] 远端 GPU 锁脸不可用，准备降级本地/跳过: {exc}")
            return video_abs, {"applied": False, "backend": "remote_gpu", "reason": f"remote_error:{str(exc)[:140]}"}
        raise RuntimeError(f"远端 GPU 锁脸失败: {exc}") from exc

    meta = dict(data.get("meta") or {})
    meta.setdefault("applied", True)
    meta.setdefault("backend", "remote_gpu")
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg) if ffmpeg else None
    post_meta = _apply_post_color_and_stabilize(ffmpeg, ffprobe, video_abs, out_abs, st, log=log)
    meta.update(post_meta)
    meta.setdefault("elapsed_s", round(time.time() - t0, 2))
    return out_abs, meta


def read_session_face_lock_control(session_file: Path | None) -> dict[str, str]:
    """从制片会话文件（如 Colab G4 live session）读取远端 GPU 锁脸控制通道；缺失或无效时返回空字典。"""
    if not session_file:
        return {}
    p = Path(session_file)
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    url = str(data.get("control_url") or data.get("face_lock_control_url") or "").strip().rstrip("/")
    tok = str(data.get("control_token") or data.get("face_lock_control_token") or "").strip()
    if url and tok:
        return {"face_lock_control_url": url, "face_lock_control_token": tok}
    return {}


def resolve_roi_pixels(
    roi_box: tuple[float, float, float, float] | list[float],
    frame_w: int,
    frame_h: int,
) -> tuple[int, int, int, int]:
    """把像素或归一化 [0,1] ROI 框转换为偶数宽高像素坐标 (x, y, w, h)。"""
    if len(roi_box) != 4:
        raise ValueError(f"ROI 框需要 4 个数值 (x, y, w, h)，收到: {roi_box!r}")
    rx, ry, rw, rh = [float(v) for v in roi_box]
    if max(rx, ry, rw, rh) <= 1.0 and rw > 0 and rh > 0:
        rx, ry, rw, rh = rx * frame_w, ry * frame_h, rw * frame_w, rh * frame_h
    x = max(0, min(frame_w - 64, int(round(rx)) // 2 * 2))
    y = max(0, min(frame_h - 64, int(round(ry)) // 2 * 2))
    w = max(64, min(frame_w - x, int(round(rw)) // 2 * 2))
    h = max(64, min(frame_h - y, int(round(rh)) // 2 * 2))
    return (x, y, w, h)


def lock_video_face_roi(
    video_path: Path,
    out_path: Path,
    *,
    source_path: Path,
    roi_box: tuple[float, float, float, float] | list[float],
    upscale_factor: int = 2,
    feather_px: int = 24,
    label: str = "",
    settings: dict[str, Any] | None = None,
    fail_open: bool = True,
    log: Callable[[str], None] = print,
) -> tuple[Path, dict[str, Any]]:
    """多人同框 ROI 隔离锁脸：仅裁出目标角色区域超采锁脸再羽化合回，100% 保留同框配角原像素与原片无损音轨。"""
    src_vid = Path(video_path).resolve()
    dst_vid = Path(out_path).resolve()
    src_face = Path(source_path).resolve()
    if not src_vid.is_file() or not src_face.is_file():
        return src_vid, {"applied": False, "reason": "missing_input"}
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    vw, vh = vid.probe_resolution(src_vid, ffmpeg, ffprobe)
    if vw < 64 or vh < 64:
        return src_vid, {"applied": False, "reason": "invalid_resolution"}
    rx, ry, rw, rh = resolve_roi_pixels(roi_box, vw, vh)
    up = max(1, min(3, int(upscale_factor)))
    f_px = max(2, min(int(feather_px), rw // 6, rh // 6))

    with tempfile.TemporaryDirectory(prefix="filmkit_roi_lock_") as tmpdir:
        td = Path(tmpdir)
        roi_in = td / "roi_in.mp4"
        roi_locked = td / "roi_locked.mp4"
        crop_vf = f"crop={rw}:{rh}:{rx}:{ry}" + (f",scale={rw * up}:{rh * up}:flags=lanczos" if up > 1 else "")
        vid.run([
            ffmpeg, "-y", "-v", "error", "-i", str(src_vid),
            "-vf", crop_vf, "-c:v", "libx264", "-crf", "14", "-preset", "fast", "-pix_fmt", "yuv420p", "-an",
            str(roi_in),
        ])
        locked_p, fl_meta = lock_video_faces(
            roi_in,
            roi_locked,
            targets=[{"source": src_face, "label": label or src_face.stem, "mode": "one"}],
            settings=settings,
            fail_open=fail_open,
            log=log,
        )
        if not fl_meta.get("applied") or not Path(locked_p).is_file():
            return src_vid, {**fl_meta, "roi": [rx, ry, rw, rh]}

        lx = f"X/{f_px}" if rx > 0 else "1"
        rx_e = f"(W-1-X)/{f_px}" if (rx + rw) < vw else "1"
        ty = f"Y/{f_px}" if ry > 0 else "1"
        by = f"(H-1-Y)/{f_px}" if (ry + rh) < vh else "1"
        alpha_expr = f"255*min(1,min(min({lx},{rx_e}),min({ty},{by})))"
        fc = (
            f"[1:v]scale={rw}:{rh}:flags=lanczos,format=rgba,"
            f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='{alpha_expr}'[ov];"
            f"[0:v][ov]overlay={rx}:{ry}:shortest=1:format=auto[v]"
        )
        dst_vid.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = dst_vid.with_suffix(".roi.tmp.mp4")
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(src_vid), "-i", str(locked_p),
            "-filter_complex", fc,
            "-map", "[v]", "-map", "0:a?",
            "-c:v", "libx264", "-crf", "15", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "copy", "-movflags", "+faststart",
            str(tmp_out),
        ])
        if tmp_out.is_file() and vid.mp4_valid(tmp_out, ffmpeg, ffprobe):
            os.replace(tmp_out, dst_vid)
            return dst_vid, {**fl_meta, "applied": True, "roi": [rx, ry, rw, rh], "upscale_factor": up}
        tmp_out.unlink(missing_ok=True)
        return src_vid, {**fl_meta, "applied": False, "reason": "roi_composite_failed", "roi": [rx, ry, rw, rh]}


def lock_video_faces(
    video_path: Path,
    out_path: Path,
    *,
    targets: list[dict[str, Any]],
    settings: dict[str, Any] | None = None,
    fail_open: bool = True,
    timeout_sec: float = 900.0,
    log: Callable[[str], None] = print,
) -> tuple[Path, dict[str, Any]]:
    """对单段视频执行真人生物特征逐帧锁脸（自动优先远端 GPU 控制通道，无通道时自动回退本机 FaceFusion）。

    targets 每项格式:
      {"source": Path, "label": "爷爷", "mode": "one"|"reference"|"many",
       "order": "left-right", "position": 0, "frame": 0, "distance": 0.75, "gender": "auto"|"male"|"female"}
    """
    st = settings or {}
    valid_targets = [t for t in (targets or []) if t.get("source") and Path(t["source"]).is_file()]
    if not valid_targets:
        return video_path, {"applied": False, "reason": "no_source_faces"}

    backend = str(st.get("face_lock_backend") or "auto").strip().lower()
    ctrl_url = str(st.get("face_lock_control_url") or st.get("_compute_control_url") or "").strip()
    ctrl_tok = str(st.get("face_lock_control_token") or st.get("_compute_control_token") or "").strip()
    if backend in ("auto", "remote_gpu") and ctrl_url and ctrl_tok:
        rem_out, rem_meta = lock_video_faces_remote(
            video_path,
            out_path,
            targets=valid_targets,
            control_url=ctrl_url,
            control_token=ctrl_tok,
            settings=st,
            fail_open=(fail_open or backend == "auto"),
            timeout_sec=min(timeout_sec, 600.0),
            log=log,
        )
        if rem_meta.get("applied"):
            return rem_out, rem_meta
        if backend == "remote_gpu":
            return rem_out, rem_meta

    env_pair = resolve_facefusion_env(str(st.get("face_lock_facefusion_dir") or ""))
    if env_pair is None:
        if fail_open:
            log("[face-lock] 未检测到本机 FaceFusion 环境，安全跳过锁脸后处理")
            return video_path, {"applied": False, "reason": "facefusion_not_installed"}
        raise RuntimeError("未检测到 FaceFusion 环境（默认 ~/.filmkit/facefusion），无法执行真人锁脸")

    ff_dir, py_bin = env_pair
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    run_env = dict(os.environ)
    if ffmpeg:
        ff_bin_dir = str(Path(ffmpeg).resolve().parent)
        run_env["PATH"] = f"{ff_bin_dir}{os.pathsep}{run_env.get('PATH', '')}"

    swapper_model = str(st.get("face_lock_model") or DEFAULT_FACE_LOCK_MODEL).strip()
    pixel_boost = str(st.get("face_lock_pixel_boost") or DEFAULT_FACE_LOCK_PIXEL_BOOST).strip()
    enhancer_model = str(st.get("face_lock_enhancer") or DEFAULT_FACE_LOCK_ENHANCER).strip()
    enhancer_blend = int(st.get("face_lock_enhancer_blend", DEFAULT_FACE_LOCK_ENHANCER_BLEND))
    occluder_model = str(st.get("face_lock_occluder") or DEFAULT_FACE_LOCK_OCCLUDER).strip()
    mask_blur = float(st.get("face_lock_mask_blur", DEFAULT_FACE_LOCK_MASK_BLUR))
    angle_adaptive = bool(st.get("face_lock_angle_adaptive", DEFAULT_FACE_LOCK_ANGLE_ADAPTIVE))
    shot_scale = str(st.get("_shot_scale") or "").strip()
    threads = int(st.get("face_lock_threads") or 4)
    providers = st.get("face_lock_providers") or default_execution_providers()
    if isinstance(providers, str):
        providers = [p.strip() for p in providers.split(",") if p.strip()]

    t0 = time.time()
    video_abs = Path(video_path).resolve()
    out_abs = Path(out_path).resolve()
    out_abs.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="filmkit_facelock_") as tmpdir:
        td = Path(tmpdir)
        ff_tmp = td / "ff_tmp"
        ff_tmp.mkdir(parents=True, exist_ok=True)
        run_env = dict(run_env)
        run_env["TMPDIR"] = str(ff_tmp)
        cur_in = video_abs
        applied_labels: list[str] = []
        for idx, tgt in enumerate(valid_targets):
            src_img = Path(tgt["source"]).resolve()
            label = str(tgt.get("label") or src_img.stem)
            step_out = (td / f"pass_{idx:02d}.mp4").resolve()
            default_mode = "one" if len(valid_targets) == 1 else "reference"
            cmd = build_facefusion_cmd(
                ff_dir, py_bin, src_img, cur_in, step_out,
                swapper_model=swapper_model,
                pixel_boost=pixel_boost,
                enhancer_model=enhancer_model,
                enhancer_blend=enhancer_blend,
                selector_mode=str(tgt.get("mode") or default_mode),
                selector_order=str(tgt.get("order") or "left-right"),
                selector_gender=str(tgt.get("gender") or "auto"),
                reference_position=tgt.get("position", idx),
                reference_frame=int(tgt.get("frame", 0)),
                reference_distance=float(tgt.get("distance", DEFAULT_FACE_LOCK_REF_DISTANCE)),
                occluder_model=occluder_model,
                mask_blur=mask_blur,
                angle_adaptive=angle_adaptive,
                shot_scale=str(tgt.get("shot_scale") or shot_scale),
                providers=providers,
                threads=threads,
            )
            log(f"[face-lock] pass {idx+1}/{len(valid_targets)} ({label} <- {src_img.name}, {swapper_model}+{enhancer_model})")
            try:
                res = subprocess.run(cmd, cwd=str(ff_dir), env=run_env, capture_output=True, text=True, timeout=timeout_sec)
            except subprocess.TimeoutExpired as exc:
                if fail_open:
                    log(f"[face-lock] {label} 超时跳过: {exc}")
                    return video_abs, {"applied": False, "reason": "timeout"}
                raise
            if res.returncode != 0 or not step_out.is_file() or step_out.stat().st_size < 10_000:
                err_tail = ((res.stderr or "") + "\n" + (res.stdout or "")).strip()[-400:]
                if fail_open:
                    log(f"[face-lock] {label} 失败跳过 (rc={res.returncode}): {err_tail}")
                    return video_abs, {"applied": False, "reason": f"rc_{res.returncode}", "error": err_tail}
                raise RuntimeError(f"FaceFusion 锁脸失败 ({label}, rc={res.returncode}): {err_tail}")
            cur_in = step_out
            applied_labels.append(label)

        if ffmpeg:
            _remux_original_audio(ffmpeg, cur_in, video_abs, out_abs)
        else:
            shutil.copy2(cur_in, out_abs)

    post_meta = _apply_post_color_and_stabilize(ffmpeg, ffprobe, video_abs, out_abs, st, log=log)

    if ffmpeg and ffprobe and not vid.mp4_valid(out_abs, ffmpeg, ffprobe):
        if fail_open:
            log("[face-lock] 锁脸输出校验异常，保留原片")
            return video_abs, {"applied": False, "reason": "invalid_mp4"}
        raise RuntimeError(f"锁脸后视频校验失败: {out_abs}")

    return out_abs, {
        "applied": True,
        "backend": "local",
        "model": swapper_model,
        "enhancer": enhancer_model,
        "angle_adaptive": angle_adaptive,
        **post_meta,
        "labels": applied_labels,
        "elapsed_s": round(time.time() - t0, 1),
    }


_FACE_MATCH_PROBE = r'''
import json, os, sys, numpy as np
sys.path.insert(0, sys.argv[1]); os.chdir(sys.argv[1])
from facefusion import state_manager
from facefusion.vision import read_static_image
for k, v in (('execution_providers', ['cpu']), ('execution_device_ids', ['0']), ('execution_thread_count', 4),
    ('download_providers', ['github', 'huggingface']), ('download_scope', 'lite'),
    ('face_detector_model', 'yolo_face'), ('face_detector_size', '640x640'), ('face_detector_score', 0.35),
    ('face_detector_angles', [0]), ('face_detector_margin', [0, 0, 0, 0]),
    ('face_landmarker_model', '2dfan4'), ('face_landmarker_score', 0.35)):
    state_manager.init_item(k, v)
from facefusion.face_creator import get_many_faces
def _v(f):
    v = getattr(f, 'embedding_norm', None)
    if v is None: v = getattr(f, 'normed_embedding', None)
    return np.asarray(v, dtype=np.float32)
def _ref_emb(p):
    fs = list(get_many_faces([read_static_image(p)]) or [])
    if not fs: return None
    f = max(fs, key=lambda x: float((x.bounding_box[2] - x.bounding_box[0]) * (x.bounding_box[3] - x.bounding_box[1])))
    return _v(f)
refs = [_ref_emb(p) for p in sys.argv[2].split('|')]
frames_out = []
for item in sys.argv[3:]:
    fno_s, fp_s = item.split('::', 1)
    fs = list(get_many_faces([read_static_image(fp_s)]) or [])
    fs.sort(key=lambda x: float(x.bounding_box[0]))
    embs = [_v(f) for f in fs]
    sims = []
    for r in refs:
        row = [round(float(np.dot(r, e)), 4) for e in embs] if (r is not None and embs) else []
        sims.append(row)
    frames_out.append({'frame_no': int(fno_s), 'n_faces': len(embs), 'sims': sims})
print(json.dumps({'ref_ok': [r is not None for r in refs], 'frames': frames_out}))
'''


def assign_ref_positions_from_probe(
    probe_data: dict[str, Any],
    n_refs: int,
) -> dict[int, tuple[int, int, float]]:
    """根据多帧 left-right 排序人脸与各角色定妆照的 512 维 ArcFace 相似度矩阵，求解最优一一对应位置映射。

    返回: {ref_idx: (left_right_position, frame_no, similarity)}，杜绝多人同框按列表下标盲换导致男女/角色互换脸。
    """
    frames = list(probe_data.get("frames") or [])
    ref_ok = list(probe_data.get("ref_ok") or [True] * n_refs)
    best_frame_key: tuple[int, float] = (-1, -1e9)
    best_assign: dict[int, tuple[int, int, float]] = {}

    for fr in frames:
        n_faces = int(fr.get("n_faces") or 0)
        sims = list(fr.get("sims") or [])
        fno = int(fr.get("frame_no") or 0)
        if n_faces <= 0 or not sims:
            continue
        valid_refs = [ri for ri in range(min(n_refs, len(sims))) if (ri < len(ref_ok) and ref_ok[ri]) and len(sims[ri]) == n_faces]
        if not valid_refs:
            continue
        # 小规模（<=6 人）求精确最大权重一对一匹配；更大规模贪心按最高相似度配对
        cur_best_pairs: list[tuple[int, int, float]] = []
        if len(valid_refs) <= 6 and n_faces <= 6:
            best_total = (-1, -1e9)

            def _dfs(idx_v: int, used_pos: set[int], chosen: list[tuple[int, int, float]], score_sum: float) -> None:
                nonlocal best_total, cur_best_pairs
                if idx_v == len(valid_refs):
                    key = (len(chosen), score_sum)
                    if key > best_total:
                        best_total = key
                        cur_best_pairs = list(chosen)
                    return
                ri = valid_refs[idx_v]
                matched_any = False
                for pos in range(n_faces):
                    if pos in used_pos:
                        continue
                    matched_any = True
                    sv = float(sims[ri][pos])
                    used_pos.add(pos)
                    chosen.append((ri, pos, sv))
                    _dfs(idx_v + 1, used_pos, chosen, score_sum + sv)
                    chosen.pop()
                    used_pos.remove(pos)
                if not matched_any:
                    _dfs(idx_v + 1, used_pos, chosen, score_sum)

            _dfs(0, set(), [], 0.0)
        else:
            cands = sorted(
                ((float(sims[ri][pos]), ri, pos) for ri in valid_refs for pos in range(n_faces)),
                reverse=True,
            )
            used_r: set[int] = set()
            used_p: set[int] = set()
            for sv, ri, pos in cands:
                if ri not in used_r and pos not in used_p:
                    used_r.add(ri)
                    used_p.add(pos)
                    cur_best_pairs.append((ri, pos, sv))

        frame_key = (len(cur_best_pairs), sum(p[2] for p in cur_best_pairs))
        if frame_key > best_frame_key:
            best_frame_key = frame_key
            best_assign = {ri: (pos, fno, round(sv, 4)) for ri, pos, sv in cur_best_pairs}
    return best_assign


def match_reference_face_positions(
    clip_path: Path,
    ref_paths: list[Path],
    *,
    settings: dict[str, Any] | None = None,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    sample_fracs: tuple[float, ...] = (0.20, 0.50, 0.80),
) -> dict[int, tuple[int, int, float]] | None:
    """用 ArcFace 在 20%/50%/80% 抽帧中匹配每个参考角色在画面里的真实 left-right 位置与参考帧号。

    环境不可用或视频无法抽帧时返回 None（由调用方降级回退）。
    """
    st = settings or {}
    refs = [Path(p).resolve() for p in (ref_paths or []) if p and Path(p).is_file()]
    clip_p = Path(clip_path).resolve()
    if len(refs) < 2 or not clip_p.is_file():
        return None
    env_pair = resolve_facefusion_env(str(st.get("face_lock_facefusion_dir") or ""))
    if env_pair is None:
        return None
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    if not ff:
        return None
    dur = float(vid.probe_duration(clip_p, ff, fp) or 0.0)
    if dur <= 0.1:
        return None
    fps = 24.0
    try:
        r_fps = subprocess.run(
            [fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
             "-of", "default=noprint_wrappers=1:nokey=1", str(clip_p)],
            capture_output=True, text=True, timeout=10,
        )
        raw_r = (r_fps.stdout or "").strip()
        if "/" in raw_r:
            a, b = raw_r.split("/", 1)
            if float(b) > 0:
                fps = max(1.0, min(120.0, float(a) / float(b)))
        elif raw_r:
            fps = max(1.0, min(120.0, float(raw_r)))
    except Exception:
        fps = 24.0

    ff_dir, py_bin = env_pair
    with tempfile.TemporaryDirectory(prefix="filmkit_fl_match_") as td:
        frame_args: list[str] = []
        for fi, fr in enumerate(sample_fracs):
            ts = max(0.05, dur * float(fr))
            fno = max(0, int(round(ts * fps)))
            jpg = Path(td) / f"m{fi:02d}.jpg"
            try:
                subprocess.run(
                    [ff, "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(clip_p), "-vframes", "1", "-q:v", "2", str(jpg)],
                    check=True, timeout=20,
                )
                if jpg.is_file():
                    frame_args.append(f"{fno}::{jpg}")
            except Exception:
                continue
        if not frame_args:
            return None
        try:
            r = subprocess.run(
                [str(py_bin), "-c", _FACE_MATCH_PROBE, str(ff_dir), "|".join(str(x) for x in refs), *frame_args],
                cwd=str(ff_dir), capture_output=True, text=True, timeout=60,
            )
            lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
            if r.returncode == 0 and lines:
                data = json.loads(lines[-1])
                return assign_ref_positions_from_probe(data, len(refs))
        except Exception:
            return None
    return None


def apply_shot_face_lock(
    clip_path: Path,
    char_ref_items: list[tuple[Path, str]],
    settings: dict[str, Any] | None = None,
    *,
    shot_scale: str = "",
    fail_open: bool = True,
    log: Callable[[str], None] = print,
) -> tuple[bool, dict[str, Any]]:
    """统一的全引擎单镜锁脸钩子（供 H3 / Gemini Omni / Volc Ark Seedance / CLI 共用）：原地替换并返回 (applied, meta)。"""
    st = dict(settings or {})
    if shot_scale:
        st["_shot_scale"] = shot_scale
    if not bool(st.get("face_lock_enabled", False)) or not char_ref_items or not Path(clip_path).is_file():
        return False, {"applied": False, "reason": "disabled_or_no_refs"}
    valid = [(Path(p), lbl) for p, lbl in char_ref_items if p and Path(p).is_file()]
    if not valid:
        return False, {"applied": False, "reason": "no_valid_ref_files"}
    skip_th = float(st.get("face_lock_skip_if_sim_ge", DEFAULT_FACE_LOCK_SKIP_SIM) or 0.0)
    matched_positions: dict[int, tuple[int, int, float]] | None = None
    if len(valid) > 1:
        matched_positions = match_reference_face_positions(
            Path(clip_path), [p for p, _ in valid], settings=st, sample_fracs=(0.20, 0.50, 0.80),
        )
    fl_targets: list[dict[str, Any]] = []
    skipped_roles: list[dict[str, Any]] = []
    per_role_sims: list[dict[str, Any]] = []
    for i, (p, lbl) in enumerate(valid):
        should_skip = False
        matched_pos = i
        matched_frame = 0
        if matched_positions is not None:
            if i in matched_positions:
                matched_pos, matched_frame, _ = matched_positions[i]
            else:
                log(f"[face-lock] 角色[{lbl}] 在多人画面中未匹配到独立人脸，跳过换脸防男女/角色互换脸")
                continue
        if skip_th > 0.0:
            try:
                from filmkit.pipeline import vlm_qc
                sim_res = vlm_qc.compute_face_identity_similarity(
                    p, Path(clip_path), settings=st, sample_fracs=(0.20, 0.50, 0.80),
                )
                method = str(sim_res.get("method") or "")
                sim_val = float(sim_res.get("similarity") or 0.0)
                if not sim_res.get("skipped") and method.startswith("arcface"):
                    rec = {
                        "label": lbl, "position": matched_pos, "frame": matched_frame,
                        "similarity": round(sim_val, 4), "threshold": round(skip_th, 4), "method": method,
                    }
                    per_role_sims.append(rec)
                    if sim_val >= skip_th:
                        should_skip = True
                        skipped_roles.append(rec)
                        log(
                            f"[face-lock] 角色[{lbl}] 原生 512 维 ArcFace 三帧中位数已达 {sim_val:.3f} (>= {skip_th:.2f})，"
                            "定向跳过该角色换脸以保护自然五官与微表情"
                        )
            except Exception as exc:
                log(f"[face-lock] 角色[{lbl}] 原生人脸相似度预检异常，继续走锁脸流程: {exc}")
        if not should_skip:
            fl_targets.append({
                "source": p, "label": lbl,
                "mode": "one" if len(valid) == 1 else "reference",
                "position": matched_pos,
                "frame": matched_frame,
                "distance": DEFAULT_FACE_LOCK_REF_DISTANCE,
            })

    if not fl_targets:
        if not skipped_roles and matched_positions is not None:
            return False, {
                "applied": False,
                "reason": "no_matched_faces",
                "per_role": per_role_sims,
            }
        min_sim = min((r["similarity"] for r in skipped_roles), default=1.0)
        return False, {
            "applied": False,
            "reason": "native_sim_sufficient",
            "similarity": round(min_sim, 4),
            "threshold": round(skip_th, 4),
            "method": skipped_roles[0]["method"] if skipped_roles else "arcface",
            "skipped_roles": skipped_roles,
            "per_role": per_role_sims,
        }
    fl_tmp = Path(clip_path).with_suffix(".facelock.mp4")
    _, fl_meta = lock_video_faces(
        Path(clip_path), fl_tmp, targets=fl_targets, settings=st, fail_open=fail_open, log=log,
    )
    if skipped_roles:
        fl_meta["skipped_roles"] = skipped_roles
    if per_role_sims:
        fl_meta["per_role"] = per_role_sims
    if fl_meta.get("applied") and fl_tmp.is_file():
        shutil.move(str(fl_tmp), str(clip_path))
        return True, fl_meta
    fl_tmp.unlink(missing_ok=True)
    return False, fl_meta
