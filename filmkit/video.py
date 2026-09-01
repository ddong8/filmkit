"""出片阶段:ffmpeg 拼接 + 原生音效/BGM 混音 + 烧中文字幕。跨平台。

Windows 的坑集中在两处,这里统一绕开:
  * 所有 ffmpeg 调用都用参数列表(不经 shell),cwd 设成 workdir、路径一律用相对名 ——
    这样 `subtitles=` 滤镜和 concat 列表都不用处理盘符冒号转义。
  * 字体按平台给默认值(Windows 微软雅黑 / macOS 苹方 / Linux Noto CJK)。
"""
import platform
import shutil
import subprocess
from pathlib import Path

FFMPEG_HINTS = {
    "Windows": "winget install Gyan.FFmpeg  (或 scoop install ffmpeg)",
    "Darwin": "brew install ffmpeg",
    "Linux": "apt install ffmpeg  /  dnf install ffmpeg",
}
COMMON_FFMPEG_DIRS = ["/usr/local/bin", "/usr/bin", "/opt/homebrew/bin", "/snap/bin"]

DEFAULT_FONTS = {"Windows": "Microsoft YaHei", "Darwin": "PingFang SC"}
DEFAULT_FONT = "Noto Sans CJK SC"


class FFmpegError(RuntimeError):
    pass


def default_font():
    return DEFAULT_FONTS.get(platform.system(), DEFAULT_FONT)


def find_ffmpeg(explicit=None):
    for candidate in [explicit, "ffmpeg"]:
        if not candidate:
            continue
        found = shutil.which(candidate) or (candidate if Path(candidate).is_file() else None)
        if found:
            return found
    for directory in COMMON_FFMPEG_DIRS:
        candidate = Path(directory) / "ffmpeg"
        if candidate.is_file():
            return str(candidate)
    raise FFmpegError("找不到 ffmpeg。装一个:" + FFMPEG_HINTS.get(platform.system(), "见 ffmpeg.org")
                      + "\n或在配置里写 ffmpeg: /路径/到/ffmpeg")


def find_ffprobe(ffmpeg_path):
    sibling = Path(ffmpeg_path).with_name("ffprobe" + Path(ffmpeg_path).suffix)
    if sibling.is_file():
        return str(sibling)
    return shutil.which("ffprobe")


def run(args, cwd=None, timeout=None):
    proc = subprocess.run([str(a) for a in args], cwd=str(cwd) if cwd else None,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or "").strip().splitlines()[-15:])
        raise FFmpegError(f"ffmpeg 失败({proc.returncode}):\n{tail}")
    return proc


def has_audio(path, ffmpeg, ffprobe=None):
    """有 ffprobe 用 ffprobe,没有就从 `ffmpeg -i` 的 stderr 里认 —— 有些精简环境只装了 ffmpeg。"""
    if ffprobe:
        proc = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a",
                               "-show_entries", "stream=codec_type", "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True, errors="replace")
        return "audio" in (proc.stdout or "")
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, errors="replace")
    return "Audio:" in (proc.stderr or "")


def probe_duration(path, ffmpeg, ffprobe=None):
    """读媒体时长(秒)。有 ffprobe 用它,没有就解析 `ffmpeg -i` 的 Duration 行。"""
    if ffprobe:
        proc = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                               "-of", "csv=p=0", str(path)],
                              capture_output=True, text=True, errors="replace")
        try:
            return float((proc.stdout or "").strip())
        except ValueError:
            return 0.0
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, errors="replace")
    for line in (proc.stderr or "").splitlines():
        if "Duration:" in line:
            hms = line.split("Duration:")[1].split(",")[0].strip()
            parts = [float(x) for x in hms.split(":")]
            while len(parts) < 3:
                parts.insert(0, 0.0)
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return 0.0


def mp4_valid(path, ffmpeg, ffprobe=None):
    """mp4 是否完整可解码(有 moov atom)。

    VHS_VideoCombine 用 ffmpeg 流式写 mp4:moov atom 在文件**末尾**写,若 ffmpeg
    收尾没完成(任务却已标记完成),文件就是「有 mdat、缺 moov」的残片。ComfyUI 端
    和 download 之后都要验一下,避免拿残片去拼。
    """
    if not Path(path).is_file():
        return False
    cmd = [ffmpeg, "-v", "error", "-i", str(path), "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=120)
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def srt_timestamp(seconds):
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(path, entries):
    """entries: [(start, end, text)],text 里的 \\n 就是换行。"""
    lines = []
    for index, (start, end, text) in enumerate(entries, 1):
        lines.append(f"{index}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{text}\n")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def escape_filter_path(path):
    """滤镜参数里的路径:反斜杠转正斜杠,再转义冒号和单引号(Windows 盘符必须这么处理)。"""
    return str(path).replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def build_subtitle_filter(srt_name, style, fontsdir=None):
    parts = [f"subtitles={escape_filter_path(srt_name)}"]
    if fontsdir:
        parts.append(f"fontsdir={escape_filter_path(fontsdir)}")
    if style:
        parts.append("force_style='" + style.replace("'", "") + "'")
    return ":".join(parts)


def extract_last_frame(ffmpeg, src, dst):
    """抽视频**最后一帧**存成图片,给下一镜当 first_frame(link_frames 衔接)。

    用 -sseof 从片尾往前定位,只解码尾部,快。src/dst 相对调用方 cwd 解析。
    失败抛 FFmpegError。
    """
    run([ffmpeg, "-y", "-sseof", "-0.1", "-i", str(src),
         "-update", "1", "-frames:v", "1", "-q:v", "2", str(dst)],
        cwd=Path(src).parent)
    return dst


def make_dialogue_track(ffmpeg, workdir, items, out_name, total=None):
    """把每句已合成的台词音频按时间轴摆到整轨上,混成一条 dialogue 音轨。

    items: [(start_seconds, wav_relpath), ...] —— start 是该句在**整片**里的起点。
    实现:每句 adelay 到对应毫秒再 amix(normalize=0 不压人声)。
    注意:**不要 apad** —— adelay 后各句是有限长,amix=longest 自然有限;
    apad 会把混音补成无限长,DTS 溢出 int64、ffmpeg 无限写入。
    total 给的话再加 -t 硬切兜底。无内容返回 None。
    """
    if not items:
        return None
    workdir = Path(workdir)
    inputs = []
    chains = []
    for i, (start, wav) in enumerate(items):
        inputs += ["-i", wav]
        ms = max(0, int(round(start * 1000)))
        chains.append(f"[{i}]adelay={ms}|{ms}[d{i}]")
    labels = "".join(f"[d{i}]" for i in range(len(items)))
    chains.append(f"{labels}amix=inputs={len(items)}:duration=longest:normalize=0[mix]")
    args = [ffmpeg, "-y"] + inputs + ["-filter_complex", ";".join(chains),
                                      "-map", "[mix]", "-c:a", "aac", "-b:a", "192k"]
    if total:
        args += ["-t", f"{float(total):.3f}"]
    args.append(out_name)
    run(args, cwd=workdir)
    return out_name


def write_concat_list(workdir, segments, list_name):
    """concat demuxer 的列表文件。路径相对**列表文件所在目录**解析,所以写相对名最稳。"""
    (Path(workdir) / list_name).write_text(
        "".join(f"file '{Path(s).as_posix()}'\n" for s in segments), encoding="utf-8")
    return list_name


def concat_video(ffmpeg, workdir, segments, out_name):
    """按 concat demuxer 拼视频轨。"""
    list_name = write_concat_list(workdir, segments, "_list.txt")
    run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", list_name,
         "-an", "-c:v", "copy", "-movflags", "+faststart", out_name], cwd=workdir)
    return list_name


def concat_audio(ffmpeg, workdir, segments, durations, out_name, ffprobe=None):
    """拼原生音轨。每段先解码重写成**诚实的 PCM wav**(不足视频时长的补齐静音),
    再拼接。返回 out_name 或 None。

    为什么不能直接 concat m4a:口型片这类「容器时长=视频长、音频数据更短」的
    撒谎容器,concat 出来仍是声称长/数据短的脏轨,下游 amix 会被卡死在它的
    声称时长(实测成片音轨被截断、对白后半句丢失)。解码+apad 到 durations[i]
    后每段时长诚实,拼接才可靠。
    """
    workdir = Path(workdir)
    flags = [has_audio(workdir / s, ffmpeg, ffprobe) for s in segments]
    if not any(flags):
        return None
    pieces = []
    for index, (segment, duration, ok) in enumerate(zip(segments, durations, flags)):
        piece = f"_a{index:02d}.wav"
        args = [ffmpeg, "-y"]
        if ok:
            args += ["-i", segment, "-vn",
                     "-af", f"apad=whole_dur={duration:.3f},atrim=0:{duration:.3f}"]
        else:
            args += ["-f", "lavfi", "-t", f"{duration:.3f}",
                     "-i", "anullsrc=channel_layout=stereo:sample_rate=32000"]
        args += ["-ar", "32000", "-ac", "2", "-c:a", "pcm_s16le", piece]
        run(args, cwd=workdir)
        pieces.append(piece)
    (workdir / "_alist.txt").write_text("".join(f"file '{p}'\n" for p in pieces), encoding="utf-8")
    run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", "_alist.txt",
         "-c:a", "aac", "-b:a", "192k", out_name], cwd=workdir)
    return out_name


def build_transition_filter(durations, kind="fade", dur=0.4):
    """镜与镜之间的转场。返回可串进 -filter_complex 的滤镜串,没有转场时返回 None。

    为什么是「淡出到黑再淡入」而不是交叉溶解(xfade):
    交叉溶解让相邻两镜重叠 dur 秒,**总时长会缩短 (N-1)*dur** —— 而字幕时间轴和原生
    音轨都是按累计时长预先算好的,一缩短就全体错位,得重算整条时间轴。淡出/淡入不改
    时长,字幕和音轨一点都不用动;而且转黑本来就是漫剧分场最常用的转场。

    dur 是**单侧**时长:上一镜末尾淡出 dur、下一镜开头淡入 dur。首镜不淡入、末镜不淡出
    (片尾淡出交给 finalize 的 fade_out 统一处理,免得叠两次)。
    """
    if kind in (None, "none", "cut") or len(durations) < 2 or dur <= 0:
        return None
    parts = []
    clock = 0.0
    for i, d in enumerate(durations):
        if d <= 0:
            continue
        # 转场比镜头本身还长就按镜头的三分之一缩,避免整镜都在淡
        step = min(dur, d / 3.0)
        if i > 0:
            parts.append(f"fade=t=in:st={clock:.3f}:d={step:.3f}")
        if i < len(durations) - 1:
            parts.append(f"fade=t=out:st={clock + d - step:.3f}:d={step:.3f}")
        clock += d
    return ",".join(parts) if parts else None

def finalize(ffmpeg, workdir, video_name, out_name, *, subtitle_filter=None, native_audio=None,
             bgm=None, dialogue_audio=None, bgm_volume=0.35, native_volume=0.6,
             fade_out=2.5, total=None, crf=18, preset="medium", threads=1,
             transition_filter=None):
    """最后一道:烧字幕 + 混音 + h264/faststart。

    三层音频(按重要性):对白/人声(1.0)> 原生音效(native_volume,默认 0.6)> BGM(bgm_volume)。
    对白轨是逐句 adelay 拼好的完整人声轨,apad 补满、不参与淡出;BGM 用 apad 补到片长,
    短 BGM 不会把片子截断(-shortest 的老坑)。
    """
    args = [ffmpeg, "-y", "-i", video_name]
    audio_inputs = []
    if bgm:
        args += ["-i", str(bgm)]
        audio_inputs.append(("bgm", len(audio_inputs) + 1))
    if native_audio:
        args += ["-i", native_audio]
        audio_inputs.append(("native", len(audio_inputs) + 1))
    if dialogue_audio:
        args += ["-i", dialogue_audio]
        audio_inputs.append(("dialogue", len(audio_inputs) + 1))

    chains, video_label = [], "0:v"
    # 转场在前、字幕在后:字幕不该跟着画面一起淡掉(淡入淡出是画面的转场,
    # 字幕自己有起止时间)。串成一条链 [0:v]转场,字幕[v]。
    vchain = ",".join(x for x in (transition_filter, subtitle_filter) if x)
    if vchain:
        chains.append(f"[0:v]{vchain}[v]")
        video_label = "[v]"

    audio_label = None
    fade_start = max(0.0, (total or 0) - fade_out) if total else None
    labels = []
    for kind, index in audio_inputs:
        if kind == "bgm":
            chain = f"[{index}:a]volume={bgm_volume}"
            if fade_start is not None:
                chain += f",afade=t=out:st={fade_start:.3f}:d={fade_out}"
            chain += ",apad[bg]"
            chains.append(chain)
            labels.append("[bg]")
        elif kind == "native":
            chains.append(f"[{index}:a]volume={native_volume}[na]")
            labels.append("[na]")
        else:  # dialogue:人声最大,不淡出(长度由 -t total 兜底,无需 apad)
            chains.append(f"[{index}:a]volume=1.0[dl]")
            labels.append("[dl]")
    if labels:
        chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0[a]")
        audio_label = "[a]"

    if chains:
        args += ["-filter_complex", ";".join(chains)]
    args += ["-map", video_label]
    if audio_label:
        args += ["-map", audio_label]
        args += ["-c:a", "aac", "-b:a", "192k"]
    else:
        args += ["-an"]
    # apad 会把人声/BGM 补成无限长,必须用 -t 把成片硬切到总时长,否则输出无限长。
    if total:
        args += ["-t", f"{float(total):.3f}"]
    # -threads 默认 1:x264 多线程在高分辨率下会段错误(0xc0000005)。同一台机器上
    # PyAV 自带的 libx264 和 WinGet 装的 ffmpeg 两个独立构建都复现:1890x1080 多线程
    # 必崩、单线程 5/5 通过,1344x768 多线程则正常 —— 是线程竞态,与具体构建无关。
    # 代价是慢(2520x1440 约 10 分钟/40 秒片)。机器没这毛病就在配置里调大 encode_threads。
    args += ["-c:v", "libx264", "-crf", str(crf), "-preset", preset,
             "-threads", str(threads), "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", out_name]
    run(args, cwd=workdir)
    return Path(workdir) / out_name


def split_by_frames(ffmpeg, src, workdir, prefix, seg_frames, fps, crf=12, threads=1):
    """把视频按帧数切成若干段(只切画面,丢音轨),返回相对 workdir 的段文件名列表。

    为什么要切:超分的 VAEDecodeTiled 虽然分块解码,最后仍要把整段结果拼成一个
    **连续张量**搬到 CPU,大小只由「总帧数 x 目标分辨率」决定,分块救不了。实测
    481 帧超到 1080 需要 11.13 GB 连续内存,32G 机器直接 DefaultCPUAllocator 失败。
    切成 ~121 帧一段后峰值降到四分之一。

    ⚠ 段里**必须保留音轨**:超分图开 keep_native_audio 时,CreateVideo 的 audio 输入
    接的是 GetVideoComponents 的音频槽 —— 输入没音轨,这个槽是空的,写出来的 mp4 就是
    残片(表现为"缺 moov",而且重试多少次都一样,因为输入没变)。这是实测踩出来的:
    最初版本图省事切段时加了 -an,结果第 1 段连跑 3 次全残。

    段内音频用 aac 重编码;拼完之后再从原片**整体**接回音轨(见 mux_audio_from),
    所以最终成片的音频全程没有被切过,不会在接缝处爆音。

    crf 12 是近乎无损:这些段是喂给超分模型的中间产物,压缩痕迹会被它放大,
    所以宁可文件大一点。
    """
    # 输入在 workdir 之外,必须用绝对路径:run() 是 cwd=workdir 跑的,相对路径会找不到。
    # (盘符冒号只在 subtitles= 滤镜里是问题,-i 的参数不受影响)
    src = Path(src).resolve()
    total = int(round(probe_duration(src, ffmpeg) * fps))
    names = []
    for i, start in enumerate(range(0, total, seg_frames)):
        n = min(seg_frames, total - start)
        if n <= 0:
            break
        name = f"{prefix}_seg{i:02d}.mp4"
        run([ffmpeg, "-y", "-v", "error",
             "-ss", f"{start / fps:.6f}", "-i", str(src),
             "-frames:v", str(n),
             "-c:v", "libx264", "-crf", str(crf), "-preset", "veryfast",
             "-c:a", "aac", "-b:a", "192k",
             "-threads", str(threads), "-pix_fmt", "yuv420p",
             "-movflags", "+faststart", name], cwd=workdir)
        names.append(name)
    return names, total


def mux_audio_from(ffmpeg, workdir, video_name, audio_src, out_name, threads=1):
    """把 audio_src 的音轨接到 video_name 上(画面 -c copy 不重编码)。

    audio_src 没有音轨时退化成直接改名 —— 不报错,因为有些镜本来就是静音的。
    """
    audio_src = Path(audio_src)
    if not audio_src.is_absolute():
        audio_src = Path(workdir) / audio_src
    if not has_audio(audio_src, ffmpeg):
        run([ffmpeg, "-y", "-v", "error", "-i", video_name,
             "-c", "copy", "-movflags", "+faststart", out_name], cwd=workdir)
        return Path(workdir) / out_name
    run([ffmpeg, "-y", "-v", "error", "-i", video_name, "-i", str(audio_src),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
         "-shortest", "-movflags", "+faststart", out_name], cwd=workdir)
    return Path(workdir) / out_name

def cleanup(workdir, names):
    for name in names:
        try:
            (Path(workdir) / name).unlink()
        except OSError:
            pass
