"""热卡在线 VLM 视觉质检与自动重抽辅助模块。

每渲染完 1 镜后，在 GPU 仍处于热态时（耗时 ~2s、零 GPU 消耗）抽取 [首帧参考 | 0.2s | 中段 | 尾段]
拼图发给多模态 VLM（默认 Gemini 2.5 Flash，也兼容 OpenAI-compat 视觉模型）自动打分：
  - identity_score: 人物脸型、发型、服饰是否与首帧一致
  - style_score:    背景场景、色温、美术材质是否中途突变（防止空镜/手部镜背景画风跑偏）
  - framing_score:  主体是否稳妥留在画面内（防止近景镜人物走神移出画面露出空背景）
  - artifact_score: 是否出现双武器、多手畸形、严重崩坏闪烁、道具画错（如拍卖号牌画成乒乓球拍）
  - performance_score: 表演是否像真人（眨眼、眼神流转、眉眼与头肩随台词变化），呆滞/只动嘴/全程同一僵硬头位重罚

设计原则：
  1) 区分未启用与异常：未配置时跳过，在线检查失败则保留素材待复核，不因网络异常重拍；
  2) 可配置：开关、模型、最低及格分、最大重抽次数均由设置或配置驱动；
  3) 返回可注入的英文 fix_hint，重抽时自动加强固定机位/背景锁定提示词并扰动 seed。
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from filmkit import google_models as _gm
from filmkit import video as vid

DEFAULT_VLM_QC_MODEL = _gm.DEFAULT_VLM_QC_MODEL
DEFAULT_VLM_QC_MIN_SCORE = 6.3
DEFAULT_VLM_QC_MAX_RETRIES = 1
DEFAULT_FACE_ID_MIN_SIM = 0.55
FRAMING_CORRECTION = ("Keep the subject at the planned size, with both shoulders in frame. "
                      "Respect the specified camera path without a forward zoom or a lunge toward the lens.")


def review_pending(result: dict[str, Any] | None) -> bool:
    """兼容旧的超时满分记录和语音检查的异常记录。未配置与主动关闭单独处理。"""
    if not result:
        return False
    if result.get("review_pending"):
        return True
    reason = str(result.get("reason") or "").strip().lower()
    if reason in {"disabled", "disabled_or_silent", "no_api_key"}:
        return False
    return bool(result.get("degraded")
                or reason.startswith("error:") or reason == "invalid_payload")


def review_passed(result: dict[str, Any] | None) -> bool:
    """质检门禁结果。显式跳过与无配置可通行，但不计入实测分。"""
    return bool(result and result.get("passed") and result.get("events_ok", True) and not review_pending(result))


def review_score(result: dict[str, Any] | None) -> float:
    if not result or result.get("skipped") or review_pending(result):
        return 0.0
    return float(result.get("overall_score") or 0.0)


@dataclass(frozen=True)
class ReviewDecision:
    passed: bool
    pending: bool
    score: float
    face_failed: bool
    suffix: str
    issues: list[str]

    @property
    def rank(self) -> tuple[bool, bool, float]:
        return self.passed, not self.pending, self.score


def review_candidate(
    qc: dict[str, Any], asr: dict[str, Any], dyn: dict[str, Any] | None = None, *, attempt: int = 0,
    shot: dict[str, Any] | None = None,
) -> ReviewDecision:
    """CLI、Studio H3 与 Omni 共享同一选片顺序和可追溯的来源标签。"""
    dyn = dyn or {}
    gnm = dyn.get("gnm_face") or {}
    if dyn.get("skipped") or gnm.get("skipped"):
        gnm = {}
    from .direction import framing_fault, lip_frozen_exempt
    lip_exempt = lip_frozen_exempt(shot)
    gnm_checks = ("dead_stare_flag", "face_distortion_flag") if lip_exempt else ("lip_frozen_flag", "dead_stare_flag", "face_distortion_flag")
    face_failed = any(gnm.get(k) for k in gnm_checks)
    framing = framing_fault(shot or {}, dyn)
    face_failed = face_failed or bool(framing)
    pending = review_pending(qc) or review_pending(asr)
    burned_sub_failed = (not dyn.get("skipped")) and bool(dyn.get("burned_subtitle_flag"))
    unplanned_cut_failed = (not dyn.get("skipped")) and bool(dyn.get("unplanned_cut_flag")) and not (shot or {}).get("beats")
    passed = (
        review_passed(qc)
        and review_passed(asr)
        and not face_failed
        and not dyn.get("stiff_flag")
        and not burned_sub_failed
        and not unplanned_cut_failed
    )
    missing = unverified_events(shot or {}, qc)
    if missing:
        passed = False
        if qc.get("events_ok") is not False:
            pending = True
    tags = []
    v_score = review_score(qc)
    a_ratio = float(asr.get("match_ratio") or 0.0)
    visual = not qc.get("skipped") and not review_pending(qc)
    spoken = not asr.get("skipped") and not review_pending(asr)
    if visual:
        tags.append(f"+qc{v_score:.1f}" + (f"r{attempt}" if attempt else ""))
    if spoken:
        tags.append(f"+asr{a_ratio:.2f}")
    if gnm:
        tags.append(f"+gnm{float(gnm.get('gnm_face_score') or 0):.2f}")
    if pending:
        tags.append("+pending")
    elif not passed and not tags:
        tags.append("+failed")
    score = (0.6 * v_score + 4 * a_ratio) if visual and spoken else (10 * a_ratio if spoken else v_score)
    if dyn and not dyn.get("skipped"):
        if dyn.get("dynamics_score") is not None:
            # 动态分正向加权封顶在 0.75，避免狂推镜/乱切镜靠高全局光流压过稳健三脚架镜头
            capped_dyn = min(0.75, float(dyn["dynamics_score"]))
            score += (capped_dyn - 0.72) * 2.0
        score -= 1.2 * (
            int(bool(dyn.get("stiff_flag")))
            + int(face_failed)
            + int(burned_sub_failed)
            + int(unplanned_cut_failed)
        )
    issues = [str(msg) for report in (qc, asr, dyn) for msg in report.get("issues") or []]
    if burned_sub_failed and not any("字幕" in x or "subtitle" in x.lower() for x in issues):
        issues.append("画面内烧出 AI 假字幕/乱码文字")
    if unplanned_cut_failed and not any("跳切" in x or "jump_cut" in x.lower() or "cut" in x.lower() for x in issues):
        issues.append("单拍镜头发生未规划中段跳切")
    if missing and qc.get("events_ok") is not False:
        issues.append("缺少必达动作核验记录：" + "、".join(missing))
    if framing:
        issues.append(framing)
    if pending and not issues:
        issues.append("在线质检未完成，请复核现有素材")
    return ReviewDecision(passed, pending, round(score, 2), face_failed, "".join(tags) + ("" if passed else "!"), issues)


_QC_FAILED_TAG = re.compile(r"\+(?:qc\d+(?:\.\d+)?(?:r\d+)?|(?:asr|gnm)\d+(?:\.\d+)?|pending|failed)!", re.I)


def is_qc_failed_source(source: Any) -> bool:
    """兼容旧标签及新标签。! 可能附在 GNM、ASR 或待复核标记后面。"""
    return bool(_QC_FAILED_TAG.search(str(source or "")))


def _extract_gray_patch_64(ffmpeg: str, img_path: Path) -> list[float] | None:
    """用纯 FFmpeg 抽取中心人物区域 64x64 灰度像素向量，零外部依赖。"""
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-v", "error", "-i", str(img_path),
            "-vf", "crop=min(iw\\,ih)*0.65:min(iw\\,ih)*0.65:(iw-min(iw\\,ih)*0.65)/2:ih*0.08,scale=64:64,format=gray",
            "-frames:v", "1", "-f", "rawvideo", "pipe:1",
        ],
        capture_output=True, timeout=20,
    )
    if proc.returncode != 0 or len(proc.stdout) < 64 * 64:
        return None
    raw = proc.stdout[: 64 * 64]
    mean = sum(raw) / float(len(raw))
    return [float(b) - mean for b in raw]


def _cosine_sim(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na <= 1e-8 or nb <= 1e-8:
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


def _compute_arcface_via_remote_gpu(
    ref_p: Path,
    frame_p: Path,
    control_url: str,
    control_token: str,
    *,
    min_sim: float,
    timeout: float = 25.0,
) -> dict[str, Any] | None:
    """调用运行中的 Colab 控制通道 POST /face-similarity 执行 GPU 512 维 ArcFace 余弦相似度比对。"""
    base = (control_url or "").strip().rstrip("/")
    tok = (control_token or "").strip()
    if not base or not tok:
        return None
    try:
        payload = {
            "ref_image_b64": base64.b64encode(ref_p.read_bytes()).decode("ascii"),
            "frame_image_b64": base64.b64encode(frame_p.read_bytes()).decode("ascii"),
        }
        req = urllib.request.Request(
            f"{base}/face-similarity",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok") and "similarity" in data:
            sim = float(data["similarity"])
            return {
                "passed": sim >= float(min_sim),
                "skipped": False,
                "similarity": round(sim, 4),
                "min_sim": float(min_sim),
                "method": str(data.get("method") or "arcface_remote_gpu"),
            }
    except Exception:
        return None
    return None


def _compute_arcface_via_local_facefusion(
    ref_p: Path,
    frame_p: Path,
    facefusion_dir: str = "",
    *,
    min_sim: float,
) -> dict[str, Any] | None:
    """直连本机已安装的 FaceFusion .venv 现成 ONNX ArcFace 模型，零重复装包实现 512 维余弦硬门禁。"""
    try:
        from filmkit.pipeline.face_lock import resolve_facefusion_env

        env_pair = resolve_facefusion_env(facefusion_dir)
        if env_pair is None:
            return None
        ff_dir, py_bin = env_pair
        probe = (
            "import json, os, sys, numpy as np\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "os.chdir(sys.argv[1])\n"
            "from facefusion import state_manager\n"
            "from facefusion.vision import read_static_image\n"
            "for k, v in (\n"
            "    ('execution_providers', ['cpu']),\n"
            "    ('execution_device_ids', ['0']),\n"
            "    ('execution_thread_count', 4),\n"
            "    ('download_providers', ['github', 'huggingface']),\n"
            "    ('download_scope', 'lite'),\n"
            "    ('face_detector_model', 'yolo_face'),\n"
            "    ('face_detector_size', '640x640'),\n"
            "    ('face_detector_score', 0.35),\n"
            "    ('face_detector_angles', [0]),\n"
            "    ('face_detector_margin', [0, 0, 0, 0]),\n"
            "    ('face_landmarker_model', '2dfan4'),\n"
            "    ('face_landmarker_score', 0.35),\n"
            "):\n"
            "    state_manager.init_item(k, v)\n"
            "try:\n"
            "    from facefusion.face_creator import get_many_faces, get_one_face\n"
            "    f1 = get_one_face(get_many_faces([read_static_image(sys.argv[2])]))\n"
            "    f2s = list(get_many_faces([read_static_image(sys.argv[3])]) or [])\n"
            "except ImportError:\n"
            "    from facefusion.face_analyser import get_one_face, get_many_faces\n"
            "    f1 = get_one_face(read_static_image(sys.argv[2]))\n"
            "    f2s = list(get_many_faces(read_static_image(sys.argv[3])) or [])\n"
            "def _v(f):\n"
            "    v = getattr(f, 'embedding_norm', None)\n"
            "    if v is None: v = getattr(f, 'normed_embedding', None)\n"
            "    return np.asarray(v, dtype=np.float32)\n"
            "if f1 is None or not f2s:\n"
            "    print(json.dumps({'ok': False}))\n"
            "else:\n"
            "    r = _v(f1)\n"
            "    # 多人同框时取画面内与参考照最像的那张脸，避免 get_one_face 随机取到另一个角色导致误判\n"
            "    sim = max(float(np.dot(r, _v(f))) for f in f2s)\n"
            "    print(json.dumps({'ok': True, 'similarity': round(sim, 4), 'faces': len(f2s)}))\n"
        )
        # 子进程会 chdir 到 FaceFusion 目录，必须传绝对路径，否则相对路径会静默读图失败返回 None
        r = subprocess.run(
            [str(py_bin), "-c", probe, str(ff_dir), str(Path(ref_p).resolve()), str(Path(frame_p).resolve())],
            cwd=str(ff_dir), capture_output=True, text=True, timeout=30,
        )
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
        if r.returncode == 0 and lines:
            data = json.loads(lines[-1])
            if data.get("ok") and "similarity" in data:
                sim = float(data["similarity"])
                return {
                    "passed": sim >= float(min_sim),
                    "skipped": False,
                    "similarity": round(sim, 4),
                    "min_sim": float(min_sim),
                    "method": "arcface_facefusion",
                }
    except Exception:
        return None
    return None


def _median_float(vals: list[float]) -> float:
    s = sorted(float(v) for v in vals)
    n = len(s)
    if n == 0:
        return 0.0
    m = n // 2
    return s[m] if n % 2 == 1 else 0.5 * (s[m - 1] + s[m])


def _compute_arcface_frames_via_local_facefusion(
    ref_p: Path,
    frame_paths: list[Path],
    facefusion_dir: str = "",
    *,
    min_sim: float,
) -> dict[str, Any] | None:
    """单次加载本机 FaceFusion .venv ArcFace 对多帧（如 20%/50%/80%）批量计算 512 维余弦中位数。"""
    if not frame_paths:
        return None
    if len(frame_paths) == 1:
        return _compute_arcface_via_local_facefusion(ref_p, frame_paths[0], facefusion_dir, min_sim=min_sim)
    try:
        from filmkit.pipeline.face_lock import resolve_facefusion_env

        env_pair = resolve_facefusion_env(facefusion_dir)
        if env_pair is None:
            return None
        ff_dir, py_bin = env_pair
        r = subprocess.run(
            [str(py_bin), "-c", _ARCFACE_BATCH_PROBE, str(ff_dir), str(Path(ref_p).resolve()), *[str(Path(p).resolve()) for p in frame_paths]],
            cwd=str(ff_dir), capture_output=True, text=True, timeout=45,
        )
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
        if r.returncode == 0 and lines:
            data = json.loads(lines[-1])
            oks = data.get("ok") or []
            rows = data.get("sims") or []
            if oks and oks[0] and rows:
                sims = [float(x) for x in rows[0] if x is not None]
                if sims:
                    med = _median_float(sims)
                    return {
                        "passed": med >= float(min_sim),
                        "skipped": False,
                        "similarity": round(med, 4),
                        "per_frame": [round(x, 4) for x in sims],
                        "min_sim": float(min_sim),
                        "method": "arcface_facefusion",
                    }
    except Exception:
        return None
    return None


def compute_face_identity_similarity(
    ref_image: Path,
    clip_path: Path,
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    min_sim: float = DEFAULT_FACE_ID_MIN_SIM,
    settings: dict[str, Any] | None = None,
    sample_fracs: tuple[float, ...] = (0.20, 0.50, 0.80),
) -> dict[str, Any]:
    """计算参考人脸原照与视频多帧（默认 20%/50%/80% 三帧中位数）的客观身份余弦相似度（三级生物特征门禁）：
    1) 优先调用运行中的 Colab GPU 控制通道 POST /face-similarity（FaceFusion CUDA ONNX ArcFace 512 维向量硬门禁）；
    2) 其次直连本机 FaceFusion .venv 现成 ONNX ArcFace 或本地 insightface（512 维余弦硬门禁）；
    3) 均未安装时安全降级纯 FFmpeg 零依赖结构余弦参考评分（fail-open 不误杀）。
    """
    st = settings or {}
    ref_p = Path(ref_image)
    clip_p = Path(clip_path)
    if not ref_p.is_file() or not clip_p.is_file():
        return {"passed": True, "skipped": True, "similarity": 1.0, "min_sim": float(min_sim), "method": "none"}

    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    dur = float(vid.probe_duration(clip_p, ff, fp) or 0.0)
    fracs = tuple(float(f) for f in (sample_fracs or (0.20, 0.50, 0.80)))
    sample_ts = [round(max(0.05, dur * fr), 3) for fr in fracs] if dur > 0.6 else [0.1]

    with tempfile.TemporaryDirectory(prefix="filmkit_faceid_") as td:
        frame_jpgs: list[Path] = []
        for fi, ts in enumerate(sample_ts):
            jpg = Path(td) / f"f{fi:02d}.jpg"
            try:
                subprocess.run(
                    [ff, "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(clip_p), "-vframes", "1", "-q:v", "2", str(jpg)],
                    check=True, timeout=25,
                )
                if jpg.is_file():
                    frame_jpgs.append(jpg)
            except Exception:
                continue
        if not frame_jpgs:
            return {"passed": True, "skipped": True, "similarity": 1.0, "min_sim": float(min_sim), "method": "error", "reason": "frame_extract_failed"}

        # 1a) 优先走远端 Colab CUDA GPU /face-similarity（零本机算力开销，多帧取中位数）
        ctrl_url = str(st.get("face_lock_control_url") or st.get("_compute_control_url") or "").strip()
        ctrl_tok = str(st.get("face_lock_control_token") or st.get("_compute_control_token") or "").strip()
        if ctrl_url and ctrl_tok:
            rem_sims: list[float] = []
            rem_method = "arcface_remote_gpu"
            for jpg in frame_jpgs:
                rem_res = _compute_arcface_via_remote_gpu(ref_p, jpg, ctrl_url, ctrl_tok, min_sim=float(min_sim))
                if rem_res is not None:
                    rem_sims.append(float(rem_res["similarity"]))
                    rem_method = str(rem_res.get("method") or rem_method)
            if rem_sims:
                med = _median_float(rem_sims)
                return {
                    "passed": med >= float(min_sim),
                    "skipped": False,
                    "similarity": round(med, 4),
                    "per_frame": [round(x, 4) for x in rem_sims],
                    "sample_fracs": list(fracs[: len(frame_jpgs)]),
                    "min_sim": float(min_sim),
                    "method": rem_method,
                }

        # 1b) 复用本机 FaceFusion .venv 现成 ONNX ArcFace 权重（单次加载多帧取中位数）
        ff_res = _compute_arcface_frames_via_local_facefusion(
            ref_p, frame_jpgs, str(st.get("face_lock_facefusion_dir") or ""), min_sim=float(min_sim),
        )
        if ff_res is not None:
            ff_res["sample_fracs"] = list(fracs[: len(frame_jpgs)])
            return ff_res

        # 1c) 其次尝试本机直接安装的 insightface
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore
            from insightface.app import FaceAnalysis  # type: ignore

            app = FaceAnalysis(name="buffalo_l", providers=["CUDAExecutionProvider", "CPUExecutionProvider"])
            app.prepare(ctx_id=0, det_size=(640, 640))
            img_ref = cv2.imread(str(ref_p))
            f_ref = app.get(img_ref) if img_ref is not None else []
            if f_ref:
                e1 = max(f_ref, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])).normed_embedding
                ins_sims: list[float] = []
                for jpg in frame_jpgs:
                    img_f = cv2.imread(str(jpg))
                    f_mid = app.get(img_f) if img_f is not None else []
                    if f_mid:
                        ins_sims.append(max(float(np.dot(e1, f.normed_embedding)) for f in f_mid))
                if ins_sims:
                    med = _median_float(ins_sims)
                    return {
                        "passed": med >= float(min_sim),
                        "skipped": False,
                        "similarity": round(med, 4),
                        "per_frame": [round(x, 4) for x in ins_sims],
                        "sample_fracs": list(fracs[: len(frame_jpgs)]),
                        "min_sim": float(min_sim),
                        "method": "arcface",
                    }
        except Exception:
            pass

        # 纯 FFmpeg 零依赖结构余弦兜底（提供量化遥测，不因缺库或光线变化误杀）
        v1 = _extract_gray_patch_64(ff, ref_p)
        if v1:
            fb_sims: list[float] = []
            for jpg in frame_jpgs:
                v2 = _extract_gray_patch_64(ff, jpg)
                if v2:
                    raw_c = _cosine_sim(v1, v2)
                    fb_sims.append(max(0.0, min(1.0, (raw_c + 1.0) * 0.5)))
            if fb_sims:
                med = _median_float(fb_sims)
                return {
                    "passed": True,
                    "skipped": False,
                    "similarity": round(med, 4),
                    "per_frame": [round(x, 4) for x in fb_sims],
                    "sample_fracs": list(fracs[: len(frame_jpgs)]),
                    "min_sim": float(min_sim),
                    "method": "perceptual_fallback",
                    "advisory": True,
                    "degraded": True,
                    "degraded_reason": "当前环境未安装 insightface/FaceFusion 且未连接远端 GPU 控制端，已降级为灰度感知参考值（非 512 维 ArcFace 硬门禁）",
                }
    return {"passed": True, "skipped": True, "similarity": 1.0, "min_sim": float(min_sim), "method": "fallback_skip"}


def _extract_batch_arcface_embeddings_local(
    image_map: dict[str, Path],
    facefusion_dir: str = "",
) -> dict[str, list[float]]:
    """单次加载 FaceFusion ONNX ArcFace 模型，批量提取多张定妆照 512 维单位归一化特征向量。"""
    try:
        from filmkit.pipeline.face_lock import resolve_facefusion_env

        env_pair = resolve_facefusion_env(facefusion_dir)
        if not (isinstance(env_pair, (tuple, list)) and len(env_pair) == 2):
            return {}
        ff_dir, py_bin = Path(env_pair[0]), Path(env_pair[1])
        if not py_bin.is_file():
            return {}
        valid_items = {k: str(Path(p).resolve()) for k, p in image_map.items() if Path(p).is_file()}
        if len(valid_items) < 2:
            return {}
        probe = (
            "import json, os, sys, numpy as np\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "os.chdir(sys.argv[1])\n"
            "items = json.loads(sys.argv[2])\n"
            "from facefusion import state_manager\n"
            "from facefusion.vision import read_static_image\n"
            "for k, v in (\n"
            "    ('execution_providers', ['cpu']),\n"
            "    ('execution_device_ids', ['0']),\n"
            "    ('execution_thread_count', 4),\n"
            "    ('download_providers', ['github', 'huggingface']),\n"
            "    ('download_scope', 'lite'),\n"
            "    ('face_detector_model', 'yolo_face'),\n"
            "    ('face_detector_size', '640x640'),\n"
            "    ('face_detector_score', 0.35),\n"
            "    ('face_detector_angles', [0]),\n"
            "    ('face_detector_margin', [0, 0, 0, 0]),\n"
            "    ('face_landmarker_model', '2dfan4'),\n"
            "    ('face_landmarker_score', 0.35),\n"
            "):\n"
            "    state_manager.init_item(k, v)\n"
            "try:\n"
            "    from facefusion.face_creator import get_many_faces, get_one_face\n"
            "    def _one(img): return get_one_face(get_many_faces([img]))\n"
            "except ImportError:\n"
            "    from facefusion.face_analyser import get_one_face\n"
            "    def _one(img): return get_one_face(img)\n"
            "out = {}\n"
            "for k, p in items.items():\n"
            "    f = _one(read_static_image(p))\n"
            "    if f is None:\n"
            "        continue\n"
            "    v = getattr(f, 'embedding_norm', None)\n"
            "    if v is None: v = getattr(f, 'normed_embedding', None)\n"
            "    if v is not None:\n"
            "        arr = np.asarray(v, dtype=np.float32)\n"
            "        n = float(np.linalg.norm(arr))\n"
            "        if n > 1e-8:\n"
            "            out[k] = (arr / n).tolist()\n"
            "print(json.dumps({'ok': True, 'embeddings': out}))\n"
        )
        r = subprocess.run(
            [str(py_bin), "-c", probe, str(ff_dir), json.dumps(valid_items)],
            cwd=str(ff_dir), capture_output=True, text=True, timeout=60,
        )
        lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
        if r.returncode == 0 and lines:
            data = json.loads(lines[-1])
            if data.get("ok") and isinstance(data.get("embeddings"), dict):
                return data["embeddings"]
    except Exception:
        return {}
    return {}


def audit_cast_distinctiveness(
    ref_files: dict[str, Path],
    *,
    person_of: dict[str, str] | None = None,
    max_cross_sim: float = 0.45,
    twin_block_sim: float = 0.55,
    facefusion_dir: str = "",
    _embeddings: dict[str, list[float]] | None = None,
) -> dict[str, Any]:
    """同剧不同角色定妆照 ArcFace 区分度体检，防止两名主角撞脸同模导致多角色同框时 H3 融脸。

    - 同 person_of 归属的不同年龄/造型变体自动跳过不比对；
    - 不同角色两两相似度 >= max_cross_sim (0.45) 报警告；
    - 不同角色两两相似度 >= twin_block_sim (0.55，已达生物特征“同一人”门槛) 判 collision（passed=False）。
    """
    pmap = dict(person_of or {})
    keys = [k for k in (ref_files or {}).keys() if k]
    if len(keys) < 2:
        return {"checked": False, "passed": True, "pairs": [], "warnings": [], "collisions": [], "max_sim": 0.0}
    embs = dict(_embeddings) if _embeddings is not None else _extract_batch_arcface_embeddings_local(
        {k: Path(v) for k, v in ref_files.items()}, facefusion_dir=facefusion_dir,
    )
    if len(embs) < 2:
        return {"checked": False, "passed": True, "pairs": [], "warnings": [], "collisions": [], "max_sim": 0.0}

    pairs: list[dict[str, Any]] = []
    warnings: list[str] = []
    collisions: list[str] = []
    max_sim = 0.0
    ordered = [k for k in keys if k in embs]
    for i in range(len(ordered)):
        for j in range(i + 1, len(ordered)):
            k1, k2 = ordered[i], ordered[j]
            p1 = pmap.get(k1, k1)
            p2 = pmap.get(k2, k2)
            if p1 == p2:
                continue
            sim = round(_cosine_sim(embs[k1], embs[k2]), 4)
            max_sim = max(max_sim, sim)
            status = "ok"
            if sim >= float(twin_block_sim):
                status = "collision"
                collisions.append(f"{k1} vs {k2}: ArcFace={sim:.4f} >= {twin_block_sim:.2f}（严重撞脸同模，必须拉大年龄/五官/胡须/服装廓形区分度）")
            elif sim >= float(max_cross_sim):
                status = "warn"
                warnings.append(f"{k1} vs {k2}: ArcFace={sim:.4f} >= {max_cross_sim:.2f}（人脸偏像，建议拉开妆造与服装色系区分）")
            pairs.append({"a": k1, "b": k2, "similarity": sim, "status": status})
    return {
        "checked": True,
        "passed": len(collisions) == 0,
        "pairs": pairs,
        "warnings": warnings,
        "collisions": collisions,
        "max_sim": round(max_sim, 4),
    }


_ARCFACE_BATCH_PROBE = (
    "import json, os, sys, numpy as np\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "os.chdir(sys.argv[1])\n"
    "from facefusion import state_manager\n"
    "from facefusion.vision import read_static_image\n"
    "for k, v in (\n"
    "    ('execution_providers', ['cpu']), ('execution_device_ids', ['0']), ('execution_thread_count', 4),\n"
    "    ('download_providers', ['github', 'huggingface']), ('download_scope', 'lite'),\n"
    "    ('face_detector_model', 'yolo_face'), ('face_detector_size', '640x640'), ('face_detector_score', 0.35),\n"
    "    ('face_detector_angles', [0]), ('face_detector_margin', [0, 0, 0, 0]),\n"
    "    ('face_landmarker_model', '2dfan4'), ('face_landmarker_score', 0.35),\n"
    "):\n"
    "    state_manager.init_item(k, v)\n"
    "from facefusion.face_creator import get_many_faces\n"
    "def _v(f):\n"
    "    v = getattr(f, 'embedding_norm', None)\n"
    "    if v is None: v = getattr(f, 'normed_embedding', None)\n"
    "    return np.asarray(v, dtype=np.float32)\n"
    "def all_embs(p):\n"
    "    return [_v(f) for f in (get_many_faces([read_static_image(p)]) or [])]\n"
    "def ref_emb(p):\n"
    "    fs = list(get_many_faces([read_static_image(p)]) or [])\n"
    "    if not fs: return None\n"
    "    f = max(fs, key=lambda x: float((x.bounding_box[2] - x.bounding_box[0]) * (x.bounding_box[3] - x.bounding_box[1])))\n"
    "    return _v(f)\n"
    "refs = [ref_emb(p) for p in sys.argv[2].split('|')]\n"
    "frames = [all_embs(p) for p in sys.argv[3:]]\n"
    "sims = []\n"
    "for r in refs:\n"
    "    row = []\n"
    "    for fe in frames:\n"
    "        row.append(None if (r is None or not fe) else round(max(float(np.dot(r, e)) for e in fe), 4))\n"
    "    sims.append(row)\n"
    "print(json.dumps({'ok': [r is not None for r in refs], 'sims': sims, 'faces': [len(fe) for fe in frames]}))\n"
)

# 某角色在某帧里的最高相似度低于该值，视为这一帧里没有出现该角色（被挤出画面 / 换成别人）
PRESENCE_MIN_SIM = 0.35


def score_clip_identity_multi(
    ref_images: list[Path],
    clip_path: Path,
    *,
    frames: int = 5,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """多角色多帧 512 维 ArcFace 身份评分：每个参考角色在每帧里取与之最像的那张脸。

    解决两个问题：
      1) 双人同框时旧逻辑只取一张脸（可能是另一个角色），把本来很像的镜头误判为不像；
      2) 只查第一个角色，同框的第二个角色像不像、有没有被挤出画面没人管。
    返回 per_ref（每个角色的 mean/min/presence）与 worst_mean / worst_presence 汇总。未装 FaceFusion 时 skipped=True。
    """
    from filmkit.pipeline.face_lock import resolve_facefusion_env

    st = settings or {}
    refs = [Path(r).resolve() for r in (ref_images or []) if r and Path(r).is_file()]
    clip_p = Path(clip_path).resolve()
    if not refs or not clip_p.is_file():
        return {"skipped": True, "per_ref": [], "worst_mean": 0.0, "worst_presence": 0.0, "method": "none"}
    env_pair = resolve_facefusion_env(str(st.get("face_lock_facefusion_dir") or ""))
    if env_pair is None:
        return {"skipped": True, "per_ref": [], "worst_mean": 0.0, "worst_presence": 0.0, "method": "facefusion_missing"}
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    dur = float(vid.probe_duration(clip_p, ff, fp) or 0.0)
    n = max(1, min(12, int(frames)))
    fracs = [0.5] if n == 1 else [0.1 + 0.8 * i / (n - 1) for i in range(n)]
    with tempfile.TemporaryDirectory(prefix="filmkit_faceid_multi_") as td:
        frame_paths: list[str] = []
        for i, fr in enumerate(fracs):
            jpg = Path(td) / f"f{i:02d}.jpg"
            try:
                subprocess.run(
                    [ff, "-y", "-v", "error", "-ss", f"{max(0.05, dur * fr):.3f}", "-i", str(clip_p),
                     "-vframes", "1", "-q:v", "2", str(jpg)],
                    check=True, timeout=25,
                )
                if jpg.is_file():
                    frame_paths.append(str(jpg))
            except Exception:
                continue
        if not frame_paths:
            return {"skipped": True, "per_ref": [], "worst_mean": 0.0, "worst_presence": 0.0, "method": "frame_error"}
        ff_dir, py_bin = env_pair
        try:
            r = subprocess.run(
                [str(py_bin), "-c", _ARCFACE_BATCH_PROBE, str(ff_dir), "|".join(str(x) for x in refs), *frame_paths],
                cwd=str(ff_dir), capture_output=True, text=True, timeout=60 + 10 * len(frame_paths) * len(refs),
            )
            lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
            data = json.loads(lines[-1]) if (r.returncode == 0 and lines) else {}
        except Exception as exc:
            return {"skipped": True, "per_ref": [], "worst_mean": 0.0, "worst_presence": 0.0, "method": "error", "reason": str(exc)[:120]}
    oks = data.get("ok") or []
    rows = data.get("sims") or []
    per_ref: list[dict[str, Any]] = []
    for i, ref in enumerate(refs):
        row = rows[i] if i < len(rows) else []
        sims = [float(x) for x in row if x is not None]
        ref_ok = bool(i < len(oks) and oks[i])
        if not ref_ok:
            per_ref.append({
                "ref": str(ref), "skipped": True, "no_face_detected": False,
                "mean": 0.0, "min": 0.0, "max": 0.0, "presence": 0.0,
                "detected_frames": 0, "per_frame": row,
            })
            continue
        if not sims:
            # 检测器正常运行且参考照有效，但所有抽帧均未检出任何人脸 -> 必须标记为 skipped=False, no_face_detected=True
            per_ref.append({
                "ref": str(ref), "skipped": False, "no_face_detected": True,
                "mean": 0.0, "min": 0.0, "max": 0.0, "presence": 0.0,
                "detected_frames": 0, "per_frame": row,
            })
            continue
        present = sum(1 for x in row if x is not None and float(x) >= PRESENCE_MIN_SIM)
        per_ref.append({
            "ref": str(ref),
            "skipped": False,
            "no_face_detected": False,
            "mean": round(sum(sims) / len(sims), 4),
            "min": round(min(sims), 4),
            "max": round(max(sims), 4),
            "presence": round(present / max(1, len(frame_paths)), 3),
            "detected_frames": len(sims),
            "per_frame": row,
        })
    valid = [p for p in per_ref if not p["skipped"]]
    if not valid:
        return {
            "skipped": True, "no_face_detected": False, "per_ref": per_ref,
            "worst_mean": 0.0, "worst_presence": 0.0, "detected_frames": 0,
            "faces_per_frame": data.get("faces") or [], "frames": len(frame_paths),
            "method": "ref_no_face",
        }
    all_no_face = all(bool(p.get("no_face_detected")) for p in valid)
    max_detected = max((int(p.get("detected_frames") or 0) for p in valid), default=0)
    return {
        "skipped": False,
        "no_face_detected": all_no_face,
        "per_ref": per_ref,
        "worst_mean": round(min(p["mean"] for p in valid), 4),
        "worst_presence": round(min(p["presence"] for p in valid), 3),
        "faces_per_frame": data.get("faces") or [],
        "frames": len(frame_paths),
        "detected_frames": max_detected,
        "method": "arcface_facefusion_no_face" if all_no_face else "arcface_facefusion_multi_ref",
    }


def score_clip_identity(
    ref_image: Path,
    clip_path: Path,
    *,
    frames: int = 5,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    settings: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """单角色多帧 512 维 ArcFace 身份评分（均匀抽帧，每帧取与参考照最像的那张脸）：返回 mean/min/per_frame。

    单帧中段评分会被眨眼/张嘴/转头偶然拉高或拉低，多帧均值才能公平比较同镜多个候选（best-of-N 选脸）。
    未安装 FaceFusion 时返回 skipped=True（fail-open）；检测器正常运行但 0 帧检出人脸时返回 skipped=False, no_face_detected=True。
    """
    res = score_clip_identity_multi([Path(ref_image)], Path(clip_path), frames=frames, ffmpeg=ffmpeg, ffprobe=ffprobe, settings=settings)
    if res.get("skipped") or not res.get("per_ref"):
        pr = (res.get("per_ref") or [{}])[0]
        return {
            "skipped": True, "no_face_detected": False, "mean": 0.0, "min": 0.0, "presence": 0.0,
            "detected_frames": 0, "per_frame": pr.get("per_frame") or [], "method": res.get("method"),
        }
    pr = res["per_ref"][0]
    if pr.get("skipped"):
        return {
            "skipped": True, "no_face_detected": False, "mean": 0.0, "min": 0.0, "presence": 0.0,
            "detected_frames": 0, "per_frame": pr.get("per_frame") or [], "method": "ref_no_face",
        }
    no_face = bool(pr.get("no_face_detected"))
    det_cnt = int(pr.get("detected_frames") or sum(1 for x in pr["per_frame"] if x is not None))
    return {
        "skipped": False,
        "no_face_detected": no_face,
        "mean": pr["mean"],
        "min": pr["min"],
        "max": pr["max"],
        "presence": pr["presence"],
        "per_frame": pr["per_frame"],
        "detected_frames": det_cnt,
        "faces_found": det_cnt,
        "frames": res.get("frames"),
        "method": "arcface_facefusion_no_face" if no_face else "arcface_facefusion_multi",
    }


def balanced_candidate_score(
    identity_mean: float,
    vlm_overall: float = 8.0,
    performance_score: float | None = None,
    *,
    framing_score: float | None = None,
    style_score: float | None = None,
    artifact_score: float | None = None,
    shot_scale: str = "",
) -> float:
    """平衡「像本人」与「表演自然度 + 画面/景别/瑕疵连贯度」的综合选片分（0~10）：
    - ArcFace 在 0.80 处封顶饱和（12.5x 映射），避免僵硬呆滞的 0.84 静态脸压过 0.76 但生动自然的真人表演；
    - 远景/中远景（wide/medium_wide）降低 ArcFace 权重并以安全基准托底，杜绝乱推大头照凭 ArcFace 反超守住远景的好片；
    - 当 framing/style/artifact 任一低于 5.5（存在镜内跳切、背景突变或多手/崩坏瑕疵）时施加硬惩罚。
    """
    id_norm = max(0.0, min(10.0, float(identity_mean or 0.0) * 12.5))
    vlm_norm = max(0.0, min(10.0, float(vlm_overall or 0.0)))
    perf_norm = max(0.0, min(10.0, float(performance_score if performance_score is not None else vlm_norm)))
    sc = str(shot_scale or "").strip().lower()
    if sc in ("wide", "medium_wide"):
        id_wide = max(6.5, min(8.0, id_norm))
        base = 0.12 * id_wide + 0.53 * vlm_norm + 0.35 * perf_norm
    else:
        base = 0.45 * id_norm + 0.30 * vlm_norm + 0.25 * perf_norm
    cont_vals = [float(x) for x in (framing_score, style_score, artifact_score) if x is not None]
    penalty = 0.0
    if cont_vals:
        worst = min(cont_vals)
        if worst < 5.5:
            penalty = (5.5 - worst) * 1.15
    return round(max(0.0, base - penalty), 3)


def pick_best_identity_candidate(
    ref_image: Path,
    clips: list[Path],
    *,
    frames: int = 5,
    settings: dict[str, Any] | None = None,
) -> tuple[Path | None, list[dict[str, Any]]]:
    """同镜多个候选中选出与原照最像的一条（按多帧 ArcFace 均值，均值相同时取最低帧更高者）。"""
    scored: list[dict[str, Any]] = []
    for c in clips:
        res = score_clip_identity(ref_image, Path(c), frames=frames, settings=settings)
        scored.append({"clip": str(c), **res})
    valid = [s for s in scored if not s.get("skipped")]
    if not valid:
        return (Path(clips[0]) if clips else None), scored
    best = max(valid, key=lambda s: (float(s["mean"]), float(s["min"])))
    return Path(best["clip"]), scored


_QC_SYSTEM_PROMPT = (
    "You are a strict film-dailies visual QC director inspecting an AI-generated video clip strip.\n"
    "The image shows panels left-to-right:\n"
    "- If 4 panels: [Panel 1: Target Keyframe Reference] | [Panel 2: Clip Start ~0.2s] | [Panel 3: Clip Mid 50%] | [Panel 4: Clip End].\n"
    "- If 6 panels: [Panel 1: Target Keyframe Reference] | [Panels 2-6: 5 evenly spaced frames from Clip Start (10%) to Clip End (90%)].\n"
    "- If 3 to 6 panels (no keyframe reference): frames sampled across the clip (or across each planned shot midpoint in a multi-shot scene) from Clip Start to Clip End.\n\n"
    "Evaluate strictly for visual continuity defects:\n"
    "1. identity_score (0-10): Face, hairstyle, outfit, and props stay consistent across all panels (if a character appears).\n"
    "2. style_score (0-10): Background environment, color palette, lighting, and art style remain consistent without sudden warm/cool or style shifts.\n"
    "3. framing_score (0-10): Primary speaking subject stays properly framed in ONE unbroken continuous camera take. A smooth, gradual cinematic dolly push-in where the exact same room geometry and body posture evolve seamlessly is GOOD (>=7.5). HOWEVER, penalize heavily (<=4.5) ANY mid-shot jump cut, sudden abrupt scale jump from medium shot to tight headshot between adjacent panels, abrupt angle flip, foreground shoulder/head sweeping across and blocking the center face, posture teleporting (standing suddenly becoming seated), newly invented background walls/paintings, or speaker walking out of frame.\n"
    "4. artifact_score (0-10): Free of double weapons/bows, mangled extra hands/fingers, unprompted fire/sparks/smoke on indoor props, severe melting, black/corrupted frames, "
    "or props rendered as the wrong object versus the intended action (e.g. an auction paddle turning into a table tennis racket). "
    "If visible writing on a document, certificate, screen or other prop is clearly gibberish or mutates between frames, "
    "set garbled_prop_text=true and artifact_score <= 5. Do not flag small, defocused or intentionally hidden text.\n"
    "5. performance_score (0-10): Acting looks like a restrained, genuinely human prestige-drama performance — natural blinking, subtle living eye gaze, "
    "organic brow/cheek micro-expressions, and relaxed realistic mouth movement matching the dialogue emotion. Penalize heavily (<=5.0) BOTH extremes: "
    "(a) a frozen, blank, unblinking mannequin-like face where only the mouth moves; AND "
    "(b) exaggerated AI over-acting such as locked sorrowful inverted-V furrowed brows, unnatural O-shaped puckered lips, theatrical wide-eyed mugging, abrupt mask-like smile-to-scowl snaps, or facial emotion contradicting the intended mood. "
    "Give 10 if no human face is visible.\n"
    "6. Mandatory physical events (if listed under [Mandatory Visual Action Verification]): inspect ALL panels carefully and verify whether EACH listed physical event visibly happens on screen. If a character only speaks without performing the required physical action (e.g. says 'fire' with zero visible muzzle flash/recoil, or reacts to a broken banner with zero broken banner/sparks), mark present=false and all_events_present=false.\n\n"
    "Return ONLY valid compact JSON (no markdown fences):\n"
    '{"identity_score": 9.0, "style_score": 8.5, "framing_score": 9.0, "artifact_score": 9.0, "performance_score": 8.5, '
    '"all_events_present": true, "events_verified": [], "garbled_prop_text": false, '
    '"issues": ["short issue if any"], '
    '"fix_hint": "concise English camera/continuity/action lock instruction if any score < 7 or any mandatory event is missing, else empty string"}'
)


def resolve_vlm_credentials(settings: dict[str, Any] | None = None) -> tuple[str, str, str, str]:
    """返回 (provider, api_key, base_url, model)。provider 为 'gemini' | 'openai_compat' | ''。"""
    st = settings or {}
    # 零费用本地/局域网多模态质检优先（支持 Qwen3-VL / Qwen2.5-VL / Ollama / vLLM / MLX-VLM，即使 FILMKIT_ZERO_GEMINI=1 也生效）
    local_vlm_url = str(st.get("vlm_qc_local_url") or os.environ.get("FILMKIT_LOCAL_VLM_URL") or "").strip().rstrip("/")
    if local_vlm_url:
        local_vlm_model = (
            str(st.get("vlm_qc_local_model") or os.environ.get("FILMKIT_LOCAL_VLM_MODEL") or "").strip()
            or "Qwen3-VL-8B-Instruct"
        )
        local_vlm_key = (
            str(st.get("vlm_qc_local_api_key") or os.environ.get("FILMKIT_LOCAL_VLM_API_KEY") or "").strip()
            or "local"
        )
        return "openai_compat", local_vlm_key, local_vlm_url, local_vlm_model

    provider = str(st.get("vlm_qc_provider") or st.get("llm_provider") or "gemini").strip().lower()
    raw_model = str(st.get("vlm_qc_model") or "").strip()
    model = raw_model or DEFAULT_VLM_QC_MODEL

    if provider == "openai_compat":
        base_url = str(st.get("vlm_qc_base_url") or st.get("llm_base_url") or "").strip().rstrip("/")
        api_key = str(st.get("vlm_qc_api_key") or st.get("llm_api_key") or "").strip()
        if base_url and api_key:
            if raw_model.lower() in ("", "auto", "default"):
                from filmkit.writers_room import discover_openai_compat_model

                model = discover_openai_compat_model(base_url, api_key, family="claude") or DEFAULT_VLM_QC_MODEL
            return "openai_compat", api_key, base_url, model

    # Gemini Key 解析顺序：显式设置 -> 环境变量 -> 本机/PVC 密钥文件
    gem_key = (
        str(st.get("vlm_qc_api_key") or "").strip()
        or str(st.get("gemini_api_key") or "").strip()
        or (str(st.get("llm_api_key") or "").strip() if provider == "gemini" else "")
        or os.environ.get("GEMINI_API_KEY", "").strip()
        or os.environ.get("GOOGLE_API_KEY", "").strip()
    )
    if not gem_key:
        for cand in (
            Path.home() / ".secrets" / "gemini_api_key",
            Path("/data/filmkit/.secrets/gemini_api_key"),
        ):
            try:
                if cand.is_file():
                    val = cand.read_text(encoding="utf-8").strip()
                    if val:
                        gem_key = val
                        break
            except OSError:
                pass
    if gem_key:
        if raw_model.lower() in ("", "auto", "default"):
            model = _gm.pick_best_model("vlm_qc", gem_key)
        return "gemini", gem_key, "", model
    return "", "", "", model


def build_qc_strip(
    clip_path: Path,
    out_jpg: Path,
    *,
    first_frame_path: Path | None = None,
    sample_frames: int = 3,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    sample_times: list[float] | None = None,
) -> Path:
    """抽取视频首/中/尾 3 帧（或 5 帧高密动作抽样，若有首帧图则拼在最左侧）生成紧凑横向 JPEG 质检条。"""
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    clip_path = Path(clip_path)
    out_jpg = Path(out_jpg)
    out_jpg.parent.mkdir(parents=True, exist_ok=True)

    dur = 0.0
    try:
        dur = float(vid.probe_duration(clip_path, ff, fp) or 0.0)
    except Exception:
        dur = 0.0
    n_samples = 5 if int(sample_frames or 3) >= 5 else 3
    if dur <= 0.6:
        times = [0.05, 0.2, 0.4] if n_samples == 3 else [0.04, 0.14, 0.26, 0.38, 0.50]
    elif n_samples == 5:
        times = [
            round(max(0.05, min(dur - 0.06, dur * r)), 3)
            for r in (0.08, 0.28, 0.50, 0.72, 0.92)
        ]
    else:
        times = [
            min(0.2, dur * 0.08),
            round(dur * 0.5, 3),
            round(max(0.25, dur - 0.22), 3),
        ]
    if sample_times:
        # 整场戏：按每个镜头中段取样，避免均匀抽帧漏掉 2 秒的插入镜头
        times = [round(max(0.05, min(max(0.06, dur - 0.06), float(t))), 3) for t in sample_times][:6]

    with tempfile.TemporaryDirectory(prefix="filmkit_vlmqc_") as td:
        td_p = Path(td)
        panels: list[Path] = []
        if first_frame_path and Path(first_frame_path).is_file():
            panels.append(Path(first_frame_path))
        for idx, t in enumerate(times):
            frame_p = td_p / f"f{idx}.jpg"
            subprocess.run(
                [ff, "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(clip_path), "-vframes", "1", "-q:v", "4", str(frame_p)],
                check=True,
                timeout=30,
            )
            if frame_p.is_file() and frame_p.stat().st_size > 512:
                panels.append(frame_p)
        if not panels:
            raise RuntimeError(f"未能从 {clip_path} 抽取质检帧")
        cmd = [ff, "-y", "-v", "error"]
        for p in panels:
            cmd += ["-i", str(p)]
        n = len(panels)
        # 按源视频真实宽高比动态计算单格尺寸（如 768x1344=4:7 -> 320x560），避免硬塞 320x568 造出上下 4px 假黑边误导 VLM
        cw, ch = vid.probe_resolution(clip_path, ff, fp)
        if cw > 0 and ch > 0:
            pw = 480 if cw > ch else 320
            ph = max(2, int(round(pw * ch / cw)) // 2 * 2)
        else:
            pw, ph = (320, 568)
        has_ref = bool(first_frame_path and Path(first_frame_path).is_file())
        ref_close_ratio = False
        if has_ref and cw > 0 and ch > 0:
            rw, rh = vid.probe_resolution(panels[0], ff, fp)
            if rw > 0 and rh > 0:
                ref_close_ratio = abs((rw / rh) - (cw / ch)) / max(cw / ch, 1e-6) <= 0.15
        scale_parts = []
        for i in range(n):
            if i == 0 and has_ref and ref_close_ratio:
                scale_parts.append(
                    f"[{i}:v]scale={pw}:{ph}:force_original_aspect_ratio=increase,crop={pw}:{ph}[v{i}]"
                )
            else:
                scale_parts.append(
                    f"[{i}:v]scale={pw}:{ph}:force_original_aspect_ratio=decrease,pad={pw}:{ph}:(ow-iw)/2:(oh-ih)/2:black[v{i}]"
                )
        fc = ";".join(scale_parts) + ";" + "".join(f"[v{i}]" for i in range(n)) + f"hstack=inputs={n}[out]"
        cmd += ["-filter_complex", fc, "-map", "[out]", "-q:v", "4", str(out_jpg)]
        subprocess.run(cmd, check=True, timeout=30)
    return out_jpg


GENRE_QC_CRITERIA: dict[str, str] = {
    "product_commercial": (
        "[Genre-Specific Commercial Product QC] Strictly inspect hero product geometry, bottle/packaging symmetry, "
        "clean material reflections, and surface text. If product shape warps/melts or displays garbled nonsensical AI letters/logos, "
        "set artifact_score <= 5 and state 'garbled product text' or 'warped product geometry' in issues."
    ),
    "action_scifi_blockbuster": (
        "[Genre-Specific Action & Sci-Fi QC] Strictly inspect limb separation, weapon/vehicle structural rigidity, and kinetic clarity. "
        "If limbs tangle, weapons bend/duplicate/vanish, or vehicles morph mid-motion, set artifact_score <= 5 and note in issues."
    ),
    "guofeng_xuanhuan_epic": (
        "[Genre-Specific 2.5D/3D Guofeng Anime QC] Strictly verify consistent Chinese anime/donghua rendering style across all frames. "
        "Penalize accidental drift into photorealistic live-action faces or broken cel/3D shading (style_score <= 5)."
    ),
    "guofeng_3d_dark": (
        "[Genre-Specific Dark 3D Guofeng Anime QC] Strictly verify consistent dark 3D Chinese donghua modeling, costume armor/robes, "
        "and moody lighting. Penalize photorealistic drift or face geometry collapse (style_score <= 5)."
    ),
    "suspense_anime": (
        "[Genre-Specific Dark Suspense Anime QC] Strictly verify crisp dark anime linework and atmospheric shadow consistency. "
        "Penalize abrupt shift to 3D CGI or live-action texture (style_score <= 5)."
    ),
    "cinematic_documentary": (
        "[Genre-Specific Documentary QC] Strictly verify authentic observational realism, real-world natural skin pores, and honest available light. "
        "Penalize glossy beauty-filter plastic skin or exaggerated theatrical soap-opera posing (style_score <= 5 or performance_score <= 5)."
    ),
    "music_video_rhythm": (
        "[Genre-Specific Music Video QC] Strictly verify fluid expressive rhythmic motion energy and cohesive bold color palette. "
        "If the performer stands stiff/frozen or motion stalls dead mid-shot, set performance_score <= 5."
    ),
    "feature_film_trailer": (
        "[Genre-Specific Theatrical Trailer QC] Strictly verify prestige theatrical cinema gravitas, layered depth framing, "
        "restrained grounded acting, and consistent motivated lighting across every sampled frame."
    ),
    "chinese_viral_skit": (
        "[Genre-Specific Viral Skit QC] Strictly verify lively authentic comedic micro-expressions, consistent everyday props, "
        "clear natural luminous skin texture (zero waxy distortion or patchy artifacts), and complete full-head framing."
    ),
    "live_action_drama": (
        "[Genre-Specific Live-Action Drama QC] Strictly verify authentic expressive dramatic acting, clear natural luminous skin texture "
        "(zero patchy blotches or waxy artifacts), stable hand-held props, and consistent eye-line/framing."
    ),
    "urban_romance": (
        "[Genre-Specific Urban Romance QC] Strictly verify warm authentic chemistry, fair clear translucent luminous skin texture "
        "(zero muddy blotches or unnatural plastic distortion), and genuine emotional micro-expressions."
    ),
    "costume_drama": (
        "[Genre-Specific Costume Drama QC] Strictly verify authentic historical Chinese hairstyle/hairpins/hanfu layering continuity "
        "and zero modern objects or costume collar/sleeve morphing across frames."
    ),
}


def required_events(events) -> list[str]:
    """按镜头顺序去重，兼容旧脚本中的单条字符串。"""
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, (list, tuple)):
        return []
    return list(dict.fromkeys(e.strip() for e in events if isinstance(e, str) and e.strip()))


def shot_events(shot: dict[str, Any]) -> list[str]:
    """整场与逐拍要求一并核对，兼容未在顶层汇总动作的制片脚本。"""
    events = required_events(shot.get("must_show_events"))
    for beat in shot.get("beats") or []:
        if isinstance(beat, dict):
            events.extend(required_events(beat.get("must_show_events")))
    return list(dict.fromkeys(events))


def unverified_events(shot: dict[str, Any], vision: dict[str, Any]) -> list[str]:
    """包括复用旧缓存时，汇总结论不能代替逐个动作的肯定判断。"""
    required = shot_events(shot)
    if not required:
        return []
    items = vision.get("events_verified")
    if not isinstance(items, list):
        return required
    verified: dict[str, list[bool]] = {}
    for item in items:
        if isinstance(item, dict):
            label = str(item.get("event") or "").strip()
            verified.setdefault(label, []).append(item.get("present") is True)
    missing = [e for e in required if verified.get(e) != [True]]
    if missing:
        return missing
    if (len(items) != len(required) or vision.get("all_events_present", True) is not True
            or vision.get("events_ok", True) is not True or vision.get("skipped")):
        return required
    return []


def unchecked_events(result: dict[str, Any], events) -> dict[str, Any]:
    """保留未验证的动作和待复核标志，禁止用未运行的质检为必达动作背书。"""
    required = required_events(events)
    if required:
        result.update(passed=False, events_ok=False, events_verified=[], missing_events=required, review_pending=True)
        result.setdefault("issues", []).append("待核实必达动作：" + "、".join(required))
    return result


def build_qc_prompt_context(
    prompt_context: str = "",
    preset: str = "",
    *,
    must_show_events: list[str] | None = None,
) -> str:
    """将单镜画面描述、12 类题材专属视觉质检细则与必达物理动作清单合并为 VLM 审查上下文。"""
    parts: list[str] = []
    base = (prompt_context or "").strip()
    if base:
        parts.append(base[:2400])
    extra = GENRE_QC_CRITERIA.get((preset or "").strip().lower(), "")
    if extra:
        parts.append(extra)
    events = required_events(must_show_events)
    if events:
        ev_lines = "\n".join(f"- {e}" for e in events)
        parts.insert(0,
            "[Mandatory Visual Action Verification]\n"
            "Verify whether EVERY ONE of these required physical events visibly appears in the sampled clip frames:\n"
            f"{ev_lines}\n"
            'Copy each event label exactly, once per item. Use false for anything not clearly visible. '
            'Return `"events_verified": [{"event": "...", "present": true/false, "evidence": "..."}]` and '
            '`"all_events_present": true/false`. If ANY listed event is NOT visibly shown, set `"all_events_present": false`.'
        )
    return "\n\n".join(parts)


def _parse_qc_json(raw_text: str) -> dict[str, Any]:
    txt = (raw_text or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z]*\n?", "", txt)
        txt = re.sub(r"\n?```$", "", txt).strip()
    m = re.search(r"\{.*\}", txt, re.S)
    if not m:
        raise ValueError(f"VLM response missing JSON object: {txt[:240]}")
    data = json.loads(m.group(0))
    if not isinstance(data, dict):
        raise ValueError("VLM response JSON is not an object")
    return data


def _call_gemini_vision(api_key: str, model: str, strip_jpg: Path, prompt_context: str, timeout: float = 35.0) -> str:
    b64 = base64.b64encode(strip_jpg.read_bytes()).decode("ascii")
    user_text = _QC_SYSTEM_PROMPT
    if prompt_context:
        user_text += f"\n\nIntended shot description:\n{prompt_context[:4800]}"
    api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
    url = f"{api_base}/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{
            "parts": [
                {"inlineData": {"mimeType": "image/jpeg", "data": b64}},
                {"text": user_text},
            ]
        }],
        "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
    }
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key, "User-Agent": "filmkit/1.0"}
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    if proxy_secret:
        headers["X-Proxy-Secret"] = proxy_secret
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return _gm.extract_gemini_text(resp)


def _call_openai_compat_vision(
    base_url: str, api_key: str, model: str, strip_jpg: Path, prompt_context: str, timeout: float = 35.0
) -> str:
    b64 = base64.b64encode(strip_jpg.read_bytes()).decode("ascii")
    user_text = _QC_SYSTEM_PROMPT
    if prompt_context:
        user_text += f"\n\nIntended shot description:\n{prompt_context[:4800]}"
    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    payload = {
        "model": model,
        "temperature": 0.1,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
            ],
        }],
    }
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return str((((resp.get("choices") or [{}])[0].get("message") or {}).get("content") or "")).strip()


def _score_dict_to_result(
    data: dict[str, Any],
    min_score: float,
    *,
    must_show_events: list[str] | None = None,
) -> dict[str, Any]:
    def _num(k: str) -> float:
        if k == "performance_score" and k not in data:
            return 8.0
        value = data.get(k)
        if isinstance(value, bool) or value is None or not (0.0 <= float(value) <= 10.0):
            raise ValueError(f"视觉质检缺少有效的 {k}")
        return float(value)

    id_s = _num("identity_score")
    st_s = _num("style_score")
    fr_s = _num("framing_score")
    ar_s = _num("artifact_score")
    # 表演自然度：旧模型/旧回包没有该字段时按 8.0 计，兼容历史调用
    pf_s = _num("performance_score")
    sub_min = min(id_s, st_s, fr_s, ar_s, pf_s)
    overall = round((id_s + st_s + fr_s + ar_s + pf_s) / 5.0, 2)
    # 任一单项严重崩坏（低于 min_score - 1.5）也直接判不合格，避免平均分掩盖单点穿帮
    passed = (overall >= float(min_score)) and (sub_min >= max(0.0, float(min_score) - 1.5))
    raw_issues = data.get("issues")
    issues = [str(x).strip() for x in raw_issues if str(x).strip()] if isinstance(raw_issues, list) else []
    fix_hint = str(data.get("fix_hint") or "").strip()
    garbled_prop = data.get("garbled_prop_text") is True
    if garbled_prop:
        passed = False
        issues.append("道具文字乱码或跨帧变化")
        fix_hint = (fix_hint + " Preserve supplied artwork or show the plain reverse of the prop. "
                    "Keep the action visible without invented lettering.").strip()

    req_events = required_events(must_show_events)
    raw_ev = data.get("events_verified")
    events_verified = [x for x in raw_ev if isinstance(x, dict)] if isinstance(raw_ev, list) else []
    missing_events: list[str] = []
    events_ok = True
    if req_events:
        # 总结字段不能替代逐项核验，重复、缺项、字符串 "true"、矛盾结果均不能放行。
        missing_events = unverified_events({"must_show_events": req_events}, data)
        events_ok = not missing_events
        if not events_ok:
            passed = False
            issues.append("未演出必达物理动作或未逐项核实：" + "、".join(missing_events))
            action_fix = "Visibly execute the mandatory physical action on screen: " + "; ".join(missing_events)
            fix_hint = f"{fix_hint} {action_fix}".strip() if fix_hint else action_fix

    return {
        "passed": passed,
        "skipped": False,
        "overall_score": overall,
        "min_subscore": sub_min,
        "garbled_prop_text": bool(garbled_prop),
        "scores": {
            "identity": id_s,
            "style": st_s,
            "framing": fr_s,
            "artifact": ar_s,
            "performance": pf_s,
        },
        "events_ok": events_ok,
        "events_verified": events_verified,
        "missing_events": missing_events,
        "issues": issues,
        "fix_hint": fix_hint,
    }


def _face_issue_text(face_id_res: dict[str, Any]) -> str:
    """人脸门禁不通过时的问题描述；多角色同框时点名是哪个角色不像。"""
    bad = [x for x in (face_id_res.get("per_ref") or []) if not x.get("passed", True)]
    if bad:
        return "；".join(
            f"人脸余弦相似度偏低[{Path(str(x.get('ref') or '')).stem}]({float(x.get('similarity', 0)):.2f}<{float(x.get('min_sim', 0)):.2f})"
            for x in bad
        )
    return f"人脸余弦相似度偏低({face_id_res['similarity']:.2f}<{face_id_res['min_sim']:.2f})"


def evaluate_shot_clip(
    clip_path: Path,
    *,
    first_frame_path: Path | None = None,
    ref_face_path: Path | None = None,
    ref_face_paths: list[Path] | None = None,
    prompt_context: str = "",
    preset: str = "",
    must_show_events: list[str] | None = None,
    settings: dict[str, Any] | None = None,
    min_score: float | None = None,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    vision_caller: Callable[[Path, str], str] | None = None,
    log: Callable[[str], None] | None = None,
    sample_frames: int | None = None,
    sample_times: list[float] | None = None,
) -> dict[str, Any]:
    """对刚生成的单镜 mp4 做在线视觉一致性打分及可选人脸检查。异常时标记为待复核。

    ref_face_paths 传入同框的全部角色参考照时，每个角色都要单独达标（任一角色不像或被挤出画面即不通过）。
    """
    st = settings or {}
    req_events = required_events(must_show_events if must_show_events is not None else st.get("must_show_events"))
    face_id_res = None
    refs: list[Path] = []
    for rp in ([ref_face_path] if ref_face_path else []) + list(ref_face_paths or []):
        if rp and Path(rp).is_file() and Path(rp).resolve() not in [r.resolve() for r in refs]:
            refs.append(Path(rp))
    if refs and bool(st.get("face_id_qc_enabled", True)):
        fid_min = float(st.get("face_id_min_sim", DEFAULT_FACE_ID_MIN_SIM) or DEFAULT_FACE_ID_MIN_SIM)
        per_ref = [
            {**compute_face_identity_similarity(r, Path(clip_path), ffmpeg=ffmpeg, ffprobe=ffprobe, min_sim=fid_min, settings=st), "ref": str(r)}
            for r in refs
        ]
        worst = min(per_ref, key=lambda x: float(x.get("similarity", 1.0)))
        face_id_res = dict(worst)
        face_id_res["passed"] = all(bool(x.get("passed", True)) for x in per_ref)
        if len(per_ref) > 1:
            face_id_res["per_ref"] = per_ref

    if not st.get("vlm_qc_enabled", True):
        passed_flag = True if (not face_id_res or face_id_res.get("passed", True)) else False
        out = {"passed": passed_flag, "skipped": True, "overall_score": 0.0, "issues": [], "fix_hint": "", "reason": "disabled"}
        if face_id_res:
            out["face_id"] = face_id_res
            if not passed_flag:
                out["skipped"] = False
                out["issues"] = [_face_issue_text(face_id_res)]
                out["fix_hint"] = "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait."
        return unchecked_events(out, req_events)
    threshold = float(min_score if min_score is not None else st.get("vlm_qc_min_score", DEFAULT_VLM_QC_MIN_SCORE))
    # 已注入调用方时不读取宿主机密钥，也不向在线模型列表发起探测。
    provider, api_key, base_url, model = (
        ("", "", "", "injected") if vision_caller is not None else resolve_vlm_credentials(st)
    )
    if vision_caller is None and not provider:
        if log:
            log("  [vlm-qc] 未检测到 Gemini / VLM API Key，跳过在线视觉质检")
        passed_flag = True if (not face_id_res or face_id_res.get("passed", True)) else False
        out = {"passed": passed_flag, "skipped": passed_flag, "overall_score": 0.0, "issues": [], "fix_hint": "", "reason": "no_api_key"}
        if face_id_res:
            out["face_id"] = face_id_res
            if not passed_flag:
                out["issues"] = [_face_issue_text(face_id_res)]
                out["fix_hint"] = "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait."
        return unchecked_events(out, req_events)

    if vision_caller is None and provider == "gemini" and _gm.zero_gemini_mode():
        if log:
            log("  [vlm-qc] 已开启 FILMKIT_ZERO_GEMINI=1，跳过 Gemini 在线视觉质检（本地人脸硬门禁保持生效）")
        passed_flag = True if (not face_id_res or face_id_res.get("passed", True)) else False
        out_zero = {
            "passed": passed_flag,
            "skipped": passed_flag,
            "overall_score": 0.0,
            "issues": ([] if passed_flag else [_face_issue_text(face_id_res)]),
            "fix_hint": "" if passed_flag else "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait.",
            "reason": "zero_gemini_mode",
        }
        if face_id_res:
            out_zero["face_id"] = face_id_res
        return unchecked_events(out_zero, req_events)

    if vision_caller is None and provider == "gemini":
        fatal = _gm.gemini_fatal_error()
        if fatal is not None:
            face_ok = True if (not face_id_res or face_id_res.get("passed", True)) else False
            out_fatal = {
                "passed": False,
                "skipped": face_ok,
                "review_pending": True,
                "degraded": True,
                "degraded_reason": f"gemini_circuit_open: HTTP {fatal['code']} ({fatal['message']})",
                "overall_score": 0.0,
                "issues": ([] if face_ok else [_face_issue_text(face_id_res)]) + [f"在线质检已熔断(HTTP {fatal['code']})，待复核"],
                "fix_hint": "" if face_ok else "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait.",
                "reason": f"circuit_open_http_{fatal['code']}",
            }
            if face_id_res:
                out_fatal["face_id"] = face_id_res
            return unchecked_events(out_fatal, req_events)

    with tempfile.TemporaryDirectory(prefix="filmkit_qcstrip_") as td:
        strip_jpg = Path(td) / "qc_strip.jpg"
        try:
            build_qc_strip(
                Path(clip_path), strip_jpg,
                first_frame_path=first_frame_path,
                sample_frames=(int(sample_frames) if sample_frames else (5 if req_events else 3)),
                ffmpeg=ffmpeg, ffprobe=ffprobe, sample_times=sample_times,
            )
            eff_preset = (preset or str(st.get("preset_key") or "")).strip()
            effective_ctx = build_qc_prompt_context(prompt_context, eff_preset, must_show_events=req_events)
            # 同一拼图重试，不因评分服务超时而重新生成视频。
            retries = min(2, max(0, int(st.get("vlm_qc_network_retries", 1))))
            for attempt in range(retries + 1):
                try:
                    if vision_caller is not None:
                        raw = vision_caller(strip_jpg, effective_ctx)
                    elif provider == "openai_compat":
                        raw = _call_openai_compat_vision(base_url, api_key, model, strip_jpg, effective_ctx)
                    else:
                        raw = _call_gemini_vision(api_key, model, strip_jpg, effective_ctx)
                    break
                except (TimeoutError, ConnectionError, urllib.error.URLError) as exc:
                    if attempt >= retries or (isinstance(exc, urllib.error.HTTPError)
                                              and exc.code not in {408, 500, 502, 503, 504}):
                        raise
                    if log:
                        log(f"  [vlm-qc] 评分连接异常，重试同一素材 {attempt + 1}/{retries}")
            parsed = _parse_qc_json(raw)
            res = _score_dict_to_result(parsed, threshold, must_show_events=req_events)
            res["model"] = model
            if face_id_res:
                res["face_id"] = face_id_res
                if not face_id_res.get("passed", True):
                    res["passed"] = False
                    res["issues"].append(_face_issue_text(face_id_res))
                    if not res["fix_hint"]:
                        res["fix_hint"] = "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait."
            return res
        except Exception as exc:
            fatal = _gm.check_and_trip_gemini_http_error(exc) if (vision_caller is None and provider == "gemini") else None
            if log:
                if fatal is not None:
                    log(f"  [vlm-qc] {fatal['message']}")
                else:
                    log(f"  [vlm-qc] 在线质检未完成，保留素材待复核: {type(exc).__name__}")
            # VLM 异常降级时不得吞掉前面已失败的生物特征人脸硬门禁
            face_ok = True if (not face_id_res or face_id_res.get("passed", True)) else False
            out_err = {
                "passed": False,
                "skipped": face_ok,
                "review_pending": True,
                "degraded": True,
                "degraded_reason": (
                    f"gemini_http_{fatal['code']}: {fatal['message']}"
                    if fatal is not None
                    else f"vlm_error: {type(exc).__name__}"
                ),
                "overall_score": 0.0,
                "issues": ([] if face_ok else [_face_issue_text(face_id_res)]) + [
                    f"在线质检已熔断(HTTP {fatal['code']})，待复核" if fatal is not None else "画面质检异常，待复核"
                ],
                "fix_hint": "" if face_ok else "Preserve exact facial bone structure, eyes, nose, and jawline from the reference portrait.",
                "reason": (f"circuit_open_http_{fatal['code']}" if fatal is not None else f"error: {type(exc).__name__}"),
            }
            if face_id_res:
                out_err["face_id"] = face_id_res
            return unchecked_events(out_err, req_events)


def motion_reroll_hint(dyn: dict[str, Any], *, has_speech: bool, shot: dict | None = None) -> str:
    """只修正检测到的问题。无对白镜头不向模型暗示说话动作。"""
    face = dyn.get("gnm_face") or {}
    hints = []
    from .direction import framing_fault, lip_frozen_exempt
    if framing_fault(shot or {}, dyn):
        hints.append(FRAMING_CORRECTION)
    if face.get("face_distortion_flag"):
        hints.append("Keep facial proportions and landmarks stable through the action.")
    if face.get("dead_stare_flag"):
        hints.append("Preserve the intended eyeline with relaxed eyelids, subtle refocusing and natural blinking.")
    if has_speech and face.get("lip_frozen_flag") and not lip_frozen_exempt(shot):
        hints.append("Only the current speaker articulates the written line with a relaxed jaw and natural timing.")
    if dyn.get("burned_subtitle_flag"):
        hints.append("Strictly forbid any burned-in subtitles, captions, Chinese/English text overlays, or watermarks at the bottom of the frame.")
    if dyn.get("unplanned_cut_flag") and not (shot or {}).get("beats"):
        hints.append("Maintain one continuous unbroken camera take from start to finish with zero mid-shot jump cuts.")
    if dyn.get("stiff_flag"):
        hints.append("Let the scripted action unfold with a clear onset and a natural settling pause.")
    return " ".join(hints)


def build_reroll_prompt(original_prompt: str, fix_hint: str = "") -> str:
    """为热卡自动重抽拼装防漂移锁定约束，不破坏原有 H3 多模态标签结构。"""
    base = (original_prompt or "").rstrip()
    lock_parts = []
    if "Strictly lock camera framing" not in base:
        lock_parts.append(
            "Strictly lock camera framing at the opening frame, then follow the planned camera movement. "
            "Preserve set design, color palette and character identity without unplanned cuts or drift. "
            "Never cut away to an empty background during a performance."
        )
    hint = (fix_hint or "").strip()
    if hint and f"QC correction: {hint}" not in base:
        lock_parts.append(f"QC correction: {hint.rstrip('.')}.")
    if not lock_parts:
        return base
    # 保留 H3 的声音段落，避免把镜头修正嵌进音效或对白。
    head, marker, tail = base.partition("overall_soundscape:")
    visual = (head.rstrip() + " " + " ".join(lock_parts)).strip()
    return visual + ("\n" + marker + tail if marker else "")
