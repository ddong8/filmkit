#!/usr/bin/env python3
"""将《退休老妈回乡那晚，上市亲家连夜登门求签字》全 5 集 40 镜真 1080P 素材
无缝压制成 1 条微信视频号专属完整版微电影（1080x1920 @ 24fps，约 5 分 15 秒）。

微信视频号合规优化：
1) 全片无任何“第 X 集 / 大结局 / 第一季 / 期待第二季 / 关注追更”等分集连载字样，
   避免触发“非官方短剧组件承载”的限流降权提示。
2) 40 镜单夜剧情一气呵成无缝衔接（零中间黑场追更卡），48kHz 抗爆音拼接 + -15 LUFS 响度统一。
3) 取消悬疑剧默认红字高亮词（highlight_keywords=()），家庭温情字幕全篇干净端庄、14 字竖屏安全折行。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from scripts.render_mom_returns_home_ep01_to_05_1080p import (
    ARTIFACT_DIR,
    EPISODES,
    LOCAL_SERIES_DIR,
)


def main():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    work = LOCAL_SERIES_DIR / "_full_movie_work"
    work.mkdir(parents=True, exist_ok=True)

    segments: list[str] = []
    durations: list[float] = []
    sub_entries: list[tuple[float, float, str]] = []
    sub_pauses: list[list[float]] = []
    seam_times: list[tuple[str, float]] = []
    cur_t = 0.0
    shot_global = 0

    for ep in EPISODES:
        slug = ep["slug"]
        if ep["num"] > 1:
            seam_times.append((f"seam_ep{ep['num']-1}_to_ep{ep['num']}", cur_t))
        for s in ep["shots"]:
            shot_global += 1
            idx = s["idx"]
            pre_seg = LOCAL_SERIES_DIR / slug / "_work" / f"seg_{idx:02d}.mp4"
            raw_1080 = LOCAL_SERIES_DIR / slug / "clips_1080p" / f"shot_{idx:02d}_1080p_seedvr2.mp4"
            seg_name = f"m_{shot_global:02d}_{slug}_s{idx:02d}.mp4"
            seg_path = work / seg_name

            if pre_seg.is_file() and pre_seg.stat().st_size > 1_000_000:
                if not seg_path.is_file():
                    shutil.copy2(pre_seg, seg_path)
            else:
                assert raw_1080.is_file(), f"Missing 1080P source: {raw_1080}"
                vid.normalize_clip(ff, raw_1080, seg_path, 1080, 1920, 24, crf=16, preset="medium", threads=4)

            dur = vid.probe_duration(seg_path, ff, fp)
            segments.append(seg_name)
            durations.append(dur)

            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
            print(f"[{shot_global:02d}/40 {slug} s{idx:02d}] dur={dur:.2f}s @ [{cur_t:.2f}..{cur_t+dur:.2f}]", flush=True)
            cur_t += dur

    # 独立温情微电影片尾卡（零“第X季/追更/下集”字样，完全贴合微信视频号完整作品规范）
    end_dur = 2.6
    vid.make_end_card(
        ff, work, "_endcard_full.mp4",
        width=1080, height=1920, fps=24, duration=end_dur,
        text="全片完|致敬每一位默默付出的长辈！|欢迎点赞分享给身边的亲人",
        crf=16, preset="medium", threads=4,
    )
    segments.append("_endcard_full.mp4")
    durations.append(end_dur)
    total = sum(durations)

    ass_name = "mom_returns_home_full_movie.ass"
    vid.write_ass(
        work / ass_name,
        sub_entries,
        width=1080, height=1920,
        preset="cinema_sub",
        title_banner="退休老妈回乡那晚，\n上市亲家连夜登门求签字",
        split_sentences=True,
        highlight_keywords=(),
        subtitle_pauses=sub_pauses,
    )
    sub_flt = vid.build_ass_filter(ass_name)
    vid.concat_video(ff, work, segments, "_cat_full.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_full_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat_full.mp4", "mom_returns_home_full_movie_1080p.mp4",
        subtitle_filter=sub_flt,
        native_audio=native_audio,
        native_volume=1.0,
        fade_out=2.2,
        total=total,
        crf=18,
        preset="medium",
        threads=4,
        loudnorm=True,
        target_lufs=-15.0,
        film_finish=False,
    )

    final_local = LOCAL_SERIES_DIR / "mom_returns_home_full_movie_1080p.mp4"
    shutil.copy2(out_mp4, final_local)
    final_art = ARTIFACT_DIR / "mom_returns_home_full_movie_1080p.mp4"
    shutil.copy2(out_mp4, final_art)
    print(f"FULL_MOVIE_1080P_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 切出片头、2 处跨集无缝接缝、以及片尾共 4 段 540x960 抽检片段
    qa_specs = [
        ("full_qa_open.mp4", 0.0, 9.0),
        ("full_qa_seam12.mp4", max(0.0, seam_times[0][1] - 4.0), 9.0),
        ("full_qa_seam34.mp4", max(0.0, seam_times[2][1] - 4.0), 9.0),
        ("full_qa_end.mp4", max(0.0, total - 10.0), 10.0),
    ]
    for qname, st_s, d_s in qa_specs:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
            "-t", f"{d_s:.2f}",
            "-vf", "scale=540:960:flags=lanczos",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size//1024} KB)", flush=True)


if __name__ == "__main__":
    main()
