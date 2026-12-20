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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with ice-cold arithmetic deduction, zero regional accent",
    "zhao": "firm, earnest, breathless 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin after fighting fire, zero regional accent",
    "suhe": "clear, calm, relieved yet urgent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with crisp medical clarity, zero regional accent",
    "feng": "gruff, loud, defensive 38-year-old mainland Chinese cavalry escort officer voice shifting from righteous bluff to cornered alarm, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77801, "speaker": "", "cast": ["赵虎"], "refs": [], "keyframe_refs": ["zhao"], "prop_refs": ["prop_soot_ledger"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓扑火大院", "outfit": "赵虎冒烟冲出抢回焦边粮册",
        "line": "",
        "overlay": "第八集 · 火抢粮册，账目露贼",
        "must_show_events": [
            "emerging through drifting grey woodsmoke from the smoldering granary shed, soot-streaked soldier Zhao Hu strides swiftly to the sunlit courtyard table and sets down a scorched bamboo accounting ledger bundle intact"
        ],
        "first_frame_prompt": (
            "Dramatic 35mm low-angle medium-wide prestige historical cinema opening shot inside the hazy smoky Shule River red-clay granary yard: "
            "ONLY ONE person in frame — resolute young soldier Zhao Hu coughing lightly with soot streaks on his earthy hemp tunic striding boldly out of drifting grey smoke, "
            "slamming a scorched-edge Western Han bamboo accounting ledger bundle safely onto the sunlit foreground wooden table — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 35mm RESCUE OPENING SHOT pushing gently closer with ZERO jump cuts and ONLY ONE character in frame: "
            "emerging briskly from curling grey woodsmoke behind the charred timber shed, soldier Zhao Hu lays the scorched-edge bamboo accounting ledger squarely onto the courtyard timber table in bright hazy sun."
        ),
        "sound": "Crackling dying embers, heavy boots halting on red clay, solid thump of scorched bamboo scroll bundle dropped on wood.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77802, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"], "prop_refs": ["prop_copper_tally"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓大院", "outfit": "汉代短褐带烟尘",
        "line": "火压住了！纵火贼翻墙跑，掉下块铜牌！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up in hazy smoky desert sunlight: "
            "earnest young soldier Zhao Hu with faint fire soot on his cheek raising a blackened patinated Han bronze waist tally plaque clearly at chest level, "
            "looking urgently off-screen left toward Shen Gui"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}); <Picture 2> is the soot-blackened Han bronze grain tally plaque.",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) catches his breath, holds up the soot-stained bronze waist tally (<Picture 2>) recovered from the fleeing arsonist and reports briskly off-screen left."
        ),
        "tone": "breathless, urgent, proud frontier-soldier report",
        "sound": "Drifting smoky courtyard breeze, faint dying fire crackle.",
        "emotion": "reveal",
    },
    {
        "idx": 3, "seed": 77803, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓大院", "outfit": "靛灰粗麻汉代医女服",
        "line": "头马灌过甘草汤保住命了！毒只放半捆！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot in hazy sunlit granary courtyard: "
            "calm frontier apothecary Su He in muted indigo-grey coarse linen Han tunic having just ridden up from Xuanquan Post, "
            "warm relief mixing with sharp clinical warning in her eyes as she speaks straight off-screen right toward Shen Gui"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Steady 50mm sunlit medium shot holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) reports swiftly with calm clinical authority that the Ferghana tribute stallion survived thanks to licorice antidote, noting the exact lethal dosage was intentionally calculated only for the lead horse."
        ),
        "tone": "clear, relieved yet razor-sharp clinical warning",
        "sound": "Hazy desert wind, faint hoof scrape off-screen.",
        "emotion": "reveal",
    },
    {
        "idx": 4, "seed": 77804, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_soot_ledger"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 61, "duration": 2.5,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓公案", "outfit": "微距指认粮册刮改秤重与墨迹",
        "line": "",
        "overlay": "粮册「每捆三石二斗」被书刀刮改重添 · 实秤竟多出三斗夹层",
        "must_show_events": [
            "a single weathered male forefinger tapping squarely beside a visibly scraped-and-overwritten Han ink weight column on the scorched-edge wooden bamboo accounting ledger under hazy bright sunlight, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro forensic insert shot on the sunlit courtyard timber table: "
            "ONLY ONE weathered male forefinger pointing decisively beside a freshly scraped pale wood patch and darker overwritten black-ink weight tally column on the scorched-edge Western Han bamboo accounting ledger — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact scorched-edge Western Han bamboo accounting ledger showing scraped-and-overwritten weight figures.",
        "action": (
            "Locked-off 100mm static macro forensic accounting insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "the weathered male forefinger slides calmly down the soot-rimmed Han bamboo accounting ledger (<Picture 1>) and taps twice right beside the freshly scraped and overwritten weight entry."
        ),
        "sound": "Two crisp dry wooden finger taps on scorched bamboo slip in tense courtyard quiet.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 77805, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓大院", "outfit": "玄褐麻布汉代公服",
        "line": "每捆重三斗，墨色还潮——贼就在院里！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up in hazy smoky desert midday sun: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up against blurred drifting grey smoke and ochre walls, "
            "calm piercing gaze swinging squarely off-screen right with chilling arithmetic precision"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) looks calmly up from the scorched ledger and locks his razor-sharp eyes squarely off-screen right, pronouncing the damning arithmetic contradiction without raising his voice."
        ),
        "tone": "calm, surgical, devastating courtroom-math precision",
        "sound": "Sudden tense courtyard silence, soft drift of smoky wind.",
        "emotion": "twist",
    },
    {
        "idx": 6, "seed": 77806, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"],
        "arcface_ref": "feng", "use_anchor": "feng", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓大院", "outfit": "汉代皮甲押马校尉",
        "line": "你怀疑有人冒我签押，偷换了贡草？！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up in hazy smoky midday light: "
            "burly escort captain Feng Biao in dark leather Han armor framed strictly from chest up, heavy brows furrowing sharply in startled realization and wary tension staring off-screen left"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Feng Biao (<Picture 1>) blinks in sudden stunned realization, jaw tightening as he demands off-screen left whether someone inside his own escort forged his handover tally."
        ),
        "tone": "gruff, shaken, fierce growing realization",
        "sound": "Heavy leather armor creaking as shoulders tense.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77807, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_copper_tally"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "shule_granary_smoke", "location": "疏勒河官粮仓大院", "outfit": "玄褐麻布汉代公服",
        "line": "这块铜牌属长安军粮署——今晚引蛇出洞！",
        "outro": "第八集完 · 焦册算缺口，铜牌指长安",
        "foley_cues": [{"type": "low_drone", "at": 0.20, "gain": 0.72}],
        "first_frame_prompt": (
            "Dramatic 50mm low-angle waist-up cinema closing medium shot in hazy sunlit granary yard: "
            "magistrate Shen Gui in dark charcoal hemp Han robe holding up the soot-blackened patinated bronze Chang'an grain-bureau tally plaque squarely into a shaft of smoky midday sun, "
            "his steely penetrating eyes locking fiercely forward as thin smoke curls past behind him"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the soot-blackened Han bronze Chang'an grain tally plaque.",
        "action": (
            "Dramatic 50mm low-angle closing medium shot pushing slowly closer with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) elevates the blackened bronze Chang'an grain tally (<Picture 2>) cleanly into hazy midday sunlight, unveiling the Chang'an conspiracy behind the poisoned tribute horses and declaring his trap for tonight."
        ),
        "tone": "cold, steely, electrifying grand-conspiracy conviction",
        "sound": "Deep resonant bronze bell strike swelling into ominous low cello and Chinese drums.",
        "emotion": "climax",
    },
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
