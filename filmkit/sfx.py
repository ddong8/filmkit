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
}


def ensure_sfx(ffmpeg: str, name: str, sfx_dir: Path) -> Path | None:
    """获取指定名称的 SFX 音频路径；优先用户放入的自定义 wav/mp3，否则用 FFmpeg 自动合成缓存。"""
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
    recipe = SFX_RECIPES.get(key)
    if not recipe:
        return None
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


def generate_lyria_bgm(prompt: str, out_path: Path, *, api_key: str = "",
                       model: str = "lyria-3-pro-preview", timeout: int = 180) -> dict:
    """调用 Google Lyria 3 Pro / Clip 生成真实电影级管弦/民乐纯器乐原声配乐并写入 out_path。"""
    import base64
    import json
    import os
    import urllib.request

    key = (api_key or "").strip() or os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        try:
            from scripts import gen_storyboard as gs
            if gs.SECRET_FILE.is_file():
                key = gs.SECRET_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    if not key:
        raise RuntimeError("未配置 Gemini API Key，无法调用 Lyria 3 生成电影配乐")

    clean_prompt = (prompt or "").strip()
    if "instrumental" not in clean_prompt.lower() and "纯音乐" not in clean_prompt:
        clean_prompt += ", purely instrumental film score, no vocals, no singing"

    api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
    url = f"{api_base}/v1beta/models/{model}:generateContent?key={key}"
    body = {
        "contents": [{"parts": [{"text": clean_prompt}]}],
        "generationConfig": {"responseModalities": ["AUDIO", "TEXT"]},
    }
    headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    if proxy_secret:
        headers["X-Proxy-Secret"] = proxy_secret
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"),
        headers=headers, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    audio_bytes = b""
    mime = "audio/mpeg"
    note = ""
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            if "text" in part and part["text"]:
                note = part["text"]
            inl = part.get("inlineData") or part.get("inline_data")
            if inl and inl.get("data"):
                audio_bytes = base64.b64decode(inl["data"])
                mime = inl.get("mimeType") or mime
                break
        if audio_bytes:
            break
    if not audio_bytes:
        raise RuntimeError(f"Lyria 3 ({model}) 未返回音频载荷: {note[:160]}")
    out_path.write_bytes(audio_bytes)
    return {"path": str(out_path), "bytes": len(audio_bytes), "mime": mime, "model": model, "note": note[:200]}
