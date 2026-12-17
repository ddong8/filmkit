#!/usr/bin/env python3
"""《苏东坡黄州打工日记 · 第1集：房梁上的一百五十文》0-GPU 视觉资产生成脚本。

使用本机 ~/.secrets/gemini_api_key 并发生成：
  1) 波次一（母版）：2 张 100% 空无一人的北宋黄州场景空景板 + 1 张 44 岁真实实拍质感苏轼定妆照
  2) 波次二（首帧）：挂载角色定妆图 + 对应场景空景板，并发生成 10 张 9:16 电影级高清首帧关键帧
  3) 生成角色/场景总览图与 10 镜首帧总览图，供肉眼逐帧审图（零水印、零现代物、零AI塑料感）

用法：
  python scripts/gen_su_dongpo_assets.py masters       # 仅生成 2 空景板 + 1 主角定妆
  python scripts/gen_su_dongpo_assets.py keyframes     # 并发生成 10 张首帧 + 拼图
  python scripts/gen_su_dongpo_assets.py all           # 全量生成
  python scripts/gen_su_dongpo_assets.py redo 3 7      # 强制重抽指定镜号（如第3、7镜）
  python scripts/gen_su_dongpo_assets.py redo_master char_su_shi.jpg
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

SERIES_SLUG = "su_dongpo_huangzhou"
EP_SLUG = "ep01"
SERIES_DIR = ROOT / "films" / SERIES_SLUG
ASSETS_DIR = SERIES_DIR / "assets"
KF_DIR = SERIES_DIR / EP_SLUG / "keyframes"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/2a81adfe-b579-4cf9-a5a1-406a47937476")
KEY_FILE = Path.home() / ".secrets" / "gemini_api_key"
MODELS = ["nano-banana-pro-preview", "gemini-3-pro-image", "gemini-3.1-flash-image"]

REALISTIC_SONG_STYLE = (
    "Authentic 35mm live-action Chinese historical feature film still shot on ARRI Alexa Mini LF with 50mm Cooke Panchro lens, "
    "Northern Song Dynasty (1080 AD, Huangzhou along the Yangtze River) grounded documentary realism (like 'The Longest Day in Chang'an' / 'A Dream of Splendor' unglamorous humble rural aesthetic). "
    "Natural unpolished practical daylight and warm oil-lamp/hearth firelight, real human weathered skin pores, fine laugh wrinkles, subtle film grain, authentic rough hemp linen fabric weave, worn dark cedar wood, earthy matte lime-plaster walls. "
    "STRICTLY ZERO beauty filter, ZERO AI smoothness, ZERO glossy plastic skin, ZERO modern objects (no stainless steel, no plastic, no ceramic wall tiles, no chili peppers, no tomatoes, no modern wok), "
    "ZERO ornate Ming/Qing gold embroidery costumes, ZERO watermarks, ZERO Chinese text, ZERO subtitles, ZERO logos."
)

SU_SHI_DESC = (
    "Su Shi (Su Dongpo), the EXACT 44-year-old Northern Song Dynasty Chinese scholar-official from the attached character portrait: "
    "native Han Chinese middle-aged man with a gently rounded dignified face, broad forehead, expressive dark eyebrows, warm perceptive dark eyes with natural crow's feet and subtle humorous endurance, "
    "natural warm-olive weathered skin texture with real pores and faint sun lines, clean-shaven with only very faint natural facial stubble (EXACT face from the character portrait, NO heavy beard); "
    "wearing the exact matte black coarse-gauze Northern Song 'Dongpo jin' soft folded tall scholar cap, "
    "and the exact well-worn faded slate-indigo coarse hemp linen Song-era right-over-left cross-collar straight robe (zhiduo) with plain off-white cotton inner collar edge and simple braided hemp rope tied at the waist."
)

SCENE_LINGAO_DESC = (
    "Completely EMPTY 9:16 vertical establishing master plate of Su Shi's humble Northern Song rented timber room at Lingao Pavilion in Huangzhou (STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
    "aged matte ochre-cream lime-plaster wall and dark smoke-stained cedar roof beams overhead; "
    "hanging from the dark wooden ceiling beam in a neat row are twenty small bundles of ancient oxidized-bronze square-hole Chinese copper coins tied with coarse straw twine; "
    "leaning against the plaster wall in the corner is a slender bamboo forked pole (painting fork / huacha) beside a thick vertical hollowed old bamboo coin tube resting on the swept earthen-brick floor; "
    "a worn dark unpainted cedar writing desk stands near a Song-style vertical wooden lattice window letting in cool pale misty Yangtze morning light, holding a grey stone inkstone, worn bamboo brush, stack of rough hemp-paper ledgers, and a modest clay oil lamp."
)

SCENE_HEARTH_DESC = (
    "Completely EMPTY 9:16 vertical establishing master plate of a humble Northern Song sheltered earthen-hearth kitchen under the eaves of Lingao Pavilion in Huangzhou (STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
    "a rustic hand-plastered grey clay wood-burning stove (tuzao) with an arched firebox mouth holding faint warm glowing charcoal embers and wisps of thin woodsmoke; "
    "resting flat atop the stove is a heavy seasoned matte-black flat-bottomed Song-era cast-iron pan (tiedang) beside a thick rough-hewn cedar wooden pot lid; "
    "on the worn wooden prep table beside the stove sit a scarred wooden chopping block with an aged forged iron cleaver, a matte brown coarse-clay salt jar, a simple pale celadon stoneware rice-wine pitcher, fresh green scallion stalks with roots, and gnarled ginger root; "
    "through the open timber eaves window behind lies the cool misty autumn Yangtze River."
)

MASTER_PROMPTS: dict[str, tuple[str, list[str]]] = {
    "scene_lingao_room.jpg": (SCENE_LINGAO_DESC, []),
    "scene_hearth_kitchen.jpg": (SCENE_HEARTH_DESC, []),
    "char_su_shi.jpg": (
        f"Waist-up grounded 35mm documentary character portrait of {SU_SHI_DESC} "
        "standing calmly inside the humble Lingao Pavilion wooden room from the attached background reference, facing three-quarter front toward camera in soft cool misty window daylight; "
        "gentle composed eyes looking naturally toward lens with subtle self-deprecating warmth, natural unretouched middle-aged skin pores and slight facial asymmetry, authentic humble coarse hemp linen folds, zero studio glamour lighting, zero text.",
        ["scene_lingao_room.jpg"],
    ),
}

# (shot_idx, scene_file_or_None, include_char_ref, prompt_text)
SHOT_SPECS: list[tuple[int, str | None, bool, str]] = [
    (
        1,
        "scene_lingao_room.jpg",
        True,
        f"Slightly low-angle 35mm live-action medium shot inside the humble Lingao Pavilion room from the attached room reference, cool misty morning daylight streaming through the vertical wooden lattice window: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, and faded slate-indigo coarse hemp robe from the character portrait) stands beneath the HIGH dark smoke-stained timber ceiling beam where twenty straw-tied bundles of aged bronze square-hole copper coins hang well above his reach. "
        "CRITICAL PROP DETAIL: There is ONLY ONE bamboo forked pole in the entire room (the corner behind him has ONLY the vertical bamboo coin tube and NO extra spare pole leaning against the wall). "
        "Holding that single long slender bamboo forked pole with BOTH weathered hands along the lower-middle shaft, he reaches the forked tip high up to the ceiling beam to hook down one straw-tied bundle of copper coins, tilting his chin up with a wry self-deprecating smile.",
    ),
    (
        2,
        "scene_lingao_room.jpg",
        True,
        f"Intimate eye-level 35mm medium close-up at the worn cedar writing desk beside the Song wooden lattice window in the Lingao Pavilion room reference, cool natural morning side-light sculpting real skin pores and fine laugh wrinkles: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, and faded slate-indigo hemp robe from the character portrait) sits calmly at the desk resting the freshly picked bundle of oxidized copper coins beside an open rough hemp-paper ledger, his weathered fingers loosening the straw twine knot as he speaks with calm unhurried humor.",
    ),
    (
        3,
        "scene_lingao_room.jpg",
        True,
        f"Tight natural 35mm close-up in the corner of the humble Lingao Pavilion room from the reference, soft directional morning light: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, and faded slate-indigo hemp robe from the character portrait) leans down slightly beside the thick vertical hollowed old bamboo coin tube on the earthen floor; "
        "holding five aged bronze square-hole copper coins between his thumb and forefinger poised right above the bamboo rim, his eyes soften with quiet gentle hospitality and fond anticipation.",
    ),
    (
        4,
        None,
        True,
        f"Grounded 35mm close-up documentary shot at a misty early-morning Northern Song cobblestone market butcher stall in Huangzhou (ONLY show the butcher's weathered hands and worn coarse linen apron across the scarred wooden counter — NO second person's face in frame): "
        "on the damp dark wooden butcher block, a few oxidized bronze square-hole copper coins rest beside a slab of glistening marbled raw skin-on pork belly tied securely with rough straw twine; "
        f"in the foreground wearing the exact faded slate-indigo coarse hemp sleeve and humble attire of {SU_SHI_DESC}, his right hand reaches in to take the twine-tied pork belly cleanly, with soft misty Song tiled eaves blurred in the background. Strictly zero modern objects, zero plastic, zero text.",
    ),
    (
        5,
        "scene_hearth_kitchen.jpg",
        True,
        f"Authentic 35mm medium close-up inside the humble Northern Song sheltered earthen-hearth kitchen from the attached kitchen reference, cool autumn daylight from the open riverside eaves window: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, and faded slate-indigo coarse hemp robe from the character portrait) has neatly tied back his wide hemp sleeves with plain cotton cords exposing his forearms; "
        "standing beside the scarred wooden chopping block where the fresh skin-on marbled pork belly sits beside scallions and ginger, he inspects the pork with bright amused eyes and a delighted scholar's smile.",
    ),
    (
        6,
        "scene_hearth_kitchen.jpg",
        True,
        f"High-angle intimate 35mm close-up inside the humble riverside earthen-hearth kitchen from the attached KITCHEN reference (STRICTLY match the grey clay stove, soot-darkened plaster wall, and misty riverside open window from the kitchen reference — STRICTLY NO hanging copper coins on the kitchen wall and NO flames peeking under the rim of the pan): "
        f"{SU_SHI_DESC} (EXACT face from the character portrait, black Dongpo cap, tied-back slate-indigo hemp sleeves) stands beside the grey clay wood stove where the heavy seasoned matte-black flat-bottomed cast-iron pan (tiedang) sits snugly flush atop the grey clay stove surface; "
        "neatly arranged square chunks of raw skin-on pork belly rest in shallow clear water with bruised ginger pieces and cut green scallion segments inside the black iron pan, while his weathered right hand tilts the pale celadon stoneware pitcher to pour a thin clear amber stream of rice wine gently over the pork.",
    ),
    (
        7,
        "scene_hearth_kitchen.jpg",
        True,
        f"Low-angle atmospheric 35mm close-up inside the humble riverside earthen-hearth kitchen from the attached KITCHEN reference (STRICTLY match the grey clay stove and misty riverside eaves window — STRICTLY NO hanging copper coins on the kitchen wall): "
        "crouching beside the arched firebox mouth of the grey clay wood stove, warm glowing orange charcoal ember light illuminates one side of his weathered face and laugh lines while cool blue riverside afternoon daylight kisses his shoulder; "
        f"{SU_SHI_DESC} (EXACT face from the character portrait, black Dongpo cap, faded slate-indigo coarse hemp robe) squats patiently by the stove firebox, using a charred wooden twig in his right hand to tamp down flames into steady glowing dark-red charcoal embers with delicate wisps of blue-grey woodsmoke curling upward, his expression serene and unhurried.",
    ),
    (
        8,
        "scene_hearth_kitchen.jpg",
        False,
        "Extreme tactile 35mm culinary macro close-up at dusk inside the Song clay-hearth kitchen from the reference (NO face, pure food and weathered hand detail): "
        "a weathered male hand emerging from a tied-back faded slate-indigo coarse hemp sleeve lifts the heavy rough-hewn wooden pot lid off the matte-black flat-bottomed cast-iron pan (tiedang); "
        "soft luminous white steam curls upward into cool dusk riverside light, revealing glistening deep-amber caramelized squares of tender braised skin-on pork belly (Dongpo pork) nestled in rich bubbling dark-amber sauce with softened scallion pieces. Mouthwatering realistic documentary photography, zero modern tableware, zero text.",
    ),
    (
        9,
        "scene_lingao_room.jpg",
        True,
        f"Warm intimate 35mm medium close-up inside the Lingao Pavilion room at evening dusk from the room reference, lit warmly by the flickering clay oil lamp on the worn cedar desk against cool indigo twilight outside the lattice window: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo hemp robe from the character portrait) sits relaxed at the desk holding a humble pale-grey celadon rice bowl filled with steaming coarse white rice in his left hand, using simple bamboo chopsticks in his right hand to lift a glistening amber-glazed piece of tender braised pork belly right onto the rice, his eyes crinkling in deeply contented quiet joy.",
    ),
    (
        10,
        "scene_lingao_room.jpg",
        True,
        f"Poetic cinematic 35mm medium shot by the open Song vertical wooden lattice window of the Lingao Pavilion room at blue-hour twilight from the room reference: "
        "behind him on the cedar desk the small clay oil lamp casts a warm golden pool across the room and the hanging coin strings on the ceiling beam; "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe from the character portrait) stands beside the open wooden casement with cool evening breeze lightly stirring his hemp sleeves and cap ribbons, turning three-quarter back from the vast misty dark-blue Yangtze River outside toward camera with serene, luminous, unshakeable peace in his eyes.",
    ),
]


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str, force: bool = False) -> str:
    if not force and out_path.is_file() and out_path.stat().st_size > 20_000:
        return f"cached:{tag}"
    parts: list[dict] = []
    for rp in ref_paths[:3]:
        if rp and rp.is_file():
            parts.append({
                "inlineData": {
                    "mimeType": "image/jpeg",
                    "data": base64.b64encode(rp.read_bytes()).decode("ascii"),
                }
            })
    full_prompt = (
        f"{REALISTIC_SONG_STYLE}\n\n"
        "CRITICAL CONSISTENCY RULES:\n"
        "1) When the character reference portrait is attached, strictly preserve the EXACT same 44-year-old Han Chinese scholar's facial bone structure, eyes, brows, clean-shaven weathered cheeks (NO added beard), matte black Song Dongpo cap, and faded slate-indigo coarse hemp cross-collar robe.\n"
        "2) When an empty room or kitchen master plate is attached, preserve the exact architectural materials, plaster wall tone, dark cedar beams, hanging straw-tied copper coins, lattice window, and grey clay stove with black flat-bottomed iron pan.\n"
        "3) Output a single uncropped 9:16 vertical still photograph with zero borders, zero text, zero calligraphy, zero watermarks.\n\n"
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
            body = e.read().decode("utf-8", errors="replace")[:220]
            last_err = f"HTTP {e.code}: {body}"
            if e.code in (429, 500, 502, 503):
                time.sleep(3 + attempt * 2)
        except Exception as e:
            last_err = str(e)
            time.sleep(2)
    raise RuntimeError(f"FAILED {tag}: {last_err}")


def build_master_sheet() -> Path:
    ff = vid.find_ffmpeg(None)
    imgs = [
        ASSETS_DIR / "scene_lingao_room.jpg",
        ASSETS_DIR / "scene_hearth_kitchen.jpg",
        ASSETS_DIR / "char_su_shi.jpg",
    ]
    out = ARTIFACT_DIR / f"{SERIES_SLUG}_masters_sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [ff, "-y", "-v", "error"]
    for p in imgs:
        args += ["-i", str(p)]
    args += [
        "-filter_complex",
        "[0:v]scale=420:746[v0];[1:v]scale=420:746[v1];[2:v]scale=420:746[v2];[v0][v1][v2]hstack=inputs=3[out]",
        "-map", "[out]", "-q:v", "2", str(out),
    ]
    vid.run(args)
    return out


def build_keyframes_sheet() -> Path:
    ff = vid.find_ffmpeg(None)
    out = ARTIFACT_DIR / f"{SERIES_SLUG}_10keyframes_sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = KF_DIR / "_sheet_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    for row_i, batch in enumerate((range(1, 6), range(6, 11))):
        r_out = tmp / f"row_{row_i}.jpg"
        args = [ff, "-y", "-v", "error"]
        for i in batch:
            args += ["-i", str(KF_DIR / f"shot_{i:02d}.jpg")]
        fc = ";".join(f"[{k}:v]scale=320:568[v{k}]" for k in range(5))
        fc += ";" + "".join(f"[v{k}]" for k in range(5)) + "hstack=inputs=5[out]"
        args += ["-filter_complex", fc, "-map", "[out]", "-q:v", "2", str(r_out)]
        vid.run(args)
        rows.append(r_out)
    vid.run([
        ff, "-y", "-v", "error", "-i", str(rows[0]), "-i", str(rows[1]),
        "-filter_complex", "vstack=inputs=2", "-q:v", "2", str(out),
    ])
    return out


def gen_masters(key: str, force_names: set[str] | None = None) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    force_names = force_names or set()
    # 先并发出两张纯无人场景空景板
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futs = []
        for nm in ("scene_lingao_room.jpg", "scene_hearth_kitchen.jpg"):
            prompt, _ = MASTER_PROMPTS[nm]
            futs.append(pool.submit(generate_one, key, prompt, [], ASSETS_DIR / nm, nm, nm in force_names))
        for f in futs:
            print(" ", f.result(), flush=True)
    # 再基于临皋亭空景板光影出主角定妆照
    char_prompt, refs = MASTER_PROMPTS["char_su_shi.jpg"]
    ref_paths = [ASSETS_DIR / r for r in refs]
    res = generate_one(
        key, char_prompt, ref_paths, ASSETS_DIR / "char_su_shi.jpg", "char_su_shi.jpg",
        "char_su_shi.jpg" in force_names,
    )
    print(" ", res, flush=True)
    sheet = build_master_sheet()
    print(f"MASTER_SHEET: {sheet}", flush=True)


def gen_keyframes(key: str, only_ids: set[int] | None = None, force: bool = False) -> None:
    KF_DIR.mkdir(parents=True, exist_ok=True)
    char_ref = ASSETS_DIR / "char_su_shi.jpg"
    assert char_ref.is_file(), f"Missing master character portrait: {char_ref}"

    targets = [sp for sp in SHOT_SPECS if not only_ids or sp[0] in only_ids]
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = []
        for idx, scene_fn, use_char, prompt in targets:
            refs: list[Path] = []
            if use_char:
                refs.append(char_ref)
            if scene_fn:
                refs.append(ASSETS_DIR / scene_fn)
            out_p = KF_DIR / f"shot_{idx:02d}.jpg"
            futs.append(pool.submit(generate_one, key, prompt, refs, out_p, f"shot_{idx:02d}", force))
        for f in concurrent.futures.as_completed(futs):
            print(" ", f.result(), flush=True)

    if all((KF_DIR / f"shot_{i:02d}.jpg").is_file() for i in range(1, 11)):
        sheet = build_keyframes_sheet()
        print(f"KEYFRAMES_SHEET: {sheet}", flush=True)


def main() -> None:
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "masters":
        gen_masters(key)
    elif mode == "redo_master":
        names = set(sys.argv[2:])
        gen_masters(key, force_names=names)
    elif mode == "keyframes":
        gen_keyframes(key)
    elif mode == "redo":
        ids = {int(x) for x in sys.argv[2:]}
        gen_keyframes(key, only_ids=ids, force=True)
    elif mode == "all":
        gen_masters(key)
        gen_keyframes(key)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
