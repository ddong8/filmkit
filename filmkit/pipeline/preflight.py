"""filmkit pipeline: preflight 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import video as vid
from ..comfy import ComfyClient, ComfyError
from .common import log, MIN_BYTES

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


def preflight(client, cfg, do_upscale, do_lips):
    """节点、权重、ffmpeg 一次性查清楚,别跑到第三镜才发现缺东西。"""
    engine = cfg.get("engine", "h3")
    if engine not in graphs.ENGINE_NODES:
        raise SystemExit(f"engine 只能是 {' / '.join(graphs.ENGINE_NODES)},配置里写的是 {engine!r}。")
    needed = list(graphs.ENGINE_NODES[engine]) + (list(graphs.UPSCALE_NODES) if do_upscale else [])
    if do_lips:
        needed += list(graphs.INFINITETALK_NODES)
    if cfg.get("reference_images"):
        if engine != "h3":
            raise SystemExit("reference_images 目前只支持 engine: h3(LTX-2.5 的参考图路线不同)。")
        needed += list(graphs.REFERENCE_NODES)
    missing = [n for n in dict.fromkeys(needed) if not client.has_node(n)]
    if missing:
        hint = "升级 ComfyUI 即可。" if not (do_lips and any(n in graphs.INFINITETALK_NODES for n in missing)) \
            else "口型节点需 ComfyUI-WanVideoWrapper 插件(scripts/ 下有部署脚本),装完重启 ComfyUI。"
        raise SystemExit(
            "ComfyUI 缺这些节点:" + ", ".join(missing)
            + "\n  H3 / LTX-2.5 / SeedVR2 都是 ComfyUI 内置的(H3 需 >=0.30,SeedVR2 和 LTX-2.5 需 >=0.33),"
            + hint)

    models, notes = graphs.resolve_all(client, cfg, with_upscale=do_upscale)
    for note in notes:
        log("  ! " + note)
    if engine == "ltx25":
        log(f"  权重: {models['ltx_diffusion']} + {models['ltx_encoder']}")
        log(f"  latent 上采样: {models['ltx_upsampler']}")
        w, h = graphs.snap_dim(cfg["width"], engine), graphs.snap_dim(cfg["height"], engine)
        if (w, h) != (int(cfg["width"]), int(cfg["height"])):
            log(f"  ! LTX-2.5 的宽高要能被 64 整除(VAE 压缩 32 且第一段跑半分辨率),"
                f"已从 {cfg['width']}x{cfg['height']} 调到 {w}x{h}")
    else:
        log(f"  权重: {models['diffusion']} + {models['encoder']}")
    if do_upscale:
        log(f"  超分: {models['upscale']} + {models['upscale_vae']}")
    if do_lips:
        _check_lips_models(client)
    ffmpeg = vid.find_ffmpeg(cfg.get("ffmpeg"))
    ffprobe = vid.find_ffprobe(ffmpeg)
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


