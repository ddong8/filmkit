#!/usr/bin/env python3
"""《悬泉置》第 5 集《玉门对簿，半符定罪》(xuanquan_zhi_ep05) —— 第一单元《半枚假符》完整大结局。

跨集连戏严格承接第 4 集《血简追踪，暗桩现形》：
1. 角色圣经 100% 锁定复用 char_shen / char_zhao / char_suhe / char_zhou，零陌生人脸穿帮；
2. 紧接第 4 集周主簿拍案喝令拿下沈归，赵虎按刀护主，沈归依真实《大汉邮书律》「符传合契存根」当堂对簿——半枚染血木传与都尉府存根木纹严丝合缝，再叠苏合举证铜炉朱砂残简与周严指缝残胶，当堂钉死关内内鬼；
3. 尾镜走出玉门关，一支西域汗血贡马商队迎着晚霞驶向悬泉置，头马骤然踉跄惊嘶，无缝引爆第二单元《贡马绝粮案》（第 6–11 集）。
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
EPISODE_SLUG = "ep05"
EPISODE_NUM = 5
ASPECT = "vertical"
FILM_SLUG = "xuanquan_zhi_ep05"
FILM_TITLE = "玉门对簿，半符定罪"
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
EP04_DIR = ROOT / "films" / "xuanquan_zhi_ep04"

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "yumen_office_day": {
        "name": "西汉玉门关都尉府主簿堂",
        "path": ASSETS_DIR / "scene_yumen_office_day.jpg",
        "description": (
            "Authentic Western Han Dynasty Yumen Pass Frontier Garrison Records Hall (Duwei Official Archive), "
            "monumental weathered ochre rammed-earth walls and dark timber columns lined with towering shelves of neatly stacked Han bamboo scroll archives, "
            "heavy dark timber official desk holding a patinated bronze brazier and official archive boxes, slanting afternoon sunbeams slicing through dusty air"
        ),
        "lighting": "dramatic slanting afternoon desert sunlight beams cutting through shadowed dusty ochre garrison hall interior",
        "weather": "dry sunlit Gobi desert afternoon outside",
        "view": "wide",
    },
    "yumen_gate_sunset": {
        "name": "西汉玉门关雄关土门与丝路晚霞贡马道",
        "path": ASSETS_DIR / "scene_yumen_gate_sunset.jpg",
        "description": (
            "Monumental authentic Western Han Dynasty Yumen Pass square rammed-earth fortress gate standing proud against vast amber-gold Gobi desert sunset dunes, "
            "long Silk Road gravel trail curving away from the fortress gateway into glowing desert evening mist with distant silhouettes of a royal Ferghana tribute horse caravan approaching"
        ),
        "lighting": "glorious warm golden-amber late afternoon Gobi desert sunset light with long crisp historical cinema shadows",
        "weather": "clear golden desert dusk breeze",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_tally_match": {
        "name": "西汉木简符传合契存根",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_tally_match.jpg",
        "description": (
            "authentic Western Han Dynasty two split wooden tally passport halves (Fu Zhuan) fitted tightly edge-to-edge along their matching jagged wood-grain cut and identical carved tally notches, "
            "one half darkened with dried blood and damp terracotta seal, the matching archive counterfoil bearing crisp crimson cinnabar seal resin and black Han clerical signature, museum-grade patina"
        ),
    },
    "prop_cinnabar_slip": {
        "name": "铜炉半焚朱砂胶驿程残简",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_cinnabar_slip.jpg",
        "description": "authentic Western Han Dynasty narrow pale-tan wooden bamboo dispatch slip half-charred black at one end bearing vivid crimson cinnabar seal smudge and black Han script",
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
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall and golden desert dusk outside Yumen Pass gate, dry natural matte skin",
    },
    "zhao": {
        "character_desc": "24-year-old loyal rugged Western Han frontier garrison courier soldier Zhao Hu",
        "outfit_desc": "weathered earthy-brown coarse hemp Western Han short belted soldier tunic, dark cloth cap and worn leather wrist bracers",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall, natural sun-tanned matte skin",
        "harmonize_anchor": "shen",
    },
    "suhe": {
        "character_desc": "26-year-old sharp calm Western Han Hexi frontier female apothecary Su He",
        "outfit_desc": "muted indigo-grey coarse linen Western Han cross-collar tunic with dark brown sash and low braided hair wrapped in plain hemp cloth",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the Yumen Pass garrison hall, natural dry matte skin",
        "harmonize_anchor": "shen",
    },
    "zhou": {
        "character_desc": "45-year-old austere scheming Western Han Yumen Pass Chief Clerk Zhou Yan with neat graying goatee",
        "outfit_desc": "formal matte black Han official cap and deep slate-black coarse silk Han official cross-collar robe with muted bronze-red lapel trim",
        "scene_lighting": "dramatic slanting afternoon sunbeams inside the dusty ochre Yumen Pass garrison hall, weathered dry matte skin",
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
for _k, _d in (("shen", EP01_DIR), ("zhao", EP01_DIR), ("suhe", EP02_DIR), ("zhou", EP04_DIR)):
    _p = _d / "voice_anchors" / f"{_k}.wav"
    if _p.exists():
        INITIAL_ANCHORS[_k] = _p

CHARACTERS_META = [
    {"name": "沈归", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "赵虎", "look": LOOK_ZHAO, "voice": "zh-CN-YunyangNeural"},
    {"name": "苏合", "look": LOOK_SUHE, "voice": "zh-CN-XiaoxiaoNeural"},
    {"name": "周严", "look": LOOK_ZHOU, "voice": "zh-CN-YunjianNeural"},
]

STYLE_XUANQUAN_FINALE = (
    "Prestige Chinese historical courtroom-suspense cinema cinematography (ARRI Alexa 35, natural 35mm filmic texture, gritty authentic Western Han Yumen Pass afternoon and golden desert sunset realism), "
    "inside the monumental sunbeam-slashed ochre records hall and towering adobe fortress gate of Yumen Pass "
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with ringing righteous courtroom authority, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with fierce protective grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with incisive courtroom precision, zero regional accent",
    "zhou": "cold, haughty 45-year-old mainland Chinese senior bureaucrat voice cracking from venomous arrogance into trembling cornered panic, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77501, "speaker": "", "cast": ["赵虎"], "refs": [], "keyframe_refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 53, "duration": 2.2,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "赵虎拔刀横身护主",
        "line": "",
        "overlay": "第五集 · 玉门对簿，半符定罪",
        "must_show_events": [
            "inside the sunbeam-slashed Yumen Pass Records Hall as heavy boots halt outside the open doorway, resolute soldier Zhao Hu steps sharply forward planting his stance with forged iron ring-pommel Han short sword drawn steadily in defensive guard"
        ],
        "first_frame_prompt": (
            "Dramatic 35mm low-angle medium-wide prestige historical cinema opening shot inside the sunbeam-lit ochre Yumen Pass Records Hall: "
            "ONLY ONE person in frame — resolute young frontier soldier Zhao Hu in earthy brown coarse hemp Han tunic stepping sharply forward into a shaft of afternoon sunlight, "
            "gripping his drawn forged iron ring-pommel Han short sword cleanly across his chest in fearless protective guard as long shadows of garrison spears halt outside the tall wooden doorway — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 35mm OPENING STANDOFF SHOT pushing slightly forward with ZERO jump cuts and ONLY ONE character in frame: "
            "as echoing armored boots rush up to the open hall doors, young soldier Zhao Hu steps cleanly into the dusty sunbeam and braces his forged iron ring-pommel Han short sword squarely in fearless defensive stance."
        ),
        "sound": "Clatter of armored boots and iron halberds halting at wooden hall doorway, crisp metallic ring of Han sword drawn.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77502, "speaker": "zhou", "cast": ["周严"], "refs": ["zhou"],
        "arcface_ref": "zhou", "use_anchor": "zhou", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "墨黑汉代主簿官服",
        "line": "悬泉置私放胡商细作，还敢诬陷上官，拿下！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the sunbeam-lit Yumen Pass Records Hall: "
            "Chief Clerk Zhou Yan in deep slate-black Han official robe leaning aggressively over his heavy archive desk pointing one stiff finger off-screen left with venomous official fury"
        ),
        "ref_desc": f"<Picture 1> is Yumen Pass Chief Clerk Zhou Yan ({LOOK_ZHOU}).",
        "action": (
            "Steady 50mm medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Zhou Yan (<Picture 1>) points sharply off-screen left toward the doorway guards trying to silence Shen Gui before evidence is shown, voice razor-sharp with desperate authority."
        ),
        "tone": "venomous, loud, desperate bureaucratic intimidation",
        "sound": "Echoing timber hall room tone, tense shuffle of armored feet off-screen.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 77503, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_tally_match"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 117, "duration": 4.9,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "玄褐麻布汉代公服",
        "line": "慢！都尉与众军侯在此，邮书律符传有存根，一合便知！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the sunbeam-lit Yumen Pass Records Hall: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe completely unmoved amid the standoff, raising the split-half wooden Han tally passport firmly at chest level in crisp golden sunbeams, "
            "calm steel eyes cutting straight off-screen right with ringing legal authority"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the split wooden Han tally passport.",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) holds up the split wooden tally passport (<Picture 2>) calmly into the bright shaft of sunlight, blinks once with unwavering poise and invokes Imperial Han Postal Law halting everyone in the hall."
        ),
        "tone": "ringing, calm, unshakeable imperial-law courtroom command",
        "sound": "Sudden complete halt of armored boots, dead echoing courtroom silence.",
        "emotion": "twist",
    },
    {
        "idx": 4, "seed": 77504, "speaker": "", "cast": ["沈归"], "refs": [], "prop_refs": ["prop_tally_match"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 65, "duration": 2.7,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府公案", "outfit": "单手合符木纹严丝合缝",
        "line": "",
        "overlay": "半枚染血符传与都尉府存根严丝合缝 · 签押正是主簿周严亲笔",
        "must_show_events": [
            "a single weathered male hand on the sunlit dark timber desk smoothly sliding the bloodstained split wooden Han passport half snug against its jagged archive counterfoil half until the wood grain, carved tally notches and crimson cinnabar seal smudge lock together in perfect millimeter alignment, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot on the sunlit rough dark timber official desk: "
            "ONLY ONE weathered male hand sliding the bloodstained dark-terracotta split wooden Han passport half cleanly into millimeter-perfect interlocking alignment against its matching archive counterfoil bearing vivid crimson cinnabar seal resin and sharp black-ink official signature — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact matching Western Han split wooden tally passport and archive counterfoil.",
        "action": (
            "Locked-off 100mm static macro courtroom-proof insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "in crisp slanting midday light across the dark timber desk, the single weathered hand pushes the two jagged split wooden Han tally halves (<Picture 1>) cleanly together with an unmistakable solid wooden click — wood grain, tally notches and crimson cinnabar signature snapping into 100% irrefutable alignment."
        ),
        "sound": "Crisp unmistakable hollow wooden click as two split tally halves snap seamlessly together in breathless silence.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 77505, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"], "prop_refs": ["prop_cinnabar_slip"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "靛灰粗麻汉代医女服",
        "line": "炉灰里的残简朱砂胶，和您指缝沾的一模一样！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the sunbeam-lit Yumen Pass Records Hall: "
            "frontier apothecary Su He in muted indigo-grey coarse linen Han tunic holding up the half-charred wooden dispatch slip cleanly beside her shoulder using dark iron tongs, "
            "her crisp bright eyes angled straight off-screen right with cool devastating precision"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}); <Picture 2> is the half-charred dispatch slip with crimson cinnabar smudge.",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) elevates the smoking half-charred crimson-smudged dispatch slip (<Picture 2>) cleanly into the sunbeam and delivers the final forensic nail off-screen right with unhurried poise."
        ),
        "tone": "crisp, cool, devastating forensic finality",
        "sound": "Soft collective gasp of armored officers at the doorway, quiet dusty hall tone.",
        "emotion": "climax",
    },
    {
        "idx": 6, "seed": 77506, "speaker": "zhou", "cast": ["周严"], "refs": ["zhou"],
        "arcface_ref": "zhou", "use_anchor": "zhou", "min_id": 0.65, "length": 93, "duration": 3.9,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "墨黑汉代主簿官服",
        "line": "一派胡言！几块死物岂能定本官的罪！",
        "first_frame_prompt": (
            "Locked 85mm high-angle chest-up cinema close-up inside the sunbeam-lit Yumen Pass Records Hall: "
            "Chief Clerk Zhou Yan in deep slate-black Han official robe framed strictly from chest up, pale sweat sheen along his temple, "
            "his thin calculating eyes widened in sudden cornered shock glancing down toward his trembling hands before jerking up off-screen left"
        ),
        "ref_desc": f"<Picture 1> is Yumen Pass Chief Clerk Zhou Yan ({LOOK_ZHOU}).",
        "action": (
            "Locked 85mm high-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Zhou Yan (<Picture 1>) freezes in stark pale shock, involuntarily glances down at his own cinnabar-stained fingers then stammers out a panicked self-incriminating protest off-screen left as his entire authority crumbles."
        ),
        "tone": "shaken, cornered, cracking pale panic",
        "sound": "Heavy wooden official seal dropping and rolling loudly across timber floor, approaching iron footsteps.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77507, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "yumen_office_day", "location": "玉门关都尉府主簿堂", "outfit": "玄褐麻布汉代公服",
        "line": "符传不假，驿账不欺！河西咽喉，容不得你通敌卖关！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the sunbeam-lit Yumen Pass Records Hall: "
            "magistrate Shen Gui in dark charcoal hemp Han robe bathed in crisp golden afternoon sunbeams against tall bamboo archive shelves, "
            "his weathered face serene, upright and iron-willed looking squarely off-screen right delivering final moral judgment"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) stands tall in the warm dust-lit sunbeam, blinks with serene steel dignity and speaks his ringing verdict off-screen right — "
            "restrained classic historical-drama righteousness, zero shouting."
        ),
        "tone": "deep, ringing, tranquil steel righteousness",
        "sound": "Crisp metallic clank of heavy iron shackles snapping shut off-screen, deep noble resonant cello chord.",
        "emotion": "heal",
    },
    {
        "idx": 8, "seed": 77508, "speaker": "", "cast": ["沈归"], "refs": [], "keyframe_refs": ["shen"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 85, "duration": 3.5,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "yumen_gate_sunset", "location": "玉门关雄关外丝路晚霞贡马道", "outfit": "雄关晚霞贡马入关新危机",
        "line": "",
        "outro": "第一单元《半枚假符》完 · 下单元《贡马绝粮案》",
        "foley_cues": [{"type": "battle_horn", "at": 0.25, "gain": 0.50}],
        "must_show_events": [
            "outside the monumental ochre rammed-earth gate of Yumen Pass bathed in blazing golden desert sunset, lone magistrate Shen Gui stands beside the towering gateway watching a long Silk Road imperial caravan of sleek Ferghana tribute horses approaching across dusty golden dunes — just as the lead dark chestnut horse stumbles visibly in a burst of sunlit sand"
        ],
        "first_frame_prompt": (
            "Breathtaking 28mm wide low-angle prestige historical cinema sunset finale shot outside the monumental ochre rammed-earth square fortress gate of Western Han Yumen Pass: "
            "ONLY ONE human figure in crisp foreground left — lone magistrate Shen Gui in wind-swept charcoal hemp Han robe standing steadfast beside the massive earth rampart gazing out down the sunlit Silk Road gravel trail, "
            "where a distant imperial Western Regions caravan of sleek dark Ferghana tribute horses approaches through glowing amber desert sunset mist with one lead horse stumbling in swirling golden dust — STRICTLY NO close-up crowd faces"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm EPIC SUNSET TRANSITION SHOT pulling slowly backward with ZERO jump cuts: "
            "bathed in blazing golden desert sunset beside the monumental ochre gate of Yumen Pass, magistrate Shen Gui watches his windblown robe settle as the approaching Western Regions Ferghana tribute-horse caravan nears along the dusty Silk Road — "
            "suddenly the lead dark chestnut tribute horse falters heavily in a puff of sunlit dust, foreshadowing the next deadly mystery."
        ),
        "sound": "Soaring noble Chinese xiao flute and sweeping orchestral sunset theme suddenly undercut by a sharp distressed horse whinny and ominous low cello drone.",
        "emotion": "climax",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_XUANQUAN_FINALE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / f"score_{FILM_SLUG}.mp3"
BGM_PROMPT = (
    "Prestige Chinese Western Han historical courtroom triumph and epic Silk Road finale score, "
    "opening with taut rhythmic low strings and Chinese drum suspense, bursting into clean noble resonant brass and sweeping orchestral vindication when truth prevails, "
    "then widening into a majestic golden desert sunset xiao flute horizon theme undercut by a final chilling low cello cliffhanger note; "
    "purely instrumental, no vocals, clean midrange clarity for Mandarin dialogue"
)
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 7
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
