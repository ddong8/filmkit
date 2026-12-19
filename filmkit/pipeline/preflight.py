"""filmkit pipeline: preflight 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import video as vid
from ..comfy import ComfyClient, ComfyError
from .common import log, MIN_BYTES
from .shots import resolve_shot_asset
from .budget import needs_generation


def validate_external_shots(cfg, config_path, wanted=None):
    """检查分镜中的外部 clip / image 配置是否合法且文件存在。"""
    engine = cfg.get("engine", "h3")
    for idx, shot in enumerate(cfg["shots"], 1):
        if wanted is not None and idx not in wanted:
            continue
        has_clip, has_image = bool(shot.get("clip")), bool(shot.get("image"))
        if has_clip and has_image:
            raise SystemExit(f"shot{idx:02d} 不能同时写 clip 和 image。")
        if engine == "external" and not (has_clip or has_image):
            raise SystemExit(f"engine: external 时,shot{idx:02d} 必须指定 clip 或 image。")
        for key in ("clip", "image"):
            if shot.get(key):
                p = resolve_shot_asset(shot[key], config_path)
                if not p.is_file():
                    raise SystemExit(f"shot{idx:02d} 的 {key} 找不到文件: {p}")

def banner(client):
    stats = client.system_stats() or {}
    system = stats.get("system", {})
    log(f"ComfyUI {system.get('comfyui_version', '?')} @ {client.host} "
        f"({system.get('os', '?')}, torch {system.get('pytorch_version', '?')})")
    total_vram = free_vram = 0
    for device in stats.get("devices", []):
        total_gb = device.get("vram_total", 0) / 1024 ** 3
        free_gb = device.get("vram_free", 0) / 1024 ** 3
        if total_gb > total_vram:
            total_vram, free_vram = total_gb, free_gb
        log(f"  {device.get('name', '?')} — 显存 {total_gb:.1f}G(空闲 {free_gb:.1f}G)")
    return total_vram, free_vram


def _check_ffmpeg_subtitles(cfg, ffmpeg):
    need_subs = any(s.get("subtitle") or s.get("dialogue") for s in cfg["shots"])
    if need_subs and not vid.has_subtitles_filter(ffmpeg):
        raise vid.FFmpegError(
            f"当前 ffmpeg ({ffmpeg}) 未编入 libass(缺少 subtitles 滤镜),无法烧录中文字幕。\n"
            f"  解决: {vid.FFMPEG_HINTS.get(__import__('platform').system(), '安装完整版 ffmpeg')} "
            f"(macOS 装完后无需改 PATH,会自动优先用 /opt/homebrew/opt/ffmpeg-full/bin/ffmpeg)"
        )


def preflight_external(cfg, config_path, wanted=None):
    """纯外部素材/静态图模式的预检(无需连接 ComfyUI)。"""
    validate_external_shots(cfg, config_path, wanted)
    ffmpeg = vid.find_ffmpeg(cfg.get("ffmpeg"))
    ffprobe = vid.find_ffprobe(ffmpeg)
    _check_ffmpeg_subtitles(cfg, ffmpeg)
    log(f"  模式: 外部素材或云端生成，FFmpeg 合成 ({cfg['width']}x{cfg['height']} @ {cfg['fps']}fps)")
    log(f"  ffmpeg: {ffmpeg}" + ("" if ffprobe else "  (没有 ffprobe,用 ffmpeg 探流,不影响)"))
    return {}, ffmpeg, ffprobe


def preflight(client, cfg, do_upscale, do_lips, config_path=None, wanted=None):
    """节点、权重、ffmpeg 一次性查清楚,别跑到第三镜才发现缺东西。"""
    if config_path:
        validate_external_shots(cfg, config_path, wanted)
    engine = cfg.get("engine", "h3")
    if engine not in ("external", *graphs.ENGINE_NODES):
        raise SystemExit(f"engine 只能是 {' / '.join(('external', *graphs.ENGINE_NODES))},配置里写的是 {engine!r}。")
    has_comfy_gen = needs_generation(cfg, wanted)
    needed = (list(graphs.ENGINE_NODES[engine]) if (engine in graphs.ENGINE_NODES and has_comfy_gen) else [])
    if do_upscale:
        needed += list(graphs.FLASHVSR_NODES if graphs.is_flashvsr_upscale(cfg) else graphs.UPSCALE_NODES)
    if do_lips:
        needed += list(graphs.INFINITETALK_NODES)
    if cfg.get("reference_images") and has_comfy_gen:
        if engine != "h3":
            raise SystemExit("reference_images 目前只支持 engine: h3(LTX-2.5 的参考图路线不同)。")
        needed += list(graphs.REFERENCE_NODES)
    if any(s.get("voice_ref") for s in cfg.get("shots") or []) and has_comfy_gen and engine == "h3":
        needed += list(graphs.AUDIO_REF_NODES)
    missing = [n for n in dict.fromkeys(needed) if not client.has_node(n)]
    if missing:
        if do_upscale and graphs.is_flashvsr_upscale(cfg) and any(n in graphs.FLASHVSR_NODES for n in missing):
            hint = "FlashVSR 节点需安装 custom_nodes/ComfyUI-FlashVSR (1038lab/ComfyUI-FlashVSR) 并重启 ComfyUI。"
        elif do_lips and any(n in graphs.INFINITETALK_NODES for n in missing):
            hint = "口型节点需 ComfyUI-WanVideoWrapper 插件(scripts/ 下有部署脚本),装完重启 ComfyUI。"
        else:
            hint = "升级 ComfyUI 即可。"
        raise SystemExit(
            "ComfyUI 缺这些节点:" + ", ".join(missing)
            + "\n  H3 / LTX-2.5 / SeedVR2 都是 ComfyUI 内置的(H3 需 >=0.30,SeedVR2 和 LTX-2.5 需 >=0.33),"
            + hint)

    # 云端生片、本地只处理口型或超分时，不能额外要求安装 H3 / LTX 生成权重。
    resolve_cfg = cfg if has_comfy_gen else dict(cfg, engine="external")
    models, notes = graphs.resolve_all(client, resolve_cfg, with_upscale=do_upscale)
    for note in notes:
        log("  ! " + note)
    if not has_comfy_gen or engine == "external":
        log(f"  生成: 外部素材或云端引擎 ({cfg['width']}x{cfg['height']})")
    elif engine == "ltx25":
        log(f"  权重: {models['ltx_diffusion']} + {models['ltx_encoder']}")
        log(f"  latent 上采样: {models['ltx_upsampler']}")
        w, h = graphs.snap_dim(cfg["width"], engine), graphs.snap_dim(cfg["height"], engine)
        if (w, h) != (int(cfg["width"]), int(cfg["height"])):
            log(f"  ! LTX-2.5 的宽高要能被 64 整除(VAE 压缩 32 且第一段跑半分辨率),"
                f"已从 {cfg['width']}x{cfg['height']} 调到 {w}x{h}")
    else:
        log(f"  权重: {models['diffusion']} + {models['encoder']}")
    if do_upscale:
        if graphs.is_flashvsr_upscale(cfg):
            log(f"  超分: FlashVSR v1.1 ({models['upscale']})")
        else:
            log(f"  超分: {models['upscale']} + {models['upscale_vae']}")
    if do_lips:
        _check_lips_models(client)
    ffmpeg = vid.find_ffmpeg(cfg.get("ffmpeg"))
    ffprobe = vid.find_ffprobe(ffmpeg)
    _check_ffmpeg_subtitles(cfg, ffmpeg)
    log(f"  ffmpeg: {ffmpeg}" + ("" if ffprobe else "  (没有 ffprobe,用 ffmpeg 探流,不影响)"))
    return models, ffmpeg, ffprobe


def _check_lips_models(client):
    """口型权重是写死的文件名(Kijai fp8_scaled_KJ),逐个对 ComfyUI 已装的查一遍。"""
    loader_for = {
        "base": ("WanVideoModelLoader", "model"),
        "talk": ("MultiTalkModelLoader", "model"),
        "vae": ("WanVideoVAELoader", "model_name"),
        "clip": ("CLIPVisionLoader", "clip_name"),
        "wav2vec": ("Wav2VecModelLoader", "model"),
        "t5": ("WanVideoTextEncodeCached", "model_name"),
        "lora": ("WanVideoLoraSelect", "lora"),
    }
    missing = []
    for key, fname in graphs.INFINITETALK_MODELS.items():
        node, field = loader_for[key]
        if fname not in client.combo_options(node, field):
            missing.append(f"{fname}(口型 {key})")
    if missing:
        raise SystemExit(
            "口型权重缺失:\n  " + "\n  ".join(missing)
            + "\n  跑 scripts/download_infinitetalk_ms.py 从 modelScope 下载(约 32GB)。")
    log(f"  口型: InfiniteTalk V2V(Wan2.1-14B fp8,7 权重齐,lightx2v 4 步蒸馏)")


