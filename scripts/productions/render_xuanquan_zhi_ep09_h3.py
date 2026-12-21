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
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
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


# v4.0 整场戏模式（三轮编剧精修版）：障眼法草席空槽、油罐落地不穿帮、前后夹击闭环、东道驿骑火把视觉大钩子
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77911, length=328, refs=["feng", "shen"], emotion="tension",
        sound="Clay oil-jar seal cracking open in dead midnight silence, dark fire-oil sloshing, flint striker clicking, sudden bronze lantern flare.",
        beats=[
            {"at": 0.0, "focus": "feng", "scale": "medium",
             "camera": "Tight moonlit handheld medium shot tracking {feng} crouched beside a straw-tarp-draped wooden horse stall",
             "action": "{feng} pries the clay seal off a dark fire-oil jar beside the draped decoy stall, thick black oil glinting as his other hand draws a flint tinderbox"},
            {"at": 3.0, "speaker": "shen", "focus": "shen", "scale": "medium",
             "camera": "Low-angle medium shot pushing in sharply onto {shen} stepping out of the archway shadow beside an already glowing amber bronze lantern",
             "action": "{shen} turns the soot-blackened bronze grain tally cleanly into the warm amber light, eyes calm and unwavering",
             "line": "冯司马深夜提油，是在找腰上缺的那块铜牌？", "tone": "calm, cold, certain"},
            {"at": 8.2, "speaker": "feng", "focus": "feng", "scale": "closeup",
             "camera": "Tight handheld close-up spinning slightly onto {feng}; warm amber light catches his hardened eyes",
             "action": "{feng} freezes mid-motion, sets the oil jar down heavily on the wooden trough edge, and drops all pretense into cold menace",
             "line": "一块死物也想诈我？沈归，你真不怕死！", "tone": "low, venomous"},
        ],
    ),
    _scene(
        idx=2, seed=77912, length=345, refs=["suhe", "feng", "shen"], emotion="reveal",
        sound="Coarse straw tarp ripping aside with a hollow slap, empty wooden stall echoing, cold desert wind howling through rafters.",
        beats=[
            {"at": 0.0, "speaker": "suhe", "focus": "suhe", "scale": "medium",
             "camera": "Medium handheld shot gliding right as {suhe} steps out holding a glowing bronze lantern aloft and yanks the decoy straw tarp off the inner stall",
             "action": "{suhe} sweeps amber light into the bare empty inner stall where no horse stands",
             "line": "别白费火油了！贡马半个时辰前就换去西厢了！", "tone": "clear, sharp, resolute"},
            {"at": 4.2, "no_face": True, "scale": "extreme_closeup",
             "camera": "High-angle macro insert tilting smoothly across the uncovered empty wooden trough and scattered straw decoy",
             "action": "amber lantern light washes across the bare empty wooden stall with only a bundle of rolled hay under the fallen tarp"},
            {"at": 6.8, "speaker": "shen", "focus": "shen", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {feng} onto {shen}; the camera pushes in slowly",
             "action": "{shen} steps forward one measured pace, his gaze pinning Feng down",
             "line": "疏勒换草、驿站毒马，今晚还想一把火烧死账本？", "tone": "razor-calm, relentless"},
            {"at": 11.2, "speaker": "feng", "focus": "feng", "scale": "closeup",
             "camera": "Low-angle tight close-up of {feng}, eyes flashing dangerously in flickering amber glow",
             "action": "{feng} shifts into a combat stance, both hands now empty as his right palm hovers above his waist sword hilt",
             "line": "知道得越多，死得越快！", "tone": "fierce, ruthless"},
        ],
    ),
    _scene(
        idx=3, seed=77913, length=328, refs=["zhao", "feng"], emotion="climax",
        sound="Iron sword snapping out of its scabbard, sharp click of Han crossbows cocking from the darkened roof eaves, heavy boots stomping straw.",
        beats=[
            {"at": 0.0, "focus": "zhao", "scale": "medium",
             "camera": "Fast handheld medium shot whipping up onto {zhao} in his brown soldier tunic and leather bracers rising from behind the hay stack",
             "action": "{zhao} snaps his Han iron ring-pommel short sword free as steel crossbow bolts click into aim from the dark timber eaves behind him"},
            {"at": 2.8, "speaker": "zhao", "focus": "zhao", "scale": "medium",
             "camera": "Low-angle dynamic handheld shot holding tight on {zhao} planted solid in the straw right in front of {feng}, blade leveled across Feng's chest",
             "action": "{zhao} holds the gleaming iron sword inches from {feng}'s throat while crossbow glints lock in from the dark rafters",
             "line": "退后！敢拔半寸刀，老子卸了你胳膊！", "tone": "fearless, thunderous"},
            {"at": 7.6, "speaker": "feng", "focus": "feng", "scale": "ots",
             "camera": "Over-the-shoulder close-up past {zhao}'s gleaming iron blade onto {feng}'s taut face; handheld drift",
             "action": "{feng}'s fingers freeze half an inch above his hilt as his eyes flick up to the aimed crossbows in the eaves, realizing he is completely surrounded",
             "line": "好一个小啬夫……居然布这么深的局。", "tone": "hoarse, cornered, grudging"},
        ],
    ),
    _scene(
        idx=4, seed=77914, length=328, refs=["feng", "shen"], emotion="twist",
        sound="Leather glove unclasping from sword hilt, chilling dry laugh, rising desert night wind.",
        beats=[
            {"at": 0.0, "focus": "feng", "scale": "medium",
             "camera": "Steady medium shot of {feng} under warm amber lantern light as he slowly lowers his hand away from the hilt",
             "action": "{feng} exhales sharply, releases his grip on the sword hilt, and raises both gloved palms slowly in calculated surrender"},
            {"at": 3.4, "speaker": "feng", "focus": "feng", "scale": "ots",
             "camera": "Over-the-shoulder low-angle close-up past {shen}'s shoulder onto {feng}; the camera pushes in slowly into sharp amber-and-shadow contrast",
             "action": "{feng} leans slightly toward {shen}, a cold mocking smirk curling his weathered mouth",
             "line": "抓我又如何？长安那位要断河西的脖子，你拿命挡吗？", "tone": "chilling, mocking, ominous"},
            {"at": 9.2, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Tight close-up of {shen}; steady unwavering eyes lit by warm lantern fire",
             "action": "{shen} raises the blackened bronze grain tally calmly beside his chest, utterly unshaken",
             "line": "长安账多深我不管——进了悬泉置，按汉律结账！", "tone": "resonant, iron-willed"},
        ],
    ),
    _scene(
        idx=5, seed=77915, length=277, refs=["zhao", "feng", "suhe"], emotion="climax",
        sound="Rough hemp rope cinching tight around wrists, urgent distant galloping hooves and wooden watchtower clappers ringing out, ominous bronze chime.",
        beats=[
            {"at": 0.0, "speaker": "zhao", "focus": "zhao", "scale": "medium",
             "camera": "Handheld medium shot following {zhao} pulling a thick hemp rope knot tight behind {feng}'s bound wrists",
             "action": "{zhao} cinches the hemp knot hard and glances up with fierce resolve",
             "line": "绑结实了！先押地牢，天亮就送敦煌郡府！", "tone": "firm, triumphant"},
            {"at": 5.0, "speaker": "suhe", "focus": "suhe", "scale": "closeup",
             "camera": "Tight moonlit close-up of {suhe} as night wind lifts loose strands of hair; behind her shoulder, a line of fast-moving orange torchlights streaks across the dark eastern Silk Road",
             "action": "{suhe} turns sharply toward the sudden distant hoofbeats and approaching row of eastern rider torches, her eyes turning ice-grave",
             "line": "冯彪只是条弃子……看东边，长安催命的驿骑到了！", "tone": "quiet, urgent, foreboding"},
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
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "feng"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
DRAFT_TAKES = 4
REFINE_TAKES = 1
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
