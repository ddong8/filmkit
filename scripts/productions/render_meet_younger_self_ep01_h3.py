#!/usr/bin/env python3
"""《巷口夕阳：遇见十岁的自己》(meet_younger_self_ep01) —— 治愈催泪爆款微短剧。

全链路贯彻电影级自然实拍与无缝连戏标准：
1. 开拍前 0-GPU 执行 v3.7.0 五维剧本审定；
2. 单一场景母图圣经（SCENE_BIBLE）：2004 年秋末暖阳下的中国老城小区巷口小卖部石阶，全集光色、砖墙、铁邮筒、木门与夕阳色温 100% 统一；
3. 跨越二十年眉眼神似的两位本土主角：32 岁疲惫温柔的上班族陈默 + 10 岁穿蓝白宽大旧校服的小陈默（绝不网红脸、零磨皮）；
4. 全部 8 镜首帧即终景（Frame-1 = Shot-Scale Lock），镜 1/4/8 走纯净 FL2VA 零跳切推拉与跨时空递冰棍微距触碰，全员克制收着演的自然实拍微表情 + 温暖吉他钢琴治愈原声。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = "meet_younger_self"
PROJECT_NAME = "遇见小时候的自己"
EPISODE_SLUG = "ep01"
EPISODE_NUM = 1
ASPECT = "vertical"
FILM_SLUG = "meet_younger_self_ep01"
FILM_TITLE = "巷口夕阳：遇见十岁的自己"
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

# 场景母图圣经（SCENE_BIBLE）：纯无人 2000 年代中国老城小区巷口小卖部暖阳石阶
SCENE_BIBLE = {
    "old_alley_corner_sunset": {
        "name": "老城巷口夕阳小卖部石阶",
        "path": ASSETS_DIR / "scene_old_alley_corner_sunset.jpg",
        "description": (
            "Authentic nostalgic mainland Chinese old residential neighborhood alley corner at golden autumn sunset, "
            "weathered grey-red brick courtyard wall with a faded traditional neighborhood corner shop wooden storefront, "
            "two worn concrete stone steps outside the shop, a classic vintage dark-green Chinese metal mailbox mounted beside the doorway, "
            "an old parked black steel commuter bicycle leaning quietly against the brick wall, "
            "warm late-afternoon amber sunlight slanting diagonally down the quiet tree-lined Chinese alleyway with soft golden dust motes and long peaceful shadows"
        ),
        "lighting": "warm natural golden-hour 3800K slanting autumn sunset rim light balanced with soft warm open-sky fill on faces, nostalgic realistic 35mm cinema tone",
        "weather": "clear crisp late-autumn golden hour with gentle warm breeze",
        "view": "wide",
    },
}

# 核心刚体情感道具圣经（PROP_BIBLE）：童年老冰棍
PROP_BIBLE = {
    "prop_popsicle": {
        "name": "复古包装童年奶油老冰棍",
        "category": "artifact",
        "path": ASSETS_DIR / "prop_popsicle.jpg",
        "description": (
            "authentic classic nostalgic Chinese creamy milk popsicle on a flat wooden stick partially unwrapped from a simple matte pale-blue and white translucent paper wrapper with tiny frosty condensation droplets, zero readable brand logos"
        ),
    },
}

LOOK_ADULT = (
    "32-year-old ordinary warm-hearted mainland Chinese office worker Chen Mo, "
    "authentic everyday Han Chinese facial features with gentle single-lid/inner-double-lid eyes and subtle kind jawline, natural slightly tired short dark hair, dry natural matte skin with realistic pores and faint workday fatigue, "
    "wearing a lived-in matte charcoal-grey cotton commuter jacket over a soft off-white crewneck T-shirt and a worn black canvas backpack strap"
)
LOOK_KID = (
    "10-year-old bright genuine mainland Chinese elementary school boy Little Chen Mo (the exact 10-year-old younger self of the 32-year-old man, sharing the same clear honest eyes, gentle nose and warm smile), "
    "tidy short natural dark boy haircut, healthy sun-kissed dry natural matte child skin with zero beauty filter, "
    "wearing a slightly oversized nostalgic mainland Chinese blue-and-white zip-up school tracksuit jacket and weathered navy canvas school backpack straps"
)

WARDROBE_PLAN = {
    "adult": {
        "character_desc": "32-year-old ordinary gentle mainland Chinese man Chen Mo",
        "outfit_desc": "lived-in matte charcoal-grey cotton commuter jacket over off-white crewneck T-shirt with black backpack strap",
        "scene_lighting": "warm golden-hour autumn sunset along a quiet old Chinese brick alleyway, soft warm amber rim light and clean natural matte skin",
    },
    "kid": {
        "character_desc": "10-year-old cheerful honest mainland Chinese boy Little Chen Mo who strongly resembles a younger version of Chen Mo",
        "outfit_desc": "slightly oversized classic Chinese blue-and-white cotton school tracksuit uniform jacket with navy schoolbag straps",
        "scene_lighting": "warm golden-hour autumn sunset in the exact same old Chinese brick alleyway, warm amber rim light and realistic natural child matte skin",
        "harmonize_anchor": "adult",
    },
}

REF_FILES = {
    "adult": ASSETS_DIR / "char_adult.jpg",
    "kid": ASSETS_DIR / "char_kid.jpg",
}

INITIAL_ANCHORS: dict[str, Path] = {}

CHARACTERS_META = [
    {"name": "陈默", "look": LOOK_ADULT, "voice": "zh-CN-YunxiNeural"},
    {"name": "小陈默", "look": LOOK_KID, "voice": "zh-CN-XiaoshuangNeural"},
]

STYLE_MEET_SELF = (
    "Intimate nostalgic contemporary Chinese prestige cinema drama cinematography (ARRI Alexa 35, natural 35mm organic film texture, authentic late-autumn golden hour sunlight), "
    "at an authentic quiet mainland Chinese old neighborhood brick alley corner with worn concrete steps, vintage corner shop wooden door, green mailbox and parked black bicycle bathed in warm sunset glow "
    "(100% authentic natural dry-matte everyday Chinese human skin with realistic pores and subtle restrained real-human micro-expressions, zero AI plastic smoothness and zero melodramatic over-acting)"
)

VOICE_SPECS = {
    "adult": "warm, gentle, slightly weary yet deeply tender 32-year-old mainland Chinese male voice speaking soft natural standard Mainland Mandarin, restrained emotion with quiet comforting warmth, zero regional accent",
    "kid": "bright, clear, innocent, lively 10-year-old mainland Chinese elementary school boy voice speaking crisp playful standard Mainland Mandarin with genuine childlike warmth, zero regional accent",
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 88101, "speaker": "", "refs": [], "keyframe_refs": ["adult", "kid"], "prop_refs": ["prop_popsicle"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 89, "duration": 3.7,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_in", "eyeline": "off_right",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "暮色老巷跨时空相遇",
        "line": "",
        "overlay": "加班崩溃那晚，我走回老家巷口，撞见了十岁的自己",
        "first_frame_prompt": (
            "28mm wide low-angle nostalgic cinema establishing shot at the old mainland Chinese brick alley corner bathed in warm golden autumn sunset: "
            "on the left worn concrete steps outside the faded neighborhood shop sits 32-year-old Chen Mo in charcoal jacket with his black backpack resting beside him, head bowed quietly looking down in silent exhaustion; "
            "walking cheerfully from the right side of the sunlit alley toward him is 10-year-old Little Chen Mo in slightly oversized blue-and-white Chinese school uniform tracksuit and schoolbag, holding two frosty pale-blue wrapped popsicles"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE ESTABLISHING SHOT with ZERO jump cuts and ZERO angle changes: "
            "the camera glides gently and steadily forward along the golden sunlit Chinese brick alley as the seated tired 32-year-old man on the left stone steps breathes quietly with bowed head, "
            "while the 10-year-old boy in blue-and-white school uniform walks naturally over from the right clutching two classic popsicles in the warm glowing dusk."
        ),
        "sound": "Warm nostalgic late-afternoon neighborhood ambience, distant gentle bicycle bell, soft breeze rustling leaves and light sneakers stepping on stone alley.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 88102, "speaker": "kid", "refs": ["kid"], "prop_refs": ["prop_popsicle"],
        "arcface_ref": "kid", "min_id": 0.65, "extract_anchor": "kid", "length": 109, "duration": 4.5,
        "shot_scale": "medium", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "蓝白旧校服与老冰棍",
        "line": "叔叔，你怎么啦？这根老冰棍请你吃！",
        "first_frame_prompt": (
            "Steady 50mm waist-up cinema medium shot bathed in warm golden sunset in the old Chinese brick alley: "
            "10-year-old Little Chen Mo in blue-and-white Chinese school tracksuit and navy schoolbag straps standing naturally against the warm brick wall and vintage green mailbox in soft bokeh, "
            "holding up one frosty pale-blue wrapped classic popsicle kindly toward off-screen left with bright innocent curious eyes and a sweet natural childlike smile"
        ),
        "ref_desc": f"<Picture 1> is 10-year-old Little Chen Mo ({LOOK_KID}); <Picture 2> is the classic pale-blue wrapped popsicle.",
        "action": (
            "Steady 50mm medium shot holding exact framing from frame 1 to final frame with ZERO zoom jumps: "
            "10-year-old Little Chen Mo (<Picture 1>) tilts his head gently with pure childlike concern, blinks naturally and extends the pale-blue wrapped popsicle (<Picture 2>) slightly forward toward off-screen left with an earnest warm smile as he speaks brightly."
        ),
        "tone": "innocent, warm, curious and sweet natural childlike kindness",
        "sound": "Peaceful golden-hour alley breeze, clear bright child voice.",
        "emotion": "setup",
    },
    {
        "idx": 3, "seed": 88103, "speaker": "adult", "refs": ["adult"],
        "arcface_ref": "adult", "min_id": 0.66, "extract_anchor": "adult", "length": 101, "duration": 4.2,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "深炭灰通勤外套",
        "line": "你……你是十岁的陈默？",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up bathed in warm golden autumn sunset outside the old Chinese corner shop: "
            "seated 32-year-old Chen Mo in charcoal commuter jacket framed strictly from chest up against the softly blurred brick wall and wooden shop doorway, "
            "looking up slightly toward off-screen right with quiet stunned recognition and softened eyes — natural realistic expression, zero dramatic grimace"
        ),
        "ref_desc": f"<Picture 1> is 32-year-old Chen Mo ({LOOK_ADULT}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "32-year-old Chen Mo (<Picture 1>) gazes upward off-screen right in quiet disbelief, blinks slowly as exhaustion melts into gentle awe, "
            "inhales softly and asks in a hushed trembling whisper — restrained genuine prestige-drama acting with living eyes."
        ),
        "tone": "hushed, gently stunned, tender disbelief",
        "sound": "Hushed nostalgic dusk breeze, soft intimate Mandarin whisper.",
        "emotion": "twist",
    },
    {
        "idx": 4, "seed": 88204, "speaker": "", "refs": [], "prop_refs": [],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 49, "duration": 2.04,
        "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static", "eyeline": "at_prop",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "跨越二十年递冰棍微距",
        "line": "",
        "overlay": "十岁的自己，递来一颗没被生活磨平的糖",
        "must_show_events": [
            "a small child's hand in blue-and-white sleeve gently releasing the pale-blue wrapped popsicle into an adult man's weathered open palm in warm golden sunset light with strictly zero camera cut and zero human face"
        ],
        "first_frame_prompt": (
            "Poetic 100mm locked macro cinema insert shot bathed in warm amber sunset light above the worn concrete steps: "
            "a 10-year-old child's small hand emerging from a blue-and-white school uniform sleeve on the right gently placing the frosty pale-blue wrapped classic popsicle into the open weathered palm of a 32-year-old man's hand emerging from a charcoal jacket cuff on the left, "
            "golden sunset rim light catching frosty condensation on the wrapper, strictly zero human faces visible"
        ),
        "ref_desc": "",
        "action": (
            "STRICTLY STATIC TRIPOD-LOCKED 100mm MACRO HANDS-ONLY CLOSE-UP FROM FIRST FRAME TO FINAL FRAME — ZERO camera cut, ZERO zoom out, ZERO human faces ever enter frame: "
            "holding exact macro framing over the warm sunlit stone steps, the child's small hand gently releases the pale-blue wrapped popsicle into the adult man's open weathered palm as the adult fingers slowly and tenderly close around the cool paper wrapper."
        ),
        "sound": "Soft crisp crinkle of translucent popsicle paper wrapper in warm quiet evening breeze.",
        "emotion": "reveal",
    },
    {
        "idx": 5, "seed": 88105, "speaker": "kid", "refs": ["kid"], "prop_refs": ["prop_popsicle"],
        "arcface_ref": "kid", "use_anchor": "kid", "min_id": 0.65, "length": 109, "duration": 4.5,
        "shot_scale": "medium", "camera_angle": "low_angle", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "蓝白旧校服与深蓝书包",
        "line": "你怎么知道我名字？长大了好玩吗？",
        "first_frame_prompt": (
            "Locked 50mm slight low-angle chest-up cinema medium-closeup (from the seated adult's eye level looking slightly up at the standing boy) in warm golden sunset in the old Chinese brick alley: "
            "10-year-old Little Chen Mo STILL STANDING wearing his blue-and-white school tracksuit AND dark navy schoolbag straps on both shoulders against the warmly sunlit brick wall and vintage green mailbox in soft bokeh, "
            "holding his own popsicle lightly near his chest while looking down slightly off-screen left with sparkling curious eyes and pure innocent hope"
        ),
        "ref_desc": f"<Picture 1> is 10-year-old Little Chen Mo ({LOOK_KID}).",
        "action": (
            "Locked 50mm slight low-angle medium-closeup maintaining exact standing framing throughout with ZERO zoom jumps: "
            "standing Little Chen Mo (<Picture 1>) in his schoolbag blinks in playful surprise, tilts his head slightly with bright innocent curiosity and eagerly asks down toward off-screen left with a pure hopeful smile — "
            "completely natural lively child expression, zero stiffness."
        ),
        "tone": "bright, curious, earnestly hopeful and innocent childlike wonder",
        "sound": "Warm quiet sunset alley breeze, crisp earnest child voice.",
        "emotion": "tension",
    },
    {
        "idx": 6, "seed": 88206, "speaker": "adult", "refs": ["adult"], "prop_refs": [],
        "arcface_ref": "adult", "use_anchor": "adult", "min_id": 0.66, "length": 109, "duration": 4.5,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_right",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "深炭灰通勤外套",
        "line": "挺好玩的，别怕，你以后很了不起。",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up in rich golden autumn sunset light outside the old Chinese corner shop: "
            "32-year-old Chen Mo in charcoal jacket framed cleanly from chest up against the warm blurred brick wall, "
            "eyes faintly glistening with quiet held-back warmth while his face softens into a genuinely tender, reassuring, peaceful smile toward off-screen right — "
            "deeply restrained human warmth, relaxed soft brows (STRICTLY ZERO heavy crying, ZERO wrinkled grimace)"
        ),
        "ref_desc": f"<Picture 1> is 32-year-old Chen Mo ({LOOK_ADULT}).",
        "action": (
            "STRICTLY TRIPOD-LOCKED 85mm CHEST-UP CLOSE-UP MATCHING FRAME 1 DISTANCE IDENTICALLY — ZERO zoom-in, ZERO framing jump, ZERO cut to extreme face close-up: "
            "32-year-old Chen Mo (<Picture 1>) pauses a tender heartbeat holding the popsicle gently at chest level, blinks softly as quiet warmth glistens in his eyes, "
            "and softens into a genuinely reassuring, affectionate smile with a subtle encouraging nod toward off-screen right as he speaks softly — "
            "heart-melting restrained cinema acting, natural gentle smile and soft breathing, zero theatrical crying."
        ),
        "tone": "deeply gentle, warm, softly reassuring with quiet held-back tenderness",
        "sound": "Peaceful golden sunset stillness, warm intimate reassuring Mandarin voice.",
        "emotion": "climax",
    },
    {
        "idx": 7, "seed": 88107, "speaker": "kid", "refs": ["kid"],
        "arcface_ref": "kid", "use_anchor": "kid", "min_id": 0.65, "length": 105, "duration": 4.4,
        "shot_scale": "closeup", "camera_angle": "eye_level", "camera_move": "static", "eyeline": "off_left",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "蓝白旧校服",
        "line": "那说好了哦，我先回家写作业啦！",
        "first_frame_prompt": (
            "Locked 85mm chest-up cinema close-up in warm golden autumn sunset in the old Chinese alley: "
            "10-year-old Little Chen Mo in blue-and-white school tracksuit framed cleanly from chest up against the sunlit brick wall and vintage green mailbox in bokeh, "
            "beaming with a radiant carefree joyful childhood smile looking off-screen left"
        ),
        "ref_desc": f"<Picture 1> is 10-year-old Little Chen Mo ({LOOK_KID}).",
        "action": (
            "Locked 85mm chest-up close-up holding exact framing throughout with ZERO jump cuts: "
            "Little Chen Mo (<Picture 1>) lights up with a radiant happy smile, nods enthusiastically once and gives a quick cheerful little wave toward off-screen left as he speaks lightly and happily."
        ),
        "tone": "cheerful, relieved, radiant carefree childhood joy",
        "sound": "Warm sunset breeze, happy bright child voice and faint happy step.",
        "emotion": "heal",
    },
    {
        "idx": 8, "seed": 88108, "speaker": "", "refs": [], "keyframe_refs": ["adult", "kid"], "prop_refs": ["prop_popsicle"],
        "arcface_ref": "", "no_face": True, "lock_first_last": False, "length": 97, "duration": 4.0,
        "shot_scale": "wide", "camera_angle": "low_angle", "camera_move": "dolly_out", "eyeline": "off_right",
        "scene_id": "old_alley_corner_sunset", "location": "老城巷口夕阳小卖部石阶", "outfit": "夕阳挥别治愈定格",
        "line": "",
        "outro": "全篇完 · 别怕，你已经很了不起了",
        "first_frame_prompt": (
            "28mm wide low-angle nostalgic cinema closing shot at the exact same old mainland Chinese brick alley corner matching Shot 1's layout in rich golden sunset: "
            "on the left worn concrete steps outside the faded corner shop still sits 32-year-old Chen Mo in charcoal jacket, now sitting tall and healed holding the pale-blue wrapped popsicle with a warm peaceful smile; "
            "further down the sunlit brick alley on the right, 10-year-old Little Chen Mo in blue-and-white school uniform and schoolbag jogs cheerfully toward the glowing golden sunset looking back with a small happy wave"
        ),
        "ref_desc": "",
        "action": (
            "STRICT SINGLE CONTINUOUS 28mm WIDE CLOSING SHOT gently pulling back along the sunlit old Chinese brick alley with ZERO jump cuts and ZERO angle flips: "
            "32-year-old Chen Mo remains seated peacefully on the left stone steps holding the classic popsicle with a warm healed smile watching his younger self, "
            "while 10-year-old Little Chen Mo jogs lightly down the right sunlit lane toward the glowing golden-hour horizon waving goodbye."
        ),
        "sound": "Warm evening breeze rustling alley trees, fading joyful footsteps in golden dusk.",
        "emotion": "heal",
    },
]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    return cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_MEET_SELF,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
    )


PERSON_OF: dict[str, str] = {}
BGM_FILE = FILM_DIR / "score_meet_younger_self_ep01.mp3"
BGM_PROMPT = (
    "Deeply touching nostalgic modern Chinese healing cinema score, "
    "warm intimate fingerpicked acoustic guitar and soft tender upright piano opening quietly in a golden autumn dusk, "
    "blooming gently into lush warm strings and delicate nostalgic cello that brings tears of comfort and quiet hope without melodrama; "
    "purely instrumental, no vocals, generous gentle headroom for soft intimate Mandarin dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = 3
MOTION_STRIP_SPEAKER = "adult"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
