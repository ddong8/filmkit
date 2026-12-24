"""filmkit pipeline: assemble 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from .direction import reaction_shift
from pathlib import Path
from .common import log, MIN_BYTES

def assemble(cfg, workdir, ffmpeg, ffprobe, segments, durations, subtitles,
             dialogue_track=None, subtitle_pauses=None, kept_shot_indices=None):
    """拼接 + 混音 + 烧字幕 + 可选商业追更片尾卡。segments 是相对 workdir 的路径。"""
    segments = list(segments)
    durations = [float(d) for d in durations]
    all_raw_shots = cfg.get("shots") or []
    # 按 kept_shot_indices（1-based 镜号）对齐每个保留镜头的原始元数据，消除跳镜/失败镜导致的下标错位
    if kept_shot_indices and len(kept_shot_indices) == len(segments):
        raw_shots = [
            all_raw_shots[idx - 1] if (1 <= int(idx) <= len(all_raw_shots) and isinstance(all_raw_shots[idx - 1], dict)) else {}
            for idx in kept_shot_indices
        ]
    else:
        raw_shots = all_raw_shots
    cleanup_extra = []
    # 保留原始音轨来源与原长，供真语音 L-Cut 提前切画时延续说话人完整尾音
    audio_segments = list(segments)
    audio_durations = list(durations)

    # 1) 同场景跨镜统一光色调色（消除相邻镜头白平衡一冷一暖、曝光一明一暗的拼盘感）
    scene_cm_mode = cfg.get("scene_color_match", True)
    if scene_cm_mode and len(segments) >= 2:
        cm_count = 0
        anchor_seg = segments[0]
        anchor_scene = str((raw_shots[0] if raw_shots and isinstance(raw_shots[0], dict) else {}).get("scene_id") or "").strip()
        for i in range(1, len(segments)):
            sh = raw_shots[i] if (i < len(raw_shots) and isinstance(raw_shots[i], dict)) else {}
            cur_scene = str(sh.get("scene_id") or "").strip()
            same_group = (
                str(scene_cm_mode).strip().lower() == "all"
                or bool(sh.get("link_prev"))
                or (bool(cur_scene) and cur_scene == anchor_scene)
            )
            if not same_group:
                anchor_seg = segments[i]
                anchor_scene = cur_scene
                continue
            cm_name = f"_cm_{i:02d}.mp4"
            matched_p, applied = vid.match_scene_color_anchor(
                ffmpeg, workdir / anchor_seg, workdir / segments[i], workdir / cm_name,
                ffprobe=ffprobe, strength=float(cfg.get("scene_color_match_strength", 0.45)),
                crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                threads=int(cfg.get("encode_threads", 1)),
            )
            if applied and matched_p.is_file():
                segments[i] = cm_name
                cleanup_extra.append(cm_name)
                cm_count += 1
        if cm_count:
            log(f"  同场景跨镜光色统一调色: 已自动对齐 {cm_count} 镜曝光与色温")

    # 2) 真语音 L-Cut：说话镜切入静默反应镜时，提前 0.35–0.55s 切画面而让原声尾句自然说完在对方反应脸上
    if bool(cfg.get("true_lcut_enabled", True)) and not dialogue_track and len(segments) >= 2:
        lcut_shifts = [0.0] * len(segments)
        lcut_applied = 0
        for i in range(len(segments) - 1):
            sh_cur = raw_shots[i] if (i < len(raw_shots) and isinstance(raw_shots[i], dict)) else {}
            sh_nxt = raw_shots[i + 1] if (i + 1 < len(raw_shots) and isinstance(raw_shots[i + 1], dict)) else {}
            cur_spoken = bool((sh_cur.get("dialogue") or "").strip()) or bool(sh_cur.get("lip_sync"))
            nxt_silent_reaction = (not (sh_nxt.get("dialogue") or "").strip()) and (sh_nxt.get("lip_sync") is False)
            if kept_shot_indices and len(kept_shot_indices) == len(segments) and int(kept_shot_indices[i+1]) != int(kept_shot_indices[i]) + 1:
                continue  # 跳镜前后并非原定对手戏
            if cur_spoken and nxt_silent_reaction and durations[i] >= 2.4 and durations[i + 1] >= 1.8:
                start = sum(audio_durations[:i])
                end = max((b - start for a, b, _ in subtitles or [] if start <= a < start + durations[i]), default=None)
                shift = reaction_shift(sh_cur, sh_nxt, durations[i], durations[i + 1], end, float(cfg.get("fps") or 24))
                if shift >= 0.22 and vid.has_audio(workdir / audio_segments[i], ffmpeg, ffprobe):
                    lc_name = f"_lcutv_{i:02d}.mp4"
                    new_v_dur = durations[i] - shift
                    vid.trim_clip_video_end(
                        ffmpeg, workdir / segments[i], workdir / lc_name, new_v_dur,
                        crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                        threads=int(cfg.get("encode_threads", 1)),
                    )
                    segments[i] = lc_name
                    durations[i] = float(vid.probe_duration(workdir / lc_name, ffmpeg, ffprobe) or new_v_dur)
                    cleanup_extra.append(lc_name)
                    lcut_shifts[i + 1] = audio_durations[i] - durations[i]
                    lcut_applied += 1
        if lcut_applied and subtitles:
            # 后续分镜的字幕起止时间同步前移累计 shift，说话镜自身字幕留在原语音时刻
            orig_starts = []
            c0 = 0.0
            for od in audio_durations:
                orig_starts.append(c0)
                c0 += od
            cum = 0.0
            cum_shifts = []
            for sh_v in lcut_shifts:
                cum += sh_v
                cum_shifts.append(cum)
            new_subs = []
            for st_s, ed_s, txt in subtitles:
                idx_s = 0
                for j, o_st in enumerate(orig_starts):
                    if st_s >= o_st - 0.05:
                        idx_s = j
                dt = cum_shifts[min(idx_s, len(cum_shifts) - 1)]
                new_subs.append((max(0.0, st_s - dt), max(0.1, ed_s - dt), txt))
            subtitles = new_subs
        if lcut_applied:
            log(f"  电影级真 L-Cut: 已在 {lcut_applied} 处说话镜->反应镜切点启用声画错位延尾")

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
        audio_segments.append("_endcard.mp4")
        audio_durations.append(end_card_dur)
        cleanup_extra.append("_endcard.mp4")
        log(f"  片尾悬念追更卡: 已生成 ({end_card_dur:.1f}s)")

    total = sum(durations)
    style = cfg.get("subtitle_style") or (
        f"FontName={vid.default_font()},FontSize=24,PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&HDD000000,BorderStyle=1,Outline=2,Shadow=1,Alignment=2,MarginV=45")

    # 收集逐镜顶部安全区规则/高能徽章贴片 (overlay_text)：默认关闭，遵循单一对白字幕规则，仅在 show_overlays=True 时启用
    show_extra_overlays = bool(cfg.get("show_overlays", False))
    overlays = []
    if show_extra_overlays:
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
    # 词级卡点高亮：非纯净电影模式默认开启（可通过 subtitle_karaoke 显式开关覆盖）
    raw_karaoke = cfg.get("subtitle_karaoke")
    use_karaoke = (bool(raw_karaoke) if raw_karaoke is not None else (not is_clean_film))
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
                karaoke=use_karaoke,
            )
            subtitle_filter = vid.build_ass_filter(ass_name, cfg.get("fontsdir"))
            profile_tag = (
                "爆梗轻综艺版·顶部贴条+完整闭环" if is_viral_skit
                else ("纯净电影版·去说话人前缀" if is_clean_film else "音频气口对齐+抖音安全区")
            )
            log(f"  字幕模板: ASS 动态花字 ({sub_preset}, {profile_tag}"
                + (" + 词级卡点高亮" if use_karaoke else "") + ")"
                + (f" + 顶部贴条「{top_badge}」" if top_badge else "")
                + (f" + 收尾闭环「{outro_badge_text}」" if outro_badge_text else "")
                + (f" + 片头卡「{title_banner}」" if title_banner else "")
                + (f" + 规则徽章 {len(overlays)} 处" if (overlays and not is_clean_film and not is_viral_skit) else ""))
        elif subtitles:
            subtitle_filter = vid.build_subtitle_filter(f"{cfg['title']}.srt", style, cfg.get("fontsdir"))

    # 转场:支持逐镜指定 (cut / flash / whip_flash / fade / dip_black 及真叠化 dissolve/smoothleft/fadeblack)
    shot_transitions = []
    for i in range(len(durations)):
        if end_card_text and i == len(durations) - 1:
            shot_transitions.append("cut")
        elif i < len(raw_shots) and isinstance(raw_shots[i], dict):
            shot_transitions.append(raw_shots[i].get("transition"))
        else:
            shot_transitions.append(None)
    has_custom_tr = any(shot_transitions)
    default_tr = str(cfg.get("transition") or "fade").strip().lower()
    use_xfade = (
        len(segments) >= 2
        and (
            default_tr in vid.XFADE_TRANSITIONS
            or any(str(t or "").strip().lower() in vid.XFADE_TRANSITIONS for t in shot_transitions)
        )
    )
    xfade_overlaps = [0.0] * len(durations)
    raw_vid_durations = list(durations)
    if use_xfade:
        log(f"拼接 {len(segments)} 镜({total:.1f}s，启用 FFmpeg xfade 真叠化转场)…")
        _, adjusted_durs, xfade_overlaps = vid.concat_video_xfade(
            ffmpeg, workdir, segments, durations, "_cat.mp4",
            shot_transitions=shot_transitions if has_custom_tr else None,
            default_transition=default_tr if default_tr in vid.XFADE_TRANSITIONS else "dissolve",
            xfade_dur=float(cfg.get("transition_duration", 0.30)),
            crf=int(cfg.get("crf", 18)),
            preset=str(cfg.get("preset", "medium")),
            threads=int(cfg.get("encode_threads", 1)),
        )
        # xfade 重叠使后续时间轴整体前移，同步修正 durations 与字幕起止点确保音画字幕绝对零漂移
        cum_shift = 0.0
        old_starts = []
        c0 = 0.0
        for d in durations:
            old_starts.append(c0)
            c0 += float(d)
        shift_by_shot = []
        for ov in xfade_overlaps:
            cum_shift += float(ov)
            shift_by_shot.append(cum_shift)
        if subtitles and cum_shift > 0.01:
            shifted_subs = []
            for st_s, ed_s, txt in subtitles:
                # 定位该条字幕归属的分镜索引
                idx_s = 0
                for j, o_st in enumerate(old_starts):
                    if st_s >= o_st - 0.05:
                        idx_s = j
                sh = shift_by_shot[min(idx_s, len(shift_by_shot) - 1)]
                shifted_subs.append((max(0.0, st_s - sh), max(0.1, ed_s - sh), txt))
            subtitles = shifted_subs
            if subtitle_pauses and len(subtitle_pauses) == len(subtitles):
                new_pauses = []
                for p_list, (st_s, _, _) in zip(subtitle_pauses, subtitles):
                    idx_s = 0
                    for j, o_st in enumerate(old_starts):
                        if st_s >= o_st - 0.05:
                            idx_s = j
                    sh = shift_by_shot[min(idx_s, len(shift_by_shot) - 1)]
                    new_pauses.append([max(0.0, float(pt) - sh) for pt in (p_list or [])])
                subtitle_pauses = new_pauses
            if overlays:
                shifted_ov = []
                for ov_s, ov_e, ov_t in overlays:
                    idx_s = 0
                    for j, o_st in enumerate(old_starts):
                        if ov_s >= o_st - 0.05:
                            idx_s = j
                    sh = shift_by_shot[min(idx_s, len(shift_by_shot) - 1)]
                    shifted_ov.append((max(0.0, ov_s - sh), max(0.2, ov_e - sh), ov_t))
                overlays = shifted_ov
            new_total_preview = sum(adjusted_durs)
            if outro_badge_text and new_total_preview >= 3.0:
                outro_badge = (max(0.0, new_total_preview - 2.3), max(0.4, new_total_preview - 0.1), outro_badge_text)
            if subtitle_filter:
                if sub_preset and sub_preset != "classic_srt" and sub_preset in vid.SUBTITLE_PRESETS:
                    ass_name = f"{cfg['title']}.ass"
                    vid.write_ass(
                        workdir / ass_name, subtitles,
                        width=int(cfg.get("width", 1080)), height=int(cfg.get("height", 1920)),
                        preset=sub_preset, title_banner=title_banner,
                        split_sentences=bool(cfg.get("subtitle_split", True)),
                        highlight_keywords=[] if is_clean_film else cfg.get("highlight_keywords"),
                        subtitle_pauses=subtitle_pauses,
                        overlays=[] if (is_clean_film or is_viral_skit) else overlays,
                        strip_speaker=strip_speaker,
                        top_badge=top_badge or None,
                        top_badge_dur=float(cfg.get("top_badge_dur") or 6.0),
                        outro_badge=outro_badge,
                        karaoke=use_karaoke,
                    )
                else:
                    vid.write_srt(workdir / f"{cfg['title']}.srt", subtitles, strip_speaker=strip_speaker)
        durations = adjusted_durs
        total = sum(durations)
        transition = None
    else:
        transition = vid.build_transition_filter(
            durations,
            cfg.get("transition", "fade"),
            float(cfg.get("transition_duration", 0.35)),
            shot_transitions=shot_transitions if has_custom_tr else None,
        )
        if transition:
            tr_desc = "逐镜定制(硬切/闪白/淡化)" if has_custom_tr else f"{cfg.get('transition')} {cfg.get('transition_duration', 0.35)}s"
            log(f"  转场:{tr_desc}")

    # 点状 SFX / 毫秒级 Foley 音效贴片轨:按每镜起始时间或精确镜内偏移排轨 (48kHz 真立体声)
    sfx_track = None
    sfx_items = []
    clock = 0.0
    sfx_dir = Path(workdir).resolve().parent.parent / "assets" / "_sfx"
    for i, d in enumerate(durations):
        if i < len(raw_shots) and isinstance(raw_shots[i], dict):
            sh_i = raw_shots[i]
            s_sfx = sh_i.get("sfx")
            if s_sfx:
                from .. import sfx as sfx_mod
                names = [x.strip() for x in s_sfx.split(",") if x.strip()] if isinstance(s_sfx, str) else list(s_sfx)
                vol = float(sh_i.get("sfx_volume", 0.85))
                for nm in names:
                    p = sfx_mod.ensure_sfx(ffmpeg, str(nm), sfx_dir)
                    if p:
                        sfx_items.append((clock, p, vol))
            for fc in (sh_i.get("foley_cues") or []):
                if not isinstance(fc, dict):
                    continue
                from .. import sfx as sfx_mod
                c_file = str(fc.get("file") or "").strip()
                c_name = str(fc.get("type") or fc.get("name") or "").strip()
                p = Path(c_file) if (c_file and Path(c_file).is_file()) else (sfx_mod.ensure_sfx(ffmpeg, c_name, sfx_dir) if c_name else None)
                if not p or not p.is_file():
                    continue
                if fc.get("at_sec") is not None:
                    local_t = max(0.0, min(max(0.0, d - 0.05), float(fc["at_sec"])))
                else:
                    local_t = round(d * max(0.0, min(0.98, float(fc.get("at", 0.5)))), 3)
                sfx_items.append((round(clock + local_t, 3), p, float(fc.get("gain", 0.85))))
        clock += d
    if end_card_start is not None:
        from .. import sfx as sfx_mod
        p_slam = sfx_mod.ensure_sfx(ffmpeg, "end_slam", sfx_dir)
        if p_slam:
            sfx_items.append((max(0.0, total - end_card_dur), p_slam, 0.92))
    if sfx_items:
        sfx_track = vid.make_sfx_track(ffmpeg, workdir, sfx_items, "_sfx.m4a", total=total)
        log(f"  点状 SFX 音效: 已精准排轨 {len(sfx_items)} 处")

    if not use_xfade:
        log(f"拼接 {len(segments)} 镜({total:.1f}s)…")
        vid.concat_video(ffmpeg, workdir, segments, "_cat.mp4")

    # 收集逐镜 J/L-Cut 声画桥接与情绪曲线配置
    jcut_sec = float(cfg.get("audio_jcut_sec", 0.0) or 0.0)
    lcut_sec = float(cfg.get("audio_lcut_sec", 0.0) or 0.0)
    shot_audio_bridges = []
    lip_sync_flags = []
    shot_emotions = []
    for i in range(len(durations)):
        sh = raw_shots[i] if (i < len(raw_shots) and isinstance(raw_shots[i], dict)) else {}
        shot_audio_bridges.append(sh.get("audio_bridge") or "")
        # 默认保留口型保护（True）；仅明确 lip_sync=False 且非强口型对白镜允许真实前导
        lip_sync_flags.append(bool(sh.get("lip_sync", True)))
        shot_emotions.append(sh.get("emotion") or "")

    mode = cfg.get("audio_mode", "mix")
    # 先决定是否生成独立连续 Room Tone 轨，避免 concat_audio 与 finalize 双层叠加底噪
    room_tone_setting = str(cfg.get("room_tone", "auto") or "none").strip()
    will_build_room_tone = mode in ("mix", "native") and room_tone_setting.lower() not in ("none", "off", "false", "0", "")
    native = None
    if mode in ("mix", "native"):
        native = vid.concat_audio(
            ffmpeg, workdir, segments, raw_vid_durations, "_cat_audio.wav", ffprobe,
            room_tone=bool(cfg.get("natural_audio_glue", False)) and not will_build_room_tone,
            jcut_sec=jcut_sec,
            lcut_sec=lcut_sec,
            shot_audio_bridges=shot_audio_bridges if any(shot_audio_bridges) else None,
            lip_sync_flags=lip_sync_flags,
            audio_segments=audio_segments,
            audio_durations=audio_durations,
            cut_overlaps=xfade_overlaps,
            normalize_shots=bool(cfg.get("shot_loudness_match", True)),
        )
        if native:
            glue_notes = []
            if cfg.get("natural_audio_glue"):
                glue_notes.append("连贯片场底噪")
            if jcut_sec > 0.05 or lcut_sec > 0.05 or any(shot_audio_bridges):
                glue_notes.append(f"J/L-Cut声画桥接({jcut_sec:.2f}s/{lcut_sec:.2f}s)")
            log("  原生音效已提取" + (f"（{' + '.join(glue_notes)}）" if glue_notes else ""))
            # 电影级对白母带精修（与 CLI 对齐：远端 GPU ClearerVoice+NovaSR 48K > 本机 ClearerVoice > Demucs > 零依赖 FFmpeg ADR）
            import os
            from . import audio_post
            if bool(cfg.get("cinema_audio_polish", True)) and os.environ.get("FILMKIT_CINEMA_AUDIO_POLISH", "1") not in ("0", "false", "off"):
                ctrl_u = str(cfg.get("control_url") or os.environ.get("FILMKIT_CONTROL_URL") or "").strip()
                ctrl_t = str(cfg.get("control_token") or os.environ.get("FILMKIT_CONTROL_TOKEN") or "").strip()
                adr_out = workdir / "_cat_audio_adr.wav"
                ap_res = audio_post.polish_cinema_dialogue_audio(
                    ffmpeg, workdir / native, adr_out, control_url=ctrl_u, control_token=ctrl_t,
                )
                if ap_res.get("applied") and adr_out.is_file():
                    native = adr_out.name
                    cleanup_extra.append(adr_out.name)
                    log(f"  电影对白母带精修 (ADR): 已完成 ({ap_res.get('method')})")
            # 帧级画面驱动神经拟音（仅在显式接入活跃 ComfyUI 地址、装有 MMAudio/Foley 节点且存在无对白动作镜时启用）
            comfy_u = str(cfg.get("comfy_url") or "").strip()
            if comfy_u and bool(cfg.get("neural_foley", True)) and os.environ.get("FILMKIT_NEURAL_FOLEY", "1") not in ("0", "false", "off"):
                shot_dicts = [
                    (raw_shots[si] if (si < len(raw_shots) and isinstance(raw_shots[si], dict)) else {})
                    for si in range(len(segments))
                ]
                eligible_flags = [audio_post.should_run_neural_foley_for_shot(sh) for sh in shot_dicts]
                if not any(eligible_flags):
                    log("  帧级神经拟音: 自动跳过（全部镜头含原生对白，已屏蔽 MMAudio 防外语乱语）")
                    _fc, _fb = None, None
                else:
                    try:
                        from ..comfy import ComfyClient
                        _fc = ComfyClient(comfy_u, timeout=90)
                        _fb = audio_post.resolve_foley_backend(_fc)
                    except Exception:
                        _fc, _fb = None, None
                if _fc and _fb:
                    nf_smooth: list[Path] = []
                    generated_cnt = 0
                    for si, (seg_i, dur_i, sh_i, want_nf) in enumerate(zip(segments, audio_durations, shot_dicts, eligible_flags)):
                        dur_f = max(0.2, float(dur_i))
                        sm_f = workdir / f"_nf_sm_{si:02d}.wav"
                        if not want_nf:
                            vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{dur_f:.3f}", "-c:a", "pcm_s16le", str(sm_f)])
                            nf_smooth.append(sm_f)
                            cleanup_extra.append(sm_f.name)
                            continue
                        fp_txt = str(sh_i.get("sound") or sh_i.get("prompt") or "realistic cinema environmental foley").strip()[:220]
                        raw_f = workdir / f"_nf_raw_{si:02d}_{_fb}.m4a"
                        try:
                            res_f = audio_post.generate_neural_foley_clip(
                                _fc, ffmpeg, workdir / seg_i, fp_txt, raw_f,
                                duration=float(dur_i), seed=100 + si * 17, prefix=f"studio_s{si + 1:02d}_foley",
                            )
                        except Exception as exc:
                            log(f"  帧级神经拟音 ({_fb}) 镜头 {si + 1} 失败并跳过: {exc}")
                            res_f = None
                        if not res_f:
                            nf_smooth = []
                            break
                        fo_st = max(0.0, dur_f - 0.030)
                        af_sm = f"apad=whole_dur={dur_f:.3f},atrim=0:{dur_f:.3f},afade=t=in:st=0:d=0.030,afade=t=out:st={fo_st:.3f}:d=0.030"
                        vid.run([ffmpeg, "-y", "-v", "error", "-i", str(raw_f), "-af", af_sm, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(sm_f)])
                        nf_smooth.append(sm_f)
                        generated_cnt += 1
                        cleanup_extra += [raw_f.name, sm_f.name]
                    if generated_cnt > 0 and len(nf_smooth) == len(segments):
                        nf_list = workdir / "_nf_concat.txt"
                        nf_list.write_text("\n".join(f"file '{p.resolve()}'" for p in nf_smooth), encoding="utf-8")
                        nf_cat = workdir / "_neural_foley_full.m4a"
                        vid.run([ffmpeg, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(nf_list), "-c:a", "aac", "-b:a", "192k", str(nf_cat)])
                        nf_mixed = workdir / "_cat_audio_nf.m4a"
                        audio_post.mix_foley_under_dialogue(ffmpeg, workdir / native, nf_cat, nf_mixed, foley_volume=0.30)
                        cleanup_extra += [nf_list.name, nf_cat.name]
                        if nf_mixed.is_file() and nf_mixed.stat().st_size > 4096:
                            native = nf_mixed.name
                            cleanup_extra.append(nf_mixed.name)
                            log(f"  帧级神经拟音 ({_fb}): 已为 {generated_cnt}/{len(segments)} 场无对白镜完成侧链混音")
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

    bgm_emotion_filter = None
    if bgm and bool(cfg.get("bgm_emotion_curve", True)):
        bgm_emotion_filter = vid.build_emotion_bgm_filter(durations, shot_emotions, auto_arc=True)
        if bgm_emotion_filter:
            log("  BGM 动态情绪包络: 已启用（随剧情铺垫/留白/反转自动起伏 + 对白自动闪避）")

    # 同场景连续环境底噪（Room Tone）：贯穿同场景多镜不断开，抹平剪辑切缝
    room_tone_track = None
    room_tone_setting = str(cfg.get("room_tone", "auto") or "none").strip()
    if mode in ("mix", "native") and room_tone_setting.lower() not in ("none", "off", "false", "0", ""):
        from filmkit import sfx as sfx_mod
        base_rt = sfx_mod.infer_room_tone_for_episode(
            raw_shots, preset=str(cfg.get("preset_key") or ""), explicit_tone=room_tone_setting,
        )
        if base_rt:
            rt_segments: list[tuple[float, str]] = []
            for i, d in enumerate(durations):
                sh = raw_shots[i] if (i < len(raw_shots) and isinstance(raw_shots[i], dict)) else {}
                sh_rt = sfx_mod.infer_room_tone_for_episode([sh], explicit_tone=str(sh.get("room_tone") or "auto")) if sh.get("voice_space") else base_rt
                rt_segments.append((float(d), sh_rt or base_rt))
            rt_name = "_room_tone.m4a"
            try:
                sfx_mod.build_continuous_room_tone(
                    ffmpeg, workdir / rt_name, tone=base_rt, total_sec=total,
                    scene_segments=rt_segments if len(rt_segments) > 1 else None,
                )
                room_tone_track = rt_name
                cleanup_extra.append(rt_name)
                log(f"  同场景连续底噪 Room Tone: 已铺设 ({base_rt}, 跨镜零断层)")
            except Exception as e:
                log(f"  ! 连续底噪生成跳过: {e}")

    out_name = f"{cfg['title']}_final.mp4"
    # 有对白时把原生音效压低(给人声让位);没对白时原生音效就是主音,保持原声。
    native_volume = cfg.get("native_volume", 0.6) if dialogue_track else 1.0
    if "video_fade_out" in cfg:
        video_fade_out = float(cfg.get("video_fade_out") or 0.0)
        audio_fade_out = float(cfg.get("fade_out", 2.5) or 2.5)
    elif is_clean_film or cfg.get("ending_style"):
        video_fade_out, audio_fade_out, _ = vid.resolve_ending_fade(
            str(cfg.get("ending_style") or "auto"),
            shot_emotions,
            default_video_fade=(0.6 if is_clean_film else 0.0),
            default_audio_fade=float(cfg.get("fade_out", 2.5) or 2.5),
        )
    else:
        video_fade_out = 0.0
        audio_fade_out = float(cfg.get("fade_out", 2.5) or 2.5)
    out = vid.finalize(ffmpeg, workdir, "_cat.mp4", out_name,
                       subtitle_filter=subtitle_filter, native_audio=native, bgm=bgm,
                       dialogue_audio=dialogue_track,
                       sfx_audio=sfx_track,
                       bgm_volume=cfg.get("bgm_volume", 0.35),
                       native_volume=native_volume,
                       fade_out=audio_fade_out,
                       total=total, crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"),
                       threads=int(cfg.get("encode_threads", 1)),
                       transition_filter=transition,
                       duck_bgm=bool(cfg.get("duck_bgm", True)),
                       loudnorm=bool(cfg.get("loudnorm", True)),
                       target_lufs=float(cfg.get("target_lufs", -15.0)),
                       film_finish=cfg.get("film_finish", True),
                       film_mastering=cfg.get("film_mastering"),
                       video_fade_out=video_fade_out,
                       output_fps=cfg.get("output_fps"),
                       bgm_emotion_filter=bgm_emotion_filter,
                       bgm_vocal_pocket=bool(cfg.get("bgm_vocal_pocket", True)),
                       suppress_native_speech=bool(cfg.get("suppress_native_speech", False)),
                       room_tone_audio=room_tone_track,
                       room_tone_volume=float(cfg.get("room_tone_volume", 0.06) or 0.06))
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.m4a", "_dialogue.m4a", "_sfx.m4a"]
                + cleanup_extra + [f"_a{i:02d}.wav" for i in range(len(segments))])
    return out


