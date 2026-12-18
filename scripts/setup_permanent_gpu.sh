#!/usr/bin/env bash
# filmkit 常驻独立 GPU 节点一键部署脚本（适用于 AutoDL / RunPod / 内网 RTX 4090 / A100 / H100 / L40S Ubuntu 主机）
# 用法：bash setup_permanent_gpu.sh [MODEL_DIR=/data2/filmkit_models] [COMFY_PORT=8188]
set -euo pipefail

MODEL_DIR="${1:-/data2/filmkit_models}"
COMFY_PORT="${2:-8188}"
INSTALL_ROOT="${FILMKIT_GPU_ROOT:-$HOME/filmkit-gpu}"
HF_MIRROR="${HF_ENDPOINT:-https://hf-mirror.com}"

echo "=== [filmkit 常驻 GPU 节点初始化] ==="
echo "安装目录: $INSTALL_ROOT | 模型目录: $MODEL_DIR | 端口: $COMFY_PORT"

mkdir -p "$INSTALL_ROOT" "$MODEL_DIR"/{diffusion_models,text_encoders,vae,checkpoints,loras}
command -v nvidia-smi >/dev/null 2>&1 || { echo "错误：未检测到 NVIDIA GPU 驱动"; exit 1; }
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader

if [ ! -d "$INSTALL_ROOT/ComfyUI" ]; then
  git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git "$INSTALL_ROOT/ComfyUI"
fi

if [ ! -d "$INSTALL_ROOT/venv" ]; then
  python3 -m venv "$INSTALL_ROOT/venv"
fi
# shellcheck disable=SC1091
source "$INSTALL_ROOT/venv/bin/activate"
pip install -q --upgrade pip
pip install -q -r "$INSTALL_ROOT/ComfyUI/requirements.txt" huggingface_hub safetensors

# 挂载共享模型目录（优先 /data2 盘，避免系统盘爆满）
cat > "$INSTALL_ROOT/ComfyUI/extra_model_paths.yaml" <<YAML
filmkit:
  base_path: $MODEL_DIR
  diffusion_models: diffusion_models
  text_encoders: text_encoders
  vae: vae
  checkpoints: checkpoints
  loras: loras
YAML

# 安装常用加速、视频、真人表演驱动（LivePortrait）与 Wan/VACE 节点
mkdir -p "$INSTALL_ROOT/ComfyUI/custom_nodes"
for repo in \
  "https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git" \
  "https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler.git" \
  "https://github.com/welltop-cn/ComfyUI-TeaCache.git" \
  "https://github.com/kijai/ComfyUI-KJNodes.git" \
  "https://github.com/kijai/ComfyUI-LivePortraitKJ.git"; do
  name="$(basename "$repo" .git)"
  if [ ! -d "$INSTALL_ROOT/ComfyUI/custom_nodes/$name" ]; then
    git clone --depth 1 "$repo" "$INSTALL_ROOT/ComfyUI/custom_nodes/$name" || true
  fi
  if [ -f "$INSTALL_ROOT/ComfyUI/custom_nodes/$name/requirements.txt" ]; then
    pip install -q -r "$INSTALL_ROOT/ComfyUI/custom_nodes/$name/requirements.txt" || true
  fi
done

# 可选：安装 musubi-tuner 支持单角色专属 Wan/Flux LoRA 身份训练（INSTALL_MUSUBI=1 启用）
if [ "${INSTALL_MUSUBI:-0}" = "1" ] && [ ! -d "$INSTALL_ROOT/musubi-tuner" ]; then
  git clone --depth 1 https://github.com/kohya-ss/musubi-tuner.git "$INSTALL_ROOT/musubi-tuner" || true
  if [ -d "$INSTALL_ROOT/musubi-tuner" ]; then
    pip install -q -e "$INSTALL_ROOT/musubi-tuner" accelerate bitsandbytes toml || true
  fi
fi

# 可选：从 ModelScope 国内源预装 Wan 2.2 5B TI2V 模型（INSTALL_WAN22=1 启用）
if [ "${INSTALL_WAN22:-0}" = "1" ]; then
  pip install -q modelscope || true
  python3 -c "
from modelscope.hub.file_download import model_file_download
import shutil, os
base = '$MODEL_DIR'
items = [
  ('Comfy-Org/Wan_2.2_ComfyUI_Repackaged', 'split_files/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors', 'diffusion_models'),
  ('Comfy-Org/Wan_2.2_ComfyUI_Repackaged', 'split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors', 'text_encoders'),
  ('Comfy-Org/Wan_2.2_ComfyUI_Repackaged', 'split_files/vae/wan2.2_vae.safetensors', 'vae'),
]
for repo, fp, sub in items:
  dst = os.path.join(base, sub, os.path.basename(fp))
  if not os.path.exists(dst):
    p = model_file_download(model_id=repo, file_path=fp)
    shutil.copy2(p, dst)
" || true
fi

# 写入后台常驻启动脚本（支持 systemd 或 nohup 守护）
cat > "$INSTALL_ROOT/start_comfy.sh" <<SH
#!/usr/bin/env bash
set -euo pipefail
export HF_ENDPOINT="$HF_MIRROR"
source "$INSTALL_ROOT/venv/bin/activate"
cd "$INSTALL_ROOT/ComfyUI"
exec python main.py --listen 0.0.0.0 --port "$COMFY_PORT" --highvram
SH
chmod +x "$INSTALL_ROOT/start_comfy.sh"

if command -v systemctl >/dev/null 2>&1 && [ "$(id -u)" -eq 0 ]; then
  cat > /etc/systemd/system/filmkit-comfy.service <<UNIT
[Unit]
Description=filmkit Permanent ComfyUI GPU Worker
After=network.target

[Service]
Type=simple
ExecStart=$INSTALL_ROOT/start_comfy.sh
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  systemctl daemon-reload
  systemctl enable --now filmkit-comfy.service
  echo "已注册并启动 systemd 常驻服务: filmkit-comfy.service"
else
  nohup "$INSTALL_ROOT/start_comfy.sh" > "$INSTALL_ROOT/comfy.log" 2>&1 &
  echo "已在后台启动 ComfyUI（日志：$INSTALL_ROOT/comfy.log）"
fi

HOST_IP="$(hostname -I 2>/dev/null | awk '{print $1}' || echo '127.0.0.1')"
echo ""
echo "=== 部署完成！请在 filmkit 演播台 -> 设置 -> 常驻 GPU 集群池 登记以下节点 ==="
echo "ComfyUI 节点地址: http://${HOST_IP}:${COMFY_PORT}"
echo "建议能力标签: h3, seedvr2, facefusion"
