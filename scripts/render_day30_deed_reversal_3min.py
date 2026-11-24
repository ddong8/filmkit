#!/usr/bin/env python3
"""《离婚冷静期最后一天，他带新欢来收房，我亮出了真正房本》3分钟完整独立爽片（3幕×11镜 = 33镜 · 总时长约 200秒 / 3分20秒）
全白昼阳光高层江景大平层 + 高颜值 S+ 都市男女主 + 双路并发 H3 (20步) + 自动角色声纹锁 (ref2va) + 双路 SeedVR2 7B FP16 1080P 超分

流程：
1) `stage`: 在线上 k3s-nas 演播台同步项目、4 位锁定高颜值角色与 3 幕 33 镜并上传 33 张精选首帧关键帧（0 GPU 消耗）。
2) `render_h3`: 拉起 Colab 大显存 GPU（优先 G4 96GB 双路并发），先跑完 33 镜 576×1024 剧情版，跑完自动释放 GPU。
3) `master_h3`: 压制 576P 剧情版（无片头花字、无说话人冒号、无黑底尾卡）供确认剧情无误。
4) `resume_1080p` / `master_1080p`: 剧情确认无误后再统一双路 1080P SeedVR2 超分并输出终版母带。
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

from filmkit import colab_session
from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.serve import compute
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = "day30_deed_reversal"
SERIES_NAME = "离婚冷静期最后一天，他带新欢来收房，我亮出了真正房本"
SESSION_FILE = Path("/tmp/colab_day30_deed_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta_3min.json"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / SERIES_SLUG
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}_3min"

# 4 位高颜值固定角色音色锚定（真实都市普通话，零播音腔，声线辨识度极强）
VOICE_SHEN = (
    "natural realistic poised 31-year-old mainland Chinese female executive voice, "
    "crisp cool-calm articulate Mandarin with effortless grace, subtle sharp amusement and quiet authority, zero theatrical cadence"
)
VOICE_LU = (
    "natural realistic 34-year-old mainland Chinese urban businessman voice, "
    "arrogant clipped boastful Mandarin early on, cracking into breathless panicked trembling remorse later, zero theatrical cadence"
)
VOICE_LIN = (
    "natural realistic 27-year-old mainland Chinese young woman voice, "
    "bright smug slightly shrill flirtatious Mandarin with mocking sarcasm early on, snapping into sharp cold annoyance later, zero theatrical cadence"
)
VOICE_ZHOU = (
    "natural realistic composed 39-year-old mainland Chinese senior corporate lawyer male voice, "
    "steady resonant measured authoritative Mandarin with crisp legal precision, zero theatrical cadence"
)

# 明亮通透的高奢阳光场景锚点（符合 R-BRIGHT-HIGHKEY-VISUALS 明亮吸睛规则）
SCENE_PENTHOUSE_LIVING = (
    "Top-tier contemporary Shanghai luxury television drama (Tencent/iQIYI S+ quality), "
    "radiant bright sunlit high-floor river-view penthouse living room at 11:00 AM clear sunny daylight, "
    "abundant luminous natural daylight streaming through panoramic floor-to-ceiling windows overlooking glistening bright skyline and river, "
    "airy ivory-cream modular sofa, sleek warm beige travertine marble coffee table, light oak flooring, subtle fresh white orchids, "
    "clean bright high-key editorial beauty lighting, luminous fair East Asian skin tones, 85mm cinema prime lens"
)
SCENE_PENTHOUSE_FOYER = (
    "Top-tier contemporary Shanghai luxury television drama, bright airy sunlit penthouse foyer and white-marble hallway entrance "
    "in crisp 11:30 AM daylight, tall walnut-and-cream double entry door, luminous soft diffused lighting, clean high-key luxury aesthetic"
)
SCENE_WATERFRONT_PLAZA = (
    "Top-tier contemporary Shanghai luxury television drama, radiant clear noon sunlight at an upscale modern glass-facade riverside plaza, "
    "sparkling blue sky and bright modern financial skyline softly blurred behind, golden luminous beauty daylight, uplifting cinema look"
)

CHARACTERS_SPEC = [
    {
        "name": "沈知意",
        "role": "女主 · 31岁冷静高智商资管创始人/隐形产权人",
        "look": "31岁国产S+都市女主高颜值，冷白通透肌肤，深棕微卷中长发柔顺披肩、左侧别耳后露细巧珍珠耳钉，身着高奢剪裁奶白色真丝西装外套内搭香槟米丝质内搭，淡雅精致妆容，神情从容优雅",
        "voice": "zh-CN-XiaoxiaoNeural",
        "asset": "char_shen_zhiyi.jpg",
        "slug": "shen_zhiyi",
    },
    {
        "name": "陆景川",
        "role": "前夫 · 34岁傲慢自负的创业公司老板",
        "look": "34岁都市轻熟帅气男，利落偏分短黑发，身着修身藏青色商务西装外套内搭雪白衬衫微敞领口、银色钢带表，前期居高临下冷笑傲慢，后期冷汗破防",
        "voice": "zh-CN-YunxiNeural",
        "asset": "char_lu_jingchuan.jpg",
        "slug": "lu_jingchuan",
    },
    {
        "name": "林薇薇",
        "role": "新欢 · 27岁虚荣精明网红风绿茶女",
        "look": "27岁明艳精致都市年轻女孩，栗色大波浪长卷发，身着亮眼樱花粉修身小香风粗花呢短外套配纯白百褶短裙，肩挎浅米色链条小方包，妆容精致神态张扬",
        "voice": "zh-CN-XiaoyiNeural",
        "asset": "char_lin_weiwei.jpg",
        "slug": "lin_weiwei",
    },
    {
        "name": "周衡",
        "role": "首席法务 · 39岁启明资本/知意资管首席律师",
        "look": "39岁儒雅干练商务精英男，短黑发配细框金丝眼镜，身着炭灰色三件套西装配浅蓝衬衫与深蓝真丝领带，手提深棕真皮公文包，沉稳有气场",
        "voice": "zh-CN-YunjianNeural",
        "asset": "char_zhou_heng.jpg",
        "slug": "zhou_heng",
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
        "title": "第一幕：离婚冷静期最后一天，他带新欢拍钥匙收房，我亮出真正房本",
        "story_text": "离婚冷静期到期当天中午，陆景川带着新欢林薇薇登门拍钥匙逼沈知意两小时内搬出两千八百万江景房。沈知意不哭不闹，优雅甩出写着自己单独所有的红色不动产证与当年婆婆亲签的公证抵债协议，当场打脸。",
        "shots": [
            {
                "idx": 1, "speaker": "陆景川", "cast": ["陆景川", "林薇薇"], "length": 141, "seed": 9101,
                "line": "冷静期今天中午十二点到期，限你两小时搬出去，这房子是我家出的首付。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action sharp high-key medium close-up across the bright beige travertine coffee table. Wearing his tailored navy suit jacket over crisp white shirt, 34-year-old Lu Jingchuan (S1) leans forward arrogantly and slaps a set of brass house keys firmly onto the marble tabletop with a smug condescending sneer while Lin Weiwei stands smugly beside him.",
                    VOICE_LU, "arrogant, clipped, condescending and impatient",
                    "冷静期今天中午十二点到期，限你两小时搬出去，这房子是我家出的首付。",
                    "Bright luxury apartment room tone, sharp crisp metallic clack of house keys hitting marble table.",
                    "Sleek taut modern urban cello pluck low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "林薇薇", "cast": ["林薇薇", "陆景川"], "length": 141, "seed": 9102,
                "line": "知意姐，景川把主卧衣帽间都留给我了，你那些旧东西，别占地方了。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright luminous medium close-up. Wearing her blush-pink tweed Chanel-style jacket over white pleated skirt with chestnut wavy hair, 27-year-old Lin Weiwei (S1) links her arm possessively through Lu Jingchuan's navy sleeve, glancing around the sunlit river-view living room with a gloating mocking smile.",
                    VOICE_LIN, "smug, sugary-sarcastic, flaunting and dismissive",
                    "知意姐，景川把主卧衣帽间都留给我了，你那些旧东西，别占地方了。",
                    "Clean sunlit luxury apartment acoustics, subtle rustle of luxury handbag chain.",
                    "Playful sharp pizzicato strings underscore low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9103,
                "line": "陆景川，你确定这套两千八百万的江景房，写的是你陆家的名字？",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action radiant high-key medium close-up on the cream modular sofa. Wearing her immaculate ivory silk blazer over champagne silk top with pearl studs and glossy dark-brown waves, 31-year-old Shen Zhiyi (S1) calmly takes a composed sip from a fine white porcelain teacup, sets it gently down, and looks up with an unruffled coolly amused smile.",
                    VOICE_SHEN, "cool, unhurried, lightly amused with quiet lethal poise",
                    "陆景川，你确定这套两千八百万的江景房，写的是你陆家的名字？",
                    "Quiet bright penthouse acoustics, delicate crisp clink of porcelain teacup on saucer.",
                    "Cool confident minimalist piano motif low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9104,
                "line": "别装傻了，当年我妈出的五百万首付，你嫁进来这三年天天在家写方案，一分钱没挣过！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright medium close-up against sunlit panoramic windows. Hands tucked arrogantly in his navy trouser pockets, 34-year-old Lu Jingchuan (S1) lets out a dismissive scoff and shakes his head with supreme overconfidence.",
                    VOICE_LU, "scoffing, loud, dismissive and boastful",
                    "别装傻了，当年我妈出的五百万首付，你嫁进来这三年天天在家写方案，一分钱没挣过！",
                    "Crisp airy luxury living room acoustics.",
                    "Subtle rhythmic tense pulse low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "林薇薇", "cast": ["林薇薇"], "length": 129, "seed": 9105,
                "line": "就是呀，难不成这房产证上，还真能变出知意姐一个人的名字来？",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright glossy close-up. Covering her smiling lips delicately with manicured fingers, 27-year-old Lin Weiwei (S1) in her blush-pink tweed jacket gives a mocking giggle while eyeing Shen Zhiyi smugly.",
                    VOICE_LIN, "giggling, mocking, dripping with smug sarcasm",
                    "就是呀，难不成这房产证上，还真能变出知意姐一个人的名字来？",
                    "Bright penthouse room tone, light mocking giggle.",
                    "Light ironic string pluck low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9106,
                "line": "睁大眼看清楚，单独所有，沈知意。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action crisp elegant medium close-up. Sitting effortlessly poised in her ivory silk blazer, 31-year-old Shen Zhiyi (S1) slides a crisp crimson hardcover property deed booklet out of an ivory leather portfolio and pushes it smoothly across the sunlit travertine coffee table with a calm triumphant smile.",
                    VOICE_SHEN, "crisp, composed, quietly triumphant and razor-sharp",
                    "睁大眼看清楚，单独所有，沈知意。",
                    "Bright penthouse acoustics, smooth decisive slide of hardcover booklet across polished marble.",
                    "Crisp confident bass swell and modern piano chord low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9107,
                "line": "不可能！这房子明明是我婚前签的认购书，你怎么可能改掉产权人？！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action dramatic sunlit close-up. Snatching the crimson property deed booklet open with both hands, 34-year-old Lu Jingchuan (S1) freezes in sheer disbelief, eyes widening sharply as color drains from his face.",
                    VOICE_LU, "shocked, incredulous, voice pitching up in sudden panic",
                    "不可能！这房子明明是我婚前签的认购书，你怎么可能改掉产权人？！",
                    "Crisp rustle of thick property certificate pages flipped rapidly.",
                    "Sharp dramatic string stab and tense low pulse beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "沈知意", "cast": ["沈知意"], "length": 156, "seed": 9108,
                "line": "三年前你公司资金链断了，连那五百万首付都是拆东墙挪用公款，是谁签的借款转产权协议？",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action luminous poised close-up on the cream sofa. Leaning back gracefully with folded hands in her ivory silk blazer, 31-year-old Shen Zhiyi (S1) holds Lu Jingchuan's gaze calmly as golden daylight highlights her composed expression.",
                    VOICE_SHEN, "steady, matter-of-fact, unshakeably calm and incisive",
                    "三年前你公司资金链断了，连那五百万首付都是拆东墙挪用公款，是谁签的借款转产权协议？",
                    "Clean quiet sunlit apartment acoustics.",
                    "Measured sleek thriller strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "沈知意", "cast": ["沈知意"], "length": 156, "seed": 9109,
                "line": "你妈当年亲自去公证处签的字，我拿婚前八百万存款和专利授权费替你填的窟窿，房子早抵给我了。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action crisp high-key medium close-up. 31-year-old Shen Zhiyi (S1) calmly slides a thick notarized legal folder with crimson seal accents across the beige marble coffee table, tapping its corner lightly with one slender finger.",
                    VOICE_SHEN, "clear, articulate, calm yet utterly crushing",
                    "你妈当年亲自去公证处签的字，我拿婚前八百万存款和专利授权费替你填的窟窿，房子早抵给我了。",
                    "Crisp tap of finger on paper folder on marble table.",
                    "Building crisp modern orchestral tension low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "陆景川", "cast": ["陆景川"], "length": 156, "seed": 9110,
                "line": "那也是婚内替我周转！我公司现在估值上亿，大不了我还你八百万，房子还是我的！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright tense close-up. Fingers trembling slightly around the crimson deed booklet, 34-year-old Lu Jingchuan (S1) forces a blustering defensive scowl, raising his voice desperately to save face in front of Lin Weiwei.",
                    VOICE_LU, "flustered, blustering, defensive and loudly overcompensating",
                    "那也是婚内替我周转！我公司现在估值上亿，大不了我还你八百万，房子还是我的！",
                    "Sharp crinkle of paper gripped tightly in sweating hands.",
                    "Tight urgent rhythmic strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "林薇薇", "cast": ["林薇薇", "陆景川"], "length": 156, "seed": 9111,
                "line": "景川别气，下周咱们搬进新租的陆家嘴顶层办公室，签完大单随手买三套，不稀罕她这套旧房！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright medium two-shot. Hurrying to smooth Lu Jingchuan's navy lapel with a sycophantic flattering smile, 27-year-old Lin Weiwei (S1) in her blush-pink tweed jacket tosses her chestnut waves and casts a haughty glance at Shen Zhiyi.",
                    VOICE_LIN, "flattering, haughty, eagerly trying to boost his ego",
                    "景川别气，下周咱们搬进新租的陆家嘴顶层办公室，签完大单随手买三套，不稀罕她这套旧房！",
                    "Bright luxury room tone, gentle fabric pat.",
                    "Subtle wry playful string underscore low beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "title": "第二幕：启明首席律师登门，新办公室解约加三千万融资当场否决",
        "story_text": "正当陆景川炫耀陆家嘴顶层新总部与下周融资时，知名首席法务周衡应声登门恭敬称呼沈知意为沈总，当场宣读整层大厦解约函与三千万过桥融资否决书。银行抽贷短信瞬间弹出，林薇薇当场变脸翻船。",
        "shots": [
            {
                "idx": 1, "speaker": "沈知意", "cast": ["沈知意"], "length": 132, "seed": 9201,
                "line": "陆家嘴寰宇大厦二十八层？真巧，周律师应该正好到门口了。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action radiant high-key close-up. Lifting her slim wrist gracefully to check her refined dress watch, 31-year-old Shen Zhiyi (S1) smiles faintly with cool calm timing as bright sunlight gleams across her ivory silk blazer.",
                    VOICE_SHEN, "lightly amused, impeccably timed, serenely confident",
                    "陆家嘴寰宇大厦二十八层？真巧，周律师应该正好到门口了。",
                    "Quiet bright penthouse acoustics, soft distant chime of modern luxury smart doorbell.",
                    "Clever crisp minimalist pizzicato and bass note low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "周衡", "cast": ["周衡"], "length": 141, "seed": 9202,
                "line": "沈总，所有资产交割与解约函都备齐了。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_FOYER,
                    "live-action crisp sunlit medium shot at the bright luxury penthouse entrance. Stepping briskly through the open tall walnut-and-cream door carrying a dark-brown leather briefcase, 39-year-old Zhou Heng (S1) in his charcoal three-piece suit and gold-rimmed glasses gives a respectful poised nod toward Shen Zhiyi.",
                    VOICE_ZHOU, "calm, respectful, crisp and thoroughly professional",
                    "沈总，所有资产交割与解约函都备齐了。",
                    "Crisp luxury foyer acoustics, clean click of entry door and measured leather dress shoes on marble.",
                    "Authoritative modern corporate drama strings rising gently beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9203,
                "line": "周衡律师？启明资本的首席法务！你怎么会来我家，还叫沈知意什么……沈总？！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright shocked close-up. Whipping around toward the sunlit entrance, 34-year-old Lu Jingchuan (S1) in his navy suit stares at Zhou Heng with jaw dropped and eyes wide in stunned recognition.",
                    VOICE_LU, "stunned, stammering, voice cracking in total disbelief",
                    "周衡律师？启明资本的首席法务！你怎么会来我家，还叫沈知意什么……沈总？！",
                    "Bright penthouse room tone, quick sharp intake of breath.",
                    "Dramatic percussive swell low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "周衡", "cast": ["周衡", "陆景川"], "length": 156, "seed": 9204,
                "line": "陆先生，寰宇大厦整层二十八楼，去年已由沈总名下的知意资管全资收购。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action crisp high-key medium two-shot in the sunlit living room. Adjusting his thin gold-rimmed glasses calmly, 39-year-old Zhou Heng (S1) in his charcoal suit extends a sleek navy-blue legal folder directly toward frozen Lu Jingchuan.",
                    VOICE_ZHOU, "measured, courteous yet devastatingly authoritative",
                    "陆先生，寰宇大厦整层二十八楼，去年已由沈总名下的知意资管全资收购。",
                    "Clean luxury living room acoustics, crisp rustle of legal dossier.",
                    "Sleek unstoppable modern strings driving low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "周衡", "cast": ["周衡"], "length": 156, "seed": 9205,
                "line": "由于贵司存在隐瞒关联担保与虚假履约，我方正式通知，您新办公室租赁合同即刻依法终止。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action sharp authoritative close-up in luminous daylight. Holding open a crisp legal notice while looking steadily over his gold-rimmed glasses, 39-year-old Zhou Heng (S1) delivers each word with calm courtroom clarity.",
                    VOICE_ZHOU, "firm, crisp, unemotional legal finality",
                    "由于贵司存在隐瞒关联担保与虚假履约，我方正式通知，您新办公室租赁合同即刻依法终止。",
                    "Quiet bright penthouse acoustics, crisp turn of official document page.",
                    "Deep poised cello rhythm low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "林薇薇", "cast": ["林薇薇", "陆景川"], "length": 141, "seed": 9206,
                "line": "什么？！景川，你不是说那层楼是你跟大资本谈下来的总部吗？！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright tense medium two-shot. Instantly yanking her arm away from Lu Jingchuan's navy sleeve, 27-year-old Lin Weiwei (S1) in her blush-pink tweed jacket stares at him with wide alarmed eyes and an accusing shriek.",
                    VOICE_LIN, "alarmed, sharp, shrill and suddenly suspicious",
                    "什么？！景川，你不是说那层楼是你跟大资本谈下来的总部吗？！",
                    "Bright penthouse room tone, abrupt rustle of jacket sleeve pulling back.",
                    "Tense urgent string ostinato low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9207,
                "line": "沈知意，你到底是什么人？！你这三年在我家，一直在骗我？！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action intense high-key close-up. Faint sheen of cold sweat appearing on his forehead, 34-year-old Lu Jingchuan (S1) whips back toward Shen Zhiyi, chest heaving and voice shaking with humiliation and shock.",
                    VOICE_LU, "shaken, hoarse, trembling with stunned humiliation",
                    "沈知意，你到底是什么人？！你这三年在我家，一直在骗我？！",
                    "Bright penthouse acoustics, shaky sharp breath.",
                    "Rising dramatic string tension low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "沈知意", "cast": ["沈知意"], "length": 156, "seed": 9208,
                "line": "我没骗你，是你从来只顾着炫耀，连我婚前创办的资管公司叫什么都没问过。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action iconic radiant backlit medium close-up by the panoramic river-view windows. Standing tall and serene in her ivory silk blazer bathed in gleaming golden-white noon light, 31-year-old Shen Zhiyi (S1) turns gracefully with crystal-clear calm eyes and an effortless poised half-smile.",
                    VOICE_SHEN, "crystal-clear, unhurried, calmly devastating and deeply dignified",
                    "我没骗你，是你从来只顾着炫耀，连我婚前创办的资管公司叫什么都没问过。",
                    "Airy sunlit penthouse silence, crisp clear voice.",
                    "Majestic crisp modern piano and cello theme low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "周衡", "cast": ["周衡"], "length": 156, "seed": 9209,
                "line": "另外，您下周指望续命的三千万过桥融资，唯一领投方就是沈总的基金，风控已正式否决。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action crisp sunlit medium close-up. Setting a second neatly bound official risk-veto folder decisively onto the center of the beige marble coffee table, 39-year-old Zhou Heng (S1) delivers the final corporate blow with calm precision.",
                    VOICE_ZHOU, "calm, resonant, unyielding legal authority",
                    "另外，您下周指望续命的三千万过桥融资，唯一领投方就是沈总的基金，风控已正式否决。",
                    "Firm clean thud of legal folder placed on polished marble tabletop.",
                    "Powerful decisive orchestral hit tapering into sleek tension beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9210,
                "line": "完了……银行刚发来抽贷预警短信了……",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action dramatic sunlit medium close-up. Knees buckling weakly onto the edge of the cream sofa, 34-year-old Lu Jingchuan (S1) clutches his furiously buzzing smartphone with shaking hands, staring down in total bloodless dread.",
                    VOICE_LU, "hollow, breathless, voice trembling in utter collapse",
                    "完了……银行刚发来抽贷预警短信了……",
                    "Rapid urgent smartphone vibration buzzes echoing in bright quiet room.",
                    "Heavy hollow low piano chord sustaining beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "林薇薇", "cast": ["林薇薇", "陆景川"], "length": 156, "seed": 9211,
                "line": "陆景川，你连房子和公司都是空的还骗我当老板娘？这婚你自己离吧，别连累我！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright sharp medium two-shot. Instantly dropping all sweetness with a disgusted sneer, 27-year-old Lin Weiwei (S1) in her blush-pink tweed jacket slings her beige chain bag sharply onto her shoulder and steps cleanly back away from slumped Lu Jingchuan.",
                    VOICE_LIN, "cold, shrill, disgusted and ruthlessly self-serving",
                    "陆景川，你连房子和公司都是空的还骗我当老板娘？这婚你自己离吧，别连累我！",
                    "Crisp metallic jingle of handbag chain slung swiftly over shoulder.",
                    "Sharp brisk ironic cello rhythm low beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "title": "第三幕：新欢秒逃前夫崩溃求复婚，大女主亮离婚证奔赴阳光新生",
        "story_text": "林薇薇见势不妙当场翻脸摔门离去；陆景川彻底破防苦苦哀求取消离婚，被沈知意冷静拒绝并交由周律师送达清退与八百万借款催告函。正午阳光下，沈知意领完离婚证优雅微笑，迈向自由轻盈的新人生。",
        "shots": [
            {
                "idx": 1, "speaker": "林薇薇", "cast": ["林薇薇"], "length": 129, "seed": 9301,
                "line": "以后别再联系我，真晦气！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_FOYER,
                    "live-action bright brisk medium shot in the sunlit marble foyer. Striding rapidly toward the tall entry door on heels, 27-year-old Lin Weiwei (S1) in her blush-pink tweed jacket yanks the handle open and tosses one disdainful parting glare back over her shoulder.",
                    VOICE_LIN, "snappy, scornful, rushing to escape",
                    "以后别再联系我，真晦气！",
                    "Crisp rapid click of high heels on marble floor and sharp door swing.",
                    "Brisk receding strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 2, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9302,
                "line": "知意，我错了！都是林薇薇哄骗我的，我心里一直只有你！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright emotional close-up. Spinning back from the closed front door with reddened desperate eyes and disheveled collar, 34-year-old Lu Jingchuan (S1) lunges anxiously to the coffee table pleading frantically toward Shen Zhiyi.",
                    VOICE_LU, "frantic, desperate, pleading with cracking remorse",
                    "知意，我错了！都是林薇薇哄骗我的，我心里一直只有你！",
                    "Echo of closed door fading into bright penthouse room tone.",
                    "Taut emotional strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 3, "speaker": "陆景川", "cast": ["陆景川", "沈知意"], "length": 156, "seed": 9303,
                "line": "冷静期还有最后半小时，咱俩不去领证了！三年夫妻情分你不能说断就断啊！",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action crisp high-key medium two-shot. Desperate Lu Jingchuan (S1) reaches eagerly forward trying to grasp Shen Zhiyi's ivory sleeve, while poised Shen Zhiyi steps half a pace back with effortless cool dignity so his hand grabs empty air.",
                    VOICE_LU, "choked, pleading desperately, voice trembling",
                    "冷静期还有最后半小时，咱俩不去领证了！三年夫妻情分你不能说断就断啊！",
                    "Bright penthouse room tone, soft crisp step back on light wood floor.",
                    "Restrained poignant cello underscore low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 4, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9304,
                "line": "陆景川，你求的从来不是我，是替你填窟窿的钱和最后的遮羞布。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action stunning luminous close-up. Bathed in clear noon sunlight streaming from the tall river windows, 31-year-old Shen Zhiyi (S1) in her ivory silk blazer gazes down calmly with total lucidity and zero anger—completely free and unmoved.",
                    VOICE_SHEN, "cool, crystal-clear, calm and completely detached",
                    "陆景川，你求的从来不是我，是替你填窟窿的钱和最后的遮羞布。",
                    "Serene sunlit room tone.",
                    "Clean crisp solitary piano chords low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 5, "speaker": "沈知意", "cast": ["沈知意", "周衡"], "length": 141, "seed": 9305,
                "line": "周律师，把最后一份文件给陆先生，顺便请物业带他拿走玄关那只行李箱。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright poised medium two-shot. Turning gracefully toward composed Zhou Heng standing beside her in his charcoal suit, 31-year-old Shen Zhiyi (S1) gives a crisp understated nod of instruction.",
                    VOICE_SHEN, "composed, decisive, effortless executive grace",
                    "周律师，把最后一份文件给陆先生，顺便请物业带他拿走玄关那只行李箱。",
                    "Clean sunlit apartment acoustics.",
                    "Steady uplifting modern strings entering softly beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 6, "speaker": "周衡", "cast": ["周衡"], "length": 156, "seed": 9306,
                "line": "陆先生，这是房产清退告知函，以及当年八百万借款本息的正式催告书。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action sharp high-key medium close-up. Setting a final bound legal envelope cleanly beside the brass keys on the marble coffee table, 39-year-old Zhou Heng (S1) speaks with polite unyielding legal firmness.",
                    VOICE_ZHOU, "measured, courteous, legally ironclad",
                    "陆先生，这是房产清退告知函，以及当年八百万借款本息的正式催告书。",
                    "Clean crisp placement of legal document on marble beside house keys.",
                    "Firm dignified orchestral chord low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 7, "speaker": "陆景川", "cast": ["陆景川"], "length": 141, "seed": 9307,
                "line": "知意……求你再给我一次机会，我把公司股份全转给你行不行……",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action bright dramatic medium shot. Completely defeated and slumping back into the cream sofa, 34-year-old Lu Jingchuan (S1) buries his forehead briefly in one trembling hand, looking up helplessly with hollowed regretful eyes.",
                    VOICE_LU, "broken, defeated, hoarse quiet desperation",
                    "知意……求你再给我一次机会，我把公司股份全转给你行不行……",
                    "Quiet sunlit room tone, heavy defeated exhale.",
                    "Subtle fading low strings beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 8, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9308,
                "line": "不必了，你的公司早已资不抵债，而我的人生，从今天起轻装上阵。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_LIVING,
                    "live-action radiant triumphant close-up. Looking down one final time with a serene liberating smile, 31-year-old Shen Zhiyi (S1) in her glowing ivory silk blazer lifts her chin gracefully as sunlight catches her pearl earrings.",
                    VOICE_SHEN, "warmly confident, liberated, calm and luminous",
                    "不必了，你的公司早已资不抵债，而我的人生，从今天起轻装上阵。",
                    "Bright airy penthouse tone.",
                    "Uplifting bright modern strings and piano blossoming gently beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 9, "speaker": "周衡", "cast": ["周衡", "沈知意"], "length": 141, "seed": 9309,
                "line": "沈总，民政局预约的十二点整办理窗口，车已在楼下候着。",
                "prompt": _h3_prompt(
                    SCENE_PENTHOUSE_FOYER,
                    "live-action luminous high-key medium two-shot in the sunlit foyer. Holding open the tall entry door with a warm respectful smile, 39-year-old Zhou Heng (S1) gestures politely as poised Shen Zhiyi walks past carrying her ivory structured handbag.",
                    VOICE_ZHOU, "warm, respectful, upbeat and professional",
                    "沈总，民政局预约的十二点整办理窗口，车已在楼下候着。",
                    "Crisp airy foyer acoustics, confident heels stepping smoothly onto marble.",
                    "Bright uplifting contemporary piano and soaring strings low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 10, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9310,
                "line": "走吧，十二点整，该给过去画上一个体面的句号了。",
                "prompt": _h3_prompt(
                    SCENE_WATERFRONT_PLAZA,
                    "live-action dazzling sunlit slow-motion-feel medium close-up outside the glass riverside building plaza. Stepping into glorious bright noon sunshine with blue sky and gleaming river towers behind her, 31-year-old Shen Zhiyi (S1) in her ivory silk blazer slips stylish slim sunglasses briefly aside as breeze lifts her dark-brown waves, smiling freely and radiantly.",
                    VOICE_SHEN, "breezy, radiant, deeply relieved and joyfully confident",
                    "走吧，十二点整，该给过去画上一个体面的句号了。",
                    "Bright open sunlit riverside breeze, gentle distant city air.",
                    "Radiant uplifting cinema strings and sunlit piano crescendo low beneath the clear Mandarin dialogue.",
                ),
            },
            {
                "idx": 11, "speaker": "沈知意", "cast": ["沈知意"], "length": 141, "seed": 9311,
                "line": "最好的底牌，从来不是别人给的，而是自己握在手里的底气。",
                "prompt": _h3_prompt(
                    SCENE_WATERFRONT_PLAZA,
                    "live-action iconic radiant finale close-up in sparkling noon sunlight against a bright blue riverside skyline. Wearing her ivory silk blazer and pearl studs with breeze kissing her dark-brown waves, 31-year-old Shen Zhiyi (S1) raises a neat dark-crimson certificate booklet gracefully near her shoulder (NO legible text) and beams straight toward the bright horizon with luminous unstoppable confidence.",
                    VOICE_SHEN, "warm, resonant, inspiring and serenely empowered",
                    "最好的底牌，从来不是别人给的，而是自己握在手里的底气。",
                    "Fresh sunlit open-air riverside breeze.",
                    "Soaring bright uplifting modern cinema finale theme resolving warmly beneath the clear Mandarin dialogue.",
                ),
            },
        ],
    },
]


def stage_3min_to_pod(allow_missing_kf: bool = False) -> dict:
    kube, pod = base_mod._kube_pod()
    subprocess.run(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", POD_WORK, f"/data/filmkit/films/{SERIES_SLUG}/assets"],
        check=True,
    )
    assets_dir = LOCAL_SERIES_DIR / "assets"
    uploaded_chars = 0
    for ch in CHARACTERS_SPEC:
        src = assets_dir / ch["asset"]
        if src.is_file() and src.stat().st_size > 20_000:
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}/assets/{ch['asset']}"], check=True)
            uploaded_chars += 1

    uploaded_kfs = 0
    for ep in EPISODES:
        slug = ep["slug"]
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", f"/data/filmkit/films/{SERIES_SLUG}_{slug}/keyframes", f"/data/filmkit/films/{SERIES_SLUG}_{slug}/clips_h3"],
            check=True,
        )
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
    Path("/tmp/day30_deed_seed.json").write_text(json.dumps(seed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/day30_deed_seed.json", f"memento/{pod}:{POD_WORK}/seed.json"], check=True)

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
        style='Top-tier contemporary Shanghai luxury urban television drama, radiant sunlit high-floor penthouse daylight, attractive refined East Asian actors, 85mm cinema lens',
        aspect='vertical',
        default_engine='h3',
        preset='urban_romance',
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
            s.add_shot_candidate(sh['id'], path=f"films/{{data['series_slug']}}_{{slug}}/keyframes/shot_{{idx:02d}}.jpg", kind='image', source='gemini_day30_kf')

s.close()
print('DAY30_META:' + json.dumps({{'project_id': pid, 'episode_ids': ep_ids}}, ensure_ascii=False))
"""
    out = subprocess.check_output(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], text=True)
    meta = None
    for line in out.splitlines():
        if line.startswith("DAY30_META:"):
            meta = json.loads(line.split("DAY30_META:", 1)[1])
            break
    if not meta:
        raise RuntimeError(f"初始化《{SERIES_NAME}》演播台项目失败: {out}")
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    total_sec = sum(s["length"] for ep in EPISODES for s in ep["shots"]) / 24.0
    total_shots = sum(len(ep["shots"]) for ep in EPISODES)
    print(f"[stage-day30] 已同步线上演播台 3 幕 {total_shots} 镜（预计总长 {total_sec:.1f}s ≈ {int(total_sec//60)}分{int(total_sec%60):02d}秒，角色图 {uploaded_chars}/4，关键帧 {uploaded_kfs}/{total_shots}）: {meta}", flush=True)
    return meta


def boot_colab_and_launch_daemon(with_upscale: bool = False, sr_only: bool = False):
    sess = colab_session.open_gpu_session(log=lambda m: print(m, flush=True))
    try:
        run_cell = sess.run_cell
        env_banner = (
            "# ==================================================================\n"
            f"# 【FILMKIT 当前绑定标签页 · {SERIES_NAME}】请切换为 G4 (96GB) 或 A100 (80GB)！\n"
            "# ==================================================================\n"
        )
        min_vram_gb = float(os.environ.get("FILMKIT_MIN_VRAM_GB", "38.0"))
        env_code = env_banner + base_mod._build_env_check_code()

        def wait_for_target_gpu() -> dict:
            return sess.wait_for_gpu(env_code, min_vram_gb=min_vram_gb)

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
        ready["cli_session"] = sess.cli_session_name
        ready["cli_endpoint"] = sess.cli_endpoint
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']} vram={ready['vram_total_gb']}GB dual={ready['dual_workers']}", flush=True)
    finally:
        sess.close()

    launch_pod_daemon_from_session(ready)


def launch_pod_daemon_from_session(ready: dict):
    SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
    kube, pod = base_mod._kube_pod()
    manifest = {
        "series_slug": SERIES_SLUG,
        "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in EPISODES],
    }
    Path("/tmp/day30_deed_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/day30_deed_manifest.json", f"memento/{pod}:{POD_WORK}/manifest.json"], check=True)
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
CONTROL_URL = SESSION.get("control_url", "")
CONTROL_TOKEN = SESSION.get("control_token", "")
WITH_UPSCALE = bool(SESSION.get("with_upscale", False))
SR_ONLY = bool(SESSION.get("sr_only", False))
ANCHOR_DIR = WORK / "voice_anchors"
ANCHOR_DIR.mkdir(parents=True, exist_ok=True)
LOG_LOCK = threading.Lock()

def log(msg):
    with LOG_LOCK:
        print(f"[{{time.strftime('%H:%M:%S')}}] {{msg}}", flush=True)

def shutdown_colab():
    from filmkit.serve.colab_release import release_colab
    return release_colab(CONTROL_URL, CONTROL_TOKEN, cli_session=SESSION.get("cli_session", ""), cli_endpoint=SESSION.get("cli_endpoint", ""), log=log)

def upload_unique(host, local_path, target_name):
    stage = Path("/tmp/day30_unique_uploads")
    stage.mkdir(parents=True, exist_ok=True)
    dst = stage / target_name
    src = Path(local_path)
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
    raise RuntimeError(f"upload failed: {{target_name}}")

def main():
    t_all = time.time()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    (WORK / "ERROR.marker").unlink(missing_ok=True)
    try:
        workers = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    if not SR_ONLY:
                        m_fl, _ = graphs.resolve_all(c, {{"engine": "h3", "upscale_model": "7b_fp16"}}, with_upscale=WITH_UPSCALE)
                        ref2va_unet = graphs.resolve_ref2va_model(c)
                        m_ref = None
                        if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                            m_ref, _ = graphs.resolve_all(c, {{"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "upscale_model": "7b_fp16"}}, with_upscale=False)
                    else:
                        m_fl, _ = graphs.resolve_all(c, {{"engine": "external", "upscale_model": "7b_fp16"}}, with_upscale=True)
                        m_ref = None
                    workers.append({{"wi": wi, "tag": f"W{{wi+1}}", "host": host, "client": c, "models_fl": m_fl, "models_ref": m_ref, "uploaded_anchors": {{}}}})
                    log(f"[W{{wi+1}}] READY {{host}} | ref2va={{bool(m_ref)}}")
                    break
                except Exception as e:
                    log(f"[W{{wi+1}}] WAIT_TUNNEL ({{attempt+1}}/40): {{e}}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {{wi+1}} tunnel timeout")
        log(f"Workers ready: {{len(workers)}} (ref2va={{bool(workers[0]['models_ref'])}}), with_upscale={{WITH_UPSCALE}}, sr_only={{SR_ONLY}}")

        all_shots = []
        ep_items = {{}}
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/{{SERIES_PREFIX}}_{{slug}}")
            clips_dir = ep_dir / "clips_h3"
            clips_dir.mkdir(parents=True, exist_ok=True)
            items = []
            for s in ep["shots"]:
                idx = s["idx"]
                it = {{
                    "slug": slug, "idx": idx, "speaker": s["speaker"], "length": s["length"], "seed": s["seed"], "prompt": s["prompt"],
                    "kf": ep_dir / "keyframes" / f"shot_{{idx:02d}}.jpg",
                    "raw": clips_dir / f"shot_{{idx:02d}}_h3_raw.mp4",
                    "sr": clips_dir / f"shot_{{idx:02d}}_1080p_seedvr2.mp4",
                }}
                items.append(it)
                all_shots.append(it)
            ep_items[slug] = items

        total = len(all_shots)
        anchor_lock = threading.Lock()
        speaker_anchors = {{}}
        for sp_wav in ANCHOR_DIR.glob("*.wav"):
            if sp_wav.stat().st_size > 16_000:
                speaker_anchors[sp_wav.stem] = sp_wav

        def _get_worker_audio_name(w, speaker):
            with anchor_lock:
                wav = speaker_anchors.get(speaker)
                if not wav or not wav.is_file():
                    return None
                cached = w["uploaded_anchors"].get(speaker)
                if cached:
                    return cached
            up_name = upload_unique(w["host"], wav, f"d30_voice_{{w['tag']}}_{{abs(hash(speaker))%100000}}.wav")
            with anchor_lock:
                w["uploaded_anchors"][speaker] = up_name
            return up_name

        def _maybe_save_anchor(speaker, raw_mp4):
            with anchor_lock:
                if speaker in speaker_anchors:
                    return
            dst_wav = ANCHOR_DIR / f"{{speaker}}.wav"
            try:
                ok = vid.extract_voice_anchor(ff, raw_mp4, dst_wav, duration=4.5, ffprobe=fp)
            except Exception:
                ok = None
            if ok and dst_wav.is_file() and dst_wav.stat().st_size > 16_000:
                with anchor_lock:
                    speaker_anchors[speaker] = dst_wav
                log(f"[VOICE ANCHOR] locked '{{speaker}}' -> {{dst_wav.stat().st_size//1024}}KB WAV")

        done_set = set()
        ep_h3_counts = {{ep["slug"]: 0 for ep in MANIFEST["episodes"]}}
        for it in all_shots:
            if it["raw"].is_file() and it["raw"].stat().st_size > 200_000 and vid.mp4_valid(it["raw"], ff, fp):
                done_set.add((it["slug"], it["idx"]))
                ep_h3_counts[it["slug"]] += 1
                _maybe_save_anchor(it["speaker"], it["raw"])
        done_h3 = [len(done_set)]
        log(f"Stage 1 resume status: {{done_h3[0]}}/{{total}} H3 clips done, anchors={{list(speaker_anchors.keys())}}")

        def _run_one_h3(w, it):
            key = (it["slug"], it["idx"])
            if key in done_set:
                return
            kf_name = upload_unique(w["host"], it["kf"], f"d30_{{w['tag']}}_{{it['slug']}}_kf_{{it['idx']:02d}}.jpg")
            au_name = _get_worker_audio_name(w, it["speaker"])
            prompt_txt = it["prompt"]
            cfg_h3 = {{"width": 576, "height": 1024, "fps": 24, "steps": 20, "sampler": "res_multistep", "scheduler": "simple", "h3_safe_sage_attention": False}}
            if au_name and w["models_ref"]:
                if "<Audio 1>" not in prompt_txt:
                    prompt_txt = prompt_txt.replace("<Picture 1> (from [Shot 1]) is fully referenced.", "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).")
                g = graphs.h3_reference_graph(cfg_h3, w["models_ref"], prompt_txt, it["seed"], it["length"], [], f"d30_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}_ref", ref_audio_names=[au_name], first_frame=kf_name)
                mode_tag = "ref2va+20s"
            else:
                g = graphs.h3_graph(cfg_h3, w["models_fl"], prompt_txt, it["seed"], it["length"], f"d30_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}_fl", first_frame=kf_name)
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

        if not SR_ONLY:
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
                                try: w["client"].free()
                                except Exception: pass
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

            log(f"=== DAY30 STAGE 1 COMPLETE ({{total}}/{{total}}) in {{(time.time()-t_all)/60:.1f}} min ===")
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
        errors, err_lock = [], threading.Lock()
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
                        up_nm = upload_unique(w["host"], it["raw"], f"d30_sr_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}.mp4")
                        g = graphs.seedvr2_graph(cfg_sr if retry == 0 else cfg_sr_safe, w["models_fl"], up_nm, f"d30_sr_{{w['tag']}}_{{it['slug']}}_s{{it['idx']:02d}}")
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
        log(f"ALL_3_ACTS_33_SHOTS_1080P_DONE in {{(time.time()-t_all)/60:.1f}} min")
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
    Path("/tmp/day30_pod_daemon.py").write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/day30_pod_daemon.py", f"memento/{pod}:{POD_WORK}/pod_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{POD_WORK}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING DAY30 DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{POD_WORK}/pod_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_DAY30_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{POD_WORK}/daemon.log', errors='replace').read().splitlines()[-10:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def master_3min(use_1080p: bool = False, target_eps: list[int] | None = None, build_full: bool = True):
    """压制 3 幕分集版 + 完整 3 分 20 秒纯净电影版（无片头大字、无说话人冒号、无黑底尾卡），同步回写线上演播台。"""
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
        print(f"MASTER_DAY30_DONE [{slug} {tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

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
print('STUDIO_SYNCED_DAY30_{slug.upper()}: {len(ep["shots"])}')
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
        print(f"FULL_DAY30_DONE [{tag}]: {final_full} ({total:.2f}s, {final_full.stat().st_size/1024/1024:.2f} MB)", flush=True)

        studio_full_dir = f"/data/filmkit/films/{SERIES_SLUG}_full_movie"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_full_dir], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_full), f"memento/{pod}:{studio_full_dir}/{SERIES_SLUG}_full_movie_final.mp4"], check=True)
        full_story = (
            "离婚冷静期最后一天，陆景川带着新欢登门拍钥匙逼沈知意两小时内搬出江景房。"
            "沈知意冷静亮出自己单独所有的房产证、公证抵债协议，随后资管首席律师登门宣布新办公室停租与三千万融资否决，"
            "新欢当场变脸离开，沈知意拒绝复婚并在正午阳光下体面领证开启新人生。"
        )
        sync_full_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
eps = s.list_episodes('{proj_id}')
ep = next((e for e in eps if e['slug'] == 'full_movie'), None)
if not ep:
    ep = s.create_episode('{proj_id}', title='{SERIES_NAME}', slug='full_movie', aspect='vertical', engine='external', subtitle_preset='cinema_sub', story_text={full_story!r}, export_profile='clean_film')
else:
    s.update_episode(ep['id'], title='{SERIES_NAME}', story_text={full_story!r}, export_profile='clean_film')
if not s.list_shots(ep['id']):
    s.replace_episode_shots(ep['id'], [{{'shot_type': 'clip', 'duration': {total:.1f}, 'motion': 'none', 'cast': ['沈知意','陆景川','林薇薇','周衡'], 'dialogue': '最好的底牌，从来不是别人给的，而是自己握在手里的底气。', 'subtitle': '', 'prompt': 'Full 3.3-minute clean film'}}])
sh = s.list_shots(ep['id'])[0]
s.add_shot_candidate(sh['id'], path='films/{SERIES_SLUG}_full_movie/{SERIES_SLUG}_full_movie_final.mp4', kind='clip', source='full_movie_3min_{tag}')
s.close()
print('STUDIO_SYNCED_DAY30_FULL_MOVIE:', ep['id'])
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
    elif mode == "resume_session":
        ready = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
        if not ready.get("cli_endpoint"):
            from filmkit.serve.colab_cli import ColabCli
            ov = ColabCli().account_overview()
            eps = [s.get("endpoint") for s in (ov.get("sessions") or []) if s.get("endpoint")]
            if len(eps) == 1:
                ready["cli_endpoint"] = eps[0]
        launch_pod_daemon_from_session(ready)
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
