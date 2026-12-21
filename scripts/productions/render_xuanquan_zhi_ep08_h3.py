#!/usr/bin/env python3
"""《悬泉置》第 8 集《火抢粮册，账目露贼》(xuanquan_zhi_ep08) —— 第二单元《贡马绝粮案》核心破局篇。

跨集连戏严格承接第 7 集《马蹄红泥，驿路溯源》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_feng / char_qian，零新脸穿帮；
2. 紧接疏勒河官粮仓起火，赵虎冒火抢出半焦《草料秤重流水简》，沈归借算学毒眼当场核出「每捆多出三斗」的掉包铁证，同时苏合赶到确认汗血马已服解毒药汤保住性命，直指押运队内部掉包黑手！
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
EPISODE_SLUG = "ep08"
EPISODE_NUM = 8
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep08"
FILM_TITLE = "火抢粮册，账目露贼"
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
EP07_DIR = ROOT / "films" / "xuanquan_zhi_ep07"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "shule_granary_smoke": {
        "name": "疏勒河官粮仓扑火后焦烟大院",
        "path": ASSETS_DIR / "scene_shule_granary_smoke.jpg",
        "description": (
            "Authentic Western Han Dynasty Shule River red-clay official fodder granary yard immediately after an arson fire was beaten back at noon, "
            "charred smoldering timber beams and thin curling grey smoke rising from one blackened rear shed against bright hazy Gobi desert sky, "
            "a heavy wooden official tally table dragged into the sunlit courtyard holding a bronze steelyard scale and soot-smudged bamboo ledger bundles"
        ),
        "lighting": "hazy bright desert midday sun filtering through drifting grey woodsmoke across red-clay courtyard",
        "weather": "dry hazy smoky desert noon",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_soot_ledger": {
        "name": "火场抢出焦边草料秤重汉简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_soot_ledger.jpg",
        "description": (
            "authentic Western Han Dynasty unrolled wooden bamboo accounting ledger scorched black along its bottom edge from fire rescue, "
            "showing neat Han clerical ink weight columns and a freshly scraped-and-overwritten ink alteration beside a red wax seal stamp"
        ),
    },
    "prop_copper_tally": {
        "name": "长安军粮署暗纹铜牌",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_copper_tally.jpg",
        "description": (
            "authentic Western Han Dynasty heavy patinated dark-bronze rectangular waist tally plaque half-blackened with fire soot, "
            "engraved cleanly with archaic Han seal script and a tiny stylized Chang'an grain-granary wheat-and-bird crest"
        ),
    },
}

LOOK_SHEN = (
    "33-year-old sharp composed Western Han Dynasty Chinese frontier courier magistrate Shen Gui, "
    "authentic weathered Han Chinese bone structure, neatly bound dark hair wrapped in a matte dark-brown hemp cloth Han Ze headscarf, calm observant eyes, sun-weathered dry matte bronze skin with zero beauty filter, "
    "wearing authentic muted charcoal-brown coarse hemp Western Han official cross-collar robe (Shenyi) trimmed with dark crimson edging and wide woven leather belt"
)
LOOK_ZHAO = (
    "24-year-old earnest resilient Western Han Dynasty Dunhuang frontier garrison courier soldier Zhao Hu, "
    "sun-tanned youthful mainland Han Chinese face with faint smudge of fire soot on cheek, firm jawline and loyal eyes, dry natural matte skin, wearing matte dark-black cloth Han soldier cap (Jie Ze), "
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
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and calculating fierce eyes, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "hazy bright desert midday sun filtering through light woodsmoke inside the Shule River granary yard, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "hazy bright desert midday sun filtering through light woodsmoke inside the Shule River granary yard, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "hazy bright desert midday sun filtering through light woodsmoke inside the Shule River granary yard, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "feng": {
        "character_desc": "38-year-old burly fierce Western Han Tribute Horse Escort Captain Feng Biao",
        "outfit_desc": "dusty dark-lacquered leather Han military armor over coarse crimson-brown tunic",
        "scene_lighting": "hazy bright desert midday sun filtering through light woodsmoke inside the Shule River granary yard, weathered dry matte skin",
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

STYLE_GRANARY_SMOKE = (
    "Prestige Chinese historical investigative cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Hexi frontier noon realism), "
    "inside the hazy smoke-drifting Shule River red-clay granary yard immediately after an arson attack "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with ice-cold arithmetic deduction, zero regional accent",
    "zhao": "firm, earnest, breathless 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin after fighting fire, zero regional accent",
    "suhe": "clear, calm, relieved yet urgent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with crisp medical clarity, zero regional accent",
    "feng": "gruff, loud, defensive 38-year-old mainland Chinese cavalry escort officer voice shifting from righteous bluff to cornered alarm, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "feng": "Feng Biao", "qian": "Quartermaster Qian"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("feng", globals().get("LOOK_FENG")), ("qian", globals().get("LOOK_QIAN"))) if v}
SCENE_LOCATION = 'the Shule River granary yard right after an arson fire: charred timber beams, thin grey smoke, a wooden tally table with a bronze steelyard and soot-smudged bamboo ledgers'
SCENE_LIGHT = 'hazy bright desert midday sun through drifting grey woodsmoke'


def _scene(**kw: Any) -> dict[str, Any]:
    base = {
        "scene_id": 'shule_granary_smoke', "location": SCENE_LOCATION, "lighting": SCENE_LIGHT,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"] if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9 整场戏模式：一场戏一次生成，同一段生成里原生多镜头切换、多人同框对戏、有动机的运镜
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77811, length=260, refs=["zhao", "suhe"], emotion="setup",
        sound="Smoldering wood crackle, coughing, ledgers thumping onto a table.",
        beats=[
            {"at": 0.0, "focus": "zhao", "scale": "medium_wide", "id_check": False,
             "camera": "Medium-wide handheld shot pushing in through drifting smoke",
             "action": "{zhao} emerges from the smoke carrying scorched bamboo ledger bundles and drops them onto the tally table"},
            {"at": 2.2, "speaker": "zhao", "focus": "zhao",
             "camera": "Chest-up close-up of {zhao}, his soot-streaked face large in frame",
             "action": "{zhao} wipes soot from his cheek and holds up a blackened bronze waist tally",
             "line": "火压住了！纵火贼翻墙跑，掉下块铜牌！", "tone": "breathless, urgent"},
            {"at": 6.4, "speaker": "suhe", "focus": "suhe",
             "camera": "Over-the-shoulder chest-up close-up from behind Zhao Hu onto {suhe}, her face large in frame",
             "action": "{suhe} hurries up wiping her hands, nods with relief",
             "line": "头马灌过甘草汤保住命了！毒只放半捆！", "tone": "quick, clinical, relieved"},
        ],
    ),
    _scene(
        idx=2, seed=77812, length=260, refs=["shen", "feng"], emotion="twist",
        sound="Bamboo slips rustling, a finger tapping wood, tense breathing.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Extreme close-up insert of the scorched bamboo ledger; the camera tracks down slowly",
             "action": "one weathered finger slides down the soot-rimmed bamboo slips and taps twice on a line of still-damp ink"},
            {"at": 2.2, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}, his face large in frame",
             "action": "{shen} looks up from the ledger and his calm eyes sweep the yard",
             "line": "每捆重三斗，墨色还潮——贼就在院里！", "tone": "calm, cutting"},
            {"at": 6.4, "speaker": "feng", "focus": "feng",
             "camera": "Over-the-shoulder chest-up close-up from behind Shen Gui onto {feng}, his face large in frame; the camera pushes in",
             "action": "{feng} stiffens, his jaw tightens and he steps closer",
             "line": "你怀疑有人冒我签押，偷换了贡草？！", "tone": "stunned, defensive"},
        ],
    ),
    _scene(
        idx=3, seed=77813, length=175, refs=["shen", "feng"], emotion="climax",
        sound="Wind rising through smoke, a low cello pulse.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen}; the camera pushes in slowly",
             "action": "{shen} raises the blackened bronze tally into the hazy sunlight and turns it so the engraving catches the light",
             "line": "这块铜牌属长安军粮署——今晚引蛇出洞！", "tone": "quiet, decisive"},
            {"at": 4.8, "focus": "feng",
             "camera": "Close-up of {feng}, handheld",
             "action": "{feng}'s eyes flick down to his own belt for a split second, then he looks away"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_GRANARY_SMOKE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical conspiracy thriller film score, "
    "smoldering post-fire percussion pulse and sharp analytical guqin harmonics shifting into a dark weighty brass and low cello revelation theme linking frontier sabotage to imperial Chang'an; "
    "purely instrumental, no vocals, wide midrange clarity for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 5
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
