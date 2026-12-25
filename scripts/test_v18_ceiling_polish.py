"""v18 封顶优化回归测试（离线 + 真实 FFmpeg，兼容 CI `python -I`）：
1) 克隆配音覆盖原生音画：OmniVoice 显式覆盖 H3/Omni 成片不再被强压成 none，自动开启 suppress_native_speech 与 redrive_dubbed_lips，且 native_h3 默认仍零叠音；
2) 逐镜人声响度对齐：一轻(-28dB)一响(-12dB)两镜拼接后平均音量自动收敛一致，纯静音空镜不被拉大底噪；
3) 真实换镜帧吸附多镜切分：FFmpeg detect_scene_cuts 精准探测合成视频的真实换镜点并在 ±1.2s 内吸附切分；
4) 角色库 voice_ref_text 持久化、Schema 校验与 compile_episode_config 透传；
5) 远端 Colab GPU /face-similarity 512 维 ArcFace 余弦门禁联调 + 启动脚本 AST 校验。
"""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.pipeline import vlm_qc
from filmkit.serve import compute
from filmkit.serve.studio_schemas import CharacterCreateReq, CharacterPatchReq, SettingsPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_clip_vol(ffmpeg: str, out: Path, color: str, freq: int, vol_db: float, dur: float = 1.6) -> Path:
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=24:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur:.2f}",
        "-af", f"volume={vol_db:+.1f}dB",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
        str(out),
    ])
    return out


def test_clone_override_vs_native_zero_double_dub_and_voice_ref_text():
    with tempfile.TemporaryDirectory(prefix="fk_v18_store_") as td:
        root = Path(td)
        store = StudioStore(root / "studio.db")
        try:
            assert "shot_loudness_match" in DEFAULT_SETTINGS
            c_req = CharacterCreateReq(name="奶奶", role="主角", voice_ref_text="今天天气真暖和，快进屋喝热茶。")
            c_patch = CharacterPatchReq(voice_ref_text="这是更新后的纯普通话参考文本。")
            s_patch = SettingsPatchReq(shot_loudness_match=True)
            assert c_req.voice_ref_text and c_patch.voice_ref_text and s_patch.shot_loudness_match is True

            proj = store.create_project("亲情微电影", slug="v18_p", preset="live_action_drama")
            ch = store.create_character(proj["id"], "奶奶", role="主角", voice_ref_text=c_req.voice_ref_text)
            assert ch["voice_ref_text"] == c_req.voice_ref_text
            ch2 = store.update_character(ch["id"], voice_ref_text=c_patch.voice_ref_text)
            assert ch2["voice_ref_text"] == c_patch.voice_ref_text

            ep = store.create_episode(proj["id"], "第1集", slug="ep01", engine="external")
            clip_rel = "assets/v18_p_ep01/s1.mp4"
            (root / clip_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / clip_rel).write_bytes(b"MP4")
            shots = store.replace_episode_shots(ep["id"], [{
                "shot_type": "clip", "duration": 4.0, "dialogue": "奶奶：快进屋喝口热茶。", "prompt": "客厅暖光",
            }])
            store.add_shot_candidate(shots[0]["id"], path=clip_rel, kind="clip", source="comfy_h3:bf16")

            # 1) 默认 native_h3 遇到 H3 成片仍保持零叠音 (tts=none)
            cfg_nat, _ = store.compile_episode_config(root, ep["id"])
            assert cfg_nat["tts"] == "none"
            assert cfg_nat["suppress_native_speech"] is False
            assert cfg_nat["voice_ref_texts"]["奶奶"] == c_patch.voice_ref_text

            # 2) 用户显式切到 omnivoice 克隆配音时，不再被覆盖成 none，自动开启去原人声与口型重驱动
            store.update_settings({"tts_engine": "omnivoice", "lip_redrive_mode": "latentsync"})
            cfg_ov, _ = store.compile_episode_config(root, ep["id"])
            assert cfg_ov["tts"] == "omnivoice"
            assert cfg_ov["suppress_native_speech"] is True
            assert cfg_ov["redrive_dubbed_lips"] is True
            assert cfg_ov["shot_loudness_match"] is True
        finally:
            store.close()
    print("PASS: OmniVoice clone override + suppress_native_speech + voice_ref_text persistence")


def test_per_shot_loudness_alignment_and_suppress_native_speech_finalize():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v18_loud_") as td:
        tmp = Path(td)
        # 一轻 (~-28dB 真实轻声对白) 一响 (~-14dB 响亮对白) 两段镜头 + 一段纯静音 (-75dB) 空镜
        _make_clip_vol(ffmpeg, tmp / "quiet.mp4", "0x334455", 660, -7.0, dur=1.6)
        _make_clip_vol(ffmpeg, tmp / "loud.mp4", "0x554433", 660, +7.0, dur=1.6)
        _make_clip_vol(ffmpeg, tmp / "silent.mp4", "0x222222", 660, -55.0, dur=1.2)

        q_before = vid.probe_mean_volume_db(ffmpeg, tmp / "quiet.mp4")
        l_before = vid.probe_mean_volume_db(ffmpeg, tmp / "loud.mp4")
        assert q_before is not None and l_before is not None and abs(l_before - q_before) > 10.0

        out_aud = vid.concat_audio(
            ffmpeg, tmp, ["quiet.mp4", "loud.mp4", "silent.mp4"], [1.6, 1.6, 1.2],
            "_norm.m4a", ffprobe, normalize_shots=True, lip_sync_flags=[True, True, False],
        )
        assert out_aud == "_norm.m4a"
        # 温和限幅 [-6.0, +5.5] dB 保留表演动态，响度差显著收敛且静音/无词镜保持原样
        q_after = vid.probe_mean_volume_db(ffmpeg, tmp / "_a00.wav")
        l_after = vid.probe_mean_volume_db(ffmpeg, tmp / "_a01.wav")
        s_after = vid.probe_mean_volume_db(ffmpeg, tmp / "_a02.wav")
        assert q_after is not None and l_after is not None and s_after is not None
        assert abs(l_after - q_after) < abs(l_before - q_before) - 4.0, f"逐镜响度未收敛: q={q_after}, l={l_after}"
        assert s_after < -55.0, f"静音空镜被误拉升: {s_after}"

        # 校验 finalize(suppress_native_speech=True) 正常执行无滤镜语法错
        dlg = tmp / "dlg.wav"
        vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=48000:duration=2.0", "-c:a", "pcm_s16le", str(dlg)])
        vid.concat_video(ffmpeg, tmp, ["quiet.mp4", "loud.mp4"], "_cat.mp4")
        out_mp4 = vid.finalize(
            ffmpeg, tmp, "_cat.mp4", "suppressed.mp4",
            native_audio="_norm.m4a", dialogue_audio=str(dlg),
            total=3.2, crf=23, preset="ultrafast",
            suppress_native_speech=True,
        )
        assert out_mp4.is_file() and vid.mp4_valid(out_mp4, ffmpeg, ffprobe) and vid.has_audio(out_mp4, ffmpeg, ffprobe)
    print("PASS: per-shot loudness alignment + suppress_native_speech finalize")


def test_scene_cut_snapped_multishot_split():
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    with tempfile.TemporaryDirectory(prefix="fk_v18_scdet_") as td:
        tmp = Path(td)
        # 构造真实换镜点在 2.40s（而非计划的 2.00s）的双镜连续视频（红 -> 亮青强视觉切换）
        _make_clip_vol(ffmpeg, tmp / "a.mp4", "0xdd1111", 500, -16.0, dur=2.40)
        _make_clip_vol(ffmpeg, tmp / "b.mp4", "0x11eedd", 700, -16.0, dur=2.60)
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(tmp / "a.mp4"), "-i", str(tmp / "b.mp4"),
            "-filter_complex", "[0:v][0:a][1:v][1:a]concat=n=2:v=1:a=1[v][a]",
            "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", str(tmp / "joined.mp4"),
        ])
        cuts = vid.detect_scene_cuts(ffmpeg, tmp / "joined.mp4", threshold=0.25)
        assert any(abs(c - 2.40) < 0.20 for c in cuts), f"未探测到 2.40s 真实换镜点: {cuts}"

        # 计划比例为 [2.0, 3.0]（计划切点 2.0s），开启 snap_scene_cuts 后应吸附到 ~2.40s！
        outs = [tmp / "s1.mp4", tmp / "s2.mp4"]
        vid.split_multishot_clip(
            ffmpeg, tmp / "joined.mp4", [2.0, 3.0], outs,
            ffprobe=ffprobe, snap_scene_cuts=True, snap_window=1.0, preset="ultrafast",
        )
        d1 = vid.probe_duration(outs[0], ffmpeg, ffprobe)
        assert abs(d1 - 2.40) < 0.25, f"切分点未吸附到真实换镜帧 2.40s，实际 d1={d1:.2f}s"
    print("PASS: scene-cut-snapped multi-shot splitting")


def test_remote_arcface_similarity_endpoint_and_ast():
    # 1) Colab 启动脚本 AST 语法校验（含新增 /face-similarity 端点）
    launch_code = compute._build_launch_code("tok_v18", with_indextts=False)
    ast.parse(launch_code)
    assert '"/face-similarity"' in launch_code and "face_similarity" in launch_code

    # 2) Mock 远端 GPU /face-similarity 返回低相似度 -> evaluate_shot_clip 严格拦截
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)
    seen = {}

    class _MockSim(BaseHTTPRequestHandler):
        def log_message(self, *a):
            return

        def do_POST(self):
            seen["path"] = self.path
            clen = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(clen).decode("utf-8"))
            seen["has_b64"] = bool(body.get("ref_image_b64") and body.get("frame_image_b64"))
            resp = json.dumps({"ok": True, "similarity": 0.41, "method": "arcface_remote_gpu"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(resp)))
            self.end_headers()
            self.wfile.write(resp)

    srv = HTTPServer(("127.0.0.1", 0), _MockSim)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        with tempfile.TemporaryDirectory(prefix="fk_v18_arc_") as td:
            tmp = Path(td)
            clip = _make_clip_vol(ffmpeg, tmp / "c.mp4", "0x445566", 500, -16.0, dur=1.2)
            ref = tmp / "ref.jpg"
            vid.run([ffmpeg, "-y", "-v", "error", "-i", str(clip), "-frames:v", "1", str(ref)])
            url = f"http://127.0.0.1:{srv.server_address[1]}"
            res = vlm_qc.evaluate_shot_clip(
                clip, ref_face_path=ref,
                settings={
                    "vlm_qc_enabled": False,
                    "face_id_qc_enabled": True,
                    "face_id_min_sim": 0.55,
                    "_compute_control_url": url,
                    "_compute_control_token": "tok_v18",
                },
                ffmpeg=ffmpeg, ffprobe=ffprobe,
            )
            assert seen.get("path") == "/face-similarity" and seen.get("has_b64") is True
            assert res["passed"] is False
            assert res["face_id"]["method"] == "arcface_remote_gpu"
            assert res["face_id"]["similarity"] == 0.41
    finally:
        srv.shutdown()
        srv.server_close()
    print("PASS: remote GPU /face-similarity 512-d ArcFace gate & launch AST")


if __name__ == "__main__":
    test_clone_override_vs_native_zero_double_dub_and_voice_ref_text()
    test_per_shot_loudness_alignment_and_suppress_native_speech_finalize()
    test_scene_cut_snapped_multishot_split()
    test_remote_arcface_similarity_endpoint_and_ast()
    print("ALL v18 ceiling polish tests passed.")
