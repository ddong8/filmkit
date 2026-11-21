#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第5集 · MiniMax-H3 原生音画剧情定稿版（先成剧情、确认后再超分）。

流程：
1) 本机通过 colab-mcp 拉起 Colab A100 + ComfyUI + 仅 MiniMax-H3 权重（跳过 SeedVR2 与 IndexTTS-2）。
2) 在 k3s-nas deploy/filmkit Pod 内直连 Colab 隧道，逐镜生成 576x1024 @ 24fps 原生音画视频。
3) 全部 8 镜下载落地后立即调用控制通道 `runtime.unassign()` 关机停表。
4) 调用升级版 `filmkit.video`（48kHz 切点抗爆音 + -15 LUFS + 竖屏片头折行 + 标点簇字幕 + 片尾追更卡）输出成片并同步线上演播台第 5 集 (`a22918788b`)。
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

SESSION_FILE = Path("/tmp/colab_h3_ep05_session.json")
LOCAL_OUT = ROOT / "films" / "divorce_acquirer_ep05"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
EP05_ID = "a22918788b"
PROJ_ID = "fd08b3f1f8"

VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_ZHOU = "natural realistic mature 58-year-old mainland Chinese male executive voice, urgent crisp modern Mandarin, zero theatrical cadence"
VOICE_MATRIARCH = "natural realistic authoritative 66-year-old wealthy Shanghai Chinese matriarch female voice, sharp aristocratic commanding Mandarin, zero theatrical cadence"
VOICE_LU = "natural realistic supreme commanding 56-year-old Beijing Chinese billionaire patriarch male voice, deep resonant calm authoritative Mandarin, zero theatrical cadence"

EP05_SHOTS = [
    {
        "idx": 1,
        "speaker": "顾老太太",
        "line": "陆老爷子……这都是误会！晚晚是我们顾家明媒正娶的媳妇，刚才是承泽糊涂闹别扭……",
        "length": 175,
        "seed": 6501,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action medium shot inside a soaring sunlit white-marble Shanghai Lujiazui corporate skyscraper lobby. "
            f"The camera pushes in slowly with dramatic tension. "
            f"Standing center-right in her dark plum-black Chinese couture jacket with emerald jade brooch and earrings, 66-year-old Matriarch Gu (S1) suddenly looks pale and shaken beneath her aristocratic composure, tightening both hands around her gold-topped rosewood cane while forcing a stiff, nervous conciliatory smile toward off-camera left-front. "
            f"Speaking in a {VOICE_MATRIARCH}, flustered, suddenly conciliatory, and anxiously trying to smooth things over, (S1) says: <d>[Chinese] 陆老爷子……这都是误会！晚晚是我们顾家明媒正娶的媳妇，刚才是承泽糊涂闹别扭……</d> "
            f"Two softly blurred dark-suited corporate lawyers standing behind her look down nervously and step slightly back, keeping their lips strictly closed.\n"
            "overall_soundscape: Spacious sunlit marble corporate lobby room acoustics, quiet nervous shift of shoes on polished stone.\n"
            "non_diegetic_music: Subtle tense modern urban family drama cello underscore, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 2,
        "speaker": "陆震庭",
        "line": "误会？刚才你拿假鉴定骂我女儿是野丫头的时候，怎么不说误会？传我指令，京沪两地全面封杀顾氏！",
        "length": 192,
        "seed": 6502,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action slightly low-angle commanding medium two-shot inside a soaring sunlit white-marble Shanghai skyscraper lobby. "
            f"The camera pushes in steadily with overwhelming executive authority. "
            f"In sharp foreground focus on center-left, imposing 56-year-old Beijing billionaire patriarch Lu Zhenting (S1) in his draped midnight-black cashmere overcoat over a bespoke charcoal three-piece suit narrows his piercing eyes off-camera right-front, gesturing firmly once with his raised right hand as he delivers a ruthless blacklist order. "
            f"Speaking in a {VOICE_LU}, ice-cold, resonant, furious, and overwhelmingly commanding, (S1) says: <d>[Chinese] 误会？刚才你拿假鉴定骂我女儿是野丫头的时候，怎么不说误会？传我指令，京沪两地全面封杀顾氏！</d> "
            f"Standing serenely half a step behind his shoulder on the right midground, radiant 26-year-old Lin Wan (S2) keeps her lips strictly closed with poised cool stillness, gazing calmly in the same off-camera direction.\n"
            "overall_soundscape: Grand glass-and-marble corporate lobby acoustics with crisp authoritative vocal resonance.\n"
            "non_diegetic_music: Sweeping dramatic modern corporate thriller low strings and brass pulse, controlled cleanly beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 3,
        "speaker": "顾承泽",
        "line": "爸……不，陆董！晚晚！我真的知道错了！律师团我马上解散，求你们给顾家留条活路吧！",
        "length": 192,
        "seed": 6503,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a sunlit white-marble Shanghai corporate skyscraper lobby with the Lujiazui skyline visible through the glass windows behind. "
            f"The camera holds with tense subtle handheld micro-motion. "
            f"Framed past the softly blurred midnight-black cashmere overcoat shoulder and silver-templed head of Chairman Lu Zhenting (S2, strictly silent, facing away) on the far-left foreground edge, razor-sharp focus locks onto pale, panicked 29-year-old Gu Chengze (S1) in his dark charcoal suit leaning forward desperately with furrowed brows and pleading wide eyes, raising both hands slightly in an urgent begging gesture. "
            f"Speaking in a {VOICE_GU}, frantic, trembling, breathless, and desperately pleading, (S1) says: <d>[Chinese] 爸……不，陆董！晚晚！我真的知道错了！律师团我马上解散，求你们给顾家留条活路吧！</d>\n"
            "overall_soundscape: Bright airy marble skyscraper lobby acoustics with subtle natural indoor reverb and faint fabric rustle.\n"
            "non_diegetic_music: Tense modern urban drama strings tension underscore low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 4,
        "speaker": "林晚",
        "line": "顾承泽，别叫我爸。顾氏已被华晟全资接管，你们名下所有抵押资产，法院半小时后上门查封。",
        "length": 192,
        "seed": 6504,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium close-up inside a sunlit ivory-marble Shanghai skyscraper lobby. "
            f"The camera pushes in smoothly with composed aristocratic power. "
            f"Framed past the softly blurred dark charcoal suit shoulder of Gu Chengze (S2, strictly silent, facing away) at the far-right foreground edge, razor-sharp focus locks onto breathtaking 26-year-old Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck across the lobby. Keeping her chin poised and gaze ice-cold and completely unmoved, she delivers the final verdict with effortless cool finality. "
            f"Speaking in a {VOICE_LIN}, icy, calm, detached, and decisively merciless, (S1) says: <d>[Chinese] 顾承泽，别叫我爸。顾氏已被华晟全资接管，你们名下所有抵押资产，法院半小时后上门查封。</d>\n"
            "overall_soundscape: Clean sunlit marble corporate lobby room tone with crisp clear natural vocal acoustics.\n"
            "non_diegetic_music: Sleek restrained modern luxury drama piano and low cello note beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 5,
        "speaker": "周董",
        "line": "顾老太太，警方刚来电！苏晴在机场因涉嫌职务侵占八千万被拦下了，把顾总也全供出来了！",
        "length": 192,
        "seed": 6505,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tracking medium shot inside a soaring sunlit white-marble Shanghai corporate skyscraper lobby. "
            f"The camera glides slightly backward matching his brisk urgent step forward. "
            f"Striding forward into sharp center focus in his navy tailored suit, grey silk tie, and rimless glasses, senior corporate executive Director Zhou (S1) lowers his sleek black smartphone away from his ear with a grave, urgent expression as he reports shocking breaking news off-camera front-left. "
            f"Speaking in a {VOICE_ZHOU}, grave, urgent, crisp, and shocked, (S1) says: <d>[Chinese] 顾老太太，警方刚来电！苏晴在机场因涉嫌职务侵占八千万被拦下了，把顾总也全供出来了！</d> "
            f"Softly blurred dark-suited lawyers walking away in the background keep their lips strictly closed.\n"
            "overall_soundscape: Grand marble lobby acoustics, brisk dress-shoe footsteps slowing on polished stone floor.\n"
            "non_diegetic_music: Sharp corporate crime thriller strings stab and urgent rhythmic pulse low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 6,
        "speaker": "顾老太太",
        "line": "逆子！你不仅逼走了陆家真千金，还为了个狐狸精掏空公司……顾家百年基业全毁在你手里了！",
        "length": 192,
        "seed": 6506,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered dramatic medium two-shot inside a sunlit white-marble Shanghai skyscraper lobby. "
            f"The camera pushes in subtly with tragic intensity. "
            f"In sharp left-center foreground focus, devastated 66-year-old Matriarch Gu (S1) in her dark plum-black Chinese couture jacket and emerald jade brooch sways back slightly leaning heavily on her rosewood cane with her right hand while pointing her trembling left hand furiously toward Gu Chengze, her face twisted in rage and utter collapse. "
            f"Speaking in a {VOICE_MATRIARCH}, heartbroken, trembling with fury, and bitterly despairing, (S1) says: <d>[Chinese] 逆子！你不仅逼走了陆家真千金，还为了个狐狸精掏空公司……顾家百年基业全毁在你手里了！</d> "
            f"Standing frozen on the right midground in softer depth-of-field focus, pale shattered Gu Chengze (S2) stares downward in stunned silent ruin, keeping his lips strictly closed.\n"
            "overall_soundscape: Spacious quiet marble skyscraper lobby acoustics, faint sharp tremor of a wooden cane tip on stone.\n"
            "non_diegetic_music: Dramatic falling minor-key strings and low cello collapse underscore beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 7,
        "speaker": "陆震庭",
        "line": "晚晚，这三年委屈你了。跟爸回京城，今晚陆家百亿认亲宴，我要让全京圈都知道你回来了！",
        "length": 192,
        "seed": 6507,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action cinematic sunlit tracking medium two-shot stepping smoothly outside the towering open glass doors of a Shanghai Lujiazui skyscraper into golden afternoon sunshine, with gleaming black luxury Hongqi L5 flagship sedans parked curbside behind them. "
            f"The camera glides backward smoothly matching their poised stride. "
            f"Walking protectively on the left in his draped midnight-black cashmere overcoat over a bespoke charcoal three-piece suit, imposing 56-year-old Beijing billionaire patriarch Lu Zhenting (S1) turns warmly toward Lin Wan with deep proud fatherly tenderness and supreme confidence. "
            f"Speaking in a {VOICE_LU}, warm, deeply affectionate, yet grandly authoritative and proud, (S1) says: <d>[Chinese] 晚晚，这三年委屈你了。跟爸回京城，今晚陆家百亿认亲宴，我要让全京圈都知道你回来了！</d> "
            f"Walking gracefully beside him on the right in her tailored black silk blazer and ivory turtleneck, radiant 26-year-old Lin Wan (S2) looks warmly back toward her father with a gentle poised smile, keeping her lips strictly closed.\n"
            "overall_soundscape: Bright open sunlit Lujiazui plaza ambiance, crisp measured footsteps transitioning from marble to sunlit stone terrace, subtle distant luxury city breeze.\n"
            "non_diegetic_music: Warm majestic triumphant modern luxury drama piano and soaring strings theme, controlled cleanly beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 8,
        "speaker": "林晚",
        "line": "谢谢爸。不过听说京城陆家还有位替我占了二十六年位置的假千金？正好，今晚一并清算！",
        "length": 192,
        "seed": 6508,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic finale medium close-up outside a sunlit Shanghai Lujiazui glass skyscraper plaza in luminous golden-hour afternoon sunshine. "
            f"The camera pushes in slowly with magnetic queenly charisma. "
            f"Pausing gracefully beside the open rear door of a gleaming black luxury Hongqi flagship sedan with her fingers resting lightly near the glossy black door frame, radiant 26-year-old heiress Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck feels the light afternoon breeze lift a strand of her dark hair as she smiles warmly at first, then narrows her eyes slightly into a breathtaking, razor-sharp, confident smirk of thrilling anticipation. "
            f"Speaking in a {VOICE_LIN}, warm at first then cool, razor-sharp, and deliciously confident, (S1) says: <d>[Chinese] 谢谢爸。不过听说京城陆家还有位替我占了二十六年位置的假千金？正好，今晚一并清算！</d> "
            f"The softly blurred white-gloved chauffeur standing respectfully behind the open car door remains completely motionless and silent.\n"
            "overall_soundscape: Luminous open Shanghai plaza daylight acoustics, gentle afternoon breeze, crisp natural vocal clarity.\n"
            "non_diegetic_music: Dramatic climactic modern luxury urban drama orchestral piano and strings finale cliffhanger swell, controlled cleanly beneath her clear Mandarin dialogue."
        ),
    },
]


def _find_keyframe(idx: int) -> Path:
    cands = sorted(ARTIFACT_DIR.glob(f"ep05_shot{idx:02d}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
        raise FileNotFoundError(f"Missing keyframe for ep05 shot {idx:02d} in {ARTIFACT_DIR}")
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

        env = run_cell(0, compute._build_env_check_code(), "FILMKIT_ENV:", 180.0)
        print(f"[colab] ENV: {env}", flush=True)
        if not env.get("has_gpu"):
            raise RuntimeError("AWAITING_GPU: Colab 当前为 CPU 运行时，请在 Chrome 中切换为 A100 后重试。")

        print("[colab] Setup ComfyUI + MiniMax-H3 (no SeedVR2, no IndexTTS)...", flush=True)
        setup_code = compute._build_setup_code(
            ["h3"],
            use_gdrive_cache=False,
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

    pod_work = "/data/filmkit/films/divorce_acquirer_ep05"
    pod_kf = f"{pod_work}/keyframes"
    pod_clips = f"{pod_work}/clips_h3"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_kf, pod_clips], check=True)

    for s in EP05_SHOTS:
        idx = s["idx"]
        kf = _find_keyframe(idx)
        dst = f"{pod_kf}/shot_{idx:02d}.jpg"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
        print(f"[k8s] Uploaded keyframe shot_{idx:02d}.jpg <- {kf.name}", flush=True)

    manifest = {"comfy_url": sess["comfy_url"], "shots": EP05_SHOTS}
    tmp_manifest = Path("/tmp/ep05_h3_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    pod_script = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs

work = Path("/data/filmkit/films/divorce_acquirer_ep05")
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
    graph = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], f"ep05_h3_s{idx:02d}", first_frame=ff_name)
    pid = client.submit(graph)
    print(f"[shot {idx:02d}] SUBMITTED pid={pid} len={s['length']}f", flush=True)
    entry = client.wait(pid, timeout=1800, on_tick=lambda el, i=idx: print(f"  [shot {i:02d}] {int(el)}s...", flush=True) if int(el) % 30 < 3 else None)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError(f"Shot {idx:02d} produced no video outputs")
    client.download(outs[0], out_mp4)
    print(f"[shot {idx:02d}] DONE {out_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s", flush=True)

print("ALL_8_EP05_H3_DONE", flush=True)
'''
    tmp_runner = Path("/tmp/ep05_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)

    local_clips = LOCAL_OUT / "clips_h3"
    local_clips.mkdir(parents=True, exist_ok=True)
    for s in EP05_SHOTS:
        idx = s["idx"]
        src_pod = f"{pod_clips}/shot_{idx:02d}_h3_raw.mp4"
        dst_local = local_clips / f"shot_{idx:02d}_h3_raw.mp4"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)
        print(f"[pull] {dst_local.name} ({dst_local.stat().st_size/1024/1024:.2f} MB)", flush=True)


def master_and_sync_ep05():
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

    for s in EP05_SHOTS:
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
        text="第 5 集 完|京城陆家百亿认亲宴，假千金迎面撞枪口！|关注追更 · 第 6 集",
        crf=16, preset="medium", threads=1,
    )
    segments.append("_endcard.mp4")
    durations.append(end_dur)
    total = sum(durations)

    ass_name = "divorce_acquirer_ep05.ass"
    vid.write_ass(
        work / ass_name,
        sub_entries,
        width=576, height=1024,
        preset="cinema_sub",
        title_banner="离婚当天，前夫公司\n最大收购方竟然是我|第 5 集",
        split_sentences=True,
        subtitle_pauses=sub_pauses,
    )
    sub_flt = vid.build_ass_filter(ass_name)
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", "divorce_acquirer_ep05_h3_nosr_final.mp4",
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
    final_local = LOCAL_OUT / "divorce_acquirer_ep05_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_local)
    final_art = ARTIFACT_DIR / "divorce_acquirer_ep05_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_art)
    print(f"EP05_MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    for qname, st_s, d_s in [
        ("ep05_qa_open.mp4", 0.0, 15.0),
        ("ep05_qa_mid.mp4", max(0.0, total * 0.44), 15.5),
        ("ep05_qa_finale.mp4", max(0.0, total - 17.0), 17.0),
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
    pod_ep_dir = "/data/filmkit/films/divorce_acquirer_ep05"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/divorce_acquirer_ep05_final.mp4"], check=True)
    sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{EP05_ID}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep05/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_ep05')
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep05/clips_h3/shot_{{idx:02d}}_h3_raw.mp4', kind='clip', source='comfy_h3:ep05_576p_nosr')
s.close()
print('STUDIO_EP05_SYNCED:', len(shots))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "master":
        master_and_sync_ep05()
        return
    sess = boot_colab_h3_only()
    try:
        run_pod_render(sess)
    finally:
        shutdown_colab(sess)
    master_and_sync_ep05()


if __name__ == "__main__":
    main()
