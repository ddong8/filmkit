#!/usr/bin/env python3
"""《大唐御膳房里的现代化学博士》第1集 · 全 8 镜 100% 全动态表演 + InfiniteTalk 精准对口型 + SeedVR2 1080p 渲染器。"""
from __future__ import annotations

import argparse
import json
import math
import mimetypes
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, speaker_mask

ASSET_DIR = ROOT / "assets" / "tang_chemistry_chef_ep01"
OUT_DIR = ASSET_DIR / "clips_fullmotion"
OUT_DIR.mkdir(parents=True, exist_ok=True)

NEG = (
    "static, frozen face, still image, blurred details, low quality, worst quality, "
    "extra fingers, deformed hands, distorted mouth, bad anatomy, subtitles, watermark, "
    "text overlay, modern clothes, plastic skin, overexposed, ugly"
)

# Per-shot acting & motion direction (every single shot has expressive facial acting + body/prop motion!)
SHOT_CONFIGS = [
    {
        "idx": 1,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2101,
        "speaker": "魏公公",
        "speaker_look": "elderly gaunt eunuch in dark crimson brocade robe in the foreground holding a silver needle",
        "prompt": (
            "Cinematic Tang Dynasty historical drama live-action film. "
            "In the foreground, cunning elderly eunuch Wei Gonggong in dark crimson brocade robe sneers venomously with sharp eyebrow movements, "
            "speaking accusingly while waving the blackened silver needle toward the camera with his hand; "
            "behind him young chef Shen Yan stays calm and subtly raises his chin as two armored Tang guards grip him with a gleaming steel blade held at his neck; "
            "warm palace lantern light flickers softly as kitchen steam drifts upward, realistic facial micro-expressions and natural lip articulation."
        ),
    },
    {
        "idx": 2,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2102,
        "speaker": "沈砚",
        "speaker_look": "handsome young Tang Dynasty chef in cyan-blue robe in tight close-up",
        "prompt": (
            "Tight cinematic close-up in a Tang Dynasty imperial kitchen. "
            "Handsome young chef Shen Yan speaks calmly and clearly with confident sharp eyes, subtle amused smirk, natural blinking, slight head tilt, "
            "and expressive eyebrow raises while explaining chemistry fearlessly; the cold gleaming steel Tang sword blade rests steadily near his throat reflecting warm lantern firelight, "
            "kitchen steam drifts slowly in the shallow depth-of-field background, realistic skin texture and crisp natural lip-sync."
        ),
    },
    {
        "idx": 3,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2103,
        "speaker": "魏公公",
        "speaker_look": "elderly gaunt eunuch in dark crimson cloud-medallion robe holding a white jade ruyi scepter",
        "prompt": (
            "Cinematic Tang Dynasty palace drama medium close-up. "
            "Elderly gaunt eunuch Wei Gonggong in dark crimson cloud-medallion robe grows furiously indignant, "
            "frowning deeply with intense glaring eyes, shaking his head angrily and jabbing his white jade ruyi scepter forward as he shouts accusations; "
            "shocked imperial chefs react behind him amid swirling warm kitchen steam and flickering lantern glow, vivid facial acting and precise lip movement."
        ),
    },
    {
        "idx": 4,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2104,
        "speaker": "沈砚",
        "speaker_look": "young Tang Dynasty chef in cyan-blue robe beside the wooden table holding a bowl and green plum",
        "prompt": (
            "Cinematic Tang Dynasty historical drama medium shot. "
            "Young chef Shen Yan leans forward beside the imperial wooden table, speaking with decisive commanding energy while squeezing the green plum into the ceramic bowl of wood-ash lye water "
            "directly above the ornate gilded wine goblet, shifting his sharp gaze confidently toward the camera as he makes his bold declaration; "
            "dense kitchen steam rises behind him in warm lantern light, natural fluid hand and facial acting."
        ),
    },
    {
        "idx": 5,
        "mode": "i2v",
        "fps": 16,
        "seed": 2105,
        "speaker": "",
        "speaker_look": "",
        "prompt": (
            "Stunning cinematic macro slow-motion chemistry spectacle inside a Tang Dynasty imperial palace. "
            "A steady stream of clear alkaline liquid pours from the rustic ceramic bowl into the ornate gilded golden wine goblet; "
            "upon impact the clear wine violently erupts with rapid effervescent bubbles, swirling dramatically into deep ominous blood-red crimson liquid "
            "while dense billowing white chemical vapor and steam curl upward into the warm golden lantern light, shimmering crimson reflections dancing across the carved gold rim."
        ),
    },
    {
        "idx": 6,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2106,
        "speaker": "魏公公",
        "speaker_look": "terrified elderly eunuch in dark crimson robe illuminated by red glow in the foreground",
        "prompt": (
            "Dramatic Tang Dynasty palace thriller medium close-up. "
            "Illuminated from below by eerie pulsing crimson glow from the smoking blood-red golden goblet on the table, "
            "elderly eunuch Wei Gonggong trembles in utter terror, eyes wide in shock, mouth quivering and stammering in disbelief as he recoils backward with shaking open hands; "
            "behind him armored Tang palace guards surge forward raising their steel blades toward him amid rising red-tinted steam, intense realistic panic expression."
        ),
    },
    {
        "idx": 7,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2107,
        "speaker": "李世民",
        "speaker_look": "majestic Emperor Li Shimin in bright golden dragon robe and black imperial crown in center",
        "prompt": (
            "Grand cinematic Tang Dynasty historical epic wide shot. "
            "Majestic Emperor Li Shimin in bright golden dragon robe and black imperial crown walks forward slowly and commandingly through the tall open vermilion palace doors, "
            "speaking with calm royal authority and penetrating gaze while swirling kitchen steam and warm torch flames dance around him; "
            "kneeling chefs and armored guards bow lower on both sides, epic imperial gravity and steady slow push-in."
        ),
    },
    {
        "idx": 8,
        "mode": "infinitetalk",
        "fps": 25,
        "seed": 2108,
        "speaker": "李世民",
        "speaker_look": "majestic Emperor Li Shimin in golden dragon robe on the left side of the two-shot",
        "prompt": (
            "High-tension cinematic close-up two-shot in the Tang Dynasty imperial kitchen. "
            "On the left, majestic Emperor Li Shimin in golden dragon robe speaks with commanding authority, subtle nod, intense impressed gaze, and natural lip articulation; "
            "on the right, young chef Shen Yan listens calmly with bright confident eyes, faint composed smile, and respectful cupped-hand salute; "
            "between them the blood-red golden goblet emits delicate curling wisps of white smoke under warm palace lanterns."
        ),
    },
]


def probe_duration(path: Path) -> float:
    if path.suffix.lower() == ".wav":
        import wave
        with wave.open(str(path), "rb") as w:
            return w.getnframes() / float(w.getframerate())
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)],
            capture_output=True, text=True, check=True,
        )
        return float(r.stdout.strip())
    except Exception:
        return 0.0


def upload_file(base_url: str, path: Path) -> str:
    boundary = f"----FilmkitBoundary{uuid.uuid4().hex}"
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


def build_infinitetalk_i2v_graph(
    img_name: str, aud_name: str, prompt: str, num_frames: int, fps: int, seed: int, prefix: str,
    width: int = 480, height: int = 832,
    *, silent_audio_name: str | None = None, speaker_mask_name: str | None = None,
    others_mask_name: str | None = None, bg_mask_name: str | None = None,
) -> dict:
    return graphs.infinitetalk_i2v_graph(
        img_name, aud_name, prompt, num_frames, fps, seed, prefix,
        width=width, height=height,
        silent_audio_name=silent_audio_name,
        speaker_mask_name=speaker_mask_name,
        others_mask_name=others_mask_name,
        bg_mask_name=bg_mask_name,
    )


def build_wan_i2v_graph(
    img_name: str, prompt: str, num_frames: int, fps: int, seed: int, prefix: str,
    width: int = 480, height: int = 832,
) -> dict:
    # Standard Wan 2.1 14B I2V + LightX2V 6-step distilled for Shot 05 (goblet chemical spectacle)
    num_frames = max(49, min(113, ((num_frames - 1 + 3) // 4) * 4 + 1))
    return {
        "1": {"class_type": "LoadImage", "inputs": {"image": img_name}},
        "2": {"class_type": "ImageResizeKJv2", "inputs": {
            "image": ["1", 0], "width": width, "height": height,
            "upscale_method": "lanczos", "keep_proportion": "crop",
            "pad_color": "0, 0, 0", "crop_position": "center", "divisible_by": 16,
        }},
        "3": {"class_type": "WanVideoVAELoader", "inputs": {
            "model_name": "Wan2_1_VAE_bf16.safetensors", "precision": "bf16",
        }},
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
            "blocks_to_swap": 0, "offload_img_emb": False, "offload_txt_emb": False,
            "use_non_blocking": True, "prefetch_blocks": 0, "block_swap_debug": False,
        }},
        "15": {"class_type": "WanVideoModelLoader", "inputs": {
            "model": "Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors",
            "base_precision": "bf16", "quantization": "disabled",
            "load_device": "main_device", "attention_mode": "sdpa",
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
            "vae": ["3", 0], "samples": ["18", 0], "enable_vae_tiling": False,
            "tile_x": 272, "tile_y": 272, "tile_stride_x": 144, "tile_stride_y": 128,
        }},
        "20": {"class_type": "VHS_VideoCombine", "inputs": {
            "images": ["19", 0], "frame_rate": float(fps), "loop_count": 0,
            "filename_prefix": prefix, "format": "video/h264-mp4",
            "pix_fmt": "yuv420p", "crf": 18, "save_metadata": False,
            "pingpong": False, "save_output": True,
        }},
    }


def submit_and_download(base_url: str, graph: dict, dest: Path, label: str, timeout: int = 1200) -> Path:
    t0 = time.time()
    payload = json.dumps({"prompt": graph, "client_id": f"filmkit-{uuid.uuid4().hex[:8]}"}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url.rstrip('/')}/prompt",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"[{label}] /prompt failed ({e.code}): {e.read().decode('utf-8', errors='replace')[:800]}")
    pid = res["prompt_id"]
    print(f"[{time.strftime('%H:%M:%S')}] {label}: submitted prompt_id={pid}", flush=True)

    deadline = time.time() + timeout
    while time.time() < deadline:
        time.sleep(4)
        with urllib.request.urlopen(f"{base_url.rstrip('/')}/history/{pid}", timeout=30) as r:
            hist = json.loads(r.read().decode("utf-8"))
        if pid not in hist:
            continue
        entry = hist[pid]
        status = entry.get("status") or {}
        if status.get("status_str") == "error":
            raise RuntimeError(f"[{label}] ComfyUI execution error: {json.dumps(status.get('messages', []), ensure_ascii=False)[:1200]}")
        outputs = entry.get("outputs") or {}
        for node_out in outputs.values():
            for key in ("gifs", "videos", "images"):
                for item in node_out.get(key) or []:
                    fn = item.get("filename", "")
                    if fn.endswith(".mp4"):
                        qs = urllib.parse.urlencode({
                            "filename": fn,
                            "subfolder": item.get("subfolder", ""),
                            "type": item.get("type", "output"),
                        })
                        with urllib.request.urlopen(f"{base_url.rstrip('/')}/view?{qs}", timeout=180) as vr:
                            dest.write_bytes(vr.read())
                        dur = probe_duration(dest)
                        print(
                            f"[{time.strftime('%H:%M:%S')}] {label}: DONE in {time.time()-t0:.1f}s -> "
                            f"{dest.name} ({dest.stat().st_size/1e6:.2f}MB, {dur:.2f}s)",
                            flush=True,
                        )
                        return dest
        if status.get("completed"):
            raise RuntimeError(f"[{label}] completed without mp4 output: {outputs}")
    raise TimeoutError(f"[{label}] timed out after {timeout}s")


def build_seedvr2_upscale_graph(video_name: str, prefix: str, shorter_size: int = 1080) -> dict:
    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "2": {"class_type": "GetVideoComponents", "inputs": {"video": ["1", 0]}},
        "3": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "seedvr2_7b_fp16.safetensors", "weight_dtype": "default",
        }},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "ema_vae_fp16.safetensors"}},
        "5": {"class_type": "ResizeImageMaskNode", "inputs": {
            "input": ["2", 0], "resize_type": "scale shorter dimension",
            "resize_type.shorter_size": shorter_size, "scale_method": "lanczos",
        }},
        "6": {"class_type": "SeedVR2Preprocess", "inputs": {"resized_images": ["5", 0]}},
        "7": {"class_type": "VAEEncodeTiled", "inputs": {
            "pixels": ["6", 0], "vae": ["4", 0],
            "tile_size": 512, "overlap": 128, "temporal_size": 32, "temporal_overlap": 8,
        }},
        "8": {"class_type": "SeedVR2TemporalChunk", "inputs": {
            "latent": ["7", 0], "temporal_overlap": 2, "chunking_mode": "auto",
        }},
        "9": {"class_type": "SeedVR2Conditioning", "inputs": {
            "model": ["3", 0], "vae_conditioning": ["8", 0],
        }},
        "10": {"class_type": "KSampler", "inputs": {
            "model": ["3", 0], "seed": 42, "steps": 1, "cfg": 1.0,
            "sampler_name": "euler", "scheduler": "simple",
            "positive": ["9", 0], "negative": ["9", 1],
            "latent_image": ["8", 0], "denoise": 1.0,
        }},
        "11": {"class_type": "SeedVR2TemporalMerge", "inputs": {
            "latents": ["10", 0], "temporal_overlap": ["8", 1],
        }},
        "12": {"class_type": "VAEDecodeTiled", "inputs": {
            "samples": ["11", 0], "vae": ["4", 0],
            "tile_size": 512, "overlap": 128, "temporal_size": 32, "temporal_overlap": 8,
        }},
        "13": {"class_type": "SeedVR2PostProcessing", "inputs": {
            "images": ["12", 0], "original_resized_images": ["5", 0],
            "color_correction_method": "lab",
        }},
        "14": {"class_type": "CreateVideo", "inputs": {
            "images": ["13", 0], "fps": ["2", 2], "audio": ["2", 1], "bit_depth": 8,
        }},
        "15": {"class_type": "SaveVideo", "inputs": {
            "video": ["14", 0], "filename_prefix": prefix,
            "format": "mp4", "codec": "h264",
        }},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--shots", default="all", help="comma-separated shot numbers or 'all'")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--upscale", action="store_true", help="also upscale raw clips to 1080p via SeedVR2 7B FP16")
    ap.add_argument("--no-isolate", action="store_true", help="disable multi-speaker spatial mask isolation")
    args = ap.parse_args()

    wanted = set(range(1, 9)) if args.shots == "all" else {int(x) for x in args.shots.split(",") if x.strip()}
    for sc in SHOT_CONFIGS:
        idx = sc["idx"]
        if idx not in wanted:
            continue
        dest = OUT_DIR / f"shot_{idx:02d}_raw.mp4"
        if dest.is_file() and dest.stat().st_size > 100_000 and not args.force:
            print(f"[SKIP] {dest.name} already exists ({dest.stat().st_size/1e6:.2f}MB)", flush=True)
        else:
            img_path = ASSET_DIR / f"shot_{idx:02d}_first.png"
            wav_path = ASSET_DIR / f"tts_shot{idx:02d}.wav"
            aud_dur = probe_duration(wav_path)
            img_name = upload_file(args.url, img_path)
            if sc["mode"] == "infinitetalk":
                aud_name = upload_file(args.url, wav_path)
                num_frames = int(math.ceil((aud_dur + 0.4) * sc["fps"]))
                multi_kwargs: dict = {}
                if not args.no_isolate:
                    with tempfile.TemporaryDirectory(prefix="tang_mask_") as tmp_dir:
                        assets = speaker_mask.prepare_multi_speaker_assets(
                            img_path, aud_dur, 480, 832, Path(tmp_dir), f"shot{idx:02d}",
                            speaker_name=sc.get("speaker", ""),
                            speaker_look=sc.get("speaker_look", ""),
                        )
                        if assets:
                            multi_kwargs = {
                                "silent_audio_name": upload_file(args.url, assets["silence_wav"]),
                                "speaker_mask_name": upload_file(args.url, assets["speaker_mask"]),
                                "others_mask_name": upload_file(args.url, assets["others_mask"]),
                                "bg_mask_name": upload_file(args.url, assets["bg_mask"]),
                            }
                            print(
                                f"[MULTI-ISOLATE] Shot {idx:02d}: {assets['detection']['person_count']} persons, "
                                f"speaker={sc.get('speaker')}",
                                flush=True,
                            )
                graph = build_infinitetalk_i2v_graph(
                    img_name, aud_name, sc["prompt"], num_frames, sc["fps"], sc["seed"], f"tang_ep01_s{idx:02d}",
                    **multi_kwargs,
                )
                mode_lbl = "InfiniteTalk-Multi" if multi_kwargs else "InfiniteTalk-Single"
                submit_and_download(args.url, graph, dest, f"Shot {idx:02d} {mode_lbl} ({aud_dur:.1f}s, {num_frames}f)")
            else:
                graph = build_wan_i2v_graph(
                    img_name, sc["prompt"], 113, sc["fps"], sc["seed"], f"tang_ep01_s{idx:02d}"
                )
                submit_and_download(args.url, graph, dest, f"Shot {idx:02d} Wan2.1 I2V (113f @ 16fps)")

        if args.upscale:
            up_dest = OUT_DIR / f"shot_{idx:02d}_1080p.mp4"
            if up_dest.is_file() and up_dest.stat().st_size > 500_000 and not args.force:
                print(f"[SKIP] {up_dest.name} already exists ({up_dest.stat().st_size/1e6:.2f}MB)", flush=True)
            else:
                vname = upload_file(args.url, dest)
                ugraph = build_seedvr2_upscale_graph(vname, f"tang_ep01_s{idx:02d}_1080p")
                submit_and_download(args.url, ugraph, up_dest, f"Shot {idx:02d} SeedVR2 1080p")


if __name__ == "__main__":
    main()
