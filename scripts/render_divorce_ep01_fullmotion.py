#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第1集 · 全 8 镜全动态表演 + InfiniteTalk-Multi 多人说话人空间隔离渲染器。"""
from __future__ import annotations

import argparse
import json
import math
import mimetypes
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

from filmkit import graphs, speaker_mask

ASSET_DIR = ROOT / "assets" / "divorce_acquirer_ep01"
OUT_DIR = ASSET_DIR / "clips_fullmotion"
OUT_DIR.mkdir(parents=True, exist_ok=True)

NEG = (
    "static, frozen face, still image, blurred details, low quality, worst quality, "
    "extra fingers, deformed hands, distorted mouth, bad anatomy, subtitles, watermark, "
    "text overlay, plastic skin, overexposed, ugly"
)

SHOT_CONFIGS = [
    {
        "idx": 1,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3101,
        "speaker": "顾承泽",
        "speaker_look": "32-year-old man on the left-center in dark charcoal three-piece suit and navy tie with slicked-back black hair",
        "prompt": (
            "Modern Chinese luxury urban CEO live-action drama. "
            "On the left-center foreground, arrogant businessman Gu Chengze in dark charcoal three-piece suit sneers contemptuously while speaking mockingly, "
            "subtle head tilt and sharp eyebrow movements as he flicks the red divorce folder on the glass counter; "
            "on the right side, glamorous woman Su Qing in deep crimson satin dress stays completely silent with lips closed in a smug quiet smile and gentle breathing; "
            "golden afternoon sunlight gleams across the modern marble lobby, 35mm cinema realism."
        ),
    },
    {
        "idx": 2,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3102,
        "speaker": "林晚",
        "speaker_look": "28-year-old woman alone in frame wearing black blazer over ivory turtleneck with diamond stud earrings",
        "prompt": (
            "Tight 35mm live-action cinematic close-up in a sunlit modern marble CBD lobby. "
            "Poised young woman Lin Wan in jet-black blazer over ivory turtleneck caps her luxury fountain pen calmly and looks straight into camera with icy composure, "
            "subtle amused smirk, natural blinking, micro head movement, and crisp natural Mandarin lip articulation; golden sunlight glints off her diamond earring."
        ),
    },
    {
        "idx": 3,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3103,
        "speaker": "苏晴",
        "speaker_look": "25-year-old woman on the right-center foreground in deep crimson satin dress with pearl necklace",
        "prompt": (
            "Modern Chinese luxury urban CEO live-action drama in a sunlit marble glass lobby. "
            "In the right-center foreground, glamorous woman Su Qing in crimson satin dress scoffs sarcastically with raised mocking eyebrows, waving her manicured hand dismissively as she speaks; "
            "in the left background, businessman Gu Chengze in charcoal suit keeps his mouth strictly closed with an arrogant quiet smirk and arms folded; realistic 35mm live-action film."
        ),
    },
    {
        "idx": 4,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3104,
        "speaker": "林晚",
        "speaker_look": "28-year-old woman alone in frame in black structured blazer over ivory turtleneck walking outside skyscraper",
        "prompt": (
            "Low-angle 35mm luxury live-action tracking medium close-up outside a gleaming modern metropolitan glass skyscraper plaza. "
            "Lin Wan in tailored black blazer over ivory turtleneck strides forward with commanding billionaire aura away from the matte-black luxury Maybach behind her, "
            "speaking decisively and calmly into her wireless earpiece with crisp lip articulation, subtle breeze lifting her dark chestnut wavy hair in golden afternoon rim light."
        ),
    },
    {
        "idx": 5,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3105,
        "speaker": "顾承泽",
        "speaker_look": "32-year-old man standing on the left-center in dark charcoal three-piece suit and navy tie",
        "fallback_speaker_box": [230, 110, 820, 560],
        "fallback_other_boxes": [[390, 565, 890, 960]],
        "prompt": (
            "Modern luxury high-rise penthouse glass corporate boardroom overlooking metropolitan skyline. "
            "Standing on the left-center, boastful CEO Gu Chengze in charcoal three-piece suit gestures triumphantly with confident energy as he addresses the boardroom; "
            "seated on the right, Su Qing in crimson satin dress keeps her lips strictly closed in a proud silent smile, nodding subtly; crisp architectural afternoon light, 35mm cinema realism."
        ),
    },
    {
        "idx": 6,
        "mode": "i2v",
        "fps": 16,
        "seed": 3106,
        "speaker": "",
        "speaker_look": "",
        "prompt": (
            "Dramatic 35mm luxury corporate thriller cinematic motion shot inside a sunlit penthouse glass boardroom. "
            "In the foreground, a poised woman's hand in a tailored black blazer cuff and platinum wristwatch slides and presses a heavy embossed black-and-gold acquisition dossier decisively across the mirror-polished black stone conference table, "
            "crisp white legal pages and red corporate seal fanning smoothly across the glossy reflections while dramatic backlit corridor light pours through the open tall double doors in the background, subtle camera push-in."
        ),
    },
    {
        "idx": 7,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3107,
        "speaker": "顾承泽",
        "speaker_look": "32-year-old man on the left side in dark charcoal three-piece suit looking horrified and pale",
        "prompt": (
            "High-tension 35mm corporate drama close-up inside a sunlit glass penthouse boardroom. "
            "On the left side, CEO Gu Chengze stares in sheer pale-faced horror and trembling disbelief, eyes wide in shock, brow deeply furrowed as he stammers desperately; "
            "on the right side, Su Qing in crimson satin dress sits completely frozen in silent terrified shock with wide frightened eyes and tightly closed lips; ultra-realistic cinema thriller lighting."
        ),
    },
    {
        "idx": 8,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 3108,
        "speaker": "林晚",
        "speaker_look": "28-year-old woman on the left foreground in black blazer over ivory turtleneck seated in black leather chair",
        "prompt": (
            "Iconic 35mm prestige corporate drama finale two-shot inside a sunlit high-rise glass penthouse boardroom overlooking the CBD skyline. "
            "On the left foreground, billionaire chairwoman Lin Wan in tailored black blazer over ivory turtleneck sits effortlessly in the black leather chairman's chair, "
            "speaking with icy regal dominance, subtle devastating smirk, calm sharp gaze, and precise Mandarin lip articulation; "
            "on the right side, ex-husband Gu Chengze stands frozen in humiliated pale-faced shock with his mouth strictly closed, staring silently in disbelief."
        ),
    },
]


def probe_duration(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(r.stdout.strip())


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
        time.sleep(4)
        try:
            with urllib.request.urlopen(f"{base_url.rstrip('/')}/history/{pid}", timeout=30) as r:
                hist = json.loads(r.read().decode("utf-8"))
        except Exception:
            continue
        if pid not in hist:
            continue
        entry = hist[pid]
        status = entry.get("status") or {}
        if status.get("status_str") == "error":
            raise RuntimeError(f"[{label}] ComfyUI error: {json.dumps(status.get('messages', []), ensure_ascii=False)[:1200]}")
        outputs = entry.get("outputs") or {}
        if not outputs and not status.get("completed"):
            continue
        for node_out in outputs.values():
            for key in ("gifs", "videos", "video"):
                items = node_out.get(key) or []
                for it in items:
                    fn = it.get("filename")
                    if fn and fn.endswith(".mp4"):
                        qs = urllib.parse.urlencode({
                            "filename": fn,
                            "subfolder": it.get("subfolder", ""),
                            "type": it.get("type", "output"),
                        })
                        with urllib.request.urlopen(f"{base_url.rstrip('/')}/view?{qs}", timeout=180) as vr:
                            out_path.write_bytes(vr.read())
                        print(f"[{label}] DONE in {time.time()-t0:.1f}s -> {out_path.name} ({out_path.stat().st_size/1e6:.2f}MB)", flush=True)
                        return out_path
    raise TimeoutError(f"[{label}] timed out after {timeout_s}s")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--shots", default="all")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--no-isolate", action="store_true")
    args = ap.parse_args()

    # 自动探测远端显存：A100 (>=32GB) 全显存直出；L4 (22.5GB) 自动开启 block_swap=20 + VAE tiling 防 OOM
    block_swap, load_device, vae_tiling = 0, "main_device", False
    try:
        with urllib.request.urlopen(f"{args.url.rstrip('/')}/system_stats", timeout=20) as sr:
            sdata = json.loads(sr.read().decode("utf-8"))
        devs = sdata.get("devices") or []
        vram_gb = (devs[0].get("vram_total", 0) / (1024**3)) if devs else 40.0
        gpu_name = devs[0].get("name", "unknown") if devs else "unknown"
        if vram_gb < 32.0:
            block_swap, load_device, vae_tiling = 20, "offload_device", True
        print(f"[GPU] {gpu_name} ({vram_gb:.1f}GB) -> block_swap={block_swap}, load_device={load_device}, vae_tiling={vae_tiling}", flush=True)
    except Exception as e:
        print(f"[GPU] stats probe failed ({e}), defaulting to block_swap=20", flush=True)
        block_swap, load_device, vae_tiling = 20, "offload_device", True

    wanted = set(range(1, 9)) if args.shots == "all" else {int(x) for x in args.shots.split(",") if x.strip()}
    for sc in SHOT_CONFIGS:
        idx = sc["idx"]
        if idx not in wanted:
            continue
        dest = OUT_DIR / f"shot_{idx:02d}_raw.mp4"
        if dest.is_file() and dest.stat().st_size > 100_000 and not args.force:
            print(f"[SKIP] {dest.name} exists ({dest.stat().st_size/1e6:.2f}MB)", flush=True)
            continue
        img_path = ASSET_DIR / f"shot_{idx:02d}_first.jpg"
        if not img_path.is_file():
            img_path = ASSET_DIR / f"shot_{idx:02d}_first.png"
        wav_path = ASSET_DIR / f"tts_shot{idx:02d}.wav"
        aud_dur = probe_duration(wav_path)
        img_name = upload_file(args.url, img_path)

        if sc["mode"] == "infinitetalk":
            aud_name = upload_file(args.url, wav_path)
            num_frames = int(math.ceil((aud_dur + 0.4) * sc["fps"]))
            multi_kwargs: dict = {}
            if not args.no_isolate:
                with tempfile.TemporaryDirectory(prefix="divorce_mask_") as tmp_dir:
                    assets = speaker_mask.prepare_multi_speaker_assets(
                        img_path, aud_dur, 480, 832, Path(tmp_dir), f"div_s{idx:02d}",
                        speaker_name=sc.get("speaker", ""),
                        speaker_look=sc.get("speaker_look", ""),
                    )
                    if not assets and sc.get("fallback_speaker_box") and sc.get("fallback_other_boxes"):
                        assets = speaker_mask.prepare_multi_speaker_assets(
                            img_path, aud_dur, 480, 832, Path(tmp_dir), f"div_s{idx:02d}",
                            speaker_name=sc.get("speaker", ""),
                            manual_speaker_box=sc["fallback_speaker_box"],
                            manual_other_boxes=sc["fallback_other_boxes"],
                        )
                    if assets:
                        multi_kwargs = {
                            "silent_audio_name": upload_file(args.url, assets["silence_wav"]),
                            "speaker_mask_name": upload_file(args.url, assets["speaker_mask"]),
                            "others_mask_name": upload_file(args.url, assets["others_mask"]),
                            "bg_mask_name": upload_file(args.url, assets["bg_mask"]),
                        }
                        det = assets["detection"]
                        print(
                            f"[MULTI-ISOLATE] Shot {idx:02d}: {det['person_count']} persons, "
                            f"speaker={sc['speaker']} box={det['speaker_boxes']} others={det['other_boxes']}",
                            flush=True,
                        )
            graph = graphs.infinitetalk_i2v_graph(
                img_name, aud_name, sc["prompt"], num_frames, sc["fps"], sc["seed"], f"divorce_ep01_s{idx:02d}",
                width=480, height=832, block_swap=block_swap, load_device=load_device, enable_vae_tiling=vae_tiling,
                **multi_kwargs,
            )
            mode_lbl = "InfiniteTalk-Multi" if multi_kwargs else "InfiniteTalk-Single"
            submit_and_download(args.url, graph, dest, f"Shot {idx:02d} {mode_lbl} ({aud_dur:.1f}s, {num_frames}f)")
        else:
            # Shot 06: Wan 2.1 I2V (match TTS duration + dramatic hold, ~5.5s = 89f @ 16fps)
            n_frames = max(65, int(math.ceil((aud_dur + 1.4) * sc["fps"])))
            graph = build_wan_i2v_graph(
                img_name, sc["prompt"], n_frames, sc["fps"], sc["seed"], f"divorce_ep01_s{idx:02d}",
                block_swap=block_swap, load_device=load_device, enable_vae_tiling=vae_tiling,
            )
            submit_and_download(args.url, graph, dest, f"Shot {idx:02d} Wan2.1 I2V ({n_frames}f @ 16fps)")


if __name__ == "__main__":
    main()
