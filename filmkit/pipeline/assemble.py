"""filmkit pipeline: assemble 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from pathlib import Path
from .common import log, MIN_BYTES

def assemble(cfg, workdir, ffmpeg, ffprobe, segments, durations, subtitles,
             dialogue_track=None, subtitle_pauses=None):
    """拼接 + 混音 + 烧字幕 + 可选商业追更片尾卡。segments 是相对 workdir 的路径。"""
    segments = list(segments)
    durations = list(durations)
    raw_shots = cfg.get("shots") or []
    cleanup_extra = []

    export_profile = str(cfg.get("export_profile") or "standard").strip().lower()
    is_clean_film = export_profile == "clean_film"
    is_viral_skit = export_profile == "viral_skit"
    strip_speaker = bool(cfg.get("strip_speaker_prefix", is_clean_film or is_viral_skit))

    # 商业漫剧片尾悬念追更卡（纯净电影版与爆梗段子版均禁用黑底追更尾卡，防止被误判为分集短剧）
    end_card_text = "" if (is_clean_film or is_viral_skit) else (cfg.get("end_card") or "").strip()
    end_card_dur = float(cfg.get("end_card_duration") or 2.4)
    end_card_start = None
    if end_card_text:
        end_card_start = sum(durations)
        vid.make_end_card(
            ffmpeg, workdir, "_endcard.mp4",
            width=int(cfg.get("width", 1080)),
            height=int(cfg.get("height", 1920)),
            fps=int(cfg.get("fps", 24)),
            duration=end_card_dur,
            text=end_card_text,
            crf=cfg.get("crf", 18),
            preset=cfg.get("preset", "medium"),
            threads=int(cfg.get("encode_threads", 1)),
        )
        segments.append("_endcard.mp4")
        durations.append(end_card_dur)
        cleanup_extra.append("_endcard.mp4")
        log(f"  片尾悬念追更卡: 已生成 ({end_card_dur:.1f}s)")

    total = sum(durations)
    style = cfg.get("subtitle_style") or (
        f"FontName={vid.default_font()},FontSize=24,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&HDD000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=45")

    # 收集逐镜顶部安全区规则/高能徽章贴片 (overlay_text)
    overlays = []
    ov_clock = 0.0
    for i, d in enumerate(durations):
        if i < len(raw_shots) and isinstance(raw_shots[i], dict):
            ov = (raw_shots[i].get("overlay_text") or "").strip()
            if ov:
                overlays.append((ov_clock + 0.25, ov_clock + max(1.5, d - 0.35), ov))
        ov_clock += d

    subtitle_filter = None
    sub_preset = (cfg.get("subtitle_preset") or "").strip()
    title_banner = None if (is_clean_film or is_viral_skit) else ((cfg.get("title_banner") or "").strip() or None)
    top_badge = (cfg.get("top_badge") or "").strip() if is_viral_skit else ""
    outro_badge_text = (cfg.get("outro_badge") or "").strip() if is_viral_skit else ""
    outro_badge = (
        (max(0.0, total - 2.3), max(0.4, total - 0.1), outro_badge_text)
        if (outro_badge_text and total >= 3.0)
        else None
    )
    if subtitles or title_banner or overlays or top_badge or outro_badge:
        if subtitles:
            srt_name = f"{cfg['title']}.srt"   # 留着,想单独发字幕文件时能直接用
            vid.write_srt(workdir / srt_name, subtitles, strip_speaker=strip_speaker)
        if sub_preset and sub_preset != "classic_srt" and sub_preset in vid.SUBTITLE_PRESETS:
            ass_name = f"{cfg['title']}.ass"
            vid.write_ass(
                workdir / ass_name,
                subtitles,
                width=int(cfg.get("width", 1080)),
                height=int(cfg.get("height", 1920)),
                preset=sub_preset,
                title_banner=title_banner,
                split_sentences=bool(cfg.get("subtitle_split", True)),
                highlight_keywords=[] if is_clean_film else cfg.get("highlight_keywords"),
                subtitle_pauses=subtitle_pauses,
                overlays=[] if (is_clean_film or is_viral_skit) else overlays,
                strip_speaker=strip_speaker,
                top_badge=top_badge or None,
                top_badge_dur=float(cfg.get("top_badge_dur") or 6.0),
                outro_badge=outro_badge,
            )
            subtitle_filter = vid.build_ass_filter(ass_name, cfg.get("fontsdir"))
            profile_tag = (
                "爆梗轻综艺版·顶部贴条+完整闭环" if is_viral_skit
                else ("纯净电影版·去说话人前缀" if is_clean_film else "音频气口对齐+抖音安全区")
            )
            log(f"  字幕模板: ASS 动态花字 ({sub_preset}, {profile_tag})"
                + (f" + 顶部贴条「{top_badge}」" if top_badge else "")
                + (f" + 收尾闭环「{outro_badge_text}」" if outro_badge_text else "")
                + (f" + 片头卡「{title_banner}」" if title_banner else "")
                + (f" + 规则徽章 {len(overlays)} 处" if (overlays and not is_clean_film and not is_viral_skit) else ""))
        elif subtitles:
            subtitle_filter = vid.build_subtitle_filter(f"{cfg['title']}.srt", style, cfg.get("fontsdir"))

    # 转场:支持逐镜指定 (cut 硬切 / flash 闪白冲击 / fade 黑场淡化),不改总时长
    shot_transitions = []
    for i in range(len(durations)):
        if end_card_text and i == len(durations) - 1:
            shot_transitions.append("cut")
        elif i < len(raw_shots) and isinstance(raw_shots[i], dict):
            shot_transitions.append(raw_shots[i].get("transition"))
        else:
            shot_transitions.append(None)
    has_custom_tr = any(shot_transitions)
    transition = vid.build_transition_filter(
        durations,
        cfg.get("transition", "fade"),
        float(cfg.get("transition_duration", 0.35)),
        shot_transitions=shot_transitions if has_custom_tr else None,
    )
    if transition:
        tr_desc = "逐镜定制(硬切/闪白/淡化)" if has_custom_tr else f"{cfg.get('transition')} {cfg.get('transition_duration', 0.35)}s"
        log(f"  转场:{tr_desc}")

    # 点状 SFX 音效贴片轨:按每镜起始时间精准排轨 (48kHz 真立体声)
    sfx_track = None
    sfx_items = []
    clock = 0.0
    sfx_dir = Path(workdir).resolve().parent.parent / "assets" / "_sfx"
    for i, d in enumerate(durations):
        if i < len(raw_shots) and isinstance(raw_shots[i], dict):
            s_sfx = raw_shots[i].get("sfx")
            if s_sfx:
                from .. import sfx as sfx_mod
                names = [x.strip() for x in s_sfx.split(",") if x.strip()] if isinstance(s_sfx, str) else list(s_sfx)
                vol = float(raw_shots[i].get("sfx_volume", 0.85))
                for nm in names:
                    p = sfx_mod.ensure_sfx(ffmpeg, str(nm), sfx_dir)
                    if p:
                        sfx_items.append((clock, p, vol))
        clock += d
    if end_card_start is not None:
        from .. import sfx as sfx_mod
        p_slam = sfx_mod.ensure_sfx(ffmpeg, "end_slam", sfx_dir)
        if p_slam:
            sfx_items.append((end_card_start, p_slam, 0.92))
    if sfx_items:
        sfx_track = vid.make_sfx_track(ffmpeg, workdir, sfx_items, "_sfx.m4a", total=total)
        log(f"  点状 SFX 音效: 已精准排轨 {len(sfx_items)} 处")

    log(f"拼接 {len(segments)} 镜({total:.1f}s)…")
    vid.concat_video(ffmpeg, workdir, segments, "_cat.mp4")

    mode = cfg.get("audio_mode", "mix")
    native = None
    if mode in ("mix", "native"):
        native = vid.concat_audio(
            ffmpeg, workdir, segments, durations, "_cat_audio.m4a", ffprobe,
            room_tone=bool(cfg.get("natural_audio_glue", False)),
        )
        if native:
            log("  原生音效已提取" + ("（已融合连贯片场环境底噪）" if cfg.get("natural_audio_glue") else ""))
    bgm = cfg.get("bgm") if mode in ("mix", "bgm") else None
    if bgm and not Path(bgm).is_file():
        log(f"  ! 找不到 BGM {bgm},跳过")
        bgm = None
    bgm_start = float(cfg.get("bgm_start") or 0.0)
    if bgm and bgm_start > 0.1:
        trimmed_bgm = workdir / "_bgm_trim.mp3"
        vid.run([ffmpeg, "-y", "-v", "error", "-ss", f"{bgm_start:.2f}", "-i", str(bgm),
                 "-t", f"{total + 4.0:.2f}", "-c:a", "libmp3lame", "-b:a", "192k", str(trimmed_bgm)])
        bgm = str(trimmed_bgm)
        cleanup_extra.append("_bgm_trim.mp3")

    out_name = f"{cfg['title']}_final.mp4"
    # 有对白时把原生音效压低(给人声让位);没对白时原生音效就是主音,保持原声。
    native_volume = cfg.get("native_volume", 0.6) if dialogue_track else 1.0
    video_fade_out = float(cfg.get("video_fade_out", 0.6 if is_clean_film else 0.0) or 0.0)
    out = vid.finalize(ffmpeg, workdir, "_cat.mp4", out_name,
                       subtitle_filter=subtitle_filter, native_audio=native, bgm=bgm,
                       dialogue_audio=dialogue_track,
                       sfx_audio=sfx_track,
                       bgm_volume=cfg.get("bgm_volume", 0.35),
                       native_volume=native_volume,
                       fade_out=cfg.get("fade_out", 2.5),
                       total=total, crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"),
                       threads=int(cfg.get("encode_threads", 1)),
                       transition_filter=transition,
                       duck_bgm=bool(cfg.get("duck_bgm", True)),
                       loudnorm=bool(cfg.get("loudnorm", True)),
                       target_lufs=float(cfg.get("target_lufs", -15.0)),
                       film_finish=cfg.get("film_finish", True),
                       video_fade_out=video_fade_out,
                       output_fps=cfg.get("output_fps"))
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.m4a", "_dialogue.m4a", "_sfx.m4a"]
                + cleanup_extra + [f"_a{i:02d}.wav" for i in range(len(segments))])
    return out


