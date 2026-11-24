"""渲染脚本之间逐字重复的小工具，集中放在这里（2026-11-24 从各剧集脚本抽出）。"""
from __future__ import annotations

import os
import subprocess


def _kube_pod() -> tuple[str, str]:
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    return kube, pod


def _build_env_check_code() -> str:
    return (
        "import json, shutil, torch\n"
        "has_gpu = bool(torch.cuda.is_available())\n"
        "gpu = torch.cuda.get_device_name(0) if has_gpu else ''\n"
        "cap = list(torch.cuda.get_device_capability(0)) if has_gpu else []\n"
        "vram_free, vram_total = (0.0, 0.0)\n"
        "cuda_ok = False\n"
        "cuda_err = ''\n"
        "if has_gpu:\n"
        "    try:\n"
        "        free_b, total_b = torch.cuda.mem_get_info(0)\n"
        "        vram_free, vram_total = round(free_b / 1024**3, 1), round(total_b / 1024**3, 1)\n"
        "        x = torch.zeros(1, device='cuda'); _ = (x + 1).item(); cuda_ok = True\n"
        "    except Exception as e:\n"
        "        cuda_err = str(e)[:200]\n"
        "info = {\n"
        "    'has_gpu': has_gpu, 'gpu': gpu, 'cap': cap, 'cuda_ok': cuda_ok, 'cuda_err': cuda_err,\n"
        "    'torch': torch.__version__, 'cuda': torch.version.cuda,\n"
        "    'vram_total_gb': vram_total, 'vram_free_gb': vram_free,\n"
        "    'disk_free_gb': round(shutil.disk_usage('/content').free / 1024**3, 1),\n"
        "}\n"
        "print('FILMKIT_ENV:' + json.dumps(info), flush=True)\n"
    )


def _build_env_and_blackwell_check_code() -> str:
    return (
        "import json, shutil, torch\n"
        "has_gpu = bool(torch.cuda.is_available())\n"
        "gpu = torch.cuda.get_device_name(0) if has_gpu else ''\n"
        "cap = list(torch.cuda.get_device_capability(0)) if has_gpu else []\n"
        "vram_free, vram_total = (0.0, 0.0)\n"
        "cuda_ok = False\n"
        "cuda_err = ''\n"
        "if has_gpu:\n"
        "    try:\n"
        "        free_b, total_b = torch.cuda.mem_get_info(0)\n"
        "        vram_free, vram_total = round(free_b / 1024**3, 1), round(total_b / 1024**3, 1)\n"
        "        x = torch.zeros(1, device='cuda'); _ = (x + 1).item(); cuda_ok = True\n"
        "    except Exception as e:\n"
        "        cuda_err = str(e)[:200]\n"
        "info = {\n"
        "    'has_gpu': has_gpu, 'gpu': gpu, 'cap': cap, 'cuda_ok': cuda_ok, 'cuda_err': cuda_err,\n"
        "    'torch': torch.__version__, 'cuda': torch.version.cuda,\n"
        "    'vram_total_gb': vram_total, 'vram_free_gb': vram_free,\n"
        "    'disk_free_gb': round(shutil.disk_usage('/content').free / 1024**3, 1),\n"
        "}\n"
        "print('FILMKIT_ENV:' + json.dumps(info), flush=True)\n"
    )
