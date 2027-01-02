#!/usr/bin/env python3
"""端到端管线完善自测：验证 MiniMax-H3 多模态提示词、SeedVR2 1080P 配置、字幕标点簇与片头折行、原生音画防双叠音、以及 Colab 隧道预热。"""
from __future__ import annotations

import ast
import http.server
import json
import socketserver
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import dialogue as dlg
from filmkit.serve import compute, engines
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def test_subtitle_punctuation_and_title_wrap():
    # 1) 连续标点 `？！` 与 `……` 绝不能在句首拆出孤立标点
    chunks = vid._split_subtitle_chunks(
        "顾承泽：这不可能？！华晟资本怎么会是你林晚的……你到底是谁？！",
        0.0,
        7.5,
    )
    assert len(chunks) >= 2, f"Expected split chunks, got {chunks}"
    for _st, _en, txt in chunks:
        stripped = txt.lstrip()
        assert stripped and stripped[0] not in "？！!?,，。；…。”’」』", f"Orphan leading punct in chunk: {txt!r}"

    # dialogue._wrap_subtitle_line 同口径校验
    wrapped = dlg._wrap_subtitle_line("顾承泽：这不可能？！华晟资本怎么会是你林晚的……你到底是谁？！", width=16)
    for ln in wrapped:
        assert ln and ln[0] not in "？！!?,，。；…。”’」』", f"Orphan leading punct in wrapped line: {ln!r}"

    # 2) 超长竖屏片头标题自动折行 <= 10 字/行，防止 1080px 左右裁切
    with tempfile.TemporaryDirectory() as td:
        ass_path = Path(td) / "test.ass"
        vid.write_ass(
            ass_path,
            [(0.2, 6.0, "顾承泽：签完字，三千万净身协议生效！")],
            width=1080,
            height=1920,
            preset="cinema_sub",
            title_banner="离婚当天，前夫公司最大收购方竟然是我|第 1 集",
        )
        content = ass_path.read_text(encoding="utf-8")
        title_lines = [l for l in content.splitlines() if ",TitleCard," in l]
        assert len(title_lines) == 1
        # 主标 16 字在竖屏必须折为至少 2 行，且副标 `第 1 集` 独立一行
        assert title_lines[0].count(r"\N") >= 2, f"Title banner did not auto-wrap: {title_lines[0]}"
        assert "离婚当天，前夫公司\\N最大收购方竟然是我" in title_lines[0] or r"\fs" in title_lines[0]

    # 3) 无空格超长竖屏中文对白必须自动按 <= 14 字折行，杜绝 libass 左右溢边
    with tempfile.TemporaryDirectory() as td:
        ass_path = Path(td) / "long_sub.ass"
        vid.write_ass(
            ass_path,
            [(0.14, 7.8, "林晚：谢谢爸。不过听说京城陆家还有位替我占了二十六年位置的假千金？正好，今晚一并清算！")],
            width=576,
            height=1024,
            preset="cinema_sub",
        )
        content = ass_path.read_text(encoding="utf-8")
        dlg_lines = [l for l in content.splitlines() if ",Default," in l]
        assert any(r"\N" in l for l in dlg_lines), f"Long unspaced Chinese dialogue did not auto-wrap: {dlg_lines}"


def test_h3_multimodal_prompt_and_length():
    # 帧数估算：短台词/长台词均落在 17k+5 网格，支持至 192 帧 (8.0s)
    l_short = engines.estimate_h3_frame_length(3.5, dialogue="林晚：签好了。", fps=24)
    l_long = engines.estimate_h3_frame_length(
        4.0,
        dialogue="苏晴：笑死人了！华晟资本的百亿注资今天就能到账，承泽马上就是百亿身家，你个家庭主妇懂什么叫并购？",
        fps=24,
    )
    assert (l_short - 5) % 17 == 0 and 56 <= l_short <= 192
    assert (l_long - 5) % 17 == 0 and l_long >= 175 and l_long <= 192, f"Long line too short: {l_long}"

    # 官方三段式多模态 Prompt 构造
    p = engines.build_h3_multimodal_prompt(
        "Medium two-shot in a bright sunlit Shanghai marble hall",
        style=engines.PROJECT_PRESETS["live_action_drama"]["style"],
        shot_scale="medium",
        camera_angle="eye_level",
        motion="zoom_in",
        dialogue="顾承泽：签完字，三千万净身协议生效！",
        acting="冷漠傲慢，带着轻蔑",
        speaker_info={"name": "顾承泽", "voice": "Orus", "role": "前夫CEO", "look": "29yo Chinese CEO"},
        other_cast=["顾承泽", "苏晴"],
        sfx="paper sliding across glass counter",
        voice_space="indoor_room",
        preset="live_action_drama",
        has_first_frame=True,
        has_bgm=False,
    )
    assert p.startswith("For the target video, at 0.00 seconds into the target video, <Picture 1>")
    assert "integrated_multimodal_description: [Shot 1]" in p
    assert "<d>[Chinese] 签完字，三千万净身协议生效！ </d>" in p
    assert "顾承泽 (S1)" in p
    assert "苏晴 (S2)" in p and "strictly silent" in p
    assert "overall_soundscape:" in p
    assert "non_diegetic_music:" in p and "non_diegetic_music: N/A" not in p

    # 有外部 BGM 时 non_diegetic_music 显式声明零背景乐（替代易诱发自生配乐的 N/A）
    p_bgm = engines.build_h3_multimodal_prompt(
        "Close-up of Lin Wan signing",
        dialogue="林晚：别迟到了。",
        has_first_frame=False,
        has_bgm=True,
    )
    assert "<Picture 1>" not in p_bgm
    assert "non_diegetic_music: None. Pure natural on-location sound only, zero background music." in p_bgm

    # 手写官方三段式透传校验
    custom = "integrated_multimodal_description: [Shot 1] Custom prompt\noverall_soundscape: Quiet\nnon_diegetic_music: N/A"
    p_pass = engines.build_h3_multimodal_prompt(custom, has_first_frame=True)
    assert p_pass.startswith("For the target video") and "Custom prompt" in p_pass


def test_studio_store_compile_modes():
    assert DEFAULT_SETTINGS["compute_models"] == "h3_ref2va_native_bf16,seedvr2_fp16"
    assert DEFAULT_SETTINGS["h3_precision"] == "bf16"
    assert DEFAULT_SETTINGS["h3_resolution"] == "768p"
    assert DEFAULT_SETTINGS["h3_steps"] == 24
    assert DEFAULT_SETTINGS["h3_pure_native"] is True
    assert DEFAULT_SETTINGS["compute_with_indextts"] is False
    assert DEFAULT_SETTINGS["upscale_enabled"] is False
    assert DEFAULT_SETTINGS["upscale_model"] == "7b_fp16"
    assert DEFAULT_SETTINGS["default_subtitle_preset"] == "cinema_sub"
    assert DEFAULT_SETTINGS["tts_engine"] == "native_h3"
    assert DEFAULT_SETTINGS["auto_voice_anchor"] is True
    assert DEFAULT_SETTINGS["compute_dual_worker"] is True
    assert DEFAULT_SETTINGS["default_export_profile"] == "clean_film"

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = StudioStore(root / "studio.db")
        try:
            proj = store.create_project("离婚收购", style=engines.PROJECT_PRESETS["live_action_drama"]["style"], preset="live_action_drama")
            assert proj["preset"] == "live_action_drama"
            store.create_character(proj["id"], "顾承泽", role="CEO", voice="Orus")
            store.create_character(proj["id"], "苏晴", role="女配", voice="Achernar")

            # Case A: engine="h3" + 静态首帧图，即便确认剧情且开启开关后也须先复核动态片。
            ep_h3 = store.create_episode(proj["id"], "第1集H3", engine="h3")
            img_rel = "assets/test_s1.png"
            (root / img_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / img_rel).write_bytes(b"PNG")
            shots = store.replace_episode_shots(ep_h3["id"], [{
                "duration": 4.0,
                "motion": "zoom_in",
                "cast": ["顾承泽", "苏晴"],
                "dialogue": "顾承泽：签完字，三千万净身协议生效！",
                "prompt": "Sunlit Shanghai marble hall two-shot",
                "acting": "mocking superior edge",
            }])
            store.add_shot_candidate(shots[0]["id"], path=img_rel, kind="image", source="gemini")
            cfg_h3_unconfirmed, _ = store.compile_episode_config(root, ep_h3["id"])
            assert cfg_h3_unconfirmed["upscale"] is False
            store.update_settings({"upscale_enabled": True})
            cfg_h3_still_unconfirmed, _ = store.compile_episode_config(root, ep_h3["id"])
            assert cfg_h3_still_unconfirmed["upscale"] is False, "Unconfirmed episode must never auto-upscale"
            confirmed = store.confirm_episode_story(ep_h3["id"], True)
            assert confirmed["story_confirmed"] and not confirmed["media_confirmed"]
            cfg_h3, _ = store.compile_episode_config(root, ep_h3["id"])
            assert cfg_h3["engine"] == "h3"
            assert cfg_h3["tts"] == "none", f"H3 must skip external TTS, got {cfg_h3.get('tts')}"
            assert cfg_h3["upscale"] is False
            assert cfg_h3["native_volume"] == 1.0
            assert cfg_h3["film_finish"] == "none"
            assert cfg_h3["natural_audio_glue"] is False
            assert cfg_h3["trim_dead_air"] is False
            sh0 = cfg_h3["shots"][0]
            assert sh0.get("first_frame") == f"../{img_rel}"
            assert "image" not in sh0, "H3 shot with static keyframe must export first_frame, not image"
            assert "<d>[Chinese] 签完字，三千万净身协议生效！ </d>" in sh0["prompt"]
            assert (sh0["length"] - 5) % 17 == 0

            # Case B: engine="external" + 全 H3 动态成片（兼容 kind="clip" 与 kind="video" + 非法字幕模板兜底）
            ep_ext = store.create_episode(proj["id"], "第1集外挂H3", engine="external", subtitle_preset="cinema_gold")
            clip_rel = "assets/test_s1.mp4"
            (root / clip_rel).write_bytes(b"MP4")
            shots2 = store.replace_episode_shots(ep_ext["id"], [{
                "duration": 6.5,
                "dialogue": "顾承泽：签完字，三千万净身协议生效！",
                "prompt": "Two-shot",
            }])
            store.add_shot_candidate(shots2[0]["id"], path=clip_rel, kind="video", source="minimax_h3_seedvr2_1080p_v3")
            cfg_ext, _ = store.compile_episode_config(root, ep_ext["id"])
            assert cfg_ext["tts"] == "none", f"H3 clips must not double-dub TTS, got {cfg_ext.get('tts')}"
            assert cfg_ext["native_volume"] == 1.0
            assert cfg_ext["subtitle_preset"] == "cinema_sub"
            assert "clip" in cfg_ext["shots"][0]

            # Case C: engine="external" + 静态分镜粗剪（tts_engine=native_h3）-> 自动回退 edge_tts 让粗剪有声
            ep_rough = store.create_episode(proj["id"], "粗剪", engine="external")
            shots3 = store.replace_episode_shots(ep_rough["id"], [{
                "duration": 4.0,
                "dialogue": "顾承泽：粗剪测试。",
                "prompt": "Rough cut",
            }])
            store.add_shot_candidate(shots3[0]["id"], path=img_rel, kind="image", source="gemini")
            cfg_rough, _ = store.compile_episode_config(root, ep_rough["id"])
            assert cfg_rough.get("tts") != "none", "Static rough-cut should fall back to edge_tts"

            # dialogue.synth_dialogue_audio 校验 tts="none" 安全跳过
            lines, files = dlg.synth_dialogue_audio({"tts": "none"}, root, root / "cfg.yaml", cfg_h3["shots"], None, "ffmpeg")
            assert lines == [] and files == []
        finally:
            store.close()


def test_compute_and_comfy_reliability():
    # 1) 生成脚本 AST 校验（含 with_indextts=False 与 True）
    for flag in (False, True):
        ast.parse(compute._build_setup_code(["h3", "seedvr2_fp16"], with_indextts=flag))
        ast.parse(compute._build_launch_code("tok123", with_indextts=flag))

    # 2) _wait_tunnel_ready 校验：先返回空列表，第 2 次返回真实权重后立刻通过
    calls = {"n": 0}

    class _MockHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            return

        def do_GET(self):
            calls["n"] += 1
            if self.path == "/object_info/UNETLoader":
                unets = [] if calls["n"] == 1 else ["minimax_h3_fl2va_pruned_int8_convrot.safetensors"]
                body = json.dumps({"UNETLoader": {"input": {"required": {"unet_name": [unets]}}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    with socketserver.TCPServer(("127.0.0.1", 0), _MockHandler) as srv:
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            with tempfile.TemporaryDirectory() as td:
                mgr = compute.ColabComputeManager(Path(td), studio=None)
                ok = mgr._wait_tunnel_ready(f"http://127.0.0.1:{port}", expect_models=True, timeout=10.0)
                assert ok is True and calls["n"] >= 2
        finally:
            srv.shutdown()

    # 3) ComfyClient.outputs 优先返回 type=="output" 而非 LoadVideo 的 type=="input"
    entry = {
        "outputs": {
            "1": {"videos": [{"filename": "raw_576p.mp4", "subfolder": "", "type": "input"}]},
            "14": {"videos": [{"filename": "sr_1080p.mp4", "subfolder": "filmkit", "type": "output"}]},
        }
    }
    outs = ComfyClient("http://127.0.0.1:8188").outputs(entry)
    assert len(outs) == 1
    assert outs[0]["filename"] == "sr_1080p.mp4" and outs[0]["type"] == "output"
    assert outs[-1]["filename"] == "sr_1080p.mp4" and outs[-1]["type"] == "output"


if __name__ == "__main__":
    test_subtitle_punctuation_and_title_wrap()
    print("[PASS] subtitle punctuation clusters & vertical title auto-wrap")
    test_h3_multimodal_prompt_and_length()
    print("[PASS] MiniMax-H3 multimodal prompt & 17k+5 frame length (up to 192)")
    test_studio_store_compile_modes()
    print("[PASS] StudioStore H3 / external-H3 / rough-cut compile modes & zero double-dubbing")
    test_compute_and_comfy_reliability()
    print("[PASS] Colab setup/launch AST, tunnel readiness probe, ComfyClient outputs priority")
    print("ALL V3 PIPELINE POLISH TESTS PASSED!")
