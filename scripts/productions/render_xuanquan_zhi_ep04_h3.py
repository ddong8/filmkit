#!/usr/bin/env python3
"""《悬泉置》第 4 集《血简追踪，暗桩现形》(xuanquan_zhi_ep04) —— 第一单元《半枚假符》破案追凶篇。

跨集连戏严格承接第 3 集《孤灯算局，烽燧破围》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe，并新登场关内暗桩反派「周严」(char_zhou，玉门关都尉府主簿，肤色光影自动对齐沈归)；
2. 紧接第 3 集破晓查出「玄鸟印唯都尉府知晓」，沈归一行沿汉代驿道西行勘查信使遇袭现场，凭「汉军环首刀背后断鞍」+「玉门官署朱砂胶封泥」双铁证直插玉门关主簿堂；
3. 铜炉未燃尽的「悬泉置·酉时」驿程残简抓现行，周主簿翻脸反咬格杀，拉满第 5 集公堂合符对簿终局张力。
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
EPISODE_SLUG = "ep04"
EPISODE_NUM = 4
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep04"
FILM_TITLE = "血简追踪，暗桩现形"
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
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "silk_road_ambush_day": {
        "name": "敦煌悬泉西亭大漠古驿道午日现场",
        "path": ASSETS_DIR / "scene_silk_road_ambush_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang Silk Road desert courier trail beside a weathered ochre rammed-earth roadside milepost marker in stark dry midday desert sunlight, "
            "wind-carved pale gravel and yellow-tan Gobi sand with scattered broken bamboo fragments and a snapped weathered leather horse saddle strap lying on the stony trail, vast pale blue desert sky"
        ),
        "lighting": "crisp high-desert natural midday sunlight with realistic dusty haze and dry earthy shadows, ARRI Alexa 35 filmic texture",
        "weather": "clear dry breezy Gobi desert daytime",
        "view": "wide",
    },
    "yumen_office_day": {
        "name": "西汉玉门关都尉府主簿堂",
        "path": ASSETS_DIR / "scene_yumen_office_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Yumen Pass Frontier Garrison Records Hall (Duwei Official Archive), "
            "monumental weathered ochre rammed-earth walls and dark timber columns lined with towering shelves of neatly stacked Han bamboo scroll archives, "
            "a heavy dark timber official desk holding a patinated bronze charcoal brazier curling faint smoke, lacquered wooden dispatch boxes and cinnabar seal clay jar, "
            "sharp slanting midday desert sunbeams pouring through high wooden lattice windows illuminating floating dust motes"
        ),
        "lighting": "dramatic slanting midday desert sunlight beams cutting through shadowed dusty ochre hall interior, warm bronze brazier glint",
        "weather": "dry sunlit Gobi desert afternoon outside",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_blackbird_slip": {
        "name": "玄鸟暗记绝密漆木汉简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_blackbird_slip.jpg",
        "description": "authentic Western Han Dynasty dark black-lacquered wooden secret courier slip engraved with an archaic crimson-and-gold Blackbird emblem",
    },
    "prop_han_dagger": {
        "name": "西汉环首铁短刀",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_dagger.jpg",
        "description": "authentic Western Han Dynasty forged dark-iron ring-pommel short garrison sword (Huan Shou Dao) with hemp-wrapped grip and worn dark leather scabbard",
    },
    "prop_cinnabar_slip": {
        "name": "铜炉半焚朱砂胶驿程残简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_cinnabar_slip.jpg",
        "description": (
            "authentic Western Han Dynasty narrow pale-tan wooden bamboo dispatch slip half-charred black at one end resting against the patinated rim of a bronze charcoal brazier, "
            "showing vivid crimson cinnabar-resin clay seal smudge and sharp black-ink Han clerical calligraphy clearly legible on its unburned half"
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
    "sun-tanned youthful mainland Han Chinese face with firm jawline and alert loyal eyes, dry natural matte skin, wearing matte dark-black cloth Han soldier cap (Jie Ze), "
    "weathered earthy-brown coarse hemp short belted Han soldier tunic with worn leather bracers"
)
LOOK_SUHE = (
    "26-year-old sharp composed Western Han Dynasty Hexi frontier female apothecary Su He, "
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and composed frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
    "dark hair neatly parted and tied in a practical low braided Han knot wrapped with plain undyed hemp cloth, "
    "wearing authentic muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown cloth sash"
)
LOOK_ZHOU = (
    "45-year-old austere scheming Western Han Dynasty Yumen Pass Garrison Chief Clerk Zhou Yan, "
    "sharp angular mainland Han Chinese features with thin calculating eyes, faint graying neat goatee and mustache, dry weathered matte skin with etched bureaucratic frown lines and zero beauty filter, "
    "wearing formal matte black Han official tall crown cap (Jin Xian Guan) and austere deep slate-black coarse silk Han official cross-collar robe trimmed with muted bronze-red lapels"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "crisp dry desert daylight and dramatic slanting sunbeams inside the Yumen Pass rammed-earth garrison hall, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "crisp dry desert daylight on the Gobi courier road, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "crisp dry desert daylight on the Gobi courier road, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhou": {
        "character_desc": "45-year-old austere scheming Western Han Yumen Pass Chief Clerk Zhou Yan with neat graying goatee",
        "outfit_desc": "formal matte black Han official cap and deep slate-black coarse silk Han official cross-collar robe with muted bronze-red lapel trim",
        "scene_lighting": "dramatic slanting midday sunbeams inside the dusty ochre Yumen Pass garrison records hall, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "suhe": ASSETS_DIR / "char_suhe.jpg",
    "zhou": ASSETS_DIR / "char_zhou.jpg",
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
    {"name": "周严", "look": LOOK_ZHOU, "voice": "zh-CN-YunjianNeural"},
]

STYLE_XUANQUAN_DAY = (
    "Prestige Chinese historical suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic grain, gritty authentic Western Han Dunhuang & Yumen Pass daytime realism), "
    "spanning the windswept Gobi courier trail and the dramatic sunbeam-slashed ochre records hall of Yumen Pass Garrison "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness and zero glossy studio lighting)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise, zero regional accent",
    "zhou": "cold, haughty, razor-edged 45-year-old mainland Chinese senior military bureaucrat voice speaking crisp standard Mainland Mandarin with icy arrogance shifting to venomous panic, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "kang": "Kang the merchant", "zhou": "Registrar Zhou Yan"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("kang", globals().get("LOOK_KANG")), ("zhou", globals().get("LOOK_ZHOU"))) if v}
SCENE_LOCS = {'silk_road_ambush_day': ('a Silk Road desert courier trail beside a weathered ochre roadside milepost, a dead courier horse on the sand', 'crisp high-desert midday sunlight'), 'yumen_office_day': ('the Yumen Pass records hall: ochre rammed-earth walls, dark timber columns, shelves of bamboo scrolls, a bronze brazier beside an official desk', 'slanting midday sunbeams through high windows')}


def _scene(**kw: Any) -> dict[str, Any]:
    loc, light = SCENE_LOCS[kw["scene_id"]]
    base = {
        "location": loc, "lighting": light,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"] if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9 整场戏模式：一场戏一次生成，同一段生成里原生多镜头切换、多人同框对戏、有动机的运镜
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=77411, scene_id="silk_road_ambush_day", length=277, refs=["zhao", "suhe"], emotion="reveal",
        sound="Desert wind, sand hissing, leather creaking.",
        beats=[
            {"at": 0.0, "focus": "zhao", "scale": "medium_wide", "id_check": False,
             "camera": "Medium-wide handheld shot; the camera pushes in",
             "action": "{zhao} kneels by the dead courier horse beside the milepost and lifts a cleanly cut saddle strap"},
            {"at": 2.2, "speaker": "zhao", "focus": "zhao",
             "camera": "Chest-up close-up of {zhao}, his face large in frame",
             "action": "{zhao} holds up the strap, showing the clean cut",
             "line": "啬夫，鞍带从背后一刀割断，是汉军环首刀！", "tone": "grim, certain"},
            {"at": 6.8, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe}, her face large in frame; the camera pushes in slowly",
             "action": "{suhe} rubs a crumb of red seal clay between her fingers and sniffs it",
             "line": "封泥混着玉门官署朱砂胶，只有主簿房能领！", "tone": "sharp, analytical"},
        ],
    ),
    _scene(
        idx=2, seed=77412, scene_id="silk_road_ambush_day", length=141, refs=["shen"], emotion="tension",
        sound="Wind rising, a horse snorting.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen}; the camera pushes in slowly",
             "action": "{shen} looks east toward Yumen Pass and swings up toward his horse",
             "line": "难怪康商掐准时辰——直接进玉门关，找周主簿！", "tone": "cold, decisive"},
        ],
    ),
    _scene(
        idx=3, seed=77413, scene_id="yumen_office_day", length=226, refs=["zhou"], emotion="tension",
        sound="Footsteps echoing, a wooden slip dropped onto coals, crackling.",
        beats=[
            {"at": 0.0, "focus": "zhou", "scale": "wide", "id_check": False,
             "camera": "Wide shot of the records hall; the camera glides forward",
             "action": "{zhou} hastily drops a wooden dispatch slip into the bronze brazier as the doors open"},
            {"at": 2.2, "speaker": "zhou", "focus": "zhou",
             "camera": "Chest-up close-up of {zhou}, his face large in frame",
             "action": "{zhou} tucks his hands into his sleeves and lifts his chin with icy contempt",
             "line": "百石小啬夫，凭半块破简，也敢闯玉门都尉府？", "tone": "icy, contemptuous"},
            {"at": 7.2, "no_face": True,
             "camera": "Close-up insert on the brazier",
             "action": "grey smoke curls up from the half-charred slip with a crimson seal smudge on the glowing coals"},
        ],
    ),
    _scene(
        idx=4, seed=77414, scene_id="yumen_office_day", length=226, refs=["shen", "zhou"], emotion="climax",
        sound="A palm slamming the desk, dust shaking down, armored guards rushing.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}, his face large in frame",
             "action": "{shen} glances at the smoking brazier, then locks eyes with Zhou",
             "line": "大白天铜炉急烧朱砂封简——酉时驿程，是你漏的吧！", "tone": "calm, cutting"},
            {"at": 5.6, "speaker": "zhou", "focus": "zhou",
             "camera": "Low-angle chest-up close-up of {zhou}; the camera pushes in",
             "action": "{zhou} slams his palm onto the desk, dust shaking loose, and shouts for the guards",
             "line": "来人！此人勾结匈奴，就地拿下！", "tone": "furious, trapped"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_DAY,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical detective investigation film score, "
    "crisp dry desert wind and taut plucked Chinese pipa rhythmic pulse building forensic momentum, "
    "shifting into ominous deep bronze chimes and low cello courtroom tension inside an imperial frontier garrison hall, "
    "culminating in a sharp percussive cliffhanger impact; purely instrumental, no vocals, wide midrange space for Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "zhou"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
