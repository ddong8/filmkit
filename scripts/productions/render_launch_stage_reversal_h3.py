#!/usr/bin/env python3
"""约 53 秒 4 角色全员现场原声爆款爽剧《百亿发布会，她亮出底牌》(launch_stage_reversal) —— MiniMax-H3 ref2va BF16 多角色锁脸正反打 + 双人同框制片脚本。

4 位独立参考照（全员以女主 5200K 清透哑光原照做色温与肤色对齐）+ 独立声纹锚定，全 9 镜全部现场原生对口型：
1. 沈知意（用户本人原照，深蓝西装冷艳创始人）：复用 lead_voice_anchor.wav，自然灵动微表情（挑眉/轻笑/自然转头/眼角含笑，杜绝呆板）；
2. 陆承泽（char_lu.jpg，33 岁银灰西装冷峻挂名 CEO）：镜 1 双人同框出场并自动提取 lu_voice_anchor.wav，镜 4/7 声线死锁；
3. 苏曼妮（char_suman.jpg，26 岁珍珠白丝绸西装裙绿茶总监）：镜 1/7 与陆承泽双人同框，镜 3 单独挑衅；
4. 陈老总（char_chen.jpg，58 岁银鬓金丝眼镜百亿领投大佬）：镜 6 震怒破局入场并自动提取 chen_voice_anchor.wav，镜 8 与女主同框宣判撤资。

严格遵循 R-STORY-BEFORE-UPSCALE：先出 768P 剧情版 + 4 角色全镜人脸对比图 + 女主 5 时刻动态连拍条，确认剧情与表演自然度后再复用在线 G4 一键 1080P 防油超分。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.productions import render_benefactor_interview_h3 as prev
from scripts.productions import render_mom_voice_100_h3 as ep1

PROJECT_SLUG = "launch_stage_reversal"
PROJECT_NAME = "百亿发布会，她亮出底牌"
FILM_SLUG = "launch_stage_reversal"
FILM_TITLE = "百亿发布会，她亮出底牌"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")
ARTIFACT_DIR = prev.ARTIFACT_DIR

LEAD_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
LEAD_CLEAN = ASSETS_DIR / "char_lead_clean_portrait.jpg"
LU_IMG = ASSETS_DIR / "char_lu.jpg"
SUMAN_IMG = ASSETS_DIR / "char_suman.jpg"
CHEN_IMG = ASSETS_DIR / "char_chen.jpg"
LEAD_ANCHOR = ASSETS_DIR / "lead_voice_anchor.wav"

STYLE_LAUNCH = (
    "High-budget prestige Chinese modern tech-executive drama cinematography (ARRI Alexa 35, 85mm telephoto prime lens at f/1.8, rich shallow depth of field, eye-level camera), "
    "inside a sleek modern Shanghai corporate flagship product launch auditorium with matte deep slate-navy architectural walls, softly blurred cool-silver architectural stage lights and subtle bokeh, "
    "and dressed-up investors and tech executives softly defocused in the background "
    "(strictly NO bright white windows behind faces, clean neutral 5200K white-balanced large soft diffused front beauty softbox key lighting on every character's face so ALL characters share the exact same harmonious clean luminous fair East Asian skin tone and color temperature — strictly NO warm yellow/orange tungsten skin cast, "
    "100% dry velvety powder-set matte skin on EVERY character with strictly zero oily shine, zero greasy forehead/cheek reflections, zero sweat, zero plastic smoothing)"
)

LOOK_LEAD = ep1.LOOK_LOCK
LOOK_LU = (
    "the exact 33-year-old handsome arrogant mainland Chinese male tech CEO from his reference photo, "
    "with neatly swept-back black hair, sharp assertive brows, tailored charcoal-silver business suit blazer, crisp white dress shirt, and sleek dark slate silk tie"
)
LOOK_SUMAN = (
    "the exact 26-year-old ambitious haughty mainland Chinese female corporate director from her reference photo, "
    "with long glossy dark-brown soft-waved hair, refined eyes, rose-red satin lipstick, pearl drop earrings, and tailored ivory-white silk blazer dress with subtle gold buttons"
)
LOOK_CHEN = (
    "the exact 58-year-old distinguished authoritative mainland Chinese billionaire venture capital chairman from his reference photo, "
    "with neatly combed salt-and-pepper hair with silver temples, rimless gold-titanium eyeglasses, dignified weathered features, wearing a bespoke charcoal-black mandarin-collar executive blazer over a black fine-knit turtleneck"
)

NATURAL_ACTING = (
    "Rich, lively live-action Chinese drama acting — natural blinking, expressive shifting eye gaze, animated eyebrows, "
    "relaxed responsive cheek and mouth muscles, gentle natural head tilts, subtle nods and shoulder breathing with fluid hair sway; "
    "zero frozen pose or mannequin stiffness."
)

VOICE_SPECS = {
    "lead": (
        "confident, charismatic, expressive 28-year-old mainland Chinese female tech founder voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, natural lively conversational cadence, vivid authentic facial and lip articulation, zero regional accent"
    ),
    "lu": (
        "arrogant, sharp, resonant 33-year-old mainland Chinese male CEO voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, condescending executive cadence, zero regional accent"
    ),
    "suman": (
        "sharp, smug, haughty 26-year-old mainland Chinese ambitious female director voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, sneering triumphant cadence, zero regional accent"
    ),
    "chen": (
        "deep, commanding, thunderous 58-year-old mainland Chinese billionaire chairman male voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, immense gravitas and authority, zero regional accent"
    ),
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 92001, "speaker": "lu", "refs": ["lu", "suman"],
        "arcface_ref": "lu", "min_id": 0.72, "use_anchor": "lu", "extract_anchor": "lu",
        "line": "沈知意，百亿项目已归曼妮，识相点自己滚吧！",
        "overlay": "百亿新品发布会，丈夫携新欢当众夺权",
        "ref_desc": (
            f"<Picture 1> is Lu Chengze ({LOOK_LU}); <Picture 2> is Su Manni ({LOOK_SUMAN}). "
            "Preserve both characters' exact facial identities and outfits across every frame."
        ),
        "action": (
            "Dramatic medium two-shot inside the sleek modern slate-navy tech product launch auditorium with dressed-up investors seated and murmuring softly blurred behind them: "
            "Lu Chengze (<Picture 1>) stands smugly on the left waving a dismissive bare right hand toward camera (empty hands, NO microphone or card) while ivory-white silk-blazer Su Manni (<Picture 2>) stands proudly close beside his right shoulder, smirking triumphantly toward camera; "
            "Lu sneers coldly forward with arrogant contempt as he delivers his humiliating dismissal."
        ),
        "tone": "loud, sneering, coldly arrogant, publicly humiliating",
        "sound": "Sleek modern tech launch auditorium ambience, hushed murmurs and surprised gasps from seated executives.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 93002, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "陆总，核心密钥没我授权，你拿什么开发布会？",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her chestnut bob hair with subtle inner streak and navy V-neck blazer. "
            "Keep her exact facial identity while allowing completely natural head turns, lively eye contact and rich human expressions."
        ),
        "action": (
            "Natural live-action medium shot inside the sleek dark slate-navy tech launch auditorium, softly blurred cool-silver stage bokeh and investors behind her (no bright white window): "
            "Shen Zhiyi glances briefly toward the stage screen with a relaxed amused half-smile and natural blink, then turns her head smoothly toward camera-left to face Lu Chengze directly, "
            "lifting one eyebrow playfully as her bright eyes sparkle with witty effortless irony, tilting her chin slightly with a subtle mocking nod and soft hair sway as she delivers her sharp question naturally. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "witty, playfully sharp, relaxed and effortlessly amused, lively conversational rhythm",
        "sound": "Quiet dramatic launch auditorium acoustics, subtle stunned murmur from nearby executives.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 91003, "speaker": "suman", "refs": ["suman"],
        "arcface_ref": "suman", "min_id": 0.72,
        "line": "姐姐别装了，底层代码我早接管了，保安请她出去！",
        "ref_desc": f"<Picture 1> is Su Manni ({LOOK_SUMAN}). Strictly preserve 100% of her exact face, long glossy dark wavy hair, pearl drop earrings and tailored ivory-white silk blazer dress.",
        "action": (
            "Explosive medium close-up inside the sleek slate-navy corporate launch hall with blurred investors staring in shock behind her: "
            "ivory-blazer Su Manni (<Picture 1>) steps forward smugly, tossing her wavy hair slightly as she raises her right hand dismissively toward camera, "
            "her chin raised high in mocking condescension and fake politeness as she snaps her order."
        ),
        "tone": "smug, mocking, sharp, condescendingly arrogant and commanding",
        "sound": "Modern conference auditorium acoustics, crisp rustle of silk blazer, shocked audience whispers.",
        "emotion": "conflict",
    },
    {
        "idx": 4, "seed": 91004, "speaker": "lu", "refs": ["lu"],
        "arcface_ref": "lu", "min_id": 0.72, "use_anchor": "lu",
        "line": "今天要么签了放弃协议，要么我让你身败名裂！",
        "ref_desc": f"<Picture 1> is Lu Chengze ({LOOK_LU}). Strictly preserve 100% of his exact face, swept-back black hair, charcoal-silver suit blazer and dark slate tie.",
        "action": (
            "Intense threatening close-up inside the dark slate-navy tech launch auditorium: "
            "Lu Chengze (<Picture 1>) steps sharply forward, brows knit in cold ruthless rage, gesturing aggressively forward with bare fingers (empty hands, NO paper or card) as he threatens her coldly."
        ),
        "tone": "furious, ruthless, aggressive, dripping with cold intimidation",
        "sound": "Tense hushed conference hall acoustics, heavy silence settling over the front row.",
        "emotion": "climax",
    },
    {
        "idx": 5, "seed": 93005, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "真巧，三秒钟后，后台就会自动锁死。",
        "overlay": "三秒倒计时，核心系统瞬间全线锁死",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing dynamic head turns, expressive brows and lively natural acting."
        ),
        "action": (
            "Dynamic live-action medium shot inside the sleek slate-navy launch auditorium, clean neutral 5200K front softbox lighting keeping her clear fair face vivid against deep blurred bokeh: "
            "Shen Zhiyi lets out a brief cool amused chuckle and shakes her head gently with natural eye crinkles and hair sway, smoothly raises a small sleek matte-black metallic hardware key fob cleanly in her slender right hand near chest height (solid dark metal, zero text or logos), "
            "then shifts her bright decisive eyes crisply toward camera with raised brows and poised warning as she drops the bombshell. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "coolly amused, razor-sharp, calmly commanding, dropping an electrifying twist with crisp natural cadence",
        "sound": "Sudden dead silence across the grand auditorium, crisp electronic system lock chime echoing softly in the distance.",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 91006, "speaker": "chen", "refs": ["chen"],
        "arcface_ref": "chen", "min_id": 0.72, "extract_anchor": "chen",
        "line": "住手！天枢真正的创始人，你们也敢赶？！",
        "ref_desc": f"<Picture 1> is Chairman Chen ({LOOK_CHEN}). Strictly preserve 100% of his exact 58-year-old salt-and-pepper hair, rimless gold-titanium eyeglasses, dignified features and charcoal mandarin-collar blazer.",
        "action": (
            "Powerful cinematic entrance medium shot along the central aisle of the sleek slate-navy tech launch auditorium: "
            "distinguished billionaire Chairman Chen (<Picture 1>) strides briskly forward as seated investors and executives stand up in shock along both sides behind him, "
            "his weathered face blazing with stern commanding anger as he lifts one authoritative hand sharply and delivers his thunderous shout."
        ),
        "tone": "thunderous, fiercely protective, booming chairman authority that freezes the entire auditorium",
        "sound": "Grand modern auditorium acoustics, echoing decisive footsteps, collective shocked gasp from investors.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 92007, "speaker": "lu", "refs": ["lu", "suman"],
        "arcface_ref": "lu", "min_id": 0.70, "use_anchor": "lu",
        "line": "陈、陈董……她怎么可能是天枢架构师？！",
        "ref_desc": (
            f"<Picture 1> is Lu Chengze ({LOOK_LU}); <Picture 2> is Su Manni ({LOOK_SUMAN}). "
            "Preserve both exact faces and outfits (charcoal-silver suit on left, ivory-white silk blazer on right)."
        ),
        "action": (
            "Devastating dramatic reaction two-shot in the sleek slate-navy launch auditorium: "
            "all color drains from Lu Chengze's (<Picture 1>) face on the left as his jaw drops wide in utter terror and disbelief, staggering back half a step with empty hands trembling at his sides; "
            "on the right ivory-blazer Su Manni (<Picture 2>) goes completely pale, clutching his suit sleeve tightly with both trembling hands, eyes wide in sheer panic as Lu stammers helplessly."
        ),
        "tone": "stammering, horrified, voice cracking in total panic and disbelief",
        "sound": "Hushed shock across the launch auditorium, muffled astonished gasps from press and guests.",
        "emotion": "reveal",
    },
    {
        "idx": 8, "seed": 91008, "speaker": "chen", "refs": ["chen", "lead_crop"],
        "arcface_ref": "chen", "min_id": 0.70, "use_anchor": "chen",
        "line": "冒领成果还威胁创始人，十亿投资即刻撤回！",
        "ref_desc": (
            f"<Picture 1> is Chairman Chen ({LOOK_CHEN}); <Picture 2> is Shen Zhiyi ({LOOK_LEAD}, wearing her tailored navy V-neck blazer). "
            "Preserve both characters' exact facial identities clearly."
        ),
        "action": (
            "Commanding power two-shot inside the sleek slate-navy tech launch auditorium: "
            "distinguished Chairman Chen (<Picture 1>) stands respectfully on the left beside poised Shen Zhiyi (<Picture 2>, standing serenely on the right with lips softly closed, relaxed proud posture and calm knowing gaze); "
            "Chairman Chen turns sternly forward with absolute executive authority and pronounces the devastating verdict."
        ),
        "tone": "stern, decisive, ice-cold business judgment with absolute authority",
        "sound": "Launch auditorium acoustics, sudden collective stunned murmur from the entire room.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 93009, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "陆总，现在该谁签字走人了？",
        "outro": "自己写的江山，谁也抢不走",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing a genuinely warm, lively, radiant human smile and natural movement."
        ),
        "action": (
            "Vibrant triumphant closing medium shot inside the sleek slate-navy tech launch auditorium with stunned blurred executives watching in awe behind her: "
            "Shen Zhiyi takes a relaxed graceful half-step forward with natural shoulder sway and soft hair movement, smoothly tucks the matte-black hardware key into her navy blazer pocket, "
            "then turns cleanly toward camera with a genuine beaming eyes-smiling grin (real crinkled eye corners and lifted cheeks, warm yet playfully victorious), tilting her head lightly with raised brows and teasing eye contact as she delivers the final knockout line. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "bright, teasing, effortlessly triumphant, genuinely amused and charismatic",
        "sound": "Sleek modern launch hall ambience, admiring hushed silence and soft applause starting faintly in the distance.",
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
}


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    refs = s["ref_desc"]
    spk = s["speaker"]
    if has_voice_anchor:
        refs += " The exact standard Mainland Mandarin voice timbre of <Audio 1> is strictly matched for (S1)."
    body = (
        f"integrated_multimodal_description: [Shot 1] {STYLE_LAUNCH}. {s['action']} "
        "Keep every character's face clearly and evenly lit, realistic and true to their reference photo throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text or logos on props, NO watermark). "
        f"Starting smoothly around 0.40 seconds and finishing every single Chinese character cleanly before the clip ends, "
        f"speaking in a {VOICE_SPECS[spk]}, {s['tone']}, (S1) says: <d>[Chinese] {s['line']} </d>\n"
    )
    return (
        f"{refs}\n\n{body}"
        f"overall_soundscape: {s['sound']}\n"
        "non_diegetic_music: None. Pure authentic on-location modern auditorium foley sound only, zero background music."
    )


PERSON_OF = {"lead_crop": "lead", "lead_clean": "lead"}
BGM_FILE = FILM_DIR / "score_launch_stage.mp3"
BGM_PROMPT = (
    "Sleek prestige Chinese modern tech corporate thriller orchestral film score, crisp urgent cello ostinato and sharp modern strings with deep cinematic brass swells, "
    "starting arrogant and tense at a high-stakes flagship launch stage, building electric confrontation, dropping into breathless 2-second suspense at the midpoint, "
    "then soaring into a majestic triumphant sweeping orchestral climax of ultimate vindication; purely instrumental, no vocals, generous headroom for crisp Mandarin dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "hall_air"
COLOR_ANCHOR_SHOT = 2
MOTION_STRIP_SPEAKER = "lead"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["all"])])
