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

# 友好名 -> 文件名里的特征串
ALIASES = {
    "diffusion": {"pruned_int8": "fl2va_pruned_int8", "int8": "fl2va_int8",
                  "ref2va": "ref2va_pruned_int8"},
    "encoder": {"int8": "minimax_h3_int8", "nvfp4": "minimax_h3_nvfp4"},
    "upscale": {"7b_int8": "seedvr2_7b_int8", "3b_int8": "seedvr2_3b_int8",
                "7b_sharp": "seedvr2_7b_sharp_int8", "7b_fp8": "seedvr2_7b_fp8",
                "3b_fp8": "seedvr2_3b_fp8", "7b_fp16": "seedvr2_7b_fp16",
                "3b_fp16": "seedvr2_3b_fp16"},
}

# 找不到指定的就在同族里退一个,按这个顺序挑
FAMILIES = {
    "diffusion": (r"minimax_h3.*fl2va", ["pruned_int8", "int8", "fp8", ""]),
    "encoder": (r"minimax_h3", ["nvfp4", "int8", ""]),
    "video_vae": (r"minimax_h3_video_vae", [""]),
    "audio_vae": (r"minimax_h3_audio_vae", [""]),
    "upscale": (r"seedvr2", ["7b_int8", "3b_int8", "7b_fp8", "3b_fp8", "7b_fp16", "3b_fp16", ""]),
    "upscale_vae": (r"ema_vae", [""]),
}

WHERE = {  # 每类权重该放到 ComfyUI 的哪个模型目录(报错时提示用)
    "diffusion": "models/diffusion_models", "encoder": "models/text_encoders",
    "video_vae": "models/vae", "audio_vae": "models/vae",
    "upscale": "models/diffusion_models", "upscale_vae": "models/vae",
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


def snap_len(frames):
    """H3 的有效帧数必须落在 17k+5 网格(90 / 124 / 158 ...),就近取整。"""
    k = round((frames - 5) / 17)
    return max(5, 5 + k * 17)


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
