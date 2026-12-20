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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with icy checkmate calm, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fearless steel command, zero regional accent",
    "suhe": "clear, calm, sharp 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with cool clinical proof, zero regional accent",
    "feng": "gruff, menacing, cornered 38-year-old mainland Chinese cavalry officer voice dropping all pretense into bitter dangerous ruthlessness, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77901, "speaker": "", "cast": ["冯彪"], "refs": [], "keyframe_refs": ["feng"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "at_prop",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "子夜潜入空马槽摸毒囊",
        "line": "",
        "overlay": "第九集 · 子夜三更 · 夜设空槽",
        "must_show_events": [
            "creeping silently through stark blue moonlight into the quiet rear stable yard, burly escort captain Feng Biao alone steps up beside the wooden fodder trough drawing a dark oilskin flask from inside his leather armor — suddenly halting as bright warm lantern light floods across his stunned face from off-screen"
        ],
        "first_frame_prompt": (
            "Atmospheric 28mm wide low-angle prestige cinema midnight ambush opening shot inside the shadowed moonlit rear stable yard of Xuanquan Post: "
            "ONLY ONE figure in frame — burly escort captain Feng Biao in dark leather armor creeping stealthily beside the wooden horse trough pulling a dark pottery fire-oil flask from beneath his cloak in cold silver moonlight — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE MIDNIGHT AMBUSH SHOT pushing smoothly closer with ZERO jump cuts and ONLY ONE character in frame: "
            "escort captain Feng Biao creeps up to the silent wooden horse trough under cold silver moonlight, lifts a dark pottery fire-oil flask to pour onto the hay — then freezes rigidly as warm amber lantern shutters suddenly snap open illuminating his guilt."
        ),
        "sound": "Dead desert midnight quiet, soft stealthy leather boots on straw, sudden sharp click of bronze lantern shutters snapping open.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77902, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_copper_tally"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "玄褐麻布汉代公服",
        "line": "冯司马，火场掉的军粮铜牌，你腰上还缺一块！",
        "first_frame_prompt": (
            "Steady 50mm low-angle waist-up cinema medium shot inside the moonlit rear stable yard warmly lit by an open bronze lantern: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe stepping calmly out from behind the timber post holding up the blackened bronze Chang'an grain tally plaque, "
            "tranquil piercing eyes locked straight off-screen right onto Feng Biao"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the blackened Han bronze grain tally plaque.",
        "action": (
            "Steady 50mm low-angle medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Shen Gui (<Picture 1>) steps calmly into the amber lantern beam holding up the blackened bronze waist tally (<Picture 2>), blinking steadily as he nails Feng Biao red-handed."
        ),
        "tone": "calm, icy, devastating midnight checkmate poise",
        "sound": "Quiet desert midnight wind, soft metallic clink of bronze tally.",
        "emotion": "twist",
    },
    {
        "idx": 3, "seed": 77903, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"],
        "arcface_ref": "feng", "use_anchor": "feng", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "汉代皮甲现原形",
        "line": "一块破铜就想诈我？找死！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up bathed in harsh warm ambush lantern light against cold moonlit shadows: "
            "escort captain Feng Biao dropping his blustering loyal facade completely into grim cold ruthless fury staring off-screen left"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Feng Biao (<Picture 1>) drops all pretense in cold bitter fury, lets out a dark low snort and glares venomously off-screen left as his shoulder shifts toward his sword hilt."
        ),
        "tone": "bitter, gruff, icy cornered-wolf menace",
        "sound": "Sharp creak of heavy leather armor shifting, tense midnight stillness.",
        "emotion": "climax",
    },
    {
        "idx": 4, "seed": 77904, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "靛灰粗麻汉代医女服",
        "line": "槽是空的！你毒马嫁祸都护府，早漏底了！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the lantern-lit moonlit stable yard: "
            "calm frontier apothecary Su He in muted indigo-grey coarse linen Han tunic standing firmly beside Shen Gui, amber lamplight catching her clear righteous eyes angled off-screen right"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) fixes her clear resolute eyes off-screen right on Feng Biao and lays bare the entire political scheme behind poisoning the imperial tribute horses."
        ),
        "tone": "clear, sharp, righteous clinical condemnation",
        "sound": "Quiet desert midnight breeze, faint lantern flame flicker.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 77905, "speaker": "", "cast": ["赵虎"], "refs": [], "keyframe_refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "extreme_closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "环首刀锋寒光拦路",
        "line": "",
        "overlay": "四名驿卒刀锋合围，进退无路",
        "must_show_events": [
            "a single resolute hand slamming the forged dark-iron ring-pommel Han short sword squarely forward into the amber lantern beam so cold sharpened steel gleams razor-sharp across the dark courtyard frame, with zero awkward distortion"
        ],
        "first_frame_prompt": (
            "Ultra-clean 85mm locked macro weapon-draw insert shot in warm bronze lantern light against dark moonlit stable shadows: "
            "ONLY ONE weathered frontier-soldier right hand gripping the hemp-wrapped hilt of the authentic Western Han forged dark-iron ring-pommel short sword, raising the gleaming cold iron blade steadily across the lantern beam to cut off escape — STRICTLY NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact Western Han forged iron ring-pommel short sword.",
        "action": (
            "Locked-off 85mm static blade-gleam insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "the soldier's weathered grip snaps the forged iron ring-pommel Han short sword (<Picture 1>) briskly upward into the warm amber lantern beam, sending a razor flash of cold steel gliding across the dark night frame."
        ),
        "sound": "Razor-sharp ringing metallic slide of iron Han sword clearing leather scabbard.",
        "emotion": "climax",
    },
    {
        "idx": 6, "seed": 77906, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 85, "duration": 3.5,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "汉代短褐持刀合围",
        "line": "放下火油罐！敢动半步，老子卸了你胳膊！",
        "first_frame_prompt": (
            "Steady 50mm low-angle waist-up cinema medium shot inside the lantern-lit moonlit stable yard: "
            "fierce young soldier Zhao Hu planted squarely blocking the courtyard exit with drawn forged iron ring-pommel Han short sword aimed firmly off-screen right"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}); <Picture 2> is the forged iron ring-pommel Han sword.",
        "action": (
            "Steady 50mm low-angle medium shot holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) steps in solidly pointing his drawn iron ring-pommel Han sword (<Picture 2>) off-screen right, shouting his fearless arrest command."
        ),
        "tone": "fierce, crisp, unyielding frontier-soldier steel",
        "sound": "Firm boots planting on courtyard gravel, tense midnight wind.",
        "emotion": "climax",
    },
    {
        "idx": 7, "seed": 77907, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"],
        "arcface_ref": "feng", "use_anchor": "feng", "min_id": 0.65, "length": 97, "duration": 4.0,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置子夜后院马厩", "outfit": "汉代皮甲反派冷笑",
        "line": "抓我又如何？长安要断河西粮，你挡不住！",
        "outro": "第九集完 · 冯彪落网，幕后黑手直指长安",
        "foley_cues": [{"type": "low_drone", "at": 0.25, "gain": 0.72}],
        "first_frame_prompt": (
            "Dramatic 85mm low-angle chest-up cinema closing close-up in harsh warm lantern light against deep midnight indigo shadows: "
            "cornered captain Feng Biao slowly lowering his empty hands while a chilling defiant half-smile twists across his rugged face staring straight off-screen left"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}).",
        "action": (
            "Dramatic 85mm low-angle closing close-up pushing gently closer with ZERO jump cuts: "
            "Feng Biao (<Picture 1>) stops resisting, drops the fire-oil flask with a hollow thud off-screen and smiles with chilling fatalistic malice delivering his warning about the towering power waiting in Chang'an."
        ),
        "tone": "chilling, defiant, ominous dark warning",
        "sound": "Dull thud of pottery flask dropping onto straw, deep ominous Chinese bronze bell and low strings.",
        "emotion": "twist",
    },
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
