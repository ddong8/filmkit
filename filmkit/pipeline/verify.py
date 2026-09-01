"""成片质量自检:出片后自动跑,把「人耳才能发现的问题」变成可执行的检查。

三项检查(都基于**解码后的实际数据**,不信容器声称的时长):
  1. 可播放性:ffprobe 能读 + 有视频流
  2. 音轨截断:实际解码音频时长比**视频**短 >1s → 对白可能被切掉
     (撒谎容器/concat 截断的特征。注意:拿"实际 vs 容器声称"比没用,
      撒谎容器的声称本身就是错的,得拿视频当基准)
  3. 结尾人声截断:片尾 0.25s 仍有人声级能量 → 声音被硬切(warning)

用法:
  出片自动跑(make_film.py 末尾);或单独查任意成片:
  python make_film.py verify films/x/x_final.mp4
"""
import struct
import subprocess

from .. import video as vid

RMS_SPEECH = 1500.0   # 人声级 RMS 量级(对白在 1000~5000),结尾高于它=被切


def _probe(video, ffprobe):
    """返回 dict:video_dur / audio_dur / audio_sr / audio_ch。用 default 输出按 key 解析,
    不依赖 csv 列序(ffmpeg 版本间列序会变)。"""
    def probe(sel, entries):
        out = subprocess.run(
            [str(ffprobe), "-v", "error", "-select_streams", sel,
             "-show_entries", f"stream={entries}", "-of", "default=noprint_wrappers=1",
             str(video)], capture_output=True, text=True, errors="replace")
        d = {}
        for line in out.stdout.splitlines():
            if "=" in line:
                k, _, v = line.partition("=")
                d[k.strip()] = v.strip()
        return d

    a = probe("a:0", "duration,sample_rate,channels")
    v = probe("v:0", "duration")

    def f(k, d):
        try:
            return float(d.get(k, 0) or 0)
        except ValueError:
            return 0.0

    return {"video_dur": f("duration", v),
            "audio_dur": f("duration", a),
            "audio_sr": int(f("sample_rate", a)),
            "audio_ch": int(f("channels", a))}


def _decode(video, ffmpeg, sr, ch):
    """解码音轨到 s16le(重采样到 sr/ch),返回原始字节;无声返回 b""。"""
    out = subprocess.run(
        [str(ffmpeg), "-v", "error", "-i", str(video), "-vn",
         "-ar", str(sr), "-ac", str(ch), "-f", "s16le", "pipe:1"],
        capture_output=True)
    return out.stdout


def _rms_chunks(data, sr, ch, hop=0.25):
    """s16le → (总秒, [每 hop 秒 RMS 列表])。"""
    frames = len(data) // (2 * ch)
    step = int(sr * hop)
    rms = []
    for i in range(0, frames, step):
        chunk = data[i * 2 * ch:(i + step) * 2 * ch]
        if not chunk:
            break
        vals = struct.unpack("<" + "h" * (len(chunk) // 2), chunk)
        rms.append((sum(v * v for v in vals) / len(vals)) ** 0.5)
    return frames / sr, rms


def verify(video, ffmpeg=None, ffprobe=None):
    """返回 (ok, errors, warnings)。"""
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    ffprobe = ffprobe or vid.find_ffprobe(ffmpeg)
    errors, warnings = [], []

    info = _probe(video, ffprobe)
    v_dur = info["video_dur"]
    if v_dur <= 0:
        return False, [f"{video} 没有可解码的视频流"], warnings

    if info["audio_sr"]:
        data = _decode(video, ffmpeg, info["audio_sr"], info["audio_ch"])
        if data:
            actual, rms = _rms_chunks(data, info["audio_sr"], info["audio_ch"])
            # 2. 音轨截断:实际音频比视频短太多
            if v_dur - actual > 1.0:
                errors.append(
                    f"音轨截断:视频 {v_dur:.2f}s 但音频数据只有 {actual:.2f}s"
                    f"(容器声称 {info['audio_dur']:.2f}s)——对白可能没读完,查 concat/口型接音")
            # 3. 结尾人声
            if rms and rms[-1] > RMS_SPEECH:
                warnings.append(f"片尾 0.25s 仍有人声级能量(RMS {rms[-1]:.0f}),声音可能被硬切")
    return (not errors), errors, warnings


def run_check(video, ffmpeg=None, ffprobe=None):
    """打印结果,返回退出码(0 过 / 1 有 error)。"""
    ok, errors, warnings = verify(video, ffmpeg, ffprobe)
    print(f"=== 成片自检 {video} ===")
    for w in warnings:
        print(f"  [warn] {w}")
    if ok:
        print("  通过:可播放、音轨完整" + ("(有 warning,见上)" if warnings else ""))
    for e in errors:
        print(f"  [FAIL] {e}")
    if not ok:
        print("  修复后重跑即可(镜头产物都在,只重做拼接)。")
    return 0 if ok else 1
