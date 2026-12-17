#!/usr/bin/env python3
"""15 秒竖屏真人微短剧《雨夜里的那把透明伞》Colab MiniMax-H3 BF16 全自动制片脚本。

架构：
1. preflight (0 GPU): 校验原照、居中五官特写、ffmpeg/libass、Gemini 质检网关凭证、本机 FaceFusion、H3 构图测试
2. render_h3 (Colab G4/A100/H100 -> 用完秒释停表):
   - 只下载 1 套权重 `h3_ref2va_bf16`（4 文件：ref2va bf16 + qwen3vl int8 + video/audio vae）
   - 镜 1 (124f ≈ 5.17s): first_frame=原照 + <Picture 1>=原照，从用户原照 0.00s 原地呼吸动起来，过检后提取 4s 纯净声纹锚点
   - 镜 2 (124f ≈ 5.17s): <Picture 1>=原照 + <Picture 2>=五官特写 + <Audio 1>=镜1声纹锚点，低头看手机微光 -> 猛抬头惊喜
   - 镜 3 (124f ≈ 5.17s): <Picture 1>=原照 + <Picture 2>=五官特写 + <Audio 1>=镜1声纹锚点，灿烂破防笑开抬伞迈步奔赴
   - 每镜热卡立即执行 VLM 画面质检 + Gemini Flash ASR 普通话逐字听写质检，不达标热卡定向重抽（最多 2 次）
   - 无论成功或异常，finally 块立即释放 Colab GPU 停表
3. facelock (0 GPU · 本机 Apple M4 FaceFusion 3.x): hyperswap_1b_256 + gpen_bfr_512(blend=60) + xseg_3 逐帧锁脸并无损保原声
4. master (0 GPU): 768x1344 30fps 自然胶片剧情版母带（ASR + 人声波形毫秒字幕对齐 + 连续雨夜底噪粘合 + -15 LUFS + verify）
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import colab_session, graphs
from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, face_lock, vlm_qc
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import compute
from filmkit.serve.colab_release import release_colab
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

FILM_SLUG = "rainy_night_15s"
FILM_TITLE = "雨夜里的那把透明伞"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
FL_DIR = FILM_DIR / "clips_facelock"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
SESSION_FILE = Path(f"/tmp/colab_{FILM_SLUG}_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/2a81adfe-b579-4cf9-a5a1-406a47937476")

ORIG_PHOTO = ASSETS_DIR / "char_lead_orig.jpg"
FACE_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
KUBECONFIG = Path.home() / ".kube" / "config-nas.yaml"

VOICE_LEAD = (
    "warm, clear, natural 26-year-old mainland Chinese urban female voice speaking in crisp standard Mainland Mandarin Chinese "
    "with accurate four tones, gentle conversational cadence, zero foreign accent, and zero slurred dialect"
)

STYLE_RAINY_FILM = (
    "Authentic 35mm contemporary Chinese live-action feature film cinematography (ARRI Alexa Mini, 50mm cinema prime lens), "
    "rainy Chinese city street at night with wet glistening asphalt reflecting warm golden streetlamps and blurred car headlights, "
    "softly blurred red and blue Chinese neon shop signs in the background, real fine raindrops falling and beading on a clear transparent plastic umbrella, "
    "realistic human skin pores and natural night streetlamp shadow falloff, zero beauty filter, zero airbrushing, zero AI plastic gloss, subtle organic handheld breathing"
)

LOOK_LOCK = (
    "the EXACT 26-year-old mainland Han Chinese woman with long straight jet-black hair tucked slightly behind her ears, "
    "small pearl stud earrings, dark expressive eyes, wearing a warm camel belted double-breasted wool trench coat over a cream ribbed knit sweater, "
    "holding a raindrop-covered clear transparent plastic umbrella with a white J-hook handle"
)


def _h3_shot_prompt(
    *,
    has_first_frame: bool,
    has_crop_ref: bool,
    action: str,
    tone: str,
    line: str,
    sound: str,
    has_voice_anchor: bool = False,
) -> str:
    refs: list[str] = []
    if has_first_frame:
        refs.append("For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.")
        refs.append(f"<Picture 1> is the exact real-life facial identity, hair, camel wool trench coat, cream knit sweater, clear transparent umbrella, and rainy night street environment of {LOOK_LOCK}; preserve 100% identity and setting consistency across every frame.")
    else:
        if has_crop_ref:
            refs.append(
                f"<Picture 1> and <Picture 2> show the EXACT same real-life person ({LOOK_LOCK}); "
                "<Picture 1> defines her full outfit, clear raindrop-covered umbrella, and the exact rainy Chinese night street with warm golden streetlamps and blurred red-blue neon signs, "
                "while <Picture 2> defines her exact facial bone structure, eyes, nose, lips, hairline, and pearl stud earrings. "
                "Strictly preserve 100% of her exact real face, clothing, transparent umbrella, and rainy night street environment across every frame with zero identity drift."
            )
        else:
            refs.append(f"<Picture 1> shows the EXACT real-life person and rainy night setting ({LOOK_LOCK}); strictly preserve her exact face, outfit, clear umbrella, and rainy street throughout.")
    if has_voice_anchor:
        refs.append("The warm, clear standard Mainland Mandarin young female voice timbre of <Audio 1> is strictly matched for (S1).")

    header = " ".join(refs)
    return (
        f"{header}\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_RAINY_FILM}. {action} "
        "Keep her face, camel trench coat, cream ribbed knit sweater, clear transparent umbrella, and wet neon night street strictly consistent throughout; "
        "natural restrained human micro-expressions, never morph props or cut away to an empty frame, no text, no subtitles, no watermark. "
        f"Starting promptly around 0.4 seconds and finishing EVERY single Chinese character cleanly before the clip ends, speaking in a {VOICE_LEAD}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure authentic on-location rainy night ambient sound only, zero background music."
    )


SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1,
        "use_first_frame": True,
        "use_crop_ref": False,
        "length": 124,  # 17*7 + 5 = 124 frames (5.17s @ 24fps)
        "seed": 77101,
        "line": "说好今晚不加班，又放我鸽子。",
        "action": (
            "The exact rainy-night street photograph comes naturally to life with subtle organic handheld slow push-in: "
            "fine rain falls steadily, glistening droplets patter on her clear transparent umbrella, and distant blurred headlights drift softly across the wet neon street behind her. "
            "Holding the white umbrella handle in her right hand with her left hand tucked into her camel wool trench coat pocket, "
            "she blinks naturally in the cool night rain, lowers her eyes momentarily with quiet weary disappointment and a soft sigh, "
            "then lifts her gaze forward speaking softly with restrained affection and slight wry complaint."
        ),
        "tone": "softly with quiet tired disappointment and gentle affectionate mock complaint",
        "sound": "Gentle steady night rain pattering softly on a clear plastic umbrella, faint distant wet car tires on rainy Chinese city asphalt.",
    },
    {
        "idx": 2,
        "use_first_frame": False,
        "use_crop_ref": True,
        "length": 124,
        "seed": 77202,
        "line": "等等，路灯下提着热汤的是你？",
        "action": (
            "Intimate live-action medium close-up on the EXACT same rainy Chinese night street under warm golden streetlamp glow and blurred red-blue Chinese neon signs: "
            "standing beneath her raindrop-covered clear transparent umbrella in her camel wool trench coat and cream ribbed knit sweater, "
            "she glances down briefly for half a second at the faint soft glow of her phone screen in her left hand, "
            "then abruptly lifts her head and gazes across the wet street toward the warm golden streetlamp off-camera; "
            "her tired eyes instantly widen and soften with genuine caught-off-guard surprise and tender warmth, the corners of her mouth starting to lift as the handheld camera gently reframes upward with her."
        ),
        "tone": "shifting instantaneously from surprised disbelief into soft, caught-off-guard warmth",
        "sound": "Gentle night rain tapping softly on the clear plastic umbrella, quiet damp city street night ambience.",
    },
    {
        "idx": 3,
        "use_first_frame": False,
        "use_crop_ref": True,
        "length": 124,
        "seed": 77303,
        "line": "笨蛋，快过来，汤要凉了。",
        "action": (
            "Organic handheld backward tracking medium close-up on the EXACT same rain-slick Chinese night street with glowing warm golden streetlamps and blurred neon bokeh swirling gently behind her: "
            "still in her camel belted wool trench coat over cream ribbed knit sweater with pearl stud earrings and long straight black hair, "
            "she breaks into a completely natural, radiant, unguarded smile with bright happy eyes, "
            "raises her raindrop-covered clear transparent umbrella slightly higher, and takes two brisk joyful steps forward across the glistening wet pavement toward camera, playfully calling out in relieved affection."
        ),
        "tone": "bright, warm, playfully teasing with relieved genuine happiness and a light smile in her voice",
        "sound": "Gentle night rain pattering on the clear plastic umbrella, two soft footsteps on wet rainy pavement, muted warm night street ambience.",
    },
]


def load_gemini_credentials() -> tuple[str, str, str]:
    api_base = (os.environ.get("GEMINI_API_BASE") or "").strip()
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()

    if KUBECONFIG.is_file() and (not api_base or not proxy_secret or not api_key):
        try:
            raw = subprocess.check_output(
                ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", "memento", "get", "secret", "memento-studio", "-o", "json"],
                text=True, timeout=15,
            )
            sec = json.loads(raw).get("data") or {}
            def _dec(k: str) -> str:
                v = sec.get(k) or ""
                return base64.b64decode(v).decode("utf-8").strip() if v else ""
            api_base = api_base or _dec("gemini_api_base")
            proxy_secret = proxy_secret or _dec("gemini_proxy_secret")
            api_key = api_key or _dec("gemini_api_key")
        except Exception as exc:
            print(f"[cred] 读取 k3s-nas secret 失败，回退本地: {exc}", flush=True)

    if not api_key:
        sec_file = Path.home() / ".secrets" / "gemini_api_key"
        if sec_file.is_file():
            api_key = sec_file.read_text(encoding="utf-8").strip()
    api_base = (api_base or "https://generativelanguage.googleapis.com").rstrip("/")
    if api_key:
        os.environ["GEMINI_API_BASE"] = api_base
        os.environ["GEMINI_API_KEY"] = api_key
    if proxy_secret:
        os.environ["GEMINI_PROXY_SECRET"] = proxy_secret
    return api_base, proxy_secret, api_key


def preflight() -> None:
    print("=== [PREFLIGHT 0-GPU] Checking all dependencies & graph structure ===", flush=True)
    assert ORIG_PHOTO.is_file() and ORIG_PHOTO.stat().st_size > 10_000, f"missing {ORIG_PHOTO}"
    assert FACE_CROP.is_file() and FACE_CROP.stat().st_size > 5_000, f"missing {FACE_CROP}"
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w0, h0 = vid.probe_resolution(ORIG_PHOTO, ff, fp)
    wc, hc = vid.probe_resolution(FACE_CROP, ff, fp)
    print(f"  [OK] photos: orig={w0}x{h0}, face_crop={wc}x{hc}", flush=True)

    api_base, proxy_secret, api_key = load_gemini_credentials()
    assert api_key, "missing GEMINI_API_KEY for VLM/ASR QC"
    print(f"  [OK] Gemini QC gateway: {api_base} (proxy_secret={bool(proxy_secret)}, key_len={len(api_key)})", flush=True)

    ff_env = face_lock.resolve_facefusion_env()
    assert ff_env is not None, "FaceFusion env missing"
    print(f"  [OK] FaceFusion local env: {ff_env[0]}", flush=True)

    # 验证 H3 ref2va 节点图在有无 first_frame / ref_audio 下都能无报错构建
    dummy_models = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    dummy_cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple", "ref_image_size": "max"}
    for s in SHOTS:
        assert (s["length"] - 5) % 17 == 0, f"shot {s['idx']} length {s['length']} not 17k+5"
        p = _h3_shot_prompt(
            has_first_frame=s["use_first_frame"],
            has_crop_ref=s["use_crop_ref"],
            action=s["action"],
            tone=s["tone"],
            line=s["line"],
            sound=s["sound"],
            has_voice_anchor=(not s["use_first_frame"]),
        )
        g = graphs.h3_reference_graph(
            dummy_cfg, dummy_models, p, s["seed"], s["length"],
            ["orig.jpg"] if not s["use_crop_ref"] else ["orig.jpg", "crop.jpg"],
            f"rn15_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if not s["use_first_frame"] else None),
            first_frame=("orig.jpg" if s["use_first_frame"] else None),
        )
        assert "5" in g and "18" in g, f"invalid graph for shot {s['idx']}"
    print("  [OK] All 3 H3 ref2va graphs validated (124f = 17*7+5 grid)", flush=True)
    print("=== [PREFLIGHT PASSED] Ready to acquire Colab GPU ===", flush=True)


def _upload_named(client: ComfyClient, src: Path, remote_name: str) -> str:
    stage = FILM_DIR / "_upload_stage"
    stage.mkdir(parents=True, exist_ok=True)
    dst = stage / remote_name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        dst.write_bytes(src.read_bytes())
    for attempt in range(3):
        try:
            res = client.upload(dst)
            return res["name"] if isinstance(res, dict) else str(res)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {remote_name}")


def render_3shots_on_comfy(comfy_url: str, *, precision: str = "auto") -> list[dict[str, Any]]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
    api_base, proxy_secret, api_key = load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)

    client: ComfyClient | None = None
    models_ref: dict[str, Any] | None = None
    for attempt in range(45):
        try:
            c = ComfyClient(comfy_url, timeout=180)
            c.system_stats()
            if precision == "bf16":
                wanted_ref, wanted_enc = "ref2va_bf16", "int8"
            elif precision == "int8":
                wanted_ref, wanted_enc = "ref2va_int8", "nvfp4"
            else:
                wanted_ref = "ref2va_bf16" if graphs.resolve_ref2va_model(c, wanted="ref2va_bf16") else "ref2va_int8"
                wanted_enc = "int8" if wanted_ref == "ref2va_bf16" else "nvfp4"
            ref2va_unet = graphs.resolve_ref2va_model(c, wanted=wanted_ref) or graphs.resolve_ref2va_model(c)
            if not ref2va_unet:
                raise RuntimeError("ref2va model not found on ComfyUI")
            models_ref, _ = graphs.resolve_all(
                c, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "encoder": wanted_enc}, with_upscale=False,
            )
            client = c
            print(f"[COMFY READY] {comfy_url} | ref2va={models_ref['diffusion']} | enc={models_ref['encoder']}", flush=True)
            break
        except Exception as exc:
            print(f"[WAIT_TUNNEL {attempt+1}/45] {exc}", flush=True)
            time.sleep(3.0)
    if client is None or models_ref is None:
        raise RuntimeError("ComfyUI tunnel unreachable")

    orig_name = _upload_named(client, ORIG_PHOTO, "rn15_lead_orig.jpg")
    crop_name = _upload_named(client, FACE_CROP, "rn15_lead_crop.jpg")
    use_sage = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
    cfg_h3 = {
        "width": 768,
        "height": 1344,
        "fps": 24,
        "steps": 24,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "ref_image_size": "max",
        "h3_safe_sage_attention": use_sage,
    }
    qc_settings = {
        "gemini_api_key": api_key,
        "asr_api_key": api_key,
        "vlm_qc_enabled": True,
        "vlm_qc_min_score": 7.2,
        "asr_qc_enabled": True,
        "asr_qc_min_ratio": 0.88,
        "asr_qc_model": "gemini-flash-latest",
        "vlm_qc_model": "gemini-flash-latest",
    }

    voice_anchor_wav = ANCHOR_DIR / "lead_voice_anchor.wav"
    voice_anchor_remote: str | None = None
    if voice_anchor_wav.is_file() and voice_anchor_wav.stat().st_size > 16_000:
        voice_anchor_remote = _upload_named(client, voice_anchor_wav, "rn15_lead_anchor.wav")
        print(f"[VOICE ANCHOR] Preloaded existing anchor ({voice_anchor_wav.stat().st_size//1024}KB)", flush=True)

    results: list[dict[str, Any]] = []
    for s in SHOTS:
        idx = s["idx"]
        out_raw = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        meta_file = RAW_DIR / f"shot_{idx:02d}_meta.json"
        if out_raw.is_file() and out_raw.stat().st_size > 200_000 and vid.mp4_valid(out_raw, ff, fp) and meta_file.is_file():
            m = json.loads(meta_file.read_text(encoding="utf-8"))
            if m.get("asr", {}).get("passed") and m.get("vlm", {}).get("passed", True):
                print(f"[s{idx:02d}] CACHED passed clip ({out_raw.stat().st_size/1024/1024:.2f} MB)", flush=True)
                if idx == 1 and not voice_anchor_remote:
                    if vid.extract_voice_anchor(ff, out_raw, voice_anchor_wav, duration=4.0, ffprobe=fp) and voice_anchor_wav.stat().st_size > 16_000:
                        voice_anchor_remote = _upload_named(client, voice_anchor_wav, "rn15_lead_anchor.wav")
                results.append(m)
                continue

        has_anchor = bool(voice_anchor_remote and idx > 1)
        ref_imgs = [orig_name, crop_name] if s["use_crop_ref"] else [orig_name]
        first_f = orig_name if s["use_first_frame"] else None
        base_prompt = _h3_shot_prompt(
            has_first_frame=s["use_first_frame"],
            has_crop_ref=s["use_crop_ref"],
            action=s["action"],
            tone=s["tone"],
            line=s["line"],
            sound=s["sound"],
            has_voice_anchor=has_anchor,
        )

        cur_prompt = base_prompt
        best_score = -1.0
        best_cand: Path | None = None
        best_meta: dict[str, Any] = {}
        max_retries = 2

        for attempt in range(max_retries + 1):
            t0 = time.time()
            cur_seed = int(s["seed"]) + attempt * 7919
            cand = RAW_DIR / f"shot_{idx:02d}_try{attempt}.mp4"
            g = graphs.h3_reference_graph(
                cfg_h3,
                models_ref,
                cur_prompt,
                cur_seed,
                s["length"],
                ref_imgs,
                f"rn15_s{idx:02d}_t{attempt}",
                ref_audio_names=([voice_anchor_remote] if has_anchor and voice_anchor_remote else None),
                first_frame=first_f,
            )
            try:
                pid = client.submit(g)
                print(
                    f"[s{idx:02d}] SUBMITTED H3 ref2va (try={attempt+1}/{max_retries+1}, first_frame={bool(first_f)}, "
                    f"refs={len(ref_imgs)}, voice_anchor={has_anchor}, {s['length']}f, seed={cur_seed}) pid={pid}",
                    flush=True,
                )
                entry = client.wait(pid, timeout=1800)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                if not outs:
                    raise RuntimeError("no video output from ComfyUI")
                client.download(outs[0], cand)
                if not vid.mp4_valid(cand, ff, fp):
                    raise RuntimeError("invalid mp4 downloaded")
            except Exception as exc:
                msg = str(exc)
                if cfg_h3.get("h3_safe_sage_attention") and any(k in msg for k in ("SafeSageAttention", "per_channel_fp8", "KJNodes")):
                    cfg_h3["h3_safe_sage_attention"] = False
                if ("out of memory" in msg.lower() or "OutOfMemory" in msg) and cfg_h3["width"] > 576:
                    cfg_h3["width"], cfg_h3["height"] = 576, 1024
                    print(f"[s{idx:02d}] OOM detected at 768x1344 -> auto fallback to 576x1024", flush=True)
                try:
                    client.free()
                except Exception:
                    pass
                if attempt >= max_retries:
                    raise
                print(f"[s{idx:02d}] Render retry {attempt+1} after error: {exc}", flush=True)
                time.sleep(4.0)
                continue

            gen_s = round(time.time() - t0, 1)
            w, h = vid.probe_resolution(cand, ff, fp)
            dur = round(float(vid.probe_duration(cand, ff, fp) or 0.0), 3)
            print(f"[s{idx:02d}] DONE {w}x{h} {dur}s ({cand.stat().st_size/1024/1024:.2f} MB) in {gen_s}s; auditing VLM+ASR...", flush=True)

            vlm_res = vlm_qc.evaluate_shot_clip(
                cand, first_frame_path=ORIG_PHOTO, prompt_context=s["action"], settings=qc_settings,
            )
            asr_res = audio_sync.evaluate_shot_audio(
                cand, s["line"], settings=qc_settings, ffmpeg=ff,
            )
            v_score = float(vlm_res.get("overall_score") or (10.0 if vlm_res.get("passed") else 0.0))
            a_score = float(asr_res.get("match_ratio") or 0.0) * 10.0
            combo = round(0.5 * v_score + 0.5 * a_score, 2)
            print(
                f"[s{idx:02d}] QC try{attempt}: VLM={v_score:.1f}(pass={vlm_res.get('passed')}, issues={vlm_res.get('issues')}) | "
                f"ASR={asr_res.get('match_ratio')}(pass={asr_res.get('passed')}, complete={asr_res.get('complete')}, "
                f"accent={asr_res.get('accent_issues')}, spoken='{asr_res.get('spoken_text')}')",
                flush=True,
            )

            rec = {
                "shot": idx,
                "engine": "comfy_h3_ref2va:bf16_768p_24s",
                "seed": cur_seed,
                "attempt": attempt,
                "gen_s": gen_s,
                "width": w,
                "height": h,
                "duration": dur,
                "voice_anchor_used": has_anchor,
                "combo_score": combo,
                "vlm": vlm_res,
                "asr": asr_res,
            }
            if combo >= best_score:
                best_score = combo
                best_cand = cand
                best_meta = rec

            if bool(vlm_res.get("passed", True)) and bool(asr_res.get("passed", True)):
                break
            if attempt < max_retries:
                nxt = base_prompt
                if not vlm_res.get("passed") and not vlm_res.get("skipped"):
                    nxt = vlm_qc.build_reroll_prompt(nxt, str(vlm_res.get("fix_hint") or ""))
                if not asr_res.get("passed") and not asr_res.get("skipped"):
                    nxt = audio_sync.build_audio_reroll_prompt(nxt, asr_res)
                cur_prompt = nxt

        assert best_cand is not None and best_cand.is_file()
        shutil.copy2(best_cand, out_raw)
        for attempt in range(max_retries + 1):
            p = RAW_DIR / f"shot_{idx:02d}_try{attempt}.mp4"
            if p != out_raw:
                p.unlink(missing_ok=True)
        meta_file.write_text(json.dumps(best_meta, ensure_ascii=False, indent=2), encoding="utf-8")
        results.append(best_meta)

        if idx == 1 and not voice_anchor_remote:
            ok_va = vid.extract_voice_anchor(ff, out_raw, voice_anchor_wav, duration=4.0, ffprobe=fp)
            if ok_va and voice_anchor_wav.is_file() and voice_anchor_wav.stat().st_size > 16_000:
                voice_anchor_remote = _upload_named(client, voice_anchor_wav, "rn15_lead_anchor.wav")
                print(f"[VOICE ANCHOR] Extracted & uploaded from s01 ({voice_anchor_wav.stat().st_size//1024}KB WAV)", flush=True)

    (FILM_DIR / "gen_qc_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def render_h3_with_colab() -> list[dict[str, Any]]:
    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    if env_comfy:
        return render_3shots_on_comfy(env_comfy)

    cli_session = ""
    cli_endpoint = ""
    control_url = ""
    control_token = ""
    need_release = False
    try:
        sess = colab_session.open_gpu_session(
            log=lambda m: print(m, flush=True),
            gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "L4,A100,G4,H100",
            session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-rainy15s",
        )
        try:
            cli_session = sess.cli_session_name
            env_code = base_mod._build_env_check_code()
            env = None
            for _env_try in range(3):
                try:
                    if sess.mode == "cli" and sess.cli.session_exists(cli_session):
                        need_release = True
                        cli_endpoint = sess.cli.get_session_endpoint(cli_session)
                        cur = sess.run_cell(0, env_code, "FILMKIT_ENV:", 120.0)
                        if cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= 21.0:
                            env = cur
                            print(f"[colab] 直接复用已接管会话 {cli_session}: {cur.get('gpu')} ({cur.get('vram_total_gb')}GB)", flush=True)
                            break
                except Exception as exc:
                    print(f"[colab] 探查已有会话抖动重试 ({_env_try+1}/3): {exc}", flush=True)
                    time.sleep(3.0)
            if env is None:
                env = sess.wait_for_gpu(env_code, min_vram_gb=21.0)
            need_release = True
            cli_endpoint = sess.cli_endpoint
            vram_gb = float(env.get("vram_total_gb") or 0.0)
            precision = "bf16" if vram_gb >= 65.0 else "int8"
            bundle = "h3_ref2va_bf16" if precision == "bf16" else "h3_ref2va"
            print(f"[colab] GPU ready ({env.get('gpu')}, {vram_gb:.1f}GB VRAM) -> auto-selected bundle={bundle} ({precision})", flush=True)
            extra_torch_fix = (
                "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
                if not env.get("cuda_ok") else ""
            )
            setup_code = compute._build_setup_code(
                [bundle],
                use_gdrive_cache=False,
                with_indextts=False,
                enable_h3_safe_sage=False,
            )
            sess.run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1800.0, detach=True)
            control_token = secrets.token_urlsafe(24)
            ready = None
            for launch_try in range(3):
                try:
                    ready = sess.run_cell(
                        2,
                        compute._build_launch_code(control_token, with_indextts=False, dual_worker=False),
                        "FILMKIT_READY:",
                        360.0,
                    )
                    break
                except Exception as exc:
                    print(f"[colab] LAUNCH_RETRY ({launch_try+1}/3): {exc}", flush=True)
                    if launch_try == 2:
                        raise
                    time.sleep(5.0)
            assert ready is not None
            control_url = str(ready.get("control_url") or "")
            ready["control_token"] = control_token
            ready["cli_session"] = cli_session
            ready["cli_endpoint"] = cli_endpoint
            ready["precision"] = precision
            SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
            comfy_url = str(ready["comfy_url"]).rstrip("/")
        finally:
            sess.close()

        with colab_session.keepalive(cli_session, log=lambda m: print(m, flush=True)):
            return render_3shots_on_comfy(comfy_url, precision=precision)
    finally:
        if need_release:
            print("=== [CLEANUP] Releasing Colab GPU session immediately ===", flush=True)
            release_colab(
                control_url,
                control_token,
                cli_session=cli_session,
                cli_endpoint=cli_endpoint,
                log=lambda m: print(m, flush=True),
            )


def facelock_all_shots(*, force: bool = False) -> list[dict[str, Any]]:
    FL_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    results = []
    fl_settings = {
        "face_lock_backend": "local",
        "face_lock_model": "hyperswap_1b_256",
        "face_lock_pixel_boost": "512x512",
        "face_lock_enhancer": "gpen_bfr_512",
        "face_lock_enhancer_blend": 60,
        "face_lock_occluder": "xseg_3",
        "face_lock_mask_blur": 0.35,
        "face_lock_threads": 8,
        "face_lock_video_quality": 92,
    }
    for s in SHOTS:
        idx = s["idx"]
        src = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        dst = FL_DIR / f"shot_{idx:02d}_fl.mp4"
        if not force and dst.is_file() and dst.stat().st_size > 100_000 and vid.mp4_valid(dst, ff, fp):
            print(f"[FL s{idx:02d}] CACHED {dst.name}", flush=True)
            results.append({"shot": idx, "applied": True, "cached": True})
            continue
        t0 = time.time()
        print(f"[FL s{idx:02d}] Local FaceFusion (hyperswap_1b_256 + gpen_bfr_512 blend=60 + xseg_3)...", flush=True)
        out_p, meta = face_lock.lock_video_faces(
            src,
            dst,
            targets=[{"source": ORIG_PHOTO, "label": "女主", "mode": "one"}],
            settings=fl_settings,
            fail_open=False,
            timeout_sec=600.0,
            log=lambda m: print(f"  {m}", flush=True),
        )
        print(f"[FL s{idx:02d}] DONE in {time.time()-t0:.1f}s -> {out_p.name}", flush=True)
        results.append({"shot": idx, **meta})
    (FILM_DIR / "facelock_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def build_qc_sheets(final_mp4: Path, use_facelock: bool = True) -> tuple[Path, Path]:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = FILM_DIR / "_qc_frames"
    tmp.mkdir(parents=True, exist_ok=True)

    rows = []
    ref_scaled = tmp / "ref_240.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(ORIG_PHOTO), "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(ref_scaled)])
    for s in SHOTS:
        idx = s["idx"]
        raw_c = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        fl_c = (FL_DIR / f"shot_{idx:02d}_fl.mp4") if use_facelock else raw_c
        dur = max(1.0, float(vid.probe_duration(fl_c, ff, fp) or 5.0))
        frames = [ref_scaled]
        raw_mid = tmp / f"s{idx:02d}_raw_m.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{dur*0.5:.2f}", "-i", str(raw_c), "-frames:v", "1", "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(raw_mid)])
        frames.append(raw_mid)
        for tag, ts in (("s", 0.25), ("m", dur * 0.5), ("e", max(0.3, dur - 0.3))):
            img = tmp / f"s{idx:02d}_fl_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(fl_c), "-frames:v", "1", "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(img)])
            frames.append(img)
        row = tmp / f"row_{idx:02d}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in frames for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=5", "-q:v", "2", str(row)])
        rows.append(row)
    qc_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_qc.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", "vstack=inputs=3", "-q:v", "2", str(qc_sheet)])
    shutil.copy2(qc_sheet, FILM_DIR / f"{FILM_SLUG}_qc.jpg")

    total_dur = max(3.0, float(vid.probe_duration(final_mp4, ff, fp) or 15.0))
    ts_list = [1.4, 3.0, 6.4, 8.0, 11.4, min(total_dur - 1.1, 13.0)]
    sub_frames = []
    for k, ts in enumerate(ts_list):
        img = tmp / f"final_sub_{k}.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(final_mp4), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "2", str(img)])
        sub_frames.append(img)
    top = tmp / "sub_top.jpg"
    bot = tmp / "sub_bot.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(sub_frames[0]), "-i", str(sub_frames[1]), "-i", str(sub_frames[2]), "-filter_complex", "hstack=inputs=3", "-q:v", "2", str(top)])
    vid.run([ff, "-y", "-v", "error", "-i", str(sub_frames[3]), "-i", str(sub_frames[4]), "-i", str(sub_frames[5]), "-filter_complex", "hstack=inputs=3", "-q:v", "2", str(bot)])
    sub_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_final_sub_check.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(top), "-i", str(bot), "-filter_complex", "vstack=inputs=2", "-q:v", "2", str(sub_sheet)])
    shutil.copy2(sub_sheet, FILM_DIR / f"{FILM_SLUG}_final_sub_check.jpg")
    return qc_sheet, sub_sheet


def master_final(*, use_facelock: bool = True) -> Path:
    api_base, proxy_secret, api_key = load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    w_out, h_out = 768, 1344
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    segments: list[str] = []
    durations: list[float] = []
    sub_entries: list[tuple[float, float, str]] = []
    asr_report: list[dict[str, Any]] = []
    cur_t = 0.0

    # 经逐帧审片核定的电影级精准剪辑入点（消除 s02/s03 片头 0.4s 原照静帧起手重置感，保留完整情绪动作与全部对白）
    clip_starts = {1: 0.0, 2: 0.42, 3: 0.55}

    for s in SHOTS:
        idx = s["idx"]
        fl_p = FL_DIR / f"shot_{idx:02d}_fl.mp4"
        src = fl_p if (use_facelock and fl_p.is_file()) else (RAW_DIR / f"shot_{idx:02d}_raw.mp4")

        cut_start = float(clip_starts.get(idx, 0.0))
        trimmed_src = WORK_DIR / f"cut_{idx:02d}.mp4"
        if cut_start > 0.01:
            vid.run([
                ff, "-y", "-v", "error",
                "-ss", f"{cut_start:.3f}", "-i", str(src),
                "-c:v", "libx264", "-crf", "16", "-preset", "medium", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                "-movflags", "+faststart",
                str(trimmed_src),
            ])
        else:
            trimmed_src = src

        seg_path = WORK_DIR / f"seg_{idx:02d}.mp4"
        vid.normalize_clip(ff, trimmed_src, seg_path, w_out, h_out, 30, crf=16, preset="medium", threads=6)
        dur = float(vid.probe_duration(seg_path, ff, fp) or 4.7)
        segments.append(seg_path.name)
        durations.append(dur)

        asr_res = audio_sync.asr_audit_clip(
            ff, seg_path, s["line"],
            api_key=api_key, api_base=api_base, proxy_secret=proxy_secret,
            model="gemini-flash-latest",
        )
        asr_report.append({"shot": idx, "src": src.name, "dur": round(dur, 3), **asr_res})
        print(
            f"[MASTER ASR s{idx:02d}] dur={dur:.2f}s ratio={asr_res.get('match_ratio')} "
            f"complete={asr_res.get('complete')} accent={asr_res.get('accent_issues')} spoken='{asr_res.get('spoken_text')}'",
            flush=True,
        )
        aligned = audio_sync.align_clauses_to_audio(
            ff, seg_path, dur, expected_line=s["line"], asr_result=asr_res, offset=cur_t,
        )
        if aligned:
            # 电影字幕排版规范：去除行尾多余逗号/句号，若原句是问句且末句漏掉问号则补齐问号
            cleaned_aligned = []
            for k_seg, (sa, sb, stxt) in enumerate(aligned):
                ct = stxt.strip().rstrip("，,。.")
                if k_seg == len(aligned) - 1 and s["line"].endswith("？") and not ct.endswith("？"):
                    ct += "？"
                cleaned_aligned.append((sa, sb, ct))
            sub_entries.extend(cleaned_aligned)
        else:
            st0, en0, _ = audio_sync.detect_speech_window(ff, seg_path, dur)
            sub_entries.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"].rstrip("，,。.")))
        cur_t += dur

    (FILM_DIR / "asr_audit.json").write_text(json.dumps(asr_report, ensure_ascii=False, indent=2), encoding="utf-8")
    (FILM_DIR / "subtitle_timeline.json").write_text(
        json.dumps([{"start": a, "end": b, "text": t} for a, b, t in sub_entries], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    total = sum(durations)
    ass_name = f"{FILM_SLUG}_768p.ass"
    vid.write_ass(
        WORK_DIR / ass_name,
        sub_entries,
        width=w_out,
        height=h_out,
        preset="cinema_sub",
        title_banner="",
        split_sentences=False,
        highlight_keywords=(),
        strip_speaker=True,
    )
    vid.concat_video(ff, WORK_DIR, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, WORK_DIR, segments, durations, "_cat_audio.m4a", fp, room_tone=True)
    out_name = f"{FILM_SLUG}_768p_30fps_final.mp4"
    out_mp4 = vid.finalize(
        ff,
        WORK_DIR,
        "_cat.mp4",
        out_name,
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio,
        native_volume=1.0,
        fade_out=0.7,
        video_fade_out=0.5,
        total=total,
        crf=16,
        preset="medium",
        threads=6,
        loudnorm=True,
        target_lufs=-15.0,
        film_finish="natural",
        output_fps=30,
        strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"[VERIFY] ok={ok} errors={errs} warnings={warns}", flush=True)
    if not ok:
        raise RuntimeError(f"verify_film failed: {errs}")

    final_local = FILM_DIR / out_name
    final_artifact = ARTIFACT_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, final_artifact)
    qc_sheet, sub_sheet = build_qc_sheets(final_local, use_facelock=use_facelock)
    print(f"[MASTER DONE] {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)
    print(f"[QC SHEETS] {qc_sheet} | {sub_sheet}", flush=True)
    return final_local


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "preflight":
        preflight()
    elif mode == "render_h3":
        preflight()
        render_h3_with_colab()
    elif mode == "facelock":
        facelock_all_shots()
    elif mode == "master":
        master_final(use_facelock=True)
    elif mode == "master_raw":
        master_final(use_facelock=False)
    elif mode == "all":
        preflight()
        render_h3_with_colab()
        facelock_all_shots()
        master_final(use_facelock=True)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
