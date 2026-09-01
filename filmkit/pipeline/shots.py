"""filmkit pipeline: shots 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import video as vid
from ..comfy import ComfyClient, ComfyError
from pathlib import Path
import copy
import time
from .common import log, MIN_BYTES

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


