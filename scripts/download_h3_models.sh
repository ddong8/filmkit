#!/bin/bash
# 下载 MiniMax-H3 最小量化集(~42G)。
# 真正的逻辑在跨平台的 download_models.py(Win/Linux/mac 通用、断点续传、自动问 ComfyUI 要模型目录);
# 这个 .sh 只是节点 144 上的老入口,保留手感。目标目录探测不到时补一个 --dest /data2/comfyui/models。
exec python3 "$(dirname "$0")/download_models.py" --models h3 "$@"
