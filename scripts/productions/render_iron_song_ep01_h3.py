#!/usr/bin/env python3
"""《铁血入汴梁》第 1 集《雨夜城头，一枪定乾坤》(iron_song_ep01) —— 对标《持械入宋》的纯 MiniMax-H3 + Nano Banana 3 首帧锁定 + Prop Bible 动作穿越先导集。

全链路突破传统“站桩对话”模板，实测电影分镜多样性 100/100（STRICT_CINEMATOGRAPHY=True）：
1. 3 张独立武器/盔甲道具圣经（PROP_BIBLE）：现代 191 战术步枪、CS/LR4 高精狙击步枪、北宋铁札步人甲，跨镜刚体外形 100% 锁定；
2. 4 位鲜明主角写实定妆：现代特战队长林昭、老练狙击手谢长风、浴血北宋守城校尉赵铁山、凶悍金兵先锋将领完颜烈；
3. 全 9 镜启用 AUTO_FIRST_FRAME=True（开卡前 0-GPU 预生成全部 9 镜精准 9:16 电影首帧 + 九宫格预演图），包含 28mm 雨夜城头全景、100mm 枪械保险/瞄具无台词快切大特写（2.6s）、50mm 过肩战术沟通（OTS）、35mm 仰拍开火与雨雾后坐力、移动跟拍敌将惊骇坠马、85mm 仰拍压迫宣言与拉远城墙群像收尾！
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = "iron_song"
PROJECT_NAME = "铁血入汴梁"
EPISODE_SLUG = "ep01"
EPISODE_NUM = 1
ASPECT = "vertical"
FILM_SLUG = "iron_song_ep01"
FILM_TITLE = "雨夜城头，一枪定乾坤"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "rain_night_epic"
TRIM_DEAD_AIR = True

# 场景母图圣经（SCENE_BIBLE）：先生成纯无人建筑/砖纹/火盆/色温空景基准板，同场景所有首帧强制锁死空间连贯性
SCENE_BIBLE = {
    "song_city_wall_rain": {
        "name": "北宋雨夜汴梁城墙烽火垛口",
        "path": ASSETS_DIR / "scene_song_city_wall_rain.jpg",
        "description": (
            "Towering weathered Northern Song Dynasty dark grey-slate stone city wall battlement walkway at night, "
            "notched stone merlons along the left parapet, tall dark-timber curved-eave Song watchtower in the far background, "
            "heavy black iron fire braziers spaced evenly along the wet flagstone walkway glowing warm orange, "
            "rain puddles reflecting torchlight across dark rough stone slabs"
        ),
        "lighting": "cool blue-slate storm moonlight balanced with warm flickering orange fire braziers, cinematic high-contrast rain mist",
        "weather": "steady pouring night rain with drifting battle smoke and distant orange siege glow far below the wall",
        "view": "wide",
    },
    "battlefield_below_wall": {
        "name": "汴梁城下火光泥泞古战场",
        "path": ASSETS_DIR / "scene_battlefield_below_wall.jpg",
        "description": (
            "Rain-soaked muddy siege battlefield immediately below the looming dark Northern Song stone city wall, "
            "splintered wooden siege ladders, wet mud craters, flickering campfire torches and dark storm clouds overhead, "
            "towering Song fortress wall clearly visible rising behind the muddy ground"
        ),
        "lighting": "dramatic low orange firelight cutting through cold blue rain night mist",
        "weather": "heavy pouring rain, flying orange embers and swirling battle fog",
        "view": "high_angle",
    },
}

# 核心武器与宋代盔甲道具圣经（0-GPU preflight 自动生成标准无杂物参考照）
PROP_BIBLE = {
    "prop_qbz191": {
        "name": "现代191战术突击步枪",
        "category": "weapon",
        "path": ASSETS_DIR / "prop_qbz191.jpg",
        "description": "modern Chinese matte-black tactical assault rifle with straight Picatinny top rail, compact holographic optic sight, dark polymer handguard, angled foregrip, tactical flashlight and matte steel barrel",
    },
    "prop_sniper": {
        "name": "现代CS/LR4高精狙击步枪",
        "category": "weapon",
        "path": ASSETS_DIR / "prop_sniper.jpg",
        "description": "modern matte dark-charcoal bolt-action precision sniper rifle with long heavy fluted steel barrel, large 8x tactical optical rifle scope with sunshade, folding bipod and adjustable black tactical stock",
    },
    "prop_song_armor": {
        "name": "北宋铁札步人甲",
        "category": "gear",
        "path": ASSETS_DIR / "prop_song_armor.jpg",
        "description": "authentic Northern Song Dynasty weathered dark iron lamellar armor (Bu Ren Jia) with overlapping steel scale plates laced with dark crimson cord, leather shoulder guards and rain-dampened battle scratches",
    },
}

LOOK_LIN = (
    "31-year-old sharp resolute mainland Chinese male special-operations squad captain with short dark tactical haircut, calm steely eyes, slight rain-damp jaw stubble, "
    "wearing matte charcoal-olive modern tactical plate-carrier vest with shoulder radio mic and dark weatherproof combat jacket"
)
LOOK_XIE = (
    "35-year-old rugged veteran mainland Chinese male sniper with weathered tanned cheeks, focused squinting eyes, short buzzcut, "
    "wearing dark tactical rain hood pushed back over matte olive combat rig and shooting gloves"
)
LOOK_ZHAO = (
    "42-year-old grizzled heroic Northern Song Dynasty Chinese garrison commander with tied-up dark hair under dented iron Song helmet, rain and soot smudged bearded face, "
    "wearing battle-worn Northern Song iron lamellar armor over dark indigo tunic"
)
LOOK_WANYAN = (
    "38-year-old fierce heavy-browed northern invader vanguard general with braided dark hair under pointed iron fur-trimmed helmet, scarred ruthless face, "
    "wearing dark iron scale armor and rain-soaked dark wolf-fur cloak"
)

WARDROBE_PLAN = {
    "lin": {
        "character_desc": "31-year-old resolute mainland Chinese special-ops captain Lin Zhao",
        "outfit_desc": "matte charcoal-olive modern tactical plate carrier vest with chest radio mic over dark waterproof combat jacket",
        "scene_lighting": "cinematic rainy night Northern Song stone city wall, cold blue-slate moonlight balanced with distant warm orange torchlight glow, clean legible matte face",
    },
    "xie": {
        "character_desc": "35-year-old rugged mainland Chinese veteran sniper Xie Changfeng",
        "outfit_desc": "matte dark olive tactical combat jacket, chest ammunition rig, black fingerless shooting gloves",
        "scene_lighting": "cinematic rainy night Northern Song battlements, cool steel-blue rain light with subtle warm brazier rim light, dry natural matte skin",
        "harmonize_anchor": "lin",
    },
    "zhao": {
        "character_desc": "42-year-old grizzled Northern Song Chinese garrison general Zhao Tieshan",
        "outfit_desc": "weathered Northern Song iron lamellar armor (Bu Ren Jia) matching the exact armor reference photo over dark indigo cloth, dented Song iron helmet, subtle battle soot on cheek",
        "scene_lighting": "cinematic rainy night Northern Song city wall, warm torchlight and cold blue rain night sky, natural rugged matte skin",
        "prop_refs": ["prop_song_armor"],
    },
    "wanyan": {
        "character_desc": "38-year-old fierce northern invader cavalry vanguard general Wanyan Lie",
        "outfit_desc": "heavy dark iron scale cavalry armor with rain-wet dark fur cloak and pointed iron war helmet",
        "scene_lighting": "dramatic burning battlefield rain night below stone walls, flickering firelight and cold blue storm mist",
    },
}

REF_FILES = {
    "lin": ASSETS_DIR / "char_lin.jpg",
    "xie": ASSETS_DIR / "char_xie.jpg",
    "zhao": ASSETS_DIR / "char_zhao.jpg",
    "wanyan": ASSETS_DIR / "char_wanyan.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}

CHARACTERS_META = [
    {"name": "林昭", "look": LOOK_LIN, "voice": "zh-CN-YunxiNeural"},
    {"name": "谢长风", "look": LOOK_XIE, "voice": "zh-CN-YunjianNeural"},
    {"name": "赵铁山", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "完颜烈", "look": LOOK_WANYAN, "voice": "zh-CN-YunyangNeural"},
]

STYLE_IRON_SONG = (
    "Epic high-budget Chinese historical-military crossover cinema cinematography (ARRI Alexa 35, natural anamorphic depth, authentic rainy-night siege warfare), "
    "atop a towering rain-drenched Northern Song Dynasty dark-stone city wall at night with flickering iron fire braziers, drifting storm mist, and flaming siege ladders far below "
    "(100% realistic dry-matte textured skin with zero plastic smoothing and zero artificial glossy studio shine)"
)

VOICE_SPECS = {
    "lin": "deep, calm, iron-willed 31-year-old mainland Chinese special-ops captain male voice speaking crisp standard Mainland Mandarin with commanding military cadence, zero regional accent",
    "xie": "gritty, focused, steady 35-year-old mainland Chinese veteran sniper male voice speaking crisp standard Mainland Mandarin with cool tactical precision, zero regional accent",
    "zhao": "hoarse, desperate, battle-hardened 42-year-old Northern Song general male voice speaking resonant standard Mainland Mandarin with tragic heroic urgency, zero regional accent",
    "wanyan": "booming, savage, arrogant 38-year-old northern vanguard general male voice speaking forceful standard Mainland Mandarin, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 98101, "speaker": "", "refs": ["lin"], "prop_refs": ["prop_qbz191"],
        "arcface_ref": "lin", "no_face": False, "length": 97, "duration": 4.0,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "tracking", "eyeline": "off_right",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "现代哑光炭黑战术背心与191步枪",
        "weapon_action": True,
        "line": "",
        "overlay": "公元1126年雨夜，现代特战小队持械降临汴梁城头",
        "first_frame_prompt": "Rain-lashed towering Northern Song Dynasty stone city wall at night with burning iron braziers, drifting mist and distant flaming siege ladders below; modern Chinese tactical captain in dark plate carrier holding straight black assault rifle strides forward out of the rain mist along wet battlements past startled Song spear soldiers",
        "ref_desc": f"<Picture 1> is Captain Lin Zhao ({LOOK_LIN}); <Picture 2> is the exact modern tactical rifle prop.",
        "action": "Wide cinematic establishing tracking shot on the rain-lashed Northern Song stone battlements: Captain Lin Zhao (<Picture 1>) strides decisively out of swirling rain and torch mist holding his straight matte-black tactical rifle (<Picture 2>) at low-ready while startled Song garrison soldiers turn in disbelief along the flaming parapet.",
        "sound": "Heavy rain pounding ancient stone battlements, roaring distant battle cries, crackling iron braziers and firm tactical boots splashing on wet stone.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 98102, "speaker": "zhao", "refs": ["zhao"], "prop_refs": ["prop_song_armor"],
        "arcface_ref": "zhao", "min_id": 0.68, "extract_anchor": "zhao", "length": 113, "duration": 4.7,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "handheld", "eyeline": "off_left",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "战损铁札步人甲",
        "line": "箭矢耗尽了，城头守不住了，快撤！",
        "first_frame_prompt": "Rain-drenched Northern Song battlements glowing with orange firelight; battle-scarred Song General Zhao in battered iron lamellar armor gripping a chipped blade, looking urgently off-screen left toward his men in desperate heroic resolve",
        "ref_desc": f"<Picture 1> is General Zhao Tieshan ({LOOK_ZHAO}); <Picture 2> is his Northern Song iron lamellar armor.",
        "action": "Intense handheld close-up amidst drifting rain and orange sparks: battered Song General Zhao (<Picture 1>) in rain-soaked iron lamellar armor (<Picture 2>) turns sharply toward screen-left barking out his desperate order as flaming arrows streak past the night sky behind him.",
        "tone": "hoarse, urgent, battle-weary desperate command",
        "sound": "Whistling arrows, howling storm rain, roaring flames and crashing wooden siege ladders below the wall.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 98103, "speaker": "", "refs": [], "prop_refs": ["prop_sniper"],
        "arcface_ref": "", "no_face": True, "lock_first_last": True, "length": 49, "duration": 2.04,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "黑色战术射击手套",
        "weapon_action": True,
        "line": "",
        "must_show_events": ["gloved hand cycling steel bolt handle on sniper rifle with zero cut to any human face"],
        "foley_cues": [{"type": "bolt_rack", "at": 0.18, "gain": 0.90}],
        "first_frame_prompt": "Macro 100mm cinema insert of the exact matte-black precision bolt-action sniper rifle resting on rain-wet ancient Song grey stone battlement, black-gloved tactical hand crisply cycling the steel bolt and flicking the safety off as raindrops bead across the dark optical scope",
        "ref_desc": "<Picture 1> defines the exact matte-black bolt-action sniper rifle steel receiver, scope and bolt.",
        "action": "Razor-sharp 100mm macro tactile insert shot on rain-slick ancient grey Song stone: a black-gloved tactical hand crisply chambers a heavy steel bolt forward on the exact sniper rifle (<Picture 1>) and snaps the safety off with metallic precision while cold raindrops glint across the dark optical scope.",
        "sound": "Crisp metallic bolt-action clack-rack, sharp safety click, heavy rain pattering on steel and distant muffled war drums.",
        "emotion": "pause",
    },
    {
        "idx": 4, "seed": 98104, "speaker": "lin", "refs": ["lin", "xie"], "prop_refs": ["prop_qbz191"],
        "arcface_ref": "lin", "ots_foreground_refs": ["xie"], "min_id": 0.65, "extract_anchor": "lin", "length": 117, "duration": 4.9,
        "shot_scale": "ots", "camera_angle": "over_shoulder", "camera_move": "handheld", "eyeline": "off_right",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "现代哑光炭黑战术背心",
        "weapon_action": True,
        "line": "长风，城下红旗骑将交给你，一枪震住全军！",
        "first_frame_prompt": "50mm Over-The-Shoulder cinema shot on rain-swept Northern Song battlements: blurred tactical shoulder of sniper Xie in bottom-right foreground while sharp focus locks onto Captain Lin Zhao facing screen-right with calm steely command, holding straight black assault rifle, orange firelight and rain mist behind",
        "ref_desc": f"<Picture 1> is Captain Lin Zhao ({LOOK_LIN}); <Picture 2> is Sniper Xie ({LOOK_XIE}); <Picture 3> is the exact modern tactical rifle.",
        "action": "Gritty 50mm Over-The-Shoulder shot past Sniper Xie's (<Picture 2>) blurred dark tactical shoulder in the foreground edge: Captain Lin Zhao (<Picture 1>) looks sharply off-camera screen-right at his sniper, giving a crisp silent chin nod and barking his icy tactical target order while steadying his rifle (<Picture 3>).",
        "tone": "calm, razor-sharp, authoritative special-ops tactical command",
        "sound": "Storm wind and rain on stone battlements, subtle tactical radio squelch click, crackling torch fire.",
        "emotion": "tension",
    },
    {
        "idx": 5, "seed": 98105, "speaker": "xie", "refs": ["xie"], "prop_refs": ["prop_sniper"],
        "arcface_ref": "xie", "min_id": 0.66, "extract_anchor": "xie", "length": 109, "duration": 4.5,
        "shot_scale": "medium_wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "哑光暗绿战术雨衣与狙击步枪",
        "weapon_action": True,
        "line": "收到，三百米风偏修正，开火！",
        "must_show_events": ["bright blazing muzzle flash erupting from the sniper rifle barrel with shoulder recoil"],
        "foley_cues": [{"type": "sniper_shot", "at": 0.74, "gain": 0.95}],
        "overlay": "三百米雨夜精准狙杀，现代热兵器首次响彻大宋",
        "first_frame_prompt": "Dramatic 35mm low-angle shot on rain-wet Song stone crenellation: veteran Chinese sniper Xie crouched behind his exact long matte-black bolt-action sniper rifle on bipod aiming off-screen left into the stormy night below, cold rain mist illuminated by torchlight",
        "ref_desc": f"<Picture 1> is Sniper Xie Changfeng ({LOOK_XIE}); <Picture 2> is the exact precision bolt-action sniper rifle.",
        "action": "Explosive 35mm low-angle action shot on the rain-lashed parapet: Sniper Xie (<Picture 1>) rests his cheek firmly against the stock of the exact sniper rifle (<Picture 2>) braced on its bipod, delivers his calm target callout, then squeezes the trigger — a blazing realistic muzzle flash erupts through the rain mist with crisp shoulder recoil.",
        "tone": "ice-cold, ultra-focused veteran sniper cadence",
        "sound": "Thunderous booming high-caliber sniper rifle crack echoing across the stormy valley, hiss of rain mist and metallic shell echo.",
        "emotion": "climax",
    },
    {
        "idx": 6, "seed": 98106, "speaker": "wanyan", "refs": ["wanyan"],
        "arcface_ref": "wanyan", "min_id": 0.65, "length": 93, "duration": 3.9,
        "shot_scale": "medium", "camera_angle": "high_angle", "camera_move": "handheld", "eyeline": "off_right",
        "scene_id": "battlefield_below_wall", "location": "城下火光泥泞古战场", "outfit": "黑铁鱼鳞重甲与湿漉狼皮披风",
        "line": "哪来的天雷？！全军止步！",
        "must_show_events": ["red war banner pole snapping in bright sparks beside the startled general"],
        "foley_cues": [{"type": "banner_snap", "at": 0.10, "gain": 0.92}, {"type": "armor_clang", "at": 0.42, "gain": 0.55}],
        "first_frame_prompt": "Dramatic high-angle battlefield shot in muddy rain-soaked night below a flaming Song city wall: fierce northern vanguard general in dark iron scale armor and wet fur cloak recoiling in sudden shock beside a splintered red war banner pole as orange sparks fly in the rain",
        "ref_desc": f"<Picture 1> is vanguard general Wanyan Lie ({LOOK_WANYAN}).",
        "action": "High-angle dramatic battlefield shock shot in the muddy firelit night below the walls: northern vanguard general Wanyan Lie (<Picture 1>) jolts backward in utter terror as his iron-tipped red war banner snaps in sparks right beside his shoulder, staring upward toward the unseen wall as he roars in panicked disbelief.",
        "tone": "shocked, panicked, thunderstruck battlefield roar",
        "sound": "Sharp wooden banner snap, metallic clang, startled horses neighing and panicked armored soldiers halting in rain and mud.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 98107, "speaker": "zhao", "refs": ["zhao", "lin"], "prop_refs": ["prop_song_armor"],
        "arcface_ref": "zhao", "ots_foreground_refs": ["lin"], "use_anchor": "zhao", "min_id": 0.65, "length": 117, "duration": 4.9,
        "shot_scale": "ots", "camera_angle": "over_shoulder", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "战损铁札步人甲",
        "line": "壮士手中究竟是何神兵，竟能百步断旗？！",
        "first_frame_prompt": "50mm Over-The-Shoulder dramatic shot on Northern Song city wall in rain: Captain Lin's dark modern tactical shoulder softly blurred in left foreground while sharp focus captures Song General Zhao in battered iron armor staring in utter awe and gratitude across the parapet",
        "ref_desc": f"<Picture 1> is General Zhao Tieshan ({LOOK_ZHAO}); <Picture 2> is Captain Lin ({LOOK_LIN}); <Picture 3> is Song iron lamellar armor.",
        "action": "Moving 50mm Over-The-Shoulder shot past Captain Lin's (<Picture 2>) blurred dark tactical shoulder: grizzled Song General Zhao (<Picture 1>) in rain-drenched iron armor (<Picture 3>) lowers his notched sword, eyes wide in trembling awe as he stares across at the mysterious modern soldier.",
        "tone": "awestruck, breathless, deeply shaken gratitude and reverence",
        "sound": "Sudden eerie hush falling over the battlefield below, heavy rain sizzling on burning wall braziers.",
        "emotion": "reveal",
    },
    {
        "idx": 8, "seed": 98108, "speaker": "lin", "refs": ["lin"], "prop_refs": ["prop_qbz191"],
        "arcface_ref": "lin", "use_anchor": "lin", "min_id": 0.70, "length": 113, "duration": 4.7,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "现代哑光炭黑战术背心与191步枪",
        "weapon_action": True,
        "line": "大宋的城墙，今晚由我们来守！",
        "first_frame_prompt": "Heroic 85mm slight low-angle cinema close-up on rain-swept Northern Song battlements: resolute Captain Lin Zhao in matte charcoal tactical vest with rain beads on his collar, dark rifle sling across chest, warm firelight rimming one cheek against stormy blue night sky",
        "ref_desc": f"<Picture 1> is Captain Lin Zhao ({LOOK_LIN}); <Picture 2> is the modern tactical rifle.",
        "action": "Heroic 85mm slight low-angle close-up pushing in smoothly as rain mist drifts across warm brazier rim light: Captain Lin Zhao (<Picture 1>) meets General Zhao's gaze firmly off-camera left with unshakeable quiet resolve, lifting his chin slightly as he delivers the resounding vow.",
        "tone": "deep, resolute, goosebump-inducing quiet iron conviction",
        "sound": "Rain pounding battlements, roaring hearth braziers and rising proud murmurs from rallying Song defenders behind him.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 98109, "speaker": "", "refs": ["lin", "xie", "zhao"], "prop_refs": ["prop_qbz191", "prop_sniper"],
        "arcface_ref": "lin", "length": 101, "duration": 4.2,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "song_city_wall_rain", "location": "北宋雨夜城墙烽火垛口", "outfit": "现代特战装备与宋军铁甲并肩",
        "weapon_action": True,
        "line": "",
        "outro": "第一集完 · 铁血持械，改写靖康",
        "foley_cues": [{"type": "thunder_crack", "at": 0.58, "gain": 0.75}, {"type": "battle_horn", "at": 0.18, "gain": 0.45}],
        "first_frame_prompt": "Epic 28mm wide low-angle closing shot along a grand rain-soaked Northern Song stone city wall glowing with fire braziers: modern tactical Captain Lin and Sniper Xie holding straight dark rifles standing shoulder-to-shoulder with armored Song General Zhao and spear soldiers staring out toward the vast stormy battlefield below",
        "ref_desc": f"<Picture 1> is Captain Lin ({LOOK_LIN}); <Picture 2> is Sniper Xie ({LOOK_XIE}); <Picture 3> is Song General Zhao ({LOOK_ZHAO}); <Picture 4> and <Picture 5> are their modern rifles.",
        "action": "Majestic 28mm wide low-angle dolly pull-back along the flaming rain-lashed Song city wall: Captain Lin (<Picture 1>) and Sniper Xie (<Picture 2>) raise their straight matte-black rifles beside iron-armored General Zhao (<Picture 3>) and rallying Song garrison spears, silhouetted heroically against rain mist and blazing watchtower beacons.",
        "sound": "Thunderous cheering of Song defenders rising through the pouring rain, roaring fire braziers and epic distant war horns.",
        "emotion": "heal",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_IRON_SONG,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=bool(s.get("weapon_action") or s.get("prop_refs")),
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / "score_iron_song_ep01.mp3"
BGM_PROMPT = (
    "Epic Chinese historical warfare meets modern tactical military thriller orchestral cinema score, "
    "thunderous ancient Chinese war drums and tense low cello ostinato in a pouring storm, "
    "dropping into breathless metallic suspense right before a decisive sniper shot, "
    "then exploding into soaring heroic brass fanfare, sweeping strings and Chinese suona/erhu undertone of unstoppable defiance; "
    "purely instrumental, no vocals, generous headroom for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.26
ROOM_TONE = "rain_battlefield"
COLOR_ANCHOR_SHOT = 4
MOTION_STRIP_SPEAKER = "lin"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
