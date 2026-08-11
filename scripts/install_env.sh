#!/bin/bash
# 安装 ComfyUI 运行环境:torch(cu124,走代理)+ ComfyUI 依赖(清华源)。
# 前置:conda env `comfyui`(py3.12)已建、ComfyUI 已 git clone 到 /data2/comfyui/ComfyUI。
# 注意:装完后【切勿】对本 env 用 `pip install -U`——会把 torch 升到 cu13 留下混装 cudnn,H3 直接崩(见 docs/gotchas.md)。
source /home/top/expand/anaconda3/etc/profile.d/conda.sh
conda activate comfyui
P=http://192.168.1.131:10808   # 拉 pytorch 官方 wheel 用的 HTTP 代理(国内直连慢)
echo "=== python ==="; python --version
echo "=== torch install ==="
pip install --proxy $P torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124 2>&1 | tail -3
echo "=== requirements ==="
pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r /data2/comfyui/ComfyUI/requirements.txt 2>&1 | tail -5
echo "=== verify torch cuda ==="
python -c "import torch; print(\"torch\", torch.__version__, \"cuda_avail\", torch.cuda.is_available(), \"ndev\", torch.cuda.device_count())"
echo INSTALL_DONE
