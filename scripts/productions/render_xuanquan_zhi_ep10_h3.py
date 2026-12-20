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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, resonant 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with dignified vindication, zero regional accent",
    "zhao": "firm, earnest, alarmed yet resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin, zero regional accent",
    "suhe": "clear, warm, steady 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with serene satisfaction, zero regional accent",
    "qian": "earnest, deeply grateful, humbled 48-year-old mainland Chinese granary clerk voice speaking crisp standard Mainland Mandarin, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 78001, "speaker": "", "cast": ["苏合"], "refs": [], "keyframe_refs": ["suhe"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿院马槽", "outfit": "汗血头马康复昂首嘶鸣",
        "line": "",
        "overlay": "第十集 · 第二单元大结局 · 公堂验草，血马昭雪",
        "must_show_events": [
            "bathed in radiant golden desert sunrise inside the Xuanquan Post courtyard, the recovered gleaming dark-chestnut Ferghana tribute stallion stands tall shaking its mane proudly beside gentle apothecary Su He resting a steady palm on its neck"
        ],
        "first_frame_prompt": (
            "Glorious 28mm wide low-angle prestige cinema morning opening shot inside the radiant sunrise courtyard of Xuanquan Post: "
            "ONLY ONE human figure in frame — calm frontier apothecary Su He in muted indigo-grey coarse linen Han tunic standing beside the recovered magnificent gleaming dark-chestnut Ferghana tribute stallion standing proud and strong in golden morning light — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE SUNRISE OPENING SHOT pushing gently forward with ZERO jump cuts and ONLY ONE human character in frame: "
            "bathed in radiant golden Gobi morning light, the recovered majestic dark-chestnut Ferghana tribute stallion lifts its head tossing its mane vigorously beside smiling apothecary Su He resting her palm calmly on its warm shoulder."
        ),
        "sound": "Proud resonant healthy stallion whinny ringing across the crisp sunlit courtyard, gentle morning desert breeze.",
        "emotion": "heal",
    },
    {
        "idx": 2, "seed": 78002, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 97, "duration": 4.0,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿院", "outfit": "靛灰粗麻汉代医女服",
        "line": "余毒全清了，三匹汗血马随时能上路！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up bathed in warm golden desert sunrise inside Xuanquan Post courtyard: "
            "frontier apothecary Su He framed strictly from chest up with quiet serene pride shining in her calm intelligent eyes angled off-screen left"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Locked 85mm sunlit chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) lets a subtle warm relieved smile touch her lips, blinks softly in golden morning sun and reports off-screen left that every tribute stallion is completely cured."
        ),
        "tone": "warm, clear, quietly triumphant medical relief",
        "sound": "Crisp peaceful desert morning breeze, distant happy horse snort.",
        "emotion": "heal",
    },
    {
        "idx": 3, "seed": 78003, "speaker": "qian", "cast": ["钱仓曹"], "refs": ["qian"],
        "arcface_ref": "qian", "use_anchor": "qian", "min_id": 0.65, "length": 97, "duration": 4.0,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿院", "outfit": "橄榄褐粗麻仓曹吏服",
        "line": "沈啬夫明察！若非焦册，老朽百口莫辩！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the radiant golden sunrise courtyard: "
            "deeply relieved granary quartermaster Qian in dusty olive-brown linen Han clerk robe bowing respectfully with clasped hands toward off-screen right, sincere gratitude etched on his weathered face"
        ),
        "ref_desc": f"<Picture 1> is granary quartermaster Qian ({LOOK_QIAN}).",
        "action": (
            "Steady 50mm sunlit medium shot holding exact framing throughout with ZERO jump cuts: "
            "Quartermaster Qian (<Picture 1>) clasps his weathered hands in an earnest Han salute bowing respectfully off-screen right, thanking Shen Gui sincerely for clearing his name."
        ),
        "tone": "earnest, deeply humbled, heartfelt gratitude",
        "sound": "Soft rustle of coarse linen robe, warm sunlit morning quiet.",
        "emotion": "heal",
    },
    {
        "idx": 4, "seed": 78004, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_soot_ledger", "prop_copper_tally"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿院公案", "outfit": "焦册与长安铜牌并置铁证",
        "line": "",
        "overlay": "焦边粮册、夹层毒草、长安铜牌三证俱全 · 冯彪押送敦煌郡府",
        "must_show_events": [
            "a single weathered male hand resting calmly atop the sunlit timber table placing the blackened bronze Chang'an grain tally squarely beside the scorched bamboo accounting ledger in crisp golden morning light, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot on the sunlit rough wooden courtyard table: "
            "ONLY ONE weathered male hand gently setting the patinated dark-bronze Chang'an grain-bureau waist tally cleanly beside the scorched-edge Western Han bamboo accounting ledger in rich golden morning sun — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the scorched bamboo accounting ledger; <Picture 2> is the bronze Chang'an grain tally plaque.",
        "action": (
            "Locked-off 100mm static macro case-closed insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "in clear golden desert morning light, the weathered male hand lays the bronze Chang'an grain tally (<Picture 2>) firmly beside the scorched bamboo accounting ledger (<Picture 1>) on the wooden table with decisive finality."
        ),
        "sound": "Crisp heavy metallic clink of bronze plaque set squarely onto wooden desk.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 78005, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿院", "outfit": "玄褐麻布汉代公服",
        "line": "贡马活了，可长安军粮黑手——账才刚开！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up bathed in radiant golden morning sun inside Xuanquan Post courtyard: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe framed cleanly from chest up, calm steely eyes glistening with quiet unshakeable resolve angled off-screen right"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle sunlit close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) glances briefly down at the Chang'an tally then raises his calm resolute eyes off-screen right promising to audit the Chang'an grain syndicate to the very end."
        ),
        "tone": "calm, resonant, steel-willed quiet determination",
        "sound": "Warm soaring morning strings suddenly interrupted by urgent galloping bells outside the gate.",
        "emotion": "heal",
    },
    {
        "idx": 6, "seed": 78006, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 117, "duration": 4.9,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_sunrise", "location": "悬泉置朝阳驿门", "outfit": "汉代短褐惊报新案",
        "line": "啬夫！门外同时来了两支和亲使团，都持天子真节！",
        "outro": "第二单元《贡马绝粮案》完 · 下单元《假和亲使团》敬请期待",
        "foley_cues": [{"type": "battle_horn", "at": 0.18, "gain": 0.60}],
        "first_frame_prompt": (
            "Dynamic 50mm sunlit waist-up cinema closing cliffhanger medium shot inside the golden morning courtyard doorway of Xuanquan Post: "
            "young frontier soldier Zhao Hu rushing in from the bright desert gateway with eyes wide in utter astonishment pointing back toward the open sunlit Silk Road horizon, urgent wind whipping his dark cloth cap ties"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}).",
        "action": (
            "Dynamic 50mm sunlit cliffhanger shot pushing briskly closer with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) hurries through the bright morning courtyard gate staring in utter stunned disbelief off-screen left as he shouts the impossible news — two identical imperial marriage envoys carrying authentic Han imperial staffs have arrived at Xuanquan Post simultaneously."
        ),
        "tone": "breathless, astonished, electrifying next-arc cliffhanger urgency",
        "sound": "Rhythmic imperial carriage bells and double bronze chimes approaching outside the earthen gate, dramatic sweeping string cliffhanger sting.",
        "emotion": "climax",
    },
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
