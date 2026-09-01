#!/usr/bin/env python3
"""InfiniteTalk (Wan2.1-14B 口型) 权重下载器 —— modelScope 国内源(快)。

背景: HF 代理只有 ~1MB/s, 而 modelScope 实测 ~25MB/s(快 25 倍)。
所有权重都从 Kijai 的 modelScope 镜像下载, 文件名与 WanVideoWrapper
官方 V2V InfiniteTalk workflow 要的 _scaled_KJ fp8 版完全一致。

用法: python download_infinitetalk_ms.py
断点续传: 下到 .part, 完成后改名; 重跑自动续传。
完成后写 F:/ComfyUI/models/_infinitetalk_ms_ready 标记。
"""
import os
import sys
import time
import urllib.request
import urllib.error

MODELS_ROOT = r"F:/ComfyUI/models"
# modelScope resolve URL: 会自动 302 到 CDN, urllib 默认跟随重定向
def ms_url(owner_repo, path, revision="master"):
    owner, repo = owner_repo.split("/", 1)
    return f"https://modelscope.cn/models/{owner}/{repo}/resolve/{revision}/{path}"

# (modelScope 仓库, 仓库内路径, 目标子目录, 落地文件名, 预期MB)
FILES = [
    # base 主模型 14B I2V 480P fp8 scaled (WanVideoModelLoader 扫 diffusion_models)
    ("Kijai/WanVideo_comfy_fp8_scaled",
     "I2V/Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors",
     "diffusion_models", "Wan2_1-I2V-14B-480P_fp8_e4m3fn_scaled_KJ.safetensors", 15872),
    # InfiniteTalk single talk 权重 (MultiTalkModelLoader)
    ("Kijai/WanVideo_comfy_fp8_scaled",
     "InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors",
     "diffusion_models", "Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors", 2587),
    # 声码器人声分离 (MelBandRoFormerModelLoader, 放 diffusion_models)
    ("Kijai/MelBandRoFormer_comfy", "MelBandRoformer_fp16.safetensors",
     "diffusion_models", "MelBandRoformer_fp16.safetensors", 435),
    # VAE (WanVideoVAELoader)
    ("Kijai/WanVideo_comfy", "Wan2_1_VAE_bf16.safetensors",
     "vae", "Wan2_1_VAE_bf16.safetensors", 242),
    # CLIP vision (CLIPVisionLoader, open-clip ViT-H-14 == clip_vision_h)
    ("Kijai/WanVideo_comfy", "open-clip-xlm-roberta-large-vit-huge-14_visual_fp16.safetensors",
     "clip_vision", "clip_vision_h.safetensors", 1205),
    # T5 文本编码器 (WanVideoTextEncodeCached)
    ("Kijai/WanVideo_comfy", "umt5-xxl-enc-bf16.safetensors",
     "text_encoders", "umt5-xxl-enc-bf16.safetensors", 10835),
    # lightx2v 4步蒸馏 LoRA (WanVideoLoraSelect)
    ("Kijai/WanVideo_comfy", "Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
     "loras", "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", 703),
    # 中文 wav2vec (Wav2VecModelLoader, 放 models/wav2vec2)
    ("Kijai/wav2vec2_safetensors", "wav2vec2-chinese-base_fp16.safetensors",
     "wav2vec2", "wav2vec2-chinese-base_fp16.safetensors", 181),
]


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def download_one(url, dest, expected_mb):
    part = dest + ".part"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    # 已完成
    if os.path.isfile(dest):
        log(f"  跳过(已完成): {os.path.basename(dest)}")
        return
    have = os.path.getsize(part) if os.path.isfile(part) else 0
    if expected_mb and have >= expected_mb * 1048576 * 0.999:
        os.rename(part, dest)
        log(f"  跳过(已续满): {os.path.basename(dest)}")
        return
    last_print = 0.0
    while True:
        req = urllib.request.Request(url, headers={"User-Agent": "filmkit/1.0"})
        if have > 0:
            req.add_header("Range", f"bytes={have}-")
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 416:  # 范围无效(已下完)
                if os.path.isfile(part) and os.path.getsize(part) >= (expected_mb or 0) * 1048576 * 0.999:
                    os.rename(part, dest)
                    log(f"  完成(补尾): {os.path.basename(dest)}")
                    return
                log(f"  416 但未满, 重头下: {os.path.basename(dest)}")
                if os.path.isfile(part):
                    os.remove(part)
                have = 0
                continue
            raise
        if have > 0 and resp.status != 206:
            # 服务器不支持断点, 重头
            if os.path.isfile(part):
                os.remove(part)
            have = 0
        mode = "ab" if (have > 0 and resp.status == 206) else "wb"
        if mode == "wb":
            have = 0
        with open(part, mode) as f:
            while True:
                chunk = resp.read(1024 * 1024)  # 1MB 块
                if not chunk:
                    break
                f.write(chunk)
                have += len(chunk)
                now = time.time()
                if now - last_print > 30:
                    pct = (have / (expected_mb * 1048576) * 100) if expected_mb else 0
                    log(f"  {os.path.basename(dest)}: {have//1048576}MB"
                        + (f" / {expected_mb}MB ({pct:.0f}%)" if expected_mb else ""))
                    last_print = now
        resp.close()
    if os.path.getsize(part) >= (expected_mb or 0) * 1048576 * 0.999 or not expected_mb:
        os.rename(part, dest)
        log(f"  完成: {os.path.basename(dest)} ({os.path.getsize(dest)//1048576}MB)")
        return
    log(f"  ! {os.path.basename(dest)} 下载中断于 {have//1048576}MB, 重跑续传")


def main():
    total = sum(f[4] for f in FILES)
    log(f"modelScope 下载 InfiniteTalk 权重, 共 {len(FILES)} 文件 ~{total}MB")
    for i, (repo, path, subdir, name, mb) in enumerate(FILES, 1):
        dest = os.path.join(MODELS_ROOT, subdir, name)
        log(f"[{i}/{len(FILES)}] {name} ({mb}MB) <- {repo}/{path}")
        download_one(ms_url(repo, path), dest, mb)
    marker = os.path.join(MODELS_ROOT, "_infinitetalk_ms_ready")
    with open(marker, "w") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
    log("=== 全部完成, 标记 " + marker + " ===")


if __name__ == "__main__":
    main()
