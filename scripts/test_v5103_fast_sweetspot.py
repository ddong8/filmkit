#!/usr/bin/env python3
"""v5.10.3 快速版甜点早停与单镜紧凑气口回归测试。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import production as prod


def test_fast_take_acceptable_sweetspot_and_hard_guards() -> None:
    shot = {
        "idx": 5,
        "beats": [{"at": 0.0, "scale": "closeup", "camera": "85mm locked-off tripod", "focus": "gao"}],
    }
    # 1) 高还原无硬伤的 6.5 分镜头应一次早停，不白耗第二遍 GPU
    clean_65 = {
        "asr_ok": True,
        "judge": {"passed": False, "primary_mean": 0.872},
        "vlm": {"passed": False, "skipped": False, "overall_score": 6.50},
        "identity": {"per_beat": [{"beat": 1, "key": "gao", "scale": "closeup", "mean": 0.872, "presence": 1.0}]},
        "dynamics": {"skipped": False, "stiff_flag": False, "gnm_face": {"skipped": False, "face_scale_change": 1.15}},
    }
    assert prod._fast_take_acceptable(shot, clean_65) is True

    # 2) VLM < 6.2 必须重抽
    weak_vlm = {**clean_65, "vlm": {"passed": False, "skipped": False, "overall_score": 5.85}}
    assert prod._fast_take_acceptable(shot, weak_vlm) is False

    # 3) 固定机位严重怼脸拉近（>1.65x）必须重抽
    zoom_fault = {
        **clean_65,
        "dynamics": {"skipped": False, "stiff_flag": False, "gnm_face": {"skipped": False, "face_scale_change": 2.47}},
    }
    assert prod._fast_take_acceptable(shot, zoom_fault) is False

    # 4) 双人同框副角色相似度严重跌破侧脸底线（< 0.32）必须重抽
    two_shot_bad_costar = {
        **clean_65,
        "identity": {
            "per_beat": [{
                "beat": 1, "key": "chen", "scale": "two_shot", "mean": 0.81, "presence": 1.0,
                "costars": [{"key": "lin", "mean": 0.28, "presence": 1.0}],
            }]
        },
    }
    assert prod._fast_take_acceptable(shot, two_shot_bad_costar) is False

    # 5) 道具文字乱码 / ASR 未达标必须重抽
    garbled = {**clean_65, "vlm": {"passed": False, "skipped": False, "overall_score": 6.8, "garbled_prop_text": True}}
    assert prod._fast_take_acceptable(shot, garbled) is False
    assert prod._fast_take_acceptable(shot, {**clean_65, "asr_ok": False}) is False


def test_compact_focused_beat_weight_preserves_breath_floor() -> None:
    line = "九点十二分！我第七次醒在三号车厢，三分钟后会出事！"
    takes = cine.plan_scene_takes([{"speaker": "lin", "line": line, "scale": "closeup"}], focused=True)
    length = takes[0]["length"]
    chars = cine.count_spoken_cn_chars(line)
    # 单镜聚焦回归 5.5~8.0 秒黄金短剧节奏（~3.2 字/秒 + 气口），不再拖成 10~11 秒导致后段漂移
    assert length / 24.0 >= chars / 3.2 + 0.55
    assert length <= 192, f"22 字单句应落在黄金短剧窗口 <=192f(8.0s)，实际 {length}f"
