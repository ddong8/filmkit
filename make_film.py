#!/usr/bin/env python3
"""配置驱动的一键出片:make_film.py <config.yaml>

流程:[每镜] H3 生成 -> SeedVR2 超分(都在 ComfyUI 里跑) -> 拼接 + 混音 + 烧字幕 -> 成片

编排器是个纯 HTTP 客户端:只跟 ComfyUI 的 API 说话,不碰它的文件系统、不 shell 到本地路径,
所以 Windows / Linux / macOS 都能跑,ComfyUI 在本机还是局域网另一台机器也都一样
(--host http://192.168.1.50:8188)。

断点续跑:产物已存在就跳过;单镜失败不影响其它,重跑即补。
"""
import argparse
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
    "audio_mode": "mix", "bgm_volume": 0.35, "fade_out": 2.5,
    "crf": 18, "preset": "medium",
    "encode_threads": 1,        # x264 多线程在高分辨率下会段错误,默认单线程。见 video.py 注释
    "free_vram_between_stages": True,
    "timeout_generate": 3600, "timeout_upscale": 5400,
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


def preflight(client, cfg, do_upscale):
    """节点、权重、ffmpeg 一次性查清楚,别跑到第三镜才发现缺东西。"""
    engine = cfg.get("engine", "h3")
    if engine not in graphs.ENGINE_NODES:
        raise SystemExit(f"engine 只能是 {' / '.join(graphs.ENGINE_NODES)},配置里写的是 {engine!r}。")
    needed = list(graphs.ENGINE_NODES[engine]) + (list(graphs.UPSCALE_NODES) if do_upscale else [])
    missing = [n for n in dict.fromkeys(needed) if not client.has_node(n)]
    if missing:
        raise SystemExit(
            "ComfyUI 缺这些节点:" + ", ".join(missing)
            + "\n  H3 / LTX-2.5 / SeedVR2 都是 ComfyUI 内置的(H3 需 >=0.30,SeedVR2 和 LTX-2.5 需 >=0.33),升级 ComfyUI 即可。")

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
    ffmpeg = vid.find_ffmpeg(cfg.get("ffmpeg"))
    ffprobe = vid.find_ffprobe(ffmpeg)
    log(f"  ffmpeg: {ffmpeg}" + ("" if ffprobe else "  (没有 ffprobe,用 ffmpeg 探流,不影响)"))
    return models, ffmpeg, ffprobe


def ticker(label):
    state = {"last": 0.0}

    def on_tick(elapsed):
        if elapsed - state["last"] >= 30:
            state["last"] = elapsed
            log(f"    {label} 进行中… {int(elapsed)}s")
    return on_tick


def run_graph(client, graph, dest, timeout, label):
    """提交 -> 等 -> 把产物下载到本地。返回落地的文件路径。"""
    prompt_id = client.submit(graph)
    entry = client.wait(prompt_id, timeout=timeout, on_tick=ticker(label))
    videos = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not videos:
        raise ComfyError(f"{label} 跑完了但没有产物(SaveVideo 没输出?)")
    return client.download(videos[-1], dest)


def generate_shot(client, cfg, models, index, shot, length, dest):
    text = (cfg.get("style", "") or "") + shot["prompt"]
    engine = cfg.get("engine", "h3")
    build = graphs.ltx25_graph if engine == "ltx25" else graphs.h3_graph
    graph = build(cfg, models, text, shot.get("seed", 1000 + index), length,
                  f"filmkit/{cfg['title']}_shot{index:02d}")
    width = graphs.snap_dim(cfg["width"], engine)
    height = graphs.snap_dim(cfg["height"], engine)
    log(f"shot{index:02d}: 生成中({engine}, {width}x{height}, {length} 帧)…")
    run_graph(client, graph, dest, cfg["timeout_generate"], f"shot{index:02d} 生成")


def upscale_shot(client, cfg, models, index, source, dest):
    uploaded = client.upload(source)
    graph = graphs.seedvr2_graph(cfg, models, uploaded["name"],
                                 f"filmkit/{cfg['title']}_shot{index:02d}_up")
    log(f"shot{index:02d}: 超分中(短边 -> {cfg['upscale_res']})…")
    run_graph(client, graph, dest, cfg["timeout_upscale"], f"shot{index:02d} 超分")


def assemble(cfg, workdir, ffmpeg, ffprobe, segments, durations, subtitles):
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
    out = vid.finalize(ffmpeg, workdir, "_cat.mp4", out_name,
                       subtitle_filter=subtitle_filter, native_audio=native, bgm=bgm,
                       bgm_volume=cfg.get("bgm_volume", 0.35), fade_out=cfg.get("fade_out", 2.5),
                       total=total, crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"),
                       threads=int(cfg.get("encode_threads", 1)))
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.m4a"]
                + [f"_a{i:02d}.m4a" for i in range(len(segments))])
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

    log(f"=== {cfg['title']} ({len(cfg['shots'])} 镜) ===")
    try:
        client = ComfyClient.discover(args.host)
    except ComfyError as e:
        sys.exit(str(e))
    total_vram, free_vram = banner(client)
    try:
        models, ffmpeg, ffprobe = preflight(client, cfg, do_upscale)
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

    shots = cfg["shots"]
    wanted = parse_shot_filter(args.shots, len(shots))
    lengths = [graphs.snap_len(s.get("length", cfg["length"]), cfg.get("engine", "h3"))
               for s in shots]
    durations = [length / cfg["fps"] for length in lengths]

    def ready(path):
        return path.is_file() and path.stat().st_size > MIN_BYTES

    stage = None
    for index, shot in enumerate(shots, 1):
        if index not in wanted:
            continue
        gen = workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4"
        up = workdir / "up" / f"{cfg['title']}_shot{index:02d}_up.mp4"
        target = up if do_upscale else gen
        if ready(target) and not args.force:
            log(f"shot{index:02d}: 已有产物,跳过")
            continue
        try:
            if not ready(gen) or args.force:
                if stage == "upscale" and cfg.get("free_vram_between_stages"):
                    client.free()
                stage = "generate"
                generate_shot(client, cfg, models, index, shot, lengths[index - 1], gen)
            if do_upscale:
                if stage == "generate" and cfg.get("free_vram_between_stages"):
                    client.free()   # 单卡:先把 H3 的 20G 卸掉再上 SeedVR2
                stage = "upscale"
                upscale_shot(client, cfg, models, index, gen, up)
            log(f"shot{index:02d}: 完成 -> {target.name}")
        except ComfyError as e:
            log(f"shot{index:02d}: 失败,跳过 —— {e}")
        except KeyboardInterrupt:
            client.interrupt()
            sys.exit("\n已中断(ComfyUI 队列也已通知取消)。重跑会从断点接着来。")

    segments, kept_durations, subtitles, clock = [], [], [], 0.0
    for index, shot in enumerate(shots, 1):
        path = workdir / ("up" if do_upscale else "video") / (
            f"{cfg['title']}_shot{index:02d}_{'up' if do_upscale else 'gen'}.mp4")
        if not ready(path):
            continue
        segments.append(path.relative_to(workdir).as_posix())
        kept_durations.append(durations[index - 1])
        if shot.get("subtitle"):
            subtitles.append((clock + 0.1, clock + durations[index - 1] - 0.1, shot["subtitle"]))
        clock += durations[index - 1]

    if not segments:
        sys.exit("没有可拼接的片段。")
    if len(segments) < len(shots):
        log(f"  ! 只有 {len(segments)}/{len(shots)} 镜可用,先出个残片;补跑缺的镜后再跑一次即可。")

    try:
        out = assemble(cfg, workdir, ffmpeg, ffprobe, segments, kept_durations, subtitles)
    except vid.FFmpegError as e:
        sys.exit(str(e))
    log(f"成片 -> {out}  ({out.stat().st_size // 1024 // 1024}M)")
    log("=== 完成 ===")


if __name__ == "__main__":
    main()
