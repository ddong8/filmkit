#!/usr/bin/env python3
"""使用本机 ~/.secrets/gemini_api_key 并发生成《家宴七大姑轮番催婚，我掏出「相亲供应商招标书」》：
1) 1 张中国普通老小区家庭餐厅母版图 + 3 张严格中国本土普通人骨相的固定角色定妆图
2) 14 张锁定真实中国长相 + 服装 + 中式餐桌家宴环境的 9:16 实拍首帧
3) 拼出角色+首帧目检拼图（供开跑 GPU 前肉眼审核中国化质感与零混血脸）并同步至演播台（0 GPU 消耗）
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

from filmkit import video as vid
from scripts import render_matchmaker_bidding_skit as mb

KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]
ASSETS_DIR = mb.LOCAL_SERIES_DIR / "assets"
SCENE_PLATE_NAME = "scene_cn_dining_room.jpg"

CN_FACE_GUARD = (
    "Candid live-action mainland Chinese slice-of-life photography shot on Sony FX6 35mm/50mm cinema lens, "
    "authentic everyday native mainland Han Chinese ordinary people with natural East Asian bone structure "
    "(monolid or inner-double eyelids, soft flat brow ridge, moderate natural nose bridge, warm yellow-undertone Chinese skin "
    "with real fine pores and natural age lines, everyday unstyled Chinese hair and casual domestic clothes), "
    "strictly NO Eurasian or mixed-race deep-set eyes, NO Korean plastic-surgery V-chin idol face, "
    "NO airbrushed porcelain beauty-filter gloss, NO Western marble mansion, subtle 35mm film grain."
)

ASSET_PROMPTS = {
    SCENE_PLATE_NAME: (
        "Candid photorealistic 9:16 vertical empty room master plate of an authentic everyday mainland Chinese family apartment dining room "
        "(natural overcast-afternoon daylight entering from a balcony glass door on the left, 35mm documentary-cinema lens, ZERO people, ZERO watermarks). "
        "A lived-in ordinary Chinese home dining room: light beige ceramic floor tiles, a solid dark-walnut wooden dining table covered with a transparent PVC protective mat, "
        "set with authentic home-cooked Chinese family lunch dishes (a plate of glossy braised pork belly, stir-fried green broccoli, scrambled eggs with tomatoes, a ceramic soup bowl with ladle, "
        "white porcelain rice bowls, bamboo chopsticks, a plastic tissue box, a stainless-steel insulated water flask, and a plastic bottle of orange soda), "
        "wooden dining chairs around the table, an everyday wooden sideboard against the pale cream wall behind holding an electric rice cooker, tea tins, and a simple traditional Chinese wall calendar and round wall clock. "
        "Authentic lived-in mainland Chinese apartment atmosphere, zero European luxury chandelier or marble."
    ),
    "char_chen_yu.jpg": (
        f"{CN_FACE_GUARD} "
        "Candid waist-up three-quarter portrait of Chen Yu, a 28-year-old ordinary mainland Chinese male office worker: "
        "relatable everyday Han Chinese face with natural monolid-to-inner-double eyelids, gentle flat brow ridge, moderate nose bridge, soft realistic jawline, "
        "real unretouched warm-beige skin with subtle pores, natural slightly messy short black hair, wearing a soft washed slate-blue cotton crewneck sweatshirt. "
        "Seated at the everyday mainland Chinese dining table from the attached room reference, looking politely off-camera with an earnest deadpan calm expression. ZERO text or watermarks."
    ),
    "char_er_gu.jpg": (
        f"{CN_FACE_GUARD} "
        "Candid waist-up three-quarter portrait of Aunt Chen Guilan (二姑), a 53-year-old ordinary mainland Chinese middle-aged auntie: "
        "warm round relatable Han Chinese face with natural inner-double eyelids, realistic laugh lines around eyes and nasolabial folds, subtle natural under-eye fullness, "
        "warm yellow-undertone unretouched skin, chin-length dark chestnut slightly permed short hair, tiny classic gold stud earrings, "
        "wearing an everyday burgundy-red knit cardigan buttoned halfway over a light floral patterned cotton blouse. "
        "Seated at the everyday mainland Chinese dining table from the attached room reference, smiling warmly and chatty. ZERO text or watermarks."
    ),
    "char_mom.jpg": (
        f"{CN_FACE_GUARD} "
        "Candid waist-up three-quarter portrait of Mom Li Xiuzhen (亲妈), a 55-year-old ordinary kind mainland Chinese mother: "
        "authentic everyday Han Chinese middle-aged mother face with natural inner-double eyelids, real fine wrinkles, zero makeup and unretouched warm natural skin, "
        "straight ear-length black hair with a few realistic silver-grey strands tucked naturally behind one ear, "
        "wearing an everyday oatmeal-beige knitted vest over a soft light-grey cotton long-sleeve shirt and a simple pale-blue cotton kitchen apron with a front pocket. "
        "Seated at the everyday mainland Chinese dining table from the attached room reference with a gentle calm half-smile. ZERO text or watermarks."
    ),
}

CHAR_BY_NAME = {c["name"]: ASSETS_DIR / c["asset"] for c in mb.CHARACTERS_SPEC}

SHOT_VISUALS: dict[int, tuple[str, bool]] = {
    1: (
        "Everyday mainland Chinese apartment dining room from the room reference, natural afternoon daylight. "
        "Candid medium over-the-shoulder shot past Chen Yu's blurred slate-blue sweatshirt shoulder in the lower foreground: "
        "Aunt (53yo Chinese woman in burgundy cardigan, short permed dark-brown hair, gold studs) leans warmly forward across the home-cooked dishes, "
        "using bamboo chopsticks to place a piece of braised pork belly toward Chen Yu's white rice bowl with a big teasing nosy auntie grin. ZERO text or watermarks.",
        True,
    ),
    2: (
        "Everyday mainland Chinese apartment dining room from the room reference. "
        "Candid over-the-shoulder shot past Aunt's blurred burgundy sleeve on the foreground edge onto Chen Yu (28yo ordinary Chinese man in washed slate-blue sweatshirt): "
        "he sits calmly with a completely deadpan earnest expression, chopsticks resting neatly on his bowl, placing a neatly stapled stack of white A4 printed papers flat onto the plastic-covered table beside the dishes. ZERO watermarks.",
        True,
    ),
    3: (
        "Everyday mainland Chinese dining table from the room reference with braised pork, broccoli, ceramic bowls, and stainless insulated flask slightly blurred at edges. "
        "High-angle candid close-up insert of Chen Yu's ordinary hand sliding a neatly stapled white A4 printed paper across the clear PVC tablecloth, "
        "featuring ONLY one clean crisp bold black printed Chinese header centered near the top reading 相亲供应商招标书 followed by simple blank ruled score checkboxes/lines (NO tiny illegible body characters), a red ballpoint pen resting right beside the paper. ZERO watermarks.",
        True,
    ),
    4: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid close-up portrait of Aunt (53yo Chinese woman in burgundy cardigan, short permed dark-brown hair, gold studs): "
        "she leans slightly down squinting puzzledly at the white A4 paper on the table, then looks up toward Chen Yu off-camera with a baffled yet amused proud smile, one hand gesturing confidently. ZERO text or watermarks.",
        True,
    ),
    5: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid medium close-up of Chen Yu (28yo ordinary Chinese man in washed slate-blue sweatshirt): "
        "holding an uncapped red ballpoint pen over the white A4 paper on the table, drawing a crisp red X mark on the page while looking up off-camera with an utterly solemn deadpan procurement-officer face. ZERO watermarks.",
        True,
    ),
    6: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid close-up of Mom (55yo ordinary Chinese mother in oatmeal knit vest over grey long-sleeve shirt and pale-blue cotton apron, black bob with grey strands): "
        "seated at the side of the table holding chopsticks with broccoli, suppressing a warm genuine laugh and glancing amusedly off-camera toward Aunt. ZERO text or watermarks.",
        True,
    ),
    7: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid over-the-shoulder shot past Chen Yu's blurred slate-blue shoulder onto Aunt (53yo Chinese woman in burgundy cardigan): "
        "cheeks slightly flushed and defensive, she leans forward eagerly holding up her everyday smartphone (back/side angle, no legible screen text) trying earnestly to show a photo. ZERO text or watermarks.",
        True,
    ),
    8: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Tight candid medium close-up of Chen Yu (28yo ordinary Chinese man in slate-blue sweatshirt): "
        "calmly turning the white A4 document to page two on the plastic-covered dining table, tapping the paper with the butt of his red ballpoint pen while gazing steadily off-camera with sincere businesslike composure. ZERO watermarks.",
        True,
    ),
    9: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Tight candid comedic close-up of Aunt (53yo Chinese woman in burgundy cardigan, short permed dark-brown hair): "
        "frozen mid-bite with her bamboo chopsticks hovering awkwardly in mid-air above her bowl, eyebrows raised and eyes wide in genuine stunned disbelief. ZERO text or watermarks.",
        True,
    ),
    10: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid over-the-shoulder shot past Aunt's blurred burgundy shoulder onto Chen Yu (28yo ordinary Chinese man in slate-blue sweatshirt): "
        "nodding with utmost polite deadpan seriousness, pointing his red ballpoint pen gently down toward the white A4 paper on the table as if explaining a warranty contract. ZERO watermarks.",
        True,
    ),
    11: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid close-up of Aunt (53yo Chinese woman in burgundy cardigan): "
        "completely exasperated and giving up, placing her smartphone face-down onto the dining table while leaning back and waving both hands dismissively with a laughing-angry grimace. ZERO text or watermarks.",
        True,
    ),
    12: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid close-up of Chen Yu (28yo ordinary Chinese man in slate-blue sweatshirt): "
        "a small triumphant relieved smirk curving his lips as he lifts his everyday stainless-steel insulated water flask to take a satisfied sip while his other hand starts tidying the A4 papers on the table. ZERO text or watermarks.",
        True,
    ),
    13: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Candid medium two-shot across the wooden dining table: Mom (55yo ordinary Chinese mother in oatmeal knit vest and pale-blue cotton apron) sits calmly beside the home-cooked dishes, "
        "her ceramic soup spoon resting in her bowl as she decisively slaps two crisp folded red Chinese 100-yuan paper banknotes flat onto the white A4 document on the table, looking steadily across at Chen Yu with unruffled maternal authority; Chen Yu's surprised edge enters frame on the side. ZERO watermarks.",
        True,
    ),
    14: (
        "Everyday mainland Chinese dining room from the room reference. "
        "Comedic tight candid two-shot close-up: Chen Yu (28yo ordinary Chinese man in slate-blue sweatshirt) is frozen mid-sip holding his stainless-steel insulated flask near his mouth, cheeks puffed slightly and eyes staring down wide in sheer comedic shock at the two red banknotes resting on his A4 paper; "
        "next to him at the table, Mom (55yo Chinese mother in oatmeal knit vest and pale-blue cotton apron) holds her soup bowl calmly with a serene sly half-smile delivering the final knockout line. ZERO watermarks.",
        True,
    ),
}


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str, *, allow_cn_title: bool = False) -> str:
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
    text_rule = (
        "Render ONLY the clean black printed Chinese title 「相亲供应商招标书」 on the paper header, ZERO watermarks or subtitle overlays."
        if allow_cn_title
        else "ZERO text overlays, ZERO legible words on screens/papers, ZERO watermarks."
    )
    full_prompt = (
        f"Generate a candid photorealistic 9:16 vertical live-action film frame. {CN_FACE_GUARD} "
        "Strictly preserve the EXACT ordinary mainland Chinese facial identity, hairstyle, age, and everyday clothing from the attached character portrait(s), "
        "and keep the EXACT same mainland Chinese apartment dining room layout, clear-plastic-covered dark wood table, and home-cooked dishes when the room reference is attached. "
        f"{text_rule}\n\n" + prompt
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


def build_contact_sheets() -> tuple[Path, Path]:
    """生成 4 张主资产拼图 + 14 镜分镜拼图，供开跑 GPU 前肉眼审核中国化人物长相与画面连贯性。"""
    ff = vid.find_ffmpeg(None)
    cast_imgs = [
        ASSETS_DIR / SCENE_PLATE_NAME,
        ASSETS_DIR / "char_chen_yu.jpg",
        ASSETS_DIR / "char_er_gu.jpg",
        ASSETS_DIR / "char_mom.jpg",
    ]
    cast_sheet = mb.ARTIFACT_DIR / f"{mb.SERIES_SLUG}_cast_and_scene_sheet.jpg"
    args = [ff, "-y", "-v", "error"]
    for p in cast_imgs:
        args += ["-i", str(p)]
    args += [
        "-filter_complex",
        "[0:v]scale=360:640[v0];[1:v]scale=360:640[v1];[2:v]scale=360:640[v2];[3:v]scale=360:640[v3];"
        "[v0][v1][v2][v3]hstack=inputs=4[out]",
        "-map", "[out]", "-q:v", "3", str(cast_sheet),
    ]
    vid.run(args)

    kf_dir = mb.LOCAL_SERIES_DIR / mb.EP_SLUG / "keyframes"
    kf_imgs = [kf_dir / f"shot_{i:02d}.jpg" for i in range(1, 15)]
    board_sheet = mb.ARTIFACT_DIR / f"{mb.SERIES_SLUG}_14shots_storyboard_sheet.jpg"
    args2 = [ff, "-y", "-v", "error"]
    for p in kf_imgs:
        args2 += ["-i", str(p)]
    # 7列 x 2行 = 14 镜总览
    fc_parts = [f"[{i}:v]scale=270:480[s{i}]" for i in range(14)]
    row1 = "".join(f"[s{i}]" for i in range(7)) + "hstack=inputs=7[r1]"
    row2 = "".join(f"[s{i}]" for i in range(7, 14)) + "hstack=inputs=7[r2]"
    fc = ";".join(fc_parts + [row1, row2, "[r1][r2]vstack=inputs=2[out]"])
    args2 += ["-filter_complex", fc, "-map", "[out]", "-q:v", "3", str(board_sheet)]
    vid.run(args2)
    return cast_sheet, board_sheet


def main():
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    assert key, f"Missing key in {KEY_FILE}"
    t0 = time.time()

    print("=== STEP 1: Generating Chinese dining room plate + 3 localized Chinese character sheets ===", flush=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    plate_path = ASSETS_DIR / SCENE_PLATE_NAME
    print(" ", generate_one(key, ASSET_PROMPTS[SCENE_PLATE_NAME], [], plate_path, SCENE_PLATE_NAME), flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        futs = [
            ex.submit(generate_one, key, prompt, [plate_path], ASSETS_DIR / fname, fname)
            for fname, prompt in ASSET_PROMPTS.items()
            if fname != SCENE_PLATE_NAME
        ]
        for fut in concurrent.futures.as_completed(futs):
            print(" ", fut.result(), flush=True)

    print("=== STEP 2: Generating 14 localized 9:16 keyframes ===", flush=True)
    jobs = []
    for s in mb.SHOTS:
        idx = s["idx"]
        vis, use_plate = SHOT_VISUALS[idx]
        refs = [CHAR_BY_NAME[nm] for nm in s["cast"] if nm in CHAR_BY_NAME]
        if use_plate and len(refs) < 3:
            refs.append(plate_path)
        out_p = mb.LOCAL_SERIES_DIR / mb.EP_SLUG / "keyframes" / f"shot_{idx:02d}.jpg"
        jobs.append((idx, vis, refs, out_p, f"s{idx:02d}"))

    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = [
            ex.submit(generate_one, key, vis, refs, out_p, tag, allow_cn_title=(idx == 3))
            for idx, vis, refs, out_p, tag in jobs
        ]
        for fut in concurrent.futures.as_completed(futs):
            done += 1
            print(f"  [{done}/{len(jobs)}] {fut.result()}", flush=True)

    cast_sheet, board_sheet = build_contact_sheets()
    print(f"CONTACT_SHEETS: cast={cast_sheet} board={board_sheet}", flush=True)
    print(f"=== ALL 18 ASSETS DONE in {time.time()-t0:.1f}s -> Staging to k3s-nas Studio ===", flush=True)
    mb.stage_to_pod(allow_missing_kf=False)


if __name__ == "__main__":
    main()
