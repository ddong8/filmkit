#!/bin/bash
# 编译安装 SageAttention(量化注意力,H3 提速明显)。
# 关键坑:必须用【CUDA 12.8 toolkit】编译(单独 conda env `cuda128`),不能用 12.4——否则 kernel 起不来。
# 前置:git clone SageAttention 到 /data2/comfyui/SageAttention;conda env `cuda128` 装好 cuda-toolkit 12.8。
ENV_CUDA=/home/top/expand/anaconda3/envs/cuda128
PY=/home/top/expand/anaconda3/envs/comfyui/bin/python
export CUDA_HOME=$ENV_CUDA
export PATH=$ENV_CUDA/bin:$PATH
export TORCH_CUDA_ARCH_LIST="8.9+PTX"      # 4090 = sm_89
export MAX_JOBS=4
export EXT_PARALLEL=4 NVCC_APPEND_FLAGS="--threads 4"
cd /data2/comfyui/SageAttention
echo "=== nvcc check ==="; nvcc --version | grep release
echo "=== build+install sageattention (no-build-isolation) ==="
$PY -m pip install --no-build-isolation -v . 2>&1
echo "SAGE_BUILD_DONE exit=$?"
