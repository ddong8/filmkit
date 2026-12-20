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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter or modern makeup, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin with bitter frustrated command, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise and quiet steadiness, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77301, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_blackbird_slip"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 45, "duration": 1.88,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_courtyard_dawn", "location": "悬泉置五更破晓后院", "outfit": "单手拭尘显玄鸟暗记",
        "line": "",
        "overlay": "第三集 · 五更破晓 · 孤灯算局",
        "must_show_events": [
            "as distant pounding on the front gate shakes fine dust through the air, a single weathered male thumb swiftly wipes pale hay dust off the black-lacquered Han secret wooden slip in warm flickering pre-dawn lantern light, uncovering the sharp crimson-and-gold archaic Blackbird seal mark, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot in tense pre-dawn blue-amber courtyard light beside a warm glowing bronze oil lantern: "
            "ONLY ONE weathered male hand holds the dark black-lacquered Western Han secret wooden slip dusted with pale hay specks and shaking windblown dust, "
            "his steady thumb resting right beside the gleaming archaic crimson-and-gold Blackbird emblem (Xuan Niao) carved near the top — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact Western Han black-lacquered secret slip engraved with the crimson-and-gold Blackbird emblem.",
        "action": (
            "Locked-off 100mm static macro opening shot with ZERO camera cuts and ONLY ONE steady hand: "
            "as muffled pounding echoes off the front gate shaking fine dust motes through the lantern beam, the weathered male thumb swiftly wipes hay dust clean off the dark black-lacquered Han wooden slip (<Picture 1>), "
            "making the archaic crimson-and-gold Blackbird emblem glint sharply in warm lamplight."
        ),
        "sound": "Distant urgent thudding on wooden front gates, horse whinny outside walls, crisp dry brush of thumb wiping dust off lacquered wood.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77302, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_blackbird_slip"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_dawn", "location": "悬泉置五更破晓后院", "outfit": "玄褐麻布汉代公服",
        "line": "玄鸟急简！外头的人，冲着断绝军情来的！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the windswept rammed-earth rear courtyard with pre-dawn cold blue twilight seeping over the walls mixing with warm dying bronze oil-lantern glow: "
            "magistrate Shen Gui in dark charcoal hemp Han robe and brown cloth head wrap framed strictly from chest up holding the dark black-lacquered Han slip low near his chest, "
            "cool blue pre-dawn light meeting warm amber lamp light across his weathered face as he looks sharply off-screen right with intense quiet clarity"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the black-lacquered Blackbird secret slip.",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) glances briefly down at the black-lacquered secret slip (<Picture 2>) in his palm then fixes his keen eyes off-screen right, "
            "blinking steadily as he unveils the true motive behind the siege in a calm penetrating voice."
        ),
        "tone": "sharp, calm, penetrating realization",
        "sound": "Cold pre-dawn desert wind brushing rammed-earth walls, quiet tense stillness.",
        "emotion": "reveal",
    },
    {
        "idx": 3, "seed": 77303, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_dawn", "location": "悬泉置五更破晓后院", "outfit": "靛灰粗麻汉代医女服",
        "line": "马槽保住了，可外头全是刀弓，冲不出去！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the pre-dawn rear courtyard of the Western Han courier post: "
            "frontier apothecary Su He in muted indigo-grey coarse linen Han tunic framed strictly from chest up against softly blurred timber stable beams and cool blue pre-dawn sky, "
            "warm lantern glow touching her cheekbone as she looks urgently off-screen left toward Shen Gui with tense frontier realism"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) glances toward the outer perimeter wall then snaps her urgent steady eyes off-screen left toward Shen Gui warning that enemy archers hold the watchtower and gate under fire."
        ),
        "tone": "urgent, tense, crisp frontier pragmatism",
        "sound": "Chilly dawn breeze rustling dry stable hay, ominous distant bowstring creak and hooves outside walls.",
        "emotion": "tension",
    },
    {
        "idx": 4, "seed": 77304, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 113, "duration": 4.7,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_courtyard_dawn", "location": "悬泉置五更破晓后院", "outfit": "玄褐麻布汉代公服",
        "line": "烽台被弓手封死了！拿湿麻黄在墙角点假狼烟！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the pre-dawn cold blue twilight courtyard with flickering warm bronze oil lantern: "
            "magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up, "
            "his calm eyes sharpening into bold strategic ingenuity angled off-screen right toward Zhao Hu and Su He"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) lets a sharp strategist glint cross his calm eyes, nods decisively off-screen right and lays out his clever ruse — burning damp medicinal herbs right behind the sheltered courtyard wall to mimic official straight Han beacon smoke without exposing anyone to enemy archers on the watchtower."
        ),
        "tone": "calm, sharp, decisive masterstroke ingenuity",
        "sound": "Rising dawn desert wind, hurried scrape of dried herbs and brush piled inside sheltered courtyard fire pit.",
        "emotion": "twist",
    },
    {
        "idx": 5, "seed": 77305, "speaker": "", "cast": ["赵虎"], "refs": [], "keyframe_refs": ["zhao"], "prop_refs": ["prop_han_torch"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 69, "duration": 2.9,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_left",
        "scene_id": "xuanquan_courtyard_dawn", "location": "悬泉置高墙下隐蔽火灶", "outfit": "墙下密点湿药草伪造狼烟",
        "line": "",
        "overlay": "湿药草混胡杨柴入灶，直烟冲霄假作玉门关急援狼烟",
        "foley_cues": [{"type": "banner_snap", "at": 0.12, "gain": 0.85}],
        "must_show_events": [
            "crouched safely below the sheltered high ochre rammed-earth courtyard wall out of enemy archer sight, resolute soldier Zhao Hu plunges a blazing Han hemp torch straight into a clay fire pit stacked with damp dark medicinal herbs and dry tamarisk brush as orange flames roar and a towering thick straight column of dense black smoke surges vertically high above the earthen wall into the crimson dawn sky"
        ],
        "first_frame_prompt": (
            "Epic 35mm low-angle medium-wide prestige historical cinema shot crouched safely behind the high weathered ochre rammed-earth courtyard parapet under cold blue pre-dawn twilight: "
            "ONLY ONE person in frame — resolute young frontier soldier Zhao Hu keeping low under wall cover as he plunges a blazing resin-soaked Han hemp torch firmly into a clay hearth piled with damp dark ephedra medicinal herbs and tamarisk wood, "
            "bright orange flames erupting while a massive dense straight black pillar of fake beacon smoke surges violently upward past the tall wall straight into the cold dawn sky — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 35mm BEACON-RUSE SHOT pulling slightly back with ZERO jump cuts and ONLY ONE character in frame: "
            "keeping safely shielded behind the tall ochre rammed-earth courtyard wall, soldier Zhao Hu drives his blazing Han torch squarely into the damp medicinal herb brush pile — vivid roaring orange flames catch immediately and a thick straight dark pillar of dense beacon smoke rockets vertically above the battlements into the crimson sunrise sky."
        ),
        "sound": "Whoosh and loud sizzling roar of damp medicinal herbs igniting into dense towering smoke column, snapping dawn wind.",
        "emotion": "climax",
    },
    {
        "idx": 6, "seed": 77306, "speaker": "", "cast": ["康商"], "refs": [], "keyframe_refs": ["kang"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "xuanquan_beacon_dawn", "location": "悬泉置外戈壁沙梁", "outfit": "沙梁惊望直烟冲霄",
        "line": "",
        "must_show_events": [
            "out on the windswept Gobi desert ridge below the distant ochre courier post, cloaked spy Kang freezes in stark shock staring upward as a massive straight jet-black pillar of Han beacon smoke climbs soaring straight into the glowing orange dawn sky above the distant earthen battlements"
        ],
        "first_frame_prompt": (
            "Dramatic 28mm wide low-angle prestige historical cinema shot on the windswept ochre Gobi gravel ridge outside the courier post at breaking sunrise: "
            "ONLY ONE person in frame — cloaked spy Kang standing tense in the right foreground gripping his cloak as wind whips dust past him, freezing in stark shock staring back and upward toward the distant rammed-earth courier post silhouette on the left where an unmistakable towering straight jet-black pillar of beacon smoke climbs high into the glowing orange dawn sky — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE REACTION SHOT pushing gently closer with ZERO jump cuts and ONLY ONE character in frame: "
            "standing on the windswept Gobi desert ridge in crisp golden-amber dawn light, disguised spy Kang jolts in visible shock and cranes his gaze upward as the towering straight black pillar of beacon smoke climbs steadily into the open morning sky above the distant earthen courier post."
        ),
        "sound": "Howling Gobi desert dawn wind, distant muffled war drum echo, panicked horse whinny off-screen.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77307, "speaker": "kang", "cast": ["康商"], "refs": ["kang"],
        "arcface_ref": "kang", "use_anchor": "kang", "min_id": 0.65, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_beacon_dawn", "location": "悬泉置外戈壁沙梁", "outfit": "风沙土褐毛毡披风",
        "line": "狼烟起了！五里外亭燧轻骑一盏茶就到，撤！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up on the windswept Gobi desert ridge at golden sunrise: "
            "disguised spy Kang in dusty dark-ochre wool cloak framed strictly from chest up against blurred golden desert horizon and faint drifting sand, "
            "his calculating face clenched in bitter shock and grim defeat as he glares toward the distant post before snapping his head aside to order retreat"
        ),
        "ref_desc": f"<Picture 1> is disguised Xiongnu spy Kang ({LOOK_KANG}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Kang (<Picture 1>) clenches his jaw in stark stunned defeat staring upward off-screen left at the rising black smoke column, blinks harshly against desert wind, then whips his gaze sideward barking a clipped furious order to pull back immediately."
        ),
        "tone": "bitter, clipped, furious tactical defeat forcing immediate retreat",
        "sound": "Howling desert wind, urgent clatter of retreating horse hooves pounding across Gobi gravel.",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 77308, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_blackbird_slip"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "chain_prev": False, "length": 121, "duration": 5.0,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_beacon_dawn", "location": "悬泉置夯土城垣晨曦", "outfit": "玄褐麻布汉代公服",
        "line": "玄鸟印只有都尉知晓！匈奴精准截杀——关内有内鬼！",
        "first_frame_prompt": (
            "Locked 85mm chest-up prestige cinema close-up atop the sunlit ochre rammed-earth parapet of the Western Han courier post bathed in blazing golden desert sunrise: "
            "magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up holding the dark black-lacquered Blackbird secret slip turned over in crisp morning light, "
            "his normally tranquil face freezing in stark chilling realization as golden sunlight reveals the hidden commander seal on its back"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the exact black-lacquered Blackbird secret slip.",
        "action": (
            "Locked 85mm sunlit close-up holding exact framing throughout with ZERO zoom jumps: "
            "Shen Gui (<Picture 1>) turns the exact black-lacquered Blackbird secret slip (<Picture 2>) into the crisp golden morning light, freezes in stark chilling shock as he reads the official seal on its reverse, "
            "and raises his razor-sharp pale gaze off-screen right delivering the devastating conspiracy twist in a hushed breathless undertone."
        ),
        "tone": "chilling, hushed, stunned realization revealing betrayal from within",
        "sound": "Sudden breathless stillness over distant fading hooves, low ominous bronze chime resonance.",
        "emotion": "twist",
    },
    {
        "idx": 9, "seed": 77309, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.62, "length": 73, "duration": 3.0,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "xuanquan_beacon_dawn", "location": "悬泉置夯土城垣与丝路朝阳", "outfit": "孤驿朝阳内鬼现形终章",
        "line": "天亮了——去玉门关，把这只鬼揪出来！",
        "outro": "第一单元中篇完 · 孤驿破围，直指玉门内鬼",
        "foley_cues": [{"type": "battle_horn", "at": 0.25, "gain": 0.55}],
        "must_show_events": [
            "bathed in blazing golden Gobi sunrise atop the ochre rammed-earth parapet of Xuanquan Post, lone magistrate Shen Gui rests his hand firmly on his forged iron ring-pommel Han sword hilt gripping the black-lacquered slip while retreating cavalry dust fades along the vast Silk Road horizon and dark beacon smoke curls skyward"
        ],
        "first_frame_prompt": (
            "Breathtaking 28mm wide low-angle prestige historical cinema finale shot atop the weathered ochre rammed-earth battlement of Dunhuang Xuanquan Courier Post under blazing golden-amber Gobi sunrise: "
            "ONLY ONE figure in frame — lone magistrate Shen Gui in wind-swept charcoal hemp Han robe standing steadfast on the left parapet resting one weathered hand firmly on his iron ring-pommel Han sword hilt, "
            "gazing fiercely west toward Yumen Pass as distant trails of retreating rider dust dissolve into morning mist and a proud straight column of dark beacon smoke curls steadily into the glowing golden sky behind the watchtower — STRICTLY NO other people in frame"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the forged iron ring-pommel Han sword.",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm EPIC SUNRISE FINALE SHOT pulling slowly backward with ZERO jump cuts and ONLY ONE heroic figure in frame: "
            "bathed in glorious golden Gobi sunrise atop the ochre earthen parapet, magistrate Shen Gui (<Picture 1>) clamps his hand firmly onto his ring-pommel Han sword hilt (<Picture 2>) and declares his vow gazing west toward Yumen Pass as retreating dust plumes fade across the vast Silk Road horizon."
        ),
        "tone": "cold, steely, unstoppable resolve launching the hunt for the traitor",
        "sound": "Soaring noble Chinese xiao flute and sweeping cinematic strings swelling with vast warm Gobi desert morning wind.",
        "emotion": "climax",
    },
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
COLOR_ANCHOR_SHOT = 8
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
