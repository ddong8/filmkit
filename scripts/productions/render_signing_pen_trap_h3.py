#!/usr/bin/env python3
"""约 47 秒都市高智商商战反杀爆款爽剧《签字笔里的录音》(signing_pen_trap) —— MiniMax-H3 ref2va BF16 + 真人原照高还原脸 + 三人交锋音画制片脚本。

全新题材（彻底跳出苦情/手机哭戏，直击高智商女霸总冷静反杀爆款赛道）：
1. 3 秒强冲突开局：合伙人逼签三百万净身出户协议，冷眼嘲讽；
2. 真三人声场交锋（零二号 AI 换脸穿帮）：
   - 女主（林总）：全程镜头锁定用户原照本人（4 个冷冽闭口压迫感反应特写 + 4 个刀刀见血反杀金句），复用清晰普通话声纹锚点；
   - 背叛合伙人（画外坐对面）：Gemini TTS 男声 Orus（狂妄嘲讽 -> 慌乱破防），带写字楼会议室自然空间声学；
   - 大客户（免提电话）：Gemini TTS 沉稳男声 Algenib + 手机免提滤波，一锤定音宣布永久拉黑合伙人；
3. 延续已实测跑通的高还原脸配方：30° 四分之三侧脸 + 100mm 长焦压缩 + 精准五官描述 + 多帧 ArcFace (>=0.80) & VLM 双门槛选镜；
4. 先出 768P 剧情版（遵守 R-STORY-BEFORE-UPSCALE），确认剧情后再复用在线 G4 一键 1080P 防油超分，全程不释放显卡。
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

PROJECT_SLUG = "signing_pen_trap"
PROJECT_NAME = "签字笔里的录音"
FILM_SLUG = "signing_pen_trap"
FILM_TITLE = "签字笔里的录音"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
VO_DIR = FILM_DIR / "rival_vo"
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

VOICE_LEAD = (
    "cool, poised, razor-sharp 28-year-old mainland Chinese female CEO voice speaking crisp standard Mainland Mandarin "
    "with accurate four tones, icy calm unhurried cadence, subtle lethal confidence, small natural lip movements, zero regional accent, zero announcer stiffness"
)

STYLE = (
    "High-budget prestige modern Chinese corporate thriller cinematography (ARRI Alexa 35, 100mm telephoto prime lens at f/2, creamy shallow depth of field, "
    "eye-level camera), crisp sculptural soft front-side key light illuminating her face clearly and evenly against richly defocused dark architectural wood and deep slate-navy boardroom backdrop "
    "(strictly NO bright windows behind her face), true-to-photo fair clear skin with refined natural texture (no beauty filter, no plastic smoothing, no oily shine), restrained razor-sharp acting"
)

LOOK_LOCK = ep1.LOOK_LOCK
ANGLE_34 = ep1.ANGLE_34

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 73001, "kind": "silent",
        "vo_speaker": "合伙人",
        "vo_voice": "Orus",
        "vo_mode": "boardroom",
        "vo_acting": "用一位三十多岁傲慢轻蔑的商界男合伙人的语气，标准普通话无方言，语速较快紧凑、一口气干脆说完不拖顿",
        "vo": "大客户都归我了，三百万，签字走人吧。",
        "overlay": "创业五年，合伙人联手逼她净身出户",
        "action": (
            "Sleek luxury modern corporate boardroom at dusk, dark walnut paneling and deep slate-navy glass softly defocused far behind her (no bright window behind her). "
            "Tight composed close-up: seated upright in her tailored deep-navy V-neck blazer over ivory top, listening across the conference table with icy stillness, "
            f"her bright almond eyes steady and unreadable without blinking, chin subtly poised, lips softly closed. {ANGLE_34}"
        ),
        "sound": "Quiet tense modern executive boardroom ambience, faint dull thud of a heavy paper folder on walnut wood.",
        "scene": "office_ac",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 73002, "kind": "speak",
        "line": "三百万？我陪你谈的三个亿，你忘得挺快。",
        "action": (
            "Sleek luxury corporate boardroom at dusk, dark walnut walls and distant warm city lights softly defocused far behind her: "
            "medium close-up seated at the dark conference table, she calmly picks up a sleek matte-black metallic fountain pen with her slender right fingers, "
            f"turns it once lightly while looking coolly across the table with razor-sharp composure and speaks unhurriedly. {ANGLE_34}"
        ),
        "tone": "icy calm, cuttingly composed, faintly ironic, unhurried authority",
        "sound": "Quiet executive boardroom acoustics, subtle metallic click of a fountain pen.",
        "scene": "office_ac",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 73003, "kind": "silent",
        "vo_speaker": "合伙人",
        "vo_voice": "Orus",
        "vo_mode": "boardroom",
        "vo_acting": "用傲慢冷笑、居高临下的商界男合伙人的语气，标准普通话无方言，语速偏快干脆、中间不停顿",
        "vo": "商场只认合同，没了我，你大门都进不去。",
        "action": (
            "Intimate high-tension close-up in the sleek dark boardroom, soft front-side key light keeping her fair slim face luminous and clear: "
            "she listens calmly without flinching, her sharp almond eyes gleaming with quiet amusement as the corners of her glossy coral lips lift by just a millimeter into a lethal, knowing closed-lip half-smirk. "
            f"{ANGLE_34}"
        ),
        "sound": "Hushed executive boardroom room tone, soft steady silence.",
        "scene": "office_ac",
        "emotion": "conflict",
    },
    {
        "idx": 4, "seed": 73004, "kind": "speak",
        "line": "巧了，你刚才吃回扣的话，这支笔全录下来了。",
        "action": (
            "Dramatic medium close-up seated at the polished dark walnut conference table against richly defocused slate-navy interior backdrop: "
            "leaning slightly forward with effortless dominance, she holds the sleek matte-black metallic pen upright near her collarbone and clicks the top button gently once with her thumb, "
            f"her clear eyes locked coolly across the table with a calm victorious half-smile as she speaks. {ANGLE_34}"
        ),
        "tone": "cool, crisp, lethally unhurried, delivering a devastating checkmate",
        "sound": "Tense quiet boardroom acoustics, single crisp metallic click of a recording pen button.",
        "scene": "office_ac",
        "emotion": "twist",
    },
    {
        "idx": 5, "seed": 73005, "kind": "silent",
        "vo_speaker": "合伙人",
        "vo_voice": "Orus",
        "vo_mode": "boardroom",
        "vo_acting": "用突然慌乱破防、恼羞成怒的商界男性语气，标准普通话无方言，语速急促紧绷带威胁",
        "vo": "你敢阴我？大客户只认我，你敢动我试试！",
        "overlay": "他以为稳操胜券，却不知大客户已在连线",
        "action": (
            "Tight cinematic close-up in the luxury dark boardroom: with icy queen-like composure, she gently sets the black pen down and raises one subtle eyebrow slightly, "
            f"her gaze unwavering, calm, and utterly unbothered as her lips stay softly closed in silent dominance. {ANGLE_34}"
        ),
        "sound": "Dead quiet tense boardroom, soft deliberate tap as a metal pen rests on walnut.",
        "scene": "office_ac",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 73006, "kind": "speak",
        "line": "大客户刚才回电话了，他们只认我，不认你。",
        "action": (
            "Razor-sharp medium close-up in the sleek boardroom, soft flattering front-side key light illuminating her face cleanly against defocused dark mahogany and navy walls: "
            "she smoothly picks up her sleek smartphone resting on the desk (screen angled away, zero readable text), taps speakerphone calmly with one slender finger, "
            f"and looks straight across the table with cool triumph as she speaks clearly. {ANGLE_34}"
        ),
        "tone": "cool, crisp, effortlessly triumphant, calm finality",
        "sound": "Quiet boardroom acoustics, soft subtle smartphone speaker chime.",
        "scene": "office_ac",
        "emotion": "reveal",
    },
    {
        "idx": 7, "seed": 73007, "kind": "silent",
        "vo_speaker": "大客户",
        "vo_voice": "Algenib",
        "vo_mode": "phone_call",
        "vo_acting": "用一位五十岁沉稳威严、果断干脆的集团男董事长的语气，标准普通话无方言，语速干练利落、四秒内说完",
        "vo": "林总，新合同已发邮箱，那位永久拉黑。",
        "action": (
            "High-fashion cinematic close-up in the sleek boardroom: resting her smartphone calmly on the desk just below frame, "
            "she smoothly slips the matte-black metallic pen neatly into her navy blazer breast pocket, "
            f"her bright clear eyes sparkling with cool quiet triumph and a subtle composed closed-lip smile. {ANGLE_34}"
        ),
        "sound": "Quiet boardroom acoustics, smooth rustle of tailored wool blazer fabric.",
        "scene": "office_ac",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 73008, "kind": "speak",
        "line": "记住，是我成就了你，不是你成就了我。",
        "outro": "清醒的女人，从不靠眼泪赢",
        "action": (
            "Iconic cinematic closing medium close-up standing poised inside a sleek luxury modern executive glass corridor at twilight, "
            "richly defocused deep twilight-navy architecture and soft warm golden city bokeh far behind her (NO bright white windows behind her): "
            "holding a matte deep-navy leather portfolio gracefully against her side, bathed in soft flattering front-side key light keeping her fair slim face glowing and crisp, "
            f"she looks coolly forward with a radiant, fearless, queen-like smile as she delivers the final line. {ANGLE_34}"
        ),
        "tone": "calm, resonant, fearless, effortlessly victorious with cool grace",
        "sound": "Refined quiet modern skyscraper corridor ambience, subtle confident stillness.",
        "scene": "hall_air",
        "emotion": "heal",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    refs = (
        f"<Picture 1> and <Picture 2> show {LOOK_LOCK}. <Picture 1> defines her exact facial bone structure, slim jawline, eyes, eyebrows, nose and lips; "
        "<Picture 2> defines her hair, upper-body proportions and wardrobe. Preserve 100% of her real facial identity in every frame with zero identity drift; "
        "do not widen or round her face, do not thicken her eyebrows."
    )
    if has_voice_anchor and s["kind"] == "speak":
        refs += " The clear poised standard Mandarin young female CEO voice timbre of <Audio 1> is strictly matched for (S1)."
    body = (
        f"integrated_multimodal_description: [Shot 1] {STYLE}. {s['action']} "
        "Keep her face clearly and evenly lit, natural and true to <Picture 1> throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text on any contract or phone screen, NO watermark). "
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
            assert src.is_file(), f"missing shared asset: {src}"
            shutil.copy2(src, dst)


def synth_rival_vo() -> dict[int, Path]:
    """Gemini TTS 合成合伙人（Orus）与大客户（Algenib）4 句标准普通话交锋台词，缓存复用。"""
    VO_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    prev.load_gemini_credentials()
    lines = []
    voices = {}
    for s in SHOTS:
        if s.get("vo"):
            spk = str(s["vo_speaker"])
            voices[spk] = str(s["vo_voice"])
            lines.append((s["idx"], s["vo"], spk, {"acting": s["vo_acting"]}))
    files = dial_mod._synth_gemini_tts(
        {"voices": voices, "tts_model": "gemini-3.1-flash-tts-preview"},
        lines, VO_DIR, ff,
    )
    out: dict[int, Path] = {}
    for (idx, _, _, _), f in zip(lines, files):
        out[idx] = Path(f)
    return out


def preflight() -> None:
    print("=== [SIGNING PEN TRAP PREFLIGHT 0-GPU] ===", flush=True)
    prepare_assets()
    for p in (FACE_CROP, CLEAN_PORTRAIT, LEAD_ANCHOR):
        assert p.is_file() and p.stat().st_size > 5_000, f"missing asset {p}"
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff)
    assert face_lock.resolve_facefusion_env() is not None, "FaceFusion env missing"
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
            cfg, dummy_models, h3_prompt(s, has_voice_anchor=True), s["seed"], 141, ["crop.jpg", "clean.jpg"], f"sp_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s["kind"] == "speak" else None), first_frame=None,
        )
        assert "5" in g

    vo = synth_rival_vo()
    for s in SHOTS:
        idx = s["idx"]
        if idx not in vo:
            continue
        p = vo[idx]
        d = float(vid.probe_duration(p, ff, fp) or 0.0)
        asr = audio_sync.asr_audit_clip(ff, p, s["vo"], api_key=api_key, api_base=api_base, proxy_secret=proxy_secret, model="gemini-flash-latest")
        print(
            f"  [OK] {s['vo_speaker']} VO s{idx:02d} ({s['vo_voice']}): {p.name} {d:.2f}s "
            f"ratio={asr.get('match_ratio')} accent={asr.get('accent_issues')} spoken='{asr.get('spoken_text')}'",
            flush=True,
        )
        assert d <= 5.0, f"VO s{idx} too long ({d:.2f}s) for 5.88s shot"
    print(f"  [OK] All {len(SHOTS)} H3 ref2va graphs + 4 opponent/client VO audited", flush=True)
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
        client.free()
        print("[VRAM] Freed SeedVR2 cleanly before Signing Pen Trap H3 BF16", flush=True)
        time.sleep(2.0)

    crop_name = _upload(client, FACE_CROP, "sp_lead_crop.jpg")
    clean_name = _upload(client, CLEAN_PORTRAIT, "sp_lead_clean.jpg")
    anchor_name = _upload(client, LEAD_ANCHOR, "sp_lead_anchor.wav")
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
                    cfg, models, prompt, seed, 141, [crop_name, clean_name], f"sp_s{idx:02d}_t{attempt}",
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
    print(f"[SIGNING PEN IDENTITY SUMMARY] per-shot={means} avg={sum(means)/len(means):.4f}", flush=True)
    return results


def _mix_scene_vo(ff: str, fp: str, seg: Path, vo: Path, *, at: float, mode: str, out: Path) -> None:
    """混入会议室对面合伙人现场声或免提大客户声（原声置 0 杜绝意外呢喃，靠连续 office_ac Room Tone 与配乐无缝融合）。"""
    dur = float(vid.probe_duration(seg, ff, fp) or 5.88)
    ms = int(round(at * 1000))
    if mode == "phone_call":
        phone = vid.VOICE_SPACE_FILTERS.get("phone_call", "highpass=f=320,lowpass=f=3100")
        flt = f"{phone},volume=1.35"
    else:
        # 会议室对面坐席的真实空间混响：微降极高频 + 短反射，听感就像坐在对面会议桌说话
        flt = "highpass=f=90,lowpass=f=6800,equalizer=f=220:t=q:w=1.2:g=1.5,aecho=0.90:0.55:24:0.12,volume=1.25"
    fc = (
        f"[0:a]volume=0.00[nat];"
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
    vo_files = synth_rival_vo()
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
            else:
                st0, en0, _ = audio_sync.detect_speech_window(ff, seg, dur)
                subs.append((round(cur_t + st0, 3), round(cur_t + en0, 3), s["line"].rstrip("，,。.")))
        else:
            vo = vo_files[idx]
            vo_d = float(vid.probe_duration(vo, ff, fp) or 3.5)
            at = 0.45 if vo_d <= dur - 0.7 else max(0.15, dur - vo_d - 0.15)
            mixed = WORK_DIR / f"segvo_{idx:02d}.mp4"
            _mix_scene_vo(ff, fp, seg, vo, at=at, mode=str(s.get("vo_mode") or "boardroom"), out=mixed)
            seg = mixed
            prefix = "「免提」" if s.get("vo_mode") == "phone_call" else ""
            subs.append((round(cur_t + at, 3), round(cur_t + at + vo_d, 3), f"{prefix}{s['vo'].rstrip('。')}"))

        if s.get("overlay"):
            overlays.append((round(cur_t + 0.25, 3), round(cur_t + dur - 0.2, 3), s["overlay"]))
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
        room_tone=True, jcut_sec=0.10, lcut_sec=0.14,
        lip_sync_flags=[s["kind"] == "speak" for s in SHOTS],
        normalize_shots=True,
    )
    rt_path = WORK_DIR / "_room_tone.m4a"
    sfx_mod.build_continuous_room_tone(
        ff, rt_path, tone="office_ac", total_sec=total + 2.0,
        scene_segments=[(d, s["scene"]) for d, s in zip(durations, SHOTS)],
    )
    bgm_path = FILM_DIR / "score_corporate_thriller.mp3"
    if not bgm_path.is_file() or bgm_path.stat().st_size < 16_000:
        bgm_prompt = (
            "Sleek high-stakes modern corporate thriller cinema instrumental score, Succession-inspired tense pizzicato strings and deep rhythmic cello ostinato "
            "with subtle dark piano chords, starting taut and coolly confrontational, building sharp suspense, hitting a brief dramatic pause at the twist, "
            "then erupting into a stylish victorious confident orchestral finale; purely instrumental, no vocals, high dynamic headroom for crisp dialogue"
        )
        ok_lyria = False
        for lm in ("lyria-3-pro-preview", "lyria-3-clip-preview"):
            try:
                res = sfx_mod.generate_lyria_bgm(bgm_prompt, bgm_path, api_key=api_key, model=lm, timeout=150)
                print(f"[BGM] Google Lyria ({lm}) thriller score {res.get('bytes', 0)//1024}KB", flush=True)
                ok_lyria = True
                break
            except Exception as exc:
                print(f"[BGM] Lyria {lm} failed ({exc})", flush=True)
        if not ok_lyria:
            sfx_mod.build_cinematic_bgm(ff, bgm_path, mood="suspense", total_sec=total + 6.0)

    bgm_flt = vid.build_emotion_bgm_filter(durations, [s["emotion"] for s in SHOTS], auto_arc=True)
    out_name = f"{FILM_SLUG}_h3_{w_out}p_30fps_story.mp4"
    out_mp4 = vid.finalize(
        ff, WORK_DIR, "_cat.mp4", out_name,
        subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio,
        bgm=str(bgm_path) if bgm_path.is_file() else None, bgm_volume=0.23, native_volume=1.0, duck_bgm=True,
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
            episode_slug="ep01",
            title=f"第1集：{FILM_TITLE}（768P 剧情版）",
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
