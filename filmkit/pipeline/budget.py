"""出片前预估:显存峰值 + 每镜耗时 ETA,跑之前就知道会不会爆、要等多久。

系数全部来自 4090 D 24G 的实测(memory/gotchas 有出处),按 像素×帧 的
"工作量" 线性缩放。预估是量级参考,不是承诺 —— 但能提前拦住「跑到第三镜
才 OOM」和「等 40 分钟才发现配置写错」。

用法:
  出片自动打印(make_film.py preflight 后);不单独暴露 CLI。
"""
import os

from .common import log

# ---- 实测锚点(4090 D 24G)----
# H3 生成: 832x480/90f/20步 ≈ 100s (malang 3 镜 4m38s); 1344x768/124f/30步 ≈ 660s (11 分钟)
# 两者工作量(像素×帧)比 ≈ 2.8,耗时比 6.6 —— 步数不同导致非线性,取保守的 660s/1.56Mpxf
H3_SECONDS_PER_MEGAPIXEL_FRAME = 660.0 / (1344 * 768 * 124 / 1e6)
H3_PEAK_GB = 19.5                      # 量化权重常驻,与分辨率基本无关(block swap)
H3_BF16_PEAK_GB = 55.0
# LTX25 生成(蒸馏): 1344x768/121f ≈ 74s; 1792x1024/121f ≈ 113s
LTX_SECONDS_PER_MEGAPIXEL_FRAME = 74.0 / (1344 * 768 * 121 / 1e6)
LTX_PEAK_GB = {                          # 实测峰值,按分辨率档
    "1344x768": 23.0,
    "1792x1024": 23.5,                    # 24G 极限,只余 ~0.7G
}
LTX_PEAK_DEFAULT = 24.0                  # 更高分辨率按爆算,宁可提前警告
# 没测过的分辨率按像素数插值,而不是一律取那个保守默认值 —— 否则预览档(832x448)
# 会被报成比正片还高的 24.0G,反而误导。用两个实测点定线:
#   1344x768(1.032 MP) -> 23.0G;1792x1024(1.835 MP) -> 23.5G
# 斜率 ~0.62 G/MP,截距 ~22.4G。截距这么大是因为 22B 权重常驻就占掉绝大部分,
# 激活值只随像素小幅变化 —— 所以降分辨率**省时间不省显存**,别指望靠它躲 OOM。
LTX_PEAK_SLOPE_GB_PER_MP = (23.5 - 23.0) / (1792 * 1024 / 1e6 - 1344 * 768 / 1e6)
LTX_PEAK_BASE_GB = 23.0 - LTX_PEAK_SLOPE_GB_PER_MP * (1344 * 768 / 1e6)
# 超分(SeedVR2 7B int8, →1080p): 1344x768/124f ≈ 4.3 分钟,峰值 20.3G
UPSCALE_SECONDS = 260.0
UPSCALE_PEAK_GB = 20.3
# 口型(InfiniteTalk V2V + lightx2v 4 步): 实测 ~5 分钟/镜,峰值 ~17G(block_swap=20)
LIPS_SECONDS = 300.0
LIPS_PEAK_GB = 17.0
# CosyVoice: 模型加载 45~54s(一次性)+ 每句 4~11s(取 8)
TTS_LOAD_SECONDS = 50.0
TTS_PER_LINE_SECONDS = 8.0
# 拼接/混音/字幕: 23.5s 片 ~30s
ASSEMBLE_SECONDS = 30.0


def render_route(cfg, shot, *, has_cast_refs=False, has_dialogue=False, comfy_ready=True):
    """只由同一套路由规则决定是否使用本地算力。运行密钥仅传给调用方，不进入预算缓存。"""
    engine = str(cfg.get("video_i2v_engine") or "comfy_h3").strip().lower()
    if not shot.get("engine_override") and engine == "comfy_h3":
        return "comfy_h3", {}
    from filmkit.serve.engines import resolve_shot_video_engine
    settings = {
        "video_i2v_engine": engine,
        "video_api_base_url": str(cfg.get("video_api_base_url") or os.environ.get("VIDEO_API_BASE_URL") or "").strip(),
        "video_api_key": str(cfg.get("video_api_key") or os.environ.get("VIDEO_API_KEY")
                             or os.environ.get("ARK_API_KEY") or os.environ.get("VOLC_ARK_API_KEY") or "").strip(),
        "gemini_api_key": str(cfg.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip(),
    }
    chosen = resolve_shot_video_engine(
        shot, {"preset": str(cfg.get("preset_key") or "live_action_drama")}, settings,
        has_cast_refs=has_cast_refs, has_dialogue=has_dialogue, comfy_ready=comfy_ready,
    )
    settings["video_i2v_engine"] = chosen
    return chosen, settings


def needs_generation(cfg, wanted=None):
    """只检查本次要渲染的镜头。external 模式、纯云端、静态图、成品片段不要求本地生成模型。"""
    if str(cfg.get("engine") or "h3").strip().lower() == "external":
        return False
    for index, shot in enumerate(cfg.get("shots") or [], 1):
        if (wanted is not None and index not in wanted) or shot.get("clip") or shot.get("image"):
            continue
        route, _ = render_route(cfg, shot, has_cast_refs=bool(shot.get("cast")), has_dialogue=bool(shot.get("dialogue")))
        if route in ("comfy_h3", "comfy_wan22"):
            return True
    return False


def shot_needs_lips(shot):
    return bool(shot.get("dialogue") and shot.get("lip_sync", True) and not shot.get("no_face"))


def needs_lips(cfg, wanted=None):
    """演播台、调度器和 CLI 共用同一口型开关。"""
    return bool(cfg.get("lip_sync") or cfg.get("redrive_dubbed_lips")) and any(
        shot_needs_lips(shot) for i, shot in enumerate(cfg.get("shots") or [], 1) if wanted is None or i in wanted
    )


def generation_peak_gb(cfg, engine):
    if engine == "external":
        return 0.0
    if engine == "h3":
        return H3_BF16_PEAK_GB if "bf16" in str(cfg.get("diffusion") or "").lower() else H3_PEAK_GB
    if engine != "ltx25" or not cfg.get("width") or not cfg.get("height"):
        return LTX_PEAK_DEFAULT
    key = f"{cfg['width']}x{cfg['height']}"
    mp = int(cfg["width"]) * int(cfg["height"]) / 1e6
    interp = LTX_PEAK_BASE_GB + LTX_PEAK_SLOPE_GB_PER_MP * mp
    return LTX_PEAK_GB.get(key, min(LTX_PEAK_DEFAULT, max(LTX_PEAK_BASE_GB, interp)))


def queued_peak_gb(cfg):
    """队列的 ComfyUI 显存预算。纯本地剪辑返回 0，按阶段取峰值。"""
    peak = UPSCALE_PEAK_GB if cfg.get("upscale") else 0.0
    if needs_lips(cfg):
        peak = max(peak, LIPS_PEAK_GB)
    if needs_generation(cfg):
        peak = max(peak, generation_peak_gb(cfg, cfg.get("engine", "h3")))
    return peak


def _est_generate(cfg, engine):
    """生成阶段: 返回 (单镜秒, 峰值GB, 说明)。H3 按步数线性缩放(锚点 30 步)。"""
    if engine == "external":
        return 2.0, 0.0, "external/静态图 FFmpeg 处理"
    work = cfg["width"] * cfg["height"] * cfg["length"] / 1e6
    if engine == "ltx25":
        secs = work * LTX_SECONDS_PER_MEGAPIXEL_FRAME
        return secs, generation_peak_gb(cfg, engine), "ltx25 蒸馏"
    steps = cfg.get("steps", 24)
    secs = work * H3_SECONDS_PER_MEGAPIXEL_FRAME * (steps / 30.0)
    diff = str(cfg.get("diffusion") or "").lower()
    peak = generation_peak_gb(cfg, engine)
    return secs, peak, f"h3 {'bf16 ' if 'bf16' in diff else ''}{steps} 步"


def estimate(cfg, do_upscale, do_lips, n_tts_lines, total_vram=None):
    """返回 (总秒, 峰值GB, 明细行列表)。明细已含日志前缀。"""
    engine = cfg.get("engine", "h3")
    n = len(cfg["shots"])
    lines = []
    per_shot_gen, gen_peak, gen_note = _est_generate(cfg, engine)

    total = n * per_shot_gen
    peaks = [(gen_peak, f"生成({gen_note})")]
    lines.append(f"  生成 ×{n} 镜: 每镜 ~{_fmt(per_shot_gen)} [{gen_note}]")

    if do_lips:
        n_lips = sum(1 for s in cfg["shots"] if s.get("dialogue"))
        total += n_lips * LIPS_SECONDS
        peaks.append((LIPS_PEAK_GB, "口型"))
        lines.append(f"  口型 ×{n_lips} 镜: 每镜 ~{_fmt(LIPS_SECONDS)} [InfiniteTalk V2V]")

    if do_upscale:
        total += n * UPSCALE_SECONDS
        peaks.append((UPSCALE_PEAK_GB, "超分"))
        lines.append(f"  超分 ×{n} 镜: 每镜 ~{_fmt(UPSCALE_SECONDS)} [SeedVR2 →{cfg.get('upscale_res', 1080)}p]")

    if n_tts_lines:
        total += TTS_LOAD_SECONDS + n_tts_lines * TTS_PER_LINE_SECONDS
        lines.append(f"  配音: 模型加载 {_fmt(TTS_LOAD_SECONDS)} + {n_tts_lines} 句 ×{_fmt(TTS_PER_LINE_SECONDS)}")

    total += ASSEMBLE_SECONDS
    lines.append(f"  拼接混音: ~{_fmt(ASSEMBLE_SECONDS)}")

    peak = max(p for p, _ in peaks)
    peak_what = [w for p, w in peaks if p == peak][0]
    lines.append(f"  合计 ETA ~{_fmt(total)}(4090 24G 实测系数),显存峰值 ~{peak:.1f}G @ {peak_what}")

    if total_vram and peak + 1.0 > total_vram:
        lines.append(f"  ! 危险: 峰值 {peak:.1f}G 超过本机 {total_vram:.0f}G 显存,"
                     f"大概率 OOM —— 降分辨率/帧数,或分阶段跑")
    return total, peak, lines


def _fmt(secs):
    if secs < 90:
        return f"{secs:.0f}s"
    if secs < 5400:
        return f"{secs / 60:.0f} 分钟"
    return f"{secs / 3600:.1f} 小时"


def report(cfg, do_upscale, do_lips, n_tts_lines, total_vram=None):
    """打印预估块,返回 (总秒, 峰值GB)。"""
    total, peak, lines = estimate(cfg, do_upscale, do_lips, n_tts_lines, total_vram)
    log(f"预估(跑之前心里有数):")
    for line in lines:
        log(line)
    return total, peak
