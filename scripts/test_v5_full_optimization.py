#!/usr/bin/env python3
"""v5 全链路最优升级端到端回归测试：
1) R-STORY-BEFORE-UPSCALE 系统硬门槛（CLI & Studio 默认不超分、未确认拦截 batch-upscale、确认后双路并行超分、含 external clip 入口、重拆镜重置确认）
2) 自动角色声纹锚点提取（首次 H3 说话镜自动截出 32kHz WAV 回写角色库，下一镜自动传 voice_ref_path 锁死声线）
3) 纯净电影版规格（export_profile=clean_film：剥离说话人前缀、隐藏片头花字与黑底尾卡、自然淡出 + verify 通过）
4) Colab G4 双路 Worker 启动脚本与多地址回填 + H3 SafeSageAttention 可选图节点 + 长句防截断 192 帧校验
"""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import make_film
from filmkit import graphs, video as vid
from filmkit.pipeline.assemble import assemble
from filmkit.pipeline.verify import verify
from filmkit.serve import compute, engines
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _req(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def _req_err(base: str, method: str, path: str, body=None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"detail": raw}


def test_story_before_upscale_gate():
    assert make_film.DEFAULTS["upscale"] is False, "CLI DEFAULTS must default to upscale=False"
    assert DEFAULT_SETTINGS["upscale_enabled"] is False, "Studio DEFAULT_SETTINGS must default to upscale_enabled=False"
    assert DEFAULT_SETTINGS["compute_models"] == "h3_bf16,h3_ref2va_bf16,seedvr2_fp16"

    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            # 开启超分总开关与双路 Worker 地址，检验未确认剧情前依然严格拦住超分
            _req(base, "PUT", "/api/studio/settings", {
                "upscale_enabled": True,
                "comfy_host": "http://worker1.local:8188",
                "comfy_worker_hosts": "http://worker1.local:8188,http://worker2.local:8189",
            })

            _, pres = _req(base, "POST", "/api/studio/projects", {
                "name": "硬门槛测试剧",
                "preset": "live_action_drama",
                "default_engine": "external",
            })
            ep = pres["default_episode"]
            eid = ep["id"]
            assert ep["story_confirmed"] is False
            assert ep["export_profile"] == "clean_film"

            # 准备 2 个已选动态片段
            sample_mp4 = root / "sample_576p.mp4"
            vid.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=288x512:rate=24:duration=2.0",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=32000:duration=2.0",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(sample_mp4),
            ])
            s1 = _req(base, "POST", f"/api/studio/episodes/{eid}/shots", {
                "shot_type": "clip", "duration": 2.0, "dialogue": "沈清岚：先确认剧情。", "prompt": "shot 1",
            })[1]["shot"]
            s2 = _req(base, "POST", f"/api/studio/episodes/{eid}/shots", {
                "shot_type": "clip", "duration": 2.0, "dialogue": "周明远：再跑超分。", "prompt": "shot 2",
            })[1]["shot"]
            for s in (s1, s2):
                req_up = urllib.request.Request(
                    f"{base}/api/studio/shots/{s['id']}/upload?filename=clip.mp4",
                    data=sample_mp4.read_bytes(),
                    headers={"Content-Type": "video/mp4"},
                    method="POST",
                )
                with urllib.request.urlopen(req_up, timeout=20) as r:
                    assert r.status == 200

            # 1) 未确认剧情：编译 YAML 强制 upscale: false，且 batch-upscale 返回 HTTP 400
            _, y_before = _req(base, "GET", f"/api/studio/episodes/{eid}/yaml")
            assert "upscale: false" in y_before["yaml"], y_before["yaml"]
            code_blocked, err_body = _req_err(base, "POST", f"/api/studio/episodes/{eid}/batch-upscale", {})
            assert code_blocked == 400, (code_blocked, err_body)

            # 2) 确认剧情后：即使是 engine=external 的已选 clip 剧集也解锁 upscale=true，且 batch-upscale 双路并发执行
            _, conf = _req(base, "POST", f"/api/studio/episodes/{eid}/confirm-story", {"confirmed": True})
            assert conf["episode"]["story_confirmed"] is True and conf["episode"]["story_confirmed_at"] > 0

            _, y_after = _req(base, "GET", f"/api/studio/episodes/{eid}/yaml")
            assert "upscale: true" in y_after["yaml"], y_after["yaml"]
            assert "upscale_model: 7b_fp16" in y_after["yaml"]
            assert "comfy_hosts:" in y_after["yaml"]

            seen_hosts: list[str] = []
            host_lock = threading.Lock()

            def _fake_upscale(clip_path, st_cfg, out_path: Path, *, client=None, models=None):
                with host_lock:
                    seen_hosts.append(getattr(client, "host", ""))
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(Path(clip_path).read_bytes())
                time.sleep(0.05)
                return out_path, "seedvr2:7b_fp16"

            with patch.object(engines, "upscale_clip_via_seedvr2", side_effect=_fake_upscale):
                with patch("filmkit.comfy.ComfyClient.free", return_value=True):
                    _, bres = _req(base, "POST", f"/api/studio/episodes/{eid}/batch-upscale", {})
                    assert bres["batch"]["workers"] == 2
                    for _ in range(60):
                        st = _req(base, "GET", f"/api/studio/episodes/{eid}/batch-status")[1]["batch"]
                        if not st["running"]:
                            break
                        time.sleep(0.05)
                    assert st["succeeded"] == 2 and st["failed"] == 0, st
            assert len(set(seen_hosts)) == 2, f"Expected dual-worker parallel dispatch, got {seen_hosts}"

            # 确认已超分的候选已自动选中
            detail = _req(base, "GET", f"/api/studio/episodes/{eid}")[1]
            for sh in detail["shots"]:
                assert "seedvr2:7b_fp16" in (sh["active_candidate"]["source"] or "")

            # 3) 再次覆盖分镜（例如重拆镜）必须自动清零 story_confirmed
            srv.studio.replace_episode_shots(eid, [{"prompt": "new shot", "duration": 3.0}])
            ep_reset = _req(base, "GET", f"/api/studio/episodes/{eid}")[1]["episode"]
            assert ep_reset["story_confirmed"] is False
        finally:
            srv.stop()
    print("[PASS] R-STORY-BEFORE-UPSCALE gate + dual-worker batch-upscale verified")


def test_auto_voice_anchor_extraction_and_propagation():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # 1) 单测 extract_voice_anchor
        spoken_mp4 = root / "spoken.mp4"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x223344:s=288x512:r=24:d=3.0",
            "-f", "lavfi", "-i", "sine=frequency=300:sample_rate=32000:duration=3.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(spoken_mp4),
        ])
        anchor = vid.extract_voice_anchor(ffmpeg, spoken_mp4, root / "anchor.wav")
        assert anchor is not None and anchor.is_file() and anchor.stat().st_size > 16_000

        # 2) Studio batch-animate：第 1 镜无声纹 -> 自动截出写入角色库 -> 第 2 镜自动拿到 voice_ref_path 启用 ref2va
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            _, pres = _req(base, "POST", "/api/studio/projects", {"name": "声纹自动锁测试", "default_engine": "h3"})
            pid = pres["project"]["id"]
            eid = pres["default_episode"]["id"]
            cid = _req(base, "POST", f"/api/studio/projects/{pid}/characters", {"name": "沈清岚", "role": "公证员"})[1]["character"]["id"]

            sample_png = root / "kf.png"
            vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=288x512:d=0.1", "-frames:v", "1", str(sample_png)])
            shots = srv.studio.replace_episode_shots(eid, [
                {"cast": ["沈清岚"], "dialogue": "沈清岚：现在上午十点整，正式拆封公证遗嘱。", "prompt": "notary shot 1", "duration": 3.0},
                {"cast": ["沈清岚"], "dialogue": "沈清岚：这份公证词早已在公证处备案。", "prompt": "notary shot 2", "duration": 3.0},
            ])
            for s in shots:
                req_up = urllib.request.Request(
                    f"{base}/api/studio/shots/{s['id']}/upload?filename=kf.png",
                    data=sample_png.read_bytes(),
                    headers={"Content-Type": "image/png"},
                    method="POST",
                )
                with urllib.request.urlopen(req_up, timeout=20) as r:
                    assert r.status == 200

            seen_vrefs: list[Path | None] = []
            seen_upscale_flags: list[bool | None] = []

            def _fake_anim(img_path, prompt, aspect, dur, st, out_path: Path, **kw):
                seen_vrefs.append(kw.get("voice_ref_path"))
                seen_upscale_flags.append(kw.get("upscale"))
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_bytes(spoken_mp4.read_bytes())
                return out_path, ("comfy_h3_ref2va:mock" if kw.get("voice_ref_path") else "comfy_h3:mock")

            with patch.object(engines, "animate_shot_i2v", side_effect=_fake_anim):
                # 原稿三秒内念不完，审核应先于调度。按镜头长度精简对白后再验证音色传递。
                status, blocked = _req_err(base, "POST", f"/api/studio/episodes/{eid}/batch-animate",
                                           {"force": True, "chain_frames": False})
                assert status == 409 and "台词过长" in blocked["error"], blocked
                assert not seen_vrefs and not srv.studio.get_batch_job(f"episode:{eid}")
                for shot, line in zip(shots, ("现在拆封遗嘱。", "公证词已备案。")):
                    srv.studio.update_shot(shot["id"], dialogue=f"沈清岚：{line}")
                _req(base, "POST", f"/api/studio/episodes/{eid}/batch-animate", {"force": True, "chain_frames": False})
                for _ in range(60):
                    st = _req(base, "GET", f"/api/studio/episodes/{eid}/batch-status")[1]["batch"]
                    if not st["running"]:
                        break
                    time.sleep(0.05)
                assert st["succeeded"] == 2 and st["failed"] == 0, st

            assert seen_vrefs[0] is None, f"First shot should have no voice_ref yet: {seen_vrefs}"
            assert seen_vrefs[1] is not None and seen_vrefs[1].is_file(), f"Second shot must auto-lock voice_ref: {seen_vrefs}"
            assert all(u is False for u in seen_upscale_flags), f"Unconfirmed episode must pass upscale=False: {seen_upscale_flags}"

            chars = _req(base, "GET", f"/api/studio/projects/{pid}/characters")[1]["characters"]
            ch = next(c for c in chars if c["id"] == cid)
            assert ch["voice_ref_path"].endswith(".wav") and (root / ch["voice_ref_path"]).is_file()
        finally:
            srv.stop()
    print("[PASS] auto voice-anchor extraction & cross-shot ref2va lock verified")


def test_clean_film_export_profile_e2e():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    assert vid.strip_speaker_prefix("沈清岚：现在上午十点整。") == "现在上午十点整。"
    assert vid.strip_speaker_prefix("顾承泽: 签字吧。") == "签字吧。"
    assert vid.strip_speaker_prefix("纯字幕无前缀") == "纯字幕无前缀"

    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        seg1 = work / "s01.mp4"
        seg2 = work / "s02.mp4"
        for p, col in ((seg1, "0x334155"), (seg2, "0x1e293b")):
            vid.run([
                ffmpeg, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c={col}:s=360x640:r=24:d=2.2",
                "-f", "lavfi", "-i", "sine=frequency=260:sample_rate=48000:duration=2.2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(p),
            ])
        cfg = {
            "title": "clean_test",
            "width": 360,
            "height": 640,
            "fps": 24,
            "export_profile": "clean_film",
            "subtitle_preset": "cinema_sub",
            "title_banner": "这段片头花字在纯净版里必须被屏蔽",
            "end_card": "全片完（在纯净版里必须被屏蔽）",
            "transition": "cut",
            "audio_mode": "native",
            "film_finish": False,
            "shots": [{"dialogue": "沈清岚：第一句测试台词。"}, {"dialogue": "周明远：第二句测试台词。"}],
        }
        out = assemble(
            cfg, work, ffmpeg, ffprobe,
            segments=["s01.mp4", "s02.mp4"],
            durations=[2.2, 2.2],
            subtitles=[(0.15, 2.0, "沈清岚：第一句测试台词。"), (2.35, 4.2, "周明远：第二句测试台词。")],
        )
        assert out.is_file()
        ass_txt = (work / "clean_test.ass").read_text(encoding="utf-8")
        srt_txt = (work / "clean_test.srt").read_text(encoding="utf-8")
        assert "沈清岚：" not in ass_txt and "周明远：" not in ass_txt, ass_txt
        assert "沈清岚：" not in srt_txt and "周明远：" not in srt_txt, srt_txt
        assert ",TitleCard," not in ass_txt
        assert "第一句测试台词。" in ass_txt and "第二句测试台词。" in ass_txt
        dur = vid.probe_duration(out, ffmpeg, ffprobe)
        assert 4.0 <= dur <= 4.7, f"Clean film should not append black end card, got {dur}s"
        ok, errs, _warns = verify(out, ffmpeg, ffprobe)
        assert ok, f"Clean film verify failed: {errs}"
    print("[PASS] clean_film export profile (no speaker prefix / no title&end cards / smooth fade) verified")


def test_dual_worker_compute_and_safe_sage_and_long_dialogue():
    # 1) Colab setup/launch AST + 双路 Worker + SafeSageAttention
    setup_code = compute._build_setup_code(
        ["h3", "h3_ref2va", "seedvr2_fp16"],
        use_gdrive_cache=True,
        with_indextts=False,
        enable_h3_safe_sage=True,
    )
    ast.parse(setup_code)
    assert "ComfyUI-MiniMaxH3-SafeSageAttention" in setup_code

    launch_code = compute._build_launch_code("tok_xyz", with_indextts=False, dual_worker=True)
    ast.parse(launch_code)
    assert "8189" in launch_code and "comfy_worker_urls" in launch_code

    # 2) ColabComputeManager 双路 Worker 回填 comfy_worker_hosts
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = StudioStore(root / "studio.db")
        try:
            class _DualDriver:
                def start(self, model_keys, on_stage, cancel_event):
                    return {
                        "comfy_url": "https://w1.trycloudflare.com",
                        "comfy_worker_urls": ["https://w1.trycloudflare.com", "https://w2.trycloudflare.com"],
                        "control_url": "https://ctrl.trycloudflare.com",
                        "control_token": "tok",
                        "gpu": "NVIDIA RTX PRO 6000 Blackwell",
                        "vram_total_gb": 96.0,
                        "vram_free_gb": 94.0,
                    }

                def stop(self):
                    pass

            mgr = compute.ColabComputeManager(root, studio=store, driver=_DualDriver())
            mgr._boot_via_custom_driver(["h3", "h3_ref2va", "seedvr2_fp16"])
            st_comp = mgr.get_status()
            assert st_comp["comfy_worker_urls"] == ["https://w1.trycloudflare.com", "https://w2.trycloudflare.com"]
            assert store.get_settings()["comfy_worker_hosts"] == "https://w1.trycloudflare.com,https://w2.trycloudflare.com"
        finally:
            store.close()

    # 3) SafeSageAttention 图节点接线（默认关闭，开启时注入 LiaowuMiniMaxH3SafeSageAttentionPatch）
    models = {
        "diffusion": "minimax_h3_fl2va_pruned_int8_convrot.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    base_cfg = {"width": 576, "height": 1024, "fps": 24, "steps": 24}
    g_off = graphs.h3_graph(base_cfg, models, "p", 1, 124, "pre")
    assert "15b" not in g_off
    g_on = graphs.h3_graph(dict(base_cfg, h3_safe_sage_attention=True), models, "p", 1, 124, "pre")
    assert g_on["15b"]["class_type"] == "LiaowuMiniMaxH3SafeSageAttentionPatch"
    assert g_on["8"]["inputs"]["model"] == ["15b", 0]

    g_ref_on = graphs.h3_reference_graph(
        dict(base_cfg, h3_safe_sage_attention=True), models, "p", 1, 124, [], "pre", ref_audio_names=["a.wav"]
    )
    assert g_ref_on["16b"]["class_type"] == "LiaowuMiniMaxH3SafeSageAttentionPatch"
    assert g_ref_on["9"]["inputs"]["model"] == ["16b", 0]

    # 4) 36+ 字中文长句强制保底 192 帧（8.0s）防尾字截断
    long_line = "沈清岚：我爸生前早已立下公证遗嘱，名下全部房产与存款归一直照顾他的小女儿所有，谁也改不了！"
    assert engines.estimate_h3_frame_length(4.0, dialogue=long_line, fps=24) == 192
    print("[PASS] dual-worker compute + SafeSageAttention graph + long-dialogue 192f guard verified")


if __name__ == "__main__":
    test_story_before_upscale_gate()
    test_auto_voice_anchor_extraction_and_propagation()
    test_clean_film_export_profile_e2e()
    test_dual_worker_compute_and_safe_sage_and_long_dialogue()
    print("ALL_V5_FULL_OPTIMIZATION_TESTS_PASSED")
