"""filmkit pipeline: dialogue 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from pathlib import Path
import asyncio
import json
import subprocess
import time
import sys
from .common import log, MIN_BYTES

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
    """长句按标点优先、字数兜底折行(字幕单行超 ~16 字会横向出屏)。"""
    if len(text) <= width:
        return [text]
    # 先按标点切开(标点跟在前半句末尾),再贪心拼到不超过 width
    frags = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in "，。！？；,!?;" and len(frags) < 64:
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
        if isinstance(dial, str):
            dial = [dial]
        for d in dial:
            if isinstance(d, str):
                speaker, line = _split_speaker(d)
                extra = {}
            else:
                speaker, line = d.get("speaker", ""), d.get("line", "")
                extra = {k: v for k, v in d.items() if k not in ("speaker", "line") and v}
            if line and line.strip():
                lines.append((idx, line.strip(), speaker, extra))
    return lines


def _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg):
    """CosyVoice2 后端:写 items.json,subprocess 调独立 venv 的 cosyvoice_tts.py。

    voices 语义与 edge-tts 不同:值是角色参考音频路径(3s~1min 干净人声,零样本克隆),
    相对配置文件目录。extra.instruct 是自然语言情绪指令。
    """
    import subprocess
    cosy_dir = Path(cfg.get("cosyvoice_dir", "D:/dev/1229/CosyVoice"))
    cli = cosy_dir / "cosyvoice_tts.py"
    venv_py = cosy_dir / ".venv" / "Scripts" / "python.exe"
    if not cli.is_file():
        sys.exit(f"cosyvoice_dir 里找不到 {cli}(CosyVoice 没装?)")
    if not venv_py.is_file():
        sys.exit(f"找不到 CosyVoice 独立 venv:{venv_py}")
    voices = cfg.get("voices") or {}
    base = Path(config_path).resolve().parent
    items = []
    for i, (idx, line, speaker, extra) in enumerate(lines):
        ref = None
        v = voices.get(speaker) or voices.get("_default")
        if isinstance(v, str) and v:
            p = Path(v)
            if not p.is_absolute():
                p = (base / p).resolve()
            if p.is_file():
                ref = str(p)
            else:
                log(f"  ! 角色 {speaker or '旁白'} 的参考音频 {v} 不存在,该句用默认音色")
        items.append({"id": f"d{i:02d}", "text": line, "ref": ref,
                      "instruct": extra.get("instruct", "")})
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


def synth_dialogue_audio(cfg, workdir, config_path, shots, ffprobe, ffmpeg):
    """合成各镜对白音频(只合成,不排时间轴)。

    口型阶段要先拿到该镜的对白音频去驱动嘴型,而整片混音又要等镜头时长定了才知道
    每句摆在哪——所以把「合成」和「排轨」拆开:合成放镜头生成之前,排轨放拼接之前。

    返回 (lines, files):
      lines = [(shot_idx, line, speaker, extra), ...]   _collect_dialogue_lines 的结果
      files = [Path, ...]                                与 lines 一一对应
    无对白返回 ([], [])。
    """
    lines = _collect_dialogue_lines(shots)
    if not lines:
        return lines, []

    ddir = Path(workdir) / "dialogue"
    ddir.mkdir(parents=True, exist_ok=True)

    if cfg.get("tts") == "cosyvoice":
        files = _synth_cosyvoice(cfg, config_path, lines, ddir, ffprobe, ffmpeg)
    else:
        try:
            import edge_tts
        except ImportError:
            sys.exit("对白配音需要 edge-tts:pip install edge-tts")
        voices = cfg.get("voices") or {}

        def voice_for(speaker):
            v = voices.get(speaker or "")
            return v if isinstance(v, str) and v else _default_voice(speaker)

        async def synth_all():
            files = []
            for i, (idx, line, speaker, extra) in enumerate(lines):
                mp3 = ddir / f"d{i:02d}.mp3"
                comm = edge_tts.Communicate(line, voice_for(speaker))
                with open(mp3, "wb") as f:
                    async for chunk in comm.stream():
                        if chunk["type"] == "audio":
                            f.write(chunk["data"])
                files.append(mp3)
            return files

        files = asyncio.run(synth_all())

    log(f"  对白 {len(files)} 句已合成")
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


def build_dialogue_track(lines, files, kept_durations, kept_shot_indices, workdir, ffmpeg, ffprobe):
    """把已合成的对白音频按整片时间轴排布,混成一条对白轨。

    kept_durations / kept_shot_indices:成片**实际保留**的镜头时长和原始 shot 索引
    (按 kept 顺序)。用真实时长定位每句,别让声音溢出到下一镜的脸;没进成片的镜头不排。
    每镜内对白从镜头起点 +0.2s 开始,逐句累加(句间 0.15s)。无对白返回 None。
    """
    if not lines:
        return None
    cursor = {}
    items = []  # (整片起点秒, 音频相对路径)
    kept_start = {}                      # 原始 shot 索引 -> 在 kept 里的镜头起点
    acc = 0.0
    for ki, idx in enumerate(kept_shot_indices):
        kept_start[idx] = acc
        acc += kept_durations[ki]
    for i, (idx, line, speaker, extra) in enumerate(lines):
        path = files[i]
        dur = vid.probe_duration(path, ffmpeg, ffprobe)
        if idx not in kept_start:
            continue                     # 该镜头没进成片,它那句不排
        shot_start = kept_start[idx]
        if idx not in cursor:
            cursor[idx] = shot_start + 0.2
        start = cursor[idx]
        cursor[idx] = start + dur + 0.15
        items.append((start, Path(path).relative_to(workdir).as_posix()))

    log(f"  对白 {len(items)} 句已排轨")
    total = sum(kept_durations)
    return vid.make_dialogue_track(ffmpeg, workdir, items, "_dialogue.m4a", total=total)


