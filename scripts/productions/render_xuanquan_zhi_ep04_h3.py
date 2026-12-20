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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter, "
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
    _p = _d / "voice_anchors" / f"{_k}.wav"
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness and zero glossy studio lighting)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise, zero regional accent",
    "zhou": "cold, haughty, razor-edged 45-year-old mainland Chinese senior military bureaucrat voice speaking crisp standard Mainland Mandarin with icy arrogance shifting to venomous panic, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77401, "speaker": "", "cast": ["沈归"], "refs": [],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "silk_road_ambush_day", "location": "悬泉西亭大漠古驿道", "outfit": "单手勘验断鞍与朱砂残泥",
        "line": "",
        "overlay": "第四集 · 血简追踪 · 悬泉西亭十里驿道",
        "must_show_events": [
            "a single weathered male hand on dry Gobi gravel gently lifting a cleanly sliced leather horse saddle strap beside a cracked terracotta seal shard flecked with vivid crimson cinnabar resin and dried blood in harsh desert noon light, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro forensic insert shot on pale sunlit Gobi desert gravel beside a dusty wooden milepost base: "
            "ONLY ONE weathered male hand gently lifting the razor-clean sliced edge of a worn dark-leather Han horse saddle strap resting right next to a shattered dark-terracotta seal clay shard flecked with vivid crimson cinnabar resin and dark dried blood — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "",
        "action": (
            "Locked-off 100mm static macro forensic opening shot with ZERO camera cuts and ONLY ONE steady hand: "
            "under stark sunlit Gobi desert air as fine sand drifts over pale gravel, the weathered male hand tilts the cleanly sliced thick leather saddle strap slightly toward the sun beside the crimson-flecked broken clay seal shard, highlighting the straight razor-like blade cut."
        ),
        "sound": "Dry desert midday wind sweeping over loose gravel, stiff creak of aged leather lifted in taut silence.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77402, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "silk_road_ambush_day", "location": "悬泉西亭大漠古驿道", "outfit": "汉代短褐勘验现场",
        "line": "啬夫，鞍带从背后一刀割断，是汉军环首刀！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot on the sunlit Gobi desert courier road beside the weathered earthen milepost: "
            "young frontier soldier Zhao Hu in earthy brown coarse hemp Han tunic and black cloth cap crouching slightly holding the blade edge of his forged iron ring-pommel Han short sword beside the sliced leather strap, "
            "looking grimly off-screen left toward Shen Gui in crisp dry midday sunlight"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}); <Picture 2> is the Western Han forged iron ring-pommel short sword.",
        "action": (
            "Steady 50mm sunlit medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Zhao Hu (<Picture 1>) compares the clean blade-cut leather angle against his own regulation ring-pommel Han sword (<Picture 2>), "
            "blinks sharply against desert glare and reports his chilling discovery off-screen left."
        ),
        "tone": "grim, urgent, stunned frontier-soldier conviction",
        "sound": "Dry desert midday breeze, faint leather rustle.",
        "emotion": "reveal",
    },
    {
        "idx": 3, "seed": 77403, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "silk_road_ambush_day", "location": "悬泉西亭大漠古驿道", "outfit": "靛灰粗麻汉代医女服",
        "line": "封泥混着玉门官署朱砂胶，只有主簿房能领！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up on the windswept sunlit Gobi desert courier road: "
            "frontier apothecary Su He in muted indigo-grey coarse linen Han tunic framed strictly from chest up against blurred golden desert hills and pale blue sky, "
            "her calm sharp eyes focused intently off-screen right as natural desert wind lifts loose strands beside her plain cloth head tie"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Locked 85mm sunlit chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) examines a speck of crimson resin on her fingertip then lifts her clear analytical gaze straight off-screen right toward Shen Gui, "
            "blinking naturally as she names the exact official office that holds that rare cinnabar-clay mix."
        ),
        "tone": "clear, sharp, decisive clinical authority",
        "sound": "Dry Gobi daytime breeze, crisp Mandarin delivery.",
        "emotion": "twist",
    },
    {
        "idx": 4, "seed": 77404, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_blackbird_slip"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "silk_road_ambush_day", "location": "悬泉西亭大漠古驿道", "outfit": "玄褐麻布汉代公服",
        "line": "难怪康商掐准时辰——直接进玉门关，找周主簿！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up on the sunlit Gobi courier road: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe and brown cloth head wrap framed strictly from chest up holding the dark black-lacquered Blackbird slip near his chest, "
            "dry midday sunlight chiseling cold unwavering resolve across his weathered face as he gazes firmly off-screen right toward Yumen Pass"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the black-lacquered Blackbird secret slip.",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) tightens his calm grip around the black-lacquered Blackbird secret slip (<Picture 2>), narrows his eyes slightly against desert sun and pronounces the target name with ice-cold certainty."
        ),
        "tone": "cold, calm, resolute hunter clarity",
        "sound": "Desert wind sweeping across gravel, distant horse hooves breaking into a brisk trot.",
        "emotion": "climax",
    },
    {
        "idx": 5, "seed": 77405, "speaker": "", "cast": ["周严"], "refs": [], "keyframe_refs": ["zhou"], "prop_refs": ["prop_cinnabar_slip"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "at_prop",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "午日堂内铜炉毁证",
        "line": "",
        "overlay": "玉门关都尉府 · 主簿堂",
        "must_show_events": [
            "alone inside the sunbeam-slashed dusty ochre Yumen Pass Garrison Records Hall, austere chief clerk Zhou Yan stands beside a heavy timber archive desk calmly feeding a narrow bamboo dispatch slip into a glowing patinated bronze charcoal brazier curling thin grey smoke into the midday shafts of light"
        ],
        "first_frame_prompt": (
            "Atmospheric 28mm wide low-angle prestige historical cinema shot inside the monumental dusty ochre Yumen Pass Garrison Records Hall lit by stark slanting midday sunbeams: "
            "ONLY ONE person in frame — austere 45-year-old Chief Clerk Zhou Yan in deep slate-black Han official robe and tall black official cap standing behind the heavy archive desk piled with bamboo scroll racks, "
            "calmly holding a narrow wooden dispatch slip over a patinated bronze charcoal brazier as thin grey smoke rises lazily through bright dusty sunbeams — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE REVEAL SHOT pushing smoothly closer with ZERO jump cuts and ONLY ONE character in frame: "
            "inside the towering silent Yumen Pass Records Hall slashed by golden noon sunbeams, austere Chief Clerk Zhou Yan quietly drops a narrow bamboo dispatch slip onto the glowing charcoal inside his bronze brazier, watching thin grey smoke curl upward — then pauses sharply as heavy doors swing open off-screen."
        ),
        "sound": "Soft dry crackle of bamboo wood charring on hot charcoal, sudden heavy creak of wooden hall doors swinging open.",
        "emotion": "tension",
    },
    {
        "idx": 6, "seed": 77406, "speaker": "zhou", "cast": ["周严"], "refs": ["zhou"],
        "arcface_ref": "zhou", "min_id": 0.65, "extract_anchor": "zhou", "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "墨黑汉代主簿官服",
        "line": "百石小啬夫，凭半块破简，也敢闯玉门都尉府？",
        "first_frame_prompt": (
            "Steady 50mm slight high-angle waist-up cinema medium shot inside the dusty sunbeam-lit Yumen Pass Records Hall: "
            "austere Chief Clerk Zhou Yan in formal deep slate-black Han official robe and black tall cap standing haughtily behind his timber archive desk beside tall bamboo scroll shelves, "
            "looking coldly off-screen left with aristocratic bureaucratic disdain and veiled alertness"
        ),
        "ref_desc": f"<Picture 1> is Yumen Pass Chief Clerk Zhou Yan ({LOOK_ZHOU}).",
        "action": (
            "Steady 50mm medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Zhou Yan (<Picture 1>) smoothly tucks his hands into his wide dark sleeves to hide his haste, lifts his chin slightly with icy bureaucratic contempt and rebukes the intruder off-screen left — "
            "restrained senior official arrogance, natural blinks, zero melodrama."
        ),
        "tone": "icy, haughty, cutting aristocratic bureaucratic disdain",
        "sound": "Quiet echoing hall room tone, faint charcoal hiss off-screen.",
        "emotion": "tension",
    },
    {
        "idx": 7, "seed": 77407, "speaker": "", "cast": [], "refs": [], "prop_refs": ["prop_cinnabar_slip"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂铜炉", "outfit": "铜炉边缘残简现朱砂字迹",
        "line": "",
        "overlay": "铜炉残简尚未烧尽：朱砂封胶与「悬泉置·酉时」字迹清晰可辨",
        "must_show_events": [
            "resting caught half-unburned on the patinated rim of the bronze charcoal brazier with wisps of grey smoke rising from its blackened bottom tip, a narrow Han wooden dispatch slip clearly reveals fresh crimson cinnabar clay smudge and sharp black-ink Han script on its top half, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot inside the sunbeam-lit Yumen Pass Records Hall: "
            "caught unburned against the patinated rim of the bronze charcoal brazier with thin wisps of grey smoke curling up from glowing embers below, "
            "a narrow wooden Han dispatch slip clearly displays a bright crimson cinnabar resin seal smudge and crisp black-ink Han clerical brushwork along its intact upper half — STRICTLY ZERO human hands or faces"
        ),
        "ref_desc": "<Picture 1> is the exact half-charred wooden dispatch slip with crimson cinnabar smudge resting on the bronze brazier rim.",
        "action": (
            "Locked-off 100mm static macro smoking-gun insert shot with ZERO camera cuts: "
            "wisps of pale grey smoke curl steadily upward past the half-charred wooden Han dispatch slip (<Picture 1>) perched on the bronze brazier rim, "
            "keeping the unmistakable crimson cinnabar clay smudge and sharp black-ink characters in razor focus under slanting midday dust beams."
        ),
        "sound": "Tiny dry crackle of glowing charcoal embers in dead hall silence.",
        "emotion": "reveal",
    },
    {
        "idx": 8, "seed": 77408, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "玄褐麻布汉代公服",
        "line": "大白天铜炉急烧朱砂封简——酉时驿程，是你漏的吧！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the sunbeam-lit Yumen Pass Records Hall: "
            "magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up against blurred towering bamboo archive shelves, "
            "a sharp slanting midday sunbeam catching his tranquil unblinking eyes angled off-screen right with devastating calm certainty"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) glances briefly down toward the smoking bronze brazier then locks his razor-sharp tranquil eyes squarely off-screen right onto Zhou Yan, "
            "delivering his surgical checkmate indictment without raising his voice."
        ),
        "tone": "calm, razor-sharp, quiet devastating precision",
        "sound": "Sudden suffocating hall silence, soft charcoal ember snap.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 77409, "speaker": "zhou", "cast": ["周严"], "refs": ["zhou"],
        "arcface_ref": "zhou", "use_anchor": "zhou", "min_id": 0.65, "length": 85, "duration": 3.5,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "主簿暴怒拍案反咬",
        "line": "来人！此人勾结匈奴，就地拿下！",
        "outro": "第四集完 · 铜炉露马脚，反咬夺命局",
        "foley_cues": [{"type": "banner_snap", "at": 0.15, "gain": 0.85}],
        "first_frame_prompt": (
            "Dramatic 50mm low-angle waist-up cinema medium shot inside the sunbeam-lit Yumen Pass Records Hall: "
            "Chief Clerk Zhou Yan in deep slate-black Han official robe slamming his open right palm sharply down onto his heavy timber desk scattering wooden slips, "
            "his composed aristocratic mask shattered into cold murderous fury staring off-screen left as dust bursts into the sunbeam"
        ),
        "ref_desc": f"<Picture 1> is Yumen Pass Chief Clerk Zhou Yan ({LOOK_ZHOU}).",
        "action": (
            "Dramatic 50mm low-angle medium shot pushing slightly closer with ZERO jump cuts: "
            "Zhou Yan (<Picture 1>) jolts in trapped fury, slams his palm forcefully onto the wooden official desk shaking loose dust into the sunbeam and barks a venomous command off-screen left to summon armed guards — "
            "grounded ruthless villain escalation."
        ),
        "tone": "venomous, snapped, ruthless trapped-authority fury",
        "sound": "Sharp loud palm slap slamming timber desk, immediate clatter of heavy iron halberds and armored boots rushing outside the doorway.",
        "emotion": "climax",
    },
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
COLOR_ANCHOR_SHOT = 8
MOTION_STRIP_SPEAKER = "zhou"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
