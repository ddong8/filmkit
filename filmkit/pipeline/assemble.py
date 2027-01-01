"""filmkit pipeline: assemble 段(从 make_film.py 拆出,行为不变)。
"""
from .. import video as vid
from . import direction, keyframes
from pathlib import Path
from .common import log, MIN_BYTES

def assemble(cfg, workdir, ffmpeg, ffprobe, segments, durations, subtitles,
             dialogue_track=None, subtitle_pauses=None, kept_shot_indices=None, *, dialogue_builder=None,
             staging_stem=None):
    """拼接 + 混音 + 烧字幕 + 可选商业追更片尾卡。segments 是相对 workdir 的路径。"""
    segments = list(segments)
    subtitle_stem = staging_stem or cfg["title"]
    durations = [float(d) for d in durations]
    raw_shots = direction.timeline_shots(cfg.get("shots") or [], len(segments), kept_shot_indices)
    cleanup_extra = []
    # 保留原始音轨来源与原长，供真语音 L-Cut 提前切画时延续说话人完整尾音
    audio_segments = list(segments)
    audio_durations = list(durations)
    for i, shot in enumerate(raw_shots):
        if not shot.get("keyframes"):
            continue
        source = workdir / segments[i]
        edited = keyframes.apply_keyframes(
            ffmpeg, ffprobe, source, workdir / f"_kf_{i:02d}.mp4", shot["keyframes"],
            crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"), threads=cfg.get("encode_threads", 1),
        )
        if edited != source:
            segments[i] = edited.name
            cleanup_extra.append(edited.name)

    # 1) 同场景跨镜统一光色调色（默认关闭，避免按第 1 镜把后续特写肤色拉灰；显式 scene_color_match=True 时启用）
    scene_cm_mode = cfg.get("scene_color_match", False)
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

    if cfg.get("true_lcut_enabled", True) and not (dialogue_track or dialogue_builder) and len(segments) >= 2:
        before_cuts = list(segments)
        edits = direction.cut_to_reactions(
            ffmpeg, ffprobe, workdir, raw_shots, segments, durations,
            direction.relative_subtitles(subtitles, durations), int(cfg.get("fps") or 24),
            int(cfg.get("crf", 18)), audio_segments=audio_segments, preset=str(cfg.get("preset", "medium")),
            threads=int(cfg.get("encode_threads", 1)),
        )
        if edits:
            cleanup_extra.extend(new for old, new in zip(before_cuts, segments) if old != new)
            log(f"  已在 {len(edits)} 处切入反应镜，保留说话人原声和字幕")

    export_profile = str(cfg.get("export_profile") or "standard").strip().lower()
    is_clean_film = export_profile == "clean_film"
    is_viral_skit = export_profile == "viral_skit"
    strip_speaker = bool(cfg.get("strip_speaker_prefix", is_clean_film or is_viral_skit))

    # 探测实际片源分辨率（例如已超分至 1080x1890 / 1080x1920），供片尾卡与 ASS PlayRes 严格对齐，杜绝 -c:v copy 异分辨率硬拼花屏
    out_w = int(cfg.get("width", 1080))
    out_h = int(cfg.get("height", 1920))
    out_fps = int(cfg.get("fps", 24))
    for seg_rel in segments:
        seg_p = Path(workdir) / seg_rel
        if seg_p.is_file():
            try:
                dw, dh = vid.probe_resolution(seg_p, ffmpeg, ffprobe)
                if dw > 0 and dh > 0:
                    out_w, out_h = int(dw), int(dh)
                dfps = vid._probe_video_fps(seg_p, ffmpeg, ffprobe)
                if dfps and dfps >= 5.0:
                    out_fps = max(1, int(round(dfps)))
                break
            except Exception:
                break

    # 商业漫剧片尾悬念追更卡（纯净电影版与爆梗段子版均禁用黑底追更尾卡，防止被误判为分集短剧）
    end_card_text = "" if (is_clean_film or is_viral_skit) else (cfg.get("end_card") or "").strip()
    end_card_dur = float(cfg.get("end_card_duration") or 2.4)
    end_card_start = None
    if end_card_text:
        end_card_start = sum(durations)
        vid.make_end_card(
            ffmpeg, workdir, "_endcard.mp4",
            width=out_w,
            height=out_h,
            fps=out_fps,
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
    default_tr = str(cfg.get("transition") or "cut").strip().lower()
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
            default_transition=default_tr,
            xfade_dur=float(cfg.get("transition_duration", 0.30)),
            crf=int(cfg.get("crf", 18)),
            preset=str(cfg.get("preset", "medium")),
            threads=int(cfg.get("encode_threads", 1)),
        )
        durations = adjusted_durs
        total = sum(durations)
    # 叠化已改变剪辑点。闪白、淡黑等单流效果要跟随新时间轴。
    transition = vid.build_transition_filter(
        durations, default_tr, float(cfg.get("transition_duration", 0.35)),
        shot_transitions=shot_transitions if has_custom_tr else None,
    )

    # 同一条最终时间轴驱动独立配音、字幕和气口。镜内语速保留原始口型时长。
    if dialogue_builder is not None:
        dialogue_track = dialogue_builder(xfade_overlaps[:len(raw_shots)])
    subtitles, subtitle_pauses = direction.retime_cues(subtitles, audio_durations, durations, subtitle_pauses)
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
    # 词级卡点高亮：仅爆梗轻综艺模式默认开启，影视剧默认关闭（可通过 subtitle_karaoke 显式覆盖）
    raw_karaoke = cfg.get("subtitle_karaoke")
    use_karaoke = (bool(raw_karaoke) if raw_karaoke is not None else is_viral_skit)
    if subtitles or title_banner or overlays or top_badge or outro_badge:
        if subtitles:
            srt_name = f"{subtitle_stem}.srt"
            vid.write_srt(workdir / srt_name, subtitles, strip_speaker=strip_speaker)
        if sub_preset and sub_preset != "classic_srt" and sub_preset in vid.SUBTITLE_PRESETS:
            ass_name = f"{subtitle_stem}.ass"
            vid.write_ass(
                workdir / ass_name,
                subtitles,
                width=out_w,
                height=out_h,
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
                "爆梗轻综艺版" if is_viral_skit
                else ("纯净电影版·去说话人前缀" if is_clean_film else "音频气口对齐+抖音安全区")
            )
            log(f"  字幕模板: ASS 动态花字 ({sub_preset}, {profile_tag}"
                + (" + 词级卡点高亮" if use_karaoke else "") + ")"
                + (f" + 顶部贴条「{top_badge}」" if top_badge else "")
                + (f" + 收尾闭环「{outro_badge_text}」" if outro_badge_text else "")
                + (f" + 片头卡「{title_banner}」" if title_banner else "")
                + (f" + 规则徽章 {len(overlays)} 处" if (overlays and not is_clean_film and not is_viral_skit) else ""))
        elif subtitles:
            subtitle_filter = vid.build_subtitle_filter(f"{subtitle_stem}.srt", style, cfg.get("fontsdir"))

    # 点状 SFX / 毫秒级 Foley 音效贴片轨:按每镜起始时间或精确镜内偏移排轨 (48kHz 真立体声)
    sfx_track = None
    sfx_items = []
    clock = 0.0
    _sfx_root = Path(workdir).resolve().parent.parent
    sfx_dir = (Path(workdir).resolve() / "_sfx") if _sfx_root == _sfx_root.parent else (_sfx_root / "assets" / "_sfx")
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
        sfx_track = vid.make_sfx_track(ffmpeg, workdir, sfx_items, "_sfx.wav", total=total)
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
    # 先决定是否生成独立连续 Room Tone 轨，避免 concat_audio 与 finalize 双层叠加底噪（默认 none 保留原生现场声，绝不偷偷灌粉噪）
    room_tone_setting = str(cfg.get("room_tone", "none") or "none").strip()
    explicit_room_tone_off = room_tone_setting.lower() in ("none", "off", "false", "0")
    will_build_room_tone = mode in ("mix", "native") and bool(room_tone_setting) and not explicit_room_tone_off
    native = None
    if mode in ("mix", "native"):
        native = vid.concat_audio(
            ffmpeg, workdir, segments, raw_vid_durations, "_cat_audio.wav", ffprobe,
            room_tone=bool(cfg.get("natural_audio_glue", False)) and not will_build_room_tone and not explicit_room_tone_off,
            jcut_sec=jcut_sec,
            lcut_sec=lcut_sec,
            shot_audio_bridges=shot_audio_bridges if any(shot_audio_bridges) else None,
            lip_sync_flags=lip_sync_flags,
            audio_segments=audio_segments,
            audio_durations=audio_durations,
            cut_overlaps=xfade_overlaps,
            normalize_shots=bool(cfg.get("shot_loudness_match", True)),
            shot_gains=[s.get("audio_gain") for s in raw_shots],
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
            if bool(cfg.get("cinema_audio_polish", False)) and os.environ.get("FILMKIT_CINEMA_AUDIO_POLISH", "1") not in ("0", "false", "off"):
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
                eligible_flags = [
                    i < len(raw_shots) and audio_post.should_run_neural_foley_for_shot(sh)
                    for i, sh in enumerate(shot_dicts)
                ]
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
                    from itertools import accumulate

                    nf_parts = []
                    for seg_i, dur_i, sh_i, want_nf in zip(segments, raw_vid_durations, shot_dicts, eligible_flags):
                        if not want_nf:
                            nf_parts.append(None)
                            continue
                        fp_txt = str(sh_i.get("sound") or sh_i.get("prompt") or "realistic cinema environmental foley").strip()[:220]
                        shot_no = sh_i["idx"]
                        raw_f = workdir / "_neural_foley" / f"shot_{shot_no:02d}_{_fb}.m4a"
                        try:
                            res_f = audio_post.cached_foley_clip(
                                _fc, _fb, ffmpeg, workdir / seg_i, fp_txt, raw_f,
                                duration=float(dur_i), seed=100 + (shot_no - 1) * 17, prefix=f"studio_s{shot_no:02d}_foley",
                            )
                        except Exception as exc:
                            log(f"  帧级神经拟音 ({_fb}) 镜头 {shot_no} 失败并跳过: {exc}")
                            res_f = None
                        nf_parts.append(res_f)
                    generated_cnt = sum(bool(p) for p in nf_parts)
                    if generated_cnt:
                        starts = list(accumulate(durations, initial=0.0))[:-1]
                        nf_cat = audio_post.align_foley_clips(
                            ffmpeg, nf_parts, starts, raw_vid_durations, total, workdir / "_neural_foley_full.wav",
                        )
                        nf_mixed = workdir / "_cat_audio_nf.wav"
                        audio_post.mix_foley_under_dialogue(ffmpeg, workdir / native, nf_cat, nf_mixed, foley_volume=0.30)
                        cleanup_extra.append(nf_cat.name)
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
        trimmed_bgm = workdir / "_bgm_trim.wav"
        vid.run([ffmpeg, "-y", "-v", "error", "-ss", f"{bgm_start:.2f}", "-i", str(bgm),
                 "-t", f"{total + 4.0:.2f}", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(trimmed_bgm)])
        bgm = str(trimmed_bgm)
        cleanup_extra.append("_bgm_trim.wav")

    bgm_emotion_filter = None
    if bgm and bool(cfg.get("bgm_emotion_curve", False)):
        bgm_emotion_filter = vid.build_emotion_bgm_filter(durations, shot_emotions, auto_arc=True)
        if bgm_emotion_filter:
            log("  BGM 动态情绪包络: 已启用（随剧情铺垫/留白/反转自动起伏 + 对白自动闪避）")

    # 同场景连续环境底噪（Room Tone）：默认 none 保留原生现场声，显式配置时贯穿同场景多镜
    room_tone_track = None
    room_tone_setting = str(cfg.get("room_tone", "none") or "none").strip()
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
            rt_name = "_room_tone.wav"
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

    out_name = f"{staging_stem}.mp4" if staging_stem else f"{cfg['title']}_final.mp4"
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
                       film_finish=cfg.get("film_finish", False),
                       film_mastering=cfg.get("film_mastering"),
                       video_fade_out=video_fade_out,
                       output_fps=cfg.get("output_fps"),
                       bgm_emotion_filter=bgm_emotion_filter,
                       bgm_vocal_pocket=bool(cfg.get("bgm_vocal_pocket", True)),
                       suppress_native_speech=bool(cfg.get("suppress_native_speech", False)),
                       room_tone_audio=room_tone_track,
                       room_tone_volume=float(cfg.get("room_tone_volume", 0.06) or 0.06),
                       # 每集画面右上角常驻 AI 生成标识（默认开启；yaml ai_label: false / ai_label_text 可改）
                       ai_label=vid.resolve_ai_label_config(cfg.get("ai_label"), text=cfg.get("ai_label_text")))
    vid.cleanup(workdir, ["_list.txt", "_alist.txt", "_cat.mp4", "_cat_audio.wav", "_cat_audio.m4a",
                          "_dialogue.wav", "_dialogue.m4a", "_sfx.wav", "_sfx.m4a"]
                + cleanup_extra + [f"_a{i:02d}.wav" for i in range(len(segments))])
    return out


