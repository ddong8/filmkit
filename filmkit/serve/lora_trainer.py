"""单角色专属身份 LoRA 训练（Soul ID 路线）与多角度训练集管理模块：
1) 零重依赖（纯 Python 标准库 + FFmpeg），在演播台本地自动裁切规范化 768x768/1024x1024 多角度人像训练集；
2) 自动生成唯一触发词（ohwx_<slug>）、逐图标注 .txt、官方 musubi-tuner (Wan 2.2 / Wan 2.1 / Flux) dataset.toml 与一键训练脚本 train_lora.sh；
3) 打包可下载训练集 bundle.zip，支持上传校验已训练的 .safetensors 权重（检查 safetensors 文件头防伪造/损坏）；
4) 当常驻 GPU 节点配置了控制通道或 SSH 主机时，支持后台远程拉起 musubi-tuner 实训并追踪进度。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

from filmkit import video as vid

_SAFE_TOKEN = re.compile(r"[^a-z0-9_]+")
_VALID_BASE_MODELS = ("wan22", "wan21", "flux", "h3")


def make_trigger_word(char_name: str, char_id: str) -> str:
    """为角色生成唯一不易与自然语言冲突的 LoRA 触发词（例如 ohwx_linzhixia）。"""
    ascii_part = _SAFE_TOKEN.sub("", (char_name or "").lower())[:14]
    if not ascii_part:
        ascii_part = re.sub(r"[^a-z0-9]", "", (char_id or "actor").lower())[:8] or "actor"
    return f"ohwx_{ascii_part}"


def validate_safetensors_bytes(data: bytes) -> dict[str, Any]:
    """纯标准库校验 .safetensors 文件二进制头（8 字节 little-endian JSON header 长度 + 合法 JSON 键表）。"""
    if len(data) < 24:
        raise ValueError("LoRA 文件过小，不是有效的 .safetensors 权重")
    header_len = struct.unpack("<Q", data[:8])[0]
    if header_len <= 2 or header_len > 32 * 1024 * 1024 or 8 + header_len > len(data):
        raise ValueError("LoRA 文件头长度异常，不是有效的 .safetensors 格式")
    try:
        header = json.loads(data[8 : 8 + header_len].decode("utf-8"))
    except Exception as e:
        raise ValueError(f"LoRA safetensors 元数据解析失败: {e}")
    if not isinstance(header, dict) or not header:
        raise ValueError("LoRA safetensors 元数据为空")
    tensor_keys = [k for k in header.keys() if k != "__metadata__"]
    if not tensor_keys:
        raise ValueError("LoRA safetensors 未包含张量权重")
    return {
        "tensors": len(tensor_keys),
        "bytes": len(data),
        "metadata": header.get("__metadata__") if isinstance(header.get("__metadata__"), dict) else {},
    }


def _normalize_training_photo(ffmpeg: str, src: Path, dst: Path, size: int = 768) -> Path:
    """用 FFmpeg 将角色多角度原照规范化为无损 PNG 训练样本（居中裁切保比例，不拉伸五官）。"""
    dst.parent.mkdir(parents=True, exist_ok=True)
    vf = f"scale={size}:{size}:force_original_aspect_ratio=increase,crop={size}:{size}"
    vid.run([
        str(ffmpeg), "-y", "-v", "error", "-i", str(src),
        "-frames:v", "1", "-vf", vf, str(dst),
    ])
    return dst


def prepare_lora_dataset(
    root: Path,
    proj: dict[str, Any],
    char: dict[str, Any],
    *,
    base_model: str = "wan22",
    trigger_word: str = "",
    rank: int = 32,
    epochs: int = 12,
    learning_rate: float = 1e-4,
    resolution: int = 768,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """构建符合 kohya-ss/musubi-tuner 官方规范的完整角色 LoRA 训练目录（规范化图片 + 逐图标注 + dataset.toml + train_lora.sh）。"""
    ff = ffmpeg or vid.find_ffmpeg(None)
    bm = base_model if base_model in _VALID_BASE_MODELS else "wan22"
    trig = (trigger_word or char.get("lora_trigger") or make_trigger_word(char.get("name", ""), char["id"])).strip()
    rank = max(8, min(128, int(rank)))
    alpha = max(4, rank // 2)
    epochs = max(4, min(40, int(epochs)))
    lr = max(1e-5, min(1e-3, float(learning_rate)))
    res = 1024 if int(resolution) >= 960 else 768

    # 汇总角色主定妆照 + 多角度扩充照
    photo_rels: list[str] = []
    if char.get("reference_path"):
        photo_rels.append(str(char["reference_path"]).strip())
    raw_ds = char.get("lora_dataset") or []
    for p in raw_ds:
        ps = str(p or "").strip()
        if ps and ps not in photo_rels:
            photo_rels.append(ps)

    valid_srcs: list[Path] = []
    for rel in photo_rels:
        ap = (Path(root) / rel.lstrip("/")).resolve()
        if ap.is_file():
            valid_srcs.append(ap)
    if not valid_srcs:
        raise ValueError("该角色尚无任何参考照，请先上传或生成至少 1 张清晰正脸定妆照（推荐 6~15 张多角度照）")

    ds_rel = f"assets/{proj['slug']}/lora_datasets/{char['id']}"
    ds_dir = (Path(root) / ds_rel).resolve()
    img_dir = ds_dir / "images"
    if img_dir.exists():
        shutil.rmtree(img_dir, ignore_errors=True)
    img_dir.mkdir(parents=True, exist_ok=True)

    look_desc = str(char.get("look") or "").strip()
    base_caption = f"{trig}, photorealistic natural Chinese person, authentic skin texture, {look_desc}".strip(", ")

    prepared_files: list[str] = []
    for idx, src in enumerate(valid_srcs, 1):
        out_img = img_dir / f"sample_{idx:03d}.png"
        _normalize_training_photo(ff, src, out_img, size=res)
        (img_dir / f"sample_{idx:03d}.txt").write_text(base_caption + "\n", encoding="utf-8")
        prepared_files.append(out_img.name)

    # 生成官方 musubi-tuner dataset.toml
    dataset_toml = (
        "[general]\n"
        f"resolution = [{res}, {res}]\n"
        'caption_extension = ".txt"\n'
        "batch_size = 1\n"
        "enable_bucket = true\n"
        "bucket_no_upscale = false\n\n"
        "[[datasets]]\n"
        f'image_directory = "{img_dir.as_posix()}"\n'
        f'cache_directory = "{(ds_dir / "cache").as_posix()}"\n'
        "num_repeats = 4\n"
    )
    toml_path = ds_dir / "dataset.toml"
    toml_path.write_text(dataset_toml, encoding="utf-8")

    from filmkit.serve.security import sanitize_shell_comment

    safe_char_name = sanitize_shell_comment(char.get("name", char["id"]))
    safe_trig = sanitize_shell_comment(trig)
    output_name = re.sub(r"[^A-Za-z0-9._-]", "_", f"{proj['slug']}_{char['id']}_{bm}_lora")
    model_flag = (
        "--dit \"$MODEL_DIR/diffusion_models/wan2.2_ti2v_5B_fp16.safetensors\" --task ti2v-5B"
        if bm == "wan22"
        else "--dit \"$MODEL_DIR/diffusion_models/wan2.1_i2v_720p_14B_fp8_e4m3fn.safetensors\" --task i2v-14B"
    )
    vae_name = "wan2.2_vae.safetensors" if bm == "wan22" else "wan_2.1_vae.safetensors"
    train_script = f"""#!/usr/bin/env bash
# filmkit 单角色专属身份 LoRA 一键训练脚本（基于 kohya-ss/musubi-tuner）
# 角色: {safe_char_name} | 触发词: {safe_trig} | 样本数: {len(prepared_files)} 张
set -euo pipefail
MUSUBI_DIR="${{MUSUBI_DIR:-$HOME/filmkit-gpu/musubi-tuner}}"
MODEL_DIR="${{MODEL_DIR:-/data2/filmkit_models}}"
DATASET_TOML="${{DATASET_TOML:-$(cd "$(dirname "$0")" && pwd)/dataset.toml}}"
OUT_DIR="${{OUT_DIR:-$MODEL_DIR/loras}}"
mkdir -p "$OUT_DIR"

cd "$MUSUBI_DIR"
python wan_cache_latents.py --dataset_config "$DATASET_TOML" --vae "$MODEL_DIR/vae/{vae_name}"
python wan_cache_text_encoder_outputs.py --dataset_config "$DATASET_TOML" --t5 "$MODEL_DIR/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors"

accelerate launch --num_cpu_threads_per_process 2 --mixed_precision bf16 wan_train_network.py \\
  {model_flag} \\
  --dataset_config "$DATASET_TOML" \\
  --network_module networks.lora_wan \\
  --network_dim {rank} \\
  --network_alpha {alpha} \\
  --optimizer_type adamw8bit \\
  --learning_rate {lr:.6g} \\
  --lr_scheduler cosine \\
  --max_train_epochs {epochs} \\
  --mixed_precision bf16 \\
  --save_precision bf16 \\
  --sdpa \\
  --output_dir "$OUT_DIR" \\
  --output_name "{output_name}"

echo "DONE: $OUT_DIR/{output_name}.safetensors"
"""
    script_path = ds_dir / "train_lora.sh"
    script_path.write_text(train_script, encoding="utf-8")
    try:
        script_path.chmod(0o755)
    except OSError:
        pass

    return {
        "dataset_dir": ds_rel,
        "abs_dir": str(ds_dir),
        "sample_count": len(prepared_files),
        "samples": prepared_files,
        "trigger_word": trig,
        "base_model": bm,
        "rank": rank,
        "epochs": epochs,
        "learning_rate": lr,
        "output_lora_name": f"{output_name}.safetensors",
        "dataset_toml": str(toml_path),
        "train_script": str(script_path),
        "command_script": train_script,
    }


def build_lora_bundle_zip(dataset_dir: Path, out_zip: Path) -> Path:
    """将归一化训练集、标注文本、dataset.toml 与一键 train_lora.sh 打包为可下载 zip（供任意 AutoDL/RunPod 4090 即下即训）。"""
    dataset_dir = Path(dataset_dir)
    if not dataset_dir.is_dir():
        raise FileNotFoundError("角色 LoRA 训练集目录不存在，请先构建训练集")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(dataset_dir.rglob("*")):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".txt", ".toml", ".sh"):
                zf.write(p, arcname=p.relative_to(dataset_dir).as_posix())
    return out_zip


def try_remote_ssh_train(
    ssh_host: str,
    ssh_user: str,
    ssh_port: int,
    dataset_dir: Path,
    output_lora_name: str,
    local_lora_dst: Path,
    *,
    ssh_key_path: str = "",
    timeout: int = 3600,
) -> tuple[bool, str]:
    """当常驻 GPU 节点配置了 SSH 主机时，自动同步训练集、远端执行 train_lora.sh 并将产出的 .safetensors 拉回本地。"""
    safe_host = ssh_host.strip()
    safe_user = (ssh_user or "root").strip()
    if not safe_host or safe_host.startswith("-") or safe_user.startswith("-"):
        return False, "非法 SSH 主机或用户名（不得以 '-' 开头）"
    if not re.match(r"^[A-Za-z0-9._:-]+$", safe_host) or not re.match(r"^[A-Za-z0-9._-]+$", safe_user):
        return False, "SSH 主机或用户名包含非法字符"
    if not shutil.which("ssh") or not shutil.which("scp"):
        return False, "当前环境缺少 ssh/scp 命令"
    host_check = os.getenv("FILMKIT_SSH_STRICT_HOST_KEY", "accept-new").strip() or "accept-new"
    key_args = ["-i", ssh_key_path] if ssh_key_path.strip() else []
    dest = f"{safe_user}@{safe_host}"
    base_ssh = [
        "ssh", "-o", "BatchMode=yes", "-o", f"StrictHostKeyChecking={host_check}",
        "-p", str(int(ssh_port or 22)), *key_args, "--", dest,
    ]
    remote_dir = f"/tmp/filmkit_lora_{int(time.time())}"
    safe_out_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(output_lora_name).name)
    try:
        subprocess.run([*base_ssh, f"mkdir -p {remote_dir}"], check=True, timeout=30, capture_output=True)
        scp_cmd = [
            "scp", "-r", "-o", "BatchMode=yes", "-o", f"StrictHostKeyChecking={host_check}",
            "-P", str(int(ssh_port or 22)), *key_args, "--",
            str(dataset_dir) + "/.", f"{dest}:{remote_dir}/",
        ]
        subprocess.run(scp_cmd, check=True, timeout=120, capture_output=True)
        # 在远端重写 dataset.toml 内 image_directory/cache_directory 为远端路径后执行
        run_cmd = (
            f"sed -i 's|image_directory = .*|image_directory = \"{remote_dir}/images\"|g' {remote_dir}/dataset.toml && "
            f"sed -i 's|cache_directory = .*|cache_directory = \"{remote_dir}/cache\"|g' {remote_dir}/dataset.toml && "
            f"bash {remote_dir}/train_lora.sh"
        )
        proc = subprocess.run([*base_ssh, run_cmd], timeout=timeout, capture_output=True, text=True)
        if proc.returncode != 0:
            return False, (proc.stderr or proc.stdout or "远端训练脚本非零退出")[-800:]
        local_lora_dst.parent.mkdir(parents=True, exist_ok=True)
        scp_back = [
            "scp", "-o", "BatchMode=yes", "-o", f"StrictHostKeyChecking={host_check}",
            "-P", str(int(ssh_port or 22)), *key_args, "--",
            f"{dest}:/data2/filmkit_models/loras/{safe_out_name}",
            str(local_lora_dst),
        ]
        subprocess.run(scp_back, check=True, timeout=180, capture_output=True)
        return True, (proc.stdout or "远端 LoRA 训练并回传成功")[-800:]
    except Exception as exc:
        return False, str(exc)[:600]
