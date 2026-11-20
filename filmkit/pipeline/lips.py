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
    dial = shot.get("dialogue")
    if isinstance(dial, list) and dial:
        dial = dial[0]
    if isinstance(dial, dict):
        return (dial.get("speaker") or "").strip()
    if isinstance(dial, str):
        for sep in ("：", ":"):
            if sep in dial:
                return dial.split(sep, 1)[0].strip()
    return (shot.get("speaker") or "").strip()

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
):
    """对白镜头口型:gen 视频 + 该镜对白音频 -> 嘴型跟台词的视频(保留原运镜)。

    支持多人同框说话人隔离:
    - 当画面存在 >= 2 名可见人物且远端具备 InfiniteTalk-Multi 权重时，
      自动用 Gemini Vision 识别说话人与其余人物，生成空间掩码 + 等长纯静音 audio_2，
      切换 InfiniteTalk-Multi 仅驱动说话人张嘴、保持其他角色自然闭嘴。
    - 单人镜头直接走 InfiniteTalk-Single 高速通道。
    dest 已存在且完好时直接复用(对白音频变了会导致时长对不上,重跑前先删掉旧片)。
    """
    if dest.is_file() and vid.mp4_valid(dest, ffmpeg):
        log(f"shot{index:02d}: 口型片已存在,复用 {dest.name}")
        return vid.probe_duration(dest, ffmpeg, ffprobe)
    up_gen = client.upload(gen)
    up_aud = client.upload(audio)

    multi_kwargs: dict = {}
    isolate_enabled = bool(cfg.get("multi_speaker_isolate", True))
    if isolate_enabled:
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
                            f"降级使用 InfiniteTalk-Single（建议在算力模型包启用 infinitetalk）"
                        )

    graph, _ = graphs.infinitetalk_lips_graph(
        cfg, up_gen["name"], up_aud["name"],
        int(shot.get("seed", 1000 + index)),
        f"filmkit/{cfg['title']}_shot{index:02d}_lips", cfg["fps"],
        **multi_kwargs,
    )
    mode_tag = "InfiniteTalk-Multi 多人隔离" if multi_kwargs else "InfiniteTalk-Single"
    log(f"shot{index:02d}: 口型中({mode_tag} V2V, 对白驱动嘴型, 保留运镜)…")
    raw = dest.with_name(dest.name + ".raw.mp4")
    run_graph(client, graph, raw, cfg.get("timeout_lips", 3600), f"shot{index:02d} 口型",
              ffmpeg=ffmpeg)
    _mux_video_audio(ffmpeg, raw, gen, dest)
    raw.unlink(missing_ok=True)
    return vid.probe_duration(dest, ffmpeg, ffprobe)


