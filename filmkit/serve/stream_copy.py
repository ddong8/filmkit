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
    if w >= 120 and h >= 120 and min(w, h) > 1080:
        vf_args = ["-vf", "scale='if(gt(iw,ih),-2,1080)':'if(gt(iw,ih),1080,-2)':flags=lanczos"]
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


def ensure_stream_copy(src: Path, ffmpeg: str | None = None, ffprobe: str | None = None) -> Path | None:
    """返回可直接播放的在线观看版：已压好返回它；原片码率够低返回原片；否则在后台开压并返回 None（先播原片）。"""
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
    try:
        if _probe_kbps(src, ffprobe) <= STREAM_MAX_KBPS:
            return src
    except Exception:
        pass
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
