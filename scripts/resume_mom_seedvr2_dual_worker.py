#!/usr/bin/env python3
"""《退休老妈回乡那晚，上市亲家连夜登门求签字》阶段二（真 SeedVR2 7B FP16 1080P）双路并发极速续跑脚本。

极致利用 Colab G4 (RTX PRO 6000 96GB VRAM + 190GB RAM) 资源：
1) 仅安装 ComfyUI + SeedVR2 7B FP16（跳过 35GB MiniMax-H3 与 IndexTTS，冷启仅约 1.5 分钟）。
2) 在单台 Colab G4 96GB 上拉起双 ComfyUI Worker（端口 8188 + 8189，双 Cloudflare 隧道）：
   - 单路 SeedVR2 7B FP16 峰值显存约 28~32 GB，双路并行总显存 ~60 GB << 95.6 GB，
     同时把单路里的 CPU 解码 / 1080P libx264 编码空泡彻底填满，预计 31 镜 25 分钟内全部超完！
   - 若显卡显存 < 60 GB（如 40GB A100），自动退化为单路满血模式，绝不 OOM。
3) 推送集群独立守护进程 `pod_sr_dual_daemon.py`（脱离本机终端防断流，自带 `finally: shutdown_colab()` 停表），
   6 线程并发预上传剩余 31 镜 H3 原片 -> 双路 Queue-Depth-2 并发超分 -> 异步下载校验 -> 立刻自动关机停表！
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.serve import compute

SESSION_FILE = Path("/tmp/colab_sr_dual_mom_session.json")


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


def _build_dual_launch_code(token: str, enable_dual: bool) -> str:
    return f"""
import json, os, re, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TOKEN = {token!r}
ENABLE_DUAL = {bool(enable_dual)!r}
START_TS = time.time()

# 清理残留进程
subprocess.run("pkill -f 'ComfyUI/main.py' || true; pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

def start_comfy(port: int, tag: str):
    log = open(f"/tmp/comfy_{{tag}}.log", "w")
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    p = subprocess.Popen(
        ["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", str(port)],
        stdout=log, stderr=subprocess.STDOUT, env=env,
    )
    return p

def wait_comfy(port: int, timeout: float = 120.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{{port}}/system_stats", timeout=3) as r:
                if r.status == 200:
                    return json.loads(r.read().decode())
        except Exception:
            time.sleep(1.5)
    raise RuntimeError(f"ComfyUI on port {{port}} failed to start")

def start_tunnel(port: int, tag: str) -> str:
    log_path = Path(f"/tmp/cf_{{tag}}.log")
    logf = open(log_path, "w")
    subprocess.Popen(
        ["/usr/local/bin/cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{{port}}"],
        stdout=logf, stderr=subprocess.STDOUT,
    )
    t0 = time.time()
    while time.time() - t0 < 45:
        txt = log_path.read_text(errors="replace") if log_path.is_file() else ""
        m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", txt)
        if m:
            return m.group(0)
        time.sleep(0.8)
    raise RuntimeError(f"cloudflared tunnel for port {{port}} timeout")

# 启动控制服务 (健康检查 + runtime.unassign 自动停表)
class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def _auth(self):
        return self.headers.get("Authorization") == f"Bearer {{TOKEN}}"
    def do_GET(self):
        if self.path == "/health":
            if not self._auth():
                self.send_response(403); self.end_headers(); return
            gpu_info = {{}}
            try:
                out = subprocess.check_output(
                    ["nvidia-smi", "--query-gpu=name,memory.total,memory.free,utilization.gpu", "--format=csv,noheader,nounits"],
                    text=True, timeout=5,
                ).strip().splitlines()[0].split(",")
                gpu_info = {{
                    "gpu": out[0].strip(),
                    "vram_total_gb": round(float(out[1]) / 1024, 1),
                    "vram_free_gb": round(float(out[2]) / 1024, 1),
                    "gpu_util": int(float(out[3])),
                }}
            except Exception:
                pass
            payload = {{"ok": True, "uptime_sec": round(time.time() - START_TS, 1), **gpu_info}}
            body = json.dumps(payload).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404); self.end_headers()
    def do_POST(self):
        if self.path == "/shutdown":
            if not self._auth():
                self.send_response(403); self.end_headers(); return
            body = json.dumps({{"ok": True, "unassigning": True}}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(body)
            def _do_unassign():
                time.sleep(1.0)
                try:
                    from google.colab import runtime
                    runtime.unassign()
                except Exception:
                    os._exit(0)
            threading.Thread(target=_do_unassign, daemon=True).start()
        else:
            self.send_response(404); self.end_headers()

ctrl_srv = HTTPServer(("127.0.0.1", 8799), ControlHandler)
threading.Thread(target=ctrl_srv.serve_forever, daemon=True).start()

p1 = start_comfy(8188, "w1")
p2 = start_comfy(8189, "w2") if ENABLE_DUAL else None

stats1 = wait_comfy(8188)
if ENABLE_DUAL:
    wait_comfy(8189)

comfy_urls = [start_tunnel(8188, "w1")]
if ENABLE_DUAL:
    comfy_urls.append(start_tunnel(8189, "w2"))
control_url = start_tunnel(8799, "ctrl")
time.sleep(5)

dev = (stats1.get("devices") or [{{}}])[0]
res = {{
    "comfy_urls": comfy_urls,
    "control_url": control_url,
    "gpu": dev.get("name", ""),
    "vram_total_gb": round((dev.get("vram_total") or 0) / 1024**3, 1),
    "dual_workers": ENABLE_DUAL,
}}
print("FILMKIT_READY:" + json.dumps(res), flush=True)
"""


def boot_colab_seedvr2_dual() -> dict:
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=120.0))
        if "true" not in conn.lower():
            raise RuntimeError(f"Colab browser connect failed: {conn}")

        cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []

        def run_cell(idx: int, code: str, marker: str, timeout: float):
            if idx < len(cells) and cells[idx].get("cell_type") == "code" and cells[idx].get("id"):
                cid = cells[idx]["id"]
                mcp.call_tool("update_cell", {"cellId": cid, "content": code}, timeout=20.0)
            else:
                res = mcp.call_tool("add_code_cell", {"cellIndex": idx, "language": "python", "code": code}, timeout=20.0)
                cid = json.loads(compute._extract_mcp_text(res))["newCellId"]
                cells.append({"id": cid, "cell_type": "code"})
            r = mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=timeout)
            out, err = compute._extract_cell_stdout(r)
            if err:
                raise RuntimeError(f"Colab cell error: {err}\n{out[-600:]}")
            parsed = compute._parse_marker_json(out, marker)
            if parsed is None:
                raise RuntimeError(f"Marker {marker} missing: {out[-600:]}")
            return parsed

        env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 180.0)
        print(f"[colab] ENV: {env}", flush=True)
        if not env.get("has_gpu"):
            raise RuntimeError("AWAITING_GPU: Colab 当前为 CPU 运行时，请切换为 G4 / H100 / A100 GPU 后重试。")

        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            print(f"[colab] Upgrading PyTorch to cu128 for {env.get('cap')}...", flush=True)
            extra_torch_fix = (
                "import subprocess\n"
                "subprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"
            )

        print("[colab] Fast Setup: ComfyUI + SeedVR2 7B FP16 ONLY (skipping 35GB H3 & IndexTTS)...", flush=True)
        setup_code = extra_torch_fix + compute._build_setup_code(
            ["seedvr2_fp16"],
            use_gdrive_cache=False,
            gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
            with_indextts=False,
        )
        setup_info = run_cell(1, setup_code, "FILMKIT_SETUP:", 1200.0)
        print(f"[colab] SETUP DONE: models={len(setup_info.get('models', []))}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

        enable_dual = float(env.get("vram_total_gb") or 0) >= 75.0
        token = secrets.token_urlsafe(24)
        print(f"[colab] Launching ComfyUI (dual_workers={enable_dual}, vram={env.get('vram_total_gb')}GB)...", flush=True)
        ready = run_cell(2, _build_dual_launch_code(token, enable_dual), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']}", flush=True)
        return ready
    finally:
        mcp.close()


def deploy_and_start_dual_pod_daemon(sess: dict):
    kube, pod = _kube_pod()
    pod_work = "/data/filmkit/films/_batch_mom_ep01_05"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(SESSION_FILE), f"memento/{pod}:{pod_work}/sr_dual_session.json"], check=True)

    daemon_code = r'''
import concurrent.futures
import json
import os
import queue
import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

WORK = Path("/data/filmkit/films/_batch_mom_ep01_05")
MANIFEST = json.loads((WORK / "manifest.json").read_text(encoding="utf-8"))
SESSION = json.loads((WORK / "sr_dual_session.json").read_text(encoding="utf-8"))
COMFY_URLS: list[str] = SESSION["comfy_urls"]
CONTROL_URL: str = SESSION["control_url"]
CONTROL_TOKEN: str = SESSION["control_token"]

def log(msg: str):
    ts = time.strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def shutdown_colab():
    try:
        req = urllib.request.Request(
            f"{CONTROL_URL}/shutdown",
            data=b"{}",
            headers={"Authorization": f"Bearer {CONTROL_TOKEN}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            log(f"[colab] SHUTDOWN HTTP {r.status}: {r.read().decode(errors='replace')}")
    except Exception as e:
        log(f"[colab] SHUTDOWN WARN: {e}")

def upload_fast(host: str, path: Path, unique_name: str) -> str:
    """复制到全局唯一文件名后再上传 ComfyUI /input，彻底杜绝多集同 shot_NN 互相覆盖！"""
    stage_dir = Path("/tmp/sr_unique_uploads")
    stage_dir.mkdir(parents=True, exist_ok=True)
    staged = stage_dir / unique_name
    if not staged.exists():
        os.link(path, staged) if path.stat().st_dev == stage_dir.stat().st_dev else Path(staged).write_bytes(path.read_bytes())
    c = ComfyClient(host, timeout=180)
    for attempt in range(3):
        try:
            up = c.upload(staged)
            return up["name"] if isinstance(up, dict) else str(up)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {path}")

def main():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    t_all = time.time()

    try:
        # 解析所有 Worker 隧道与 SeedVR2 7B FP16 模型（每次重试新建 ComfyClient 并先验 system_stats，避免隧道冷启负缓存）
        worker_models = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    m, _ = graphs.resolve_all(c, {"engine": "external", "upscale_model": "7b_fp16"}, with_upscale=True)
                    worker_models.append((wi, host, m))
                    log(f"[W{wi+1}] RESOLVED {host} -> {m}")
                    break
                except Exception as e:
                    log(f"[W{wi+1}] WAIT_TUNNEL ({attempt+1}/40): {e}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {wi+1} tunnel timeout: {host}")

        # 收集待超分列表（跳过已落盘的真 1080P）
        all_shots = []
        ep_done_counts = {f"ep{e:02d}": 0 for e in range(1, 6)}
        todo = []
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/mom_returns_home_{slug}")
            for s in ep["shots"]:
                it = {
                    "slug": slug,
                    "idx": s["idx"],
                    "raw": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_h3_raw.mp4",
                    "sr": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_1080p_seedvr2.mp4",
                }
                all_shots.append(it)
                if it["sr"].is_file() and it["sr"].stat().st_size > 1_000_000 and vid.mp4_valid(it["sr"], ff, fp):
                    w, h = vid.probe_resolution(it["sr"], ff, fp)
                    if min(w, h) >= 1080:
                        ep_done_counts[slug] += 1
                        continue
                todo.append(it)

        total_shots = len(all_shots)
        done_cnt = [total_shots - len(todo)]
        log(f"=== DUAL-WORKER SEEDVR2 7B FP16 1080P: {done_cnt[0]}/{total_shots} done, {len(todo)} remaining across {len(worker_models)} workers ===")

        if not todo:
            log("ALL_5_EPISODES_40_SHOTS_1080P_DONE (already complete!)")
            (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "finished_at": time.time()}), encoding="utf-8")
            return

        # 两个 ComfyUI 共享 /content/ComfyUI/input，用全局唯一文件名 mom_{slug}_shot_{idx:02d}_h3_raw.mp4 上传，彻底防覆盖！
        log(f"[PREFETCH] Uploading {len(todo)} H3 clips with globally unique names in parallel (6 threads)...")
        t_up = time.time()
        uploaded_names: dict[tuple[str, int], str] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
            fmap = {
                ex.submit(upload_fast, COMFY_URLS[0], it["raw"], f"mom_{it['slug']}_shot_{it['idx']:02d}_h3_raw.mp4"): it
                for it in todo
            }
            for f, it in fmap.items():
                uploaded_names[(it["slug"], it["idx"])] = f.result()
        log(f"[PREFETCH] DONE uploaded {len(uploaded_names)} uniquely-named clips in {time.time()-t_up:.1f}s")

        # 双路并发配置：96GB 下每路 tile=1088, temp=48（安全控制在 ~30GB/路，双路合计 ~60GB << 95.6GB）
        # 单路配置：tile=1088, temp=64
        dual_mode = len(worker_models) >= 2
        cfg_turbo = {
            "fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080,
            "keep_native_audio": True, "color_correction": "lab",
            "vae_tile_size": 1088, "vae_overlap": 64,
            "vae_temporal_size": 48 if dual_mode else 64, "vae_temporal_overlap": 8,
            "chunk_overlap": 2,
        }
        cfg_safe = {
            "fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080,
            "keep_native_audio": True, "color_correction": "lab",
            "vae_tile_size": 512, "vae_overlap": 128,
            "vae_temporal_size": 32, "vae_temporal_overlap": 8,
            "chunk_overlap": 2,
        }

        q: queue.Queue = queue.Queue()
        for it in todo:
            q.put(it)

        lock = threading.Lock()
        errors: list[str] = []
        w2_disabled = threading.Event()

        def worker_loop(wi: int, host: str, models: dict):
            c = ComfyClient(host, timeout=180)
            tag = f"W{wi+1}"
            # 错开 12 秒启动 W2，让 W1 先完成模型加载，避免两路同时加载抖动峰值
            if wi > 0:
                time.sleep(12)
            while True:
                if wi > 0 and w2_disabled.is_set():
                    log(f"[{tag}] Disabled after OOM fallback; W1 will finish remaining shots safely.")
                    return
                try:
                    it = q.get_nowait()
                except queue.Empty:
                    return
                key = (it["slug"], it["idx"])
                last_err = None
                for retry in range(3):
                    try:
                        t0 = time.time()
                        use_cfg = cfg_turbo if retry == 0 else cfg_safe
                        g = graphs.seedvr2_graph(use_cfg, models, uploaded_names[key], f"mom_{it['slug']}_sr1080_s{it['idx']:02d}_{tag}")
                        pid = c.submit(g)
                        log(f"[{tag} {it['slug']} s{it['idx']:02d}] SUBMITTED pid={pid} (tile={use_cfg['vae_tile_size']}, temp={use_cfg['vae_temporal_size']}, try {retry+1})")
                        entry = c.wait(pid, timeout=2400)
                        outs = c.outputs(entry, kinds=("videos", "gifs", "images"))
                        if not outs:
                            raise RuntimeError("no outputs")
                        t_gpu = time.time() - t0
                        c.download(outs[0], it["sr"])
                        if not vid.mp4_valid(it["sr"], ff, fp):
                            raise RuntimeError("invalid mp4")
                        w, h = vid.probe_resolution(it["sr"], ff, fp)
                        if min(w, h) < 1080:
                            raise RuntimeError(f"bad res {w}x{h}")
                        with lock:
                            done_cnt[0] += 1
                            cnt = done_cnt[0]
                            ep_done_counts[it["slug"]] += 1
                            ep_c = ep_done_counts[it["slug"]]
                        log(f"[{tag} {it['slug']} s{it['idx']:02d}] DONE {w}x{h} {it['sr'].stat().st_size/1024/1024:.2f} MB (gpu {t_gpu:.1f}s, total {time.time()-t0:.1f}s) [{cnt}/{total_shots}]")
                        if ep_c == 8:
                            log(f"=== EPISODE_1080P_READY: {it['slug'].upper()} (8/8 true 1080P landed!) ===")
                            (WORK / f"READY_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[{tag} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            if wi > 0:
                                # 若双路触发 OOM，立刻下线 W2 并把该镜放回队列由 W1 独自安全完成
                                w2_disabled.set()
                                try:
                                    c.free()
                                except Exception:
                                    pass
                                q.put(it)
                                last_err = None
                                return
                            try:
                                c.free()
                            except Exception:
                                pass
                        time.sleep(5)
                if last_err is not None:
                    with lock:
                        errors.append(f"{it['slug']} s{it['idx']:02d}: {last_err}")
                    return

        threads = [
            threading.Thread(target=worker_loop, args=(wi, host, m), daemon=True)
            for wi, host, m in worker_models
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        if errors:
            raise RuntimeError("Worker errors: " + "; ".join(errors))

        log(f"ALL_5_EPISODES_40_SHOTS_1080P_DONE in {(time.time()-t_all)/60:.1f} min")
        (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "finished_at": time.time()}, indent=2), encoding="utf-8")
        (WORK / "ERROR.marker").unlink(missing_ok=True)
    except Exception as e:
        log(f"FATAL_ERROR: {e}")
        (WORK / "ERROR.marker").write_text(str(e), encoding="utf-8")
        raise
    finally:
        shutdown_colab()

if __name__ == "__main__":
    main()
'''
    tmp_d = Path("/tmp/pod_sr_dual_daemon.py")
    tmp_d.write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_d), f"memento/{pod}:{pod_work}/pod_sr_dual_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{pod_work}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING DUAL-WORKER SEEDVR2 1080P DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{pod_work}/pod_sr_dual_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_DUAL_SR_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{pod_work}/daemon.log', errors='replace').read().splitlines()[-10:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def main():
    sess = boot_colab_seedvr2_dual()
    deploy_and_start_dual_pod_daemon(sess)


if __name__ == "__main__":
    main()
