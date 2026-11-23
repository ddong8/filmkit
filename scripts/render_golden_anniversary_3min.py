#!/usr/bin/env python3
"""《离婚协议签在金婚前夜》3分半精剪版（全 3 集 · 34 镜 · 总时长约 205 秒 / 3 分 25 秒）
提速档 A（G4/A100 双路跨集并发 H3）+ 提速档 B（SafeSageAttention + 20 步剧情版）+ 自动角色声纹锁 (ref2va)

流程：
1) `stage`: 在线上 k3s-nas 演播台同步 3 集 34 镜（约 3 分 25 秒）并上传全部 34 张精选无瑕疵首帧关键帧（0 GPU 消耗）。
2) `render_h3`: 单次拉起 Colab 大显存 GPU（>=75GB 自动双路 W1:8188 + W2:8189），安装 SafeSageAttention，
   20 步双路并发跑完 34 镜原生音画剧情版（预计 ~11–13 分钟，自动声纹锁 + OOM 自动退单路 + 完成后自动停表）。
3) `master_h3`: 压制 3 集分集纯净版（每集 65–73 秒）+ 微信视频号 3 分半完整微电影版（clean_film），同步回写线上演播台。
4) 确认剧情无误后，再运行 `render_1080p` + `master_1080p` 统一双路 1080P 超分。
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.dialogue import detect_speech_pauses
from filmkit.serve import compute

# 复用完整 40 镜素材字典，精选节奏最炸、零瑕疵的 30 镜重组为 3 集 × 10 镜（总时长刚好 3 分钟）
from scripts import render_golden_anniversary_ep01_to_05 as base_mod

SERIES_SLUG = base_mod.SERIES_SLUG
SERIES_NAME = base_mod.SERIES_NAME
CHARACTERS_SPEC = base_mod.CHARACTERS_SPEC
SESSION_FILE = Path("/tmp/colab_golden_anniversary_3min_session.json")
META_FILE = ROOT / "films" / SERIES_SLUG / "studio_meta_3min.json"
ARTIFACT_DIR = base_mod.ARTIFACT_DIR
LOCAL_SERIES_DIR = base_mod.LOCAL_SERIES_DIR
POD_WORK = f"/data/filmkit/films/_batch_{SERIES_SLUG}_3min"

_OLD_SHOT_MAP: dict[tuple[str, int], dict] = {}
for _ep in base_mod.EPISODES:
    for _sh in _ep["shots"]:
        _OLD_SHOT_MAP[(_ep["slug"], _sh["idx"])] = _sh


def _pick(src_ep: str, src_idx: int, new_idx: int, *, line: str | None = None, speaker: str | None = None, length: int | None = None, prompt: str | None = None) -> dict:
    orig = dict(_OLD_SHOT_MAP[(src_ep, src_idx)])
    orig["src_ep"] = src_ep
    orig["src_idx"] = src_idx
    orig["idx"] = new_idx
    if speaker is not None:
        orig["speaker"] = speaker
    if line is not None:
        orig["line"] = line
    if length is not None:
        orig["length"] = length
    if prompt is not None:
        orig["prompt"] = prompt
    return orig


EPISODES = [
    {
        "num": 1,
        "slug": "ep01",
        "title": "第1集：金婚前夜逼离婚，连夜把老伴行李拎出门",
        "story_text": "金婚前七天，周建国冷脸把离婚协议拍在带鱼饭桌上逼老伴签字，女儿连夜怒斥，老周忍痛把行李推出门外，老伴默默给带鱼盖碗罩离开，门关上后老周滑坐痛哭并在阳台干咽止痛药露医院红章。",
        "shots": [
            _pick("ep01", 1, 1),
            _pick("ep01", 2, 2),
            _pick("ep01", 3, 3),
            _pick("ep01", 4, 4),
            _pick("ep01", 6, 5),
            _pick("ep02", 1, 6),
            _pick("ep02", 2, 7),
            _pick("ep02", 4, 8),
            _pick("ep02", 5, 9),
            _pick("ep02", 6, 10),
            _pick("ep01", 8, 11),
        ],
    },
    {
        "num": 2,
        "slug": "ep02",
        "title": "第2集：楼道滑出确诊单，民政局门外撕开真相",
        "story_text": "夜色楼道里林秀兰从包里老周旧夹克摸出肿瘤科挂号单，次日民政局门口当众亮出胰腺癌晚期确诊单和放弃抢救公证书，周敏崩溃痛哭，老周抢单时剧痛踉跄，送医后仍在走廊嘴硬劝签字。",
        "shots": [
            _pick("ep02", 7, 1),
            _pick("ep02", 8, 2),
            _pick("ep03", 1, 3),
            _pick("ep03", 2, 4),
            _pick("ep03", 3, 5),
            _pick("ep03", 4, 6),
            _pick("ep03", 5, 7),
            _pick("ep03", 6, 8),
            _pick("ep03", 7, 9),
            _pick("ep03", 8, 10),
            _pick("ep04", 1, 11),
        ],
    },
    {
        "num": 3,
        "slug": "ep03",
        "title": "第3集：医院旧铁盒曝光，迟到四十九年的金婚照",
        "story_text": "医院走廊陈医生捧出老周藏了三个月的旧铁盒说出秘密，林秀兰当众撕碎离婚协议；金婚当天午后暖金老照相馆里，白发老两口戴上头纱深情告白，拍下迟到四十九年的红底婚纱照。",
        "shots": [
            _pick("ep04", 2, 1),
            _pick("ep04", 4, 2),
            _pick(
                "ep04", 6, 3,
                line="妈你看铁盒里这本子……爸一页一页写的全是你忌口吃什么，还有偷偷约好的金婚照收据……",
                prompt=(
                    "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n\n"
                    f"integrated_multimodal_description: [Shot 1] {base_mod.SCENE_HOSPITAL_CORRIDOR}, live-action heart-wrenching close two-shot on the waiting bench. "
                    "Seated shoulder-to-shoulder on the bench with the open vintage metal keepsake tin on Lin Xiulan's lap, 42-year-old Zhou Min (S1) in her warm beige trench coat holds the open worn handwritten notebook with shaking hands and weeps openly leaning toward her mother's shoulder. "
                    f"Speaking in a {base_mod.VOICE_ZHOU_MIN}, openly crying, voice trembling deeply with heartbreaking love, (S1) says: <d>[Chinese] 妈你看铁盒里这本子……爸一页一页写的全是你忌口吃什么，还有偷偷约好的金婚照收据……</d> "
                    "Beside her on the right, 70-year-old Lin Xiulan (S2, strictly silent) presses the tied vintage movie tickets tightly against her heart with overflowing tears.\n"
                    "overall_soundscape: Quiet hospital corridor acoustics, soft paper page rustle and genuine emotional sobbing.\n"
                    "non_diegetic_music: Heart-melting soaring strings and warm piano melody beneath the clear Mandarin dialogue."
                ),
            ),
            _pick("ep04", 7, 4),
            _pick("ep04", 8, 5),
            _pick("ep05", 1, 6),
            _pick("ep05", 2, 7),
            _pick("ep05", 4, 8),
            _pick("ep05", 5, 9),
            _pick("ep05", 6, 10),
            _pick("ep05", 7, 11),
            _pick("ep05", 8, 12),
        ],
    },
]


def stage_3min_to_pod():
    """准备 3 集 × 10 镜 = 30 镜精选关键帧并同步线上演播台（自动清理旧 5 集草稿，0 GPU 消耗）。"""
    kube, pod = base_mod._kube_pod()
    assets_dir = LOCAL_SERIES_DIR / "assets"
    cut_root = LOCAL_SERIES_DIR / "_cut3min"

    mkdir_cmds = [f"mkdir -p {POD_WORK}", f"mkdir -p /data/filmkit/films/{SERIES_SLUG}/assets"]
    for ep in EPISODES:
        ep_kf_dir = cut_root / ep["slug"] / "keyframes"
        ep_kf_dir.mkdir(parents=True, exist_ok=True)
        mkdir_cmds.append(f"mkdir -p /data/filmkit/films/{SERIES_SLUG}_3m_{ep['slug']}/keyframes /data/filmkit/films/{SERIES_SLUG}_3m_{ep['slug']}/clips_h3")
        for s in ep["shots"]:
            src = LOCAL_SERIES_DIR / s["src_ep"] / "keyframes" / f"shot_{s['src_idx']:02d}.jpg"
            assert src.is_file() and src.stat().st_size > 20_000, f"Missing source kf: {src}"
            shutil.copy2(src, ep_kf_dir / f"shot_{s['idx']:02d}.jpg")

    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "sh", "-c", " && ".join(mkdir_cmds)], check=True)
    for ch in CHARACTERS_SPEC:
        subprocess.run(
            ["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(assets_dir / ch["asset"]), f"memento/{pod}:/data/filmkit/films/{SERIES_SLUG}/assets/{ch['asset']}"],
            check=True,
        )
    for ep in EPISODES:
        slug = ep["slug"]
        for s in ep["shots"]:
            src = cut_root / slug / "keyframes" / f"shot_{s['idx']:02d}.jpg"
            dst = f"/data/filmkit/films/{SERIES_SLUG}_3m_{slug}/keyframes/shot_{s['idx']:02d}.jpg"
            subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(src), f"memento/{pod}:{dst}"], check=True)
    print(f"[stage-3min] 4 张角色定妆照 + {sum(len(e['shots']) for e in EPISODES)} 张精选首帧关键帧已全部上传到 k3s-nas 演播台", flush=True)

    seed_payload = {
        "series_name": SERIES_NAME,
        "series_slug": SERIES_SLUG,
        "characters": CHARACTERS_SPEC,
        "episodes": [
            {
                "num": ep["num"],
                "slug": ep["slug"],
                "title": ep["title"],
                "story_text": ep["story_text"],
                "shots": [
                    {
                        "idx": s["idx"],
                        "speaker": s["speaker"],
                        "cast": s["cast"],
                        "line": s["line"],
                        "duration": round(s["length"] / 24.0, 2),
                        "prompt": s["prompt"],
                    }
                    for s in ep["shots"]
                ],
            }
            for ep in EPISODES
        ],
    }
    Path("/tmp/gold3m_seed.json").write_text(json.dumps(seed_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold3m_seed.json", f"memento/{pod}:{POD_WORK}/seed.json"], check=True)

    init_py = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore

data = json.loads(Path('{POD_WORK}/seed.json').read_text(encoding='utf-8'))
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
projs = s.list_projects()
proj = next((p for p in projs if p['slug'] == data['series_slug']), None)
if not proj:
    proj = s.create_project(
        name=data['series_name'],
        slug=data['series_slug'],
        style='Contemporary realistic mainland Chinese family drama, natural story-driven lighting, authentic aged skin texture, 85mm cinema lens',
        aspect='vertical',
        default_engine='h3',
        preset='live_action_drama',
    )
pid = proj['id']

# 删除旧版 ep04 / ep05 草稿剧集，保持演播台干净为 3 集精剪版（总长 3 分钟）
for old_ep in s.list_episodes(pid):
    if old_ep['slug'] in ('ep04', 'ep05'):
        s.delete_episode(old_ep['id'])

existing_chars = {{c['name']: c for c in s.list_characters(pid)}}
for ch in data['characters']:
    ref_rel = f"films/{{data['series_slug']}}/assets/{{ch['asset']}}"
    if ch['name'] in existing_chars:
        s.update_character(existing_chars[ch['name']]['id'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)
    else:
        s.create_character(pid, name=ch['name'], role=ch['role'], look=ch['look'], voice=ch['voice'], reference_path=ref_rel)

existing_eps = {{e['slug']: e for e in s.list_episodes(pid)}}
ep_ids = {{}}
for ep in data['episodes']:
    slug = ep['slug']
    if slug in existing_eps:
        eid = existing_eps[slug]['id']
        s.update_episode(eid, title=ep['title'], story_text=ep['story_text'], subtitle_preset='cinema_sub', export_profile='clean_film')
    else:
        e = s.create_episode(pid, title=ep['title'], slug=slug, aspect='vertical', engine='h3', subtitle_preset='cinema_sub', story_text=ep['story_text'], export_profile='clean_film')
        eid = e['id']
    ep_ids[slug] = eid
    shots_in = [
        {{
            'shot_type': 'comfy',
            'duration': sh['duration'],
            'motion': 'none',
            'cast': sh['cast'],
            'dialogue': f"{{sh['speaker']}}：{{sh['line']}}",
            'subtitle': sh['line'],
            'prompt': sh['prompt'],
        }}
        for sh in ep['shots']
    ]
    created_shots = s.replace_episode_shots(eid, shots_in)
    for sh in created_shots:
        idx = sh['sort_order']
        s.add_shot_candidate(sh['id'], path=f"films/{{data['series_slug']}}_3m_{{slug}}/keyframes/shot_{{idx:02d}}.jpg", kind='image', source='gemini_golden_3min_kf')

s.close()
print('GOLD3M_META:' + json.dumps({{'project_id': pid, 'episode_ids': ep_ids}}, ensure_ascii=False))
"""
    out = subprocess.check_output(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", init_py], text=True)
    meta = None
    for line in out.splitlines():
        if line.startswith("GOLD3M_META:"):
            meta = json.loads(line.split("GOLD3M_META:", 1)[1])
            break
    if not meta:
        raise RuntimeError(f"初始化 3 分钟演播台项目失败: {out}")
    META_FILE.parent.mkdir(parents=True, exist_ok=True)
    META_FILE.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    total_sec = sum(s["length"] for ep in EPISODES for s in ep["shots"]) / 24.0
    total_shots = sum(len(ep["shots"]) for ep in EPISODES)
    print(f"[stage-3min] 线上演播台已同步 3 集 {total_shots} 镜（预计总长 {total_sec:.1f}s ≈ {int(total_sec//60)}分{int(total_sec%60):02d}秒）: {meta}", flush=True)
    return meta


def boot_colab_and_launch_daemon(with_upscale: bool = False):
    cmd = compute.resolve_colab_mcp_cmd("")
    mcp = compute.McpStdioClient(cmd, on_log=lambda m: print(m, flush=True))
    mcp.start(timeout=25.0)
    try:
        conn = compute._extract_mcp_text(mcp.call_tool("open_colab_browser_connection", {}, timeout=120.0))
        if "true" not in conn.lower():
            raise RuntimeError(f"Colab browser connect failed: {conn}")
        cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []

        def run_cell(idx: int, code: str, marker: str, timeout: float):
            nonlocal cells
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
                raw_txt = compute._extract_mcp_text(r)
                raise RuntimeError(f"Marker {marker} missing.\nSTDOUT:\n{out[-800:]}\nRAW:\n{raw_txt[-800:]}")
            return parsed

        env_banner = (
            "# ==================================================================\n"
            "# 【FILMKIT 当前绑定标签页】请只把本标签页右上角切换为 A100 (80GB/40GB) 或 G4 (96GB)！\n"
            "# 注意：不要选 T4/L4；若不小心切错，直接在本页再切一次 A100 即可，脚本会自动继续等，不会崩溃。\n"
            "# ==================================================================\n"
        )
        min_vram_gb = float(os.environ.get("FILMKIT_MIN_VRAM_GB", "38.0"))
        env_code = env_banner + base_mod._build_env_check_code()

        def wait_for_target_gpu() -> dict:
            cur = run_cell(0, env_code, "FILMKIT_ENV:", 180.0)
            print(f"[colab] ENV: {cur}", flush=True)
            deadline = time.time() + 900.0
            while not (cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= min_vram_gb):
                if time.time() > deadline:
                    raise RuntimeError(f"AWAITING_GPU_TIMEOUT: 请在 Colab 切换为 >= {min_vram_gb:.0f}GB GPU (A100/G4) 后重试。")
                if cur.get("has_gpu"):
                    print(
                        f"[colab] AWAITING_BIG_GPU: 检测到 {cur.get('gpu')} ({cur.get('vram_total_gb')}GB < {min_vram_gb:.0f}GB)，"
                        "请在本页继续切换为 A100 (80GB/40GB) 或 G4 (96GB)，每 5 秒自动接管…",
                        flush=True,
                    )
                else:
                    print("[colab] AWAITING_GPU: 当前为 CPU 运行时，请在 Chrome 绑定页切换为 A100 (80GB/40GB) 或 G4 (96GB)，每 5 秒自动接管…", flush=True)
                time.sleep(5.0)
                try:
                    nonlocal cells
                    cells = json.loads(compute._extract_mcp_text(mcp.call_tool("get_cells", {"includeOutputs": False}, timeout=20.0))).get("cells") or []
                    cur = run_cell(0, env_code, "FILMKIT_ENV:", 90.0)
                    if cur.get("has_gpu") and float(cur.get("vram_total_gb") or 0.0) >= min_vram_gb:
                        print(f"[colab] GPU_DETECTED: {cur}", flush=True)
                except Exception as exc:
                    print(f"[colab] WAIT_GPU_RETRY: {exc}", flush=True)
                    cur = {"has_gpu": False, "vram_total_gb": 0.0}
            return cur

        env = wait_for_target_gpu()

        extra_torch_fix = ""
        if not env.get("cuda_ok"):
            extra_torch_fix = "import subprocess\nsubprocess.run('pip install -q --upgrade torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128', shell=True, check=True)\n"

        bundles = ["h3", "h3_ref2va", "seedvr2_fp16"] if with_upscale else ["h3", "h3_ref2va"]
        # Blackwell cu130 / PyPI sageattention v1 缺少 v2.2 per_channel_fp8 符号，直接使用 PyTorch 2.14 原生 Flash/SDPA + 20 步 + 双路并发
        setup_code = compute._build_setup_code(bundles, use_gdrive_cache=False, with_indextts=False, enable_h3_safe_sage=False)
        setup_info = None
        for attempt in range(3):
            print(f"[colab] Setup ComfyUI + {bundles} (Blackwell native SDPA + 20-step dual-worker) [try {attempt+1}/3]...", flush=True)
            try:
                setup_info = run_cell(1, extra_torch_fix + setup_code, "FILMKIT_SETUP:", 1500.0)
                break
            except Exception as exc:
                print(f"[colab] SETUP_RETRY ({attempt+1}/3): {exc}", flush=True)
                if attempt == 2:
                    raise
                time.sleep(5.0)
                env = wait_for_target_gpu()
        print(f"[colab] SETUP DONE: models={len(setup_info.get('models', []))}, patches={setup_info.get('patches_applied')}, elapsed={setup_info.get('elapsed_s')}s", flush=True)

        enable_dual = bool(float(env.get("vram_total_gb") or 0) >= 75.0)
        token = secrets.token_urlsafe(24)
        ready = run_cell(2, base_mod._build_dual_launch_code(token, enable_dual), "FILMKIT_READY:", 240.0)
        ready["control_token"] = token
        ready["with_upscale"] = with_upscale
        SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[colab] READY: urls={ready['comfy_urls']} gpu={ready['gpu']} vram={ready['vram_total_gb']}GB dual={ready['dual_workers']}", flush=True)
    finally:
        mcp.close()

    launch_pod_daemon_from_session(ready)


def launch_pod_daemon_from_session(ready: dict):
    SESSION_FILE.write_text(json.dumps(ready, ensure_ascii=False, indent=2), encoding="utf-8")
    kube, pod = base_mod._kube_pod()
    manifest = {
        "series_slug": f"{SERIES_SLUG}_3m",
        "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in EPISODES],
    }
    Path("/tmp/gold3m_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold3m_manifest.json", f"memento/{pod}:{POD_WORK}/manifest.json"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(SESSION_FILE), f"memento/{pod}:{POD_WORK}/session.json"], check=True)

    daemon_code = r'''
import concurrent.futures, json, os, queue, sys, threading, time, urllib.request
from pathlib import Path
sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

WORK = Path("/data/filmkit/films/_batch_golden_anniversary_divorce_3min")
MANIFEST = json.loads((WORK / "manifest.json").read_text(encoding="utf-8"))
SESSION = json.loads((WORK / "session.json").read_text(encoding="utf-8"))
SERIES_PREFIX = MANIFEST["series_slug"]
COMFY_URLS = SESSION["comfy_urls"]
CONTROL_URL = SESSION["control_url"]
CONTROL_TOKEN = SESSION["control_token"]
WITH_UPSCALE = bool(SESSION.get("with_upscale", False))
ANCHOR_DIR = WORK / "voice_anchors"
ANCHOR_DIR.mkdir(parents=True, exist_ok=True)

def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def shutdown_colab():
    # 停 Colab 计费统一走 filmkit.serve.colab_release：发停机后核实机器真的释放，没停掉会大声报错
    from filmkit.serve.colab_release import release_colab
    return release_colab(CONTROL_URL, CONTROL_TOKEN, log=log)

def upload_unique(host: str, src: Path, unique_name: str) -> str:
    stage = Path("/tmp/gold3m_unique_uploads")
    stage.mkdir(parents=True, exist_ok=True)
    dst = stage / unique_name
    if not dst.exists() or dst.stat().st_size != src.stat().st_size:
        dst.write_bytes(src.read_bytes())
    c = ComfyClient(host, timeout=180)
    for attempt in range(3):
        try:
            up = c.upload(dst)
            return up["name"] if isinstance(up, dict) else str(up)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3)
    raise RuntimeError(f"upload failed: {unique_name}")

def main():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    t_all = time.time()
    try:
        workers = []
        for wi, host in enumerate(COMFY_URLS):
            for attempt in range(40):
                try:
                    c = ComfyClient(host, timeout=150)
                    c.system_stats()
                    m_fl, _ = graphs.resolve_all(c, {"engine": "h3", "upscale_model": "7b_fp16"}, with_upscale=WITH_UPSCALE)
                    ref2va_unet = graphs.resolve_ref2va_model(c)
                    m_ref = None
                    if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                        m_ref, _ = graphs.resolve_all(
                            c,
                            {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "upscale_model": "7b_fp16"},
                            with_upscale=False,
                        )
                    has_sage = False
                    workers.append({
                        "wi": wi, "tag": f"W{wi+1}", "host": host, "client": c,
                        "models_fl": m_fl, "models_ref": m_ref, "has_sage": has_sage,
                    })
                    log(f"[W{wi+1}] READY {host} | sage={has_sage} | ref2va={bool(m_ref)}")
                    break
                except Exception as e:
                    log(f"[W{wi+1}] WAIT_TUNNEL ({attempt+1}/40): {e}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {wi+1} tunnel timeout")

        ep_items = {}
        all_shots = []
        for ep in MANIFEST["episodes"]:
            slug = ep["slug"]
            ep_dir = Path(f"/data/filmkit/films/{SERIES_PREFIX}_{slug}")
            (ep_dir / "clips_h3").mkdir(parents=True, exist_ok=True)
            lst = []
            for s in ep["shots"]:
                item = {
                    "slug": slug, "idx": s["idx"], "speaker": s["speaker"],
                    "length": s["length"], "seed": s["seed"], "prompt": s["prompt"],
                    "kf": ep_dir / "keyframes" / f"shot_{s['idx']:02d}.jpg",
                    "raw": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_h3_raw.mp4",
                    "sr": ep_dir / "clips_h3" / f"shot_{s['idx']:02d}_1080p_seedvr2.mp4",
                }
                lst.append(item)
                all_shots.append(item)
            ep_items[slug] = lst

        total = len(all_shots)
        done_set = set()
        for it in all_shots:
            if it["raw"].is_file() and it["raw"].stat().st_size > 200_000 and vid.mp4_valid(it["raw"], ff, fp):
                done_set.add((it["slug"], it["idx"]))
        done_h3 = [len(done_set)]
        ep_h3_counts = {slug: sum(1 for x in lst if (x["slug"], x["idx"]) in done_set) for slug, lst in ep_items.items()}
        log(f"=== 3-MIN STAGE 1 (TIER A DUAL-H3 + TIER B SAFE-SAGE 20-STEP): {done_h3[0]}/{total} done, {total - done_h3[0]} remaining across {len(workers)} workers ===")

        anchor_lock = threading.Lock()
        anchors: dict[str, Path] = {}
        for spk_wav in ANCHOR_DIR.glob("*.wav"):
            if spk_wav.stat().st_size > 16_000:
                anchors[spk_wav.stem] = spk_wav
        uploaded_anchor_cache: dict[tuple[int, str], str] = {}

        def _get_worker_audio_name(w: dict, speaker: str) -> str | None:
            with anchor_lock:
                wav = anchors.get(speaker)
            if not wav or not wav.is_file() or not w["models_ref"]:
                return None
            ck = (w["wi"], speaker)
            with anchor_lock:
                if ck in uploaded_anchor_cache:
                    return uploaded_anchor_cache[ck]
            nm = upload_unique(w["host"], wav, f"gold3m_anchor_{w['tag']}_{speaker}.wav")
            with anchor_lock:
                uploaded_anchor_cache[ck] = nm
            return nm

        def _maybe_save_anchor(speaker: str, mp4_path: Path):
            if not speaker:
                return
            with anchor_lock:
                if speaker in anchors:
                    return
            dst = ANCHOR_DIR / f"{speaker}.wav"
            try:
                res = vid.extract_voice_anchor(ff, mp4_path, dst)
                if res and res.is_file():
                    with anchor_lock:
                        anchors[speaker] = res
                    log(f"[VOICE_ANCHOR] LOCKED {speaker} -> {res.name} ({res.stat().st_size//1024} KB)")
            except Exception as e:
                log(f"[VOICE_ANCHOR] skip {speaker}: {e}")

        def _run_one_h3(w: dict, it: dict):
            key = (it["slug"], it["idx"])
            if key in done_set:
                return
            kf_name = upload_unique(w["host"], it["kf"], f"gold3m_{w['tag']}_{it['slug']}_kf_{it['idx']:02d}.jpg")
            au_name = _get_worker_audio_name(w, it["speaker"])
            prompt_txt = it["prompt"]
            cfg_h3 = {
                "width": 576, "height": 1024, "fps": 24, "steps": 20,
                "sampler": "res_multistep", "scheduler": "simple",
                "h3_safe_sage_attention": w["has_sage"],
            }
            if au_name and w["models_ref"]:
                if "<Audio 1>" not in prompt_txt:
                    prompt_txt = prompt_txt.replace(
                        "<Picture 1> (from [Shot 1]) is fully referenced.",
                        "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                    )
                g = graphs.h3_reference_graph(
                    cfg_h3, w["models_ref"], prompt_txt, it["seed"], it["length"],
                    [], f"gold3m_{w['tag']}_{it['slug']}_s{it['idx']:02d}_ref",
                    ref_audio_names=[au_name], first_frame=kf_name,
                )
                mode_tag = "ref2va+20s"
            else:
                g = graphs.h3_graph(
                    cfg_h3, w["models_fl"], prompt_txt, it["seed"], it["length"],
                    f"gold3m_{w['tag']}_{it['slug']}_s{it['idx']:02d}_fl", first_frame=kf_name,
                )
                mode_tag = "fl2va+20s"
            if w["has_sage"]:
                mode_tag += "+sage"

            t0 = time.time()
            pid = w["client"].submit(g)
            log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] SUBMITTED ({mode_tag}, {it['length']}f) pid={pid}")
            entry = w["client"].wait(pid, timeout=1800)
            outs = w["client"].outputs(entry, kinds=("videos", "gifs", "images"))
            if not outs:
                raise RuntimeError("no video output")
            w["client"].download(outs[0], it["raw"])
            if not vid.mp4_valid(it["raw"], ff, fp):
                raise RuntimeError("invalid mp4")
            _maybe_save_anchor(it["speaker"], it["raw"])
            with anchor_lock:
                done_set.add(key)
                done_h3[0] += 1
                cnt = done_h3[0]
                ep_h3_counts[it["slug"]] += 1
                ep_c = ep_h3_counts[it["slug"]]
            log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] DONE {it['raw'].stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{cnt}/{total}]")
            if ep_c == len(ep_items[it["slug"]]):
                log(f"=== EPISODE_H3_READY: {it['slug'].upper()} ===")
                (WORK / f"READY_H3_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")

        # 声纹预热：W1 跑 ep01 s01 (周建国) + W2 跑 ep01 s02 (林秀兰) 双路并行 ~40s
        if len(workers) >= 2:
            warm_pairs = []
            if ("ep01", 1) not in done_set:
                warm_pairs.append((workers[0], ep_items["ep01"][0]))
            if ("ep01", 2) not in done_set:
                warm_pairs.append((workers[1], ep_items["ep01"][1]))
            if warm_pairs:
                log(f"=== VOICE ANCHOR WARMUP ({len(warm_pairs)} parallel shots) ===")
                w2_oom_warm = False
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(warm_pairs)) as ex:
                    def _warm_run(w_arg, it_arg):
                        if w_arg["wi"] > 0:
                            time.sleep(10)
                        return _run_one_h3(w_arg, it_arg)
                    futs = {ex.submit(_warm_run, w, it): (w, it) for w, it in warm_pairs}
                    for fut in concurrent.futures.as_completed(futs):
                        w, it = futs[fut]
                        try:
                            fut.result()
                        except Exception as e:
                            log(f"[WARMUP WARN {w['tag']} {it['slug']} s{it['idx']:02d}]: {e}")
                            if w["wi"] > 0 and ("OutOfMemory" in str(e) or "CUDA" in str(e)):
                                w2_oom_warm = True
                                try:
                                    w["client"].free()
                                except Exception:
                                    pass
                if w2_oom_warm:
                    log("[DUAL_H3] W2 hit CUDA OOM during warmup, falling back to W1 single-worker H3")
                    workers = workers[:1]

        # 把剩余 28 镜按集均衡放入队列（双路并发同时处理不同剧集，保证满载负载均衡）
        shot_q = queue.Queue()
        for ep in MANIFEST["episodes"]:
            for it in ep_items[ep["slug"]]:
                if (it["slug"], it["idx"]) not in done_set:
                    shot_q.put(it)

        w2_off = threading.Event()
        errors = []
        err_lock = threading.Lock()

        def h3_worker(w: dict):
            if w["wi"] > 0:
                time.sleep(4)
            while True:
                if w["wi"] > 0 and w2_off.is_set():
                    return
                try:
                    it = shot_q.get_nowait()
                except queue.Empty:
                    return
                last_err = None
                for retry in range(3):
                    try:
                        run_it = dict(it, seed=int(it["seed"]) + retry * 1000) if retry > 0 else it
                        _run_one_h3(w, run_it)
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[{w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                        if any(k in str(e) for k in ("SafeSageAttention", "per_channel_fp8", "KJNodes")):
                            for _wk in workers:
                                _wk["has_sage"] = False
                            log("[SAGE_FALLBACK] Disabled SafeSageAttention -> retrying with native PyTorch SDPA")
                            continue
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            try:
                                w["client"].free()
                            except Exception:
                                pass
                            if w["wi"] > 0:
                                log("[DUAL_H3] W2 hit CUDA OOM, offloading back to W1")
                                w2_off.set()
                                shot_q.put(it)
                                return
                        time.sleep(5)
                if last_err is not None:
                    with err_lock:
                        errors.append(f"{it['slug']} s{it['idx']:02d}: {last_err}")
                    return

        threads = [threading.Thread(target=h3_worker, args=(w,), daemon=True) for w in workers]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise RuntimeError("; ".join(errors))

        log(f"=== 3-MIN STAGE 1 COMPLETE ({total}/{total}) in {(time.time()-t_all)/60:.1f} min ===")
        if not WITH_UPSCALE:
            log(f"ALL_3_EPISODES_30_SHOTS_H3_DONE in {(time.time()-t_all)/60:.1f} min")
            (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "h3_only", "elapsed_min": round((time.time()-t_all)/60, 2), "finished_at": time.time()}), encoding="utf-8")
            (WORK / "ERROR.marker").unlink(missing_ok=True)
            return

        for w in workers:
            try:
                w["client"].free()
            except Exception:
                pass
        time.sleep(3)
        todo_sr = [it for it in all_shots if not (it["sr"].is_file() and it["sr"].stat().st_size > 1_000_000 and vid.mp4_valid(it["sr"], ff, fp))]
        q_sr = queue.Queue()
        for it in todo_sr:
            q_sr.put(it)
        sr_w2_off = threading.Event()
        sr_done = [total - len(todo_sr)]
        cfg_sr = {"fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True, "color_correction": "lab",
                  "vae_tile_size": 1088, "vae_overlap": 64, "vae_temporal_size": 48 if len(workers) >= 2 else 64, "vae_temporal_overlap": 8, "chunk_overlap": 2}
        cfg_sr_safe = dict(cfg_sr, vae_tile_size=512, vae_overlap=128, vae_temporal_size=32)

        def sr_worker(w: dict):
            if w["wi"] > 0:
                time.sleep(10)
            while True:
                if w["wi"] > 0 and sr_w2_off.is_set():
                    return
                try:
                    it = q_sr.get_nowait()
                except queue.Empty:
                    return
                last_err = None
                for retry in range(3):
                    try:
                        t0 = time.time()
                        up_nm = upload_unique(w["host"], it["raw"], f"gold3m_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}.mp4")
                        g = graphs.seedvr2_graph(cfg_sr if retry == 0 else cfg_sr_safe, w["models_fl"], up_nm, f"gold3m_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}")
                        pid = w["client"].submit(g)
                        entry = w["client"].wait(pid, timeout=2400)
                        outs = w["client"].outputs(entry, kinds=("videos", "gifs", "images"))
                        if not outs:
                            raise RuntimeError("no sr output")
                        w["client"].download(outs[0], it["sr"])
                        if not vid.mp4_valid(it["sr"], ff, fp):
                            raise RuntimeError("invalid sr mp4")
                        with anchor_lock:
                            sr_done[0] += 1
                            cnt = sr_done[0]
                        log(f"[SR {w['tag']} {it['slug']} s{it['idx']:02d}] DONE in {time.time()-t0:.1f}s [{cnt}/{total}]")
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        log(f"[SR {w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                        if "OutOfMemory" in str(e) or "CUDA" in str(e):
                            try:
                                w["client"].free()
                            except Exception:
                                pass
                            if w["wi"] > 0:
                                sr_w2_off.set()
                                q_sr.put(it)
                                return
                        time.sleep(5)
                if last_err is not None:
                    with err_lock:
                        errors.append(f"SR {it['slug']} s{it['idx']:02d}: {last_err}")
                    return

        sr_threads = [threading.Thread(target=sr_worker, args=(w,), daemon=True) for w in workers]
        for t in sr_threads:
            t.start()
        for t in sr_threads:
            t.join()
        if errors:
            raise RuntimeError("; ".join(errors))
        log(f"ALL_3_EPISODES_30_SHOTS_1080P_DONE in {(time.time()-t_all)/60:.1f} min")
        (WORK / "DONE.marker").write_text(json.dumps({"ok": True, "mode": "1080p", "elapsed_min": round((time.time()-t_all)/60, 2), "finished_at": time.time()}), encoding="utf-8")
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
    Path("/tmp/gold3m_pod_daemon.py").write_text(daemon_code, encoding="utf-8")
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/gold3m_pod_daemon.py", f"memento/{pod}:{POD_WORK}/pod_daemon.py"], check=True)
    launch_py = f"""
import subprocess, time
logf = open('{POD_WORK}/daemon.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING GOLDEN_ANNIVERSARY_3MIN DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{POD_WORK}/pod_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_GOLD3M_DAEMON_PID:', p.pid)
time.sleep(6)
print('\\n'.join(open('{POD_WORK}/daemon.log', errors='replace').read().splitlines()[-10:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", launch_py], check=True)


def master_3min(use_1080p: bool = False, target_eps: list[int] | None = None, build_full: bool = True):
    """压制 3 集纯净分集版（每集 ~60s）+ 微信视频号 3 分钟完整微电影版，同步回写线上演播台。"""
    kube, pod = base_mod._kube_pod()
    meta = json.loads(META_FILE.read_text(encoding="utf-8"))
    proj_id = meta["project_id"]
    ep_ids = meta["episode_ids"]

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert vid.has_subtitles_filter(ff), f"ffmpeg missing libass: {ff}"
    w_out, h_out = (1080, 1920) if use_1080p else (576, 1024)
    tag = "1080p" if use_1080p else "nosr"
    clip_suffix = "1080p_seedvr2.mp4" if use_1080p else "h3_raw.mp4"
    min_bytes = 1_000_000 if use_1080p else 200_000
    cut_root = LOCAL_SERIES_DIR / "_cut3min"

    for ep in EPISODES:
        if target_eps and ep["num"] not in target_eps:
            continue
        slug = ep["slug"]
        ep_id = ep_ids[slug]
        local_out = cut_root / slug
        local_clips = local_out / f"clips_{tag}"
        local_clips.mkdir(parents=True, exist_ok=True)
        pod_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_3m_{slug}"

        for s in ep["shots"]:
            idx = s["idx"]
            dst_local = local_clips / f"shot_{idx:02d}_{clip_suffix}"
            if not (dst_local.is_file() and dst_local.stat().st_size > min_bytes):
                src_pod = f"{pod_ep_dir}/clips_h3/shot_{idx:02d}_{clip_suffix}"
                subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", f"memento/{pod}:{src_pod}", str(dst_local)], check=True)

        work = local_out / f"_work_{tag}"
        work.mkdir(parents=True, exist_ok=True)
        segments, durations, sub_entries, sub_pauses = [], [], [], []
        cur_t = 0.0
        for s in ep["shots"]:
            idx = s["idx"]
            src_mp4 = local_clips / f"shot_{idx:02d}_{clip_suffix}"
            seg_name = f"seg_{idx:02d}.mp4"
            seg_path = work / seg_name
            vid.normalize_clip(ff, src_mp4, seg_path, w_out, h_out, 24, crf=16, preset="medium", threads=4)
            dur = vid.probe_duration(seg_path, ff, fp)
            segments.append(seg_name)
            durations.append(dur)
            pauses = detect_speech_pauses(ff, seg_path, noise_db=-30.0, min_dur=0.18)
            sub_pauses.append([cur_t + t for t in pauses])
            sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
            cur_t += dur

        total = sum(durations)
        ass_name = f"{SERIES_SLUG}_3m_{slug}.ass"
        vid.write_ass(
            work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
            title_banner="", split_sentences=True, highlight_keywords=(),
            subtitle_pauses=sub_pauses, strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat.mp4", f"{SERIES_SLUG}_3m_{slug}_h3_{tag}_final.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
            fade_out=0.6, video_fade_out=0.6, total=total, crf=16, preset="medium", threads=4,
            loudnorm=True, target_lufs=-15.0, film_finish=False,
        )
        final_local = local_out / f"{SERIES_SLUG}_3m_{slug}_h3_{tag}_final.mp4"
        shutil.copy2(out_mp4, final_local)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_local.name)
        print(f"MASTER_3MIN_DONE [{slug} {tag}]: {final_local} ({total:.2f}s, {final_local.stat().st_size/1024/1024:.2f} MB)", flush=True)

        # 上传成片到线上演播台规范路径 films/<proj_slug>_<ep_slug>/<proj_slug>_<ep_slug>_final.mp4
        studio_ep_dir = f"/data/filmkit/films/{SERIES_SLUG}_{slug}"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_ep_dir], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_local), f"memento/{pod}:{studio_ep_dir}/{SERIES_SLUG}_{slug}_final.mp4"], check=True)
        src_tag = "comfy_h3+seedvr2:7b_fp16" if use_1080p else "comfy_h3:576p_nosr_20s"
        sync_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
for sh in s.list_shots('{ep_id}'):
    idx = sh['sort_order']
    s.add_shot_candidate(sh['id'], path=f'films/{SERIES_SLUG}_3m_{slug}/clips_h3/shot_{{idx:02d}}_{clip_suffix}', kind='clip', source='{src_tag}')
s.close()
print('STUDIO_SYNCED_3M_{slug.upper()}: {len(ep["shots"])}')
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_py], check=True)

    if build_full and not target_eps:
        work = cut_root / f"_full_movie_{tag}"
        work.mkdir(parents=True, exist_ok=True)
        segments, durations, sub_entries, sub_pauses = [], [], [], []
        cur_t = 0.0
        g_idx = 0
        for ep in EPISODES:
            slug = ep["slug"]
            for s in ep["shots"]:
                g_idx += 1
                idx = s["idx"]
                pre_seg = cut_root / slug / f"_work_{tag}" / f"seg_{idx:02d}.mp4"
                seg_name = f"m_{g_idx:02d}_{slug}_s{idx:02d}.mp4"
                shutil.copy2(pre_seg, work / seg_name)
                dur = vid.probe_duration(work / seg_name, ff, fp)
                segments.append(seg_name)
                durations.append(dur)
                pauses = detect_speech_pauses(ff, work / seg_name, noise_db=-30.0, min_dur=0.18)
                sub_pauses.append([cur_t + t for t in pauses])
                sub_entries.append((cur_t + 0.14, max(cur_t + 1.0, cur_t + dur - 0.14), s["line"]))
                cur_t += dur
        total = sum(durations)
        ass_name = f"{SERIES_SLUG}_3min_full_{tag}.ass"
        vid.write_ass(
            work / ass_name, sub_entries, width=w_out, height=h_out, preset="cinema_sub",
            title_banner="", split_sentences=True, highlight_keywords=(),
            subtitle_pauses=sub_pauses, strip_speaker=True,
        )
        vid.concat_video(ff, work, segments, "_cat_full.mp4")
        native_audio = vid.concat_audio(ff, work, segments, durations, "_cat_full_audio.m4a", fp)
        out_mp4 = vid.finalize(
            ff, work, "_cat_full.mp4", f"{SERIES_SLUG}_3min_full_{tag}.mp4",
            subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio, native_volume=1.0,
            fade_out=0.6, video_fade_out=0.6, total=total, crf=17, preset="medium", threads=4,
            loudnorm=True, target_lufs=-15.0, film_finish=False,
        )
        final_full = LOCAL_SERIES_DIR / f"{SERIES_SLUG}_3min_full_{tag}.mp4"
        shutil.copy2(out_mp4, final_full)
        shutil.copy2(out_mp4, ARTIFACT_DIR / final_full.name)
        print(f"FULL_3MIN_MOVIE_DONE [{tag}]: {final_full} ({total:.2f}s, {final_full.stat().st_size/1024/1024:.2f} MB)", flush=True)

        studio_full_dir = f"/data/filmkit/films/{SERIES_SLUG}_full_movie"
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", studio_full_dir], check=True)
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", str(final_full), f"memento/{pod}:{studio_full_dir}/{SERIES_SLUG}_full_movie_final.mp4"], check=True)
        sync_full_py = f"""
import sys
from pathlib import Path
sys.path.insert(0, '/app')
from filmkit.serve.studio_store import StudioStore
s = StudioStore(Path('/data/filmkit/.filmkit_serve/studio.db'))
eps = s.list_episodes('{proj_id}')
ep = next((e for e in eps if e['slug'] == 'full_movie'), None)
if not ep:
    ep = s.create_episode('{proj_id}', title='3分半完整微电影版（无分集 · 视频号纯净版）', slug='full_movie', aspect='vertical', engine='external', subtitle_preset='cinema_sub', export_profile='clean_film')
else:
    s.update_episode(ep['id'], title='3分半完整微电影版（无分集 · 视频号纯净版）', export_profile='clean_film')
if not s.list_shots(ep['id']):
    s.replace_episode_shots(ep['id'], [{{'shot_type': 'clip', 'duration': {total:.1f}, 'motion': 'none', 'cast': ['周建国','林秀兰','周敏','陈志远'], 'dialogue': '3分半完整微电影母版（{tag}）', 'subtitle': '', 'prompt': 'Full 3.5-minute clean micro-film ({tag})'}}])
sh = s.list_shots(ep['id'])[0]
s.add_shot_candidate(sh['id'], path='films/{SERIES_SLUG}_full_movie/{SERIES_SLUG}_full_movie_final.mp4', kind='clip', source='full_movie_3min_{tag}')
s.close()
print('STUDIO_SYNCED_3MIN_FULL_MOVIE:', ep['id'])
"""
        subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", sync_full_py], check=True)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "stage"
    if mode == "stage":
        stage_3min_to_pod()
    elif mode == "render_h3":
        boot_colab_and_launch_daemon(with_upscale=False)
    elif mode == "render_1080p":
        boot_colab_and_launch_daemon(with_upscale=True)
    elif mode == "attach_1080p":
        raw_arg = sys.argv[2].strip()
        if raw_arg.startswith("FILMKIT_READY:"):
            raw_arg = raw_arg.split("FILMKIT_READY:", 1)[1].strip()
        ready = json.loads(raw_arg)
        ready["with_upscale"] = True
        launch_pod_daemon_from_session(ready)
    elif mode == "master_h3":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_3min(use_1080p=False, target_eps=eps, build_full=(eps is None))
    elif mode == "master_1080p":
        eps = [int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else None
        master_3min(use_1080p=True, target_eps=eps, build_full=(eps is None))
    else:
        raise SystemExit(f"Unknown mode: {mode}")


if __name__ == "__main__":
    main()
