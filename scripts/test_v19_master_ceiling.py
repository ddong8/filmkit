#!/usr/bin/env python3
"""v1.9.0 全链路封顶最后五公里离线实测验证（零外部 API/GPU 依赖，真 FFmpeg 实跑）。

验证范围：
1) 现代剧 10 声学空间提示词与 H3 声场全量同步 + speaker_side 与 v1.9.0 设置全栈编译；
2) 同场景连续底噪 Room Tone 合成（单场景 + 跨场景无痕交叉淡化）与 finalize 混音；
3) 台词长于画面时的无感微缓速延展（adapt_clip_duration_to_speech）与 0.18s 口型零偏移闭环；
4) 词级卡点渐亮字幕（\\kf 卡拉 OK）生成与真实 libass 烧录验收；
5) 双人同框局部说话人裁剪 + 内侧羽化贴回（像素级证实非说话人半区 100% 不受污染）+ redrive_dubbed_lips 隔离闭环；
6) 35mm 电影胶片母带封装滤镜（cinema_35mm / natural_doc / clean_digital / none）实压验收；
7) Colab GPU 控制器 AST 校验及 /generate-bgm、/align-words、/foley 本地 HTTP 联调闭环。
"""
from __future__ import annotations

import ast
import base64
import http.server
import json
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import sfx as sfx_mod, video as vid
from filmkit.pipeline import dialogue as dial_mod, lips as lips_mod
from filmkit.serve import compute, engines, studio_schemas
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


def _make_color_clip(ffmpeg: str, out: Path, *, dur: float = 2.0, w: int = 320, h: int = 180, color: str = "0x305080", with_audio: bool = True):
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={color}:s={w}x{h}:d={dur:.2f}:r=24"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={dur:.2f}:sample_rate=48000"]
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(out)]
    vid.run(cmd)


def _sample_rgb(ffmpeg: str, video_path: Path, x: int, y: int) -> tuple[int, int, int]:
    res = subprocess.run(
        [
            ffmpeg, "-v", "error", "-i", str(video_path),
            "-frames:v", "1", "-vf", f"format=rgb24,crop=1:1:{x}:{y}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        capture_output=True, check=True,
    )
    assert len(res.stdout) >= 3, f"expected 3 rgb bytes, got {len(res.stdout)}"
    return res.stdout[0], res.stdout[1], res.stdout[2]


def test_1_acoustic_spaces_and_store_compile():
    # 所有 10 个现代/电影声学空间在 H3 声场提示和拆镜提示词中 100% 同步
    all_spaces = set(vid.VOICE_SPACE_FILTERS.keys())
    h3_spaces = set(engines._H3_SOUNDSCAPE_HINTS.keys())
    assert all_spaces.issubset(h3_spaces), f"missing H3 soundscape hints: {all_spaces - h3_spaces}"

    src = (ROOT / "filmkit/serve/engines.py").read_text(encoding="utf-8")
    for sp in ("warm_living_room", "car_interior", "outdoor_street", "hall_reverb", "phone_call"):
        assert sp in src, f"breakdown prompt missing modern voice_space: {sp}"
    assert "speaker_side" in src

    # DEFAULT_SETTINGS & schemas & SQLite 迁移编译检查
    for k in ("film_mastering", "room_tone", "room_tone_volume", "subtitle_karaoke", "adapt_video_to_speech"):
        assert k in DEFAULT_SETTINGS, f"missing DEFAULT_SETTINGS[{k}]"
        assert k in studio_schemas.SettingsPatchReq.model_fields, f"missing SettingsPatchReq.{k}"
    assert "speaker_side" in studio_schemas.ShotCreateReq.model_fields
    assert "speaker_side" in studio_schemas.ShotPatchReq.model_fields

    with tempfile.TemporaryDirectory(prefix="fk_v19_store_") as td:
        root = Path(td)
        st = StudioStore(root / "studio.db")
        st.update_settings({
            "film_mastering": "cinema_35mm",
            "room_tone": "office_ac",
            "room_tone_volume": 0.08,
            "subtitle_karaoke": True,
            "adapt_video_to_speech": True,
        })
        (root / "assets").mkdir(parents=True, exist_ok=True)
        dummy_img = root / "assets" / "s1.png"
        dummy_img.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
        proj = st.create_project("v19测试项目", preset="live_action_drama")
        ep_std = st.create_episode(proj["id"], "标准短剧集", export_profile="standard")
        sh = st.add_shot(ep_std["id"], dialogue="测试：双人同框左测说话", prompt="two people in office", speaker_side="left")
        assert sh["speaker_side"] == "left"
        st.add_shot_candidate(sh["id"], path="assets/s1.png", kind="image", source="test")
        sh2 = st.update_shot(sh["id"], speaker_side="right", voice_space="phone_call")
        assert sh2["speaker_side"] == "right" and sh2["voice_space"] == "phone_call"

        cfg, _ = st.compile_episode_config(root, ep_std["id"])
        assert cfg["film_mastering"] == "cinema_35mm"
        assert cfg["room_tone"] == "office_ac"
        assert abs(cfg["room_tone_volume"] - 0.08) < 1e-6
        assert cfg["subtitle_karaoke"] is True
        assert cfg["adapt_video_to_speech"] is True
        assert cfg["shots"][0]["speaker_side"] == "right"
        assert cfg["shots"][0]["voice_space"] == "phone_call"

        # 纯净电影版自动克制卡点高亮（subtitle_karaoke=False）
        ep_clean = st.create_episode(proj["id"], "纯净电影集", export_profile="clean_film")
        sh_c = st.add_shot(ep_clean["id"], dialogue="测试：电影克制字幕", prompt="cinema scene")
        st.add_shot_candidate(sh_c["id"], path="assets/s1.png", kind="image", source="test")
        cfg_c, _ = st.compile_episode_config(root, ep_clean["id"])
        assert cfg_c["subtitle_karaoke"] is False
    print("[PASS] Test 1: 10 声学空间全同步 + speaker_side & v1.9.0 全栈存储编译")


def test_2_continuous_room_tone_and_finalize():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    assert sfx_mod.infer_room_tone_for_episode([{"prompt": "雨夜窗外下着细雨"}]) == "rain_window"
    assert sfx_mod.infer_room_tone_for_episode([{"voice_space": "outdoor_street"}]) == "street_distant"
    assert sfx_mod.infer_room_tone_for_episode([{"prompt": "公司面试会议室"}]) == "office_ac"
    assert sfx_mod.infer_room_tone_for_episode([], explicit_tone="none") == ""

    with tempfile.TemporaryDirectory(prefix="fk_v19_rt_") as td:
        wd = Path(td)
        rt_single = sfx_mod.build_continuous_room_tone(ff, wd / "rt_single.m4a", tone="warm_indoor", total_sec=3.0)
        assert rt_single.is_file() and rt_single.stat().st_size > 2000
        d1 = vid.probe_duration(rt_single, ff, fp)
        assert 2.6 <= d1 <= 3.4, f"unexpected single room tone dur: {d1}"

        # 多场景合并与交叉淡化（同场景自动合并，跨场景平滑切换）
        rt_multi = sfx_mod.build_continuous_room_tone(
            ff, wd / "rt_multi.m4a", tone="office_ac", total_sec=4.0,
            scene_segments=[(1.2, "office_ac"), (1.0, "office_ac"), (1.8, "street_distant")],
        )
        assert rt_multi.is_file() and rt_multi.stat().st_size > 2000
        d2 = vid.probe_duration(rt_multi, ff, fp)
        assert 3.5 <= d2 <= 4.4, f"unexpected multi room tone dur: {d2}"

        # 实测 finalize 叠加连续底噪 + 35mm 电影胶片母带封装
        clip = wd / "in.mp4"
        _make_color_clip(ff, clip, dur=2.2)
        out = vid.finalize(
            ff, wd, "in.mp4", "final.mp4",
            total=2.2, loudnorm=True,
            film_mastering="cinema_35mm",
            room_tone_audio=str(rt_single),
            room_tone_volume=0.07,
        )
        assert out.is_file() and vid.mp4_valid(out, ff)
        assert vid.has_audio(out, ff, fp)
    print("[PASS] Test 2: 同场景连续底噪 Room Tone 合成 + finalize 35mm 母带混音")


def test_3_adaptive_speech_duration_and_lipsync_zero_offset():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="fk_v19_adapt_") as td:
        wd = Path(td)
        ddir = wd / "dialogue"
        ddir.mkdir()
        short_vid = wd / "shot1.mp4"
        _make_color_clip(ff, short_vid, dur=2.5, with_audio=True)

        # 生成 3.2s 台词语音（长于 2.5s 画面）
        speech_wav = ddir / "line1.wav"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=320:duration=3.2:sample_rate=48000",
                 "-c:a", "pcm_s16le", str(speech_wav)])

        lines = [(1, "这是一句略微超出镜头长度的台词", "主角", {"voice_space": "warm_living_room"})]
        files = [speech_wav]
        lip_wav, req_dur, tempo_used = dial_mod.prepare_lipsync_shot_audio(
            wd, 1, lines, files, ff, fp, shot_dur=2.5,
        )
        assert lip_wav is not None and lip_wav.is_file()
        # 人声最大允许加速绝不超过 1.08x，杜绝发赶失真
        assert 1.0 <= tempo_used <= 1.0801, f"tempo exceeded natural cap: {tempo_used}"
        assert req_dur >= 3.1, f"expected required_dur >= 3.1s, got {req_dur}"
        lip_dur = vid.probe_duration(lip_wav, ff, fp)
        assert abs(lip_dur - req_dur) <= 0.15, f"lip_wav dur {lip_dur} != req_dur {req_dur}"

        # 无感延展画面匹配台词
        adapted_vid, new_dur, meta = vid.adapt_clip_duration_to_speech(
            ff, fp, short_vid, wd / "shot1_adapt.mp4", req_dur,
        )
        assert meta["adapted"] is True
        assert meta["slowdown"] <= 1.1801
        assert vid.mp4_valid(adapted_vid, ff)
        assert abs(new_dur - req_dur) <= 0.18, f"adapted dur {new_dur} != req_dur {req_dur}"
    print("[PASS] Test 3: 台词自适应无感延展画面 + 0.18s 口型音轨零偏移闭环")


def test_4_karaoke_word_subtitles_and_libass_burn():
    ff = vid.find_ffmpeg(None)
    spans = vid.align_subtitle_words("这份简历，改变了我一生！", 0.2, 3.2)
    assert len(spans) >= 4
    assert abs(spans[0][0] - 0.2) < 0.01
    assert abs(spans[-1][1] - 3.2) < 0.02
    for ws, we, tok in spans:
        assert we > ws and tok

    with tempfile.TemporaryDirectory(prefix="fk_v19_sub_") as td:
        wd = Path(td)
        ass_p = wd / "karaoke.ass"
        vid.write_ass(
            ass_p,
            [(0.2, 1.8, "主角：这份简历，改变了我一生！")],
            width=360, height=640, preset="manga_gold",
            strip_speaker=True, karaoke=True,
        )
        txt = ass_p.read_text(encoding="utf-8")
        assert r"\kf" in txt, "karaoke ASS missing \\kf tags"
        # 验证真实 FFmpeg libass 烧录不报错
        src = wd / "src.mp4"
        _make_color_clip(ff, src, dur=2.0, w=360, h=640, with_audio=False)
        out = wd / "burned.mp4"
        vid.run([
            ff, "-y", "-v", "error", "-i", str(src),
            "-vf", vid.build_ass_filter("karaoke.ass"),
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out),
        ], cwd=wd)
        assert out.is_file() and vid.mp4_valid(out, ff)
    print("[PASS] Test 4: 词级卡点渐亮字幕 (\\kf) 生成与真实 FFmpeg libass 烧录")


def test_5_two_person_localized_lipsync_crop_and_composite():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="fk_v19_crop_") as td:
        wd = Path(td)
        # 构造左红(160x180) + 右蓝(160x180) 双人同框模拟视频
        two_shot = wd / "two_shot.mp4"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0xDD2020:s=160x180:d=1.2:r=24",
            "-f", "lavfi", "-i", "color=c=0x2040DD:s=160x180:d=1.2:r=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2:sample_rate=48000",
            "-filter_complex", "[0:v][1:v]hstack=inputs=2[v]",
            "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(two_shot),
        ])

        crop_meta = vid.crop_speaker_region_for_lipsync(
            ff, fp, two_shot, wd / "left_crop.mp4", speaker_side="left", width_ratio=0.55,
        )
        assert crop_meta["x"] == 0 and crop_meta["w"] == 176 and crop_meta["h"] == 180

        # 模拟口型模型仅对左半区输出纯绿改动视频，验证贴回后右侧静默听众 100% 保持原蓝
        driven_green = wd / "driven_green.mp4"
        _make_color_clip(ff, driven_green, dur=1.2, w=crop_meta["w"], h=crop_meta["h"], color="0x20CC40", with_audio=False)

        comp = vid.composite_lipsync_region(ff, two_shot, driven_green, wd / "comp.mp4", crop_meta, feather_px=16)
        assert comp.is_file() and vid.mp4_valid(comp, ff)
        left_rgb = _sample_rgb(ff, comp, 30, 90)
        right_rgb = _sample_rgb(ff, comp, 290, 90)
        assert left_rgb[1] > 150 and left_rgb[0] < 90, f"expected green on driven left speaker, got {left_rgb}"
        assert right_rgb[2] > 160 and right_rgb[1] < 100, f"non-speaker right side polluted! got {right_rgb}"

        # 端到端 mock ComfyClient 验证 redrive_dubbed_lips(speaker_side="left") 自动走局部隔离
        dub_wav = wd / "dub.wav"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=520:duration=1.2:sample_rate=48000",
                 "-c:a", "pcm_s16le", str(dub_wav)])

        uploaded_shapes = []
        class _MockClient:
            def has_node(self, name):
                return name in ("LatentSyncNode", "VHS_LoadVideo", "VHS_VideoCombine")
            def upload(self, path):
                p = Path(path)
                if p.suffix == ".mp4":
                    uploaded_shapes.append(vid.probe_resolution(p, ff, fp))
                return {"name": p.name}
            def submit(self, graph):
                return "pid-v19"
            def wait(self, pid, timeout=60, on_tick=None):
                return {"outputs": {"out": {"gifs": [{"filename": "mock_out.mp4", "subfolder": "", "type": "output"}]}}}
            def outputs(self, entry, kinds=("videos", "gifs", "images")):
                return [{"filename": "mock_out.mp4", "subfolder": "", "type": "output"}]
            def download(self, item, dest):
                import shutil
                shutil.copy2(driven_green, dest)

        out_lips, lmeta = lips_mod.redrive_dubbed_lips(
            _MockClient(), two_shot, dub_wav, wd / "redrive_out.mp4",
            mode="latentsync", fps=24, width=320, height=180,
            speaker_side="left", ffmpeg=ff, ffprobe=fp, fail_open=False,
        )
        assert lmeta["applied"] is True
        assert lmeta["speaker_isolated"] is True
        assert uploaded_shapes and uploaded_shapes[0][0] < 320, f"expected cropped upload width < 320, got {uploaded_shapes}"
        assert out_lips.is_file() and vid.mp4_valid(out_lips, ff)
    print("[PASS] Test 5: 双人同框局部说话人隔离裁剪 + 羽化贴回 + redrive_dubbed_lips 闭环")


def test_6_film_mastering_presets():
    ff = vid.find_ffmpeg(None)
    f35 = vid.build_film_mastering_filter("cinema_35mm")
    assert f35 and "noise=c0s=2.2" in f35 and "vignette=" in f35 and "curves=" in f35
    flum = vid.build_film_mastering_filter("luminous_portrait")
    assert flum and "curves=" in flum and "vignette=" not in flum and "noise=" not in flum
    assert vid.build_film_mastering_filter("natural_doc") and "vignette=" not in vid.build_film_mastering_filter("natural_doc")
    assert vid.build_film_mastering_filter("clean_digital") and "noise=" not in vid.build_film_mastering_filter("clean_digital")
    assert vid.build_film_mastering_filter("none") is None

    with tempfile.TemporaryDirectory(prefix="fk_v19_fm_") as td:
        wd = Path(td)
        src = wd / "src.mp4"
        _make_color_clip(ff, src, dur=1.0, w=320, h=180, color="0xB09078", with_audio=False)
        out = wd / "m35.mp4"
        vid.run([ff, "-y", "-v", "error", "-i", str(src), "-vf", f35, "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out)])
        assert out.is_file() and vid.mp4_valid(out, ff)
    print("[PASS] Test 6: 35mm 电影胶片母带封装预设与实压校验")


def test_7_colab_controller_ast_and_remote_audio_routes():
    code = compute._build_launch_code("tok-v19")
    ast.parse(code)
    for marker in ("/generate-bgm", "/align-words", "/foley", "bgm_gen", "align_words", "foley", "ACEStepPipeline"):
        assert marker in code, f"launch code missing {marker}"

    # 本地临时 HTTP 模拟 Colab 控制端验证 3 条远程音频/对齐接口闭环
    fake_mp3 = b"ID3" + b"\x00" * 512
    fake_wav = b"RIFF" + b"\x00" * 512

    class _Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            return
        def do_POST(self):
            assert self.headers.get("Authorization") == "Bearer tok-v19"
            n = int(self.headers.get("Content-Length") or "0")
            body = json.loads(self.rfile.read(n).decode("utf-8"))
            if self.path == "/generate-bgm":
                resp = {"ok": True, "engine": "acestep", "model": "ACE-Step-v1-3.5B", "audio_b64": base64.b64encode(fake_mp3).decode("ascii")}
            elif self.path == "/align-words":
                resp = {"ok": True, "method": "faster_whisper", "words": [
                    {"word": "这份", "start": 0.0, "end": 0.45},
                    {"word": "简历", "start": 0.45, "end": 0.95},
                ]}
            elif self.path == "/foley":
                assert body.get("video_b64")
                resp = {"ok": True, "model": "mmaudio", "audio_b64": base64.b64encode(fake_wav).decode("ascii")}
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        with tempfile.TemporaryDirectory(prefix="fk_v19_rem_") as td:
            wd = Path(td)
            r_bgm = sfx_mod.generate_remote_gpu_bgm(base_url, "tok-v19", "warm piano score", wd / "bgm.mp3", duration_sec=30.0)
            assert r_bgm["engine"] == "acestep" and (wd / "bgm.mp3").stat().st_size == len(fake_mp3)

            dummy_aud = wd / "s.wav"
            dummy_aud.write_bytes(fake_wav)
            aligned = vid.align_subtitle_words("这份简历", 1.0, 2.0, audio_path=dummy_aud, control_url=base_url, control_token="tok-v19")
            assert len(aligned) == 2 and aligned[0][2] == "这份" and aligned[1][2] == "简历"

            dummy_mp4 = wd / "c.mp4"
            dummy_mp4.write_bytes(b"ftypmp42" + b"\x00" * 512)
            r_foley = sfx_mod.generate_remote_foley(base_url, "tok-v19", dummy_mp4, wd / "foley.wav")
            assert r_foley["applied"] is True and r_foley["model"] == "mmaudio"
    finally:
        srv.shutdown()
        srv.server_close()
    print("[PASS] Test 7: Colab GPU 控制端 AST 校验 + /generate-bgm & /align-words & /foley 联调闭环")


def test_8_v193_smart_facelock_skip_and_portrait_deoil_defaults():
    import inspect
    from unittest import mock
    from filmkit.pipeline import face_lock, vlm_qc

    # 1) 验证柔化版 luminous_portrait 与高通透防油 blend_upscale_matte 默认参数
    flum = vid.build_film_mastering_filter("luminous_portrait")
    assert flum and "0.48/0.515" in flum and "0.76/0.785" in flum and "unsharp=3:3:0.20" in flum
    sig = inspect.signature(vid.blend_upscale_matte)
    assert sig.parameters["detail_strength"].default == 0.88
    assert sig.parameters["highlight_threshold"].default == 145
    assert sig.parameters["highlight_floor"].default == 0.25
    assert sig.parameters["grain"].default == 0.9

    # 2) 验证原生 512 维 ArcFace 达标 (>=0.62) 自动跳过 256px 换脸防 3/4 侧脸磨皮畸变；未达标 (<0.62) 或阈值设为 0 时正常执行锁脸
    assert face_lock.DEFAULT_FACE_LOCK_SKIP_SIM == 0.62
    assert DEFAULT_SETTINGS["face_lock_skip_if_sim_ge"] == 0.62
    assert "face_lock_skip_if_sim_ge" in studio_schemas.SettingsPatchReq.model_fields

    with tempfile.TemporaryDirectory(prefix="fk_v193_fl_") as td:
        wd = Path(td)
        ref = wd / "ref.jpg"
        clip = wd / "clip.mp4"
        ref.write_bytes(b"\xff\xd8\xff\xd9")
        clip.write_bytes(b"ftypmp42" + b"\x00" * 512)

        lock_calls = []

        def _fake_lock(vp, op, **kw):
            lock_calls.append(vp)
            op.write_bytes(vp.read_bytes())
            return op, {"applied": True}

        # Case A: ArcFace = 0.79 >= 0.75 -> 自动跳过换脸保护自然五官
        with mock.patch.object(
            vlm_qc, "compute_face_identity_similarity",
            return_value={"skipped": False, "similarity": 0.792, "method": "arcface_facefusion_onnx"},
        ), mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
            applied, meta = face_lock.apply_shot_face_lock(
                clip, [(ref, "女主")], {"face_lock_enabled": True},
            )
            assert applied is False
            assert meta["reason"] == "native_sim_sufficient"
            assert abs(meta["similarity"] - 0.792) < 1e-4
            assert len(lock_calls) == 0

        # Case B: ArcFace = 0.61 < 0.75 -> 正常触发锁脸修正
        with mock.patch.object(
            vlm_qc, "compute_face_identity_similarity",
            return_value={"skipped": False, "similarity": 0.61, "method": "arcface_facefusion_onnx"},
        ), mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
            applied, meta = face_lock.apply_shot_face_lock(
                clip, [(ref, "女主")], {"face_lock_enabled": True},
            )
            assert applied is True and len(lock_calls) == 1

        # Case C: 显式设 face_lock_skip_if_sim_ge=0.0 -> 强制执行锁脸不跳过
        with mock.patch.object(
            vlm_qc, "compute_face_identity_similarity",
            return_value={"skipped": False, "similarity": 0.88, "method": "arcface_facefusion_onnx"},
        ), mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
            applied, meta = face_lock.apply_shot_face_lock(
                clip, [(ref, "女主")], {"face_lock_enabled": True, "face_lock_skip_if_sim_ge": 0.0},
            )
            assert applied is True and len(lock_calls) == 2

        # Case D: StudioStore 编译透传 face_lock_skip_if_sim_ge 与默认 temporal_blend=0.0
        st = StudioStore(wd / "studio.db")
        try:
            st.update_settings({"face_lock_skip_if_sim_ge": 0.78})
            proj = st.create_project("v193测试")
            ep = st.create_episode(proj["id"], "EP1", engine="h3")
            st.add_shot(ep["id"], prompt="close up")
            cfg, _ = st.compile_episode_config(wd, ep["id"])
            assert abs(cfg["face_lock_skip_if_sim_ge"] - 0.78) < 1e-6
            assert abs(cfg["face_lock_temporal_blend"] - 0.0) < 1e-6
        finally:
            st.close()
    print("[PASS] Test 8: v1.9.3 原生达标智能跳过换脸防畸变 + 防过曝柔化人像曲线 + 高通透防油超分默认值")


def test_9_v195_multiframe_identity_picker_and_tts_acting_retry():
    from unittest import mock
    from filmkit.pipeline import vlm_qc

    # 1) 验证 pick_best_identity_candidate 按多帧均值 + 最低帧选出最像原照候选
    with tempfile.TemporaryDirectory(prefix="fk_v195_id_") as td:
        wd = Path(td)
        ref = wd / "ref.jpg"
        c1, c2, c3 = wd / "c1.mp4", wd / "c2.mp4", wd / "c3.mp4"
        for p in (ref, c1, c2, c3):
            p.write_bytes(b"stub")
        scores = {
            str(c1): {"skipped": False, "mean": 0.77, "min": 0.72, "per_frame": [0.77], "method": "arcface_facefusion_multi"},
            str(c2): {"skipped": False, "mean": 0.84, "min": 0.79, "per_frame": [0.84], "method": "arcface_facefusion_multi"},
            str(c3): {"skipped": False, "mean": 0.84, "min": 0.82, "per_frame": [0.84], "method": "arcface_facefusion_multi"},
        }
        with mock.patch.object(vlm_qc, "score_clip_identity", side_effect=lambda r, c, **kw: scores[str(c)]):
            best, all_sc = vlm_qc.pick_best_identity_candidate(ref, [c1, c2, c3])
            assert best == c3 and len(all_sc) == 3

        # 验证 _compute_arcface_via_local_facefusion 传给子进程的是绝对路径（防止 chdir 到 FaceFusion 目录后相对路径失败）
        seen_args = []
        def _fake_run(cmd, **kw):
            seen_args.extend(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok": true, "similarity": 0.85}\n', stderr="")
        with mock.patch("filmkit.pipeline.face_lock.resolve_facefusion_env", return_value=(Path("/tmp/ff"), Path("/tmp/py"))), \
             mock.patch("subprocess.run", side_effect=_fake_run):
            res = vlm_qc._compute_arcface_via_local_facefusion(Path("rel_ref.jpg"), Path("rel_frame.jpg"), min_sim=0.55)
            assert res and res["similarity"] == 0.85
            assert Path(seen_args[-2]).is_absolute() and Path(seen_args[-1]).is_absolute()

    # 2) 验证 dialogue._synth_gemini_tts 容错重试路径保留角色 acting 表演指导，不再硬编码退化为「suspenseful」
    d_src = (ROOT / "filmkit/pipeline/dialogue.py").read_text(encoding="utf-8")
    assert "dramatic suspenseful Mandarin voice" not in d_src
    assert "short_prompt =" in d_src and "acting[:80]" in d_src
    print("[PASS] Test 9: v1.9.5 多帧 ArcFace 候选选脸 + 子进程绝对路径修复 + Gemini TTS 重试保留角色表演指导")


if __name__ == "__main__":
    test_1_acoustic_spaces_and_store_compile()
    test_2_continuous_room_tone_and_finalize()
    test_3_adaptive_speech_duration_and_lipsync_zero_offset()
    test_4_karaoke_word_subtitles_and_libass_burn()
    test_5_two_person_localized_lipsync_crop_and_composite()
    test_6_film_mastering_presets()
    test_7_colab_controller_ast_and_remote_audio_routes()
    test_8_v193_smart_facelock_skip_and_portrait_deoil_defaults()
    test_9_v195_multiframe_identity_picker_and_tts_acting_retry()
    print("ALL_V19_TESTS_PASSED")
