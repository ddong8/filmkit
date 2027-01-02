#!/usr/bin/env python3
"""配置驱动的一键出片:make_film.py <config.yaml>

流程:[每镜] H3 生成 -> SeedVR2 超分(都在 ComfyUI 里跑) -> 拼接 + 混音 + 烧字幕 -> 成片

编排器是个纯 HTTP 客户端:只跟 ComfyUI 的 API 说话,不碰它的文件系统、不 shell 到本地路径,
所以 Windows / Linux / macOS 都能跑,ComfyUI 在本机还是局域网另一台机器也都一样
(--host http://192.168.1.50:8188)。

断点续跑:逐镜校验输入与产物摘要，未通过的阶段保留原件并重新处理。
"""
import argparse
import asyncio
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from filmkit import graphs, video as vid, characters          # noqa: E402
from filmkit.comfy import ComfyClient, ComfyError  # noqa: E402
from filmkit.pipeline.render_cache import (
    RenderCache, SourceDigests, dialogue_tracks, digest, file_digest, lock_output, read_record, review_cli,
    story_version, write_record,
)

DEFAULTS = {
    "engine": "h3",                                # h3 | ltx25
    "width": 1344, "height": 768, "length": 124, "fps": 24, "steps": 24,
    "h3_pure_native": True,                        # v6.4.0 默认纯净原生 24 步 BF16 直出（零 LoRA、零稀疏注意力/缓存补丁）
    "h3_safe_sage_attention": False,               # 实验提速档（需显式开启且关闭 h3_pure_native）
    "sampler": "res_multistep", "scheduler": "simple",
    "diffusion": "pruned_bf16", "encoder": "int8",  # 高精 BF16 + Qwen3-VL INT8 优先，24G 卡自动回退 pruned_int8 + nvfp4
    # 默认先出原分辨率剧情版，确认剧情无误后再通过 --upscale 或配置 upscale: true 补跑 1080P 超分 (R-STORY-BEFORE-UPSCALE)
    "upscale": False, "upscale_model": "7b_fp16", "upscale_res": 1080,
    "auto_voice_anchor": True,
    # 超分按帧数切段跑,绕开「整段结果搬到 CPU」的连续内存墙(见 shots.upscale_shot)。
    # 160 帧覆盖默认 124/158 帧常规单镜，避免短镜空转切段重编码；设 0 关闭切段。
    "upscale_segment_frames": 160,
    # 按阶段跑:先把所有镜生成完,再统一口型/超分,而不是每镜三个阶段来回切。
    # 单卡上换阶段要卸一个模型再从盘读另一个,实测生成耗时逐镜递增 74->112->137s。
    "stage_major": True,
    # 多候选开启质检时自动择优，同分或无质检沿用原顺序。每镜写 pick: k 可手动选片，复用已有候选。
    "candidates": 1,
    "color_correction": "wavelet", "keep_native_audio": True,
    "audio_mode": "mix", "bgm_volume": 0.35, "native_volume": 0.6, "fade_out": 2.5,
    "film_finish": "none", "natural_audio_glue": False, "trim_dead_air": False,
    # 镜间转场:none(硬切) | fade(淡出到黑再淡入)。用淡化而不是交叉溶解,是因为
    # 溶解会让相邻镜重叠、总时长缩短 (N-1)*dur,而字幕和原生音轨的时间轴是按累计
    # 时长预先算好的,一缩短就全体错位。淡化不改时长,也正是漫剧分场常用的转场。
    "transition": "none", "transition_duration": 0.4,
    "crf": 18, "preset": "medium",
    "encode_threads": 1,        # x264 多线程在高分辨率下会段错误,默认单线程。见 video.py 注释
    "free_vram_between_stages": True,
    "lip_sync": False,          # 对白镜头跑 InfiniteTalk V2V 口型(嘴跟台词,保运镜)
    "timeout_generate": 3600, "timeout_upscale": 5400, "timeout_lips": 3600,
}
# 只用来认「空/坏文件」,别设高:低分辨率短镜本来就小(832x480/39 帧 ≈ 160KB)。
# 下载是原子的(.part -> replace),所以不会有半截文件。
MIN_BYTES = 20_000


def log(message):
    print(time.strftime("%H:%M:%S"), message, flush=True)


def load_config(path):
    try:
        import yaml
    except ImportError:
        sys.exit("需要 pyyaml:pip install pyyaml")
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if isinstance(raw, dict) and str(raw.get("schema_version") or "").startswith("filmkit.spec/"):
        from filmkit.production_spec import normalize_spec_dict
        spec_norm = normalize_spec_dict(raw)
        raw = {
            **raw,
            "title": spec_norm["title"],
            "aspect": spec_norm["aspect"],
            "engine": spec_norm["engine"],
            "shots": spec_norm["shots"],
        }
        if spec_norm.get("characters") and not raw.get("reference_images"):
            refs = [
                {"path": c["reference_path"], "label": c["name"]}
                for c in spec_norm["characters"]
                if c.get("reference_path")
            ]
            if refs:
                raw["reference_images"] = refs
    cfg = dict(DEFAULTS)
    cfg.update(raw)
    if not cfg.get("title") or not cfg.get("shots"):
        sys.exit(f"{path} 里必须有 title 和 shots。")
    if cfg.get("engine") == "external":
        if "upscale" not in raw:
            cfg["upscale"] = False
        if "width" not in raw and "height" not in raw:
            cfg["width"], cfg["height"] = 1920, 1080
    return cfg


# 各平台画幅预设。生成分辨率的选取原则:
#   1) 宽高都能被 64 整除 —— LTX 的硬约束(VAE 空间压缩 32,且第一段跑半分辨率)
#   2) 像素数压在 24G 卡的安全区(实测 1.84 MP 时只剩 692MB,所以尽量待在 1.2 MP 以下)
#   3) 超分按**短边**缩放,所以竖屏时 upscale_res 得到的是宽 —— 1080 正好是各平台标准
# 字幕位置按画幅调:竖屏平台底部有一大片 UI(进度条/作者/话题),字幕压上去会被挡,
# 所以 MarginV 抬到 220;竖屏画面窄,字号也要放大才看得清。
ASPECTS = {
    # 生成 768x1344 是 MiniMax-H3 官方短边 768P 原生规格且 64 整除(1.03 MP, 与横屏 1344x768 等像素),
    # 人物肤质、眼神与微表情远优于 576x1024; 超分到短边 1080 就是 1080x1920
    "vertical":  {"width": 768,  "height": 1344, "font_size": 44, "margin_v": 280},
    "square":    {"width": 768,  "height": 768,  "font_size": 34, "margin_v": 90},
    "landscape": {"width": 1344, "height": 768,  "font_size": 24, "margin_v": 45},
}

EXTERNAL_ASPECTS = {
    "vertical":  {"width": 1080, "height": 1920, "font_size": 40, "margin_v": 220},
    "square":    {"width": 1080, "height": 1080, "font_size": 34, "margin_v": 90},
    "landscape": {"width": 1920, "height": 1080, "font_size": 24, "margin_v": 45},
}


def _apply_aspect(cfg, name):
    table = EXTERNAL_ASPECTS if (cfg.get("engine") == "external" and not cfg.get("upscale")) else ASPECTS
    a = table[name]
    cfg["width"], cfg["height"] = a["width"], a["height"]
    if not cfg.get("subtitle_style"):     # 用户显式写了样式就别覆盖
        cfg["subtitle_style"] = (
            f"FontName={vid.default_font()},FontSize={a['font_size']},"
            "PrimaryColour=&H00FFFFFF,OutlineColour=&HDD000000,BorderStyle=1,"
            f"Outline=3,Shadow=1,Alignment=2,MarginV={a['margin_v']}")
    return cfg


def parse_shot_filter(spec, count):
    """--shots 1,3-5 -> {1,3,4,5};不给就是全部。"""
    if not spec:
        return set(range(1, count + 1))
    picked = set()
    for chunk in spec.split(","):
        chunk = chunk.strip()
        if "-" in chunk:
            lo, hi = chunk.split("-", 1)
            picked.update(range(int(lo), int(hi) + 1))
        elif chunk:
            picked.add(int(chunk))
    return {i for i in picked if 1 <= i <= count}


def load_reference_images(cfg, config_path):
    """解析 reference_images(角色定妆图)。返回 [(本地 Path, 标签), ...]。

    path 相对配置文件所在目录;每镜 prompt 里用 <Picture N> 引用第 N 张(N 从 1 起)。
    """
    refs = cfg.get("reference_images") or []
    base = Path(config_path).resolve().parent
    out = []
    for i, r in enumerate(refs, 1):
        p = Path(r["path"])
        if not p.is_absolute():
            p = (base / p).resolve()
        if not p.is_file():
            sys.exit(f"reference_images[{i}] 找不到文件:{p}")
        out.append((p, r.get("label", "")))
    return out



# ---- 各阶段已拆到 filmkit/pipeline/,这里 re-import 保持 main 编排不变 ----
from filmkit.pipeline.preflight import banner, preflight, preflight_external  # noqa: E402
from filmkit.pipeline.shots import (run_graph, generate_shot, collect_qc_failures, write_qc_report,  # noqa: E402
                                    qc_report_path, ShotQCFailed, upscale_shot, refresh_link_frame,
                                    is_external_shot, prepare_external_shot,
                                    resolve_shot_asset)
from filmkit.pipeline.vlm_qc import is_qc_failed_source, review_candidate, shot_events  # noqa: E402
from filmkit.pipeline.lips import lips_shot, _mux_video_audio             # noqa: E402
from filmkit.pipeline.dialogue import (synth_dialogue_audio,              # noqa: E402
                                       shot_dialogue_audio, prepare_lipsync_shot_audio,
                                       build_dialogue_track,
                                       collect_shot_speech_pauses,
                                       detect_speech_pauses,
                                       _dialogue_subtitle_text)
from filmkit.pipeline.assemble import assemble                            # noqa: E402
from filmkit.pipeline.direction import protected_timing                  # noqa: E402
from filmkit.pipeline.budget import needs_generation, needs_lips, render_route, report as budget_report, shot_needs_lips  # noqa: E402


def _candidate_request(cfg, shot, base_key, gen, *, preserve_selection=False):
    """自动与显式选第 1 个分开缓存，保留已确认的旧版默认选片。候选自身的缓存键不变。"""
    count = cfg.get("candidates", 1)
    pick = shot.get("pick", 1)
    key = digest((base_key, pick, count))
    enabled = cfg.get("vlm_qc_enabled", bool(shot_events(shot))) or (cfg.get("asr_qc_enabled") and str(shot.get("dialogue") or "").strip())
    if int(count) > 1 and "pick" not in shot and enabled and not is_external_shot(shot):
        if not (preserve_selection and read_record(RenderCache.record(gen)).get("input") == key):
            return None, digest((base_key, "auto-qc", count))
    return max(1, min(int(count), int(pick))), key


def _best_qc_candidate(candidates, *, shot=None):
    """按生成顺序稳定择优。旧超时满分不算实测，缺失报告不覆盖已有质检结果。"""
    skipped = {"passed": True, "skipped": True, "reason": "disabled"}
    ranked = {}
    for k, clip in candidates.items():
        path = qc_report_path(clip)
        if not path.is_file():
            continue
        failures = collect_qc_failures([clip], shot=shot)
        report = failures[0] if failures else read_record(path)
        if "vlm" in report or "asr" in report:
            decision = review_candidate(report.get("vlm") or skipped, report.get("asr") or skipped)
            rank = decision.rank
        else:
            rank = (True, True, float(report.get("score") or 0.0))
        ranked[k] = (not failures and rank[0], not report.get("review_pending") and rank[1], rank[2])
    return max(ranked, key=ranked.get) if ranked else next(iter(candidates))


def _studio_sync_cli(argv: list[str]) -> None:
    ap = argparse.ArgumentParser(prog="make_film.py studio-sync", description="把成片推到线上演播台并登记成剧集")
    ap.add_argument("mp4")
    ap.add_argument("--project", required=True, help="项目 slug（已有项目沿用，没有就新建）")
    ap.add_argument("--episode", required=True, help="剧集 slug（如 full_3min、ep06）")
    ap.add_argument("--title", required=True, help="剧集标题")
    ap.add_argument("--project-name", default="", help="新建项目时用的中文名")
    ap.add_argument("--aspect", default="vertical", choices=["vertical", "landscape"])
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    from filmkit.studio_sync import push_film_to_studio
    push_film_to_studio(a.mp4, project_slug=a.project, episode_slug=a.episode, title=a.title,
                        project_name=a.project_name, aspect=a.aspect, note=a.note)


def _resolve_cli_shot_engine(
    cfg: dict,
    shot: dict,
    *,
    has_cast_refs: bool = False,
    has_dialogue: bool = False,
    comfy_ready: bool = True,
) -> tuple[str, dict]:
    """CLI make_film.py 单镜级多引擎路由：复用与演播台一致的 engines.resolve_shot_video_engine 决策器。"""
    chosen, cli_st = render_route(cfg, shot, has_cast_refs=has_cast_refs, has_dialogue=has_dialogue,
                                  comfy_ready=comfy_ready)
    if not cli_st:
        return chosen, cli_st
    cli_st.update({k: v for k, v in cfg.items() if k.startswith(("vlm_qc_", "asr_qc_", "face_id_"))})
    cli_st["qc_fail_policy"] = cfg.get("qc_fail_policy", "block_render")
    cli_st.update({
        "video_api_model": str(cfg.get("video_api_model") or "doubao-seedance-2-5-flash-261115").strip(),
        "volc_seedance_resolution": str(cfg.get("volc_seedance_resolution") or "720p").strip(),
        "gemini_omni_model": str(cfg.get("gemini_omni_model") or "gemini-omni-1.2-flash").strip(),
        "gemini_omni_task": str(cfg.get("gemini_omni_task") or "auto").strip(),
        "gemini_omni_resolution": str(cfg.get("gemini_omni_resolution") or "720p").strip(),
        "gemini_omni_face_crop": bool(cfg.get("gemini_omni_face_crop", True)),
        "vlm_qc_enabled": bool(cfg.get("vlm_qc_enabled", True)),
        "asr_qc_enabled": bool(cfg.get("asr_qc_enabled", True)),
        "face_lock_enabled": bool(cfg.get("face_lock_enabled", False)),
    })
    return chosen, cli_st


def _shot_aspect_label(cfg: dict) -> str:
    w = int(cfg.get("width") or 1080)
    h = int(cfg.get("height") or 1920)
    if w == h:
        return "square"
    return "landscape" if w > h else "vertical"


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "studio-sync":
        _studio_sync_cli(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description="H3 + SeedVR2 一键出片(全程走 ComfyUI API)")
    parser.add_argument("config", nargs="?", help="分镜配置 yaml;传 setup/verify/serve/publish-agent/publish-login")
    parser.add_argument("target", nargs="?", help="verify 时的成片 mp4 路径，或 publish-login 时的平台 ID")
    parser.add_argument("--host", help="ComfyUI 地址,默认自动找本机 8188/8189/8000(也可用 $COMFY_HOST)")
    parser.add_argument("--extra-hosts", help="额外 ComfyUI Worker 地址(逗号分隔，如双路 G4 8189 隧道，用于并发超分)")
    parser.add_argument("--workdir", help="产物目录,默认 films/<title>")
    parser.add_argument("--shots", help="只跑指定镜号,如 1,3-5")
    parser.add_argument("--confirm-story", action="store_true", help="审看完整剧情版后记录确认，不生成或超分")
    parser.add_argument("--allow-qc-fail", action="store_true", help="人工复核后本次允许使用质检未通过或待复核的素材，保留原记录")
    parser.add_argument("--upscale", action="store_true", help="开启 1080P 超分(确认剧情无误后再跑)")
    parser.add_argument("--no-upscale", action="store_true", help="跳过超分,直接拿生成片拼")
    parser.add_argument("--force", action="store_true", help="已有产物也重跑")
    parser.add_argument("--aspect", choices=["vertical", "square", "landscape"],
                        help="改画幅:vertical=9:16 竖屏(抖音/快手/视频号/小红书),"
                             "square=1:1,landscape=16:9。会同时调好字幕位置")
    parser.add_argument("--proxy", action="store_true",
                        help="预览档:低分辨率+短镜+不超分,几十秒出片,用来先确认构图和运镜")
    parser.add_argument("--check", action="store_true", help="只做连通性/权重/ffmpeg 预检,不出片")
    parser.add_argument("--port", type=int, default=8765, help="serve:Web 面板端口 (publish-agent 默认 8776)")
    parser.add_argument("--tunnel", action="store_true", help="publish-agent:同时开启 cloudflared 临时加密隧道供线上演播台连接")
    parser.add_argument("--pull", action="store_true", help="publish-agent:拉模式，经 memento 主动领取任务（推荐，集群不需要能连到 Mac）")
    parser.add_argument("--workers", type=int, default=2, help="serve:最多同时跑几个出片任务(同实例仍最多 1 个)")
    parser.add_argument("--max-attempts", type=int, default=3,
                        help="serve:一个任务最多自动跑几次(含首次),失败自动重试兜瞬态故障")
    parser.add_argument("--no-vram-check", action="store_true",
                        help="serve:关显存感知调度(默认开:探目标实例空闲显存,不够不派)")
    parser.add_argument("--vram-margin", type=float, default=2.0,
                        help="serve:显存余量 GB(空闲需 >= 任务峰值+余量才派,默认 2.0)")
    args = parser.parse_args()

    # serve:起出片队列 + Web 面板(多任务 / 多实例并发 / 实时日志),阻塞运行
    if args.config == "serve":
        from filmkit.serve.server import serve
        root = (os.environ.get("FILMKIT_ROOT") or "").strip() or str(Path(__file__).resolve().parent)
        serve(root, port=args.port, workers=args.workers, max_attempts=args.max_attempts,
              vram_check=not args.no_vram_check, vram_margin_gb=args.vram_margin)
        return

    # publish-agent: 在本机 Mac 启动多平台视频分发代理（Cookie 与真实 Chrome 留在本地，绝不上云端）
    if args.config == "publish-agent":
        if args.pull:
            from filmkit.publish.agent import run_pull_agent
            run_pull_agent()
            return
        from filmkit.publish.agent import run_publisher_agent
        bind_port = 8776 if args.port == 8765 else args.port
        bind_host = (args.host or "127.0.0.1").strip()
        run_publisher_agent(host=bind_host, port=bind_port, with_tunnel=bool(args.tunnel))
        return

    # publish-login: 打开本机可见 Chrome / biliup 交互式扫码登录指定平台
    if args.config == "publish-login":
        from filmkit.publish.adapters import launch_interactive_login
        from filmkit.publish.packager import PLATFORM_ORDER
        if not args.target:
            parser.error(f"请指定平台 ID（可选: {', '.join(PLATFORM_ORDER)}），如: python make_film.py publish-login weixin_channels")
        res = launch_interactive_login(args.target.strip())
        print(res.get("message") or res, flush=True)
        # 给后台浏览器线程保留运行时间直到用户关闭登录窗口
        if res.get("platform") not in ("youtube",):
            print("请在弹出窗口完成扫码登录后按 Ctrl+C 结束或等待窗口自动保存。", flush=True)
            try:
                time.sleep(185)
            except KeyboardInterrupt:
                pass
        return

    # setup:环境/权重/插件一次性自检(读 filmkit/models.yaml),不需要分镜配置
    if args.config == "setup":
        from filmkit import setup as _setup
        sys.exit(_setup.run_setup(args.host))

    # verify:单查任意成片质量(音轨完整性/结尾截断),不碰 ComfyUI
    if args.config == "verify":
        from filmkit.pipeline.verify import run_check
        if not args.target:
            parser.error("verify 需要成片路径,如:python make_film.py verify films/x/x_final.mp4")
        sys.exit(run_check(args.target))

    if not args.config:
        parser.error("需要分镜配置 yaml,或传 setup 做环境自检")

    cfg = load_config(args.config)
    if args.aspect:
        cfg = _apply_aspect(dict(cfg), args.aspect)
    if args.proxy:
        # 预览档:改分镜时先花几十秒看构图/运镜对不对,别等十分钟才发现镜头错了。
        # 分辨率降到 832x480(仍满足 LTX 的 64 整除和 H3 的要求),帧数取网格最小档,
        # 步数减半,超分和口型全关 —— 它们对"构图对不对"这个判断没有帮助。
        # 产物写到 <workdir>_proxy,不覆盖正片。
        cfg = dict(cfg)
        cfg["width"], cfg["height"] = 832, 448
        cfg["steps"] = max(8, int(cfg.get("steps", 30)) // 2)
        cfg["upscale"] = False
        cfg["lip_sync"] = False
        cfg["redrive_dubbed_lips"] = False
        cfg["title"] = f"{cfg['title']}_proxy"
        for shot in cfg["shots"]:
            shot["length"] = min(int(shot.get("length", cfg["length"])), 61)
        cfg["length"] = min(int(cfg.get("length", 121)), 61)
    do_upscale = (bool(cfg.get("upscale", False)) or bool(args.upscale)) and not args.no_upscale and not args.proxy
    workdir = Path(args.workdir or cfg.get("workdir") or Path("films") / cfg["title"]).resolve()
    if not args.check:
        workdir.mkdir(parents=True, exist_ok=True)
        _output_guard = lock_output(workdir)  # 保持到 main 返回
    sources = SourceDigests()
    qc_policy = str(cfg.get("qc_fail_policy") or "block_render").strip().lower()
    require_qc = qc_policy != "warn" and not args.allow_qc_fail
    blocked_shots = []

    def guard_qc(index, clip):
        failures = collect_qc_failures([clip], shot=cfg["shots"][index - 1])
        if not failures:
            return True
        report = failures[0]
        status = "质检待复核" if report.get("review_pending") else "未通过质检"
        issues = list((report.get("vlm") or {}).get("issues") or []) + list((report.get("asr") or {}).get("issues") or [])
        detail = f"shot{index:02d} {status} {'；'.join(map(str, issues))[:180]}"
        if require_qc:
            blocked_shots.append(detail)
            return False
        log(f"  [qc] ⚠ {detail}，按指定策略保留")
        return True

    def require_review():
        if blocked_shots:
            raise SystemExit("\n".join(blocked_shots) + "\n已拦截合成，复核现有素材后可指定 --allow-qc-fail")

    version = story_version(cfg, args.config, sources=sources)
    if args.confirm_story:
        for index in range(1, len(cfg["shots"]) + 1):
            guard_qc(index, workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4")
        require_review()
    review_cli(cfg, args, workdir, version, do_upscale)
    if args.confirm_story:
        log("已确认当前剧情版，可使用 --upscale")
        return
    wanted = parse_shot_filter(args.shots, len(cfg["shots"]))
    do_lips = needs_lips(cfg)
    requested_lips = needs_lips(cfg, wanted)
    has_comfy_gen = needs_generation(cfg, wanted)
    needs_comfy = do_upscale or requested_lips or has_comfy_gen

    log(f"=== {cfg['title']} ({len(cfg['shots'])} 镜) ===")
    client = None
    total_vram = free_vram = 0
    if needs_comfy:
        try:
            client = ComfyClient.discover(args.host)
        except ComfyError as e:
            sys.exit(str(e))
        total_vram, free_vram = banner(client)
        try:
            models, ffmpeg, ffprobe = preflight(
                client, cfg, do_upscale, requested_lips, config_path=args.config, wanted=wanted
            )
        except (ComfyError, graphs.ModelMissing, vid.FFmpegError) as e:
            sys.exit(str(e))
    else:
        try:
            models, ffmpeg, ffprobe = preflight_external(cfg, args.config, wanted=wanted)
        except vid.FFmpegError as e:
            sys.exit(str(e))

    # 量化权重常驻约 19.5G(编码器和扩散是先后加载的,不同时占)。真正卡人的是**空闲**显存:
    # ComfyUI 会缓着上次跑图的模型,不放掉的话 24G 卡看着就没地方了。
    if client is not None and total_vram and total_vram < 22:
        log(f"  ! 显存只有 {total_vram:.0f}G,量化扩散权重常驻就要 ~20G(H3 19.5G / LTX-2.5 21G),基本跑不动 —— "
            "先降 width/height/length 用 --shots 1 试一镜。")
    elif client is not None and free_vram and total_vram and free_vram < total_vram * 0.5:
        log(f"  空闲显存只有 {free_vram:.1f}G / {total_vram:.1f}G,先让 ComfyUI 卸掉缓存的模型…")
        # 别对正在干活的后端 /free:同一台机器上另一个出片任务(或别人)可能正跑着,
        # 释放会让它的产物残缺、白白触发重试。实测踩过两次。
        if client.busy():
            log("    ! 后端正忙(有任务在跑/排队),跳过释放 —— 不打断正在跑的活")
        else:
            log("    " + ("已释放" if client.free() else "释放失败,继续试"))
    if has_comfy_gen and cfg.get("engine", "h3") == "h3" and cfg["width"] * cfg["height"] * cfg["length"] > 1344 * 768 * 158:
        log("  ! 分辨率×帧数超过实测上限(1344x768 / 158 帧 @48G),留意 OOM。")

    # 出片前预估:跑之前就知道 ETA 和显存峰值,别跑到第三镜才 OOM / 等 40 分钟才发现写错
    from filmkit.pipeline.dialogue import _collect_dialogue_lines
    n_lines = len(_collect_dialogue_lines(cfg["shots"]))
    budget_cfg = dict(cfg, engine="external") if not has_comfy_gen else cfg
    if has_comfy_gen and models.get("diffusion"):
        budget_cfg = dict(cfg, diffusion=models["diffusion"])
    budget_report(budget_cfg, do_upscale, requested_lips, n_lines, total_vram)

    if args.check:
        log("=== 预检通过 ===")
        return

    (workdir / "video").mkdir(parents=True, exist_ok=True)
    (workdir / "up").mkdir(parents=True, exist_ok=True)

    # 角色资产库:名字 -> 定妆图 + 音色 + 外观描述,可用 characters_file 多集共享
    chars = characters.load_characters(cfg, args.config)
    if chars:
        cfg["voices"] = characters.derive_voices(chars, cfg.get("voices"))
        log(f"  角色表 {len(chars)} 人:" + "、".join(chars))

    # 参考图:显式 reference_images(老写法)+ 角色定妆图,一次性上传后每镜按出场取用
    explicit_refs = [p for p, _ in load_reference_images(cfg, args.config)]         if cfg.get("reference_images") else []
    uploaded = {}
    if client is not None and has_comfy_gen:
        for path in explicit_refs + [c["reference"] for c in chars.values() if c.get("reference")]:
            if path not in uploaded:
                uploaded[path] = client.upload(path)["name"]
                log(f"  参考图 {uploaded[path]}  <- {path.name}")

    shots = cfg["shots"]

    # 每镜:算出场角色 -> 本镜参考图与下标 -> 展开 prompt 里的 {名字}
    # 下标按**本镜实际用到的图**算,所以新增角色不会打乱别人的 <Picture N>
    per_shot_refs = []
    per_shot_local_refs = []
    for shot in shots:
        cast = characters.shot_cast(shot, chars) if chars else []
        paths, index = characters.plan_shot_references(cast, chars, explicit_refs)
        if chars and shot.get("prompt"):
            shot["prompt"] = characters.expand_prompt(shot.get("prompt", ""), cast, chars, index)
        per_shot_refs.append([uploaded[p] for p in paths if p in uploaded] or None)
        local_items = []
        for lp in paths:
            lbl = next((nm for nm, info in chars.items() if info.get("reference") == lp), lp.stem)
            local_items.append((lp, lbl))
        per_shot_local_refs.append(local_items)
    ref_names = per_shot_refs[0] if per_shot_refs else None   # 供 link_frames 判断用
    if uploaded:
        log("  ! prompt 里用 {角色名} 引用角色(自动展开外观+定妆图),"
            "老写法的 <Picture N> 仍然可用")
    lengths = [graphs.snap_len(s.get("length", cfg["length"]), cfg.get("engine", "h3"))
               for s in shots]
    planned_durations = [length / cfg["fps"] for length in lengths]

    def ready(path):
        return path.is_file() and path.stat().st_size > MIN_BYTES

    def shot_duration(path):
        """口型镜的时长由对白音频驱动(≠ length/fps),一律探真实文件时长,别让音画错位。"""
        return vid.probe_duration(path, ffmpeg, ffprobe) if ready(path) else 0.0

    link_frames = bool(cfg.get("link_frames")) and not ref_names
    if cfg.get("link_frames") and ref_names:
        log("  ! link_frames 与 reference_images 同开时参考图优先,首尾帧衔接已禁用")

    # 对白音频先合成(口型阶段要用它驱动嘴型;合成完也知道每句时长)。整片混音放在拼接前。
    cache = RenderCache(cfg, args.config, workdir, ready, args.force, sources=sources)
    reviewed_cli = do_upscale and not (cfg.get("story_confirmed") is True and cfg.get("studio_review") == version)
    preserve_selection = do_upscale or (cfg.get("story_confirmed") is True and cfg.get("studio_review") == version)
    if not preserve_selection and int(cfg.get("candidates", 1)) > 1 and not args.force:
        approved = read_record(workdir / f".{cfg['title']}.approved.json")
        preserve_selection = approved.get("version") == version and approved == read_record(workdir / f".{cfg['title']}.draft.json")
    dial_lines, dial_files = dialogue_tracks(
        workdir, cfg, args.config, reviewed_cli,
        sources=sources,
        synth_batch=lambda lines, stage: synth_dialogue_audio(
            cfg, stage, args.config, shots, ffprobe, ffmpeg, lines=lines,
        )[1],
    )
    audio_sigs = {}
    for line, audio in zip(dial_lines or [], dial_files or []):
        audio_sigs.setdefault(line[0], []).append(sources(audio))
    no_lip_audio = set()
    actual_dur = [0.0] * len(shots)

    def is_lip(shot):
        return do_lips and shot_needs_lips(shot)

    prev_first = None   # 上一镜尾帧在 ComfyUI input 里的文件名,喂给下一镜 first_frame
    stage = None
    # 角色声纹锚点映射（优先读配置 voice_refs，并在 H3 首个说话镜完成后自动截取 3~4.5s 原声锚点跨镜复用）
    runtime_voice_refs: dict[str, Path] = {}
    for _spk, _vpath in (cfg.get("voice_refs") or {}).items():
        if _vpath:
            _vp = resolve_shot_asset(str(_vpath), args.config)
            if _vp.is_file():
                runtime_voice_refs[str(_spk).strip()] = _vp
    want_ref2va = "ref2va_int8" if "int8" in str(cfg.get("diffusion") or "").lower() else "ref2va_bf16"
    has_ref2va_backend = bool(
        has_comfy_gen and client is not None
        and cfg.get("engine", "h3") == "h3"
        and graphs.resolve_ref2va_model(client, wanted=want_ref2va)
        and client.has_node("MiniMaxH3ReferenceToVideo")
        and client.has_node("MiniMaxH3AddGuide")
    )
    ref2va_models = None
    if has_ref2va_backend:
        try:
            ref2va_unet = graphs.resolve_ref2va_model(client, wanted=want_ref2va)
            if ref2va_unet:
                ref2va_models = dict(models, diffusion=ref2va_unet)
        except Exception:
            ref2va_models = None

    def _shot_speaker(shot_obj):
        lines = _collect_dialogue_lines([shot_obj])
        return lines[0][2] if lines else ""

    def _inject_audio_ref_prompt(shot_obj):
        p_txt = shot_obj.get("prompt") or ""
        if "<Audio 1>" in p_txt:
            return shot_obj
        out_s = dict(shot_obj)
        header = "Voice identity reference: The primary speaker (S1) clones ONLY the vocal timbre of <Audio 1>, speaking standard Mainland Mandarin Chinese with fresh phrasing and no regional accent.\n\n"
        out_s["prompt"] = header + p_txt
        return out_s

    def _run_phase(phase):
        """跑一趟镜头循环。phase=None 表示每镜把三个阶段一次做完(老行为);
        否则本趟只做该阶段,其余阶段留给别的趟 —— 这样每个模型只需加载一次。"""
        nonlocal prev_first, stage

        def want(name):
            return phase is None or phase == name

        # 多 Worker 并发超分路径（例如 G4 96GB 双路 8188 + 8189）：按 Worker 轮询分片并行跑 SeedVR2
        if phase == "upscale" and do_upscale and client is not None:
            raw_extra = []
            if args.extra_hosts:
                raw_extra.extend(x.strip() for x in args.extra_hosts.split(",") if x.strip())
            if cfg.get("comfy_hosts"):
                raw_extra.extend(str(x).strip() for x in cfg["comfy_hosts"] if str(x).strip())
            all_hosts = [client.host.rstrip("/")]
            for eh in raw_extra:
                ceh = eh.rstrip("/")
                if ceh and ceh not in all_hosts:
                    all_hosts.append(ceh)
            if len(all_hosts) >= 2:
                pending = []
                for idx_u, sh_u in enumerate(shots, 1):
                    gen_u = workdir / "video" / f"{cfg['title']}_shot{idx_u:02d}_gen.mp4"
                    lips_u = workdir / "video" / f"{cfg['title']}_shot{idx_u:02d}_lips.mp4"
                    up_u = workdir / "up" / f"{cfg['title']}_shot{idx_u:02d}_up.mp4"
                    src_u = lips_u if is_lip(sh_u) and idx_u not in no_lip_audio else gen_u
                    if src_u not in cache.valid:
                        continue
                    if cache.check(up_u, cache.downstream("upscale", src_u), selected=idx_u in wanted):
                        actual_dur[idx_u - 1] = shot_duration(up_u)
                        log(f"shot{idx_u:02d}: 已有超分产物,跳过")
                        continue
                    if idx_u in wanted and ready(src_u):
                        pending.append((idx_u, src_u, up_u))
                if pending:
                    from concurrent.futures import ThreadPoolExecutor, as_completed
                    if stage and stage != "upscale" and cfg.get("free_vram_between_stages"):
                        client.free()
                    stage = "upscale"
                    active_hosts = all_hosts[:len(pending)]
                    log(f"=== 启用 {len(active_hosts)} 路并行超分 Worker ({len(pending)} 镜) ===")
                    buckets = [[] for _ in active_hosts]
                    for bi, item_u in enumerate(pending):
                        buckets[bi % len(active_hosts)].append(item_u)

                    def _up_worker(w_idx, h_url, bucket):
                        w_client = client if w_idx == 0 else ComfyClient(h_url, timeout=60)
                        if w_idx > 0:
                            try:
                                w_client.free()
                            except Exception:
                                pass
                        for idx_u, src_u, up_u in bucket:
                            try:
                                upscale_shot(w_client, cfg, models, idx_u, src_u, up_u, ffmpeg=ffmpeg)
                                cache.commit(up_u)
                                if ready(up_u):
                                    actual_dur[idx_u - 1] = shot_duration(up_u)
                                    log(f"shot{idx_u:02d} [W{w_idx + 1}]: 超分完成 -> {up_u.name}({actual_dur[idx_u - 1]:.2f}s)")
                            except (ComfyError, vid.FFmpegError) as e:
                                log(f"shot{idx_u:02d} [W{w_idx + 1}]: 超分失败,跳过 —— {e}")

                    with ThreadPoolExecutor(max_workers=len(active_hosts)) as up_pool:
                        futs = [up_pool.submit(_up_worker, wi, hu, bk) for wi, (hu, bk) in enumerate(zip(active_hosts, buckets)) if bk]
                        for fut in as_completed(futs):
                            fut.result()
                return

        # 注意:stage 不在这里重置。它要跨趟保持,否则从生成趟切到超分趟时
        # stage 是 None、不会触发 client.free(),两个模型会同时驻留 —— 正好
        # 违背按阶段跑的初衷。
        for index, shot in enumerate(shots, 1):
            selected = index in wanted
            gen = workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4"
            lips = workdir / "video" / f"{cfg['title']}_shot{index:02d}_lips.mp4"
            up = workdir / "up" / f"{cfg['title']}_shot{index:02d}_up.mp4"
            lip = is_lip(shot) and index not in no_lip_audio
            # 该镜最终画面:超分 > 口型 > 原始生成(口型镜若再超分,超分的是口型片)
            source_for_up = lips if lip else gen
            target = up if do_upscale else (lips if lip else gen)
            if want("generate"):
                prev_gen = gen.with_name(f"{cfg['title']}_shot{index - 1:02d}_gen.mp4")
                speaker = _shot_speaker(shot)
                base_key = cache.generation(
                    index, shot, per_shot_local_refs[index - 1], audio_sigs.get(index),
                    cache.valid.get(prev_gen) if link_frames and not shot.get("first_frame") else None,
                    runtime_voice_refs.get(speaker),
                )
                pick, key = _candidate_request(cfg, shot, base_key, gen, preserve_selection=preserve_selection or not selected)
                hit = cache.check(gen, key, selected=selected, required=reviewed_cli)
                if hit:
                    if not guard_qc(index, gen):
                        prev_first = None
                        continue
                    log(f"shot{index:02d}: 输入与产物一致，复用生成片")
                    if (has_ref2va_backend and cfg.get("auto_voice_anchor", True) and speaker
                            and speaker not in runtime_voice_refs and not is_external_shot(shot)
                            and not collect_qc_failures([gen], shot=shot)):
                        anchor = workdir / "voice_refs" / f"{speaker}.wav"
                        if vid.extract_voice_anchor(ffmpeg, gen, anchor, ffprobe=ffprobe):
                            runtime_voice_refs[speaker] = anchor
                if not selected and link_frames and client is not None:
                    prev_first = refresh_link_frame(client, ffmpeg, workdir, cfg["title"], index, gen) if hit else None
            try:
                if want("generate") and selected and not hit:
                    if is_external_shot(shot):
                        _, dial_dur = shot_dialogue_audio(workdir, index, dial_lines, dial_files,
                                                          ffmpeg, ffprobe)
                        prepare_external_shot(
                            cfg, args.config, index, shot, lengths[index - 1],
                            gen, ffmpeg, dialogue_dur=dial_dur,
                        )
                    else:
                        shot_dial = str(shot.get("dialogue") or "").strip()
                        cli_eng, cli_st = _resolve_cli_shot_engine(
                            cfg, shot,
                            has_cast_refs=bool(per_shot_local_refs[index - 1]),
                            has_dialogue=bool(shot_dial),
                            comfy_ready=bool(client is not None),
                        )
                        if cli_eng in ("gemini_omni", "openai_compat", "comfy_wan22"):
                            from filmkit.serve import engines as _eng
                            if cli_eng == "comfy_wan22" and client is not None:
                                cli_st["comfy_host"] = client.host
                            shot_ff_local = None
                            if shot.get("first_frame"):
                                _ffp = resolve_shot_asset(shot["first_frame"], args.config)
                                if _ffp.is_file():
                                    shot_ff_local = _ffp
                            shot_lf_local = None
                            if shot.get("last_frame"):
                                _lfp = resolve_shot_asset(shot["last_frame"], args.config)
                                if _lfp.is_file():
                                    shot_lf_local = _lfp
                            shot_sc_local = None
                            if shot.get("scene_reference"):
                                _scp = resolve_shot_asset(shot["scene_reference"], args.config)
                                if _scp.is_file():
                                    shot_sc_local = _scp
                            ref_paths = [Path(it[0]) for it in (per_shot_local_refs[index - 1] or []) if it and it[0]]
                            ref_labels = [str(it[1]) for it in (per_shot_local_refs[index - 1] or []) if it and it[0]]
                            dur_s = float(shot.get("duration") or round(lengths[index - 1] / max(1, int(cfg.get("fps") or 24)), 2))
                            log(f"shot{index:02d}: CLI 单镜多引擎路由 -> {cli_eng} ({dur_s:.1f}s)…")
                            _, cli_src = _eng.animate_shot_i2v(
                                shot_ff_local,
                                _eng.directed_action(shot),
                                _shot_aspect_label(cfg),
                                dur_s,
                                _eng.shot_settings(cli_st, shot),
                                gen,
                                dialogue=shot_dial,
                                acting=str(shot.get("acting") or ""),
                                other_cast=list(shot.get("cast") or []),
                                sfx=str(shot.get("sfx") or ""),
                                voice_space=str(shot.get("voice_space") or ""),
                                preset=str(cfg.get("preset_key") or "live_action_drama"),
                                motion=str(shot.get("motion") or ""),
                                has_bgm=bool(cfg.get("bgm")),
                                upscale=False,
                                ref_image_paths=ref_paths,
                                ref_image_labels=ref_labels,
                                scene_ref_path=shot_sc_local,
                                last_frame_path=shot_lf_local,
                                shot_scale=str(shot.get("shot_scale") or ""),
                            )
                            log(f"shot{index:02d}: 云端路由生成完成 ({cli_src})")
                            if is_qc_failed_source(cli_src) and not qc_report_path(gen).is_file():
                                write_qc_report(gen, {
                                    "shot": index, "passed": False, "source": cli_src,
                                    "review_pending": "+pending!" in cli_src,
                                })
                        else:
                            if stage and stage != "generate" and cfg.get("free_vram_between_stages"):
                                client.free()
                            stage = "generate"
                            n_cand = max(1, int(cfg.get("candidates", 1)))
                            shot_first_frame = prev_first
                            shot_first_local = None
                            if shot.get("first_frame"):
                                ff_path = resolve_shot_asset(shot["first_frame"], args.config)
                                if ff_path.is_file():
                                    ff_aligned = vid.normalize_first_frame_image(
                                        ffmpeg, ff_path,
                                        workdir / "video" / f"{cfg['title']}_shot{index:02d}_ff_aligned.jpg",
                                        int(cfg["width"]), int(cfg["height"]), ffprobe=ffprobe,
                                    )
                                    shot_first_local = ff_aligned
                                    if ff_aligned not in uploaded:
                                        uploaded[ff_aligned] = client.upload(ff_aligned)["name"]
                                    shot_first_frame = uploaded[ff_aligned]
                            shot_last_frame = None
                            if shot.get("last_frame"):
                                lf_path = resolve_shot_asset(shot["last_frame"], args.config)
                                if lf_path.is_file():
                                    lf_aligned = vid.normalize_first_frame_image(
                                        ffmpeg, lf_path,
                                        workdir / "video" / f"{cfg['title']}_shot{index:02d}_lf_aligned.jpg",
                                        int(cfg["width"]), int(cfg["height"]), ffprobe=ffprobe,
                                    )
                                    if lf_aligned not in uploaded:
                                        uploaded[lf_aligned] = client.upload(lf_aligned)["name"]
                                    shot_last_frame = uploaded[lf_aligned]
                            shot_voice_refs = None
                            shot_voice_local = None
                            shot_run = shot
                            use_models = models
                            raw_vrefs = shot.get("voice_ref")
                            spk_nm = _shot_speaker(shot)
                            if not raw_vrefs and spk_nm and spk_nm in runtime_voice_refs:
                                vp_anchor = Path(runtime_voice_refs[spk_nm])
                                if vp_anchor.is_file():
                                    shot_voice_local = vp_anchor
                                if has_ref2va_backend:
                                    raw_vrefs = str(vp_anchor)
                            if raw_vrefs and (has_ref2va_backend or shot.get("voice_ref")):
                                vref_list = [raw_vrefs] if isinstance(raw_vrefs, (str, Path)) else list(raw_vrefs)
                                up_vrefs = []
                                for vr in vref_list:
                                    vp = resolve_shot_asset(str(vr), args.config)
                                    if vp.is_file():
                                        if shot_voice_local is None:
                                            shot_voice_local = vp
                                        if vp not in uploaded:
                                            uploaded[vp] = client.upload(vp)["name"]
                                        up_vrefs.append(uploaded[vp])
                                if up_vrefs:
                                    shot_voice_refs = up_vrefs
                                    shot_run = _inject_audio_ref_prompt(shot)
                                    if ref2va_models:
                                        use_models = ref2va_models
                            if n_cand == 1:
                                generate_shot(client, cfg, use_models, index, shot_run, lengths[index - 1], gen,
                                              ref_names=per_shot_refs[index - 1],
                                              first_frame=shot_first_frame, ffmpeg=ffmpeg,
                                              ref_audio_names=shot_voice_refs,
                                              last_frame=shot_last_frame,
                                              first_frame_local=shot_first_local,
                                              ref_local_items=per_shot_local_refs[index - 1],
                                              voice_ref_local=shot_voice_local)
                            else:
                                # 候选之间只换 seed(基准 + k*7919,质数避免撞上别的镜的种子),
                                # 所以重跑能复现同一批候选,改 pick 不需要重新生成。
                                base_seed = shot_run.get("seed", 1000 + index)
                                candidates = {}
                                for k in range(1, n_cand + 1):
                                    cand = gen.with_name(f"{cfg['title']}_shot{index:02d}_c{k}.mp4")
                                    candidates[k] = cand
                                    if cache.check(cand, digest((base_key, k))):
                                        continue
                                    variant = dict(shot_run, seed=base_seed + (k - 1) * 7919)
                                    try:
                                        generate_shot(client, cfg, use_models, index, variant,
                                                      lengths[index - 1], cand,
                                                      ref_names=per_shot_refs[index - 1],
                                                      first_frame=shot_first_frame, ffmpeg=ffmpeg,
                                                      ref_audio_names=shot_voice_refs,
                                                      last_frame=shot_last_frame,
                                                      first_frame_local=shot_first_local,
                                                      ref_local_items=per_shot_local_refs[index - 1],
                                                      voice_ref_local=shot_voice_local)
                                    except ShotQCFailed as exc:
                                        log(f"  [qc] 候选 {k} 未入选：{exc}")
                                        continue
                                    cache.commit(cand)
                                valid = {k: c for k, c in candidates.items() if c in cache.valid}
                                if not valid or (pick is not None and pick not in valid):
                                    blocked_shots.append(f"shot{index:02d} 没有可用的指定候选或通过质检的素材")
                                    prev_first = None
                                    continue
                                if pick is None:
                                    pick = _best_qc_candidate(valid, shot=shot)
                                    log(f"  [qc] shot{index:02d} 按质检结果自动选用第 {pick} 个候选")
                                chosen = valid[pick]
                                if chosen in cache.valid:
                                    shutil.copyfile(chosen, gen)
                                    if chosen.with_suffix(".qc.json").is_file():
                                        shutil.copyfile(chosen.with_suffix(".qc.json"), gen.with_suffix(".qc.json"))
                                    log(f"shot{index:02d}: {n_cand} 个候选已出,选用第 {pick} 个"
                                        f"(改 pick 换一个,不用重跑生成)")
                            # 自动声纹锚点提取：角色首次在 H3 开口说话时，截出干净声纹供后续镜头自动 ref2va 锁定
                            if (
                                cfg.get("auto_voice_anchor", True)
                                and has_ref2va_backend
                                and spk_nm
                                and spk_nm not in runtime_voice_refs
                                and ready(gen)
                                and not collect_qc_failures([gen], shot=shot)
                            ):
                                anchor_wav = workdir / "voice_refs" / f"{spk_nm}.wav"
                                if vid.extract_voice_anchor(ffmpeg, gen, anchor_wav, ffprobe=ffprobe):
                                    runtime_voice_refs[spk_nm] = anchor_wav
                                    log(f"  [声纹锚点] 已自动锁定角色「{spk_nm}」原声 -> {anchor_wav.name}（后续镜头自动 ref2va 锁声线）")
                    cache.commit(gen)
                    if not guard_qc(index, gen):
                        prev_first = None
                        continue
                if gen not in cache.valid:
                    continue
                if lip and want("lips") and not cache.check(
                    lips, cache.downstream("lips", gen, [shot.get("speaker_side"), shot.get("dialogue"),
                                                       shot.get("speaker_box"), shot.get("other_boxes"),
                                                       shot.get("speaker_look"), shot.get("seed"),
                                                       audio_sigs.get(index)]),
                    selected=selected, required=reviewed_cli,
                ) and selected:
                    if stage and stage != "lips" and cfg.get("free_vram_between_stages"):
                        client.free()   # 单卡:先把 H3 的 20G 卸掉再上 Wan2.1-14B
                    stage = "lips"
                    cur_gen_dur = shot_duration(gen)
                    lip_audio, req_vid_dur, _ = prepare_lipsync_shot_audio(
                        workdir, index, dial_lines, dial_files, ffmpeg, ffprobe,
                        shot_dur=cur_gen_dur,
                    )
                    if lip_audio:
                        lip_src_video = gen
                        if bool(cfg.get("adapt_video_to_speech", True)) and cur_gen_dur > 0.2 and req_vid_dur > cur_gen_dur + 0.08:
                            adapt_path = workdir / "video" / f"{cfg['title']}_shot{index:02d}_adapt.mp4"
                            lip_src_video, new_ad_dur, ad_meta = vid.adapt_clip_duration_to_speech(
                                ffmpeg, ffprobe, gen, adapt_path, req_vid_dur,
                                crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                                threads=int(cfg.get("encode_threads", 1)),
                            )
                            if ad_meta.get("adapted"):
                                log(f"  [声画自适应] shot{index:02d} 画面 {cur_gen_dur:.2f}s -> {new_ad_dur:.2f}s 匹配台词（缓速 {ad_meta.get('slowdown')}x）")
                        lips_shot(
                            client, cfg, shot, index, lip_src_video, lip_audio, lips, ffmpeg, ffprobe,
                            speaker_side=str(shot.get("speaker_side") or ""),
                        )
                        cache.commit(lips)
                    else:
                        no_lip_audio.add(index)
                        log(f"  ! shot{index:02d} 取不到对白音频,跳过口型,用原 gen")
                        lip = False
                        source_for_up = gen
                        target = up if do_upscale else gen
                if (do_upscale and want("upscale") and source_for_up in cache.valid
                        and not cache.check(up, cache.downstream("upscale", source_for_up), selected=selected)
                        and selected):
                    if stage and stage != "upscale" and cfg.get("free_vram_between_stages"):
                        client.free()
                    stage = "upscale"
                    upscale_shot(client, cfg, models, index, source_for_up, up, ffmpeg=ffmpeg)
                    cache.commit(up)
                # 只有本趟确实把该镜推到最终产物了才算"完成"。按阶段跑时,
                # 生成趟结束时 target(up) 还不存在,不能在这里报完成、也不能记时长。
                if target in cache.valid:
                    actual_dur[index - 1] = shot_duration(target)
                    log(f"shot{index:02d}: 完成 -> {target.name}({actual_dur[index - 1]:.2f}s)")
                elif phase:
                    log(f"shot{index:02d}: {phase} 完成")
                if link_frames and want("generate") and client is not None:
                    prev_first = refresh_link_frame(client, ffmpeg, workdir, cfg["title"],
                                                    index, gen, force=not hit)
            except (ComfyError, vid.FFmpegError) as e:
                log(f"shot{index:02d}: 失败,跳过 —— {e}")
            except KeyboardInterrupt:
                if client is not None:
                    client.interrupt()
                sys.exit("\n已中断(ComfyUI 队列也已通知取消)。重跑会从断点接着来。")

    # 按阶段各扫一趟:先把所有镜生成完,再统一口型,最后统一超分。
    # 单卡上每次换阶段都要卸一个模型再从盘读另一个,实测生成耗时逐镜递增
    # 74s -> 112s -> 137s(8 镜要付 7 次 21G 重载)。按阶段跑只各加载一次。
    # 语义等价、断点续跑不受影响;stage_major: false 回到按镜顺序。
    if cfg.get("stage_major", True):
        for ph in ("generate", "lips", "upscale"):
            if ph == "lips" and not do_lips:
                continue
            if ph == "upscale" and not do_upscale:
                continue
            log(f"=== 阶段:{ph} ===")
            prev_first = None       # 每趟重新累积首尾帧衔接
            _run_phase(ph)
            require_review()
    else:
        _run_phase(None)
        require_review()

    segments, kept_durations, kept_shot_indices, subtitles, subtitle_shot_indices, clock = [], [], [], [], [], 0.0
    shot_starts = {}
    trim_dead_air = bool(cfg.get("trim_dead_air", False)) and not dial_lines
    adapt_speech = bool(cfg.get("adapt_video_to_speech", True)) and bool(dial_lines)
    for index, shot in enumerate(shots, 1):
        gen = workdir / "video" / f"{cfg['title']}_shot{index:02d}_gen.mp4"
        lips = workdir / "video" / f"{cfg['title']}_shot{index:02d}_lips.mp4"
        up = workdir / "up" / f"{cfg['title']}_shot{index:02d}_up.mp4"
        lip = is_lip(shot)
        path = up if do_upscale else (lips if lip and index not in no_lip_audio else gen)
        if path not in cache.valid:
            if index in wanted:
                sys.exit(f"shot{index:02d}: 当前版本缺少有效产物，拒绝拼接旧片或残片")
            continue
        ts_cut = max(0.0, float(shot.get("trim_start") or 0.0))
        te_cut = max(0.0, float(shot.get("trim_end") or 0.0))
        if ts_cut > 0.01 or te_cut > 0.01:
            bound_path = workdir / "video" / f"{cfg['title']}_shot{index:02d}_cut.mp4"
            cut_p, cut_dur, did_cut = vid.trim_clip_bounds(
                ffmpeg, path, bound_path, trim_start=ts_cut, trim_end=te_cut, ffprobe=ffprobe,
                crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                threads=int(cfg.get("encode_threads", 1)),
            )
            if did_cut:
                log(f"  [首尾裁帧] shot{index:02d} 裁头 {ts_cut:.2f}s / 裁尾 {te_cut:.2f}s -> {cut_dur:.2f}s")
                path = cut_p
                actual_dur[index - 1] = cut_dur
        ov_raw = str(shot.get("product_overlay") or "").strip()
        if ov_raw:
            ov_p = resolve_shot_asset(ov_raw, args.config)
            if ov_p and ov_p.is_file():
                ov_out = workdir / "video" / f"{cfg['title']}_shot{index:02d}_ov.mp4"
                ov_done, did_ov = vid.apply_product_overlay(
                    ffmpeg, path, ov_p, ov_out,
                    position=str(shot.get("product_overlay_pos") or "bottom_right"),
                    ffprobe=ffprobe,
                    crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                    threads=int(cfg.get("encode_threads", 1)),
                )
                if did_ov:
                    log(f"  [产品叠加] shot{index:02d} 已像素级合成 {ov_p.name} ({shot.get('product_overlay_pos') or 'bottom_right'})")
                    path = ov_done
        ep_bpm = max(0.0, float(cfg.get("bpm") or 0.0))
        if ep_bpm > 0.0 and not str(shot.get("dialogue") or "").strip() and not protected_timing(shot):
            cur_d = float(actual_dur[index - 1] or vid.probe_duration(path, ffmpeg, ffprobe) or 0.0)
            snap_d = vid.snap_duration_to_bpm(cur_d, ep_bpm, max_sec=cur_d, trim_only=True)
            if cur_d > 0.5 and snap_d < cur_d - 0.08:
                bpm_path = workdir / "video" / f"{cfg['title']}_shot{index:02d}_bpm.mp4"
                bpm_p, bpm_dur, did_bpm = vid.trim_clip_bounds(
                    ffmpeg, path, bpm_path, trim_start=0.0, trim_end=max(0.0, cur_d - snap_d), ffprobe=ffprobe,
                    crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                    threads=int(cfg.get("encode_threads", 1)),
                )
                if did_bpm:
                    log(f"  [BPM踩点] shot{index:02d} 按 {ep_bpm:.0f} BPM 对齐 {cur_d:.2f}s -> {bpm_dur:.2f}s")
                    path = bpm_p
                    actual_dur[index - 1] = bpm_dur
        sub = shot.get("subtitle") or _dialogue_subtitle_text(shot)
        if trim_dead_air and sub and not protected_timing(shot) and vid.has_audio(path, ffmpeg, ffprobe):
            trim_path = workdir / "video" / f"{cfg['title']}_shot{index:02d}_trim.mp4"
            trimmed, new_dur, did_trim = vid.trim_clip_dead_air(
                ffmpeg, path, trim_path, ffprobe=ffprobe,
                crf=cfg.get("crf", 18), preset=cfg.get("preset", "medium"),
                threads=int(cfg.get("encode_threads", 1)),
            )
            if did_trim:
                log(f"  [自然剪辑] shot{index:02d} 裁去首尾 AI 发呆留白 -> {new_dur:.2f}s")
                path = trimmed
                dur = new_dur
            else:
                dur = actual_dur[index - 1] or new_dur
        else:
            dur = actual_dur[index - 1] or vid.probe_duration(path, ffmpeg, ffprobe)
        if adapt_speech and dur > 0.2:
            _, req_dur, _ = prepare_lipsync_shot_audio(
                workdir, index, dial_lines, dial_files, ffmpeg, ffprobe, shot_dur=dur,
            )
            if req_dur > dur + 0.08:
                adapt_path = workdir / "video" / f"{cfg['title']}_shot{index:02d}_adapt.mp4"
                adapted_p, new_ad_dur, ad_meta = vid.adapt_clip_duration_to_speech(
                    ffmpeg, ffprobe, path, adapt_path, req_dur,
                    crf=int(cfg.get("crf", 18)), preset=str(cfg.get("preset", "medium")),
                    threads=int(cfg.get("encode_threads", 1)),
                )
                if ad_meta.get("adapted"):
                    log(f"  [声画自适应] shot{index:02d} 画面 {dur:.2f}s -> {new_ad_dur:.2f}s 完整承接配音")
                    path = adapted_p
                    dur = new_ad_dur
        segments.append(path.relative_to(workdir).as_posix())
        kept_durations.append(dur)
        kept_shot_indices.append(index)
        shot_starts[index] = clock
        if sub:
            if not dial_lines and vid.has_audio(path, ffmpeg, ffprobe):
                from filmkit.pipeline.audio_sync import align_clauses_to_audio, detect_speech_window
                aligned = align_clauses_to_audio(
                    ffmpeg, path, dur, expected_line=sub, offset=clock,
                )
                if aligned:
                    for al_entry in aligned:
                        subtitles.append(al_entry)
                        subtitle_shot_indices.append(index)
                else:
                    sp_st, sp_en, _ = detect_speech_window(ffmpeg, path, dur)
                    subtitles.append((clock + sp_st, clock + sp_en, sub))
                    subtitle_shot_indices.append(index)
            else:
                subtitles.append((clock + 0.14, clock + dur - 0.12, sub))
                subtitle_shot_indices.append(index)
        clock += dur

    if not segments:
        sys.exit("没有可拼接的片段。")
    partial = len(segments) < len(shots)
    if partial:
        log(f"  ! 只有 {len(segments)}/{len(shots)} 镜可用，仅输出局部预览，保留原成片及字幕。")

    # 对白混音:用各镜**实际**时长定位每句,别让声音溢出到下一镜的脸
    dialogue_builder = None
    subtitle_pauses = None
    if dial_lines:
        def dialogue_builder(overlaps):
            return build_dialogue_track(dial_lines, dial_files, kept_durations, kept_shot_indices,
                                        workdir, ffmpeg, ffprobe, cut_overlaps=overlaps,
                                        shot_gains={i: shots[i - 1].get("audio_gain") for i in kept_shot_indices})
        pause_map = collect_shot_speech_pauses(dial_lines, dial_files, kept_durations,
                                               kept_shot_indices, ffmpeg, ffprobe)
        subtitle_pauses = []
        for s_idx in subtitle_shot_indices:
            info = pause_map.get(s_idx)
            if info:
                rel_pauses, _off, _eff = info
                subtitle_pauses.append([shot_starts[s_idx] + t for t in rel_pauses])
            else:
                subtitle_pauses.append([])
    elif subtitle_shot_indices:
        # 原生音画模式（如 Gemini Omni / MiniMax-H3）：直接对每镜原生音轨检测 220–3200Hz 人声气口停顿，实现字幕卡点吸附
        from filmkit.pipeline.audio_sync import detect_vocal_intervals
        seg_by_idx = dict(zip(kept_shot_indices, segments))
        subtitle_pauses = []
        for s_idx in subtitle_shot_indices:
            rel_seg = seg_by_idx.get(s_idx)
            seg_path = (workdir / rel_seg) if rel_seg else None
            if seg_path and seg_path.is_file() and vid.has_audio(seg_path, ffmpeg, ffprobe):
                _, pauses = detect_vocal_intervals(ffmpeg, seg_path)
                if not pauses:
                    pauses = detect_speech_pauses(ffmpeg, seg_path, noise_db=-30.0, min_dur=0.18)
                subtitle_pauses.append([shot_starts[s_idx] + t for t in pauses])
            else:
                subtitle_pauses.append([])

    from filmkit.pipeline.render_cache import publish_verified
    staging_stem = f".render-{uuid.uuid4().hex}"
    try:
        out = assemble(cfg, workdir, ffmpeg, ffprobe, segments, kept_durations, subtitles,
                       staging_stem=staging_stem,
                       dialogue_builder=dialogue_builder, subtitle_pauses=subtitle_pauses,
                       kept_shot_indices=kept_shot_indices)
    except vid.FFmpegError as e:
        sys.exit(str(e))

    # 出片后自动质量自检:音轨完整性(对白是否被切)+ 结尾人声截断 + 右上角 AI 生成标识
    from filmkit.pipeline.verify import verify
    label_cfg = vid.resolve_ai_label_config(cfg.get("ai_label"), text=cfg.get("ai_label_text"))
    ok, errors, warnings = verify(out, ffmpeg, ffprobe, require_ai_label=label_cfg["enabled"] or None)
    for w in warnings:
        log(f"  ! 自检 warning: {w}")
    if not ok or errors:
        for e in errors:
            log(f"  ! 自检 FAIL: {e}")
        for ext in ("mp4", "ass", "srt", "ai_label.json"):
            (workdir / f"{staging_stem}.{ext}").unlink(missing_ok=True)
        sys.exit("成片自检未通过,修复后重跑(镜头产物都在,只重做拼接)。")
    dest_stem = cfg["title"] + ("_partial" if partial else "")
    out = publish_verified(out, workdir / f"{dest_stem}{'' if partial else '_final'}.mp4")
    for ext in ("ass", "srt"):
        sidecar = workdir / f"{staging_stem}.{ext}"
        if sidecar.is_file():
            sidecar.replace(workdir / f"{dest_stem}.{ext}")
    if not do_upscale and not args.proxy and not partial:
        write_record(workdir / f".{cfg['title']}.draft.json",
                     {"version": version, "film": file_digest(out)})
    log("  自检通过:可播放、音轨完整、AI 生成标识在位" + ("(有 warning,见上)" if warnings else ""))
    log(f"{'局部预览' if partial else '成片'} -> {out}  ({out.stat().st_size // 1024 // 1024}M)")
    log("=== 完成 ===")


if __name__ == "__main__":
    main()
