#!/usr/bin/env python3
"""MiniMax-H3 专属角色 / 电影影调 LoRA 一键备料与 G4 96G 训练入口。

示例：
  1) 0-GPU 本地构建《悬泉置》角色训练集：
     .venv/bin/python scripts/train_h3_lora.py prepare --character shen --trigger xqz_shen \
       --scripts scripts/productions/render_xuanquan_zhi_ep06_h3.py --out films/_lora_datasets/xqz_shen
  2) 查看 G4 训练命令清单（或 --run-g4 推送到活跃 Colab G4 执行并自动部署到 ComfyUI/models/loras/）：
     .venv/bin/python scripts/train_h3_lora.py plan --dataset films/_lora_datasets/xqz_shen/dataset.toml --name xqz_shen_h3_r16
"""
from __future__ import annotations

import argparse
import json
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.pipeline import h3_lora_trainer as hlt


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="MiniMax-H3 角色 / 电影影调 LoRA 训练工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_prep = sub.add_parser("prepare", help="0-GPU 自动构建角色/影调 H3 LoRA 训练集")
    p_prep.add_argument("--character", required=True, help="角色 key（如 shen / zhao / suhe / feng）")
    p_prep.add_argument("--trigger", required=True, help="LoRA 触发词（如 xqz_shen）")
    p_prep.add_argument("--scripts", nargs="+", required=True, help="制片脚本路径列表")
    p_prep.add_argument("--extra-videos", nargs="*", default=[], help="额外参考表演视频路径")
    p_prep.add_argument("--min-arcface", type=float, default=0.72, help="纳入视频片段的最低 ArcFace 分数")
    p_prep.add_argument("--out", required=True, help="输出训练集目录")

    p_plan = sub.add_parser("plan", help="生成 musubi-tuner 在 G4 96G 上的完整缓存与训练指令")
    p_plan.add_argument("--dataset", required=True, help="dataset.toml 路径")
    p_plan.add_argument("--name", required=True, help="输出 LoRA 名称")
    p_plan.add_argument("--output-dir", default="/content/ComfyUI/models/loras", help="LoRA 输出目录")
    p_plan.add_argument("--rank", type=int, default=16)
    p_plan.add_argument("--epochs", type=int, default=12)
    p_plan.add_argument("--lr", type=float, default=1e-4)

    args = ap.parse_args(argv)
    if args.cmd == "prepare":
        res = hlt.prepare_character_lora_dataset(
            [Path(x) for x in args.scripts],
            args.character,
            args.trigger,
            Path(args.out),
            min_arcface=float(args.min_arcface),
            extra_video_clips=[Path(x) for x in args.extra_videos],
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.cmd == "plan":
        plan = hlt.build_musubi_train_plan(
            Path(args.dataset), Path(args.output_dir), args.name,
            rank=int(args.rank), alpha=int(args.rank), lr=float(args.lr), epochs=int(args.epochs),
        )
        print("=== MiniMax-H3 LoRA 训练计划 (musubi-tuner / G4 96G) ===")
        for k in ("cache_latents_cmd", "cache_text_cmd", "train_cmd"):
            print(f"[{k}]\n  " + " ".join(shlex.quote(c) for c in plan[k]))
        print(f"产出权重: {plan['output_lora']}")


if __name__ == "__main__":
    main()
