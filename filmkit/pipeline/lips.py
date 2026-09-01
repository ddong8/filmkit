"""filmkit pipeline: lips 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import video as vid
from .shots import run_graph
from pathlib import Path
from .common import log, MIN_BYTES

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


