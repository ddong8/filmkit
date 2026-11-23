#!/usr/bin/env python3
"""《离婚协议签在金婚前夜》（全 5 集 · 40 镜 · 中老年现实主义催泪微电影）
提速档 A（G4/A100 双路跨集并发 H3）+ 提速档 B（SafeSageAttention + 20 步剧情版）+ 自动角色声纹锁 (ref2va)

全链路生产流程：
1) `stage`: 在线上 k3s-nas 演播台自动创建项目、4 位角色与 5 集 40 镜，推送 40 张首帧关键帧（0 GPU 消耗）。
2) `render_h3`: 单次拉起 Colab 大显存 GPU（>=75GB 自动双路 W1:8188 + W2:8189），安装 SafeSageAttention，
   先出 5 集 576×1024 20 步原生音画剧情版（跨集双路并发 + 自动抽取角色声纹锚点锁死声线 + OOM 自动退单路 + 结束自动停表）。
3) `master_h3`: 压制 5 集分集纯净版 + 微信视频号 5 分钟完整微电影版（clean_film：无说话人前缀、无片头尾卡、适老化清晰字幕、自然淡出），
   同步回写线上演播台供「成片放映」与「多平台分发」。
4) 剧情确认无误后，再运行 `render_1080p` + `master_1080p`（严格遵循 R-STORY-BEFORE-UPSCALE）。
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

SERIES_SLUG = "golden_anniversary_divorce"
SERIES_NAME = "离婚协议签在金婚前夜"
SESSION_FILE = Path("/tmp/colab_golden_anniversary_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}"

# 四位固定角色音色描述（真实普通话质感，贴合年龄与情绪层次，杜绝播音腔/舞台腔）
VOICE_ZHOU_JG = (
    "natural realistic weathered 72-year-old mainland Chinese retired factory worker male voice, "
    "slightly gravelly low steady Mandarin, gruffly blunt when forcing harsh words and softly husky when hiding pain or tears, zero theatrical cadence"
)
VOICE_LIN_XL = (
    "natural realistic gentle 70-year-old mainland Chinese retired elementary school teacher female voice, "
    "warm clear dignified Mandarin with soft emotional tremble and quiet tearful resilience, zero theatrical cadence"
)
VOICE_ZHOU_MIN = (
    "natural realistic earnest 42-year-old mainland Chinese urban working woman voice, "
    "crisp rapid protective Mandarin when confronting her father, breaking into raw tearful remorse upon learning the truth, zero theatrical cadence"
)
VOICE_DR_CHEN = (
    "natural realistic calm 48-year-old mainland Chinese chief hospital oncologist male voice, "
    "measured warm compassionate steady Mandarin full of quiet professional respect, zero theatrical cadence"
)

# 场景光影锚点（按剧情氛围驱动光影，拒绝一刀切）
SCENE_HOME_DUSK = (
    "Contemporary realistic mainland Chinese family television drama, lived-in modest 1990s Chinese residential apartment "
    "dining and living room at dusk under warm amber overhead pendant lamp with cool blue-slate evening twilight outside the balcony glass door, "
    "worn dark-oak dining table with braised hairtail fish and home-cooked dishes, authentic everyday Chinese household warmth"
)
SCENE_BALCONY_TWILIGHT = (
    "Contemporary realistic mainland Chinese family television drama, narrow enclosed old apartment balcony at nightfall beyond the closed frosted glass door, "
    "cool blue-grey twilight interior with warm golden apartment lights glowing in the distance and faint warm amber rim light leaking from the living room"
)
SCENE_HOME_NIGHT = (
    "Contemporary realistic mainland Chinese family television drama, lived-in modest Chinese apartment living room and entryway at night "
    "under warm yellow household ceiling lamp contrasting with the cool fluorescent apartment hallway outside"
)
SCENE_STAIRWELL_NIGHT = (
    "Contemporary realistic mainland Chinese family television drama, modest 1990s Chinese residential concrete stairwell landing at night "
    "lit by a cool overhead hallway bulb against pale-green painted lower walls and iron handrails"
)
SCENE_CIVIC_OVERCAST = (
    "Contemporary realistic mainland Chinese family television drama, pale granite entrance steps and courtyard outside a Chinese Civil Affairs Bureau "
    "on a quiet cool overcast autumn morning with soft diffused grey daylight and sparse yellow autumn leaves"
)
SCENE_HOSPITAL_CORRIDOR = (
    "Contemporary realistic mainland Chinese family television drama, clean bright Chinese tertiary hospital oncology clinic corridor "
    "with soft cool-neutral fluorescent and window daylight, pale warm-beige hallway walls, and muted blue-grey metal waiting chairs"
)
SCENE_STUDIO_GOLDEN = (
    "Contemporary realistic mainland Chinese family television drama, cozy nostalgic neighborhood Chinese portrait photo studio "
    "bathed in luminous radiant warm golden afternoon sunlight streaming through wooden venetian blinds across a rich festive crimson-red velvet backdrop"
)

CHARACTERS_SPEC = [
    {
        "name": "周建国",
        "role": "男主 · 72岁退休老钳工（嘴硬心软）",
        "look": "72岁中国退休老钳工，花白寸头，自然深皱纹，洗得微白的藏青拉链夹克配浅灰棉衬衫",
        "voice": "zh-CN-YunjianNeural",
        "asset": "char_zhou_jianguo.jpg",
        "slug": "zhou_jianguo",
    },
    {
        "name": "林秀兰",
        "role": "女主 · 70岁退休小学老师（温婉隐忍）",
        "look": "70岁中国老太太，齐耳银灰短发别深棕旧发夹，枣红针织开衫配米灰棉衫，左手素金老婚戒",
        "voice": "zh-CN-XiaochenNeural",
        "asset": "char_lin_xiulan.jpg",
        "slug": "lin_xiulan",
    },
    {
        "name": "周敏",
        "role": "女儿 · 42岁职场孝顺女儿",
        "look": "42岁中国女性，深棕低马尾，米白风衣配炭灰高领针织衫",
        "voice": "zh-CN-XiaoxiaoNeural",
        "asset": "char_zhou_min.jpg",
        "slug": "zhou_min",
    },
    {
        "name": "陈志远",
        "role": "主治医生 · 48岁肿瘤科主任医师",
        "look": "48岁中国男医生，细银框眼镜，短黑发微夹银丝，洁白大褂配深蓝衬衫",
        "voice": "zh-CN-YunxiNeural",
        "asset": "char_chen_zhiyuan.jpg",
        "slug": "chen_zhiyuan",
    },
]

EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "title": "第1集：金婚前夜，他把离婚协议拍在饭桌上",
        "story_text": "金婚前七天，林秀兰做好红烧带鱼准备送老伴红围巾，周建国却冷脸拍出离婚协议逼离婚，背过身躲进阳台干咽止痛药露出医院红章。",
        "shots": [
            {
                "idx": 1, "speaker": "周建国", "cast": ["周建国", "林秀兰"], "length": 141, "seed": 9101,
                "line": "别忙活了，把字签了吧。明天一早，咱俩去把婚离了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action medium two-shot across the dining table. "
                    "The camera pushes in slowly as sudden domestic tension shatters the warm dinner. "
                    "On the right in his faded dark-navy zippered cotton jacket over light-grey collared shirt, 72-year-old Zhou Jianguo (S1) presses the folded divorce paper flat onto the dark-oak table beside the braised hairtail fish with a stony forced cold expression. "
                    f"Speaking in a {VOICE_ZHOU_JG}, bluntly cold, stern, and deliberately harsh, (S1) says: <d>[Chinese] 别忙活了，把字签了吧。明天一早，咱俩去把婚离了。</d> "
                    "On the left in her muted burgundy knit cardigan, 70-year-old Lin Xiulan (S2) freezes mid-motion holding the dishcloth in stunned silence with her lips strictly closed.\n"
                    "overall_soundscape: Quiet modest home dining room acoustics, light slap of folded paper on wood table and faint clink of porcelain plate.\n"
                    "non_diegetic_music: Subtle restrained melancholic solo piano note, very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 141, "seed": 9102,
                "line": "老周，你开什么玩笑？下礼拜二，就是咱俩金婚五十周年了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action intimate emotional close-up. "
                    "The camera glides gently closer capturing the trembling shock in her eyes under warm overhead lamp light. "
                    "Wearing her muted burgundy knit cardigan with silver-grey bob hair and dark-brown hairpin, 70-year-old Lin Xiulan (S1) clutches the folded cloth to her chest, her eyes reddening with hurt disbelief as she gazes slightly right toward her husband. "
                    f"Speaking in a {VOICE_LIN_XL}, soft, bewildered, gently trembling, and hurt, (S1) says: <d>[Chinese] 老周，你开什么玩笑？下礼拜二，就是咱俩金婚五十周年了。</d>\n"
                    "overall_soundscape: Quiet intimate Chinese apartment dining room acoustics, soft subtle intake of breath.\n"
                    "non_diegetic_music: Delicate quiet melancholic piano chord very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "周建国", "cast": ["周建国"], "length": 158, "seed": 9103,
                "line": "五十年，吵了五十年，我过够了！房子存款全归你，我净身出户。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action medium close-up reverse angle across the dining table. "
                    "The camera holds steadily as he forces himself not to meet her eyes. "
                    "In his dark-navy zippered jacket over light-grey shirt, 72-year-old Zhou Jianguo (S1) stares rigidly down at the table, jaw tightly set, sliding the black pen firmly across the divorce paper with white-knuckled fingers while hiding deep sorrow in his shadowed eyes. "
                    f"Speaking in a {VOICE_ZHOU_JG}, curt, gruff, forcedly exasperated yet subtly tight in his throat, (S1) says: <d>[Chinese] 五十年，吵了五十年，我过够了！房子存款全归你，我净身出户。</d>\n"
                    "overall_soundscape: Modest apartment indoor acoustics, crisp dry slide of plastic pen across paper on wood table.\n"
                    "non_diegetic_music: Low restrained solemn cello drone and sparse piano note beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "林秀兰", "cast": ["林秀兰", "周建国"], "length": 141, "seed": 9104,
                "line": "你连看都不敢看我……周建国，你到底瞒着我什么事？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action poignant medium-low shot. "
                    "The camera rises gently from the deep-crimson cashmere scarf lying dropped on the cold beige floor tiles toward her tear-brimmed face. "
                    "Wearing her muted burgundy knit cardigan with her slim worn gold wedding band gleaming on her half-raised left hand, 70-year-old Lin Xiulan (S1) stares steadily across toward the retreating blurred navy shoulder of Zhou Jianguo (S2, silent), tears welling quietly in her eyes. "
                    f"Speaking in a {VOICE_LIN_XL}, quietly aching, trembling yet perceptively firm, (S1) says: <d>[Chinese] 你连看都不敢看我……周建国，你到底瞒着我什么事？</d>\n"
                    "overall_soundscape: Quiet apartment room acoustics, faint fabric rustle as a heavy silence hangs in the room.\n"
                    "non_diegetic_music: Poignant slow solo violin and gentle piano undertone low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "周建国", "cast": ["周建国", "林秀兰"], "length": 141, "seed": 9105,
                "line": "能有什么事？就是想趁还能走动，一个人清净过两天！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action over-the-shoulder medium shot toward the dusk balcony doorway. "
                    "Framed past the softly blurred burgundy shoulder of silent Lin Xiulan (S2) at left foreground, sharp focus rests on 72-year-old Zhou Jianguo (S1) standing in his dark-navy jacket with his back almost turned away in tense 3/4 back profile, his right hand clenched tightly at his side as his shoulders stiffen against the cool twilight outside. "
                    f"Speaking in a {VOICE_ZHOU_JG}, loud, gruffly defensive, strained, and deliberately brisk, (S1) says: <d>[Chinese] 能有什么事？就是想趁还能走动，一个人清净过两天！</d>\n"
                    "overall_soundscape: Quiet home room transitioning to distant evening street hum outside the open balcony doorway.\n"
                    "non_diegetic_music: Subtle mournful strings swell softly low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 141, "seed": 9106,
                "line": "行……你真嫌我烦了，明天上午九点，民政局门口见。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_DUSK}, live-action low-angle intimate close-up beside the wooden dining table legs. "
                    "The camera pushes in slowly capturing her quiet heartbreak and dignity. "
                    "Crouching gently on the floor in her muted burgundy cardigan, 70-year-old Lin Xiulan (S1) carefully gathers the dropped deep-crimson cashmere scarf in one weathered hand while swiftly wiping a silent tear from her cheek with her left hand (gold wedding band visible), lifting her glistening steady eyes. "
                    f"Speaking in a {VOICE_LIN_XL}, soft, dignified, heartbroken, with a slight quiet catch in her breath, (S1) says: <d>[Chinese] 行……你真嫌我烦了，明天上午九点，民政局门口见。</d>\n"
                    "overall_soundscape: Very quiet home room acoustics, soft brush of wool scarf fabric and faint tearful breath.\n"
                    "non_diegetic_music: Tender heartbreak piano melody low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9107,
                "line": "咳……秀兰，对不住……这回真得狠心了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_BALCONY_TWILIGHT}, live-action moody blue-hour close-up with subtle natural handheld breath. "
                    "Alone on the narrow enclosed balcony beyond the closed frosted glass door, 72-year-old Zhou Jianguo (S1) braces one hand on the concrete ledge and presses his other weathered hand tightly against his aching upper stomach, brow deeply furrowed in suppressed pain as he stifles a dry weak cough and whispers bitterly to himself. "
                    f"Speaking in a {VOICE_ZHOU_JG}, hoarse, breathless, painfully choked, and softly remorseful, (S1) says: <d>[Chinese] 咳……秀兰，对不住……这回真得狠心了。</d>\n"
                    "overall_soundscape: Quiet cool enclosed balcony acoustics, muffled dry painful cough and faint distant city traffic hum.\n"
                    "non_diegetic_music: Deep aching solo cello note low beneath the raw quiet Mandarin voice."
                ),
            },
            {
                "idx": 8, "speaker": "周建国", "cast": ["周建国"], "length": 124, "seed": 9108,
                "line": "撑过这七天……千万别让她看见。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_BALCONY_TWILIGHT}, live-action dramatic tight finale close-up by the dark balcony window. "
                    "The camera holds tightly on his trembling hands and tear-reddened eyes softly reflected on the glass against warm distant city apartment lights. "
                    "72-year-old Zhou Jianguo (S1) pulls a silver blister pack of white painkiller tablets from his dark-navy jacket pocket while the folded corner of a white hospital document with a faint red circular stamp peeks out; his wet eyes look out into the night with desperate resolve. "
                    f"Speaking in a {VOICE_ZHOU_JG}, hushed, hoarse, trembling, and deeply loving, (S1) says: <d>[Chinese] 撑过这七天……千万别让她看见。</d>\n"
                    "overall_soundscape: Quiet night balcony acoustics, crisp tiny crackle of foil medicine blister pack.\n"
                    "non_diegetic_music: Emotional suspenseful piano and soft mournful strings fading gently beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "title": "第2集：全家人骂他老糊涂，他连夜把老伴行李拎出门",
        "story_text": "女儿周敏连夜赶回怒斥父亲，老周不辩解一句反倒把降压药和存折塞进行李箱赶人，林秀兰默默给带鱼盖碗罩离开，楼道里发现旧夹克兜露出医院挂号单。",
        "shots": [
            {
                "idx": 1, "speaker": "周敏", "cast": ["周敏", "林秀兰"], "length": 158, "seed": 9201,
                "line": "爸，你七十多岁的人发什么疯？我妈伺候你一辈子，说离就离？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action tense evening medium two-shot in the living room. "
                    "The camera pushes slightly inward capturing the heated family confrontation. "
                    "Standing protectively in front in her warm beige trench coat over charcoal turtleneck with low ponytail, 42-year-old Zhou Min (S1) gestures angrily off-camera right toward her father with furrowed brows and indignant disbelief. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, sharp, urgent, angry, and fiercely protective of her mother, (S1) says: <d>[Chinese] 爸，你七十多岁的人发什么疯？我妈伺候你一辈子，说离就离？！</d> "
                    "Behind her on the left in her burgundy knit cardigan, 70-year-old Lin Xiulan (S2, strictly silent) gently tugs Zhou Min's coat sleeve with worried glistening eyes.\n"
                    "overall_soundscape: Modest apartment living room indoor acoustics, crisp coat fabric rustle.\n"
                    "non_diegetic_music: Subtle tense emotional strings pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9202,
                "line": "大人的事你少掺和！她的降压药和存折我都装好了，赶紧带走。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action poignant medium close-up crouching beside the open suitcase. "
                    "The camera holds steadily highlighting the contrast between his gruff words and careful loving hands. "
                    "Crouched on the living-room floor in his dark-navy zippered jacket, 72-year-old Zhou Jianguo (S1) avoids looking up while carefully tucking a warm sweater, two clean blood-pressure medicine boxes, and a red bank passbook neatly inside the dark-brown rolling suitcase. "
                    f"Speaking in a {VOICE_ZHOU_JG}, curt, stiff, deliberately brusque yet subtly anxious, (S1) says: <d>[Chinese] 大人的事你少掺和！她的降压药和存折我都装好了，赶紧带走。</d>\n"
                    "overall_soundscape: Quiet apartment floor acoustics, soft rustle of folded sweater and light tap of medicine boxes.\n"
                    "non_diegetic_music: Understated tender-sad piano motif low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "周敏", "cast": ["周敏"], "length": 141, "seed": 9203,
                "line": "你连解释一句都不肯！周建国，你老实说，是不是外面有人了？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action tight confrontation close-up. "
                    "The camera pushes slowly onto her flushed tear-rimmed face under warm indoor night light. "
                    "Wearing her warm beige trench coat and charcoal turtleneck, 42-year-old Zhou Min (S1) glares down off-camera right at her father with red-rimmed furious heartbroken eyes and trembling jaw. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, outraged, bitterly hurt, and sharply confrontational, (S1) says: <d>[Chinese] 你连解释一句都不肯！周建国，你老实说，是不是外面有人了？！</d>\n"
                    "overall_soundscape: Indoor apartment living room acoustics, sharp emotional breathing.\n"
                    "non_diegetic_music: Taut dramatic strings and quiet low piano accent beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9204,
                "line": "随你怎么想！带着你妈走，打今儿起，咱生老病死两不相干！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action dramatic medium shot by the open security front door. "
                    "The camera tightens slightly as warm indoor light meets the cool hallway outside. "
                    "Standing rigidly beside the open door in his dark-navy jacket, 72-year-old Zhou Jianguo (S1) pushes the zipped dark-brown suitcase firmly toward off-camera left with a hardened stern face, his left fist clutching quietly against his own aching stomach as his eyes glisten faintly. "
                    f"Speaking in a {VOICE_ZHOU_JG}, harsh, gravelly, forcefully final yet cracking faintly at the edges, (S1) says: <d>[Chinese] 随你怎么想！带着你妈走，打今儿起，咱生老病死两不相干！</d>\n"
                    "overall_soundscape: Apartment entryway acoustics, dull roll of suitcase wheels on floor tile.\n"
                    "non_diegetic_music: Heavy poignant cello chord low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 158, "seed": 9205,
                "line": "敏敏，别吵了。老周，带鱼凉了，我给你罩上了，明早一定热透再吃。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action heartbreaking quiet medium close-up at the dining table. "
                    "The camera moves softly inward capturing forty-nine years of quiet unspoken devotion. "
                    "In her muted burgundy cardigan with her slim gold wedding band visible, 70-year-old Lin Xiulan (S1) gently lowers the clean white mesh food cover over the untouched plate of cold braised hairtail fish, then glances tenderly off-camera right toward Zhou Jianguo with glistening heartbroken eyes. "
                    f"Speaking in a {VOICE_LIN_XL}, remarkably calm, gentle, caring, and heartbreakingly tender, (S1) says: <d>[Chinese] 敏敏，别吵了。老周，带鱼凉了，我给你罩上了，明早一定热透再吃。</d>\n"
                    "overall_soundscape: Quiet apartment room acoustics, soft light tap of mesh food cover resting on the dining table.\n"
                    "non_diegetic_music: Deeply touching slow piano and warm strings swell gently beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "周建国", "cast": ["周建国"], "length": 124, "seed": 9206,
                "line": "秀兰……别怪我……我是真怕拖累你啊……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOME_NIGHT}, live-action devastating wide-medium shot inside the closed entryway. "
                    "The camera pushes in slowly across the dimly lit silent apartment foyer. "
                    "Slumped down against the closed dark-brown front door on the cold beige tiles in his dark-navy jacket, 72-year-old Zhou Jianguo (S1) presses one trembling weathered hand over his eyes and mouth as silent wracking tears finally spill down his lined cheeks, his shoulders trembling in unbearable grief. "
                    f"Speaking in a {VOICE_ZHOU_JG}, broken, softly sobbing, hoarse, and barely above a whisper, (S1) says: <d>[Chinese] 秀兰……别怪我……我是真怕拖累你啊……</d>\n"
                    "overall_soundscape: Pin-drop empty apartment acoustics, quiet muffled sobs and heavy trembling breath.\n"
                    "non_diegetic_music: Heart-wrenching solo cello and soft piano lament low beneath the emotional Mandarin whisper."
                ),
            },
            {
                "idx": 7, "speaker": "林秀兰", "cast": ["林秀兰", "周敏"], "length": 141, "seed": 9207,
                "line": "等等敏敏，怎么包里塞着你爸的旧夹克……兜里掉出什么纸了？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STAIRWELL_NIGHT}, live-action medium two-shot on the cool-lit stairwell landing. "
                    "The camera shifts focus sharply as mystery replaces sadness. "
                    "Halting on the concrete landing in her muted burgundy cardigan, 70-year-old Lin Xiulan (S1) holds the dark-navy cloth jacket pulled from her bag as a folded white paper slips halfway from its pocket, her brow furrowing in sudden startled confusion. "
                    f"Speaking in a {VOICE_LIN_XL}, startled, puzzled, and suddenly tense, (S1) says: <d>[Chinese] 等等敏敏，怎么包里塞着你爸的旧夹克……兜里掉出什么纸了？</d> "
                    "Beside her on the right holding the suitcase handle in her beige trench coat, 42-year-old Zhou Min (S2, strictly silent) leans in curiously.\n"
                    "overall_soundscape: Slightly echoing residential concrete stairwell acoustics, faint rustle of jacket cloth and crisp paper slip.\n"
                    "non_diegetic_music: Subtle curious suspense piano note entering low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 141, "seed": 9208,
                "line": "肿瘤科挂号单……还有红章……老周，你到底得了什么病？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STAIRWELL_NIGHT}, live-action dramatic tight cliffhanger close-up. "
                    "The camera pushes in tightly on her pale horrified eyes above the hospital slip. "
                    "Holding open the folded white hospital outpatient slip with a faint red circular stamp in her trembling aged hands (slim gold wedding band visible), 70-year-old Lin Xiulan (S1) stares straight ahead in pale shock as tears instantly flood her wide eyes with devastating realization. "
                    f"Speaking in a {VOICE_LIN_XL}, breathless, trembling in sudden terror and overwhelming heartache, (S1) says: <d>[Chinese] 肿瘤科挂号单……还有红章……老周，你到底得了什么病？！</d>\n"
                    "overall_soundscape: Quiet echoing stairwell acoustics, subtle tremble of paper in shaking hands.\n"
                    "non_diegetic_music: Dramatic emotional piano and urgent rising strings cliffhanger chord beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "title": "第3集：民政局门外，旧夹克兜里滑出一张确诊单",
        "story_text": "次日阴天民政局门口，林秀兰当众拿出老周的胰腺癌晚期确诊单和放弃抢救公证书，周敏崩溃痛哭，老周抢单时剧痛踉跄，林秀兰一把扶住质问他演了几天戏。",
        "shots": [
            {
                "idx": 1, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9301,
                "line": "磨蹭什么呢？赶紧进去把字签了，别耽误我回家睡觉。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action medium shot on the pale granite civic entrance steps. "
                    "The camera glides slightly closer in the cool diffused overcast morning air. "
                    "Standing rigidly upright in his dark-navy zippered jacket looking noticeably pale and gaunt, 72-year-old Zhou Jianguo (S1) grips the folded white divorce agreement in one hand while waving impatiently toward off-camera left with forced cold gruffness. "
                    f"Speaking in a {VOICE_ZHOU_JG}, impatient, gruff, forcedly cold yet faintly breathless, (S1) says: <d>[Chinese] 磨蹭什么呢？赶紧进去把字签了，别耽误我回家睡觉。</d>\n"
                    "overall_soundscape: Quiet overcast outdoor civic courtyard acoustics, light autumn breeze rustling sparse dry leaves.\n"
                    "non_diegetic_music: Restrained solemn overcast piano pulse very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "林秀兰", "cast": ["林秀兰", "周敏"], "length": 141, "seed": 9302,
                "line": "字可以签。不过进去之前，你先给我解释清楚，这是什么？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action medium close-up two-shot on the granite steps. "
                    "The camera pushes steadily onto Lin Xiulan's quiet piercing gaze. "
                    "In her muted burgundy cardigan, 70-year-old Lin Xiulan (S1) calmly raises the folded white hospital report marked with a red circular stamp toward off-camera right, her red-rimmed glistening eyes locked firmly onto her husband. "
                    f"Speaking in a {VOICE_LIN_XL}, eerily calm, softly trembling, and piercingly dignified, (S1) says: <d>[Chinese] 字可以签。不过进去之前，你先给我解释清楚，这是什么？</d> "
                    "Slightly behind her on the left in her beige trench coat, 42-year-old Zhou Min (S2, strictly silent) watches tensely.\n"
                    "overall_soundscape: Cool quiet outdoor steps acoustics, crisp rustle of folded hospital paper in the morning air.\n"
                    "non_diegetic_music: Taut emotional strings and quiet piano chord low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林秀兰", "cast": ["林秀兰", "周建国"], "length": 175, "seed": 9303,
                "line": "三甲医院的胰腺癌晚期确诊单！还有你偷偷公证好的财产赠与和放弃抢救声明！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action dramatic foreground close-up on the held papers. "
                    "The camera pushes in sharply as Lin Xiulan's trembling weathered hands (muted burgundy sleeves, slim gold wedding band) hold open both stamped official papers—the hospital diagnosis sheet and the notarized declaration—right before the stunned pale face of silent Zhou Jianguo (S2) in shallow background focus. "
                    f"Speaking in a {VOICE_LIN_XL}, cracking with raw heartbreak, choked yet loud enough to pierce his armor, (S1) says: <d>[Chinese] 三甲医院的胰腺癌晚期确诊单！还有你偷偷公证好的财产赠与和放弃抢救声明！</d>\n"
                    "overall_soundscape: Quiet overcast courtyard acoustics, audible flutter of official papers trembling in shaking hands.\n"
                    "non_diegetic_music: Powerful heartbreaking strings swell cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "周敏", "cast": ["周敏"], "length": 158, "seed": 9304,
                "line": "爸……你昨晚被我指着鼻子骂，怎么连一个字都不告诉我啊？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action devastating emotional close-up. "
                    "The camera holds intimately as her guilt pours out. "
                    "Wearing her warm beige trench coat and charcoal turtleneck, 42-year-old Zhou Min (S1) presses one trembling hand briefly against her mouth then lowers it slightly as hot tears stream down her flushed cheeks, staring off-camera right at her father in agonized remorse. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, sobbing, voice breaking with unbearable guilt and love, (S1) says: <d>[Chinese] 爸……你昨晚被我指着鼻子骂，怎么连一个字都不告诉我啊？！</d>\n"
                    "overall_soundscape: Cool overcast outdoor courtyard acoustics, raw choked sobbing breath.\n"
                    "non_diegetic_music: Deeply moving lamenting piano and strings low beneath the tearful Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9305,
                "line": "谁让你翻我兜的！拿回来！这单子是医生弄错了，我好着呢！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action dynamic startled medium close-up. "
                    "The camera reacts with urgent handheld tension as Zhou Jianguo's cold armor shatters. "
                    "In his dark-navy zippered jacket, 72-year-old Zhou Jianguo (S1) lunges half a step forward reaching urgently toward camera-left trying to snatch back the diagnosis papers, eyes wide, reddened, and panicked like a child caught hiding a secret. "
                    f"Speaking in a {VOICE_ZHOU_JG}, flustered, anxiously raised, defensively stammering, (S1) says: <d>[Chinese] 谁让你翻我兜的！拿回来！这单子是医生弄错了，我好着呢！</d>\n"
                    "overall_soundscape: Overcast stone steps acoustics, rushed scuffling shoe step on granite.\n"
                    "non_diegetic_music: Urgent poignant strings pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "周建国", "cast": ["周建国"], "length": 124, "seed": 9306,
                "line": "呃……没事……歇一会儿就好……别碰我……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action gripping medium shot on the granite steps. "
                    "The camera tilts slightly as sudden sharp abdominal pain doubles 72-year-old Zhou Jianguo (S1) over mid-step. "
                    "Both weathered hands clutch tightly against his upper stomach beneath his open dark-navy jacket, face pale with cold sweat, eyes squeezed shut in raw silent agony as his knees wobble. "
                    f"Speaking in a {VOICE_ZHOU_JG}, strained, gasping weakly through clenched teeth, stubbornly breathless, (S1) says: <d>[Chinese] 呃……没事……歇一会儿就好……别碰我……</d>\n"
                    "overall_soundscape: Outdoor stone steps acoustics, sharp painful groan and unsteady shuffling footstep.\n"
                    "non_diegetic_music: Dramatic aching cello drop low beneath the raw Mandarin voice."
                ),
            },
            {
                "idx": 7, "speaker": "周敏", "cast": ["林秀兰", "周建国", "周敏"], "length": 141, "seed": 9307,
                "line": "爸！你别逞强了！妈，咱不离了，快扶爸去医院！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action heart-wrenching medium three-shot on the granite steps. "
                    "The camera moves tightly in as the family pulls together. "
                    "On the left, tearful Lin Xiulan (S2, silent) wraps both frail hands firmly around hunched Zhou Jianguo's (S3, silent) dark-navy arm and shoulder to steady him; on the right in her beige trench coat, 42-year-old Zhou Min (S1) rushes in gripping her father's other elbow in frantic tearful urgency. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, frantic, tearful, urgently pleading, (S1) says: <d>[Chinese] 爸！你别逞强了！妈，咱不离了，快扶爸去医院！</d>\n"
                    "overall_soundscape: Outdoor granite steps acoustics, hurried footsteps and rustling coats.\n"
                    "non_diegetic_music: Swelling emotional strings underscoring family devotion low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "cast": ["林秀兰", "周建国"], "length": 141, "seed": 9308,
                "line": "周建国，你看着我……你演这出狠心戏，到底排练了几天？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_CIVIC_OVERCAST}, live-action unforgettable intimate close two-shot. "
                    "The camera pushes in very slowly capturing every teardrop in soft overcast light. "
                    "Gripping Zhou Jianguo's dark-navy shoulder firmly with her weathered hand (slim gold wedding band visible), 70-year-old Lin Xiulan (S1) gazes straight into his eyes from inches away with fierce tearful tenderness and heartbroken love. "
                    f"Speaking in a {VOICE_LIN_XL}, soft, deeply emotional, trembling with fierce lifelong devotion, (S1) says: <d>[Chinese] 周建国，你看着我……你演这出狠心戏，到底排练了几天？</d> "
                    "Beside her on the right, 72-year-old Zhou Jianguo (S2, strictly silent) bows his head slightly, his reddened eyes brimming with shame and unspoken love.\n"
                    "overall_soundscape: Pin-drop quiet overcast morning acoustics, soft trembling breath.\n"
                    "non_diegetic_music: Soul-stirring solo violin and warm piano finale chord low beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 4,
        "slug": "ep04",
        "title": "第4集：医院走廊，主治医生说出他藏了三个月的秘密",
        "story_text": "医院走廊里老周还在嘴硬不肯治病，主治陈医生捧出老周托付保管的旧铁盒说出他三个月前问的两个问题，铁盒里49年票根与金婚照收据让全员泪崩，林秀兰当场撕碎离婚协议。",
        "shots": [
            {
                "idx": 1, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9401,
                "line": "花那冤枉钱干啥？人财两空的事我不干，听话，把字签了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action medium shot on the clinic waiting bench. "
                    "The camera holds calmly in clean soft hospital daylight. "
                    "Seated slightly slumped on the muted blue-grey corridor chairs in his dark-navy jacket, pale and weary 72-year-old Zhou Jianguo (S1) turns his head half away stubbornly, waving a dismissive weathered hand toward off-camera left trying to persuade them to give up on him. "
                    f"Speaking in a {VOICE_ZHOU_JG}, weary, stubbornly gruff, hoarse, yet quietly protective, (S1) says: <d>[Chinese] 花那冤枉钱干啥？人财两空的事我不干，听话，把字签了。</d>\n"
                    "overall_soundscape: Quiet hospital clinic corridor acoustics, faint distant footsteps in the hallway.\n"
                    "non_diegetic_music: Subtle quiet contemplative piano note low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陈志远", "cast": ["陈志远"], "length": 141, "seed": 9402,
                "line": "周大爷，您交代我替您保管的这只铁盒，今天还是交给阿姨吧。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action respectful medium shot at the consultation doorway. "
                    "The camera glides gently as Dr. Chen steps smoothly out into the hallway. "
                    "Wearing his spotless white doctor lab coat over dark-navy shirt and thin silver rectangular glasses, 48-year-old Dr. Chen Zhiyuan (S1) holds the weathered vintage olive-green metal tin keepsake box reverently in both hands, speaking gently toward off-camera with quiet respect. "
                    f"Speaking in a {VOICE_DR_CHEN}, warm, steady, compassionate, and gently solemn, (S1) says: <d>[Chinese] 周大爷，您交代我替您保管的这只铁盒，今天还是交给阿姨吧。</d>\n"
                    "overall_soundscape: Clean quiet hospital hallway acoustics, soft step of clinic shoes.\n"
                    "non_diegetic_music: Gentle warm poignant piano chords entering softly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林秀兰", "cast": ["陈志远", "林秀兰"], "length": 141, "seed": 9403,
                "line": "陈医生……这盒子是老周什么时候放您这儿的？里头装的什么？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action poignant medium two-shot in the corridor. "
                    "The camera lingers gently as Dr. Chen (S2, silent) places the vintage olive-green metal tin box into the trembling weathered hands of 70-year-old Lin Xiulan (S1) in her muted burgundy cardigan (slim gold wedding band visible). "
                    "Looking up at the doctor with moist anxious eyes, Lin Xiulan cradles the heavy little tin carefully. "
                    f"Speaking in a {VOICE_LIN_XL}, soft, trembling, gently bewildered, and deeply anxious, (S1) says: <d>[Chinese] 陈医生……这盒子是老周什么时候放您这儿的？里头装的什么？</d>\n"
                    "overall_soundscape: Quiet hospital corridor acoustics, gentle metallic touch as the vintage tin box changes hands.\n"
                    "non_diegetic_music: Soft tender strings and delicate piano low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "陈志远", "cast": ["陈志远"], "length": 175, "seed": 9404,
                "line": "三个月前确诊那天，老爷子一滴泪没掉，只问我：能不能撑过金婚，离婚后医药费是不是就不连累您。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action dignified emotional close-up. "
                    "The camera pushes in slowly capturing the quiet admiration and unspoken emotion behind Dr. Chen's thin silver glasses. "
                    "In his white lab coat over dark-navy shirt, 48-year-old Dr. Chen Zhiyuan (S1) looks softly toward Lin Xiulan off-camera right, speaking slowly and tenderly as he unveils Zhou Jianguo's three-month secret. "
                    f"Speaking in a {VOICE_DR_CHEN}, measured, deeply respectful, softly moved, and crystal clear, (S1) says: <d>[Chinese] 三个月前确诊那天，老爷子一滴泪没掉，只问我：能不能撑过金婚，离婚后医药费是不是就不连累您。</d>\n"
                    "overall_soundscape: Pin-drop quiet hospital clinic corridor acoustics.\n"
                    "non_diegetic_music: Warm aching emotional piano and quiet cello melody rising gently beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 158, "seed": 9405,
                "line": "四十九年的电影票根……还有他偷偷约好的老照相馆金婚照收据……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action intimate high-angle macro close-up on the opened tin box. "
                    "The camera drifts softly closer over Lin Xiulan's trembling weathered hands (burgundy cardigan cuffs, slim gold wedding band) lifting the vintage metal lid to reveal twine-tied yellowed movie ticket stubs, a worn cloth-bound handwritten pocket notebook, and a pink-red studio portrait receipt slip, as a single clear teardrop falls onto the tin rim. "
                    f"Speaking in a {VOICE_LIN_XL}, hushed, tear-choked, trembling in overwhelming disbelief and love, (S1) says: <d>[Chinese] 四十九年的电影票根……还有他偷偷约好的老照相馆金婚照收据……</d>\n"
                    "overall_soundscape: Quiet hospital corridor acoustics, gentle metallic click of tin lid and fragile paper rustle.\n"
                    "non_diegetic_music: Deeply nostalgic soaring piano and warm strings low beneath the emotional Mandarin voice."
                ),
            },
            {
                "idx": 6, "speaker": "周敏", "cast": ["周敏", "林秀兰"], "length": 158, "seed": 9406,
                "line": "妈你看这本子……爸一页一页写的全是你忌口吃什么、天冷该贴哪副膏药……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action heart-wrenching close two-shot on the waiting bench. "
                    "Seated shoulder-to-shoulder on the bench, 42-year-old Zhou Min (S1) in her warm beige trench coat holds the open worn handwritten notebook with shaking hands and weeps openly leaning toward her mother's shoulder. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, openly crying, voice trembling deeply with heartbreaking love, (S1) says: <d>[Chinese] 妈你看这本子……爸一页一页写的全是你忌口吃什么、天冷该贴哪副膏药……</d> "
                    "Beside her on the right, 70-year-old Lin Xiulan (S2, strictly silent) presses the tied vintage movie tickets tightly against her heart with overflowing tears.\n"
                    "overall_soundscape: Quiet hospital corridor acoustics, soft paper page rustle and genuine emotional sobbing.\n"
                    "non_diegetic_music: Heart-melting soaring strings and warm piano melody beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9407,
                "line": "别念了……我这辈子笨嘴拙舌，也就剩这点能替你惦记的了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action devastating intimate close-up. "
                    "The camera pushes in slowly as the lifelong stubborn machinist finally breaks into open tears. "
                    "Seated at the bench end in his dark-navy jacket with his head turned slightly sideways in shy tenderness, 72-year-old Zhou Jianguo (S1) blinks through reddened eyes as warm teardrops roll freely down his deeply wrinkled cheeks. "
                    f"Speaking in a {VOICE_ZHOU_JG}, deeply husky, quivering with tearful shy love and lifelong tenderness, (S1) says: <d>[Chinese] 别念了……我这辈子笨嘴拙舌，也就剩这点能替你惦记的了。</d>\n"
                    "overall_soundscape: Pin-drop quiet hospital corridor acoustics, soft tearful swallow.\n"
                    "non_diegetic_music: Intimate tender cello and gentle piano chord low beneath the moving Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "cast": ["林秀兰", "周建国"], "length": 158, "seed": 9408,
                "line": "年轻时吃苦我都没走，老了你想一个人走——门都没有！咱好好治病，拍金婚照去！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_HOSPITAL_CORRIDOR}, live-action cathartic iconic medium two-shot. "
                    "The camera glides slightly upward capturing her radiant tearful resolve. "
                    "Standing right before seated Zhou Jianguo (S2, silent, gazing up in stunned tearful awe), 70-year-old Lin Xiulan (S1) in her muted burgundy cardigan firmly rips the white divorce agreement cleanly down the middle into two halves with both weathered hands (slim gold wedding band gleaming), eyes shining with fierce unbreakable love. "
                    f"Speaking in a {VOICE_LIN_XL}, tearful yet radiant, fiercely resolute, warm, and deeply triumphant, (S1) says: <d>[Chinese] 年轻时吃苦我都没走，老了你想一个人走——门都没有！咱好好治病，拍金婚照去！</d>\n"
                    "overall_soundscape: Bright quiet hospital corridor acoustics, crisp decisive sound of heavy paper tearing cleanly in half.\n"
                    "non_diegetic_music: Uplifting cathartic warm piano and luminous strings swell cleanly beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 5,
        "slug": "ep05",
        "title": "第5集：迟到四十九年的红底婚纱照",
        "story_text": "金婚当天午后暖金色老照相馆里，女儿亲手给母亲戴上白头纱，老周穿深色西装红领带红着眼为老伴理平碎发，补上欠了半辈子的深情告白，白发老两口拍下最幸福的金婚红底合影。",
        "shots": [
            {
                "idx": 1, "speaker": "周敏", "cast": ["周敏", "林秀兰"], "length": 141, "seed": 9501,
                "line": "妈，您当年结婚连张合影都没拍，今儿这白头纱戴上，比谁都漂亮！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action warm sunlit medium close-up by the vintage studio mirror. "
                    "Golden afternoon sunbeams stream warmly across the cozy room as 42-year-old Zhou Min (S1) in her beige trench coat smiles through happy glistening tears while gently pinning the delicate sheer white bridal veil onto her mother's silver-grey bob. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, joyful, tender, warmly tearful, and affectionate, (S1) says: <d>[Chinese] 妈，您当年结婚连张合影都没拍，今儿这白头纱戴上，比谁都漂亮！</d> "
                    "Seated peacefully before the mirror in her modest ivory lace bridal dress, 70-year-old Lin Xiulan (S2, strictly silent) smiles shyly and radiantly.\n"
                    "overall_soundscape: Warm quiet wooden portrait studio acoustics, gentle rustle of sheer tulle veil.\n"
                    "non_diegetic_music: Warm uplifting nostalgic acoustic piano and golden strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "周建国", "cast": ["周建国"], "length": 141, "seed": 9502,
                "line": "秀兰……你穿这一身，跟四十九年前嫁给我那天一模一样。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action radiant golden-hour medium close-up. "
                    "The camera pushes slowly onto his softened awestruck face bathed in warm afternoon sunbeams. "
                    "Dressed neatly in his tailored dark navy-charcoal suit, crisp white shirt, and crimson silk necktie, 72-year-old Zhou Jianguo (S1) halts in the golden light gazing off-camera left at his wife, his eyes shining warmly with tender wonder and happy tears. "
                    f"Speaking in a {VOICE_ZHOU_JG}, unexpectedly soft, gentle, awestruck, and warmly husky, (S1) says: <d>[Chinese] 秀兰……你穿这一身，跟四十九年前嫁给我那天一模一样。</d>\n"
                    "overall_soundscape: Warm quiet portrait studio acoustics, soft wooden floor creak.\n"
                    "non_diegetic_music: Tender glowing piano melody and warm strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林秀兰", "cast": ["周建国", "林秀兰"], "length": 141, "seed": 9503,
                "line": "都七十岁的人了，还哄我呢……手怎么还像小伙子似的发抖呀。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action warm medium two-shot before the festive crimson-red velvet backdrop. "
                    "Bathed in luminous golden afternoon light, 72-year-old Zhou Jianguo (S2, silent, dark suit and red tie) and 70-year-old Lin Xiulan (S1, ivory lace bridal dress and sheer white veil) sit close side by side on the wooden studio bench as his weathered hand clasps hers warmly in her lap. "
                    "Glancing affectionately sideways at him with a tear-glistening chuckle, Lin Xiulan teases him softly. "
                    f"Speaking in a {VOICE_LIN_XL}, playfully warm, shyly fond, and glowing with affectionate joy, (S1) says: <d>[Chinese] 都七十岁的人了，还哄我呢……手怎么还像小伙子似的发抖呀。</d>\n"
                    "overall_soundscape: Cozy warm studio acoustics, gentle soft laugh.\n"
                    "non_diegetic_music: Sweet heartwarming piano and strings accompaniment low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "周建国", "cast": ["周建国", "林秀兰"], "length": 124, "seed": 9504,
                "line": "别动，耳边碎发翘起来了，我给你捋平了拍才精神。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action heart-melting tight close-up in golden sunbeams. "
                    "The camera holds tenderly inches from their faces before the softly blurred crimson backdrop. "
                    "72-year-old Zhou Jianguo (S1) lifts his weathered wrinkled hand clumsily yet infinitely gently to tuck a stray lock of silver hair neatly beneath Lin Xiulan's (S2, silent, softly smiling) sheer white bridal veil beside her ear, golden afternoon light illuminating every tender wrinkle. "
                    f"Speaking in a {VOICE_ZHOU_JG}, remarkably tender, gentle, quietly fond, and softly steady, (S1) says: <d>[Chinese] 别动，耳边碎发翘起来了，我给你捋平了拍才精神。</d>\n"
                    "overall_soundscape: Intimate hushed warm studio acoustics, soft brush of fingers against sheer veil.\n"
                    "non_diegetic_music: Luminous tender solo violin and warm piano low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "周建国", "cast": ["周建国"], "length": 158, "seed": 9505,
                "line": "秀兰，这辈子跟了我，没享着大福，还老受我倔脾气，真是委屈你了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action deeply moving golden-hour close-up. "
                    "The camera pushes in very gently as warm golden light rims his silver hair and glistening wet eyes. "
                    "In his dark suit and crimson tie, 72-year-old Zhou Jianguo (S1) gazes lovingly toward his wife off-camera right, his eyes brimming with grateful tears and lips quivering into a deeply sincere tender smile as he finally says the words kept inside for forty-nine years. "
                    f"Speaking in a {VOICE_ZHOU_JG}, deeply heartfelt, softly choked with loving tears, sincere, and profoundly warm, (S1) says: <d>[Chinese] 秀兰，这辈子跟了我，没享着大福，还老受我倔脾气，真是委屈你了。</d>\n"
                    "overall_soundscape: Warm hushed portrait studio acoustics, quiet heartfelt breath.\n"
                    "non_diegetic_music: Transcendent heartwarming piano and sweeping gentle strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "林秀兰", "cast": ["林秀兰"], "length": 158, "seed": 9506,
                "line": "傻老头，一点也不委屈。咱听医生的话好好治，下辈子，你还给我做红烧带鱼。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action radiant golden tearful close-up. "
                    "Golden sunbeams create a luminous halo around her sheer white bridal veil and silver bob before the blurred crimson backdrop. "
                    "Wearing her graceful ivory lace bridal dress, 70-year-old Lin Xiulan (S1) looks left toward her husband with shimmering happy tears rolling down her smiling wrinkled cheeks, radiating pure forgiveness and eternal love. "
                    f"Speaking in a {VOICE_LIN_XL}, glowing with tearful loving laughter, infinitely warm, tender, and reassuring, (S1) says: <d>[Chinese] 傻老头，一点也不委屈。咱听医生的话好好治，下辈子，你还给我做红烧带鱼。</d>\n"
                    "overall_soundscape: Warm intimate studio acoustics, soft tender loving smile in her voice.\n"
                    "non_diegetic_music: Radiant heartwarming piano and soaring golden strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周敏", "cast": ["周敏"], "length": 124, "seed": 9507,
                "line": "好啦爸妈，看镜头！三、二、一——笑一个，金婚快乐！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action joyful sunlit medium close-up beside the tripod camera. "
                    "Standing in warm afternoon sunbeams beside the vintage studio camera in her beige trench coat, 42-year-old Zhou Min (S1) beams brightly through happy glistening tears, waving her hand cheerfully toward her parents to count down for the portrait. "
                    f"Speaking in a {VOICE_ZHOU_MIN}, bright, joyful, warmly choked with happy tears, and celebratory, (S1) says: <d>[Chinese] 好啦爸妈，看镜头！三、二、一——笑一个，金婚快乐！</d>\n"
                    "overall_soundscape: Cozy warm sunlit studio acoustics, crisp vintage camera shutter click at the end.\n"
                    "non_diegetic_music: Joyful warm orchestral strings and bright piano lift cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "周建国", "cast": ["周建国", "林秀兰"], "length": 141, "seed": 9508,
                "line": "秀兰，金婚快乐。往后每一天，我都拉紧你的手，不松开了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SCENE_STUDIO_GOLDEN}, live-action iconic symmetrical grand finale portrait before the crimson-red backdrop. "
                    "The camera pulls back slightly with timeless cinematic warmth bathed in radiant golden afternoon light. "
                    "Sitting tightly side by side, Lin Xiulan (S2, silent, smiling radiantly in her sheer white veil and ivory lace dress) rests her head tenderly against Zhou Jianguo's dark-suited shoulder while their weathered hands clasp firmly together over her lap (gold wedding band gleaming). "
                    "Looking forward with the warmest tear-glistening smile of fifty years together, 72-year-old Zhou Jianguo (S1) speaks softly and happily. "
                    f"Speaking in a {VOICE_ZHOU_JG}, deeply warm, joyful, softly moved, and brimming with lifelong peace, (S1) says: <d>[Chinese] 秀兰，金婚快乐。往后每一天，我都拉紧你的手，不松开了。</d>\n"
                    "overall_soundscape: Warm sunlit studio acoustics, soft gentle camera flash click and peaceful warmth.\n"
                    "non_diegetic_music: Rich deeply moving golden-hour strings and piano resolving into a warm radiant finale chord beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
]


def _kube_pod() -> tuple[str, str]:
    kube = str(Path.home() / ".kube" / "config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pods", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    if not pod:
        raise RuntimeError("未找到运行中的 filmkit Pod")
    return kube, pod


def stage_project_and_keyframes_to_pod():
    """在线上演播台创建项目/4角色/5集40镜，并上传角色定妆照与 40 张首帧关键帧（0 GPU 消耗）。"""
    kube, pod = _kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    missing: list[str] = []
    for ch in CHARACTERS_SPEC:
        if not (assets_dir / ch["asset"]).is_file():
            missing.append(str(assets_dir / ch["asset"]))
    for ep in EPISODES:
        kf_dir = LOCAL_SERIES_DIR / ep["slug"] / "keyframes"
        for s in ep["shots"]:
            p = kf_dir / f"shot_{s['idx']:02d}.jpg"
            if not p.is_file():
                missing.append(str(p))
    if missing:
        raise RuntimeError(f"缺少 {len(missing)} 张素材文件，首项: {missing[0]}")

    # 1. 创建远端目录并拷贝角色参考照 + 40 张关键帧
    mkdir_cmds = [f"mkdir -p {POD_WORK}", f"mkdir -p /data/filmkit/films/{SERIES_SLUG}/assets"]
    for ep in EPISODES:
        mkdir_cmds.append(f"mkdir -p /data/filmkit/films/{SERIES_SLUG}_{ep['slug']}/keyframes /data/filmkit/films/{SERIES_SLUG}_{ep['slug']}/clips_h3")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "sh", "-c", " && ".join(mkdir_cmds)], check=True)

    for ch in CHARACTERS_SPEC:
        src = assets_dir / ch["asset"]
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}/assets/{ch['asset']}"],
            check=True,
        )
    for ep in EPISODES:
        slug = ep["slug"]
        for s in ep["shots"]:
            src = LOCAL_SERIES_DIR / slug / "keyframes" / f"shot_{s['idx']:02d}.jpg"
            dst = f"/data/filmkit/films/{SERIES_SLUG}_{slug}/keyframes/shot_{s['idx']:02d}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:{dst}"], check=True)
    print("[stage] 4 张角色定妆照 + 40 张首帧关键帧已全部上传到 k3s-nas 演播台", flush=True)

    # 2. 在 Studio SQLite 中幂等创建项目、角色、5 集与 40 镜
    seed_payload = {
        "series_name": SERIES_NAME,
        "series_slug": SERIES_SLUG,
        "characters": CHARACTERS_SPEC,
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
                    }
                    for s in ep["shots"]
                ],
            }
            for ep in EPISODES
        ],
    }
    Path("/tmp/gold_seed.json").write_text(json.dumps(seed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold_seed.json", f"memento/{pod}:{POD_WORK}/seed.json"], check=True)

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
        style='Contemporary realistic mainland Chinese family drama, natural story-driven lighting, authentic aged skin texture, 85mm cinema lens',
        aspect='vertical',
        default_engine='h3',
        preset='live_action_drama',
    )
pid = proj['id']

existing_chars = {{c['name']: c for c in s.list_characters(pid)}}
char_ids = {{}}
for ch in data['characters']:
    ref_rel = f"films/{{data['series_slug']}}/assets/{{ch['asset']}}"
    if ch['name'] in existing_chars:
        cid = existing_chars[ch['name']]['id']
        s.update_character(cid, role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)
    else:
        c = s.create_character(pid, name=ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)
        cid = c['id']
    char_ids[ch['name']] = cid

existing_eps = {{e['slug']: e for e in s.list_episodes(pid)}}
ep_ids = {{}}
for ep in data['episodes']:
    slug = ep['slug']
    if slug in existing_eps:
        eid = existing_eps[slug]['id']
        s.update_episode(eid, title=ep['title'], story_text=ep['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
    else:
        e = s.create_episode(
            pid,
            title=ep['title'],
            slug=slug,
            aspect='vertical',
            engine='h3',
            subtitle_preset='cinema_sub',
            story_text=ep['story_text'],
            export_profile='clean_film',
        )
        eid = e['id']
    ep_ids[slug] = eid
    if not s.list_shots(eid):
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
        for sh in created_shots:
            idx = sh['sort_order']
            s.add_shot_candidate(sh['id'], path=f"films/{{data['series_slug']}}_{{slug}}/keyframes/shot_{{idx:02d}}.jpg", kind='image', source='gemini_golden_drama_kf')

s.close()
print('GOLD_STUDIO_META:' + json.dumps({{'project_id': pid, 'episode_ids': ep_ids, 'character_ids': char_ids}}, ensure_ascii=False))
"""
    out = subprocess.check_output(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], text=True)
    meta = None
    for line in out.splitlines():
        if line.startswith("GOLD_STUDIO_META:"):
            meta = json.loads(line.split("GOLD_STUDIO_META:", 1)[1])
            break
    if not meta:
        raise RuntimeError(f"初始化演播台项目失败: {out}")
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[stage] 线上演播台已就绪: project_id={meta['project_id']}, episodes={meta['episode_ids']}", flush=True)
    return meta


def _build_env_check_code() -> str:
    return r"""import json, platform, subprocess, sys
out = {"python": platform.python_version(), "has_gpu": False, "gpu": "", "vram_total_gb": 0.0, "cuda_ok": False}
try:
    r = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10)
    if r.returncode == 0 and r.stdout.strip():
        parts = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        out["has_gpu"] = True
        out["gpu"] = parts[0]
        out["vram_total_gb"] = round(float(parts[1]) / 1024.0, 1) if len(parts) > 1 else 0.0
except Exception:
    pass
try:
    import torch
    out["torch"] = torch.__version__
    if torch.cuda.is_available():
        x = torch.zeros(1, device="cuda")
        _ = (x + 1).item()
        out["cuda_ok"] = True
except Exception as e:
    out["cuda_err"] = str(e)[:120]
print("FILMKIT_ENV:" + json.dumps(out), flush=True)
"""


def _build_dual_launch_code(control_token: str, enable_dual: bool) -> str:
    return f"""import http.server, json, os, re, shutil, socketserver, subprocess, threading, time, urllib.request
from pathlib import Path

CONTROL_TOKEN = {json.dumps(control_token)}
ENABLE_DUAL = {bool(enable_dual)!r}
subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
subprocess.run("pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

def wait_comfy(port, log_path, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{{port}}/system_stats", timeout=2) as r:
                return json.loads(r.read().decode())
        except Exception:
            time.sleep(1)
    raise RuntimeError(f"ComfyUI :{{port}} timeout: " + Path(log_path).read_text(errors="ignore")[-800:])

p1 = subprocess.Popen(["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", "8188"],
                      cwd="/content/ComfyUI", stdout=open("/tmp/comfy_w1.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
stats1 = wait_comfy(8188, "/tmp/comfy_w1.log")

p2 = None
if ENABLE_DUAL:
    p2 = subprocess.Popen(["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", "8189"],
                          cwd="/content/ComfyUI", stdout=open("/tmp/comfy_w2.log", "w"), stderr=subprocess.STDOUT, start_new_session=True)
    try:
        wait_comfy(8189, "/tmp/comfy_w2.log", timeout=90)
    except Exception as e:
        print("W2_SKIP:", e, flush=True)
        ENABLE_DUAL = False

# 控制通道 (8799) 支持运行完毕立刻 runtime.unassign() 停表
class CtrlHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _auth(self):
        return (self.headers.get("Authorization") or "").strip() == f"Bearer {{CONTROL_TOKEN}}"
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200); self.end_headers(); self.wfile.write(b'{{"ok":true}}')
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        if not self._auth():
            self.send_response(401); self.end_headers(); return
        if self.path == "/shutdown":
            self.send_response(200); self.end_headers(); self.wfile.write(b'{{"ok":true,"action":"unassign"}}')
            def _bye():
                time.sleep(1.0)
                subprocess.run("pkill -f '/content/ComfyUI/main.py' || true", shell=True)
                try:
                    from google.colab import runtime
                    runtime.unassign()
                except Exception:
                    os._exit(0)
            threading.Thread(target=_bye, daemon=True).start()
        else:
            self.send_response(404); self.end_headers()

srv = socketserver.ThreadingTCPServer(("127.0.0.1", 8799), CtrlHandler)
threading.Thread(target=srv.serve_forever, daemon=True).start()

if not shutil.which("cloudflared"):
    subprocess.run("curl -sSL -o /usr/local/bin/cloudflared https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x /usr/local/bin/cloudflared", shell=True, check=True)

def start_tunnel(port, tag):
    lf = Path(f"/tmp/cf_{{tag}}.log")
    subprocess.Popen(["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{{port}}", "--no-autoupdate"],
                     stdout=open(lf, "w"), stderr=subprocess.STDOUT, start_new_session=True)
    for _ in range(35):
        m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", lf.read_text(errors="ignore"))
        if m:
            return m.group(0)
        time.sleep(1)
    raise RuntimeError(f"cloudflared :{{port}} failed")

comfy_urls = [start_tunnel(8188, "w1")]
if ENABLE_DUAL:
    comfy_urls.append(start_tunnel(8189, "w2"))
control_url = start_tunnel(8799, "ctrl")
time.sleep(5)

dev = (stats1.get("devices") or [{{}}])[0]
print("FILMKIT_READY:" + json.dumps({{
    "comfy_urls": comfy_urls,
    "control_url": control_url,
    "gpu": dev.get("name", ""),
    "vram_total_gb": round((dev.get("vram_total") or 0)/1024**3, 1),
    "dual_workers": ENABLE_DUAL,
}}), flush=True)
"""


def boot_colab_and_launch_daemon(with_upscale: bool = False):
    """提速档 A（双路跨集并发 H3）+ 提速档 B（SafeSageAttention + 20 步）+ 自动声纹锚点锁死声线。"""
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=120.0))
        if "true" not in conn.lower():
            raise RuntimeError(f"Colab browser connect failed: {conn}")
        cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []

        def run_cell(idx: int, code: str, marker: str, timeout: float):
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
                raise RuntimeError(f"Marker {marker} missing: {out[-600:]}")
            return parsed

        env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 180.0)
        print(f"[colab] ENV: {env}", flush=True)
        deadline = time.time() + 600.0
        while not env.get("has_gpu"):
            if time.time() > deadline:
                raise RuntimeError("AWAITING_GPU_TIMEOUT: 请在 Colab 切换为 G4/A100 GPU 后重试。")
            print("[colab] AWAITING_GPU: 当前为 CPU 运行时，请在 Chrome 中将 Colab 切换为 G4/A100 GPU，每 4 秒自动接管…", flush=True)
            time.sleep(4.0)
            try:
                env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 90.0)
            except Exception:
                env = {"has_gpu": False}

        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            extra_torch_fix = "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"

        # 剧情版仅下载 H3 + ref2va（不下载 14GB SeedVR2，省 ~3 分钟冷启）；1080P 超分模式才带 seedvr2_fp16
        bundles = ["h3", "h3_ref2va", "seedvr2_fp16"] if with_upscale else ["h3", "h3_ref2va"]
        print(f"[colab] Setup ComfyUI + {bundles} + SafeSageAttention (Tier B)...", flush=True)
        setup_info = run_cell(
            1,
            extra_torch_fix + compute._build_setup_code(
                bundles,
                use_gdrive_cache=False,
                with_indextts=False,
                enable_h3_safe_sage=True,
            ),
            "FILMKIT_SETUP:",
            1500.0,
        )
        print(f"[colab] SETUP DONE: models={len(setup_info.get('models', []))}, patches={setup_info.get('patches_applied')}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

        # 提速档 A：>=75GB 大显存 GPU（G4 96GB / A100 80GB）在剧情版与超分版均启双路 W1(8188)+W2(8189)
        enable_dual = bool(float(env.get("vram_total_gb") or 0) >= 75.0)
        token = secrets.token_urlsafe(24)
        ready = run_cell(2, _build_dual_launch_code(token, enable_dual), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        ready["with_upscale"] = with_upscale
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']} vram={ready['vram_total_gb']}GB dual={ready['dual_workers']}", flush=True)
    finally:
        mcp.close()

    # 推送清单与集群独立守护进程到 k3s-nas（脱终端防断流，结束自动停表）
    kube, pod = _kube_pod()
    manifest = {
        "series_slug": SERIES_SLUG,
        "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in EPISODES],
    }
    Path("/tmp/gold_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold_manifest.json", f"memento/{pod}:{POD_WORK}/manifest.json"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(SESSION_FILE), f"memento/{pod}:{POD_WORK}/session.json"], check=True)

    daemon_code = r'''
import concurrent.futures, json, os, queue, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

WORK = Path("/data/filmkit/films/_batch_golden_anniversary_divorce")
MANIFEST = json.loads((WORK / "manifest.json").read_text(encoding="utf-8"))
SESSION = json.loads((WORK / "session.json").read_text(encoding="utf-8"))
SERIES_SLUG = MANIFEST["series_slug"]
COMFY_URLS = SESSION["comfy_urls"]
CONTROL_URL = SESSION["control_url"]
CONTROL_TOKEN = SESSION["control_token"]
WITH_UPSCALE = bool(SESSION.get("with_upscale", False))
ANCHOR_DIR = WORK / "voice_anchors"
ANCHOR_DIR.mkdir(parents=True, exist_ok=True)

def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def shutdown_colab():
    # 停 Colab 计费统一走 filmkit.serve.colab_release：发停机后核实机器真的释放，没停掉会大声报错
    from filmkit.serve.colab_release import release_colab
    return release_colab(CONTROL_URL, CONTROL_TOKEN, log=log)

def upload_unique(host: str, src: Path, unique_name: str) -> str:
    stage = Path("/tmp/gold_unique_uploads")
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
    raise RuntimeError(f"upload failed: {unique_name}")

def main():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    t_all = time.time()
    try:
        # 解析所有可用 Worker 的 fl2va、ref2va、SafeSageAttention 与可选 SeedVR2 模型
        workers = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    m_fl, _ = graphs.resolve_all(c, {"engine": "h3", "upscale_model": "7b_fp16"}, with_upscale=WITH_UPSCALE)
                    ref2va_unet = graphs.resolve_ref2va_model(c)
                    m_ref = None
                    if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                        m_ref, _ = graphs.resolve_all(
                            c,
                            {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "upscale_model": "7b_fp16"},
                            with_upscale=False,
                        )
                    has_sage = bool(c.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch"))
                    workers.append({
                        "wi": wi,
                        "tag": f"W{wi+1}",
                        "host": host,
                        "client": c,
                        "models_fl": m_fl,
                        "models_ref": m_ref,
                        "has_sage": has_sage,
                    })
                    log(f"[W{wi+1}] READY {host} | sage={has_sage} | ref2va={bool(m_ref)}")
                    break
                except Exception as e:
                    log(f"[W{wi+1}] WAIT_TUNNEL ({attempt+1}/40): {e}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {wi+1} tunnel timeout")

        # 构建全部 5 集 40 镜清单
        ep_items = {}
        all_shots = []
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/{SERIES_SLUG}_{slug}")
            (ep_dir / "clips_h3").mkdir(parents=True, exist_ok=True)
            lst = []
            for s in ep["shots"]:
                item = {
                    "slug": slug,
                    "idx": s["idx"],
                    "speaker": s["speaker"],
                    "length": s["length"],
                    "seed": s["seed"],
                    "prompt": s["prompt"],
                    "kf": ep_dir / "keyframes" / f"shot_{s['idx']:02d}.jpg",
                    "raw": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_h3_raw.mp4",
                    "sr": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_1080p_seedvr2.mp4",
                }
                lst.append(item)
                all_shots.append(item)
            ep_items[slug] = lst

        total = len(all_shots)
        done_set = set()
        for it in all_shots:
            if it["raw"].is_file() and it["raw"].stat().st_size > 200_000 and vid.mp4_valid(it["raw"], ff, fp):
                done_set.add((it["slug"], it["idx"]))
        done_h3 = [len(done_set)]
        ep_h3_counts = {slug: sum(1 for x in lst if (x["slug"], x["idx"]) in done_set) for slug, lst in ep_items.items()}
        log(f"=== STAGE 1 (TIER A DUAL-H3 + TIER B SAFE-SAGE 20-STEP): {done_h3[0]}/{total} done, {total - done_h3[0]} remaining across {len(workers)} workers ===")

        # 共享声纹锚点表（speaker -> local wav path）以及每 Worker 已上传文件名缓存
        anchor_lock = threading.Lock()
        anchors: dict[str, Path] = {}
        for spk_wav in ANCHOR_DIR.glob("*.wav"):
            if spk_wav.stat().st_size > 16_000:
                anchors[spk_wav.stem] = spk_wav
        uploaded_anchor_cache: dict[tuple[int, str], str] = {}

        def _get_worker_audio_name(w: dict, speaker: str) -> str | None:
            with anchor_lock:
                wav = anchors.get(speaker)
            if not wav or not wav.is_file() or not w["models_ref"]:
                return None
            ck = (w["wi"], speaker)
            with anchor_lock:
                if ck in uploaded_anchor_cache:
                    return uploaded_anchor_cache[ck]
            nm = upload_unique(w["host"], wav, f"gold_anchor_{w['tag']}_{speaker}.wav")
            with anchor_lock:
                uploaded_anchor_cache[ck] = nm
            return nm

        def _maybe_save_anchor(speaker: str, mp4_path: Path):
            if not speaker:
                return
            with anchor_lock:
                if speaker in anchors:
                    return
            dst = ANCHOR_DIR / f"{speaker}.wav"
            try:
                res = vid.extract_voice_anchor(ff, mp4_path, dst)
                if res and res.is_file():
                    with anchor_lock:
                        anchors[speaker] = res
                    log(f"[VOICE_ANCHOR] LOCKED {speaker} -> {res.name} ({res.stat().st_size//1024} KB)")
            except Exception as e:
                log(f"[VOICE_ANCHOR] skip {speaker}: {e}")

        def _run_one_h3(w: dict, it: dict):
            key = (it["slug"], it["idx"])
            if key in done_set:
                return
            kf_name = upload_unique(w["host"], it["kf"], f"gold_{w['tag']}_{it['slug']}_kf_{it['idx']:02d}.jpg")
            au_name = _get_worker_audio_name(w, it["speaker"])
            prompt_txt = it["prompt"]
            cfg_h3 = {
                "width": 576,
                "height": 1024,
                "fps": 24,
                "steps": 20,
                "sampler": "res_multistep",
                "scheduler": "simple",
                "h3_safe_sage_attention": w["has_sage"],
            }
            if au_name and w["models_ref"]:
                if "<Audio 1>" not in prompt_txt:
                    prompt_txt = prompt_txt.replace(
                        "<Picture 1> (from [Shot 1]) is fully referenced.",
                        "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                    )
                g = graphs.h3_reference_graph(
                    cfg_h3,
                    w["models_ref"],
                    prompt_txt,
                    it["seed"],
                    it["length"],
                    [],
                    f"gold_{w['tag']}_{it['slug']}_s{it['idx']:02d}_ref",
                    ref_audio_names=[au_name],
                    first_frame=kf_name,
                )
                mode_tag = "ref2va+20s"
            else:
                g = graphs.h3_graph(
                    cfg_h3,
                    w["models_fl"],
                    prompt_txt,
                    it["seed"],
                    it["length"],
                    f"gold_{w['tag']}_{it['slug']}_s{it['idx']:02d}_fl",
                    first_frame=kf_name,
                )
                mode_tag = "fl2va+20s"
            if w["has_sage"]:
                mode_tag += "+sage"

            t0 = time.time()
            pid = w["client"].submit(g)
            log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] SUBMITTED ({mode_tag}, {it['length']}f) pid={pid}")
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
            log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] DONE {it['raw'].stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{cnt}/{total}]")
            if ep_c == 8:
                log(f"=== EPISODE_H3_READY: {it['slug'].upper()} ===")
                (WORK / f"READY_H3_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")

        # 预热声纹锚点（先让 W1 跑 ep01 s01 锁周建国声纹、W2 跑 ep01 s02 锁林秀兰声纹，双路并发 ~40s 同步完成！）
        if len(workers) >= 2:
            warm_pairs = []
            if ("ep01", 1) not in done_set:
                warm_pairs.append((workers[0], ep_items["ep01"][0]))
            if ("ep01", 2) not in done_set:
                warm_pairs.append((workers[1], ep_items["ep01"][1]))
            if warm_pairs:
                log(f"=== VOICE ANCHOR WARMUP ({len(warm_pairs)} parallel shots) ===")
                w2_oom_warm = False
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(warm_pairs)) as ex:
                    futs = {ex.submit(_run_one_h3, w, it): (w, it) for w, it in warm_pairs}
                    for fut in concurrent.futures.as_completed(futs):
                        w, it = futs[fut]
                        try:
                            fut.result()
                        except Exception as e:
                            log(f"[WARMUP WARN {w['tag']} {it['slug']} s{it['idx']:02d}]: {e}")
                            if w["wi"] > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                                w2_oom_warm = True
                                try:
                                    w["client"].free()
                                except Exception:
                                    pass
                if w2_oom_warm:
                    log("[DUAL_H3] W2 hit CUDA OOM during warmup, gracefully falling back to W1 single-worker H3")
                    workers = workers[:1]

        # 跨集双路并发队列（每集由单一 Worker 顺序跑完，不同集同时在 W1 + W2 跑，OOM 自动退回 W1）
        ep_q = queue.Queue()
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            rem = [it for it in ep_items[slug] if (it["slug"], it["idx"]) not in done_set]
            if rem:
                ep_q.put((slug, rem))

        w2_off = threading.Event()
        errors = []
        err_lock = threading.Lock()

        def h3_ep_worker(w: dict):
            if w["wi"] > 0:
                time.sleep(5)
            while True:
                if w["wi"] > 0 and w2_off.is_set():
                    return
                try:
                    slug, rem = ep_q.get_nowait()
                except queue.Empty:
                    return
                for pos, it in enumerate(rem):
                    if w["wi"] > 0 and w2_off.is_set():
                        ep_q.put((slug, rem[pos:]))
                        return
                    last_err = None
                    for retry in range(3):
                        try:
                            if retry > 0:
                                it = dict(it, seed=int(it["seed"]) + retry * 1000)
                            _run_one_h3(w, it)
                            last_err = None
                            break
                        except Exception as e:
                            last_err = e
                            log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                            if "OutOfMemory" in str(e) or "CUDA" in str(e):
                                try:
                                    w["client"].free()
                                except Exception:
                                    pass
                                if w["wi"] > 0:
                                    log(f"[DUAL_H3] W2 hit CUDA OOM, offloading remaining {slug} shots back to W1")
                                    w2_off.set()
                                    ep_q.put((slug, rem[pos:]))
                                    return
                            time.sleep(5)
                    if last_err is not None:
                        with err_lock:
                            errors.append(f"{it['slug']} s{it['idx']:02d}: {last_err}")
                        return

        threads = [threading.Thread(target=h3_ep_worker, args=(w,), daemon=True) for w in workers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise RuntimeError("; ".join(errors))

        log(f"=== STAGE 1 COMPLETE ({total}/{total}) in {(time.time()-t_all)/60:.1f} min ===")
        if not WITH_UPSCALE:
            log(f"ALL_5_EPISODES_40_SHOTS_H3_DONE in {(time.time()-t_all)/60:.1f} min")
            (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "h3_only", "elapsed_min": round((time.time()-t_all)/60, 2), "finished_at": time.time()}), encoding="utf-8")
            (WORK / "ERROR.marker").unlink(missing_ok=True)
            return

        # 阶段二：若确认剧情后开启 WITH_UPSCALE，清理 H3 显存并双路并发跑 SeedVR2 7B FP16 1080P
        for w in workers:
            try:
                w["client"].free()
            except Exception:
                pass
        time.sleep(3)
        todo_sr = []
        for it in all_shots:
            if it["sr"].is_file() and it["sr"].stat().st_size > 1_000_000 and vid.mp4_valid(it["sr"], ff, fp):
                ww, hh = vid.probe_resolution(it["sr"], ff, fp)
                if min(ww, hh) >= 1080:
                    continue
            todo_sr.append(it)
        q_sr = queue.Queue()
        for it in todo_sr:
            q_sr.put(it)
        sr_w2_off = threading.Event()
        sr_done = [total - len(todo_sr)]
        cfg_sr = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab",
                  "vae_tile_size": 1088, "vae_overlap": 64, "vae_temporal_size": 48 if len(workers) >= 2 else 64, "vae_temporal_overlap": 8, "chunk_overlap": 2}
        cfg_sr_safe = dict(cfg_sr, vae_tile_size=512, vae_overlap=128, vae_temporal_size=32)

        def sr_worker(w: dict):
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
                        up_nm = upload_unique(w["host"], it["raw"], f"gold_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}.mp4")
                        g = graphs.seedvr2_graph(cfg_sr if retry == 0 else cfg_sr_safe, w["models_fl"], up_nm, f"gold_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}")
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
                        log(f"[SR {w['tag']} {it['slug']} s{it['idx']:02d}] DONE in {time.time()-t0:.1f}s [{cnt}/{total}]")
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[SR {w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            try:
                                w["client"].free()
                            except Exception:
                                pass
                            if w["wi"] > 0:
                                sr_w2_off.set()
                                q_sr.put(it)
                                return
                        time.sleep(5)
                if last_err is not None:
                    with err_lock:
                        errors.append(f"SR {it['slug']} s{it['idx']:02d}: {last_err}")
                    return

        sr_threads = [threading.Thread(target=sr_worker, args=(w,), daemon=True) for w in workers]
        for t in sr_threads:
            t.start()
        for t in sr_threads:
            t.join()
        if errors:
            raise RuntimeError("; ".join(errors))
        log(f"ALL_5_EPISODES_40_SHOTS_1080P_DONE in {(time.time()-t_all)/60:.1f} min")
        (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "1080p", "elapsed_min": round((time.time()-t_all)/60, 2), "finished_at": time.time()}), encoding="utf-8")
        (WORK / "ERROR.marker").unlink(missing_ok=True)
    except Exception as e:
        log(f"FATAL_ERROR: {e}")
        (WORK / "ERROR.marker").write_text(str(e), encoding="utf-8")
        raise
    finally:
        shutdown_colab()

if __name__ == "__main__":
    main()
'''
    Path("/tmp/gold_pod_daemon.py").write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold_pod_daemon.py", f"memento/{pod}:{POD_WORK}/pod_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{POD_WORK}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING GOLDEN_ANNIVERSARY DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{POD_WORK}/pod_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_GOLD_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{POD_WORK}/daemon.log', errors='replace').read().splitlines()[-10:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def master_episodes_and_full_movie(use_1080p: bool = False, target_eps: list[int] | None = None, build_full: bool = True):
    """压制纯净电影版（clean_film：无说话人前缀、无片头尾卡、适老化清晰大字幕、0.6s 自然淡出）并同步线上演播台。"""
    kube, pod = _kube_pod()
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
            # clean_film：严格不带说话人前缀，适老化清晰纯台词字幕
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
            cur_t += dur

        total = sum(durations)
        ass_name = f"{SERIES_SLUG}_{slug}.ass"
        vid.write_ass(
            work / ass_name,
            sub_entries,
            width=w_out,
            height=h_out,
            preset="cinema_sub",
            title_banner="",
            split_sentences=True,
            highlight_keywords=(),
            subtitle_pauses=sub_pauses,
            strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff,
            work,
            "_cat.mp4",
            f"{SERIES_SLUG}_{slug}_h3_{tag}_final.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name),
            native_audio=native_audio,
            native_volume=1.0,
            fade_out=0.6,
            video_fade_out=0.6,
            total=total,
            crf=16,
            preset="medium",
            threads=4,
            loudnorm=True,
            target_lufs=-15.0,
            film_finish=False,
        )
        final_local = local_out / f"{SERIES_SLUG}_{slug}_h3_{tag}_final.mp4"
        shutil.copy2(out_mp4, final_local)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
        print(f"MASTER_DONE [{slug} {tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        # 上传成片到线上演播台并回写分镜动态候选
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/{SERIES_SLUG}_{slug}_final.mp4"], check=True)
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
print('STUDIO_SYNCED_{slug.upper()}: 8')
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
        ass_name = f"{SERIES_SLUG}_full_{tag}.ass"
        vid.write_ass(
            work / ass_name,
            sub_entries,
            width=w_out,
            height=h_out,
            preset="cinema_sub",
            title_banner="",
            split_sentences=True,
            highlight_keywords=(),
            subtitle_pauses=sub_pauses,
            strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat_full.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_full_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff,
            work,
            "_cat_full.mp4",
            f"{SERIES_SLUG}_full_movie_{tag}.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name),
            native_audio=native_audio,
            native_volume=1.0,
            fade_out=0.6,
            video_fade_out=0.6,
            total=total,
            crf=17,
            preset="medium",
            threads=4,
            loudnorm=True,
            target_lufs=-15.0,
            film_finish=False,
        )
        final_full = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_full_movie_{tag}.mp4"
        shutil.copy2(out_mp4, final_full)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_full.name)
        print(f"FULL_MOVIE_DONE [{tag}]: {final_full} ({total:.2f}s, {final_full.stat().st_size/1024/1024:.2f} MB)", flush=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", f"/data/filmkit/films/{SERIES_SLUG}_full_movie"], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_full), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}_full_movie/{SERIES_SLUG}_full_movie_final.mp4"], check=True)
        sync_full_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
eps = s.list_episodes('{proj_id}')
ep = next((e for e in eps if e['slug'] == 'full_movie'), None)
if not ep:
    ep = s.create_episode('{proj_id}', title='完整微电影版（5分钟无分集 · 视频号纯净版）', slug='full_movie', aspect='vertical', engine='external', subtitle_preset='cinema_sub', export_profile='clean_film')
if not s.list_shots(ep['id']):
    s.replace_episode_shots(ep['id'], [{{'shot_type': 'clip', 'duration': {total:.1f}, 'motion': 'none', 'cast': ['周建国','林秀兰','周敏','陈志远'], 'dialogue': '全片无分集完整微电影母版（{tag}）', 'subtitle': '', 'prompt': 'Full 5-episode clean micro-film ({tag})'}}])
sh = s.list_shots(ep['id'])[0]
s.add_shot_candidate(sh['id'], path='films/{SERIES_SLUG}_full_movie/{SERIES_SLUG}_full_movie_final.mp4', kind='clip', source='full_movie_{tag}')
s.close()
print('STUDIO_SYNCED_FULL_MOVIE:', ep['id'])
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_full_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_project_and_keyframes_to_pod()
    elif mode == "render_h3":
        boot_colab_and_launch_daemon(with_upscale=False)
    elif mode == "render_1080p":
        boot_colab_and_launch_daemon(with_upscale=True)
    elif mode == "master_h3":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_episodes_and_full_movie(use_1080p=False, target_eps=eps, build_full=(eps is None))
    elif mode == "master_1080p":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_episodes_and_full_movie(use_1080p=True, target_eps=eps, build_full=(eps is None))
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
