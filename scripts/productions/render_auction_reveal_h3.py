#!/usr/bin/env python3
"""约 53 秒 4 角色全员出镜爆款爽剧《三千万的局，她当场揭穿》(auction_reveal) —— MiniMax-H3 ref2va BF16 多角色锁脸正反打 + 双人同框制片脚本。

4 位独立参考照锁脸 + 独立声纹锚定，全 9 镜全部现场原生对口型（零画外音凑数）：
1. 沈知意（用户原照本人，深蓝西装冷艳掌门人）：复用 lead_voice_anchor.wav，30° 侧脸长焦高还原配方；
2. 周明轩（char_zhou.jpg，32 岁黑西装嚣张前未婚夫）：镜 1 双人同框出场并自动提取 zhou_voice_anchor.wav，镜 4/7 声线死锁；
3. 白露（char_bailu.jpg，26 岁红裙大波浪绿茶新欢）：镜 1/7 与周明轩双人同框，镜 3 单独挑衅；
4. 顾老爷子（char_elder_gu.jpg，65 岁白发黑中式风衣首富大佬）：镜 6 震怒破门入场并自动提取 gu_voice_anchor.wav，镜 8 与女主同框宣判清零。

严格遵循 R-STORY-BEFORE-UPSCALE：先出 768P 剧情版 + 4 角色全镜人脸对比图，确认剧情与爽度后再复用在线 G4 一键 1080P 防油超分。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path("/Users/haixingdong/dev/filmkit")
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, sfx as sfx_mod
from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, face_lock, vlm_qc
from filmkit.pipeline.verify import verify as verify_film
from filmkit.studio_sync import push_film_to_studio
from scripts.productions import render_benefactor_interview_h3 as prev
from scripts.productions import render_mom_voice_100_h3 as ep1

PROJECT_SLUG = "auction_reveal"
PROJECT_NAME = "三千万的局，她当场揭穿"
FILM_SLUG = "auction_reveal"
FILM_TITLE = "三千万的局，她当场揭穿"
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_30fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = ep1.SESSION_FILE
ARTIFACT_DIR = prev.ARTIFACT_DIR

LEAD_CROP = ASSETS_DIR / "char_lead_face_crop.jpg"
LEAD_CLEAN = ASSETS_DIR / "char_lead_clean_portrait.jpg"
ZHOU_IMG = ASSETS_DIR / "char_zhou.jpg"
BAILU_IMG = ASSETS_DIR / "char_bailu.jpg"
GU_IMG = ASSETS_DIR / "char_elder_gu.jpg"
LEAD_ANCHOR = ASSETS_DIR / "lead_voice_anchor.wav"

STYLE_GALA = (
    "High-budget prestige Chinese luxury drama cinematography (ARRI Alexa 35, 85mm telephoto prime lens at f/1.8, rich shallow depth of field, eye-level camera), "
    "inside a grand modern Shanghai private antique charity auction gala hall with dark charcoal-navy and deep walnut architectural panels, softly blurred cool-champagne crystal chandeliers and subtle bokeh, "
    "and dressed-up wealthy banquet guests softly defocused in the background "
    "(strictly NO bright white windows behind faces, clean neutral 5200K white-balanced large soft diffused front beauty softbox key lighting on every character's face so ALL characters share the exact same harmonious clean luminous fair East Asian skin tone and color temperature — strictly NO warm yellow/orange tungsten skin cast, "
    "100% dry velvety powder-set matte skin on EVERY character with strictly zero oily shine, zero greasy forehead/cheek reflections, zero sweat, zero plastic smoothing)"
)

LOOK_LEAD = ep1.LOOK_LOCK
LOOK_ZHOU = (
    "the exact 32-year-old handsome arrogant mainland Chinese male businessman from his reference photo, "
    "with neatly slicked-back black hair, sharp brows, tailored charcoal-black tuxedo blazer, crisp white dress shirt, black silk tie, and gold wristwatch"
)
LOOK_BAILU = (
    "the exact 26-year-old flashy haughty mainland Chinese socialite woman from her reference photo, "
    "with long voluminous dark-brown wavy hair, glamorous deep-red lipstick, crimson-red satin off-shoulder evening gown, sparkling diamond drop earrings and diamond necklace"
)
LOOK_GU = (
    "the exact 65-year-old distinguished authoritative mainland Chinese billionaire chairman from his reference photo, "
    "with neatly combed silver-white hair, dignified weathered features, wearing a bespoke charcoal-black cashmere mandarin-collar Tang coat over a dark silk shirt"
)

NATURAL_ACTING = (
    "Rich, lively live-action Chinese drama acting — natural blinking, expressive shifting eye gaze, animated eyebrows, "
    "relaxed responsive cheek and mouth muscles, gentle natural head tilts, subtle nods and shoulder breathing with fluid hair sway; "
    "zero frozen pose or mannequin stiffness."
)

VOICE_SPECS = {
    "lead": (
        "confident, charismatic, expressive 28-year-old mainland Chinese female heiress voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, natural lively conversational cadence, vivid authentic facial and lip articulation, zero regional accent"
    ),
    "zhou": (
        "arrogant, sharp, resonant 32-year-old mainland Chinese male businessman voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, zero regional accent"
    ),
    "bailu": (
        "sharp, shrill, haughty 26-year-old mainland Chinese spoiled socialite female voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, sneering condescending cadence, zero regional accent"
    ),
    "gu": (
        "deep, commanding, thunderous 65-year-old mainland Chinese elder chairman male voice speaking crisp standard Mainland Mandarin "
        "with accurate four tones, immense gravitas and authority, zero regional accent"
    ),
}

SHOTS: list[dict[str, Any]] = [
    {
        "idx": 1, "seed": 82001, "speaker": "zhou", "refs": ["zhou", "bailu"],
        "arcface_ref": "zhou", "min_id": 0.72, "use_anchor": "zhou", "extract_anchor": "zhou",
        "line": "沈知意，三千万的拍品你配看吗？别在这丢人现眼！",
        "overlay": "顶级慈善拍卖会，前未婚夫携新欢当众羞辱",
        "ref_desc": (
            f"<Picture 1> is Zhou Mingxuan ({LOOK_ZHOU}); <Picture 2> is Bai Lu ({LOOK_BAILU}). "
            "Preserve both characters' exact facial identities and outfits across every frame."
        ),
        "action": (
            "Dramatic medium two-shot in the grand luxury antique auction hall with dressed-up guests seated and murmuring softly blurred behind them: "
            "Zhou Mingxuan (<Picture 1>) stands smugly on the left waving a dismissive bare right hand toward camera (empty hands, NO paddle or racket) while crimson-gown Bai Lu (<Picture 2>) clings proudly to his arm on the right, smirking disdainfully toward camera; "
            "Zhou sneers mockingly forward with arrogant contempt as he delivers his insulting line."
        ),
        "tone": "loud, sneering, mocking, publicly humiliating with smug arrogance",
        "sound": "Grand luxury auction gala ambience, hushed murmurs and surprised gasps from wealthy guests nearby.",
        "emotion": "setup",
    },
    {
        "idx": 2, "seed": 83002, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "三千万买个高仿赝品，周总眼光确实独到。",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, eyes, thin eyebrows, nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing completely natural head turns, lively eye contact and rich human expressions."
        ),
        "action": (
            "Natural live-action medium shot inside the grand luxury auction hall, softly blurred chandeliers and wealthy guests behind her (no bright white window): "
            "Shen Zhiyi first glances briefly toward the auction display with a genuine amused chuckle and natural blink, then turns her head smoothly toward camera-left to face Zhou directly, "
            "lifting one eyebrow playfully as her eyes sparkle with witty effortless irony, tilting her chin slightly with a relaxed mocking nod and soft hair sway as she delivers her sharp line naturally. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "witty, playfully mocking, relaxed and sharply amused, lively conversational rhythm",
        "sound": "Quiet dramatic auction hall acoustics, subtle stunned murmur from nearby guests.",
        "emotion": "tension",
    },
    {
        "idx": 3, "seed": 81003, "speaker": "bailu", "refs": ["bailu"],
        "arcface_ref": "bailu", "min_id": 0.72,
        "line": "穷酸货敢污蔑顾老藏品？保安，把她轰出去！",
        "ref_desc": f"<Picture 1> is Bai Lu ({LOOK_BAILU}). Strictly preserve 100% of her exact face, long dark wavy hair, crimson off-shoulder gown and diamond jewelry.",
        "action": (
            "Explosive medium close-up in the luxury golden auction hall with blurred wealthy guests staring in shock behind her: "
            "crimson-gown Bai Lu (<Picture 1>) steps sharply forward in fury, lifting her jeweled right hand to point accusingly toward camera, "
            "her chin raised high in venomous indignation as she snaps her order loudly."
        ),
        "tone": "shrill, furious, venomous, hysterically arrogant and commanding",
        "sound": "Luxury auction hall acoustics, sharp rustle of satin evening gown, shocked crowd whispers.",
        "emotion": "conflict",
    },
    {
        "idx": 4, "seed": 81004, "speaker": "zhou", "refs": ["zhou"],
        "arcface_ref": "zhou", "min_id": 0.72, "use_anchor": "zhou",
        "line": "今天要么跪下道歉，要么我让你在圈里消失！",
        "ref_desc": f"<Picture 1> is Zhou Mingxuan ({LOOK_ZHOU}). Strictly preserve 100% of his exact face, slicked-back hair, black tuxedo and tie.",
        "action": (
            "Intense threatening close-up in the golden-lit auction hall: "
            "Zhou Mingxuan (<Picture 1>) steps forward aggressively, brows furrowed in cold rage, jabbing a metallic gold VIP card menacingly toward camera as he threatens coldly."
        ),
        "tone": "furious, aggressive, threatening, dripping with cold arrogance",
        "sound": "Tense hushed auction banquet hall acoustics, sharp flick of a heavy metallic card.",
        "emotion": "climax",
    },
    {
        "idx": 5, "seed": 83005, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "轰我出去？那你问问，身后这位答不答应。",
        "overlay": "话音刚落，全场大佬齐刷刷起立",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, almond eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy blazer. "
            "Keep her exact facial identity while allowing dynamic head turns, expressive brows and lively natural acting."
        ),
        "action": (
            "Dynamic live-action medium shot in the grand auction hall, soft flattering 5200K front lighting keeping her clear fair face vivid against deep blurred banquet bokeh: "
            "Shen Zhiyi lets out a brief scornful laugh and shakes her head lightly in genuine amusement at their arrogance, raises a dark-emerald jade and gold heirloom seal briskly in her slender right hand near chest height, "
            "then shifts her bright expressive eyes crisply past camera toward the hall entrance while raising her eyebrows and lifting her chin with dramatic flair and playful warning as she delivers her punchline. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "playfully sharp, briskly amused then boldly commanding, dropping a killer twist with vivid natural cadence",
        "sound": "Sudden dead silence across the grand auction hall, faint distant double-door opening sound.",
        "emotion": "silence",
    },
    {
        "idx": 6, "seed": 81006, "speaker": "gu", "refs": ["gu"],
        "arcface_ref": "gu", "min_id": 0.72, "extract_anchor": "gu",
        "line": "住手！谁敢动我沈家大小姐一根手指头！",
        "ref_desc": f"<Picture 1> is Elder Gu ({LOOK_GU}). Strictly preserve 100% of his exact 65-year-old silver-haired face, weathered authority, and charcoal mandarin-collar coat.",
        "action": (
            "Powerful cinematic entrance medium shot in the grand auction hall aisle: "
            "silver-haired billionaire Elder Gu (<Picture 1>) strides briskly forward through parting wealthy guests standing up in shock along both sides, "
            "his weathered face blazing with commanding anger as he raises one authoritative hand sternly and delivers his thunderous shout."
        ),
        "tone": "thunderous, fiercely protective, booming authority that silences the entire hall",
        "sound": "Grand banquet hall acoustics, echoing purposeful footsteps, stunned silence sweeping across the crowd.",
        "emotion": "twist",
    },
    {
        "idx": 7, "seed": 82007, "speaker": "zhou", "refs": ["zhou", "bailu"],
        "arcface_ref": "zhou", "min_id": 0.70, "use_anchor": "zhou",
        "line": "顾、顾老……她怎么可能是沈氏掌门人？！",
        "ref_desc": (
            f"<Picture 1> is Zhou Mingxuan ({LOOK_ZHOU}); <Picture 2> is Bai Lu ({LOOK_BAILU}). "
            "Preserve both exact faces and outfits (black tuxedo on left, crimson off-shoulder gown on right)."
        ),
        "action": (
            "Devastating comedic-dramatic reaction two-shot in the grand auction hall: "
            "all color drains from Zhou Mingxuan's (<Picture 1>) face on the left as his jaw drops wide in utter terror and disbelief, staggering slightly with empty hands trembling at his sides (NO paddle or object in his hands); "
            "on the right crimson-gown Bai Lu (<Picture 2>) goes completely pale, clutching his tuxedo sleeve with both trembling hands, eyes wide in sheer panic as Zhou stammers helplessly."
        ),
        "tone": "stammering, horrified, voice cracking in total panic and disbelief",
        "sound": "Hushed shock in the grand auction hall, muffled astonished gasps from bystanders.",
        "emotion": "reveal",
    },
    {
        "idx": 8, "seed": 81008, "speaker": "gu", "refs": ["gu", "lead_crop"],
        "arcface_ref": "gu", "min_id": 0.70, "use_anchor": "gu",
        "line": "那花瓶本就是防内鬼的假货，周家合作即刻清零！",
        "ref_desc": (
            f"<Picture 1> is Elder Gu ({LOOK_GU}); <Picture 2> is Shen Zhiyi ({LOOK_LEAD}, wearing her tailored navy V-neck blazer). "
            "Preserve both characters' exact facial identities clearly."
        ),
        "action": (
            "Commanding power two-shot in the golden-lit grand auction hall: "
            "silver-haired Elder Gu (<Picture 1>) stands respectfully beside poised Shen Zhiyi (<Picture 2>, standing calmly on the right with lips softly closed and icy serene gaze); "
            "Elder Gu turns sternly forward with absolute authority and delivers the final devastating verdict."
        ),
        "tone": "stern, decisive, ice-cold judgment with absolute authority",
        "sound": "Grand banquet hall acoustics, collective shocked gasp from the entire room.",
        "emotion": "climax",
    },
    {
        "idx": 9, "seed": 83009, "speaker": "lead", "refs": ["lead_crop", "lead_clean"],
        "arcface_ref": "lead_crop", "min_id": 0.72, "use_anchor": "lead",
        "line": "周总，现在该谁滚出这个圈子了？",
        "outro": "低估她的人，终究高攀不起",
        "ref_desc": (
            f"<Picture 1> and <Picture 2> show the EXACT same real woman Shen Zhiyi ({LOOK_LEAD}). "
            "<Picture 1> defines her exact slim V-shaped jawline, eyes, thin eyebrows, slender nose and coral lips; <Picture 2> defines her hair and navy V-neck blazer. "
            "Keep her exact facial identity while allowing a genuinely warm, lively, radiant human smile and natural movement."
        ),
        "action": (
            "Vibrant triumphant closing medium shot in the grand luxury auction hall with stunned blurred guests watching in awe behind her: "
            "Shen Zhiyi takes a relaxed graceful half-step forward with natural shoulder sway and soft hair movement, smoothly tucks the jade token back into her navy blazer pocket, "
            "then turns cleanly toward camera with a genuine beaming eyes-smiling grin (real crinkled eye corners and lifted cheeks, warm yet playfully victorious), tilting her head lightly with raised brows and teasing eye contact as she delivers the final knockout line. "
            f"{NATURAL_ACTING}"
        ),
        "tone": "bright, teasing, effortlessly triumphant, genuinely amused and charismatic",
        "sound": "Grand luxury gala hall ambience, subtle admiring hushed silence.",
        "emotion": "heal",
    },
]

REF_FILES = {
    "lead_crop": LEAD_CROP,
    "lead_clean": LEAD_CLEAN,
    "zhou": ZHOU_IMG,
    "bailu": BAILU_IMG,
    "gu": GU_IMG,
}


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    refs = s["ref_desc"]
    spk = s["speaker"]
    if has_voice_anchor:
        refs += " The exact standard Mainland Mandarin voice timbre of <Audio 1> is strictly matched for (S1)."
    body = (
        f"integrated_multimodal_description: [Shot 1] {STYLE_GALA}. {s['action']} "
        "Keep every character's face clearly and evenly lit, realistic and true to their reference photo throughout "
        "(strictly NO on-screen text, NO subtitles, NO captions, NO readable text on cards, NO paddle or table tennis racket, NO watermark). "
        f"Starting smoothly around 0.40 seconds and finishing every single Chinese character cleanly before the clip ends, "
        f"speaking in a {VOICE_SPECS[spk]}, {s['tone']}, (S1) says: <d>[Chinese] {s['line']} </d>\n"
    )
    return (
        f"{refs}\n\n{body}"
        f"overall_soundscape: {s['sound']}\n"
        "non_diegetic_music: None. Pure authentic on-location banquet hall foley sound only, zero background music."
    )



# ---------------- 交给公共制片流水线 filmkit.production 的声明 ----------------
PERSON_OF = {"lead_crop": "lead", "lead_clean": "lead"}   # 同一个人的两张参考照只查一次脸
BGM_FILE = FILM_DIR / "score_auction_gala.mp3"
BGM_PROMPT = (
    "Dramatic prestige Chinese luxury drama orchestral thriller film score, sharp tense strings and urgent rhythmic cellos with deep brass swells, "
    "starting arrogant and confrontational at a grand high-society gala, building explosive tension, pausing dramatically in hushed suspense at the midpoint, "
    "then erupting into a triumphant majestic sweeping orchestral climax of ultimate vindication; purely instrumental, no vocals, generous headroom for crisp dialogue"
)
BGM_VOLUME = 0.24
ROOM_TONE = "hall_air"
COLOR_ANCHOR_SHOT = 2          # 以镜 2 女主清透白平衡为基准做跨镜光色对齐
MOTION_STRIP_SPEAKER = "lead"  # 女主各镜 5 时刻动态表情连拍，用来查表情是否呆
MAX_TRIES = 2


if __name__ == "__main__":
    # 兼容旧用法：python render_auction_reveal_h3.py render|master|...
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["all"])])
