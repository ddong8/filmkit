#!/usr/bin/env python3
"""InfiniteTalk 口型权重下载器:多镜像竞速 + 断点续传。

用法:python download_infinitetalk.py   (可重复运行,已下完的文件自动跳过)
下载完成写 F:/ComfyUI/models/_infinitetalk_ready 标记文件。
"""
import os
import sys
import time
import urllib.request

MODELS = {
    "Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors": (
        ["https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors",
         "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/Wan2_1-I2V-14B-480P_fp8_e4m3fn.safetensors"],
        "F:/ComfyUI/models/diffusion_models"),
    "Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors": (
        ["https://huggingface.co/Kijai/WanVideo_comfy_fp8_scaled/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors",
         "https://hf-mirror.com/Kijai/WanVideo_comfy_fp8_scaled/resolve/main/InfiniteTalk/Wan2_1-InfiniteTalk-Single_fp8_e4m3fn_scaled_KJ.safetensors"],
        "F:/ComfyUI/models/diffusion_models"),
    "MelBandRoformer_fp16.safetensors": (
        ["https://huggingface.co/Kijai/MelBandRoFormer_comfy/resolve/main/MelBandRoformer_fp16.safetensors",
         "https://hf-mirror.com/Kijai/MelBandRoFormer_comfy/resolve/main/MelBandRoformer_fp16.safetensors"],
        "F:/ComfyUI/models/diffusion_models"),
    "Wan2_1_VAE_bf16.safetensors": (
        ["https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Wan2_1_VAE_bf16.safetensors",
         "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/Wan2_1_VAE_bf16.safetensors"],
        "F:/ComfyUI/models/vae"),
    "clip_vision_h.safetensors": (
        ["https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/clip_vision/clip_vision_h.safetensors",
         "https://hf-mirror.com/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/clip_vision/clip_vision_h.safetensors"],
        "F:/ComfyUI/models/clip_vision"),
    "umt5-xxl-enc-bf16.safetensors": (
        ["https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/umt5-xxl-enc-bf16.safetensors",
         "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/umt5-xxl-enc-bf16.safetensors"],
        "F:/ComfyUI/models/text_encoders"),
    "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors": (
        ["https://huggingface.co/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors",
         "https://hf-mirror.com/Kijai/WanVideo_comfy/resolve/main/Lightx2v/lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors"],
        "F:/ComfyUI/models/loras"),
}

CHUNK = 8 * 1024 * 1024          # 8MB 一块
PROGRESS_EVERY = 30              # 每 30 秒打一次进度
MAX_RETRY = 8


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def total_size(url):
    req = urllib.request.Request(url, method="HEAD")
    req.add_header("User-Agent", "Mozilla/5.0")
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers.get("Content-Length", 0))


def head_any(urls):
    last = None
    for url in urls:
        try:
            return total_size(url), url
        except Exception as e:
            last = f"{url} -> {e}"
    raise RuntimeError("所有源都探不到大小:" + last)


def download_one(name, urls, folder):
    os.makedirs(folder, exist_ok=True)
    final = os.path.join(folder, name)
    part = final + ".part"
    size, live_url = head_any(urls)
    if os.path.isfile(final) and os.path.getsize(final) == size:
        log(f"{name}: 已完整,跳过")
        return
    if os.path.isfile(final) and os.path.getsize(final) != size:
        os.remove(final)
    have = os.path.getsize(part) if os.path.isfile(part) else 0
    if have > 0:
        log(f"{name}: 断点续传,已下 {have // 1024 // 1024}MB / {size // 1024 // 1024}MB")

    retry_count = 0
    urls_try = [live_url] + [u for u in urls if u != live_url]
    while have < size:
        try:
            req = urllib.request.Request(urls_try[0])
            req.add_header("Range", f"bytes={have}-")
            req.add_header("User-Agent", "Mozilla/5.0")
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab") as f:
                last_print = time.time()
                while True:
                    chunk = r.read(CHUNK)
                    if not chunk:
                        break
                    f.write(chunk)
                    have += len(chunk)
                    now = time.time()
                    if now - last_print >= PROGRESS_EVERY:
                        last_print = now
                        log(f"{name}: {have // 1024 // 1024}MB / {size // 1024 // 1024}MB "
                            f"({have * 100 // size}%)")
            log(f"{name}: 下载完成 {size // 1024 // 1024}MB")
            os.replace(part, final)
            return
        except Exception as e:
            retry_count += 1
            # 换下一个源重试
            urls_try = urls_try[1:] + urls_try[:1]
            log(f"{name}: 断流({e}),重试 {retry_count}/{MAX_RETRY} 换源续传…")
            if retry_count > MAX_RETRY:
                raise
            time.sleep(5)


def main():
    ok = True
    for name, (urls, folder) in MODELS.items():
        try:
            download_one(name, urls, folder)
        except Exception as e:
            ok = False
            log(f"{name}: 失败 —— {e}")
    if ok:
        with open("F:/ComfyUI/models/_infinitetalk_ready", "w") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S"))
        log("=== 全部下载完成 ===")
    else:
        log("=== 有文件未完成,重跑本脚本即可断点续传 ===")
        sys.exit(1)


if __name__ == "__main__":
    main()
