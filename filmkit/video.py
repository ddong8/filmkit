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


SUBTITLE_PRESETS = {
    "manga_gold": {
        "primary": "&H00FFFFFF",
        "accent": "&H0038D4FF",      # 亮金角色标签 (ASS BGR 顺序)
        "outline": "&H00120B08",
        "shadow": "&H90000000",
        "outline_w": 5,
        "shadow_w": 2,
        "bold": -1,
        "anim": r"{\fad(80,100)\fscx90\fscy90\t(0,110,\fscx100\fscy100)}",
    },
    "cinema_sub": {
        "primary": "&H00F4F6FA",
        "accent": "&H00CBE0FF",
        "outline": "&H00101010",
        "shadow": "&HA8000000",
        "outline_w": 4,
        "shadow_w": 2,
        "bold": 0,
        "anim": r"{\fad(160,160)}",
    },
    "skit_variety": {
        "primary": "&H00FFFFFF",
        "accent": "&H0038D4FF",      # 轻综艺暖金高光 (ASS BGR)
        "outline": "&H0016100C",
        "shadow": "&H88000000",
        "outline_w": 5,
        "shadow_w": 2,
        "bold": -1,
        "anim": r"{\fad(60,80)\fscx94\fscy94\t(0,90,\fscx100\fscy100)}",
    },
    "cyber_neon": {
        "primary": "&H00FFFFFF",
        "accent": "&H00FFF04A",      # 赛博青色高光
        "outline": "&H00662000",
        "shadow": "&H90000000",
        "outline_w": 5,
        "shadow_w": 3,
        "bold": -1,
        "anim": r"{\fad(70,90)\fscx92\fscy92\t(0,100,\fscx100\fscy100)}",
    },
}


def _escape_ass(text):
    return (text or "").replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


_DEFAULT_HIGHLIGHT_KEYWORDS = (
    "破一条", "陪葬", "没有活人", "绝不开门", "离地三寸", "悬空", "滑开了",
    "死", "杀", "铁律", "禁忌", "封印", "血", "别回头", "闭眼",
)


def _highlight_ass_body(text, base_color, hi_color="&H003A4BFF", keywords=_DEFAULT_HIGHLIGHT_KEYWORDS):
    """给高能关键词加猩红/暖橙高亮与微放大，提升漫剧视觉抓眼力。"""
    escaped = _escape_ass(text)
    if not keywords:
        return escaped
    for kw in sorted({k for k in keywords if k}, key=len, reverse=True):
        ek = _escape_ass(kw)
        if ek in escaped:
            escaped = escaped.replace(
                ek, f"{{\\c{hi_color}\\fscx110\\fscy110}}{ek}{{\\c{base_color}\\fscx100\\fscy100}}"
            )
    return escaped


_CLAUSE_END_CHARS = set("，。！？；…!?,;")
_TRAIL_PUNCT_CHARS = set("，。！？；…!?,;”’」』》）\"')]")


def _split_punctuation_clauses(text, min_len=5):
    """按标点拆句，并将连续标点/闭引号（如 `？！`、`……`、`。”`）整体粘在前句末尾，杜绝下一句开头出现孤立标点。"""
    s = (text or "").strip()
    if not s:
        return []
    segs, buf = [], ""
    n = len(s)
    i = 0
    while i < n:
        ch = s[i]
        buf += ch
        i += 1
        if ch in _CLAUSE_END_CHARS:
            # 吸收紧随其后的连续标点或闭引号，避免把 `？！` 或 `……` 从中间劈开
            while i < n and s[i] in _TRAIL_PUNCT_CHARS:
                buf += s[i]
                i += 1
            if len(buf.strip()) >= min_len:
                segs.append(buf.strip())
                buf = ""
    if buf.strip():
        if segs and len(buf.strip()) <= 4:
            segs[-1] += buf.strip()
        else:
            segs.append(buf.strip())
    return segs


def _wrap_title_banner_line(line, max_chars=10):
    """把过长的中文片头标题自动按标点/中点平衡折行，防止竖屏 1080px 左右裁切。"""
    s = (line or "").strip()
    if len(s) <= max_chars:
        return [s] if s else []
    # 优先在标点或空格处靠近中点切分
    mid = len(s) / 2.0
    best_idx = -1
    best_dist = 1e9
    for idx, ch in enumerate(s):
        if ch in "，。、：；！？ ·—" and 2 <= idx + 1 <= len(s) - 2:
            dist = abs((idx + 1) - mid)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx + 1
    if best_idx > 0:
        left = s[:best_idx].strip()
        right = s[best_idx:].strip()
        if left and right:
            return _wrap_title_banner_line(left, max_chars) + _wrap_title_banner_line(right, max_chars)
    # 无标点时按均衡行宽切分
    n_lines = max(2, (len(s) + max_chars - 1) // max_chars)
    chunk = (len(s) + n_lines - 1) // n_lines
    return [s[j : j + chunk] for j in range(0, len(s), chunk) if s[j : j + chunk]]


def _split_subtitle_chunks(text, start, end, pause_points=None):
    """将超长单镜字幕按换行或标点拆成 2~3 段 1.4~3.0s 逐句卡点弹入，避免整段死挂屏幕。
    若提供 pause_points（由音频 silencedetect 检出的真实气口停顿绝对时间），
    自动将切分点吸附到最接近的真实停顿，实现音画毫秒级同步。
    """
    dur = max(0.1, float(end) - float(start))
    raw = (text or "").strip()
    if dur < 3.0 or len(raw.replace("\n", "")) <= 13:
        return [(start, end, raw)]

    # 提取开头角色名（如有），仅在第一句高亮显示，后续句保持干净紧凑
    spk, body = split_dialogue_speaker(raw)
    speaker_prefix = f"{spk}：" if spk else ""

    # 优先按显式换行拆；若只有一行则按中文标点簇拆（不劈开 `？！` / `……`）
    parts = [p.strip() for p in body.splitlines() if p.strip()]
    if len(parts) == 1:
        segs = _split_punctuation_clauses(parts[0], min_len=5)
        if len(segs) >= 2:
            parts = segs

    if len(parts) <= 1:
        return [(start, end, raw)]

    # 最多合并到 3 句，保证每句有充足阅读时间
    while len(parts) > 3:
        parts[-2] = parts[-2] + " " + parts[-1]
        parts.pop()

    weights = [max(4, len(p)) for p in parts]
    total_w = float(sum(weights))
    # 先按字数算出理想切分点，再吸附到真实语音气口停顿
    cuts = [float(start)]
    acc_w = 0.0
    pauses = sorted(float(t) for t in (pause_points or []) if float(start) + 0.5 < float(t) < float(end) - 0.5)
    used_pauses = set()
    for w in weights[:-1]:
        acc_w += w
        ideal = float(start) + dur * (acc_w / total_w)
        best = ideal
        best_dist = 0.75
        for pi, pt in enumerate(pauses):
            if pi in used_pauses or pt <= cuts[-1] + 0.55:
                continue
            dist = abs(pt - ideal)
            if dist < best_dist:
                best_dist = dist
                best = pt
                chosen_idx = pi
        if best != ideal:
            used_pauses.add(chosen_idx)
        cuts.append(min(float(end) - 0.4, max(cuts[-1] + 0.55, best)))
    cuts.append(float(end))

    out = []
    for i, seg in enumerate(parts):
        label = (speaker_prefix + seg) if (i == 0 and speaker_prefix) else seg
        out.append((cuts[i], cuts[i + 1], label))
    return out


def align_subtitle_words(
    text: str,
    start_sec: float,
    end_sec: float,
    *,
    audio_path=None,
    control_url: str = "",
    control_token: str = "",
    timeout: float = 30.0,
) -> list[tuple[float, float, str]]:
    """为单句字幕生成词级时间戳 [(w_start, w_end, token), ...]：
    1) 当提供 audio_path + 云端 GPU 控制端时，优先调用 /align-words（Whisper 词级强制对齐）；
    2) 离线/零依赖时按中文词素韵律权重与标点停顿自然切分，保证卡拉 OK 逐词高亮流畅跟嘴。
    """
    clean = (text or "").strip()
    st = float(start_sec)
    ed = max(st + 0.12, float(end_sec))
    if not clean:
        return []

    # 1) 可选云端 GPU Whisper 词级对齐（安全 fail-open，绝不阻塞出片）
    if audio_path and control_url and control_token:
        try:
            import base64
            import json
            import urllib.request
            ap = Path(audio_path)
            if ap.is_file() and ap.stat().st_size > 256:
                url = f"{str(control_url).strip().rstrip('/')}/align-words"
                payload = json.dumps({
                    "audio_b64": base64.b64encode(ap.read_bytes()).decode("ascii"),
                    "text": clean,
                    "language": "zh",
                }).encode("utf-8")
                req = urllib.request.Request(
                    url,
                    data=payload,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {str(control_token).strip()}",
                    },
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                words = data.get("words") or []
                if isinstance(words, list) and words:
                    parsed: list[tuple[float, float, str]] = []
                    span = ed - st
                    raw_end = max((float(w.get("end") or 0.0) for w in words), default=0.0)
                    scale = (span / raw_end) if raw_end > 0.1 else 1.0
                    for w in words:
                        tok = str(w.get("word") or w.get("text") or "")
                        if not tok:
                            continue
                        ws = st + max(0.0, float(w.get("start") or 0.0) * scale)
                        we = st + max(ws - st + 0.04, float(w.get("end") or (ws - st + 0.15)) * scale)
                        parsed.append((min(ed, ws), min(ed, we), tok))
                    if parsed:
                        return parsed
        except Exception:
            pass

    # 2) 零依赖韵律词素切分：中文按 1~2 字自然节拍、英文/数字按词整块，标点给合理气口停顿权重
    tokens: list[tuple[str, float]] = []
    i = 0
    n = len(clean)
    punct_pause = set("，,、；;。！？!?…：:")
    while i < n:
        ch = clean[i]
        if ch.isspace():
            i += 1
            continue
        if ch.isascii() and (ch.isalnum() or ch in "'_-"):
            j = i + 1
            while j < n and clean[j].isascii() and (clean[j].isalnum() or clean[j] in "'_-"):
                j += 1
            word = clean[i:j]
            tokens.append((word, max(1.0, len(word) * 0.42)))
            i = j
            continue
        if ch in punct_pause:
            if tokens:
                prev_tok, prev_w = tokens[-1]
                tokens[-1] = (prev_tok + ch, prev_w + (0.95 if ch in "。！？!?…" else 0.55))
            else:
                tokens.append((ch, 0.45))
            i += 1
            continue
        # 中文字符：凑成 2 字词组（末尾落单保持 1 字），避免单字跳闪太碎
        if i + 1 < n and (not clean[i + 1].isascii()) and (clean[i + 1] not in punct_pause) and (not clean[i + 1].isspace()):
            tokens.append((clean[i:i + 2], 2.0))
            i += 2
        else:
            tokens.append((ch, 1.05))
            i += 1

    if not tokens:
        return [(st, ed, clean)]
    total_w = sum(w for _, w in tokens) or 1.0
    dur = ed - st
    cur = st
    out: list[tuple[float, float, str]] = []
    for idx_t, (tok, w) in enumerate(tokens):
        nxt = ed if idx_t == len(tokens) - 1 else min(ed, cur + dur * (w / total_w))
        out.append((cur, max(cur + 0.03, nxt), tok))
        cur = nxt
    return out


def _build_karaoke_ass_line(line_text: str, start_sec: float, end_sec: float, *, word_timings=None) -> str:
    """把单行字幕编译成标准 ASS \\kf 逐词渐亮高亮语句。"""
    spans = word_timings if word_timings else align_subtitle_words(line_text, start_sec, end_sec)
    if not spans:
        return _escape_ass(line_text)
    parts: list[str] = []
    for ws, we, tok in spans:
        cs = max(4, int(round((float(we) - float(ws)) * 100.0)))
        parts.append(f"{{\\kf{cs}}}{_escape_ass(tok)}")
    return "".join(parts)


def write_ass(path, entries, *, width=1080, height=1920, preset="manga_gold",
              font=None, title_banner=None, split_sentences=True,
              highlight_keywords=None, subtitle_pauses=None, overlays=None,
              strip_speaker=False, top_badge=None, top_badge_dur=6.0,
              outro_badge=None, karaoke=False, word_timings=None):
    """生成商业漫剧/纯净电影/轻综艺段子风格的动态 ASS 字幕(安全区避让、音频气口对齐逐句弹入、可选词级 \\kf 卡点高亮、去说话人前缀与顶部/片尾花字)。"""
    p = SUBTITLE_PRESETS.get(preset, SUBTITLE_PRESETS["manga_gold"])
    font_name = font or default_font()
    vertical = height > width
    font_size = int(round((width * 0.058) if vertical else (height * 0.052)))
    title_size = int(round(font_size * 1.38))
    badge_size = int(round(font_size * 0.78))
    top_pill_size = int(round(font_size * 0.92))
    outro_size = int(round(font_size * 1.05))
    # 竖屏抬高到画面下 21% 黄金视觉区，避开抖音/小红书底部标题栏与进度条
    margin_v = int(round((height * 0.14) if vertical else (height * 0.08)))
    margin_lr = int(round(width * 0.07))
    kw_list = _DEFAULT_HIGHLIGHT_KEYWORDS if highlight_keywords is None else highlight_keywords
    # ASS \kf 卡拉 OK 规范：未读完时显示 SecondaryColour，读到对应词素平滑推进到 PrimaryColour
    def_primary = p['accent'] if karaoke else p['primary']
    def_secondary = p['primary'] if karaoke else "&H000000FF"

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {int(width)}
PlayResY: {int(height)}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{def_primary},{def_secondary},{p['outline']},{p['shadow']},{p['bold']},0,0,0,100,100,1,0,1,{p['outline_w']},{p['shadow_w']},2,{margin_lr},{margin_lr},{margin_v},1
Style: TitleCard,{font_name},{title_size},{p['accent']},&H000000FF,{p['outline']},{p['shadow']},-1,0,0,0,100,100,4,0,1,{p['outline_w'] + 1},3,8,{margin_lr},{margin_lr},{int(round(height * 0.13))},1
Style: RuleStamp,{font_name},{badge_size},&H00E8EEFF,&H000000FF,&H0012082A,&HC8080412,-1,0,0,0,100,100,2,0,3,14,0,8,{margin_lr},{margin_lr},{int(round(height * 0.15))},1
Style: TopSkitBadge,{font_name},{top_pill_size},&H0038D4FF,&H000000FF,&H00181210,&HB416100C,-1,0,0,0,100,100,2,0,3,12,0,8,{margin_lr},{margin_lr},{int(round(height * 0.075))},1
Style: OutroStamp,{font_name},{outro_size},&H0038D4FF,&H000000FF,&H00140E0A,&HCC140E0A,-1,0,0,0,100,100,3,0,3,14,0,5,{margin_lr},{margin_lr},0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev_lines = []
    if top_badge and str(top_badge).strip():
        tb_lines = _wrap_title_banner_line(str(top_badge).strip(), 11 if vertical else 18)
        tb_txt = r"\N".join(_escape_ass(x) for x in tb_lines)
        tb_end = max(2.5, float(top_badge_dur or 6.0))
        ev_lines.append(
            f"Dialogue: 2,{ass_timestamp(0.15)},{ass_timestamp(tb_end)},TopSkitBadge,,0,0,0,,"
            f"{{\\fad(180,260)\\fscx95\\fscy95\\t(0,140,\\fscx100\\fscy100)}}{tb_txt}"
        )
    if outro_badge and isinstance(outro_badge, (list, tuple)) and len(outro_badge) == 3:
        ob_st, ob_en, ob_raw = float(outro_badge[0]), float(outro_badge[1]), str(outro_badge[2] or "").strip()
        if ob_raw and ob_en > ob_st + 0.3:
            ob_lines = _wrap_title_banner_line(ob_raw, 11 if vertical else 18)
            ob_txt = r"\N".join(_escape_ass(x) for x in ob_lines)
            ev_lines.append(
                f"Dialogue: 2,{ass_timestamp(max(0.0, ob_st))},{ass_timestamp(ob_en)},OutroStamp,,0,0,0,,"
                f"{{\\fad(140,180)\\fscx110\\fscy110\\t(0,140,\\fscx100\\fscy100)}}{ob_txt}"
            )
    if title_banner:
        max_title_chars = 10 if vertical else 16
        if "|" in title_banner:
            main_raw, sub_raw = [x.strip() for x in title_banner.split("|", 1)]
            wrapped_main = []
            for ml in main_raw.splitlines():
                wrapped_main.extend(_wrap_title_banner_line(ml, max_title_chars))
            main_escaped = r"\N".join(_escape_ass(x) for x in wrapped_main) if wrapped_main else _escape_ass(main_raw)
            fs_prefix = f"{{\\fs{int(round(title_size * 0.86))}}}" if len(wrapped_main) >= 2 else ""
            t_txt = (
                f"{fs_prefix}{main_escaped}\\N"
                f"{{\\fs{int(round(title_size * 0.56))}\\c&H00E0E8FF&\\fsp6}}{_escape_ass(sub_raw)}"
            )
        else:
            wrapped_all = []
            for ml in title_banner.splitlines():
                wrapped_all.extend(_wrap_title_banner_line(ml, max_title_chars))
            t_body = r"\N".join(_escape_ass(x) for x in wrapped_all) if wrapped_all else _escape_ass(title_banner)
            fs_prefix = f"{{\\fs{int(round(title_size * 0.86))}}}" if len(wrapped_all) >= 2 else ""
            t_txt = f"{fs_prefix}{t_body}"
        ev_lines.append(
            f"Dialogue: 2,{ass_timestamp(0.25)},{ass_timestamp(3.0)},TitleCard,,0,0,0,,"
            f"{{\\fad(260,380)\\fscx90\\fscy90\\t(0,220,\\fscx100\\fscy100)}}{t_txt}"
        )

    for ov_start, ov_end, ov_text in (overlays or []):
        if not (ov_text or "").strip():
            continue
        ov_styled = _highlight_ass_body(ov_text.strip(), "&H00E8EEFF", hi_color="&H003A4BFF", keywords=("铁律", "第一条", "绝不开门", "高能", "警告", "离地三寸", "悬空", "滑开"))
        ev_lines.append(
            f"Dialogue: 1,{ass_timestamp(ov_start)},{ass_timestamp(ov_end)},RuleStamp,,0,0,0,,"
            f"{{\\fad(160,220)\\fscx112\\fscy112\\t(0,140,\\fscx100\\fscy100)}}{ov_styled}"
        )

    expanded = []
    for ei, (start, end, text) in enumerate(entries):
        cleaned = strip_speaker_prefix(text) if strip_speaker else text
        if not cleaned:
            continue
        pauses = subtitle_pauses[ei] if (subtitle_pauses and ei < len(subtitle_pauses)) else None
        if split_sentences:
            expanded.extend(_split_subtitle_chunks(cleaned, start, end, pause_points=pauses))
        else:
            expanded.append((start, end, cleaned))

    max_sub_chars = 14 if vertical else 24
    for exp_idx, (start, end, text) in enumerate(expanded):
        raw_lines = (text or "").splitlines()
        styled_lines = []
        ext_timings = (
            word_timings[exp_idx]
            if (word_timings and exp_idx < len(word_timings))
            else None
        )
        # 逐行折行并在 karaoke 模式下按行字符权重切分起止时间，使多行逐词顺序平滑高亮
        flat_wrapped: list[tuple[int, str]] = []
        for raw_ln in raw_lines:
            w_lns = _wrap_title_banner_line(raw_ln, max_chars=max_sub_chars) or [raw_ln]
            for wi, ln in enumerate(w_lns):
                flat_wrapped.append((wi, ln))
        total_chars = sum(max(1, len(ln)) for _, ln in flat_wrapped) or 1
        line_cur = float(start)
        span_dur = max(0.12, float(end) - float(start))
        for li, (wi, ln) in enumerate(flat_wrapped):
            line_end = float(end) if li == len(flat_wrapped) - 1 else min(
                float(end), line_cur + span_dur * (max(1, len(ln)) / total_chars)
            )
            spk, body = split_dialogue_speaker(ln) if wi == 0 and not strip_speaker else ("", ln)
            if karaoke:
                use_wt = ext_timings if (ext_timings and len(flat_wrapped) == 1) else None
                prefix_ass = f"{{\\kf8}}{_escape_ass(spk)}：" if spk else ""
                styled_lines.append(
                    prefix_ass + _build_karaoke_ass_line(body, line_cur, line_end, word_timings=use_wt)
                )
            elif spk:
                styled_lines.append(
                    f"{{\\c{p['accent']}}}{_escape_ass(spk)}：{{\\c{p['primary']}}}"
                    f"{_highlight_ass_body(body, p['primary'], keywords=kw_list)}"
                )
            else:
                styled_lines.append(_highlight_ass_body(ln, p['primary'], keywords=kw_list))
            line_cur = line_end
        joined = r"\N".join(styled_lines)
        ev_lines.append(
            f"Dialogue: 0,{ass_timestamp(start)},{ass_timestamp(end)},Default,,0,0,0,,{p['anim']}{joined}"
        )

    Path(path).write_text(header + "\n".join(ev_lines) + "\n", encoding="utf-8")
    return path


def escape_filter_path(path):
    """滤镜参数里的路径:反斜杠转正斜杠,再转义冒号、单引号及 FFmpeg 滤镜特殊符号。"""
    s = str(path).replace("\\", "/")
    for ch in (":", "'", "[", "]", ",", ";", "="):
        s = s.replace(ch, "\\" + ch)
    return s


def build_subtitle_filter(srt_name, style, fontsdir=None):
    parts = [f"subtitles={escape_filter_path(srt_name)}"]
    if fontsdir:
        parts.append(f"fontsdir={escape_filter_path(fontsdir)}")
    if style:
        parts.append("force_style='" + style.replace("'", "") + "'")
    return ":".join(parts)


def build_ass_filter(ass_name, fontsdir=None):
    parts = [f"ass={escape_filter_path(ass_name)}"]
    if fontsdir:
        parts.append(f"fontsdir={escape_filter_path(fontsdir)}")
    return ":".join(parts)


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


def probe_integrated_lufs(ffmpeg, audio_or_video_path) -> float | None:
    """用 FFmpeg EBU R128（ITU-R BS.1770）测量单镜综合响度（LUFS），比普通 RMS 更贴合人声主观响度。"""
    p = Path(audio_or_video_path)
    if not p.is_file():
        return None
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-v", "info", "-i", str(p), "-vn", "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    matches = re.findall(r"\bI:\s*(-?[0-9.]+)\s*LUFS", proc.stderr or "")
    if not matches:
        return None
    try:
        val = float(matches[-1])
        return val if -70.0 < val < 0.0 else None
    except ValueError:
        return None


def concat_audio(ffmpeg, workdir, segments, durations, out_name, ffprobe=None, *,
                 room_tone=False, room_tone_amp=0.0010,
                 jcut_sec=0.0, lcut_sec=0.0,
                 shot_audio_bridges=None, lip_sync_flags=None,
                 audio_segments=None, audio_durations=None,
                 shot_starts=None, cut_overlaps=None,
                 normalize_shots=True, shot_target_rms_db=-19.5,
                 shot_target_lufs=-18.0, shot_gains=None):
    """拼原生音轨。每段先解码重写成**诚实的 PCM wav**(不足视频时长的补齐静音),
    再拼接。返回 out_name 或 None。

    升级电影级逐镜响度对齐 + J-Cut / L-Cut 声画交错剪辑：
    - normalize_shots=True 时对每个有声镜头做温和有界响度归一化（统一对白响度，静音空镜不动，杜绝相邻镜头一轻一重）；
    - 当传入 audio_segments + audio_durations（如说话镜画面已提前切入反应镜，但 audio_durations[i] 保留完整台词原长）时，
      第 i 镜原声仍从视频起点 starts[i] 完整播放并自然延伸覆盖下一反应镜画面（0ms 口型零漂移 + 真电影 L-Cut）；
    - 在线对口型镜头（lip_sync=True）主音轨严格锚定在 start_i（0ms 口型零漂移），
      同时在切点前叠加柔和入镜环境/气口前导（J-Cut pre-lap）并在切点后自然延尾（L-Cut tail-carry）；
    - 非正面口型镜头（如空镜/反应切镜/画外音，lip_sync=False）支持真实 J-Cut 声音提前入画；
    - room_tone=True 时在全片铺一层极轻连续室内空气底噪（90-850Hz 粉红噪声 -65dBFS 级）。
    """
    workdir = Path(workdir)
    src_segs = list(audio_segments) if audio_segments else list(segments)
    src_durs = [float(d or 0.0) for d in (audio_durations if audio_durations else durations)]
    vid_durs = [float(d or 0.0) for d in durations]

    flags = [has_audio(workdir / s, ffmpeg, ffprobe) for s in src_segs]
    if not any(flags):
        return None
    pieces = []
    for index, (segment, duration, ok) in enumerate(zip(src_segs, src_durs, flags)):
        piece = f"_a{index:02d}.wav"
        args = [ffmpeg, "-y"]
        if ok:
            af_parts = [f"apad=whole_dur={duration:.3f}", f"atrim=0:{duration:.3f}", "highpass=f=55"]
            explicit_speech_flag = (
                lip_sync_flags[index]
                if (lip_sync_flags and index < len(lip_sync_flags) and lip_sync_flags[index] is not None)
                else None
            )
            shot_has_speech = True if explicit_speech_flag is None else bool(explicit_speech_flag)
            # 显式标记无词镜 (False) 绝不提增益；未提供标记时按 -28 LUFS 保护无词环境底噪；
            # 显式标记有声对白镜 (True) 允许轻声细语低至 -38 LUFS 温和提亮（上限 +5.5dB）。
            lufs_floor = -38.0 if explicit_speech_flag is True else -28.0
            if normalize_shots and shot_has_speech:
                lufs = probe_integrated_lufs(ffmpeg, workdir / segment)
                gain_db = 0.0
                if lufs is not None:
                    if lufs_floor <= lufs < -4.0:
                        gain_db = max(-6.0, min(5.5, float(shot_target_lufs) - lufs))
                else:
                    mv = probe_mean_volume_db(ffmpeg, workdir / segment)
                    if mv is not None and -30.0 <= mv < -5.0:
                        gain_db = max(-6.0, min(5.5, float(shot_target_rms_db) - mv))
                if abs(gain_db) >= 0.8:
                    af_parts.append(f"volume={gain_db:+.2f}dB")
                    af_parts.append("alimiter=limit=0.95:attack=3:release=40")
            # 在响度对齐之后执行剪辑师的增益，避免归一化抵消手工设置。
            if shot_gains and index < len(shot_gains):
                from .pipeline.keyframes import compile_audio_gain_af
                gain = compile_audio_gain_af(shot_gains[index])
                if gain:
                    af_parts.append(gain)
            if duration > 0.15:
                fade_out_st = max(0.0, duration - 0.010)
                af_parts.append("afade=t=in:st=0:d=0.008")
                af_parts.append(f"afade=t=out:st={fade_out_st:.3f}:d=0.010")
            args += ["-i", segment, "-vn", "-af", ",".join(af_parts)]
        else:
            args += ["-f", "lavfi", "-t", f"{duration:.3f}",
                     "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        args += ["-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", piece]
        run(args, cwd=workdir)
        pieces.append(piece)

    has_xfade_overlaps = bool(
        (shot_starts is not None and len(shot_starts) == len(vid_durs))
        or any(float(ov or 0.0) > 0.01 for ov in (cut_overlaps or []))
    )
    if shot_starts is not None and len(shot_starts) == len(vid_durs):
        computed_starts = [max(0.0, float(s)) for s in shot_starts]
    else:
        computed_starts = []
        cur_end_a = 0.0
        for idx_s, d_s in enumerate(vid_durs):
            ov_s = float(cut_overlaps[idx_s]) if (cut_overlaps and idx_s < len(cut_overlaps)) else 0.0
            st_s = max(0.0, cur_end_a - ov_s)
            computed_starts.append(st_s)
            cur_end_a = st_s + d_s
    total_dur = (computed_starts[-1] + vid_durs[-1]) if computed_starts else sum(vid_durs)
    out_is_wav = str(out_name).lower().endswith(".wav")
    out_codec = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"] if out_is_wav else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    has_true_lcut_overhang = any((ad - vd) > 0.05 for ad, vd in zip(src_durs, vid_durs))
    j_default = max(0.0, min(0.55, float(jcut_sec or 0.0)))
    l_default = max(0.0, min(0.65, float(lcut_sec or 0.0)))
    has_bridges = bool(
        len(pieces) >= 2 and (
            has_xfade_overlaps
            or has_true_lcut_overhang
            or j_default >= 0.06
            or l_default >= 0.06
            or any(str(b or "").strip().lower() in ("jcut", "lcut", "jlcut", "crossfade") for b in (shot_audio_bridges or []))
        )
    )

    if has_bridges and total_dur > 0.6:
        inputs = []
        chains = []
        mix_labels = []
        starts = list(computed_starts)

        n = len(pieces)
        for i, (piece, dur, v_dur, ok) in enumerate(zip(pieces, src_durs, vid_durs, flags)):
            inputs += ["-i", piece]
            if not ok or dur <= 0.05:
                continue
            d_i = dur
            st_i = starts[i]
            end_i = st_i + d_i
            overhang_i = max(0.0, d_i - v_dur)
            bridge_i = (
                str(shot_audio_bridges[i]).strip().lower()
                if (shot_audio_bridges and i < len(shot_audio_bridges) and shot_audio_bridges[i])
                else ""
            )
            lip_i = (
                bool(lip_sync_flags[i])
                if (lip_sync_flags and i < len(lip_sync_flags) and lip_sync_flags[i] is not None)
                else True
            )

            want_j = j_default if bridge_i in ("", "jcut", "jlcut", "crossfade") else 0.0
            if bridge_i in ("jcut", "jlcut", "crossfade") and want_j < 0.06:
                want_j = 0.28
            if bridge_i in ("none", "hard"):
                want_j = 0.0

            want_l = l_default if bridge_i in ("", "lcut", "jlcut", "crossfade") else 0.0
            if bridge_i in ("lcut", "jlcut", "crossfade") and want_l < 0.06:
                want_l = 0.32
            if bridge_i in ("none", "hard") or overhang_i > 0.08:
                # 已执行真语音 L-Cut 延尾时不再叠加额外尾音复制，保持台词绝对纯净
                want_l = 0.0

            j_ov = 0.0
            if i > 0 and want_j >= 0.06:
                j_ov = min(want_j, d_i * 0.25, vid_durs[i - 1] * 0.25)
                if j_ov < 0.06:
                    j_ov = 0.0

            l_ov = 0.0
            if i < n - 1 and want_l >= 0.06:
                l_ov = min(want_l, d_i * 0.25, vid_durs[i + 1] * 0.25)
                if l_ov < 0.06:
                    l_ov = 0.0

            # 仅对非对白环境镜允许真实 J-Cut 声音提前入画；严禁对台词复制低通复播制造“口吃鬼影回声”。
            # 正面口型镜头严锁 start_i 零漂移，真语音 L-Cut 延尾已由未裁音频 overhang 自然覆盖下一反应镜。
            true_shift_j = bool(j_ov >= 0.06 and not lip_i)
            main_start = max(0.0, st_i - j_ov) if true_shift_j else st_i
            main_ms = int(round(main_start * 1000))
            chains.append(
                f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"adelay={main_ms}|{main_ms}[am{i}]"
            )
            mix_labels.append(f"[am{i}]")

        if room_tone:
            rt_idx = len(pieces)
            amp = max(0.0002, min(0.005, float(room_tone_amp or 0.0010)))
            fade_out_st = max(0.0, total_dur - 0.35)
            inputs += [
                "-f", "lavfi", "-t", f"{total_dur:.3f}",
                "-i", f"anoisesrc=color=pink:sample_rate=48000:amplitude={amp:.5f}",
            ]
            chains.append(
                f"[{rt_idx}:a]highpass=f=90,lowpass=f=850,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.20,afade=t=out:st={fade_out_st:.3f}:d=0.35[rt]"
            )
            mix_labels.append("[rt]")

        if mix_labels:
            chains.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:normalize=0,"
                f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
                "aformat=sample_rates=48000:channel_layouts=stereo[a]"
            )
            run([
                ffmpeg, "-y", "-v", "error",
                *inputs,
                "-filter_complex", ";".join(chains),
                "-map", "[a]",
                *out_codec, out_name,
            ], cwd=workdir)
            return out_name

    (workdir / "_alist.txt").write_text("".join(f"file '{p}'\n" for p in pieces), encoding="utf-8")
    if room_tone and total_dur > 0.6:
        fade_out_st = max(0.0, total_dur - 0.35)
        amp = max(0.0002, min(0.005, float(room_tone_amp or 0.0010)))
        fc = (
            f"[1:a]highpass=f=90,lowpass=f=850,aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.20,afade=t=out:st={fade_out_st:.3f}:d=0.35[rt];"
            f"[0:a][rt]amix=inputs=2:duration=first:normalize=0,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[a]"
        )
        run([
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", "_alist.txt",
            "-f", "lavfi", "-t", f"{total_dur:.3f}",
            "-i", f"anoisesrc=color=pink:sample_rate=48000:amplitude={amp:.5f}",
            "-filter_complex", fc, "-map", "[a]",
            *out_codec, out_name,
        ], cwd=workdir)
    else:
        run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", "_alist.txt",
             *out_codec, out_name], cwd=workdir)
    return out_name


EMOTION_BGM_GAIN: dict[str, float] = {
    "silence": 0.16,
    "pause": 0.18,
    "breath": 0.25,
    "setup": 0.78,
    "daily": 0.76,
    "calm": 0.75,
    "tension": 0.98,
    "conflict": 1.02,
    "suspense": 0.96,
    "twist": 1.15,
    "reveal": 1.12,
    "punchline": 1.10,
    "climax": 1.22,
    "emotional": 1.18,
    "peak": 1.22,
    "heal": 0.92,
    "warm": 0.90,
    "outro": 0.85,
    "resolution": 0.88,
}


_VACUUM_PAYOFF_EMOTIONS = frozenset({"reveal", "twist", "climax", "peak", "punchline"})


def infer_bgm_vacuum_points(
    shots: list[dict],
    shot_starts: list[float],
    durations: list[float],
    *,
    min_gap_sec: float = 5.0,
    max_points: int = 3,
) -> list[float]:
    """自动识别反转/揭晓/高潮爆发前的精确时间点，用于在前 0.65~0.85s 制造「音乐抽空留白（Audio Vacuum）」。"""
    if not shots or not shot_starts or not durations:
        return []
    raw_pts: list[float] = []
    prev_emo = ""
    for si, s in enumerate(shots):
        if not isinstance(s, dict) or si >= len(shot_starts) or si >= len(durations):
            continue
        st_i = float(shot_starts[si])
        dur_i = float(durations[si])
        emo = str(s.get("emotion") or "").strip().lower()
        beats = [b for b in (s.get("beats") or []) if isinstance(b, dict)]
        if emo in _VACUUM_PAYOFF_EMOTIONS:
            if beats and len(beats) >= 2:
                # 整场戏内有多个节拍时，在最后爆点拍切入瞬间前抽空 BGM，爆发力最强
                payoff_at = max(0.0, float(beats[-1].get("at") or 0.0))
                cand = st_i + payoff_at if payoff_at >= 1.2 else st_i
                if cand >= 1.2 and cand < st_i + dur_i - 0.3:
                    raw_pts.append(round(cand, 3))
            elif st_i >= 1.2 and prev_emo not in _VACUUM_PAYOFF_EMOTIONS:
                raw_pts.append(round(st_i, 3))
        if emo:
            prev_emo = emo

    selected: list[float] = []
    gap = max(2.0, float(min_gap_sec))
    for pt in sorted(raw_pts):
        if len(selected) >= max(1, int(max_points)):
            break
        if all(abs(pt - prev) >= gap for prev in selected):
            selected.append(pt)
    return selected


def _build_vacuum_envelope_factor(vp: float, vac_sec: float, vac_gain: float, total_dur: float) -> str | None:
    """为单个爆点时刻 vp 构造平滑的 FFmpeg 乘法包络因子：前 vac_sec 骤降至 vac_gain，爆发瞬间推升至 1.18x 后回落 1.0。"""
    vd = max(0.35, min(1.10, float(vac_sec)))
    vg = max(0.01, min(0.35, float(vac_gain)))
    t_end = float(vp)
    t_start = max(0.05, t_end - vd)
    if t_end - t_start < 0.30 or t_end >= total_dur - 0.15:
        return None
    r_dn = min(0.08, (t_end - t_start) * 0.25)
    r_up = min(0.06, (t_end - t_start) * 0.20)
    t_dn_end = t_start + r_dn
    t_up_start = max(t_dn_end + 0.05, t_end - r_up)
    t_surge_end = min(total_dur, t_end + 0.45)
    dn_slope = (vg - 1.0) / max(1e-4, r_dn)
    up_slope = (1.18 - vg) / max(1e-4, t_end - t_up_start)
    surge_d = max(0.08, t_surge_end - t_end)
    sg_slope = (1.0 - 1.18) / surge_d
    return (
        f"if(between(t,{t_start:.3f},{t_dn_end:.3f}),(1.000+{dn_slope:.4f}*(t-{t_start:.3f})),"
        f"if(between(t,{t_dn_end:.3f},{t_up_start:.3f}),{vg:.3f},"
        f"if(between(t,{t_up_start:.3f},{t_end:.3f}),({vg:.3f}+{up_slope:.4f}*(t-{t_up_start:.3f})),"
        f"if(between(t,{t_end:.3f},{t_surge_end:.3f}),(1.180+{sg_slope:.4f}*(t-{t_end:.3f})),1.000))))"
    )


def build_emotion_bgm_filter(
    durations,
    emotions=None,
    *,
    auto_arc=True,
    vacuum_points=None,
    auto_vacuum=True,
    vacuum_sec=0.72,
    vacuum_gain=0.04,
):
    """按逐镜情绪弧线构造平滑动态 BGM 音量包络滤镜（铺垫 -> 升温 -> 反转前 0.72s 音乐抽空 -> 高潮 1.18x 爆发推起 -> 收口）。

    返回可直接拼在 BGM 滤镜链上的 `volume='<expr>':eval=frame` 字符串或 None。
    """
    n = len(durations or [])
    if n < 2:
        return None
    raw_em = list(emotions or [])
    gains: list[float] = []
    has_explicit = any(str(e or "").strip().lower() in EMOTION_BGM_GAIN for e in raw_em)
    if has_explicit:
        for i in range(n):
            key = str(raw_em[i] if i < len(raw_em) else "").strip().lower()
            gains.append(EMOTION_BGM_GAIN.get(key, 0.92))
    elif auto_arc and n >= 4:
        # 自动生成标准三幕微短剧情绪包络（前 30% 铺垫、中段冲突升温、70%~85% 反转高潮推起、尾镜柔和收束）
        for i in range(n):
            pos = i / max(1, n - 1)
            if pos < 0.30:
                gains.append(0.78)
            elif pos < 0.65:
                gains.append(0.98)
            elif pos < 0.88:
                gains.append(1.16)
            else:
                gains.append(0.88)
    else:
        return None

    # 构造带 0.35s 线性平滑过渡的分段表达式（从后向前嵌套 if(lt(t,...))，杜绝台阶跳变爆音）
    segments_t = []
    clock = 0.0
    for d, g in zip(durations, gains):
        d_f = max(0.05, float(d or 0.0))
        segments_t.append((clock, clock + d_f, g))
        clock += d_f
    total_dur = clock

    eff_vacuums: list[float] = []
    if vacuum_points is not None:
        for vp in sorted(float(x) for x in vacuum_points if x is not None):
            if 0.6 <= vp < total_dur - 0.15 and all(abs(vp - prev) >= 2.0 for prev in eff_vacuums):
                eff_vacuums.append(vp)
                if len(eff_vacuums) >= 4:
                    break
    elif auto_vacuum and has_explicit:
        prev_key = ""
        for idx, (t0, _t1, _g) in enumerate(segments_t):
            key = str(raw_em[idx] if idx < len(raw_em) else "").strip().lower()
            if (
                idx > 0
                and key in _VACUUM_PAYOFF_EMOTIONS
                and prev_key not in _VACUUM_PAYOFF_EMOTIONS
                and prev_key not in ("pause", "silence", "breath")
                and t0 >= 1.2
                and all(abs(t0 - prev) >= 5.0 for prev in eff_vacuums)
            ):
                eff_vacuums.append(t0)
                if len(eff_vacuums) >= 3:
                    break
            if key:
                prev_key = key

    if max(gains) - min(gains) < 0.05 and not eff_vacuums:
        return None

    expr = f"{segments_t[-1][2]:.3f}"
    for idx in range(len(segments_t) - 2, -1, -1):
        t0, t1, g_cur = segments_t[idx]
        _, _, g_nxt = segments_t[idx + 1]
        ramp = min(0.35, (t1 - t0) * 0.30)
        if abs(g_nxt - g_cur) >= 0.03 and ramp >= 0.06:
            r_start = t1 - ramp
            slope = (g_nxt - g_cur) / ramp
            ramp_expr = f"({g_cur:.3f}+{slope:.4f}*(t-{r_start:.3f}))"
            expr = f"if(lt(t,{r_start:.3f}),{g_cur:.3f},if(lt(t,{t1:.3f}),{ramp_expr},{expr}))"
        else:
            expr = f"if(lt(t,{t1:.3f}),{g_cur:.3f},{expr})"

    vac_factors = [
        fac for vp in eff_vacuums
        if (fac := _build_vacuum_envelope_factor(vp, float(vacuum_sec), float(vacuum_gain), total_dur))
    ]
    if vac_factors:
        expr = f"({expr})*" + "*".join(f"({f})" for f in vac_factors)
    return f"volume='{expr}':eval=frame"


def make_sfx_track(ffmpeg, workdir, items, out_name, total=None):
    """把各镜点状 SFX 音效按精确起始时间摆到整轨上，输出 48kHz 真立体声轨道。

    items: [(start_seconds, audio_path, volume), ...]
    """
    if not items:
        return None
    workdir = Path(workdir)
    inputs = []
    chains = []
    for i, (start, path, vol) in enumerate(items):
        inputs += ["-i", str(path)]
        ms = max(0, int(round(float(start) * 1000)))
        chains.append(
            f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={float(vol):.2f},adelay={ms}|{ms}[s{i}]"
        )
    labels = "".join(f"[s{i}]" for i in range(len(items)))
    chains.append(
        f"{labels}amix=inputs={len(items)}:duration=longest:normalize=0,"
        "aformat=sample_rates=48000:channel_layouts=stereo[out]"
    )
    args = [ffmpeg, "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(chains), "-map", "[out]"]
    if total:
        args += ["-t", f"{float(total):.3f}"]
    out_is_wav = str(out_name).lower().endswith(".wav")
    codec_args = (
        ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
        if out_is_wav
        else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    )
    args += [*codec_args, out_name]
    run(args, cwd=workdir)
    return out_name


def build_transition_filter(durations, kind="fade", dur=0.4, shot_transitions=None):
    """镜与镜之间的转场。支持全局默认 kind 与逐镜 shot_transitions 覆盖:
    - 'cut' / 'none': 干净硬切(同场景紧迫连贯,不黑屏)
    - 'flash': 0.14s 惊悚闪白冲击(高潮揭晓/反转瞬间)
    - 'fade': 黑场淡出淡入(时空/大场景切换)
    不改总时长,保证字幕与音轨时间轴 100% 精准对齐。
    """
    if len(durations) < 2:
        return None
    if not shot_transitions and (kind in (None, "none", "cut") or dur <= 0):
        return None

    parts = []
    clock = 0.0
    n = len(durations)
    for i, d in enumerate(durations):
        if d <= 0:
            continue
        tr_in = (shot_transitions[i] if (shot_transitions and i < len(shot_transitions) and shot_transitions[i]) else kind) or "cut"
        tr_next = (shot_transitions[i + 1] if (shot_transitions and i + 1 < len(shot_transitions) and shot_transitions[i + 1]) else kind) or "cut"
        step = min(max(0.08, float(dur or 0.3)), d / 3.0)

        if i > 0:
            if tr_in == "fade":
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={step:.3f}"
                    f":enable='between(t,{clock:.3f},{clock + step:.3f})'"
                )
            elif tr_in == "dip_black":
                dstep = min(0.18, d / 4.0)
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={dstep:.3f}"
                    f":enable='between(t,{clock:.3f},{clock + dstep:.3f})'"
                )
            elif tr_in in ("flash", "whip_flash"):
                fstep = min(0.12 if tr_in == "whip_flash" else 0.16, d / 4.0)
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={fstep:.3f}:color=white"
                    f":enable='between(t,{clock:.3f},{clock + fstep:.3f})'"
                )
        if i < n - 1:
            if tr_next == "fade":
                st = clock + d - step
                parts.append(
                    f"fade=t=out:st={st:.3f}:d={step:.3f}"
                    f":enable='between(t,{st:.3f},{clock + d:.3f})'"
                )
            elif tr_next == "dip_black":
                dstep = min(0.16, d / 4.0)
                st = clock + d - dstep
                parts.append(
                    f"fade=t=out:st={st:.3f}:d={dstep:.3f}"
                    f":enable='between(t,{st:.3f},{clock + d:.3f})'"
                )
        clock += d
    return ",".join(parts) if parts else None


def _measure_loudnorm_linear_params(
    ffmpeg,
    workdir,
    input_args: list[str],
    audio_chains: list[str],
    mix_tail: str,
    *,
    target_lufs: float = -15.0,
    total: float | None = None,
) -> dict[str, str] | None:
    """用纯音频空跑 Pass 1 测出整片真实响度指标，供 Pass 2 以 linear=true 纯线性恒定增益校准（消除单遍动态 AGC 底噪抽吸）。"""
    import json as _json
    import math as _math

    m_chains = [*audio_chains, f"{mix_tail},loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=8:print_format=json[a_m]"]
    cmd = [ffmpeg, "-y", "-hide_banner", "-nostats", *input_args, "-filter_complex", ";".join(m_chains), "-map", "[a_m]", "-vn"]
    if total and float(total) > 0:
        cmd += ["-t", f"{float(total):.3f}"]
    cmd += ["-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=120)
    except Exception:
        return None
    stderr = proc.stderr or ""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr)
    if not matches:
        return None
    try:
        data = _json.loads(matches[-1])
        vals = {
            "measured_I": float(data["input_i"]),
            "measured_TP": float(data["input_tp"]),
            "measured_LRA": float(data["input_lra"]),
            "measured_thresh": float(data["input_thresh"]),
            "offset": float(data["target_offset"]),
        }
    except Exception:
        return None
    if any(not _math.isfinite(v) for v in vals.values()):
        return None
    if vals["measured_I"] <= -70.0 or vals["measured_I"] >= 10.0:
        return None
    return {k: f"{v:.2f}" for k, v in vals.items()}


def normalize_first_frame_image(
    ffmpeg,
    src_path,
    dst_path,
    width: int,
    height: int,
    *,
    ffprobe=None,
) -> Path:
    """将首帧图无变形等比居中裁切至目标画布精确像素（如 756x1344 -> 768x1344），消除视频模型补边造成的顶部/边缘细黑条。"""
    src = Path(src_path).resolve()
    if not src.is_file():
        return src
    tw, th = int(width), int(height)
    if tw <= 0 or th <= 0:
        return src
    try:
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            sw, sh = im.size
            if sw == tw and sh == th:
                return src
            dst = Path(dst_path).resolve()
            if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size > 2048:
                try:
                    with Image.open(dst) as dim:
                        if dim.size == (tw, th):
                            return dst
                except Exception:
                    pass
            dst.parent.mkdir(parents=True, exist_ok=True)
            fitted = ImageOps.fit(im.convert("RGB"), (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            tmp = dst.with_suffix(".tmp.jpg")
            fitted.save(tmp, format="JPEG", quality=95, subsampling=0)
            os.replace(tmp, dst)
            return dst
    except Exception:
        pass
    try:
        sw, sh = probe_resolution(src, ffmpeg, ffprobe)
        if sw == tw and sh == th:
            return src
        dst = Path(dst_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,crop={tw}:{th}"
        run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(dst)])
        if dst.is_file() and dst.stat().st_size > 2048:
            return dst
    except Exception:
        pass
    return src


def _build_crossfade_looped_bgm(
    ffmpeg,
    bgm_path: Path,
    out_wav: Path,
    target_dur: float,
    *,
    crossfade_sec: float = 1.5,
) -> Path | None:
    """将短于成片的 BGM 用 acrossfade 平滑交叉淡化拼接为无损 WAV 循环轨，彻底替代 -stream_loop -1 的生硬跳拍。"""
    import math as _math

    src_dur = float(probe_duration(bgm_path, ffmpeg) or 0.0)
    tgt = float(target_dur or 0.0)
    if src_dur <= 0.2 or tgt <= 0.0 or src_dur >= tgt - 0.05:
        return None
    xf = min(float(crossfade_sec), max(0.15, src_dur * 0.35))
    step = max(0.10, src_dur - xf)
    n_copies = max(2, int(_math.ceil((tgt - src_dur) / step)) + 1)
    if n_copies > 32:
        return None
    labels = [f"[bl{k}]" for k in range(n_copies)]
    chains = [f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit={n_copies}{''.join(labels)}"]
    prev = labels[0]
    for k in range(1, n_copies):
        nxt = f"[bm{k}]" if k < n_copies - 1 else "[bloop_raw]"
        chains.append(f"{prev}{labels[k]}acrossfade=d={xf:.3f}:c1=tri:c2=tri{nxt}")
        prev = nxt
    chains.append(f"{prev}atrim=0:{tgt:.3f},asetpts=PTS-STARTPTS[out]")
    try:
        run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(bgm_path),
            "-filter_complex", ";".join(chains),
            "-map", "[out]",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
            str(out_wav),
        ])
    except FFmpegError:
        return None
    return out_wav if (out_wav.is_file() and out_wav.stat().st_size > 1024) else None


def finalize(ffmpeg, workdir, video_name, out_name, *, subtitle_filter=None, native_audio=None,
             bgm=None, dialogue_audio=None, sfx_audio=None, bgm_volume=0.35, native_volume=0.6,
             fade_out=2.5, total=None, crf=18, preset="medium", threads=1,
             transition_filter=None, duck_bgm=True, loudnorm=True, target_lufs=-15.0,
             film_finish=False, video_fade_out=0.0, output_fps=None, strip_metadata=True,
             bgm_emotion_filter=None, bgm_vocal_pocket=True, suppress_native_speech=False,
             room_tone_audio=None, room_tone_volume=0.06, film_mastering=None, approved_audio=None):
    """最后一道:全片电影母带收口 + 烧字幕 + 可选自然淡出/帧率规整 + 48kHz真立体声混音（支持 BGM acrossfade 平滑交叉循环、人声频段 2.2kHz 让位雕刻、同场景连续底噪 Room Tone 黏合、原生与外置对白双通道闪避及情绪包络）+ 净身元数据 + BT.709 h264/faststart。"""
    import uuid as _uuid

    workdir_p = Path(workdir)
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
