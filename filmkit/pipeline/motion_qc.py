"""客观运动自然度、防闪烁与 Google GNM 729 点演艺/口型同步评估器（v4.5，0-GPU 极速版）。

弥补静态 5 帧 VLM 质检的盲区：
1) 致密光流动态度（dynamic_degree）：基于 Farneback 光流测算非切镜帧间的真实画面与表演动态幅度，
   自动识破「脸似雕塑一动不动」的呆板抽卡（stiff_flag=True）；
2) 运动平滑度与防闪烁（motion_smoothness / flicker_score）：对齐 VBench 运动平滑度思想，
   先剔除整场戏计划内硬切帧（避免误罚 `[Shot N]` 正常切镜），再测算二阶运动加速度抖动与亮度频闪；
3) Google GNM v4 GLR（edge_xxs 33MB，纯 CPU ~11ms/帧）729 点面部与口腔解剖学质检：
   当环境可用 TFLite 运行时（ai_edge_litert / tflite_runtime）时，自动把音画同步从 2D 粗光流升级为
   内唇张合度 vs 220~3200Hz 普通话人声包络互相关，并同步量化微表情鲜活度、眨眼、虹膜死盯镜头与
   面部几何完整度；不可用时无缝 fail-open 回退至 Farneback 光流基线。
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
    use_gnm: bool = True,
    expected_cuts: int = 0,
) -> dict[str, Any]:
    """零 GPU 测算单段视频的动态自然度、运动平滑度、防闪烁分、单镜非预期跳切检测与 GNM 729 点演艺/口型同步。"""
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
    rgbs_for_gnm: list[Any] = []
    hsv_hists: list[Any] = []
    small_grays: list[Any] = []
    sub_row_counts: list[int] = []
    luma_means: list[float] = []
    frame_idx = 0
    try:
        while len(grays) < 200:
            ok, bgr = cap.read()
            if not ok:
                break
            if frame_idx % step == 0:
                h, w = bgr.shape[:2]
                if use_gnm and len(rgbs_for_gnm) < 160:
                    if max(h, w) > 960:
                        sc = 960.0 / float(max(h, w))
                        bgr_gnm = cv2.resize(bgr, (int(round(w * sc)), int(round(h * sc))), interpolation=cv2.INTER_AREA)
                    else:
                        bgr_gnm = bgr
                    rgbs_for_gnm.append(cv2.cvtColor(bgr_gnm, cv2.COLOR_BGR2RGB))
                if w > max_width:
                    nh = max(32, int(round(h * (max_width / float(w)))))
                    bgr_small = cv2.resize(bgr, (max_width, nh), interpolation=cv2.INTER_AREA)
                else:
                    bgr_small = bgr
                g = cv2.cvtColor(bgr_small, cv2.COLOR_BGR2GRAY)
                grays.append(g)
                luma_means.append(float(np.mean(g)))
                # 轻量级 HSV 颜色直方图 + 缩略灰度帧（~0.2ms/帧），用于纯离线检测单拍镜头中途非预期硬切/叠化跳切
                thumb = cv2.resize(bgr_small, (96, 168), interpolation=cv2.INTER_AREA)
                hsv_t = cv2.cvtColor(thumb, cv2.COLOR_BGR2HSV)
                hh = cv2.calcHist([hsv_t], [0, 1], None, [16, 8], [0, 180, 0, 256])
                cv2.normalize(hh, hh)
                hsv_hists.append(hh.flatten().astype(np.float32))
                small_grays.append(cv2.cvtColor(thumb, cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0)
                # 轻量级 AI 内烧假字幕检测（每 3 抽帧跑 1 次，<0.5ms/镜）：扫描中下区水平对齐的高亮低饱和字符连通域
                if len(grays) % 3 == 1 and h >= 240 and w >= 180:
                    band = bgr[int(h * 0.55) : int(h * 0.95), int(w * 0.10) : int(w * 0.90)]
                    bh, bw = band.shape[:2]
                    hsv_b = cv2.cvtColor(band, cv2.COLOR_BGR2HSV)
                    white_m = ((hsv_b[..., 1] < 38) & (hsv_b[..., 2] > 228)).astype(np.uint8)
                    n_lbl, _, stats, _ = cv2.connectedComponentsWithStats(white_m, connectivity=8)
                    c_ys: list[float] = []
                    for k_cc in range(1, n_lbl):
                        _, cy_t, cw, ch, area = stats[k_cc]
                        if 6 <= ch <= bh * 0.16 and 3 <= cw <= bw * 0.12 and 12 <= area <= cw * ch * 0.92:
                            c_ys.append(float(cy_t) + float(ch) * 0.5)
                    best_r = 0
                    for cy_v in c_ys:
                        cnt_r = sum(1 for cy2 in c_ys if abs(cy2 - cy_v) <= 14.0)
                        if cnt_r > best_r:
                            best_r = cnt_r
                    sub_row_counts.append(best_r)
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
    cut_indices = {int(idx) + 1 for idx in np.flatnonzero(cut_mask).tolist()}
    non_cut = arr[~cut_mask]
    if non_cut.size < 3:
        non_cut = arr

    # 1) 动态度（0..1）：稳健三脚架实拍（0.15~0.55px/frame）即属电影级自然表演，不向高全局狂抖倾斜
    p75_flow = float(np.percentile(non_cut, 75))
    mean_flow = float(np.mean(non_cut))
    raw_dyn = 0.55 * mean_flow + 0.45 * p75_flow
    fb_arr = np.asarray(face_band_mags, dtype=np.float32)
    fb_nc = fb_arr[~cut_mask] if (~cut_mask).sum() >= 3 else fb_arr
    face_raw_dyn = 0.55 * float(np.mean(fb_nc)) + 0.45 * float(np.percentile(fb_nc, 75)) if fb_nc.size else raw_dyn
    if raw_dyn <= 0.08:
        dynamic_degree = max(0.0, raw_dyn / 0.08 * 0.32)
    elif raw_dyn <= 0.55:
        dynamic_degree = 0.32 + (raw_dyn - 0.08) / (0.55 - 0.08) * 0.53
    elif raw_dyn <= 3.0:
        dynamic_degree = 0.85 + min(0.15, (raw_dyn - 0.55) / 2.45 * 0.15)
    else:
        # 极端狂抖/误狂推（>3px/frame）适度扣分，防止崩坏画面拿高动态分
        dynamic_degree = max(0.55, 1.0 - (raw_dyn - 3.0) * 0.09)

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

    # 3.5) 纯离线单镜非预期跳切检测（覆盖 1 帧硬切与 3 帧叠化误切，在 FILMKIT_ZERO_GEMINI=1 跳过 VLM 时补齐盲区）
    min_hist_corr_1 = 1.0
    min_hist_corr_3 = 1.0
    max_gray_diff_1 = 0.0
    max_gray_diff_3 = 0.0
    unplanned_cut_flag = False
    if len(hsv_hists) >= 4:
        min_hist_corr_1 = min(
            float(cv2.compareHist(hsv_hists[k], hsv_hists[k + 1], cv2.HISTCMP_CORREL))
            for k in range(len(hsv_hists) - 1)
        )
        max_gray_diff_1 = max(
            float(np.mean(np.abs(small_grays[k] - small_grays[k + 1])))
            for k in range(len(small_grays) - 1)
        )
        min_hist_corr_3 = min(
            float(cv2.compareHist(hsv_hists[k], hsv_hists[k + 3], cv2.HISTCMP_CORREL))
            for k in range(len(hsv_hists) - 3)
        )
        max_gray_diff_3 = max(
            float(np.mean(np.abs(small_grays[k] - small_grays[k + 3])))
            for k in range(len(small_grays) - 3)
        )
        if int(expected_cuts or 0) <= 0:
            # 实测校准：正常连续运镜/激烈表演/舱内转头 min_h3 >= 0.91；误切/叠化跳场景 min_h3 <= 0.40 且 max_g3 >= 0.32
            if (min_hist_corr_3 <= 0.62 and max_gray_diff_3 >= 0.26) or (
                min_hist_corr_1 <= 0.68 and max_gray_diff_1 >= 0.22
            ):
                unplanned_cut_flag = True

    # 3.6) 纯离线 AI 内烧字幕检测（实测校准：干净实拍含白衣/白须/银锭 p75<=7,max<=11；模型内烧白字假字幕 p75=18,max=22）
    burned_sub_p75 = int(np.percentile(sub_row_counts, 75)) if sub_row_counts else 0
    burned_sub_max = max(sub_row_counts) if sub_row_counts else 0
    burned_subtitle_flag = bool(burned_sub_p75 >= 12 and burned_sub_max >= 15)

    # 4) 音画口型同步相关度（先提取共享人声包络，再做光流基线 + GNM 729 点精算）
    av_sync_score = 0.80
    av_lag_ms = 0
    av_sync_method = "none"
    vocal_env: list[float] = []
    if has_speech:
        vocal_env = _extract_vocal_envelope(p, ff, eff_fps, len(grays))
        env_pair = vocal_env[: len(face_band_mags)]
        if len(env_pair) == len(face_band_mags) and len(env_pair) >= 8:
            av_sync_method = "optical_flow"
            e_arr = np.asarray(env_pair, dtype=np.float32)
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
                lag_penalty = max(0.0, (abs(av_lag_ms) - 130.0) / 300.0)
                av_sync_score = max(0.25, min(1.0, 0.58 + best_corr * 0.52 - lag_penalty))
            elif e_std > 1e-3 and v_std <= 1e-4:
                av_sync_score = 0.25

    # 5) Google GNM v4 GLR 729 点面部与口腔解剖学精算（0-GPU CPU ~11ms/帧；不可用自动 fail-open）
    gnm_face: dict[str, Any] = {"ok": True, "enabled": False, "skipped": True, "reason": "disabled_by_arg"}
    if use_gnm and rgbs_for_gnm:
        try:
            from filmkit.pipeline import gnm_face_qc

            gnm_face = gnm_face_qc.evaluate_clip_face_gnm(
                p,
                frames_rgb=rgbs_for_gnm,
                eff_fps=eff_fps,
                cut_indices=cut_indices,
                vocal_env=(vocal_env[: len(rgbs_for_gnm)] if vocal_env else None),
                ffmpeg=ff,
                sample_fps=sample_fps,
                has_speech=has_speech,
            )
        except Exception as exc:
            gnm_face = {"ok": True, "enabled": False, "skipped": True, "reason": f"gnm_error:{type(exc).__name__}"}

    gnm_active = bool(gnm_face and not gnm_face.get("skipped"))
    if gnm_active and has_speech:
        # 729 点内唇张合度直接替换噪声较大的 2D 面部区粗光流口型同步
        av_sync_score = float(gnm_face.get("lip_sync_score", av_sync_score))
        av_lag_ms = int(gnm_face.get("lip_lag_ms", av_lag_ms))
        av_sync_method = "gnm_glr_729"

    # 仅真正定格幻灯片（全局与人物上中区同时近乎零光流）才标纯光流僵片；稳健三脚架全景/过肩镜绝不误伤
    static_frozen = (dynamic_degree < 0.08) and (face_raw_dyn < 0.06)
    stiff_flag = static_frozen or (
        gnm_active
        and bool(gnm_face.get("flat_expression_flag"))
        and (bool(gnm_face.get("dead_stare_flag")) or bool(gnm_face.get("lip_frozen_flag")))
    )
    issues: list[str] = []
    if unplanned_cut_flag:
        issues.append(f"unplanned_mid_shot_cut(h1={min_hist_corr_1:.2f},h3={min_hist_corr_3:.2f},g3={max_gray_diff_3:.2f})")
    if burned_subtitle_flag:
        issues.append(f"burned_in_ai_subtitle(p75={burned_sub_p75},max={burned_sub_max})")
    if static_frozen:
        issues.append(f"stiff_static_motion(dyn={dynamic_degree:.2f},face={face_raw_dyn:.3f})")
    if motion_smoothness < 0.52:
        issues.append(f"temporal_jitter(smooth={motion_smoothness:.2f})")
    if flicker_score < 0.65:
        issues.append(f"luma_flicker(score={flicker_score:.2f})")
    if has_speech and av_sync_score < 0.48 and not (gnm_active and gnm_face.get("lip_frozen_flag")):
        issues.append(f"weak_av_lip_sync(sync={av_sync_score:.2f},lag={av_lag_ms}ms)")
    if gnm_active:
        for gi in (gnm_face.get("issues") or []):
            if gi not in issues:
                issues.append(str(gi))

    if gnm_active:
        gnm_score = float(gnm_face.get("gnm_face_score", 0.75))
        dynamics_score = round(
            0.28 * dynamic_degree
            + 0.20 * motion_smoothness
            + 0.10 * flicker_score
            + 0.20 * av_sync_score
            + 0.22 * gnm_score,
            4,
        )
    else:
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
        "av_sync_method": av_sync_method,
        "detected_cuts": int(np.sum(cut_mask)),
        "unplanned_cut_flag": bool(unplanned_cut_flag),
        "burned_subtitle_flag": bool(burned_subtitle_flag),
        "burned_sub_p75": int(burned_sub_p75),
        "burned_sub_max": int(burned_sub_max),
        "min_hist_corr_1": round(min_hist_corr_1, 4),
        "min_hist_corr_3": round(min_hist_corr_3, 4),
        "max_gray_diff_1": round(max_gray_diff_1, 4),
        "max_gray_diff_3": round(max_gray_diff_3, 4),
        "mean_flow_px": round(mean_flow, 3),
        "face_flow_px": round(face_raw_dyn, 3),
        "stiff_flag": bool(stiff_flag),
        "gnm_face": gnm_face,
        "dynamics_score": dynamics_score,
        "issues": issues,
    }
