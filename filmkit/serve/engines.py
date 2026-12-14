"""多引擎生成适配层:
1) 中文角色配音试听 (IndexTTS 2/2.5 / CosyVoice 3 / Fish Speech / OpenAI 兼容 TTS / edge-tts)
2) 剧本/大纲 AI 拆镜 (Gemini 动态选型 / OpenAI 兼容网关如 oneapi: Claude / DeepSeek / Qwen)
3) 多引擎生图 (Nano Banana Pro / Seedream 4.5-5.0 / FLUX.2，支持多参考图锁角色)
4) 单镜视频生成 (ComfyUI MiniMax-H3 原生音画 / Google Gemini Omni 多图原照锁脸 reference_to_video / 商业视频网关 Kling 3.0 / Seedance 2.5 / Veo 3.1)
5) 远端 ComfyUI 连通性探测 & OpenAI 网关可用模型列表动态拉取
"""
import asyncio
import base64
import json
import mimetypes
import os
import re
import shutil
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from scripts import gen_storyboard as gs

CURATED_VOICES = [
    {"id": "Orus", "label": "Orus (Gemini棚录·沉稳冷峻青年男)", "gender": "male"},
    {"id": "Algenib", "label": "Algenib (Gemini棚录·沙哑沧桑长者男)", "gender": "male"},
    {"id": "Charon", "label": "Charon (Gemini棚录·深沉悬疑旁白男)", "gender": "male"},
    {"id": "Fenrir", "label": "Fenrir (Gemini棚录·热血张力青年男)", "gender": "male"},
    {"id": "Achernar", "label": "Achernar (Gemini棚录·轻柔空灵诡异女)", "gender": "female"},
    {"id": "Despina", "label": "Despina (Gemini棚录·温润清澈女主)", "gender": "female"},
    {"id": "Kore", "label": "Kore (Gemini棚录·冷艳果断御姐)", "gender": "female"},
    {"id": "zh-CN-YunjianNeural", "label": "云健 (edge·青年男·热血/侠气)", "gender": "male"},
    {"id": "zh-CN-YunxiNeural", "label": "云希 (edge·少年男·清朗/旁白)", "gender": "male"},
    {"id": "zh-CN-YunyangNeural", "label": "云扬 (edge·沉稳男·厚重/长者)", "gender": "male"},
    {"id": "zh-CN-YunxiaNeural", "label": "云夏 (edge·正太/少年感)", "gender": "male"},
    {"id": "zh-CN-XiaoxiaoNeural", "label": "晓晓 (edge·青年女·自然通用)", "gender": "female"},
    {"id": "zh-CN-XiaoyiNeural", "label": "晓伊 (edge·少女·灵动/情绪强)", "gender": "female"},
    {"id": "zh-CN-liaoning-XiaobeiNeural", "label": "晓北 (edge·东北女声·喜剧)", "gender": "female"},
]


def _resolve_endpoint(base_url: str, suffix: str) -> str:
    base = (base_url or "").strip().rstrip("/")
    if base.endswith(suffix):
        return base
    if re.search(r"/v\d+$", base):
        return f"{base}{suffix}"
    return f"{base}/v1{suffix}"


def is_volc_ark_video_settings(settings: dict[str, Any] | None) -> bool:
    """判断当前视频引擎配置是否命中火山方舟 Ark (Seedance) 异步任务协议。"""
    st = settings or {}
    if (st.get("video_i2v_engine") or "").strip() != "openai_compat":
        return False
    base = (st.get("video_api_base_url") or "").strip().lower()
    if not base:
        return False
    if any(
        tok in base
        for tok in ("volces.com", "volcengine.com", "bytepluses.com", "/contents/generations/tasks")
    ):
        return True
    if "/api/v3" in base:
        model = (st.get("video_api_model") or "").strip().lower()
        if not model or any(k in model for k in ("seedance", "doubao", "dreamina")):
            return True
    return False


def _extract_json_block(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", raw, re.S)
    if m:
        raw = m.group(1)
    else:
        s, e = raw.find("{"), raw.rfind("}")
        if s >= 0 and e > s:
            raw = raw[s : e + 1]
    return json.loads(raw)


def list_openai_models(base_url: str, api_key: str) -> list[str]:
    """从 OpenAI 兼容网关 (/v1/models) 动态拉取可用模型列表，避免硬编码。"""
    url = _resolve_endpoint(base_url, "/models")
    headers = {"Accept": "application/json"}
    if (api_key or "").strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:240]
        raise RuntimeError(f"拉取模型列表失败 ({e.code}): {body}") from e
    items = data.get("data") or []
    ids = sorted({str(it.get("id") or "").strip() for it in items if isinstance(it, dict) and it.get("id")})
    return ids


async def synth_preview_tts(
    text: str,
    voice: str,
    out_path: Path,
    rate: str = "+0%",
    pitch: str = "+0Hz",
    settings: dict[str, Any] | None = None,
    voice_ref_path: Path | None = None,
    emotion: str = "",
) -> tuple[Path, str]:
    """为单句对白生成可直接在浏览器播放的音频文件，支持 IndexTTS 2/2.5、CosyVoice 3、Fish Speech、OpenAI TTS 与 edge-tts。"""
    clean = text.strip()
    for sep in ("：", ":"):
        if sep in clean:
            _, clean = clean.split(sep, 1)
            clean = clean.strip()
            break
    if not clean:
        raise ValueError("台词内容为空，无法试听")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    st = settings or {}
    tts_engine = (st.get("tts_engine") or "edge_tts").strip()
    if tts_engine in ("native_h3", "native", "none"):
        tts_engine = (st.get("tts_fallback_engine") or "edge_tts").strip() or "edge_tts"
    if tts_engine == "gemini_tts":
        from filmkit import video as vid
        from filmkit.pipeline.dialogue import _resolve_gemini_api_key, _resolve_gemini_voice
        import wave

        api_key = _resolve_gemini_api_key({"tts_api_key": st.get("tts_api_key")})
        if not api_key:
            raise RuntimeError("gemini_tts 缺少 Gemini API Key")
        model = (st.get("tts_model") or "gemini-3.1-flash-tts-preview").strip()
        if "tts" not in model.lower():
            model = "gemini-3.1-flash-tts-preview"
        g_voice = _resolve_gemini_voice(voice, "")
        prompt = f"Speak {emotion.strip()}: {clean}" if (emotion or "").strip() else f"Speak in an expressive cinematic Mandarin drama voice: {clean}"
        api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
        url = f"{api_base}/v1beta/models/{model}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": g_voice}}},
            },
        }
        headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
        proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
        if proxy_secret:
            headers["X-Proxy-Secret"] = proxy_secret
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        pcm = b""
        for p in ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
            inl = p.get("inlineData") or p.get("inline_data")
            if inl and inl.get("data"):
                pcm = base64.b64decode(inl["data"])
                break
        if len(pcm) <= 2048:
            raise RuntimeError("Gemini TTS 返回空音频")
        raw_wav = out_path.with_suffix(".raw.wav")
        with wave.open(str(raw_wav), "wb") as wf:
            wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(24000); wf.writeframes(pcm)
        ffmpeg = vid.find_ffmpeg(None)
        vid.run([ffmpeg, "-y", "-v", "error", "-i", str(raw_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)])
        raw_wav.unlink(missing_ok=True)
        return out_path, f"gemini_tts:{model}:{g_voice}"

    if tts_engine in ("indextts", "cosyvoice3", "fish_speech", "openai_tts") and (st.get("tts_base_url") or "").strip():
        base_url = st["tts_base_url"].strip().rstrip("/")
        api_key = (st.get("tts_api_key") or "").strip()
        default_model = (
            "indextts-2.5" if tts_engine == "indextts"
            else "cosyvoice-3.0" if tts_engine == "cosyvoice3"
            else "fish-speech-s1" if tts_engine == "fish_speech"
            else "tts-1"
        )
        model = (st.get("tts_model") or default_model).strip()
        if base_url.endswith(("/audio/speech", "/tts", "/synthesize", "/inference")):
            url = base_url
        else:
            url = _resolve_endpoint(base_url, "/audio/speech")
        payload: dict[str, Any] = {
            "model": model,
            "input": clean,
            "voice": voice or "alloy",
            "response_format": "mp3",
        }
        if emotion:
            payload["emotion"] = emotion
        if voice_ref_path and voice_ref_path.is_file():
            payload["reference_audio_b64"] = base64.b64encode(voice_ref_path.read_bytes()).decode("ascii")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        def _call():
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                out_path.write_bytes(resp.read())

        await asyncio.to_thread(_call)
        return out_path, f"{tts_engine}:{model}"

    import edge_tts

    comm = edge_tts.Communicate(
        clean,
        voice or "zh-CN-YunxiNeural",
        rate=(rate or "+0%").strip(),
        pitch=(pitch or "+0Hz").strip(),
    )
    with open(out_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
    return out_path, f"edge_tts:{voice or 'zh-CN-YunxiNeural'}"


def _call_openai_compat_storyboard(prompt: str, settings: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    base_url = (settings.get("llm_base_url") or "").strip()
    api_key = (settings.get("llm_api_key") or "").strip()
    model = (settings.get("llm_model") or "").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置拆镜网关的 Base URL 或 API Key，请先在「引擎设置」填写。")
    if not model:
        models = list_openai_models(base_url, api_key)
        if not models:
            raise RuntimeError("拆镜网关未返回可用模型，请在「引擎设置」手动填写模型名。")
        model = models[0]
    url = _resolve_endpoint(base_url, "/chat/completions")
    payload = {
        "model": model,
        "temperature": 0.65,
        "messages": [
            {
                "role": "system",
                "content": "You are a top anime/comic film director. Return strict valid JSON only, without markdown explanation.",
            },
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"拆镜网关请求失败 ({e.code}): {body}") from e
    msg = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    if not msg.strip():
        raise RuntimeError("拆镜网关返回内容为空。")
    return model, _extract_json_block(msg)


# 通用中国本土化人物与生活场景强约束（彻底纠偏 AI 默认混血脸/韩系网红脸/欧式精装样板房）
CHINESE_LOCALIZATION_PROMPT = (
    "authentic everyday native mainland Han Chinese faces with natural ordinary non-influencer appearance, "
    "soft natural East Asian brow ridge and moderate nose bridge, natural monolid or inner-double eyelids, "
    "warm natural Chinese yellow-undertone skin with subtle pores and realistic age details, "
    "everyday mainland Chinese hairstyles and grounded domestic clothing, "
    "authentic lived-in mainland Chinese everyday environments with real local Chinese details and signage, "
    "zero Eurasian or mixed-race deep-set eyes, zero Korean plastic-surgery V-chin idol look, "
    "zero Westernized marble mansion or sterile European interior"
)

PROJECT_PRESETS: dict[str, dict[str, str]] = {
    "chinese_viral_skit": {
        "label": "中国化爆梗短视频（1-2分钟高完播推荐）",
        "style": (
            "grounded contemporary mainland Chinese slice-of-life comedy and twist short video shot on Sony FX6 and ARRI Alexa Mini "
            "with 35mm and 50mm documentary-cinema primes, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "realistic human skin micro-texture, subtle pores, zero airbrushing or beauty-filter smoothing, "
            "tactile everyday woven fabrics and real cluttered local props (ceramic mugs, insulated flasks, phones, neighborhood groceries, Chinese office desks), "
            "story-driven natural lighting with organic shadow falloff, candid lively relatable micro-expressions and comedic timing, "
            "subtle organic 35mm film grain, true live-action handheld photography"
        ),
        "subtitle_preset": "skit_variety",
    },
    "live_action_drama": {
        "label": "真人写实微故事（国产 S+ 实拍级）",
        "style": (
            "high-budget contemporary mainland Chinese S+ streaming television drama shot on ARRI Alexa Mini and Sony FX6 "
            "with 35mm, 50mm, and 85mm cinema prime lenses, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "realistic human skin micro-texture, subtle pores, fine natural expression lines, and organic skin tone variation, "
            "zero airbrushing or beauty-filter smoothing, natural unstyled hair texture and tactile real woven fabrics, "
            "lived-in realistic everyday Chinese interiors with practical props and foreground depth, "
            "story-driven natural lighting with organic shadow falloff, restrained candid micro-expressions, "
            "subtle organic 35mm film grain, true live-action cinematography, no Western-stereotype Asian features"
        ),
        "subtitle_preset": "cinema_sub",
    },
    "urban_romance": {
        "label": "都市生活情感（中国实拍质感）",
        "style": (
            "contemporary mainland Chinese urban life television cinematography (Tencent/iQIYI S+ live-action look), "
            "shot on Sony FX6 cinema camera with 35mm and 50mm cinema primes, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "realistic human skin micro-texture, subtle pores, understated natural makeup, and organic facial planes, "
            "zero plastic gloss or beauty-filter skin smoothing, authentic lived-in mainland Chinese apartments, tea shops, and offices "
            "with real everyday props and foreground depth, story-driven natural daylight or warm practical interior lighting, "
            "restrained candid human micro-expressions, subtle 35mm film grain, true live-action footage"
        ),
        "subtitle_preset": "manga_gold",
    },
    "costume_drama": {
        "label": "古装国风实拍（东方写实美学）",
        "style": (
            "high-budget Chinese historical costume television drama shot on ARRI Alexa LF cinema camera with anamorphic prime lenses, "
            "authentic live-action native Han Chinese actors with natural East Asian bone structure, soft brow ridge, "
            "realistic human skin micro-texture and subtle pores, zero mixed-race features or airbrushed CGI look, "
            "tactile real silk, linen, and hand-stitched embroidery textures, authentic weathered Chinese grey-brick courtyard and wooden architectural details, "
            "story-driven natural daylight, mist, or warm candlelight with organic shadow falloff, restrained human micro-expressions, "
            "subtle 35mm film grain, true live-action cinematography"
        ),
        "subtitle_preset": "manga_gold",
    },
    "guofeng_xuanhuan_epic": {
        "label": "国风玄幻漫剧（华丽 2.5D/3D 燃向）",
        "style": (
            "ultra-detailed 2.5D/3D Chinese xuanhuan dark-fantasy donghua illustration and Unreal Engine 5 cinematic CGI style, "
            "handsome sharp-featured East Asian martial youth aesthetics, silky flowing ink-black hair and fluttering crimson silk ribbons, "
            "intricate obsidian-black and antique-gold brocade battle robes with embroidered auspicious deer and cloud motifs, sculpted gilded shoulder armor and ruby accents, "
            "sweeping moonlit midnight clouds, glowing traditional Chinese watchtower roofs, drifting crimson plum blossom petals and fiery golden embers, "
            "dramatic cool silver moonlight rim-lighting paired with warm lantern glow, hyper-detailed fabric weave and metallic specular highlights, epic vertical anime film framing"
        ),
        "subtitle_preset": "manga_gold",
    },
    "guofeng_3d_dark": {
        "label": "暗黑国风 3D（清冷权谋美型）",
        "style": (
            "semi-realistic 3D Chinese historical dark-aesthetic CGI film style (high-end donghua / Unreal Engine 5 cinematic rendering), "
            "ethereal cold-jade East Asian aristocratic beauty with sharp dark phoenix eyes, tousled glossy ink-black long hair, "
            "obsidian silk robes with subtle silver-thread cloud embroidery, classical Chinese rosewood furniture and misty ink-wash mountain screen backdrop, "
            "cool atmospheric window daylight with soft volumetric dust motes and refined moody shadows, silky hair physics and ultra-crisp fabric embroidery"
        ),
        "subtitle_preset": "cinema_sub",
    },
    "suspense_anime": {
        "label": "悬疑暗黑国漫（爆款漫剧）",
        "style": "dark Chinese supernatural anime comic style, moody volumetric lighting, crisp ink linework, cinematic suspense framing, rich shadows, masterpiece",
        "subtitle_preset": "manga_gold",
    },
}

_SCALE_PROMPT_MAP = {
    "wide": "wide establishing shot, full environment visible",
    "medium": "medium waist-up shot, clear body language",
    "closeup": "tight close-up portrait, expressive eyes and facial emotion",
    "extreme_closeup": "extreme macro close-up detail shot, intense dramatic focus",
    "ots": "over-the-shoulder shot-reverse-shot framing, cinematic dialogue angle",
}

_ANGLE_PROMPT_MAP = {
    "eye_level": "eye-level camera angle",
    "low_angle": "dramatic low-angle camera looking up",
    "high_angle": "high-angle camera looking down",
    "dutch": "tilted Dutch angle for psychological tension",
}


def compose_shot_prompt(style: str, prompt: str, shot_scale: str = "", camera_angle: str = "") -> str:
    """把项目全局画风、景别、机位角度与单镜描述拼成高一致性影视级 Prompt。"""
    parts = [
        (style or "").strip(),
        _SCALE_PROMPT_MAP.get((shot_scale or "").strip(), ""),
        _ANGLE_PROMPT_MAP.get((camera_angle or "").strip(), ""),
        (prompt or "").strip(),
    ]
    return ", ".join(p for p in parts if p)


def run_ai_breakdown(
    story_text: str,
    num_shots: int,
    characters: list[dict[str, Any]],
    engine: str,
    aspect: str,
    settings: dict[str, Any],
    preset: str = "",
) -> tuple[str, dict[str, Any]]:
    """调用 Gemini 或 OpenAI 兼容网关（oneapi / Claude / DeepSeek / Qwen）把故事拆成结构化短剧/漫剧分镜 JSON。"""
    char_dict = {c["name"]: {"look": c.get("look", ""), "voice": c.get("voice", "")} for c in characters}
    prompt = gs._build_prompt(story_text, num_shots, char_dict, engine, aspect)
    preset_key = (preset or "chinese_viral_skit").strip() or "chinese_viral_skit"
    skit_addon = (
        "[1-2 Minute Viral Punchline Skit Pacing (Weixin Channels High-Completion Rule)]\n"
        "- STRICT TOTAL RUNTIME: Keep the ENTIRE video tightly within 60–110 seconds (1 to 2 minutes max, ~10–18 snappy shots). Never drag scenes or pad exposition.\n"
        "- 3-Beat Viral Twist Structure:\n"
        "  1) 0–10s Hook: Open IMMEDIATELY in the middle of an absurd/relatable Chinese everyday conflict or sharp one-liner — zero slow greetings.\n"
        "  2) 10–70s Escalation: Build logical comedic misunderstanding with a quick beat/laugh every 20–25s so viewers think they predicted the ending.\n"
        "  3) 70–110s Punchline Twist & Crisp Outro: Drop an unexpected-yet-logical reversal punchline (大爆梗反转) and cut cleanly on a funny deadpan reaction or comment-bait zinger — NEVER preach or lecture.\n"
        "- Fast snappy cut rhythm: keep dialogue shots 3.0–5.5 seconds (8–18 sharp colloquial Chinese chars) and reaction/prop beats 2.0–3.5 seconds.\n"
        if preset_key == "chinese_viral_skit"
        else ""
    )
    drama_addon = (
        "\n\n[Short-Video Multi-Camera Directing Rules]\n"
        f"Project genre preset: {preset_key}.\n"
        "For EVERY shot in the JSON `shots` array, ALSO include these directorial fields:\n"
        "- `shot_scale`: one of `wide`, `medium`, `closeup`, `extreme_closeup`, `ots` (alternate wide establishing -> OTS shot/reverse-shot -> close-up reactions for real pacing)\n"
        "- `camera_angle`: one of `eye_level`, `low_angle`, `high_angle`, `dutch`\n"
        "- `lip_sync`: boolean (`true` when a character speaks on-camera in `closeup`/`medium`/`ots`, `false` for voiceover/establishing shots)\n"
        "- `link_prev`: boolean (`true` when this shot continues directly in the exact same location & action from the previous shot)\n"
        "- `acting`: concise Chinese/English vocal acting direction for MiniMax-H3 / TTS (e.g. `一本正经憋笑，接地气口语` or `deadpan earnest yet ironic`)\n"
        "- `duration`: vary shot pacing organically — `3.0`–`5.5` seconds for punchy conversational dialogue shots (8–20 Chinese chars, ~5.0 chars/sec + 1.0s natural breath) and `2.0`–`3.5` seconds for silent reaction/insert/establishing beats (never robotic equal durations or long 30-char stage recitations)\n"
        "- `voice_space`: one of `indoor_room`, `close_whisper`, `behind_door_ghost`, `cemetery_outdoor`, `dry`\n"
        "- `transition`: one of `cut`, `flash`, `fade`\n"
        "- `sfx`: optional sound cue (`page_turn`, `flashlight_click`, `midnight_bell`, `bulb_buzz`, `knock_3`, `heartbeat`, `horror_boom`, `lock_slide,riser_cut`, or empty string)\n"
        "For live-action Chinese videos, describe characters as real ordinary mainland Chinese people photographed on location with ARRI Alexa / Sony FX6 cinema lenses (authentic natural human skin texture with subtle pores and creases, natural everyday hair and woven fabric texture, lived-in Chinese interiors with real practical props, candid relatable micro-expressions — NEVER airbrushed doll-like beauty-filter skin, sterile empty showrooms, or exaggerated cartoon shock).\n"
        "[Authentic Mainland Chinese Character & Environment Localization]\n"
        "- Every character `look` and shot `prompt` MUST specify genuine everyday native Han Chinese facial features (ordinary relatable non-influencer appearance, soft natural brow ridge and moderate nose bridge, natural monolid or inner-double eyelids, warm natural Chinese skin tone, age-appropriate everyday Chinese hairstyles & clothing) — strictly forbid mixed-race/Eurasian deep-set eyes, Korean plastic-surgery V-chin idol looks, or Western fashion-model styling.\n"
        "- Ground EVERY location in authentic mainland Chinese daily life (Chinese apartment living room with tiled floors/tea table, neighborhood grocery/vegetable market, local diner/tea house, Chinese company pantry/cubicle, community park/square, everyday Chinese props like stainless insulated flasks, ceramic tea cups, Chinese smartphone screens, Chinese street signs) — NEVER generic Western marble mansions or European moldings.\n"
        + skit_addon
        + "[Story-Driven Lighting & Visual Atmosphere]\n"
        "- Choose time of day, lighting key, and color atmosphere strictly according to the specific plot, genre, and scene mood (e.g., bright sunlit daylight for warm/modern daytime conflicts; atmospheric low-key, warm practical lamps, rain, neon, or candlelight for suspense, mystery, or emotional night scenes) — never force a single global bright or dark look.\n"
        "- Whether a scene is high-key or low-key, keep characters' faces clearly legible with well-shaped cinematic key/rim lighting and avoid muddy, flat underexposure.\n"
        "[Cinema Blocking & Eye-Line Rules (CRITICAL — NO Mugshot Lineups)]\n"
        "- NEVER place two characters standing stiffly side-by-side staring straight into the camera like cut-out portraits.\n"
        "- Use real television drama blocking with foreground/midground depth, natural interpersonal proximity (allies/couples stand close or angled together; rivals confront across a table via Over-The-Shoulder OTS framing where one character's blurred shoulder anchors the foreground edge while focus locks onto the speaker across from them).\n"
        "- Enforce matched eye-lines (180-degree rule): characters look off-camera toward their scene partner or at each other — NEVER have a defeated rival stand awkwardly behind the seated protagonist staring blankly forward.\n"
        "[Natural Live-Action De-AI Directing Rules]\n"
        "- Everyday colloquial dialogue: write short, sharp spoken Mandarin lines with realistic breath pauses and interruptions; avoid literary essays or overly uniform sentence lengths.\n"
        "- Physical micro-actions while speaking: anchor characters in real lived-in spaces with tangible micro-actions (setting a cup down, checking a phone, turning slightly, folding a document, natural blinking and subtle shoulder shift) instead of frozen staring.\n"
        "- Candid camera & depth: alternate 45-degree OTS dialogue angles, foreground-occluded medium shots, reaction close-ups, and tactile prop inserts (`extreme_closeup`) with subtle organic handheld camera breathing; avoid static front-on tripod symmetry.\n"
    )
    prompt = prompt + drama_addon
    if (settings.get("llm_provider") or "gemini").strip() == "openai_compat":
        return _call_openai_compat_storyboard(prompt, settings)
    key = gs._api_key()
    explicit_model = (settings.get("gemini_model") or "").strip() or None
    models = gs.rank_gemini_models(key, explicit_model)
    return gs.call_gemini_storyboard(key, models, prompt)


def _aspect_to_size(aspect: str) -> str:
    return {
        "vertical": "1024x1536",
        "square": "1024x1024",
        "landscape": "1536x1024",
    }.get(aspect, "1024x1536")


def _generate_via_gemini_image(prompt: str, ref_paths: list[Path], settings: dict[str, Any], out_path: Path) -> Path:
    key = gs._api_key()
    model = (settings.get("gemini_image_model") or "gemini-nano-banana-pro").removeprefix("models/")
    parts: list[dict[str, Any]] = []
    for rp in ref_paths[:3]:
        if rp.is_file():
            mime = mimetypes.guess_type(str(rp))[0] or "image/png"
            parts.append({
                "inlineData": {
                    "mimeType": mime,
                    "data": base64.b64encode(rp.read_bytes()).decode("ascii"),
                }
            })
    parts.append({"text": prompt})
    url = f"{gs.API_ROOT}/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {"responseModalities": ["IMAGE"]},
    }
    try:
        resp = gs._request_json(url, key, payload=payload, timeout=120)
    except RuntimeError as e:
        if getattr(e, "status_code", None) == 429:
            raise RuntimeError(
                f"Gemini 生图模型 ({model}) 当前返回 429 配额不足：请在 Google AI Studio 为当前项目绑定结算/启用 Pro 开发者额度，"
                f"或在「系统设置」切换为 OpenAI 兼容生图网关（Seedream 4.5 / FLUX.2），或复制 Prompt 去 Google Flow 生成后上传。"
            ) from e
        raise

    for cand in resp.get("candidates", []):
        for p in cand.get("content", {}).get("parts", []):
            inline = p.get("inlineData") or p.get("inline_data")
            if inline and inline.get("data"):
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(base64.b64decode(inline["data"]))
                return out_path
    raise RuntimeError("Gemini 生图未返回图片数据，请检查提示词或模型配置。")


def _encode_multipart(fields: list[tuple[str, str]], files: list[tuple[str, str, bytes, str]]) -> tuple[bytes, str]:
    boundary = f"----filmkit-{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for name, val in fields:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{val}\r\n".encode("utf-8")
        )
    for field_name, filename, data, ctype in files:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field_name}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n".encode("utf-8")
        )
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _save_image_response(res: dict[str, Any], out_path: Path) -> Path:
    item = (res.get("data") or [{}])[0]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if item.get("b64_json"):
        out_path.write_bytes(base64.b64decode(item["b64_json"]))
        return out_path
    if item.get("url"):
        with urllib.request.urlopen(item["url"], timeout=60) as img_r:
            out_path.write_bytes(img_r.read())
        return out_path
    raise RuntimeError("生图网关返回中不含图片数据或链接。")


def _generate_via_openai_compat(
    prompt: str, aspect: str, ref_paths: list[Path], settings: dict[str, Any], out_path: Path
) -> Path:
    base_url = (settings.get("openai_image_base_url") or "").strip().rstrip("/")
    api_key = (settings.get("openai_image_api_key") or "").strip()
    model = (settings.get("openai_image_model") or "seedream-4.5").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置 OpenAI 兼容生图网关的 Base URL 或 API Key，请先在「系统设置」填写。")

    valid_refs = [rp for rp in (ref_paths or [])[:4] if rp.is_file()]
    size = _aspect_to_size(aspect)

    # 有角色参考图时优先尝试 /images/edits (Seedream 4.5/5 / FLUX.2 / OpenAI 多图参考)，网关不支持则自动回退 /images/generations
    if valid_refs:
        edit_url = _resolve_endpoint(base_url, "/images/edits")
        field_key = "image[]" if len(valid_refs) > 1 else "image"
        file_parts = [
            (field_key, rp.name, rp.read_bytes(), mimetypes.guess_type(str(rp))[0] or "image/png")
            for rp in valid_refs
        ]
        body, ctype = _encode_multipart(
            [("model", model), ("prompt", prompt), ("size", size), ("n", "1"), ("response_format", "b64_json")],
            file_parts,
        )
        req = urllib.request.Request(
            edit_url,
            data=body,
            headers={"Content-Type": ctype, "Authorization": f"Bearer {api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return _save_image_response(json.loads(r.read().decode("utf-8")), out_path)
        except urllib.error.HTTPError as e:
            if e.code not in (400, 404, 405, 422):
                err_body = e.read().decode("utf-8", errors="replace")[:300]
                raise RuntimeError(f"生图参考图编辑接口失败 ({e.code}): {err_body}") from e
        except Exception:
            pass

    url = _resolve_endpoint(base_url, "/images/generations")
    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "n": 1,
        "response_format": "b64_json",
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"生图网关请求失败 ({e.code}): {body}") from e
    return _save_image_response(res, out_path)


def generate_image_asset(
    prompt: str,
    aspect: str,
    ref_paths: list[Path],
    settings: dict[str, Any],
    out_path: Path,
) -> tuple[Path, str]:
    engine = (settings.get("image_engine") or "gemini_image").strip()
    if engine == "manual":
        raise RuntimeError("当前生图模式设为「仅手动上传」，请复制 Prompt 到 Google Flow 出图后上传，或在「系统设置」切换在线生图引擎。")
    if engine == "openai_compat":
        model = (settings.get("openai_image_model") or "seedream-4.5").strip()
        return _generate_via_openai_compat(prompt, aspect, ref_paths, settings, out_path), f"openai:{model}"
    model = (settings.get("gemini_image_model") or "gemini-nano-banana-pro").strip()
    return _generate_via_gemini_image(prompt, ref_paths, settings, out_path), f"gemini:{model}"


def release_remote_tts_vram(settings: dict[str, Any] | None) -> bool:
    """在 ComfyUI 渲染视频/对口型前，主动通知同机 IndexTTS-2 释放 GPU 显存，避免 A100/L4 显存争抢。"""
    st = settings or {}
    if (st.get("tts_engine") or "").strip() != "indextts":
        return False
    base = (st.get("tts_base_url") or "").strip().rstrip("/")
    if not base:
        return False
    for suffix in ("/v1/audio/speech", "/audio/speech", "/tts", "/v1"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    if not base:
        return False
    try:
        req = urllib.request.Request(
            f"{base}/unload",
            data=b"{}",
            headers={"Content-Type": "application/json", "User-Agent": "filmkit/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=4) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


_H3_MOTION_HINTS = {
    "zoom_in": "The camera pushes in slowly with subtle organic handheld breathing on a 50mm cinema lens.",
    "zoom_in_handheld": "The camera pushes in gently with subtle organic handheld camera breathing.",
    "shock_zoom": "The camera pushes in decisively with natural handheld tension.",
    "zoom_out": "The camera pulls back gently with subtle organic operator breathing.",
    "pan_left": "The camera pans smoothly to the left with subtle organic handheld feel.",
    "pan_right": "The camera pans smoothly to the right with subtle organic handheld feel.",
    "static": "The camera holds steady with very faint organic operator breathing, never artificially frozen.",
}

_H3_SOUNDSCAPE_HINTS = {
    "indoor_room": "Authentic live-set indoor room tone with natural off-axis boom microphone presence, subtle clothing rustle, faint natural breathing, and realistic everyday room acoustics.",
    "close_whisper": "Intimate quiet indoor room acoustics with close microphone presence and soft natural breath.",
    "behind_door_ghost": "Eerie damp indoor corridor ambiance with distant night rain and hollow spatial echo.",
    "cemetery_outdoor": "Open-air outdoor environmental acoustics with light wind breeze and crisp natural footsteps.",
    "dry": "Clean quiet indoor room tone with natural on-set vocal clarity.",
}

# 真人实拍默认禁止逐镜生成独立 AI 配乐（避免剪辑切镜时每 5-6 秒音乐突变露馅）；统一配乐留到整片母带阶段叠加
_H3_PRESET_MUSIC = {
    "chinese_viral_skit": "None. Zero background music; capture pure live-set conversational Mandarin dialogue, natural comedic breath pauses, everyday room foley, and authentic indoor ambience only.",
    "live_action_drama": "None. Zero background music; capture pure live-set dialogue, natural breathing, subtle clothing movement, and authentic indoor room tone only.",
    "urban_romance": "None. Zero background music; capture pure live-set dialogue, natural breathing, subtle clothing movement, and authentic indoor room tone only.",
    "costume_drama": "None. Zero background music; capture pure live-set dialogue, natural breathing, subtle fabric rustle, and authentic spatial ambience only.",
    "guofeng_xuanhuan_epic": "Epic Chinese xuanhuan guofeng orchestral underscore with deep taiko war drums, crisp guzheng plucks, and sweeping atmospheric strings low beneath clear Mandarin dialogue.",
    "guofeng_3d_dark": "Subtle cold atmospheric guqin notes and hushed low strings with generous quiet breathing space beneath clear Mandarin dialogue.",
    "suspense_anime": "Subtle dark atmospheric suspense drone and low cello tension underscore, low beneath the dialogue.",
}

_FEMALE_VOICE_TOKENS = (
    "xiaoxiao", "xiaoyi", "xiaobei", "xiaoni", "achernar", "despina", "kore", "aoede", "leda", "zephyr",
    "female", "woman", "girl", "lady", "heiress", "socialite", "女", "姐", "妹", "娘", "妈", "母", "婆", "妻",
)
_ELDER_VOICE_TOKENS = ("yunyang", "algenib", "elder", "old", "father", "grandfather", "老", "爷", "伯", "叔", "父")


def _split_dialogue_speaker(dialogue: str) -> tuple[str, str]:
    raw = (dialogue or "").strip()
    if not raw:
        return "", ""
    for sep in ("：", ":"):
        if sep in raw:
            spk, line = raw.split(sep, 1)
            if 0 < len(spk.strip()) <= 10:
                return spk.strip(), line.strip()
    return "", raw


def _derive_h3_voice_anchor(speaker_name: str = "", speaker_info: dict[str, Any] | None = None) -> str:
    """为角色生成跨镜一致的现代国产剧自然口语声线锚点，杜绝播音腔/译制腔。"""
    info = speaker_info or {}
    combined = " ".join([
        str(speaker_name or ""),
        str(info.get("voice") or ""),
        str(info.get("role") or ""),
        str(info.get("look") or ""),
    ]).lower()
    is_female = any(t in combined for t in _FEMALE_VOICE_TOKENS)
    is_elder = any(t in combined for t in _ELDER_VOICE_TOKENS)
    if is_female:
        if any(k in combined for k in ("heiress", "ceo", "boss", "冷艳", "霸总", "御姐", "干练", "kore")):
            return "natural realistic contemporary 26-year-old mainland Chinese female voice, calm poised cool clear conversational Mandarin, zero theatrical or broadcast cadence"
        if any(k in combined for k in ("young", "24", "22", "girl", "少女", "娇", "xiaoyi")):
            return "natural realistic contemporary 24-year-old young mainland Chinese female voice, bright crisp expressive modern Mandarin, zero theatrical cadence"
        return "natural realistic contemporary 26-year-old mainland Chinese female voice, warm clear conversational Mandarin, zero theatrical or broadcast cadence"
    if is_elder:
        return "natural realistic mature 55-year-old mainland Chinese male voice, deep steady conversational Mandarin, zero theatrical cadence"
    return "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical or broadcast cadence"


def estimate_h3_frame_length(duration: float = 4.0, dialogue: str = "", fps: int = 24) -> int:
    """根据镜长与中文台词字数估算 MiniMax-H3 帧数并自动对齐至 17k + 5 网格（最高 192 帧 / 8.0 秒）。"""
    _, line = _split_dialogue_speaker(dialogue)
    cjk_chars = len(re.sub(r"\s+", "", line))
    est_sec = max(2.5, float(duration or 4.0))
    if cjk_chars > 0:
        # 实测 36+ 字中文长句若低于 192 帧易截断尾字；按 5.4 字/秒 + 1.7s 气口与表演留白保底
        speech_sec = 1.7 + cjk_chars * 0.185
        if cjk_chars >= 36:
            speech_sec = max(speech_sec, 8.0)
        est_sec = max(est_sec, speech_sec)
    est_sec = min(8.0, est_sec)
    raw_len = max(56, min(192, int(round(est_sec * fps))))
    snapped = int(round((raw_len - 5) / 17.0)) * 17 + 5
    return max(56, min(192, snapped))


def build_h3_multimodal_prompt(
    visual_prompt: str,
    *,
    style: str = "",
    shot_scale: str = "",
    camera_angle: str = "",
    motion: str = "",
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    has_first_frame: bool = True,
    has_bgm: bool = False,
    has_voice_ref: bool = False,
    voice_ref_index: int = 1,
) -> str:
    """按 MiniMax-H3 官方多模态 I2V / Ref2VA 规范生成高质量音画一体化 Prompt（含 <Picture 1>、<Audio 1> 声纹锁、说话人 ID、<d>[Chinese]</d> 与静默角色防串嘴约束）。"""
    raw_visual = (visual_prompt or "").strip()
    audio_tag = f"<Audio {int(voice_ref_index)}>"
    ref_header = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
    voice_header = (
        f"Voice identity reference: The primary on-camera speaker (S1) strictly preserves the exact vocal timbre, pitch, and natural cadence of {audio_tag}.\n\n"
        if has_voice_ref else ""
    )
    # 若用户或脚本已手写完整官方三段式 H3 Prompt，完整保留，仅补齐首帧/声纹引用头
    if "integrated_multimodal_description:" in raw_visual:
        out = raw_visual
        if has_voice_ref and audio_tag not in out:
            out = voice_header + out
        if has_first_frame and "<Picture 1>" not in out:
            out = ref_header + out
        return out

    composed_visual = compose_shot_prompt(style, raw_visual, shot_scale, camera_angle)
    cam_hint = _H3_MOTION_HINTS.get((motion or "").strip(), "The camera moves subtly with organic handheld cinema breathing.")
    speaker, line = _split_dialogue_speaker(dialogue)

    desc_parts = [f"[Shot 1] {composed_visual}.", cam_hint]
    if line:
        # 判断语言标签：含中文字符用 [Chinese]，纯英文用 [English]
        lang_tag = "Chinese" if re.search(r"[\u4e00-\u9fff]", line) else "English"
        voice_anchor = _derive_h3_voice_anchor(speaker, speaker_info)
        spk_label = f"{speaker} (S1)" if speaker else "the main on-camera speaker (S1)"
        act_clause = f", with {acting.strip()} tone and natural micro-expressions" if (acting or "").strip() else ", with natural realistic micro-expressions and conversational pacing"
        if has_voice_ref:
            desc_parts.append(
                f"Speaking with the exact voice timbre and cadence of {audio_tag} ({voice_anchor}){act_clause}, {spk_label} says: <d>[{lang_tag}] {line} </d>"
            )
        else:
            desc_parts.append(
                f"Speaking in a {voice_anchor}{act_clause}, {spk_label} says: <d>[{lang_tag}] {line} </d>"
            )
        silent_others = [c.strip() for c in (other_cast or []) if c and c.strip() and c.strip() != speaker]
        if silent_others:
            other_labels = ", ".join(f"{nm} (S{idx})" for idx, nm in enumerate(silent_others, 2))
            desc_parts.append(
                f"Other on-screen characters ({other_labels}) remain strictly silent with their lips naturally closed, reacting only through subtle eye gaze, posture, and natural breathing."
            )
    else:
        desc_parts.append("No spoken dialogue; characters act naturally through subtle gaze, posture, and realistic physical movement.")

    sound_base = _H3_SOUNDSCAPE_HINTS.get((voice_space or "indoor_room").strip(), _H3_SOUNDSCAPE_HINTS["indoor_room"])
    if (sfx or "").strip():
        sound_base = f"{sound_base} Distinct realistic foley cues: {sfx.strip()}."
    music_line = "N/A" if has_bgm else _H3_PRESET_MUSIC.get(
        (preset or "chinese_viral_skit").strip(), _H3_PRESET_MUSIC["chinese_viral_skit"]
    )

    body = (
        f"integrated_multimodal_description: {' '.join(p for p in desc_parts if p)}\n"
        f"overall_soundscape: {sound_base}\n"
        f"non_diegetic_music: {music_line}"
    )
    prefix = (ref_header if has_first_frame else "") + voice_header
    return prefix + body


def upscale_clip_via_flashvsr(
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    client: Any = None,
) -> tuple[Path, str]:
    """用 ComfyUI FlashVSR v1.1 (1038lab/ComfyUI-FlashVSR) 对单段视频做原生音轨保真 1080P 超分。"""
    import shutil
    from filmkit import graphs, video as vid
    from filmkit.comfy import ComfyClient

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    upscale_res = int(settings.get("upscale_res") or 1080)
    src_w, src_h = vid.probe_resolution(clip_path, ffmpeg, ffprobe)
    if src_w > 0 and src_h > 0 and min(src_w, src_h) >= upscale_res:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if clip_path.resolve() != out_path.resolve():
            shutil.copy2(clip_path, out_path)
        return out_path, f"flashvsr:already_{src_w}x{src_h}"

    if client is None:
        host = (settings.get("comfy_host") or "").strip()
        if not host:
            raise RuntimeError("尚未配置 ComfyUI 地址，无法执行 FlashVSR 超分")
        client = ComfyClient(host, timeout=60)

    up_model = (settings.get("upscale_model") or "flashvsr_tiny").strip()
    up_res = client.upload(clip_path)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)
    cfg = {
        "fps": 24,
        "upscale_engine": "flashvsr",
        "upscale_model": up_model,
        "upscale_res": upscale_res,
        "keep_native_audio": True,
        "flashvsr_scale": 2,
        "flashvsr_tiling": bool(settings.get("flashvsr_tiling", False)),
        "flashvsr_sageattention": str(settings.get("flashvsr_sageattention", "disable")),
        "flashvsr_precision": str(settings.get("flashvsr_precision", "bf16")),
    }
    prefix = f"filmkit_fvsr_{uuid.uuid4().hex[:8]}"
    graph = graphs.flashvsr_graph(cfg, uploaded, prefix)
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=1800)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError("ComfyUI FlashVSR 超分已完成但未产出视频文件。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[0], out_path)
    return out_path, f"flashvsr:{up_model}"


def upscale_clip_via_seedvr2(
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    client: Any = None,
    models: dict[str, Any] | None = None,
) -> tuple[Path, str]:
    """用 ComfyUI SeedVR2（或在 upscale_model='flashvsr_*' 时自动路由 FlashVSR）做原生音轨保真 1080P 超分。"""
    import shutil
    from filmkit import graphs, video as vid
    from filmkit.comfy import ComfyClient

    if graphs.is_flashvsr_upscale(settings):
        return upscale_clip_via_flashvsr(clip_path, settings, out_path, client=client)

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    upscale_res = int(settings.get("upscale_res") or 1080)
    src_w, src_h = vid.probe_resolution(clip_path, ffmpeg, ffprobe)
    if src_w > 0 and src_h > 0 and min(src_w, src_h) >= upscale_res:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if clip_path.resolve() != out_path.resolve():
            shutil.copy2(clip_path, out_path)
        return out_path, f"seedvr2:already_{src_w}x{src_h}"

    if client is None:
        host = (settings.get("comfy_host") or "").strip()
        if not host:
            raise RuntimeError("尚未配置 ComfyUI 地址，无法执行 SeedVR2 超分")
        client = ComfyClient(host, timeout=60)

    up_model = (settings.get("upscale_model") or "7b_fp16").strip()
    if models is None or "upscale" not in models:
        models, _ = graphs.resolve_all(client, {"engine": "external", "upscale_model": up_model}, with_upscale=True)

    up_res = client.upload(clip_path)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)
    cfg = {
        "fps": 24,
        "upscale_model": up_model,
        "upscale_res": upscale_res,
        "keep_native_audio": True,
        "color_correction": "lab",
    }
    prefix = f"filmkit_sr_{uuid.uuid4().hex[:8]}"
    graph = graphs.seedvr2_graph(cfg, models, uploaded, prefix)
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=2400)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError("ComfyUI SeedVR2 超分已完成但未产出视频文件。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[0], out_path)
    return out_path, f"seedvr2:{models.get('upscale', up_model)}"


def resolve_h3_dims(aspect: str, resolution: str = "768p") -> tuple[int, int]:
    """按画幅与 MiniMax-H3 原生分辨率档位返回 64 整除的安全尺寸。
    - 768p（官方默认短边 768 旗舰画质，1.03MP）: vertical 768x1344 / square 768x768 / landscape 1344x768
    - 576p（轻量剧情速出档，0.59MP）: vertical 576x1024 / square 768x768 / landscape 1024x576
    """
    res_key = (resolution or "768p").strip().lower()
    if res_key in ("576", "576p", "fast", "draft"):
        table = {"vertical": (576, 1024), "square": (768, 768), "landscape": (1024, 576)}
    else:
        table = {"vertical": (768, 1344), "square": (768, 768), "landscape": (1344, 768)}
    return table.get((aspect or "vertical").strip().lower(), table["vertical"])


def resolve_h3_precision_specs(settings: dict[str, Any] | None = None) -> tuple[str, str, str]:
    """根据设置返回 (fl2va_alias, ref2va_alias, encoder_alias)。
    - bf16（默认高精旗舰）: pruned_bf16 (40.2GB 无量化) + ref2va_bf16 + Qwen3-VL INT8 (27.1GB)
    - int8（24G/速出轻量）: pruned_int8 (21.0GB) + ref2va_int8 + Qwen3-VL NVFP4 (15.7GB)
    """
    st = settings or {}
    prec = (st.get("h3_precision") or "bf16").strip().lower()
    if prec in ("int8", "pruned_int8", "fast", "low_vram"):
        return "pruned_int8", "ref2va_int8", "nvfp4"
    return "pruned_bf16", "ref2va_bf16", "int8"


def _animate_via_comfy_h3(
    image_path: Path,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
    upscale: bool | None = None,
    voice_ref_path: Path | None = None,
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
    vlm_qc: bool | None = None,
    comfy_host: str | None = None,
) -> tuple[Path, str]:
    from filmkit.comfy import ComfyClient
    from filmkit import graphs
    from filmkit.pipeline import face_lock as face_lock_mod, vlm_qc as vlm_qc_mod

    host = (comfy_host or settings.get("comfy_host") or "").strip()
    if not host:
        raise RuntimeError("尚未配置 ComfyUI 地址，请先点击顶栏「云算力」一键启动 Colab GPU 或在设置中填写地址。")
    release_remote_tts_vram(settings)
    do_upscale = bool(settings.get("upscale_enabled", False)) if upscale is None else bool(upscale)
    up_model = (settings.get("upscale_model") or "7b_fp16").strip()
    fl2va_alias, ref2va_alias, enc_alias = resolve_h3_precision_specs(settings)

    client = ComfyClient(host, timeout=60)
    # 角色原照优先排在前面（<Picture 1..K>）确保最高身份权重，场景空景板排在其后
    char_ref_items: list[tuple[Path, str]] = []
    seen_ref_paths: set[Path] = set()
    labels_in = list(ref_image_labels or [])
    for idx_r, rp in enumerate(ref_image_paths or []):
        p = Path(rp)
        if p.is_file() and p not in seen_ref_paths:
            seen_ref_paths.add(p)
            lbl = (labels_in[idx_r] if idx_r < len(labels_in) else "").strip() or p.stem
            char_ref_items.append((p, lbl))
    extra_ref_paths: list[Path] = [p for p, _ in char_ref_items]
    scene_ref_idx: int | None = None
    if scene_ref_path and Path(scene_ref_path).is_file():
        sp = Path(scene_ref_path)
        if sp not in seen_ref_paths:
            seen_ref_paths.add(sp)
            extra_ref_paths.append(sp)
            scene_ref_idx = len(extra_ref_paths)
        else:
            scene_ref_idx = extra_ref_paths.index(sp) + 1

    use_ref2va = False
    ref2va_unet = None
    has_voice_ref = bool(voice_ref_path and Path(voice_ref_path).is_file())
    if has_voice_ref or extra_ref_paths:
        ref2va_unet = graphs.resolve_ref2va_model(client, wanted=ref2va_alias)
        if ref2va_unet and client.has_node("MiniMaxH3ReferenceToVideo") and client.has_node("MiniMaxH3AddGuide"):
            use_ref2va = True

    resolve_cfg: dict[str, Any] = {
        "engine": "h3",
        "diffusion": fl2va_alias,
        "encoder": enc_alias,
        "upscale_model": up_model,
    }
    if use_ref2va:
        resolve_cfg["use_ref2va"] = True
        resolve_cfg["diffusion"] = ref2va_unet
    models, _ = graphs.resolve_all(client, resolve_cfg, with_upscale=do_upscale)

    up_res = client.upload(image_path)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)
    uploaded_last: str | None = None
    if last_frame_path and Path(last_frame_path).is_file():
        ul_res = client.upload(Path(last_frame_path))
        uploaded_last = ul_res["name"] if isinstance(ul_res, dict) else str(ul_res)
    uploaded_audios: list[str] = []
    uploaded_ref_imgs: list[str] = []
    if use_ref2va:
        if has_voice_ref and voice_ref_path:
            au_res = client.upload(Path(voice_ref_path))
            uploaded_audios.append(au_res["name"] if isinstance(au_res, dict) else str(au_res))
        for rp in extra_ref_paths[:9]:
            ri_res = client.upload(rp)
            uploaded_ref_imgs.append(ri_res["name"] if isinstance(ri_res, dict) else str(ri_res))

    dims = resolve_h3_dims(aspect, str(settings.get("h3_resolution") or "768p"))
    fps = 24
    snapped_len = estimate_h3_frame_length(duration, dialogue=dialogue, fps=fps)
    has_char_refs = bool(use_ref2va and char_ref_items and uploaded_ref_imgs)
    h3_prompt = build_h3_multimodal_prompt(
        prompt,
        motion=motion,
        dialogue=dialogue,
        acting=acting,
        speaker_info=speaker_info,
        other_cast=other_cast,
        sfx=sfx,
        voice_space=voice_space,
        preset=preset,
        has_first_frame=not has_char_refs,
        has_bgm=has_bgm,
        has_voice_ref=bool(uploaded_audios),
    )
    if use_ref2va and uploaded_ref_imgs:
        ref_clauses: list[str] = []
        for idx_c, (_, lbl) in enumerate(char_ref_items[: len(uploaded_ref_imgs)], 1):
            ref_clauses.append(
                f"<Picture {idx_c}> is the exact real-life facial identity, bone structure, age, hair, and clothing of {lbl}; strictly preserve the exact face of <Picture {idx_c}> across every frame without morphing or identity drift."
            )
        if scene_ref_idx and scene_ref_idx <= len(uploaded_ref_imgs):
            ref_clauses.append(
                f"Preserve the exact environment architecture, lighting, and color palette of <Picture {scene_ref_idx}> throughout."
            )
        if ref_clauses:
            h3_prompt = " ".join(ref_clauses) + "\n\n" + h3_prompt
    h3_steps = max(12, min(30, int(settings.get("h3_steps") or 24)))
    cfg = {
        "width": dims[0],
        "height": dims[1],
        "fps": fps,
        "steps": h3_steps,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "ref_image_size": str(settings.get("h3_ref_image_size") or "max").strip() or "max",
        "h3_safe_sage_attention": bool(
            settings.get("compute_h3_safe_sage_attention", True)
            and client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
        ),
        "h3_teacache": bool(
            settings.get("compute_h3_teacache", False)
            and client.has_node("TeaCache")
        ),
        "h3_teacache_thresh": float(settings.get("compute_h3_teacache_thresh") or 0.10),
    }
    base_seed = int(time.time() * 1000) % (2**31 - 1)
    prefix = f"filmkit_i2v_{uuid.uuid4().hex[:8]}"

    def _run_once(cur_cfg: dict[str, Any], cur_prompt: str, cur_seed: int, dst_file: Path) -> None:
        def _build(c_cfg: dict[str, Any]) -> dict[str, Any]:
            if use_ref2va:
                return graphs.h3_reference_graph(
                    c_cfg, models, cur_prompt, cur_seed, snapped_len,
                    uploaded_ref_imgs, prefix,
                    ref_audio_names=uploaded_audios, first_frame=uploaded, last_frame=uploaded_last,
                )
            return graphs.h3_graph(
                c_cfg, models, cur_prompt, cur_seed, snapped_len, prefix,
                first_frame=uploaded, last_frame=uploaded_last,
            )

        try:
            pid = client.submit(_build(cur_cfg))
            entry = client.wait(pid, timeout=1800)
        except Exception as exc:
            msg = str(exc)
            retried = False
            if cur_cfg.get("h3_teacache") and ("TeaCache" in msg or "teacache" in msg.lower()):
                cur_cfg["h3_teacache"] = False
                retried = True
            if cur_cfg.get("h3_safe_sage_attention") and any(
                k in msg for k in ("SafeSageAttention", "per_channel_fp8", "KJNodes")
            ):
                cur_cfg["h3_safe_sage_attention"] = False
                retried = True
            if not retried:
                raise
            pid = client.submit(_build(cur_cfg))
            entry = client.wait(pid, timeout=1800)
        outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
        if not outs:
            raise RuntimeError("ComfyUI H3 图生视频已完成但未产出视频文件。")
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        client.download(outs[0], dst_file)

    do_vlm_qc = bool(settings.get("vlm_qc_enabled", True)) if vlm_qc is None else bool(vlm_qc)
    max_qc_retries = max(0, min(2, int(settings.get("vlm_qc_max_retries", 1)))) if do_vlm_qc else 0

    raw_best = out_path.with_suffix(".h3_raw.mp4") if do_upscale else out_path
    cur_prompt = h3_prompt
    best_score = -1.0
    best_tmp: Path | None = None
    qc_suffix = ""
    try:
        for attempt in range(max_qc_retries + 1):
            cur_seed = base_seed + attempt * 7919
            cand_file = raw_best if attempt == 0 else out_path.with_suffix(f".qc_r{attempt}.mp4")
            _run_once(cfg, cur_prompt, cur_seed, cand_file)
            if not do_vlm_qc:
                best_tmp = cand_file
                break
            qc = vlm_qc_mod.evaluate_shot_clip(
                cand_file,
                first_frame_path=image_path,
                prompt_context=prompt,
                settings=settings,
            )
            score = float(qc.get("overall_score") or 0.0)
            if score >= best_score:
                best_score = score
                if best_tmp and best_tmp != cand_file and best_tmp != raw_best:
                    best_tmp.unlink(missing_ok=True)
                best_tmp = cand_file
            if qc.get("passed") or qc.get("skipped") or attempt >= max_qc_retries:
                if not qc.get("skipped"):
                    qc_suffix = f"+qc{best_score:.1f}" + (f"r{attempt}" if attempt > 0 else "")
                break
            cur_prompt = vlm_qc_mod.build_reroll_prompt(h3_prompt, str(qc.get("fix_hint") or ""))
        if best_tmp and best_tmp != raw_best and best_tmp.is_file():
            shutil.move(str(best_tmp), str(raw_best))
    finally:
        for attempt in range(1, max_qc_retries + 1):
            leftover = out_path.with_suffix(f".qc_r{attempt}.mp4")
            if leftover != raw_best:
                leftover.unlink(missing_ok=True)

    fl_suffix = ""
    if settings.get("face_lock_enabled", False) and char_ref_items and raw_best.is_file():
        fl_targets = [
            {"source": p, "label": lbl, "mode": "one" if len(char_ref_items) == 1 else "reference", "position": i}
            for i, (p, lbl) in enumerate(char_ref_items)
        ]
        fl_tmp = raw_best.with_suffix(".facelock.mp4")
        _, fl_meta = face_lock_mod.lock_video_faces(
            raw_best, fl_tmp, targets=fl_targets, settings=settings, fail_open=True,
        )
        if fl_meta.get("applied") and fl_tmp.is_file():
            shutil.move(str(fl_tmp), str(raw_best))
            fl_suffix = "+fl"
        else:
            fl_tmp.unlink(missing_ok=True)

    base_tag = "comfy_h3_ref2va" if use_ref2va else "comfy_h3"
    if do_upscale:
        try:
            client.free()
        except Exception:
            pass
        try:
            _, sr_tag = upscale_clip_via_seedvr2(raw_best, settings, out_path, client=client, models=models)
            return out_path, f"{base_tag}{qc_suffix}{fl_suffix}+{sr_tag}"
        finally:
            raw_best.unlink(missing_ok=True)
    return out_path, f"{base_tag}{qc_suffix}{fl_suffix}:{models.get('diffusion', 'h3')}"


def _encode_data_url(img_path: Path) -> str:
    mime = mimetypes.guess_type(str(img_path))[0] or "image/png"
    b64_img = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64_img}"


def _extract_ark_video_url(data: dict[str, Any]) -> str:
    content = data.get("content")
    if isinstance(content, dict):
        u = content.get("video_url") or content.get("url")
        if isinstance(u, str) and u.strip():
            return u.strip()
        if isinstance(u, dict) and isinstance(u.get("url"), str):
            return u["url"].strip()
    elif isinstance(content, list):
        for item in content:
            if not isinstance(item, dict):
                continue
            u = item.get("video_url") or item.get("url")
            if isinstance(u, str) and u.strip():
                return u.strip()
            if isinstance(u, dict) and isinstance(u.get("url"), str):
                return u["url"].strip()
    for k in ("video_url", "url"):
        val = data.get(k)
        if isinstance(val, str) and val.strip():
            return val.strip()
    arr = data.get("data")
    if isinstance(arr, list) and arr and isinstance(arr[0], dict):
        u = arr[0].get("video_url") or arr[0].get("url")
        if isinstance(u, str) and u.strip():
            return u.strip()
    return ""


def _build_volc_ark_prompt(
    prompt: str,
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    motion: str = "",
    preset: str = "",
    has_bgm: bool = False,
    has_first_frame: bool = False,
) -> str:
    parts: list[str] = []
    clean_prompt = (prompt or "").strip()
    if clean_prompt:
        parts.append(clean_prompt)
    if not has_first_frame and speaker_info:
        look = str(speaker_info.get("look") or "").strip()
        name = str(speaker_info.get("name") or "").strip()
        if look:
            parts.append(f"Character appearance anchor ({name or 'lead'}): {look[:200]}.")
    if (motion or "").strip():
        parts.append(f"Camera movement: {motion.strip()}.")
    if (acting or "").strip():
        parts.append(f"Performance & expression: {acting.strip()}.")
    spk_name, spoken_line = _split_dialogue_speaker(dialogue)
    if spoken_line:
        who = spk_name or "The speaker"
        parts.append(
            f"{who} speaks naturally in clear standard Mainland Mandarin Chinese with accurate four tones, "
            f"crisp enunciation, and synchronized lip movement, completing every word cleanly before the clip ends: \"{spoken_line}\""
        )
        listeners = [c for c in (other_cast or []) if c and c != spk_name]
        if listeners:
            parts.append(f"{', '.join(listeners)} listen silently without speaking.")
    if (sfx or "").strip():
        parts.append(f"Ambient foley sound: {sfx.strip()}.")
    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized:
        parts.append("Consistent art direction across all frames, no text, no subtitles, no watermark.")
    else:
        parts.append(
            "Authentic live-action cinematography, natural skin texture, zero beauty filter, "
            "no background music, no text, no subtitles, no watermark."
            if not has_bgm
            else "Authentic live-action cinematography, natural skin texture, zero beauty filter, no text, no subtitles, no watermark."
        )
    return " ".join(p for p in parts if p).strip() or "Cinematic shot, natural movement."


def _animate_via_volc_ark(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    motion: str = "",
    preset: str = "",
    has_bgm: bool = False,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
) -> tuple[Path, str]:
    """火山方舟 Ark (Seedance 2.0 / 2.5) 异步视频任务协议:
    - 创建: POST {base_url}/contents/generations/tasks
    - 轮询: GET  {base_url}/contents/generations/tasks/{task_id}
    - 鉴权: Authorization: Bearer <VOLC_ARK_API_KEY>
    - 支持无首帧图直接文本/场景参考出片（规避个人实名账号传人脸图隐私风控 400）与原生音画同出。
    """
    base_url = (settings.get("video_api_base_url") or "").strip().rstrip("/")
    api_key = (settings.get("video_api_key") or "").strip()
    model = (settings.get("video_api_model") or "doubao-seedance-2-0-mini-260615").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置火山方舟 Ark Base URL 或 API Key，请先在「系统设置」填写。")

    if base_url.endswith("/contents/generations/tasks"):
        create_url = base_url
    elif re.search(r"/v\d+$", base_url):
        create_url = f"{base_url}/contents/generations/tasks"
    else:
        create_url = f"{base_url}/api/v3/contents/generations/tasks"

    has_first = bool(image_path and Path(image_path).is_file())
    has_last = bool(last_frame_path and Path(last_frame_path).is_file())
    has_scene = bool(scene_ref_path and Path(scene_ref_path).is_file())

    ark_prompt = _build_volc_ark_prompt(
        prompt,
        dialogue=dialogue,
        acting=acting,
        speaker_info=speaker_info,
        other_cast=other_cast,
        sfx=sfx,
        motion=motion,
        preset=preset,
        has_bgm=has_bgm,
        has_first_frame=has_first,
    )

    content_items: list[dict[str, Any]] = [{"type": "text", "text": ark_prompt}]
    if has_first and image_path is not None:
        content_items.append({
            "type": "image_url",
            "image_url": {"url": _encode_data_url(Path(image_path))},
            "role": "first_frame",
        })
        if has_last and last_frame_path is not None:
            content_items.append({
                "type": "image_url",
                "image_url": {"url": _encode_data_url(Path(last_frame_path))},
                "role": "last_frame",
            })
    elif has_scene and scene_ref_path is not None:
        content_items.append({
            "type": "image_url",
            "image_url": {"url": _encode_data_url(Path(scene_ref_path))},
            "role": "reference_image",
        })

    ratio = {"vertical": "9:16", "square": "1:1", "landscape": "16:9"}.get(aspect, "9:16")
    max_dur = 30 if "2-5" in model.lower() or "2.5" in model.lower() else 15
    dur = max(4, min(max_dur, int(round(float(duration or 5.0)))))
    resolution = (
        str(settings.get("volc_seedance_resolution") or os.environ.get("VOLC_SEEDANCE_RESOLUTION") or "720p").strip()
        or "720p"
    )
    _, spoken_line = _split_dialogue_speaker(dialogue)
    want_audio = bool(spoken_line or (sfx or "").strip())

    payload: dict[str, Any] = {
        "model": model,
        "content": content_items,
        "ratio": ratio,
        "resolution": resolution,
        "duration": dur,
        "generate_audio": want_audio,
    }
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    req = urllib.request.Request(
        create_url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:320]
        raise RuntimeError(f"火山方舟视频任务提交失败 ({e.code}): {body}") from e

    video_url = _extract_ark_video_url(res)
    task_id = str(res.get("id") or res.get("task_id") or "").strip()
    if not video_url:
        if not task_id:
            raise RuntimeError(f"火山方舟未返回任务 ID: {str(res)[:240]}")
        poll_url = f"{create_url}/{task_id}"
        deadline = time.time() + 600
        transient_errs = 0
        while time.time() < deadline:
            time.sleep(3)
            preq = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {api_key}"}, method="GET")
            try:
                with urllib.request.urlopen(preq, timeout=45) as pr:
                    pres = json.loads(pr.read().decode("utf-8"))
                transient_errs = 0
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", errors="replace")[:300]
                if e.code in (429, 500, 502, 503, 504) and transient_errs < 3:
                    transient_errs += 1
                    time.sleep(min(10, 2 * transient_errs))
                    continue
                raise RuntimeError(f"火山方舟任务轮询失败 ({e.code}): {body}") from e
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
                if transient_errs < 3:
                    transient_errs += 1
                    time.sleep(min(10, 2 * transient_errs))
                    continue
                raise RuntimeError(f"火山方舟任务轮询网络异常: {e}") from e
            status = str(pres.get("status") or "").lower()
            if status in ("failed", "error", "canceled", "cancelled", "expired"):
                err_obj = pres.get("error") or pres
                raise RuntimeError(f"火山方舟视频生成失败 ({status}): {str(err_obj)[:320]}")
            video_url = _extract_ark_video_url(pres)
            if video_url or status in ("succeeded", "completed", "done"):
                break
        if not video_url:
            raise RuntimeError(f"火山方舟任务超时或未返回成片链接 (task_id={task_id})")

    if not video_url.lower().startswith(("http://", "https://")):
        raise RuntimeError(f"火山方舟返回了非法的成片下载地址: {video_url[:120]}")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    last_dl_err: Exception | None = None
    for dl_attempt in range(2):
        try:
            with urllib.request.urlopen(video_url, timeout=180) as vr:
                out_path.write_bytes(vr.read())
            last_dl_err = None
            break
        except urllib.error.HTTPError as e:
            last_dl_err = e
            if e.code in (429, 500, 502, 503, 504) and dl_attempt == 0:
                time.sleep(2)
                continue
            raise RuntimeError(f"火山方舟下载成片失败 ({e.code})") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last_dl_err = e
            if dl_attempt == 0:
                time.sleep(2)
                continue
            raise RuntimeError(f"火山方舟下载成片网络异常: {e}") from e
    if last_dl_err is not None:
        raise RuntimeError(f"火山方舟下载成片失败: {last_dl_err}") from last_dl_err
    if not out_path.is_file() or out_path.stat().st_size < 10_000:
        raise RuntimeError("火山方舟下载的成片文件为空或损坏。")
    tag_prefix = "volc_ark_audio" if want_audio else "volc_ark"
    return out_path, f"{tag_prefix}:{model}"


def _animate_via_openai_compat(
    image_path: Path, prompt: str, aspect: str, duration: float, settings: dict[str, Any], out_path: Path
) -> tuple[Path, str]:
    base_url = (settings.get("video_api_base_url") or "").strip().rstrip("/")
    api_key = (settings.get("video_api_key") or "").strip()
    model = (settings.get("video_api_model") or "kling-3.0").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置商业视频 API 网关地址或 Key，请先在「引擎设置」填写（支持 Kling 3.0 / Seedance 2.5 / Veo 3.1）。")

    mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
    b64_img = base64.b64encode(image_path.read_bytes()).decode("ascii")
    ratio = {"vertical": "9:16", "square": "1:1", "landscape": "16:9"}.get(aspect, "9:16")
    max_dur = 30 if "2-5" in model.lower() or "2.5" in model.lower() else 15
    dur = max(4, min(max_dur, int(round(float(duration or 5.0)))))
    url = _resolve_endpoint(base_url, "/videos/generations")
    payload = {
        "model": model,
        "prompt": prompt,
        "image": f"data:{mime};base64,{b64_img}",
        "aspect_ratio": ratio,
        "duration": dur,
    }
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            res = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"视频网关请求失败 ({e.code}): {body}") from e

    video_url = (
        res.get("url")
        or res.get("video_url")
        or ((res.get("data") or [{}])[0].get("url") if isinstance(res.get("data"), list) and res.get("data") else "")
    )
    b64_vid = res.get("b64_json") or (
        (res.get("data") or [{}])[0].get("b64_json") if isinstance(res.get("data"), list) and res.get("data") else ""
    )

    # 兼容异步任务轮询 (task_id / id)
    task_id = res.get("task_id") or res.get("id")
    if not video_url and not b64_vid and task_id:
        poll_url = _resolve_endpoint(base_url, f"/videos/generations/{task_id}")
        deadline = time.time() + 600
        while time.time() < deadline:
            time.sleep(3)
            preq = urllib.request.Request(poll_url, headers={"Authorization": f"Bearer {api_key}"}, method="GET")
            with urllib.request.urlopen(preq, timeout=30) as pr:
                pres = json.loads(pr.read().decode("utf-8"))
            status = str(pres.get("status") or "").lower()
            if status in ("failed", "error", "canceled"):
                raise RuntimeError(f"视频生成任务失败: {pres.get('error') or pres}")
            video_url = (
                pres.get("url")
                or pres.get("video_url")
                or ((pres.get("data") or [{}])[0].get("url") if isinstance(pres.get("data"), list) and pres.get("data") else "")
            )
            b64_vid = pres.get("b64_json") or ""
            if video_url or b64_vid or status in ("succeeded", "completed", "done"):
                break

    out_path.parent.mkdir(parents=True, exist_ok=True)
    if b64_vid:
        out_path.write_bytes(base64.b64decode(b64_vid))
        return out_path, f"video_api:{model}"
    if video_url:
        with urllib.request.urlopen(video_url, timeout=180) as vr:
            out_path.write_bytes(vr.read())
        return out_path, f"video_api:{model}"
    raise RuntimeError(f"视频网关未返回有效视频地址或数据: {str(res)[:240]}")


def build_pixel_face_crop(src_img: Path, out_path: Path) -> Path | None:
    """从真人/角色原照直接做纯像素级高清晰人脸特写裁切（零 AI 重绘），为 Gemini Omni reference_to_video 提供高分辨率五官细节。
    优先尝试 OpenCV Haar 人脸定位；无 OpenCV（如精简 Docker 容器）或未检出人脸时自动回退至 FFmpeg 居中偏上肖像裁切，零额外 Python 依赖。
    """
    src = Path(src_img)
    if not src.is_file():
        return None
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # 1) 可选 OpenCV 人脸框精定位（仅在环境已装 cv2 时启用）
    try:
        import cv2  # type: ignore

        img = cv2.imread(str(src))
        if img is not None and img.size > 0:
            h, w = img.shape[:2]
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            xml = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
            if xml.is_file():
                det = cv2.CascadeClassifier(str(xml))
                faces = det.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(48, 48))
                if len(faces) > 0:
                    fx, fy, fw, fh = max(faces, key=lambda r: int(r[2]) * int(r[3]))
                    side = int(round(max(fw, fh) * 1.95))
                    side = max(128, min(side, min(w, h)))
                    cx = int(fx + fw * 0.5)
                    cy = int(fy + fh * 0.48)
                    x1 = max(0, min(w - side, cx - side // 2))
                    y1 = max(0, min(h - side, cy - side // 2))
                    crop = img[y1 : y1 + side, x1 : x1 + side]
                    if crop.size > 0 and cv2.imwrite(str(out_path), crop, [int(cv2.IMWRITE_JPEG_QUALITY), 95]):
                        return out_path
    except Exception:
        pass

    # 2) 零依赖兜底：FFmpeg 居中偏上肖像方形裁切（覆盖额头发际线到下巴衣领）
    try:
        from filmkit import video as vid

        ff = vid.find_ffmpeg(None)
        vf = r"crop=min(iw\,ih)*0.56:min(iw\,ih)*0.56:(iw-min(iw\,ih)*0.56)/2:ih*0.10"
        vid.run([ff, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(out_path)])
        if out_path.is_file() and out_path.stat().st_size > 512:
            return out_path
    except Exception:
        pass
    return None


def _ordinal_word(idx: int) -> str:
    words = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth"}
    return words.get(idx, f"#{idx}")


def build_gemini_omni_prompt(
    prompt: str,
    *,
    aspect: str = "vertical",
    duration: float = 5.0,
    resolution: str = "720p",
    task: str = "reference_to_video",
    char_ref_slots: list[tuple[str, list[int], str]] | None = None,
    scene_ref_slot: int | None = None,
    has_last_frame: bool = False,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
) -> str:
    """构造贴合 Google Gemini Omni Interactions API 最佳实践的自然语言提示词：
    - 严禁使用已弃用的 <IMAGE_REF_0> / <FIRST_FRAME> 控制标签，全程用清晰自然语言序数指代每张参考图；
    - 显式声明画幅、时长、分辨率、人物锁脸与服装锁、说话人与静默旁听者分离、真实实拍去 AI 磨皮规则。
    """
    ratio_map = {
        "vertical": ("9:16", "vertical portrait", "720x1280" if resolution == "720p" else "1080x1920" if resolution == "1080p" else "360x640"),
        "square": ("1:1", "square", "720x720" if resolution == "720p" else "1080x1080" if resolution == "1080p" else "360x360"),
        "landscape": ("16:9", "horizontal widescreen", "1280x720" if resolution == "720p" else "1920x1080" if resolution == "1080p" else "640x360"),
    }
    ratio_str, orient_str, dims_str = ratio_map.get((aspect or "vertical").strip().lower(), ratio_map["vertical"])
    dur_sec = max(3, min(15, int(round(float(duration or 5.0)))))
    res_clean = resolution if resolution in ("360p", "720p", "1080p") else "720p"

    parts: list[str] = [
        f"Format: strictly {orient_str} {ratio_str} video ({dims_str}, {res_clean}), {dur_sec} seconds, 24fps."
    ]
    if task == "image_to_video":
        if has_last_frame:
            parts.append("Use the first provided image strictly as the exact starting frame and transition smoothly into the second provided image as the ending frame.")
        else:
            parts.append("Use the provided image strictly as the exact first frame throughout, preserving the subject identity, clothing, and background layout.")
    else:
        for label, slots, look in (char_ref_slots or []):
            if not slots:
                continue
            if len(slots) == 1:
                slot_phrase = f"the {_ordinal_word(slots[0])} reference photograph"
            else:
                slot_phrase = " and ".join(f"the {_ordinal_word(s)}" for s in slots) + " reference photographs"
            look_clause = f" ({look.strip()[:160]})" if (look or "").strip() else ""
            parts.append(
                f"Feature the EXACT person '{label}' from {slot_phrase}{look_clause} — preserve 100% of their real facial bone structure, "
                "eyes, nose, mouth, hairline, wrinkles, skin texture, age, and exact clothing details across every frame with zero identity drift."
            )
        if scene_ref_slot:
            parts.append(
                f"Set the action inside the exact real environment, architecture, lighting, and props from the {_ordinal_word(scene_ref_slot)} reference photograph."
            )

    clean_prompt = (prompt or "").strip()
    if clean_prompt:
        parts.append(clean_prompt)
    if (acting or "").strip():
        parts.append(f"Performance & facial expression: {acting.strip()}.")
    if (motion or "").strip():
        parts.append(f"Camera movement: {motion.strip()}, subtle organic handheld breathing.")

    spk_name, spoken_line = _split_dialogue_speaker(dialogue)
    if spoken_line:
        v_desc = ""
        if speaker_info and (speaker_info.get("look") or speaker_info.get("role")):
            v_desc = f" matching {speaker_info.get('role') or speaker_info.get('name') or spk_name}"
        space_clause = f" ({voice_space.strip()} acoustics)" if (voice_space or "").strip() else ""
        spk_who = f"{spk_name}" if spk_name else "The speaking character"
        parts.append(
            f"{spk_who} starts speaking promptly around 0.4 seconds and finishes cleanly before the clip ends, "
            f"speaking in clear, natural standard Mainland Mandarin Chinese with accurate four tones, steady crisp enunciation, "
            f"zero foreign accent, and zero slurred dialect{v_desc}{space_clause}, with crisp synchronized lip movement: \"{spoken_line}\" "
            "Speak EVERY single Chinese character completely and clearly with no dropped or truncated words."
        )
        listeners = [c for c in (other_cast or []) if c and c != spk_name]
        if listeners:
            parts.append(
                f"{', '.join(listeners)} listen and react naturally in complete silence without speaking."
            )
    else:
        parts.append("Completely silent with NO speech, NO dialogue, and NO narration.")

    if (sfx or "").strip():
        parts.append(f"Only realistic live ambient sound: {sfx.strip()}.")
    elif not has_bgm:
        parts.append("Only realistic live on-set ambient sound matching the environment.")

    is_stylized = (preset or "").strip().lower() in ("guofeng_xuanhuan_epic", "guofeng_3d_dark", "suspense_anime")
    if is_stylized:
        parts.append("Consistent art direction across all frames, no text, no subtitles, no watermark.")
    else:
        parts.append(
            "Authentic 35mm live-action documentary realism, zero beauty filter, zero AI smoothness, natural skin pores and fine wrinkles, "
            "no background music, no text, no subtitles, no watermark."
        )
    return " ".join(parts)


def _animate_via_gemini_omni(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
    upscale: bool | None = None,
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
    vlm_qc: bool | None = None,
) -> tuple[Path, str]:
    """官方 Google Gemini Omni (Interactions API `POST /v1beta/interactions`) 原照多图锁脸视频引擎：
    - 有角色原照 / 场景空景时默认走 `reference_to_video`（直传真实原照 + 纯像素人脸特写裁切 + 空景板，单次上限 6 图 / 2 角色），彻底跳过 AI 重绘首帧造成的人物漂移；
    - 无角色/场景参考图或显式指定时走 `image_to_video`（首帧/首尾帧驱动）；
    - 自带 48kHz 同步原生中文对白与环境声，免 Colab 抢卡，支持 VLM 视觉质检重抽与剧情确认后可选超分。
    """
    from filmkit.pipeline import vlm_qc as vlm_qc_mod
    from filmkit.pipeline.dialogue import _resolve_gemini_api_key

    api_key = (settings.get("video_api_key") or "").strip() or _resolve_gemini_api_key(settings)
    if not api_key:
        raise RuntimeError("Gemini Omni 缺少 Gemini API Key（请在环境变量 GEMINI_API_KEY 或设置中配置）。")
    api_base = (
        (settings.get("video_api_base_url") or "").strip()
        if (settings.get("video_api_base_url") or "").strip() and (settings.get("video_i2v_engine") == "gemini_omni")
        else ""
    ) or (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip()
    api_base = api_base.rstrip("/")
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    model = (settings.get("gemini_omni_model") or "gemini-omni-1.2-flash").strip() or "gemini-omni-1.2-flash"
    task_pref = (settings.get("gemini_omni_task") or "auto").strip().lower()
    do_face_crop = bool(settings.get("gemini_omni_face_crop", True))
    resolution = (settings.get("gemini_omni_resolution") or "720p").strip().lower()
    if resolution not in ("360p", "720p", "1080p"):
        resolution = "720p"

    # 收集去重的角色原照与场景空景板
    char_items: list[tuple[Path, str]] = []
    seen_p: set[Path] = set()
    labels_in = list(ref_image_labels or [])
    for idx_r, rp in enumerate(ref_image_paths or []):
        p = Path(rp)
        if p.is_file() and p not in seen_p:
            seen_p.add(p)
            lbl = (labels_in[idx_r] if idx_r < len(labels_in) else "").strip() or p.stem
            char_items.append((p, lbl))
    scene_p = Path(scene_ref_path) if (scene_ref_path and Path(scene_ref_path).is_file()) else None
    has_first = bool(image_path and Path(image_path).is_file())
    has_last = bool(last_frame_path and Path(last_frame_path).is_file())

    if task_pref == "image_to_video":
        effective_task = "image_to_video"
    elif task_pref == "reference_to_video":
        effective_task = "reference_to_video"
    else:
        # auto：有角色原照或场景空景板时优先走多图原照锁脸，避免 AI 首帧漂移
        effective_task = "reference_to_video" if (char_items or scene_p) else "image_to_video"

    if effective_task == "image_to_video" and not has_first:
        if char_items or scene_p:
            effective_task = "reference_to_video"
        else:
            raise RuntimeError("Gemini Omni 图生视频模式需要静态首帧图，或为角色/场景上传参考原照以使用多图锁脸。")

    temp_crops: list[Path] = []
    input_images: list[Path] = []
    char_ref_slots: list[tuple[str, list[int], str]] = []
    scene_ref_slot: int | None = None

    try:
        if effective_task == "reference_to_video":
            # 严格遵守 Gemini Omni 官方上限：最多 6 张参考图、最多 2 个核心角色、每个角色最多 3 张
            chosen_chars = char_items[:2]
            reserve_for_scene = 1 if scene_p else 0
            max_char_slots = 6 - reserve_for_scene
            allow_crop = do_face_crop and (len(chosen_chars) * 2 <= max_char_slots)
            for ci, (cp, lbl) in enumerate(chosen_chars):
                if len(input_images) >= max_char_slots:
                    break
                slots: list[int] = []
                input_images.append(cp)
                slots.append(len(input_images))
                if allow_crop and len(input_images) < max_char_slots:
                    crop_tmp = out_path.with_suffix(f".omni_fc{ci}_{uuid.uuid4().hex[:5]}.jpg")
                    made = build_pixel_face_crop(cp, crop_tmp)
                    if made and made.is_file():
                        temp_crops.append(made)
                        input_images.append(made)
                        slots.append(len(input_images))
                look_hint = ""
                if speaker_info and (speaker_info.get("name") == lbl):
                    look_hint = str(speaker_info.get("look") or "")
                char_ref_slots.append((lbl, slots, look_hint))
            if scene_p and len(input_images) < 6:
                input_images.append(scene_p)
                scene_ref_slot = len(input_images)
            if not input_images and has_first and image_path:
                input_images.append(Path(image_path))
                effective_task = "image_to_video"
        else:
            assert image_path is not None
            input_images.append(Path(image_path))
            if has_last and last_frame_path:
                input_images.append(Path(last_frame_path))

        if not input_images:
            raise RuntimeError("Gemini Omni 缺少可用参考图，请上传角色原照、场景空景图或静态首帧图。")

        base_prompt = build_gemini_omni_prompt(
            prompt,
            aspect=aspect,
            duration=duration,
            resolution=resolution,
            task=effective_task,
            char_ref_slots=char_ref_slots,
            scene_ref_slot=scene_ref_slot,
            has_last_frame=(effective_task == "image_to_video" and has_last),
            dialogue=dialogue,
            acting=acting,
            speaker_info=speaker_info,
            other_cast=other_cast,
            sfx=sfx,
            voice_space=voice_space,
            preset=preset,
            motion=motion,
            has_bgm=has_bgm,
        )

        # 预先编码参考图（重试/VLM重抽时不重复读盘）
        img_parts: list[dict[str, str]] = []
        for ip in input_images:
            mime = mimetypes.guess_type(str(ip))[0] or "image/jpeg"
            img_parts.append({
                "type": "image",
                "mime_type": mime,
                "data": base64.b64encode(ip.read_bytes()).decode("ascii"),
            })

        hdrs = {"User-Agent": "filmkit/1.0", "Content-Type": "application/json"}
        if proxy_secret:
            hdrs["X-Proxy-Secret"] = proxy_secret
        get_hdrs = {k: v for k, v in hdrs.items() if k != "Content-Type"}

        def _invoke_once(cur_prompt: str, dst_file: Path) -> None:
            body = {
                "model": model,
                "input": [*img_parts, {"type": "text", "text": cur_prompt}],
                "generation_config": {"video_config": {"task": effective_task}},
                "background": True,
            }
            payload = json.dumps(body).encode("utf-8")
            last_err: Exception | None = None
            for attempt in range(3):
                t0 = time.time()
                try:
                    req = urllib.request.Request(
                        f"{api_base}/v1beta/interactions?key={api_key}",
                        data=payload,
                        headers=hdrs,
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=180) as r:
                        data = json.loads(r.read().decode("utf-8"))
                    iid = data.get("id")
                    if not iid:
                        raise RuntimeError(f"Gemini Omni 未返回 interaction id: {str(data)[:240]}")
                    while data.get("status") in ("in_progress", "queued", "running", "pending", None):
                        if time.time() - t0 > 300:
                            raise RuntimeError("Gemini Omni 生成轮询超时 (300s)")
                        time.sleep(4.0)
                        greq = urllib.request.Request(
                            f"{api_base}/v1beta/interactions/{iid}?key={api_key}",
                            headers=get_hdrs,
                            method="GET",
                        )
                        with urllib.request.urlopen(greq, timeout=120) as gr:
                            data = json.loads(gr.read().decode("utf-8"))
                    if data.get("status") != "completed":
                        err_obj = data.get("error") or data
                        raise RuntimeError(f"Gemini Omni 任务未完成 ({data.get('status')}): {json.dumps(err_obj, ensure_ascii=False)[:320]}")

                    dst_file.parent.mkdir(parents=True, exist_ok=True)
                    saved = False
                    for st_item in (data.get("steps") or []):
                        for c in (st_item.get("content") or []):
                            if isinstance(c, dict) and c.get("type") == "video":
                                if c.get("data"):
                                    dst_file.write_bytes(base64.b64decode(c["data"]))
                                    saved = True
                                    break
                                if c.get("uri"):
                                    uri = str(c["uri"])
                                    g_prefix = "https://generativelanguage.googleapis.com"
                                    dl_url = (api_base + uri[len(g_prefix):]) if uri.startswith(g_prefix) else uri
                                    sep = "&" if "?" in dl_url else "?"
                                    if "key=" not in dl_url:
                                        dl_url = f"{dl_url}{sep}key={api_key}"
                                    if "alt=media" not in dl_url:
                                        dl_url += "&alt=media"
                                    dreq = urllib.request.Request(dl_url, headers=get_hdrs, method="GET")
                                    with urllib.request.urlopen(dreq, timeout=180) as dr:
                                        dst_file.write_bytes(dr.read())
                                    saved = True
                                    break
                        if saved:
                            break
                    if not saved or not dst_file.is_file() or dst_file.stat().st_size < 10_000:
                        raise RuntimeError(f"Gemini Omni 已完成但未返回有效视频内容: {list(data.keys())}")
                    return
                except urllib.error.HTTPError as e:
                    err_body = e.read().decode("utf-8", errors="replace")[:320]
                    last_err = RuntimeError(f"Gemini Omni API 错误 ({e.code}): {err_body}")
                    if e.code in (400, 401, 403, 404):
                        raise last_err from e
                except Exception as e:
                    last_err = e
                    if "INVALID_ARGUMENT" in str(e) or "SAFETY" in str(e).upper():
                        raise
                if attempt < 2:
                    time.sleep(5.0 * (attempt + 1))
            assert last_err is not None
            raise last_err

        # 可选在线 VLM 视觉连续性质检（与 H3 保持一致，无 Key 自动 fail-open 跳过）
        do_vlm_qc = bool(settings.get("vlm_qc_enabled", True)) if vlm_qc is None else bool(vlm_qc)
        max_qc_retries = max(0, min(2, int(settings.get("vlm_qc_max_retries", 1)))) if do_vlm_qc else 0
        do_upscale = bool(settings.get("upscale_enabled", False)) if upscale is None else bool(upscale)
        can_upscale = do_upscale and bool((settings.get("comfy_host") or "").strip())
        raw_best = out_path.with_suffix(".omni_raw.mp4") if can_upscale else out_path
        qc_ref_img = input_images[0] if input_images else None

        cur_prompt = base_prompt
        best_score = -1.0
        best_tmp: Path | None = None
        qc_suffix = ""
        try:
            for attempt in range(max_qc_retries + 1):
                cand_file = raw_best if attempt == 0 else out_path.with_suffix(f".omni_qcr{attempt}.mp4")
                _invoke_once(cur_prompt, cand_file)
                if not do_vlm_qc:
                    best_tmp = cand_file
                    break
                qc = vlm_qc_mod.evaluate_shot_clip(
                    cand_file,
                    first_frame_path=qc_ref_img,
                    prompt_context=prompt,
                    settings=settings,
                )
                score = float(qc.get("overall_score") or 0.0)
                if score >= best_score:
                    best_score = score
                    if best_tmp and best_tmp != cand_file and best_tmp != raw_best:
                        best_tmp.unlink(missing_ok=True)
                    best_tmp = cand_file
                if qc.get("passed") or qc.get("skipped") or attempt >= max_qc_retries:
                    if not qc.get("skipped"):
                        qc_suffix = f"+qc{best_score:.1f}" + (f"r{attempt}" if attempt > 0 else "")
                    break
                cur_prompt = vlm_qc_mod.build_reroll_prompt(base_prompt, str(qc.get("fix_hint") or ""))
            if best_tmp and best_tmp != raw_best and best_tmp.is_file():
                shutil.move(str(best_tmp), str(raw_best))
        finally:
            for attempt in range(1, max_qc_retries + 1):
                leftover = out_path.with_suffix(f".omni_qcr{attempt}.mp4")
                if leftover != raw_best:
                    leftover.unlink(missing_ok=True)

        mode_short = "r2v" if effective_task == "reference_to_video" else "i2v"
        base_tag = f"gemini_omni:{model}:{mode_short}{qc_suffix}"
        if can_upscale:
            try:
                _, sr_tag = upscale_clip_via_seedvr2(raw_best, settings, out_path)
                return out_path, f"{base_tag}+{sr_tag}"
            finally:
                raw_best.unlink(missing_ok=True)
        return out_path, base_tag
    finally:
        for tc in temp_crops:
            tc.unlink(missing_ok=True)


def animate_shot_i2v(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    acting: str = "",
    speaker_info: dict[str, Any] | None = None,
    other_cast: list[str] | None = None,
    sfx: str = "",
    voice_space: str = "",
    preset: str = "",
    motion: str = "",
    has_bgm: bool = False,
    upscale: bool | None = None,
    voice_ref_path: Path | None = None,
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    last_frame_path: Path | None = None,
    scene_ref_path: Path | None = None,
    vlm_qc: bool | None = None,
    comfy_host: str | None = None,
) -> tuple[Path, str]:
    """将单镜转为动态视频候选：
    - `comfy_h3`: ComfyUI MiniMax-H3 原生音画 / ref2va 声纹与原照锁脸 + VLM 质检 + 可选超分
    - `gemini_omni`: 官方 Google Gemini Omni 多图原照锁脸 (`reference_to_video` 自动像素人脸裁切 + 空景板，免抢卡/自带原生中文对白)
    - `openai_compat`: 商业视频网关（Kling / Seedance / Veo）
    """
    engine = (settings.get("video_i2v_engine") or "comfy_h3").strip()
    if engine == "gemini_omni":
        return _animate_via_gemini_omni(
            image_path, prompt, aspect, duration, settings, out_path,
            dialogue=dialogue,
            acting=acting,
            speaker_info=speaker_info,
            other_cast=other_cast,
            sfx=sfx,
            voice_space=voice_space,
            preset=preset,
            motion=motion,
            has_bgm=has_bgm,
            upscale=upscale,
            ref_image_paths=ref_image_paths,
            ref_image_labels=ref_image_labels,
            last_frame_path=last_frame_path,
            scene_ref_path=scene_ref_path,
            vlm_qc=vlm_qc,
        )
    if engine == "openai_compat" and is_volc_ark_video_settings(settings):
        return _animate_via_volc_ark(
            image_path, prompt, aspect, duration, settings, out_path,
            dialogue=dialogue,
            acting=acting,
            speaker_info=speaker_info,
            other_cast=other_cast,
            sfx=sfx,
            motion=motion,
            preset=preset,
            has_bgm=has_bgm,
            last_frame_path=last_frame_path,
            scene_ref_path=scene_ref_path,
        )
    if not image_path or not image_path.is_file():
        raise RuntimeError("请先为该分镜生成或上传一张静态参考图，再执行图转动态视频。")
    if engine == "openai_compat":
        return _animate_via_openai_compat(image_path, prompt, aspect, duration, settings, out_path)
    return _animate_via_comfy_h3(
        image_path, prompt, aspect, duration, settings, out_path,
        dialogue=dialogue,
        acting=acting,
        speaker_info=speaker_info,
        other_cast=other_cast,
        sfx=sfx,
        voice_space=voice_space,
        preset=preset,
        motion=motion,
        has_bgm=has_bgm,
        upscale=upscale,
        voice_ref_path=voice_ref_path,
        ref_image_paths=ref_image_paths,
        ref_image_labels=ref_image_labels,
        last_frame_path=last_frame_path,
        scene_ref_path=scene_ref_path,
        vlm_qc=vlm_qc,
        comfy_host=comfy_host,
    )


def lipsync_shot_video(
    media_path: Path,
    audio_path: Path,
    aspect: str,
    settings: dict[str, Any],
    out_path: Path,
    *,
    is_image: bool = False,
    seed: int = 1001,
    speaker: str = "",
    speaker_look: str = "",
) -> tuple[Path, str]:
    """单镜音画对口型 (InfiniteTalk V2V): 支持对动态视频或静帧特写驱动精准嘴型，保留原运镜与人脸一致性。"""
    from filmkit import video as vid
    from filmkit.comfy import ComfyClient
    from filmkit.pipeline.lips import lips_shot

    if not media_path.is_file():
        raise RuntimeError("该分镜缺少画面素材，请先生成画面再执行对口型")
    if not audio_path.is_file():
        raise RuntimeError("该分镜缺少对白音频，请先填写台词")

    host = (settings.get("comfy_host") or "").strip()
    if not host:
        raise RuntimeError("单镜对口型 (InfiniteTalk V2V) 需要 GPU 算力，请先点击顶部「按需启动 GPU」")
    probe = probe_comfyui(host)
    if not probe.get("ok"):
        raise RuntimeError(f"GPU 算力节点未就绪 ({host})，请先点击顶部「按需启动 GPU」后再执行对口型")
    release_remote_tts_vram(settings)

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    audio_dur = max(2.0, vid.probe_duration(audio_path, ffmpeg, ffprobe))
    dims = {"vertical": (576, 1024), "square": (768, 768), "landscape": (1024, 576)}.get(aspect, (576, 1024))

    gen_video = media_path
    tmp_clip: Path | None = None
    if is_image:
        tmp_clip = out_path.with_suffix(".base_clip.mp4")
        vid.image_to_clip(
            ffmpeg, media_path, tmp_clip, dims[0], dims[1], 24, audio_dur + 0.3,
            motion="zoom_in_handheld", crf=16, preset="fast",
        )
        gen_video = tmp_clip

    try:
        client = ComfyClient(host)
        cfg = {
            "title": out_path.stem,
            "fps": 24,
            "width": dims[0],
            "height": dims[1],
            "timeout_lips": 1800,
        }
        lips_shot(
            client, cfg, {"seed": seed}, 1, gen_video, audio_path, out_path, ffmpeg, ffprobe,
            speaker=speaker,
            speaker_look=speaker_look,
            first_frame_path=media_path if is_image else None,
        )
    finally:
        if tmp_clip and tmp_clip.is_file():
            tmp_clip.unlink(missing_ok=True)

    return out_path, "comfy_infinitetalk:v2v"


def probe_comfyui(host: str) -> dict[str, Any]:
    url = (host or "").strip().rstrip("/")
    if not url:
        return {"ok": False, "error": "地址为空"}
    try:
        with urllib.request.urlopen(f"{url}/system_stats", timeout=4) as r:
            stats = json.loads(r.read().decode("utf-8"))
        devs = stats.get("devices") or []
        gpu = devs[0].get("name", "unknown") if devs else "CPU"
        vram_free = round((devs[0].get("vram_free", 0) / 1024 ** 3), 1) if devs else 0
        return {"ok": True, "gpu": gpu, "vram_free_gb": vram_free}
    except Exception as e:
        return {"ok": False, "error": str(e)}
