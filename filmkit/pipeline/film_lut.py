"""电影级 Kodak 2383 印片 3D LUT（.cube）生成器与真实红通道高光光晕（Halation）滤镜模块（v4.2）。

纯标准库生成 33x33x33 三维色彩查找表，零外部模型依赖、纯 CPU FFmpeg tetrahedral 插值毫秒级渲染：
- 模拟经典 Kodak 2383 院线胶片特性：柔和肩部高光滚降（彻底消解 AI 数码额头油光与死白过曝）、
  扎实暗部黑位（0.008 胶片暗底）与克制的暗青/暖金影调分离；
- 内置肤色保护权重（防止亚洲肤色偏移发橘或发黄），并支持可调混合强度（默认 0.45）；
- 配套真实红橙色高光光晕（Halation）FFmpeg 复杂滤镜图，模拟 35mm 胶片片基反射红晕。
"""
from __future__ import annotations

import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_KODAK_2383_LUT = ROOT / "assets" / "luts" / "kodak_2383_cinema.cube"


def _clamp01(x: float) -> float:
    return 0.0 if x < 0.0 else (1.0 if x > 1.0 else x)


def _filmic_shoulder(x: float) -> float:
    """胶片 S 型密度响应：轻托暗部胶片黑位，中调自然微立，0.76 以上柔顺滚降防数码死白。"""
    x = _clamp01(x)
    # 轻微暗部托底 + 柔和 S 曲线
    s = x * x * (3.0 - 2.0 * x)
    base = 0.72 * x + 0.28 * s
    # 高光肩部滚降（> 0.76 时平滑压缩到 0.965，消除额头/天空数码硬切）
    if base > 0.76:
        over = (base - 0.76) / 0.24
        base = 0.76 + 0.205 * (1.0 - math.exp(-1.75 * over)) / (1.0 - math.exp(-1.75))
    return _clamp01(0.008 + base * 0.992)


def kodak_2383_map_rgb(r: float, g: float, b: float, *, strength: float = 0.48) -> tuple[float, float, float]:
    """将归一化线性/sRGB (r, g, b) 映射为 Kodak 2383 院线电影胶片色值（保护黄种人自然哑光肤色）。"""
    r0, g0, b0 = _clamp01(r), _clamp01(g), _clamp01(b)
    luma = 0.2126 * r0 + 0.7152 * g0 + 0.0722 * b0

    # 1) 胶片肩部密度曲线
    rf = _filmic_shoulder(r0)
    gf = _filmic_shoulder(g0)
    bf = _filmic_shoulder(b0)

    # 2) Kodak 2383 特征交叉色分离：暗部极轻青蓝沉稳感，中高调温润暖金（肤色区自动衰减防止偏橘）
    shadow_w = max(0.0, 1.0 - luma / 0.38) ** 1.6
    high_w = max(0.0, (luma - 0.42) / 0.58) ** 1.4
    # 亚洲肤色检测（r > g > b 且位于中亮区）-> 柔化偏色幅度保护真实肤色
    is_skin = 1.0 if (r0 > g0 > b0 and 0.22 <= luma <= 0.80 and (r0 - b0) > 0.06) else 0.0
    color_guard = 1.0 - 0.55 * is_skin

    rf = _clamp01(rf - 0.016 * shadow_w * color_guard + 0.018 * high_w * color_guard)
    gf = _clamp01(gf + 0.004 * shadow_w * color_guard + 0.006 * high_w * color_guard)
    bf = _clamp01(bf + 0.024 * shadow_w * color_guard - 0.022 * high_w * color_guard)

    # 3) 极轻电影低饱和收口（去 AI 高饱和塑料味，保留古装暗金/靛蓝质感）
    lf = 0.2126 * rf + 0.7152 * gf + 0.0722 * bf
    sat = 0.94
    rf = _clamp01(lf + (rf - lf) * sat)
    gf = _clamp01(lf + (gf - lf) * sat)
    bf = _clamp01(lf + (bf - lf) * sat)

    st = _clamp01(strength)
    return (
        round(r0 * (1.0 - st) + rf * st, 6),
        round(g0 * (1.0 - st) + gf * st, 6),
        round(b0 * (1.0 - st) + bf * st, 6),
    )


def ensure_kodak_2383_lut(
    dst: Path | None = None,
    *,
    size: int = 33,
    strength: float = 0.48,
    overwrite: bool = False,
) -> Path:
    """生成并缓存标准 .cube 3D LUT（供 FFmpeg lut3d=interp=tetrahedral 使用）。"""
    out = Path(dst) if dst else DEFAULT_KODAK_2383_LUT
    if out.is_file() and out.stat().st_size > 10_000 and not overwrite:
        return out
    n = max(17, min(33, int(size)))
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        'TITLE "FilmKit Kodak 2383 Cinema Print Emulation"',
        f"LUT_3D_SIZE {n}",
        "DOMAIN_MIN 0.0 0.0 0.0",
        "DOMAIN_MAX 1.0 1.0 1.0",
    ]
    denom = float(n - 1)
    # Adobe .cube 3D LUT 标准遍历顺序：R 最内层变化最快，G 次之，B 最外层
    for bi in range(n):
        b = bi / denom
        for gi in range(n):
            g = gi / denom
            for ri in range(n):
                r = ri / denom
                ro, go, bo = kodak_2383_map_rgb(r, g, b, strength=strength)
                lines.append(f"{ro:.6f} {go:.6f} {bo:.6f}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def escape_ffmpeg_filter_path(path: Path) -> str:
    """转义 FFmpeg 滤镜路径中的冒号、反斜杠与单引号，兼容 macOS/Linux/Windows。"""
    s = Path(path).resolve().as_posix()
    return s.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def build_kodak_2383_halation_chains(
    in_label: str,
    out_label: str,
    *,
    lut_path: Path | None = None,
    halation_opacity: float = 0.11,
    halation_sigma: float = 7.5,
    grain: float = 1.8,
    organic_luma_grain: bool = True,
    shutter_180: bool = False,
    vignette: bool = False,
) -> list[str]:
    """构造 FFmpeg 复合滤镜段：Kodak 2383 3D LUT + 真实红橙高光 Halation + 亮度响应 35mm 银盐有机颗粒 + 可选 180° 快门模糊。"""
    lp = ensure_kodak_2383_lut(lut_path)
    esc = escape_ffmpeg_filter_path(lp)
    op = max(0.0, min(0.35, float(halation_opacity)))
    pre_shutter = "tmix=frames=2:weights='0.86 0.14'," if shutter_180 else ""
    chains: list[str] = []
    # 1) Kodak 2383 LUT + 可选红橙高光 Halation
    if op <= 0.005:
        chains.append(f"{in_label}{pre_shutter}lut3d=file='{esc}':interp=tetrahedral[_k2383_col]")
    else:
        chains.extend([
            f"{in_label}{pre_shutter}lut3d=file='{esc}':interp=tetrahedral,format=gbrp,split=2[_kbase][_khal_in]",
            (
                "[_khal_in]"
                "lutrgb=r='clip((val-196)*3.2,0,255)':g='clip((val-212)*1.0,0,255)':b='0',"
                f"gblur=sigma={float(halation_sigma):.1f}[_khal]"
            ),
            f"[_kbase][_khal]blend=all_mode=screen:all_opacity={op:.3f},format=yuv420p[_k2383_col]",
        ])

    vig = ",vignette=PI/10.5" if vignette else ""
    if grain <= 0.0:
        chains.append(f"[_k2383_col]null{vig}{out_label}")
        return chains

    if organic_luma_grain:
        # 亮度响应 35mm 银盐有机颗粒：先生成柔化银盐团簇，再按中调权重（中间调实、极暗部与极亮高光自动收敛）融合，彻底去 1px 数码椒盐噪点
        g_amp = max(1.0, min(8.0, float(grain) * 1.45))
        chains.extend([
            "[_k2383_col]format=yuv420p,split=2[_kg_orig][_kg_src]",
            f"[_kg_src]noise=c0s={g_amp:.2f}:c0f=t+u:c1s=0:c2s=0,gblur=sigma=0.35:planes=1[_kg_noisy]",
            (
                "[_kg_orig][_kg_noisy]blend="
                "c0_expr='A + (B-A)*(0.25 + 0.75*(1 - abs(A-128)/128))':"
                f"c1_expr='A':c2_expr='A'{vig}{out_label}"
            ),
        ])
    else:
        chains.append(f"[_k2383_col]noise=c0s={float(grain):.2f}:c0f=t+u:c1s=0:c2s=0{vig}{out_label}")
    return chains


def build_luminous_porcelain_chains(
    in_label: str,
    out_label: str,
    *,
    glow_opacity: float = 0.11,
    glow_sigma: float = 6.5,
) -> list[str]:
    """构造 Seedance/Kling 对标级「清透白皙人像 Pro」光学母带滤镜段：
    1) 精准提亮东亚人像中亮调肤色并去黄发灰（清净冷白粉透曲线，高光自然收口不炸白，零胶片颗粒）；
    2) 真·电影级 1/8 Black Pro-Mist 柔光漫射层（提取中高亮肤色层柔化后以极轻 Screen 叠回，产出次表面通透光感）；
    3) 轻度眼神/发丝微锐化（只保眼睫与唇线清透锐度，不拉粗毛孔）。
    """
    op = max(0.0, min(0.25, float(glow_opacity)))
    # 中性清净提亮曲线（全程留在单一 gbrp RGB 空间一次完成 curves -> Pro-Mist 柔光混合，避免中途 eq 触发额外 YUV420p 色度下采样往返）
    rgb_curves = (
        "curves=master='0/0 0.14/0.155 0.45/0.512 0.68/0.748 0.86/0.898 1/1'"
        ":r='0/0 0.50/0.504 1/1'"
        ":g='0/0 0.50/0.502 1/1'"
        ":b='0/0 0.50/0.506 1/1'"
    )
    yuv_tail = "format=yuv420p,eq=saturation=0.985:contrast=1.01,unsharp=3:3:0.22:3:3:0.0"
    if op <= 0.005:
        return [f"{in_label}format=gbrp,{rgb_curves},{yuv_tail}{out_label}"]
    return [
        f"{in_label}format=gbrp,{rgb_curves},split=2[_lp_base][_lp_glow_in]",
        (
            "[_lp_glow_in]"
            "lutrgb=r='clip((val-162)*2.15,0,255)':g='clip((val-162)*2.15,0,255)':b='clip((val-160)*2.15,0,255)',"
            f"gblur=sigma={float(glow_sigma):.1f}[_lp_glow]"
        ),
        f"[_lp_base][_lp_glow]blend=all_mode=screen:all_opacity={op:.3f},{yuv_tail}{out_label}",
    ]
