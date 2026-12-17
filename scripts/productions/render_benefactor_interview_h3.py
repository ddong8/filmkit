#!/usr/bin/env python3
"""35 秒都市温情反转爆款微电影《保洁简历里的恩人》(benefactor_interview) —— Colab MiniMax-H3 ref2va + 双层人脸锁定全自动制片脚本。

架构与防油光/高留存设计：
1. preflight (0 GPU): 校验用户真实照片参考资产（无桌牌干净半身照 + 居中五官特写）、ffmpeg/libass、Gemini 质检凭证、本机 FaceFusion 与全部 6 镜 H3 ref2va 节点图（141f = 17*8+5）。
2. render_h3 (Colab G4/A100/H100/L4 自适应 -> 用完秒释停表):
   - 显存 >=65GB 自动走 h3_ref2va_bf16 (768x1344)；40GB/22.5GB 自动走 h3_ref2va INT8 + NVFP4（L4 自动 576x1024 防 OOM）
   - 全 6 镜锁定 <Picture 1>=干净半身原照 + <Picture 2>=居中五官特写（ref_image_size="max"），镜 1 过检后提取 4s 纯净声纹锚点 <Audio 1>，镜 2~6 全程声纹死锁
   - 全程正向干爽哑光电影光学提示词（dry matte natural skin, soft diffused architectural daylight, gentle filmic highlight roll-off），杜绝 H3 油光与塑料感
   - 每镜热卡立即执行 VLM 视觉质检 + Gemini Flash ASR 普通话逐字听写质检，不达标当场定向重抽（最多 2 次）
   - 无论成功或异常，finally 块仅释放本次会话实例（绝不碰账号下其他实例）
3. facelock (0 GPU · 本机 Apple Silicon FaceFusion 3.x): hyperswap_1b_256 + gpen_bfr_512(blend=35，低油光新默认!) + xseg_3 逐帧生物特征死锁，无损保原声
4. master (0 GPU): 768x1344 @ 30fps 自然哑光剧情版（ASR + 波形毫秒字幕对齐 + 连续片场底噪 + 升级版高光滚落 natural 收口 + -15 LUFS + verify + 质检表 + MinIO 直链 + 同步线上演播台）
"""
from __future__ import annotations

import base64
import hashlib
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

from filmkit import colab_session, graphs, sfx as sfx_mod
from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, face_lock, vlm_qc
from filmkit.pipeline.verify import verify as verify_film
from filmkit.serve import compute
from filmkit.serve.colab_release import release_colab
from filmkit.studio_sync import push_film_to_studio
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

FILM_SLUG = "benefactor_interview"
FILM_TITLE = "保洁简历里的恩人"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
FL_DIR = FILM_DIR / "clips_facelock"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
SESSION_FILE = Path(f"/tmp/colab_{FILM_SLUG}_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")

SRC_ASSET_DIR = ROOT / "films" / "summit_table80" / "assets"
CLEAN_PORTRAIT = ASSETS_DIR / "char_lead_clean_portrait.jpg"
FACE_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
KUBECONFIG = Path.home() / ".kube" / "config-nas.yaml"

VOICE_LEAD = (
    "warm, poised, clear 28-year-old mainland Chinese female company CEO voice speaking crisp standard Mainland Mandarin Chinese "
    "with accurate four tones, intimate heartfelt conversational cadence, delicate emotional restraint, zero foreign accent, zero broadcast announcer stiffness"
)

STYLE_MATTE_CINEMA = (
    "High-budget luxury commercial beauty portrait drama cinematography (Sony FX9, 85mm f/1.4 prime lens, ultra-creamy shallow depth of field), "
    "bright soft flattering off-camera front beauty softbox key light illuminating her face clearly and evenly at high luminous exposure against a richly defocused deeper-toned interior background (NO bright white windows behind her, NO backlighting, NO dim shadows on her face), "
    "clear translucent fair East Asian porcelain skin with refined smooth healthy rosy-white luminosity and bright sparkling catchlights in her expressive almond eyes, "
    "soft healthy sheer rosy-coral lip luster, glossy chestnut hair sheen, clean radiant commercial color palette, delicate organic breathing"
)

LOOK_LOCK = (
    "the EXACT youthful, radiant 28-year-old mainland Han Chinese woman from <Picture 1> and <Picture 2>, "
    "with sleek glossy shoulder-length chestnut-brown straight bob hair with a subtle light highlight strand near her right jaw, "
    "bright clear almond eyes with refined subtle eyeliner and bright natural catchlights, delicate straight nose, smooth refined oval jawline, "
    "soft rosy-coral glossy natural lips, small gold hoop earrings, fine gold link necklace, "
    "wearing a sharp tailored deep-navy V-neck blazer over a clean ivory camisole (without any conference lanyard)"
)


def prepare_assets() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    for fn in ("char_lead_clean_portrait.jpg", "char_lead_face_crop.jpg"):
        dst = ASSETS_DIR / fn
        if not dst.is_file():
            src = SRC_ASSET_DIR / fn
            assert src.is_file(), f"missing source reference asset: {src}"
            shutil.copy2(src, dst)


def _h3_shot_prompt(
    *,
    action: str,
    tone: str,
    line: str,
    sound: str,
    has_voice_anchor: bool = False,
) -> str:
    refs = [
        f"<Picture 1> and <Picture 2> show the EXACT same real-life woman ({LOOK_LOCK}); "
        "<Picture 1> defines her exact upper-body proportions, chestnut bob hair with right-jaw light strand, fine gold link necklace, and tailored deep-navy V-neck blazer over ivory camisole, "
        "while <Picture 2> defines her exact facial bone structure, almond eyes, eyebrows, nose, lips, gold hoop earrings, and hairline. "
        "Strictly preserve 100% of her real facial identity and hairstyle across every frame with zero identity drift."
    ]
    if has_voice_anchor:
        refs.append("The warm, gentle, clear standard Mainland Mandarin young female voice timbre of <Audio 1> is strictly matched for (S1).")

    header = " ".join(refs)
    return (
        f"{header}\n\n"
        f"integrated_multimodal_description: [Shot 1] {STYLE_MATTE_CINEMA}. {action} "
        "Keep her real face brightly front-lit, translucent porcelain-fair, youthful, and strictly consistent with <Picture 2> throughout, sparkling natural catchlights in her eyes, soft rosy-coral lip luster, deep softly blurred darker interior background behind her (strictly NO bright windows behind her, NO dull grayish skin, NO oily glare, NO readable text on papers, NO subtitles, NO watermark). "
        f"Starting smoothly around 0.45 seconds and finishing EVERY single Chinese character unhurriedly before the clip ends, speaking in a {VOICE_LEAD}, {tone}, (S1) says: <d>[Chinese] {line} </d>\n"
        f"overall_soundscape: {sound}\n"
        "non_diegetic_music: None. Pure authentic on-location ambient foley sound only, zero background music."
    )


SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1,
        "length": 124,
        "seed": 94101,
        "line": "在保洁简历里，我看见了十年前恩人的名字。",
        "action": (
            "Flattering front-lit medium close-up inside a refined luxury modern Shanghai executive boardroom with richly defocused dark walnut wood paneling and deep slate-blue architectural backdrop far behind her (NO bright windows behind her): "
            "bathed in bright soft flattering off-camera front beauty light making her porcelain fair face glow cleanly against the deeper blurred interior, seated at a sleek dark walnut table in her tailored deep-navy V-neck blazer over ivory camisole, she flips gently through a neat stack of white paper job applications (angled down so no text is readable); "
            "suddenly her pen pauses mid-air, her poised radiant face freezes for a heartbeat as her bright sparkling almond eyes widen softly with stunned disbelief, lifting her clear gaze gently up as she speaks."
        ),
        "tone": "quietly stunned, hushed, catching her breath with genuine shock and intense intrigue",
        "sound": "Quiet refined modern corporate conference room acoustics, crisp turn of a paper page stopping abruptly, faint pen click.",
    },
    {
        "idx": 2,
        "length": 124,
        "seed": 94202,
        "line": "十年前我差点辍学，每学期都有匿名汇款打来。",
        "action": (
            "Luminous front-lit intimate medium close-up inside her quiet executive study with richly blurred deep charcoal-navy bookshelf walls and tiny soft warm amber accent bokeh far behind her (NO bright windows behind her): "
            "her face is illuminated evenly from the front by soft studio-grade diffused daylight, keeping her porcelain skin clear, radiant, and youthful; holding an old softly creased slightly yellowed folded paper bank remittance slip gently in her hands (angled away from camera with no readable text), "
            "her bright almond eyes grow soft and reflective with deep quiet gratitude as she glances briefly at the treasured slip before lifting her warm luminous gaze forward while speaking."
        ),
        "tone": "soft, reflective, tender, carrying ten years of quiet heartfelt gratitude",
        "sound": "Hushed executive office room tone, delicate dry rustle of an old creased paper slip carefully unfolded between fingers.",
    },
    {
        "idx": 3,
        "length": 124,
        "seed": 94303,
        "line": "银行回执单的字迹，和简历签名，一模一样。",
        "action": (
            "Poignant luminous front-lit close-up seated at her dark walnut executive desk against a softly blurred deep navy-and-walnut wall backdrop (NO bright windows behind her): "
            "keeping her radiant front-lit face centered in the upper two-thirds of frame while the old yellowed remittance slip rests beside the crisp white paper resume on the desk below, "
            "her slender right fingertips pause lightly on the edge of the paper; her clear sparkling almond eyes glisten unmistakably with sudden emotional realization and held-back tears as she breathes softly and speaks."
        ),
        "tone": "hushed, subtly trembling with genuine emotion and certainty, deeply touching",
        "sound": "Intimate quiet office room ambience, soft brush of fingertips settling onto paper, gentle quiet breath.",
    },
    {
        "idx": 4,
        "length": 124,
        "seed": 94404,
        "line": "怕戳破让老人难堪，我擦干眼眶，推门进去。",
        "action": (
            "Flattering front-lit medium shot in a quiet luxury modern corporate hallway with richly defocused dark architectural timber walls, deep navy glass accent panels, and warm subtle ceiling bokeh behind her right beside a warm walnut interview room door (NO bright windows behind her): "
            "bathed in bright soft front key light keeping her porcelain complexion bright and clear, holding a sleek matte deep-navy leather folder neatly against her chest with her left hand, "
            "she gently dabs the outer corner of her eye once with her slender right fingertips, composes a luminous warm respectful smile, and calmly reaches for the sleek door handle as she speaks."
        ),
        "tone": "tender, restrained, deeply considerate and quietly composed",
        "sound": "Quiet modern office hallway room tone, soft steady exhale, gentle metallic click of a sleek door handle turning.",
    },
    {
        "idx": 5,
        "length": 124,
        "seed": 94505,
        "line": "阿姨，保洁招满了，我们正缺一位后勤主管。",
        "action": (
            "Heartwarming high-key front-lit medium close-up inside a refined modern corporate interview room seated gracefully across a walnut table against a richly blurred deep slate-navy and dark warm wood wall backdrop (NO bright windows behind her): "
            "bathed in bright soft flattering off-camera front beauty light that keeps her porcelain-fair oval face smooth, luminous, and radiant with bright sparkling eye catchlights, "
            "leaning slightly forward with sincere warm elegance, she slides the sleek deep-navy employment contract folder gently forward across the table with both hands, "
            "her bright almond eyes crinkling into a graceful, radiant, deeply warm smile (poised gentle smile without harsh shadow lines) straight across the table toward the off-camera elder as she speaks."
        ),
        "tone": "warm, deeply respectful, gentle, natural and earnestly inviting",
        "sound": "Clean bright interview room acoustics, smooth respectful slide of a matte leather folder across a wooden table.",
    },
    {
        "idx": 6,
        "length": 124,
        "seed": 94606,
        "line": "当年你悄悄拉我一把，往后余生，换我护你周全。",
        "action": (
            "Radiant cinematic closing medium close-up inside her serene luxury executive office against a richly defocused deep twilight-navy and dark walnut architectural background accented by soft distant golden city bokeh lights far behind (NO bright white windows behind her): "
            "her face is evenly bathed in bright soft flattering front beauty key light keeping her translucent porcelain skin glowing and her eyes bright and sparkling; "
            "standing with poised graceful shoulders in her deep-navy V-neck blazer and fine gold link necklace, she gently folds the treasured old yellowed bank slip and tucks it neatly into her blazer pocket, "
            "then looks warmly toward camera with softly shining eyes and a deeply serene, luminous, healing smile as she delivers the final line."
        ),
        "tone": "deeply tender, unhurried, serene, quietly resolute with a warm tear-bright smile in her voice",
        "sound": "Peaceful quiet executive office room tone, soft whisper of fabric as paper tucks neatly into a wool blazer pocket.",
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
    prepare_assets()
    for p in (CLEAN_PORTRAIT, FACE_CROP):
        assert p.is_file() and p.stat().st_size > 5_000, f"missing asset: {p}"
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    wp, hp = vid.probe_resolution(CLEAN_PORTRAIT, ff, fp)
    wc, hc = vid.probe_resolution(FACE_CROP, ff, fp)
    print(f"  [OK] photos: clean_portrait={wp}x{hp}, face_crop={wc}x{hc}", flush=True)

    api_base, proxy_secret, api_key = load_gemini_credentials()
    assert api_key, "missing GEMINI_API_KEY for VLM/ASR QC"
    print(f"  [OK] Gemini QC gateway: {api_base} (proxy_secret={bool(proxy_secret)}, key_len={len(api_key)})", flush=True)

    ff_env = face_lock.resolve_facefusion_env()
    assert ff_env is not None, "FaceFusion env missing"
    print(f"  [OK] FaceFusion local env: {ff_env[0]} (anti-oil blend={face_lock.DEFAULT_FACE_LOCK_ENHANCER_BLEND})", flush=True)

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
            action=s["action"],
            tone=s["tone"],
            line=s["line"],
            sound=s["sound"],
            has_voice_anchor=(s["idx"] > 1),
        )
        g = graphs.h3_reference_graph(
            dummy_cfg, dummy_models, p, s["seed"], s["length"],
            ["clean.jpg", "crop.jpg"], f"bi_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s["idx"] > 1 else None),
            first_frame=None,
        )
        assert "5" in g and "18" in g, f"invalid graph for shot {s['idx']}"
    print(f"  [OK] All {len(SHOTS)} H3 ref2va graphs validated (141f = 17*8+5 grid)", flush=True)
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


def render_shots_on_comfy(comfy_url: str, *, precision: str = "auto", vram_gb: float = 80.0) -> list[dict[str, Any]]:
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

    clean_name = _upload_named(client, CLEAN_PORTRAIT, "bi_lead_clean.jpg")
    crop_name = _upload_named(client, FACE_CROP, "bi_lead_crop.jpg")
    use_sage = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
    init_w, init_h = (768, 1344) if vram_gb >= 35.0 else (576, 1024)
    cfg_h3 = {
        "width": init_w,
        "height": init_h,
        "fps": 24,
        "steps": 24,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "ref_image_size": "max",
        "h3_safe_sage_attention": use_sage,
    }
    # 高配卡 (>=65GB, G4/H100/A100-80G) 自动用 141 帧 (5.88s) 细腻表演呼吸 + 768x1344 BF16；40G/L4 保持 124 帧稳态
    shot_len_override = 141 if vram_gb >= 65.0 else 124
    print(f"[CFG] {init_w}x{init_h} {shot_len_override}f 24steps sage={use_sage} precision={precision} vram={vram_gb:.1f}GB", flush=True)

    qc_settings = {
        "gemini_api_key": api_key,
        "asr_api_key": api_key,
        "vlm_qc_enabled": True,
        "vlm_qc_min_score": 7.0,
        "asr_qc_enabled": True,
        "asr_qc_min_ratio": 0.90,
        "asr_qc_model": "gemini-flash-latest",
        "vlm_qc_model": "gemini-flash-latest",
    }

    voice_anchor_wav = ANCHOR_DIR / "lead_voice_anchor.wav"
    voice_anchor_remote: str | None = None
    if voice_anchor_wav.is_file() and voice_anchor_wav.stat().st_size > 16_000:
        voice_anchor_remote = _upload_named(client, voice_anchor_wav, "bi_lead_anchor.wav")
        print(f"[VOICE ANCHOR] Preloaded existing anchor ({voice_anchor_wav.stat().st_size//1024}KB)", flush=True)

    results: list[dict[str, Any]] = []
    for s in SHOTS:
        idx = s["idx"]
        out_raw = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        meta_file = RAW_DIR / f"shot_{idx:02d}_meta.json"
        if out_raw.is_file() and out_raw.stat().st_size > 200_000 and vid.mp4_valid(out_raw, ff, fp) and meta_file.is_file():
            m = json.loads(meta_file.read_text(encoding="utf-8"))
            vlm_sc = float((m.get("vlm") or {}).get("overall_score") or 0.0)
            if m.get("asr", {}).get("passed") and (m.get("vlm", {}).get("passed", True) or vlm_sc >= 6.5):
                print(f"[s{idx:02d}] CACHED passed clip ({out_raw.stat().st_size/1024/1024:.2f} MB, VLM={vlm_sc:.1f}, ASR=1.0)", flush=True)
                if idx == 1 and not voice_anchor_remote:
                    if vid.extract_voice_anchor(ff, out_raw, voice_anchor_wav, duration=4.0, ffprobe=fp) and voice_anchor_wav.stat().st_size > 16_000:
                        voice_anchor_remote = _upload_named(client, voice_anchor_wav, "bi_lead_anchor.wav")
                results.append(m)
                continue

        has_anchor = bool(voice_anchor_remote and idx > 1)
        ref_imgs = [clean_name, crop_name]
        base_prompt = _h3_shot_prompt(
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
            cur_len = int(shot_len_override or s["length"])
            g = graphs.h3_reference_graph(
                cfg_h3,
                models_ref,
                cur_prompt,
                cur_seed,
                cur_len,
                ref_imgs,
                f"bi_s{idx:02d}_t{attempt}",
                ref_audio_names=([voice_anchor_remote] if has_anchor and voice_anchor_remote else None),
                first_frame=None,
            )
            try:
                pid = client.submit(g)
                print(
                    f"[s{idx:02d}] SUBMITTED H3 ref2va (try={attempt+1}/{max_retries+1}, refs=2, "
                    f"voice_anchor={has_anchor}, {cfg_h3['width']}x{cfg_h3['height']}, {cur_len}f, seed={cur_seed}) pid={pid}",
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
                    print(f"[s{idx:02d}] OOM at 768x1344 -> auto fallback to 576x1024", flush=True)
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
                cand, first_frame_path=None, ref_face_path=FACE_CROP, prompt_context=s["action"], settings=qc_settings,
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
                "engine": f"comfy_h3_ref2va:{precision}_{w}p_24s",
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
                voice_anchor_remote = _upload_named(client, voice_anchor_wav, "bi_lead_anchor.wav")
                print(f"[VOICE ANCHOR] Extracted & uploaded from s01 ({voice_anchor_wav.stat().st_size//1024}KB WAV)", flush=True)

    (FILM_DIR / "gen_qc_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


def render_h3_with_colab() -> list[dict[str, Any]]:
    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    if env_comfy:
        sess_meta = json.loads(SESSION_FILE.read_text(encoding="utf-8")) if SESSION_FILE.is_file() else {}
        prec = str(sess_meta.get("precision") or "bf16")
        vram = float(sess_meta.get("vram_gb") or 95.0)
        cli_s = str(sess_meta.get("cli_session") or os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-benefactor")
        with colab_session.keepalive(cli_s, log=lambda m: print(m, flush=True)):
            return render_shots_on_comfy(env_comfy, precision=prec, vram_gb=vram)

    cli_session = ""
    cli_endpoint = ""
    control_url = ""
    control_token = ""
    need_release = False
    try:
        sess = colab_session.open_gpu_session(
            log=lambda m: print(m, flush=True),
            gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "G4,A100,H100,L4",
            session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-benefactor",
        )
        try:
            cli_session = sess.cli_session_name
            env_code = base_mod._build_env_check_code()
            env = None
            # 优先自动接管用户刚在浏览器里抢到的高配卡（G4/H100/A100），免重复申请
            if sess.mode == "cli" and not sess.cli.session_exists(cli_session):
                attached = sess.cli.attach_existing_assignment(cli_session, preferred_gpus="G4,H100,A100,L4")
                if attached:
                    print(f"[colab] 已自动挂接云端活跃高配实例: {attached}", flush=True)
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
            # 若先前已有后台安装进程 (/tmp/filmkit_bg_1_*.done) 正在跑，先等待其完成再检测，避免并发冲突
            wait_prev_code = """
import glob, os, time, json
from pathlib import Path
t0 = time.time()
while time.time() - t0 < 1800:
    scripts = sorted(glob.glob('/tmp/filmkit_bg_1_*_run.py'))
    if not scripts:
        break
    latest = scripts[-1]
    done_p = latest.replace('_run.py', '.done')
    log_p = latest.replace('_run.py', '.log')
    if os.path.isfile(done_p):
        print('PREV_SETUP_DONE:' + Path(done_p).read_text(errors='ignore').strip(), flush=True)
        break
    if os.path.isfile(log_p):
        tail = Path(log_p).read_text(errors='ignore').splitlines()[-2:]
        if tail:
            print('[prev-setup] ' + ' | '.join(tail)[-180:], flush=True)
    time.sleep(10)
print('FILMKIT_WAIT_PREV:' + json.dumps({'ok': True}), flush=True)
"""
            sess.run_cell(0, wait_prev_code, "FILMKIT_WAIT_PREV:", 1850.0, detach=True)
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
            ready["vram_gb"] = vram_gb
            SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
            comfy_url = str(ready["comfy_url"]).rstrip("/")
        finally:
            sess.close()

        with colab_session.keepalive(cli_session, log=lambda m: print(m, flush=True)):
            return render_shots_on_comfy(comfy_url, precision=precision, vram_gb=vram_gb)
    finally:
        keep_gpu = os.environ.get("FILMKIT_KEEP_GPU", "").strip().lower() in ("1", "true", "yes")
        if need_release and keep_gpu:
            ka_meta = colab_session.start_detached_keepalive(cli_session, interval_sec=180.0, log=lambda m: print(m, flush=True))
            print(f"=== [KEEP GPU] 已按用户要求保留云端高配会话 {cli_session} ({cli_endpoint})，并拉起独立后台持久保活 pid={ka_meta.get('pid')} ===", flush=True)
        elif need_release:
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
        "face_lock_enhancer_blend": 68,
        "face_lock_occluder": "xseg_3",
        "face_lock_mask_blur": 0.30,
        "face_lock_color_match": False,
        "face_lock_temporal_blend": 0.0,
        "face_lock_angle_adaptive": False,
        "face_lock_threads": 8,
        "face_lock_video_quality": 94,
    }
    shot_scales = {1: "medium", 2: "closeup", 3: "closeup", 4: "medium", 5: "closeup", 6: "medium"}
    for s in SHOTS:
        idx = s["idx"]
        src = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        dst = FL_DIR / f"shot_{idx:02d}_fl.mp4"
        if not force and dst.is_file() and dst.stat().st_size > 100_000 and vid.mp4_valid(dst, ff, fp):
            print(f"[FL s{idx:02d}] CACHED {dst.name}", flush=True)
            results.append({"shot": idx, "applied": True, "cached": True})
            continue
        t0 = time.time()
        sc = shot_scales.get(idx, "medium")
        print(f"[FL s{idx:02d}] Local FaceFusion (hyperswap_1b_256 + gpen_bfr_512 blend=35 + angle_adaptive({sc}) + color_match + xseg_3)...", flush=True)
        out_p, meta = face_lock.lock_video_faces(
            src,
            dst,
            targets=[{"source": FACE_CROP, "label": "女主", "mode": "one", "shot_scale": sc}],
            settings={**fl_settings, "_shot_scale": sc},
            fail_open=False,
            timeout_sec=600.0,
            log=lambda m: print(f"  {m}", flush=True),
        )
        # v1.8 512 维 ArcFace 人脸相似度门禁核验（锁脸前 vs 锁脸后）
        sim_raw = vlm_qc.compute_face_identity_similarity(FACE_CROP, src, ffmpeg=ff)
        sim_fl = vlm_qc.compute_face_identity_similarity(FACE_CROP, out_p, ffmpeg=ff)
        meta["face_sim_raw"] = sim_raw
        meta["face_sim_fl"] = sim_fl
        print(
            f"[FL s{idx:02d}] DONE in {time.time()-t0:.1f}s -> {out_p.name} | "
            f"ArcFace sim: raw={sim_raw.get('similarity')} -> fl={sim_fl.get('similarity')} ({sim_fl.get('method')})",
            flush=True,
        )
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
    vid.run([ff, "-y", "-v", "error", "-i", str(FACE_CROP), "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(ref_scaled)])
    for s in SHOTS:
        idx = s["idx"]
        raw_c = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        fl_c = (FL_DIR / f"shot_{idx:02d}_fl.mp4") if use_facelock else raw_c
        dur = max(1.0, float(vid.probe_duration(fl_c, ff, fp) or 5.0))
        frames = [ref_scaled]
        raw_mid = tmp / f"s{idx:02d}_raw_m.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{dur*0.5:.2f}", "-i", str(raw_c), "-frames:v", "1", "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(raw_mid)])
        frames.append(raw_mid)
        for tag, ts in (("s", 0.35), ("m", dur * 0.5), ("e", max(0.35, dur - 0.35))):
            img = tmp / f"s{idx:02d}_fl_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(fl_c), "-frames:v", "1", "-vf", "scale=240:420:force_original_aspect_ratio=increase,crop=240:420", "-q:v", "2", str(img)])
            frames.append(img)
        row = tmp / f"row_{idx:02d}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in frames for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=5", "-q:v", "2", str(row)])
        rows.append(row)
    qc_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_h3_facelock_qc.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "2", str(qc_sheet)])
    shutil.copy2(qc_sheet, FILM_DIR / f"{FILM_SLUG}_h3_facelock_qc.jpg")

    total_dur = max(6.0, float(vid.probe_duration(final_mp4, ff, fp) or 30.0))
    ts_list = [round(total_dur * f, 2) for f in (0.08, 0.24, 0.42, 0.58, 0.74, 0.90)]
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


def upload_minio(src: Path) -> str:
    kcfg = str(KUBECONFIG)
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kcfg, "-n", "memento", "get", "pod", "-l", "app=minio", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip() or "minio-5b75dc6b4c-fnhz4"
    raw = src.read_bytes()
    sha24 = hashlib.sha256(raw).hexdigest()[:24]
    key = f"videos/u/24cd0015-8db4-43d0-acfc-b31cb4301b5c/{sha24}.mp4"
    sh = (
        'mc alias set local http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && '
        f'mc pipe --attr "Content-Type=video/mp4" "local/memento/{key}" && '
        f'mc stat "local/memento/{key}" | head -n 4'
    )
    subprocess.run(
        ["kubectl", "--kubeconfig", kcfg, "-n", "memento", "exec", "-i", pod, "--", "sh", "-c", sh],
        input=raw,
        check=True,
    )
    return f"/api/media/video/{key}"


def master_final(*, use_facelock: bool = True, clip_starts: dict[int, float] | None = None) -> Path:
    api_base, proxy_secret, api_key = load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    s1_src = (FL_DIR / "shot_01_fl.mp4") if (use_facelock and (FL_DIR / "shot_01_fl.mp4").is_file()) else (RAW_DIR / "shot_01_raw.mp4")
    sw, sh = vid.probe_resolution(s1_src, ff, fp)
    w_out, h_out = (768, 1344) if sw >= 700 else (576, 1024)

    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    segments: list[str] = []
    durations: list[float] = []
    sub_entries: list[tuple[float, float, str]] = []
    asr_report: list[dict[str, Any]] = []
    cur_t = 0.0
    starts = clip_starts or {}

    for s in SHOTS:
        idx = s["idx"]
        fl_p = FL_DIR / f"shot_{idx:02d}_fl.mp4"
        src = fl_p if (use_facelock and fl_p.is_file()) else (RAW_DIR / f"shot_{idx:02d}_raw.mp4")

        cut_start = float(starts.get(idx, 0.0))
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
        dur = float(vid.probe_duration(seg_path, ff, fp) or 5.8)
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
            cleaned = [(a, b, txt.strip().rstrip("，,。.")) for a, b, txt in aligned]
            sub_entries.extend(cleaned)
        else:
            st0, en0, _ = audio_sync.detect_speech_window(ff, seg_path, dur)
            sub_entries.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"].rstrip("，,。.")))
        cur_t += dur

    (FILM_DIR / "asr_audit.json").write_text(json.dumps(asr_report, ensure_ascii=False, indent=2), encoding="utf-8")
    (FILM_DIR / "subtitle_timeline.json").write_text(
        json.dumps([{"start": a, "end": b, "text": t} for a, b, t in sub_entries], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # v1.7 跨镜光色与曝光统一锚定（以镜 1 顺光深雅室内光色为基准，消除镜间曝光/色温跳变）
    if len(segments) >= 2:
        try:
            anchor_stats = vid.probe_clip_yuv_stats(ff, WORK_DIR / segments[0])
            matched_n = 0
            for si in range(1, len(segments)):
                src_s = WORK_DIR / segments[si]
                dst_s = WORK_DIR / f"cm_{segments[si]}"
                _, cm_meta = vid.match_scene_color_anchor(
                    ff, src_s, dst_s, anchor_stats,
                    crf=16, preset="medium", threads=6,
                )
                if cm_meta.get("matched") and dst_s.is_file():
                    segments[si] = dst_s.name
                    matched_n += 1
            print(f"[COLOR ANCHOR] 已完成 {matched_n} 镜同场景曝光与白平衡统一对齐", flush=True)
        except Exception as exc:
            print(f"[WARN] 跨镜光色对齐跳过: {exc}", flush=True)

    total = sum(durations)
    ass_name = f"{FILM_SLUG}_{w_out}p.ass"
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
        karaoke=False,
    )
    vid.concat_video(ff, WORK_DIR, segments, "_cat.mp4")
    # v1.8 逐镜人声响度对齐 + v1.6 J/L-Cut 声画微桥接（保留正面口型零漂移保护）
    native_audio = vid.concat_audio(
        ff, WORK_DIR, segments, durations, "_cat_audio.m4a", fp,
        room_tone=True,
        jcut_sec=0.12,
        lcut_sec=0.18,
        lip_sync_flags=[True] * len(segments),
        normalize_shots=True,
    )
    # v1.9 同场景连续写字楼空气底噪 Room Tone（跨镜 100% 不断开，彻底抹平剪辑切痕）
    rt_path = WORK_DIR / "_room_tone.m4a"
    sfx_mod.build_continuous_room_tone(ff, rt_path, tone="office_ac", total_sec=total + 2.0)

    # v1.7 电影情感配乐（优先 Google Lyria 3 Pro 真实钢琴大提琴纯器乐，无 Key/失败回退内置暖色情感电影合成器）+ 三幕动态情绪曲线
    bgm_path = FILM_DIR / "score_warm_cinema.mp3"
    if not bgm_path.is_file() or bgm_path.stat().st_size < 16_000:
        bgm_prompt = (
            "Delicate contemporary Chinese urban cinema instrumental film score, warm intimate felt piano melody with soft lyrical solo cello and gentle airy strings, "
            "starting quietly curious, building subtly with restrained emotional gratitude in the middle, swelling warmly and tenderly into healing resolution at the ending, "
            "purely instrumental, no vocals, no drums, high dynamic headroom for dialogue"
        )
        try:
            bgm_res = sfx_mod.generate_lyria_bgm(bgm_prompt, bgm_path, api_key=api_key, model="lyria-3-pro-preview", timeout=150)
            print(f"[BGM] Google Lyria 3 Pro 电影配乐已生成: {bgm_res.get('bytes', 0)//1024}KB ({bgm_res.get('model')})", flush=True)
        except Exception as exc:
            print(f"[BGM] Lyria 跳过 ({exc}) -> 使用内置暖色电影情感合成器", flush=True)
            sfx_mod.build_cinematic_bgm(ff, bgm_path, mood="warm_drama", total_sec=max(42.0, total + 6.0))
    shot_emotions = ["setup", "tension", "pause", "twist", "climax", "heal"]
    bgm_emotion_flt = vid.build_emotion_bgm_filter(durations, shot_emotions, auto_arc=True)

    out_name = f"{FILM_SLUG}_h3_{w_out}p_30fps_story.mp4"
    out_mp4 = vid.finalize(
        ff,
        WORK_DIR,
        "_cat.mp4",
        out_name,
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio,
        bgm=str(bgm_path) if bgm_path.is_file() else None,
        bgm_volume=0.22,
        native_volume=1.0,
        duck_bgm=True,
        bgm_emotion_filter=bgm_emotion_flt,
        bgm_vocal_pocket=True,
        room_tone_audio=str(rt_path),
        room_tone_volume=0.045,
        fade_out=1.2,
        video_fade_out=0.7,
        total=total,
        crf=16,
        preset="medium",
        threads=6,
        loudnorm=True,
        target_lufs=-15.0,
        film_finish=False,
        film_mastering="none",
        output_fps=30,
        strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"[VERIFY] ok={ok} errors={errs} warnings={warns}", flush=True)
    if not ok:
        raise RuntimeError(f"verify_film failed: {errs}")

    final_local = FILM_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / out_name)
    qc_sheet, sub_sheet = build_qc_sheets(final_local, use_facelock=use_facelock)

    qa_dir = WORK_DIR / "_qa"
    qa_dir.mkdir(exist_ok=True)
    half = round(total / 2.0, 2)
    for qname, st_s, d_s in [("qa_part1.mp4", 0.0, half + 0.5), ("qa_part2.mp4", max(0.0, half - 0.5), total - half + 1.0)]:
        qpath = qa_dir / qname
        vid.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
            "-t", f"{d_s:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(qpath),
        ])
        print(f"QA_CLIP: {qpath} ({qpath.stat().st_size//1024} KB)", flush=True)

    try:
        murl = upload_minio(final_local)
        print(f"MINIO_URL: {murl}", flush=True)
    except Exception as exc:
        print(f"[WARN] MinIO upload failed: {exc}", flush=True)

    try:
        reg = push_film_to_studio(
            final_local,
            project_slug=FILM_SLUG,
            episode_slug="ep01",
            title=f"第1集：{FILM_TITLE}",
            project_name=FILM_TITLE,
            aspect="vertical",
        )
        print(f"STUDIO_SYNCED: {json.dumps(reg, ensure_ascii=False)}", flush=True)
    except Exception as exc:
        print(f"[WARN] Studio sync failed: {exc}", flush=True)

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
