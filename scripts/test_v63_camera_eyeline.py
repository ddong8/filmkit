"""FilmKit v6.3 有动机运镜与对话视线规则回归测试。

1) 运镜词表按 MiniMax-H3 官方写法：运动类型 + 幅度（with small/large amplitude）+ 速度（at slow/fast speed）；
2) audit_static_camera_ratio：有脸镜头锁机位比例超过 40% 告警；
3) 锁死/禁止运镜短语改写成有动机运镜（无脸插入镜与 lock_camera 不改），CLI 与演播台同一入口生效；
4) 对话戏 to_camera / 空视线自动改成朝向对手，登场亮相与单人特写允许 to_camera；
5) 首帧生图提示词带 3/4 侧脸朝向。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit.serve import engines

_LOCKED_CAMERA = (
    "Strictly static locked tripod 50mm over-the-shoulder shot keeping {zhou}'s face clearly visible across {lu}'s "
    "blurred foreground shoulder; ZERO camera pan, ZERO camera zoom, ZERO text"
)


def _scene(beats: list[dict], **extra) -> dict:
    return {
        "refs": ["zhou", "lu"], "cast_names": {"zhou": "Zhou", "lu": "Lu"}, "location": "boardroom", **extra,
        "beats": beats,
    }


def test_move_directives_use_h3_type_amplitude_speed() -> None:
    static_like = {"locked_static", "static", "rack_focus"}
    for key, phrase in cine.CAMERA_MOVE_DIRECTIVES.items():
        if key in static_like:
            assert "static shot" in phrase, (key, phrase)
            continue
        assert ("amplitude" in phrase) or ("shakes slightly" in phrase) or ("shakes strongly" in phrase), (key, phrase)
        assert ("at slow speed" in phrase) or ("at fast speed" in phrase), (key, phrase)
    for key in ("shake_slight", "shake_strong", "pov", "tracking", "arc_orbit"):
        assert key in cine.CAMERA_MOVE_DIRECTIVES
    # 新增运镜能被准确归类，与推近预算审计兼容
    assert cine.classify_camera_move(cine.CAMERA_MOVE_DIRECTIVES["shake_slight"]) == "handheld_shake"
    assert cine.classify_camera_move(cine.CAMERA_MOVE_DIRECTIVES["tracking"]) == "truck_lateral"
    assert cine.classify_camera_move(cine.CAMERA_MOVE_DIRECTIVES["arc_orbit"]) == "arc_orbit"
    assert cine.classify_camera_move(cine.CAMERA_MOVE_DIRECTIVES["pov"]) == "pov"
    assert cine.classify_camera_move(cine.CAMERA_MOVE_DIRECTIVES["dolly_in"]) == "push_in"
    assert cine.classify_camera_move("eyes locked off-left onto her rival") == "unanchored"
    # 演播台单镜运镜句直接复用同一张词表
    assert engines._H3_MOTION_HINTS["truck_left"].startswith("The camera trucks left with small amplitude at slow speed")
    for scale_palette in cine._H3_REPLACEMENT_MOVES_BY_SCALE.values():
        assert all(kind != "locked_static" for kind, _ in scale_palette)


def test_motivated_move_by_emotion() -> None:
    base = {"scale": "closeup", "speaker": "zhou", "line": "你确定？"}
    assert cine.pick_motivated_move({**base, "tone": "stunned shock"}) == "dolly_in"
    assert cine.pick_motivated_move({**base, "tone": "stunned shock"}, allow_push=False) != "dolly_in"
    assert cine.pick_motivated_move({**base, "action": "shouting angrily"}) == "shake_slight"
    assert cine.pick_motivated_move({**base, "scale": "medium", "action": "counterattack, turns the tables"}) == "arc_orbit"
    assert cine.pick_motivated_move({**base, "action": "counterattack 反杀"}) == "low_angle_push_in"
    assert cine.pick_motivated_move({**base, "scale": "wide", "action": "reveals the evidence"}) == "pull_out"
    assert cine.pick_motivated_move({**base, "action": "reveals the evidence"}) in ("truck_left", "truck_right")
    assert cine.pick_motivated_move({"scale": "extreme_closeup", "no_face": True}) == "locked_static"


def test_audit_static_camera_ratio_warns_above_40_percent() -> None:
    scenes = [
        _scene([{"scale": "closeup", "speaker": "zhou", "line": "签字。", "camera": _LOCKED_CAMERA}]),
        _scene([{"scale": "medium", "speaker": "lu", "line": "不签。", "camera": "Unbroken locked 85mm close-up of {lu}"}]),
        _scene([{"scale": "medium", "speaker": "zhou", "line": "好。", "camera": "50mm medium, the camera trucks left with small amplitude at slow speed"}]),
        _scene([{"scale": "extreme_closeup", "no_face": True, "camera": "Locked tripod macro of the pen"}]),
    ]
    audit = cine.audit_static_camera_ratio(scenes)
    assert audit["face_total"] == 3 and audit["static_count"] == 2
    assert not audit["passed"] and audit["issues"], audit
    fixed = cine.enforce_camera_choreography(scenes)
    after = cine.audit_static_camera_ratio(fixed)
    assert after["passed"] and after["static_count"] == 0, after
    assert cine.audit_camera_choreography(fixed)["push_in_ratio"] <= 0.5
    flat = [{"idx": i, "shot_scale": "medium", "camera_move": "locked_static", "prompt": "Lin talks"} for i in range(5)]
    assert not cine.audit_static_camera_ratio(flat)["passed"]


def test_lock_phrases_rewritten_except_no_face_and_explicit_lock() -> None:
    scene = _scene([
        {"scale": "ots", "speaker": "zhou", "listener": "lu", "line": "三百万，走的是你的卡。", "camera": _LOCKED_CAMERA,
         "action": "Staying framed in the locked wide shot, {zhou} leans in", "tone": "cold threat"},
        {"scale": "extreme_closeup", "no_face": True, "camera": "Unbroken locked tripod 100mm macro on the pen; zero faces"},
        {"scale": "closeup", "focus": "lu", "camera": "Strictly static locked tripod 85mm close-up of {lu}", "lock_camera": True},
    ])
    fixed = cine.enforce_camera_choreography([scene])[0]["beats"]
    cam0 = fixed[0]["camera"]
    assert "locked tripod" not in cam0.lower() and "ZERO camera" not in cam0 and "strictly static" not in cam0.lower()
    assert "with small amplitude" in cam0 or "shakes slightly" in cam0, cam0
    assert "50mm over-the-shoulder shot" in cam0 and "ZERO text" in cam0
    assert "locked wide shot" not in fixed[0]["action"]
    assert fixed[1]["camera"] == "Unbroken locked tripod 100mm macro on the pen; zero faces"
    assert fixed[2]["camera"] == "Strictly static locked tripod 85mm close-up of {lu}"

    # CLI 制片入口默认尊重导演显式静态锁机位，仅在显式 motivate_camera=True 时改写有动机运镜
    prompt_default = cine.build_cinema_h3_prompt(scene)
    assert "Strictly static locked tripod 50mm" in prompt_default
    prompt = cine.build_cinema_h3_prompt(scene, motivate_camera=True)
    assert "ZERO camera pan" not in prompt and "Strictly static locked tripod 50mm" not in prompt
    assert "Unbroken locked tripod 100mm macro" in prompt
    assert "Strictly static locked tripod 85mm close-up" in prompt
    # 单镜：默认不再静默强制抖镜/推近，显式 camera_move / auto_motivate_camera 均精确生效
    face_flat = cine.compile_shot_cinematography({"shot_scale": "medium", "speaker": "lin", "line": "走吧。", "auto_motivate_camera": True})
    assert "locked tripod" not in face_flat and "at slow speed" in face_flat
    insert_flat = cine.compile_shot_cinematography({"shot_scale": "extreme_closeup", "prompt": "pen on paper"})
    assert "static macro" in insert_flat or "static shot" in insert_flat
    locked_flat = cine.compile_shot_cinematography({"shot_scale": "medium", "camera_move": "locked_static", "speaker": "lin"})
    assert cine.CAMERA_MOVE_DIRECTIVES["locked_static"] in locked_flat
    # 演播台单镜：默认尊重显式 locked_static，仅显式 auto_motivate_camera=True 时才按情绪改写
    studio_static = engines.build_h3_multimodal_prompt("Lin argues angrily across the desk", motion="locked_static", dialogue="林：凭什么？")
    assert "static shot on a locked tripod" in studio_static
    studio_face = engines.build_h3_multimodal_prompt("Lin argues angrily across the desk", motion="locked_static", dialogue="林：凭什么？", auto_motivate_camera=True)
    assert cine.CAMERA_MOVE_DIRECTIVES["locked_static"][1:] not in studio_face and "shakes slightly" in studio_face
    studio_insert = engines.build_h3_multimodal_prompt("Insert detail only. Pen on paper.", motion="locked_static", auto_motivate_camera=True)
    assert "static shot on a locked tripod" in studio_insert
    studio_locked = engines.build_h3_multimodal_prompt("Lin waits", motion="locked_static", lock_camera=True, auto_motivate_camera=True)
    assert "static shot on a locked tripod" in studio_locked


def test_dialogue_to_camera_redirected_to_partner() -> None:
    # 对话戏（有台词 + 对手在场）写 to_camera 或留空都改成看向对手
    shot = {"shot_scale": "medium", "speaker": "shen", "cast": ["shen", "lu"], "line": "谁签的？", "eyeline": "to_camera"}
    assert cine.infer_eyeline(shot) in ("off_left", "off_right", "each_other")
    assert cine.apply_eyeline_policy({**shot, "eyeline": ""}) == "off_right"
    assert cine.apply_eyeline_policy({**shot, "speaker": "lu", "eyeline": ""}) == "off_left"
    assert cine.apply_eyeline_policy({**shot, "shot_scale": "two_shot"}) == "each_other"
    assert cine.apply_eyeline_policy({**shot, "speaker_side": "right"}) == "off_left"
    ots = {"shot_scale": "ots", "speaker": "shen", "eyeline": "to_camera"}
    assert cine.apply_eyeline_policy(ots) != "to_camera"

    scene = _scene([
        {"scale": "closeup", "speaker": "zhou", "line": "签。", "eyeline": "to_camera", "camera": "85mm close-up"},
        {"scale": "medium", "speaker": "lu", "line": "不签。", "camera": "50mm medium"},
    ])
    fixed = cine.enforce_camera_choreography([scene])[0]["beats"]
    assert fixed[0]["eyeline"] == "off_right" and fixed[1]["eyeline"] == "off_left"
    prompt = cine.build_multishot_scene_prompt(scene)
    assert "deliberate direct eye contact into the camera lens" not in prompt
    assert "toward screen-right at their scene partner" in prompt and "toward screen-left at their scene partner" in prompt
    # 演播台：分镜视线也走同一套规则
    studio = engines.compose_studio_prompt("", {"prompt": "Shen asks", "cast": ["沈", "陆"], "dialogue": "沈：谁签的？", "eyeline": "to_camera"})
    assert cine.EYELINE_DIRECTIVES["to_camera"] not in studio
    # 审计仍按 25% 上限统计直视镜
    assert cine.audit_storyboard_diversity([{**shot, "idx": i} for i in range(4)])["to_camera_ratio"] == 0.0


def test_intro_and_solo_closeup_allow_to_camera() -> None:
    intro = {"shot_scale": "medium", "speaker": "shen", "cast": ["shen", "lu"], "line": "我回来了。", "eyeline": "to_camera", "intro": True}
    assert cine.infer_eyeline(intro) == "to_camera"
    solo = {"shot_scale": "closeup", "focus": "shen", "eyeline": "to_camera"}
    assert cine.infer_eyeline(solo) == "to_camera"
    solo_line = {"shot_scale": "closeup", "speaker": "shen", "line": "这一局我赢了。", "eyeline": "to_camera"}
    assert cine.infer_eyeline(solo_line) == "to_camera"
    # 有对手在场但本拍无台词的单人反应特写，也允许直视
    scene = _scene([{"scale": "closeup", "focus": "lu", "eyeline": "to_camera", "camera": "85mm close-up"}])
    assert cine.enforce_camera_choreography([scene])[0]["beats"][0]["eyeline"] == "to_camera"
    assert "deliberate direct eye contact into the camera lens" in cine.build_multishot_scene_prompt(scene)
    # 登场亮相的过肩/双人镜仍要看向对手
    assert cine.infer_eyeline({**intro, "shot_scale": "two_shot"}) == "each_other"


def test_first_frame_prompts_carry_three_quarter_orientation(tmp_path, monkeypatch) -> None:
    captured: list[str] = []

    def fake_gen(prompt, refs, settings, out, aspect="vertical"):
        captured.append(prompt)
        Path(out).write_bytes(b"x" * 20_000)
        return Path(out)

    monkeypatch.setattr(engines, "_generate_via_gemini_image", fake_gen)
    ref = tmp_path / "ref.jpg"
    ref.write_bytes(b"y" * 20_000)
    shot = {"shot_scale": "medium", "speaker": "shen", "cast": ["shen", "lu"], "line": "谁签的？", "action": "Shen leans in"}
    cine.generate_scene_first_frame([ref], tmp_path / "ff.png", shot=shot, scene_desc="boardroom")
    assert "three-quarter" in captured[-1] and "not looking into the lens" in captured[-1]
    assert "Opening-frame orientation" in captured[-1]
    still = cine.compile_shot_cinematography(shot, include_motion=False)
    assert "three-quarter toward screen-right" in still and "at slow speed" not in still
    # 登场亮相允许首帧正对镜头
    intro = {**shot, "eyeline": "to_camera", "intro": True}
    assert cine.first_frame_orientation_clause(intro) == cine.FIRST_FRAME_ORIENTATION["to_camera"]
    # 无脸插入镜不加朝向
    assert cine.first_frame_orientation_clause({"shot_scale": "extreme_closeup", "no_face": True}) == ""
    # 演播台首帧生图提示词（compose_studio_prompt）同样带朝向
    studio = engines.compose_studio_prompt("", {"prompt": "Shen asks", "cast": ["沈", "陆"], "dialogue": "沈：谁签的？"})
    assert "three-quarter" in studio and "not looking into the lens" in studio
    # 转面参考照要求看向画外
    src = tmp_path / "portrait.jpg"
    src.write_bytes(b"z" * 20_000)
    import filmkit.pipeline.vlm_qc as vlm_qc

    monkeypatch.setattr(vlm_qc, "_compute_arcface_via_local_facefusion", lambda *a, **k: None)
    cine.generate_character_angle_ref(src, tmp_path / "angle.jpg", character_desc="young woman")
    assert "looking off-frame" in captured[-1]
