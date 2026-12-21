#!/usr/bin/env python3
"""《悬泉置》第 5 集《玉门对簿，半符定罪》(xuanquan_zhi_ep05) —— 第一单元《半枚假符》完整大结局。

跨集连戏严格承接第 4 集《血简追踪，暗桩现形》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_zhou，零陌生人脸穿帮；
2. 紧接第 4 集周主簿拍案喝令拿下沈归，赵虎按刀护主，沈归依真实《大汉邮书律》「符传合契存根」当堂对簿——半枚染血木传与都尉府存根木纹严丝合缝，再叠苏合举证铜炉朱砂残简与周严指缝残胶，当堂钉死关内内鬼；
3. 尾镜走出玉门关，一支西域汗血贡马商队迎着晚霞驶向悬泉置，头马骤然踉跄惊嘶，无缝引爆第二单元《贡马绝粮案》（第 6–11 集）。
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
EPISODE_SLUG = "ep05"
EPISODE_NUM = 5
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep05"
FILM_TITLE = "玉门对簿，半符定罪"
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
EP04_DIR = ROOT / "films" / "xuanquan_zhi_ep04"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "yumen_office_day": {
        "name": "西汉玉门关都尉府主簿堂",
        "path": ASSETS_DIR / "scene_yumen_office_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Yumen Pass Frontier Garrison Records Hall (Duwei Official Archive), "
            "monumental weathered ochre rammed-earth walls and dark timber columns lined with towering shelves of neatly stacked Han bamboo scroll archives, "
            "heavy dark timber official desk holding a patinated bronze brazier and official archive boxes, slanting afternoon sunbeams slicing through dusty air"
        ),
        "lighting": "dramatic slanting afternoon desert sunlight beams cutting through shadowed dusty ochre garrison hall interior",
        "weather": "dry sunlit Gobi desert afternoon outside",
        "view": "wide",
    },
    "yumen_gate_sunset": {
        "name": "西汉玉门关雄关土门与丝路晚霞贡马道",
        "path": ASSETS_DIR / "scene_yumen_gate_sunset.jpg",
        "description": (
            "Monumental authentic Western Han Dynasty Yumen Pass square rammed-earth fortress gate standing proud against vast amber-gold Gobi desert sunset dunes, "
            "long Silk Road gravel trail curving away from the fortress gateway into glowing desert evening mist with distant silhouettes of a royal Ferghana tribute horse caravan approaching"
        ),
        "lighting": "glorious warm golden-amber late afternoon Gobi desert sunset light with long crisp historical cinema shadows",
        "weather": "clear golden desert dusk breeze",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_tally_match": {
        "name": "西汉木简符传合契存根",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_tally_match.jpg",
        "description": (
            "authentic Western Han Dynasty two split wooden tally passport halves (Fu Zhuan) fitted tightly edge-to-edge along their matching jagged wood-grain cut and identical carved tally notches, "
            "one half darkened with dried blood and damp terracotta seal, the matching archive counterfoil bearing crisp crimson cinnabar seal resin and black Han clerical signature, museum-grade patina"
        ),
    },
    "prop_cinnabar_slip": {
        "name": "铜炉半焚朱砂胶驿程残简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_cinnabar_slip.jpg",
        "description": "authentic Western Han Dynasty narrow pale-tan wooden bamboo dispatch slip half-charred black at one end bearing vivid crimson cinnabar seal smudge and black Han script",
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
LOOK_ZHOU = (
    "45-year-old austere scheming Western Han Dynasty Yumen Pass Garrison Chief Clerk Zhou Yan, "
    "sharp angular mainland Han Chinese features with thin calculating eyes, faint graying neat goatee and mustache, dry weathered matte skin with etched bureaucratic frown lines and zero beauty filter, "
    "wearing formal matte black Han official tall crown cap (Jin Xian Guan) and austere deep slate-black coarse silk Han official cross-collar robe trimmed with muted bronze-red lapels"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall and golden desert dusk outside Yumen Pass gate, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhou": {
        "character_desc": "45-year-old austere scheming Western Han Yumen Pass Chief Clerk Zhou Yan with neat graying goatee",
        "outfit_desc": "formal matte black Han official cap and deep slate-black coarse silk Han official cross-collar robe with muted bronze-red lapel trim",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the dusty ochre Yumen Pass garrison hall, weathered dry matte skin",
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
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("suhe", EP02_DIR), ("zhou", EP04_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
    {"name": "周严", "look": LOOK_ZHOU, "voice": "zh-CN-YunjianNeural"},
]

STYLE_XUANQUAN_FINALE = (
    "Prestige Chinese historical courtroom-suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Yumen Pass afternoon and golden desert sunset realism), "
    "inside the monumental sunbeam-slashed ochre records hall and towering adobe fortress gate of Yumen Pass "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with ringing righteous courtroom authority, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fierce protective grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with incisive courtroom precision, zero regional accent",
    "zhou": "cold, haughty 45-year-old mainland Chinese senior bureaucrat voice cracking from venomous arrogance into trembling cornered panic, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "kang": "Kang the merchant", "zhou": "Registrar Zhou Yan"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("kang", globals().get("LOOK_KANG")), ("zhou", globals().get("LOOK_ZHOU"))) if v}
SCENE_LOCS = {'yumen_office_day': ('the Yumen Pass records hall: ochre rammed-earth walls, dark timber columns, shelves of bamboo scrolls, an official desk', 'slanting afternoon sunbeams through dusty air'), 'yumen_gate_sunset': ('the monumental rammed-earth gate of Yumen Pass facing the Gobi dunes and the Silk Road', 'glorious golden-amber desert sunset')}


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
        idx=1, seed=77511, scene_id="yumen_office_day", length=260, refs=["zhou", "shen"], emotion="tension",
        sound="Armored boots rushing to the doors, tense breathing.",
        beats=[
            {"at": 0.0, "speaker": "zhou", "focus": "zhou",
             "camera": "Chest-up close-up of {zhou}, his face large in frame; handheld",
             "action": "{zhou} points sharply toward Shen for the guards",
             "line": "悬泉置私放胡商细作，还敢诬陷上官，拿下！", "tone": "harsh, accusing"},
            {"at": 4.8, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen} in a sunbeam; the camera pushes in slowly",
             "action": "{shen} raises a split wooden tally into the sunbeam, completely calm",
             "line": "慢！都尉与众军侯在此，邮书律符传有存根，一合便知！", "tone": "calm, commanding"},
        ],
    ),
    _scene(
        idx=2, seed=77512, scene_id="yumen_office_day", length=277, refs=["suhe", "zhou"], emotion="climax",
        sound="Two wooden halves clicking together, a sharp intake of breath.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Extreme close-up macro insert on the desk",
             "action": "a weathered hand slides two jagged wooden tally halves together until the notches and the crimson seal align perfectly"},
            {"at": 2.2, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe}, her face large in frame",
             "action": "{suhe} holds up the half-charred slip with crimson smudges into the sunbeam",
             "line": "炉灰里的残简朱砂胶，和您指缝沾的一模一样！", "tone": "clear, resolute"},
            {"at": 6.9, "speaker": "zhou", "focus": "zhou",
             "camera": "High-angle chest-up close-up of {zhou}; handheld",
             "action": "{zhou} freezes, glances down at his own cinnabar-stained fingers, then snaps back defiantly",
             "line": "一派胡言！几块死物岂能定本官的罪！", "tone": "shaken, defiant"},
        ],
    ),
    _scene(
        idx=3, seed=77513, scene_id="yumen_office_day", length=141, refs=["shen"], emotion="climax",
        sound="Silence in the hall, a low cello note.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen} in a warm dusty sunbeam; the camera pushes in slowly",
             "action": "{shen} stands tall and speaks with quiet steel",
             "line": "符传不假，驿账不欺！河西咽喉，容不得你通敌卖关！", "tone": "quiet, steely"},
        ],
    ),
    _scene(
        idx=4, seed=77514, scene_id="yumen_gate_sunset", length=124, refs=["shen"], emotion="setup",
        sound="Wind over the dunes, distant camel bells and hooves.",
        beats=[
            {"at": 0.0, "focus": "shen", "scale": "wide", "id_check": False,
             "camera": "Wide shot; the camera pulls back slowly",
             "action": "{shen} stands beside the great gate watching a long caravan of Ferghana tribute horses approach across the dunes, and the lead chestnut horse stumbles in a burst of sand"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_FINALE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical courtroom triumph and epic Silk Road finale score, "
    "opening with taut rhythmic low strings and Chinese drum suspense, bursting into clean noble resonant brass and sweeping orchestral vindication when truth prevails, "
    "then widening into a majestic golden desert sunset xiao flute horizon theme undercut by a final chilling low cello cliffhanger note; "
    "purely instrumental, no vocals, clean midrange clarity for Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "shen"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
