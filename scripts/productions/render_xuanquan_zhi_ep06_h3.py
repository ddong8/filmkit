#!/usr/bin/env python3
"""《悬泉置》第 6 集《汗血骤毙，盐霜藏毒》(xuanquan_zhi_ep06) —— 第二单元《贡马绝粮案》开篇。

跨集连戏严格承接第一单元大结局第 5 集尾镜（西域汗血贡马商队入关、头马骤然踉跄）：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe，并新登场押马校尉「冯彪」(char_feng，肤色光影自动对齐沈归)；
2. 紧接贡马商队夜宿悬泉置，头马竟在槽前突然口吐白沫险些暴毙；冯彪拔刀问责悬泉置下毒，沈归与苏合用 100mm 微距勘验马蹄赤泥与草料盐霜，当场反转破案起点！
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = "xuanquan_zhi"
PROJECT_NAME = "悬泉置"
EPISODE_SLUG = "ep06"
EPISODE_NUM = 6
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep06"
FILM_TITLE = "汗血骤倒，盐霜藏毒"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa")

EP01_DIR = ROOT / "films" / "xuanquan_zhi_ep01"
EP02_DIR = ROOT / "films" / "xuanquan_zhi_ep02"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "xuanquan_stable_dusk": {
        "name": "悬泉置黄昏驿马大院与贡马槽",
        "path": ASSETS_DIR / "scene_xuanquan_stable_dusk.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang Xuanquan Courier Post spacious ochre rammed-earth stable courtyard at golden-red desert sunset, "
            "heavy timber horse hitching rails and stacked golden alfalfa fodder bales beside clay water troughs, "
            "a prized sleek dark-chestnut Ferghana tribute stallion resting uneasily on straw near flickering bronze wall lanterns against vast dusk Gobi desert walls"
        ),
        "lighting": "rich warm golden-amber dusk fading into flickering bronze lantern glow across dusty timber stable beams",
        "weather": "dry dusty Gobi evening breeze",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_hoof_clay": {
        "name": "马蹄赤土与盐霜毒苜蓿",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_hoof_clay.jpg",
        "description": (
            "authentic Western Han wooden inspection tray holding a dried clump of vivid brick-red desert oasis clay scraped from a horse hoof beside glistening white salt-crusted dried alfalfa stalks and dark purple wild desert seed pods"
        ),
    },
    "prop_han_dagger": {
        "name": "西汉环首铁短刀",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_dagger.jpg",
        "description": "authentic Western Han Dynasty forged dark-iron ring-pommel short garrison sword (Huan Shou Dao) with hemp-wrapped grip and worn dark leather scabbard",
    },
    "prop_han_knife": {
        "name": "西汉青铜环首书刀",
        "category": "tool",
        "path": ASSETS_DIR / "prop_han_knife.jpg",
        "description": "authentic Western Han Dynasty small patinated dark-bronze ring-handled scribe scraping knife (Shu Dao, 16cm long)",
    },
}

LOOK_SHEN = (
    "33-year-old sharp composed Western Han Dynasty Chinese frontier courier magistrate Shen Gui, "
    "authentic weathered Han Chinese bone structure, neatly bound dark hair wrapped in a matte dark-brown hemp cloth Han Ze headscarf, calm observant eyes, sun-weathered dry matte bronze skin with zero beauty filter, "
    "wearing authentic muted charcoal-brown coarse hemp Western Han official cross-collar robe (Shenyi) trimmed with dark crimson edging and wide woven leather belt"
)
LOOK_ZHAO = (
    "24-year-old earnest resilient Western Han Dynasty Dunhuang frontier garrison courier soldier Zhao Hu, "
    "sun-tanned youthful mainland Han Chinese face with firm jawline and alert loyal eyes, dry natural matte skin, wearing matte dark-black cloth Han soldier cap (Jie Ze), "
    "weathered earthy-brown coarse hemp short belted Han soldier tunic with worn leather bracers"
)
LOOK_SUHE = (
    "26-year-old sharp composed Western Han Dynasty Hexi frontier female apothecary Su He, "
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and composed frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
    "dark hair neatly parted and tied in a practical low braided Han knot wrapped with plain undyed hemp cloth, "
    "wearing authentic muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown cloth sash"
)
LOOK_FENG = (
    "38-year-old burly fierce Western Han Dynasty Imperial Tribute Horse Escort Captain Feng Biao, "
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and wary hot-tempered eyes, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "warm golden desert dusk and flickering bronze stable lanterns inside Xuanquan Post horse courtyard, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "warm golden desert dusk and flickering bronze stable lanterns inside Xuanquan Post horse courtyard, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "warm golden desert dusk and flickering bronze stable lanterns inside Xuanquan Post horse courtyard, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "feng": {
        "character_desc": "38-year-old burly fierce Western Han Tribute Horse Escort Captain Feng Biao with rough stubble",
        "outfit_desc": "dusty dark-lacquered leather Han military armor over coarse crimson-brown tunic and thick leather belt",
        "scene_lighting": "warm golden desert dusk and flickering bronze stable lanterns inside Xuanquan Post horse courtyard, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "suhe": ASSETS_DIR / "char_suhe.jpg",
    "feng": ASSETS_DIR / "char_feng.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("suhe", EP02_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
    {"name": "冯彪", "look": LOOK_FENG, "voice": "zh-CN-YunjianNeural"},
]

STYLE_XUANQUAN_UNIT2 = (
    "Prestige Chinese historical suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Dunhuang Silk Road realism), "
    "inside the dusty ochre rammed-earth imperial horse stable courtyard of Xuanquan Post under warm sunset dusk and flickering bronze wall lanterns "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with calm analytical poise, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical authority, zero regional accent",
    "feng": "gruff, booming, hot-tempered 38-year-old mainland Chinese frontier cavalry officer voice speaking crisp standard Mainland Mandarin with fierce protective anger, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "feng": "Feng Biao"}
CAST_DESC = {"shen": LOOK_SHEN, "zhao": LOOK_ZHAO, "suhe": LOOK_SUHE, "feng": LOOK_FENG}
STABLE_LOCATION = (
    "the dusty ochre rammed-earth stable courtyard of Xuanquan Post, timber hitching rails, stacked alfalfa bales, "
    "a prized dark-chestnut Ferghana tribute stallion on scattered straw beside a wooden fodder trough"
)
STABLE_LIGHT = "warm golden-red desert dusk with flickering bronze wall lanterns"


def _scene(**kw: Any) -> dict[str, Any]:
    base = {
        "scene_id": "xuanquan_stable_dusk", "location": STABLE_LOCATION, "lighting": STABLE_LIGHT,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"]},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9.1 样板集：按爆款节奏重写（开场 3 秒钩子、真实动作与对手反应、少解说、结尾悬念），一场戏一次生成
DUSK_LIGHT = "low golden-red sunset raking in from the side, long hard shadows, warm rim light on faces, dust glowing in the air"
BLUE_HOUR_LIGHT = "deep blue-hour twilight with warm flickering lantern pools and orange firelight, strong contrast between light and shadow"

SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=79611, length=260, refs=["feng", "zhao"], emotion="tension", lighting=DUSK_LIGHT,
        sound="A horse groaning and collapsing onto straw, splintering wood, a sword edge scraping, choked breathing.",
        beats=[
            {"at": 0.0, "id_check": False, "scale": "medium_wide",
             "camera": "Low medium shot by the fodder trough, handheld; the camera shakes hard on impact",
             "action": "the chestnut tribute stallion staggers, foam at its mouth, and drops heavily to its knees in the straw; straw and wood chips spray up into the sunset light"},
            {"at": 2.4, "speaker": "feng", "focus": "feng",
             "camera": "Handheld chest-up close-up of {feng}, his face large in frame, {zhao}'s shoulder at the frame edge",
             "action": "{feng} already has {zhao} pinned against a timber post, his iron sword pressed flat against Zhao's throat; Feng's eyes are wild and his chest heaves",
             "line": "贡马要是死了，你们驿站上下全得陪葬！", "tone": "roaring, desperate rage"},
            {"at": 6.6, "speaker": "zhao", "focus": "zhao",
             "camera": "Tight chest-up close-up of {zhao} pinned against the post, his face large in frame, the blade edge at his throat",
             "action": "{zhao} strains against the grip, veins standing out on his neck, glaring straight back at Feng",
             "line": "放开！饮马水咱们自己天天喝！", "tone": "choked, defiant"},
        ],
    ),
    _scene(
        idx=2, seed=79612, length=243, refs=["suhe", "feng"], emotion="tension", lighting=DUSK_LIGHT,
        sound="A heavy horse breathing, a leather pouch torn open, powder pouring, hurried breathing.",
        beats=[
            {"at": 0.0, "speaker": "feng", "focus": "feng",
             "camera": "Chest-up close-up of {feng}, his face large in frame",
             "action": "{feng}, still holding someone pinned off-screen with one arm, jerks his head around toward the horse and barks",
             "line": "谁让你碰贡马！滚开！", "tone": "harsh, panicked"},
            {"at": 2.8, "speaker": "suhe", "focus": "suhe",
             "camera": "Low chest-up close-up of {suhe} kneeling at the horse's head, only part of the horse's muzzle at the frame edge, her face large in frame; the camera pushes in slowly",
             "action": "{suhe} dabs the white foam on the horse's lips with two fingers, sniffs it, and snaps back without looking up",
             "line": "再吵它就真死了！", "tone": "sharp, focused"},
            {"at": 5.6, "no_face": True,
             "camera": "Close-up insert on her hands and the horse's muzzle",
             "action": "her hands tear open a small leather medicine pouch and press a fistful of yellow-brown antidote powder into the horse's mouth"},
        ],
    ),
    _scene(
        idx=3, seed=79613, length=243, refs=["shen"], emotion="reveal", lighting=DUSK_LIGHT,
        sound="Shouting fades into a hush, a bronze knife scraping a hoof, straw crackling.",
        beats=[
            {"at": 0.0, "focus": "shen", "scale": "medium_wide", "id_check": False,
             "camera": "Medium-wide shot from behind the kneeling horse; the camera tracks low as {shen} walks in through the dust and crouches at its hooves",
             "action": "{shen} kneels calmly, lifts one hoof and scrapes the underside with a small bronze knife"},
            {"at": 3.0, "no_face": True,
             "camera": "Extreme close-up macro insert on the knife blade and hoof",
             "action": "brick-red clay flakes off the hoof onto the blade beside white salt crystals and tiny dark-purple seeds"},
            {"at": 5.0, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}, his face large in frame, warm side light on one cheek",
             "action": "{shen} rubs the red clay between his fingers, then looks up at Feng off-screen",
             "line": "悬泉置全是黄沙碱土，马蹄上的赤泥，从哪来的？", "tone": "quiet, cutting through the noise"},
        ],
    ),
    _scene(
        idx=4, seed=79614, length=243, refs=["feng", "shen"], emotion="twist", lighting=DUSK_LIGHT,
        sound="A sword lowered, a heavy exhale, distant wind.",
        beats=[
            {"at": 0.0, "speaker": "feng", "focus": "feng",
             "camera": "Chest-up close-up of {feng}, his face large in frame; the camera arcs slowly around him",
             "action": "{feng}'s arm drops as he releases his grip off-screen; he lowers his sword and stares at the red clay, his rage draining into dread",
             "line": "赤土……效谷官仓！这批草就是那儿装的车！", "tone": "shaken, realizing"},
            {"at": 5.4, "speaker": "shen", "focus": "shen",
             "camera": "Over-the-shoulder chest-up close-up from behind Feng Biao onto {shen}, his face large in frame",
             "action": "{shen} stands up slowly, wiping the knife on his sleeve, eyes fixed on Feng",
             "line": "装车的人，知道贡马今夜宿在哪。", "tone": "low, ominous"},
        ],
    ),
    _scene(
        idx=5, seed=79615, length=260, refs=["suhe", "shen"], emotion="pause", lighting=BLUE_HOUR_LIGHT,
        sound="The horse snorting and scrambling up, hooves on straw, a relieved breath.",
        beats=[
            {"at": 0.0, "id_check": False, "scale": "medium_wide",
             "camera": "Medium shot; the camera tilts up as the horse rises",
             "action": "the chestnut stallion heaves itself up onto its legs, snorting and shaking its mane, as {suhe} steadies its neck"},
            {"at": 2.6, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe} in warm lantern light, her face large in frame",
             "action": "{suhe} lets out a breath and wipes her hands, then her face turns grave and she looks at Shen off-screen",
             "line": "命保住了。可毒混在草料里，要杀的是护马的人！", "tone": "tired, then grave"},
            {"at": 8.0, "focus": "shen",
             "camera": "Close-up of {shen}; the camera holds",
             "action": "{shen}'s jaw tightens; his eyes move toward the dark western gate"},
        ],
    ),
    _scene(
        idx=6, seed=79616, length=243, refs=["shen", "zhao"], emotion="climax", lighting=BLUE_HOUR_LIGHT,
        sound="A sword belt cinched, a sudden whoosh and thunk of a burning arrow, sparks, fire crackling, swords drawn.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen} cinching his sword belt, his face large in frame; handheld",
             "action": "{shen} buckles on his sword and turns to Zhao",
             "line": "赵虎，备马！趁他们没毁毒草，连夜去效谷！", "tone": "firm, urgent"},
            {"at": 4.6, "speaker": "zhao", "focus": "zhao",
             "camera": "Chest-up close-up of {zhao}, his face large in frame",
             "action": "{zhao} rubs his bruised throat and nods fiercely",
             "line": "得令！", "tone": "eager"},
            {"at": 5.9, "no_face": True,
             "camera": "Close-up insert on the timber post",
             "action": "a burning arrow streaks in and thunks deep into the timber post, sparks bursting, flames licking up the wood"},
            {"at": 7.4, "focus": "shen",
             "camera": "Medium close two-shot of {shen} and {zhao} lit by the orange firelight",
             "action": "{shen} and {zhao} spin toward the dark wall and draw their swords"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_UNIT2,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical mystery film score, "
    "opening with distressed twilight desert wind and taut low erhu motif over muted rhythmic drums, "
    "shifting into crisp analytical plucked pipa investigation intrigue and building to a bold cinematic frontier cliffhanger cadence; "
    "purely instrumental, no vocals, generous midrange space for crisp Mandarin speech"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "feng"
MAX_TRIES = 4
MIN_TAKES = 4
FACE_CLOSEUP_REFS = True


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
