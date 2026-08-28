#!/usr/bin/env python3
"""跨平台下模型:H3(生成)+ SeedVR2(超分)。Windows / Linux / macOS 通用,断点续传。

    python scripts/download_models.py --models h3,seedvr2            # 目标目录问 ComfyUI 要
    python scripts/download_models.py --models seedvr2 --dit 3b_int8 # 显存小就用 3B
    python scripts/download_models.py --models h3 --dest F:/ComfyUI/models --source hf

国内默认走 ModelScope(快);--source hf / hf-mirror 切换。
"""
import argparse
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from filmkit.comfy import ComfyClient, ComfyError  # noqa: E402

SOURCES = {
    "modelscope": "https://www.modelscope.cn/models/{repo}/resolve/master/{path}",
    "hf": "https://huggingface.co/{repo}/resolve/main/{path}",
    "hf-mirror": "https://hf-mirror.com/{repo}/resolve/main/{path}",
}
H3_REPO = "Comfy-Org/MiniMax-H3"
SEEDVR2_REPO = "Comfy-Org/SeedVR2"

H3_DIFFUSION = {
    "pruned_int8": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",   # ~21G,稳,推荐
    "int8": "minimax_h3_fl2va_int8_convrot.safetensors",                 # ~34G,更高画质更吃显存
    "pruned_fp8": "minimax_h3_fl2va_pruned_fp8_scaled.safetensors",
}
H3_ENCODER = {
    "nvfp4": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",             # ~16G,省显存
    "int8": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",           # ~32G,更高精度
}
SEEDVR2_DIT = {
    "7b_int8": "seedvr2_7b_int8_convrot.safetensors",   # ~8G,画质最好
    "3b_int8": "seedvr2_3b_int8_convrot.safetensors",   # ~4G,显存紧张用这个
    "7b_sharp_int8": "seedvr2_7b_sharp_int8_convrot.safetensors",
    "7b_fp8": "seedvr2_7b_fp8_e4m3fn.safetensors",
    "3b_fp8": "seedvr2_3b_fp8_e4m3fn.safetensors",
    # fp16 是画质最优档,但权重 16.5G(int8 的两倍)。24G 卡装不下(超分峰值会到 ~28G),
    # 48G 卡才跑得动 —— 节点 144 实测可用。sharp 变体细节更狠,风景好、人脸可能发塑料感。
    "7b_fp16": "seedvr2_7b_fp16.safetensors",
    "3b_fp16": "seedvr2_3b_fp16.safetensors",
    "7b_sharp_fp16": "seedvr2_7b_sharp_fp16.safetensors",
    "7b_sharp_fp8": "seedvr2_7b_sharp_fp8_e4m3fn.safetensors",
}


def say(*args, **kwargs):
    """下大文件常被重定向到日志(`> dl.log &`),不 flush 的话半天看不到一行。"""
    kwargs.setdefault("flush", True)
    print(*args, **kwargs)


def human(n):
    for unit in ("B", "K", "M", "G"):
        if abs(n) < 1024 or unit == "G":
            return f"{n:.1f}{unit}"
        n /= 1024


def detect_models_dir(host=None):
    """问 ComfyUI 它的模型目录在哪:从 /system_stats 的 argv 里挖 extra-model-paths 配置再读 base_path。

    只在 ComfyUI 和本脚本同机时有效(要能读到那个 yaml);跨机器就老老实实给 --dest。
    """
    client = ComfyClient.discover(host)
    argv = ((client.system_stats() or {}).get("system", {}) or {}).get("argv", []) or []
    configs = [argv[i + 1] for i, a in enumerate(argv)
               if a == "--extra-model-paths-config" and i + 1 < len(argv)]
    # ComfyUI 根目录旁边默认也可能有一份 extra_model_paths.yaml(argv[0] 是 main.py)
    main_py = Path(argv[0]) if argv else None
    if main_py and main_py.name == "main.py" and main_py.is_file():
        configs.append(str(main_py.parent / "extra_model_paths.yaml"))
    for config in configs:
        path = Path(config)
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in re.finditer(r"^\s*base_path:\s*['\"]?(.+?)['\"]?\s*$", text, re.M):
            base = Path(match.group(1))
            if base.is_dir():
                return base
    if main_py and main_py.name == "main.py" and (main_py.parent / "models").is_dir():
        return main_py.parent / "models"
    raise SystemExit("没法自动定位 ComfyUI 的模型目录(ComfyUI 可能在另一台机器上)。"
                     "用 --dest 指定,比如 --dest F:/ComfyUI/models")


def download(url, dest, retries=3):
    """带 Range 断点续传的下载。已经完整的就跳过。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    for attempt in range(1, retries + 1):
        done = dest.stat().st_size if dest.is_file() else 0
        request = urllib.request.Request(url, headers={"User-Agent": "filmkit"})
        if done:
            request.add_header("Range", f"bytes={done}-")
        try:
            with urllib.request.urlopen(request, timeout=60) as resp:
                if done and resp.status != 206:
                    done = 0  # 服务端不支持续传,从头来
                total = int(resp.headers.get("Content-Length", 0)) + done
                if done and resp.status == 416:
                    return dest
                mode = "ab" if done else "wb"
                last = time.time()
                with open(dest, mode) as fh:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if time.time() - last > 5:
                            last = time.time()
                            pct = f"{done / total * 100:5.1f}%" if total else "  ?  "
                            say(f"\r    {pct}  {human(done)}/{human(total) if total else '?'}",
                                end="")
            say(f"\r    完成 {human(dest.stat().st_size)}                    ")
            return dest
        except urllib.error.HTTPError as e:
            if e.code == 416:  # 已经下完了
                say(f"\r    已完整 {human(dest.stat().st_size)}")
                return dest
            say(f"\r    HTTP {e.code}(第 {attempt}/{retries} 次)")
        except (urllib.error.URLError, OSError) as e:
            say(f"\r    断了: {e}(第 {attempt}/{retries} 次)")
        if attempt < retries:
            time.sleep(3)
    raise SystemExit(f"下载失败: {url}")


def plan(args):
    """要下哪些 (repo, 仓库内路径, 落地相对路径)。"""
    items = []
    models = {m.strip() for m in args.models.split(",") if m.strip()}
    if "h3" in models:
        items += [
            (H3_REPO, f"diffusion_models/{H3_DIFFUSION[args.diffusion]}"),
            (H3_REPO, f"text_encoders/{H3_ENCODER[args.encoder]}"),
            (H3_REPO, "vae/minimax_h3_video_vae_fp16.safetensors"),
            (H3_REPO, "vae/minimax_h3_audio_vae_fp32.safetensors"),
        ]
    if "seedvr2" in models:
        items += [
            (SEEDVR2_REPO, f"diffusion_models/{SEEDVR2_DIT[args.dit]}"),
            (SEEDVR2_REPO, "vae/ema_vae_fp16.safetensors"),
        ]
    if not items:
        raise SystemExit("--models 只认 h3 / seedvr2(可逗号并列)")
    return items


def main():
    parser = argparse.ArgumentParser(description="下 H3 / SeedVR2 权重到 ComfyUI 的模型目录")
    parser.add_argument("--models", default="h3,seedvr2", help="h3 / seedvr2,逗号并列")
    parser.add_argument("--dest", help="ComfyUI 的 models 目录;不给就问 ComfyUI 要")
    parser.add_argument("--host", help="ComfyUI 地址(配合自动探测)")
    parser.add_argument("--source", default="modelscope", choices=list(SOURCES),
                        help="下载源,默认 modelscope(国内快)")
    parser.add_argument("--diffusion", default="pruned_int8", choices=list(H3_DIFFUSION))
    parser.add_argument("--encoder", default="nvfp4", choices=list(H3_ENCODER))
    parser.add_argument("--dit", default="7b_int8", choices=list(SEEDVR2_DIT))
    parser.add_argument("--dry-run", action="store_true", help="只打印要下什么")
    args = parser.parse_args()

    items = plan(args)
    if args.dest:
        dest_root = Path(args.dest)
    else:
        try:
            dest_root = detect_models_dir(args.host)
        except ComfyError as e:
            raise SystemExit(f"{e}\n(也可以直接 --dest /路径/到/ComfyUI/models)")
        say(f"目标目录(问 ComfyUI 要到的): {dest_root}")

    template = SOURCES[args.source]
    for repo, path in items:
        url = template.format(repo=repo, path=path)
        dest = dest_root / path
        say(f"  {path}")
        if args.dry_run:
            say(f"    <- {url}")
            continue
        download(url, dest)
    say("全部完成。ComfyUI 会在下次列模型时看到它们(必要时刷新页面)。")


if __name__ == "__main__":
    main()
