"""时间轴关键帧动画曲线（缩放/平移/淡入淡出）与独立多轨音频增益包络编译器：
纯 Python 标准库将前端多点关键帧 JSON 编译为 FFmpeg 逐帧动态表达式（scale=eval=frame + crop + eq/volume），
零额外依赖、实时渲染到成片与秒级快封，支持 linear / ease_in_out / ease_out 缓动曲线。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_VALID_EASINGS = ("linear", "ease_in_out", "ease_out")


def normalize_keyframes(raw: Any) -> list[dict[str, Any]]:
    """清洗并按归一化时间 t (0.0~1.0) 排序关键帧列表。"""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except Exception:
            raw = []
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            t = max(0.0, min(1.0, float(item.get("t", 0.0))))
            scale = max(1.0, min(2.5, float(item.get("scale", 1.0))))
            x = max(-0.45, min(0.45, float(item.get("x", 0.0))))
            y = max(-0.45, min(0.45, float(item.get("y", 0.0))))
            opacity = max(0.0, min(1.0, float(item.get("opacity", 1.0))))
        except (TypeError, ValueError):
            continue
        easing = str(item.get("easing") or "ease_in_out").strip().lower()
        if easing not in _VALID_EASINGS:
            easing = "ease_in_out"
        out.append({
            "t": round(t, 4),
            "scale": round(scale, 3),
            "x": round(x, 4),
            "y": round(y, 4),
            "opacity": round(opacity, 3),
            "easing": easing,
        })
    out.sort(key=lambda k: k["t"])
    # 合并几乎重合的时间点
    dedup: list[dict[str, Any]] = []
    for kf in out:
        if dedup and abs(kf["t"] - dedup[-1]["t"]) < 0.005:
            dedup[-1] = kf
        else:
            dedup.append(kf)
    return dedup[:16]


def has_active_keyframes(kfs: list[dict[str, Any]]) -> bool:
    """判断关键帧列表是否包含实际的非默认变换（避免无谓重算）。"""
    if not kfs:
        return False
    for k in kfs:
        if (
            abs(float(k.get("scale", 1.0)) - 1.0) > 0.005
            or abs(float(k.get("x", 0.0))) > 0.002
            or abs(float(k.get("y", 0.0))) > 0.002
            or abs(float(k.get("opacity", 1.0)) - 1.0) > 0.01
        ):
            return True
    return False


def _piecewise_expr(kfs: list[dict[str, Any]], key: str, duration: float) -> str:
    """将多点关键帧编译为 FFmpeg 嵌套 between/if 分段缓动数学表达式（变量为 t，单位秒）。"""
    dur = max(0.1, float(duration))
    if len(kfs) == 1:
        return f"{float(kfs[0][key]):.4f}"

    # 保证覆盖首尾边界
    pts = list(kfs)
    if pts[0]["t"] > 0.001:
        pts.insert(0, {**pts[0], "t": 0.0})
    if pts[-1]["t"] < 0.999:
        pts.append({**pts[-1], "t": 1.0})

    # 从后往前嵌套 if(lt(t, t1), seg_expr, next_expr)
    expr = f"{float(pts[-1][key]):.4f}"
    for i in range(len(pts) - 2, -1, -1):
        p0, p1 = pts[i], pts[i + 1]
        t0 = round(float(p0["t"]) * dur, 4)
        t1 = round(float(p1["t"]) * dur, 4)
        v0 = float(p0[key])
        v1 = float(p1[key])
        dt = max(0.001, t1 - t0)
        if abs(v1 - v0) < 1e-5:
            seg = f"{v0:.4f}"
        else:
            u = f"clip((t-{t0:.4f})/{dt:.4f},0,1)"
            easing = p1.get("easing") or p0.get("easing") or "linear"
            if easing == "ease_in_out":
                # Smoothstep cubic: u*u*(3 - 2*u)
                w_expr = f"(({u})*({u})*(3-2*({u})))"
            elif easing == "ease_out":
                # Quadratic ease-out: 1 - (1-u)^2
                w_expr = f"(1-(1-({u}))*(1-({u})))"
            else:
                w_expr = u
            seg = f"({v0:.4f}+({v1 - v0:.4f})*{w_expr})"
        expr = f"if(lt(t,{t1:.4f}),{seg},{expr})"
    return expr


def compile_keyframe_vf(
    keyframes: Any,
    width: int,
    height: int,
    duration: float,
) -> str:
    """编译多点关键帧为标准 FFmpeg 视频滤镜链（已缩放至目标分辨率 WxH 后调用）。

    使用 scale=eval=frame 动态逐帧缩放 + crop 定尺寸平滑平移，再在需要时叠加 eq 亮度淡出模拟透明度曲线，
    全 24/30fps 流畅运行且输出严格锁定为偶像素 (width x height)。
    """
    kfs = normalize_keyframes(keyframes)
    if not has_active_keyframes(kfs):
        return ""
    w = max(2, int(width) - (int(width) % 2))
    h = max(2, int(height) - (int(height) % 2))
    dur = max(0.2, float(duration or 3.0))

    parts: list[str] = []
    need_geom = any(
        abs(k["scale"] - 1.0) > 0.005 or abs(k["x"]) > 0.002 or abs(k["y"]) > 0.002
        for k in kfs
    )
    if need_geom:
        # 保证有平移时至少微放大一点点，防止 crop 越界黑边
        eff_kfs = []
        for k in kfs:
            need_pad = max(abs(k["x"]), abs(k["y"]))
            min_sc = 1.0 + need_pad * 2.04
            eff_kfs.append({**k, "scale": max(k["scale"], min_sc)})
        sc_expr = _piecewise_expr(eff_kfs, "scale", dur)
        x_expr = _piecewise_expr(eff_kfs, "x", dur)
        y_expr = _piecewise_expr(eff_kfs, "y", dur)
        # 逐帧动态缩放 (始终 >= W x H)，随后固定输出 W x H 居中+偏移裁切
        parts.append(
            f"scale=w='max({w},trunc({w}*({sc_expr})/2)*2)':"
            f"h='max({h},trunc({h}*({sc_expr})/2)*2)':eval=frame:flags=lanczos"
        )
        parts.append(
            f"crop=w={w}:h={h}:"
            f"x='clip((iw-{w})/2+({x_expr})*{w},0,iw-{w})':"
            f"y='clip((ih-{h})/2+({y_expr})*{h},0,ih-{h})'"
        )

    need_opacity = any(abs(k["opacity"] - 1.0) > 0.01 for k in kfs)
    if need_opacity:
        # 以视频黑位 (Y=16) 为中心缩放亮度和色度，按帧计算每一段透明度。
        # eq 的亮度对比度以 128 为中心，需平移回黑位。始终使用有限范围 YUV。
        opacity = _piecewise_expr(kfs, "opacity", dur)
        parts.append(
            f"scale=out_range=tv,format=yuv420p,eq=eval=frame:contrast='{opacity}':"
            f"brightness='(({opacity})-1)*112/255':saturation='{opacity}'"
        )

    return ",".join(parts)


def apply_keyframes(ffmpeg, ffprobe, source: Path, dest: Path, keyframes, *,
                    crf=16, preset="fast", threads=4) -> Path:
    """完整渲染与快封复用同一曲线。取裁帧、变速和超分后的实际画幅与时长。"""
    from .. import video as vid

    frames = normalize_keyframes(keyframes)
    if not has_active_keyframes(frames):
        return source
    width, height = vid.probe_resolution(source, ffmpeg, ffprobe)
    vf = compile_keyframe_vf(frames, width, height, vid.probe_duration(source, ffmpeg, ffprobe))
    if not vf:
        return source
    vid.run([ffmpeg, "-y", "-v", "error", "-i", str(source), "-vf", vf,
             "-c:v", "libx264", "-preset", str(preset), "-crf", str(crf),
             "-threads", str(threads), "-pix_fmt", "yuv420p", "-c:a", "copy", str(dest)])
    return dest


def compile_audio_gain_af(audio_gain: float = 1.0) -> str:
    """编译单镜独立人声轨增益滤镜（支持静音 0.0 到 2.0x 增益微调）。"""
    g = max(0.0, min(2.0, float(audio_gain if audio_gain is not None else 1.0)))
    if abs(g - 1.0) < 0.01:
        return ""
    return f"volume={g:.3f}"
