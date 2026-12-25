#!/usr/bin/env python3
"""FilmKit v5.11.5 深度去负优化回归测试（Worker 3 · Cinema Prompt, WritersRoom & Studio）。

严格零 Pillow 依赖（仅用 ffmpeg + cv2），覆盖全部 9 项修复：
1) 演播台快封帧率统一（消除 24->30->24）、concat_audio 无损 .wav、scene_color_match 默认 False、合集按源片/配置帧率输出；
2) 演播台连续性注入剥离中文伏笔账本、老库一次性幂等迁移、默认 trim_dead_air=False / film_finish="none" / 动漫不落 natural_doc、SeedVR2 默认不落盘未用 .latent；
3) 演播台 H3 单拍首帧 first_frame_only 对齐 CLI + 布光锁、H3 角色 LoRA 两条链全打通、non_diegetic_music 去 N/A、短镜允许 56/73/90/107f、upscale_crf=14；
4) generate_scene_first_frame 清除雨夜/城墙/狙击枪硬编码与 t=0 静态图动态运镜词冲突、风格化/动漫不塞 ARRI Alexa 35；
5) plan_scene_takes / rebalance_scene_pacing 单拍下探 56/73/90/107f、低语愤怒优先判定与 natural 去重、build_cinema_h3_prompt 去 0.35s 机械催促；
6) enforce_storyboard_diversity 与 enforce_camera_choreography 去机械篡改（护 medium/eye_level、护长台词时长、特写不强加 arc_orbit、_PUSH_CLAUSE_STRIP_RE 保留宾语）；
7) lorebook.py 导出脚本默认对齐 ROOM_TONE="none" / DRAFT_TAKES=0 / TRIM_DEAD_AIR=False 及 focused_shots 73~90f 自然短镜；
8) writers_room.py 分题材去模板化、_stage_scene 尊重导演首拍、修复 JSON 示例残留与重复 key、补传 genre 并跳过 0 命中冗余 humanizer；
9) gemini_omni.py & volc_ark.py 摄影枚举转自然语言、locked_static 不拼 handheld breathing、移除无条件 wrinkles 与 0.4s 催促词。
"""
from __future__ import annotations

import ast
import http.cookiejar
import json
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook as lb
from filmkit import video as vid
from filmkit import writers_room as wr
from filmkit.serve import engines
from filmkit.serve.engine_adapters import gemini_omni, upscale as upscale_adapter, volc_ark
from filmkit.serve.routes_series_workflow import _compile_episodes_mp4
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_api import _append_continuity_hint
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_jpg(dst: Path, w: int = 384, h: int = 672, color: tuple[int, int, int] = (140, 150, 165)) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    img = np.full((h, w, 3), color, dtype=np.uint8)
    assert cv2.imwrite(str(dst), img)
    return dst


def _make_mp4(ff: str, dst: Path, *, fps: int = 24, dur: float = 2.0, size: str = "320x568", color: str = "#335577", freq: int = 330) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s={size}:r={fps}:d={dur}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-t", f"{dur:.2f}", str(dst),
    ], check=True)
    return dst


def _req(op, base: str, method: str, path: str, body: dict | None = None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    with op.open(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_item1_fast_repack_fps_lossless_wav_and_series_compile_fps() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="fk_v5115_i1_") as td:
        root = Path(td)
        # 1a) 合集导出按源片实际帧率 24fps 输出，不再硬编码 30fps
        ep1 = _make_mp4(ff, root / "ep1_24.mp4", fps=24, dur=1.2, size="320x568")
        ep2 = _make_mp4(ff, root / "ep2_24.mp4", fps=24, dur=1.2, size="320x568")
        comp24 = root / "comp_24.mp4"
        _compile_episodes_mp4(ff, fp, [ep1, ep2], comp24, aspect="vertical", transition_sec=0.1)
        assert abs(vid.probe_fps(comp24, ff, fp) - 24.0) < 0.25

        ep30 = _make_mp4(ff, root / "ep1_30.mp4", fps=30, dur=1.2, size="320x568")
        comp30 = root / "comp_30.mp4"
        _compile_episodes_mp4(ff, fp, [ep30], comp30, aspect="vertical", transition_sec=0.0)
        assert abs(vid.probe_fps(comp30, ff, fp) - 30.0) < 0.25

        # 1b) 演播台快封全程统一 24fps + 无损 .wav 音频中间轨 + scene_color_match 回退 False
        srv = FilmServer(root / "srv", port=0, workers=1, vram_check=False, auth_password="pw", log=lambda *a, **k: None)
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _req(op, base, "POST", "/api/login", {"password": "pw"})
            _, created = _req(op, base, "POST", "/api/studio/projects", {
                "name": "快封帧率测试", "preset": "live_action_drama", "aspect": "vertical",
            })
            eid = created["default_episode"]["id"]
            slug = f"{created['project']['slug']}_{created['default_episode']['slug']}"
            _, s1 = _req(op, base, "POST", f"/api/studio/episodes/{eid}/shots", {"duration": 2.0, "dialogue": "林晚：你好。", "prompt": "shot 1"})
            _, s2 = _req(op, base, "POST", f"/api/studio/episodes/{eid}/shots", {"duration": 2.0, "dialogue": "林晚：走吧。", "prompt": "shot 2"})
            c1 = f"assets/{slug}/s1.mp4"
            c2 = f"assets/{slug}/s2.mp4"
            _make_mp4(ff, srv.root / c1, fps=24, dur=2.0, color="#223344", freq=260)
            _make_mp4(ff, srv.root / c2, fps=24, dur=2.0, color="#bbaa99", freq=340)
            srv.studio.add_shot_candidate(s1["shot"]["id"], path=c1, kind="clip", source="comfy_h3:bf16")
            srv.studio.add_shot_candidate(s2["shot"]["id"], path=c2, kind="clip", source="comfy_h3:bf16")

            seen_norm_fps: list[int] = []
            seen_audio_names: list[str] = []
            orig_norm = vid.normalize_clip
            orig_ca = vid.concat_audio

            def _spy_norm(ffmpeg_b, src, dst, w, h, fps_arg, *a, **kw):
                seen_norm_fps.append(int(fps_arg))
                return orig_norm(ffmpeg_b, src, dst, w, h, fps_arg, *a, **kw)

            def _spy_ca(ffmpeg_b, workdir, segments, durations, out_name, *a, **kw):
                seen_audio_names.append(str(out_name))
                return orig_ca(ffmpeg_b, workdir, segments, durations, out_name, *a, **kw)

            with mock.patch.object(vid, "normalize_clip", side_effect=_spy_norm), \
                 mock.patch.object(vid, "concat_audio", side_effect=_spy_ca):
                code, res = _req(op, base, "POST", f"/api/studio/episodes/{eid}/fast-repack")
            assert code == 200 and res["ok"], res
            assert seen_norm_fps == [24, 24], f"快封标准化必须走 24fps，实得: {seen_norm_fps}"
            assert seen_audio_names and all(n.endswith(".wav") for n in seen_audio_names), seen_audio_names
            assert res["color_matched_segments"] == 0
            out_mp4 = srv.root / res["path"]
            assert abs(vid.probe_fps(out_mp4, ff, fp) - 24.0) < 0.25
        finally:
            srv.stop()


def test_item2_continuity_strip_ledger_legacy_migration_and_clean_defaults() -> None:
    with tempfile.TemporaryDirectory(prefix="fk_v5115_i2_") as td:
        root = Path(td)
        db = root / "studio.db"
        # 2a) 模拟老库残留旧版负优化默认（无迁移标记）
        store = StudioStore(db)
        with store._conn:
            store._conn.execute("DELETE FROM settings WHERE key='v5115_clean_defaults_migrated'")
            for k, v in (
                ("upscale_matte_blend", True),
                ("scene_color_match", True),
                ("room_tone", "auto"),
                ("film_mastering", "auto"),
            ):
                store._conn.execute(
                    "INSERT INTO settings(key, value_json) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                    (k, json.dumps(v)),
                )
        store.close()

        # 重开触发一次性迁移
        store2 = StudioStore(db)
        st2 = store2.get_settings()
        assert st2["upscale_matte_blend"] is False
        assert st2["scene_color_match"] is False
        assert st2["room_tone"] == "none"
        assert st2["film_mastering"] == "none"
        assert "v5115_clean_defaults_migrated" not in st2
        with sqlite3.connect(str(db)) as conn:
            row = conn.execute("SELECT value_json FROM settings WHERE key='v5115_clean_defaults_migrated'").fetchone()
            assert row and json.loads(row[0]) is True

        # 用户后续手动开启设置，重启后绝不被迁移覆盖（幂等）
        store2.update_settings({"scene_color_match": True, "room_tone": "auto"})
        store2.close()
        store3 = StudioStore(db)
        st3 = store3.get_settings()
        assert st3["scene_color_match"] is True and st3["room_tone"] == "auto"

        # 2b) 连续性提示词剥离中文伏笔账本，编剧室调用保留 ledger
        proj = store3.create_project("连续性测试", preset="live_action_drama")
        store3.update_project_continuity(proj["id"], {
            "time_of_day": "dusk",
            "weather": "clear sky",
            "wardrobe": {"Lin": "beige trench coat"},
            "props": {"Lin": "brass key"},
            "injuries": {"Lin": "bandaged left wrist"},
            "plot_threads": ["密室暗门未解"],
            "notes": "编剧内部备注不要给视频模型",
            "story_ledger": {
                "open_hooks": [{"id": "H01", "setup": "铜钥匙背后刻着旧厂编号", "urgency": "high"}],
                "knowledge_gaps": {"Lin": {"knows": ["印章被调包"], "blind_to": ["背后买家身份"]}},
            },
        })
        full_summary = store3.format_continuity_prompt(proj["id"], include_ledger=True)
        assert "未回收伏笔" in full_summary and "角色信息差矩阵" in full_summary and "密室暗门未解" in full_summary
        hint = _append_continuity_hint("Medium shot in office", store3, proj["id"])
        assert "dusk" in hint and "beige trench coat" in hint and "brass key" in hint and "bandaged left wrist" in hint
        for leaked in ("未回收伏笔", "角色信息差矩阵", "密室暗门未解", "编剧内部备注", "铜钥匙背后"):
            assert leaked not in hint, f"视频生成提示词不应泄露中文编剧元指令: {hint}"

        # 2c) compile_episode_config 默认对齐：trim_dead_air=False、suspense_anime 不强设 cinematic、动漫不回落 natural_doc
        assert DEFAULT_SETTINGS["h3_upscale_engine"] == "seedvr2"
        store3.update_settings({"film_mastering": "auto"})
        for preset_name in ("live_action_drama", "suspense_anime", "guofeng_xuanhuan_epic", "guofeng_3d_dark"):
            p_p = store3.create_project(f"p_{preset_name}", preset=preset_name)
            ep_p = store3.create_episode(p_p["id"], "第1集", engine="h3")
            store3.replace_episode_shots(ep_p["id"], [{"duration": 4.0, "dialogue": "林晚：开始。", "prompt": "shot 1"}])
            cfg_p, _ = store3.compile_episode_config(root, ep_p["id"])
            assert cfg_p["trim_dead_air"] is False, (preset_name, cfg_p["trim_dead_air"])
            assert cfg_p["film_finish"] == "none", (preset_name, cfg_p["film_finish"])
            assert cfg_p["film_mastering"] == "none", (preset_name, cfg_p["film_mastering"])
        store3.close()


def test_item3_h3_first_frame_only_lora_chains_music_length_and_upscale_crf() -> None:
    ff = vid.find_ffmpeg(None)
    # 3a) build_h3_multimodal_prompt has_bgm=True 不再写 N/A
    p_bgm = engines.build_h3_multimodal_prompt("Quiet look", dialogue="林晚：走吧。", has_bgm=True)
    assert "non_diegetic_music: None. Pure natural on-location sound only, zero background music." in p_bgm
    assert "non_diegetic_music: N/A" not in p_bgm

    # 3b) estimate_h3_frame_length 单拍短句与无词反应允许落到 56/73/90/107 帧
    assert engines.estimate_h3_frame_length(2.3, "走吧。", scene_mode=True) == 56
    assert engines.estimate_h3_frame_length(3.0, "签好了。", scene_mode=True) == 73
    assert engines.estimate_h3_frame_length(3.5, "这枚章是你盖的？", scene_mode=True) == 90
    assert engines.estimate_h3_frame_length(4.0, "都尉府上月换了新印。", scene_mode=True) == 107
    assert engines.estimate_h3_frame_length(2.4, "", scene_mode=True) == 56

    # 3c) upscale.py 默认传 upscale_crf=14
    with tempfile.TemporaryDirectory(prefix="fk_v5115_i3_") as td:
        tmp = Path(td)
        src_clip = _make_mp4(ff, tmp / "clip_768.mp4", fps=24, dur=1.2, size="320x568")
        up_stub = _make_mp4(ff, tmp / "clip_1080.mp4", fps=24, dur=1.2, size="1080x1920")
        captured_sr_cfg: list[dict] = []

        class _FakeSrClient:
            def upload(self, p):
                return {"name": Path(p).name}

            def submit(self, g):
                return "sr_1"

            def wait(self, pid, timeout=2400):
                return {"outputs": {"9": {"videos": [{"filename": "sr.mp4"}]}}}

            def outputs(self, entry, kinds=()):
                return [{"filename": "sr.mp4"}]

            def download(self, item, dest):
                Path(dest).write_bytes(up_stub.read_bytes())

        def _spy_seedvr2_graph(cfg, models, uploaded, prefix):
            captured_sr_cfg.append(dict(cfg))
            return {"1": {}}

        with mock.patch("filmkit.graphs.resolve_all", return_value=({"upscale": "seedvr2_7b_fp16.safetensors", "upscale_vae": "ema.safetensors"}, [])), \
             mock.patch("filmkit.graphs.seedvr2_graph", side_effect=_spy_seedvr2_graph):
            upscale_adapter.upscale_clip_via_seedvr2_impl(src_clip, {"upscale_res": 1080}, tmp / "out_sr.mp4", client=_FakeSrClient())
        assert captured_sr_cfg and captured_sr_cfg[0]["upscale_crf"] == 14

        # 3d) 单拍专属首帧图即使绑定 scene_ref_path 且云端仅装 ref2va，也保持 first_frame_only_studio=True + 布光锁 + H3 LoRA 透传
        ff_img = _make_jpg(tmp / "shot01_ff.jpg", 768, 1344)
        char_img = _make_jpg(tmp / "char_shen.jpg", 512, 512)
        scene_img = _make_jpg(tmp / "scene_hall.jpg", 768, 1344)
        submitted_graphs: list[dict] = []

        class _Ref2vaOnlyComfy:
            def __init__(self, host: str, timeout: int = 60):
                self.host = host

            def has_node(self, name: str) -> bool:
                return name in (
                    "MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide",
                    "LTXVSeparateAVLatent", "SaveLatent",
                )

            def combo_options(self, node: str, field: str) -> list[str]:
                if node == "UNETLoader":
                    return ["minimax_h3_ref2va_pruned_bf16.safetensors"]
                if node == "CLIPLoader":
                    return ["qwen3vl_32b_minimax_h3_int8_convrot.safetensors"]
                if node == "VAELoader":
                    return ["minimax_h3_video_vae.safetensors", "minimax_h3_audio_vae.safetensors"]
                return []

            def upload(self, path: Path) -> dict:
                return {"name": Path(path).name}

            def submit(self, g: dict) -> str:
                submitted_graphs.append(g)
                return f"p{len(submitted_graphs)}"

            def wait(self, pid: str, timeout: int = 1800) -> dict:
                return {"outputs": {}}

            def outputs(self, entry: dict, kinds=()) -> list[dict]:
                return [{"filename": "x.mp4"}] if "videos" in kinds else []

            def download(self, item: dict, dest: Path) -> None:
                Path(dest).write_bytes(src_clip.read_bytes())

        st_h3 = {
            "comfy_host": "http://127.0.0.1:8188",
            "vlm_qc_enabled": False,
            "asr_qc_enabled": False,
            "h3_upscale_engine": "seedvr2",
            "h3_save_video_latent": True,
        }
        studio_char_lora = {
            "name": "沈归",
            "lora_status": "ready",
            "lora_path": "films/_loras/xqz_shen_h3_r16.safetensors",
            "lora_strength": 0.78,
            "lora_trigger": "xqz_shen",
        }
        with mock.patch("filmkit.comfy.ComfyClient", _Ref2vaOnlyComfy):
            engines.animate_shot_i2v(
                ff_img, "Shen Gui studies the seal", "vertical", 3.0, st_h3, tmp / "ff_only.mp4",
                dialogue="沈归：封泥动过。",
                ref_image_paths=[char_img],
                ref_image_labels=["沈归"],
                scene_ref_path=scene_img,
                upscale=False,
                character_loras=[studio_char_lora],
            )
        assert len(submitted_graphs) == 1
        g0 = submitted_graphs[0]
        # 仅上传首帧作 <Picture 1>，未把 char_shen.jpg / scene_hall.jpg 塞进去打架
        load_imgs = [n["inputs"]["image"] for n in g0.values() if n.get("class_type") == "LoadImage"]
        assert "char_shen.jpg" not in load_imgs and "scene_hall.jpg" not in load_imgs, load_imgs
        prompt0 = g0["5"]["inputs"]["prompt"]
        assert "preserve the exact lighting direction" in prompt0.lower(), prompt0
        assert "xqz_shen" in prompt0, prompt0
        lora_nodes = [n for n in g0.values() if n.get("class_type") == "LoraLoaderModelOnly"]
        assert len(lora_nodes) == 1
        assert lora_nodes[0]["inputs"]["lora_name"] == "xqz_shen_h3_r16.safetensors"
        assert abs(lora_nodes[0]["inputs"]["strength_model"] - 0.78) < 1e-6
        # seedvr2 模式下不落盘无用 .latent
        assert not any(n.get("class_type") == "SaveLatent" for n in g0.values())

        # 3e) beats 分支在 build_multishot_scene_prompt 之后保留触发词，并透传 style_base 与 _scene_ref_index
        submitted_graphs.clear()
        with mock.patch("filmkit.comfy.ComfyClient", _Ref2vaOnlyComfy):
            engines._animate_via_comfy_h3(
                ff_img, "Han relay courtyard", "vertical", 6.0,
                {**st_h3, "style_base": "Warm golden sunlit palace realism", "h3_upscale_engine": "h3_latent"},
                tmp / "beats_lora.mp4",
                ref_image_paths=[char_img],
                ref_image_labels=["沈归"],
                scene_ref_path=scene_img,
                extra_loras=[{"name": "xqz_shen_h3_r16.safetensors", "strength": 0.75, "trigger": "xqz_shen"}],
                beats=[{"at": 0.0, "scale": "medium", "speaker": "沈归", "camera": "50mm locked-off tripod", "action": "looks down", "line": "查清封泥。"}],
                upscale=False,
            )
        g_beats = submitted_graphs[0]
        pb = g_beats["5"]["inputs"]["prompt"]
        assert pb.startswith("xqz_shen, "), pb[:120]
        assert "Warm golden sunlit palace realism" in pb
        assert "is the exact location of this scene" in pb
        assert any(n.get("class_type") == "SaveLatent" for n in g_beats.values())

        # 3f) studio_api batch_animate_episode 与 batch_animate_project_episodes 均透传 character_loras 与 project_slug
        srv = FilmServer(tmp / "srv_lora", port=0, workers=1, vram_check=False, auth_password="pw", log=lambda *a, **k: None)
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _req(op, base, "POST", "/api/login", {"password": "pw"})
            srv.studio.update_settings({"comfy_host": "http://127.0.0.1:8188", "video_i2v_engine": "comfy_h3"})
            _, created = _req(op, base, "POST", "/api/studio/projects", {"name": "悬泉置", "slug": "xuanquan_zhi", "preset": "costume_drama"})
            pid = created["project"]["id"]
            eid = created["default_episode"]["id"]
            ch = srv.studio.create_character(pid, "沈归", role="主角")
            srv.studio.update_character(ch["id"], lora_status="ready", lora_path="xqz_shen_h3_r16.safetensors", lora_strength=0.76, lora_trigger="xqz_shen")
            rel_img = "assets/xuanquan_zhi_ep01/s01.jpg"
            _make_jpg(srv.root / rel_img, 512, 896)
            sh = srv.studio.add_shot(eid, dialogue="沈归：封泥动过。", prompt="test", cast=["沈归"])
            srv.studio.add_shot_candidate(sh["id"], path=rel_img, kind="image", source="gemini")

            captured_calls: list[dict] = []

            def _fake_anim(img_p, prompt, aspect, dur, settings, out_p, **kw):
                captured_calls.append({"settings": dict(settings), "character_loras": kw.get("character_loras")})
                out_p.parent.mkdir(parents=True, exist_ok=True)
                out_p.write_bytes(src_clip.read_bytes())
                return out_p, "comfy_h3:mock"

            with mock.patch.object(engines, "animate_shot_i2v", side_effect=_fake_anim), \
                 mock.patch.object(engines, "probe_comfyui", return_value={"ok": True, "vram_gb": 80}):
                _req(op, base, "POST", f"/api/studio/episodes/{eid}/batch-animate", {"force": True, "chain_frames": False})
                for _ in range(50):
                    _, bst = _req(op, base, "GET", f"/api/studio/episodes/{eid}/batch-status")
                    if not bst["batch"]["running"]:
                        break
                    time.sleep(0.08)
                _req(op, base, "POST", f"/api/studio/projects/{pid}/batch-animate-episodes", {"force": True, "chain_frames": False})
                for _ in range(50):
                    _, pbst = _req(op, base, "GET", f"/api/studio/projects/{pid}/batch-animate-status")
                    if not pbst["batch"]["running"]:
                        break
                    time.sleep(0.08)

            assert len(captured_calls) == 2, captured_calls
            for call in captured_calls:
                assert call["settings"].get("project_slug") == "xuanquan_zhi", call
                assert call["character_loras"] and call["character_loras"][0]["lora_path"] == "xqz_shen_h3_r16.safetensors", call
        finally:
            srv.stop()


def test_item4_first_frame_clean_clauses_no_motion_and_stylized_preset() -> None:
    with tempfile.TemporaryDirectory(prefix="fk_v5115_i4_") as td:
        tmp = Path(td)
        ref_p = _make_jpg(tmp / "prop.jpg", 256, 256)
        plate_p = _make_jpg(tmp / "plate.jpg", 256, 256)
        prev_p = _make_jpg(tmp / "prev.jpg", 256, 256)
        captured: list[str] = []

        def _fake_gen(prompt, ref_paths, settings, out_path, aspect="vertical"):
            captured.append(prompt)
            Path(out_path).write_bytes(ref_p.read_bytes())
            return Path(out_path)

        with mock.patch("filmkit.serve.engines._generate_via_gemini_image", side_effect=_fake_gen):
            # 4a) 无脸微距 + 场景母图 + 上一镜参考 + 动态运镜字段 whip_pan
            cine.generate_scene_first_frame(
                [ref_p], tmp / "ff_nof.jpg",
                shot={"shot_scale": "extreme_closeup", "no_face": True, "camera_move": "whip_pan", "first_frame_prompt": "porcelain teacup on wooden desk"},
                scene_desc="Bright sunlit tea room desk",
                scene_plate_paths=[plate_p],
                prev_frame_path=prev_p,
            )
            # 4b) 动漫/国风 3D 预设不硬塞 ARRI Alexa 35 cinematography 或真人皮肤词
            cine.generate_scene_first_frame(
                [ref_p], tmp / "ff_anime.jpg",
                shot={"shot_scale": "medium", "camera_move": "tracking", "action": "hero stands on floating jade pavilion"},
                scene_desc="Celestial jade pavilion in 3D donghua style",
                preset="guofeng_3d_dark",
            )

        p_nof, p_anime = captured[0], captured[1]
        for banned in (
            "masonry brick", "watchtower", "rain/atmosphere", "wet surface", "smoke/rain",
            "metallic finish", "optics and fasteners", "muzzle flash", "explosion", "whip-pan",
        ):
            assert banned not in p_nof.lower(), f"不应残留硬编码或动态运镜词 '{banned}': {p_nof}"
        assert "arri alexa 35" not in p_anime.lower(), p_anime
        assert "tracking" not in p_anime.lower(), p_anime
        assert "skin" not in p_anime.lower(), p_anime


def test_item5_frame_length_floor_vocal_direction_and_cinema_h3_prompt() -> None:
    # 5a) 单拍短句与无词反应允许下探 56/73/90/107 帧，多拍整场仍保底 124 帧
    t_short = cine.plan_scene_takes([{"speaker": "a", "line": "走吧。"}], focused=False)[0]
    assert t_short["length"] in (56, 73), t_short
    t_silent = cine.plan_scene_takes([{"no_face": True, "action": "seal on desk"}], focused=False)[0]
    assert t_silent["length"] in (56, 73), t_silent
    t_multi = cine.plan_scene_takes([{"speaker": "a", "line": "走。"}, {"speaker": "b", "line": "好。"}], focused=False)[0]
    assert t_multi["length"] >= 124, t_multi

    # 5b) 低语愤怒优先于大吼，且去重 natural natural conversational
    _, sty1, vs1 = cine._compile_expressive_vocal_direction("quietly furious", "natural unhurried voice")
    assert "hushed intensity" in sty1 and "surging volume" not in sty1, sty1
    assert "natural natural" not in vs1.lower() and "natural conversational" in vs1.lower(), vs1

    _, sty2, _ = cine._compile_expressive_vocal_direction("压低声音怒喝", "warm voice")
    assert "hushed intensity" in sty2 and "surging volume" not in sty2, sty2

    # 5c) build_cinema_h3_prompt 移除 0.35s 机械起嘴催促词
    p = cine.build_cinema_h3_prompt({"action": "Lin speaks softly", "line": "别碰那份协议。"})
    assert "0.35 seconds" not in p and "finishing every single Chinese character" not in p, p


def test_item6_storyboard_diversity_and_camera_choreography_non_destructive() -> None:
    # 6a) enforce_storyboard_diversity 不盲目把 speaking 镜改 extreme_closeup/at_prop，且绝不截断长台词
    long_line = "你苦等的宏泰买方就是我，你公司的银行债权，我一块钱收了，公证今天已经生效。"  # 33 chars -> >13s
    shots = [
        {"idx": 1, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_right", "duration": 6.0, "line": "开场短句。"},
        {"idx": 2, "speaker": "b", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_left", "duration": 6.0, "line": "回击一句。"},
        {"idx": 3, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_right", "duration": 14.0, "line": long_line},
        {"idx": 4, "speaker": "b", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_left", "duration": 6.0, "line": "不可能！"},
        {"idx": 5, "speaker": "a", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_right", "duration": 6.0, "line": "看看印章。"},
        {"idx": 6, "speaker": "b", "shot_scale": "medium", "camera_angle": "eye_level", "eyeline": "off_left", "duration": 6.0, "line": "算你狠。"},
    ]
    # 再测试全员等长触发时长重排分支时，长台词镜依然绝不被缩短到台词最低需要时长之下
    equal_long_shots = [dict(s, duration=14.0) for s in shots]
    fixed = cine.enforce_storyboard_diversity(shots)
    assert all(s.get("shot_scale") != "extreme_closeup" for s in fixed), fixed
    assert all(s.get("eyeline") != "at_prop" for s in fixed), fixed
    assert fixed[2]["duration"] >= cine._min_dialogue_duration_sec(shots[2]), fixed[2]
    fixed_eq = cine.enforce_storyboard_diversity(equal_long_shots)
    assert fixed_eq[2]["duration"] >= cine._min_dialogue_duration_sec(equal_long_shots[2]), fixed_eq[2]

    # 6b) enforce_camera_choreography 不给 closeup 强加 arc_orbit，且 _PUSH_CLAUSE_STRIP_RE 保留 toward/onto 宾语
    scenes = [{
        "idx": 1,
        "emotion": "tension",
        "beats": [
            {"at": 0.0, "scale": "closeup", "camera": "85mm closeup, pushing forward tightly onto his bloodstained ring"},
            {"at": 3.0, "scale": "closeup", "camera": "85mm closeup, tightening slowly toward the forged bronze seal"},
            {"at": 6.0, "scale": "closeup", "camera": "85mm closeup, creeping imperceptibly closer onto her trembling hands"},
            {"at": 9.0, "scale": "closeup", "camera": "85mm closeup, slow push-in toward his eyes"},
        ],
    }]
    fixed_cam = cine.enforce_camera_choreography(scenes, max_push_in_ratio=0.25, max_push_per_scene=1)
    cams = [b["camera"] for b in fixed_cam[0]["beats"]]
    assert all("orbit" not in c.lower() and "arc" not in c.lower() for c in cams), cams
    assert "onto his bloodstained ring" in cams[0], cams[0]
    assert "toward the forged bronze seal" in cams[1], cams[1]
    assert "onto her trembling hands" in cams[2], cams[2]

    flat_cu = [{"idx": i, "shot_scale": "closeup", "motion": "dolly_in", "camera_move": "dolly_in"} for i in range(1, 10)]
    fixed_flat = cine.enforce_camera_choreography(flat_cu)
    assert all(s.get("camera_move") != "arc_orbit" and s.get("motion") != "arc_orbit" for s in fixed_flat), fixed_flat


def test_item7_lorebook_export_clean_defaults_and_short_focused_takes() -> None:
    mock_wr = {
        "episode_title": "午后重逢",
        "overall_score": 90,
        "director_spec": {
            "h3_scenes": [{
                "idx": 1,
                "location": "Sunlit bookstore",
                "cast": ["林晚", "陈屿"],
                "beats": [
                    {"speaker": "林晚", "scale": "closeup", "camera": "85mm locked-off tripod", "action": "smiles softly", "line": "好久不见。"},
                    {"focus": "陈屿", "scale": "closeup", "camera": "85mm locked-off tripod", "action": "pauses quietly", "line": ""},
                ],
            }]
        },
    }
    code, _ = lb.export_h3_production_script(
        mock_wr, project_slug="warm_book", project_name="旧书店", episode_num=1,
        characters=[{"name": "林晚", "ref_key": "lin"}, {"name": "陈屿", "ref_key": "chen"}],
        shot_granularity="focused_shots",
    )
    assert 'ROOM_TONE = "none"' in code
    assert "DRAFT_TAKES = 0" in code
    assert "TRIM_DEAD_AIR = False" in code
    raw_shots = next(
        ast.literal_eval(node.value)
        for node in ast.parse(code).body
        if isinstance(node, ast.AnnAssign) and node.target.id == "_RAW_SHOTS"
    )
    assert len(raw_shots) == 2
    for s in raw_shots:
        assert 73 <= s["length"] <= 90, f"focused_shots 短句与无词反应应保持 73~90f，实际: {s['length']}"


def test_item8_writers_room_genre_flexibility_staging_json_and_humanizer() -> None:
    # 8a) 都市情感/温情题材不套权谋三板斧、不因日常问候封顶 74、放宽 2 twist / 40% subtext
    warm_pitch = wr._build_pitch_brainstorm_prompt(
        topic="老同学在旧书店重逢", title="重逢", genre="现代都市情感剧", pitch_count=3,
        characters=[], story_ledger={}, prev_fingerprint=None, season_plan=None, episode_num=1,
    )
    assert "细节破防" in warm_pitch and "生死险境流" not in warm_pitch

    warm_draft = {
        "hook_3s": "林晚推开旧书店木门，风铃轻响，柜台后的陈屿抬头微怔",
        "cliffhanger": "",
        "scenes": [
            {"scene_idx": 1, "location": "旧书店", "conflict": "久别重逢的拘谨", "twist": "书页间掉出当年车票",
             "beats": [{"speaker": "林晚", "physical_tell": "轻触书脊", "line": "好久不见，你这家书店还开着。"}]},
            {"scene_idx": 2, "location": "书店窗边", "conflict": "回忆当年", "twist": "",
             "beats": [{"speaker": "陈屿", "physical_tell": "倒两杯热茶", "line": "早上好，先喝口热茶暖暖手吧。"}]},
            {"scene_idx": 3, "location": "书店门口", "conflict": "约定再见", "twist": "",
             "beats": [{"speaker": "林晚", "physical_tell": "把旧书签递给他", "line": "下周末我再把那半套书带过来。"}]},
        ],
    }
    ev_warm = wr.audit_writers_room_draft(warm_draft, genre="现代都市情感剧")
    assert ev_warm["overall_score"] >= 80, ev_warm
    assert not any(f.get("severity") == "error" for f in ev_warm["findings"]), ev_warm["findings"]

    # 悬疑题材仍保留严苛拦截
    ev_susp = wr.audit_writers_room_draft(warm_draft, genre="古装悬疑权谋")
    assert any(f.get("severity") == "error" for f in ev_susp["findings"]) and ev_susp["overall_score"] <= 74

    # 8b) _stage_scene 尊重导演为首拍写的明确 scale/camera，不再暴力覆写成 Natural 35mm waist-up two-shot
    src_sc = {
        "scene_idx": 1, "cast": ["沈", "陆"], "duel": ["沈", "陆"], "emotion": "tension",
        "beats": [
            {"speaker": "沈", "line": "这枚章是你盖的？"},
            {"speaker": "陆", "line": "是我亲手盖的。"},
        ],
    }
    dir_prop = {
        "cast": ["沈", "陆"],
        "beats": [
            {"speaker": "沈", "line": "这枚章是你盖的？", "scale": "wide", "camera": "28mm wide establishing shot tracking left across the marble hall"},
            {"speaker": "陆", "line": "是我亲手盖的。", "scale": "closeup", "camera": "85mm locked-off tripod closeup"},
        ],
    }
    staged = wr._stage_scene(src_sc, dir_prop, 1)
    assert staged["beats"][0]["scale"] == "wide"
    assert "28mm wide establishing shot" in staged["beats"][0]["camera"]
    assert "Natural 35mm waist-up two-shot" not in staged["beats"][0]["camera"]

    # 柔化后的 listener_reaction 不再出现旧套话
    react = wr.listener_reaction({"line": "这枚章是你盖的？", "scale": "two_shot"})
    assert "draws breath to answer" not in react and "starts to lean in" not in react

    # 8c) _build_director_prompt 清除反向诱导与重复 JSON key
    dp_h3 = wr._build_director_prompt(
        locked_draft=warm_draft, characters=[], engine="h3", aspect="vertical",
        output_format="h3_scenes", num_shots=6, preset="urban_romance", continuity_summary="",
    )
    assert "zero forward push-in" not in dp_h3 and "3-beat observable physiological micro-acting" not in dp_h3

    dp_studio = wr._build_director_prompt(
        locked_draft=warm_draft, characters=[], engine="h3", aspect="vertical",
        output_format="studio_shots", num_shots=6, preset="urban_romance", continuity_summary="",
    )
    json_block = dp_studio[dp_studio.rfind('{\n  "style"'):]
    key_counts: dict[str, int] = {}

    def _check_dups(pairs):
        local = {}
        for k, v in pairs:
            if k in local:
                key_counts[k] = key_counts.get(k, 1) + 1
            local[k] = v
        return local

    json.loads(json_block, object_pairs_hook=_check_dups)
    assert not key_counts, f"director JSON 示例存在重复 key: {key_counts}"

    # 8d) 首轮 0 条 AI 味命中时跳过冗余 _run_humanizer_pass LLM 调用
    llm_called = {"n": 0}

    def _never_call(stage: str, prompt: str, cfg: dict) -> str:
        llm_called["n"] += 1
        return "{}"

    out_d, meta_d = wr._run_humanizer_pass(
        warm_draft, characters=[], story_ledger={}, genre="现代都市情感剧",
        settings={}, llm_caller=_never_call, log=lambda _m: None,
    )
    assert llm_called["n"] == 0 and meta_d["applied"] is False and meta_d["rollback_reason"] == "clean_no_ai_flavor_hits"
    assert out_d == warm_draft


def test_item9_gemini_omni_and_volc_ark_natural_camera_language() -> None:
    # 9a) Gemini Omni: locked_static 不拼 handheld breathing，移除无条件 wrinkles 与 0.4s 催促词，映射枚举
    p_omni_static = gemini_omni.build_gemini_omni_prompt(
        "Quiet dialogue in cafe", engines._split_dialogue_speaker,
        task="reference_to_video",
        char_ref_slots=[("林晚", [1], "米白风衣")],
        dialogue="林晚：这杯咖啡凉了。",
        motion="locked_static",
        preset="urban_romance",
    )
    assert "locked-off static camera" in p_omni_static
    assert "locked_static" not in p_omni_static
    assert "subtle organic handheld breathing" not in p_omni_static
    assert "wrinkles" not in p_omni_static.lower()
    assert "0.4 seconds" not in p_omni_static

    p_omni_truck = gemini_omni.build_gemini_omni_prompt(
        "Walking along corridor", engines._split_dialogue_speaker,
        motion="truck_left", preset="live_action_drama",
    )
    assert "smooth lateral tracking left" in p_omni_truck and "truck_left" not in p_omni_truck

    # 9b) Volc Ark: 单镜与多镜均转译枚举为自然摄影语言
    p_ark = volc_ark.build_volc_ark_prompt(
        "Standing by the window", engines._split_dialogue_speaker,
        motion="truck_left", preset="urban_romance",
    )
    assert "smooth lateral tracking left" in p_ark and "truck_left" not in p_ark

    p_ms, _, _ = volc_ark.build_volc_ark_multishot_prompt([
        {"duration": 4.0, "shot_scale": "medium_wide", "camera_angle": "eye_level", "motion": "locked_static", "prompt": "Enters hall"},
        {"duration": 3.5, "shot_scale": "extreme_closeup", "camera_angle": "low_angle", "motion": "rack_focus", "prompt": "Ring on desk"},
    ], engines._split_dialogue_speaker, preset="live_action_drama")
    for raw_enum in ("medium_wide", "eye_level", "locked_static", "extreme_closeup", "low_angle", "rack_focus"):
        assert raw_enum not in p_ms, f"多镜提示词泄漏代码枚举 '{raw_enum}': {p_ms}"
    assert "locked-off static camera" in p_ms and "medium-wide shot" in p_ms


if __name__ == "__main__":
    test_item1_fast_repack_fps_lossless_wav_and_series_compile_fps()
    test_item2_continuity_strip_ledger_legacy_migration_and_clean_defaults()
    test_item3_h3_first_frame_only_lora_chains_music_length_and_upscale_crf()
    test_item4_first_frame_clean_clauses_no_motion_and_stylized_preset()
    test_item5_frame_length_floor_vocal_direction_and_cinema_h3_prompt()
    test_item6_storyboard_diversity_and_camera_choreography_non_destructive()
    test_item7_lorebook_export_clean_defaults_and_short_focused_takes()
    test_item8_writers_room_genre_flexibility_staging_json_and_humanizer()
    test_item9_gemini_omni_and_volc_ark_natural_camera_language()
    print("ALL v5.11.5 WORKER 3 CINEMA & STUDIO TESTS PASSED!")
