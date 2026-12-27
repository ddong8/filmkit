"""电影级声音后期工程模块（v4.3）：
1) 4 级渐进式影院 ADR 对白精修（polish_cinema_dialogue_audio）：
   - 优先级 1：远端 Colab GPU /enhance-dialogue（阿里 ModelScope ClearerVoice-Studio MossFormer2_SE_48K，
     把 MiniMax-H3 32kHz 原生对白做 48kHz 神经去混响/去 AI 声码器闷糊，再与原环境底噪微混保持电影呼吸感）；
   - 优先级 2：本机 clearvoice（MossFormer2_SE_48K）；
   - 优先级 3：本机 Demucs（--two-stems=vocals）人声分离精修；
   - 优先级 4：零依赖高精度 FFmpeg ADR 人声链（afftdn + 75Hz 低切 + 280Hz 去闷 + 3.2kHz 清晰度 + 柔和压限）。
2) 画面驱动神经拟音（Kijai ComfyUI-MMAudio v2 44k / 腾讯 HunyuanVideo-Foley）：
   自动探测 ComfyUI 节点与权重，逐场按视频像素生成帧级同步马蹄/甲胄/脚步/衣料拟音，并对人声频段做侧链闪避混音。
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from filmkit import video as vid

# 强力禁止神经拟音模型（MMAudio / HunyuanVideo-Foley）从说话人脸口型幻觉出日/韩/英/俄语乱语
FOLEY_ANTI_SPEECH_NEG = (
    "speech, talking, speaking, human voice, dialogue, vocals, singing, shouting, screaming, "
    "whispering, murmuring, chatter, crowd voices, gibberish, babble, narration, "
    "Japanese, Korean, English, Chinese speech, music, distortion"
)

_VOCAL_FOLEY_EN_RE = re.compile(
    r"\b(?:murmurs?|murmuring|whispers?|whispering|hushed|yelps?|yelping|screams?|screaming|"
    r"shouts?|shouting|sighs?|sighing|gasps?|gasping|breath(?:ing|less)?|panting|laughs?|laughing|"
    r"cries|crying|voices?|vocal(?:s|izations?)?|chatters?|chattering|crowds?|speech|dialogue|"
    r"talking|speaking|groans?|grunts?|yells?|yelling|squeaks?|roars?|mumbles?|babble|singing)\b",
    re.IGNORECASE,
)
_VOCAL_FOLEY_ZH_WORDS: tuple[str, ...] = (
    "人群嘈杂", "市井人声", "人声", "低语", "耳语", "惊呼", "叫喊", "呐喊",
    "喘息", "笑声", "哭声", "喧哗", "杂声", "说话", "对白", "叹气", "尖叫",
)


def strip_vocal_foley_terms(raw_prompt: str) -> str:
    """剔除拟音提示词中的所有人声/叫喊/低语/呼吸词，防止触发 MMAudio 生成外语乱语。"""
    text = str(raw_prompt or "").strip()
    if not text:
        return ""
    for w in _VOCAL_FOLEY_ZH_WORDS:
        text = text.replace(w, " ")
    text = _VOCAL_FOLEY_EN_RE.sub(" ", text)
    # 清理残余连词与多余逗号/空格（如 "and frantic , "）
    text = re.sub(r"\b(?:frantic|excited|rapid|distant|soft|loud|sharp|tactical|morning|market)\s*(?=[,;]|$)", "", text, flags=re.IGNORECASE)
    text = re.sub(r"(?:^|[,;])\s*(?:and|with|of)\s*(?=[,;]|$)", ",", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*[,;]+\s*", ", ", text)
    text = re.sub(r"\s{2,}", " ", text)
    return text.strip(" ,;.")


def shot_has_spoken_dialogue(shot: dict[str, Any] | None) -> bool:
    """判断单场/单镜是否包含角色口播台词（含整场多拍 beats 里的 line / dialogue）。"""
    if not isinstance(shot, dict):
        return False
    for k in ("line", "dialogue", "text"):
        v = str(shot.get(k) or "").strip()
        if v:
            return True
    beats = shot.get("beats")
    if isinstance(beats, list):
        for b in beats:
            if not isinstance(b, dict):
                continue
            for k in ("line", "dialogue", "text"):
                if str(b.get(k) or "").strip():
                    return True
    return False


def should_run_neural_foley_for_shot(
    shot: dict[str, Any] | None,
    *,
    force_on_dialogue: bool | None = None,
) -> bool:
    """判定该镜是否允许叠加画面驱动神经拟音（MMAudio / HunyuanVideo-Foley）。

    核心防污染规则：
    - MMAudio v2 为画面驱动视频转音频模型，看到人脸张嘴说话时会由 Synchformer/CLIP 强行幻觉出
      日语/韩语/英语/俄语乱语，即使写了 negative_prompt 也难以彻底压制；
    - 而 MiniMax-H3 / Gemini Omni / Seedance 等原生音画引擎在有声对白镜中已自带与动作严丝合缝的物理拟音；
    - 因此默认仅对“无对白纯动作/空镜/默片镜”启用神经拟音，有声对白镜一律自动跳过（除非显式设
      FILMKIT_NEURAL_FOLEY_ON_DIALOGUE=1）。
    """
    if force_on_dialogue is None:
        force_on_dialogue = os.environ.get("FILMKIT_NEURAL_FOLEY_ON_DIALOGUE", "0").strip().lower() in ("1", "true", "on")
    if force_on_dialogue:
        return True
    return not shot_has_spoken_dialogue(shot)


def _audio_codec_args(out_p: Path) -> list[str]:
    """按输出文件后缀匹配真实音频编码器，避免向 .wav/.flac/.mp3 误写 AAC 裸流。"""
    ext = Path(out_p).suffix.lower()
    if ext == ".wav":
        return ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
    if ext == ".flac":
        return ["-c:a", "flac", "-ar", "48000", "-ac", "2"]
    if ext == ".mp3":
        return ["-c:a", "libmp3lame", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    return ["-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]


def has_demucs() -> bool:
    return shutil.which("demucs") is not None


def has_deepfilternet() -> bool:
    return shutil.which("deepFilter") is not None


def has_clearvoice() -> bool:
    try:
        import clearvoice  # noqa: F401
        return True
    except Exception:
        return False


def _enhance_via_remote_gpu(
    ffmpeg: str,
    src_p: Path,
    out_p: Path,
    *,
    control_url: str,
    control_token: str,
    vocal_eq: str,
    ambient_blend: float = 0.22,
    timeout: float = 180.0,
) -> dict[str, Any] | None:
    """调用 Colab GPU 控制端 /enhance-dialogue（ClearerVoice MossFormer2_SE_48K）做 48kHz 神经人声修复。"""
    url = str(control_url or "").strip().rstrip("/")
    tok = str(control_token or "").strip()
    if not url or not tok:
        return None
    try:
        with tempfile.TemporaryDirectory(prefix="filmkit_cv_rem_") as td:
            td_p = Path(td)
            wav_in = td_p / "in48.wav"
            vid.run([ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(wav_in)])
            payload = json.dumps({
                "audio_b64": base64.b64encode(wav_in.read_bytes()).decode("ascii"),
                "model": "MossFormer2_SE_48K",
                "enable_sr": True,
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{url}/enhance-dialogue",
                data=payload,
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if not data.get("ok") or not data.get("audio_b64"):
                return None
            enh_wav = td_p / "enh48.wav"
            enh_wav.write_bytes(base64.b64decode(data["audio_b64"]))
            # 与原音轨少量立体声现场环境/空间反射做自然融合（对原轨挖空 300~3400Hz 人声主频以彻底消除相位梳状滤波与底噪回灌），再叠加电影 ADR EQ 压限
            b = max(0.0, min(0.5, float(ambient_blend)))
            fc = (
                f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={1.0 - b * 0.45:.3f},{vocal_eq}[enh];"
                f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=60,bandreject=f=1100:t=h:w=1800,volume={b:.3f}[orig];"
                "[enh][orig]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[out]"
            )
            vid.run([
                ffmpeg, "-y", "-v", "error", "-i", str(enh_wav), "-i", str(src_p),
                "-filter_complex", fc, "-map", "[out]", *_audio_codec_args(out_p), str(out_p),
            ])
            if out_p.is_file() and out_p.stat().st_size > 4096:
                return {"applied": True, "method": f"remote_{data.get('model', 'clearvoice_48k')}", "output": str(out_p)}
    except Exception:
        return None
    return None


def polish_cinema_dialogue_audio(
    ffmpeg: str,
    src_audio: Path,
    out_audio: Path,
    *,
    use_demucs: str = "auto",
    denoise_nf: float = -28.0,
    ambient_gain: float = 0.86,
    control_url: str = "",
    control_token: str = "",
    ambient_blend: float = 0.22,
) -> dict[str, Any]:
    """对原生音轨执行 4 级电影 ADR 对白精修（远端 GPU ClearerVoice 48K > 本机 ClearerVoice > 本机 Demucs > FFmpeg ADR）。"""
    src_p = Path(src_audio)
    out_p = Path(out_audio)
    if not src_p.is_file():
        return {"applied": False, "method": "missing"}
    out_p.parent.mkdir(parents=True, exist_ok=True)
    mode = str(use_demucs or "auto").strip().lower()
    # 透明温和母带人声链：仅做 65Hz 次低频清理与真峰值防削波保护，杜绝重度 EQ/多级压缩破坏原生质感
    vocal_eq = "highpass=f=65,alimiter=limit=0.95"
    if mode in ("auto", "on", "true", "1", "remote") and control_url and control_token:
        rem = _enhance_via_remote_gpu(
            ffmpeg, src_p, out_p,
            control_url=control_url, control_token=control_token,
            vocal_eq=vocal_eq, ambient_blend=ambient_blend,
        )
        if rem:
            return rem

    if mode in ("auto", "on", "true", "1") and has_clearvoice():
        try:
            from clearvoice import ClearVoice

            with tempfile.TemporaryDirectory(prefix="filmkit_cv_loc_") as td:
                td_p = Path(td)
                wav_in = td_p / "in48.wav"
                wav_enh = td_p / "enh48.wav"
                vid.run([ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le", str(wav_in)])
                cv = ClearVoice(task="speech_enhancement", model_names=["MossFormer2_SE_48K"])
                res_wav = cv(input_path=str(wav_in), online_write=False)
                cv.write(res_wav, output_path=str(wav_enh))
                if wav_enh.is_file() and wav_enh.stat().st_size > 4096:
                    b = max(0.0, min(0.5, float(ambient_blend)))
                    fc = (
                        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,volume={1.0 - b * 0.45:.3f},{vocal_eq}[enh];"
                        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=60,bandreject=f=1100:t=h:w=1800,volume={b:.3f}[orig];"
                        "[enh][orig]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95[out]"
                    )
                    vid.run([
                        ffmpeg, "-y", "-v", "error", "-i", str(wav_enh), "-i", str(src_p),
                        "-filter_complex", fc, "-map", "[out]", *_audio_codec_args(out_p), str(out_p),
                    ])
                    if out_p.is_file() and out_p.stat().st_size > 4096:
                        return {"applied": True, "method": "local_clearvoice_48k", "output": str(out_p)}
        except Exception:
            pass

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
                    vocal_in = vocals
                    # 若本机同时装有轻量级 DeepFilterNet，则仅对分离后的人声轨做非平稳降噪，完好保留立体声环境拟音
                    if has_deepfilternet():
                        df_dir = td_p / "df_out"
                        df_dir.mkdir(parents=True, exist_ok=True)
                        df_res = subprocess.run(
                            ["deepFilter", "-o", str(df_dir), str(vocals)],
                            capture_output=True, text=True, timeout=180,
                        )
                        df_wav = next(df_dir.glob("*.wav"), None)
                        if df_res.returncode == 0 and df_wav and df_wav.is_file() and df_wav.stat().st_size > 4096:
                            vocal_in = df_wav
                    fc = (
                        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,{vocal_eq}[v];"
                        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=45,volume={float(ambient_gain):.2f}[amb];"
                        "[v][amb]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[out]"
                    )
                    vid.run([
                        ffmpeg, "-y", "-v", "error", "-i", str(vocal_in), "-i", str(no_vocals),
                        "-filter_complex", fc, "-map", "[out]", *_audio_codec_args(out_p), str(out_p),
                    ])
                    if out_p.is_file() and out_p.stat().st_size > 4096:
                        meth = "demucs_deepfilternet_adr" if vocal_in != vocals else "demucs_adr"
                        return {"applied": True, "method": meth, "output": str(out_p)}
        except Exception:
            pass

    if has_deepfilternet():
        try:
            with tempfile.TemporaryDirectory(prefix="filmkit_df_") as td:
                td_p = Path(td)
                wav_in = td_p / "in48.wav"
                df_dir = td_p / "df_out"
                df_dir.mkdir(parents=True, exist_ok=True)
                vid.run([ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(wav_in)])
                df_res = subprocess.run(
                    ["deepFilter", "-o", str(df_dir), str(wav_in)],
                    capture_output=True, text=True, timeout=180,
                )
                df_wav = next(df_dir.glob("*.wav"), None)
                if df_res.returncode == 0 and df_wav and df_wav.is_file() and df_wav.stat().st_size > 4096:
                    fc = (
                        f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,{vocal_eq},volume=0.86[cln];"
                        f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=60,volume=0.14[amb];"
                        "[cln][amb]amix=inputs=2:duration=longest:dropout_transition=0:normalize=0[out]"
                    )
                    vid.run([
                        ffmpeg, "-y", "-v", "error", "-i", str(df_wav), "-i", str(src_p),
                        "-filter_complex", fc, "-map", "[out]", *_audio_codec_args(out_p), str(out_p),
                    ])
                    if out_p.is_file() and out_p.stat().st_size > 4096:
                        return {"applied": True, "method": "deepfilternet_adr", "output": str(out_p)}
        except Exception:
            pass

    # 零依赖纯 FFmpeg 透明保守链（避免无 GPU 降级时 afftdn 频域降噪把 H3 原生人声洗出电音水声）
    af = f"aformat=sample_rates=48000:channel_layouts=stereo,{vocal_eq}"
    vid.run([
        ffmpeg, "-y", "-v", "error", "-i", str(src_p),
        "-af", af, *_audio_codec_args(out_p), str(out_p),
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


def _pick_opt(options: list[str], preferred: str, needle: str) -> str:
    if preferred in options:
        return preferred
    for o in options:
        if needle.lower() in o.lower():
            return o
    return preferred


def build_foley_graph(
    backend: str,
    video_name: str,
    prompt: str,
    *,
    duration: float = 10.0,
    seed: int = 42,
    steps: int = 25,
    cfg_scale: float = 6.0,
    filename_prefix: str = "filmkit_foley",
    mmaudio_models: dict[str, str] | None = None,
    mask_away_clip: bool = True,
) -> dict[str, Any]:
    """构造 ComfyUI 画面驱动神经拟音图（支持 HunyuanVideo-Foley 与 Kijai MMAudio v2 44k）。

    默认开启 mask_away_clip=True 并提高 cfg_scale=6.0 + 全语种禁人声 negative_prompt，
    防止 MMAudio 视觉分支被画面中的人脸诱发外语乱语。
    """
    b = str(backend or "").strip().lower()
    if b == "mmaudio":
        mm = dict(mmaudio_models or {})
        return {
            "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
            "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
            "3": {"class_type": "MMAudioModelLoader", "inputs": {
                "mmaudio_model": mm.get("model", "mmaudio_large_44k_v2_fp16.safetensors"),
                "base_precision": "fp16",
            }},
            "4": {"class_type": "MMAudioFeatureUtilsLoader", "inputs": {
                "vae_model": mm.get("vae", "mmaudio_vae_44k_fp16.safetensors"),
                "synchformer_model": mm.get("synchformer", "mmaudio_synchformer_fp16.safetensors"),
                "clip_model": mm.get("clip", "apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors"),
                "mode": "44k", "precision": "fp16",
            }},
            "5": {"class_type": "MMAudioSampler", "inputs": {
                "mmaudio_model": ["3", 0], "feature_utils": ["4", 0], "images": ["2", 0],
                "duration": float(duration), "steps": int(steps), "cfg": float(cfg_scale), "seed": int(seed),
                "prompt": prompt, "negative_prompt": FOLEY_ANTI_SPEECH_NEG,
                "mask_away_clip": bool(mask_away_clip), "force_offload": True,
            }},
            "6": {"class_type": "SaveAudio", "inputs": {"audio": ["5", 0], "filename_prefix": filename_prefix}},
        }
    if b == "hunyuan_foley":
        return {
            "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
            "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
            "3": {"class_type": "HunyuanVideoFoleySampler", "inputs": {
                "images": ["2", 0], "prompt": prompt, "negative_prompt": FOLEY_ANTI_SPEECH_NEG,
                "steps": int(steps), "cfg": float(cfg_scale), "seed": int(seed),
            }},
            "4": {"class_type": "SaveAudio", "inputs": {"audio": ["3", 0], "filename_prefix": filename_prefix}},
        }
    raise ValueError(f"不支持的拟音后端: {backend}")


_ZH_FOLEY_MAP: tuple[tuple[str, str], ...] = (
    ("马蹄", "horse hooves trotting on dirt road"),
    ("骏马", "horse snorting and hooves on sand"),
    ("风沙", "desert wind blowing sand and dry dust"),
    ("大风", "gusty outdoor wind ambience"),
    ("沙砾", "gravel crunching underfoot"),
    ("火把", "crackling torch flame"),
    ("炭火", "soft crackling brazier fire"),
    ("篝火", "crackling campfire"),
    ("灯芯", "subtle oil lamp flame"),
    ("雨", "steady rain falling outdoors"),
    ("雷", "distant low thunder"),
    ("木门", "heavy wooden door creaking"),
    ("脚步", "realistic footsteps on packed earth and wood"),
    ("奔跑", "urgent footsteps running on dirt"),
    ("甲胄", "subtle metallic leather armor clinking"),
    ("兵器", "subtle metallic sword blade handling"),
    ("佩剑", "metallic scabbard and blade clink"),
    ("刀", "subtle steel blade scraping"),
    ("竹简", "bamboo slips rattling and parchment rustle"),
    ("木牍", "wooden writing slips tapping softly"),
    ("纸", "paper rustling"),
    ("茶", "ceramics cup pouring liquid softly"),
    ("酒", "liquid pouring into ceramic cup"),
    ("衣料", "subtle fabric and robe rustling"),
    ("马车", "wooden wagon wheels rolling on gravel"),
    ("铁", "subtle iron clink"),
    ("铜", "subtle bronze clink"),
    ("门栓", "heavy wooden bolt sliding"),
    ("铃", "subtle metallic bell chime"),
    ("院", "quiet courtyard outdoor ambience"),
    ("大厅", "quiet wooden hall interior ambience"),
    ("房间", "quiet indoor room ambience"),
)


def normalize_foley_prompt(raw_prompt: str) -> str:
    """将中英文混合声音描述清洗去人声词并规范化为纯物理英文拟音词，适配 MMAudio / HunyuanVideo-Foley 的英文 CLIP 编码器。"""
    text = strip_vocal_foley_terms(raw_prompt)
    ascii_words = [w for w in text.replace(",", " ").split() if any("a" <= c.lower() <= "z" for c in w)]
    cues: list[str] = []
    for zh_key, en_val in _ZH_FOLEY_MAP:
        if zh_key in text and en_val not in cues:
            cues.append(en_val)
    if len(ascii_words) >= 4:
        base = (text[:200] + (", " + ", ".join(cues[:3]) if cues else "")).strip(", ")
        return f"{base}, strictly non-vocal physical environmental foley only"
    if cues:
        return "realistic cinematic foley sound effects, " + ", ".join(cues[:5]) + ", natural subtle cloth rustle and physical movement, strictly non-vocal environmental foley only"
    return "realistic cinematic environmental foley, subtle footsteps, natural cloth rustle and room ambience, strictly non-vocal"


def generate_neural_foley_clip(
    client: Any,
    ffmpeg: str,
    video_path: Path,
    prompt: str,
    out_audio: Path,
    *,
    duration: float = 10.0,
    seed: int = 42,
    steps: int = 25,
    cfg_scale: float = 6.0,
    prefix: str = "filmkit_foley",
) -> Path | None:
    """在 ComfyUI 上对单段视频执行画面驱动神经拟音并输出 48kHz 立体声 M4A（无拟音后端时返回 None）。"""
    backend = resolve_foley_backend(client)
    vp = Path(video_path)
    out_p = Path(out_audio)
    if not backend or not vp.is_file():
        return None
    mm_models: dict[str, str] | None = None
    if backend == "mmaudio" and hasattr(client, "combo_options"):
        m_opts = list(client.combo_options("MMAudioModelLoader", "mmaudio_model") or [])
        v_opts = list(client.combo_options("MMAudioFeatureUtilsLoader", "vae_model") or []) or m_opts
        s_opts = list(client.combo_options("MMAudioFeatureUtilsLoader", "synchformer_model") or []) or m_opts
        c_opts = list(client.combo_options("MMAudioFeatureUtilsLoader", "clip_model") or []) or m_opts
        if m_opts:
            mm_models = {
                "model": _pick_opt(m_opts, "mmaudio_large_44k_v2_fp16.safetensors", "large_44k"),
                "vae": _pick_opt(v_opts, "mmaudio_vae_44k_fp16.safetensors", "vae_44k"),
                "synchformer": _pick_opt(s_opts, "mmaudio_synchformer_fp16.safetensors", "synchformer"),
                "clip": _pick_opt(c_opts, "apple_DFN5B-CLIP-ViT-H-14-384_fp16.safetensors", "clip"),
            }
    up = client.upload(vp)
    v_name = up["name"] if isinstance(up, dict) else str(up)
    foley_prompt = normalize_foley_prompt(prompt)
    g = build_foley_graph(
        backend, v_name, foley_prompt,
        duration=max(1.0, float(duration)), seed=int(seed), steps=int(steps),
        cfg_scale=float(cfg_scale), filename_prefix=prefix, mmaudio_models=mm_models,
    )
    pid = client.submit(g)
    entry = client.wait(pid, timeout=300)
    outs = client.outputs(entry, kinds=("audio", "audios"))
    if not outs:
        return None
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="filmkit_foley_dl_") as td:
        raw_aud = Path(td) / (Path(outs[-1].get("filename") or "foley.flac").name)
        client.download(outs[-1], raw_aud)
        vid.run([
            ffmpeg, "-y", "-v", "error", "-i", str(raw_aud),
            "-af", "aformat=sample_rates=48000:channel_layouts=stereo,highpass=f=45",
            "-t", f"{max(0.5, float(duration)):.3f}", *_audio_codec_args(out_p), str(out_p),
        ])
    return out_p if out_p.is_file() and out_p.stat().st_size > 2048 else None


def cached_foley_clip(client, backend, ffmpeg, source, prompt, output, *, duration, seed, prefix):
    """输入画面、声音指令、时长、随机种子和拟音文件都匹配才允许复用。"""
    from .render_cache import digest, file_digest, read_record, write_record

    source_hash = file_digest(source)
    if not source_hash:
        return None
    key = digest([backend, source_hash, normalize_foley_prompt(prompt), duration, seed])
    record = output.with_suffix(".json")
    cached = read_record(record)
    if cached.get("key") == key and cached.get("audio") and cached["audio"] == file_digest(output):
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = generate_neural_foley_clip(
            client, ffmpeg, source, prompt, Path(tmp) / output.name,
            duration=duration, seed=seed, prefix=prefix,
        )
        if not staged:
            return None
        staged.replace(output)
    write_record(record, {"key": key, "audio": file_digest(output)})
    return output


def align_foley_clips(ffmpeg, parts, starts, durations, total, output):
    """按最终画面入点放置动作音，绝不把越过切点的台词尾音计入下一镜的起点。"""
    if not len(parts) == len(starts) == len(durations):
        raise ValueError("拟音镜头数与时间线不一致")
    inputs, filters, labels = [], [], []
    for path, start, duration in zip(parts, starts, durations):
        if path is None:
            continue
        i = len(labels)
        dur = float(duration)
        fade = min(0.03, dur / 2)
        inputs.extend(["-i", str(path)])
        labels.append(f"[fx{i}]")
        filters.append(
            f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"atrim=duration={dur:.6f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:d={fade:.6f},afade=t=out:st={dur - fade:.6f}:d={fade:.6f},"
            f"adelay={round(48000 * max(0, start))}S:all=1[fx{i}]"
        )
    if not labels:
        return None
    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:duration=longest,"
                   f"apad=whole_dur={total:.6f},atrim=duration={total:.6f}[fx]")
    vid.run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(filters),
             "-map", "[fx]", "-c:a", "pcm_s16le", str(output)])
    return output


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
        "-filter_complex", fc, "-map", "[out]", *_audio_codec_args(out_audio), str(out_audio),
    ])
    return out_audio


def build_act_structured_score_prompt(
    shots: list[dict[str, Any]],
    base_prompt: str = "",
) -> dict[str, Any]:
    """根据剧集每场精确时长与情绪标签生成分幕结构化电影配乐提示词（适配 Gemini Lyria 与 ACE-Step 1.5）。"""
    cue_map = {
        "setup": ("Intro", "sparse atmospheric low strings and solitary guzheng/cello pulse, restrained tension"),
        "suspense": ("Build", "tight brooding ostinato, muted frame drum pulse, uneasy bowed erhu overtone"),
        "tension": ("Build", "rising rhythmic percussion ticks, low cello tremolos, mounting confrontation"),
        "confrontation": ("Confrontation", "sharp percussive accents, taut bowed strings, urgent dramatic momentum"),
        "climax": ("Climax", "full sweeping orchestral strings, resonant taiko/war drums, commanding dramatic peak"),
        "reveal": ("Reveal", "sudden airy pause resolving into clear incisive plucked motif and deep warm brass"),
        "twist": ("Outro", "lingering suspenseful minor chord hanging unresolved with echoing wooden percussion"),
        "warm": ("Resolution", "warm intimate acoustic strings and delicate piano/bamboo flute melody"),
    }
    sections: list[str] = []
    t = 0.0
    emotions: list[str] = []
    for i, s in enumerate(shots or [], 1):
        dur = float(s.get("duration") or (int(s.get("length") or 243) / 24.0))
        emo = str(s.get("emotion") or ("setup" if i == 1 else "suspense")).strip().lower()
        emotions.append(emo)
        tag, desc = cue_map.get(emo, ("Build", "restrained prestige Chinese historical drama underscoring"))
        sections.append(f"[{tag} {t:.0f}s-{t + dur:.0f}s - {desc}]")
        t += dur
    is_warm = sum(1 for e in emotions if e in ("warm", "comedy", "upbeat")) > len(emotions) / 2.0
    is_action = any(e in ("climax", "confrontation", "action") for e in emotions)
    bpm = 104 if is_action else (88 if not is_warm else 96)
    keyscale = "G major" if is_warm else "D minor"
    base = (base_prompt or "Refined cinematic film score with expressive orchestral strings and subtle atmospheric percussion matching the story's tone, strictly instrumental, zero vocals").strip()
    lyrics_structure = "\n".join(sections) if sections else "[Intro - sparse atmospheric underscore]\n[Climax - sweeping strings]\n[Outro - lingering minor chord]"
    act_summary = "; ".join(sections)
    prompt = f"{base}. Tempo ~{bpm} BPM in {keyscale}. Act-synced dynamic structure: {act_summary}. Strictly instrumental, zero vocals."
    return {
        "prompt": prompt,
        "lyrics_structure": lyrics_structure,
        "bpm": bpm,
        "keyscale": keyscale,
        "total_sec": round(max(15.0, t), 1),
    }


# ----------------------------------------------------------------
# 逐场景声学空间混响匹配（8%~16% 极克制早期反射，100% 保持中文普通话齿音清透，消灭贴片感）
# ----------------------------------------------------------------
SCENE_ACOUSTIC_PROFILES: dict[str, str] = {
    "hall_reverb": (
        "aformat=sample_rates=48000:channel_layouts=stereo,"
        "aecho=0.90:0.88:28|58:0.14|0.08,"
        "equalizer=f=320:t=q:w=1.2:g=0.8,"
        "alimiter=limit=0.95"
    ),
    "outdoor_wind": (
        "aformat=sample_rates=48000:channel_layouts=stereo,"
        "highpass=f=85,lowpass=f=13500,"
        "equalizer=f=4200:t=q:w=1.4:g=-0.8,"
        "alimiter=limit=0.95"
    ),
    "tight_cabin": (
        "aformat=sample_rates=48000:channel_layouts=stereo,"
        "aecho=0.92:0.90:12|24:0.10|0.05,"
        "equalizer=f=420:t=q:w=1.5:g=0.9,"
        "alimiter=limit=0.95"
    ),
    "indoor_room": (
        "aformat=sample_rates=48000:channel_layouts=stereo,"
        "aecho=0.92:0.90:18|36:0.09|0.04,"
        "alimiter=limit=0.95"
    ),
    "warm_living_room": (
        "aformat=sample_rates=48000:channel_layouts=stereo,"
        "aecho=0.93:0.91:16|30:0.07|0.03,"
        "equalizer=f=240:t=q:w=1.1:g=0.6,"
        "alimiter=limit=0.95"
    ),
    "dry": "",
}

_VOICE_SPACE_TO_ACOUSTIC: dict[str, str] = {
    "hall_reverb": "hall_reverb",
    "outdoor_street": "outdoor_wind",
    "outdoor_wind": "outdoor_wind",
    "cemetery_outdoor": "outdoor_wind",
    "car_interior": "tight_cabin",
    "tight_cabin": "tight_cabin",
    "indoor_room": "indoor_room",
    "warm_living_room": "warm_living_room",
    "dry": "dry",
}


def infer_scene_acoustic_space(location: str = "", sound: str = "", explicit_space: str = "") -> str:
    """根据场景地点、环境拟音或显式 voice_space 推导最贴合的物理声学空间档案。"""
    exp = str(explicit_space or "").strip().lower()
    if exp in _VOICE_SPACE_TO_ACOUSTIC:
        return _VOICE_SPACE_TO_ACOUSTIC[exp]
    blob = f"{location or ''} {sound or ''}".lower()
    if not blob.strip():
        return "dry"
    if any(k in blob for k in (
        "car ", "carriage", "inside a car", "prison cell", "jail cell", "tent", "cabin", "closet", "elevator", "tunnel",
        "马车", "车内", "车厢", "牢房", "囚室", "帐篷", "军帐", "密室", "电梯", "窄巷",
    )):
        return "tight_cabin"
    if any(k in blob for k in (
        "palace", "grand hall", "stone hall", "courtyard hall", "granary", "warehouse", "temple", "corridor", "lobby", "chamber hall", "fortress hall",
        "大殿", "宫殿", "大堂", "官署", "官仓", "粮仓", "仓房", "祠堂", "走廊", "长廊", "大礼堂", "城楼大厅", "仓库",
    )):
        return "hall_reverb"
    if any(k in blob for k in (
        "desert", "gobi", "outdoor", "courtyard", "street", "alley", "road", "cliff", "wilderness", "sand", "wind", "rain", "gate", "wall", "rooftop", "square", "market",
        "戈壁", "沙漠", "大漠", "驿道", "官道", "荒野", "户外", "室外", "庭院", "院中", "院子", "街道", "街头", "城墙", "城门", "天台", "广场", "集市", "马厩", "风沙",
    )):
        return "outdoor_wind"
    if any(k in blob for k in (
        "living room", "bedroom", "cafe", "coffee", "tea house", "teahouse", "home", "apartment", "sofa", "kitchen",
        "客厅", "卧室", "家里", "家中", "茶室", "茶馆", "咖啡馆", "书桌旁", "餐桌",
    )):
        return "warm_living_room"
    if any(k in blob for k in (
        "room", "office", "study", "chamber", "inn", "post station", "interior", "desk", "meeting", "studio",
        "房", "室", "书房", "官房", "内室", "客栈", "驿站", "办公室", "会议室", "屋内", "室内",
    )):
        return "indoor_room"
    return "dry"


def apply_scene_acoustic_space(
    ffmpeg: str,
    src_media: Path,
    out_audio: Path,
    space: str,
    *,
    ffprobe: str | None = None,
) -> dict[str, Any]:
    """将输入音频（或视频文件中的音轨）按指定声学空间档案施加极克制早期反射与空气吸收滤波，输出 48kHz 立体声音频。

    Fail-open 设计：空间为 dry / 输入无音轨 / 滤镜异常时自动回退安全直出，绝不中断制片流程。
    """
    src_p = Path(src_media)
    out_p = Path(out_audio)
    sp = _VOICE_SPACE_TO_ACOUSTIC.get(str(space or "").strip().lower(), str(space or "").strip().lower())
    af = SCENE_ACOUSTIC_PROFILES.get(sp, "")
    if not src_p.is_file() or not af:
        return {"applied": False, "space": sp or "dry", "output": str(src_p)}
    if not vid.has_audio(src_p, ffmpeg, ffprobe):
        return {"applied": False, "space": sp, "reason": "no_audio", "output": str(src_p)}
    out_p.parent.mkdir(parents=True, exist_ok=True)
    tmp_p = out_p.with_name(f".{out_p.stem}_ac_tmp{out_p.suffix}")
    try:
        vid.run([
            ffmpeg, "-y", "-v", "error", "-i", str(src_p), "-vn",
            "-af", af, *_audio_codec_args(out_p), str(tmp_p),
        ])
        if tmp_p.is_file() and tmp_p.stat().st_size > 1024:
            tmp_p.replace(out_p)
            return {"applied": True, "space": sp, "output": str(out_p)}
    except Exception as exc:
        return {"applied": False, "space": sp, "reason": str(exc)[:160], "output": str(src_p)}
    finally:
        if tmp_p.exists():
            tmp_p.unlink(missing_ok=True)
    return {"applied": False, "space": sp, "output": str(src_p)}
