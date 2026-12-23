#!/usr/bin/env python3
"""v10 Real-Camera 2.0 去 AI 感实拍升级端到端回归测试：
1) 真人预设去磨皮/瓷白词，切换 ARRI/Sony FX6 实拍肌理与故事驱动光影（兼容 R-STORY-DRIVEN-LIGHTING）
2) AI 拆镜注入 [Natural Live-Action De-AI Directing Rules] + 保留 [Story-Driven Lighting & Visual Atmosphere]
3) H3 实拍默认关闭逐镜随机 AI 配乐（纯现场人声 + 环境声），启用有机手持呼吸运镜
4) 无暗角自然胶片收口 resolve_film_finish_filter("natural") + 连续片场底噪 concat_audio(room_tone=True)
5) 安全去首尾 AI 发呆留白 trim_clip_dead_air()（对白镜裁去长尾发呆、纯空镜与紧凑镜零损耗跳过）
6) Studio 编译预设映射（真人 -> natural / room_tone / trim_dead_air；悬疑漫剧 -> cinematic）+ 渲染脚本声纹锚点调用签名防回归
"""
from __future__ import annotations

import ast
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline.assemble import assemble
from filmkit.pipeline.verify import verify
from filmkit.serve import engines
from filmkit.serve.studio_store import StudioStore


def test_natural_live_action_presets_and_h3_prompt():
    # 1) 真人预设不走极端假面塑料词，也不触发 R-STORY-DRIVEN-LIGHTING 禁用词，且现代预设默认提供清透自然光影（不再硬塞 35mm 颗粒与显毛孔）
    forbidden_tokens = (
        "porcelain-ivory skin",
        "studio butterfly beauty",
        "luminous smooth fair complexion",
        "bright high-key luminous",
    )
    for key in ("live_action_drama", "urban_romance", "costume_drama"):
        st = engines.PROJECT_PRESETS[key]["style"]
        low = st.lower()
        for bad in forbidden_tokens:
            assert bad not in low, f"{key} preset still contains forbidden token {bad!r}"
        assert "live-action" in low and "skin" in low, f"{key} missing live-action skin cues"
        assert "35mm film grain" not in low, f"{key} should not hardcode 35mm film grain"

    # 2) AI 拆镜同时包含剧情驱动光影规则与去 AI 感实拍导演规则
    captured: dict[str, str] = {}

    def _fake_openai_storyboard(prompt: str, settings: dict):
        captured["prompt"] = prompt
        return "mock-model", {"style": "", "voices": {}, "shots": [{"prompt": "test", "duration": 4.0}]}

    with patch.object(engines, "_call_openai_compat_storyboard", side_effect=_fake_openai_storyboard):
        engines.run_ai_breakdown(
            "测试剧情", 3, [], "h3", "vertical",
            {"llm_provider": "openai_compat", "llm_base_url": "http://mock", "llm_api_key": "k"},
            preset="live_action_drama",
        )
    bd_prompt = captured.get("prompt", "")
    assert "[Story-Driven Lighting & Visual Atmosphere]" in bd_prompt
    assert "[Natural Live-Action Directing Rules]" in bd_prompt
    assert "[Bright High-Key Visual Lighting Rule" not in bd_prompt

    # 3) H3 实拍 Prompt 默认禁止逐镜随机 AI 配乐、使用有机手持呼吸运镜
    p_live = engines.build_h3_multimodal_prompt(
        "Over-the-shoulder candid conversation in an apartment living room",
        style=engines.PROJECT_PRESETS["live_action_drama"]["style"],
        shot_scale="ots",
        camera_angle="eye_level",
        motion="zoom_in",
        dialogue="林晚：房本在我包里，你自己看清楚。",
        acting="克制冷静，带一点疲惫的讽刺",
        preset="live_action_drama",
        has_first_frame=True,
        has_bgm=False,
    )
    assert "non_diegetic_music: None. Zero background music" in p_live, p_live
    assert "handheld" in p_live.lower(), p_live

    p_bgm = engines.build_h3_multimodal_prompt(
        "Close-up reaction",
        dialogue="林晚：走吧。",
        preset="live_action_drama",
        has_bgm=True,
    )
    assert "non_diegetic_music: N/A" in p_bgm
    print("[PASS] natural live-action presets, breakdown rules & pure live-set H3 prompt verified")


def test_natural_optical_finish_room_tone_and_dead_air_trim_e2e():
    # 1) 光学收口模式映射：natural 不带 vignette，cinematic 保留 vignette，False/off 关闭
    f_nat = vid.resolve_film_finish_filter("natural")
    assert f_nat and "noise=" in f_nat and "vignette" not in f_nat, f_nat
    f_cin = vid.resolve_film_finish_filter("cinematic")
    assert f_cin and "vignette=" in f_cin, f_cin
    assert vid.resolve_film_finish_filter(False) is None
    assert vid.resolve_film_finish_filter("off") is None

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)

        # 2) trim_clip_dead_air：构造「0.45s 静音前摇 + 1.8s 语音 + 2.75s 末尾发呆」= 5.0s 片段
        stare_mp4 = work / "stare.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=5.0",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=0.45",
            "-f", "lavfi", "-i", "sine=frequency=340:sample_rate=48000:duration=1.80",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=2.75",
            "-filter_complex", "[1:a][2:a][3:a]concat=n=3:v=0:a=1[a]",
            "-map", "0:v", "-map", "[a]",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "5.0",
            str(stare_mp4),
        ])
        trimmed_path, trimmed_dur, did_trim = vid.trim_clip_dead_air(
            ffmpeg, stare_mp4, work / "stare_trim.mp4", ffprobe=ffprobe,
        )
        assert did_trim is True, "Long trailing dead-air clip must be trimmed"
        assert trimmed_path == work / "stare_trim.mp4" and trimmed_path.is_file()
        assert 2.1 <= trimmed_dur <= 3.1, f"Expected trimmed duration ~2.4s, got {trimmed_dur:.2f}s"

        # 纯静默空镜不得被裁毁
        silent_mp4 = work / "silent_est.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=3.5",
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000:duration=3.5",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "3.5",
            str(silent_mp4),
        ])
        s_out, s_dur, s_did = vid.trim_clip_dead_air(
            ffmpeg, silent_mp4, work / "silent_trim.mp4", ffprobe=ffprobe,
        )
        assert s_did is False and s_out == silent_mp4 and s_dur >= 3.4

        # 全程紧致有声片段零损耗跳过
        tight_mp4 = work / "tight.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=2.6",
            "-f", "lavfi", "-i", "sine=frequency=320:sample_rate=48000:duration=2.6",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "2.6",
            str(tight_mp4),
        ])
        t_out, _t_dur, t_did = vid.trim_clip_dead_air(
            ffmpeg, tight_mp4, work / "tight_trim.mp4", ffprobe=ffprobe,
        )
        assert t_did is False and t_out == tight_mp4

        # 3) assemble 端到端走 natural 光学收口 + 连续片场环境底噪 + verify 自检通过
        cfg = {
            "title": "natural_e2e",
            "width": 288,
            "height": 512,
            "fps": 24,
            "export_profile": "clean_film",
            "subtitle_preset": "cinema_sub",
            "transition": "cut",
            "audio_mode": "native",
            "film_finish": "natural",
            "natural_audio_glue": True,
            "shots": [{"dialogue": "林晚：房本在我手里。"}, {"dialogue": "周明远：不可能。"}],
        }
        out = assemble(
            cfg, work, ffmpeg, ffprobe,
            segments=["stare_trim.mp4", "tight.mp4"],
            durations=[trimmed_dur, 2.6],
            subtitles=[(0.12, max(0.6, trimmed_dur - 0.15), "林晚：房本在我手里。"), (trimmed_dur + 0.12, trimmed_dur + 2.4, "周明远：不可能。")],
        )
        assert out.is_file() and out.stat().st_size > 20_000
        ok, errs, _warns = verify(out, ffmpeg, ffprobe)
        assert ok, f"Natural realism assemble verify failed: {errs}"
    print("[PASS] natural optical finish, room-tone audio glue & dead-air trim E2E verified")


def test_studio_store_natural_realism_defaults_and_voice_anchor_scripts():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = StudioStore(root / "studio.db")
        try:
            # 真人短剧 -> natural + room_tone + trim_dead_air
            p_live = store.create_project("实拍去AI测试", preset="live_action_drama")
            e_live = store.create_episode(p_live["id"], "第1集", engine="h3")
            store.replace_episode_shots(e_live["id"], [{"duration": 4.0, "dialogue": "林晚：开拍。", "prompt": "shot 1"}])
            cfg_live, _ = store.compile_episode_config(root, e_live["id"])
            assert cfg_live["film_finish"] == "natural"
            assert cfg_live["natural_audio_glue"] is True
            assert cfg_live["trim_dead_air"] is True

            # 暗黑悬疑漫剧 -> cinematic + 关闭自然底噪与去发呆剪辑
            p_anime = store.create_project("暗黑国漫测试", preset="suspense_anime")
            e_anime = store.create_episode(p_anime["id"], "第1集", engine="h3")
            store.replace_episode_shots(e_anime["id"], [{"duration": 4.0, "dialogue": "顾渊：别开门。", "prompt": "shot 1"}])
            cfg_anime, _ = store.compile_episode_config(root, e_anime["id"])
            assert cfg_anime["film_finish"] == "cinematic"
            assert cfg_anime["natural_audio_glue"] is False
            assert cfg_anime["trim_dead_air"] is False
        finally:
            store.close()

    # 校验所有 render_*.py 中 extract_voice_anchor 调用签名合法（杜绝 max_sec= 错参回归）
    for script in sorted((ROOT / "scripts").glob("render_*.py")):
        tree = ast.parse(script.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "extract_voice_anchor":
                assert len(node.args) == 3, f"{script.name}:{node.lineno} extract_voice_anchor must take 3 positional args (ffmpeg, src, dst)"
                bad_kw = [kw.arg for kw in node.keywords if kw.arg not in ("start", "duration", "ffprobe")]
                assert not bad_kw, f"{script.name}:{node.lineno} invalid extract_voice_anchor kwargs: {bad_kw}"
    print("[PASS] Studio natural-realism compile mapping & render script voice-anchor AST check verified")


def test_h3_bf16_high_precision_and_768p_native():
    import json
    import threading
    import time
    import urllib.request
    from filmkit import graphs
    from filmkit.serve import compute
    from filmkit.serve.server import FilmServer

    # 1) 验证 Colab 高精模型包与 SafeSageAttention 装机脚本
    resolved = compute.resolve_bundle_items(["h3_bf16", "h3_ref2va_bf16", "seedvr2_fp16"])
    rels = [r[2] for r in resolved]
    assert "diffusion_models/minimax_h3_fl2va_pruned_bf16.safetensors" in rels
    assert "diffusion_models/minimax_h3_ref2va_pruned_bf16.safetensors" in rels
    assert "text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors" in rels
    assert "vae/minimax_h3_video_vae_fp16.safetensors" in rels
    assert "vae/minimax_h3_audio_vae_fp32.safetensors" in rels

    setup_code = compute._build_setup_code(
        ["h3_bf16", "h3_ref2va_bf16", "seedvr2_fp16"],
        use_gdrive_cache=True,
        with_indextts=False,
        enable_h3_safe_sage=True,
    )
    ast.parse(setup_code)
    assert "minimax_h3_fl2va_pruned_bf16.safetensors" in setup_code
    assert "ComfyUI-MiniMaxH3-SafeSageAttention" in setup_code

    # 2) 验证 BF16 优先解析与 24G 卡 INT8/NVFP4 自动回退
    class _FakeClient:
        def __init__(self, unets, clips):
            self._unets = unets
            self._clips = clips

        def combo_options(self, node, field):
            if node == "UNETLoader":
                return list(self._unets)
            if node == "CLIPLoader":
                return list(self._clips)
            if node == "VAELoader":
                return ["minimax_h3_video_vae_fp16.safetensors", "minimax_h3_audio_vae_fp32.safetensors"]
            return []

        def has_node(self, name):
            return name in ("MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide")

    both_client = _FakeClient(
        unets=[
            "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
            "minimax_h3_fl2va_pruned_bf16.safetensors",
            "minimax_h3_ref2va_pruned_int8_convrot.safetensors",
            "minimax_h3_ref2va_pruned_bf16.safetensors",
        ],
        clips=[
            "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
            "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        ],
    )
    m_bf16, _ = graphs.resolve_all(both_client, {"engine": "h3", "diffusion": "pruned_bf16", "encoder": "int8"}, with_upscale=False)
    assert m_bf16["diffusion"] == "minimax_h3_fl2va_pruned_bf16.safetensors"
    assert m_bf16["encoder"] == "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
    assert graphs.resolve_ref2va_model(both_client, wanted="ref2va_bf16") == "minimax_h3_ref2va_pruned_bf16.safetensors"
    assert graphs.resolve_ref2va_model(both_client, wanted="ref2va_int8") == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"

    int8_only = _FakeClient(
        unets=["minimax_h3_fl2va_pruned_int8_convrot.safetensors", "minimax_h3_ref2va_pruned_int8_convrot.safetensors"],
        clips=["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"],
    )
    m_fb, _ = graphs.resolve_all(int8_only, {"engine": "h3", "diffusion": "pruned_bf16", "encoder": "int8"}, with_upscale=False)
    assert m_fb["diffusion"] == "minimax_h3_fl2va_pruned_int8_convrot.safetensors"
    assert m_fb["encoder"] == "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
    assert graphs.resolve_ref2va_model(int8_only, wanted="ref2va_bf16") == "minimax_h3_ref2va_pruned_int8_convrot.safetensors"

    # 3) 验证 768P / 576P 分辨率与 Studio 编译映射 + animate_shot_i2v 提交图参数
    assert engines.resolve_h3_dims("vertical", "768p") == (768, 1344)
    assert engines.resolve_h3_dims("landscape", "768p") == (1344, 768)
    assert engines.resolve_h3_dims("square", "768p") == (768, 768)
    assert engines.resolve_h3_dims("vertical", "576p") == (576, 1024)

    captured: dict = {}

    class _MockSubmitClient(_FakeClient):
        def __init__(self, host, timeout=60):
            super().__init__(
                unets=[
                    "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
                    "minimax_h3_fl2va_pruned_bf16.safetensors",
                ],
                clips=[
                    "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                    "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
                ],
            )

        def upload(self, path):
            return {"name": Path(path).name}

        def submit(self, graph):
            captured["graph"] = graph
            return "pid_bf16"

        def wait(self, pid, timeout=1800):
            return {"outputs": {}}

        def outputs(self, entry, kinds=()):
            return [{"filename": "out.mp4"}]

        def download(self, out, dst):
            Path(dst).write_bytes(b"fake-mp4")

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        kf = root / "kf.jpg"
        kf.write_bytes(b"jpg")
        with patch("filmkit.comfy.ComfyClient", _MockSubmitClient):
            engines.animate_shot_i2v(
                kf, "candid dialogue shot", "vertical", 4.5,
                {"comfy_host": "http://w1:8188"}, root / "out.mp4",
                dialogue="林晚：把房本拿出来。", upscale=False,
            )
        g = captured["graph"]
        assert g["1"]["inputs"]["unet_name"] == "minimax_h3_fl2va_pruned_bf16.safetensors"
        assert g["2"]["inputs"]["clip_name"] == "qwen3vl_32b_minimax_h3_int8_convrot.safetensors"
        assert g["5"]["inputs"]["width"] == 768 and g["5"]["inputs"]["height"] == 1344
        assert g["8"]["inputs"]["steps"] == 24

        # 4) 验证单张 96GB G4 / 80GB A100 跑 BF16 时自动单路防 OOM，切回 INT8 自动双路
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            def _req(method, path, body=None):
                data = json.dumps(body).encode("utf-8") if body is not None else None
                hdrs = {"Content-Type": "application/json"} if body is not None else {}
                r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
                with urllib.request.urlopen(r, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            # 模拟一台 96GB G4 双 Worker 就绪
            srv.compute._state.update({
                "status": "ready",
                "vram_total_gb": 96.0,
                "comfy_url": "http://w1:8188",
                "comfy_worker_urls": ["http://w1:8188", "http://w2:8189"],
            })
            proj = _req("POST", "/api/studio/projects", {"name": "BF16防OOM测试"})["project"]
            ep1 = _req("POST", f"/api/studio/projects/{proj['id']}/episodes", {"title": "第1集", "engine": "h3"})["episode"]
            ep2 = _req("POST", f"/api/studio/projects/{proj['id']}/episodes", {"title": "第2集", "engine": "h3"})["episode"]
            for ep in (ep1, ep2):
                sh = _req("POST", f"/api/studio/episodes/{ep['id']}/shots", {"prompt": "s1", "dialogue": "林晚：好。"})["shot"]
                rel = f"assets/kf_{ep['slug']}.jpg"
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_bytes(b"jpg")
                srv.studio.add_shot_candidate(sh["id"], path=rel, kind="image", source="test")

            cfg_bf16, _ = srv.studio.compile_episode_config(root, ep1["id"])
            assert cfg_bf16["width"] == 768 and cfg_bf16["height"] == 1344
            assert cfg_bf16["diffusion"] == "pruned_bf16" and cfg_bf16["encoder"] == "int8"

            def _fake_anim(src_img, prompt, aspect, dur, st_cfg, out_abs, **kw):
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                Path(out_abs).write_bytes(b"mp4")
                return Path(out_abs), "comfy_h3:bf16"

            with patch.object(engines, "animate_shot_i2v", side_effect=_fake_anim):
                go_bf16 = _req("POST", f"/api/studio/projects/{proj['id']}/batch-animate-episodes", {"force": True, "chain_frames": False})
                assert go_bf16["batch"]["workers"] == 1, f"96GB single GPU BF16 must guard to 1 worker: {go_bf16}"
                for _ in range(40):
                    if not _req("GET", f"/api/studio/projects/{proj['id']}/batch-animate-status")["batch"]["running"]:
                        break
                    time.sleep(0.05)

                # 切到 int8 + 576p 后：编译出 576x1024 且 96GB G4 允许 2 路并发
                _req("PUT", "/api/studio/settings", {"h3_precision": "int8", "h3_resolution": "576p"})
                cfg_int8, _ = srv.studio.compile_episode_config(root, ep1["id"])
                assert cfg_int8["width"] == 576 and cfg_int8["height"] == 1024
                assert cfg_int8["diffusion"] == "pruned_int8" and cfg_int8["encoder"] == "nvfp4"
                go_int8 = _req("POST", f"/api/studio/projects/{proj['id']}/batch-animate-episodes", {"force": True, "chain_frames": False})
                assert go_int8["batch"]["workers"] == 2, f"96GB INT8 should allow 2 workers: {go_int8}"
                for _ in range(40):
                    if not _req("GET", f"/api/studio/projects/{proj['id']}/batch-animate-status")["batch"]["running"]:
                        break
                    time.sleep(0.05)
        finally:
            srv.stop()
    print("[PASS] H3 BF16 high-precision weights, 768P native dims, 24G fallback & single-GPU OOM guard verified")


def test_chinese_viral_skit_and_localization():
    import json
    import threading
    import time
    import urllib.request
    from filmkit.publish import packager
    from filmkit.serve.server import FilmServer

    # 1) 默认预设切换为 chinese_viral_skit，且全部现代真人预设保持本土东亚审美并默认走清透白皙母带（解除单眼皮/黄皮/强哑光锁）
    keys = list(engines.PROJECT_PRESETS.keys())
    assert keys[0] == "chinese_viral_skit", f"First preset must be chinese_viral_skit, got {keys}"
    for key in ("chinese_viral_skit", "live_action_drama", "urban_romance"):
        low = engines.PROJECT_PRESETS[key]["style"].lower()
        assert "native mainland chinese" in low, f"{key} missing native mainland Chinese cue"
        assert "east asian" in low, f"{key} missing East Asian harmony cue"
        assert "luminous" in low, f"{key} missing luminous complexion cue"
        assert "monolid or inner-double eyelids" not in low, f"{key} should not hardcode monolid"
        assert engines.PROJECT_PRESETS[key].get("default_mastering") == "luminous_porcelain"

    # 2) AI 拆镜在 chinese_viral_skit 模式下注入 1-2 分钟爆梗三段式节奏与中国本土化规则
    captured_bd: dict[str, str] = {}

    def _fake_bd(prompt: str, settings: dict):
        captured_bd["prompt"] = prompt
        return "mock-model", {"style": "", "voices": {}, "shots": [{"prompt": "test", "duration": 4.0}]}

    with patch.object(engines, "_call_openai_compat_storyboard", side_effect=_fake_bd):
        engines.run_ai_breakdown(
            "公司茶水间老板画大饼反被员工整顿", 14, [], "h3", "vertical",
            {"llm_provider": "openai_compat", "llm_base_url": "http://mock", "llm_api_key": "k"},
            preset="chinese_viral_skit",
        )
    bd_p = captured_bd["prompt"]
    assert "[Chinese Character & Environment Authenticity]" in bd_p
    assert "[1-2 Minute Viral Punchline Skit Pacing (Weixin Channels High-Completion Rule)]" in bd_p
    assert "60–110 seconds" in bd_p

    # 3) H3 实拍爆梗 Prompt 默认无逐镜 AI 配乐
    h3_skit = engines.build_h3_multimodal_prompt(
        "Chinese company pantry candid OTS",
        dialogue="老王：老板，你这饼画得太圆，我都噎着了。",
        preset="chinese_viral_skit",
        has_bgm=False,
    )
    assert "non_diegetic_music: None. Zero background music" in h3_skit

    # 4) 默认建项目走 chinese_viral_skit；角色定妆图生图走中国本土化真实人物 Prompt（无 studio neutral luxury）
    captured_img: dict[str, str] = {}

    def _fake_img(prompt, aspect, ref_paths, st, out_path: Path):
        captured_img["prompt"] = prompt
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"PNG")
        return out_path, "mock_img:cn"

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            def _req(method, path, body=None):
                data = json.dumps(body).encode("utf-8") if body is not None else None
                hdrs = {"Content-Type": "application/json"} if body is not None else {}
                r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
                with urllib.request.urlopen(r, timeout=20) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            created = _req("POST", "/api/studio/projects", {"name": "茶水间爆梗"})
            assert created["project"]["preset"] == "chinese_viral_skit"
            pid = created["project"]["id"]
            cid = _req("POST", f"/api/studio/projects/{pid}/characters", {"name": "王建军", "look": "42岁普通中国中年大叔，微胖，穿深蓝夹克"})["character"]["id"]
            with patch.object(engines, "generate_image_asset", side_effect=_fake_img):
                _req("POST", f"/api/studio/characters/{cid}/generate-ref", {})
            cp = captured_img["prompt"].lower()
            assert "east asian" in cp and "luminous translucent complexion" in cp, cp
            assert "zero beauty-filter" not in cp, cp
            assert "studio neutral luxury" not in cp, cp
        finally:
            srv.stop()

    # 5) 视频号分发默认兜底标签不含短剧高敏词，符合 1-2 分钟爆梗生活化口径
    assert "爆梗" in packager.PLATFORMS["weixin_channels"]["style_hint"]
    assert packager.WEIXIN_SAFE_FALLBACK_TAGS == ("生活日常", "搞笑反转", "AI影像")
    for tag in packager.WEIXIN_SAFE_FALLBACK_TAGS:
        assert not packager._is_weixin_forbidden_tag(tag)

    # 6) 爆梗段子轻综艺去短剧指纹模式（viral_skit + skit_variety + 30fps + 顶部贴条 + 片尾全篇完闭环 + 净身元数据）
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = StudioStore(root / "studio.db")
        try:
            p_skit = store.create_project("家宴催婚反杀，亲妈直接拍钱", preset="chinese_viral_skit")
            e_skit = store.create_episode(p_skit["id"], "家宴催婚反杀", engine="h3")
            assert e_skit["export_profile"] == "viral_skit", e_skit
            assert e_skit["subtitle_preset"] == "skit_variety", e_skit
            store.replace_episode_shots(e_skit["id"], [{"duration": 4.0, "dialogue": "陈宇：我做了份招标。", "prompt": "shot 1"}])
            cfg_skit, _ = store.compile_episode_config(root, e_skit["id"])
            assert cfg_skit["export_profile"] == "viral_skit"
            assert cfg_skit["subtitle_preset"] == "skit_variety"
            assert cfg_skit["output_fps"] == 30
            assert cfg_skit["top_badge"] == "家宴催婚反杀"
            assert "全篇完" in cfg_skit["outro_badge"]
        finally:
            store.close()

        # 端到端压制验证 30fps + TopSkitBadge + OutroStamp + 净身元数据
        work = root / "skit_e2e"
        work.mkdir(parents=True, exist_ok=True)
        seg1 = work / "s1.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=4.0",
            "-f", "lavfi", "-i", "sine=frequency=320:sample_rate=48000:duration=4.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", "4.0", str(seg1),
        ])
        out = assemble(
            {
                "title": "skit_e2e",
                "width": 288,
                "height": 512,
                "fps": 24,
                "output_fps": 30,
                "export_profile": "viral_skit",
                "subtitle_preset": "skit_variety",
                "top_badge": "家宴催婚反杀实录",
                "outro_badge": "终极赢家：亲妈 · 全篇完",
                "transition": "cut",
                "audio_mode": "native",
                "film_finish": "natural",
                "natural_audio_glue": True,
                "shots": [{"dialogue": "陈宇：我专门做了份招标。"}],
            },
            work, ffmpeg, ffprobe,
            segments=["s1.mp4"], durations=[4.0],
            subtitles=[(0.12, 3.6, "陈宇：我专门做了份招标。")],
        )
        assert out.is_file() and out.stat().st_size > 20_000
        ok, errs, _ = verify(out, ffmpeg, ffprobe)
        assert ok, f"viral_skit assemble verify failed: {errs}"
        import subprocess
        probe = json.loads(subprocess.check_output([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(out)], text=True))
        vstream = next(st for st in probe["streams"] if st.get("codec_type") == "video")
        assert vstream.get("r_frame_rate") == "30/1", f"Expected 30fps output, got {vstream.get('r_frame_rate')}"
        ass_txt = (work / "skit_e2e.ass").read_text(encoding="utf-8")
        assert "TopSkitBadge" in ass_txt and "OutroStamp" in ass_txt and "全篇完" in ass_txt
    print("[PASS] R-WEIXIN-VIRAL-SKIT-CN (1-2min viral skit + mainland Chinese localization + anti-drama 30fps packaging) verified")


if __name__ == "__main__":
    test_natural_live_action_presets_and_h3_prompt()
    test_natural_optical_finish_room_tone_and_dead_air_trim_e2e()
    test_studio_store_natural_realism_defaults_and_voice_anchor_scripts()
    test_h3_bf16_high_precision_and_768p_native()
    test_chinese_viral_skit_and_localization()
    print("ALL V10 NATURAL REALISM TESTS PASSED!")
