#!/usr/bin/env python3
"""约 47 秒都市亲情催泪爆款微电影《妈妈的第100条语音》(mom_voice_100) —— MiniMax-H3 ref2va BF16 + 真人原照高还原脸制片脚本。

相比《保洁简历里的恩人》的人脸还原升级（针对「脸偏圆、眉偏粗、笑起来不像本人」）：
1. 机位贴合原照：大部分特写采用与原照一致的约 30° 四分之三侧脸 + 100mm 长焦压缩（原照即长焦活动抓拍），
   模型无需凭空推演正脸几何，脸型/下颌/鼻梁更贴近原照；
2. 五官描述按原照逐项校准：窄 V 型下颌与尖下巴、高鼻梁、上挑杏眼双眼皮、细平浅棕眉、饱满珊瑚橘水光唇；
   去掉「beauty / radiant / porcelain glow」等会把脸推向「AI 网红美颜脸」的词；
3. 表演克制：4 个静默镜头（听妈妈语音）全程闭口，只用眼神表演；说话镜台词短、口型幅度小，避免大笑撑圆脸；
4. 多帧 ArcFace 选脸：每镜抽 5 帧算 512 维 ArcFace 均值，低于 0.80 自动换 seed 再拍一条，取最像原照的一条；
5. 原生达标 (>=0.75) 不再做 256px 换脸（v1.9.3 护栏），杜绝五官畸变。

用法：
  python scripts/productions/render_mom_voice_100_h3.py preflight
  FILMKIT_COMFY_URL=... python scripts/productions/render_mom_voice_100_h3.py render   # 复用在线 G4，不释放
  python scripts/productions/render_mom_voice_100_h3.py master                          # 768P 剧情版（不超分）
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, sfx as sfx_mod
from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, dialogue as dial_mod, face_lock, vlm_qc
from filmkit.pipeline.verify import verify as verify_film
from filmkit.studio_sync import push_film_to_studio
from scripts.productions import render_benefactor_interview_h3 as prev

FILM_SLUG = "mom_voice_100"
FILM_TITLE = "妈妈的第100条语音"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
VO_DIR = FILM_DIR / "mom_vo"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_benefactor_interview_session.json")
ARTIFACT_DIR = prev.ARTIFACT_DIR

FACE_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
CLEAN_PORTRAIT = ASSETS_DIR / "char_lead_clean_portrait.jpg"
LEAD_ANCHOR = ASSETS_DIR / "lead_voice_anchor.wav"

IDENTITY_REROLL_BELOW = 0.80
MAX_TRIES = 2
MAX_TRIES_ASR = 3

VOICE_LEAD = (
    "gentle, clear, natural 28-year-old mainland Chinese woman's voice speaking crisp standard Mainland Mandarin "
    "with accurate four tones, soft restrained conversational delivery, small natural lip movements, zero regional accent, zero announcer stiffness"
)

STYLE = (
    "Naturalistic high-end Chinese family drama cinematography (ARRI Alexa 35, 100mm telephoto prime lens at f/2, creamy shallow depth of field, "
    "eye-level camera), soft true-to-life motivated key light falling evenly on her face from the front-side with natural exposure, "
    "true-to-photo fair clear skin with fine natural texture (no beauty filter, no plastic smoothing, no oily shine), "
    "dark softly defocused background, restrained realistic acting"
)

LOOK_LOCK = (
    "the EXACT same real 28-year-old mainland Chinese woman shown in <Picture 1> and <Picture 2>: "
    "a slim, small, tapered oval face with a narrow delicate V-shaped jawline and a softly pointed chin, softly high cheekbones, "
    "a slender high-bridged straight nose with a refined slightly lifted tip, almond-shaped double-lidded eyes with gently upturned outer corners and warm brown irises, "
    "light champagne-gold shimmer eyeshadow with thin brown eyeliner, thin softly straight light-brown eyebrows, "
    "full coral-orange glossy lips with a defined cupid's bow, very fair clear skin, "
    "glossy chestnut-brown straight center-parted shoulder-length bob with a subtle honey-blonde underlayer strand near her jaw, small gold hoop earrings, fine gold necklace, "
    "wearing a tailored deep-navy V-neck blazer over an ivory top (no lanyard)"
)

ANGLE_34 = (
    "Her head is turned about 30 degrees toward frame-right in a natural three-quarter view, the same head angle, facial proportions and slim jawline as <Picture 1>."
)

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 51001, "kind": "speak",
        "line": "妈，我在开会呢，晚点给你回。",
        "action": (
            "Late at night in her quiet high-floor executive office, dark walnut shelves and distant warm city bokeh softly defocused far behind her (no bright window behind her face). "
            "Medium close-up: she sits at her desk reviewing documents under a warm desk lamp with soft front fill light on her face; her phone buzzes, "
            f"she lifts it to her right ear while her tired calm eyes stay on the papers, and answers quickly and softly. {ANGLE_34}"
        ),
        "tone": "brisk, tired, polite but hurried, distracted by work",
        "sound": "Quiet office at night, a faint phone vibration buzz, soft paper rustle.",
        "scene": "office_ac",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 51002, "kind": "silent",
        "vo": "闺女，降温了，多穿点啊。",
        "vo_sub": "闺女啊，降温了，多穿点啊",
        "overlay": "妈妈发来 99 条语音，她一条都没听过",
        "action": (
            "Close-up at her desk late at night: she slowly lowers the phone and looks down at its screen (screen faces away from camera, only its soft cool glow on her face blended with the warm front light); "
            f"her thumb scrolls slowly, then her brows draw together slightly as she notices a long list of unheard messages; she raises the phone to her ear to listen. {ANGLE_34}"
        ),
        "sound": "Very quiet office at night, a soft tap of a thumb on a phone screen.",
        "scene": "office_ac",
        "emotion": "calm",
    },
    {
        "idx": 3, "seed": 51003, "kind": "silent",
        "vo": "妈学会发语音了，是这样按吧？",
        "action": (
            "Intimate close-up: she holds the phone at her ear listening to a voice message, head tilted slightly, the warm desk lamp softly lighting her face from the front-side; "
            f"her eyes soften and a faint wistful closed-lip smile appears while her eyes begin to glisten. {ANGLE_34}"
        ),
        "sound": "Hushed office at night, faint distant city hum.",
        "scene": "office_ac",
        "emotion": "emotional",
    },
    {
        "idx": 4, "seed": 51004, "kind": "silent",
        "vo": "没事，就想听听你的声音。",
        "action": (
            "Close-up: still holding the phone to her ear, she lowers her gaze, presses her lips gently together as her eyes well up with tears, "
            f"she breathes in slowly and blinks a tear away, the soft front light keeping her face clear. {ANGLE_34}"
        ),
        "sound": "Hushed office at night, a soft trembling breath.",
        "scene": "office_ac",
        "emotion": "emotional",
    },
    {
        "idx": 5, "seed": 51005, "kind": "silent",
        "vo": "老头子，手术别告诉闺女，她忙。",
        "overlay": "第 100 条，妈妈发错了人",
        "action": (
            "Tight close-up: listening to the phone at her ear, suddenly her face freezes, her eyes widen in shock and her breath catches; "
            f"she slowly lowers the phone from her ear, stunned and motionless, lips slightly parted without speaking. {ANGLE_34}"
        ),
        "sound": "Dead quiet office, a single sharp held breath.",
        "scene": "office_ac",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 51006, "kind": "speak",
        "line": "爸，妈在哪家医院？我现在就过去！",
        "action": (
            "Medium close-up in a dim modern office-tower elevator lobby at night (polished dark stone and warm brass, softly defocused), soft overhead and front fill light on her face: "
            "hurrying with her coat over her arm, she presses the phone to her ear, worried eyes glistening, and speaks urgently. "
            "Her head is turned slightly toward frame-right in a three-quarter view matching <Picture 1>."
        ),
        "tone": "urgent, worried, voice trembling but clear",
        "sound": "Quiet elevator lobby, a soft elevator chime, quick heels on stone.",
        "scene": "hall_air",
        "emotion": "tension",
    },
    {
        "idx": 7, "seed": 51007, "kind": "speak",
        "line": "妈，你的语音，以后我每一条都回。",
        "action": (
            "Hospital ward at early dawn, soft cool daylight falling on her face from a window at the side (never behind her), pale curtains softly defocused behind her: "
            "she sits close beside the hospital bed holding an elderly woman's wrinkled hand (small IV tape on the back of the hand) in both of hers, the elderly woman's face out of frame; "
            f"eyes red and teary, she leans down a little and speaks softly and tenderly. {ANGLE_34}"
        ),
        "tone": "soft, choked with tears, tender and sincere",
        "sound": "Quiet hospital ward at dawn, faint steady beep of a monitor far away.",
        "scene": "night_quiet",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 51008, "kind": "speak",
        "line": "妈，我在呢，一直都在。",
        "vo": "哎，好。",
        "outro": "别让爸妈的语音，等太久",
        "action": (
            "Hospital corridor window nook at sunrise, soft warm golden morning light on her face from the front-side, corridor softly defocused behind her: "
            "she holds her phone close to her lips, pressing and holding the voice-message button as if recording a voice message, "
            f"with a gentle teary smile and small natural lip movements as she speaks softly into the phone. {ANGLE_34}"
        ),
        "tone": "gentle, warm, relieved, softly smiling through tears",
        "sound": "Quiet hospital corridor in the morning, faint distant footsteps.",
        "scene": "night_quiet",
        "emotion": "heal",
    },
]

MOM_VO_ACTING = (
    "用一位六十岁左右、慈祥温柔、声音略带沙哑的中国妈妈的语气，标准普通话，不带任何方言口音，"
    "像对着手机按住按钮发微信语音一样自然、带一点小心翼翼，语速正常自然、不要拖长"
)


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    refs = (
        f"<Picture 1> and <Picture 2> show {LOOK_LOCK}. <Picture 1> defines her exact facial bone structure, slim jawline, eyes, eyebrows, nose and lips; "
        "<Picture 2> defines her hair, upper-body proportions and wardrobe. Preserve 100% of her real facial identity in every frame with zero identity drift; "
        "do not widen or round her face, do not thicken her eyebrows."
    )
    if has_voice_anchor and s["kind"] == "speak":
        refs += " The gentle clear standard Mandarin young female voice timbre of <Audio 1> is strictly matched for (S1)."
    body = (
        f"integrated_multimodal_description: [Shot 1] {STYLE}. {s['action']} "
        "Keep her face clearly and evenly lit, natural and true to <Picture 1> throughout (no readable text on any screen or paper, no subtitles, no watermark). "
    )
    if s["kind"] == "speak":
        body += (
            f"Starting around 0.45 seconds and finishing every Chinese character unhurriedly before the clip ends, speaking in a {VOICE_LEAD}, "
            f"{s['tone']}, (S1) says: <d>[Chinese] {s['line']} </d>\n"
        )
    else:
        body += "She does not speak at all; her lips stay softly closed the whole time; no dialogue and no voice, only quiet ambient sound.\n"
    return (
        f"{refs}\n\n{body}"
        f"overall_soundscape: {s['sound']}\n"
        "non_diegetic_music: None. Pure authentic on-location ambient foley sound only, zero background music."
    )


def prepare_assets() -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    src_dir = prev.ASSETS_DIR
    for fn in ("char_lead_face_crop.jpg", "char_lead_clean_portrait.jpg"):
        if not (ASSETS_DIR / fn).is_file():
            shutil.copy2(src_dir / fn, ASSETS_DIR / fn)
    if not LEAD_ANCHOR.is_file():
        src_anchor = prev.ANCHOR_DIR / "lead_voice_anchor.wav"
        if src_anchor.is_file():
            shutil.copy2(src_anchor, LEAD_ANCHOR)


def synth_mom_vo() -> dict[int, Path]:
    """Gemini TTS 合成妈妈的微信语音（标准普通话、慈祥沙哑），缓存复用。"""
    VO_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    prev.load_gemini_credentials()
    lines = [(s["idx"], s["vo"], "妈妈", {"acting": MOM_VO_ACTING}) for s in SHOTS if s.get("vo")]
    files = dial_mod._synth_gemini_tts(
        {"voices": {"妈妈": "Gacrux"}, "tts_model": "gemini-3.1-flash-tts-preview"},
        lines, VO_DIR, ff,
    )
    out: dict[int, Path] = {}
    for (idx, _, _, _), f in zip(lines, files):
        out[idx] = Path(f)
    return out


def preflight() -> None:
    print("=== [PREFLIGHT 0-GPU] ===", flush=True)
    prepare_assets()
    for p in (FACE_CROP, CLEAN_PORTRAIT):
        assert p.is_file() and p.stat().st_size > 5_000, f"missing asset {p}"
    print(f"  [OK] reference photos + lead voice anchor={LEAD_ANCHOR.is_file()}", flush=True)
    ff = vid.find_ffmpeg(None)
    assert vid.has_subtitles_filter(ff)
    assert face_lock.resolve_facefusion_env() is not None, "FaceFusion env missing (ArcFace scoring)"
    base = vlm_qc.score_clip_identity(FACE_CROP, prev.RAW_DIR / "shot_02_raw.mp4", frames=3)
    assert not base.get("skipped"), f"ArcFace multi-frame scorer unavailable: {base}"
    print(f"  [OK] ArcFace multi-frame scorer (baseline prev s02 mean={base['mean']})", flush=True)
    dummy_models = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple", "ref_image_size": "max"}
    for s in SHOTS:
        g = graphs.h3_reference_graph(
            cfg, dummy_models, h3_prompt(s, has_voice_anchor=True), s["seed"], 141, ["crop.jpg", "clean.jpg"], f"mv_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s["kind"] == "speak" else None), first_frame=None,
        )
        assert "5" in g
    vo = synth_mom_vo()
    for idx, p in vo.items():
        d = vid.probe_duration(p, ff, vid.find_ffprobe(ff))
        print(f"  [OK] mom VO s{idx:02d}: {p.name} {d:.2f}s", flush=True)
        assert d <= 5.2, f"mom VO s{idx} too long ({d:.2f}s) for a 5.88s shot"
    print(f"  [OK] {len(SHOTS)} H3 ref2va graphs validated", flush=True)
    print("=== [PREFLIGHT PASSED] ===", flush=True)


def _upload(client: ComfyClient, src: Path, name: str) -> str:
    STAGE_DIR.mkdir(parents=True, exist_ok=True)
    dst = STAGE_DIR / name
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
    raise RuntimeError(name)


def _score_candidate(cand: Path, s: dict[str, Any], qc: dict[str, Any], ff: str) -> dict[str, Any]:
    ident = vlm_qc.score_clip_identity(FACE_CROP, cand, frames=5)
    vlm_res = vlm_qc.evaluate_shot_clip(cand, first_frame_path=None, ref_face_path=FACE_CROP, prompt_context=s["action"], settings=qc)
    if s["kind"] == "speak":
        asr_res = audio_sync.evaluate_shot_audio(cand, s["line"], settings=qc, ffmpeg=ff)
        asr_ok = bool(asr_res.get("passed", True))
    else:
        asr_res = audio_sync.asr_audit_clip(
            ff, cand, "", api_key=qc["gemini_api_key"], api_base=os.environ.get("GEMINI_API_BASE", ""),
            proxy_secret=os.environ.get("GEMINI_PROXY_SECRET", ""), model="gemini-flash-latest",
        )
        spoken = str(asr_res.get("spoken_text") or "").strip()
        asr_res["silent_ok"] = len(spoken) <= 2
        asr_ok = True  # 静默镜原生人声在母带阶段统一静音，不因模型自带呢喃判废
    return {"identity": ident, "vlm": vlm_res, "asr": asr_res, "asr_ok": asr_ok}


def render(comfy_url: str) -> list[dict[str, Any]]:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    CAND_DIR.mkdir(parents=True, exist_ok=True)
    prepare_assets()
    _, _, api_key = prev.load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    client = ComfyClient(comfy_url, timeout=180)
    client.system_stats()
    ref2va = graphs.resolve_ref2va_model(client, wanted="ref2va_bf16") or graphs.resolve_ref2va_model(client)
    assert ref2va, "ref2va weights missing on ComfyUI"
    models, _ = graphs.resolve_all(client, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va, "encoder": "int8"}, with_upscale=False)
    print(f"[COMFY READY] ref2va={models['diffusion']} enc={models['encoder']}", flush=True)
    if not client.busy():
        client.free()  # 卸掉上一部的 SeedVR2 超分权重，给 H3 BF16 腾满显存
        time.sleep(2.0)

    crop_name = _upload(client, FACE_CROP, "mv_lead_crop.jpg")
    clean_name = _upload(client, CLEAN_PORTRAIT, "mv_lead_clean.jpg")
    anchor_name = _upload(client, LEAD_ANCHOR, "mv_lead_anchor.wav") if LEAD_ANCHOR.is_file() else None
    cfg = {
        "width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple",
        "ref_image_size": "max", "h3_safe_sage_attention": client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch"),
    }
    qc = {
        "gemini_api_key": api_key, "asr_api_key": api_key, "vlm_qc_enabled": True, "vlm_qc_min_score": 7.0,
        "asr_qc_enabled": True, "asr_qc_min_ratio": 0.90, "asr_qc_model": "gemini-flash-latest", "vlm_qc_model": "gemini-flash-latest",
    }
    results: list[dict[str, Any]] = []
    for s in SHOTS:
        idx = s["idx"]
        out_raw = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        meta_file = RAW_DIR / f"shot_{idx:02d}_meta.json"
        if out_raw.is_file() and meta_file.is_file() and vid.mp4_valid(out_raw, ff, fp):
            m = json.loads(meta_file.read_text(encoding="utf-8"))
            print(f"[s{idx:02d}] CACHED identity_mean={m['identity'].get('mean')}", flush=True)
            results.append(m)
            continue
        prompt = h3_prompt(s, has_voice_anchor=bool(anchor_name))
        tries: list[dict[str, Any]] = []
        max_tries = MAX_TRIES_ASR if s["kind"] == "speak" else MAX_TRIES
        for attempt in range(max_tries):
            seed = int(s["seed"]) + attempt * 7919
            cand = CAND_DIR / f"shot_{idx:02d}_t{attempt}.mp4"
            if not (cand.is_file() and vid.mp4_valid(cand, ff, fp)):
                g = graphs.h3_reference_graph(
                    cfg, models, prompt, seed, 141, [crop_name, clean_name], f"mv_s{idx:02d}_t{attempt}",
                    ref_audio_names=([anchor_name] if (anchor_name and s["kind"] == "speak") else None), first_frame=None,
                )
                t0 = time.time()
                pid = client.submit(g)
                print(f"[s{idx:02d}] SUBMIT try{attempt} seed={seed} kind={s['kind']} pid={pid}", flush=True)
                entry = client.wait(pid, timeout=1800)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                assert outs, "no output"
                client.download(outs[-1], cand)
                assert vid.mp4_valid(cand, ff, fp), "invalid mp4"
                print(f"[s{idx:02d}] DONE try{attempt} {vid.probe_resolution(cand, ff, fp)} in {time.time()-t0:.0f}s", flush=True)
            sc = _score_candidate(cand, s, qc, ff)
            rec = {"shot": idx, "attempt": attempt, "seed": seed, "clip": str(cand), **sc}
            tries.append(rec)
            ident = sc["identity"]
            print(
                f"[s{idx:02d}] QC try{attempt}: ArcFace mean={ident.get('mean')} min={ident.get('min')} per={ident.get('per_frame')} | "
                f"VLM={sc['vlm'].get('overall_score')} pass={sc['vlm'].get('passed')} | ASR ok={sc['asr_ok']} ratio={sc['asr'].get('match_ratio')} "
                f"spoken='{sc['asr'].get('spoken_text')}'",
                flush=True,
            )
            good_identity = float(ident.get("mean") or 0.0) >= IDENTITY_REROLL_BELOW
            if sc["asr_ok"] and good_identity and bool(sc["vlm"].get("passed", True)):
                break
            if attempt + 1 >= MAX_TRIES and sc["asr_ok"] and any(t["asr_ok"] for t in tries):
                break
        pool = [t for t in tries if t["asr_ok"] and bool(t["vlm"].get("passed", True))] or [t for t in tries if t["asr_ok"]] or tries
        best = max(pool, key=lambda t: (float(t["identity"].get("mean") or 0.0), float(t["identity"].get("min") or 0.0)))
        shutil.copy2(best["clip"], out_raw)
        best["candidates"] = [{"attempt": t["attempt"], "mean": t["identity"].get("mean"), "asr_ok": t["asr_ok"]} for t in tries]
        meta_file.write_text(json.dumps(best, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[s{idx:02d}] PICKED try{best['attempt']} ArcFace mean={best['identity'].get('mean')} from {best['candidates']}", flush=True)
        results.append(best)
    (FILM_DIR / "gen_qc_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    means = [float(r["identity"].get("mean") or 0.0) for r in results]
    print(f"[IDENTITY SUMMARY] per-shot={means} avg={sum(means)/len(means):.4f} (prev film baseline avg=0.7881)", flush=True)
    return results


def _mix_vo_into_segment(ff: str, fp: str, seg: Path, vo: Path, *, at: float, native_gain: float, out: Path) -> None:
    """把妈妈的微信语音（手机听筒滤波）按偏移混进本镜音轨，原生环境声按增益保留。"""
    phone = vid.VOICE_SPACE_FILTERS.get("phone_call", "highpass=f=320,lowpass=f=3100")
    dur = float(vid.probe_duration(seg, ff, fp) or 5.88)
    ms = int(round(at * 1000))
    fc = (
        f"[0:a]volume={native_gain:.2f}[nat];"
        f"[1:a]aresample=48000,{phone},volume=1.35,adelay={ms}|{ms},apad[vo];"
        f"[nat][vo]amix=inputs=2:normalize=0:duration=first,atrim=0:{dur:.3f}[a]"
    )
    vid.run([
        ff, "-y", "-v", "error", "-i", str(seg), "-i", str(vo),
        "-filter_complex", fc, "-map", "0:v:0", "-map", "[a]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-shortest", str(out),
    ])


def master() -> Path:
    api_base, proxy_secret, api_key = prev.load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    vo_files = synth_mom_vo()
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    w_out, h_out = 768, 1344
    segments: list[str] = []
    durations: list[float] = []
    subs: list[tuple[float, float, str]] = []
    overlays: list[tuple[float, float, str]] = []
    outro = None
    cur_t = 0.0
    for s in SHOTS:
        idx = s["idx"]
        src = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        seg = WORK_DIR / f"seg_{idx:02d}.mp4"
        vid.normalize_clip(ff, src, seg, w_out, h_out, 30, crf=16, preset="medium", threads=6)
        dur = float(vid.probe_duration(seg, ff, fp) or 5.88)
        if s["kind"] == "speak":
            asr_res = audio_sync.asr_audit_clip(ff, seg, s["line"], api_key=api_key, api_base=api_base, proxy_secret=proxy_secret, model="gemini-flash-latest")
            print(f"[MASTER ASR s{idx:02d}] ratio={asr_res.get('match_ratio')} accent={asr_res.get('accent_issues')} spoken='{asr_res.get('spoken_text')}'", flush=True)
            aligned = audio_sync.align_clauses_to_audio(ff, seg, dur, expected_line=s["line"], asr_result=asr_res, offset=cur_t)
            if aligned:
                subs.extend([(a, b, t.strip().rstrip("，,。.")) for a, b, t in aligned])
                speech_end = max(b for _, b, _ in aligned) - cur_t
            else:
                st0, en0, _ = audio_sync.detect_speech_window(ff, seg, dur)
                subs.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"].rstrip("，,。.")))
                speech_end = en0
            if s.get("vo") and idx in vo_files:
                vo_d = float(vid.probe_duration(vo_files[idx], ff, fp) or 1.0)
                at = min(max(speech_end + 0.35, 0.5), max(0.5, dur - vo_d - 0.15))
                mixed = WORK_DIR / f"segvo_{idx:02d}.mp4"
                _mix_vo_into_segment(ff, fp, seg, vo_files[idx], at=at, native_gain=1.0, out=mixed)
                seg = mixed
                subs.append((round(cur_t + at, 3), round(cur_t + at + vo_d, 3), f"「{(s.get('vo_sub') or s['vo']).rstrip('。')}」"))
        else:
            vo = vo_files[idx]
            vo_d = float(vid.probe_duration(vo, ff, fp) or 3.0)
            at = 0.6 if vo_d <= dur - 0.9 else max(0.2, dur - vo_d - 0.2)
            asr_sil = audio_sync.asr_audit_clip(ff, seg, "", api_key=api_key, api_base=api_base, proxy_secret=proxy_secret, model="gemini-flash-latest")
            spoken = str(asr_sil.get("spoken_text") or "").strip()
            native_gain = 0.55 if len(spoken) <= 2 else 0.0
            print(f"[MASTER VO s{idx:02d}] mom VO {vo_d:.2f}s @ {at:.2f}s, native spoken='{spoken}' -> native_gain={native_gain}", flush=True)
            mixed = WORK_DIR / f"segvo_{idx:02d}.mp4"
            _mix_vo_into_segment(ff, fp, seg, vo, at=at, native_gain=native_gain, out=mixed)
            seg = mixed
            subs.append((round(cur_t + at, 3), round(cur_t + at + vo_d, 3), f"「{(s.get('vo_sub') or s['vo']).rstrip('。')}」"))
        if s.get("overlay"):
            overlays.append((round(cur_t + 0.3, 3), round(cur_t + dur - 0.2, 3), s["overlay"]))
        if s.get("outro"):
            outro = (round(cur_t + dur - 2.6, 3), round(cur_t + dur, 3), s["outro"])
        segments.append(seg.name)
        durations.append(dur)
        cur_t += dur

    total = sum(durations)
    (FILM_DIR / "subtitle_timeline.json").write_text(
        json.dumps([{"start": a, "end": b, "text": t} for a, b, t in subs], ensure_ascii=False, indent=2), encoding="utf-8",
    )
    ass_name = f"{FILM_SLUG}_{w_out}p.ass"
    ass_path = WORK_DIR / ass_name
    vid.write_ass(
        ass_path, subs, width=w_out, height=h_out, preset="cinema_sub", title_banner="",
        split_sentences=False, highlight_keywords=(), strip_speaker=True, karaoke=False,
        overlays=overlays, outro_badge=outro,
    )
    # 细调 RuleStamp 与 OutroStamp 位置：避开特写镜头人物额头与面部，放在下方衣领安全区上方（绝不遮脸）
    ass_txt = ass_path.read_text(encoding="utf-8")
    ass_txt = ass_txt.replace(
        f",3,14,0,8,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.15))},1",
        f",3,10,0,2,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.275))},1",
    ).replace(
        f",3,14,0,5,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},0,1",
        f",3,10,0,2,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.155))},1",
    )
    ass_path.write_text(ass_txt, encoding="utf-8")
    vid.concat_video(ff, WORK_DIR, segments, "_cat.mp4")
    native_audio = vid.concat_audio(
        ff, WORK_DIR, segments, durations, "_cat_audio.m4a", fp,
        room_tone=True, jcut_sec=0.10, lcut_sec=0.16, lip_sync_flags=[s["kind"] == "speak" for s in SHOTS], normalize_shots=True,
    )
    rt_path = WORK_DIR / "_room_tone.m4a"
    sfx_mod.build_continuous_room_tone(
        ff, rt_path, tone="office_ac", total_sec=total + 2.0,
        scene_segments=[(d, s["scene"]) for d, s in zip(durations, SHOTS)],
    )
    bgm_path = FILM_DIR / "score_mom_voice.mp3"
    if not bgm_path.is_file() or bgm_path.stat().st_size < 16_000:
        bgm_prompt = (
            "Tender heartbreaking contemporary Chinese family film score, intimate solo felt piano with soft warm strings and a gentle cello line, "
            "starting quiet and lonely late at night, building with aching tenderness, a sudden near-silent pause at the shocking reveal, "
            "then swelling with urgent emotion and resolving into a warm hopeful sunrise ending; purely instrumental, no vocals, no drums, lots of headroom for dialogue"
        )
        try:
            res = sfx_mod.generate_lyria_bgm(bgm_prompt, bgm_path, api_key=api_key, model="lyria-3-pro-preview", timeout=150)
            print(f"[BGM] Lyria 3 Pro score {res.get('bytes', 0)//1024}KB", flush=True)
        except Exception as exc:
            print(f"[BGM] Lyria failed ({exc}) -> built-in warm drama synth", flush=True)
            sfx_mod.build_cinematic_bgm(ff, bgm_path, mood="warm_drama", total_sec=total + 6.0)
    bgm_flt = vid.build_emotion_bgm_filter(durations, [s["emotion"] for s in SHOTS], auto_arc=True)
    out_name = f"{FILM_SLUG}_h3_{w_out}p_30fps_story.mp4"
    out_mp4 = vid.finalize(
        ff, WORK_DIR, "_cat.mp4", out_name,
        subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio,
        bgm=str(bgm_path) if bgm_path.is_file() else None, bgm_volume=0.22, native_volume=1.0, duck_bgm=True,
        bgm_emotion_filter=bgm_flt, bgm_vocal_pocket=True, room_tone_audio=str(rt_path), room_tone_volume=0.04,
        fade_out=1.2, video_fade_out=0.7, total=total, crf=16, preset="medium", threads=6,
        loudnorm=True, target_lufs=-15.0, film_finish=False, film_mastering="none", output_fps=30, strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"[VERIFY] ok={ok} errors={errs} warnings={warns}", flush=True)
    assert ok, errs
    final_local = FILM_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / out_name)
    build_sheets(final_local)
    try:
        print(f"MINIO_URL: {prev.upload_minio(final_local)}", flush=True)
    except Exception as exc:
        print(f"[WARN] MinIO upload failed: {exc}", flush=True)
    try:
        reg = push_film_to_studio(final_local, project_slug=FILM_SLUG, episode_slug="ep01",
                                  title=f"第1集：{FILM_TITLE}（768P 剧情版）", project_name=FILM_TITLE, aspect="vertical")
        print(f"STUDIO_SYNCED: {reg.get('episode', {}).get('id')}", flush=True)
    except Exception as exc:
        print(f"[WARN] Studio sync failed: {exc}", flush=True)
    print(f"[MASTER DONE] {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)
    return final_local


def build_sheets(final_mp4: Path) -> None:
    """原照 vs 每镜三帧 的人脸对比表 + 成片 8 帧抽检表。"""
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = WORK_DIR / "_sheets"
    tmp.mkdir(parents=True, exist_ok=True)
    cell = "scale=300:300:force_original_aspect_ratio=increase,crop=300:300"
    ref = tmp / "ref.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(FACE_CROP), "-vf", cell, "-q:v", "2", str(ref)])
    rows = []
    for s in SHOTS:
        idx = s["idx"]
        raw = RAW_DIR / f"shot_{idx:02d}_raw.mp4"
        d = float(vid.probe_duration(raw, ff, fp) or 5.8)
        imgs = [ref]
        for k, fr in enumerate((0.25, 0.55, 0.85)):
            im = tmp / f"s{idx}_{k}.jpg"
            # 768x1344 画面取上部 768x768 人脸区域
            vid.run([ff, "-y", "-v", "error", "-ss", f"{d*fr:.2f}", "-i", str(raw), "-frames:v", "1",
                     "-vf", f"crop=640:640:64:120,{cell}", "-q:v", "2", str(im)])
            imgs.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in imgs for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(row)])
        rows.append(row)
    face_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_face_vs_photo.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "3", str(face_sheet)])
    total = float(vid.probe_duration(final_mp4, ff, fp) or 40.0)
    frames = []
    for k in range(8):
        im = tmp / f"fin_{k}.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{total*(k+0.55)/8:.2f}", "-i", str(final_mp4), "-frames:v", "1", "-vf", "scale=300:-2", "-q:v", "2", str(im)])
        frames.append(im)
    top = tmp / "top.jpg"
    bot = tmp / "bot.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in frames[:4] for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(top)])
    vid.run([ff, "-y", "-v", "error", *[x for p in frames[4:] for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(bot)])
    fin_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_final_check.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(top), "-i", str(bot), "-filter_complex", "vstack=inputs=2", "-q:v", "2", str(fin_sheet)])
    print(f"[SHEETS] {face_sheet} | {fin_sheet}", flush=True)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "preflight"
    if mode == "preflight":
        preflight()
    elif mode == "render":
        sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        render(os.environ.get("FILMKIT_COMFY_URL") or str(sess["comfy_url"]).rstrip("/"))
    elif mode == "master":
        master()
    elif mode == "all":
        preflight()
        sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        render(str(sess["comfy_url"]).rstrip("/"))
        master()
    else:
        raise SystemExit(f"unknown mode {mode}")


if __name__ == "__main__":
    main()
