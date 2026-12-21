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
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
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


# v4.0 整场戏模式（二轮编剧精修版）：修掉度量衡与火后湿墨硬伤（改西汉三十斤+刀刮新竹茬）、铜牌隐袖防穿帮、暗纹官印避乱码
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77811, length=328, refs=["zhao", "suhe"], emotion="setup",
        sound="Smoldering charred beams crackling, coughing in drifting grey woodsmoke, scorched bamboo ledgers slamming onto wood.",
        beats=[
            {"at": 0.0, "speaker": "zhao", "focus": "zhao", "scale": "medium_wide",
             "camera": "Dynamic handheld medium-wide shot pushing through drifting smoke and falling ash as {zhao} bursts into the charred yard",
             "action": "{zhao} slams three scorched bamboo ledger bundles onto the wooden tally table, coughing in the haze",
             "line": "火压住了！焦账抢出来了！", "tone": "breathless, urgent"},
            {"at": 3.4, "speaker": "zhao", "focus": "zhao", "scale": "closeup",
             "camera": "Tight handheld close-up of {zhao} wiping soot from his cheek and lowering his voice toward {suhe}",
             "action": "{zhao} half-flashes a blackened bronze waist tally from inside his fist, then quickly tucks it into his tunic out of sight",
             "line": "纵火贼翻墙跑时，灰堆里掉下块军牌！", "tone": "low, urgent"},
            {"at": 8.0, "speaker": "suhe", "focus": "suhe", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {zhao} onto {suhe} stepping up to the table with her herbal satchel",
             "action": "{suhe} wipes herb stain from her fingers, brow furrowing with sudden insight",
             "line": "头马灌过甘草汤保住命了——可毒只放了半捆！", "tone": "quick, clinical, alert"},
        ],
    ),
    _scene(
        idx=2, seed=77812, length=362, refs=["shen", "suhe"], emotion="tension",
        sound="Charred bamboo slips unrolling with a dry clatter, fingernail scraping fresh pale bamboo fibers, bronze steelyard clinking.",
        beats=[
            {"at": 0.0, "no_face": True, "scale": "extreme_closeup",
             "camera": "100mm macro insert tracking slowly along the soot-blackened Western Han bamboo ledger slips",
             "action": "a weathered thumb scrapes along one charred slip, exposing bright pale freshly knife-shaved bamboo wood where an old numeral was erased"},
            {"at": 2.6, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Slightly low-angle close-up of {shen} leaning over the scorched bamboo slips in hazy midday light; the camera pushes in smoothly",
             "action": "{shen} tilts the scraped bamboo slip so {suhe} can see the pale fresh knife marks against the fire-blackened surface",
             "line": "每捆三十斤，这行刀刮新竹茬还没熏黑——", "tone": "calm, cutting"},
            {"at": 7.4, "speaker": "suhe", "focus": "suhe", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {shen} onto {suhe}; her eyes widen as the scheme clicks into focus",
             "action": "{suhe} glances from the scraped slip to the bronze steelyard resting beside it",
             "line": "毒马只为拖住商队，真要遮的是短斤军粮！", "tone": "sharp, realizing"},
            {"at": 11.8, "speaker": "shen", "focus": "shen", "scale": "medium",
             "camera": "Medium shot gliding smoothly left across the smoking ledger table framing {shen} and {suhe}",
             "action": "{shen} rolls the scraped bamboo slip shut and lifts his calm gaze across the yard",
             "line": "懂马毒又改官账——贼就在院里。", "tone": "ice-cold, certain"},
        ],
    ),
    _scene(
        idx=3, seed=77813, length=328, refs=["shen", "feng"], emotion="twist",
        sound="Heavy leather armor creaking, boots grinding ash, tense silence broken by dry desert wind.",
        beats=[
            {"at": 0.0, "speaker": "feng", "focus": "feng", "scale": "medium",
             "camera": "Medium handheld shot tracking {feng} striding up to the tally table, hand resting near his belt hilt",
             "action": "{feng} plants one gloved palm on the table edge and glares across at {shen}",
             "line": "刚灭火就盯着我——怀疑这火与护马队有关？", "tone": "loud, defensive, bristling"},
            {"at": 4.6, "speaker": "shen", "focus": "shen", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {feng}'s armored shoulder onto {shen}; the camera pushes in steadily",
             "action": "{shen} slides only the knife-scraped bamboo slip across the table toward Feng without blinking",
             "line": "我只说账被人刮改过，还没提护马队——冯司马何必心急？", "tone": "measured, devastating"},
            {"at": 9.4, "speaker": "feng", "focus": "feng", "scale": "closeup",
             "camera": "Tight handheld close-up arcing slightly left around {feng}; his jaw locks hard",
             "action": "{feng} snorts harshly, sweeps his cloak back, and turns sharply to stalk away across the dusty yard",
             "line": "少跟我耍文官心眼！有实据再拿人！", "tone": "cornered, harsh"},
        ],
    ),
    _scene(
        idx=4, seed=77814, length=328, refs=["shen", "zhao", "suhe"], emotion="reveal",
        sound="A bronze tally clinking softly on wood, low urgent whispers, footsteps fading across the courtyard.",
        beats=[
            {"at": 0.0, "no_face": True, "scale": "extreme_closeup",
             "camera": "100mm macro insert as a thumb wipes grey soot off a dark Han bronze waist tally in hazy sunlight",
             "action": "a distinctive carved Han imperial tiger-and-grain relief emblem emerges cleanly on the patinated bronze surface"},
            {"at": 3.0, "speaker": "zhao", "focus": "zhao", "scale": "medium",
             "camera": "Medium close-up of {zhao} leaning in beside {shen} and {suhe} after Feng walks out of earshot",
             "action": "{zhao} points at the tiger-and-grain relief emblem and glances toward the courtyard gate",
             "line": "啬夫，这是长安军粮署暗纹铜牌——冯彪腰上真少一副！", "tone": "urgent, low"},
            {"at": 8.0, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Tight low-angle close-up of {shen}; the camera glides slowly right",
             "action": "{shen} tucks the bronze tally deep into his sleeve and turns to {zhao} and {suhe} with quiet resolve",
             "line": "现在拿他，他定会咬死不认。今晚空槽设伏，引蛇出洞！", "tone": "quiet, decisive"},
        ],
    ),
    _scene(
        idx=5, seed=77815, length=277, refs=["feng", "shen"], emotion="climax",
        sound="Distant woodsmoke crackling, slow tense cello pulse, leather belt creaking.",
        beats=[
            {"at": 0.0, "focus": "feng", "scale": "medium",
             "camera": "Medium handheld shot drifting past stacked charred bales to frame {feng} alone beside the water trough",
             "action": "{feng} drops his left hand to his waist belt, fingers brushing the empty leather thong where his bronze tally hung; his eyes snap wide and dart back toward the charred ash pile"},
            {"at": 5.2, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Tight close-up of {shen} watching silently from the doorway shadow; the camera pushes in slowly",
             "action": "{shen}'s calm eyes lock onto {feng}'s empty belt loop, quiet certainty settling across his face",
             "line": "发现铜牌丢了……今晚他必回来毁证，正好人赃并获。", "tone": "whisper-calm, absolute"},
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
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "shen"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
DRAFT_TAKES = 4
REFINE_TAKES = 1
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
