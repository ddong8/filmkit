#!/bin/bash
# 下载 SeedVR2 时序超分模型(字节跳动,扩散式、视频超分最优、不逐帧闪)到 /data2/comfyui/models/SEEDVR2。
# 走 hf-mirror(hf-mirror 大文件曾 429 限流→本脚本已用它;若再限流改用户代理直连 huggingface.co)。
cd /data2/comfyui/models/SEEDVR2
echo "=== VAE $(date +%H:%M:%S) ==="
wget -c -O ema_vae_fp16.safetensors "https://hf-mirror.com/numz/SeedVR2_comfyUI/resolve/main/ema_vae_fp16.safetensors" 2>&1 | tail -1
echo "=== 7B fp8 $(date +%H:%M:%S) ==="
wget -c -O seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors "https://hf-mirror.com/AInVFX/SeedVR2_comfyUI/resolve/main/seedvr2_ema_7b_fp8_e4m3fn_mixed_block35_fp16.safetensors" 2>&1 | tail -1
echo "SEEDVR2_DL_DONE $(date +%H:%M:%S)"
