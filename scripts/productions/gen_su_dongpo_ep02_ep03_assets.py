#!/usr/bin/env python3
"""《苏东坡黄州打工日记》第 2 集 & 第 3 集 0-GPU 视觉资产生成脚本（复用第 1 集 char_su_shi.jpg 锁死同一张脸）。

用法：
  python scripts/gen_su_dongpo_ep02_ep03_assets.py scenes     # 并发生成 4 张新场景纯无人空景板
  python scripts/gen_su_dongpo_ep02_ep03_assets.py keyframes  # 并发生成 ep02(10张) + ep03(10张) 首帧 + 拼图
  python scripts/gen_su_dongpo_ep02_ep03_assets.py all        # 全量生成
  python scripts/gen_su_dongpo_ep02_ep03_assets.py redo ep02 3 7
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
from scripts import gen_su_dongpo_assets as ep1_gen

SERIES_SLUG = ep1_gen.SERIES_SLUG
SERIES_DIR = ep1_gen.SERIES_DIR
ASSETS_DIR = ep1_gen.ASSETS_DIR
ARTIFACT_DIR = ep1_gen.ARTIFACT_DIR
KEY_FILE = ep1_gen.KEY_FILE
MODELS = ep1_gen.MODELS
REALISTIC_SONG_STYLE = ep1_gen.REALISTIC_SONG_STYLE
SU_SHI_DESC = ep1_gen.SU_SHI_DESC

NEW_SCENES: dict[str, str] = {
    "scene_east_slope.jpg": (
        "Completely EMPTY 9:16 vertical establishing master plate of an overgrown abandoned Song-era military hillside ('East Slope' outside Huangzhou, 1082 AD, STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
        "sloping yellow-brown loamy soil choked with wild waist-high autumn weeds, brambles, scattered broken ancient grey clay bricks and weathered roof tiles half-buried in earth; "
        "a gnarled old mulberry tree near the edge of a freshly dug muddy terrace rice plot and a rough woven bamboo basket beside an old wooden-handled forged iron hoe leaning on a stone; "
        "soft misty Yangtze valley hills in the pale morning background, authentic 35mm documentary realism."
    ),
    "scene_snow_hall.jpg": (
        "Completely EMPTY 9:16 vertical establishing master plate inside Su Shi's humble newly built clay-walled thatched farmhouse studio 'Snow Hall' (Xuetang) on East Slope in Huangzhou (STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
        "rough uneven matte whitewashed lime-plaster wall across the rear freshly painted with sparse evocative black Chinese ink-wash snowy bamboo and winter pines; "
        "a simple weathered pine table holding a dark stone inkstone, worn bamboo painting brushes in a clay jar, and rough hemp paper; "
        "slanting warm late-afternoon sunlight streaming through a rustic wooden lattice window across the tamped earth floor."
    ),
    "scene_bamboo_rain.jpg": (
        "Completely EMPTY 9:16 vertical establishing master plate of a muddy mountain footpath winding through a dense green bamboo grove along Shahu Road in Huangzhou during a sudden spring downpour (STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
        "slate-grey storm clouds overhead, diagonal sheets of silver rain slanting through swaying wet bamboo stalks and dripping green leaves, wet muddy trail with puddles and mossy stepping stones; "
        "grounded 35mm realistic Chinese historical film cinematography, moody cool slate-blue rain atmosphere."
    ),
    "scene_moon_courtyard.jpg": (
        "Completely EMPTY 9:16 vertical establishing master plate of the quiet Song-era temple courtyard at Chengtian Temple in Huangzhou on a luminous full-moon autumn night (STRICTLY ZERO PEOPLE, ZERO CHARACTERS): "
        "pale silvery-blue moonlight flooding across worn grey stone courtyard flagstones like clear standing water, casting crisp delicate dark shadows of swaying bamboo stalks and cypress branches across an aged lime-plaster temple wall; "
        "a simple weathered stone garden table under the eaves holding a matte coarse-clay wine pitcher and a single pale celadon stoneware cup. Grounded 35mm nocturnal realism, zero artificial neon glow."
    ),
}

# (shot_idx, scene_file_or_None, include_char_ref, prompt_text)
EP02_SPECS: list[tuple[int, str | None, bool, str]] = [
    (
        1, "scene_east_slope.jpg", True,
        f"Grounded 35mm live-action medium shot on the overgrown abandoned hillside from the attached East Slope reference in cool misty morning light: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe from the character portrait, robe hem casually tucked into his hemp waist cord for fieldwork) stands amid tall weeds and scattered broken grey bricks with an aged wooden-handled forged iron hoe resting over his shoulder, surveying the wild hillside with a wry resilient half-smile.",
    ),
    (
        2, "scene_east_slope.jpg", True,
        f"Low-angle 35mm live-action medium close-up on the rocky overgrown hillside from the East Slope reference in natural morning daylight: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo hemp robe with sleeves tied back and light dust on the fabric) leans forward mid-swing driving the forged iron hoe down into hard yellow earth and half-buried broken grey tiles, sweat glistening naturally on his weathered brow and neck with dusty grit flying slightly.",
    ),
    (
        3, "scene_east_slope.jpg", False,
        "Extreme tactile 35mm documentary macro close-up on the East Slope hillside (HANDS AND HOE ONLY, NO FACE): "
        "a pair of weathered middle-aged male hands dusted with dry yellow clay and wearing tied-back faded slate-indigo coarse hemp cuffs grip the worn wooden handle of an iron hoe tightly; "
        "visible reddened skin and a small fresh work blister on the thumb web, a bead of sweat catching natural daylight above broken grey bricks and cracked soil.",
    ),
    (
        4, "scene_east_slope.jpg", True,
        f"Natural eye-level 35mm medium close-up on the East Slope hillside from the reference: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe dusted with soil at the sleeves) pauses beside a woven bamboo basket half-filled with dug-up broken bricks, resting one mud-dusted hand on his lower back while holding a dusty clay shard in the other, looking slightly off-camera with tired, genuine self-deprecating humor.",
    ),
    (
        5, "scene_east_slope.jpg", True,
        f"Authentic 35mm medium shot by the freshly terraced muddy rice paddy on the East Slope hillside in soft afternoon daylight: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo hemp robe tucked up at the waist, wearing mud-spattered woven straw sandals) bends steadily beside shallow sunlit paddy water, planting a tuft of vibrant tender green rice seedlings carefully into soft dark mud with sky reflections rippling around his weathered hands.",
    ),
    (
        6, "scene_snow_hall.jpg", True,
        f"Atmospheric 35mm medium close-up inside the humble whitewashed 'Snow Hall' mud-plaster studio from the attached Snow Hall reference, warm late-afternoon sunbeams cutting through the wooden lattice window: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe) stands close to the uneven whitewashed plaster wall holding a broad ink-loaded bamboo brush in his right hand, calmly painting a delicate dark Chinese ink branch of snow-covered bamboo directly onto the rough plaster wall.",
    ),
    (
        7, "scene_snow_hall.jpg", True,
        f"Warm 35mm medium shot inside the humble 'Snow Hall' studio from the Snow Hall reference, golden afternoon window light illuminating floating dust motes: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe) steps back calmly from the freshly ink-painted snowy bamboo plaster wall, resting his ink-stained fingers lightly by the wooden inkstone table, turning three-quarter toward camera with quiet luminous pride and newfound belonging in his eyes.",
    ),
    (
        8, "scene_east_slope.jpg", True,
        f"Tactile golden-hour 35mm close-up on the newly tilled East Slope terrace at warm amber sunset from the reference: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, sweat-damp brow and weathered hands lightly dusted with earth, faded slate-indigo coarse hemp sleeves) raises a heavy rustic matte-brown coarse earthenware bowl brimming with clear cool well water to his lips, drinking deeply as golden sunset light glints across the water rim and newly planted green sprouts behind.",
    ),
    (
        9, "scene_east_slope.jpg", True,
        f"Intimate golden-hour 35mm medium shot beneath the gnarled old mulberry tree on East Slope at sunset from the reference: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe, mud-flecked woven straw sandals visible below) sits relaxed on the mossy tree root breaking open a simple rustic steamed coarse-wheat flatbread in his weathered hands, warm amber evening sunlight bathing his peacefully smiling eyes.",
    ),
    (
        10, "scene_east_slope.jpg", True,
        f"Poetic cinematic 35mm medium-wide shot at the crest of the newly plowed East Slope hillside against a vast glowing warm-amber dusk sky over distant misty Yangtze hills from the reference: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe fluttering softly in evening wind) rests the wooden-handled forged iron hoe casually over one shoulder as he walks upward along the ridge, glancing back over his shoulder toward camera with an open, radiant, unbreakable smile.",
    ),
]

EP03_SPECS: list[tuple[int, str | None, bool, str]] = [
    (
        1, "scene_bamboo_rain.jpg", True,
        f"Moody 35mm live-action medium shot on the rain-lashed muddy bamboo grove path from the attached Bamboo Rain reference, heavy silver spring rain slanting through swaying dark-green bamboo: "
        f"{SU_SHI_DESC} (EXACT clean-shaven weathered 44-year-old face with NO beard from the character portrait, wearing a worn wide conical woven bamboo rain hat 'douli' and rustic brown palm-fiber straw rain cape 'suoyi' over his faded slate-indigo coarse hemp robe) stands completely unhurried holding a slender weathered bamboo walking staff in his right hand, glancing back down the empty misty path with calm amused composure.",
    ),
    (
        2, "scene_bamboo_rain.jpg", True,
        f"Intimate slightly low-angle 35mm close-up inside the pouring bamboo rain from the Bamboo Rain reference, cool overcast storm light: "
        f"{SU_SHI_DESC} (EXACT clean-shaven weathered 44-year-old face from the character portrait, wearing the EXACT wide conical woven bamboo rain hat 'douli' firmly on his head — NOT bare black cap — with clear rainwater beading and dripping in bright silver threads off the wide bamboo hat brim, wearing rough brown palm-fiber straw rain cape over his faded slate-indigo collar) has real raindrops glistening on his cheeks as he looks calmly ahead through the storm with serene untroubled eyes.",
    ),
    (
        3, "scene_bamboo_rain.jpg", False,
        "Grounded low-angle 35mm documentary macro close-up on the wet muddy bamboo forest trail from the Bamboo Rain reference (FEET AND BAMBOO STAFF ONLY, NO FACE): "
        "weathered bare ankles beneath mud-splashed faded slate-indigo coarse hemp trouser hems wearing traditional rough hand-woven wet straw sandals (mangxie) stepping steadily across a rain-rippled puddle beside mossy stones, as the tip of a gnarled old bamboo walking staff plants firmly into the wet mud.",
    ),
    (
        4, "scene_bamboo_rain.jpg", True,
        f"Atmospheric 35mm medium shot walking steadily along the rain-veiled bamboo path from the Bamboo Rain reference: "
        f"{SU_SHI_DESC} (EXACT face beneath the worn woven bamboo rain hat, dripping brown palm-fiber straw rain cape over his faded slate-indigo coarse hemp robe) strides lightly forward along the winding mud path leaning casually on his slender bamboo walking staff, completely at ease amid slanting sheets of rain and swaying wet bamboo.",
    ),
    (
        5, "scene_bamboo_rain.jpg", True,
        f"Natural eye-level 35mm close-up at the edge of the dripping bamboo grove as the heavy downpour eases into fine mist from the Bamboo Rain reference: "
        f"{SU_SHI_DESC} (EXACT face beneath the wet bamboo conical hat, rough palm-fiber straw rain cape over faded slate-indigo collar) raises the back of one rain-wet weathered hand to wipe raindrops from his chin, inhaling cool bamboo-scented air with a warm, genuinely carefree chuckle crinkling the corners of his eyes.",
    ),
    (
        6, "scene_bamboo_rain.jpg", False,
        "Poetic cinematic 35mm nature macro close-up at the edge of the wet hillside bamboo grove as the storm clears (NO PEOPLE, pure light and water detail): "
        "brilliant warm golden late-afternoon sunbeams suddenly break through parting slate-blue storm clouds across glistening wet emerald bamboo leaves; "
        "a single crystal-clear raindrop hangs trembling at the tip of a wet green bamboo leaf catching the fiery amber sunlight, fine sunlit mist rising softly over distant Yangtze hills.",
    ),
    (
        7, "scene_bamboo_rain.jpg", True,
        f"Radiant 35mm medium close-up on the clearing rain-washed hillside path as golden post-storm sunlight breaks across wet green bamboo from the reference: "
        f"{SU_SHI_DESC} (EXACT face, wearing his matte black Song Dongpo cap again with slightly damp temple hair, holding the wet woven bamboo rain hat tucked calmly under his left arm, rough brown straw cape draped loosely over his faded slate-indigo coarse hemp robe) pauses and looks back along the gleaming sunlit path with luminous, completely liberated peace.",
    ),
    (
        8, "scene_moon_courtyard.jpg", True,
        f"Serene nocturnal 35mm medium shot inside the moonlit Song temple courtyard from the attached Moon Courtyard reference, clear silvery-blue autumn moonlight illuminating the worn grey flagstones like standing water: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, humble faded slate-indigo coarse hemp straight robe with hands clasped lightly behind his back — NO straw rain cape) strolls slowly through crisp dark shadows of swaying bamboo and cypress branches falling across the aged plaster wall and his hemp robe.",
    ),
    (
        9, "scene_moon_courtyard.jpg", True,
        f"Intimate moonlit 35mm medium close-up at the weathered stone courtyard table from the Moon Courtyard reference, cool luminous silver moonlight sculpting his real skin texture and gentle smile lines: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp robe) sits beside the matte coarse-clay wine pitcher, lifting a humble pale celadon stoneware cup of clear wine gently toward the night sky with bright, tranquil, generous eyes.",
    ),
    (
        10, None, True,
        f"Poetic grand cinematic 35mm medium-wide closing shot on the quiet misty riverbank of the vast Yangtze River at Huangzhou under luminous cool-blue moonlight: "
        f"{SU_SHI_DESC} (EXACT face, black Dongpo cap, faded slate-indigo coarse hemp straight robe with wide sleeves stirred softly by night river wind) stands serenely near the mossy riverside stones holding his slender old bamboo walking staff, gazing across the shimmering silver-dark river expanse then turning three-quarter back toward camera with timeless, unshakeable serenity.",
    ),
]


def generate_one(key: str, prompt: str, ref_paths: list[Path], out_path: Path, tag: str, force: bool = False) -> str:
    return ep1_gen.generate_one(key, prompt, ref_paths, out_path, tag, force=force)


def build_4scenes_sheet() -> Path:
    ff = vid.find_ffmpeg(None)
    imgs = [ASSETS_DIR / fn for fn in NEW_SCENES.keys()]
    out = ARTIFACT_DIR / f"{SERIES_SLUG}_ep02_ep03_scenes_sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    args = [ff, "-y", "-v", "error"]
    for p in imgs:
        args += ["-i", str(p)]
    args += [
        "-filter_complex",
        "[0:v]scale=360:640[v0];[1:v]scale=360:640[v1];[2:v]scale=360:640[v2];[3:v]scale=360:640[v3];[v0][v1][v2][v3]hstack=inputs=4[out]",
        "-map", "[out]", "-q:v", "2", str(out),
    ]
    vid.run(args)
    return out


def build_ep_sheet(ep_slug: str) -> Path:
    ff = vid.find_ffmpeg(None)
    kf_dir = SERIES_DIR / ep_slug / "keyframes"
    out = ARTIFACT_DIR / f"{SERIES_SLUG}_{ep_slug}_10keyframes_sheet.jpg"
    tmp = kf_dir / "_sheet_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    for row_i, batch in enumerate((range(1, 6), range(6, 11))):
        r_out = tmp / f"row_{row_i}.jpg"
        args = [ff, "-y", "-v", "error"]
        for i in batch:
            args += ["-i", str(kf_dir / f"shot_{i:02d}.jpg")]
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


def gen_scenes(key: str, force_names: set[str] | None = None) -> None:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    force_names = force_names or set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futs = [
            pool.submit(generate_one, key, prompt, [], ASSETS_DIR / fn, fn, fn in force_names)
            for fn, prompt in NEW_SCENES.items()
        ]
        for f in concurrent.futures.as_completed(futs):
            print(" ", f.result(), flush=True)
    sheet = build_4scenes_sheet()
    print(f"SCENES_SHEET: {sheet}", flush=True)


def gen_keyframes(key: str, ep_filter: str | None = None, only_ids: set[int] | None = None, force: bool = False) -> None:
    char_ref = ASSETS_DIR / "char_su_shi.jpg"
    assert char_ref.is_file(), f"Missing master char: {char_ref}"
    ep_map = {"ep02": EP02_SPECS, "ep03": EP03_SPECS}
    jobs = []
    for ep_slug, specs in ep_map.items():
        if ep_filter and ep_slug != ep_filter:
            continue
        kf_dir = SERIES_DIR / ep_slug / "keyframes"
        kf_dir.mkdir(parents=True, exist_ok=True)
        for idx, scene_fn, use_char, prompt in specs:
            if only_ids and idx not in only_ids:
                continue
            refs: list[Path] = []
            if use_char:
                refs.append(char_ref)
            if scene_fn:
                refs.append(ASSETS_DIR / scene_fn)
            jobs.append((ep_slug, idx, prompt, refs, kf_dir / f"shot_{idx:02d}.jpg"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        futs = [
            pool.submit(generate_one, key, prompt, refs, out_p, f"{ep_slug}_s{idx:02d}", force)
            for ep_slug, idx, prompt, refs, out_p in jobs
        ]
        for f in concurrent.futures.as_completed(futs):
            print(" ", f.result(), flush=True)

    for ep_slug in ("ep02", "ep03"):
        if ep_filter and ep_slug != ep_filter:
            continue
        kf_dir = SERIES_DIR / ep_slug / "keyframes"
        if all((kf_dir / f"shot_{i:02d}.jpg").is_file() for i in range(1, 11)):
            print(f"{ep_slug.upper()}_SHEET: {build_ep_sheet(ep_slug)}", flush=True)


def main() -> None:
    key = KEY_FILE.read_text(encoding="utf-8").strip()
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "scenes":
        gen_scenes(key)
    elif mode == "keyframes":
        gen_keyframes(key)
    elif mode == "redo":
        ep = sys.argv[2]
        ids = {int(x) for x in sys.argv[3:]}
        gen_keyframes(key, ep_filter=ep, only_ids=ids, force=True)
    elif mode == "all":
        gen_scenes(key)
        gen_keyframes(key)
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
