"""FilmKit v5.2 电影运镜多样性编排与防「由远及近」推近泛滥回归测试。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import writers_room as wr
from filmkit.serve import engines


def test_camera_move_classification_and_anti_push_phrase_handling() -> None:
    assert cine.classify_camera_move("50mm closeup, slow motivated push-in toward his eyes") == "push_in"
    assert cine.classify_camera_move("85mm tight closeup creeping imperceptibly closer") == "push_in"
    assert cine.classify_camera_move("28mm wide shot, camera pulls steadily backward revealing the courtyard") == "pull_out"
    assert cine.classify_camera_move("50mm medium shot, camera trucks smoothly left with medium amplitude at steady speed, zero forward push-in") == "truck_lateral"
    assert cine.classify_camera_move("85mm closeup, stationary camera with zero forward push-in, racking crisp focus from teacup onto her eyes") == "rack_focus"
    assert cine.classify_camera_move("50mm closeup, locked-off tripod shot with zero forward push-in or zoom") == "locked_static"
    assert cine.classify_camera_move("35mm medium shot, camera pans smoothly right across the hall with zero forward zoom") == "pan"
    assert cine.classify_camera_move("50mm shot, camera pedestals smoothly upward from the letter to eye level without pushing forward") == "pedestal_tilt"
    assert cine.classify_camera_move("50mm closeup, camera orbits smoothly in a subtle constant-distance arc without pushing closer") == "arc_orbit"
    assert cine.classify_camera_move("50mm medium shot at eye level framing the magistrate behind the desk") == "unanchored"


def test_enforce_camera_choreography_on_push_heavy_h3_scenes() -> None:
    # 模拟旧版《悬泉置》典型毛病：16 拍里 8 个 push-in（50%）、连续推近 + 5 个未锚定方向拍
    scenes = [
        {
            "idx": si,
            "emotion": ("climax" if si == 4 else "confrontation"),
            "beats": [
                {"at": 0.0, "scale": "wide", "speaker": "shen", "line": f"第{si}场第一句", "camera": "35mm wide shot, slow push-in across the hall"},
                {"at": 3.5, "scale": "closeup", "speaker": "kang", "line": f"第{si}场第二句", "camera": "85mm closeup, pushing forward tightly onto his face"},
                {"at": 7.0, "scale": "extreme_closeup", "speaker": "", "line": "", "camera": "100mm macro shot aimed at the wooden seal"},
                {"at": 10.0, "scale": "medium", "speaker": "shen", "line": f"第{si}场末句", "camera": "50mm medium shot at eye level"},
            ],
        }
        for si in range(1, 5)
    ]

    before = cine.audit_camera_choreography(scenes)
    assert not before["passed"]
    assert before["push_in_ratio"] == 0.5
    assert before["consecutive_push_in"] >= 4
    assert before["unanchored_count"] >= 6

    fixed = cine.enforce_camera_choreography(scenes, max_push_in_ratio=0.22, max_push_per_scene=1)
    after = cine.audit_camera_choreography(fixed)
    assert after["passed"], f"Expected clean choreography after enforcement, got {after}"
    assert after["push_in_ratio"] <= 0.22
    assert after["consecutive_push_in"] == 0
    assert after["unanchored_count"] == 0
    assert after["distinct_move_types"] >= 4

    # 验证 100% 保留原台词、说话人与场次节拍，且高潮场（idx=4）保留了关键 push-in
    for s_old, s_new in zip(scenes, fixed):
        assert len(s_old["beats"]) == len(s_new["beats"])
        for b_old, b_new in zip(s_old["beats"], s_new["beats"]):
            assert b_old["line"] == b_new["line"]
            assert b_old["speaker"] == b_new["speaker"]
            assert b_old["at"] == b_new["at"]

    # 验证 build_multishot_scene_prompt 对未锚定镜头自动加防前推锁 + 全局防推近纪律
    raw_unanchored = {
        "refs": ["shen"],
        "cast_names": {"shen": "沈归"},
        "location": "驿站木案前",
        "beats": [{"at": 0.0, "scale": "closeup", "speaker": "shen", "line": "查清封泥。", "camera": "85mm closeup at eye level"}],
    }
    p = cine.build_multishot_scene_prompt(raw_unanchored)
    assert "NEVER add unprompted forward push-in or zoom drift" in p
    assert "zero forward push-in or zoom" in p


def test_enforce_camera_choreography_on_flat_studio_shots_and_writers_room() -> None:
    flat_shots = [
        {"idx": i, "motion": "zoom_in", "camera_move": "dolly_in", "shot_scale": "closeup", "emotion": ("climax" if i == 8 else "tension"), "duration": 4.0}
        for i in range(1, 9)
    ]
    before = cine.audit_camera_choreography(flat_shots)
    assert not before["passed"] and before["push_in_ratio"] == 1.0
    fixed = cine.enforce_camera_choreography(flat_shots, max_push_in_ratio=0.22)
    after = cine.audit_camera_choreography(fixed)
    assert after["passed"], after
    assert after["push_in_count"] <= 2 and after["consecutive_push_in"] == 0
    assert fixed[7]["camera_move"] == "dolly_in"  # 高潮第 8 镜优先保留推近

    # 验证 _H3_MOTION_HINTS 包含全部新三段式运镜键且不含旧 near-axis 残留
    for key in ("locked_static", "rack_focus", "truck_left", "truck_right", "dolly_out", "pedestal_up", "pedestal_down", "arc_orbit"):
        assert key in engines._H3_MOTION_HINTS

    # 验证 Writers' Room 自动对导演输出执行运镜多样性防推近纠偏
    def mock_caller(stage: str, prompt: str, cfg: dict) -> str:
        if stage == "architect":
            return json.dumps({
                "episode_title": "暗桩", "logline": "对峙", "hook_3s": "拔刀", "cliffhanger": "箭至",
                "scenes": [{"scene_idx": 1, "location": "驿站", "cast": ["沈归"], "emotion": "climax", "conflict": "逼供", "twist": "反转", "beats_outline": ["拍1"]}],
            }, ensure_ascii=False)
        if stage == "dialogue":
            return json.dumps({
                "episode_title": "暗桩", "logline": "对峙", "hook_3s": "拔刀", "cliffhanger": "箭至",
                "scenes": [{
                    "scene_idx": 1, "location": "驿站", "cast": ["沈归"], "emotion": "climax", "conflict": "逼供", "twist": "反转",
                    "beats": [
                        {"at": 0.0, "speaker": "沈归", "objective": "逼供", "subtext": "藏刀", "physical_tell": "敲案", "line": "封泥动过。", "tone": "冷笑"},
                        {"at": 3.5, "speaker": "沈归", "objective": "施压", "subtext": "试探", "physical_tell": "挑灯", "line": "再编一句？", "tone": "压低"},
                        {"at": 7.0, "speaker": "沈归", "objective": "亮证", "subtext": "锁死", "physical_tell": "拍符", "line": "这是真符。", "tone": "陡冷"},
                        {"at": 10.5, "speaker": "沈归", "objective": "收网", "subtext": "绝杀", "physical_tell": "拔刀", "line": "封仓！", "tone": "冷喝"},
                    ],
                }],
            }, ensure_ascii=False)
        if stage == "critic":
            return json.dumps({"scores": {"hook": 90, "pacing_density": 90, "character_voice": 90, "subtext": 90, "causality": 90, "continuity_payoff": 90}, "verdict": "pass", "summary": "优", "findings": []}, ensure_ascii=False)
        return json.dumps({
            "style": "cinema",
            "h3_scenes": [{
                "idx": 1, "length": 311, "emotion": "climax",
                "beats": [
                    {"at": 0.0, "scale": "wide", "speaker": "沈归", "line": "封泥动过。", "camera": "35mm wide shot, slow push-in"},
                    {"at": 3.5, "scale": "medium", "speaker": "沈归", "line": "再编一句？", "camera": "50mm medium shot, pushing in closer"},
                    {"at": 7.0, "scale": "closeup", "speaker": "沈归", "line": "这是真符。", "camera": "85mm closeup, slow dolly-in"},
                    {"at": 10.5, "scale": "closeup", "speaker": "沈归", "line": "封仓！", "camera": "85mm closeup, pushing tightly in"},
                ],
            }],
        }, ensure_ascii=False)

    res = wr.run_writers_room(
        "沈归验符封仓", title="暗桩", num_scenes=1, pitch_count=1,
        output_format="h3_scenes", max_rounds=1, enable_blind_attribution=False, llm_caller=mock_caller,
    )
    cam_audit = res["director_spec"].get("camera_choreography_audit")
    assert cam_audit and cam_audit["passed"] is True
    assert cam_audit["push_in_count"] == 1 and cam_audit["consecutive_push_in"] == 0


if __name__ == "__main__":
    test_camera_move_classification_and_anti_push_phrase_handling()
    test_enforce_camera_choreography_on_push_heavy_h3_scenes()
    test_enforce_camera_choreography_on_flat_studio_shots_and_writers_room()
    print("ALL v5.2 CAMERA CHOREOGRAPHY & ANTI-PUSH-IN TESTS PASSED")
