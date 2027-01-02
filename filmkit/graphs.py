"""ComfyUI API 图的构造 + 权重名自动解析。

这里不写死任何权重文件名:向 /object_info 问服务端**实际装了**哪些文件,
再把配置里的友好名(pruned_int8 / nvfp4 / 7b_int8 ...)匹配上去。
所以同一份配置在不同机器上都能跑,缺哪个就退到同族的另一个并打印提示。
"""
import re

# 生成/超分各需要哪些节点(预检时逐个查)
H3_NODES = ["UNETLoader", "CLIPLoader", "VAELoader", "MiniMaxH3ImageToVideo", "RandomNoise",
            "KSamplerSelect", "BasicScheduler", "BasicGuider", "SamplerCustomAdvanced",
            "VAEDecode", "VAEDecodeAudio", "CreateVideo", "SaveVideo"]
UPSCALE_NODES = ["LoadVideo", "GetVideoComponents", "ResizeImageMaskNode", "SeedVR2Preprocess",
                 "VAEEncodeTiled", "SeedVR2TemporalChunk", "SeedVR2Conditioning", "KSampler",
                 "SeedVR2TemporalMerge", "VAEDecodeTiled", "SeedVR2PostProcessing",
                 "CreateVideo", "SaveVideo"]

LTX25_NODES = ["UNETLoader", "CLIPLoader", "VAELoader", "LatentUpscaleModelLoader",
               "CLIPTextEncode", "LTXVConditioning", "EmptyLTXVLatentVideo",
               "LTXVEmptyLatentAudio", "LTXVConcatAVLatent", "LTXVSeparateAVLatent",
               "LTXVLatentUpsampler", "LTXVDualCFGGuider", "KSamplerSelect", "RandomNoise",
               "ManualSigmas", "SamplerCustomAdvanced", "VAEDecodeTiled", "LTXVContextWindows",
               "LTXVAudioVAEDecode", "CreateVideo", "SaveVideo"]

# 角色参考图模式(ref2va)额外需要的节点。LoadImage 各引擎都会用到。
REFERENCE_NODES = ["MiniMaxH3ReferenceToVideo", "LoadImage"]
AUDIO_REF_NODES = ["MiniMaxH3ReferenceToVideo", "LoadAudio", "MiniMaxH3AddGuide"]
FLASHVSR_NODES = ["LoadVideo", "GetVideoComponents", "AILab_FlashVSR_Advanced",
                  "ResizeImageMaskNode", "CreateVideo", "SaveVideo"]

# 阿里开源 Wan 2.2 / 2.1 原生节点（ComfyUI 官方原生支持，支持 5B 单模与 14B 高低噪双模 + LoraLoaderModelOnly 角色权重）
WAN22_NODES = ["UNETLoader", "CLIPLoader", "VAELoader", "CLIPTextEncode",
               "WanImageToVideo", "KSampler", "VAEDecode", "CreateVideo", "SaveVideo"]
WAN_VACE_INPAINT_NODES = ["LoadVideo", "GetVideoComponents", "LoadImage", "ImageToMask",
                          "UNETLoader", "CLIPLoader", "VAELoader", "CLIPTextEncode",
                          "WanVaceToVideo", "KSampler", "VAEDecode",
                          "ImageCompositeMasked", "CreateVideo", "SaveVideo"]
LIVEPORTRAIT_NODES = ["LoadImage", "LoadVideo", "GetVideoComponents",
                      "DownloadAndLoadLivePortraitModels", "LivePortraitLoadCropper",
                      "LivePortraitCropper", "LivePortraitProcess", "CreateVideo", "SaveVideo"]

WAN_NEGATIVE = (
    "blurry, overexposed, static, distorted face, extra fingers, fused fingers, deformed hands, "
    "plastic oily skin, subtitles, watermark, text, logo, jpeg artifacts, flickering"
)

# LTX-2.5 是蒸馏模型:两段采样共 11 步(8 + 3),sigma 表照搬官方模板,别自己编。
# 第一段在目标分辨率的一半上跑,LTXVLatentUpsampler 做 x2 latent 上采样后再精修。
LTX_SIGMAS_COARSE = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
LTX_SIGMAS_REFINE = "0.85, 0.7250, 0.4219, 0.0"
LTX_NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly"

# 每个引擎要哪些节点
ENGINE_NODES = {"h3": H3_NODES, "ltx25": LTX25_NODES, "wan22": WAN22_NODES}

# 友好名 -> 文件名里的特征串
ALIASES = {
    "diffusion": {"pruned_bf16": "fl2va_pruned_bf16", "bf16": "fl2va_bf16",
                  "pruned_int8": "fl2va_pruned_int8", "int8": "fl2va_int8",
                  "ref2va": "ref2va_pruned_bf16", "ref2va_bf16": "ref2va_pruned_bf16",
                  "ref2va_full_bf16": "ref2va_bf16", "ref2va_int8": "ref2va_pruned_int8"},
    "ref2va_diffusion": {"ref2va": "ref2va_pruned_bf16", "ref2va_bf16": "ref2va_pruned_bf16",
                         "ref2va_full_bf16": "ref2va_bf16", "ref2va_int8": "ref2va_pruned_int8",
                         "hybrid": "hybrid_fl2va_ref2va", "hybrid_bf16": "hybrid_fl2va_ref2va"},
    "encoder": {"int8": "minimax_h3_int8", "bf16": "minimax_h3_bf16", "nvfp4": "minimax_h3_nvfp4"},
    "video_vae": {"sol_vae": "minimax_h3_sol_vae_fp16", "video_vae": "minimax_h3_video_vae_fp16"},
    "upscale": {"7b_int8": "seedvr2_7b_int8", "3b_int8": "seedvr2_3b_int8",
                "7b_sharp": "seedvr2_7b_sharp_int8", "7b_fp8": "seedvr2_7b_fp8",
                "3b_fp8": "seedvr2_3b_fp8", "7b_fp16": "seedvr2_7b_fp16",
                "7b_sharp_fp16": "seedvr2_7b_sharp_fp16", "7b_sharp_fp8": "seedvr2_7b_sharp_fp8",
                "3b_fp16": "seedvr2_3b_fp16"},
    "ltx_diffusion": {"22b_int8": "22b-distilled", "distilled": "22b-distilled"},
    "ltx_encoder": {"gemma4_12b": "gemma4-12b-with-proj"},
    "wan_diffusion": {"5b_fp16": "wan2.2_ti2v_5b", "14b_fp8": "wan2.2_i2v", "wan21_14b": "wan2.1_i2v"},
    "wan_high_noise": {"14b_high_fp8": "high_noise_14b", "14b_high": "high_noise"},
    "wan_low_noise": {"14b_low_fp8": "low_noise_14b", "14b_low": "low_noise"},
    "wan_encoder": {"umt5_fp8": "umt5_xxl_fp8", "umt5_bf16": "umt5_xxl"},
    "wan_vae": {"wan22_vae": "wan2.2_vae", "wan21_vae": "wan_2.1_vae"},
    "wan_vace": {"vace_14b": "vace_14b", "vace_1.3b": "vace_1.3b"},
}

# 找不到指定的就在同族里退一个,按这个顺序挑（高精 BF16 / INT8 文本编码优先，24G 机自动平滑回退 INT8/NVFP4）
FAMILIES = {
    "diffusion": (r"minimax_h3.*fl2va", ["pruned_bf16", "fl2va_bf16", "pruned_int8", "int8", "fp8", ""]),
    "ref2va_diffusion": (r"minimax_h3.*(?:ref2va|hybrid_fl2va_ref2va)", ["ref2va_pruned_bf16", "ref2va_bf16", "hybrid_fl2va_ref2va", "pruned_int8", "int8", "fp8", ""]),
    "encoder": (r"minimax_h3", ["int8", "bf16", "nvfp4", ""]),
    "video_vae": (r"minimax_h3_(?:video|sol)_vae", ["video_vae_fp16", "sol_vae_fp16", ""]),
    "audio_vae": (r"minimax_h3_audio_vae", [""]),
    "upscale": (r"seedvr2", ["7b_fp16", "7b_int8", "7b_fp8", "3b_fp16", "3b_int8", "3b_fp8", ""]),
    "upscale_vae": (r"ema_vae", [""]),
    # LTX-2.5。注意编码器要挑 with-proj 那个 12b,gemma4_e2b 是模板里做提示词扩写用的,不是主编码器。
    "ltx_diffusion": (r"ltx.*2[._-]?5.*transformer", ["22b-distilled", "int8", ""]),
    "ltx_encoder": (r"gemma4.*with[_-]proj.*ltx", ["int8", ""]),
    "ltx_video_vae": (r"ltx.*video[_-]vae", [""]),
    "ltx_audio_vae": (r"ltx.*audio[_-]vae", [""]),
    "ltx_upsampler": (r"ltx.*upscaler", [""]),
    # 阿里开源 Wan 2.2 / 2.1（单模 5B TI2V 或 14B 高低噪双模 + VACE 局部重绘模型）
    "wan_diffusion": (r"wan2[._-]?[12].*(?:ti2v|i2v|t2v)", ["wan2.2_ti2v_5b", "wan2.2_i2v_high", "fp16", "fp8", ""]),
    "wan_high_noise": (r"wan2[._-]?2.*high[_-]?noise", ["14b", "fp8", "bf16", ""]),
    "wan_low_noise": (r"wan2[._-]?2.*low[_-]?noise", ["14b", "fp8", "bf16", ""]),
    "wan_encoder": (r"umt5[_-]?xxl", ["fp8_e4m3fn_scaled", "bf16", "fp8", ""]),
    "wan_vae": (r"wan[_-]?2[._-]?[12][_-]?vae", ["wan2.2_vae", "wan_2.1_vae", "bf16", ""]),
    "wan_vace": (r"wan.*vace", ["14b", "fp8", "bf16", "1.3b", ""]),
}

WHERE = {  # 每类权重该放到 ComfyUI 的哪个模型目录(报错时提示用)
    "diffusion": "models/diffusion_models", "ref2va_diffusion": "models/diffusion_models",
    "encoder": "models/text_encoders",
    "video_vae": "models/vae", "audio_vae": "models/vae",
    "upscale": "models/diffusion_models", "upscale_vae": "models/vae",
    "ltx_diffusion": "models/diffusion_models", "ltx_encoder": "models/text_encoders",
    "ltx_video_vae": "models/vae", "ltx_audio_vae": "models/vae",
    "ltx_upsampler": "models/latent_upscale_models",
    "wan_diffusion": "models/diffusion_models",
    "wan_high_noise": "models/diffusion_models",
    "wan_low_noise": "models/diffusion_models",
    "wan_encoder": "models/text_encoders",
    "wan_vae": "models/vae",
    "wan_vace": "models/diffusion_models",
}


def is_flashvsr_upscale(cfg) -> bool:
    """判断配置是否选用 FlashVSR 一步流式扩散超分后端（而非 SeedVR2）。"""
    eng = str((cfg or {}).get("upscale_engine") or "").strip().lower()
    mod = str((cfg or {}).get("upscale_model") or "").strip().lower()
    return eng == "flashvsr" or mod.startswith("flashvsr")


# LightX2V Minimax-H3 Turbo Fusion 8 步加速官方推荐参数（草稿快速抽卡阶段使用）
H3_TURBO_PRESET = {
    "steps": 8,
    "sampler": "euler",
    "scheduler": "simple",
    "shift_video": 12.0,
    "shift_audio": 3.0,
    "lora_strength": 1.0,
}

# v5.14.0：G4 Blackwell 双场景（单人对白 + 双人高动作抢电话推镜）同镜盲测实证：
# LightX2V FL2VA Turbo 8 步 v1.2 + Scheduled SolAttention 单镜 ~114s（单集 ~22min），锁脸 +0.0185、时序 0.9947、中文音画零损。
H3_FL2VA_TURBO8_PRESET = {
    "steps": 8,
    "sampler": "euler",
    "scheduler": "simple",
    "shift_video": 12.0,
    "shift_audio": 3.0,
    "lora_strength": 1.0,
    "dense_percent": 0.25,
}

# LBH-123-AI Minimax-H3 3D/2D Latent Upscaler 二段低噪精修时间表
# v5.12.1：补充 0.22 极低重绘时间表供低显存/无 SeedVR2 环境锁脸锁口型调用；默认高精超分仍走双进程 SeedVR2 7B FP16
H3_LATENT_REFINE_SIGMAS = "0.55, 0.32, 0.14, 0.0000"
H3_LATENT_REFINE_SIGMAS_LOW_DENOISE = "0.22, 0.13, 0.05, 0.0000"
# 未挂载 Turbo 蒸馏 LoRA 时的安全多步低噪精修时间表（杜绝非蒸馏底座强跑 3 步 Euler 欠去噪糊脸）
H3_LATENT_REFINE_SIGMAS_FULL = "0.55, 0.47, 0.39, 0.31, 0.23, 0.15, 0.08, 0.03, 0.0000"

# v5.12.1 实测验证的 H3 写实去油 + 动作连续性修复默认一采组合（G4 同镜同种 A/B 实测锁脸 +0.0756、盯镜 0%、零额外耗时）
H3_REALISM_DEFAULT_LORAS: tuple[tuple[str, str, float, str], ...] = (
    ("h3-realism-people-t2v-i2v-r2v.safetensors", "h3-realism-people", 0.45, "r34l1sm"),
    ("Motion_Repair_V2.safetensors", "motion_repair_v2", 0.40, ""),
)
H3_NON_REALISTIC_PRESETS: frozenset[str] = frozenset({
    "anime", "2d_anime", "cel_shaded", "ink_wash", "cyberpunk_anime", "cartoon", "comic", "manga", "pixar_3d",
})


def resolve_h3_spectrum(client) -> bool:
    """探测服务端是否已安装 ComfyUI-Spectrum-MiniMax-H3 无损特征预测加速节点（20步全精度提速 30%~45%）。"""
    try:
        return bool(client is not None and client.has_node("SpectrumApplyMiniMaxH3"))
    except Exception:
        return False


def resolve_sol_attn(client) -> bool:
    """探测服务端是否已安装 ComfyUI-sol-attn（NVIDIA Sol-Attn 稀疏注意力 Triton 加速，提速 1.14x~1.44x）。"""
    try:
        return bool(client is not None and client.has_node("SolAttentionPatch"))
    except Exception:
        return False


def resolve_h3_sched_sol_attn(client) -> bool:
    """探测服务端是否已安装 Saganaki22/ComfyUI-sol-attn 的 H3 专用分步调度稀疏注意力节点（SM120 int8_qk + exact_kv）。"""
    try:
        return bool(client is not None and client.has_node("MiniMaxH3ScheduledSolAttentionPatch"))
    except Exception:
        return False


def resolve_h3_liteca(client) -> bool:
    """探测服务端是否已安装 WASasquatch/liteca-comfyui 低秩分流特征缓存节点（G4 实测叠加提速至 159s 且锐度/锁脸反超基线）。"""
    try:
        return bool(client is not None and client.has_node("LiteCaFeatureCache"))
    except Exception:
        return False


def resolve_h3_audio_refine(client) -> bool:
    """探测服务端是否已安装 Adudeguyman/ComfyUI-H3-AudioRefine（冻结视频潜变量单独精修音频流）。"""
    try:
        return bool(client is not None and client.has_node("H3AudioRefineSampler"))
    except Exception:
        return False


# v5.13.0 G4 Blackwell (sm_120) 同镜同种 6 臂 A/B 实测最优无损加速默认参数（159.7s, ArcFace 0.8114 > 0.7967, 锐度 66.57 > 66.02）
H3_SCHED_SOL_ATTN_DEFAULTS: dict[str, object] = {
    "enabled": True,
    "tau_start": 1.3,
    "tau_end": 0.8,
    "curve": "linear",
    "min_tokens": 4096,
    "strict": False,
    "dense_percent": 0.2,
    "thresh_type": "diag",
    "int8_qk": True,
    "int8_pv": False,
    "sink_conditioning": "exact_kv",
    "dense_blocks": "0-1,-1",
}

H3_LITECA_DEFAULTS: dict[str, object] = {
    "settings": "balanced",
    "start_percent": 0.15,
    "end_percent": 0.75,
    "gate_rank": 3,
    "warmup_steps": 4,
    "refresh_interval": 3,
    "max_order": 1,
    "forecast": "taylor",
    "correction": "ttc",
    "cache_device": "gpu",
    "rank_scope": "per_stream",
    "basis_scope": "per_stream",
    "stream_ranks": "video:3, audio:1",
}


def resolve_sol_vae(client):
    """探测服务端是否已安装官方蒸馏高速解码器 minimax_h3_sol_vae_fp16（2K 解码从 ~14s 压缩至 <1s，45dB PSNR）。"""
    try:
        vaes = client.combo_options("VAELoader", "vae_name")
        for v in vaes:
            if "sol_vae_fp16" in v.lower():
                return v
        for v in vaes:
            if "minimax_h3_sol_vae" in v.lower():
                return v
        return None
    except Exception:
        return None


def resolve_h3_tara(client) -> bool:
    """探测服务端是否已安装 TARA-H3（TARAH3TemporalAlignment 时序 RoPE 对齐动作迁移节点）。"""
    try:
        return bool(client is not None and client.has_node("TARAH3TemporalAlignment"))
    except Exception:
        return False


def resolve_ref2va_model(client, wanted="ref2va"):
    """探测服务端是否已安装 MiniMax-H3 ref2va（或 hybrid）权重（未装返回 None，不抛异常）。"""
    try:
        unets = client.combo_options("UNETLoader", "unet_name")
        picked, _ = resolve_model("ref2va_diffusion", wanted, unets)
        return picked
    except ModelMissing:
        return None


H3_PURE_NATIVE_CFG: dict[str, object] = {
    "width": 768,
    "height": 1344,
    "fps": 24,
    "steps": 24,
    "sampler": "res_multistep",
    "scheduler": "simple",
    "shift_video": 12.0,
    "shift_audio": 3.0,
    "ref_image_size": "max",
    "h3_pure_native": True,
}


def is_h3_lora_compatible(lora_name: str, diffusion_name: str) -> bool:
    """校验 H3 LoRA 与当前扩散主干（ref2va vs fl2va）的架构兼容性，硬拦截跨模型权重错配（如 FL2V Turbo 挂到 Ref2VA 触发 34 处 adaln_proj shape invalid）。"""
    ln = str(lora_name or "").strip().lower()
    dn = str(diffusion_name or "").strip().lower()
    if not ln or not dn:
        return True
    is_ref_model = "ref2v" in dn or "ref2va" in dn
    is_fl_model = "fl2v" in dn or "fl2va" in dn
    if is_ref_model and ("fl2v" in ln or "fl2va" in ln) and ("r2v" not in ln and "ref2v" not in ln):
        return False
    if is_fl_model and ("ref2v" in ln or "ref2va" in ln) and ("fl2v" not in ln and "i2v" not in ln):
        return False
    return True


def filter_compatible_h3_loras(lora_entries: list[tuple[str, float]], diffusion_name: str) -> list[tuple[str, float]]:
    """过滤掉与当前 H3 扩散主干不兼容的 LoRA 并打印明确告警，杜绝静默降质与结构崩坏。"""
    kept: list[tuple[str, float]] = []
    for lname, lstr in lora_entries:
        if is_h3_lora_compatible(lname, diffusion_name):
            kept.append((lname, lstr))
        else:
            print(
                f"[filmkit.graphs] 已硬拦截跨模型不兼容 LoRA '{lname}'（当前主干为 '{diffusion_name}'，防止 adaln_proj 形状错配破坏画面）",
                flush=True,
            )
    return kept


def resolve_lora_model(client, wanted="turbo_fusion", *, diffusion_name: str = ""):
    """探测服务端是否已安装指定 LoRA（默认匹配 LightX2V Turbo Fusion 8 步加速插件，未装返回 None）；若传 diffusion_name 则严格过滤跨模型不兼容 LoRA。"""
    try:
        if not client.has_node("LoraLoaderModelOnly"):
            return None
        loras = client.combo_options("LoraLoaderModelOnly", "lora_name")
        if not loras:
            return None
        if diffusion_name:
            loras = [o for o in loras if is_h3_lora_compatible(str(o), diffusion_name)]
            if not loras:
                return None
        needle = str(wanted or "turbo_fusion").strip().lower()
        if wanted in loras:
            return wanted
        for tok in (needle, "turbo_fusion", "turbo"):
            if not tok:
                continue
            hits = [o for o in loras if tok in o.lower()]
            if hits:
                # 优先 pruned / comfyui 兼容版本
                hits.sort(key=lambda x: (0 if "pruned" in x.lower() else 1, x))
                return hits[0]
        return None
    except Exception:
        return None


def is_realistic_h3_preset(preset: str = "") -> bool:
    """判断剧集画风是否为真人写实类（二次元/水墨/卡通画风严禁误挂写实人像去油 LoRA）。"""
    p = str(preset or "").strip().lower()
    if not p:
        return True
    if p in H3_NON_REALISTIC_PRESETS:
        return False
    return not any(tok in p for tok in ("anime", "manga", "comic", "cartoon", "cel_shaded", "ink_wash", "2d_"))


def resolve_h3_realism_loras(
    client,
    *,
    enabled: bool = True,
    preset: str = "",
) -> tuple[list[dict[str, object]], list[str]]:
    """探测远端 ComfyUI 是否已安装实测验证的写实去油 + Motion_Repair_V2 双 LoRA（未装静默回落，不报错）。"""
    import os

    if not enabled or not is_realistic_h3_preset(preset):
        return [], []
    env_flag = str(os.environ.get("FILMKIT_H3_REALISM_LORAS", "1") or "1").strip().lower()
    if env_flag in ("0", "false", "off", "none", "no"):
        return [], []
    try:
        if not (hasattr(client, "has_node") and client.has_node("LoraLoaderModelOnly")):
            return [], []
        avail = client.combo_options("LoraLoaderModelOnly", "lora_name") or []
        if not avail:
            return [], []
    except Exception:
        return [], []

    resolved: list[dict[str, object]] = []
    triggers: list[str] = []
    avail_list = [str(x) for x in avail if str(x or "").strip()]
    for exact_name, token, default_strength, trigger in H3_REALISM_DEFAULT_LORAS:
        picked = None
        if exact_name in avail_list:
            picked = exact_name
        else:
            hits = [o for o in avail_list if token in o.lower()]
            if hits:
                hits.sort()
                picked = hits[0]
        if picked:
            resolved.append({"name": picked, "strength": float(default_strength)})
            if trigger and trigger not in triggers:
                triggers.append(trigger)
    return resolved, triggers


def apply_h3_realism_loras(
    cfg: dict,
    prompt_text: str,
    *,
    loras: list[dict[str, object]] | None,
    triggers: list[str] | None = None,
) -> tuple[dict, str]:
    """将探测到的写实去油/动作修复 LoRA 去重并入 cfg['loras']，并仅在触发词缺失时前置注入。"""
    if not loras:
        return dict(cfg), str(prompt_text)
    out_cfg = dict(cfg)
    existing = list(out_cfg.get("loras") or [])
    seen: set[str] = set()
    for item in existing:
        if isinstance(item, str) and item.strip():
            seen.add(item.strip().lower())
        elif isinstance(item, dict) and str(item.get("name") or "").strip():
            seen.add(str(item["name"]).strip().lower())
        elif isinstance(item, (tuple, list)) and item and str(item[0] or "").strip():
            seen.add(str(item[0]).strip().lower())
    if out_cfg.get("lora"):
        seen.add(str(out_cfg["lora"]).strip().lower())
    merged = list(existing)
    added_any = False
    for entry in loras:
        lname = str(entry.get("name") or "").strip()
        if not lname or lname.lower() in seen:
            continue
        merged.append({"name": lname, "strength": float(entry.get("strength", 0.45))})
        seen.add(lname.lower())
        added_any = True
    if merged:
        out_cfg["loras"] = merged
    out_prompt = str(prompt_text)
    if added_any and triggers:
        missing = [tg for tg in triggers if tg and tg.lower() not in out_prompt.lower()]
        if missing:
            out_prompt = ", ".join(missing) + ", " + out_prompt
    return out_cfg, out_prompt


def resolve_h3_fl2va_turbo8_lora(client, *, enabled: bool = True) -> str | None:
    """探测远端 ComfyUI 是否已安装 LightX2V FL2VA 8 步 Turbo LoRA（仅匹配 fl2v + 8step，严格排除 4step/ref2v）。"""
    import os

    if not enabled:
        return None
    env_flag = str(os.environ.get("FILMKIT_H3_FL2VA_TURBO8", "1") or "1").strip().lower()
    if env_flag in ("0", "false", "off", "none", "no"):
        return None
    full_flag = str(os.environ.get("FILMKIT_H3_FULL_STEPS", "0") or "0").strip().lower()
    if full_flag in ("1", "true", "on", "yes"):
        return None
    try:
        if not (hasattr(client, "has_node") and client.has_node("LoraLoaderModelOnly")):
            return None
        loras = client.combo_options("LoraLoaderModelOnly", "lora_name") or []
        if not loras:
            return None
        hits = [
            str(o) for o in loras
            if "fl2v" in str(o).lower() and "turbo" in str(o).lower() and "8step" in str(o).lower()
        ]
        if not hits:
            return None

        def _rank(name: str) -> tuple[int, int, int, str]:
            lo = name.lower()
            ver = 0 if "v1.2" in lo else (1 if "v1.1" in lo else (2 if "v1.0" in lo else 3))
            comfy = 0 if "comfyui" in lo else 1
            prec = 0 if "bf16" in lo else 1
            return (ver, comfy, prec, name)

        hits.sort(key=_rank)
        return hits[0]
    except Exception:
        return None


def apply_h3_fl2va_turbo8(cfg: dict, lora_name: str | None) -> dict:
    """将 FL2VA 8 步 Turbo v1.2 加速安全合入 cfg（保留已有写实/动作 LoRA，关闭 LiteCa/Spectrum，并将 Scheduled SolAttention 稠密首段设为 >=0.25）。"""
    out = dict(cfg)
    lname = str(lora_name or "").strip()
    if not lname:
        return out
    existing = list(out.get("loras") or [])
    seen: set[str] = set()
    for item in existing:
        if isinstance(item, str) and item.strip():
            seen.add(item.strip().lower())
        elif isinstance(item, dict) and str(item.get("name") or "").strip():
            seen.add(str(item["name"]).strip().lower())
        elif isinstance(item, (tuple, list)) and item and str(item[0] or "").strip():
            seen.add(str(item[0]).strip().lower())
    if out.get("lora"):
        seen.add(str(out["lora"]).strip().lower())
    if lname.lower() not in seen:
        existing.append({"name": lname, "strength": float(H3_FL2VA_TURBO8_PRESET["lora_strength"])})
    out["loras"] = existing
    out["steps"] = int(H3_FL2VA_TURBO8_PRESET["steps"])
    out["sampler"] = str(H3_FL2VA_TURBO8_PRESET["sampler"])
    out["scheduler"] = str(H3_FL2VA_TURBO8_PRESET["scheduler"])
    out["h3_liteca"] = False
    out["h3_spectrum"] = False
    if out.get("h3_sched_sol_attn"):
        ss = dict(H3_SCHED_SOL_ATTN_DEFAULTS)
        if isinstance(out["h3_sched_sol_attn"], dict):
            ss.update(out["h3_sched_sol_attn"])
        ss["dense_percent"] = max(float(ss.get("dense_percent", 0.2)), float(H3_FL2VA_TURBO8_PRESET["dense_percent"]))
        out["h3_sched_sol_attn"] = ss
    return out


def resolve_h3_latent_upscaler(client, wanted=""):
    """探测服务端是否已安装 MiniMax-H3 原生潜在空间超分权重（优先官方 3d_v1 / 3d_conv_v1 BF16，未装返回 None）。"""
    try:
        if not (client.has_node("LatentUpscaleModelLoader") and client.has_node("MiniMaxH3LatentUpscaleWithModel")):
            return None
        opts = client.combo_options("LatentUpscaleModelLoader", "model_name")
        if not opts:
            return None
        if wanted and wanted in opts:
            return wanted
        hits = [o for o in opts if "minimax_h3" in o.lower() and "upscal" in o.lower()]
        if not hits:
            return None
        hits.sort(key=lambda x: (
            0 if "3d_v1" in x.lower() else (1 if "3d" in x.lower() else 2),
            0 if "bf16" in x.lower() else 1,
            x,
        ))
        return hits[0]
    except Exception:
        return None


def resolve_h3_fun_controlnet(client, wanted=""):
    """探测服务端是否已安装 MiniMax-H3 Fun ControlNet Union 权重（未装返回 None）。"""
    try:
        if not (client.has_node("ModelPatchLoader") and client.has_node("MiniMaxH3FunControlNetApply")):
            return None
        opts = client.combo_options("ModelPatchLoader", "name")
        if not opts:
            return None
        if wanted and wanted in opts:
            return wanted
        hits = [o for o in opts if "minimax" in o.lower() and "control" in o.lower()]
        if not hits:
            return None
        hits.sort(key=lambda x: (0 if "2.0" in x else 1, x))
        return hits[0]
    except Exception:
        return None


class ModelMissing(RuntimeError):
    pass


def resolve_model(kind, wanted, options):
    """把配置里写的名字解析成服务端真实存在的文件名。返回 (文件名, 提示或 None)。"""
    if not options:
        raise ModelMissing(f"ComfyUI 的 {WHERE.get(kind, '模型目录')} 里一个可用权重都没有(需要 {kind})。")
    if wanted:
        if wanted in options:
            return wanted, None
        needle = ALIASES.get(kind, {}).get(wanted, wanted).lower()
        hits = [o for o in options if needle in o.lower()]
        if len(hits) == 1:
            return hits[0], None
        if hits:
            return sorted(hits)[0], f"{kind}: '{wanted}' 匹配到多个,用了 {sorted(hits)[0]}"
    pattern, preference = FAMILIES[kind]
    family = [o for o in options if re.search(pattern, o, re.I)]
    if not family:
        raise ModelMissing(
            f"缺 {kind} 权重(配置里写的是 {wanted!r})。ComfyUI 的 {WHERE.get(kind)} 里现有:\n"
            + "\n".join("    " + o for o in options[:20])
            + "\n  用 scripts/download_models.py 下,或在配置里改成上面已有的名字。")
    for token in preference:
        hits = [o for o in family if token.lower() in o.lower()]
        if hits:
            picked = sorted(hits)[0]
            note = None if not wanted else f"{kind}: 没有 '{wanted}',自动改用 {picked}"
            return picked, note
    return sorted(family)[0], f"{kind}: 没有 '{wanted}',自动改用 {sorted(family)[0]}"


def resolve_wan22_models(client, cfg=None):
    """探测服务端已安装的 Wan 2.2 / Wan 2.1 权重（优先 14B 高低噪双模，其次 5B TI2V 单模）。"""
    cfg = cfg or {}
    unets = client.combo_options("UNETLoader", "unet_name")
    clips = client.combo_options("CLIPLoader", "clip_name")
    vaes = client.combo_options("VAELoader", "vae_name")
    out, notes = {}, []
    enc, n1 = resolve_model("wan_encoder", cfg.get("wan_encoder"), clips)
    vae, n2 = resolve_model("wan_vae", cfg.get("wan_vae"), vaes)
    out["wan_encoder"], out["wan_vae"] = enc, vae
    for n in (n1, n2):
        if n:
            notes.append(n)
    # 尝试 14B 高/低噪双模
    dual_ok = False
    try:
        hi, nh = resolve_model("wan_high_noise", cfg.get("wan_high_noise"), unets)
        lo, nl = resolve_model("wan_low_noise", cfg.get("wan_low_noise"), unets)
        out["wan_high_noise"], out["wan_low_noise"] = hi, lo
        out["wan_mode"] = "dual_14b"
        for n in (nh, nl):
            if n:
                notes.append(n)
        dual_ok = True
    except ModelMissing:
        dual_ok = False
    if not dual_ok:
        diff, nd = resolve_model("wan_diffusion", cfg.get("wan_diffusion"), unets)
        out["wan_diffusion"] = diff
        out["wan_mode"] = "single_5b" if "5b" in diff.lower() else "single"
        if nd:
            notes.append(nd)
    # 可选 VACE 重绘模型
    try:
        vace, _ = resolve_model("wan_vace", cfg.get("wan_vace"), unets)
        out["wan_vace"] = vace
    except ModelMissing:
        pass
    return out, notes


def resolve_all(client, cfg, with_upscale=True):
    """解析这次出片需要的全部权重名。返回 (models dict, 提示列表)。"""
    unets = client.combo_options("UNETLoader", "unet_name")
    clips = client.combo_options("CLIPLoader", "clip_name")
    vaes = client.combo_options("VAELoader", "vae_name")
    models, notes = {}, []
    if cfg.get("engine", "h3") == "external":
        wanted = []
    elif cfg.get("engine", "h3") == "wan22":
        w_models, w_notes = resolve_wan22_models(client, cfg)
        models.update(w_models)
        notes.extend(w_notes)
        wanted = []
    elif cfg.get("engine", "h3") == "ltx25":
        # LTX 用自己的一组配置键,免得和 H3 的 diffusion/encoder 默认值串味。
        # 全都可以不写:留空就按文件名族自动挑。
        wanted = [("ltx_diffusion", cfg.get("ltx_diffusion"), unets),
                  ("ltx_encoder", cfg.get("ltx_encoder"), clips),
                  ("ltx_video_vae", cfg.get("ltx_video_vae"), vaes),
                  ("ltx_audio_vae", cfg.get("ltx_audio_vae"), vaes),
                  ("ltx_upsampler", cfg.get("ltx_upsampler"),
                   client.combo_options("LatentUpscaleModelLoader", "model_name"))]
    else:
        diff_wanted = cfg.get("diffusion")
        diff_kind = "ref2va_diffusion" if (
            cfg.get("use_ref2va") or str(diff_wanted or "").strip().lower().startswith("ref2va")
        ) else "diffusion"
        wanted = [(diff_kind, diff_wanted, unets),
                  ("encoder", cfg.get("encoder"), clips),
                  ("video_vae", cfg.get("video_vae"), vaes),
                  ("audio_vae", cfg.get("audio_vae"), vaes)]
    if with_upscale and not is_flashvsr_upscale(cfg):
        wanted += [("upscale", cfg.get("upscale_model"), unets),
                   ("upscale_vae", cfg.get("upscale_vae"), vaes)]
    for kind, value, options in wanted:
        out_key = "diffusion" if kind == "ref2va_diffusion" else kind
        models[out_key], note = resolve_model(kind, value, options)
        if note:
            notes.append(note)
    if with_upscale and is_flashvsr_upscale(cfg):
        models["upscale"] = str(cfg.get("upscale_model") or "flashvsr_tiny")
    return models, notes


def snap_len(frames, engine="h3"):
    """把帧数对齐到引擎的有效网格,就近取整。

    H3 要 17k+5(90 / 124 / 158 ...);LTX-2.5 的时序压缩是 8,要 8k+1(97 / 121 / 129 ...);
    Wan 2.2 / 2.1 的时序压缩是 4,要 4k+1(49 / 65 / 81 ...);
    external(外部片段/静态图)不限制帧数网格。
    """
    if engine == "external":
        return max(1, int(frames))
    if engine == "ltx25":
        return max(9, 1 + round((frames - 1) / 8) * 8)
    if engine == "wan22":
        return max(5, 1 + round((frames - 1) / 4) * 4)
    k = round((frames - 5) / 17)
    return max(5, 5 + k * 17)


def snap_dim(value, engine="h3"):
    """LTX-2.5 需 64 整除，Wan 2.2 需 16 整除，H3 不受此限。"""
    if engine == "ltx25":
        return max(64, int(round(value / 64)) * 64)
    if engine == "wan22":
        return max(128, int(round(value / 16)) * 16)
    return int(value)


def _chain_loras(graph: dict, model_out: list, loras: list | None, id_prefix: str = "lora") -> list:
    """将任意数量的角色专属/风格 LoRA 通过官方 LoraLoaderModelOnly 串联注入扩散模型。"""
    cur = model_out
    for idx, item in enumerate(loras or [], 1):
        if isinstance(item, str):
            name, strength = item.strip(), 0.85
        elif isinstance(item, dict):
            name = str(item.get("name") or item.get("lora_name") or item.get("path") or "").strip()
            strength = float(item.get("strength", item.get("strength_model", 0.85)) or 0.85)
        elif isinstance(item, (tuple, list)) and len(item) >= 1:
            name = str(item[0] or "").strip()
            strength = float(item[1]) if len(item) >= 2 and item[1] is not None else 0.85
        else:
            continue
        if not name:
            continue
        nid = f"{id_prefix}_{idx}"
        graph[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": cur,
                "lora_name": name,
                "strength_model": max(-2.0, min(2.0, strength)),
            },
        }
        cur = [nid, 0]
    return cur


def _save_video(video, prefix, crf=None):
    inputs = {"video": video, "filename_prefix": prefix, "format": "auto", "codec": "h264"}
    if crf is not None:
        # DynamicCombo 的嵌套输入在 API 里是点号扁平键
        inputs["codec.encoding"] = "re-encode"
        inputs["codec.encoding.crf"] = float(crf)
    return {"class_type": "SaveVideo", "inputs": inputs}


def require_h3_context_windows(client, length, context_windows=None):
    """整场超出单窗口时提前检查节点，不能悄悄截短已校准的台词。"""
    if context_windows or int(length) > 362:
        if not client.has_node("MiniMaxH3ContextWindows"):
            raise RuntimeError(
                f"本镜需要 {int(length)} 帧，当前算力缺少 MiniMaxH3ContextWindows，"
                "请切换支持长场的算力，或在完整句之间拆镜。"
            )


def _h3_context_model(graph, cfg, model_out, length):
    """首帧图生视频和多参考拍摄采用同一套上下文窗口。"""
    cw = cfg.get("context_windows")
    if not cw and int(length) <= 362:
        return model_out
    options = cw if isinstance(cw, dict) else {}
    graph["16w"] = {"class_type": "MiniMaxH3ContextWindows", "inputs": {
        "model": model_out,
        "context_length": int(options.get("context_length", 243)),
        "context_overlap": int(options.get("context_overlap", 39)),
        "fuse_method": str(options.get("fuse_method", "pyramid")),
        "freenoise": bool(options.get("freenoise", True)),
        "split_conds_to_windows": bool(options.get("split_conds_to_windows", False)),
        "sequential_steps": int(options.get("sequential_steps", 0)),
        "carry_frames": int(options.get("carry_frames", 5)),
    }}
    return ["16w", 0]


def h3_graph(cfg, models, prompt_text, seed, length, filename_prefix, first_frame=None, *, last_frame=None, loras=None, save_video_latent=False):
    """文生视频/原生首尾帧生视频(带原生立体声):H3 fl2va 扩散 + 视频/音频双 VAE 解码 -> SaveVideo。

    first_frame:上一镜尾帧或本镜首帧(已上传 ComfyUI input 的文件名)，接入 MiniMaxH3ImageToVideo.first_frame。
    last_frame: 可选尾帧锚点，接入 MiniMaxH3ImageToVideo.last_frame，实现首尾双帧强锁防镜头后段漂移。
    """
    model_out = ["1", 0]
    graph = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["diffusion"], "weight_dtype": cfg.get("weight_dtype", "default")}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": models["encoder"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["audio_vae"]}},
        "5": {"class_type": "MiniMaxH3ImageToVideo",
              "inputs": {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt_text,
                         "width": cfg["width"], "height": cfg["height"], "length": length}},
        "6": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "7": {"class_type": "KSamplerSelect",
              "inputs": {"sampler_name": cfg.get("sampler", "res_multistep")}},
    }
    if first_frame:
        graph["50"] = {"class_type": "LoadImage", "inputs": {"image": first_frame}}
        graph["5"]["inputs"]["first_frame"] = ["50", 0]
    if last_frame:
        graph["51"] = {"class_type": "LoadImage", "inputs": {"image": last_frame}}
        graph["5"]["inputs"]["last_frame"] = ["51", 0]
    pure_native = bool(cfg.get("h3_pure_native"))
    raw_loras = loras or cfg.get("loras")
    if raw_loras and not pure_native:
        parsed_fl: list[tuple[str, float]] = []
        for item in list(raw_loras):
            if isinstance(item, str) and item.strip():
                parsed_fl.append((item.strip(), 1.0))
            elif isinstance(item, dict) and str(item.get("name") or "").strip():
                parsed_fl.append((str(item["name"]).strip(), float(item.get("strength", 1.0))))
            elif isinstance(item, (tuple, list)) and len(item) >= 1 and str(item[0] or "").strip():
                parsed_fl.append((str(item[0]).strip(), float(item[1]) if len(item) >= 2 and item[1] is not None else 1.0))
        compat_fl = filter_compatible_h3_loras(parsed_fl, str(models.get("diffusion") or ""))
        if compat_fl:
            model_out = _chain_loras(graph, model_out, compat_fl, id_prefix="h3_lora")
    cn_cfg = cfg.get("h3_controlnet") if isinstance(cfg.get("h3_controlnet"), dict) else None
    if cn_cfg and cn_cfg.get("model_patch") and cn_cfg.get("control_video"):
        # 可选接入 ComfyUI 0.50+ 原生 MiniMaxH3FunControlNetApply（Pose/Depth/Canny 动作迁移控制流）
        graph["52p"] = {
            "class_type": "ModelPatchLoader",
            "inputs": {"name": str(cn_cfg["model_patch"])},
        }
        graph["52v"] = {
            "class_type": "LoadVideo",
            "inputs": {"file": str(cn_cfg["control_video"])},
        }
        graph["52c"] = {
            "class_type": "GetVideoComponents",
            "inputs": {"video": ["52v", 0]},
        }
        graph["52cn"] = {
            "class_type": "MiniMaxH3FunControlNetApply",
            "inputs": {
                "model": model_out,
                "model_patch": ["52p", 0],
                "vae": ["3", 0],
                "control_video": ["52c", 0],
                "strength": float(cn_cfg.get("strength", 0.75)),
                "start_percent": float(cn_cfg.get("start_percent", 0.0)),
                "end_percent": float(cn_cfg.get("end_percent", 0.85)),
            },
        }
        model_out = ["52cn", 0]
    if not pure_native and cfg.get("h3_sched_sol_attn"):
        # v5.13.0：H3 专用分步调度 Sol-Attn（tau 1.3->0.8, int8_qk, exact_kv 保护参考脸/口型；与普通 SolAttentionPatch/SafeSage 互斥）
        ss_cfg = dict(H3_SCHED_SOL_ATTN_DEFAULTS)
        if isinstance(cfg.get("h3_sched_sol_attn"), dict):
            ss_cfg.update(cfg["h3_sched_sol_attn"])
        graph["15ssol"] = {
            "class_type": "MiniMaxH3ScheduledSolAttentionPatch",
            "inputs": {"model": model_out, **ss_cfg},
        }
        model_out = ["15ssol", 0]
    elif not pure_native and cfg.get("h3_sol_attn"):
        # NVIDIA Sol-Attn Triton 稀疏注意力加速（与 SafeSageAttention 互斥防冲突，与 h3_reference_graph 完全对齐）
        sol_cfg = cfg["h3_sol_attn"] if isinstance(cfg.get("h3_sol_attn"), dict) else {}
        graph["15sol"] = {
            "class_type": "SolAttentionPatch",
            "inputs": {
                "model": model_out,
                "enabled": True,
                "tau": float(sol_cfg.get("tau", 1.0)),
                "min_tokens": int(sol_cfg.get("min_tokens", 4096)),
                "strict": bool(sol_cfg.get("strict", False)),
                "thresh_type": str(sol_cfg.get("thresh_type", "diag")),
                "int8_qk": bool(sol_cfg.get("int8_qk", False)),
                "int8_pv": bool(sol_cfg.get("int8_pv", False)),
            },
        }
        model_out = ["15sol", 0]
    elif not pure_native and cfg.get("h3_safe_sage_attention"):
        graph["15b"] = {
            "class_type": "LiaowuMiniMaxH3SafeSageAttentionPatch",
            "inputs": {"model": model_out},
        }
        model_out = ["15b", 0]
    if not pure_native and cfg.get("h3_teacache"):
        graph["15c"] = {
            "class_type": "TeaCache",
            "inputs": {
                "model": model_out,
                "model_type": str(cfg.get("h3_teacache_model_type") or "minimax_h3"),
                "rel_l1_thresh": float(cfg.get("h3_teacache_thresh", 0.10)),
                "start_percent": float(cfg.get("h3_teacache_start", 0.15)),
                "end_percent": float(cfg.get("h3_teacache_end", 0.90)),
                "cache_device": "cuda",
            },
        }
        model_out = ["15c", 0]
    model_out = _h3_context_model(graph, cfg, model_out, length)
    if cfg.get("shift_video") or cfg.get("shift_audio"):
        graph["15"] = {"class_type": "MiniMaxH3SigmaShift",
                       "inputs": {"model": model_out,
                                  "shift_video": float(cfg.get("shift_video", 12.0)),
                                  "shift_audio": float(cfg.get("shift_audio", 3.0))}}
        model_out = ["15", 0]
    eff_steps = int(cfg.get("steps", 24))
    if not pure_native and cfg.get("h3_liteca") and eff_steps >= 13:
        # v5.13.0：WASasquatch/liteca-comfyui 分流低秩特征缓存（与 Spectrum 互斥；G4 实测锐度反超基线且音画零损）
        lc_cfg = dict(H3_LITECA_DEFAULTS)
        if isinstance(cfg.get("h3_liteca"), dict):
            lc_cfg.update(cfg["h3_liteca"])
        graph["15lc"] = {
            "class_type": "LiteCaFeatureCache",
            "inputs": {"model": model_out, **lc_cfg},
        }
        model_out = ["15lc", 0]
    elif not pure_native and cfg.get("h3_spectrum") and eff_steps >= 13:
        sp = cfg["h3_spectrum"] if isinstance(cfg.get("h3_spectrum"), dict) else {}
        graph["15s"] = {
            "class_type": "SpectrumApplyMiniMaxH3",
            "inputs": {
                "model": model_out,
                "enabled": True,
                "blend_weight": float(sp.get("blend_weight", 0.50)),
                "degree": int(sp.get("degree", 1)),
                "ridge_lambda": float(sp.get("ridge_lambda", 0.10)),
                "window_size": float(sp.get("window_size", 2.0)),
                "flex_window": float(sp.get("flex_window", 0.75)),
                "warmup_steps": int(sp.get("warmup_steps", 2)),
                "tail_actual_steps": int(sp.get("tail_actual_steps", 2)),
                "max_history": int(sp.get("max_history", 8)),
                "debug": bool(sp.get("debug", False)),
                "history_storage": str(sp.get("history_storage", "system_ram")),
                "bootstrap_first_forecast": bool(sp.get("bootstrap_first_forecast", True)),
                "offline_smoothing_replay": bool(sp.get("offline_smoothing_replay", True)),
                "audio_blend_weight": float(sp.get("audio_blend_weight", 0.0)),
            },
        }
        model_out = ["15s", 0]
    graph.update({
        "8": {"class_type": "BasicScheduler",
              "inputs": {"model": model_out, "scheduler": cfg.get("scheduler", "simple"),
                         "steps": cfg["steps"], "denoise": 1.0}},
        "9": {"class_type": "BasicGuider", "inputs": {"model": model_out, "conditioning": ["5", 0]}},
        "10": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["6", 0], "guider": ["9", 0], "sampler": ["7", 0],
                          "sigmas": ["8", 0], "latent_image": ["5", 1]}},
        "11": {"class_type": "VAEDecode", "inputs": {"samples": ["10", 0], "vae": ["3", 0]}},
        "12": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["10", 0], "vae": ["4", 0]}},
        "13": {"class_type": "CreateVideo",
               "inputs": {"images": ["11", 0], "fps": float(cfg["fps"]), "audio": ["12", 0], "bit_depth": 8}},
        "14": _save_video(["13", 0], filename_prefix, cfg.get("gen_crf")),
    })
    if save_video_latent:
        graph["10s"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["10", 0]}}
        graph["19"] = {"class_type": "SaveLatent", "inputs": {"samples": ["10s", 0], "filename_prefix": f"latents/{filename_prefix}"}}
    return graph


def _build_h3_hybrid_merge_inputs(overlay_blocks: tuple[int, int] = (45, 49)) -> dict:
    """构造 ModelMergeMiniMaxH3 组件占比：model1=fl2va(1.0) 主干+输出头，仅指定末段块切为 model2=ref2va(0.0)。"""
    lo, hi = int(overlay_blocks[0]), int(overlay_blocks[1])
    inputs = {
        "model1": ["1", 0],
        "model2": ["1b", 0],
        "video_patch_proj.": 1.0,
        "audio_patch_proj.": 1.0,
        "condition_proj.": 1.0,
        "time_embedder.": 1.0,
        "token_refiner.blocks.0.": 1.0,
        "token_refiner.blocks.1.": 1.0,
        "token_refiner.final_norm.": 1.0,
        "final_layer.norm.": 1.0,
        "final_layer.adaln_proj.": 1.0,
        "final_layer.video_out.": 1.0,
        "final_layer.audio_out.": 1.0,
    }
    for i in range(50):
        inputs[f"blocks.{i}."] = 0.0 if (lo <= i <= hi) else 1.0
    return inputs


def h3_reference_graph(
    cfg,
    models,
    prompt_text,
    seed,
    length,
    ref_image_names,
    filename_prefix,
    *,
    ref_audio_names=None,
    first_frame=None,
    last_frame=None,
    ref_video_names=None,
    ref_video_audio_names=None,
    guide_video_name=None,
    guide_frame_idx=0,
    guide_with_audio=True,
    control_video_name=None,
    control_model_patch=None,
    control_strength=0.85,
    control_start=0.0,
    control_end=0.85,
    inpaint_source_video=None,
    inpaint_mask_video=None,
    save_video_latent=False,
    init_video_name=None,
    init_latent_name=None,
    refine_denoise=1.0,
):
    """ref2va 全模态参考图/声纹/动作视频/5帧尾段续拍/FunControlNet/滑窗/多LoRA 完整图。

    对应 ComfyUI 官方 nodes_minimax_h3.py：
    - ref_images.ref_image_N: 角色定妆图与大脸特写参考（最多 9 张，<Picture 1..N>）
    - ref_audios.ref_audio_N: 角色纯净声纹参考（最多 3 段，<Audio 1..N>）
    - ref_videos / ref_video_audios: 参考动作/运镜视频及可选音轨节奏（最多 3 段，<Video 1..N>）
    - guide_video_name: 通过 MiniMaxH3AddGuide 锚定上一场最后 5/22 帧真实动态视频+原声，实现同场景跨场丝滑续拍
    - control_video_name / inpaint_source_video + inpaint_mask_video: MiniMaxH3FunControlNetApply 骨架/深度/局部视频重绘
    - cfg["loras"] / cfg["lora"]: 支持角色/风格 LoRA 与 Turbo 8 步加速 LoRA 多层叠加
    - cfg["context_windows"] 或 length > 362: 自动挂载 MiniMaxH3ContextWindows 突破 15 秒上限
    """
    graph = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["diffusion"], "weight_dtype": cfg.get("weight_dtype", "default")}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": models["encoder"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["audio_vae"]}},
    }
    model_out = ["1", 0]
    hybrid_cfg = cfg.get("hybrid_merge")
    if isinstance(hybrid_cfg, dict) and hybrid_cfg.get("base") and hybrid_cfg.get("overlay"):
        # 零额外磁盘的动态块级混合：fl2va 主干+输出头，仅指定末段块（如 45~49）走 ref2va
        graph["1"]["inputs"]["unet_name"] = hybrid_cfg["base"]
        graph["1b"] = {"class_type": "UNETLoader",
                       "inputs": {"unet_name": hybrid_cfg["overlay"], "weight_dtype": cfg.get("weight_dtype", "default")}}
        ov = tuple(hybrid_cfg.get("overlay_blocks") or (45, 49))
        graph["1m"] = {"class_type": "ModelMergeMiniMaxH3", "inputs": _build_h3_hybrid_merge_inputs((int(ov[0]), int(ov[1])))}
        model_out = ["1m", 0]

    ref_imgs = list(ref_image_names or [])
    ref_auds = list(ref_audio_names or [])
    ref_inputs = {}
    for i, name in enumerate(ref_imgs[:9]):
        nid = str(20 + i)
        graph[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        ref_inputs[f"ref_images.ref_image_{i}"] = [nid, 0]
    for j, aname in enumerate(ref_auds[:3]):
        nid = str(30 + j)
        graph[nid] = {"class_type": "LoadAudio", "inputs": {"audio": aname}}
        ref_inputs[f"ref_audios.ref_audio_{j}"] = [nid, 0]
    # 参考视频（2~15 秒、24fps）：驱动动作、表情与运镜（提示词用 <Video k> 引用），可选同时挂载参考视频原声节奏
    ref_vid_auds = list(ref_video_audio_names or [])
    for v, vname in enumerate(list(ref_video_names or [])[:3]):
        lid, cid = str(50 + 2 * v), str(51 + 2 * v)
        graph[lid] = {"class_type": "LoadVideo", "inputs": {"file": vname}}
        graph[cid] = {"class_type": "GetVideoComponents", "inputs": {"video": [lid, 0]}}
        ref_inputs[f"ref_videos.ref_video_{v}"] = [cid, 0]
        if v < len(ref_vid_auds) and ref_vid_auds[v]:
            ref_inputs[f"ref_video_audios.ref_video_audio_{v}"] = [cid, 1]

    cond_inputs = {
        "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": prompt_text, "width": cfg["width"], "height": cfg["height"], "length": length,
        "ref_image_size": cfg.get("ref_image_size", "max"),
    }
    cond_inputs.update(ref_inputs)
    graph["5"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": cond_inputs}

    cond_out = ["5", 0]
    if guide_video_name:
        # 5 帧或 22 帧（17k+5）上一场真实尾段动态视频+原声引导：同场景跨场丝滑续拍
        graph["44"] = {"class_type": "LoadVideo", "inputs": {"file": guide_video_name}}
        graph["45"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["44", 0]}}
        ag_inputs = {
            "positive": cond_out,
            "vae": ["3", 0],
            "latent": ["5", 1],
            "image": ["45", 0],
            "frame_idx": int(guide_frame_idx),
        }
        if guide_with_audio:
            ag_inputs["audio_vae"] = ["4", 0]
            ag_inputs["audio"] = ["45", 1]
        graph["46"] = {"class_type": "MiniMaxH3AddGuide", "inputs": ag_inputs}
        cond_out = ["46", 0]
    if first_frame:
        graph["40"] = {"class_type": "LoadImage", "inputs": {"image": first_frame}}
        graph["41"] = {
            "class_type": "MiniMaxH3AddGuide",
            "inputs": {
                "positive": cond_out,
                "vae": ["3", 0],
                "latent": ["5", 1],
                "image": ["40", 0],
                "frame_idx": 0,
            },
        }
        cond_out = ["41", 0]
    if last_frame:
        graph["42"] = {"class_type": "LoadImage", "inputs": {"image": last_frame}}
        graph["43"] = {
            "class_type": "MiniMaxH3AddGuide",
            "inputs": {
                "positive": cond_out,
                "vae": ["3", 0],
                "latent": ["5", 1],
                "image": ["42", 0],
                "frame_idx": -1,
            },
        }
        cond_out = ["43", 0]

    pure_native = bool(cfg.get("h3_pure_native"))
    # 多 LoRA 串联（纯净原生模式跳过一切 LoRA；非原生模式先过主干架构兼容性硬检查，杜绝 FL2V Turbo 污染 Ref2VA）
    lora_entries = []
    if not pure_native:
        for item in list(cfg.get("loras") or []):
            if isinstance(item, str) and item.strip():
                lora_entries.append((item.strip(), 1.0))
            elif isinstance(item, dict) and str(item.get("name") or "").strip():
                lora_entries.append((str(item["name"]).strip(), float(item.get("strength", 1.0))))
            elif isinstance(item, (tuple, list)) and len(item) >= 1 and str(item[0] or "").strip():
                lora_entries.append((str(item[0]).strip(), float(item[1]) if len(item) >= 2 and item[1] is not None else 1.0))
        if cfg.get("lora"):
            single_name = str(cfg["lora"]).strip()
            if single_name and all(n != single_name for n, _ in lora_entries):
                lora_entries.append((single_name, float(cfg.get("lora_strength", 1.0))))
        active_diff = "" if (isinstance(hybrid_cfg, dict) and hybrid_cfg.get("base") and hybrid_cfg.get("overlay")) else str(graph["1"]["inputs"].get("unet_name") or models.get("diffusion") or "")
        lora_entries = filter_compatible_h3_loras(lora_entries, active_diff)
    for li, (lname, lstr) in enumerate(lora_entries):
        nid = "15l" if (li == 0 and len(lora_entries) == 1) else f"15l_{li}"
        graph[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": model_out, "lora_name": lname, "strength_model": float(lstr)},
        }
        model_out = [nid, 0]

    # MiniMax-H3 Fun ControlNet Union：支持骨架/深度/线稿逐帧动作驱动与局部视频重绘（Inpaint）
    if control_model_patch and (control_video_name or (inpaint_source_video and inpaint_mask_video)):
        graph["60"] = {"class_type": "ModelPatchLoader", "inputs": {"name": control_model_patch}}
        fc_inputs = {
            "model": model_out,
            "model_patch": ["60", 0],
            "vae": ["3", 0],
            "strength": float(control_strength),
            "start_percent": float(control_start),
            "end_percent": float(control_end),
        }
        if control_video_name:
            graph["61"] = {"class_type": "LoadVideo", "inputs": {"file": control_video_name}}
            graph["62"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["61", 0]}}
            fc_inputs["control_video"] = ["62", 0]
        if inpaint_source_video and inpaint_mask_video:
            graph["63"] = {"class_type": "LoadVideo", "inputs": {"file": inpaint_source_video}}
            graph["64"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["63", 0]}}
            graph["66"] = {"class_type": "LoadVideo", "inputs": {"file": inpaint_mask_video}}
            graph["67"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["66", 0]}}
            graph["68"] = {"class_type": "ImageToMask", "inputs": {"image": ["67", 0], "channel": "red"}}
            fc_inputs["source_video"] = ["64", 0]
            fc_inputs["mask"] = ["68", 0]
        graph["65"] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": fc_inputs}
        model_out = ["65", 0]

    if not pure_native and cfg.get("h3_sched_sol_attn"):
        # v5.13.0：H3 专用分步调度 Sol-Attn（G4 Blackwell SM120 实测 int8_qk + exact_kv 锁脸/口型/锐度全无损）
        ss_cfg = dict(H3_SCHED_SOL_ATTN_DEFAULTS)
        if isinstance(cfg.get("h3_sched_sol_attn"), dict):
            ss_cfg.update(cfg["h3_sched_sol_attn"])
        graph["16ssol"] = {
            "class_type": "MiniMaxH3ScheduledSolAttentionPatch",
            "inputs": {"model": model_out, **ss_cfg},
        }
        model_out = ["16ssol", 0]
    elif not pure_native and cfg.get("h3_sol_attn"):
        # NVIDIA Sol-Attn Triton 稀疏注意力加速（与 SafeSageAttention 互斥防冲突；G4 96G 实测 tau=1.0 提速 2.46x 且 DYN/GNM/口型/ASR/声纹全保真）
        sol_cfg = cfg["h3_sol_attn"] if isinstance(cfg.get("h3_sol_attn"), dict) else {}
        graph["16sol"] = {
            "class_type": "SolAttentionPatch",
            "inputs": {
                "model": model_out,
                "enabled": True,
                "tau": float(sol_cfg.get("tau", 1.0)),
                "min_tokens": int(sol_cfg.get("min_tokens", 4096)),
                "strict": bool(sol_cfg.get("strict", False)),
                "thresh_type": str(sol_cfg.get("thresh_type", "diag")),
                "int8_qk": bool(sol_cfg.get("int8_qk", False)),
                "int8_pv": bool(sol_cfg.get("int8_pv", False)),
            },
        }
        model_out = ["16sol", 0]
    elif not pure_native and cfg.get("h3_safe_sage_attention"):
        graph["16b"] = {
            "class_type": "LiaowuMiniMaxH3SafeSageAttentionPatch",
            "inputs": {"model": model_out},
        }
        model_out = ["16b", 0]
    if cfg.get("h3_tara") and ref_video_names:
        # TARA-H3 时序对齐参考注意力：把 <Video N> 参考视频的时序 RoPE 坐标精准对齐到输出视频时钟，防止动作迁移节奏漂移
        tc = cfg["h3_tara"] if isinstance(cfg.get("h3_tara"), dict) else {}
        graph["16t"] = {
            "class_type": "TARAH3TemporalAlignment",
            "inputs": {
                "model": model_out,
                "motion_video_index": int(tc.get("motion_video_index", 1)),
                "strength": float(tc.get("strength", 2.0)),
                "window_seconds": float(tc.get("window_seconds", 0.2)),
                "falloff_seconds": float(tc.get("falloff_seconds", 0.25)),
                "max_penalty": float(tc.get("max_penalty", 6.0)),
            },
        }
        model_out = ["16t", 0]
    if not pure_native and cfg.get("h3_teacache"):
        graph["16c"] = {
            "class_type": "TeaCache",
            "inputs": {
                "model": model_out,
                "model_type": str(cfg.get("h3_teacache_model_type") or "minimax_h3"),
                "rel_l1_thresh": float(cfg.get("h3_teacache_thresh", 0.10)),
                "start_percent": float(cfg.get("h3_teacache_start", 0.15)),
                "end_percent": float(cfg.get("h3_teacache_end", 0.90)),
                "cache_device": "cuda",
            },
        }
        model_out = ["16c", 0]
    model_out = _h3_context_model(graph, cfg, model_out, length)
    denoise_val = max(0.05, min(1.0, float(refine_denoise)))
    use_latent_refine = bool((init_latent_name or init_video_name) and denoise_val < 0.99)
    eff_steps = max(6, int(round(int(cfg["steps"]) * denoise_val))) if use_latent_refine else int(cfg["steps"])
    if cfg.get("shift_video") or cfg.get("shift_audio"):
        graph["16"] = {"class_type": "MiniMaxH3SigmaShift",
                       "inputs": {"model": model_out,
                                  "shift_video": float(cfg.get("shift_video", 12.0)),
                                  "shift_audio": float(cfg.get("shift_audio", 3.0))}}
        model_out = ["16", 0]
    if not pure_native and cfg.get("h3_liteca") and eff_steps >= 13:
        # v5.13.0：LiteCa per_stream 低秩特征缓存（与 Spectrum 互斥；G4 同镜同种 A/B 实测 159.7s、ArcFace 0.8114、锐度 66.57 全场最高）
        lc_cfg = dict(H3_LITECA_DEFAULTS)
        if isinstance(cfg.get("h3_liteca"), dict):
            lc_cfg.update(cfg["h3_liteca"])
        graph["16lc"] = {
            "class_type": "LiteCaFeatureCache",
            "inputs": {"model": model_out, **lc_cfg},
        }
        model_out = ["16lc", 0]
    elif not pure_native and cfg.get("h3_spectrum") and eff_steps >= 13:
        # ComfyUI-Spectrum-MiniMax-H3 无损切比雪夫特征预测（置于 MiniMaxH3SigmaShift 之后，且仅实际执行步数 >=13 时挂载，杜绝低噪短步精修与 8 步 Turbo 糊画质）
        sp = cfg["h3_spectrum"] if isinstance(cfg.get("h3_spectrum"), dict) else {}
        graph["16s"] = {
            "class_type": "SpectrumApplyMiniMaxH3",
            "inputs": {
                "model": model_out,
                "enabled": True,
                "blend_weight": float(sp.get("blend_weight", 0.50)),
                "degree": int(sp.get("degree", 1)),
                "ridge_lambda": float(sp.get("ridge_lambda", 0.10)),
                "window_size": float(sp.get("window_size", 2.0)),
                "flex_window": float(sp.get("flex_window", 0.75)),
                "warmup_steps": int(sp.get("warmup_steps", 2)),
                "tail_actual_steps": int(sp.get("tail_actual_steps", 2)),
                "max_history": int(sp.get("max_history", 8)),
                "debug": bool(sp.get("debug", False)),
                "history_storage": str(sp.get("history_storage", "system_ram")),
                "bootstrap_first_forecast": bool(sp.get("bootstrap_first_forecast", True)),
                "offline_smoothing_replay": bool(sp.get("offline_smoothing_replay", True)),
                "audio_blend_weight": float(sp.get("audio_blend_weight", 0.0)),
            },
        }
        model_out = ["16s", 0]
    latent_in = ["5", 1]
    audio_out = ["14", 0]
    if use_latent_refine:
        # 二阶段低噪精修：以胜出草稿的视频 Latent（或编码视频）+ 原声 Latent 作为起点，锁住草稿好构图/好表演/好口型，
        # 用 20 步全精度 Spectrum 只提升皮肤、光影与时序质感，并保留草稿已过审的纯净原声（0ms 口型零漂移）
        if init_video_name:
            graph["70"] = {"class_type": "LoadVideo", "inputs": {"file": init_video_name}}
            graph["71"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["70", 0]}}
            graph["73"] = {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["71", 1], "vae": ["4", 0]}}
            audio_out = ["71", 1]
        else:
            graph["73s"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["5", 1]}}
            graph["73"] = {"class_type": "PassThrough", "inputs": {"value": ["73s", 1]}}
        if init_latent_name:
            graph["72"] = {"class_type": "LoadLatent", "inputs": {"latent": init_latent_name}}
        else:
            graph["72"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["71", 0], "vae": ["3", 0]}}
        graph["74"] = {
            "class_type": "LTXVConcatAVLatent",
            "inputs": {
                "video_latent": ["72", 0],
                "audio_latent": ["73", 0] if init_video_name else ["73s", 1],
            },
        }
        if not init_video_name:
            graph.pop("73", None)
        latent_in = ["74", 0]
    graph.update({
        "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "8": {"class_type": "KSamplerSelect",
              "inputs": {"sampler_name": cfg.get("sampler", "res_multistep")}},
        "9": {"class_type": "BasicScheduler",
              "inputs": {"model": model_out, "scheduler": cfg.get("scheduler", "simple"),
                         "steps": eff_steps, "denoise": denoise_val}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": model_out, "conditioning": cond_out}},
        "12": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["7", 0], "guider": ["11", 0], "sampler": ["8", 0],
                          "sigmas": ["9", 0], "latent_image": latent_in}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}},
        "17": {"class_type": "CreateVideo",
               "inputs": {"images": ["13", 0], "fps": float(cfg["fps"]), "audio": audio_out, "bit_depth": 8}},
        "18": _save_video(["17", 0], filename_prefix, cfg.get("gen_crf")),
    })
    if audio_out == ["14", 0]:
        graph["14"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["12", 0], "vae": ["4", 0]}}
    if save_video_latent:
        # 从 MiniMax-H3 NestedTensor 音画潜变量里拆出纯 24 通道视频 Latent 落盘，供确认剧情后零编码损耗直超 1080P
        graph["12s"] = {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["12", 0]}}
        graph["19"] = {"class_type": "SaveLatent", "inputs": {"samples": ["12s", 0], "filename_prefix": f"latents/{filename_prefix}"}}
    return graph


def h3_latent_upscale_graph(
    cfg,
    models,
    prompt_text,
    seed,
    video_name,
    filename_prefix,
    *,
    length,
    target_w=1088,
    target_h=1920,
    ref_image_names=None,
    refine_sigmas=H3_LATENT_REFINE_SIGMAS,
    source_latent_name=None,
):
    """MiniMax-H3 原生潜在空间 1080P/2K 超分 + 低噪二段精修图（确认剧情后使用，原音轨零损透传）。

    流程：若传入 source_latent_name（成片同批次 SaveLatent 落盘的原始 24 通道视频 Latent），直接 LoadLatent 跳过有损 H.264 与二次 VAEEncode；
         否则回落 LoadVideo -> VAEEncode。音频经 VAEEncodeAudio 拼接 LTXVConcatAVLatent -> MiniMaxH3LatentUpscaleWithModel
         -> MiniMaxH3ReferenceToVideo(保留角色原照锁脸) + ManualSigmas(0.55 低噪精修锁口型) -> VAEDecode + 原视频无损音轨 -> SaveVideo。
    """
    tw = max(32, int(round(int(target_w) / 32.0)) * 32)
    th = max(32, int(round(int(target_h) / 32.0)) * 32)
    graph = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["diffusion"], "weight_dtype": cfg.get("weight_dtype", "default")}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": models["encoder"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["audio_vae"]}},
        "20": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "21": {"class_type": "GetVideoComponents", "inputs": {"video": ["20", 0]}},
        "22": {"class_type": "LatentUpscaleModelLoader", "inputs": {"model_name": models["h3_latent_upscaler"]}},
        "24": {"class_type": "VAEEncodeAudio", "inputs": {"audio": ["21", 1], "vae": ["4", 0]}},
        "25": {"class_type": "LTXVConcatAVLatent", "inputs": {"video_latent": ["23", 0], "audio_latent": ["24", 0]}},
        "26": {"class_type": "MiniMaxH3LatentUpscaleWithModel",
               "inputs": {"model": ["22", 0], "samples": ["25", 0], "width": tw, "height": th}},
    }
    if source_latent_name:
        graph["23"] = {"class_type": "LoadLatent", "inputs": {"latent": source_latent_name}}
    else:
        graph["23"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["21", 0], "vae": ["3", 0]}}
    cond_inputs = {
        "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": prompt_text, "width": tw, "height": th, "length": int(length),
        "ref_image_size": cfg.get("ref_image_size", "max"),
    }
    for i, name in enumerate(list(ref_image_names or [])[:9]):
        nid = str(30 + i)
        graph[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        cond_inputs[f"ref_images.ref_image_{i}"] = [nid, 0]
    graph["5"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": cond_inputs}

    model_out = ["1", 0]
    lora_entries = []
    for item in list(cfg.get("loras") or []):
        if isinstance(item, str) and item.strip():
            lora_entries.append((item.strip(), 1.0))
        elif isinstance(item, dict) and str(item.get("name") or "").strip():
            lora_entries.append((str(item["name"]).strip(), float(item.get("strength", 1.0))))
        elif isinstance(item, (tuple, list)) and len(item) >= 1 and str(item[0] or "").strip():
            lora_entries.append((str(item[0]).strip(), float(item[1]) if len(item) >= 2 and item[1] is not None else 1.0))
    if cfg.get("lora"):
        single_name = str(cfg["lora"]).strip()
        if single_name and all(n != single_name for n, _ in lora_entries):
            lora_entries.append((single_name, float(cfg.get("lora_strength", 1.0))))
    for li, (lname, lstr) in enumerate(lora_entries):
        nid = "15l" if (li == 0 and len(lora_entries) == 1) else f"15l_{li}"
        graph[nid] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"model": model_out, "lora_name": lname, "strength_model": float(lstr)},
        }
        model_out = [nid, 0]
    if cfg.get("h3_sched_sol_attn"):
        ss_cfg = dict(H3_SCHED_SOL_ATTN_DEFAULTS)
        if isinstance(cfg.get("h3_sched_sol_attn"), dict):
            ss_cfg.update(cfg["h3_sched_sol_attn"])
        graph["16ssol"] = {
            "class_type": "MiniMaxH3ScheduledSolAttentionPatch",
            "inputs": {"model": model_out, **ss_cfg},
        }
        model_out = ["16ssol", 0]
    elif cfg.get("h3_sol_attn"):
        sol_cfg = cfg["h3_sol_attn"] if isinstance(cfg.get("h3_sol_attn"), dict) else {}
        graph["16sol"] = {
            "class_type": "SolAttentionPatch",
            "inputs": {
                "model": model_out,
                "enabled": True,
                "tau": float(sol_cfg.get("tau", 1.0)),
                "min_tokens": int(sol_cfg.get("min_tokens", 4096)),
                "strict": bool(sol_cfg.get("strict", False)),
                "thresh_type": str(sol_cfg.get("thresh_type", "diag")),
                "int8_qk": bool(sol_cfg.get("int8_qk", False)),
                "int8_pv": bool(sol_cfg.get("int8_pv", False)),
            },
        }
        model_out = ["16sol", 0]
    elif cfg.get("h3_safe_sage_attention"):
        graph["16b"] = {"class_type": "LiaowuMiniMaxH3SafeSageAttentionPatch", "inputs": {"model": model_out}}
        model_out = ["16b", 0]
    has_turbo_lora = any("turbo" in lname.lower() for lname, _ in lora_entries)
    eff_sigmas = str(refine_sigmas)
    if not has_turbo_lora and eff_sigmas.strip() == H3_LATENT_REFINE_SIGMAS.strip():
        # 未检测到 Turbo 蒸馏 LoRA 时自动扩展为安全多步精修，避免非蒸馏底座跑 3 步 Euler 欠去噪
        eff_sigmas = H3_LATENT_REFINE_SIGMAS_FULL
    graph["16"] = {"class_type": "MiniMaxH3SigmaShift",
                   "inputs": {"model": model_out,
                              "shift_video": float(cfg.get("shift_video", 12.0)),
                              "shift_audio": float(cfg.get("shift_audio", 3.0))}}
    model_out = ["16", 0]
    default_sampler = "euler" if has_turbo_lora else "res_multistep"
    graph.update({
        "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": int(seed)}},
        "8": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": cfg.get("sampler", default_sampler)}},
        "9": {"class_type": "ManualSigmas", "inputs": {"sigmas": eff_sigmas}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": model_out, "conditioning": ["5", 0]}},
        "12": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["7", 0], "guider": ["11", 0], "sampler": ["8", 0],
                          "sigmas": ["9", 0], "latent_image": ["26", 0]}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}},
        # 严格复用确认版原视频无损音轨（["21", 1]），确保对白/口型/口音与确认剧情版 100% 一致
        "17": {"class_type": "CreateVideo",
               "inputs": {"images": ["13", 0], "fps": float(cfg.get("fps", 24)), "audio": ["21", 1], "bit_depth": 8}},
        "18": _save_video(["17", 0], filename_prefix, cfg.get("upscale_crf", 14)),
    })
    return graph


def acestep15_bgm_graph(
    models,
    tags,
    lyrics_structure,
    *,
    duration_sec=65.0,
    bpm=96,
    keyscale="D minor",
    timesignature="4",
    language="zh",
    seed=42,
    steps=24,
    cfg_scale=2.0,
    filename_prefix="filmkit_acestep15_bgm",
):
    """ACE-Step 1.5 分幕结构化电影配乐图（ComfyUI 内置 TextEncodeAceStepAudio1.5 + EmptyAceStep1.5LatentAudio）。

    支持按剧集每场情绪弧光（[Intro]/[Build]/[Climax]/[Outro]）与精确 BPM/调式一次性生成起承转合影视配乐。
    """
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": models["acestep_diffusion"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": models["acestep_encoder"], "type": "ace", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["acestep_vae"]}},
        "4": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
            "clip": ["2", 0], "tags": str(tags), "lyrics": str(lyrics_structure),
            "seed": int(seed), "bpm": max(40, min(220, int(bpm))),
            "duration": max(10.0, min(360.0, float(duration_sec))),
            "timesignature": str(timesignature or "4"), "language": str(language or "zh"),
            "keyscale": str(keyscale or "D minor"), "generate_audio_codes": True,
            "cfg_scale": float(cfg_scale), "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0,
        }},
        "5": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": max(10.0, min(360.0, float(duration_sec))), "batch_size": 1}},
        "6": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["4", 0], "negative": ["4", 0], "latent_image": ["5", 0],
            "seed": int(seed), "steps": int(steps), "cfg": 1.0,
            "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0,
        }},
        "7": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["6", 0], "vae": ["3", 0]}},
        "8": {"class_type": "SaveAudio", "inputs": {"audio": ["7", 0], "filename_prefix": filename_prefix}},
    }


def ltx25_graph(cfg, models, prompt_text, seed, length, filename_prefix):
    """LTX-2.5 文生视频(带原生音轨)。接线照 ComfyUI 自带模板 video_ltx2_5_t2v。

    两段式:先在目标分辨率的**一半**上粗采样(8 步),LTXVLatentUpsampler 做 x2 latent
    空间上采样,再精修(3 步)。音频 latent 全程和视频 latent 拼在一起走,最后分开各自解码。
    蒸馏模型,所以 CFG 是 1/1、步数固定由 sigma 表给出 —— 别套 H3 那套 steps/scheduler。
    """
    fps = float(cfg["fps"])
    width = snap_dim(cfg["width"], "ltx25")
    height = snap_dim(cfg["height"], "ltx25")
    graph = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["ltx_diffusion"],
                         "weight_dtype": cfg.get("weight_dtype", "default")}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": models["ltx_encoder"], "type": "ltxv", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["ltx_video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["ltx_audio_vae"]}},
        "5": {"class_type": "LatentUpscaleModelLoader",
              "inputs": {"model_name": models["ltx_upsampler"]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt_text}},
        "7": {"class_type": "CLIPTextEncode",
              "inputs": {"clip": ["2", 0], "text": cfg.get("negative_prompt", LTX_NEGATIVE)}},
        "8": {"class_type": "LTXVConditioning",
              "inputs": {"positive": ["6", 0], "negative": ["7", 0], "frame_rate": fps}},
        # ---- 第一段:半分辨率 ----
        "9": {"class_type": "EmptyLTXVLatentVideo",
              "inputs": {"width": width // 2, "height": height // 2,
                         "length": length, "batch_size": 1}},
        "10": {"class_type": "LTXVEmptyLatentAudio",
               "inputs": {"frames_number": length, "frame_rate": fps,
                          "batch_size": 1, "audio_vae": ["4", 0]}},
        "11": {"class_type": "LTXVConcatAVLatent",
               "inputs": {"video_latent": ["9", 0], "audio_latent": ["10", 0]}},
        "12": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "13": {"class_type": "KSamplerSelect",
               "inputs": {"sampler_name": cfg.get("ltx_sampler", "euler_ancestral")}},
        "14": {"class_type": "ManualSigmas",
               "inputs": {"sigmas": cfg.get("ltx_sigmas_coarse", LTX_SIGMAS_COARSE)}},
        "15": {"class_type": "LTXVDualCFGGuider",
               "inputs": {"model": ["1", 0], "positive": ["8", 0], "negative": ["8", 1],
                          "video_cfg": float(cfg.get("ltx_video_cfg", 1.0)),
                          "audio_cfg": float(cfg.get("ltx_audio_cfg", 1.0))}},
        "16": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["12", 0], "guider": ["15", 0], "sampler": ["13", 0],
                          "sigmas": ["14", 0], "latent_image": ["11", 0]}},
        # ---- x2 latent 上采样,再拼回音频 ----
        "17": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["16", 0]}},
        "18": {"class_type": "LTXVLatentUpsampler",
               "inputs": {"samples": ["17", 0], "upscale_model": ["5", 0], "vae": ["3", 0]}},
        "19": {"class_type": "LTXVConcatAVLatent",
               "inputs": {"video_latent": ["18", 0], "audio_latent": ["17", 1]}},
        # ---- 第二段:目标分辨率上精修。模板这里用固定噪声种子,保持可复现 ----
        "20": {"class_type": "RandomNoise",
               "inputs": {"noise_seed": int(cfg.get("ltx_refine_seed", 42))}},
        "21": {"class_type": "ManualSigmas",
               "inputs": {"sigmas": cfg.get("ltx_sigmas_refine", LTX_SIGMAS_REFINE)}},
        "22": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["20", 0], "guider": ["15", 0], "sampler": ["13", 0],
                          "sigmas": ["21", 0], "latent_image": ["19", 0]}},
        # ---- 解码 ----
        "23": {"class_type": "LTXVSeparateAVLatent", "inputs": {"av_latent": ["22", 0]}},
        "24": {"class_type": "VAEDecodeTiled",
               "inputs": {"samples": ["23", 0], "vae": ["3", 0], "tile_size": 512,
                          "overlap": 64, "temporal_size": 64, "temporal_overlap": 16}},
        "25": {"class_type": "LTXVAudioVAEDecode",
               "inputs": {"samples": ["23", 1], "audio_vae": ["4", 0]}},
        "26": {"class_type": "CreateVideo",
               "inputs": {"images": ["24", 0], "fps": fps, "audio": ["25", 0], "bit_depth": 8}},
        "27": _save_video(["26", 0], filename_prefix, cfg.get("gen_crf")),
    }
    # 长镜头:LTXVContextWindows 给 model 打滑动窗口补丁,采样显存由窗口大小决定、
    # 与总帧数无关(否则 361 帧的注意力开销是 121 帧的 3 倍多,24G 卡必爆)。
    # 不设 ltx_context_length 就不插这个节点,保持原来的整段一次性采样。
    model_out = ["1", 0]
    if cfg.get("ltx_context_length"):
        graph["28"] = {"class_type": "LTXVContextWindows",
                       "inputs": {"model": ["1", 0],
                                  "context_length": int(cfg["ltx_context_length"]),
                                  "context_overlap": int(cfg.get("ltx_context_overlap", 40)),
                                  "context_schedule": cfg.get("ltx_context_schedule", "standard_uniform"),
                                  "context_stride": int(cfg.get("ltx_context_stride", 1)),
                                  "closed_loop": bool(cfg.get("ltx_closed_loop", False)),
                                  "fuse_method": cfg.get("ltx_fuse_method", "pyramid"),
                                  "freenoise": bool(cfg.get("ltx_freenoise", True)),
                                  "retain_first_frame": bool(cfg.get("ltx_retain_first_frame", False)),
                                  "split_conds_to_windows": bool(cfg.get("ltx_split_conds", False))}}
        model_out = ["28", 0]
    graph["15"]["inputs"]["model"] = model_out
    return graph

def seedvr2_graph(cfg, models, video_filename, filename_prefix):
    """SeedVR2 时序超分:整段视频进 ComfyUI,按显存切时序块采样再合回来。

    图形来自 ComfyUI 自带的 SeedVR2 模板(一步扩散:steps=1 / cfg=1 / euler),
    加上 SeedVR2TemporalChunk + TemporalMerge 才能吃下整段视频而不爆显存。
    """
    chunk_inputs = {"latent": ["7", 0], "temporal_overlap": int(cfg.get("chunk_overlap", 4))}
    frames_per_chunk = cfg.get("frames_per_chunk")
    if frames_per_chunk:  # 不写就 auto:按空闲显存自己估
        chunk_inputs["chunking_mode"] = "manual"
        chunk_inputs["chunking_mode.frames_per_chunk"] = int(frames_per_chunk)
    else:
        chunk_inputs["chunking_mode"] = "auto"
    vae_tile = int(cfg.get("vae_tile_size", 768))
    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_filename}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["upscale"], "weight_dtype": "default"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["upscale_vae"]}},
        "5": {"class_type": "ResizeImageMaskNode",
              "inputs": {"input": ["2", 0],
                         "resize_type": "scale shorter dimension",
                         "resize_type.shorter_size": int(cfg.get("upscale_res", 1080)),
                         "scale_method": cfg.get("upscale_scale_method", "lanczos")}},
        "6": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["5", 0]}},
        "7": {"class_type": "VAEEncodeTiled",
              "inputs": {"pixels": ["6", 0], "vae": ["4", 0],
                         "tile_size": vae_tile,
                         "overlap": int(cfg.get("vae_overlap", 128)),
                         "temporal_size": int(cfg.get("vae_temporal_size", 32)),
                         "temporal_overlap": int(cfg.get("vae_temporal_overlap", 8))}},
        "8": {"class_type": "SeedVR2TemporalChunk", "inputs": chunk_inputs},
        "9": {"class_type": "SeedVR2Conditioning", "inputs": {"model": ["3", 0], "vae_conditioning": ["8", 0]}},
        "10": {"class_type": "KSampler",
               "inputs": {"model": ["3", 0], "seed": int(cfg.get("upscale_seed", 0)),
                          "steps": 1, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                          "positive": ["9", 0], "negative": ["9", 1],
                          "latent_image": ["8", 0], "denoise": 1.0}},
        "11": {"class_type": "SeedVR2TemporalMerge",
               "inputs": {"latents": ["10", 0], "temporal_overlap": ["8", 1]}},
        "12": {"class_type": "VAEDecodeTiled",
               "inputs": {"samples": ["11", 0], "vae": ["4", 0],
                          "tile_size": vae_tile,
                          "overlap": int(cfg.get("vae_overlap", 128)),
                          "temporal_size": int(cfg.get("vae_temporal_size", 32)),
                          "temporal_overlap": int(cfg.get("vae_temporal_overlap", 8))}},
        "13": {"class_type": "SeedVR2PostProcessing",
               "inputs": {"images": ["12", 0], "original_resized_images": ["5", 0],
                          "color_correction_method": cfg.get("color_correction", "wavelet")}},
        "14": {"class_type": "CreateVideo",
               "inputs": ({"images": ["13", 0], "fps": ["2", 2], "audio": ["2", 1], "bit_depth": 8}
                          if cfg.get("keep_native_audio", True)
                          else {"images": ["13", 0], "fps": ["2", 2], "bit_depth": 8})},
        "15": _save_video(["14", 0], filename_prefix, cfg.get("upscale_crf")),
    }


def flashvsr_graph(cfg, video_filename, filename_prefix):
    """FlashVSR v1.1 一步流式扩散超分图 (1038lab/ComfyUI-FlashVSR · AILab_FlashVSR_Advanced)。

    输入 576x1024 -> scale=2 (1152x2048) -> ResizeImageMaskNode 精准收口至目标短边 1080 (1080x1920)，
    全程透传原生音轨，默认关闭 sageattention 保证 PyTorch 2.14+cu130 Blackwell 零编译兼容。
    """
    raw_mod = str(cfg.get("upscale_model") or "flashvsr_tiny").strip().lower()
    if cfg.get("flashvsr_model_version"):
        model_version = str(cfg["flashvsr_model_version"])
    elif "full" in raw_mod:
        model_version = "Full (Best Quality)"
    elif "long" in raw_mod:
        model_version = "Tiny Long (Low VRAM)"
    else:
        model_version = "Tiny (Fast)"

    keep_audio = bool(cfg.get("keep_native_audio", True))
    vsr_inputs = {
        "frames": ["2", 0],
        "model_version": model_version,
        "scale": int(cfg.get("flashvsr_scale", 2)),
        "enable_tiling": bool(cfg.get("flashvsr_tiling", False)),
        "tile_size": int(cfg.get("flashvsr_tile_size", 512)),
        "tile_overlap": int(cfg.get("flashvsr_tile_overlap", 48)),
        "speed_optimization": float(cfg.get("flashvsr_speed", 2.0)),
        "quality_boost": float(cfg.get("flashvsr_quality", 2.0)),
        "stability_level": int(cfg.get("flashvsr_stability", 11)),
        "color_fix": bool(cfg.get("flashvsr_color_fix", True)),
        "vae_tiling": bool(cfg.get("flashvsr_vae_tiling", True)),
        "unload_model": bool(cfg.get("flashvsr_unload", False)),
        "sageattention": str(cfg.get("flashvsr_sageattention", "disable")),
        "device": str(cfg.get("flashvsr_device", "auto")),
        "precision": str(cfg.get("flashvsr_precision", "bf16")),
        "seed": max(1, int(cfg.get("upscale_seed", 1))),
    }
    if keep_audio:
        vsr_inputs["audio"] = ["2", 1]

    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_filename}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "AILab_FlashVSR_Advanced", "inputs": vsr_inputs},
        "4": {"class_type": "ResizeImageMaskNode",
              "inputs": {"input": ["3", 0],
                         "resize_type": "scale shorter dimension",
                         "resize_type.shorter_size": int(cfg.get("upscale_res", 1080)),
                         "scale_method": cfg.get("upscale_scale_method", "lanczos")}},
        "5": {"class_type": "CreateVideo",
              "inputs": ({"images": ["4", 0], "fps": ["2", 2], "audio": ["3", 1], "bit_depth": 8}
                         if keep_audio
                         else {"images": ["4", 0], "fps": ["2", 2], "bit_depth": 8})},
        "6": _save_video(["5", 0], filename_prefix, cfg.get("upscale_crf")),
    }


# InfiniteTalk 口型(Wan2.1-14B)需要哪些节点(预检时逐个查)
INFINITETALK_NODES = ["VHS_LoadVideo", "ImageResizeKJv2", "GetImageSizeAndCount", "WanVideoVAELoader",
                      "CLIPVisionLoader", "WanVideoClipVisionEncode", "WanVideoEncode", "LoadAudio",
                      "Wav2VecModelLoader", "MultiTalkWav2VecEmbeds", "WanVideoModelLoader",
                      "WanVideoLoraSelect", "WanVideoBlockSwap", "MultiTalkModelLoader",
                      "WanVideoTextEncodeCached", "WanVideoImageToVideoMultiTalk", "WanVideoSampler",
                      "WanVideoDecode", "VHS_VideoCombine"]

# 口型权重(文件名写死,Kijai fp8_scaled_KJ,由 download_infinitetalk_ms.py 下到 F:/ComfyUI/models)。
# 与 h3/seedvr2 的自动解析不同:这些是口型专用,配置里不必填,缺了报错时提示去下载。
INFINITETALK_MODELS = {
    "base": "Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors",
    "talk": "Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors",
    "talk_multi": "Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors",
    "vae": "Wan2_1_VAE_bf16.safetensors",
    "clip": "clip_vision_h.safetensors",
    "t5": "umt5-xxl-enc-bf16.safetensors",
    "lora": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
    "wav2vec": "wav2vec2-chinese-base_fp16.safetensors",
}

# 正向提示词(口型阶段不重画画面内容,用中性短语即可;真正内容来自输入视频)
LIPS_POS = "a realistic, natural person speaking, subtle natural facial movements, clear lip articulation"
# 负向提示词:照搬 Kijai 官方 InfiniteTalk workflow 的
LIPS_NEG = ("bright tones, overexposed, static, blurred details, subtitles, style, works, paintings, images, "
            "static, overall gray, worst quality, low quality, JPEG compression residue, ugly, incomplete, "
            "extra fingers, poorly drawn hands, poorly drawn faces, deformed, disfigured, misshapen limbs, "
            "fused fingers, still picture, messy background, three legs, many people in the background, "
            "walking backwards")


def _inf_frames_to_window(frames):
    """InfiniteTalk 的 frame_window_size 必须能被 4 整除(VAE 时间维 x4)。
    向下取整到 4 的倍数,返回 (window, 需裁掉的帧数)。"""
    window = max(4, (int(frames) // 4) * 4)
    return window, int(frames) - window


def _attach_multi_speaker_nodes(
    graph: dict,
    silent_audio_name: str,
    speaker_mask_name: str,
    others_mask_name: str,
    bg_mask_name: str | None = None,
) -> None:
    """将多人镜头说话人隔离所需的静音轨 (audio_2) 与空间掩码批次 (ref_target_masks) 接入 InfiniteTalk 图。

    原理 (对齐 ComfyUI-WanVideoWrapper/multitalk/multitalk.py):
    - 仅当 human_num >= 2 时 SingleStreamMultiAttention 才会启用 rotary speaker buckets；
      传入 audio_1=说话人语音、audio_2=纯静音、ref_target_masks=[speaker, others, bg] 后，
      说话人区域绑定到 audio_1，其余人物绑定到静音 audio_2（闭嘴），背景归入 neutral bucket。
    - 仅依赖 ComfyUI 核心内置节点 LoadAudio / LoadImage / ImageBatch / ImageToMask，零额外自定义节点风险。
    """
    graph["9b"] = {"class_type": "LoadAudio", "inputs": {"audio": silent_audio_name}}
    graph["21"] = {"class_type": "LoadImage", "inputs": {"image": speaker_mask_name}}
    graph["22"] = {"class_type": "LoadImage", "inputs": {"image": others_mask_name}}
    graph["24"] = {"class_type": "ImageBatch", "inputs": {"image1": ["21", 0], "image2": ["22", 0]}}
    mask_batch_ref = ["24", 0]
    if bg_mask_name:
        graph["23"] = {"class_type": "LoadImage", "inputs": {"image": bg_mask_name}}
        graph["25"] = {"class_type": "ImageBatch", "inputs": {"image1": ["24", 0], "image2": ["23", 0]}}
        mask_batch_ref = ["25", 0]
    graph["26"] = {"class_type": "ImageToMask", "inputs": {"image": mask_batch_ref, "channel": "red"}}
    graph["11"]["inputs"]["audio_2"] = ["9b", 0]
    graph["11"]["inputs"]["ref_target_masks"] = ["26", 0]
    graph["11"]["inputs"]["multi_audio_type"] = "para"
    graph["14"]["inputs"]["model"] = INFINITETALK_MODELS["talk_multi"]


def infinitetalk_lips_graph(
    cfg, video_name, audio_name, seed, filename_prefix, fps,
    frames=None, motion_frame=None,
    *,
    silent_audio_name=None,
    speaker_mask_name=None,
    others_mask_name=None,
    bg_mask_name=None,
):
    """InfiniteTalk V2V 口型:镜头视频 + 对白音频 -> 嘴型跟台词的视频(保留原运镜)。

    支持两种模式:
    - 单人镜头 (默认): InfiniteTalk-Single 直驱。
    - 多人同框隔离 (提供 silent_audio_name + speaker_mask_name + others_mask_name):
      自动切换 InfiniteTalk-Multi + audio_2 纯静音 + ref_target_masks，仅说话人张嘴，其他人保持闭嘴。

    video_name / audio_name:已上传到 ComfyUI input 目录的文件名(LoadVideo/LoadAudio 只认 input 根)。
    frames:镜头帧数(用于 frame_window_size,必须 4 的倍数)。
    返回 (graph, trim_frames):graph 是 /prompt 图,trim_frames 是要裁掉的多余帧(window 取整产生)。
    """
    fps = float(fps)
    width = int(cfg.get("width", 832))
    height = int(cfg["height"])
    frames = int(frames) if frames else int(cfg.get("length", 81))
    motion = int(motion_frame if motion_frame is not None else cfg.get("lip_motion_frame", 9))
    window, trim = _inf_frames_to_window(frames)
    seed = int(seed)
    m = INFINITETALK_MODELS
    block_swap = int(cfg.get("lip_block_swap", 20))  # 24G 卡换 20 块到 CPU 防 OOM
    graph = {
        # 输入:镜头视频 + 对白音频
        "1": {"class_type": "VHS_LoadVideo",
              "inputs": {"video": video_name, "force_rate": fps, "custom_width": 0,
                         "custom_height": 0, "frame_load_cap": 0, "skip_first_frames": 0,
                         "select_every_nth": 1}},
        "2": {"class_type": "ImageResizeKJv2",
              "inputs": {"image": ["1", 0], "width": width, "height": height,
                         "upscale_method": "lanczos", "keep_proportion": "crop",
                         "pad_color": "0, 0, 0", "crop_position": "center", "divisible_by": 16}},
        # VAE 同时喂:编码原镜头(latent 底) + 采样后解码
        "3": {"class_type": "WanVideoVAELoader",
              "inputs": {"model_name": m["vae"], "precision": "bf16"}},
        "4": {"class_type": "WanVideoEncode",
              "inputs": {"vae": ["3", 0], "image": ["2", 0], "enable_vae_tiling": True,
                         "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128}},
        # 取首帧 + 真实宽高(给 clip 视觉编码和 talk 节点)
        "5": {"class_type": "GetImageRangeFromBatch",
              "inputs": {"start_index": 0, "num_frames": 1, "images": ["2", 0]}},
        "6": {"class_type": "GetImageSizeAndCount", "inputs": {"image": ["5", 0]}},
        "7": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": m["clip"]}},
        "8": {"class_type": "WanVideoClipVisionEncode",
              "inputs": {"clip_vision": ["7", 0], "image_1": ["6", 0], "strength_1": 1.0,
                         "strength_2": 1.0, "crop": "center", "combine_embeds": "average",
                         "force_offload": False}},
        # 音频 -> wav2vec 语义嵌入(口型的「驱动信号」)
        "9": {"class_type": "LoadAudio", "inputs": {"audio": audio_name}},
        "10": {"class_type": "Wav2VecModelLoader",
               "inputs": {"model": m["wav2vec"], "base_precision": "fp16", "load_device": "main_device"}},
        "11": {"class_type": "MultiTalkWav2VecEmbeds",
               "inputs": {"wav2vec_model": ["10", 0], "audio_1": ["9", 0], "normalize_loudness": True,
                          "num_frames": 400, "fps": float(fps), "audio_scale": 1.5,
                          "audio_cfg_scale": 1.0, "multi_audio_type": "para"}},
        # 模型组装:14B 底座 + InfiniteTalk 权重 + lightx2v 4步蒸馏 LoRA + 显存换块
        "12": {"class_type": "WanVideoLoraSelect",
               "inputs": {"lora": m["lora"], "strength": 1.0, "low_mem_load": False,
                          "merge_loras": False}},
        "13": {"class_type": "WanVideoBlockSwap",
               "inputs": {"blocks_to_swap": block_swap, "offload_img_emb": False,
                          "offload_txt_emb": False, "use_non_blocking": True,
                          "prefetch_blocks": 0, "block_swap_debug": False}},
        "14": {"class_type": "MultiTalkModelLoader", "inputs": {"model": m["talk"]}},
        "15": {"class_type": "WanVideoModelLoader",
               "inputs": {"model": m["base"], "base_precision": "fp16_fast", "quantization": "disabled",
                          "load_device": "offload_device", "attention_mode": "sdpa",
                          "block_swap_args": ["13", 0], "lora": ["12", 0], "multitalk_model": ["14", 0]}},
        # 文本条件(内容来自输入视频,这里只是中性短语)
        "16": {"class_type": "WanVideoTextEncodeCached",
               "inputs": {"model_name": m["t5"], "precision": "bf16", "positive_prompt": LIPS_POS,
                          "negative_prompt": LIPS_NEG, "quantization": "disabled",
                          "use_disk_cache": False, "device": "gpu"}},
        # talk 条件:首帧 + 原镜头宽高 + 运动帧
        "17": {"class_type": "WanVideoImageToVideoMultiTalk",
               "inputs": {"vae": ["3", 0], "width": ["6", 1], "height": ["6", 2],
                          "frame_window_size": window, "motion_frame": motion,
                          "force_offload": False, "colormatch": "disabled",
                          "start_image": ["6", 0], "clip_embeds": ["8", 0], "mode": "infinitetalk"}},
        # 采样:lightx2v 4步蒸馏参数(steps=4 / cfg=1.0 / shift=11.0)
        "18": {"class_type": "WanVideoSampler",
               "inputs": {"model": ["15", 0], "image_embeds": ["17", 0], "steps": int(cfg.get("lip_steps", 4)),
                          "cfg": float(cfg.get("lip_cfg", 1.0)), "shift": float(cfg.get("lip_shift", 11.0)),
                          "seed": seed, "force_offload": False, "scheduler": "dpm++_sde",
                          "riflex_freq_index": 0, "text_embeds": ["16", 0], "samples": ["4", 0],
                          "multitalk_embeds": ["11", 0]}},
        # 解码回像素
        "19": {"class_type": "WanVideoDecode",
               "inputs": {"vae": ["3", 0], "samples": ["18", 0], "enable_vae_tiling": True,
                          "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128}},
        # 存盘(输出到 Shared/output,run_graph 再按 history 下载)
        "20": {"class_type": "VHS_VideoCombine",
               "inputs": {"images": ["19", 0], "frame_rate": fps, "loop_count": 0,
                          "filename_prefix": filename_prefix, "format": "video/h264-mp4",
                          "pingpong": False, "save_output": True}},
    }
    if silent_audio_name and speaker_mask_name and others_mask_name:
        _attach_multi_speaker_nodes(graph, silent_audio_name, speaker_mask_name, others_mask_name, bg_mask_name)
    return graph, trim


def infinitetalk_i2v_graph(
    img_name: str,
    audio_name: str,
    prompt: str,
    num_frames: int,
    fps: int,
    seed: int,
    filename_prefix: str,
    *,
    width: int = 480,
    height: int = 832,
    audio_scale: float = 1.35,
    steps: int = 4,
    shift: float = 11.0,
    block_swap: int = 0,
    load_device: str = "main_device",
    enable_vae_tiling: bool = False,
    silent_audio_name: str | None = None,
    speaker_mask_name: str | None = None,
    others_mask_name: str | None = None,
    bg_mask_name: str | None = None,
) -> dict:
    """InfiniteTalk I2V 直出全动态对口型图 (首帧图 + 语音 -> 全动态表演与精准口型)。

    当传入 silent_audio_name + speaker_mask_name + others_mask_name 时，
    自动启用 InfiniteTalk-Multi + ref_target_masks，确保多人同框下只有说话人张嘴。
    """
    m = INFINITETALK_MODELS
    aligned_frames = max(25, ((int(num_frames) - 1 + 3) // 4) * 4 + 1)
    graph = {
        "1": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "2": {"class_type": "ImageResizeKJv2", "inputs": {
            "image": ["1", 0], "width": int(width), "height": int(height),
            "upscale_method": "lanczos", "keep_proportion": "crop",
            "pad_color": "0, 0, 0", "crop_position": "center", "divisible_by": 16,
        }},
        "3": {"class_type": "WanVideoVAELoader", "inputs": {
            "model_name": m["vae"], "precision": "bf16",
        }},
        "7": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": m["clip"]}},
        "8": {"class_type": "WanVideoClipVisionEncode", "inputs": {
            "clip_vision": ["7", 0], "image_1": ["2", 0],
            "strength_1": 1.0, "strength_2": 1.0, "crop": "center",
            "combine_embeds": "average", "force_offload": True,
        }},
        "9": {"class_type": "LoadAudio", "inputs": {"audio": audio_name}},
        "10": {"class_type": "Wav2VecModelLoader", "inputs": {
            "model": m["wav2vec"], "base_precision": "fp16", "load_device": "main_device",
        }},
        "11": {"class_type": "MultiTalkWav2VecEmbeds", "inputs": {
            "wav2vec_model": ["10", 0], "audio_1": ["9", 0],
            "normalize_loudness": True, "num_frames": aligned_frames,
            "fps": float(fps), "audio_scale": float(audio_scale), "audio_cfg_scale": 1.0,
            "multi_audio_type": "para",
        }},
        "12": {"class_type": "WanVideoLoraSelect", "inputs": {
            "lora": m["lora"], "strength": 1.0, "low_mem_load": False, "merge_loras": False,
        }},
        "13": {"class_type": "WanVideoBlockSwap", "inputs": {
            "blocks_to_swap": int(block_swap), "offload_img_emb": False, "offload_txt_emb": False,
            "use_non_blocking": True, "prefetch_blocks": 0, "block_swap_debug": False,
        }},
        "14": {"class_type": "MultiTalkModelLoader", "inputs": {"model": m["talk"]}},
        "15": {"class_type": "WanVideoModelLoader", "inputs": {
            "model": m["base"], "base_precision": "bf16", "quantization": "disabled",
            "load_device": load_device, "attention_mode": "sdpa",
            "block_swap_args": ["13", 0], "lora": ["12", 0], "multitalk_model": ["14", 0],
        }},
        "16": {"class_type": "WanVideoTextEncodeCached", "inputs": {
            "model_name": m["t5"], "precision": "bf16",
            "positive_prompt": prompt or LIPS_POS, "negative_prompt": LIPS_NEG,
            "quantization": "disabled", "use_disk_cache": False, "device": "gpu",
        }},
        "17": {"class_type": "WanVideoImageToVideoMultiTalk", "inputs": {
            "vae": ["3", 0], "width": int(width), "height": int(height),
            "frame_window_size": 81, "motion_frame": 9,
            "force_offload": False, "colormatch": "mkl",
            "start_image": ["2", 0], "clip_embeds": ["8", 0], "mode": "infinitetalk",
        }},
        "18": {"class_type": "WanVideoSampler", "inputs": {
            "model": ["15", 0], "image_embeds": ["17", 0],
            "steps": int(steps), "cfg": 1.0, "shift": float(shift), "seed": int(seed),
            "force_offload": False, "scheduler": "dpm++_sde", "riflex_freq_index": 0,
            "text_embeds": ["16", 0], "multitalk_embeds": ["11", 0],
        }},
        "19": {"class_type": "WanVideoDecode", "inputs": {
            "vae": ["3", 0], "samples": ["18", 0], "enable_vae_tiling": bool(enable_vae_tiling),
            "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128,
        }},
        "20": {"class_type": "VHS_VideoCombine", "inputs": {
            "images": ["19", 0], "audio": ["9", 0],
            "frame_rate": float(fps), "loop_count": 0,
            "filename_prefix": filename_prefix, "format": "video/h264-mp4",
            "pix_fmt": "yuv420p", "crf": 18, "save_metadata": False,
            "pingpong": False, "save_output": True,
        }},
    }
    if silent_audio_name and speaker_mask_name and others_mask_name:
        _attach_multi_speaker_nodes(graph, silent_audio_name, speaker_mask_name, others_mask_name, bg_mask_name)
    return graph


def detect_available_lip_engine(client) -> str:
    """探测远端 ComfyUI 已安装的口型重驱动节点，优先选择嘴部局部重绘（零头偏、零背景漂移）。

    优先级: latentsync (LatentSync 1.5/1.6) > musetalk > infinitetalk。
    """
    try:
        info = client.object_info() or {}
    except Exception:
        return "infinitetalk"
    if not isinstance(info, dict):
        return "infinitetalk"
    if "LatentSyncNode" in info or "LatentSync1_6Node" in info:
        return "latentsync"
    if "MuseTalkRun" in info or "MuseTalkSampler" in info:
        return "musetalk"
    return "infinitetalk"


def latentsync_lips_graph(
    cfg,
    video_name: str,
    audio_name: str,
    seed: int,
    filename_prefix: str,
    fps: float,
    *,
    lips_expression: float = 1.5,
    inference_steps: int = 20,
    node_class: str = "LatentSyncNode",
) -> dict:
    """LatentSync 1.5 / 1.6 嘴部局部像素级重驱动图（保留原视频头姿/发丝/皮肤/背景 100% 不动，仅重绘口唇匹配替换配音）。"""
    fps_f = float(fps or cfg.get("fps", 24))
    steps = max(10, min(50, int(cfg.get("latentsync_steps", inference_steps))))
    expr = max(0.8, min(3.0, float(cfg.get("latentsync_expression", lips_expression))))
    return {
        "1": {
            "class_type": "VHS_LoadVideo",
            "inputs": {
                "video": video_name,
                "force_rate": fps_f,
                "custom_width": 0,
                "custom_height": 0,
                "frame_load_cap": 0,
                "skip_first_frames": 0,
                "select_every_nth": 1,
            },
        },
        "2": {"class_type": "LoadAudio", "inputs": {"audio": audio_name}},
        "3": {
            "class_type": node_class,
            "inputs": {
                "images": ["1", 0],
                "audio": ["2", 0],
                "seed": int(seed),
                "lips_expression": expr,
                "inference_steps": steps,
            },
        },
        "4": {
            "class_type": "VHS_VideoCombine",
            "inputs": {
                "images": ["3", 0],
                "frame_rate": fps_f,
                "loop_count": 0,
                "filename_prefix": filename_prefix,
                "format": "video/h264-mp4",
                "pingpong": False,
                "save_output": True,
            },
        },
    }


def musetalk_lips_graph(
    cfg,
    video_name: str,
    audio_name: str,
    seed: int,
    filename_prefix: str,
    fps: float,
    *,
    bbox_shift: int = 0,
    batch_size: int = 8,
) -> dict:
    """MuseTalk 1.5 高速嘴部口型重驱动图（实时级推理，适合批量克隆配音后口型对齐）。"""
    fps_f = float(fps or cfg.get("fps", 24))
    return {
        "1": {
            "class_type": "VHS_LoadVideo",
            "inputs": {
                "video": video_name,
                "force_rate": fps_f,
                "custom_width": 0,
                "custom_height": 0,
                "frame_load_cap": 0,
                "skip_first_frames": 0,
                "select_every_nth": 1,
            },
        },
        "2": {"class_type": "LoadAudio", "inputs": {"audio": audio_name}},
        "3": {
            "class_type": "MuseTalkRun",
            "inputs": {
                "video": ["1", 0],
                "audio": ["2", 0],
                "bbox_shift": int(cfg.get("musetalk_bbox_shift", bbox_shift)),
                "batch_size": max(1, int(cfg.get("musetalk_batch_size", batch_size))),
                "fps": int(round(fps_f)),
            },
        },
        "4": {
            "class_type": "VHS_VideoCombine",
            "inputs": {
                "images": ["3", 0],
                "frame_rate": fps_f,
                "loop_count": 0,
                "filename_prefix": filename_prefix,
                "format": "video/h264-mp4",
                "pingpong": False,
                "save_output": True,
            },
        },
    }


def wan22_i2v_graph(
    cfg,
    models,
    prompt_text: str,
    seed: int,
    length: int,
    filename_prefix: str,
    first_frame: str | None = None,
    *,
    last_frame: str | None = None,
    loras: list | None = None,
    negative_prompt: str | None = None,
) -> dict:
    """阿里开源 Wan 2.2 官方原生 ComfyUI I2V/TI2V API 图（支持 14B 高低噪双模与 5B 单模 + 角色 LoRA 串联）。"""
    w = snap_dim(int(cfg.get("width", 768)), engine="wan22")
    h = snap_dim(int(cfg.get("height", 1280)), engine="wan22")
    n_frames = snap_len(int(length), engine="wan22")
    fps_f = float(cfg.get("wan_fps") or cfg.get("fps") or 16.0)
    steps = max(8, int(cfg.get("wan_steps") or cfg.get("steps") or 20))
    cfg_scale = float(cfg.get("wan_cfg") or 3.5)
    shift = float(cfg.get("wan_shift") or 5.0)
    neg = (negative_prompt if negative_prompt is not None else str(cfg.get("wan_negative") or WAN_NEGATIVE)).strip()
    active_loras = list(loras or cfg.get("loras") or [])
    is_dual = bool(models.get("wan_high_noise") and models.get("wan_low_noise"))

    graph: dict = {
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {"clip_name": models["wan_encoder"], "type": "wan", "device": "default"},
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {"vae_name": models["wan_vae"]},
        },
        "4": {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": ["2", 0], "text": prompt_text},
        },
        "5": {
            "class_type": "CLIPTextEncode",
            "inputs": {"clip": ["2", 0], "text": neg},
        },
    }

    if first_frame:
        graph["50"] = {"class_type": "LoadImage", "inputs": {"image": first_frame}}
        if last_frame and cfg.get("wan_use_flf2v", True):
            graph["51"] = {"class_type": "LoadImage", "inputs": {"image": last_frame}}
            graph["6"] = {
                "class_type": "WanFirstLastFrameToVideo",
                "inputs": {
                    "positive": ["4", 0],
                    "negative": ["5", 0],
                    "vae": ["3", 0],
                    "start_image": ["50", 0],
                    "end_image": ["51", 0],
                    "width": w,
                    "height": h,
                    "length": n_frames,
                    "batch_size": 1,
                },
            }
        else:
            graph["6"] = {
                "class_type": "WanImageToVideo",
                "inputs": {
                    "positive": ["4", 0],
                    "negative": ["5", 0],
                    "vae": ["3", 0],
                    "start_image": ["50", 0],
                    "width": w,
                    "height": h,
                    "length": n_frames,
                    "batch_size": 1,
                },
            }
        pos_out, neg_out, latent_out = ["6", 0], ["6", 1], ["6", 2]
    else:
        graph["6"] = {
            "class_type": "EmptyHunyuanLatentVideo",
            "inputs": {"width": w, "height": h, "length": n_frames, "batch_size": 1},
        }
        pos_out, neg_out, latent_out = ["4", 0], ["5", 0], ["6", 0]

    if is_dual:
        split_step = max(2, min(steps - 2, int(round(steps * float(cfg.get("wan_high_ratio", 0.5))))))
        graph["1a"] = {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models["wan_high_noise"], "weight_dtype": cfg.get("weight_dtype", "default")},
        }
        graph["1b"] = {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models["wan_low_noise"], "weight_dtype": cfg.get("weight_dtype", "default")},
        }
        hi_out = _chain_loras(graph, ["1a", 0], active_loras, id_prefix="wan_hi_lora")
        lo_out = _chain_loras(graph, ["1b", 0], active_loras, id_prefix="wan_lo_lora")
        graph["1as"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": hi_out, "shift": shift}}
        graph["1bs"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": lo_out, "shift": shift}}
        graph["10a"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["1as", 0],
                "add_noise": "enable",
                "noise_seed": int(seed),
                "steps": steps,
                "cfg": cfg_scale,
                "sampler_name": cfg.get("wan_sampler", "euler"),
                "scheduler": cfg.get("wan_scheduler", "simple"),
                "positive": pos_out,
                "negative": neg_out,
                "latent_image": latent_out,
                "start_at_step": 0,
                "end_at_step": split_step,
                "return_with_leftover_noise": "enable",
            },
        }
        graph["10b"] = {
            "class_type": "KSamplerAdvanced",
            "inputs": {
                "model": ["1bs", 0],
                "add_noise": "disable",
                "noise_seed": int(seed),
                "steps": steps,
                "cfg": cfg_scale,
                "sampler_name": cfg.get("wan_sampler", "euler"),
                "scheduler": cfg.get("wan_scheduler", "simple"),
                "positive": pos_out,
                "negative": neg_out,
                "latent_image": ["10a", 0],
                "start_at_step": split_step,
                "end_at_step": steps,
                "return_with_leftover_noise": "disable",
            },
        }
        sampled_out = ["10b", 0]
    else:
        graph["1"] = {
            "class_type": "UNETLoader",
            "inputs": {"unet_name": models["wan_diffusion"], "weight_dtype": cfg.get("weight_dtype", "default")},
        }
        m_out = _chain_loras(graph, ["1", 0], active_loras, id_prefix="wan_lora")
        graph["1s"] = {"class_type": "ModelSamplingSD3", "inputs": {"model": m_out, "shift": shift}}
        graph["10"] = {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1s", 0],
                "seed": int(seed),
                "steps": steps,
                "cfg": cfg_scale,
                "sampler_name": cfg.get("wan_sampler", "euler"),
                "scheduler": cfg.get("wan_scheduler", "simple"),
                "positive": pos_out,
                "negative": neg_out,
                "latent_image": latent_out,
                "denoise": 1.0,
            },
        }
        sampled_out = ["10", 0]

    graph.update({
        "11": {"class_type": "VAEDecode", "inputs": {"samples": sampled_out, "vae": ["3", 0]}},
        "13": {"class_type": "CreateVideo", "inputs": {"images": ["11", 0], "fps": fps_f, "bit_depth": 8}},
        "14": _save_video(["13", 0], filename_prefix, cfg.get("gen_crf")),
    })
    return graph


def liveportrait_driving_graph(
    cfg,
    source_image: str,
    driving_video: str,
    filename_prefix: str,
    *,
    fps: float = 24.0,
    driving_multiplier: float = 1.0,
    eye_retargeting: bool = True,
    lip_retargeting: bool = True,
    relative_motion: bool = True,
    stitching: bool = True,
    use_vace_refine: bool = False,
    vace_models: dict | None = None,
    refine_prompt: str = "",
    denoise: float = 0.40,
    seed: int = 42,
) -> dict:
    """真人视频表演驱动 API 图（ComfyUI-LivePortraitKJ 表情/眼神/头态 1:1 迁移 + 可选 Wan VACE 皮肤光影精修）。"""
    fps_f = float(fps or cfg.get("fps", 24.0))
    graph: dict = {
        "1": {"class_type": "LoadImage", "inputs": {"image": source_image}},
        "2": {"class_type": "LoadVideo", "inputs": {"file": driving_video}},
        "3": {"class_type": "GetVideoComponents", "inputs": {"video": ["2", 0]}},
        "4": {
            "class_type": "DownloadAndLoadLivePortraitModels",
            "inputs": {"precision": "fp16", "mode": "human"},
        },
        "5": {
            "class_type": "LivePortraitLoadCropper",
            "inputs": {"onnx_device": "CUDA", "keep_model_loaded": True, "detection_threshold": 0.5},
        },
        "6": {
            "class_type": "LivePortraitCropper",
            "inputs": {
                "pipeline": ["4", 0],
                "cropper": ["5", 0],
                "source_image": ["1", 0],
                "dsize": 512,
                "scale": 2.3,
                "vx_ratio": 0.0,
                "vy_ratio": -0.125,
                "face_index": 0,
                "face_index_order": "large-small",
                "rotate": True,
            },
        },
        "7": {
            "class_type": "LivePortraitProcess",
            "inputs": {
                "pipeline": ["4", 0],
                "crop_info": ["6", 1],
                "source_image": ["1", 0],
                "driving_images": ["3", 0],
                "lip_zero": False,
                "lip_zero_threshold": 0.03,
                "stitching": bool(stitching),
                "delta_multiplier": float(driving_multiplier),
                "mismatch_method": "constant",
                "relative_motion_mode": "relative" if relative_motion else "single_frame",
                "driving_smooth_observation_variance": 3e-6,
                "expression_friendly": True,
                "driving_multiplier": float(driving_multiplier),
                "eyes_retargeting": bool(eye_retargeting),
                "lip_retargeting": bool(lip_retargeting),
            },
        },
    }
    frames_out = ["7", 0]

    # 可选二阶段 Wan VACE 皮肤纹理与片场光影精修
    if use_vace_refine and vace_models and vace_models.get("wan_vace"):
        graph.update({
            "20": {"class_type": "UNETLoader", "inputs": {"unet_name": vace_models["wan_vace"], "weight_dtype": "default"}},
            "21": {"class_type": "CLIPLoader", "inputs": {"clip_name": vace_models["wan_encoder"], "type": "wan", "device": "default"}},
            "22": {"class_type": "VAELoader", "inputs": {"vae_name": vace_models["wan_vae"]}},
            "23": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["21", 0], "text": refine_prompt or "photorealistic natural human skin texture, cinema lighting, subtle micro-expressions"}},
            "24": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["21", 0], "text": WAN_NEGATIVE}},
            "25": {
                "class_type": "WanVaceToVideo",
                "inputs": {
                    "positive": ["23", 0],
                    "negative": ["24", 0],
                    "vae": ["22", 0],
                    "control_video": frames_out,
                    "width": snap_dim(int(cfg.get("width", 768)), engine="wan22"),
                    "height": snap_dim(int(cfg.get("height", 1280)), engine="wan22"),
                    "length": snap_len(int(cfg.get("length", 81)), engine="wan22"),
                    "batch_size": 1,
                    "strength": max(0.2, min(0.8, 1.0 - float(denoise))),
                },
            },
            "26": {
                "class_type": "KSampler",
                "inputs": {
                    "model": ["20", 0],
                    "seed": int(seed),
                    "steps": 14,
                    "cfg": 3.0,
                    "sampler_name": "euler",
                    "scheduler": "simple",
                    "positive": ["25", 0],
                    "negative": ["25", 1],
                    "latent_image": ["25", 2],
                    "denoise": max(0.25, min(0.75, float(denoise))),
                },
            },
            "27": {"class_type": "VAEDecode", "inputs": {"samples": ["26", 0], "vae": ["22", 0]}},
        })
        frames_out = ["27", 0]

    graph.update({
        "13": {
            "class_type": "CreateVideo",
            "inputs": {"images": frames_out, "fps": fps_f, "audio": ["3", 1], "bit_depth": 8},
        },
        "14": _save_video(["13", 0], filename_prefix, cfg.get("gen_crf")),
    })
    return graph


def wan_vace_inpaint_graph(
    cfg,
    models: dict,
    video_name: str,
    mask_image: str,
    prompt_text: str,
    seed: int,
    length: int,
    filename_prefix: str,
    *,
    width: int = 768,
    height: int = 1280,
    fps: float = 24.0,
    denoise: float = 0.72,
    strength: float = 1.0,
    loras: list | None = None,
) -> dict:
    """Wan VACE 局部视频重绘（Video Inpainting）API 图：仅重绘蒙版标红穿帮区域，完整保留未遮罩画面与原声。"""
    w = snap_dim(int(width), engine="wan22")
    h = snap_dim(int(height), engine="wan22")
    n_frames = snap_len(int(length), engine="wan22")
    fps_f = float(fps or cfg.get("fps", 24.0))
    graph: dict = {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "LoadImage", "inputs": {"image": mask_image}},
        "4": {"class_type": "ImageToMask", "inputs": {"image": ["3", 0], "channel": "red"}},
        "5": {"class_type": "UNETLoader", "inputs": {"unet_name": models["wan_vace"], "weight_dtype": "default"}},
        "6": {"class_type": "CLIPLoader", "inputs": {"clip_name": models["wan_encoder"], "type": "wan", "device": "default"}},
        "7": {"class_type": "VAELoader", "inputs": {"vae_name": models["wan_vae"]}},
        "8": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["6", 0], "text": prompt_text}},
        "9": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["6", 0], "text": WAN_NEGATIVE}},
    }
    m_out = _chain_loras(graph, ["5", 0], loras or cfg.get("loras"), id_prefix="vace_lora")
    graph.update({
        "10": {
            "class_type": "WanVaceToVideo",
            "inputs": {
                "positive": ["8", 0],
                "negative": ["9", 0],
                "vae": ["7", 0],
                "control_video": ["2", 0],
                "control_masks": ["4", 0],
                "width": w,
                "height": h,
                "length": n_frames,
                "batch_size": 1,
                "strength": max(0.3, min(1.0, float(strength))),
            },
        },
        "11": {
            "class_type": "KSampler",
            "inputs": {
                "model": m_out,
                "seed": int(seed),
                "steps": max(12, int(cfg.get("wan_steps") or 20)),
                "cfg": float(cfg.get("wan_cfg") or 3.5),
                "sampler_name": "euler",
                "scheduler": "simple",
                "positive": ["10", 0],
                "negative": ["10", 1],
                "latent_image": ["10", 2],
                "denoise": max(0.3, min(1.0, float(denoise))),
            },
        },
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["7", 0]}},
        "13": {
            "class_type": "ImageCompositeMasked",
            "inputs": {
                "destination": ["2", 0],
                "source": ["12", 0],
                "mask": ["4", 0],
                "x": 0,
                "y": 0,
                "resize_source": True,
            },
        },
        "14": {
            "class_type": "CreateVideo",
            "inputs": {"images": ["13", 0], "fps": fps_f, "audio": ["2", 1], "bit_depth": 8},
        },
        "15": _save_video(["14", 0], filename_prefix, cfg.get("gen_crf")),
    })
    return graph


def zimage_t2i_graph(
    prompt_text: str,
    seed: int,
    filename_prefix: str,
    *,
    width: int = 768,
    height: int = 1344,
    steps: int = 8,
    shift: float = 3.0,
    unet_name: str = "z_image_turbo_bf16.safetensors",
    clip_name: str = "qwen_3_4b.safetensors",
    vae_name: str = "zimage_ae.safetensors",
) -> dict:
    """Z-Image Turbo 文生图（自有 GPU 生成定妆照/场景母图，不依赖在线生图额度）。

    参数对齐 ComfyUI 官方 Z-Image Turbo 模板：Qwen3-4B 文本编码（lumina2）、AuraFlow 采样位移、8 步 res_multistep、cfg=1。
    """
    w = max(256, int(width) // 16 * 16)
    h = max(256, int(height) // 16 * 16)
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": unet_name, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": clip_name, "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": vae_name}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": float(shift)}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": prompt_text}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["4", 0], "seed": int(seed), "steps": int(steps), "cfg": 1.0,
                         "sampler_name": "res_multistep", "scheduler": "simple",
                         "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": filename_prefix}},
    }
