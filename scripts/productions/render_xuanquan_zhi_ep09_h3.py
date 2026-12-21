#!/usr/bin/env python3
"""《悬泉置》第 9 集《夜设空槽，引蛇出洞》(xuanquan_zhi_ep09) —— 第二单元《贡马绝粮案》夜战收网篇。

跨集连戏严格承接第 8 集《火抢粮册，账目露贼》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_feng / char_qian；
2. 当夜沈归故意放风称「头马毒发难救、焦册藏在正堂」，实则携赵虎、苏合在悬泉置后院马厩布下空槽局，静待企图二次下毒灭口的真正内鬼自投罗网！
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
EPISODE_SLUG = "ep09"
EPISODE_NUM = 9
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep09"
FILM_TITLE = "夜设空槽，引蛇出洞"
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
    "xuanquan_courtyard_night": {
        "name": "悬泉置子夜诱敌后院马厩",
        "path": ASSETS_DIR / "scene_xuanquan_courtyard_night.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang Xuanquan Courier Post shadowed rear timber stable yard at silent desert midnight under cold silver moonlight, "
            "rough wooden horse trough laid cleanly as bait beside dark ochre rammed-earth walls and stacked hay bales, faint warm bronze lantern glow hidden behind a closed wooden shutter"
        ),
        "lighting": "stark cold silver-blue desert moonlight shadows contrasting with sudden warm amber bronze lantern light",
        "weather": "silent chilly desert midnight",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_copper_tally": {
        "name": "长安军粮署暗纹铜牌",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_copper_tally.jpg",
        "description": "authentic Western Han Dynasty heavy patinated dark-bronze rectangular waist tally plaque engraved with archaic Han seal script and Chang'an grain-granary crest",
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
LOOK_SUHE = (
    "26-year-old sharp composed Western Han Dynasty Hexi frontier female apothecary Su He, "
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and composed frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
    "dark hair neatly parted and tied in a practical low braided Han knot wrapped with plain undyed hemp cloth, "
    "wearing authentic muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown cloth sash"
)
LOOK_FENG = (
    "38-year-old burly fierce Western Han Dynasty Imperial Tribute Horse Escort Captain Feng Biao, "
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and cold guilty eyes revealed beneath his rough soldier facade, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "cold desert moonlight and warm amber bronze lantern glow inside Xuanquan Post rear stable yard at midnight, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "cold desert moonlight and warm amber bronze lantern glow inside Xuanquan Post rear stable yard at midnight, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "cold desert moonlight and warm amber bronze lantern glow inside Xuanquan Post rear stable yard at midnight, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "feng": {
        "character_desc": "38-year-old burly Western Han Tribute Horse Escort Captain Feng Biao revealed as covert saboteur",
        "outfit_desc": "dusty dark-lacquered leather Han military armor over coarse crimson-brown tunic",
        "scene_lighting": "cold desert moonlight abruptly cut by warm amber lantern beam inside Xuanquan Post rear stable yard at midnight, weathered dry matte skin",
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
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("suhe", EP02_DIR), ("feng", EP06_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
    {"name": "冯彪", "look": LOOK_FENG, "voice": "zh-CN-YunjianNeural"},
]

STYLE_NIGHT_TRAP = (
    "Prestige Chinese historical noir-suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic grain, gritty authentic Western Han desert midnight realism), "
    "inside the moonlit shadowed rear stable yard of Xuanquan Post cut sharply by warm amber bronze ambush lanterns "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with icy checkmate calm, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fearless steel command, zero regional accent",
    "suhe": "clear, calm, sharp 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with cool clinical proof, zero regional accent",
    "feng": "gruff, menacing, cornered 38-year-old mainland Chinese cavalry officer voice dropping all pretense into bitter dangerous ruthlessness, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "feng": "Feng Biao", "qian": "Quartermaster Qian"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("feng", globals().get("LOOK_FENG")), ("qian", globals().get("LOOK_QIAN"))) if v}
SCENE_LOCATION = 'the shadowed rear stable yard of Xuanquan Post at midnight: a rough wooden horse trough laid as bait, dark ochre rammed-earth walls, stacked hay'
SCENE_LIGHT = 'cold silver-blue moonlight with sudden warm amber lantern light'


def _scene(**kw: Any) -> dict[str, Any]:
    base = {
        "scene_id": 'xuanquan_courtyard_night', "location": SCENE_LOCATION, "lighting": SCENE_LIGHT,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"] if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9 整场戏模式：一场戏一次生成，同一段生成里原生多镜头切换、多人同框对戏、有动机的运镜
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77911, length=260, refs=["feng", "shen"], emotion="tension",
        sound="Soft footsteps on straw, a shutter banging open, lantern flare, night wind.",
        beats=[
            {"at": 0.0, "focus": "feng", "scale": "wide", "id_check": False,
             "camera": "Wide shot in moonlight; the camera creeps forward slowly",
             "action": "{feng} sneaks up to the empty horse trough clutching a small clay fire-oil flask, glancing over his shoulder"},
            {"at": 2.4, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen} as he steps into a sudden amber lantern beam, his face large in frame",
             "action": "{shen} holds up the blackened bronze tally, eyes steady on Feng",
             "line": "冯司马，火场掉的军粮铜牌，你腰上还缺一块！", "tone": "calm, cold, certain"},
            {"at": 7.4, "speaker": "feng", "focus": "feng",
             "camera": "Slightly high-angle chest-up close-up of {feng}, his face large in frame; handheld",
             "action": "{feng} freezes, then his face hardens into bitter fury and he snorts",
             "line": "一块破铜就想诈我？找死！", "tone": "low, venomous"},
        ],
    ),
    _scene(
        idx=2, seed=77912, length=260, refs=["suhe", "zhao", "feng"], emotion="climax",
        sound="A sword scraping from its sheath, boots planting, tense breathing.",
        beats=[
            {"at": 0.0, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe} in lantern light, her face large in frame",
             "action": "{suhe} steps out from behind the hay and points at the empty trough",
             "line": "槽是空的！你毒马嫁祸都护府，早漏底了！", "tone": "clear, resolute"},
            {"at": 4.6, "no_face": True,
             "camera": "Close-up insert of a hand on a sword grip",
             "action": "a weathered hand snaps an iron ring-pommel sword upward and the blade flashes in amber lantern light"},
            {"at": 6.2, "speaker": "zhao", "focus": "zhao",
             "camera": "Low-angle chest-up close-up of {zhao}, his face large in frame; the camera pushes in",
             "action": "{zhao} plants his feet and levels the sword at Feng",
             "line": "放下火油罐！敢动半步，老子卸了你胳膊！", "tone": "fearless, loud"},
        ],
    ),
    _scene(
        idx=3, seed=77913, length=158, refs=["feng"], emotion="climax",
        sound="A clay flask thudding onto straw, a low chilling breath, wind.",
        beats=[
            {"at": 0.0, "speaker": "feng", "focus": "feng",
             "camera": "Low-angle chest-up close-up of {feng}, his face large in frame; the camera pushes in slowly",
             "action": "{feng} lets the oil flask drop from his fingers, then a cold fatalistic smile spreads across his face",
             "line": "抓我又如何？长安要断河西粮，你挡不住！", "tone": "chilling, mocking"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_NIGHT_TRAP,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han midnight noir ambush film score, "
    "minimal silent desert wind and stalking low cello pizzicato exploding into sharp tense Chinese drums and gleaming metallic tension as the trap springs, "
    "ending on a dark ominous imperial brass and bronze chime cliffhanger chord; purely instrumental, no vocals, clean midrange space for Mandarin speech"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 2
MOTION_STRIP_SPEAKER = "feng"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
