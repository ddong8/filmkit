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
FILM_TITLE = "汗血骤毙，盐霜藏毒"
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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with calm analytical poise, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical authority, zero regional accent",
    "feng": "gruff, booming, hot-tempered 38-year-old mainland Chinese frontier cavalry officer voice speaking crisp standard Mainland Mandarin with fierce protective anger, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77601, "speaker": "", "cast": ["冯彪"], "refs": [], "keyframe_refs": ["feng"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "at_prop",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "汗血头马骤然软倒马槽",
        "line": "",
        "overlay": "第六集 · 第二单元《贡马绝粮案》· 汗血骤毙",
        "must_show_events": [
            "inside the golden-dusk ochre stable courtyard of Xuanquan Post, armored escort captain Feng Biao rushes to kneel beside a prized dark-chestnut Ferghana tribute stallion that has suddenly collapsed trembling onto the straw beside an overturned wooden fodder trough with faint foam at its muzzle"
        ],
        "first_frame_prompt": (
            "Dramatic 28mm wide low-angle prestige historical cinema opening shot inside the dusty ochre rammed-earth stable courtyard of Xuanquan Post at golden desert dusk: "
            "ONLY ONE human figure in frame — burly leather-armored Han escort captain Feng Biao rushing down on one knee beside a majestic dark-chestnut Ferghana tribute horse slumped weakly onto scattered straw beside a wooden fodder trough, "
            "warm sunset light and flickering bronze stable lanterns catching swirling straw dust — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CRISIS OPENING SHOT pushing sharply closer with ZERO jump cuts and ONLY ONE human character in frame: "
            "burly escort captain Feng Biao drops swiftly to one knee gripping the bridle of the prized dark-chestnut Ferghana tribute stallion as it shudders weakly onto the straw beside the timber fodder trough in swirling dusk dust."
        ),
        "sound": "Distressed heavy horse whinny and muffled thud into straw, clatter of leather armor kneeling rapidly.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77602, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "feng", "min_id": 0.65, "extract_anchor": "feng", "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "汉代皮甲押马校尉",
        "line": "大宛汗血贡马一进驿就倒！你投的毒？！",
        "first_frame_prompt": (
            "Steady 50mm low-angle waist-up cinema medium shot inside the dusty golden-dusk stable courtyard: "
            "burly fierce escort captain Feng Biao in dark leather Han armor striding upright gripping his iron sword hilt, "
            "glaring furiously off-screen left toward Shen Gui in warm dusk lantern light"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}); <Picture 2> is the forged iron ring-pommel Han sword.",
        "action": (
            "Steady 50mm low-angle medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Feng Biao (<Picture 1>) clamps a rough hand onto his iron sword hilt (<Picture 2>) and glares furiously off-screen left accusing Xuanquan Post of poisoning the imperial tribute stallion."
        ),
        "tone": "gruff, furious, accusing military panic",
        "sound": "Heavy leather armor creak, tense dusk courtyard wind.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 77603, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 97, "duration": 4.0,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "汉代粗布短褐",
        "line": "放屁！饮马水咱自己喝，草料刚拆封没上槽！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm dusk stable courtyard: "
            "earnest young soldier Zhao Hu in earthy brown coarse hemp Han tunic and black cloth cap stepping defensively forward against blurred wooden stable posts, "
            "indignant loyal eyes locked sharply off-screen right"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) bristles in honest indignation, shakes his head firmly and snaps back off-screen right defending the courier post's innocence."
        ),
        "tone": "indignant, crisp, honest frontier-soldier defiance",
        "sound": "Restless horse snorts in stable background, dusk courtyard breeze.",
        "emotion": "tension",
    },
    {
        "idx": 4, "seed": 77604, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"], "prop_refs": ["prop_hoof_clay"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "靛灰粗麻汉代医女服",
        "line": "别吵！马还有救！但毒不在水里，在草料盐霜里！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the golden-dusk stable courtyard lit by warm bronze lantern: "
            "calm observant frontier apothecary Su He in muted indigo-grey coarse linen Han tunic holding a wooden inspection tray containing white salt-crusted dried alfalfa stalks and dark purple seed pods, "
            "looking sharply off-screen left with urgent clinical authority"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}); <Picture 2> is the wooden tray with salt-crusted alfalfa and red hoof clay.",
        "action": (
            "Steady 50mm medium shot holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) raises the wooden inspection tray (<Picture 2>) cleanly into the warm lantern light, cuts cleanly through the argument and delivers her urgent veterinary diagnosis."
        ),
        "tone": "urgent, calm, commanding medical authority",
        "sound": "Dry rustle of crisp salted alfalfa stalks, flickering lantern warmth.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 77605, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_hoof_clay", "prop_han_knife"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 61, "duration": 2.5,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "书刀挑验毒苜蓿盐霜与马蹄赤土",
        "line": "",
        "overlay": "苜蓿夹着芒硝白霜与紫毒籽 · 槽边更遗落一团疏勒河赤土",
        "must_show_events": [
            "a single weathered male hand using the patinated bronze ring-handled Han scribe knife tip to part white salt-crusted dry alfalfa stalks on the wooden tray, revealing dark purple toxic locoweed seeds right beside a stark clump of dried brick-red oasis clay scraped from the stallion's hoof, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro forensic insert shot on a rough weathered wooden tray in warm golden bronze lantern light: "
            "ONLY ONE weathered male hand holding the patinated dark-bronze Han ring-handled scribe knife parting glistening white salt-crusted dry alfalfa stalks to cleanly expose tiny dark-purple toxic desert seed pods lying directly beside a vivid clump of brick-red dried oasis clay — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact wooden tray holding brick-red hoof clay and salt-crusted alfalfa; <Picture 2> is the bronze Han scribe knife.",
        "action": (
            "Locked-off 100mm static macro forensic insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "the weathered hand smoothly parts the glistening white salt-crusted alfalfa stalks (<Picture 1>) with the bronze Han scribe knife (<Picture 2>) tip, revealing dark-purple toxic seeds right beside the vivid clump of brick-red clay under warm flickering lantern glow."
        ),
        "sound": "Dry crisp crackle of salted alfalfa stalks parted by bronze knife blade in sudden hush.",
        "emotion": "reveal",
    },
    {
        "idx": 6, "seed": 77606, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "玄褐麻布汉代公服",
        "line": "悬泉置全是黄沙碱土，马蹄底下的赤泥，从哪沾的？",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the dusk-lit stable courtyard: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up against shadowed timber beams and glowing wall lantern, "
            "calm piercing gaze angled squarely off-screen right putting escort captain Feng Biao on the defensive"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) glances down once at the red clay clump then lifts his razor-calm penetrating eyes straight off-screen right, asking his devastating factual question without raising his voice."
        ),
        "tone": "calm, razor-sharp, understated courtroom-grade questioning",
        "sound": "Sudden tense courtyard stillness, flickering oil lantern crackle.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77607, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"],
        "arcface_ref": "feng", "use_anchor": "feng", "min_id": 0.65, "length": 97, "duration": 4.0,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "汉代皮甲押马校尉",
        "line": "赤土……这批草刚从效谷官仓调来，马也在那歇过！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up inside the dusk-lit stable courtyard: "
            "escort captain Feng Biao in dark leather Han armor framed strictly from chest up, his earlier rage freezing into stark stunned disbelief as his heavy brows knit staring off-screen left"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Feng Biao (<Picture 1>) drops his hostility in sudden shock, eyes widening as he realizes the unmistakable red clay comes only from the official grain relay station twenty miles west."
        ),
        "tone": "stunned, gruff, suddenly shaken realization",
        "sound": "Heavy breath escaping in quiet twilight wind.",
        "emotion": "twist",
    },
    {
        "idx": 8, "seed": 77608, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 93, "duration": 3.9,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "xuanquan_stable_dusk", "location": "悬泉置黄昏驿马大院", "outfit": "玄褐麻布汉代公服",
        "line": "苏合救马！封锁消息，今夜随我突袭效谷官仓！",
        "outro": "第六集完 · 赤泥指西路，毒草藏官仓",
        "foley_cues": [{"type": "low_drone", "at": 0.20, "gain": 0.65}],
        "first_frame_prompt": (
            "Atmospheric 28mm wide low-angle prestige cinema closing shot inside the glowing lantern-lit ochre stable courtyard at deep twilight: "
            "ONLY ONE commanding foreground figure — magistrate Shen Gui standing resolutely beside the stacked alfalfa bales gazing west toward the open desert twilight gate as amber lantern light catches his dark charcoal hemp Han robe — STRICTLY NO crowded faces"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CLOSING SHOT pushing gently forward with ZERO jump cuts: "
            "standing resolutely amid stacked fodder bales bathed in deep twilight bronze lantern light, magistrate Shen Gui (<Picture 1>) turns steadily toward the western desert horizon and delivers his crisp investigation order."
        ),
        "tone": "firm, steady, commanding investigative momentum",
        "sound": "Deep resonant Chinese cello pulse rising over twilight desert wind.",
        "emotion": "climax",
    },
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
COLOR_ANCHOR_SHOT = 6
MOTION_STRIP_SPEAKER = "feng"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
