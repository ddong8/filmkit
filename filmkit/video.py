"""出片阶段:ffmpeg 拼接 + 原生音效/BGM 混音 + 烧中文字幕。跨平台。

Windows 的坑集中在两处,这里统一绕开:
  * 所有 ffmpeg 调用都用参数列表(不经 shell),cwd 设成 workdir、路径一律用相对名 ——
    这样 `subtitles=` 滤镜和 concat 列表都不用处理盘符冒号转义。
  * 字体按平台给默认值(Windows 微软雅黑 / macOS 苹方 / Linux Noto CJK)。
"""
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

from filmkit.speech import split_dialogue_speaker

FFMPEG_HINTS = {
    "Windows": "winget install Gyan.FFmpeg  (或 scoop install ffmpeg)",
    "Darwin": "brew install ffmpeg-full",
    "Linux": "apt install ffmpeg  /  dnf install ffmpeg",
}
COMMON_FFMPEG_DIRS = [
    "/opt/homebrew/opt/ffmpeg-full/bin",
    "/usr/local/opt/ffmpeg-full/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/opt/homebrew/bin",
    "/snap/bin",
]

DEFAULT_FONTS = {"Windows": "Microsoft YaHei", "Darwin": "PingFang SC"}
DEFAULT_FONT = "Noto Sans CJK SC"


class FFmpegError(RuntimeError):
    pass


def default_font():
    return DEFAULT_FONTS.get(platform.system(), DEFAULT_FONT)


_FFMPEG_CACHE: dict[str, str] = {}
_SUBTITLES_FILTER_CACHE: dict[str, bool] = {}
_HW_ENCODER_CACHE: dict[tuple[str, str], str | None] = {}


_EXPLICIT_HW_MODES = frozenset({
    "on", "1", "true", "yes", "force",
    "videotoolbox", "h264_videotoolbox",
    "nvenc", "h264_nvenc",
})
BT709_COLOR_ARGS: tuple[str, ...] = (
    "-colorspace", "bt709",
    "-color_primaries", "bt709",
    "-color_trc", "bt709",
)


def _bt709_color_args(existing_args=()) -> list[str]:
    """返回尚未出现在 existing_args 中的 BT.709 色彩空间与 VUI 元数据参数，避免重复注入。"""
    present = {str(a) for a in existing_args}
    out: list[str] = []
    for k, v in (("-colorspace", "bt709"), ("-color_primaries", "bt709"), ("-color_trc", "bt709")):
        if k not in present:
            out.extend((k, v))
    if "-bsf:v" not in present:
        out.extend(("-bsf:v", "h264_metadata=colour_primaries=1:transfer_characteristics=1:matrix_coefficients=1"))
    return out


def _resolve_master_hw_mode(hw_mode: str | None = None) -> str:
    """母带与重编码路径默认使用纯净软件 libx264，仅在显式配置硬件编码环境变量时启用硬件加速。"""
    if hw_mode is not None:
        return str(hw_mode).strip().lower()
    env = os.environ.get("FILMKIT_HW_ENCODE", "").strip().lower()
    return env if env in _EXPLICIT_HW_MODES else "off"


def detect_hw_h264_encoder(ffmpeg, *, mode: str | None = None) -> str | None:
    """探测本机可用的硬件 H.264 编码器（macOS VideoToolbox / NVIDIA NVENC），实测 1 帧通过才启用并缓存。

    通过环境变量 FILMKIT_HW_ENCODE 控制：默认 off（纯净高质软件 libx264）；
    显式设 on/1/force/auto/videotoolbox/nvenc 或传 mode="auto" 时才探测硬件编码器。
    """
    eff_mode = (mode if mode is not None else os.environ.get("FILMKIT_HW_ENCODE", "off")).strip().lower()
    if eff_mode not in (
        "auto", "on", "1", "true", "yes", "force",
        "videotoolbox", "h264_videotoolbox",
        "nvenc", "h264_nvenc",
    ):
        return None
    key = (str(ffmpeg), eff_mode)
    if key in _HW_ENCODER_CACHE:
        return _HW_ENCODER_CACHE[key]

    if eff_mode in ("videotoolbox", "h264_videotoolbox"):
        candidates = ["h264_videotoolbox"]
    elif eff_mode in ("nvenc", "h264_nvenc"):
        candidates = ["h264_nvenc"]
    else:
        sys_name = platform.system()
        candidates = ["h264_videotoolbox"] if sys_name == "Darwin" else ["h264_nvenc"]

    chosen: str | None = None
    try:
        enc_proc = subprocess.run(
            [str(ffmpeg), "-hide_banner", "-encoders"],
            capture_output=True, text=True, errors="replace", timeout=8,
        )
        enc_txt = enc_proc.stdout or ""
    except Exception:
        enc_txt = ""

    for enc in candidates:
        if enc not in enc_txt:
            continue
        try:
            probe = subprocess.run(
                [
                    str(ffmpeg), "-hide_banner", "-v", "error",
                    "-f", "lavfi", "-i", "color=c=black:s=64x64:r=24:d=0.1",
                    "-frames:v", "1", "-c:v", enc, "-pix_fmt", "yuv420p", "-f", "null", "-",
                ],
                capture_output=True, text=True, errors="replace", timeout=10,
            )
            if probe.returncode == 0:
                chosen = enc
                break
        except Exception:
            continue
    _HW_ENCODER_CACHE[key] = chosen
    return chosen


def h264_encode_args(
    ffmpeg,
    *,
    crf: int = 18,
    preset: str = "medium",
    threads: int = 1,
    hw_encoder: str | None = None,
    use_hw: bool = True,
    bt709: bool = True,
) -> list[str]:
    """构造 H.264 视频编码参数，默认纯净高质 libx264，并支持高质量 VideoToolbox / NVENC 与 BT.709 色彩标记。"""
    enc = hw_encoder if hw_encoder is not None else (detect_hw_h264_encoder(ffmpeg) if use_hw else None)
    if enc == "h264_videotoolbox":
        # VideoToolbox 高质量映射（High profile + CABAC，crf 14->86, 18->82, 22->78）
        q_val = max(68, min(92, 100 - int(crf)))
        args = [
            "-c:v", "h264_videotoolbox",
            "-profile:v", "high",
            "-coder", "cabac",
            "-q:v", str(q_val),
            "-allow_sw", "1",
            "-pix_fmt", "yuv420p",
        ]
    elif enc == "h264_nvenc":
        # 必须显式传 -b:v 0，否则 FFmpeg h264_nvenc 会锁死 2Mbps 默认码率导致严重糊画
        args = [
            "-c:v", "h264_nvenc",
            "-rc", "vbr",
            "-cq", str(int(crf)),
            "-b:v", "0",
            "-preset", "p4",
            "-pix_fmt", "yuv420p",
        ]
    else:
        args = [
            "-c:v", "libx264",
            "-crf", str(int(crf)),
            "-preset", str(preset),
            "-threads", str(threads),
            "-pix_fmt", "yuv420p",
        ]
    if bt709:
        args.extend(BT709_COLOR_ARGS)
    return args


def run_h264_encode(
    ffmpeg,
    prefix_args: list,
    suffix_args: list,
    *,
    crf: int = 18,
    preset: str = "medium",
    threads: int = 1,
    cwd=None,
    timeout=None,
    hw_mode: str | None = None,
):
    """执行 H.264 编码（默认纯净高质 libx264 + BT.709 元数据；显式开启硬件编码时失败透明回退 libx264）。"""
    color_args = _bt709_color_args(list(prefix_args) + list(suffix_args))
    hw = detect_hw_h264_encoder(ffmpeg, mode=hw_mode) if hw_mode is not None else detect_hw_h264_encoder(ffmpeg)
    if hw:
        hw_cmd = (
            list(prefix_args)
            + h264_encode_args(ffmpeg, crf=crf, preset=preset, threads=threads, hw_encoder=hw, bt709=False)
            + color_args
            + list(suffix_args)
        )
        try:
            return run(hw_cmd, cwd=cwd, timeout=timeout)
        except FFmpegError:
            pass
    sw_cmd = (
        list(prefix_args)
        + h264_encode_args(ffmpeg, crf=crf, preset=preset, threads=threads, hw_encoder="", use_hw=False, bt709=False)
        + color_args
        + list(suffix_args)
    )
    return run(sw_cmd, cwd=cwd, timeout=timeout)


def has_subtitles_filter(ffmpeg):
    """检查 ffmpeg 是否编入了 libass(subtitles 滤镜)，进程内缓存避免重复 fork。"""
    key = str(ffmpeg)
    if key in _SUBTITLES_FILTER_CACHE:
        return _SUBTITLES_FILTER_CACHE[key]
    proc = subprocess.run([key, "-hide_banner", "-filters"],
                          capture_output=True, text=True, errors="replace")
    ok = " subtitles " in (proc.stdout or "")
    _SUBTITLES_FILTER_CACHE[key] = ok
    return ok


def find_ffmpeg(explicit=None):
    cache_key = str(explicit or "__auto__")
    cached = _FFMPEG_CACHE.get(cache_key)
    if cached and Path(cached).is_file():
        return cached
    if explicit:
        found = shutil.which(explicit) or (explicit if Path(explicit).is_file() else None)
        if found:
            _FFMPEG_CACHE[cache_key] = found
            return found
        raise FFmpegError(f"找不到指定的 ffmpeg: {explicit}")
    candidates = []
    for directory in COMMON_FFMPEG_DIRS:
        candidate = Path(directory) / "ffmpeg"
        if candidate.is_file():
            candidates.append(str(candidate))
    which_ff = shutil.which("ffmpeg")
    if which_ff and which_ff not in candidates:
        candidates.append(which_ff)
    # 优先选带 subtitles(libass) 滤镜的构建(例如 macOS 的 ffmpeg-full)
    for cand in candidates:
        if has_subtitles_filter(cand):
            _FFMPEG_CACHE[cache_key] = cand
            return cand
    if candidates:
        _FFMPEG_CACHE[cache_key] = candidates[0]
        return candidates[0]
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


def probe_resolution(path, ffmpeg, ffprobe=None):
    """读视频分辨率 (width, height)，读不到返回 (0, 0)。"""
    if ffprobe:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)],
            capture_output=True, text=True, errors="replace",
        )
        txt = (proc.stdout or "").strip().splitlines()
        if txt and "x" in txt[0]:
            try:
                w, h = txt[0].split("x", 1)
                return int(w), int(h)
            except ValueError:
                pass
    import re
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, errors="replace")
    for line in (proc.stderr or "").splitlines():
        if "Video:" in line:
            m = re.search(r"\b(\d{3,4})x(\d{3,4})\b", line)
            if m:
                return int(m.group(1)), int(m.group(2))
    return 0, 0


def probe_fps(path, ffmpeg, ffprobe=None) -> float:
    """读视频实际帧率（fps），读不到返回 0.0。"""
    if ffprobe:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "csv=p=0", str(path)],
            capture_output=True, text=True, errors="replace",
        )
        for tok in ((proc.stdout or "").strip().splitlines() or [""])[0].split(","):
            tok = tok.strip()
            if not tok or tok == "0/0":
                continue
            try:
                if "/" in tok:
                    a, b = tok.split("/", 1)
                    if float(b) > 0:
                        val = float(a) / float(b)
                        if val > 0:
                            return val
                else:
                    val = float(tok)
                    if val > 0:
                        return val
            except ValueError:
                continue
    proc = subprocess.run([ffmpeg, "-hide_banner", "-i", str(path)],
                          capture_output=True, text=True, errors="replace")
    for line in (proc.stderr or "").splitlines():
        if "Video:" in line:
            m = re.search(r"(\d+(?:\.\d+)?)\s*fps", line)
            if m:
                return float(m.group(1))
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


def ass_timestamp(seconds):
    cs = max(0, int(round(seconds * 100)))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def strip_speaker_prefix(text):
    """剥离剧本式「角色名：」/「角色名:」前缀，保留纯电影对白字幕（降低视频号机审短剧组件误判率）。"""
    _, body = split_dialogue_speaker(text)
    return "\n".join(ln for ln in body.splitlines() if ln.strip())


def write_srt(path, entries, *, strip_speaker=False):
    """entries: [(start, end, text)],text 里的 \\n 就是换行。"""
    lines = []
    for index, (start, end, text) in enumerate(entries, 1):
        body = strip_speaker_prefix(text) if strip_speaker else text
        lines.append(f"{index}\n{srt_timestamp(start)} --> {srt_timestamp(end)}\n{body}\n")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


from filmkit.video_subtitles import (  # noqa: E402, F401
    SUBTITLE_PRESETS,
    _CLAUSE_END_CHARS,
    _DEFAULT_HIGHLIGHT_KEYWORDS,
    _TRAIL_PUNCT_CHARS,
    _build_karaoke_ass_line,
    _escape_ass,
    _highlight_ass_body,
    _split_punctuation_clauses,
    _split_subtitle_chunks,
    _wrap_title_banner_line,
    align_subtitle_words,
    build_ass_filter,
    build_subtitle_filter,
    escape_filter_path,
    write_ass,
)
from filmkit.video_ai_label import (  # noqa: E402, F401
    AI_LABEL_DEFAULT_TEXT,
    AI_LABEL_SIDECAR_SUFFIX,
    ai_label_filter,
    ai_label_geometry,
    ai_label_needed,
    ai_label_sidecar_path,
    ai_label_summary,
    ai_label_vf_for_reencode,
    apply_ai_label,
    check_ai_label,
    detect_ai_label,
    propagate_ai_label_sidecar,
    read_ai_label_sidecar,
    resolve_ai_label_config,
    resolve_ai_label_font,
    write_ai_label_sidecar,
)

def extract_last_frame(ffmpeg, src, dst, *, trim_start=0.0, trim_end=0.0):
    """抽视频**最后一帧**存成图片,给下一镜当 first_frame(link_frames 衔接)。

    只解码可见区间末尾，连续覆盖同一张图直至最后一帧。
    失败抛 FFmpegError。
    """
    if trim_end > 0:
        duration = float(probe_duration(src, ffmpeg, find_ffprobe(ffmpeg)) or 0)
        if not duration:
            raise FFmpegError("无法确定上一镜裁切后的结束时间")
        start, keep = clip_window(duration, trim_start, trim_end)
        tail = min(1.0, keep)
        seek = ["-ss", f"{start + keep - tail:.3f}", "-t", f"{tail:.3f}"]
    else:
        seek = ["-sseof", "-1"]
    run([ffmpeg, "-y", *seek, "-i", str(src),
         "-an", "-update", "1", "-q:v", "2", str(dst)],
        cwd=Path(src).parent)
    return dst


def extract_voice_anchor(ffmpeg, src_video, dst_wav, *, start=0.2, duration=4.5, ffprobe=None):
    """从 H3 原生音画片段中自动提取 3~4.5 秒干净 32kHz WAV 声纹锚点，供后续镜头 ref2va (<Audio 1>) 锁死角色声线。

    若源片无音轨或时长不足 1.5s，返回 None（绝不抛异常阻断主出片）。
    """
    src_video = Path(src_video)
    dst_wav = Path(dst_wav)
    if not src_video.is_file():
        return None
    if not has_audio(src_video, ffmpeg, ffprobe):
        return None
    total = probe_duration(src_video, ffmpeg, ffprobe)
    if total < 1.5:
        return None
    ss = min(float(start), max(0.0, total - 1.4))
    clip_dur = min(float(duration), max(1.2, total - ss - 0.1))
    dst_wav.parent.mkdir(parents=True, exist_ok=True)
    try:
        run([
            ffmpeg, "-y", "-v", "error",
            "-ss", f"{ss:.3f}", "-i", str(src_video),
            "-t", f"{clip_dur:.3f}",
            "-vn", "-af", "highpass=f=80",
            "-ar", "32000", "-ac", "1", "-c:a", "pcm_s16le",
            str(dst_wav),
        ])
    except FFmpegError:
        return None
    if dst_wav.is_file() and dst_wav.stat().st_size > 16_000:
        return dst_wav
    return None


VOICE_SPACE_FILTERS = {
    # 默认纯干声（不叠加人工 aecho 浴室回声）
    "none": "",
    # 室内自然房间人声
    "indoor_room": "aecho=0.92:0.55:20:0.07",
    # 温馨家庭客厅人声（微暖低频质感 + 紧致早反射）
    "warm_living_room": "equalizer=f=220:t=q:w=1.1:g=1.4,aecho=0.94:0.50:18:0.06",
    # 车厢内近场私密对话
    "car_interior": "highpass=f=85,lowpass=f=8500,aecho=0.95:0.45:12:0.06",
    # 室外街景开放空间（清透短尾音）
    "outdoor_street": "highpass=f=90,aecho=0.90:0.45:38:0.10",
    # 大厅/走廊宽广微混响
    "hall_reverb": "aecho=0.84:0.68:45|95:0.26|0.14",
    # 真实电话/微信语音通话听筒质感（320–3100Hz 窄带压缩）
    "phone_call": "highpass=f=320,lowpass=f=3100,acompressor=threshold=-20dB:ratio=4:attack=5:release=80,equalizer=f=1400:t=q:w=1.2:g=3.0",
    # 贴近耳畔压低呼吸气声（猫眼/内心独白）
    "close_whisper": "equalizer=f=170:t=q:w=1.2:g=2.4,equalizer=f=4200:t=q:w=1.6:g=1.8",
    # 隔着厚重铁门外的雨夜鬼魅女声（高频隔声衰减 + 阴冷走廊双回声）
    "behind_door_ghost": "lowpass=f=2450,highpass=f=200,aecho=0.80:0.74:62|142:0.34|0.18",
    # 荒山起雾户外人声（自然轻微空旷尾音）
    "cemetery_outdoor": "aecho=0.86:0.60:55:0.18",
    # 纯干声（不加混响）
    "dry": "",
}


def make_dialogue_track(ffmpeg, workdir, items, out_name, total=None, *, default_space="none"):
    """把每句已合成的台词音频按时间轴摆到整轨上,做温和电影级人声精修（保留自然呼吸动态，默认不叠加浴室回声）,混成 48kHz 立体声对白轨。

    items: [(start_seconds, wav_relpath), ...] 或 [(start_seconds, wav_relpath, voice_space, tempo), ...]
    注意:**不要 apad** —— adelay 后各句是有限长,amix=longest 自然有限。
    输出后缀为 .wav 时写无损 pcm_s16le，否则编码 48kHz AAC。
    """
    if not items:
        return None
    workdir = Path(workdir)
    inputs = []
    chains = []
    # 温和电影人声链：仅做轻柔低切与咬字微调 + 低压缩比防削波，保留真实气口与声学质感
    vocal_base = (
        "highpass=f=70,"
        "equalizer=f=250:t=q:w=1.2:g=-1.0,"
        "equalizer=f=3000:t=q:w=1.4:g=0.9,"
        "acompressor=threshold=-16dB:ratio=1.8:attack=15:release=160:makeup=0.8dB,"
        "alimiter=limit=0.95:attack=4:release=50"
    )
    fallback_space = (default_space or "none").strip()
    for i, item in enumerate(items):
        if len(item) >= 4:
            start, wav, space, tempo = item[0], item[1], item[2], float(item[3] or 1.0)
        elif len(item) == 3:
            start, wav, space, tempo = item[0], item[1], item[2], 1.0
        else:
            start, wav, space, tempo = item[0], item[1], fallback_space, 1.0
        inputs += ["-i", wav]
        ms = max(0, int(round(float(start) * 1000)))
        parts = ["aformat=sample_rates=48000:channel_layouts=stereo", vocal_base]
        if tempo > 1.01:
            parts.append(f"atempo={min(1.25, tempo):.4f}")
        sp_key = (space if space is not None else fallback_space).strip() or fallback_space
        sp_flt = VOICE_SPACE_FILTERS.get(sp_key, "")
        if sp_flt:
            parts.append(sp_flt)
        if len(item) >= 5:
            from .pipeline.keyframes import compile_audio_gain_af
            gain = compile_audio_gain_af(item[4])
            if gain:
                parts.append(gain)
        parts.append(f"adelay={ms}|{ms}")
        chains.append(f"[{i}:a]{','.join(parts)}[d{i}]")
    labels = "".join(f"[d{i}]" for i in range(len(items)))
    chains.append(
        f"{labels}amix=inputs={len(items)}:duration=longest:normalize=0,"
        "aformat=sample_rates=48000:channel_layouts=stereo[mix]"
    )
    out_is_wav = str(out_name).lower().endswith(".wav")
    codec_args = (
        ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
        if out_is_wav
        else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    )
    args = [ffmpeg, "-y", "-v", "error"] + inputs + [
        "-filter_complex", ";".join(chains),
        "-map", "[mix]", *codec_args,
    ]
    if total:
        args += ["-t", f"{float(total):.3f}"]
    args.append(out_name)
    run(args, cwd=workdir)
    return out_name


def write_concat_list(workdir, segments, list_name):
    """concat demuxer 的列表文件。路径相对列表文件所在目录解析,并转义文件名中的单引号。"""
    def _esc(p):
        return Path(p).as_posix().replace("'", r"'\''")
    (Path(workdir) / list_name).write_text(
        "".join(f"file '{_esc(s)}'\n" for s in segments), encoding="utf-8")
    return list_name


def concat_video(ffmpeg, workdir, segments, out_name):
    """按 concat demuxer 拼视频轨（使用唯一临时清单文件防多线程并行超分竞态覆盖）。"""
    import uuid as _uuid
    list_name = f"._list_{_uuid.uuid4().hex[:10]}.txt"
    write_concat_list(workdir, segments, list_name)
    try:
        run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", list_name,
             "-an", "-c:v", "copy", "-movflags", "+faststart", out_name], cwd=workdir)
    finally:
        (Path(workdir) / list_name).unlink(missing_ok=True)
    return list_name


XFADE_TRANSITIONS = frozenset({
    "dissolve", "fadeblack", "fadewhite", "smoothleft", "smoothright",
    "smoothup", "smoothdown", "wipeleft", "wiperight", "circleopen", "fadegrays",
})


def concat_video_xfade(
    ffmpeg,
    workdir,
    segments,
    durations,
    out_name,
    *,
    shot_transitions=None,
    default_transition="dissolve",
    xfade_dur=0.28,
    crf=16,
    preset="medium",
    threads=2,
):
    """基于 FFmpeg xfade 的真叠化/平滑转场拼接，返回 (out_name, adjusted_durations, cut_overlaps)。

    - cut_overlaps[i] 表示第 i 镜与第 i-1 镜之间真实重叠时长（cut_overlaps[0] == 0.0）；
    - 未指定 xfade 转场的切点自动使用极短无缝拼接（0.0s 重叠），仅对指定 xfade 切点执行帧级叠化，
      同时返回每镜在成片时间轴上的有效时长增量，供字幕与音轨精确对齐不偏移。
    """
    workdir = Path(workdir)
    n = len(segments)
    if n <= 1:
        concat_video(ffmpeg, workdir, segments, out_name)
        return out_name, [float(d) for d in durations], [0.0] * n

    # 混合叠化和硬切时，空白切点沿用剧集设置。只有显式叠化才挪动下镜起点。
    base_tr = (default_transition or "cut").strip().lower()

    inputs = []
    chains = []
    for i, seg in enumerate(segments):
        inputs += ["-i", str(seg)]
        # concat 输出 AVTB。先统一时基，否则先硬切再叠化会触发 xfade 时间基不匹配。
        chains.append(f"[{i}:v]settb=AVTB,setpts=PTS-STARTPTS,format=yuv420p[v{i}]")

    cur_label = "[v0]"
    cur_end = float(durations[0])
    overlaps = [0.0]
    adjusted = [float(durations[0])]

    for i in range(1, n):
        d_prev = float(durations[i - 1])
        d_cur = float(durations[i])
        req_tr = (
            (shot_transitions[i] if (shot_transitions and i < len(shot_transitions) and shot_transitions[i]) else base_tr)
            or "cut"
        ).strip().lower()
        if req_tr in XFADE_TRANSITIONS and float(xfade_dur or 0.0) > 0.04:
            ov = min(float(xfade_dur), max(0.05, d_prev * 0.25), max(0.05, d_cur * 0.25))
            offset = max(0.0, cur_end - ov)
            next_label = f"[vx{i}]" if i < n - 1 else "[vout]"
            chains.append(
                f"{cur_label}[v{i}]xfade=transition={req_tr}:duration={ov:.3f}:offset={offset:.3f}{next_label}"
            )
            cur_label = next_label
            cur_end = offset + d_cur
            overlaps.append(ov)
            adjusted[-1] = max(0.1, adjusted[-1] - ov)
            adjusted.append(d_cur)
        else:
            next_label = f"[vx{i}]" if i < n - 1 else "[vout]"
            chains.append(f"{cur_label}[v{i}]concat=n=2:v=1:a=0{next_label}")
            cur_label = next_label
            cur_end += d_cur
            overlaps.append(0.0)
            adjusted.append(d_cur)

    run_h264_encode(
        ffmpeg,
        [
            ffmpeg, "-y", "-v", "error",
            *inputs,
            "-filter_complex", ";".join(chains),
            "-map", cur_label,
            "-an",
        ],
        ["-movflags", "+faststart", out_name],
        crf=int(crf),
        preset=str(preset),
        threads=max(1, int(threads)),
        cwd=workdir,
    )
    return out_name, adjusted, overlaps


def detect_scene_cuts(ffmpeg, src_clip, *, threshold: float = 0.28) -> list[float]:
    """用 FFmpeg 场景变化检测探测连续多镜视频中的真实画面换镜时间戳（秒），供多镜精准切分吸附使用。"""
    src_clip = Path(src_clip)
    if not src_clip.is_file():
        return []
    th = max(0.08, min(0.85, float(threshold)))
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "info", "-i", str(src_clip),
            "-vf", f"select='gt(scene,{th:.2f})',showinfo",
            "-f", "null", "-",
        ],
        capture_output=True, text=True, errors="replace",
    )
    txt = (proc.stderr or "") + "\n" + (proc.stdout or "")
    cuts = sorted({float(m) for m in re.findall(r"pts_time:\s*([0-9.]+)", txt) if float(m) > 0.25})
    return cuts


def split_multishot_clip(
    ffmpeg,
    src_clip,
    sub_durations,
    out_paths,
    *,
    ffprobe=None,
    snap_scene_cuts: bool = True,
    snap_window: float = 1.2,
    scene_threshold: float = 0.28,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 2,
):
    """将原生多镜引擎（Seedance 2.0/2.5 或 Kling 3.0 Multi-Shot）产出的连续多镜视频切分为单镜候选视频。

    snap_scene_cuts=True 时，用 FFmpeg 画面转场帧检测把计划切点吸附到 ±snap_window 内的真实换镜帧，
    彻底消除切镜开头残留上一镜头 3~6 帧残影的问题。
    """
    src_clip = Path(src_clip)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)
    total = probe_duration(src_clip, ffmpeg, ffprobe)
    if total <= 0.4 or not sub_durations or len(sub_durations) != len(out_paths):
        raise ValueError("split_multishot_clip 参数无效或原视频时长过短")
    weights = [max(0.5, float(d or 3.5)) for d in sub_durations]
    w_sum = sum(weights)
    keep_audio = has_audio(src_clip, ffmpeg, ffprobe)

    # 先按权重计算计划切点，再在 ±snap_window 窗口内吸附到真实换镜帧
    n = len(out_paths)
    planned_cuts: list[float] = []
    acc = 0.0
    for w in weights[:-1]:
        acc += total * (w / w_sum)
        planned_cuts.append(acc)

    detected = detect_scene_cuts(ffmpeg, src_clip, threshold=scene_threshold) if (snap_scene_cuts and n >= 2) else []
    boundaries: list[float] = [0.0]
    win = max(0.2, float(snap_window or 1.2))
    for k, target_t in enumerate(planned_cuts):
        prev_b = boundaries[-1]
        min_b = prev_b + 0.5
        max_b = total - 0.5 * (n - 1 - k)
        chosen = max(min_b, min(max_b, target_t))
        if detected:
            cands = [ct for ct in detected if abs(ct - target_t) <= win and min_b <= ct <= max_b]
            if cands:
                chosen = min(cands, key=lambda ct: abs(ct - target_t))
        boundaries.append(chosen)
    boundaries.append(total)

    written: list[Path] = []
    for idx, dst in enumerate(out_paths):
        dst_p = Path(dst)
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        st_t = boundaries[idx]
        seg_dur = max(0.3, boundaries[idx + 1] - st_t)
        cmd = [
            ffmpeg, "-y", "-v", "error",
            "-ss", f"{st_t:.3f}", "-i", str(src_clip),
            "-t", f"{seg_dur:.3f}",
            "-c:v", "libx264", "-crf", str(int(crf)), "-preset", str(preset),
            "-threads", str(max(1, int(threads))), "-pix_fmt", "yuv420p",
        ]
        if keep_audio:
            cmd += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
        else:
            cmd += ["-an"]
        cmd += ["-movflags", "+faststart", str(dst_p)]
        run(cmd)
        written.append(dst_p)
    return written


def build_film_mastering_filter(mode="cinema_35mm"):
    """35mm 电影胶片母带封装滤镜，把不同镜头的 AI 生成光影统一拉入同一台电影摄影机的宽容度与质感：
    - 'cinema_35mm': ARRI/35mm 高光柔和滚落 + 极轻暗部通透微抬 + 细微单色 35mm 动态胶片颗粒 + 极轻光学镜头边缘晕影
    - 'natural_doc' / 'natural' / 'matte': 真人实拍去油高光滚落 + 细微单色颗粒（无暗角，适合纪实/日常剧）
    - 'clean_digital': 纯高光防数码过曝保护曲线（零颗粒、零暗角）
    - 'suspense' / 'cinematic': 暗黑悬疑电影收口（带强暗角与胶片颗粒）
    - 'none' / 'off': 关闭
    """
    if not mode:
        return None
    m = str(mode).strip().lower()
    if m in ("", "none", "off", "false", "0"):
        return None
    if m in ("luminous_porcelain", "porcelain_glow", "seedance_look"):
        # Seedance/Kling 对标级清透白皙人像母带（中性无品红偏色单滤镜版；finalize 中走完整 1/8 Black Pro-Mist 光学柔光图）
        return (
            "curves=master='0/0 0.14/0.155 0.45/0.512 0.68/0.748 0.86/0.898 1/1'"
            ":r='0/0 0.50/0.504 1/1'"
            ":g='0/0 0.50/0.502 1/1'"
            ":b='0/0 0.50/0.506 1/1',"
            "eq=saturation=0.985:contrast=1.01,"
            "unsharp=3:3:0.22:3:3:0.0"
        )
    if m in ("luminous_portrait", "luminous", "beauty", "porcelain"):
        # 高通透清亮商业人像母带（v1.9.3 防过曝柔化版）：对已顺光拍透的 BF16 画面仅做极轻通透修饰与眼神光微锐化，绝不把额头/脸颊推爆
        return (
            "curves=master='0/0 0.14/0.13 0.48/0.515 0.76/0.785 0.92/0.945 1/1'"
            ":r='0/0 0.50/0.508 1/1'"
            ":g='0/0 0.50/0.501 1/1'"
            ":b='0/0 0.50/0.504 1/1',"
            "eq=saturation=1.02:contrast=1.01,"
            "unsharp=3:3:0.20:3:3:0.0"
        )
    if m in ("rain_night_epic", "epic_action", "iron_song", "storm_epic"):
        # 暴雨夜史诗动作母带：暗部冷青石影调 + 高光火光微暖分离 + 柔和防油高光滚落 + 细腻 35mm 单色微颗粒 + 极轻光学暗角
        return (
            "curves=master='0/0.010 0.14/0.135 0.54/0.545 0.78/0.758 0.92/0.878 1/0.952'"
            ":r='0/0 0.25/0.242 0.72/0.735 1/1'"
            ":b='0/0.012 0.25/0.262 0.75/0.738 1/0.985',"
            "eq=contrast=1.02:saturation=0.985,"
            "noise=c0s=2.0:c0f=t+u:c1s=0:c2s=0,"
            "vignette=PI/9.5"
        )
    if m in ("historical_drama", "costume_cinema", "costume"):
        # 古装院线质感母带：温润暗金中调 + 哑光高光滚落 + 细腻胶片颗粒（零油光）
        return (
            "curves=master='0/0.008 0.16/0.155 0.56/0.565 0.80/0.775 0.93/0.885 1/0.955'"
            ":r='0/0 0.50/0.510 1/1'"
            ":b='0/0 0.50/0.488 1/0.985',"
            "eq=saturation=0.975,"
            "noise=c0s=1.9:c0f=t+u:c1s=0:c2s=0,"
            "vignette=PI/10.5"
        )
    if m in ("cinema_35mm", "35mm", "film_35mm", "arri"):
        return (
            "curves=master='0/0.012 0.12/0.125 0.56/0.56 0.80/0.775 0.93/0.885 1/0.955',"
            "eq=saturation=0.985:gamma=1.01,"
            "noise=c0s=2.2:c0f=t+u:c1s=0:c2s=0,"
            "vignette=PI/9.0"
        )
    if m in ("kodak_2383", "kodak_2383_halation", "natural_2383", "film_2383", "natural_2383_cinema", "kodak_2383_cinema"):
        from filmkit.pipeline import film_lut

        lp = film_lut.ensure_kodak_2383_lut()
        esc = film_lut.escape_ffmpeg_filter_path(lp)
        shutter = "tmix=frames=2:weights='0.86 0.14'," if m.endswith("_cinema") else ""
        return f"{shutter}lut3d=file='{esc}':interp=tetrahedral,noise=c0s=1.8:c0f=t+u:c1s=0:c2s=0"
    if m in ("natural_doc", "natural", "live_action", "deai", "real", "matte", "matte_cinema"):
        return (
            "curves=master='0/0 0.58/0.58 0.78/0.755 0.92/0.875 1/0.96',"
            "eq=saturation=0.985,"
            "noise=c0s=1.8:c0f=t+u:c1s=0:c2s=0"
        )
    if m in ("clean_digital", "digital", "clean"):
        return "curves=master='0/0 0.62/0.62 0.84/0.825 1/0.965'"
    if m in ("cinematic", "suspense", "dark_suspense"):
        return "eq=contrast=1.03:saturation=1.04,vignette=PI/6.5,noise=alls=3:allf=t+u"
    return None


def resolve_film_finish_filter(film_finish):
    """按模式返回母带光学收口滤镜（兼容旧版 bool/str 参数与 v1.9.0 build_film_mastering_filter 预设）。"""
    if not film_finish:
        return None
    if isinstance(film_finish, str):
        return build_film_mastering_filter(film_finish)
    return build_film_mastering_filter("cinematic")


def _probe_motion_energies(ffmpeg: str, src: Path, *, sample_fps: float = 6.0) -> list[tuple[float, float]]:
    """用纯 FFmpeg 抽取 32x32 灰度流并计算相邻帧 L1 运动能量，零外部依赖（单镜耗时 <80ms）。"""
    fps = max(2.0, min(12.0, float(sample_fps or 6.0)))
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "error", "-i", str(src),
            "-vf", f"fps={fps:.2f},scale=32:32,format=gray",
            "-f", "rawvideo", "pipe:1",
        ],
        capture_output=True, timeout=25,
    )
    frame_bytes = 32 * 32
    raw = proc.stdout or b""
    n_frames = len(raw) // frame_bytes
    if proc.returncode != 0 or n_frames < 3:
        return []
    out: list[tuple[float, float]] = []
    prev = raw[:frame_bytes]
    for i in range(1, n_frames):
        cur = raw[i * frame_bytes:(i + 1) * frame_bytes]
        diff = sum(abs(a - b) for a, b in zip(prev, cur)) / float(frame_bytes)
        out.append((i / fps, diff))
        prev = cur
    return out


_BREATH_GENEROUS_EMOTIONS = frozenset({"reveal", "twist", "pause", "breath", "silence", "warm", "heal", "emotional", "resolution", "outro"})
_BREATH_CRISP_EMOTIONS = frozenset({"confrontation", "climax", "action", "conflict", "punchline", "peak", "shock"})
_CLIFFHANGER_ENDING_EMOTIONS = frozenset({"climax", "twist", "reveal", "confrontation", "tension", "suspense", "peak", "shock"})


def resolve_trim_breath_pads(emotion: str = "") -> tuple[float, float]:
    """按情绪节拍返回人声裁边的前后呼吸留白时长 (speech_lead_pad, speech_tail_pad)。

    - 反转/温情/留白/情绪戏：给 0.42s / 0.45s 呼吸气口与余韵，防止短剧切得像机器机关枪；
    - 正面冲突/高潮/爆梗：收紧至 0.16s / 0.20s，保持爽剧凌厉节奏；
    - 常规推进：均衡 0.24s / 0.30s。
    """
    emo = str(emotion or "").strip().lower()
    if emo in _BREATH_GENEROUS_EMOTIONS:
        return (0.42, 0.45)
    if emo in _BREATH_CRISP_EMOTIONS:
        return (0.16, 0.20)
    return (0.24, 0.30)


def resolve_ending_fade(
    ending_style: str = "auto",
    emotions: list[str] | None = None,
    *,
    default_video_fade: float = 0.7,
    default_audio_fade: float = 1.2,
) -> tuple[float, float, str]:
    """根据结尾风格与末场情绪决定成片尾帧收口方式，返回 (video_fade_out, audio_fade_out, resolved_mode)。

    - smash_black（悬念硬切砸黑）：0.06s 瞬切黑场 + 0.35s 音频紧收，悬念钩子留存率远超传统慢淡黑；
    - fade（柔和淡黑）：用于温情/治愈/喜剧尾声，保留余韵；
    - auto（默认）：末场情绪属 climax/twist/reveal/confrontation/tension/suspense 时自动硬切砸黑，否则柔和淡黑。
    """
    mode = str(ending_style or "auto").strip().lower()
    if mode in ("smash_black", "smash", "hard_black", "cliffhanger"):
        return (0.06, 0.35, "smash_black")
    if mode in ("fade", "gentle", "gentle_fade", "soft_fade", "warm"):
        return (float(default_video_fade), float(default_audio_fade), "fade")
    last_emo = ""
    for e in reversed(list(emotions or [])):
        s = str(e or "").strip().lower()
        if s:
            last_emo = s
            break
    if last_emo in _CLIFFHANGER_ENDING_EMOTIONS:
        return (0.06, 0.35, "smash_black")
    return (float(default_video_fade), float(default_audio_fade), "fade")


def trim_shot_dead_air(
    ffmpeg,
    ffprobe,
    src,
    dst,
    *,
    is_spoken: bool = False,
    speech_start: float | None = None,
    speech_end: float | None = None,
    max_head_trim: float = 0.35,
    max_tail_trim: float = 0.70,
    min_duration: float = 1.6,
    speech_lead_pad: float = 0.22,
    speech_tail_pad: float = 0.28,
    explicit_head: float | None = None,
    explicit_tail: float | None = None,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """自动裁切单镜起幅与尾幅的僵硬静止废帧（Cut-on-Action）：
    - 有台词镜头：严格围绕人声区间 [speech_start - lead_pad, speech_end + tail_pad] 裁边，绝不切丢任何一个字；
    - 无台词视觉/动作镜头：基于 32x32 灰度帧差运动能量识别首尾停滞段，安全裁掉僵直起落幅；
    - 始终保证裁后时长 >= min_duration，裁切总量 < 0.08s 时原样拷贝避免无意义重编。
    返回 (dst_path, new_duration, info_dict)。
    """
    import shutil

    src_p = Path(src)
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    orig_dur = float(probe_duration(src_p, ffmpeg, ffprobe) or 0.0)
    min_dur = max(0.5, float(min_duration or 1.6))
    if orig_dur <= min_dur + 0.10:
        if src_p.resolve() != dst_p.resolve():
            shutil.copy2(src_p, dst_p)
        return dst_p, orig_dur, {"trimmed": False, "orig_dur": round(orig_dur, 3), "new_dur": round(orig_dur, 3), "head_cut": 0.0, "tail_cut": 0.0}

    head_cut = 0.0
    tail_cut = 0.0
    mode = "none"
    if explicit_head is not None or explicit_tail is not None:
        head_cut = max(0.0, float(explicit_head or 0.0))
        tail_cut = max(0.0, float(explicit_tail or 0.0))
        mode = "explicit"
    elif is_spoken and speech_start is not None and speech_end is not None and speech_end > speech_start + 0.15:
        head_cut = min(max(0.0, float(max_head_trim)), max(0.0, float(speech_start) - float(speech_lead_pad)))
        tail_cut = min(max(0.0, float(max_tail_trim)), max(0.0, orig_dur - (float(speech_end) + float(speech_tail_pad))))
        mode = "speech_window"
    elif not is_spoken:
        energies = _probe_motion_energies(ffmpeg, src_p, sample_fps=6.0)
        if len(energies) >= 6:
            vals = [e for _, e in energies]
            peak = max(vals)
            # 只有存在清晰运动起伏时才裁剪首尾静止停顿段
            if peak >= 1.2:
                thresh = max(0.75, peak * 0.22)
                first_active = next((t for t, e in energies if e >= thresh), 0.0)
                last_active = next((t for t, e in reversed(energies) if e >= thresh), orig_dur)
                head_cut = min(min(0.35, max(0.0, float(max_head_trim))), max(0.0, first_active - 0.12))
                tail_cut = min(min(0.60, max(0.0, float(max_tail_trim))), max(0.0, orig_dur - (last_active + 0.18)))
                mode = "motion_energy"

    # 严格约束剩余时长 >= min_dur
    max_total_cut = max(0.0, orig_dur - min_dur)
    if head_cut + tail_cut > max_total_cut:
        scale = max_total_cut / max(1e-6, head_cut + tail_cut)
        head_cut *= scale
        tail_cut *= scale

    if head_cut + tail_cut < 0.08:
        if src_p.resolve() != dst_p.resolve():
            shutil.copy2(src_p, dst_p)
        return dst_p, orig_dur, {
            "trimmed": False, "mode": mode, "orig_dur": round(orig_dur, 3),
            "new_dur": round(orig_dur, 3), "head_cut": 0.0, "tail_cut": 0.0,
        }

    keep_dur = max(min_dur, orig_dur - head_cut - tail_cut)
    tmp_p = dst_p.with_suffix(".trim.mp4") if src_p.resolve() == dst_p.resolve() else dst_p
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-ss", f"{head_cut:.3f}", "-i", str(src_p),
        "-t", f"{keep_dur:.3f}",
        "-c:v", "libx264", "-crf", str(int(crf)), "-preset", str(preset),
        "-threads", str(max(1, int(threads))), "-pix_fmt", "yuv420p",
    ]
    if has_audio(src_p, ffmpeg, ffprobe):
        cmd += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(tmp_p)]
    run(cmd)
    if tmp_p != dst_p:
        tmp_p.replace(dst_p)
    new_dur = float(probe_duration(dst_p, ffmpeg, ffprobe) or keep_dur)
    return dst_p, new_dur, {
        "trimmed": True,
        "mode": mode,
        "orig_dur": round(orig_dur, 3),
        "new_dur": round(new_dur, 3),
        "head_cut": round(head_cut, 3),
        "tail_cut": round(tail_cut, 3),
    }


def adapt_clip_duration_to_speech(
    ffmpeg,
    ffprobe,
    src,
    dst,
    target_dur: float,
    *,
    max_slowdown: float = 1.18,
    crf: int = 18,
    preset: str = "medium",
    threads: int = 1,
):
    """当克隆/配音台词超过镜头画面时长时，通过无感微缓速（<=1.18x）+ 柔顺尾帧延展让画面自然配合台词说完，避免把人声强行加速到发赶或话未说完就切镜。"""
    src_p = Path(src)
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    orig_dur = probe_duration(src_p, ffmpeg, ffprobe)
    want = float(target_dur or 0.0)
    if orig_dur <= 0.05 or want <= orig_dur + 0.05:
        if src_p.resolve() != dst_p.resolve():
            import shutil
            shutil.copy2(src_p, dst_p)
        return dst_p, orig_dur, {"adapted": False, "orig_dur": round(orig_dur, 3), "new_dur": round(orig_dur, 3)}

    ratio = want / orig_dur
    max_sl = max(1.0, float(max_slowdown or 1.18))
    slowdown = min(ratio, max_sl)
    slowed_dur = orig_dur * slowdown
    pad_sec = max(0.0, want - slowed_dur)

    vf_parts = []
    if slowdown > 1.005:
        vf_parts.append(f"setpts={slowdown:.5f}*PTS")
    if pad_sec > 0.02:
        vf_parts.append(f"tpad=stop_mode=clone:stop_duration={pad_sec + 0.05:.3f}")
    vf = ",".join(vf_parts) if vf_parts else "null"

    has_aud = has_audio(src_p, ffmpeg, ffprobe)
    tmp_p = dst_p.with_suffix(".adapt.mp4") if src_p.resolve() == dst_p.resolve() else dst_p
    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-vf", vf]
    if has_aud:
        # 原片环境音同步微拉长并柔和补尾，防容器音频短于视频
        atempo_val = max(0.5, min(2.0, 1.0 / slowdown))
        af = f"atempo={atempo_val:.5f},apad=whole_dur={want:.3f},atrim=0:{want:.3f}"
        cmd += ["-af", af, "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    cmd += [
        "-t", f"{want:.3f}",
        "-c:v", "libx264", "-crf", str(int(crf)), "-preset", str(preset),
        "-threads", str(int(threads)), "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(tmp_p),
    ]
    run(cmd)
    if tmp_p != dst_p:
        tmp_p.replace(dst_p)
    new_dur = probe_duration(dst_p, ffmpeg, ffprobe)
    return dst_p, new_dur, {
        "adapted": True,
        "orig_dur": round(orig_dur, 3),
        "new_dur": round(new_dur, 3),
        "slowdown": round(slowdown, 4),
        "pad_sec": round(pad_sec, 3),
    }


def crop_speaker_region_for_lipsync(
    ffmpeg,
    ffprobe,
    src,
    dst,
    *,
    speaker_side: str = "left",
    width_ratio: float = 0.58,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 1,
) -> dict:
    """双人同框镜头局部说话人区域裁剪：只将说话人半区送入 LatentSync/MuseTalk 驱动嘴型，物理隔绝另一位静默听众不被误驱动。"""
    src_p = Path(src)
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    W, H = probe_resolution(src_p, ffmpeg, ffprobe)
    if W <= 0 or H <= 0:
        raise FFmpegError(f"无法探测待裁剪视频分辨率: {src_p}")
    side = (speaker_side or "left").strip().lower()
    ratio = max(0.36, min(0.85, float(width_ratio or 0.58)))
    cw = max(64, min(W, (int(round(W * ratio)) // 2) * 2))
    ch = max(64, (H // 2) * 2)
    if side == "right":
        x = max(0, ((W - cw) // 2) * 2)
    elif side == "center":
        x = max(0, (((W - cw) // 2) // 2) * 2)
    else:
        side = "left"
        x = 0
    cmd = [
        ffmpeg, "-y", "-v", "error", "-i", str(src_p),
        "-vf", f"crop={cw}:{ch}:{x}:0",
        "-c:v", "libx264", "-crf", str(int(crf)), "-preset", str(preset),
        "-threads", str(int(threads)), "-pix_fmt", "yuv420p",
    ]
    if has_audio(src_p, ffmpeg, ffprobe):
        cmd += ["-c:a", "copy"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(dst_p)]
    run(cmd)
    return {
        "path": dst_p,
        "x": x,
        "y": 0,
        "w": cw,
        "h": ch,
        "full_w": W,
        "full_h": H,
        "side": side,
    }


def composite_lipsync_region(
    ffmpeg,
    orig_video,
    driven_crop,
    dst,
    crop_meta: dict,
    *,
    feather_px: int = 24,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 1,
) -> Path:
    """将局部口型重驱动后的说话人半区，按内侧接缝羽化透明渐变无缝贴回原全画幅视频，另一侧听众像素 100% 原样保留。"""
    orig_p = Path(orig_video)
    crop_p = Path(driven_crop)
    dst_p = Path(dst)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    x = int(crop_meta.get("x", 0))
    y = int(crop_meta.get("y", 0))
    cw = int(crop_meta.get("w", 0))
    ch = int(crop_meta.get("h", 0))
    side = str(crop_meta.get("side") or "left").strip().lower()
    fpx = max(4, min(int(feather_px or 24), max(4, cw // 6)))

    if side == "left":
        alpha_expr = f"if(gt(X,W-{fpx}),255*(W-X)/{fpx},255)"
    elif side == "right":
        alpha_expr = f"if(lt(X,{fpx}),255*X/{fpx},255)"
    else:
        alpha_expr = f"if(lt(X,{fpx}),255*X/{fpx},if(gt(X,W-{fpx}),255*(W-X)/{fpx},255))"

    fc = (
        f"[1:v]scale={cw}:{ch}:flags=lanczos,format=yuva420p,"
        f"geq=lum='p(X,Y)':cb='p(X,Y)':cr='p(X,Y)':a='{alpha_expr}'[patch];"
        f"[0:v][patch]overlay=x={x}:y={y}:shortest=1[outv]"
    )
    run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(orig_p), "-i", str(crop_p),
        "-filter_complex", fc,
        "-map", "[outv]", "-an",
        "-c:v", "libx264", "-crf", str(int(crf)), "-preset", str(preset),
        "-threads", str(int(threads)), "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", str(dst_p),
    ])
    return dst_p


def blend_upscale_matte(
    ffmpeg,
    src_clip,
    sr_clip,
    out_path,
    *,
    ffprobe=None,
    detail_strength: float = 0.88,
    highlight_threshold: int = 145,
    highlight_floor: float = 0.25,
    chroma_strength: float = 0.70,
    grain: float = 0.9,
    face_adaptive: bool = True,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """超分防油光高光抑制融合：保留 1080p 超分的织物/发丝/眉眼/皱纹锐度，同时压制 SeedVR2/FlashVSR 在皮肤亮区捏造的白色镜面油光。

    原理：将原片 src_clip 用 Lanczos 缩放到与 sr_clip 同尺寸（精确兼容任意画幅如 1080x1890 / 1080x1920）：
    - 暗部、中间调、正常白皙肤色（A <= B 或 B <= highlight_threshold，默认 145）：按 detail_strength（0.88）充分保留超分细节；
    - 亮区正向尖峰（A > B 且 B > highlight_threshold，即额头/鼻梁/颧骨镜面反光过冲）：随亮度平滑衰减至 highlight_floor（0.25），
      将“打油反光”拉回原片自然肤质；
    - face_adaptive=True（默认开启）：用 1/4 分辨率羽化 YCbCr 肤色亮区掩码（Cb∈[77,128], Cr∈[133,175], Y∈[110,236]）
      配合 maskedmerge 仅对人脸/皮肤区域施加防油压制，100% 保留眼神高光、珍珠耳饰、衣物织纹与舞台灯光通透度。
    """
    src_clip = Path(src_clip)
    sr_clip = Path(sr_clip)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)

    ds = max(0.3, min(1.0, float(detail_strength)))
    hf = max(0.0, min(ds, float(highlight_floor)))
    ht = max(50, min(200, int(highlight_threshold)))
    cs = max(0.0, min(1.0, float(chroma_strength)))
    span = max(35.0, 215.0 - float(ht))
    y_sharp_expr = f"B + (A-B)*{ds:.2f}"
    y_expr = (
        f"if(gt(A,B)*gt(B,{ht}),"
        f" B + (A-B)*max({hf:.2f}, {ds:.2f} - (B-{ht})/{span:.1f}),"
        f" B + (A-B)*{ds:.2f})"
    )
    c_expr = f"B + (A-B)*{cs:.2f}"
    grain_flt = f",noise=c0s={float(grain):.1f}:c0f=t+u:c1s=0:c2s=0" if grain and float(grain) > 0 else ""

    if face_adaptive:
        # 1/4 分辨率生成羽化 YCbCr 肤色亮区掩码：保护极暗瞳孔/睫毛（<110）与极亮纯白眼神高光（>236）及非肤色饰品/灯光
        fc = (
            f"[1:v][0:v]scale2ref=flags=lanczos[orig0][sr0];"
            f"[sr0]setpts=PTS-STARTPTS,format=yuv420p,split=2[sr_a][sr_b];"
            f"[orig0]setpts=PTS-STARTPTS,format=yuv420p,split=3[orig_a][orig_b][orig_m];"
            f"[sr_a][orig_a]blend=c0_expr='{y_sharp_expr}':c1_expr='{c_expr}':c2_expr='{c_expr}':shortest=1:repeatlast=1[sharp];"
            f"[sr_b][orig_b]blend=c0_expr='{y_expr}':c1_expr='{c_expr}':c2_expr='{c_expr}':shortest=1:repeatlast=1[matte];"
            f"[orig_m]scale=max(16\\,trunc(iw/4/2)*2):max(16\\,trunc(ih/4/2)*2):flags=area,format=yuv444p,"
            f"geq=lum='if(between(cb(X,Y),77,128)*between(cr(X,Y),133,175)*between(lum(X,Y),110,236),255,0)':cb=128:cr=128,"
            f"boxblur=3:1,format=yuv420p[mask_s];"
            f"[mask_s][sharp]scale2ref=flags=bilinear[mask][sharp_ref];"
            f"[sharp_ref][matte][mask]maskedmerge=planes=1{grain_flt}[vout]"
        )
    else:
        fc = (
            f"[1:v][0:v]scale2ref=flags=lanczos[orig0][sr0];"
            f"[sr0]setpts=PTS-STARTPTS,format=yuv420p[sr];"
            f"[orig0]setpts=PTS-STARTPTS,format=yuv420p[orig];"
            f"[sr][orig]blend=c0_expr='{y_expr}':c1_expr='{c_expr}':c2_expr='{c_expr}':shortest=1:repeatlast=1"
            f"{grain_flt}[vout]"
        )

    tmp_out = out_path.with_name(f".{out_path.stem}_matte_tmp{out_path.suffix}")
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(sr_clip),
        "-i", str(src_clip),
        "-filter_complex", fc,
        "-map", "[vout]",
    ]
    if has_audio(src_clip, ffmpeg, ffprobe):
        cmd += ["-map", "1:a:0", "-c:a", "copy"]
    elif has_audio(sr_clip, ffmpeg, ffprobe):
        cmd += ["-map", "0:a:0", "-c:a", "copy"]
    else:
        cmd += ["-an"]

    cmd += [
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
        "-shortest", "-movflags", "+faststart",
        str(tmp_out),
    ]
    try:
        run(cmd)
        tmp_out.replace(out_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
    return out_path


def apply_deoil_post(
    ffmpeg,
    src_clip,
    out_path,
    *,
    ffprobe=None,
    highlight_start: int = 112,
    blur_sigma: float = 2.2,
    max_soft_mix: float = 0.78,
    grain: float = 1.8,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """独立成片去油滤镜（无超分前原片时也能直接压制已超分成片的面部油光）。

    仅对亮区（Y > highlight_start）做轻微扩散柔化，并配合高光顶段柔和滚落曲线与细微单色胶片颗粒，
    不模糊暗纹、眼眸与衣料细节，音频无损直拷。
    """
    src_clip = Path(src_clip)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)

    hs = max(70, min(200, int(highlight_start)))
    mix = max(0.1, min(0.95, float(max_soft_mix)))
    sig = max(0.5, min(5.0, float(blur_sigma)))
    grain_flt = f",noise=c0s={float(grain):.1f}:c0f=t+u:c1s=0:c2s=0" if grain and float(grain) > 0 else ""

    fc = (
        f"[0:v]format=yuv420p,split=2[orig][blursrc];"
        f"[blursrc]gblur=sigma={sig:.2f}:steps=2[soft];"
        f"[orig][soft]blend=c0_expr='if(gt(A,{hs}), A + (B-A)*min({mix:.2f},(A-{hs})/70), A)':c1_expr='A':c2_expr='A',"
        f"curves=master='0/0 0.58/0.58 0.78/0.755 0.92/0.875 1/0.96'"
        f"{grain_flt}[vout]"
    )
    tmp_out = out_path.with_name(f".{out_path.stem}_deoil_tmp{out_path.suffix}")
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(src_clip),
        "-filter_complex", fc,
        "-map", "[vout]",
    ]
    if has_audio(src_clip, ffmpeg, ffprobe):
        cmd += ["-map", "0:a:0", "-c:a", "copy"]
    else:
        cmd += ["-an"]
    cmd += [
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
        "-movflags", "+faststart",
        str(tmp_out),
    ]
    try:
        run(cmd)
        tmp_out.replace(out_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
    return out_path


def match_face_lock_color_and_stabilize(
    ffmpeg,
    orig_clip,
    locked_clip,
    out_path,
    *,
    ffprobe=None,
    color_match: bool = True,
    chroma_orig_weight: float = 0.28,
    temporal_blend: float = 0.15,
    matte_protect: bool = True,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """真人锁脸光影色温对齐 + 亮部哑光护肤 + 时序抗闪烁后处理。

    解决 FaceFusion 逐帧换脸常见的三大观感破绽：
    1) 色温/光影割裂：按 chroma_orig_weight（默认 0.28）把 U/V 色度柔向原片真实片场环境色温，让脸部与脖颈/背景光色融为一体；
    2) GPEN 亮部油光过冲：当锁脸亮区（B > 110）正向超出原片亮度时平滑衰减，保留五官锐度同时杜绝额头/鼻梁反光；
    3) 帧间微闪：使用温和时序去噪 hqdn3d（零重影），抹平逐帧独立推理带来的皮肤高频闪烁。
    """
    orig_clip = Path(orig_clip)
    locked_clip = Path(locked_clip)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)

    cw = max(0.0, min(0.55, float(chroma_orig_weight))) if color_match else 0.0
    aw = 1.0 - cw
    if matte_protect:
        # 仅拦截真正过曝油斑高光尖峰（B > 218），绝不误伤 145–205 的健康白皙肤色与明亮眼神光
        y_expr = "if(gt(A,B)*gt(B,218), B + (A-B)*max(0.35, 0.92 - (B-218)/32.0), A)"
    else:
        y_expr = "A"
    c_expr = f"A*{aw:.2f} + B*{cw:.2f}" if cw > 0.0 else "A"

    tb = max(0.0, min(0.6, float(temporal_blend or 0.0)))
    if tb > 0.01:
        l_tmp = round(1.0 + tb * 9.0, 2)
        c_tmp = round(1.2 + tb * 11.0, 2)
        stab_flt = f",hqdn3d=luma_spatial=0.45:chroma_spatial=0.65:luma_tmp={l_tmp}:chroma_tmp={c_tmp}"
    else:
        stab_flt = ""

    fc = (
        f"[1:v][0:v]scale2ref=flags=lanczos[orig0][lk0];"
        f"[lk0]setpts=PTS-STARTPTS,format=yuv420p[lk];"
        f"[orig0]setpts=PTS-STARTPTS,format=yuv420p[orig];"
        f"[lk][orig]blend=c0_expr='{y_expr}':c1_expr='{c_expr}':c2_expr='{c_expr}':shortest=1:repeatlast=1"
        f"{stab_flt}[vout]"
    )

    tmp_out = out_path.with_name(f".{out_path.stem}_flcolor_tmp{out_path.suffix}")
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(locked_clip),
        "-i", str(orig_clip),
        "-filter_complex", fc,
        "-map", "[vout]",
    ]
    if has_audio(orig_clip, ffmpeg, ffprobe):
        cmd += ["-map", "1:a:0", "-c:a", "copy"]
    elif has_audio(locked_clip, ffmpeg, ffprobe):
        cmd += ["-map", "0:a:0", "-c:a", "copy"]
    else:
        cmd += ["-an"]

    cmd += [
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
        "-shortest", "-movflags", "+faststart",
        str(tmp_out),
    ]
    try:
        run(cmd)
        tmp_out.replace(out_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
    return out_path


def probe_clip_yuv_stats(ffmpeg, clip_path, *, max_samples: int = 4):
    """用纯 FFmpeg signalstats 快速在镜头全时段均匀采样 Y/U/V 均值 (YAVG, UAVG, VAVG)，零额外依赖，供跨镜统一光色调色使用。"""
    clip_path = Path(clip_path)
    if not clip_path.is_file():
        return None
    dur = probe_duration(clip_path, ffmpeg) or 4.0
    sample_fps = max(0.15, min(2.0, float(max(1, int(max_samples))) / max(1.0, float(dur))))
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "info", "-i", str(clip_path),
            "-vf", f"fps={sample_fps:.4f},scale=160:-2,signalstats,metadata=print:file=-",
            "-frames:v", str(max(1, int(max_samples))),
            "-f", "null", "-",
        ],
        capture_output=True, text=True, errors="replace",
    )
    txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ys = [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([0-9.]+)", txt)]
    us = [float(x) for x in re.findall(r"lavfi\.signalstats\.UAVG=([0-9.]+)", txt)]
    vs = [float(x) for x in re.findall(r"lavfi\.signalstats\.VAVG=([0-9.]+)", txt)]
    if not ys or not us or not vs:
        return None
    return (sum(ys) / len(ys), sum(us) / len(us), sum(vs) / len(vs))


def probe_portrait_yuv_stats(ffmpeg, img_path):
    """采样静态角色定妆照中心人像区域（宽 60% × 高 55%）的 Y/U/V 均值，供同剧配角光色自动拉齐至主角。"""
    img_path = Path(img_path)
    if not img_path.is_file():
        return None
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "info", "-i", str(img_path),
            "-vf", "crop=iw*0.60:ih*0.55:iw*0.20:ih*0.08,scale=160:-2,signalstats,metadata=print:file=-",
            "-frames:v", "1", "-f", "null", "-",
        ],
        capture_output=True, text=True, errors="replace",
    )
    txt = (proc.stdout or "") + "\n" + (proc.stderr or "")
    ys = [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([0-9.]+)", txt)]
    us = [float(x) for x in re.findall(r"lavfi\.signalstats\.UAVG=([0-9.]+)", txt)]
    vs = [float(x) for x in re.findall(r"lavfi\.signalstats\.VAVG=([0-9.]+)", txt)]
    if not ys or not us or not vs:
        return None
    return (ys[0], us[0], vs[0])


def harmonize_portrait_to_anchor(
    ffmpeg,
    anchor_img,
    target_img,
    out_img=None,
    *,
    strength: float = 0.55,
):
    """将新建配角定妆照的亮度与色温温和拉齐到主角基准照（锚定黑/白位防抬灰起雾与偏色），返回 (out_path, applied_bool)。"""
    anchor_p = Path(anchor_img)
    target_p = Path(target_img)
    dst_p = Path(out_img) if out_img else target_p
    ref_s = probe_portrait_yuv_stats(ffmpeg, anchor_p)
    tgt_s = probe_portrait_yuv_stats(ffmpeg, target_p)
    if not ref_s or not tgt_s:
        return target_p, False
    st_w = max(0.1, min(0.85, float(strength)))
    dy = max(-10.0, min(10.0, (ref_s[0] - tgt_s[0]) * st_w))
    du = max(-4.0, min(4.0, (ref_s[1] - tgt_s[1]) * st_w))
    dv = max(-4.0, min(4.0, (ref_s[2] - tgt_s[2]) * st_w))
    if abs(dy) < 2.0 and abs(du) < 1.2 and abs(dv) < 1.2:
        return target_p, False
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    # 以像素真实亮度 Y 生成二次中间调权重遮罩（纯黑 Y=0 与纯白 Y=255 权重恒为 0，杜绝黑场抬灰发雾与高光染偏）
    fc = (
        "[0:v]format=yuvj444p,split=3[orig][for_adj][for_mask];"
        f"[for_adj]lutyuv=y='clip(val+{dy:.2f},0,255)':u='clip(val+{du:.2f},0,255)':v='clip(val+{dv:.2f},0,255)'[adj];"
        "[for_mask]lutyuv=y='clip(255*4*clip(val/255,0,1)*(1-clip(val/255,0,1)),0,255)':u=128:v=128,"
        "extractplanes=y,split=3[my][mcu][mcv];"
        "[my][mcu][mcv]mergeplanes=0x001020:yuvj444p[mask];"
        "[orig][adj][mask]maskedmerge=planes=7[vout]"
    )
    tmp = dst_p.with_name(f".{dst_p.stem}_harm_tmp{dst_p.suffix}")
    cmd = [ffmpeg, "-y", "-v", "error", "-i", str(target_p), "-filter_complex", fc, "-map", "[vout]", "-frames:v", "1"]
    if dst_p.suffix.lower() in (".jpg", ".jpeg"):
        cmd += ["-q:v", "2"]
    cmd.append(str(tmp))
    try:
        run(cmd)
        tmp.replace(dst_p)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return dst_p, True


def clip_window(duration, trim_start=0.0, trim_end=0.0):
    """统一成片、预演、衔接帧的源片可见区间，返回开始时间和保留时长。"""
    ts = max(0.0, float(trim_start or 0.0))
    te = max(0.0, float(trim_end or 0.0))
    if (ts <= 0.01 and te <= 0.01) or duration <= 0.5:
        return 0.0, duration
    ts = min(ts, duration - 0.4)
    keep = max(0.4, duration - ts - te)
    return (0.0, duration) if keep >= duration - 0.02 else (ts, keep)


def trim_clip_bounds(
    ffmpeg,
    src_clip,
    out_path,
    *,
    trim_start: float = 0.0,
    trim_end: float = 0.0,
    ffprobe=None,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """按秒数裁去单镜开头 (trim_start) 与结尾 (trim_end) 瑕疵帧，保留音画同步，返回 (out_path, new_dur, applied_bool)。"""
    src_p = Path(src_clip)
    dst_p = Path(out_path)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)
    orig_dur = float(probe_duration(src_p, ffmpeg, ffprobe) or 0.0)
    ts, keep_dur = clip_window(orig_dur, trim_start, trim_end)
    if keep_dur == orig_dur:
        return src_p, orig_dur, False
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_p.with_name(f".{dst_p.stem}_trimb_tmp{dst_p.suffix}")
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-ss", f"{ts:.3f}", "-i", str(src_p), "-t", f"{keep_dur:.3f}",
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
    ]
    if has_audio(src_p, ffmpeg, ffprobe):
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(tmp)]
    try:
        run(cmd)
        tmp.replace(dst_p)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    new_dur = float(probe_duration(dst_p, ffmpeg, ffprobe) or keep_dur)
    return dst_p, new_dur, True


def snap_duration_to_bpm(
    duration_sec: float,
    bpm: float,
    *,
    min_sec: float = 1.5,
    max_sec: float = 8.0,
    trim_only: bool = False,
) -> float:
    """将镜头时长吸附到音乐 BPM 拍点网格（优先 2 拍半小节对齐，保证 MV/预告片剪辑严格踩点）。"""
    dur = float(duration_sec or 0.0)
    b = float(bpm or 0.0)
    if b <= 0.0 or dur <= 0.0:
        return round(max(0.1, dur), 3)
    beat = 60.0 / max(30.0, min(240.0, b))
    grid = beat * 2.0 if dur >= beat * 2.5 else beat
    if trim_only:
        n = int(dur // grid)
        snapped = n * grid
        if snapped < min_sec or (dur - snapped) > beat * 1.1:
            # 退回 1 拍精度避免截断超过 1 整拍的画面
            snapped = int(dur // beat) * beat
        if snapped < min_sec or snapped > dur:
            return round(dur, 3)
        return round(min(max_sec, snapped), 3)
    snapped = round(dur / grid) * grid
    if snapped < min_sec:
        snapped = (int(min_sec // beat) + 1) * beat
    snapped = max(min_sec, min(max_sec, snapped))
    return round(snapped, 3)


def detect_audio_bpm(
    ffmpeg,
    audio_path,
    *,
    min_bpm: float = 65.0,
    max_bpm: float = 175.0,
    max_sec: float = 45.0,
) -> tuple[float, float]:
    """纯标准库 + FFmpeg 音频拍速 (BPM) 自动探测：低频能量包络差分 + 归一化自相关（零 numpy/librosa 依赖）。

    返回 (estimated_bpm, confidence[0~1])；静音或无明显节拍返回 (0.0, 0.0)。
    """
    import array
    import math

    src = Path(audio_path)
    if not src.is_file():
        return 0.0, 0.0
    sr = 8000
    cmd = [
        str(ffmpeg), "-v", "error", "-i", str(src),
        "-t", f"{max(4.0, float(max_sec)):.1f}",
        "-vn", "-ac", "1", "-ar", str(sr),
        "-af", "lowpass=f=420",
        "-f", "s16le", "pipe:1",
    ]
    try:
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, timeout=20)
    except Exception:
        return 0.0, 0.0
    raw = proc.stdout or b""
    if len(raw) < sr * 2 * 3:  # 至少 3 秒有效音频
        return 0.0, 0.0

    samples = array.array("h")
    samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    # 10ms 帧步进（100 Hz 包络采样率，lag 分辨率高，120 BPM = 50 帧）
    hop = sr // 100
    n_frames = len(samples) // hop
    if n_frames < 250:
        return 0.0, 0.0

    env: list[float] = []
    for i in range(n_frames):
        chunk = samples[i * hop : (i + 1) * hop]
        acc = 0.0
        for v in chunk:
            acc += v * v
        env.append(math.sqrt(acc / hop))

    peak_env = max(env) if env else 0.0
    if peak_env < 80.0:
        return 0.0, 0.0

    # 半波整流起始能量差分（突出鼓点/重拍起音）
    onset = [0.0] * n_frames
    for i in range(1, n_frames):
        d = env[i] - env[i - 1]
        onset[i] = d if d > 0.0 else 0.0
    mean_o = sum(onset) / n_frames
    centered = [x - mean_o for x in onset]
    energy0 = sum(x * x for x in centered)
    if energy0 <= 1e-6:
        return 0.0, 0.0

    lo_bpm = max(45.0, float(min_bpm))
    hi_bpm = min(220.0, float(max_bpm))
    min_lag = max(10, int(round(100.0 * 60.0 / hi_bpm)))
    max_lag = min(n_frames // 2, int(round(100.0 * 60.0 / lo_bpm)))
    if max_lag <= min_lag:
        return 0.0, 0.0

    best_score = -1.0
    best_corr = 0.0
    best_lag = 0
    for lag in range(min_lag, max_lag + 1):
        dot = 0.0
        limit = n_frames - lag
        for i in range(limit):
            dot += centered[i] * centered[i + lag]
        corr = dot / (energy0 * (limit / n_frames))
        if corr <= 0.0:
            continue
        # 加入音乐常见拍速中心温和先验（118 BPM 附近），避免倍频/半频误判
        cand_bpm = 6000.0 / lag
        prior = math.exp(-0.5 * ((math.log2(cand_bpm / 118.0)) / 0.55) ** 2)
        score = corr * (0.78 + 0.22 * prior)
        if score > best_score:
            best_score = score
            best_corr = corr
            best_lag = lag

    if best_lag <= 0 or best_corr < 0.08:
        return 0.0, 0.0
    est_bpm = round(6000.0 / best_lag, 1)
    conf = round(max(0.0, min(1.0, best_corr)), 3)
    return est_bpm, conf


def apply_product_overlay(
    ffmpeg,
    src_clip,
    overlay_img,
    out_path,
    *,
    position: str = "bottom_right",
    scale_ratio: float = 0.26,
    margin: int = 28,
    ffprobe=None,
    crf: int = 16,
    preset: str = "fast",
    threads: int = 4,
):
    """商业广告像素级产品/品牌透明 PNG 叠加层合成（100% 杜绝 AI 乱码与 Logo 变形，音频流无损直拷）。

    返回 (out_path, applied_bool)。
    """
    src_p = Path(src_clip)
    ov_p = Path(overlay_img)
    dst_p = Path(out_path)
    if not src_p.is_file() or not ov_p.is_file():
        return src_p, False
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)
    w, _h = probe_resolution(src_p, ffmpeg, ffprobe)
    w = w if w >= 120 else 720
    ratio = max(0.08, min(0.65, float(scale_ratio or 0.26)))
    ow = max(48, int(round(w * ratio)))
    ow -= ow % 2
    m = max(8, int(margin))
    pos_map = {
        "bottom_right": f"W-w-{m}:H-h-{m}",
        "bottom_left": f"{m}:H-h-{m}",
        "top_right": f"W-w-{m}:{m}",
        "top_left": f"{m}:{m}",
        "center": "(W-w)/2:(H-h)/2",
    }
    pos_expr = pos_map.get(str(position or "bottom_right").strip().lower(), pos_map["bottom_right"])

    dst_p.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst_p.with_name(f".{dst_p.stem}_ov_tmp{dst_p.suffix}")
    fc = f"[1:v]format=rgba,scale=w={ow}:h=-2[ov];[0:v][ov]overlay={pos_expr}:format=auto,format=yuv420p[vout]"
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-i", str(src_p), "-i", str(ov_p),
        "-filter_complex", fc,
        "-map", "[vout]",
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
    ]
    if has_audio(src_p, ffmpeg, ffprobe):
        cmd += ["-map", "0:a:0?", "-c:a", "copy"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", str(tmp)]
    try:
        run(cmd)
        tmp.replace(dst_p)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
    return dst_p, True


def match_scene_color_anchor(
    ffmpeg,
    ref_clip,
    target_clip,
    out_path,
    *,
    ffprobe=None,
    strength: float = 0.45,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 4,
):
    """同场景跨镜统一光色调色：以基准镜头 ref_clip 为参考，用精确 YUV 统计偏移对齐 target_clip 的曝光与色温。

    返回 (out_path, applied_bool)。差异微小时跳过重编码以实现零画质损耗；音频流无损直拷。
    """
    ref_clip = Path(ref_clip)
    target_clip = Path(target_clip)
    out_path = Path(out_path)
    if ffprobe is None:
        ffprobe = find_ffprobe(ffmpeg)

    ref_s = probe_clip_yuv_stats(ffmpeg, ref_clip)
    tgt_s = probe_clip_yuv_stats(ffmpeg, target_clip)
    if not ref_s or not tgt_s:
        return target_clip, False

    st_w = max(0.1, min(0.85, float(strength)))
    dy = max(-18.0, min(18.0, (ref_s[0] - tgt_s[0]) * st_w))
    du = max(-12.0, min(12.0, (ref_s[1] - tgt_s[1]) * st_w))
    dv = max(-12.0, min(12.0, (ref_s[2] - tgt_s[2]) * st_w))
    if abs(dy) < 2.2 and abs(du) < 1.5 and abs(dv) < 1.5:
        return target_clip, False

    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 用像素真实亮度 Y 生成二次中间调权重遮罩，通过 maskedmerge 同步门控 Y/U/V 偏移：
    # 纯黑 (Y=16, U=128, V=128) 与纯白 (Y=235, U=128, V=128) 权重严格为 0，杜绝黑场抬灰与纯黑白染偏。
    fc = (
        "[0:v]format=yuv420p,split=3[orig][for_adj][for_mask];"
        f"[for_adj]lutyuv=y='clip(val+{dy:.2f},16,235)':u='clip(val+{du:.2f},16,240)':v='clip(val+{dv:.2f},16,240)'[adj];"
        "[for_mask]lutyuv=y='clip(255*4*clip((val-16)/219,0,1)*(1-clip((val-16)/219,0,1)),0,255)':u=128:v=128,"
        "extractplanes=y,split=2[my][my2];"
        "[my2]scale=iw/2:ih/2:flags=area,split=2[mcu][mcv];"
        "[my][mcu][mcv]mergeplanes=0x001020:yuv420p[mask];"
        "[orig][adj][mask]maskedmerge=planes=7[vout]"
    )
    tmp_out = out_path.with_name(f".{out_path.stem}_cm_tmp{out_path.suffix}")
    prefix = [ffmpeg, "-y", "-v", "error", "-i", str(target_clip), "-filter_complex", fc, "-map", "[vout]"]
    suffix = (["-map", "0:a:0?", "-c:a", "copy"] if has_audio(target_clip, ffmpeg, ffprobe) else ["-an"]) + [
        "-movflags", "+faststart", str(tmp_out),
    ]
    try:
        run_h264_encode(
            ffmpeg, prefix, suffix,
            crf=int(crf), preset=str(preset), threads=max(1, int(threads)),
            hw_mode=_resolve_master_hw_mode(),
        )
        tmp_out.replace(out_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)
    return out_path, True


def trim_clip_video_end(
    ffmpeg,
    src_clip,
    out_path,
    new_duration: float,
    *,
    crf: int = 16,
    preset: str = "medium",
    threads: int = 2,
):
    """按精确帧数裁短视频段尾端以执行真 L-Cut（消除 24fps 毫秒舍入如 5.083 少切 1 帧问题）。"""
    src_clip = Path(src_clip)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    src_fps = float(probe_fps(src_clip, ffmpeg) or 24.0)
    if src_fps <= 1.0 or src_fps > 240.0:
        src_fps = 24.0
    n_frames = max(1, int(round(max(0.5, float(new_duration)) * src_fps)))
    run([
        ffmpeg, "-y", "-v", "error",
        "-i", str(src_clip),
        "-frames:v", str(n_frames),
        "-an",
        "-c:v", "libx264", "-preset", str(preset), "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-threads", str(max(1, int(threads))),
        *_bt709_color_args(),
        "-movflags", "+faststart", str(out_path),
    ])
    return out_path


def trim_clip_dead_air(ffmpeg, src, dst, *, ffprobe=None, lead_max=0.22, tail_keep=0.38,
                       min_dur=1.8, noise_db=-34.0, crf=18, preset="medium", threads=1):
    """安全裁去原生音画片段首部 AI 预热冻结与尾部长静默发呆，保留自然表演气口。

    返回 (out_path, duration, trimmed_bool)。
    纯静默空镜、总长过短或可裁余量不足 0.28s 时保持原片不动（零重编码损耗）。
    """
    src = Path(src)
    dst = Path(dst)
    total = probe_duration(src, ffmpeg, ffprobe)
    if total <= float(min_dur) + 0.35 or not has_audio(src, ffmpeg, ffprobe):
        return src, total, False

    proc = subprocess.run(
        [ffmpeg, "-v", "info", "-i", str(src),
         "-af", f"silencedetect=noise={float(noise_db):.1f}dB:d=0.20", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    silences = []
    open_start = None
    for line in (proc.stderr or "").splitlines():
        if "silence_start:" in line:
            try:
                open_start = max(0.0, float(line.split("silence_start:")[1].split()[0]))
            except (IndexError, ValueError):
                open_start = None
        elif "silence_end:" in line:
            try:
                end_t = min(total, float(line.split("silence_end:")[1].split()[0]))
                st_t = open_start if open_start is not None else 0.0
                if end_t > st_t:
                    silences.append((st_t, end_t))
            except (IndexError, ValueError):
                pass
            open_start = None
    if open_start is not None and total > open_start:
        silences.append((open_start, total))

    # 反转静音区间得到真实有声表演区间
    speech = []
    cur = 0.0
    for st_t, end_t in sorted(silences):
        if st_t - cur >= 0.08:
            speech.append((cur, st_t))
        cur = max(cur, end_t)
    if total - cur >= 0.08:
        speech.append((cur, total))
    if not speech:
        return src, total, False

    first_voice = speech[0][0]
    last_voice = speech[-1][1]
    trim_start = min(float(lead_max), max(0.0, first_voice - 0.10))
    if trim_start < 0.08:
        trim_start = 0.0
    trim_end = min(total, last_voice + float(tail_keep))
    if total - trim_end < 0.25:
        trim_end = total

    span = trim_end - trim_start
    if span < float(min_dur):
        trim_end = min(total, trim_start + float(min_dur))
        span = trim_end - trim_start
        if span < float(min_dur):
            trim_start = max(0.0, trim_end - float(min_dur))
            span = trim_end - trim_start

    saved = trim_start + (total - trim_end)
    if saved < 0.28 or span >= total - 0.28:
        return src, total, False

    dst.parent.mkdir(parents=True, exist_ok=True)
    run_h264_encode(
        ffmpeg,
        [
            ffmpeg, "-y", "-v", "error",
            "-i", str(src),
            "-ss", f"{trim_start:.3f}", "-t", f"{span:.3f}",
        ],
        [
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
            "-movflags", "+faststart", str(dst),
        ],
        crf=crf,
        preset=preset,
        threads=threads,
    )
    new_dur = probe_duration(dst, ffmpeg, ffprobe)
    if new_dur <= 0.5:
        return src, total, False
    return dst, new_dur, True


def probe_mean_volume_db(ffmpeg, audio_or_video_path) -> float | None:
    """用 FFmpeg volumedetect 快速测量单镜平均响度（dB），供逐镜人声响度自动对齐使用。"""
    p = Path(audio_or_video_path)
    if not p.is_file():
        return None
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-v", "info", "-i", str(p), "-vn", "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    m = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", proc.stderr or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


from filmkit.video_audio import (  # noqa: E402, F401
    EMOTION_BGM_GAIN,
    _VACUUM_PAYOFF_EMOTIONS,
    _build_crossfade_looped_bgm,
    _build_vacuum_envelope_factor,
    _measure_loudnorm_linear_params,
    build_emotion_bgm_filter,
    build_transition_filter,
    concat_audio,
    infer_bgm_vacuum_points,
    make_sfx_track,
    normalize_first_frame_image,
    probe_integrated_lufs,
)

def finalize(ffmpeg, workdir, video_name, out_name, *, subtitle_filter=None, native_audio=None,
             bgm=None, dialogue_audio=None, sfx_audio=None, bgm_volume=0.35, native_volume=0.6,
             fade_out=2.5, total=None, crf=18, preset="medium", threads=1,
             transition_filter=None, duck_bgm=True, loudnorm=True, target_lufs=-15.0,
             film_finish=False, video_fade_out=0.0, output_fps=None, strip_metadata=True,
             bgm_emotion_filter=None, bgm_vocal_pocket=True, suppress_native_speech=False,
             room_tone_audio=None, room_tone_volume=0.06, film_mastering=None, approved_audio=None,
             ai_label=None):
    """最后一道:全片电影母带收口 + 烧字幕 + 可选自然淡出/帧率规整 + 右上角 AI 生成标识 + 48kHz真立体声混音（支持 BGM acrossfade 平滑交叉循环、人声频段 2.2kHz 让位雕刻、同场景连续底噪 Room Tone 黏合、原生与外置对白双通道闪避及情绪包络）+ 净身元数据 + BT.709 h264/faststart。

    ai_label: None=默认开启（FILMKIT_AI_LABEL=0 可全局关）| bool | 文案字符串 | dict(enabled/text/style)。
    标识叠在字幕、淡出、帧率规整之后（全片常驻、淡出时也清晰），与调色/字幕同一次编码；成片旁写 <成片名>.ai_label.json。
    """
    import uuid as _uuid

    workdir_p = Path(workdir)
    label_cfg = resolve_ai_label_config(ai_label)
    label_meta = None
    label_w = label_h = 0
    if label_cfg["enabled"]:
        label_w, label_h = probe_resolution(workdir_p / video_name, ffmpeg)
        if label_w <= 0 or label_h <= 0:
            raise FFmpegError(f"读不到 {video_name} 的分辨率，无法叠加 AI 生成标识")
    eff_total = total
    if not eff_total and (bgm or room_tone_audio or dialogue_audio or native_audio):
        try:
            eff_total = probe_duration(workdir_p / video_name, ffmpeg)
        except Exception:
            eff_total = None

    bgm_loop_tmp: Path | None = None
    try:
        args = [ffmpeg, "-y", "-i", video_name]
        if approved_audio:
            if any((bgm, native_audio, dialogue_audio, sfx_audio, room_tone_audio)):
                raise ValueError("复用审片音轨时不能重新混音")
            args += ["-i", str(approved_audio)]
        audio_inputs = []
        if bgm:
            bgm_src = str(bgm)
            bgm_p = Path(bgm_src)
            bgm_abs = bgm_p if bgm_p.is_absolute() else (workdir_p / bgm_p)
            loop_dur = float(total) if (total and float(total) > 0) else (float(eff_total) if (eff_total and float(eff_total) > 0) else 0.0)
            used_xfade_loop = False
            if loop_dur > 0 and bgm_abs.is_file():
                bgm_dur = float(probe_duration(bgm_abs, ffmpeg) or 0.0)
                if 0.2 < bgm_dur < loop_dur - 0.05:
                    cand_tmp = workdir_p / f"._bgm_loop_{_uuid.uuid4().hex[:10]}.wav"
                    built = _build_crossfade_looped_bgm(ffmpeg, bgm_abs, cand_tmp, loop_dur, crossfade_sec=1.5)
                    if built is not None:
                        bgm_loop_tmp = built
                        bgm_src = built.name
                        used_xfade_loop = True
                    else:
                        args += ["-stream_loop", "-1", "-t", f"{loop_dur:.3f}"]
                elif bgm_dur <= 0.0:
                    args += ["-stream_loop", "-1", "-t", f"{loop_dur:.3f}"]
            elif total and float(total) > 0 and not used_xfade_loop:
                args += ["-stream_loop", "-1", "-t", f"{float(total):.3f}"]
            args += ["-i", bgm_src]
            audio_inputs.append(("bgm", len(audio_inputs) + 1))
        if native_audio:
            args += ["-i", native_audio]
            audio_inputs.append(("native", len(audio_inputs) + 1))
        if dialogue_audio:
            args += ["-i", dialogue_audio]
            audio_inputs.append(("dialogue", len(audio_inputs) + 1))
        if sfx_audio:
            args += ["-i", str(sfx_audio)]
            audio_inputs.append(("sfx", len(audio_inputs) + 1))
        if room_tone_audio:
            rt_p = Path(str(room_tone_audio))
            rt_abs = rt_p if rt_p.is_absolute() else (workdir_p / rt_p)
            rt_loop_dur = float(total) if (total and float(total) > 0) else (float(eff_total) if (eff_total and float(eff_total) > 0) else 0.0)
            if rt_loop_dur > 0:
                rt_dur = float(probe_duration(rt_abs, ffmpeg) or 0.0) if rt_abs.is_file() else 0.0
                if rt_dur <= 0.0 or rt_dur < rt_loop_dur - 0.05:
                    args += ["-stream_loop", "-1", "-t", f"{rt_loop_dur:.3f}"]
            args += ["-i", str(room_tone_audio)]
            audio_inputs.append(("room_tone", len(audio_inputs) + 1))

        chains, video_label, simple_vf = [], "0:v", ""
        # 电影统一母带收口放在转场之后、烧字幕之前，保持字幕边缘绝对锐利；自然尾帧淡出与可选帧率规整放在字幕之后
        fm_key = str(film_mastering if film_mastering is not None else (film_finish if isinstance(film_finish, str) else "")).strip().lower()
        vfade_filter = None
        vfade_dur = float(video_fade_out or 0.0)
        if vfade_dur > 0.05 and total and float(total) > vfade_dur + 0.1:
            vfade_filter = f"fade=t=out:st={float(total) - vfade_dur:.3f}:d={vfade_dur:.3f}"
        fps_filter = f"fps={int(output_fps)}" if (output_fps and int(output_fps) > 0) else None
        if fm_key in ("kodak_2383", "kodak_2383_halation", "natural_2383", "film_2383", "natural_2383_cinema", "kodak_2383_cinema"):
            from filmkit.pipeline import film_lut

            cur_lbl = "[0:v]"
            if transition_filter:
                chains.append(f"{cur_lbl}{transition_filter}[v_tr]")
                cur_lbl = "[v_tr]"
            hal_op = 0.09 if fm_key.startswith("natural_2383") else 0.13
            chains.extend(
                film_lut.build_kodak_2383_halation_chains(
                    cur_lbl, "[v_2383]", halation_opacity=hal_op, grain=1.8,
                    organic_luma_grain=True, shutter_180=fm_key.endswith("_cinema"),
                    vignette=fm_key in ("kodak_2383", "kodak_2383_cinema"),
                )
            )
            post_chain = ",".join(x for x in (subtitle_filter, vfade_filter, fps_filter) if x)
            if post_chain:
                chains.append(f"[v_2383]{post_chain}[v]")
                video_label = "[v]"
            else:
                video_label = "[v_2383]"
        elif fm_key in ("luminous_porcelain", "porcelain_glow", "seedance_look"):
            from filmkit.pipeline import film_lut

            cur_lbl = "[0:v]"
            if transition_filter:
                chains.append(f"{cur_lbl}{transition_filter}[v_tr]")
                cur_lbl = "[v_tr]"
            chains.extend(film_lut.build_luminous_porcelain_chains(cur_lbl, "[v_lporc]", glow_opacity=0.0, glow_sigma=6.5))
            post_chain = ",".join(x for x in (subtitle_filter, vfade_filter, fps_filter) if x)
            if post_chain:
                chains.append(f"[v_lporc]{post_chain}[v]")
                video_label = "[v]"
            else:
                video_label = "[v_lporc]"
        else:
            finish_filter = (
                build_film_mastering_filter(film_mastering)
                if film_mastering is not None
                else resolve_film_finish_filter(film_finish)
            )
            vchain = ",".join(x for x in (transition_filter, finish_filter, subtitle_filter, vfade_filter, fps_filter) if x)
            if vchain:
                # 简单单路视频滤镜改走独立 -vf，彻底隔离视频中段 SPS 变化对音频 filter_complex（sidechain/loudnorm）的重初始化冲击
                simple_vf = vchain
            if label_cfg["enabled"]:
                # -vf 图写法 [in]…[out]：原整条视频滤镜作为前段，标识叠在最后，仍是同一次编码
                simple_vf, label_meta = ai_label_filter(label_w, label_h, label=label_cfg, pre=vchain, ffmpeg=ffmpeg)
        if label_cfg["enabled"] and not simple_vf:
            src_lbl = video_label if video_label.startswith("[") else f"[{video_label}]"
            lbl_graph, label_meta = ai_label_filter(label_w, label_h, label=label_cfg, src=src_lbl, dst="[v_ai]", ffmpeg=ffmpeg)
            chains.append(lbl_graph)
            video_label = "[v_ai]"

        audio_label = None
        audio_chain_start = len(chains)
        input_args_for_probe = list(args[2:])
        fade_start = max(0.0, (total or 0) - fade_out) if total else None
        has_bgm = any(k == "bgm" for k, _ in audio_inputs)
        has_dl = any(k == "dialogue" for k, _ in audio_inputs)
        has_native = any(k == "native" for k, _ in audio_inputs)
        # 同时支持外置配音轨（dialogue）与原生音画轨（native，如 MiniMax-H3 / Gemini Omni / Seedance）触发 BGM 智能闪避
        duck_source = "dialogue" if has_dl else ("native" if has_native else None)
        do_duck = bool(duck_bgm and has_bgm and duck_source)
        stereo_fmt = "aformat=sample_rates=48000:channel_layouts=stereo"

        labels = []
        bound_dur = float(eff_total) if (eff_total and float(eff_total) > 0) else 0.0
        pad_bound = f",apad=whole_dur={bound_dur:.3f},atrim=0:{bound_dur:.3f},asetpts=PTS-STARTPTS" if bound_dur > 0 else ",apad"
        trim_bound = f",atrim=0:{bound_dur:.3f},asetpts=PTS-STARTPTS" if bound_dur > 0 else ""
        for kind, index in audio_inputs:
            if kind == "bgm":
                chain = f"[{index}:a]{stereo_fmt}"
                if bgm_vocal_pocket and (has_dl or has_native):
                    # 电影混音关键技巧：在 2.2kHz 人声清晰度核心区轻挖 -2.5dB 频段空间，保留配乐低频温度同时让中文对白更通透
                    chain += ",highpass=f=38,equalizer=f=2200:t=q:w=1.1:g=-2.5"
                chain += f",volume={bgm_volume}"
                if bgm_emotion_filter:
                    chain += f",{bgm_emotion_filter}"
                if fade_start is not None:
                    chain += f",afade=t=out:st={fade_start:.3f}:d={fade_out}"
                chain += f"{pad_bound}[bg_raw]" if do_duck else f"{pad_bound}[bg]"
                chains.append(chain)
                if not do_duck:
                    labels.append("[bg]")
            elif kind == "native":
                chain = f"[{index}:a]{stereo_fmt}"
                if suppress_native_speech and has_dl:
                    # 克隆配音覆盖原生说话片时深度抑制原片 300–3400Hz 人声频段，仅保留柔和低频环境氛围防双重叠音
                    chain += ",lowpass=f=280,equalizer=f=1200:t=q:w=0.6:g=-24"
                chain += f",volume={native_volume}"
                na_total = float(total) if (total and float(total) > 0.1) else (float(eff_total) if (eff_total and float(eff_total) > 0.1) else 0.0)
                if fade_start is not None and vfade_dur > 0:
                    na_fade = min(float(fade_out), max(0.35, vfade_dur))
                    na_st = max(0.0, float(total) - na_fade)
                    chain += f",afade=t=out:st={na_st:.3f}:d={na_fade:.2f}"
                elif na_total > 0.1:
                    # 即使不淡出画面，也对原生音轨末尾施加 40ms 极短防爆音收尾淡出，杜绝硬切咔嚓声
                    na_st = max(0.0, na_total - 0.04)
                    chain += f",afade=t=out:st={na_st:.3f}:d=0.04"
                if do_duck and duck_source == "native":
                    if bound_dur > 0:
                        chain += pad_bound
                    chain += ",asplit=2[na][na_sc_raw]"
                    chains.append(chain)
                    # 仅以人声频段（240–3400Hz）作为侧链触发信号，防止低频风声/环境底噪误压 BGM
                    chains.append("[na_sc_raw]highpass=f=240,lowpass=f=3400[na_sc]")
                else:
                    if bound_dur > 0:
                        chain += trim_bound
                    chains.append(f"{chain}[na]")
                labels.append("[na]")
            elif kind == "sfx":
                sfx_chain = f"[{index}:a]{stereo_fmt},volume=0.95"
                if fade_start is not None:
                    sfx_fade = min(fade_out, 0.9)
                    sfx_st = max(0.0, float(total) - sfx_fade)
                    sfx_chain += f",afade=t=out:st={sfx_st:.3f}:d={sfx_fade:.2f}"
                sfx_chain += trim_bound
                chains.append(f"{sfx_chain}[sfx]")
                labels.append("[sfx]")
            elif kind == "room_tone":
                rt_vol = max(0.0, min(0.35, float(room_tone_volume if room_tone_volume is not None else 0.06)))
                rt_chain = f"[{index}:a]{stereo_fmt},volume={rt_vol:.3f}"
                if fade_start is not None:
                    rt_chain += f",afade=t=out:st={fade_start:.3f}:d={min(fade_out, 1.8):.2f}"
                rt_chain += trim_bound
                chains.append(f"{rt_chain}[rt]")
                labels.append("[rt]")
            else:  # dialogue:人声最大,强制立体声与轻微人声存在感增强
                chain = f"[{index}:a]{stereo_fmt},volume=1.12"
                if bound_dur > 0:
                    chain += pad_bound
                if do_duck and duck_source == "dialogue":
                    chain += ",asplit=2[dl][dl_sc]"
                else:
                    chain += "[dl]"
                chains.append(chain)
                labels.append("[dl]")

        if do_duck:
            if duck_source == "dialogue":
                chains.append("[bg_raw][dl_sc]sidechaincompress=threshold=0.032:ratio=3.0:attack=30:release=420[bg_duck]")
            else:
                # 原生音轨侧链阈值提高至 0.08（约 -22dBFS），避免无词镜微弱环境拟音误抽吸 BGM
                chains.append("[bg_raw][na_sc]sidechaincompress=threshold=0.08:ratio=2.5:attack=35:release=450[bg_duck]")
            labels.insert(0, "[bg_duck]")

        if labels:
            mix_tail = f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,{stereo_fmt}"
            use_loudnorm = bool(loudnorm)
            # 纯零静音轨（如无 BGM/无配音的纯默片或 anullsrc 合成占位音）进 FFmpeg loudnorm 会触发除以零 NaN 导致 AAC 编码失败
            if use_loudnorm and len(audio_inputs) == 1 and audio_inputs[0][0] == "native" and native_audio:
                na_p = Path(native_audio)
                na_abs = na_p if na_p.is_absolute() else (workdir_p / na_p)
                mv_db = probe_mean_volume_db(ffmpeg, na_abs) if na_abs.is_file() else None
                if mv_db is not None and mv_db <= -80.0:
                    use_loudnorm = False
            if use_loudnorm:
                # 先按总时长截断再做 2-pass linear=true 线性响度校准，杜绝单遍动态 AGC 引发的静默段底噪呼吸抽吸
                if eff_total and float(eff_total) > 0:
                    mix_tail += f",atrim=duration={float(eff_total):.3f},asetpts=PTS-STARTPTS"
                ln_stats = _measure_loudnorm_linear_params(
                    ffmpeg, workdir, input_args_for_probe, chains[audio_chain_start:], mix_tail,
                    target_lufs=float(target_lufs), total=(float(eff_total) if eff_total else None),
                )
                if ln_stats:
                    mix_tail += (
                        f",loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=8"
                        f":measured_I={ln_stats['measured_I']}:measured_TP={ln_stats['measured_TP']}"
                        f":measured_LRA={ln_stats['measured_LRA']}:measured_thresh={ln_stats['measured_thresh']}"
                        f":offset={ln_stats['offset']}:linear=true,{stereo_fmt}"
                    )
                else:
                    mix_tail += f",loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=8,{stereo_fmt}"
            chains.append(f"{mix_tail}[a]")
            audio_label = "[a]"

        if chains:
            args += ["-filter_complex", ";".join(chains)]
        if simple_vf:
            args += ["-vf", simple_vf]
        args += ["-map", video_label]
        if approved_audio:
            args += ["-map", "1:a:0", "-c:a", "copy"]
        elif audio_label:
            args += ["-map", audio_label]
            args += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
        else:
            args += ["-an"]
        if not approved_audio and eff_total and float(eff_total) > 0:
            args += ["-t", f"{float(eff_total):.3f}"]
        # -threads 默认 1:x264 多线程在高分辨率下会段错误(0xc0000005)。同一台机器上
        # PyAV 自带的 libx264 和 WinGet 装的 ffmpeg 两个独立构建都复现:1890x1080 多线程
        # 必崩、单线程 5/5 通过,1344x768 多线程则正常 —— 是线程竞态,与具体构建无关。
        # 代价是慢(2520x1440 约 10 分钟/40 秒片)。机器没这毛病就在配置里调大 encode_threads。
        if strip_metadata:
            args += ["-map_metadata", "-1"]
        run_h264_encode(
            ffmpeg,
            args,
            ["-movflags", "+faststart", out_name],
            crf=crf,
            preset=preset,
            threads=threads,
            cwd=workdir,
            hw_mode=_resolve_master_hw_mode(),
        )
        if label_meta is None:
            # 标识关闭也写一份记录（enabled=false），自检据此区分「按配置关闭」与「漏加」
            lw, lh = probe_resolution(workdir_p / out_name, ffmpeg)
            _, label_meta = ai_label_filter(max(2, lw), max(2, lh), label=label_cfg, ffmpeg=ffmpeg)
        write_ai_label_sidecar(workdir_p / out_name, label_meta)
        return workdir_p / out_name
    finally:
        if bgm_loop_tmp is not None:
            bgm_loop_tmp.unlink(missing_ok=True)


def _probe_video_fps(src, ffmpeg, ffprobe=None):
    fp = ffprobe or find_ffprobe(ffmpeg)
    if fp:
        try:
            proc = subprocess.run(
                [str(fp), "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=avg_frame_rate,r_frame_rate",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(src)],
                capture_output=True, text=True, errors="replace", timeout=15,
            )
            for ln in (proc.stdout or "").splitlines():
                ln = ln.strip()
                if "/" in ln:
                    num, den = ln.split("/", 1)
                    if float(den) > 0:
                        val = float(num) / float(den)
                        if 5.0 <= val <= 120.0:
                            return val
                elif ln:
                    val = float(ln)
                    if 5.0 <= val <= 120.0:
                        return val
        except Exception:
            pass
    return None


def split_by_frames(ffmpeg, src, workdir, prefix, seg_frames, fps, crf=12, threads=1):
    """把视频按真实帧率与精确帧号切成若干段（零关键帧漂移、默认纯净 libx264 crf=12 绝不吃硬件压伪影），返回相对 workdir 的段文件名列表。"""
    src = Path(src).resolve()
    actual_fps = _probe_video_fps(src, ffmpeg) or float(fps or 24)
    dur = float(probe_duration(src, ffmpeg) or 0.0)
    total = max(1, int(round(dur * actual_fps)))
    # 构建分段边界：若最后一段不足 16 帧且前面已有段，则并入上一段，避免 1~15 帧送入时序超分崩坏
    ranges = []
    start = 0
    while start < total:
        end = min(total, start + seg_frames)
        if ranges and (end - start) < 16:
            prev_s, _ = ranges[-1]
            ranges[-1] = (prev_s, end)
            break
        ranges.append((start, end))
        start = end

    src_has_audio = has_audio(src, ffmpeg)
    hw_mode = _resolve_master_hw_mode()
    names = []
    for i, (seg_start, seg_end) in enumerate(ranges):
        n = seg_end - seg_start
        if n <= 0:
            break
        is_last = i == len(ranges) - 1
        name = f"{prefix}_seg{i:02d}.mp4"
        if is_last:
            vf_trim = f"trim=start_frame={seg_start},setpts=PTS-STARTPTS"
        else:
            vf_trim = f"trim=start_frame={seg_start}:end_frame={seg_end},setpts=PTS-STARTPTS"
        prefix_cmd = [
            ffmpeg, "-y", "-v", "error",
            "-i", str(src),
            "-vf", vf_trim,
        ]
        if src_has_audio:
            start_s = seg_start / actual_fps
            if is_last:
                af_trim = f"atrim=start={start_s:.6f},asetpts=PTS-STARTPTS"
            else:
                end_s = seg_end / actual_fps
                af_trim = f"atrim=start={start_s:.6f}:end={end_s:.6f},asetpts=PTS-STARTPTS"
            suffix_cmd = [
                "-af", af_trim,
                "-c:a", "aac", "-b:a", "256k",
                "-movflags", "+faststart", name,
            ]
        else:
            suffix_cmd = ["-an", "-movflags", "+faststart", name]
        run_h264_encode(
            ffmpeg,
            prefix_cmd,
            suffix_cmd,
            crf=crf,
            preset="veryfast",
            threads=threads,
            cwd=workdir,
            hw_mode=hw_mode,
        )
        names.append(name)
    return names, total


def mux_audio_from(ffmpeg, workdir, video_name, audio_src, out_name, threads=1):
    """把 audio_src 的音轨无损直拷接到 video_name 上(画面 -c:v copy、音频优先 -c:a copy，异常时回退 aac 256k)。

    audio_src 没有音轨时退化成直接流拷贝 —— 不报错,因为有些镜本来就是静音的。
    """
    audio_src = Path(audio_src)
    if not audio_src.is_absolute():
        audio_src = Path(workdir) / audio_src
    if not has_audio(audio_src, ffmpeg):
        run([ffmpeg, "-y", "-v", "error", "-i", video_name,
             "-c", "copy", "-movflags", "+faststart", out_name], cwd=workdir)
        return Path(workdir) / out_name
    try:
        run([ffmpeg, "-y", "-v", "error", "-i", video_name, "-i", str(audio_src),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "copy",
             "-shortest", "-movflags", "+faststart", out_name], cwd=workdir)
    except FFmpegError:
        run([ffmpeg, "-y", "-v", "error", "-i", video_name, "-i", str(audio_src),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k",
             "-shortest", "-movflags", "+faststart", out_name], cwd=workdir)
    return Path(workdir) / out_name

def cleanup(workdir, names):
    for name in names:
        try:
            (Path(workdir) / name).unlink()
        except OSError:
            pass


_MOTION_SPECS = {
    "zoom_in": (
        "1+0.12*on/{den}",
        "iw/2-(iw/zoom/2)",
        "ih/2-(ih/zoom/2)",
    ),
    "zoom_in_handheld": (
        "1.04+0.11*on/{den}",
        "iw/2-(iw/zoom/2)+sin(on/11)*6",
        "ih/2-(ih/zoom/2)+cos(on/15)*5",
    ),
    "shock_zoom": (
        "1.06+0.12*min(1,on/10)+0.05*on/{den}",
        "iw/2-(iw/zoom/2)+if(lt(on,12),sin(on*2.8)*16*(1-on/12),sin(on/13)*4)",
        "ih/2-(ih/zoom/2)+if(lt(on,12),cos(on*3.1)*14*(1-on/12),cos(on/17)*3)",
    ),
    "zoom_out": (
        "1.12-0.12*on/{den}",
        "iw/2-(iw/zoom/2)",
        "ih/2-(ih/zoom/2)",
    ),
    "pan_left": (
        "1.10",
        "(iw-iw/zoom)*(1-on/{den})",
        "ih/2-(ih/zoom/2)",
    ),
    "pan_right": (
        "1.10",
        "(iw-iw/zoom)*(on/{den})",
        "ih/2-(ih/zoom/2)",
    ),
    "pedestal_up": ("1.08", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*(1-on/{den})"),
    "pedestal_down": ("1.08", "iw/2-(iw/zoom/2)", "(ih-ih/zoom)*on/{den}"),
}


def _append_fx_filter(vf, fx):
    """统一分镜视觉微特效层(同时支持静态运镜镜与动态 I2V 镜)。"""
    fx_name = (fx or "").strip().lower()
    if fx_name == "flicker":
        # 午夜荧光灯管突发闪烁两次 + 轻微电流明暗抖动
        vf += ",eq=brightness='if(between(t,1.1,1.22)+between(t,1.34,1.42)+between(t,3.1,3.18),-0.28,0.03*sin(t*18))':eval=frame"
    elif fx_name == "rain_mist":
        # 夜雨冷青微调 + 红灯笼呼吸明暗脉动 + 雨雾动感颗粒
        vf += (
            ",colorbalance=bs=0.05:bm=0.03:rs=-0.02,"
            "eq=brightness='0.035*sin(t*2.1)+0.016*sin(t*5.7)':contrast='1.04+0.02*sin(t*1.8)':eval=frame,"
            "noise=alls=6:allf=t+u"
        )
    elif fx_name == "shake":
        # 局部高潮冲击闪白微颤
        vf += ",eq=brightness='if(lt(t,0.16),0.22*(1-t/0.16),0)':eval=frame"
    elif fx_name == "chromatic_shock":
        # 高潮惊悚揭晓瞬间: 0.32s RGB 色差分离冲击 + 锐化 + 冷暖对比跃升
        vf += (
            ",format=gbrp,"
            "rgbashift=rh=8:bh=-8:gv=-2:enable='between(t,0.04,0.36)',"
            "format=yuv420p,"
            "eq=brightness='if(lt(t,0.18),0.18*(1-t/0.18),0)':contrast=1.06:eval=frame"
        )
    elif fx_name == "riser_shake":
        # 结尾悬念压迫: 渐强低曝光压迫 + 尾段 RGB 诡异微颤
        vf += (
            ",format=gbrp,"
            "rgbashift=rh=5:bh=-5:enable='gt(t,4.8)',"
            "format=yuv420p,"
            "eq=contrast='1.03+0.06*min(1,t/6)':eval=frame"
        )
    return vf


def _probe_video_stream_info(src, ffmpeg, ffprobe=None) -> tuple[int, int, float | None, str, str]:
    """用 ffprobe 读取首条视频流的 (width, height, fps, codec_name, pix_fmt)，失败返回零值占位。"""
    import json as _json

    fp = ffprobe or find_ffprobe(ffmpeg)
    if not fp:
        w, h = probe_resolution(src, ffmpeg, ffprobe)
        return w, h, _probe_video_fps(src, ffmpeg, ffprobe), "", ""
    try:
        proc = subprocess.run(
            [
                str(fp), "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height,avg_frame_rate,r_frame_rate,codec_name,pix_fmt",
                "-of", "json", str(src),
            ],
            capture_output=True, text=True, errors="replace", timeout=15,
        )
        streams = (_json.loads(proc.stdout or "{}") or {}).get("streams") or []
        if not streams:
            return 0, 0, None, "", ""
        st = streams[0]
        w = int(st.get("width") or 0)
        h = int(st.get("height") or 0)
        fps_val: float | None = None
        for key in ("avg_frame_rate", "r_frame_rate"):
            raw = str(st.get(key) or "").strip()
            if "/" in raw:
                num, den = raw.split("/", 1)
                if float(den) > 0:
                    cand = float(num) / float(den)
                    if 5.0 <= cand <= 120.0:
                        fps_val = cand
                        break
            elif raw:
                cand = float(raw)
                if 5.0 <= cand <= 120.0:
                    fps_val = cand
                    break
        codec = str(st.get("codec_name") or "").strip().lower()
        pix_fmt = str(st.get("pix_fmt") or "").strip().lower()
        return w, h, fps_val, codec, pix_fmt
    except Exception:
        return 0, 0, None, "", ""


def normalize_clip(ffmpeg, src, dst, width, height, fps, *, start=None, duration=None,
                   fx=None, crf=18, preset="medium", threads=1):
    """把外部视频统一成与片子匹配的 h264/yuv420p/fps/分辨率/BT.709，同规格免重编码零损耗直拷，音频优先 -c:a copy。"""
    src = Path(src).resolve()
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tw, th, tfps = int(width), int(height), float(fps)
    has_fx = bool(fx and str(fx).strip())
    need_trim = bool(start is not None and float(start) > 0.001)
    if not need_trim and duration is not None:
        src_dur = float(probe_duration(src, ffmpeg) or 0.0)
        if src_dur <= 0.0 or src_dur > float(duration) + 0.02:
            need_trim = True

    if not has_fx and not need_trim:
        sw, sh, sfps, scodec, spix = _probe_video_stream_info(src, ffmpeg)
        if (
            sw == tw
            and sh == th
            and sfps is not None
            and abs(sfps - tfps) < 0.05
            and scodec == "h264"
            and spix == "yuv420p"
        ):
            if src == dst.resolve():
                return dst
            if src.suffix.lower() == ".mp4" and dst.suffix.lower() == ".mp4":
                shutil.copy2(src, dst)
                return dst
            try:
                run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-c", "copy", "-movflags", "+faststart", str(dst)])
                return dst
            except FFmpegError:
                pass

    in_place = src == dst.resolve()
    out_target = dst.with_name(f".{dst.stem}_norm_tmp{dst.suffix}") if in_place else dst
    prefix = [ffmpeg, "-y", "-v", "error"]
    if start is not None:
        prefix += ["-ss", f"{float(start):.3f}"]
    prefix += ["-i", str(src)]
    if duration is not None:
        prefix += ["-t", f"{float(duration):.3f}"]
    vf = (
        f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={tw}:{th},setsar=1,fps={int(fps)}"
    )
    vf = _append_fx_filter(vf, fx)
    prefix += ["-vf", vf]
    hw_mode = _resolve_master_hw_mode()
    src_has_audio = has_audio(src, ffmpeg)
    try:
        if src_has_audio:
            try:
                run_h264_encode(
                    ffmpeg, prefix,
                    ["-c:a", "copy", "-movflags", "+faststart", str(out_target)],
                    crf=crf, preset=preset, threads=threads, hw_mode=hw_mode,
                )
            except FFmpegError:
                run_h264_encode(
                    ffmpeg, prefix,
                    ["-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart", str(out_target)],
                    crf=crf, preset=preset, threads=threads, hw_mode=hw_mode,
                )
        else:
            run_h264_encode(
                ffmpeg, prefix,
                ["-an", "-movflags", "+faststart", str(out_target)],
                crf=crf, preset=preset, threads=threads, hw_mode=hw_mode,
            )
        if in_place:
            out_target.replace(dst)
    finally:
        if in_place and out_target.exists():
            out_target.unlink(missing_ok=True)
    return dst


def image_to_clip(ffmpeg, src, dst, width, height, fps, duration, *, motion="zoom_in",
                  fx=None, crf=18, preset="medium", threads=1):
    """把静态漫画分镜图转成电影感动态运镜片段(支持有机手持呼吸、冲击震屏、灯管频闪、雨雾与高潮色差冲击)。"""
    src = Path(src).resolve()
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    w, h, fps_i = int(width), int(height), int(fps)
    dur = max(0.5, float(duration))
    n_frames = max(2, int(round(dur * fps_i)))
    # 静帧可以模拟平移和推拉。固定镜及无法从单图还原的焦点转移、环绕保持原构图。
    mode = str(motion or "").strip().lower()
    mode = {"dolly_in": "zoom_in", "dolly_out": "zoom_out", "truck_left": "pan_left",
            "truck_right": "pan_right", "push_in": "zoom_in", "pull_out": "zoom_out"}.get(mode, mode)
    spec = _MOTION_SPECS.get(mode)
    if not spec:
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
              f"crop={w}:{h},setsar=1,fps={fps_i}")
        args = [ffmpeg, "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", str(src)]
    else:
        den = max(1, n_frames - 1)
        z_expr, x_expr, y_expr = (s.format(den=den) for s in spec)
        vf = (f"scale={w * 2}:{h * 2}:force_original_aspect_ratio=increase,"
              f"crop={w * 2}:{h * 2},setsar=1,"
              f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n_frames}:s={w}x{h}:fps={fps_i}")
        args = [ffmpeg, "-y", "-v", "error", "-i", str(src)]

    vf = _append_fx_filter(vf, fx)
    args += ["-vf", vf, "-an", "-c:v", "libx264", "-crf", str(crf), "-preset", preset,
             "-threads", str(threads), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)]
    run(args)
    return dst


def make_end_card(ffmpeg, workdir, dst_name, *, width=1080, height=1920, fps=24,
                  duration=2.4, text="第一集 完|门开了……下一秒谁在外面？|关注追更 · 第二集",
                  font=None, crf=18, preset="medium", threads=1):
    """生成商业漫剧片尾悬念追更黑场卡(支持 3 行主标/悬念钩子/追更引导，用 ASS 居中重击弹出)。"""
    workdir = Path(workdir)
    w, h, fps_i = int(width), int(height), int(fps)
    dur = max(1.2, float(duration))
    font_name = font or default_font()
    parts = [p.strip() for p in (text or "").split("|") if p.strip()]
    main_line = parts[0] if parts else "未完待续"
    hook_line = parts[1] if len(parts) > 1 else ""
    cta_line = parts[2] if len(parts) > 2 else "关注追更 · 下一集更精彩"

    main_sz = int(round((w * 0.095) if h > w else (h * 0.095)))
    hook_sz = int(round(main_sz * 0.56))
    cta_sz = int(round(main_sz * 0.44))

    ass_name = "_endcard.ass"
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,{font_name},{main_sz},&H0038D4FF,&H000000FF,&H00120B08,&H80000000,-1,0,0,0,100,100,6,0,1,4,2,5,60,60,0,1
Style: Hook,{font_name},{hook_sz},&H003A4BFF,&H000000FF,&H00100808,&H80000000,-1,0,0,0,100,100,3,0,1,3,2,5,60,60,0,1
Style: CTA,{font_name},{cta_sz},&H00E8EEFF,&H000000FF,&H00120B08,&H80000000,0,0,0,0,100,100,5,0,1,2,1,2,60,60,{int(round(h * 0.24))},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 2,{ass_timestamp(0.08)},{ass_timestamp(dur)},Main,,0,0,0,,{{\\pos({w // 2},{int(h * 0.41)})\\fad(120,250)\\fscx128\\fscy128\\t(0,180,\\fscx100\\fscy100)}}{_escape_ass(main_line)}
"""
    if hook_line:
        ass_text += (
            f"Dialogue: 2,{ass_timestamp(0.35)},{ass_timestamp(dur)},Hook,,0,0,0,,"
            f"{{\\pos({w // 2},{int(h * 0.51)})\\fad(220,250)}}{_escape_ass(hook_line)}\n"
        )
    if cta_line:
        ass_text += (
            f"Dialogue: 1,{ass_timestamp(0.65)},{ass_timestamp(dur)},CTA,,0,0,0,,"
            f"{{\\fad(260,250)}}{_escape_ass(cta_line)}\n"
        )
    (workdir / ass_name).write_text(ass_text, encoding="utf-8")

    # 深炭灰影院底幕 + 细金分隔线 + 轻微胶片颗粒 + ASS 居中重击字卡（避免被 blackdetect 误判为坏片全黑帧）
    bar_w = max(80, int(w * 0.42))
    bar_x = (w - bar_w) // 2
    bar_y = int(h * 0.46)
    vf = (
        f"drawbox=x={bar_x}:y={bar_y}:w={bar_w}:h=4:color=0xD4AF37@0.85:t=fill,"
        f"noise=alls=5:allf=t+u,"
        f"vignette=PI/5.2,"
        f"{build_ass_filter(ass_name)}"
    )
    run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x1e2230:s={w}x{h}:r={fps_i}:d={dur:.3f}",
        "-vf", vf, "-an",
        "-c:v", "libx264", "-crf", str(crf), "-preset", preset,
        "-threads", str(threads), "-pix_fmt", "yuv420p", *BT709_COLOR_ARGS,
        "-movflags", "+faststart",
        dst_name,
    ], cwd=workdir)
    try:
        (workdir / ass_name).unlink(missing_ok=True)
    except OSError:
        pass
    return workdir / dst_name
