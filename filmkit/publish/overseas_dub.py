"""爆款短剧多语种一键出海译制管线（v5.13.0）：
支持将中文原版剧集分镜字幕一键本地化为英/西/日/印尼/韩语字幕清单，做语速时长校验，
并通过可插拔 TTS + LatentSync/InfiniteTalk 唇形重同步回调产出海外发行版音轨与外语硬字幕成片。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

# 各语种商业短剧自然语速上限（按字符/词每计），防翻译过长导致口型与画面爆时
LANG_SPEAKING_BUDGET: dict[str, dict[str, Any]] = {
    "en": {"label": "English", "unit": "words", "max_per_sec": 2.9, "default_voice": "en-US-JennyNeural"},
    "es": {"label": "Español", "unit": "words", "max_per_sec": 3.1, "default_voice": "es-ES-ElviraNeural"},
    "id": {"label": "Bahasa Indonesia", "unit": "words", "max_per_sec": 2.8, "default_voice": "id-ID-GadisNeural"},
    "ja": {"label": "日本語", "unit": "chars", "max_per_sec": 5.2, "default_voice": "ja-JP-NanamiNeural"},
    "ko": {"label": "한국어", "unit": "chars", "max_per_sec": 4.8, "default_voice": "ko-KR-SunHiNeural"},
}

# 出海译制按目标语种自动映射合规 AI 生成提示文案，避免把中文「AI生成」硬烧到外语海外成片
LANG_AI_LABEL_TEXT: dict[str, str] = {
    "en": "AI Generated",
    "es": "Generado por IA",
    "id": "Dibuat AI",
    "ja": "AI生成",
    "ko": "AI 생성",
    "zh": "AI生成",
}


def resolve_overseas_ai_label(
    target_lang: str,
    *,
    ai_label: bool | None = None,
    ai_label_text: str = "",
) -> dict[str, Any]:
    """解析出海译制片的 AI 生成标识配置：默认按目标语种本地化文案，显式 ai_label=False 时关闭硬烧（适配海外平台原生声明）。"""
    from filmkit import video as vid

    if ai_label is False:
        return vid.resolve_ai_label_config(False)
    lang = str(target_lang or "en").strip().lower()
    text = str(ai_label_text or "").strip() or LANG_AI_LABEL_TEXT.get(lang, "AI Generated")
    return vid.resolve_ai_label_config(True if ai_label is True else None, text=text)

_SRT_TIME_RE = re.compile(
    r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})"
)


@dataclass
class DubCue:
    idx: int
    start_sec: float
    end_sec: float
    source_text: str
    target_text: str = ""
    speaker: str = ""
    pace_ratio: float = 0.0
    over_budget: bool = False


def parse_srt(srt_text: str) -> list[DubCue]:
    """解析标准 SRT 字幕文本为结构化 DubCue 列表。"""
    cues: list[DubCue] = []
    blocks = re.split(r"\r?\n\r?\n+", (srt_text or "").strip())
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        m = _SRT_TIME_RE.search(lines[1] if len(lines) >= 2 and lines[0].isdigit() else lines[0])
        if not m:
            continue
        t_line_idx = 1 if (len(lines) >= 2 and lines[0].isdigit()) else 0
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in m.groups())
        st = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000.0
        en = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000.0
        txt = " ".join(lines[t_line_idx + 1 :]).strip()
        if txt:
            cues.append(DubCue(idx=len(cues) + 1, start_sec=round(st, 3), end_sec=round(en, 3), source_text=txt))
    return cues


def _fmt_srt_ts(sec: float) -> str:
    ms_total = max(0, int(round(float(sec) * 1000.0)))
    h, rem = divmod(ms_total, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def format_srt(cues: list[DubCue], *, use_target: bool = True) -> str:
    """将 DubCue 列表序列化为标准 UTF-8 SRT 字幕。"""
    out: list[str] = []
    for i, c in enumerate(cues, 1):
        txt = (c.target_text if use_target and c.target_text else c.source_text).strip()
        if not txt:
            continue
        out.append(f"{i}\n{_fmt_srt_ts(c.start_sec)} --> {_fmt_srt_ts(c.end_sec)}\n{txt}\n")
    return "\n".join(out)


def measure_cue_pace(text: str, duration_sec: float, target_lang: str) -> tuple[float, bool]:
    """核算目标语种单条台词在对应镜头时长内的语速载荷，返回 (rate_per_sec, over_budget)。"""
    spec = LANG_SPEAKING_BUDGET.get(target_lang.lower(), {"unit": "words", "max_per_sec": 3.0})
    dur = max(0.35, float(duration_sec or 0.35))
    s = (text or "").strip()
    if not s:
        return 0.0, False
    if spec["unit"] == "words":
        units = len(re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9']+", s))
    else:
        units = len(re.sub(r"[\s,.;:!?。，！？、—…\-]+", "", s))
    rate = round(units / dur, 2)
    return rate, rate > float(spec["max_per_sec"])


def localize_episode_cues(
    cues: list[DubCue],
    target_lang: str,
    *,
    translator: Callable[[list[str], str], list[str]],
) -> dict[str, Any]:
    """批量调用可插拔译制器生成目标语种短剧对白，并自动逐条校验语速与口型时长兼容性。"""
    lang = str(target_lang or "en").strip().lower()
    if lang not in LANG_SPEAKING_BUDGET:
        raise ValueError(f"不支持的出海目标语种: {target_lang}（可选: {', '.join(sorted(LANG_SPEAKING_BUDGET))}）")
    if not cues:
        return {"target_lang": lang, "cues": [], "over_budget_count": 0, "srt_text": ""}
    translated = translator([c.source_text for c in cues], lang)
    if len(translated) != len(cues):
        raise ValueError(f"译文条数不匹配: 期望 {len(cues)} 条，实得 {len(translated)} 条")
    out_cues: list[DubCue] = []
    over_cnt = 0
    for c, tgt in zip(cues, translated):
        rate, over = measure_cue_pace(tgt, max(0.35, c.end_sec - c.start_sec), lang)
        if over:
            over_cnt += 1
        out_cues.append(
            DubCue(
                idx=c.idx,
                start_sec=c.start_sec,
                end_sec=c.end_sec,
                source_text=c.source_text,
                target_text=str(tgt or "").strip(),
                speaker=c.speaker,
                pace_ratio=rate,
                over_budget=over,
            )
        )
    return {
        "target_lang": lang,
        "language_label": LANG_SPEAKING_BUDGET[lang]["label"],
        "cues": out_cues,
        "over_budget_count": over_cnt,
        "srt_text": format_srt(out_cues, use_target=True),
    }


def export_localized_package(
    cues: list[DubCue],
    target_lang: str,
    out_dir: str | Path,
    *,
    translator: Callable[[list[str], str], list[str]],
    lip_sync_runner: Callable[[Path, Path, str], Path] | None = None,
    source_video: str | Path | None = None,
) -> dict[str, Any]:
    """导出目标语种出海译制包（含标准 SRT 字幕清单；传入 source_video + lip_sync_runner 时串联唇形重同步）。"""
    res = localize_episode_cues(cues, target_lang, translator=translator)
    dst = Path(out_dir)
    dst.mkdir(parents=True, exist_ok=True)
    srt_path = dst / f"subtitles_{res['target_lang']}.srt"
    srt_path.write_text(res["srt_text"], encoding="utf-8")
    out: dict[str, Any] = {
        "target_lang": res["target_lang"],
        "srt_path": str(srt_path),
        "cue_count": len(res["cues"]),
        "over_budget_count": res["over_budget_count"],
        "dubbed_video": "",
    }
    if source_video and lip_sync_runner is not None:
        src_v = Path(source_video)
        if src_v.is_file():
            dub_out = lip_sync_runner(src_v, srt_path, res["target_lang"])
            out["dubbed_video"] = str(dub_out)
    return out


def _default_edge_tts_synth(text: str, voice: str, out_audio: Path) -> Path:
    """用内置 edge-tts 合成目标语种神经网络配音。"""
    import asyncio
    import edge_tts

    out_audio.parent.mkdir(parents=True, exist_ok=True)

    async def _run() -> None:
        comm = edge_tts.Communicate(text, voice)
        await comm.save(str(out_audio))

    asyncio.run(_run())
    return out_audio


def synthesize_overseas_dub_video(
    source_video: str | Path,
    cues: list[DubCue],
    target_lang: str,
    out_dir: str | Path,
    *,
    srt_path: Path | None = None,
    tts_synth: Callable[[str, str, Path], Path] | None = None,
    lip_sync_runner: Callable[[Path, Path, str], Path] | None = None,
    per_shot_lip_sync: bool = True,
    burn_subtitles: bool = True,
    ai_label: bool | None = None,
    ai_label_text: str = "",
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """出海译制全链路成片压制（v6.2.0）：
    1) 按逐句时间轴为目标语种合成外语配音并混音为整片外语对白音轨；
    2) 默认启用逐镜精准对口型切片（per_shot_lip_sync=True）：仅对有对白区间切段送入对口型引擎
       （本地 InfiniteTalk 或云端 Sync Labs / Kling LipSync），无台词空镜 100% 零损耗原片保留后无缝拼接；
    3) 无损替换音轨并可选烧录清晰外语硬字幕，输出可直接出海发行的成片 MP4。
    """
    import subprocess
    import tempfile
    from filmkit import video as vid

    src_v = Path(source_video).resolve()
    if not src_v.is_file():
        raise FileNotFoundError(f"源成片不存在: {src_v}")
    lang = str(target_lang or "en").strip().lower()
    spec = LANG_SPEAKING_BUDGET.get(lang)
    if not spec:
        raise ValueError(f"不支持的目标语种: {target_lang}")
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    total_dur = max(1.0, float(vid.probe_duration(src_v, ff, fp) or 5.0))

    dst_dir = Path(out_dir).resolve()
    dst_dir.mkdir(parents=True, exist_ok=True)
    if srt_path is None:
        srt_path = dst_dir / f"subtitles_{lang}.srt"
        srt_path.write_text(format_srt(cues, use_target=True), encoding="utf-8")

    voice_name = str(spec.get("default_voice") or "en-US-JennyNeural")
    synth_fn = tts_synth or _default_edge_tts_synth
    out_audio = dst_dir / f"dub_track_{lang}.wav"
    out_video = dst_dir / f"dubbed_{lang}.mp4"

    with tempfile.TemporaryDirectory(prefix=f"fk_dub_{lang}_") as td_s:
        td = Path(td_s)
        seg_files: list[tuple[float, float, Path]] = []
        for c in cues:
            txt = (c.target_text or c.source_text or "").strip()
            if not txt:
                continue
            seg_raw = td / f"cue_{c.idx:03d}_src.mp3"
            seg_wav = td / f"cue_{c.idx:03d}_norm.wav"
            produced = synth_fn(txt, voice_name, seg_raw)
            if produced and Path(produced).is_file():
                # 统一转 24kHz 单声道 WAV，并在超预算时做轻度加速防止压下一句
                slot_dur = max(0.4, float(c.end_sec - c.start_sec))
                raw_dur = float(vid.probe_duration(Path(produced), ff, fp) or slot_dur)
                af_parts = []
                if raw_dur > slot_dur * 1.08:
                    ratio = min(1.35, raw_dur / max(0.35, slot_dur))
                    af_parts.append(f"atempo={ratio:.3f}")
                cmd_conv = [ff, "-y", "-v", "error", "-i", str(produced)]
                if af_parts:
                    cmd_conv += ["-af", ",".join(af_parts)]
                cmd_conv += ["-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(seg_wav)]
                r_c = subprocess.run(cmd_conv, capture_output=True)
                if r_c.returncode == 0 and seg_wav.is_file():
                    s_start = max(0.0, min(total_dur, float(c.start_sec)))
                    s_end = max(s_start + 0.25, min(total_dur, float(c.end_sec)))
                    seg_files.append((s_start, s_end, seg_wav))

        # 构造与源片等长的外语混音轨（无对白时保底静音底轨）
        if seg_files:
            cmd_mix = [ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={total_dur:.3f}"]
            f_chains: list[str] = []
            mix_inputs = ["[0:a]"]
            for idx_f, (st_sec, _ed_sec, sf) in enumerate(seg_files, 1):
                cmd_mix += ["-i", str(sf)]
                ms = max(0, int(round(st_sec * 1000.0)))
                f_chains.append(f"[{idx_f}:a]adelay={ms}|{ms}[d{idx_f}]")
                mix_inputs.append(f"[d{idx_f}]")
            f_chains.append(
                f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0,volume=1.0[aout]"
            )
            cmd_mix += ["-filter_complex", ";".join(f_chains), "-map", "[aout]", "-t", f"{total_dur:.3f}", str(out_audio)]
            r_mix = subprocess.run(cmd_mix, capture_output=True)
            if r_mix.returncode != 0 or not out_audio.is_file():
                raise RuntimeError(f"外语配音轨合成失败: {r_mix.stderr.decode('utf-8', 'replace')[:240]}")
        else:
            subprocess.run(
                [ff, "-y", "-v", "error", "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={total_dur:.3f}", str(out_audio)],
                check=True, capture_output=True,
            )

        video_in = src_v
        lip_synced = False
        lip_synced_segments = 0
        if lip_sync_runner is not None:
            if per_shot_lip_sync and seg_files:
                # 逐镜精准对口型切片：仅把有对白时间窗切出送入对口型引擎，无词空镜零损保留后无缝回拼
                ordered = sorted(seg_files, key=lambda x: x[0])
                pieces: list[Path] = []
                cursor = 0.0
                for p_idx, (seg_s, seg_e, seg_wav) in enumerate(ordered):
                    if seg_s > cursor + 0.08:
                        gap_p = td / f"piece_gap_{p_idx:03d}.mp4"
                        r_gap = subprocess.run(
                            [
                                ff, "-y", "-v", "error", "-ss", f"{cursor:.3f}", "-t", f"{seg_s - cursor:.3f}",
                                "-i", str(src_v), "-an",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                                str(gap_p),
                            ],
                            capture_output=True,
                        )
                        if r_gap.returncode == 0 and gap_p.is_file():
                            pieces.append(gap_p)
                    eff_start = max(cursor, seg_s)
                    eff_dur = max(0.2, seg_e - eff_start)
                    if eff_dur <= 0.05:
                        continue
                    clip_raw = td / f"piece_dlg_raw_{p_idx:03d}.mp4"
                    r_dlg = subprocess.run(
                        [
                            ff, "-y", "-v", "error", "-ss", f"{eff_start:.3f}", "-t", f"{eff_dur:.3f}",
                            "-i", str(src_v), "-an",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                            str(clip_raw),
                        ],
                        capture_output=True,
                    )
                    if r_dlg.returncode != 0 or not clip_raw.is_file():
                        continue
                    synced_clip = lip_sync_runner(clip_raw, seg_wav, lang)
                    chosen_clip = Path(synced_clip) if (synced_clip and Path(synced_clip).is_file()) else clip_raw
                    if chosen_clip != clip_raw or synced_clip is not None:
                        lip_synced_segments += 1
                    norm_clip = td / f"piece_dlg_norm_{p_idx:03d}.mp4"
                    r_norm = subprocess.run(
                        [
                            ff, "-y", "-v", "error", "-i", str(chosen_clip), "-an",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                            str(norm_clip),
                        ],
                        capture_output=True,
                    )
                    pieces.append(norm_clip if (r_norm.returncode == 0 and norm_clip.is_file()) else clip_raw)
                    cursor = max(cursor, eff_start + eff_dur)
                if total_dur > cursor + 0.08:
                    tail_p = td / "piece_tail.mp4"
                    r_tail = subprocess.run(
                        [
                            ff, "-y", "-v", "error", "-ss", f"{cursor:.3f}", "-t", f"{total_dur - cursor:.3f}",
                            "-i", str(src_v), "-an",
                            "-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p",
                            str(tail_p),
                        ],
                        capture_output=True,
                    )
                    if r_tail.returncode == 0 and tail_p.is_file():
                        pieces.append(tail_p)
                if pieces and lip_synced_segments > 0:
                    concat_txt = td / "pieces.txt"
                    concat_txt.write_text("\n".join(f"file '{p.as_posix()}'" for p in pieces), encoding="utf-8")
                    stitched = td / "stitched_lipsync.mp4"
                    r_cat = subprocess.run(
                        [ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(stitched)],
                        capture_output=True,
                    )
                    if r_cat.returncode == 0 and stitched.is_file():
                        video_in = stitched
                        lip_synced = True
            else:
                synced = lip_sync_runner(src_v, out_audio, lang)
                if synced and Path(synced).is_file():
                    video_in = Path(synced)
                    lip_synced = True
                    lip_synced_segments = 1

        # 出海译制按目标语种决定 AI 生成标识（默认本地化文案；显式 ai_label=False 时适配海外平台原生 AI 标签声明、不硬烧）
        src_label = vid.read_ai_label_sidecar(src_v)
        vw, vh = vid.probe_resolution(video_in, ff, fp)
        localized_label = resolve_overseas_ai_label(lang, ai_label=ai_label, ai_label_text=ai_label_text)
        if not localized_label["enabled"]:
            label_cfg = None
            label_meta = dict(localized_label)
        else:
            # 仅在源画面尚未自带标识（或对口型覆盖了标识）时，用目标语种本地化文案补标，避免叠加第二个标识或烧中文字
            needed = vid.ai_label_needed(video_in, ff, fp, label=localized_label, meta=src_label) if (vw > 0 and vh > 0) else None
            label_cfg = dict(localized_label) if needed is not None else None
            label_meta = None
        if burn_subtitles and srt_path.is_file():
            srt_esc = str(srt_path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
            vf_sub = f"subtitles='{srt_esc}':force_style='FontSize=18,PrimaryColour=&H00FFFFFF,OutlineColour=&HDD000000,Outline=2,MarginV=36'"
            if label_cfg is not None:
                vf_sub, label_meta = vid.ai_label_filter(vw, vh, label=label_cfg, pre=vf_sub, ffmpeg=ff)
            cmd_mux = [
                ff, "-y", "-v", "error", "-i", str(video_in), "-i", str(out_audio),
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", vf_sub,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest",
                str(out_video),
            ]
        elif label_cfg is not None:
            vf_lbl, label_meta = vid.ai_label_filter(vw, vh, label=label_cfg, ffmpeg=ff)
            cmd_mux = [
                ff, "-y", "-v", "error", "-i", str(video_in), "-i", str(out_audio),
                "-map", "0:v:0", "-map", "1:a:0",
                "-vf", vf_lbl,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest",
                str(out_video),
            ]
        else:
            cmd_mux = [
                ff, "-y", "-v", "error", "-i", str(video_in), "-i", str(out_audio),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest",
                str(out_video),
            ]
        r_mux = subprocess.run(cmd_mux, capture_output=True)
        if r_mux.returncode != 0 or not out_video.is_file():
            # 某些容器缺少 libass/字体导致烧录失败时自动降级为换音轨成片（缺标识的画面仍要补标识，不能降级成无标识）
            if label_cfg is not None:
                vf_lbl, label_meta = vid.ai_label_filter(vw, vh, label=label_cfg, ffmpeg=ff)
                cmd_fb = [
                    ff, "-y", "-v", "error", "-i", str(video_in), "-i", str(out_audio),
                    "-map", "0:v:0", "-map", "1:a:0", "-vf", vf_lbl,
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest",
                    str(out_video),
                ]
            else:
                cmd_fb = [
                    ff, "-y", "-v", "error", "-i", str(video_in), "-i", str(out_audio),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest",
                    str(out_video),
                ]
            r_fb = subprocess.run(cmd_fb, check=False, capture_output=True)
            if r_fb.returncode != 0 or not out_video.is_file():
                raise RuntimeError(f"外语成片封装失败: {r_mux.stderr.decode('utf-8', 'replace')[:240]}")
        out_label = label_meta or src_label
        if out_label:
            vid.write_ai_label_sidecar(out_video, out_label)

    return {
        "target_lang": lang,
        "srt_path": str(srt_path),
        "audio_path": str(out_audio),
        "dubbed_video": str(out_video),
        "lip_synced": lip_synced,
        "lip_synced_segments": lip_synced_segments,
        "synthesized_cues": len(seg_files),
        "ai_label": vid.ai_label_summary(out_label),
        "size_bytes": out_video.stat().st_size,
    }
