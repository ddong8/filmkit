#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第1集 v2 · Colab 一体化 (ComfyUI + IndexTTS-2) 全流程生产脚本。

阶段 1 (--boot-and-tts): 连接 Colab A100 -> 挂载 Google Drive 缓存 -> 一体化拉起 ComfyUI + IndexTTS-2 -> 合成全 8 镜真人演技配音 -> 释放 TTS 显存。
阶段 2 (--render): 使用已拉起的 Colab ComfyUI 渲染全 8 镜 (InfiniteTalk-Multi 多人空间隔离 + Single + Wan 2.1 I2V)，并在完成后自动关机释放 Colab 运行时。
阶段 3 (--all): 一键串联 阶段 1 + 阶段 2 + 自动关机。
"""
from __future__ import annotations

import argparse
import json
import math
import mimetypes
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, speaker_mask, video as vid
from filmkit.serve import compute, engines

ASSET_DIR = ROOT / "assets" / "divorce_acquirer_ep01_v2"
OUT_DIR = ASSET_DIR / "clips_fullmotion"
SESSION_FILE = Path("/tmp/colab_v2_session.json")

NEG = (
    "static, frozen face, still image, blurred details, low quality, worst quality, "
    "extra fingers, deformed hands, distorted mouth, bad anatomy, subtitles, watermark, "
    "text overlay, plastic skin, harsh cheek shadows, aged wrinkled face, greasy hair, ugly"
)

SHOTS = [
    {
        "idx": 1,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4101,
        "speaker": "顾承泽",
        "voice": "Fenrir",
        "emotion": "轻蔑嘲讽，傲慢居高临下，带冷笑",
        "line": "签完字，三千万净身协议生效！林晚，离了我顾氏集团，你连明天的房租都付不起！",
        "speaker_look": "handsome 29-year-old Chinese man on the left-center in dark charcoal luxury suit and dark grey tie with clean black side-parted hair",
        "fallback_speaker_box": [240, 80, 820, 500],
        "fallback_other_boxes": [[320, 620, 820, 990]],
        "prompt": (
            "Top-tier modern Chinese S+ urban television drama in a bright Shanghai marble-and-glass hall. "
            "On the left-center, handsome arrogant CEO Gu Chengze in dark charcoal suit speaks with cool condescending poise, "
            "subtle aristocratic head tilt, natural blinking, and crisp Mandarin lip articulation as his hand rests by the red divorce booklet; "
            "on the right side, gorgeous young woman Su Qing in burgundy sleeveless dress stays completely silent with lips strictly closed in a poised quiet smile; "
            "soft diffused beauty key lighting, luminous porcelain skin, clean cinema realism."
        ),
    },
    {
        "idx": 2,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4102,
        "speaker": "林晚",
        "voice": "Kore",
        "emotion": "冷漠沉稳，淡定从容，略带讽刺",
        "line": "顾总放心，我从不惦记破产公司的股份。倒是你，三点半的百亿并购终审会，别迟到了。",
        "speaker_look": "stunning 26-year-old Chinese woman alone in frame in black luxury blazer over ivory silk turtleneck holding fountain pen",
        "prompt": (
            "Tight modern Chinese S+ urban drama close-up in a bright sunlit Shanghai glass-and-marble hall. "
            "Poised young heiress Lin Wan in minimalist black blazer over ivory silk turtleneck calmly finishes signing and looks straight at camera "
            "with icy aristocratic composure, faint knowing micro-smile, natural blinking, subtle graceful head movement, and crisp Mandarin lip articulation; "
            "soft diffused studio beauty lighting, luminous fair skin."
        ),
    },
    {
        "idx": 3,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4103,
        "speaker": "苏晴",
        "voice": "Despina",
        "emotion": "轻蔑嘲讽，得意娇纵，高傲",
        "line": "笑死人了！华晟资本的百亿注资今天就能到账，承泽马上就是百亿身家，你个家庭主妇懂什么叫并购？",
        "speaker_look": "gorgeous 24-year-old Chinese woman on the right-center foreground in burgundy sleeveless silk dress with long wavy dark chestnut hair",
        "fallback_speaker_box": [260, 450, 980, 990],
        "fallback_other_boxes": [[230, 40, 960, 450]],
        "prompt": (
            "Top-tier modern Chinese S+ urban television drama in a bright Shanghai glass-and-marble hall. "
            "In the right-center foreground, dazzling young socialite Su Qing in burgundy sleeveless dress speaks with pampered haughty sarcasm, "
            "delicate lifted chin, expressive blinking, subtle mocking eyebrow lift, and natural Mandarin lip articulation; "
            "on the left background, handsome Gu Chengze in charcoal suit keeps his lips strictly closed with arms folded in cool aloof silence; "
            "soft diffused beauty lighting, luminous fair skin."
        ),
    },
    {
        "idx": 4,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4104,
        "speaker": "林晚",
        "voice": "Kore",
        "emotion": "冷静果断，霸气威严，沉稳",
        "line": "通知华晟法务部，收购协议重拟。三分钟后，我亲自进顾氏董事会。",
        "speaker_look": "stunning 26-year-old Chinese woman alone in frame walking outside Shanghai skyscrapers beside black Maybach wearing wireless earpiece",
        "prompt": (
            "Heroic modern Chinese S+ urban drama medium close-up outside Shanghai Lujiazui glass skyscrapers under bright daylight. "
            "Lin Wan in tailored black blazer over ivory silk turtleneck strides confidently away from the glossy black Maybach behind her, "
            "speaking decisively and calmly into her wireless earpiece with crisp Mandarin lip articulation, gentle breeze softly lifting her silky black hair, "
            "luminous fair skin, clean luxury cinematography."
        ),
    },
    {
        "idx": 5,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4105,
        "speaker": "顾承泽",
        "voice": "Fenrir",
        "emotion": "得意嚣张，自信强势，兴奋",
        "line": "各位董事，只要华晟资本的神秘大老板一签字，顾氏市值立刻翻十倍！今天起，谁也别想踩我顾承泽！",
        "speaker_look": "handsome 29-year-old Chinese man standing on the left-center in dark charcoal suit gesturing confidently",
        "fallback_speaker_box": [240, 160, 880, 500],
        "fallback_other_boxes": [[410, 580, 860, 910]],
        "prompt": (
            "Top-tier modern Chinese S+ urban drama inside a sunlit high-rise glass penthouse boardroom overlooking Shanghai Lujiazui skyline. "
            "Standing on the left-center, proud CEO Gu Chengze in dark charcoal suit gestures smoothly and speaks with confident aristocratic ambition and clear Mandarin lip articulation; "
            "seated on the right, Su Qing in burgundy sleeveless dress keeps her lips strictly closed in a poised proud silent smile, nodding subtly; "
            "clean bright cool-neutral luxury lighting, luminous fair skin."
        ),
    },
    {
        "idx": 6,
        "mode": "i2v",
        "fps": 16,
        "seed": 4106,
        "speaker": "林晚",
        "voice": "Kore",
        "emotion": "冷漠沉稳，霸气从容",
        "line": "不好意思，字，我不签了。",
        "speaker_look": "",
        "prompt": (
            "Dramatic modern Chinese S+ corporate thriller cinema motion shot inside a bright high-rise glass penthouse boardroom overlooking Shanghai skyline. "
            "In the sharp foreground, a poised fair-skinned woman's slender hand in a tailored black blazer cuff, ivory silk cuff, and minimalist silver dress watch "
            "decisively slides and presses a matte-black leather executive acquisition portfolio across the glossy black stone conference table, "
            "crisp white legal pages with a classic round red corporate seal fanning smoothly across the mirror reflections while bright corridor daylight glows through the open tall double walnut doors behind, subtle cinematic push-in."
        ),
    },
    {
        "idx": 7,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4107,
        "speaker": "顾承泽",
        "voice": "Fenrir",
        "emotion": "震惊恐惧，不敢相信，慌张",
        "line": "这、这不可能！华晟资本的董事长……怎么会是你？！你不是在家当了三年全职太太吗？！",
        "speaker_look": "handsome 29-year-old Chinese man leaning on table on the left side in dark charcoal suit looking shaken and stunned",
        "fallback_speaker_box": [220, 20, 840, 580],
        "fallback_other_boxes": [[400, 590, 760, 950]],
        "prompt": (
            "High-tension modern Chinese S+ urban drama inside a bright sunlit Shanghai penthouse glass boardroom. "
            "On the left side, handsome CEO Gu Chengze leans forward with hands braced on the black conference table, speaking in shaken, tense, restrained disbelief with furrowed brows and realistic Mandarin lip articulation (keeping natural handsome facial structure, no distorted grimace); "
            "on the right side, young Su Qing in burgundy sleeveless dress sits completely frozen in silent stunned alarm with lips strictly closed and alert eyes; "
            "clean soft diffused beauty lighting, prestige Chinese drama realism."
        ),
    },
    {
        "idx": 8,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 4108,
        "speaker": "林晚",
        "voice": "Kore",
        "emotion": "冷漠沉稳，霸气讽刺，毫不留情",
        "line": "三年全职太太，只是我收购顾氏前的尽职调查。现在，顾氏归我了——而你，被开除了。",
        "speaker_look": "stunning 26-year-old Chinese woman seated in left foreground in black blazer over ivory silk turtleneck",
        "fallback_speaker_box": [370, 30, 850, 680],
        "fallback_other_boxes": [[240, 650, 770, 980]],
        "prompt": (
            "Iconic modern Chinese S+ urban drama finale two-shot inside a bright sunlit Shanghai Lujiazui penthouse glass boardroom. "
            "In the left foreground, billionaire chairwoman Lin Wan in tailored black blazer over ivory silk turtleneck sits effortlessly in the black leather chairman's chair, "
            "speaking with icy regal composure, subtle devastating micro-smile, calm sharp gaze, and precise Mandarin lip articulation; "
            "in the right background, ex-husband Gu Chengze stands rigid in silent humiliated disbelief with his mouth strictly closed; "
            "soft diffused beauty lighting, luminous porcelain skin, broadcast-grade cinema realism."
        ),
    },
]


def probe_duration(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    return vid.probe_duration(path, ff, fp)


def upload_file(base_url: str, path: Path) -> str:
    boundary = f"----filmkit-{uuid.uuid4().hex}"
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    data = path.read_bytes()
    body = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="image"; filename="{path.name}"\r\n'
        f"Content-Type: {mime}\r\n\r\n"
    ).encode("utf-8") + data + (
        f"\r\n--{boundary}\r\n"
        f'Content-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n'
        f"--{boundary}--\r\n"
    ).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/upload/image",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        res = json.loads(r.read().decode("utf-8"))
    return res["name"]


def build_wan_i2v_graph(
    img_name: str, prompt: str, num_frames: int, fps: int, seed: int, prefix: str,
    width: int = 480, height: int = 832,
    *, block_swap: int = 0, load_device: str = "main_device", enable_vae_tiling: bool = False,
) -> dict:
    num_frames = max(49, min(113, ((num_frames - 1 + 3) // 4) * 4 + 1))
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "2": {"class_type": "ImageResizeKJv2", "inputs": {
            "image": ["1", 0], "width": width, "height": height,
            "upscale_method": "lanczos", "keep_proportion": "crop",
            "pad_color": "0, 0, 0", "crop_position": "center", "divisible_by": 16,
        }},
        "3": {"class_type": "WanVideoVAELoader", "inputs": {"model_name": "Wan2_1_VAE_bf16.safetensors", "precision": "bf16"}},
        "7": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "clip_vision_h.safetensors"}},
        "8": {"class_type": "WanVideoClipVisionEncode", "inputs": {
            "clip_vision": ["7", 0], "image_1": ["2", 0],
            "strength_1": 1.0, "strength_2": 1.0, "crop": "center",
            "combine_embeds": "average", "force_offload": True,
        }},
        "12": {"class_type": "WanVideoLoraSelect", "inputs": {
            "lora": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
            "strength": 1.0, "low_mem_load": False, "merge_loras": False,
        }},
        "13": {"class_type": "WanVideoBlockSwap", "inputs": {
            "blocks_to_swap": int(block_swap), "offload_img_emb": False, "offload_txt_emb": False,
            "use_non_blocking": True, "prefetch_blocks": 0, "block_swap_debug": False,
        }},
        "15": {"class_type": "WanVideoModelLoader", "inputs": {
            "model": "Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors",
            "base_precision": "bf16", "quantization": "disabled",
            "load_device": load_device, "attention_mode": "sdpa",
            "block_swap_args": ["13", 0], "lora": ["12", 0],
        }},
        "16": {"class_type": "WanVideoTextEncodeCached", "inputs": {
            "model_name": "umt5-xxl-enc-bf16.safetensors", "precision": "bf16",
            "positive_prompt": prompt, "negative_prompt": NEG,
            "quantization": "disabled", "use_disk_cache": False, "device": "gpu",
        }},
        "17": {"class_type": "WanVideoImageToVideoEncode", "inputs": {
            "width": width, "height": height, "num_frames": num_frames,
            "noise_aug_strength": 0.0, "start_latent_strength": 1.0,
            "end_latent_strength": 1.0, "force_offload": False,
            "vae": ["3", 0], "clip_embeds": ["8", 0], "start_image": ["2", 0],
        }},
        "18": {"class_type": "WanVideoSampler", "inputs": {
            "model": ["15", 0], "image_embeds": ["17", 0],
            "steps": 4, "cfg": 1.0, "shift": 5.0, "seed": seed,
            "force_offload": True, "scheduler": "dpm++_sde", "riflex_freq_index": 0,
            "text_embeds": ["16", 0],
        }},
        "19": {"class_type": "WanVideoDecode", "inputs": {
            "vae": ["3", 0], "samples": ["18", 0], "enable_vae_tiling": bool(enable_vae_tiling),
            "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128,
        }},
        "20": {"class_type": "VHS_VideoCombine", "inputs": {
            "images": ["19", 0], "frame_rate": float(fps), "loop_count": 0,
            "filename_prefix": prefix, "format": "video/h264-mp4",
            "pix_fmt": "yuv420p", "crf": 18, "save_metadata": False,
            "pingpong": False, "save_output": True,
        }},
    }


def submit_and_download(base_url: str, graph: dict, out_path: Path, label: str, timeout_s: int = 3600) -> Path:
    t0 = time.time()
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/prompt",
        data=json.dumps({"prompt": graph, "client_id": f"filmkit-{uuid.uuid4().hex[:6]}"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        res = json.loads(r.read().decode("utf-8"))
    pid = res["prompt_id"]
    print(f"[{label}] queued prompt_id={pid}", flush=True)

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        time.sleep(5)
        try:
            with urllib.request.urlopen(f"{base_url.rstrip('/')}/history/{pid}", timeout=30) as hr:
                hist = json.loads(hr.read().decode("utf-8"))
        except Exception:
            continue
        if pid not in hist:
            continue
        entry = hist[pid]
        status = (entry.get("status") or {}).get("status_str", "")
        if status == "error":
            raise RuntimeError(f"[{label}] ComfyUI error: {entry.get('status')}")
        if status == "success" or entry.get("outputs"):
            outs = entry.get("outputs") or {}
            file_info = None
            for _, node_out in outs.items():
                for key in ("gifs", "videos", "images"):
                    items = node_out.get(key) or []
                    for it in items:
                        if str(it.get("filename", "")).endswith((".mp4", ".webm", ".mkv")):
                            file_info = it
                            break
                    if file_info:
                        break
                if file_info:
                    break
            if not file_info:
                raise RuntimeError(f"[{label}] No video file in outputs: {outs}")
            fname = file_info["filename"]
            sub = file_info.get("subfolder", "")
            ftype = file_info.get("type", "output")
            dl_url = f"{base_url.rstrip('/')}/view?filename={fname}&subfolder={sub}&type={ftype}"
            with urllib.request.urlopen(dl_url, timeout=180) as vr:
                out_path.write_bytes(vr.read())
            print(f"[{label}] DONE in {time.time()-t0:.1f}s -> {out_path.name} ({out_path.stat().st_size/1024/1024:.2f} MB)", flush=True)
            return out_path
    raise TimeoutError(f"[{label}] timed out after {timeout_s}s")


def boot_colab_allinone() -> dict:
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(f"[mcp] {m}", flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=60.0)).strip().lower()
        if "true" not in conn:
            raise RuntimeError(f"colab-mcp open_colab_browser_connection failed: {conn}")
        print("[boot] Colab connected!", flush=True)

        # 1. Check GPU (if Colab defaulted to CPU, auto-poll every 4s until user switches to A100/L4)
        def _probe_env() -> dict:
            cells_res = mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0)
            try:
                cells = json.loads(compute._extract_mcp_text(cells_res)).get("cells") or []
            except Exception:
                cells = []
            code = compute._build_env_check_code()
            if cells and cells[0].get("cell_type") == "code" and cells[0].get("id"):
                cid0 = cells[0]["id"]
                mcp.call_tool("update_cell", {"cellId": cid0, "content": code}, timeout=20.0)
            else:
                c0 = mcp.call_tool("add_code_cell", {"cellIndex": 0, "language": "python", "code": code}, timeout=20.0)
                cid0 = json.loads(compute._extract_mcp_text(c0))["newCellId"]
            r0 = mcp.call_tool("run_code_cell", {"cellId": cid0}, timeout=60.0)
            out0, err0 = compute._extract_cell_stdout(r0)
            if err0:
                return {"has_gpu": False, "err": err0}
            return compute._parse_marker_json(out0, "FILMKIT_ENV:") or {"has_gpu": False}

        env_info = _probe_env()
        print(f"[boot] ENV: {env_info}", flush=True)
        deadline = time.time() + 900
        while not env_info.get("has_gpu"):
            if time.time() > deadline:
                raise RuntimeError("Timed out waiting 15min for Colab GPU switch!")
            print("[boot] Waiting for Chrome Colab runtime to switch to A100/L4 GPU...", flush=True)
            time.sleep(4)
            try:
                env_info = _probe_env()
                if env_info.get("has_gpu"):
                    print(f"[boot] GPU DETECTED: {env_info}", flush=True)
            except Exception:
                env_info = {"has_gpu": False}

        # 2. All-in-One Setup (ComfyUI + InfiniteTalk + IndexTTS-2 + Google Drive cache)
        print("[boot] Running All-in-One setup (ComfyUI + InfiniteTalk + IndexTTS-2 + Google Drive cache)...", flush=True)
        setup_code = compute._build_setup_code(["infinitetalk"], use_gdrive_cache=True, with_indextts=True)
        c1 = mcp.call_tool("add_code_cell", {"cellIndex": 1, "language": "python", "code": setup_code}, timeout=20.0)
        cid1 = json.loads(compute._extract_mcp_text(c1))["newCellId"]
        r1 = mcp.call_tool("run_code_cell", {"cellId": cid1}, timeout=1200.0)
        out1, err1 = compute._extract_cell_stdout(r1)
        if err1:
            raise RuntimeError(f"setup error: {err1}")
        setup_info = compute._parse_marker_json(out1, "FILMKIT_SETUP:") or {}
        print(f"[boot] SETUP DONE: {json.dumps(setup_info, ensure_ascii=False)}", flush=True)
        if not setup_info.get("indextts_ready"):
            raise RuntimeError(f"IndexTTS-2 failed on Colab: {setup_info.get('indextts_error')}")

        # 3. Launch ComfyUI + IndexTTS-2 + Control + 3 Tunnels
        print("[boot] Launching ComfyUI + IndexTTS-2 + Cloudflare tunnels...", flush=True)
        token = secrets.token_urlsafe(24)
        launch_code = compute._build_launch_code(token, with_indextts=True)
        c2 = mcp.call_tool("add_code_cell", {"cellIndex": 2, "language": "python", "code": launch_code}, timeout=20.0)
        cid2 = json.loads(compute._extract_mcp_text(c2))["newCellId"]
        r2 = mcp.call_tool("run_code_cell", {"cellId": cid2}, timeout=180.0)
        out2, err2 = compute._extract_cell_stdout(r2)
        if err2:
            raise RuntimeError(f"launch error: {err2}")
        ready = compute._parse_marker_json(out2, "FILMKIT_READY:") or {}
        ready["control_token"] = token
        if not ready.get("comfy_url") or not ready.get("tts_url"):
            raise RuntimeError(f"Missing tunnels in ready_info: {ready}")
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[boot] READY: comfy={ready['comfy_url']} tts={ready['tts_url']} gpu={ready['gpu']} ({ready['vram_total_gb']}GB)", flush=True)
        return ready
    finally:
        mcp.close()


def synthesize_all_tts(tts_url: str, force: bool = False) -> None:
    ff = vid.find_ffmpeg(None)
    tts_root = tts_url.rstrip("/")
    # 等待隧道 DNS 传播就绪
    for attempt in range(20):
        try:
            h = json.loads(urllib.request.urlopen(f"{tts_root}/health", timeout=10).read())
            if h.get("ok"):
                print(f"[tts] Colab IndexTTS-2 health OK: {h}", flush=True)
                break
        except Exception as e:
            if attempt == 19:
                raise RuntimeError(f"Colab IndexTTS-2 tunnel unreachable: {e}") from e
            time.sleep(2)

    for s in SHOTS:
        idx = s["idx"]
        wav_out = ASSET_DIR / f"tts_shot{idx:02d}.wav"
        if wav_out.is_file() and wav_out.stat().st_size > 16000 and not force:
            print(f"[tts] shot {idx:02d} already exists ({probe_duration(wav_out):.2f}s), skipping", flush=True)
            continue
        t0 = time.time()
        payload = {
            "model": "indextts-2",
            "voice": s["voice"],
            "emotion": s["emotion"],
            "input": s["line"],
            "response_format": "wav",
            "emo_alpha": 0.72,
            "num_beams": 1,
        }
        req = urllib.request.Request(
            f"{tts_root}/v1/audio/speech",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "filmkit/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=180) as resp:
            raw_wav = resp.read()
            elapsed_hdr = resp.headers.get("X-TTS-Elapsed-Sec", "?")
        tmp_raw = ASSET_DIR / f"tts_shot{idx:02d}.raw.wav"
        tmp_raw.write_bytes(raw_wav)
        # 统一规范为 24kHz 单声道 16-bit PCM WAV，并去除首尾多余静音（保留 0.08s 自然呼吸）
        subprocess.run([
            ff, "-y", "-v", "error", "-i", str(tmp_raw),
            "-ac", "1", "-ar", "24000", "-sample_fmt", "s16",
            str(wav_out),
        ], check=True)
        tmp_raw.unlink(missing_ok=True)
        dur = probe_duration(wav_out)
        print(f"[tts] shot {idx:02d} ({s['speaker']}/{s['voice']}): dur={dur:.2f}s, gen={time.time()-t0:.1f}s (server={elapsed_hdr}s)", flush=True)

    # 全部配音完成，立刻卸载 IndexTTS-2 显存让 ComfyUI 独享 A100！
    ok = engines.release_remote_tts_vram({"tts_engine": "indextts", "tts_base_url": f"{tts_root}/v1"})
    print(f"[tts] Released Colab IndexTTS-2 GPU VRAM -> ok={ok}", flush=True)


def render_all_shots(comfy_url: str, width: int = 480, height: int = 832, shots_filter: list[int] | None = None) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # 探测显存决定是否启用 block_swap
    stats = json.loads(urllib.request.urlopen(f"{comfy_url.rstrip('/')}/system_stats", timeout=30).read())
    dev = (stats.get("devices") or [{}])[0]
    vram_gb = dev.get("vram_total", 0) / (1024**3)
    block_swap = 0 if vram_gb >= 32 else 20
    load_dev = "main_device" if vram_gb >= 32 else "offload_device"
    vae_tiling = vram_gb < 32
    print(f"[render] ComfyUI GPU: {dev.get('name')} ({vram_gb:.1f}GB) -> block_swap={block_swap}, load={load_dev}", flush=True)

    for s in SHOTS:
        idx = s["idx"]
        if shots_filter and idx not in shots_filter:
            continue
        out_mp4 = OUT_DIR / f"clip_{idx:02d}.mp4"
        if out_mp4.is_file() and out_mp4.stat().st_size > 200_000:
            print(f"[render] shot {idx:02d} already rendered ({out_mp4.stat().st_size/1024/1024:.2f} MB), skipping", flush=True)
            continue

        img_path = ASSET_DIR / f"shot_{idx:02d}_first.jpg"
        aud_path = ASSET_DIR / f"tts_shot{idx:02d}.wav"
        aud_dur = probe_duration(aud_path)
        img_name = upload_file(comfy_url, img_path)

        if s["mode"] == "i2v":
            n_frames = max(65, int(math.ceil((aud_dur + 1.4) * s["fps"])))
            graph = build_wan_i2v_graph(
                img_name, s["prompt"], n_frames, s["fps"], s["seed"], f"divorce_v2_s{idx:02d}",
                width=width, height=height, block_swap=block_swap, load_device=load_dev, enable_vae_tiling=vae_tiling,
            )
            submit_and_download(comfy_url, graph, out_mp4, f"Shot {idx:02d} Wan2.1 I2V ({n_frames}f @ 16fps)")
        else:
            aud_name = upload_file(comfy_url, aud_path)
            num_frames = int(math.ceil((aud_dur + 0.4) * s["fps"]))
            multi_kwargs: dict = {}
            with tempfile.TemporaryDirectory(prefix=f"v2_mask_s{idx:02d}_") as tmp_dir:
                assets = speaker_mask.prepare_multi_speaker_assets(
                    img_path, aud_dur, width, height, Path(tmp_dir), f"div2_s{idx:02d}",
                    speaker_name=s.get("speaker", ""),
                    speaker_look=s.get("speaker_look", ""),
                )
                if not assets and s.get("fallback_speaker_box") and s.get("fallback_other_boxes"):
                    assets = speaker_mask.prepare_multi_speaker_assets(
                        img_path, aud_dur, width, height, Path(tmp_dir), f"div2_s{idx:02d}",
                        speaker_name=s.get("speaker", ""),
                        manual_speaker_box=s["fallback_speaker_box"],
                        manual_other_boxes=s["fallback_other_boxes"],
                    )
                if assets:
                    multi_kwargs = {
                        "silent_audio_name": upload_file(comfy_url, assets["silence_wav"]),
                        "speaker_mask_name": upload_file(comfy_url, assets["speaker_mask"]),
                        "others_mask_name": upload_file(comfy_url, assets["others_mask"]),
                        "bg_mask_name": upload_file(comfy_url, assets["bg_mask"]),
                    }
                    det = assets["detection"]
                    print(
                        f"[MULTI-ISOLATE] Shot {idx:02d}: {det['person_count']} persons, "
                        f"speaker={s['speaker']} box={det['speaker_boxes']} others={det['other_boxes']}",
                        flush=True,
                    )
            graph = graphs.infinitetalk_i2v_graph(
                img_name, aud_name, s["prompt"], num_frames, s["fps"], s["seed"], f"divorce_v2_s{idx:02d}",
                width=width, height=height, block_swap=block_swap, load_device=load_dev, enable_vae_tiling=vae_tiling,
                **multi_kwargs,
            )
            mode_lbl = "InfiniteTalk-Multi" if multi_kwargs else "InfiniteTalk-Single"
            submit_and_download(comfy_url, graph, out_mp4, f"Shot {idx:02d} {mode_lbl} ({aud_dur:.1f}s, {num_frames}f)")


def shutdown_colab(session: dict) -> None:
    ctrl_url = (session.get("control_url") or "").rstrip("/")
    ctrl_tok = session.get("control_token") or ""
    if ctrl_url and ctrl_tok:
        try:
            req = urllib.request.Request(
                f"{ctrl_url}/shutdown",
                data=b"{}",
                headers={"Authorization": f"Bearer {ctrl_tok}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                print(f"[shutdown] Control channel shutdown -> HTTP {r.status} {r.read().decode()}", flush=True)
        except Exception as e:
            print(f"[shutdown] Control channel note: {e}", flush=True)
    # 二重保险：通过 colab-mcp 确认 runtime.unassign()
    try:
        cmd = compute.resolve_colab_mcp_cmd("")
        mcp = compute.McpStdioClient(cmd)
        mcp.start(timeout=20.0)
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=20.0)).lower()
        if "true" in conn:
            c = mcp.call_tool("add_code_cell", {"cellIndex": 0, "language": "python", "code": compute._build_shutdown_code()}, timeout=15.0)
            cid = json.loads(compute._extract_mcp_text(c)).get("newCellId")
            if cid:
                mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=20.0)
                print("[shutdown] colab-mcp runtime.unassign() executed!", flush=True)
        mcp.close()
    except Exception as e:
        print(f"[shutdown] colab-mcp backup note: {e}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["boot_tts", "render", "all", "shutdown"], default="all")
    ap.add_argument("--shots", default="", help="Comma-separated shot indices, e.g. 1,2,3")
    ap.add_argument("--force-tts", action="store_true")
    ap.add_argument("--no-shutdown", action="store_true")
    args = ap.parse_args()

    shots_filter = [int(x) for x in args.shots.split(",") if x.strip()] if args.shots else None

    if args.mode == "shutdown":
        sess = json.loads(SESSION_FILE.read_text()) if SESSION_FILE.is_file() else {}
        shutdown_colab(sess)
        return

    if args.mode in ("boot_tts", "all"):
        sess = boot_colab_allinone()
        synthesize_all_tts(sess["tts_url"], force=args.force_tts)
        if args.mode == "boot_tts":
            return

    if args.mode in ("render", "all"):
        sess = json.loads(SESSION_FILE.read_text())
        try:
            render_all_shots(sess["comfy_url"], shots_filter=shots_filter)
        finally:
            if not args.no_shutdown:
                shutdown_colab(sess)


if __name__ == "__main__":
    main()
