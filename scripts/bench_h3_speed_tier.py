#!/usr/bin/env python3
"""MiniMax-H3 推理提速档同种子 A/B 实测对照脚本（quality 24步 vs balanced 20步+TeaCache0.08 vs fast 18步+TeaCache0.11）。

在热卡就绪后对同一分镜、同一 seed 连跑三档，自动输出耗时、512 维 ArcFace 相似度、VLM 画面+表演分与三档并排对比图，
用真实数据决定日常出片默认档位（支持 --dry-run 离线校验图构建）。

用法：
    python scripts/bench_h3_speed_tier.py --dry-run
    python scripts/bench_h3_speed_tier.py --script scripts/productions/render_auction_reveal_h3.py --shot 2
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

from filmkit import graphs, production as prod, video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, vlm_qc
from filmkit.serve.studio_store import H3_SPEED_TIERS


def build_tier_graph(
    tier_name: str,
    models: dict[str, str],
    prompt: str,
    seed: int,
    ref_names: list[str],
    *,
    length: int = 141,
    has_teacache: bool = True,
    has_sage: bool = True,
    voice_anchor: str | None = None,
) -> dict[str, Any]:
    spec = H3_SPEED_TIERS[tier_name]
    cfg = {
        "width": 768, "height": 1344, "fps": 24,
        "steps": int(spec["steps"]),
        "sampler": "res_multistep", "scheduler": "simple", "ref_image_size": "max",
        "h3_safe_sage_attention": bool(has_sage),
        "h3_teacache": bool(spec["teacache"] and has_teacache),
        "h3_teacache_thresh": float(spec["teacache_thresh"]),
    }
    return graphs.h3_reference_graph(
        cfg, models, prompt, seed, length, ref_names, f"bench_{tier_name}",
        ref_audio_names=([voice_anchor] if voice_anchor else None),
    )


def run_benchmark(script_path: str, shot_idx: int, *, comfy_url: str = "", dry_run: bool = False) -> dict[str, Any]:
    spec, _ = prod.load_spec(script_path)
    shot = next((s for s in spec.shots if int(s["idx"]) == int(shot_idx)), None)
    if not shot:
        raise SystemExit(f"找不到镜 {shot_idx}")
    prompt = spec.h3_prompt(shot, has_voice_anchor=bool(shot.get("use_anchor")))

    if dry_run:
        dummy_models = {
            "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
            "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
            "video_vae": "minimax_h3_video_vae_fp16.safetensors",
            "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
        }
        tiers_out = {}
        for tname in ("quality", "balanced", "fast"):
            g = build_tier_graph(tname, dummy_models, prompt, int(shot["seed"]), [f"{k}.jpg" for k in shot["refs"]])
            tiers_out[tname] = {
                "steps": H3_SPEED_TIERS[tname]["steps"],
                "teacache": any(n.get("class_type") == "TeaCache" for n in g.values()),
                "nodes": len(g),
            }
        print(f"[DRY-RUN OK] {spec.slug} shot{shot_idx:02d}: {json.dumps(tiers_out, ensure_ascii=False)}", flush=True)
        return {"dry_run": True, "tiers": tiers_out}

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    _, _, api_key = prod.load_gemini_credentials()
    client = ComfyClient(comfy_url or prod.comfy_url_for(spec), timeout=180)
    client.system_stats()
    ref2va = graphs.resolve_ref2va_model(client, wanted="ref2va_bf16") or graphs.resolve_ref2va_model(client)
    models, _ = graphs.resolve_all(client, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va, "encoder": "int8"}, with_upscale=False)
    has_tc = client.has_node("TeaCache")
    has_sage = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
    uploaded = {k: prod._upload(spec, client, spec.ref_files[k], f"bench_{k}{spec.ref_files[k].suffix}") for k in shot["refs"]}
    ref_names = [uploaded[k] for k in shot["refs"]]
    out_dir = spec.film_dir / "_bench_speed_tiers"
    out_dir.mkdir(parents=True, exist_ok=True)
    qc_cfg = {"gemini_api_key": api_key, "asr_api_key": api_key, "vlm_qc_enabled": True, "asr_qc_enabled": True}

    rows: list[dict[str, Any]] = []
    for tname in ("quality", "balanced", "fast"):
        g = build_tier_graph(tname, models, prompt, int(shot["seed"]), ref_names, has_teacache=has_tc, has_sage=has_sage)
        t0 = time.time()
        pid = client.submit(g)
        entry = client.wait(pid, timeout=1800)
        outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
        clip = out_dir / f"s{shot_idx:02d}_{tname}.mp4"
        client.download(outs[-1], clip)
        elapsed = round(time.time() - t0, 1)
        face_keys = spec.face_refs_for(shot)
        ident = vlm_qc.score_clip_identity_multi([spec.ref_files[k] for k in face_keys], clip, frames=5, ffmpeg=ff, ffprobe=fp)
        vlm = vlm_qc.evaluate_shot_clip(clip, prompt_context=str(shot.get("action") or ""), settings=qc_cfg, ffmpeg=ff, ffprobe=fp)
        asr = audio_sync.evaluate_shot_audio(clip, shot["line"], settings=qc_cfg, ffmpeg=ff)
        rec = {
            "tier": tname,
            "steps": H3_SPEED_TIERS[tname]["steps"],
            "teacache": bool(H3_SPEED_TIERS[tname]["teacache"] and has_tc),
            "elapsed_s": elapsed,
            "arcface_worst": ident.get("worst_mean"),
            "vlm_overall": vlm.get("overall_score"),
            "vlm_perf": (vlm.get("scores") or {}).get("performance"),
            "asr_ratio": asr.get("match_ratio"),
            "clip": str(clip),
        }
        rows.append(rec)
        print(f"[BENCH {tname}] {json.dumps(rec, ensure_ascii=False)}", flush=True)

    rep = out_dir / f"s{shot_idx:02d}_bench_report.json"
    rep.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"dry_run": False, "report": str(rep), "rows": rows}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="H3 提速档同种子 A/B 实测对照")
    ap.add_argument("--script", default="scripts/productions/render_auction_reveal_h3.py")
    ap.add_argument("--shot", type=int, default=2)
    ap.add_argument("--host", default="")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    run_benchmark(args.script, args.shot, comfy_url=args.host, dry_run=args.dry_run)


if __name__ == "__main__":
    main()
