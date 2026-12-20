#!/usr/bin/env python3
"""《鉴宝风云》第 1 集《一灯照假，三秒翻盘》(jade_appraisal_ep01) —— 电影级自然表演与无缝连戏精修版。

针对首版审片中「人物表情偏紧/用力过猛」与「镜内景别跳切、站坐不连贯、背景漂移」深度根治升级：
1. 首帧即终景（Frame-1 = Shot-Scale Lock）：镜 2/6/7/8 首帧直接锁定与终片 100% 一致的胸以上近景构图，彻底消除 0.5 秒镜内硬跳切；
2. 空间站位全集统一：严格承接镜 1 站位（沈砚站左前、顾清欢站青瓷旁、陆承豪全程坐右侧椅），镜 8 去除易挡屏前景后脑勺，镜 9 陆承豪保持坐姿败退零瞬移；
3. 电影级克制微表演：全员启用自然眨眼、眼神流转、克制收放的实拍演技（陆承豪老狐狸阴冷嘲讽到慌乱僵硬，顾清欢隐忍倔强到惊喜亮眼，沈砚从容笃定零蜡像感）；
4. 镜 5 纯无脸微距 FL2VA 去多余左手、单手稳扫紫光显影荧光胶，去除违和合成快门与重击音效，全靠真实原生声 + Lyria 古筝弦乐 + 呼吸留白剪辑。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = "jade_appraisal"
PROJECT_NAME = "鉴宝风云"
EPISODE_SLUG = "ep01"
EPISODE_NUM = 1
ASPECT = "vertical"
FILM_SLUG = "jade_appraisal_ep01"
FILM_TITLE = "一灯照假，三秒翻盘"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_a100_live_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/a4a7f9c5-6ebe-4320-b86a-e92697a15efa")

STRICT_CINEMATOGRAPHY = True
AUTO_FIRST_FRAME = True
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = "natural"
TRIM_DEAD_AIR = True

SCENE_BIBLE = {
    "antique_appraisal_hall": {
        "name": "明德堂中式实木古玩鉴宝厅",
        "path": ASSETS_DIR / "scene_antique_appraisal_hall.jpg",
        "description": (
            "Authentic upscale Beijing private Chinese antique appraisal hall interior, "
            "a long dark walnut wood appraisal table draped with matte deep forest-green velvet runner in the center, "
            "a neat stack of white paper debt contract documents and a wooden red-ink seal box resting cleanly on the velvet table, "
            "tall carved dark rosewood bogu display shelves in the softly out-of-focus background displaying antique blue-and-white porcelain vases and celadon bowls, "
            "warm plaster walls with traditional dark-wood lattice screens and subtle brushed-brass ceiling track spotlights"
        ),
        "lighting": "warm 4400K focused gallery overhead spotlight over the walnut appraisal table with soft natural warm-amber shadow falloff and clean matte skin exposure",
        "weather": "calm quiet upscale indoor private antique gallery atmosphere",
        "view": "wide",
    },
}

PROP_BIBLE = {
    "prop_celadon_vase": {
        "name": "宋官窑粉青釉开片梅瓶",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_celadon_vase.jpg",
        "description": (
            "authentic Northern Song Dynasty Guan ware pale celadon-green glazed porcelain plum vase (Meiping), "
            "32cm tall graceful high-shouldered silhouette with narrow mouth, subtle fine ice-crackle glaze pattern across muted jade-grey glaze, "
            "unpolished dark iron-brown clay foot rim at the base"
        ),
    },
    "prop_uv_torch": {
        "name": "黄铜黑漆强光紫光鉴宝手电",
        "category": "tool",
        "path": ASSETS_DIR / "prop_uv_torch.jpg",
        "description": (
            "compact professional antique-appraisal cylindrical matte-black anodized aluminum and brushed-brass UV inspection flashlight (13cm long) "
            "with knurled metal grip, brass tail click switch and deep violet optical quartz lens"
        ),
    },
}

LOOK_SHEN = (
    "32-year-old composed sharp-eyed mainland Chinese male master antique restorer Shen Yan, "
    "natural Han Chinese bone structure, clean short dark hair, calm perceptive gaze, dry natural matte skin with realistic subtle pores, "
    "wearing understated tailored matte charcoal-grey linen mandarin-collar shirt with cuffs neatly rolled once"
)
LOOK_LU = (
    "46-year-old shrewd wealthy mainland Chinese antique auction tycoon Lu Chenghao, "
    "neatly slicked-back dark hair with faint grey at temples, thin gold-rimmed rectangular glasses, realistic mature facial lines and natural matte skin, "
    "wearing tailored deep navy wool suit jacket over crisp dark charcoal dress shirt"
)
LOOK_GU = (
    "27-year-old poised resilient mainland Chinese antique-family heiress Gu Qinghuan, "
    "authentic natural Han Chinese facial features with zero influencer filter, dark hair tied cleanly in a low bun, dignified composed eyes, natural matte skin, "
    "wearing crisp ivory-white silk mandarin-collar modern Chinese blouse"
)

WARDROBE_PLAN = {
    "shen": {
        "character_desc": "32-year-old composed mainland Chinese master antique appraiser Shen Yan",
        "outfit_desc": "understated matte charcoal-grey linen mandarin-collar Chinese shirt, neat minimal wrist watch",
        "scene_lighting": "warm 4400K private Chinese antique gallery overhead lighting with soft amber background shelves, clean legible dry matte skin",
    },
    "lu": {
        "character_desc": "46-year-old shrewd mainland Chinese wealthy auction boss Lu Chenghao with thin gold-rimmed glasses",
        "outfit_desc": "tailored deep navy wool business suit jacket over dark charcoal collared shirt, subtle jade thumb ring",
        "scene_lighting": "warm 4400K private Chinese antique gallery lighting with dark wood bogu shelves behind, realistic mature matte skin texture",
        "harmonize_anchor": "shen",
    },
    "gu": {
        "character_desc": "27-year-old dignified resilient mainland Chinese heiress Gu Qinghuan",
        "outfit_desc": "crisp ivory-white silk mandarin-collar modern Chinese blouse, subtle pearl ear studs",
        "scene_lighting": "warm 4400K private Chinese antique gallery lighting, natural warm-neutral skin tones, dry natural matte skin",
        "harmonize_anchor": "shen",
    },
}

REF_FILES = {
    "shen": ASSETS_DIR / "char_shen.jpg",
    "lu": ASSETS_DIR / "char_lu.jpg",
    "gu": ASSETS_DIR / "char_gu.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}

CHARACTERS_META = [
    {"name": "沈砚", "look": LOOK_SHEN, "voice": "zh-CN-YunxiNeural"},
    {"name": "陆承豪", "look": LOOK_LU, "voice": "zh-CN-YunjianNeural"},
    {"name": "顾清欢", "look": LOOK_GU, "voice": "zh-CN-XiaoxiaoNeural"},
]

STYLE_JADE_APPRAISAL = (
    "High-budget contemporary Chinese prestige cinema drama cinematography (ARRI Alexa 35, natural 35mm filmic texture, realistic practical warm gallery spotlighting), "
    "inside an authentic upscale private Chinese antique appraisal hall with a dark walnut table, deep forest-green velvet runner, carved rosewood porcelain display shelves in soft bokeh "
    "(100% authentic natural dry-matte human skin with realistic pores and subtle restrained real-actor micro-expressions, zero AI plastic smoothness and zero theatrical over-acting)"
)

VOICE_SPECS = {
    "shen": "deep, calm, relaxed yet quietly commanding 32-year-old mainland Chinese male voice speaking crisp standard Mainland Mandarin with natural understated cadence, zero regional accent",
    "lu": "smooth, condescending, quietly intimidating 46-year-old mainland Chinese businessman male voice speaking standard Mainland Mandarin, shifting from dry mockery to flustered tense sharpness, zero regional accent",
    "gu": "clear, poised, heartfelt 27-year-old mainland Chinese female voice speaking natural standard Mainland Mandarin with quiet resolve and genuine warm awe, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 99401, "speaker": "", "refs": [], "prop_refs": ["prop_celadon_vase"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 89, "duration": 3.7,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "三人同厅对峙",
        "line": "",
        "overlay": "顾家祖传官窑被判赝品，三千万抵债只剩三分钟",
        "first_frame_prompt": (
            "28mm wide low-angle cinema establishing shot inside an upscale Chinese antique appraisal hall: "
            "a pale celadon-green Song porcelain plum vase stands centered on a dark walnut table draped with forest-green velvet beside white debt contracts; "
            "arrogant older man in navy suit leans forward smugly on the right, anxious young woman in ivory silk blouse stands defensively by the vase on the left, "
            "while calm young master in charcoal mandarin-collar linen shirt steps decisively into the foreground from the carved wooden doorway"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE ESTABLISHING SHOT with ZERO jump cuts, ZERO angle changes, and ZERO close-up cutaways: "
            "the camera glides smoothly and steadily forward along the center of the dark walnut appraisal table while keeping all three figures and the pale celadon porcelain plum vase continuously inside the wide room frame — "
            "the man in the charcoal linen shirt on the left takes two calm deliberate steps forward along the table, the woman in white silk turns anxiously beside the celadon vase, "
            "and the seated businessman in the navy suit on the right leans forward tapping the table smugly under warm antique gallery spotlights."
        ),
        "sound": "Quiet refined gallery ambience, steady calm footsteps across polished dark wood floor and the subtle rustle of thick contract paper.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 99502, "speaker": "lu", "refs": ["lu"], "prop_refs": ["prop_celadon_vase"],
        "arcface_ref": "lu", "min_id": 0.65, "extract_anchor": "lu", "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "深藏青西装与金丝眼镜",
        "line": "顾小姐，这破瓶子是赝品，按手印吧！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm wood-paneled Chinese antique appraisal hall: "
            "shrewd 46-year-old businessman Lu Chenghao in navy wool suit and thin gold-rimmed glasses SEATED comfortably at the walnut table, "
            "framed strictly from mid-chest up with the soft dark wooden lattice screen and bogu porcelain shelves behind him, "
            "looking slightly off-screen left with a restrained, dry, subtly patronizing half-smile — calm composed expression, zero wide grin, zero exaggerated scowl"
        ),
        "ref_desc": f"<Picture 1> is Lu Chenghao ({LOOK_LU}).",
        "action": (
            "Locked 85mm chest-up cinema close-up maintaining the EXACT same chest-up framing from start to finish with ZERO zoom jumps: "
            "seated Lu Chenghao (<Picture 1>) looks off-screen left with quiet dry arrogance, gives a brief casual glance downward toward the table and blinks naturally before lifting his eyes back with a subtle condescending tilt of his chin as he speaks calmly and coldly — "
            "restrained realistic businessman acting, subtle corner-of-mouth smirk, zero cartoonish grinning and zero sudden angry grimace."
        ),
        "tone": "smooth, unhurried, quietly condescending wealthy bully cadence",
        "sound": "Quiet refined antique room ambience, soft calm vocal presence.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 99503, "speaker": "gu", "refs": ["gu"], "prop_refs": ["prop_celadon_vase"],
        "arcface_ref": "gu", "min_id": 0.65, "extract_anchor": "gu", "length": 113, "duration": 4.7,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "素白真丝中式立领衬衣",
        "line": "这瓶是我爷爷传下来的，绝不是假货！",
        "first_frame_prompt": (
            "Clean 50mm chest-up cinema medium-closeup inside the Chinese antique appraisal hall (NO foreground shoulder blocking the frame): "
            "dignified young woman Gu Qinghuan in crisp ivory silk mandarin-collar blouse standing upright beside the pale celadon porcelain plum vase on the dark walnut table, "
            "softly blurred carved rosewood bogu porcelain shelves behind her, looking firmly off-screen right with restrained calm determination, "
            "clear steady eyes, relaxed natural brows (ZERO pinched sad eyebrows, ZERO crying face)"
        ),
        "ref_desc": f"<Picture 1> is Gu Qinghuan ({LOOK_GU}); <Picture 2> is the exact pale celadon plum vase.",
        "action": (
            "Steady 50mm medium-closeup maintaining the exact same framing with ZERO camera cuts: "
            "Gu Qinghuan (<Picture 1>) keeps one steady hand lightly beside the pale celadon plum vase (<Picture 2>), inhales quietly, blinks naturally and lifts her chin slightly with quiet dignified conviction as she looks off-screen right and firmly refutes him — "
            "restrained sincere prestige-drama performance, natural soft brows and realistic mouth articulation, strictly zero weeping or exaggerated furrowed eyebrows."
        ),
        "tone": "clear, steady, quietly firm and dignified with subtle emotional restraint",
        "sound": "Hushed wood-paneled gallery ambience, clear grounded Mandarin dialogue.",
        "emotion": "tension",
    },
    {
        "idx": 4, "seed": 99504, "speaker": "shen", "refs": ["shen"], "prop_refs": ["prop_celadon_vase", "prop_uv_torch"],
        "arcface_ref": "shen", "min_id": 0.66, "extract_anchor": "shen", "length": 109, "duration": 4.5,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "深炭灰亚麻立领衬衫",
        "line": "陆总，你把真瓶调包了，也敢签字？",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot inside the Chinese antique appraisal hall: "
            "composed Master Shen Yan in matte charcoal linen mandarin-collar shirt standing calmly at the left side of the dark walnut table beside the pale celadon plum vase, "
            "one relaxed hand resting lightly near the white paper contract while his other hand holds the compact matte-black brass UV inspection flashlight casually lowered at waist height (turned OFF), "
            "carved rosewood bogu shelves softly blurred behind him, looking off-screen right with calm relaxed poise and natural eyes"
        ),
        "ref_desc": (
            f"<Picture 1> is Master Shen Yan ({LOOK_SHEN}); <Picture 2> is the exact celadon plum vase; "
            f"<Picture 3> is the compact matte-black brass UV flashlight."
        ),
        "action": (
            "Steady 50mm medium shot with gentle natural camera breathing and ZERO jump cuts: "
            "Shen Yan (<Picture 1>) briefly glances down at the pale celadon plum vase (<Picture 2>) with a relaxed natural blink, "
            "then raises his calm knowing eyes off-screen right toward Lu Chenghao while casually lifting the switched-off brass UV flashlight (<Picture 3>) slightly in one hand as he speaks with effortless quiet irony — "
            "natural relaxed posture, genuine blinking and subtle confident poise."
        ),
        "tone": "calm, unhurried, subtly amused quiet authority",
        "sound": "Quiet refined wood-hall room tone, crisp calm Mandarin voice.",
        "emotion": "twist",
    },
    {
        "idx": 5, "seed": 99505, "speaker": "", "refs": [], "prop_refs": ["prop_celadon_vase", "prop_uv_torch"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 57, "duration": 2.38,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "单手稳握紫光鉴宝手电",
        "line": "",
        "overlay": "365纳米紫光一照，现代荧光胶修补线瞬间现形",
        "must_show_events": [
            "a single steady hand aiming the compact black-and-brass UV flashlight beam along the base of the pale celadon porcelain vase, illuminating a clear glowing electric-blue fluorescent repair seam with zero second hand and zero human face"
        ],
        "first_frame_prompt": (
            "Ultra-clean 100mm locked macro cinema insert shot on the dark forest-green velvet runner of the walnut table: "
            "ONLY ONE steady male right hand enters cleanly from the left holding the compact matte-black and brushed-brass cylindrical UV inspection flashlight aimed tightly at the lower foot rim of the pale celadon Song plum vase — "
            "STRICTLY NO second hand anywhere in the frame; a clean soft violet UV light beam illuminates a sharp thin glowing electric-blue fluorescent glue repair seam right along the bottom glaze rim"
        ),
        "ref_desc": (
            "<Picture 1> is the exact pale celadon porcelain plum vase base; "
            "<Picture 2> is the exact matte-black and brass UV inspection flashlight."
        ),
        "action": (
            "Locked-off 100mm static macro insert shot on the dark forest-green velvet table with ZERO camera cuts and ONLY ONE steady hand in frame: "
            "the single hand smoothly glides the brass-and-black UV flashlight (<Picture 2>) a few centimeters horizontally along the foot rim of the pale celadon plum vase (<Picture 1>), "
            "the violet UV beam sweeping smoothly across the crackled glaze and steadily illuminating the unmistakable glowing electric-blue fluorescent glue repair line along the base."
        ),
        "sound": "Subtle quiet metallic click and hushed gallery silence.",
        "emotion": "reveal",
    },
    {
        "idx": 6, "seed": 99506, "speaker": "shen", "refs": ["shen"],
        "arcface_ref": "shen", "use_anchor": "shen", "min_id": 0.68, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "深炭灰亚麻立领衬衫",
        "line": "底足荧光胶还没干，这是你刚换的假瓶！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up inside the warm Chinese antique appraisal hall: "
            "composed Master Shen Yan in matte charcoal linen mandarin-collar shirt framed cleanly from chest up (hands resting naturally below frame, NO flashlight held up near his chest), "
            "softly blurred carved rosewood bogu porcelain shelves in the warm background, "
            "looking calmly off-screen right with quiet penetrating composure and relaxed natural brows"
        ),
        "ref_desc": f"<Picture 1> is Master Shen Yan ({LOOK_SHEN}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing from frame 1 to final frame with ZERO zoom jumps and ZERO props near his face: "
            "Shen Yan (<Picture 1>) pauses a fraction of a second with a calm natural blink, subtly lifts his gaze off-screen right and delivers his verdict in an unhurried, quietly devastating tone with slight composed head cadence — "
            "authentic restrained film acting, natural eye blinks and relaxed jaw, zero staring and zero shouting."
        ),
        "tone": "quiet, crisp, effortlessly authoritative and understated",
        "sound": "Dead silent antique hall ambience, clear resonant Mandarin speech.",
        "emotion": "climax",
    },
    {
        "idx": 7, "seed": 99507, "speaker": "lu", "refs": ["lu"],
        "arcface_ref": "lu", "use_anchor": "lu", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "深藏青西装与金丝眼镜",
        "line": "胡说八道！你算什么东西，滚出去！",
        "first_frame_prompt": (
            "Locked 85mm slight high-angle chest-up cinema close-up inside the Chinese antique appraisal hall: "
            "businessman Lu Chenghao in navy suit and gold-rimmed glasses SEATED upright in his wooden chair, framed strictly from chest up matching exact close-up scale, "
            "softly blurred wooden lattice and bogu porcelain shelves behind him, smug composure suddenly cracked into tense uneasy defensiveness, "
            "eyes darting nervously off-screen left with tightened jaw (subtle realistic flustered anger, NOT cartoonish screaming)"
        ),
        "ref_desc": f"<Picture 1> is Lu Chenghao ({LOOK_LU}).",
        "action": (
            "Locked 85mm slight high-angle chest-up close-up holding the exact same framing throughout with ZERO jump cuts: "
            "seated Lu Chenghao (<Picture 1>) visibly stiffens as his smile vanishes, blinks quickly in guilty panic, swallows tight and snaps off-screen left with terse tense hostility through clenched tension — "
            "grounded realistic guilty defensiveness, natural blinks and subtle shoulder recoil, strictly zero theatrical wide-mouthed screaming."
        ),
        "tone": "tense, clipped, flustered defensive sharpness masking sudden panic",
        "sound": "Subtle tense wooden chair creak in the quiet hall, clipped defensive Mandarin.",
        "emotion": "twist",
    },
    {
        "idx": 8, "seed": 99508, "speaker": "gu", "refs": ["gu"],
        "arcface_ref": "gu", "use_anchor": "gu", "min_id": 0.65, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "素白真丝中式立领衬衣",
        "line": "您……您是故宫隐退的沈砚大师？！",
        "first_frame_prompt": (
            "Clean locked 85mm chest-up cinema close-up inside the Chinese antique appraisal hall (NO foreground shoulder, NO paintings on wall): "
            "Gu Qinghuan in crisp ivory silk mandarin-collar blouse framed strictly from chest up against the softly blurred dark carved rosewood bogu porcelain shelves of the exact same room, "
            "looking slightly off-screen left toward Shen Yan with sudden bright wide-eyed awe and delighted relief — "
            "relaxed lifted brows, warm sparkling eyes, gentle genuine amazement (ZERO sad eyebrows, ZERO frowning)"
        ),
        "ref_desc": f"<Picture 1> is Gu Qinghuan ({LOOK_GU}).",
        "action": (
            "Locked 85mm chest-up close-up holding the exact same clean single-person framing and dark bogu-shelf background with ZERO camera cuts and ZERO foreground obstruction: "
            "Gu Qinghuan (<Picture 1>) pauses in genuine stunned realization, blinks softly as her eyes brighten with unmistakable delight and deep reverence, "
            "parts her lips gently with a soft intake of breath and asks her awestruck question toward off-screen left — "
            "warm, luminous, natural emotional relief and admiration, strictly zero sad furrowed brows and zero distorted mouth."
        ),
        "tone": "soft, breathless, genuinely amazed and warmly reverent",
        "sound": "Gentle quiet intake of breath in the calm wood-paneled antique hall.",
        "emotion": "reveal",
    },
    {
        "idx": 9, "seed": 99509, "speaker": "", "refs": [], "keyframe_refs": ["shen", "gu", "lu"], "prop_refs": ["prop_celadon_vase"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 97, "duration": 4.0,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "antique_appraisal_hall", "location": "明德堂实木古玩鉴宝厅", "outfit": "三人同厅反转定格",
        "line": "",
        "outro": "第一集完 · 一灯照假，谁敢造次",
        "first_frame_prompt": (
            "28mm wide low-angle cinema closing shot inside the exact same upscale Chinese antique appraisal hall matching Shot 1's spatial layout: "
            "on the left side of the dark walnut table beside the pale celadon plum vase stands composed Master Shen Yan in charcoal linen shirt with hands calmly behind his back; "
            "right beside him on the left stands Gu Qinghuan in ivory silk blouse looking at him with a warm relieved smile; "
            "on the right side of the table, defeated Lu Chenghao in navy suit REMAINS SEATED slumped silently in his wooden chair with head bowed and pale tense face under the warm gallery spotlights and carved rosewood bogu shelves"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CLOSING SHOT slowly and gently pulling back along the center of the dark walnut table with ZERO camera cuts, ZERO orbiting swings, and ZERO posture teleporting: "
            "Shen Yan stands calm and tall on the left beside the celadon plum vase, Gu Qinghuan looks toward him with quiet grateful relief, "
            "and Lu Chenghao remains seated slumped and defeated in his wooden chair on the right side of the table as warm gallery light settles across the peaceful wood-paneled antique hall."
        ),
        "sound": "Peaceful resonant upscale Chinese antique hall ambience fading smoothly.",
        "emotion": "heal",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_JADE_APPRAISAL,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / "score_jade_appraisal_ep01.mp3"
BGM_PROMPT = (
    "Prestige modern Chinese luxury thriller and antique appraisal drama cinema score, "
    "subtle refined plucked guzheng and tense pizzicato cello building sharp psychological suspense inside a quiet Beijing antique hall, "
    "dropping into a breathless crisp silence at the UV light reveal, "
    "then swelling into a sleek noble triumphant modern orchestral and Chinese erhu/guzheng theme of quiet mastery and reversal; "
    "purely instrumental, no vocals, generous midrange headroom for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 4
MOTION_STRIP_SPEAKER = "shen"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
