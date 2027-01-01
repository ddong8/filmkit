"""演播台分镜、导演报告、H3 脚本和常规合成配置之间的离线回归。"""
import sqlite3
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import APIRouter, Request

from filmkit import graphs, writers_room
from filmkit.serve import engines, routes_script_review
from filmkit.serve.studio_schemas import ExportScriptReq, WritersRoomReq
from filmkit.serve.studio_store import StudioStore


@pytest.fixture
def episode(tmp_path):
    store = StudioStore(tmp_path / "studio.db")
    try:
        project = store.create_project("试片", slug="handoff", default_engine="h3", preset="live_action_drama")
        ep = store.create_episode(project["id"], "交锋", engine="h3")
        router = APIRouter()
        routes_script_review.register_script_review_routes(router, SimpleNamespace(root=tmp_path), store)
        endpoints = {r.path.rsplit("/", 1)[-1]: r.endpoint for r in router.routes}
        yield store, ep["id"], endpoints
    finally:
        store.close()


def _report(line):
    scene = {
        "idx": 1, "cast": ["沈", "陆"], "location": "会议室", "lighting": "side-lit amber",
        "beats": [
            {"speaker": "沈", "line": line, "listener": "陆", "scale": "two_shot",
             "camera": "Locked-off tripod shot", "action": "Hands over the contract.",
             "prop_state": "合同封面朝上", "must_show_events": ["递出合同"]},
            {"focus": "陆", "scale": "closeup", "line": "", "reaction_cut": True, "reaction_duration": 1.8},
        ],
    }
    return {
        "episode_title": "交锋", "logline": "", "hook_3s": "", "cliffhanger": "", "overall_score": 91,
        "scores": {}, "summary": "", "findings": [], "rounds": [], "models_used": {}, "elapsed_sec": 0.1,
        "literary_script": {"scenes": [scene]}, "director_spec": {"h3_scenes": [scene]},
        "updated_story_ledger": {"open_hooks": [{"id": "demo", "setup": line}]},
    }


def test_applied_shots_survive_preview_and_hand_edits(episode, tmp_path, monkeypatch):
    store, eid, api = episode
    run = Mock(side_effect=[_report("这枚章谁盖的？"), _report("这是未应用预览。")])
    monkeypatch.setattr(writers_room, "run_writers_room", run)
    apply = api["writers-room"]
    request = Request({"type": "http", "state": {"user": {"id": "director", "role": "editor"}}})
    result = apply(request, eid, WritersRoomReq(story_text="交锋", output_format="h3_scenes"))
    first, reaction = result["shots"]
    store.update_shot(first["id"], dialogue="沈：这份合同谁签的？")
    pid = store.get_episode(eid)["project_id"]
    old_ledger = store.get_story_ledger(pid)
    saved = store.get_episode(eid)["writers_room_report"]
    preview = apply(request, eid, WritersRoomReq(story_text="改稿", apply_to_episode=False))
    assert "未应用" in str(preview["writers_room"])
    assert store.get_episode(eid)["writers_room_report"] == saved
    assert store.get_story_ledger(pid) == old_ledger
    cfg, _ = store.compile_episode_config(tmp_path, eid)
    a, b = cfg["shots"]
    assert a["dialogue"] == "沈：这份合同谁签的？"
    assert a["audio_bridge"] == "lcut" and b["lip_sync"] is False
    assert a["scene_id"] == b["scene_id"] and b["reaction_duration"] == 1.8
    assert a["must_show_events"] == ["递出合同"] and a["prop_state"] == "合同封面朝上"
    export = api["export-script"]
    req = ExportScriptReq(shot_granularity="focused_shots")
    code = export(eid, req)["script_code"]
    assert "这份合同谁签的" in code and "这枚章谁盖的" not in code and "未应用预览" not in code
    # v6.3：有脸双人镜的锁机位在导出时改写成 H3 三要素有动机运镜
    assert "side-lit amber" in code and "递出合同" in code and "Locked-off tripod shot" not in code
    assert "with small amplitude at slow speed" in code
    store.reorder_shots(eid, [reaction["id"], first["id"]])
    reordered = export(eid, req)["script_code"]
    assert reordered.index("reaction_duration") < reordered.index("这份合同谁签的")
    store.update_shot(first["id"], dialogue="", prompt="Signs the receipt.")
    updated = export(eid, req)["script_code"]
    assert "这份合同谁签的" not in updated and "Signs the receipt." in updated


def test_existing_edit_overrides_legacy_report(episode):
    store, eid, api = episode
    store.update_episode(eid, writers_room_report=_report("旧台词。"))
    store.replace_episode_shots(eid, [{"dialogue": "沈：改过的台词。", "cast": ["沈"], "prompt": "She signs."}])
    code = api["export-script"](eid)["script_code"]
    assert "改过的台词" in code and "旧台词" not in code


def test_explicit_false_and_scene_survive_add_edit_and_compile(episode, tmp_path):
    store, eid, _ = episode
    shot = store.add_shot(eid, scene_id="signing", prompt="Reaction.", lip_sync=False,
                          reaction_cut=False, prop_state="印章在右手", break_continuity=True)
    store.update_shot(shot["id"], prop_state="印章在左手")
    cfg, _ = store.compile_episode_config(tmp_path, eid)
    only, = cfg["shots"]
    assert only["scene_id"] == "signing" and only["break_continuity"]
    assert only["lip_sync"] is False and only["reaction_cut"] is False and only["prop_state"] == "印章在左手"


def test_long_line_survives_compilation_and_uses_context_even_without_ref2va(episode, tmp_path):
    store, eid, _ = episode
    line = "沈：" + "甲" * 40
    frames = engines.estimate_h3_frame_length(4, line, scene_mode=True, allow_long=True)
    rows = [{"dialogue": line, "duration": round(frames / 24, 2), "prompt": "Test."}] * 2
    first, _ = store.replace_episode_shots(eid, rows)
    store.add_shot_candidate(first["id"], path="frames/first.png", kind="image", source="test")
    cfg, _ = store.compile_episode_config(tmp_path, eid)
    assert frames > 362 and cfg["shots"][0]["first_frame"]
    assert all(s["length"] == frames and s["context_windows"] for s in cfg["shots"])
    models = dict(diffusion="h3", encoder="enc", video_vae="v", audio_vae="a")
    graph = graphs.h3_graph(cfg, models, "Test.", 1, frames, "case", first_frame="first.png")
    assert graph["16w"]["class_type"] == "MiniMaxH3ContextWindows"
    assert graph["9"]["inputs"]["model"] == ["16w", 0]
    with pytest.raises(RuntimeError, match="MiniMaxH3ContextWindows"):
        graphs.require_h3_context_windows(SimpleNamespace(has_node=lambda _: False), frames)


def test_legacy_shot_migration_takes_one_readable_backup(tmp_path):
    db = tmp_path / "old.db"
    store = StudioStore(db)
    ep = store.create_episode(store.create_project("旧剧")["id"], "原片")
    shot = store.add_shot(ep["id"], dialogue="先别走。")
    store.close()
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE shots DROP COLUMN direction_json")
    conn.close()
    for _ in range(2):
        store = StudioStore(db)
        assert store.get_shot(shot["id"])["dialogue"] == "先别走。"
        store.close()
    backup, = (tmp_path / "backups").glob("*.before-shots_direction-*.bak")
    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert "direction_json" not in {r[1] for r in conn.execute("PRAGMA table_info(shots)")}
        assert conn.execute("SELECT dialogue FROM shots WHERE id=?", (shot["id"],)).fetchone()[0] == "先别走。"
    conn.close()


def test_visual_directions_preserve_eyeline_and_keep_soundscape_clean():
    from filmkit.cinematography import EYELINE_DIRECTIVES

    shot = {"prompt": "Sign the paper.", "eyeline": "to_camera", "prop_state": "红印朝上",
            "reaction": "对手收回手", "must_show_events": ["交接合同"]}
    prompt = engines.compose_studio_prompt("", shot)
    assert EYELINE_DIRECTIVES["to_camera"] in prompt and "对手收回手" in prompt
    sound = "overall_soundscape: pen taps\nnon_diegetic_music: none"
    shot["prompt"] = "integrated_multimodal_description: <d>[Chinese] 好。 </d>\n" + sound
    visual = engines.directed_action(shot)
    assert visual.endswith(sound) and "红印朝上" in visual and "交接合同" in visual
    assert visual.count("<d>") == 1 and "<d>[Chinese] 好。 </d>" in visual
