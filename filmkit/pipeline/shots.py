"""filmkit pipeline: shots 段(从 make_film.py 拆出,行为不变)。
"""
from .. import graphs
from .. import video as vid
from ..comfy import ComfyClient, ComfyError, ComfyUnreachable
from pathlib import Path
import json
import copy
import time
from .common import log, MIN_BYTES

def ticker(label):
    state = {"last": 0.0}

    def on_tick(elapsed):
        if elapsed - state["last"] >= 30:
            state["last"] = elapsed
            log(f"    {label} 进行中… {int(elapsed)}s")
    return on_tick


def _perturb_seed(graph, delta):
    """重试时把所有 seed 与 noise_seed 输入偏移 delta,绕过 ComfyUI 的 prompt 缓存。

    ComfyUI 对相同 graph(含 seed/noise_seed)会命中缓存秒回上次的结果——H3/LTX-2.5/Wan 2.2
    的采样节点键名多为 noise_seed,必须与 seed 一并扰动,确保真正重新采样。
    """
    import copy
    g = copy.deepcopy(graph)
    for node in g.values():
        inputs = node.get("inputs", {})
        for sk in ("seed", "noise_seed"):
            if isinstance(inputs.get(sk), int):
                inputs[sk] += delta
    return g


def wait_for_backend(client, label, timeout=900, interval=10):
    """后端连不上时等它回来。返回 True=回来了,False=等超时。

    为什么需要:显存爆掉时 ComfyUI 是**整个进程消失**的,客户端只看到连接被拒/超时。
    不等的话,一次抖动会让剩下所有镜在几秒内挨个"失败跳过"(实测 8 镜 16 秒全废),
    而它们本身完全没问题。k8s 上 pod 重启约 20-60 秒,本机手动拉起更久,所以默认等 15 分钟。
    """
    # 按次数循环而不是只看墙钟:两者都有上限才不会在时钟异常或被打桩时失控。
    tries = max(1, int(timeout // interval))
    deadline = time.time() + timeout
    log(f"    ! {label}: 后端连不上,等它回来(最多 {timeout // 60} 分钟)…")
    for i in range(1, tries + 1):
        time.sleep(interval)
        try:
            if client.system_stats():
                log(f"    后端已恢复(约 {i * interval}s),重试本镜")
                return True
        except ComfyError:
            pass
        if i * interval % 60 == 0:
            log(f"    仍在等待… {i * interval}s")
        if time.time() >= deadline:
            break
    log(f"    ! {label}: 等了 {timeout}s 后端仍未恢复")
    return False

def run_graph(client, graph, dest, timeout, label, ffmpeg=None):
    """提交 -> 等 -> 把产物下载到本地 + 校验 mp4 完整。返回落地的文件路径。

    VHS_VideoCombine 流式写 mp4:moov atom 在 ffmpeg 收尾时写,偶发任务已标记完成但
    ffmpeg 没正常 finalize,文件就是「有 mdat、缺 moov」的残片(本地和 ComfyUI 端都残)。
    下载后完整解码校验;残缺就扰动 seed 重新采样(绕过 ComfyUI prompt 缓存),最多重试 2 次。

    另一类失败是**后端整个没了**(显存爆掉时 ComfyUI 是进程级消失):这不是本镜的问题,
    所以等它回来重试同一镜,不消耗上面的残缺预算 —— 不这么做的话一次抖动会让剩下
    所有镜在几秒内挨个"失败跳过"(实测 8 镜 16 秒全废)。
    """
    if ffmpeg is None:
        ffmpeg = vid.find_ffmpeg(None)
    attempt = 0
    reconnects = 0
    while attempt < 3:
        g = graph if attempt == 0 else _perturb_seed(graph, attempt * 1000)
        if attempt:
            time.sleep(2)   # 给上一次 VHS 的 ffmpeg 收尾留点时间
        try:
            prompt_id = client.submit(g)
            entry = client.wait(prompt_id, timeout=timeout,
                                on_tick=ticker(label + (f" 重试{attempt}" if attempt else "")))
            videos = client.outputs(entry, kinds=("videos", "gifs", "images"))
            if not videos:
                raise ComfyError(f"{label} 跑完了但没有产物(SaveVideo 没输出?)")
            for wait_s in (0, 3, 6, 12):
                if wait_s:
                    time.sleep(wait_s)
                client.download(videos[-1], dest)
                if vid.mp4_valid(dest, ffmpeg):
                    return dest
                log(f"    {label}: 产物还没写完({wait_s + 3}s 后再取)…")
        except ComfyUnreachable:
            # 后端崩了/在重启或下载瞬间隧道断连 —— 等它回来重试同一次,不消耗残缺预算
            reconnects += 1
            if reconnects > 3 or not wait_for_backend(client, label):
                raise
            continue
        # 重取多次仍不完整,才认为是真的采样/写出坏了,扰动 seed 重跑
        log(f"    ! {label}: 重取多次产物仍缺 moov,扰动 seed 重跑…")
        attempt += 1
    raise ComfyError(f"{label}: 重跑 3 次产物仍残缺(缺 moov)。")


def is_external_shot(shot):
    """本镜是否走外部素材(Google Flow/Veo clip 或 Nano Banana 静态分镜 image)。"""
    return bool(shot.get("clip") or shot.get("image"))


def resolve_shot_asset(path_str, config_path):
    """解析分镜外部素材路径(优先相对配置文件目录,兼容 serve 临时日志目录回退到 cwd)。"""
    p = Path(path_str)
    if p.is_absolute():
        return p
    base = Path(config_path).resolve().parent
    # Worker 的快照与 configs/ 下的原配置必须使用同一素材基准目录。
    if base.name == "logs" and base.parent.name == ".filmkit_serve" and p.parts[:1] == ("..",):
        return (base.parent.parent / Path(*p.parts[1:])).resolve()
    cfg_rel = (base / p).resolve()
    if cfg_rel.is_file():
        return cfg_rel
    cwd_rel = (Path.cwd() / p).resolve()
    if cwd_rel.is_file():
        return cwd_rel
    if len(p.parts) > 1 and p.parts[0] == "..":
        root_rel = (Path.cwd() / Path(*p.parts[1:])).resolve()
        if root_rel.is_file():
            return root_rel
    return cfg_rel


def prepare_external_shot(cfg, config_path, index, shot, length, dest, ffmpeg, *, dialogue_dur=0.0):
    """准备外部片段或静态分镜图运镜片段,写入 dest。"""
    w, h, fps = int(cfg["width"]), int(cfg["height"]), int(cfg["fps"])
    crf = cfg.get("crf", 18)
    preset = cfg.get("preset", "medium")
    threads = int(cfg.get("encode_threads", 1))

    if shot.get("clip"):
        src = resolve_shot_asset(shot["clip"], config_path)
        log(f"shot{index:02d}: 外部视频接入 ({src.name} -> {w}x{h})…")
        vid.normalize_clip(
            ffmpeg, src, dest, w, h, fps,
            start=shot.get("start"), duration=shot.get("duration"),
            fx=shot.get("fx"), crf=crf, preset=preset, threads=threads,
        )
        return dest

    src = resolve_shot_asset(shot["image"], config_path)
    if shot.get("duration") is not None:
        dur = float(shot["duration"])
    elif "length" in shot:
        dur = float(length) / float(fps)
    else:
        base_dur = float(length) / float(fps)
        dur = max(base_dur, (dialogue_dur + 0.6) if dialogue_dur else 0.0)
    if dialogue_dur and bool(cfg.get("fit_image_to_dialogue", True)):
        dur = max(dur, round(float(dialogue_dur) + 0.55, 2))
    motion = shot.get("motion") or "locked_static"
    log(f"shot{index:02d}: 静态图运镜 ({src.name}, {motion}, {dur:.2f}s -> {w}x{h})…")
    vid.image_to_clip(
        ffmpeg, src, dest, w, h, fps, dur,
        motion=motion, fx=shot.get("fx"), crf=crf, preset=preset, threads=threads,
    )
    return dest


class ShotQCFailed(ComfyError):
    """重抽次数用完仍未通过质检，且 qc_fail_policy=block 时抛出：按「这一镜失败」处理（沿用 ComfyError 的跳镜逻辑），不进成片。"""


def qc_report_path(clip: Path) -> Path:
    clip = Path(clip)
    return clip.with_name(clip.stem + ".qc.json")


def write_qc_report(clip: Path, report: dict, *, attempts: int = 1) -> Path:
    """把该镜最终选用候选的质检结论写到旁边的 <名字>.qc.json，供成片前汇总与演播台展示。"""
    out = qc_report_path(clip)
    data = dict(report)
    data["attempts"] = int(attempts)
    data["qc_failed"] = not bool(report.get("passed", True)) or bool(data.get("review_pending"))
    temp = out.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    temp.replace(out)
    return out


def collect_qc_failures(clips, *, shot=None) -> list[dict]:
    """无报告默认视为未检查。指定必达动作的自生成镜头须保留逐项记录。"""
    from .vlm_qc import review_pending, shot_events, unverified_events

    failed: list[dict] = []
    required = shot_events(shot) if shot and not is_external_shot(shot) else []
    for c in clips:
        rp = qc_report_path(Path(c))
        if not rp.is_file() and not required:
            continue
        try:
            data = json.loads(rp.read_text(encoding="utf-8")) if rp.is_file() else {"review_pending": True, "passed": False}
            if not isinstance(data, dict) or not ({"qc_failed", "passed"} & data.keys()):
                raise ValueError("missing review status")
            checks = [data[k] for k in ("vlm", "asr") if k in data]
            if not all(isinstance(check, dict) for check in checks):
                raise ValueError("malformed review")
        except (OSError, ValueError):
            data = {"review_pending": True, "vlm": {"issues": ["质检报告损坏，待复核"]}}
            checks = []
        pending = review_pending(data) or any(review_pending(check) for check in checks)
        if required and (missing := unverified_events(shot, data.get("vlm") or {})):
            vision = data.get("vlm") or {}
            if vision.get("events_ok") is not False:
                pending = True
                data["vlm"] = {**vision, "issues": ["缺少必达动作核验记录：" + "、".join(missing)]}
        if pending or data.get("qc_failed") or data.get("passed") is False or any(
            check.get("passed") is False or check.get("events_ok") is False for check in checks
        ):
            failed.append({**data, "clip": str(c), "qc_failed": True, "review_pending": pending, "passed": False})
    return failed


def resolve_shot_engine(cfg: dict, shot: dict, models: dict | None = None) -> str:
    """分镜级多引擎路由器（100% 向后兼容整集单一引擎配置）：
    1) 镜头显式声明 `engine`（h3 / ltx25 / wan22）时直接尊重单镜覆写；
    2) 开启 `multi_engine_router: true` 且未显式覆写时：
       - 有对白镜头始终锁定 H3（原生中文普通话音画口型最强）；
       - 纯无对白大动态物理/群演/灾变镜头（`action_physics: true` 且无台词）在云端已装 Wan 2.2 权重时自动路由至 wan22。
    """
    default_eng = str(cfg.get("engine") or "h3").strip().lower()
    explicit = str((shot or {}).get("engine") or "").strip().lower()
    if explicit in ("h3", "ltx25", "wan22"):
        return explicit
    if bool(cfg.get("multi_engine_router")):
        has_dialogue = bool(str((shot or {}).get("dialogue") or (shot or {}).get("line") or "").strip())
        wants_physics = bool((shot or {}).get("action_physics"))
        has_wan = bool(isinstance(models, dict) and (models.get("wan22_high") or models.get("wan_i2v_high") or models.get("wan_high")))
        if (not has_dialogue) and wants_physics and has_wan:
            return "wan22"
    return default_eng


def generate_shot(client, cfg, models, index, shot, length, dest, ref_names=None,
                  first_frame=None, ffmpeg=None, ref_audio_names=None,
                  last_frame=None, first_frame_local=None, vlm_qc_caller=None,
                  asr_qc_caller=None, ref_local_items=None, voice_ref_local=None):
    import shutil
    from . import audio_sync as audio_sync_mod, face_lock as face_lock_mod, vlm_qc as vlm_qc_mod

    events = vlm_qc_mod.shot_events(shot)
    raw_prompt = shot["prompt"]
    if events:
        from ..serve.engines import directed_action
        raw_prompt = directed_action(shot)
    if "integrated_multimodal_description:" in raw_prompt or raw_prompt.startswith("For the target video"):
        base_text = raw_prompt
    else:
        base_text = (cfg.get("style", "") or "") + raw_prompt
    engine = resolve_shot_engine(cfg, shot, models)
    eff_cfg = dict(cfg)
    if engine == "h3":
        if shot.get("context_windows") is not None:
            eff_cfg["context_windows"] = shot["context_windows"]
        graphs.require_h3_context_windows(client, length, eff_cfg.get("context_windows"))
    if engine == "h3" and eff_cfg.get("h3_pure_native"):
        for _opt_k in (
            "h3_safe_sage_attention", "h3_teacache", "h3_sched_sol_attn",
            "h3_sol_attn", "h3_liteca", "h3_spectrum", "h3_realism_loras",
        ):
            eff_cfg[_opt_k] = False
    if engine == "h3" and eff_cfg.get("h3_safe_sage_attention"):
        has_sage_node = bool(hasattr(client, "has_node") and client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch"))
        if not has_sage_node:
            eff_cfg["h3_safe_sage_attention"] = False
    if engine == "h3" and eff_cfg.get("h3_teacache"):
        has_tc_node = bool(hasattr(client, "has_node") and client.has_node("TeaCache"))
        if not has_tc_node:
            eff_cfg["h3_teacache"] = False
    if engine == "h3" and not eff_cfg.get("h3_pure_native"):
        _rl_loras, _rl_trigs = graphs.resolve_h3_realism_loras(
            client,
            enabled=bool(eff_cfg.get("h3_realism_loras", False) and shot.get("h3_realism_loras", True)),
            preset=str(eff_cfg.get("preset") or ""),
        )
        if _rl_loras:
            eff_cfg, base_text = graphs.apply_h3_realism_loras(
                eff_cfg, base_text, loras=_rl_loras, triggers=_rl_trigs,
            )
    use_ref2va = engine == "h3" and (bool(ref_audio_names) or bool(ref_names))
    if use_ref2va and ref_names:
        eff_cfg.setdefault("ref_image_size", "max")

    def _build_for(cur_text: str, cur_seed: int):
        if use_ref2va:
            return graphs.h3_reference_graph(
                eff_cfg, models, cur_text, cur_seed, length,
                ref_names or [], f"filmkit/{cfg['title']}_shot{index:02d}",
                ref_audio_names=ref_audio_names, first_frame=first_frame, last_frame=last_frame,
            )
        if engine == "wan22":
            return graphs.wan22_i2v_graph(
                eff_cfg, models, cur_text, cur_seed, length,
                f"filmkit/{cfg['title']}_shot{index:02d}",
                first_frame=first_frame, last_frame=last_frame,
            )
        build = graphs.ltx25_graph if engine == "ltx25" else graphs.h3_graph
        if engine == "ltx25":
            return build(eff_cfg, models, cur_text, cur_seed, length,
                         f"filmkit/{cfg['title']}_shot{index:02d}")
        return build(eff_cfg, models, cur_text, cur_seed, length,
                     f"filmkit/{cfg['title']}_shot{index:02d}",
                     first_frame=first_frame, last_frame=last_frame)

    if use_ref2va:
        parts = []
        if ref_names:
            parts.append(f"{len(ref_names)} 张参考图")
        if ref_audio_names:
            parts.append(f"{len(ref_audio_names)} 段声纹参考")
        if first_frame:
            parts.append("首帧锚定")
        if last_frame:
            parts.append("尾帧锚定")
        log(f"shot{index:02d}: ref2va 多模态生成中({engine}, {', '.join(parts)}, "
            f"{cfg['width']}x{cfg['height']}, {length} 帧)…")
    else:
        width = graphs.snap_dim(cfg["width"], engine)
        height = graphs.snap_dim(cfg["height"], engine)
        anchor_notes = []
        if first_frame:
            anchor_notes.append("首帧锚定")
        if last_frame:
            anchor_notes.append("尾帧锚定")
        ff_note = (", " + "+".join(anchor_notes)) if anchor_notes else ""
        log(f"shot{index:02d}: 生成中({engine}{ff_note}, {width}x{height}, {length} 帧)…")

    do_vlm_qc = bool(eff_cfg.get("vlm_qc_enabled", bool(events)))
    shot_dialogue = str(shot.get("dialogue") or "").strip()
    do_asr_qc = bool(eff_cfg.get("asr_qc_enabled", False)) and bool(shot_dialogue)
    max_qc_retries = max(0, min(2, int(eff_cfg.get("vlm_qc_max_retries", 1)))) if (do_vlm_qc or do_asr_qc) else 0
    if hasattr(client, "ensure_model_clean"):
        model_tag = f"gen:{models.get('diffusion') or ('h3_ref2va' if use_ref2va else engine)}"
        client.ensure_model_clean(model_tag)
    base_seed = int(shot.get("seed", 1000 + index))
    dest_path = Path(dest)
    cur_text = base_text
    best_rank = None
    best_file: Path | None = None
    best_report: dict | None = None
    try:
        for attempt in range(max_qc_retries + 1):
            cur_seed = base_seed + attempt * 7919
            cand_dest = dest_path if attempt == 0 else dest_path.with_name(f"{dest_path.stem}_qcr{attempt}{dest_path.suffix}")
            graph = _build_for(cur_text, cur_seed)
            run_graph(client, graph, cand_dest, cfg["timeout_generate"],
                      f"shot{index:02d} 生成" + (f" (QC重抽{attempt})" if attempt else ""), ffmpeg=ffmpeg)
            if not do_vlm_qc and not do_asr_qc and not events:
                best_file = cand_dest
                break
            qc = (
                vlm_qc_mod.evaluate_shot_clip(
                    cand_dest,
                    first_frame_path=Path(first_frame_local) if first_frame_local else None,
                    ref_face_paths=[Path(it[0]) for it in (ref_local_items or []) if it and it[0]],
                    prompt_context=raw_prompt,
                    preset=str(eff_cfg.get("preset_key") or ""),
                    must_show_events=events,
                    settings=eff_cfg,
                    ffmpeg=ffmpeg,
                    vision_caller=vlm_qc_caller,
                    log=log,
                )
                if do_vlm_qc
                else vlm_qc_mod.unchecked_events({"passed": True, "skipped": True, "reason": "disabled"}, events)
            )
            asr = (
                audio_sync_mod.evaluate_shot_audio(
                    cand_dest,
                    shot_dialogue,
                    settings=eff_cfg,
                    ffmpeg=ffmpeg,
                    asr_caller=asr_qc_caller,
                    voice_anchor_path=Path(voice_ref_local) if voice_ref_local else None,
                    log=log,
                )
                if do_asr_qc
                else {"passed": True, "skipped": True, "match_ratio": 1.0}
            )
            v_score = vlm_qc_mod.review_score(qc)
            dyn = {}
            if do_vlm_qc and (shot.get("motion") or shot.get("camera") or shot.get("camera_move")):
                from .motion_qc import evaluate_clip_dynamics
                dyn = evaluate_clip_dynamics(cand_dest, ffmpeg=ffmpeg, has_speech=bool(shot_dialogue))
            decision = vlm_qc_mod.review_candidate(qc, asr, dyn, attempt=attempt, shot=shot)
            if best_rank is None or decision.rank > best_rank:
                best_rank = decision.rank
                if best_file and best_file != cand_dest and best_file != dest_path:
                    best_file.unlink(missing_ok=True)
                best_file = cand_dest
                best_report = {
                    "shot": index, "attempt": attempt, "seed": cur_seed, "passed": decision.passed,
                    "review_pending": decision.pending, "score": decision.score, "vlm": qc, "asr": asr,
                    "dynamics": dyn, "issues": decision.issues,
                }
            if decision.passed or decision.pending or attempt >= max_qc_retries:
                if not qc.get("skipped"):
                    log(f"  [vlm-qc] shot{index:02d} 打分 {v_score:.1f}/10 ({'PASS' if qc.get('passed') else 'KEEP_BEST'})"
                        + (f" issues={qc.get('issues')}" if qc.get("issues") else ""))
                if not asr.get("skipped"):
                    log(f"  [asr-qc] shot{index:02d} 覆盖率 {float(asr.get('match_ratio') or 0):.2f} "
                        f"({'PASS' if asr.get('passed') else 'KEEP_BEST'})"
                        + (f" issues={asr.get('issues')}" if asr.get("issues") else ""))
                break
            next_text = base_text
            if not qc.get("passed") and not qc.get("skipped"):
                log(f"  [vlm-qc] shot{index:02d} 打分 {v_score:.1f} 未达标 (issues={qc.get('issues')})，趁热卡自动重抽 ({attempt + 1}/{max_qc_retries})…")
                next_text = vlm_qc_mod.build_reroll_prompt(next_text, str(qc.get("fix_hint") or ""))
            if not asr.get("passed") and not asr.get("skipped"):
                log(f"  [asr-qc] shot{index:02d} 听写未达标 (issues={asr.get('issues')})，趁热卡自动重抽 ({attempt + 1}/{max_qc_retries})…")
                next_text = audio_sync_mod.build_audio_reroll_prompt(next_text, asr)
            if decision.face_failed or dyn.get("stiff_flag"):
                hint = vlm_qc_mod.motion_reroll_hint(dyn, has_speech=bool(shot_dialogue), shot=shot)
                next_text = vlm_qc_mod.build_reroll_prompt(next_text, hint)
            cur_text = next_text
        if best_file and best_file != dest_path and best_file.is_file():
            shutil.move(str(best_file), str(dest_path))
        if best_report is not None:
            write_qc_report(dest_path, best_report, attempts=attempt + 1)
            if not best_report.get("passed"):
                issues = list((best_report.get("vlm") or {}).get("issues") or []) + list((best_report.get("asr") or {}).get("issues") or [])
                log(f"  [qc] ⚠ shot{index:02d} 重抽 {attempt + 1} 次仍未通过质检，已标记 qc_failed（{'; '.join(map(str, issues))[:200]}）")
                if str(eff_cfg.get("qc_fail_policy") or "warn").strip().lower() == "block":
                    # 挪走不合格成片，避免断点续跑把它当成「已完成」直接跳过
                    if dest_path.is_file():
                        dest_path.replace(dest_path.with_name(dest_path.stem + ".qcfail" + dest_path.suffix))
                    raise ShotQCFailed(f"shot{index:02d} 重抽 {attempt + 1} 次仍未通过质检: {'; '.join(map(str, issues))[:300]}")
        if eff_cfg.get("face_lock_enabled") and ref_local_items and dest_path.is_file():
            face_lock_mod.apply_shot_face_lock(
                dest_path, ref_local_items, eff_cfg,
                shot_scale=str(shot.get("shot_scale") or ""), log=log,
            )
    finally:
        for attempt in range(1, max_qc_retries + 1):
            leftover = dest_path.with_name(f"{dest_path.stem}_qcr{attempt}{dest_path.suffix}")
            if leftover != dest_path:
                leftover.unlink(missing_ok=True)


def _upscale_once(client, cfg, models, index, source, dest, ffmpeg, seg=None, label_tag=""):
    """跑一次超分。seg 是分段序号(0 起),只用来区分**文件名**;label_tag 只进日志。

    ⚠ 两者必须分开:filename_prefix 里的 "/" 会被 ComfyUI 当成子目录分隔符。
    最初图省事把日志用的 " 第1/4段" 直接拼进了 prefix,结果产物被写进 output/…/第1/
    子目录里,客户端按原路径取不到,判定成"产物残缺",还白白重试三次 —— 排查了很久
    才发现是自己拼出来的路径。文件名里只放 _segNN,不放任何可能带斜杠的文案。
    """
    uploaded = client.upload(source)
    suffix = f"_seg{seg:02d}" if seg is not None else ""
    prefix = f"filmkit/{cfg['title']}_shot{index:02d}_up{suffix}"
    if graphs.is_flashvsr_upscale(cfg):
        graph = graphs.flashvsr_graph(cfg, uploaded["name"], prefix)
    else:
        graph = graphs.seedvr2_graph(cfg, models, uploaded["name"], prefix)
    run_graph(client, graph, dest, cfg["timeout_upscale"],
              f"shot{index:02d} 超分{label_tag}", ffmpeg=ffmpeg)


def upscale_shot(client, cfg, models, index, source, dest, ffmpeg=None):
    """超分一镜。帧数超过 upscale_segment_frames 就自动切段跑,再拼回去。

    分段的原因见 video.split_by_frames:超分末尾要把整段结果拼成一个连续张量搬到
    CPU,内存需求 = 总帧数 x 目标分辨率 x 通道 x dtype,分块解码救不了。实测 481 帧
    超到 1080 要 11.13 GB 连续内存,32G 机器过不去;切成 121 帧一段后峰值降到四分之一。

    ⚠ 那块缓冲的 dtype 由 ComfyUI 的 vae_output_dtype() 决定、**不固定**(见过 fp16
    也见过 fp32),所以别按固定字节数外推来定阈值 —— 默认值取的是实测跑通过的帧数。

    代价:段与段之间 SeedVR2 是独立推理的,接缝处可能有轻微亮度/纹理跳变。
    """
    if ffmpeg is None:
        ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    seg_frames = int(cfg.get("upscale_segment_frames", 160) or 0)
    cfg_fps = float(cfg.get("fps", 24))
    actual_fps = vid._probe_video_fps(source, ffmpeg, ffprobe) or cfg_fps
    dest = Path(dest)
    workdir = dest.parent

    # 若源片本身已达到目标超分分辨率（例如批量 I2V 阶段已完成 SeedVR2 1080P），直接无损复用，免重复耗卡
    target_res = int(cfg.get("upscale_res", 1080) or 1080)
    src_w, src_h = vid.probe_resolution(source, ffmpeg, ffprobe)
    if src_w > 0 and src_h > 0 and min(src_w, src_h) >= target_res:
        import shutil
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        log(f"shot{index:02d}: 源片已达 {src_w}x{src_h} (>={target_res}p)，跳过重复超分")
        return

    if hasattr(client, "ensure_model_clean"):
        up_key = f"upscale:{models.get('upscale') or cfg.get('upscale_model', 'seedvr2')}"
        client.ensure_model_clean(up_key)

    total = 0
    if seg_frames > 0:
        try:
            total = int(round(vid.probe_duration(source, ffmpeg, ffprobe) * actual_fps))
        except vid.FFmpegError:
            total = 0        # 探不出来就按整段跑,行为和以前一致

    def _maybe_matte_blend():
        if not bool(cfg.get("upscale_matte_blend", False)):
            return
        try:
            vid.blend_upscale_matte(
                ffmpeg, source, dest, dest, ffprobe=ffprobe,
                threads=int(cfg.get("encode_threads", 2)),
            )
        except Exception as e:
            log(f"  ! shot{index:02d} 超分去油融合跳过（保留原生超分）: {e}")

    if seg_frames <= 0 or total <= seg_frames:
        log(f"shot{index:02d}: 超分中(短边 -> {cfg['upscale_res']})…")
        _upscale_once(client, cfg, models, index, source, dest, ffmpeg)
        _maybe_matte_blend()
        return

    prefix = f"{cfg['title']}_shot{index:02d}"
    n_seg = (total + seg_frames - 1) // seg_frames
    log(f"shot{index:02d}: 超分中(短边 -> {cfg['upscale_res']},{total} 帧切 {n_seg} 段"
        f"每段 {seg_frames} 帧)…")
    parts, _ = vid.split_by_frames(ffmpeg, source, workdir, prefix, seg_frames, actual_fps,
                                   threads=int(cfg.get("encode_threads", 1)))
    ups = []
    try:
        for i, part in enumerate(parts):
            up_name = f"{prefix}_seg{i:02d}_up.mp4"
            _upscale_once(client, cfg, models, index, workdir / part,
                          workdir / up_name, ffmpeg,
                          seg=i, label_tag=f" 第{i + 1}/{n_seg}段")
            ups.append(up_name)
        merged = f"{prefix}_upcat.mp4"
        vid.concat_video(ffmpeg, workdir, ups, merged)
        # 音轨从原片整体接回:逐段重编码音频会在接缝处爆音,整体接就全程没被切过
        vid.mux_audio_from(ffmpeg, workdir, merged, Path(source).resolve(), dest.name,
                           threads=int(cfg.get("encode_threads", 1)))
        _maybe_matte_blend()
        # 只在成功后清理:失败时留着中间产物才查得了问题(否则证据被自己删光)
        vid.cleanup(workdir, parts + ups + [f"{prefix}_upcat.mp4", "_list.txt"])
    except Exception:
        log(f"  ! shot{index:02d} 分段超分失败,中间产物保留在 {workdir} 供排查")
        raise


def refresh_link_frame(client, ffmpeg, workdir, title, index, gen, force=False):
    """从本镜 gen 抽尾帧、上传 ComfyUI,返回文件名给下一镜 first_frame 用。失败返回 None。"""
    if not (gen.is_file() and gen.stat().st_size > MIN_BYTES):
        return None
    lastframe = workdir / "video" / f"{title}_shot{index:02d}_lastframe.png"
    try:
        if not lastframe.is_file() or force:
            vid.extract_last_frame(ffmpeg, gen, lastframe)
        name = client.upload(lastframe)["name"]
        log(f"  尾帧已上传:{name}(喂给下一镜 first_frame)")
        return name
    except (vid.FFmpegError, ComfyError) as e:
        log(f"  ! shot{index:02d} 抽尾帧失败,下一镜不与它衔接 —— {e}")
        return None


