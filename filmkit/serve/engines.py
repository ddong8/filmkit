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
import random
import re
import shutil
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from filmkit import storyboard as gs
from filmkit.speech import split_dialogue_speaker as _split_dialogue_speaker, voice_age, voice_gender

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
    {"id": "zh-CN-XiaochenNeural", "label": "晓辰 (edge·普通话女声·自然松弛)", "gender": "female"},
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
    voice_ref_text: str = "",
    emotion: str = "",
) -> tuple[Path, str]:
    """为单句对白生成可直接在浏览器播放的音频文件，支持 IndexTTS 2/2.5、CosyVoice 3、Fish Speech、OpenAI TTS 与 edge-tts。"""
    _, clean = _split_dialogue_speaker(text)
    st = settings or {}
    from filmkit.pipeline.dialogue import sanitize_mandarin_dialogue_text
    strict_cn = bool(st.get("mandarin_strict_clone", True))
    clean = sanitize_mandarin_dialogue_text(clean, strict_mandarin=strict_cn)
    if not clean:
        raise ValueError("台词内容为空，无法试听")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    tts_engine = (st.get("tts_engine") or "edge_tts").strip()
    if tts_engine in ("native_h3", "native", "none"):
        tts_engine = (st.get("tts_fallback_engine") or "edge_tts").strip() or "edge_tts"
    if tts_engine == "omnivoice" and not (st.get("tts_base_url") or "").strip():
        from filmkit import video as vid
        from filmkit.pipeline.dialogue import _resolve_omnivoice_python

        py_bin = _resolve_omnivoice_python(st)
        if py_bin is not None:
            def _run_ov():
                import subprocess
                tmp_wav = out_path.with_suffix(".ov.wav")
                runner = (
                    "import sys, torch, torchaudio\n"
                    "from omnivoice import OmniVoice\n"
                    "dev = 'cuda' if torch.cuda.is_available() else ('mps' if getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available() else 'cpu')\n"
                    "m = OmniVoice.from_pretrained('k2-fsa/OmniVoice', device_map=dev)\n"
                    "kw = {'text': sys.argv[1], 'language': 'zh'}\n"
                    "if sys.argv[2]: kw['ref_audio'] = sys.argv[2]\n"
                    "if sys.argv[4]: kw['ref_text'] = sys.argv[4]\n"
                    "w = m.generate(**kw)\n"
                    "if isinstance(w, (list, tuple)): w = w[0]\n"
                    "if w.dim() == 1: w = w.unsqueeze(0)\n"
                    "torchaudio.save(sys.argv[3], w.detach().cpu(), 24000)\n"
                )
                ref_s = str(voice_ref_path) if (voice_ref_path and voice_ref_path.is_file()) else ""
                ref_txt_s = sanitize_mandarin_dialogue_text(voice_ref_text, strict_mandarin=strict_cn) if voice_ref_text else ""
                r = subprocess.run([str(py_bin), "-c", runner, clean, ref_s, str(tmp_wav), ref_txt_s], capture_output=True, text=True)
                if r.returncode != 0 or not tmp_wav.is_file():
                    raise RuntimeError(f"OmniVoice 试听失败: {((r.stderr or '') + (r.stdout or ''))[-240:]}")
                ff = vid.find_ffmpeg(None)
                vid.run([ff, "-y", "-v", "error", "-i", str(tmp_wav), "-af", "highpass=f=70,afade=t=in:st=0:d=0.02", "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)])
                tmp_wav.unlink(missing_ok=True)
            await asyncio.to_thread(_run_ov)
            return out_path, "omnivoice:mandarin"
    if tts_engine == "gemini_tts":
        from filmkit import google_models as gm
        from filmkit import video as vid
        from filmkit.pipeline.dialogue import _resolve_gemini_api_key, _resolve_gemini_voice

        api_key = _resolve_gemini_api_key({"tts_api_key": st.get("tts_api_key")})
        if not api_key:
            raise RuntimeError("gemini_tts 缺少 Gemini API Key")
        api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
        proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
        raw_tts_m = (st.get("tts_model") or "").strip()
        if raw_tts_m.lower() in ("", "auto", "default", "gemini-3.1-flash-tts-preview"):
            raw_tts_m = ""
        tts_cands = gm.rank_tts_models(api_key, explicit=raw_tts_m, api_base=api_base, proxy_secret=proxy_secret)
        model = tts_cands[0]
        g_voice = _resolve_gemini_voice(voice, "")
        emo_s = (emotion or "").strip()
        prompt = (
            f"Speak in standard Mainland Mandarin Chinese (zero regional accent), {emo_s}: {clean}"
            if emo_s
            else f"Speak in an expressive cinematic standard Mainland Mandarin Chinese drama voice (zero regional accent): {clean}"
        )
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": g_voice}}},
            },
        }
        headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
        if proxy_secret:
            headers["X-Proxy-Secret"] = proxy_secret

        def _call_gemini_tts() -> str:
            pcm = b""
            pcm_mime = ""
            used_m = model
            last_err: Exception | None = None
            for cand_m in tts_cands[:3]:
                url = f"{api_base}/v1beta/models/{cand_m}:generateContent?key={api_key}"
                try:
                    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
                    with urllib.request.urlopen(req, timeout=60) as resp:
                        data = json.loads(resp.read().decode("utf-8"))
                    for p in ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
                        inl = p.get("inlineData") or p.get("inline_data")
                        if inl and inl.get("data"):
                            pcm = base64.b64decode(inl["data"])
                            pcm_mime = str(inl.get("mimeType") or inl.get("mime_type") or "")
                            used_m = cand_m
                            break
                    if len(pcm) > 2048:
                        break
                except Exception as exc:
                    last_err = exc
            if len(pcm) <= 2048:
                raise RuntimeError(f"Gemini TTS 返回空音频: {last_err}")
            raw_wav = out_path.with_suffix(".raw.wav")
            gm.write_gemini_tts_audio_bytes(pcm, raw_wav, mime_type=pcm_mime)
            ffmpeg = vid.find_ffmpeg(None)
            vid.run([ffmpeg, "-y", "-v", "error", "-i", str(raw_wav), "-c:a", "libmp3lame", "-b:a", "192k", str(out_path)])
            raw_wav.unlink(missing_ok=True)
            return used_m

        used_model = await asyncio.to_thread(_call_gemini_tts)
        return out_path, f"gemini_tts:{used_model}:{g_voice}"

    if tts_engine in ("indextts", "cosyvoice3", "fish_speech", "openai_tts", "omnivoice") and (st.get("tts_base_url") or "").strip():
        base_url = st["tts_base_url"].strip().rstrip("/")
        api_key = (st.get("tts_api_key") or "").strip()
        default_model = (
            "indextts-2.5" if tts_engine == "indextts"
            else "cosyvoice-3.0" if tts_engine == "cosyvoice3"
            else "fish-speech-s1" if tts_engine == "fish_speech"
            else "omnivoice" if tts_engine == "omnivoice"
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
            "language": "zh",
            "response_format": "mp3",
        }
        if emotion:
            payload["emotion"] = emotion
        if voice_ref_path and voice_ref_path.is_file():
            payload["reference_audio_b64"] = base64.b64encode(voice_ref_path.read_bytes()).decode("ascii")
            if strict_cn:
                cn_guard = "使用标准普通话清晰吐字，仅克隆参考人音色，不带地方口音"
                payload["instructions"] = f"{cn_guard}；{emotion}" if emotion else cn_guard
            if voice_ref_text:
                payload["reference_text"] = sanitize_mandarin_dialogue_text(voice_ref_text, strict_mandarin=strict_cn)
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


# 通用中国本土化人物与生活场景美学基线（保持真实东亚/中国语境，不再强锁路人单眼皮黄皮或粗糙哑光，充分兼容白皙通透商业质感与多元题材）
CHINESE_LOCALIZATION_PROMPT = (
    "authentic native mainland Chinese visual aesthetic with harmonious East Asian facial proportions, "
    "clear healthy luminous complexion matching the story's lighting and character appeal, "
    "natural Chinese styling and wardrobe suited to the character's role and era, "
    "grounded Chinese environments and props fitting the script's world, "
    "zero awkward Eurasian distortion, zero uncanny plastic-surgery stiffness"
)

PROJECT_PRESETS: dict[str, dict[str, Any]] = {
    "chinese_viral_skit": {
        "label": "中国化爆梗短视频（1-2分钟高完播推荐）",
        "style": (
            "polished contemporary mainland Chinese short-drama and viral comedy cinematography shot on cinema prime lenses, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "clean soft diffused cinema key lighting illuminating fair clear luminous skin and bright eye catchlights, "
            "tactile realistic fabrics and authentic contemporary Chinese settings matching the plot, "
            "vivid lively micro-expressions and crisp comedic timing, true high-clarity live-action photography"
        ),
        "subtitle_preset": "skit_variety",
        "default_mastering": "none",
    },
    "live_action_drama": {
        "label": "真人写实微故事（国产 S+ 实拍级）",
        "style": (
            "high-budget contemporary mainland Chinese S+ streaming television drama shot on 35mm, 50mm, and 85mm cinema prime lenses, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "flattering soft diffused cinema key light with clean fill illuminating fair clear translucent skin and crisp eye catchlights, "
            "natural refined facial texture without muddy shadows or harsh blotches, "
            "atmospheric Chinese interiors and locations with foreground depth, nuanced live-action micro-expressions, true high-clarity cinema photography"
        ),
        "subtitle_preset": "cinema_sub",
        "default_mastering": "none",
    },
    "urban_romance": {
        "label": "都市生活情感（清透白皙商业质感）",
        "style": (
            "high-end contemporary Chinese urban romance television cinematography (S+ streaming commercial aesthetic), "
            "shot on 50mm and 85mm cinema portrait primes, "
            f"{CHINESE_LOCALIZATION_PROMPT}, "
            "clean soft diffused cinema beauty key light with gentle subsurface translucent fair porcelain skin glow, "
            "bright sparkling eye catchlights, refined natural makeup and clean modern styling, "
            "chic atmospheric urban apartments, cafes, and offices with soft bokeh depth, tender expressive micro-expressions, crisp high-clarity live-action footage"
        ),
        "subtitle_preset": "manga_gold",
        "default_mastering": "none",
    },
    "costume_drama": {
        "label": "古装国风实拍（东方写实美学）",
        "style": (
            "high-budget Chinese historical costume television drama shot on ARRI Alexa LF cinema camera with anamorphic prime lenses, "
            "authentic live-action East Asian actors with harmonious classical Chinese facial aesthetics, "
            "clear healthy natural skin under flattering motivated lighting, zero uncanny CGI stiffness, "
            "tactile real silk, linen, and hand-stitched embroidery textures, authentic Chinese architectural and courtyard details matching the dynasty, "
            "story-driven daylight, mist, or warm candlelight with organic shadow falloff, restrained expressive micro-expressions, true live-action cinematography"
        ),
        "subtitle_preset": "manga_gold",
        "default_mastering": "none",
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
        "default_mastering": "none",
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
        "default_mastering": "none",
    },
    "suspense_anime": {
        "label": "悬疑暗黑国漫（爆款漫剧）",
        "style": "dark Chinese supernatural anime comic style, moody volumetric lighting, crisp ink linework, cinematic suspense framing, rich shadows, masterpiece",
        "subtitle_preset": "manga_gold",
        "default_mastering": "none",
    },
    "action_scifi_blockbuster": {
        "label": "动作武打 / 科幻视效大片（快切电影级）",
        "style": (
            "Hollywood and prestige Chinese sci-fi action blockbuster shot on ARRI Alexa 65 anamorphic prime lenses, "
            "crisp high-shutter kinetic motion photography, dramatic rim lighting and volumetric atmospheric dust/rain, "
            "grounded tactile metal, carbon fiber, and weathered tactical gear textures, zero plastic CGI gloss, "
            "explosive dynamic blocking designed for crisp 3 to 4 second impact cuts, authentic theatrical cinema color grading"
        ),
        "subtitle_preset": "cinema_sub",
        "preferred_engine": "cloud_or_h3",
        "default_mastering": "none",
        "default_aspect": "landscape",
        "default_transition": "cut",
        "default_bgm_volume": 0.36,
        "default_export_profile": "clean_film",
    },
    "product_commercial": {
        "label": "品牌广告 / 产品实拍带货（商业质感）",
        "style": (
            "luxury commercial tabletop and lifestyle product film shot on RED V-Raptor 8K with 50mm and 100mm macro cinema lenses, "
            "clean neutral 5200K controlled commercial softbox lighting with crisp specular material reflections on glass, brushed metal, ceramic, and matte packaging, "
            "authentic real-world mainland Chinese modern home/cafe lifestyle setting, zero distorted random AI lettering on products, "
            "smooth stabilized dolly and turntable motion, ultra-clean commercial color fidelity"
        ),
        "subtitle_preset": "cinema_sub",
        "preferred_engine": "cloud_or_h3",
        "default_mastering": "none",
        "default_aspect": "vertical",
        "default_transition": "cut",
        "default_bgm_volume": 0.34,
        "default_export_profile": "clean_film",
    },
    "cinematic_documentary": {
        "label": "人文纪录片 / 科普解说（自然实景纪实）",
        "style": (
            "award-winning Chinese theatrical documentary cinematography (A Bite of China / BBC Earth observational aesthetic) shot on Sony FX9 with 35mm and 85mm cinema primes, "
            "authentic available daylight and practical location lighting, honest unposed everyday mainland Chinese faces with natural skin micro-texture and pores, "
            "unhurried observational camera movement with foreground depth, rich authentic textures of craft, nature, and daily life"
        ),
        "subtitle_preset": "cinema_sub",
        "preferred_engine": "h3",
        "default_mastering": "none",
        "default_aspect": "landscape",
        "default_transition": "dissolve",
        "default_bgm_volume": 0.24,
        "default_export_profile": "clean_film",
    },
    "music_video_rhythm": {
        "label": "音乐 MV / 节奏视觉大片（卡点视听）",
        "style": (
            "high-fashion contemporary music video cinematography shot on ARRI Alexa Mini LF with vintage anamorphic lenses, "
            "bold sculptural directional lighting, rich expressive atmosphere (neon city rain, backlit haze, golden hour silhouettes), "
            "fluid rhythmic camera pushes, whip pans, and match-cut motion synchronized to musical beats, vibrant expressive human performance energy, filmic contrast"
        ),
        "subtitle_preset": "cinema_sub",
        "preferred_engine": "cloud_or_h3",
        "default_mastering": "none",
        "default_aspect": "landscape",
        "default_transition": "cut",
        "default_duck_bgm": False,
        "default_bgm_volume": 0.82,
        "default_bpm": 120.0,
        "default_export_profile": "clean_film",
    },
    "feature_film_trailer": {
        "label": "院线电影预告片 / 章节式长微电影（宽银幕史诗）",
        "style": (
            "theatrical feature film cinematography shot on ARRI Alexa 65 with Panavision anamorphic lenses, "
            "sweeping wide establishing geography paired with intimate character close-ups, authentic realistic skin texture and restrained prestige acting, "
            "motivated chiaroscuro lighting with rich shadow detail and atmospheric depth, 3-act escalating dramatic visual storytelling"
        ),
        "subtitle_preset": "cinema_sub",
        "preferred_engine": "auto",
        "default_mastering": "none",
        "default_aspect": "landscape",
        "default_transition": "dip_black",
        "default_bgm_volume": 0.42,
        "default_export_profile": "clean_film",
    },
}

# 各题材专属导演与防穿帮规则（自动注入 AI 拆镜与 H3/商业引擎提示词）
GENRE_DIRECTING_RULES: dict[str, dict[str, str]] = {
    "action_scifi_blockbuster": {
        "breakdown": (
            "[Action & Sci-Fi Blockbuster Choreography Rules]\n"
            "- Keep EVERY action/combat/chase shot brisk (2.5–4.0 seconds) using clean impact cuts (anticipation -> strike/dodge -> reaction/environment impact) instead of long tangled melee takes.\n"
            "- Prefer wide/medium kinetic framing and crisp silhouettes; avoid slow prolonged finger/weapon-grip close-ups.\n"
            "- Recommend `engine_override: \"auto\"` so wide VFX/chase shots automatically route to commercial cloud engines while close-up dialogue stays locked on H3 Ref2VA.\n"
        ),
        "shot": "Crisp high-shutter action choreography with clear physical momentum, consistent single-piece weapons/vehicles, and zero limb tangling.",
    },
    "product_commercial": {
        "breakdown": (
            "[Commercial Product & Brand Film Rules]\n"
            "- Open with a clean 2–3s visual hook showing the hero product in real lifestyle context, followed by macro material texture shot, human benefit reaction, and crisp closing packshot.\n"
            "- Keep AI-rendered product surfaces free of tiny garbled text; exact logos/prices are composited cleanly via product overlay layer.\n"
        ),
        "shot": "Commercial tabletop & lifestyle precision: clean controlled reflections, steady product geometry, zero distorted random text or warped logos on packaging.",
    },
    "cinematic_documentary": {
        "breakdown": (
            "[Documentary & Knowledge Essay Directing Rules]\n"
            "- Mix authentic observational B-roll (hands working, environment wide, candid portraits with `lip_sync: false`) and natural on-camera interview beats.\n"
            "- Prioritize unhurried observational voiceover cadence (4.5–6.5s) and authentic ambient location soundscape.\n"
        ),
        "shot": "Observational documentary authenticity: natural available light, unposed candid posture, honest lived-in texture with zero staged theatrical exaggeration.",
    },
    "music_video_rhythm": {
        "breakdown": (
            "[Music Video Beat-Synced Directing Rules]\n"
            "- Design visually distinct rhythmic cuts (2.0–4.0s aligned to musical phrasing), alternating sweeping performance medium shots, atmospheric wide silhouettes, and stylized visual match-cuts.\n"
            "- Keep most shots `lip_sync: false` unless explicit vocal close-up is needed, letting the music track drive the emotional arc.\n"
        ),
        "shot": "Stylized music-video visual rhythm: expressive body/camera momentum synced to musical pulse, cohesive palette, and bold atmospheric lighting.",
    },
    "feature_film_trailer": {
        "breakdown": (
            "[Theatrical Trailer & Episodic Feature Chapter Rules]\n"
            "- Structure in classic 3-act escalating rhythm: Act 1 world & stakes (4–5.5s wide/medium) -> Act 2 rising conflict & quickening cuts (3–4s) -> brief 1.5s silence drop -> Act 3 rapid 2–3s montage climax & resonant closing line.\n"
            "- Preserve exact cast outfits, injuries, props, and time-of-day continuity across every chapter.\n"
        ),
        "shot": "Theatrical widescreen feature gravitas: deep layered foreground/background geography, motivated dramatic key light, and high-stakes cinema pacing.",
    },
}


def resolve_shot_video_engine(
    shot: dict[str, Any],
    proj: dict[str, Any] | None,
    settings: dict[str, Any],
    *,
    has_cast_refs: bool = False,
    has_dialogue: bool = False,
    comfy_ready: bool = True,
    wan22_ready: bool = False,
) -> str:
    """单镜级多引擎智能路由（v6.2.0 统一单轨，底层委托 hybrid_router.select_shot_engine）：
    1) 单镜显式指定 engine_override（非空且非 auto）时，严格使用指定引擎（volc_ark 映射到 openai_compat 通道）；
    2) 启用 hybrid_routing_enabled 或 auto 模式时，统一交由 hybrid_router 按镜别/对白/题材与策略决策；
    3) 未启用混合路由且未指定时沿用系统全局 video_i2v_engine。
    """
    from filmkit.serve.engine_adapters.hybrid_router import select_shot_engine

    valid_engines = ("comfy_h3", "comfy_ltx25", "comfy_wan22", "gemini_omni", "openai_compat", "volc_ark")
    global_eng = (settings.get("video_i2v_engine") or "comfy_h3").strip().lower()
    raw_ov = str((shot or {}).get("engine_override") or "").strip().lower()
    if raw_ov in valid_engines:
        return "openai_compat" if raw_ov == "volc_ark" else raw_ov

    use_hybrid = bool(settings.get("hybrid_routing_enabled", False)) or raw_ov == "auto" or global_eng == "auto"
    if not use_hybrid:
        if global_eng == "volc_ark":
            return "openai_compat"
        return global_eng if global_eng in valid_engines else "comfy_h3"

    avail: list[str] = []
    hybrid_flag = bool(settings.get("hybrid_routing_enabled", False))
    if comfy_ready:
        avail.append("comfy_h3")
        if hybrid_flag:
            avail.append("comfy_ltx25")
        if wan22_ready:
            avail.append("comfy_wan22")
    has_ark = bool((settings.get("video_api_base_url") or "").strip() and (settings.get("video_api_key") or "").strip())
    if has_ark:
        avail.append("volc_ark" if is_volc_ark_video_settings(settings) else "openai_compat")
    has_omni = bool(
        (settings.get("gemini_api_key") or "").strip()
        or ((not has_ark) and (settings.get("video_api_key") or "").strip())
        or (((settings.get("llm_provider") or "gemini").strip().lower() == "gemini") and (settings.get("llm_api_key") or "").strip())
        or os.environ.get("GEMINI_API_KEY")
    )
    if has_omni:
        avail.append("gemini_omni")
    if not avail:
        return "comfy_h3"

    shot_ctx = dict(shot or {})
    if has_dialogue and not str(shot_ctx.get("dialogue") or "").strip():
        shot_ctx["dialogue"] = "dialogue"
    if has_cast_refs and not (shot_ctx.get("cast") or []):
        shot_ctx["cast"] = ["hero"]

    preset = str((proj or {}).get("preset") or "chinese_viral_skit").strip().lower()
    scale = str(shot_ctx.get("shot_scale") or "").strip().lower()
    prompt_low = str(shot_ctx.get("prompt") or "").lower()
    is_kinetic_or_wide = (
        preset in ("action_scifi_blockbuster", "product_commercial", "music_video_rhythm")
        or scale == "wide"
        or any(k in prompt_low for k in ("explosion", "chase", "fight", "battle", "crowd", "drone", "aerial", "爆炸", "追车", "打斗", "航拍", "群演"))
    )

    eff_settings = dict(settings or {})
    if not bool(settings.get("hybrid_routing_enabled", False)):
        # 兼容未开启 hybrid_routing_enabled 的纯 auto 模式：动作大片/航拍优先云端或 Wan 2.2
        if is_kinetic_or_wide:
            if has_ark:
                return "openai_compat"
            if has_omni:
                return "gemini_omni"
            if wan22_ready and comfy_ready:
                return "comfy_wan22"
        eff_settings["hybrid_routing_policy"] = "balanced"
        if not wan22_ready:
            avail = [e for e in avail if e != "comfy_wan22"]

    picked = select_shot_engine(shot_ctx, eff_settings, available=avail)["engine"]
    return "openai_compat" if picked == "volc_ark" else picked

_SCALE_PROMPT_MAP = {
    "wide": "wide establishing shot, full environment visible",
    "medium_wide": "knee-up framing with room for physical movement and gestures",
    "two_shot": "two-shot of both scene partners interacting naturally in shared space, hands visible",
    "medium": "medium waist-up shot, clear body language",
    "closeup": "tight close-up portrait, expressive eyes and facial emotion",
    "extreme_closeup": "extreme macro close-up detail shot, intense dramatic focus",
    "ots": "over-the-shoulder shot-reverse-shot framing, cinematic dialogue angle",
}

_ANGLE_PROMPT_MAP = {
    "over_shoulder": "over the listening partner's shoulder, on the established side of the axis",
    "eye_level": "eye-level camera angle",
    "low_angle": "dramatic low-angle camera looking up",
    "high_angle": "high-angle camera looking down",
    "dutch": "tilted Dutch angle for psychological tension",
}


def compose_shot_prompt(style: str, prompt: str, shot_scale: str = "", camera_angle: str = "", eyeline: str = "") -> str:
    """把项目全局画风、景别、机位角度、视线方向与单镜描述拼成高一致性影视级 Prompt。

    该 Prompt 同时用于首帧生图：非直视镜头会补上 3/4 侧脸朝向画外对手的描述，避免 H3 继承正脸直视首帧。
    """
    eye_hint = ""
    if "Insert detail only" in (prompt or ""):
        from filmkit import cinematography as _cine
        style = _cine.strip_human_skin_clauses(style or "")
        if shot_scale not in ("wide", "extreme_closeup"):
            shot_scale = "extreme_closeup"
        if camera_angle == "over_shoulder":
            camera_angle = ""
    elif (eyeline or "").strip():
        from filmkit import cinematography as _cine
        eye_key = (eyeline or "").strip().lower()
        eye_hint = _cine.EYELINE_DIRECTIVES.get(eye_key, "")
        if eye_hint and eye_key != "to_camera":
            eye_hint = f"{eye_hint}, {_cine.FIRST_FRAME_ORIENTATION.get(eye_key, '')}".rstrip(", ")
    parts = [
        (style or "").strip(),
        _SCALE_PROMPT_MAP.get((shot_scale or "").strip(), ""),
        _ANGLE_PROMPT_MAP.get((camera_angle or "").strip(), ""),
        eye_hint,
        (prompt or "").strip(),
    ]
    return ", ".join(p for p in parts if p)


def shot_settings(settings: dict[str, Any], shot: dict[str, Any]) -> dict[str, Any]:
    """每镜单独携带动作清单，避免并发生成复用同一个设置字典时互相覆盖。"""
    from filmkit.pipeline.vlm_qc import shot_events

    return {**settings, "must_show_events": shot_events(shot)}


def directed_action(shot: dict[str, Any]) -> str:
    """剪辑保护和生成使用同一套物件、无词反应与必达动作。"""
    from filmkit.cinematography import is_no_face_shot, text_prop_direction
    from filmkit.pipeline.vlm_qc import shot_events

    action = str(shot.get("prompt") or "").strip()
    visual, marker, sound = action.partition("overall_soundscape:")
    parts = []
    if is_no_face_shot(shot) and "Insert detail only" not in visual:
        parts.append("Insert detail only. Keep faces out of frame.")
    events = shot_events(shot)
    for label, text in (
        ("Visible prop continuity", shot.get("prop_state")),
        ("Silent reaction", shot.get("reaction")),
        *(("Show this action on screen", event) for event in events),
    ):
        if isinstance(text, str) and text and text not in visual:
            clean = re.sub(r"</?d>|(?:overall_soundscape|non_diegetic_music|integrated_multimodal_description):",
                           "", text, flags=re.I).strip()
            if clean:
                parts.append(f"{label}: {clean}.")
    if prop_guard := text_prop_direction(" ".join([visual, *parts])):
        parts.append(prop_guard)
    if not parts:
        return action
    return " ".join([visual.rstrip(), *parts]).strip() + ("\n" + marker + sound if marker else "")


def studio_shot_eyeline(shot: dict[str, Any]) -> str:
    """演播台分镜视线：对话戏写了 to_camera 或留空时改成朝向对手（与 CLI 制片同一套规则）。"""
    if shot.get("no_face"):
        return ""
    from filmkit import cinematography as _cine

    view = dict(shot)
    if not str(view.get("speaker") or "").strip() and str(view.get("dialogue") or "").strip():
        spk, _ = _split_dialogue_speaker(str(view.get("dialogue") or ""), view.get("cast"))
        if spk:
            view["speaker"] = spk
    return _cine.apply_eyeline_policy(view)


def compose_studio_prompt(style: str, shot: dict[str, Any]) -> str:
    return compose_shot_prompt(
        style, directed_action(shot), shot.get("shot_scale", ""), shot.get("camera_angle", ""),
        studio_shot_eyeline(shot),
    )


def run_ai_breakdown(
    story_text: str,
    num_shots: int,
    characters: list[dict[str, Any]],
    engine: str,
    aspect: str,
    settings: dict[str, Any],
    preset: str = "",
    continuity_summary: str = "",
) -> tuple[str, dict[str, Any]]:
    """调用 Gemini 或 OpenAI 兼容网关（oneapi / Claude / DeepSeek / Qwen）把故事拆成结构化短剧/漫剧分镜 JSON。"""
    char_dict = {c["name"]: {"look": c.get("look", ""), "voice": c.get("voice", "")} for c in characters}
    prompt = gs._build_prompt(story_text, num_shots, char_dict, engine, aspect)
    from filmkit import writers_room as _wr
    has_vc = any(_wr.has_voice_card_content(c.get("voice_card") or c.get("voice_card_json")) for c in (characters or []))
    voice_card_addon = (
        "\n[Character Mechanical Voice Cards (STRICTLY FOLLOW SYNTAX, DEFLECTION & ANCHOR LINES — NO VOICE COLLAPSE)]\n"
        + _wr.format_voice_cards_prompt(characters)
        + "\n- Write objective-driven subtext dialogue: characters clash over concrete props/rules/stakes while hiding their real motive; NEVER explain feelings literally.\n"
        if has_vc else ""
    )
    preset_key = (preset or "chinese_viral_skit").strip() or "chinese_viral_skit"
    skit_addon = (
        "[1-2 Minute Viral Punchline Skit Pacing (Weixin Channels High-Completion Rule)]\n"
        "- STRICT TOTAL RUNTIME: Keep the ENTIRE video tightly within 60–110 seconds (1 to 2 minutes max, ~10–18 snappy shots). Never drag scenes or pad exposition.\n"
        "- 3-Beat Viral Twist Structure:\n"
        "  1) 0–10s Hook: Open IMMEDIATELY in the middle of an absurd/relatable Chinese everyday conflict or sharp one-liner — zero slow greetings.\n"
        "  2) 10–70s Escalation: Build logical comedic misunderstanding with a quick beat/laugh every 20–25s so viewers think they predicted the ending.\n"
        "  3) 70–110s Punchline Twist & Crisp Outro: Drop an unexpected-yet-logical reversal punchline (大爆梗反转) and cut cleanly on a funny deadpan reaction or comment-bait zinger — NEVER preach or lecture.\n"
        "- Keep the punchline concise. Let dialogue length set the cut and allow 2.0–3.5 seconds for a reaction or prop beat.\n"
        if preset_key == "chinese_viral_skit"
        else (GENRE_DIRECTING_RULES.get(preset_key, {}).get("breakdown") or "")
    )
    cont_addon = (
        f"\n[Cross-Episode Continuity State (MUST RESPECT STRICTLY)]\n{continuity_summary.strip()}\n"
        if (continuity_summary or "").strip()
        else ""
    )
    drama_addon = (
        "\n\n[Short-Video Multi-Camera Directing Rules]\n"
        f"Project genre preset: {preset_key}.\n"
        "For EVERY shot in the JSON `shots` array, ALSO include these directorial fields:\n"
        "- `shot_scale`: choose `wide`, `medium_wide`, `two_shot`, `medium`, `closeup`, `extreme_closeup`, `ots`. For physical exchanges put both actual opponents in cast, place the lens at the listener's point of view, and show the consequence on the listener or object before the next explanation.\n"
        "- Show at least one wordless reaction where the power balance changes. Carry the previous voice over this reaction with an outgoing lcut. Track the same prop's color, orientation and holder in every prompt.\n"
        "- `camera_angle`: one of `eye_level`, `low_angle`, `high_angle`, `dutch`\n"
        "- `lip_sync`: boolean (`true` when a character speaks on-camera in `closeup`/`medium`/`ots`, `false` for voiceover/establishing shots)\n"
        "- `link_prev`: boolean (`true` when this shot continues directly in the exact same location & action from the previous shot)\n"
        "- `acting`: concise Chinese/English vocal acting direction for MiniMax-H3 / TTS (e.g. `一本正经憋笑，接地气口语` or `deadpan earnest yet ironic`)\n"
        "- `duration`: 2–3 seconds for a reaction or insert. For dialogue allow 2.4 Chinese characters per second plus breathing room, varying duration by the actual line. Split at a complete thought, never rush the end of a sentence.\n"
        "- `voice_space`: one of `indoor_room`, `warm_living_room`, `car_interior`, `outdoor_street`, `hall_reverb`, `phone_call`, `close_whisper`, `behind_door_ghost`, `cemetery_outdoor`, `dry` (match the shot's real acoustic environment so modern dialogue, phone calls, cars, streets, halls, and living rooms sound authentically filmed on location)\n"
        "- `speaker_side`: optional (`left`, `right`, `center`, or empty string; fill `left` or `right` whenever TWO people appear in frame together and one is speaking, so lip-sync and face-lock isolate the exact speaker)\n"
        "- `transition`: one of `cut` (default within same scene), `dissolve` (gentle time/mood passage), `dip_black` (chapter beat), `flash` / `whip_flash` (shock twist), `fade` (major scene jump)\n"
        "- `emotion`: one of `setup`, `tension`, `pause` (brief dramatic music drop right before a revelation or punchline), `twist`, `climax`, `heal` (drives dynamic BGM emotion envelope)\n"
        "- `audio_bridge`: one of `jcut` (incoming room tone/voice leads slightly before cut), `lcut` (outgoing tone/voice carries over next shot's reaction), `jlcut`, or `none`\n"
        "- `sfx`: optional sound cue (`soft_whoosh`, `sub_impact`, `warm_chime`, `paper_rustle`, `door_open`, `camera_shutter`, `page_turn`, `flashlight_click`, `midnight_bell`, `bulb_buzz`, `knock_3`, `heartbeat`, `horror_boom`, `lock_slide,riser_cut`, or empty string)\n"
        "For live-action Chinese videos, describe characters with flattering natural motivated cinema lighting (soft diffused key light matching the scene's real light source, illuminating fair, clear, translucent luminous skin with sparkling eye catchlights against richly defocused backgrounds — natural lived-in film tone).\n"
        "[Two-Person Shot-Reverse-Shot & Natural 180-Degree Eye-Line Continuity]\n"
        "- In dialogue scenes, alternate varied cinematic coverage (establishing `wide`, two-shot `two_shot`, Over-The-Shoulder `ots`, tight speaker `closeup`, listener reaction cutaways) and ALWAYS point dialogue eyelines at the scene partner (`off_left` / `off_right` for shot-reverse-shot, `each_other` for two-shots, `at_prop` for props). Never let the cast broadcast lines into the lens. `to_camera` is allowed ONLY for a character's entrance shot marked `intro: true` or a solo close-up with no partner dialogue in that shot.\n"
        "- Mark consecutive same-scene coverage shots with `link_prev: true` and use `audio_bridge: \"jcut\"` or `\"lcut\"` only when motivated by a reaction cutaway.\n"
        "[Chinese Character & Environment Authenticity]\n"
        "- Match character `look`, wardrobe, makeup, and locations authentically to the story's specific genre, era, and aesthetic (whether modern luxury, warm urban romance, office comedy, historical palace, or frontier drama) — keep East Asian facial harmony natural, photogenic, and clear without forcing a single dull stereotype.\n"
        + skit_addon
        + voice_card_addon
        + cont_addon
        + "[Story-Driven Lighting & Visual Atmosphere]\n"
        "- Choose time of day, lighting key, and color atmosphere strictly according to the specific plot, genre, and scene mood (e.g., bright clean diffused daylight for modern/warm/commercial scenes; atmospheric practical lamps, rain, neon, or candlelight for suspense or night drama) — never force a single global dark or gritty look.\n"
        "- Whether a scene is high-key or low-key, keep characters' faces clearly illuminated, translucent, and legible with well-shaped cinematic key/fill lighting.\n"
        "- 3D Scene Lighting Geography Lock: within every continuous scene (`link_prev: true`), lock the primary key-light side (e.g., camera-left 3/4 key with camera-right fill) across every cut and reverse-shot so shadows and highlights never flip left-to-right between shots.\n"
        "[Cinema Blocking & Scale Variety]\n"
        "- Use real television drama blocking with foreground/midground depth and dynamic movement instead of static frozen standing.\n"
        "- Dialogue eyelines look at the scene partner (`off_left`, `off_right`, `each_other`) for every speaking close-up and medium shot; `to_camera` only for an `intro: true` entrance shot or a solo close-up without partner dialogue. Use `at_prop` when a visible actor looks at a prop. For pure object inserts use `no_face: true`, empty cast and empty eyeline. Never add an actor looking up from an insert.\n"
        "- List plot-critical visible actions in must_show_events as an array of observable changes specific to this shot. Keep the original prop, actor and outcome. Leave the array empty when no action is essential.\n"
        "- Action Cut-on-Impact & Hero Prop Discipline: split intense physical actions (combat, grabbing, slamming, shattering) into punchy cut-on-impact beats (windup -> impact cutaway -> reaction). Hold contracts, certificates and screens steady, showing the plain reverse or supplied artwork. Never invent text.\n"
        "[Natural Live-Action Directing Rules]\n"
        "- Everyday colloquial dialogue: write short, sharp spoken Mandarin lines with realistic breath pauses and interruptions; avoid literary essays or overly uniform sentence lengths.\n"
        "- Physical micro-actions while speaking: anchor characters in real spaces with tangible micro-actions (setting a cup down, checking a phone, turning slightly, folding a document, natural blinking and subtle shoulder shift) instead of frozen staring.\n"
        "- Motivated camera choreography (MiniMax-H3 official wording: motion type + amplitude + speed, written as a natural sentence, e.g. `the camera pushes in with small amplitude at slow speed toward her eyes`, `the camera trucks left with small amplitude at slow speed`, `the camera arcs around them with small amplitude at slow speed`, `the handheld camera shakes slightly at slow speed`). Choose by emotion: pressure/shock -> small slow push-in; outburst/counterattack -> arc shot or low-angle push-in; argument -> slight handheld shake; reveal -> truck or pull out; walking -> tracking shot. Set `camera_move` to one of `dolly_in`, `truck_left`, `truck_right`, `arc_orbit`, `shake_slight`, `tracking`, `dolly_out`, `pan_left`, `pan_right`, `pedestal_up`, `rack_focus`. A static locked camera is ONLY for faceless prop inserts and empty establishing plates — never write `locked tripod`, `strictly static` or `ZERO camera pan/zoom` on shots with faces. Keep push-ins <= 20% of shots and never two in a row.\n"
        "[Anti-Repetition & Cross-Episode Evolution Rules]\n"
        "- Avoid repeating the exact same `shot_scale` and `camera_angle` for more than 2 consecutive shots.\n"
        "- For sequel episodes (Ep 2+), evolve the physical location, lighting atmosphere, wardrobe styling, and dramatic conflict beat order so episodes feel fresh.\n"
        "[2026 Commercial Micro-Drama Multi-Scene & Golden-3s Hook Standard]\n"
        "- Multi-Scene Spatial Rhythm: Every 60–90s episode MUST span 2–4 distinct physical locations with clear lighting/material contrast (shifting physical space every 20–30s; 6–8 distinct spaces across a 6-episode series) — NEVER trap an entire episode in a single room.\n"
        "- Golden 0–3s Explosive Opening Hook: Shot #1 MUST open immediately on high-conflict visual impact, dramatic prop macro, or sudden confrontation (`<= 3.5s`), NEVER a slow 5–6s calm establishing wide shot.\n"
        "- Commercial Vertical Pacing & Cinema Sound Bridges: Aim for crisp 2.0–4.2s shots (`16–20` cuts per 60–80s episode, ASL `<= 3.6s`), alternating concise dialogue shots with 1.8–2.8s reaction/prop inserts. Use `audio_bridge: \"jcut\"` on scene-shift/insert cuts so incoming room tone/foley leads the picture by ~0.28s, and `audio_bridge: \"lcut\"` when a speaker's tail voice bridges into the listener's silent reaction.\n"
    )
    if str(engine or "").strip().lower() == "h3" and bool(settings.get("h3_scene_mode", False)):
        drama_addon += (
            "\n[MiniMax-H3 Scene Coverage Mode (Focused 5–8s Golden Beats or Compact 2-Beat Exchanges)]\n"
            "- Prefer focused 5–8 second single-beat or compact 2-beat exchanges with natural breathing room rather than choppy 2-second talking heads or chaotic 5-cut marathons.\n"
            "- For each scene entry, ALSO include a `beats` array of 1–2 timed beats (`at` in seconds starting at `0.0`, `scale`, `camera`, `action`, `speaker`, `line`, `tone`) with clear motivated camera choreography written in H3 wording (motion type + `with small/large amplitude` + `at slow/fast speed`).\n"
            "- Dialogue beats look at the scene partner (`off_left`, `off_right`, `each_other`) across cuts; `to_camera` only for an `intro: true` entrance beat or a solo close-up without partner dialogue.\n"
        )
    prompt = prompt + drama_addon
    llm_provider = (settings.get("llm_provider") or "gemini").strip().lower()
    if llm_provider == "antigravity":
        from filmkit import antigravity_llm as agy_llm

        used_model, spec = agy_llm.call_antigravity_json(
            prompt,
            model=str(settings.get("antigravity_model") or settings.get("llm_model") or "").strip(),
            timeout=180,
        )
    elif llm_provider == "openai_compat":
        used_model, spec = _call_openai_compat_storyboard(prompt, settings)
    else:
        key = gs._api_key()
        explicit_model = (settings.get("gemini_model") or "").strip() or None
        models = gs.rank_gemini_models(key, explicit_model)
        used_model, spec = gs.call_gemini_storyboard(key, models, prompt)
    if isinstance(spec, dict) and isinstance(spec.get("shots"), list) and spec["shots"]:
        from filmkit import cinematography as cine
        original = spec["shots"]
        spec["shots"] = cine.enforce_storyboard_diversity(original)
        for planned, source in zip(spec["shots"], original):
            if source.get("shot_scale") in ("two_shot", "ots") or source.get("no_face"):
                for key in ("shot_scale", "camera_angle", "eyeline"):
                    if source.get(key):
                        planned[key] = source[key]
            if source.get("dialogue") and source.get("duration"):
                planned["duration"] = max(float(planned.get("duration") or 0), float(source["duration"]))
        spec["shots"] = cine.enforce_camera_choreography(spec["shots"])
        spec["storyboard_audit"] = cine.audit_storyboard_diversity(spec["shots"])
        spec["viral_pacing_audit"] = cine.audit_viral_pacing_and_scenes(spec["shots"])
        spec["static_camera_audit"] = cine.audit_static_camera_ratio(spec["shots"])
    return used_model, spec


def _aspect_to_size(aspect: str) -> str:
    return {
        "vertical": "1024x1536",
        "square": "1024x1024",
        "landscape": "1536x1024",
    }.get(aspect, "1024x1536")


def _aspect_to_gemini_ratio(aspect: str) -> str:
    return {"vertical": "9:16", "landscape": "16:9", "square": "1:1"}.get(str(aspect or "vertical").strip().lower(), "9:16")


def _generate_via_gemini_image(
    prompt: str,
    ref_paths: list[Path],
    settings: dict[str, Any],
    out_path: Path,
    *,
    aspect: str = "vertical",
) -> Path:
    key = gs._api_key()
    explicit = (settings.get("gemini_image_model") or "").strip()
    candidates = gs.rank_gemini_image_models(key, explicit=explicit)
    parts: list[dict[str, Any]] = []
    for rp in ref_paths[:6]:
        if rp.is_file():
            mime = mimetypes.guess_type(str(rp))[0] or "image/png"
            parts.append({
                "inlineData": {
                    "mimeType": mime,
                    "data": base64.b64encode(rp.read_bytes()).decode("ascii"),
                }
            })
    parts.append({"text": prompt})
    ratio = _aspect_to_gemini_ratio(aspect)
    base = gs.api_root()
    last_err: Exception | None = None

    for model in candidates[:4]:
        url = f"{base}/models/{model}:generateContent"
        payloads = [
            {"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"], "imageConfig": {"aspectRatio": ratio}}},
            {"contents": [{"parts": parts}], "generationConfig": {"responseModalities": ["IMAGE"]}},
        ]
        for p_idx, payload in enumerate(payloads):
            try:
                resp = gs._request_json(url, key, payload=payload, timeout=120)
            except RuntimeError as e:
                code = getattr(e, "status_code", None)
                last_err = e
                # 部分旧 preview 模型不认 imageConfig 时回退不带 imageConfig；404/429/5xx 切下一个在线模型
                if code == 400 and p_idx == 0 and "imageConfig" in str(e):
                    continue
                if code in (404, 429, 500, 502, 503, 504):
                    break
                raise
            for cand in resp.get("candidates", []):
                for p in cand.get("content", {}).get("parts", []):
                    inline = p.get("inlineData") or p.get("inline_data")
                    if inline and inline.get("data"):
                        out_path.parent.mkdir(parents=True, exist_ok=True)
                        out_path.write_bytes(base64.b64decode(inline["data"]))
                        return out_path
            break

    if last_err is not None and getattr(last_err, "status_code", None) == 429:
        raise RuntimeError(
            f"Gemini 生图模型 ({', '.join(candidates[:3])}) 当前均返回 429 配额不足：请在 Google AI Studio 为当前项目绑定结算/启用 Pro 开发者额度，"
            f"或在「系统设置」切换为 OpenAI 兼容生图网关（Seedream 4.5 / FLUX.2），或复制 Prompt 去 Google Flow 生成后上传。"
        ) from last_err
    if last_err is not None:
        raise last_err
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
    model = (settings.get("gemini_image_model") or "auto").strip()
    return _generate_via_gemini_image(prompt, ref_paths, settings, out_path, aspect=aspect), f"gemini:{model}"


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


def _h3_motion_hints() -> dict[str, str]:
    """H3 单镜运镜句：直接复用 cinematography.CAMERA_MOVE_DIRECTIVES（类型 + 幅度 + 速度的官方写法），CLI 与演播台一致。"""
    from filmkit import cinematography as _cine

    hints = {k: v[0].upper() + v[1:] + "." for k, v in _cine.CAMERA_MOVE_DIRECTIVES.items()}
    hints["zoom_in_handheld"] = "The handheld camera pushes in with small amplitude at slow speed, shaking slightly with tension."
    hints["shock_zoom"] = "The camera zooms in with large amplitude at fast speed onto the shocked reaction."
    return hints


_H3_MOTION_HINTS = _h3_motion_hints()
_H3_DEFAULT_MOTION_HINT = "The handheld camera shakes slightly at slow speed with organic breathing."

_H3_SOUNDSCAPE_HINTS = {
    "indoor_room": "Authentic live-set indoor room tone with natural off-axis boom microphone presence, subtle clothing rustle, faint natural breathing, and realistic everyday room acoustics.",
    "warm_living_room": "Warm lived-in Chinese home living room acoustics with soft domestic room tone, gentle fabric movement, and intimate conversational clarity.",
    "car_interior": "Intimate enclosed car cabin acoustics with very faint low engine hum, close conversational proximity, and zero exterior echo.",
    "outdoor_street": "Authentic open-air mainland Chinese city street acoustics with subtle distant ambient traffic air, soft natural footsteps, and crisp close-mic voice.",
    "hall_reverb": "Spacious marble hotel lobby or hospital corridor acoustics with subtle natural architectural early reflections and realistic room air.",
    "phone_call": "Natural close-mic speaker audio with subtle telephone receiver vocal presence for the voice on the other end.",
    "close_whisper": "Intimate quiet indoor room acoustics with close microphone presence and soft natural breath.",
    "behind_door_ghost": "Eerie damp indoor corridor ambiance with distant night rain and hollow spatial echo.",
    "cemetery_outdoor": "Open-air outdoor environmental acoustics with light wind breeze and crisp natural footsteps.",
    "dry": "Clean quiet indoor room tone with natural on-set vocal clarity.",
    "none": "Natural authentic on-location acoustic presence with zero artificial reverb or processing.",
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
    "action_scifi_blockbuster": "None. Pure cinematic action foley, physical impacts, wind, engines, and crisp location sound effects only; orchestral/electronic score added in final master.",
    "product_commercial": "None. Crisp clean studio commercial foley only (glass clink, fabric brush, soft click); commercial music track added in final master.",
    "cinematic_documentary": "None. Authentic natural location ambient soundscape and crisp observational foley only; documentary score added in final master.",
    "music_video_rhythm": "None. Clean visual performance ambience only; master music track drives the entire video in final assembly.",
    "feature_film_trailer": "None. Pure cinema dialogue and crisp environmental sound effects only; theatrical trailer score and braams mixed in final master.",
}

_VOICE_GENDERS = {v["id"].lower(): v["gender"] for v in CURATED_VOICES}


def _derive_h3_voice_anchor(speaker_name: str = "", speaker_info: dict[str, Any] | None = None) -> str:
    """为角色生成跨镜一致的现代国产剧自然口语声线锚点，杜绝播音腔/译制腔。"""
    info = speaker_info or {}
    # “女主的丈夫”描述的是丈夫。人物年龄优先于形容词，year-old / gold 不代表年长。
    role = str(info.get("role") or "").lower().split("的")[-1]
    look = str(info.get("look") or "").lower()
    voice = str(info.get("voice") or "").strip().lower()
    gender = voice_gender(info.get("gender"), info.get("sex"), look, role, _VOICE_GENDERS.get(voice), speaker_name)
    age = str(info.get("age") or "").strip()
    details = f"{age} {look} {role}"
    years = voice_age(details, age)
    if years:
        maturity = f"{years}-year-old"
    elif re.search(r"\b(?:senior|elderly|old (?:man|woman)|grandmother|grandfather)\b|高龄|老年|年迈|爷爷|奶奶|外婆|外公|老太太", details):
        maturity = "elderly"
    elif re.search(r"\bmiddle[- ]aged\b|中年", details):
        maturity = "middle-aged"
    elif re.search(r"\byoung\b|青年|年轻", details):
        maturity = "young"
    else:
        maturity = "age-appropriate"
    profile = " ".join(filter(None, (maturity, gender)))
    return (f"natural realistic {profile} voice matching the speaker, conversational standard Mainland Mandarin Chinese "
            "with accurate tones, zero regional accent, zero theatrical or broadcast cadence")


def estimate_h3_frame_length(
    duration: float = 4.0, dialogue: str = "", fps: int = 24, *,
    scene_mode: bool = False, allow_long: bool = False,
) -> int:
    """整场模式与制片脚本共用字速、标点和帧网格；旧短镜调用保留 8 秒上限。"""
    _, line = _split_dialogue_speaker(dialogue)
    if scene_mode and fps == 24 and (line or duration > 8.0):
        from filmkit import cinematography as cine
        take = cine.plan_scene_takes(
            [{"line": line}], requested_frames=round(duration * fps), allow_long=allow_long,
        )[0]
        return take["length"]
    cjk_chars = len(re.sub(r"\s+", "", line))
    est_sec = max(2.3, float(duration or 4.0))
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


# 真人表演自然度约束（克制自然的实拍演艺：避免僵硬蜡像脸，也避免过度挤眉弄眼和夸张 O 型嘴）
NATURAL_ACTING_CLAUSE = (
    "Restrained, authentic prestige-drama live-action acting: natural blinking, subtle living eye contact, "
    "relaxed facial muscles and conversational lip movement matching the dialogue emotion; "
    "avoid both frozen blank stiffness and exaggerated theatrical mugging."
)
# 多人同框构图锁定（实测 H3 双人镜常推近成单人特写，把另一个角色挤出画面）
MULTI_CAST_FRAMING_CLAUSE = (
    "Stage all listed on-screen characters naturally together in shared space with authentic physical interaction and clear framing."
)
# 道具与手部稳定（实测拍卖号牌被画成乒乓球拍、手中卡片中途消失）
PROP_HAND_STABILITY_CLAUSE = (
    "Hand-held props keep exactly the same shape, size and identity throughout and never vanish mid-shot; "
    "hands stay anatomically natural with five fingers."
)


def build_h3_multimodal_prompt(
    visual_prompt: str,
    *,
    style: str = "",
    shot_scale: str = "",
    camera_angle: str = "",
    eyeline: str = "",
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
    lock_camera: bool = False,
    auto_motivate_camera: bool = False,
) -> str:
    """按 MiniMax-H3 官方多模态 I2V / Ref2VA 规范生成高质量音画一体化 Prompt（含 <Picture 1>、<Audio 1> 声纹锁、说话人 ID、<d>[Chinese]</d> 与静默角色防串嘴约束）。"""
    raw_visual = (visual_prompt or "").strip()
    audio_tag = f"<Audio {int(voice_ref_index)}>"
    ref_header = "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
    voice_header = (
        f"Voice identity reference: The primary speaker (S1) clones ONLY the vocal timbre of {audio_tag}, "
        f"speaking strictly in standard Mainland Mandarin Chinese with accurate four tones and zero regional dialect or accent.\n\n"
        if has_voice_ref else ""
    )
    # 若用户或脚本已手写完整官方三段式或纯净原生 <Picture 1>+<d>/overall_soundscape H3 Prompt，完整原样保留，严禁二次改写
    if "integrated_multimodal_description:" in raw_visual or (
        "<Picture 1>" in raw_visual and ("<d>[" in raw_visual or "overall_soundscape:" in raw_visual)
    ):
        out = raw_visual
        if has_voice_ref and audio_tag not in out:
            out = voice_header + out
        if has_first_frame and "<Picture 1>" not in out:
            out = ref_header + out
        return out

    from filmkit.pipeline.dialogue import sanitize_mandarin_dialogue_text

    if "Insert detail only" not in raw_visual:
        # 对话戏视线一律看向对手（CLI 制片与演播台同一入口），登场亮相/单人特写才允许 to_camera
        from filmkit import cinematography as _cine

        spk_guess = str((speaker_info or {}).get("name") or "").strip()
        eye_view = {
            "eyeline": eyeline, "shot_scale": shot_scale, "camera_angle": camera_angle, "line": dialogue,
            "cast": [c for c in [spk_guess, *(other_cast or [])] if c], "speaker": spk_guess,
        }
        eyeline = _cine.apply_eyeline_policy(eye_view) or eyeline

    composed_visual = compose_shot_prompt(
        style, directed_action({"prompt": raw_visual, "shot_scale": shot_scale, "dialogue": dialogue}),
        shot_scale, camera_angle, eyeline=eyeline,
    )
    cam_key = (motion or "").strip().lower()
    insert_only = "Insert detail only" in composed_visual
    if auto_motivate_camera and cam_key in ("locked_static", "static") and not insert_only and not lock_camera:
        from filmkit import cinematography as _cine

        cam_key = _cine.pick_motivated_move({
            "prompt": raw_visual, "shot_scale": shot_scale, "camera_angle": camera_angle,
            "line": dialogue, "acting": acting,
        })
    cam_hint = _H3_MOTION_HINTS.get(cam_key, _H3_DEFAULT_MOTION_HINT)
    if (cam_key == "zoom_in" and not insert_only and not lock_camera and (dialogue or "").strip()
            and (preset or "").strip() in {"live_action_drama", "urban_romance", "costume_drama", "chinese_viral_skit"}):
        # 保留指定的光学慢变焦。对白近景只附加轻微手持呼吸，不改为急推或争吵晃镜。
        cam_hint = cam_hint.rstrip(".") + ", with subtle organic handheld breathing."
    speaker_name = (speaker_info or {}).get("name")
    speaker, raw_line = _split_dialogue_speaker(dialogue, [speaker_name] if speaker_name else other_cast)
    line = sanitize_mandarin_dialogue_text(raw_line, strict_mandarin=True) if raw_line else ""

    desc_parts = [f"[Shot 1] {composed_visual}.", cam_hint]
    if line and insert_only:
        desc_parts.append(f'{speaker or "The speaker"} (S1) speaks off-screen in standard Mainland Mandarin Chinese: <d>[Chinese] {line} </d>')
    elif line:
        # 判断语言标签：含中文字符用 [Chinese]，纯英文用 [English]
        lang_tag = "Chinese" if re.search(r"[\u4e00-\u9fff]", line) else "English"
        voice_anchor = _derive_h3_voice_anchor(speaker, speaker_info)
        spk_label = f"{speaker} (S1)" if speaker else "the main on-camera speaker (S1)"
        act_clause = f", with {acting.strip()} tone and natural micro-expressions" if (acting or "").strip() else ", with natural realistic micro-expressions and conversational pacing"
        if has_voice_ref:
            desc_parts.append(
                f"Match only the voice timbre of {audio_tag}. "
                f"Use fresh phrasing driven by this exchange ({voice_anchor}){act_clause}. {spk_label} says: <d>[{lang_tag}] {line} </d>"
            )
        else:
            desc_parts.append(
                f"Speaking in a {voice_anchor}{act_clause}, {spk_label} says: <d>[{lang_tag}] {line} </d>"
            )
        silent_others = [c.strip() for c in (other_cast or []) if c and c.strip() and c.strip() != speaker]
        if speaker and silent_others:
            other_labels = ", ".join(f"{nm} (S{idx})" for idx, nm in enumerate(silent_others, 2))
            desc_parts.append(
                f"Other on-screen characters ({other_labels}) remain strictly silent with their lips naturally closed, reacting only through subtle eye gaze, posture, and natural breathing."
            )
        desc_parts.append(NATURAL_ACTING_CLAUSE)
    elif insert_only:
        desc_parts.append("No spoken dialogue. Hold on the object and its visible physical change.")
    else:
        desc_parts.append("No spoken dialogue; characters act naturally through subtle gaze, posture, and realistic physical movement.")
    on_screen = {c.strip() for c in (other_cast or []) if c and c.strip()}
    if speaker:
        on_screen.add(speaker.strip())
    if len(on_screen) >= 2 and not insert_only:
        desc_parts.append(MULTI_CAST_FRAMING_CLAUSE)
    desc_parts.append(PROP_HAND_STABILITY_CLAUSE)
    genre_shot_rule = (GENRE_DIRECTING_RULES.get((preset or "").strip(), {}) or {}).get("shot")
    if genre_shot_rule and not insert_only:
        desc_parts.append(genre_shot_rule)

    sound_base = _H3_SOUNDSCAPE_HINTS.get((voice_space or "indoor_room").strip(), _H3_SOUNDSCAPE_HINTS["indoor_room"])
    if (sfx or "").strip():
        sound_base = f"{sound_base} Distinct realistic foley cues: {sfx.strip()}."
    music_line = (
        "None. Pure natural on-location sound only, zero background music."
        if has_bgm
        else _H3_PRESET_MUSIC.get(
            (preset or "chinese_viral_skit").strip(), _H3_PRESET_MUSIC["chinese_viral_skit"]
        )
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
        "upscale_crf": int(settings.get("upscale_crf") or 14),
    }
    prefix = f"filmkit_fvsr_{uuid.uuid4().hex[:8]}"
    graph = graphs.flashvsr_graph(cfg, uploaded, prefix)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    from filmkit.pipeline.shots import run_graph
    run_graph(client, graph, out_path, timeout=1800, label="studio FlashVSR", ffmpeg=ffmpeg)
    if bool(settings.get("upscale_matte_blend", False)):
        try:
            vid.blend_upscale_matte(ffmpeg, clip_path, out_path, out_path, ffprobe=ffprobe)
        except Exception:
            pass
    return out_path, f"flashvsr:{up_model}"


def upscale_clip_via_seedvr2(
    clip_path: Path,
    settings: dict[str, Any],
    out_path: Path,
    *,
    client: Any = None,
    models: dict[str, Any] | None = None,
) -> tuple[Path, str]:
    """用 ComfyUI SeedVR2（或在 upscale_model='flashvsr_*' 时自动路由 FlashVSR）做分段防 OOM 的原生音轨保真 1080P 超分。"""
    from filmkit.serve.engine_adapters.upscale import upscale_clip_via_seedvr2_impl

    return upscale_clip_via_seedvr2_impl(
        clip_path,
        settings,
        out_path,
        flashvsr_fn=upscale_clip_via_flashvsr,
        client=client,
        models=models,
    )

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
    ref_video_paths: list[Path] | None = None,
    guide_video_path: Path | None = None,
    control_video_path: Path | None = None,
    extra_loras: list[Any] | None = None,
    beats: list[dict[str, Any]] | None = None,
    vlm_qc: bool | None = None,
    comfy_host: str | None = None,
    shot_scale: str = "",
) -> tuple[Path, str]:
    from filmkit.comfy import ComfyClient
    from filmkit import graphs, video as vid
    from filmkit.pipeline import audio_sync as audio_sync_mod, face_lock as face_lock_mod, vlm_qc as vlm_qc_mod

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
    valid_ref_videos = [Path(p) for p in (ref_video_paths or []) if p and Path(p).is_file()][:3]
    has_bespoke_ff = bool(
        image_path and Path(image_path).is_file()
        and not beats
        and not valid_ref_videos
        and not (guide_video_path and Path(guide_video_path).is_file())
        and not (control_video_path and Path(control_video_path).is_file())
        and not bool(settings.get("keep_ref_images_with_first_frame", False))
    )
    # 单拍专属首帧镜：首帧图已融合场景与构图，即使绑定了 scene_ref_path 或云端仅装 ref2va 也默认保持 first_frame_only_studio=True，
    # 杜绝正面大头照 + 无人空景板互相打架；无外挂声纹且云端装有 fl2va 时直走原生 fl2va，否则 ref2va 仅以首帧作 <Picture 1>
    fl2va_ready = False
    if has_bespoke_ff and not has_voice_ref:
        try:
            _fl_check, _ = graphs.resolve_all(client, {"engine": "h3", "diffusion": fl2va_alias, "encoder": enc_alias}, with_upscale=False)
            fl2va_ready = bool(_fl_check and "fl2va" in str(_fl_check.get("diffusion") or "").lower())
        except Exception:
            fl2va_ready = False
    first_frame_only_studio = bool(has_bespoke_ff)
    if (
        has_voice_ref
        or valid_ref_videos
        or (first_frame_only_studio and not fl2va_ready)
        or (extra_ref_paths and not first_frame_only_studio)
    ):
        wanted_ref2va = str(settings.get("h3_ref2va_model") or ref2va_alias).strip() or ref2va_alias
        ref2va_unet = graphs.resolve_ref2va_model(client, wanted=wanted_ref2va)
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
    if "h3_pure_native" in settings:
        pure_native_h3 = bool(settings.get("h3_pure_native"))
    else:
        pure_native_h3 = not (
            bool(extra_loras)
            or any(
                bool(settings.get(k))
                for k in (
                    "compute_h3_safe_sage_attention", "h3_sched_sol_attn_enabled", "h3_sol_attn_enabled",
                    "h3_liteca_enabled", "h3_spectrum_enabled", "h3_realism_loras", "h3_fl2va_turbo8_enabled",
                    "compute_h3_teacache", "h3_sol_vae_enabled",
                )
            )
        )
    if pure_native_h3 and has_voice_ref and voice_ref_path and not bool(settings.get("allow_synthetic_voice_anchor", False)):
        from filmkit.pipeline.audio_sync import is_synthetic_tts_voice_anchor
        if is_synthetic_tts_voice_anchor(voice_ref_path):
            has_voice_ref = False
            voice_ref_path = None
    models, _ = graphs.resolve_all(client, resolve_cfg, with_upscale=do_upscale)
    if (not pure_native_h3) and bool(settings.get("h3_sol_vae_enabled", False)) and os.environ.get("FILMKIT_H3_SOL_VAE", "1") not in ("0", "false", "off"):
        sol_vae = graphs.resolve_sol_vae(client)
        if sol_vae:
            models["video_vae"] = sol_vae

    fps = 24
    snapped_len = estimate_h3_frame_length(
        duration, dialogue=dialogue, fps=fps, scene_mode=bool(settings.get("h3_scene_mode", True)),
        allow_long=True,
    )
    graphs.require_h3_context_windows(client, snapped_len)
    dims = resolve_h3_dims(aspect, str(settings.get("h3_resolution") or "768p"))
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    aligned_img = vid.normalize_first_frame_image(
        ff, image_path,
        Path(image_path).with_name(f"{Path(image_path).stem}_aligned_{dims[0]}x{dims[1]}.jpg"),
        dims[0], dims[1], ffprobe=fp,
    )
    up_res = client.upload(aligned_img)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)
    uploaded_last: str | None = None
    if last_frame_path and Path(last_frame_path).is_file():
        aligned_last = vid.normalize_first_frame_image(
            ff, Path(last_frame_path),
            Path(last_frame_path).with_name(f"{Path(last_frame_path).stem}_aligned_{dims[0]}x{dims[1]}.jpg"),
            dims[0], dims[1], ffprobe=fp,
        )
        ul_res = client.upload(aligned_last)
        uploaded_last = ul_res["name"] if isinstance(ul_res, dict) else str(ul_res)
    uploaded_audios: list[str] = []
    uploaded_ref_imgs: list[str] = []
    uploaded_ref_videos: list[str] = []
    uploaded_guide_video: str | None = None
    uploaded_control_video: str | None = None
    fun_ctrl_patch: str | None = None
    face_closeup_indices: list[tuple[int, int, str]] = []
    angle34_indices: list[tuple[int, int, str]] = []
    if use_ref2va:
        if has_voice_ref and voice_ref_path:
            au_res = client.upload(Path(voice_ref_path))
            uploaded_audios.append(au_res["name"] if isinstance(au_res, dict) else str(au_res))
        if first_frame_only_studio:
            # 单拍首帧+声纹锁：直接将专属多视角首帧绑进 ref_images=[uploaded]（不额外叠加冲突的正面定妆照/大脸裁切）
            uploaded_ref_imgs.append(uploaded)
        else:
            for rp in extra_ref_paths[:9]:
                ri_res = client.upload(rp)
                uploaded_ref_imgs.append(ri_res["name"] if isinstance(ri_res, dict) else str(ri_res))
            # 自动从角色定妆照裁出 1024x1024 头肩大脸特写一并传入，实测可显著提升锁脸一致性（零重绘零漂移）
            if bool(settings.get("h3_face_closeup_refs", True)) and char_ref_items:
                for ci, (cp, lbl) in enumerate(char_ref_items, 1):
                    if len(uploaded_ref_imgs) >= 9:
                        break
                    fr_dst = cp.parent / f"{cp.stem}_faceref.jpg"
                    fr_p = face_lock_mod.make_face_closeup_ref(cp, fr_dst)
                    if fr_p and fr_p.is_file():
                        fr_res = client.upload(fr_p)
                        uploaded_ref_imgs.append(fr_res["name"] if isinstance(fr_res, dict) else str(fr_res))
                        face_closeup_indices.append((len(uploaded_ref_imgs), ci, lbl))
            # 若同目录存在 3/4 侧脸参考照（{stem}_angle34.jpg），自动挂载防止转头与 OTS 侧脸漂移
            if bool(settings.get("h3_multi_angle_refs", True)) and char_ref_items:
                for ci, (cp, lbl) in enumerate(char_ref_items, 1):
                    if len(uploaded_ref_imgs) >= 9:
                        break
                    ang_p = cp.parent / f"{cp.stem}_angle34.jpg"
                    if ang_p.is_file() and ang_p.stat().st_size > 10_000:
                        ang_res = client.upload(ang_p)
                        uploaded_ref_imgs.append(ang_res["name"] if isinstance(ang_res, dict) else str(ang_res))
                        angle34_indices.append((len(uploaded_ref_imgs), ci, lbl))
        for vp in valid_ref_videos:
            rv_res = client.upload(vp)
            uploaded_ref_videos.append(rv_res["name"] if isinstance(rv_res, dict) else str(rv_res))
        if guide_video_path and Path(guide_video_path).is_file():
            gv_res = client.upload(Path(guide_video_path))
            uploaded_guide_video = gv_res["name"] if isinstance(gv_res, dict) else str(gv_res)
        if control_video_path and Path(control_video_path).is_file():
            fun_ctrl_patch = graphs.resolve_h3_fun_controlnet(client)
            if fun_ctrl_patch:
                cv_res = client.upload(Path(control_video_path))
                uploaded_control_video = cv_res["name"] if isinstance(cv_res, dict) else str(cv_res)

    has_char_refs = bool(use_ref2va and not first_frame_only_studio and char_ref_items and uploaded_ref_imgs)
    h3_prompt = build_h3_multimodal_prompt(
        prompt,
        motion=motion,
        lock_camera=bool(settings.get("lock_camera")),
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
    if first_frame_only_studio and "preserve the exact lighting direction" not in h3_prompt.lower():
        _ff_light_lock = (
            "Consistent lighting: preserve the exact lighting direction, practical light sources, "
            "and color temperature established in <Picture 1>."
        )
        if "integrated_multimodal_description:" in h3_prompt:
            h3_prompt = h3_prompt.replace(
                "integrated_multimodal_description:",
                f"{_ff_light_lock}\n\nintegrated_multimodal_description:",
                1,
            )
        else:
            h3_prompt = f"{_ff_light_lock}\n\n{h3_prompt}"
    if use_ref2va and not first_frame_only_studio and uploaded_ref_imgs:
        ref_clauses: list[str] = []
        for idx_c, (_, lbl) in enumerate(char_ref_items[: len(uploaded_ref_imgs)], 1):
            ref_clauses.append(
                f"<Picture {idx_c}> is the exact real-life facial identity, bone structure, age, hair, and clothing of {lbl}; strictly preserve the exact face of <Picture {idx_c}> across every frame without morphing or identity drift."
            )
        for f_idx, c_idx, lbl in face_closeup_indices:
            ref_clauses.append(
                f"<Picture {f_idx}> is a close-up of {lbl}'s face — the same person as <Picture {c_idx}>; match these exact facial features."
            )
        for a_idx, c_idx, lbl in angle34_indices:
            ref_clauses.append(
                f"<Picture {a_idx}> is a 3/4 side-profile view of {lbl} — the same person as <Picture {c_idx}>; preserve their exact nose bridge, jawline and hairstyle from angled shots."
            )
        if uploaded_guide_video:
            ref_clauses.append(
                "Continue seamlessly from the opening guide frames' exact lighting, color temperature, wardrobe, and motion momentum with zero flash or jump cut."
            )
        if uploaded_ref_videos:
            for vi in range(1, len(uploaded_ref_videos) + 1):
                ref_clauses.append(
                    f"<Video {vi}> is a motion reference: follow its natural body movement, timing and camera motion while preserving the characters, costumes and location described here."
                )
        if scene_ref_idx and scene_ref_idx <= len(uploaded_ref_imgs):
            ref_clauses.append(
                f"Preserve the exact environment architecture, lighting, and color palette of <Picture {scene_ref_idx}> throughout."
            )
        if ref_clauses:
            h3_prompt = " ".join(ref_clauses) + "\n\n" + h3_prompt
    from filmkit.serve.studio_store import resolve_h3_speed_tier
    h3_steps, use_tc, tc_thresh = resolve_h3_speed_tier(settings)
    if pure_native_h3:
        use_sched_sol = False
        use_sol_attn = False
        use_liteca = False
        use_tc = False
    else:
        sched_sol_env = str(os.environ.get("FILMKIT_H3_SCHED_SOL_ATTN", "0") or "0").strip().lower()
        use_sched_sol = bool(
            (settings.get("h3_sched_sol_attn_enabled", False) or sched_sol_env in ("1", "true", "on", "yes"))
            and sched_sol_env not in ("0", "false", "off", "none")
            and graphs.resolve_h3_sched_sol_attn(client)
        )
        sol_env = str(os.environ.get("FILMKIT_H3_SOL_ATTN", "0") or "0").strip().lower()
        sol_explicit_on = bool(settings.get("h3_sol_attn_enabled") or sol_env in ("1", "true", "on", "all"))
        sol_draft_auto = bool(sol_env not in ("0", "false", "off", "none") and int(h3_steps) <= 10)
        use_sol_attn = bool((not use_sched_sol) and (sol_explicit_on or sol_draft_auto) and graphs.resolve_sol_attn(client))
        liteca_env = str(os.environ.get("FILMKIT_H3_LITECA", "0") or "0").strip().lower()
        use_liteca = bool(
            (settings.get("h3_liteca_enabled", False) or liteca_env in ("1", "true", "on", "yes"))
            and liteca_env not in ("0", "false", "off", "none")
            and h3_steps >= 13
            and graphs.resolve_h3_liteca(client)
        )
    cfg = {
        "width": dims[0],
        "height": dims[1],
        "fps": fps,
        "steps": h3_steps,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "shift_video": 12.0,
        "shift_audio": 3.0,
        "ref_image_size": str(settings.get("h3_ref_image_size") or "max").strip() or "max",
        "h3_pure_native": pure_native_h3,
        "h3_sched_sol_attn": (dict(graphs.H3_SCHED_SOL_ATTN_DEFAULTS) if use_sched_sol else False),
        "h3_sol_attn": ({"tau": 1.0, "thresh_type": "diag", "int8_qk": False, "int8_pv": False} if use_sol_attn else False),
        "h3_safe_sage_attention": (False if (pure_native_h3 or use_sched_sol or use_sol_attn) else bool(
            settings.get("compute_h3_safe_sage_attention", False)
            and client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
        )),
        "h3_tara": bool(uploaded_ref_videos and graphs.resolve_h3_tara(client)),
        "h3_liteca": (dict(graphs.H3_LITECA_DEFAULTS) if use_liteca else False),
        "h3_spectrum": bool(
            (not pure_native_h3)
            and (not use_liteca)
            and settings.get("h3_spectrum_enabled", False)
            and h3_steps >= 13
            and graphs.resolve_h3_spectrum(client)
        ),
        "h3_teacache": bool((not pure_native_h3) and use_tc and client.has_node("TeaCache")),
        "h3_teacache_thresh": tc_thresh,
    }
    added_trigs: list[str] = []
    if extra_loras:
        cfg["loras"] = list(extra_loras)
        for _el in extra_loras:
            if isinstance(_el, dict):
                _tg = str(_el.get("trigger") or _el.get("lora_trigger") or "").strip()
                if _tg and _tg not in added_trigs:
                    added_trigs.append(_tg)
    # 若本地 films/_loras 与远端 ComfyUI 均存在对应同项目角色 LoRA，自动装配并注入触发词（严禁空前缀跨剧盲配）
    if bool(settings.get("h3_auto_character_loras", True)) and char_ref_items:
        from filmkit.pipeline import h3_lora_trainer as _hlt
        default_ld = Path(os.environ.get("FILMKIT_ROOT") or Path(__file__).resolve().parents[2]) / "films" / "_loras"
        lora_dir = Path(str(settings.get("lora_dir") or default_ld))
        proj_pref = str(settings.get("character_lora_prefix") or settings.get("project_slug") or "").strip()
        char_keys = [Path(cp).stem.replace("char_", "") for cp, _ in char_ref_items if cp]
        auto_loras, auto_trigs = (
            _hlt.resolve_auto_character_loras(
                char_keys, lora_dir, proj_pref,
                strength=float(settings.get("character_lora_strength", 0.72) or 0.72),
            )
            if proj_pref
            else ([], [])
        )
        if auto_loras:
            remote_loras: set[str] = set()
            try:
                oi = client.object_info("LoraLoaderModelOnly") if hasattr(client, "object_info") else {}
                node_oi = (oi.get("LoraLoaderModelOnly") if (isinstance(oi, dict) and "LoraLoaderModelOnly" in oi) else oi) or {}
                req_in = node_oi.get("input", {}).get("required", {}) if isinstance(node_oi, dict) else {}
                ln_spec = req_in.get("lora_name")
                if isinstance(ln_spec, list) and ln_spec and isinstance(ln_spec[0], list):
                    remote_loras = {str(x) for x in ln_spec[0]}
            except Exception:
                remote_loras = set()
            cur_loras = list(cfg.get("loras") or [])
            seen_ln = {str(x.get("name") if isinstance(x, dict) else (x[0] if isinstance(x, (list, tuple)) else x)) for x in cur_loras}
            for (ln, st_v), tg in zip(auto_loras, auto_trigs):
                if remote_loras and ln not in remote_loras:
                    continue
                if ln not in seen_ln:
                    cur_loras.append({"name": ln, "strength": st_v})
                    seen_ln.add(ln)
                if tg and tg not in added_trigs:
                    added_trigs.append(tg)
            if cur_loras:
                cfg["loras"] = cur_loras
    # 非纯净原生模式下才允许按需挂载写实/动作 LoRA 与 FL2VA Turbo 8步（默认均关闭，杜绝跨模型错配与画面塑料化）
    if not pure_native_h3:
        _rl_loras, _rl_trigs = graphs.resolve_h3_realism_loras(
            client,
            enabled=bool(settings.get("h3_realism_loras", False)),
            preset=preset,
        )
        if _rl_loras:
            cfg, _ = graphs.apply_h3_realism_loras(cfg, "", loras=_rl_loras, triggers=None)
            for _tg in _rl_trigs:
                if _tg and _tg not in added_trigs:
                    added_trigs.append(_tg)
        _tier_raw = str(settings.get("h3_speed_tier") or "").strip().lower()
        if (
            (not use_ref2va)
            and _tier_raw != "ultra"
            and bool(settings.get("h3_fl2va_turbo8_enabled", False))
        ):
            _fl2va_t8 = graphs.resolve_h3_fl2va_turbo8_lora(client)
            if _fl2va_t8:
                cfg = graphs.apply_h3_fl2va_turbo8(cfg, _fl2va_t8)
    want_latent_upscale = str(settings.get("h3_upscale_engine") or "seedvr2").strip().lower() == "h3_latent"
    can_save_latent = bool(
        settings.get("h3_save_video_latent", True)
        and want_latent_upscale
        and client.has_node("LTXVSeparateAVLatent")
        and client.has_node("SaveLatent")
    )
    if beats and use_ref2va:
        from filmkit import cinematography as cine

        scene_shot = {
            "length": snapped_len,
            "refs": [lbl for _, lbl in char_ref_items],
            "cast_names": {lbl: lbl for _, lbl in char_ref_items},
            "beats": list(beats),
            "location": prompt[:180],
            "_audio_speakers": [char_ref_items[0][1]] if (uploaded_audios and char_ref_items) else [],
            "_face_ref_index": {lbl: f_idx for f_idx, _, lbl in face_closeup_indices},
            "_angle_ref_index": {lbl: a_idx for a_idx, _, lbl in angle34_indices},
            "_scene_ref_index": (scene_ref_idx if (scene_ref_idx and scene_ref_idx <= len(uploaded_ref_imgs)) else 0),
            "_has_tail_guide": bool(uploaded_guide_video),
        }
        h3_prompt = cine.build_multishot_scene_prompt(
            scene_shot,
            style_base=str(settings.get("style_base") or settings.get("project_style") or ""),
            portrait_look=str(settings.get("portrait_look") or "auto"),
            preset=preset,
        )
    if added_trigs:
        missing_trigs = [tg for tg in added_trigs if tg and tg not in h3_prompt]
        if missing_trigs:
            h3_prompt = ", ".join(missing_trigs) + ", " + h3_prompt
    base_seed = int(time.time() * 1000) % (2**31 - 1)
    prefix = f"filmkit_i2v_{uuid.uuid4().hex[:8]}"

    def _run_once(cur_cfg: dict[str, Any], cur_prompt: str, cur_seed: int, dst_file: Path) -> None:
        def _build(c_cfg: dict[str, Any]) -> dict[str, Any]:
            if use_ref2va:
                return graphs.h3_reference_graph(
                    c_cfg, models, cur_prompt, cur_seed, snapped_len,
                    uploaded_ref_imgs, prefix,
                    ref_audio_names=uploaded_audios,
                    first_frame=(None if (beats or uploaded_guide_video) else uploaded),
                    last_frame=uploaded_last,
                    ref_video_names=(uploaded_ref_videos or None),
                    guide_video_name=uploaded_guide_video,
                    control_video_name=uploaded_control_video,
                    control_model_patch=(fun_ctrl_patch if uploaded_control_video else None),
                    save_video_latent=can_save_latent,
                )
            return graphs.h3_graph(
                c_cfg, models, cur_prompt, cur_seed, snapped_len, prefix,
                first_frame=uploaded, last_frame=uploaded_last,
                save_video_latent=can_save_latent,
            )

        if hasattr(client, "ensure_model_clean"):
            client.ensure_model_clean(f"gen:{models.get('diffusion') or ('h3_ref2va' if use_ref2va else 'h3')}")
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
            if ("out of memory" in msg.lower() or "OutOfMemory" in msg) and hasattr(client, "free"):
                if not (hasattr(client, "busy") and client.busy()):
                    client.free()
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
        dst_latent = dst_file.with_suffix(".latent")
        dst_latent.unlink(missing_ok=True)
        if can_save_latent:
            lat_outs = client.outputs(entry, kinds=("latents",))
            if lat_outs:
                try:
                    client.download(lat_outs[-1], dst_latent)
                except Exception:
                    dst_latent.unlink(missing_ok=True)

    do_vlm_qc = bool(settings.get("vlm_qc_enabled", True)) if vlm_qc is None else bool(vlm_qc)
    _req_events = vlm_qc_mod.shot_events({"must_show_events": settings.get("must_show_events"), "beats": beats})
    _, _spoken_chk = _split_dialogue_speaker(dialogue)
    do_asr_qc = bool(settings.get("asr_qc_enabled", do_vlm_qc)) and bool(_spoken_chk) and (vlm_qc is not False)
    max_qc_retries = max(0, min(2, int(settings.get("vlm_qc_max_retries", 1)))) if (do_vlm_qc or do_asr_qc) else 0

    raw_best = out_path.with_suffix(".h3_raw.mp4") if do_upscale else out_path
    cur_prompt = h3_prompt
    best_rank: tuple[bool, bool, float] | None = None
    best_tmp: Path | None = None
    best_issues: list[str] = []
    best_report = None
    qc_suffix = ""
    try:
        for attempt in range(max_qc_retries + 1):
            cur_seed = base_seed + attempt * 7919
            cand_file = raw_best if attempt == 0 else out_path.with_suffix(f".qc_r{attempt}.mp4")
            _run_once(cfg, cur_prompt, cur_seed, cand_file)
            if not do_vlm_qc and not do_asr_qc and not _req_events:
                best_tmp = cand_file
                break
            from concurrent.futures import ThreadPoolExecutor
            from filmkit.pipeline import motion_qc as motion_qc_mod

            # 3 路只读质检（VLM / ASR+声纹 / Farneback+GNM-729）并发执行，缩短演播台热卡轮间空等
            with ThreadPoolExecutor(max_workers=3) as _sq_pool:
                f_qc = (
                    _sq_pool.submit(
                        vlm_qc_mod.evaluate_shot_clip,
                        cand_file,
                        first_frame_path=image_path,
                        ref_face_paths=[Path(it[0]) for it in (char_ref_items or []) if it and it[0]],
                        prompt_context=prompt,
                        preset=preset,
                        must_show_events=_req_events,
                        settings=settings,
                    )
                    if do_vlm_qc
                    else None
                )
                f_asr = (
                    _sq_pool.submit(
                        audio_sync_mod.evaluate_shot_audio,
                        cand_file, _spoken_chk, settings=settings,
                        voice_anchor_path=Path(voice_ref_path) if voice_ref_path else None,
                    )
                    if do_asr_qc
                    else None
                )
                f_dyn = (
                    _sq_pool.submit(motion_qc_mod.evaluate_clip_dynamics, cand_file, has_speech=bool(_spoken_chk))
                    if do_vlm_qc
                    else None
                )
                qc = f_qc.result() if f_qc is not None else vlm_qc_mod.unchecked_events(
                    {"passed": True, "skipped": True, "reason": "disabled"}, _req_events,
                )
                asr = f_asr.result() if f_asr is not None else {"passed": True, "skipped": True, "match_ratio": 1.0}
                dyn = f_dyn.result() if f_dyn is not None else {"ok": True, "skipped": True, "dynamics_score": 0.75}
            framing = {"motion": motion, "shot_scale": shot_scale, "beats": beats, "must_show_events": _req_events}
            decision = vlm_qc_mod.review_candidate(qc, asr, dyn, attempt=attempt, shot=framing)
            if best_rank is None or decision.rank > best_rank:
                best_rank = decision.rank
                if best_tmp and best_tmp != cand_file and best_tmp != raw_best:
                    best_tmp.unlink(missing_ok=True)
                best_tmp = cand_file
                qc_suffix = decision.suffix
                best_issues = decision.issues
                if _req_events:
                    best_report = {
                        "passed": decision.passed, "review_pending": decision.pending, "vlm": qc, "asr": asr,
                        "issues": best_issues, "attempt": attempt,
                    }
            if decision.passed or decision.pending or attempt >= max_qc_retries:
                break
            next_prompt = h3_prompt
            if not qc.get("passed") and not qc.get("skipped"):
                next_prompt = vlm_qc_mod.build_reroll_prompt(next_prompt, str(qc.get("fix_hint") or ""))
            if not asr.get("passed") and not asr.get("skipped"):
                next_prompt = audio_sync_mod.build_audio_reroll_prompt(next_prompt, asr)
            if (
                decision.face_failed
                or bool(dyn.get("stiff_flag"))
                or bool(dyn.get("burned_subtitle_flag"))
                or bool(dyn.get("unplanned_cut_flag"))
            ):
                gnm_hint = vlm_qc_mod.motion_reroll_hint(dyn, has_speech=bool(_spoken_chk), shot=framing)
                next_prompt = vlm_qc_mod.build_reroll_prompt(next_prompt, gnm_hint)
            cur_prompt = next_prompt
        if best_tmp and best_tmp != raw_best and best_tmp.is_file():
            shutil.move(str(best_tmp), str(raw_best))
            best_lat = best_tmp.with_suffix(".latent")
            if best_lat.is_file():
                shutil.move(str(best_lat), str(raw_best.with_suffix(".latent")))
            else:
                raw_best.with_suffix(".latent").unlink(missing_ok=True)
        if best_report:
            from filmkit.pipeline.shots import write_qc_report
            write_qc_report(out_path, best_report, attempts=attempt + 1)
        if qc_suffix.endswith("!") and str(settings.get("qc_fail_policy") or "warn").strip().lower() == "block":
            raw_best.unlink(missing_ok=True)
            raw_best.with_suffix(".latent").unlink(missing_ok=True)
            raise RuntimeError(
                f"该镜生成 {attempt + 1} 次，尚未通过质检（{'; '.join(map(str, best_issues))[:240]}），"
                "已按「质检不合格不入片」策略丢弃，请检查质检服务或调整描述后重拍"
            )
    finally:
        for attempt in range(1, max_qc_retries + 1):
            leftover = out_path.with_suffix(f".qc_r{attempt}.mp4")
            if leftover != raw_best:
                leftover.unlink(missing_ok=True)
                leftover.with_suffix(".latent").unlink(missing_ok=True)

    fl_suffix = ""
    if char_ref_items and raw_best.is_file():
        applied, _ = face_lock_mod.apply_shot_face_lock(
            raw_best, char_ref_items, settings, shot_scale=shot_scale,
        )
        if applied:
            fl_suffix = "+fl"

    base_tag = "comfy_h3_ref2va" if use_ref2va else "comfy_h3"
    if do_upscale and qc_suffix.endswith("!") and settings.get("qc_fail_policy") != "warn":
        raw_best.replace(out_path)
        return out_path, f"{base_tag}{qc_suffix}{fl_suffix}"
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
    from filmkit.serve.engine_adapters.volc_ark import _encode_data_url as _impl
    return _impl(img_path)


def _extract_ark_video_url(data: dict[str, Any]) -> str:
    from filmkit.serve.engine_adapters.volc_ark import extract_ark_video_url
    return extract_ark_video_url(data)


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
    portrait_look: str = "auto",
) -> str:
    from filmkit.serve.engine_adapters.volc_ark import build_volc_ark_prompt
    return build_volc_ark_prompt(
        prompt, _split_dialogue_speaker,
        dialogue=dialogue, acting=acting, speaker_info=speaker_info,
        other_cast=other_cast, sfx=sfx, motion=motion, preset=preset,
        has_bgm=has_bgm, has_first_frame=has_first_frame,
        portrait_look=portrait_look,
    )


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
    ref_image_paths: list[Path] | None = None,
    ref_image_labels: list[str] | None = None,
    multi_shot_segments: list[dict[str, Any]] | None = None,
    shot_scale: str = "",
) -> tuple[Path, str]:
    from filmkit.serve.engine_adapters.volc_ark import animate_via_volc_ark
    return animate_via_volc_ark(
        image_path, prompt, aspect, duration, settings, out_path, _split_dialogue_speaker,
        dialogue=dialogue, acting=acting, speaker_info=speaker_info, other_cast=other_cast,
        sfx=sfx, motion=motion, preset=preset, has_bgm=has_bgm,
        last_frame_path=last_frame_path, scene_ref_path=scene_ref_path,
        ref_image_paths=ref_image_paths, ref_image_labels=ref_image_labels,
        multi_shot_segments=multi_shot_segments, shot_scale=shot_scale,
    )


def build_kling_multishot_payload(
    model: str,
    prompt: str,
    ratio: str,
    duration: float,
    *,
    image_data_url: str = "",
    multi_shot_segments: list[dict[str, Any]] | None = None,
    has_audio: bool = True,
) -> dict[str, Any]:
    """构造商业视频网关请求体（原生支持 Kling 3.0 Custom Multi-Shot 最多 6 切镜/15s + 原生音频，兼容单镜回退）。"""
    from filmkit.pipeline.dialogue import sanitize_mandarin_dialogue_text

    m_low = (model or "kling-3.0").strip().lower()
    is_kling3 = "kling" in m_low and any(tok in m_low for tok in ("3.0", "3-0", "v3", "o3"))
    max_dur = 30 if ("2-5" in m_low or "2.5" in m_low) else 15

    segs = [s for s in (multi_shot_segments or []) if isinstance(s, dict)]
    if len(segs) >= 2:
        # Kling 3.0 Custom Multi-Shot 协议（上限 6 切镜、总长上限 15s，各切镜时长整数分配之和等于总时长）
        clipped = segs[:6]
        raw_durs = [max(2.0, float(s.get("duration") or 3.5)) for s in clipped]
        total_raw = sum(raw_durs)
        target_total = max(len(clipped) * 2, min(max_dur, int(round(total_raw))))
        scale = target_total / max(1e-3, total_raw)
        alloc = [max(1, int(round(d * scale))) for d in raw_durs]
        diff = target_total - sum(alloc)
        if diff != 0 and alloc:
            alloc[-1] = max(1, alloc[-1] + diff)

        multi_prompt = []
        combined_lines = []
        any_audio = False
        for i, (seg, s_dur) in enumerate(zip(clipped, alloc), 1):
            p_txt = directed_action(seg)
            dial = str(seg.get("dialogue") or "").strip()
            spk, line = _split_dialogue_speaker(dial, seg.get("cast"))
            line = sanitize_mandarin_dialogue_text(line)
            if line:
                any_audio = True
                who = spk or "Speaker"
                p_txt = f"{p_txt} {who} speaks clearly in standard Mandarin: \"{line}\"".strip()
            sfx = str(seg.get("sfx") or "").strip()
            if sfx:
                any_audio = True
                p_txt = f"{p_txt} Ambient foley: {sfx}.".strip()
            multi_prompt.append({
                "index": i,
                "prompt": p_txt or f"Shot {i}, natural live-action continuation",
                "duration": str(int(s_dur)),
            })
            combined_lines.append(f"[Shot {i} ({s_dur}s)] {multi_prompt[-1]['prompt']}")

        payload: dict[str, Any] = {
            "model": model,
            "prompt": "\n".join(combined_lines),
            "aspect_ratio": ratio,
            "duration": int(sum(alloc)),
            "multi_shot": True,
            "shot_type": "customize",
            "multi_prompt": multi_prompt,
            "sound": "on" if (has_audio or any_audio) else "off",
        }
        if image_data_url:
            payload["image"] = image_data_url
        return payload

    dur = max(4, min(max_dur, int(round(float(duration or 5.0)))))
    payload = {
        "model": model,
        "prompt": prompt,
        "aspect_ratio": ratio,
        "duration": dur,
    }
    if image_data_url:
        payload["image"] = image_data_url
    if is_kling3 and has_audio:
        payload["sound"] = "on"
    return payload


def _animate_via_openai_compat(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    other_cast: list[str] | None = None,
    sfx: str = "",
    multi_shot_segments: list[dict[str, Any]] | None = None,
) -> tuple[Path, str]:
    base_url = (settings.get("video_api_base_url") or "").strip().rstrip("/")
    api_key = (settings.get("video_api_key") or "").strip()
    model = (settings.get("video_api_model") or "kling-3.0").strip()
    if not base_url or not api_key:
        raise RuntimeError("尚未配置商业视频 API 网关地址或 Key，请先在「引擎设置」填写（支持 Kling 3.0 / Seedance 2.5 / Veo 3.1）。")

    image_data_url = ""
    if image_path and Path(image_path).is_file():
        mime = mimetypes.guess_type(str(image_path))[0] or "image/png"
        b64_img = base64.b64encode(Path(image_path).read_bytes()).decode("ascii")
        image_data_url = f"data:{mime};base64,{b64_img}"
    from filmkit.pipeline.dialogue import sanitize_mandarin_dialogue_text

    ratio = {"vertical": "9:16", "square": "1:1", "landscape": "16:9"}.get(aspect, "9:16")
    speaker, raw_spoken = _split_dialogue_speaker(dialogue, other_cast)
    spoken_line = sanitize_mandarin_dialogue_text(raw_spoken, strict_mandarin=True) if raw_spoken else ""
    eff_prompt = prompt
    if spoken_line and spoken_line not in eff_prompt:
        eff_prompt = f"{eff_prompt.rstrip('. ')}. {speaker or 'The speaker'} speaks in standard Mainland Mandarin Chinese: \"{spoken_line}\""
    if (sfx or "").strip() and sfx.strip() not in eff_prompt:
        eff_prompt = f"{eff_prompt.rstrip('. ')}. Ambient & SFX: {sfx.strip()}"
    has_audio = bool(spoken_line or (sfx or "").strip() or (multi_shot_segments and len(multi_shot_segments) >= 2))
    url = _resolve_endpoint(base_url, "/videos/generations")
    payload = build_kling_multishot_payload(
        model, eff_prompt, ratio, duration,
        image_data_url=image_data_url,
        multi_shot_segments=multi_shot_segments,
        has_audio=has_audio,
    )
    is_multishot = bool(payload.get("multi_shot"))
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"}
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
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
    tag_prefix = "video_api_multishot" if is_multishot else "video_api"
    if b64_vid:
        out_path.write_bytes(base64.b64decode(b64_vid))
        return out_path, f"{tag_prefix}:{model}"
    if video_url:
        with urllib.request.urlopen(video_url, timeout=180) as vr:
            out_path.write_bytes(vr.read())
        return out_path, f"{tag_prefix}:{model}"
    raise RuntimeError(f"视频网关未返回有效视频地址或数据: {str(res)[:240]}")


_MANDARIN_PRONUNCIATION_STANDARD = "standard Mainland Mandarin Chinese"


def build_pixel_face_crop(src_img: Path, out_path: Path) -> Path | None:
    from filmkit.serve.engine_adapters.gemini_omni import build_pixel_face_crop as _impl
    return _impl(src_img, out_path)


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
    portrait_look: str = "auto",
) -> str:
    """构造 Gemini Omni 自然语言提示词（强制约束 standard Mainland Mandarin Chinese 标准普通话发声）。"""
    from filmkit.serve.engine_adapters.gemini_omni import build_gemini_omni_prompt as _impl
    return _impl(
        prompt, _split_dialogue_speaker,
        aspect=aspect, duration=duration, resolution=resolution, task=task,
        char_ref_slots=char_ref_slots, scene_ref_slot=scene_ref_slot,
        has_last_frame=has_last_frame, dialogue=dialogue, acting=acting,
        speaker_info=speaker_info, other_cast=other_cast, sfx=sfx,
        voice_space=voice_space, preset=preset, motion=motion, has_bgm=has_bgm,
        portrait_look=portrait_look,
    )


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
    shot_scale: str = "",
) -> tuple[Path, str]:
    from filmkit.serve.engine_adapters.gemini_omni import animate_via_gemini_omni
    return animate_via_gemini_omni(
        image_path, prompt, aspect, duration, settings, out_path,
        _split_dialogue_speaker, upscale_clip_via_seedvr2,
        dialogue=dialogue, acting=acting, speaker_info=speaker_info,
        other_cast=other_cast, sfx=sfx, voice_space=voice_space,
        preset=preset, motion=motion, has_bgm=has_bgm, upscale=upscale,
        ref_image_paths=ref_image_paths, ref_image_labels=ref_image_labels,
        last_frame_path=last_frame_path, scene_ref_path=scene_ref_path,
        vlm_qc=vlm_qc, shot_scale=shot_scale,
    )

def _animate_via_comfy_wan22(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    last_frame_path: Path | None = None,
    preset: str = "",
    motion: str = "",
    comfy_host: str | None = None,
    character_loras: list[dict[str, Any]] | None = None,
) -> tuple[Path, str]:
    """本地开源阿里 Wan 2.2 I2V/TI2V 生成（支持 14B 高低噪双模、5B 单模、首尾双帧与角色专属 LoRA 注入）。"""
    from filmkit import graphs
    from filmkit.comfy import ComfyClient

    host = (comfy_host or settings.get("comfy_host") or "").strip()
    if not host:
        raise RuntimeError("请先在系统设置中配置 ComfyUI 节点地址或登记常驻 GPU 集群节点")
    client = ComfyClient(host)
    if not client.has_node("WanImageToVideo"):
        raise RuntimeError("当前 ComfyUI 节点未包含 WanImageToVideo 原生节点，请升级 ComfyUI 至最新版并安装 Wan 2.2 权重")

    w, h = (768, 1280) if aspect == "vertical" else ((960, 960) if aspect == "square" else (1280, 768))
    fps = 16.0
    length = graphs.snap_len(max(17, int(round(max(1.5, float(duration or 4.0)) * fps)) + 1), engine="wan22")
    cfg = {
        "engine": "wan22",
        "width": w,
        "height": h,
        "fps": fps,
        "wan_fps": fps,
        "wan_steps": int(settings.get("wan_steps") or 20),
        "wan_cfg": float(settings.get("wan_cfg") or 3.5),
        "wan_shift": float(settings.get("wan_shift") or 5.0),
        "wan_use_flf2v": client.has_node("WanFirstLastFrameToVideo"),
        "gen_crf": 18,
    }
    models, _ = graphs.resolve_wan22_models(client, cfg)
    first_up = client.upload(image_path) if (image_path and image_path.is_file()) else None
    first_ref = first_up["name"] if isinstance(first_up, dict) else (str(first_up) if first_up else None)
    last_up = client.upload(last_frame_path) if (last_frame_path and last_frame_path.is_file()) else None
    last_ref = last_up["name"] if isinstance(last_up, dict) else (str(last_up) if last_up else None)

    lora_entries: list[dict[str, Any]] = []
    triggers: list[str] = []
    for lr in (character_loras or []):
        lname = str(lr.get("lora_path") or lr.get("name") or "").strip()
        if not lname:
            continue
        lora_entries.append({
            "name": Path(lname).name,
            "strength": float(lr.get("lora_strength", lr.get("strength", 0.85)) or 0.85),
        })
        trig = str(lr.get("lora_trigger") or "").strip()
        if trig and trig.lower() not in prompt.lower():
            triggers.append(trig)
    genre_hint = (GENRE_DIRECTING_RULES.get(preset) or {}).get("shot") or ""
    full_prompt = ", ".join(p for p in [*triggers, prompt.strip(), motion.strip(), genre_hint] if p)

    seed = random.randint(1, 2**31 - 1)
    g = graphs.wan22_i2v_graph(
        cfg, models, full_prompt, seed, length,
        filename_prefix=f"filmkit_wan22_{uuid.uuid4().hex[:6]}",
        first_frame=first_ref,
        last_frame=last_ref,
        loras=lora_entries,
    )
    pid = client.submit(g)
    entry = client.wait(pid, timeout=1800)
    outs = ComfyClient.outputs(entry, kinds=("videos", "gifs"))
    if not outs:
        raise RuntimeError("Wan 2.2 生成完成但 ComfyUI 未返回视频文件")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[-1], out_path)
    tag = f"comfy_wan22:{models.get('wan_mode', 'single')}"
    if lora_entries:
        tag += f"+lora({len(lora_entries)})"
    return out_path, tag


def _animate_via_comfy_ltx25(
    image_path: Path | None,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
    *,
    dialogue: str = "",
    sfx: str = "",
    comfy_host: str | None = None,
) -> tuple[Path, str]:
    """本地开源 Lightricks LTX-2.5 高速原生多镜/音画通道（适合空镜、过渡镜、快速剧情试拍与高吞吐混拍）。"""
    from filmkit import graphs
    from filmkit.comfy import ComfyClient

    host = (comfy_host or settings.get("comfy_host") or "").strip()
    if not host:
        raise RuntimeError("尚未配置 ComfyUI 地址，无法运行 LTX-2.5")
    client = ComfyClient(host, timeout=180)
    dims = {"vertical": (576, 1024), "square": (768, 768), "landscape": (1024, 576)}.get(aspect, (576, 1024))
    fps = 24
    raw_len = max(41, min(481, int(round(max(2.0, float(duration or 4.0)) * fps))))
    # LTX 帧长需满足 8k + 1 网格
    length = ((raw_len - 1 + 4) // 8) * 8 + 1
    cfg = {
        "engine": "ltx25",
        "width": dims[0],
        "height": dims[1],
        "fps": fps,
        "length": length,
        "steps": int(settings.get("ltx_steps") or 20),
    }
    models, _ = graphs.resolve_all(client, cfg, with_upscale=False)
    ltx_prompt = (prompt or "").strip()
    if dialogue:
        ltx_prompt = f"{ltx_prompt} Spoken dialogue in standard Mandarin: \"{dialogue.strip()}\"".strip()
    if sfx:
        ltx_prompt = f"{ltx_prompt} Ambient sound: {sfx.strip()}.".strip()
    seed = int(time.time() * 1000) % 2147483647
    prefix = f"filmkit_ltx25_{uuid.uuid4().hex[:8]}"
    graph = graphs.ltx25_graph(cfg, models, ltx_prompt, seed, length, prefix)
    if hasattr(client, "ensure_model_clean"):
        client.ensure_model_clean(f"gen:ltx25:{models.get('diffusion', 'ltx25')}")
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=1800)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError("ComfyUI LTX-2.5 生成已完成但未产出视频文件。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[-1], out_path)
    return out_path, f"comfy_ltx25:{models.get('diffusion', 'ltx25')}"


def verify_required_actions(
    clip: Path, source: str, settings: dict[str, Any], *, prompt: str, preset: str = "",
) -> tuple[Path, str]:
    """没有原生重抽循环的引擎，在单镜下载或多镜实际切分之后再核对动作。"""
    from filmkit.pipeline import vlm_qc

    events = vlm_qc.required_events(settings.get("must_show_events"))
    if not events:
        return clip, source
    qc = vlm_qc.evaluate_shot_clip(
        clip, prompt_context=prompt, preset=preset, settings=settings, must_show_events=events,
    )
    decision = vlm_qc.review_candidate(qc, {"passed": True, "skipped": True}, shot={"must_show_events": events})
    from filmkit.pipeline.shots import write_qc_report
    write_qc_report(clip, {
        "passed": decision.passed, "review_pending": decision.pending, "vlm": qc, "source": source + decision.suffix,
    })
    if not decision.passed and str(settings.get("qc_fail_policy") or "warn").strip().lower() == "block":
        raise RuntimeError("必达动作质检未通过：" + "、".join(decision.issues))
    return clip, source + decision.suffix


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
    multi_shot_segments: list[dict[str, Any]] | None = None,
    shot_scale: str = "",
    character_loras: list[dict[str, Any]] | None = None,
) -> tuple[Path, str]:
    """将单镜转为动态视频候选：
    - `comfy_h3`: ComfyUI MiniMax-H3 原生音画 / ref2va 声纹与原照锁脸 + VLM 质检 + 可选超分
    - `comfy_wan22`: 本地开源阿里 Wan 2.2（14B 高低噪双模 / 5B TI2V）+ 角色专属 LoRA 权重注入
    - `gemini_omni`: 官方 Google Gemini Omni 多图原照锁脸 (`reference_to_video` 自动像素人脸裁切 + 空景板，免抢卡/自带原生中文对白)
    - `openai_compat`: 商业视频网关（Kling / Seedance / Veo）
    """
    engine = (settings.get("video_i2v_engine") or "comfy_h3").strip().lower()
    if engine == "auto" or bool(settings.get("hybrid_routing_enabled", False)):
        from filmkit.serve.engine_adapters.hybrid_router import select_shot_engine

        routed = select_shot_engine(
            {
                "prompt": prompt,
                "dialogue": dialogue,
                "shot_scale": shot_scale,
                "cast": list(other_cast or []) + ([speaker_info["name"]] if isinstance(speaker_info, dict) and speaker_info.get("name") else []),
                "duration": duration,
                "must_show_events": settings.get("must_show_events") or [],
            },
            settings,
        )
        engine = routed["engine"]
    if settings.get("must_show_events"):
        prompt = directed_action({"prompt": prompt, "must_show_events": settings["must_show_events"]})

    def reviewed(result: tuple[Path, str]) -> tuple[Path, str]:
        qc_settings = settings if vlm_qc is None else {**settings, "vlm_qc_enabled": vlm_qc}
        return verify_required_actions(*result, qc_settings, prompt=prompt, preset=preset)

    if engine == "comfy_ltx25":
        return reviewed(_animate_via_comfy_ltx25(
            image_path, prompt, aspect, duration, settings, out_path,
            dialogue=dialogue,
            sfx=sfx,
            comfy_host=comfy_host,
        ))
    if engine == "comfy_wan22":
        return reviewed(_animate_via_comfy_wan22(
            image_path, prompt, aspect, duration, settings, out_path,
            last_frame_path=last_frame_path,
            preset=preset,
            motion=motion,
            comfy_host=comfy_host,
            character_loras=character_loras,
        ))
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
            shot_scale=shot_scale,
        )
    if engine == "volc_ark" or (engine == "openai_compat" and is_volc_ark_video_settings(settings)):
        return reviewed(_animate_via_volc_ark(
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
            ref_image_paths=ref_image_paths,
            ref_image_labels=ref_image_labels,
            multi_shot_segments=multi_shot_segments if settings.get("multi_shot_enabled", True) else None,
            shot_scale=shot_scale,
        ))
    if engine == "openai_compat":
        ms_segs = multi_shot_segments if settings.get("multi_shot_enabled", True) else None
        if not ms_segs and (not image_path or not image_path.is_file()):
            raise RuntimeError("请先为该分镜生成或上传一张静态参考图，再执行图转动态视频。")
        return reviewed(_animate_via_openai_compat(
            image_path, prompt, aspect, duration, settings, out_path,
            dialogue=dialogue, other_cast=other_cast, sfx=sfx, multi_shot_segments=ms_segs,
        ))
    if not image_path or not image_path.is_file():
        raise RuntimeError("请先为该分镜生成或上传一张静态参考图，再执行图转动态视频。")
    h3_extra_loras: list[Any] = []
    for cl in list(character_loras or []):
        if isinstance(cl, dict):
            raw_lp = str(cl.get("lora_path") or cl.get("path") or "").strip()
            if raw_lp:
                raw_st = cl.get("lora_strength")
                if raw_st in (None, ""):
                    raw_st = cl.get("strength")
                entry_lora: dict[str, Any] = {
                    "name": Path(raw_lp).name,
                    "strength": float(raw_st if raw_st not in (None, "") else 0.75),
                }
                trig = str(cl.get("lora_trigger") or cl.get("trigger") or "").strip()
                if trig:
                    entry_lora["trigger"] = trig
                h3_extra_loras.append(entry_lora)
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
        shot_scale=shot_scale,
        extra_loras=(h3_extra_loras or None),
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
            motion="locked_static", crf=16, preset="fast",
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
            "lip_redrive_mode": str(settings.get("lip_redrive_mode") or "auto").strip().lower(),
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

    used_mode = str(cfg.get("_lip_engine_used") or "infinitetalk")
    return out_path, f"comfy_{used_mode}:v2v"


def probe_comfyui(host: str) -> dict[str, Any]:
    from filmkit.serve.security import validate_outbound_url

    url = (host or "").strip().rstrip("/")
    if not url:
        return {"ok": False, "error": "地址为空"}
    try:
        validate_outbound_url(url)
        with urllib.request.urlopen(f"{url}/system_stats", timeout=4) as r:
            stats = json.loads(r.read().decode("utf-8"))
        devs = stats.get("devices") or []
        gpu = devs[0].get("name", "unknown") if devs else "CPU"
        vram_free = round((devs[0].get("vram_free", 0) / 1024 ** 3), 1) if devs else 0
        return {"ok": True, "gpu": gpu, "vram_free_gb": vram_free}
    except Exception as e:
        return {"ok": False, "error": str(e)}
