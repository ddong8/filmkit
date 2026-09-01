#!/usr/bin/env python3
"""配置驱动的一键出片:make_film.py <config.yaml>

流程:[每镜] H3 生成 -> SeedVR2 超分(都在 ComfyUI 里跑) -> 拼接 + 混音 + 烧字幕 -> 成片

编排器是个纯 HTTP 客户端:只跟 ComfyUI 的 API 说话,不碰它的文件系统、不 shell 到本地路径,
所以 Windows / Linux / macOS 都能跑,ComfyUI 在本机还是局域网另一台机器也都一样
(--host http://192.168.1.50:8188)。

断点续跑:产物已存在就跳过;单镜失败不影响其它,重跑即补。
"""
import argparse
import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from filmkit import graphs, video as vid          # noqa: E402
from filmkit.comfy import ComfyClient, ComfyError  # noqa: E402

DEFAULTS = {
    "engine": "h3",                                # h3 | ltx25
    "width": 1344, "height": 768, "length": 124, "fps": 24, "steps": 30,
    "sampler": "res_multistep", "scheduler": "simple",
    "diffusion": "pruned_int8", "encoder": "nvfp4",
    "upscale": True, "upscale_model": "7b_int8", "upscale_res": 1080,
    "color_correction": "lab", "keep_native_audio": True,
    "audio_mode": "mix", "bgm_volume": 0.35, "native_volume": 0.6, "fade_out": 2.5,
    "crf": 18, "preset": "medium",
    "encode_threads": 1,        # x264 多线程在高分辨率下会段错误,默认单线程。见 video.py 注释
    "free_vram_between_stages": True,
    "lip_sync": False,          # 对白镜头跑 InfiniteTalk V2V 口型(嘴跟台词,保运镜)
    "timeout_generate": 3600, "timeout_upscale": 5400, "timeout_lips": 3600,
}
# 只用来认「空/坏文件」,别设高:低分辨率短镜本来就小(832x480/39 帧 ≈ 160KB)。
# 下载是原子的(.part -> replace),所以不会有半截文件。
MIN_BYTES = 20_000


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def load_config(path):
    try:
        import yaml
    except ImportError:
        sys.exit("需要 pyyaml:pip install pyyaml")
    cfg = dict(DEFAULTS)
    cfg.update(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})
    if not cfg.get("title") or not cfg.get("shots"):
        sys.exit(f"{path} 里必须有 title 和 shots。")
    return cfg


def parse_shot_filter(spec, count):
    """--shots 1,3-5 -> {1,3,4,5};不给就是全部。"""
    if not spec:
        return set(range(1, count + 1))
    picked = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if "-" in chunk:
            lo, hi = chunk.split("-", 1)
            picked.update(range(int(lo), int(hi) + 1))
        elif chunk:
            picked.add(int(chunk))
    return {i for i in picked if 1 <= i <= count}


def load_reference_images(cfg, config_path):
    """解析 reference_images(角色定妆图)。返回 [(本地 Path, 标签), ...]。

    path 相对配置文件所在目录;每镜 prompt 里用 <Picture N> 引用第 N 张(N 从 1 起)。
    """
    refs = cfg.get("reference_images") or []
    base = Path(config_path).resolve().parent
    out = []
    for i, r in enumerate(refs, 1):
        p = Path(r["path"])
        if not p.is_absolute():
            p = (base / p).resolve()
        if not p.is_file():
            sys.exit(f"reference_images[{i}] 找不到文件:{p}")
        out.append((p, r.get("label", "")))
    return out


def _default_voice(speaker):
    # 旁白/未指定角色用沉稳男声;指定了角色但没配 voices 时给女声。
    # 想精确控制每个角色的音色,在配置 voices: {角色名: edge-tts 音色} 里写。
    return "zh-CN-YunxiNeural" if not speaker else "zh-CN-XiaoxiaoNeural"


def _split_speaker(text):
    """'王朗: 台词' -> ('王朗','台词');没冒号就全当台词。"""
    for sep in ("：", ":"):
        if sep in text:
            s, l = text.split(sep, 1)
            return s.strip(), l.strip()
    return "", text


def _wrap_subtitle_line(text, width=16):
    """长句按标点优先、字数兜底折行(字幕单行超 ~16 字会横向出屏)。"""
    if len(text) <= width:
        return [text]
    # 先按标点切开(标点跟在前半句末尾),再贪心拼到不超过 width
    frags = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in "，。！？；,!?;" and len(frags) < 64:
            frags.append(buf)
            buf = ""
    if buf:
        frags.append(buf)
    lines, cur = [], ""
    for f in frags:
        if cur and len(cur) + len(f) > width:
            lines.append(cur)
            cur = ""
        # 单个碎片就超宽(一句没标点),硬切
        while len(f) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(f[:width])
            f = f[width:]
        cur += f
    if cur:
        lines.append(cur)
    return lines


def _dialogue_subtitle_text(shot):
    """一镜没写 subtitle 时,用 dialogue 自动生成字幕文案,免得同一句台词写两遍。

    风格和手写 subtitle 一致:"说话人: 台词"(无说话人就只留台词),同镜多句用 \n 接。
    想要比对白更短的字幕,显式手写 subtitle 即可(会优先于自动)。
    """
    dial = shot.get("dialogue")
    if not dial:
        return None
    if isinstance(dial, str):
        dial = [dial]
    parts = []
    for d in dial:
        if isinstance(d, str):
            speaker, line = _split_speaker(d)
        else:
            speaker, line = d.get("speaker", ""), d.get("line", "")
        line = (line or "").strip()
        if not line:
            continue
        text = f"{speaker}: {line}" if speaker else line
        parts.extend(_wrap_subtitle_line(text))
    return "\n".join(parts) if parts else None


def _collect_dialogue_lines(shots):
    """收集各镜对白句 -> [(shot_idx, line, speaker, extra_dict), ...]。"""
    lines = []
    for idx, shot in enumerate(shots, 1):
        dial = shot.get("dialogue")
        if not dial:
            continue
        if isinstance(dial, str):
            dial = [dial]
        for d in dial:
            if isinstance(d, str):
                speaker, line = _split_speaker(d)
                extra = {}
            else:
                speaker, line = d.get("speaker", ""), d.get("line", "")
                extra = {k: v for k, v in d.items() if k not in ("speaker", "line") and v}
            if line and line.strip():
                lines.append((idx, line.strip(), speaker, extra))
    return lines


def _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg):
    """CosyVoice2 后端:写 items.json,subprocess 调独立 venv 的 cosyvoice_tts.py。

    voices 语义与 edge-tts 不同:值是角色参考音频路径(3s~1min 干净人声,零样本克隆),
    相对配置文件目录。extra.instruct 是自然语言情绪指令。
    """
    import subprocess
    cosy_dir = Path(cfg.get("cosyvoice_dir", "D:/dev/1229/CosyVoice"))
    cli = cosy_dir / "cosyvoice_tts.py"
    venv_py = cosy_dir / ".venv" / "Scripts" / "python.exe"
    if not cli.is_file():
        sys.exit(f"cosyvoice_dir 里找不到 {cli}(CosyVoice 没装?)")
    if not venv_py.is_file():
        sys.exit(f"找不到 CosyVoice 独立 venv:{venv_py}")
    voices = cfg.get("voices") or {}
    base = Path(config_path).resolve().parent
    items = []
    for i, (idx, line, speaker, extra) in enumerate(lines):
        ref = None
        v = voices.get(speaker) or voices.get("_default")
        if isinstance(v, str) and v:
            p = Path(v)
            if not p.is_absolute():
                p = (base / p).resolve()
            if p.is_file():
                ref = str(p)
            else:
                log(f"  ! 角色 {speaker or '旁白'} 的参考音频 {v} 不存在,该句用默认音色")
        items.append({"id": f"d{i:02d}", "text": line, "ref": ref,
                      "instruct": extra.get("instruct", "")})
    batch = ddir / "items.json"
    batch.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  CosyVoice2 合成 {len(items)} 句(模型只加载一次)…")
    t0 = time.time()
    r = subprocess.run([str(venv_py), str(cli), "--batch", str(batch), "--outdir", str(ddir)],
                       capture_output=True, text=True, encoding="utf-8")
    for l in (r.stdout or "").strip().splitlines()[-12:]:
        log("    " + l)
    if r.returncode != 0:
        for l in (r.stderr or "").strip().splitlines()[-8:]:
            log("    " + l)
        sys.exit(f"CosyVoice 合成失败(见上)。已合成的句会保留,修好后重跑即续。")
    log(f"  CosyVoice2 完成,共 {time.time() - t0:.0f}s(含模型加载)")
    return [ddir / f"d{i:02d}.wav" for i in range(len(items))]


def synth_dialogue_audio(cfg, workdir, config_path, shots, ffprobe, ffmpeg):
    """合成各镜对白音频(只合成,不排时间轴)。

    口型阶段要先拿到该镜的对白音频去驱动嘴型,而整片混音又要等镜头时长定了才知道
    每句摆在哪——所以把「合成」和「排轨」拆开:合成放镜头生成之前,排轨放拼接之前。

    返回 (lines, files):
      lines = [(shot_idx, line, speaker, extra), ...]   _collect_dialogue_lines 的结果
      files = [Path, ...]                                与 lines 一一对应
    无对白返回 ([], [])。
    """
    lines = _collect_dialogue_lines(shots)
    if not lines:
        return lines, []

    ddir = Path(workdir) / "dialogue"
    ddir.mkdir(parents=True, exist_ok=True)

    if cfg.get("tts") == "cosyvoice":
        files = _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg)
    else:
        try:
            import edge_tts
        except ImportError:
            sys.exit("对白配音需要 edge-tts:pip install edge-tts")
        voices = cfg.get("voices") or {}

        def voice_for(speaker):
            v = voices.get(speaker or "")
            return v if isinstance(v, str) and v else _default_voice(speaker)

        async def synth_all():
            files = []
            for i, (idx, line, speaker, extra) in enumerate(lines):
                mp3 = ddir / f"d{i:02d}.mp3"
                comm = edge_tts.Communicate(line, voice_for(speaker))
                with open(mp3, "wb") as f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                files.append(mp3)
            return files

        files = asyncio.run(synth_all())

    log(f"  对白 {len(files)} 句已合成")
    return lines, files


def shot_dialogue_audio(workdir, index, lines, files, ffmpeg, ffprobe):
    """取第 index 镜的对白音频(口型驱动用)。同镜多句拼成一条,句间 0.15s。

    返回 (本地 Path 或 None, 时长秒)。无对白返回 (None, 0)。
    """
    ddir = Path(workdir) / "dialogue"
    shot_files = [files[i] for i, (idx, *_r) in enumerate(lines) if idx == index]
    if not shot_files:
        return None, 0.0
    if len(shot_files) == 1:
        return shot_files[0], vid.probe_duration(shot_files[0], ffmpeg, ffprobe)
    # 多句:按顺序接龙,句间 0.15s 静音
    out = ddir / f"_shot{index:02d}_dial.wav"
    inputs, chains = [], []
    cursor_ms = 0
    for i, p in enumerate(shot_files):
        inputs += ["-i", str(p)]
        chains.append(f"[{i}]adelay={cursor_ms}|{cursor_ms}[d{i}]")
        cursor_ms += int(round(vid.probe_duration(p, ffmpeg, ffprobe) * 1000)) + 150
    labels = "".join(f"[d{i}]" for i in range(len(shot_files)))
    chains.append(f"{labels}amix=inputs={len(shot_files)}:duration=longest:normalize=0[mix]")
    vid.run([ffmpeg, "-y"] + inputs + ["-filter_complex", ";".join(chains),
                                       "-map", "[mix]", "-c:a", "pcm_s16le", str(out)], cwd=workdir)
    return out, vid.probe_duration(out, ffmpeg, ffprobe)


def build_dialogue_track(lines, files, kept_durations, kept_shot_indices, workdir, ffmpeg, ffprobe):
    """把已合成的对白音频按整片时间轴排布,混成一条对白轨。

    kept_durations / kept_shot_indices:成片**实际保留**的镜头时长和原始 shot 索引
    (按 kept 顺序)。用真实时长定位每句,别让声音溢出到下一镜的脸;没进成片的镜头不排。
    每镜内对白从镜头起点 +0.2s 开始,逐句累加(句间 0.15s)。无对白返回 None。
    """
    if not lines:
        return None
    cursor = {}
    items = []  # (整片起点秒, 音频相对路径)
    kept_start = {}                      # 原始 shot 索引 -> 在 kept 里的镜头起点
    acc = 0.0
    for ki, idx in enumerate(kept_shot_indices):
        kept_start[idx] = acc
        acc += kept_durations[ki]
    for i, (idx, line, speaker, extra) in enumerate(lines):
        path = files[i]
        dur = vid.probe_duration(path, ffmpeg, ffprobe)
        if idx not in kept_start:
            continue                     # 该镜头没进成片,它那句不排
        shot_start = kept_start[idx]
        if idx not in cursor:
            cursor[idx] = shot_start + 0.2
        start = cursor[idx]
        cursor[idx] = start + dur + 0.15
        items.append((start, Path(path).relative_to(workdir).as_posix()))

    log(f"  对白 {len(items)} 句已排轨")
    total = sum(kept_durations)
    return vid.make_dialogue_track(ffmpeg, workdir, items, "_dialogue.m4a", total=total)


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


def ticker(label):
    state = {"last": 0.0}

    def on_tick(elapsed):
        if elapsed - state["last"] >= 30:
            state["last"] = elapsed
            log(f"    {label} 进行中… {int(elapsed)}s")
    return on_tick


def _perturb_seed(graph, delta):
    """重试时把所有 seed 输入偏移 delta,绕过 ComfyUI 的 prompt 缓存。

    ComfyUI 对相同 graph(含 seed)会命中缓存秒回上次的结果——若上次产物是
    「缺 moov」的残片,不扰动 seed 的重跑会一直拿到同一个坏文件。扰动 seed 让
    graph hash 变化,强制真正重新采样。
    """
    import copy
    g = copy.deepcopy(graph)
    for node in g.values():
        inputs = node.get("inputs", {})
        if isinstance(inputs.get("seed"), int):
            inputs["seed"] += delta
    return g


def run_graph(client, graph, dest, timeout, label, ffmpeg=None):
    """提交 -> 等 -> 把产物下载到本地 + 校验 mp4 完整。返回落地的文件路径。

    VHS_VideoCombine 流式写 mp4:moov atom 在 ffmpeg 收尾时写,偶发任务已标记完成但
    ffmpeg 没正常 finalize,文件就是「有 mdat、缺 moov」的残片(本地和 ComfyUI 端都残)。
    下载后完整解码校验;残缺就扰动 seed 重新采样(绕过 ComfyUI prompt 缓存),最多重试 2 次。
    """
    if ffmpeg is None:
        ffmpeg = vid.find_ffmpeg(None)
    for attempt in range(3):
        g = graph if attempt == 0 else _perturb_seed(graph, attempt * 1000)
        if attempt:
            time.sleep(2)   # 给上一次 VHS 的 ffmpeg 收尾留点时间
        prompt_id = client.submit(g)
        entry = client.wait(prompt_id, timeout=timeout,
                            on_tick=ticker(label + (f" 重试{attempt}" if attempt else "")))
        videos = client.outputs(entry, kinds=("videos", "gifs", "images"))
        if not videos:
            raise ComfyError(f"{label} 跑完了但没有产物(SaveVideo 没输出?)")
        client.download(videos[-1], dest)
        if vid.mp4_valid(dest, ffmpeg):
            return dest
        log(f"    ! {label}: 产物缺 moov(ffmpeg 收尾没写全),扰动 seed 重跑…")
    raise ComfyError(f"{label}: 重跑 3 次产物仍残缺(缺 moov)。")


def generate_shot(client, cfg, models, index, shot, length, dest, ref_names=None,
                  first_frame=None, ffmpeg=None):
    text = (cfg.get("style", "") or "") + shot["prompt"]
    engine = cfg.get("engine", "h3")
    if ref_names and engine == "h3":
        graph = graphs.h3_reference_graph(cfg, models, text, shot.get("seed", 1000 + index), length,
                                          ref_names, f"filmkit/{cfg['title']}_shot{index:02d}")
        log(f"shot{index:02d}: 参考图生成中({engine}, {len(ref_names)} 张参考图, "
            f"{cfg['width']}x{cfg['height']}, {length} 帧)…")
    else:
        build = graphs.ltx25_graph if engine == "ltx25" else graphs.h3_graph
        if engine == "ltx25":
            graph = build(cfg, models, text, shot.get("seed", 1000 + index), length,
                          f"filmkit/{cfg['title']}_shot{index:02d}")
        else:
            # LTX-2.5 没有 first_frame 输入,首尾帧衔接只支持 h3
            graph = build(cfg, models, text, shot.get("seed", 1000 + index), length,
                          f"filmkit/{cfg['title']}_shot{index:02d}", first_frame=first_frame)
        width = graphs.snap_dim(cfg["width"], engine)
        height = graphs.snap_dim(cfg["height"], engine)
        log(f"shot{index:02d}: 生成中({engine}, {width}x{height}, {length} 帧)…")
    run_graph(client, graph, dest, cfg["timeout_generate"], f"shot{index:02d} 生成", ffmpeg=ffmpeg)


def upscale_shot(client, cfg, models, index, source, dest, ffmpeg=None):
    uploaded = client.upload(source)
    graph = graphs.seedvr2_graph(cfg, models, uploaded["name"],
                                 f"filmkit/{cfg['title']}_shot{index:02d}_up")
    log(f"shot{index:02d}: 超分中(短边 -> {cfg['upscale_res']})…")
    run_graph(client, graph, dest, cfg["timeout_upscale"], f"shot{index:02d} 超分", ffmpeg=ffmpeg)


def _mux_video_audio(ffmpeg, video, audio_src, dest, ffprobe=None):
    """把 audio_src 的音轨接到 video 上(视频流 copy)。

    口型视频只有画面没有声音,但原 gen 镜有 H3 生成的环境音(战鼓/风声/布旗),
    不接回去这个说话镜会「哑」掉。

    ⚠️ 必须把环境音 **apad 补齐到视频时长**:audio 比 video 短时若直接 copy,
    产物就是「容器声称 video 长、音频数据只有 audio 长」的撒谎容器——下游
    concat_audio / amix 会被它的声称时长卡住,成片音轨被截断(对白后半句丢失)。
    """
    vduration = vid.probe_duration(video, ffmpeg, ffprobe)
    tmp = Path(dest).with_suffix(".tmp.mp4")
    vid.run([ffmpeg, "-y", "-i", str(video), "-i", str(audio_src),
             "-filter_complex",
             f"[1:a:0?]apad=whole_dur={vduration:.3f},atrim=0:{vduration:.3f}[a]",
             "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", str(tmp)], cwd=str(Path(dest).parent))
    tmp.replace(dest)


def lips_shot(client, cfg, shot, index, gen, audio, dest, ffmpeg, ffprobe):
    """对白镜头口型:gen 视频 + 该镜对白音频 -> 嘴型跟台词的视频(保留原运镜)。

    InfiniteTalk V2V 模式:在原镜头画面上只重画嘴,运镜/构图/色调尽量保留,
    所以真人脸和拟人动物脸都通吃。输出时长由对白音频驱动(可能比 gen 长),
    跑完把 gen 的环境音接回,返回输出视频实际时长。
    dest 已存在且完好时直接复用(对白音频变了会导致时长对不上,重跑前先删掉旧片)。
    """
    if dest.is_file() and vid.mp4_valid(dest, ffmpeg):
        log(f"shot{index:02d}: 口型片已存在,复用 {dest.name}")
        return vid.probe_duration(dest, ffmpeg, ffprobe)
    up_gen = client.upload(gen)
    up_aud = client.upload(audio)
    graph, _ = graphs.infinitetalk_lips_graph(
        cfg, up_gen["name"], up_aud["name"],
        int(shot.get("seed", 1000 + index)),
        f"filmkit/{cfg['title']}_shot{index:02d}_lips", cfg["fps"])
    log(f"shot{index:02d}: 口型中(InfiniteTalk V2V, 对白驱动嘴型, 保留运镜)…")
    raw = dest.with_name(dest.name + ".raw.mp4")
    run_graph(client, graph, raw, cfg.get("timeout_lips", 3600), f"shot{index:02d} 口型",
              ffmpeg=ffmpeg)
    _mux_video_audio(ffmpeg, raw, gen, dest)
    raw.unlink(missing_ok=True)
    return vid.probe_duration(dest, ffmpeg, ffprobe)


def refresh_link_frame(client, ffmpeg, workdir, title, index, gen, force=False):
    """从本镜 gen 抽尾帧、上传 ComfyUI,返回文件名给下一镜 first_frame 用。失败返回 None。"""
    if not (gen.is_file() and gen.stat().st_size > MIN_BYTES):
        return None
    lastframe = workdir / "video" / f"{title}_shot{index:02d}_lastframe.png"
    try:
        if not lastframe.is_file() or force:
            vid.extract_last_frame(ffmpeg, gen, lastframe)
        name = client.upload(lastframe)["name"]
        log(f"  尾帧已上传:{name}(喂给下一镜 first_frame)")
        return name
    except (vid.FFmpegError, ComfyError) as e:
        log(f"  ! shot{index:02d} 抽尾帧失败,下一镜不与它衔接 —— {e}")
        return None


def assemble(cfg, workdir, ffmpeg, ffprobe, segments, durations, subtitles,
             dialogue_track=None):
    """拼接 + 混音 + 烧字幕。segments 是相对 workdir 的路径。"""
    total = sum(durations)
    style = cfg.get("subtitle_style") or (
        f"FontName={vid.default_font()},FontSize=24,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&HDD000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=45")

    subtitle_filter = None
    if subtitles:
        srt_name = f"{cfg['title']}.srt"   # 留着,想单独发字幕文件时能直接用
        vid.write_srt(workdir / srt_name, subtitles)
        subtitle_filter = vid.build_subtitle_filter(srt_name, style, cfg.get("fontsdir"))

    log(f"拼接 {len(segments)} 镜({total:.1f}s)…")
    vid.concat_video(ffmpeg, workdir, segments, "_cat.mp4")

    mode = cfg.get("audio_mode", "mix")
    native = None
    if mode in ("mix", "native"):
        native = vid.concat_audio(ffmpeg, workdir, segments, durations, "_cat_audio.m4a", ffprobe)
        if native:
            log("  原生音效已提取")
    bgm = cfg.get("bgm") if mode in ("mix", "bgm") else None
    if bgm and not Path(bgm).is_file():
        log(f"  ! 找不到 BGM {bgm},跳过")
        bgm = None

    out_name = f"{cfg['title']}_final.mp4"
    # 有对白时把原生音效压低(给人声让位);没对白时原生音效就是主音,保持原声。
    native_volume = cfg.get("native_volume", 0.6) if dialogue_track else 1.0
    out = vid.finalize(ffmpeg, workdir, "_cat.mp4", out_name,
                       subtitle_filter=subtitle_filter, native_audio=native, bgm=bgm,
                       dialogue_audio=dialogue_track,
                       bgm_volume=cfg.get("bgm_volume", 0.35),
                       native_volume=native_volume,
                       fade_out=cfg.get("fade_out", 2.5),
                       total=total, crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"),
                       threads=int(cfg.get("encode_threads", 1)))
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.m4a", "_dialogue.m4a"]
                + [f"_a{i:02d}.wav" for i in range(len(segments))])
    return out


def main():
    parser = argparse.ArgumentParser(description="H3 + SeedVR2 一键出片(全程走 ComfyUI API)")
    parser.add_argument("config", help="分镜配置 yaml")
    parser.add_argument("--host", help="ComfyUI 地址,默认自动找本机 8188/8189/8000(也可用 $COMFY_HOST)")
    parser.add_argument("--workdir", help="产物目录,默认 films/<title>")
    parser.add_argument("--shots", help="只跑指定镜号,如 1,3-5")
    parser.add_argument("--no-upscale", action="store_true", help="跳过超分,直接拿生成片拼")
    parser.add_argument("--force", action="store_true", help="已有产物也重跑")
    parser.add_argument("--check", action="store_true", help="只做连通性/权重/ffmpeg 预检,不出片")
    args = parser.parse_args()

    cfg = load_config(args.config)
    do_upscale = bool(cfg.get("upscale", True)) and not args.no_upscale
    do_lips = bool(cfg.get("lip_sync")) and any(s.get("dialogue") for s in cfg["shots"])

    log(f"=== {cfg['title']} ({len(cfg['shots'])} 镜) ===")
    try:
        client = ComfyClient.discover(args.host)
    except ComfyError as e:
        sys.exit(str(e))
    total_vram, free_vram = banner(client)
    try:
        models, ffmpeg, ffprobe = preflight(client, cfg, do_upscale, do_lips)
    except (ComfyError, graphs.ModelMissing, vid.FFmpegError) as e:
        sys.exit(str(e))

    # 量化权重常驻约 19.5G(编码器和扩散是先后加载的,不同时占)。真正卡人的是**空闲**显存:
    # ComfyUI 会缓着上次跑图的模型,不放掉的话 24G 卡看着就没地方了。
    if total_vram and total_vram < 22:
        log(f"  ! 显存只有 {total_vram:.0f}G,量化扩散权重常驻就要 ~20G(H3 19.5G / LTX-2.5 21G),基本跑不动 —— "
            "先降 width/height/length 用 --shots 1 试一镜。")
    elif free_vram and total_vram and free_vram < total_vram * 0.5:
        log(f"  空闲显存只有 {free_vram:.1f}G / {total_vram:.1f}G,先让 ComfyUI 卸掉缓存的模型…")
        log("    " + ("已释放" if client.free() else "释放失败,继续试"))
    if cfg.get("engine", "h3") == "h3" and cfg["width"] * cfg["height"] * cfg["length"] > 1344 * 768 * 158:
        log("  ! 分辨率×帧数超过实测上限(1344x768 / 158 帧 @48G),留意 OOM。")

    if args.check:
        log("=== 预检通过 ===")
        return

    workdir = Path(args.workdir or cfg.get("workdir") or Path("films") / cfg["title"]).resolve()
    (workdir / "video").mkdir(parents=True, exist_ok=True)
    (workdir / "up").mkdir(parents=True, exist_ok=True)

    # 角色参考图:一次性上传到 ComfyUI input 目录,之后每镜 LoadImage 复用
    ref_names = None
    if cfg.get("reference_images"):
        local_refs = load_reference_images(cfg, args.config)
        ref_names = []
        for path, label in local_refs:
            name = client.upload(path)["name"]
            ref_names.append(name)
            log(f"  参考图 {name}{'(' + label + ')' if label else ''}")
        log(f"  ! 每镜 prompt 里用 <Picture N> 引用第 N 张参考图,让画面里的角色「认脸」")

    shots = cfg["shots"]
    wanted = parse_shot_filter(args.shots, len(shots))
    lengths = [graphs.snap_len(s.get("length", cfg["length"]), cfg.get("engine", "h3"))
               for s in shots]
    planned_durations = [length / cfg["fps"] for length in lengths]

    def ready(path):
        return path.is_file() and path.stat().st_size > MIN_BYTES

    def shot_duration(path):
        """口型镜的时长由对白音频驱动(≠ length/fps),一律探真实文件时长,别让音画错位。"""
        return vid.probe_duration(path, ffmpeg, ffprobe) if ready(path) else 0.0

    link_frames = bool(cfg.get("link_frames")) and not ref_names
    if cfg.get("link_frames") and ref_names:
        log("  ! link_frames 与 reference_images 同开时参考图优先,首尾帧衔接已禁用")

    # 对白音频先合成(口型阶段要用它驱动嘴型;合成完也知道每句时长)。整片混音放在拼接前。
    dial_lines, dial_files = synth_dialogue_audio(cfg, workdir, args.config, shots, ffprobe, ffmpeg)
    actual_dur = [0.0] * len(shots)

    def is_lip(shot):
        return do_lips and bool(shot.get("dialogue"))

    prev_first = None   # 上一镜尾帧在 ComfyUI input 里的文件名,喂给下一镜 first_frame
    stage = None
    for index, shot in enumerate(shots, 1):
        if index not in wanted:
            continue
        gen = workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4"
        lips = workdir / "video" / f"{cfg['title']}_shot{index:02d}_lips.mp4"
        up = workdir / "up" / f"{cfg['title']}_shot{index:02d}_up.mp4"
        lip = is_lip(shot)
        # 该镜最终画面:超分 > 口型 > 原始生成(口型镜若再超分,超分的是口型片)
        source_for_up = lips if lip else gen
        target = up if do_upscale else (lips if lip else gen)
        if ready(target) and not args.force:
            log(f"shot{index:02d}: 已有产物,跳过")
            actual_dur[index - 1] = shot_duration(target)
            if link_frames:
                prev_first = refresh_link_frame(client, ffmpeg, workdir, cfg["title"],
                                                index, gen) or prev_first
            continue
        try:
            if not ready(gen) or args.force:
                if stage and stage != "generate" and cfg.get("free_vram_between_stages"):
                    client.free()
                stage = "generate"
                generate_shot(client, cfg, models, index, shot, lengths[index - 1], gen,
                              ref_names=ref_names, first_frame=prev_first, ffmpeg=ffmpeg)
            if lip:
                if stage and stage != "lips" and cfg.get("free_vram_between_stages"):
                    client.free()   # 单卡:先把 H3 的 20G 卸掉再上 Wan2.1-14B
                stage = "lips"
                lip_audio, _ = shot_dialogue_audio(workdir, index, dial_lines, dial_files,
                                                   ffmpeg, ffprobe)
                if lip_audio:
                    lips_shot(client, cfg, shot, index, gen, lip_audio, lips, ffmpeg, ffprobe)
                else:
                    log(f"  ! shot{index:02d} 取不到对白音频,跳过口型,用原 gen")
                    lip = False
                    source_for_up = gen
                    target = up if do_upscale else gen
            if do_upscale:
                if stage and stage != "upscale" and cfg.get("free_vram_between_stages"):
                    client.free()
                stage = "upscale"
                upscale_shot(client, cfg, models, index, source_for_up, up, ffmpeg=ffmpeg)
            actual_dur[index - 1] = shot_duration(target)
            log(f"shot{index:02d}: 完成 -> {target.name}({actual_dur[index - 1]:.2f}s)")
            if link_frames:
                prev_first = refresh_link_frame(client, ffmpeg, workdir, cfg["title"],
                                                index, gen, force=args.force)
        except ComfyError as e:
            log(f"shot{index:02d}: 失败,跳过 —— {e}")
        except KeyboardInterrupt:
            client.interrupt()
            sys.exit("\n已中断(ComfyUI 队列也已通知取消)。重跑会从断点接着来。")

    segments, kept_durations, kept_shot_indices, subtitles, clock = [], [], [], [], 0.0
    for index, shot in enumerate(shots, 1):
        gen = workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4"
        lips = workdir / "video" / f"{cfg['title']}_shot{index:02d}_lips.mp4"
        up = workdir / "up" / f"{cfg['title']}_shot{index:02d}_up.mp4"
        lip = is_lip(shot)
        path = up if do_upscale else (lips if lip else gen)
        if not ready(path):
            continue
        dur = actual_dur[index - 1] or vid.probe_duration(path, ffmpeg, ffprobe)
        segments.append(path.relative_to(workdir).as_posix())
        kept_durations.append(dur)
        kept_shot_indices.append(index)
        sub = shot.get("subtitle") or _dialogue_subtitle_text(shot)
        if sub:
            subtitles.append((clock + 0.1, clock + dur - 0.1, sub))
        clock += dur

    if not segments:
        sys.exit("没有可拼接的片段。")
    if len(segments) < len(shots):
        log(f"  ! 只有 {len(segments)}/{len(shots)} 镜可用,先出个残片;补跑缺的镜后再跑一次即可。")

    # 对白混音:用各镜**实际**时长定位每句,别让声音溢出到下一镜的脸
    dialogue_track = None
    if dial_lines:
        dialogue_track = build_dialogue_track(dial_lines, dial_files, kept_durations,
                                              kept_shot_indices, workdir, ffmpeg, ffprobe)

    try:
        out = assemble(cfg, workdir, ffmpeg, ffprobe, segments, kept_durations, subtitles,
                       dialogue_track=dialogue_track)
    except vid.FFmpegError as e:
        sys.exit(str(e))
    log(f"成片 -> {out}  ({out.stat().st_size // 1024 // 1024}M)")
    log("=== 完成 ===")


if __name__ == "__main__":
    main()
