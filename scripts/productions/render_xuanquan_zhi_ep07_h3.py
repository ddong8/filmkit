#!/usr/bin/env python3
"""《悬泉置》第 7 集《马蹄红泥，驿路溯源》(xuanquan_zhi_ep07) —— 第二单元《贡马绝粮案》追源篇。

跨集连戏严格承接第 6 集《汗血骤毙，盐霜藏毒》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_feng，并新登场疏勒河官仓粮官「钱仓曹」(char_qian，肤色光影对齐沈归)；
2. 次日清晨沈归率赵虎、冯彪直抵二十里外疏勒河赤土官粮仓，凭马蹄赤泥与草料捆绳暗结查出官仓私换陈草与暗掺西域毒花（疯马草）的破绽！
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
EPISODE_SLUG = "ep07"
EPISODE_NUM = 7
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep07"
FILM_TITLE = "马蹄红泥，驿路溯源"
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
EP06_DIR = ROOT / "films" / "xuanquan_zhi_ep06"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "shule_granary_day": {
        "name": "疏勒河赤土官粮仓晨间大院",
        "path": ASSETS_DIR / "scene_shule_granary_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Hexi Frontier Official Fodder Granary beside the Shule River red-clay bank in crisp morning desert sunlight, "
            "distinctive brick-red damp oasis clay along the ground and wagon ruts contrasting against ochre rammed-earth storehouse walls, "
            "towering timber-roofed open granary sheds stacked high with rope-bound golden alfalfa fodder bales and wooden grain measuring dou buckets"
        ),
        "lighting": "bright crisp golden-white morning Gobi desert sunlight with realistic dusty yard shadows",
        "weather": "clear cool dry desert morning",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_fodder_bale": {
        "name": "官印夹层毒草苜蓿捆",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_fodder_bale.jpg",
        "description": (
            "authentic Western Han tightly corded golden alfalfa fodder bale sliced cleanly open along its middle seam, "
            "revealing hidden dark-purple dried Western Regions locoweed flowers and glistening white bitter-salt crystals packed secretly inside the center layer"
        ),
    },
    "prop_han_knife": {
        "name": "西汉青铜环首书刀",
        "category": "tool",
        "path": ASSETS_DIR / "prop_han_knife.jpg",
        "description": "authentic Western Han Dynasty small patinated dark-bronze ring-handled scribe scraping knife (Shu Dao, 16cm long)",
    },
    "prop_han_dagger": {
        "name": "西汉环首铁短刀",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_dagger.jpg",
        "description": "authentic Western Han Dynasty forged dark-iron ring-pommel short garrison sword (Huan Shou Dao) with hemp-wrapped grip and worn dark leather scabbard",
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
LOOK_FENG = (
    "38-year-old burly fierce Western Han Dynasty Imperial Tribute Horse Escort Captain Feng Biao, "
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and wary eyes, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)
LOOK_QIAN = (
    "48-year-old slick nervous Western Han Dynasty Shule River Granary Quartermaster Qian, "
    "round weathered mainland Han Chinese face with shifty narrowed eyes, sparse graying mustache and oil-free dry matte frontier skin with zero beauty filter, "
    "wearing dusty olive-brown coarse linen Han clerk robe, plain black cloth clerk cap and wooden counting tallies tucked in his belt"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River red-clay official fodder granary yard, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "feng": {
        "character_desc": "38-year-old burly fierce Western Han Tribute Horse Escort Captain Feng Biao",
        "outfit_desc": "dusty dark-lacquered leather Han military armor over coarse crimson-brown tunic",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
    "qian": {
        "character_desc": "48-year-old slick nervous Western Han Granary Quartermaster Qian with graying mustache",
        "outfit_desc": "dusty olive-brown coarse linen Han clerk robe and plain black cloth clerk cap",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, dry natural matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "feng": ASSETS_DIR / "char_feng.jpg",
    "qian": ASSETS_DIR / "char_qian.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("feng", EP06_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "冯彪", "look": LOOK_FENG, "voice": "zh-CN-YunjianNeural"},
    {"name": "钱仓曹", "look": LOOK_QIAN, "voice": "zh-CN-YunxiNeural"},
]

STYLE_SHULE_DAY = (
    "Prestige Chinese historical investigative cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Hexi frontier morning realism), "
    "at the Shule River red-clay official fodder granary yard bathed in bright crisp morning desert sunlight "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried forensic sharpness, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with alert grit, zero regional accent",
    "feng": "gruff, booming, tough 38-year-old mainland Chinese cavalry escort officer voice speaking crisp standard Mainland Mandarin with suppressed anger, zero regional accent",
    "qian": "slick, evasive, slightly shrill 48-year-old mainland Chinese petty granary clerk voice speaking crisp standard Mainland Mandarin masking nervous guilt, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "feng": "Feng Biao", "qian": "Quartermaster Qian"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("feng", globals().get("LOOK_FENG")), ("qian", globals().get("LOOK_QIAN"))) if v}
SCENE_LOCATION = 'the Shule River official fodder granary yard: brick-red clay wagon ruts, ochre rammed-earth storehouses, open timber sheds stacked with rope-bound alfalfa bales'
SCENE_LIGHT = 'bright crisp golden-white morning desert sunlight'


def _scene(**kw: Any) -> dict[str, Any]:
    base = {
        "scene_id": 'shule_granary_day', "location": SCENE_LOCATION, "lighting": SCENE_LIGHT,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"] if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9 整场戏模式：一场戏一次生成，同一段生成里原生多镜头切换、多人同框对戏、有动机的运镜
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77711, length=277, refs=["shen", "qian"], emotion="setup",
        sound="Boots crunching red clay, wind through hay sheds, distant cart wheels.",
        beats=[
            {"at": 0.0, "focus": "shen", "scale": "medium_wide", "id_check": False,
             "camera": "Medium-wide handheld tracking shot following {shen} from the front as he strides across the red-clay wagon ruts",
             "action": "{shen} walks briskly toward the towering alfalfa stacks while {qian} hurries after him, bowing and smiling nervously"},
            {"at": 2.4, "speaker": "qian", "focus": "qian",
             "camera": "Chest-up close-up of {qian}, his face large in frame; the camera drifts slightly with him",
             "action": "{qian} spreads his hands toward the sealed bales with forced hospitality, blinking fast",
             "line": "沈啬夫，官仓头等苜蓿都有封签，绝无差错！", "tone": "slick, over-eager, nervous"},
            {"at": 6.6, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}, his face large in frame; the camera pushes in slowly",
             "action": "{shen} tugs one hemp knot on a bale, glances at it, then lifts his calm eyes to Qian",
             "line": "官仓草捆都是死扣，为何贡马这一垛，全系活结？", "tone": "calm, razor-sharp"},
        ],
    ),
    _scene(
        idx=2, seed=77712, length=260, refs=["feng", "qian"], emotion="reveal",
        sound="A blade slicing hemp rope, hay spilling, a sharp gasp.",
        beats=[
            {"at": 0.0, "speaker": "feng", "focus": "feng",
             "camera": "Low-angle chest-up close-up of {feng}, his face large in frame; handheld",
             "action": "{feng} shoulders forward and draws his iron ring-pommel sword with grim decisiveness",
             "line": "少废话！老子一刀割开看个明白！", "tone": "gruff, impatient"},
            {"at": 3.6, "no_face": True,
             "camera": "Extreme close-up insert of the alfalfa bale; the camera pushes in slightly",
             "action": "the iron blade slices the bale open and dry hay spills out, revealing brick-red clay and dark-purple seeds hidden inside"},
            {"at": 5.8, "speaker": "qian", "focus": "qian",
             "camera": "High-angle chest-up close-up of {qian}, his face large in frame; the camera shakes slightly as he stumbles back",
             "action": "{qian} jolts backward, face draining pale, hands raised in panic",
             "line": "冤枉啊！这批草昨夜原封进库，我根本没拆过！", "tone": "panicked, pleading"},
        ],
    ),
    _scene(
        idx=3, seed=77713, length=243, refs=["zhao", "shen"], emotion="climax",
        sound="Running footsteps, a sudden whoosh of fire, crackling flames, shouting.",
        beats=[
            {"at": 0.0, "speaker": "zhao", "focus": "zhao",
             "camera": "Handheld chest-up close-up of {zhao} as he runs in and stops, his face large in frame",
             "action": "{zhao} catches his breath and jerks his thumb back toward the rear storehouse",
             "line": "啬夫，仓后有新火油痕，有人想烧仓灭口！", "tone": "urgent, breathless"},
            {"at": 4.8, "speaker": "shen", "focus": "shen", "scale": "medium_wide",
             "camera": "Medium-wide shot; the camera whips toward the rear shed then holds on {shen}",
             "action": "dark smoke and orange flames burst from the rear timber shed behind the hay stacks; {shen} spins around and points at the fire",
             "line": "钱仓曹是替罪羊——快抢出粮册！", "tone": "sharp, commanding"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_SHULE_DAY,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical frontier mystery film score, "
    "crisp dry morning pipa ostinato and tense woodblock rhythm building investigative discovery, "
    "erupting into urgent frantic percussion and soaring dramatic strings at the granary arson cliffhanger; "
    "purely instrumental, no vocals, generous midrange space for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 3
MOTION_STRIP_SPEAKER = "qian"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
