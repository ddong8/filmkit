#!/usr/bin/env python3
"""《百亿发布会，她亮出底牌》第 2 集《天枢大反转，股权一夜易主》(launch_stage_reversal_ep02) —— MiniMax-H3 ref2va BF16 4角色全员原声续集。

无缝承接第 1 集发布会反杀剧情，转场至天枢顶层董事会会议室：
1. 100% 复用第 1 集 4 位角色 5200K 哑光对齐定妆照与 4 条原生声纹锚点（沈知意 / 陆承泽 / 苏曼妮 / 陈老总），跨集人脸与声线零漂移；
2. 全新 9 镜升级反转：反派夫妻妄图靠海外专利转移令天枢跌停 -> 女主淡定抛出「旧公章+昨晚十点经侦已冻账户」反杀 -> 陈老总宣读董事会全票罢免 -> 苏曼妮秒速翻脸甩锅咬死陆承泽 -> 陈老总翻倍追加至二十亿只认沈知意 -> 女主灵动收尾「保安送陆总去喝茶」；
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
EPISODE_SLUG = "ep02"
EPISODE_NUM = 2
FILM_SLUG = "launch_stage_reversal_ep02"
FILM_TITLE = "天枢大反转，股权一夜易主"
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

STYLE_BOARDROOM = (
    "High-budget prestige Chinese modern corporate thriller drama cinematography (ARRI Alexa 35, 85mm telephoto prime lens at f/1.8, rich shallow depth of field, eye-level camera), "
    "inside a sleek prestige Shanghai sky-high corporate executive boardroom with matte dark-slate architectural walls, deep dark-walnut acoustic wall paneling, softly blurred cool-silver recessed architectural ceiling light bokeh, "
    "and senior board directors seated softly defocused in the background "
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
        "idx": 1, "seed": 94101, "speaker": "lu", "refs": ["lu", "suman"],
        "arcface_ref": "lu", "min_id": 0.70, "use_anchor": "lu",
        "line": "沈知意，别得意太早！海外专利我昨晚全转走了！",
        "overlay": "次日董事会，丈夫偷转海外专利反扑",
        "ref_desc": (
            f"<Picture 1> is Lu Chengze ({LOOK_LU}); <Picture 2> is Su Manni ({LOOK_SUMAN}). "
            "Preserve both characters' exact facial identities and outfits across every frame."
        ),
        "action": (
            "Steady locked medium two-shot inside the sleek dark-slate Shanghai corporate executive boardroom keeping BOTH characters fully framed side by side from first frame to last frame without cropping either person out: "
            "Lu Chengze (<Picture 1>) stands defiantly on the left leaning forward over the dark boardroom table with empty hands (NO paper or props) sneering maliciously forward, "
            "while ivory-white silk-blazer Su Manni (<Picture 2>) stands tightly beside his right shoulder folding her arms with a smug victorious smirk; "
            "Lu spits out his venomous counter-threat toward camera."
        ),
        "tone": "vicious, sneering, aggressively triumphant, spiteful corporate counter-attack",
        "sound": "Quiet tense high-rise executive boardroom acoustics, hushed shocked whispers from seated directors.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 94102, "speaker": "suman", "refs": ["suman"],
        "arcface_ref": "suman", "min_id": 0.72, "use_anchor": "suman",
        "line": "你守着空壳公司吧，明天一开盘，天枢直接跌停！",
        "ref_desc": f"<Picture 1> is Su Manni ({LOOK_SUMAN}). Strictly preserve 100% of her exact face, long glossy dark wavy hair, pearl drop earrings and tailored ivory-white silk blazer dress.",
        "action": (
            "Sharp medium close-up inside the sleek dark-slate corporate boardroom with softly blurred directors behind her: "
            "ivory-blazer Su Manni (<Picture 1>) tilts her chin up arrogantly with a cruel mocking laugh, tossing her dark wavy hair slightly and flicking her fingers dismissively (empty hands) as she taunts Shen Zhiyi mercilessly."
        ),
        "tone": "smug, venomous, gloating, dripping with malicious mockery",
        "sound": "Sleek executive boardroom acoustics, quiet stunned gasps from board members in the background.",
        "emotion": "conflict",
    },
    {
        "idx": 3, "seed": 94203, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "陆总，签海外转让书前，你没看清法人是谁吧？",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her chestnut bob hair with subtle inner streak and navy V-neck blazer. "
            "Keep her exact facial identity while allowing completely natural head turns, expressive eyebrows, lively eye sparkle and rich authentic human expressions."
        ),
        "action": (
            "Vibrant live-action medium shot inside the sleek dark-slate corporate boardroom, clean neutral 5200K front softbox lighting keeping her clear fair face vivid against deep dark-walnut bokeh (no bright white windows): "
            "Shen Zhiyi leans back effortlessly in her executive chair with a relaxed amused half-smile and natural blink, gently resting her fingers on a sleek closed matte-black leather portfolio on the table (solid black leather, zero text), "
            "then smoothly turns her head toward camera-left with one playfully arched eyebrow and twinkling knowing eyes as she delivers her calm lethal question. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "effortlessly amused, witty, calm and razor-sharp, playful knowing irony",
        "sound": "Silent executive boardroom acoustics, soft subtle leather tap, intrigued murmur from directors.",
        "emotion": "tension",
    },
    {
        "idx": 4, "seed": 94104, "speaker": "lu", "refs": ["lu"],
        "arcface_ref": "lu", "min_id": 0.72, "use_anchor": "lu",
        "line": "胡说八道！海外控股法人签的明明是我的名字！",
        "ref_desc": f"<Picture 1> is Lu Chengze ({LOOK_LU}). Strictly preserve 100% of his exact face, swept-back black hair, charcoal-silver suit blazer and dark slate tie.",
        "action": (
            "Intense medium close-up inside the sleek dark-slate executive boardroom: "
            "Lu Chengze's (<Picture 1>) smug expression fractures into rattled suspicious fury as he slams his bare open palm sharply down onto the dark walnut table edge (empty hands, NO paper), eyes widening defensively as he barks back in anger."
        ),
        "tone": "rattled, furious, defensive shouting, trying to mask sudden panic",
        "sound": "Sharp muffled thud of palm hitting a heavy dark walnut conference table, tense boardroom silence.",
        "emotion": "climax",
    },
    {
        "idx": 5, "seed": 94205, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "那是旧公章，昨晚十点，经侦已经把账户全冻了。",
        "overlay": "海外旧公章早作废，昨晚十点经侦全线冻结",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing warm natural smiles, expressive blinking, gentle head tilt and lively authentic acting."
        ),
        "action": (
            "Dynamic live-action medium shot inside the sleek dark-slate Shanghai boardroom, clean neutral 5200K diffused front beauty lighting: "
            "Shen Zhiyi lets out a brief breezy amused chuckle with crinkled smiling eyes and natural hair sway, lifts her hand casually in a light graceful gesture (empty hands, NO phone or screen) while leaning forward slightly with poised effortless charm, "
            "her bright gaze locking squarely on Lu Chengze with cool playful triumph as she calmly drops the legal bombshell. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "coolly amused, crisply composed, effortless victorious calm delivering a devastating twist",
        "sound": "Dead silent executive boardroom, sudden collective gasp from stunned senior directors behind her.",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 94106, "speaker": "chen", "refs": ["chen"],
        "arcface_ref": "chen", "min_id": 0.72, "use_anchor": "chen",
        "line": "董事会全票通过，立刻罢免陆承泽，由沈总全权接管！",
        "ref_desc": f"<Picture 1> is Chairman Chen ({LOOK_CHEN}). Strictly preserve 100% of his exact 58-year-old salt-and-pepper hair, rimless gold-titanium eyeglasses, dignified weathered features and charcoal mandarin-collar blazer.",
        "action": (
            "Authoritative medium shot at the head of the dark-slate executive boardroom with senior directors nodding firmly in agreement softly blurred behind him: "
            "distinguished Chairman Chen (<Picture 1>) stands tall with formidable gravitas, closing a solid matte dark-navy folder decisively with one hand (plain solid navy cover, zero text) and slicing his other hand cleanly through the air as he pronounces the unanimous board verdict."
        ),
        "tone": "booming, decisive, thunderous supreme executive authority",
        "sound": "Resonant crisp executive boardroom acoustics, firm decisive folder slap and approving murmurs from directors.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 94207, "speaker": "suman", "refs": ["suman", "lu"],
        "arcface_ref": "suman", "min_id": 0.70, "use_anchor": "suman",
        "line": "承泽，合同是你逼我签的，经侦来了可别拉我下水！",
        "ref_desc": (
            f"<Picture 1> is Su Manni ({LOOK_SUMAN}); <Picture 2> is Lu Chengze ({LOOK_LU}). "
            "Preserve both characters' exact facial identities and outfits (ivory-white silk blazer on left, charcoal-silver suit on right)."
        ),
        "action": (
            "Explosive steady locked medium two-shot inside the dark-slate boardroom keeping BOTH faces fully framed side by side from first frame to last frame without cropping either person out: "
            "on the left ivory-blazer Su Manni (<Picture 1>) turns completely pale with panicked wide eyes, jerking her arm sharply away from Lu Chengze and pointing an accusing trembling finger directly at him as she hysterically betrays him to save herself; "
            "on the right Lu Chengze (<Picture 2>) whips his head toward her in utter horrified shock and disbelief, mouth hanging open, lips frozen shut as she throws him under the bus."
        ),
        "tone": "panicked, shrill, frantic self-preserving betrayal, voice trembling with terror",
        "sound": "Tense boardroom commotion, shocked whispers from seated executives watching the instant betrayal.",
        "emotion": "reveal",
    },
    {
        "idx": 8, "seed": 94208, "speaker": "chen", "refs": ["chen", "lead_crop"],
        "arcface_ref": "chen", "min_id": 0.70, "use_anchor": "chen",
        "line": "十亿领投翻倍追加，天枢的未来，只认沈知意！",
        "ref_desc": (
            f"<Picture 1> is Chairman Chen ({LOOK_CHEN}); <Picture 2> is Shen Zhiyi ({LOOK_LEAD}, wearing her tailored navy V-neck blazer). "
            "Preserve both characters' exact facial identities clearly across every frame."
        ),
        "action": (
            "Commanding steady locked prestige medium two-shot inside the sleek dark-slate Shanghai boardroom keeping BOTH characters fully framed side by side from first frame to last frame: "
            "distinguished Chairman Chen (<Picture 1>) stands firmly on the left turning with proud respect toward poised Shen Zhiyi (<Picture 2>, standing gracefully beside him on the right with lips softly closed, warm radiant confident smile and natural relaxed posture), "
            "then Chairman Chen looks forward with resonant executive authority to announce the doubled investment."
        ),
        "tone": "magnanimous, powerful, deeply respectful and resolute corporate endorsement",
        "sound": "Prestigious executive boardroom acoustics, warm dignified applause breaking out from senior directors.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 94209, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "陆总，这次真得麻烦保安，送你去喝茶了。",
        "outro": "恶人自有天收，江山终归正主",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing a genuinely warm, lively, radiant human smile and natural fluid movement."
        ),
        "action": (
            "Iconic triumphant closing medium shot inside the sleek dark-slate Shanghai sky-high executive boardroom with admiring senior directors applauding softly blurred behind her: "
            "Shen Zhiyi takes a relaxed graceful step forward adjusting her tailored navy blazer lapel lightly with natural shoulder sway and soft hair movement, "
            "then turns cleanly toward camera with a genuine beaming eyes-smiling grin (real crinkled eye corners, lifted cheeks, charismatic effortless elegance), raising one eyebrow playfully with a slight cheeky head tilt as she delivers the final knockout line. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "bright, playfully sharp, effortlessly victorious, warm charismatic closing punchline",
        "sound": "Sleek executive boardroom ambience, respectful warm applause fading softly behind her crisp confident voice.",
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
        f"integrated_multimodal_description: [Shot 1] {STYLE_BOARDROOM}. {s['action']} "
        "Keep every character's face clearly and evenly lit, realistic and true to their reference photo throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text or logos on props, NO watermark). "
        f"Starting smoothly around 0.40 seconds and finishing every single Chinese character cleanly before the clip ends, "
        f"speaking in a {VOICE_SPECS[spk]}, {s['tone']}, (S1) says: <d>[Chinese] {s['line']} </d>\n"
    )
    return (
        f"{refs}\n\n{body}"
        f"overall_soundscape: {s['sound']}\n"
        "non_diegetic_music: None. Pure authentic on-location modern executive boardroom foley sound only, zero background music."
    )


PERSON_OF = {"lead_crop": "lead", "lead_clean": "lead"}
BGM_FILE = FILM_DIR / "score_launch_stage_ep02.mp3"
BGM_PROMPT = (
    "High-stakes prestige Chinese modern corporate boardroom thriller orchestral score, taut pulsing low strings and crisp rhythmic percussion opening a fierce power struggle, "
    "tightening into razor-sharp suspense with a breathless sudden quiet drop at the legal trap reveal, "
    "then exploding into soaring triumphant sweeping brass and majestic strings of complete victory; purely instrumental, no vocals, wide dynamic headroom for clear Mandarin dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "hall_air"
COLOR_ANCHOR_SHOT = 3
MOTION_STRIP_SPEAKER = "lead"
MAX_TRIES = 2


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["all"])])
