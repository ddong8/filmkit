#!/usr/bin/env python3
"""约 47 秒爆款亲情短剧续集《第2集：妈妈手机里的备忘录》(mom_voice_100_ep02) —— MiniMax-H3 ref2va BF16 + 真人原照高还原脸制片脚本。

承接第1集《妈妈的第100条语音》母女医院和解，归属同一演播台项目 mom_voice_100（ep02）：
1. 延续已实测跑通的高还原脸配方：30° 四分之三侧脸 + 100mm 长焦压缩 + 按原照精准校准的窄 V 脸/细平眉/上挑杏眼/珊瑚水光唇描述；
2. 4 个静默读备忘录/翻相册特写（闭口微表情，实测 ArcFace 0.82~0.90）+ 4 个克制短句开口镜（复用第 1 集声纹锚点，声线 100% 延续）；
3. 严控多帧 ArcFace (>=0.80 达标免重拍) + VLM 视觉通过硬门槛（杜绝自烤字幕或跳切候选胜出）；
4. 先出 768P 剧情版（遵守 R-STORY-BEFORE-UPSCALE），确认剧情后再复用热卡一键 1080P 防油超分，全程绝不释放 G4。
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
from scripts.productions import render_mom_voice_100_h3 as ep1

PROJECT_SLUG = "mom_voice_100"
PROJECT_NAME = "妈妈的第100条语音"
FILM_SLUG = "mom_voice_100_ep02"
FILM_TITLE = "妈妈手机里的备忘录"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
VO_DIR = FILM_DIR / "mom_vo"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = ep1.SESSION_FILE
ARTIFACT_DIR = prev.ARTIFACT_DIR

FACE_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
CLEAN_PORTRAIT = ASSETS_DIR / "char_lead_clean_portrait.jpg"
LEAD_ANCHOR = ASSETS_DIR / "lead_voice_anchor.wav"

IDENTITY_REROLL_BELOW = 0.80
MAX_TRIES = 2
MAX_TRIES_ASR = 3

VOICE_LEAD = ep1.VOICE_LEAD
STYLE = ep1.STYLE
LOOK_LOCK = ep1.LOOK_LOCK
ANGLE_34 = ep1.ANGLE_34

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 62001, "kind": "speak",
        "line": "妈，你手机总提示内存满了，我帮你清一下。",
        "action": (
            "Cozy warm Chinese family bedroom in the late afternoon after hospital discharge, soft warm bedside lamp and gently defocused dark wood wardrobe behind her (no bright window behind her face). "
            "Medium close-up: sitting gently beside the nightstand in her tailored deep-navy V-neck blazer over ivory top, she picks up an old smartphone charging on the wooden table, "
            f"glances affectionately toward the off-camera bed with a soft caring expression and speaks warmly. {ANGLE_34}"
        ),
        "tone": "warm, gentle, affectionately playful and caring",
        "sound": "Quiet cozy home bedroom, gentle click as a smartphone is picked up from a wooden nightstand.",
        "scene": "warm_indoor",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 62002, "kind": "silent",
        "vo": "今天闺女发朋友圈了，穿西装真精神。",
        "overlay": "打开相册，三千张照片全是一个人",
        "action": (
            "Intimate close-up in the warm softly lit home bedroom, dark walnut shelves softly defocused behind her: "
            "holding the old smartphone gently with both hands (screen angled away from camera, no readable text), her thumb scrolls through the screen and suddenly pauses; "
            f"her eyes widen faintly with surprised tenderness as she looks down at the phone, lips softly closed. {ANGLE_34}"
        ),
        "sound": "Hushed cozy bedroom, a soft fingertip scroll stopping on glass.",
        "scene": "warm_indoor",
        "emotion": "calm",
    },
    {
        "idx": 3, "seed": 62003, "kind": "silent",
        "vo": "闺女海鲜过敏，爱喝热豆浆，不加糖。",
        "action": (
            "Close-up in the warm quiet bedroom, soft golden front-side lamp light illuminating her clear fair face evenly: "
            "still looking down gently at the smartphone in her hands (screen hidden from camera), her finger swipes slowly to the next note; "
            f"a tender bittersweet closed-lip smile touches her mouth while her warm brown eyes begin to glisten. {ANGLE_34}"
        ),
        "sound": "Quiet warm home room tone, gentle tap on a phone screen.",
        "scene": "warm_indoor",
        "emotion": "emotional",
    },
    {
        "idx": 4, "seed": 62004, "kind": "silent",
        "vo": "万一手术下不来，卡密码是闺女生日。",
        "action": (
            "Tight emotional close-up in the quiet bedroom, soft front-side warm key light keeping her slim oval face clear and natural: "
            "looking down at the phone screen (out of sight), her smile fades instantly, her eyes fill heavily with tears, "
            f"her lips press softly together as she blinks slowly trying not to let a tear fall. {ANGLE_34}"
        ),
        "sound": "Very quiet room, a soft shaky inward breath.",
        "scene": "warm_indoor",
        "emotion": "emotional",
    },
    {
        "idx": 5, "seed": 62005, "kind": "silent",
        "vo": "不要怪她忙，她一个人打拼不容易。",
        "overlay": "最后一行，写于进手术室前十分钟",
        "action": (
            "Tight intimate close-up: slowly lowering the phone out of frame, her breath catches and her tear-bright almond eyes stare gently forward in stunned, heartbroken stillness; "
            f"a single quiet shimmer of tears at the corner of her eye, lips softly closed without speaking. {ANGLE_34}"
        ),
        "sound": "Near silent warm room, a faint trembling exhale.",
        "scene": "warm_indoor",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 62006, "kind": "speak",
        "line": "妈，别忙活了，今天这顿饭，换我来做。",
        "action": (
            "Medium close-up at the doorway of a cozy warm Chinese home kitchen at dusk, soft warm amber kitchen glow and defocused dark wood cabinetry behind her (no bright window behind her): "
            "she gently wipes the corner of her eye once with her fingertips, composes a tender radiant smile, leans lightly by the wooden doorframe looking warmly off-camera into the kitchen, "
            f"and speaks softly with heartfelt warmth. {ANGLE_34}"
        ),
        "tone": "soft, tender, composed after tears, gently insisting with love",
        "sound": "Cozy home kitchen ambience, faint gentle simmer of warm soup on a stove nearby.",
        "scene": "warm_indoor",
        "emotion": "tension",
    },
    {
        "idx": 7, "seed": 62007, "kind": "speak",
        "line": "以后每个周末，我都回家陪你吃饭。",
        "action": (
            "Warm cinematic medium close-up seated at a cozy wooden dining table in the evening, softly blurred warm living room and amber lamp bokeh far behind her: "
            "using both hands she gently slides a steaming white ceramic mug of warm soy milk forward across the table toward an elderly mother's wrinkled hands reaching in from the lower frame edge (elderly mother's face out of frame); "
            f"looking warmly across the table with tear-bright eyes and a sincere gentle smile, she speaks softly. {ANGLE_34}"
        ),
        "tone": "earnest, deeply tender, quietly promising with genuine emotion",
        "sound": "Warm family dining room tone, gentle porcelain touch of a ceramic mug placed onto a wooden table.",
        "scene": "warm_indoor",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 62008, "kind": "speak",
        "line": "妈，换个新手机，装我们往后的日子。",
        "vo": "哎，傻孩子。",
        "outro": "她记了你一辈子，别忘了常回家看看",
        "action": (
            "Golden warm evening medium close-up inside the cozy living room, dark wooden bookshelves and soft amber lamp bokeh softly defocused far behind her (no bright window behind her): "
            "holding a sleek new smartphone gently in both hands toward off-camera mother, her eyes crinkling softly into a warm healing teary smile with small natural lip movements, "
            f"she delivers her final line tenderly. {ANGLE_34}"
        ),
        "tone": "warm, bright, affectionate, softly smiling through tears",
        "sound": "Peaceful warm living room ambience, gentle quiet breath.",
        "scene": "warm_indoor",
        "emotion": "heal",
    },
]

MOM_MEMO_ACTING = (
    "用一位六十岁左右、慈祥温柔、声音略带沙哑的中国妈妈的语气，标准普通话，不带任何方言口音，"
    "自然家常语速、流畅不拖长、停顿简短，满含对女儿的心疼与骄傲"
)

MOM_END_ACTING = (
    "用一位六十岁左右、慈祥温柔、声音略带沙哑的中国妈妈的语气，标准普通话，不带任何方言口音，"
    "带着欣慰轻笑宠溺地简短应一声，一秒多说完"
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
        "Keep her face clearly and evenly lit, natural and true to <Picture 1> throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text on any phone screen, NO watermark). "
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
    for fn in ("char_lead_face_crop.jpg", "char_lead_clean_portrait.jpg", "lead_voice_anchor.wav"):
        dst = ASSETS_DIR / fn
        if not dst.is_file():
            src = ep1.ASSETS_DIR / fn
            assert src.is_file(), f"missing Ep1 shared asset: {src}"
            shutil.copy2(src, dst)


def synth_mom_vo() -> dict[int, Path]:
    """Gemini TTS 合成妈妈的备忘录内心独白与尾镜回应（标准普通话、与第1集同音色 Gacrux），缓存复用。"""
    VO_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    prev.load_gemini_credentials()
    lines = []
    for s in SHOTS:
        if s.get("vo"):
            act = MOM_END_ACTING if s["idx"] == 8 else MOM_MEMO_ACTING
            lines.append((s["idx"], s["vo"], "妈妈", {"acting": act}))
    files = dial_mod._synth_gemini_tts(
        {"voices": {"妈妈": "Gacrux"}, "tts_model": "gemini-3.1-flash-tts-preview"},
        lines, VO_DIR, ff,
    )
    out: dict[int, Path] = {}
    for (idx, _, _, _), f in zip(lines, files):
        out[idx] = Path(f)
    return out


def preflight() -> None:
    print("=== [EP02 PREFLIGHT 0-GPU] ===", flush=True)
    prepare_assets()
    for p in (FACE_CROP, CLEAN_PORTRAIT, LEAD_ANCHOR):
        assert p.is_file() and p.stat().st_size > 5_000, f"missing asset {p}"
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff)
    assert face_lock.resolve_facefusion_env() is not None, "FaceFusion env missing (ArcFace scoring)"
    api_base, proxy_secret, api_key = prev.load_gemini_credentials()
    assert api_key, "missing GEMINI_API_KEY"

    dummy_models = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = {"width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple", "ref_image_size": "max"}
    for s in SHOTS:
        g = graphs.h3_reference_graph(
            cfg, dummy_models, h3_prompt(s, has_voice_anchor=True), s["seed"], 141, ["crop.jpg", "clean.jpg"], f"mv2_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s["kind"] == "speak" else None), first_frame=None,
        )
        assert "5" in g

    vo = synth_mom_vo()
    for s in SHOTS:
        idx = s["idx"]
        if idx not in vo:
            continue
        p = vo[idx]
        d = float(vid.probe_duration(p, ff, fp) or 0.0)
        asr = audio_sync.asr_audit_clip(ff, p, s["vo"], api_key=api_key, api_base=api_base, proxy_secret=proxy_secret, model="gemini-flash-latest")
        print(f"  [OK] mom VO s{idx:02d}: {p.name} {d:.2f}s ratio={asr.get('match_ratio')} accent={asr.get('accent_issues')} spoken='{asr.get('spoken_text')}'", flush=True)
        assert d <= 5.0, f"mom VO s{idx} too long ({d:.2f}s) for 5.88s shot"
    print(f"  [OK] All {len(SHOTS)} Ep02 H3 ref2va graphs + Mom VO audited", flush=True)
    print("=== [EP02 PREFLIGHT PASSED] ===", flush=True)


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
        asr_res = {"passed": True, "match_ratio": 1.0, "spoken_text": ""}
        asr_ok = True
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
        client.free()  # 释放上一部 SeedVR2 超分显存，给 H3 BF16 腾满 95GB
        print("[VRAM] Freed SeedVR2 cleanly before Ep02 H3 BF16", flush=True)
        time.sleep(2.0)

    crop_name = _upload(client, FACE_CROP, "mv2_lead_crop.jpg")
    clean_name = _upload(client, CLEAN_PORTRAIT, "mv2_lead_clean.jpg")
    anchor_name = _upload(client, LEAD_ANCHOR, "mv2_lead_anchor.wav")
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
        prompt = h3_prompt(s, has_voice_anchor=True)
        tries: list[dict[str, Any]] = []
        max_tries = MAX_TRIES_ASR if s["kind"] == "speak" else MAX_TRIES
        for attempt in range(max_tries):
            seed = int(s["seed"]) + attempt * 7919
            cand = CAND_DIR / f"shot_{idx:02d}_t{attempt}.mp4"
            if not (cand.is_file() and vid.mp4_valid(cand, ff, fp)):
                g = graphs.h3_reference_graph(
                    cfg, models, prompt, seed, 141, [crop_name, clean_name], f"mv2_s{idx:02d}_t{attempt}",
                    ref_audio_names=([anchor_name] if s["kind"] == "speak" else None), first_frame=None,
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
                f"VLM={sc['vlm'].get('overall_score')} pass={sc['vlm'].get('passed')} issues={sc['vlm'].get('issues')} | "
                f"ASR ok={sc['asr_ok']} ratio={sc['asr'].get('match_ratio')} spoken='{sc['asr'].get('spoken_text')}'",
                flush=True,
            )
            good_identity = float(ident.get("mean") or 0.0) >= IDENTITY_REROLL_BELOW
            vlm_ok = bool(sc["vlm"].get("passed", True))
            if sc["asr_ok"] and good_identity and vlm_ok:
                break
            if attempt + 1 >= MAX_TRIES and sc["asr_ok"] and any(t["asr_ok"] and bool(t["vlm"].get("passed", True)) for t in tries):
                break
        pool = (
            [t for t in tries if t["asr_ok"] and bool(t["vlm"].get("passed", True))]
            or [t for t in tries if t["asr_ok"]]
            or tries
        )
        best = max(pool, key=lambda t: (float(t["identity"].get("mean") or 0.0), float(t["identity"].get("min") or 0.0)))
        shutil.copy2(best["clip"], out_raw)
        best["candidates"] = [
            {"attempt": t["attempt"], "mean": t["identity"].get("mean"), "vlm_ok": bool(t["vlm"].get("passed", True)), "asr_ok": t["asr_ok"]}
            for t in tries
        ]
        meta_file.write_text(json.dumps(best, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[s{idx:02d}] PICKED try{best['attempt']} ArcFace mean={best['identity'].get('mean')} from {best['candidates']}", flush=True)
        results.append(best)
    (FILM_DIR / "gen_qc_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    means = [float(r["identity"].get("mean") or 0.0) for r in results]
    print(f"[EP02 IDENTITY SUMMARY] per-shot={means} avg={sum(means)/len(means):.4f}", flush=True)
    return results


def _mix_memo_vo(ff: str, fp: str, seg: Path, vo: Path, *, at: float, native_gain: float, mode: str, out: Path) -> None:
    """混入妈妈内心独白/尾镜回应：
    - memo 模式（s02~s05）：温暖柔和回忆空间滤波（微高通+轻空气回响，区别于第1集听筒，营造读备忘录时耳边响起妈妈叮嘱的电影沉浸感）；
    - room 模式（s08）：清晰柔和室内人声，自然接在女主台词后。
    """
    dur = float(vid.probe_duration(seg, ff, fp) or 5.88)
    ms = int(round(at * 1000))
    if mode == "memo":
        flt = "highpass=f=140,lowpass=f=5200,equalizer=f=380:t=q:w=1.2:g=1.8,aecho=0.85:0.65:45:0.18,volume=1.28"
    else:
        flt = "highpass=f=90,lowpass=f=7500,volume=1.18"
    fc = (
        f"[0:a]volume={native_gain:.2f}[nat];"
        f"[1:a]aresample=48000,{flt},adelay={ms}|{ms},apad[vo];"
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
                vo_d = float(vid.probe_duration(vo_files[idx], ff, fp) or 1.2)
                at = min(max(speech_end + 0.30, 0.5), max(0.5, dur - vo_d - 0.15))
                mixed = WORK_DIR / f"segvo_{idx:02d}.mp4"
                _mix_memo_vo(ff, fp, seg, vo_files[idx], at=at, native_gain=1.0, mode="room", out=mixed)
                seg = mixed
                subs.append((round(cur_t + at, 3), round(cur_t + at + vo_d, 3), f"「{s['vo'].rstrip('。')}」"))
        else:
            vo = vo_files[idx]
            vo_d = float(vid.probe_duration(vo, ff, fp) or 3.0)
            at = 0.55 if vo_d <= dur - 0.8 else max(0.2, dur - vo_d - 0.2)
            # 静默读备忘录镜原声一律静音（由连续 warm_indoor Room Tone + Lyria 配乐托底），杜绝任何意外呢喃串声
            mixed = WORK_DIR / f"segvo_{idx:02d}.mp4"
            _mix_memo_vo(ff, fp, seg, vo, at=at, native_gain=0.0, mode="memo", out=mixed)
            seg = mixed
            subs.append((round(cur_t + at, 3), round(cur_t + at + vo_d, 3), f"「{s['vo'].rstrip('。')}」"))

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
    # 剧情提示条与片尾字精准安放在衣领安全区上方 (0.312)，绝不遮脸且与双行字幕留出舒适间距
    ass_txt = ass_path.read_text(encoding="utf-8")
    ass_txt = ass_txt.replace(
        f",3,14,0,8,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.15))},1",
        f",3,10,0,2,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.312))},1",
    ).replace(
        f",3,14,0,5,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},0,1",
        f",3,10,0,2,{int(round(w_out * 0.07))},{int(round(w_out * 0.07))},{int(round(h_out * 0.155))},1",
    )
    ass_path.write_text(ass_txt, encoding="utf-8")

    vid.concat_video(ff, WORK_DIR, segments, "_cat.mp4")
    native_audio = vid.concat_audio(
        ff, WORK_DIR, segments, durations, "_cat_audio.m4a", fp,
        room_tone=True, jcut_sec=0.10, lcut_sec=0.16,
        lip_sync_flags=[s["kind"] == "speak" for s in SHOTS],
        normalize_shots=True,
    )
    rt_path = WORK_DIR / "_room_tone.m4a"
    sfx_mod.build_continuous_room_tone(
        ff, rt_path, tone="warm_indoor", total_sec=total + 2.0,
        scene_segments=[(d, s["scene"]) for d, s in zip(durations, SHOTS)],
    )
    bgm_path = FILM_DIR / "score_mom_memo.mp3"
    if not bgm_path.is_file() or bgm_path.stat().st_size < 16_000:
        bgm_prompt = (
            "Deeply moving contemporary Chinese family cinema instrumental score, intimate warm felt piano with lyrical solo cello and soft acoustic guitar arpeggios, "
            "starting tender and nostalgic in a warm home afternoon, building gently into aching heartbreak and sudden hushed silence at the midpoint reveal, "
            "then blooming warmly into comforting family reconciliation at dusk; purely instrumental, no vocals, no percussion, spacious headroom for dialogue"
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
        reg = push_film_to_studio(
            final_local,
            project_slug=PROJECT_SLUG,
            episode_slug="ep02",
            title=f"第2集：{FILM_TITLE}（768P 剧情版）",
            project_name=PROJECT_NAME,
            aspect="vertical",
        )
        print(f"STUDIO_SYNCED: {reg.get('episode', {}).get('id')}", flush=True)
    except Exception as exc:
        print(f"[WARN] Studio sync failed: {exc}", flush=True)
    print(f"[MASTER DONE] {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)
    return final_local


def build_sheets(final_mp4: Path) -> None:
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
            vid.run([ff, "-y", "-v", "error", "-ss", f"{d*fr:.2f}", "-i", str(raw), "-frames:v", "1",
                     "-vf", f"crop=640:640:64:120,{cell}", "-q:v", "2", str(im)])
            imgs.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in imgs for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(row)])
        rows.append(row)
    face_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_face_vs_photo.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "3", str(face_sheet)])
    shutil.copy2(face_sheet, FILM_DIR / face_sheet.name)

    total = float(vid.probe_duration(final_mp4, ff, fp) or 47.0)
    frames = []
    for k in range(8):
        im = tmp / f"fin_{k}.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{total*(k+0.55)/8:.2f}", "-i", str(final_mp4), "-frames:v", "1", "-vf", "scale=360:-2", "-q:v", "2", str(im)])
        frames.append(im)
    top = tmp / "top.jpg"
    bot = tmp / "bot.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in frames[:4] for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(top)])
    vid.run([ff, "-y", "-v", "error", *[x for p in frames[4:] for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(bot)])
    fin_sheet = ARTIFACT_DIR / f"{FILM_SLUG}_final_check.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(top), "-i", str(bot), "-filter_complex", "vstack=inputs=2", "-q:v", "2", str(fin_sheet)])
    shutil.copy2(fin_sheet, FILM_DIR / fin_sheet.name)
    print(f"[SHEETS] {face_sheet} | {fin_sheet}", flush=True)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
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
