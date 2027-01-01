"""演播台改稿、时间线与预演回归。仅使用隔离数据库、模拟服务与无声色卡。"""
import asyncio
import subprocess
import wave
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi import HTTPException, Request

from filmkit import script_review, video, writers_room
from filmkit.serve import engines
from filmkit.serve.routes_script_review import ScriptReviseReq, build_zero_gpu_animatic
from filmkit.serve.routes_timeline import TimelineApplyReq
from filmkit.serve.studio_api import create_studio_router
from filmkit.serve.studio_schemas import BreakdownReq, ExportScriptReq, WritersRoomReq
from scripts.test_studio_handoff import _report, episode  # noqa: F401


def _endpoint(root, studio, name):
    router = create_studio_router(SimpleNamespace(root=root), studio, lambda: None)
    return next(r.endpoint for r in router.routes if r.path.endswith("/" + name))


@pytest.mark.parametrize("subtitle,expected", [
    ("沈：等等。", "陆：走吧。"), ("等等。", "走吧。"), ("特制字幕", "特制字幕"),
])
def test_dialogue_sync_and_preview_invalidation(episode, subtitle, expected):
    store, eid, _ = episode
    sid = store.add_shot(eid, dialogue="沈：等等。", subtitle=subtitle)["id"]
    store.update_shot(sid, tts_preview_path="old.mp3")
    assert store.update_shot(sid, dialogue="沈：等等。")["tts_preview_path"] == "old.mp3"
    updated = store.update_shot(sid, dialogue="陆：走吧。")
    assert updated["subtitle"] == expected and updated["tts_preview_path"] == ""
    cleared = store.update_shot(sid, dialogue="")
    assert cleared["subtitle"] == ("特制字幕" if subtitle == "特制字幕" else "")
    assert store.update_shot(sid, dialogue="新台词", subtitle="手工字幕")["subtitle"] == "手工字幕"


def test_only_fully_selected_clips_can_be_reviewed_for_upscale(episode, tmp_path):
    store, eid, _ = episode
    store.update_settings({"upscale_enabled": True})
    assert not store.confirm_episode_story(eid)["media_confirmed"]
    a, b = store.replace_episode_shots(eid, [{"prompt": "Enter."}, {"prompt": "Wait."}])
    pid = store.get_episode(eid)["project_id"]
    (tmp_path / "clip.mp4").write_bytes(b"clip")
    (tmp_path / "still.png").write_bytes(b"image")
    store.add_shot_candidate(a["id"], path="clip.mp4", kind="clip", source="upload")
    with pytest.raises(HTTPException) as incomplete:
        _endpoint(tmp_path, store, "confirm-and-upscale")(eid)
    assert incomplete.value.status_code == 400 and not store.get_episode(eid)["story_confirmed"]
    for kind in (None, "image", "video"):
        if kind:
            store.add_shot_candidate(b["id"], path="still.png" if kind == "image" else "clip.mp4",
                                     kind=kind, source="upload")
        allowed = kind == "video"
        assert store.confirm_episode_story(eid)["media_confirmed"] is allowed
        assert store.list_episodes(pid)[0]["media_confirmed"] is allowed
        assert store.compile_episode_config(tmp_path, eid)[0]["upscale"] is allowed
    version = store.preview_version((s, s["active_candidate"]) for s in store.list_shots(eid))
    assert not store.update_episode(eid, story_text="新梗概")["story_confirmed"]
    with pytest.raises(ValueError):
        store.confirm_episode_story(eid, expected_version=version)
    store.update_shot(b["id"], active_candidate_id="missing")
    assert not store.confirm_episode_story(eid)["media_confirmed"]


def test_preview_apply_and_restore_preserve_editor_state(episode, monkeypatch):
    store, eid, routes = episode
    a, b = store.replace_episode_shots(eid, [
        {"dialogue": "沈：停。", "subtitle": "停。", "prop_state": "杯子", "duration": 10},
        {"prompt": "Listener.", "prop_state": "手表"},
    ])
    for name in ("one.mp4", "two.mp4"):
        store.add_shot_candidate(a["id"], path=name, kind="clip", source="upload")
    original = store.update_shot(a["id"], trim_start=0.3, trim_end=0.6, audio_gain=0.0,
                                 tts_preview_path="old.mp3", driving_video_path="driving.mp4",
                                 keyframes=[{"t": 0.0, "scale": 1.1}, {"t": 1.0, "scale": 1.3}])
    model = Mock(return_value={"shots": [
        {"shot_id": "", "prompt": "插镜"}, {"shot_id": b["id"], "prompt": "抬头。"},
        {"shot_id": a["id"], "dialogue": "沈：走。"},
    ]})
    monkeypatch.setattr(script_review, "_invoke_llm_json", model)
    preview = routes["revise"](eid, ScriptReviseReq(instruction="插镜", dry_run=True))
    diffs = preview["diff"]["shot_diffs"]
    assert diffs[0]["change"] == "added" and diffs[0]["after"]["prompt"] == "插镜"
    assert diffs[-1]["fields"]["dialogue"] == {"before": "沈：停。", "after": "沈：走。"}
    assert not {"shot_scale", "camera_angle"} & diffs[-1]["fields"].keys()
    assert not store.list_script_revisions(eid)
    request = ScriptReviseReq(instruction="插镜", preview_token=preview["preview_token"])
    applied = routes["revise"](eid, request)
    assert model.call_count == 1
    inserted, listener, speaker = applied["shots"]
    assert not inserted.get("prop_state") and not inserted["active_candidate"]
    assert listener["prop_state"] == "手表" and listener["id"] == b["id"]
    assert speaker["prop_state"] == "杯子" and speaker["duration"] == 10.0
    assert speaker["subtitle"] == "走。" and speaker["tts_preview_path"] == ""
    with pytest.raises(HTTPException) as replay:
        routes["revise"](eid, request)
    assert replay.value.status_code == 409
    restored = routes["{rev_id}"](eid, applied["revision"]["id"])["shots"][0]
    for key in ("id", "candidates", "active_candidate_id", "trim_start", "trim_end", "keyframes",
                "audio_gain", "driving_video_path", "tts_preview_path", "prop_state"):
        assert restored[key] == original[key]


def test_stale_preview_cannot_erase_manual_edits(episode):
    store, eid, routes = episode
    sid = store.add_shot(eid, dialogue="旧台词")["id"]
    preview = routes["revise"](eid, ScriptReviseReq(use_llm=False, dry_run=True))
    store.update_shot(sid, dialogue="新台词")
    with pytest.raises(HTTPException) as exc:
        routes["revise"](eid, ScriptReviseReq(use_llm=False, preview_token=preview["preview_token"]))
    assert exc.value.status_code == 409
    assert store.get_shot(sid)["dialogue"] == "新台词" and not store.list_script_revisions(eid)


def test_timeline_rolls_back_late_failure(episode, tmp_path):
    store, eid, _ = episode
    a, b = store.replace_episode_shots(eid, [{"subtitle": "原稿"}, {}])
    apply = _endpoint(tmp_path, store, "timeline/apply")
    changes = [{"shot_id": a["id"], "subtitle": "新稿"}, {"shot_id": b["id"], "audio_gain": 0.0}]
    store.confirm_episode_story(eid)
    before = store.get_episode(eid)
    with pytest.raises(HTTPException):
        apply(eid, TimelineApplyReq(bpm=85, clips=changes + [{"shot_id": "missing"}]))
    request = TimelineApplyReq(bpm=85, clips=changes, shot_order=[b["id"], a["id"]])
    with patch.object(store, "reorder_shots", side_effect=ValueError("模拟保存异常")), pytest.raises(ValueError):
        apply(eid, request)
    assert store.get_episode(eid) == before and store.list_shots(eid) == [a, b]
    result = apply(eid, request)
    assert result["episode"]["bpm"] == 85 and not result["episode"]["story_confirmed"]
    assert result["shots"][0]["audio_gain"] == 0 and result["shots"][1]["subtitle"] == "新稿"


def test_rewriting_uses_only_previous_episodes(episode, tmp_path, monkeypatch):
    store, first, routes = episode
    pid = store.get_episode(first)["project_id"]
    second, third = [store.create_episode(pid, title)["id"] for title in ("第二集", "第三集")]
    for eid, line in ((first, "开门"), (second, "敲门"), (third, "未来秘密")):
        store.add_shot(eid, dialogue=line, prompt=line)
    store.update_story_ledger(pid, {"episode_log": ["ep01: 开门", "ep03: 未来秘密"]})
    store.update_lorebook(pid, [{"episode_num": 3, "title": "未来秘密", "content": "未来秘密"}])
    report = _report("敲门")
    report["director_spec"]["shots"] = [{"prompt": "敲门", "duration": 10}]
    model = Mock(return_value=report)
    monkeypatch.setattr(writers_room, "run_writers_room", model)
    request = Request({"type": "http", "state": {"user": {"id": "director", "role": "editor"}}})
    routes["writers-room"](request, second, WritersRoomReq(story_text="敲门", apply_to_episode=False))
    ai = _endpoint(tmp_path, store, "ai-breakdown")
    result = ai(request, second, BreakdownReq(story_text="敲门", use_writers_room=True))
    assert result["shots"][0]["duration"] == 10
    assert routes["export-script"](second, ExportScriptReq())["episode_num"] == 2
    for call in model.call_args_list:
        assert call.kwargs["episode_num"] == 2 and call.kwargs["prev_fingerprint"]
        assert "未来秘密" not in str(call.kwargs)
    assert "未来秘密" in str(store.get_story_ledger(pid))


def test_trimmed_tail_and_animatic(episode, tmp_path):
    store, eid, _ = episode
    ff = video.find_ffmpeg(None)
    src = tmp_path / "source.mp4"
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x480:r=24:d=2",
                    "-f", "lavfi", "-i", "color=red:s=320x480:r=24:d=1",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0", "-c:v", "libx264", str(src)], check=True)
    a, b = store.replace_episode_shots(eid, [{"duration": 2, "dialogue": "沈：停。", "acting": "轻声"}, {}])
    store.add_shot_candidate(a["id"], path=src.name, kind="clip", source="upload")
    first = store.update_shot(a["id"], trim_end=1.0)
    use_prev = _endpoint(tmp_path, store, "use-prev-last-frame")
    linked = tmp_path / use_prev(b["id"])["shot"]["active_candidate"]["path"].lstrip("/")
    rgb = subprocess.check_output([ff, "-v", "error", "-i", str(linked), "-vf", "scale=1:1",
                                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    assert rgb[2] > 200 and rgb[0] < 20

    async def fake_tts(text, voice, path, **kwargs):
        with wave.open(str(path), "wb") as fixture:
            fixture.setparams((1, 2, 16000, 0, "NONE", ""))
            fixture.writeframes(bytes(16000))
        return path, "fixture"

    def render():
        return asyncio.run(build_zero_gpu_animatic(tmp_path, store, store.get_episode(eid), [first]))
    with patch.object(engines, "synth_preview_tts", autospec=True, side_effect=fake_tts) as synth:
        result = render()
        assert synth.call_args.kwargs["emotion"] == "轻声"
        assert result["tts_synthesized"] == 1 and result["duration_sec"] >= 1.95
    with patch.object(engines, "synth_preview_tts", side_effect=RuntimeError("模拟合成不可用")):
        result = render()
        assert result["tts_synthesized"] == 0 and "第 1 镜配音不可用" in str(result["warnings"])
