#!/usr/bin/env python3
"""《80号桌的她》(summit_table80) —— 40 秒职场逆袭竖屏爆款微电影（官方 Google Gemini Omni 1.2 Flash 直出）。

架构：
1. render: 通过 k3s-nas deploy/filmkit Pod 直连官方 Google Gemini Omni 1.2 Flash (`reference_to_video`)
   - 8 镜 × 5 秒 ≈ 40 秒（6 句 16 字精炼普通话金句 + 2 镜纯现场声电影呼吸空镜：凌晨巡房、掌声通道登台）
   - 镜 1/5 用去水印 9:16 原照 + 居中五官特写，镜 2/3/4/6/7/8 用去桌牌半身原照 + 居中五官特写，跨镜死锁本人真实骨相与干爽哑光肤质
   - 支持单镜试探/重抽 (`render 1 --force`) 与 3 路并发全量直出 (`render`)
   - 每镜出片后自动生成 4×3 联络质检图 + Gemini Flash ASR 逐字听写质检
2. master: 本机 FFmpeg 规整 720×1280 @ 24fps + ASR 毫秒级字幕对齐（cinema_sub，单行无溢出）+ 连续环境声粘合 + 升级版高光滚落 natural 收口 + -15 LUFS + verify_film + 切 2 段 QA 审片视频 + 上传 Memento MinIO + 同步线上演播台
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline import audio_sync
from filmkit.pipeline.verify import verify as verify_film
from filmkit.studio_sync import push_film_to_studio
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "summit_table80"
SERIES_NAME = "80号桌的她"
EP_SLUG = "ep01"
EP_TITLE = "第1集：80号桌的她"

LOCAL_DIR = ROOT / "films" / SERIES_SLUG
ASSETS_DIR = LOCAL_DIR / "assets"
OUT_DIR = LOCAL_DIR / "clips_omni_r2v"
WORK_DIR = LOCAL_DIR / "_work_omni_24fps"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
KUBECONFIG = Path.home() / ".kube" / "config-nas.yaml"

ORIG_PHOTO = ASSETS_DIR / "char_lead_orig.jpg"
CLEAN_PORTRAIT = ASSETS_DIR / "char_lead_clean_portrait.jpg"
FACE_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"

VOICE_LEAD_DESC = (
    "poised, warm, clear 28-year-old mainland Chinese female hotel general manager voice speaking crisp standard Mainland Mandarin Chinese "
    "with accurate four tones, steady calm conversational cadence, subtle warm strength, zero foreign accent, zero broadcast announcer stiffness"
)

MATTE_CINEMA_STYLE = (
    "Authentic 35mm contemporary Chinese live-action documentary feature film cinematography (ARRI Alexa Mini, 50mm Cooke prime lens), "
    "soft diffused practical indoor and overcast natural lighting with gentle filmic highlight roll-off, "
    "dry matte natural human skin with realistic fine pores and soft true-to-life texture, subtle organic handheld camera breathing"
)

LEAD_ID_DESC = (
    "preserve 100% of her real facial identity, exact bone structure, warm almond eyes, delicate straight nose, natural lips, "
    "sleek shoulder-length chestnut-brown straight bob hair with a subtle light highlight strand near her right jaw, "
    "small gold hoop earrings, fine gold link necklace, and tailored deep-navy V-neck blazer over an ivory camisole"
)


def probe_dims(mp4: Path, ff: str, fp: str | None) -> tuple[int, int]:
    if fp:
        p = subprocess.run(
            [fp, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0:s=x", str(mp4)],
            capture_output=True, text=True,
        )
        if p.returncode == 0 and "x" in p.stdout:
            w, h = p.stdout.strip().splitlines()[0].split("x")
            return int(w), int(h)
    p = subprocess.run([ff, "-i", str(mp4)], capture_output=True, text=True)
    m = re.search(r"Video:.*? (\d{3,4})x(\d{3,4})\b", p.stderr)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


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
            print(f"[cred] fallback local: {exc}", flush=True)
    api_base = (api_base or "https://generativelanguage.googleapis.com").rstrip("/")
    return api_base, proxy_secret, api_key


def build_shots() -> list[dict[str, Any]]:
    orig = ORIG_PHOTO
    clean = CLEAN_PORTRAIT
    crop = FACE_CROP
    return [
        {
            "idx": 1,
            "speaker": "女主",
            "line": "都说角落八十号桌，不是新人，就是凑数的。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Inside a bright modern Chinese hotel general manager summit conference hall under soft diffused ceiling light with softly blurred suited executives seated behind. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her brown conference badge lanyard around her neck. "
                "Seated composed at a clean uncluttered conference table with only her open blank paper notebook and pen in hand (strictly NO table number card, NO nameplate, and NO text signs in foreground), "
                "she blinks naturally, gives a brief calm wry micro-smile as if overhearing quiet doubt from nearby tables, "
                "then lifts her clear steady gaze forward with effortless composure as the camera performs a whisper-slow handheld push-in. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.4 seconds with crisp synchronized lip movement, she says calmly with light wry self-assurance in a {VOICE_LEAD_DESC}: "
                '"都说角落八十号桌，不是新人，就是凑数的。" '
                "Speak EVERY single Chinese character completely and clearly with accurate Mandarin tones. "
                "Only realistic quiet conference hall room ambiance and a soft pen tap on paper. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 2,
            "speaker": "",
            "line": "",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Quiet intimate 2:00 AM documentary tracking medium shot inside a hushed modern warm-wood boutique hotel corridor and quiet front lobby lit by soft recessed architectural wall sconces. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her clean deep-navy V-neck blazer over ivory camisole (without any conference lanyard). "
                "Walking calmly down the serene quiet hallway holding a neat matte-paper room inspection clipboard, she pauses briefly to inspect a guestroom brass door handle and gently straightens a folded linen cloth on a hallway console table with unhurried meticulous dedication. "
                "Completely silent with NO speech, NO dialogue, and NO narration. "
                "Only authentic quiet late-night hotel corridor sound: soft hushed footsteps on carpet, gentle brush of fabric, quiet air-conditioning hum. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 3,
            "speaker": "女主",
            "line": "可没人看见，凌晨两点还在巡房查细节的我。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Intimate medium close-up at 2:00 AM behind the quiet warm-stone reception desk of a refined modern boutique hotel lobby lit by soft diffused warm desk lamps. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her tailored deep-navy V-neck blazer over ivory camisole (without conference lanyard). "
                "Checking one final item on her neat handwritten inspection sheet with a pen, she sets the pen down gently, lifts her quiet earnest eyes toward camera with grounded late-night calm and understated resilience. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.4 seconds with crisp synchronized lip movement, she says quietly and earnestly in a {VOICE_LEAD_DESC}: "
                '"可没人看见，凌晨两点还在巡房查细节的我。" '
                "Speak EVERY single Chinese character completely and clearly with accurate Mandarin tones. "
                "Only realistic hush of a late-night hotel lobby and a soft tap of a pen resting on wood. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 4,
            "speaker": "女主",
            "line": "暴雨夜飞机晚点，一碗热茶暖了满房客人。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Atmospheric medium close-up beneath the sheltered glass entrance canopy of a modern boutique hotel on a rainy night, soft warm diffused lobby doorway light meeting cool evening rain falling outside in the background. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her tailored deep-navy V-neck blazer over ivory camisole (without conference lanyard), a light evening breeze gently brushing her chestnut bob hair. "
                "Cradling a warm steaming matte-stoneware ceramic cup of hot ginger tea naturally in both hands, she glances warmly out toward the wet hotel driveway and looks forward with sincere calm hospitality. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.4 seconds with crisp synchronized lip movement, she says warmly and steadily in a {VOICE_LEAD_DESC}: "
                '"暴雨夜飞机晚点，一碗热茶暖了满房客人。" '
                "Speak EVERY single Chinese character completely and clearly with 100% accurate standard Mandarin tones. "
                "Only realistic steady night rain falling outside a sheltered hotel awning and quiet evening street hush. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 5,
            "speaker": "女主",
            "line": "今年全国口碑第一名，刚好叫到我名字。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Dynamic medium shot back inside the bright packed hotel executives summit conference hall under soft diffused architectural lighting. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her brown conference badge lanyard over her deep-navy V-neck blazer. "
                "Seated at a completely uncluttered wooden conference table with only her dark notebook and pen (strictly NO white nameplate, NO desk sign, and NO printed text anywhere in frame), "
                "softly blurred older suited hotel executives around her suddenly turn their heads toward her in genuine surprise and begin clapping warmly; "
                "she calmly clicks her pen shut, closes her notebook, and rises gracefully from her chair with serene poised dignity and a subtle assured smile. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.4 seconds with crisp synchronized lip movement, she says calmly with quiet triumph in a {VOICE_LEAD_DESC}: "
                '"今年全国口碑第一名，刚好叫到我名字。" '
                "Speak EVERY single Chinese character completely and clearly with 100% accurate standard Mandarin tones (especially kǒu bēi). "
                "Realistic rising wave of warm live conference applause rippling softly beneath her clear voice. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 6,
            "speaker": "",
            "line": "",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Heroic documentary backward-tracking medium shot inside the grand sunlit hotel general manager summit hall under balanced diffused architectural light. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her deep-navy V-neck blazer and brown conference badge lanyard. "
                "Walking calmly and gracefully down the center aisle toward the front stage with poised upright posture and an understated grateful smile, "
                "softly blurred seated hotel executives on both sides applaud warmly and nod toward her with genuine respect. "
                "Completely silent with NO speech, NO dialogue, and NO narration. "
                "Only realistic live auditorium sound: warm steady applause filling the conference hall and crisp measured footsteps. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 7,
            "speaker": "女主",
            "line": "行业拼的从不是资历，是把客人小事放心里。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Poised documentary medium close-up on a refined modern hotel summit auditorium stage under soft diffused front fill light, softly blurred warmly lit audience hall seated in background depth-of-field. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her tailored deep-navy V-neck blazer, fine gold link necklace, and brown conference lanyard. "
                "Holding a sleek matte-black handheld wireless microphone naturally at chest height in her right hand, she looks out across the conference hall with grounded sincerity, calm warmth, and quiet natural authority. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.4 seconds with crisp synchronized lip movement, she delivers clearly and sincerely in a {VOICE_LEAD_DESC}: "
                '"行业拼的从不是资历，是把客人小事放心里。" '
                "Speak EVERY single Chinese character completely and clearly with accurate Mandarin tones. "
                "Clean realistic modern auditorium live voice acoustics and hushed attentive hall presence. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
        {
            "idx": 8,
            "speaker": "女主",
            "line": "座位再偏，只要够亮，走到哪里都是主角。",
            "refs": [clean, crop],
            "prompt": (
                "Format: strictly vertical 9:16 portrait video (720x1280), 5 seconds, 24fps. "
                f"{MATTE_CINEMA_STYLE}. Uplifting 35mm documentary closing medium shot in soft diffused afternoon daylight beside tall floor-to-ceiling windows of a warm natural-wood modern boutique hotel lobby, completely stable scene with a whisper-slow gentle pull-back. "
                f"Feature the EXACT young Chinese woman from the two reference photographs — {LEAD_ID_DESC}, wearing her crisp tailored deep-navy V-neck blazer over ivory camisole and delicate gold link necklace (without any conference lanyard). "
                "Standing calmly with relaxed poised shoulders, she breaks into a completely natural, warm, unhurried, confident smile straight toward the camera. "
                f"Starting promptly around 0.4 seconds and finishing cleanly by 4.3 seconds with crisp synchronized lip movement, she says warmly and confidently in a {VOICE_LEAD_DESC}: "
                '"座位再偏，只要够亮，走到哪里都是主角。" '
                "Speak EVERY single Chinese character completely and clearly with accurate Mandarin tones. "
                "Only peaceful airy daytime boutique hotel lobby room tone and soft natural indoor hush. "
                "Natural matte dry skin texture, authentic 35mm documentary film grain, no background music, no text, no subtitles."
            ),
        },
    ]


def render_one_shot(kube: str, pod: str, shot: dict[str, Any], ff: str, fp: str, force: bool = False) -> dict[str, Any]:
    idx = shot["idx"]
    dst = OUT_DIR / f"shot_{idx:02d}.mp4"
    if not force and dst.is_file() and dst.stat().st_size > 200_000 and vid.mp4_valid(dst, ff, fp):
        dur = vid.probe_duration(dst, ff, fp) or 0.0
        w, h = probe_dims(dst, ff, fp)
        print(f"[s{idx:02d}] CACHED {w}x{h} {dur:.2f}s ({dst.stat().st_size/1024/1024:.2f} MB)", flush=True)
        return {"idx": idx, "cached": True, "width": w, "height": h, "duration": dur, "cost_usd": 0.0}

    pod_dir = f"/tmp/omni_r2v_{SERIES_SLUG}/s{idx:02d}"
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_dir],
        check=True,
    )
    pod_refs: list[str] = []
    for k, lp in enumerate(shot["refs"]):
        rp = f"{pod_dir}/ref_{k}.jpg"
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(lp), f"memento/{pod}:{rp}"],
            check=True,
        )
        pod_refs.append(rp)

    pod_out = f"{pod_dir}/shot_{idx:02d}.mp4"
    py_code = f"""
import base64, json, os, sys, time, urllib.request
from pathlib import Path

base = (os.environ.get('GEMINI_API_BASE') or 'https://generativelanguage.googleapis.com').rstrip('/')
key = os.environ.get('GEMINI_API_KEY') or ''
sec = (os.environ.get('GEMINI_PROXY_SECRET') or '').strip()
hdrs = {{'User-Agent': 'filmkit/1.0', 'Content-Type': 'application/json'}}
if sec:
    hdrs['X-Proxy-Secret'] = sec

inputs = []
for p in {pod_refs!r}:
    inputs.append({{'type': 'image', 'mime_type': 'image/jpeg', 'data': base64.b64encode(Path(p).read_bytes()).decode()}})
inputs.append({{'type': 'text', 'text': {shot['prompt']!r}}})

body = {{
    'model': 'gemini-omni-1.2-flash',
    'input': inputs,
    'generation_config': {{
        'video_config': {{'task': 'reference_to_video'}}
    }},
    'background': True,
}}

last_err = None
for attempt in range(3):
    t0 = time.time()
    try:
        req = urllib.request.Request(f'{{base}}/v1beta/interactions?key={{key}}', data=json.dumps(body).encode(), headers=hdrs, method='POST')
        with urllib.request.urlopen(req, timeout=180) as r:
            d = json.loads(r.read().decode())
        iid = d['id']
        print(f'[s{idx:02d}] CREATED id={{iid[:24]}}.. attempt={{attempt+1}}', flush=True)
        while d.get('status') in ('in_progress', 'queued', 'running', 'pending', None):
            if time.time() - t0 > 240:
                raise RuntimeError('poll timeout 240s')
            time.sleep(4.0)
            greq = urllib.request.Request(f'{{base}}/v1beta/interactions/{{iid}}?key={{key}}', headers={{k:v for k,v in hdrs.items() if k!='Content-Type'}})
            with urllib.request.urlopen(greq, timeout=120) as gr:
                d = json.loads(gr.read().decode())
        if d.get('status') != 'completed':
            err_txt = json.dumps(d.get('error') or d, ensure_ascii=False)[:500]
            if 'content_blocked' in err_txt or 'SAFETY' in err_txt.upper():
                raise ValueError(f"CONTENT_BLOCKED: {{err_txt}}")
            raise RuntimeError(f"status={{d.get('status')}} err={{err_txt}}")
        dst = Path({pod_out!r})
        saved = False
        for st in (d.get('steps') or []):
            for c in (st.get('content') or []):
                if isinstance(c, dict) and c.get('type') == 'video':
                    if c.get('data'):
                        dst.write_bytes(base64.b64decode(c['data']))
                        saved = True
                        break
                    if c.get('uri'):
                        uri = c['uri']
                        dl_url = (base + uri[len('https://generativelanguage.googleapis.com'):]) if uri.startswith('https://generativelanguage.googleapis.com') else uri
                        sep = '&' if '?' in dl_url else '?'
                        if 'key=' not in dl_url:
                            dl_url = f'{{dl_url}}{{sep}}key={{key}}'
                        if 'alt=media' not in dl_url:
                            dl_url += '&alt=media'
                        dreq = urllib.request.Request(dl_url, headers={{k:v for k,v in hdrs.items() if k!='Content-Type'}})
                        with urllib.request.urlopen(dreq, timeout=180) as dr:
                            dst.write_bytes(dr.read())
                        saved = True
                        break
            if saved:
                break
        assert saved and dst.stat().st_size > 100_000, f'no video bytes: {{list(d.keys())}}'
        usage = d.get('usage') or {{}}
        print('USAGE_JSON:' + json.dumps({{'idx': {idx}, 'sec': round(time.time()-t0, 1), 'bytes': dst.stat().st_size, 'usage': usage}}, ensure_ascii=False), flush=True)
        sys.exit(0)
    except ValueError as e:
        print(f'[s{idx:02d}] HARD_BLOCK: {{e}}', flush=True)
        sys.exit(2)
    except Exception as e:
        last_err = e
        print(f'[s{idx:02d}] RETRY {{attempt+1}} ERR: {{e}}', flush=True)
        time.sleep(5.0)
raise RuntimeError(f's{idx:02d} failed after 3 retries: {{last_err}}')
"""
    res = subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", py_code],
        capture_output=True, text=True, timeout=600,
    )
    if res.stdout:
        for ln in res.stdout.splitlines():
            print(ln, flush=True)
    if res.returncode != 0:
        raise RuntimeError(f"s{idx:02d} pod exec failed (rc={res.returncode}):\n{(res.stdout or '')[-500:]}\n{(res.stderr or '')[-500:]}")

    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{pod_out}", str(dst)],
        check=True,
    )
    assert vid.mp4_valid(dst, ff, fp), f"s{idx:02d} invalid mp4"
    dur = vid.probe_duration(dst, ff, fp) or 0.0
    w, h = probe_dims(dst, ff, fp)

    meta: dict[str, Any] = {"idx": idx, "width": w, "height": h, "duration": dur, "cost_usd": 0.0}
    for ln in (res.stdout or "").splitlines():
        if ln.startswith("USAGE_JSON:"):
            u = json.loads(ln[len("USAGE_JSON:"):])
            meta.update(u)
            us = u.get("usage") or {}
            in_tok = int(us.get("total_input_tokens") or 0)
            th_tok = int(us.get("total_thought_tokens") or 0)
            out_tok = int(us.get("total_output_tokens") or 0)
            meta["cost_usd"] = round(in_tok * 1.5 / 1e6 + th_tok * 9.0 / 1e6 + out_tok * 12.0 / 1e6, 4)
    print(f"[s{idx:02d}] LOCAL_OK {w}x{h} {dur:.2f}s {dst.stat().st_size/1024/1024:.2f} MB (~${meta['cost_usd']:.3f})", flush=True)
    return meta


def build_qc_sheets(shots: list[dict[str, Any]], ff: str) -> tuple[Path, Path]:
    tmp = OUT_DIR / "_qc"
    tmp.mkdir(parents=True, exist_ok=True)
    ref_thumb = tmp / "ref_thumb.jpg"
    vid.run([ff, "-y", "-v", "error", "-i", str(FACE_CROP),
             "-vf", "scale=270:480:force_original_aspect_ratio=increase,crop=270:480", "-q:v", "2", str(ref_thumb)])
    strips: list[Path] = []
    for s in shots:
        idx = s["idx"]
        mp4 = OUT_DIR / f"shot_{idx:02d}.mp4"
        f_list = [ref_thumb]
        for k, ts in enumerate((0.6, 2.4, 4.2)):
            fp_jpg = tmp / f"s{idx:02d}_f{k}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts}", "-i", str(mp4),
                     "-frames:v", "1", "-vf", "scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2",
                     "-q:v", "2", str(fp_jpg)])
            f_list.append(fp_jpg)
        row_jpg = tmp / f"s{idx:02d}_row.jpg"
        vid.run([ff, "-y", "-v", "error",
                 *[x for p in f_list for x in ("-i", str(p))],
                 "-filter_complex", "[0][1][2][3]hstack=inputs=4", "-q:v", "2", str(row_jpg)])
        strips.append(row_jpg)

    qc_a = ARTIFACT_DIR / f"{SERIES_SLUG}_omni_qc_s01_s04.jpg"
    qc_b = ARTIFACT_DIR / f"{SERIES_SLUG}_omni_qc_s05_s08.jpg"
    vid.run([ff, "-y", "-v", "error",
             *[x for p in strips[:4] for x in ("-i", str(p))],
             "-filter_complex", "[0][1][2][3]vstack=inputs=4", "-q:v", "2", str(qc_a)])
    vid.run([ff, "-y", "-v", "error",
             *[x for p in strips[4:] for x in ("-i", str(p))],
             "-filter_complex", "[0][1][2][3]vstack=inputs=4", "-q:v", "2", str(qc_b)])
    print(f"QC_SHEETS: {qc_a} | {qc_b}", flush=True)
    return qc_a, qc_b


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


def audit_and_master(shots: list[dict[str, Any]], ff: str, fp: str) -> Path:
    api_base, proxy_secret, api_key = load_gemini_credentials()
    w_out, h_out, fps_out = 720, 1280, 24
    if WORK_DIR.exists():
        shutil.rmtree(WORK_DIR)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    segments: list[str] = []
    durations: list[float] = []
    sub_entries: list[tuple[float, float, str]] = []
    asr_report: list[dict[str, Any]] = []
    cur_t = 0.0

    for s in shots:
        idx = s["idx"]
        src_clip = OUT_DIR / f"shot_{idx:02d}.mp4"
        assert src_clip.is_file() and src_clip.stat().st_size > 200_000, f"missing clip: {src_clip}"
        seg_name = f"seg_{idx:02d}.mp4"
        seg_path = WORK_DIR / seg_name
        vid.normalize_clip(ff, src_clip, seg_path, w_out, h_out, fps_out, crf=16, preset="medium", threads=6)
        dur = float(vid.probe_duration(seg_path, ff, fp) or 5.0)
        segments.append(seg_name)
        durations.append(dur)

        if s["line"]:
            asr_res = audio_sync.asr_audit_clip(
                ff, seg_path, s["line"],
                api_key=api_key, api_base=api_base, proxy_secret=proxy_secret,
                model="gemini-flash-latest",
            )
            asr_report.append({"shot": idx, "dur": round(dur, 3), **asr_res})
            print(
                f"[ASR s{idx:02d}] ratio={asr_res.get('match_ratio')} complete={asr_res.get('complete')} "
                f"accent={asr_res.get('accent_issues')} spoken='{asr_res.get('spoken_text')}'",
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
        else:
            print(f"[AMB s{idx:02d}] silent ambience preserved ({dur:.2f}s)", flush=True)
        cur_t += dur

    (LOCAL_DIR / "asr_audit_omni.json").write_text(json.dumps(asr_report, ensure_ascii=False, indent=2), encoding="utf-8")
    (LOCAL_DIR / "subtitle_timeline_omni.json").write_text(
        json.dumps([{"start": a, "end": b, "text": t} for a, b, t in sub_entries], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    total = sum(durations)
    ass_name = f"{SERIES_SLUG}_omni_24fps.ass"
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
    out_name = f"{SERIES_SLUG}_omni_720p_24fps_story.mp4"
    out_mp4 = vid.finalize(
        ff,
        WORK_DIR,
        "_cat.mp4",
        out_name,
        subtitle_filter=vid.build_ass_filter(ass_name),
        native_audio=native_audio,
        native_volume=1.0,
        fade_out=1.2,
        video_fade_out=0.9,
        total=total,
        crf=16,
        preset="medium",
        threads=6,
        loudnorm=True,
        target_lufs=-15.0,
        film_finish="natural",
        output_fps=fps_out,
        strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    print(f"VERIFY: ok={ok} errors={errs} warnings={warns}", flush=True)
    if not ok:
        raise RuntimeError(f"verify_film failed: {errs}")

    final_local = LOCAL_DIR / out_name
    shutil.copy2(out_mp4, final_local)
    shutil.copy2(out_mp4, ARTIFACT_DIR / out_name)
    print(f"MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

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
            project_slug=SERIES_SLUG,
            episode_slug=EP_SLUG,
            title=EP_TITLE,
            project_name=SERIES_NAME,
            aspect="vertical",
        )
        print(f"STUDIO_SYNCED: {json.dumps(reg, ensure_ascii=False)}", flush=True)
    except Exception as exc:
        print(f"[WARN] Studio sync failed: {exc}", flush=True)
    return final_local


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    shots = build_shots()
    mode = sys.argv[1] if len(sys.argv) > 1 else "render"
    if mode == "render":
        only = {int(x) for x in sys.argv[2:] if x.isdigit()} or None
        force = "--force" in sys.argv[2:]
        target_shots = [s for s in shots if not only or s["idx"] in only]
        kube, pod = base_mod._kube_pod()
        t_all = time.time()
        metas: dict[int, dict[str, Any]] = {}
        with ThreadPoolExecutor(max_workers=3) as ex:
            futs = {ex.submit(render_one_shot, kube, pod, s, ff, fp, force): s["idx"] for s in target_shots}
            for fut in as_completed(futs):
                m = fut.result()
                metas[m["idx"]] = m
        if all((OUT_DIR / f"shot_{s['idx']:02d}.mp4").is_file() for s in shots):
            build_qc_sheets(shots, ff)
        total_cost = round(sum(float(m.get("cost_usd") or 0.0) for m in metas.values()), 3)
        print(f"OMNI_RENDER_DONE ({len(metas)} shots) in {(time.time()-t_all)/60:.1f} min (cost=${total_cost:.3f})", flush=True)
        return 0
    if mode == "qc":
        build_qc_sheets(shots, ff)
        return 0
    if mode == "master":
        audit_and_master(shots, ff, fp)
        return 0
    raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    raise SystemExit(main())
