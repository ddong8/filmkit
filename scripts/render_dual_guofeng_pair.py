#!/usr/bin/env python3
"""双片同卡热复用渲染编排：一台 Colab 高显存卡 (G4/A100/H100) 连续渲染两部 8 镜国风短片。

硬保护：
  0) 开卡前必须先通过 0-GPU 全链路 preflight（核验两部 studio_meta、k3s pod 连通、pod 上 16 张首帧齐全、
     两份 manifest + pod worker 源码 AST 语法无误、_clean_pod_work 可执行），杜绝开卡后才因代码或素材报错！
  1) 申请 / 复用高显存 GPU (>=65GB)，只跑一次 Setup (ComfyUI + H3 BF16 + Ref2VA BF16)。
  2) 拉起 ComfyUI + cloudflared (--protocol http2 容错重试)。
  3) 先在 k3s-nas pod 渲染第一部《满月红梅夜，少年将军一箭退万军》(xieheng_moonlit_arrow, 8 镜)。
  4) 第一部完成后立即在同一热卡隧道上渲染第二部《满城风雪，世子执棋问罪》(shenyan_dark_chess, 8 镜)，
     同时本地异步压制第一部 30fps 成片（零 GPU 等待，免二次 113GB 权重下载）。
  5) 两部全部 8/8 完成后（或任意异常），finally 强制释放 Colab GPU 并核实 active_assignments=0 & 0.00 CU/hr。
"""
from __future__ import annotations

import ast
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import colab_session
from filmkit.serve import compute
from filmkit.serve.colab_cli import ColabCli
from filmkit.serve.colab_release import release_colab
from scripts import render_golden_anniversary_ep01_to_05 as base_mod
from scripts import render_shenyan_dark_chess as sy_mod
from scripts import render_xieheng_moonlit_arrow as xh_mod

DUAL_SESSION_FILE = Path("/tmp/colab_dual_guofeng_session.json")


def preflight_verify(*, skip_film1: bool = False, skip_film2: bool = False) -> None:
    """0-GPU 开卡前全链路自检：确保任何编排/素材/pod 问题都在开卡前暴露。"""
    print("=== [DUAL PREFLIGHT] Running 0-GPU end-to-end check before touching Colab ===", flush=True)
    kube, pod = base_mod._kube_pod()
    targets = []
    if not skip_film1:
        targets.append(("Film 1 (Xie Heng)", xh_mod))
    if not skip_film2:
        targets.append(("Film 2 (Shen Yan)", sy_mod))

    for label, mod in targets:
        assert mod.META_FILE.is_file(), f"{label}: missing {mod.META_FILE}"
        meta = json.loads(mod.META_FILE.read_text(encoding="utf-8"))
        assert meta.get("episode_id"), f"{label}: missing episode_id in {mod.META_FILE}"
        manifest = mod.build_manifest()
        shots = manifest.get("shots") or []
        assert len(shots) == 8, f"{label}: expected 8 shots, got {len(shots)}"
        worker_src = mod._pod_worker_code("https://dry-run.trycloudflare.com", json.dumps(manifest, ensure_ascii=False))
        ast.parse(worker_src)
        assert callable(mod.run_on_comfy_url), f"{label}: missing run_on_comfy_url"
        assert callable(mod.master_h3_30fps), f"{label}: missing master_h3_30fps"
        # 验证 k3s pod 上 8 张首帧齐全且大于 20KB
        pod_kf_dir = f"/data/filmkit/films/{mod.SERIES_SLUG}_{mod.EP_SLUG}/keyframes"
        chk = (
            f"from pathlib import Path; d = Path({pod_kf_dir!r}); "
            "files = [d / f'shot_{i:02d}.jpg' for i in range(1, 9)]; "
            "missing = [f.name for f in files if (not f.is_file()) or f.stat().st_size < 20000]; "
            "assert not missing, f'Missing keyframes in {d}: {missing}'; "
            "print(f'OK:{len(files)}:{sum(f.stat().st_size for f in files)}')"
        )
        r = subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", chk],
            capture_output=True, text=True, check=True, timeout=30,
        )
        mod._clean_pod_work(kube, pod)
        print(f"  [OK] {label}: meta={meta['episode_id']} pod_kf={r.stdout.strip()} worker_ast=OK clean_pod=OK", flush=True)

    # 验证 Colab launch_code 与 setup_code 可编译
    ast.parse(compute._build_launch_code("dry_tok", with_indextts=False, dual_worker=False))
    ast.parse(compute._build_setup_code(["h3_bf16", "h3_ref2va_bf16"], use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False))
    print("=== [DUAL PREFLIGHT] ALL CHECKS PASSED (0 GPU) ===", flush=True)


def _master_xieheng_bg() -> None:
    try:
        print("=== [FILM 1/2 MASTER] Starting local 30fps master while Film 2 renders on GPU ===", flush=True)
        out = xh_mod.master_h3_30fps()
        print(f"=== [FILM 1/2 MASTER] DONE: {out} ===", flush=True)
    except Exception as exc:
        print(f"=== [FILM 1/2 MASTER] WARN: {exc} ===", flush=True)


def main() -> None:
    skip_film1 = os.environ.get("FILMKIT_SKIP_FILM1", "0") == "1"
    skip_film2 = os.environ.get("FILMKIT_SKIP_FILM2", "0") == "1"

    preflight_verify(skip_film1=skip_film1, skip_film2=skip_film2)
    if "--preflight" in sys.argv[1:]:
        return

    env_comfy = (os.environ.get("FILMKIT_COMFY_URL") or "").strip().rstrip("/")
    cli_session = ""
    cli_endpoint = ""
    control_url = ""
    control_token = ""
    need_release = False
    comfy_url = env_comfy
    master1_thread: threading.Thread | None = None

    try:
        if not comfy_url:
            print("=== [DUAL] Requesting Colab high-VRAM GPU (G4/A100/H100) for BOTH 8-shot BF16 films ===", flush=True)
            sess = colab_session.open_gpu_session(
                log=lambda m: print(m, flush=True),
                gpu_order=os.environ.get("FILMKIT_COLAB_GPUS") or "G4,A100,H100",
                session=os.environ.get("FILMKIT_COLAB_SESSION") or "filmkit-guofeng",
            )
            try:
                cli_session = sess.cli_session_name
                env_code = base_mod._build_env_check_code()
                min_vram = float(os.environ.get("FILMKIT_MIN_VRAM_GB") or "65")
                env = sess.wait_for_gpu(env_code, min_vram_gb=min_vram)
                need_release = True
                cli_endpoint = sess.cli_endpoint
                print(
                    f"[colab] GPU={env.get('gpu')} VRAM={env.get('vram_total_gb')}GB "
                    f"torch={env.get('torch')} cuda_ok={env.get('cuda_ok')}",
                    flush=True,
                )
                extra_torch_fix = (
                    "import subprocess\n"
                    "subprocess.run('pip install -q --upgrade torch torchvision torchaudio "
                    "--index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
                    if not env.get("cuda_ok") else ""
                )
                bundles = ["h3_bf16", "h3_ref2va_bf16"]
                enable_sage = os.environ.get("FILMKIT_H3_SAFE_SAGE", "1") != "0"
                enable_tc = os.environ.get("FILMKIT_H3_TEACACHE", "0") == "1"
                setup_code = compute._build_setup_code(
                    bundles,
                    use_gdrive_cache=False,
                    with_indextts=False,
                    enable_h3_safe_sage=enable_sage,
                    enable_teacache=enable_tc,
                )
                setup_info = None
                for attempt in range(3):
                    print(f"[colab] Setup ComfyUI + {bundles} (BF16 768P shared) [try {attempt+1}/3]...", flush=True)
                    try:
                        setup_info = sess.run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1800.0)
                        break
                    except Exception as exc:
                        print(f"[colab] SETUP_RETRY ({attempt+1}/3): {exc}", flush=True)
                        if attempt == 2:
                            raise
                        time.sleep(5.0)
                        env = sess.wait_for_gpu(env_code, min_vram_gb=min_vram)
                        cli_endpoint = sess.cli_endpoint
                print(
                    f"[colab] SETUP DONE: models={len((setup_info or {}).get('models', []))}, "
                    f"elapsed={(setup_info or {}).get('elapsed_s')}s",
                    flush=True,
                )

                control_token = secrets.token_urlsafe(24)
                ready = None
                for launch_try in range(3):
                    try:
                        ready = sess.run_cell(
                            2,
                            compute._build_launch_code(control_token, with_indextts=False, dual_worker=False),
                            "FILMKIT_READY:",
                            360.0,
                        )
                        break
                    except Exception as exc:
                        print(f"[colab] LAUNCH_RETRY ({launch_try+1}/3): {exc}", flush=True)
                        if launch_try == 2:
                            raise
                        time.sleep(5.0)
                assert ready is not None
                control_url = str(ready.get("control_url") or "")
                ready["control_token"] = control_token
                ready["cli_session"] = cli_session
                ready["cli_endpoint"] = cli_endpoint
                DUAL_SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
                xh_mod.SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
                sy_mod.SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
                comfy_url = str(ready["comfy_url"]).rstrip("/")
                print(
                    f"=== [DUAL] Colab GPU READY: {ready.get('gpu')} ({ready.get('vram_total_gb')}GB) -> {comfy_url} ===",
                    flush=True,
                )
            finally:
                sess.close()

        if not skip_film1:
            print(f"=== [FILM 1/2] Launching Xie Heng on {comfy_url} ===", flush=True)
            xh_mod.run_on_comfy_url(comfy_url)
            print("=== [FILM 1/2] Xie Heng 8/8 DONE ===", flush=True)
            master1_thread = threading.Thread(target=_master_xieheng_bg, daemon=False)
            master1_thread.start()

        if not skip_film2:
            print(f"=== [FILM 2/2] Chaining Shen Yan on SAME hot GPU tunnel: {comfy_url} ===", flush=True)
            sy_mod.run_on_comfy_url(comfy_url)
            print("=== [FILM 2/2] Shen Yan 8/8 DONE ===", flush=True)
    finally:
        if need_release:
            print("=== [DUAL] Releasing Colab GPU and verifying billing stopped ===", flush=True)
            ok_rel = release_colab(
                control_url, control_token,
                cli_session=cli_session, cli_endpoint=cli_endpoint,
                log=lambda m: print(m, flush=True),
            )
            print(f"=== [DUAL] Colab release result: {ok_rel} ===", flush=True)
            try:
                cli = ColabCli(log=lambda m: print(m, flush=True))
                if cli.installed and cli.authorized():
                    ov = cli.account_overview()
                    print(f"=== [DUAL] Colab Account Verification: {json.dumps(ov, ensure_ascii=False)} ===", flush=True)
            except Exception as exc:
                print(f"[colab] account verify warn: {exc}", flush=True)

    if master1_thread is not None:
        master1_thread.join()

    if not skip_film2:
        print("=== [FILM 2/2 MASTER] Starting local 30fps master for Shen Yan ===", flush=True)
        out2 = sy_mod.master_h3_30fps()
        print(f"=== [FILM 2/2 MASTER] DONE: {out2} ===", flush=True)


if __name__ == "__main__":
    main()
