#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第 5～9 集（五集连播 · 第一季大结局）
MiniMax-H3 原生音画剧情定稿版批量制作脚本（先成剧情、确认后再超分）。

极致省算力设计：
1) 启动 GPU 前即可通过 `--stage` 提前把全部 5 集 40 张关键帧推送到 k3s-nas。
2) 单次拉起 Colab GPU（首选 G4 RTX PRO 6000 96GB，备选 H100 80GB / A100），自动检测 Blackwell sm_120 PyTorch 兼容性，跳过 Google Drive OAuth 弹窗，只装 1 次环境、只下 1 次 MiniMax-H3 权重。
3) 通过 k3s-nas Pod 连续不间断出完第 5～9 集共 40 镜原生 576×1024 @ 24fps 音画（断点续传、单镜失败自动重试）。
4) 40 镜全部落盘到 k3s-nas 后，立刻在 `finally:` 调用 `runtime.unassign()` 关机停表（拉回本机与 FFmpeg 压制全程零 GPU 消耗）。
5) 本机统一调用升级版 `filmkit.video`（48kHz 抗爆音 + -15 LUFS + 竖屏折行片头 + 标点簇字幕 + 片尾追更卡）压制 5 部成片、切出质检片段，并同步到线上演播台第 5～9 集。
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

SESSION_FILE = Path("/tmp/colab_h3_ep05_09_session.json")
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
PROJ_ID = "fd08b3f1f8"

VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_ZHOU = "natural realistic mature 58-year-old mainland Chinese male executive voice, urgent crisp modern Mandarin, zero theatrical cadence"
VOICE_MATRIARCH = "natural realistic authoritative 66-year-old wealthy Shanghai Chinese matriarch female voice, sharp aristocratic commanding Mandarin, zero theatrical cadence"
VOICE_LU = "natural realistic supreme commanding 56-year-old Beijing Chinese billionaire patriarch male voice, deep resonant calm authoritative Mandarin, zero theatrical cadence"
VOICE_YUYAN = "natural realistic contemporary 25-year-old Beijing female voice, sweet slightly high-pitched spoiled modern Mandarin turning sharp and shrill under pressure, zero theatrical cadence"
VOICE_SHEN = "natural realistic contemporary 28-year-old Beijing aristocratic male baritone voice, calm magnetic low warm-yet-commanding modern Mandarin, zero theatrical cadence"

EPISODES = [
    {
        "num": 5,
        "slug": "ep05",
        "episode_id": "a22918788b",
        "title_banner": "离婚当天，前夫公司\n最大收购方竟然是我|第 5 集",
        "end_card": "第 5 集 完|京城陆家百亿认亲宴，假千金迎面撞枪口！|关注追更 · 第 6 集",
        "shots": [
            {
                "idx": 1, "speaker": "顾老太太", "length": 175, "seed": 6501,
                "line": "陆老爷子……这都是误会！晚晚是我们顾家明媒正娶的媳妇，刚才是承泽糊涂闹别扭……",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action medium shot inside a soaring sunlit white-marble Shanghai Lujiazui corporate skyscraper lobby. "
                    f"The camera pushes in slowly with dramatic tension. "
                    f"Standing center-right in her dark plum-black Chinese couture jacket with emerald jade brooch and earrings, 66-year-old Matriarch Gu (S1) looks pale and shaken, tightening both hands around her gold-topped rosewood cane while forcing a stiff nervous conciliatory smile off-camera left-front. "
                    f"Speaking in a {VOICE_MATRIARCH}, flustered, suddenly conciliatory, and anxious, (S1) says: <d>[Chinese] 陆老爷子……这都是误会！晚晚是我们顾家明媒正娶的媳妇，刚才是承泽糊涂闹别扭……</d> "
                    f"Two softly blurred dark-suited corporate lawyers behind her keep their heads bowed and lips strictly closed.\n"
                    "overall_soundscape: Spacious sunlit marble corporate lobby acoustics, quiet shift of shoes on polished stone.\n"
                    "non_diegetic_music: Subtle tense modern urban family drama cello underscore, very low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陆震庭", "length": 192, "seed": 6502,
                "line": "误会？刚才你拿假鉴定骂我女儿是野丫头的时候，怎么不说误会？传我指令，京沪两地全面封杀顾氏！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action slightly low-angle commanding medium two-shot inside a soaring sunlit white-marble Shanghai skyscraper lobby. "
                    f"The camera pushes in steadily with overwhelming executive authority. "
                    f"In sharp foreground focus on center-left, imposing 56-year-old Beijing billionaire patriarch Lu Zhenting (S1) in his draped midnight-black cashmere overcoat over a bespoke charcoal three-piece suit narrows his piercing eyes off-camera right-front, gesturing firmly once with his raised right hand as he delivers a ruthless blacklist order. "
                    f"Speaking in a {VOICE_LU}, ice-cold, resonant, furious, and overwhelmingly commanding, (S1) says: <d>[Chinese] 误会？刚才你拿假鉴定骂我女儿是野丫头的时候，怎么不说误会？传我指令，京沪两地全面封杀顾氏！</d> "
                    f"Standing serenely half a step behind his shoulder on the right midground, radiant 26-year-old Lin Wan (S2) keeps her lips strictly closed with poised cool stillness.\n"
                    "overall_soundscape: Grand glass-and-marble corporate lobby acoustics with crisp authoritative vocal resonance.\n"
                    "non_diegetic_music: Sweeping dramatic modern corporate thriller low strings and brass pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "顾承泽", "length": 192, "seed": 6503,
                "line": "爸……不，陆董！晚晚！我真的知道错了！律师团我马上解散，求你们给顾家留条活路吧！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a sunlit white-marble Shanghai corporate skyscraper lobby. "
                    f"The camera holds with tense subtle handheld micro-motion. "
                    f"Framed past the softly blurred black cashmere shoulder and silver-templed head of Chairman Lu Zhenting (S2, strictly silent, facing away) on the far-left foreground edge, razor-sharp focus locks onto pale panicked 29-year-old Gu Chengze (S1) leaning forward desperately with furrowed brows and pleading wide eyes, raising both hands in an urgent begging gesture. "
                    f"Speaking in a {VOICE_GU}, frantic, trembling, breathless, and desperately pleading, (S1) says: <d>[Chinese] 爸……不，陆董！晚晚！我真的知道错了！律师团我马上解散，求你们给顾家留条活路吧！</d>\n"
                    "overall_soundscape: Bright airy marble skyscraper lobby acoustics with subtle natural indoor reverb.\n"
                    "non_diegetic_music: Tense modern urban drama strings tension underscore low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "林晚", "length": 192, "seed": 6504,
                "line": "顾承泽，别叫我爸。顾氏已被华晟全资接管，你们名下所有抵押资产，法院半小时后上门查封。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium close-up inside a sunlit ivory-marble Shanghai skyscraper lobby. "
                    f"The camera pushes in smoothly with composed aristocratic power. "
                    f"Framed past the softly blurred dark charcoal suit shoulder of Gu Chengze (S2, strictly silent, facing away) at the far-right foreground edge, razor-sharp focus locks onto breathtaking 26-year-old Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck. Keeping her chin poised and gaze ice-cold and unmoved, she delivers the final verdict calmly. "
                    f"Speaking in a {VOICE_LIN}, icy, calm, detached, and decisively merciless, (S1) says: <d>[Chinese] 顾承泽，别叫我爸。顾氏已被华晟全资接管，你们名下所有抵押资产，法院半小时后上门查封。</d>\n"
                    "overall_soundscape: Clean sunlit marble corporate lobby room tone with crisp clear natural vocal acoustics.\n"
                    "non_diegetic_music: Sleek restrained modern luxury drama piano and low cello note beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "周董", "length": 192, "seed": 6505,
                "line": "顾老太太，警方刚来电！苏晴在机场因涉嫌职务侵占八千万被拦下了，把顾总也全供出来了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tracking medium shot inside a soaring sunlit white-marble Shanghai corporate skyscraper lobby. "
                    f"The camera glides slightly backward matching his brisk urgent step forward. "
                    f"Striding forward into sharp center focus in his navy tailored suit, grey silk tie, and rimless glasses, senior executive Director Zhou (S1) lowers his sleek black smartphone away from his ear with a grave urgent expression reporting off-camera front-left. "
                    f"Speaking in a {VOICE_ZHOU}, grave, urgent, crisp, and shocked, (S1) says: <d>[Chinese] 顾老太太，警方刚来电！苏晴在机场因涉嫌职务侵占八千万被拦下了，把顾总也全供出来了！</d> "
                    f"Softly blurred dark-suited lawyers walking away in the background stay strictly silent.\n"
                    "overall_soundscape: Grand marble lobby acoustics, brisk dress-shoe footsteps slowing on polished stone floor.\n"
                    "non_diegetic_music: Sharp corporate crime thriller strings stab and urgent pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "顾老太太", "length": 192, "seed": 6506,
                "line": "逆子！你不仅逼走了陆家真千金，还为了个狐狸精掏空公司……顾家百年基业全毁在你手里了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered dramatic medium two-shot inside a sunlit white-marble Shanghai skyscraper lobby. "
                    f"The camera pushes in subtly with tragic intensity. "
                    f"In sharp left-center foreground focus, devastated 66-year-old Matriarch Gu (S1) in her dark plum-black Chinese couture jacket and emerald jade brooch leans heavily on her rosewood cane while pointing furiously toward Gu Chengze, her face twisted in rage and collapse. "
                    f"Speaking in a {VOICE_MATRIARCH}, heartbroken, trembling with fury, and bitterly despairing, (S1) says: <d>[Chinese] 逆子！你不仅逼走了陆家真千金，还为了个狐狸精掏空公司……顾家百年基业全毁在你手里了！</d> "
                    f"Standing frozen on the right midground, pale shattered Gu Chengze (S2) stares downward in stunned silent ruin with lips strictly closed.\n"
                    "overall_soundscape: Spacious quiet marble skyscraper lobby acoustics, faint tremor of a wooden cane tip on stone.\n"
                    "non_diegetic_music: Dramatic falling minor-key strings and low cello collapse underscore beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "陆震庭", "length": 192, "seed": 6507,
                "line": "晚晚，这三年委屈你了。跟爸回京城，今晚陆家百亿认亲宴，我要让全京圈都知道你回来了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action sunlit tracking medium two-shot stepping smoothly outside the towering open glass doors of a Shanghai Lujiazui skyscraper into golden afternoon sunshine with gleaming black Hongqi L5 sedans parked curbside behind them. "
                    f"The camera glides backward smoothly matching their poised stride. "
                    f"Walking protectively on the left in his draped midnight-black cashmere overcoat over a charcoal three-piece suit, imposing 56-year-old Lu Zhenting (S1) turns warmly toward Lin Wan with deep proud fatherly tenderness. "
                    f"Speaking in a {VOICE_LU}, warm, deeply affectionate, yet grandly authoritative and proud, (S1) says: <d>[Chinese] 晚晚，这三年委屈你了。跟爸回京城，今晚陆家百亿认亲宴，我要让全京圈都知道你回来了！</d> "
                    f"Walking gracefully beside him on the right in her tailored black silk blazer and ivory turtleneck, radiant 26-year-old Lin Wan (S2) looks warmly back toward her father with a gentle poised smile, keeping her lips strictly closed.\n"
                    "overall_soundscape: Bright open sunlit Lujiazui plaza ambiance, crisp measured footsteps on marble and sunlit stone terrace.\n"
                    "non_diegetic_music: Warm majestic triumphant modern luxury drama piano and soaring strings theme cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林晚", "length": 192, "seed": 6508,
                "line": "谢谢爸。不过听说京城陆家还有位替我占了二十六年位置的假千金？正好，今晚一并清算！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic finale medium close-up outside a sunlit Shanghai Lujiazui glass skyscraper plaza in luminous golden-hour afternoon sunshine. "
                    f"The camera pushes in slowly with magnetic queenly charisma. "
                    f"Pausing gracefully beside the open rear door of a gleaming black luxury flagship sedan with her hand resting lightly near the glossy door frame, radiant 26-year-old Lin Wan (S1) in her black silk blazer and ivory turtleneck smiles warmly at first, then narrows her eyes slightly into a breathtaking, razor-sharp, confident smirk. "
                    f"Speaking in a {VOICE_LIN}, warm at first then cool, razor-sharp, and deliciously confident, (S1) says: <d>[Chinese] 谢谢爸。不过听说京城陆家还有位替我占了二十六年位置的假千金？正好，今晚一并清算！</d> "
                    f"The softly blurred white-gloved chauffeur behind her remains completely motionless and silent.\n"
                    "overall_soundscape: Luminous open Shanghai plaza daylight acoustics, gentle afternoon breeze, crisp vocal clarity.\n"
                    "non_diegetic_music: Dramatic climactic modern luxury urban drama orchestral piano and strings finale cliffhanger swell cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 6,
        "slug": "ep06",
        "episode_id": "a338e75cef",
        "title_banner": "离婚当天，前夫公司\n最大收购方竟然是我|第 6 集",
        "end_card": "第 6 集 完|假千金阴谋曝光，当年调包真相揭晓！|关注追更 · 第 7 集",
        "shots": [
            {
                "idx": 1, "speaker": "林晚", "length": 192, "seed": 6601,
                "line": "京城陆家百亿认亲宴，好大的排场。让我看看，占了我二十六年位置的妹妹准备了什么见面礼？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic tracking medium shot inside an opulent warm-gold crystal chandelier Beijing grand banquet hall filled with softly blurred tuxedoed guests. "
                    f"The camera glides smoothly backward matching her regal entrance. "
                    f"Stepping gracefully forward in her midnight-black velvet off-shoulder evening gown with champagne-gold trim and emerald drop earrings, breathtaking 26-year-old Lin Wan (S1) glances off-camera right-front with effortless queenly poise and a cool amused aristocratic smile. "
                    f"Speaking in a {VOICE_LIN}, calm, poised, subtly amused, and effortlessly regal, (S1) says: <d>[Chinese] 京城陆家百亿认亲宴，好大的排场。让我看看，占了我二十六年位置的妹妹准备了什么见面礼？</d>\n"
                    "overall_soundscape: Opulent grand ballroom acoustics, distant hushed champagne glasses clinking and soft aristocratic chatter.\n"
                    "non_diegetic_music: Sleek luxurious modern Beijing high-society strings and waltz-tinged cello pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陆语嫣", "length": 192, "seed": 6602,
                "line": "姐姐可算回来了！来，妹妹敬你一杯……哎呀！姐姐你推我干什么，这酒全洒在你高定裙子上了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dynamic medium two-shot inside an opulent warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera tracks subtly with sharp dramatic energy. "
                    f"On the left foreground, 25-year-old fake heiress Lu Yuyan (S1) in her strapless champagne-gold satin gown feigns an exaggerated stumble forward while deliberately tilting her red-wine glass toward Lin Wan, putting on a theatrical fake-startled gasp. "
                    f"Speaking in a {VOICE_YUYAN}, syrupy-sweet at first then suddenly shrill and melodramatically accusing, (S1) says: <d>[Chinese] 姐姐可算回来了！来，妹妹敬你一杯……哎呀！姐姐你推我干什么，这酒全洒在你高定裙子上了！</d> "
                    f"On the right midground, poised Lin Wan (S2) in her black velvet off-shoulder gown glides calmly half a step back dodging the spilled wine cleanly, keeping her lips strictly closed with icy contempt.\n"
                    "overall_soundscape: Grand banquet hall acoustics, faint startled gasps from blurred guests nearby and soft splash of wine hitting carpet.\n"
                    "non_diegetic_music: Crisp scheming society drama pizzicato strings and tension pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "陆语嫣", "length": 192, "seed": 6603,
                "line": "各位长辈评评理，她在沪城刚被前夫赶出家门，进门就这么容不下我，以后陆家哪还有安宁日子！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action medium close-up inside a warm-gold crystal chandelier Beijing grand banquet hall with softly blurred whispering guests behind. "
                    f"The camera pushes in tightly on her theatrical victim act. "
                    f"Clutching her chest delicately in her strapless champagne-gold satin gown and diamond jewelry, 25-year-old Lu Yuyan (S1) lets crocodile tears glisten in her eyes as she turns appealing pitifully toward the crowd off-camera. "
                    f"Speaking in a {VOICE_YUYAN}, tearful, trembling, manipulative, and playing the aggrieved victim, (S1) says: <d>[Chinese] 各位长辈评评理，她在沪城刚被前夫赶出家门，进门就这么容不下我，以后陆家哪还有安宁日子！</d>\n"
                    "overall_soundscape: Grand banquet hall room acoustics with faint hushed murmurs from onlookers in the background.\n"
                    "non_diegetic_music: Subtle tense high-society melodrama strings underscore low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "林晚", "length": 192, "seed": 6604,
                "line": "陆语嫣，演技不错，可惜泼错了人。睁大眼睛看清楚，这是爸刚签完的陆氏集团百分之五十一继承股权书！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in smoothly with cool triumphant power. "
                    f"Framed past the softly blurred bare shoulder and champagne-gold satin gown of Lu Yuyan (S2, strictly silent, facing away) on the left foreground, razor-sharp focus locks onto radiant 26-year-old Lin Wan (S1) in her black velvet off-shoulder gown raising a sleek dark-gold embossed legal portfolio folder cleanly in front of her with an icy knowing micro-smile. "
                    f"Speaking in a {VOICE_LIN}, cool, sharp, mocking, and devastatingly composed, (S1) says: <d>[Chinese] 陆语嫣，演技不错，可惜泼错了人。睁大眼睛看清楚，这是爸刚签完的陆氏集团百分之五十一继承股权书！</d>\n"
                    "overall_soundscape: Grand banquet hall acoustics suddenly falling into stunned silence, crisp rustle of luxury leather folder.\n"
                    "non_diegetic_music: Sleek cool corporate reversal piano and low cello sting cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "陆震庭", "length": 192, "seed": 6605,
                "line": "够了！大厅高清监控就在头顶，谁先伸脚绊人、谁故意泼酒，需不需要我当着全京圈的面循环播放？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action slightly low-angle heroic medium shot inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in with booming patriarchal pressure. "
                    f"Standing tall in his bespoke formal black three-piece evening suit, imposing 56-year-old Chairman Lu Zhenting (S1) glares down off-camera left-front with thunderous cold fury, pointing decisively upward toward the ceiling security camera above. "
                    f"Speaking in a {VOICE_LU}, thunderous, stern, cold, and overwhelmingly authoritative, (S1) says: <d>[Chinese] 够了！大厅高清监控就在头顶，谁先伸脚绊人、谁故意泼酒，需不需要我当着全京圈的面循环播放？</d>\n"
                    "overall_soundscape: Grand marble-and-gold banquet hall acoustics with deep resonant authoritative voice echo.\n"
                    "non_diegetic_music: Dramatic deep orchestral bass swell and tense low strings beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "沈砚舟", "length": 192, "seed": 6606,
                "line": "不用麻烦陆伯父，监控我已经投到大屏上了。陆语嫣，当着我的面欺负陆家真千金，谁给你的胆子？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic tracking medium shot inside a warm-gold crystal chandelier Beijing grand banquet hall with a glowing ballroom screen blurred behind. "
                    f"The camera glides backward smoothly matching his commanding calm stride. "
                    f"Striding forward with effortless supreme Beijing aristocratic poise, handsome 28-year-old Shen Yanzhou (S1) in his rimless titanium glasses, midnight-black formal suit, and platinum tie pin lowers his sleek smartphone cleanly while fixing a razor-cold cutting gaze off-camera right-front. "
                    f"Speaking in a {VOICE_SHEN}, calm, cool, cutting, and deeply authoritative, (S1) says: <d>[Chinese] 不用麻烦陆伯父，监控我已经投到大屏上了。陆语嫣，当着我的面欺负陆家真千金，谁给你的胆子？</d>\n"
                    "overall_soundscape: Grand banquet hall acoustics, steady measured footsteps and hushed awed murmurs from blurred guests parting.\n"
                    "non_diegetic_music: Majestic sleek modern billionaire drama piano and deep cello entrance theme cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "陆语嫣", "length": 192, "seed": 6607,
                "line": "砚舟哥……你怎么帮着外人说话？明明陪在你身边长大、跟沈家有婚约的人一直是我啊！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera holds with tense emotional tremor. "
                    f"Framed past the softly blurred midnight-black suit shoulder of Shen Yanzhou (S2, strictly silent, facing away) on the far-left foreground edge, sharp focus locks onto pale panicked 25-year-old Lu Yuyan (S1) in her strapless champagne-gold gown stepping forward desperately with trembling outstretched hand and eyes brimming with panic and disbelief. "
                    f"Speaking in a {VOICE_YUYAN}, panicked, pleading, trembling, and desperately clinging, (S1) says: <d>[Chinese] 砚舟哥……你怎么帮着外人说话？明明陪在你身边长大、跟沈家有婚约的人一直是我啊！</d>\n"
                    "overall_soundscape: Quiet tense grand banquet hall room acoustics.\n"
                    "non_diegetic_music: Suspenseful emotional urban drama strings low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "沈砚舟", "length": 192, "seed": 6608,
                "line": "二十六年前沈陆两家定的是亲生女儿的娃娃亲。林晚，重新认识一下，我是你名正言顺的未婚夫沈砚舟！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic finale medium two-shot inside a glowing warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in gently with high-voltage romantic grandeur. "
                    f"On the left-center, handsome 28-year-old Shen Yanzhou (S1) in his rimless titanium glasses and midnight-black formal suit inclines slightly toward Lin Wan with deep magnetic devotion and a warm poised aristocratic micro-smile. "
                    f"Speaking in a {VOICE_SHEN}, deep, warm, magnetic, and unequivocally devoted, (S1) says: <d>[Chinese] 二十六年前沈陆两家定的是亲生女儿的娃娃亲。林晚，重新认识一下，我是你名正言顺的未婚夫沈砚舟！</d> "
                    f"Facing him on the right-center in her black velvet off-shoulder evening gown and emerald earrings, radiant 26-year-old Lin Wan (S2) meets his gaze with calm poised intrigue, keeping her lips strictly closed.\n"
                    "overall_soundscape: Grand hushed glittering ballroom ambiance with crisp intimate vocal clarity.\n"
                    "non_diegetic_music: Sweeping romantic high-society drama piano and warm cello climax theme cleanly beneath his Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 7,
        "slug": "ep07",
        "episode_id": "9b1acbe9f3",
        "title_banner": "离婚当天，前夫公司\n最大收购方竟然是我|第 7 集",
        "end_card": "第 7 集 完|明早九点百亿竞标会，终极反杀开启！|关注追更 · 第 8 集",
        "shots": [
            {
                "idx": 1, "speaker": "陆语嫣", "length": 192, "seed": 6701,
                "line": "未婚夫？沈砚舟你疯了吗！她林晚是刚在沪城离完婚的二手货，凭什么抢走我二十六年的人生！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight dramatic medium close-up inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in sharply with raw volatile intensity. "
                    f"Completely dropping all sweet pretense in her champagne-gold satin gown, 25-year-old Lu Yuyan (S1) points venomously off-camera right-front with tears of jealous fury blazing in her eyes as she shouts hysterically. "
                    f"Speaking in a {VOICE_YUYAN}, unhinged, shrill, venomous, and exploding with jealous rage, (S1) says: <d>[Chinese] 未婚夫？沈砚舟你疯了吗！她林晚是刚在沪城离完婚的二手货，凭什么抢走我二十六年的人生！</d>\n"
                    "overall_soundscape: Grand banquet hall acoustics echoing with shocked gasps from blurred guests.\n"
                    "non_diegetic_music: Sharp tense dramatic thriller strings ostinato low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陆震庭", "length": 192, "seed": 6702,
                "line": "住口！这是警方刚审出的旧案供词！二十六年前根本不是抱错，是你亲妈买通护士蓄意把我女儿调包！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dramatic low-angle medium shot inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in forcefully with thunderous outrage. "
                    f"Standing tall in his formal charcoal three-piece suit, furious 56-year-old Chairman Lu Zhenting (S1) raises a thick unmarked manila dossier folder sharply in his left hand while roaring off-camera left-front in devastating patriarchal wrath. "
                    f"Speaking in a {VOICE_LU}, thunderous, booming, outraged, and devastatingly commanding, (S1) says: <d>[Chinese] 住口！这是警方刚审出的旧案供词！二十六年前根本不是抱错，是你亲妈买通护士蓄意把我女儿调包！</d>\n"
                    "overall_soundscape: Grand ballroom acoustics vibrating with authoritative voice and crisp slap of heavy paper dossier.\n"
                    "non_diegetic_music: Explosive dramatic orchestral bass and strings revelation hit cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "陆震庭", "length": 192, "seed": 6703,
                "line": "从今晚起，你不再姓陆！你名下所有别墅豪车和副卡全部冻结，保安，把这个冒牌货给我请出去！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered dramatic medium two-shot inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera holds steady with stern imperial authority. "
                    f"In sharp left foreground focus, Chairman Lu Zhenting (S1) in his bespoke black suit points decisively toward the ballroom exit with ruthless finality. "
                    f"Speaking in a {VOICE_LU}, ice-cold, absolute, resolute, and merciless, (S1) says: <d>[Chinese] 从今晚起，你不再姓陆！你名下所有别墅豪车和副卡全部冻结，保安，把这个冒牌货给我请出去！</d> "
                    f"On the right midground, pale horrified Lu Yuyan (S2) in her champagne-gold satin gown freezes in speechless shock keeping strictly silent as two blurred black-suited guards stride toward her from behind.\n"
                    "overall_soundscape: Grand banquet hall acoustics, heavy steady footsteps of security guards approaching on marble floor.\n"
                    "non_diegetic_music: Driving solemn corporate drama percussion and low cello pulse beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "沈砚舟", "length": 192, "seed": 6704,
                "line": "走之前别急着喊冤。你上个月联合境外空壳账户做空陆氏医药板块的转账记录，经侦已经立案了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action sharp medium close-up inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in slowly with icy intellectual pressure. "
                    f"Calmly adjusting his crisp white sleeve cuff in his midnight-black suit, rimless titanium glasses, and platinum tie pin, 28-year-old Shen Yanzhou (S1) fixes a razor-cold piercing gaze off-camera left-front delivering a fatal legal blow. "
                    f"Speaking in a {VOICE_SHEN}, ice-cold, effortless, razor-sharp, and devastatingly calm, (S1) says: <d>[Chinese] 走之前别急着喊冤。你上个月联合境外空壳账户做空陆氏医药板块的转账记录，经侦已经立案了。</d>\n"
                    "overall_soundscape: Quiet crystal-clear luxury ballroom acoustics with refined vocal clarity.\n"
                    "non_diegetic_music: Cool restrained legal thriller piano and low string tension note beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "林晚", "length": 175, "seed": 6705,
                "line": "陆语嫣，占了不属于自己的位置二十六年，该吐出来的，一分都少不了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action luminous medium close-up inside a warm-gold crystal chandelier Beijing grand banquet hall. "
                    f"The camera pushes in smoothly with effortless queenly poise. "
                    f"Chin poised high in her black velvet off-shoulder evening gown with champagne-gold trim and emerald drop earrings, breathtaking 26-year-old Lin Wan (S1) looks off-camera left-front with serene merciless detachment and a cool subtle micro-smile. "
                    f"Speaking in a {VOICE_LIN}, serene, icy, unhurried, and mercilessly final, (S1) says: <d>[Chinese] 陆语嫣，占了不属于自己的位置二十六年，该吐出来的，一分都少不了。</d>\n"
                    "overall_soundscape: Clean warm luxury banquet hall acoustics with crystal-clear Mandarin voice.\n"
                    "non_diegetic_music: Elegant chilling low cello and delicate piano motif low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "陆语嫣", "length": 192, "seed": 6706,
                "line": "哈哈哈哈！林晚你别得意！我昨晚已经把陆氏明早百亿竞标的绝密底价，全都交给顾承泽和海外财团了！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dramatic medium close-up inside a warm-gold crystal chandelier Beijing grand banquet hall with two blurred dark-suited guards standing behind her shoulders. "
                    f"The camera holds tight with unsettling dramatic energy. "
                    f"With disheveled strands of dark hair across her cheek in her champagne-gold satin gown, cornered 25-year-old Lu Yuyan (S1) tilts her head back letting out a manic bitter laugh, glaring recklessly off-camera right-front. "
                    f"Speaking in a {VOICE_YUYAN}, manic, bitterly laughing, reckless, and vindictively crazed, (S1) says: <d>[Chinese] 哈哈哈哈！林晚你别得意！我昨晚已经把陆氏明早百亿竞标的绝密底价，全都交给顾承泽和海外财团了！</d> "
                    f"The blurred guards behind her remain completely silent.\n"
                    "overall_soundscape: Grand banquet hall acoustics with sharp manic laughter cutting through stunned silence.\n"
                    "non_diegetic_music: Sudden suspenseful corporate thriller brass and strings shock pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "沈砚舟", "length": 192, "seed": 6707,
                "line": "明早九点的生物医药百亿招标，如果底价真被泄密，对方精准压价，陆氏前期三十亿投入就全打水漂了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium two-shot inside a quiet dark-walnut private lounge beside tall arched night windows overlooking Beijing city lights. "
                    f"The camera pushes in subtly with focused tactical urgency. "
                    f"On the left-center, 28-year-old Shen Yanzhou (S1) in his rimless glasses and midnight-black suit leans slightly toward Lin Wan with grave sharp strategic concern. "
                    f"Speaking in a {VOICE_SHEN}, low, focused, grave, and tactically urgent, (S1) says: <d>[Chinese] 明早九点的生物医药百亿招标，如果底价真被泄密，对方精准压价，陆氏前期三十亿投入就全打水漂了。</d> "
                    f"Facing him on the right-center in her black velvet off-shoulder gown, poised Lin Wan (S2) listens with fearless serene stillness, keeping her lips strictly closed.\n"
                    "overall_soundscape: Quiet intimate wood-paneled luxury lounge room acoustics.\n"
                    "non_diegetic_music: Subtle ticking modern corporate thriller synth-strings pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林晚", "length": 192, "seed": 6708,
                "line": "底价？巧了，书房里那份标书，是我进门前特意留给内鬼的诱饵。明早九点，咱们去竞标会收网！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic over-the-shoulder (OTS) finale medium close-up inside a warm amber-lit dark walnut private lounge. "
                    f"The camera pushes in slowly with brilliant mastermind aura. "
                    f"Framed past the softly blurred midnight-black suit shoulder of Shen Yanzhou (S2, strictly silent, facing away) at the far-left foreground edge, razor-sharp focus locks onto breathtaking 26-year-old Lin Wan (S1) in her black velvet off-shoulder evening gown smiling with icy, razor-sharp, mastermind confidence straight across at him. "
                    f"Speaking in a {VOICE_LIN}, calm, brilliantly amused, sharp, and triumphantly strategic, (S1) says: <d>[Chinese] 底价？巧了，书房里那份标书，是我进门前特意留给内鬼的诱饵。明早九点，咱们去竞标会收网！</d>\n"
                    "overall_soundscape: Quiet warm private lounge acoustics with crisp clear natural vocal resonance.\n"
                    "non_diegetic_music: Exciting climactic corporate mastermind cello and piano finale sting cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 8,
        "slug": "ep08",
        "episode_id": "57a0727da2",
        "title_banner": "离婚当天，前夫公司\n最大收购方竟然是我|第 8 集",
        "end_card": "第 8 集 完|大结局将至，百亿女王迎来巅峰荣耀！|关注追更 · 第 9 集",
        "shots": [
            {
                "idx": 1, "speaker": "顾承泽", "length": 192, "seed": 6801,
                "line": "林晚，没想到吧？海外瑞丰财团出价九十九亿九千万，比你们陆氏底价刚好低一百万，今天我要拉陆氏陪葬！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium two-shot inside a sleek sunlit modern Beijing corporate bidding summit hall. "
                    f"The camera holds with tense corporate thriller energy. "
                    f"In sharp left-center foreground focus, 29-year-old Gu Chengze (S1) in his dark charcoal suit rises leaning forward over the bidding table raising a round bidding paddle with manic arrogant vindictive triumph, glaring maliciously off-camera right-front. "
                    f"Speaking in a {VOICE_GU}, loud, smug, manic, and vindictively triumphant, (S1) says: <d>[Chinese] 林晚，没想到吧？海外瑞丰财团出价九十九亿九千万，比你们陆氏底价刚好低一百万，今天我要拉陆氏陪葬！</d> "
                    f"Seated slightly behind him on the right midground in her champagne-ivory tweed blazer, Lu Yuyan (S2) smirks spitefully with her lips strictly closed.\n"
                    "overall_soundscape: Large modern corporate conference auditorium acoustics, faint startled buzz from seated delegates.\n"
                    "non_diegetic_music: Tense modern financial thriller driving strings pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陆语嫣", "length": 192, "seed": 6802,
                "line": "姐姐，现在全京城都看着呢！失去了这个百亿项目，你刚拿到手的陆氏股权明天就得跌成废纸！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium two-shot inside a sleek sunlit modern Beijing corporate bidding summit hall. "
                    f"The camera pushes in subtly. "
                    f"In sharp right-center foreground focus, 25-year-old Lu Yuyan (S1) in her daytime champagne-ivory tailored tweed blazer tilts her chin up with a smug, venomous gloating smirk glaring off-camera left-front. "
                    f"Speaking in a {VOICE_YUYAN}, smug, mocking, venomous, and gleefully taunting, (S1) says: <d>[Chinese] 姐姐，现在全京城都看着呢！失去了这个百亿项目，你刚拿到手的陆氏股权明天就得跌成废纸！</d> "
                    f"Standing softly blurred on the left midground beside her, Gu Chengze (S2) keeps his lips strictly closed with proud arrogant satisfaction.\n"
                    "overall_soundscape: Spacious modern Beijing corporate summit hall acoustics.\n"
                    "non_diegetic_music: Subtle tense corporate confrontation strings underscore low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林晚", "length": 192, "seed": 6803,
                "line": "两位演完了吗？恭喜你们，花二十亿保证金，成功买下了一份昨晚我亲手改过的过期废标方案！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic slightly low-angle medium shot on the main stage of a sleek modern Beijing corporate bidding summit hall. "
                    f"The camera pushes in smoothly with supreme queenly power. "
                    f"Standing effortlessly behind a dark-glass podium with a chrome gooseneck microphone in her tailored black silk blazer and ivory turtleneck, radiant 26-year-old Lin Wan (S1) rests one poised hand lightly on the podium edge and smiles with devastating calm amused brilliance looking out across the hall. "
                    f"Speaking in a {VOICE_LIN}, calm, amused, crisp, and devastatingly triumphant, (S1) says: <d>[Chinese] 两位演完了吗？恭喜你们，花二十亿保证金，成功买下了一份昨晚我亲手改过的过期废标方案！</d>\n"
                    "overall_soundscape: Crisp modern corporate summit hall microphone-amplified room acoustics, sudden shocked hush across the auditorium.\n"
                    "non_diegetic_music: Electrifying modern corporate reversal piano and soaring strings rise cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "周董", "length": 192, "seed": 6804,
                "line": "各位评委请看大屏！该医药园区全部核心专利已由华晟资本与沈氏财团独家全资买断，其余报价全部自动失效！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action crisp executive medium shot on a modern Beijing corporate bidding summit stage in front of a glowing blurred blue-and-gold screen. "
                    f"The camera holds clean and steady. "
                    f"Standing tall in his tailored navy suit, grey silk tie, and rimless glasses, senior executive Director Zhou (S1) gestures crisply with an open palm toward off-camera front-left, delivering the knockout corporate announcement with brisk authority. "
                    f"Speaking in a {VOICE_ZHOU}, crisp, triumphant, clear, and decisive, (S1) says: <d>[Chinese] 各位评委请看大屏！该医药园区全部核心专利已由华晟资本与沈氏财团独家全资买断，其余报价全部自动失效！</d>\n"
                    "overall_soundscape: Clean corporate auditorium acoustics with sudden murmurs of astonishment from the seated bidding committee.\n"
                    "non_diegetic_music: Triumphant modern business thriller brass and rhythmic strings pulse cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "顾承泽", "length": 192, "seed": 6805,
                "line": "不可能！这绝对不可能！我的二十亿过桥资金全压进保证金了，违约的话我要坐穿牢底的！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight dramatic medium close-up inside a sunlit modern Beijing corporate bidding summit hall with blurred shocked audience staring behind. "
                    f"The camera pushes in tightly with raw panic. "
                    f"Gripping the dark edge of the bidding desk with trembling hands, ghostly pale 29-year-old Gu Chengze (S1) in his dark charcoal suit stares wide-eyed in utter horror and total breakdown off-camera toward the main stage. "
                    f"Speaking in a {VOICE_GU}, horrified, frantic, cracking with sheer panic and despair, (S1) says: <d>[Chinese] 不可能！这绝对不可能！我的二十亿过桥资金全压进保证金了，违约的话我要坐穿牢底的！</d>\n"
                    "overall_soundscape: Bright corporate auditorium acoustics, tense murmurs from onlookers behind.\n"
                    "non_diegetic_music: Dramatic falling thriller strings and deep bass tension pulse low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "沈砚舟", "length": 192, "seed": 6806,
                "line": "放心，牢底你们本来就要坐穿。窃取商业机密加职务侵占八千万，经侦同志已经在门外候着二位了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action sharp medium shot inside a grand marble-paneled Beijing corporate bidding summit hall. "
                    f"The camera pushes in calmly with supreme cold authority. "
                    f"Standing effortlessly with one hand in his trouser pocket in his tailored midnight-black suit, rimless titanium glasses, and platinum tie pin, 28-year-old Shen Yanzhou (S1) delivers the final legal blow looking coldly off-camera left-front. "
                    f"Speaking in a {VOICE_SHEN}, ice-cold, calm, unhurried, and devastatingly final, (S1) says: <d>[Chinese] 放心，牢底你们本来就要坐穿。窃取商业机密加职务侵占八千万，经侦同志已经在门外候着二位了。</d>\n"
                    "overall_soundscape: Clean marble corporate summit hall acoustics, distant double doors opening crisply.\n"
                    "non_diegetic_music: Sleek decisive modern thriller low cello and piano chord cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "陆语嫣", "length": 192, "seed": 6807,
                "line": "不要抓我！放开我！顾承泽你这个废物，是你骗我说万无一失的！爸，陆震庭你救救我啊！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dramatic tracking medium two-shot in the bright marble aisle of a Beijing corporate bidding summit hall as uniformed officers and plainclothes economic-crime detectives escort them toward the exit. "
                    f"The camera tracks smoothly with raw dramatic momentum. "
                    f"In sharp left foreground focus, disheveled tearful 25-year-old Lu Yuyan (S1) in her champagne-ivory tweed blazer twists back frantically shouting in hysterical terror and breakdown. "
                    f"Speaking in a {VOICE_YUYAN}, hysterical, sobbing, frantic, and screaming in utter collapse, (S1) says: <d>[Chinese] 不要抓我！放开我！顾承泽你这个废物，是你骗我说万无一失的！爸，陆震庭你救救我啊！</d> "
                    f"Walking right beside her in the midground escorted by officers, completely crushed pale Gu Chengze (S2) walks forward head bowed in stunned ruin, keeping his lips strictly closed.\n"
                    "overall_soundscape: Bustling marble conference hall aisle acoustics, brisk footsteps, hushed stunned crowd murmurs.\n"
                    "non_diegetic_music: Intense dramatic retribution strings climax low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林晚", "length": 175, "seed": 6808,
                "line": "欠我的三年青春，和欠陆家二十六年的公道，今天总算全部连本带利讨回来了。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic finale medium close-up two-shot on a sunlit modern Beijing corporate summit stage with softly blurred applauding attendees behind. "
                    f"The camera pushes in slowly with serene radiant majesty. "
                    f"In sharp center-left foreground focus, breathtaking 26-year-old Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck gazes calmly forward with deep serene relief and a luminous triumphant queenly smile. "
                    f"Speaking in a {VOICE_LIN}, calm, warm, deeply cathartic, and serenely triumphant, (S1) says: <d>[Chinese] 欠我的三年青春，和欠陆家二十六年的公道，今天总算全部连本带利讨回来了。</d> "
                    f"Standing half a step behind her on the right in soft midground bokeh, Chairman Lu Zhenting (S2) looks toward his daughter with proud loving emotion, keeping his lips strictly closed.\n"
                    "overall_soundscape: Warm gentle distant applause fading softly inside the bright conference hall, crisp vocal clarity.\n"
                    "non_diegetic_music: Sweeping cathartic uplifting orchestral piano and warm strings finale swell cleanly beneath her clear Mandarin dialogue."
                ),
            },
        ],
    },
    {
        "num": 9,
        "slug": "ep09",
        "episode_id": "7f438b6e51",
        "title_banner": "离婚当天，前夫公司\n最大收购方竟然是我|第 9 集大结局",
        "end_card": "第一季 完|百亿女王涅槃归来，感谢一路追更！|点赞收藏 · 敬请期待第二季",
        "shots": [
            {
                "idx": 1, "speaker": "周董", "length": 192, "seed": 6901,
                "line": "林董，陆氏与华晟百亿合并案今日正式敲钟生效，顾氏原有研发团队也已全员留任，全网热搜第一！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action luminous golden-hour sunset medium shot on a luxury Beijing CBD rooftop sky-garden terrace surrounded by white roses and glowing sunset skyscrapers. "
                    f"The camera holds warmly with gentle celebratory grace. "
                    f"Standing in warm golden sunset light in his navy bespoke suit, rimless glasses, and silver-grey silk tie, distinguished executive Director Zhou (S1) holds his sleek tablet comfortably at waist height and beams warmly off-camera front-right delivering celebratory news. "
                    f"Speaking in a {VOICE_ZHOU}, warm, proud, cheerful, and crisp, (S1) says: <d>[Chinese] 林董，陆氏与华晟百亿合并案今日正式敲钟生效，顾氏原有研发团队也已全员留任，全网热搜第一！</d>\n"
                    "overall_soundscape: Open airy rooftop garden golden-hour ambiance, soft joyful clinking of champagne glasses and gentle sunset breeze.\n"
                    "non_diegetic_music: Warm radiant celebratory acoustic piano and uplifting strings cleanly beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 2, "speaker": "陆震庭", "length": 192, "seed": 6902,
                "line": "晚晚，这枚陆家传家祖母绿胸针，爸替你留了二十六年。以前错过的宠爱，以后爸用余生加倍补给你。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action deeply touching golden-sunset medium two-shot beneath a white rose floral arch on a Beijing CBD rooftop sky-garden terrace. "
                    f"The camera pushes in tenderly with warm cinema glow. "
                    f"On the left, 56-year-old Chairman Lu Zhenting (S1) in his bespoke charcoal three-piece suit holds open a velvet jewelry box containing a sparkling heirloom emerald brooch, gazing at his daughter with deeply emotional proud fatherly love. "
                    f"Speaking in a {VOICE_LU}, deeply tender, warm, heartfelt, and gently emotional, (S1) says: <d>[Chinese] 晚晚，这枚陆家传家祖母绿胸针，爸替你留了二十六年。以前错过的宠爱，以后爸用余生加倍补给你。</d> "
                    f"Facing him on the right in her black velvet off-shoulder evening gown and emerald earrings, radiant Lin Wan (S2) gazes warmly at her father with touched shining eyes, keeping her lips strictly closed.\n"
                    "overall_soundscape: Gentle golden-hour rooftop terrace breeze, warm serene ambiance.\n"
                    "non_diegetic_music: Deeply moving warm cinematic piano and tender strings melody low beneath the clear Mandarin dialogue."
                ),
            },
            {
                "idx": 3, "speaker": "林晚", "length": 192, "seed": 6903,
                "line": "爸，过去那三年让我彻底看清了人心。能回到您身边，又凭自己本事站在这里，一切都不算晚。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action warm golden-sunset over-the-shoulder (OTS) medium close-up on a Beijing CBD rooftop sky-garden terrace. "
                    f"The camera pushes in gently with heartfelt warmth. "
                    f"Framed past the softly blurred charcoal suit shoulder of Chairman Lu Zhenting (S2, strictly silent, facing away) on the far-left foreground edge, razor-sharp focus locks onto radiant 26-year-old Lin Wan (S1) in her black velvet off-shoulder evening gown now wearing the heirloom emerald-and-diamond brooch at her neckline, gazing warmly at her father with glistening touched eyes and a tender luminous smile. "
                    f"Speaking in a {VOICE_LIN}, warm, sincere, gently emotional, and poised, (S1) says: <d>[Chinese] 爸，过去那三年让我彻底看清了人心。能回到您身边，又凭自己本事站在这里，一切都不算晚。</d>\n"
                    "overall_soundscape: Soft open golden-hour rooftop terrace ambiance with intimate clear natural voice.\n"
                    "non_diegetic_music: Tender warm emotional piano and strings underscore cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 4, "speaker": "林晚", "length": 192, "seed": 6904,
                "line": "各位来宾，曾经有人告诉我，离开婚姻我连房租都付不起。今天我想说，女人最大的底气，永远是自己！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic slightly low-angle golden-twilight medium shot on a fairy-lit Beijing CBD rooftop sky-garden terrace with glowing skyscrapers behind. "
                    f"The camera glides gracefully upward and inward with inspiring queenly grandeur. "
                    f"Raising a slender crystal champagne flute gracefully in her right hand in her midnight-black velvet off-shoulder evening gown, breathtaking 26-year-old Lin Wan (S1) addresses the celebrating gala guests off-camera with luminous radiant confidence and an unforgettable inspiring smile. "
                    f"Speaking in a {VOICE_LIN}, radiant, proud, inspiring, and crystal clear, (S1) says: <d>[Chinese] 各位来宾，曾经有人告诉我，离开婚姻我连房租都付不起。今天我想说，女人最大的底气，永远是自己！</d>\n"
                    "overall_soundscape: Open twilight rooftop gala ambiance with warm gentle celebratory cheers and soft applause rising gently.\n"
                    "non_diegetic_music: Soaring triumphant inspiring modern drama orchestral strings and piano cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 5, "speaker": "沈砚舟", "length": 192, "seed": 6905,
                "line": "说得好。华晟和陆氏的女王从不需要攀附任何人，但我沈砚舟，想申请成为你一辈子的首席合伙人。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action romantic golden-twilight tracking medium shot on a Beijing CBD rooftop sky-garden terrace with China Zun tower glowing behind in soft bokeh. "
                    f"The camera glides backward smoothly matching his graceful unhurried approach. "
                    f"Walking forward in his midnight-black formal suit, rimless titanium glasses, and platinum tie pin carrying a lush bouquet of white and champagne roses in his right hand, handsome 28-year-old Shen Yanzhou (S1) gazes off-camera front-right toward Lin Wan with deep tender devotion and a magnetic warm smile. "
                    f"Speaking in a {VOICE_SHEN}, warm, tender, charming, and deeply sincere, (S1) says: <d>[Chinese] 说得好。华晟和陆氏的女王从不需要攀附任何人，但我沈砚舟，想申请成为你一辈子的首席合伙人。</d>\n"
                    "overall_soundscape: Soft romantic twilight rooftop breeze, faint warm laughter and hush of delighted guests.\n"
                    "non_diegetic_music: Sweeping romantic modern urban drama piano and warm strings cleanly beneath his Mandarin dialogue."
                ),
            },
            {
                "idx": 6, "speaker": "沈砚舟", "length": 192, "seed": 6906,
                "line": "二十六年前那纸婚约作废也无妨，今天我以沈砚舟本人的名义重新问你一次：林晚，你愿意嫁给我吗？",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic romantic proposal medium two-shot beneath a white rose floral arch on a Beijing CBD rooftop terrace against the glowing twilight CCTV Tower and China Zun skyline. "
                    f"The camera orbits gently inward with breathtaking cinematic romance. "
                    f"Kneeling gracefully on one knee on the left presenting an open velvet diamond ring box upward, 28-year-old Shen Yanzhou (S1) in his black suit and rimless glasses gazes up into Lin Wan's eyes with heartfelt unwavering love. "
                    f"Speaking in a {VOICE_SHEN}, deeply sincere, tender, resonant, and emotionally devoted, (S1) says: <d>[Chinese] 二十六年前那纸婚约作废也无妨，今天我以沈砚舟本人的名义重新问你一次：林晚，你愿意嫁给我吗？</d> "
                    f"Standing gracefully on the right in her black velvet off-shoulder gown with one hand resting lightly over her heart, radiant Lin Wan (S2) looks down at him with shining eyes and a touched poised smile, keeping her lips strictly closed.\n"
                    "overall_soundscape: Magical hushed twilight rooftop ambiance with gentle breeze and soft distant romantic murmur.\n"
                    "non_diegetic_music: Lush soaring romantic symphony strings and crystal piano climax cleanly beneath his clear Mandarin dialogue."
                ),
            },
            {
                "idx": 7, "speaker": "林晚", "length": 192, "seed": 6907,
                "line": "沈总这笔终身并购案，条件听起来倒是很诱人。不过先说好，签了字，以后可不许反悔。",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action romantic over-the-shoulder (OTS) medium close-up on a fairy-lit Beijing CBD rooftop sky-garden terrace at golden twilight. "
                    f"The camera pushes in gently with luminous golden fairy-light bokeh shimmering behind. "
                    f"Framed past the softly blurred midnight-black suit shoulder of Shen Yanzhou (S2, strictly silent, facing away) at the far-left foreground edge, razor-sharp focus locks onto breathtaking 26-year-old Lin Wan (S1) in her black velvet off-shoulder gown and emerald earrings smiling playfully and radiantly straight across at him with sparkling joyful eyes. "
                    f"Speaking in a {VOICE_LIN}, playful, warm, luminous, and sweetly confident, (S1) says: <d>[Chinese] 沈总这笔终身并购案，条件听起来倒是很诱人。不过先说好，签了字，以后可不许反悔。</d>\n"
                    "overall_soundscape: Warm intimate twilight rooftop garden acoustics, soft joyful cheers beginning softly in the distance.\n"
                    "non_diegetic_music: Romantic sparkling piano and warm soaring strings cleanly beneath her clear Mandarin dialogue."
                ),
            },
            {
                "idx": 8, "speaker": "林晚", "length": 175, "seed": 6908,
                "line": "敬全新的开始！离婚不是人生的终点，而是我林晚，真正登顶的起点！",
                "prompt": (
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic Season 1 Grand Finale hero medium close-up beside the glass balustrade of a Beijing CBD rooftop sky-garden terrace against the breathtaking glowing golden-blue twilight Beijing skyline. "
                    f"The camera pushes in slowly with unforgettable golden-hour cinema magic. "
                    f"Standing gracefully with her dark wavy hair lifted softly by the evening breeze in her midnight-black velvet off-shoulder evening gown and emerald earrings, radiant 26-year-old billionaire queen Lin Wan (S1) gently raises her sparkling crystal champagne flute slightly toward camera with a breathtaking, victorious, radiant smile. "
                    f"Speaking in a {VOICE_LIN}, radiant, triumphant, warm, and unforgettably iconic, (S1) says: <d>[Chinese] 敬全新的开始！离婚不是人生的终点，而是我林晚，真正登顶的起点！</d>\n"
                    "overall_soundscape: Luminous twilight rooftop skyline breeze, crisp delicate sparkle of champagne toast, crystal-clear natural voice.\n"
                    "non_diegetic_music: Grand sweeping triumphant Season 1 Finale orchestral strings and piano crescendo cleanly balanced beneath her Mandarin dialogue."
                ),
            },
        ],
    },
]


def _find_keyframe(ep_num: int, idx: int) -> Path:
    cands = sorted(ARTIFACT_DIR.glob(f"ep{ep_num:02d}_shot{idx:02d}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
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
    """在拉起 Colab GPU 前预先把 5 集 40 张关键帧全部推送到 k3s-nas，避免 GPU 空等。"""
    kube, pod = _kube_pod()
    print(f"[stage] Target pod: {pod}", flush=True)
    mkdir_dirs = []
    for ep in EPISODES:
        base = f"/data/filmkit/films/divorce_acquirer_{ep['slug']}"
        mkdir_dirs += [f"{base}/keyframes", f"{base}/clips_h3"]
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", *mkdir_dirs], check=True)

    count = 0
    for ep in EPISODES:
        ep_num = ep["num"]
        slug = ep["slug"]
        for s in ep["shots"]:
            idx = s["idx"]
            kf = _find_keyframe(ep_num, idx)
            dst = f"/data/filmkit/films/divorce_acquirer_{slug}/keyframes/shot_{idx:02d}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
            count += 1
        print(f"[stage] {slug}: uploaded 8 keyframes", flush=True)
    print(f"[stage] ALL {count} KEYFRAMES STAGED ON POD.", flush=True)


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


def boot_colab_h3_once() -> dict:
    """单次拉起 Colab GPU（支持 G4 Blackwell / H100 / A100），跳过 Google Drive OAuth 弹窗，仅装 MiniMax-H3。"""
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
            raise RuntimeError("AWAITING_GPU: Colab 当前为 CPU 运行时，请在 Chrome 中切换为 G4 或 H100 GPU 后重试。")

        # 自动兼容 Blackwell G4 (sm_120)：若自带 PyTorch 无法执行 CUDA kernel，自动升级到 cu128 PyTorch
        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            print(f"[colab] GPU arch {env.get('cap')} needs newer PyTorch (err={env.get('cuda_err')}); upgrading to cu128...", flush=True)
            extra_torch_fix = (
                "import subprocess\n"
                "subprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
            )

        print("[colab] Setup ComfyUI + MiniMax-H3 once for all 5 episodes (no Drive OAuth, no SeedVR2, no IndexTTS)...", flush=True)
        setup_code = extra_torch_fix + compute._build_setup_code(
            ["h3"],
            use_gdrive_cache=False,
            gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
            with_indextts=False,
        )
        setup_info = run_cell(1, setup_code, "FILMKIT_SETUP:", 1200.0)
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


def run_pod_batch_render(sess: dict):
    kube, pod = _kube_pod()
    print(f"[k8s] Batch rendering 5 episodes (40 shots) via pod {pod}", flush=True)

    manifest = {
        "comfy_url": sess["comfy_url"],
        "episodes": [
            {"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]}
            for ep in EPISODES
        ],
    }
    tmp_manifest = Path("/tmp/ep05_09_h3_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    pod_work = "/data/filmkit/films/_batch_ep05_09"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_work], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    pod_script = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs

manifest = json.loads(Path("/data/filmkit/films/_batch_ep05_09/manifest.json").read_text(encoding="utf-8"))
host = manifest["comfy_url"]
client = ComfyClient(host, timeout=120)

for attempt in range(30):
    try:
        models, notes = graphs.resolve_all(client, {"engine": "h3"}, with_upscale=False)
        print("RESOLVED_MODELS:", json.dumps(models, ensure_ascii=False), flush=True)
        break
    except Exception as e:
        print(f"WAIT_TUNNEL ({attempt+1}/30): {e}", flush=True)
        time.sleep(3)
else:
    raise RuntimeError("Tunnel/models failed to resolve in time")

cfg = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
t_batch = time.time()
done_count = 0

for ep in manifest["episodes"]:
    slug = ep["slug"]
    ep_dir = Path(f"/data/filmkit/films/divorce_acquirer_{slug}")
    clips_dir = ep_dir / "clips_h3"
    clips_dir.mkdir(parents=True, exist_ok=True)
    print(f"=== START {slug.upper()} ===", flush=True)
    for s in ep["shots"]:
        idx = s["idx"]
        out_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
        if out_mp4.is_file() and out_mp4.stat().st_size > 200_000:
            done_count += 1
            print(f"[{slug} s{idx:02d}] SKIP already rendered ({out_mp4.stat().st_size//1024} KB) [{done_count}/40]", flush=True)
            continue
        kf = ep_dir / "keyframes" / f"shot_{idx:02d}.jpg"
        assert kf.is_file(), f"Missing keyframe on pod: {kf}"
        last_err = None
        for retry in range(2):
            try:
                t0 = time.time()
                up = client.upload(kf)
                ff_name = up["name"] if isinstance(up, dict) else str(up)
                graph = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], f"{slug}_h3_s{idx:02d}", first_frame=ff_name)
                pid = client.submit(graph)
                print(f"[{slug} s{idx:02d}] SUBMITTED pid={pid} len={s['length']}f (try {retry+1})", flush=True)
                entry = client.wait(pid, timeout=1800, on_tick=lambda el, sl=slug, i=idx: print(f"  [{sl} s{i:02d}] {int(el)}s...", flush=True) if int(el) % 45 < 3 else None)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                if not outs:
                    raise RuntimeError(f"{slug} shot {idx:02d} produced no video outputs")
                client.download(outs[0], out_mp4)
                done_count += 1
                print(f"[{slug} s{idx:02d}] DONE {out_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{done_count}/40]", flush=True)
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"[{slug} s{idx:02d}] WARN retry {retry+1}: {e}", flush=True)
                time.sleep(5)
        if last_err is not None:
            raise last_err

print(f"ALL_5_EPISODES_40_SHOTS_DONE in {(time.time()-t_batch)/60:.1f} min", flush=True)
'''
    tmp_runner = Path("/tmp/ep05_09_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)


def pull_master_and_sync_all():
    """纯本机 + k3s-nas 压制与同步（零 Colab GPU 消耗）。"""
    kube, pod = _kube_pod()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    for ep in EPISODES:
        slug = ep["slug"]
        ep_id = ep["episode_id"]
        local_out = ROOT / "films" / f"divorce_acquirer_{slug}"
        local_clips = local_out / "clips_h3"
        local_clips.mkdir(parents=True, exist_ok=True)
        pod_ep_dir = f"/data/filmkit/films/divorce_acquirer_{slug}"

        for s in ep["shots"]:
            idx = s["idx"]
            dst_local = local_clips / f"shot_{idx:02d}_h3_raw.mp4"
            if not (dst_local.is_file() and dst_local.stat().st_size > 200_000):
                src_pod = f"{pod_ep_dir}/clips_h3/shot_{idx:02d}_h3_raw.mp4"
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
            src_mp4 = local_clips / f"shot_{idx:02d}_h3_raw.mp4"
            assert src_mp4.is_file(), f"Missing {src_mp4}"
            seg_name = f"seg_{idx:02d}.mp4"
            seg_path = work / seg_name
            vid.normalize_clip(ff, src_mp4, seg_path, 576, 1024, 24, crf=16, preset="medium", threads=2)
            dur = vid.probe_duration(seg_path, ff, fp)
            segments.append(seg_name)
            durations.append(dur)

            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
            cur_t += dur

        end_dur = 2.6 if ep["num"] == 9 else 2.4
        vid.make_end_card(
            ff, work, "_endcard.mp4",
            width=576, height=1024, fps=24, duration=end_dur,
            text=ep["end_card"],
            crf=16, preset="medium", threads=2,
        )
        segments.append("_endcard.mp4")
        durations.append(end_dur)
        total = sum(durations)

        ass_name = f"divorce_acquirer_{slug}.ass"
        vid.write_ass(
            work / ass_name,
            sub_entries,
            width=576, height=1024,
            preset="cinema_sub",
            title_banner=ep["title_banner"],
            split_sentences=True,
            subtitle_pauses=sub_pauses,
        )
        sub_flt = vid.build_ass_filter(ass_name)
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat.mp4", f"divorce_acquirer_{slug}_h3_nosr_final.mp4",
            subtitle_filter=sub_flt,
            native_audio=native_audio,
            native_volume=1.0,
            fade_out=2.0,
            total=total,
            crf=16,
            preset="medium",
            threads=2,
            loudnorm=True,
            target_lufs=-15.0,
            film_finish=False,
        )
        final_local = local_out / f"divorce_acquirer_{slug}_h3_nosr_final.mp4"
        shutil.copy2(out_mp4, final_local)
        final_art = ARTIFACT_DIR / f"divorce_acquirer_{slug}_h3_nosr_final.mp4"
        shutil.copy2(out_mp4, final_art)
        print(f"MASTER_DONE [{slug}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        for qname, st_s, d_s in [
            (f"{slug}_qa_open.mp4", 0.0, 14.5),
            (f"{slug}_qa_mid.mp4", max(0.0, total * 0.45), 14.5),
            (f"{slug}_qa_finale.mp4", max(0.0, total - 16.5), 16.5),
        ]:
            qpath = ARTIFACT_DIR / qname
            subprocess.run([
                ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
                "-t", f"{d_s:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", str(qpath),
            ], check=True)

        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/divorce_acquirer_{slug}_final.mp4"], check=True)
        sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{ep_id}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_{slug}/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_{slug}')
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_{slug}/clips_h3/shot_{{idx:02d}}_h3_raw.mp4', kind='clip', source='comfy_h3:{slug}_576p_nosr')
s.close()
print('STUDIO_SYNCED_{slug.upper()}:', len(shots))
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)

    print("ALL_5_EPISODES_MASTERED_AND_SYNCED", flush=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "stage":
        stage_all_keyframes_to_pod()
        return
    if mode == "master":
        pull_master_and_sync_all()
        return
    if mode != "render":
        stage_all_keyframes_to_pod()
    sess = boot_colab_h3_once()
    try:
        run_pod_batch_render(sess)
    finally:
        shutdown_colab(sess)
    pull_master_and_sync_all()


if __name__ == "__main__":
    main()
