#!/usr/bin/env python3
"""MiniMax-H3 原生音画同出 + SeedVR2 7B FP16 1080P 超分 双镜实测对比脚本 (Shot 01 & Shot 08)。"""
from __future__ import annotations

import json
import secrets
import shutil
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import graphs
from filmkit.comfy import ComfyClient
from filmkit.serve import compute

ASSET_DIR = ROOT / "assets" / "divorce_acquirer_ep01_v2"
OUT_DIR = ROOT / "films" / "h3_samples_ep01"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
SESSION_FILE = Path("/tmp/colab_h3_session.json")

H3_SAMPLES = [
    {
        "idx": 1,
        "name": "h3_ep01_shot01",
        "img": ASSET_DIR / "shot_01_first.jpg",
        "length": 158,  # 17*9 + 5 = 158 frames @ 24fps = 6.58s
        "seed": 5101,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            "integrated_multimodal_description: [Shot 1] High-budget modern Chinese urban television drama, live-action cinematic medium two-shot inside a bright sunlit Shanghai glass-and-marble hall. "
            "The camera pushes in with small amplitude at slow speed. "
            "On the left, handsome 29-year-old Chinese CEO Gu Chengze (S1) in a dark charcoal slim-fit suit casually slides the red divorce booklet and white contract forward across the glass counter with his right hand, then lifts his chin slightly with cool, proud, condescending composure. "
            "Speaking in a completely natural, realistic, modern young mainland Chinese male baritone voice with a slight mocking edge (contemporary conversational Mandarin, no broadcast drama cadence), (S1) says: "
            "<d>[Chinese] 签完字，三千万净身协议生效！林晚，离了我顾氏集团，你连明天的房租都付不起！</d> "
            "Throughout the entire shot, the glamorous 24-year-old Chinese woman Su Qing (S2) standing on the right in a burgundy sleeveless dress remains completely silent with her lips gently closed, subtly glancing toward the contract and giving a poised, smug, quiet smile with natural breathing and eye movement.\n"
            "overall_soundscape: Crisp modern marble hall room tone with subtle natural indoor reverb, the soft sliding sound of paper and a red booklet across a glass counter, faint distant city ambient hum.\n"
            "non_diegetic_music: Subtle restrained modern luxury urban drama cello and piano tension underscore, very low in volume so the Mandarin dialogue remains crystal clear."
        ),
    },
    {
        "idx": 8,
        "name": "h3_ep01_shot08",
        "img": ASSET_DIR / "shot_08_first.jpg",
        "length": 175,  # 17*10 + 5 = 175 frames @ 24fps = 7.29s
        "seed": 5108,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            "integrated_multimodal_description: [Shot 1] High-budget modern Chinese urban television drama, live-action cinematic medium two-shot inside a sunlit Shanghai Lujiazui high-rise glass penthouse boardroom overlooking the skyline. "
            "The camera pushes in with small amplitude at slow speed toward the seated woman. "
            "In the left foreground, stunning 26-year-old Chinese billionaire chairwoman Lin Wan (S1) in a minimalist black blazer over an ivory silk turtleneck rests her slender hand smoothly on the matte-black leather acquisition folder on the wooden conference table, leans back slightly with effortless regal calm, and looks steadily ahead with a faint devastating micro-smile. "
            "Speaking in a completely natural, modern, poised, cool young Shanghai female voice (contemporary conversational Mandarin, calm, clear, authoritative, zero costume-drama or broadcast cadence), (S1) says: "
            "<d>[Chinese] 三年全职太太，只是我收购顾氏前的尽职调查。现在，顾氏归我了，而你，被开除了。</d> "
            "Throughout the entire shot, the handsome 29-year-old ex-husband Gu Chengze (S2) standing in the right background remains completely silent with his mouth strictly closed, his shoulders stiff and eyes fixed on her in stunned, humiliated disbelief.\n"
            "overall_soundscape: Quiet luxury high-rise executive boardroom acoustics with subtle natural indoor room tone, faint soft leather chair shift as Lin Wan leans back.\n"
            "non_diegetic_music: Subtle sleek modern corporate thriller string and piano motif entering gently on the final sentence, very low in volume beneath the clear Mandarin dialogue."
        ),
    },
]


def boot_colab_h3() -> dict:
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(f"[mcp] {m}", flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=65.0)).strip().lower()
        if "true" not in conn:
            raise RuntimeError(f"colab-mcp connect failed: {conn}")
        print("[h3-boot] Colab connected!", flush=True)

        def _probe_env() -> dict:
            cells_res = mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0)
            try:
                cells = json.loads(compute._extract_mcp_text(cells_res)).get("cells") or []
            except Exception:
                cells = []
            code = compute._build_env_check_code()
            if cells and cells[0].get("cell_type") == "code" and cells[0].get("id"):
                cid0 = cells[0]["id"]
                mcp.call_tool("update_cell", {"cellId": cid0, "content": code}, timeout=20.0)
            else:
                c0 = mcp.call_tool("add_code_cell", {"cellIndex": 0, "language": "python", "code": code}, timeout=20.0)
                cid0 = json.loads(compute._extract_mcp_text(c0))["newCellId"]
            r0 = mcp.call_tool("run_code_cell", {"cellId": cid0}, timeout=60.0)
            out0, err0 = compute._extract_cell_stdout(r0)
            if err0:
                return {"has_gpu": False, "err": err0}
            return compute._parse_marker_json(out0, "FILMKIT_ENV:") or {"has_gpu": False}

        env_info = _probe_env()
        print(f"[h3-boot] ENV: {env_info}", flush=True)
        deadline = time.time() + 900
        while not env_info.get("has_gpu"):
            if time.time() > deadline:
                raise RuntimeError("Timed out waiting for A100/L4 GPU switch")
            print("[h3-boot] Waiting for Chrome Colab runtime to switch to A100 GPU...", flush=True)
            time.sleep(4)
            try:
                env_info = _probe_env()
                if env_info.get("has_gpu"):
                    print(f"[h3-boot] GPU DETECTED: {env_info}", flush=True)
            except Exception:
                env_info = {"has_gpu": False}

        print("[h3-boot] Installing ComfyUI + MiniMax-H3 + SeedVR2 7B FP16 weights...", flush=True)
        setup_code = compute._build_setup_code(["h3", "seedvr2_fp16"], use_gdrive_cache=True, with_indextts=False)
        c1 = mcp.call_tool("add_code_cell", {"cellIndex": 1, "language": "python", "code": setup_code}, timeout=20.0)
        cid1 = json.loads(compute._extract_mcp_text(c1))["newCellId"]
        r1 = mcp.call_tool("run_code_cell", {"cellId": cid1}, timeout=1200.0)
        out1, err1 = compute._extract_cell_stdout(r1)
        if err1:
            raise RuntimeError(f"setup error: {err1}")
        setup_info = compute._parse_marker_json(out1, "FILMKIT_SETUP:") or {}
        print(f"[h3-boot] SETUP DONE: {json.dumps(setup_info, ensure_ascii=False)}", flush=True)

        print("[h3-boot] Launching ComfyUI + Control + Cloudflare tunnels...", flush=True)
        token = secrets.token_urlsafe(24)
        launch_code = compute._build_launch_code(token, with_indextts=False)
        c2 = mcp.call_tool("add_code_cell", {"cellIndex": 2, "language": "python", "code": launch_code}, timeout=20.0)
        cid2 = json.loads(compute._extract_mcp_text(c2))["newCellId"]
        r2 = mcp.call_tool("run_code_cell", {"cellId": cid2}, timeout=180.0)
        out2, err2 = compute._extract_cell_stdout(r2)
        if err2:
            raise RuntimeError(f"launch error: {err2}")
        ready = compute._parse_marker_json(out2, "FILMKIT_READY:") or {}
        ready["control_token"] = token
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[h3-boot] READY: comfy={ready['comfy_url']} gpu={ready['gpu']} ({ready['vram_total_gb']}GB)", flush=True)
        return ready
    finally:
        mcp.close()


def shutdown_colab(session: dict) -> None:
    ctrl_url = (session.get("control_url") or "").rstrip("/")
    ctrl_tok = session.get("control_token") or ""
    if ctrl_url and ctrl_tok:
        try:
            req = urllib.request.Request(
                f"{ctrl_url}/shutdown",
                data=b"{}",
                headers={"Authorization": f"Bearer {ctrl_tok}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as r:
                print(f"[h3-shutdown] Control channel -> HTTP {r.status} {r.read().decode()}", flush=True)
        except Exception as e:
            print(f"[h3-shutdown] Control channel note: {e}", flush=True)


def run_h3_samples(comfy_url: str) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = ComfyClient(comfy_url, timeout=120)

    # 校验 H3 与 SeedVR2 节点均可用，并自动解析权重文件名
    cfg = {
        "engine": "h3",
        "width": 576,
        "height": 1024,
        "fps": 24,
        "steps": 24,
        "sampler": "res_multistep",
        "scheduler": "simple",
        "gen_crf": 17,
        "upscale_res": 1080,
        "upscale_crf": 16,
        "keep_native_audio": True,
        "vae_tile_size": 512,
        "vae_overlap": 128,
        "vae_temporal_size": 32,
        "vae_temporal_overlap": 8,
    }
    models, notes = graphs.resolve_all(client, cfg, with_upscale=True)
    print(f"[h3-render] Resolved models: {models} | notes: {notes}", flush=True)

    for s in H3_SAMPLES:
        name = s["name"]
        raw_path = OUT_DIR / f"{name}_raw_768p.mp4"
        up_path = OUT_DIR / f"{name}_1080p_seedvr2.mp4"

        t0 = time.time()
        up_img = client.upload(s["img"])
        img_name = up_img["name"] if isinstance(up_img, dict) else str(up_img)
        print(f"[{name}] Uploaded first_frame={img_name}, submitting MiniMax-H3 (576x1024, {s['length']}f @ 24fps, 24 steps)...", flush=True)

        g_h3 = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], f"{name}_raw", first_frame=img_name)
        pid = client.submit(g_h3)
        entry = client.wait(pid, timeout=1800)
        outs = client.outputs(entry)
        if not outs:
            raise RuntimeError(f"[{name}] H3 produced no outputs: {entry}")
        client.download(outs[0], raw_path)
        shutil.copy2(raw_path, ARTIFACT_DIR / raw_path.name)
        print(f"[{name}] H3 RAW DONE in {time.time()-t0:.1f}s -> {raw_path.name} ({raw_path.stat().st_size/1024/1024:.2f} MB)", flush=True)

        # SeedVR2 7B FP16 时序超分到 1080x1920（保留 H3 原生 32kHz 立体声）
        t1 = time.time()
        up_vid = client.upload(raw_path)
        vid_name = up_vid["name"] if isinstance(up_vid, dict) else str(up_vid)
        print(f"[{name}] Submitting SeedVR2 7B FP16 1080P upscale for {vid_name}...", flush=True)
        g_up = graphs.seedvr2_graph(cfg, models, vid_name, f"{name}_1080p")
        pid2 = client.submit(g_up)
        entry2 = client.wait(pid2, timeout=1800)
        outs2 = client.outputs(entry2)
        if not outs2:
            raise RuntimeError(f"[{name}] SeedVR2 produced no outputs: {entry2}")
        client.download(outs2[0], up_path)
        shutil.copy2(up_path, ARTIFACT_DIR / up_path.name)
        print(f"[{name}] SEEDVR2 1080P DONE in {time.time()-t1:.1f}s -> {up_path.name} ({up_path.stat().st_size/1024/1024:.2f} MB)", flush=True)


def main():
    sess = boot_colab_h3()
    try:
        run_h3_samples(sess["comfy_url"])
    finally:
        shutdown_colab(sess)


if __name__ == "__main__":
    main()
