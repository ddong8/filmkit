"""filmkit setup:环境/权重/插件一次性自检,缺什么报什么、给下载命令。

用法: python make_film.py setup [--host 127.0.0.1:8188]

检查项:
  1. ComfyUI 可达 + 版本(>=0.33)+ 口型插件节点(WanVideoModelLoader)
  2. ffmpeg / ffprobe 在 PATH
  3. 按 models.yaml 清单逐组核对权重文件(问 ComfyUI 要真实模型根目录)
  4. CosyVoice 独立 venv + 模型(tts: cosyvoice 才需要)

只读,不改任何东西。退出码 0=全绿 / 1=有缺。
"""
import os
import re
import sys
from pathlib import Path

import yaml

from .comfy import ComfyClient, ComfyError
from . import video as vid

MANIFEST = Path(__file__).parent / "models.yaml"


def _load_manifest():
    return yaml.safe_load(MANIFEST.read_text(encoding="utf-8"))


def detect_models_root(client, fallback=None):
    """问 ComfyUI 模型根目录:从 /system_stats 的 argv 挖 extra-model-paths 配置读 base_path。

    跨机器部署时 ComfyUI 与本脚本不同机,读不到那个 yaml——退回 $COMFY_MODELS_DIR /
    manifest 里的 defaults.root。
    """
    argv = ((client.system_stats() or {}).get("system", {}) or {}).get("argv", []) or []
    configs = [argv[i + 1] for i, a in enumerate(argv)
               if a == "--extra-model-paths-config" and i + 1 < len(argv)]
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
    if main_py and (main_py.parent / "models").is_dir():
        return main_py.parent / "models"
    env = os.environ.get("COMFY_MODELS_DIR")
    if env and Path(env).is_dir():
        return Path(env)
    return Path(fallback) if fallback else None


def _check_file(root, spec):
    """返回 (ok, why):ok=文件在;why=缺时的原因或空。size_gb 存在时大小偏差 >15% 视为可疑。"""
    name = spec["name"]
    if spec.get("is_dir"):
        p = (root / spec.get("dir", "")) / name if spec.get("dir") else root / name
        if p.is_dir():
            return True, ""
        return False, f"目录不存在: {p}"
    p = root / spec["dir"] / name
    if p.is_file():
        hint = ""
        if spec.get("size_gb"):
            actual = p.stat().st_size / 1024 ** 3
            if actual < spec["size_gb"] * 0.85:
                hint = f"(文件只有 {actual:.1f}G,预期 ~{spec['size_gb']}G,疑似下残)"
        return True, hint
    alts = spec.get("alternatives") or []
    for alt in alts:
        if (root / spec["dir"] / alt).is_file():
            return True, f"(用的替代档 {alt})"
    return False, f"缺 {spec['dir']}/{name}"


def run_setup(host=None):
    man = _load_manifest()
    default_root = (man.get("defaults") or {}).get("root")
    runtime = man.get("runtime") or {}
    problems, ok_count = [], 0

    def ok(label, detail=""):
        nonlocal ok_count
        ok_count += 1
        print(f"  [OK] {label}" + (f"  ({detail})" if detail else ""))

    def bad(label, fix=""):
        problems.append(label)
        print(f"  [缺] {label}" + (f"\n        -> {fix}" if fix else ""))

    print("=== filmkit setup ===")

    # ---- 1. 运行时 ----
    print("运行时:")
    try:
        ffmpeg = vid.find_ffmpeg(None)
        ffprobe = vid.find_ffprobe(ffmpeg)
        ok("ffmpeg/ffprobe", f"{Path(ffmpeg).name}")
    except vid.FFmpegError as e:
        ffmpeg = ffprobe = None
        bad("ffmpeg/ffprobe", "装一个 ffmpeg 并保证 ffmpeg+ffprobe 都在 PATH(WinGet: winget install Gyan.FFmpeg)")

    # ---- 2. ComfyUI ----
    client = None
    root = None
    print("ComfyUI:")
    try:
        client = ComfyClient.discover(host)
    except ComfyError as e:
        bad("ComfyUI 服务", f"{e} —— 先启动 ComfyUI")
    if client:
        stats = client.system_stats() or {}
        ver = (stats.get("system", {}) or {}).get("comfyui_version", "?")
        min_ver = str((runtime.get("comfyui") or {}).get("min_version", "0.33"))
        try:
            v_ok = tuple(int(x) for x in str(ver).split(".")[:2]) >= tuple(int(x) for x in min_ver.split("."))
        except ValueError:
            v_ok = True
        if v_ok:
            ok(f"ComfyUI v{ver}", f"@ {client.host}")
        else:
            bad(f"ComfyUI v{ver}", f"需 >= {min_ver}(LTX-2.5/SeedVR2 节点依赖),升级 ComfyUI")
        plugin_node = (runtime.get("plugin") or {}).get("node_check")
        if plugin_node and not client.has_node(plugin_node):
            bad("口型插件节点 " + plugin_node,
                "装 ComfyUI-WanVideoWrapper(Kijai)后重启 ComfyUI,见 docs/gotchas.md 口型章")
        elif plugin_node:
            ok(f"插件节点 {plugin_node}")
        root = detect_models_root(client, default_root)
        if root:
            ok("模型根目录", str(root))
        else:
            root = None
            bad("模型根目录", "问不到也没给 —— 设环境变量 COMFY_MODELS_DIR 指向 ComfyUI/models")

    # ---- 3. 权重清单 ----
    print("权重清单 (filmkit/models.yaml):")
    cv_cfg = (man.get("runtime") or {}).get("cosyvoice_venv") or {}
    cv_dir = Path(cv_cfg.get("path", "")) if cv_cfg.get("path") else None
    if root is not None:
        for key, group in (man.get("groups") or {}).items():
            # location: cosyvoice 的模型在独立 venv 目录下,不在 ComfyUI models 里
            check_root = root
            if group.get("location") == "cosyvoice":
                if not (cv_dir and cv_dir.is_dir()):
                    bad(f"{group['label']} ({key})", f"CosyVoice 目录不存在 {cv_dir}(tts: cosyvoice 需要,edge-tts 用户忽略)")
                    continue
                check_root = cv_dir / "pretrained_models"
            missing, hints, optional_missing = [], [], []
            for spec in group["files"]:
                if spec.get("optional"):
                    continue
                good, why = _check_file(check_root, spec)
                if not good:
                    missing.append(spec["name"])
                    if spec.get("note"):
                        hints.append(spec["note"])
            for spec in group["files"]:
                if spec.get("optional") and not _check_file(check_root, spec)[0]:
                    optional_missing.append(spec["name"])
            src = group.get("source") or {}
            script = group.get("script")
            if not missing:
                opt = f"  (可选项缺: {', '.join(optional_missing)} — 不影响主流程)" if optional_missing else ""
                ok(f"{group['label']}", f"{key}{opt}")
            else:
                fix = f"python {script}" if script else ""
                if not fix and src.get("kind") == "modelscope" and src.get("repo"):
                    fix = (f"modelscope 源下载 {src['repo']} 里的 "
                           f"{', '.join(m[:40] + '…' if len(m) > 40 else m for m in missing)}")
                elif not fix and src.get("repo"):
                    fix = f"从 {src['kind']}:{src['repo']} 下载: {', '.join(missing)}"
                if src.get("note"):
                    fix = (fix + " —— " if fix else "") + src["note"]
                for h in hints:
                    fix = (fix + " —— " if fix else "") + h
                bad(f"{group['label']} ({key}): 缺 {len(missing)}/{len(group['files']) - len(optional_missing)}", fix)

    # ---- 4. CosyVoice 独立环境 ----
    if cv_dir and cv_dir.is_dir():
        venv_py = cv_dir / ".venv" / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
        model_dir = cv_dir / "pretrained_models" / "CosyVoice2-0.5B"
        if venv_py.is_file() and model_dir.is_dir():
            ok("CosyVoice 独立环境", f"venv + 模型齐 @ {cv_dir}")
        else:
            what = []
            if not venv_py.is_file():
                what.append("venv 缺(.venv? 见 runtime.cosyvoice_venv)")
            if not model_dir.is_dir():
                what.append("模型缺 pretrained_models/CosyVoice2-0.5B(modelscope download FunAudioLLM/CosyVoice2-0.5B)")
            bad("CosyVoice 独立环境", "; ".join(what))
    elif cv_dir:
        bad("CosyVoice 独立环境", f"目录不存在 {cv_dir}(tts: cosyvoice 需要;edge-tts 用户可忽略)")

    # ---- 汇总 ----
    print()
    if problems:
        print(f"=== {len(problems)} 项缺失(另 {ok_count} 项 OK) ===")
        for p in problems:
            print("  - " + p.split(":")[0])
        print("缺模型不影响已装好的部分 —— 哪组齐就能跑哪条链路。")
        return 1
    print(f"=== 全绿 ({ok_count} 项) ===")
    return 0
