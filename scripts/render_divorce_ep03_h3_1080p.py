#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第3集 · MiniMax-H3 原生音画 + 真 SeedVR2 7B FP16 1080P 全流程制片脚本。

两阶段高效流水线（整集仅切换一次大模型权重）：
1) 本机通过 colab-mcp 拉起 Colab A100 + ComfyUI + MiniMax-H3 + SeedVR2 7B FP16（复用 Google Drive 缓存，跳过 IndexTTS-2）。
2) 在 k3s-nas deploy/filmkit Pod 内直连 Colab 隧道：
   - 阶段一：8 镜全部跑 MiniMax-H3 (576x1024 @ 24fps 原生中英立体声)。
   - 显存清理：`client.free()` 释放 H3 33B 权重。
   - 阶段二：8 镜全部跑真 SeedVR2 7B FP16 1080P 超分 (`1080x1920 @ 24fps`，保真原生音轨，`ComfyClient.outputs()` 优先 type==output)。
3) 全部 8 镜 1080P 下载落地后立即调用控制通道 `runtime.unassign()` 关机停表。
4) 调用升级版 `filmkit.video`（48kHz 切点抗爆音 + -15 LUFS + 竖屏片头折行 + 标点簇字幕 + 片尾追更卡）输出 1080P 母版并同步线上演播台第 3 集 (`81817a8e48`)。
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

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.serve import compute

SESSION_FILE = Path("/tmp/colab_h3_ep03_session.json")
LOCAL_OUT = ROOT / "films" / "divorce_acquirer_ep03"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
EP03_ID = "81817a8e48"
PROJ_ID = "fd08b3f1f8"

VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_SU = "natural realistic contemporary 24-year-old young mainland Chinese female voice, bright crisp slightly spoiled modern Mandarin, zero theatrical cadence"
VOICE_ZHOU = "natural realistic mature 58-year-old mainland Chinese male executive voice, urgent crisp modern Mandarin, zero theatrical cadence"

EP03_SHOTS = [
    {
        "idx": 1,
        "speaker": "顾承泽",
        "line": "晚晚，我错了！都是苏晴挑拨离间，我把股份全转给你，求你别撤资，咱们复婚吧！",
        "length": 175,
        "seed": 6301,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dramatic slightly high-angle medium shot inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera pushes in slowly with dramatic weight. "
            f"Down on one knee beside the glossy black stone conference table with one hand gripping the tabletop edge for support, handsome 29-year-old Gu Chengze (S1) in his dark charcoal slim-fit suit looks desperately upward and off-camera left-front toward Lin Wan, his pride shattered, eyes pale and pleading with restrained authentic anguish. "
            f"Speaking in a {VOICE_GU}, humiliated, broken, and desperately pleading, (S1) says: <d>[Chinese] 晚晚，我错了！都是苏晴挑拨离间，我把股份全转给你，求你别撤资，咱们复婚吧！</d>\n"
            "overall_soundscape: Quiet tense modern high-rise glass boardroom acoustics, subtle cloth rustle as he shifts his weight on one knee.\n"
            "non_diegetic_music: Subtle restrained melancholic modern luxury urban drama cello underscore, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 2,
        "speaker": "林晚",
        "line": "复婚？顾总，三十分钟前在民政局，你说离了你，我连明天的房租都付不起。",
        "length": 158,
        "seed": 6302,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic low-angle medium close-up inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom overlooking the Oriental Pearl Tower skyline. "
            f"The camera glides subtly upward and inward. "
            f"Standing tall and radiant beside the glossy black conference table holding the dark red Chinese divorce booklet lightly in one hand, stunning 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck gazes coolly downward and slightly off-camera right-front at the kneeling Gu Chengze with icy aristocratic irony and a faint knowing micro-smile. "
            f"Speaking in a {VOICE_LIN}, calm, icy, and sharply ironic, (S1) says: <d>[Chinese] 复婚？顾总，三十分钟前在民政局，你说离了你，我连明天的房租都付不起。</d>\n"
            "overall_soundscape: Crisp airy modern high-rise glass boardroom room tone with clear natural indoor vocal acoustics.\n"
            "non_diegetic_music: Subtle cool modern urban luxury piano note, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 3,
        "speaker": "苏晴",
        "line": "承泽别求她！华晟背后是京圈陆家，她一个孤女凭什么当实控人？这事肯定有猫腻！",
        "length": 175,
        "seed": 6303,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera holds with tense subtle handheld breathing. "
            f"Framed past the softly blurred black-blazer shoulder of Lin Wan (S2, strictly silent, facing away) on the far-left foreground edge, sharp focus locks onto glamorous 24-year-old Su Qing (S1) in her burgundy sleeveless dress on the right-center. Leaning forward tensely beside the conference table, she gestures sharply with one hand and accuses Lin Wan off-camera left-front with frantic, desperate jealousy. "
            f"Speaking in a {VOICE_SU}, shrill, desperate, and venomously accusing, (S1) says: <d>[Chinese] 承泽别求她！华晟背后是京圈陆家，她一个孤女凭什么当实控人？这事肯定有猫腻！</d>\n"
            "overall_soundscape: Bright crisp modern glass boardroom indoor tone with subtle cloth rustle.\n"
            "non_diegetic_music: Tense modern corporate drama rhythmic strings pulse low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 4,
        "speaker": "周董",
        "line": "闭嘴！刚收到工商和港交所核验函，华晟百分之百穿透股权，全在林晚小姐一人名下！",
        "length": 175,
        "seed": 6304,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action authoritative medium shot inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera pushes in slightly with steady authoritative poise. "
            f"Standing firmly beside the glossy black conference table, distinguished 58-year-old senior board director Zhou (S1) in his dark navy tailored suit and rimless glasses raises his glowing tablet displaying the official red-stamped equity verification slightly forward, speaking sternly and decisively off-camera right-front toward Su Qing and Gu Chengze with solemn executive authority. "
            f"Speaking in a {VOICE_ZHOU}, stern, resonant, and solemn, (S1) says: <d>[Chinese] 闭嘴！刚收到工商和港交所核验函，华晟百分之百穿透股权，全在林晚小姐一人名下！</d> "
            f"Blurred executives seated in the background keep their lips strictly closed, nodding slightly in stunned respect.\n"
            "overall_soundscape: Crisp refined high-rise corporate boardroom acoustics with clear resonant indoor room tone.\n"
            "non_diegetic_music: Subtle dramatic corporate thriller brass and low strings swell kept quietly beneath the Mandarin dialogue."
        ),
    },
    {
        "idx": 5,
        "speaker": "林晚",
        "line": "周董，立刻启动债转股清盘程序。顾承泽即日起停职，法务组核查他近三年全部关联交易。",
        "length": 192,
        "seed": 6305,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight medium close-up inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera pushes in smoothly with slow executive authority. "
            f"Seated gracefully at the head of the glossy black conference table, commanding 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck smoothly finishes her neat decisive signature on the white corporate takeover document with her black-and-gold fountain pen, sets the pen down gently, and lifts her crisp sharp gaze off-camera right-front toward Director Zhou. "
            f"Speaking in a {VOICE_LIN}, calm, decisive, and commanding, (S1) says: <d>[Chinese] 周董，立刻启动债转股清盘程序。顾承泽即日起停职，法务组核查他近三年全部关联交易。</d>\n"
            "overall_soundscape: Quiet crisp glass penthouse boardroom acoustics, soft fountain pen scratch on crisp paper followed by a delicate click as the pen rests on the tabletop.\n"
            "non_diegetic_music: Sleek modern luxury corporate drama bass pulse and piano chords, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 6,
        "speaker": "顾承泽",
        "line": "关联交易？苏晴，上个月你经手转走的八千万工程款，你到底转到哪儿去了？！",
        "length": 175,
        "seed": 6306,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered dramatic two-shot inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera holds with sharp tense handheld micro-motion. "
            f"On the center-left in sharp focus, handsome 29-year-old Gu Chengze (S1) in his dark charcoal suit grips the edge of the glossy black table and snaps his head angrily toward the right, glaring directly at Su Qing in pale shocked betrayal and fury. "
            f"Speaking in a {VOICE_GU}, stunned, furious, and voice cracking in betrayal, (S1) says: <d>[Chinese] 关联交易？苏晴，上个月你经手转走的八千万工程款，你到底转到哪儿去了？！</d> "
            f"On the right foreground-side, glamorous Su Qing (S2) in her burgundy sleeveless dress keeps her lips strictly closed, shrinking back slightly with a pale, guilty, terrified glance away from his eyes.\n"
            "overall_soundscape: Tense modern glass boardroom indoor acoustics with subtle hurried movement and cloth rustle.\n"
            "non_diegetic_music: Sharp suspenseful modern thriller strings hit and low drone, controlled cleanly beneath the Mandarin dialogue."
        ),
    },
    {
        "idx": 7,
        "speaker": "林晚",
        "line": "那八千万的海外流水，我已经顺手递给经侦了。顾承泽，好好享受你的大礼。",
        "length": 175,
        "seed": 6307,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic tracking medium shot inside a sunlit ultra-luxury Shanghai marble elevator foyer outside the penthouse boardroom. "
            f"The camera tracks smoothly backward matching her confident effortless stride. "
            f"Walking decisively forward away from the blurred glass boardroom doors behind her, radiant 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck smoothly slips her sleek dark designer sunglasses onto her face halfway through her stride with one graceful hand, wearing an effortless cool victorious micro-smile. "
            f"Speaking in a {VOICE_LIN}, cool, amused, and effortlessly victorious, (S1) says: <d>[Chinese] 那八千万的海外流水，我已经顺手递给经侦了。顾承泽，好好享受你的大礼。</d>\n"
            "overall_soundscape: Crisp resonant luxury marble foyer acoustics, clean rhythmic high-heel footsteps on polished marble floor.\n"
            "non_diegetic_music: Sleek triumphant modern luxury corporate drama strings and rhythmic bass groove, low enough that her Mandarin voice stays crystal clear."
        ),
    },
    {
        "idx": 8,
        "speaker": "林晚",
        "line": "什么？顾老太太带着律师团已经堵在楼下，还说我不是林家的亲生女儿？有意思，去会会她！",
        "length": 192,
        "seed": 6308,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight cinematic close-up inside a sleek ultra-luxury brushed champagne-brass penthouse elevator cabin with soft cool-gold architectural lighting. "
            f"The camera pushes in slowly toward her expressive eyes. "
            f"Standing poised inside the descending elevator without sunglasses, stunning 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck lightly touches her tiny black wireless earpiece with two slender fingers; her poised calm expression shifts first into brief sharp surprise, then curves into a fearless, intrigued, confident micro-smile as she glances off-camera left-front. "
            f"Speaking in a {VOICE_LIN}, first lightly surprised then sharply intrigued and fearless, (S1) says: <d>[Chinese] 什么？顾老太太带着律师团已经堵在楼下，还说我不是林家的亲生女儿？有意思，去会会她！</d>\n"
            "overall_soundscape: Quiet refined enclosed luxury elevator cabin ambiance with a soft muffled high-speed elevator hum and a subtle chime.\n"
            "non_diegetic_music: Dramatic cliffhanger modern luxury thriller piano and rising orchestral strings finale sting, controlled cleanly beneath her clear Mandarin dialogue."
        ),
    },
]


def _find_keyframe(idx: int) -> Path:
    cands = sorted(ARTIFACT_DIR.glob(f"ep03_shot{idx:02d}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
        raise FileNotFoundError(f"Missing keyframe for ep03 shot {idx:02d} in {ARTIFACT_DIR}")
    return cands[0]


def boot_colab_h3_and_seedvr2() -> dict:
    """启动 MiniMax-H3 + SeedVR2 7B FP16（复用 Google Drive 缓存，跳过 IndexTTS-2）。"""
    if SESSION_FILE.is_file():
        try:
            sess = json.loads(SESSION_FILE.read_text(encoding="utf-8"))
            req = urllib.request.Request(
                f"{sess['control_url']}/health",
                headers={"Authorization": f"Bearer {sess['control_token']}"},
            )
            with urllib.request.urlopen(req, timeout=8) as r:
                if r.status == 200:
                    print(f"[reuse] Existing Colab A100 live: {sess['comfy_url']}", flush=True)
                    return sess
        except Exception:
            pass

    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=75.0))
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
            r = mcp.call_tool("run_code_cell", {"cellId": cid}, timeout=timeout)
            out, err = compute._extract_cell_stdout(r)
            if err:
                raise RuntimeError(f"Colab cell error: {err}\n{out[-500:]}")
            parsed = compute._parse_marker_json(out, marker)
            if parsed is None:
                raise RuntimeError(f"Marker {marker} missing: {out[-500:]}")
            return parsed

        env = run_cell(0, compute._build_env_check_code(), "FILMKIT_ENV:", 60.0)
        print(f"[colab] ENV: {env}", flush=True)
        if not env.get("has_gpu"):
            raise RuntimeError("AWAITING_GPU: Colab 当前为 CPU 运行时，请在 Chrome 中切换为 A100 后重试。")

        print("[colab] Setup ComfyUI + MiniMax-H3 + SeedVR2 7B FP16 (no IndexTTS)...", flush=True)
        setup_code = compute._build_setup_code(
            ["h3", "seedvr2_fp16"],
            use_gdrive_cache=True,
            gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
            with_indextts=False,
        )
        setup_info = run_cell(1, setup_code, "FILMKIT_SETUP:", 1200.0)
        print(
            f"[colab] SETUP: cache_hits={setup_info.get('cache_hits')}/{len(setup_info.get('models', []))}, "
            f"gdrive={setup_info.get('gdrive_mounted')}, elapsed={setup_info.get('elapsed_s')}s",
            flush=True,
        )

        token = secrets.token_urlsafe(24)
        ready = run_cell(2, compute._build_launch_code(token, with_indextts=False), "FILMKIT_READY:", 180.0)
        ready["control_token"] = token
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: comfy={ready['comfy_url']} gpu={ready['gpu']}", flush=True)
        return ready
    finally:
        mcp.close()


def shutdown_colab(sess: dict):
    try:
        req = urllib.request.Request(
            f"{sess['control_url']}/shutdown",
            data=b"{}",
            headers={"Authorization": f"Bearer {sess['control_token']}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            print(f"[colab] SHUTDOWN HTTP {r.status}: {r.read().decode()}", flush=True)
    except Exception as e:
        print(f"[colab] SHUTDOWN WARN: {e}", flush=True)


def run_pod_render_stage_major(sess: dict):
    """在 k3s-nas deploy/filmkit Pod 内两阶段跑完 8 镜：阶段一全 H3 -> 释显存 -> 阶段二全 SeedVR2 7B FP16 1080P。"""
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    print(f"[k8s] Using pod {pod}", flush=True)

    pod_work = "/data/filmkit/films/divorce_acquirer_ep03"
    pod_kf = f"{pod_work}/keyframes"
    pod_clips = f"{pod_work}/clips_h3"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_kf, pod_clips], check=True)

    for s in EP03_SHOTS:
        idx = s["idx"]
        kf = _find_keyframe(idx)
        dst = f"{pod_kf}/shot_{idx:02d}.jpg"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
        print(f"[k8s] Uploaded keyframe shot_{idx:02d}.jpg <- {kf.name}", flush=True)

    manifest = {"comfy_url": sess["comfy_url"], "shots": EP03_SHOTS}
    tmp_manifest = Path("/tmp/ep03_h3_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    pod_script = r'''
import json, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

work = Path("/data/filmkit/films/divorce_acquirer_ep03")
manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
host = manifest["comfy_url"]
client = ComfyClient(host, timeout=90)
ff = vid.find_ffmpeg(None)
fp = vid.find_ffprobe(ff)

# 等待 trycloudflare DNS 生效且 UNETLoader 返回 H3 + SeedVR2 7B FP16 权重
for attempt in range(25):
    try:
        models, notes = graphs.resolve_all(client, {"engine": "h3", "upscale_model": "7b_fp16"}, with_upscale=True)
        print("RESOLVED_MODELS:", json.dumps(models, ensure_ascii=False), flush=True)
        break
    except Exception as e:
        print(f"WAIT_TUNNEL ({attempt+1}/25): {e}", flush=True)
        time.sleep(3)
else:
    raise RuntimeError("Tunnel/models failed to resolve in time")

cfg_h3 = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
cfg_sr = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab"}
clips_dir = work / "clips_h3"
clips_dir.mkdir(parents=True, exist_ok=True)

print("=== STAGE 1: MiniMax-H3 (8 shots) ===", flush=True)
for s in manifest["shots"]:
    idx = s["idx"]
    raw_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
    if raw_mp4.is_file() and raw_mp4.stat().st_size > 200_000:
        print(f"[H3 shot {idx:02d}] SKIP already rendered ({raw_mp4.stat().st_size//1024} KB)", flush=True)
        continue
    kf = work / "keyframes" / f"shot_{idx:02d}.jpg"
    t0 = time.time()
    up = client.upload(kf)
    ff_name = up["name"] if isinstance(up, dict) else str(up)
    graph = graphs.h3_graph(cfg_h3, models, s["prompt"], s["seed"], s["length"], f"ep03_h3_s{idx:02d}", first_frame=ff_name)
    pid = client.submit(graph)
    print(f"[H3 shot {idx:02d}] SUBMITTED pid={pid} len={s['length']}f", flush=True)
    entry = client.wait(pid, timeout=1800, on_tick=lambda el, i=idx: print(f"  [H3 shot {i:02d}] {int(el)}s...", flush=True) if int(el) % 30 < 3 else None)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError(f"H3 shot {idx:02d} produced no video outputs")
    client.download(outs[0], raw_mp4)
    w, h = vid.probe_resolution(raw_mp4, ff, fp)
    print(f"[H3 shot {idx:02d}] DONE {w}x{h} {raw_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s", flush=True)

print("=== FREEING VRAM BEFORE SEEDVR2 7B FP16 ===", flush=True)
try:
    client.free()
except Exception as e:
    print(f"FREE WARN: {e}", flush=True)
time.sleep(3)

print("=== STAGE 2: SeedVR2 7B FP16 True 1080P (8 shots) ===", flush=True)
for s in manifest["shots"]:
    idx = s["idx"]
    raw_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
    sr_mp4 = clips_dir / f"shot_{idx:02d}_1080p_seedvr2.mp4"
    if sr_mp4.is_file() and sr_mp4.stat().st_size > 1_000_000:
        w, h = vid.probe_resolution(sr_mp4, ff, fp)
        if min(w, h) >= 1080:
            print(f"[SR shot {idx:02d}] SKIP already {w}x{h} ({sr_mp4.stat().st_size/1024/1024:.2f} MB)", flush=True)
            continue
    t0 = time.time()
    up = client.upload(raw_mp4)
    vid_name = up["name"] if isinstance(up, dict) else str(up)
    graph = graphs.seedvr2_graph(cfg_sr, models, vid_name, f"ep03_sr1080_s{idx:02d}")
    pid = client.submit(graph)
    print(f"[SR shot {idx:02d}] SUBMITTED pid={pid}", flush=True)
    entry = client.wait(pid, timeout=2400, on_tick=lambda el, i=idx: print(f"  [SR shot {i:02d}] {int(el)}s...", flush=True) if int(el) % 30 < 3 else None)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError(f"SeedVR2 shot {idx:02d} produced no video outputs")
    client.download(outs[0], sr_mp4)
    w, h = vid.probe_resolution(sr_mp4, ff, fp)
    if min(w, h) < 1080:
        raise RuntimeError(f"SeedVR2 shot {idx:02d} unexpected res {w}x{h} (expected 1080x1920)")
    print(f"[SR shot {idx:02d}] DONE {w}x{h} {sr_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s", flush=True)

print("ALL_8_EP03_1080P_DONE", flush=True)
'''
    tmp_runner = Path("/tmp/ep03_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)

    # 拉回全部 8 条真 1080P 超分成片到本机
    local_clips = LOCAL_OUT / "clips_h3"
    local_clips.mkdir(parents=True, exist_ok=True)
    for s in EP03_SHOTS:
        idx = s["idx"]
        src_pod = f"{pod_clips}/shot_{idx:02d}_1080p_seedvr2.mp4"
        dst_local = local_clips / f"shot_{idx:02d}_1080p_seedvr2.mp4"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)
        print(f"[pull] {dst_local.name} ({dst_local.stat().st_size/1024/1024:.2f} MB)", flush=True)


def master_and_sync_ep03():
    """使用升级版 filmkit.video 输出真 1080x1920 @ 24fps 第 3 集母版，并同步线上演播台第 3 集。"""
    clips_dir = LOCAL_OUT / "clips_h3"
    work = LOCAL_OUT / "_work"
    work.mkdir(parents=True, exist_ok=True)

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"

    segments: list[str] = []
    durations: list[float] = []
    sub_entries: list[tuple[float, float, str]] = []
    sub_pauses: list[list[float]] = []
    cur_t = 0.0

    for s in EP03_SHOTS:
        idx = s["idx"]
        src_mp4 = clips_dir / f"shot_{idx:02d}_1080p_seedvr2.mp4"
        assert src_mp4.is_file(), f"Missing {src_mp4}"
        w, h = vid.probe_resolution(src_mp4, ff, fp)
        seg_name = f"seg_{idx:02d}.mp4"
        seg_path = work / seg_name
        vid.normalize_clip(ff, src_mp4, seg_path, 1080, 1920, 24, crf=16, preset="medium", threads=1)
        dur = vid.probe_duration(seg_path, ff, fp)
        segments.append(seg_name)
        durations.append(dur)

        pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
        sub_pauses.append([cur_t + t for t in pauses])
        sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
        print(f"[seg {idx:02d}] src={w}x{h} dur={dur:.2f}s pauses={len(pauses)} @ [{cur_t:.2f}..{cur_t+dur:.2f}]", flush=True)
        cur_t += dur

    end_dur = 2.4
    vid.make_end_card(
        ff, work, "_endcard.mp4",
        width=1080, height=1920, fps=24, duration=end_dur,
        text="第 3 集 完|豪门婆婆携律师团杀到，真假千金曝光？|关注追更 · 第 4 集",
        crf=16, preset="medium", threads=1,
    )
    segments.append("_endcard.mp4")
    durations.append(end_dur)
    total = sum(durations)

    ass_name = "divorce_acquirer_ep03.ass"
    vid.write_ass(
        work / ass_name,
        sub_entries,
        width=1080, height=1920,
        preset="cinema_sub",
        title_banner="离婚当天，前夫公司\n最大收购方竟然是我|第 3 集",
        split_sentences=True,
        subtitle_pauses=sub_pauses,
    )
    sub_flt = vid.build_ass_filter(ass_name)
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", "divorce_acquirer_ep03_h3_1080p_final.mp4",
        subtitle_filter=sub_flt,
        native_audio=native_audio,
        native_volume=1.0,
        fade_out=2.0,
        total=total,
        crf=16,
        preset="medium",
        threads=1,
        loudnorm=True,
        target_lufs=-15.0,
        film_finish=False,
    )
    final_local = LOCAL_OUT / "divorce_acquirer_ep03_h3_1080p_final.mp4"
    shutil.copy2(out_mp4, final_local)
    final_art = ARTIFACT_DIR / "divorce_acquirer_ep03_h3_1080p_final.mp4"
    shutil.copy2(out_mp4, final_art)
    print(f"EP03_MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 切 3 段 540x960 QA 抽检片段供音画核验
    for qname, st_s, d_s in [
        ("ep03_qa_open.mp4", 0.0, 14.5),
        ("ep03_qa_mid.mp4", max(0.0, total * 0.44), 15.0),
        ("ep03_qa_finale.mp4", max(0.0, total - 16.5), 16.5),
    ]:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
            "-t", f"{d_s:.2f}",
            "-vf", "scale=540:960:flags=lanczos",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size//1024} KB)", flush=True)

    # 同步真 1080P 成片与 8 镜候选进线上 Studio 第 3 集 (81817a8e48)
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    pod_ep_dir = "/data/filmkit/films/divorce_acquirer_ep03"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/divorce_acquirer_ep03_final.mp4"], check=True)
    sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{EP03_ID}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep03/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_ep03')
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep03/clips_h3/shot_{{idx:02d}}_1080p_seedvr2.mp4', kind='clip', source='comfy_h3+seedvr2:7b_fp16')
s.close()
print('STUDIO_EP03_SYNCED:', len(shots))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "master":
        master_and_sync_ep03()
        return
    sess = boot_colab_h3_and_seedvr2()
    try:
        run_pod_render_stage_major(sess)
    finally:
        shutdown_colab(sess)
    master_and_sync_ep03()


if __name__ == "__main__":
    main()
