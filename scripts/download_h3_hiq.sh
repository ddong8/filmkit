#!/bin/bash
# (可选)高精度 H3 权重:非剪枝 int8 扩散(34G)+ int8 文本编码器(32G)。
#   比最小量化集画质更好,但要 48G 级别显存才跑得动(24G 卡别碰)。
# RealESRGAN 那步已删:逐帧超分会闪,视频超分统一用 SeedVR2(download_seedvr2.sh)。
exec python3 "$(dirname "$0")/download_models.py" --models h3 --diffusion int8 --encoder int8 "$@"
