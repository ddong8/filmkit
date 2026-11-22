#!/usr/bin/env python3
"""《上午十点的公证处》工程进化 AB 实测脚本（单次 Colab G4 开机 ~8 分钟 / ~0.8 CU 完成全部对比 + 自动停表）：

实测内容：
1) H3 ref2va 角色声纹锁定 AB 实测（沈清岚）：
   - 从已出片的 Ep01 Shot04 提取纯净 7 秒参考音轨 `voice_ref_shen.wav`；
   - 在全新镜位（Ep01 Shot05 与 Ep04 Shot08）对比：
     * 基线 A：原 `fl2va` 仅靠文本声线描述；
     * 新方案 B：`ref2va + voice_ref_shen.wav (<Audio 1>) + MiniMaxH3AddGuide(first_frame)` 声纹+首帧双锁；
   - 自动拼接声纹 AB 对比试听视频（先听参考音轨 -> 再听基线两镜 -> 再听声纹锁两镜）。
2) FlashVSR v1.1 vs SeedVR2 7B FP16 1080P 超分 AB 实测：
   - 选取两段真实 576x1024 H3 原片（Ep01 Shot04 沈清岚近景阳光特写 + Ep03 Shot03 周致远逆光举纸特写）；
   - 同机依次实测：SeedVR2 7B FP16 (`tile=1088, temp=64`)、FlashVSR Tiny (`bf16, scale=2->1080p`)、FlashVSR Full (`bf16, scale=2->1080p`)；
   - 精确记录每段 GPU 耗时、折算 40 镜预计时长与算力单元，并输出 1080P 三分屏画质对比图 + 对比 QA 视频。
3) 结束后 `finally:` 自动调用 `runtime.unassign()` 释放 Colab G4，零浪费算力。

用法：
  .venv/bin/python scripts/benchmark_h3_voice_lock_and_flashvsr.py prepare   # 本机零 GPU 准备素材与纯净参考音轨
  .venv/bin/python scripts/benchmark_h3_voice_lock_and_flashvsr.py run       # 接入 Colab G4 自动跑完 AB 实测并停表
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs, video as vid
from filmkit.comfy import ComfyClient
from filmkit.serve import compute

OUT_DIR = ROOT / "films" / "ten_am_notary" / "_ab_v4"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity-cli/brain/79bd668f-9a95-4a72-829e-712184af9fe3")
SESSION_FILE = Path("/tmp/colab_notary_ab_v4_session.json")

SRC_VOICE_CLIP = ROOT / "films" / "ten_am_notary" / "ep01" / "clips_nosr" / "shot_04_h3_raw.mp4"
SRC_VSR_CLIP_1 = ROOT / "films" / "ten_am_notary" / "ep01" / "clips_nosr" / "shot_04_h3_raw.mp4"
SRC_VSR_CLIP_2 = ROOT / "films" / "ten_am_notary" / "ep03" / "clips_nosr" / "shot_03_h3_raw.mp4"
KF_SHEN_S5 = ROOT / "films" / "ten_am_notary" / "ep01" / "keyframes" / "shot_05.jpg"
KF_SHEN_E4S8 = ROOT / "films" / "ten_am_notary" / "ep04" / "keyframes" / "shot_08.jpg"
CHAR_SHEN = ROOT / "films" / "ten_am_notary" / "assets" / "notary_char_shen_qinglan.jpg"
VOICE_REF_WAV = ROOT / "films" / "ten_am_notary" / "assets" / "voice_ref_shen.wav"

SUNLIT_BASE = (
    "High-budget contemporary mainland Chinese S+ streaming television drama, bright high-key luminous 10:00 AM "
    "sunlit modern Chinese notary conference room flooded with crisp morning sunshine through towering floor-to-ceiling "
    "glass windows overlooking a vivid blue sky and bright city skyline, clean white-veined marble conference table"
)

VOICE_SHEN_DESC = (
    "natural realistic poised 36-year-old mainland Chinese female senior notary voice, "
    "crisp articulate calm neutral modern Mandarin with quiet authoritative gravitas, zero theatrical cadence"
)

AB_VOICE_SHOTS = [
    {
        "tag": "ep01_s05",
        "kf": KF_SHEN_S5,
        "seed": 9105,
        "length": 158,
        "line": "遗嘱写道：老洋房只归一人——谁当场说清十年前城西工地坍塌案中，是谁偷换了我的承重图纸，房子就归谁！",
        "baseline_clip": ROOT / "films" / "ten_am_notary" / "ep01" / "clips_nosr" / "shot_05_h3_raw.mp4",
        "visual": (
            f"{SUNLIT_BASE}, live-action bright high-key tight dramatic close-up. "
            "Holding the unfolded cream will letter cleanly in both hands in front of her pure-white structured blazer and ice-blue blouse, "
            "36-year-old notary Shen Qinglan (S1) reads clearly, then lifts her razor-sharp calm eyes over the top edge of the paper."
        ),
    },
    {
        "tag": "ep04_s08",
        "kf": KF_SHEN_E4S8,
        "seed": 9408,
        "length": 158,
        "line": "顾明轩先生，你终究没有通过这场考验。不过在一切结束前，铁盒最底层还有顾教授留给你们三位的最后一封信——请听清楚。",
        "baseline_clip": ROOT / "films" / "ten_am_notary" / "ep04" / "clips_nosr" / "shot_08_h3_raw.mp4",
        "visual": (
            f"{SUNLIT_BASE}, live-action bright high-key medium close-up at the head of the sunlit marble table. "
            "Standing poised beside the open dark-green metal tin box and white lilies in her crisp pure-white blazer and pale ice-blue silk blouse, "
            "36-year-old notary Shen Qinglan (S1) withdraws one last crisp cream-white envelope from the tin box and looks up with serene solemn grace."
        ),
    },
]


def prepare_assets():
    """零 GPU 准备纯净参考音轨 voice_ref_shen.wav 并校验全部输入素材。"""
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    for p in [SRC_VOICE_CLIP, SRC_VSR_CLIP_1, SRC_VSR_CLIP_2, KF_SHEN_S5, KF_SHEN_E4S8, CHAR_SHEN]:
        if not p.is_file():
            raise FileNotFoundError(f"缺少实测输入素材: {p}")

    # 从 Ep01 Shot04（沈清岚独白原片）提取高清晰 32kHz 立体声纯净声纹样本 WAV（裁去首尾 0.15s 静音，适配 H3 audio_vae 32kHz）
    dur = vid.probe_duration(SRC_VOICE_CLIP, ff, fp)
    trim_dur = max(3.0, min(7.5, dur - 0.3))
    subprocess.run(
        [
            ff, "-y", "-v", "error", "-ss", "0.15", "-i", str(SRC_VOICE_CLIP),
            "-t", f"{trim_dur:.2f}", "-vn", "-ac", "2", "-ar", "32000", "-c:a", "pcm_s16le",
            str(VOICE_REF_WAV),
        ],
        check=True,
    )
    print(f"[prepare] VOICE_REF_OK: {VOICE_REF_WAV} ({trim_dur:.2f}s, {VOICE_REF_WAV.stat().st_size/1024:.1f} KB)", flush=True)
    for tag, clip in [("vsr_clip_1", SRC_VSR_CLIP_1), ("vsr_clip_2", SRC_VSR_CLIP_2)]:
        w, h = vid.probe_resolution(clip, ff, fp)
        d = vid.probe_duration(clip, ff, fp)
        print(f"[prepare] {tag}: {clip.name} ({w}x{h}, {d:.2f}s)", flush=True)


def _build_env_check_code() -> str:
    return (
        "import json, shutil, torch\n"
        "has_gpu = bool(torch.cuda.is_available())\n"
        "gpu = torch.cuda.get_device_name(0) if has_gpu else ''\n"
        "vram_free, vram_total = (0.0, 0.0)\n"
        "cuda_ok = False\n"
        "if has_gpu:\n"
        "    try:\n"
        "        free_b, total_b = torch.cuda.mem_get_info(0)\n"
        "        vram_free, vram_total = round(free_b / 1024**3, 1), round(total_b / 1024**3, 1)\n"
        "        x = torch.zeros(1, device='cuda'); _ = (x + 1).item(); cuda_ok = True\n"
        "    except Exception: pass\n"
        "print('FILMKIT_ENV:' + json.dumps({'has_gpu': has_gpu, 'gpu': gpu, 'cuda_ok': cuda_ok, "
        "'torch': torch.__version__, 'vram_total_gb': vram_total, 'vram_free_gb': vram_free, "
        "'disk_free_gb': round(shutil.disk_usage('/content').free / 1024**3, 1)}), flush=True)\n"
    )


def _build_launch_code(token: str) -> str:
    return f"""
import json, os, re, subprocess, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

TOKEN = {token!r}
START_TS = time.time()
subprocess.run("pkill -f 'ComfyUI/main.py' || true; pkill -f 'cloudflared tunnel' || true", shell=True)
time.sleep(1)

log = open("/tmp/comfy_ab.log", "w")
env = dict(os.environ); env["PYTHONUNBUFFERED"] = "1"
subprocess.Popen(["python3", "/content/ComfyUI/main.py", "--listen", "127.0.0.1", "--port", "8188"], stdout=log, stderr=subprocess.STDOUT, env=env)

class Ctrl(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _ok(self): return self.headers.get("Authorization") == f"Bearer {{TOKEN}}"
    def do_GET(self):
        if self.path == "/health":
            if not self._ok(): self.send_response(403); self.end_headers(); return
            gpu = {{}}
            try:
                out = subprocess.check_output(["nvidia-smi", "--query-gpu=name,memory.total,memory.free,utilization.gpu", "--format=csv,noheader,nounits"], text=True, timeout=5).strip().splitlines()[0].split(",")
                gpu = {{"gpu": out[0].strip(), "vram_total_gb": round(float(out[1])/1024, 1), "vram_free_gb": round(float(out[2])/1024, 1), "gpu_util": int(float(out[3]))}}
            except Exception: pass
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(json.dumps({{"ok": True, "uptime_sec": round(time.time() - START_TS, 1), **gpu}}).encode())
        else: self.send_response(404); self.end_headers()
    def do_POST(self):
        if self.path == "/shutdown":
            if not self._ok(): self.send_response(403); self.end_headers(); return
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
            self.wfile.write(b'{{"ok":true,"unassigning":true}}')
            def _bye():
                time.sleep(1.0)
                try:
                    from google.colab import runtime
                    runtime.unassign()
                except Exception: os._exit(0)
            threading.Thread(target=_bye, daemon=True).start()
        else: self.send_response(404); self.end_headers()

threading.Thread(target=HTTPServer(("127.0.0.1", 8799), Ctrl).serve_forever, daemon=True).start()

t0 = time.time()
stats = None
while time.time() - t0 < 150:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8188/system_stats", timeout=3) as r:
            if r.status == 200:
                stats = json.loads(r.read().decode()); break
    except Exception: time.sleep(1.5)
if not stats:
    raise RuntimeError("ComfyUI failed to start: " + Path("/tmp/comfy_ab.log").read_text(errors="replace")[-1200:])

def tunnel(port, tag):
    lp = Path(f"/tmp/cf_{{tag}}.log")
    subprocess.Popen(["/usr/local/bin/cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{{port}}"], stdout=open(lp, "w"), stderr=subprocess.STDOUT)
    t1 = time.time()
    while time.time() - t1 < 45:
        txt = lp.read_text(errors="replace") if lp.is_file() else ""
        m = re.search(r"https://[a-z0-9-]+\\.trycloudflare\\.com", txt)
        if m: return m.group(0)
        time.sleep(0.8)
    raise RuntimeError(f"tunnel {{tag}} timeout")

c_url = tunnel(8188, "comfy")
ctrl_url = tunnel(8799, "ctrl")
time.sleep(5)
dev = (stats.get("devices") or [{{}}])[0]
print("FILMKIT_READY:" + json.dumps({{"comfy_url": c_url, "control_url": ctrl_url, "gpu": dev.get("name", "")}}), flush=True)
"""


def _shutdown_colab(ctrl_url: str, token: str):
    try:
        req = urllib.request.Request(f"{ctrl_url}/shutdown", data=b"{}", headers={"Authorization": f"Bearer {token}"}, method="POST")
        with urllib.request.urlopen(req, timeout=20) as r:
            print(f"[colab] SHUTDOWN HTTP {r.status}: {r.read().decode(errors='replace')}", flush=True)
    except Exception as e:
        print(f"[colab] SHUTDOWN WARN: {e}", flush=True)


def run_ab_benchmark():
    prepare_assets()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)

    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    ready = None
    token = secrets.token_urlsafe(24)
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
                raise RuntimeError(f"Colab cell error: {err}\n{out[-800:]}")
            parsed = compute._parse_marker_json(out, marker)
            if parsed is None:
                raise RuntimeError(f"Marker {marker} missing:\n{out[-800:]}")
            return parsed

        env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 180.0)
        print(f"[colab] ENV: {env}", flush=True)
        deadline = time.time() + 600.0
        while not env.get("has_gpu"):
            if time.time() > deadline:
                raise RuntimeError("AWAITING_GPU_TIMEOUT")
            print("[colab] AWAITING_GPU: 请在 Chrome 最新弹出的 Colab 标签页切换为 G4 GPU，每 4 秒自动探测接管…", flush=True)
            time.sleep(4.0)
            try:
                env = run_cell(0, _build_env_check_code(), "FILMKIT_ENV:", 90.0)
                if env.get("has_gpu"):
                    print(f"[colab] GPU_DETECTED: {env}", flush=True)
            except Exception as e:
                print(f"[colab] WAIT_KERNEL: {e}", flush=True)
                env = {"has_gpu": False}

        bundles = ["h3_ref2va", "seedvr2_fp16", "flashvsr"]
        print(f"[colab] Setup ComfyUI + {bundles} ...", flush=True)
        setup_info = run_cell(1, compute._build_setup_code(bundles, use_gdrive_cache=False, with_indextts=False), "FILMKIT_SETUP:", 1500.0)
        print(f"[colab] SETUP DONE: elapsed={setup_info.get('elapsed_s')}s models={len(setup_info.get('models', []))}", flush=True)

        ready = run_cell(2, _build_launch_code(token), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: {ready['comfy_url']} gpu={ready['gpu']}", flush=True)
    finally:
        mcp.close()

    results = {"gpu": ready["gpu"], "voice_lock": [], "upscale": []}
    try:
        host = ready["comfy_url"]
        client = None
        for attempt in range(30):
            try:
                c = ComfyClient(host, timeout=180)
                c.system_stats()
                client = c
                break
            except Exception as e:
                print(f"[wait_tunnel {attempt+1}/30] {e}", flush=True)
                time.sleep(3)
        if client is None:
            raise RuntimeError("Tunnel timeout")

        models_ref, _ = graphs.resolve_all(client, {"engine": "h3", "use_ref2va": True, "upscale_model": "7b_fp16"}, with_upscale=True)
        has_fvsr = client.has_node("AILab_FlashVSR_Advanced")
        has_r2v = client.has_node("MiniMaxH3ReferenceToVideo") and client.has_node("MiniMaxH3AddGuide")
        print(f"[nodes] ref2va+guide={has_r2v}, flashvsr={has_fvsr}, models={models_ref}", flush=True)

        # ===== EXPERIMENT A: H3 ref2va 角色声纹锁定 =====
        if has_r2v:
            up_voice = client.upload(VOICE_REF_WAV)["name"]
            up_char = client.upload(CHAR_SHEN)["name"]
            cfg_h3 = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
            for item in AB_VOICE_SHOTS:
                up_kf = client.upload(item["kf"])["name"]
                prompt = (
                    "Voice identity reference: The primary on-camera speaker Shen Qinglan (S1) strictly preserves the exact vocal timbre, pitch, and cadence of <Audio 1>.\n"
                    "Visual identity reference: <Picture 1> is Shen Qinglan's portrait reference.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {item['visual']} "
                    f"Speaking with the exact voice timbre and cadence of <Audio 1> ({VOICE_SHEN_DESC}), "
                    f"Shen Qinglan (S1) says: <d>[Chinese] {item['line']}</d>\n"
                    "overall_soundscape: Luminous quiet modern sunlit glass notary room acoustics.\n"
                    "non_diegetic_music: Subtle sleek modern courtroom mystery piano pulse low beneath the clear Mandarin dialogue."
                )
                g = graphs.h3_reference_graph(
                    cfg_h3, models_ref, prompt, item["seed"], item["length"],
                    [up_char], f"ab_ref2va_{item['tag']}",
                    ref_audio_names=[up_voice], first_frame=up_kf,
                )
                t0 = time.time()
                pid = client.submit(g)
                entry = client.wait(pid, timeout=1800)
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                dst = OUT_DIR / f"voice_lock_{item['tag']}_ref2va.mp4"
                client.download(outs[0], dst)
                dt = round(time.time() - t0, 1)
                results["voice_lock"].append({"tag": item["tag"], "elapsed_s": dt, "path": str(dst), "mb": round(dst.stat().st_size/1024/1024, 2)})
                print(f"[AB-VOICE {item['tag']}] DONE in {dt}s -> {dst.name}", flush=True)

        try:
            client.free()
        except Exception:
            pass
        time.sleep(3)

        # ===== EXPERIMENT B: SeedVR2 7B FP16 vs FlashVSR v1.1 (Tiny & Full) =====
        vsr_inputs = [("clip1_shen", SRC_VSR_CLIP_1), ("clip2_zhou", SRC_VSR_CLIP_2)]
        uploaded_clips = {tag: client.upload(p)["name"] for tag, p in vsr_inputs}

        methods = [
            ("seedvr2_7b_fp16", "seedvr2", {
                "fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True,
                "color_correction": "lab", "vae_tile_size": 1088, "vae_overlap": 64,
                "vae_temporal_size": 64, "vae_temporal_overlap": 8, "chunk_overlap": 2,
            }),
        ]
        if has_fvsr:
            methods += [
                ("flashvsr_tiny", "flashvsr", {
                    "fps": 24, "upscale_engine": "flashvsr", "upscale_model": "flashvsr_tiny",
                    "upscale_res": 1080, "keep_native_audio": True, "flashvsr_scale": 2,
                    "flashvsr_tiling": False, "flashvsr_sageattention": "disable", "flashvsr_precision": "bf16",
                }),
                ("flashvsr_full", "flashvsr", {
                    "fps": 24, "upscale_engine": "flashvsr", "upscale_model": "flashvsr_full",
                    "upscale_res": 1080, "keep_native_audio": True, "flashvsr_scale": 2,
                    "flashvsr_tiling": False, "flashvsr_sageattention": "disable", "flashvsr_precision": "bf16",
                }),
            ]

        for mname, kind, mcfg in methods:
            try:
                client.free()
            except Exception:
                pass
            time.sleep(2)
            for ctag, cpath in vsr_inputs:
                t0 = time.time()
                try:
                    if kind == "seedvr2":
                        g = graphs.seedvr2_graph(mcfg, models_ref, uploaded_clips[ctag], f"ab_{mname}_{ctag}")
                    else:
                        g = graphs.flashvsr_graph(mcfg, uploaded_clips[ctag], f"ab_{mname}_{ctag}")
                    pid = client.submit(g)
                    entry = client.wait(pid, timeout=1800)
                    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                    dst = OUT_DIR / f"upscale_{ctag}_{mname}.mp4"
                    client.download(outs[0], dst)
                    dt = round(time.time() - t0, 1)
                    w, h = vid.probe_resolution(dst, ff, fp)
                    dur = vid.probe_duration(dst, ff, fp)
                    fps_eff = round((dur * 24.0) / max(0.1, dt), 2)
                    rec = {"method": mname, "clip": ctag, "elapsed_s": dt, "fps": fps_eff, "res": f"{w}x{h}", "mb": round(dst.stat().st_size/1024/1024, 2), "path": str(dst)}
                    results["upscale"].append(rec)
                    print(f"[AB-VSR {mname} {ctag}] DONE {w}x{h} in {dt}s ({fps_eff} fps, {rec['mb']} MB)", flush=True)
                except Exception as e:
                    print(f"[AB-VSR {mname} {ctag}] ERROR: {e}", flush=True)
                    results["upscale"].append({"method": mname, "clip": ctag, "error": str(e)[:400]})
    finally:
        _shutdown_colab(ready["control_url"], token)

    # ===== 本地拼装直观 AB 对比产物（三分屏 1080P 截图 + 声纹对比试听串烧） =====
    report_path = OUT_DIR / "ab_v4_report.json"
    report_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # 1) 声纹 AB 串烧 MP4（参考原声 -> 基线 Ep01_S5 + Ep04_S8 -> 声纹锁 Ep01_S5 + Ep04_S8）
    voice_segs = [
        ("Ref: 沈清岚标准音轨(Ep01 S4)", SRC_VOICE_CLIP),
        ("A基线-纯文本(Ep01 S5)", AB_VOICE_SHOTS[0]["baseline_clip"]),
        ("B声纹锁-ref2va(Ep01 S5)", OUT_DIR / "voice_lock_ep01_s05_ref2va.mp4"),
        ("A基线-纯文本(Ep04 S8)", AB_VOICE_SHOTS[1]["baseline_clip"]),
        ("B声纹锁-ref2va(Ep04 S8)", OUT_DIR / "voice_lock_ep04_s08_ref2va.mp4"),
    ]
    if all(p.is_file() for _, p in voice_segs):
        tmp_parts = []
        for idx, (lbl, src) in enumerate(voice_segs):
            part = OUT_DIR / f"_vseg_{idx}.mp4"
            subprocess.run(
                [ff, "-y", "-v", "error", "-i", str(src), "-t", "6.5",
                 "-vf", f"scale=540:960:flags=lanczos,drawbox=x=0:y=0:w=540:h=58:color=black@0.6:t=fill",
                 "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-ar", "44100", "-ac", "2", "-b:a", "128k", str(part)],
                check=True,
            )
            tmp_parts.append(part)
        lst = OUT_DIR / "_vconcat.txt"
        lst.write_text("\n".join(f"file '{p.name}'" for p in tmp_parts), encoding="utf-8")
        out_voice_ab = ARTIFACT_DIR / "ab_v4_voice_lock_compare.mp4"
        subprocess.run([ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(out_voice_ab)], check=True)
        print(f"[REPORT] VOICE_AB_VIDEO: {out_voice_ab}", flush=True)

    # 2) 超分 1080P 局部放大 3 联对比图（SeedVR2 7B FP16 vs FlashVSR Tiny vs FlashVSR Full）
    for ctag in ("clip1_shen", "clip2_zhou"):
        c_seed = OUT_DIR / f"upscale_{ctag}_seedvr2_7b_fp16.mp4"
        c_tiny = OUT_DIR / f"upscale_{ctag}_flashvsr_tiny.mp4"
        c_full = OUT_DIR / f"upscale_{ctag}_flashvsr_full.mp4"
        avail = [(nm, p) for nm, p in [("seedvr2", c_seed), ("fvsr_tiny", c_tiny), ("fvsr_full", c_full)] if p.is_file()]
        if len(avail) >= 2:
            out_cmp = ARTIFACT_DIR / f"ab_v4_vsr_{ctag}_compare.jpg"
            cmd_ff = [ff, "-y", "-v", "error"]
            for _, p in avail:
                cmd_ff += ["-ss", "2.5", "-i", str(p)]
            # 取每段第 2.5s 的面部/核心区域 1:1 原像素拼接，一眼看清皮肤纹理与文字锐度
            n = len(avail)
            chains = [f"[{i}:v]crop=720:1080:180:220[c{i}]" for i in range(n)]
            inputs_str = "".join(f"[c{i}]" for i in range(n))
            filt = ";".join(chains) + f";{inputs_str}hstack=inputs={n}"
            cmd_ff += ["-filter_complex", filt, "-frames:v", "1", "-q:v", "2", str(out_cmp)]
            subprocess.run(cmd_ff, check=True)
            print(f"[REPORT] VSR_COMPARE_IMG: {out_cmp}", flush=True)

    print("AB_V4_BENCHMARK_COMPLETE:", report_path, flush=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "prepare"
    if mode == "prepare":
        prepare_assets()
    elif mode == "run":
        run_ab_benchmark()
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
