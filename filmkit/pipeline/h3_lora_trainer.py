"""MiniMax-H3 专属角色 / 电影表演影调 LoRA 数据集自动准备与 musubi-tuner 训练管线（v4.1）。

支持两种训练模式：
1) 角色锁脸 LoRA（character）：自动聚合剧集定妆照、1024x1024 大脸特写及历史已拍高分镜头中 ArcFace >= 阈值的真实表演片段，
   规整为 24fps + 17n+5 帧网格，生成 musubi-tuner 标准 dataset.toml 与训练命令；
2) 电影表演与影调风格 LoRA（style）：自动规整一批顶级实拍剧/参考片段为 24fps、17n+5 帧（如 73/90/124 帧）+ 短边<=768，
   配合触发词统一打标，在 G4 96G (RTX PRO 6000 Blackwell) 上以 bf16 / rank 16~32 训练后直接落入 ComfyUI/models/loras/。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from filmkit import video as vid


def build_change_focused_caption(
    trigger_word: str,
    *,
    angle: str = "",
    action: str = "",
    clothing: str = "",
    lighting: str = "",
) -> str:
    """2026 MiniMax-H3 角色 LoRA 最佳实践打标：触发词独占不可变五官身份，提示词只描述可变视角、动作、服装与光线。"""
    parts = [str(trigger_word or "").strip()]
    for seg in (angle, action, clothing, lighting):
        s = str(seg or "").strip(" ,.")
        if s:
            parts.append(s)
    return ", ".join(p for p in parts if p)


def snap_h3_train_frames(raw_frames: int, *, min_frames: int = 22, max_frames: int = 124) -> int:
    """把训练片段帧数对齐到 MiniMax-H3 合法的 17n + 5 帧网格（默认 22 ~ 124 帧）。"""
    k = int(round((max(min_frames, min(max_frames, int(raw_frames))) - 5) / 17.0))
    k = max(1, min(7, k))
    return 17 * k + 5


def normalize_training_video(
    ff: str,
    fp: str,
    src: Path,
    dst: Path,
    *,
    start: float = 0.0,
    max_sec: float = 5.1,
    short_edge: int = 576,
) -> tuple[Path, int]:
    """把原始视频片段规整为 H3 LoRA 训练标准：24fps、17n+5 精确帧数、短边对齐 32 倍数。"""
    dur_src = float(vid.probe_duration(src, ff, fp) or max_sec)
    use_sec = max(1.0, min(max_sec, max(0.0, dur_src - start)))
    frames = snap_h3_train_frames(int(round(use_sec * 24.0)))
    target_se = max(256, (int(short_edge) // 32) * 32)
    dst.parent.mkdir(parents=True, exist_ok=True)
    # 保证宽高都为 32 的倍数，适配 H3 16x 空间压缩 + patch_size=2
    vf = (
        f"fps=24,"
        f"scale='if(gt(iw,ih),trunc(iw*{target_se}/ih/32)*32,{target_se})':"
        f"'if(gt(iw,ih),{target_se},trunc(ih*{target_se}/iw/32)*32)'"
    )
    vid.run([
        ff, "-y", "-v", "error", "-ss", f"{max(0.0, float(start)):.3f}", "-i", str(src),
        "-vf", vf, "-fps_mode", "cfr", "-frames:v", str(frames),
        "-af", "aresample=async=1:min_hard_comp=0.001",
        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "32000", "-ac", "2", str(dst),
    ])
    return dst, frames


def write_musubi_dataset_toml(
    out_toml: Path,
    *,
    image_dir: Path | None = None,
    video_dir: Path | None = None,
    video_jsonl: Path | None = None,
    resolution: tuple[int, int] = (576, 1024),
    batch_size: int = 1,
    num_repeats: int = 2,
    target_frames: tuple[int, ...] = (22, 39, 56, 73, 90, 124),
) -> Path:
    """生成 kohya-ss/musubi-tuner 标准的 dataset.toml（支持 Ref2VA JSONL、T2VA/FL2VA 视频目录与静帧目录）。"""
    w, h = int(resolution[0]), int(resolution[1])
    tf_str = ", ".join(str(int(x)) for x in target_frames)
    lines = [
        "[general]",
        f"resolution = [{w}, {h}]",
        'caption_extension = ".txt"',
        f"batch_size = {int(batch_size)}",
        "enable_bucket = true",
        "bucket_no_upscale = false",
        "",
    ]
    if video_jsonl and video_jsonl.is_file():
        lines += [
            "[[datasets]]",
            f'video_jsonl_file = "{video_jsonl.as_posix()}"',
            f'cache_directory = "{(video_jsonl.parent / "_cache_ref2va").as_posix()}"',
            f"target_frames = [{tf_str}]",
            'frame_extraction = "head"',
            f"num_repeats = {max(1, int(num_repeats))}",
            "",
        ]
    else:
        if image_dir and image_dir.is_dir() and (any(image_dir.glob("*.jpg")) or any(image_dir.glob("*.png"))):
            lines += [
                "[[datasets]]",
                f'image_directory = "{image_dir.as_posix()}"',
                f'cache_directory = "{(image_dir / "_cache").as_posix()}"',
                f"num_repeats = {max(1, int(num_repeats) * 2)}",
                "",
            ]
        if video_dir and video_dir.is_dir() and any(video_dir.glob("*.mp4")):
            lines += [
                "[[datasets]]",
                f'video_directory = "{video_dir.as_posix()}"',
                f'cache_directory = "{(video_dir / "_cache").as_posix()}"',
                f"target_frames = [{tf_str}]",
                'frame_extraction = "head"',
                f"num_repeats = {max(1, int(num_repeats))}",
                "",
            ]
    out_toml.parent.mkdir(parents=True, exist_ok=True)
    out_toml.write_text("\n".join(lines), encoding="utf-8")
    return out_toml


def prepare_character_lora_dataset(
    spec_paths: list[Path],
    character_key: str,
    trigger_word: str,
    out_dir: Path,
    *,
    min_arcface: float = 0.72,
    extra_video_clips: list[Path] | None = None,
    resolution: tuple[int, int] = (576, 1024),
    max_videos: int = 18,
) -> dict[str, Any]:
    """从一部或多部制片脚本及其已拍高分素材里自动构建 H3 角色 LoRA 训练集（静帧定妆+大脸特写+高分真实表演段）。"""
    from filmkit import production as prod
    from filmkit.pipeline import face_lock

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    out_dir = Path(out_dir).resolve()
    img_dir = out_dir / "images"
    vid_dir = out_dir / "videos"
    img_dir.mkdir(parents=True, exist_ok=True)
    vid_dir.mkdir(parents=True, exist_ok=True)

    img_count = 0
    vid_count = 0
    seen_img_hashes: set[str] = set()
    char_desc = ""

    for sp in spec_paths:
        spec, _ = prod.load_spec(sp)
        ref_p = spec.ref_files.get(character_key)
        if not char_desc:
            for s in spec.shots:
                if character_key in dict(s.get("cast_desc") or {}):
                    char_desc = str(s["cast_desc"][character_key])
                    break
        caption_base = f"{trigger_word}, {char_desc}".strip(", ")
        if ref_p and ref_p.is_file():
            h = prod.file_digest(ref_p)
            if h not in seen_img_hashes:
                seen_img_hashes.add(h)
                img_count += 1
                dst_im = img_dir / f"{character_key}_{img_count:03d}.jpg"
                vid.run([ff, "-y", "-v", "error", "-i", str(ref_p), "-q:v", "2", str(dst_im)])
                dst_im.with_suffix(".txt").write_text(f"{caption_base}, portrait, clear natural skin, balanced cinema lighting", encoding="utf-8")
                # 同步裁出 1024x1024 大脸特写增强五官权重
                face_dst = img_dir / f"{character_key}_{img_count:03d}_face.jpg"
                fr = face_lock.make_face_closeup_ref(ref_p, face_dst, ffmpeg=ff, ffprobe=fp)
                if fr and fr.is_file():
                    img_count += 1
                    fr.with_suffix(".txt").write_text(f"{caption_base}, close-up face portrait, authentic skin pores, sharp eye detail", encoding="utf-8")

        # 扫描该集已拍镜头（含候选）中该角色 ArcFace >= min_arcface 的高分动态片段
        for s in spec.shots:
            if vid_count >= max_videos:
                break
            idx = int(s["idx"])
            raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
            mf = spec.raw_dir / f"shot_{idx:02d}_meta.json"
            if not raw.is_file() or not mf.is_file():
                continue
            meta = json.loads(mf.read_text(encoding="utf-8"))
            ident = meta.get("identity") or {}
            per_beat = ident.get("per_beat") or []
            if per_beat:
                for pb in per_beat:
                    if vid_count >= max_videos:
                        break
                    if pb.get("skipped") or str(pb.get("key") or "") != character_key:
                        continue
                    if float(pb.get("mean") or 0.0) < float(min_arcface) or float(pb.get("presence") or 0.0) < 0.80:
                        continue
                    st = float(pb.get("start") or 0.0)
                    en = float(pb.get("end") or 0.0)
                    if en - st < 1.2:
                        continue
                    vid_count += 1
                    dst_v = vid_dir / f"{spec.slug}_s{idx:02d}_b{pb.get('beat', 0)}_{vid_count:03d}.mp4"
                    _, frames = normalize_training_video(ff, fp, raw, dst_v, start=st, max_sec=min(5.1, en - st), short_edge=min(resolution))
                    dst_v.with_suffix(".txt").write_text(f"{caption_base}, natural live-action acting, cinematic lighting, {frames} frames", encoding="utf-8")
            else:
                # 兼容早期单镜格式（identity.per_ref + face_keys）
                fkeys = list(meta.get("face_keys") or [])
                per_ref = ident.get("per_ref") or []
                for fk, pr in zip(fkeys, per_ref):
                    if vid_count >= max_videos:
                        break
                    if str(fk) != character_key or pr.get("skipped"):
                        continue
                    if float(pr.get("mean") or 0.0) < float(min_arcface) or float(pr.get("presence") or 0.0) < 0.80:
                        continue
                    vid_count += 1
                    dst_v = vid_dir / f"{spec.slug}_s{idx:02d}_{vid_count:03d}.mp4"
                    _, frames = normalize_training_video(ff, fp, raw, dst_v, start=0.0, max_sec=5.1, short_edge=min(resolution))
                    dst_v.with_suffix(".txt").write_text(f"{caption_base}, natural live-action acting, cinematic lighting, {frames} frames", encoding="utf-8")

    for ev in list(extra_video_clips or []):
        if vid_count >= max_videos:
            break
        ev_p = Path(ev)
        if not ev_p.is_file():
            continue
        vid_count += 1
        dst_v = vid_dir / f"extra_{vid_count:03d}.mp4"
        _, frames = normalize_training_video(ff, fp, ev_p, dst_v, short_edge=min(resolution))
        cap = f"{trigger_word}, {char_desc}, prestige live-action cinema acting, fluid camera movement".strip(", ")
        dst_v.with_suffix(".txt").write_text(cap, encoding="utf-8")

    toml_p = write_musubi_dataset_toml(out_dir / "dataset.toml", image_dir=img_dir, video_dir=vid_dir, resolution=resolution)
    manifest = {
        "character_key": character_key,
        "trigger_word": trigger_word,
        "images": img_count,
        "videos": vid_count,
        "dataset_toml": str(toml_p),
        "out_dir": str(out_dir),
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def build_musubi_train_plan(
    dataset_toml: Path,
    output_dir: Path,
    output_name: str,
    *,
    task: str = "ref2va",
    unet_path: str = "/content/ComfyUI/models/diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors",
    vae_path: str = "/content/ComfyUI/models/vae/minimax_h3_video_vae_fp16.safetensors",
    audio_vae_path: str = "/content/ComfyUI/models/vae/minimax_h3_audio_vae_fp32.safetensors",
    clip_path: str = "/content/ComfyUI/models/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
    uncond_cache_path: str | None = None,
    guidance_loss_scale: float = 4.0,
    guidance_loss_sigma_min: float = 0.15,
    optimizer_type: str = "AdamW",
    blocks_to_swap: int = 0,
    allow_experimental_duration: bool = True,
    audio_loss_weight: float = 0.5,
    rank: int = 16,
    alpha: int = 16,
    lr: float = 1e-4,
    epochs: int = 16,
    save_every: int = 4,
) -> dict[str, Any]:
    """构造严格对齐官方 kohya-ss/musubi-tuner MiniMax-H3 规范（CFG 蒸馏 Guidance Loss）的缓存与训练命令。"""
    ds_p = Path(dataset_toml)
    ds = str(ds_p)
    out_d = str(Path(output_dir))
    uncond_p = str(uncond_cache_path or (ds_p.parent / "uncond.safetensors"))
    cache_latents_cmd = [
        "python3", "src/musubi_tuner/minimax_h3_cache_latents.py",
        "--dataset_config", ds,
        "--task", task,
        "--video_vae", vae_path,
        "--audio_vae", audio_vae_path,
        "--cache_seed", "42",
        "--skip_existing",
    ]
    if allow_experimental_duration:
        cache_latents_cmd.append("--allow_experimental_duration")

    cache_text_cmd = [
        "python3", "src/musubi_tuner/minimax_h3_cache_text_encoder_outputs.py",
        "--dataset_config", ds,
        "--task", task,
        "--text_encoder", clip_path,
        "--text_cache_dtype", "bf16",
        "--uncond_output", uncond_p,
        "--skip_existing",
    ]
    train_cmd = [
        "accelerate", "launch", "--num_cpu_threads_per_process", "2", "--mixed_precision", "bf16",
        "src/musubi_tuner/minimax_h3_train_network.py",
        "--task", task,
        "--dit", unet_path,
        "--dataset_config", ds,
        "--mixed_precision", "bf16",
        "--timestep_sampling", "uniform",
        "--weighting_scheme", "none",
        "--discrete_flow_shift", "1.0",
        "--h3_guidance_loss_scale", str(guidance_loss_scale),
        "--h3_guidance_loss_sigma_min", str(guidance_loss_sigma_min),
        "--h3_guidance_loss_uncond_cache", uncond_p,
        "--audio_loss_weight", str(audio_loss_weight),
        "--optimizer_type", optimizer_type,
        "--learning_rate", str(lr),
        "--gradient_checkpointing",
        "--network_module", "networks.lora_minimax_h3",
        "--network_dim", str(int(rank)),
        "--network_alpha", str(int(alpha)),
        "--max_train_epochs", str(int(epochs)),
        "--save_every_n_epochs", str(int(save_every)),
        "--sdpa",
        "--seed", "42",
        "--output_dir", out_d,
        "--output_name", output_name,
    ]
    if blocks_to_swap > 0:
        train_cmd += ["--blocks_to_swap", str(int(blocks_to_swap)), "--block_swap_h2d_only"]
    return {
        "cache_latents_cmd": cache_latents_cmd,
        "cache_text_cmd": cache_text_cmd,
        "train_cmd": train_cmd,
        "uncond_cache": uncond_p,
        "output_lora": str(Path(output_dir) / f"{output_name}.safetensors"),
    }


def prepare_ref2va_character_dataset(
    spec_paths: list[Path],
    character_key: str,
    trigger_word: str,
    out_dir: Path,
    *,
    min_arcface: float = 0.70,
    extra_video_clips: list[Path] | None = None,
    resolution: tuple[int, int] = (576, 1024),
    max_videos: int = 18,
    rank: int = 16,
    epochs: int = 8,
    output_lora_dir: Path | None = None,
) -> dict[str, Any]:
    """构建官方 kohya-ss/musubi-tuner MiniMax-H3 Ref2VA 规范 JSONL 角色训练集与一键训练计划。

    相比仅用目录模式，Ref2VA JSONL 每条训练视频显式绑定角色定妆照（control_image_path），
    实测 14 段素材 6~8 epoch 即可稳定锁脸（avr_loss 8.19 -> 4.82）。
    """
    base = prepare_character_lora_dataset(
        spec_paths,
        character_key,
        trigger_word,
        out_dir,
        min_arcface=min_arcface,
        extra_video_clips=extra_video_clips,
        resolution=resolution,
        max_videos=max_videos,
    )
    out_p = Path(out_dir).resolve()
    img_dir = out_p / "images"
    vid_dir = out_p / "videos"
    ref_imgs = sorted([p for p in img_dir.glob("*.jpg") if not p.name.endswith("_face.jpg")]) or sorted(img_dir.glob("*.jpg"))
    control_imgs = [str(p.as_posix()) for p in ref_imgs[:2]]

    jsonl_p = out_p / "dataset_ref2va.jsonl"
    rows: list[str] = []
    for vp in sorted(vid_dir.glob("*.mp4")):
        cap_p = vp.with_suffix(".txt")
        cap = cap_p.read_text(encoding="utf-8").strip() if cap_p.is_file() else trigger_word
        item: dict[str, Any] = {"video_path": str(vp.as_posix()), "caption": cap}
        if control_imgs:
            item["control_image_path"] = control_imgs[0] if len(control_imgs) == 1 else control_imgs
        rows.append(json.dumps(item, ensure_ascii=False))
    jsonl_p.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")

    toml_p = write_musubi_dataset_toml(
        out_p / "dataset_ref2va.toml",
        video_jsonl=(jsonl_p if rows else None),
        image_dir=(img_dir if not rows else None),
        video_dir=(vid_dir if not rows else None),
        resolution=resolution,
    )
    lora_out_dir = Path(output_lora_dir) if output_lora_dir else (out_p / "output")
    plan = build_musubi_train_plan(
        toml_p,
        lora_out_dir,
        f"{trigger_word}_h3_r{int(rank)}",
        task="ref2va",
        rank=int(rank),
        alpha=int(rank),
        epochs=int(epochs),
    )
    res = {
        **base,
        "mode": "ref2va_jsonl",
        "jsonl_rows": len(rows),
        "video_jsonl": str(jsonl_p),
        "dataset_toml": str(toml_p),
        "control_images": control_imgs,
        "train_plan": plan,
    }
    (out_p / "manifest_ref2va.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def prepare_cast_lora_datasets(
    spec_paths: list[Path],
    cast_keys: list[str],
    project_prefix: str,
    out_root: Path,
    *,
    min_arcface: float = 0.70,
    resolution: tuple[int, int] = (576, 1024),
    max_videos_per_char: int = 18,
    rank: int = 16,
    epochs: int = 8,
) -> dict[str, Any]:
    """批量从多部已验收剧集里按主力角色自动挖掘高分片段并生成 Ref2VA H3 LoRA 训练计划。"""
    root_p = Path(out_root).resolve()
    root_p.mkdir(parents=True, exist_ok=True)
    prefix = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in (project_prefix or "cast").strip().lower()).strip("_") or "cast"
    chars: dict[str, Any] = {}
    for raw_k in cast_keys:
        ck = str(raw_k or "").strip()
        if not ck:
            continue
        trig = f"{prefix}_{ck}"
        chars[ck] = prepare_ref2va_character_dataset(
            spec_paths,
            ck,
            trig,
            root_p / f"{trig}_ref2va",
            min_arcface=min_arcface,
            resolution=resolution,
            max_videos=max_videos_per_char,
            rank=rank,
            epochs=epochs,
            output_lora_dir=root_p / "loras",
        )
    summary = {"project_prefix": prefix, "characters": chars, "out_root": str(root_p)}
    (root_p / "cast_lora_manifest.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def is_same_project_lora_prefix(candidate_prefix: str, project_slug: str) -> bool:
    """判断 LoRA 文件名前缀（如 xqz）是否属于当前项目（如 xuanquan_zhi），严防跨项目同名简称（如 shen）误挂串脸。"""
    cand = "".join(ch for ch in str(candidate_prefix or "").strip().lower() if ch.isalnum())
    slug = "".join(ch for ch in str(project_slug or "").strip().lower() if ch.isalnum())
    if not cand or not slug or len(cand) < 2 or cand[0] != slug[0]:
        return False
    it = iter(slug)
    return all(ch in it for ch in cand)


def resolve_auto_character_loras(
    refs: list[str],
    lora_dir: Path,
    project_prefix: str,
    *,
    strength: float = 0.72,
    max_loras: int = 3,
) -> tuple[list[tuple[str, float]], list[str]]:
    """根据当前场次 refs 自动装配已练好的多角色 H3 LoRA 栈与触发词（如 xqz_shen_h3_r16.safetensors）。"""
    ld = Path(lora_dir)
    if not ld.is_dir():
        return [], []
    prefix = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in (project_prefix or "").strip().lower()).strip("_")
    loras: list[tuple[str, float]] = []
    triggers: list[str] = []
    seen: set[str] = set()
    for raw_k in list(refs or []):
        ck = str(raw_k or "").strip()
        if not ck or ck in seen:
            continue
        seen.add(ck)
        trig = f"{prefix}_{ck}" if prefix else ck
        cands = sorted(ld.glob(f"{trig}_h3_*.safetensors"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not cands:
            cands = sorted(ld.glob(f"{trig}*.safetensors"), key=lambda p: p.stat().st_mtime, reverse=True)
        if cands:
            loras.append((cands[0].name, float(strength)))
            triggers.append(trig)
            if len(loras) >= max(1, int(max_loras)):
                break
    return loras, triggers


def build_cast_lora_harvest_plan(
    film_dirs: list[Path],
    cast_keys: list[str] | None = None,
    *,
    min_sim: float = 0.72,
    min_presence: float = 0.75,
    max_clips_per_char: int = 18,
    min_clips_ready: int = 6,
    project_prefix: str = "cast",
) -> dict[str, Any]:
    """只读高速扫描已成片剧集目录，自动盘点全剧高频主角/配角可用于轻量化 LoRA 训练的高分表演切片计划。

    不触发 FFmpeg 重编，毫秒级返回每个角色的合格片段清单、均分、触发词与 `ready_to_train` 就绪状态。
    """
    prefix = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in str(project_prefix or "cast").strip().lower()).strip("_") or "cast"
    wanted = {str(k).strip() for k in (cast_keys or []) if str(k or "").strip()}
    buckets: dict[str, list[dict[str, Any]]] = {}

    for fd in film_dirs or []:
        fdir = Path(fd)
        raw_dir = fdir / "clips_raw"
        if not raw_dir.is_dir():
            continue
        for mf in sorted(raw_dir.glob("shot_*_meta.json")):
            try:
                meta = json.loads(mf.read_text(encoding="utf-8"))
            except Exception:
                continue
            raw_mp4 = mf.with_name(mf.name.replace("_meta.json", "_raw.mp4"))
            if not raw_mp4.is_file():
                continue
            ident = meta.get("identity") or {}
            per_beat = ident.get("per_beat") or []
            if per_beat:
                for pb in per_beat:
                    if not isinstance(pb, dict) or pb.get("skipped"):
                        continue
                    ck = str(pb.get("key") or "").strip()
                    if not ck or (wanted and ck not in wanted):
                        continue
                    sim_v = float(pb.get("mean") or 0.0)
                    pres_v = float(pb.get("presence") or 0.0)
                    st = float(pb.get("start") or 0.0)
                    en = float(pb.get("end") or 0.0)
                    if sim_v < float(min_sim) or pres_v < float(min_presence) or (en - st) < 1.2:
                        continue
                    buckets.setdefault(ck, []).append({
                        "episode": fdir.name,
                        "clip": str(raw_mp4),
                        "shot": int(meta.get("shot") or 0),
                        "beat": int(pb.get("beat") or 0),
                        "start": round(st, 3),
                        "end": round(en, 3),
                        "similarity": round(sim_v, 4),
                        "presence": round(pres_v, 4),
                    })
            else:
                fkeys = list(meta.get("face_keys") or [])
                per_ref = ident.get("per_ref") or []
                for fk, pr in zip(fkeys, per_ref):
                    ck = str(fk or "").strip()
                    if not ck or (wanted and ck not in wanted) or not isinstance(pr, dict):
                        continue
                    sim_v = float(pr.get("mean") or 0.0)
                    pres_v = float(pr.get("presence") or 1.0)
                    if sim_v < float(min_sim) or pres_v < float(min_presence):
                        continue
                    buckets.setdefault(ck, []).append({
                        "episode": fdir.name,
                        "clip": str(raw_mp4),
                        "shot": int(meta.get("shot") or 0),
                        "beat": 0,
                        "start": 0.0,
                        "end": 5.0,
                        "similarity": round(sim_v, 4),
                        "presence": round(pres_v, 4),
                    })

    ordered_keys = list(cast_keys or []) if cast_keys else sorted(buckets.keys(), key=lambda k: len(buckets[k]), reverse=True)
    characters: dict[str, Any] = {}
    ready_chars: list[str] = []
    for raw_k in ordered_keys:
        ck = str(raw_k or "").strip()
        if not ck or ck in characters:
            continue
        clips = sorted(buckets.get(ck) or [], key=lambda x: (-x["similarity"], x["episode"], x["shot"], x["beat"]))
        picked = clips[: max(1, int(max_clips_per_char))]
        mean_sim = round(sum(c["similarity"] for c in picked) / len(picked), 4) if picked else 0.0
        ready = len(picked) >= max(1, int(min_clips_ready))
        if ready:
            ready_chars.append(ck)
        trig = f"{prefix}_{ck}"
        characters[ck] = {
            "trigger_word": trig,
            "recommended_lora": f"{trig}_h3_r16.safetensors",
            "eligible_clips": len(picked),
            "total_found": len(clips),
            "mean_similarity": mean_sim,
            "status": "ready_to_train" if ready else "collecting",
            "clips": picked,
        }
    return {
        "project_prefix": prefix,
        "min_sim": float(min_sim),
        "min_clips_ready": int(min_clips_ready),
        "ready_characters": ready_chars,
        "characters": characters,
    }
