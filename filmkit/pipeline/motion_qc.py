"""客观运动自然度、防闪烁与音画口型同步评估器（v4.4，0-GPU 极速版）。

弥补静态 5 帧 VLM 质检的盲区：
1) 致密光流动态度（dynamic_degree）：基于 Farneback 光流测算非切镜帧间的真实画面与表演动态幅度，
   自动识破「脸似雕塑一动不动」的呆板抽卡（stiff_flag=True）；
2) 运动平滑度与防闪烁（motion_smoothness / flicker_score）：对齐 VBench 运动平滑度思想，
   先剔除整场戏计划内硬切帧（避免误罚 `[Shot N]` 正常切镜），再测算二阶运动加速度抖动与亮度频闪；
3) 音画口型同步相关度（av_sync_score / av_lag_ms）：把 220~3200Hz 普通话人声包络与人物中上部面部区域视觉变化
   做 [-250ms, +250ms] 互相关，拦截「有声音但嘴型僵死不动或严重声画错拍」的废片。
"""
from __future__ import annotations

import math
import subprocess
from pathlib import Path
from typing import Any

from filmkit import video as vid


def _extract_vocal_envelope(clip_path: Path, ffmpeg: str, fps: float, n_frames: int) -> list[float]:
    """用 FFmpeg 提取 220~3200Hz 人声频段原始 8kHz PCM，按帧率折算每帧归一化 RMS 包络。"""
    if n_frames <= 0:
        return []
    sr = 8000
    cmd = [
        ffmpeg, "-v", "error", "-i", str(clip_path), "-vn",
        "-af", f"highpass=f=220,lowpass=f=3200,aresample={sr}",
        "-ac", "1", "-f", "s16le", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=30)
        if proc.returncode != 0 or len(proc.stdout) < 320:
            return []
        import numpy as np

        samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
        hop = max(1, int(round(sr / float(fps))))
        env: list[float] = []
        for i in range(n_frames):
            seg = samples[i * hop : (i + 1) * hop]
            if seg.size == 0:
                env.append(0.0)
            else:
                env.append(float(math.sqrt(float(np.mean(seg * seg)) + 1e-12)))
        return env
    except Exception:
        return []


def evaluate_clip_dynamics(
    clip_path: Path | str,
    *,
    ffmpeg: str | None = None,
    sample_fps: float = 8.0,
    has_speech: bool = True,
    max_width: int = 192,
) -> dict[str, Any]:
    """零 GPU 测算单段视频的动态自然度、运动平滑度、防闪烁分与音画口型同步相关度。"""
    p = Path(clip_path)
    if not p.is_file():
        return {"ok": False, "skipped": True, "reason": "missing_file", "dynamics_score": 0.5}
    try:
        import cv2
        import numpy as np
    except Exception:
        return {"ok": True, "skipped": True, "reason": "cv2_unavailable", "dynamics_score": 0.75}

    ff = ffmpeg or vid.find_ffmpeg(None)
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return {"ok": False, "skipped": True, "reason": "cannot_open", "dynamics_score": 0.5}
    src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
    if src_fps <= 1.0 or src_fps > 120.0:
        src_fps = 24.0
    step = max(1, int(round(src_fps / max(2.0, float(sample_fps)))))
    eff_fps = src_fps / float(step)

    grays: list[Any] = []
    luma_means: list[float] = []
    frame_idx = 0
    try:
        while len(grays) < 200:
            ok, bgr = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                h, w = bgr.shape[:2]
                if w > max_width:
                    nh = max(32, int(round(h * (max_width / float(w)))))
                    bgr = cv2.resize(bgr, (max_width, nh), interpolation=cv2.INTER_AREA)
                g = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
                grays.append(g)
                luma_means.append(float(np.mean(g)))
            frame_idx += 1
    finally:
        cap.release()

    if len(grays) < 4:
        return {"ok": True, "skipped": True, "reason": "too_short", "dynamics_score": 0.75}

    # 逐帧计算 Farneback 致密光流幅值 + 人物上中区（面部/口唇常驻带）局部动态能量
    mags: list[float] = []
    face_band_mags: list[float] = []
    luma_diffs: list[float] = []
    gh, gw = grays[0].shape[:2]
    fy0, fy1 = int(gh * 0.12), int(gh * 0.65)
    fx0, fx1 = int(gw * 0.15), int(gw * 0.85)
    for i in range(len(grays) - 1):
        flow = cv2.calcOpticalFlowFarneback(grays[i], grays[i + 1], None, 0.5, 2, 11, 2, 5, 1.1, 0)
        mag = np.sqrt(flow[..., 0] ** 2 + flow[..., 1] ** 2)
        mags.append(float(np.mean(mag)))
        fb = mag[fy0:fy1, fx0:fx1]
        face_band_mags.append(float(np.mean(fb)) if fb.size else float(np.mean(mag)))
        luma_diffs.append(abs(luma_means[i + 1] - luma_means[i]))

    arr = np.asarray(mags, dtype=np.float32)
    med = float(np.median(arr)) + 1e-6
    # 识别整场戏内部计划硬切点（单帧跳变 > 4.5x 中位数且 > 3.5px），计算平滑度与闪烁时剔除硬切，避免误罚正常切镜
    cut_mask = (arr > max(3.5, med * 4.5))
    non_cut = arr[~cut_mask]
    if non_cut.size < 3:
        non_cut = arr

    # 1) 动态度（0..1）：理想影视表演非切镜光流在 0.35~3.2 px/frame（192px 宽尺度下）
    p75_flow = float(np.percentile(non_cut, 75))
    mean_flow = float(np.mean(non_cut))
    raw_dyn = 0.55 * mean_flow + 0.45 * p75_flow
    if raw_dyn <= 0.08:
        dynamic_degree = max(0.0, raw_dyn / 0.08 * 0.25)
    elif raw_dyn <= 1.2:
        dynamic_degree = 0.25 + (raw_dyn - 0.08) / (1.2 - 0.08) * 0.65
    elif raw_dyn <= 4.0:
        dynamic_degree = 0.90 + min(0.10, (raw_dyn - 1.2) / 2.8 * 0.10)
    else:
        # 极端狂抖（>4px/frame）适度扣分，防止崩坏画面拿高动态分
        dynamic_degree = max(0.55, 1.0 - (raw_dyn - 4.0) * 0.08)

    # 2) 运动平滑度（0..1）：二阶差分相对抖动越低越丝滑
    if non_cut.size >= 4:
        accel = np.abs(np.diff(non_cut, n=2))
        jitter = float(np.mean(accel)) / (float(np.mean(non_cut)) + 0.25)
        motion_smoothness = max(0.0, min(1.0, 1.0 - jitter * 0.55))
    else:
        motion_smoothness = 0.85

    # 3) 防亮度闪烁分（0..1）：非切镜帧间平均亮度波动 < 2.5 为极佳
    ld_arr = np.asarray(luma_diffs, dtype=np.float32)
    ld_nc = ld_arr[~cut_mask] if (~cut_mask).sum() >= 3 else ld_arr
    mean_flicker = float(np.mean(ld_nc))
    flicker_score = max(0.0, min(1.0, 1.0 - max(0.0, mean_flicker - 1.2) / 14.0))

    # 4) 音画口型同步相关度（0..1 + lag_ms）
    av_sync_score = 0.80
    av_lag_ms = 0
    if has_speech:
        env = _extract_vocal_envelope(p, ff, eff_fps, len(face_band_mags))
        if len(env) == len(face_band_mags) and len(env) >= 8:
            e_arr = np.asarray(env, dtype=np.float32)
            v_arr = np.asarray(face_band_mags, dtype=np.float32)
            # 切镜帧钳位避免拉偏相关性
            v_clean = np.where(cut_mask, float(np.median(v_arr)), v_arr)
            e_std = float(np.std(e_arr))
            v_std = float(np.std(v_clean))
            if e_std > 1e-4 and v_std > 1e-4:
                max_lag = max(1, int(round(0.25 * eff_fps)))
                best_corr, best_lag = -1.0, 0
                for lag in range(-max_lag, max_lag + 1):
                    if lag == 0:
                        ea, va = e_arr, v_clean
                    elif lag > 0:
                        ea, va = e_arr[:-lag], v_clean[lag:]
                    else:
                        ea, va = e_arr[-lag:], v_clean[:lag]
                    if ea.size < 6:
                        continue
                    c = float(np.corrcoef(ea, va)[0, 1])
                    if not math.isnan(c) and c > best_corr:
                        best_corr, best_lag = c, lag
                av_lag_ms = int(round(best_lag * 1000.0 / eff_fps))
                # 正常真实说话镜头面部活动与语音包络呈正相关（0.15~0.65），映射至 0.45~1.0；极端反相或零活动压低
                lag_penalty = max(0.0, (abs(av_lag_ms) - 130.0) / 300.0)
                av_sync_score = max(0.25, min(1.0, 0.58 + best_corr * 0.52 - lag_penalty))
            elif e_std > 1e-3 and v_std <= 1e-4:
                av_sync_score = 0.25

    stiff_flag = dynamic_degree < 0.22
    issues: list[str] = []
    if stiff_flag:
        issues.append(f"stiff_static_motion(dyn={dynamic_degree:.2f})")
    if motion_smoothness < 0.52:
        issues.append(f"temporal_jitter(smooth={motion_smoothness:.2f})")
    if flicker_score < 0.65:
        issues.append(f"luma_flicker(score={flicker_score:.2f})")
    if has_speech and av_sync_score < 0.48:
        issues.append(f"weak_av_lip_sync(sync={av_sync_score:.2f},lag={av_lag_ms}ms)")

    dynamics_score = round(
        0.38 * dynamic_degree + 0.27 * motion_smoothness + 0.15 * flicker_score + 0.20 * av_sync_score,
        4,
    )
    return {
        "ok": True,
        "skipped": False,
        "dynamic_degree": round(dynamic_degree, 4),
        "motion_smoothness": round(motion_smoothness, 4),
        "flicker_score": round(flicker_score, 4),
        "av_sync_score": round(av_sync_score, 4),
        "av_lag_ms": int(av_lag_ms),
        "detected_cuts": int(np.sum(cut_mask)),
        "mean_flow_px": round(mean_flow, 3),
        "stiff_flag": bool(stiff_flag),
        "dynamics_score": dynamics_score,
        "issues": issues,
    }
