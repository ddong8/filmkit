#!/usr/bin/env python3
"""《悬泉置》第 10 集《公堂验草，血马昭雪》(xuanquan_zhi_ep10) —— 第二单元《贡马绝粮案》完整大结局。

跨集连戏严格承接第 9 集《夜设空槽，引蛇出洞》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_feng / char_qian，全剧零新脸风险；
2. 破晓黎明，在悬泉置正院当众核验焦边粮册、长安铜牌与疯马紫花三件铁证，洗刷钱仓曹与悬泉置清白，汗血头马经苏合救治昂首长嘶重获生机；
3. 尾镜沈归展开染烟的长安军粮铜牌，正待启程查账，驿门外竟同时出现两支举着一模一样「正版大汉使节」的西域和亲车队——无缝引爆第三单元《假和亲使团》！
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
EPISODE_SLUG = "ep10"
EPISODE_NUM = 10
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep10"
FILM_TITLE = "公堂验草，血马昭雪"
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
EP08_DIR = ROOT / "films" / "xuanquan_zhi_ep08"

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "xuanquan_courtyard_sunrise": {
        "name": "悬泉置朝阳清朗驿院与汗血马槽",
        "path": ASSETS_DIR / "scene_xuanquan_courtyard_sunrise.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang Xuanquan Courier Post ochre rammed-earth main courtyard bathed in radiant clear golden desert sunrise, "
            "a heavy wooden official inspection table laid with scorched bamboo accounting ledgers, bronze grain tally plaque and sliced alfalfa fodder evidence, "
            "beside the sunlit timber stable rail stands a healthy majestic gleaming dark-chestnut Ferghana tribute stallion strong and alert again under clear vast Silk Road morning sky"
        ),
        "lighting": "clear radiant golden-amber Gobi sunrise sunlight casting clean triumphant cinematic warmth across weathered ochre clay walls",
        "weather": "crisp glorious clear desert sunrise",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_soot_ledger": {
        "name": "火场抢出焦边草料秤重汉简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_soot_ledger.jpg",
        "description": "authentic Western Han Dynasty unrolled wooden bamboo accounting ledger scorched black along its bottom edge showing overwritten weight columns",
    },
    "prop_copper_tally": {
        "name": "长安军粮署暗纹铜牌",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_copper_tally.jpg",
        "description": "authentic Western Han Dynasty patinated dark-bronze rectangular waist tally plaque engraved with Chang'an grain-granary crest",
    },
    "prop_fodder_bale": {
        "name": "官印夹层毒草苜蓿捆",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_fodder_bale.jpg",
        "description": "authentic Western Han sliced golden alfalfa fodder bale showing hidden dark-purple dried locoweed flowers inside its core",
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
LOOK_QIAN = (
    "48-year-old relieved grateful Western Han Dynasty Shule River Granary Quartermaster Qian, "
    "round weathered mainland Han Chinese face with sparse graying mustache and oil-free dry matte frontier skin with zero beauty filter, "
    "wearing dusty olive-brown coarse linen Han clerk robe and plain black cloth clerk cap"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "clear radiant golden desert sunrise inside Xuanquan Post courtyard, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "clear radiant golden desert sunrise inside Xuanquan Post courtyard, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "clear radiant golden desert sunrise inside Xuanquan Post courtyard, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "qian": {
        "character_desc": "48-year-old deeply relieved Western Han Granary Quartermaster Qian",
        "outfit_desc": "dusty olive-brown coarse linen Han clerk robe and plain black cloth clerk cap",
        "scene_lighting": "clear radiant golden desert sunrise inside Xuanquan Post courtyard, dry natural matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "suhe": ASSETS_DIR / "char_suhe.jpg",
    "qian": ASSETS_DIR / "char_qian.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("suhe", EP02_DIR), ("qian", EP07_DIR)):
    _p = _d / "voice_anchors" / f"{_k}_voice_anchor.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
    {"name": "钱仓曹", "look": LOOK_QIAN, "voice": "zh-CN-YunxiNeural"},
]

STYLE_SUNRISE_TRIUMPH = (
    "Prestige Chinese historical triumph cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, authentic Western Han Dunhuang golden sunrise realism), "
    "inside the radiant morning courtyard of Xuanquan Post overlooking the boundless Silk Road desert "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, resonant 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with dignified vindication, zero regional accent",
    "zhao": "firm, earnest, alarmed yet resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin, zero regional accent",
    "suhe": "clear, warm, steady 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with serene satisfaction, zero regional accent",
    "qian": "earnest, deeply grateful, humbled 48-year-old mainland Chinese granary clerk voice speaking crisp standard Mainland Mandarin, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "feng": "Feng Biao", "qian": "Quartermaster Qian"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("feng", globals().get("LOOK_FENG")), ("qian", globals().get("LOOK_QIAN"))) if v}
SCENE_LOCATION = 'the ochre rammed-earth main courtyard of Xuanquan Post: a wooden inspection table with scorched ledgers and a bronze tally, a healthy dark-chestnut Ferghana stallion by the timber rail'
SCENE_LIGHT = 'clear radiant golden sunrise light'


def _scene(**kw: Any) -> dict[str, Any]:
    base = {
        "scene_id": 'xuanquan_courtyard_sunrise', "location": SCENE_LOCATION, "lighting": SCENE_LIGHT,
        "cast_names": CAST_NAMES, "cast_desc": {k: CAST_DESC[k] for k in kw["refs"] if k in CAST_DESC},
        "voices": {k: VOICE_SPECS[k] for k in kw["refs"] if k in VOICE_SPECS}, "min_id": 0.65,
    }
    base.update(kw)
    return base


# v3.9 整场戏模式：一场戏一次生成，同一段生成里原生多镜头切换、多人同框对戏、有动机的运镜
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=78011, length=260, refs=["suhe", "qian"], emotion="setup",
        sound="A horse snorting healthily, morning birds, gentle wind.",
        beats=[
            {"at": 0.0, "focus": "suhe", "scale": "wide", "id_check": False,
             "camera": "Wide shot in golden sunrise; the camera glides forward",
             "action": "the chestnut stallion tosses its head, strong again, as {suhe} strokes its neck"},
            {"at": 2.2, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe} in warm sunlight, her face large in frame",
             "action": "{suhe} turns from the horse with a small relieved smile",
             "line": "余毒全清了，三匹汗血马随时能上路！", "tone": "warm, relieved"},
            {"at": 6.3, "speaker": "qian", "focus": "qian",
             "camera": "Chest-up close-up of {qian}; the camera holds as he bows",
             "action": "{qian} clasps his hands in a deep Han salute, eyes wet with gratitude",
             "line": "沈啬夫明察！若非焦册，老朽百口莫辩！", "tone": "earnest, grateful"},
        ],
    ),
    _scene(
        idx=2, seed=78012, length=277, refs=["shen", "zhao"], emotion="climax",
        sound="A bronze plaque set on wood, running footsteps, a gate creaking.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Extreme close-up insert on the inspection table",
             "action": "a weathered hand lays the bronze Chang'an grain tally down beside the scorched ledger"},
            {"at": 2.2, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen} in sunlight, his face large in frame",
             "action": "{shen} looks down at the tally, then raises his resolute eyes toward the east",
             "line": "贡马活了，可长安军粮黑手——账才刚开！", "tone": "quiet, resolute"},
            {"at": 6.8, "speaker": "zhao", "focus": "zhao",
             "camera": "Handheld tracking chest-up shot of {zhao} running through the courtyard gate toward the camera",
             "action": "{zhao} skids to a stop, staring back over his shoulder in disbelief",
             "line": "啬夫！门外同时来了两支和亲使团，都持天子真节！", "tone": "stunned, shouting"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_SUNRISE_TRIUMPH,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical triumph and new-mystery sunrise film score, "
    "opening with warm soaring xiao flute, noble guzheng and rich orchestral morning warmth celebrating justice and the recovered Ferghana horse, "
    "then shifting crisply in the final seconds into an intriguing dramatic imperial bronze-bell cliffhanger hook; "
    "purely instrumental, no vocals, generous midrange space for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 5
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
