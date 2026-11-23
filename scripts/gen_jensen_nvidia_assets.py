#!/usr/bin/env python3
"""直连本机 ~/.secrets/gemini_api_key (nano-banana-pro-preview)，
并发生成《皮衣归来：我黄仁勋来应聘英伟达新CEO》4 张角色图 + 10 张明亮硅谷喜剧首帧关键帧，并同步演播台。
"""
from __future__ import annotations

import base64
import concurrent.futures
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import render_jensen_nvidia_1min as jmod

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = jmod.LOCAL_SERIES_DIR / "assets"

CHAR_PROMPTS = {
    "char_laohuang.jpg": (
        "Photorealistic 9:16 vertical live-action character portrait for a bright Silicon Valley workplace satire comedy TV show "
        "(crisp sunny California daylight, 85mm cinema lens, pure clean photography without any text overlays or watermarks). "
        "Character: charismatic humorous 63-year-old Taiwanese-American tech founder executive with iconic neatly styled silver-white medium-short hair, "
        "thin dark rectangular eyeglasses, warm mischievous confident smile, wearing a sleek signature black textured motorcycle leather jacket over a plain black crew-neck t-shirt. "
        "Standing in a bright futuristic sunlit green-accented tech company atrium, medium close-up facing camera."
    ),
    "char_harvey.jpg": (
        "Photorealistic 9:16 vertical live-action character portrait for a bright Silicon Valley workplace satire comedy TV show "
        "(crisp sunny California daylight, 85mm cinema lens, pure clean photography without any text overlays or watermarks). "
        "Character: stern old-school 70-year-old Caucasian corporate board chairman with neatly combed silver hair, tortoiseshell eyeglasses, "
        "serious deadpan eyebrows, wearing a tailored charcoal-grey three-piece business suit, crisp white shirt, and dark-navy silk necktie. "
        "Standing in a bright modern glass-walled executive boardroom, medium close-up facing camera."
    ),
    "char_colette.jpg": (
        "Photorealistic 9:16 vertical live-action character portrait for a bright Silicon Valley workplace satire comedy TV show "
        "(crisp sunny California daylight, 85mm cinema lens, pure clean photography without any text overlays or watermarks). "
        "Character: sharp poised 59-year-old Caucasian female corporate CFO and interim CEO with sleek chin-length golden-brown layered hair, "
        "confident wry intelligent smile, wearing a tailored vibrant royal-blue blazer over a crisp ivory silk blouse and understated gold necklace. "
        "Standing in a bright sunlit modern Silicon Valley glass office, medium close-up facing camera."
    ),
    "char_suma.jpg": (
        "Photorealistic 9:16 vertical live-action character portrait for a bright Silicon Valley workplace satire comedy TV show "
        "(crisp sunny California daylight, 85mm cinema lens, pure clean photography without any text overlays or watermarks). "
        "Character: poised graceful 57-year-old Taiwanese-American female rival semiconductor CEO with neat dark-brown shoulder-length straight hair, "
        "small classic pearl stud earrings, warm amused knowing smile, wearing a sharp tailored crimson-red blazer over a black silk top. "
        "Standing in a bright sunny high-rise executive office with modern glass windows, medium close-up facing camera."
    ),
}

CHAR_BY_NAME = {c["name"]: ASSETS_DIR / c["asset"] for c in jmod.CHARACTERS_SPEC}

SHOT_VISUALS: dict[int, str] = {
    1: "Bright sunny California daylight outside a futuristic green-accented glass Silicon Valley tech headquarters entrance lined with colorful floral bouquets on the ground. Medium shot of the charismatic 63-year-old silver-haired founder in his iconic black motorcycle leather jacket striding confidently forward, holding a classic American hot dog with mustard in one hand and a crisp paper resume folder tucked under his other arm, pushing up his sunglasses with a cheeky triumphant grin.",
    2: "Bright airy glass-walled Silicon Valley executive boardroom flooded with California daylight. Deadpan workplace comedy medium two-shot across a sleek white table: on the left, stern 70-year-old silver-haired chairman Harvey (charcoal suit, tortoiseshell glasses) leans over a resume staring in utter shock; on the right, the 63-year-old black-leather-jacket founder sits cheerfully with a hilariously crooked small fake black mustache stuck under his nose.",
    3: "Bright sunlit Silicon Valley boardroom. Hilarious deadpan close-up of the 63-year-old silver-haired founder in his black leather jacket casually peeling off the crooked fake mustache with one hand while pointing earnestly at his paper resume folder on the table with an utterly innocent serious expression.",
    4: "Bright sunlit glass boardroom. Sharp comedy medium two-shot: poised 59-year-old female interim CEO Colette (vibrant royal-blue blazer, ivory blouse) steps up briskly slapping a thick sleek folder with a bright neon-green rising line graph onto the white conference table, arching an eyebrow teasingly toward the seated black-leather-jacket founder on the right.",
    5: "Bright sunlit Silicon Valley boardroom. Dramatic comedic close-up: unzipping his black leather jacket like a magician, the 63-year-old silver-haired founder proudly holds up a gleaming oversized futuristic golden-black GPU circuit board module above the conference table with dazzling keynote swagger.",
    6: "Bright sunlit modern green-accented open engineering office floor filled with cheerful cheering young tech engineers raising hands in excitement. Energetic medium shot of 59-year-old Colette (royal-blue blazer) beaming triumphantly while holding a sleek lime-green megaphone in one hand and fanning crisp bonus envelopes in the other.",
    7: "Bright sunlit modern high-rise rival executive office with sunny California skyline behind tall glass windows. Witty cameo close-up of the poised 57-year-old female rival chip CEO in her signature crimson-red blazer and pearl earrings holding a sleek smartphone in one hand and raising a white ceramic coffee mug playfully toward camera with a delighted amused smile.",
    8: "Bright sunlit Silicon Valley glass boardroom. Comedic flustered close-up of stern 70-year-old chairman Harvey (charcoal suit, tortoiseshell glasses) staring nervously at his smartphone while pulling awkwardly at his necktie collar with faint sweat on his brow, forcing an overly grave expression.",
    9: "Bright sunlit Silicon Valley boardroom. Laugh-out-loud heroic close-up of the 63-year-old silver-haired founder in his black leather jacket taking a bold confident bite out of his American hot dog with the solemn intensity of a tech keynote, pointing playfully forward with a mischievous grin.",
    10: "Bright radiant sunlit green-accented Silicon Valley tech headquarters atrium. Iconic comedic grand finale portrait: in crisp foreground, the 63-year-old black-leather-jacket founder joyfully wears a bright lime-green lanyard intern badge (blank clean card without text) around his neck flashing an enthusiastic big thumbs-up to camera; slightly blurred in bright background, chairman Harvey facepalms hopelessly while Colette shakes her head laughing.",
}


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str) -> str:
    if out_path.is_file() and out_path.stat().st_size > 20_000:
        return f"cached:{tag}"
    parts: list[dict] = []
    for rp in ref_paths[:3]:
        if rp.is_file():
            parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(rp.read_bytes()).decode("ascii")}})
    full_prompt = (
        "Generate a photorealistic 9:16 vertical live-action frame for a bright modern Silicon Valley workplace comedy TV series "
        "(crisp sunny California daylight, 85mm cinema lens, pure clean photography with plain surfaces and without any text overlays, labels, letters, or watermarks, "
        "strictly preserving exact facial features, hair, age, and outfits from the attached character portrait references).\n\n"
        + prompt
    )
    parts.append({"text": full_prompt})

    last_err = ""
    for attempt in range(4):
        model = MODELS[min(attempt, len(MODELS) - 1)]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}}}
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json", "x-goog-api-key": key}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.loads(r.read().decode("utf-8"))
            for cand in resp.get("candidates", []):
                for p in cand.get("content", {}).get("parts", []):
                    inl = p.get("inlineData") or p.get("inline_data")
                    if inl and inl.get("data"):
                        raw = base64.b64decode(inl["data"])
                        if len(raw) > 20_000:
                            out_path.parent.mkdir(parents=True, exist_ok=True)
                            out_path.write_bytes(raw)
                            return f"ok:{tag} ({model}, {len(raw)//1024}KB)"
            last_err = "no inlineData"
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}: {e.read().decode('utf-8', errors='replace')[:200]}"
            time.sleep(2 + attempt * 2)
        except Exception as e:
            last_err = str(e)
            time.sleep(2)
    raise RuntimeError(f"FAILED {tag}: {last_err}")


def main():
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    t0 = time.time()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    print("=== STEP 1: Generating 4 Silicon Valley comedy characters ===", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        for fut in concurrent.futures.as_completed([ex.submit(generate_one, key, p, [], ASSETS_DIR / fn, fn) for fn, p in CHAR_PROMPTS.items()]):
            print(" ", fut.result(), flush=True)

    print("=== STEP 2: Generating 10 sunlit 9:16 comedy keyframes ===", flush=True)
    ep = jmod.EPISODES[0]
    jobs = [
        (SHOT_VISUALS[s["idx"]], [CHAR_BY_NAME[nm] for nm in s["cast"] if nm in CHAR_BY_NAME], jmod.LOCAL_SERIES_DIR / "ep01" / "keyframes" / f"shot_{s['idx']:02d}.jpg", f"s{s['idx']:02d}")
        for s in ep["shots"]
    ]
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
        for fut in concurrent.futures.as_completed([ex.submit(generate_one, key, v, refs, out_p, tag) for v, refs, out_p, tag in jobs]):
            done += 1
            print(f"  [{done}/10] {fut.result()}", flush=True)

    print(f"=== ALL 14 JENSEN ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    jmod.stage_1min_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
