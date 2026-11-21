#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第1集 v3 · MiniMax-H3 原生音画 + 真 SeedVR2 1080P 终版精剪与字幕压制。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from scripts.render_divorce_ep01_v3_h3 import ARTIFACT_DIR, LOCAL_OUT, V3_SHOTS


def main():
    clips_dir = LOCAL_OUT / "clips_h3"
    work = LOCAL_OUT / "_work"
    work.mkdir(parents=True, exist_ok=True)

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass subtitles filter: {ff}"

    norm_clips: list[Path] = []
    sub_entries: list[tuple[float, float, str]] = []
    cur_t = 0.0

    for s in V3_SHOTS:
        idx = s["idx"]
        src_mp4 = clips_dir / f"shot_{idx:02d}_1080p_seedvr2.mp4"
        if not (src_mp4.is_file() and src_mp4.stat().st_size > 200_000):
            src_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
        assert src_mp4.is_file(), f"Missing clip for shot {idx:02d}"

        dur = vid.probe_duration(src_mp4, ff, fp)
        norm_mp4 = work / f"seg_{idx:02d}.mp4"
        fade_out_st = max(0.0, dur - 0.06)
        # 保留真 1080x1920 @ 24fps SeedVR2 锐度，音频统一 48kHz 立体声 + 温和响度均衡 + 切点 50ms 抗爆音包络
        subprocess.run([
            ff, "-y", "-v", "error", "-i", str(src_mp4),
            "-vf", "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920,fps=24",
            "-af", (
                f"highpass=f=60,loudnorm=I=-15:TP=-1.5:LRA=9,"
                f"afade=t=in:st=0:d=0.05,afade=t=out:st={fade_out_st:.3f}:d=0.06"
            ),
            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            str(norm_mp4),
        ], check=True)
        seg_dur = vid.probe_duration(norm_mp4, ff, fp)
        norm_clips.append(norm_mp4)

        clean_sub = s["line"].replace("？！", "？").replace("……", "…")
        sub_start = cur_t + (0.35 if idx == 6 else 0.15)
        sub_end = max(sub_start + 1.0, cur_t + seg_dur - 0.15)
        sub_entries.append((sub_start, sub_end, f"{s['speaker']}：{clean_sub}"))
        print(f"[seg {idx:02d}] src={src_mp4.name} dur={seg_dur:.2f}s @ [{cur_t:.2f}s..{cur_t+seg_dur:.2f}s]", flush=True)
        cur_t += seg_dur

    concat_list = work / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.resolve()}'" for p in norm_clips) + "\n", encoding="utf-8")
    merged = work / "merged_nosub.mp4"
    subprocess.run([
        ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c", "copy", str(merged),
    ], check=True)
    total_dur = vid.probe_duration(merged, ff, fp)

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

    final_mp4 = LOCAL_OUT / "divorce_acquirer_ep01_v3_h3_final.mp4"
    ass_esc = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    subprocess.run([
        ff, "-y", "-v", "error", "-i", str(merged),
        "-vf", f"subtitles='{ass_esc}'",
        "-c:v", "libx264", "-preset", "slow", "-crf", "16", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        "-c:a", "copy",
        str(final_mp4),
    ], check=True)

    art_mp4 = ARTIFACT_DIR / "divorce_acquirer_ep01_v3_h3_final.mp4"
    shutil.copy2(final_mp4, art_mp4)
    print(f"V3_MASTER_DONE: {final_mp4} ({total_dur:.2f}s, {final_mp4.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 切 3 段 QA 抽检片段供音画复核
    qa_cuts = [
        ("divorce_v3_qa_open.mp4", 0.0, 14.0),
        ("divorce_v3_qa_mid.mp4", max(0.0, total_dur * 0.45), 14.0),
        ("divorce_v3_qa_finale.mp4", max(0.0, total_dur - 15.0), 15.0),
    ]
    for qname, st_s, dur_s in qa_cuts:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_mp4),
            "-t", f"{dur_s:.2f}",
            "-vf", "scale=540:960:flags=lanczos",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size/1024:.0f} KB)", flush=True)


if __name__ == "__main__":
    main()
