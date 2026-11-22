#!/usr/bin/env python3
"""《退休老妈回乡那晚，上市亲家连夜登门求签字》第 1～5 集（五集连播 · 第一季圆满收官）
MiniMax-H3 原生音画 + 真 SeedVR2 7B FP16 1080P 全流程连贯制片脚本。

连贯性与高效率核心升级：
1) 单夜 4 小时连续实时推进、全季仅锁定 3 个固定主场景（亲家餐厅 -> 老家雨夜院门 -> 老家暖灯堂屋），
   5 位核心角色零换装，每镜首帧均严格锚定角色定妆图 + 场景定景母版图，根治切镜跳景与变脸问题。
2) 启动 GPU 前通过 `stage` 预先将全季 5 集 40 张关键帧推送到 k3s-nas Pod，GPU 零空等。
3) 单次拉起 Colab GPU（自动兼容 Blackwell G4 RTX PRO 6000 96GB / H100 / A100），跳过 Drive OAuth，
   一次性安装 ComfyUI + MiniMax-H3 + SeedVR2 7B FP16：
   - 阶段一：连续渲染全部 40 镜 MiniMax-H3 576×1024 @ 24fps 原生音画（断点续传 + 自动重试）。
   - 显存清理：`client.free()` 卸载 H3 33B 权重。
   - 阶段二：连续渲染全部 40 镜真 SeedVR2 7B FP16 1080×1920 @ 24fps 超分（保真原生音轨）。
4) 40 镜真 1080P 全部落地后立刻在 `finally:` 调用 `runtime.unassign()` 关机停表（零 GPU 空转）。
5) 本机使用 `filmkit.video`（48kHz 抗爆音 + -15 LUFS + 14 字竖屏安全折行字幕 + 真实气口卡点 + 片尾追更卡）
   压制 5 部真 1080P 母版，生成质检抽检片段，并全量同步线上演播台（项目 2fb89b7632）。
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.serve import compute

SESSION_FILE = Path("/tmp/colab_h3_mom_returns_home_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
LOCAL_SERIES_DIR = ROOT / "films" / "mom_returns_home"
PROJ_ID = "2fb89b7632"

VOICE_LIN = (
    "natural realistic warm dignified 58-year-old mainland Chinese mother female voice, "
    "gentle calm grounded modern Mandarin turning quietly authoritative and steel-firm under disrespect, "
    "zero theatrical or costume-drama cadence"
)
VOICE_TING = (
    "natural realistic contemporary 31-year-old mainland Chinese urban female voice, "
    "crisp sharp slightly haughty modern Mandarin turning flustered and remorseful, "
    "zero theatrical cadence"
)
VOICE_MING = (
    "natural realistic contemporary 33-year-old mainland Chinese male voice, "
    "sincere earnest slightly hesitant modern Mandarin turning choked and resolute, "
    "zero theatrical cadence"
)
VOICE_DEHAI = (
    "natural realistic authoritative 59-year-old mainland Chinese private-enterprise boss male baritone voice, "
    "pompous booming Mandarin turning frantic breathless and deeply humbled, "
    "zero theatrical cadence"
)
VOICE_CHEN = (
    "natural realistic dignified 48-year-old mainland Chinese senior research institute director male voice, "
    "steady resonant crisp authoritative Mandarin full of genuine respect, "
    "zero theatrical cadence"
)

EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "episode_id": "0b1a01d3f4",
        "title": "第1集：庆功宴上被嫌寒酸，退休老妈连夜回老家",
        "title_banner": "退休老妈回乡那晚，\n上市亲家连夜登门求签字|第 1 集",
        "end_card": "第 1 集 完|专利突遭冻结，上市亲家连夜奔乡下！|关注追更 · 第 2 集",
        "shots": [
            {
                "idx": 1, "speaker": "赵婷", "length": 192, "seed": 7101,
                "line": "妈，明天我们海盛就要敲钟上市了！您穿这身地摊货端着旧盒子，明天可千万别去现场丢人现眼！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium shot inside a warm crystal-chandelier luxury Chinese villa dining room at dusk around a polished dark mahogany banquet table. "
                    "The camera pushes in subtly with sharp domestic tension. "
                    "Seated on the right side of the banquet table in her champagne-ivory silk blouse and tailored beige luxury blazer with pearl earrings, 31-year-old Zhao Ting (S1) reaches forward disdainfully to push a dark-red velvet jewelry box and plain dark-blue canvas tote bag back across the glossy mahogany tabletop toward off-camera left, her brows arched in cool snobbish contempt. "
                    f"Speaking in a {VOICE_TING}, haughty, sharp, and condescending, (S1) says: <d>[Chinese] 妈，明天我们海盛就要敲钟上市了！您穿这身地摊货端着旧盒子，明天可千万别去现场丢人现眼！</d>\n"
                    "overall_soundscape: Quiet opulent Chinese villa dining room acoustics, soft slide of a velvet box across polished mahogany wood and faint clink of porcelain tableware.\n"
                    "non_diegetic_music: Subtle restrained modern Chinese family drama piano tension underscore, very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "林秀兰", "length": 175, "seed": 7102,
                "line": "婷婷，盒子里是我存了一辈子的老玉镯，本来想庆功送你的。我不去现场，在家给你们做口热饭就行。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action over-the-shoulder (OTS) medium close-up inside the same warm crystal-chandelier luxury Chinese villa dining room at dusk. "
                    "The camera holds gently with empathetic intimacy. "
                    "Framed past the softly blurred beige-blazer shoulder of Zhao Ting (S2, strictly silent, facing away) on the far-right foreground edge, sharp focus rests on warm dignified 58-year-old Lin Xiulan (S1) seated on the left in her dark navy cotton-linen frog-button cardigan over an off-white silk blouse, neat low bun with subtle silver strands. Surprised and quietly hurt yet deeply composed, she rests her hand gently on the pushed-back dark-red velvet box beside her dark-blue canvas bag and speaks calmly toward right-front. "
                    f"Speaking in a {VOICE_LIN}, gentle, restrained, patient, and slightly hurt, (S1) says: <d>[Chinese] 婷婷，盒子里是我存了一辈子的老玉镯，本来想庆功送你的。我不去现场，在家给你们做口热饭就行。</d>\n"
                    "overall_soundscape: Warm quiet luxury dining room indoor acoustics, delicate rustle of cotton-linen sleeve resting gently on velvet box.\n"
                    "non_diegetic_music: Tender restrained cello and soft piano family drama underscore kept very quiet beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "赵德海", "length": 192, "seed": 7103,
                "line": "亲家母，话我直说。海盛如今市值三十亿，家里马上要请高级保姆，你退休金才三千多，还是回乡下老院自在。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action slightly low-angle medium shot inside the same warm crystal-chandelier luxury Chinese villa dining room at dusk. "
                    "The camera glides slightly inward accentuating his pompous superiority. "
                    "Seated comfortably at the head-right of the mahogany dining table in his dark navy pinstripe suit, burgundy tie, and gold half-frame glasses, 59-year-old Chairman Zhao Dehai (S1) lifts a porcelain teacup briefly, sets it down with a smug dismissive chuckle, and waves one hand casually off-camera left toward Lin Xiulan. "
                    f"Speaking in a {VOICE_DEHAI}, pompous, condescending, and smoothly dismissive, (S1) says: <d>[Chinese] 亲家母，话我直说。海盛如今市值三十亿，家里马上要请高级保姆，你退休金才三千多，还是回乡下老院自在。</d>\n"
                    "overall_soundscape: Quiet upscale Chinese villa dining room acoustics, crisp porcelain teacup clink onto saucer.\n"
                    "non_diegetic_music: Subtle cool modern urban family drama cello pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "周明远", "length": 175, "seed": 7104,
                "line": "爸、婷婷，妈帮咱们操持了三年家，今天还特意早起炖了汤，怎么能大晚上让妈回乡下呢？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium two-shot inside the same warm crystal-chandelier luxury Chinese villa dining room at dusk. "
                    "The camera holds with tense subtle handheld breathing. "
                    "In sharp center-left focus wearing his dark navy casual blazer over a light grey-blue button-down shirt, anxious 33-year-old son Zhou Mingyuan (S1) leans forward awkwardly across the mahogany dining table, gesturing earnestly off-camera right-front to plead with his wife and father-in-law. "
                    f"Speaking in a {VOICE_MING}, anxious, earnest, conflicted, and pleading, (S1) says: <d>[Chinese] 爸、婷婷，妈帮咱们操持了三年家，今天还特意早起炖了汤，怎么能大晚上让妈回乡下呢？</d> "
                    "Seated calmly on the far-left midground in her dark navy frog-button cardigan, 58-year-old Lin Xiulan (S2) keeps her lips strictly closed, quietly watching with composed dignity.\n"
                    "overall_soundscape: Tense quiet indoor Chinese dining room ambiance, subtle creak of wooden chair as he leans forward.\n"
                    "non_diegetic_music: Restrained tense modern family drama piano notes low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "赵婷", "length": 192, "seed": 7105,
                "line": "明远你闭嘴！这是五千块钱和今晚八点回老家的车票。妈，海盛能上市全靠我爸人脉，您拿钱回去享清福吧！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action over-the-shoulder (OTS) medium shot inside the same warm crystal-chandelier luxury Chinese villa dining room at dusk. "
                    "The camera tightens subtly with biting conflict. "
                    "Framed past the softly blurred dark-navy shoulder of Zhou Mingyuan (S2, strictly silent, facing away) at the left foreground edge, sharp focus locks onto 31-year-old Zhao Ting (S1) on the right in her champagne-ivory silk blouse and beige luxury blazer. She slaps a neat stack of red Chinese banknotes and a train ticket firmly onto the mahogany table and glares sharply toward off-camera left. "
                    f"Speaking in a {VOICE_TING}, sharp, impatient, cutting, and dismissively arrogant, (S1) says: <d>[Chinese] 明远你闭嘴！这是五千块钱和今晚八点回老家的车票。妈，海盛能上市全靠我爸人脉，您拿钱回去享清福吧！</d>\n"
                    "overall_soundscape: Crisp modern dining room indoor acoustics, sharp slap of paper cash and train ticket onto polished mahogany tabletop.\n"
                    "non_diegetic_music: Sharp tense modern family drama strings pulse kept cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "林秀兰", "length": 192, "seed": 7106,
                "line": "钱我不要。不过赵总，你海盛那份匿名核心专利授权，今晚十二点整就到期了，你确定不用我留下来？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action heroic tight medium close-up inside the same warm crystal-chandelier luxury Chinese villa dining room at dusk. "
                    "The camera pushes in slowly with unmistakable quiet gravitas. "
                    "Standing up gracefully on the left side of the mahogany table without touching the banknotes, 58-year-old Lin Xiulan (S1) in her dark navy frog-button cardigan gently tucks the dark-red velvet box back into her dark-blue canvas tote bag, lifts her serene sharp gaze off-camera right toward Zhao Dehai, her mild demeanor transforming into calm unshakable authority. "
                    f"Speaking in a {VOICE_LIN}, cool, unhurried, crystal-clear, and quietly steel-firm, (S1) says: <d>[Chinese] 钱我不要。不过赵总，你海盛那份匿名核心专利授权，今晚十二点整就到期了，你确定不用我留下来？</d>\n"
                    "overall_soundscape: Quiet luxurious dining room acoustics falling dead silent, subtle rustle of canvas tote bag lifted smoothly off the table.\n"
                    "non_diegetic_music: Deep resonant suspenseful cello note and cool minimalist piano chime rising quietly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "赵德海", "length": 175, "seed": 7107,
                "line": "哈哈，亲家母连专利都懂了？那位幕后林总工早就约好明早签续约，哪轮得上你操心！慢走不送！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium two-shot in the bright marble foyer doorway directly adjoining the warm luxury villa dining room. "
                    "The camera holds steadily as he waves dismissively. "
                    "Standing smugly by the open luxury villa front door in his dark navy pinstripe suit, burgundy tie, and gold half-frame glasses, 59-year-old Zhao Dehai (S1) laughs aloud mockingly and gestures dismissively outward toward off-camera left. "
                    f"Speaking in a {VOICE_DEHAI}, booming, amused, mocking, and arrogantly dismissive, (S1) says: <d>[Chinese] 哈哈，亲家母连专利都懂了？那位幕后林总工早就约好明早签续约，哪轮得上你操心！慢走不送！</d> "
                    "Standing half a step behind him on the right in her beige blazer, Zhao Ting (S2) crosses her arms with a cool smirk, keeping her lips strictly closed.\n"
                    "overall_soundscape: Bright marble villa foyer acoustics with natural subtle door-hall resonance.\n"
                    "non_diegetic_music: Light ironic urban family drama pizzicato strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "length": 192, "seed": 7108,
                "line": "好，既然赵总有把握，那这字我就不签了。喂，小陈，通知海盛法务——兰芯三号的续期授权，立刻中止！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action iconic finale medium close-up just outside the warm sunlit-gold villa entryway stepping into cool evening blue twilight mist. "
                    "The camera pushes in slowly toward her calm commanding eyes. "
                    "Holding her dark-blue canvas tote bag calmly on one arm, dignified 58-year-old Lin Xiulan (S1) in her dark navy frog-button cardigan pauses briefly in the twilight mist, wears a cool composed knowing smile, lifts her simple dark smartphone cleanly to her ear, and delivers a decisive command with understated chief-engineer authority. "
                    f"Speaking in a {VOICE_LIN}, calm, icy-clear, commanding, and utterly decisive, (S1) says: <d>[Chinese] 好，既然赵总有把握，那这字我就不签了。喂，小陈，通知海盛法务——兰芯三号的续期授权，立刻中止！</d>\n"
                    "overall_soundscape: Quiet evening residential courtyard twilight air, faint distant breeze, soft crisp click of phone screen.\n"
                    "non_diegetic_music: Sweeping dramatic modern drama orchestral piano and deep rising strings cliffhanger sting, kept cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "episode_id": "cc196e0745",
        "title": "第2集：专利突遭冻结，上市亲家冒雨堵在老院门前",
        "title_banner": "退休老妈回乡那晚，\n上市亲家连夜登门求签字|第 2 集",
        "end_card": "第 2 集 完|红本专利惊现堂屋，亲家当场懵了！|关注追更 · 第 3 集",
        "shots": [
            {
                "idx": 1, "speaker": "林秀兰", "length": 175, "seed": 7201,
                "line": "折腾三年，还是自家老院清净。明天起，总算能踏踏实实种我的花草了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action atmospheric medium tracking shot on the wet grey-stone porch of a quiet Chinese countryside grey-brick courtyard home at night (8:30 PM, light drizzle glistening on wet bluestones, warm amber wall lantern glowing overhead, potted chrysanthemums neatly lined by the weathered wooden parlor doors). "
                    "The camera glides smoothly alongside her onto the porch steps. "
                    "Carrying her dark-blue canvas tote bag on her right arm, serene 58-year-old Lin Xiulan (S1) in her dark navy cotton-linen frog-button cardigan over off-white silk blouse pauses on the right porch step beneath the warm amber lantern, lets out a peaceful relieved breath, and smiles softly looking around her beloved quiet courtyard. "
                    f"Speaking in a {VOICE_LIN}, peaceful, warm, relieved, and softly reflective, (S1) says: <d>[Chinese] 折腾三年，还是自家老院清净。明天起，总算能踏踏实实种我的花草了。</d>\n"
                    "overall_soundscape: Peaceful countryside rainy night ambiance, gentle rain droplets dripping softly from clay roof tiles onto wet stone.\n"
                    "non_diegetic_music: Warm nostalgic solo acoustic guitar and gentle Chinese erhu-tinged piano underscore very low beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "林秀兰", "length": 175, "seed": 7202,
                "line": "哟，这才刚过一个半小时，这么快就找上门了？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dramatic medium close-up on the exact same warm-lantern countryside courtyard porch at night. "
                    "The camera pushes in sharply as cold white luxury car headlights suddenly flare across the wet wooden courtyard gate off-camera left, sweeping bright beams across Lin Xiulan's calm face. "
                    "Standing poised on the right porch step in her dark navy frog-button cardigan holding her dark-blue canvas bag, 58-year-old Lin Xiulan (S1) turns her head calmly toward camera-left at the sudden screech of brakes and urgent knocking outside the courtyard gate, her eyes narrowing into an amused knowing smile. "
                    f"Speaking in a {VOICE_LIN}, calm, quietly amused, and knowingly composed, (S1) says: <d>[Chinese] 哟，这才刚过一个半小时，这么快就找上门了？</d>\n"
                    "overall_soundscape: Wet tires screeching to a sharp halt on rural stone lane outside, heavy luxury car doors slamming shut, urgent knocking at the wooden courtyard gate amid light rain.\n"
                    "non_diegetic_music: Tense rising modern thriller cello pulse kicking in quietly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "赵德海", "length": 192, "seed": 7203,
                "line": "亲家母！可算找到您了！法务说授权突遭冻结，银行已经发来撤资预警，这到底是怎么回事啊？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dynamic tracking medium shot inside the wet rainy countryside grey-brick courtyard at night with bright car headlights glowing behind the open wooden courtyard gate on the left. "
                    "The camera tracks rapidly with handheld urgency as he rushes in from left toward camera-right. "
                    "Bursting through the wooden gate into the glistening bluestone courtyard with rain-dampened shoulders on his dark navy pinstripe suit, disheveled hair, and crooked burgundy tie, frantic 59-year-old Zhao Dehai (S1) clutches a white gold-embossed patent authorization folder tightly in both hands, stumbling forward toward the lit porch off-camera right in sheer panic. "
                    f"Speaking in a {VOICE_DEHAI}, breathless, frantic, panicked, and shouting urgently, (S1) says: <d>[Chinese] 亲家母！可算找到您了！法务说授权突遭冻结，银行已经发来撤资预警，这到底是怎么回事啊？！</d>\n"
                    "overall_soundscape: Hurried splashing footsteps on wet bluestone courtyard, soft night rain drizzle, ragged panting breath.\n"
                    "non_diegetic_music: Urgent driving modern corporate-family thriller strings pulse kept cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "赵婷", "length": 192, "seed": 7204,
                "line": "妈！交易所刚刚电话通知，明早九点拿不到原始发明人亲笔签字，海盛直接取消上市资格，咱家三十亿全要打水漂了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action over-the-shoulder (OTS) medium shot across the wet night countryside courtyard. "
                    "The camera holds with tense handheld micro-motion. "
                    "Framed past the softly blurred dark-navy cardigan shoulder of Lin Xiulan (S2, strictly silent, facing away) on the right porch foreground, sharp focus locks onto pale terrified 31-year-old Zhao Ting (S1) standing in the damp courtyard on the left in her rain-speckled beige luxury blazer and champagne blouse, clutching her glowing smartphone tightly as she pleads up toward the porch in frantic dread. "
                    f"Speaking in a {VOICE_TING}, panicked, trembling, frantic, and desperate, (S1) says: <d>[Chinese] 妈！交易所刚刚电话通知，明早九点拿不到原始发明人亲笔签字，海盛直接取消上市资格，咱家三十亿全要打水漂了！</d>\n"
                    "overall_soundscape: Wet countryside courtyard night drizzle, faint rustle of damp silk blazer, crisp vocal urgency.\n"
                    "non_diegetic_music: Tense modern urban thriller pulsing strings and low bass drone low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "林秀兰", "length": 192, "seed": 7205,
                "line": "赵总，刚才在饭桌上你不是说，海盛上市全靠你的人脉，那位林总工明早会亲自给你签字吗？怎么跑我这乡下老院来了？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action heroic slightly low-angle medium close-up on the elevated stone porch of the grey-brick courtyard house under the warm amber wall lantern. "
                    "The camera pushes in slowly with serene unshakable stature. "
                    "Standing dry and composed under the tiled porch eaves on the right in her dark navy frog-button cardigan with her hands folded calmly in front of her, dignified 58-year-old Lin Xiulan (S1) looks coolly down toward camera-left at the rain-soaked in-laws with subtle razor-sharp irony. "
                    f"Speaking in a {VOICE_LIN}, calm, unhurried, sharply ironic, and dignified, (S1) says: <d>[Chinese] 赵总，刚才在饭桌上你不是说，海盛上市全靠你的人脉，那位林总工明早会亲自给你签字吗？怎么跑我这乡下老院来了？</d>\n"
                    "overall_soundscape: Gentle night rain dripping off tiled eaves onto courtyard stones, clear warm sheltered porch acoustics.\n"
                    "non_diegetic_music: Cool restrained modern drama piano chord and steady deep cello line beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "赵德海", "length": 192, "seed": 7206,
                "line": "专利局刚回函，那位匿名持有人留的紧急联络地址，竟然就是您这间青砖老院……亲家母，您老实告诉我，您是不是认识那位林总工？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action tight dramatic medium shot in the glistening wet countryside courtyard at night. "
                    "The camera pushes in tightly on his sweating stunned face. "
                    "Standing below the stone porch steps on the left in his damp dark navy pinstripe suit, gold half-frame glasses beaded with fine mist, 59-year-old Zhao Dehai (S1) grips the white gold-embossed authorization folder with trembling hands and stares desperately upward toward camera-right, sweat and light rain on his pale forehead. "
                    f"Speaking in a {VOICE_DEHAI}, stunned, trembling, breathless, and urgently pleading, (S1) says: <d>[Chinese] 专利局刚回函，那位匿名持有人留的紧急联络地址，竟然就是您这间青砖老院……亲家母，您老实告诉我，您是不是认识那位林总工？！</d>\n"
                    "overall_soundscape: Light night rain in quiet rural courtyard, trembling crinkle of paper folder.\n"
                    "non_diegetic_music: Rising suspenseful orchestral strings tremolo kept cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "周明远", "length": 175, "seed": 7207,
                "line": "妈！您一辈子在省城国营研究院当技术员，难道海盛赖以起家的兰芯三号核心配方，真的是您研发的？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dramatic medium two-shot in the glistening rainy countryside courtyard at night. "
                    "The camera glides subtly forward matching his stunned realization. "
                    "Stepping forward into center-left focus beneath a dark umbrella in his dark navy casual blazer over light grey-blue shirt, 33-year-old Zhou Mingyuan (S1) stares wide-eyed upward toward camera-right at his mother as everything suddenly clicks in stunned awe and shock. "
                    f"Speaking in a {VOICE_MING}, stunned, awestruck, and voice trembling with sudden realization, (S1) says: <d>[Chinese] 妈！您一辈子在省城国营研究院当技术员，难道海盛赖以起家的兰芯三号核心配方，真的是您研发的？！</d> "
                    "Standing frozen on the far-left background in her damp beige blazer, Zhao Ting (S2) stares in pale silent shock with her lips strictly closed.\n"
                    "overall_soundscape: Soft rain tapping on a dark umbrella fabric in the quiet brick courtyard.\n"
                    "non_diegetic_music: Dramatic swelling revelation piano and low strings chord kept quietly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "length": 192, "seed": 7208,
                "line": "别在雨里站着了。进屋吧，我让你们亲眼看看，你们瞧不上的三千块退休老太太，到底是谁！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action iconic finale medium close-up on the warm amber lantern-lit porch of the countryside grey-brick house at night. "
                    "The camera pushes in slowly with breathtaking quiet majesty. "
                    "Standing poised on the right porch step in her dark navy frog-button cardigan, dignified 58-year-old Lin Xiulan (S1) gazes steadily down toward camera-left with calm commanding grace, then reaches back gracefully to push open the warm glowing wooden parlor door behind her, inviting them inside. "
                    f"Speaking in a {VOICE_LIN}, calm, deeply dignified, quietly commanding, and full of unshakable self-respect, (S1) says: <d>[Chinese] 别在雨里站着了。进屋吧，我让你们亲眼看看，你们瞧不上的三千块退休老太太，到底是谁！</d>\n"
                    "overall_soundscape: Gentle night rain outside, rich creak of weathered wooden parlor door swinging smoothly open to reveal warm interior light.\n"
                    "non_diegetic_music: Grand emotional modern drama orchestral piano and soaring cello finale sting cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "episode_id": "804095bb79",
        "title": "第3集：老屋红本现身！亲家公死鸭子嘴硬当众翻脸",
        "title_banner": "退休老妈回乡那晚，\n上市亲家连夜登门求签字|第 3 集",
        "end_card": "第 3 集 完|省院领导亲临老屋，上市亲家彻底慌了！|关注追更 · 第 4 集",
        "shots": [
            {
                "idx": 1, "speaker": "赵德海", "length": 175, "seed": 7301,
                "line": "亲家母，不管那位林总工是您老领导还是老同事，只要您帮我牵个线把这字签了，我立刻给您补五十万酬劳！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium shot right inside the open wooden doorway threshold stepping from the rainy courtyard porch into the warm lamp-lit countryside parlor. "
                    "The camera tracks smoothly backward as he steps inside from left toward center-right. "
                    "Stepping across the wooden threshold in his rain-speckled dark navy pinstripe suit, burgundy tie, and gold half-frame glasses, 59-year-old Zhao Dehai (S1) holds out the white gold-embossed authorization folder with a forced anxious ingratiating grin, still clinging to wishful skepticism as he addresses Lin Xiulan off-camera right. "
                    f"Speaking in a {VOICE_DEHAI}, anxious, ingratiating, yet still slyly skeptical, (S1) says: <d>[Chinese] 亲家母，不管那位林总工是您老领导还是老同事，只要您帮我牵个线把这字签了，我立刻给您补五十万酬劳！</d>\n"
                    "overall_soundscape: Warm quiet wooden parlor room tone, leather dress shoes stepping inside off damp stone threshold.\n"
                    "non_diegetic_music: Subtle tense modern family drama low cello line very quiet beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "林秀兰", "length": 175, "seed": 7302,
                "line": "五十万？赵总，三年前我签免费独占授权时，图过你赵家一分钱吗？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium close-up inside the warm vintage tungsten-lit countryside parlor (dark wooden Eight-Immortals table, green-shaded brass desk lamp, ceramic teapot, cream plaster wall with neatly framed aged certificates and wooden wall clock). "
                    "The camera pushes in slowly with calm dignity. "
                    "Setting her dark-blue canvas tote bag gently down on the dark wooden table on the right, 58-year-old Lin Xiulan (S1) in her dark navy cotton-linen frog-button cardigan turns serenely toward camera-left with a quiet ironic half-smile and steady penetrating eyes. "
                    f"Speaking in a {VOICE_LIN}, calm, gently ironic, dignified, and piercing, (S1) says: <d>[Chinese] 五十万？赵总，三年前我签免费独占授权时，图过你赵家一分钱吗？</d>\n"
                    "overall_soundscape: Cozy quiet wooden parlor room tone, soft thud of canvas bag resting on aged mahogany wood.\n"
                    "non_diegetic_music: Minimalist warm-cool drama piano note low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林秀兰", "length": 192, "seed": 7303,
                "line": "睁开眼看清楚。发明人林秀兰，专利号国专零三八六——你要找的林总工，就站在你面前。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dramatic medium shot at the warm lamp-lit dark wooden Eight-Immortals table inside the countryside parlor. "
                    "The camera pushes in steadily with monumental gravitas. "
                    "Standing poised on the right side of the wooden table beside the glowing vintage green-shaded brass desk lamp, 58-year-old Lin Xiulan (S1) in her dark navy frog-button cardigan opens a dark-red gold-embossed national science award & original invention patent certificate smoothly and slides it firmly toward the center of the table, lifting her crisp commanding gaze toward camera-left. "
                    f"Speaking in a {VOICE_LIN}, calm, clear, authoritative, and powerfully resolute, (S1) says: <d>[Chinese] 睁开眼看清楚。发明人林秀兰，专利号国专零三八六——你要找的林总工，就站在你面前。</d>\n"
                    "overall_soundscape: Quiet parlor acoustics, crisp dignified slide of heavy hardcover red certificate across polished aged wood table.\n"
                    "non_diegetic_music: Deep resonant dramatic orchestral reveal chord and low strings swell cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "赵婷", "length": 192, "seed": 7304,
                "line": "这……这照片真的是妈？！国家重点实验室首席总工……妈，您怎么从来没跟我们说过？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action over-the-shoulder (OTS) medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera tightens rapidly capturing her jaw-dropping shock. "
                    "Framed past the softly blurred dark-navy cardigan shoulder of Lin Xiulan (S2, strictly silent, facing away) at the far-right foreground edge, razor-sharp focus locks onto 31-year-old Zhao Ting (S1) on the left in her damp beige luxury blazer and champagne blouse. Leaning over the open dark-red gold-embossed certificate on the wooden table, she goes dead pale, steps half a pace back lifting one trembling hand near her lips in sheer disbelief. "
                    f"Speaking in a {VOICE_TING}, stunned, breathless, trembling, and overwhelmed with disbelief, (S1) says: <d>[Chinese] 这……这照片真的是妈？！国家重点实验室首席总工……妈，您怎么从来没跟我们说过？！</d>\n"
                    "overall_soundscape: Quiet tense parlor room acoustics, soft gasp and scuff of heels backing away on tile floor.\n"
                    "non_diegetic_music: Sharp suspenseful modern family drama strings chord kept quietly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "周明远", "length": 175, "seed": 7305,
                "line": "爸走得早，妈把一辈子心血都给了实验室，退休后怕给咱们添压力，把奖状全锁箱底……我还傻傻跟着嫌妈寒酸！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action deeply emotional medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in tenderly on his glistening eyes. "
                    "Standing on the left-center of the aged wooden table in his dark navy casual blazer over light grey-blue shirt, 33-year-old Zhou Mingyuan (S1) gently cradles the open dark-red national award certificate in both trembling hands, his eyes reddening with deep remorse and filial heartbreak as he looks toward his mother off-camera right. "
                    f"Speaking in a {VOICE_MING}, choked with genuine guilt, heartfelt, and tearfully remorseful, (S1) says: <d>[Chinese] 爸走得早，妈把一辈子心血都给了实验室，退休后怕给咱们添压力，把奖状全锁箱底……我还傻傻跟着嫌妈寒酸！</d>\n"
                    "overall_soundscape: Quiet intimate parlor indoor acoustics, subtle tremor of pages held carefully in trembling hands.\n"
                    "non_diegetic_music: Poignant warm emotional cello and tender piano melody low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "赵德海", "length": 192, "seed": 7306,
                "line": "好！就算专利真是您的，那您也是明远的亲妈！海盛要是破产，明远和婷婷马上背一身债，这字您今天不签也得签！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action tense sharp medium shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in sharply as his expression turns cold and shamelessly bullying. "
                    "Standing on the left side of the dark wooden table in his dark navy pinstripe suit, burgundy tie, and gold half-frame glasses, 59-year-old Zhao Dehai (S1) slams his palm firmly down onto the white gold-embossed contract folder on the table, leaning forward with narrowed ruthless eyes toward camera-right to emotionally blackmail Lin Xiulan. "
                    f"Speaking in a {VOICE_DEHAI}, harsh, brazen, manipulative, and aggressively pressuring, (S1) says: <d>[Chinese] 好！就算专利真是您的，那您也是明远的亲妈！海盛要是破产，明远和婷婷马上背一身债，这字您今天不签也得签！</d>\n"
                    "overall_soundscape: Sharp slap of palm onto thick paper folder on aged mahogany table, tense quiet parlor acoustics.\n"
                    "non_diegetic_music: Dark tense corporate-family drama rhythmic low strings pulse cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "赵婷", "length": 175, "seed": 7307,
                "line": "明远，快劝劝妈！只要妈把这份永久无偿转让书签了，明天海盛照常上市，我立刻接妈回别墅住主卧！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium two-shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera holds with tense dramatic urgency. "
                    "In sharp left-center focus in her beige luxury blazer and champagne blouse, 31-year-old Zhao Ting (S1) hurriedly pushes the open white transfer contract slightly forward on the wooden table while tugging anxiously at Zhou Mingyuan's sleeve off-camera, trying urgently to sweet-talk and pressure the signing. "
                    f"Speaking in a {VOICE_TING}, urgent, wheedling, anxious, and calculating, (S1) says: <d>[Chinese] 明远，快劝劝妈！只要妈把这份永久无偿转让书签了，明天海盛照常上市，我立刻接妈回别墅住主卧！</d> "
                    "Standing grimly just behind her left shoulder in his dark navy suit, Zhao Dehai (S2) glares silently across the table with his lips strictly closed.\n"
                    "overall_soundscape: Quiet tense parlor indoor acoustics, crisp rustle of contract pages sliding on wooden tabletop.\n"
                    "non_diegetic_music: Tense modern drama strings tension underscore low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "length": 192, "seed": 7308,
                "line": "好一个永久无偿转让！赵德海，你这是求签字，还是趁火打劫？正好，我学生也快到了，让他来给你算算这笔账！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action iconic finale medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in powerfully as she turns ice-cold with righteous wrath. "
                    "Standing tall on the right side of the dark wooden table bathed in golden desk-lamp light in her dark navy frog-button cardigan, 58-year-old Lin Xiulan (S1) glances down at the white contract title, snaps the white folder firmly shut with one crisp decisive motion and pushes it back toward camera-left, lifting her piercing fearless eyes straight at Zhao Dehai. "
                    f"Speaking in a {VOICE_LIN}, icy-cold, stern, deeply righteous, and thunderously composed, (S1) says: <d>[Chinese] 好一个永久无偿转让！赵德海，你这是求签字，还是趁火打劫？正好，我学生也快到了，让他来给你算算这笔账！</d>\n"
                    "overall_soundscape: Crisp decisive snap of thick paper folder shutting on aged mahogany wood, sudden pin-drop tension in the quiet parlor.\n"
                    "non_diegetic_music: Dramatic climactic orchestral strings and low piano finale cliffhanger swell cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 4,
        "slug": "ep04",
        "episode_id": "83e78dee00",
        "title": "第4集：省研究院院长登门敬礼！势利亲家全线崩盘",
        "title_banner": "退休老妈回乡那晚，\n上市亲家连夜登门求签字|第 4 集",
        "end_card": "第 4 集 完|钢笔落在授权书上，老妈终极抉择！|关注追更 · 第 5 集大结局",
        "shots": [
            {
                "idx": 1, "speaker": "赵德海", "length": 192, "seed": 7401,
                "line": "您的学生？亲家母，别吓唬我了！我海盛背后站着省科工评审组，明天上市批文都盖好章了，你找谁来也没用！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action medium shot inside the exact same warm lamp-lit countryside parlor (wooden Eight-Immortals table, green-shaded brass lamp, framed awards on cream wall, open wooden doorway on far left). "
                    "The camera pushes in subtly highlighting his arrogant bluff. "
                    "Seated back smugly on the left side of the dark wooden table in his dark navy pinstripe suit and burgundy tie, 59-year-old Zhao Dehai (S1) scoffs arrogantly, removes his gold half-frame glasses briefly to gesture dismissively off-camera right at Lin Xiulan with cocky disbelief. "
                    f"Speaking in a {VOICE_DEHAI}, scoffing, arrogant, loud, and smugly bluffing, (S1) says: <d>[Chinese] 您的学生？亲家母，别吓唬我了！我海盛背后站着省科工评审组，明天上市批文都盖好章了，你找谁来也没用！</d>\n"
                    "overall_soundscape: Quiet warm wooden parlor acoustics, faint click of wooden chair creaking as he leans back smugly.\n"
                    "non_diegetic_music: Subtle taut modern drama cello bassline low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陈建国", "length": 192, "seed": 7402,
                "line": "赵德海！你好大的口气，谁告诉你海盛的上市合规批文已经通过了？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action heroic dramatic entrance medium shot at the weathered wooden doorway on the left side of the exact same warm lamp-lit countryside parlor. "
                    "The camera tracks smoothly backward with commanding institutional weight as he strides in from the dark wet porch into the warm light. "
                    "Pushing open the wooden parlor door firmly and striding inside carrying a crisp dark-blue official compliance dossier under one arm, dignified 48-year-old provincial research director Chen Jianguo (S1) in his neat dark charcoal executive stand-collar administrative jacket over a crisp white shirt and thin gunmetal eyeglasses fixes a razor-sharp thunderous glare straight toward Zhao Dehai. "
                    f"Speaking in a {VOICE_CHEN}, booming, stern, icy-sharp, and overwhelmingly authoritative, (S1) says: <d>[Chinese] 赵德海！你好大的口气，谁告诉你海盛的上市合规批文已经通过了？！</d>\n"
                    "overall_soundscape: Solid wooden parlor door opening decisively, firm steady leather footsteps crossing the floor into dead silence.\n"
                    "non_diegetic_music: Dramatic commanding modern thriller brass and low orchestral strings entrance sting cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "赵德海", "length": 175, "seed": 7403,
                "line": "陈、陈院长？！省重点评审组组长……您怎么大半夜亲自跑来这偏僻乡下了？！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action sharp reaction medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera jolts subtly inward capturing his sudden terror. "
                    "Shooting up out of his wooden chair on the left of the table as if struck by lightning, pale terrified 59-year-old Zhao Dehai (S1) in his dark navy pinstripe suit nearly fumbles his gold half-frame glasses in his trembling hand, staring wide-eyed toward the doorway with all color drained from his face. "
                    f"Speaking in a {VOICE_DEHAI}, stammering, horrified, breathless, and utterly panicked, (S1) says: <d>[Chinese] 陈、陈院长？！省重点评审组组长……您怎么大半夜亲自跑来这偏僻乡下了？！</d>\n"
                    "overall_soundscape: Wooden chair scraping sharply backward across the parlor floor, panicked breathless indoor room acoustics.\n"
                    "non_diegetic_music: Sharp tense modern drama strings hit and suspense drone low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "陈建国", "length": 192, "seed": 7404,
                "line": "林老师！您一个电话，我连夜带复核组赶过来了！当年要不是您手把手带我攻克合金难题，哪有省研究院今天！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action deeply respectful medium two-shot inside the exact same warm lamp-lit countryside parlor beside the dark wooden Eight-Immortals table. "
                    "The camera glides smoothly rightward framing both mentor and distinguished student in warm golden lamp glow. "
                    "Ignoring Zhao Dehai completely, distinguished 48-year-old Director Chen Jianguo (S1) in his dark charcoal executive jacket and gunmetal glasses steps cleanly up to the center-left of the table and executes a sincere, deeply respectful bow toward Lin Xiulan on the right, speaking with heartfelt reverence. "
                    f"Speaking in a {VOICE_CHEN}, deeply respectful, warm, sincere, and resonant with gratitude, (S1) says: <d>[Chinese] 林老师！您一个电话，我连夜带复核组赶过来了！当年要不是您手把手带我攻克合金难题，哪有省研究院今天！</d> "
                    "Standing serenely on the right beside the glowing green-shaded lamp in her dark navy frog-button cardigan, 58-year-old Lin Xiulan (S2) nods gently with calm gracious composure, keeping her lips strictly closed.\n"
                    "overall_soundscape: Quiet warm wooden parlor acoustics filled with stunned stillness.\n"
                    "non_diegetic_music: Noble uplifting Chinese drama cello and warm piano motif rising softly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "赵婷", "length": 192, "seed": 7405,
                "line": "陈、陈院长叫妈……林老师？！爸，刚才在饭桌上我把五千块拍在妈脸上赶她走，还说她穿地摊货丢人……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action tight dramatic close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in closely onto her collapsing expression. "
                    "Gripping the corner of the aged wooden table to keep her trembling legs steady, pale devastated 31-year-old Zhao Ting (S1) in her beige luxury blazer and champagne blouse stares wide-eyed toward camera-right, tears welling in sudden mortified terror and crushing shame as her earlier arrogance crashes down on her. "
                    f"Speaking in a {VOICE_TING}, trembling, choked, horrified, and overwhelmed by crushing shame, (S1) says: <d>[Chinese] 陈、陈院长叫妈……林老师？！爸，刚才在饭桌上我把五千块拍在妈脸上赶她走，还说她穿地摊货丢人……</d>\n"
                    "overall_soundscape: Quiet parlor indoor acoustics, quiet trembling breath and slight creak of table edge gripped tightly.\n"
                    "non_diegetic_music: Dramatic falling minor-key strings and low cello tension beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "陈建国", "length": 192, "seed": 7406,
                "line": "赵德海，你刚拿出的那份永久无偿转让书涉嫌恶意欺诈！只要林老师不同意续约，我立刻签发停牌核查令，倒查你三年账目！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action slightly low-angle authoritative medium shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in with unstoppable righteous authority. "
                    "Turning sharply toward camera-left to face Zhao Dehai, 48-year-old Director Chen Jianguo (S1) in his dark charcoal executive jacket and gunmetal eyeglasses raises the official dark-blue compliance dossier firmly in his right hand, eyes cold and unyielding as he delivers the regulatory hammer blow. "
                    f"Speaking in a {VOICE_CHEN}, stern, thunderous, crisp, and devastatingly official, (S1) says: <d>[Chinese] 赵德海，你刚拿出的那份永久无偿转让书涉嫌恶意欺诈！只要林老师不同意续约，我立刻签发停牌核查令，倒查你三年账目！</d>\n"
                    "overall_soundscape: Crisp resonant parlor indoor acoustics, sharp crisp snap of official blue compliance folder held up firmly.\n"
                    "non_diegetic_music: Sweeping dramatic modern justice thriller low strings and rhythmic pulse cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "赵德海", "length": 192, "seed": 7407,
                "line": "陈院长息怒！亲家母我错了！是我狗眼看人低、鬼迷心窍！海盛上下八百号工人还等着发工资，求您饶赵家这一次吧！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dramatic depth-layered medium two-shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera tilts subtly downward matching his complete collapse of pride. "
                    "On the left foreground beside the dark wooden table, broken 59-year-old Zhao Dehai (S1) in his crumpled dark navy pinstripe suit drops heavily onto one knee gripping the wooden table edge, bowing his grey-templed head deeply toward camera-right with tears of genuine panic and remorse spilling down his cheeks. "
                    f"Speaking in a {VOICE_DEHAI}, broken, tearful, deeply humbled, and desperately begging, (S1) says: <d>[Chinese] 陈院长息怒！亲家母我错了！是我狗眼看人低、鬼迷心窍！海盛上下八百号工人还等着发工资，求您饶赵家这一次吧！</d> "
                    "Standing pale and tearful right behind him on the far-left midground in her beige blazer, Zhao Ting (S2) covers her mouth in silent sobbing remorse with her lips strictly closed.\n"
                    "overall_soundscape: Quiet parlor indoor acoustics, heavy thud of knee dropping to stone floor and trembling hands gripping wooden table.\n"
                    "non_diegetic_music: Heavy emotional falling strings and somber cello collapse underscore cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "周明远", "length": 192, "seed": 7408,
                "line": "爸、婷婷，不用求妈了！从今天起，妈受的委屈我绝不答应。这字妈不想签就不签，海盛不上市，我也陪妈留在老院养老！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action heroic emotional finale medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in powerfully as the once-timid son finally finds his spine. "
                    "Stepping decisively forward to stand protectively in front of his mother's side on center-right in his dark navy casual blazer over light grey-blue shirt, 33-year-old Zhou Mingyuan (S1) squares his shoulders facing camera-left toward his in-laws, eyes shining red with fierce filial love and unwavering resolve. "
                    f"Speaking in a {VOICE_MING}, deeply emotional, choked yet steel-resolute, fierce, and fiercely protective, (S1) says: <d>[Chinese] 爸、婷婷，不用求妈了！从今天起，妈受的委屈我绝不答应。这字妈不想签就不签，海盛不上市，我也陪妈留在老院养老！</d>\n"
                    "overall_soundscape: Warm quiet parlor acoustics, decisive step forward on floor, powerful heartfelt vocal resonance.\n"
                    "non_diegetic_music: Stirring emotional Chinese family drama piano and soaring orchestral strings finale cliffhanger swell cleanly beneath his clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 5,
        "slug": "ep05",
        "episode_id": "9ce39fd638",
        "title": "第5集：大结局：老妈一笔定乾坤，亲家含泪学会尊重！",
        "title_banner": "退休老妈回乡那晚，\n上市亲家连夜登门求签字|第 5 集 大结局",
        "end_card": "第一季 圆满收官|致敬每一位默默付出的长辈！|点赞关注 · 期待第二季",
        "shots": [
            {
                "idx": 1, "speaker": "赵婷", "length": 192, "seed": 7501,
                "line": "妈……对不起！这三年您天不亮就起来给咱们做早饭，我还天天嫌您土、嫌您退休金低……我不是人，今天您打我骂我都行！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action deeply moving emotional medium close-up inside the exact same warm lamp-lit countryside parlor (aged dark wooden Eight-Immortals table, glowing green-shaded brass lamp, framed awards on wall). "
                    "The camera pushes in gently capturing raw sincere repentance. "
                    "Stepping forward on the left side of the wooden table in her beige luxury blazer and champagne blouse, 31-year-old Zhao Ting (S1) breaks down in genuine heartfelt tears, wiping her wet cheeks briefly before bowing her head deeply toward Lin Xiulan off-camera right in sincere humble apology. "
                    f"Speaking in a {VOICE_TING}, tearful, sincerely choking with remorse, deeply humbled, and heartfelt, (S1) says: <d>[Chinese] 妈……对不起！这三年您天不亮就起来给咱们做早饭，我还天天嫌您土、嫌您退休金低……我不是人，今天您打我骂我都行！</d>\n"
                    "overall_soundscape: Quiet warm wooden parlor acoustics, gentle sincere sniffle and quiet emotional stillness.\n"
                    "non_diegetic_music: Tender poignant modern Chinese family drama solo piano and soft cello underscore very low beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "赵德海", "length": 192, "seed": 7502,
                "line": "亲家母，那份混账协议我亲手撕了！这份按市价占股百分之三十的正规授权书，您看都不看也没关系，海盛倒闭我也认栽！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action dramatic medium shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera holds steady witnessing his genuine turnaround. "
                    "Standing humbled and red-faced with honest shame on the left of the dark wooden table in his dark navy pinstripe suit and gold half-frame glasses, 59-year-old Zhao Dehai (S1) cleanly tears the old unfair transfer sheets straight in half, sets the torn halves aside, and pushes a fresh formal blue-bound equity-licensing agreement respectfully across the table with both hands toward camera-right. "
                    f"Speaking in a {VOICE_DEHAI}, humbled, deeply ashamed, earnest, and genuinely repentant, (S1) says: <d>[Chinese] 亲家母，那份混账协议我亲手撕了！这份按市价占股百分之三十的正规授权书，您看都不看也没关系，海盛倒闭我也认栽！</d>\n"
                    "overall_soundscape: Crisp clear sound of thick paper sheets tearing cleanly in half, soft respectful slide of formal contract across aged wood.\n"
                    "non_diegetic_music: Warm reflective modern family drama cello and gentle piano transition beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林秀兰", "length": 192, "seed": 7503,
                "line": "海盛有八百个工人的饭碗，我不会拿普通人的生计出气。但我活了五十八岁，最看重的不是钱，是体面和尊重。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action deeply dignified medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in slowly bathing her in warm golden lamp light. "
                    "Standing gracefully on the right of the aged wooden table in her dark navy frog-button cardigan, 58-year-old Lin Xiulan (S1) opens the familiar dark-red velvet jewelry box resting on the table to reveal a luminous translucent jade bangle inside, then lifts her warm yet rock-steady eyes toward camera-left with noble elder wisdom and grace. "
                    f"Speaking in a {VOICE_LIN}, warm, deeply dignified, wise, steady, and full of quiet moral stature, (S1) says: <d>[Chinese] 海盛有八百个工人的饭碗，我不会拿普通人的生计出气。但我活了五十八岁，最看重的不是钱，是体面和尊重。</d>\n"
                    "overall_soundscape: Peaceful warm tungsten-lit parlor room acoustics, soft gentle click of velvet box clasp opening.\n"
                    "non_diegetic_music: Warm noble Chinese drama piano and lyrical strings melody softly rising beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "林秀兰", "length": 192, "seed": 7504,
                "line": "我可以签字，让海盛明早按时敲钟。但我有三个条件——第一，专利按合规估值入股，收益一半设立老技术工人互助基金！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action tight cinematic medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in smoothly with inspiring commanding presence. "
                    "Seated gracefully at the right side of the dark wooden table beneath the glowing brass desk lamp, 58-year-old Lin Xiulan (S1) in her dark navy frog-button cardigan smoothly uncaps a classic black-and-gold Hero fountain pen, holds the gold nib poised cleanly above the signature line of the formal agreement, and meets Zhao Dehai's eyes firmly off-camera left. "
                    f"Speaking in a {VOICE_LIN}, clear, firm, principled, and warmly authoritative, (S1) says: <d>[Chinese] 我可以签字，让海盛明早按时敲钟。但我有三个条件——第一，专利按合规估值入股，收益一半设立老技术工人互助基金！</d>\n"
                    "overall_soundscape: Crisp quiet parlor acoustics, subtle metallic click of vintage fountain pen cap unscrewing cleanly.\n"
                    "non_diegetic_music: Inspiring warm orchestral strings and resonant piano chords building gracefully beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "赵德海", "length": 175, "seed": 7505,
                "line": "我答应！百分之百答应！明天上市一成，我立刻把基金款打进监管账户，绝不拖延一分一秒！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action warm emotional medium two-shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera holds warmly as genuine relief and gratitude wash over the room. "
                    "On the left foreground in his dark navy pinstripe suit and gold half-frame glasses, deeply moved 59-year-old Zhao Dehai (S1) nods vigorously with glistening eyes and places one hand solemnly over his heart, pledging sincerely toward camera-right. "
                    f"Speaking in a {VOICE_DEHAI}, deeply grateful, ringing with sincere relief, and emphatically solemn, (S1) says: <d>[Chinese] 我答应！百分之百答应！明天上市一成，我立刻把基金款打进监管账户，绝不拖延一分一秒！</d> "
                    "Standing right beside him on the left midground in her beige blazer, Zhao Ting (S2) wipes away joyful relieved tears with a soft tissue, nodding gently with her lips strictly closed.\n"
                    "overall_soundscape: Warm cozy parlor acoustics with heartfelt vocal sincerity.\n"
                    "non_diegetic_music: Uplifting warm family reconciliation piano and strings softly glowing beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "林秀兰", "length": 192, "seed": 7506,
                "line": "第二，以后家里人人平等，谁也别拿钱衡量亲情；第三，我留在老院清净，周末你们带着热菜回来陪我吃顿饭就行。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action warm over-the-shoulder (OTS) medium close-up inside the exact same warm lamp-lit countryside parlor. "
                    "The camera glides subtly inward with luminous warmth. "
                    "Framed past the softly blurred beige-blazer shoulder of Zhao Ting (S2, strictly silent, facing away) at the far-left foreground edge, sharp focus rests on serene glowing 58-year-old Lin Xiulan (S1) on the right in her dark navy frog-button cardigan. Finishing her neat signature cleanly on the formal agreement with her black-and-gold fountain pen, she sets the pen down and gently slides both the signed agreement and the open dark-red velvet jade-bangle box across the wooden table with a warm forgiving smile. "
                    f"Speaking in a {VOICE_LIN}, gentle, warm, deeply wise, and tenderly forgiving, (S1) says: <d>[Chinese] 第二，以后家里人人平等，谁也别拿钱衡量亲情；第三，我留在老院清净，周末你们带着热菜回来陪我吃顿饭就行。</d>\n"
                    "overall_soundscape: Cozy parlor acoustics, soft crisp stroke of fountain pen signing paper followed by delicate click as pen rests on wood.\n"
                    "non_diegetic_music: Heartwarming golden family drama piano and warm sweeping strings cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "陈建国", "length": 192, "seed": 7507,
                "line": "太好了！正好省里的新一代国产大飞机材料项目刚立项，全体专家联名请林老师出山当首席顾问！您的退休生活才刚精彩呢！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action radiant triumphant medium shot inside the exact same warm lamp-lit countryside parlor. "
                    "The camera pushes in gently with pride and warmth. "
                    "Standing beaming beside the wooden table in his neat dark charcoal executive stand-collar jacket and gunmetal eyeglasses, 48-year-old Director Chen Jianguo (S1) steps forward smiling warmly and presents an official crimson-and-gold embossed appointment folder with both respectful hands toward camera-right. "
                    f"Speaking in a {VOICE_CHEN}, warm, beaming with genuine pride, energetic, and deeply respectful, (S1) says: <d>[Chinese] 太好了！正好省里的新一代国产大飞机材料项目刚立项，全体专家联名请林老师出山当首席顾问！您的退休生活才刚精彩呢！</d>\n"
                    "overall_soundscape: Warm joyful indoor parlor acoustics, crisp dignified presentation of hardcover red appointment folder.\n"
                    "non_diegetic_music: Bright inspiring orchestral theme with hopeful strings and crisp piano arpeggio cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林秀兰", "length": 192, "seed": 7508,
                "line": "人老了，不是没用了，是把最硬的底气都藏在了心里。走吧，明早去看看，咱们国产材料敲响上市钟！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    "integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ realistic family television drama, live-action grand heartwarming finale medium close-up stepping back out onto the warm amber lantern-lit porch of the countryside grey-brick courtyard house as the night rain has completely stopped and fresh clear starlit air glistens on the stone steps. "
                    "The camera glides slowly backward in a luminous celebratory arc. "
                    "Standing radiant in sharp center foreground focus in her dark navy frog-button cardigan cradling the crimson velvet gold-emblem chief-advisor appointment folder against her chest, dignified 58-year-old Lin Xiulan (S1) smiles brightly with timeless poise and pride, speaking warmly straight ahead into the clear peaceful night. "
                    f"Speaking in a {VOICE_LIN}, radiant, warm, deeply proud, uplifting, and full of timeless grace, (S1) says: <d>[Chinese] 人老了，不是没用了，是把最硬的底气都藏在了心里。走吧，明早去看看，咱们国产材料敲响上市钟！</d> "
                    "Standing united behind her in the softly lit courtyard and warm doorway glow (Zhou Mingyuan and Zhao Ting on the left, Zhao Dehai and Director Chen on the right), all four family members and colleague smile warmly and nod gently in silent admiration, keeping their lips strictly closed.\n"
                    "overall_soundscape: Clear peaceful after-rain countryside night air, gentle breeze rustling courtyard leaves, warm luminous vocal clarity.\n"
                    "non_diegetic_music: Grand heartwarming triumphant Chinese television drama full orchestral piano and soaring strings finale crescendo cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
]


def _find_keyframe(ep_num: int, idx: int) -> Path:
    cands = sorted(
        ARTIFACT_DIR.glob(f"mom_ep{ep_num:02d}_shot{idx:02d}*.jpg"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not cands:
        local_kf = LOCAL_SERIES_DIR / f"ep{ep_num:02d}" / "keyframes" / f"shot_{idx:02d}.jpg"
        if local_kf.is_file():
            return local_kf
        raise FileNotFoundError(f"Missing keyframe for ep{ep_num:02d} shot {idx:02d} in {ARTIFACT_DIR}")
    return cands[0]


def _kube_pod() -> tuple[str, str]:
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    return kube, pod


def stage_all_keyframes_to_pod():
    """启动 Colab GPU 前预先把 5 集 40 张关键帧 + 5 张角色图全部推送到 k3s-nas 并写入 Studio 分镜表。"""
    kube, pod = _kube_pod()
    print(f"[stage] Target pod: {pod}", flush=True)
    mkdir_dirs = ["/data/filmkit/films/mom_returns_home/assets"]
    for ep in EPISODES:
        base = f"/data/filmkit/films/mom_returns_home_{ep['slug']}"
        mkdir_dirs += [f"{base}/keyframes", f"{base}/clips_h3"]
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", *mkdir_dirs], check=True)

    # 同步 5 位核心角色定妆图
    char_defs = [
        ("林秀兰", "退休国家重点实验室首席总工 / 老妈", "58岁温婉端庄，藏青新中式盘扣开衫+米白真丝内搭，低盘发微带银丝", "char_lin_xiulan"),
        ("赵婷", "上市亲家女儿 / 儿媳", "31岁精致都市轻熟女，香槟米白修身真丝套裙+珍珠耳钉", "char_zhao_ting"),
        ("周明远", "林秀兰之子", "33岁斯文清瘦白领，深蓝休闲西装+浅灰蓝衬衫", "char_zhou_mingyuan"),
        ("赵德海", "海盛精密材料董事长 / 亲家公", "59岁民营企业家，深蓝暗纹西装+酒红领带+金边半框眼镜", "char_zhao_dehai"),
        ("陈建国", "省重点材料研究院院长 / 林老师学生", "48岁儒雅威严科研领导，深灰行政夹克+白衬衫+细黑框眼镜", "char_chen_jianguo"),
    ]
    char_payload = []
    for name, role, look, prefix in char_defs:
        cands = sorted(ARTIFACT_DIR.glob(f"{prefix}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
        rel_ref = ""
        if cands:
            local_dst = LOCAL_SERIES_DIR / "assets" / f"{prefix}.jpg"
            local_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(cands[0], local_dst)
            pod_dst = f"/data/filmkit/films/mom_returns_home/assets/{prefix}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(cands[0]), f"memento/{pod}:{pod_dst}"], check=True)
            rel_ref = f"films/mom_returns_home/assets/{prefix}.jpg"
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
            dst = f"/data/filmkit/films/mom_returns_home_{slug}/keyframes/shot_{idx:02d}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
            ep_shots_meta.append({
                "idx": idx,
                "speaker": s["speaker"],
                "line": s["line"],
                "prompt": s["prompt"],
                "duration": round(s["length"] / 24.0, 2),
                "kf_rel": f"films/mom_returns_home_{slug}/keyframes/shot_{idx:02d}.jpg",
            })
            count += 1
        studio_eps_payload.append({
            "episode_id": ep["episode_id"],
            "slug": slug,
            "title": ep["title"],
            "end_card": ep["end_card"],
            "shots": ep_shots_meta,
        })
        print(f"[stage] {slug}: uploaded 8 keyframes", flush=True)

    # 在 Studio DB 初始化角色与 5 集 40 镜记录
    init_meta = {"project_id": PROJ_ID, "characters": char_payload, "episodes": studio_eps_payload}
    tmp_meta = Path("/tmp/mom_studio_init.json")
    tmp_meta.write_text(json.dumps(init_meta, ensure_ascii=False), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_meta), f"memento/{pod}:/tmp/mom_studio_init.json"], check=True)
    init_py = r"""
import json, sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore

data = json.loads(Path('/tmp/mom_studio_init.json').read_text(encoding='utf-8'))
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
pid = data['project_id']
existing_chars = {c['name']: c for c in s.list_characters(pid)}
for c in data['characters']:
    if c['name'] not in existing_chars:
        s.create_character(pid, name=c['name'], role=c['role'], look=c['look'], reference_path=c['reference_path'])
for ep in data['episodes']:
    eid = ep['episode_id']
    if not s.list_shots(eid):
        shot_rows = []
        for sh in ep['shots']:
            shot_rows.append({
                'shot_type': 'image',
                'duration': sh['duration'],
                'motion': 'zoom_in',
                'cast': [sh['speaker']],
                'dialogue': f"{sh['speaker']}：{sh['line']}",
                'subtitle': f"{sh['speaker']}：{sh['line']}",
                'prompt': sh['prompt'],
            })
        s.replace_episode_shots(eid, shot_rows)
    for sh_row, sh_meta in zip(s.list_shots(eid), ep['shots']):
        s.add_shot_candidate(sh_row['id'], path=sh_meta['kf_rel'], kind='image', source='gemini_splus_anchor')
s.close()
print('STUDIO_STAGE_SYNCED: 5 episodes x 8 shots')
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], check=True)
    print(f"[stage] ALL {count} KEYFRAMES STAGED ON POD & SYNCED TO STUDIO.", flush=True)


def _build_env_and_blackwell_check_code() -> str:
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


def boot_colab_h3_and_seedvr2_once() -> dict:
    """单次拉起 Colab GPU（自动兼容 G4 Blackwell / H100 / A100），一次性装 MiniMax-H3 + SeedVR2 7B FP16。"""
    if SESSION_FILE.is_file():
        try:
            sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            req = urllib.request.Request(
                f"{sess['control_url']}/health",
                headers={"Authorization": f"Bearer {sess['control_token']}"},
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                if r.status == 200:
                    print(f"[reuse] Existing Colab GPU live: {sess['comfy_url']}", flush=True)
                    return sess
        except Exception:
            pass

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

        env = run_cell(0, _build_env_and_blackwell_check_code(), "FILMKIT_ENV:", 180.0)
        print(f"[colab] ENV: {env}", flush=True)
        if not env.get("has_gpu"):
            raise RuntimeError("AWAITING_GPU: Colab 当前为 CPU 运行时，请在 Chrome 中切换为 G4 / H100 / A100 GPU 后重试。")

        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            print(f"[colab] GPU arch {env.get('cap')} needs cu128 PyTorch (err={env.get('cuda_err')}); upgrading...", flush=True)
            extra_torch_fix = (
                "import subprocess\n"
                "subprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
            )

        print("[colab] Setup ComfyUI + MiniMax-H3 + SeedVR2 7B FP16 once for all 5 episodes (no Drive OAuth, no IndexTTS)...", flush=True)
        setup_code = extra_torch_fix + compute._build_setup_code(
            ["h3", "seedvr2_fp16"],
            use_gdrive_cache=False,
            gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
            with_indextts=False,
        )
        setup_info = run_cell(1, setup_code, "FILMKIT_SETUP:", 1500.0)
        print(
            f"[colab] SETUP: models={len(setup_info.get('models', []))}, elapsed={setup_info.get('elapsed_s')}s",
            flush=True,
        )

        token = secrets.token_urlsafe(24)
        ready = run_cell(2, compute._build_launch_code(token, with_indextts=False), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: comfy={ready['comfy_url']} gpu={ready['gpu']}", flush=True)
        return ready
    finally:
        mcp.close()


def shutdown_colab(sess: dict):
    try:
        req = urllib.request.Request(
            f"{sess['control_url']}/shutdown",
            data=b"{}",
            headers={"Authorization": f"Bearer {sess['control_token']}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"[colab] SHUTDOWN HTTP {r.status}: {r.read().decode()}", flush=True)
    except Exception as e:
        print(f"[colab] SHUTDOWN WARN: {e}", flush=True)


def run_pod_batch_render_1080p(sess: dict):
    """两阶段全量批跑 5 集 40 镜：
    阶段一：40 镜全部 MiniMax-H3 原生音画 (576×1024 @ 24fps)
    显存卸载：client.free()
    阶段二：40 镜全部真 SeedVR2 7B FP16 1080P 超分 (1080×1920 @ 24fps，保真原生音轨)
    """
    kube, pod = _kube_pod()
    print(f"[k8s] Stage-major 1080P batch rendering 5 episodes (40 shots) via pod {pod}", flush=True)

    manifest = {
        "comfy_url": sess["comfy_url"],
        "episodes": [
            {"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]}
            for ep in EPISODES
        ],
    }
    tmp_manifest = Path("/tmp/mom_ep01_05_1080p_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    pod_work = "/data/filmkit/films/_batch_mom_ep01_05"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_work], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    pod_script = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

manifest = json.loads(Path("/data/filmkit/films/_batch_mom_ep01_05/manifest.json").read_text(encoding="utf-8"))
host = manifest["comfy_url"]
client = ComfyClient(host, timeout=120)
ff = vid.find_ffmpeg(None)
fp = vid.find_ffprobe(ff)

for attempt in range(30):
    try:
        models, notes = graphs.resolve_all(client, {"engine": "h3", "upscale_model": "7b_fp16"}, with_upscale=True)
        print("RESOLVED_MODELS:", json.dumps(models, ensure_ascii=False), flush=True)
        break
    except Exception as e:
        print(f"WAIT_TUNNEL ({attempt+1}/30): {e}", flush=True)
        time.sleep(3)
else:
    raise RuntimeError("Tunnel/models failed to resolve in time")

cfg_h3 = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
cfg_sr = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab"}

total_shots = sum(len(ep["shots"]) for ep in manifest["episodes"])
t_batch = time.time()

print(f"=== STAGE 1: MiniMax-H3 Native Audio-Video ({total_shots} shots) ===", flush=True)
done_h3 = 0
for ep in manifest["episodes"]:
    slug = ep["slug"]
    ep_dir = Path(f"/data/filmkit/films/mom_returns_home_{slug}")
    clips_dir = ep_dir / "clips_h3"
    clips_dir.mkdir(parents=True, exist_ok=True)
    print(f"--- [H3] {slug.upper()} ---", flush=True)
    for s in ep["shots"]:
        idx = s["idx"]
        raw_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
        if raw_mp4.is_file() and raw_mp4.stat().st_size > 200_000 and vid.mp4_valid(raw_mp4, ff, fp):
            done_h3 += 1
            print(f"[H3 {slug} s{idx:02d}] SKIP already rendered ({raw_mp4.stat().st_size//1024} KB) [{done_h3}/{total_shots}]", flush=True)
            continue
        kf = ep_dir / "keyframes" / f"shot_{idx:02d}.jpg"
        assert kf.is_file(), f"Missing keyframe on pod: {kf}"
        last_err = None
        for retry in range(3):
            try:
                t0 = time.time()
                up = client.upload(kf)
                ff_name = up["name"] if isinstance(up, dict) else str(up)
                graph = graphs.h3_graph(cfg_h3, models, s["prompt"], s["seed"], s["length"], f"mom_{slug}_h3_s{idx:02d}", first_frame=ff_name)
                pid = client.submit(graph)
                print(f"[H3 {slug} s{idx:02d}] SUBMITTED pid={pid} len={s['length']}f (try {retry+1})", flush=True)
                entry = client.wait(pid, timeout=1800, on_tick=lambda el, sl=slug, i=idx: print(f"  [H3 {sl} s{i:02d}] {int(el)}s...", flush=True) if int(el) % 45 < 3 else None)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                if not outs:
                    raise RuntimeError(f"H3 {slug} shot {idx:02d} produced no video outputs")
                client.download(outs[0], raw_mp4)
                if not vid.mp4_valid(raw_mp4, ff, fp):
                    raise RuntimeError(f"H3 {slug} shot {idx:02d} downloaded mp4 invalid")
                done_h3 += 1
                print(f"[H3 {slug} s{idx:02d}] DONE {raw_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{done_h3}/{total_shots}]", flush=True)
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"[H3 {slug} s{idx:02d}] WARN retry {retry+1}: {e}", flush=True)
                time.sleep(6)
        if last_err is not None:
            raise last_err

print(f"=== STAGE 1 COMPLETE in {(time.time()-t_batch)/60:.1f} min. FREEING VRAM BEFORE SEEDVR2 7B FP16 ===", flush=True)
try:
    client.free()
except Exception as e:
    print(f"FREE WARN: {e}", flush=True)
time.sleep(4)

print(f"=== STAGE 2: SeedVR2 7B FP16 True 1080P ({total_shots} shots) ===", flush=True)
t_sr_all = time.time()
done_sr = 0
for ep in manifest["episodes"]:
    slug = ep["slug"]
    ep_dir = Path(f"/data/filmkit/films/mom_returns_home_{slug}")
    clips_dir = ep_dir / "clips_h3"
    print(f"--- [SR 1080P] {slug.upper()} ---", flush=True)
    for s in ep["shots"]:
        idx = s["idx"]
        raw_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
        sr_mp4 = clips_dir / f"shot_{idx:02d}_1080p_seedvr2.mp4"
        if sr_mp4.is_file() and sr_mp4.stat().st_size > 1_000_000 and vid.mp4_valid(sr_mp4, ff, fp):
            w, h = vid.probe_resolution(sr_mp4, ff, fp)
            if min(w, h) >= 1080:
                done_sr += 1
                print(f"[SR {slug} s{idx:02d}] SKIP already {w}x{h} ({sr_mp4.stat().st_size/1024/1024:.2f} MB) [{done_sr}/{total_shots}]", flush=True)
                continue
        last_err = None
        for retry in range(3):
            try:
                t0 = time.time()
                up = client.upload(raw_mp4)
                vid_name = up["name"] if isinstance(up, dict) else str(up)
                graph = graphs.seedvr2_graph(cfg_sr, models, vid_name, f"mom_{slug}_sr1080_s{idx:02d}")
                pid = client.submit(graph)
                print(f"[SR {slug} s{idx:02d}] SUBMITTED pid={pid} (try {retry+1})", flush=True)
                entry = client.wait(pid, timeout=2400, on_tick=lambda el, sl=slug, i=idx: print(f"  [SR {sl} s{i:02d}] {int(el)}s...", flush=True) if int(el) % 45 < 3 else None)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                if not outs:
                    raise RuntimeError(f"SeedVR2 {slug} shot {idx:02d} produced no video outputs")
                client.download(outs[0], sr_mp4)
                if not vid.mp4_valid(sr_mp4, ff, fp):
                    raise RuntimeError(f"SeedVR2 {slug} shot {idx:02d} downloaded mp4 invalid")
                w, h = vid.probe_resolution(sr_mp4, ff, fp)
                if min(w, h) < 1080:
                    raise RuntimeError(f"SeedVR2 {slug} shot {idx:02d} unexpected res {w}x{h} (expected 1080x1920)")
                done_sr += 1
                print(f"[SR {slug} s{idx:02d}] DONE {w}x{h} {sr_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{done_sr}/{total_shots}]", flush=True)
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"[SR {slug} s{idx:02d}] WARN retry {retry+1}: {e}", flush=True)
                time.sleep(6)
        if last_err is not None:
            raise last_err

print(f"ALL_5_EPISODES_40_SHOTS_1080P_DONE in {(time.time()-t_batch)/60:.1f} min (SR {(time.time()-t_sr_all)/60:.1f} min)", flush=True)
'''
    tmp_runner = Path("/tmp/mom_ep01_05_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)


def pull_master_and_sync_all(target_eps: list[int] | None = None):
    """纯本机 + k3s-nas 压制真 1080P 母版与同步线上演播台（零 Colab GPU 消耗）。"""
    kube, pod = _kube_pod()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    for ep in EPISODES:
        if target_eps and ep["num"] not in target_eps:
            continue
        slug = ep["slug"]
        ep_id = ep["episode_id"]
        local_out = LOCAL_SERIES_DIR / slug
        local_clips = local_out / "clips_1080p"
        local_clips.mkdir(parents=True, exist_ok=True)
        pod_ep_dir = f"/data/filmkit/films/mom_returns_home_{slug}"

        for s in ep["shots"]:
            idx = s["idx"]
            dst_local = local_clips / f"shot_{idx:02d}_1080p_seedvr2.mp4"
            if not (dst_local.is_file() and dst_local.stat().st_size > 1_000_000):
                src_pod = f"{pod_ep_dir}/clips_h3/shot_{idx:02d}_1080p_seedvr2.mp4"
                subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)

        work = local_out / "_work"
        work.mkdir(parents=True, exist_ok=True)
        segments: list[str] = []
        durations: list[float] = []
        sub_entries: list[tuple[float, float, str]] = []
        sub_pauses: list[list[float]] = []
        cur_t = 0.0

        for s in ep["shots"]:
            idx = s["idx"]
            src_mp4 = local_clips / f"shot_{idx:02d}_1080p_seedvr2.mp4"
            assert src_mp4.is_file(), f"Missing {src_mp4}"
            w, h = vid.probe_resolution(src_mp4, ff, fp)
            seg_name = f"seg_{idx:02d}.mp4"
            seg_path = work / seg_name
            vid.normalize_clip(ff, src_mp4, seg_path, 1080, 1920, 24, crf=16, preset="medium", threads=4)
            dur = vid.probe_duration(seg_path, ff, fp)
            segments.append(seg_name)
            durations.append(dur)

            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
            print(f"[{slug} seg {idx:02d}] src={w}x{h} dur={dur:.2f}s pauses={len(pauses)}", flush=True)
            cur_t += dur

        end_dur = 2.6 if ep["num"] == 5 else 2.4
        vid.make_end_card(
            ff, work, "_endcard.mp4",
            width=1080, height=1920, fps=24, duration=end_dur,
            text=ep["end_card"],
            crf=16, preset="medium", threads=4,
        )
        segments.append("_endcard.mp4")
        durations.append(end_dur)
        total = sum(durations)

        ass_name = f"mom_returns_home_{slug}.ass"
        vid.write_ass(
            work / ass_name,
            sub_entries,
            width=1080, height=1920,
            preset="cinema_sub",
            title_banner=ep["title_banner"],
            split_sentences=True,
            subtitle_pauses=sub_pauses,
        )
        sub_flt = vid.build_ass_filter(ass_name)
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat.mp4", f"mom_returns_home_{slug}_h3_1080p_final.mp4",
            subtitle_filter=sub_flt,
            native_audio=native_audio,
            native_volume=1.0,
            fade_out=2.0,
            total=total,
            crf=16,
            preset="medium",
            threads=4,
            loudnorm=True,
            target_lufs=-15.0,
            film_finish=False,
        )
        final_local = local_out / f"mom_returns_home_{slug}_h3_1080p_final.mp4"
        shutil.copy2(out_mp4, final_local)
        final_art = ARTIFACT_DIR / f"mom_returns_home_{slug}_h3_1080p_final.mp4"
        shutil.copy2(out_mp4, final_art)
        print(f"MASTER_1080P_DONE [{slug}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        # 切 3 段 540x960 QA 抽检片段供视觉与听觉双核验
        for qname, st_s, d_s in [
            (f"mom_{slug}_qa_open.mp4", 0.0, 14.5),
            (f"mom_{slug}_qa_mid.mp4", max(0.0, total * 0.44), 14.5),
            (f"mom_{slug}_qa_finale.mp4", max(0.0, total - 16.5), 16.5),
        ]:
            qpath = ARTIFACT_DIR / qname
            subprocess.run([
                ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
                "-t", f"{d_s:.2f}",
                "-vf", "scale=540:960:flags=lanczos",
                "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", str(qpath),
            ], check=True)

        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/mom_returns_home_{slug}_final.mp4"], check=True)
        sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{ep_id}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/mom_returns_home_{slug}/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_anchor')
    s.add_shot_candidate(sh['id'], path=f'films/mom_returns_home_{slug}/clips_h3/shot_{{idx:02d}}_1080p_seedvr2.mp4', kind='clip', source='comfy_h3+seedvr2:7b_fp16')
s.close()
print('STUDIO_SYNCED_{slug.upper()}:', len(shots))
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)

    print("ALL_MASTERED_AND_SYNCED_1080P", flush=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "stage":
        stage_all_keyframes_to_pod()
        return
    if mode == "master":
        target_eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        pull_master_and_sync_all(target_eps)
        return
    if mode != "render":
        stage_all_keyframes_to_pod()
    sess = boot_colab_h3_and_seedvr2_once()
    try:
        run_pod_batch_render_1080p(sess)
    finally:
        shutdown_colab(sess)
    pull_master_and_sync_all()


if __name__ == "__main__":
    main()
