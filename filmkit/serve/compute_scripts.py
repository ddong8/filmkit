"""Colab 云算力远端执行脚本模板（环境探测、权重安装、ComfyUI/IndexTTS 启动与控制通道服务）。

拆出自 `filmkit/serve/compute.py` 以降低单文件复杂度；控制通道 (127.0.0.1:8199, Bearer 鉴权)
同时提供：
- GET  /health          显存/GPU/服务存活心跳
- POST /install-models  热卡免重启增量补装权重（如剧情确认后按需补装 SeedVR2 7B FP16）
- POST /face-lock       远端 CUDA GPU 真人锁脸（FaceFusion 3.x + HyperSwap + GPEN-BFR-512，按需懒装）
- POST /shutdown        停进程并调用 google.colab.runtime.unassign() 释放计费
"""
from __future__ import annotations

import base64
import json
from typing import Callable

# 经过实战验证的 ComfyUI-WanVideoWrapper/multitalk/wav2vec2.py 补丁：
# 兼容 transformers 5.x 中 Wav2Vec2Encoder 忽略 output_hidden_states=True 返回 hidden_states=None 的问题
_WAV2VEC2_PATCH_HELPER = """
def _run_encoder_with_hidden_states(encoder, hidden_states, attention_mask=None, output_attentions=False, output_hidden_states=True, return_dict=True):
    out = encoder(
        hidden_states,
        attention_mask=attention_mask,
        output_attentions=output_attentions,
        output_hidden_states=output_hidden_states,
        return_dict=True,
    )
    if getattr(out, "hidden_states", None) is not None or not output_hidden_states:
        return out
    captured = [hidden_states]
    hooks = []
    def _make_hook():
        def _hook(_mod, _inp, o):
            h = o[0] if isinstance(o, tuple) else o
            captured.append(h)
        return _hook
    for layer in encoder.layers:
        hooks.append(layer.register_forward_hook(_make_hook()))
    try:
        out2 = encoder(
            hidden_states,
            attention_mask=attention_mask,
            output_attentions=output_attentions,
            output_hidden_states=False,
            return_dict=True,
        )
    finally:
        for hk in hooks:
            hk.remove()
    return BaseModelOutput(
        last_hidden_state=out2.last_hidden_state,
        hidden_states=tuple(captured),
        attentions=getattr(out2, "attentions", None),
    )
"""


_COLAB_INDEXTTS_SERVER_CODE = '''#!/usr/bin/env python3
"""Colab CUDA IndexTTS-2 OpenAI-compatible HTTP TTS API Server (Lazy-Load + Auto-Unload VRAM)."""
from __future__ import annotations

import base64
import gc
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent
VOICES_DIR = ROOT / "examples" / "voices"
CHECKPOINTS_DIR = ROOT / "checkpoints"
IDLE_UNLOAD_SEC = max(15, int(os.environ.get("INDEXTTS_IDLE_UNLOAD_SEC", "45")))

VOICE_ALIASES: dict[str, str] = {
    "voice_01": "voice_01.wav",
    "voice_02": "voice_02.wav",
    "voice_03": "voice_03.wav",
    "voice_04": "voice_04.wav",
    "voice_05": "voice_05.wav",
    "voice_06": "voice_06.wav",
    "voice_07": "voice_07.wav",
    "voice_08": "voice_08.wav",
    "voice_09": "voice_09.wav",
    "voice_11": "voice_11.wav",
    "voice_12": "voice_12.wav",
    "kore": "voice_11.wav",
    "despina": "voice_03.wav",
    "achernar": "voice_08.wav",
    "zh-cn-xiaoxiaoneural": "voice_09.wav",
    "zh-cn-xiaoyineural": "voice_03.wav",
    "zh-cn-xiaochenneural": "voice_09.wav",
    "alloy": "voice_11.wav",
    "nova": "voice_11.wav",
    "shimmer": "voice_03.wav",
    "fenrir": "voice_07.wav",
    "orus": "voice_07.wav",
    "charon": "voice_12.wav",
    "algenib": "voice_12.wav",
    "zh-cn-yunjianneural": "voice_04.wav",
    "zh-cn-yunxineural": "voice_07.wav",
    "zh-cn-yunyangneural": "voice_12.wav",
    "zh-cn-yunxianeural": "voice_04.wav",
    "echo": "voice_07.wav",
    "onyx": "voice_12.wav",
    "fable": "voice_04.wav",
}

_EMO_KEYWORDS: list[tuple[int, tuple[str, ...]]] = [
    (0, ("高兴", "开心", "喜悦", "兴奋", "得意", "轻快", "愉悦", "笑", "happy", "joy", "excited", "cheerful", "smug")),
    (1, ("愤怒", "怒", "生气", "暴怒", "吼", "厉声", "狠", "斥责", "霸气", "强势", "angry", "furious", "rage", "fierce", "sharp")),
    (2, ("悲伤", "伤心", "哭", "哽咽", "绝望", "委屈", "痛心", "哀伤", "sad", "cry", "grief", "heartbroken", "sobbing")),
    (3, ("恐惧", "害怕", "颤抖", "惊恐", "发抖", "慌张", "紧张", "颤声", "afraid", "fear", "scared", "trembling", "terrified", "hushed")),
    (4, ("反感", "厌恶", "轻蔑", "嘲讽", "鄙夷", "不屑", "讽刺", "冷笑", "傲慢", "嫌弃", "居高临下", "disgusted", "scorn", "mock", "arrogant", "contempt", "sarcastic", "cold")),
    (5, ("低落", "失落", "忧郁", "疲惫", "无奈", "叹息", "阴郁", "melancholic", "gloomy", "weary", "depressed")),
    (6, ("惊讶", "震惊", "不敢相信", "惊愕", "错愕", "震撼", "surprised", "shocked", "stunned", "astonished")),
    (7, ("自然", "平静", "沉稳", "冷静", "冷漠", "淡定", "从容", "温柔", "平淡", "calm", "composed", "neutral", "steady", "gentle")),
]

app = FastAPI(title="IndexTTS-2 Colab CUDA API", version="2.0.0")
_tts_engine: Any = None
_last_used_at: float = 0.0
_infer_lock = threading.Lock()
FFMPEG_BIN = shutil.which("ffmpeg")


def _emotion_text_to_vector(emo_text: str, emo_alpha: float = 0.65) -> list[float] | None:
    text = (emo_text or "").strip().lower()
    if not text:
        return None
    scores = [0.0] * 8
    for idx, kws in _EMO_KEYWORDS:
        hits = sum(1 for kw in kws if kw in text)
        if hits:
            scores[idx] = float(hits)
    total = sum(scores)
    if total <= 0:
        return None
    cap = max(0.15, min(0.75, float(emo_alpha)))
    return [round((s / total) * cap, 3) for s in scores]


def _unload_engine_locked() -> bool:
    global _tts_engine
    if _tts_engine is None:
        return False
    _tts_engine = None
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except Exception:
        pass
    print(">> IndexTTS-2 unloaded from GPU VRAM", flush=True)
    return True


def _get_tts_locked():
    global _tts_engine, _last_used_at
    if _tts_engine is None:
        import torch
        from indextts.infer_v2 import IndexTTS2
        device = "cuda:0" if torch.cuda.is_available() else "cpu"
        _tts_engine = IndexTTS2(
            cfg_path=str(CHECKPOINTS_DIR / "config.yaml"),
            model_dir=str(CHECKPOINTS_DIR),
            device=device,
            use_fp16=(device == "cuda:0"),
            use_deepspeed=False,
            use_cuda_kernel=False,
            use_qwen_emo=False,
        )
    _last_used_at = time.time()
    return _tts_engine


def _idle_watchdog():
    while True:
        time.sleep(10)
        if _tts_engine is not None and (time.time() - _last_used_at) >= IDLE_UNLOAD_SEC:
            if _infer_lock.acquire(blocking=False):
                try:
                    if _tts_engine is not None and (time.time() - _last_used_at) >= IDLE_UNLOAD_SEC:
                        _unload_engine_locked()
                finally:
                    _infer_lock.release()


threading.Thread(target=_idle_watchdog, daemon=True).start()


def _resolve_voice_prompt(voice: str) -> Path:
    key = (voice or "").strip().lower()
    if key.endswith(".wav"):
        cand = VOICES_DIR / Path(key).name
        if cand.is_file():
            return cand
    mapped = VOICE_ALIASES.get(key)
    if mapped:
        cand = VOICES_DIR / mapped
        if cand.is_file():
            return cand
    wavs = sorted(VOICES_DIR.glob("voice_*.wav"))
    if not wavs:
        raise RuntimeError(f"参考音色目录为空: {VOICES_DIR}")
    return wavs[0]


class SpeechRequest(BaseModel):
    model: str = "indextts-2"
    input: str
    voice: str = "voice_07"
    response_format: str = "mp3"
    speed: float = 1.0
    emotion: str = ""
    instructions: str = ""
    emo_alpha: float = 0.70
    emo_vector: list[float] | None = None
    reference_audio_b64: str | None = None
    interval_silence: int = 180
    num_beams: int = 1


@app.get("/health")
def health():
    voices = [p.stem for p in sorted(VOICES_DIR.glob("voice_*.wav"))]
    return {
        "ok": True,
        "engine": "indextts-2",
        "loaded": _tts_engine is not None,
        "device": str(getattr(_tts_engine, "device", "cuda:lazy")),
        "ffmpeg": bool(FFMPEG_BIN),
        "idle_unload_sec": IDLE_UNLOAD_SEC,
        "voices": voices,
    }


@app.post("/unload")
@app.post("/v1/unload")
def unload():
    with _infer_lock:
        unloaded = _unload_engine_locked()
    return {"ok": True, "unloaded": unloaded}


@app.get("/v1/models")
def list_models():
    return {
        "object": "list",
        "data": [
            {"id": "indextts-2", "object": "model", "owned_by": "bilibili-indexteam"},
            {"id": "indextts-2.5", "object": "model", "owned_by": "bilibili-indexteam"},
        ],
    }


@app.get("/v1/voices")
def list_voices():
    return {
        "voices": [p.stem for p in sorted(VOICES_DIR.glob("voice_*.wav"))],
        "aliases": VOICE_ALIASES,
    }


@app.post("/v1/audio/speech")
@app.post("/audio/speech")
@app.post("/tts")
def synthesize(req: SpeechRequest):
    global _last_used_at
    text = (req.input or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="input 台词不能为空")

    fmt = (req.response_format or "mp3").strip().lower()
    if fmt not in ("mp3", "wav"):
        fmt = "wav"

    t0 = time.time()
    with tempfile.TemporaryDirectory(prefix="indextts2_") as tmp_dir:
        tmp = Path(tmp_dir)
        if req.reference_audio_b64:
            raw_ref = base64.b64decode(req.reference_audio_b64)
            ref_path = tmp / "custom_ref.wav"
            ref_path.write_bytes(raw_ref)
            if FFMPEG_BIN and raw_ref[:4] != b"RIFF":
                wav_ref = tmp / "custom_ref_clean.wav"
                subprocess.run(
                    [FFMPEG_BIN, "-y", "-v", "error", "-i", str(ref_path), "-ac", "1", "-ar", "24000", str(wav_ref)],
                    check=True,
                )
                ref_path = wav_ref
        else:
            ref_path = _resolve_voice_prompt(req.voice)

        out_wav = tmp / "out.wav"
        emo_text = (req.emotion or req.instructions or "").strip()
        max_mel = min(900, max(280, len(text) * 20))
        infer_kwargs: dict[str, Any] = {
            "spk_audio_prompt": str(ref_path),
            "text": text,
            "output_path": str(out_wav),
            "emo_alpha": float(req.emo_alpha),
            "interval_silence": int(req.interval_silence),
            "num_beams": max(1, min(3, int(req.num_beams))),
            "max_mel_tokens": max_mel,
            "verbose": False,
        }
        if req.emo_vector and len(req.emo_vector) == 8:
            infer_kwargs["emo_vector"] = [float(x) for x in req.emo_vector]
        elif emo_text:
            mapped_vec = _emotion_text_to_vector(emo_text, emo_alpha=float(req.emo_alpha))
            if mapped_vec is not None:
                infer_kwargs["emo_vector"] = mapped_vec

        with _infer_lock:
            tts = _get_tts_locked()
            tts.infer(**infer_kwargs)
            _last_used_at = time.time()

        if not out_wav.is_file() or out_wav.stat().st_size < 1024:
            raise HTTPException(status_code=500, detail="IndexTTS-2 合成失败，输出音频为空")

        if fmt == "mp3" and FFMPEG_BIN:
            out_mp3 = tmp / "out.mp3"
            subprocess.run(
                [FFMPEG_BIN, "-y", "-v", "error", "-i", str(out_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)],
                check=True,
            )
            payload = out_mp3.read_bytes()
            media_type = "audio/mpeg"
        else:
            payload = out_wav.read_bytes()
            media_type = "audio/wav"

    elapsed = round(time.time() - t0, 2)
    return Response(
        content=payload,
        media_type=media_type,
        headers={"X-TTS-Engine": "indextts-2", "X-TTS-Elapsed-Sec": str(elapsed)},
    )


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("INDEXTTS_PORT", "8766")))
'''


def _build_env_check_code() -> str:
    return """import json, os, shutil, subprocess
info = {"has_gpu": False, "gpu": "", "vram_total_gb": 0.0, "vram_free_gb": 0.0, "ram_gb": 0.0, "disk_free_gb": 0.0}
try:
    info["ram_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / (1024**3), 1)
except Exception:
    pass
try:
    _, _, free = shutil.disk_usage("/")
    info["disk_free_gb"] = round(free / (1024**3), 1)
except Exception:
    pass
if shutil.which("nvidia-smi"):
    r = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
        capture_output=True, text=True
    )
    if r.returncode == 0 and r.stdout.strip():
        parts = [p.strip() for p in r.stdout.strip().splitlines()[0].split(",")]
        info["has_gpu"] = True
        info["gpu"] = parts[0]
        if len(parts) >= 3:
            info["vram_total_gb"] = round(float(parts[1]) / 1024.0, 1)
            info["vram_free_gb"] = round(float(parts[2]) / 1024.0, 1)
print("FILMKIT_ENV:" + json.dumps(info, ensure_ascii=False))
"""


def _build_setup_code(
    model_keys: list[str],
    resolve_bundle_fn: Callable[[list[str]], list[tuple[str, str, str]]],
    *,
    use_gdrive_cache: bool = True,
    gdrive_cache_dir: str = "/content/drive/MyDrive/filmkit_models",
    with_indextts: bool = True,
    enable_h3_safe_sage: bool = False,
    enable_teacache: bool = False,
) -> str:
    items = resolve_bundle_fn(model_keys)
    items_json = json.dumps(items, ensure_ascii=False)
    need_wan_nodes = any(k in ("infinitetalk", "wan22_i2v") for k in model_keys)
    need_flashvsr_nodes = any(k == "flashvsr" for k in model_keys)
    need_latentsync_nodes = any(k == "latentsync" for k in model_keys)
    need_musetalk_nodes = any(k == "musetalk" for k in model_keys)
    need_h3_accel_nodes = any(
        k in ("h3", "h3_ref2va", "h3_bf16", "h3_ref2va_bf16") for k in model_keys
    )
    need_h3_safe_sage = bool(enable_h3_safe_sage) and need_h3_accel_nodes
    need_teacache = bool(enable_teacache) and any(
        k in ("h3", "h3_ref2va", "h3_bf16", "h3_ref2va_bf16", "wan22_i2v") for k in model_keys
    )
    gdrive_dir_json = json.dumps((gdrive_cache_dir or "/content/drive/MyDrive/filmkit_models").strip())
    patch_helper_json = json.dumps(_WAV2VEC2_PATCH_HELPER)
    indextts_server_b64 = json.dumps(
        base64.b64encode(_COLAB_INDEXTTS_SERVER_CODE.encode("utf-8")).decode("ascii")
    )
    return f"""import base64, concurrent.futures, json, os, shutil, signal, struct, subprocess, time
from pathlib import Path

def sh(cmd):
    subprocess.run(cmd, shell=True, check=True)

t0 = time.time()
comfy_dir = Path("/content/ComfyUI")
if not comfy_dir.exists():
    sh("git clone --depth 1 https://github.com/Comfy-Org/ComfyUI.git /content/ComfyUI")

# 1. 可选挂载 Google Drive 持久化模型缓存（若需浏览器点授权且 25s 未点则自动降级本地盘，绝不卡死启动）
use_gdrive = {bool(use_gdrive_cache)!r}
gdrive_cache_root = None
gdrive_mounted = False
if use_gdrive:
    try:
        if not Path("/content/drive/MyDrive").exists():
            def _on_drive_timeout(_s, _f):
                raise TimeoutError("drive.mount waiting for browser OAuth click")
            _old_h = signal.signal(signal.SIGALRM, _on_drive_timeout)
            signal.alarm(25)
            try:
                from google.colab import drive
                drive.mount("/content/drive", force_remount=False)
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, _old_h)
        if Path("/content/drive/MyDrive").exists():
            gdrive_cache_root = Path({gdrive_dir_json})
            gdrive_cache_root.mkdir(parents=True, exist_ok=True)
            gdrive_mounted = True
    except Exception as _ge:
        print("GDRIVE_CACHE_SKIP:", _ge, flush=True)

# 2. 安装系统工具与 ComfyUI 依赖（保留 Colab 原生 CUDA PyTorch）
marker = Path("/content/.filmkit_deps_ok")
if not marker.exists():
    req_in = (comfy_dir / "requirements.txt").read_text().splitlines()
    req_filtered = [
        line for line in req_in
        if line.strip() and not line.strip().startswith("#")
        and not any(line.strip().lower().startswith(p) for p in ("torch==", "torch>", "torch<", "torch ", "torchvision", "torchaudio"))
        and line.strip().lower() != "torch"
    ]
    Path("/tmp/comfy_req.txt").write_text("\\n".join(req_filtered) + "\\n")
    sh("pip install -q -r /tmp/comfy_req.txt ftfy accelerate einops soundfile librosa imageio-ffmpeg pyloudnorm")
    if not shutil.which("aria2c"):
        sh("apt-get update -qq && apt-get install -y -qq aria2 ffmpeg")
    if not shutil.which("cloudflared"):
        sh("curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared")
    marker.write_text("ok")

# 3. 安装 InfiniteTalk / WanVideoWrapper 生态节点并自动打通环境补丁
patches_applied = []
if {bool(need_wan_nodes)!r}:
    cn = comfy_dir / "custom_nodes"
    for name, url in [
        ("ComfyUI-WanVideoWrapper", "https://github.com/kijai/ComfyUI-WanVideoWrapper.git"),
        ("ComfyUI-VideoHelperSuite", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git"),
        ("ComfyUI-KJNodes", "https://github.com/kijai/ComfyUI-KJNodes.git"),
    ]:
        d = cn / name
        if not d.exists():
            sh(f"git clone --depth 1 {{url}} {{d}}")
            req = d / "requirements.txt"
            if req.exists():
                lines = [
                    l for l in req.read_text().splitlines()
                    if l.strip() and not l.strip().startswith("#")
                    and not any(l.strip().lower().startswith(p) for p in ("torch", "triton", "sageattention"))
                ]
                if lines:
                    tmp = f"/tmp/req_{{name}}.txt"
                    Path(tmp).write_text("\\n".join(lines) + "\\n")
                    subprocess.run(f"pip install -q -r {{tmp}}", shell=True)

    # 固化补丁 1: ComfyUI-WanVideoWrapper/multitalk/wav2vec2.py 适配 transformers 5.x hidden_states=None
    w2v_path = cn / "ComfyUI-WanVideoWrapper" / "multitalk" / "wav2vec2.py"
    if w2v_path.is_file():
        w2v_txt = w2v_path.read_text(encoding="utf-8")
        if "_run_encoder_with_hidden_states" not in w2v_txt and "encoder_outputs = self.encoder(" in w2v_txt:
            helper_code = {patch_helper_json}
            w2v_txt = w2v_txt.replace("class Wav2Vec2Model(Wav2Vec2Model):", helper_code + "\\nclass Wav2Vec2Model(Wav2Vec2Model):", 1)
            w2v_txt = w2v_txt.replace("encoder_outputs = self.encoder(", "encoder_outputs = _run_encoder_with_hidden_states(self.encoder, ", 1)
            w2v_path.write_text(w2v_txt, encoding="utf-8")
            patches_applied.append("wav2vec2_hidden_states_hook")

if {bool(need_flashvsr_nodes)!r}:
    cn = comfy_dir / "custom_nodes"
    d = cn / "ComfyUI-FlashVSR"
    if not d.exists():
        sh(f"git clone --depth 1 https://github.com/1038lab/ComfyUI-FlashVSR.git {{d}}")
        req = d / "requirements.txt"
        if req.exists():
            lines = [
                l for l in req.read_text().splitlines()
                if l.strip() and not l.strip().startswith("#")
                and not any(l.strip().lower().startswith(p) for p in ("torch", "triton", "sageattention"))
            ]
            if lines:
                tmp = "/tmp/req_ComfyUI-FlashVSR.txt"
                Path(tmp).write_text("\\n".join(lines) + "\\n")
                subprocess.run(f"pip install -q -r {{tmp}}", shell=True)
        patches_applied.append("comfyui_flashvsr_installed")

if {bool(need_latentsync_nodes)!r}:
    cn = comfy_dir / "custom_nodes"
    for name, url in [
        ("ComfyUI-VideoHelperSuite", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git"),
        ("ComfyUI-LatentSyncWrapper", "https://github.com/ShmuelRonen/ComfyUI-LatentSyncWrapper.git"),
    ]:
        d = cn / name
        if not d.exists():
            sh(f"git clone --depth 1 {{url}} {{d}}")
            req = d / "requirements.txt"
            if req.exists():
                lines = [
                    l for l in req.read_text().splitlines()
                    if l.strip() and not l.strip().startswith("#")
                    and not any(l.strip().lower().startswith(p) for p in ("torch", "triton", "sageattention"))
                ]
                if lines:
                    tmp = f"/tmp/req_{{name}}.txt"
                    Path(tmp).write_text("\\n".join(lines) + "\\n")
                    subprocess.run(f"pip install -q -r {{tmp}}", shell=True)
    patches_applied.append("comfyui_latentsync_installed")

if {bool(need_musetalk_nodes)!r}:
    cn = comfy_dir / "custom_nodes"
    for name, url in [
        ("ComfyUI-VideoHelperSuite", "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git"),
        ("ComfyUI-MuseTalk", "https://github.com/TMElyralab/ComfyUI-MuseTalk.git"),
    ]:
        d = cn / name
        if not d.exists():
            subprocess.run(f"git clone --depth 1 {{url}} {{d}}", shell=True, check=False)
            req = d / "requirements.txt"
            if req.exists():
                lines = [
                    l for l in req.read_text().splitlines()
                    if l.strip() and not l.strip().startswith("#")
                    and not any(l.strip().lower().startswith(p) for p in ("torch", "triton", "sageattention"))
                ]
                if lines:
                    tmp = f"/tmp/req_{{name}}.txt"
                    Path(tmp).write_text("\\n".join(lines) + "\\n")
                    subprocess.run(f"pip install -q -r {{tmp}}", shell=True)
    patches_applied.append("comfyui_musetalk_installed")

if {bool(need_h3_accel_nodes)!r}:
    cn = comfy_dir / "custom_nodes"
    for name, url in [
        ("ComfyUI-sol-attn", "https://github.com/Saganaki22/ComfyUI-sol-attn.git"),
        ("liteca-comfyui", "https://github.com/WASasquatch/liteca-comfyui.git"),
        ("ComfyUI-Spectrum-MiniMax-H3", "https://github.com/xmarre/ComfyUI-Spectrum-MiniMax-H3.git"),
        ("ComfyUI-H3-AudioRefine", "https://github.com/Adudeguyman/ComfyUI-H3-AudioRefine.git"),
    ]:
        try:
            d = cn / name
            if not d.exists():
                subprocess.run(f"git clone --depth 1 {{url}} {{d}}", shell=True, check=False, timeout=90)
                req = d / "requirements.txt"
                if req.is_file():
                    lines = [
                        l for l in req.read_text().splitlines()
                        if l.strip() and not l.strip().startswith("#")
                        and not any(l.strip().lower().startswith(p) for p in ("torch", "triton", "sageattention"))
                    ]
                    if lines:
                        tmp = f"/tmp/req_{{name}}.txt"
                        Path(tmp).write_text("\\n".join(lines) + "\\n")
                        subprocess.run(f"pip install -q -r {{tmp}}", shell=True, check=False, timeout=120)
            if d.exists():
                patches_applied.append(f"h3_accel_{{name}}")
        except Exception as _ha_e:
            print(f"H3_ACCEL_SKIP {{name}}:", _ha_e, flush=True)

if {bool(need_h3_safe_sage)!r}:
    cn = comfy_dir / "custom_nodes"
    try:
        subprocess.run("pip install -q --prefer-binary sageattention", shell=True, check=False, timeout=90)
        _has_sage_fp8 = subprocess.run(
            ["python3", "-c", "import sageattention as sa; assert hasattr(sa, 'sageattn_qk_int8_pv_fp8_cuda')"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        ).returncode == 0
        if _has_sage_fp8:
            for name, url in [
                ("ComfyUI-KJNodes", "https://github.com/kijai/ComfyUI-KJNodes.git"),
                ("ComfyUI-MiniMaxH3-SafeSageAttention", "https://github.com/liaowu-boos/ComfyUI-MiniMaxH3-SafeSageAttention.git"),
            ]:
                d = cn / name
                if not d.exists():
                    sh(f"git clone --depth 1 {{url}} {{d}}")
            patches_applied.append("h3_safe_sage_attention")
        else:
            print("H3_SAFE_SAGE_SKIP: sageattention>=2.2 fp8 cuda unavailable, using native PyTorch SDPA", flush=True)
    except Exception as _se:
        print("H3_SAFE_SAGE_SKIP:", _se, flush=True)

if {bool(need_teacache)!r}:
    cn = comfy_dir / "custom_nodes"
    try:
        tc_dir = cn / "ComfyUI-TeaCache"
        if not tc_dir.exists():
            sh(f"git clone --depth 1 https://github.com/welltop-cn/ComfyUI-TeaCache.git {{tc_dir}}")
        patches_applied.append("comfyui_teacache")
    except Exception as _te_tc:
        print("TEACACHE_SETUP_SKIP:", _te_tc, flush=True)

# 4. 固化补丁 2: 校验 clip_vision_h.safetensors 为标准 Comfy-Org HF 格式（非 Kijai open-clip 格式）
def _is_valid_model_file(path: Path, local_rel: str) -> bool:
    min_bytes = 1 * 1024 * 1024 if local_rel.endswith("Prompt.safetensors") else 10 * 1024 * 1024
    if not path.is_file() or path.stat().st_size <= min_bytes:
        return False
    if local_rel.endswith("clip_vision_h.safetensors"):
        try:
            with open(path, "rb") as f:
                hdr_len = struct.unpack("<Q", f.read(8))[0]
                hdr = json.loads(f.read(min(hdr_len, 2 * 1024 * 1024)).decode("utf-8", errors="ignore"))
            if not any(k.startswith("vision_model.") for k in hdr.keys()):
                return False
        except Exception:
            return False
    return True

def _link_file(dest: Path, target: Path) -> None:
    if dest.is_symlink() or dest.exists():
        dest.unlink()
    dest.symlink_to(target)

models_root = comfy_dir / "models"
items = {items_json}

def _sync_one(entry):
    repo, remote_rel, local_rel = entry
    dest = models_root / local_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    cache_file = (gdrive_cache_root / local_rel) if gdrive_cache_root else None

    # 优先命中 Google Drive 持久化缓存（秒级软链接，免重下）
    if cache_file and _is_valid_model_file(cache_file, local_rel):
        _link_file(dest, cache_file)
        return {{"file": dest.name, "gb": round(cache_file.stat().st_size / (1024**3), 2), "cached": True, "source": "gdrive"}}

    # 若缓存里存在旧版坏文件（例如 open-clip 格式 clip_vision_h），清理重下
    if cache_file and cache_file.exists() and not _is_valid_model_file(cache_file, local_rel):
        try:
            cache_file.unlink()
            patches_applied.append("replaced_invalid_" + dest.name)
        except Exception:
            pass

    if _is_valid_model_file(dest, local_rel):
        return {{"file": dest.name, "gb": round(dest.stat().st_size / (1024**3), 2), "cached": True, "source": "local"}}
    if dest.is_symlink() or dest.exists():
        dest.unlink()

    url = f"https://huggingface.co/{{repo}}/resolve/main/{{remote_rel}}"
    subprocess.run([
        "aria2c", "-x", "16", "-s", "16", "-k", "4M",
        "--continue=true", "--auto-file-renaming=false",
        "--summary-interval=0", "--console-log-level=warn",
        "-d", str(dest.parent), "-o", dest.name, url
    ], check=True)
    size_bytes = dest.stat().st_size

    # 下载完成后原子回写到 Google Drive 缓存并切换软链接（空间不足时安全跳过）
    persisted = False
    if cache_file:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            _, _, drive_free = shutil.disk_usage(str(cache_file.parent))
            if drive_free > size_bytes + 5 * (1024**3):
                tmp_cache = cache_file.with_suffix(cache_file.suffix + ".tmp")
                shutil.copy2(dest, tmp_cache)
                os.replace(tmp_cache, cache_file)
                _link_file(dest, cache_file)
                persisted = True
        except Exception as _pe:
            print("GDRIVE_SAVE_SKIP:", dest.name, _pe, flush=True)

    return {{
        "file": dest.name,
        "gb": round(size_bytes / (1024**3), 2),
        "cached": False,
        "source": "gdrive_saved" if persisted else "hf_local",
    }}

with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
    downloaded = list(ex.map(_sync_one, items))

# 5. 同机集成部署 IndexTTS-2（独立 Python 3.11 uv venv，零依赖冲突；权重持久化到 Google Drive）
indextts_ready = False
indextts_error = ""
if {bool(with_indextts)!r}:
    try:
        tts_dir = Path("/content/index-tts")
        if not tts_dir.exists():
            sh("git clone --depth 1 https://github.com/index-tts/index-tts.git /content/index-tts")
        if not shutil.which("uv"):
            sh("pip install -q uv")
        venv_marker = tts_dir / ".filmkit_tts_venv_ok"
        if not venv_marker.exists() or not (tts_dir / ".venv" / "bin" / "python").is_file():
            sh("cd /content/index-tts && uv sync --no-dev && uv pip install --python /content/index-tts/.venv/bin/python -q fastapi uvicorn huggingface_hub")
            venv_marker.write_text("ok")

        ckpt_dir = tts_dir / "checkpoints"
        voices_dir = tts_dir / "examples" / "voices"
        if gdrive_cache_root:
            gd_tts = gdrive_cache_root / "indextts2"
            gd_ckpt = gd_tts / "checkpoints"
            gd_voices = gd_tts / "voices"
            gd_ckpt.mkdir(parents=True, exist_ok=True)
            gd_voices.mkdir(parents=True, exist_ok=True)
            if ckpt_dir.exists() and not ckpt_dir.is_symlink():
                shutil.rmtree(ckpt_dir)
            if not ckpt_dir.is_symlink():
                ckpt_dir.symlink_to(gd_ckpt)
            voices_dir.parent.mkdir(parents=True, exist_ok=True)
            if voices_dir.exists() and not voices_dir.is_symlink():
                shutil.rmtree(voices_dir)
            if not voices_dir.is_symlink():
                voices_dir.symlink_to(gd_voices)
        else:
            ckpt_dir.mkdir(parents=True, exist_ok=True)
            voices_dir.mkdir(parents=True, exist_ok=True)

        tts_py = str(tts_dir / ".venv" / "bin" / "python")
        if not (ckpt_dir / "gpt.pth").is_file() or not (ckpt_dir / "s2mel.pth").is_file():
            subprocess.run([
                tts_py, "-c",
                "from huggingface_hub import snapshot_download; "
                "snapshot_download('IndexTeam/IndexTTS-2', local_dir='/content/index-tts/checkpoints', "
                "ignore_patterns=['qwen0.6bemo4-merge/*'])"
            ], check=True)
        if not (ckpt_dir / "hf_cache" / "bigvgan" / "bigvgan_generator.pt").is_file():
            subprocess.run([
                tts_py, "-c",
                "from indextts.utils.model_download import ensure_models_available; "
                "ensure_models_available('/content/index-tts/checkpoints')"
            ], cwd="/content/index-tts", check=True)
        if len(list(voices_dir.glob("voice_*.wav"))) < 8:
            subprocess.run([
                tts_py, "-c",
                "import shutil; from pathlib import Path; from huggingface_hub import snapshot_download; "
                "d = Path(snapshot_download('IndexTeam/IndexTTS-2-Demo', repo_type='space', allow_patterns=['examples/voice_*.wav'])); "
                "out = Path('/content/index-tts/examples/voices'); out.mkdir(parents=True, exist_ok=True); "
                "[shutil.copy2(p, out / p.name) for p in sorted((d / 'examples').glob('voice_*.wav'))]"
            ], check=True)

        (tts_dir / "api_server.py").write_bytes(base64.b64decode({indextts_server_b64}))
        indextts_ready = True
    except Exception as _te:
        indextts_error = str(_te)
        print("INDEXTTS_SETUP_WARN:", _te, flush=True)

cache_hits = sum(1 for m in downloaded if m.get("cached"))
print("FILMKIT_SETUP:" + json.dumps({{
    "elapsed_s": round(time.time() - t0, 1),
    "gdrive_mounted": gdrive_mounted,
    "cache_hits": cache_hits,
    "patches_applied": patches_applied,
    "models": downloaded,
    "indextts_ready": indextts_ready,
    "indextts_error": indextts_error,
}}, ensure_ascii=False))
"""


def _build_launch_code(
    control_token: str,
    *,
    with_indextts: bool = True,
    dual_worker: bool = False,
    highvram: bool | None = None,
) -> str:
    return f"""import base64, concurrent.futures, http.server, json, os, re, shutil, socketserver, subprocess, tempfile, threading, time, urllib.request
from pathlib import Path

CONTROL_TOKEN = {json.dumps(control_token)}
STARTED_AT = time.time()
SHUTDOWN_STATE = {{"requested_at": 0.0, "error": ""}}
ENABLE_DUAL_WORKER = {bool(dual_worker)!r}
HIGHVRAM_OPT = {highvram!r}
_HOT_INSTALL_LOCK = threading.Lock()
_FACELOCK_LOCK = threading.Lock()

# 1. 清理旧进程
subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
subprocess.run("pkill -f '/content/index-tts/api_server.py' || true", shell=True)
subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

# 1.5. 探测显存总量：仅单路 >=120GB 超大显存卡（如 H200 141GB / B200 180GB）自动开启 --highvram；
# 80~96GB 卡（G4 96GB / A100/H100 80GB）在跑 H3 33B (38GB) + Qwen3-VL 32B (26GB) + 多 LoRA + 14s/9图参考时
# 若强开 --highvram 会把文本编码器与 DiT 同时钉死在显存中引发次轮 OOM，默认由 ComfyUI 智能换出至大内存（>40GB 余量）
_pre_vram_gb = 0.0
if shutil.which("nvidia-smi"):
    _nv = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
        capture_output=True, text=True,
    )
    if _nv.returncode == 0 and _nv.stdout.strip():
        try:
            _pre_vram_gb = round(float(_nv.stdout.strip().splitlines()[0].strip()) / 1024.0, 1)
        except Exception:
            _pre_vram_gb = 0.0
_use_highvram = bool(HIGHVRAM_OPT) if HIGHVRAM_OPT is not None else ((not ENABLE_DUAL_WORKER) and _pre_vram_gb >= 120.0)

# 2. 启动主 ComfyUI (8188)
comfy_cmd = ["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", "8188"]
if _use_highvram:
    comfy_cmd.append("--highvram")
comfy_log = open("/tmp/comfyui.log", "w")
comfy_proc = subprocess.Popen(
    comfy_cmd,
    cwd="/content/ComfyUI",
    stdout=comfy_log,
    stderr=subprocess.STDOUT,
    start_new_session=True,
)

stats = None
for _ in range(90):
    if comfy_proc.poll() is not None:
        raise RuntimeError("ComfyUI exited early: " + Path("/tmp/comfyui.log").read_text()[-1200:])
    try:
        with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=2) as r:
            stats = json.loads(r.read().decode())
            break
    except Exception:
        time.sleep(1)
if not stats:
    raise RuntimeError("ComfyUI startup timeout")

# 2.2. 大显存 GPU (>=75GB，如 G4 96GB / A100 80GB) 自动拉起第二路 ComfyUI Worker (8189) 支持 2x 并行超分
comfy_proc2 = None
comfy2_ready = False
_dev0 = (stats.get("devices") or [{{}}])[0]
_vram_total_gb = round(_dev0.get("vram_total", 0) / (1024**3), 1)
if ENABLE_DUAL_WORKER and _vram_total_gb >= 75.0:
    comfy_log2 = open("/tmp/comfyui_w2.log", "w")
    comfy_proc2 = subprocess.Popen(
        ["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", "8189"],
        cwd="/content/ComfyUI",
        stdout=comfy_log2,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    for _ in range(60):
        if comfy_proc2.poll() is not None:
            print("COMFY_W2_EARLY_EXIT:", Path("/tmp/comfyui_w2.log").read_text(errors="ignore")[-400:], flush=True)
            break
        try:
            with urllib.request.urlopen("http://127.0.0.1:8189/system_stats", timeout=2) as r:
                if r.status == 200:
                    comfy2_ready = True
                    break
        except Exception:
            time.sleep(1)

# 2.5. 启动同机 IndexTTS-2 API 服务 (127.0.0.1:8766，按需懒加载 + 45s 闲置自动卸载显存)
tts_proc = None
tts_ready = False
if {bool(with_indextts)!r} and Path("/content/index-tts/api_server.py").is_file() and Path("/content/index-tts/.venv/bin/python").is_file():
    tts_log = open("/tmp/indextts2.log", "w")
    tts_env = dict(os.environ)
    tts_env["INDEXTTS_PORT"] = "8766"
    tts_env["INDEXTTS_IDLE_UNLOAD_SEC"] = "45"
    tts_env["HF_HUB_CACHE"] = "/content/index-tts/checkpoints/hf_cache"
    tts_env["PYTHONUNBUFFERED"] = "1"
    tts_proc = subprocess.Popen(
        ["/content/index-tts/.venv/bin/python", "/content/index-tts/api_server.py"],
        cwd="/content/index-tts",
        env=tts_env,
        stdout=tts_log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    for _ in range(30):
        if tts_proc.poll() is not None:
            print("INDEXTTS_EARLY_EXIT:", Path("/tmp/indextts2.log").read_text(errors="ignore")[-600:], flush=True)
            break
        try:
            with urllib.request.urlopen("http://127.0.0.1:8766/health", timeout=2) as r:
                if r.status == 200:
                    tts_ready = True
                    break
        except Exception:
            time.sleep(1)

def _hot_download_models(items, gdrive_cache_dir="/content/drive/MyDrive/filmkit_models"):
    models_root = Path("/content/ComfyUI/models")
    gd_root = Path(gdrive_cache_dir) if Path("/content/drive/MyDrive").exists() and gdrive_cache_dir else None
    if not shutil.which("aria2c"):
        subprocess.run("apt-get update -qq && apt-get install -y -qq aria2", shell=True, check=False)

    def _one(entry):
        repo, remote_rel, local_rel = entry[0], entry[1], entry[2]
        dest = models_root / local_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        min_b = 1 * 1024 * 1024 if local_rel.endswith("Prompt.safetensors") else 10 * 1024 * 1024
        if dest.is_file() and dest.stat().st_size > min_b:
            return {{"file": dest.name, "gb": round(dest.stat().st_size / (1024**3), 2), "cached": True, "source": "local"}}
        if gd_root is not None:
            cf = gd_root / local_rel
            if cf.is_file() and cf.stat().st_size > min_b:
                if dest.is_symlink() or dest.exists():
                    dest.unlink()
                dest.symlink_to(cf)
                return {{"file": dest.name, "gb": round(cf.stat().st_size / (1024**3), 2), "cached": True, "source": "gdrive"}}
        if dest.is_symlink() or dest.exists():
            dest.unlink()
        url = f"https://huggingface.co/{{repo}}/resolve/main/{{remote_rel}}"
        subprocess.run([
            "aria2c", "-x", "16", "-s", "16", "-k", "4M",
            "--continue=true", "--auto-file-renaming=false",
            "--summary-interval=0", "--console-log-level=warn",
            "-d", str(dest.parent), "-o", dest.name, url,
        ], check=True)
        return {{"file": dest.name, "gb": round(dest.stat().st_size / (1024**3), 2), "cached": False, "source": "hf_hot"}}

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        return list(ex.map(_one, items))

def _ensure_remote_facefusion():
    ff_dir = Path("/content/facefusion")
    marker = ff_dir / ".filmkit_ff_gpu_ok"
    py_bin = ff_dir / ".venv" / "bin" / "python"
    if marker.is_file() and py_bin.is_file() and (ff_dir / "facefusion.py").is_file():
        return ff_dir, py_bin
    if not ff_dir.exists():
        subprocess.run(["git", "clone", "--depth", "1", "https://github.com/facefusion/facefusion.git", str(ff_dir)], check=True)
    if not shutil.which("uv"):
        subprocess.run(["pip", "install", "-q", "uv"], check=True)
    if not py_bin.is_file():
        subprocess.run(["uv", "venv", "--python", "3.12", str(ff_dir / ".venv")], check=True)
    subprocess.run([
        "uv", "pip", "install", "--python", str(py_bin), "-q",
        "numpy<2.3", "opencv-python-headless", "onnx", "onnxruntime-gpu",
        "pillow", "scipy", "tqdm", "psutil", "filetype", "gradio",
    ], check=True)
    marker.write_text("ok")
    return ff_dir, py_bin

def _run_remote_facelock(payload):
    ff_dir, py_bin = _ensure_remote_facefusion()
    raw_vid = base64.b64decode(payload["video_b64"])
    targets = payload.get("targets") or []
    if not targets:
        raise ValueError("targets 不能为空")
    t0 = time.time()
    swapper = str(payload.get("swapper_model") or "hyperswap_1b_256").strip()
    pixel_boost = str(payload.get("pixel_boost") or "512x512").strip()
    enhancer = str(payload.get("enhancer_model") or "gpen_bfr_512").strip()
    use_enh = bool(enhancer and enhancer.lower() not in ("none", "off", "false"))
    base_blend = max(0, min(100, int(payload.get("enhancer_blend", 35))))
    angle_adaptive = bool(payload.get("angle_adaptive", True))
    shot_scale = str(payload.get("shot_scale") or "").strip().lower()
    if angle_adaptive and shot_scale in ("wide", "long", "establishing"):
        blend = min(base_blend, 22)
    elif angle_adaptive and shot_scale in ("medium", "medium_wide", "ots"):
        blend = min(base_blend, 30)
    else:
        blend = base_blend
    occluder = str(payload.get("occluder_model") or "xseg_3").strip()
    raw_blur = float(payload.get("mask_blur", 0.35))
    mask_blur = max(raw_blur, 0.40) if angle_adaptive else raw_blur
    threads = max(1, min(16, int(payload.get("threads", 4))))
    vq = max(50, min(100, int(payload.get("video_quality", 92))))
    providers = ["cuda"] if shutil.which("nvidia-smi") else ["cpu"]

    with tempfile.TemporaryDirectory(prefix="filmkit_gpu_fl_") as td_s:
        td = Path(td_s)
        in_mp4 = td / "input.mp4"
        in_mp4.write_bytes(raw_vid)
        cur_in = in_mp4
        labels = []
        for idx, tgt in enumerate(targets):
            ext = str(tgt.get("ext") or ".jpg")
            if not ext.startswith("."):
                ext = "." + ext
            src_img = td / f"src_{{idx:02d}}{{ext}}"
            src_img.write_bytes(base64.b64decode(tgt["image_b64"]))
            step_out = td / f"pass_{{idx:02d}}.mp4"
            procs = ["face_swapper", "face_enhancer"] if use_enh else ["face_swapper"]
            mode = str(tgt.get("mode") or ("one" if len(targets) == 1 else "reference")).strip().lower()
            mask_args = (
                [
                    "--face-mask-types", "box", "occlusion", "region",
                    "--face-mask-regions", "skin", "left-eyebrow", "right-eyebrow",
                    "left-eye", "right-eye", "nose", "mouth", "upper-lip", "lower-lip",
                ]
                if angle_adaptive
                else ["--face-mask-types", "box", "occlusion"]
            )
            cmd = [
                str(py_bin), str(ff_dir / "facefusion.py"), "headless-run",
                "-s", str(src_img), "-t", str(cur_in), "-o", str(step_out),
                "--processors", *procs,
                "--face-swapper-model", swapper,
                "--face-swapper-pixel-boost", pixel_boost,
                "--face-selector-mode", mode if mode in ("one", "many", "reference") else "one",
                "--face-selector-order", str(tgt.get("order") or "left-right"),
                *mask_args,
                "--face-occluder-model", occluder,
                "--face-mask-blur", f"{{max(0.0, min(1.0, round(mask_blur / 0.05) * 0.05)):.2f}}",
                "--output-video-encoder", "libx264",
                "--output-video-quality", str(vq),
                "--execution-providers", *providers,
                "--execution-thread-count", str(threads),
                "--log-level", "warn",
            ]
            if use_enh:
                cmd += ["--face-enhancer-model", enhancer, "--face-enhancer-blend", str(blend)]
            gender = str(tgt.get("gender") or "auto").strip().lower()
            if gender in ("male", "female"):
                cmd += ["--face-selector-gender", gender]
            if mode == "reference":
                dist = max(0.05, min(1.0, round(float(tgt.get("distance", 0.75)) / 0.05) * 0.05))
                cmd += [
                    "--reference-face-position", str(max(0, int(tgt.get("position", idx)))),
                    "--reference-frame-number", str(max(0, int(tgt.get("frame", 0)))),
                    "--reference-face-distance", f"{{dist:.2f}}",
                ]
            env = dict(os.environ)
            env["TMPDIR"] = str(td)
            res = subprocess.run(cmd, cwd=str(ff_dir), env=env, capture_output=True, text=True, timeout=600)
            if res.returncode != 0 or not step_out.is_file() or step_out.stat().st_size < 10_000:
                raise RuntimeError(f"FaceFusion CUDA failed (rc={{res.returncode}}): {{((res.stderr or '') + (res.stdout or ''))[-350:]}}")
            cur_in = step_out
            labels.append(str(tgt.get("label") or f"face_{{idx}}"))
        final_out = td / "final_remux.mp4"
        if shutil.which("ffmpeg"):
            rmx = subprocess.run([
                "ffmpeg", "-y", "-i", str(cur_in), "-i", str(in_mp4),
                "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-c:a", "copy",
                "-shortest", "-movflags", "+faststart", str(final_out),
            ], capture_output=True, text=True)
            if rmx.returncode != 0 or not final_out.is_file():
                final_out = cur_in
        else:
            final_out = cur_in
        out_b64 = base64.b64encode(final_out.read_bytes()).decode("ascii")
        return {{
            "ok": True,
            "video_b64": out_b64,
            "meta": {{
                "applied": True,
                "backend": "remote_gpu",
                "providers": providers,
                "model": swapper,
                "enhancer": enhancer,
                "labels": labels,
                "elapsed_s": round(time.time() - t0, 2),
            }},
        }}

def _run_remote_face_similarity(payload):
    # 复用远端已安装的 FaceFusion ONNX ArcFace 人脸识别器，毫秒级计算参考照与生成帧的 512 维余弦相似度
    ff_dir, py_bin = _ensure_remote_facefusion()
    ref_b64 = payload.get("ref_image_b64") or ""
    frm_b64 = payload.get("frame_image_b64") or ""
    if not ref_b64 or not frm_b64:
        raise ValueError("ref_image_b64 与 frame_image_b64 不能为空")
    with tempfile.TemporaryDirectory(prefix="filmkit_gpu_sim_") as td_s:
        td = Path(td_s)
        ref_p = td / "ref.jpg"
        frm_p = td / "frame.jpg"
        ref_p.write_bytes(base64.b64decode(ref_b64))
        frm_p.write_bytes(base64.b64decode(frm_b64))
        probe_script = "\\n".join([
            "import json, os, sys, numpy as np",
            "sys.path.insert(0, sys.argv[1])",
            "os.chdir(sys.argv[1])",
            "from facefusion import state_manager",
            "from facefusion.vision import read_static_image",
            "for k, v in (",
            "    ('execution_providers', ['cuda'] if sys.argv[4] == '1' else ['cpu']),",
            "    ('execution_device_ids', ['0']),",
            "    ('execution_thread_count', 4),",
            "    ('download_providers', ['github', 'huggingface']),",
            "    ('download_scope', 'lite'),",
            "    ('face_detector_model', 'yolo_face'),",
            "    ('face_detector_size', '640x640'),",
            "    ('face_detector_score', 0.35),",
            "    ('face_detector_angles', [0]),",
            "    ('face_detector_margin', [0, 0, 0, 0]),",
            "    ('face_landmarker_model', '2dfan4'),",
            "    ('face_landmarker_score', 0.35),",
            "):",
            "    state_manager.init_item(k, v)",
            "try:",
            "    from facefusion.face_creator import get_many_faces, get_one_face",
            "    f1 = get_one_face(get_many_faces([read_static_image(sys.argv[2])]))",
            "    f2s = list(get_many_faces([read_static_image(sys.argv[3])]) or [])",
            "except ImportError:",
            "    from facefusion.face_analyser import get_one_face, get_many_faces",
            "    f1 = get_one_face(read_static_image(sys.argv[2]))",
            "    f2s = list(get_many_faces(read_static_image(sys.argv[3])) or [])",
            "def _v(f):",
            "    v = getattr(f, 'embedding_norm', None)",
            "    if v is None: v = getattr(f, 'normed_embedding', None)",
            "    return np.asarray(v, dtype=np.float32)",
            "if f1 is None or not f2s:",
            "    print(json.dumps({{'ok': False, 'reason': 'no_face_detected'}}))",
            "else:",
            "    r = _v(f1)",
            "    sim = max(float(np.dot(r, _v(f))) for f in f2s)",
            "    print(json.dumps({{'ok': True, 'similarity': round(sim, 4), 'faces': len(f2s), 'method': 'arcface_remote_gpu'}}))",
        ])
        has_gpu = "1" if shutil.which("nvidia-smi") else "0"
        r = subprocess.run(
            [str(py_bin), "-c", probe_script, str(ff_dir), str(ref_p), str(frm_p), has_gpu],
            cwd=str(ff_dir), capture_output=True, text=True, timeout=45,
        )
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{{")]
        if r.returncode != 0 or not lines:
            raise RuntimeError(f"remote arcface failed: {{((r.stderr or '') + (r.stdout or ''))[-240:]}}")
        return json.loads(lines[-1])

_AUDIO_TOOL_LOCK = threading.Lock()

def _run_remote_bgm_gen(body):
    # 云端 GPU 开源纯器乐配乐（优先 ACE-Step 商用开源音乐模型，其次 transformers MusicGen）
    import base64 as _b64
    import tempfile as _tf
    prompt = str(body.get("prompt") or "warm cinematic instrumental film score, piano and cello, no vocals").strip()
    dur = max(10.0, min(180.0, float(body.get("duration_sec") or 45.0)))
    with _tf.TemporaryDirectory(prefix="filmkit_bgm_") as td:
        out_wav = Path(td) / "bgm.wav"
        out_mp3 = Path(td) / "bgm.mp3"
        try:
            from acestep.pipeline_ace_step import ACEStepPipeline
            pipe = globals().get("_ACESTEP_PIPE")
            if pipe is None:
                pipe = ACEStepPipeline(dtype="bfloat16", cpu_offload=True)
                globals()["_ACESTEP_PIPE"] = pipe
            pipe(audio_duration=dur, prompt=prompt, lyrics="[instrumental]", save_path=str(out_wav), infer_step=27)
            if out_wav.is_file() and out_wav.stat().st_size > 4096:
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True)
                return {{"ok": True, "engine": "acestep", "model": "ACE-Step-v1-3.5B", "audio_b64": _b64.b64encode(out_mp3.read_bytes()).decode("ascii")}}
        except Exception:
            pass
        if not bool(body.get("allow_musicgen_fallback", False)):
            return {{"ok": False, "error": "musicgen_small_disabled_by_default"}}
        try:
            import torch
            import scipy.io.wavfile as wavfile
            from transformers import AutoProcessor, MusicgenForConditionalGeneration
            proc = globals().get("_MUSICGEN_PROC")
            mdl = globals().get("_MUSICGEN_MDL")
            if proc is None or mdl is None:
                proc = AutoProcessor.from_pretrained("facebook/musicgen-small")
                mdl = MusicgenForConditionalGeneration.from_pretrained("facebook/musicgen-small")
                if torch.cuda.is_available():
                    mdl = mdl.to("cuda")
                globals()["_MUSICGEN_PROC"] = proc
                globals()["_MUSICGEN_MDL"] = mdl
            inputs = proc(text=[prompt], padding=True, return_tensors="pt")
            if torch.cuda.is_available():
                inputs = {{k: v.to("cuda") for k, v in inputs.items()}}
            max_tokens = max(256, min(1500, int(dur * 50)))
            audio_values = mdl.generate(**inputs, max_new_tokens=max_tokens)
            sr = int(mdl.config.audio_encoder.sampling_rate)
            wavfile.write(str(out_wav), rate=sr, data=audio_values[0, 0].cpu().numpy())
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(out_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3)], check=True)
            return {{"ok": True, "engine": "musicgen", "model": "facebook/musicgen-small", "audio_b64": _b64.b64encode(out_mp3.read_bytes()).decode("ascii")}}
        except Exception as e:
            return {{"ok": False, "error": f"no_local_bgm_model: {{str(e)[:180]}}"}}

def _run_remote_align_words(body):
    # 利用云端 GPU 已安装的 faster-whisper / openai-whisper 提取词级时间戳，供卡点字幕零漂移对齐
    import base64 as _b64
    import tempfile as _tf
    aud_b64 = str(body.get("audio_b64") or "").strip()
    if not aud_b64:
        return {{"ok": False, "error": "missing audio_b64"}}
    lang = str(body.get("language") or "zh").strip() or "zh"
    with _tf.TemporaryDirectory(prefix="filmkit_align_") as td:
        aud_p = Path(td) / "speech.wav"
        aud_p.write_bytes(_b64.b64decode(aud_b64))
        words = []
        try:
            from faster_whisper import WhisperModel
            wm = globals().get("_FASTER_WHISPER_MDL")
            if wm is None:
                dev = "cuda" if shutil.which("nvidia-smi") else "cpu"
                wm = WhisperModel("small", device=dev, compute_type="float16" if dev == "cuda" else "int8")
                globals()["_FASTER_WHISPER_MDL"] = wm
            segs, _ = wm.transcribe(str(aud_p), language=lang, word_timestamps=True)
            for sg in segs:
                for w in (sg.words or []):
                    words.append({{"word": w.word, "start": round(float(w.start), 3), "end": round(float(w.end), 3)}})
            return {{"ok": True, "method": "faster_whisper", "words": words}}
        except Exception:
            pass
        try:
            import whisper
            wm = globals().get("_OPENAI_WHISPER_MDL")
            if wm is None:
                wm = whisper.load_model("small")
                globals()["_OPENAI_WHISPER_MDL"] = wm
            res = wm.transcribe(str(aud_p), language=lang, word_timestamps=True)
            for sg in (res.get("segments") or []):
                for w in (sg.get("words") or []):
                    words.append({{"word": w.get("word", ""), "start": round(float(w.get("start") or 0.0), 3), "end": round(float(w.get("end") or 0.0), 3)}})
            return {{"ok": True, "method": "openai_whisper", "words": words}}
        except Exception as e:
            return {{"ok": False, "error": f"whisper_unavailable: {{str(e)[:180]}}"}}

def _run_remote_foley(body):
    # 视频条件动作拟音接口（接入 MMAudio，按画面动作自动补全放杯子/脚步/衣物摩擦等微音效）
    import base64 as _b64
    import tempfile as _tf
    vid_b64 = str(body.get("video_b64") or "").strip()
    prompt = str(body.get("prompt") or "realistic live-action subtle room foley").strip()
    if not vid_b64:
        return {{"ok": False, "error": "missing video_b64"}}
    with _tf.TemporaryDirectory(prefix="filmkit_foley_") as td:
        in_mp4 = Path(td) / "clip.mp4"
        out_wav = Path(td) / "foley.wav"
        in_mp4.write_bytes(_b64.b64decode(vid_b64))
        try:
            import mmaudio
            cli_bin = shutil.which("mmaudio-demo") or ""
            if cli_bin:
                subprocess.run([cli_bin, "--video", str(in_mp4), "--prompt", prompt, "--output", str(td)], check=True, timeout=150)
                wavs = list(Path(td).glob("*.wav"))
                if wavs:
                    return {{"ok": True, "model": "mmaudio", "audio_b64": _b64.b64encode(wavs[0].read_bytes()).decode("ascii")}}
            return {{"ok": False, "error": "mmaudio_cli_not_found"}}
        except Exception as e:
            return {{"ok": False, "error": f"mmaudio_not_installed: {{str(e)[:160]}}"}}

def _run_remote_enhance_dialogue(body):
    # 云端 GPU 48kHz 两段式神经对白精修：ClearerVoice MossFormer2_SE_48K 去噪去闷 -> NovaSR FastSR 48kHz 高频频带超分（子进程隔离，用完即释显存）
    import base64 as _b64
    import sys as _sys
    import tempfile as _tf
    aud_b64 = str(body.get("audio_b64") or "").strip()
    if not aud_b64:
        return {{"ok": False, "error": "missing audio_b64"}}
    model_name = str(body.get("model") or "MossFormer2_SE_48K").strip() or "MossFormer2_SE_48K"
    enable_sr = "1" if body.get("enable_sr", True) else "0"
    with _tf.TemporaryDirectory(prefix="filmkit_cv_") as td:
        in_wav = Path(td) / "in48.wav"
        mid_wav = Path(td) / "se48.wav"
        out_wav = Path(td) / "out48.wav"
        in_wav.write_bytes(_b64.b64decode(aud_b64))
        try:
            run_py = "\\n".join([
                "import shutil, sys",
                "from clearvoice import ClearVoice",
                "cv = ClearVoice(task='speech_enhancement', model_names=[sys.argv[1]])",
                "res = cv(input_path=sys.argv[2], online_write=False)",
                "cv.write(res, output_path=sys.argv[3])",
                "tag = sys.argv[1]",
                "shutil.copy2(sys.argv[3], sys.argv[4])",
                "if sys.argv[5] == '1':",
                "    try:",
                "        import soundfile as sf",
                "        from NovaSR import FastSR",
                "        sr = FastSR(half=True)",
                "        w = sr.load_audio(sys.argv[3])",
                "        o = sr.infer(w).float().cpu().squeeze().numpy()",
                "        sf.write(sys.argv[4], o, 48000)",
                "        tag = sys.argv[1] + '+NovaSR_48K'",
                "    except Exception:",
                "        pass",
                "print('ENH_TAG=' + tag)",
            ])
            r = subprocess.run([_sys.executable, "-c", run_py, model_name, str(in_wav), str(mid_wav), str(out_wav), enable_sr], capture_output=True, text=True, timeout=180)
            if r.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 2048:
                tag = model_name
                for ln in (r.stdout or "").splitlines():
                    if ln.startswith("ENH_TAG="):
                        tag = ln.split("=", 1)[1].strip() or model_name
                return {{"ok": True, "model": tag, "audio_b64": _b64.b64encode(out_wav.read_bytes()).decode("ascii")}}
            return {{"ok": False, "error": f"clearvoice_rc={{r.returncode}}: {{((r.stderr or '') + (r.stdout or ''))[-220:]}}"}}
        except Exception as e:
            return {{"ok": False, "error": f"clearvoice_unavailable: {{str(e)[:200]}}"}}

# 3. 同进程守护线程起安全控制端点 (127.0.0.1:8199)，支持 /health, /install-models, /face-lock, /face-similarity, /generate-bgm, /align-words, /foley, /enhance-dialogue, /shutdown
if getattr(globals().get("_FILMKIT_CTRL_SRV"), "shutdown", None):
    try:
        globals()["_FILMKIT_CTRL_SRV"].shutdown()
        globals()["_FILMKIT_CTRL_SRV"].server_close()
    except Exception:
        pass

class _FilmkitCtrlHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        return

    def _auth_ok(self):
        import hmac as _hmac
        got = (self.headers.get("Authorization") or "").encode("utf-8")
        exp = f"Bearer {{CONTROL_TOKEN}}".encode("utf-8")
        return _hmac.compare_digest(got, exp)

    def _json(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self):
        clen = int(self.headers.get("Content-Length") or "0")
        if clen <= 0:
            return {{}}
        return json.loads(self.rfile.read(clen).decode("utf-8"))

    def do_GET(self):
        if not self._auth_ok():
            return self._json(401, {{"error": "unauthorized"}})
        if self.path.split("?", 1)[0] == "/health":
            gpu = {{"gpu": "", "vram_total_gb": 0.0, "vram_free_gb": 0.0, "gpu_util": 0}}
            if shutil.which("nvidia-smi"):
                r = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,utilization.gpu", "--format=csv,noheader,nounits"],
                    capture_output=True, text=True
                )
                if r.returncode == 0 and r.stdout.strip():
                    p = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                    gpu["gpu"] = p[0]
                    if len(p) >= 4:
                        gpu["vram_total_gb"] = round(float(p[1]) / 1024.0, 1)
                        gpu["vram_free_gb"] = round(float(p[2]) / 1024.0, 1)
                        gpu["gpu_util"] = int(float(p[3]))
            return self._json(200, {{
                "ok": True,
                "comfy_alive": comfy_proc.poll() is None,
                "tts_alive": (tts_proc is not None and tts_proc.poll() is None),
                "capabilities": ["health", "shutdown", "install_models", "face_lock", "face_similarity", "bgm_gen", "align_words", "foley", "enhance_dialogue"],
                "uptime_sec": round(time.time() - STARTED_AT, 1),
                "shutdown_requested_at": SHUTDOWN_STATE["requested_at"],
                "shutdown_error": SHUTDOWN_STATE["error"],
                **gpu,
            }})
        return self._json(404, {{"error": "not found"}})

    def do_POST(self):
        if not self._auth_ok():
            return self._json(401, {{"error": "unauthorized"}})
        route = self.path.split("?", 1)[0]
        if route == "/install-models":
            try:
                body = self._read_json()
                items = body.get("items") or []
                gd_dir = str(body.get("gdrive_cache_dir") or "/content/drive/MyDrive/filmkit_models")
                t0 = time.time()
                with _HOT_INSTALL_LOCK:
                    installed = _hot_download_models(items, gdrive_cache_dir=gd_dir)
                return self._json(200, {{"ok": True, "installed": installed, "elapsed_s": round(time.time() - t0, 1)}})
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/face-lock":
            try:
                body = self._read_json()
                with _FACELOCK_LOCK:
                    res = _run_remote_facelock(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/face-similarity":
            try:
                body = self._read_json()
                with _FACELOCK_LOCK:
                    res = _run_remote_face_similarity(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/generate-bgm":
            try:
                body = self._read_json()
                with _AUDIO_TOOL_LOCK:
                    res = _run_remote_bgm_gen(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/align-words":
            try:
                body = self._read_json()
                with _AUDIO_TOOL_LOCK:
                    res = _run_remote_align_words(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/foley":
            try:
                body = self._read_json()
                with _AUDIO_TOOL_LOCK:
                    res = _run_remote_foley(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/enhance-dialogue":
            try:
                body = self._read_json()
                with _AUDIO_TOOL_LOCK:
                    res = _run_remote_enhance_dialogue(body)
                return self._json(200, res)
            except Exception as e:
                return self._json(500, {{"ok": False, "error": str(e)[:400]}})
        if route == "/shutdown":
            self._json(200, {{"ok": True, "unassigning": True}})
            SHUTDOWN_STATE["requested_at"] = time.time()
            SHUTDOWN_STATE["error"] = ""
            def _do_shutdown():
                time.sleep(0.6)
                subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
                subprocess.run("pkill -f '/content/index-tts/api_server.py' || true", shell=True)
                try:
                    from google.colab import runtime
                    runtime.unassign()
                except Exception as e:
                    SHUTDOWN_STATE["error"] = repr(e)[:300]
            threading.Thread(target=_do_shutdown, daemon=True).start()
            return
        return self._json(404, {{"error": "not found"}})

class _ReusableTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True

ctrl_srv = _ReusableTCPServer(("127.0.0.1", 8199), _FilmkitCtrlHandler)
globals()["_FILMKIT_CTRL_SRV"] = ctrl_srv
threading.Thread(target=ctrl_srv.serve_forever, daemon=True).start()

def _start_tunnel(port, log_file):
    lp = Path(log_file)
    if not shutil.which("cloudflared"):
        subprocess.run(
            "curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o /usr/local/bin/cloudflared && chmod +x /usr/local/bin/cloudflared",
            shell=True, check=True,
        )
    last_log = ""
    for attempt, proto in enumerate(("http2", "auto", "http2", "http2"), 1):
        cmd = ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{{port}}", "--no-autoupdate"]
        if proto != "auto":
            cmd.extend(["--protocol", proto])
        fh = open(lp, "w")
        proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, start_new_session=True)
        for _ in range(45):
            txt = lp.read_text(errors="ignore")
            m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", txt)
            if m:
                time.sleep(1.5)
                if proc.poll() is None:
                    return m.group(0)
            if proc.poll() is not None:
                break
            time.sleep(1)
        last_log = lp.read_text(errors="ignore")[-500:]
        try:
            proc.terminate()
            proc.wait(timeout=3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        fh.close()
        print(f"CLOUDFLARED_RETRY port={{port}} attempt={{attempt}} proto={{proto}}: {{last_log[-220:]}}", flush=True)
        time.sleep(2 * attempt)
    raise RuntimeError(f"cloudflared tunnel for port {{port}} failed: {{last_log}}")

comfy_url = _start_tunnel(8188, "/tmp/cloudflared_comfy.log")
comfy_url_2 = _start_tunnel(8189, "/tmp/cloudflared_comfy2.log") if comfy2_ready else ""
control_url = _start_tunnel(8199, "/tmp/cloudflared_ctrl.log")
tts_url = _start_tunnel(8766, "/tmp/cloudflared_tts.log") if tts_ready else ""
dev = (stats.get("devices") or [{{}}])[0]
comfy_worker_urls = [u for u in (comfy_url, comfy_url_2) if u]
out = {{
    "comfy_url": comfy_url,
    "comfy_worker_urls": comfy_worker_urls,
    "control_url": control_url,
    "tts_url": tts_url,
    "comfy_version": (stats.get("system") or {{}}).get("comfyui_version", ""),
    "gpu": dev.get("name", ""),
    "vram_total_gb": round(dev.get("vram_total", 0) / (1024**3), 1),
    "vram_free_gb": round(dev.get("vram_free", 0) / (1024**3), 1),
}}
print("FILMKIT_READY:" + json.dumps(out, ensure_ascii=False))
"""


def _build_shutdown_code() -> str:
    return """import subprocess
subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
subprocess.run("pkill -f '/content/index-tts/api_server.py' || true", shell=True)
subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)
print("FILMKIT_STOPPED:1", flush=True)
from google.colab import runtime
runtime.unassign()
"""
