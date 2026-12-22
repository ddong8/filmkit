"""Google GNM v4 GLR (edge_xxs 729 点面部与口腔关键点) 零显存演艺/口型质检回归测试。"""
from __future__ import annotations

import math
import os
import subprocess
from pathlib import Path

import numpy as np

from filmkit import production
from filmkit import video as vid
from filmkit.pipeline import gnm_face_qc, motion_qc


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
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """构造满足 GNM v4 729 点语义布局的合成坐标与不确定度，供离线确定性单测使用。"""
    pts = np.full((729, 2), [224.0, 224.0], dtype=np.float32)
    # 脸部轮廓角点保证合理 face_px
    pts[0] = [120.0, 90.0]
    pts[10] = [328.0, 360.0]

    # 双眼中心（IOD = 100px，便于手算归一化指标）
    l_eye_c = np.array([274.0, 180.0], dtype=np.float32)
    r_eye_c = np.array([174.0, 180.0], dtype=np.float32)
    eye_w = 40.0
    eye_h = max(2.0, eye_w * ear)

    def _fill_ring(indices: tuple[int, ...], cx: float, cy: float, rx: float, ry: float) -> None:
        n = len(indices)
        for k, idx in enumerate(indices):
            ang = 2.0 * math.pi * k / max(1, n)
            pts[idx] = [cx + rx * math.cos(ang), cy + ry * math.sin(ang)]

    _fill_ring(gnm_face_qc._LEFT_EYE_IDX, l_eye_c[0], l_eye_c[1], eye_w * 0.5, eye_h * 0.5)
    _fill_ring(gnm_face_qc._RIGHT_EYE_IDX, r_eye_c[0], r_eye_c[1], eye_w * 0.5, eye_h * 0.5)
    _fill_ring(gnm_face_qc._LEFT_IRIS_IDX, l_eye_c[0] + gaze_dx * eye_w, l_eye_c[1] + gaze_dy * eye_h, 8.0, 8.0)
    _fill_ring(gnm_face_qc._RIGHT_IRIS_IDX, r_eye_c[0] + gaze_dx * eye_w, r_eye_c[1] + gaze_dy * eye_h, 8.0, 8.0)
    _fill_ring(gnm_face_qc._LEFT_BROW_IDX, l_eye_c[0], l_eye_c[1] - brow_h_px, 24.0, 3.0)
    _fill_ring(gnm_face_qc._RIGHT_BROW_IDX, r_eye_c[0], r_eye_c[1] - brow_h_px, 24.0, 3.0)

    # 鼻梁与鼻孔（偏移 yaw_px 模拟头转侧脸）
    for idx in gnm_face_qc._NOSE_REF_IDX:
        pts[idx] = [224.0 + yaw_px, 224.0]

    # 内外唇（垂直张开 lip_open_px）
    _fill_ring(gnm_face_qc._INNER_LIP_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.42, max(0.5, lip_open_px * 0.52))
    _fill_ring(gnm_face_qc._INNER_LIP_CORE_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.36, max(0.5, lip_open_px * 0.48))
    _fill_ring(gnm_face_qc._OUTER_LIP_IDX, 224.0 + yaw_px * 0.5, 270.0, mouth_w_px * 0.5, max(5.0, lip_open_px * 0.7 + 8.0))

    sig = np.full((729,), float(sigma_px), dtype=np.float32)
    pts_img = pts.copy()
    return pts, sig, pts_img


def test_gnm_extract_frame_metrics_anatomy():
    pts_closed, sig, pts_img = _make_synthetic_729(lip_open_px=2.0, yaw_px=0.0, gaze_dx=0.0, sigma_px=0.9)
    m_closed = gnm_face_qc.extract_frame_face_metrics(pts_closed, sig, pts_img, (768, 1344))
    assert m_closed["face_visible"] is True
    assert m_closed["lip_open"] < 0.04
    assert abs(m_closed["yaw_proxy"]) < 0.02
    assert abs(m_closed["gaze_x"]) < 0.02

    pts_open, sig2, pts_img2 = _make_synthetic_729(lip_open_px=26.0, yaw_px=-18.0, gaze_dx=-0.18, sigma_px=1.1)
    m_open = gnm_face_qc.extract_frame_face_metrics(pts_open, sig2, pts_img2, (768, 1344))
    assert m_open["face_visible"] is True
    assert m_open["lip_open"] > 0.20, f"张嘴内唇张合度应显著增大: {m_open}"
    assert abs(m_open["yaw_proxy"] - (-0.18)) < 0.03
    assert m_open["gaze_x"] < -0.12

    # 极高不确定度（糊脸/背影）应自动判不可见
    pts_bad, sig_bad, pts_img_bad = _make_synthetic_729(sigma_px=14.0)
    m_bad = gnm_face_qc.extract_frame_face_metrics(pts_bad, sig_bad, pts_img_bad, (768, 1344))
    assert m_bad["face_visible"] is False


def test_gnm_aggregate_distinguishes_vivid_vs_frozen_stare_vs_ots():
    n = 32
    fps = 8.0
    env = [0.02 + 0.30 * max(0.0, math.sin(2.0 * math.pi * i / 8.0)) for i in range(n)]

    # 1) 真实生动说话表演：内唇随语音开合 + 眨眼 + 3/4 侧脸与微表情变化
    vivid_frames = []
    for i in range(n):
        ear = 0.14 if i in (10, 11) else 0.30
        pts, sig, pts_img = _make_synthetic_729(
            lip_open_px=3.0 + env[i] * 75.0,
            mouth_w_px=62.0 + 8.0 * math.sin(i * 0.4),
            ear=ear,
            brow_h_px=27.0 + 3.5 * math.sin(i * 0.35),
            gaze_dx=-0.16 + 0.06 * math.sin(i * 0.5),
            yaw_px=-15.0 + 5.0 * math.cos(i * 0.25),
            sigma_px=0.95,
        )
        vivid_frames.append(gnm_face_qc.extract_frame_face_metrics(pts, sig, pts_img, (768, 1344)))
    r_vivid = gnm_face_qc.aggregate_gnm_face_sequence(vivid_frames, eff_fps=fps, vocal_env=env, has_speech=True)
    assert not r_vivid["skipped"]
    assert r_vivid["lip_sync_score"] >= 0.85, f"同步说话应得高口型分: {r_vivid}"
    assert r_vivid["expression_liveliness"] >= 0.65
    assert r_vivid["blink_events"] >= 1
    assert r_vivid["gaze_stare_ratio"] < 0.15
    assert not r_vivid["lip_frozen_flag"]
    assert not r_vivid["dead_stare_flag"]
    assert not r_vivid["flat_expression_flag"]
    assert not r_vivid["face_distortion_flag"]

    # 2) 腹语死盯镜头木偶脸：正对镜头 + 视线锁死 + 嘴唇闭死但音频在说话
    stare_frames = []
    for i in range(n):
        pts, sig, pts_img = _make_synthetic_729(
            lip_open_px=2.0,
            mouth_w_px=60.0,
            ear=0.28,
            brow_h_px=28.0,
            gaze_dx=0.0,
            gaze_dy=0.0,
            yaw_px=0.0,
            sigma_px=1.0,
        )
        stare_frames.append(gnm_face_qc.extract_frame_face_metrics(pts, sig, pts_img, (768, 1344)))
    r_stare = gnm_face_qc.aggregate_gnm_face_sequence(stare_frames, eff_fps=fps, vocal_env=env, has_speech=True)
    assert r_stare["lip_frozen_flag"] is True
    assert r_stare["dead_stare_flag"] is True
    assert r_stare["flat_expression_flag"] is True
    assert r_stare["lip_sync_score"] <= 0.26
    assert r_stare["gnm_face_score"] < r_vivid["gnm_face_score"] - 0.30

    # 3) 正反打（OTS）多镜场戏：前 16 帧说话者开口同步，切镜后 16 帧倾听者闭嘴倾听 -> 不得误报腹语
    ots_frames = vivid_frames[:16] + [
        gnm_face_qc.extract_frame_face_metrics(
            *_make_synthetic_729(lip_open_px=2.5, yaw_px=16.0, gaze_dx=0.18, brow_h_px=26.0 + (i % 3) * 1.2, sigma_px=1.0),
            (768, 1344),
        )
        for i in range(16)
    ]
    r_ots = gnm_face_qc.aggregate_gnm_face_sequence(ots_frames, eff_fps=fps, cut_indices={16}, vocal_env=env, has_speech=True)
    assert r_ots["segments"] == 2
    assert r_ots["lip_frozen_flag"] is False
    assert r_ots["lip_sync_score"] >= 0.80, f"OTS 正反打说话段应正确主导口型分: {r_ots}"

    # 4) 面部崩坏/融脸（sigma 飙升）
    distort_frames = [
        gnm_face_qc.extract_frame_face_metrics(*_make_synthetic_729(sigma_px=5.8), (768, 1344))
        for _ in range(12)
    ]
    r_dist = gnm_face_qc.aggregate_gnm_face_sequence(distort_frames, eff_fps=fps, vocal_env=env[:12], has_speech=False)
    assert r_dist["face_distortion_flag"] is True
    assert r_dist["face_integrity"] < 0.55

    # 5) 高鲜活度近轴正脸/有戏直视镜头特写：正脸直面镜头但有自然眨眼、丰富微表情与精准口型同步 -> 不得误判 dead_stare_flag 且不重扣分
    front_expressive_frames = []
    for i in range(n):
        ear = 0.08 if i in (9, 23) else 0.28 + 0.02 * math.sin(i * 0.6)
        front_expressive_frames.append(
            gnm_face_qc.extract_frame_face_metrics(
                *_make_synthetic_729(
                    lip_open_px=3.0 + 65.0 * env[i],
                    mouth_w_px=58.0 + 10.0 * env[i],
                    ear=ear,
                    brow_h_px=26.0 + 4.5 * math.sin(i * 0.45),
                    gaze_dx=0.01,
                    gaze_dy=0.0,
                    yaw_px=0.5,
                    sigma_px=1.0,
                ),
                (768, 1344),
            )
        )
    r_front = gnm_face_qc.aggregate_gnm_face_sequence(front_expressive_frames, eff_fps=fps, vocal_env=env, has_speech=True)
    assert r_front["dead_stare_flag"] is False, f"有表情与眨眼的正脸特写不得误判死盯: {r_front}"
    assert r_front["gnm_face_score"] >= 0.85, f"高鲜活度正脸特写不应被盯镜惩罚压低总分: {r_front}"


def test_production_pick_best_penalizes_gnm_defects():
    base = {
        "judge": {"passed": True, "primary_mean": 0.78},
        "asr_ok": True,
        "vlm_ok": True,
        "vlm": {"overall_score": 7.4, "scores": {"performance": 7.5, "framing": 7.5, "style": 7.5}},
    }
    bad_mannequin = {
        **base,
        "tag": "mannequin",
        "vlm": {"overall_score": 7.6, "scores": {"performance": 7.6, "framing": 7.6, "style": 7.6}},
        "dynamics": {
            "skipped": False,
            "dynamics_score": 0.72,
            "stiff_flag": False,
            "gnm_face": {
                "skipped": False,
                "lip_frozen_flag": True,
                "dead_stare_flag": True,
                "flat_expression_flag": True,
                "face_distortion_flag": False,
            },
        },
    }
    good_actor = {
        **base,
        "tag": "vivid_actor",
        "dynamics": {
            "skipped": False,
            "dynamics_score": 0.91,
            "stiff_flag": False,
            "gnm_face": {
                "skipped": False,
                "lip_frozen_flag": False,
                "dead_stare_flag": False,
                "flat_expression_flag": False,
                "face_distortion_flag": False,
                "expression_liveliness": 0.88,
                "gaze_stare_ratio": 0.0,
                "face_integrity": 0.98,
            },
        },
    }
    winner = production.pick_best([bad_mannequin, good_actor])
    assert winner["tag"] == "vivid_actor"
    assert production._candidate_rank_key(good_actor) > production._candidate_rank_key(bad_mannequin)
    log_s = production._format_dynamics_log(good_actor["dynamics"])
    assert "GNM(神态=0.88/盯镜=0%/完整=0.98)" in log_s


def test_motion_qc_graceful_fallback_when_gnm_disabled(tmp_path: Path):
    ff = vid.find_ffmpeg(None)
    clip = tmp_path / "moving_color.mp4"
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=192x320:rate=24:duration=2",
            "-f", "lavfi", "-i", "sine=frequency=500:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(clip),
        ],
        check=True,
    )
    old = os.environ.get("FILMKIT_GNM_FACE_QC")
    os.environ["FILMKIT_GNM_FACE_QC"] = "0"
    try:
        res = motion_qc.evaluate_clip_dynamics(clip, ffmpeg=ff, has_speech=True, use_gnm=True)
        assert not res["skipped"]
        assert res["av_sync_method"] == "optical_flow"
        assert res["gnm_face"]["skipped"] is True
        assert res["gnm_face"]["reason"] == "disabled_by_env"
    finally:
        if old is None:
            os.environ.pop("FILMKIT_GNM_FACE_QC", None)
        else:
            os.environ["FILMKIT_GNM_FACE_QC"] = old


def test_gnm_live_litert_real_model_if_available(tmp_path: Path):
    """本机/算力机已安装 ai_edge_litert 且缓存了 edge_xxs 权重时，实测真实推理路径。"""
    runner, backend, roi_size, err = gnm_face_qc._get_glr_runner(auto_download=False)
    if runner is None:
        # 离线 CI 环境未装 LiteRT 或无缓存时优雅跳过
        return
    assert roi_size == 448
    assert backend in ("ai_edge_litert", "tflite_runtime", "tensorflow.lite")
    # 在无脸纯色视频上应正常跑通并识别 face_frames==0（不误检）
    ff = vid.find_ffmpeg(None)
    blank = tmp_path / "blank.mp4"
    subprocess.run(
        [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:r=12:d=1", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(blank)],
        check=True,
    )
    res = gnm_face_qc.evaluate_clip_face_gnm(blank, ffmpeg=ff, has_speech=False, auto_download=False)
    assert res["ok"] is True and res["skipped"] is True and res["reason"] == "insufficient_visible_faces"
