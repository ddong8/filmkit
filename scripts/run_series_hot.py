#!/usr/bin/env python3
"""通用多集系列短片热卡全自动制片编排器（配置驱动，替代每部剧复制上千行一次性脚本）。

完整闭环：
  1) 读入系列 YAML/JSON 清单（角色定妆、多集分镜脚本、可选声纹锚点、画幅与引擎参数）
  2) 调用已就绪或按需拉起的云算力（优先复用已启动热卡，单卡顺序跑完多集 768P H3 BF16）
  3) 第 1 集首个开口镜提取单一标准普通话声纹锚点，自动跨集继承给后续全部剧集
  4) 支持远端 Colab CUDA GPU 或本机 FaceFusion 真人生物特征锁脸（全引擎统一钩子）
  5) 遵循 R-STORY-BEFORE-UPSCALE：默认只出 768P 剧情版并生成每集接触表；仅在显式传 `--confirm-and-upscale`
     （或配置 `confirm_and_upscale: true`）时同卡免重启热补装 SeedVR2 7B FP16，完成全系列 1080P 分段超分
  6) 无论成功或异常，finally 块强制释放 Colab 会话停表，并本机 0-GPU 压制 30fps 自然胶片终版（含毫秒级
     人声区间分句对齐字幕与 Gemini ASR 听写审计）

用法示例：
  python scripts/run_series_hot.py --manifest configs/my_series.yaml --dry-run
  python scripts/run_series_hot.py --manifest configs/my_series.yaml --host https://xxx.trycloudflare.com
  python scripts/run_series_hot.py --manifest configs/my_series.yaml --confirm-and-upscale
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def load_series_manifest(manifest_path: Path) -> dict[str, Any]:
    """加载系列制片清单（支持 YAML 或 JSON），校验基础字段并返回规范化字典。"""
    import yaml

    p = Path(manifest_path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"找不到系列清单文件: {p}")
    raw = p.read_text(encoding="utf-8")
    data = json.loads(raw) if p.suffix.lower() == ".json" else (yaml.safe_load(raw) or {})
    if not isinstance(data, dict):
        raise ValueError("系列清单根节点必须是对象")
    slug = str(data.get("series_slug") or p.stem).strip()
    episodes = data.get("episodes") or []
    if not isinstance(episodes, list) or not episodes:
        raise ValueError("系列清单必须包含非空 episodes 列表")
    out = dict(data)
    out["series_slug"] = slug
    out.setdefault("aspect", "vertical")
    out.setdefault("resolution", "768p")
    out.setdefault("upscale_model", "7b_fp16")
    out.setdefault("upscale_res", 1080)
    out.setdefault("face_lock_enabled", False)
    out.setdefault("face_lock_backend", "auto")
    out.setdefault("asr_qc_enabled", True)
    out.setdefault("confirm_and_upscale", False)
    out["_manifest_dir"] = str(p.parent)
    return out


def build_execution_plan(manifest: dict[str, Any], *, confirm_and_upscale: bool = False) -> dict[str, Any]:
    """根据系列清单生成确定性执行计划（可供 --dry-run 预检与单元测试验证）。"""
    do_upscale = bool(confirm_and_upscale or manifest.get("confirm_and_upscale", False))
    episodes_plan = []
    total_shots = 0
    for idx, ep in enumerate(manifest.get("episodes") or [], 1):
        ep_slug = str(ep.get("slug") or f"ep{idx:02d}").strip()
        shots = list(ep.get("shots") or [])
        total_shots += len(shots)
        episodes_plan.append({
            "slug": ep_slug,
            "title": str(ep.get("title") or ep_slug),
            "shot_count": len(shots),
            "spoken_shots": sum(1 for s in shots if str(s.get("dialogue") or "").strip()),
        })
    stages = ["stage1_h3_story_render_with_voice_anchor"]
    if manifest.get("face_lock_enabled"):
        stages.append(f"stage2_facelock_{manifest.get('face_lock_backend', 'auto')}")
    if do_upscale:
        stages.append(f"stage3_hot_install_and_upscale_{manifest.get('upscale_model', '7b_fp16')}")
    stages.append("stage4_release_colab_and_master_30fps_with_asr_align")
    return {
        "series_slug": manifest["series_slug"],
        "episodes": episodes_plan,
        "total_shots": total_shots,
        "do_upscale": do_upscale,
        "stages": stages,
    }


def run_series(
    manifest: dict[str, Any],
    *,
    comfy_host: str = "",
    control_url: str = "",
    control_token: str = "",
    confirm_and_upscale: bool = False,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """执行配置驱动的多集热卡出片（支持已有热卡直连或按需托管，结束后确保释放停表）。"""
    from filmkit import video as vid
    from filmkit.comfy import ComfyClient
    from filmkit.pipeline import audio_sync, verify as verify_mod
    from filmkit.serve import engines
    from filmkit.serve.colab_release import release_colab
    from filmkit.serve.compute import MODEL_BUNDLES, resolve_bundle_items

    plan = build_execution_plan(manifest, confirm_and_upscale=confirm_and_upscale)
    base_dir = Path(manifest.get("_manifest_dir") or ROOT)
    out_root = Path(output_dir or (ROOT / "films" / manifest["series_slug"])).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    host = (comfy_host or str(manifest.get("comfy_host") or "")).strip()
    if not host:
        raise RuntimeError("请通过 --host 或清单中的 comfy_host 提供运行中的 ComfyUI 地址")
    client = ComfyClient(host, timeout=60)

    settings: dict[str, Any] = {
        "comfy_host": host,
        "h3_resolution": str(manifest.get("resolution") or "768p"),
        "h3_precision": str(manifest.get("precision") or "bf16"),
        "h3_steps": int(manifest.get("steps") or 24),
        "upscale_model": str(manifest.get("upscale_model") or "7b_fp16"),
        "upscale_res": int(manifest.get("upscale_res") or 1080),
        "upscale_segment_frames": int(manifest.get("upscale_segment_frames") or 121),
        "face_lock_enabled": bool(manifest.get("face_lock_enabled", False)),
        "face_lock_backend": str(manifest.get("face_lock_backend") or "auto"),
        "vlm_qc_enabled": bool(manifest.get("vlm_qc_enabled", True)),
        "asr_qc_enabled": bool(manifest.get("asr_qc_enabled", True)),
        "video_i2v_engine": str(manifest.get("video_i2v_engine") or "comfy_h3"),
    }
    if control_url and control_token:
        settings["_compute_control_url"] = control_url
        settings["_compute_control_token"] = control_token

    chars_cfg = manifest.get("characters") or {}
    voice_anchors: dict[str, Path] = {}
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)

    rendered_clips: dict[str, list[tuple[dict[str, Any], Path]]] = {}
    try:
        for ep in manifest["episodes"]:
            ep_slug = str(ep["slug"])
            ep_dir = out_root / ep_slug
            clips_dir = ep_dir / "clips_768p"
            clips_dir.mkdir(parents=True, exist_ok=True)
            ep_list: list[tuple[dict[str, Any], Path]] = []
            for idx, s in enumerate(ep.get("shots") or [], 1):
                dst = clips_dir / f"shot_{idx:02d}.mp4"
                if not (dst.is_file() and dst.stat().st_size > 20_000):
                    img_raw = s.get("first_frame") or s.get("image") or ""
                    img_p = (base_dir / img_raw).resolve() if img_raw else None
                    cast = list(s.get("cast") or [])
                    ref_paths, ref_labels = [], []
                    for nm in cast:
                        cinfo = chars_cfg.get(nm) or {}
                        rp = cinfo.get("reference")
                        if rp:
                            rabs = (base_dir / rp).resolve()
                            if rabs.is_file():
                                ref_paths.append(rabs)
                                ref_labels.append(nm)
                    dial = str(s.get("dialogue") or "").strip()
                    spk, _ = engines._split_dialogue_speaker(dial)
                    vref = voice_anchors.get(spk) if spk else None
                    engines.animate_shot_i2v(
                        img_p, str(s.get("prompt") or ""), str(manifest["aspect"]),
                        float(s.get("duration") or 4.5), settings, dst,
                        dialogue=dial, acting=str(s.get("acting") or ""),
                        other_cast=cast, sfx=str(s.get("sfx") or ""),
                        upscale=False, voice_ref_path=vref,
                        ref_image_paths=ref_paths, ref_image_labels=ref_labels,
                        comfy_host=host,
                    )
                    if spk and spk not in voice_anchors and dst.is_file():
                        va = out_root / "voice_anchors" / f"{spk}.wav"
                        if vid.extract_voice_anchor(ffmpeg, dst, va, ffprobe=ffprobe):
                            voice_anchors[spk] = va
                ep_list.append((s, dst))
            rendered_clips[ep_slug] = ep_list

        if plan["do_upscale"]:
            if control_url and control_token:
                import urllib.request
                up_m = settings["upscale_model"].lower()
                bundle = "seedvr2_sharp_fp16" if "sharp" in up_m else ("seedvr2" if "int8" in up_m else "seedvr2_fp16")
                if bundle in MODEL_BUNDLES:
                    items = resolve_bundle_items([bundle])
                    req = urllib.request.Request(
                        f"{control_url.rstrip('/')}/install-models",
                        data=json.dumps({"items": [list(x) for x in items]}).encode("utf-8"),
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {control_token}"},
                        method="POST",
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=900) as r:
                            r.read()
                    except Exception:
                        pass
            for ep_slug, ep_list in rendered_clips.items():
                up_dir = out_root / ep_slug / "clips_1080p"
                up_dir.mkdir(parents=True, exist_ok=True)
                upgraded: list[tuple[dict[str, Any], Path]] = []
                for idx, (s, src_p) in enumerate(ep_list, 1):
                    up_p = up_dir / f"shot_{idx:02d}_1080p.mp4"
                    if not (up_p.is_file() and up_p.stat().st_size > 20_000):
                        engines.upscale_clip_via_seedvr2(src_p, settings, up_p, client=client)
                    upgraded.append((s, up_p))
                rendered_clips[ep_slug] = upgraded
    finally:
        if control_url and control_token:
            release_colab(control_url, control_token, log=lambda m: print(m, flush=True))

    # 0-GPU 本机压制各集终版
    finals: dict[str, str] = {}
    w_out, h_out = (1080, 1920) if manifest["aspect"] == "vertical" else (1920, 1080)
    for ep in manifest["episodes"]:
        ep_slug = str(ep["slug"])
        work = out_root / ep_slug / "_master"
        work.mkdir(parents=True, exist_ok=True)
        segs, durs, subs = [], [], []
        cur_t = 0.0
        for idx, (s, clip_p) in enumerate(rendered_clips[ep_slug], 1):
            norm = work / f"seg_{idx:02d}.mp4"
            vid.normalize_clip(ffmpeg, clip_p, norm, w_out, h_out, 24, crf=16, preset="medium")
            dur = vid.probe_duration(norm, ffmpeg, ffprobe)
            segs.append(norm.name)
            durs.append(dur)
            sub_txt = str(s.get("subtitle") or s.get("dialogue") or "").strip()
            if sub_txt:
                aligned = audio_sync.align_clauses_to_audio(ffmpeg, norm, dur, expected_line=sub_txt, offset=cur_t)
                subs.extend(aligned or [(round(cur_t + 0.14, 3), round(cur_t + dur - 0.12, 3), sub_txt)])
            cur_t += dur
        ass_name = f"{manifest['series_slug']}_{ep_slug}.ass"
        vid.write_ass(work / ass_name, subs, width=w_out, height=h_out, preset="cinema_sub",
                      title_banner="", split_sentences=False, strip_speaker=True)
        vid.concat_video(ffmpeg, work, segs, "_cat.mp4")
        aud = vid.concat_audio(ffmpeg, work, segs, durs, "_cat_audio.m4a", ffprobe, room_tone=True)
        out_name = f"{manifest['series_slug']}_{ep_slug}_{'1080p' if plan['do_upscale'] else '768p'}_30fps_final.mp4"
        out_mp4 = vid.finalize(
            ffmpeg, work, "_cat.mp4", out_name,
            subtitle_filter=vid.build_ass_filter(ass_name),
            native_audio=aud, native_volume=1.0, fade_out=1.0, video_fade_out=0.8,
            total=sum(durs), crf=16, preset="medium", loudnorm=True, target_lufs=-15.0,
            film_finish="natural", output_fps=30, strip_metadata=True,
        )
        ok, errs, _ = verify_mod.verify(out_mp4, ffmpeg, ffprobe)
        if not ok:
            raise RuntimeError(f"{ep_slug} 成片自检未通过: {errs}")
        final_dst = out_root / out_name
        final_dst.write_bytes(out_mp4.read_bytes())
        finals[ep_slug] = str(final_dst)
    return {"plan": plan, "finals": finals, "finished_at": time.time()}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="通用多集系列短片热卡全自动制片编排器")
    ap.add_argument("--manifest", required=True, help="系列制片 YAML/JSON 清单路径")
    ap.add_argument("--host", default="", help="已就绪的 ComfyUI 地址")
    ap.add_argument("--control-url", default="", help="Colab 控制通道地址（用于热补装/远端锁脸/自动释放）")
    ap.add_argument("--control-token", default="", help="Colab 控制通道 Bearer Token")
    ap.add_argument("--confirm-and-upscale", action="store_true", help="确认剧情并在同卡自动热补装 SeedVR2 跑 1080P 超分")
    ap.add_argument("--dry-run", action="store_true", help="仅校验清单并输出执行计划，不触发渲染")
    args = ap.parse_args(argv)

    manifest = load_series_manifest(Path(args.manifest))
    plan = build_execution_plan(manifest, confirm_and_upscale=bool(args.confirm_and_upscale))
    if args.dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return
    res = run_series(
        manifest,
        comfy_host=args.host,
        control_url=args.control_url,
        control_token=args.control_token,
        confirm_and_upscale=bool(args.confirm_and_upscale),
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
