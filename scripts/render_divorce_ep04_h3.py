#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第4集 · MiniMax-H3 原生音画剧情定稿版（先成剧情、确认后再超分）。

流程：
1) 本机通过 colab-mcp 拉起 Colab A100 + ComfyUI + 仅 MiniMax-H3 权重（复用 Google Drive 缓存，跳过 SeedVR2 与 IndexTTS-2）。
2) 在 k3s-nas deploy/filmkit Pod 内直连 Colab 隧道，逐镜生成 576x1024 @ 24fps 原生中英音画视频。
3) 全部 8 镜下载落地后立即调用控制通道 `runtime.unassign()` 关机停表。
4) 调用升级版 `filmkit.video`（48kHz 切点抗爆音 + -15 LUFS + 竖屏片头折行 + 标点簇字幕 + 片尾追更卡）输出成片并同步线上演播台第 4 集 (`dd116be3da`)。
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

SESSION_FILE = Path("/tmp/colab_h3_ep04_session.json")
LOCAL_OUT = ROOT / "films" / "divorce_acquirer_ep04"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
EP04_ID = "dd116be3da"
PROJ_ID = "fd08b3f1f8"

VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_MATRIARCH = "natural realistic authoritative 66-year-old wealthy Shanghai Chinese matriarch female voice, sharp aristocratic commanding Mandarin, zero theatrical cadence"
VOICE_LU = "natural realistic supreme commanding 56-year-old Beijing Chinese billionaire patriarch male voice, deep resonant calm authoritative Mandarin, zero theatrical cadence"

EP04_SHOTS = [
    {
        "idx": 1,
        "speaker": "林晚",
        "line": "顾老太太好大的阵仗，带了十几个律师堵在顾氏大堂，这是要给我办庆功宴？",
        "length": 175,
        "seed": 6401,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic tracking medium shot inside a soaring sunlit white-marble Shanghai Lujiazui corporate skyscraper lobby. "
            f"The camera glides smoothly backward matching her poised entrance. "
            f"Stepping gracefully out of the brushed champagne-brass elevator doors behind her, radiant 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck pauses effortlessly, glancing off-camera right-front toward the waiting crowd with a cool, amused aristocratic micro-smile. "
            f"Speaking in a {VOICE_LIN}, calm, amused, and effortlessly sharp, (S1) says: <d>[Chinese] 顾老太太好大的阵仗，带了十几个律师堵在顾氏大堂，这是要给我办庆功宴？</d>\n"
            "overall_soundscape: Crisp soaring marble skyscraper lobby acoustics, soft elevator chime followed by two clean rhythmic high-heel steps on polished white marble.\n"
            "non_diegetic_music: Sleek restrained modern luxury urban drama cello and piano pulse, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 2,
        "speaker": "顾老太太",
        "line": "林晚，别拿华晟的牌子吓唬我！我已经查清了，你根本不是林家亲生的，当年只是福利院抱来的野丫头！",
        "length": 192,
        "seed": 6402,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action slightly low-angle medium shot inside a soaring sunlit white-marble Shanghai skyscraper lobby. "
            f"The camera pushes in slowly with aristocratic tension. "
            f"Standing imperiously in the sunlit marble lobby flanked by blurred dark-suited lawyers behind her, regal 66-year-old Matriarch Gu (S1) in her dark plum-black new-Chinese haute couture jacket and emerald jade brooch raises her chin scornfully, tapping her gold-topped rosewood cane once lightly while glaring off-camera left-front toward Lin Wan. "
            f"Speaking in a {VOICE_MATRIARCH}, imperious, cold, and sharply scornful, (S1) says: <d>[Chinese] 林晚，别拿华晟的牌子吓唬我！我已经查清了，你根本不是林家亲生的，当年只是福利院抱来的野丫头！</d> "
            f"Blurred lawyers standing behind her keep their lips strictly closed.\n"
            "overall_soundscape: Spacious modern marble corporate lobby room acoustics, one crisp tap of a wooden cane tip on marble floor.\n"
            "non_diegetic_music: Tense modern aristocratic family drama strings ostinato, low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 3,
        "speaker": "顾承泽",
        "line": "妈说得对！一个来历不明的假千金，凭什么吞并顾氏？律师团已经起草了冻结申请，你今天走不出这道门！",
        "length": 192,
        "seed": 6403,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium two-shot inside a sunlit white-marble Shanghai corporate lobby. "
            f"The camera holds with tense subtle handheld micro-motion. "
            f"In sharp focus on the right-center foreground, handsome 29-year-old Gu Chengze (S1) in his dark charcoal suit steps forward beside his mother with desperate regained arrogance, gesturing accusingly off-camera left-front toward Lin Wan. "
            f"Speaking in a {VOICE_GU}, spiteful, loud, and desperately arrogant, (S1) says: <d>[Chinese] 妈说得对！一个来历不明的假千金，凭什么吞并顾氏？律师团已经起草了冻结申请，你今天走不出这道门！</d> "
            f"Standing softly blurred in the left midground beside him, regal Matriarch Gu (S2) keeps her lips strictly closed, nodding coldly with proud approval while gazing in the same off-camera direction.\n"
            "overall_soundscape: Bright airy marble skyscraper lobby acoustics with subtle natural indoor reverb and faint footsteps.\n"
            "non_diegetic_music: Subtle tense corporate drama rhythmic strings pulse low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 4,
        "speaker": "林晚",
        "line": "老太太，林家那点破家产我从来没看上过。至于我的亲生父母是谁，你确定你受得起这份惊吓？",
        "length": 192,
        "seed": 6404,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium close-up inside a sunlit white-marble Shanghai corporate lobby. "
            f"The camera pushes in smoothly with composed power. "
            f"Framed past the softly blurred dark plum couture shoulder of Matriarch Gu (S2, strictly silent, facing away) at the far-right foreground edge, razor-sharp focus locks onto radiant 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck across the lobby. Tilting her chin slightly with serene aristocratic poise, she looks straight across at Matriarch Gu with an icy knowing micro-smile. "
            f"Speaking in a {VOICE_LIN}, calm, icy, and sharply amused, (S1) says: <d>[Chinese] 老太太，林家那点破家产我从来没看上过。至于我的亲生父母是谁，你确定你受得起这份惊吓？</d>\n"
            "overall_soundscape: Clean grand marble corporate lobby room tone with crisp natural vocal acoustics.\n"
            "non_diegetic_music: Subtle sleek cool piano and low cello tension note beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 5,
        "speaker": "顾老太太",
        "line": "狂妄！这是林家给的亲子鉴定报告！你在沪城无亲无故，今天不交出华晟收购函，我就让你身败名裂！",
        "length": 192,
        "seed": 6405,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action dramatic medium close-up inside a sunlit white-marble Shanghai skyscraper lobby. "
            f"The camera pushes in tightly with sharp dramatic tension. "
            f"Furious and imperious, 66-year-old Matriarch Gu (S1) in her dark plum-black Chinese couture jacket and emerald jade brooch shakes a white sealed document folder angrily in one hand while striking the tip of her rosewood cane sharply once against the marble floor, glaring off-camera left-front toward Lin Wan. "
            f"Speaking in a {VOICE_MATRIARCH}, furious, cutting, and threatening, (S1) says: <d>[Chinese] 狂妄！这是林家给的亲子鉴定报告！你在沪城无亲无故，今天不交出华晟收购函，我就让你身败名裂！</d>\n"
            "overall_soundscape: Grand marble lobby acoustics, crisp paper rustle and a sharp resonant strike of a wooden cane tip on stone floor.\n"
            "non_diegetic_music: Escalating corporate family thriller strings tension low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 6,
        "speaker": "顾承泽",
        "line": "妈……快看门外！京A连号红旗车队，那不是京圈陆氏财团陆老爷子的专车吗？！",
        "length": 175,
        "seed": 6406,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium two-shot inside a sunlit white-marble Shanghai skyscraper lobby with towering glass entrance doors and gleaming black flagship sedans visible pulling up outside in daylight. "
            f"The camera pans subtly with stunned urgency. "
            f"In sharp right-center focus, handsome 29-year-old Gu Chengze (S1) in his dark charcoal suit whips his head around staring wide-eyed through the sunlit glass doors outside, lifting one hand slightly toward the glass in pale trembling disbelief. "
            f"Speaking in a {VOICE_GU}, stunned, breathless, and trembling in sudden dread, (S1) says: <d>[Chinese] 妈……快看门外！京A连号红旗车队，那不是京圈陆氏财团陆老爷子的专车吗？！</d> "
            f"Beside him on the left foreground-midground, Matriarch Gu (S2) turns her head sharply toward the glass entrance with her lips strictly closed, her arrogant expression freezing in shock.\n"
            "overall_soundscape: Spacious glass lobby acoustics, faint muffled hum of luxury sedans arriving outside and hushed murmurs.\n"
            "non_diegetic_music: Dramatic deep cinematic bass swell and suspenseful strings rising beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 7,
        "speaker": "陆震庭",
        "line": "谁敢动我陆震庭找了二十六年的亲生女儿？华晟资本，只是我给晚晚练手的见面礼！",
        "length": 175,
        "seed": 6407,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic low-angle tracking medium shot inside the sunlit white-marble Shanghai skyscraper lobby entrance. "
            f"The camera glides smoothly backward matching his commanding stride. "
            f"Striding powerfully inward from the towering sunlit glass entrance doors flanked by two blurred tall dark-suited bodyguards behind him, imposing 56-year-old Beijing billionaire patriarch Lu Zhenting (S1) in a tailored midnight-black cashmere overcoat over a bespoke charcoal suit fixes a devastating, razor-sharp gaze off-camera front-right toward Matriarch Gu and Gu Chengze with effortless supreme authority. "
            f"Speaking in a {VOICE_LU}, deep, calm, resonant, and overwhelmingly authoritative, (S1) says: <d>[Chinese] 谁敢动我陆震庭找了二十六年的亲生女儿？华晟资本，只是我给晚晚练手的见面礼！</d> "
            f"The blurred bodyguards behind him stay strictly silent.\n"
            "overall_soundscape: Grand marble lobby acoustics, steady measured authoritative footsteps on polished stone floor.\n"
            "non_diegetic_music: Majestic sweeping modern luxury drama orchestral cello and brass entrance theme, controlled cleanly beneath his commanding Mandarin voice."
        ),
    },
    {
        "idx": 8,
        "speaker": "林晚",
        "line": "顾老太太，这份亲子鉴定还满意吗？现在，该算算你们顾家欺负我三年的总账了！",
        "length": 175,
        "seed": 6408,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic over-the-shoulder (OTS) finale medium shot inside the sunlit white-marble Shanghai skyscraper lobby. "
            f"The camera pushes in slowly with regal triumphant power. "
            f"Anchored on the far-right foreground edge by the softly blurred dark plum couture shoulder of shocked Matriarch Gu (S2, strictly silent, facing away), razor-sharp focus locks onto radiant 26-year-old Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck standing poised in center-left foreground, while her father Chairman Lu Zhenting (S3, strictly silent with lips closed and a proud stern protective gaze) stands half a step behind her left shoulder in his black cashmere overcoat. "
            f"Lin Wan gazes directly across at Matriarch Gu with a cool, breathtaking, victorious smile. "
            f"Speaking in a {VOICE_LIN}, radiant, cool, and decisively triumphant, (S1) says: <d>[Chinese] 顾老太太，这份亲子鉴定还满意吗？现在，该算算你们顾家欺负我三年的总账了！</d>\n"
            "overall_soundscape: Lofty quiet marble corporate lobby ambiance with clear natural vocal acoustics.\n"
            "non_diegetic_music: Dramatic climactic modern luxury corporate drama orchestral piano and strings finale sting, controlled cleanly beneath her clear Mandarin dialogue."
        ),
    },
]


def _find_keyframe(idx: int) -> Path:
    cands = sorted(ARTIFACT_DIR.glob(f"ep04_shot{idx:02d}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
        raise FileNotFoundError(f"Missing keyframe for ep04 shot {idx:02d} in {ARTIFACT_DIR}")
    return cands[0]


def boot_colab_h3_only() -> dict:
    """只启动 MiniMax-H3（先定稿剧情，不跑 SeedVR2 与 IndexTTS-2）。"""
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

        print("[colab] Setup ComfyUI + MiniMax-H3 (no SeedVR2, no IndexTTS)...", flush=True)
        setup_code = compute._build_setup_code(
            ["h3"],
            use_gdrive_cache=True,
            gdrive_cache_dir="/content/drive/MyDrive/filmkit_models",
            with_indextts=False,
        )
        setup_info = run_cell(1, setup_code, "FILMKIT_SETUP:", 900.0)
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


def run_pod_render(sess: dict):
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    print(f"[k8s] Using pod {pod}", flush=True)

    pod_work = "/data/filmkit/films/divorce_acquirer_ep04"
    pod_kf = f"{pod_work}/keyframes"
    pod_clips = f"{pod_work}/clips_h3"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_kf, pod_clips], check=True)

    for s in EP04_SHOTS:
        idx = s["idx"]
        kf = _find_keyframe(idx)
        dst = f"{pod_kf}/shot_{idx:02d}.jpg"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
        print(f"[k8s] Uploaded keyframe shot_{idx:02d}.jpg <- {kf.name}", flush=True)

    manifest = {"comfy_url": sess["comfy_url"], "shots": EP04_SHOTS}
    tmp_manifest = Path("/tmp/ep04_h3_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    pod_script = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs

work = Path("/data/filmkit/films/divorce_acquirer_ep04")
manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
host = manifest["comfy_url"]
client = ComfyClient(host, timeout=90)

for attempt in range(25):
    try:
        models, notes = graphs.resolve_all(client, {"engine": "h3"}, with_upscale=False)
        print("RESOLVED_MODELS:", json.dumps(models, ensure_ascii=False), flush=True)
        break
    except Exception as e:
        print(f"WAIT_TUNNEL ({attempt+1}/25): {e}", flush=True)
        time.sleep(3)
else:
    raise RuntimeError("Tunnel/models failed to resolve in time")

cfg = {"width": 576, "height": 1024, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple"}
clips_dir = work / "clips_h3"
clips_dir.mkdir(parents=True, exist_ok=True)

for s in manifest["shots"]:
    idx = s["idx"]
    out_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
    if out_mp4.is_file() and out_mp4.stat().st_size > 200_000:
        print(f"[shot {idx:02d}] SKIP already rendered ({out_mp4.stat().st_size//1024} KB)", flush=True)
        continue
    kf = work / "keyframes" / f"shot_{idx:02d}.jpg"
    t0 = time.time()
    up = client.upload(kf)
    ff_name = up["name"] if isinstance(up, dict) else str(up)
    graph = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], f"ep04_h3_s{idx:02d}", first_frame=ff_name)
    pid = client.submit(graph)
    print(f"[shot {idx:02d}] SUBMITTED pid={pid} len={s['length']}f", flush=True)
    entry = client.wait(pid, timeout=1800, on_tick=lambda el, i=idx: print(f"  [shot {i:02d}] {int(el)}s...", flush=True) if int(el) % 30 < 3 else None)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError(f"Shot {idx:02d} produced no video outputs")
    client.download(outs[0], out_mp4)
    print(f"[shot {idx:02d}] DONE {out_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s", flush=True)

print("ALL_8_EP04_H3_DONE", flush=True)
'''
    tmp_runner = Path("/tmp/ep04_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)

    local_clips = LOCAL_OUT / "clips_h3"
    local_clips.mkdir(parents=True, exist_ok=True)
    for s in EP04_SHOTS:
        idx = s["idx"]
        src_pod = f"{pod_clips}/shot_{idx:02d}_h3_raw.mp4"
        dst_local = local_clips / f"shot_{idx:02d}_h3_raw.mp4"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)
        print(f"[pull] {dst_local.name} ({dst_local.stat().st_size/1024/1024:.2f} MB)", flush=True)


def master_and_sync_ep04():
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

    for s in EP04_SHOTS:
        idx = s["idx"]
        src_mp4 = clips_dir / f"shot_{idx:02d}_h3_raw.mp4"
        assert src_mp4.is_file(), f"Missing {src_mp4}"
        seg_name = f"seg_{idx:02d}.mp4"
        seg_path = work / seg_name
        vid.normalize_clip(ff, src_mp4, seg_path, 576, 1024, 24, crf=16, preset="medium", threads=1)
        dur = vid.probe_duration(seg_path, ff, fp)
        segments.append(seg_name)
        durations.append(dur)

        pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
        sub_pauses.append([cur_t + t for t in pauses])
        sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), f"{s['speaker']}：{s['line']}"))
        print(f"[seg {idx:02d}] dur={dur:.2f}s pauses={len(pauses)} @ [{cur_t:.2f}..{cur_t+dur:.2f}]", flush=True)
        cur_t += dur

    end_dur = 2.4
    vid.make_end_card(
        ff, work, "_endcard.mp4",
        width=576, height=1024, fps=24, duration=end_dur,
        text="第 4 集 完|京圈首富亲临认女，顾家彻底变天！|关注追更 · 第 5 集",
        crf=16, preset="medium", threads=1,
    )
    segments.append("_endcard.mp4")
    durations.append(end_dur)
    total = sum(durations)

    ass_name = "divorce_acquirer_ep04.ass"
    vid.write_ass(
        work / ass_name,
        sub_entries,
        width=576, height=1024,
        preset="cinema_sub",
        title_banner="离婚当天，前夫公司\n最大收购方竟然是我|第 4 集",
        split_sentences=True,
        subtitle_pauses=sub_pauses,
    )
    sub_flt = vid.build_ass_filter(ass_name)
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", "divorce_acquirer_ep04_h3_nosr_final.mp4",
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
    final_local = LOCAL_OUT / "divorce_acquirer_ep04_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_local)
    final_art = ARTIFACT_DIR / "divorce_acquirer_ep04_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_art)
    print(f"EP04_MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    for qname, st_s, d_s in [
        ("ep04_qa_open.mp4", 0.0, 15.0),
        ("ep04_qa_mid.mp4", max(0.0, total * 0.44), 15.5),
        ("ep04_qa_finale.mp4", max(0.0, total - 17.0), 17.0),
    ]:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
            "-t", f"{d_s:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size//1024} KB)", flush=True)

    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    pod_ep_dir = "/data/filmkit/films/divorce_acquirer_ep04"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/divorce_acquirer_ep04_final.mp4"], check=True)
    sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{EP04_ID}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep04/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_ep04')
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep04/clips_h3/shot_{{idx:02d}}_h3_raw.mp4', kind='clip', source='comfy_h3:ep04_576p_nosr')
s.close()
print('STUDIO_EP04_SYNCED:', len(shots))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "master":
        master_and_sync_ep04()
        return
    sess = boot_colab_h3_only()
    try:
        run_pod_render(sess)
    finally:
        shutdown_colab(sess)
    master_and_sync_ep04()


if __name__ == "__main__":
    main()
