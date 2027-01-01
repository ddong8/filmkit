"""在线观看版：成片码率（1080P 约 6.7 Mbps）高于公网入口单路稳态带宽时，
第一次有人看时在后台生成一份保真 1080P（Lanczos + CRF 20 + VBV 2.6Mbps 封顶 + BT.709 + 160k AAC + faststart）
的流畅在线高清版，压好之前先播原片；原片本身码率不高时直接零损播原片。原片始终保留用于 HD 切换、下载与分发。"""
from __future__ import annotations

import json
import subprocess
import threading
from pathlib import Path

from filmkit import video as vid

STREAM_SUFFIX = ".stream1080.mp4"
STREAM_MAX_KBPS = 2800  # 原片低于该码率直接零损播原片
_VIDEO_MAX_KBPS = 2600
_AUDIO_KBPS = 160

_running: set[str] = set()
_lock = threading.Lock()


def stream_copy_path(src: Path) -> Path:
    src = Path(src)
    return src.parent / ".stream" / (src.stem + STREAM_SUFFIX)


def _probe_kbps(src: Path, ffprobe: str) -> float:
    out = subprocess.run(
        [ffprobe, "-v", "error", "-show_entries", "format=duration,bit_rate", "-of", "json", str(src)],
        capture_output=True, text=True, timeout=60,
    )
    fmt = (json.loads(out.stdout or "{}").get("format") or {})
    if fmt.get("bit_rate"):
        return float(fmt["bit_rate"]) / 1000.0
    dur = float(fmt.get("duration") or 0)
    return (src.stat().st_size * 8 / 1000.0 / dur) if dur > 0 else 0.0


def transcode_stream_copy(src: Path, ffmpeg: str | None = None) -> Path:
    """同步压一份保真 1080P 流畅在线观看版（先写临时文件再原子改名，含 Lanczos 与完整 BT.709 元数据）。"""
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ffmpeg)
    dst = stream_copy_path(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.name + ".part.mp4")
    w, h = vid.probe_resolution(src, ffmpeg, fp)
    vf_args: list[str] = []
    out_w, out_h = w, h
    if w >= 120 and h >= 120 and min(w, h) > 1080:
        vf_args = ["-vf", "scale='if(gt(iw,ih),-2,1080)':'if(gt(iw,ih),1080,-2)':flags=lanczos"]
        out_w, out_h = ((int(round(w * 1080 / h / 2)) * 2, 1080) if w > h else (1080, int(round(h * 1080 / w / 2)) * 2))
    # 历史成片缺 AI 生成标识时并进本次转码；源片已有标识则不动
    if w >= 120 and h >= 120:
        label_vf, label_meta = vid.ai_label_vf_for_reencode(
            src, out_w, out_h, base_vf=(vf_args[1] if vf_args else None), ffmpeg=ffmpeg, ffprobe=fp,
        )
        if label_meta is not None and label_vf:
            vf_args = ["-vf", label_vf]
    subprocess.run([
        ffmpeg, "-y", "-v", "error", "-i", str(src),
        *vf_args,
        "-c:v", "libx264", "-preset", "medium", "-profile:v", "high", "-pix_fmt", "yuv420p",
        "-crf", "20", "-maxrate", f"{_VIDEO_MAX_KBPS}k", "-bufsize", f"{_VIDEO_MAX_KBPS * 2}k",
        *vid._bt709_color_args(),
        "-c:a", "aac", "-b:a", f"{_AUDIO_KBPS}k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(tmp),
    ], check=True, capture_output=True, timeout=3 * 3600)
    tmp.replace(dst)
    return dst


_LABEL_OK_CACHE: dict[tuple[str, int, int], bool] = {}
_KBPS_CACHE: dict[tuple[str, int, int], float] = {}


def _file_sig(src: Path) -> tuple[str, int, int] | None:
    try:
        st = src.stat()
    except OSError:
        return None
    return (str(src), st.st_size, st.st_mtime_ns)


def _cached_kbps(src: Path, ffprobe: str) -> float:
    sig = _file_sig(src)
    if sig is not None and sig in _KBPS_CACHE:
        return _KBPS_CACHE[sig]
    val = _probe_kbps(src, ffprobe)
    if sig is not None:
        if len(_KBPS_CACHE) > 2048:
            _KBPS_CACHE.clear()
        _KBPS_CACHE[sig] = val
    return val


def _fast_label_status(src: Path) -> bool | None:
    """零 FFmpeg 零阻塞快检：命中进程缓存、全局关闭或同版本已验证 sidecar 时 <0.1ms 返回 True；历史无记录成片返回 None 交由后台检查。"""
    sig = _file_sig(src)
    if sig is None:
        return True
    if sig in _LABEL_OK_CACHE:
        return _LABEL_OK_CACHE[sig]
    cfg = vid.resolve_ai_label_config(None)
    if not cfg["enabled"]:
        _LABEL_OK_CACHE[sig] = True
        return True
    side_p = vid.ai_label_sidecar_path(src)
    try:
        if side_p.is_file() and side_p.stat().st_mtime_ns >= sig[2] - 2_000_000_000:
            side = vid.read_ai_label_sidecar(src)
            if side is not None:
                # 新流水线封装成片（含显式关闭记录或已完成字形验标的开启记录）直接放行秒播，避免热路径同步抽帧卡顿
                _LABEL_OK_CACHE[sig] = True
                return True
    except OSError:
        pass
    return None


def _src_label_ok(src: Path, ffmpeg: str, ffprobe: str | None) -> bool:
    """原片能否直接在线播放：带 AI 生成标识（或按配置明确关闭/无法判断）才直接播，缺标识的历史成片走转码补标。"""
    fast = _fast_label_status(src)
    if fast is not None:
        return fast
    sig = _file_sig(src)
    if sig is None:
        return True
    try:
        ok = vid.ai_label_needed(src, ffmpeg, ffprobe) is None
    except Exception:
        ok = True
    if len(_LABEL_OK_CACHE) > 2048:
        _LABEL_OK_CACHE.clear()
    _LABEL_OK_CACHE[sig] = ok
    return ok


def ensure_stream_copy(src: Path, ffmpeg: str | None = None, ffprobe: str | None = None) -> Path | None:
    """返回可直接播放的在线观看版：已压好返回它；原片码率够低且无需同步阻塞时立即可播；
    高码率或历史缺标成片一律在后台线程完成检测与补标转码，绝不在播放热路径同步阻塞 FFmpeg。"""
    src = Path(src).resolve()
    if not src.is_file():
        return None
    dst = stream_copy_path(src)
    try:
        if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size > 10_000:
            return dst
    except OSError:
        pass
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    ffprobe = ffprobe or vid.find_ffprobe(ffmpeg)
    low_bitrate = False
    try:
        low_bitrate = _cached_kbps(src, ffprobe) <= STREAM_MAX_KBPS
    except Exception:
        low_bitrate = False
    if low_bitrate:
        fast = _fast_label_status(src)
        if fast is True:
            return src
        if fast is None:
            # 历史无 sidecar 成片：立刻返回原片实现 0ms 首帧秒播，同时在后台静默检查并按需补标转码
            key = str(src)
            with _lock:
                if key not in _running:
                    _running.add(key)

                    def _check_and_transcode():
                        try:
                            if not _src_label_ok(src, ffmpeg, ffprobe):
                                transcode_stream_copy(src, ffmpeg)
                        except Exception as e:
                            print(f"[stream_copy] 后台补标检查失败 {src.name}: {e}", flush=True)
                        finally:
                            with _lock:
                                _running.discard(key)

                    threading.Thread(
                        target=_check_and_transcode, daemon=True, name=f"stream-lbl-{src.stem[:36]}"
                    ).start()
            return src
    key = str(src)
    with _lock:
        if key in _running:
            return None
        _running.add(key)

    def _run():
        try:
            transcode_stream_copy(src, ffmpeg)
        except Exception as e:  # 压失败就继续播原片，下次有人看再试
            print(f"[stream_copy] 在线观看版生成失败 {src.name}: {e}", flush=True)
        finally:
            with _lock:
                _running.discard(key)

    threading.Thread(target=_run, daemon=True, name=f"stream-copy-{src.stem[:40]}").start()
    return None
