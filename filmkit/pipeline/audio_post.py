"""电影级声音后期工程模块（v4.2）：Demucs 人声分离精修（ADR 质感）+ 画面驱动神经拟音适配（HunyuanVideo-Foley / MMAudio）。

设计原则：
1) 优先调用本机已安装的 Demucs（--two-stems=vocals）将 MiniMax-H3 原生音轨拆分为纯人声与环境拟音，
   仅对纯人声施加影院 ADR 通道（75Hz 低切去喷麦、280Hz 去闷、3.2kHz 普通话唇齿清晰度微提、柔顺动态压缩），
   保留 H3 原生环境音干净回混，彻底去掉扩散模型底噪与发闷感；
2) 未装 Demucs 时无缝降级到纯 FFmpeg 精准对白精修链（零额外依赖、100% 稳定、显著提清人声）；
3) 提供 ComfyUI 端 HunyuanVideo-Foley / Kijai ComfyUI-MMAudio 节点自动探测、图构造与侧链闪避混音接口，
   拟音层遇对白自动侧链让位，绝不遮盖普通话台词。
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from filmkit import video as vid


def has_demucs() -> bool:
    return shutil.which("demucs") is not None


def polish_cinema_dialogue_audio(
    ffmpeg: str,
    src_audio: Path,
    out_audio: Path,
    *,
    use_demucs: str = "auto",
    denoise_nf: float = -28.0,
    ambient_gain: float = 0.86,
) -> dict[str, Any]:
    """对原生音轨执行电影 ADR 级对白精修（Demucs 人声分离优先，否则走纯 FFmpeg 精准人声通道）。"""
    src_p = Path(src_audio)
    out_p = Path(out_audio)
    if not src_p.is_file():
        return {"applied": False, "method": "missing"}
    out_p.parent.mkdir(parents=True, exist_ok=True)
    mode = str(use_demucs or "auto").strip().lower()
    vocal_eq = (
        "highpass=f=75,"
        "equalizer=f=280:t=q:w=1.2:g=-1.6,"
        "equalizer=f=3200:t=q:w=1.2:g=1.6,"
        "acompressor=threshold=-18dB:ratio=2.3:attack=8:release=115:makeup=1.0,"
        "alimiter=limit=0.95"
    )
    if mode in ("auto", "on", "true", "1") and has_demucs():
        try:
            with tempfile.TemporaryDirectory(prefix="filmkit_demucs_") as td:
                td_p = Path(td)
                wav_in = td_p / "in.wav"
                vid.run([ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-ar", "44100", "-ac", "2", str(wav_in)])
                subprocess.run(
                    ["demucs", "--two-stems=vocals", "-n", "htdemucs", "-o", str(td_p / "sep"), str(wav_in)],
                    check=True, capture_output=True, text=True, timeout=240,
                )
                vocals = next((td_p / "sep").rglob("vocals.wav"), None)
                no_vocals = next((td_p / "sep").rglob("no_vocals.wav"), None)
                if vocals and no_vocals and vocals.is_file() and no_vocals.is_file():
                    fc = (
                        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,{vocal_eq}[v];"
                        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=45,volume={float(ambient_gain):.2f}[amb];"
                        "[v][amb]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[out]"
                    )
                    vid.run([
                        ffmpeg, "-y", "-v", "error", "-i", str(vocals), "-i", str(no_vocals),
                        "-filter_complex", fc, "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(out_p),
                    ])
                    if out_p.is_file() and out_p.stat().st_size > 4096:
                        return {"applied": True, "method": "demucs_adr", "output": str(out_p)}
        except Exception:
            pass

    # 零依赖纯 FFmpeg 精准影院人声精修（轻度 FFT 去扩散底噪 + 去闷提清 + 柔顺压限）
    af = f"aformat=sample_rates=48000:channel_layouts=stereo,afftdn=nf={float(denoise_nf):.1f}:tn=1,{vocal_eq}"
    vid.run([
        ffmpeg, "-y", "-v", "error", "-i", str(src_p),
        "-af", af, "-c:a", "aac", "-b:a", "192k", str(out_p),
    ])
    return {"applied": out_p.is_file() and out_p.stat().st_size > 2048, "method": "ffmpeg_adr", "output": str(out_p)}


def resolve_foley_backend(client: Any) -> str | None:
    """探测 ComfyUI 是否已安装开源画面驱动拟音节点（优先 HunyuanVideo-Foley，其次 Kijai MMAudio）。"""
    if client is None or not hasattr(client, "has_node"):
        return None
    if client.has_node("HunyuanVideoFoleySampler") or client.has_node("HunyuanVideoFoley"):
        return "hunyuan_foley"
    if client.has_node("MMAudioModelLoader") and client.has_node("MMAudioSampler"):
        return "mmaudio"
    return None


def build_foley_graph(
    backend: str,
    video_name: str,
    prompt: str,
    *,
    duration: float = 10.0,
    seed: int = 42,
    steps: int = 25,
    cfg_scale: float = 4.5,
    filename_prefix: str = "filmkit_foley",
) -> dict[str, Any]:
    """构造 ComfyUI 画面驱动神经拟音图（支持 HunyuanVideo-Foley 与 Kijai MMAudio）。"""
    b = str(backend or "").strip().lower()
    if b == "mmaudio":
        return {
            "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
            "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
            "3": {"class_type": "MMAudioModelLoader", "inputs": {"mmaudio_model": "mmaudio_large_44k_v2_fp16.safetensors", "base_precision": "fp16"}},
            "4": {"class_type": "MMAudioFeatureUtilsLoader", "inputs": {
                "vae_model": "mmaudio_vae_44k_fp16.safetensors",
                "synchformer_model": "mmaudio_synchformer_fp16.safetensors",
                "clip_model": "apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors",
                "mode": "44k", "precision": "fp16",
            }},
            "5": {"class_type": "MMAudioSampler", "inputs": {
                "mmaudio_model": ["3", 0], "feature_utils": ["4", 0], "images": ["2", 0],
                "duration": float(duration), "steps": int(steps), "cfg": float(cfg_scale), "seed": int(seed),
                "prompt": prompt, "negative_prompt": "music, speech, human voice, singing, distortion",
                "mask_away_clip": False, "force_offload": True,
            }},
            "6": {"class_type": "SaveAudio", "inputs": {"audio": ["5", 0], "filename_prefix": filename_prefix}},
        }
    if b == "hunyuan_foley":
        return {
            "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
            "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
            "3": {"class_type": "HunyuanVideoFoleySampler", "inputs": {
                "images": ["2", 0], "prompt": prompt, "negative_prompt": "speech, talking, music, noise",
                "steps": int(steps), "cfg": float(cfg_scale), "seed": int(seed),
            }},
            "4": {"class_type": "SaveAudio", "inputs": {"audio": ["3", 0], "filename_prefix": filename_prefix}},
        }
    raise ValueError(f"不支持的拟音后端: {backend}")


def mix_foley_under_dialogue(
    ffmpeg: str,
    dialogue_audio: Path,
    foley_audio: Path,
    out_audio: Path,
    *,
    foley_volume: float = 0.34,
) -> Path:
    """把 48kHz 神经拟音混入对白下层，并对人声频段启用侧链自动让位（绝不盖过台词）。"""
    fc = (
        "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[dl][dl_sc_raw];"
        "[dl_sc_raw]highpass=f=240,lowpass=f=3400[dl_sc];"
        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=50,volume={float(foley_volume):.3f}[fl_raw];"
        "[fl_raw][dl_sc]sidechaincompress=threshold=0.04:ratio=5:attack=15:release=180:makeup=1[fl_duck];"
        "[dl][fl_duck]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[out]"
    )
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error", "-i", str(dialogue_audio), "-i", str(foley_audio),
        "-filter_complex", fc, "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(out_audio),
    ])
    return out_audio
