"""v17 电影级配音/配乐/跨镜调色/真L-Cut/多镜切分/人脸相似度门禁全链路回归测试（离线 + 真实 FFmpeg，兼容 CI `python -I`）。"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import sfx, video as vid
from filmkit.pipeline import assemble as assemble_mod, dialogue, face_lock, vlm_qc
from filmkit.serve import compute, compute_scripts
from filmkit.serve.studio_schemas import SettingsPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_av_clip(ffmpeg: str, out: Path, color: str, freq: int, dur: float = 2.4, with_audio: bool = True) -> Path:
    cmd = [
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=24:d={dur:.2f}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur:.2f}"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k"]
    else:
        cmd += ["-an"]
    cmd.append(str(out))
    vid.run(cmd)
    return out


def test_mandarin_sanitizer_and_broadcast_voice_spaces():
    # 1) 纯普通话方言与舞台括号清洗（保留真实词汇“女儿/儿子/儿童”）
    cleaned = dialogue.sanitize_mandarin_dialogue_text("（冷笑）咱干啥去哪儿啊？俺女儿咋办儿？", strict_mandarin=True)
    assert "冷笑" not in cleaned
    assert "干什么" in cleaned and "哪里" in cleaned and "怎么办" in cleaned
    assert "女儿" in cleaned
    assert "啥" not in cleaned and "咋" not in cleaned and "俺" not in cleaned

    # 2) 验证所有 10 种声场均已注册且广播级人声母带链可真实渲染
    for sp in ("indoor_room", "warm_living_room", "car_interior", "outdoor_street",
               "hall_reverb", "phone_call", "close_whisper", "behind_door_ghost", "cemetery_outdoor", "dry"):
        assert sp in vid.VOICE_SPACE_FILTERS, f"缺失声场滤镜: {sp}"

    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v17_dub_") as td:
        tmp = Path(td)
        wav = tmp / "line.wav"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=1.2",
            "-c:a", "pcm_s16le", str(wav),
        ])
        out = vid.make_dialogue_track(
            ffmpeg, tmp,
            [(0.1, "line.wav", "phone_call", 1.0), (1.5, "line.wav", "warm_living_room", 1.0)],
            "_dlg.m4a", total=3.0,
        )
        assert out == "_dlg.m4a" and (tmp / "_dlg.m4a").is_file()
        assert vid.probe_duration(tmp / "_dlg.m4a", ffmpeg, ffprobe) >= 2.5
    print("PASS: Mandarin sanitizer + 10 voice spaces + broadcast vocal chain")


def test_bgm_composer_synth_loop_and_vocal_pocket():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    prompt, mood = sfx.compose_episode_bgm_prompt(
        "live_action_drama",
        "职场面试现场发生惊天反转，保洁阿姨原来是总裁恩人。",
        [{"emotion": "setup"}, {"emotion": "tension"}, {"emotion": "pause"}, {"emotion": "twist"}, {"emotion": "heal"}],
        total_sec=45.0,
    )
    assert mood == "tension_twist"
    assert "purely instrumental" in prompt.lower() and "setup -> tension" in prompt

    with tempfile.TemporaryDirectory(prefix="fk_v17_bgm_") as td:
        tmp = Path(td)
        for m in ("warm_drama", "tension_twist", "comedy_skit"):
            p = sfx.build_cinematic_bgm(ffmpeg, tmp / f"{m}.mp3", mood=m, total_sec=20.0)
            assert p.is_file() and p.stat().st_size > 20_000

        # 验证短于成片的 2s BGM 在 6s 视频中自动无缝循环（尾段不断乐）+ 2.2kHz 人声让位雕刻
        short_bgm = tmp / "short.mp3"
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000:duration=2.0",
            "-c:a", "libmp3lame", "-b:a", "128k", str(short_bgm),
        ])
        v_long = _make_av_clip(ffmpeg, tmp / "v6.mp4", "0x404040", 700, dur=6.0, with_audio=False)
        out = vid.finalize(
            ffmpeg, tmp, "v6.mp4", "looped.mp4",
            bgm=str(short_bgm), bgm_volume=0.5, fade_out=0.5, total=6.0,
            crf=23, preset="ultrafast", loudnorm=False, film_finish="natural",
            bgm_vocal_pocket=True,
        )
        assert out.is_file() and vid.mp4_valid(out, ffmpeg, ffprobe)
        # 抽第 4.0~5.2s 校验仍有真实音频能量（非静音断乐）
        import subprocess
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-ss", "4.0", "-t", "1.2", "-i", str(out), "-af", "volumedetect", "-f", "null", "-"],
            capture_output=True, text=True, errors="replace",
        )
        assert "mean_volume:" in (proc.stderr or "")
        for line in (proc.stderr or "").splitlines():
            if "mean_volume:" in line:
                db = float(line.split("mean_volume:")[1].split("dB")[0].strip())
                assert db > -45.0, f"短 BGM 未自动循环，后段静音 mean_volume={db}dB"
    print("PASS: BGM auto-composer, 3-mood offline synth, seamless looping & vocal-pocket EQ")


def test_multishot_split_colab_latentsync_and_remote_facelock_payload():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v17_ms_") as td:
        tmp = Path(td)
        src = _make_av_clip(ffmpeg, tmp / "multi.mp4", "0x446688", 600, dur=6.0, with_audio=True)
        outs = [tmp / "p1.mp4", tmp / "p2.mp4", tmp / "p3.mp4"]
        written = vid.split_multishot_clip(ffmpeg, src, [2.0, 1.5, 2.5], outs, ffprobe=ffprobe, preset="ultrafast")
        assert len(written) == 3
        durs = [vid.probe_duration(p, ffmpeg, ffprobe) for p in written]
        assert all(vid.mp4_valid(p, ffmpeg, ffprobe) and vid.has_audio(p, ffmpeg, ffprobe) for p in written)
        assert abs(sum(durs) - 6.0) < 0.35 and durs[2] > durs[1]

        # 验证 Colab 模型包与节点安装脚本
        assert "latentsync" in compute.MODEL_BUNDLES and "musetalk" in compute.MODEL_BUNDLES
        assert len(compute.resolve_bundle_items(["latentsync"])) == 2
        setup_code = compute_scripts._build_setup_code(["h3_bf16", "latentsync"], compute.resolve_bundle_items)
        assert "ComfyUI-LatentSyncWrapper" in setup_code

        # 验证远端 /face-lock 透传 angle_adaptive 与 shot_scale
        seen_payload = {}
        raw_bytes = src.read_bytes()
        img = tmp / "face.jpg"
        vid.run([ffmpeg, "-y", "-v", "error", "-i", str(src), "-frames:v", "1", str(img)])

        class _MockFl(BaseHTTPRequestHandler):
            def log_message(self, *a):
                return

            def do_POST(self):
                clen = int(self.headers.get("Content-Length") or "0")
                seen_payload.update(json.loads(self.rfile.read(clen).decode("utf-8")))
                import base64
                resp = json.dumps({"ok": True, "video_b64": base64.b64encode(raw_bytes).decode("ascii")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        srv = HTTPServer(("127.0.0.1", 0), _MockFl)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            applied, meta = face_lock.apply_shot_face_lock(
                src, [(img, "主角")],
                {
                    "face_lock_enabled": True,
                    "face_lock_backend": "remote_gpu",
                    "face_lock_angle_adaptive": True,
                    "face_lock_color_match": False,
                    "face_lock_temporal_blend": 0.0,
                    "_compute_control_url": url,
                    "_compute_control_token": "tok17",
                },
                shot_scale="wide",
            )
            assert applied is True and meta["backend"] == "remote_gpu"
            assert seen_payload.get("angle_adaptive") is True
            assert seen_payload.get("shot_scale") == "wide"
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS: multi-shot split + Colab LatentSync/MuseTalk bundles + remote face-lock shot_scale/angle_adaptive")


def test_cross_shot_color_match_true_lcut_and_face_id_gate():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v17_cinema_") as td:
        tmp = Path(td)
        # 1) 跨镜统一调色实测：暖暗基准镜 vs 冷亮偏移镜 -> 对齐后 Y/U/V 更接近基准
        ref_c = _make_av_clip(ffmpeg, tmp / "ref.mp4", "0x604838", 500, dur=2.0)
        off_c = _make_av_clip(ffmpeg, tmp / "off.mp4", "0xb0b8d8", 500, dur=2.0)
        s_ref = vid.probe_clip_yuv_stats(ffmpeg, ref_c)
        s_before = vid.probe_clip_yuv_stats(ffmpeg, off_c)
        assert s_ref and s_before
        matched_p, applied = vid.match_scene_color_anchor(ffmpeg, ref_c, off_c, tmp / "matched.mp4", ffprobe=ffprobe, strength=0.5, preset="ultrafast")
        assert applied is True and matched_p.is_file()
        s_after = vid.probe_clip_yuv_stats(ffmpeg, matched_p)
        assert s_after and abs(s_after[0] - s_ref[0]) < abs(s_before[0] - s_ref[0])

        # 2) 真语音 L-Cut 端到端实测：说话镜 (3.0s) -> 静默反应镜 (2.4s) 画面提前切入，总时长 < 5.2s
        work = tmp / "work"
        work.mkdir()
        _make_av_clip(ffmpeg, work / "s1.mp4", "0x665544", 780, dur=3.0, with_audio=True)
        _make_av_clip(ffmpeg, work / "s2.mp4", "0x554466", 440, dur=2.4, with_audio=False)
        cfg = {
            "title": "lcut_demo",
            "width": 320, "height": 568, "fps": 24, "crf": 23, "preset": "ultrafast",
            "audio_mode": "native", "transition": "cut", "film_finish": "natural",
            "scene_color_match": True, "true_lcut_enabled": True,
            "audio_jcut_sec": 0.25, "audio_lcut_sec": 0.30,
            "shots": [
                {"dialogue": "林薇：这份简历我亲自签字。", "lip_sync": True, "scene_id": "sc1", "audio_bridge": "lcut"},
                {"dialogue": "", "lip_sync": False, "scene_id": "sc1", "link_prev": True},
            ],
        }
        out_mp4 = assemble_mod.assemble(
            cfg, work, ffmpeg, ffprobe,
            ["s1.mp4", "s2.mp4"], [3.0, 2.4],
            [(0.2, 2.8, "这份简历我亲自签字。")],
        )
        assert out_mp4.is_file() and vid.mp4_valid(out_mp4, ffmpeg, ffprobe) and vid.has_audio(out_mp4, ffmpeg, ffprobe)
        final_dur = vid.probe_duration(out_mp4, ffmpeg, ffprobe)
        assert 4.6 <= final_dur <= 5.15, f"真 L-Cut 未提前切入反应镜，总时长={final_dur:.2f}s"

        # 3) 人脸生物特征余弦相似度门禁测试
        ref_jpg = tmp / "ref.jpg"
        vid.run([ffmpeg, "-y", "-v", "error", "-i", str(ref_c), "-frames:v", "1", str(ref_jpg)])
        fid_res = vlm_qc.compute_face_identity_similarity(ref_jpg, ref_c, ffmpeg=ffmpeg, ffprobe=ffprobe)
        assert fid_res["skipped"] is False and 0.0 <= fid_res["similarity"] <= 1.0

        # 模拟 ArcFace 检测到变脸 (<0.55) 强制拦截
        with patch.object(
            vlm_qc, "compute_face_identity_similarity",
            return_value={"passed": False, "skipped": False, "similarity": 0.32, "min_sim": 0.55, "method": "arcface"},
        ):
            qc_res = vlm_qc.evaluate_shot_clip(
                ref_c, ref_face_path=ref_jpg,
                settings={"vlm_qc_enabled": False, "face_id_qc_enabled": True, "face_id_min_sim": 0.55},
            )
            assert qc_res["passed"] is False and qc_res["face_id"]["similarity"] == 0.32
    print("PASS: cross-shot color match + true dialogue L-Cut + biometric face-ID similarity gate")


def test_v17_settings_compile_and_auto_bgm_route():
    from filmkit.serve.studio_api import create_studio_router

    with tempfile.TemporaryDirectory(prefix="fk_v17_api_") as td:
        tmp = Path(td)
        store = StudioStore(tmp / "studio.db")
        try:
            for k in (
                "bgm_vocal_pocket", "scene_color_match", "true_lcut_enabled",
                "mandarin_strict_clone", "face_id_qc_enabled", "face_id_min_sim",
            ):
                assert k in DEFAULT_SETTINGS, f"DEFAULT_SETTINGS 缺少 {k}"

            req = SettingsPatchReq(
                tts_engine="omnivoice",
                mandarin_strict_clone=True,
                bgm_vocal_pocket=True,
                scene_color_match=True,
                true_lcut_enabled=True,
                face_id_qc_enabled=True,
                face_id_min_sim=0.60,
            )
            store.update_settings(req.model_dump(exclude_none=True))
            proj = store.create_project("测试剧", slug="v17_p", preset="live_action_drama")
            ep = store.create_episode(proj["id"], "第1集", slug="ep01", engine="external", story_text="温情家庭反转微电影")
            img_rel = "assets/v17_p_ep01/s1.png"
            img_abs = tmp / img_rel
            img_abs.parent.mkdir(parents=True, exist_ok=True)
            img_abs.write_bytes(b"fake")
            shots = store.replace_episode_shots(ep["id"], [{
                "shot_type": "image", "duration": 4.0, "dialogue": "奶奶：快进屋喝热茶。",
                "prompt": "温暖客厅", "emotion": "heal", "audio_bridge": "lcut",
            }])
            store.add_shot_candidate(shots[0]["id"], path=img_rel, kind="image", source="test")
            cfg, _ = store.compile_episode_config(tmp, ep["id"])
            assert cfg["tts"] == "omnivoice"
            assert cfg["mandarin_strict_clone"] is True
            assert cfg["bgm_vocal_pocket"] is True
            assert cfg["scene_color_match"] is True
            assert cfg["true_lcut_enabled"] is True
            assert cfg["face_id_min_sim"] == 0.60

            # 测试演播台一键智能配乐路由 POST /api/studio/episodes/{eid}/auto-bgm（零 httpx 依赖，兼容 CI）
            class _FakeSrv:
                def __init__(self, root):
                    self.root = root

            router = create_studio_router(_FakeSrv(tmp), store, require_auth=lambda: None)
            ep_fn = next(
                r.endpoint for r in router.routes
                if getattr(r, "path", "").endswith("/episodes/{eid}/auto-bgm")
            )
            with patch.object(sfx, "generate_lyria_bgm", side_effect=RuntimeError("no key in offline test")):
                body = ep_fn(ep["id"])
            assert body["item"]["engine"] == "cinema_synth"
            assert (tmp / body["item"]["path"]).is_file()
            assert body["episode"]["bgm_path"] == body["item"]["path"]
        finally:
            store.close()
    print("PASS: v17 settings/compile roundtrip + /episodes/{eid}/auto-bgm endpoint")


if __name__ == "__main__":
    test_mandarin_sanitizer_and_broadcast_voice_spaces()
    test_bgm_composer_synth_loop_and_vocal_pocket()
    test_multishot_split_colab_latentsync_and_remote_facelock_payload()
    test_cross_shot_color_match_true_lcut_and_face_id_gate()
    test_v17_settings_compile_and_auto_bgm_route()
    print("ALL v17 optimal dub/bgm/cinema tests passed.")
