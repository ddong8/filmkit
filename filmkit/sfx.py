"""电影级点状音效 (SFX) 与分段落悬疑情绪配乐生成器:
1) 纯 FFmpeg 零外部依赖合成 48kHz 真立体声电影音效并缓存到 assets/_sfx/。
2) 若用户在 assets/_sfx/<name>.wav 或 .mp3 放置了自定义真实采录音效，自动优先采用。
"""
from __future__ import annotations

from pathlib import Path
from filmkit import video as vid

SFX_RECIPES: dict[str, list[str]] = {
    # 沙沙翻纸 + 轻冷风切入
    "page_turn": [
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.75:amplitude=0.35",
        "-af", "bandpass=f=2400:width_type=h:w=1800,afade=t=in:st=0:d=0.08,afade=t=out:st=0.25:d=0.45,aformat=sample_rates=48000:channel_layouts=stereo",
    ],
    # 手电机械金属咔哒开关声
    "flashlight_click": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.12:amplitude=0.65",
        "-f", "lavfi", "-i", "sine=frequency=1850:duration=0.07",
        "-filter_complex",
        "[0:a]highpass=f=2200,afade=t=out:st=0.02:d=0.09[a0];"
        "[1:a]volume=0.45,afade=t=out:st=0.01:d=0.06[a1];"
        "[a0][a1]amix=inputs=2:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 午夜空灵古钟报时余韵
    "midnight_bell": [
        "-f", "lavfi", "-i", "sine=frequency=146.8:duration=3.2",
        "-f", "lavfi", "-i", "sine=frequency=293.6:duration=2.6",
        "-f", "lavfi", "-i", "sine=frequency=440.0:duration=1.8",
        "-filter_complex",
        "[0:a]volume=0.50,afade=t=in:st=0:d=0.02,afade=t=out:st=0.25:d=2.9[a0];"
        "[1:a]volume=0.30,afade=t=in:st=0:d=0.01,afade=t=out:st=0.15:d=2.4[a1];"
        "[2:a]volume=0.18,afade=t=in:st=0:d=0.01,afade=t=out:st=0.10:d=1.6[a2];"
        "[a0][a1][a2]amix=inputs=3:normalize=0,aecho=0.7:0.6:90|180:0.4|0.25,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 荧光灯管 100Hz 电流滋啦闪烁
    "bulb_buzz": [
        "-f", "lavfi", "-i", "sine=frequency=100:duration=1.2",
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=1.2:amplitude=0.28",
        "-filter_complex",
        "[0:a]volume=0.35,tremolo=f=18:d=0.9[a0];"
        "[1:a]bandpass=f=3200:w=2200,tremolo=f=14:d=0.95[a1];"
        "[a0][a1]amix=inputs=2:normalize=0,afade=t=in:st=0:d=0.04,afade=t=out:st=0.8:d=0.4,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 三声极慢空洞沉重铁门叩击
    "knock_3": [
        "-f", "lavfi", "-i", "sine=frequency=92:duration=0.22",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.18:amplitude=0.7",
        "-filter_complex",
        "[0:a]afade=t=in:st=0:d=0.005,afade=t=out:st=0.03:d=0.19[k0];"
        "[1:a]lowpass=f=480,afade=t=out:st=0.02:d=0.16[k1];"
        "[k0][k1]amix=inputs=2:normalize=0,asplit=3[b1][b2][b3];"
        "[b2]adelay=850|850[b2d];[b3]adelay=1750|1750[b3d];"
        "[b1][b2d][b3d]amix=inputs=3:duration=longest:normalize=0,aecho=0.8:0.5:60:0.35,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 急促双拍胸腔低沉心跳 (3 轮)
    "heartbeat": [
        "-f", "lavfi", "-i", "sine=frequency=52:duration=0.18",
        "-filter_complex",
        "[0:a]volume=0.85,afade=t=in:st=0:d=0.015,afade=t=out:st=0.04:d=0.14,asplit=6[h1][h2][h3][h4][h5][h6];"
        "[h2]adelay=260|260,volume=0.65[h2d];"
        "[h3]adelay=1100|1100[h3d];"
        "[h4]adelay=1360|1360,volume=0.65[h4d];"
        "[h5]adelay=2100|2100,volume=1.05[h5d];"
        "[h6]adelay=2340|2340,volume=0.75[h6d];"
        "[h1][h2d][h3d][h4d][h5d][h6d]amix=inputs=6:duration=longest:normalize=0,lowpass=f=140,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 电影预告片级次低频重击 + 金属悬疑弦乐 Boom
    "horror_boom": [
        "-f", "lavfi", "-i", "sine=frequency=46:duration=2.4",
        "-f", "lavfi", "-i", "sine=frequency=69:duration=2.0",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=1.6:amplitude=0.85",
        "-filter_complex",
        "[0:a]volume=0.95,afade=t=in:st=0:d=0.01,afade=t=out:st=0.25:d=2.1[a0];"
        "[1:a]volume=0.45,afade=t=in:st=0:d=0.01,afade=t=out:st=0.18:d=1.8[a1];"
        "[2:a]lowpass=f=600,afade=t=in:st=0:d=0.008,afade=t=out:st=0.12:d=1.45[a2];"
        "[a0][a1][a2]amix=inputs=3:normalize=0,aecho=0.8:0.6:80|170:0.4|0.25,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 结尾急升压迫音 + 骤停悬念收口
    "riser_cut": [
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=2.2:amplitude=0.45",
        "-f", "lavfi", "-i", "sine=frequency=110:duration=2.2",
        "-f", "lavfi", "-i", "sine=frequency=116.5:duration=2.2",
        "-filter_complex",
        "[0:a]bandpass=f=900:w=800,afade=t=in:st=0:d=2.0:curve=exp,afade=t=out:st=2.14:d=0.06[a0];"
        "[1:a]volume=0.45,afade=t=in:st=0:d=2.0:curve=exp,afade=t=out:st=2.14:d=0.06[a1];"
        "[2:a]volume=0.40,afade=t=in:st=0:d=2.0:curve=exp,afade=t=out:st=2.14:d=0.06[a2];"
        "[a0][a1][a2]amix=inputs=3:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 金属插销自行滑动刮擦 + 咔哒解锁
    "lock_slide": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=1.1:amplitude=0.45",
        "-f", "lavfi", "-i", "sine=frequency=2400:duration=0.14",
        "-f", "lavfi", "-i", "sine=frequency=180:duration=0.22",
        "-filter_complex",
        "[0:a]bandpass=f=3400:w=1600,afade=t=in:st=0:d=0.15,afade=t=out:st=0.75:d=0.35[scrape];"
        "[1:a]volume=0.55,afade=t=out:st=0.01:d=0.12,adelay=820|820[click];"
        "[2:a]volume=0.75,afade=t=out:st=0.02:d=0.18,adelay=815|815[thud];"
        "[scrape][click][thud]amix=inputs=3:duration=longest:normalize=0,aecho=0.8:0.5:45:0.3,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 片尾追更卡重击收束 Sting
    "end_slam": [
        "-f", "lavfi", "-i", "sine=frequency=42:duration=2.1",
        "-f", "lavfi", "-i", "sine=frequency=84:duration=1.5",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.9:amplitude=0.9",
        "-filter_complex",
        "[0:a]volume=1.0,afade=t=in:st=0:d=0.008,afade=t=out:st=0.18:d=1.85[s0];"
        "[1:a]volume=0.45,afade=t=in:st=0:d=0.006,afade=t=out:st=0.12:d=1.35[s1];"
        "[2:a]lowpass=f=420,afade=t=out:st=0.06:d=0.82[s2];"
        "[s0][s1][s2]amix=inputs=3:normalize=0,aecho=0.85:0.6:95|190:0.42|0.25,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 电影镜头自然空气拂过转场（丝滑衔接时空/场景切镜）
    "soft_whoosh": [
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.42:amplitude=0.28",
        "-af",
        "bandpass=f=680:width_type=h:w=900,afade=t=in:st=0:d=0.14:curve=qsin,"
        "afade=t=out:st=0.16:d=0.26:curve=exp,aformat=sample_rates=48000:channel_layouts=stereo",
    ],
    # 剧情反转/真相揭晓低频沉重落点（克制不刺耳）
    "sub_impact": [
        "-f", "lavfi", "-i", "sine=frequency=56:duration=1.15",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.35:amplitude=0.55",
        "-filter_complex",
        "[0:a]volume=0.78,afade=t=in:st=0:d=0.01,afade=t=out:st=0.08:d=1.05:curve=exp[i0];"
        "[1:a]lowpass=f=320,volume=0.55,afade=t=in:st=0:d=0.006,afade=t=out:st=0.03:d=0.30[i1];"
        "[i0][i1]amix=inputs=2:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 温情治愈/善意揭示柔光和弦余韵
    "warm_chime": [
        "-f", "lavfi", "-i", "sine=frequency=523.25:duration=1.9",
        "-f", "lavfi", "-i", "sine=frequency=659.25:duration=1.8",
        "-f", "lavfi", "-i", "sine=frequency=783.99:duration=1.7",
        "-filter_complex",
        "[0:a]volume=0.28,afade=t=in:st=0:d=0.04,afade=t=out:st=0.25:d=1.60:curve=exp[c0];"
        "[1:a]volume=0.22,afade=t=in:st=0:d=0.06,afade=t=out:st=0.22:d=1.52:curve=exp,adelay=45|45[c1];"
        "[2:a]volume=0.16,afade=t=in:st=0:d=0.08,afade=t=out:st=0.20:d=1.45:curve=exp,adelay=90|90[c2];"
        "[c0][c1][c2]amix=inputs=3:duration=longest:normalize=0,aecho=0.75:0.55:75|150:0.32|0.18,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 纸张/简历/信封轻脆摩擦声
    "paper_rustle": [
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.48:amplitude=0.30",
        "-af",
        "bandpass=f=2800:width_type=h:w=1600,afade=t=in:st=0:d=0.05,"
        "afade=t=out:st=0.14:d=0.34,aformat=sample_rates=48000:channel_layouts=stereo",
    ],
    # 门栓轻响与推门声（自然进出场转场）
    "door_open": [
        "-f", "lavfi", "-i", "sine=frequency=195:duration=0.16",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.52:amplitude=0.38",
        "-filter_complex",
        "[0:a]volume=0.55,afade=t=out:st=0.015:d=0.14[latch];"
        "[1:a]bandpass=f=480:width_type=h:w=520,afade=t=in:st=0:d=0.08,afade=t=out:st=0.20:d=0.32,adelay=110|110[wood];"
        "[latch][wood]amix=inputs=2:duration=longest:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 机械快门声（闪回/定格回忆转场）
    "camera_shutter": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.09:amplitude=0.55",
        "-f", "lavfi", "-i", "sine=frequency=2100:duration=0.045",
        "-filter_complex",
        "[0:a]highpass=f=2600,afade=t=out:st=0.015:d=0.07[s0];"
        "[1:a]volume=0.35,afade=t=out:st=0.008:d=0.035,adelay=28|28[s1];"
        "[s0][s1]amix=inputs=2:duration=longest:normalize=0,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 狙击枪金属拉栓上膛 + 保险咔哒锁闭（双节机械钢感）
    "bolt_rack": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.22:amplitude=0.55",
        "-f", "lavfi", "-i", "sine=frequency=2900:duration=0.09",
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.18:amplitude=0.65",
        "-f", "lavfi", "-i", "sine=frequency=1950:duration=0.08",
        "-f", "lavfi", "-i", "sine=frequency=3400:duration=0.05",
        "-filter_complex",
        "[0:a]bandpass=f=3200:w=2200,afade=t=in:st=0:d=0.015,afade=t=out:st=0.08:d=0.13[pull];"
        "[1:a]volume=0.45,afade=t=out:st=0.01:d=0.08,adelay=140|140[clack1];"
        "[2:a]bandpass=f=2600:w=1800,afade=t=in:st=0:d=0.01,afade=t=out:st=0.05:d=0.12,adelay=340|340[push];"
        "[3:a]volume=0.60,afade=t=out:st=0.01:d=0.07,adelay=470|470[lock];"
        "[4:a]volume=0.50,afade=t=out:st=0.006:d=0.04,adelay=760|760[safety];"
        "[pull][clack1][push][lock][safety]amix=inputs=5:duration=longest:normalize=0,"
        "aecho=0.8:0.4:35:0.22,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 大口径狙击步枪开火（超音速爆裂 + 次低频枪口冲击波 + 雨夜山谷回响）
    "sniper_shot": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.35:amplitude=0.95",
        "-f", "lavfi", "-i", "sine=frequency=58:duration=0.48",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=1.35:amplitude=0.85",
        "-filter_complex",
        "[0:a]highpass=f=420,afade=t=in:st=0:d=0.003,afade=t=out:st=0.025:d=0.30:curve=exp[crack];"
        "[1:a]volume=0.95,afade=t=in:st=0:d=0.004,afade=t=out:st=0.05:d=0.42:curve=exp[thump];"
        "[2:a]lowpass=f=900,afade=t=in:st=0:d=0.01,afade=t=out:st=0.10:d=1.22:curve=exp[tail];"
        "[crack][thump][tail]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.85:0.65:85|195|360:0.42|0.26|0.14,alimiter=limit=0.92,"
        "aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 战术突击步枪短点射（3 发清脆枪声 + 弹壳落地）
    "rifle_burst": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.14:amplitude=0.85",
        "-f", "lavfi", "-i", "sine=frequency=78:duration=0.12",
        "-f", "lavfi", "-i", "sine=frequency=4600:duration=0.06",
        "-filter_complex",
        "[0:a]highpass=f=500,afade=t=in:st=0:d=0.002,afade=t=out:st=0.015:d=0.12:curve=exp[c0];"
        "[1:a]volume=0.8,afade=t=out:st=0.012:d=0.10:curve=exp[b0];"
        "[c0][b0]amix=inputs=2:normalize=0,asplit=3[r1][r2][r3];"
        "[r2]adelay=110|110[r2d];[r3]adelay=220|220[r3d];"
        "[2:a]volume=0.25,afade=t=out:st=0.008:d=0.05,adelay=480|480[shell];"
        "[r1][r2d][r3d][shell]amix=inputs=4:duration=longest:normalize=0,"
        "aecho=0.8:0.5:70|150:0.32|0.18,alimiter=limit=0.92,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 弹丸破空击断木质战旗杆 + 火花爆溅
    "banner_snap": [
        "-f", "lavfi", "-i", "anoisesrc=color=pink:duration=0.18:amplitude=0.65",
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.28:amplitude=0.85",
        "-f", "lavfi", "-i", "sine=frequency=135:duration=0.24",
        "-filter_complex",
        "[0:a]bandpass=f=1800:w=1600,afade=t=in:st=0:d=0.02,afade=t=out:st=0.05:d=0.12[whip];"
        "[1:a]bandpass=f=1450:w=1900,afade=t=in:st=0:d=0.004,afade=t=out:st=0.03:d=0.24:curve=exp,adelay=90|90[snap];"
        "[2:a]volume=0.75,afade=t=out:st=0.02:d=0.21:curve=exp,adelay=90|90[wood];"
        "[whip][snap][wood]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.8:0.45:55:0.25,alimiter=limit=0.92,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 钢刀出鞘清脆鸣响
    "sword_draw": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.55:amplitude=0.45",
        "-f", "lavfi", "-i", "sine=frequency=3150:duration=0.65",
        "-f", "lavfi", "-i", "sine=frequency=4720:duration=0.50",
        "-filter_complex",
        "[0:a]bandpass=f=4200:w=2400,afade=t=in:st=0:d=0.08,afade=t=out:st=0.22:d=0.32[scrape];"
        "[1:a]volume=0.28,afade=t=in:st=0:d=0.04,afade=t=out:st=0.14:d=0.50:curve=exp,adelay=80|80[ring1];"
        "[2:a]volume=0.18,afade=t=in:st=0:d=0.04,afade=t=out:st=0.10:d=0.38:curve=exp,adelay=110|110[ring2];"
        "[scrape][ring1][ring2]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.75:0.5:45:0.25,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 铁甲/兵器沉重金属撞击
    "armor_clang": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.22:amplitude=0.65",
        "-f", "lavfi", "-i", "sine=frequency=620:duration=0.55",
        "-f", "lavfi", "-i", "sine=frequency=1180:duration=0.42",
        "-filter_complex",
        "[0:a]bandpass=f=2400:w=2000,afade=t=out:st=0.015:d=0.20:curve=exp[hit];"
        "[1:a]volume=0.50,afade=t=out:st=0.02:d=0.52:curve=exp[m1];"
        "[2:a]volume=0.32,afade=t=out:st=0.015:d=0.38:curve=exp[m2];"
        "[hit][m1][m2]amix=inputs=3:duration=longest:normalize=0,aecho=0.8:0.5:50:0.28,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 暴雨夜霹雳惊雷（闪电划破夜空 + 低频闷雷滚过）
    "thunder_crack": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.45:amplitude=0.85",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=2.4:amplitude=0.90",
        "-f", "lavfi", "-i", "sine=frequency=44:duration=1.6",
        "-filter_complex",
        "[0:a]bandpass=f=1200:w=1800,afade=t=in:st=0:d=0.01,afade=t=out:st=0.06:d=0.38:curve=exp[snap];"
        "[1:a]lowpass=f=320,afade=t=in:st=0:d=0.08,afade=t=out:st=0.45:d=1.90:curve=exp,adelay=60|60[roll];"
        "[2:a]volume=0.65,afade=t=in:st=0:d=0.04,afade=t=out:st=0.30:d=1.25:curve=exp,adelay=40|40[sub];"
        "[snap][roll][sub]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.85:0.65:140|310:0.42|0.24,alimiter=limit=0.92,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 古战场低沉号角起势
    "battle_horn": [
        "-f", "lavfi", "-i", "sine=frequency=110.0:duration=2.2",
        "-f", "lavfi", "-i", "sine=frequency=165.0:duration=2.2",
        "-f", "lavfi", "-i", "sine=frequency=220.0:duration=2.0",
        "-filter_complex",
        "[0:a]volume=0.55,afade=t=in:st=0:d=0.35,afade=t=out:st=1.45:d=0.75[h0];"
        "[1:a]volume=0.35,afade=t=in:st=0:d=0.40,afade=t=out:st=1.40:d=0.80[h1];"
        "[2:a]volume=0.22,afade=t=in:st=0:d=0.45,afade=t=out:st=1.30:d=0.70[h2];"
        "[h0][h1][h2]amix=inputs=3:duration=longest:normalize=0,"
        "lowpass=f=900,aecho=0.8:0.6:120|260:0.38|0.22,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 怒拍实木桌案/重砸印鉴（低频木腔共振 + 掌击瞬态）
    "desk_slam": [
        "-f", "lavfi", "-i", "sine=frequency=76:duration=0.32",
        "-f", "lavfi", "-i", "sine=frequency=235:duration=0.20",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.26:amplitude=0.92",
        "-filter_complex",
        "[0:a]volume=0.95,afade=t=in:st=0:d=0.004,afade=t=out:st=0.03:d=0.28:curve=exp[sub];"
        "[1:a]volume=0.55,afade=t=in:st=0:d=0.003,afade=t=out:st=0.02:d=0.17:curve=exp[wood];"
        "[2:a]bandpass=f=1150:w=1400,afade=t=in:st=0:d=0.002,afade=t=out:st=0.025:d=0.22:curve=exp[slap];"
        "[sub][wood][slap]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.82:0.5:38:0.24,alimiter=limit=0.94,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 暴力踹门/撞开厚重木门（门栓崩断 + 撞墙沉响 + 门板震颤）
    "door_burst": [
        "-f", "lavfi", "-i", "sine=frequency=62:duration=0.52",
        "-f", "lavfi", "-i", "anoisesrc=color=brown:duration=0.48:amplitude=0.95",
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.22:amplitude=0.72",
        "-filter_complex",
        "[0:a]volume=0.95,afade=t=in:st=0:d=0.005,afade=t=out:st=0.05:d=0.45:curve=exp[boom];"
        "[1:a]lowpass=f=680,afade=t=in:st=0:d=0.004,afade=t=out:st=0.06:d=0.40:curve=exp[wood];"
        "[2:a]bandpass=f=2200:w=1600,afade=t=in:st=0:d=0.002,afade=t=out:st=0.025:d=0.18:curve=exp,adelay=18|18[crack];"
        "[boom][wood][crack]amix=inputs=3:duration=longest:normalize=0,"
        "aecho=0.85:0.55:55|130:0.32|0.18,alimiter=limit=0.94,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
    # 瓷杯/酒盏/玻璃重摔碎裂（高频脆响 + 碎片四溅余振）
    "glass_shatter": [
        "-f", "lavfi", "-i", "anoisesrc=color=white:duration=0.48:amplitude=0.82",
        "-f", "lavfi", "-i", "sine=frequency=3180:duration=0.28",
        "-f", "lavfi", "-i", "sine=frequency=4640:duration=0.24",
        "-f", "lavfi", "-i", "sine=frequency=5890:duration=0.22",
        "-filter_complex",
        "[0:a]highpass=f=2800,afade=t=in:st=0:d=0.003,afade=t=out:st=0.04:d=0.42:curve=exp[burst];"
        "[1:a]volume=0.34,afade=t=out:st=0.015:d=0.25:curve=exp,adelay=12|12[p1];"
        "[2:a]volume=0.28,afade=t=out:st=0.012:d=0.22:curve=exp,adelay=65|65[p2];"
        "[3:a]volume=0.22,afade=t=out:st=0.010:d=0.20:curve=exp,adelay=145|145[p3];"
        "[burst][p1][p2][p3]amix=inputs=4:duration=longest:normalize=0,"
        "aecho=0.78:0.45:42|95:0.24|0.14,alimiter=limit=0.92,aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]",
    ],
}


_SFX_ALIASES: dict[str, str] = {
    "whoosh": "soft_whoosh",
    "swoosh": "soft_whoosh",
    "whip": "soft_whoosh",
    "impact": "sub_impact",
    "hit": "sub_impact",
    "punch": "sub_impact",
    "boom": "horror_boom",
    "braam": "end_slam",
    "slam": "end_slam",
    "desk": "desk_slam",
    "table_slam": "desk_slam",
    "slap_table": "desk_slam",
    "burst_door": "door_burst",
    "kick_door": "door_burst",
    "shatter": "glass_shatter",
    "glass": "glass_shatter",
    "cup_break": "glass_shatter",
    "riser": "riser_cut",
    "shutter": "camera_shutter",
    "chime": "warm_chime",
    "bell": "midnight_bell",
    "knock": "knock_3",
    "door": "door_open",
    "paper": "paper_rustle",
    "bolt": "bolt_rack",
    "reload": "bolt_rack",
    "chamber": "bolt_rack",
    "sniper": "sniper_shot",
    "gunshot": "sniper_shot",
    "rifle": "rifle_burst",
    "wood_snap": "banner_snap",
    "wood_snap_impact": "banner_snap",
    "flag_snap": "banner_snap",
    "sword": "sword_draw",
    "blade": "sword_draw",
    "clang": "armor_clang",
    "armor": "armor_clang",
    "thunder": "thunder_crack",
    "lightning": "thunder_crack",
    "horn": "battle_horn",
    "war_horn": "battle_horn",
}


def ensure_sfx(ffmpeg: str, name: str, sfx_dir: Path) -> Path | None:
    """获取指定名称的 SFX 音频路径；优先用户放入的自定义 wav/mp3，否则用 FFmpeg 自动合成缓存（支持常见别名）。"""
    key = (name or "").strip()
    if not key:
        return None
    p_direct = Path(key)
    if p_direct.is_file():
        return p_direct
    sfx_dir.mkdir(parents=True, exist_ok=True)
    for ext in (".wav", ".mp3", ".m4a"):
        cand = sfx_dir / f"{key}{ext}"
        if cand.is_file() and cand.stat().st_size > 1024:
            return cand
    canon = _SFX_ALIASES.get(key.lower(), key)
    if canon != key:
        for ext in (".wav", ".mp3", ".m4a"):
            cand = sfx_dir / f"{canon}{ext}"
            if cand.is_file() and cand.stat().st_size > 1024:
                return cand
    recipe = SFX_RECIPES.get(canon)
    if not recipe:
        return None
    key = canon
    out = sfx_dir / f"{key}.wav"
    vid.run([ffmpeg, "-y", "-v", "error", *recipe, "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2", str(out)])
    return out


def build_dynamic_horror_bgm(ffmpeg: str, out_path: Path, total_sec: float = 75.0) -> Path:
    """生成带情绪起伏曲线的 48kHz 真立体声中式悬疑配乐（铺垫 -> 午夜暗涌 -> 高潮紧张 -> 结尾骤停）。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(30.0, float(total_sec))
    t_mid = dur * 0.38
    t_climax = dur * 0.68
    t_stop = max(5.0, dur - 2.2)

    vid.run([
        ffmpeg, "-y", "-v", "error",
        # 铺底层：立体声双微失谐深沉大提琴低音
        "-f", "lavfi", "-i", f"sine=frequency=55.0:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=55.6:duration={dur:.1f}",
        # 中段不和谐张力音（小二度压迫感）
        "-f", "lavfi", "-i", f"sine=frequency=110.0:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=116.54:duration={dur:.1f}",
        # 阴风环境纹理
        "-f", "lavfi", "-i", f"anoisesrc=color=brown:duration={dur:.1f}:amplitude=0.08",
        "-filter_complex",
        f"[0:a][1:a]amerge=inputs=2,volume=0.28,tremolo=f=0.22:d=0.45[pad];"
        f"[2:a][3:a]amerge=inputs=2,volume='if(lt(t,{t_mid:.1f}),0.02,if(lt(t,{t_climax:.1f}),0.14,0.28))':eval=frame,tremolo=f=0.8:d=0.65[tension];"
        f"[4:a]lowpass=f=360,highpass=f=45,tremolo=f=0.3:d=0.55,aformat=sample_rates=48000:channel_layouts=stereo[wind];"
        f"[pad][tension][wind]amix=inputs=3:duration=first:normalize=0,"
        f"afade=t=in:st=0:d=2.2,afade=t=out:st={t_stop:.1f}:d=1.8,"
        f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
    ])
    return out_path


_GENRE_BGM_PROFILES: dict[str, tuple[str, str]] = {
    "suspense_anime": (
        "suspense_dark",
        "atmospheric Chinese psychological suspense film score, deep bowed cello drone, sparse distant guqin harmonics, tense subtle sub-pulse, dramatic silence pockets before reveals",
    ),
    "guofeng_3d_dark": (
        "suspense_dark",
        "dark cinematic Chinese xianxia orchestral score, solo erhu and low taiko heartbeat, brooding strings, restrained noble atmosphere",
    ),
    "guofeng_xuanhuan_epic": (
        "tension_twist",
        "epic Chinese orchestral cinema score, sweeping cello and dizi flute, subtle pipa ostinato, heroic emotional swell",
    ),
    "chinese_viral_skit": (
        "comedy_skit",
        "light witty modern Chinese comedy-drama film score, playful pizzicato strings, warm muted acoustic guitar and soft felt piano, crisp comedic pause beat before punchline",
    ),
    "urban_romance": (
        "warm_drama",
        "intimate modern Chinese cinema drama score, warm felt piano, gentle solo cello and soft acoustic guitar harmonics, tender emotional lift at the climax",
    ),
    "live_action_drama": (
        "warm_drama",
        "grounded modern Chinese realistic micro-film score, delicate felt piano and warm chamber strings, restrained bittersweet tension building to a heartfelt emotional release",
    ),
    "costume_drama": (
        "warm_drama",
        "authentic historical Chinese cinema score, restrained guzheng, warm solo cello and soft bamboo flute, dignified emotional depth",
    ),
    "action_scifi_blockbuster": (
        "action_epic",
        "high-impact sci-fi action blockbuster score, driving hybrid taiko percussion pulse, dark sub-bass ostinato, urgent staccato cinema strings and crisp kinetic hits",
    ),
    "product_commercial": (
        "commercial_groove",
        "sleek modern luxury commercial lifestyle score, crisp warm electric piano chords, subtle clean rhythmic synth pluck and polished upbeat groove leaving transparent product sound space",
    ),
    "cinematic_documentary": (
        "documentary_calm",
        "award-winning Chinese theatrical documentary score, understated acoustic felt piano, warm breathing solo cello harmonics, unhurried observational elegance and organic air",
    ),
    "music_video_rhythm": (
        "mv_electronic",
        "contemporary cinematic synth-pop and electronic music video instrumental track, driving punchy 120 BPM rhythmic beat pulse, luminous wide atmospheric pads and soaring dynamic chorus lift",
    ),
    "feature_film_trailer": (
        "trailer_epic",
        "theatrical widescreen feature film trailer score, deep atmospheric sub-drone, rising ticking tension pulse, dramatic silence drop before massive brass braam and heroic string climax",
    ),
}


def resolve_bgm_mood(project_preset: str = "", story_text: str = "", shots: list[dict] | None = None) -> str:
    """根据剧集题材预设、故事大纲与分镜情绪标签自动选择最匹配的配乐风格档位。"""
    key = (project_preset or "").strip().lower()
    if key in _GENRE_BGM_PROFILES:
        mood = _GENRE_BGM_PROFILES[key][0]
    else:
        mood = "warm_drama"
    txt = f"{story_text or ''} " + " ".join(str(s.get("emotion") or "") for s in (shots or []) if isinstance(s, dict))
    low = txt.lower()
    if any(k in low for k in ("惊悚", "恐怖", "午夜", "鬼", "悬疑", "horror", "ghost")):
        return "suspense_dark"
    if any(k in low for k in ("反转", "职场", "面试", "打脸", "对质", "twist", "conflict")) and mood == "warm_drama":
        return "tension_twist"
    if any(k in low for k in ("爆梗", "搞笑", "段子", "喜剧", "punchline")):
        return "comedy_skit"
    return mood


def compose_episode_bgm_prompt(
    project_preset: str = "",
    story_text: str = "",
    shots: list[dict] | None = None,
    *,
    total_sec: float = 45.0,
) -> tuple[str, str]:
    """基于剧集题材与分镜情绪弧线自动编写电影级纯器乐配乐提示词，返回 (prompt, mood)。"""
    key = (project_preset or "live_action_drama").strip().lower()
    mood = resolve_bgm_mood(key, story_text, shots)
    base_desc = _GENRE_BGM_PROFILES.get(key, _GENRE_BGM_PROFILES["live_action_drama"])[1]
    emotions = [str(s.get("emotion") or "").strip().lower() for s in (shots or []) if isinstance(s, dict) and s.get("emotion")]
    arc_clause = (
        f"Emotional progression across {int(round(max(20.0, float(total_sec or 45.0))))} seconds: {' -> '.join(emotions[:8])}."
        if emotions
        else f"Three-act cinematic progression over {int(round(max(20.0, float(total_sec or 45.0))))} seconds: restrained opening, building tension, brief breath pause, warm emotional release."
    )
    synopsis = (story_text or "").strip().replace("\n", " ")[:180]
    story_clause = f" Story mood context: {synopsis}." if synopsis else ""
    if key == "music_video_rhythm":
        tail_clause = "Purely instrumental music video master track, punchy clean beat grid, zero vocals, rich wide stereo image, modern broadcast master quality."
    else:
        tail_clause = "Purely instrumental film score, zero vocals, zero singing, gentle uncluttered midrange leaving clean vocal space for Mandarin dialogue, realistic acoustic recording."
    prompt = f"{base_desc}. {arc_clause}{story_clause} {tail_clause}"
    return prompt, mood


def build_cinematic_bgm(ffmpeg: str, out_path: Path, *, mood: str = "warm_drama", total_sec: float = 60.0) -> Path:
    """纯 FFmpeg 零依赖多风格电影情绪配乐生成器（无 Lyria Key 时的优雅离线兜底，48kHz 真立体声）。

    支持:
    - warm_drama: 温暖电影柔音钢琴/弦乐和声铺底
    - tension_twist: 职场/反转轻悬疑低音脉冲 + 紧张弦乐铺垫 + 后段推起
    - comedy_skit: 轻快俏皮木琴/拨弦节奏铺底（克制不抢台词）
    - suspense_dark: 中式暗黑悬疑配乐（复用 build_dynamic_horror_bgm）
    - action_epic / trailer_epic: 动作科幻大片与院线预告片脉冲低音 + 史诗渐强推起
    - commercial_groove / mv_electronic: 商业广告轻快律动与 120 BPM 卡点节奏合成
    - documentary_calm: 人文纪录片纯净自然暖音铺底
    """
    m = (mood or "warm_drama").strip().lower()
    if m in ("suspense_dark", "horror", "suspense"):
        return build_dynamic_horror_bgm(ffmpeg, out_path, total_sec=total_sec)

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(20.0, float(total_sec or 60.0))
    t_out = max(4.0, dur - 2.4)

    if m == "tension_twist":
        t_lift = dur * 0.58
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=73.42:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=146.83:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=220.00:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=261.63:duration={dur:.1f}",
            "-filter_complex",
            f"[0:a]volume=0.22,tremolo=f=1.6:d=0.55[bass];"
            f"[1:a][2:a]amerge=inputs=2,volume='if(lt(t,{t_lift:.1f}),0.12,0.22)':eval=frame,tremolo=f=0.35:d=0.40[pad];"
            f"[3:a]volume='if(lt(t,{t_lift:.1f}),0.03,0.14)':eval=frame,tremolo=f=0.5:d=0.45[high];"
            f"[bass][pad][high]amix=inputs=3:duration=first:normalize=0,"
            f"lowpass=f=2400,aecho=0.8:0.6:65|140:0.35|0.20,"
            f"afade=t=in:st=0:d=1.8,afade=t=out:st={t_out:.1f}:d=2.2,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
            "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ])
        return out_path

    if m == "comedy_skit":
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=261.63:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=329.63:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=392.00:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=130.81:duration={dur:.1f}",
            "-filter_complex",
            f"[0:a]volume=0.14,tremolo=f=3.2:d=0.75[n1];"
            f"[1:a]volume=0.12,tremolo=f=2.4:d=0.70[n2];"
            f"[2:a]volume=0.10,tremolo=f=1.6:d=0.65[n3];"
            f"[3:a]volume=0.18,tremolo=f=1.6:d=0.55[bs];"
            f"[n1][n2][n3][bs]amix=inputs=4:duration=first:normalize=0,"
            f"lowpass=f=2600,aecho=0.85:0.5:45:0.22,"
            f"afade=t=in:st=0:d=0.9,afade=t=out:st={t_out:.1f}:d=2.0,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
            "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ])
        return out_path

    if m in ("action_epic", "trailer_epic"):
        t_drop = dur * 0.62
        t_boom = dur * 0.68
        pulse_hz = 2.0 if m == "action_epic" else 1.5
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=55.0:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=110.0:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=164.81:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"anoisesrc=color=brown:duration={dur:.1f}:amplitude=0.07",
            "-filter_complex",
            f"[0:a]volume='if(between(t,{t_drop:.1f},{t_boom:.1f}),0.03,if(lt(t,{t_boom:.1f}),0.24,0.34))':eval=frame,tremolo=f={pulse_hz}:d=0.65[sub];"
            f"[1:a][2:a]amerge=inputs=2,volume='if(between(t,{t_drop:.1f},{t_boom:.1f}),0.02,if(lt(t,{t_boom:.1f}),0.14,0.28))':eval=frame,tremolo=f={pulse_hz*2:.1f}:d=0.55[ost];"
            f"[3:a]lowpass=f=480,highpass=f=60,tremolo=f={pulse_hz}:d=0.80,aformat=sample_rates=48000:channel_layouts=stereo[perc];"
            f"[sub][ost][perc]amix=inputs=3:duration=first:normalize=0,"
            f"lowpass=f=3200,aecho=0.8:0.6:55|120:0.35|0.22,"
            f"afade=t=in:st=0:d=1.2,afade=t=out:st={t_out:.1f}:d=2.0,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
            "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ])
        return out_path

    if m in ("commercial_groove", "mv_electronic"):
        # 120 BPM（2.0 Hz 节拍脉冲）现代商业/MV 律动铺底
        beat_hz = 2.0
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=110.0:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=220.0:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=329.63:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=440.0:duration={dur:.1f}",
            "-filter_complex",
            f"[0:a]volume=0.26,tremolo=f={beat_hz}:d=0.82[kick];"
            f"[1:a][2:a]amerge=inputs=2,volume=0.18,tremolo=f={beat_hz*2}:d=0.65[chord];"
            f"[3:a]volume='if(lt(t,{dur*0.35:.1f}),0.06,0.15)':eval=frame,tremolo=f={beat_hz*4}:d=0.50[arp];"
            f"[kick][chord][arp]amix=inputs=3:duration=first:normalize=0,"
            f"lowpass=f=3600,aecho=0.85:0.5:60:0.25,"
            f"afade=t=in:st=0:d=0.8,afade=t=out:st={t_out:.1f}:d=1.8,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
            "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ])
        return out_path

    if m == "documentary_calm":
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"sine=frequency=146.83:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=220.00:duration={dur:.1f}",
            "-f", "lavfi", "-i", f"sine=frequency=293.66:duration={dur:.1f}",
            "-filter_complex",
            f"[0:a]volume=0.16,tremolo=f=0.14:d=0.25[r];"
            f"[1:a][2:a]amerge=inputs=2,volume=0.11,tremolo=f=0.20:d=0.30[p];"
            f"[r][p]amix=inputs=2:duration=first:normalize=0,"
            f"lowpass=f=1800,aecho=0.82:0.68:95|190:0.35|0.20,"
            f"afade=t=in:st=0:d=2.4,afade=t=out:st={t_out:.1f}:d=2.4,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
            "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
        ])
        return out_path

    # 默认 warm_drama：温暖电影感柔音和弦（C 大调暖色铺底 + 柔和立体声微失谐泛音）
    t_swell = dur * 0.55
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"sine=frequency=130.81:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=131.35:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=196.00:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=329.63:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=293.66:duration={dur:.1f}",
        "-filter_complex",
        f"[0:a][1:a]amerge=inputs=2,volume=0.20,tremolo=f=0.18:d=0.30[root];"
        f"[2:a]volume=0.14,tremolo=f=0.25:d=0.35[fifth];"
        f"[3:a]volume='if(lt(t,{t_swell:.1f}),0.07,0.13)':eval=frame,tremolo=f=0.30:d=0.45[third];"
        f"[4:a]volume='if(lt(t,{t_swell:.1f}),0.04,0.09)':eval=frame,tremolo=f=0.22:d=0.40[ninth];"
        f"[root][fifth][third][ninth]amix=inputs=4:duration=first:normalize=0,"
        f"lowpass=f=2200,aecho=0.82:0.65:80|165:0.35|0.22,"
        f"afade=t=in:st=0:d=2.0,afade=t=out:st={t_out:.1f}:d=2.2,"
        f"aformat=sample_rates=48000:channel_layouts=stereo[out]",
        "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path),
    ])
    return out_path


def generate_lyria_bgm(prompt: str, out_path: Path, *, api_key: str = "",
                       model: str = "", timeout: int = 180) -> dict:
    """调用 Google Lyria（动态优先最新 lyria-4 -> lyria-3.5 -> lyria-3-pro-preview）生成真实电影级纯器乐原声配乐。"""
    import base64
    import json
    import os
    import urllib.request
    from filmkit import google_models as gm

    key = (api_key or "").strip() or os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        try:
            from filmkit import storyboard as gs
            if gs.SECRET_FILE.is_file():
                key = gs.SECRET_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    if not key:
        raise RuntimeError("未配置 Gemini API Key，无法调用 Lyria 生成电影配乐")

    clean_prompt = (prompt or "").strip()
    if "instrumental" not in clean_prompt.lower() and "纯音乐" not in clean_prompt:
        clean_prompt += ", purely instrumental film score, no vocals, no singing"

    api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
    headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    if proxy_secret:
        headers["X-Proxy-Secret"] = proxy_secret

    explicit_m = (model or "").strip()
    candidates = gm.rank_lyria_models(key, explicit=explicit_m, api_base=api_base, proxy_secret=proxy_secret)
    body = {
        "contents": [{"parts": [{"text": clean_prompt}]}],
        "generationConfig": {"responseModalities": ["AUDIO", "TEXT"]},
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    last_err: Exception | None = None
    for try_model in candidates[:3]:
        url = f"{api_base}/v1beta/models/{try_model}:generateContent?key={key}"
        req = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            continue

        audio_bytes = b""
        mime = "audio/mpeg"
        note = ""
        for cand in data.get("candidates") or []:
            for part in (cand.get("content") or {}).get("parts") or []:
                if "text" in part and part["text"] and not part.get("thought"):
                    note = part["text"]
                inl = part.get("inlineData") or part.get("inline_data")
                if inl and inl.get("data"):
                    audio_bytes = base64.b64decode(inl["data"])
                    mime = inl.get("mimeType") or mime
                    break
            if audio_bytes:
                break
        if audio_bytes:
            out_path.write_bytes(audio_bytes)
            return {"path": str(out_path), "bytes": len(audio_bytes), "mime": mime, "model": try_model, "note": note[:200]}
        last_err = RuntimeError(f"Lyria ({try_model}) 未返回音频载荷: {note[:160]}")

    raise RuntimeError(f"Lyria 配乐生成失败（已尝试 {candidates[:3]}）: {last_err}")


# 电影级同场景连续底噪（Room Tone）预置：用极轻柔且跨镜不断开的真实空气底噪黏合剪辑切痕，避免切镜或台词停顿时露“死寂接缝”
ROOM_TONE_PRESETS: dict[str, dict[str, str]] = {
    # 温馨家庭/现代客厅空气感（低频温暖、人声核心区柔和避让）
    "warm_indoor": {
        "color": "pink",
        "amp": "0.028",
        "filter": "highpass=f=65,lowpass=f=1850,equalizer=f=320:t=q:w=1.2:g=2.0,equalizer=f=1200:t=q:w=1.0:g=-3.0,aecho=0.92:0.5:22:0.08",
    },
    # 写字楼/会议室/医院柔和中央空调低噪
    "office_ac": {
        "color": "brown",
        "amp": "0.036",
        "filter": "highpass=f=55,lowpass=f=1100,equalizer=f=115:t=q:w=1.8:g=3.2,equalizer=f=420:t=q:w=1.4:g=-2.5",
    },
    # 室外街景/城市远处空气感（极轻城市远噪，不抢人声）
    "street_distant": {
        "color": "pink",
        "amp": "0.032",
        "filter": "highpass=f=75,lowpass=f=2400,equalizer=f=240:t=q:w=1.0:g=2.5,equalizer=f=1800:t=q:w=1.2:g=-4.0,aecho=0.88:0.45:42:0.12",
    },
    # 深夜安静室内/微风呼吸空气感
    "night_quiet": {
        "color": "brown",
        "amp": "0.022",
        "filter": "highpass=f=48,lowpass=f=900,aecho=0.90:0.55:35:0.10",
    },
    # 窗外细雨室内氛围（柔和雨声高频滚降）
    "rain_window": {
        "color": "pink",
        "amp": "0.038",
        "filter": "highpass=f=180,lowpass=f=3600,equalizer=f=2200:t=q:w=1.1:g=-3.5,aecho=0.86:0.50:28|64:0.16|0.09",
    },
    # 酒店大堂/宽广走廊空气微混响
    "hall_air": {
        "color": "pink",
        "amp": "0.026",
        "filter": "highpass=f=60,lowpass=f=1600,aecho=0.84:0.62:48|96:0.22|0.12",
    },
    # 雨夜古战场/城头攻防氛围（低沉风雷雨幕底噪，避让中频人声确保战术口令清晰）
    "rain_battlefield": {
        "color": "pink",
        "amp": "0.045",
        "filter": "highpass=f=95,lowpass=f=3200,equalizer=f=1400:t=q:w=1.2:g=-5.0,equalizer=f=180:t=q:w=1.0:g=3.5,aecho=0.82:0.55:55|110:0.20|0.12",
    },
    # 宋代城头夜风呼啸氛围
    "wind_city_wall": {
        "color": "brown",
        "amp": "0.042",
        "filter": "highpass=f=55,lowpass=f=1400,equalizer=f=220:t=q:w=1.4:g=4.0,equalizer=f=1100:t=q:w=1.2:g=-4.5,aecho=0.80:0.58:62:0.18",
    },
    # 深夜军营篝火噼啪低噪
    "campfire_night": {
        "color": "pink",
        "amp": "0.030",
        "filter": "highpass=f=85,lowpass=f=2600,equalizer=f=1500:t=q:w=1.3:g=-4.0,aecho=0.88:0.48:30:0.10",
    },
}


def infer_room_tone_for_episode(shots: list[dict] | None, *, preset: str = "", explicit_tone: str = "auto") -> str:
    """根据剧集设置与分镜声学空间/场景文案自动推断最匹配的连续底噪类型；返回空串表示不铺底噪。"""
    raw = (explicit_tone or "auto").strip().lower()
    if raw in ("none", "off", "false", "0", ""):
        return ""
    if raw in ROOM_TONE_PRESETS:
        return raw

    # auto 模式：优先看分镜 voice_space 分布与剧情关键词
    spaces: list[str] = []
    blob_parts: list[str] = [preset or ""]
    for sh in (shots or []):
        if not isinstance(sh, dict):
            continue
        sp = (sh.get("voice_space") or "").strip().lower()
        if sp:
            spaces.append(sp)
        blob_parts.append(str(sh.get("prompt") or ""))
    blob = " ".join(blob_parts).lower()

    if any(k in blob for k in ("battlefield", "城墙", "城头", "战场", "烽火", "攻城", "雨夜城", "battlement")):
        return "rain_battlefield" if any(k in blob for k in ("rain", "雨")) else "wind_city_wall"
    if any(k in blob for k in ("campfire", "军营", "营帐", "篝火")):
        return "campfire_night"
    if any(k in blob for k in ("rain", "下雨", "雨夜", "细雨", "窗外雨")):
        return "rain_window"
    if spaces:
        if spaces.count("outdoor_street") >= max(1, len(spaces) // 2):
            return "street_distant"
        if spaces.count("hall_reverb") >= max(1, len(spaces) // 2):
            return "hall_air"
        if spaces.count("behind_door_ghost") or spaces.count("cemetery_outdoor"):
            return "night_quiet"
        if spaces.count("warm_living_room") >= 1:
            return "warm_indoor"
    if any(k in blob for k in ("office", "interview", "meeting", "公司", "面试", "办公室", "会议室", "医院")):
        return "office_ac"
    if any(k in blob for k in ("street", "market", "square", "街头", "马路", "菜市场", "户外")):
        return "street_distant"
    if any(k in blob for k in ("lobby", "corridor", "hotel", "大堂", "走廊", "酒店")):
        return "hall_air"
    if any(k in blob for k in ("night", "midnight", "深夜", "夜里", "凌晨")):
        return "night_quiet"
    return "warm_indoor"


def build_continuous_room_tone(
    ffmpeg: str,
    out_path: Path,
    *,
    tone: str = "warm_indoor",
    total_sec: float = 30.0,
    scene_segments: list[tuple[float, str]] | None = None,
) -> Path:
    """零依赖生成电影级同场景连续底噪轨（48kHz 立体声），同场景切镜 100% 不断开，仅在跨场景时做 0.35s 柔顺交叉淡化。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    dur = max(1.5, float(total_sec or 30.0))

    # 整理场景分段：合并相邻同类型底噪区间，确保同场景所有镜头共享一条完全连续的底噪
    merged: list[tuple[float, str]] = []
    if scene_segments:
        for seg_d, seg_t in scene_segments:
            sd = max(0.2, float(seg_d or 0.0))
            st = (seg_t or tone or "warm_indoor").strip().lower()
            if st not in ROOM_TONE_PRESETS:
                st = tone if tone in ROOM_TONE_PRESETS else "warm_indoor"
            if merged and merged[-1][1] == st:
                merged[-1] = (merged[-1][0] + sd, st)
            else:
                merged.append((sd, st))
    if not merged:
        tk = tone if tone in ROOM_TONE_PRESETS else "warm_indoor"
        merged = [(dur, tk)]

    ext = out_path.suffix.lower()
    codec_args = ["-c:a", "pcm_s16le"] if ext == ".wav" else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k"]

    if len(merged) == 1:
        seg_dur, tk = merged[0]
        eff_dur = max(dur, seg_dur)
        p = ROOM_TONE_PRESETS[tk]
        t_out = max(0.2, eff_dur - 0.6)
        flt = (
            f"anoisesrc=color={p['color']}:sample_rate=48000:amplitude={p['amp']}:duration={eff_dur:.3f}:seed=4207,"
            f"{p['filter']},"
            f"afade=t=in:st=0:d=0.45,afade=t=out:st={t_out:.3f}:d=0.60,"
            "aformat=sample_rates=48000:channel_layouts=stereo[out]"
        )
        vid.run([ffmpeg, "-y", "-v", "error", "-filter_complex", flt, "-map", "[out]"] + codec_args + [str(out_path)])
        return out_path

    # 多场景：逐段合成并以 0.35s 交叉淡化无痕衔接
    xfade = 0.35
    chains: list[str] = []
    for i, (seg_dur, tk) in enumerate(merged):
        p = ROOM_TONE_PRESETS[tk]
        # 除首段外每段补 xfade 余量，保持总时长准确
        gen_d = max(0.8, seg_dur + (xfade if i < len(merged) - 1 else 0.0))
        chains.append(
            f"anoisesrc=color={p['color']}:sample_rate=48000:amplitude={p['amp']}:duration={gen_d:.3f}:seed={4207 + i * 31},"
            f"{p['filter']},aformat=sample_rates=48000:channel_layouts=stereo[rt{i}]"
        )
    prev = "[rt0]"
    for i in range(1, len(merged)):
        nxt = f"[rtm{i}]"
        chains.append(f"{prev}[rt{i}]acrossfade=d={xfade:.2f}:c1=tri:c2=tri{nxt}")
        prev = nxt
    t_out = max(0.2, dur - 0.6)
    chains.append(f"{prev}atrim=0:{dur:.3f},afade=t=in:st=0:d=0.45,afade=t=out:st={t_out:.3f}:d=0.60[out]")
    vid.run([ffmpeg, "-y", "-v", "error", "-filter_complex", ";".join(chains), "-map", "[out]"] + codec_args + [str(out_path)])
    return out_path


def generate_remote_gpu_bgm(
    control_url: str,
    control_token: str,
    prompt: str,
    out_path: Path,
    *,
    duration_sec: float = 45.0,
    mood: str = "warm_drama",
    timeout: int = 240,
) -> dict:
    """调用自有云端 Colab GPU 控制端 /generate-bgm（开源 ACE-Step / MusicGen）生成本地免 Key 商用纯器乐配乐。"""
    import base64
    import json
    import urllib.request

    url = f"{str(control_url or '').strip().rstrip('/')}/generate-bgm"
    tok = str(control_token or "").strip()
    if not url.startswith("http") or not tok:
        raise RuntimeError("未配置云端 GPU 控制端地址或令牌")

    payload = json.dumps({
        "prompt": (prompt or "").strip(),
        "duration_sec": max(10.0, min(180.0, float(duration_sec or 45.0))),
        "mood": (mood or "warm_drama").strip(),
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {tok}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if not data.get("ok") or not data.get("audio_b64"):
        raise RuntimeError(str(data.get("error") or "云端 GPU 未返回配乐数据"))
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    raw = base64.b64decode(data["audio_b64"])
    out_path.write_bytes(raw)
    return {
        "path": str(out_path),
        "bytes": len(raw),
        "model": str(data.get("model") or "remote_gpu_bgm"),
        "engine": str(data.get("engine") or "remote_gpu"),
    }


def generate_remote_foley(
    control_url: str,
    control_token: str,
    video_path: Path,
    out_path: Path,
    *,
    prompt: str = "",
    timeout: int = 180,
) -> dict:
    """调用云端 GPU 控制端 /foley（如 MMAudio 视频条件拟音模型）按画面动作自动生成同步微音效。"""
    import base64
    import json
    import urllib.request

    url = f"{str(control_url or '').strip().rstrip('/')}/foley"
    tok = str(control_token or "").strip()
    vp = Path(video_path)
    if not url.startswith("http") or not tok or not vp.is_file():
        return {"applied": False, "reason": "missing_config_or_video"}

    payload = json.dumps({
        "video_b64": base64.b64encode(vp.read_bytes()).decode("ascii"),
        "prompt": (prompt or "subtle realistic live-action room foley and natural object movement").strip(),
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {tok}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok") or not data.get("audio_b64"):
            return {"applied": False, "reason": str(data.get("error") or "no_audio")}
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        raw = base64.b64decode(data["audio_b64"])
        out_path.write_bytes(raw)
        return {
            "applied": True,
            "path": str(out_path),
            "bytes": len(raw),
            "model": str(data.get("model") or "mmaudio"),
        }
    except Exception as exc:
        return {"applied": False, "reason": f"remote_error:{str(exc)[:140]}"}


def build_foley_track(
    ffmpeg: str,
    cues: list[dict],
    total_sec: float,
    out_path: Path,
    sfx_dir: Path,
) -> Path | None:
    """将整集精确毫秒级动作音效（Foley）事件表合成为单条 48kHz 立体声时间轴音轨，直接叠入成片混音。

    每条 cue 支持：
      - name / type: 音效名称或别名（如 bolt_rack / sniper_shot / banner_snap / thunder_crack / sub_impact）
      - file: 可选自定义 wav/mp3 文件路径（优先于内置合成）
      - time_sec: 在全片时间轴上的触发时刻（秒）
      - gain: 音量系数（默认 0.85，范围 0.05..2.0）
    """
    dur = max(0.5, float(total_sec or 0.0))
    resolved: list[tuple[Path, int, float]] = []
    for c in cues or []:
        if not isinstance(c, dict):
            continue
        custom_file = str(c.get("file") or "").strip()
        name = str(c.get("type") or c.get("name") or "").strip()
        wav_p: Path | None = None
        if custom_file and Path(custom_file).is_file():
            wav_p = Path(custom_file)
        elif name:
            wav_p = ensure_sfx(ffmpeg, name, sfx_dir)
        if not wav_p or not wav_p.is_file():
            continue
        t_sec = max(0.0, min(dur - 0.05, float(c.get("time_sec", 0.0))))
        gain = max(0.05, min(2.0, float(c.get("gain", 0.85))))
        resolved.append((wav_p, int(round(t_sec * 1000.0)), gain))

    if not resolved:
        return None

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={dur:.3f}"]
    chains: list[str] = ["[0:a]aformat=sample_rates=48000:channel_layouts=stereo[base]"]
    mix_labels = ["[base]"]
    for idx, (wav_p, delay_ms, gain) in enumerate(resolved, 1):
        cmd += ["-i", str(wav_p)]
        lbl = f"[c{idx}]"
        chains.append(
            f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={gain:.3f},adelay={delay_ms}|{delay_ms}{lbl}"
        )
        mix_labels.append(lbl)
    chains.append(
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
        f"atrim=0:{dur:.3f},alimiter=limit=0.94,aformat=sample_rates=48000:channel_layouts=stereo[out]"
    )
    cmd += ["-filter_complex", ";".join(chains), "-map", "[out]", "-c:a", "aac", "-b:a", "192k", str(out_p)]
    vid.run(cmd)
    return out_p if out_p.is_file() and out_p.stat().st_size > 1024 else None


# 动作/反转点状音效自动卡点规则（按优先级顺序匹配，越具体越靠前）
_IMPACT_SFX_RULES: tuple[tuple[str, float, str], ...] = (
    ("sword_draw", 0.72, r"draw(?:s|ing)?\s+(?:[a-z]+\s+){0,3}(?:sword|blade|dagger|knife|saber)|unsheath|拔刀|拔剑|亮剑|出鞘|抽刀|刀锋出鞘|寒光出鞘"),
    (
        "glass_shatter",
        0.76,
        r"(?<!composure\s)(?<!calm\s)(?<!mask\s)(?<!silence\s)(?:shatter|smash)(?:es|s|ing|ed)?\s+(?:[a-z]+\s+){0,2}(?:cup|teacup|glass\b(?!es)|window|mirror|bowl|vase|goblet|porcelain|bottle)"
        r"|(?:cup|teacup|glass\b(?!es)|window|mirror|bowl|vase|goblet|porcelain|bottle)\s+shatter(?:s|ing|ed)?"
        r"|摔杯|砸碎(?:茶杯|瓷杯|酒盏|玻璃|花瓶|碗)|瓷杯碎|酒盏落地|玻璃碎裂|杯盏碎裂",
    ),
    ("door_burst", 0.78, r"(?:kick|burst|slam|ram|barge)(?:s|ed|ing)?\s+(?:open\s+)?(?:[a-z]+\s+){0,3}door|踹门|撞门|破门|一脚踢开|撞开大门|砰地推开"),
    ("desk_slam", 0.76, r"(?:slam|bang|pound|slap)(?:s|ed|ing)?\s+(?:[a-z]+\s+){0,3}(?:palm|hand|fist|seal|bamboo|slip|document|contract|folder|table|desk)|拍案|拍桌|重重拍|重拍木案|狠拍|一巴掌拍|重砸案几|摔简"),
    ("armor_clang", 0.68, r"(?:armor|blade|sword|metal|chain|shackle|iron).{0,24}(?:clang|clash|clank|rattle)|兵器相交|刀剑相撞|甲胄碰撞|铁链哗啦|铁甲铿锵"),
    (
        "thunder_crack",
        0.74,
        r"(?<!like\s)(?<!as\s)(?<!a\s)\bthunder(?:clap|bolt)\b(?:\s+(?:cracks?|booms?|roars?|overhead))|lightning\s+(?:bolt|flash|strike)\s+(?:splits?|illuminates?|flashes?)|(?<!如)(?<!似)(?<!晴天)(?:夜空惊雷|雷声轰鸣|电闪雷鸣)",
    ),
    ("door_open", 0.56, r"(?:push|creak|slide|pull)(?:es|s|ed|ing)?\s+(?:open\s+)?(?:[a-z]+\s+){0,3}door|门栓|推开门|木门吱呀|吱呀推开"),
    ("paper_rustle", 0.48, r"(?:unroll|unfold|flip|rustl|hand)(?:s|ed|ing)?\s+(?:[a-z]+\s+){0,3}(?:bamboo\s+slip|scroll|letter|contract|ledger|document|envelope|tally)|竹简|木牍|展开密信|翻账|账册|信封|契约|虎符"),
    ("heartbeat", 0.52, r"heartbeat|heart\s+pounding|pulse\s+rac|心跳|窒息|呼吸一滞"),
)

_CLIFFHANGER_SFX_EMOTIONS = frozenset({"climax", "twist", "reveal", "confrontation", "tension", "suspense", "peak", "shock"})
_WARM_SFX_EMOTIONS = frozenset({"warm", "heal", "resolution", "outro"})


def infer_beat_impact_sfx_timeline(
    shots: list[dict],
    shot_starts: list[float],
    durations: list[float],
    *,
    min_gap_sec: float = 2.0,
    max_cues: int = 10,
    default_gain: float = 0.72,
    existing_cues: list[dict] | None = None,
    ending_style: str = "auto",
) -> list[dict]:
    """根据逐场/逐拍的动作、拟音与情绪自动推导瞬态动作点状音效时间轴（不与手写 foley_cues 冲突，节制卡点防吵闹）。

    - 自动覆盖 H3 整场戏 `beats`（按 `shot_start + beat.at` 精准毫秒卡点）与平铺单镜分镜；
    - 识别拔刀/摔杯/踹门/拍案/兵器撞击/翻卷/推门等高频物理冲击，以及反转/高潮切点的克制低频 `sub_impact`；
    - 当结尾判定为悬念硬切砸黑（`smash_black` 或 `auto` 且末场属紧张/反转/高潮情绪）时，在末帧硬切处补一条克制的 `end_slam` 收束重音。
    """
    import re as _re

    if not shots or not shot_starts or not durations:
        return []

    existing_times = [
        float(c.get("time_sec", 0.0))
        for c in (existing_cues or [])
        if isinstance(c, dict) and c.get("time_sec") is not None
    ]
    total_end = max(
        (float(st) + float(du) for st, du in zip(shot_starts, durations)),
        default=0.0,
    )
    candidates: list[tuple[int, float, str, float]] = []  # (priority, time_sec, sfx_name, gain)
    compiled_rules = [(name, gain, _re.compile(pat, _re.IGNORECASE)) for name, gain, pat in _IMPACT_SFX_RULES]
    scale = max(0.3, min(1.5, float(default_gain) / 0.72))

    last_emo = ""
    for si, s in enumerate(shots):
        if not isinstance(s, dict) or si >= len(shot_starts) or si >= len(durations):
            continue
        st_i = float(shot_starts[si])
        dur_i = float(durations[si])
        sc_emo = str(s.get("emotion") or "").strip().lower()
        if sc_emo:
            last_emo = sc_emo
        sc_sound = str(s.get("sound") or "").strip()
        beats = [b for b in (s.get("beats") or []) if isinstance(b, dict)]

        if beats:
            beat_matched_any = False
            for bi, b in enumerate(beats):
                b_at = max(0.0, min(max(0.0, dur_i - 0.15), float(b.get("at") or 0.0)))
                t_abs = round(st_i + b_at + (0.12 if bi == 0 and b_at < 0.05 else 0.05), 3)
                blob = " ".join(
                    str(b.get(k) or "") for k in ("action", "micro_acting", "camera", "line")
                )
                if bi == 0:
                    blob = f"{blob} {sc_sound}"
                hit_name = ""
                hit_gain = 0.0
                for name, g, rx in compiled_rules:
                    if rx.search(blob):
                        hit_name, hit_gain = name, g
                        break
                if hit_name:
                    beat_matched_any = True
                    prio = 3 if hit_name in ("sword_draw", "glass_shatter", "door_burst", "desk_slam", "thunder_crack") else 2
                    candidates.append((prio, t_abs, hit_name, round(min(0.92, hit_gain * scale), 3)))
                elif bi == len(beats) - 1 and sc_emo in ("reveal", "twist", "climax", "peak") and b_at >= 1.0:
                    candidates.append((2, round(st_i + b_at, 3), "sub_impact", round(min(0.75, 0.60 * scale), 3)))
            if not beat_matched_any and sc_emo in ("reveal", "twist", "climax", "peak") and st_i >= 1.5:
                candidates.append((1, round(st_i + 0.06, 3), "sub_impact", round(min(0.72, 0.58 * scale), 3)))
            elif not beat_matched_any and sc_emo in _WARM_SFX_EMOTIONS and si == len(shots) - 1 and st_i >= 1.5:
                candidates.append((1, round(st_i + 0.20, 3), "warm_chime", round(min(0.55, 0.44 * scale), 3)))
        else:
            blob = " ".join(
                str(s.get(k) or "") for k in ("action", "prompt", "sound", "line", "dialogue", "acting")
            )
            hit_name = ""
            hit_gain = 0.0
            for name, g, rx in compiled_rules:
                if rx.search(blob):
                    hit_name, hit_gain = name, g
                    break
            if hit_name:
                prio = 3 if hit_name in ("sword_draw", "glass_shatter", "door_burst", "desk_slam", "thunder_crack") else 2
                candidates.append((prio, round(st_i + min(0.25, dur_i * 0.15), 3), hit_name, round(min(0.92, hit_gain * scale), 3)))
            elif sc_emo in ("reveal", "twist", "climax", "peak") and st_i >= 1.5:
                candidates.append((1, round(st_i + 0.05, 3), "sub_impact", round(min(0.72, 0.58 * scale), 3)))
            elif sc_emo in _WARM_SFX_EMOTIONS and si == len(shots) - 1 and st_i >= 1.5:
                candidates.append((1, round(st_i + 0.18, 3), "warm_chime", round(min(0.55, 0.44 * scale), 3)))

    # 悬念硬切砸黑片尾卡点重击（仅在末场为紧张/反转/高潮或显式指定 smash_black 时触发）
    es = str(ending_style or "auto").strip().lower()
    want_cliff_sting = (es == "smash_black") or (es == "auto" and last_emo in _CLIFFHANGER_SFX_EMOTIONS)
    if want_cliff_sting and total_end >= 3.0:
        end_t = round(max(0.0, total_end - 0.18), 3)
        if not any(abs(end_t - et) < 1.0 for et in existing_times):
            candidates.append((4, end_t, "end_slam", round(min(0.76, 0.64 * scale), 3)))

    # 高优先级先占位，保证关键冲击/砸黑重音不被次要翻纸声挤掉，同时严格遵守 min_gap_sec 与 max_cues 上限
    gap = max(0.5, float(min_gap_sec))
    cap = max(1, int(max_cues))
    chosen: list[dict] = []
    occupied = list(existing_times)
    for _prio, t_sec, name, gain in sorted(candidates, key=lambda x: (-x[0], x[1])):
        if len(chosen) >= cap:
            break
        if t_sec < 0.0 or (total_end > 0.2 and t_sec > total_end - 0.05):
            continue
        if any(abs(t_sec - ot) < 1.2 for ot in existing_times):
            continue
        if any(abs(t_sec - ot) < gap for ot in occupied):
            continue
        chosen.append({"type": name, "file": "", "time_sec": t_sec, "gain": gain, "auto": True})
        occupied.append(t_sec)

    chosen.sort(key=lambda c: float(c["time_sec"]))
    return chosen
