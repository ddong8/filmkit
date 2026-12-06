"""按需云算力托管层 (Colab Pro via colab-mcp + 远程控制通道 + 闲置自动关机):
1) 通过本地 colab-mcp (Stdio JSON-RPC) 桥接本机 Chrome 登录态，自动部署 ComfyUI + 模型 + Cloudflare 隧道。
2) 云端同进程后台线程起轻量安全控制服务 (Bearer Token 鉴权)，提供 /health 显存心跳与 /shutdown 远程释放。
3) 双保险关机 (control_url/shutdown + colab-mcp runtime.unassign)，结合闲置自动关机守卫防止空转烧计算单元。
4) 会话状态持久化到 .filmkit_serve/compute_state.json，Web 服务重启后可无缝接管运行中的云端实例。
"""
from __future__ import annotations

import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

# 允许下载的模型清单 (支持 2 元组 (repo, remote_rel) 或 3 元组 (repo, remote_rel, local_rel))
MODEL_BUNDLES: dict[str, list[tuple[str, ...]]] = {
    "infinitetalk": [
        # Wan 2.1 14B I2V 底座 (本地保存为大写 480P 对齐 filmkit/graphs.py)
        ("Kijai/WanVideo_comfy_fp8_scaled", "I2V/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors"),
        # InfiniteTalk 单人 + 多人空间隔离双权重
        ("Kijai/WanVideo_comfy_fp8_scaled", "InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors"),
        ("Kijai/WanVideo_comfy_fp8_scaled", "InfiniteTalk/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors", "diffusion_models/Wan2_1-InfiniteTalk-Multi_fp8_e4m3fn_scaled_KJ.safetensors"),
        # VAE / 标准 HF 格式 CLIP Vision / T5 / LightX2V 4步蒸馏 LoRA / 中文 wav2vec2
        ("Kijai/WanVideo_comfy", "Wan2_1_VAE_bf16.safetensors", "vae/Wan2_1_VAE_bf16.safetensors"),
        ("Comfy-Org/Wan_2.1_ComfyUI_repackaged", "split_files/clip_vision/clip_vision_h.safetensors", "clip_vision/clip_vision_h.safetensors"),
        ("Kijai/WanVideo_comfy", "umt5-xxl-enc-bf16.safetensors", "text_encoders/umt5-xxl-enc-bf16.safetensors"),
        ("Kijai/WanVideo_comfy", "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "loras/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"),
        ("Kijai/wav2vec2_safetensors", "wav2vec2-chinese-base_fp16.safetensors", "wav2vec2/wav2vec2-chinese-base_fp16.safetensors"),
    ],
    "h3": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    "h3_ref2va": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    # 高精旗舰档（A100 80G / H100 80G / G4 96G 推荐）：
    # pruned_bf16（40.23GB）是纯无量化 16-bit BF16（Comfy-Org 仅把 AdaLN 调制改为等价查表，画质等同 66GB 全量 BF16），
    # 搭配 8-bit 旋转量化 Qwen3-VL 32B（27.14GB）与 FP16 Video VAE + FP32 Audio VAE，原生 768P 画质与中文语义理解最佳
    "h3_bf16": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_fl2va_pruned_bf16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    "h3_ref2va_bf16": [
        ("Comfy-Org/MiniMax-H3", "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_video_vae_fp16.safetensors"),
        ("Comfy-Org/MiniMax-H3", "vae/minimax_h3_audio_vae_fp32.safetensors"),
    ],
    "flashvsr": [
        ("1038lab/FlashVSR", "FlashVSR1_1.safetensors", "FlashVSR/FlashVSR1_1.safetensors"),
        ("1038lab/FlashVSR", "Wan2.1_VAE.safetensors", "FlashVSR/Wan2.1_VAE.safetensors"),
        ("1038lab/FlashVSR", "LQ_proj_in.safetensors", "FlashVSR/LQ_proj_in.safetensors"),
        ("1038lab/FlashVSR", "TCDecoder.safetensors", "FlashVSR/TCDecoder.safetensors"),
        ("1038lab/FlashVSR", "Prompt.safetensors", "FlashVSR/Prompt.safetensors"),
    ],
    "seedvr2": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_int8_convrot.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "seedvr2_fp16": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_fp16.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "seedvr2_sharp_fp16": [
        ("Comfy-Org/SeedVR2", "diffusion_models/seedvr2_7b_sharp_fp16.safetensors"),
        ("Comfy-Org/SeedVR2", "vae/ema_vae_fp16.safetensors"),
    ],
    "wan22_i2v": [
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/diffusion_models/wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
        ("Comfy-Org/Wan_2.2_ComfyUI_Repackaged", "split_files/vae/wan_2.1_vae.safetensors"),
    ],
}


def resolve_bundle_items(model_keys: list[str]) -> list[tuple[str, str, str]]:
    """将模型套餐解析并去重为 [(repo, remote_rel, local_rel), ...]。"""
    seen: set[str] = set()
    resolved: list[tuple[str, str, str]] = []
    for k in model_keys:
        for entry in MODEL_BUNDLES.get(k, []):
            if len(entry) == 3:
                repo, remote_rel, local_rel = entry
            else:
                repo, remote_rel = entry[0], entry[1]
                local_rel = remote_rel[len("split_files/"):] if remote_rel.startswith("split_files/") else remote_rel
            if local_rel in seen:
                continue
            seen.add(local_rel)
            resolved.append((repo, remote_rel, local_rel))
    return resolved


def resolve_colab_mcp_cmd(configured: str = "") -> list[str]:
    """解析本机 colab-mcp 启动命令，兼容绝对路径、~/.local/bin 和 uvx 回退。"""
    cand = (configured or "").strip()
    if cand:
        p = Path(cand).expanduser()
        if p.is_file():
            return [str(p)]
        found = shutil.which(cand)
        if found:
            return [found]

    default_bin = Path.home() / ".local" / "bin" / "colab-mcp"
    if default_bin.is_file():
        return [str(default_bin)]
    which_bin = shutil.which("colab-mcp")
    if which_bin:
        return [which_bin]
    for uvx_cand in ("/opt/homebrew/bin/uvx", "/usr/local/bin/uvx", shutil.which("uvx") or ""):
        if uvx_cand and Path(uvx_cand).is_file():
            return [uvx_cand, "--from", "git+https://github.com/googlecolab/colab-mcp", "colab-mcp"]
    raise RuntimeError(
        "本机未找到 colab-mcp 或 uvx。请先执行: uv tool install git+https://github.com/googlecolab/colab-mcp"
    )


class McpStdioClient:
    """纯标准库实现的轻量 MCP Stdio JSON-RPC 2.0 客户端，用于驱动本地 colab-mcp。"""

    def __init__(self, cmd: list[str], on_log=None):
        self.cmd = list(cmd)
        self.on_log = on_log or (lambda msg: None)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._pending: dict[int, queue.Queue] = {}
        self._next_id = 1
        self._reader: threading.Thread | None = None
        self._closed = False

    def start(self, timeout: float = 20.0) -> dict[str, Any]:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        self._proc = subprocess.Popen(
            self.cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env=env,
        )
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

        resp = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "filmkit-compute", "version": "1.0"},
            },
            timeout=timeout,
        )
        self.notify("notifications/initialized")
        return resp

    def _read_loop(self):
        assert self._proc and self._proc.stdout
        try:
            for raw in self._proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if "id" in msg and ("result" in msg or "error" in msg):
                    req_id = msg["id"]
                    with self._lock:
                        q = self._pending.pop(req_id, None)
                    if q is not None:
                        q.put(msg)
                elif msg.get("method") == "notifications/progress":
                    p = (msg.get("params") or {}).get("message")
                    if p:
                        self.on_log(f"[colab-mcp] {p}")
        finally:
            with self._lock:
                for q in self._pending.values():
                    q.put({"error": {"message": "colab-mcp 进程连接已关闭"}})
                self._pending.clear()

    def notify(self, method: str, params: dict[str, Any] | None = None):
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise RuntimeError("colab-mcp 进程未运行")
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        with self._lock:
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()

    def request(self, method: str, params: dict[str, Any] | None = None, timeout: float = 120.0) -> Any:
        if not self._proc or not self._proc.stdin or self._proc.poll() is not None:
            raise RuntimeError("colab-mcp 进程未运行")
        q: queue.Queue = queue.Queue(maxsize=1)
        with self._lock:
            req_id = self._next_id
            self._next_id += 1
            self._pending[req_id] = q
            payload = {"jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {}}
            self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty as e:
            with self._lock:
                self._pending.pop(req_id, None)
            raise TimeoutError(f"MCP 调用 {method} 超时 ({timeout}s)") from e
        if "error" in msg:
            err = msg["error"]
            detail = err.get("message") if isinstance(err, dict) else str(err)
            raise RuntimeError(f"MCP 错误 ({method}): {detail}")
        return msg.get("result")

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None, timeout: float = 300.0) -> Any:
        res = self.request("tools/call", {"name": name, "arguments": arguments or {}}, timeout=timeout)
        if isinstance(res, dict) and res.get("isError"):
            txt = _extract_mcp_text(res)
            raise RuntimeError(f"Colab 工具 {name} 执行失败: {txt}")
        return res

    def is_alive(self) -> bool:
        return bool(self._proc and self._proc.poll() is None and not self._closed)

    def close(self):
        self._closed = True
        proc = self._proc
        self._proc = None
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def _extract_mcp_text(res: Any) -> str:
    if isinstance(res, str):
        return res
    if isinstance(res, dict):
        content = res.get("content")
        if isinstance(content, list):
            parts = []
            for item in content:
                if isinstance(item, dict) and item.get("text") is not None:
                    parts.append(str(item["text"]))
            if parts:
                return "\n".join(parts)
        return json.dumps(res, ensure_ascii=False)
    return str(res)


def _extract_cell_stdout(res: Any) -> tuple[str, str]:
    """解析 colab-mcp run_code_cell 的返回 JSON，提取 (stdout_text, error_text)。"""
    raw = _extract_mcp_text(res)
    try:
        data = json.loads(raw)
    except Exception:
        return raw, ""
    stdout_parts: list[str] = []
    err_parts: list[str] = []
    for out in data.get("outputs") or []:
        otype = out.get("output_type")
        if otype == "stream":
            txt = out.get("text") or ""
            stdout_parts.append("".join(txt) if isinstance(txt, list) else str(txt))
        elif otype == "error":
            ename = out.get("ename") or "Error"
            evalue = out.get("evalue") or ""
            err_parts.append(f"{ename}: {evalue}")
        elif otype == "execute_result":
            plain = (out.get("data") or {}).get("text/plain")
            if plain:
                stdout_parts.append("".join(plain) if isinstance(plain, list) else str(plain))
    return "".join(stdout_parts), "\n".join(err_parts)


def _parse_marker_json(stdout: str, marker: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        if marker in line:
            idx = line.find(marker) + len(marker)
            try:
                return json.loads(line[idx:].strip())
            except Exception:
                pass
    return None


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
    "zh-cn-liaoning-xiaobeineural": "voice_09.wav",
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


def _build_setup_code(
    model_keys: list[str],
    *,
    use_gdrive_cache: bool = True,
    gdrive_cache_dir: str = "/content/drive/MyDrive/filmkit_models",
    with_indextts: bool = True,
    enable_h3_safe_sage: bool = False,
    enable_teacache: bool = False,
) -> str:
    items = resolve_bundle_items(model_keys)
    items_json = json.dumps(items, ensure_ascii=False)
    need_wan_nodes = any(k in ("infinitetalk", "wan22_i2v") for k in model_keys)
    need_flashvsr_nodes = any(k == "flashvsr" for k in model_keys)
    need_h3_safe_sage = bool(enable_h3_safe_sage) and any(
        k in ("h3", "h3_ref2va", "h3_bf16", "h3_ref2va_bf16") for k in model_keys
    )
    need_teacache = bool(enable_teacache) and any(
        k in ("h3", "h3_ref2va", "h3_bf16", "h3_ref2va_bf16", "wan22_i2v") for k in model_keys
    )
    gdrive_dir_json = json.dumps((gdrive_cache_dir or "/content/drive/MyDrive/filmkit_models").strip())
    patch_helper_json = json.dumps(_WAV2VEC2_PATCH_HELPER)
    indextts_server_b64 = json.dumps(
        __import__("base64").b64encode(_COLAB_INDEXTTS_SERVER_CODE.encode("utf-8")).decode("ascii")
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

        # 权重与官方参考音色优先挂载 Google Drive 持久化目录（免重下）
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
        # 仅当缺失关键权重时从 HuggingFace 高速拉取（Colab 机房带宽 ~300MB/s）
        if not (ckpt_dir / "gpt.pth").is_file() or not (ckpt_dir / "s2mel.pth").is_file():
            subprocess.run([
                tts_py, "-c",
                "from huggingface_hub import snapshot_download; "
                "snapshot_download('IndexTeam/IndexTTS-2', local_dir='/content/index-tts/checkpoints', "
                "ignore_patterns=['qwen0.6bemo4-merge/*'])"
            ], check=True)
        # 预拉取辅助模型 (w2v-bert-2.0 / semantic_codec / campplus / bigvgan)
        if not (ckpt_dir / "hf_cache" / "bigvgan" / "bigvgan_generator.pt").is_file():
            subprocess.run([
                tts_py, "-c",
                "from indextts.utils.model_download import ensure_models_available; "
                "ensure_models_available('/content/index-tts/checkpoints')"
            ], cwd="/content/index-tts", check=True)
        # 下载 13 个官方中文真人参考音色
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
    return f"""import http.server, json, os, re, shutil, socketserver, subprocess, threading, time, urllib.request
from pathlib import Path

CONTROL_TOKEN = {json.dumps(control_token)}
STARTED_AT = time.time()
SHUTDOWN_STATE = {{"requested_at": 0.0, "error": ""}}
ENABLE_DUAL_WORKER = {bool(dual_worker)!r}
HIGHVRAM_OPT = {highvram!r}

# 1. 清理旧进程
subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
subprocess.run("pkill -f '/content/index-tts/api_server.py' || true", shell=True)
subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

# 1.5. 探测显存总量：单路 >=60GB 大显存卡（G4 96GB / A100 80GB / H100 80GB）自动开启 --highvram
# 避免 32B Qwen3-VL 编码器与 BF16 UNet 在显存和系统内存间反复倒腾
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
_use_highvram = bool(HIGHVRAM_OPT) if HIGHVRAM_OPT is not None else ((not ENABLE_DUAL_WORKER) and _pre_vram_gb >= 60.0)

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

# 3. 同进程守护线程起安全控制端点 (127.0.0.1:8199)，支持远程 /health 与 /shutdown (runtime.unassign)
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
        return self.headers.get("Authorization") == f"Bearer {{CONTROL_TOKEN}}"

    def _json(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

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
                "uptime_sec": round(time.time() - STARTED_AT, 1),
                "shutdown_requested_at": SHUTDOWN_STATE["requested_at"],
                "shutdown_error": SHUTDOWN_STATE["error"],
                **gpu,
            }})
        return self._json(404, {{"error": "not found"}})

    def do_POST(self):
        if not self._auth_ok():
            return self._json(401, {{"error": "unauthorized"}})
        if self.path.split("?", 1)[0] == "/shutdown":
            self._json(200, {{"ok": True, "unassigning": True}})
            SHUTDOWN_STATE["requested_at"] = time.time()
            SHUTDOWN_STATE["error"] = ""
            def _do_shutdown():
                time.sleep(0.6)
                subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
                subprocess.run("pkill -f '/content/index-tts/api_server.py' || true", shell=True)
                # 隧道不先关：unassign 成功整台机器就没了，隧道跟着断；失败时隧道还在，
                # 调用方从 /health 的 shutdown_error 看得到，而不是以为停了、实际还在计费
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


class ColabComputeManager:
    """管理按需云算力全生命周期：一键启动、GPU 检测、自动回填 comfy_host、实时监控、一键关闭与闲置自动停表。"""

    def __init__(self, root: Path, studio: Any, scheduler: Any = None, log=None, driver=None):
        self.root = Path(root)
        self.studio = studio
        self.scheduler = scheduler
        self.log = log or (lambda *a, **k: None)
        self._driver = driver  # 测试可注入假驱动
        self._state_file = self.root / ".filmkit_serve" / "compute_state.json"

        self._lock = threading.RLock()
        self._stop_watchdog = threading.Event()
        self._cancel_boot = threading.Event()
        self._check_gpu_now = threading.Event()
        self._watchdog_thread: threading.Thread | None = None
        self._boot_thread: threading.Thread | None = None
        self._mcp: McpStdioClient | None = None

        self._state: dict[str, Any] = {
            "status": "offline",          # offline | connecting | awaiting_gpu | booting | ready | stopping | error
            "stage": "",
            "provider": "colab_mcp",
            "gpu": "",
            "vram_total_gb": 0.0,
            "vram_free_gb": 0.0,
            "gpu_util": 0,
            "ram_gb": 0.0,
            "disk_free_gb": 0.0,
            "comfy_version": "",
            "comfy_url": "",
            "comfy_worker_urls": [],
            "tts_url": "",
            "control_url": "",
            "control_token": "",
            "models": [],
            "started_at": 0.0,
            "ready_at": 0.0,
            "last_active_at": 0.0,
            "last_health_at": 0.0,
            "last_colab_keepalive_at": 0.0,
            "colab_keepalive_count": 0,
            "error": "",
            "cli_session": "",            # 官方 Colab 命令行工具的会话名（provider=colab_cli 时）
        }
        self._logs: list[dict[str, Any]] = []
        self._missed_health = 0
        self._last_colab_keepalive_at = 0.0
        self._keepalive_inflight = threading.Event()
        raw_ka = (os.environ.get("FILMKIT_COLAB_KEEPALIVE_SEC") or "").strip()
        try:
            self._keepalive_interval_sec = max(15.0, float(raw_ka)) if raw_ka else 360.0
        except ValueError:
            self._keepalive_interval_sec = 360.0
        self._account_lock = threading.Lock()
        self._account_cache: tuple[float, dict[str, Any]] | None = None
        self._boot_gpus_override: str = ""

        try:
            from filmkit.serve.colab_keyring import ensure_colab_config_dir
            ensure_colab_config_dir()
        except Exception:
            pass
        self._restore_persisted()

    # ---------- 持久化 & 日志 ----------
    def _append_log(self, message: str, level: str = "info"):
        ts = time.time()
        entry = {"ts": ts, "level": level, "message": message}
        with self._lock:
            self._logs.append(entry)
            if len(self._logs) > 200:
                self._logs = self._logs[-200:]
        self.log(f"  [compute] {message}")

    def _save_persisted(self):
        with self._lock:
            st = self._state
            if st["status"] in ("ready", "booting", "stopping", "connecting", "awaiting_gpu") and (
                st["comfy_url"] or st["control_url"] or st.get("cli_session")
            ):
                data = {
                    "provider": st["provider"],
                    "gpu": st["gpu"],
                    "vram_total_gb": st["vram_total_gb"],
                    "vram_free_gb": st["vram_free_gb"],
                    "comfy_version": st["comfy_version"],
                    "comfy_url": st["comfy_url"],
                    "comfy_worker_urls": st.get("comfy_worker_urls") or ([st["comfy_url"]] if st["comfy_url"] else []),
                    "tts_url": st["tts_url"],
                    "control_url": st["control_url"],
                    "control_token": st["control_token"],
                    "models": st["models"],
                    "started_at": st["started_at"],
                    "ready_at": st["ready_at"],
                    "last_active_at": st["last_active_at"],
                    "cli_session": st.get("cli_session") or "",
                }
                self._state_file.parent.mkdir(parents=True, exist_ok=True)
                self._state_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            else:
                try:
                    if self._state_file.exists():
                        self._state_file.unlink()
                except OSError:
                    pass

    def _restore_persisted(self):
        if not self._state_file.is_file():
            return
        try:
            data = json.loads(self._state_file.read_text(encoding="utf-8"))
        except Exception:
            return
        comfy_url = (data.get("comfy_url") or "").strip()
        control_url = (data.get("control_url") or "").strip()
        cli_session = (data.get("cli_session") or "").strip()
        if cli_session and not comfy_url:
            # 上次启动到一半服务就重启了：机器可能已经分到、在计费，却没人管，直接释放
            self._append_log(f"上次启动中途中断，正在释放遗留的 Colab 会话 {cli_session} 以免空转计费", "warn")
            threading.Thread(target=self._release_orphan_cli_session, args=(cli_session,), daemon=True).start()
            return
        if not comfy_url and not control_url:
            return
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": "已恢复历史云端会话，正在核验连通性",
                "provider": data.get("provider") or "colab_mcp",
                "gpu": data.get("gpu") or "",
                "vram_total_gb": float(data.get("vram_total_gb") or 0.0),
                "vram_free_gb": float(data.get("vram_free_gb") or 0.0),
                "comfy_version": data.get("comfy_version") or "",
                "comfy_url": comfy_url,
                "comfy_worker_urls": list(data.get("comfy_worker_urls") or ([comfy_url] if comfy_url else [])),
                "tts_url": (data.get("tts_url") or "").strip(),
                "control_url": control_url,
                "control_token": data.get("control_token") or "",
                "models": list(data.get("models") or []),
                "started_at": float(data.get("started_at") or time.time()),
                "ready_at": float(data.get("ready_at") or time.time()),
                "last_active_at": float(data.get("last_active_at") or time.time()),
                "cli_session": cli_session,
            })
        self._append_log(f"检测到上次未关闭的云端算力 ({comfy_url})，已接管监控")

    # ---------- 生命周期 ----------
    def start_watchdog(self):
        if self._watchdog_thread and self._watchdog_thread.is_alive():
            return
        self._stop_watchdog.clear()
        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self._watchdog_thread.start()

    def shutdown_local(self):
        """仅停止本地守护线程，不主动误杀正在出片的云端实例（重启后自动恢复接管）。"""
        self._stop_watchdog.set()
        self._cancel_boot.set()
        self._check_gpu_now.set()
        if self._watchdog_thread:
            self._watchdog_thread.join(timeout=2)
        if self._mcp:
            self._mcp.close()
            self._mcp = None

    # ---------- 对外 API ----------
    def get_status(self) -> dict[str, Any]:
        st_cfg = self.studio.get_settings() if self.studio else {}
        auto_min = max(0, int(st_cfg.get("compute_auto_shutdown_min") or 0))
        hourly_cu = float(st_cfg.get("compute_hourly_cu_rate") or 12.0)
        now = time.time()
        with self._lock:
            s = dict(self._state)
            logs = list(self._logs[-80:])

        uptime_sec = max(0.0, now - s["started_at"]) if s["started_at"] > 0 and s["status"] != "offline" else 0.0
        est_cu = round((uptime_sec / 3600.0) * hourly_cu, 2) if uptime_sec > 0 else 0.0
        busy = self._has_active_comfy_tasks()
        idle_sec = 0.0
        auto_shutdown_in_sec: int | None = None
        if s["status"] == "ready":
            base_ts = max(s["last_active_at"], s["ready_at"], s["started_at"])
            if busy:
                idle_sec = 0.0
                if auto_min > 0:
                    auto_shutdown_in_sec = auto_min * 60
            else:
                idle_sec = max(0.0, now - base_ts) if base_ts > 0 else 0.0
                if auto_min > 0:
                    auto_shutdown_in_sec = max(0, int((base_ts + auto_min * 60) - now)) if base_ts > 0 else auto_min * 60

        return {
            "status": s["status"],
            "stage": s["stage"],
            "provider": s["provider"],
            "cli_session": s.get("cli_session") or "",
            "gpu": s["gpu"],
            "vram_total_gb": s["vram_total_gb"],
            "vram_free_gb": s["vram_free_gb"],
            "gpu_util": s["gpu_util"],
            "ram_gb": s["ram_gb"],
            "disk_free_gb": s["disk_free_gb"],
            "comfy_version": s["comfy_version"],
            "comfy_url": s["comfy_url"],
            "comfy_worker_urls": list(s.get("comfy_worker_urls") or ([s["comfy_url"]] if s["comfy_url"] else [])),
            "tts_url": s["tts_url"],
            "has_control_channel": bool(s["control_url"] and s["control_token"]),
            "models": s["models"],
            "started_at": s["started_at"],
            "uptime_sec": int(uptime_sec),
            "est_cu_used": est_cu,
            "hourly_cu_rate": hourly_cu,
            "busy": busy,
            "idle_sec": int(idle_sec),
            "auto_shutdown_min": auto_min,
            "auto_shutdown_in_sec": auto_shutdown_in_sec,
            "last_colab_keepalive_at": float(s.get("last_colab_keepalive_at") or 0.0),
            "colab_keepalive_count": int(s.get("colab_keepalive_count") or 0),
            "error": s["error"],
            "logs": logs,
        }

    def start(self, models: str | None = None, gpus: str | None = None) -> dict[str, Any]:
        with self._lock:
            cur = self._state["status"]
            if cur in ("connecting", "awaiting_gpu", "booting", "ready"):
                return self.get_status()
            if cur == "stopping":
                raise RuntimeError("云算力正在关闭中，请稍候再启动")
            st_cfg = self.studio.get_settings() if self.studio else {}
            provider = (st_cfg.get("compute_provider") or "auto").strip()
            if provider == "manual":
                raise RuntimeError("当前算力模式为「手动固定 ComfyUI」，请先在算力配置中切回自动或 Colab CLI 模式")
            raw_models = (models or st_cfg.get("compute_models") or "h3_bf16,h3_ref2va_bf16,seedvr2_fp16").strip()
            model_keys = [m.strip().lower() for m in raw_models.split(",") if m.strip().lower() in MODEL_BUNDLES]
            if not model_keys:
                model_keys = ["h3_bf16", "h3_ref2va_bf16", "seedvr2_fp16"]

            self._boot_gpus_override = (gpus or "").strip()
            self._cancel_boot.clear()
            self._check_gpu_now.clear()
            self._missed_health = 0
            now = time.time()
            self._state.update({
                "status": "connecting",
                "stage": "正在准备并连接 Colab 云端算力…",
                "provider": provider,
                "gpu": "",
                "vram_total_gb": 0.0,
                "vram_free_gb": 0.0,
                "gpu_util": 0,
                "comfy_url": "",
                "comfy_worker_urls": [],
                "tts_url": "",
                "control_url": "",
                "control_token": "",
                "models": model_keys,
                "started_at": now,
                "ready_at": 0.0,
                "last_active_at": now,
                "error": "",
            })
            self._logs = []

        self.invalidate_account_cache()
        self._append_log(f"开始按需拉起 Colab 云算力 (模型包: {', '.join(model_keys)})")
        self._boot_thread = threading.Thread(target=self._boot_worker, args=(model_keys,), daemon=True)
        self._boot_thread.start()
        return self.get_status()

    def invalidate_account_cache(self) -> None:
        with self._account_lock:
            self._account_cache = None

    def get_account_overview(self, *, force: bool = False, cache_ttl: float = 20.0) -> dict[str, Any]:
        """从官方 Colab CLI 查询真实账号计算单元余额、当前消耗速率与全部云端活跃实例（带短缓存）。"""
        now = time.time()
        if not force:
            with self._account_lock:
                if self._account_cache and (now - self._account_cache[0]) < cache_ttl:
                    return dict(self._account_cache[1])
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=lambda _m: None)
        info = cli.account_overview()
        with self._account_lock:
            self._account_cache = (time.time(), dict(info))
        return info

    def stop_cloud_session(self, name: str = "", endpoint: str = "") -> dict[str, Any]:
        """在工作台直接释放指定云端 Colab 实例（支持清理外部脚本遗留的孤立实例），返回核实后的账户概览。"""
        name = (name or "").strip()
        endpoint = (endpoint or "").strip()
        if not name and not endpoint:
            raise ValueError("必须提供会话名或云端 endpoint ID")
        with self._lock:
            cur_cli_session = self._state.get("cli_session") or ""
            cur_status = self._state.get("status") or "offline"
        if cur_cli_session and name == cur_cli_session and cur_status != "offline":
            st = self.stop(reason="manual")
            self.invalidate_account_cache()
            acc = self.get_account_overview(force=True)
            return {"ok": not bool(st.get("error")), "compute": st, "account": acc}
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
        if not cli.installed or not cli.authorized():
            raise RuntimeError("Colab CLI 未安装或未授权，无法远程释放云端实例")
        self._append_log(f"手动释放云端 Colab 实例（name={name or '-'}, endpoint={endpoint or '-'}）…")
        ok = cli.stop(name, endpoint=endpoint, verify_sec=60, poll_sec=3)
        self.invalidate_account_cache()
        acc = self.get_account_overview(force=True)
        return {"ok": bool(ok), "compute": self.get_status(), "account": acc}

    def trigger_gpu_check(self) -> dict[str, Any]:
        self._check_gpu_now.set()
        return self.get_status()

    def extend_idle(self, minutes: int = 15) -> dict[str, Any]:
        with self._lock:
            if self._state["status"] == "ready":
                st_cfg = self.studio.get_settings() if self.studio else {}
                auto_min = max(1, int(st_cfg.get("compute_auto_shutdown_min") or 15))
                now = time.time()
                base_ts = max(self._state["last_active_at"], self._state["ready_at"], self._state["started_at"], now)
                cur_deadline = max(now, base_ts + auto_min * 60)
                new_deadline = max(now + minutes * 60, cur_deadline + minutes * 60)
                self._state["last_active_at"] = new_deadline - auto_min * 60
                self._save_persisted()
                self._append_log(f"已重置/顺延闲置自动关机计时 (+{minutes} 分钟)")
        return self.get_status()

    def bind_manual(
        self,
        comfy_url: str,
        control_url: str = "",
        control_token: str = "",
        tts_url: str = "",
        comfy_worker_urls: list[str] | None = None,
    ) -> dict[str, Any]:
        url = (comfy_url or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise ValueError("ComfyUI 地址必须以 http:// 或 https:// 开头")
        info = self._probe_comfy_direct(url)
        if not info.get("ok"):
            raise RuntimeError(f"无法连接目标 ComfyUI: {info.get('error', '不可达')}")
        clean_tts = (tts_url or "").strip().rstrip("/")
        workers: list[str] = [url]
        for wu in (comfy_worker_urls or []):
            cu = (wu or "").strip().rstrip("/")
            if cu and cu.startswith(("http://", "https://")) and cu not in workers:
                workers.append(cu)
        now = time.time()
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": f"已接入远端 ComfyUI 算力 ({len(workers)} 路 Worker)" if len(workers) > 1 else "已接入远端 ComfyUI 算力",
                "provider": "manual",
                "gpu": info.get("gpu", ""),
                "vram_total_gb": float(info.get("vram_total_gb", 0.0)),
                "vram_free_gb": float(info.get("vram_free_gb", 0.0)),
                "comfy_version": info.get("comfy_version", ""),
                "comfy_url": url,
                "comfy_worker_urls": workers,
                "tts_url": clean_tts,
                "control_url": (control_url or "").strip().rstrip("/"),
                "control_token": (control_token or "").strip(),
                "started_at": now,
                "ready_at": now,
                "last_active_at": now,
                "last_health_at": now,
                "last_colab_keepalive_at": now,
                "colab_keepalive_count": 0,
                "error": "",
            })
            self._missed_health = 0
            self._last_colab_keepalive_at = now
        self._apply_comfy_host(url, worker_urls=workers)
        if clean_tts:
            self._apply_colab_tts(clean_tts)
        self._save_persisted()
        self._append_log(f"已绑定远端算力: {url} ({info.get('gpu', 'GPU')})")
        return self.get_status()

    def stop(self, reason: str = "manual") -> dict[str, Any]:
        with self._lock:
            prev_status = self._state["status"]
            if prev_status == "offline":
                return self.get_status()
            self._cancel_boot.set()
            self._check_gpu_now.set()
            control_url = self._state["control_url"]
            control_token = self._state["control_token"]
            comfy_url = self._state["comfy_url"]
            old_tts_url = self._state["tts_url"]
            started_at = self._state["started_at"]
            gpu_name = self._state["gpu"]
            cli_session = self._state.get("cli_session") or ""
            self._state["status"] = "stopping"
            self._state["stage"] = "正在停止 ComfyUI / IndexTTS-2 并释放 Colab 运行时…"

        reason_label = "闲置超时自动关机" if reason == "idle_timeout" else "手动一键关闭"
        self._append_log(f"触发关闭云算力 ({reason_label})…")

        stopped_via = []
        release_verified: bool | None = None  # None：这条通道没法核实
        if cli_session and self._driver is None:
            # 官方命令行：colab stop 后在会话列表里核实机器已经没了，这是最可靠的释放方式
            from filmkit.serve.colab_cli import ColabCli

            cli = ColabCli((self.studio.get_settings() if self.studio else {}).get("compute_colab_cli_bin", ""),
                           log=self._append_log)
            try:
                release_verified = cli.stop(cli_session, verify_sec=90)
            except Exception as e:
                release_verified = False
                self._append_log(f"colab stop 出错: {e}", "warn")
            if release_verified:
                stopped_via.append("colab_cli")
                control_url = control_token = ""  # 机器已没了，不用再走控制通道
        if self._driver is not None:
            try:
                self._driver.stop()
                stopped_via.append("driver")
            except Exception as e:
                self._append_log(f"驱动关机异常: {e}", "warn")
        else:
            # 保险 1: 通过云端控制通道远程触发 runtime.unassign()，并核实机器真的释放了
            if control_url and control_token:
                from filmkit.serve.colab_release import release_colab

                try:
                    if release_colab(control_url, control_token, log=self._append_log, attempts=2, verify_sec=45.0):
                        stopped_via.append("control_channel")
                        if release_verified is None or cli_session:
                            release_verified = True
                except Exception as e:
                    self._append_log(f"云端控制通道关闭回退: {e}", "warn")

            # 保险 2: 通过仍在线的本地 colab-mcp 执行释放单元格
            mcp = self._mcp
            if mcp and mcp.is_alive():
                try:
                    added = mcp.call_tool("add_code_cell", {"cellIndex": 0, "language": "python", "code": _build_shutdown_code()}, timeout=15)
                    cid = json.loads(_extract_mcp_text(added)).get("newCellId")
                    if cid:
                        mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=20)
                        stopped_via.append("colab_mcp")
                        self._append_log("已通过 colab-mcp 调用 runtime.unassign() 释放运行时")
                except Exception as e:
                    self._append_log(f"colab-mcp 兜底关闭返回: {e}", "info")
                finally:
                    mcp.close()
                    self._mcp = None

        uptime_ms = int(max(0.0, time.time() - started_at) * 1000) if started_at else 0
        st_cfg = self.studio.get_settings() if self.studio else {}
        hourly_cu = float(st_cfg.get("compute_hourly_cu_rate") or 12.0)
        est_cu = round((uptime_ms / 3600000.0) * hourly_cu, 3)

        if self.studio and prev_status in ("ready", "booting"):
            try:
                self.studio.record_usage(
                    action="compute_session",
                    engine=self._state.get("provider", "colab_mcp"),
                    model=gpu_name or "colab_gpu",
                    target_id=comfy_url[:64],
                    duration_ms=uptime_ms,
                    status="ok",
                    est_cost_usd=round(est_cu * 0.10, 4),
                    detail=f"{reason_label} | 约 {est_cu} CU | 通道: {','.join(stopped_via) or 'local'}",
                )
            except Exception:
                pass

        with self._lock:
            self._state.update({
                "status": "offline",
                "stage": f"已关闭并释放 ({reason_label})",
                "gpu": "",
                "vram_total_gb": 0.0,
                "vram_free_gb": 0.0,
                "gpu_util": 0,
                "comfy_url": "",
                "comfy_worker_urls": [],
                "tts_url": "",
                "control_url": "",
                "control_token": "",
                "started_at": 0.0,
                "ready_at": 0.0,
                "last_active_at": 0.0,
                "last_colab_keepalive_at": 0.0,
                "colab_keepalive_count": 0,
                "error": "" if release_verified is not False else "没能确认 Colab 已释放，可能仍在计费",
                "cli_session": "" if release_verified is not False else cli_session,
            })
            self._last_colab_keepalive_at = 0.0
        self._restore_fallback_tts(old_tts_url)
        self._save_persisted()
        self.invalidate_account_cache()
        if release_verified is False:
            self._append_log(
                f"!!! 没能确认 Colab 会话 {cli_session or ''} 已释放，可能仍在计费：请到 colab.research.google.com 手动断开，"
                "或在 Mac 上运行 colab stop -s " + (cli_session or "filmkit"), "error",
            )
        else:
            self._append_log("云算力已释放并停止计费")
        return self.get_status()

    # ---------- 后台启动工作线程 ----------
    def _boot_worker(self, model_keys: list[str]):
        try:
            if self._driver is not None:
                self._boot_via_custom_driver(model_keys)
                return
            st_cfg = self.studio.get_settings() if self.studio else {}
            provider = (st_cfg.get("compute_provider") or "auto").strip()
            if provider in ("auto", "colab_cli"):
                from filmkit.serve.colab_cli import ColabCli

                cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
                if cli.installed and cli.authorized():
                    self._boot_via_colab_cli(cli, model_keys)
                    return
                if provider == "colab_cli":
                    raise RuntimeError(
                        "Colab 命令行工具未授权：Mac 请双击 ~/.filmkit/colab_login.command 授权，或容器内执行 colab sessions 完成一次 OAuth 授权"
                        if cli.installed else "没有安装 Colab 命令行工具：uv tool install google-colab-cli"
                    )
                self._append_log("Colab 命令行工具不可用（未安装或未授权），改用浏览器 colab-mcp 方式")
            self._boot_via_colab_mcp(model_keys)
        except Exception as e:
            if self._cancel_boot.is_set():
                return
            msg = str(e)
            self._append_log(f"启动失败: {msg}", "error")
            with self._lock:
                self._state["status"] = "error"
                self._state["stage"] = "启动失败"
                self._state["error"] = msg
                orphan = self._state.get("cli_session") or ""
            if orphan:
                # 机器可能已经分到并在计费：启动失败也要释放
                self._release_orphan_cli_session(orphan)
                with self._lock:
                    self._state["cli_session"] = ""
            if self._mcp:
                self._mcp.close()
                self._mcp = None

    def _boot_via_custom_driver(self, model_keys: list[str]):
        """供单元测试或未来扩展 Provider (如 Official Colab API / RunPod) 接入的标准钩子。"""
        info = self._driver.start(model_keys, on_stage=self._set_stage, cancel_event=self._cancel_boot)
        if self._cancel_boot.is_set():
            return
        self._mark_ready(info)

    def _set_stage(self, status: str, stage: str):
        with self._lock:
            if self._state["status"] != "stopping":
                self._state["status"] = status
                self._state["stage"] = stage
        self._append_log(stage)

    def _release_orphan_cli_session(self, name: str) -> None:
        from filmkit.serve.colab_cli import ColabCli

        st_cfg = self.studio.get_settings() if self.studio else {}
        cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=self._append_log)
        try:
            ok = cli.stop(name, verify_sec=90)
        except Exception as e:
            ok = False
            self._append_log(f"释放遗留 Colab 会话出错: {e}", "error")
        if not ok:
            self._append_log(f"!!! 没能确认遗留的 Colab 会话 {name} 已释放，可能仍在计费，请到 Colab 页面手动断开", "error")
        self._save_persisted()

    def _boot_via_colab_cli(self, cli: Any, model_keys: list[str]):
        """官方命令行工具：直接要 GPU 机器、不经浏览器，全程无人值守。"""
        st_cfg = self.studio.get_settings() if self.studio else {}
        name = (st_cfg.get("compute_colab_session") or "filmkit").strip() or "filmkit"
        gpu_order = (self._boot_gpus_override or st_cfg.get("compute_colab_gpus") or "G4,A100,H100").strip()
        high_mem = bool(st_cfg.get("compute_colab_high_mem", True))
        with self._lock:
            self._state["provider"] = "colab_cli"
            self._state["cli_session"] = name
        auto_attach = bool(st_cfg.get("compute_colab_auto_attach", True))
        reused_existing = False
        try:
            if cli.session_exists(name):
                if auto_attach:
                    self._append_log(f"检测到已有 Colab 会话 {name}，直接复用以节省冷启与重下时间")
                    reused_existing = True
                else:
                    self._append_log(f"发现同名 Colab 会话 {name} 还开着，先释放再重新申请", "warn")
                    cli.stop(name, verify_sec=60)
            elif auto_attach and hasattr(cli, "attach_existing_assignment"):
                attached = cli.attach_existing_assignment(name, preferred_gpus=gpu_order)
                if attached:
                    self._append_log(
                        f"自动接管云端活跃 GPU 实例: {attached.get('hardware') or 'GPU'} "
                        f"({attached.get('endpoint')}) -> 会话 {name}"
                    )
                    reused_existing = True
        except Exception:
            pass
        if not reused_existing:
            self._set_stage("connecting", f"正在通过 Colab 命令行申请 GPU（优先顺序 {gpu_order}）…")
            got = cli.new(name, gpu_order, high_mem=high_mem, cancelled=self._cancel_boot.is_set)
        else:
            got = "REUSED"
        self._save_persisted()  # 机器一到手就记下来：服务中途重启也能把它释放掉
        if self._cancel_boot.is_set():
            # 申请过程中用户点了关闭：stop() 当时机器还没到手，这里补一次释放，免得刚分到的机器空转计费
            self._release_orphan_cli_session(name)
            return

        env_out = cli.exec_code(name, _build_env_check_code(), idle_timeout=120, overall_timeout=300)
        env_info = _parse_marker_json(env_out, "FILMKIT_ENV:") or {}
        if not env_info.get("has_gpu"):
            raise RuntimeError(f"申请到的 {got} 运行时里没检测到 GPU：{env_out.strip()[-300:]}")
        with self._lock:
            self._state["gpu"] = env_info.get("gpu", got)
            self._state["vram_total_gb"] = float(env_info.get("vram_total_gb") or 0.0)
            self._state["vram_free_gb"] = float(env_info.get("vram_free_gb") or 0.0)
            self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
            self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
        self._append_log(
            f"检测到云端 GPU: {env_info.get('gpu')} ({env_info.get('vram_total_gb')} GB 显存 / {env_info.get('ram_gb')} GB 内存)"
        )

        use_gdrive = bool(st_cfg.get("compute_gdrive_cache", True))
        gdrive_dir = (st_cfg.get("compute_gdrive_dir") or "/content/drive/MyDrive/filmkit_models").strip()
        if use_gdrive:
            use_gdrive = cli.drivemount(name)
        with_indextts = bool(st_cfg.get("compute_with_indextts", False)) or (
            (st_cfg.get("tts_engine") or "").strip() == "indextts"
        )
        dual_worker = bool(st_cfg.get("compute_dual_worker", True))
        enable_h3_safe_sage = bool(st_cfg.get("compute_h3_safe_sage_attention", True))
        enable_teacache = bool(st_cfg.get("compute_h3_teacache", False))
        self._set_stage("booting", f"正在云端安装 ComfyUI 并拉取模型 ({', '.join(model_keys)})…")
        setup_out = cli.exec_code(
            name,
            _build_setup_code(model_keys, use_gdrive_cache=use_gdrive, gdrive_cache_dir=gdrive_dir,
                              with_indextts=with_indextts, enable_h3_safe_sage=enable_h3_safe_sage,
                              enable_teacache=enable_teacache),
            idle_timeout=0, overall_timeout=2400,
        )
        setup_info = _parse_marker_json(setup_out, "FILMKIT_SETUP:")
        if setup_info is None:
            raise RuntimeError(f"云端安装没有返回完成标记：{setup_out.strip()[-400:]}")
        if self._cancel_boot.is_set():
            return
        self._append_log(
            f"ComfyUI 与 {len(setup_info.get('models') or [])} 个模型就绪（命中缓存 {setup_info.get('cache_hits', 0)}，"
            f"{'Google Drive 缓存' if setup_info.get('gdrive_mounted') else '临时盘'}，耗时 {setup_info.get('elapsed_s', 0)}s）"
        )

        self._set_stage("booting", "正在启动 ComfyUI 服务与 Cloudflare 加密隧道…")
        control_token = secrets.token_urlsafe(24)
        launch_out = cli.exec_code(
            name, _build_launch_code(control_token, with_indextts=with_indextts, dual_worker=dual_worker),
            idle_timeout=240, overall_timeout=600,
        )
        ready_info = _parse_marker_json(launch_out, "FILMKIT_READY:")
        if ready_info is None:
            raise RuntimeError(f"ComfyUI 启动没有返回就绪标记：{launch_out.strip()[-400:]}")
        if self._cancel_boot.is_set():
            return
        ready_info["control_token"] = control_token
        comfy_url = (ready_info.get("comfy_url") or "").strip().rstrip("/")
        if comfy_url:
            self._set_stage("booting", "等待 Cloudflare 隧道生效并校验模型列表…")
            self._wait_tunnel_ready(comfy_url, expect_models=bool(model_keys), timeout=60.0)
        for extra_url in (ready_info.get("comfy_worker_urls") or [])[1:]:
            eu = (extra_url or "").strip().rstrip("/")
            if eu:
                self._wait_tunnel_ready(eu, expect_models=False, timeout=25.0)
        self._mark_ready(ready_info)

    def _boot_via_colab_mcp(self, model_keys: list[str]):
        st_cfg = self.studio.get_settings() if self.studio else {}
        cmd = resolve_colab_mcp_cmd(st_cfg.get("compute_colab_mcp_bin", ""))
        self._append_log(f"拉起本地 MCP 进程: {' '.join(cmd)}")
        if self._mcp:
            self._mcp.close()
        mcp = McpStdioClient(cmd, on_log=self._append_log)
        self._mcp = mcp
        mcp.start(timeout=25.0)
        if self._cancel_boot.is_set():
            return

        self._set_stage("connecting", "正在打开 Chrome 中的 Google Colab 并等待连接…")
        conn_res = mcp.call_tool("open_colab_browser_connection", {}, timeout=75.0)
        conn_txt = _extract_mcp_text(conn_res).strip().lower()
        if "true" not in conn_txt:
            raise RuntimeError("未能在 60 秒内连接到 Chrome 中的 Google Colab，请确认 Chrome 已登录 Google 账号后重试")
        self._append_log("已成功建立 Colab 浏览器会话连接")

        # 探测 GPU：若默认落在 CPU 运行时，进入 awaiting_gpu 轮询等待用户切到 A100/L4
        env_cell_id = self._ensure_cell(mcp, 0, _build_env_check_code())
        env_info = self._run_and_parse(mcp, env_cell_id, "FILMKIT_ENV:", timeout=60.0)
        wait_deadline = time.time() + 600
        while not env_info.get("has_gpu"):
            if self._cancel_boot.is_set():
                return
            if time.time() > wait_deadline:
                raise RuntimeError("等待切换 GPU 超时 (10 分钟)，请在 Colab 切换为 A100 或 L4 后重新启动")
            with self._lock:
                self._state["status"] = "awaiting_gpu"
                self._state["stage"] = "已连上 Colab（当前为 CPU 运行时），请在 Chrome 切换为 A100 / L4 后系统将自动接管部署"
                self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
                self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
            self._check_gpu_now.clear()
            self._check_gpu_now.wait(timeout=3.5)
            if self._cancel_boot.is_set():
                return
            try:
                env_cell_id = self._ensure_cell(mcp, 0, _build_env_check_code())
                env_info = self._run_and_parse(mcp, env_cell_id, "FILMKIT_ENV:", timeout=45.0)
            except Exception:
                # 切运行时瞬间 kernel 重启会抛短暂异常，继续等待即可
                env_info = {"has_gpu": False}

        with self._lock:
            self._state["gpu"] = env_info.get("gpu", "")
            self._state["vram_total_gb"] = float(env_info.get("vram_total_gb") or 0.0)
            self._state["vram_free_gb"] = float(env_info.get("vram_free_gb") or 0.0)
            self._state["ram_gb"] = float(env_info.get("ram_gb") or 0.0)
            self._state["disk_free_gb"] = float(env_info.get("disk_free_gb") or 0.0)
        self._append_log(
            f"检测到云端 GPU: {env_info['gpu']} ({env_info['vram_total_gb']} GB 显存 / {env_info['ram_gb']} GB 内存)"
        )

        # 阶段 1 & 2: 安装 ComfyUI + 可选 IndexTTS-2 + Google Drive 缓存复用 / 并发拉取所选模型 + 自动环境补丁
        use_gdrive = bool(st_cfg.get("compute_gdrive_cache", True))
        gdrive_dir = (st_cfg.get("compute_gdrive_dir") or "/content/drive/MyDrive/filmkit_models").strip()
        with_indextts = bool(st_cfg.get("compute_with_indextts", False)) or (
            (st_cfg.get("tts_engine") or "").strip() == "indextts"
        )
        dual_worker = bool(st_cfg.get("compute_dual_worker", True))
        enable_h3_safe_sage = bool(st_cfg.get("compute_h3_safe_sage_attention", True))
        enable_teacache = bool(st_cfg.get("compute_h3_teacache", False))
        tts_tag = " + IndexTTS-2 配音引擎" if with_indextts else ""
        self._set_stage(
            "booting",
            f"正在云端安装 ComfyUI{tts_tag}并复用 Google Drive 缓存 / 拉取模型 ({', '.join(model_keys)})…"
            if use_gdrive else f"正在云端安装 ComfyUI{tts_tag}并高速拉取模型 ({', '.join(model_keys)})…",
        )
        setup_cid = self._add_cell(
            mcp, 1,
            _build_setup_code(
                model_keys,
                use_gdrive_cache=use_gdrive,
                gdrive_cache_dir=gdrive_dir,
                with_indextts=with_indextts,
                enable_h3_safe_sage=enable_h3_safe_sage,
                enable_teacache=enable_teacache,
            ),
        )
        setup_info = self._run_and_parse(mcp, setup_cid, "FILMKIT_SETUP:", timeout=1200.0)
        if self._cancel_boot.is_set():
            return
        cache_hits = int(setup_info.get("cache_hits") or 0)
        total_models = len(setup_info.get("models") or [])
        patches = setup_info.get("patches_applied") or []
        gd_tag = "Google Drive 缓存已挂载" if setup_info.get("gdrive_mounted") else "本地临时盘模式"
        patch_tag = f"，已应用补丁: {', '.join(patches)}" if patches else ""
        tts_status_tag = (
            "，IndexTTS-2 已就绪"
            if setup_info.get("indextts_ready")
            else (f"，IndexTTS-2 跳过: {setup_info.get('indextts_error')}" if with_indextts and setup_info.get("indextts_error") else "")
        )
        self._append_log(
            f"ComfyUI 与 {total_models} 个模型权重就绪 (命中缓存 {cache_hits}/{total_models}，{gd_tag}{patch_tag}{tts_status_tag}，耗时 {setup_info.get('elapsed_s', 0)}s)"
        )

        # 阶段 3: 拉起 ComfyUI (+ >=75GB 大显存双路 Worker) + IndexTTS-2 + 安全控制通道 + Cloudflare 隧道
        self._set_stage("booting", "正在启动 ComfyUI、IndexTTS-2 服务与 Cloudflare 加密隧道…" if with_indextts else "正在启动 ComfyUI 服务与 Cloudflare 加密隧道…")
        control_token = secrets.token_urlsafe(24)
        launch_cid = self._add_cell(
            mcp, 2,
            _build_launch_code(control_token, with_indextts=with_indextts, dual_worker=dual_worker),
        )
        ready_info = self._run_and_parse(mcp, launch_cid, "FILMKIT_READY:", timeout=180.0)
        if self._cancel_boot.is_set():
            return
        ready_info["control_token"] = control_token
        comfy_url = (ready_info.get("comfy_url") or "").strip().rstrip("/")
        if comfy_url:
            self._set_stage("booting", "等待 Cloudflare 隧道 DNS 生效并校验模型列表…")
            self._wait_tunnel_ready(comfy_url, expect_models=bool(model_keys), timeout=45.0)
        for extra_url in (ready_info.get("comfy_worker_urls") or [])[1:]:
            eu = (extra_url or "").strip().rstrip("/")
            if eu:
                self._wait_tunnel_ready(eu, expect_models=False, timeout=25.0)
        self._mark_ready(ready_info)

    def _wait_tunnel_ready(self, comfy_url: str, *, expect_models: bool = True, timeout: float = 45.0) -> bool:
        """等待 trycloudflare 隧道 DNS 生效且 ComfyUI /object_info/UNETLoader 正常返回模型列表。"""
        deadline = time.time() + max(5.0, float(timeout))
        url_obj = f"{comfy_url.rstrip('/')}/object_info/UNETLoader"
        url_stats = f"{comfy_url.rstrip('/')}/system_stats"
        while time.time() < deadline:
            if self._cancel_boot.is_set():
                return False
            try:
                with urllib.request.urlopen(url_obj, timeout=6) as r:
                    if r.status == 200:
                        data = json.loads(r.read().decode("utf-8"))
                        unets = (
                            (((data.get("UNETLoader") or {}).get("input") or {}).get("required") or {}).get("unet_name")
                            or [[]]
                        )[0]
                        if not expect_models or (isinstance(unets, list) and len(unets) > 0):
                            self._append_log(f"隧道校验通过，已识别 {len(unets) if isinstance(unets, list) else 0} 个扩散权重")
                            return True
            except Exception:
                try:
                    with urllib.request.urlopen(url_stats, timeout=4) as r2:
                        if r2.status == 200 and not expect_models:
                            return True
                except Exception:
                    pass
            time.sleep(2.5)
        self._append_log("隧道预热校验达到等待上限，继续标记就绪（下游请求会自动重试）", "warn")
        return False

    def _mark_ready(self, info: dict[str, Any]):
        comfy_url = (info.get("comfy_url") or "").strip().rstrip("/")
        if not comfy_url:
            raise RuntimeError("启动脚本未返回有效的 ComfyUI 隧道地址")
        raw_workers = info.get("comfy_worker_urls") or [comfy_url]
        worker_urls: list[str] = []
        for u in [comfy_url, *raw_workers]:
            cu = (u or "").strip().rstrip("/")
            if cu and cu not in worker_urls:
                worker_urls.append(cu)
        tts_url = (info.get("tts_url") or "").strip().rstrip("/")
        now = time.time()
        dual_tag = f"（{len(worker_urls)} 路并行 Worker）" if len(worker_urls) > 1 else ""
        with self._lock:
            self._state.update({
                "status": "ready",
                "stage": f"云端 GPU 算力{dual_tag}（含 IndexTTS-2 配音）就绪，可直接出片" if tts_url else f"云端 GPU 算力{dual_tag}就绪，可直接提交出片任务",
                "gpu": info.get("gpu") or self._state["gpu"],
                "vram_total_gb": float(info.get("vram_total_gb") or self._state["vram_total_gb"] or 0.0),
                "vram_free_gb": float(info.get("vram_free_gb") or self._state["vram_free_gb"] or 0.0),
                "comfy_version": info.get("comfy_version") or "",
                "comfy_url": comfy_url,
                "comfy_worker_urls": worker_urls,
                "tts_url": tts_url,
                "control_url": (info.get("control_url") or "").strip().rstrip("/"),
                "control_token": (info.get("control_token") or "").strip(),
                "ready_at": now,
                "last_active_at": now,
                "last_health_at": now,
                "last_colab_keepalive_at": now,
                "colab_keepalive_count": 0,
                "error": "",
            })
            self._missed_health = 0
            self._last_colab_keepalive_at = now
        self._apply_comfy_host(comfy_url, worker_urls=worker_urls)
        if tts_url:
            self._apply_colab_tts(tts_url)
        self._save_persisted()
        self._append_log(f"云算力已就绪并自动回填 comfy_host -> {comfy_url}" + (f" (共 {len(worker_urls)} 路 Worker)" if len(worker_urls) > 1 else ""))

    def _apply_colab_tts(self, tts_url: str):
        if not self.studio or not tts_url:
            return
        try:
            self.studio.update_settings({
                "tts_engine": "indextts",
                "tts_base_url": f"{tts_url.rstrip('/')}/v1",
                "tts_model": "indextts-2",
            })
            self._append_log(f"云端 IndexTTS-2 已自动接入演播台 -> {tts_url}/v1 (CUDA FP16 + 闲置自动释显存)")
        except Exception as e:
            self._append_log(f"写回云端 IndexTTS-2 地址失败: {e}", "warn")

    def _restore_fallback_tts(self, old_tts_url: str = ""):
        if not self.studio:
            return
        try:
            st = self.studio.get_settings()
            cur_base = (st.get("tts_base_url") or "").strip().rstrip("/")
            cur_eng = (st.get("tts_engine") or "").strip()
            old_clean = (old_tts_url or "").strip().rstrip("/")
            is_dead_colab = bool(
                cur_eng == "indextts"
                and cur_base
                and ((old_clean and cur_base.startswith(old_clean)) or ".trycloudflare.com" in cur_base)
            )
            if is_dead_colab:
                fallback = (st.get("tts_fallback_engine") or "edge_tts").strip() or "edge_tts"
                self.studio.update_settings({
                    "tts_engine": fallback,
                    "tts_base_url": "",
                })
                self._append_log(f"云算力已关闭，演播台离线试听已自动回退为 {fallback}")
        except Exception as e:
            self._append_log(f"回退离线 TTS 配置失败: {e}", "warn")

    def _apply_comfy_host(self, comfy_url: str, worker_urls: list[str] | None = None):
        if self.studio:
            try:
                patch: dict[str, Any] = {"comfy_host": comfy_url}
                if worker_urls is not None:
                    patch["comfy_worker_hosts"] = ",".join(u for u in worker_urls if u)
                self.studio.update_settings(patch)
            except Exception as e:
                self._append_log(f"写回 comfy_host 失败: {e}", "warn")
        if self.scheduler:
            try:
                self.scheduler._vram_cache.clear()
                if hasattr(self.scheduler, "rebind_queued_comfy_host"):
                    rebound = self.scheduler.rebind_queued_comfy_host(comfy_url)
                    if rebound:
                        self._append_log(f"已将队列中 {rebound} 个待跑渲染任务自动指向新算力地址")
            except Exception:
                pass

    def _ensure_cell(self, mcp: McpStdioClient, idx: int, code: str) -> str:
        cells_res = mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0)
        try:
            cells = json.loads(_extract_mcp_text(cells_res)).get("cells") or []
        except Exception:
            cells = []
        if idx < len(cells) and cells[idx].get("cell_type") == "code" and cells[idx].get("id"):
            cid = cells[idx]["id"]
            mcp.call_tool("update_cell", {"cellId": cid, "content": code}, timeout=20.0)
            return cid
        return self._add_cell(mcp, idx, code)

    def _add_cell(self, mcp: McpStdioClient, idx: int, code: str) -> str:
        res = mcp.call_tool("add_code_cell", {"cellIndex": idx, "language": "python", "code": code}, timeout=20.0)
        data = json.loads(_extract_mcp_text(res))
        cid = data.get("newCellId")
        if not cid:
            raise RuntimeError("未能获取新创建的 Colab 单元格 ID")
        return cid

    def _run_and_parse(self, mcp: McpStdioClient, cell_id: str, marker: str, timeout: float = 300.0) -> dict[str, Any]:
        res = mcp.call_tool("run_code_cell", {"cellId": cell_id}, timeout=timeout)
        stdout, err = _extract_cell_stdout(res)
        if err:
            raise RuntimeError(f"云端单元格执行异常: {err}")
        parsed = _parse_marker_json(stdout, marker)
        if parsed is None:
            tail = (stdout or "").strip()[-400:]
            raise RuntimeError(f"未收到预期输出标记 {marker}，云端输出: {tail}")
        return parsed

    # ---------- 后台监控 & 闲置自动关机 ----------
    def _has_active_comfy_tasks(self) -> bool:
        if not self.scheduler:
            return False
        if hasattr(self.scheduler, "has_active_comfy_tasks"):
            try:
                return bool(self.scheduler.has_active_comfy_tasks())
            except Exception:
                return False
        return bool(self.scheduler.running_tasks())

    def _probe_health(self) -> dict[str, Any] | None:
        with self._lock:
            ctrl_url = self._state["control_url"]
            ctrl_tok = self._state["control_token"]
            comfy_url = self._state["comfy_url"]
        if self._driver is not None and hasattr(self._driver, "health"):
            return self._driver.health()
        if ctrl_url and ctrl_tok:
            try:
                req = urllib.request.Request(
                    f"{ctrl_url}/health",
                    headers={"Authorization": f"Bearer {ctrl_tok}"},
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=6) as r:
                    if r.status == 200:
                        return json.loads(r.read().decode("utf-8"))
            except Exception:
                pass
        if comfy_url:
            res = self._probe_comfy_direct(comfy_url)
            if res.get("ok"):
                return res
        return None

    def _probe_comfy_direct(self, comfy_url: str) -> dict[str, Any]:
        try:
            with urllib.request.urlopen(f"{comfy_url.rstrip('/')}/system_stats", timeout=6) as r:
                data = json.loads(r.read().decode("utf-8"))
            dev = (data.get("devices") or [{}])[0]
            return {
                "ok": True,
                "comfy_version": (data.get("system") or {}).get("comfyui_version", ""),
                "gpu": dev.get("name", ""),
                "vram_total_gb": round(dev.get("vram_total", 0) / (1024**3), 1),
                "vram_free_gb": round(dev.get("vram_free", 0) / (1024**3), 1),
            }
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def _watchdog_loop(self):
        while not self._stop_watchdog.is_set():
            try:
                self._watchdog_tick()
            except Exception as e:
                self._append_log(f"守卫检测异常: {e}", "warn")
            self._stop_watchdog.wait(15.0)

    def _watchdog_tick(self):
        with self._lock:
            status = self._state["status"]
        if status != "ready":
            return

        now = time.time()
        health = self._probe_health()
        if health:
            self._missed_health = 0
            with self._lock:
                if health.get("gpu"):
                    self._state["gpu"] = health["gpu"]
                if health.get("vram_total_gb"):
                    self._state["vram_total_gb"] = float(health["vram_total_gb"])
                if health.get("vram_free_gb") is not None:
                    self._state["vram_free_gb"] = float(health["vram_free_gb"])
                if health.get("gpu_util") is not None:
                    self._state["gpu_util"] = int(health["gpu_util"])
                self._state["last_health_at"] = now
        else:
            self._missed_health += 1
            if self._missed_health >= 3:
                self._append_log("云端实例连续 3 次心跳不可达，判定已离线并同步状态", "warn")
                with self._lock:
                    old_tts = self._state.get("tts_url", "")
                    self._state.update({
                        "status": "offline",
                        "stage": "云端实例已断开",
                        "comfy_url": "",
                        "comfy_worker_urls": [],
                        "tts_url": "",
                        "control_url": "",
                        "control_token": "",
                        "started_at": 0.0,
                        "ready_at": 0.0,
                        "last_active_at": 0.0,
                        "last_colab_keepalive_at": 0.0,
                        "colab_keepalive_count": 0,
                    })
                    self._last_colab_keepalive_at = 0.0
                self._restore_fallback_tts(old_tts)
                self._save_persisted()
                return

        if self._has_active_comfy_tasks():
            with self._lock:
                if now > self._state["last_active_at"]:
                    self._state["last_active_at"] = now
            self._maybe_colab_keepalive(now)
            return

        st_cfg = self.studio.get_settings() if self.studio else {}
        auto_min = max(0, int(st_cfg.get("compute_auto_shutdown_min") or 0))
        if auto_min <= 0:
            self._maybe_colab_keepalive(now)
            return
        with self._lock:
            base_ts = max(self._state["last_active_at"], self._state["ready_at"], self._state["started_at"])
        if base_ts > 0 and (now - base_ts) >= auto_min * 60:
            self._append_log(f"队列已连续空闲超过 {auto_min} 分钟，触发自动关机释放算力")
            self.stop(reason="idle_timeout")
            return
        self._maybe_colab_keepalive(now)

    def _maybe_colab_keepalive(self, now: float):
        """每隔 _keepalive_interval_sec（默认 6 分钟）通过 Colab CLI 续期 proxy token 并唤醒内核，避免 90 分钟闲置回收。"""
        if self._driver is not None or self._stop_watchdog.is_set() or self._keepalive_inflight.is_set():
            return
        with self._lock:
            if self._state["status"] != "ready":
                return
            if self._state.get("provider") != "colab_cli":
                return
            cli_session = (self._state.get("cli_session") or "").strip()
            if not cli_session:
                return
            if (now - self._last_colab_keepalive_at) < self._keepalive_interval_sec:
                return
            self._last_colab_keepalive_at = now
        self._keepalive_inflight.set()
        threading.Thread(
            target=self._run_colab_keepalive,
            args=(cli_session,),
            daemon=True,
            name=f"compute-ka-{cli_session}",
        ).start()

    def _run_colab_keepalive(self, cli_session: str):
        try:
            from filmkit.serve.colab_cli import ColabCli

            st_cfg = self.studio.get_settings() if self.studio else {}
            cli = ColabCli(st_cfg.get("compute_colab_cli_bin", ""), log=lambda m: self._append_log(m, "warn"))
            ok = cli.keepalive(cli_session, timeout=45.0)
            if ok:
                ts = time.time()
                with self._lock:
                    if self._state["status"] == "ready" and (self._state.get("cli_session") or "").strip() == cli_session:
                        self._state["last_colab_keepalive_at"] = ts
                        self._state["colab_keepalive_count"] = int(self._state.get("colab_keepalive_count") or 0) + 1
                        cnt = self._state["colab_keepalive_count"]
                    else:
                        cnt = 0
                if cnt == 1 or (cnt > 0 and cnt % 5 == 0):
                    self._append_log(f"Colab 内核保活心跳正常（累计第 {cnt} 次，会话 {cli_session}）")
        except Exception as e:
            self._append_log(f"Colab 保活线程异常: {e}", "warn")
        finally:
            self._keepalive_inflight.clear()
