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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
        "name": "西汉红泥封缄过关木简符传",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_han_passport.jpg",
        "description": (
            "authentic Western Han Dynasty weathered pale-tan wooden passport slip bundle (Fu Zhuan, 23cm long) bound tightly with coarse hemp cord and sealed with a stamped dark-terracotta clay seal lump (Feng Ni), "
            "subtle dark carved tiny crescent-wolf spy mark etched near the wooden notch on the underside, museum-grade historical patina"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and subtle restrained prestige-drama micro-expressions, zero AI plastic smoothness and zero glossy studio lighting)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin, shifting from persuasive urgency to icy menace, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77101, "speaker": "", "refs": [], "keyframe_refs": ["shen", "kang", "zhao"], "prop_refs": ["prop_han_passport"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 89, "duration": 3.7,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "黄昏孤驿三人入局",
        "line": "",
        "overlay": "公元前102年 · 敦煌悬泉置 · 大汉通往西域的最后一座孤驿",
        "first_frame_prompt": (
            "28mm wide low-angle prestige historical cinema establishing shot inside the ochre rammed-earth Western Han courier post hall at golden desert dusk: "
            "behind the heavy rough-hewn wooden official desk on the left stands calm magistrate Shen Gui in dark charcoal hemp Han robe beside a glowing bronze oil lamp and stacked bamboo scrolls; "
            "young garrison soldier Zhao Hu in earthy brown Han tunic stands alert near the left bamboo rack; "
            "striding briskly into the center from the sunlit sandy doorway on the right is dust-covered desert trader Kang in heavy ochre wool cloak carrying a hemp-bound wooden passport slip"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE ESTABLISHING SHOT with ZERO jump cuts and ZERO angle changes: "
            "the camera glides smoothly forward across the sunlit dusty rammed-earth Western Han courier hall as golden desert wind stirs faint dust motes in the open doorway — "
            "magistrate Shen Gui stands composed behind the wooden desk on the left, young soldier Zhao Hu watches vigilantly beside the scroll racks, "
            "and cloaked trader Kang steps purposefully toward the desk carrying a wooden bamboo passport slip."
        ),
        "sound": "Dry Gobi desert wind whistling softly outside thick clay walls, dusty leather boots stepping on packed earth floor, subtle bamboo scroll rustle.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77102, "speaker": "kang", "refs": ["kang"], "prop_refs": ["prop_han_passport"],
        "arcface_ref": "kang", "min_id": 0.65, "extract_anchor": "kang", "length": 109, "duration": 4.5,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "风沙土褐毛毡披风",
        "line": "沈驿长，太守急传在此，速换三匹快马！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the dusty rammed-earth Western Han courier post hall: "
            "shrewd bearded desert trader Kang in dust-stained heavy ochre wool cloak standing at the wooden desk, "
            "setting down the hemp-bound wooden Han passport slip with red clay seal squarely onto the dark wood surface while glancing off-screen left with calculated urgency and a veiled polite half-smile, "
            "warm sunset light streaming from the doorway behind him"
        ),
        "ref_desc": f"<Picture 1> is trader Kang ({LOOK_KANG}); <Picture 2> is the Western Han wooden passport slip with terracotta clay seal.",
        "action": (
            "Steady 50mm medium shot holding exact framing from frame 1 to final frame with ZERO zoom jumps: "
            "Kang (<Picture 1>) rests his weathered palm firmly beside the sealed wooden passport slip (<Picture 2>) on the desk, "
            "blinks naturally and leans slightly forward toward off-screen left delivering his urgent official demand with practiced composure."
        ),
        "tone": "smooth, urgent, practiced official haste masking quiet calculation",
        "sound": "Crisp hollow wooden tap of bamboo slip laid onto heavy timber desk, faint desert wind outside.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 77103, "speaker": "zhao", "refs": ["zhao"],
        "arcface_ref": "zhao", "min_id": 0.65, "extract_anchor": "zhao", "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "汉代粗布短褐与黑帻",
        "line": "驿长，有太守封泥，误了军情要掉脑袋！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the Western Han rammed-earth courier post hall: "
            "young frontier soldier Zhao Hu in earthy brown coarse hemp Han tunic and black soldier cloth cap standing against softly blurred wooden bamboo-scroll pigeonholes, "
            "looking urgently off-screen left toward Shen Gui with honest anxious concern and natural brows"
        ),
        "ref_desc": f"<Picture 1> is young garrison soldier Zhao Hu ({LOOK_ZHAO}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) glances briefly down toward the desk then snaps his earnest gaze off-screen left toward his magistrate, "
            "blinking nervously as he warns him in a hushed urgent undertone."
        ),
        "tone": "earnest, tense, hushed anxious frontier-soldier urgency",
        "sound": "Quiet dusty room tone, urgent hushed Mandarin speech.",
        "emotion": "tension",
    },
    {
        "idx": 4, "seed": 77104, "speaker": "shen", "refs": ["shen"], "prop_refs": ["prop_han_passport"],
        "arcface_ref": "shen", "min_id": 0.66, "extract_anchor": "shen", "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "玄褐麻布汉代公服",
        "line": "太守上月已换新印，你这符传哪来的？",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm oil-lit Western Han rammed-earth courier post hall: "
            "composed frontier magistrate Shen Gui in dark charcoal hemp Han robe and brown cloth head wrap framed strictly from chest up against softly blurred clay wall and bamboo scroll shelves, "
            "calm penetrating gaze angled off-screen right with quiet understated authority and relaxed natural brows"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO zoom jumps: "
            "Shen Gui (<Picture 1>) first looks down briefly with a calm unhurried blink, then raises his sharp tranquil eyes straight off-screen right toward Kang and asks his razor-sharp question without raising his voice — "
            "restrained prestige historical drama acting, natural blinks and quiet poise."
        ),
        "tone": "calm, unhurried, incisive scholarly stillness carrying quiet danger",
        "sound": "Sudden tense stillness inside the earth-walled hall, faint oil-lamp crackle.",
        "emotion": "twist",
    },
    {
        "idx": 5, "seed": 77105, "speaker": "", "refs": [], "prop_refs": ["prop_han_passport"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.38,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "单手青铜削刀拨沙验简",
        "line": "",
        "overlay": "削刀拨开黄沙，木简背面赫然刻着匈奴狼记",
        "must_show_events": [
            "a single steady hand holding a small dark bronze Han scraping knife brushing desert dust off the back of the weathered wooden passport slip to reveal a crisp carved crescent-wolf mark beside the terracotta clay seal, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot on the rough dark wooden desk bathed in warm bronze oil-lamp glow: "
            "ONLY ONE weathered male right hand enters cleanly from the left holding a small dark bronze Western Han scraping blade gently brushing dry yellow sand off the underside of the hemp-bound wooden passport slip beside the terracotta clay seal lump, "
            "cleanly exposing a crisp dark carved crescent-wolf spy mark etched into the pale wood — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact weathered Western Han wooden passport slip with terracotta seal and carved underside mark.",
        "action": (
            "Locked-off 100mm static macro cinema insert shot on the rough timber desk with ZERO camera cuts and ONLY ONE steady hand: "
            "the single right hand smoothly glides the small bronze scraping blade across the back of the weathered wooden passport slip (<Picture 1>), "
            "sweeping away fine desert dust to cleanly expose the stark carved dark crescent-wolf spy emblem beside the clay seal in warm flickering lamplight."
        ),
        "sound": "Crisp dry scrape of bronze blade brushing fine desert sand off aged wood in dead silence.",
        "emotion": "reveal",
    },
    {
        "idx": 6, "seed": 77106, "speaker": "shen", "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "玄褐麻布汉代公服",
        "line": "简背暗刻狼记，你是匈奴断路细作！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the warm oil-lit Western Han courier hall: "
            "magistrate Shen Gui in dark charcoal hemp Han robe framed cleanly from chest up against shadowed timber beams and bamboo scroll racks, "
            "warm bronze lamplight catching one cheekbone as he locks a calm unshakeable gaze off-screen right with stern quiet resolve"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) blinks once slowly, squares his shoulders slightly and pronounces the indictment off-screen right in a cold steady voice — "
            "restrained steel-nerved magistrate gravitas, zero shouting."
        ),
        "tone": "cold, steady, piercing iron conviction",
        "sound": "Quiet desert wind howling softly outside, clear commanding Mandarin delivery.",
        "emotion": "climax",
    },
    {
        "idx": 7, "seed": 77107, "speaker": "kang", "refs": ["kang"],
        "arcface_ref": "kang", "use_anchor": "kang", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "风沙土褐毛毡披风",
        "line": "好眼力！可惜你这座破驿，留不住我！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up inside the Western Han courier post hall: "
            "disguised spy Kang in dusty dark-ochre wool cloak framed strictly from chest up against the golden sunlit sandy doorway in soft bokeh, "
            "his merchant facade vanished into cold narrowed eyes and a grim dangerous half-smile staring off-screen left"
        ),
        "ref_desc": f"<Picture 1> is disguised Xiongnu spy Kang ({LOOK_KANG}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Kang (<Picture 1>) drops all pretense as his eyes narrow into cold ruthless amusement, gives a slow chilling nod and delivers his low threat off-screen left while his shoulder shifts subtly toward his waist — "
            "grounded dangerous villain restraint, natural blinks, zero cartoonish shouting."
        ),
        "tone": "icy, low, dangerously amused ruthless confidence",
        "sound": "Subtle heavy wool cloak rustle and faint leather creak in tense silence.",
        "emotion": "twist",
    },
    {
        "idx": 8, "seed": 77108, "speaker": "zhao", "refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 109, "duration": 4.5,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "汉代短褐按刀守门",
        "line": "擅闯大汉悬泉置，今日你一步也别想走！",
        "first_frame_prompt": (
            "Steady 50mm low-angle waist-up cinema medium shot inside the Western Han courier post hall: "
            "resolute young frontier soldier Zhao Hu in earthy brown coarse hemp tunic and black cloth cap stepping firmly forward beside the wooden post, "
            "his weathered right hand gripping the hemp-wrapped hilt of his authentic iron ring-pommel Han short sword (still sheathed at his waist), "
            "staring fearlessly off-screen right in warm sunset rim light"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}); <Picture 2> is the Western Han iron ring-pommel short sword.",
        "action": (
            "Steady 50mm low-angle medium shot holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) steps half a pace forward planting his stance squarely, tightens his hand solidly on the hemp-wrapped hilt of his iron ring-pommel short sword (<Picture 2>) at his waist and speaks off-screen right with fearless frontier defiance."
        ),
        "tone": "resolute, ringing, fearless frontier-garrison defiance",
        "sound": "Firm leather boot stomp on packed clay floor and subtle dull metallic click of sword guard against scabbard.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 77109, "speaker": "", "refs": [], "keyframe_refs": ["shen", "kang", "zhao"], "prop_refs": ["prop_han_passport", "prop_han_dagger"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 97, "duration": 4.0,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "xuanquan_post_dusk", "location": "敦煌悬泉置夯土孤驿正堂", "outfit": "孤驿残阳拔剑张弩对峙",
        "line": "",
        "outro": "第一集完 · 大漠孤驿，一简定生死",
        "first_frame_prompt": (
            "28mm wide low-angle prestige historical cinema closing shot inside the exact same ochre rammed-earth Western Han courier post hall matching Shot 1's layout at dramatic golden desert sunset: "
            "behind the rough wooden official desk on the left stands tall composed magistrate Shen Gui with one steady hand resting atop the exposed wooden passport slip beside the flickering bronze oil lamp; "
            "near the center-left wooden pillar stands young soldier Zhao Hu with his hand firmly on his ring-pommel Han sword hilt blocking the path; "
            "facing them on the right silhouette against the glowing windblown amber Gobi courtyard stands cloaked spy Kang frozen in tense standoff as desert sand swirls past the open doorway"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CLOSING SHOT slowly and steadily pulling back across the sunlit dusty Western Han courier post hall with ZERO jump cuts and ZERO angle flips: "
            "Shen Gui stands motionless and commanding behind the desk on the left with his hand pinning the wooden passport slip, Zhao Hu holds his ground hand on sword hilt blocking the doorway side, "
            "and cloaked spy Kang faces them rigidly on the right as golden desert wind blows swirling sand across the sunlit courtyard threshold."
        ),
        "sound": "Rising dry Gobi desert wind howling past rammed-earth eaves, faint distant horse snort and tense deep wooden hall stillness.",
        "emotion": "heal",
    },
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
COLOR_ANCHOR_SHOT = 4
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
