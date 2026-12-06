"""真人生物特征逐帧锁脸后处理模块（FaceFusion 3.x + HyperSwap 256 + GPEN-BFR-512 + XSeg 遮挡蒙版）。

解决纯视频扩散模型在生成真实人物（尤其亲属/熟人）时中后段变脸、远景五官漂移的问题：
- 默认模型 `hyperswap_1b_256`（256px 原生高保真，比 128px inswapper 更好保留皱纹与侧脸角度）+ `512x512` pixel boost；
- 默认配合 `gpen_bfr_512`（blend=65）还原真实皮肤毛孔与年龄皱纹，避免磨皮塑料感；
- 默认开启 `box + occlusion`（`xseg_3`）遮挡蒙版，防止筷子、水杯、手部遮挡穿模；
- 支持单人单通道锁脸与多人分通道串联锁脸（按 left-right 位置或 gender 精准区分角色，互不串脸）；
- 自动复用原始视频无损音轨，确保原生对白与环境声零损失；未安装 FaceFusion 环境时可按 fail_open 安全降级跳过。
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from filmkit import video as vid

DEFAULT_FACE_LOCK_MODEL = "hyperswap_1b_256"
DEFAULT_FACE_LOCK_PIXEL_BOOST = "512x512"
DEFAULT_FACE_LOCK_ENHANCER = "gpen_bfr_512"
DEFAULT_FACE_LOCK_ENHANCER_BLEND = 65
DEFAULT_FACE_LOCK_OCCLUDER = "xseg_3"
DEFAULT_FACE_LOCK_MASK_BLUR = 0.35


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
    reference_distance: float = 0.75,
    occluder_model: str = DEFAULT_FACE_LOCK_OCCLUDER,
    mask_blur: float = DEFAULT_FACE_LOCK_MASK_BLUR,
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
        blend = max(0, min(100, int(enhancer_blend)))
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

    blur = max(0.0, min(1.0, round(float(mask_blur) / 0.05) * 0.05))
    cmd += [
        "--face-mask-types", "box", "occlusion",
        "--face-occluder-model", (occluder_model or DEFAULT_FACE_LOCK_OCCLUDER).strip(),
        "--face-mask-blur", f"{blur:.2f}",
        "--output-video-encoder", "libx264",
        "--output-video-quality", str(max(50, min(100, int(video_quality)))),
        "--execution-providers", *(providers or default_execution_providers()),
        "--execution-thread-count", str(max(1, min(16, int(threads)))),
        "--log-level", "warn",
    ]
    return cmd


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
    """对单段视频执行真人生物特征逐帧锁脸。

    targets 每项格式:
      {"source": Path, "label": "爷爷", "mode": "one"|"reference"|"many",
       "order": "left-right", "position": 0, "frame": 0, "distance": 0.75, "gender": "auto"|"male"|"female"}
    """
    st = settings or {}
    valid_targets = [t for t in (targets or []) if t.get("source") and Path(t["source"]).is_file()]
    if not valid_targets:
        return video_path, {"applied": False, "reason": "no_source_faces"}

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
                reference_distance=float(tgt.get("distance", 0.75)),
                occluder_model=occluder_model,
                mask_blur=mask_blur,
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

    if ffmpeg and ffprobe and not vid.mp4_valid(out_abs, ffmpeg, ffprobe):
        if fail_open:
            log("[face-lock] 锁脸输出校验异常，保留原片")
            return video_abs, {"applied": False, "reason": "invalid_mp4"}
        raise RuntimeError(f"锁脸后视频校验失败: {out_abs}")

    return out_abs, {
        "applied": True,
        "model": swapper_model,
        "enhancer": enhancer_model,
        "labels": applied_labels,
        "elapsed_s": round(time.time() - t0, 1),
    }
