#!/bin/bash
# (可选)下载高精度权重 + RealESRGAN。用于想要比最小量化集更好画质时。
#  - text_encoder int8_convrot(27G):比 nvfp4 精度高、更吃显存
#  - diffusion fl2va int8 非剪枝(34G):比 pruned_int8 精度高;48G 上和超分同跑偏紧,谨慎用
#  - RealESRGAN_x4plus(64M):逐帧超分(会闪,视频超分优先用 SeedVR2,见 download_seedvr2.sh)
cd /data2/comfyui/models
B="https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master"
echo "=== [1/3] text_encoder int8 (27G) $(date +%H:%M:%S) ==="
wget -c -O text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors "$B/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors" 2>&1 | tail -1
echo "=== [2/3] diffusion fl2va int8 非剪枝 (34G) $(date +%H:%M:%S) ==="
wget -c -O diffusion_models/minimax_h3_fl2va_int8_convrot.safetensors "$B/diffusion_models/minimax_h3_fl2va_int8_convrot.safetensors" 2>&1 | tail -1
echo "=== [3/3] RealESRGAN_x4plus 超分 (64M) $(date +%H:%M:%S) ==="
https_proxy=http://192.168.1.131:10808 http_proxy=http://192.168.1.131:10808 wget -c -O upscale_models/RealESRGAN_x4plus.pth "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth" 2>&1 | tail -1
echo "HIQ_DL_DONE $(date +%H:%M:%S)"
