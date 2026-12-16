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

# LTX-2.5 是蒸馏模型:两段采样共 11 步(8 + 3),sigma 表照搬官方模板,别自己编。
# 第一段在目标分辨率的一半上跑,LTXVLatentUpsampler 做 x2 latent 上采样后再精修。
LTX_SIGMAS_COARSE = "1.0, 0.99375, 0.9875, 0.98125, 0.975, 0.909375, 0.725, 0.421875, 0.0"
LTX_SIGMAS_REFINE = "0.85, 0.7250, 0.4219, 0.0"
LTX_NEGATIVE = "pc game, console game, video game, cartoon, childish, ugly"

# 每个引擎要哪些节点
ENGINE_NODES = {"h3": H3_NODES, "ltx25": LTX25_NODES}

# 友好名 -> 文件名里的特征串
ALIASES = {
    "diffusion": {"pruned_bf16": "fl2va_pruned_bf16", "bf16": "fl2va_bf16",
                  "pruned_int8": "fl2va_pruned_int8", "int8": "fl2va_int8",
                  "ref2va": "ref2va_pruned_bf16", "ref2va_bf16": "ref2va_pruned_bf16",
                  "ref2va_full_bf16": "ref2va_bf16", "ref2va_int8": "ref2va_pruned_int8"},
    "ref2va_diffusion": {"ref2va": "ref2va_pruned_bf16", "ref2va_bf16": "ref2va_pruned_bf16",
                         "ref2va_full_bf16": "ref2va_bf16", "ref2va_int8": "ref2va_pruned_int8"},
    "encoder": {"int8": "minimax_h3_int8", "bf16": "minimax_h3_bf16", "nvfp4": "minimax_h3_nvfp4"},
    "upscale": {"7b_int8": "seedvr2_7b_int8", "3b_int8": "seedvr2_3b_int8",
                "7b_sharp": "seedvr2_7b_sharp_int8", "7b_fp8": "seedvr2_7b_fp8",
                "3b_fp8": "seedvr2_3b_fp8", "7b_fp16": "seedvr2_7b_fp16",
                "7b_sharp_fp16": "seedvr2_7b_sharp_fp16", "7b_sharp_fp8": "seedvr2_7b_sharp_fp8",
                "3b_fp16": "seedvr2_3b_fp16"},
    "ltx_diffusion": {"22b_int8": "22b-distilled", "distilled": "22b-distilled"},
    "ltx_encoder": {"gemma4_12b": "gemma4-12b-with-proj"},
}

# 找不到指定的就在同族里退一个,按这个顺序挑（高精 BF16 / INT8 文本编码优先，24G 机自动平滑回退 INT8/NVFP4）
FAMILIES = {
    "diffusion": (r"minimax_h3.*fl2va", ["pruned_bf16", "fl2va_bf16", "pruned_int8", "int8", "fp8", ""]),
    "ref2va_diffusion": (r"minimax_h3.*ref2va", ["pruned_bf16", "ref2va_bf16", "pruned_int8", "int8", "fp8", ""]),
    "encoder": (r"minimax_h3", ["int8", "bf16", "nvfp4", ""]),
    "video_vae": (r"minimax_h3_video_vae", [""]),
    "audio_vae": (r"minimax_h3_audio_vae", [""]),
    "upscale": (r"seedvr2", ["7b_fp16", "7b_int8", "7b_fp8", "3b_fp16", "3b_int8", "3b_fp8", ""]),
    "upscale_vae": (r"ema_vae", [""]),
    # LTX-2.5。注意编码器要挑 with-proj 那个 12b,gemma4_e2b 是模板里做提示词扩写用的,不是主编码器。
    "ltx_diffusion": (r"ltx.*2[._-]?5.*transformer", ["22b-distilled", "int8", ""]),
    "ltx_encoder": (r"gemma4.*with[_-]proj.*ltx", ["int8", ""]),
    "ltx_video_vae": (r"ltx.*video[_-]vae", [""]),
    "ltx_audio_vae": (r"ltx.*audio[_-]vae", [""]),
    "ltx_upsampler": (r"ltx.*upscaler", [""]),
}

WHERE = {  # 每类权重该放到 ComfyUI 的哪个模型目录(报错时提示用)
    "diffusion": "models/diffusion_models", "ref2va_diffusion": "models/diffusion_models",
    "encoder": "models/text_encoders",
    "video_vae": "models/vae", "audio_vae": "models/vae",
    "upscale": "models/diffusion_models", "upscale_vae": "models/vae",
    "ltx_diffusion": "models/diffusion_models", "ltx_encoder": "models/text_encoders",
    "ltx_video_vae": "models/vae", "ltx_audio_vae": "models/vae",
    "ltx_upsampler": "models/latent_upscale_models",
}


def is_flashvsr_upscale(cfg) -> bool:
    """判断配置是否选用 FlashVSR 一步流式扩散超分后端（而非 SeedVR2）。"""
    eng = str((cfg or {}).get("upscale_engine") or "").strip().lower()
    mod = str((cfg or {}).get("upscale_model") or "").strip().lower()
    return eng == "flashvsr" or mod.startswith("flashvsr")


def resolve_ref2va_model(client, wanted="ref2va"):
    """探测服务端是否已安装 MiniMax-H3 ref2va 权重（未装返回 None，不抛异常）。"""
    try:
        unets = client.combo_options("UNETLoader", "unet_name")
        picked, _ = resolve_model("ref2va_diffusion", wanted, unets)
        return picked
    except ModelMissing:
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


def resolve_all(client, cfg, with_upscale=True):
    """解析这次出片需要的全部权重名。返回 (models dict, 提示列表)。"""
    unets = client.combo_options("UNETLoader", "unet_name")
    clips = client.combo_options("CLIPLoader", "clip_name")
    vaes = client.combo_options("VAELoader", "vae_name")
    models, notes = {}, []
    if cfg.get("engine", "h3") == "external":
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
    external(外部片段/静态图)不限制帧数网格。
    """
    if engine == "external":
        return max(1, int(frames))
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


def h3_graph(cfg, models, prompt_text, seed, length, filename_prefix, first_frame=None, *, last_frame=None):
    """文生视频(带原生立体声):H3 扩散 + 视频/音频双 VAE 解码 -> SaveVideo。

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
    if cfg.get("h3_safe_sage_attention"):
        graph["15b"] = {
            "class_type": "LiaowuMiniMaxH3SafeSageAttentionPatch",
            "inputs": {"model": model_out},
        }
        model_out = ["15b", 0]
    if cfg.get("h3_teacache"):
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
    if cfg.get("shift_video") or cfg.get("shift_audio"):
        graph["15"] = {"class_type": "MiniMaxH3SigmaShift",
                       "inputs": {"model": model_out,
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
):
    """ref2va 全模态参考图/声纹锁版: 支持参考图(<Picture i>) + 参考声纹(<Audio j>) + 首/尾帧锚定(MiniMaxH3AddGuide)。

    对应 ComfyUI 官方 nodes_minimax_h3.py 与 templates/video_minimax_h3_multiframe_reference.json：
    - ref_images.ref_image_N: 角色定妆图/常驻空景参考图（最多 9 张，提示词用 <Picture 1..N> 引用）
    - ref_audios.ref_audio_N: 角色纯净声纹参考（最多 3 段，提示词用 <Audio 1..N> 引用，锁死跨镜音色）
    - first_frame: 通过 MiniMaxH3AddGuide(frame_idx=0) 锁死起手构图
    - last_frame:  通过 MiniMaxH3AddGuide(frame_idx=-1) 锁死结尾构图，杜绝后半段人物出画或画风漂移
    """
    graph = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": models["diffusion"], "weight_dtype": cfg.get("weight_dtype", "default")}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": models["encoder"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": models["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": models["audio_vae"]}},
    }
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

    cond_inputs = {
        "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": prompt_text, "width": cfg["width"], "height": cfg["height"], "length": length,
        "ref_image_size": cfg.get("ref_image_size", "max"),
    }
    cond_inputs.update(ref_inputs)
    graph["5"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": cond_inputs}

    cond_out = ["5", 0]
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

    model_out = ["1", 0]
    if cfg.get("h3_safe_sage_attention"):
        graph["16b"] = {
            "class_type": "LiaowuMiniMaxH3SafeSageAttentionPatch",
            "inputs": {"model": model_out},
        }
        model_out = ["16b", 0]
    if cfg.get("h3_teacache"):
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
    if cfg.get("shift_video") or cfg.get("shift_audio"):
        graph["16"] = {"class_type": "MiniMaxH3SigmaShift",
                       "inputs": {"model": model_out,
                                  "shift_video": float(cfg.get("shift_video", 1.0)),
                                  "shift_audio": float(cfg.get("shift_audio", 1.0))}}
        model_out = ["16", 0]
    graph.update({
        "7": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "8": {"class_type": "KSamplerSelect",
              "inputs": {"sampler_name": cfg.get("sampler", "res_multistep")}},
        "9": {"class_type": "BasicScheduler",
              "inputs": {"model": model_out, "scheduler": cfg.get("scheduler", "simple"),
                         "steps": cfg["steps"], "denoise": 1.0}},
        "11": {"class_type": "BasicGuider", "inputs": {"model": model_out, "conditioning": cond_out}},
        "12": {"class_type": "SamplerCustomAdvanced",
               "inputs": {"noise": ["7", 0], "guider": ["11", 0], "sampler": ["8", 0],
                          "sigmas": ["9", 0], "latent_image": ["5", 1]}},
        "13": {"class_type": "VAEDecode", "inputs": {"samples": ["12", 0], "vae": ["3", 0]}},
        "14": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["12", 0], "vae": ["4", 0]}},
        "17": {"class_type": "CreateVideo",
               "inputs": {"images": ["13", 0], "fps": float(cfg["fps"]), "audio": ["14", 0], "bit_depth": 8}},
        "18": _save_video(["17", 0], filename_prefix, cfg.get("gen_crf")),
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
                          "num_frames": 400, "fps": 25, "audio_scale": 1.5,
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
