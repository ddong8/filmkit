#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第1集 v2 · 1080x1920 @ 24fps 商业级成片精剪混音与字幕压制。"""
from __future__ import annotations

import shutil
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from scripts.render_divorce_ep01_v2_allinone import ASSET_DIR, OUT_DIR, SHOTS

FINAL_DIR = ROOT / "films" / "divorce_acquirer_ep01_v2"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")


def wav_dur(p: Path) -> float:
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def main():
    FINAL_DIR.mkdir(parents=True, exist_ok=True)
    work = FINAL_DIR / "_work"
    work.mkdir(parents=True, exist_ok=True)

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass subtitles filter: {ff}"

    norm_clips: list[Path] = []
    sub_entries: list[tuple[float, float, str]] = []
    cur_t = 0.0

    for s in SHOTS:
        idx = s["idx"]
        raw_mp4 = OUT_DIR / f"clip_{idx:02d}.mp4"
        raw_wav = ASSET_DIR / f"tts_shot{idx:02d}.wav"
        assert raw_mp4.is_file(), f"Missing rendered clip: {raw_mp4}"
        assert raw_wav.is_file(), f"Missing TTS audio: {raw_wav}"

        a_dur = wav_dur(raw_wav)
        v_dur = vid.probe_duration(raw_mp4, ff, fp)
        # 紧致短剧节奏：对白镜头对齐语尾 +0.28s 呼吸；第 6 镜压档特写 +0.75s；第 8 镜终章定格 +0.9s
        pad_tail = 0.75 if idx == 6 else (0.90 if idx == 8 else 0.28)
        target_dur = round(a_dur + pad_tail, 3)

        # 1) 音频：24kHz -> 48kHz 立体声，前留 0.06s 呼吸，尾部补静音对齐 target_dur，清晰人声滤波
        norm_wav = work / f"aud_{idx:02d}.wav"
        delay_ms = 220 if idx == 6 else 60
        subprocess.run([
            ff, "-y", "-v", "error", "-i", str(raw_wav),
            "-af", f"highpass=f=75,acompressor=threshold=-18dB:ratio=2.4:attack=5:release=60,adelay={delay_ms}|{delay_ms},apad=whole_dur={target_dur}",
            "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
            "-t", f"{target_dur:.3f}", str(norm_wav),
        ], check=True)

        # 2) 视频：高质 lanczos 超分到 1080x1920 @ 24fps + 轻度锐化，若视频略短于 target_dur 自动末尾静帧顺滑延展
        norm_mp4 = work / f"seg_{idx:02d}.mp4"
        tpad_sec = max(0.0, target_dur - v_dur + 0.15)
        vf = (
            "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,"
            "crop=1080:1920,unsharp=3:3:0.32:3:3:0.0,fps=24"
        )
        if tpad_sec > 0.01:
            vf += f",tpad=stop_mode=clone:stop_duration={tpad_sec:.3f}"
        subprocess.run([
            ff, "-y", "-v", "error",
            "-i", str(raw_mp4), "-i", str(norm_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-t", f"{target_dur:.3f}", str(norm_mp4),
        ], check=True)
        norm_clips.append(norm_mp4)

        sub_start = cur_t + (delay_ms / 1000.0)
        sub_end = min(cur_t + target_dur - 0.05, sub_start + a_dur + 0.12)
        clean_sub = s["line"].replace("？！", "？").replace("……", "…")
        sub_entries.append((sub_start, sub_end, f"{s['speaker']}：{clean_sub}"))
        print(f"[seg {idx:02d}] v={v_dur:.2f}s a={a_dur:.2f}s -> seg={target_dur:.2f}s @ [{cur_t:.2f}s..{cur_t+target_dur:.2f}s]", flush=True)
        cur_t += target_dur

    # 3) 无缝拼接 8 段主轨
    concat_list = work / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.resolve()}'" for p in norm_clips) + "\n", encoding="utf-8")
    merged = work / "merged_nosub.mp4"
    subprocess.run([
        ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(merged),
    ], check=True)
    total_dur = vid.probe_duration(merged, ff, fp)

    # 4) 生成商业级中文影视字幕 ASS (cinema_sub + PingFang SC + 抖音安全区避让 + 居中两行标题卡不裁边)
    ass_path = work / "subtitles.ass"
    vid.write_ass(
        ass_path,
        sub_entries,
        width=1080,
        height=1920,
        preset="cinema_sub",
        font="PingFang SC",
        title_banner="离婚当天，前夫公司\n最大收购方竟然是我\n第 1 集",
        split_sentences=True,
    )

    # 5) 混入 BGM（人声优先低底噪 0.13 音量 + 淡入淡出）并烧录中文字幕，压制 1080x1920 终版母带
    bgm = ASSET_DIR / "bgm_luxury_thriller.mp3"
    final_mp4 = FINAL_DIR / "divorce_acquirer_ep01_v2_final.mp4"
    ass_esc = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    fade_out_start = max(0.0, total_dur - 1.8)
    fc = (
        f"[0:v]subtitles='{ass_esc}'[vout];"
        f"[0:a]volume=1.18[vox];"
        f"[1:a]aloop=loop=-1:size=2e+09,atrim=0:{total_dur:.3f},volume=0.13,"
        f"afade=t=in:st=0:d=1.2,afade=t=out:st={fade_out_start:.3f}:d=1.8[bgm];"
        f"[vox][bgm]amix=inputs=2:duration=first:dropout_transition=2:normalize=0,"
        f"alimiter=limit=0.95[aout]"
    )
    subprocess.run([
        ff, "-y", "-v", "error",
        "-i", str(merged), "-i", str(bgm),
        "-filter_complex", fc,
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
        str(final_mp4),
    ], check=True)

    art_mp4 = ARTIFACT_DIR / "divorce_acquirer_ep01_v2_final.mp4"
    shutil.copy2(final_mp4, art_mp4)
    print(f"MASTER_DONE: {final_mp4} ({total_dur:.2f}s, {final_mp4.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 6) 切 3 段 QA 抽检短视频（开头 0-12s、高潮震惊 Shot07、终章霸气 Shot08）供音画质检
    s7_start = sum(wav_dur(ASSET_DIR / f"tts_shot{i:02d}.wav") + (0.75 if i == 6 else 0.28) for i in range(1, 7))
    s8_start = s7_start + wav_dur(ASSET_DIR / "tts_shot07.wav") + 0.28
    qa_cuts = [
        ("divorce_v2_qa_open.mp4", 0.0, 12.0),
        ("divorce_v2_qa_shock.mp4", max(0.0, s7_start - 0.5), 10.0),
        ("divorce_v2_qa_finale.mp4", max(0.0, s8_start - 0.5), max(6.0, total_dur - s8_start + 0.5)),
    ]
    for qname, st_s, dur_s in qa_cuts:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_mp4),
            "-t", f"{dur_s:.2f}",
            "-vf", "scale=540:960:flags=lanczos",
            "-c:v", "libx264", "-preset", "fast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size/1024:.0f} KB)", flush=True)


if __name__ == "__main__":
    main()
