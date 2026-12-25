"""Google GNM v4 (GLR edge_xxs, 729 点 3D 锚定面部与口腔关键点) 零显存演艺与口型质检器。

基于 Google 开源 GNM Prediction（Apache 2.0，huggingface.co/google/glr-v4）的轻量 TFLite 权重
`glr_head_small`（`edge_xxs`，约 33 MB，纯 CPU XNNPACK 推理约 11~15 ms/帧，0 显存占用），
为 filmkit 自动选片与成片质检提供摄像头缩放/摇移无关（以双眼瞳距 IOD 归一化）的四项硬指标：

1) 真口型同步（lip_sync_score / lip_lag_ms / lip_frozen_flag）：
   用内唇闭合环（26 点）与唇内缘环（18 点）的归一化垂直张合曲线，与 220~3200Hz 普通话人声包络
   在连续露脸片段内做 [-250ms, +250ms] 互相关，彻底摆脱 2D 光流受镜头平移/衣领晃动的干扰，
   且对正反打（OTS）里的安静倾听镜头友好，同时精准抓出「配音在说、嘴却僵死」的腹语废片；
2) 微表情鲜活度（expression_liveliness / flat_expression_flag / blink_events）：
   综合连续镜头内的眉眼距变化、双眼纵横比（EAR 眨眼/眯眼）、口宽与下颌张合、以及自然头动幅度，
   识破「站桩面瘫」；
3) 死盯镜头检测（gaze_stare_ratio / mean_yaw_abs / dead_stare_flag）：
   通过左右虹膜（各 8 点，亚像素精度）相对眼睑中心偏移 + 鼻梁相对双眼中心偏航角（yaw），
   抓出「正对镜头一动不动死盯相机」的 AI 呆板感；
4) 面部几何完整度（face_integrity / median_sigma_px / face_distortion_flag）：
   直接利用 GLR 每点预测的不确定度 sigma（sqrt(variance)），发现歪脸/双嘴/融脸崩坏帧。

无 TFLite 运行时（ai_edge_litert / tflite_runtime / tensorflow）或离线未缓存权重时自动 fail-open，
无缝回退至 motion_qc 的 Farneback 光流基线，绝不阻塞渲染与离线测试。
"""
from __future__ import annotations

import json
import math
import os
import threading
import urllib.request
from pathlib import Path
from typing import Any

# GNM v4 GLR 729 点语义索引（由官方 metadata.json connectivity 27 个连通分量与 head_sparse_68 交叉验证）
_LEFT_EYE_IDX = (170, 171, 172, 173, 174, 175, 176, 177, 178, 179, 180, 181, 182, 183, 184, 185, 186, 201)
_RIGHT_EYE_IDX = (541, 542, 543, 544, 545, 546, 547, 548, 549, 550, 551, 552, 553, 554, 555, 556, 557, 572)
_LEFT_IRIS_IDX = (291, 292, 293, 294, 295, 296, 297, 298)
_RIGHT_IRIS_IDX = (647, 648, 649, 650, 651, 652, 653, 654)
_LEFT_BROW_IDX = (12, 13, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44, 45, 46, 47, 50, 202)
_RIGHT_BROW_IDX = (398, 399, 419, 420, 421, 422, 423, 424, 425, 426, 427, 428, 429, 430, 431, 432, 435, 573)
_INNER_LIP_IDX = (
    226, 227, 228, 229, 230, 231, 232, 233, 234, 235, 236, 237, 238, 239,
    597, 598, 599, 600, 601, 602, 603, 604, 605, 606, 607, 608,
)
_INNER_LIP_CORE_IDX = (
    311, 312, 313, 314, 315, 316, 317, 318, 319, 320,
    665, 666, 667, 668, 669, 670, 671, 672,
)
_OUTER_LIP_IDX = tuple(range(357, 395)) + tuple(range(701, 729))
_NOSE_REF_IDX = (1, 5, 148, 213, 214, 215, 216, 217, 218, 584, 585, 586, 587, 588, 589)

_GLR_PRESETS: dict[str, dict[str, str]] = {
    "edge_xxs": {
        "subdir": "v4_0/landmarks/head/edge_xxs",
        "hf_base": "https://huggingface.co/google/glr-v4/resolve/main/v4_0/tflite/glr_head_small",
    },
    "vit_large": {
        "subdir": "v4_0/landmarks/head/vit_large",
        "hf_base": "https://huggingface.co/google/glr-v4/resolve/main/v4_0/tflite/glr_head_large",
    },
}

_RUNNER_LOCK = threading.Lock()
_RUNNER_CACHE: dict[str, tuple[Any, Any, str, int]] = {}


def _import_tflite_interpreter() -> tuple[Any | None, str]:
    """按轻重顺序自动加载 TFLite 解释器：ai_edge_litert > tflite_runtime > tensorflow.lite。"""
    try:
        from ai_edge_litert.interpreter import Interpreter  # type: ignore
        return Interpreter, "ai_edge_litert"
    except Exception:
        pass
    try:
        from tflite_runtime.interpreter import Interpreter  # type: ignore
        return Interpreter, "tflite_runtime"
    except Exception:
        pass
    try:
        import tensorflow as tf  # type: ignore
        return tf.lite.Interpreter, "tensorflow.lite"
    except Exception:
        pass
    return None, ""


def _resolve_cache_dir(preset: str = "edge_xxs") -> Path:
    spec = _GLR_PRESETS.get(preset) or _GLR_PRESETS["edge_xxs"]
    custom = (os.environ.get("FILMKIT_GNM_CACHE_DIR") or "").strip()
    if custom:
        return Path(custom).expanduser() / spec["subdir"]
    pred = (os.environ.get("GNM_PREDICTION_CACHE_DIR") or "").strip()
    if pred:
        return Path(pred).expanduser() / spec["subdir"]
    root = (os.environ.get("GNM_CACHE_DIR") or "").strip()
    if root:
        return Path(root).expanduser() / "prediction" / spec["subdir"]
    return Path.home() / ".cache" / "gnm" / "prediction" / spec["subdir"]


def _download_atomic(url: str, dst: Path, timeout: int = 90) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + f".tmp.{os.getpid()}")
    req = urllib.request.Request(url, headers={"User-Agent": "filmkit-gnm-qc/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as fout:
            while True:
                chunk = resp.read(1 << 18)
                if not chunk:
                    break
                fout.write(chunk)
        if tmp.stat().st_size < 128:
            raise RuntimeError(f"downloaded file too small: {tmp.stat().st_size}B")
        os.replace(tmp, dst)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise


def ensure_glr_model(
    preset: str | None = None,
    *,
    auto_download: bool | None = None,
) -> tuple[Path | None, Path | None, str]:
    """定位或自动下载官方 Google GNM v4 GLR 权重（默认 edge_xxs 33MB）。"""
    p_name = (preset or os.environ.get("FILMKIT_GNM_PRESET") or "edge_xxs").strip().lower()
    if p_name not in _GLR_PRESETS:
        p_name = "edge_xxs"
    cache_dir = _resolve_cache_dir(p_name)
    model_path = cache_dir / "model.tflite"
    meta_path = cache_dir / "metadata.json"
    if model_path.is_file() and model_path.stat().st_size > 1_000_000 and meta_path.is_file():
        return model_path, meta_path, ""

    allow_dl = (
        auto_download
        if auto_download is not None
        else os.environ.get("FILMKIT_GNM_AUTO_DOWNLOAD", "1").strip().lower() not in ("0", "false", "off", "no")
    )
    if not allow_dl:
        return None, None, "gnm_model_not_cached"

    hf_base = _GLR_PRESETS[p_name]["hf_base"]
    try:
        if not meta_path.is_file():
            _download_atomic(f"{hf_base}/metadata.json", meta_path, timeout=30)
        if not model_path.is_file() or model_path.stat().st_size <= 1_000_000:
            _download_atomic(f"{hf_base}/model.tflite", model_path, timeout=180)
        return model_path, meta_path, ""
    except Exception as exc:
        return None, None, f"gnm_download_failed:{type(exc).__name__}"


def _get_glr_runner(
    preset: str | None = None,
    *,
    auto_download: bool | None = None,
    num_threads: int = 4,
) -> tuple[Any | None, str, int, str]:
    """返回线程安全缓存的 (signature_runner, backend_name, roi_size, err_reason)。"""
    interp_cls, backend = _import_tflite_interpreter()
    if interp_cls is None:
        return None, "", 448, "tflite_runtime_unavailable"
    model_path, meta_path, err = ensure_glr_model(preset=preset, auto_download=auto_download)
    if model_path is None:
        return None, backend, 448, err or "gnm_model_unavailable"

    key = str(model_path.resolve())
    with _RUNNER_LOCK:
        cached = _RUNNER_CACHE.get(key)
        if cached is not None:
            return cached[1], cached[2], cached[3], ""
        roi_size = 448
        if meta_path and meta_path.is_file():
            try:
                md = json.loads(meta_path.read_text(encoding="utf-8"))
                roi_size = int(((md.get("roi_info") or {}).get("roi_size") or {}).get("width") or 448)
            except Exception:
                roi_size = 448
        try:
            try:
                interp = interp_cls(model_path=str(model_path), num_threads=max(1, int(num_threads)))
            except TypeError:
                interp = interp_cls(model_path=str(model_path))
            runner = interp.get_signature_runner("serving_default")
            _RUNNER_CACHE[key] = (interp, runner, backend, roi_size)
            return runner, backend, roi_size, ""
        except Exception as exc:
            return None, backend, roi_size, f"gnm_init_failed:{type(exc).__name__}"


def _infer_glr_roi(
    runner: Any,
    rgb_img: Any,
    roi_size: int,
    box: tuple[float, float, float, float] | None = None,
    pad_scale: float = 1.45,
) -> tuple[Any, Any, Any, tuple[float, float, float, float]]:
    """按官方 FIT_ASPECT_RATIO + constant 黑边策略裁剪 448x448 ROI 并推理 729 点与不确定度 sigma。"""
    import cv2
    import numpy as np

    ih, iw = rgb_img.shape[:2]
    if box is None:
        side = float(max(ih, iw))
        cx, cy = iw * 0.5, ih * 0.5
    else:
        x0, y0, x1, y1 = box
        side = max(32.0, float(max(x1 - x0, y1 - y0)) * float(pad_scale))
        cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    half = side * 0.5
    sx0, sy0 = cx - half, cy - half
    scale = float(roi_size) / max(1.0, side)
    mat = np.array([[scale, 0.0, -sx0 * scale], [0.0, scale, -sy0 * scale]], dtype=np.float32)
    crop = cv2.warpAffine(
        rgb_img,
        mat,
        (roi_size, roi_size),
        flags=cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    out = runner(image=crop[None, ...].astype(np.uint8))
    pts_roi = np.asarray(out["landmarks_pixel"][0], dtype=np.float32)
    var_roi = np.asarray(out["landmarks_variances"][0], dtype=np.float32).reshape(-1)
    sig_roi = np.sqrt(np.maximum(var_roi, 0.0))
    pts_img = pts_roi / scale + np.array([sx0, sy0], dtype=np.float32)
    next_box = (
        float(np.min(pts_img[:, 0])),
        float(np.min(pts_img[:, 1])),
        float(np.max(pts_img[:, 0])),
        float(np.max(pts_img[:, 1])),
    )
    return pts_roi, sig_roi, pts_img, next_box


def extract_frame_face_metrics(
    pts_roi: Any,
    sig_roi: Any,
    pts_img: Any,
    img_shape: tuple[int, int],
) -> dict[str, Any]:
    """从单帧 729 点坐标与不确定度提取尺度/运镜无关的解剖学表演指标。"""
    import numpy as np

    ih, iw = img_shape
    if pts_roi.shape[0] < 729:
        return {"face_visible": False}

    # 用核心面部点（双目+虹膜+内唇）的中位 sigma 判断是否有可信人脸（剔除背影/空景/糊脸）；
    # 在 3/4 侧脸、低头或眼镜反光场景下，远侧眼常被鼻梁/镜框遮挡导致单眼 sigma 偏高，此时以近侧清晰眼+内唇为准防止误杀自然侧脸
    l_eye_all = list(_LEFT_EYE_IDX + _LEFT_IRIS_IDX)
    r_eye_all = list(_RIGHT_EYE_IDX + _RIGHT_IRIS_IDX)
    l_eye_sig = float(np.median(sig_roi[l_eye_all]))
    r_eye_sig = float(np.median(sig_roi[r_eye_all]))
    min_eye_sig = min(l_eye_sig, r_eye_sig)
    max_eye_sig = max(l_eye_sig, r_eye_sig)
    core_idx = _LEFT_EYE_IDX + _RIGHT_EYE_IDX + _LEFT_IRIS_IDX + _RIGHT_IRIS_IDX + _INNER_LIP_IDX
    raw_core_sig = float(np.median(sig_roi[list(core_idx)]))
    if max_eye_sig >= min_eye_sig * 1.8 and min_eye_sig <= 3.2:
        near_eye_all = l_eye_all if l_eye_sig <= r_eye_sig else r_eye_all
        core_sig = float(np.median(sig_roi[near_eye_all + list(_INNER_LIP_IDX)]))
    else:
        core_sig = raw_core_sig
    all_sig = float(np.median(sig_roi))

    l_iris = pts_roi[list(_LEFT_IRIS_IDX)]
    r_iris = pts_roi[list(_RIGHT_IRIS_IDX)]
    l_iris_c = np.mean(l_iris, axis=0)
    r_iris_c = np.mean(r_iris, axis=0)
    iod = float(np.linalg.norm(l_iris_c - r_iris_c))

    # 在原图像素尺度下的面部尺寸与画面内占比
    fx0, fy0 = float(np.min(pts_img[:, 0])), float(np.min(pts_img[:, 1]))
    fx1, fy1 = float(np.max(pts_img[:, 0])), float(np.max(pts_img[:, 1]))
    face_px = max(fx1 - fx0, fy1 - fy0)
    cx_img, cy_img = (fx0 + fx1) * 0.5, (fy0 + fy1) * 0.5
    in_frame = (-0.15 * iw <= cx_img <= 1.15 * iw) and (-0.15 * ih <= cy_img <= 1.15 * ih)

    # 双眼外框与纵横比 EAR（眨眼/眯眼/睁大眼）
    l_eye = pts_roi[list(_LEFT_EYE_IDX)]
    r_eye = pts_roi[list(_RIGHT_EYE_IDX)]
    l_ew = float(np.max(l_eye[:, 0]) - np.min(l_eye[:, 0]))
    l_eh = float(np.max(l_eye[:, 1]) - np.min(l_eye[:, 1]))
    r_ew = float(np.max(r_eye[:, 0]) - np.min(r_eye[:, 0]))
    r_eh = float(np.max(r_eye[:, 1]) - np.min(r_eye[:, 1]))
    ear = 0.5 * (l_eh / max(1.0, l_ew) + r_eh / max(1.0, r_ew))

    # 判断人脸是否清晰可见且解剖合理
    face_visible = (
        in_frame
        and core_sig <= 10.5
        and iod >= 16.0
        and face_px >= max(28.0, min(iw, ih) * 0.055)
    )
    if not face_visible:
        return {"face_visible": False, "core_sigma_px": round(core_sig, 3), "median_sigma_px": round(all_sig, 3)}

    # 1) 归一化内唇垂直张合度（抗单点抖动：合并 comp08 + comp13 取上下缘 92/8 分位差 / IOD）
    lip_in = pts_roi[list(_INNER_LIP_IDX)]
    lip_core = pts_roi[list(_INNER_LIP_CORE_IDX)]
    lip_outer = pts_roi[list(_OUTER_LIP_IDX)]
    lip_h_in = float(np.percentile(lip_in[:, 1], 92) - np.percentile(lip_in[:, 1], 8))
    lip_h_core = float(np.percentile(lip_core[:, 1], 92) - np.percentile(lip_core[:, 1], 8))
    lip_open = (0.60 * lip_h_in + 0.40 * lip_h_core) / iod
    mouth_width = float(np.max(lip_outer[:, 0]) - np.min(lip_outer[:, 0])) / iod

    # 2) 眉眼垂直距离（微表情：皱眉/挑眉/惊愕）
    l_brow = pts_roi[list(_LEFT_BROW_IDX)]
    r_brow = pts_roi[list(_RIGHT_BROW_IDX)]
    l_brow_h = float(np.mean(l_eye[:, 1]) - np.percentile(l_brow[:, 1], 25)) / iod
    r_brow_h = float(np.mean(r_eye[:, 1]) - np.percentile(r_brow[:, 1], 25)) / iod
    brow_height = 0.5 * (l_brow_h + r_brow_h)

    # 3) 虹膜相对眼睑框中心偏移（视线方向：0,0 表示直视正前方）
    l_ec = np.array([(np.min(l_eye[:, 0]) + np.max(l_eye[:, 0])) * 0.5, (np.min(l_eye[:, 1]) + np.max(l_eye[:, 1])) * 0.5])
    r_ec = np.array([(np.min(r_eye[:, 0]) + np.max(r_eye[:, 0])) * 0.5, (np.min(r_eye[:, 1]) + np.max(r_eye[:, 1])) * 0.5])
    gaze_x = 0.5 * (
        float(l_iris_c[0] - l_ec[0]) / max(2.0, l_ew)
        + float(r_iris_c[0] - r_ec[0]) / max(2.0, r_ew)
    )
    gaze_y = 0.5 * (
        float(l_iris_c[1] - l_ec[1]) / max(2.0, l_eh)
        + float(r_iris_c[1] - r_ec[1]) / max(2.0, r_eh)
    )

    # 4) 头部偏航/俯仰代理量（鼻尖/鼻翼中心相对双目眼眶中点的归一化偏移，与眼球视线解耦，侧脸时 |yaw| 明显增大）
    eye_mid = 0.5 * (l_ec + r_ec)
    nose_pts = pts_roi[list(_NOSE_REF_IDX)]
    nose_c = np.mean(nose_pts, axis=0)
    yaw_proxy = float(nose_c[0] - eye_mid[0]) / iod
    pitch_proxy = float(nose_c[1] - eye_mid[1]) / iod

    return {
        "face_visible": True,
        "face_width_ratio": round((fx1 - fx0) / max(iw, 1), 4),
        "face_cx_ratio": round(cx_img / max(iw, 1), 4),
        "face_cy_ratio": round(cy_img / max(ih, 1), 4),
        "core_sigma_px": round(core_sig, 3),
        "median_sigma_px": round(all_sig, 3),
        "iod_roi": round(iod, 2),
        "lip_open": round(lip_open, 4),
        "mouth_width": round(mouth_width, 4),
        "ear": round(ear, 4),
        "brow_height": round(brow_height, 4),
        "gaze_x": round(gaze_x, 4),
        "gaze_y": round(gaze_y, 4),
        "yaw_proxy": round(yaw_proxy, 4),
        "pitch_proxy": round(pitch_proxy, 4),
    }


def aggregate_gnm_face_sequence(
    frame_metrics: list[dict[str, Any]],
    *,
    eff_fps: float,
    cut_indices: set[int] | None = None,
    vocal_env: list[float] | None = None,
    has_speech: bool = True,
    backend: str = "ai_edge_litert",
    preset: str = "edge_xxs",
) -> dict[str, Any]:
    """把逐帧 GNM 解剖指标聚合成整场戏的口型同步、微表情鲜活度、死盯镜头与面部完整度报告。"""
    import numpy as np

    n_total = len(frame_metrics)
    cuts = set(cut_indices or ())
    visible_idx = [i for i, m in enumerate(frame_metrics) if m.get("face_visible")]
    if len(visible_idx) < 4:
        return {
            "ok": True,
            "enabled": True,
            "skipped": True,
            "reason": "insufficient_visible_faces",
            "backend": backend,
            "preset": preset,
            "total_frames": n_total,
            "face_frames": len(visible_idx),
        }

    # 按硬切、重定位跨人跳变与断脸边界切成连续同脸片段，确保差分与相关性绝不跨切镜或跨角色污染
    segments: list[list[int]] = []
    cur: list[int] = []
    for i in range(n_total):
        if i in cuts and cur:
            segments.append(cur)
            cur = []
        elif cur and frame_metrics[i].get("face_visible"):
            prev_m = frame_metrics[cur[-1]]
            cur_m = frame_metrics[i]
            if (cur_m.get("relocalized") or cur_m.get("relocalized_jump")) and (
                "face_cx_ratio" in prev_m
                and "face_cx_ratio" in cur_m
                and abs(float(cur_m["face_cx_ratio"]) - float(prev_m["face_cx_ratio"])) > 0.22
            ):
                segments.append(cur)
                cur = []
        if frame_metrics[i].get("face_visible"):
            cur.append(i)
        elif cur:
            segments.append(cur)
            cur = []
    if cur:
        segments.append(cur)

    # 1) 面部几何完整度（0..1）：核心点中位不确定度 0.7~2.2px 为清晰正常脸，>4.5px 为明显模糊/畸变；
    # 3/4 侧脸 / 低头看物 / 眼镜场景远侧眼易遮挡导致 sigma 轻度偏高，适当放宽门槛避免误杀自然表演
    core_sigs = np.array([float(frame_metrics[i]["core_sigma_px"]) for i in visible_idx], dtype=np.float32)
    vis_yaws = [abs(float(frame_metrics[i].get("yaw_proxy") or 0.0)) for i in visible_idx]
    vis_ears = [float(frame_metrics[i].get("ear") or 0.28) for i in visible_idx]
    vis_pitches = [float(frame_metrics[i].get("pitch_proxy") or 0.0) for i in visible_idx]
    angled_or_bowed = (
        (float(np.mean(vis_yaws)) >= 0.11)
        or (float(np.median(vis_ears)) < 0.18)
        or (float(np.median(vis_pitches)) >= 0.52)
    )
    med_sig = float(np.median(core_sigs))
    p90_sig = float(np.percentile(core_sigs, 90))
    sig_base = 2.0 if angled_or_bowed else 1.35
    face_integrity = max(0.0, min(1.0, 1.0 - max(0.0, med_sig - sig_base) / 5.5 - max(0.0, p90_sig - (4.6 if angled_or_bowed else 3.6)) / 14.0))
    sig_distort_thr = 5.4 if angled_or_bowed else 4.2
    int_distort_thr = 0.40 if angled_or_bowed else 0.55
    face_distortion_flag = (med_sig > sig_distort_thr) or (face_integrity < int_distort_thr)

    # 2) 微表情鲜活度（0..1）+ 眨眼次数：仅在连续片段内算变化量，避免切镜换人虚高
    lip_stds: list[float] = []
    mw_stds: list[float] = []
    ear_stds: list[float] = []
    brow_stds: list[float] = []
    pose_stds: list[float] = []
    blink_events = 0
    stare_frames = 0
    total_seg_frames = 0
    yaw_abs_list: list[float] = []

    for seg in segments:
        if len(seg) < 3:
            continue
        lips = np.array([frame_metrics[i]["lip_open"] for i in seg], dtype=np.float32)
        mws = np.array([frame_metrics[i]["mouth_width"] for i in seg], dtype=np.float32)
        ears = np.array([frame_metrics[i]["ear"] for i in seg], dtype=np.float32)
        brows = np.array([frame_metrics[i]["brow_height"] for i in seg], dtype=np.float32)
        yaws = np.array([frame_metrics[i]["yaw_proxy"] for i in seg], dtype=np.float32)
        pitchs = np.array([frame_metrics[i]["pitch_proxy"] for i in seg], dtype=np.float32)
        gxs = np.array([frame_metrics[i]["gaze_x"] for i in seg], dtype=np.float32)
        gys = np.array([frame_metrics[i]["gaze_y"] for i in seg], dtype=np.float32)

        w = float(len(seg))
        lip_stds.append(float(np.std(lips)) * w)
        mw_stds.append(float(np.std(mws)) * w)
        ear_stds.append(float(np.std(ears)) * w)
        brow_stds.append(float(np.std(brows)) * w)
        pose_stds.append(float(math.hypot(float(np.std(yaws)), float(np.std(pitchs)))) * w)
        total_seg_frames += len(seg)
        yaw_abs_list.extend(np.abs(yaws).tolist())

        # 眨眼事件：EAR 相对本段中位骤降 >24% 且随后恢复
        ear_med = float(np.median(ears))
        if ear_med > 0.08:
            closed = ears < (ear_med * 0.76)
            for k in range(1, len(closed)):
                if closed[k] and not closed[k - 1]:
                    blink_events += 1

        # 死盯镜头帧：正脸直面镜头 + 虹膜死锁眼眶正中 + 视线几乎不移动
        dg = np.zeros(len(seg), dtype=np.float32)
        if len(seg) > 1:
            dg[1:] = np.hypot(np.diff(gxs), np.diff(gys))
            dg[0] = dg[1]
        for k in range(len(seg)):
            if abs(float(yaws[k])) < 0.068 and abs(float(gxs[k])) < 0.095 and abs(float(gys[k])) < 0.16 and float(dg[k]) < 0.028:
                stare_frames += 1

    denom = float(max(1, total_seg_frames))
    w_lip_std = sum(lip_stds) / denom
    w_mw_std = sum(mw_stds) / denom
    w_ear_std = sum(ear_stds) / denom
    w_brow_std = sum(brow_stds) / denom
    w_pose_std = sum(pose_stds) / denom

    # 归一化映射（基于真实影视表演校准：说话内唇 std≈0.03~0.11、口宽≈0.025、眼/眉≈0.015~0.04、头动≈0.025~0.09）
    lip_live = min(1.0, w_lip_std / 0.055)
    mw_live = min(1.0, w_mw_std / 0.038)
    eye_live = min(1.0, w_ear_std / 0.035 + (0.18 if blink_events >= 1 else 0.0))
    brow_live = min(1.0, w_brow_std / 0.028)
    pose_live = min(1.0, w_pose_std / 0.055)
    expression_liveliness = max(
        0.0,
        min(1.0, 0.30 * lip_live + 0.15 * mw_live + 0.22 * eye_live + 0.15 * brow_live + 0.18 * pose_live),
    )

    gaze_stare_ratio = float(stare_frames) / denom
    mean_yaw_abs = float(np.mean(yaw_abs_list)) if yaw_abs_list else 0.0
    clip_dur_s = float(n_total) / max(1.0, float(eff_fps or 8.0))
    # 短镜（<=4.5s）在 8fps 下易漏采 80ms 眨眼，不因 blink_events==0 把有微表情的正常直视镜头误判为死盯
    short_clip = clip_dur_s <= 4.5
    stare_live_thr = 0.32 if (short_clip and blink_events == 0) else 0.45
    dead_stare_flag = (gaze_stare_ratio >= 0.72) and (expression_liveliness < stare_live_thr) and (total_seg_frames >= 8)
    flat_expression_flag = (expression_liveliness < 0.30) and (total_seg_frames >= 8)

    # 3) 真口型同步（支持 OTS 正反打：在连续有声露脸段中取说话段相关度，同时抓全片闭嘴腹语）
    lip_sync_score = 0.80
    lip_lag_ms = 0
    lip_open_range = 0.0
    lip_frozen_flag = False
    all_lips = np.array([frame_metrics[i]["lip_open"] for i in visible_idx], dtype=np.float32)
    lip_open_range = float(np.percentile(all_lips, 92) - np.percentile(all_lips, 10))

    if has_speech and vocal_env and len(vocal_env) >= 6:
        e_full = np.asarray(vocal_env[:n_total], dtype=np.float32)
        if e_full.size < n_total:
            e_full = np.pad(e_full, (0, n_total - e_full.size), mode="edge")
        speech_floor = max(1e-3, float(np.percentile(e_full, 60)) * 0.45)

        seg_scores: list[tuple[float, float, int, float]] = []  # (lip_activity, corr, lag_ms, weight)
        max_lag = max(1, int(round(0.25 * float(eff_fps))))
        any_speech_on_face = False
        max_speaking_lip_range = 0.0
        max_speaking_lip_std = 0.0

        for seg in segments:
            if len(seg) < 6:
                continue
            seg_e = e_full[seg]
            seg_l = np.array([frame_metrics[i]["lip_open"] for i in seg], dtype=np.float32)
            # 结合张口幅度与张口速率，贴合中文辅音/元音交替节律
            seg_dl = np.abs(np.diff(seg_l, prepend=seg_l[0]))
            seg_mouth_sig = 0.72 * seg_l + 0.28 * seg_dl * 2.2
            if float(np.max(seg_e)) < speech_floor or float(np.std(seg_e)) < 1e-4:
                continue
            any_speech_on_face = True
            l_rng = float(np.percentile(seg_l, 90) - np.percentile(seg_l, 10))
            l_std = float(np.std(seg_l))
            max_speaking_lip_range = max(max_speaking_lip_range, l_rng)
            max_speaking_lip_std = max(max_speaking_lip_std, l_std)
            if l_std < 1e-4:
                seg_scores.append((0.0, -0.5, 0, float(len(seg))))
                continue
            best_c, best_lag = -1.0, 0
            for lag in range(-max_lag, max_lag + 1):
                if lag == 0:
                    ea, la = seg_e, seg_mouth_sig
                elif lag > 0:
                    ea, la = seg_e[:-lag], seg_mouth_sig[lag:]
                else:
                    ea, la = seg_e[-lag:], seg_mouth_sig[:lag]
                if ea.size < 5 or float(np.std(ea)) < 1e-5 or float(np.std(la)) < 1e-5:
                    continue
                c = float(np.corrcoef(ea, la)[0, 1])
                if not math.isnan(c) and c > best_c:
                    best_c, best_lag = c, lag
            lag_ms = int(round(best_lag * 1000.0 / float(eff_fps)))
            seg_scores.append((l_rng, best_c, lag_ms, float(len(seg))))

        if any_speech_on_face:
            if max_speaking_lip_range < 0.038 and max_speaking_lip_std < 0.012:
                # 全片有明显人声且多次露脸，但所有露脸段嘴唇几乎完全纹丝不动 -> 典型腹语/嘴型僵死
                lip_frozen_flag = True
                lip_sync_score = 0.24
                lip_lag_ms = 0
            elif seg_scores:
                # 优先采信开口活跃的说话段（OTS 场景中区分说话者特写 vs 安静倾听者反打）
                active_segs = [s for s in seg_scores if s[0] >= max(0.035, max_speaking_lip_range * 0.45)]
                chosen = active_segs or seg_scores
                w_sum = sum(s[3] for s in chosen)
                avg_corr = sum(s[1] * s[3] for s in chosen) / max(1.0, w_sum)
                # 取最活跃说话段的延迟作为主延迟
                lead = max(chosen, key=lambda s: (s[0], s[3]))
                lip_lag_ms = int(lead[2])
                amp_bonus = min(0.14, max(0.0, (max_speaking_lip_range - 0.06) * 0.85))
                lag_penalty = max(0.0, (abs(lip_lag_ms) - 130.0) / 320.0)
                lip_sync_score = max(0.24, min(1.0, 0.56 + avg_corr * 0.46 + amp_bonus - lag_penalty))

    issues: list[str] = []
    if lip_frozen_flag:
        issues.append(f"gnm_lip_frozen(range={lip_open_range:.3f})")
    elif has_speech and lip_sync_score < 0.48:
        issues.append(f"gnm_weak_lip_sync(sync={lip_sync_score:.2f},lag={lip_lag_ms}ms)")
    if dead_stare_flag:
        issues.append(f"gnm_dead_camera_stare(ratio={gaze_stare_ratio:.2f})")
    if flat_expression_flag:
        issues.append(f"gnm_flat_expression(live={expression_liveliness:.2f})")
    if face_distortion_flag:
        issues.append(f"gnm_face_distortion(sigma={med_sig:.2f}px)")

    # 仅惩罚呆板僵直死盯（低表情鲜活度，或长镜 >4.5s 全程零眨眼）；短镜不因 8fps 漏采眨眼误扣分
    stare_weight = 1.0 if (expression_liveliness < stare_live_thr or (not short_clip and blink_events == 0)) else 0.0
    stare_penalty = max(0.0, gaze_stare_ratio - 0.35) * 1.35 * stare_weight
    gnm_face_score = round(
        0.34 * lip_sync_score
        + 0.30 * expression_liveliness
        + 0.22 * face_integrity
        + 0.14 * max(0.0, 1.0 - stare_penalty),
        4,
    )
    # 对单个连续跟踪段求稳健幅度，不跨硬切或失跟比较不同人的脸。
    size_ratios = []
    for track in segments:
        widths = [frame_metrics[i].get("face_width_ratio") for i in track]
        widths = [w for w in widths if w and 0.08 <= w <= 1.25]
        if len(widths) >= max(6, eff_fps):
            lo, hi = np.percentile(widths, [10, 90])
            size_ratios.append(float(hi / lo))
    return {
        "ok": True,
        "enabled": True,
        "skipped": False,
        "backend": backend,
        "preset": preset,
        "total_frames": n_total,
        "face_frames": len(visible_idx),
        "face_scale_change": round(max(size_ratios), 3) if size_ratios else None,
        "face_coverage": round(len(visible_idx) / max(1, n_total), 4),
        "segments": len(segments),
        "lip_sync_score": round(lip_sync_score, 4),
        "lip_lag_ms": int(lip_lag_ms),
        "lip_open_range": round(lip_open_range, 4),
        "expression_liveliness": round(expression_liveliness, 4),
        "blink_events": int(blink_events),
        "gaze_stare_ratio": round(gaze_stare_ratio, 4),
        "mean_yaw_abs": round(mean_yaw_abs, 4),
        "face_integrity": round(face_integrity, 4),
        "median_sigma_px": round(med_sig, 3),
        "dead_stare_flag": bool(dead_stare_flag),
        "flat_expression_flag": bool(flat_expression_flag),
        "lip_frozen_flag": bool(lip_frozen_flag),
        "face_distortion_flag": bool(face_distortion_flag),
        "gnm_face_score": gnm_face_score,
        "issues": issues,
    }


def evaluate_clip_face_gnm(
    clip_path: Path | str,
    *,
    frames_rgb: list[Any] | None = None,
    eff_fps: float | None = None,
    cut_indices: set[int] | None = None,
    vocal_env: list[float] | None = None,
    ffmpeg: str | None = None,
    sample_fps: float = 8.0,
    has_speech: bool = True,
    preset: str | None = None,
    auto_download: bool | None = None,
    max_frames: int = 160,
) -> dict[str, Any]:
    """用 Google GNM v4 GLR（默认 edge_xxs 33MB，0 显存）评估单段视频的真口型、表情与视线质量。"""
    if os.environ.get("FILMKIT_GNM_FACE_QC", "1").strip().lower() in ("0", "false", "off", "no"):
        return {"ok": True, "enabled": False, "skipped": True, "reason": "disabled_by_env"}

    p_name = (preset or os.environ.get("FILMKIT_GNM_PRESET") or "edge_xxs").strip().lower()
    runner, backend, roi_size, err = _get_glr_runner(preset=p_name, auto_download=auto_download)
    if runner is None:
        return {"ok": True, "enabled": False, "skipped": True, "reason": err or "gnm_unavailable", "backend": backend}

    try:
        import cv2
        import numpy as np
    except Exception:
        return {"ok": True, "enabled": False, "skipped": True, "reason": "cv2_unavailable", "backend": backend}

    rgbs = frames_rgb
    fps_used = float(eff_fps or sample_fps or 8.0)
    cuts = set(cut_indices or ())

    if rgbs is None:
        p = Path(clip_path)
        if not p.is_file():
            return {"ok": False, "enabled": True, "skipped": True, "reason": "missing_file", "backend": backend}
        cap = cv2.VideoCapture(str(p))
        if not cap.isOpened():
            return {"ok": False, "enabled": True, "skipped": True, "reason": "cannot_open", "backend": backend}
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        if src_fps <= 1.0 or src_fps > 120.0:
            src_fps = 24.0
        step = max(1, int(round(src_fps / max(2.0, float(sample_fps)))))
        fps_used = src_fps / float(step)
        rgbs = []
        fidx = 0
        try:
            while len(rgbs) < max_frames:
                ok, bgr = cap.read()
                if not ok:
                    break
                if fidx % step == 0:
                    # 适度限宽至 640px（GLR 输入 ROI 448x448），兼顾远景小脸清晰度与低内存
                    h, w = bgr.shape[:2]
                    if max(h, w) > 960:
                        sc = 960.0 / float(max(h, w))
                        bgr = cv2.resize(bgr, (int(round(w * sc)), int(round(h * sc))), interpolation=cv2.INTER_AREA)
                    rgbs.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
                fidx += 1
        finally:
            cap.release()

    if not rgbs or len(rgbs) < 4:
        return {"ok": True, "enabled": True, "skipped": True, "reason": "too_short", "backend": backend}

    # 若调用方未传 cut_indices，则用轻量缩略图直方图差分自动检测硬切点
    if cut_indices is None:
        prev_small = None
        for i, rgb in enumerate(rgbs):
            sm = cv2.resize(rgb, (48, 48), interpolation=cv2.INTER_AREA).astype(np.float32)
            if prev_small is not None:
                if float(np.mean(np.abs(sm - prev_small))) > 36.0:
                    cuts.add(i)
            prev_small = sm

    # 若需要口型同步且调用方未传音频包络，用 motion_qc 同源 FFmpeg 提取 220~3200Hz 人声包络
    env = vocal_env
    if has_speech and env is None and Path(clip_path).is_file():
        from filmkit import video as vid
        from filmkit.pipeline.motion_qc import _extract_vocal_envelope

        ff = ffmpeg or vid.find_ffmpeg(None)
        env = _extract_vocal_envelope(Path(clip_path), ff, fps_used, len(rgbs))

    # 逐帧推理：首帧 / 切镜后首帧 / 丢脸后做全图粗定位 + 精裁（2 pass），连续同脸帧单 pass 跟踪（~11ms）
    frame_metrics: list[dict[str, Any]] = []
    tracked_box: tuple[float, float, float, float] | None = None
    for i, rgb in enumerate(rgbs):
        ih, iw = rgb.shape[:2]
        if i in cuts:
            tracked_box = None
        prev_box = tracked_box
        relocalized = False
        with _RUNNER_LOCK:
            if tracked_box is None:
                _, s1, _, b1 = _infer_glr_roi(runner, rgb, roi_size, box=None)
                if float(np.median(s1)) > 16.0:
                    frame_metrics.append({"face_visible": False, "core_sigma_px": round(float(np.median(s1)), 3)})
                    continue
                pts_r, sig_r, pts_i, next_box = _infer_glr_roi(runner, rgb, roi_size, box=b1)
            else:
                pts_r, sig_r, pts_i, next_box = _infer_glr_roi(runner, rgb, roi_size, box=tracked_box)
                if float(np.median(sig_r)) > 6.5:
                    # 跟踪漂移或人物快速移出 ROI，立刻重做一次全图重定位
                    _, s1, _, b1 = _infer_glr_roi(runner, rgb, roi_size, box=None)
                    if float(np.median(s1)) <= 14.0:
                        pts_r, sig_r, pts_i, next_box = _infer_glr_roi(runner, rgb, roi_size, box=b1)
                        relocalized = True
        fm = extract_frame_face_metrics(pts_r, sig_r, pts_i, (ih, iw))
        if relocalized and prev_box is not None and fm.get("face_visible"):
            prev_cx = 0.5 * (prev_box[0] + prev_box[2])
            new_cx = 0.5 * (next_box[0] + next_box[2])
            # 双人镜全图重定位跳到另一张脸（中心横跳 >22% 帧宽）时补切点，避免跨人比脸宽误报 face_scale_change
            if abs(new_cx - prev_cx) > 0.22 * float(max(1, iw)):
                cuts.add(i)
                fm["relocalized_jump"] = True
        frame_metrics.append(fm)
        tracked_box = next_box if fm.get("face_visible") else None

    return aggregate_gnm_face_sequence(
        frame_metrics,
        eff_fps=fps_used,
        cut_indices=cuts,
        vocal_env=env,
        has_speech=has_speech,
        backend=backend,
        preset=p_name,
    )
