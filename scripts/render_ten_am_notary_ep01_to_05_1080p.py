#!/usr/bin/env python3
"""《上午十点的公证处：一封奇特遗嘱，五分钟撕开全员伪装》
全白日高照度阳光公证室 · 单场景 100% 连贯 · 五集 40 镜（同步直出 5 集分集版 + 微信视频号 5 分钟完整微电影版）

集齐全部最新工程能力：
1) 严格落实 `R-BRIGHT-HIGHKEY-VISUALS`：全片 40 镜锁死在上午十点蔚蓝晴空落地窗阳光公证室，人物面部通透白亮。
2) 单次 Colab G4 开机同时拉起 W1(8188) + W2(8189) + Control(8799)：
   - 阶段一：W1 以 Queue-Depth-2 连续跑完 40 镜 MiniMax-H3 原生音画，同时后台以全局唯一文件名并发预上传给阶段二。
   - 显存清理：`W1.free()` 释放 H3 权重。
   - 阶段二（开启超分时）：W1 + W2 双路并发跑完 40 镜真 SeedVR2 7B FP16 1080P（`tile=1088, temp=48`，自动 OOM 退回单路）。
   - 停表保护：集群独立守护进程 `finally:` 自动调用 `runtime.unassign()` 停表，抗本机重启不断流。
3) 本机 `master` 模式一步输出：
   - 抖音/快手 5 集分集母版（同步线上演播台项目 `94b945a9d0`）
   - 微信视频号 5 分钟无分集完整微电影母版（`ten_am_notary_full_movie_1080p.mp4`，`highlight_keywords=()`）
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

SESSION_FILE = Path("/tmp/colab_ten_am_notary_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / "ten_am_notary"
PROJ_ID = "94b945a9d0"

VOICE_SHEN = (
    "natural realistic poised 36-year-old mainland Chinese female senior notary voice, "
    "crisp articulate calm neutral modern Mandarin with quiet authoritative gravitas, zero theatrical cadence"
)
VOICE_MINGXUAN = (
    "natural realistic polished 42-year-old mainland Chinese urban executive male voice, "
    "smooth polite articulate modern Mandarin turning defensive sharp and rattled under pressure, zero theatrical cadence"
)
VOICE_MINGZHU = (
    "natural realistic contemporary 38-year-old mainland Chinese urban female gallery-owner voice, "
    "crisp rapid sharp proud modern Mandarin turning flustered tearful and remorseful, zero theatrical cadence"
)
VOICE_ANNING = (
    "natural realistic warm sincere 29-year-old mainland Chinese young woman voice, "
    "soft clear grounded gentle modern Mandarin turning quietly steel-firm and deeply moving, zero theatrical cadence"
)
VOICE_ZHOU = (
    "natural realistic resonant dignified 63-year-old mainland Chinese retired senior detective male voice, "
    "warm steady authoritative clear Mandarin full of wisdom and unshakable justice, zero theatrical cadence"
)

SUNLIT_BASE = (
    "High-budget contemporary mainland Chinese S+ streaming television drama, bright high-key luminous 10:00 AM "
    "sunlit modern Chinese notary conference room flooded with crisp morning sunshine through towering floor-to-ceiling "
    "glass windows overlooking a vivid blue sky and bright city skyline, clean white-veined marble long conference table "
    "with fresh white lilies in a clear vase, vintage closed dark-green metal tin box, and bright off-white & light-oak walls"
)

EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "episode_id": "c164d08f74",
        "title": "第1集：奇特遗嘱当众宣读，打开铁盒的钥匙竟在保姆手里",
        "title_banner": "上午十点的公证处|第 1 集",
        "end_card": "第 1 集 完|百万封口费曝光，兄妹当场反目！|关注追更 · 第 2 集",
        "shots": [
            {
                "idx": 1, "speaker": "顾明珠", "length": 192, "seed": 8101,
                "line": "沈公证员，我爸留下的两千万老洋房归我们兄妹分，角落里这位照顾老人的小保姆，没资格坐在这儿听遗嘱吧？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium shot. "
                    "The camera pushes in crisply with sharp sunlit daytime tension. "
                    "Seated on the right side of the bright sunlit white marble conference table in her tailored warm-oatmeal sleeveless blazer vest over a creamy-apricot silk blouse with sleek chestnut bob hair and slim gold necklace, 38-year-old Gu Mingzhu (S1) lifts her chin proudly and gestures dismissively toward off-camera left with impatient haughty entitlement. "
                    f"Speaking in a {VOICE_MINGZHU}, crisp, impatient, and condescending, (S1) says: <d>[Chinese] 沈公证员，我爸留下的两千万老洋房归我们兄妹分，角落里这位照顾老人的小保姆，没资格坐在这儿听遗嘱吧？</d>\n"
                    "overall_soundscape: Crisp airy bright modern glass conference room acoustics, faint rustle of silk sleeve and soft tap of manicured fingers on smooth marble.\n"
                    "non_diegetic_music: Sleek crisp bright modern urban mystery piano pulse, very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "顾明轩", "length": 175, "seed": 8102,
                "line": "明珠别这么说话。许姑娘照顾爸十年也辛苦了，回头我私人给她包两万块红包，您先出去喝杯茶歇会儿吧。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium two-shot. "
                    "The camera holds smoothly with crisp daytime luxury clarity. "
                    "Seated in sharp right-center focus in his light dove-grey cashmere suit, crisp white shirt, pale sky-blue striped tie, and thin gold-rimmed round eyeglasses, 42-year-old Gu Mingxuan (S1) wears a smooth polished patronizing smile, waving a polite dismissive hand off-camera left toward Xu Anning as if kindly escorting out a servant. "
                    f"Speaking in a {VOICE_MINGXUAN}, smoothly polite, subtly condescending, and patronizingly suave, (S1) says: <d>[Chinese] 明珠别这么说话。许姑娘照顾爸十年也辛苦了，回头我私人给她包两万块红包，您先出去喝杯茶歇会儿吧。</d> "
                    "Seated beside him on the far right in her warm-oatmeal vest and creamy-apricot silk blouse, Gu Mingzhu (S2) glances coolly sideways with her lips strictly closed.\n"
                    "overall_soundscape: Bright airy glass conference room acoustics with subtle crisp rustle of tailored cashmere suit.\n"
                    "non_diegetic_music: Restrained sleek modern mystery minimalist strings and light piano note beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "许安宁", "length": 175, "seed": 8103,
                "line": "顾先生，顾小姐，我不要红包，也不图老先生的房子。我是受老先生生前嘱托，必须坐到宣读结束的。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key over-the-shoulder (OTS) medium close-up. "
                    "The camera glides gently inward capturing her calm clear eyes in luminous morning light. "
                    "Framed past the softly blurred light-grey suit shoulder of Gu Mingxuan (S2, strictly silent, facing away) at the far-right foreground edge, razor-sharp focus rests on gentle sincere 29-year-old Xu Anning (S1) seated on the sunlit left side of the table in her cream-white knit cardigan over pale sky-blue cotton collared shirt with neat low ponytail. Resting her hands calmly on her modest canvas tote in her lap, she meets his gaze quietly and politely without flinching. "
                    f"Speaking in a {VOICE_ANNING}, gentle, polite, sincere, yet quietly firm and dignified, (S1) says: <d>[Chinese] 顾先生，顾小姐，我不要红包，也不图老先生的房子。我是受老先生生前嘱托，必须坐到宣读结束的。</d>\n"
                    "overall_soundscape: Quiet bright sunlit modern conference room acoustics, clear natural indoor vocal resonance.\n"
                    "non_diegetic_music: Warm understated modern mystery piano chords low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "沈清岚", "length": 192, "seed": 8104,
                "line": "请各位安静。顾怀远教授明确要求许安宁女士全程在场。现在上午十点整，我正式拆封顾教授的亲笔公证遗嘱。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key authoritative medium close-up at the head of the sunlit white marble conference table. "
                    "The camera pushes in steadily with crisp ceremonial precision. "
                    "Seated upright at the head of the table beside the fresh white lilies and closed dark-green vintage metal tin box in her crisp pure-white structured blazer over pale ice-blue silk blouse with neat low ponytail and pearl stud earrings, 36-year-old senior notary Shen Qinglan (S1) smoothly breaks the red wax seal on the thick tan kraft-paper will envelope and unfolds the crisp cream letter cleanly in bright morning sunlight. "
                    f"Speaking in a {VOICE_SHEN}, calm, crisp, resonant, and professionally authoritative, (S1) says: <d>[Chinese] 请各位安静。顾怀远教授明确要求许安宁女士全程在场。现在上午十点整，我正式拆封顾教授的亲笔公证遗嘱。</d>\n"
                    "overall_soundscape: Bright quiet modern glass conference room acoustics, crisp break of red wax seal and clean paper unfold.\n"
                    "non_diegetic_music: Subtle ticking modern courtroom-mystery pizzicato strings and clean piano pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "沈清岚", "length": 192, "seed": 8105,
                "line": "遗嘱写道：老洋房只归一人——谁当场说清十年前城西工地坍塌案中，是谁偷换了我的承重图纸，房子就归谁！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key tight dramatic close-up. "
                    "The camera pushes in slowly as every word drops like a thunderbolt in broad daylight. "
                    "Holding the unfolded cream will letter cleanly in both hands in front of her pure-white structured blazer and ice-blue blouse, 36-year-old notary Shen Qinglan (S1) reads clearly, then lifts her razor-sharp calm eyes over the top edge of the paper to scan the room in crystalline 10:00 AM sunlight. "
                    f"Speaking in a {VOICE_SHEN}, crystal-clear, solemn, measured, and piercing, (S1) says: <d>[Chinese] 遗嘱写道：老洋房只归一人——谁当场说清十年前城西工地坍塌案中，是谁偷换了我的承重图纸，房子就归谁！</d>\n"
                    "overall_soundscape: Pin-drop bright silent conference room acoustics, faint crisp rustle of heavy cream parchment.\n"
                    "non_diegetic_music: Crisp suspenseful modern thriller high piano harmonic and taut cello swell low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "顾明轩", "length": 175, "seed": 8106,
                "line": "什么？！十年前那场事故早就定性是施工意外了，爸临终前是不是糊涂了，怎么拿这种胡话当遗嘱条件？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium shot on the sunlit right side of the conference table. "
                    "The camera tightens sharply as his polished facade cracks for the first time. "
                    "Leaning forward abruptly with both palms pressed onto the bright white marble tabletop in his light dove-grey cashmere suit, pale sky-blue striped tie, and gold round eyeglasses, 42-year-old Gu Mingxuan (S1) loses his smooth smile instantly, his face stiffening with startled guarded alarm as he protests off-camera left-front. "
                    f"Speaking in a {VOICE_MINGXUAN}, abruptly startled, defensive, slightly sharp, and visibly unsettled, (S1) says: <d>[Chinese] 什么？！十年前那场事故早就定性是施工意外了，爸临终前是不是糊涂了，怎么拿这种胡话当遗嘱条件？！</d>\n"
                    "overall_soundscape: Crisp modern glass room acoustics, sudden firm placement of palms on smooth white marble table.\n"
                    "non_diegetic_music: Tense modern daytime-mystery rhythmic bass pulse and crisp strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周致远", "length": 175, "seed": 8107,
                "line": "老顾临走前脑子比谁都清醒！这封遗嘱是我亲自做见证人、三甲医院开具神志证明后录屏公证的，法律效力铁板钉钉。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key authoritative medium shot on the sunlit left side of the conference table. "
                    "The camera glides steadily inward highlighting his rock-solid upright integrity. "
                    "Seated tall beside Xu Anning's side of the sunlit marble table in his crisp light-khaki stand-collar jacket over spotless white collared shirt, vigorous silver-crew-cut 63-year-old retired detective Zhou Zhiyuan (S1) taps the tabletop once firmly with his knuckles and fixes a piercing steady gaze across toward Gu Mingxuan off-camera right. "
                    f"Speaking in a {VOICE_ZHOU}, steady, resonant, stern, and unshakably authoritative, (S1) says: <d>[Chinese] 老顾临走前脑子比谁都清醒！这封遗嘱是我亲自做见证人、三甲医院开具神志证明后录屏公证的，法律效力铁板钉钉。</d>\n"
                    "overall_soundscape: Bright airy glass conference room acoustics, crisp firm single knuckle tap on white marble.\n"
                    "non_diegetic_music: Deep confident modern detective-mystery cello line and crisp piano accent beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "沈清岚", "length": 192, "seed": 8108,
                "line": "还有最后一句：若半小时内没人说真话，房产全额捐给公益。而桌上这只装有真相的铁盒——唯一的钥匙，顾教授留给了许安宁。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key iconic finale medium close-up at the head of the sunlit marble table. "
                    "The camera pushes in smoothly capturing the stunning first twist in dazzling morning sunlight. "
                    "Resting one poised hand gently atop the weathered dark-green metal tin box on the gleaming white marble table beside the sunlit white lilies, 36-year-old notary Shen Qinglan (S1) in her crisp pure-white blazer looks steadily toward the shocked siblings off-camera right, delivering the bombshell clause with cool crystal precision. "
                    f"Speaking in a {VOICE_SHEN}, crisp, calm, dramatic, and decisively shocking, (S1) says: <d>[Chinese] 还有最后一句：若半小时内没人说真话，房产全额捐给公益。而桌上这只装有真相的铁盒——唯一的钥匙，顾教授留给了许安宁。</d>\n"
                    "overall_soundscape: Luminous quiet glass conference room acoustics, gentle metallic click of a hand resting cleanly onto the vintage green tin lid.\n"
                    "non_diegetic_music: Dramatic bright modern mystery piano and rising strings twist sting cleanly beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "episode_id": "83502755f1",
        "title": "第2集：兄妹互撕！百万封口费撕开精致伪装",
        "title_banner": "上午十点的公证处|第 2 集",
        "end_card": "第 2 集 完|伪造声明被识破，护工身世惊天反转！|关注追更 · 第 3 集",
        "shots": [
            {
                "idx": 1, "speaker": "顾明珠", "length": 192, "seed": 8201,
                "line": "钥匙给一个保姆？！哥，你别装糊涂了！十年前城西那个项目是你全权跑的建材采购，是不是你偷偷换了图纸？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key dynamic medium two-shot on the sunlit right side of the conference table. "
                    "The camera shifts crisply with sudden sharp sibling confrontation. "
                    "Turning abruptly toward her older brother beside her in her warm-oatmeal sleeveless vest and creamy-apricot silk blouse, panicked sharp-tongued 38-year-old Gu Mingzhu (S1) leans in tensely pointing an accusing finger at Gu Mingxuan in bright morning light. "
                    f"Speaking in a {VOICE_MINGZHU}, shocked, sharp, frantic, and accusing, (S1) says: <d>[Chinese] 钥匙给一个保姆？！哥，你别装糊涂了！十年前城西那个项目是你全权跑的建材采购，是不是你偷偷换了图纸？！</d> "
                    "Seated right beside her on the right-center in his light dove-grey cashmere suit and gold round glasses, Gu Mingxuan (S2) narrows his eyes coldly in tense silence, keeping his lips strictly closed.\n"
                    "overall_soundscape: Bright airy sunlit glass room acoustics, crisp rustle of fabric as she pivots sharply in her cream leather chair.\n"
                    "non_diegetic_music: Taut modern mystery rhythmic cello and subtle bright strings pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "顾明轩", "length": 192, "seed": 8202,
                "line": "明珠，饭可以乱吃，话可别乱讲！你急着泼我脏水，怎么不跟大家说说，当年出事第三天你海外画廊那笔一百万是哪儿来的？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium close-up on the sunlit right side of the marble conference table. "
                    "The camera pushes in coldly as he flips the tables on his own sister. "
                    "Adjusting his thin gold-rimmed round eyeglasses with icy calculation in his light dove-grey cashmere suit and pale sky-blue striped tie, 42-year-old Gu Mingxuan (S1) taps open his sleek silver smartphone screen showing a bank transfer slip and slides it across the bright marble table toward Gu Mingzhu with a chilling smooth smile. "
                    f"Speaking in a {VOICE_MINGXUAN}, cool, cutting, ruthlessly smooth, and menacingly calm, (S1) says: <d>[Chinese] 明珠，饭可以乱吃，话可别乱讲！你急着泼我脏水，怎么不跟大家说说，当年出事第三天你海外画廊那笔一百万是哪儿来的？</d>\n"
                    "overall_soundscape: Crisp modern sunlit glass conference room acoustics, sleek glass smartphone sliding smoothly across polished white marble.\n"
                    "non_diegetic_music: Sharp icy modern mystery piano note and suspense bass pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "顾明珠", "length": 192, "seed": 8203,
                "line": "顾明轩你疯了！那一百万明明是你半夜转给我救画廊急的，你当时只说是项目分红，你什么时候告诉过我你改了图纸？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key over-the-shoulder (OTS) medium shot. "
                    "The camera holds with sharp handheld tension in bright morning daylight. "
                    "Framed past the softly blurred light-grey cashmere shoulder of Gu Mingxuan (S2, strictly silent, facing away) at the left-foreground edge, razor-sharp focus locks onto stunned pale 38-year-old Gu Mingzhu (S1) in her warm-oatmeal vest and creamy-apricot silk blouse. Glancing down in horror at the phone on the marble table then snapping her wide furious eyes up at her brother, her refined composure shatters completely. "
                    f"Speaking in a {VOICE_MINGZHU}, stunned, furious, trembling with panic, and sharply defensive, (S1) says: <d>[Chinese] 顾明轩你疯了！那一百万明明是你半夜转给我救画廊急的，你当时只说是项目分红，你什么时候告诉过我你改了图纸？！</d>\n"
                    "overall_soundscape: Bright airy glass conference room acoustics, sharp intake of breath and leather chair creak.\n"
                    "non_diegetic_music: Rising suspenseful modern courtroom-thriller strings tremolo low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "顾明珠", "length": 192, "seed": 8204,
                "line": "我想起来了！那天晚上你让我帮你在爸书房里拿走一卷蓝图，说要拿去加急复印……原来你就是拿去换成了偷工减料的假图！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key tight close-up bathed in brilliant morning window sunlight. "
                    "The camera pushes in rapidly as a terrifying ten-year-old memory suddenly clicks into place. "
                    "Her chestnut bob framing her pale horrified face, 38-year-old Gu Mingzhu (S1) in her creamy-apricot silk blouse and warm-oatmeal vest presses one trembling hand to her chest as realization dawns with chilling clarity, staring straight at her brother off-camera left in disbelief and dread. "
                    f"Speaking in a {VOICE_MINGZHU}, horrified, dawning realization, breathless, and trembling, (S1) says: <d>[Chinese] 我想起来了！那天晚上你让我帮你在爸书房里拿走一卷蓝图，说要拿去加急复印……原来你就是拿去换成了偷工减料的假图！</d>\n"
                    "overall_soundscape: Bright silent modern glass conference room acoustics, sharp trembling breath.\n"
                    "non_diegetic_music: Dramatic bright thriller high piano revelation notes and taut strings swell beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "顾明轩", "length": 192, "seed": 8205,
                "line": "闭嘴！你亲手从书房拿出的图纸、你账户收的一百万，真查起来谁说得清？明珠，别为了套房子把咱兄妹俩全毁了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key intense medium close-up. "
                    "The camera tightens sharply capturing his rattled desperation behind his gold glasses. "
                    "Leaning tensely across the sunlit marble table in his dove-grey cashmere suit and pale sky-blue striped tie, 42-year-old Gu Mingxuan (S1) drops all gentle sibling warmth, his jaw clenched and brow glistening lightly in the bright morning sun as he warns Gu Mingzhu fiercely off-camera right. "
                    f"Speaking in a {VOICE_MINGXUAN}, fierce, cornered, sharply warning, and urgently intimidating, (S1) says: <d>[Chinese] 闭嘴！你亲手从书房拿出的图纸、你账户收的一百万，真查起来谁说得清？明珠，别为了套房子把咱兄妹俩全毁了！</d>\n"
                    "overall_soundscape: Bright airy glass room acoustics, tense rustle of suit lapels as he leans abruptly forward.\n"
                    "non_diegetic_music: Driving suspenseful modern crime-drama bass pulse and crisp pizzicato strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "周致远", "length": 175, "seed": 8206,
                "line": "精彩啊。上午十点阳光这么好，一封遗嘱还没宣读完，两兄妹就把十年前藏在暗处的账，自己抖得干干净净了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium shot on the sunlit left side of the conference table. "
                    "The camera glides slightly inward with calm seasoned veteran authority. "
                    "Leaning back calmly in his cream leather chair in his crisp light-khaki stand-collar jacket and spotless white shirt, silver-crew-cut 63-year-old retired detective Zhou Zhiyuan (S1) folds his hands lightly on the sunlit white marble table and watches the siblings off-camera right with a knowing, sharp, quietly amused veteran eye. "
                    f"Speaking in a {VOICE_ZHOU}, calm, dryly ironic, sharp-eyed, and unhurriedly commanding, (S1) says: <d>[Chinese] 精彩啊。上午十点阳光这么好，一封遗嘱还没宣读完，两兄妹就把十年前藏在暗处的账，自己抖得干干净净了。</d>\n"
                    "overall_soundscape: Bright peaceful sunlit conference room acoustics contrasting the sharp tension.\n"
                    "non_diegetic_music: Cool clever detective-mystery bassline and crisp piano note low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "许安宁", "length": 175, "seed": 8207,
                "line": "顾先生，当年城西工地脚手架坍塌，有一位年轻安全员为了把顾教授推出危险区，当场没了命……您真的一点愧疚都没有吗？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key emotional medium close-up on the sunlit left side of the conference table. "
                    "The camera pushes in tenderly toward her clear, glistening, unwavering eyes in warm morning sunbeams. "
                    "Sitting upright in her cream-white knit cardigan over pale sky-blue collared shirt with neat low ponytail, 29-year-old Xu Anning (S1) grips the strap of her modest canvas bag tightly, her soft face shining with quiet grief and piercing moral clarity as she asks across the sunlit white marble table toward Gu Mingxuan off-camera right. "
                    f"Speaking in a {VOICE_ANNING}, quiet, trembling with restrained grief, clear, and deeply piercing, (S1) says: <d>[Chinese] 顾先生，当年城西工地脚手架坍塌，有一位年轻安全员为了把顾教授推出危险区，当场没了命……您真的一点愧疚都没有吗？</d>\n"
                    "overall_soundscape: Quiet sunlit modern glass conference room acoustics, crisp emotional stillness.\n"
                    "non_diegetic_music: Poignant bright solo piano and gentle aching cello chord cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "顾明轩", "length": 192, "seed": 8208,
                "line": "一个外人保姆少在这儿装圣母！谁说是我改的图纸？我手里可有爸当年亲笔签字的免责声明——沈公证员，房子按法理必须归我！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key dramatic finale medium shot on the sunlit right side of the conference table. "
                    "The camera pushes in sharply as he pulls out his brazen trump card. "
                    "Standing up abruptly beside his cream leather chair in his dove-grey cashmere suit, pale sky-blue striped tie, and gold round glasses, 42-year-old Gu Mingxuan (S1) pulls a crisp folded white printed disclaimer document from his inner suit pocket and slaps it triumphantly onto the gleaming white marble table in front of the white lilies, glaring challengingly toward Shen Qinglan off-camera left-front. "
                    f"Speaking in a {VOICE_MINGXUAN}, loud, brazen, smugly defiant, and aggressively pressing, (S1) says: <d>[Chinese] 一个外人保姆少在这儿装圣母！谁说是我改的图纸？我手里可有爸当年亲笔签字的免责声明——沈公证员，房子按法理必须归我！</d>\n"
                    "overall_soundscape: Crisp bright conference room acoustics, loud sharp slap of folded paper onto gleaming white marble tabletop.\n"
                    "non_diegetic_music: Dramatic bright modern mystery orchestral piano and sharp strings cliffhanger sting beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "episode_id": "e1cf10b42b",
        "title": "第3集：伪造免责声明被当场识破，护工竟是英雄亲妹！",
        "title_banner": "上午十点的公证处|第 3 集",
        "end_card": "第 3 集 完|深绿铁盒当场开启，惊人真相曝光！|关注追更 · 第 4 集",
        "shots": [
            {
                "idx": 1, "speaker": "沈清岚", "length": 175, "seed": 8301,
                "line": "顾明轩先生，这份免责声明落款写着十年前九月十二日，声明城西图纸误差是顾教授本人失误所致——您确定要作为法定证据提交？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key crisp medium close-up at the head of the sunlit marble table. "
                    "The camera pushes in smoothly with sharp forensic poise. "
                    "Wearing her crisp pure-white structured blazer and ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) lifts the white disclaimer sheet cleanly toward the bright 10:00 AM window sunlight, inspecting the paper calmly before fixing a cool professional gaze across at Gu Mingxuan off-camera right. "
                    f"Speaking in a {VOICE_SHEN}, cool, methodical, sharp, and formally warning, (S1) says: <d>[Chinese] 顾明轩先生，这份免责声明落款写着十年前九月十二日，声明城西图纸误差是顾教授本人失误所致——您确定要作为法定证据提交？</d>\n"
                    "overall_soundscape: Bright quiet sunlit conference room acoustics, crisp rustle of crisp paper lifted gently toward daylight.\n"
                    "non_diegetic_music: Clean tense modern mystery ticking cello and high piano notes low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "顾明轩", "length": 175, "seed": 8302,
                "line": "当然确定！白纸黑字还有爸的红指印，当年就是他自己老眼昏花算错了荷载，现在还想反咬自己亲儿子？公证处请立刻过户！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium shot on the sunlit right side of the conference table. "
                    "The camera holds crisply highlighting his shameless arrogance. "
                    "Standing smugly by the bright sunlit marble table in his dove-grey cashmere suit, white shirt, pale sky-blue striped tie, and gold round glasses, 42-year-old Gu Mingxuan (S1) spreads his hands confidently with a cold shameless smirk, pointing impatiently toward the paper off-camera left. "
                    f"Speaking in a {VOICE_MINGXUAN}, arrogant, shameless, impatient, and smugly triumphant, (S1) says: <d>[Chinese] 当然确定！白纸黑字还有爸的红指印，当年就是他自己老眼昏花算错了荷载，现在还想反咬自己亲儿子？公证处请立刻过户！</d>\n"
                    "overall_soundscape: Crisp airy bright conference room acoustics with confident vocal clarity.\n"
                    "non_diegetic_music: Taut modern courtroom thriller rhythmic bass and low strings pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "周致远", "length": 192, "seed": 8303,
                "line": "慢着！顾明轩，我在刑侦技术科干了三十年，你这张纸对着上午十点的太阳光一照——右下角防伪水印是三年前才出的新款！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key heroic medium shot stepping crisply into the brilliant morning sunbeam. "
                    "The camera pushes in powerfully as the retired detective demolishes the forgery in broad daylight. "
                    "Rising firmly beside the bright white marble table in his crisp light-khaki stand-collar jacket over spotless white collared shirt, silver-crew-cut 63-year-old Zhou Zhiyuan (S1) holds the white disclaimer paper up directly against the blazing bright blue-sky window sunlight so light shines right through it, pointing sharply at the bottom corner with piercing veteran authority. "
                    f"Speaking in a {VOICE_ZHOU}, booming, sharp, righteous, and devastatingly forensic, (S1) says: <d>[Chinese] 慢着！顾明轩，我在刑侦技术科干了三十年，你这张纸对着上午十点的太阳光一照——右下角防伪水印是三年前才出的新款！</d>\n"
                    "overall_soundscape: Crisp bright conference room acoustics, sharp snap of paper held taut against blazing window sunlight.\n"
                    "non_diegetic_music: Sweeping dramatic modern detective-reveal brass accent and bright strings hit cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "顾明轩", "length": 175, "seed": 8304,
                "line": "不、不可能！那是……那是我后来怕旧纸坏了重新打印让爸补按的！你一个退休老头在这儿胡说八道什么？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key over-the-shoulder (OTS) medium close-up. "
                    "The camera jolts subtly inward capturing his sudden pale panic. "
                    "Framed past the softly blurred light-khaki jacket shoulder of Zhou Zhiyuan (S2, strictly silent, facing away) on the far-left foreground edge, razor-sharp focus locks onto flustered pale 42-year-old Gu Mingxuan (S1) on the right in his dove-grey cashmere suit and gold round glasses. Sweat glistens lightly on his temples in the bright daylight as he stammers desperately, gripping the back of his cream chair. "
                    f"Speaking in a {VOICE_MINGXUAN}, stammering, flustered, suddenly panicked, and loudly blustering, (S1) says: <d>[Chinese] 不、不可能！那是……那是我后来怕旧纸坏了重新打印让爸补按的！你一个退休老头在这儿胡说八道什么？！</d>\n"
                    "overall_soundscape: Crisp airy sunlit glass room acoustics, hurried nervous scuff of shoes and chair leather.\n"
                    "non_diegetic_music: Tense racing modern mystery strings pulse kept cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "沈清岚", "length": 175, "seed": 8305,
                "line": "顾先生，三年前顾教授因手部微震颤已经改用公证电子签章，从未再按过手印。伪造公证证据，已经涉嫌刑事违法。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key tight authoritative medium close-up at the head of the sunlit marble table. "
                    "The camera pushes in smoothly with ice-cold legal finality. "
                    "Holding her sleek white tablet cleanly displaying an official record beside the blue notary folder in her pure-white structured blazer and pale ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) gazes coolly off-camera right at Gu Mingxuan with unwavering legal precision. "
                    f"Speaking in a {VOICE_SHEN}, icy-clear, composed, incisive, and legally devastating, (S1) says: <d>[Chinese] 顾先生，三年前顾教授因手部微震颤已经改用公证电子签章，从未再按过手印。伪造公证证据，已经涉嫌刑事违法。</d>\n"
                    "overall_soundscape: Pin-drop bright sunlit glass conference room acoustics, crisp legal vocal clarity.\n"
                    "non_diegetic_music: Sharp cool courtroom-drama piano chord and low cello sting beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "周致远", "length": 192, "seed": 8306,
                "line": "更讽刺的是，你们从进门到现在一直瞧不起的许安宁——十年前在城西工地冲进废墟救出老顾、自己却牺牲的那位年轻安全员许平，正是她的亲哥哥！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key deeply powerful medium two-shot on the sunlit left side of the conference table. "
                    "The camera glides steadily inward bathing both figures in radiant morning window light. "
                    "Standing upright beside Xu Anning in sharp foreground focus in his crisp light-khaki stand-collar jacket and white shirt, 63-year-old Zhou Zhiyuan (S1) gestures respectfully toward Xu Anning beside him while delivering the earth-shattering truth straight across at the stunned siblings off-camera right. "
                    f"Speaking in a {VOICE_ZHOU}, resonant, deeply solemn, ringing with righteous power, and deeply moving, (S1) says: <d>[Chinese] 更讽刺的是，你们从进门到现在一直瞧不起的许安宁——十年前在城西工地冲进废墟救出老顾、自己却牺牲的那位年轻安全员许平，正是她的亲哥哥！</d> "
                    "Seated right beside him on the far-left midground in her cream knit cardigan and pale sky-blue shirt, 29-year-old Xu Anning (S2) bows her eyes gently with glistening quiet tears, keeping her lips strictly closed.\n"
                    "overall_soundscape: Luminous quiet bright conference room acoustics filled with stunned hush.\n"
                    "non_diegetic_music: Noble poignant modern drama orchestral cello and warm bright piano reveal swell cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "顾明珠", "length": 175, "seed": 8307,
                "line": "她、她是当年救了我爸那位安全员的亲妹妹？！那她这十年不拿高薪留在家里照顾爸……天哪，我们刚才竟然还拿钱赶她走！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key emotional close-up on the sunlit right side of the conference table. "
                    "The camera pushes in tightly capturing her shock and sudden wave of genuine guilt. "
                    "Sitting stunned in her warm-oatmeal vest and creamy-apricot silk blouse in bright morning window light, 38-year-old Gu Mingzhu (S1) raises one trembling hand near her lips, her proud eyes widening in pure mortified shock and dawning shame as she stares across at Xu Anning off-camera left. "
                    f"Speaking in a {VOICE_MINGZHU}, shocked, trembling, breathless, and overwhelmed with sudden guilt, (S1) says: <d>[Chinese] 她、她是当年救了我爸那位安全员的亲妹妹？！那她这十年不拿高薪留在家里照顾爸……天哪，我们刚才竟然还拿钱赶她走！</d>\n"
                    "overall_soundscape: Bright silent sunlit glass conference room acoustics, faint gasp.\n"
                    "non_diegetic_music: Emotional modern family-mystery minor piano and soft strings underscore beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "顾明轩", "length": 192, "seed": 8308,
                "line": "好啊！怪不得你心甘情愿伺候老头十年！你潜伏在顾家根本不是好心，就是为了报复我们、顺手骗走两千万老洋房！有本事你现在就开盒！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key tense finale medium shot on the sunlit right side of the conference table. "
                    "The camera pushes in sharply as he lashes out like a cornered beast in broad daylight. "
                    "Leaning fiercely forward across the gleaming white marble table in his dove-grey cashmere suit and gold round glasses, disheveled angry 42-year-old Gu Mingxuan (S1) points an accusing trembling finger directly at the vintage dark-green metal tin box and off-camera left toward Xu Anning, trying desperately to smear her motives. "
                    f"Speaking in a {VOICE_MINGXUAN}, desperate, venomous, loud, and cornered, (S1) says: <d>[Chinese] 好啊！怪不得你心甘情愿伺候老头十年！你潜伏在顾家根本不是好心，就是为了报复我们、顺手骗走两千万老洋房！有本事你现在就开盒！</d>\n"
                    "overall_soundscape: Crisp airy glass conference room acoustics, loud tense voice echoing cleanly off sunlit glass walls.\n"
                    "non_diegetic_music: Dramatic bright modern mystery rising strings and sharp piano cliffhanger swell beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 4,
        "slug": "ep04",
        "episode_id": "4639b063bf",
        "title": "第4集：深绿铁盒打开，一分未动的存折与原始复写单惊呆全场",
        "title_banner": "上午十点的公证处|第 4 集",
        "end_card": "第 4 集 完|终极遗信揭晓，最暖心的试心局大结局！|关注追更 · 第 5 集大结局",
        "shots": [
            {
                "idx": 1, "speaker": "许安宁", "length": 175, "seed": 8401,
                "line": "顾先生，这只盒子里装的从来不是报复。老先生说，今天上午十点阳光最好，该让所有躲在阴影里的东西见见光了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key graceful medium close-up at the center of the sunlit marble table. "
                    "The camera glides smoothly inward as she steps forward into a shaft of radiant morning sunlight. "
                    "Standing calmly beside the bright white marble conference table in her cream-white knit cardigan over pale sky-blue collared shirt with neat low ponytail, 29-year-old Xu Anning (S1) gently produces a small brass key from her cardigan pocket, places it smoothly into the lock of the weathered dark-green metal tin box beside the white lilies, and meets Gu Mingxuan's glare calmly off-camera right. "
                    f"Speaking in a {VOICE_ANNING}, serene, clear, dignified, and deeply steady, (S1) says: <d>[Chinese] 顾先生，这只盒子里装的从来不是报复。老先生说，今天上午十点阳光最好，该让所有躲在阴影里的东西见见光了。</d>\n"
                    "overall_soundscape: Luminous quiet glass conference room acoustics, crisp metallic click of a small brass key turning inside a vintage tin box lock.\n"
                    "non_diegetic_music: Warm luminous modern drama solo piano and rising strings chord beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "许安宁", "length": 192, "seed": 8402,
                "line": "第一件，是我哥牺牲前托老先生转交的旧安全帽铭牌；第二件，是老先生十年来悄悄打给我补偿的五张存折——我一分没动，全退回了盒子里。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key emotional medium close-up bathed in brilliant morning sunlight. "
                    "The camera tilts gently down then smoothly back to her clear shining eyes. "
                    "With the weathered dark-green metal tin box now swung open on the bright white marble table in front of her, 29-year-old Xu Anning (S1) in her cream-white knit cardigan and pale sky-blue shirt carefully lifts out a worn metal safety-helmet badge and lays five neat untouched classic bank passbooks cleanly beside it on the sunlit marble tabletop, her voice tender yet unshakably proud. "
                    f"Speaking in a {VOICE_ANNING}, heartfelt, gently choked yet utterly pure and dignified, (S1) says: <d>[Chinese] 第一件，是我哥牺牲前托老先生转交的旧安全帽铭牌；第二件，是老先生十年来悄悄打给我补偿的五张存折——我一分没动，全退回了盒子里。</d>\n"
                    "overall_soundscape: Bright silent glass conference room acoustics, gentle clink of metal badge and soft slide of crisp paper passbooks onto smooth white marble.\n"
                    "non_diegetic_music: Touching warm piano melody and lyrical bright strings gently rising beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "顾明珠", "length": 175, "seed": 8403,
                "line": "五张存折……一分没动？！安宁，你伺候我爸十年，连他给你的补偿都没要……我们兄妹俩刚才到底在干什么啊！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key over-the-shoulder (OTS) medium close-up. "
                    "The camera pushes in gently capturing raw sincere tears breaking through her pride. "
                    "Framed past the softly blurred cream-cardigan shoulder of Xu Anning (S2, strictly silent, facing away) at the far-left foreground edge, sharp focus rests on 38-year-old Gu Mingzhu (S1) on the right in her warm-oatmeal vest and creamy-apricot silk blouse. Looking down at the five untouched passbooks on the sunlit marble table, genuine tears spill down her cheeks in crushing remorse. "
                    f"Speaking in a {VOICE_MINGZHU}, tearful, deeply shaken, genuinely ashamed, and choked with remorse, (S1) says: <d>[Chinese] 五张存折……一分没动？！安宁，你伺候我爸十年，连他给你的补偿都没要……我们兄妹俩刚才到底在干什么啊！</d>\n"
                    "overall_soundscape: Bright quiet glass conference room acoustics, quiet heartfelt sob.\n"
                    "non_diegetic_music: Poignant bright cello and tender piano chords beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "许安宁", "length": 192, "seed": 8404,
                "line": "我留在顾家十年，从不是为了两千万房子。当年我哥没了，我无依无靠，是顾教授查清事故替我哥正了名，还像亲爸爸一样护了我十年！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key luminous close-up bathed in radiant morning sunlight. "
                    "The camera pushes in tenderly on her glistening honest eyes. "
                    "Standing tall beside the open dark-green metal tin box and white lilies in her cream-white knit cardigan over pale sky-blue collared shirt, 29-year-old Xu Anning (S1) lets a single clear tear shine in her bright eyes without breaking down, speaking with radiant heartfelt gratitude and quiet dignity toward off-camera right. "
                    f"Speaking in a {VOICE_ANNING}, deeply sincere, glowing with pure gratitude, choked yet firm and radiant, (S1) says: <d>[Chinese] 我留在顾家十年，从不是为了两千万房子。当年我哥没了，我无依无靠，是顾教授查清事故替我哥正了名，还像亲爸爸一样护了我十年！</d>\n"
                    "overall_soundscape: Bright clear sunlit conference room acoustics, warm pure vocal clarity.\n"
                    "non_diegetic_music: Warm uplifting bright piano and sweeping emotional strings cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "沈清岚", "length": 192, "seed": 8405,
                "line": "而铁盒里的第三件物品，请顾明轩先生看清楚——这是当年建材商交出的原始蓝图篡改复写单，上面有你亲笔签收的回扣凭证！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key decisive medium shot at the head of the sunlit white marble table. "
                    "The camera pushes in sharply as the knockout physical evidence hits the table. "
                    "Wearing her crisp pure-white structured blazer and ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) carefully lifts a yellowed carbon-copy engineering voucher sealed in a clear transparent evidence sleeve out of the open dark-green metal tin box, holding it clearly up toward bright window light facing Gu Mingxuan off-camera right. "
                    f"Speaking in a {VOICE_SHEN}, razor-sharp, solemn, crisp, and overwhelmingly decisive, (S1) says: <d>[Chinese] 而铁盒里的第三件物品，请顾明轩先生看清楚——这是当年建材商交出的原始蓝图篡改复写单，上面有你亲笔签收的回扣凭证！</d>\n"
                    "overall_soundscape: Bright sunlit glass room acoustics, crisp crinkle of clear plastic evidence sleeve lifted into daylight.\n"
                    "non_diegetic_music: Powerful crisp courtroom thriller brass and piano strike cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "顾明轩", "length": 175, "seed": 8406,
                "line": "胡说八道！那是废纸！把东西给我——我才是顾家大儿子，谁也别想毁了我！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key dynamic medium shot on the sunlit right side of the marble table. "
                    "The camera shifts sharply with sudden kinetic urgency. "
                    "All suave composure shattered, pale sweating 42-year-old Gu Mingxuan (S1) in his dove-grey cashmere suit and crooked pale-blue tie lunges half a step forward across the bright white marble table reaching desperately toward the clear evidence sleeve off-camera left in wild cornered panic. "
                    f"Speaking in a {VOICE_MINGXUAN}, frantic, panicked, voice cracking in desperate rage, (S1) says: <d>[Chinese] 胡说八道！那是废纸！把东西给我——我才是顾家大儿子，谁也别想毁了我！</d>\n"
                    "overall_soundscape: Bright glass conference room acoustics, sharp scrape of cream leather chair pushed abruptly backward.\n"
                    "non_diegetic_music: Urgent driving modern thriller strings hit and sharp percussion pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周致远", "length": 192, "seed": 8407,
                "line": "老实站着！抢也没用！这套原件昨晚就已经同步移交市经侦和检察机关复核十年前重大责任事故案，警车就在楼下大厅等着你呢！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key heroic medium two-shot beside the sunlit white marble conference table. "
                    "The camera locks firmly as the veteran detective stops him cold without breaking a sweat. "
                    "Stepping squarely forward in sharp center-left focus in his crisp light-khaki stand-collar jacket and white shirt, imposing 63-year-old Zhou Zhiyuan (S1) raises one steady palm firmly halting Gu Mingxuan in his tracks, eyes blazing with unwavering justice in dazzling morning daylight. "
                    f"Speaking in a {VOICE_ZHOU}, thunderous, rock-steady, crisp, and overwhelmingly authoritative, (S1) says: <d>[Chinese] 老实站着！抢也没用！这套原件昨晚就已经同步移交市经侦和检察机关复核十年前重大责任事故案，警车就在楼下大厅等着你呢！</d> "
                    "Frozen pale on the right midground in his dove-grey suit and gold glasses, Gu Mingxuan (S2) stops dead in stunned collapse with his lips strictly closed.\n"
                    "overall_soundscape: Crisp resonant sunlit glass conference room acoustics, firm decisive step stopping on polished oak floor.\n"
                    "non_diegetic_music: Dramatic triumphant modern justice orchestral brass and sweeping strings cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "沈清岚", "length": 192, "seed": 8408,
                "line": "顾明轩先生，你终究没有通过这场考验。不过在一切结束前，铁盒最底层还有顾教授留给你们三位的最后一封信——请听清楚。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key iconic finale medium close-up at the head of the sunlit white marble table. "
                    "The camera pushes in slowly as golden morning sunlight illuminates the final envelope in her hands. "
                    "Standing poised beside the open dark-green metal tin box and white lilies in her crisp pure-white blazer and pale ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) gently withdraws one last crisp cream-white envelope from the very bottom of the tin box, looking up with serene solemn grace toward off-camera right. "
                    f"Speaking in a {VOICE_SHEN}, calm, deeply solemn, warm yet piercing, and full of quiet gravitas, (S1) says: <d>[Chinese] 顾明轩先生，你终究没有通过这场考验。不过在一切结束前，铁盒最底层还有顾教授留给你们三位的最后一封信——请听清楚。</d>\n"
                    "overall_soundscape: Quiet luminous sunlit glass conference room acoustics, gentle rustle of final cream letter envelope.\n"
                    "non_diegetic_music: Warm emotional modern drama orchestral piano and soaring cello finale cliffhanger swell beneath the clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 5,
        "slug": "ep05",
        "episode_id": "fa3d46e7f1",
        "title": "第5集：大结局：老教授的终极试心局，活在上午十点的阳光里",
        "title_banner": "上午十点的公证处|第 5 集 大结局",
        "end_card": "第一季 圆满收官|愿你我都能活在上午十点的阳光里！|点赞关注 · 期待下一部",
        "shots": [
            {
                "idx": 1, "speaker": "顾明轩", "length": 192, "seed": 8501,
                "line": "爸……您早就知道当年是我换的图纸？那您这十年为什么没报警，还留着这只铁盒……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key emotional medium close-up on the sunlit right side of the conference table. "
                    "The camera pushes in steadily as his hard defenses finally crumble into trembling regret. "
                    "Sinking slowly back down into his cream leather chair in his dove-grey cashmere suit and gold round glasses, pale devastated 42-year-old Gu Mingxuan (S1) stares in stunned trembling heartbreak at the open dark-green metal tin box on the bright white marble table, eyes glistening with bitter late remorse. "
                    f"Speaking in a {VOICE_MINGXUAN}, broken, hollow, trembling with sudden devastating guilt, (S1) says: <d>[Chinese] 爸……您早就知道当年是我换的图纸？那您这十年为什么没报警，还留着这只铁盒……</d>\n"
                    "overall_soundscape: Quiet sunlit modern glass conference room acoustics, soft weary creak of leather chair.\n"
                    "non_diegetic_music: Poignant warm solo piano and melancholic cello underscore very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "沈清岚", "length": 192, "seed": 8502,
                "line": "顾教授在信里写：明轩、明珠，这十年我每天都在等你们主动认错。今天这场试心局，是爸爸给你们最后一次堂堂正正做人的机会。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key luminous medium close-up at the head of the sunlit marble table. "
                    "The camera glides gently inward bathed in warm pure 10:00 AM sunshine. "
                    "Holding the late professor's final cream-white handwritten letter respectfully in both hands in her pure-white structured blazer and ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) reads the father's poignant words softly yet clearly, her poised eyes warm with genuine human empathy looking toward off-camera right. "
                    f"Speaking in a {VOICE_SHEN}, warm, deeply sincere, clear, and gently poignant, (S1) says: <d>[Chinese] 顾教授在信里写：明轩、明珠，这十年我每天都在等你们主动认错。今天这场试心局，是爸爸给你们最后一次堂堂正正做人的机会。</d>\n"
                    "overall_soundscape: Peaceful sunlit modern glass room acoustics, gentle quiet vocal clarity.\n"
                    "non_diegetic_music: Tender heartfelt modern Chinese family drama piano and warm strings softly blooming beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "顾明珠", "length": 192, "seed": 8503,
                "line": "对不起……安宁，对不起！当年那笔一百万我一分不留全退给公益基金，该作证的我一定配合警方说实话，我再也不躲在谎话里了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key deeply moving medium shot beside the sunlit white marble conference table. "
                    "The camera holds respectfully witnessing genuine redemption. "
                    "Standing up humbly on the sunlit right side of the table in her warm-oatmeal sleeveless vest and creamy-apricot silk blouse, 38-year-old Gu Mingzhu (S1) wipes her genuine glistening tears and bows deeply toward Xu Anning off-camera left in sincere unreserved repentance. "
                    f"Speaking in a {VOICE_MINGZHU}, tearful, sincerely choking with honest repentance, humble, and resolute, (S1) says: <d>[Chinese] 对不起……安宁，对不起！当年那笔一百万我一分不留全退给公益基金，该作证的我一定配合警方说实话，我再也不躲在谎话里了！</d>\n"
                    "overall_soundscape: Luminous quiet bright conference room acoustics, gentle sincere emotional breath.\n"
                    "non_diegetic_music: Warm redemptive piano melody and gentle hopeful cello swelling softly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "顾明轩", "length": 175, "seed": 8504,
                "line": "算了……不用麻烦周叔叫人上来了。我自己下楼去自首。爸，明珠，许姑娘……这十年，是我对不住大家。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key medium close-up bathed in clear morning sunlight. "
                    "The camera pushes in quietly capturing a broken man finally facing his conscience. "
                    "Slowly removing his gold-rimmed round eyeglasses and setting them neatly on the bright white marble table beside his dove-grey cashmere suit sleeve, 42-year-old Gu Mingxuan (S1) exhales a long heavy breath of surrender, standing up slowly with red-rimmed eyes lowered in quiet genuine accountability. "
                    f"Speaking in a {VOICE_MINGXUAN}, quiet, weary, stripped of all arrogance, deeply humbled, and resigned, (S1) says: <d>[Chinese] 算了……不用麻烦周叔叫人上来了。我自己下楼去自首。爸，明珠，许姑娘……这十年，是我对不住大家。</d>\n"
                    "overall_soundscape: Bright peaceful conference room acoustics, delicate soft click of gold eyeglasses placed gently onto polished white marble.\n"
                    "non_diegetic_music: Soft bittersweet solo piano chords fading into warm calm strings beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "沈清岚", "length": 192, "seed": 8505,
                "line": "遗嘱最终处置条款生效：两千万老洋房不归任何个人，而是按照顾教授生前与安宁的心愿，改建成建筑安全公益纪念馆，由许安宁与周致远先生共同托管！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key radiant medium close-up at the head of the sunlit marble table. "
                    "The camera glides smoothly upward with uplifting dignified grace. "
                    "Standing tall in brilliant morning sunshine in her pure-white structured blazer and ice-blue silk blouse, 36-year-old notary Shen Qinglan (S1) smiles warmly with proud admiration as she closes the official blue notary dossier cleanly beside the white lilies and announces the late professor's noble final wish. "
                    f"Speaking in a {VOICE_SHEN}, bright, clear, warmly triumphant, and inspiringly dignified, (S1) says: <d>[Chinese] 遗嘱最终处置条款生效：两千万老洋房不归任何个人，而是按照顾教授生前与安宁的心愿，改建成建筑安全公益纪念馆，由许安宁与周致远先生共同托管！</d>\n"
                    "overall_soundscape: Airy bright sunlit glass conference room acoustics, crisp closing snap of official blue folder.\n"
                    "non_diegetic_music: Radiant uplifting modern drama orchestral piano and soaring warm strings cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "周致远", "length": 175, "seed": 8506,
                "line": "老顾这一辈子造了一百多座大楼，最坚固的一座，原来是建在人心里的良心。安宁，你哥在天上肯定为你骄傲！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key heartwarming medium two-shot in brilliant morning sunlight. "
                    "The camera holds warmly as sunlight pours across the floor-to-ceiling blue-sky glass behind them. "
                    "Standing in sharp left-center focus in his crisp light-khaki stand-collar jacket and white shirt, smiling 63-year-old Zhou Zhiyuan (S1) looks warmly toward Xu Anning beside him with genuine fatherly pride and luminous eyes. "
                    f"Speaking in a {VOICE_ZHOU}, warm, deeply proud, heartfelt, and upliftingly resonant, (S1) says: <d>[Chinese] 老顾这一辈子造了一百多座大楼，最坚固的一座，原来是建在人心里的良心。安宁，你哥在天上肯定为你骄傲！</d> "
                    "Standing beside him on the right midground in her cream knit cardigan and pale sky-blue shirt, 29-year-old Xu Anning (S2) gently cradles the worn metal helmet badge against her heart with a radiant grateful smile, keeping her lips strictly closed.\n"
                    "overall_soundscape: Luminous peaceful sunlit conference room acoustics.\n"
                    "non_diegetic_music: Warm golden orchestral strings and bright hopeful piano melody beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "许安宁", "length": 192, "seed": 8507,
                "line": "谢谢周叔，谢谢沈公证员。这十年我守着老先生，守的不是一套房子，是一份公道。以后纪念馆开了门，每一天我都会把窗户擦得亮亮堂堂的！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key radiant close-up bathed in dazzling 10:00 AM window sunlight. "
                    "The camera pushes in tenderly on her luminous warm smile. "
                    "Standing beside the sunlit white lilies holding the vintage dark-green metal tin box gently in both hands in her cream-white knit cardigan and pale sky-blue collared shirt, 29-year-old Xu Anning (S1) smiles brightly with pure sunlit grace, eyes clear and full of hope. "
                    f"Speaking in a {VOICE_ANNING}, warm, luminous, sincerely grateful, clear, and deeply uplifting, (S1) says: <d>[Chinese] 谢谢周叔，谢谢沈公证员。这十年我守着老先生，守的不是一套房子，是一份公道。以后纪念馆开了门，每一天我都会把窗户擦得亮亮堂堂的！</d>\n"
                    "overall_soundscape: Bright airy sunlit glass room acoustics, warm luminous vocal clarity.\n"
                    "non_diegetic_music: Soaring heartwarming modern drama piano and bright strings crescendo beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "沈清岚", "length": 192, "seed": 8508,
                "line": "顾教授信的最后一句，也是送给所有人的——愿你我这辈子，都能堂堂正正，活在上午十点的阳光里，无愧于心。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {SUNLIT_BASE}, live-action bright high-key grand heartwarming finale medium shot standing beside the towering floor-to-ceiling crystal-clear glass windows flooded with dazzling blue-sky morning sunshine. "
                    "The camera glides gracefully backward in a luminous celebratory arc. "
                    "Standing radiant in sharp center foreground focus in her crisp pure-white structured blazer and ice-blue silk blouse holding the folded cream letter lightly at her chest, 36-year-old notary Shen Qinglan (S1) smiles warmly toward the camera bathed in pure golden-white daylight. "
                    f"Speaking in a {VOICE_SHEN}, warm, resonant, timeless, radiant, and deeply uplifting, (S1) says: <d>[Chinese] 顾教授信的最后一句，也是送给所有人的——愿你我这辈子，都能堂堂正正，活在上午十点的阳光里，无愧于心。</d> "
                    "Standing warmly behind her by the sunlit glass window (Xu Anning cradling the vintage green tin box on the left, Zhou Zhiyuan smiling proudly on the right), both gaze out into the bright morning light smiling serenely with their lips strictly closed.\n"
                    "overall_soundscape: Bright airy radiant glass room acoustics filled with clear peaceful daylight warmth.\n"
                    "non_diegetic_music: Grand heartwarming modern Chinese television drama full orchestral piano and bright soaring strings finale resolution cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
]


def _find_keyframe(ep_num: int, idx: int) -> Path:
    cands = sorted(
        ARTIFACT_DIR.glob(f"notary_ep{ep_num:02d}_shot{idx:02d}*.jpg"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not cands:
        local_kf = LOCAL_SERIES_DIR / f"ep{ep_num:02d}" / "keyframes" / f"shot_{idx:02d}.jpg"
        if local_kf.is_file():
            return local_kf
        raise FileNotFoundError(f"Missing keyframe for ep{ep_num:02d} shot {idx:02d}")
    return cands[0]


def _kube_pod() -> tuple[str, str]:
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    return kube, pod


def stage_all_keyframes_to_pod():
    """启动 Colab GPU 前预先推送全季 5 集 40 张明亮关键帧 + 5 位角色定妆照到 k3s-nas 并同步线上 Studio。"""
    kube, pod = _kube_pod()
    print(f"[stage] Target pod: {pod}", flush=True)
    mkdir_dirs = ["/data/filmkit/films/ten_am_notary/assets", "/data/filmkit/films/_batch_notary_ep01_05"]
    for ep in EPISODES:
        base = f"/data/filmkit/films/ten_am_notary_{ep['slug']}"
        mkdir_dirs += [f"{base}/keyframes", f"{base}/clips_h3"]
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", *mkdir_dirs], check=True)

    char_defs = [
        ("沈清岚", "资深女公证员 / 冷静控场", "36岁知性优雅，纯白挺括西装+浅灰蓝丝质内搭，利落低马尾+珍珠耳钉", "notary_char_shen_qinglan"),
        ("顾明轩", "老教授大儿子 / 商界精英", "42岁表面儒雅，浅灰羊绒西装+白衬衫+浅蓝条纹领带+金丝圆框眼镜", "notary_char_gu_mingxuan"),
        ("顾明珠", "老教授小女儿 / 画廊主", "38岁精致骄傲，浅驼马甲西装+奶油杏色真丝衬衫+栗色齐肩短发", "notary_char_gu_mingzhu"),
        ("许安宁", "十年住家护工 / 英雄亲妹", "29岁清秀温和，米白针织开衫+浅天蓝棉衬衫+低马尾", "notary_char_xu_anning"),
        ("周致远", "退休老刑警 / 遗嘱见证人", "63岁目光如炬，浅卡其行政夹克+洁白翻领衬衫+银白平头", "notary_char_zhou_zhiyuan"),
    ]
    char_payload = []
    for name, role, look, prefix in char_defs:
        cands = sorted(ARTIFACT_DIR.glob(f"{prefix}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        rel_ref = ""
        if cands:
            local_dst = LOCAL_SERIES_DIR / "assets" / f"{prefix}.jpg"
            local_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cands[0], local_dst)
            pod_dst = f"/data/filmkit/films/ten_am_notary/assets/{prefix}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(cands[0]), f"memento/{pod}:{pod_dst}"], check=True)
            rel_ref = f"films/ten_am_notary/assets/{prefix}.jpg"
        char_payload.append({"name": name, "role": role, "look": look, "reference_path": rel_ref})

    count = 0
    studio_eps_payload = []
    for ep in EPISODES:
        ep_num = ep["num"]
        slug = ep["slug"]
        local_kf_dir = LOCAL_SERIES_DIR / slug / "keyframes"
        local_kf_dir.mkdir(parents=True, exist_ok=True)
        ep_shots_meta = []
        for s in ep["shots"]:
            idx = s["idx"]
            kf = _find_keyframe(ep_num, idx)
            shutil.copy2(kf, local_kf_dir / f"shot_{idx:02d}.jpg")
            dst = f"/data/filmkit/films/ten_am_notary_{slug}/keyframes/shot_{idx:02d}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
            ep_shots_meta.append({
                "idx": idx, "speaker": s["speaker"], "line": s["line"], "prompt": s["prompt"],
                "duration": round(s["length"] / 24.0, 2),
                "kf_rel": f"films/ten_am_notary_{slug}/keyframes/shot_{idx:02d}.jpg",
            })
            count += 1
        studio_eps_payload.append({
            "episode_id": ep["episode_id"], "slug": slug, "title": ep["title"],
            "end_card": ep["end_card"], "shots": ep_shots_meta,
        })
        print(f"[stage] {slug}: uploaded 8 bright keyframes", flush=True)

    init_meta = {"project_id": PROJ_ID, "characters": char_payload, "episodes": studio_eps_payload}
    tmp_meta = Path("/tmp/notary_studio_init.json")
    tmp_meta.write_text(json.dumps(init_meta, ensure_ascii=False), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_meta), f"memento/{pod}:/tmp/notary_studio_init.json"], check=True)
    init_py = r"""
import json, sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore

data = json.loads(Path('/tmp/notary_studio_init.json').read_text(encoding='utf-8'))
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
pid = data['project_id']
existing_chars = {c['name']: c for c in s.list_characters(pid)}
for c in data['characters']:
    if c['name'] not in existing_chars:
        s.create_character(pid, name=c['name'], role=c['role'], look=c['look'], reference_path=c['reference_path'])
for ep in data['episodes']:
    eid = ep['episode_id']
    if not s.list_shots(eid):
        shot_rows = [{
            'shot_type': 'image', 'duration': sh['duration'], 'motion': 'zoom_in',
            'cast': [sh['speaker']], 'dialogue': f"{sh['speaker']}：{sh['line']}",
            'subtitle': f"{sh['speaker']}：{sh['line']}", 'prompt': sh['prompt'],
        } for sh in ep['shots']]
        s.replace_episode_shots(eid, shot_rows)
    for sh_row, sh_meta in zip(s.list_shots(eid), ep['shots']):
        s.add_shot_candidate(sh_row['id'], path=sh_meta['kf_rel'], kind='image', source='gemini_splus_bright_anchor')
s.close()
print('STUDIO_NOTARY_STAGE_SYNCED: 5 episodes x 8 shots')
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], check=True)
    print(f"[stage] ALL {count} BRIGHT KEYFRAMES STAGED ON POD & SYNCED TO STUDIO.", flush=True)


def _build_env_check_code() -> str:
    return (
        "import json, shutil, torch\n"
        "has_gpu = bool(torch.cuda.is_available())\n"
        "gpu = torch.cuda.get_device_name(0) if has_gpu else ''\n"
        "cap = list(torch.cuda.get_device_capability(0)) if has_gpu else []\n"
        "vram_free, vram_total = (0.0, 0.0)\n"
        "cuda_ok = False\n"
        "cuda_err = ''\n"
        "if has_gpu:\n"
        "    try:\n"
        "        free_b, total_b = torch.cuda.mem_get_info(0)\n"
        "        vram_free, vram_total = round(free_b / 1024**3, 1), round(total_b / 1024**3, 1)\n"
        "        x = torch.zeros(1, device='cuda'); _ = (x + 1).item(); cuda_ok = True\n"
        "    except Exception as e:\n"
        "        cuda_err = str(e)[:200]\n"
        "info = {\n"
        "    'has_gpu': has_gpu, 'gpu': gpu, 'cap': cap, 'cuda_ok': cuda_ok, 'cuda_err': cuda_err,\n"
        "    'torch': torch.__version__, 'cuda': torch.version.cuda,\n"
        "    'vram_total_gb': vram_total, 'vram_free_gb': vram_free,\n"
        "    'disk_free_gb': round(shutil.disk_usage('/content').free / 1024**3, 1),\n"
        "}\n"
        "print('FILMKIT_ENV:' + json.dumps(info), flush=True)\n"
    )


def _build_dual_launch_code(token: str, enable_dual: bool) -> str:
    return f"""
import json, os, re, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TOKEN = {token!r}
ENABLE_DUAL = {bool(enable_dual)!r}
START_TS = time.time()

subprocess.run("pkill -f 'ComfyUI/main.py' || true; pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

def start_comfy(port: int, tag: str):
    log = open(f"/tmp/comfy_{{tag}}.log", "w")
    env = dict(os.environ); env["PYTHONUNBUFFERED"] = "1"
    return subprocess.Popen(["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", str(port)], stdout=log, stderr=subprocess.STDOUT, env=env)

def wait_comfy(port: int, timeout: float = 120.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{{port}}/system_stats", timeout=3) as r:
                if r.status == 200:
                    return json.loads(r.read().decode())
        except Exception:
            time.sleep(1.5)
    raise RuntimeError(f"ComfyUI on port {{port}} failed to start")

def start_tunnel(port: int, tag: str) -> str:
    log_path = Path(f"/tmp/cf_{{tag}}.log")
    logf = open(log_path, "w")
    subprocess.Popen(["/usr/local/bin/cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{{port}}"], stdout=logf, stderr=subprocess.STDOUT)
    t0 = time.time()
    while time.time() - t0 < 45:
        txt = log_path.read_text(errors="replace") if log_path.is_file() else ""
        m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", txt)
        if m:
            return m.group(0)
        time.sleep(0.8)
    raise RuntimeError(f"cloudflared tunnel for port {{port}} timeout")

class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def _auth(self): return self.headers.get("Authorization") == f"Bearer {{TOKEN}}"
    def do_GET(self):
        if self.path == "/health":
            if not self._auth(): self.send_response(403); self.end_headers(); return
            gpu_info = {{}}
            try:
                out = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,utilization.gpu", "--format=csv,noheader,nounits"], text=True, timeout=5).strip().splitlines()[0].split(",")
                gpu_info = {{"gpu": out[0].strip(), "vram_total_gb": round(float(out[1])/1024, 1), "vram_free_gb": round(float(out[2])/1024, 1), "gpu_util": int(float(out[3]))}}
            except Exception: pass
            body = json.dumps({{"ok": True, "uptime_sec": round(time.time() - START_TS, 1), **gpu_info}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
        else: self.send_response(404); self.end_headers()
    def do_POST(self):
        if self.path == "/shutdown":
            if not self._auth(): self.send_response(403); self.end_headers(); return
            body = json.dumps({{"ok": True, "unassigning": True}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body)
            def _do_unassign():
                time.sleep(1.0)
                try:
                    from google.colab import runtime
                    runtime.unassign()
                except Exception: os._exit(0)
            threading.Thread(target=_do_unassign, daemon=True).start()
        else: self.send_response(404); self.end_headers()

ctrl_srv = HTTPServer(("127.0.0.1", 8799), ControlHandler)
threading.Thread(target=ctrl_srv.serve_forever, daemon=True).start()

start_comfy(8188, "w1")
if ENABLE_DUAL:
    start_comfy(8189, "w2")

stats1 = wait_comfy(8188)
if ENABLE_DUAL:
    wait_comfy(8189)

comfy_urls = [start_tunnel(8188, "w1")]
if ENABLE_DUAL:
    comfy_urls.append(start_tunnel(8189, "w2"))
control_url = start_tunnel(8799, "ctrl")
time.sleep(5)

dev = (stats1.get("devices") or [{{}}])[0]
print("FILMKIT_READY:" + json.dumps({{
    "comfy_urls": comfy_urls, "control_url": control_url,
    "gpu": dev.get("name", ""), "vram_total_gb": round((dev.get("vram_total") or 0)/1024**3, 1),
    "dual_workers": ENABLE_DUAL,
}}), flush=True)
"""


def boot_colab_and_launch_daemon(with_upscale: bool = True):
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
                raise RuntimeError("AWAITING_GPU_TIMEOUT: 等待切换 GPU 超时 (10 分钟)，请在 Colab 切换为 G4 后重试。")
            print("[colab] AWAITING_GPU: 当前连接的 Colab 标签页为 CPU 运行时，请在 Chrome 中将本页切换为 G4 GPU，系统每 4 秒自动探测接管…", flush=True)
            time.sleep(4.0)
            try:
                env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 90.0)
                if env.get("has_gpu"):
                    print(f"[colab] GPU_DETECTED: {env}", flush=True)
            except Exception as e:
                print(f"[colab] WAIT_KERNEL_RESTART: {e}", flush=True)
                env = {"has_gpu": False}

        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            extra_torch_fix = "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"

        bundles = ["h3", "seedvr2_fp16"] if with_upscale else ["h3"]
        print(f"[colab] Setup ComfyUI + {bundles} (no Drive OAuth, no IndexTTS)...", flush=True)
        setup_info = run_cell(1, extra_torch_fix + compute._build_setup_code(bundles, use_gdrive_cache=False, with_indextts=False), "FILMKIT_SETUP:", 1500.0)
        print(f"[colab] SETUP DONE: models={len(setup_info.get('models', []))}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

        enable_dual = bool(with_upscale and float(env.get("vram_total_gb") or 0) >= 75.0)
        token = secrets.token_urlsafe(24)
        ready = run_cell(2, _build_dual_launch_code(token, enable_dual), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        ready["with_upscale"] = with_upscale
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']} dual={enable_dual}", flush=True)
    finally:
        mcp.close()

    # 推送任务清单与独立集群守护进程到 k3s-nas 并脱终端启动
    kube, pod = _kube_pod()
    pod_work = "/data/filmkit/films/_batch_notary_ep01_05"
    manifest = {"episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in EPISODES]}
    Path("/tmp/notary_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/notary_manifest.json", f"memento/{pod}:{pod_work}/manifest.json"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(SESSION_FILE), f"memento/{pod}:{pod_work}/session.json"], check=True)

    daemon_code = r'''
import concurrent.futures, json, os, queue, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

WORK = Path("/data/filmkit/films/_batch_notary_ep01_05")
MANIFEST = json.loads((WORK / "manifest.json").read_text(encoding="utf-8"))
SESSION = json.loads((WORK / "session.json").read_text(encoding="utf-8"))
COMFY_URLS = SESSION["comfy_urls"]
CONTROL_URL = SESSION["control_url"]
CONTROL_TOKEN = SESSION["control_token"]
WITH_UPSCALE = bool(SESSION.get("with_upscale", True))

def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def shutdown_colab():
    try:
        req = urllib.request.Request(f"{CONTROL_URL}/shutdown", data=b"{}", headers={"Authorization": f"Bearer {CONTROL_TOKEN}"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            log(f"[colab] SHUTDOWN HTTP {r.status}: {r.read().decode(errors='replace')}")
    except Exception as e:
        log(f"[colab] SHUTDOWN WARN: {e}")

def upload_unique(host: str, src: Path, unique_name: str) -> str:
    stage = Path("/tmp/notary_unique_uploads"); stage.mkdir(parents=True, exist_ok=True)
    dst = stage / unique_name
    if not dst.exists():
        dst.write_bytes(src.read_bytes())
    c = ComfyClient(host, timeout=180)
    for attempt in range(3):
        try:
            up = c.upload(dst)
            return up["name"] if isinstance(up, dict) else str(up)
        except Exception:
            if attempt == 2: raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {unique_name}")

def main():
    ff = vid.find_ffmpeg(None); fp = vid.find_ffprobe(ff)
    t_all = time.time()
    try:
        # 解析 W1(H3+SR) 及可选 W2(SR)
        worker_models = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    cfg_r = {"engine": "h3", "upscale_model": "7b_fp16"} if wi == 0 else {"engine": "external", "upscale_model": "7b_fp16"}
                    m, _ = graphs.resolve_all(c, cfg_r, with_upscale=WITH_UPSCALE)
                    worker_models.append((wi, host, m))
                    log(f"[W{wi+1}] RESOLVED {host} -> {m}")
                    break
                except Exception as e:
                    log(f"[W{wi+1}] WAIT_TUNNEL ({attempt+1}/40): {e}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {wi+1} tunnel timeout")

        all_shots = []
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/ten_am_notary_{slug}")
            (ep_dir / "clips_h3").mkdir(parents=True, exist_ok=True)
            for s in ep["shots"]:
                all_shots.append({
                    "slug": slug, "idx": s["idx"], "length": s["length"], "seed": s["seed"], "prompt": s["prompt"],
                    "kf": ep_dir / "keyframes" / f"shot_{s['idx']:02d}.jpg",
                    "raw": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_h3_raw.mp4",
                    "sr": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_1080p_seedvr2.mp4",
                })
        total = len(all_shots)

        # ===== STAGE 1: MiniMax-H3 (W1, Queue-Depth-2 + 全局唯一文件名) =====
        w1_host, w1_models = worker_models[0][1], worker_models[0][2]
        c1 = ComfyClient(w1_host, timeout=180)
        cfg_h3 = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
        todo_h3 = [it for it in all_shots if not (it["raw"].is_file() and it["raw"].stat().st_size > 200_000 and vid.mp4_valid(it["raw"], ff, fp))]
        done_h3 = total - len(todo_h3)
        log(f"=== STAGE 1 (H3 PIPELINED): {done_h3}/{total} done, {len(todo_h3)} remaining ===")

        kf_names = {}
        if todo_h3:
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                fmap = {ex.submit(upload_unique, w1_host, it["kf"], f"notary_{it['slug']}_kf_{it['idx']:02d}.jpg"): it for it in todo_h3}
                for f, it in fmap.items():
                    kf_names[(it["slug"], it["idx"])] = f.result()

        raw_uploaded = {}
        raw_up_lock = threading.Lock()
        ep_h3_counts = {f"ep{e:02d}": 0 for e in range(1, 6)}
        for it in all_shots:
            if it not in todo_h3: ep_h3_counts[it["slug"]] += 1

        preq_h3 = {}
        for pos, it in enumerate(todo_h3):
            key = (it["slug"], it["idx"])
            if pos == 0:
                g0 = graphs.h3_graph(cfg_h3, w1_models, it["prompt"], it["seed"], it["length"], f"notary_{it['slug']}_h3_s{it['idx']:02d}", first_frame=kf_names[key])
                preq_h3[key] = c1.submit(g0)
                log(f"[H3 {it['slug']} s{it['idx']:02d}] SUBMITTED pid={preq_h3[key]}")
            if pos + 1 < len(todo_h3):
                nxt = todo_h3[pos + 1]; nkey = (nxt["slug"], nxt["idx"])
                if nkey not in preq_h3:
                    gn = graphs.h3_graph(cfg_h3, w1_models, nxt["prompt"], nxt["seed"], nxt["length"], f"notary_{nxt['slug']}_h3_s{nxt['idx']:02d}", first_frame=kf_names[nkey])
                    preq_h3[nkey] = c1.submit(gn)
                    log(f"[H3 {nxt['slug']} s{nxt['idx']:02d}] PRE-QUEUED pid={preq_h3[nkey]}")

            last_err = None
            for retry in range(3):
                try:
                    t0 = time.time()
                    if retry == 0 and key in preq_h3:
                        pid = preq_h3[key]
                    else:
                        g = graphs.h3_graph(cfg_h3, w1_models, it["prompt"], it["seed"], it["length"], f"notary_{it['slug']}_h3_s{it['idx']:02d}", first_frame=kf_names[key])
                        pid = c1.submit(g)
                    entry = c1.wait(pid, timeout=1800)
                    outs = c1.outputs(entry, kinds=("videos", "gifs", "images"))
                    if not outs: raise RuntimeError("no video output")
                    c1.download(outs[0], it["raw"])
                    if not vid.mp4_valid(it["raw"], ff, fp): raise RuntimeError("invalid mp4")
                    done_h3 += 1
                    ep_h3_counts[it["slug"]] += 1
                    log(f"[H3 {it['slug']} s{it['idx']:02d}] DONE {it['raw'].stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{done_h3}/{total}]")
                    if ep_h3_counts[it["slug"]] == 8:
                        log(f"=== EPISODE_H3_READY: {it['slug'].upper()} ===")
                        (WORK / f"READY_H3_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")
                    if WITH_UPSCALE:
                        def _bg_up(x=it, k=key):
                            try:
                                nm = upload_unique(w1_host, x["raw"], f"notary_{x['slug']}_shot_{x['idx']:02d}_h3_raw.mp4")
                                with raw_up_lock: raw_uploaded[k] = nm
                            except Exception: pass
                        threading.Thread(target=_bg_up, daemon=True).start()
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    log(f"[H3 {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                    time.sleep(5)
            if last_err is not None: raise last_err

        log(f"=== STAGE 1 COMPLETE ({total}/{total}) in {(time.time()-t_all)/60:.1f} min ===")
        if not WITH_UPSCALE:
            log(f"ALL_5_EPISODES_40_SHOTS_H3_DONE in {(time.time()-t_all)/60:.1f} min")
            (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "h3_only", "finished_at": time.time()}), encoding="utf-8")
            return

        # 释放 H3 显存并补齐任何未预传的唯一文件名 H3 原片
        try: c1.free()
        except Exception as e: log(f"FREE WARN: {e}")
        time.sleep(3)

        todo_sr = []
        ep_sr_counts = {f"ep{e:02d}": 0 for e in range(1, 6)}
        for it in all_shots:
            if it["sr"].is_file() and it["sr"].stat().st_size > 1_000_000 and vid.mp4_valid(it["sr"], ff, fp):
                w, h = vid.probe_resolution(it["sr"], ff, fp)
                if min(w, h) >= 1080:
                    ep_sr_counts[it["slug"]] += 1
                    continue
            todo_sr.append(it)

        missing_ups = [it for it in todo_sr if (it["slug"], it["idx"]) not in raw_uploaded]
        if missing_ups:
            log(f"[PREFETCH] Uploading {len(missing_ups)} uniquely-named raw clips for Stage 2...")
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
                fmap = {ex.submit(upload_unique, w1_host, it["raw"], f"notary_{it['slug']}_shot_{it['idx']:02d}_h3_raw.mp4"): it for it in missing_ups}
                for f, it in fmap.items():
                    raw_uploaded[(it["slug"], it["idx"])] = f.result()

        # ===== STAGE 2: 双路并发 SeedVR2 7B FP16 1080P =====
        dual_mode = len(worker_models) >= 2
        cfg_turbo = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab",
                     "vae_tile_size": 1088, "vae_overlap": 64, "vae_temporal_size": 48 if dual_mode else 64, "vae_temporal_overlap": 8, "chunk_overlap": 2}
        cfg_safe = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab",
                    "vae_tile_size": 512, "vae_overlap": 128, "vae_temporal_size": 32, "vae_temporal_overlap": 8, "chunk_overlap": 2}

        q = queue.Queue()
        for it in todo_sr: q.put(it)
        done_sr = [total - len(todo_sr)]
        lock = threading.Lock(); errors = []; w2_off = threading.Event()
        log(f"=== STAGE 2 (DUAL SEEDVR2 1080P): {done_sr[0]}/{total} done, {len(todo_sr)} remaining across {len(worker_models)} workers ===")
        t_sr = time.time()

        def sr_worker(wi: int, host: str, models: dict):
            c = ComfyClient(host, timeout=180); tag = f"W{wi+1}"
            if wi > 0: time.sleep(12)
            while True:
                if wi > 0 and w2_off.is_set(): return
                try: it = q.get_nowait()
                except queue.Empty: return
                key = (it["slug"], it["idx"]); last_err = None
                for retry in range(3):
                    try:
                        t0 = time.time()
                        use_cfg = cfg_turbo if retry == 0 else cfg_safe
                        g = graphs.seedvr2_graph(use_cfg, models, raw_uploaded[key], f"notary_{it['slug']}_sr1080_s{it['idx']:02d}_{tag}")
                        pid = c.submit(g)
                        log(f"[{tag} {it['slug']} s{it['idx']:02d}] SUBMITTED pid={pid} (try {retry+1})")
                        entry = c.wait(pid, timeout=2400)
                        outs = c.outputs(entry, kinds=("videos", "gifs", "images"))
                        if not outs: raise RuntimeError("no outputs")
                        t_gpu = time.time() - t0
                        c.download(outs[0], it["sr"])
                        if not vid.mp4_valid(it["sr"], ff, fp): raise RuntimeError("invalid mp4")
                        w, h = vid.probe_resolution(it["sr"], ff, fp)
                        if min(w, h) < 1080: raise RuntimeError(f"bad res {w}x{h}")
                        with lock:
                            done_sr[0] += 1; cnt = done_sr[0]
                            ep_sr_counts[it["slug"]] += 1; ep_c = ep_sr_counts[it["slug"]]
                        log(f"[{tag} {it['slug']} s{it['idx']:02d}] DONE {w}x{h} {it['sr'].stat().st_size/1024/1024:.2f} MB (gpu {t_gpu:.1f}s) [{cnt}/{total}]")
                        if ep_c == 8:
                            log(f"=== EPISODE_1080P_READY: {it['slug'].upper()} ===")
                            (WORK / f"READY_1080P_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")
                        last_err = None; break
                    except Exception as e:
                        last_err = e; log(f"[{tag} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            if wi > 0:
                                w2_off.set()
                                try: c.free()
                                except Exception: pass
                                q.put(it); last_err = None; return
                            try: c.free()
                            except Exception: pass
                        time.sleep(5)
                if last_err is not None:
                    with lock: errors.append(f"{it['slug']} s{it['idx']:02d}: {last_err}")
                    return

        threads = [threading.Thread(target=sr_worker, args=(wi, h, m), daemon=True) for wi, h, m in worker_models]
        for t in threads: t.start()
        for t in threads: t.join()
        if errors: raise RuntimeError("; ".join(errors))

        log(f"ALL_5_EPISODES_40_SHOTS_1080P_DONE in {(time.time()-t_all)/60:.1f} min (SR {(time.time()-t_sr)/60:.1f} min)")
        (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "1080p", "finished_at": time.time()}), encoding="utf-8")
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
    Path("/tmp/notary_pod_daemon.py").write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/notary_pod_daemon.py", f"memento/{pod}:{pod_work}/pod_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{pod_work}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING TEN_AM_NOTARY DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{pod_work}/pod_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_NOTARY_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{pod_work}/daemon.log', errors='replace').read().splitlines()[-8:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def master_episodes_and_full_movie(use_1080p: bool = True, target_eps: list[int] | None = None, build_full: bool = True):
    """本机压制 5 集分集版（同步线上 Studio）+ 微信视频号 5 分钟无分集完整微电影版。"""
    kube, pod = _kube_pod()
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
        ep_id = ep["episode_id"]
        local_out = LOCAL_SERIES_DIR / slug
        local_clips = local_out / f"clips_{tag}"
        local_clips.mkdir(parents=True, exist_ok=True)
        pod_ep_dir = f"/data/filmkit/films/ten_am_notary_{slug}"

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
            segments.append(seg_name); durations.append(dur)
            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
            cur_t += dur

        end_dur = 2.6 if ep["num"] == 5 else 2.4
        vid.make_end_card(ff, work, "_endcard.mp4", width=w_out, height=h_out, fps=24, duration=end_dur, text=ep["end_card"], crf=16, preset="medium", threads=4)
        segments.append("_endcard.mp4"); durations.append(end_dur)
        total = sum(durations)

        ass_name = f"ten_am_notary_{slug}.ass"
        vid.write_ass(work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
                      title_banner=ep["title_banner"], split_sentences=True, highlight_keywords=(), subtitle_pauses=sub_pauses)
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(ff, work, "_cat.mp4", f"ten_am_notary_{slug}_h3_{tag}_final.mp4",
                               subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
                               fade_out=2.0, total=total, crf=16, preset="medium", threads=4, loudnorm=True, target_lufs=-15.0, film_finish=False)
        final_local = local_out / f"ten_am_notary_{slug}_h3_{tag}_final.mp4"
        shutil.copy2(out_mp4, final_local)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
        print(f"MASTER_DONE [{slug} {tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        for qname, st_s, d_s in [
            (f"notary_{slug}_qa_open.mp4", 0.0, 14.5),
            (f"notary_{slug}_qa_mid.mp4", max(0.0, total * 0.44), 14.5),
            (f"notary_{slug}_qa_finale.mp4", max(0.0, total - 16.5), 16.5),
        ]:
            subprocess.run([ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local), "-t", f"{d_s:.2f}",
                            "-vf", "scale=540:960:flags=lanczos", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "128k", str(ARTIFACT_DIR / qname)], check=True)

        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/ten_am_notary_{slug}_final.mp4"], check=True)
        src_tag = "comfy_h3+seedvr2:7b_fp16" if use_1080p else "comfy_h3:576p_nosr"
        sync_py = f"""
import sys; sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/ten_am_notary_{slug}/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_bright_anchor')
    s.add_shot_candidate(sh['id'], path=f'films/ten_am_notary_{slug}/clips_h3/shot_{{idx:02d}}_{clip_suffix}', kind='clip', source='{src_tag}')
s.close()
print('STUDIO_SYNCED_NOTARY_{slug.upper()}: 8')
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)

    # 若 5 集均就绪，自动压制微信视频号专属 5 分钟完整微电影版（零分集字样、零中间黑场）
    if build_full and not target_eps:
        work = LOCAL_SERIES_DIR / f"_full_movie_{tag}"
        work.mkdir(parents=True, exist_ok=True)
        segments, durations, sub_entries, sub_pauses, seam_times = [], [], [], [], []
        cur_t = 0.0; g_idx = 0
        for ep in EPISODES:
            slug = ep["slug"]
            if ep["num"] > 1: seam_times.append((ep["num"], cur_t))
            for s in ep["shots"]:
                g_idx += 1; idx = s["idx"]
                pre_seg = LOCAL_SERIES_DIR / slug / f"_work_{tag}" / f"seg_{idx:02d}.mp4"
                seg_name = f"m_{g_idx:02d}_{slug}_s{idx:02d}.mp4"
                shutil.copy2(pre_seg, work / seg_name)
                dur = vid.probe_duration(work / seg_name, ff, fp)
                segments.append(seg_name); durations.append(dur)
                pauses = detect_speech_pauses(ff, work / seg_name, noise_db=-30.0, min_dur=0.18)
                sub_pauses.append([cur_t + t for t in pauses])
                sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
                cur_t += dur
        end_dur = 2.6
        vid.make_end_card(ff, work, "_endcard_full.mp4", width=w_out, height=h_out, fps=24, duration=end_dur,
                          text="全片完|愿你我都能活在上午十点的阳光里！|欢迎点赞分享给身边的朋友", crf=16, preset="medium", threads=4)
        segments.append("_endcard_full.mp4"); durations.append(end_dur)
        total = sum(durations)
        ass_name = f"ten_am_notary_full_{tag}.ass"
        vid.write_ass(work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
                      title_banner="上午十点的公证处：\n一封奇特遗嘱", split_sentences=True, highlight_keywords=(), subtitle_pauses=sub_pauses)
        vid.concat_video(ff, work, segments, "_cat_full.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_full_audio.m4a", fp)
        out_mp4 = vid.finalize(ff, work, "_cat_full.mp4", f"ten_am_notary_full_movie_{tag}.mp4",
                               subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
                               fade_out=2.2, total=total, crf=18, preset="medium", threads=4, loudnorm=True, target_lufs=-15.0, film_finish=False)
        final_full = LOCAL_SERIES_DIR / f"ten_am_notary_full_movie_{tag}.mp4"
        shutil.copy2(out_mp4, final_full)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_full.name)
        print(f"FULL_MOVIE_DONE [{tag}]: {final_full} ({total:.2f}s, {final_full.stat().st_size/1024/1024:.2f} MB)", flush=True)
        # 同步上传完整微电影版到线上演播台独立剧集条目（slug=full_movie），打开演播台即可直接播放与下载
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", "/data/filmkit/films/ten_am_notary_full_movie"], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_full), f"memento/{pod}:/data/filmkit/films/ten_am_notary_full_movie/ten_am_notary_full_movie_final.mp4"], check=True)
        sync_full_py = f"""
import sys; sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
eps = s.list_episodes('{PROJ_ID}')
ep = next((e for e in eps if e['slug'] == 'full_movie'), None)
if not ep:
    ep = s.create_episode('{PROJ_ID}', title='完整微电影版（5分钟无分集 · 微信视频号合规版）', slug='full_movie', aspect='vertical', engine='external', subtitle_preset='cinema_sub', title_banner='上午十点的公证处：\\n一封奇特遗嘱')
if not s.list_shots(ep['id']):
    s.replace_episode_shots(ep['id'], [{{'shot_type': 'clip', 'duration': {total:.1f}, 'motion': 'none', 'cast': ['沈清岚','顾明轩','顾明珠','许安宁','周致远'], 'dialogue': '全片无分集完整微电影母版（{tag}）', 'subtitle': '上午十点的公证处：一封奇特遗嘱', 'prompt': 'Full 5-episode seamless micro-film ({tag})'}}])
sh = s.list_shots(ep['id'])[0]
s.add_shot_candidate(sh['id'], path='films/ten_am_notary_full_movie/ten_am_notary_full_movie_final.mp4', kind='clip', source='full_movie_{tag}')
s.close()
print('STUDIO_SYNCED_NOTARY_FULL_MOVIE:', ep['id'])
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_full_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_all_keyframes_to_pod()
    elif mode == "render_h3":
        boot_colab_and_launch_daemon(with_upscale=False)
    elif mode == "render_1080p":
        boot_colab_and_launch_daemon(with_upscale=True)
    elif mode == "master_1080p":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_episodes_and_full_movie(use_1080p=True, target_eps=eps, build_full=(eps is None))
    elif mode == "master_h3":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_episodes_and_full_movie(use_1080p=False, target_eps=eps, build_full=(eps is None))
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
