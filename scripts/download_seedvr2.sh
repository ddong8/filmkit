#!/bin/bash
# 下载 SeedVR2 时序超分权重(~9G:7B int8 DiT + VAE)。
# 注意:现在用的是 ComfyUI **内置** SeedVR2 节点,权重要 Comfy-Org 重打包版(seedvr2_7b_int8_convrot),
# 不是以前 ComfyUI-SeedVR2_VideoUpscaler 自定义节点那套社区打包件 —— 两者不通用。
# 显存紧张就 --dit 3b_int8。
exec python3 "$(dirname "$0")/download_models.py" --models seedvr2 "$@"
