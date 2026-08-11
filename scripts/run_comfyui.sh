#!/bin/bash
# 启动 ComfyUI 服务(供 make_film.py 打 /prompt 用)。钉稳定 GPU1 + SageAttention + hf-mirror。
# 生产部署建议用 systemd-run 包一层加内存护栏(保护忙碌节点),见 README「部署到 144」。
cd /data2/comfyui/ComfyUI
export CUDA_DEVICE_ORDER=PCI_BUS_ID
export CUDA_VISIBLE_DEVICES=1                 # 钉稳定 4090;避开 GPU0 的 4090D(Xid79 反复掉总线)
export HF_ENDPOINT=https://hf-mirror.com      # 缺模型时自动走国内镜像下
exec /home/top/expand/anaconda3/envs/comfyui/bin/python main.py \
  --listen 0.0.0.0 --port 8188 \
  --use-sage-attention --output-directory /data2/comfyui/output
