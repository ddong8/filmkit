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
FILM_TITLE = "余毒尽清，双节临门"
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
FILM_FINISH = "natural_2383"
OUTPUT_FPS = 24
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


# v4.0 整场戏模式（三轮编剧精修版）：汗血马咳出残毒昂首苏醒强钩子 + 简练平反 + 门外双汉节并立视觉奇观 + 完美收官新单元钩子
SHOTS: list[dict[str, Any]] = [
    _scene(
        idx=1, seed=78011, length=328, refs=["suhe", "qian"], emotion="setup",
        sound="A stallion coughing sharply once then letting out a ringing triumphant neigh, hooves thudding golden dust, radiant sunrise breeze.",
        beats=[
            {"at": 0.0, "focus": "suhe", "scale": "medium_wide", "id_check": False,
             "camera": "Dynamic low-angle sunrise shot pushing in fast toward the dark-chestnut Ferghana stallion beside the timber rail as {suhe} steadies its halter",
             "action": "the prized stallion snorts out one final droplet of dark foam, then throws its proud head high into the golden morning light with a ringing neigh"},
            {"at": 3.2, "speaker": "suhe", "focus": "suhe", "scale": "closeup",
             "camera": "Warm golden-lit close-up of {suhe} turning from the stallion toward {qian}; the camera drifts gently left",
             "action": "{suhe} wipes dust from her palm with a bright relieved smile",
             "line": "最后一缕黑毒吐出来了！三匹汗血马随时能入关！", "tone": "warm, relieved, confident"},
            {"at": 8.4, "speaker": "qian", "focus": "qian", "scale": "medium",
             "camera": "Medium shot tracking smoothly as {qian} steps forward and performs a deep solemn Western Han clasped-hand bow",
             "action": "{qian} bows low with eyes glistening in gratitude",
             "line": "沈啬夫明察秋毫！若非抢出焦册，老朽百口莫辩！", "tone": "earnest, deeply grateful"},
        ],
    ),
    _scene(
        idx=2, seed=78012, length=311, refs=["shen", "qian", "suhe"], emotion="heal",
        sound="Wooden seal stamping cleanly onto a clay tablet, bamboo slips rustling, warm morning wind.",
        beats=[
            {"at": 0.0, "no_face": True, "scale": "extreme_closeup",
             "camera": "100mm macro insert tilting smoothly across the sunlit wooden inspection table",
             "action": "a weathered hand stamps a fresh clay dispatch seal onto a clean wooden clearance slip beside the tied scorched bamboo ledger"},
            {"at": 2.8, "speaker": "shen", "focus": "shen", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {qian} onto {shen} handing him the sealed clearance wooden slip",
             "action": "{shen} passes the wooden slip across with calm dignity as {suhe} watches beside the table",
             "line": "官仓清白还你了。今后草捆，务必双人核秤封签。", "tone": "measured, dignified"},
            {"at": 8.0, "speaker": "suhe", "focus": "suhe", "scale": "closeup",
             "camera": "Close-up of {suhe} gazing down at the blackened bronze Chang'an tally left on the wood, then up at {shen}",
             "action": "{suhe} touches the bronze tally edge thoughtfully",
             "line": "冯彪供出书吏，可长安背后那只手，真能挖出来？", "tone": "thoughtful, concerned"},
        ],
    ),
    _scene(
        idx=3, seed=78013, length=260, refs=["shen"], emotion="pause",
        sound="Distant desert wind rising across the ramparts, soft metallic clink of the bronze tally tucked into hemp cloth.",
        beats=[
            {"at": 0.0, "no_face": True, "scale": "extreme_closeup",
             "camera": "Macro close-up tracking {shen}'s hand lifting the blackened bronze tiger-and-grain tally from the table",
             "action": "the weathered fingers close firmly around the bronze tally and tuck it cleanly inside the charcoal cross-collar robe"},
            {"at": 2.6, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Slightly low-angle close-up of {shen} turning his profile into the blazing eastern sunrise; the camera pushes in slowly",
             "action": "{shen} lifts his resolute eyes toward the sunlit eastern Silk Road horizon",
             "line": "贡马活了，可长安军粮黑手——这笔账，才刚起头！", "tone": "quiet, resonant, resolute"},
        ],
    ),
    _scene(
        idx=4, seed=78014, length=345, refs=["zhao", "shen", "suhe"], emotion="twist",
        sound="Urgent distant bronze courier bells clanging, heavy wooden post gates groaning open, boots pounding across the courtyard.",
        beats=[
            {"at": 0.0, "focus": "zhao", "scale": "medium_wide", "id_check": False,
             "camera": "Dynamic handheld tracking shot retreating rapidly ahead of {zhao} sprinting through the towering rammed-earth gate into the sunlit yard",
             "action": "{zhao} skids to a dusty stop in front of {shen} and {suhe}, chest heaving as he points back toward the open eastern gateway"},
            {"at": 3.0, "speaker": "zhao", "focus": "zhao", "scale": "closeup",
             "camera": "Tight handheld close-up of {zhao}, eyes wide with urgent shock",
             "action": "{zhao} thrusts two trembling fingers toward the blazing gateway",
             "line": "啬夫大事不好！门外来了两支和亲使团，仪仗一模一样！", "tone": "stunned, breathless, shouting"},
            {"at": 8.0, "no_face": True, "scale": "wide",
             "camera": "Dramatic wide view framed through the sunlit post archway out into swirling golden desert dust",
             "action": "two identical Western Han ceremonial yak-tail imperial staffs (Han Jie) and matching crimson silk envoy banners flutter side by side in the desert wind outside the gate"},
            {"at": 10.6, "speaker": "suhe", "focus": "suhe", "scale": "closeup",
             "camera": "Sharp close-up of {suhe} freezing beside {shen}, brows knitting instantly",
             "action": "{suhe} glances from the twin banners to {shen} in genuine shock",
             "line": "长安只发了一道出塞诏，怎会有两支使团？！", "tone": "sharp, astonished"},
        ],
    ),
    _scene(
        idx=5, seed=78015, length=277, refs=["zhao", "shen"], emotion="climax",
        sound="Twin ceremonial yak-tail banners snapping in the desert wind, ominous imperial bronze bell tolling.",
        beats=[
            {"at": 0.0, "speaker": "zhao", "focus": "zhao", "scale": "ots",
             "camera": "Over-the-shoulder close-up from behind {shen} onto {zhao} gripping his sword hilt",
             "action": "{zhao} swallows hard, voice dropping with stunned urgency",
             "line": "最要命的是——两队举的，全是验不出假的天子真节！", "tone": "urgent, stunned"},
            {"at": 5.2, "speaker": "shen", "focus": "shen", "scale": "closeup",
             "camera": "Low-angle tight close-up of {shen} turning slowly toward the blazing sunlit gateway; the camera pushes in dramatically",
             "action": "{shen}'s calm eyes narrow into razor focus, a steady fearless breath lifting his shoulders as he steps forward",
             "line": "双节并至，必有一真一鬼——开中门，请两队同堂验节！", "tone": "commanding, gripping, cliffhanger"},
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
