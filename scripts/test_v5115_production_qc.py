#!/usr/bin/env python3
"""FilmKit v5.11.5 Production & QC 深度去负优化 12 项回归测试（纯离线，仅依赖 FFmpeg + NumPy + 标准库，严禁 PIL）。"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import types
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import production as prod
from filmkit import sfx as sfx_mod
from filmkit import video as vid
from filmkit.pipeline import audio_sync, direction, face_lock, gnm_face_qc, vlm_qc


def _make_clip(ff: str, dst: Path, *, dur: float = 2.0, size: str = "320x560", freq: int = 440, color: str = "0x335577") -> Path:
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s={size}:r=24:d={dur}",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(dst),
        ],
        check=True,
    )
    return dst


def _make_synthetic_729(
    *,
    lip_open_px: float = 4.0,
    mouth_w_px: float = 64.0,
    ear: float = 0.28,
    brow_h_px: float = 28.0,
    gaze_dx: float = 0.0,
    gaze_dy: float = 0.0,
    yaw_px: float = 0.0,
    sigma_px: float = 1.0,
    far_eye_sigma_px: float | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pts = np.full((729, 2), [224.0, 224.0], dtype=np.float32)
    pts[0] = [120.0, 90.0]
    pts[10] = [328.0, 360.0]
    l_eye_c = np.array([274.0, 180.0], dtype=np.float32)
    r_eye_c = np.array([174.0, 180.0], dtype=np.float32)
    eye_w = 40.0
    eye_h = max(2.0, eye_w * ear)

    def _ring(indices: tuple[int, ...], cx: float, cy: float, rx: float, ry: float) -> None:
        n = len(indices)
        for k, idx in enumerate(indices):
            ang = 2.0 * math.pi * k / max(1, n)
            pts[idx] = [cx + rx * math.cos(ang), cy + ry * math.sin(ang)]

    _ring(gnm_face_qc._LEFT_EYE_IDX, l_eye_c[0], l_eye_c[1], eye_w * 0.5, eye_h * 0.5)
    _ring(gnm_face_qc._RIGHT_EYE_IDX, r_eye_c[0], r_eye_c[1], eye_w * 0.5, eye_h * 0.5)
    _ring(gnm_face_qc._LEFT_IRIS_IDX, l_eye_c[0] + gaze_dx * eye_w, l_eye_c[1] + gaze_dy * eye_h, 8.0, 8.0)
    _ring(gnm_face_qc._RIGHT_IRIS_IDX, r_eye_c[0] + gaze_dx * eye_w, r_eye_c[1] + gaze_dy * eye_h, 8.0, 8.0)
    _ring(gnm_face_qc._LEFT_BROW_IDX, l_eye_c[0], l_eye_c[1] - brow_h_px, 24.0, 3.0)
    _ring(gnm_face_qc._RIGHT_BROW_IDX, r_eye_c[0], r_eye_c[1] - brow_h_px, 24.0, 3.0)
    for idx in gnm_face_qc._NOSE_REF_IDX:
        pts[idx] = [224.0 + yaw_px, 224.0]
    _ring(gnm_face_qc._INNER_LIP_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.42, max(0.5, lip_open_px * 0.52))
    _ring(gnm_face_qc._INNER_LIP_CORE_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.36, max(0.5, lip_open_px * 0.48))
    _ring(gnm_face_qc._OUTER_LIP_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.5, max(5.0, lip_open_px * 0.7 + 8.0))
    sig = np.full((729,), float(sigma_px), dtype=np.float32)
    if far_eye_sigma_px is not None:
        for idx in gnm_face_qc._RIGHT_EYE_IDX + gnm_face_qc._RIGHT_IRIS_IDX:
            sig[idx] = float(far_eye_sigma_px)
    return pts, sig, pts.copy()


def test_01_resolution_1080p_proportional() -> None:
    s_v = prod.FilmSpec(slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "", aspect="vertical")
    s_l = prod.FilmSpec(slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "", aspect="landscape")
    s_sq = prod.FilmSpec(slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "", aspect="square")
    s_916 = prod.FilmSpec(
        slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "",
        aspect="vertical", h3_cfg={"width": 720, "height": 1280},
    )
    assert s_v.resolution_1080p() == (1080, 1890)
    assert s_l.resolution_1080p() == (1890, 1080)
    assert s_sq.resolution_1080p() == (1080, 1080)
    assert s_916.resolution_1080p() == (1080, 1920)
    assert s_v.resolution_1080p((576, 1024)) == (1080, 1920)


def test_02_zero_face_detection_not_skipped_and_rejected(tmp_path: Path) -> None:
    ff = vid.find_ffmpeg(None)
    ref = tmp_path / "ref.jpg"
    clip = _make_clip(ff, tmp_path / "clip.mp4", dur=1.2)
    vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xdcb49a:s=256x256:d=0.1", "-frames:v", "1", str(ref)])

    # 1) 检测器缺失 -> skipped=True
    with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=None):
        r_miss = vlm_qc.score_clip_identity_multi([ref], clip, frames=3, ffmpeg=ff)
        assert r_miss["skipped"] is True

    # 2) 检测器正常运行但 0 帧检出人脸 -> skipped=False, no_face_detected=True, detected_frames=0
    fake_proc = types.SimpleNamespace(returncode=0, stdout=json.dumps({"ok": [True], "sims": [[None, None, None]], "faces": [0, 0, 0]}))
    orig_run = subprocess.run

    def _run_hook(cmd, **kw):
        if isinstance(cmd, list) and "-c" in cmd and any("all_embs" in str(x) for x in cmd):
            return fake_proc
        return orig_run(cmd, **kw)

    with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=(tmp_path, Path(sys.executable))), \
         mock.patch("filmkit.pipeline.vlm_qc.subprocess.run", side_effect=_run_hook):
        r_zero = vlm_qc.score_clip_identity_multi([ref], clip, frames=3, ffmpeg=ff)
        assert r_zero["skipped"] is False
        assert r_zero["no_face_detected"] is True
        assert r_zero["worst_mean"] == 0.0 and r_zero["worst_presence"] == 0.0
        assert r_zero["detected_frames"] == 0
        r_single = vlm_qc.score_clip_identity(ref, clip, frames=3, ffmpeg=ff)
        assert r_single["skipped"] is False and r_single["no_face_detected"] is True and r_single["detected_frames"] == 0

    # 3) 应出镜角色 0 帧检出人脸：judge_scene_candidate 拦截，_fast_take_acceptable 拦截，_candidate_rank_key 绝不给 id_severe_ok=1
    shot_cu = {"idx": 1, "min_id": 0.65, "beats": [{"at": 0.0, "scale": "closeup", "focus": "lin", "speaker": "lin", "line": "说话"}]}
    pb_zero = {"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.0, "presence": 0.0, "detected_frames": 0, "no_face_detected": True, "skipped": False}
    j_zero = prod.judge_scene_candidate(shot_cu, {"per_beat": [pb_zero]}, vlm_ok=True, asr_ok=True)
    assert j_zero["passed"] is False and any("0帧检出人脸" in r for r in j_zero["reasons"])

    # 豁免镜头（wide / no_face / offscreen）仍放行
    for exempt_shot, exempt_pb in (
        ({"idx": 2, "beats": [{"at": 0.0, "scale": "wide"}]}, {**pb_zero, "scale": "wide"}),
        ({"idx": 3, "no_face": True, "beats": [{"at": 0.0, "scale": "closeup", "no_face": True}]}, {**pb_zero, "no_face": True}),
        ({"idx": 4, "offscreen": True, "beats": [{"at": 0.0, "scale": "closeup", "offscreen": True}]}, {**pb_zero, "offscreen": True}),
    ):
        assert prod.judge_scene_candidate(exempt_shot, {"per_beat": [exempt_pb]}, vlm_ok=True, asr_ok=True)["passed"] is True

    zero_rec = {
        "tag": "fast0", "asr_ok": True, "vlm_ok": True,
        "judge": j_zero,
        "vlm": {"passed": True, "skipped": False, "overall_score": 7.6, "min_subscore": 7.0, "scores": {"performance": 7.5, "framing": 7.5, "style": 7.5, "artifact": 7.5}},
        "identity": {"per_beat": [pb_zero]},
        "dynamics": {"skipped": True},
    }
    side_rec = {
        "tag": "fast1", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.49, "beat_mean": 0.49},
        "vlm": {"passed": False, "skipped": False, "overall_score": 6.4, "min_subscore": 6.0, "scores": {"performance": 6.5, "framing": 6.5, "style": 6.5, "artifact": 6.5}},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.49, "presence": 1.0, "detected_frames": 6, "no_face_detected": False, "skipped": False}]},
        "dynamics": {"skipped": True},
    }
    assert prod._fast_take_acceptable(shot_cu, zero_rec) is False
    assert prod.pick_best([zero_rec, side_rec])["tag"] == "fast1"


def test_03_ensure_bgm_reuses_shared_bgm_without_overwrite(tmp_path: Path) -> None:
    ff = vid.find_ffmpeg(None)
    shared_bgm = tmp_path / "shared_lyria.mp3"
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=44100:duration=24.0",
         "-c:a", "libmp3lame", "-b:a", "128k", str(shared_bgm)],
        check=True,
    )
    orig_bytes = shared_bgm.read_bytes()
    spec = prod.FilmSpec(
        slug="ep02", title="ep02", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "",
        film_dir=tmp_path, bgm_file=shared_bgm, bgm_prompt="",
    )
    with mock.patch.object(sfx_mod, "build_cinematic_bgm", side_effect=AssertionError("绝不得覆写共享高质量配乐")):
        got = prod._ensure_bgm(spec, "", ff, total=65.0)
    assert got == shared_bgm
    assert shared_bgm.read_bytes() == orig_bytes


def test_04_tail_guide_dedup_in_assemble_and_approved_plan(tmp_path: Path) -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    raw_dir = tmp_path / "clips_raw"
    raw_dir.mkdir(parents=True)
    s1 = _make_clip(ff, raw_dir / "shot_01_raw.mp4", dur=2.0, freq=440)
    s2 = _make_clip(ff, raw_dir / "shot_02_raw.mp4", dur=2.4, freq=520)
    # 写入 tail_guide_frames=22（22/24 = 0.9167s）以便精确核验去重裁切量
    (raw_dir / "shot_02_meta.json").write_text(json.dumps({"shot": 2, "tail_guide_frames": 22}), encoding="utf-8")

    spec = prod.FilmSpec(
        slug="tg_demo", title="tail guide",
        shots=[
            {"idx": 1, "scene_id": "sc1", "line": "", "seed": 1},
            {"idx": 2, "scene_id": "sc1", "line": "", "seed": 2},
        ],
        ref_files={}, h3_prompt=lambda *_a, **_k: "",
        film_dir=tmp_path, bgm_file=tmp_path / "bgm.mp3", bgm_prompt="",
    )
    # 先准备一条 24s bgm 避免调用在线 API
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=22.0",
         "-c:a", "libmp3lame", "-b:a", "96k", str(spec.bgm_file)],
        check=True,
    )
    work768 = tmp_path / "_work_768"
    out_story, total_768 = prod._assemble(
        spec, [s1, s2], w_out=320, h_out=560, work=work768,
        out_name="tg_story.mp4", crf=23, sub_outline=4,
    )
    plan = json.loads((work768 / "edit_plan.json").read_text(encoding="utf-8"))
    assert plan["clips"][0]["tail_guide_frames"] == 0
    assert plan["clips"][1]["tail_guide_frames"] == 22
    assert abs(plan["clips"][1]["tail_guide_cut"] - round(22 / 24.0, 4)) < 0.002
    assert plan["clips"][1]["duration"] < 1.65, f"2.4s 片段裁去 22f(0.917s) 后应约为 1.48s，实际 {plan['clips'][1]['duration']}"
    assert total_768 < 3.7

    # 1080P 确认版重放：复用 approved_plan 裁去完全相同的 tail_guide_cut，零时间轴偏移报错
    story_path = prod._story_mp4_path(spec)
    story_path.write_bytes(out_story.read_bytes())
    work1080 = tmp_path / "_work_1080"
    out_1080, total_1080 = prod._assemble(
        spec, [s1, s2], w_out=320, h_out=560, work=work1080,
        out_name="tg_1080.mp4", crf=23, sub_outline=4, approved_plan=plan,
    )
    assert out_1080.is_file() and abs(total_1080 - total_768) < 0.1
    assert vid.mp4_valid(out_1080, ff, fp)


def test_05_audio_sync_homophone_retention_and_clause_split(monkeypatch) -> None:
    monkeypatch.setattr(audio_sync, "detect_vocal_intervals", lambda *_: ([(0.4, 2.1), (2.7, 4.6)], [2.4]))
    exp_line = "这把锤子落槌的时候，他跑得比哪次都快。"
    asr_homophone = {
        "spoken_text": "这把锤子落锤的时候，她跑的比哪次都快。",
        "segments": [
            {"start": 0.4, "end": 2.1, "text": "这把锤子落锤的时候，"},
            {"start": 2.7, "end": 4.6, "text": "她跑的比哪次都快。"},
        ],
    }
    aligned = audio_sync.align_clauses_to_audio("ffmpeg", "dummy.mp4", 5.2, expected_line=exp_line, asr_result=asr_homophone)
    assert len(aligned) == 2
    assert aligned[0][2] == "这把锤子落槌的时候，"
    assert aligned[1][2] == "他跑得比哪次都快。"
    assert 2.2 <= aligned[0][1] <= 2.6

    # 降级拆句正则支持 …… / ... / —— / — / ； / ;
    long_line = "别说了……我早就知道是他干的——今天必须算清楚；谁也别想走！"
    monkeypatch.setattr(audio_sync, "detect_vocal_intervals", lambda *_: ([(0.2, 5.5)], []))
    fallback = audio_sync.align_clauses_to_audio("ffmpeg", "dummy.mp4", 6.0, expected_line=long_line, asr_result=None)
    assert [x[2] for x in fallback] == ["别说了……", "我早就知道是他干的——", "今天必须算清楚；", "谁也别想走！"]

    ascii_line = "等等...别动—这东西会响;快退后!"
    fallback2 = audio_sync.align_clauses_to_audio("ffmpeg", "dummy.mp4", 5.0, expected_line=ascii_line, asr_result=None)
    assert [x[2] for x in fallback2] == ["等等...", "别动—", "这东西会响;", "快退后!"]


def test_06_vlm_result_garbled_and_min_subscore_in_fast_acceptable() -> None:
    res_bad = vlm_qc._score_dict_to_result(
        {"identity_score": 8.0, "style_score": 8.0, "framing_score": 8.0, "artifact_score": 4.2, "performance_score": 8.0, "garbled_prop_text": True},
        6.3,
    )
    assert res_bad["garbled_prop_text"] is True
    assert res_bad["min_subscore"] == 4.2
    assert res_bad["passed"] is False

    res_ok = vlm_qc._score_dict_to_result(
        {"identity_score": 7.0, "style_score": 7.0, "framing_score": 7.0, "artifact_score": 7.0, "performance_score": 7.0, "garbled_prop_text": False},
        6.3,
    )
    assert res_ok["garbled_prop_text"] is False and res_ok["min_subscore"] == 7.0

    shot = {"idx": 1, "beats": [{"at": 0.0, "scale": "closeup", "focus": "lin"}]}
    base = {
        "asr_ok": True,
        "judge": {"passed": False, "primary_mean": 0.80},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.80, "presence": 1.0, "detected_frames": 6}]},
        "dynamics": {"skipped": True},
    }
    # 整体均值 6.8 但单项 artifact=4.2（多手/乱码）-> 必须被 _fast_take_acceptable 拦截
    collapse = {**base, "vlm": {"passed": False, "skipped": False, "overall_score": 6.8, "min_subscore": 4.2, "garbled_prop_text": False}}
    assert prod._fast_take_acceptable(shot, collapse) is False
    # 即便历史结构未写 min_subscore，也从 scores 自动兜底拦截 <5.0
    collapse_scores = {**base, "vlm": {"passed": False, "skipped": False, "overall_score": 6.9, "scores": {"artifact": 4.5, "framing": 7.5}}}
    assert prod._fast_take_acceptable(shot, collapse_scores) is False
    # 乱码由 _score_dict_to_result 显式透传并被拦截
    assert prod._fast_take_acceptable(shot, {**base, "vlm": res_bad}) is False
    # 全部单项 >=5.0 且无乱码、VLM>=6.2 -> 放行
    clean = {**base, "vlm": {"passed": False, "skipped": False, "overall_score": 6.5, "min_subscore": 5.8, "garbled_prop_text": False}}
    assert prod._fast_take_acceptable(shot, clean) is True


def test_07_wide_balanced_score_artifact_penalty_and_catastrophic_guard() -> None:
    # 1) wide/medium_wide 远景好片胜过违背指令乱推大头照
    s_wide_good = vlm_qc.balanced_candidate_score(0.32, 8.2, 8.0, framing_score=8.5, style_score=8.2, artifact_score=8.0, shot_scale="wide")
    s_zoom_bad = vlm_qc.balanced_candidate_score(0.84, 6.2, 6.5, framing_score=5.6, style_score=6.5, artifact_score=6.5, shot_scale="wide")
    assert s_wide_good > s_zoom_bad + 1.0, (s_wide_good, s_zoom_bad)

    # 2) artifact_score < 5.5 硬扣分
    s_clean_art = vlm_qc.balanced_candidate_score(0.76, 7.5, 7.5, framing_score=7.5, style_score=7.5, artifact_score=8.0)
    s_bad_art = vlm_qc.balanced_candidate_score(0.76, 7.5, 7.5, framing_score=7.5, style_score=7.5, artifact_score=3.5)
    assert s_clean_art - s_bad_art >= 2.0, (s_clean_art, s_bad_art)

    # 3) 灾难级废片（id_severe_ok=0 且 VLM=4.6）绝不能靠多对 1 个 ASR 字反超 VLM=8.0 & id_severe_ok=1 优质候选
    catastrophic = {
        "tag": "fast0", "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.18, "beat_mean": 0.18},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.18, "presence": 0.5, "skipped": False}]},
        "vlm": {"passed": False, "skipped": False, "overall_score": 4.6, "scores": {"framing": 4.5, "style": 5.0, "artifact": 4.0, "performance": 5.0}},
        "asr": {"passed": True},
        "dynamics": {"skipped": True},
    }
    quality = {
        "tag": "fast1", "asr_ok": False, "vlm_ok": True,
        "judge": {"passed": False, "primary_mean": 0.80, "beat_mean": 0.80},
        "identity": {"per_beat": [{"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.80, "presence": 1.0, "skipped": False}]},
        "vlm": {"passed": True, "skipped": False, "overall_score": 8.1, "scores": {"framing": 8.0, "style": 8.2, "artifact": 8.0, "performance": 8.2}},
        "asr": {"passed": False, "match_ratio": 0.86},
        "dynamics": {"skipped": True},
    }
    assert prod.pick_best([catastrophic, quality])["tag"] == "fast1"


def test_08_final_shot_fade_tail_pad_and_no_face_reaction_shift(tmp_path: Path, monkeypatch) -> None:
    # 1) reaction_shift 跳过 following.no_face 纯道具插镜
    cur = {"idx": 3, "scene_id": "sc1", "line": "这就是全部真相。", "speaker": "lin"}
    prop_next = {"idx": 4, "scene_id": "sc1", "no_face": True, "reaction_cut": True, "beats": [{"scale": "insert", "no_face": True}]}
    face_next = {"idx": 4, "scene_id": "sc1", "reaction_cut": True, "beats": [{"focus": "chen", "scale": "closeup"}]}
    assert direction.reaction_shift(cur, prop_next, 6.0, 2.4, 5.6, 24) == 0.0
    assert direction.reaction_shift(cur, {"idx": 4, "scene_id": "sc1", "beats": [{"no_face": True, "reaction_cut": True}]}, 6.0, 2.4, 5.6, 24) == 0.0
    assert direction.reaction_shift(cur, face_next, 6.0, 2.4, 5.6, 24) > 0.0

    # 2) 末镜 ending_style=="fade" 时强制 tail_pad >= 0.78 覆盖 vid_fade_out=0.70s
    ff = vid.find_ffmpeg(None)
    raw = _make_clip(ff, tmp_path / "shot_01_raw.mp4", dur=2.2)
    spec = prod.FilmSpec(
        slug="fade_pad", title="fade pad",
        shots=[{"idx": 1, "scene_id": "sc1", "line": "再见了。", "speaker": "lin", "seed": 1}],
        ref_files={}, h3_prompt=lambda *_a, **_k: "",
        film_dir=tmp_path, trim_dead_air=True, ending_style="fade",
        bgm_file=tmp_path / "bgm.mp3", bgm_prompt="",
    )
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:sample_rate=44100:duration=22.0",
         "-c:a", "libmp3lame", "-b:a", "96k", str(spec.bgm_file)],
        check=True,
    )
    seen_pads: list[float] = []
    orig_trim = vid.trim_shot_dead_air

    def _spy_trim(*args, **kwargs):
        seen_pads.append(float(kwargs.get("speech_tail_pad") or 0.0))
        return orig_trim(*args, **kwargs)

    monkeypatch.setattr(vid, "trim_shot_dead_air", _spy_trim)
    monkeypatch.setattr(audio_sync, "asr_audit_clip", mock.Mock(side_effect=RuntimeError("offline")))
    prod._assemble(spec, [raw], w_out=320, h_out=560, work=tmp_path / "_w", out_name="fade.mp4", crf=23, sub_outline=4)
    assert seen_pads and seen_pads[-1] >= 0.78, seen_pads


def test_09_acting_faults_exemptions_and_gnm_face_qc_robustness() -> None:
    dyn_frozen = {"skipped": False, "gnm_face": {"skipped": False, "lip_frozen_flag": True, "gnm_face_score": 0.45}}
    good_vlm = {"passed": True, "skipped": False, "overall_score": 8.0}
    good_asr = {"passed": True, "skipped": False, "match_ratio": 1.0}

    # 画外音 / 内心独白 / two_shot / ots 豁免 lip_frozen_flag
    for sh in (
        {"idx": 1, "scale": "closeup", "line": "内心独白", "offscreen": True},
        {"idx": 2, "scale": "closeup", "line": "画外音", "voice_over": True},
        {"idx": 3, "shot_scale": "two_shot", "line": "双人镜"},
        {"idx": 4, "shot_scale": "ots", "line": "过肩反打"},
    ):
        assert "对白口型冻结" not in direction.acting_faults(sh, dyn_frozen), sh
        assert vlm_qc.review_candidate(good_vlm, good_asr, dyn_frozen, shot=sh).passed is True, sh

    # 单人近景/特写严肃拦截
    sh_cu = {"idx": 5, "scale": "closeup", "line": "正常说话", "focus": "lin", "speaker": "lin"}
    assert "对白口型冻结" in direction.acting_faults(sh_cu, dyn_frozen)
    assert vlm_qc.review_candidate(good_vlm, good_asr, dyn_frozen, shot=sh_cu).passed is False

    # GNM 1) 3/4 侧脸远侧眼被遮挡（sigma=9.0px，近侧眼 1.3px）不误判 face_distortion_flag
    side_frames = [
        gnm_face_qc.extract_frame_face_metrics(
            *_make_synthetic_729(yaw_px=-18.0, sigma_px=1.3, far_eye_sigma_px=9.0),
            (768, 1344),
        )
        for _ in range(12)
    ]
    r_side = gnm_face_qc.aggregate_gnm_face_sequence(side_frames, eff_fps=8.0, has_speech=False)
    assert r_side["face_distortion_flag"] is False, r_side

    # GNM 2) 短镜 <=4.5s（28 帧 @ 8fps = 3.5s）无眨眼但有自然说话微表情，不得仅因 blink_events==0 误判 dead_stare_flag
    n_short = 28
    env = [0.04 + 0.22 * max(0.0, math.sin(2.0 * math.pi * i / 7.0)) for i in range(n_short)]
    short_frames = [
        gnm_face_qc.extract_frame_face_metrics(
            *_make_synthetic_729(
                lip_open_px=4.0 + 35.0 * env[i],
                mouth_w_px=60.0 + 4.0 * math.sin(i * 0.5),
                ear=0.28,  # 模拟 8fps 未采到 80ms 眨眼
                brow_h_px=27.0 + 2.5 * math.sin(i * 0.4),
                gaze_dx=0.01, gaze_dy=0.0, yaw_px=0.5, sigma_px=1.0,
            ),
            (768, 1344),
        )
        for i in range(n_short)
    ]
    r_short = gnm_face_qc.aggregate_gnm_face_sequence(short_frames, eff_fps=8.0, vocal_env=env, has_speech=True)
    assert r_short["blink_events"] == 0
    assert r_short["dead_stare_flag"] is False, r_short

    # GNM 3) 全图重定位中心跳变 >22% 帧宽自动切段，避免双人镜跨人比脸宽误报 face_scale_change
    base_m = dict(face_visible=True, core_sigma_px=0.9, median_sigma_px=0.9, lip_open=0.05,
                  mouth_width=0.4, ear=0.26, brow_height=0.25, yaw_proxy=0.05, pitch_proxy=0.1, gaze_x=0.0, gaze_y=0.0)
    jumped = (
        [{**base_m, "face_width_ratio": 0.18, "face_cx_ratio": 0.25} for _ in range(10)]
        + [{**base_m, "face_width_ratio": 0.42, "face_cx_ratio": 0.72, "relocalized_jump": True}]
        + [{**base_m, "face_width_ratio": 0.42, "face_cx_ratio": 0.72} for _ in range(9)]
    )
    r_jump = gnm_face_qc.aggregate_gnm_face_sequence(jumped, eff_fps=8.0, has_speech=False)
    assert r_jump["segments"] == 2 and r_jump["face_scale_change"] == 1.0, r_jump


def test_10_fl2va_prompt_norm_first_frame_collision_and_reroll_prompt() -> None:
    raw_p = (
        "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.\n"
        "Consistent lighting: preserve the exact lighting direction established in <Picture 1>.\n"
        "Action continues from <Picture 1>."
    )
    norm_p = prod._normalize_fl2va_prompt(raw_p)
    assert "<Picture" not in norm_p
    assert "the opening frame" in norm_p

    # no_face 镜头重抽绝不追加 keep every character's face
    rr_prop = prod.build_scene_reroll_prompt("Macro shot of silver locket\noverall_soundscape: rain", "fix glare", single_beat=True, shot={"no_face": True})
    assert "keep every character's face" not in rr_prop.lower()

    # 显式规划了 dolly/pan/track/pull/orbit 运镜的单拍镜不强塞锁死静态机位禁令
    for move in ("slow dolly-in", "smooth pan right", "tracking shot", "gentle pull back", "orbit around table"):
        rr_mv = prod.build_scene_reroll_prompt(
            "Scene\noverall_soundscape: wind", "fix continuity",
            single_beat=True, shot={"beats": [{"camera": move}]},
        )
        assert "matching the opening frame's shot scale" not in rr_mv
        assert "abrupt zoom-ins" not in rr_mv
        assert "planned camera movement" in rr_mv

    # 源码核验：first_frame_only=True 屏蔽 scene_ref 与 prop_refs 注入，且 use_fl2va 调 _normalize_fl2va_prompt
    prod_src = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert "if not first_frame_only and s.get(\"scene_ref\", False)" in prod_src
    assert "if not first_frame_only:\n            for pk in dict.fromkeys(s.get(\"prop_refs\")" in prod_src
    assert "if use_fl2va:\n            prompt = _normalize_fl2va_prompt(prompt)" in prod_src
    assert "best[\"tail_guide_frames\"] = int(guide_n)" in prod_src


def test_11_legacy_fixes_h3_latent_neural_foley_preset_voice_sol_vae(tmp_path: Path, monkeypatch) -> None:
    # 1) FilmSpec 默认 neural_foley=False & 读取 PRESET
    mod = types.SimpleNamespace(
        FILM_SLUG="costume_t", FILM_TITLE="古装", PRESET="costume_drama",
        SHOTS=[], REF_FILES={}, h3_prompt=lambda *_a, **_k: "",
    )
    spec = prod.FilmSpec.from_module(mod)
    assert spec.neural_foley is False
    assert spec.preset == "costume_drama"
    assert prod.FilmSpec(slug="d", title="d", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "").neural_foley is False

    # 2) _apply_auto_character_loras 在 h3_latent 分支正确传 5 参并解包
    prod_src = (ROOT / "filmkit" / "production.py").read_text(encoding="utf-8")
    assert "up_base_cfg, up_prompt = _apply_auto_character_loras(spec, c0, valid_up_refs, {}, up_prompt)" in prod_src

    # 3) _anchor_source_ok 在 --fast 模式下放行 asr_ok=True 且完整语音，拒绝不完整或篡改
    clip = tmp_path / "shot_01_raw.mp4"
    clip.write_bytes(b"fake_raw_clip_bytes")
    rec_fast = {
        "shot": 1, "qc_failed": True, "asr_ok": True, "raw_digest": prod.file_digest(clip),
        "judge": {"passed": False, "reasons": ["画面质检未通过"]},
        "asr": {"passed": True, "skipped": False, "complete": True, "match_ratio": 1.0},
    }
    assert prod._anchor_source_ok({"idx": 1}, rec_fast, clip, fast_mode=False) is False
    assert prod._anchor_source_ok({"idx": 1}, rec_fast, clip, fast_mode=True) is True
    assert prod._anchor_source_ok({"idx": 1}, {**rec_fast, "asr_ok": False}, clip, fast_mode=True) is False
    assert prod._anchor_source_ok({"idx": 1}, {**rec_fast, "asr": {**rec_fast["asr"], "complete": False}}, clip, fast_mode=True) is False

    # 4) _voice_sample 利用 detect_vocal_intervals 跳过前 1.8s 静音直接定位真实人声起始段
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    delayed_mp4 = tmp_path / "delayed_voice.mp4"
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x222222:s=160x280:r=24:d=4.5",
            "-filter_complex",
            "aevalsrc=0:s=16000:d=1.8[s0];"
            "aevalsrc=0.5*sin(2*PI*440*t)+0.25*sin(2*PI*880*t):s=16000:d=2.4[v1];"
            "aevalsrc=0:s=16000:d=0.3[s1];[s0][v1][s1]concat=n=3:v=0:a=1[aout]",
            "-map", "0:v:0", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest", str(delayed_mp4),
        ],
        check=True,
    )
    seen_starts: list[float] = []
    orig_ext = vid.extract_voice_anchor

    def _spy_ext(ff_b, src_v, dst_w, **kw):
        seen_starts.append(float(kw.get("start", 0.0)))
        return orig_ext(ff_b, src_v, dst_w, **kw)

    monkeypatch.setattr(vid, "extract_voice_anchor", _spy_ext)
    out_wav = tmp_path / "lin_voice_anchor.wav"
    assert prod._voice_sample(ff, fp, delayed_mp4, out_wav) is True
    assert seen_starts and seen_starts[0] >= 1.5, f"应跳过前 1.8s 静音定位人声起点，实际 start={seen_starts}"

    # 5) sol_vae 仅草稿/Turbo 快速模式切换，18/24 步高精保持原生全精度 video_vae
    base_m = {"diffusion": "ref2va", "video_vae": "minimax_h3_video_vae_fp16.safetensors"}
    sol = "minimax_h3_sol_vae_fp16.safetensors"
    monkeypatch.delenv("FILMKIT_H3_SOL_VAE", raising=False)
    assert prod._resolve_run_models(base_m, {"steps": 8, "loras": [{"name": "turbo_fusion.safetensors"}]}, sol)["video_vae"] == sol
    assert prod._resolve_run_models(base_m, {"steps": 18}, sol)["video_vae"] == base_m["video_vae"]
    assert prod._resolve_run_models(base_m, {"steps": 24}, sol)["video_vae"] == base_m["video_vae"]


def test_12_face_lock_arcface_position_match_3frame_median_and_refine_gain(tmp_path: Path) -> None:
    assert face_lock.DEFAULT_FACE_LOCK_SKIP_SIM == 0.62

    # 1) 多人 ArcFace 位置匹配：男主在右(pos=1)、女主在左(pos=0)，绝不按列表下标互换脸
    probe_data = {
        "ref_ok": [True, True],
        "frames": [
            {"frame_no": 12, "n_faces": 1, "sims": [[0.20], [0.76]]},
            {"frame_no": 36, "n_faces": 2, "sims": [[0.18, 0.74], [0.79, 0.21]]},
            {"frame_no": 60, "n_faces": 2, "sims": [[0.19, 0.71], [0.77, 0.22]]},
        ],
    }
    assign = face_lock.assign_ref_positions_from_probe(probe_data, 2)
    assert assign[0][0] == 1 and assign[0][1] == 36
    assert assign[1][0] == 0 and assign[1][1] == 36

    # 2) apply_shot_face_lock 使用三帧中位数预检 (20%/50%/80%) + ArcFace 匹配位置与参考帧号
    ref_man = tmp_path / "man.jpg"
    ref_woman = tmp_path / "woman.jpg"
    clip = tmp_path / "two.mp4"
    for p in (ref_man, ref_woman, clip):
        p.write_bytes(b"0" * 1024)
    seen_fracs: list = []
    captured_targets: list = []

    def _fake_sim(ref_p, clip_p, **kw):
        seen_fracs.append(kw.get("sample_fracs"))
        if Path(ref_p).name == "man.jpg":
            return {"skipped": False, "similarity": 0.52, "method": "arcface_facefusion"}
        return {"skipped": False, "similarity": 0.68, "method": "arcface_facefusion"}

    def _fake_lock(src, out, *, targets, **kw):
        captured_targets.extend(targets)
        Path(out).write_bytes(b"locked")
        return Path(out), {"applied": True}

    with mock.patch.object(face_lock, "match_reference_face_positions", return_value=assign), \
         mock.patch.object(vlm_qc, "compute_face_identity_similarity", side_effect=_fake_sim), \
         mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
        applied, meta = face_lock.apply_shot_face_lock(
            clip, [(ref_man, "男主"), (ref_woman, "女主")], {"face_lock_enabled": True}, log=lambda _m: None,
        )
    assert applied is True
    assert all(fr == (0.20, 0.50, 0.80) for fr in seen_fracs)
    # 女主 0.68 >= 0.62 跳过保护自然五官；男主 0.52 < 0.62 锁脸且命中真实右侧 pos=1, frame=36（不再盲按 i=0 换到女主脸上）
    assert len(captured_targets) == 1
    assert captured_targets[0]["label"] == "男主"
    assert captured_targets[0]["position"] == 1 and captured_targets[0]["frame"] == 36

    # 3) compute_face_identity_similarity 真实 3 帧中位数抽取验证
    ff = vid.find_ffmpeg(None)
    real_ref = tmp_path / "real_ref.jpg"
    vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x8899aa:s=160x160:d=0.1", "-frames:v", "1", str(real_ref)])
    real_clip = _make_clip(ff, tmp_path / "real_clip.mp4", dur=2.0)
    with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=None):
        sim3 = vlm_qc.compute_face_identity_similarity(real_ref, real_clip, ffmpeg=ff)
    assert not sim3["skipped"] and len(sim3.get("per_frame") or []) == 3
    assert sim3.get("sample_fracs") == [0.2, 0.5, 0.8]

    # 4) _refine_upscaled_scene_faces 仅在提升幅度 >= +0.08 时覆写 1080P 原片
    assert prod.FACE_REFINE_MIN_GAIN == 0.08
    clip_1080 = _make_clip(ff, tmp_path / "shot_01_1080.mp4", dur=1.8)
    orig_1080_bytes = clip_1080.read_bytes()
    spec_r = prod.FilmSpec(
        slug="ref_g", title="ref_g",
        shots=[{"idx": 1, "beats": [{"at": 0.0, "scale": "closeup", "focus": "lin"}]}],
        ref_files={"lin": real_ref}, h3_prompt=lambda *_a, **_k: "",
    )
    meta_low = {"identity": {"per_beat": [{"beat": 1, "key": "lin", "scale": "closeup", "mean": 0.55, "start": 0.0, "end": 1.8}]}}

    def _fake_fl_copy(src, out, **kw):
        Path(out).write_bytes(Path(src).read_bytes())
        return Path(out), {"applied": True}

    # Case A: +0.04 噪声级提升 (0.58 -> 0.62) -> 拒绝覆写
    with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=(tmp_path, Path(sys.executable))), \
         mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_fl_copy), \
         mock.patch.object(vlm_qc, "score_clip_identity", side_effect=[{"mean": 0.58}, {"mean": 0.62}]):
        r_rej = prod._refine_upscaled_scene_faces(spec_r, spec_r.shots[0], clip_1080, meta_low, ff, vid.find_ffprobe(ff), min_sim=0.72)
    assert r_rej["refined"] == [] and r_rej["reason"] == "no_improvement"
    assert clip_1080.read_bytes() == orig_1080_bytes

    # Case B: +0.11 实质提升 (0.55 -> 0.66) -> 采纳精修
    with mock.patch.object(face_lock, "resolve_facefusion_env", return_value=(tmp_path, Path(sys.executable))), \
         mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_fl_copy), \
         mock.patch.object(vlm_qc, "score_clip_identity", side_effect=[{"mean": 0.55}, {"mean": 0.66}]):
        r_acc = prod._refine_upscaled_scene_faces(spec_r, spec_r.shots[0], clip_1080, meta_low, ff, vid.find_ffprobe(ff), min_sim=0.72)
    assert len(r_acc["refined"]) == 1 and r_acc["refined"][0]["after"] == 0.66
