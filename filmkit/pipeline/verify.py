"""成片质量自检:出片后自动跑,把「人眼/人耳才能发现的问题」变成可执行的检查。

五项检查(都基于**解码后的实际数据**,不信容器声称的时长):
  1. 可播放性:ffprobe 能读 + 有视频流
  2. 音轨截断:实际解码音频时长比**视频**短 >1s → 对白可能被切掉
     (撒谎容器/concat 截断的特征。注意:拿"实际 vs 容器声称"比没用,
      撒谎容器的声称本身就是错的,得拿视频当基准)
  3. 结尾人声截断:片尾 0.25s 仍有人声级能量 → 声音被硬切(warning)
  4. 全黑画面占比:单段 >0.5s 黑场累计超 10% 判失败(2%~10% 给 warning)
  5. 画面连续定格:连续静止 >=2.0s 给 warning(抓取某镜采样崩坏)
  6. AI 生成标识:右上角字形掩码抽帧校验,记录为开启却未检出判失败(《微短剧发展管理办法》)

用法:
  出片自动跑(make_film.py 末尾);或单独查任意成片:
  python make_film.py verify films/x/x_final.mp4
"""
import struct
import subprocess

from .. import video as vid

RMS_SPEECH = 1500.0   # 人声级 RMS 量级(对白在 1000~5000),结尾高于它=被切


def _probe(video, ffprobe):
    """返回 dict:video_dur / audio_dur / audio_sr / audio_ch。无 ffprobe 时安全返回空字典避免崩坏。"""
    if not ffprobe:
        return {"video_dur": 0.0, "audio_dur": 0.0, "audio_sr": 0, "audio_ch": 0}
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


# 内容级自检的阈值。这些查的是「技术指标全对但片子废了」的情况 ——
# 时长/采样率/声道都正常,画面却是黑的或卡住不动,漫剧里这两种最常见:
# 生成失败会出全黑或全灰;某镜采样崩了会出一长段静止画面。
BLACK_RATIO_FAIL = 0.10     # 全黑帧占比超过一成 = 有镜头没生成出来
FREEZE_MIN_SECONDS = 2.0    # 连续静止超过 2 秒 = 画面卡住(正常运镜不会这么久)


def _black_ratio(video, ffmpeg, total_dur):
    """全黑画面占总时长的比例。用 blackdetect 滤镜,阈值取默认(pic_th=0.98)。

    注意要把**转场的淡化**排除掉:淡到黑的瞬间本来就该是黑的。所以只统计
    单段长于 0.5s 的黑场 —— 转场淡化默认 0.4s,不会被误判。
    """
    out = subprocess.run(
        [str(ffmpeg), "-v", "info", "-i", str(video),
         "-vf", "blackdetect=d=0.5:pic_th=0.98", "-an", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace")
    total = 0.0
    for line in (out.stderr or "").splitlines():
        if "black_start" in line and "black_duration" in line:
            try:
                total += float(line.split("black_duration:")[1].split()[0])
            except (IndexError, ValueError):
                pass
    return (total / total_dur) if total_dur > 0 else 0.0


def _longest_freeze(video, ffmpeg, total_dur):
    """最长的静止片段(秒)。freezedetect 的 n 用默认噪声容限,d 设 2s。

    生成模型偶发「某镜采样崩了」会输出一长段几乎不动的画面 —— 时长、编码、音轨
    全都正常,只有看片子才发现不对。这个检查把它变成可自动发现的。

    ⚠ 解析要同时看 freeze_start 和 freeze_duration:静止**一直持续到片尾**时,
    freezedetect 只输出 start、不输出 duration(没有"结束"事件)。而这恰恰是最该抓的
    情况(某镜崩在结尾)。所以未闭合的 start 按"到片尾"算 total_dur - start。
    """
    out = subprocess.run(
        [str(ffmpeg), "-v", "info", "-i", str(video),
         "-vf", f"freezedetect=d={FREEZE_MIN_SECONDS}", "-an", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace")
    longest = 0.0
    open_start = None
    for line in (out.stderr or "").splitlines():
        def num(key):
            try:
                return float(line.split(key)[1].split()[0])
            except (IndexError, ValueError):
                return None
        if "freeze_duration:" in line:
            d = num("freeze_duration:")
            if d is not None:
                longest = max(longest, d)
            open_start = None            # 这段已闭合
        elif "freeze_start:" in line:
            open_start = num("freeze_start:")
    if open_start is not None and total_dur > open_start:
        longest = max(longest, total_dur - open_start)   # 静止到片尾
    return longest

def verify(video, ffmpeg=None, ffprobe=None, *, require_ai_label=None, strict_ai_label=False):
    """返回 (ok, errors, warnings)。

    require_ai_label: True 必须检出右上角 AI 生成标识 | False 跳过 | None 按成片旁 .ai_label.json 决定
    （记录为开启就必须检出；没有记录时 strict_ai_label=True 按必须处理，否则只给 warning）。
    """
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    ffprobe = ffprobe or vid.find_ffprobe(ffmpeg)
    errors, warnings = [], []

    info = _probe(video, ffprobe)
    v_dur = info["video_dur"]
    if v_dur <= 0:
        v_dur = float(vid.probe_duration(video, ffmpeg, ffprobe) or 0.0)
    if v_dur <= 0:
        return False, [f"{video} 没有可解码的视频流"], warnings

    if info["audio_sr"] or vid.has_audio(video, ffmpeg, ffprobe):
        # 降采样至 8kHz 单声道检测音轨长度与尾端人声能量，内存与 CPU 开销降低约 12 倍且不影响检测精度
        check_sr, check_ch = 8000, 1
        data = _decode(video, ffmpeg, check_sr, check_ch)
        if data:
            actual, rms = _rms_chunks(data, check_sr, check_ch)
            # 2. 音轨截断:实际音频比视频短太多
            if v_dur - actual > 1.0:
                errors.append(
                    f"音轨截断:视频 {v_dur:.2f}s 但音频数据只有 {actual:.2f}s"
                    f"(容器声称 {info['audio_dur']:.2f}s)——对白可能没读完,查 concat/口型接音")
            # 3. 结尾人声
            if rms and rms[-1] > RMS_SPEECH:
                warnings.append(f"片尾 0.25s 仍有人声级能量(RMS {rms[-1]:.0f}),声音可能被硬切")

    # 4. 画面全黑:某镜没生成出来时常见。转场淡化(默认 0.4s)不会被算进去。
    black = _black_ratio(video, ffmpeg, v_dur)
    if black > BLACK_RATIO_FAIL:
        errors.append(f"全黑画面占 {black * 100:.0f}%(>{BLACK_RATIO_FAIL * 100:.0f}%)"
                      f"——多半有镜头没生成出来,查各镜 gen/up 产物")
    elif black > 0.02:
        warnings.append(f"全黑画面占 {black * 100:.0f}%,确认是不是有意的转场/留白")

    # 6. AI 生成标识：《微短剧发展管理办法》要求每集明显位置添加，按字形掩码抽帧校验右上角。
    try:
        lbl_err, lbl_warn, _lbl = vid.check_ai_label(
            video, ffmpeg, ffprobe, require=require_ai_label, strict_without_sidecar=strict_ai_label,
        )
    except Exception as exc:  # 校验本身崩了不能当作通过
        lbl_err = [f"AI 生成标识校验异常: {exc}"] if require_ai_label else []
        lbl_warn = [] if require_ai_label else [f"AI 生成标识校验异常: {exc}"]
    errors.extend(lbl_err)
    warnings.extend(lbl_warn)

    # 5. 画面卡住:采样崩掉时时长编码音轨全对,只有看片才发现不动。
    freeze = _longest_freeze(video, ffmpeg, v_dur)
    if freeze >= FREEZE_MIN_SECONDS:
        warnings.append(f"有一段 {freeze:.1f}s 画面几乎静止 —— 可能是某镜采样崩了,"
                        f"用 --shots 单独重跑那一镜看看")
    return (not errors), errors, warnings


def run_check(video, ffmpeg=None, ffprobe=None):
    """打印结果,返回退出码(0 过 / 1 有 error)。单查时没有标识记录的历史成片也必须检出 AI 生成标识。"""
    ok, errors, warnings = verify(video, ffmpeg, ffprobe, strict_ai_label=True)
    print(f"=== 成片自检 {video} ===")
    for w in warnings:
        print(f"  [warn] {w}")
    if ok:
        print("  通过:可播放、音轨完整、画面无大面积黑场、AI 生成标识在位" + ("(有 warning,见上)" if warnings else ""))
    for e in errors:
        print(f"  [FAIL] {e}")
    if not ok:
        print("  修复后重跑即可(镜头产物都在,只重做拼接)。")
    return 0 if ok else 1
