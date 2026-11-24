#!/usr/bin/env python3
"""将《周日下午三点的未读语音》（33 镜 H3 + 1080P 超分）无缝顺延挂接到当前正在运行的 G4 96GB 会话上：
1) 从 k3s-nas 读取当前存活的 G4 session.json（不重启 Colab，不重下 75GB 模型）。
2) 上传两部剧串联守护脚本 `pod_chain_daemon.py`：
   - Job 1: 断点续跑《离婚协议签在金婚前夜》剩余 H3 + 34 镜 1080P 超分 -> 落盘 DONE.marker（不停表！）
   - Job 2: 释放显存后无缝开跑《周日下午三点的未读语音》33 镜 H3 + 33 镜 1080P 超分 -> 落盘 DONE.marker
   - finally: 两部全完后再统一 POST /shutdown (`runtime.unassign()`) 停表释放 G4！
3) 切换旧守护进程时严格使用 SIGKILL (kill -9) 避免触发旧进程 `finally: shutdown_colab()` 误关 G4。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import render_golden_anniversary_ep01_to_05 as base_mod
from scripts import render_golden_anniversary_3min as gold3m
from scripts import render_sunday_3pm_voice_3min as sun3m

CHAIN_WORK = "/data/filmkit/films/_batch_chain_gold_and_sunday"

CHAIN_DAEMON_CODE = r'''
import concurrent.futures, json, os, queue, sys, threading, time, urllib.request
from pathlib import Path

sys.path.insert(0, "/app")
from filmkit.comfy import ComfyClient
from filmkit import graphs, video as vid

CHAIN_WORK = Path("/data/filmkit/films/_batch_chain_gold_and_sunday")
CFG = json.loads((CHAIN_WORK / "chain_config.json").read_text(encoding="utf-8"))
SESSION = CFG["session"]
COMFY_URLS = SESSION["comfy_urls"]
CONTROL_URL = SESSION["control_url"]
CONTROL_TOKEN = SESSION["control_token"]

def log(msg: str):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

def shutdown_colab():
    # 停 Colab 计费统一走 filmkit.serve.colab_release：发停机后核实机器真的释放，没停掉会大声报错
    from filmkit.serve.colab_release import release_colab
    return release_colab(CONTROL_URL, CONTROL_TOKEN, cli_session=SESSION.get("cli_session", ""), cli_endpoint=SESSION.get("cli_endpoint", ""), log=log)

def upload_unique(host: str, src: Path, unique_name: str) -> str:
    stage = Path("/tmp/chain_unique_uploads")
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

def run_drama_job(workers: list[dict], job: dict, ff: str, fp: str):
    job_tag = job["tag"]
    work = Path(job["work_dir"])
    work.mkdir(parents=True, exist_ok=True)
    series_prefix = job["series_prefix"]
    episodes = job["episodes"]
    anchor_dir = work / "voice_anchors"
    anchor_dir.mkdir(parents=True, exist_ok=True)
    t_job = time.time()

    ep_items = {}
    all_shots = []
    for ep in episodes:
        slug = ep["slug"]
        ep_dir = Path(f"/data/filmkit/films/{series_prefix}_{slug}")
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
    log(f"=== [{job_tag}] STAGE 1 H3 (20-STEP DUAL): {done_h3[0]}/{total} done, {total - done_h3[0]} remaining across {len(workers)} workers ===")

    anchor_lock = threading.Lock()
    anchors: dict[str, Path] = {}
    for spk_wav in anchor_dir.glob("*.wav"):
        if spk_wav.stat().st_size > 16_000:
            anchors[spk_wav.stem] = spk_wav
    # 若已有完成镜头但缺声纹文件，顺手从已完成的 raw 镜头里补提声纹锚点
    for it in all_shots:
        if (it["slug"], it["idx"]) in done_set and it["speaker"] and it["speaker"] not in anchors:
            dst = anchor_dir / f"{it['speaker']}.wav"
            try:
                res = vid.extract_voice_anchor(ff, it["raw"], dst)
                if res and res.is_file():
                    anchors[it["speaker"]] = res
                    log(f"[{job_tag} VOICE_ANCHOR] RECOVERED {it['speaker']} -> {res.name}")
            except Exception:
                pass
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
        nm = upload_unique(w["host"], wav, f"{job_tag}_anchor_{w['tag']}_{speaker}.wav")
        with anchor_lock:
            uploaded_anchor_cache[ck] = nm
        return nm

    def _maybe_save_anchor(speaker: str, mp4_path: Path):
        if not speaker:
            return
        with anchor_lock:
            if speaker in anchors:
                return
        dst = anchor_dir / f"{speaker}.wav"
        try:
            res = vid.extract_voice_anchor(ff, mp4_path, dst)
            if res and res.is_file():
                with anchor_lock:
                    anchors[speaker] = res
                log(f"[{job_tag} VOICE_ANCHOR] LOCKED {speaker} -> {res.name} ({res.stat().st_size//1024} KB)")
        except Exception as e:
            log(f"[{job_tag} VOICE_ANCHOR] skip {speaker}: {e}")

    def _run_one_h3(w: dict, it: dict):
        key = (it["slug"], it["idx"])
        if key in done_set:
            return
        kf_name = upload_unique(w["host"], it["kf"], f"{job_tag}_{w['tag']}_{it['slug']}_kf_{it['idx']:02d}.jpg")
        au_name = _get_worker_audio_name(w, it["speaker"])
        prompt_txt = it["prompt"]
        cfg_h3 = {
            "width": 576, "height": 1024, "fps": 24, "steps": 20,
            "sampler": "res_multistep", "scheduler": "simple",
            "h3_safe_sage_attention": False,
        }
        if au_name and w["models_ref"]:
            if "<Audio 1>" not in prompt_txt:
                prompt_txt = prompt_txt.replace(
                    "<Picture 1> (from [Shot 1]) is fully referenced.",
                    "<Picture 1> (from [Shot 1]) is fully referenced. The voice timbre of <Audio 1> is strictly matched for (S1).",
                )
            g = graphs.h3_reference_graph(
                cfg_h3, w["models_ref"], prompt_txt, it["seed"], it["length"],
                [], f"{job_tag}_{w['tag']}_{it['slug']}_s{it['idx']:02d}_ref",
                ref_audio_names=[au_name], first_frame=kf_name,
            )
            mode_tag = "ref2va+20s"
        else:
            g = graphs.h3_graph(
                cfg_h3, w["models_fl"], prompt_txt, it["seed"], it["length"],
                f"{job_tag}_{w['tag']}_{it['slug']}_s{it['idx']:02d}_fl", first_frame=kf_name,
            )
            mode_tag = "fl2va+20s"
        t0 = time.time()
        pid = w["client"].submit(g)
        log(f"[{job_tag} {w['tag']} {it['slug']} s{it['idx']:02d}] SUBMITTED ({mode_tag}, {it['length']}f) pid={pid}")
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
        log(f"[{job_tag} {w['tag']} {it['slug']} s{it['idx']:02d}] DONE {it['raw'].stat().st_size/1024/1024:.2f} MB in {time.time()-t0:.1f}s [{cnt}/{total}]")
        if ep_c == len(ep_items[it["slug"]]):
            log(f"=== [{job_tag}] EPISODE_H3_READY: {it['slug'].upper()} ===")
            (work / f"READY_H3_{it['slug']}.marker").write_text(str(time.time()), encoding="utf-8")

    # 若 ep01 s01 & s02 均未跑过，先做双路声纹预热
    if len(workers) >= 2 and ("ep01", 1) not in done_set and ("ep01", 2) not in done_set:
        log(f"=== [{job_tag}] VOICE ANCHOR WARMUP (2 parallel shots) ===")
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            def _wr(w_a, it_a):
                if w_a["wi"] > 0:
                    time.sleep(10)
                return _run_one_h3(w_a, it_a)
            futs = [ex.submit(_wr, workers[0], ep_items["ep01"][0]), ex.submit(_wr, workers[1], ep_items["ep01"][1])]
            for fut in concurrent.futures.as_completed(futs):
                fut.result()

    shot_q = queue.Queue()
    for ep in episodes:
        for it in ep_items[ep["slug"]]:
            if (it["slug"], it["idx"]) not in done_set:
                shot_q.put(it)

    w2_off = threading.Event()
    errors, err_lock = [], threading.Lock()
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
                    log(f"[{job_tag} {w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
                    if "OutOfMemory" in str(e) or "CUDA" in str(e):
                        try:
                            w["client"].free()
                        except Exception:
                            pass
                        if w["wi"] > 0:
                            w2_off.set()
                            shot_q.put(it)
                            return
                    time.sleep(5)
            if last_err is not None:
                with err_lock:
                    errors.append(f"{job_tag} {it['slug']} s{it['idx']:02d}: {last_err}")
                return

    threads = [threading.Thread(target=h3_worker, args=(w,), daemon=True) for w in workers]
    for t in threads: t.start()
    for t in threads: t.join()
    if errors:
        raise RuntimeError("; ".join(errors))
    log(f"=== [{job_tag}] STAGE 1 COMPLETE ({total}/{total}) in {(time.time()-t_job)/60:.1f} min ===")

    # Stage 2: SeedVR2 7B FP16 1080P dual-worker upscale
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
    log(f"=== [{job_tag}] STAGE 2 SEEDVR2 1080P: {sr_done[0]}/{total} done, {len(todo_sr)} remaining ===")
    cfg_sr = {
        "fps": 24, "upscale_model": "7b_fp16", "upscale_res": 1080, "keep_native_audio": True,
        "color_correction": "lab", "vae_tile_size": 1088, "vae_overlap": 64,
        "vae_temporal_size": 48 if len(workers) >= 2 else 64, "vae_temporal_overlap": 8, "chunk_overlap": 2,
    }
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
                    up_nm = upload_unique(w["host"], it["raw"], f"{job_tag}_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}.mp4")
                    g = graphs.seedvr2_graph(cfg_sr if retry == 0 else cfg_sr_safe, w["models_fl"], up_nm, f"{job_tag}_sr_{w['tag']}_{it['slug']}_s{it['idx']:02d}")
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
                    log(f"[{job_tag} SR {w['tag']} {it['slug']} s{it['idx']:02d}] DONE in {time.time()-t0:.1f}s [{cnt}/{total}]")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    log(f"[{job_tag} SR {w['tag']} {it['slug']} s{it['idx']:02d}] WARN retry {retry+1}: {e}")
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
                    errors.append(f"{job_tag} SR {it['slug']} s{it['idx']:02d}: {last_err}")
                return

    sr_threads = [threading.Thread(target=sr_worker, args=(w,), daemon=True) for w in workers]
    for t in sr_threads: t.start()
    for t in sr_threads: t.join()
    if errors:
        raise RuntimeError("; ".join(errors))

    for w in workers:
        try:
            w["client"].free()
        except Exception:
            pass
    log(f"=== [{job_tag}] 1080P_COMPLETE ({total}/{total}) in {(time.time()-t_job)/60:.1f} min ===")
    (work / "DONE.marker").write_text(
        json.dumps({"ok": True, "mode": "1080p", "tag": job_tag, "elapsed_min": round((time.time()-t_job)/60, 2), "finished_at": time.time()}),
        encoding="utf-8",
    )
    (work / "ERROR.marker").unlink(missing_ok=True)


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
                    m_fl, _ = graphs.resolve_all(c, {"engine": "h3", "upscale_model": "7b_fp16"}, with_upscale=True)
                    ref2va_unet = graphs.resolve_ref2va_model(c)
                    m_ref = None
                    if ref2va_unet and c.has_node("MiniMaxH3ReferenceToVideo") and c.has_node("MiniMaxH3AddGuide"):
                        m_ref, _ = graphs.resolve_all(
                            c, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_unet, "upscale_model": "7b_fp16"}, with_upscale=False
                        )
                    workers.append({"wi": wi, "tag": f"W{wi+1}", "host": host, "client": c, "models_fl": m_fl, "models_ref": m_ref})
                    log(f"[CHAIN W{wi+1}] READY {host} | ref2va={bool(m_ref)}")
                    break
                except Exception as e:
                    log(f"[CHAIN W{wi+1}] WAIT ({attempt+1}/40): {e}")
                    time.sleep(3)
            else:
                raise RuntimeError(f"Worker {wi+1} tunnel timeout")

        done_tags = set()
        while True:
            cur_cfg = json.loads((CHAIN_WORK / "chain_config.json").read_text(encoding="utf-8"))
            next_job = next((j for j in cur_cfg["jobs"] if j["tag"] not in done_tags), None)
            if not next_job:
                break
            run_drama_job(workers, next_job, ff, fp)
            done_tags.add(next_job["tag"])

        log(f"=== ALL_CHAINED_DRAMAS_1080P_DONE in {(time.time()-t_all)/60:.1f} min ===")
        (CHAIN_WORK / "CHAIN_DONE.marker").write_text(
            json.dumps({"ok": True, "elapsed_min": round((time.time()-t_all)/60, 2), "finished_at": time.time()}),
            encoding="utf-8",
        )
        (CHAIN_WORK / "CHAIN_ERROR.marker").unlink(missing_ok=True)
    except Exception as e:
        log(f"CHAIN_FATAL_ERROR: {e}")
        (CHAIN_WORK / "CHAIN_ERROR.marker").write_text(str(e), encoding="utf-8")
        raise
    finally:
        shutdown_colab()

if __name__ == "__main__":
    main()
'''


def main():
    kube, pod = base_mod._kube_pod()
    sess_raw = subprocess.check_output(
        ["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "cat", f"{gold3m.POD_WORK}/session.json"],
        text=True,
    )
    session = json.loads(sess_raw)
    print(f"[chain] Loaded live G4 session: {session['comfy_urls']}", flush=True)

    chain_cfg = {
        "session": session,
        "jobs": [
            {
                "tag": "GOLD3M",
                "series_prefix": f"{gold3m.SERIES_SLUG}_3m",
                "work_dir": gold3m.POD_WORK,
                "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in gold3m.EPISODES],
            },
            {
                "tag": "SUN3M",
                "series_prefix": sun3m.SERIES_SLUG,
                "work_dir": sun3m.POD_WORK,
                "episodes": [{"num": ep["num"], "slug": ep["slug"], "shots": ep["shots"]} for ep in sun3m.EPISODES],
            },
        ],
    }
    Path("/tmp/chain_config.json").write_text(json.dumps(chain_cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    Path("/tmp/pod_chain_daemon.py").write_text(CHAIN_DAEMON_CODE, encoding="utf-8")

    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "mkdir", "-p", CHAIN_WORK], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/chain_config.json", f"memento/{pod}:{CHAIN_WORK}/chain_config.json"], check=True)
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "cp", "/tmp/pod_chain_daemon.py", f"memento/{pod}:{CHAIN_WORK}/pod_chain_daemon.py"], check=True)

    # 关键：使用 SIGKILL (kill -9) 终止旧单剧守护进程，确保绝不触发其 finally: shutdown_colab() 误关 G4！
    swap_py = f"""
import os, signal, subprocess, time
from pathlib import Path

killed = []
for pid_dir in Path('/proc').iterdir():
    if not pid_dir.name.isdigit():
        continue
    pid = int(pid_dir.name)
    if pid == os.getpid():
        continue
    try:
        cmd = (pid_dir / 'cmdline').read_bytes().decode(errors='ignore')
        if '_batch_golden_anniversary_divorce_3min/pod_daemon.py' in cmd or 'pod_chain_daemon.py' in cmd:
            os.kill(pid, signal.SIGKILL)
            killed.append(pid)
    except Exception:
        pass
print('SIGKILL_OLD_DAEMONS:', killed, flush=True)
time.sleep(1.0)
logf = open('{CHAIN_WORK}/chain.log', 'a')
logf.write('\\n[' + time.strftime('%H:%M:%S') + '] === LAUNCHING CHAINED GOLD3M + SUN3M DAEMON ===\\n')
logf.flush()
p = subprocess.Popen(['python3', '-u', '{CHAIN_WORK}/pod_chain_daemon.py'], stdin=subprocess.DEVNULL, stdout=logf, stderr=subprocess.STDOUT, start_new_session=True)
print('STARTED_CHAIN_DAEMON_PID:', p.pid, flush=True)
time.sleep(8)
print('\\n'.join(open('{CHAIN_WORK}/chain.log', errors='replace').read().splitlines()[-15:]))
"""
    subprocess.run(["kubectl", "--kubeconfig", kube, "-n", "memento", "exec", pod, "--", "python3", "-c", swap_py], check=True)


if __name__ == "__main__":
    main()
