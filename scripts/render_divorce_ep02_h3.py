#!/usr/bin/env python3
"""《离婚当天，前夫公司最大收购方竟然是我》第2集 · MiniMax-H3 原生音画快速成片脚本（跳过 SeedVR2 超分）。

直接复用生产级 filmkit.serve.engines.build_h3_multimodal_prompt 与 filmkit.video 精剪管线：
1) 本机通过 colab-mcp 拉起 Colab A100 + ComfyUI + 仅 MiniMax-H3 模型（复用 Google Drive 缓存，跳过 SeedVR2 与 IndexTTS-2）。
2) 在 k3s-nas deploy/filmkit Pod 内直连 Colab 隧道（避开本机代理 TLS 抖动），逐镜生成 576x1024 @ 24fps 原生中英音画视频。
3) 全部 8 镜下载落地后立即调用控制通道 runtime.unassign() 关机停表。
4) 调用升级版 filmkit.video（48kHz 切点防爆音包络 + -15 LUFS + 竖屏片头自动折行 + 标点簇字幕 + 片尾追更卡）输出成片并同步线上演播台第 2 集。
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
from filmkit.serve import compute, engines

SESSION_FILE = Path("/tmp/colab_h3_ep02_session.json")
LOCAL_OUT = ROOT / "films" / "divorce_acquirer_ep02"
ARTIFACT_DIR = Path("/Users/haixingdong/.gemini/antigravity/brain/47de008c-6e3f-4252-8413-49f099658b5e")
EP02_ID = "6ad835cf72"
PROJ_ID = "fd08b3f1f8"

VOICE_GU = "natural realistic contemporary 29-year-old mainland Chinese male baritone voice, clean modern conversational Mandarin, zero theatrical cadence"
VOICE_LIN = "natural realistic contemporary 26-year-old Shanghai female voice, calm poised cool clear conversational Mandarin, zero costume-drama or broadcast cadence"
VOICE_SU = "natural realistic contemporary 24-year-old young mainland Chinese female voice, bright crisp slightly spoiled modern Mandarin, zero theatrical cadence"
VOICE_ZHOU = "natural realistic mature 58-year-old mainland Chinese male executive voice, urgent crisp modern Mandarin, zero theatrical cadence"

EP02_SHOTS = [
    {
        "idx": 1,
        "speaker": "顾承泽",
        "line": "少在这儿装神弄鬼！你一个在家洗了三年碗的女人，拿份假合同就想唬住全场？保安呢，把她轰出去！",
        "length": 175,
        "seed": 6201,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action medium-close three-quarter boardroom shot inside a bright sunlit Shanghai Lujiazui glass penthouse overlooking the Oriental Pearl Tower skyline. "
            f"The camera pushes in slowly with controlled dramatic tension. "
            f"On the center-left, handsome 29-year-old Chinese CEO Gu Chengze (S1) in a dark charcoal slim-fit suit slams both palms lightly onto the glossy black stone conference table, leaning forward angrily while glaring off-camera right-front toward his ex-wife with arrogant disbelief, then flicking one hand toward the door in fury. "
            f"Speaking in a {VOICE_GU}, furious and condescending, (S1) says: <d>[Chinese] 少在这儿装神弄鬼！你一个在家洗了三年碗的女人，拿份假合同就想唬住全场？保安呢，把她轰出去！</d> "
            f"Seated softly blurred in the right midground behind him, glamorous Su Qing (S2) in her burgundy sleeveless dress keeps her lips strictly closed, looking tense and anxious in the same off-camera right-front direction.\n"
            "overall_soundscape: Crisp modern high-rise glass boardroom indoor acoustics, dull thud of palms tapping a solid glossy black stone conference table, subtle cloth rustle.\n"
            "non_diegetic_music: Very subtle tense modern corporate thriller cello pulse, low in volume beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 2,
        "speaker": "苏晴",
        "line": "承泽别生气，她就是不甘心离婚才演这出戏！这破文件夹，我现在就帮你撕了！",
        "length": 158,
        "seed": 6202,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action depth-layered medium shot inside a bright sunlit Shanghai Lujiazui glass boardroom. "
            f"The camera holds steady with subtle organic handheld breathing. "
            f"In sharp focus on the right-center foreground, dazzling 24-year-old socialite Su Qing (S1) in a burgundy sleeveless luxury dress raises the sleek black-and-gold acquisition folder with both hands, tugging its edge provocatively as if about to rip it open while sneering mockingly off-camera left-front toward Lin Wan. "
            f"Speaking in a {VOICE_SU}, smug and provocatively sarcastic, (S1) says: <d>[Chinese] 承泽别生气，她就是不甘心离婚才演这出戏！这破文件夹，我现在就帮你撕了！</d> "
            f"Standing softly blurred in the left midground behind her shoulder, handsome Gu Chengze (S2) keeps his lips strictly closed with a cold furious gaze directed toward the same off-camera left-front direction.\n"
            "overall_soundscape: Bright airy modern glass boardroom room tone, crisp rustling sound of thick corporate folder and paper held tightly in hands.\n"
            "non_diegetic_music: Subtle sleek urban drama rhythmic pluck low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 3,
        "speaker": "林晚",
        "line": "苏小姐，那份协议每页都有华晟的防伪钢印。你敢撕一页，我就让你赔穿底裤。",
        "length": 158,
        "seed": 6203,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight medium close-up portrait inside a bright sunlit Shanghai Lujiazui glass boardroom. "
            f"The camera pushes in slowly with small amplitude toward her poised face. "
            f"Seated serenely in the black leather chairman's chair, stunning 26-year-old Chinese heiress Lin Wan (S1) in a tailored black luxury silk blazer over an ivory silk turtleneck does not flinch at all; she taps one slender fingertip calmly once on the glossy black tabletop and gazes off-camera left-front with icy amused billionaire authority and a faint knowing micro-smile. "
            f"Speaking in a {VOICE_LIN}, ice-cold calm and effortlessly sharp, (S1) says: <d>[Chinese] 苏小姐，那份协议每页都有华晟的防伪钢印。你敢撕一页，我就让你赔穿底裤。</d> "
            f"Composed natural eye blinking, relaxed poised shoulders, soft daylight gleaming off her pearl stud earring.\n"
            "overall_soundscape: Quiet crisp high-rise glass boardroom acoustics, one single clean soft tap of a fingertip on polished stone table.\n"
            "non_diegetic_music: Subtle cool modern luxury drama piano chord, very low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 4,
        "speaker": "周董",
        "line": "顾总不好了！华晟资本刚刚全网发布撤资公告，咱们的股票三分钟直接跌停，银行催债电话全打爆了！",
        "length": 192,
        "seed": 6204,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action urgent medium shot inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera holds with tense subtle handheld micro-motion. "
            f"Standing abruptly beside the glossy black conference table with the huge boardroom LED financial wall flashing a steep plunging green stock crash chart behind him, distinguished 58-year-old senior board director Zhou (S1) in a dark navy suit and rimless glasses grips his vibrating smartphone tightly, gesturing urgently with his free hand while shouting off-camera left-front toward CEO Gu Chengze in genuine corporate alarm. "
            f"Speaking in a {VOICE_ZHOU}, urgent and alarmed, (S1) says: <d>[Chinese] 顾总不好了！华晟资本刚刚全网发布撤资公告，咱们的股票三分钟直接跌停，银行催债电话全打爆了！</d> "
            f"Blurred executives at the far edge of the table keep their lips closed, turning anxiously toward the plunging green LED stock screen.\n"
            "overall_soundscape: Crisp modern boardroom acoustics, faint muffled vibrating phone alerts and subtle urgent chair scrape.\n"
            "non_diegetic_music: Rising tight corporate crisis string ostinato, low in volume beneath the urgent Mandarin dialogue."
        ),
    },
    {
        "idx": 5,
        "speaker": "顾承泽",
        "line": "撤资？怎么可能！三亿过桥贷款明天到期，华晟一撤资，顾氏明天早上就得破产清算！",
        "length": 175,
        "seed": 6205,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action tight dramatic close-up inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera pushes in slowly toward his stunned pale face. "
            f"Gripping his smartphone tightly in both hands near chest level, handsome 29-year-old Gu Chengze (S1) in his dark charcoal tailored suit stares down at the crashing stock alert on his screen, his face draining pale and his jaw tightening in shaken disbelief as he snaps his head up slightly off-camera right-front. "
            f"Speaking in a {VOICE_GU}, voice shaken and panicked in disbelief, (S1) says: <d>[Chinese] 撤资？怎么可能！三亿过桥贷款明天到期，华晟一撤资，顾氏明天早上就得破产清算！</d> "
            f"Subtle natural shallow breathing, restrained authentic panic in his eyes.\n"
            "overall_soundscape: Tense quiet modern glass boardroom indoor tone with faint muffled smartphone alert chimes.\n"
            "non_diegetic_music: Deep tense modern corporate thriller low cello swell, kept well beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 6,
        "speaker": "林晚",
        "line": "三年前顾氏濒临倒闭，是我暗中注资五亿救活的。现在我只是把属于我的东西，连本带利收回来。",
        "length": 192,
        "seed": 6206,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action heroic low-angle medium shot inside a bright sunlit Shanghai Lujiazui penthouse boardroom with the Oriental Pearl Tower skyline glowing softly through floor-to-ceiling windows behind her. "
            f"The camera glides slowly upward and inward with regal elegance. "
            f"Standing tall and commanding beside the black leather chairman's chair, stunning 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck rests one poised hand lightly on the glossy black conference table, gazing calmly downward and off-camera left-front toward Gu Chengze with unshakeable aristocratic serenity. "
            f"Speaking in a {VOICE_LIN}, measured, commanding, and resonant, (S1) says: <d>[Chinese] 三年前顾氏濒临倒闭，是我暗中注资五亿救活的。现在我只是把属于我的东西，连本带利收回来。</d> "
            f"Sunlight catches the edge of her silky dark hair and pearl stud earring.\n"
            "overall_soundscape: Clean lofty high-rise glass penthouse boardroom ambiance with crisp natural vocal acoustics.\n"
            "non_diegetic_music: Sleek powerful modern luxury drama strings and deep bass pulse, controlled cleanly beneath the Mandarin dialogue."
        ),
    },
    {
        "idx": 7,
        "speaker": "苏晴",
        "line": "林总对不起！合同我一页都没撕！都是顾承泽逼我说的，我跟顾氏一点关系都没有！",
        "length": 175,
        "seed": 6207,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action over-the-shoulder (OTS) medium shot inside a bright sunlit Shanghai Lujiazui glass boardroom. "
            f"The camera holds steady with subtle dramatic handheld tension. "
            f"Anchored on the far-left foreground edge by the softly blurred dark charcoal suit shoulder of Gu Chengze (S2, strictly silent, facing away), sharp focus locks onto glamorous 24-year-old Su Qing (S1) in her burgundy sleeveless dress on the right-center. Panicking, she hurriedly places the black-and-gold folder safely back onto the glossy table, steps half a step away from Gu Chengze, and raises one trembling hand defensively while pleading off-camera left-front toward Lin Wan. "
            f"Speaking in a {VOICE_SU}, frantic, trembling, and desperately pleading, (S1) says: <d>[Chinese] 林总对不起！合同我一页都没撕！都是顾承泽逼我说的，我跟顾氏一点关系都没有！</d>\n"
            "overall_soundscape: Crisp modern glass boardroom indoor tone, soft hurried thump of folder set back onto glossy stone table, faint heel step.\n"
            "non_diegetic_music: Subtle tense urban drama strings pulse low beneath the clear Mandarin dialogue."
        ),
    },
    {
        "idx": 8,
        "speaker": "林晚",
        "line": "顾承泽，现在跪下来求我签字的人，轮到你了。十分钟后，顾氏正式更名华晟！",
        "length": 175,
        "seed": 6208,
        "prompt": (
            "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
            f"integrated_multimodal_description: [Shot 1] High-budget modern Chinese S+ urban television drama, live-action iconic over-the-shoulder (OTS) confrontation close-up inside a bright sunlit Shanghai Lujiazui glass penthouse boardroom. "
            f"The camera pushes in slowly with regal cinematic power. "
            f"On the far-right foreground edge, the softly blurred dark charcoal suit shoulder of defeated Gu Chengze (S2, strictly silent, slumped slightly) anchors the frame. Across the glossy black conference table in razor-sharp focus, radiant 26-year-old billionaire Lin Wan (S1) in her tailored black silk blazer and ivory turtleneck smoothly holds up the small dark burgundy-red Chinese divorce booklet at chest height in one slender hand, gazing directly across at Gu Chengze with a cool, breathtaking, triumphant micro-smile. "
            f"Speaking in a {VOICE_LIN}, cool, decisive, and victoriously commanding, (S1) says: <d>[Chinese] 顾承泽，现在跪下来求我签字的人，轮到你了。十分钟后，顾氏正式更名华晟！</d> "
            f"Bright golden-cool Lujiazui skyline light glows softly behind her.\n"
            "overall_soundscape: Refined quiet penthouse glass boardroom acoustics, subtle crisp rustle as she raises the small red booklet.\n"
            "non_diegetic_music: Dramatic climactic modern luxury corporate drama orchestral piano and strings finale sting, controlled cleanly beneath her clear Mandarin voice."
        ),
    },
]


def _find_keyframe(idx: int) -> Path:
    cands = sorted(ARTIFACT_DIR.glob(f"ep02_shot{idx:02d}*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not cands:
        raise FileNotFoundError(f"Missing keyframe for ep02 shot {idx:02d} in {ARTIFACT_DIR}")
    return cands[0]


def boot_colab_h3_only() -> dict:
    """只启动 MiniMax-H3 模型（不装 SeedVR2，不装 IndexTTS-2），复用 Google Drive 缓存极速冷启。"""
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
        print(f"[colab] SETUP: cache_hits={setup_info.get('cache_hits')}/{len(setup_info.get('models', []))}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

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
    """把 8 张首帧上传到 k3s-nas deploy/filmkit Pod，在集群内直连 Colab 隧道跑 MiniMax-H3（无超分）。"""
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    print(f"[k8s] Using pod {pod}", flush=True)

    pod_work = "/data/filmkit/films/divorce_acquirer_ep02"
    pod_kf = f"{pod_work}/keyframes"
    pod_clips = f"{pod_work}/clips_h3"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", pod_kf, pod_clips], check=True)

    # 拷贝 8 张锁定首帧图进 Pod
    for s in EP02_SHOTS:
        idx = s["idx"]
        kf = _find_keyframe(idx)
        dst = f"{pod_kf}/shot_{idx:02d}.jpg"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(kf), f"memento/{pod}:{dst}"], check=True)
        print(f"[k8s] Uploaded keyframe shot_{idx:02d}.jpg <- {kf.name}", flush=True)

    # 写任务清单 JSON 到 Pod
    manifest = {"comfy_url": sess["comfy_url"], "shots": EP02_SHOTS}
    tmp_manifest = Path("/tmp/ep02_h3_manifest.json")
    tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_manifest), f"memento/{pod}:{pod_work}/manifest.json"], check=True)

    # Pod 内执行脚本：逐镜跑 MiniMax-H3 I2V（跳过 SeedVR2）
    pod_script = r'''
import json, sys, time
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs

work = Path("/data/filmkit/films/divorce_acquirer_ep02")
manifest = json.loads((work / "manifest.json").read_text(encoding="utf-8"))
host = manifest["comfy_url"]
client = ComfyClient(host, timeout=90)

# 等待 trycloudflare DNS 生效且 UNETLoader 返回 H3 权重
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
    prefix = f"ep02_h3_s{idx:02d}"
    graph = graphs.h3_graph(cfg, models, s["prompt"], s["seed"], s["length"], prefix, first_frame=ff_name)
    pid = client.submit(graph)
    print(f"[shot {idx:02d}] SUBMITTED pid={pid} len={s['length']}f", flush=True)
    entry = client.wait(pid, timeout=1800, on_tick=lambda el, i=idx: print(f"  [shot {i:02d}] {int(el)}s...", flush=True) if int(el) % 30 < 3 else None)
    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
    if not outs:
        raise RuntimeError(f"Shot {idx:02d} produced no video outputs")
    client.download(outs[0], out_mp4)
    print(f"[shot {idx:02d}] DONE {out_mp4.stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s", flush=True)

print("ALL_8_EP02_H3_DONE", flush=True)
'''
    tmp_runner = Path("/tmp/ep02_pod_runner.py")
    tmp_runner.write_text(pod_script, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(tmp_runner), f"memento/{pod}:{pod_work}/pod_runner.py"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", f"{pod_work}/pod_runner.py"], check=True)

    # 拉回本机供精剪与 QA 抽检
    local_clips = LOCAL_OUT / "clips_h3"
    local_clips.mkdir(parents=True, exist_ok=True)
    for s in EP02_SHOTS:
        idx = s["idx"]
        src_pod = f"{pod_clips}/shot_{idx:02d}_h3_raw.mp4"
        dst_local = local_clips / f"shot_{idx:02d}_h3_raw.mp4"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)
        print(f"[pull] {dst_local.name} ({dst_local.stat().st_size/1024/1024:.2f} MB)", flush=True)


def master_and_sync_ep02():
    """使用升级版 filmkit.video 精剪成片（576x1024 原始 H3，不做 SeedVR2 超分），并同步到线上演播台第 2 集。"""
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

    for s in EP02_SHOTS:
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

    # 拼接片尾追更卡
    end_dur = 2.4
    vid.make_end_card(
        ff, work, "_endcard.mp4",
        width=576, height=1024, fps=24, duration=end_dur,
        text="第 2 集 完|顾承泽当场下跪，她会签字吗？|关注追更 · 第 3 集",
        crf=16, preset="medium", threads=1,
    )
    segments.append("_endcard.mp4")
    durations.append(end_dur)
    total = sum(durations)

    ass_name = "divorce_acquirer_ep02.ass"
    vid.write_ass(
        work / ass_name,
        sub_entries,
        width=576, height=1024,
        preset="cinema_sub",
        title_banner="离婚当天，前夫公司\n最大收购方竟然是我|第 2 集",
        split_sentences=True,
        subtitle_pauses=sub_pauses,
    )
    sub_flt = vid.build_ass_filter(ass_name)
    vid.concat_video(ff, work, segments, "_cat.mp4")
    native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", "divorce_acquirer_ep02_h3_nosr_final.mp4",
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
    final_local = LOCAL_OUT / "divorce_acquirer_ep02_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_local)
    final_art = ARTIFACT_DIR / "divorce_acquirer_ep02_h3_nosr_final.mp4"
    shutil.copy2(out_mp4, final_art)
    print(f"EP02_MASTER_DONE: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

    # 切 3 段 QA 抽检片段
    for qname, st_s, d_s in [
        ("ep02_qa_open.mp4", 0.0, 14.0),
        ("ep02_qa_mid.mp4", max(0.0, total * 0.42), 15.0),
        ("ep02_qa_finale.mp4", max(0.0, total - 16.0), 16.0),
    ]:
        qpath = ARTIFACT_DIR / qname
        subprocess.run([
            ff, "-y", "-v", "error", "-ss", f"{st_s:.2f}", "-i", str(final_local),
            "-t", f"{d_s:.2f}", "-c:v", "libx264", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", str(qpath),
        ], check=True)
        print(f"QA_CLIP: {qpath.name} ({qpath.stat().st_size//1024} KB)", flush=True)

    # 同步成片与 8 镜候选进线上 Studio 第 2 集 (6ad835cf72)
    kube = os.path.expanduser("~/.kube/config-nas.yaml")
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "get", "pod", "-l", "app=filmkit", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    pod_ep_dir = "/data/filmkit/films/divorce_acquirer_ep02"
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{pod_ep_dir}/divorce_acquirer_ep02_final.mp4"], check=True)
    sync_py = f"""
import sys
sys.path.insert(0, '/app')
from pathlib import Path
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
shots = s.list_shots('{EP02_ID}')
for sh in shots:
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep02/keyframes/shot_{{idx:02d}}.jpg', kind='image', source='gemini_splus_ep02')
    s.add_shot_candidate(sh['id'], path=f'films/divorce_acquirer_ep02/clips_h3/shot_{{idx:02d}}_h3_raw.mp4', kind='clip', source='comfy_h3:ep02_576p_nosr')
s.close()
print('STUDIO_EP02_SYNCED:', len(shots))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    if mode == "master":
        master_and_sync_ep02()
        return
    sess = boot_colab_h3_only()
    try:
        run_pod_render(sess)
    finally:
        shutdown_colab(sess)
    master_and_sync_ep02()


if __name__ == "__main__":
    main()
