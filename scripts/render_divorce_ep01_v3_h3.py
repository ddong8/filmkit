#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第1集 v3 · MiniMax-H3 原生音画 + 真 SeedVR2 7B FP16 1080P 超分 全 8 镜制片脚本。

设计要点：
1) 本地通过 colab-mcp 引导 Colab A100 部署 ComfyUI + MiniMax-H3 + SeedVR2 7B FP16（复用 Google Drive 缓存）。
2) 推理调度在 k3s-nas deploy/filmkit Pod 内直连 Colab 隧道（彻底避开本机 Clash Fake-IP TLS 抖动），
   使用已修复 type==output 优先级的 ComfyClient.outputs() 确保拉回真 1080x1920 SeedVR2 超分成片。
3) 全部 8 镜统一角色音色描述锚点 + 严格官方 <d>[Chinese] ... </d> 语法 + 180 度轴线与 OTS 影视调度。
4) 8 镜全部下载完毕后立刻调用控制通道 runtime.unassign() 关机停表。
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.serve import compute

SESSION_FILE = Path("/tmp/colab_h3_v3_session.json")
LOCAL_OUT = ROOT / "films" / "divorce_acquirer_ep01_v3"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")

# 统一角色声线锚点（跨镜保持现代国产都市剧自然口语质感）
VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_SU = "natural realistic contemporary 24-year-old young mainland Chinese female voice, bright crisp slightly spoiled modern Mandarin, zero theatrical cadence"

V3_SHOTS = [
    {
        "idx": 1,
        "speaker": "顾承泽",
        "line": "签完字，三千万净身协议生效！林晚，离了我顾氏集团，你连明天的房租都付不起！",
        "length": 158,  # 6.58s @ 24fps
        "seed": 6101,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action cinematic medium two-shot inside a bright sunlit Shanghai marble-and-glass hall. "
            f"The camera pushes in with small amplitude at slow speed. "
            f"On the left-center, handsome 29-year-old Chinese CEO Gu Chengze (S1) in a dark charcoal slim-fit suit casually slides the dark red divorce booklet and white contract forward across the glass counter with his right hand, then lifts his gaze off-camera right-front toward his ex-wife with cool, proud, condescending composure. "
            f"Speaking in a {VOICE_GU}, with a mocking superior edge, (S1) says: <d>[Chinese] 签完字，三千万净身协议生效！林晚，离了我顾氏集团，你连明天的房租都付不起！</d> "
            f"Standing closely beside his arm on the right, glamorous 24-year-old Su Qing (S2) in a burgundy sleeveless dress remains completely silent with her lips gently closed, glancing smugly toward the same off-camera direction with a subtle triumphant smile and natural breathing.\n"
            "overall_soundscape: Crisp modern marble hall room tone with subtle natural indoor reverb, the soft sliding sound of a booklet and paper across a glass counter, faint distant city ambiance.\n"
            "non_diegetic_music: Very subtle restrained modern luxury urban drama cello and piano tension underscore, low in volume beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 2,
        "speaker": "林晚",
        "line": "顾总放心，我从不惦记破产公司的股份。倒是你，三点半的百亿并购终审会，别迟到了。",
        "length": 175,  # 7.29s @ 24fps
        "seed": 6102,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight medium close-up inside a bright sunlit Shanghai glass-and-marble hall. "
            f"The camera pushes in with small amplitude at slow speed toward the woman. "
            f"Seated gracefully at the marble counter, stunning 26-year-old Chinese heiress Lin Wan (S1) in a minimalist black luxury blazer over an ivory silk turtleneck calmly finishes her neat signature with the black-and-gold fountain pen, sets the pen down softly on the white contract, and looks up with serene aristocratic composure and a faint knowing micro-smile. "
            f"Speaking in a {VOICE_LIN}, calm and subtly ironic, (S1) says: <d>[Chinese] 顾总放心，我从不惦记破产公司的股份。倒是你，三点半的百亿并购终审会，别迟到了。</d> "
            f"Natural eye blinking, relaxed poised shoulders, soft daylight gleaming off her pearl stud earring.\n"
            "overall_soundscape: Crisp quiet modern marble hall indoor acoustics, gentle fountain pen scratch on paper followed by a soft click as the pen rests on the marble counter.\n"
            "non_diegetic_music: Subtle sleek modern urban drama piano note, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 3,
        "speaker": "苏晴",
        "line": "笑死人了！华晟资本的百亿注资今天就能到账，承泽马上就是百亿身家，你个家庭主妇懂什么叫并购？",
        "length": 192,  # 8.00s @ 24fps
        "seed": 6103,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium shot inside a bright sunlit Shanghai glass-and-marble hall. "
            f"The camera holds steady with slight organic handheld breathing. "
            f"In the sharp right-center foreground, dazzling 24-year-old socialite Su Qing (S1) in a burgundy sleeveless dress lifts her chin slightly, turns at a natural three-quarter angle looking off-camera left-front toward Lin Wan, and lets out a brief mocking scoff while gesturing dismissively with one graceful hand. "
            f"Speaking in a {VOICE_SU}, smug and sarcastic, (S1) says: <d>[Chinese] 笑死人了！华晟资本的百亿注资今天就能到账，承泽马上就是百亿身家，你个家庭主妇懂什么叫并购？</d> "
            f"Standing softly blurred in the left midground behind her shoulder, handsome Gu Chengze (S2) keeps his arms folded and his lips strictly closed in a quiet amused smirk, gazing in the exact same off-camera left-front direction.\n"
            "overall_soundscape: Bright airy modern marble hall room tone with subtle natural reverb and faint cloth rustle.\n"
            "non_diegetic_music: Subtle tense urban drama rhythmic pluck low in the background beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 4,
        "speaker": "林晚",
        "line": "通知华晟法务部，收购协议重拟。三分钟后，我亲自进顾氏董事会。",
        "length": 141,  # 5.88s @ 24fps
        "seed": 6104,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic tracking medium shot outside Shanghai Lujiazui glass skyscrapers under bright daylight. "
            f"The camera tracks smoothly backward at medium-slow speed matching her stride. "
            f"Walking decisively forward away from the glossy black Maybach sedan with its open rear door behind her, commanding 26-year-old billionaire Lin Wan (S1) in a tailored black blazer over an ivory silk turtleneck slips her dark sunglasses neatly into one hand as a light breeze gently lifts her silky black hair. "
            f"Speaking calmly and decisively into her sleek black wireless earpiece in a {VOICE_LIN}, cool and authoritative, (S1) says: <d>[Chinese] 通知华晟法务部，收购协议重拟。三分钟后，我亲自进顾氏董事会。</d> "
            f"Effortless billionaire poise, sharp focused eyes, crisp footsteps on granite plaza.\n"
            "overall_soundscape: Crisp outdoor Shanghai financial district plaza ambiance, light wind breeze, clean rhythmic high-heel footsteps on stone pavement.\n"
            "non_diegetic_music: Sleek rising modern luxury corporate thriller bass pulse and subtle strings, low enough that her Mandarin voice stays crystal clear."
        ),
    },
    {
        "idx": 5,
        "speaker": "顾承泽",
        "line": "各位董事，只要华晟资本的神秘大老板一签字，顾氏市值立刻翻十倍！今天起，谁也别想踩我顾承泽！",
        "length": 175,  # 7.29s @ 24fps
        "seed": 6105,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action cinematic boardroom medium shot inside a sunlit Shanghai Lujiazui high-rise penthouse glass boardroom overlooking the Oriental Pearl Tower skyline. "
            f"The camera dollies slightly right with small amplitude at slow speed. "
            f"Standing on the left-center at a dynamic three-quarter angle addressing the seated executives across the glossy black stone conference table, confident CEO Gu Chengze (S1) in a dark charcoal suit gestures ambitiously with his left hand and speaks with triumphant energy. "
            f"Speaking in a {VOICE_GU}, boastful and proud, (S1) says: <d>[Chinese] 各位董事，只要华晟资本的神秘大老板一签字，顾氏市值立刻翻十倍！今天起，谁也别想踩我顾承泽！</d> "
            f"Seated gracefully beside him on the right, Su Qing (S2) in her burgundy sleeveless dress keeps her lips strictly closed, gazing up admiringly at Gu Chengze with a proud subtle nod and warm smile.\n"
            "overall_soundscape: Refined quiet high-rise glass corporate boardroom acoustics with subtle natural room ambiance.\n"
            "non_diegetic_music: Subtle confident corporate drama orchestral swell, low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 6,
        "speaker": "林晚",
        "line": "不好意思，字，我不签了。",
        "length": 90,  # 3.75s @ 24fps (17*5 + 5 = 90)
        "seed": 6106,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban corporate thriller insert shot inside a bright high-rise glass penthouse boardroom with tall open dark-walnut double doors glowing in the background. "
            f"The camera pushes in with small amplitude at medium-slow speed toward the glossy black stone conference table. "
            f"In the sharp foreground, a poised fair-skinned woman's slender hand in a tailored black blazer cuff, ivory silk cuff, and minimalist silver dress wristwatch decisively presses and slides the heavy matte-black leather acquisition portfolio forward across the mirror-polished black stone table, causing the crisp white legal pages with a classic round red corporate official seal to fan slightly across the glossy surface. "
            f"Speaking calmly off-camera right beside the table in a {VOICE_LIN}, icy, effortless, and devastatingly composed, (S1) says: <d>[Chinese] 不好意思，字，我不签了。</d>\n"
            "overall_soundscape: Crisp dramatic thud and smooth slide of a heavy leather folder and crisp legal papers across a polished stone conference table, sudden stunned silence in the luxury boardroom.\n"
            "non_diegetic_music: Single deep dramatic piano chord and low suspenseful cello hit right as the folder lands on the table, fading smoothly beneath the clear Mandarin voice."
        ),
    },
    {
        "idx": 7,
        "speaker": "顾承泽",
        "line": "这、这不可能！华晟资本的董事长……怎么会是你？你不是在家当了三年全职太太吗？",
        "length": 175,  # 7.29s @ 24fps
        "seed": 6107,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action high-tension medium two-shot inside a sunlit Shanghai Lujiazui penthouse glass boardroom across a black stone conference table with an open white acquisition dossier in the foreground. "
            f"The camera pushes in with small amplitude at slow speed. "
            f"Leaning forward on the left-center with both hands gripping the dark table edge, handsome CEO Gu Chengze (S1) stares off-camera left-front at the head of the table in tense, pale, shaken disbelief, brows furrowed with restrained realistic prestige-drama emotion (keeping natural handsome facial structure, no cartoon grimace). "
            f"Speaking in a {VOICE_GU}, shaken, incredulous, and slightly breathless, (S1) says: <d>[Chinese] 这、这不可能！华晟资本的董事长……怎么会是你？你不是在家当了三年全职太太吗？</d> "
            f"Seated right beside him on the right in a black leather chair, young Su Qing (S2) in her burgundy sleeveless dress stiffens slightly and stares intently in the exact same off-camera left-front direction with her lips strictly closed in quiet stunned alarm.\n"
            "overall_soundscape: Tense quiet high-rise boardroom room tone, faint creak of leather chair and soft palm pressure against the polished conference table.\n"
            "non_diegetic_music: Subtle tense corporate thriller low strings tremolo building quietly beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 8,
        "speaker": "林晚",
        "line": "三年全职太太，只是我收购顾氏前的尽职调查。现在，顾氏归我了，而你，被开除了。",
        "length": 175,  # 7.29s @ 24fps
        "seed": 6108,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, iconic Over-The-Shoulder confrontation finale inside a sunlit Shanghai Lujiazui high-rise glass penthouse boardroom with the Oriental Pearl Tower bright through the windows behind. "
            f"The camera pushes in with small amplitude at slow speed past the blurred dark charcoal suit shoulder and back-right edge of Gu Chengze (S2) standing silent and motionless in the bottom-right foreground facing across the table. "
            f"In razor-sharp focus across the wooden conference table, billionaire chairwoman Lin Wan (S1) in a minimalist black luxury blazer over an ivory silk turtleneck rests her slender hand calmly on the matte-black leather acquisition portfolio, leans back gracefully in the black leather chairman's chair, and locks her cool piercing gaze directly across the table onto Gu Chengze in the right foreground with a faint devastating micro-smile. "
            f"Speaking in a {VOICE_LIN}, icy, effortless, and utterly commanding, (S1) says: <d>[Chinese] 三年全职太太，只是我收购顾氏前的尽职调查。现在，顾氏归我了，而你，被开除了。</d> "
            f"Gu Chengze (S2) in the foreground remains completely silent with rigid motionless shoulders.\n"
            "overall_soundscape: Quiet luxury high-rise executive boardroom acoustics with subtle natural indoor room tone and faint soft leather chair shift as Lin Wan leans back.\n"
            "non_diegetic_music: Sleek triumphant modern corporate thriller string and piano finale motif swelling gently right on her final words, staying clean beneath the Mandarin dialogue."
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
        print("[v3-boot] Colab connected!", flush=True)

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
        print(f"[v3-boot] ENV: {env_info}", flush=True)
        deadline = time.time() + 900
        while not env_info.get("has_gpu"):
            if time.time() > deadline:
                raise RuntimeError("Timed out waiting for A100 GPU switch")
            print("[v3-boot] Waiting for Chrome Colab runtime to switch to A100 GPU...", flush=True)
            time.sleep(4)
            try:
                env_info = _probe_env()
                if env_info.get("has_gpu"):
                    print(f"[v3-boot] GPU DETECTED: {env_info}", flush=True)
            except Exception:
                env_info = {"has_gpu": False}

        print("[v3-boot] Setting up ComfyUI + MiniMax-H3 + SeedVR2 7B FP16 on A100...", flush=True)
        setup_code = compute._build_setup_code(["h3", "seedvr2_fp16"], use_gdrive_cache=True, with_indextts=False)
        c1 = mcp.call_tool("add_code_cell", {"cellIndex": 1, "language": "python", "code": setup_code}, timeout=20.0)
        cid1 = json.loads(compute._extract_mcp_text(c1))["newCellId"]
        r1 = mcp.call_tool("run_code_cell", {"cellId": cid1}, timeout=1200.0)
        out1, err1 = compute._extract_cell_stdout(r1)
        if err1:
            raise RuntimeError(f"setup error: {err1}")
        setup_info = compute._parse_marker_json(out1, "FILMKIT_SETUP:") or {}
        print(f"[v3-boot] SETUP DONE: {json.dumps(setup_info, ensure_ascii=False)}", flush=True)

        print("[v3-boot] Launching ComfyUI + Control + Cloudflare tunnels...", flush=True)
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
        print(f"[v3-boot] READY: comfy={ready['comfy_url']} gpu={ready['gpu']} ({ready['vram_total_gb']}GB)", flush=True)
        return ready
    finally:
        mcp.close()


POD_RUNNER = r"""
import json, os, re, subprocess, time, urllib.request
from pathlib import Path
from filmkit import graphs
from filmkit.comfy import ComfyClient

sess = json.loads(os.environ["SESS_JSON"])
shots = json.loads(os.environ["SHOTS_JSON"])
comfy_url = sess["comfy_url"]
ctrl_url = sess.get("control_url", "").rstrip("/")
ctrl_tok = sess.get("control_token", "")

ASSET_DIR = Path("/data/filmkit/assets/divorce_acquirer_ep01_v3")
OUT_DIR = Path("/data/filmkit/films/divorce_acquirer_ep01_v3/clips_h3")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def _shutdown():
    if ctrl_url and ctrl_tok:
        for _ in range(3):
            try:
                req = urllib.request.Request(
                    f"{ctrl_url}/shutdown", data=b"{}",
                    headers={"Authorization": f"Bearer {ctrl_tok}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=15) as r:
                    print(f"[v3-shutdown] Control channel -> HTTP {r.status} {r.read().decode()}", flush=True)
                    return
            except Exception as e:
                print(f"[v3-shutdown] retry note: {e}", flush=True)
                time.sleep(2)

def _probe_res(mp4: Path) -> str:
    r = subprocess.run(["ffmpeg", "-i", str(mp4)], capture_output=True, text=True)
    m = re.search(r"Video:.*?(\d{3,4}x\d{3,4})", r.stderr)
    return m.group(1) if m else "?"

try:
    # 等待隧道 DNS 传播就绪
    for i in range(25):
        try:
            with urllib.request.urlopen(f"{comfy_url}/object_info/UNETLoader", timeout=15) as r:
                if json.loads(r.read().decode()).get("UNETLoader"):
                    print(f"[v3-pod] Tunnel ready at attempt {i+1}", flush=True)
                    break
        except Exception as e:
            print(f"[v3-pod] waiting tunnel ({i+1}): {e}", flush=True)
            time.sleep(2)

    client = ComfyClient(comfy_url, timeout=120)
    cfg = {
        "engine": "h3", "width": 576, "height": 1024, "fps": 24, "steps": 24,
        "sampler": "res_multistep", "scheduler": "simple", "gen_crf": 16,
        "upscale_res": 1080, "upscale_crf": 16, "keep_native_audio": True,
        "vae_tile_size": 512, "vae_overlap": 128, "vae_temporal_size": 32, "vae_temporal_overlap": 8,
    }
    models, notes = graphs.resolve_all(client, cfg, with_upscale=True)
    print(f"[v3-pod] Models: {models} | notes: {notes}", flush=True)

    for s in shots:
        idx = s["idx"]
        raw_path = OUT_DIR / f"shot_{idx:02d}_h3_raw.mp4"
        up_path = OUT_DIR / f"shot_{idx:02d}_1080p_seedvr2.mp4"

        if not (raw_path.is_file() and raw_path.stat().st_size > 200_000):
            t0 = time.time()
            img_path = ASSET_DIR / f"shot_{idx:02d}_first.jpg"
            up_img = client.upload(img_path)
            img_name = up_img["name"] if isinstance(up_img, dict) else str(up_img)
            print(f"[Shot {idx:02d}] Running MiniMax-H3 (576x1024, {s['length']}f @ 24fps, 24 steps)...", flush=True)
            g_h3 = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], f"ep01_v3_s{idx:02d}_h3", first_frame=img_name)
            pid = client.submit(g_h3)
            entry = client.wait(pid, timeout=1800)
            outs = client.outputs(entry)
            if not outs:
                raise RuntimeError(f"Shot {idx:02d} H3 no outputs")
            client.download(outs[0], raw_path)
            print(f"[Shot {idx:02d}] H3 RAW DONE in {time.time()-t0:.1f}s -> {raw_path.name} ({raw_path.stat().st_size/1024/1024:.2f} MB, res={_probe_res(raw_path)})", flush=True)
        else:
            print(f"[Shot {idx:02d}] H3 RAW exists ({_probe_res(raw_path)}), skipping", flush=True)

        if not (up_path.is_file() and up_path.stat().st_size > 200_000 and _probe_res(up_path).startswith("1080")):
            t1 = time.time()
            up_vid = client.upload(raw_path)
            vid_name = up_vid["name"] if isinstance(up_vid, dict) else str(up_vid)
            print(f"[Shot {idx:02d}] Running SeedVR2 7B FP16 TRUE 1080P upscale...", flush=True)
            g_up = graphs.seedvr2_graph(cfg, models, vid_name, f"ep01_v3_s{idx:02d}_1080p")
            pid2 = client.submit(g_up)
            entry2 = client.wait(pid2, timeout=1800)
            outs2 = client.outputs(entry2)
            if not outs2:
                raise RuntimeError(f"Shot {idx:02d} SeedVR2 no outputs")
            # 确保拿到的是 type=="output" 的超分成片
            print(f"[Shot {idx:02d}] SeedVR2 outputs[0]={outs2[0]}", flush=True)
            client.download(outs2[0], up_path)
            res_up = _probe_res(up_path)
            print(f"[Shot {idx:02d}] SEEDVR2 1080P DONE in {time.time()-t1:.1f}s -> {up_path.name} ({up_path.stat().st_size/1024/1024:.2f} MB, res={res_up})", flush=True)
        else:
            print(f"[Shot {idx:02d}] SEEDVR2 1080P exists ({_probe_res(up_path)}), skipping", flush=True)
finally:
    _shutdown()
"""


def main():
    kube = str(Path.home() / ".kube" / "config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    print(f"[v3-main] Target k3s-nas pod: {pod}", flush=True)

    sess = boot_colab_h3()
    env_vars = dict(os.environ)
    env_vars["KUBECONFIG"] = kube

    # 通过 Pod 内直连 Colab 隧道执行全 8 镜 H3 + SeedVR2 1080P，跑完立刻自动关机
    proc = subprocess.run(
        [
            "kubectl", "-n", "memento", "exec", "-i", pod, "--",
            "env", "PYTHONPATH=/app",
            f"SESS_JSON={json.dumps(sess, ensure_ascii=False)}",
            f"SHOTS_JSON={json.dumps(V3_SHOTS, ensure_ascii=False)}",
            "python3", "-u", "-",
        ],
        input=POD_RUNNER,
        text=True,
        env=env_vars,
        check=True,
    )

    # 拉回全部 8 镜真 1080P 超分成片到本机
    clips_dir = LOCAL_OUT / "clips_h3"
    clips_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(1, 9):
        for suffix in ("h3_raw", "1080p_seedvr2"):
            fname = f"shot_{idx:02d}_{suffix}.mp4"
            subprocess.run(
                ["kubectl", "-n", "memento", "cp", f"memento/{pod}:/data/filmkit/films/divorce_acquirer_ep01_v3/clips_h3/{fname}", str(clips_dir / fname)],
                env=env_vars,
                check=False,
            )
    print("[v3-main] ALL 8 SHOTS PULLED TO LOCAL:", clips_dir, flush=True)


if __name__ == "__main__":
    main()
