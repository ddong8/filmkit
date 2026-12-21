#!/usr/bin/env python3
"""《悬泉置》第 3 集《孤灯算局，烽燧破围》(xuanquan_zhi_ep03) —— 40 集西汉丝绸之路边塞悬疑长剧第一单元大结局。

跨集连戏严格承接第 2 集《黑沙锁门，草药验毒》：
1. 角色圣经 100% 锁定复用前两集 char_shen / char_zhao / char_kang / char_suhe，并继承前两集声音锚点；
2. 时间线无缝承接第 2 集子夜后院马槽发现「玄鸟暗记」密简之后——五更破晓，寒风卷沙，孤驿土堡迎来破局时刻；
3. 凭真实汉代边塞制度（断水佯攻不敢久耗 + 《邮书律》急援狼烟烽燧）硬核空城破围，零玄幻零金手指；
4. 全集 9 镜全部严控单镜 1 人（零多人崩坏风险），镜 1 为 100mm 单手拭尘显玄鸟暗记无脸微距，镜 5 为高台燃起狼烟破晓实景，尾镜孤驿旭日与远遁沙尘收官第一单元并钩出全季大案。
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
EPISODE_SLUG = "ep03"
EPISODE_NUM = 3
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep03"
FILM_TITLE = "孤灯算局，烽燧破围"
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
    "xuanquan_courtyard_dawn": {
        "name": "西汉悬泉置五更破晓后院与夯土坞堡",
        "path": ASSETS_DIR / "scene_xuanquan_courtyard_dawn.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang frontier courier post rear earthen courtyard and weathered ochre rammed-earth battlements at cold blue-gold pre-dawn breaking into sunrise, "
            "rough timber stable beams and wooden horse trough with scattered hay on one side, warm flickering bronze oil lantern resting on a wooden post, "
            "vast windswept Gobi desert stretching beyond the earthen wall beneath a deep indigo sky turning crimson-amber on the eastern horizon"
        ),
        "lighting": "cool crisp pre-dawn slate-blue sky light balanced against warm flickering bronze lantern glow and rising amber-gold desert sunrise horizon",
        "weather": "crisp windswept Gobi desert dawn with faint drifting sand",
        "view": "wide",
    },
    "xuanquan_beacon_dawn": {
        "name": "西汉敦煌悬泉置夯土烽燧高台与破晓戈壁",
        "path": ASSETS_DIR / "scene_xuanquan_beacon_dawn.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang frontier earthen watchtower beacon platform (Fengsui) built of thick weathered ochre rammed clay atop the courier post corner overlooking the vast open Gobi desert at sunrise, "
            "stacked bundles of dry desert tamarisk firewood inside a low clay fire pit on the parapet, vast wind-carved desert dunes and Silk Road trail stretching toward glowing golden-crimson dawn clouds"
        ),
        "lighting": "dramatic blazing golden-crimson desert sunrise breaking over the eastern Gobi horizon casting crisp long shadows and warm firelight glow",
        "weather": "clear windswept Gobi desert dawn",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_blackbird_slip": {
        "name": "玄鸟暗记绝密漆木汉简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_blackbird_slip.jpg",
        "description": (
            "authentic Western Han Dynasty dark black-lacquered wooden secret courier slip half-dusted with dry hay, "
            "engraved cleanly at the top with a sharp archaic crimson-and-gold stylized Han Blackbird seal mark (Xuan Niao emblem) and tiny tally notches along the bevel edge, museum-grade patina"
        ),
    },
    "prop_han_torch": {
        "name": "西汉油麻狼烟火把",
        "category": "tool",
        "path": ASSETS_DIR / "prop_han_torch.jpg",
        "description": (
            "authentic Western Han Dynasty frontier garrison signal torch made of rough peeled wooden pole tightly wrapped with resin-soaked coarse hemp tow burning with steady orange flame and dark resin smoke"
        ),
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
LOOK_KANG = (
    "40-year-old shrewd rugged Silk Road merchant-spy Kang (secret Xiongnu agent disguised as Dayuan trader), "
    "sharp high-bridged Central Asian / Hexi frontier features, weathered tanned matte skin, trimmed dark beard and mustache, calculating veiled eyes under thick dark brows, "
    "wearing dust-stained heavy dark-ochre wool felt desert cloak over rugged dark leather frontier tunic"
)
LOOK_ZHAO = (
    "24-year-old earnest resilient Western Han Dynasty Dunhuang frontier garrison courier soldier Zhao Hu, "
    "sun-tanned youthful mainland Han Chinese face with firm jawline and alert loyal eyes, dry natural matte skin, wearing matte dark-black cloth Han soldier cap (Jie Ze), "
    "weathered earthy-brown coarse hemp short belted Han soldier tunic with worn leather bracers"
)
LOOK_SUHE = (
    "26-year-old sharp composed Western Han Dynasty Hexi frontier female apothecary Su He, "
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and composed frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter or modern makeup, "
    "dark hair neatly parted and tied in a practical low braided Han knot wrapped with plain undyed hemp cloth, "
    "wearing authentic muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown cloth sash and small woven leather herb pouch"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "crisp pre-dawn blue-amber desert light warming into golden Gobi sunrise at a Western Han rammed-earth courier post, dry natural matte skin",
    },
    "kang": {
        "character_desc": "40-year-old shrewd rugged Silk Road frontier trader Kang with trimmed beard",
        "outfit_desc": "dust-stained heavy dark-ochre wool felt desert cloak over weathered dark leather frontier tunic",
        "scene_lighting": "cold desert pre-dawn turning amber on the open Gobi ridge outside the courier post, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "warm roaring beacon firelight balanced against glowing crimson-amber Gobi sunrise atop the rammed-earth watchtower, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "crisp pre-dawn blue sky and warm bronze lantern light inside the rear courtyard of a Western Han courier post, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "kang": ASSETS_DIR / "char_kang.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "suhe": ASSETS_DIR / "char_suhe.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("kang", EP01_DIR), ("suhe", EP02_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "康商", "look": LOOK_KANG, "voice": "zh-CN-YunjianNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
]

STYLE_XUANQUAN_DAWN = (
    "Prestige Chinese historical suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Silk Road desert dawn realism), "
    "at the weathered ochre rammed-earth courtyard and watchtower beacon of Dunhuang Xuanquan Frontier Courier Post transitioning from cold pre-dawn lantern light to blazing golden Gobi sunrise "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin with bitter frustrated command, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise and quiet steadiness, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "kang": "Kang the merchant", "zhou": "Registrar Zhou Yan"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("kang", globals().get("LOOK_KANG")), ("zhou", globals().get("LOOK_ZHOU"))) if v}
SCENE_LOCS = {'xuanquan_courtyard_dawn': ('the rear earthen courtyard and ochre rammed-earth battlements of Xuanquan Post at pre-dawn', 'cool slate-blue pre-dawn light with warm lantern glow'), 'xuanquan_beacon_outside': ('the open desert just outside the walls of Xuanquan Post below its beacon tower at dawn', 'blazing golden-crimson desert sunrise'), 'xuanquan_beacon_dawn': ('the ochre rammed-earth beacon platform atop Xuanquan Post overlooking the desert at dawn', 'blazing golden-crimson desert sunrise')}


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
        idx=1, seed=77311, scene_id="xuanquan_courtyard_dawn", length=277, refs=["shen", "suhe"], emotion="reveal",
        sound="Distant pounding on the gate, dust falling, a thumb rubbing lacquer.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Extreme close-up macro insert on a black-lacquered wooden slip",
             "action": "a weathered thumb wipes hay dust off the slip, uncovering a crimson-and-gold Blackbird seal"},
            {"at": 2.2, "speaker": "shen", "focus": "shen",
             "camera": "Chest-up close-up of {shen}, his face large in frame; gentle handheld",
             "action": "{shen} looks up from the slip toward the pounding at the gate",
             "line": "玄鸟急简！外头的人，冲着断绝军情来的！", "tone": "grave, urgent"},
            {"at": 6.8, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe}, her face large in frame; the camera pushes in slowly",
             "action": "{suhe} hurries up wiping her hands and shakes her head",
             "line": "马槽保住了，可外头全是刀弓，冲不出去！", "tone": "worried, quick"},
        ],
    ),
    _scene(
        idx=2, seed=77312, scene_id="xuanquan_courtyard_dawn", length=243, refs=["shen", "zhao"], emotion="climax",
        sound="A torch hissing into damp herbs, roaring flames, thick smoke.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen}; the camera pushes in",
             "action": "{shen} points up at the beacon tower, then down at the corner of the wall",
             "line": "烽台被弓手封死了！拿湿麻黄在墙角点假狼烟！", "tone": "sharp, decisive"},
            {"at": 5.0, "focus": "zhao", "scale": "medium_wide",
             "camera": "Medium-wide shot; the camera tilts up following the smoke",
             "action": "{zhao} crouches below the wall and plunges a blazing torch into a clay pit of damp herbs; orange flames roar and a thick column of black smoke rises above the wall"},
        ],
    ),
    _scene(
        idx=3, seed=77313, scene_id="xuanquan_beacon_outside", length=175, refs=["kang"], emotion="twist",
        sound="Horses snorting, wind, distant war drums.",
        beats=[
            {"at": 0.0, "focus": "kang", "scale": "wide", "id_check": False,
             "camera": "Wide shot; the camera tilts up from the riders to the black smoke column",
             "action": "{kang} reins in his horse outside the walls and stares up at the rising black smoke"},
            {"at": 2.4, "speaker": "kang", "focus": "kang",
             "camera": "Chest-up close-up of {kang} on horseback, his face large in frame; handheld",
             "action": "{kang}'s face twists with alarm and he wheels his horse around",
             "line": "狼烟起了！五里外亭燧轻骑一盏茶就到，撤！", "tone": "alarmed, barking"},
        ],
    ),
    _scene(
        idx=4, seed=77314, scene_id="xuanquan_beacon_dawn", length=243, refs=["shen"], emotion="climax",
        sound="Retreating hooves fading, wind over the parapet, a low cello pulse.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Chest-up close-up of {shen} on the parapet, his face large in frame; the camera arcs slowly",
             "action": "{shen} grips the Blackbird slip, watching the riders flee",
             "line": "玄鸟印只有都尉知晓！匈奴精准截杀——关内有内鬼！", "tone": "grim, realizing"},
            {"at": 5.4, "speaker": "shen", "focus": "shen", "scale": "medium_wide",
             "camera": "Medium-wide shot; the camera dollies back slowly to reveal the sunrise",
             "action": "{shen} turns toward the rising sun, hand on his sword hilt",
             "line": "天亮了——去玉门关，把这只鬼揪出来！", "tone": "resolute"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_DAWN,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical epic dawn finale film score, "
    "opening with tense low strings and sparse guqin over chilly pre-dawn wind, erupting with heroic resonant Chinese war drums and noble bronze horn as the beacon fire lights, "
    "resolving into a vast soaring majestic xiao flute and warm orchestral sunrise horizon theme; "
    "purely instrumental, no vocals, generous midrange headroom for crisp Mandarin dialogue"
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
