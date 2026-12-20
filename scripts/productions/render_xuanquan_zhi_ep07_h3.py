#!/usr/bin/env python3
"""《悬泉置》第 7 集《马蹄红泥，驿路溯源》(xuanquan_zhi_ep07) —— 第二单元《贡马绝粮案》追源篇。

跨集连戏严格承接第 6 集《汗血骤毙，盐霜藏毒》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_feng，并新登场疏勒河官仓粮官「钱仓曹」(char_qian，肤色光影对齐沈归)；
2. 次日清晨沈归率赵虎、冯彪直抵二十里外疏勒河赤土官粮仓，凭马蹄赤泥与草料捆绳暗结查出官仓私换陈草与暗掺西域毒花（疯马草）的破绽！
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
EPISODE_SLUG = "ep07"
EPISODE_NUM = 7
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep07"
FILM_TITLE = "马蹄红泥，驿路溯源"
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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "shule_granary_day": {
        "name": "疏勒河赤土官粮仓晨间大院",
        "path": ASSETS_DIR / "scene_shule_granary_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Hexi Frontier Official Fodder Granary beside the Shule River red-clay bank in crisp morning desert sunlight, "
            "distinctive brick-red damp oasis clay along the ground and wagon ruts contrasting against ochre rammed-earth storehouse walls, "
            "towering timber-roofed open granary sheds stacked high with rope-bound golden alfalfa fodder bales and wooden grain measuring dou buckets"
        ),
        "lighting": "bright crisp golden-white morning Gobi desert sunlight with realistic dusty yard shadows",
        "weather": "clear cool dry desert morning",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_fodder_bale": {
        "name": "官印夹层毒草苜蓿捆",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_fodder_bale.jpg",
        "description": (
            "authentic Western Han tightly corded golden alfalfa fodder bale sliced cleanly open along its middle seam, "
            "revealing hidden dark-purple dried Western Regions locoweed flowers and glistening white bitter-salt crystals packed secretly inside the center layer"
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
LOOK_FENG = (
    "38-year-old burly fierce Western Han Dynasty Imperial Tribute Horse Escort Captain Feng Biao, "
    "broad rugged sun-darkened mainland Han Chinese face with thick brows, rough stubble jaw and wary eyes, dry weathered matte skin with zero beauty filter, "
    "wearing dusty dark-lacquered leather Han lamellar shoulder armor plates over coarse crimson-brown military tunic and thick leather war belt"
)
LOOK_QIAN = (
    "48-year-old slick nervous Western Han Dynasty Shule River Granary Quartermaster Qian, "
    "round weathered mainland Han Chinese face with shifty narrowed eyes, sparse graying mustache and oil-free dry matte frontier skin with zero beauty filter, "
    "wearing dusty olive-brown coarse linen Han clerk robe, plain black cloth clerk cap and wooden counting tallies tucked in his belt"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "33-year-old composed Western Han frontier courier magistrate Shen Gui",
        "outfit_desc": "muted charcoal-brown coarse hemp Western Han official cross-collar robe with dark crimson trim and dark brown hemp head wrap",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River red-clay official fodder granary yard, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "feng": {
        "character_desc": "38-year-old burly fierce Western Han Tribute Horse Escort Captain Feng Biao",
        "outfit_desc": "dusty dark-lacquered leather Han military armor over coarse crimson-brown tunic",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, weathered dry matte skin",
        "harmonize_anchor": "shen",
    },
    "qian": {
        "character_desc": "48-year-old slick nervous Western Han Granary Quartermaster Qian with graying mustache",
        "outfit_desc": "dusty olive-brown coarse linen Han clerk robe and plain black cloth clerk cap",
        "scene_lighting": "crisp bright morning desert sunlight inside the Shule River official fodder granary yard, dry natural matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "feng": ASSETS_DIR / "char_feng.jpg",
    "qian": ASSETS_DIR / "char_qian.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("feng", EP06_DIR)):
    _p = _d / "voice_anchors" / f"{_k}.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "冯彪", "look": LOOK_FENG, "voice": "zh-CN-YunjianNeural"},
    {"name": "钱仓曹", "look": LOOK_QIAN, "voice": "zh-CN-YunxiNeural"},
]

STYLE_SHULE_DAY = (
    "Prestige Chinese historical investigative cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Hexi frontier morning realism), "
    "at the Shule River red-clay official fodder granary yard bathed in bright crisp morning desert sunlight "
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried forensic sharpness, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with alert grit, zero regional accent",
    "feng": "gruff, booming, tough 38-year-old mainland Chinese cavalry escort officer voice speaking crisp standard Mainland Mandarin with suppressed anger, zero regional accent",
    "qian": "slick, evasive, slightly shrill 48-year-old mainland Chinese petty granary clerk voice speaking crisp standard Mainland Mandarin masking nervous guilt, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77701, "speaker": "", "cast": ["沈归"], "refs": [], "keyframe_refs": ["shen"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "at_prop",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓晨间大院", "outfit": "沈归步入赤土官仓勘验草垛",
        "line": "",
        "overlay": "第七集 · 疏勒河赤土官粮仓 · 辰时",
        "must_show_events": [
            "walking steadily across distinctive brick-red clay wagon ruts inside the sunlit Shule River Han official granary yard, lone magistrate Shen Gui halts beside towering stacked golden alfalfa fodder bales gazing keenly at the freshly retied hemp cords"
        ],
        "first_frame_prompt": (
            "Crisp 28mm wide low-angle prestige historical cinema morning opening shot inside the sunlit Shule River Western Han official fodder granary yard: "
            "ONLY ONE figure in frame — calm magistrate Shen Gui in dark charcoal hemp Han robe striding across vivid brick-red damp clay wagon ruts straight toward towering timber sheds stacked with corded golden alfalfa bales in bright morning sun — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE MORNING OPENING SHOT pushing smoothly forward with ZERO jump cuts and ONLY ONE figure in frame: "
            "magistrate Shen Gui walks briskly across brick-red clay wagon tracks inside the Shule River official granary yard and halts beside a towering stack of newly corded golden alfalfa bales, eyes locking onto the hemp binding."
        ),
        "sound": "Crisp boot steps crunching over dry red-clay gravel, morning desert wind rustling stacked dry hay.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77702, "speaker": "qian", "cast": ["钱仓曹"], "refs": ["qian"],
        "arcface_ref": "qian", "min_id": 0.65, "extract_anchor": "qian", "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "橄榄褐粗麻仓曹吏服",
        "line": "沈啬夫，官仓头等苜蓿都有封签，绝无差错！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the sunlit Shule River granary yard: "
            "slick nervous 48-year-old granary quartermaster Qian in dusty olive-brown linen Han clerk robe standing defensively in front of towering stacked alfalfa bales, "
            "forcing an overly eager polite smile toward off-screen left while his eyes dart warily in crisp morning sunlight"
        ),
        "ref_desc": f"<Picture 1> is granary quartermaster Qian ({LOOK_QIAN}).",
        "action": (
            "Steady 50mm sunlit medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Quartermaster Qian (<Picture 1>) gestures briskly toward the stamped hay stacks with forced hospitality, blinking fast as he insists off-screen left that every bale is spotless."
        ),
        "tone": "slick, defensive, overly smooth petty-bureaucrat evasion",
        "sound": "Morning desert breeze rustling dry alfalfa stacks.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 77703, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "玄褐麻布汉代公服",
        "line": "官仓草捆都是死扣，为何贡马这一垛，全系活结？",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the bright sunlit Shule River granary yard: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe framed strictly from chest up against blurred golden hay bales and ochre clay wall, "
            "calm penetrating gaze angled squarely off-screen right catching Quartermaster Qian completely off-guard"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) glances briefly down at the hemp bale knots then fixes his calm razor-sharp eyes off-screen right onto Qian, delivering his surgical factual question in an unhurried tone."
        ),
        "tone": "calm, surgical, quietly deadly observational sharpness",
        "sound": "Sudden tense quiet in morning granary yard.",
        "emotion": "twist",
    },
    {
        "idx": 4, "seed": 77704, "speaker": "feng", "cast": ["冯彪"], "refs": ["feng"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "feng", "use_anchor": "feng", "min_id": 0.65, "length": 85, "duration": 3.5,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "汉代皮甲拔刀劈草捆",
        "line": "少废话！老子一刀割开看个明白！",
        "first_frame_prompt": (
            "Steady 50mm low-angle waist-up cinema medium shot inside the sunlit Shule River granary yard: "
            "burly escort captain Feng Biao in dark leather Han armor stepping decisively forward gripping his drawn forged iron ring-pommel Han short sword squarely at waist level, "
            "glaring fiercely off-screen right toward the stacked fodder bales"
        ),
        "ref_desc": f"<Picture 1> is escort captain Feng Biao ({LOOK_FENG}); <Picture 2> is the forged iron ring-pommel Han sword.",
        "action": (
            "Steady 50mm low-angle medium shot holding exact framing throughout with ZERO jump cuts: "
            "Feng Biao (<Picture 1>) steps forward with grim military decisiveness, lifts his drawn iron ring-pommel Han sword (<Picture 2>) firmly and barks his order to slice the suspect bale open immediately."
        ),
        "tone": "gruff, decisive, explosive cavalry-officer impatience",
        "sound": "Sharp metallic draw of iron blade, firm heavy boot stride on red clay.",
        "emotion": "climax",
    },
    {
        "idx": 5, "seed": 77705, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_fodder_bale"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 61, "duration": 2.5,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "shule_granary_day", "location": "疏勒河官粮仓草垛", "outfit": "割开草捆惊现夹层紫花毒草",
        "line": "",
        "overlay": "苜蓿草捆芯部暗塞西域疯马紫花与苦硝白霜",
        "must_show_events": [
            "a single weathered hand gently parting the freshly sliced center seam of the golden alfalfa fodder bale in crisp morning sunlight, clearly exposing a hidden core stuffed with dried dark-purple locoweed flowers and white salt crystals, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro forensic insert shot in bright morning desert sunlight: "
            "ONLY ONE weathered male hand parting the freshly cut center seam of a golden corded alfalfa fodder bale, cleanly exposing an unmistakable hidden inner core packed with dried dark-purple Western Regions toxic locoweed blossoms and glistening white bitter-salt crystals — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact sliced golden alfalfa fodder bale hiding dark-purple toxic locoweed inside its core.",
        "action": (
            "Locked-off 100mm static macro forensic reveal shot with ZERO camera cuts and ONLY ONE steady hand: "
            "the weathered hand smoothly pulls open the cut center seam of the alfalfa fodder bale (<Picture 1>) in bright morning sun, showering white bitter-salt flakes off hidden dried purple toxic locoweed blossoms buried inside."
        ),
        "sound": "Crisp dry crackle of golden alfalfa splitting apart, fine salt crystals showering down in dead silence.",
        "emotion": "reveal",
    },
    {
        "idx": 6, "seed": 77706, "speaker": "qian", "cast": ["钱仓曹"], "refs": ["qian"],
        "arcface_ref": "qian", "use_anchor": "qian", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "橄榄褐粗麻仓曹吏服",
        "line": "冤枉啊！这批草昨夜原封进库，我根本没拆过！",
        "first_frame_prompt": (
            "Locked 85mm high-angle chest-up cinema close-up inside the sunlit Shule River granary yard: "
            "granary quartermaster Qian in dusty olive-brown linen Han clerk robe framed strictly from chest up, face drained pale with panicked sweat sheen staring desperately off-screen left"
        ),
        "ref_desc": f"<Picture 1> is granary quartermaster Qian ({LOOK_QIAN}).",
        "action": (
            "Locked 85mm high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Quartermaster Qian (<Picture 1>) jolts backward in visible pale panic, blinking wildly as he frantically swears off-screen left that the bales arrived sealed last night."
        ),
        "tone": "panicked, high-pitched, terrified scapegoat desperation",
        "sound": "Nervous stammering breath, rustling linen robe.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77707, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 93, "duration": 3.9,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "汉代粗布短褐",
        "line": "啬夫，仓后有新火油痕，有人想烧仓灭口！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the sunlit Shule River granary yard: "
            "alert young frontier soldier Zhao Hu hurrying up from the rear timber shed against blurred ochre walls, eyes widened in urgent alarm looking off-screen left toward Shen Gui"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Zhao Hu (<Picture 1>) catches his breath sharply, points thumb briefly backward toward the rear storehouse wall and warns Shen Gui urgently off-screen left."
        ),
        "tone": "urgent, breathless, immediate danger alert",
        "sound": "Rapid crunch of boots halting on red clay, sudden crackling sound of fire catching far off-screen.",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 77708, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 85, "duration": 3.5,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "shule_granary_day", "location": "疏勒河赤土官粮仓大院", "outfit": "玄褐麻布汉代公服",
        "line": "钱仓曹是替罪羊——快抢出粮册！",
        "outro": "第七集完 · 夹层藏疯马草，火起官粮仓",
        "foley_cues": [{"type": "banner_snap", "at": 0.15, "gain": 0.85}],
        "first_frame_prompt": (
            "Dramatic 28mm wide low-angle prestige cinema morning cliffhanger shot inside the Shule River red-clay official granary yard: "
            "ONLY ONE foreground figure — magistrate Shen Gui spinning sharply toward the rear timber granary shed where first plumes of thick dark smoke and orange flames burst suddenly upward behind the dry alfalfa stacks against bright blue desert sky — STRICTLY NO crowded faces"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CLIFFHANGER SHOT pushing sharply forward with ZERO jump cuts: "
            "as sudden dark smoke and bright orange arson flames erupt from the rear timber granary shed behind the towering hay stacks, magistrate Shen Gui (<Picture 1>) snaps around in sharp realization shouting to save the granary accounting ledgers immediately."
        ),
        "tone": "urgent, piercing, sudden high-stakes command",
        "sound": "Sudden roaring whoosh of oil-fed flames catching dry alfalfa stacks, shouting chaos and driving war drums.",
        "emotion": "climax",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_SHULE_DAY,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical frontier mystery film score, "
    "crisp dry morning pipa ostinato and tense woodblock rhythm building investigative discovery, "
    "erupting into urgent frantic percussion and soaring dramatic strings at the granary arson cliffhanger; "
    "purely instrumental, no vocals, generous midrange space for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 3
MOTION_STRIP_SPEAKER = "qian"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
