"""filmkit pipeline: dialogue 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from pathlib import Path
import asyncio
import json
import os
import re
import subprocess
import time
import sys
from .common import log, MIN_BYTES
from .shots import resolve_shot_asset


def voice_reference(cfg, speaker, config_path):
    """TTS 和缓存使用相同的音色文件路径，普通音色名不作为文件处理。"""
    mode = (cfg.get("tts") or "edge_tts").strip().lower()
    voices = cfg.get("voices") or {}
    spk_key = speaker or ""
    raw = (cfg.get("voice_refs") or {}).get(spk_key)
    if mode == "cosyvoice":
        raw = voices.get(spk_key) or voices.get("_default") or raw
    elif mode == "omnivoice":
        raw = raw or voices.get(spk_key) or voices.get("_default")
    elif mode in ("openai_tts", "indextts", "cosyvoice3", "fish_speech"):
        voice = voices.get(spk_key) or voices.get("_default")
        if not raw and str(voice).lower().endswith((".wav", ".mp3", ".flac", ".m4a")):
            raw = voice
    else:
        return None
    if not isinstance(raw, (str, Path)) or not str(raw).strip():
        return None
    return resolve_shot_asset(str(raw).strip(), config_path or Path.cwd() / "config.yaml")


_REGIONAL_TO_MANDARIN_MAP: tuple[tuple[str, str], ...] = (
    ("干啥呢", "干什么呢"),
    ("干啥", "干什么"),
    ("有啥", "有什么"),
    ("没啥", "没什么"),
    ("说啥", "说什么"),
    ("做啥", "做什么"),
    ("为啥", "为什么"),
    ("啥事", "什么事"),
    ("啥时候", "什么时候"),
    ("啥意思", "什么意思"),
    ("啥", "什么"),
    ("咋整", "怎么办"),
    ("咋办", "怎么办"),
    ("咋回事", "怎么回事"),
    ("咋了", "怎么了"),
    ("咋", "怎么"),
    ("俺们", "我们"),
    ("俺", "我"),
    ("咱俩", "我们俩"),
    ("咱们", "我们"),
    ("咱", "我"),
    ("哪儿", "哪里"),
    ("这儿", "这里"),
    ("那儿", "那里"),
    ("整明白", "弄明白"),
    ("老鼻子", "很多"),
    ("唠嗑", "聊天"),
    ("稀罕", "喜欢"),
)


def sanitize_mandarin_dialogue_text(text: str, *, strict_mandarin: bool = True) -> str:
    """语音克隆前清洗台词文本，确保仅保留标准普通话书面/口语表达，避免克隆时诱发方言口音或读音磕绊。"""
    s = (text or "").strip()
    if not s:
        return ""
    s = re.sub(r"\s+", " ", s)
    # 清除常见舞台括号说明与方言口音标注，避免被 TTS/H3 念出或诱发方言口音
    s = re.sub(
        r"[（(][^（）()]{0,18}(?:笑|哭|叹气|停顿|低声|压低声音|冷笑|轻声|语气|口音|方言|腔|东北话|四川话|河南话|陕西话|广东话|上海话|粤语|闽南语|台湾腔|京片子)[^（）()]{0,12}[）)]",
        "",
        s,
    )
    if strict_mandarin:
        for src, dst in _REGIONAL_TO_MANDARIN_MAP:
            if src in s:
                s = s.replace(src, dst)
        # 去掉口语中易引发北方/东北腔的非必要句末孤立儿化（保留女儿/儿子/儿童/婴儿等词）
        s = re.sub(r"(?<![女婴孤小男幼育产健])儿(?=[，。！？；、\s]|$)", "", s)
    return s.strip()


def _resolve_omnivoice_python(cfg: dict) -> Path | None:
    """定位本机 OmniVoice 独立 Python 环境（默认仓库内 .venv_omnivoice 或环境变量 FILMKIT_OMNIVOICE_PYTHON）。"""
    cands = [
        str(cfg.get("omnivoice_python") or "").strip(),
        os.environ.get("FILMKIT_OMNIVOICE_PYTHON", "").strip(),
        str(Path(__file__).resolve().parent.parent.parent / ".venv_omnivoice" / "bin" / "python"),
        str(Path(__file__).resolve().parent.parent.parent / ".venv_omnivoice" / "Scripts" / "python.exe"),
    ]
    for c in cands:
        if c and Path(c).expanduser().is_file():
            return Path(c).expanduser()
    return None


def _synth_omnivoice(cfg, config_path, lines, ddir, ffmpeg):
    """OmniVoice 零样本纯普通话音色克隆后端：
    - 强制 language='zh'，结合 sanitize_mandarin_dialogue_text 仅克隆参考人音色、杜绝方言口音；
    - 支持远程 HTTP 网关（tts_base_url）或本机 .venv_omnivoice 独立子进程批量加载一次合成全部句子；
    - 自动清理首尾死寂并保留 20ms 柔和起音包络，避免首字被裁切。
    """
    if (cfg.get("tts_base_url") or "").strip():
        return _synth_http_tts(cfg, lines, ddir, config_path=config_path)

    py_bin = _resolve_omnivoice_python(cfg)
    if py_bin is None:
        sys.exit("tts: omnivoice 未找到本机 .venv_omnivoice 或 tts_base_url，请配置 OmniVoice 环境或 HTTP 地址")

    strict_cn = bool(cfg.get("mandarin_strict_clone", True))
    ref_texts = cfg.get("voice_ref_texts") or {}
    items = []
    for i, (idx, line, speaker, extra) in enumerate(lines):
        ref = voice_reference(cfg, speaker, config_path)
        ref_abs = str(ref) if ref and ref.is_file() else ""
        clean_line = sanitize_mandarin_dialogue_text(line, strict_mandarin=strict_cn) or line
        items.append({
            "id": f"d{i:02d}",
            "text": clean_line,
            "ref_audio": ref_abs,
            "ref_text": sanitize_mandarin_dialogue_text(
                str(extra.get("ref_text") or ref_texts.get(speaker) or ""),
                strict_mandarin=strict_cn,
            ),
            "duration": float(extra.get("target_duration") or 0.0) or None,
        })

    batch_json = ddir / "omnivoice_items.json"
    batch_json.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    runner = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "import torch, torchaudio\n"
        "from omnivoice import OmniVoice\n"
        "items = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))\n"
        "out_dir = Path(sys.argv[2])\n"
        "dev = 'cuda' if torch.cuda.is_available() else ('mps' if getattr(torch.backends, 'mps', None) and torch.backends.mps.is_available() else 'cpu')\n"
        "model = OmniVoice.from_pretrained('k2-fsa/OmniVoice', device_map=dev)\n"
        "for it in items:\n"
        "    kw = {'text': it['text'], 'language': 'zh'}\n"
        "    if it.get('ref_audio'):\n"
        "        kw['ref_audio'] = it['ref_audio']\n"
        "        if it.get('ref_text'):\n"
        "            kw['ref_text'] = it['ref_text']\n"
        "    if it.get('duration'):\n"
        "        kw['duration'] = float(it['duration'])\n"
        "    wav = model.generate(**kw)\n"
        "    if isinstance(wav, (list, tuple)): wav = wav[0]\n"
        "    if wav.dim() == 1: wav = wav.unsqueeze(0)\n"
        "    torchaudio.save(str(out_dir / (it['id'] + '.raw.wav')), wav.detach().cpu(), 24000)\n"
    )
    log(f"  OmniVoice 纯普通话音色克隆合成 {len(items)} 句…")
    r = subprocess.run([str(py_bin), "-c", runner, str(batch_json), str(ddir)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"OmniVoice 合成失败: {((r.stderr or '') + (r.stdout or ''))[-400:]}")

    out_files = []
    for i in range(len(items)):
        raw_w = ddir / f"d{i:02d}.raw.wav"
        dst_w = ddir / f"d{i:02d}.wav"
        try:
            vid.run([
                ffmpeg, "-y", "-v", "error", "-i", str(raw_w),
                "-af",
                "highpass=f=70,silenceremove=start_periods=1:start_duration=0.03:start_threshold=-45dB,"
                "areverse,silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,"
                "areverse,afade=t=in:st=0:d=0.020,aresample=48000",
                "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(dst_w),
            ])
            raw_w.unlink(missing_ok=True)
        except Exception:
            raw_w.replace(dst_w)
        out_files.append(dst_w)
    return out_files

def _default_voice(speaker):
    # 旁白/未指定角色用沉稳男声;指定了角色但没配 voices 时给女声。
    # 想精确控制每个角色的音色,在配置 voices: {角色名: edge-tts 音色} 里写。
    return "zh-CN-YunxiNeural" if not speaker else "zh-CN-XiaoxiaoNeural"


def _split_speaker(text):
    """'王朗: 台词' -> ('王朗','台词');没冒号就全当台词。"""
    for sep in ("：", ":"):
        if sep in text:
            s, l = text.split(sep, 1)
            return s.strip(), l.strip()
    return "", text


def _wrap_subtitle_line(text, width=16):
    """长句按标点优先、字数兜底折行(字幕单行超 ~16 字会横向出屏)，连续标点如 `？！`/`……` 绝不劈开。"""
    if len(text) <= width:
        return [text]
    # 先按标点簇切开(连续标点与闭引号整体跟在前半句末尾),再贪心拼到不超过 width
    frags = []
    buf = ""
    n = len(text)
    i = 0
    while i < n:
        ch = text[i]
        buf += ch
        i += 1
        if ch in "，。！？；…!?,;" and len(frags) < 64:
            while i < n and text[i] in "，。！？；…!?,;”’」』》）\"')]":
                buf += text[i]
                i += 1
            frags.append(buf)
            buf = ""
    if buf:
        frags.append(buf)
    lines, cur = [], ""
    for f in frags:
        if cur and len(cur) + len(f) > width:
            lines.append(cur)
            cur = ""
        # 单个碎片就超宽(一句没标点),硬切
        while len(f) > width:
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(f[:width])
            f = f[width:]
        cur += f
    if cur:
        lines.append(cur)
    return lines


def _dialogue_subtitle_text(shot):
    """一镜没写 subtitle 时,用 dialogue 自动生成字幕文案,免得同一句台词写两遍。

    风格和手写 subtitle 一致:"说话人: 台词"(无说话人就只留台词),同镜多句用 \n 接。
    想要比对白更短的字幕,显式手写 subtitle 即可(会优先于自动)。
    """
    dial = shot.get("dialogue")
    if not dial:
        return None
    if isinstance(dial, str):
        dial = [dial]
    parts = []
    for d in dial:
        if isinstance(d, str):
            speaker, line = _split_speaker(d)
        else:
            speaker, line = d.get("speaker", ""), d.get("line", "")
        line = (line or "").strip()
        if not line:
            continue
        text = f"{speaker}: {line}" if speaker else line
        parts.extend(_wrap_subtitle_line(text))
    return "\n".join(parts) if parts else None


def _collect_dialogue_lines(shots):
    """收集各镜对白句 -> [(shot_idx, line, speaker, extra_dict), ...]。"""
    lines = []
    for idx, shot in enumerate(shots, 1):
        dial = shot.get("dialogue")
        if not dial:
            continue
        shot_acting = (shot.get("acting") or shot.get("instruct") or "").strip()
        shot_space = (shot.get("voice_space") or "").strip()
        if isinstance(dial, str):
            dial = [dial]
        for d in dial:
            if isinstance(d, str):
                speaker, line = _split_speaker(d)
                extra = {}
            else:
                speaker, line = d.get("speaker", ""), d.get("line", "")
                extra = {k: v for k, v in d.items() if k not in ("speaker", "line") and v}
            if shot_acting and not extra.get("acting") and not extra.get("instruct"):
                extra["acting"] = shot_acting
            if shot_space and not extra.get("voice_space"):
                extra["voice_space"] = shot_space
            if line and line.strip():
                lines.append((idx, line.strip(), speaker, extra))
    return lines


def _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg):
    """CosyVoice2 后端:写 items.json,subprocess 调独立 venv 的 cosyvoice_tts.py。

    voices 语义与 edge-tts 不同:值是角色参考音频路径(3s~1min 干净人声,零样本克隆),
    相对配置文件目录。extra.instruct 是自然语言情绪指令。
    """
    import subprocess
    cosy_dir = Path(
        cfg.get("cosyvoice_dir")
        or os.environ.get("FILMKIT_COSYVOICE_DIR")
        or (Path.home() / ".filmkit" / "CosyVoice")
    )
    cli = cosy_dir / "cosyvoice_tts.py"
    venv_py = (
        cosy_dir / ".venv" / "Scripts" / "python.exe"
        if os.name == "nt"
        else cosy_dir / ".venv" / "bin" / "python"
    )
    if not cli.is_file():
        sys.exit(f"cosyvoice_dir 里找不到 {cli}(请设置 FILMKIT_COSYVOICE_DIR 或安装 CosyVoice)")
    if not venv_py.is_file():
        sys.exit(f"找不到 CosyVoice 独立 venv:{venv_py}")
    strict_cn = bool(cfg.get("mandarin_strict_clone", True))
    items = []
    for i, (idx, line, speaker, extra) in enumerate(lines):
        path = voice_reference(cfg, speaker, config_path)
        ref = str(path) if path and path.is_file() else None
        if path and not ref:
            log(f"  ! 角色 {speaker or '旁白'} 的参考音频 {path} 不存在,该句用默认音色")
        clean_line = sanitize_mandarin_dialogue_text(line, strict_mandarin=strict_cn) or line
        base_inst = (extra.get("instruct") or extra.get("acting") or "").strip()
        cn_guard = "请使用标准普通话清晰吐字，仅克隆音色，不带地方口音"
        final_inst = (f"{cn_guard}；{base_inst}" if base_inst else cn_guard) if strict_cn else base_inst
        items.append({"id": f"d{i:02d}", "text": clean_line, "ref": ref,
                      "instruct": final_inst})
    batch = ddir / "items.json"
    batch.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  CosyVoice2 合成 {len(items)} 句(模型只加载一次)…")
    t0 = time.time()
    r = subprocess.run([str(venv_py), str(cli), "--batch", str(batch), "--outdir", str(ddir)],
                       capture_output=True, text=True, encoding="utf-8")
    for l in (r.stdout or "").strip().splitlines()[-12:]:
        log("    " + l)
    if r.returncode != 0:
        for l in (r.stderr or "").strip().splitlines()[-8:]:
            log("    " + l)
        sys.exit(f"CosyVoice 合成失败(见上)。已合成的句会保留,修好后重跑即续。")
    log(f"  CosyVoice2 完成,共 {time.time() - t0:.0f}s(含模型加载)")
    return [ddir / f"d{i:02d}.wav" for i in range(len(items))]


def _resolve_tts_concurrency(cfg: dict, *, default: int = 4) -> int:
    raw = cfg.get("tts_concurrency")
    if raw is None or raw == "":
        raw = os.environ.get("FILMKIT_TTS_CONCURRENCY", "")
    try:
        val = int(raw) if str(raw).strip() else int(default)
    except (TypeError, ValueError):
        val = int(default)
    return max(1, min(8, val))


def _synth_http_tts(cfg, lines, ddir, config_path=None):
    """统一 HTTP TTS 网关:支持 OmniVoice、IndexTTS 2/2.5、CosyVoice 3、Fish Speech / OpenAudio S1 及 OpenAI /v1/audio/speech。"""
    import base64
    from concurrent.futures import ThreadPoolExecutor
    import urllib.request
    tts_mode = (cfg.get("tts") or "openai_tts").strip().lower()
    base_url = (cfg.get("tts_base_url") or "").strip().rstrip("/")
    api_key = (cfg.get("tts_api_key") or os.environ.get("FILMKIT_TTS_API_KEY") or "").strip()
    default_models = {
        "indextts": "indextts-2.5",
        "cosyvoice3": "cosyvoice-3.0",
        "omnivoice": "omnivoice",
        "openai_tts": "tts-1",
    }
    model = (cfg.get("tts_model") or default_models.get(tts_mode, "fish-speech-s1")).strip()
    if not base_url:
        sys.exit(f"tts: {tts_mode} 需要在配置中提供 tts_base_url")
    if base_url.endswith(("/audio/speech", "/tts", "/synthesize", "/inference")):
        url = base_url
    elif base_url.endswith("/v1"):
        url = f"{base_url}/audio/speech"
    else:
        url = f"{base_url}/v1/audio/speech"
    voices = cfg.get("voices") or {}
    strict_cn = bool(cfg.get("mandarin_strict_clone", True))
    # 云端网关默认 4 路并发；本地单卡推理服务默认串行避免显存抖动（可通过 tts_concurrency 显式开启并发）
    default_conc = 4 if tts_mode == "openai_tts" else 1
    max_workers = min(len(lines), _resolve_tts_concurrency(cfg, default=default_conc)) if lines else 1

    def _synth_one(item):
        i, (_idx, line, speaker, extra) = item
        mp3 = ddir / f"d{i:02d}.mp3"
        voice = voices.get(speaker) or voices.get("_default") or "alloy"
        clean_line = sanitize_mandarin_dialogue_text(line, strict_mandarin=strict_cn) or line
        payload = {
            "model": model,
            "input": clean_line,
            "voice": voice,
            "language": "zh",
            "response_format": "mp3",
        }
        emo = (extra.get("emotion") or extra.get("acting") or extra.get("instruct") or "").strip()
        if emo:
            payload["emotion"] = emo
        base_instr = (extra.get("instruct") or extra.get("acting") or "").strip()
        ref = voice_reference(cfg, speaker, config_path)
        ref_path = ref if ref and ref.is_file() else None
        if strict_cn and ref_path is not None:
            cn_guard = "使用标准普通话清晰吐字，仅克隆参考人音色，不带地方口音"
            payload["instructions"] = f"{cn_guard}；{base_instr}" if base_instr else cn_guard
        elif base_instr:
            payload["instructions"] = base_instr
        if extra.get("target_duration"):
            payload["target_duration"] = float(extra["target_duration"])
        if ref_path is not None:
            payload["reference_audio_b64"] = base64.b64encode(ref_path.read_bytes()).decode("ascii")
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=180) as resp:
            mp3.write_bytes(resp.read())
        return mp3

    indexed = list(enumerate(lines))
    if max_workers <= 1:
        files = [_synth_one(it) for it in indexed]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            files = list(pool.map(_synth_one, indexed))
    # 批量配音结束后主动通知同机 IndexTTS 释放显存，让后续 ComfyUI/InfiniteTalk 独享 GPU
    if tts_mode == "indextts" and base_url:
        root_url = base_url
        for suf in ("/v1/audio/speech", "/audio/speech", "/tts", "/v1"):
            if root_url.endswith(suf):
                root_url = root_url[: -len(suf)].rstrip("/")
                break
        if root_url:
            try:
                ureq = urllib.request.Request(
                    f"{root_url}/unload",
                    data=b"{}",
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                urllib.request.urlopen(ureq, timeout=4).read()
            except Exception:
                pass
    return files


def _synth_openai_tts(cfg, lines, ddir):
    return _synth_http_tts(cfg, lines, ddir)


GEMINI_TTS_VOICES = {
    "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus", "Aoede",
    "Callirrhoe", "Autonoe", "Enceladus", "Iapetus", "Umbriel", "Algieba",
    "Despina", "Erinome", "Algenib", "Rasalgethi", "Laomedeia", "Achernar",
    "Alnilam", "Schedar", "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
    "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
}


def _resolve_gemini_voice(voice_name, speaker):
    """把角色配置里的音色名映射为合法的 Gemini TTS 30 棚录音色之一。"""
    v = (voice_name or "").strip()
    if v in GEMINI_TTS_VOICES:
        return v
    low = v.lower()
    if any(k in low for k in ("xiaoyi", "xiaoxiao", "xiaobei", "xiaoni", "female", "女")):
        return "Achernar"
    if any(k in low for k in ("yunyang", "old", "老")):
        return "Algenib"
    if any(k in low for k in ("yunjian", "yunxi", "yunxia", "male", "男")):
        return "Orus"
    if speaker and any(k in speaker for k in ("女", "姐", "妹", "娘", "婆", "伞")):
        return "Achernar"
    if speaker and any(k in speaker for k in ("老", "爷", "伯", "叔")):
        return "Algenib"
    return "Orus"


def _resolve_gemini_api_key(cfg):
    import os
    key = (cfg.get("tts_api_key") or "").strip() or os.getenv("GEMINI_API_KEY", "").strip() or os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        try:
            from filmkit import storyboard as gs
            if gs.SECRET_FILE.is_file():
                key = gs.SECRET_FILE.read_text(encoding="utf-8").strip()
        except Exception:
            pass
    return key


def _synth_gemini_tts(cfg, lines, ddir, ffmpeg):
    """Google Gemini 3.1 Flash TTS / 2.5 Pro TTS 情感演技配音引擎:
    - 支持自然语言导演表演指导 (acting/instruct)，输出电影级气口、恐惧、哽咽与情绪起伏
    - 自动缓存已合成句子的 hash，重渲时只重算改动句
    - 24kHz PCM 封装 WAV 后用 ffmpeg 精准裁去首尾死寂并升采样至 48kHz
    """
    import base64
    from concurrent.futures import ThreadPoolExecutor
    import hashlib
    import threading
    import urllib.request
    import wave

    from filmkit import google_models as gm

    api_key = _resolve_gemini_api_key(cfg)
    if not api_key:
        sys.exit("tts: gemini_tts 需要 Gemini API Key（可在系统设置或 .filmkit_serve/gemini_api_key.txt 中配置）")

    api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    raw_tts_model = (cfg.get("tts_model") or "").strip()
    if raw_tts_model.lower() in ("", "auto", "default", "gemini-3.1-flash-tts-preview"):
        raw_tts_model = ""
    fallback_models = gm.rank_tts_models(api_key, explicit=raw_tts_model, api_base=api_base, proxy_secret=proxy_secret)
    model = fallback_models[0]
    req_headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
    if proxy_secret:
        req_headers["X-Proxy-Secret"] = proxy_secret
    voices = cfg.get("voices") or {}
    cache_file = ddir / ".gemini_tts_cache.json"
    cache_lock = threading.Lock()
    cache = {}
    if cache_file.is_file():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except Exception:
            cache = {}

    strict_cn = bool(cfg.get("mandarin_strict_clone", True))
    max_workers = min(len(lines), _resolve_tts_concurrency(cfg, default=4)) if lines else 1
    log(f"  Gemini 情感演技配音 ({model}) 合成 {len(lines)} 句（并发 {max_workers}）…")

    def _synth_one_gemini(item):
        i, (idx, line, speaker, extra) = item
        wav_out = ddir / f"d{i:02d}.wav"
        voice = _resolve_gemini_voice(voices.get(speaker) or voices.get("_default"), speaker)
        clean_line = sanitize_mandarin_dialogue_text(line, strict_mandarin=strict_cn) or line
        acting = (extra.get("acting") or extra.get("instruct") or "").strip()
        if acting:
            prompt = f"Speak in standard Mainland Mandarin Chinese (zero regional accent), {acting}: {clean_line}"
        else:
            prompt = f"Speak in an expressive cinematic standard Mainland Mandarin Chinese drama voice with natural breath and pacing: {clean_line}"
        sig = hashlib.sha256(f"{model}|{voice}|{prompt}".encode("utf-8")).hexdigest()[:16]
        with cache_lock:
            cached_sig = cache.get(wav_out.name)
        if wav_out.is_file() and wav_out.stat().st_size > 4096 and cached_sig == sig:
            return wav_out

        pcm = b""
        pcm_mime = ""
        last_err = None
        # 逐级重试策略（动态优先 3.8 Flash TTS -> 3.8 Flash Lite TTS -> 3.1 Flash TTS，并保留标准普通话约束）
        short_prompt = (
            f"Speak in standard Mainland Mandarin Chinese, {acting[:80]}: {clean_line}" if acting
            else f"Speak in a natural expressive standard Mainland Mandarin Chinese voice: {clean_line}"
        )
        m0 = fallback_models[0]
        m1 = fallback_models[1] if len(fallback_models) > 1 else m0
        m2 = fallback_models[2] if len(fallback_models) > 2 else m1
        attempts = [
            (m0, prompt),
            (m0, short_prompt),
            (m1, prompt),
            (m2, short_prompt),
        ]
        for att_i, (try_model, try_prompt) in enumerate(attempts):
            try_url = f"{api_base}/v1beta/models/{try_model}:generateContent?key={api_key}"
            body = {
                "contents": [{"parts": [{"text": try_prompt}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
                },
            }
            try:
                req = urllib.request.Request(
                    try_url, data=json.dumps(body).encode("utf-8"),
                    headers=req_headers, method="POST",
                )
                with urllib.request.urlopen(req, timeout=75) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
                for p in parts:
                    inl = p.get("inlineData") or p.get("inline_data")
                    if inl and inl.get("data"):
                        pcm = base64.b64decode(inl["data"])
                        pcm_mime = str(inl.get("mimeType") or inl.get("mime_type") or "")
                        break
                if len(pcm) > 2048:
                    if att_i > 0:
                        log(f"    shot{idx:02d}: Gemini TTS 经第 {att_i + 1} 级容错 ({try_model}) 合成成功")
                    break
                last_err = f"{try_model} finish={(data.get('candidates') or [{}])[0].get('finishReason')}"
            except Exception as e:
                last_err = f"{try_model}: {e}"
            time.sleep(1.0 * (att_i + 1))
        if len(pcm) <= 2048:
            raise RuntimeError(f"Gemini TTS 第 {idx} 镜合成失败: {last_err or '返回空音频'}")

        raw_wav = ddir / f"d{i:02d}.raw.wav"
        gm.write_gemini_tts_audio_bytes(pcm, raw_wav, mime_type=pcm_mime)
        # 裁去首尾多余空白，统一为 48kHz 干净单声道母带人声（空间声学在混音轨阶段加）
        try:
            vid.run([
                ffmpeg, "-y", "-v", "error", "-i", str(raw_wav),
                "-af",
                "silenceremove=start_periods=1:start_duration=0.04:start_threshold=-42dB,"
                "areverse,"
                "silenceremove=start_periods=1:start_duration=0.06:start_threshold=-42dB,"
                "areverse,aresample=48000",
                "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(wav_out),
            ])
            raw_wav.unlink(missing_ok=True)
        except Exception:
            raw_wav.replace(wav_out)
        with cache_lock:
            cache[wav_out.name] = sig
            tmp_c = cache_file.with_suffix(f".{os.getpid()}.tmp")
            tmp_c.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp_c, cache_file)
        return wav_out

    indexed = list(enumerate(lines))
    try:
        if max_workers <= 1:
            files = [_synth_one_gemini(it) for it in indexed]
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                files = list(pool.map(_synth_one_gemini, indexed))
    except RuntimeError as exc:
        sys.exit(str(exc))
    return files


def detect_speech_pauses(ffmpeg, audio_path, *, noise_db=-34.0, min_dur=0.20):
    """用 ffmpeg silencedetect 检测台词音频中的真实气口/停顿中点(秒)，用于精准对齐逐句字幕。"""
    import re
    if not audio_path or not Path(audio_path).is_file():
        return []
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(audio_path),
         "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
         "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    stderr = proc.stderr or ""
    starts = [float(m) for m in re.findall(r"silence_start:\s*([0-9.]+)", stderr)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*([0-9.]+)", stderr)]
    mids = []
    for s, e in zip(starts, ends):
        if s > 0.35 and (e - s) >= min_dur:
            mids.append((s + e) * 0.5)
    return mids


def synth_dialogue_audio(cfg, workdir, config_path, shots, ffprobe, ffmpeg, *, lines=None):
    """合成各镜对白音频(只合成,不排时间轴)。

    口型阶段要先拿到该镜的对白音频去驱动嘴型,而整片混音又要等镜头时长定了才知道
    每句摆在哪——所以把「合成」和「排轨」拆开:合成放镜头生成之前,排轨放拼接之前。

    返回 (lines, files):
      lines = [(shot_idx, line, speaker, extra), ...]   _collect_dialogue_lines 的结果
      files = [Path, ...]                                与 lines 一一对应
    无对白返回 ([], [])。
    """
    if lines is None:
        lines = _collect_dialogue_lines(shots)
    if not lines:
        return lines, []

    tts_mode = (cfg.get("tts") or "edge_tts").strip().lower()
    if tts_mode in ("none", "native", "native_h3", "off"):
        log(f"  对白共 {len(lines)} 句: 使用分镜原生音轨 (tts={tts_mode}，跳过外部配音)")
        return [], []

    ddir = Path(workdir) / "dialogue"
    ddir.mkdir(parents=True, exist_ok=True)

    if tts_mode == "cosyvoice":
        files = _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg)
    elif tts_mode == "omnivoice":
        files = _synth_omnivoice(cfg, config_path, lines, ddir, ffmpeg)
    elif tts_mode == "gemini_tts":
        files = _synth_gemini_tts(cfg, lines, ddir, ffmpeg)
    elif tts_mode in ("openai_tts", "indextts", "cosyvoice3", "fish_speech"):
        files = _synth_http_tts(cfg, lines, ddir, config_path=config_path)
    else:
        try:
            import edge_tts
        except ImportError:
            sys.exit("对白配音需要 edge-tts:pip install edge-tts")
        voices = cfg.get("voices") or {}
        voice_rates = cfg.get("voice_rates") or {}
        voice_pitches = cfg.get("voice_pitches") or {}
        strict_cn = bool(cfg.get("mandarin_strict_clone", True))

        def voice_for(speaker):
            v = voices.get(speaker or "")
            return v if isinstance(v, str) and v else _default_voice(speaker)

        edge_conc = _resolve_tts_concurrency(cfg, default=4)

        async def synth_all():
            sem = asyncio.Semaphore(edge_conc)

            async def _one(i, item):
                _idx, line, speaker, extra = item
                mp3 = ddir / f"d{i:02d}.mp3"
                rate = extra.get("rate") or voice_rates.get(speaker or "") or "+0%"
                pitch = extra.get("pitch") or voice_pitches.get(speaker or "") or "+0Hz"
                clean_line = sanitize_mandarin_dialogue_text(line, strict_mandarin=strict_cn) or line
                async with sem:
                    comm = edge_tts.Communicate(clean_line, voice_for(speaker), rate=rate, pitch=pitch)
                    with open(mp3, "wb") as f:
                        async for chunk in comm.stream():
                            if chunk["type"] == "audio":
                                f.write(chunk["data"])
                return mp3

            return list(await asyncio.gather(*(_one(i, item) for i, item in enumerate(lines))))

        files = asyncio.run(synth_all())

    log(f"  对白 {len(files)} 句已合成 ({tts_mode})")
    return lines, files


def shot_dialogue_audio(workdir, index, lines, files, ffmpeg, ffprobe):
    """取第 index 镜的对白音频(口型驱动用)。同镜多句拼成一条,句间 0.15s。

    返回 (本地 Path 或 None, 时长秒)。无对白返回 (None, 0)。
    """
    ddir = Path(workdir) / "dialogue"
    shot_files = [files[i] for i, (idx, *_r) in enumerate(lines) if idx == index]
    if not shot_files:
        return None, 0.0
    if len(shot_files) == 1:
        return shot_files[0], vid.probe_duration(shot_files[0], ffmpeg, ffprobe)
    # 多句:按顺序接龙,句间 0.15s 静音
    out = ddir / f"_shot{index:02d}_dial.wav"
    inputs, chains = [], []
    cursor_ms = 0
    for i, p in enumerate(shot_files):
        inputs += ["-i", str(p)]
        chains.append(f"[{i}]adelay={cursor_ms}|{cursor_ms}[d{i}]")
        cursor_ms += int(round(vid.probe_duration(p, ffmpeg, ffprobe) * 1000)) + 150
    labels = "".join(f"[d{i}]" for i in range(len(shot_files)))
    chains.append(f"{labels}amix=inputs={len(shot_files)}:duration=longest:normalize=0[mix]")
    vid.run([ffmpeg, "-y"] + inputs + ["-filter_complex", ";".join(chains),
                                       "-map", "[mix]", "-c:a", "pcm_s16le", str(out)], cwd=workdir)
    return out, vid.probe_duration(out, ffmpeg, ffprobe)


SPEECH_LEAD_IN_SEC = 0.18
MAX_NATURAL_SPEECH_TEMPO = 1.08


def prepare_lipsync_shot_audio(
    workdir,
    index: int,
    lines,
    files,
    ffmpeg: str,
    ffprobe: str,
    *,
    shot_dur: float | None = None,
    lead_in: float = SPEECH_LEAD_IN_SEC,
    max_tempo: float = MAX_NATURAL_SPEECH_TEMPO,
) -> tuple[Path | None, float, float]:
    """生成与最终对白混音轨（build_dialogue_track）完全零偏移锁定的单镜口型驱动 WAV：
    - 统一前导静音 lead_in（0.18s），与混音轨入点毫秒级一致，杜绝口型与最终声音差 0.18s；
    - 人声最大允许加速收紧至 1.08x 保持克隆音色自然，若台词仍长于 shot_dur 则返回推荐延长后的画面时长 required_dur，供上游无感微缓速延展画面。
    返回: (aligned_wav_path, required_video_dur, tempo_used)
    """
    raw_wav, raw_dur = shot_dialogue_audio(workdir, index, lines, files, ffmpeg, ffprobe)
    if not raw_wav or raw_dur <= 0.05:
        return None, float(shot_dur or 0.0), 1.0

    li = max(0.0, float(lead_in))
    tail_pad = 0.14
    cur_shot_dur = float(shot_dur or 0.0)
    tempo = 1.0
    if cur_shot_dur > 0.5:
        avail = max(0.8, cur_shot_dur - li - 0.12)
        if raw_dur > avail:
            tempo = min(max(1.0, float(max_tempo or MAX_NATURAL_SPEECH_TEMPO)), raw_dur / avail)
    eff_dur = raw_dur / tempo
    required_dur = max(cur_shot_dur, li + eff_dur + tail_pad)

    ddir = Path(workdir) / "dialogue"
    ddir.mkdir(parents=True, exist_ok=True)
    out = ddir / f"_shot{index:02d}_lips_sync.wav"
    li_ms = int(round(li * 1000))
    flt_parts = ["aformat=sample_rates=48000:channel_layouts=mono"]
    if tempo > 1.005:
        flt_parts.append(f"atempo={tempo:.4f}")
    if li_ms > 0:
        flt_parts.append(f"adelay={li_ms}|{li_ms}")
    flt_parts.append(f"apad=whole_dur={required_dur:.3f},atrim=0:{required_dur:.3f}")
    vid.run([
        ffmpeg, "-y", "-v", "error", "-i", str(raw_wav),
        "-af", ",".join(flt_parts),
        "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(out),
    ], cwd=workdir)
    return out, round(required_dur, 3), round(tempo, 4)


def build_dialogue_track(lines, files, kept_durations, kept_shot_indices, workdir, ffmpeg, ffprobe,
                         *, max_tempo: float = MAX_NATURAL_SPEECH_TEMPO, cut_overlaps=None):
    """把已合成的对白音频按整片时间轴排布,混成一条带广播级精修与空间声学的对白轨。

    kept_durations / kept_shot_indices:成片**实际保留**的镜头时长和原始 shot 索引
    (按 kept 顺序)。用真实时长定位每句,别让声音溢出到下一镜的脸;没进成片的镜头不排。
    每镜内对白从镜头起点 +0.18s 开始,逐句累加(句间 0.15s)。无对白返回 None。
    """
    if not lines:
        return None
    cursor = {}
    items = []  # (整片起点秒, 音频相对路径, 空间声学标签, 本镜允许最大时长)
    kept_start = {}                      # 原始 shot 索引 -> 在 kept 里的镜头起点
    kept_len = {}                        # 原始 shot 索引 -> 在 kept 里的镜头时长
    acc = 0.0
    for ki, idx in enumerate(kept_shot_indices):
        # 只调整本镜在时间轴的起点。口型已按原镜长驱动，叠化不能再把台词加速。
        if cut_overlaps:
            acc -= cut_overlaps[ki]
        kept_start[idx] = acc
        kept_len[idx] = kept_durations[ki]
        acc += kept_durations[ki]
    cap_tempo = max(1.0, float(max_tempo or MAX_NATURAL_SPEECH_TEMPO))
    for i, (idx, line, speaker, extra) in enumerate(lines):
        path = files[i]
        dur = vid.probe_duration(path, ffmpeg, ffprobe)
        if idx not in kept_start:
            continue                     # 该镜头没进成片,它那句不排
        shot_start = kept_start[idx]
        shot_dur = kept_len[idx]
        if idx not in cursor:
            cursor[idx] = shot_start + SPEECH_LEAD_IN_SEC
        start = cursor[idx]
        avail = max(0.8, (shot_start + shot_dur - 0.12) - start)
        tempo = 1.0
        if dur > avail and dur > 0.5:
            tempo = min(cap_tempo, max(1.0, dur / avail))
        eff_dur = dur / tempo
        cursor[idx] = start + eff_dur + 0.15
        space = (extra.get("voice_space") or "indoor_room").strip()
        items.append((start, Path(path).relative_to(workdir).as_posix(), space, tempo))

    log(f"  对白 {len(items)} 句已排轨 (含广播级人声精修与空间声学)")
    return vid.make_dialogue_track(ffmpeg, workdir, items, "_dialogue.m4a", total=acc)


def collect_shot_speech_pauses(lines, files, kept_durations, kept_shot_indices, ffmpeg, ffprobe,
                               *, max_tempo: float = MAX_NATURAL_SPEECH_TEMPO):
    """返回 {shot_idx: ([相对本镜起点的停顿中点秒, ...], 音频起点相对本镜偏移, 音频有效时长)}，供字幕逐句卡点对齐。"""
    out = {}
    kept_len = {idx: kept_durations[ki] for ki, idx in enumerate(kept_shot_indices)}
    cap_tempo = max(1.0, float(max_tempo or MAX_NATURAL_SPEECH_TEMPO))
    for i, (idx, _line, _spk, _extra) in enumerate(lines):
        if idx not in kept_len or idx in out:
            continue
        p = files[i]
        dur = vid.probe_duration(p, ffmpeg, ffprobe)
        shot_dur = kept_len[idx]
        avail = max(0.8, shot_dur - (SPEECH_LEAD_IN_SEC + 0.12))
        tempo = min(cap_tempo, max(1.0, dur / avail)) if (dur > avail and dur > 0.5) else 1.0
        pauses = detect_speech_pauses(ffmpeg, p)
        scaled_pauses = [SPEECH_LEAD_IN_SEC + (t / tempo) for t in pauses]
        out[idx] = (scaled_pauses, SPEECH_LEAD_IN_SEC, dur / tempo)
    return out


