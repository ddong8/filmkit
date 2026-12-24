"""filmkit pipeline: lips 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import speaker_mask
from .. import video as vid
from .shots import run_graph
from pathlib import Path
from .common import log, MIN_BYTES
import tempfile


def _has_multitalk_multi_model(client) -> bool:
    """探测远端 ComfyUI 是否已安装 InfiniteTalk-Multi 权重（带异常容错）。"""
    target = graphs.INFINITETALK_MODELS["talk_multi"]
    try:
        info = client.object_info("MultiTalkModelLoader") or {}
        node_def = info.get("MultiTalkModelLoader") or info
        req = (node_def.get("input") or {}).get("required") or {}
        model_spec = req.get("model") or []
        choices = model_spec[0] if (isinstance(model_spec, list) and model_spec and isinstance(model_spec[0], list)) else []
        return any(Path(str(c)).name == target or str(c) == target for c in choices)
    except Exception:
        return False


def _extract_speaker_hint(shot: dict) -> str:
    from ..speech import resolve_speaker, split_dialogue_speaker

    dial = shot.get("dialogue")
    if isinstance(dial, list) and dial:
        dial = dial[0]
    speaker = dial.get("speaker") if isinstance(dial, dict) else ""
    if isinstance(dial, str):
        speaker, _ = split_dialogue_speaker(dial)
    return resolve_speaker(speaker or shot.get("speaker"), shot.get("cast"))

def _mux_video_audio(ffmpeg, video, audio_src, dest, ffprobe=None):
    """把 audio_src 的音轨接到 video 上(视频流 copy)。

    口型视频只有画面没有声音,但原 gen 镜有 H3 生成的环境音(战鼓/风声/布旗),
    不接回去这个说话镜会「哑」掉。

    ⚠️ 必须把环境音 **apad 补齐到视频时长**:audio 比 video 短时若直接 copy,
    产物就是「容器声称 video 长、音频数据只有 audio 长」的撒谎容器——下游
    concat_audio / amix 会被它的声称时长卡住,成片音轨被截断(对白后半句丢失)。
    """
    vduration = vid.probe_duration(video, ffmpeg, ffprobe)
    tmp = Path(dest).with_suffix(".tmp.mp4")
    vid.run([ffmpeg, "-y", "-i", str(video), "-i", str(audio_src),
             "-filter_complex",
             f"[1:a:0?]apad=whole_dur={vduration:.3f},atrim=0:{vduration:.3f}[a]",
             "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac",
             "-b:a", "192k", str(tmp)], cwd=str(Path(dest).parent))
    tmp.replace(dest)


def lips_shot(
    client, cfg, shot, index, gen, audio, dest, ffmpeg, ffprobe,
    *, speaker: str = "", speaker_look: str = "", first_frame_path: Path | None = None,
    lip_redrive_mode: str = "",
    mux_audio_src: Path | None = None,
    speaker_side: str = "",
):
    """对白镜头口型:gen 视频 + 该镜对白音频 -> 嘴型跟台词的视频(保留原运镜)。

    支持多引擎自动调度（lip_redrive_mode: auto | latentsync | musetalk | infinitetalk | off）：
    - 单人镜头或后期克隆配音重驱动：auto 优先探测远端 LatentSync 1.5/1.6（嘴部局部像素重绘，零头偏/零背景漂移）
      -> 其次 MuseTalk 1.5 -> 兜底 InfiniteTalk-Single；
    - 双人同框镜头指定 speaker_side=left/right 且使用 LatentSync/MuseTalk 时，自动裁剪说话人半区局部重驱并按内侧接缝羽化贴回原画面，另一侧静默听众 100% 像素无损；
    - 多人同框镜头且远端具备 InfiniteTalk-Multi 权重时，自动用空间掩码隔离非说话人口型；
    - mux_audio_src 默认复用 gen 原环境音，后期配音重驱动可显式传 dubbed_audio_path 直接无损封装克隆声。
    dest 已存在且完好时直接复用(对白音频变了会导致时长对不上,重跑前先删掉旧片)。
    """
    if dest.is_file() and vid.mp4_valid(dest, ffmpeg):
        log(f"shot{index:02d}: 口型片已存在,复用 {dest.name}")
        return vid.probe_duration(dest, ffmpeg, ffprobe)

    req_mode = (lip_redrive_mode or str(cfg.get("lip_redrive_mode") or "auto")).strip().lower()
    if req_mode in ("off", "none", "false", "0"):
        _mux_video_audio(ffmpeg, gen, mux_audio_src or gen, dest, ffprobe)
        cfg["_lip_engine_used"] = "off"
        return vid.probe_duration(dest, ffmpeg, ffprobe)

    eff_speaker_side = (speaker_side or str(shot.get("speaker_side") or "")).strip().lower()
    up_aud = client.upload(audio)

    multi_kwargs: dict = {}
    isolate_enabled = bool(cfg.get("multi_speaker_isolate", True)) and req_mode in ("auto", "infinitetalk")
    if isolate_enabled and eff_speaker_side not in ("left", "right"):
        sp_name = (speaker or _extract_speaker_hint(shot)).strip()
        sp_look = (speaker_look or (shot.get("speaker_look") or "")).strip()
        with tempfile.TemporaryDirectory(prefix="filmkit_mask_") as tmp_dir:
            tmp_root = Path(tmp_dir)
            frame_img = Path(first_frame_path) if (first_frame_path and Path(first_frame_path).is_file()) else None
            if frame_img is None:
                extracted = tmp_root / "frame0.png"
                try:
                    vid.run([ffmpeg, "-y", "-v", "error", "-i", str(gen), "-frames:v", "1", str(extracted)])
                    if extracted.is_file() and extracted.stat().st_size > 1024:
                        frame_img = extracted
                except Exception:
                    frame_img = None
            if frame_img is not None:
                aud_dur = max(1.0, vid.probe_duration(audio, ffmpeg, ffprobe))
                width = int(cfg.get("width", 832))
                height = int(cfg["height"])
                assets = speaker_mask.prepare_multi_speaker_assets(
                    frame_img,
                    aud_dur,
                    width,
                    height,
                    tmp_root,
                    f"shot{index:02d}",
                    speaker_name=sp_name,
                    speaker_look=sp_look,
                    manual_speaker_box=shot.get("speaker_box"),
                    manual_other_boxes=shot.get("other_boxes"),
                )
                if assets:
                    if _has_multitalk_multi_model(client):
                        up_sil = client.upload(assets["silence_wav"])
                        up_sp = client.upload(assets["speaker_mask"])
                        up_ot = client.upload(assets["others_mask"])
                        up_bg = client.upload(assets["bg_mask"])
                        multi_kwargs = {
                            "silent_audio_name": up_sil["name"],
                            "speaker_mask_name": up_sp["name"],
                            "others_mask_name": up_ot["name"],
                            "bg_mask_name": up_bg["name"],
                        }
                        det = assets["detection"]
                        log(
                            f"shot{index:02d}: 检测到多人同框 ({det['person_count']}人, 说话人: {sp_name or '主说话人'})，"
                            f"自动启用 InfiniteTalk-Multi 空间掩码隔离非说话人口型"
                        )
                    else:
                        log(
                            f"shot{index:02d}: 检测到多人同框，但远端缺少 {graphs.INFINITETALK_MODELS['talk_multi']}，"
                            f"降级单人通道（建议在算力模型包启用 infinitetalk）"
                        )

    if multi_kwargs:
        chosen_engine = "infinitetalk"
    elif req_mode in ("latentsync", "musetalk", "infinitetalk"):
        chosen_engine = req_mode
    else:
        chosen_engine = graphs.detect_available_lip_engine(client)

    crop_meta: dict | None = None
    crop_tmp: Path | None = None
    src_for_upload = Path(gen)
    if eff_speaker_side in ("left", "right") and chosen_engine in ("latentsync", "musetalk"):
        crop_tmp = dest.with_name(dest.stem + f"_{eff_speaker_side}_crop.mp4")
        try:
            crop_meta = vid.crop_speaker_region_for_lipsync(
                ffmpeg, ffprobe, gen, crop_tmp, speaker_side=eff_speaker_side,
                threads=int(cfg.get("encode_threads", 1)),
            )
            src_for_upload = crop_tmp
            log(f"shot{index:02d}: 双人同框局部口型隔离（speaker_side={eff_speaker_side}, crop={crop_meta['w']}x{crop_meta['h']}@x={crop_meta['x']}）")
        except Exception as e:
            log(f"shot{index:02d}: 局部裁剪降级全画幅驱动: {e}")
            crop_meta = None
            src_for_upload = Path(gen)

    up_gen = client.upload(src_for_upload)
    seed = int(shot.get("seed", 1000 + index))
    prefix = f"filmkit/{cfg['title']}_shot{index:02d}_lips"
    if chosen_engine == "latentsync":
        graph = graphs.latentsync_lips_graph(cfg, up_gen["name"], up_aud["name"], seed, prefix, cfg["fps"])
        mode_tag = "LatentSync 局部说话人像素重驱动" if crop_meta else "LatentSync 嘴部局部像素重驱动"
    elif chosen_engine == "musetalk":
        graph = graphs.musetalk_lips_graph(cfg, up_gen["name"], up_aud["name"], seed, prefix, cfg["fps"])
        mode_tag = "MuseTalk 1.5 局部说话人重驱动" if crop_meta else "MuseTalk 1.5 高速嘴部重驱动"
    else:
        graph, _ = graphs.infinitetalk_lips_graph(
            cfg, up_gen["name"], up_aud["name"], seed, prefix, cfg["fps"], **multi_kwargs,
        )
        mode_tag = "InfiniteTalk-Multi 多人隔离" if multi_kwargs else "InfiniteTalk-Single"

    cfg["_lip_engine_used"] = chosen_engine
    cfg["_lip_speaker_isolated"] = bool(crop_meta or multi_kwargs)
    log(f"shot{index:02d}: 口型中({mode_tag} V2V, 对白驱动嘴型, 保留运镜)…")
    raw = dest.with_name(dest.name + ".raw.mp4")
    comp_tmp = dest.with_name(dest.name + ".comp.mp4")
    try:
        run_graph(client, graph, raw, cfg.get("timeout_lips", 3600), f"shot{index:02d} 口型",
                  ffmpeg=ffmpeg)
        video_for_mux = raw
        if crop_meta is not None:
            vid.composite_lipsync_region(
                ffmpeg, gen, raw, comp_tmp, crop_meta,
                threads=int(cfg.get("encode_threads", 1)),
            )
            video_for_mux = comp_tmp
        _mux_video_audio(ffmpeg, video_for_mux, mux_audio_src or gen, dest, ffprobe)
    finally:
        raw.unlink(missing_ok=True)
        comp_tmp.unlink(missing_ok=True)
        if crop_tmp is not None:
            crop_tmp.unlink(missing_ok=True)
    return vid.probe_duration(dest, ffmpeg, ffprobe)


def redrive_dubbed_lips(
    client,
    video_path: Path,
    dubbed_audio_path: Path,
    out_path: Path,
    *,
    mode: str = "auto",
    fps: int = 24,
    width: int = 720,
    height: int = 1280,
    seed: int = 1001,
    speaker_side: str = "",
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    fail_open: bool = True,
) -> tuple[Path, dict]:
    """后期替换真实克隆配音（如 OmniVoice / CosyVoice）后的像素级嘴型重驱动钩子。

    与 lips_shot 的区别：最终直接把 dubbed_audio_path 无损封装进重驱动后的视频，
    让克隆音色与口型音素逐帧对齐；支持 speaker_side=left/right 双人同框局部隔绝重驱；
    当远端 ComfyUI 不可用且 fail_open=True 时安全回退不阻塞出片。
    """
    video_p = Path(video_path)
    audio_p = Path(dubbed_audio_path)
    out_p = Path(out_path)
    req_mode = (mode or "auto").strip().lower()
    if req_mode in ("off", "none", "false", "0"):
        return video_p, {"applied": False, "engine": "off", "reason": "disabled"}
    if not video_p.is_file() or not audio_p.is_file():
        return video_p, {"applied": False, "engine": req_mode, "reason": "missing_input"}
    if client is None:
        if fail_open:
            return video_p, {"applied": False, "engine": req_mode, "reason": "no_comfy_client"}
        raise RuntimeError("后期配音口型重驱动缺少 ComfyUI 客户端")

    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    cfg = {
        "title": out_p.stem,
        "fps": int(fps or 24),
        "width": int(width or 720),
        "height": int(height or 1280),
        "timeout_lips": 1800,
        "lip_redrive_mode": req_mode,
        "multi_speaker_isolate": False,
    }
    try:
        dur = lips_shot(
            client, cfg, {"seed": int(seed), "speaker_side": speaker_side}, 1, video_p, audio_p, out_p, ff, fp,
            lip_redrive_mode=req_mode,
            mux_audio_src=audio_p,
            speaker_side=speaker_side,
        )
        return out_p, {
            "applied": True,
            "engine": str(cfg.get("_lip_engine_used") or req_mode),
            "speaker_isolated": bool(cfg.get("_lip_speaker_isolated", False)),
            "duration": round(float(dur or 0.0), 3),
        }
    except Exception as exc:
        if fail_open:
            log(f"[lips-redrive] 口型重驱动失败，安全回退原片: {exc}")
            return video_p, {"applied": False, "engine": req_mode, "reason": f"error:{str(exc)[:140]}"}
        raise


