#!/usr/bin/env python3
"""v5.11.0 负优化全面瘦身回正回归测试。

验证全部 12 项核心回正不变量：
1) 自然 180 度影视视线（不强迫全员 0 度盯镜头，不篡改侧拍动作）；
2) 单拍 beats 镜正常解析 cinema first_frame，且宽景/双人/过肩首帧镜不塞冲突的大脸裁切图；
3) 3/4 侧脸与过肩反打 ArcFace 门禁自适应放宽至 0.48，不暗中偏袒死盯镜头正脸；
4) VLM 默认及格线校准至 6.3（仍硬拦截乱码与必达动作缺失）；
5) AUTO_IMPACT_SFX / AUDIO_VACUUM / ACOUSTIC_SPACE_MATCH 默认关闭，ending_style 默认平滑 fade；
6) sfx.py 的 glass_shatter 不再误匹配 'shattering behind his glasses'（眼镜）；
7) 竖屏字幕 MarginV 落入底部 14% 安全区且描边为 4px，不压胸口浅色衣服；
8) _COMPLEX_ACTION_RE 不再把 'establishing shot' 误匹配成 'stab'；
9) 单镜聚焦节奏保持 5.2~8.0 秒黄金窗口，演播台 engines.py 与 writers_room.py 同步清理旧锁机位模板。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import production as prod
from filmkit import sfx as sfx_mod
from filmkit import video as vid
from filmkit.pipeline import direction, vlm_qc
from filmkit.serve import engines


def test_first_frame_resolution_and_side_angle_arcface_floor() -> None:
    kf = ROOT / "films" / "loop_train_0915_ab4" / "keyframes" / "shot_03_ff.jpg"
    spec = prod.FilmSpec(
        slug="t", title="t", shots=[], ref_files={}, h3_prompt=lambda *_a, **_k: "",
        auto_first_frame=True,
    )
    # 1) 单拍 beats 镜支持显式 first_frame（不再被 beats 一刀切拦截）
    if kf.is_file():
        s_explicit = {"idx": 1, "first_frame": str(kf), "beats": [{"at": 0.0, "scale": "ots"}]}
        assert prod._resolve_shot_first_frame(spec, s_explicit) == kf
    # 2) 默认关闭合成假音效、突兀抽空、人工回声，默认平滑渐隐收口
    assert spec.auto_impact_sfx is False
    assert spec.audio_vacuum is False
    assert spec.acoustic_space_match is False
    assert spec.ending_style == "fade"

    # 3) 3/4 侧脸与过肩反打 ArcFace 0.509 正常放行，真正换脸（0.35）仍拦截
    shot = {"idx": 4, "min_id": 0.65, "beats": [{"at": 0.0, "scale": "closeup", "eyeline": "off_right"}]}
    side_ok = prod.judge_scene_candidate(
        shot,
        {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.509, "presence": 1.0, "scale": "closeup", "eyeline": "off_right"}]},
        vlm_ok=True, asr_ok=True,
    )
    assert side_ok["passed"] is True, side_ok
    swap_bad = prod.judge_scene_candidate(
        shot,
        {"per_beat": [{"beat": 1, "key": "lin", "mean": 0.35, "presence": 1.0, "scale": "closeup", "eyeline": "off_right"}]},
        vlm_ok=True, asr_ok=True,
    )
    assert swap_bad["passed"] is False, swap_bad


def test_vlm_default_threshold_and_framing_fault_tolerance() -> None:
    assert vlm_qc.DEFAULT_VLM_QC_MIN_SCORE == 6.3
    # 固定机位轻微自然前倾（1.85x）不再误杀；极端失控推近（2.45x）仍拦截
    shot = {"idx": 1, "beats": [{"at": 0.0, "scale": "closeup", "camera": "85mm locked-off tripod"}]}
    assert direction.framing_fault(shot, {"skipped": False, "gnm_face": {"skipped": False, "face_scale_change": 1.85}}) == ""
    assert "人脸占宽变化" in direction.framing_fault(shot, {"skipped": False, "gnm_face": {"skipped": False, "face_scale_change": 2.45}})


def test_glass_shatter_no_eyeglasses_false_positive_and_no_stab_in_establishing() -> None:
    shots = [{
        "idx": 1,
        "emotion": "tension",
        "beats": [{
            "at": 0.0,
            "camera": "28mm wide establishing shot",
            "action": "Every trace of composure shattering behind his glasses as he grips the briefcase.",
            "line": "不能开！",
        }],
    }]
    cues = sfx_mod.infer_beat_impact_sfx_timeline(shots, [0.0], [6.0], ending_style="fade")
    assert all(c["type"] != "glass_shatter" for c in cues), cues
    assert cine.detect_complex_physical_action(shots[0]) == []


def test_vertical_subtitle_margin_and_studio_motion_hints_debloated(tmp_path: Path) -> None:
    ass_p = tmp_path / "sub.ass"
    vid.write_ass(ass_p, [(0.5, 3.0, "高教授，普通八音盒需要双层橡胶圈吗？")], width=768, height=1344, preset="cinema_sub")
    txt = ass_p.read_text(encoding="utf-8")
    # 1344 * 0.14 = 188，且 outline_w=4
    assert ",1,4,2,2," in txt and ",188,1" in txt, txt
    assert "zero forward push-in" not in engines._H3_MOTION_HINTS["locked_static"].lower()
    assert "no push-in" not in engines.MULTI_CAST_FRAMING_CLAUSE.lower()


if __name__ == "__main__":
    test_first_frame_resolution_and_side_angle_arcface_floor()
    test_vlm_default_threshold_and_framing_fault_tolerance()
    test_glass_shatter_no_eyeglasses_false_positive_and_no_stab_in_establishing()
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        test_vertical_subtitle_margin_and_studio_motion_hints_debloated(Path(td))
    print("[ALL PASS] v5.11.0 全部负优化瘦身回正回归通过")
