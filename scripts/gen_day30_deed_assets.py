#!/usr/bin/env python3
"""使用本机 ~/.secrets/gemini_api_key 并发生成《离婚冷静期最后一天，他带新欢来收房，我亮出了真正房本》：
1) 4 张高颜值固定主角定妆卡 + 1 张阳光江景大平层主场景母版图
2) 33 张锁定主角脸型+服装+统一阳光江景客厅的 9:16 首帧关键帧
3) 自动同步上传至 k3s-nas 演播台（0 GPU 消耗）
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

from scripts import render_day30_deed_reversal_3min as d30

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = d30.LOCAL_SERIES_DIR / "assets"

SCENE_PLATE_NAME = "scene_penthouse_living.jpg"

ASSET_PROMPTS = {
    SCENE_PLATE_NAME: (
        "Photorealistic 9:16 vertical empty architectural master plate for a top-tier Shanghai luxury modern television drama "
        "(bright luminous 11:00 AM clear sunny daylight, high-key airy luxury aesthetic, 35mm cinema lens, ZERO people, ZERO text or watermarks). "
        "A spacious radiant high-floor river-view penthouse living room: panoramic floor-to-ceiling windows bathing the room in crisp golden-white noon sunlight overlooking a glistening modern Shanghai river skyline and bright blue sky, "
        "an elegant ivory-cream L-shaped modular sofa, a sleek warm beige travertine marble rectangular coffee table with a minimal white porcelain tea set, pale light-oak chevron wood floor, "
        "a subtle potted white orchid by the window, and warm creamy plaster walls. Exceptionally bright, luminous, clean quiet-luxury color palette."
    ),
    "char_shen_zhiyi.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a top-tier contemporary Shanghai luxury television drama "
        "(bright luminous diffused daylight beauty lighting, Tencent/iQIYI S+ drama quality, 85mm cinema prime lens, ZERO text or watermarks). "
        "Character: Shen Zhiyi, 31-year-old stunning poised mainland Chinese female investment founder, refined harmonious East Asian beauty aesthetic, luminous smooth fair porcelain complexion, "
        "glossy dark-brown softly waved shoulder-length hair neatly tucked behind her left ear revealing delicate small pearl stud earrings, subtle polished natural editorial makeup, "
        "wearing an impeccably tailored quiet-luxury ivory-white silk blazer over a champagne-cream silk camisole. "
        "Standing in a bright sunlit high-floor river-view penthouse living room with airy skyline light behind her. Medium close-up facing camera with a calm coolly confident graceful slight smile."
    ),
    "char_lu_jingchuan.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a top-tier contemporary Shanghai luxury television drama "
        "(bright crisp daylight, Tencent/iQIYI S+ drama quality, 85mm cinema prime lens, ZERO text or watermarks). "
        "Character: Lu Jingchuan, 34-year-old handsome yet arrogant mainland Chinese startup founder, crisp side-parted short black hair, sharp confident jawline, "
        "wearing a tailored dark-navy business suit jacket over a spotless crisp white collared dress shirt with top button unbuttoned and no tie, slim silver steel wristwatch. "
        "Standing in a bright sunlit high-floor modern penthouse living room with floor-to-ceiling windows behind him. Medium close-up facing camera with a slightly smug self-assured expression."
    ),
    "char_lin_weiwei.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a top-tier contemporary Shanghai luxury television drama "
        "(bright luminous daylight beauty lighting, Tencent/iQIYI S+ drama quality, 85mm cinema prime lens, ZERO text or watermarks). "
        "Character: Lin Weiwei, 27-year-old glamorous fashionable mainland Chinese young woman, bright glossy chestnut-brown long wavy hair, delicate vivid makeup, "
        "wearing a chic blush-pink tailored Chanel-style tweed cropped jacket with subtle pearl buttons over a crisp white pleated skirt, small light-beige quilted leather chain shoulder bag. "
        "Standing in a bright sunlit luxury penthouse living room. Medium close-up facing camera with a proud slightly smug smile."
    ),
    "char_zhou_heng.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a top-tier contemporary Shanghai luxury television drama "
        "(bright crisp daylight, Tencent/iQIYI S+ drama quality, 85mm cinema prime lens, ZERO text or watermarks). "
        "Character: Zhou Heng, 39-year-old distinguished poised mainland Chinese senior corporate law partner, neat short black hair, refined thin gold-rimmed eyeglasses, calm intelligent gaze, "
        "wearing an impeccable charcoal-grey tailored three-piece suit over a pale sky-blue dress shirt with a deep navy silk tie, holding a sleek dark-brown leather briefcase. "
        "Standing in a bright sunlit modern luxury marble foyer/living room. Medium close-up facing camera with a steady dignified professional expression."
    ),
}

CHAR_BY_NAME = {c["name"]: ASSETS_DIR / c["asset"] for c in d30.CHARACTERS_SPEC}

SHOT_VISUALS: dict[tuple[str, int], tuple[str, bool]] = {
    # (visual_description, include_living_plate)
    ("ep01", 1): (
        "Radiant sunlit high-floor river-view penthouse living room from the scene reference. Dynamic medium two-shot across the warm beige travertine marble coffee table: Lu Jingchuan (tailored navy suit jacket, crisp white open-collar shirt) leans arrogantly forward slapping a set of brass house keys down onto the bright marble table with a smug mocking sneer, while Lin Weiwei (blush-pink tweed jacket, chestnut long waves) stands smugly beside him holding her beige chain bag.",
        True,
    ),
    ("ep01", 2): (
        "Radiant sunlit penthouse living room from the scene reference. Bright luminous medium two-shot: Lin Weiwei (blush-pink Chanel-style tweed jacket, chestnut wavy hair) hugs Lu Jingchuan's dark-navy arm possessively, lifting her chin with a gloating mocking smile as she surveys the sunny river-view living room.",
        True,
    ),
    ("ep01", 3): (
        "Radiant sunlit penthouse living room from the scene reference. Stunning high-key medium close-up on the ivory-cream sofa: Shen Zhiyi (ivory silk blazer over champagne silk top, glossy dark-brown waves tucked behind one ear, small pearl studs) gracefully holds a delicate white porcelain teacup above its saucer, gazing forward with a cool poised amused smile.",
        True,
    ),
    ("ep01", 4): (
        "Radiant sunlit penthouse living room with bright skyline floor-to-ceiling windows behind. Sharp medium close-up of Lu Jingchuan (navy suit jacket, crisp white open-collar shirt, silver watch) standing arrogantly with hands in trouser pockets, scoffing condescendingly with overconfident smirk.",
        True,
    ),
    ("ep01", 5): (
        "Radiant sunlit penthouse living room. Glossy bright close-up of Lin Weiwei (blush-pink tweed jacket, chestnut long wavy hair, delicate vivid makeup) playfully covering her laughing mouth with slender manicured fingers, eyes sparkling with smug mockery.",
        True,
    ),
    ("ep01", 6): (
        "Radiant sunlit penthouse living room from the scene reference. Crisp poised medium close-up at the beige marble coffee table: Shen Zhiyi (ivory silk blazer, pearl studs) sits elegantly on the cream sofa, calmly sliding a blank crimson hardcover property certificate booklet (NO legible text or letters on cover) out of an ivory leather portfolio across the bright marble table with a serene cool smile.",
        True,
    ),
    ("ep01", 7): (
        "Radiant sunlit penthouse living room. Dramatic bright close-up of Lu Jingchuan (navy suit, white shirt) clutching the opened crimson hardcover certificate booklet (NO legible words) with both hands, jaw tense and eyes snapping wide open in sheer stunned disbelief.",
        True,
    ),
    ("ep01", 8): (
        "Radiant sunlit penthouse living room. Luminous regal close-up of Shen Zhiyi (ivory silk blazer, dark-brown glossy waves, pearl studs) leaning calmly back against the cream sofa cushions with poised folded hands, looking steadily ahead with razor-sharp composure.",
        True,
    ),
    ("ep01", 9): (
        "Radiant sunlit penthouse living room from the scene reference. Sharp medium close-up of Shen Zhiyi (ivory silk blazer) gracefully sliding a crisp cream-colored legal folder accented with a red notary ribbon across the beige travertine coffee table, one manicured fingertip resting coolly on the folder corner (NO readable text).",
        True,
    ),
    ("ep01", 10): (
        "Radiant sunlit penthouse living room. Tense high-key close-up of Lu Jingchuan (navy suit, white shirt) gripping the crimson booklet tightly in slightly trembling hands, eyebrows knitted in flustered defensive bluster as he argues loudly.",
        True,
    ),
    ("ep01", 11): (
        "Radiant sunlit penthouse living room. Bright medium two-shot: Lin Weiwei (blush-pink tweed jacket, chestnut wavy hair) quickly strokes Lu Jingchuan's navy suit lapel with an eager flattering smile while throwing a haughty triumphant glance off-camera.",
        True,
    ),

    ("ep02", 1): (
        "Radiant sunlit penthouse living room. Elegant luminous close-up of Shen Zhiyi (ivory silk blazer, pearl studs) gracefully lifting her left wrist to glance at a refined rose-gold dress watch with a faint knowing smile bathed in bright window light.",
        True,
    ),
    ("ep02", 2): (
        "Bright sunlit luxury penthouse marble foyer with tall cream-and-walnut double entry doors open in crisp noon light. Authoritative medium shot of Zhou Heng (charcoal three-piece suit, sky-blue shirt, deep navy tie, thin gold-rimmed glasses, holding dark-brown leather briefcase) striding calmly into the bright entrance with a polite poised nod.",
        False,
    ),
    ("ep02", 3): (
        "Radiant sunlit penthouse living room. Dramatic bright close-up of Lu Jingchuan (navy suit, white shirt) whipping around toward the foyer in sheer shock, mouth slightly open and eyes wide with stunned recognition.",
        True,
    ),
    ("ep02", 4): (
        "Radiant sunlit penthouse living room from the scene reference. Crisp high-key medium two-shot: Zhou Heng (charcoal three-piece suit, gold-rimmed glasses) stands composedly extending a sleek navy-blue legal dossier (NO text) toward stunned pale Lu Jingchuan (navy suit) on the right.",
        True,
    ),
    ("ep02", 5): (
        "Radiant sunlit penthouse living room. Sharp dignified close-up of Zhou Heng (charcoal three-piece suit, sky-blue shirt, navy tie, gold-rimmed glasses) holding open a crisp official legal document (NO readable text) and speaking with cool unwavering authority.",
        True,
    ),
    ("ep02", 6): (
        "Radiant sunlit penthouse living room. Tense bright medium two-shot: Lin Weiwei (blush-pink tweed jacket, chestnut waves) abruptly pulls her hand away from Lu Jingchuan's arm, spinning to confront him with wide alarmed eyes and panicked disbelief.",
        True,
    ),
    ("ep02", 7): (
        "Radiant sunlit penthouse living room. High-tension luminous close-up of Lu Jingchuan (navy suit, white shirt) with pale face and subtle sheen of sweat at his temple, staring intensely forward in raw shock and trembling humiliation.",
        True,
    ),
    ("ep02", 8): (
        "Radiant sunlit penthouse living room from the scene reference, standing beside the floor-to-ceiling panoramic river windows flooded with glorious bright noon sunlight. Iconic medium close-up of Shen Zhiyi (ivory silk blazer, champagne silk top, pearl studs, glossy dark-brown waves) standing tall backlit by sparkling skyline light, turning serenely with clear dignified composure.",
        True,
    ),
    ("ep02", 9): (
        "Radiant sunlit penthouse living room from the scene reference. Crisp medium close-up of Zhou Heng (charcoal suit, gold-rimmed glasses) placing a second neatly bound crisp white-and-navy risk-veto folder decisively onto the center of the beige travertine coffee table (NO legible text).",
        True,
    ),
    ("ep02", 10): (
        "Radiant sunlit penthouse living room. Dramatic bright medium close-up of Lu Jingchuan (navy suit, white shirt) collapsing weakly onto the edge of the cream sofa, staring down at his lit smartphone gripped in shaking hands with bloodless horrified dread (phone screen angled away, NO readable text).",
        True,
    ),
    ("ep02", 11): (
        "Radiant sunlit penthouse living room. Sharp crisp medium two-shot: Lin Weiwei (blush-pink tweed jacket, white skirt) glares coldly with pure disgust while slinging her light-beige quilted chain bag swiftly over her shoulder, stepping decisively away from slumped pale Lu Jingchuan.",
        True,
    ),

    ("ep03", 1): (
        "Bright sunlit luxury penthouse marble foyer. Crisp dynamic medium shot of Lin Weiwei (blush-pink tweed jacket, white skirt, beige chain shoulder bag, chestnut long waves) pulling open the tall cream-and-walnut front door to storm out, throwing one contemptuous cold glance back over her shoulder.",
        False,
    ),
    ("ep03", 2): (
        "Radiant sunlit penthouse living room. High-key emotional close-up of Lu Jingchuan (navy suit, slightly loosened white collar, reddened desperate eyes) leaning urgently forward across the beige coffee table with panicked remorseful pleading expression.",
        True,
    ),
    ("ep03", 3): (
        "Radiant sunlit penthouse living room from the scene reference. Crisp dramatic medium two-shot: desperate Lu Jingchuan (navy suit) lunges forward reaching toward Shen Zhiyi's sleeve, while graceful Shen Zhiyi (ivory silk blazer) calmly steps half a pace back out of reach with cool untouchable poise.",
        True,
    ),
    ("ep03", 4): (
        "Radiant sunlit penthouse living room with sparkling noon sunbeams from tall river windows. Breathtaking luminous close-up of Shen Zhiyi (ivory silk blazer, pearl studs, smooth porcelain skin) gazing forward with serene crystal-clear detachment and effortless dignity.",
        True,
    ),
    ("ep03", 5): (
        "Radiant sunlit penthouse living room from the scene reference. Refined medium two-shot: Shen Zhiyi (ivory silk blazer) turns calmly toward composed Zhou Heng (charcoal three-piece suit, gold-rimmed glasses) standing respectfully at her side, exchanging a poised silent executive nod.",
        True,
    ),
    ("ep03", 6): (
        "Radiant sunlit penthouse living room from the scene reference. Crisp high-key medium close-up of Zhou Heng (charcoal three-piece suit, gold-rimmed glasses) setting a crisp sealed ivory legal envelope cleanly beside the brass keys on the bright travertine coffee table.",
        True,
    ),
    ("ep03", 7): (
        "Radiant sunlit penthouse living room. Stark bright medium shot of utterly defeated Lu Jingchuan (navy suit, loosened collar) slumped heavily back on the cream sofa, pressing one trembling hand over his brow in hollowed-out devastation.",
        True,
    ),
    ("ep03", 8): (
        "Radiant sunlit penthouse living room bathed in brilliant noon daylight. Empowering luminous close-up of Shen Zhiyi (ivory silk blazer, glossy dark-brown waves, pearl studs) holding her head high with a serene liberated smile, eyes shining with quiet strength.",
        True,
    ),
    ("ep03", 9): (
        "Bright airy sunlit luxury penthouse marble foyer. Uplifting luminous medium two-shot: Zhou Heng (charcoal three-piece suit, gold-rimmed glasses) holds the tall entry door graciously open with a warm respectful smile as Shen Zhiyi (ivory silk blazer, holding structured ivory leather handbag) strides smoothly past into the bright light.",
        False,
    ),
    ("ep03", 10): (
        "Dazzling bright noon sunlight at an upscale modern Shanghai glass-facade riverside plaza with sparkling blue sky and gleaming river skyline blurred softly behind. Radiant medium close-up of Shen Zhiyi (ivory silk blazer, champagne silk top, pearl studs) stepping happily into the sunshine as gentle river breeze lifts her dark-brown waves, holding chic slim sunglasses in one hand with a free joyful smile.",
        False,
    ),
    ("ep03", 11): (
        "Dazzling clear noon sunlight at the modern Shanghai riverside plaza against a radiant blue sky and gleaming waterfront skyline. Iconic triumphant finale close-up of Shen Zhiyi (ivory silk blazer, glossy dark-brown waves, pearl studs) gracefully raising a sleek blank dark-burgundy hardcover certificate booklet near her shoulder (ZERO legible text or characters on booklet), beaming brightly with serene unstoppable confidence.",
        False,
    ),
}


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str) -> str:
    if out_path.is_file() and out_path.stat().st_size > 20_000:
        return f"cached:{tag}"
    parts: list[dict] = []
    for rp in ref_paths[:3]:
        if rp.is_file():
            parts.append({
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(rp.read_bytes()).decode("ascii"),
                }
            })
    full_prompt = (
        "Generate a photorealistic 9:16 vertical live-action frame for a top-tier contemporary Shanghai luxury urban television drama "
        "(bright radiant natural daylight, Tencent/iQIYI S+ drama quality, 85mm cinema prime lens, attractive refined East Asian faces with luminous smooth fair skin, "
        "strictly preserve the EXACT facial identity, hairstyle, and clothing from the attached character portrait(s) and keep the exact penthouse interior layout when a room reference is attached, "
        "ZERO text overlays, ZERO legible Chinese or English words on covers/folders/papers/screens, ZERO watermarks).\n\n"
        + prompt
    )
    parts.append({"text": full_prompt})

    last_err = ""
    for attempt in range(4):
        model = MODELS[min(attempt, len(MODELS) - 1)]
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": "9:16"}},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                resp = json.loads(r.read().decode("utf-8"))
            for cand in resp.get("candidates", []):
                for p in cand.get("content", {}).get("parts", []):
                    inline = p.get("inlineData") or p.get("inline_data")
                    if inline and inline.get("data"):
                        raw = base64.b64decode(inline["data"])
                        if len(raw) > 20_000:
                            out_path.parent.mkdir(parents=True, exist_ok=True)
                            out_path.write_bytes(raw)
                            return f"ok:{tag} ({model}, {len(raw)//1024}KB)"
            last_err = "no inlineData"
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:200]
            last_err = f"HTTP {e.code}: {body}"
            if e.code == 429:
                time.sleep(3 + attempt * 2)
        except Exception as e:
            last_err = str(e)
            time.sleep(2)
    raise RuntimeError(f"FAILED {tag}: {last_err}")


def main():
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    assert key, f"Missing key in {KEY_FILE}"
    t0 = time.time()

    print("=== STEP 1: Generating master sunlit penthouse plate + 4 locked S+ character sheets ===", flush=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    plate_path = ASSETS_DIR / SCENE_PLATE_NAME
    print(" ", generate_one(key, ASSET_PROMPTS[SCENE_PLATE_NAME], [], plate_path, SCENE_PLATE_NAME), flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [
            ex.submit(generate_one, key, prompt, [plate_path], ASSETS_DIR / fname, fname)
            for fname, prompt in ASSET_PROMPTS.items()
            if fname != SCENE_PLATE_NAME
        ]
        for fut in concurrent.futures.as_completed(futs):
            print(" ", fut.result(), flush=True)

    print("=== STEP 2: Generating 33 bright sunlit 9:16 keyframes (locked cast + scene plate) ===", flush=True)
    jobs = []
    for ep in d30.EPISODES:
        slug = ep["slug"]
        for s in ep["shots"]:
            idx = s["idx"]
            vis, use_plate = SHOT_VISUALS[(slug, idx)]
            refs = [CHAR_BY_NAME[nm] for nm in s["cast"] if nm in CHAR_BY_NAME]
            if use_plate and len(refs) < 3:
                refs.append(plate_path)
            out_p = d30.LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{idx:02d}.jpg"
            jobs.append((vis, refs, out_p, f"{slug}_s{idx:02d}"))

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(generate_one, key, vis, refs, out_p, tag) for vis, refs, out_p, tag in jobs]
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            print(f"  [{done}/{len(jobs)}] {fut.result()}", flush=True)

    print(f"=== ALL 38 ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    d30.stage_3min_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
