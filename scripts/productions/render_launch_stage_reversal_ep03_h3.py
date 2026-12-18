#!/usr/bin/env python3
"""《百亿发布会，她亮出底牌》第 3 集大结局《盛典加冕，恶人终入法网》(launch_stage_reversal_ep03) —— MiniMax-H3 ref2va BF16 4角色全员原声终极完结篇。

承接第 1 集发布会反杀、第 2 集董事会罢免，转场至天枢百亿上市庆功夜盛典大厅：
1. 100% 复用前两集 4 位主角 5200K 哑光对齐定妆照与 4 条原生声纹锚点（沈知意 / 陆承泽 / 苏曼妮 / 陈老总），三集人脸与声线零漂移；
2. 9 镜高燃大结局：陆承泽狗急跳墙以天枢原始数据相要挟 -> 苏曼妮慌忙告密供出陆承泽车库保险柜硬盘求饶 -> 二人当众狗咬狗撕破脸 -> 沈知意从容揭穿半年前早已植入追踪水印 -> 陆承泽彻底崩盘 -> 沈知意一网打尽 -> 陈老总一声令下经侦法务一并带走立案 -> 陈老总与沈知意同框宣布天枢百亿敲钟启航 -> 沈知意盛典星光下灵动金句收尾；
3. 严格遵循 R-STORY-BEFORE-UPSCALE：先出 768P 剧情版 + 验片图确认剧情，再复用热机 G4 一键 1080P 防油超分。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.productions import render_launch_stage_reversal_h3 as ep1

PROJECT_SLUG = "launch_stage_reversal"
PROJECT_NAME = "百亿发布会，她亮出底牌"
EPISODE_SLUG = "ep03"
EPISODE_NUM = 3
FILM_SLUG = "launch_stage_reversal_ep03"
FILM_TITLE = "盛典加冕，恶人终入法网"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = ep1.ARTIFACT_DIR

LEAD_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
LEAD_CLEAN = ASSETS_DIR / "char_lead_clean_portrait.jpg"
LU_IMG = ASSETS_DIR / "char_lu.jpg"
SUMAN_IMG = ASSETS_DIR / "char_suman.jpg"
CHEN_IMG = ASSETS_DIR / "char_chen.jpg"
LEAD_ANCHOR = ASSETS_DIR / "lead_voice_anchor.wav"
LU_ANCHOR = ASSETS_DIR / "lu_voice_anchor.wav"
SUMAN_ANCHOR = ASSETS_DIR / "suman_voice_anchor.wav"
CHEN_ANCHOR = ASSETS_DIR / "chen_voice_anchor.wav"

STYLE_GALA = (
    "High-budget prestige Chinese modern corporate thriller finale cinematography (ARRI Alexa 35, 85mm telephoto prime lens at f/1.8, rich shallow depth of field, eye-level camera), "
    "inside a grand prestige Shanghai night IPO celebration gala hall with deep midnight-navy architectural marble columns, brushed dark champagne-bronze accents, softly blurred distant silver-gold celebration chandelier bokeh, "
    "and formally dressed investors and VIP guests softly defocused in the background "
    "(strictly NO bright white windows behind faces, clean neutral 5200K white-balanced large soft diffused front beauty softbox key lighting on every character's face so ALL characters share the exact same harmonious clean luminous fair East Asian skin tone and color temperature — strictly NO warm yellow/orange tungsten skin cast, "
    "100% dry velvety powder-set matte skin on EVERY character with strictly zero oily shine, zero greasy forehead/cheek reflections, zero sweat, zero plastic smoothing)"
)

LOOK_LEAD = ep1.LOOK_LEAD
LOOK_LU = ep1.LOOK_LU
LOOK_SUMAN = ep1.LOOK_SUMAN
LOOK_CHEN = ep1.LOOK_CHEN
NATURAL_ACTING = ep1.NATURAL_ACTING
VOICE_SPECS = ep1.VOICE_SPECS

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 96101, "speaker": "lu", "refs": ["lu"],
        "arcface_ref": "lu", "min_id": 0.72, "use_anchor": "lu",
        "line": "沈知意！我手里有天枢原始数据，不撤案就玉石俱焚！",
        "overlay": "上市庆功夜，前夫狗急跳墙持底稿要挟",
        "ref_desc": f"<Picture 1> is Lu Chengze ({LOOK_LU}). Strictly preserve 100% of his exact face, swept-back black hair, charcoal-silver suit blazer and dark slate tie.",
        "action": (
            "Explosive tense medium close-up inside the grand midnight-navy Shanghai IPO celebration hall with startled blurred guests turning behind him: "
            "Lu Chengze (<Picture 1>) strides forward aggressively with wild desperate eyes and clenched jaw, pointing a trembling empty hand fiercely toward camera (empty hands, NO props or paper) as he delivers his reckless last-ditch blackmail threat."
        ),
        "tone": "desperate, unhinged, cornered, shouting a reckless suicidal blackmail threat",
        "sound": "Grand gala hall acoustics, sudden alarmed murmurs and hushed gasps from formally dressed guests.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 96102, "speaker": "suman", "refs": ["suman"],
        "arcface_ref": "suman", "min_id": 0.72, "use_anchor": "suman",
        "line": "沈总饶我一次！陆承泽把加密硬盘藏在车库保险柜里！",
        "ref_desc": f"<Picture 1> is Su Manni ({LOOK_SUMAN}). Strictly preserve 100% of her exact face, long glossy dark wavy hair, pearl drop earrings and tailored ivory-white silk blazer dress.",
        "action": (
            "Dramatic medium close-up inside the grand midnight-navy gala hall: "
            "ivory-blazer Su Manni (<Picture 1>) rushes forward pale and desperate with pleading wide eyes, clasping her trembling empty hands urgently together near her chest as she begs Shen Zhiyi for mercy and frantically exposes Lu Chengze's hidden crime."
        ),
        "tone": "frantic, pleading, panicked betrayal, desperately begging for mercy while ratting out her accomplice",
        "sound": "Hushed gala hall acoustics, sharp collective shocked gasp from surrounding VIP investors.",
        "emotion": "conflict",
    },
    {
        "idx": 3, "seed": 96203, "speaker": "lu", "refs": ["lu", "suman"],
        "arcface_ref": "lu", "min_id": 0.70, "use_anchor": "lu",
        "line": "苏曼妮你这个白眼狼，拿我钱的时候怎么不说！",
        "ref_desc": (
            f"<Picture 1> is Lu Chengze ({LOOK_LU}); <Picture 2> is Su Manni ({LOOK_SUMAN}). "
            "Preserve both characters' exact facial identities and outfits (charcoal-silver suit on left, ivory-white silk blazer on right)."
        ),
        "action": (
            "Steady locked explosive medium two-shot inside the grand midnight-navy gala hall keeping BOTH characters fully framed side by side from first frame to last frame without cropping either person out: "
            "on the left Lu Chengze (<Picture 1>) snaps his head viciously toward Su Manni, eyes blazing with volcanic fury and betrayal as he shouts furiously in her face; "
            "on the right ivory-blazer Su Manni (<Picture 2>) flinches back wide-eyed in terror, lips pressed shut defensively as she shrinks away from his rage."
        ),
        "tone": "explosive rage, betrayed, roaring bitterly in furious mutual destruction",
        "sound": "Echoing grand hall acoustics, startled murmurs from gala guests watching the public meltdown.",
        "emotion": "climax",
    },
    {
        "idx": 4, "seed": 96204, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "陆总，你拿的那份数据，早在半年前就写了追踪水印。",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her chestnut bob hair with subtle inner streak and navy V-neck blazer. "
            "Keep her exact facial identity while allowing completely natural head turns, expressive eyebrows, lively eye contact and warm authentic expressions."
        ),
        "action": (
            "Effortlessly commanding live-action medium shot inside the grand midnight-navy Shanghai gala hall with softly blurred silver celebration bokeh behind her (no bright white windows): "
            "Shen Zhiyi stands tall and relaxed, blinking naturally with a cool amused half-smile, tilting her head gently with subtle hair sway and lifting one eyebrow gracefully as she looks straight at Lu Chengze and smoothly reveals her long-laid trap. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "calm, effortlessly witty, razor-sharp composure with cool knowing amusement",
        "sound": "Sudden breathless silence across the grand celebration hall, soft ambient room tone.",
        "emotion": "tension",
    },
    {
        "idx": 5, "seed": 96105, "speaker": "lu", "refs": ["lu"],
        "arcface_ref": "lu", "min_id": 0.72, "use_anchor": "lu",
        "line": "追踪水印……你从一开始就在给我下套？！",
        "ref_desc": f"<Picture 1> is Lu Chengze ({LOOK_LU}). Strictly preserve 100% of his exact face, swept-back black hair, charcoal-silver suit blazer and dark slate tie.",
        "action": (
            "Devastating medium close-up inside the grand midnight-navy gala hall: "
            "all arrogance drains instantly from Lu Chengze's (<Picture 1>) face as his eyes go wide in chilled horrified realization, stumbling back half a step with his jaw trembling helplessly as he realizes he walked straight into her trap."
        ),
        "tone": "stammering, chilled to the bone, horrified disbelief, voice cracking in total defeat",
        "sound": "Hushed grand hall silence, faint stunned whispers rippling through the crowd behind him.",
        "emotion": "reveal",
    },
    {
        "idx": 6, "seed": 96206, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "不然呢？不把你钓出水面，怎么一网打尽？",
        "overlay": "半年布局水印追踪，罪证链全部闭环",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing bright natural chuckles, sparkling eyes, expressive brows and lively authentic acting."
        ),
        "action": (
            "Electric live-action medium shot inside the grand midnight-navy Shanghai gala hall, clean neutral 5200K diffused front beauty lighting: "
            "Shen Zhiyi lets out a brief crisp delighted chuckle with genuine crinkled smiling eyes, shifts her shoulders with effortless poise and gives a light playful tilt of her head as she delivers her devastating rhetorical punchline with radiant charismatic confidence. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "bright, teasing, coolly triumphant, sharp playful confidence",
        "sound": "Grand gala acoustics, admiring low murmurs and awe from watching investors.",
        "emotion": "silence",
    },
    {
        "idx": 7, "seed": 96107, "speaker": "chen", "refs": ["chen"],
        "arcface_ref": "chen", "min_id": 0.72, "use_anchor": "chen",
        "line": "经侦和法务都在门外，把他们俩一并带走立案！",
        "ref_desc": f"<Picture 1> is Chairman Chen ({LOOK_CHEN}). Strictly preserve 100% of his exact 58-year-old salt-and-pepper hair, rimless gold-titanium eyeglasses, dignified weathered features and charcoal mandarin-collar blazer.",
        "action": (
            "Commanding authoritative medium shot inside the grand midnight-navy gala hall with dark-suited security and executives standing ready softly blurred behind him: "
            "distinguished Chairman Chen (<Picture 1>) steps forward with icy moral gravity, lifting one decisive executive hand cleanly toward the grand entrance as he issues the final legal order."
        ),
        "tone": "thunderous, stern, final unyielding executive and moral authority",
        "sound": "Grand marble hall acoustics, crisp synchronized footsteps of security and legal team advancing.",
        "emotion": "twist",
    },
    {
        "idx": 8, "seed": 96208, "speaker": "chen", "refs": ["chen", "lead_crop"],
        "arcface_ref": "chen", "min_id": 0.70, "use_anchor": "chen",
        "line": "恭喜沈董事长，天枢百亿敲钟，从今晚正式启航！",
        "ref_desc": (
            f"<Picture 1> is Chairman Chen ({LOOK_CHEN}); <Picture 2> is Shen Zhiyi ({LOOK_LEAD}, wearing her tailored navy V-neck blazer). "
            "Preserve both characters' exact facial identities clearly across every frame."
        ),
        "action": (
            "Majestic steady locked celebration medium two-shot inside the grand midnight-navy Shanghai IPO gala hall keeping BOTH characters framed side by side from first frame to last frame: "
            "distinguished Chairman Chen (<Picture 1>) stands proudly on the left smiling warmly with deep admiration beside radiant Shen Zhiyi (<Picture 2>, standing gracefully on the right with lips softly closed, glowing proud smile and relaxed poised posture), "
            "as formally dressed investors burst into warm enthusiastic applause blurred behind them while Chairman Chen delivers the triumphant crowning announcement."
        ),
        "tone": "warm, majestic, resonant proud celebration, grand crowning announcement",
        "sound": "Grand celebration hall filled with warm thunderous applause and festive champagne-gala ambience.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 96209, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "借来的光终会熄灭，靠自己赢来的，才是底气。",
        "outro": "全剧终 · 靠自己赢来的，才是底气",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing a genuinely warm, luminous, charismatic human smile and graceful fluid movement."
        ),
        "action": (
            "Unforgettable iconic closing medium shot inside the grand midnight-navy Shanghai IPO celebration hall with glowing silver-champagne bokeh and applauding VIP guests softly blurred behind her: "
            "Shen Zhiyi walks smoothly half a step forward with effortless poise and natural hair movement, turns cleanly toward camera with a genuinely radiant warm eyes-smiling expression (real crinkled eye corners, lifted cheeks, luminous triumphant grace), "
            "blinking softly and nodding lightly with serene unstoppable confidence as she delivers the inspiring final line of the trilogy. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "warm, luminous, deeply confident, inspiring and serenely triumphant closing quote",
        "sound": "Warm respectful applause fading softly beneath her clear radiant voice inside the grand celebration hall.",
        "emotion": "heal",
    },
]

REF_FILES = {
    "lead_crop": LEAD_CROP,
    "lead_clean": LEAD_CLEAN,
    "lu": LU_IMG,
    "suman": SUMAN_IMG,
    "chen": CHEN_IMG,
}

INITIAL_ANCHORS = {
    "lead": LEAD_ANCHOR,
    "lu": LU_ANCHOR,
    "suman": SUMAN_ANCHOR,
    "chen": CHEN_ANCHOR,
}


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    refs = s["ref_desc"]
    spk = s["speaker"]
    if has_voice_anchor:
        refs += " The exact standard Mainland Mandarin voice timbre of <Audio 1> is strictly matched for (S1)."
    body = (
        f"integrated_multimodal_description: [Shot 1] {STYLE_GALA}. {s['action']} "
        "Keep every character's face clearly and evenly lit, realistic and true to their reference photo throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text or logos on props, NO watermark). "
        f"Starting smoothly around 0.40 seconds and finishing every single Chinese character cleanly before the clip ends, "
        f"speaking in a {VOICE_SPECS[spk]}, {s['tone']}, (S1) says: <d>[Chinese] {s['line']} </d>\n"
    )
    return (
        f"{refs}\n\n{body}"
        f"overall_soundscape: {s['sound']}\n"
        "non_diegetic_music: None. Pure authentic on-location modern celebration gala hall foley sound only, zero background music."
    )


PERSON_OF = {"lead_crop": "lead", "lead_clean": "lead"}
BGM_FILE = FILM_DIR / "score_launch_stage_ep03.mp3"
BGM_PROMPT = (
    "Epic prestige Chinese modern corporate thriller grand finale orchestral film score, urgent driving strings and intense cello opening a desperate ambush, "
    "building sharp suspense through a sudden silent drop at the masterplan reveal, "
    "then rising into a breathtaking triumphant cinematic symphony with soaring warm strings, noble brass fanfare and emotional resolution; purely instrumental, no vocals, generous headroom for clear Mandarin dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "hall_air"
COLOR_ANCHOR_SHOT = 4
MOTION_STRIP_SPEAKER = "lead"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["all"])])
