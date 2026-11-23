#!/usr/bin/env python3
"""使用本机 ~/.secrets/gemini_api_key 直连官方 nano-banana-pro-preview，
并发生成《周日下午三点的未读语音》4 张锁定角色定妆照 + 33 张明亮实景首帧关键帧，并同步线上演播台。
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

from scripts import render_sunday_3pm_voice_3min as sun

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = sun.LOCAL_SERIES_DIR / "assets"

CHAR_PROMPTS = {
    "char_chen_guifang.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a contemporary realistic mainland Chinese family television drama "
        "(bright sunlit warm afternoon home lighting, CCTV-1 prime-time realism, 85mm cinema lens, ZERO text or watermarks). "
        "Character: Chen Guifang, 68-year-old warm kind mainland Chinese mother living alone, natural silver-grey hair neatly combed back into a tidy low bun, "
        "gentle warm lined face with affectionate crow's feet and bright kind eyes, wearing a soft warm dusty-rose knit cardigan over a light cream small-floral cotton collared shirt "
        "and a clean pale-blue fine-checkered kitchen apron. Standing in a bright sunlit clean modest Chinese home kitchen with warm golden 3pm sunlight streaming through windows behind her. "
        "Medium close-up facing camera with a warm gentle motherly smile, crisp luminous natural skin texture."
    ),
    "char_lu_mingyuan.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a contemporary realistic mainland Chinese urban family television drama "
        "(bright crisp daylight office lighting, CCTV-1 prime-time realism, 85mm cinema lens, ZERO text or watermarks). "
        "Character: Lu Mingyuan, 34-year-old mainland Chinese urban project manager son, neat short black hair, handsome authentic East Asian features with slight work fatigue around eyes, "
        "wearing a tailored light-grey blazer over a crisp dark-navy collared shirt, slim silver wristwatch. Standing near floor-to-ceiling windows of a bright sunlit modern Beijing/Shanghai office. "
        "Medium close-up facing camera with a calm focused realistic expression, luminous natural lighting."
    ),
    "char_wang_xiuqin.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a contemporary realistic mainland Chinese family television drama "
        "(bright sunny afternoon residential daylight, CCTV-1 prime-time realism, 85mm cinema lens, ZERO text or watermarks). "
        "Character: Wang Xiuqin, 62-year-old warm-hearted mainland Chinese neighborhood auntie, softly curled dark-brown chin-length bob hair, expressive lively friendly round face, "
        "wearing a bright warm camel-yellow short zip jacket over a clean cream turtleneck knit top. Standing in a clean bright sunlit Chinese apartment hallway/courtyard. "
        "Medium close-up facing camera with a candid warm caring expression, crisp bright natural daylight."
    ),
    "char_dr_lin.jpg": (
        "Photorealistic 9:16 vertical character reference portrait for a contemporary realistic mainland Chinese family television drama "
        "(bright clean modern hospital morning daylight, CCTV-1 prime-time realism, 85mm cinema lens, ZERO text or watermarks). "
        "Character: Dr. Lin, 38-year-old poised compassionate mainland Chinese female internal medicine doctor, neat dark-brown hair tied in a low ponytail, gentle intelligent eyes, "
        "wearing a spotless bright white medical lab coat over a crisp pale-blue collared shirt with a blank white ID lanyard (NO legible text on badge). "
        "Standing in a bright sunlit clean modern hospital corridor. Medium close-up facing camera with a calm warm professional smile."
    ),
}

CHAR_BY_NAME = {c["name"]: ASSETS_DIR / c["asset"] for c in sun.CHARACTERS_SPEC}

SHOT_VISUALS: dict[tuple[str, int], str] = {
    ("ep01", 1): "Bright sunlit 3:00 PM modest Chinese home kitchen, warm golden autumn sunlight streaming through window. Medium close-up of Chen Guifang (dusty-rose knit cardigan, cream floral shirt, pale-blue checkered apron, silver-grey low bun) wearing thin reading glasses, smiling tenderly while holding her smartphone near her chin pressing the voice button beside a steaming ceramic pot of rock-sugar snow pear soup on the bright clean stove.",
    ("ep01", 2): "Bright modern sunlit high-rise office desk beside floor-to-ceiling windows. Medium close-up of Lu Mingyuan (light-grey blazer over dark-navy shirt) frowning impatiently at his open laptop while glancing down irritably at his buzzing smartphone on the bright white desk, hand moving to dismiss the screen.",
    ("ep01", 3): "Bright sunlit modern office workstation, crisp over-the-shoulder close-up of Lu Mingyuan's hand turning his smartphone face-down beside a laptop and iced coffee cup; a faint blurred glance of stacked green chat bubbles with red notification dots on the phone edge (NO garbled readable text, soft natural depth of field), frustrated tired posture.",
    ("ep01", 4): "Bright sunlit enclosed Chinese apartment balcony at 3:00 PM, golden afternoon sunbeams illuminating neatly hung cured pork strips and potted green plants. Medium close-up of Chen Guifang (dusty-rose cardigan, cream floral shirt, low bun) holding a glistening vacuum-sealed pack of cured pork in one hand and her smartphone in the other, wearing a bittersweet gentle self-reassuring smile.",
    ("ep01", 5): "Bright sunlit modern office beside tall windows. Crisp medium close-up of Lu Mingyuan (light-grey blazer, dark-navy shirt) holding an iced coffee cup on desk while staring stressedly at his smartphone, thumbs aggressively tapping a terse message with an annoyed tight frown.",
    ("ep01", 6): "Bright airy sunlit modest Chinese dining table in warm 3:00 PM afternoon light. Emotional close-up of Chen Guifang (dusty-rose cardigan, reading glasses, silver-grey low bun) looking down at her smartphone screen with a frozen fading smile, gently dabbing a glistening tear from her eye with weathered fingers.",
    ("ep01", 7): "Bright sunlit Chinese home kitchen counter with freshly sliced white snow pears on a clean wooden cutting board. Tense medium close-up of Chen Guifang (dusty-rose cardigan, pale-blue checkered apron) suddenly turning pale with faint cold sweat on her forehead, bracing one hand weakly on the counter while leaning softly toward her smartphone lying beside the pear bowl.",
    ("ep01", 8): "Bright sunlit clean pale-beige kitchen floor tiles. Dramatic low-angle medium shot of pale dizzy Chen Guifang (dusty-rose cardigan, pale-blue apron) slumped weakly down onto the bright sunlit floor beside rolled white snow pears and her dropped smartphone, one trembling hand reaching weakly toward the phone.",
    ("ep01", 9): "Bright sunlit modest Chinese kitchen floor. Urgent medium two-shot: Wang Xiuqin (bright camel-yellow jacket, cream turtleneck, short curly brown bob) kneels swiftly beside pale collapsed Chen Guifang (dusty-rose cardigan, pale-blue apron) cradling her shoulders in alarm while pulling out her phone with panicked urgency.",
    ("ep01", 10): "Bright sunlit Chinese kitchen floor, heartbreaking tight close-up. Pale weak Chen Guifang leaning against worried Wang Xiuqin's camel-yellow sleeve, gripping Wang Xiuqin's wrist tightly with trembling weathered fingers and tear-brimmed pleading eyes; dropped smartphone visible in foreground on sunlit tiles.",
    ("ep01", 11): "Bright sunlit modern office window. Dramatic startled close-up of Lu Mingyuan (light-grey blazer, dark-navy shirt) holding his phone tightly to his ear, face drained of color with wide shocked eyes as he abruptly pushes back from his white desk knocking a pen aside.",

    ("ep02", 1): "Bright clean sunlit modern Chinese hospital corridor in crisp morning daylight. Medium two-shot: Dr. Lin (spotless white lab coat over pale-blue shirt, low ponytail, holding clipboard) speaks calmly and seriously to anxious pale Lu Mingyuan (light-grey blazer, dark-navy shirt) on the right foreground.",
    ("ep02", 2): "Bright clean sunlit hospital corridor. Emotional medium two-shot: Wang Xiuqin (warm camel-yellow jacket, cream turtleneck) with reddened caring eyes presses a plump cream canvas tote bag firmly into stunned Lu Mingyuan's hands, speaking passionately.",
    ("ep02", 3): "Bright clean sunlit hospital corridor outside a large glass ward observation window. Poignant close-up of Lu Mingyuan (light-grey blazer) hugging the cream canvas tote bag tightly against his chest, gazing through the bright glass at his frail mother resting on crisp white bedding inside, eyes suddenly red and swimming with tears.",
    ("ep02", 4): "Bright sunlit hospital corridor pale-blue waiting bench. Intimate medium close-up of Lu Mingyuan seated with the canvas tote bag beside him, looking down in stricken silent regret at his smartphone held in trembling hands.",
    ("ep02", 5): "Bright sunlit 3:00 PM modest Chinese home kitchen (warm memory scene). Tender close-up of Chen Guifang (dusty-rose cardigan, pale-blue checkered apron, silver-grey low bun) smiling affectionately while gently stirring a steaming pot of golden rock-sugar snow pear soup and holding her smartphone close to speak lovingly.",
    ("ep02", 6): "Bright sunlit hospital corridor waiting bench. Deeply moving tight close-up of Lu Mingyuan (light-grey blazer, dark-navy shirt) holding his smartphone tightly against his ear, biting his trembling lip as bright glistening tears stream down his flushed cheeks.",
    ("ep02", 7): "Bright sunlit 3:00 PM modest Chinese dining table (poignant memory scene). Heart-wrenching medium shot of Chen Guifang (dusty-rose cardigan, cream floral shirt) sitting completely alone at a tidy wooden table with only one humble bowl of plain white rice porridge and a tiny saucer of pickles, yet beaming brightly and happily into her held smartphone.",
    ("ep02", 8): "Bright sunlit hospital corridor waiting bench. Devastating medium close-up of Lu Mingyuan sitting with the opened cream canvas tote bag on his lap showing vacuum-sealed cured pork and a clear glass jar of amber pear syrup; he presses one hand over his streaming wet eyes weeping openly in agonized remorse.",
    ("ep02", 9): "Bright sunlit kitchen floor tiles (memory flashback). Devastating tight close-up of pale fragile Chen Guifang lying weakly on her side next to her dropped smartphone on sunlit tiles, eyes wet and pleading softly with pure selfless maternal love.",
    ("ep02", 10): "Bright sunlit hospital corridor waiting bench. Cathartic heartbreaking close-up of Lu Mingyuan hunched forward pressing his smartphone tightly against his forehead with both shaking hands, openly sobbing in overwhelming grief and repentance.",
    ("ep02", 11): "Bright sunlit hospital corridor. Warm medium two-shot: Wang Xiuqin (camel-yellow jacket) stands kindly beside seated tearful Lu Mingyuan, offering him a clean white tissue pack and resting a gentle reassuring hand on his shoulder while gesturing toward the bright open ward door.",

    ("ep03", 1): "Bright luminous morning sunlight flooding a clean white hospital ward. Warm close-up of Chen Guifang propped comfortably against crisp white pillows in light striped hospital pajamas with her dusty-rose cardigan draped softly over her shoulders, looking up toward the ward door with a gentle timid apologetic loving smile.",
    ("ep03", 2): "Bright sunlit clean hospital ward. Deeply touching medium close two-shot: Lu Mingyuan (light-grey blazer, dark-navy shirt) kneels closely beside the sunlit hospital bed, wrapping both hands tenderly around Chen Guifang's thin hand with IV bandage as glistening tears fill his earnest eyes.",
    ("ep03", 3): "Bright sunlit clean hospital ward. Heart-melting tight two-shot: propped gently on white pillows, Chen Guifang reaches out with her free weathered hand to softly wipe a tear from bowed Lu Mingyuan's cheek, smiling radiantly through shimmering loving tears.",
    ("ep03", 4): "Bright sunlit clean hospital ward. Uplifting medium close-up by the bedside: Lu Mingyuan smiles warmly through happy wet eyes as he holds his smartphone cleanly in view for smiling Chen Guifang to see, tapping the screen cheerfully.",
    ("ep03", 5): "Bright sunlit clean hospital ward doorway. Cheerful medium close-up of Dr. Lin (crisp white medical coat over pale-blue shirt, neat low ponytail, holding clipboard) smiling warmly and reassuringly in bright morning daylight.",
    ("ep03", 6): "Bright sunlit clean hospital ward. Radiant sincere close-up of Lu Mingyuan seated beside his mother's bed in his light-grey blazer, gazing warmly toward his mother with clear determined smiling eyes making a heartfelt promise.",
    ("ep03", 7): "Bright morning sunbeams illuminating the crisp white hospital bed. Radiant joyful close-up of Chen Guifang (silver-grey low bun, dusty-rose cardigan over shoulders) beaming with childlike delight and sparkling happy tears as she nods eagerly.",
    ("ep03", 8): "Vibrant golden 3:00 PM Sunday afternoon sunlight flooding the tidy bright home kitchen one month later. Joyful medium shot of Lu Mingyuan wearing his casual dark-navy shirt with his mother's clean pale-blue checkered apron tied over it, cheerfully ladling steaming golden rock-sugar snow pear soup into blue-and-white porcelain bowls and glancing happily over his shoulder.",
    ("ep03", 9): "Vibrant golden 3:00 PM sunlit tidy home dining table. Radiant bright close-up of healthy rosy-cheeked Chen Guifang (warm dusty-rose cardigan over cream floral shirt, silver-grey low bun) sipping steaming snow pear soup from a blue-and-white porcelain bowl and laughing with proud maternal joy.",
    ("ep03", 10): "Vibrant golden 3:00 PM sunlit home dining table with two steaming bowls of pear soup and a simple analog wall clock showing 3:00 in soft background blur. Warm medium two-shot: Lu Mingyuan (casual dark-navy shirt) sits closely with his arm lovingly around smiling Chen Guifang's shoulder looking fondly at her.",
    ("ep03", 11): "Luminous golden 3:00 PM Sunday afternoon sunlight bathing the bright warm home dining room. Iconic symmetrical heartwarming grand finale portrait: Chen Guifang (dusty-rose cardigan, silver-grey low bun) leans her head fondly near Lu Mingyuan's shoulder at the sunlit wooden table with two steaming bowls of pear soup, both beaming warmly with timeless peace and radiant happiness.",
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
        "Generate a photorealistic 9:16 vertical live-action frame for a contemporary realistic mainland Chinese family television drama "
        "(bright luminous natural lighting, CCTV-1 prime-time cinema quality, 85mm cinema lens, sharp facial details, "
        "strictly preserve the EXACT facial identity, age, hairstyle, and clothing from the attached reference portrait(s), "
        "ZERO text overlays, ZERO Chinese/English words on screens/badges/papers, ZERO watermarks).\n\n"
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

    print("=== STEP 1: Generating 4 locked character sheets ===", flush=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = [
            ex.submit(generate_one, key, prompt, [], ASSETS_DIR / fname, fname)
            for fname, prompt in CHAR_PROMPTS.items()
        ]
        for fut in concurrent.futures.as_completed(futs):
            print(" ", fut.result(), flush=True)

    print("=== STEP 2: Generating 33 bright sunlit 9:16 keyframes ===", flush=True)
    jobs = []
    for ep in sun.EPISODES:
        slug = ep["slug"]
        for s in ep["shots"]:
            idx = s["idx"]
            refs = [CHAR_BY_NAME[nm] for nm in s["cast"] if nm in CHAR_BY_NAME]
            out_p = sun.LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{idx:02d}.jpg"
            vis = SHOT_VISUALS[(slug, idx)]
            jobs.append((vis, refs, out_p, f"{slug}_s{idx:02d}"))

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(generate_one, key, vis, refs, out_p, tag) for vis, refs, out_p, tag in jobs]
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            print(f"  [{done}/{len(jobs)}] {fut.result()}", flush=True)

    print(f"=== ALL 37 ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    sun.stage_3min_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
