"""filmkit pipeline: assemble 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from pathlib import Path
from .common import log, MIN_BYTES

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

    # 转场:切点做淡出/淡入(不改总时长,所以字幕和音轨时间轴不用动)
    transition = vid.build_transition_filter(
        durations, cfg.get("transition", "none"), float(cfg.get("transition_duration", 0.4)))
    if transition:
        log(f"  转场:{cfg.get('transition')} {cfg.get('transition_duration', 0.4)}s(镜间淡化)")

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
                       threads=int(cfg.get("encode_threads", 1)),
                       transition_filter=transition)
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.m4a", "_dialogue.m4a"]
                + [f"_a{i:02d}.wav" for i in range(len(segments))])
    return out


