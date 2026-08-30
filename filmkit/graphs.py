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

# LTX-2.5 是蒸馏模型:两段采样共 11 步(8 + 3),sigma 表照搬官方模板,别自己编。
# 第一段在目标分辨率的一半上跑,LTXVLatentUpsampler 做 x2 latent 上采样后再精修。
LTX_SIGMAS_COARSE = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
LTX_SIGMAS_REFINE = "0.85, 0.7250, 0.4219, 0.0"
LTX_NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly"

# 每个引擎要哪些节点
ENGINE_NODES = {"h3": H3_NODES, "ltx25": LTX25_NODES}

# 友好名 -> 文件名里的特征串
ALIASES = {
    "diffusion": {"pruned_int8": "fl2va_pruned_int8", "int8": "fl2va_int8",
                  "ref2va": "ref2va_pruned_int8"},
    "encoder": {"int8": "minimax_h3_int8", "nvfp4": "minimax_h3_nvfp4"},
    "upscale": {"7b_int8": "seedvr2_7b_int8", "3b_int8": "seedvr2_3b_int8",
                "7b_sharp": "seedvr2_7b_sharp_int8", "7b_fp8": "seedvr2_7b_fp8",
                "3b_fp8": "seedvr2_3b_fp8", "7b_fp16": "seedvr2_7b_fp16",
                "3b_fp16": "seedvr2_3b_fp16"},
    "ltx_diffusion": {"22b_int8": "22b-distilled", "distilled": "22b-distilled"},
    "ltx_encoder": {"gemma4_12b": "gemma4-12b-with-proj"},
}

# 找不到指定的就在同族里退一个,按这个顺序挑
FAMILIES = {
    "diffusion": (r"minimax_h3.*fl2va", ["pruned_int8", "int8", "fp8", ""]),
    "encoder": (r"minimax_h3", ["nvfp4", "int8", ""]),
    "video_vae": (r"minimax_h3_video_vae", [""]),
    "audio_vae": (r"minimax_h3_audio_vae", [""]),
    "upscale": (r"seedvr2", ["7b_int8", "3b_int8", "7b_fp8", "3b_fp8", "7b_fp16", "3b_fp16", ""]),
    "upscale_vae": (r"ema_vae", [""]),
    # LTX-2.5。注意编码器要挑 with-proj 那个 12b,gemma4_e2b 是模板里做提示词扩写用的,不是主编码器。
    "ltx_diffusion": (r"ltx.*2[._-]?5.*transformer", ["22b-distilled", "int8", ""]),
    "ltx_encoder": (r"gemma4.*with[_-]proj.*ltx", ["int8", ""]),
    "ltx_video_vae": (r"ltx.*video[_-]vae", [""]),
    "ltx_audio_vae": (r"ltx.*audio[_-]vae", [""]),
    "ltx_upsampler": (r"ltx.*upscaler", [""]),
}

WHERE = {  # 每类权重该放到 ComfyUI 的哪个模型目录(报错时提示用)
    "diffusion": "models/diffusion_models", "encoder": "models/text_encoders",
    "video_vae": "models/vae", "audio_vae": "models/vae",
    "upscale": "models/diffusion_models", "upscale_vae": "models/vae",
    "ltx_diffusion": "models/diffusion_models", "ltx_encoder": "models/text_encoders",
    "ltx_video_vae": "models/vae", "ltx_audio_vae": "models/vae",
    "ltx_upsampler": "models/latent_upscale_models",
}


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


def resolve_all(client, cfg, with_upscale=True):
    """解析这次出片需要的全部权重名。返回 (models dict, 提示列表)。"""
    unets = client.combo_options("UNETLoader", "unet_name")
    clips = client.combo_options("CLIPLoader", "clip_name")
    vaes = client.combo_options("VAELoader", "vae_name")
    models, notes = {}, []
    if cfg.get("engine", "h3") == "ltx25":
        # LTX 用自己的一组配置键,免得和 H3 的 diffusion/encoder 默认值串味。
        # 全都可以不写:留空就按文件名族自动挑。
        wanted = [("ltx_diffusion", cfg.get("ltx_diffusion"), unets),
                  ("ltx_encoder", cfg.get("ltx_encoder"), clips),
                  ("ltx_video_vae", cfg.get("ltx_video_vae"), vaes),
                  ("ltx_audio_vae", cfg.get("ltx_audio_vae"), vaes),
                  ("ltx_upsampler", cfg.get("ltx_upsampler"),
                   client.combo_options("LatentUpscaleModelLoader", "model_name"))]
    else:
        wanted = [("diffusion", cfg.get("diffusion"), unets),
                  ("encoder", cfg.get("encoder"), clips),
                  ("video_vae", cfg.get("video_vae"), vaes),
                  ("audio_vae", cfg.get("audio_vae"), vaes)]
    if with_upscale:
        wanted += [("upscale", cfg.get("upscale_model"), unets),
                   ("upscale_vae", cfg.get("upscale_vae"), vaes)]
    for kind, value, options in wanted:
        models[kind], note = resolve_model(kind, value, options)
        if note:
            notes.append(note)
    return models, notes


def snap_len(frames, engine="h3"):
    """把帧数对齐到引擎的有效网格,就近取整。

    H3 要 17k+5(90 / 124 / 158 ...);LTX-2.5 的时序压缩是 8,要 8k+1(97 / 121 / 129 ...)。
    """
    if engine == "ltx25":
        return max(9, 1 + round((frames - 1) / 8) * 8)
    k = round((frames - 5) / 17)
    return max(5, 5 + k * 17)


def snap_dim(value, engine="h3"):
    """LTX-2.5 的宽高要能被 64 整除:VAE 空间压缩是 32,而第一段还要先在一半分辨率上跑。
    不合规会在 EmptyLTXVLatentVideo 那里悄悄取整、导致上采样后尺寸对不上。H3 不受此限。
    """
    if engine != "ltx25":
        return int(value)
    return max(64, int(round(value / 64)) * 64)


def _save_video(video, prefix, crf=None):
    inputs = {"video": video, "filename_prefix": prefix, "format": "auto", "codec": "h264"}
    if crf is not None:
        # DynamicCombo 的嵌套输入在 API 里是点号扁平键
        inputs["codec.encoding"] = "re-encode"
        inputs["codec.encoding.crf"] = float(crf)
    return {"class_type": "SaveVideo", "inputs": inputs}


def h3_graph(cfg, models, prompt_text, seed, length, filename_prefix):
    """文生视频(带原生立体声):H3 扩散 + 视频/音频双 VAE 解码 -> SaveVideo。"""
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
    if cfg.get("shift_video") or cfg.get("shift_audio"):
        graph["15"] = {"class_type": "MiniMaxH3SigmaShift",
                       "inputs": {"model": ["1", 0],
                                  "shift_video": float(cfg.get("shift_video", 1.0)),
                                  "shift_audio": float(cfg.get("shift_audio", 1.0))}}
        model_out = ["15", 0]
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
    return graph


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
    chunk_inputs = {"latent": ["7", 0], "temporal_overlap": int(cfg.get("chunk_overlap", 2))}
    frames_per_chunk = cfg.get("frames_per_chunk")
    if frames_per_chunk:  # 不写就 auto:按空闲显存自己估
        chunk_inputs["chunking_mode"] = "manual"
        chunk_inputs["chunking_mode.frames_per_chunk"] = int(frames_per_chunk)
    else:
        chunk_inputs["chunking_mode"] = "auto"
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
                         "tile_size": int(cfg.get("vae_tile_size", 512)),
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
                          "tile_size": int(cfg.get("vae_tile_size", 512)),
                          "overlap": int(cfg.get("vae_overlap", 128)),
                          "temporal_size": int(cfg.get("vae_temporal_size", 32)),
                          "temporal_overlap": int(cfg.get("vae_temporal_overlap", 8))}},
        "13": {"class_type": "SeedVR2PostProcessing",
               "inputs": {"images": ["12", 0], "original_resized_images": ["5", 0],
                          "color_correction_method": cfg.get("color_correction", "lab")}},
        "14": {"class_type": "CreateVideo",
               "inputs": ({"images": ["13", 0], "fps": ["2", 2], "audio": ["2", 1], "bit_depth": 8}
                          if cfg.get("keep_native_audio", True)
                          else {"images": ["13", 0], "fps": ["2", 2], "bit_depth": 8})},
        "15": _save_video(["14", 0], filename_prefix, cfg.get("upscale_crf")),
    }
