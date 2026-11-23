#!/usr/bin/env python3
"""《周日下午三点的未读语音》3分半精剪版（全 3 集 × 11 镜 = 33 镜 · 总时长约 199 秒 / 3 分 19 秒）
明亮自然光影 + 双路并发 H3 (20 步 + 原生 Blackwell SDPA) + 自动角色声纹锁 (ref2va) + 双路 SeedVR2 7B FP16 1080P 超分

流程：
1) `stage`: 在线上 k3s-nas 演播台同步项目、4 位锁定角色与 3 集 33 镜（约 3 分 19 秒）并上传 33 张精选首帧关键帧（0 GPU 消耗）。
2) `render_h3` / `render_1080p`: 拉起 Colab 大显存 GPU（>=38GB 显存门槛，>=75GB 自动双路 W1:8188 + W2:8189），
   跑完 33 镜原生音画（可选直接衔接双路 1080P SeedVR2 超分），跑完自动 `runtime.unassign()` 释放 GPU。
3) `master_h3` / `master_1080p`: 压制 3 集分集纯净版（每集 ~66s）+ 微信视频号 3 分 19 秒完整微电影版（clean_film），同步回写线上演播台。
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.serve import compute
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "sunday_3pm_voice_message"
SERIES_NAME = "周日下午三点的未读语音"
SESSION_FILE = Path("/tmp/colab_sunday_3pm_voice_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta_3min.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}_3min"

# 四位固定角色音色描述（真实普通话质感，贴合年龄与情绪层次，杜绝播音腔）
VOICE_MOTHER = (
    "natural realistic gentle 68-year-old mainland Chinese mother voice, "
    "warm affectionate clear conversational Mandarin with loving everyday tenderness, softly breathless and tear-choked when weak or hiding pain, zero theatrical cadence"
)
VOICE_SON = (
    "natural realistic 34-year-old mainland Chinese urban working man voice, "
    "crisp slightly rushed tired Mandarin when busy and impatient, breaking into raw husky sobbing remorse and heartfelt gentleness later, zero theatrical cadence"
)
VOICE_NEIGHBOR = (
    "natural realistic warm-hearted 62-year-old mainland Chinese auntie neighbor voice, "
    "lively candid expressive conversational Mandarin, urgently flustered in emergencies and deeply empathetic when comforting, zero theatrical cadence"
)
VOICE_DOCTOR = (
    "natural realistic poised 38-year-old mainland Chinese female hospital doctor voice, "
    "calm warm clear compassionate professional Mandarin, zero theatrical cadence"
)

# 明亮通透的场景光影锚点（符合短剧画面明亮高吸引力原则，同时兼顾真实剧情光影层次）
SCENE_SUNLIT_KITCHEN = (
    "Contemporary realistic mainland Chinese family television drama, bright airy sunlit modest Chinese home kitchen and dining nook "
    "at 3:00 PM on a clear autumn Sunday afternoon, abundant warm golden sunlight streaming through clean white-framed windows across light tiles, "
    "steaming ceramic pot of rock-sugar snow pear soup, luminous crisp high-clarity cinematography"
)
SCENE_SUNLIT_BALCONY = (
    "Contemporary realistic mainland Chinese family television drama, bright sunlit enclosed apartment balcony at 3:00 PM autumn afternoon, "
    "radiant warm natural daylight illuminating neatly hung cured pork strips, potted greens, and clean tiled floor, crisp vivid realistic tones"
)
SCENE_OFFICE_BRIGHT = (
    "Contemporary realistic mainland Chinese television drama, bright modern high-rise Beijing/Shanghai glass-window tech office in clear daylight, "
    "clean white workstation with laptop, iced coffee cup, sunlit skyline softly blurred outside floor-to-ceiling windows, crisp high-key contemporary commercial lighting"
)
SCENE_HOSPITAL_BRIGHT = (
    "Contemporary realistic mainland Chinese family television drama, bright clean modern Chinese tertiary hospital inpatient corridor and sunlit ward "
    "in crisp morning daylight streaming through large windows, airy pale-ivory walls, crisp white hospital bedding, luminous natural skin tones"
)
SCENE_REUNION_GOLDEN = (
    "Contemporary realistic mainland Chinese family television drama, luminous radiant golden 3:00 PM Sunday afternoon sunlight flooding the tidy warm home kitchen and dining table, "
    "steaming bowls of rock-sugar snow pear soup glowing softly in warm bright sunbeams, uplifting heartwarming cinema look"
)

CHARACTERS_SPEC = [
    {
        "name": "陈桂芳",
        "role": "母亲 · 68岁独居温柔老母亲（报喜不报忧）",
        "look": "68岁中国慈祥老母亲，自然花白头发整齐挽成低发髻，暖杏豆沙粉薄针织开衫配浅米色小碎花棉衬衫，居家系干净浅蓝细格围裙，神情慈爱明亮",
        "voice": "zh-CN-XiaochenNeural",
        "asset": "char_chen_guifang.jpg",
        "slug": "chen_guifang",
    },
    {
        "name": "陆明远",
        "role": "儿子 · 34岁大城市项目经理（前期焦躁后期醒悟）",
        "look": "34岁中国都市男性，清爽短黑发，挺括浅灰西装外套配浅蓝白条纹/深藏青休闲衬衫，银色简约腕表，眉眼清朗真实",
        "voice": "zh-CN-YunxiNeural",
        "asset": "char_lu_mingyuan.jpg",
        "slug": "lu_mingyuan",
    },
    {
        "name": "王秀琴",
        "role": "老邻居 · 62岁热心社区王阿姨",
        "look": "62岁中国热心大妈，微卷深棕齐耳短发，明快暖驼黄色短外套配米白高领打底衫，爽朗热心",
        "voice": "zh-CN-XiaoxiaoNeural",
        "asset": "char_wang_xiuqin.jpg",
        "slug": "wang_xiuqin",
    },
    {
        "name": "林医生",
        "role": "主治医生 · 38岁内科女医生",
        "look": "38岁中国知性女医生，干练深棕低马尾，洁白明亮医生大褂配淡蓝立领衬衫，眼神专业温和",
        "voice": "zh-CN-XiaoyiNeural",
        "asset": "char_dr_lin.jpg",
        "slug": "dr_lin",
    },
]


def _h3_prompt(scene: str, action: str, voice: str, tone: str, line: str, sound: str, music: str) -> str:
    return (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
        f"integrated_multimodal_description: [Shot 1] {scene}, {action} "
        f"Speaking in a {voice}, {tone}, (S1) says: <d>[Chinese] {line}</d>\n"
        f"overall_soundscape: {sound}\n"
        f"non_diegetic_music: {music}"
    )


EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "title": "第1集：九条未读红点，他嫌妈唠叨静音了两个月",
        "story_text": "独居母亲陈桂芳每周日下午三点准时给大城市儿子发 59 秒语音教炖梨汤、寄腊肉，儿子陆明远嫌唠叨开了免打扰两个月一条没听。直到老人切梨时低血糖晕倒，倒地前还死死拉住邻居别吵醒儿子加班，儿子接到急电瞬间崩溃。",
        "shots": [
            {
                "idx": 1, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 141, "seed": 8101,
                "line": "明远啊，这礼拜降温了，妈给你炖了冰糖雪梨，顺手晒了腊肉……",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action bright warm medium close-up by the sunlit stove. Wearing her warm dusty-rose knit cardigan, floral cotton shirt, and pale-blue checkered apron with her silver-grey hair in a neat low bun, 68-year-old Chen Guifang (S1) leans warmly toward her smartphone held close to her smiling face while pressing the voice message button beside a gently steaming pot of pear soup.",
                    VOICE_MOTHER, "cheerful, tender, affectionately chatting with a gentle smile",
                    "明远啊，这礼拜降温了，妈给你炖了冰糖雪梨，顺手晒了腊肉……",
                    "Bright cozy home kitchen acoustics, gentle soft simmer of pear soup and crisp phone voice-record beep.",
                    "Light warm sunlit acoustic guitar and delicate piano underscore low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8102,
                "line": "又来五十九秒语音……正开方案会呢，整天唠叨这些干嘛。",
                "prompt": _h3_prompt(
                    SCENE_OFFICE_BRIGHT,
                    "live-action crisp medium close-up at a sunlit modern office desk. Wearing his tailored light-grey blazer over dark-navy shirt, 34-year-old Lu Mingyuan (S1) furrows his brow impatiently at his laptop, glances briefly at the smartphone buzzing beside him, and briskly swipes the notification banner away without opening it.",
                    VOICE_SON, "impatient, mildly exasperated, rushed and distracted",
                    "又来五十九秒语音……正开方案会呢，整天唠叨这些干嘛。",
                    "Bright modern office acoustics, crisp phone notification buzz, light keyboard taps.",
                    "Subtle crisp rhythmic urban pulse very low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8103,
                "line": "等忙完这阵再回吧，反正她在家闲着没事，净说些鸡毛蒜皮。",
                "prompt": _h3_prompt(
                    SCENE_OFFICE_BRIGHT,
                    "live-action bright over-the-shoulder close-up as 34-year-old Lu Mingyuan (S1) taps mute notifications on the chat screen showing a stack of unread green voice bubbles with red dots, sighs dismissively, and flips the phone face-down onto the bright white desk.",
                    VOICE_SON, "casual, dismissive, softly sighing with work fatigue",
                    "等忙完这阵再回吧，反正她在家闲着没事，净说些鸡毛蒜皮。",
                    "Clean modern office acoustics, soft tap of phone placed face-down on desk.",
                    "Restrained reflective piano note low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 158, "seed": 8104,
                "line": "大城市忙，不回就是平安着呢。明远，腊肉妈抽好真空了，下礼拜寄给你。",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_BALCONY,
                    "live-action luminous sunlit medium close-up on the clean bright balcony. Holding a vacuum-sealed pack of glistening cured pork in one hand and her smartphone in the other, 68-year-old Chen Guifang (S1) looks down at the silent unanswered chat screen for a brief poignant second, then brightens into a gentle self-reassuring smile as she presses to record another voice message.",
                    VOICE_MOTHER, "gentle, understanding, warm with a subtle touch of quiet longing",
                    "大城市忙，不回就是平安着呢。明远，腊肉妈抽好真空了，下礼拜寄给你。",
                    "Bright open sunny balcony acoustics, crisp crinkle of vacuum-sealed food bag and distant afternoon birds.",
                    "Tender poignant piano melody low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8105,
                "line": "妈，以后有事直接打字行吗？一串五十九秒我真没工夫听。",
                "prompt": _h3_prompt(
                    SCENE_OFFICE_BRIGHT,
                    "live-action sharp medium close-up beside the sunlit office window. Holding an iced coffee while staring tensely at charts on his monitor, 34-year-old Lu Mingyuan (S1) grabs his phone with an annoyed frown and rapidly types a terse reply with his thumbs.",
                    VOICE_SON, "curt, stressed, brusquely impatient",
                    "妈，以后有事直接打字行吗？一串五十九秒我真没工夫听。",
                    "Bright office room tone, rapid crisp smartphone typing taps.",
                    "Subtle tense minimalist strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 141, "seed": 8106,
                "line": "哎……是妈糊涂了，总发语音耽误你正事。那妈以后……少发点。",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action poignant bright close-up at the sunlit wooden dining table. Wearing her reading glasses and warm dusty-rose cardigan, 68-year-old Chen Guifang (S1) reads the cold text message on her phone; her warm smile gently fades as she carefully pulls her thumb back from the voice button and quietly dabs the corner of her glistening eye.",
                    VOICE_MOTHER, "soft, apologetic, quietly hurt yet endlessly accommodating",
                    "哎……是妈糊涂了，总发语音耽误你正事。那妈以后……少发点。",
                    "Quiet bright afternoon apartment acoustics, soft gentle sigh and light wall clock tick.",
                    "Heart-tugging slow solo piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 141, "seed": 8107,
                "line": "明远，妈没事，就是切梨有点累……记得按时吃饭，别熬夜。",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action bright tense medium close-up at the sunlit kitchen counter. Standing beside sliced white snow pears on a clean wooden cutting board, 68-year-old Chen Guifang (S1) turns noticeably pale with beads of cold sweat on her forehead, steadies herself with one hand gripping the marble countertop, yet forces a brave gentle voice into her phone lying beside the bowl.",
                    VOICE_MOTHER, "weak, slightly breathless, bravely pretending everything is fine",
                    "明远，妈没事，就是切梨有点累……记得按时吃饭，别熬夜。",
                    "Bright kitchen room tone, shaky breath and light tap of hand bracing on countertop.",
                    "Subtle anxious cello sustain low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 124, "seed": 8108,
                "line": "明远……妈头晕……哎哟……",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action dramatic bright low-angle medium shot on the sunlit pale kitchen floor tiles. Dizzy from hypoglycemia, 68-year-old Chen Guifang (S1) sinks weakly down onto the bright floor beside rolled white pears and her dropped smartphone, squinting faintly and reaching a trembling hand toward the phone.",
                    VOICE_MOTHER, "faint, dizzy, softly gasping",
                    "明远……妈头晕……哎哟……",
                    "Bright kitchen floor acoustics, dull thud of pears rolling on tiles and weak labored breathing.",
                    "Dramatic urgent low piano chord low beneath the raw Mandarin voice.",
                ),
            },
            {
                "idx": 9, "speaker": "王秀琴", "cast": ["王秀琴", "陈桂芳"], "length": 141, "seed": 8109,
                "line": "桂芳姐你怎么摔地上了！快别动，我马上给明远打电话叫救护车！",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action urgent bright medium two-shot on the sunlit kitchen floor. Rushing in wearing her bright warm camel-yellow short jacket over cream turtleneck, 62-year-old neighbor Wang Xiuqin (S1) kneels quickly to cradle pale silent Chen Guifang (S2) in her arms while anxiously reaching for her phone with wide alarmed eyes.",
                    VOICE_NEIGHBOR, "panicked, warm-hearted, urgently loud and protective",
                    "桂芳姐你怎么摔地上了！快别动，我马上给明远打电话叫救护车！",
                    "Bright apartment acoustics, hurried footsteps and rustling jacket fabric.",
                    "Urgent emotional strings entering low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "陈桂芳", "cast": ["陈桂芳", "王秀琴"], "length": 158, "seed": 8110,
                "line": "秀琴……别打……别打扰明远……他周日也在加班，千万别吓着孩子……",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action heartbreaking bright tight close-up on the sunlit floor. Leaning weakly against anxious silent Wang Xiuqin (S2), pale 68-year-old Chen Guifang (S1) grips her neighbor's wrist tightly with trembling weathered fingers, tears brimming in her eyes as she pleads breathlessly while the dropped phone nearby still records.",
                    VOICE_MOTHER, "breathless, trembling, desperately pleading out of pure motherly love",
                    "秀琴……别打……别打扰明远……他周日也在加班，千万别吓着孩子……",
                    "Bright quiet kitchen acoustics, fragile ragged breathing and faint fabric rustle.",
                    "Deeply moving solo violin and aching piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8111,
                "line": "什么？！我妈低血糖晕倒送急诊了？！我现在马上买最近一班高铁回来！",
                "prompt": _h3_prompt(
                    SCENE_OFFICE_BRIGHT,
                    "live-action jarring dramatic close-up at the bright office window. Holding the phone tightly to his ear, 34-year-old Lu Mingyuan (S1) goes completely pale with widened horrified eyes, knocking his pen aside as he bolts upright from his desk chair in sheer panic.",
                    VOICE_SON, "shocked, panicked, voice cracking with sudden terror",
                    "什么？！我妈低血糖晕倒送急诊了？！我现在马上买最近一班高铁回来！",
                    "Bright modern office acoustics, abrupt chair scrape and clatter of dropped pen.",
                    "Intense dramatic cliffhanger strings and piano strike beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "title": "第2集：医院走廊外，他颤抖着点开那九条未读语音",
        "story_text": "赶回医院的陆明远得知母亲长期舍不得吃肉、严重低血糖晕倒，在走廊抱着母亲攒下的腊肉帆布袋，颤抖着一条条点开两个月来九条未读的 59 秒语音，听到最后一条倒地求别吵醒儿子加班时彻底崩溃痛哭。",
        "shots": [
            {
                "idx": 1, "speaker": "林医生", "cast": ["林医生", "陆明远"], "length": 141, "seed": 8201,
                "line": "陆先生，阿姨是严重低血糖叠加长期营养不良摔倒的，幸亏邻居发现得早。",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action clean bright medium two-shot in the sunlit hospital corridor. Wearing her crisp white doctor coat over pale-blue collared shirt with neat low ponytail and holding a clipboard, 38-year-old Dr. Lin (S1) speaks calmly yet gravely to anxious silent Lu Mingyuan (S2) standing on the right.",
                    VOICE_DOCTOR, "calm, clear, gently serious and compassionate",
                    "陆先生，阿姨是严重低血糖叠加长期营养不良摔倒的，幸亏邻居发现得早。",
                    "Clean bright hospital corridor acoustics, faint distant hallway ambiance.",
                    "Restrained solemn piano chord low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "王秀琴", "cast": ["王秀琴", "陆明远"], "length": 158, "seed": 8202,
                "line": "你妈天天舍不得给自己买肉吃，好东西全晒成腊肉给你寄，自己就啃馒头配咸菜！",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action emotional bright medium two-shot in the sunlit corridor. With glistening reddened eyes in her warm camel-yellow jacket, 62-year-old Wang Xiuqin (S1) presses a plump cream canvas tote bag firmly into stunned silent Lu Mingyuan's (S2) hands, scolding him gently out of heartfelt pity for his mother.",
                    VOICE_NEIGHBOR, "heartbroken, candidly reproachful, voice thick with caring emotion",
                    "你妈天天舍不得给自己买肉吃，好东西全晒成腊肉给你寄，自己就啃馒头配咸菜！",
                    "Clean bright hospital hallway acoustics, rustle of heavy canvas tote bag.",
                    "Aching emotional strings entering low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8203,
                "line": "妈怎么瘦成这样了……我整整半年没回过家……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action poignant bright close-up at the glass ward window. Hugging the canvas tote bag tightly against his chest in his light-grey blazer, 34-year-old Lu Mingyuan (S1) gazes through the sunlit glass pane at his frail mother resting peacefully inside, his eyes welling rapidly with guilty red-rimmed tears.",
                    VOICE_SON, "hushed, stunned, voice shaking with sudden overwhelming guilt",
                    "妈怎么瘦成这样了……我整整半年没回过家……",
                    "Quiet bright hospital corridor acoustics, soft trembling intake of breath.",
                    "Delicate heartbreaking solo piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8204,
                "line": "两个月……九条未读语音……我居然一条都没点开过……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action intimate bright medium close-up seated on the sunlit corridor bench. Looking down with shaking hands at his smartphone screen filled with unread green voice message bubbles and red notification dots, 34-year-old Lu Mingyuan (S1) stares in stricken silent horror as his thumb trembles over the top message.",
                    VOICE_SON, "low, trembling, deeply remorseful and choked",
                    "两个月……九条未读语音……我居然一条都没点开过……",
                    "Quiet bright hospital corridor acoustics, gentle soft screen tap.",
                    "Poignant melancholic cello and piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 158, "seed": 8205,
                "line": "明远啊，换季天干，嗓子疼就拿雪梨配冰糖小火炖二十分钟，妈慢点念，你照着煮。",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action warm sunlit memory flashback close-up in the bright home kitchen. Smiling tenderly in her warm dusty-rose cardigan and pale-blue apron while slowly stirring simmering snow pear soup and holding her smartphone close, 68-year-old Chen Guifang (S1) speaks lovingly and patiently as though teaching her child right beside her.",
                    VOICE_MOTHER, "infinitely warm, patient, slightly hoarse yet cheerfully loving",
                    "明远啊，换季天干，嗓子疼就拿雪梨配冰糖小火炖二十分钟，妈慢点念，你照着煮。",
                    "Warm sunlit home kitchen acoustics, gentle comforting bubble of pear soup.",
                    "Nostalgic warm piano and soft strings swelling tenderly beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "陆明远", "cast": ["陆明远"], "length": 124, "seed": 8206,
                "line": "妈……你那时候嗓子都哑了，还在教我煮梨汤……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action deeply moving bright close-up on the sunlit corridor bench. Holding the smartphone close to his ear with glistening cheeks, 34-year-old Lu Mingyuan (S1) bites his trembling lip as hot tears roll down onto his wrist while he taps the next voice message.",
                    VOICE_SON, "choked, softly crying, overwhelmed with tender regret",
                    "妈……你那时候嗓子都哑了，还在教我煮梨汤……",
                    "Quiet bright hospital corridor acoustics, soft muffled sniffle.",
                    "Aching slow piano and violin melody low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 158, "seed": 8207,
                "line": "明远别惦记妈，妈今天炖了大排骨吃得可香了！你在外头吃好穿暖比啥都强！",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action heart-wrenching bright memory flashback medium shot at the sunlit dining table. Sitting completely alone before a single modest bowl of plain white rice porridge and tiny dish of pickled vegetables, 68-year-old Chen Guifang (S1) holds her smartphone up and beams with the brightest loving white lie so her son will never worry.",
                    VOICE_MOTHER, "bright, joyfully reassuring, tenderly hiding her own frugality",
                    "明远别惦记妈，妈今天炖了大排骨吃得可香了！你在外头吃好穿暖比啥都强！",
                    "Bright quiet afternoon apartment acoustics, gentle clink of porcelain spoon.",
                    "Heart-melting bittersweet piano and warm strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8208,
                "line": "一碗白粥骗我说吃排骨……我连五十九秒都不肯听完啊……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action devastating bright medium close-up on the sunlit corridor bench. With the open canvas tote bag on his lap revealing neatly vacuum-packed cured pork and a glass jar of homemade pear syrup, 34-year-old Lu Mingyuan (S1) presses one hand over his streaming wet eyes and weeps openly in agonized remorse.",
                    VOICE_SON, "openly weeping, husky and deeply heartbroken",
                    "一碗白粥骗我说吃排骨……我连五十九秒都不肯听完啊……",
                    "Quiet bright hospital hallway acoustics, genuine choked crying breath.",
                    "Soaring heartbreaking cello and piano low beneath the emotional Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 158, "seed": 8209,
                "line": "秀琴别打电话……明远最近项目赶……别吵醒我儿子加班……等我缓口气就好……",
                "prompt": _h3_prompt(
                    SCENE_SUNLIT_KITCHEN,
                    "live-action devastating bright flashback tight close-up on the sunlit kitchen floor tiles. Lying weakly on her side next to the dropped smartphone recording her final 28-second voice note, pale 68-year-old Chen Guifang (S1) whispers urgently with tear-glistening eyes, thinking only of not disturbing her son's work.",
                    VOICE_MOTHER, "faint, gasping weakly, heartbreakingly selfless and loving",
                    "秀琴别打电话……明远最近项目赶……别吵醒我儿子加班……等我缓口气就好……",
                    "Bright close-mic room acoustics, soft labored breathing.",
                    "Devastating deeply moving strings swell low beneath the fragile Mandarin voice.",
                ),
            },
            {
                "idx": 10, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8210,
                "line": "妈！我真不是人！什么项目能比你重要啊……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action cathartic heartbreaking close-up on the sunlit hospital bench. Pressing the smartphone tightly against his forehead with both trembling hands, 34-year-old Lu Mingyuan (S1) bends forward in shaking tears, utterly broken open by his mother's final voice message.",
                    VOICE_SON, "sobbing, raw, fiercely remorseful and broken",
                    "妈！我真不是人！什么项目能比你重要啊……",
                    "Quiet bright hospital corridor acoustics, raw emotional sobbing.",
                    "Intense tear-jerking cello and piano crescendo low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "王秀琴", "cast": ["王秀琴", "陆明远"], "length": 158, "seed": 8211,
                "line": "行了孩子，你妈刚醒，第一句话还在问是不是把你从公司吵回来了——快进去吧。",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action warm bright medium two-shot in the sunlit hospital corridor. Standing gently beside seated tearful silent Lu Mingyuan (S2) in her camel-yellow jacket, 62-year-old Wang Xiuqin (S1) hands him a clean tissue and rests a comforting hand on his shoulder while gesturing kindly toward the bright open ward door.",
                    VOICE_NEIGHBOR, "warm, sighing gently, comforting and encouraging",
                    "行了孩子，你妈刚醒，第一句话还在问是不是把你从公司吵回来了——快进去吧。",
                    "Bright hospital hallway acoustics, soft rustle of tissue pack.",
                    "Gentle hopeful transition piano melody low beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "title": "第3集：他把妈妈置顶，每周日下午三点准时回家喝梨汤",
        "story_text": "明亮阳光病房里母子和解，陆明远当面取消免打扰把妈妈微信置顶并申请每月远程办公；一个月后的周日下午三点，阳光洒满老家厨房，陆明远系着围裙亲手熬好冰糖雪梨汤陪母亲当面聊天，温暖治愈圆满大结局。",
        "shots": [
            {
                "idx": 1, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 141, "seed": 8301,
                "line": "明远？你怎么真请假回来了……妈就是低血糖老毛病，没耽误你开会吧？",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action luminous bright morning close-up on the crisp white hospital bed. Propped gently against white pillows bathed in soft morning sunlight in light hospital pajamas over her warm dusty-rose cardigan draped on her shoulders, 68-year-old Chen Guifang (S1) looks up at her arriving son with a timid apologetic loving smile.",
                    VOICE_MOTHER, "soft, gently apologetic, warm and worried about inconveniencing her son",
                    "明远？你怎么真请假回来了……妈就是低血糖老毛病，没耽误你开会吧？",
                    "Bright peaceful morning hospital ward acoustics, faint gentle breeze outside window.",
                    "Warm delicate healing piano melody low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "陆明远", "cast": ["陆明远", "陈桂芳"], "length": 158, "seed": 8302,
                "line": "妈，对不起！两个月九条语音我一条没听，刚才在门外全听完了……",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action deeply touching bright medium close two-shot beside the sunlit hospital bed. Kneeling closely by the bedside, 34-year-old Lu Mingyuan (S1) clasps silent Chen Guifang's (S2) frail hand tenderly between both of his hands, looking up with glistening red-rimmed eyes full of sincere repentance.",
                    VOICE_SON, "sincerely tearful, softly choked, deeply apologetic and loving",
                    "妈，对不起！两个月九条语音我一条没听，刚才在门外全听完了……",
                    "Bright peaceful sunlit hospital ward acoustics, soft emotional breath.",
                    "Heartwarming tender piano and warm cello low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "陈桂芳", "cast": ["陈桂芳", "陆明远"], "length": 158, "seed": 8303,
                "line": "傻孩子，三十多岁还哭鼻子？妈知道你忙，发语音就是想跟你说说话，不怪你。",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action heart-melting bright close two-shot in morning sunlight. Reaching out gently with her un-bandaged weathered hand, 68-year-old Chen Guifang (S1) wipes a teardrop tenderly from bowed silent Lu Mingyuan's (S2) cheek, smiling through shimmering loving tears with unconditional maternal grace.",
                    VOICE_MOTHER, "infinitely gentle, smiling fondly through happy tears, forgiving and comforting",
                    "傻孩子，三十多岁还哭鼻子？妈知道你忙，发语音就是想跟你说说话，不怪你。",
                    "Bright quiet sunlit hospital room acoustics, soft tender chuckle.",
                    "Luminous heartwarming strings and gentle piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "陆明远", "cast": ["陆明远", "陈桂芳"], "length": 158, "seed": 8304,
                "line": "妈你看好了！我把你置顶第一位，以后你不管发十条五十九秒，我第一时间就听！",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action bright uplifting medium close-up by the sunlit bed. Holding his smartphone proudly in front of smiling silent Chen Guifang (S2), 34-year-old Lu Mingyuan (S1) taps off mute and pins his mother's chat to the very top of his screen with a bright tearful earnest grin.",
                    VOICE_SON, "earnest, bright, warmly resolved with happy tears in his voice",
                    "妈你看好了！我把你置顶第一位，以后你不管发十条五十九秒，我第一时间就听！",
                    "Bright hospital ward acoustics, crisp cheerful phone notification chime.",
                    "Uplifting bright acoustic piano and gentle warm strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "林医生", "cast": ["林医生"], "length": 141, "seed": 8305,
                "line": "阿姨恢复得不错，回家按时吃高蛋白营养餐，最重要的呀，得多陪陪她聊天解闷。",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action bright cheerful medium close-up at the sunlit ward doorway. Wearing her crisp white coat over pale-blue shirt, 38-year-old Dr. Lin (S1) smiles warmly holding her medical chart as morning daylight fills the clean ward behind her.",
                    VOICE_DOCTOR, "warm, reassuring, pleasantly smiling with gentle wisdom",
                    "阿姨恢复得不错，回家按时吃高蛋白营养餐，最重要的呀，得多陪陪她聊天解闷。",
                    "Bright cheerful morning hospital ward acoustics.",
                    "Warm light hopeful piano melody low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "陆明远", "cast": ["陆明远"], "length": 158, "seed": 8306,
                "line": "林医生放心，我申请了每月远程办公一周。以后周日下午三点，我不听语音了，直接回来陪你喝梨汤！",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action radiant bright close-up by the sunlit hospital bed. Looking warmly toward his mother with clear determined smiling eyes in his light-grey blazer, 34-year-old Lu Mingyuan (S1) makes his heartfelt promise with unmistakable sincerity.",
                    VOICE_SON, "steady, warm, joyful, deeply reassuring and sincere",
                    "林医生放心，我申请了每月远程办公一周。以后周日下午三点，我不听语音了，直接回来陪你喝梨汤！",
                    "Bright sunlit hospital room acoustics.",
                    "Swelling uplifting warm strings and bright piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 141, "seed": 8307,
                "line": "真的呀？那说好了！出院回家妈教你熬正宗冰糖雪梨，以后你一个人在外头也能喝上热乎的！",
                "prompt": _h3_prompt(
                    SCENE_HOSPITAL_BRIGHT,
                    "live-action radiant sunlit close-up on the hospital bed. Bathed in bright morning window light, 68-year-old Chen Guifang (S1) lights up with pure childlike delight, nodding eagerly with joyful sparkling tears and a beaming motherly smile.",
                    VOICE_MOTHER, "delighted, beaming with pure joy, warmly animated and happy",
                    "真的呀？那说好了！出院回家妈教你熬正宗冰糖雪梨，以后你一个人在外头也能喝上热乎的！",
                    "Bright cheerful morning ward acoustics, soft happy laugh.",
                    "Radiant joyful acoustic guitar and warm piano low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "陆明远", "cast": ["陆明远"], "length": 141, "seed": 8308,
                "line": "妈！快尝尝我按你第一条语音熬的冰糖雪梨，甜度合不合你胃口！",
                "prompt": _h3_prompt(
                    SCENE_REUNION_GOLDEN,
                    "live-action vibrant golden-sunlit medium shot in the bright home kitchen one month later at 3:00 PM Sunday. Wearing his casual navy shirt with his mother's clean pale-blue checkered apron tied around his waist, 34-year-old Lu Mingyuan (S1) happily ladles steaming golden rock-sugar pear soup into blue-and-white porcelain bowls and glances over his shoulder with a bright beaming grin.",
                    VOICE_SON, "playful, cheerful, overflowing with warm family happiness",
                    "妈！快尝尝我按你第一条语音熬的冰糖雪梨，甜度合不合你胃口！",
                    "Bright cozy sunlit home kitchen acoustics, gentle clink of porcelain soup ladle and warm simmering pot.",
                    "Uplifting sunny acoustic piano and golden strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "陈桂芳", "cast": ["陈桂芳"], "length": 124, "seed": 8309,
                "line": "哎哟，比妈熬得还清甜！咱们明远真是听进去啦！",
                "prompt": _h3_prompt(
                    SCENE_REUNION_GOLDEN,
                    "live-action radiant bright close-up at the sunlit wooden dining table. Wearing her warm dusty-rose cardigan over cream floral shirt with healthy rosy cheeks, 68-year-old Chen Guifang (S1) takes a warm spoonful of steaming pear soup from her porcelain bowl and beams with proud joyful laughter.",
                    VOICE_MOTHER, "proud, delighted, laughing warmly with sparkling eyes",
                    "哎哟，比妈熬得还清甜！咱们明远真是听进去啦！",
                    "Bright sunlit dining room acoustics, gentle clink of porcelain spoon and warm happy laughter.",
                    "Sweet heartwarming bright piano and gentle strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "陆明远", "cast": ["陆明远", "陈桂芳"], "length": 158, "seed": 8310,
                "line": "妈，以后每周日下午三点，你不用再对着空屋子发五十九秒语音了——有话咱当面慢慢说。",
                "prompt": _h3_prompt(
                    SCENE_REUNION_GOLDEN,
                    "live-action heartwarming bright medium two-shot at the sunlit dining table with two steaming bowls of pear soup and a sunny wall clock reading 3:00 PM behind them. Sitting closely beside smiling silent Chen Guifang (S2) with his arm warmly around her shoulder, 34-year-old Lu Mingyuan (S1) looks fondly at his mother with serene lasting love.",
                    VOICE_SON, "deeply warm, tender, relaxed and joyfully devoted",
                    "妈，以后每周日下午三点，你不用再对着空屋子发五十九秒语音了——有话咱当面慢慢说。",
                    "Warm sunlit peaceful home room acoustics, gentle peaceful breeze.",
                    "Rich luminous golden-hour strings and piano rising gently beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "陈桂芳", "cast": ["陈桂芳", "陆明远"], "length": 141, "seed": 8311,
                "line": "做父母的其实图什么呀，不过就是孩子平平安安，常有回音。",
                "prompt": _h3_prompt(
                    SCENE_REUNION_GOLDEN,
                    "live-action iconic radiant golden-sunlit grand finale portrait at the bright dining table. Camera glides back smoothly as 68-year-old Chen Guifang (S1) rests her silver-haired head fondly near smiling silent Lu Mingyuan's (S2) shoulder while both hold warm steaming bowls of pear soup bathed in luminous 3:00 PM golden sunshine, smiling warmly toward camera with timeless maternal peace.",
                    VOICE_MOTHER, "deeply peaceful, warmly resonant, glowing with serene maternal happiness",
                    "做父母的其实图什么呀，不过就是孩子平平安安，常有回音。",
                    "Warm luminous sunlit home acoustics, peaceful afternoon warmth.",
                    "Deeply moving radiant golden-hour orchestral strings and piano resolving into a warm glowing finale chord beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
]


def stage_3min_to_pod(allow_missing_kf: bool = False):
    """在线上演播台同步《周日下午三点的未读语音》项目、4 角色与 3 集 33 镜（约 3 分 19 秒），并上传已就绪的关键帧（0 GPU 消耗）。"""
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    mkdir_cmds = [f"mkdir -p {POD_WORK}", f"mkdir -p /data/filmkit/films/{SERIES_SLUG}/assets"]
    for ep in EPISODES:
        mkdir_cmds.append(f"mkdir -p /data/filmkit/films/{SERIES_SLUG}_{ep['slug']}/keyframes /data/filmkit/films/{SERIES_SLUG}_{ep['slug']}/clips_h3")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "sh", "-c", " && ".join(mkdir_cmds)], check=True)

    uploaded_chars = 0
    for ch in CHARACTERS_SPEC:
        p = assets_dir / ch["asset"]
        if p.is_file() and p.stat().st_size > 20_000:
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(p), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}/assets/{ch['asset']}"], check=True)
            uploaded_chars += 1
        elif not allow_missing_kf:
            raise FileNotFoundError(f"Missing character sheet: {p}")

    uploaded_kfs = 0
    for ep in EPISODES:
        slug = ep["slug"]
        for s in ep["shots"]:
            src = LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{s['idx']:02d}.jpg"
            if src.is_file() and src.stat().st_size > 20_000:
                dst = f"/data/filmkit/films/{SERIES_SLUG}_{slug}/keyframes/shot_{s['idx']:02d}.jpg"
                subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:{dst}"], check=True)
                uploaded_kfs += 1
            elif not allow_missing_kf:
                raise FileNotFoundError(f"Missing keyframe: {src}")

    seed_payload = {
        "series_name": SERIES_NAME,
        "series_slug": SERIES_SLUG,
        "characters": [
            dict(ch, has_asset=bool((assets_dir / ch["asset"]).is_file() and (assets_dir / ch["asset"]).stat().st_size > 20_000))
            for ch in CHARACTERS_SPEC
        ],
        "episodes": [
            {
                "num": ep["num"],
                "slug": ep["slug"],
                "title": ep["title"],
                "story_text": ep["story_text"],
                "shots": [
                    {
                        "idx": s["idx"],
                        "speaker": s["speaker"],
                        "cast": s["cast"],
                        "line": s["line"],
                        "duration": round(s["length"] / 24.0, 2),
                        "prompt": s["prompt"],
                        "has_kf": bool((LOCAL_SERIES_DIR / ep["slug"] / "keyframes" / f"shot_{s['idx']:02d}.jpg").is_file()),
                    }
                    for s in ep["shots"]
                ],
            }
            for ep in EPISODES
        ],
    }
    Path("/tmp/sunday3pm_seed.json").write_text(json.dumps(seed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/sunday3pm_seed.json", f"memento/{pod}:{POD_WORK}/seed.json"], check=True)

    init_py = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore

data = json.loads(Path('{POD_WORK}/seed.json').read_text(encoding='utf-8'))
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
projs = s.list_projects()
proj = next((p for p in projs if p['slug'] == data['series_slug']), None)
if not proj:
    proj = s.create_project(
        name=data['series_name'],
        slug=data['series_slug'],
        style='Contemporary realistic mainland Chinese family drama, bright sunlit natural lighting, authentic warm skin texture, 85mm cinema lens',
        aspect='vertical',
        default_engine='h3',
        preset='live_action_drama',
    )
pid = proj['id']

existing_chars = {{c['name']: c for c in s.list_characters(pid)}}
for ch in data['characters']:
    ref_rel = f"films/{{data['series_slug']}}/assets/{{ch['asset']}}" if ch.get('has_asset') else ''
    if ch['name'] in existing_chars:
        s.update_character(existing_chars[ch['name']]['id'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)
    else:
        s.create_character(pid, name=ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)

existing_eps = {{e['slug']: e for e in s.list_episodes(pid)}}
ep_ids = {{}}
for ep in data['episodes']:
    slug = ep['slug']
    if slug in existing_eps:
        eid = existing_eps[slug]['id']
        s.update_episode(eid, title=ep['title'], story_text=ep['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
    else:
        e = s.create_episode(pid, title=ep['title'], slug=slug, aspect='vertical', engine='h3', subtitle_preset='cinema_sub', story_text=ep['story_text'], export_profile='clean_film')
        eid = e['id']
    ep_ids[slug] = eid
    shots_in = [
        {{
            'shot_type': 'comfy',
            'duration': sh['duration'],
            'motion': 'none',
            'cast': sh['cast'],
            'dialogue': f"{{sh['speaker']}}：{{sh['line']}}",
            'subtitle': sh['line'],
            'prompt': sh['prompt'],
        }}
        for sh in ep['shots']
    ]
    created_shots = s.replace_episode_shots(eid, shots_in)
    for sh, sh_meta in zip(created_shots, ep['shots']):
        if sh_meta.get('has_kf'):
            idx = sh['sort_order']
            s.add_shot_candidate(sh['id'], path=f"films/{{data['series_slug']}}_{{slug}}/keyframes/shot_{{idx:02d}}.jpg", kind='image', source='gemini_sunday3pm_kf')

s.close()
print('SUNDAY3PM_META:' + json.dumps({{'project_id': pid, 'episode_ids': ep_ids}}, ensure_ascii=False))
"""
    out = subprocess.check_output(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], text=True)
    meta = None
    for line in out.splitlines():
        if line.startswith("SUNDAY3PM_META:"):
            meta = json.loads(line.split("SUNDAY3PM_META:", 1)[1])
            break
    if not meta:
        raise RuntimeError(f"初始化《周日下午三点的未读语音》演播台项目失败: {out}")
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    total_sec = sum(s["length"] for ep in EPISODES for s in ep["shots"]) / 24.0
    total_shots = sum(len(ep["shots"]) for ep in EPISODES)
    print(f"[stage-sunday3pm] 已同步线上演播台 3 集 {total_shots} 镜（预计总长 {total_sec:.1f}s ≈ {int(total_sec//60)}分{int(total_sec%60):02d}秒，角色图 {uploaded_chars}/4，关键帧 {uploaded_kfs}/{total_shots}）: {meta}", flush=True)
    return meta


def boot_colab_and_launch_daemon(with_upscale: bool = False, sr_only: bool = False):
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=120.0))
        if "true" not in conn.lower():
            raise RuntimeError(f"Colab browser connect failed: {conn}")
        cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []

        def run_cell(idx: int, code: str, marker: str, timeout: float):
            nonlocal cells
            if idx < len(cells) and cells[idx].get("cell_type") == "code" and cells[idx].get("id"):
                cid = cells[idx]["id"]
                mcp.call_tool("update_cell", {"cellId": cid, "content": code}, timeout=20.0)
            else:
                res = mcp.call_tool("add_code_cell", {"cellIndex": idx, "language": "python", "code": code}, timeout=20.0)
                cid = json.loads(compute._extract_mcp_text(res))["newCellId"]
                cells.append({"id": cid, "cell_type": "code"})
            r = mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=timeout)
            out, err = compute._extract_cell_stdout(r)
            if err:
                raise RuntimeError(f"Colab cell error: {err}\n{out[-600:]}")
            parsed = compute._parse_marker_json(out, marker)
            if parsed is None:
                raw_txt = compute._extract_mcp_text(r)
                raise RuntimeError(f"Marker {marker} missing.\nSTDOUT:\n{out[-800:]}\nRAW:\n{raw_txt[-800:]}")
            return parsed

        env_banner = (
            "# ==================================================================\n"
            "# 【FILMKIT 当前绑定标签页 · 周日下午三点的未读语音】请切换为 G4 (96GB) 或 A100 (80GB)！\n"
            "# ==================================================================\n"
        )
        min_vram_gb = float(os.environ.get("FILMKIT_MIN_VRAM_GB", "38.0"))
        env_code = env_banner + base_mod._build_env_check_code()

        def wait_for_target_gpu() -> dict:
            cur = run_cell(0, env_code, "FILMKIT_ENV:", 180.0)
            print(f"[colab] ENV: {cur}", flush=True)
            deadline = time.time() + 900.0
            while not (cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= min_vram_gb):
                if time.time() > deadline:
                    raise RuntimeError(f"AWAITING_GPU_TIMEOUT: 请在 Colab 切换为 >= {min_vram_gb:.0f}GB GPU (G4/A100) 后重试。")
                if cur.get("has_gpu"):
                    print(f"[colab] AWAITING_BIG_GPU: 检测到 {cur.get('gpu')} ({cur.get('vram_total_gb')}GB < {min_vram_gb:.0f}GB)，等待切换 G4/A100…", flush=True)
                else:
                    print("[colab] AWAITING_GPU: 当前为 CPU 运行时，请在 Chrome 绑定页切换为 G4 (96GB) 或 A100 (80GB)…", flush=True)
                time.sleep(5.0)
                try:
                    nonlocal cells
                    cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []
                    cur = run_cell(0, env_code, "FILMKIT_ENV:", 90.0)
                    if cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= min_vram_gb:
                        print(f"[colab] GPU_DETECTED: {cur}", flush=True)
                except Exception as exc:
                    print(f"[colab] WAIT_GPU_RETRY: {exc}", flush=True)
                    cur = {"has_gpu": False, "vram_total_gb": 0.0}
            return cur

        env = wait_for_target_gpu()
        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            extra_torch_fix = "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"

        bundles = ["seedvr2_fp16"] if sr_only else (["h3", "h3_ref2va", "seedvr2_fp16"] if with_upscale else ["h3", "h3_ref2va"])
        setup_code = compute._build_setup_code(bundles, use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False)
        setup_info = None
        for attempt in range(3):
            print(f"[colab] Setup ComfyUI + {bundles} (Blackwell native SDPA + 20-step dual-worker) [try {attempt+1}/3]...", flush=True)
            try:
                setup_info = run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1500.0)
                break
            except Exception as exc:
                print(f"[colab] SETUP_RETRY ({attempt+1}/3): {exc}", flush=True)
                if attempt == 2:
                    raise
                time.sleep(5.0)
                env = wait_for_target_gpu()
        print(f"[colab] SETUP DONE: models={len(setup_info.get('models', []))}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

        enable_dual = bool(float(env.get("vram_total_gb") or 0) >= 75.0)
        token = secrets.token_urlsafe(24)
        ready = run_cell(2, base_mod._build_dual_launch_code(token, enable_dual), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        ready["with_upscale"] = with_upscale or sr_only
        ready["sr_only"] = sr_only
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']} vram={ready['vram_total_gb']}GB dual={ready['dual_workers']}", flush=True)
    finally:
        mcp.close()

    launch_pod_daemon_from_session(ready)


def launch_pod_daemon_from_session(ready: dict):
    SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
    kube, pod = base_mod._kube_pod()
    manifest = {
        "series_slug": SERIES_SLUG,
        "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in EPISODES],
    }
    Path("/tmp/sunday3pm_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/sunday3pm_manifest.json", f"memento/{pod}:{POD_WORK}/manifest.json"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(SESSION_FILE), f"memento/{pod}:{POD_WORK}/session.json"], check=True)

    daemon_code = f'''
import concurrent.futures, json, os, queue, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

WORK = Path("{POD_WORK}")
MANIFEST = json.loads((WORK / "manifest.json").read_text(encoding="utf-8"))
SESSION = json.loads((WORK / "session.json").read_text(encoding="utf-8"))
SERIES_PREFIX = MANIFEST["series_slug"]
COMFY_URLS = SESSION["comfy_urls"]
CONTROL_URL = SESSION["control_url"]
CONTROL_TOKEN = SESSION["control_token"]
WITH_UPSCALE = bool(SESSION.get("with_upscale", False))
ANCHOR_DIR = WORK / "voice_anchors"
ANCHOR_DIR.mkdir(parents=True, exist_ok=True)

def log(msg: str):
    print(f"[{{time.strftime('%H:%M:%S')}}] {{msg}}", flush=True)

def shutdown_colab():
    # 停 Colab 计费统一走 filmkit.serve.colab_release：发停机后核实机器真的释放，没停掉会大声报错
    from filmkit.serve.colab_release import release_colab
    return release_colab(CONTROL_URL, CONTROL_TOKEN, log=log)

def upload_unique(host: str, src: Path, unique_name: str) -> str:
    stage = Path("/tmp/sunday3pm_unique_uploads")
    stage.mkdir(parents=True, exist_ok=True)
    dst = stage / unique_name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        dst.write_bytes(src.read_bytes())
    c = ComfyClient(host, timeout=180)
    for attempt in range(3):
        try:
            up = c.upload(dst)
            return up["name"] if isinstance(up, dict) else str(up)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {{unique_name}}")

def main():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    t_all = time.time()
    try:
        workers = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    if not SESSION.get("sr_only"):
                        m_fl, _ = graphs.resolve_all(c, {{"engine": "h3", "upscale_model": "7b_fp16"}}, with_upscale=WITH_UPSCALE)
                        ref2va_unet = graphs.resolve_ref2va_model(c)
                        m_ref = None
                        if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                            m_ref, _ = graphs.resolve_all(c, {{"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "upscale_model": "7b_fp16"}}, with_upscale=False)
                    else:
                        m_fl, _ = graphs.resolve_all(c, {{"engine": "external", "upscale_model": "7b_fp16"}}, with_upscale=True)
                        m_ref = None
                    workers.append({{"wi": wi, "tag": f"W{{wi+1}}", "host": host, "client": c, "models_fl": m_fl, "models_ref": m_ref}})
                    log(f"[W{{wi+1}}] READY {{host}} | ref2va={{bool(m_ref)}}")
                    break
                except Exception as e:
                    log(f"[W{{wi+1}}] WAIT_TUNNEL ({{attempt+1}}/40): {{e}}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {{wi+1}} tunnel timeout")

        ep_items, all_shots = {{}}, []
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/{{SERIES_PREFIX}}_{{slug}}")
            (ep_dir / "clips_h3").mkdir(parents=True, exist_ok=True)
            lst = []
            for s in ep["shots"]:
                item = {{
                    "slug": slug, "idx": s["idx"], "speaker": s["speaker"],
                    "length": s["length"], "seed": s["seed"], "prompt": s["prompt"],
                    "kf": ep_dir / "keyframes" / f"shot_{{s['idx']:02d}}.jpg",
                    "raw": ep_dir / "clips_h3" / f"shot_{{s['idx']:02d}}_h3_raw.mp4",
                    "sr": ep_dir / "clips_h3" / f"shot_{{s['idx']:02d}}_1080p_seedvr2.mp4",
                }}
                lst.append(item)
                all_shots.append(item)
            ep_items[slug] = lst

        total = len(all_shots)
        done_set = set()
        for it in all_shots:
            if it["raw"].is_file() and it["raw"].stat().st_size > 200_000 and vid.mp4_valid(it["raw"], ff, fp):
                done_set.add((it["slug"], it["idx"]))
        done_h3 = [len(done_set)]
        ep_h3_counts = {{slug: sum(1 for x in lst if (x["slug"], x["idx"]) in done_set) for slug, lst in ep_items.items()}}
        log(f"=== SUNDAY3PM STAGE 1 (DUAL-H3 20-STEP): {{done_h3[0]}}/{{total}} done across {{len(workers)}} workers ===")

        anchor_lock = threading.Lock()
        anchors = {{}}
        for spk_wav in ANCHOR_DIR.glob("*.wav"):
            if spk_wav.stat().st_size > 16_000:
                anchors[spk_wav.stem] = spk_wav
        uploaded_anchor_cache = {{}}

        def _get_worker_audio_name(w, speaker):
            with anchor_lock:
                wav = anchors.get(speaker)
            if not wav or not wav.is_file() or not w["models_ref"]:
                return None
            ck = (w["wi"], speaker)
            with anchor_lock:
                if ck in uploaded_anchor_cache:
                    return uploaded_anchor_cache[ck]
            nm = upload_unique(w["host"], wav, f"sun3_anchor_{{w['tag']}}_{{speaker}}.wav")
            with anchor_lock:
                uploaded_anchor_cache[ck] = nm
            return nm

        def _maybe_save_anchor(speaker, mp4_path):
            if not speaker:
                return
            with anchor_lock:
                if speaker in anchors:
                    return
            dst = ANCHOR_DIR / f"{{speaker}}.wav"
            try:
                res = vid.extract_voice_anchor(ff, mp4_path, dst)
                if res and res.is_file():
                    with anchor_lock:
                        anchors[speaker] = res
                    log(f"[VOICE_ANCHOR] LOCKED {{speaker}} -> {{res.name}} ({{res.stat().st_size//1024}} KB)")
            except Exception as e:
                log(f"[VOICE_ANCHOR] skip {{speaker}}: {{e}}")

        def _run_one_h3(w, it):
            key = (it["slug"], it["idx"])
            if key in done_set:
                return
            kf_name = upload_unique(w["host"], it["kf"], f"sun3_{{w['tag']}}_{{it['slug']}}_kf_{{it['idx']:02d}}.jpg")
            au_name = _get_worker_audio_name(w, it["speaker"])
            prompt_txt = it["prompt"]
            cfg_h3 = {{"width": 576, "height": 1024, "fps": 24, "steps": 20, "sampler": "res_multistep", "scheduler": "simple", "h3_safe_sage_attention": False}}
            if au_name and w["models_ref"]:
                if "<Audio 1>" not in prompt_txt:
                    prompt_txt = prompt_txt.replace("<Picture 1> (from [Shot 1]) is fully referenced.", "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).")
                g = graphs.h3_reference_graph(cfg_h3, w["models_ref"], prompt_txt, it["seed"], it["length"], [], f"sun3_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}_ref", ref_audio_names=[au_name], first_frame=kf_name)
                mode_tag = "ref2va+20s"
            else:
                g = graphs.h3_graph(cfg_h3, w["models_fl"], prompt_txt, it["seed"], it["length"], f"sun3_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}_fl", first_frame=kf_name)
                mode_tag = "fl2va+20s"
            t0 = time.time()
            pid = w["client"].submit(g)
            log(f"[{{w['tag']}} {{it['slug']}} s{{it['idx']:02d}}] SUBMITTED ({{mode_tag}}, {{it['length']}}f) pid={{pid}}")
            entry = w["client"].wait(pid, timeout=1800)
            outs = w["client"].outputs(entry, kinds=("videos", "gifs", "images"))
            if not outs:
                raise RuntimeError("no video output")
            w["client"].download(outs[0], it["raw"])
            if not vid.mp4_valid(it["raw"], ff, fp):
                raise RuntimeError("invalid mp4")
            _maybe_save_anchor(it["speaker"], it["raw"])
            with anchor_lock:
                done_set.add(key)
                done_h3[0] += 1
                cnt = done_h3[0]
                ep_h3_counts[it["slug"]] += 1
                ep_c = ep_h3_counts[it["slug"]]
            log(f"[{{w['tag']}} {{it['slug']}} s{{it['idx']:02d}}] DONE {{it['raw'].stat().st_size/1024/1024:.2f}} MB in {{time.time()-t0:.1f}}s [{{cnt}}/{{total}}]")
            if ep_c == len(ep_items[it["slug"]]):
                log(f"=== EPISODE_H3_READY: {{it['slug'].upper()}} ===")
                (WORK / f"READY_H3_{{it['slug']}}.marker").write_text(str(time.time()), encoding="utf-8")

        if len(workers) >= 2:
            warm_pairs = []
            if ("ep01", 1) not in done_set:
                warm_pairs.append((workers[0], ep_items["ep01"][0]))
            if ("ep01", 2) not in done_set:
                warm_pairs.append((workers[1], ep_items["ep01"][1]))
            if warm_pairs:
                log(f"=== VOICE ANCHOR WARMUP ({{len(warm_pairs)}} parallel shots) ===")
                w2_oom = False
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(warm_pairs)) as ex:
                    def _wr(w_a, it_a):
                        if w_a["wi"] > 0:
                            time.sleep(10)
                        return _run_one_h3(w_a, it_a)
                    futs = {{ex.submit(_wr, w, it): (w, it) for w, it in warm_pairs}}
                    for fut in concurrent.futures.as_completed(futs):
                        w, it = futs[fut]
                        try:
                            fut.result()
                        except Exception as e:
                            log(f"[WARMUP WARN {{w['tag']}}]: {{e}}")
                            if w["wi"] > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                                w2_oom = True
                if w2_oom:
                    workers = workers[:1]

        shot_q = queue.Queue()
        for ep in MANIFEST["episodes"]:
            for it in ep_items[ep["slug"]]:
                if (it["slug"], it["idx"]) not in done_set:
                    shot_q.put(it)

        w2_off = threading.Event()
        errors, err_lock = [], threading.Lock()
        def h3_worker(w):
            if w["wi"] > 0:
                time.sleep(4)
            while True:
                if w["wi"] > 0 and w2_off.is_set():
                    return
                try:
                    it = shot_q.get_nowait()
                except queue.Empty:
                    return
                last_err = None
                for retry in range(3):
                    try:
                        run_it = dict(it, seed=int(it["seed"]) + retry * 1000) if retry > 0 else it
                        _run_one_h3(w, run_it)
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[{{w['tag']}} {{it['slug']}} s{{it['idx']:02d}}] WARN retry {{retry+1}}: {{e}}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            try:
                                w["client"].free()
                            except Exception:
                                pass
                            if w["wi"] > 0:
                                w2_off.set()
                                shot_q.put(it)
                                return
                        time.sleep(5)
                if last_err is not None:
                    with err_lock:
                        errors.append(f"{{it['slug']}} s{{it['idx']:02d}}: {{last_err}}")
                    return

        threads = [threading.Thread(target=h3_worker, args=(w,), daemon=True) for w in workers]
        for t in threads: t.start()
        for t in threads: t.join()
        if errors:
            raise RuntimeError("; ".join(errors))

        log(f"=== SUNDAY3PM STAGE 1 COMPLETE ({{total}}/{{total}}) in {{(time.time()-t_all)/60:.1f}} min ===")
        if not WITH_UPSCALE:
            (WORK / "DONE.marker").write_text(json.dumps({{"ok": True, "mode": "h3_only", "elapsed_min": round((time.time()-t_all)/60, 2)}}), encoding="utf-8")
            (WORK / "ERROR.marker").unlink(missing_ok=True)
            return

        for w in workers:
            try: w["client"].free()
            except Exception: pass
        time.sleep(3)
        todo_sr = [it for it in all_shots if not (it["sr"].is_file() and it["sr"].stat().st_size > 1_000_000 and vid.mp4_valid(it["sr"], ff, fp))]
        q_sr = queue.Queue()
        for it in todo_sr: q_sr.put(it)
        sr_w2_off = threading.Event()
        sr_done = [total - len(todo_sr)]
        cfg_sr = {{"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab", "vae_tile_size": 1088, "vae_overlap": 64, "vae_temporal_size": 48 if len(workers) >= 2 else 64, "vae_temporal_overlap": 8, "chunk_overlap": 2}}
        cfg_sr_safe = dict(cfg_sr, vae_tile_size=512, vae_overlap=128, vae_temporal_size=32)

        def sr_worker(w):
            if w["wi"] > 0:
                time.sleep(10)
            while True:
                if w["wi"] > 0 and sr_w2_off.is_set():
                    return
                try:
                    it = q_sr.get_nowait()
                except queue.Empty:
                    return
                last_err = None
                for retry in range(3):
                    try:
                        t0 = time.time()
                        up_nm = upload_unique(w["host"], it["raw"], f"sun3_sr_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}.mp4")
                        g = graphs.seedvr2_graph(cfg_sr if retry == 0 else cfg_sr_safe, w["models_fl"], up_nm, f"sun3_sr_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}")
                        pid = w["client"].submit(g)
                        entry = w["client"].wait(pid, timeout=2400)
                        outs = w["client"].outputs(entry, kinds=("videos", "gifs", "images"))
                        if not outs:
                            raise RuntimeError("no sr output")
                        w["client"].download(outs[0], it["sr"])
                        if not vid.mp4_valid(it["sr"], ff, fp):
                            raise RuntimeError("invalid sr mp4")
                        with anchor_lock:
                            sr_done[0] += 1
                            cnt = sr_done[0]
                        log(f"[SR {{w['tag']}} {{it['slug']}} s{{it['idx']:02d}}] DONE in {{time.time()-t0:.1f}}s [{{cnt}}/{{total}}]")
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[SR {{w['tag']}} {{it['slug']}} s{{it['idx']:02d}}] WARN retry {{retry+1}}: {{e}}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            try: w["client"].free()
                            except Exception: pass
                            if w["wi"] > 0:
                                sr_w2_off.set()
                                q_sr.put(it)
                                return
                        time.sleep(5)
                if last_err is not None:
                    with err_lock:
                        errors.append(f"SR {{it['slug']}} s{{it['idx']:02d}}: {{last_err}}")
                    return

        sr_threads = [threading.Thread(target=sr_worker, args=(w,), daemon=True) for w in workers]
        for t in sr_threads: t.start()
        for t in sr_threads: t.join()
        if errors:
            raise RuntimeError("; ".join(errors))
        log(f"ALL_3_EPISODES_33_SHOTS_1080P_DONE in {{(time.time()-t_all)/60:.1f}} min")
        (WORK / "DONE.marker").write_text(json.dumps({{"ok": True, "mode": "1080p", "elapsed_min": round((time.time()-t_all)/60, 2)}}), encoding="utf-8")
        (WORK / "ERROR.marker").unlink(missing_ok=True)
    except Exception as e:
        log(f"FATAL_ERROR: {{e}}")
        (WORK / "ERROR.marker").write_text(str(e), encoding="utf-8")
        raise
    finally:
        shutdown_colab()

if __name__ == "__main__":
    main()
'''
    Path("/tmp/sunday3pm_pod_daemon.py").write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/sunday3pm_pod_daemon.py", f"memento/{pod}:{POD_WORK}/pod_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{POD_WORK}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING SUNDAY3PM DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{POD_WORK}/pod_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_SUNDAY3PM_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{POD_WORK}/daemon.log', errors='replace').read().splitlines()[-10:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def master_3min(use_1080p: bool = False, target_eps: list[int] | None = None, build_full: bool = True):
    """压制 3 集纯净分集版（每集 ~66s）+ 微信视频号 3 分 19 秒完整微电影版，同步回写线上演播台。"""
    kube, pod = base_mod._kube_pod()
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    proj_id = meta["project_id"]
    ep_ids = meta["episode_ids"]

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w_out, h_out = (1080, 1920) if use_1080p else (576, 1024)
    tag = "1080p" if use_1080p else "nosr"
    clip_suffix = "1080p_seedvr2.mp4" if use_1080p else "h3_raw.mp4"
    min_bytes = 1_000_000 if use_1080p else 200_000

    for ep in EPISODES:
        if target_eps and ep["num"] not in target_eps:
            continue
        slug = ep["slug"]
        ep_id = ep_ids[slug]
        local_out = LOCAL_SERIES_DIR / slug
        local_clips = local_out / f"clips_{tag}"
        local_clips.mkdir(parents=True, exist_ok=True)
        pod_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_{slug}"

        for s in ep["shots"]:
            idx = s["idx"]
            dst_local = local_clips / f"shot_{idx:02d}_{clip_suffix}"
            if not (dst_local.is_file() and dst_local.stat().st_size > min_bytes):
                src_pod = f"{pod_ep_dir}/clips_h3/shot_{idx:02d}_{clip_suffix}"
                subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)

        work = local_out / f"_work_{tag}"
        work.mkdir(parents=True, exist_ok=True)
        segments, durations, sub_entries, sub_pauses = [], [], [], []
        cur_t = 0.0
        for s in ep["shots"]:
            idx = s["idx"]
            src_mp4 = local_clips / f"shot_{idx:02d}_{clip_suffix}"
            seg_name = f"seg_{idx:02d}.mp4"
            seg_path = work / seg_name
            vid.normalize_clip(ff, src_mp4, seg_path, w_out, h_out, 24, crf=16, preset="medium", threads=4)
            dur = vid.probe_duration(seg_path, ff, fp)
            segments.append(seg_name)
            durations.append(dur)
            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
            cur_t += dur

        total = sum(durations)
        ass_name = f"{SERIES_SLUG}_{slug}.ass"
        vid.write_ass(
            work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
            title_banner="", split_sentences=True, highlight_keywords=(),
            subtitle_pauses=sub_pauses, strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat.mp4", f"{SERIES_SLUG}_{slug}_h3_{tag}_final.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
            fade_out=0.6, video_fade_out=0.6, total=total, crf=16, preset="medium", threads=4,
            loudnorm=True, target_lufs=-15.0, film_finish=False,
        )
        final_local = local_out / f"{SERIES_SLUG}_{slug}_h3_{tag}_final.mp4"
        shutil.copy2(out_mp4, final_local)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
        print(f"MASTER_SUNDAY3PM_DONE [{slug} {tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        studio_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_{slug}"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_ep_dir], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{studio_ep_dir}/{SERIES_SLUG}_{slug}_final.mp4"], check=True)
        src_tag = "comfy_h3+seedvr2:7b_fp16" if use_1080p else "comfy_h3:576p_nosr_20s"
        sync_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_{slug}/clips_h3/shot_{{idx:02d}}_{clip_suffix}', kind='clip', source='{src_tag}')
s.close()
print('STUDIO_SYNCED_SUN3_{slug.upper()}: {len(ep["shots"])}')
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)

    if build_full and not target_eps:
        work = LOCAL_SERIES_DIR / f"_full_movie_{tag}"
        work.mkdir(parents=True, exist_ok=True)
        segments, durations, sub_entries, sub_pauses = [], [], [], []
        cur_t = 0.0
        g_idx = 0
        for ep in EPISODES:
            slug = ep["slug"]
            for s in ep["shots"]:
                g_idx += 1
                idx = s["idx"]
                pre_seg = LOCAL_SERIES_DIR / slug / f"_work_{tag}" / f"seg_{idx:02d}.mp4"
                seg_name = f"m_{g_idx:02d}_{slug}_s{idx:02d}.mp4"
                shutil.copy2(pre_seg, work / seg_name)
                dur = vid.probe_duration(work / seg_name, ff, fp)
                segments.append(seg_name)
                durations.append(dur)
                pauses = detect_speech_pauses(ff, work / seg_name, noise_db=-30.0, min_dur=0.18)
                sub_pauses.append([cur_t + t for t in pauses])
                sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
                cur_t += dur
        total = sum(durations)
        ass_name = f"{SERIES_SLUG}_3min_full_{tag}.ass"
        vid.write_ass(
            work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
            title_banner="", split_sentences=True, highlight_keywords=(),
            subtitle_pauses=sub_pauses, strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat_full.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_full_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat_full.mp4", f"{SERIES_SLUG}_3min_full_{tag}.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
            fade_out=0.6, video_fade_out=0.6, total=total, crf=17, preset="medium", threads=4,
            loudnorm=True, target_lufs=-15.0, film_finish=False,
        )
        final_full = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_3min_full_{tag}.mp4"
        shutil.copy2(out_mp4, final_full)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_full.name)
        print(f"FULL_SUNDAY3PM_DONE [{tag}]: {final_full} ({total:.2f}s, {final_full.stat().st_size/1024/1024:.2f} MB)", flush=True)

        studio_full_dir = f"/data/filmkit/films/{SERIES_SLUG}_full_movie"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_full_dir], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_full), f"memento/{pod}:{studio_full_dir}/{SERIES_SLUG}_full_movie_final.mp4"], check=True)
        sync_full_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
eps = s.list_episodes('{proj_id}')
ep = next((e for e in eps if e['slug'] == 'full_movie'), None)
if not ep:
    ep = s.create_episode('{proj_id}', title='3分20秒完整微电影版（无分集 · 视频号纯净版）', slug='full_movie', aspect='vertical', engine='external', subtitle_preset='cinema_sub', export_profile='clean_film')
else:
    s.update_episode(ep['id'], title='3分20秒完整微电影版（无分集 · 视频号纯净版）', export_profile='clean_film')
if not s.list_shots(ep['id']):
    s.replace_episode_shots(ep['id'], [{{'shot_type': 'clip', 'duration': {total:.1f}, 'motion': 'none', 'cast': ['陈桂芳','陆明远','王秀琴','林医生'], 'dialogue': '3分20秒完整微电影母版（{tag}）', 'subtitle': '', 'prompt': 'Full 3.3-minute clean micro-film ({tag})'}}])
sh = s.list_shots(ep['id'])[0]
s.add_shot_candidate(sh['id'], path='films/{SERIES_SLUG}_full_movie/{SERIES_SLUG}_full_movie_final.mp4', kind='clip', source='full_movie_3min_{tag}')
s.close()
print('STUDIO_SYNCED_SUN3_FULL_MOVIE:', ep['id'])
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_full_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_3min_to_pod(allow_missing_kf=False)
    elif mode == "stage_draft":
        stage_3min_to_pod(allow_missing_kf=True)
    elif mode == "render_h3":
        boot_colab_and_launch_daemon(with_upscale=False)
    elif mode == "render_1080p":
        boot_colab_and_launch_daemon(with_upscale=True)
    elif mode == "resume_1080p":
        boot_colab_and_launch_daemon(with_upscale=True, sr_only=True)
    elif mode == "master_h3":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_3min(use_1080p=False, target_eps=eps, build_full=(eps is None))
    elif mode == "master_1080p":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_3min(use_1080p=True, target_eps=eps, build_full=(eps is None))
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
