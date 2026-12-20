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

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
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
    "authentic natural mainland Han Chinese features with intelligent calm dark eyes and restrained frontier poise, natural sun-kissed dry matte skin with subtle freckles and zero beauty filter or modern makeup, "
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
    "(100% authentic weathered dry-matte natural skin with realistic pores and restrained prestige-drama micro-expressions, zero AI plastic smoothness and zero glossy beauty filters)"
)

VOICE_SPECS = {
    "shen": "deep, calm, measured, razor-sharp 33-year-old mainland Chinese male scholar-official voice speaking crisp standard Mainland Mandarin with unhurried understated authority, zero regional accent",
    "kang": "rough, smooth-talking yet subtly dangerous 40-year-old mainland Chinese male voice speaking fluent standard Mainland Mandarin with icy frontier menace, zero regional accent",
    "zhao": "firm, earnest, resolute 24-year-old mainland Chinese young frontier soldier voice speaking crisp standard Mainland Mandarin with loyal urgency and fearless grit, zero regional accent",
    "suhe": "clear, calm, intelligent 26-year-old mainland Chinese female apothecary voice speaking crisp standard Mainland Mandarin with clinical poise and quiet frontier steadiness, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 77201, "speaker": "", "cast": ["赵虎"], "refs": [], "keyframe_refs": ["zhao"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_left",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "亥时闩死重门",
        "line": "",
        "overlay": "第二集 · 亥时入夜 · 黑沙锁门",
        "first_frame_prompt": (
            "Dramatic 28mm wide low-angle prestige historical cinema night opening shot inside the ochre rammed-earth Western Han courier post hall lit by flickering bronze oil lamps: "
            "ONLY ONE person in frame — resolute young soldier Zhao Hu in earthy brown coarse hemp tunic slamming the thick dark timber crossbar firmly down into the iron brackets across the heavy closed wooden doors as warm enemy torchlight flickers ominously through the narrow door cracks and a violent blow from outside rattles the wooden door frame shaking loose ceiling dust, "
            "while two dark-feathered steppe war arrows from the dusk attack remain visibly embedded in the foreground left timber pillar — STRICTLY NO other people in frame"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE NIGHT OPENING SHOT with ZERO jump cuts and ONLY ONE character in frame: "
            "resolute frontier soldier Zhao Hu slams the heavy dark wooden crossbar solidly into the iron brackets locking the thick courier post doors shut — immediately a violent thudding impact from enemy riders outside rattles the heavy timber doors and shakes dust down from the door frame while flickering enemy torchlight glints through the door cracks beside the two feathered arrows embedded in the left pillar."
        ),
        "sound": "Heavy timber crossbar thudding into iron brackets, sudden loud violent battering impact shaking the wooden doors, fierce howling Gobi night wind and distant war cries.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 77202, "speaker": "zhao", "cast": ["赵虎"], "refs": ["zhao"], "prop_refs": ["prop_han_dagger"],
        "arcface_ref": "zhao", "use_anchor": "zhao", "min_id": 0.65, "length": 101, "duration": 4.2,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "汉代短褐持刀守门",
        "line": "啬夫，门外马蹄声乱箭封门，咱只有八个人！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the oil-lit Western Han rammed-earth courier post hall at night: "
            "young frontier soldier Zhao Hu in earthy brown coarse hemp tunic and black cloth cap standing tense beside the barred wooden door gripping his drawn forged iron ring-pommel Han short sword, "
            "glancing urgently off-screen left toward Shen Gui in warm flickering bronze lamplight"
        ),
        "ref_desc": f"<Picture 1> is young frontier soldier Zhao Hu ({LOOK_ZHAO}); <Picture 2> is the Western Han forged iron ring-pommel short sword.",
        "action": (
            "Steady 50mm medium shot holding exact framing throughout with ZERO zoom jumps: "
            "Zhao Hu (<Picture 1>) catches his breath beside the barred door gripping his iron ring-pommel Han short sword (<Picture 2>), "
            "blinks tensely and turns urgently off-screen left to report the dire odds to his magistrate."
        ),
        "tone": "urgent, breathless, loyal frontier-soldier alarm",
        "sound": "Howling night wind beyond barred wooden doors, quiet tense breathing.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 77203, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"], "prop_refs": ["prop_poison_arrow"],
        "arcface_ref": "suhe", "min_id": 0.65, "extract_anchor": "suhe", "length": 101, "duration": 4.2,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "靛灰粗麻汉代医女服",
        "line": "慢着！箭杆粗糙杂乱，绝非匈奴主力，先验毒！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the warm oil-lit Western Han rammed-earth courier hall at night: "
            "calm observant 26-year-old frontier female apothecary Su He in muted indigo-grey coarse linen Han cross-collar tunic with braided hair in plain cloth standing beside the timber desk, "
            "carefully holding the extracted dark-feathered steppe iron arrow wrapped in a scrap of coarse linen cloth near the warm bronze oil lamp while glancing steadily off-screen right with calm clinical assurance"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}); <Picture 2> is the alkali-crusted steppe iron arrowhead.",
        "action": (
            "Steady 50mm medium shot holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) tilts the extracted steppe arrow (<Picture 2>) closer to the warm bronze oil lamp so the pale crust glints, "
            "blinks calmly and looks up off-screen right delivering her cool-headed observation with understated authority."
        ),
        "tone": "calm, clear, incisive frontier-healer poise cutting through panic",
        "sound": "Soft rustle of coarse hemp cloth, faint crackle of bronze oil lamp.",
        "emotion": "reveal",
    },
    {
        "idx": 4, "seed": 77204, "speaker": "", "cast": ["苏合"], "refs": [], "prop_refs": ["prop_poison_arrow", "prop_han_knife"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 69, "duration": 2.88,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "青铜书刀蘸毒入草药汤骤黑",
        "line": "",
        "overlay": "书刀蘸粉点入试毒草药汤，清汤骤黑起沫——狼毒混黑戈壁苦碱",
        "must_show_events": [
            "a single slender weathered hand holding the patinated bronze ring-handled Han scribe knife tip already loaded with white alkali salt and dark herb powder dipping straight into a shallow clay bowl of clear golden herbal test broth, which instantly blooms into pitch-black ink with fine chemical bubbles in flickering lamplight, with zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot on the dark rough timber desk lit warmly by flickering bronze oil lamp: "
            "ONLY ONE slender weathered female right hand enters cleanly from the left holding the patinated dark-bronze Western Han ring-handled scribe knife tip dipped right into a small rough clay bowl of pale clear herbal test broth beside the forged steppe arrowhead, "
            "where pitch-black ink-like clouds and fine bubbles bloom immediately outward through the liquid on contact — STRICTLY NO second hand and NO human face"
        ),
        "ref_desc": "<Picture 1> is the exact forged steppe iron arrowhead crusted with white alkali frost; <Picture 2> is the Western Han bronze ring-handled scribe knife.",
        "action": (
            "Locked-off 100mm static macro herbal-forensic insert shot with ZERO camera cuts and ONLY ONE steady hand: "
            "the single hand lightly scrapes powdery white alkali frost and dark herb grime off the iron steppe arrowhead (<Picture 1>) with the bronze Han scribe knife (<Picture 2>) tip and dips it straight into the shallow clay dish of clear herbal test broth — "
            "the clear herbal broth instantly blooms into swirling pitch-black ink with fine fizzing bubbles under warm flickering bronze lamplight."
        ),
        "sound": "Soft crisp hiss as dark powder dissolves into clear herbal test broth, gentle crackle of bronze oil lamp.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 77205, "speaker": "suhe", "cast": ["苏合"], "refs": ["suhe"],
        "arcface_ref": "suhe", "use_anchor": "suhe", "min_id": 0.65, "length": 113, "duration": 4.7,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "靛灰粗麻汉代医女服",
        "line": "汤黑起沫！箭沾枯水滩苦碱，是小股越境死士！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm oil-lit Western Han courier hall at night: "
            "frontier apothecary Su He in muted indigo-grey coarse linen Han tunic framed strictly from chest up against softly blurred clay wall and bamboo scroll racks, "
            "warm amber oil lamplight illuminating her sharp intelligent eyes as she looks intently off-screen left toward Shen Gui with quiet analytical precision"
        ),
        "ref_desc": f"<Picture 1> is frontier apothecary Su He ({LOOK_SUHE}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Su He (<Picture 1>) glances briefly down at the darkened herbal test dish then locks her calm incisive eyes off-screen left toward Shen Gui, "
            "blinking naturally as she delivers her decisive herbal-forensic verdict with cool composure."
        ),
        "tone": "sharp, calm, clinical certainty",
        "sound": "Quiet dusty room tone, soft flicker of oil lamp flame.",
        "emotion": "twist",
    },
    {
        "idx": 6, "seed": 77206, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"], "prop_refs": ["prop_ledger_slips"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "玄褐麻布汉代公服",
        "line": "人少敢封门必是虚招！他们要毒后院官马！",
        "first_frame_prompt": (
            "Locked 85mm slight low-angle chest-up cinema close-up inside the warm oil-lit Western Han courier hall at night: "
            "composed magistrate Shen Gui in dark charcoal hemp Han robe and dark cloth head wrap framed strictly from chest up with one finger resting firmly on the unrolled wooden bamboo horse-ration ledger on the lower desk edge, "
            "his keen eyes lighting up with sudden razor-sharp realization angled off-screen right in warm bronze oil-lamp light"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the Western Han bamboo courier ledger.",
        "action": (
            "Locked 85mm slight low-angle chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) taps his forefinger sharply once on the imperial courier horse-ration entry on the bamboo ledger (<Picture 2>) as the deduction clicks into place, "
            "then snaps his calm penetrating gaze up off-screen right announcing Kang's true target — poisoning the relay horses in the rear stable trough — with quiet lethal clarity."
        ),
        "tone": "incisive, sudden calm epiphany carrying steel urgency",
        "sound": "Crisp dry clatter of wooden bamboo slip ledger tapped once against timber desk.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 77208, "speaker": "shen", "cast": ["沈归"], "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.66, "length": 97, "duration": 4.0,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "xuanquan_post_night", "location": "敦煌悬泉置深夜正堂", "outfit": "玄褐麻布汉代公服",
        "line": "赵虎守前门，苏合跟我去后院，抓活口！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm oil-lit Western Han courier hall at night: "
            "magistrate Shen Gui in dark charcoal hemp Han robe framed cleanly from chest up against shadowed timber beams and bamboo scroll shelves, "
            "warm bronze lamplight carving steady decisive resolve across his weathered face as he delivers swift orders off-screen left"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Shen Gui (<Picture 1>) gives one crisp decisive nod, glances swiftly from left to right and issues his battle plan in a low unshakeable voice — "
            "restrained prestige historical drama gravitas, natural blinks."
        ),
        "tone": "decisive, low, commanding tactical resolve",
        "sound": "Firm footsteps shifting on packed earth, quiet crackling oil lamp.",
        "emotion": "climax",
    },
    {
        "idx": 8, "seed": 77207, "speaker": "", "cast": [], "refs": [],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.4,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置月夜后院马槽旁", "outfit": "黑衣暗手倾倒毒粉",
        "line": "",
        "must_show_events": [
            "a single dark-sleeved gloved hand emerging in stark silver moonlight right over the wooden rear horse fodder trough, swiftly shaking pale white wolfbane poison powder from an unlaced leather pouch onto the fresh hay before jerking back into shadow as hurrying boots approach, with zero human face revealed"
        ],
        "first_frame_prompt": (
            "Tense 50mm high-angle moonlit stealth insert shot inside the shadowed rear stable stall of the Western Han courier post under cold silver desert moonlight: "
            "STRICTLY NO human face — ONLY ONE dark-sleeved gloved male hand tilting an unlaced dark leather pouch over the rough wooden horse fodder trough, shaking pale white poison powder across fresh golden hay beside a startled horse shadow — eerie moonlight shadows"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 50mm MOONLIT SABOTAGE INSERT with ZERO jump cuts and ZERO human face revealed: "
            "a single dark-sleeved gloved hand swiftly shakes pale white poison powder from an unlaced leather pouch across the fresh hay inside the wooden horse trough under cold silver moonlight, then jerks back into shadow as approaching boots crunch outside."
        ),
        "sound": "Eerie whistling Gobi night wind, soft rustle of hay and powder pouring, nervous horse snort, crunch of hurrying boots.",
        "emotion": "tension",
    },
    {
        "idx": 9, "seed": 77209, "speaker": "shen", "cast": ["沈归", "苏合"], "refs": ["shen"], "keyframe_refs": ["shen", "suhe"], "prop_refs": ["prop_blackbird_slip"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.62, "length": 97, "duration": 4.0,
        "shot_scale": "wide", "camera_angle": "high_angle", "camera_move": "dolly_in", "eyeline": "at_prop",
        "scene_id": "xuanquan_courtyard_night", "location": "悬泉置月夜后院马槽", "outfit": "灯照马槽惊现玄鸟密简",
        "line": "草料动过了——这玄鸟密简，竟落在这儿！",
        "outro": "第二集完 · 暗影留密简，玄鸟初现",
        "foley_cues": [{"type": "low_drone", "at": 0.15, "gain": 0.72}],
        "must_show_events": [
            "in the moonlit rear stable courtyard right after the saboteur fled, ONLY Shen Gui holding a warm glowing bronze lantern and Su He beside him halt sharply by the overturned hay trough where spilled white poison powder and a stark black-lacquered Han wooden slip bearing a crimson-and-gold Blackbird emblem gleam in the lantern pool"
        ],
        "first_frame_prompt": (
            "Atmospheric 28mm slight high-angle wide prestige historical cinema night cliffhanger shot inside the moonlit rear timber stable yard of the Western Han courier post: "
            "ONLY TWO people in frame — calm magistrate Shen Gui halting sharply beside the rough wooden horse fodder trough holding a warm flickering bronze oil lantern low and apothecary Su He tensing alertly beside him in her indigo-grey linen tunic; "
            "inside the golden pool of lantern light among spilled white poison powder and freshly overturned hay gleams a dropped black-lacquered Western Han secret wooden slip bearing an archaic crimson-and-gold Blackbird emblem — STRICTLY NO third person in frame"
        ),
        "ref_desc": f"<Picture 1> is magistrate Shen Gui ({LOOK_SHEN}); <Picture 2> is the black-lacquered Blackbird secret slip.",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm NIGHT CLIFFHANGER SHOT pushing sharply closer with ZERO jump cuts and ONLY TWO characters in frame: "
            "magistrate Shen Gui (<Picture 1>) and apothecary Su He halt abruptly beside the freshly disturbed horse trough — "
            "lowering the flickering bronze oil lantern, Shen Gui freezes in stark shock pointing at the scattered white poison powder and the dropped black-lacquered Blackbird secret slip (<Picture 2>) gleaming amid windblown hay as he voices his chilling realization."
        ),
        "tone": "hushed, startled, razor-sharp chilling realization",
        "sound": "Dry rustle of hay shifting in howling desert night wind, ominous deep low cello and bronze chime resonance building suspense.",
        "emotion": "climax",
    },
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
COLOR_ANCHOR_SHOT = 6
MOTION_STRIP_SPEAKER = "suhe"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
