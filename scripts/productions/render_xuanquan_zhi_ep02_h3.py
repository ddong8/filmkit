#!/usr/bin/env python3
"""《悬泉置》第 2 集《黑沙锁门，草药验毒》(xuanquan_zhi_ep02) —— 40 集西汉丝绸之路边塞悬疑长剧第一单元中篇。

跨集连戏严格承接第 1 集《风沙孤驿，半枚假符》：
1. 角色圣经 100% 锁定复用第 1 集 char_shen / char_zhao / char_kang，并首次常驻登场河西医女「苏合」(char_suhe，肤色光影自动对齐沈归)；
2. 时间线无缝承接第 1 集黄昏匈奴重箭钉柱之后——亥时入夜，木门闩死，柱上仍插着那两支匈奴黑羽箭；
3. 道具圣经延续青铜环首书刀与环首铁短刀，新增「苦碱狼毒黑羽箭头」与「《邮书律》草料饮水流水汉简」；
4. 全集 9 镜全部控制单镜 1-2 人，零多人崩坏；镜 4 为 100mm 单手书刀刮验箭头白碱霜无脸微距实证拍；镜 9 埋出全季暗线「玄鸟暗记」密简。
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
EPISODE_SLUG = "ep02"
EPISODE_NUM = 2
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep02"
FILM_TITLE = "黑沙锁门，草药验毒"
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

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "xuanquan_post_night": {
        "name": "西汉敦煌悬泉置夯土孤驿深夜正堂",
        "path": ASSETS_DIR / "scene_xuanquan_post_night.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang frontier courier post hall (Xuanquan Post, 102 BC) at tense desert night immediately following a dusk ambush, "
            "thick weathered ochre-earth rammed-clay walls and rugged dark timber beams, heavy wooden doors now barred shut with a thick dark timber crossbar, "
            "two dark-feathered steppe war arrows still embedded in the left timber hall pillar, "
            "rough-hewn wooden official desk lit warmly by two flickering bronze oil lamps with unrolled bamboo courier ledgers and clay herb dish, "
            "faint cold indigo desert moonlight creeping through narrow cracks around the barred doorway"
        ),
        "lighting": "dramatic warm 2800K flickering bronze oil-lamp light inside contrasting against cold moonlit indigo drafts along the barred door cracks, authentic cinematic shadows",
        "weather": "cold windswept Gobi desert night howling outside the rammed-earth walls",
        "view": "wide",
    },
    "xuanquan_courtyard_night": {
        "name": "西汉悬泉置月夜后院土墙与马槽",
        "path": ASSETS_DIR / "scene_xuanquan_courtyard_night.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang frontier courier post rear earthen courtyard and open timber stable stalls under stark cold desert moonlight, "
            "weathered low ochre rammed-earth perimeter wall against dark vast Gobi desert night sky, "
            "a heavy rough-hewn wooden horse fodder trough piled with fresh dry golden-tan hay and shadowed timber posts, faint drifting night sand"
        ),
        "lighting": "crisp cold bluish-silver desert moonlight rim light with warm amber bronze lantern bounce inside the stable shadows",
        "weather": "cold windswept Gobi desert night under clear moon",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_poison_arrow": {
        "name": "苦碱狼毒黑羽匈奴铁箭头",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_poison_arrow.jpg",
        "description": (
            "authentic Western Han period steppe nomad forged three-edged iron war arrowhead bound to dark wooden shaft, "
            "visibly crusted with powdery white Gobi alkali salt frost and faint dark-green dried wolfbane herbal resin along its metal grooves, museum-grade historical patina"
        ),
    },
    "prop_ledger_slips": {
        "name": "悬泉置邮书律草料汉简册",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_ledger_slips.jpg",
        "description": (
            "authentic Western Han Dynasty unrolled wooden bamboo slip ledger (Han Jian) bound with double hemp cords showing neat black-ink Han clerical script columns recording horse rations and water tallies"
        ),
    },
    "prop_han_knife": {
        "name": "西汉青铜环首书刀",
        "category": "tool",
        "path": ASSETS_DIR / "prop_han_knife.jpg",
        "description": "authentic Western Han Dynasty small patinated dark-bronze ring-handled scribe scraping knife (Shu Dao, 16cm long)",
    },
    "prop_han_dagger": {
        "name": "西汉环首铁短刀",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_dagger.jpg",
        "description": "authentic Western Han Dynasty forged dark-iron ring-pommel short garrison sword (Huan Shou Dao) with hemp-wrapped grip and worn dark leather scabbard",
    },
    "prop_blackbird_slip": {
        "name": "玄鸟暗记绝密漆木汉简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_blackbird_slip.jpg",
        "description": (
            "authentic Western Han Dynasty dark black-lacquered wooden secret courier slip half-dusted with dry hay, "
            "engraved cleanly at the top with a sharp archaic crimson-and-gold stylized Han Blackbird seal mark (Xuan Niao emblem), museum-grade patina"
        ),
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
        "scene_lighting": "warm flickering bronze oil lamp inside a Western Han rammed-earth courier hall at desert night, dry natural matte skin",
    },
    "kang": {
        "character_desc": "40-year-old shrewd rugged Silk Road frontier trader Kang with trimmed beard",
        "outfit_desc": "dust-stained heavy dark-ochre wool felt desert cloak over weathered dark leather frontier tunic",
        "scene_lighting": "cold desert moonlight outside rammed-earth courier post walls at night, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "warm flickering bronze oil lamp inside a Western Han rammed-earth courier hall at desert night, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "warm flickering bronze oil lamp inside a Western Han rammed-earth courier hall at desert night, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "kang": ASSETS_DIR / "char_kang.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "suhe": ASSETS_DIR / "char_suhe.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {
    k: EP01_DIR / "voice_anchors" / f"{k}.wav"
    for k in ("shen", "zhao", "kang")
    if (EP01_DIR / "voice_anchors" / f"{k}.wav").exists()
}

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "康商", "look": LOOK_KANG, "voice": "zh-CN-YunjianNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
]

STYLE_XUANQUAN_NIGHT = (
    "Prestige Chinese historical suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic grain, gritty authentic Western Han Silk Road desert night realism), "
    "inside the weathered ochre rammed-earth hall and moonlit rear courtyard of Dunhuang Xuanquan Frontier Courier Post under flickering warm bronze oil-lamp light and cold silver desert moonlight "
    "(100% authentic weathered dry-matte natural skin with realistic pores and vivid lived-in natural acting with real body movement, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin with icy frontier menace, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise and quiet frontier steadiness, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "kang": "Kang the merchant", "zhou": "Registrar Zhou Yan"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("kang", globals().get("LOOK_KANG")), ("zhou", globals().get("LOOK_ZHOU"))) if v}
SCENE_LOCS = {'xuanquan_post_night': ('the barred hall of Xuanquan courier post at night: ochre rammed-earth walls, a timber desk, arrows stuck in the door', 'warm flickering bronze oil-lamp light against cold moonlight through cracks'), 'xuanquan_courtyard_night': ('the rear earthen courtyard and timber stable stalls of Xuanquan Post at night, a wooden hay trough', 'cold silver moonlight with warm amber lantern glow')}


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
        idx=1, seed=77211, scene_id="xuanquan_post_night", length=277, refs=["zhao", "suhe"], emotion="tension",
        sound="A heavy crossbar slamming into brackets, arrows thudding into wood, hooves outside.",
        beats=[
            {"at": 0.0, "focus": "zhao", "scale": "wide", "id_check": False,
             "camera": "Wide handheld shot; the camera pushes toward the door",
             "action": "{zhao} slams the heavy wooden crossbar into the iron brackets as arrows thud into the door"},
            {"at": 2.0, "speaker": "zhao", "focus": "zhao",
             "camera": "Chest-up close-up of {zhao} by the barred door, his face large in frame",
             "action": "{zhao} catches his breath, gripping his sword, and turns to the room",
             "line": "啬夫，门外马蹄声乱箭封门，咱只有八个人！", "tone": "tense, urgent"},
            {"at": 6.6, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe}, her face large in frame; the camera pushes in slowly",
             "action": "{suhe} pulls an arrow from the door, turns it in the lamplight and frowns",
             "line": "慢着！箭杆粗糙杂乱，绝非匈奴主力，先验毒！", "tone": "sharp, analytical"},
        ],
    ),
    _scene(
        idx=2, seed=77212, scene_id="xuanquan_post_night", length=277, refs=["suhe", "shen"], emotion="reveal",
        sound="A knife tip touching broth, a faint fizz, lamp crackle.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Extreme close-up macro insert on a clay bowl; the camera pushes in slightly",
             "action": "a knife tip coated with white powder dips into golden herbal broth, which instantly blooms pitch-black with fine bubbles"},
            {"at": 2.2, "speaker": "suhe", "focus": "suhe",
             "camera": "Chest-up close-up of {suhe}, her face large in frame",
             "action": "{suhe} looks up from the blackened broth, eyes sharp",
             "line": "汤黑起沫！箭沾枯水滩苦碱，是小股越境死士！", "tone": "quick, certain"},
            {"at": 6.8, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}; the camera pushes in",
             "action": "{shen} narrows his eyes, thinking fast, then turns toward the rear of the post",
             "line": "人少敢封门必是虚招！他们要毒后院官马！", "tone": "calm, cutting"},
        ],
    ),
    _scene(
        idx=3, seed=77213, scene_id="xuanquan_post_night", length=141, refs=["shen"], emotion="tension",
        sound="Swords drawn, quick footsteps.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Chest-up close-up of {shen}, handheld, the camera follows him as he moves",
             "action": "{shen} grabs a bronze lantern and points toward the front door, then the back",
             "line": "赵虎守前门，苏合跟我去后院，抓活口！", "tone": "firm, commanding"},
        ],
    ),
    _scene(
        idx=4, seed=77214, scene_id="xuanquan_courtyard_night", length=192, refs=["shen", "suhe"], emotion="twist",
        sound="Powder hissing onto hay, hurried boots, lantern rattling.",
        beats=[
            {"at": 0.0, "no_face": True,
             "camera": "Close-up insert on the moonlit hay trough",
             "action": "a gloved hand shakes white poison powder from a leather pouch onto the hay, then jerks back into shadow"},
            {"at": 2.6, "speaker": "shen", "focus": "shen",
             "camera": "Medium close shot of {shen} holding a lantern with {suhe} beside him, faces clearly lit",
             "action": "{shen} and {suhe} halt at the overturned trough; {shen} crouches and picks up a black-lacquered slip with a crimson-gold Blackbird emblem",
             "line": "草料动过了——这玄鸟密简，竟落在这儿！", "tone": "stunned, low"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_NIGHT,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical night suspense film score, "
    "tense muted low cello ostinato, haunting sparse Chinese guqin harmonics and bamboo xiao whispers over cold desert night wind, "
    "building taut forensic intrigue toward a chilling resonant bronze-bell revelation climax; "
    "purely instrumental, no vocals, generous midrange headroom for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
MOTION_STRIP_SPEAKER = "suhe"
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
