"""成片音轨拼接、响度测量、情绪 BGM 弧线、音效合成与转场滤镜模块（v6.2.1 从 video.py 拆分独立）。"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any


def _v():
    from filmkit import video as _mod
    return _mod


def probe_integrated_lufs(ffmpeg, audio_or_video_path) -> float | None:
    """用 FFmpeg EBU R128（ITU-R BS.1770）测量单镜综合响度（LUFS），比普通 RMS 更贴合人声主观响度。"""
    p = Path(audio_or_video_path)
    if not p.is_file():
        return None
    proc = subprocess.run(
        [ffmpeg, "-hide_banner", "-v", "info", "-i", str(p), "-vn", "-af", "ebur128=framelog=quiet", "-f", "null", "-"],
        capture_output=True, text=True, errors="replace",
    )
    matches = re.findall(r"\bI:\s*(-?[0-9.]+)\s*LUFS", proc.stderr or "")
    if not matches:
        return None
    try:
        val = float(matches[-1])
        return val if -70.0 < val < 0.0 else None
    except ValueError:
        return None


def concat_audio(ffmpeg, workdir, segments, durations, out_name, ffprobe=None, *,
                 room_tone=False, room_tone_amp=0.0010,
                 jcut_sec=0.0, lcut_sec=0.0,
                 shot_audio_bridges=None, lip_sync_flags=None,
                 audio_segments=None, audio_durations=None,
                 shot_starts=None, cut_overlaps=None,
                 normalize_shots=True, shot_target_rms_db=-19.5,
                 shot_target_lufs=-18.0, shot_gains=None):
    """拼原生音轨。每段先解码重写成**诚实的 PCM wav**(不足视频时长的补齐静音),
    再拼接。返回 out_name 或 None。

    升级电影级逐镜响度对齐 + J-Cut / L-Cut 声画交错剪辑：
    - normalize_shots=True 时对每个有声镜头做温和有界响度归一化（统一对白响度，静音空镜不动，杜绝相邻镜头一轻一重）；
    - 当传入 audio_segments + audio_durations（如说话镜画面已提前切入反应镜，但 audio_durations[i] 保留完整台词原长）时，
      第 i 镜原声仍从视频起点 starts[i] 完整播放并自然延伸覆盖下一反应镜画面（0ms 口型零漂移 + 真电影 L-Cut）；
    - 在线对口型镜头（lip_sync=True）主音轨严格锚定在 start_i（0ms 口型零漂移），
      同时在切点前叠加柔和入镜环境/气口前导（J-Cut pre-lap）并在切点后自然延尾（L-Cut tail-carry）；
    - 非正面口型镜头（如空镜/反应切镜/画外音，lip_sync=False）支持真实 J-Cut 声音提前入画；
    - room_tone=True 时在全片铺一层极轻连续室内空气底噪（90-850Hz 粉红噪声 -65dBFS 级）。
    """
    workdir = Path(workdir)
    src_segs = list(audio_segments) if audio_segments else list(segments)
    src_durs = [float(d or 0.0) for d in (audio_durations if audio_durations else durations)]
    vid_durs = [float(d or 0.0) for d in durations]

    flags = [_v().has_audio(workdir / s, ffmpeg, ffprobe) for s in src_segs]
    if not any(flags):
        return None
    pieces = []
    for index, (segment, duration, ok) in enumerate(zip(src_segs, src_durs, flags)):
        piece = f"_a{index:02d}.wav"
        args = [ffmpeg, "-y"]
        if ok:
            af_parts = [f"apad=whole_dur={duration:.3f}", f"atrim=0:{duration:.3f}", "highpass=f=55"]
            explicit_speech_flag = (
                lip_sync_flags[index]
                if (lip_sync_flags and index < len(lip_sync_flags) and lip_sync_flags[index] is not None)
                else None
            )
            shot_has_speech = True if explicit_speech_flag is None else bool(explicit_speech_flag)
            # 显式标记无词镜 (False) 绝不提增益；未提供标记时按 -28 LUFS 保护无词环境底噪；
            # 显式标记有声对白镜 (True) 允许轻声细语低至 -38 LUFS 温和提亮（上限 +5.5dB）。
            lufs_floor = -38.0 if explicit_speech_flag is True else -28.0
            if normalize_shots and shot_has_speech:
                lufs = probe_integrated_lufs(ffmpeg, workdir / segment)
                gain_db = 0.0
                if lufs is not None:
                    if lufs_floor <= lufs < -4.0:
                        gain_db = max(-6.0, min(5.5, float(shot_target_lufs) - lufs))
                else:
                    mv = _v().probe_mean_volume_db(ffmpeg, workdir / segment)
                    if mv is not None and -30.0 <= mv < -5.0:
                        gain_db = max(-6.0, min(5.5, float(shot_target_rms_db) - mv))
                if abs(gain_db) >= 0.8:
                    af_parts.append(f"volume={gain_db:+.2f}dB")
                    af_parts.append("alimiter=limit=0.95:attack=3:release=40")
            # 在响度对齐之后执行剪辑师的增益，避免归一化抵消手工设置。
            if shot_gains and index < len(shot_gains):
                from .pipeline.keyframes import compile_audio_gain_af
                gain = compile_audio_gain_af(shot_gains[index])
                if gain:
                    af_parts.append(gain)
            if duration > 0.15:
                fade_out_st = max(0.0, duration - 0.010)
                af_parts.append("afade=t=in:st=0:d=0.008")
                af_parts.append(f"afade=t=out:st={fade_out_st:.3f}:d=0.010")
            args += ["-i", segment, "-vn", "-af", ",".join(af_parts)]
        else:
            args += ["-f", "lavfi", "-t", f"{duration:.3f}",
                     "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"]
        args += ["-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", piece]
        _v().run(args, cwd=workdir)
        pieces.append(piece)

    has_xfade_overlaps = bool(
        (shot_starts is not None and len(shot_starts) == len(vid_durs))
        or any(float(ov or 0.0) > 0.01 for ov in (cut_overlaps or []))
    )
    if shot_starts is not None and len(shot_starts) == len(vid_durs):
        computed_starts = [max(0.0, float(s)) for s in shot_starts]
    else:
        computed_starts = []
        cur_end_a = 0.0
        for idx_s, d_s in enumerate(vid_durs):
            ov_s = float(cut_overlaps[idx_s]) if (cut_overlaps and idx_s < len(cut_overlaps)) else 0.0
            st_s = max(0.0, cur_end_a - ov_s)
            computed_starts.append(st_s)
            cur_end_a = st_s + d_s
    total_dur = (computed_starts[-1] + vid_durs[-1]) if computed_starts else sum(vid_durs)
    out_is_wav = str(out_name).lower().endswith(".wav")
    out_codec = ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"] if out_is_wav else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    has_true_lcut_overhang = any((ad - vd) > 0.05 for ad, vd in zip(src_durs, vid_durs))
    j_default = max(0.0, min(0.55, float(jcut_sec or 0.0)))
    l_default = max(0.0, min(0.65, float(lcut_sec or 0.0)))
    has_bridges = bool(
        len(pieces) >= 2 and (
            has_xfade_overlaps
            or has_true_lcut_overhang
            or j_default >= 0.06
            or l_default >= 0.06
            or any(str(b or "").strip().lower() in ("jcut", "lcut", "jlcut", "crossfade") for b in (shot_audio_bridges or []))
        )
    )

    if has_bridges and total_dur > 0.6:
        inputs = []
        chains = []
        mix_labels = []
        starts = list(computed_starts)

        n = len(pieces)
        for i, (piece, dur, v_dur, ok) in enumerate(zip(pieces, src_durs, vid_durs, flags)):
            inputs += ["-i", piece]
            if not ok or dur <= 0.05:
                continue
            d_i = dur
            st_i = starts[i]
            end_i = st_i + d_i
            overhang_i = max(0.0, d_i - v_dur)
            bridge_i = (
                str(shot_audio_bridges[i]).strip().lower()
                if (shot_audio_bridges and i < len(shot_audio_bridges) and shot_audio_bridges[i])
                else ""
            )
            lip_i = (
                bool(lip_sync_flags[i])
                if (lip_sync_flags and i < len(lip_sync_flags) and lip_sync_flags[i] is not None)
                else True
            )

            want_j = j_default if bridge_i in ("", "jcut", "jlcut", "crossfade") else 0.0
            if bridge_i in ("jcut", "jlcut", "crossfade") and want_j < 0.06:
                want_j = 0.28
            if bridge_i in ("none", "hard"):
                want_j = 0.0

            want_l = l_default if bridge_i in ("", "lcut", "jlcut", "crossfade") else 0.0
            if bridge_i in ("lcut", "jlcut", "crossfade") and want_l < 0.06:
                want_l = 0.32
            if bridge_i in ("none", "hard") or overhang_i > 0.08:
                # 已执行真语音 L-Cut 延尾时不再叠加额外尾音复制，保持台词绝对纯净
                want_l = 0.0

            j_ov = 0.0
            if i > 0 and want_j >= 0.06:
                j_ov = min(want_j, d_i * 0.25, vid_durs[i - 1] * 0.25)
                if j_ov < 0.06:
                    j_ov = 0.0

            l_ov = 0.0
            if i < n - 1 and want_l >= 0.06:
                l_ov = min(want_l, d_i * 0.25, vid_durs[i + 1] * 0.25)
                if l_ov < 0.06:
                    l_ov = 0.0

            # 仅对非对白环境镜允许真实 J-Cut 声音提前入画；严禁对台词复制低通复播制造“口吃鬼影回声”。
            # 正面口型镜头严锁 start_i 零漂移，真语音 L-Cut 延尾已由未裁音频 overhang 自然覆盖下一反应镜。
            true_shift_j = bool(j_ov >= 0.06 and not lip_i)
            main_start = max(0.0, st_i - j_ov) if true_shift_j else st_i
            main_ms = int(round(main_start * 1000))
            chains.append(
                f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"adelay={main_ms}|{main_ms}[am{i}]"
            )
            mix_labels.append(f"[am{i}]")

        if room_tone:
            rt_idx = len(pieces)
            amp = max(0.0002, min(0.005, float(room_tone_amp or 0.0010)))
            fade_out_st = max(0.0, total_dur - 0.35)
            inputs += [
                "-f", "lavfi", "-t", f"{total_dur:.3f}",
                "-i", f"anoisesrc=color=pink:sample_rate=48000:amplitude={amp:.5f}",
            ]
            chains.append(
                f"[{rt_idx}:a]highpass=f=90,lowpass=f=850,aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d=0.20,afade=t=out:st={fade_out_st:.3f}:d=0.35[rt]"
            )
            mix_labels.append("[rt]")

        if mix_labels:
            chains.append(
                f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=longest:normalize=0,"
                f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,"
                "aformat=sample_rates=48000:channel_layouts=stereo[a]"
            )
            _v().run([
                ffmpeg, "-y", "-v", "error",
                *inputs,
                "-filter_complex", ";".join(chains),
                "-map", "[a]",
                *out_codec, out_name,
            ], cwd=workdir)
            return out_name

    (workdir / "_alist.txt").write_text("".join(f"file '{p}'\n" for p in pieces), encoding="utf-8")
    if room_tone and total_dur > 0.6:
        fade_out_st = max(0.0, total_dur - 0.35)
        amp = max(0.0002, min(0.005, float(room_tone_amp or 0.0010)))
        fc = (
            f"[1:a]highpass=f=90,lowpass=f=850,aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.20,afade=t=out:st={fade_out_st:.3f}:d=0.35[rt];"
            f"[0:a][rt]amix=inputs=2:duration=first:normalize=0,"
            f"aformat=sample_rates=48000:channel_layouts=stereo[a]"
        )
        _v().run([
            ffmpeg, "-y",
            "-f", "concat", "-safe", "0", "-i", "_alist.txt",
            "-f", "lavfi", "-t", f"{total_dur:.3f}",
            "-i", f"anoisesrc=color=pink:sample_rate=48000:amplitude={amp:.5f}",
            "-filter_complex", fc, "-map", "[a]",
            *out_codec, out_name,
        ], cwd=workdir)
    else:
        _v().run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", "_alist.txt",
             *out_codec, out_name], cwd=workdir)
    return out_name


EMOTION_BGM_GAIN: dict[str, float] = {
    "silence": 0.16,
    "pause": 0.18,
    "breath": 0.25,
    "setup": 0.78,
    "daily": 0.76,
    "calm": 0.75,
    "tension": 0.98,
    "conflict": 1.02,
    "suspense": 0.96,
    "twist": 1.15,
    "reveal": 1.12,
    "punchline": 1.10,
    "climax": 1.22,
    "emotional": 1.18,
    "peak": 1.22,
    "heal": 0.92,
    "warm": 0.90,
    "outro": 0.85,
    "resolution": 0.88,
}


_VACUUM_PAYOFF_EMOTIONS = frozenset({"reveal", "twist", "climax", "peak", "punchline"})


def infer_bgm_vacuum_points(
    shots: list[dict],
    shot_starts: list[float],
    durations: list[float],
    *,
    min_gap_sec: float = 5.0,
    max_points: int = 3,
) -> list[float]:
    """自动识别反转/揭晓/高潮爆发前的精确时间点，用于在前 0.65~0.85s 制造「音乐抽空留白（Audio Vacuum）」。"""
    if not shots or not shot_starts or not durations:
        return []
    raw_pts: list[float] = []
    prev_emo = ""
    for si, s in enumerate(shots):
        if not isinstance(s, dict) or si >= len(shot_starts) or si >= len(durations):
            continue
        st_i = float(shot_starts[si])
        dur_i = float(durations[si])
        emo = str(s.get("emotion") or "").strip().lower()
        beats = [b for b in (s.get("beats") or []) if isinstance(b, dict)]
        if emo in _VACUUM_PAYOFF_EMOTIONS:
            if beats and len(beats) >= 2:
                # 整场戏内有多个节拍时，在最后爆点拍切入瞬间前抽空 BGM，爆发力最强
                payoff_at = max(0.0, float(beats[-1].get("at") or 0.0))
                cand = st_i + payoff_at if payoff_at >= 1.2 else st_i
                if cand >= 1.2 and cand < st_i + dur_i - 0.3:
                    raw_pts.append(round(cand, 3))
            elif st_i >= 1.2 and prev_emo not in _VACUUM_PAYOFF_EMOTIONS:
                raw_pts.append(round(st_i, 3))
        if emo:
            prev_emo = emo

    selected: list[float] = []
    gap = max(2.0, float(min_gap_sec))
    for pt in sorted(raw_pts):
        if len(selected) >= max(1, int(max_points)):
            break
        if all(abs(pt - prev) >= gap for prev in selected):
            selected.append(pt)
    return selected


def _build_vacuum_envelope_factor(vp: float, vac_sec: float, vac_gain: float, total_dur: float) -> str | None:
    """为单个爆点时刻 vp 构造平滑的 FFmpeg 乘法包络因子：前 vac_sec 骤降至 vac_gain，爆发瞬间推升至 1.18x 后回落 1.0。"""
    vd = max(0.35, min(1.10, float(vac_sec)))
    vg = max(0.01, min(0.35, float(vac_gain)))
    t_end = float(vp)
    t_start = max(0.05, t_end - vd)
    if t_end - t_start < 0.30 or t_end >= total_dur - 0.15:
        return None
    r_dn = min(0.08, (t_end - t_start) * 0.25)
    r_up = min(0.06, (t_end - t_start) * 0.20)
    t_dn_end = t_start + r_dn
    t_up_start = max(t_dn_end + 0.05, t_end - r_up)
    t_surge_end = min(total_dur, t_end + 0.45)
    dn_slope = (vg - 1.0) / max(1e-4, r_dn)
    up_slope = (1.18 - vg) / max(1e-4, t_end - t_up_start)
    surge_d = max(0.08, t_surge_end - t_end)
    sg_slope = (1.0 - 1.18) / surge_d
    return (
        f"if(between(t,{t_start:.3f},{t_dn_end:.3f}),(1.000+{dn_slope:.4f}*(t-{t_start:.3f})),"
        f"if(between(t,{t_dn_end:.3f},{t_up_start:.3f}),{vg:.3f},"
        f"if(between(t,{t_up_start:.3f},{t_end:.3f}),({vg:.3f}+{up_slope:.4f}*(t-{t_up_start:.3f})),"
        f"if(between(t,{t_end:.3f},{t_surge_end:.3f}),(1.180+{sg_slope:.4f}*(t-{t_end:.3f})),1.000))))"
    )


def build_emotion_bgm_filter(
    durations,
    emotions=None,
    *,
    auto_arc=True,
    vacuum_points=None,
    auto_vacuum=True,
    vacuum_sec=0.72,
    vacuum_gain=0.04,
):
    """按逐镜情绪弧线构造平滑动态 BGM 音量包络滤镜（铺垫 -> 升温 -> 反转前 0.72s 音乐抽空 -> 高潮 1.18x 爆发推起 -> 收口）。

    返回可直接拼在 BGM 滤镜链上的 `volume='<expr>':eval=frame` 字符串或 None。
    """
    n = len(durations or [])
    if n < 2:
        return None
    raw_em = list(emotions or [])
    gains: list[float] = []
    has_explicit = any(str(e or "").strip().lower() in EMOTION_BGM_GAIN for e in raw_em)
    if has_explicit:
        for i in range(n):
            key = str(raw_em[i] if i < len(raw_em) else "").strip().lower()
            gains.append(EMOTION_BGM_GAIN.get(key, 0.92))
    elif auto_arc and n >= 4:
        # 自动生成标准三幕微短剧情绪包络（前 30% 铺垫、中段冲突升温、70%~85% 反转高潮推起、尾镜柔和收束）
        for i in range(n):
            pos = i / max(1, n - 1)
            if pos < 0.30:
                gains.append(0.78)
            elif pos < 0.65:
                gains.append(0.98)
            elif pos < 0.88:
                gains.append(1.16)
            else:
                gains.append(0.88)
    else:
        return None

    # 构造带 0.35s 线性平滑过渡的分段表达式（从后向前嵌套 if(lt(t,...))，杜绝台阶跳变爆音）
    segments_t = []
    clock = 0.0
    for d, g in zip(durations, gains):
        d_f = max(0.05, float(d or 0.0))
        segments_t.append((clock, clock + d_f, g))
        clock += d_f
    total_dur = clock

    eff_vacuums: list[float] = []
    if vacuum_points is not None:
        for vp in sorted(float(x) for x in vacuum_points if x is not None):
            if 0.6 <= vp < total_dur - 0.15 and all(abs(vp - prev) >= 2.0 for prev in eff_vacuums):
                eff_vacuums.append(vp)
                if len(eff_vacuums) >= 4:
                    break
    elif auto_vacuum and has_explicit:
        prev_key = ""
        for idx, (t0, _t1, _g) in enumerate(segments_t):
            key = str(raw_em[idx] if idx < len(raw_em) else "").strip().lower()
            if (
                idx > 0
                and key in _VACUUM_PAYOFF_EMOTIONS
                and prev_key not in _VACUUM_PAYOFF_EMOTIONS
                and prev_key not in ("pause", "silence", "breath")
                and t0 >= 1.2
                and all(abs(t0 - prev) >= 5.0 for prev in eff_vacuums)
            ):
                eff_vacuums.append(t0)
                if len(eff_vacuums) >= 3:
                    break
            if key:
                prev_key = key

    if max(gains) - min(gains) < 0.05 and not eff_vacuums:
        return None

    expr = f"{segments_t[-1][2]:.3f}"
    for idx in range(len(segments_t) - 2, -1, -1):
        t0, t1, g_cur = segments_t[idx]
        _, _, g_nxt = segments_t[idx + 1]
        ramp = min(0.35, (t1 - t0) * 0.30)
        if abs(g_nxt - g_cur) >= 0.03 and ramp >= 0.06:
            r_start = t1 - ramp
            slope = (g_nxt - g_cur) / ramp
            ramp_expr = f"({g_cur:.3f}+{slope:.4f}*(t-{r_start:.3f}))"
            expr = f"if(lt(t,{r_start:.3f}),{g_cur:.3f},if(lt(t,{t1:.3f}),{ramp_expr},{expr}))"
        else:
            expr = f"if(lt(t,{t1:.3f}),{g_cur:.3f},{expr})"

    vac_factors = [
        fac for vp in eff_vacuums
        if (fac := _build_vacuum_envelope_factor(vp, float(vacuum_sec), float(vacuum_gain), total_dur))
    ]
    if vac_factors:
        expr = f"({expr})*" + "*".join(f"({f})" for f in vac_factors)
    return f"volume='{expr}':eval=frame"


def make_sfx_track(ffmpeg, workdir, items, out_name, total=None):
    """把各镜点状 SFX 音效按精确起始时间摆到整轨上，输出 48kHz 真立体声轨道。

    items: [(start_seconds, audio_path, volume), ...]
    """
    if not items:
        return None
    workdir = Path(workdir)
    inputs = []
    chains = []
    for i, (start, path, vol) in enumerate(items):
        inputs += ["-i", str(path)]
        ms = max(0, int(round(float(start) * 1000)))
        chains.append(
            f"[{i}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"volume={float(vol):.2f},adelay={ms}|{ms}[s{i}]"
        )
    labels = "".join(f"[s{i}]" for i in range(len(items)))
    chains.append(
        f"{labels}amix=inputs={len(items)}:duration=longest:normalize=0,"
        "aformat=sample_rates=48000:channel_layouts=stereo[out]"
    )
    args = [ffmpeg, "-y", "-v", "error"] + inputs + ["-filter_complex", ";".join(chains), "-map", "[out]"]
    if total:
        args += ["-t", f"{float(total):.3f}"]
    out_is_wav = str(out_name).lower().endswith(".wav")
    codec_args = (
        ["-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2"]
        if out_is_wav
        else ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]
    )
    args += [*codec_args, out_name]
    _v().run(args, cwd=workdir)
    return out_name


def build_transition_filter(durations, kind="fade", dur=0.4, shot_transitions=None):
    """镜与镜之间的转场。支持全局默认 kind 与逐镜 shot_transitions 覆盖:
    - 'cut' / 'none': 干净硬切(同场景紧迫连贯,不黑屏)
    - 'flash': 0.14s 惊悚闪白冲击(高潮揭晓/反转瞬间)
    - 'fade': 黑场淡出淡入(时空/大场景切换)
    不改总时长,保证字幕与音轨时间轴 100% 精准对齐。
    """
    if len(durations) < 2:
        return None
    if not shot_transitions and (kind in (None, "none", "cut") or dur <= 0):
        return None

    parts = []
    clock = 0.0
    n = len(durations)
    for i, d in enumerate(durations):
        if d <= 0:
            continue
        tr_in = (shot_transitions[i] if (shot_transitions and i < len(shot_transitions) and shot_transitions[i]) else kind) or "cut"
        tr_next = (shot_transitions[i + 1] if (shot_transitions and i + 1 < len(shot_transitions) and shot_transitions[i + 1]) else kind) or "cut"
        step = min(max(0.08, float(dur or 0.3)), d / 3.0)

        if i > 0:
            if tr_in == "fade":
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={step:.3f}"
                    f":enable='between(t,{clock:.3f},{clock + step:.3f})'"
                )
            elif tr_in == "dip_black":
                dstep = min(0.18, d / 4.0)
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={dstep:.3f}"
                    f":enable='between(t,{clock:.3f},{clock + dstep:.3f})'"
                )
            elif tr_in in ("flash", "whip_flash"):
                fstep = min(0.12 if tr_in == "whip_flash" else 0.16, d / 4.0)
                parts.append(
                    f"fade=t=in:st={clock:.3f}:d={fstep:.3f}:color=white"
                    f":enable='between(t,{clock:.3f},{clock + fstep:.3f})'"
                )
        if i < n - 1:
            if tr_next == "fade":
                st = clock + d - step
                parts.append(
                    f"fade=t=out:st={st:.3f}:d={step:.3f}"
                    f":enable='between(t,{st:.3f},{clock + d:.3f})'"
                )
            elif tr_next == "dip_black":
                dstep = min(0.16, d / 4.0)
                st = clock + d - dstep
                parts.append(
                    f"fade=t=out:st={st:.3f}:d={dstep:.3f}"
                    f":enable='between(t,{st:.3f},{clock + d:.3f})'"
                )
        clock += d
    return ",".join(parts) if parts else None


def _measure_loudnorm_linear_params(
    ffmpeg,
    workdir,
    input_args: list[str],
    audio_chains: list[str],
    mix_tail: str,
    *,
    target_lufs: float = -15.0,
    total: float | None = None,
) -> dict[str, str] | None:
    """用纯音频空跑 Pass 1 测出整片真实响度指标，供 Pass 2 以 linear=true 纯线性恒定增益校准（消除单遍动态 AGC 底噪抽吸）。"""
    import json as _json
    import math as _math

    m_chains = [*audio_chains, f"{mix_tail},loudnorm=I={float(target_lufs):.1f}:TP=-1.5:LRA=8:print_format=json[a_m]"]
    cmd = [ffmpeg, "-y", "-hide_banner", "-nostats", *input_args, "-filter_complex", ";".join(m_chains), "-map", "[a_m]", "-vn"]
    if total and float(total) > 0:
        cmd += ["-t", f"{float(total):.3f}"]
    cmd += ["-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, cwd=workdir, capture_output=True, text=True, timeout=120)
    except Exception:
        return None
    stderr = proc.stderr or ""
    matches = re.findall(r"\{[^{}]*\"input_i\"[^{}]*\}", stderr)
    if not matches:
        return None
    try:
        data = _json.loads(matches[-1])
        vals = {
            "measured_I": float(data["input_i"]),
            "measured_TP": float(data["input_tp"]),
            "measured_LRA": float(data["input_lra"]),
            "measured_thresh": float(data["input_thresh"]),
            "offset": float(data["target_offset"]),
        }
    except Exception:
        return None
    if any(not _math.isfinite(v) for v in vals.values()):
        return None
    if vals["measured_I"] <= -70.0 or vals["measured_I"] >= 10.0:
        return None
    return {k: f"{v:.2f}" for k, v in vals.items()}


def normalize_first_frame_image(
    ffmpeg,
    src_path,
    dst_path,
    width: int,
    height: int,
    *,
    ffprobe=None,
) -> Path:
    """将首帧图无变形等比居中裁切至目标画布精确像素（如 756x1344 -> 768x1344），消除视频模型补边造成的顶部/边缘细黑条。"""
    src = Path(src_path).resolve()
    if not src.is_file():
        return src
    tw, th = int(width), int(height)
    if tw <= 0 or th <= 0:
        return src
    try:
        from PIL import Image, ImageOps
        with Image.open(src) as im:
            sw, sh = im.size
            if sw == tw and sh == th:
                return src
            dst = Path(dst_path).resolve()
            if dst.is_file() and dst.stat().st_mtime >= src.stat().st_mtime and dst.stat().st_size > 2048:
                try:
                    with Image.open(dst) as dim:
                        if dim.size == (tw, th):
                            return dst
                except Exception:
                    pass
            dst.parent.mkdir(parents=True, exist_ok=True)
            fitted = ImageOps.fit(im.convert("RGB"), (tw, th), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            tmp = dst.with_suffix(".tmp.jpg")
            fitted.save(tmp, format="JPEG", quality=95, subsampling=0)
            os.replace(tmp, dst)
            return dst
    except Exception:
        pass
    try:
        sw, sh = _v().probe_resolution(src, ffmpeg, ffprobe)
        if sw == tw and sh == th:
            return src
        dst = Path(dst_path).resolve()
        dst.parent.mkdir(parents=True, exist_ok=True)
        vf = f"scale={tw}:{th}:force_original_aspect_ratio=increase:flags=lanczos,crop={tw}:{th}"
        _v().run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-vf", vf, "-frames:v", "1", "-q:v", "2", str(dst)])
        if dst.is_file() and dst.stat().st_size > 2048:
            return dst
    except Exception:
        pass
    return src


def _build_crossfade_looped_bgm(
    ffmpeg,
    bgm_path: Path,
    out_wav: Path,
    target_dur: float,
    *,
    crossfade_sec: float = 1.5,
) -> Path | None:
    """将短于成片的 BGM 用 acrossfade 平滑交叉淡化拼接为无损 WAV 循环轨，彻底替代 -stream_loop -1 的生硬跳拍。"""
    import math as _math

    src_dur = float(_v().probe_duration(bgm_path, ffmpeg) or 0.0)
    tgt = float(target_dur or 0.0)
    if src_dur <= 0.2 or tgt <= 0.0 or src_dur >= tgt - 0.05:
        return None
    xf = min(float(crossfade_sec), max(0.15, src_dur * 0.35))
    step = max(0.10, src_dur - xf)
    n_copies = max(2, int(_math.ceil((tgt - src_dur) / step)) + 1)
    if n_copies > 32:
        return None
    labels = [f"[bl{k}]" for k in range(n_copies)]
    chains = [f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit={n_copies}{''.join(labels)}"]
    prev = labels[0]
    for k in range(1, n_copies):
        nxt = f"[bm{k}]" if k < n_copies - 1 else "[bloop_raw]"
        chains.append(f"{prev}{labels[k]}acrossfade=d={xf:.3f}:c1=tri:c2=tri{nxt}")
        prev = nxt
    chains.append(f"{prev}atrim=0:{tgt:.3f},asetpts=PTS-STARTPTS[out]")
    try:
        _v().run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(bgm_path),
            "-filter_complex", ";".join(chains),
            "-map", "[out]",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
            str(out_wav),
        ])
    except _v().FFmpegError:
        return None
    return out_wav if (out_wav.is_file() and out_wav.stat().st_size > 1024) else None


