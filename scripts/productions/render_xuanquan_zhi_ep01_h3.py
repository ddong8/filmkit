#!/usr/bin/env python3
"""《悬泉置》第 1 集《风沙孤驿，半枚假符》(xuanquan_zhi_ep01) —— 40 集西汉丝绸之路边塞悬疑长剧先导集。

核心工业标准（复用 v3.6.0 + v3.7.0 + 自然微表演与防硬切全套升级）：
1. 开拍前 0-GPU 执行 v3.7.0 五维剧本审定，确保史实细节、语速节奏、动作因果与电影分镜多样性全部高分达标；
2. 单一场景母图圣经（SCENE_BIBLE）：西汉敦煌夯土孤驿「悬泉置」黄昏正堂与驿院，大漠残阳、厚重夯土墙、粗木公案、竹简格与摇曳油灯 100% 统一；
3. 两件西汉刚体考据道具圣经（PROP_BIBLE）：削木竹简过关符传（含红泥封缄与简背暗刻狼记）+ 西汉环首铁短刀；
4. 全部 9 镜首帧即终景（Frame-1 = Shot-Scale Lock），镜 1/5/9 走纯净 FL2VA 零跳切，镜 5 为 100mm 单手削刀拨沙验伪微距特写，全员克制收着演的正剧级自然微表情。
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
EPISODE_SLUG = "ep01"
EPISODE_NUM = 1
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep01"
FILM_TITLE = "风沙孤驿，半枚假符"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa")

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

# 场景母图圣经（SCENE_BIBLE）：纯无人西汉敦煌大漠孤驿「悬泉置」黄昏正堂与院门
SCENE_BIBLE = {
    "xuanquan_post_dusk": {
        "name": "西汉敦煌悬泉置夯土孤驿正堂",
        "path": ASSETS_DIR / "scene_xuanquan_post_dusk.jpg",
        "description": (
            "Authentic Western Han Dynasty Dunhuang frontier courier post hall (Xuanquan Post, 102 BC) at late desert sunset, "
            "thick weathered ochre-earth rammed-clay walls and rugged dark timber roof beams, "
            "a heavy rough-hewn wooden official desk in the center holding stacked wooden bamboo slips (Han jian), bronze inkstone and a warm flickering bronze oil lamp, "
            "tall weathered wooden pigeonhole racks filled with rolled bamboo scrolls along the left clay wall, "
            "through the open heavy wooden doorway in the rear stretches the vast windswept golden-orange Gobi desert courtyard with wooden horse hitching posts and swirling amber dusk sand"
        ),
        "lighting": "dramatic warm 3400K flickering bronze oil-lamp light inside balanced with slanting golden-amber desert dusk sunbeams cutting through the open doorway, natural dusty cinema depth",
        "weather": "dry golden-hour Gobi desert dusk with faint drifting windblown sand outside the doorway",
        "view": "wide",
    },
}

# 核心考据道具圣经（PROP_BIBLE）：西汉木简过关符传 + 西汉环首铁短刀
PROP_BIBLE = {
    "prop_han_passport": {
        "name": "西汉红泥封缄染血木简符传",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_passport.jpg",
        "description": (
            "authentic Western Han Dynasty weathered pale-tan wooden passport slip bundle (Fu Zhuan, 23cm long) bound tightly with coarse hemp cord and hastily resealed with a slightly damp dark-terracotta clay seal lump (Feng Ni), "
            "a faint dried dark-crimson bloodstain and sharp blade nick hidden just beneath the edge of the fresh clay seal, museum-grade historical patina"
        ),
    },
    "prop_han_dagger": {
        "name": "西汉环首铁短刀",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_dagger.jpg",
        "description": (
            "authentic Western Han Dynasty forged dark-iron ring-pommel short garrison sword (Huan Shou Dao) with hemp-wrapped wooden grip, circular iron ring pommel and weathered dark leather-wrapped wooden scabbard"
        ),
    },
    "prop_han_knife": {
        "name": "西汉青铜环首书刀",
        "category": "tool",
        "path": ASSETS_DIR / "prop_han_knife.jpg",
        "description": "authentic Western Han Dynasty small patinated dark-bronze ring-handled scribe scraping knife (Shu Dao, 16cm long) for scraping bamboo slips and prying clay seals",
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

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "warm golden desert sunset and flickering bronze oil lamp inside a Western Han rammed-earth courier post hall, dry natural matte skin",
    },
    "kang": {
        "character_desc": "40-year-old shrewd rugged Silk Road frontier trader Kang with trimmed beard",
        "outfit_desc": "dust-stained heavy dark-ochre wool felt desert cloak over weathered dark leather frontier tunic",
        "scene_lighting": "warm golden desert sunset and oil lamp inside the Western Han rammed-earth courier hall, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "warm golden desert sunset and oil lamp inside the Western Han rammed-earth courier hall, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "kang": ASSETS_DIR / "char_kang.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "康商", "look": LOOK_KANG, "voice": "zh-CN-YunjianNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
]

STYLE_XUANQUAN = (
    "Prestige Chinese historical suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Silk Road desert realism), "
    "inside the weathered ochre rammed-earth hall of Dunhuang Xuanquan Frontier Courier Post at golden sunset with warm flickering oil lamp light, bamboo scrolls and drifting desert dust motes "
    "(100% authentic weathered dry-matte natural skin with realistic pores and subtle vivid lived-in natural acting with real body movement, zero AI plastic smoothness and zero glossy studio lighting)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin, shifting from persuasive urgency to icy menace, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
}

CAST_NAMES = {"shen": "Shen Gui", "zhao": "Zhao Hu", "suhe": "Su He", "kang": "Kang the merchant", "zhou": "Registrar Zhou Yan"}
CAST_DESC = {k: v for k, v in (("shen", globals().get("LOOK_SHEN")), ("zhao", globals().get("LOOK_ZHAO")), ("suhe", globals().get("LOOK_SUHE")),
                                ("kang", globals().get("LOOK_KANG")), ("zhou", globals().get("LOOK_ZHOU"))) if v}
SCENE_LOCS = {'xuanquan_post_dusk': ('the hall of Xuanquan courier post: thick ochre rammed-earth walls, a rough timber desk with bamboo scrolls, heavy wooden doors open to the desert', 'warm flickering bronze oil-lamp light mixed with slanting golden desert sunset')}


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
        idx=1, seed=77111, scene_id="xuanquan_post_dusk", length=277, refs=["kang", "zhao"], emotion="setup",
        sound="Doors banging open, desert wind and dust, hurried boots, a palm slapping wood.",
        beats=[
            {"at": 0.0, "focus": "kang", "scale": "wide", "id_check": False,
             "camera": "Wide handheld shot from inside the hall; the camera pushes in toward the doors",
             "action": "the heavy doors fly open in swirling golden dust and {kang} strides in, breathing hard, clutching a sealed wooden passport slip"},
            {"at": 2.2, "speaker": "kang", "focus": "kang",
             "camera": "Chest-up close-up of {kang} at the desk, his face large in frame; handheld",
             "action": "{kang} slaps the passport slip onto the desk and leans in urgently",
             "line": "军侯遇袭托我送急檄，符传在此！速换快马！", "tone": "urgent, commanding"},
            {"at": 6.9, "speaker": "zhao", "focus": "zhao",
             "camera": "Chest-up close-up of {zhao}, his face large in frame; the camera pushes in slowly",
             "action": "{zhao} glances down at the seal, then turns to his magistrate off-screen, anxious",
             "line": "啬夫，符传印泥都不假！误了军情咱担不起！", "tone": "earnest, anxious"},
        ],
    ),
    _scene(
        idx=2, seed=77112, scene_id="xuanquan_post_dusk", length=277, refs=["shen", "kang"], emotion="reveal",
        sound="A bronze knife prying clay, a sharp crack, lamp flame hissing, tense silence.",
        beats=[
            {"at": 0.0, "speaker": "shen", "focus": "shen",
             "camera": "Slightly low-angle chest-up close-up of {shen}, his face large in frame; gentle handheld",
             "action": "{shen} presses a thumb into the clay seal, then lifts his calm eyes to Kang",
             "line": "敦煌封泥干得快，你这泥怎么还潮着？", "tone": "calm, quietly probing"},
            {"at": 4.0, "no_face": True,
             "camera": "Extreme close-up macro insert on the clay seal; the camera pushes in slightly",
             "action": "a bronze scribe knife pries the damp terracotta seal and a hairline crack beneath seeps dark crimson blood"},
            {"at": 6.2, "speaker": "shen", "focus": "shen",
             "camera": "Low-angle chest-up close-up of {shen}; the camera pushes in slowly",
             "action": "{shen} straightens up, squares his shoulders and points the knife at Kang",
             "line": "新泥盖旧血，封口重撬过——你截杀了信使！", "tone": "cold, decisive"},
        ],
    ),
    _scene(
        idx=3, seed=77113, scene_id="xuanquan_post_dusk", length=277, refs=["kang", "zhao", "shen"], emotion="climax",
        sound="A piercing bone whistle, thundering hooves outside, a desk crashing over, arrows thudding into wood.",
        beats=[
            {"at": 0.0, "speaker": "kang", "focus": "kang",
             "camera": "Chest-up close-up of {kang}, his face large in frame; handheld",
             "action": "{kang}'s face turns icy, a thin smile, and he lifts a dark bone whistle to his lips",
             "line": "眼挺毒。可惜这驿里，留不得活口了！", "tone": "icy, menacing"},
            {"at": 4.6, "speaker": "zhao", "focus": "zhao",
             "camera": "Low-angle chest-up close-up of {zhao}; the camera pushes in",
             "action": "{zhao} hears hooves thunder outside, draws his sword and steps in front of his magistrate",
             "line": "啬夫小心，门外有铁骑！退后！", "tone": "alarmed, protective"},
            {"at": 8.0, "focus": "shen", "scale": "wide", "id_check": False,
             "camera": "Wide shot of the hall; the camera holds",
             "action": "{kang} flips the desk sending scrolls flying and bolts out the door; two arrows thud into the timber pillar as {shen} and {zhao} brace behind it, cavalry silhouettes outside"},
        ],
    ),
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / "score_xuanquan_zhi_ep01.mp3"
BGM_PROMPT = (
    "Epic gritty Western Han Dynasty Silk Road frontier suspense cinema score, "
    "haunting lone Chinese pipa plucking and dry desert wind over tense low rhythmic percussion and deep cello ostinato inside a dusty Dunhuang courier post, "
    "tightening into razor-sharp silent tension at the carved wolf-mark reveal, "
    "then swelling into a stark heroic ancient Chinese xun, erhu and heavy war drum cliffhanger crescendo; "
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
