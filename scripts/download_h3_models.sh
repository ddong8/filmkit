#!/bin/bash
# 下载 MiniMax-H3 最小量化集(~60G)到 /data2/comfyui/models。
# 源:ModelScope 的 ComfyUI 重打包仓库 Comfy-Org/MiniMax-H3(国内 90MB/s),resolve URL 直接 wget -c(可断点续)。
# fl2va=文生/图生视频、ref2va=参考图生视频;text_encoder 用 nvfp4(省显存)。
cd /data2/comfyui/models
B="https://www.modelscope.cn/models/Comfy-Org/MiniMax-H3/resolve/master"
for p in \
  diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors \
  diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors \
  text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors \
  vae/minimax_h3_video_vae_fp16.safetensors \
  vae/minimax_h3_audio_vae_fp32.safetensors ; do
  echo "=== START $p $(date +%H:%M:%S) ==="
  wget -c -O "$p" "$B/$p" 2>&1 | tail -1
  echo "=== END $p size=$(du -h "$p" 2>/dev/null | cut -f1) ==="
done
echo "ALL DONE $(date +%H:%M:%S)"
