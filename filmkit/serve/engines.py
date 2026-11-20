"""多引擎生成适配层:
1) 中文角色配音试听 (IndexTTS 2/2.5 / CosyVoice 3 / Fish Speech / OpenAI 兼容 TTS / edge-tts)
2) 剧本/大纲 AI 拆镜 (Gemini 动态选型 / OpenAI 兼容网关如 oneapi: Claude / DeepSeek / Qwen)
3) 多引擎生图 (Nano Banana Pro / Seedream 4.5-5.0 / FLUX.2，支持多参考图锁角色)
4) 单镜图生视频 I2V (ComfyUI MiniMax-H3 I2V / 商业视频网关 Kling 3.0 / Seedance 2.5 / Veo 3.1)
5) 远端 ComfyUI 连通性探测 & OpenAI 网关可用模型列表动态拉取
"""
import asyncio
import base64
import json
import mimetypes
import re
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
    if base.endswith("/v1"):
        return f"{base}{suffix}"
    return f"{base}/v1{suffix}"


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
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        body = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": g_voice}}},
            },
        }
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"}, method="POST")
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
            with urllib.request.urlopen(req, timeout=90) as resp:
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


def run_ai_breakdown(
    story_text: str,
    num_shots: int,
    characters: list[dict[str, Any]],
    engine: str,
    aspect: str,
    settings: dict[str, Any],
) -> tuple[str, dict[str, Any]]:
    """调用 Gemini 或 OpenAI 兼容网关（oneapi / Claude / DeepSeek / Qwen）把故事拆成结构化分镜 JSON。"""
    char_dict = {c["name"]: {"look": c.get("look", ""), "voice": c.get("voice", "")} for c in characters}
    prompt = gs._build_prompt(story_text, num_shots, char_dict, engine, aspect)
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


def _animate_via_comfy_h3(
    image_path: Path, prompt: str, aspect: str, duration: float, settings: dict[str, Any], out_path: Path
) -> tuple[Path, str]:
    from filmkit.comfy import ComfyClient
    from filmkit import graphs

    host = (settings.get("comfy_host") or "").strip()
    if not host:
        raise RuntimeError("尚未配置 ComfyUI 地址，请先点击顶栏「云算力」一键启动 Colab GPU 或在设置中填写地址。")
    client = ComfyClient(host, timeout=60)
    models, _ = graphs.resolve_all(client, {"engine": "h3"}, with_upscale=False)
    up_res = client.upload(image_path)
    uploaded = up_res["name"] if isinstance(up_res, dict) else str(up_res)

    dims = {"vertical": (576, 1024), "square": (768, 768), "landscape": (1344, 768)}.get(aspect, (576, 1024))
    fps = 24
    raw_len = max(56, min(158, int(round(max(2.5, float(duration or 4.0)) * fps))))
    # H3 有效帧数网格 17k + 5
    snapped_len = max(56, int(round((raw_len - 5) / 17.0)) * 17 + 5)
    cfg = {
        "width": dims[0],
        "height": dims[1],
        "fps": fps,
        "steps": 24,
        "sampler": "res_multistep",
        "scheduler": "simple",
    }
    seed = int(time.time() * 1000) % (2**31 - 1)
    prefix = f"filmkit_i2v_{uuid.uuid4().hex[:8]}"
    graph = graphs.h3_graph(cfg, models, prompt, seed, snapped_len, prefix, first_frame=uploaded)
    pid = client.submit(graph)
    entry = client.wait(pid, timeout=1800)
    outs = client.outputs(entry)
    if not outs:
        raise RuntimeError("ComfyUI H3 图生视频已完成但未产出视频文件。")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    client.download(outs[0], out_path)
    return out_path, f"comfy_h3:{models.get('diffusion', 'h3')}"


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
    dur = max(4, min(15, int(round(float(duration or 5.0)))))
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


def animate_shot_i2v(
    image_path: Path,
    prompt: str,
    aspect: str,
    duration: float,
    settings: dict[str, Any],
    out_path: Path,
) -> tuple[Path, str]:
    """将单镜静态首帧转为动态视频候选 (ComfyUI H3 I2V 或 Kling 3.0 / Seedance 2.5 / Veo 3.1 网关)。"""
    if not image_path.is_file():
        raise RuntimeError("请先为该分镜生成或上传一张静态参考图，再执行图转动态视频。")
    engine = (settings.get("video_i2v_engine") or "comfy_h3").strip()
    if engine == "openai_compat":
        return _animate_via_openai_compat(image_path, prompt, aspect, duration, settings, out_path)
    return _animate_via_comfy_h3(image_path, prompt, aspect, duration, settings, out_path)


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
