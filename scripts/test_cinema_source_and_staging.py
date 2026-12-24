"""离线核对实际导出的 H3 脚本、审片来源、声纹与反应节奏。"""
import ast
import os
import shutil
from pathlib import Path
from unittest.mock import Mock

import pytest

from filmkit import cinematography as cine, production as prod, writers_room as wr
from filmkit.lorebook import export_h3_production_script
from filmkit.pipeline import direction
from filmkit.pipeline.render_cache import RenderCache, file_digest, read_record, write_record
from filmkit.pipeline.voice_source import bind_studio_voice, studio_voice


def _export(root, scenes, chars, *, episode=1, template=None):
    path = root / "scripts" / "productions" / f"render_drama_ep{episode:02d}_h3.py"
    code, _ = export_h3_production_script(
        {"director_spec": {"h3_scenes": scenes}}, project_slug="drama", project_name="剧",
        episode_num=episode, characters=chars, out_path=path, template_script_path=template,
        shot_granularity="focused_shots",
    )
    assert str(root) not in code
    return prod.load_spec(path)


def test_export_separates_aliases_and_preserves_portable_uploads(tmp_path):
    chars = [
        {"name": "冯破", "reference_path": "/assets/drama/characters/a.png", "voice_ref_path": "assets/drama/voices/a.wav"},
        {"name": "冯彪", "reference_path": "assets/drama/characters/b.webp", "voice_ref_path": "assets/drama/voices/b.m4a"},
    ]
    scenes = [{"cast": ["冯破", "冯彪"], "beats": [
        {"speaker": "冯破", "line": "收据呢？", "scale": "two_shot"}, {"speaker": "冯彪", "line": "给你。"},
    ]}]
    spec, script = _export(tmp_path, scenes, chars)
    a, b = spec.shots[0]["refs"]
    assert a != b and spec.shots[1]["refs"] == [b]
    assert spec.shots[0]["beats"][0]["listener"] == b and spec.shots[0]["beats"][0]["reaction"]
    for key, char in zip((a, b), chars):
        assert spec.ref_files[key] == tmp_path / char["reference_path"].lstrip("/")
        assert spec.initial_anchors[key] == tmp_path / char["voice_ref_path"]
    sequel, _ = _export(tmp_path, scenes, chars[::-1], episode=2, template=script.__file__)
    assert sequel.ref_files == spec.ref_files and sequel.initial_anchors == spec.initial_anchors
    with pytest.raises(ValueError, match="assets"):
        _export(tmp_path, scenes, [{**chars[0], "reference_path": "assets/../../private.jpg"}])


def test_prop_continuity_by_identity_until_explicit_break(tmp_path):
    scenes = [{"cast": ["甲"], "continuity_id": "hall", "beats": [beat]} for beat in [
        {"focus": "甲", "prop_refs": ["bag"], "prop_state": "米色链条包在甲手中"},
        {"focus": "甲", "prop_refs": ["paper"], "prop_state": "合同摊开"},
        {"focus": "甲", "prop_refs": ["bag"], "prop_state": "甲放下包"},
        {"focus": "甲", "prop_refs": ["bag"], "break_continuity": True},
    ]]
    spec, _ = _export(tmp_path, scenes, [{"name": "甲"}])
    assert "previous_prop_state" not in spec.shots[1]
    assert spec.shots[2]["previous_prop_state"] == "米色链条包在甲手中"
    assert "米色链条包" in spec.h3_prompt(spec.shots[2], has_voice_anchor=False)
    assert "previous_prop_state" not in spec.shots[3]


@pytest.mark.parametrize("binding", ["meta", "cache", "both", "corrupt"])
def test_replaced_raw_never_passes_master_or_face_only_rescore(tmp_path, monkeypatch, binding):
    spec = prod.FilmSpec(slug="film", title="片", shots=[{"idx": 1}], ref_files={}, h3_prompt=Mock(), film_dir=tmp_path)
    spec.raw_dir.mkdir()
    clip = spec.raw_dir / "shot_01_raw.mp4"
    mf = spec.raw_dir / "shot_01_meta.json"
    clip.write_bytes(b"take1")
    approved = {"shot": 1, "qc_failed": False, "asr": {"passed": True}}
    write_record(mf, approved)
    assert prod.collect_failed(spec)[0]["review_pending"]  # 无任何指纹的旧结论不可自动放行
    if binding in ("meta", "both"):
        approved["raw_digest"] = file_digest(clip)
        write_record(mf, approved)
    if binding in ("cache", "both", "corrupt"):
        write_record(RenderCache.record(clip), {"output": file_digest(clip)})
    assert not prod.collect_failed(spec)
    clip.write_bytes(b"take2")
    if binding == "both":
        write_record(RenderCache.record(clip), {"output": file_digest(clip)})
    if binding == "corrupt":
        RenderCache.record(clip).write_text("{")
    issue, = prod.collect_failed(spec)
    assert issue["raw_mismatch"] and issue["qc_failed"] and issue["review_pending"]
    assert not prod._anchor_source_ok(spec.shots[0], approved, clip)
    with pytest.raises(SystemExit, match="原片与质检记录不匹配"):
        prod.master(spec)
    monkeypatch.setattr(prod.vid, "find_ffmpeg", Mock(return_value="fake"))
    monkeypatch.setattr(prod.vid, "find_ffprobe", Mock(return_value="fake"))
    assert prod.rescore(spec)[0]["raw_mismatch"] and read_record(mf) == approved


def test_automatic_voice_requires_current_source_and_does_not_seed_own_episode(tmp_path, monkeypatch):
    current = tmp_path / "current" / "voice_anchors"
    old = tmp_path / "old"
    clip = old / "clips_raw" / "shot_01_raw.mp4"
    clip.parent.mkdir(parents=True)
    clip.write_bytes(b"original")
    write_record(clip.with_name("shot_01_meta.json"), {"shot": 1, "qc_failed": False, "asr": {"passed": True},
                                                      "raw_digest": file_digest(clip)})
    voice = old / "voice_anchors" / "lead_voice_anchor.wav"
    voice.parent.mkdir()
    voice.write_bytes(b"old" * 6000)
    assert not prod.initial_anchor_ok(current, "lead", voice)
    monkeypatch.setattr(prod.vid, "extract_voice_anchor", lambda ff, src, dest, **kw: dest.write_bytes(b"wav" * 6000))
    assert prod._voice_sample("", "", clip, voice)
    assert prod.initial_anchor_ok(current, "lead", voice)
    assert not prod.initial_anchor_ok(voice.parent, "lead", voice)
    clip.write_bytes(b"replaced")
    assert not prod.initial_anchor_ok(current, "lead", voice)
    assert prod.initial_anchor_ok(current, "lead", tmp_path / "assets" / "lead_voice_anchor.wav")


def test_studio_voice_rejects_wrong_character_self_reference_and_replaced_source(tmp_path):
    char = {"id": "a", "voice_ref_path": "assets/drama/voices/auto_a.wav"}
    wav = tmp_path / char["voice_ref_path"]
    wav.parent.mkdir(parents=True)
    wav.write_bytes(b"voice")
    clip = tmp_path / "source.mp4"
    clip.write_bytes(b"original")
    assert studio_voice(tmp_path, char) is None
    bind_studio_voice(tmp_path, wav, clip, char, {"id": "first"})
    assert studio_voice(tmp_path, char, shot_id="second") == wav
    assert studio_voice(tmp_path, char, shot_id="first") is None
    assert studio_voice(tmp_path, {**char, "id": "b"}) is None
    clip.write_bytes(b"replaced")
    assert studio_voice(tmp_path, char) is None


def test_long_exchange_and_time_colons_preserve_locked_lines():
    lines = ["今天下午三点前，把你亲手盖的那份协议拿出来。", "我明明昨天就已经把协议放在你桌上的文件夹里了。"]
    draft = {"scenes": [{"cast": ["沈", "陆"], "beats": [
        {"speaker": name, "line": line} for name, line in zip(("沈", "陆"), lines)
    ]}]}
    result = wr._draft_to_fallback_shots(draft, output_format="studio_shots")
    first, reaction, last = result["shots"]
    assert first["listener"] == "陆" and first["reaction"] in first["prompt"]
    assert reaction["reaction_cut"] and not reaction["dialogue"] and not reaction["lip_sync"]
    assert [first["subtitle"], last["subtitle"]] == lines
    assert result["direction_audit"]["silent_seconds"] > 0
    first["dialogue"] = "15:30 在办公室等我。"
    beat = wr.studio_shots_to_scenes([first], draft)[0]["beats"][0]
    assert beat["speaker"] == "沈" and beat["line"] == first["dialogue"]


def test_ep04_prompts_and_master_cut():
    path = Path(__file__).parent / "productions" / "render_day30_deed_reversal_ep04_h3.py"
    spec, _ = prod.load_spec(path)
    shots = {s["idx"]: s for s in spec.shots}
    prompts = {i: spec.h3_prompt(shots[i], has_voice_anchor=False) for i in (1, 14, 15, 16, 17)}
    assert "her smile breaks" in prompts[1]
    assert "her smile breaks" in prod.scene_qc_context(shots[1])
    assert "jaw slackens" in prompts[14] and "frozen in silence" not in prompts[14]
    assert shots[14]["reaction_cut"] and shots[14]["reaction_duration"] == 2.4
    assert not direction.protected_timing(shots[14])
    assert "empty-handed" in prompts[16]
    assert "chain shoulder bag" not in shots[16]["cast_desc"]["lin"]
    assert shots[6]["refs"] == shots[12]["refs"] == ["shen", "lin"]
    assert shots[9]["beats"][0]["listener"] == "lu"
    assert all(prod.vlm_qc.shot_events(shots[i]) for i in (1, 15, 16, 17))
    assert not cine.audit_dialogue_pacing(spec.shots)["rushed_beats"]
    assert len({shot["sound"] for shot in spec.shots}) >= 17
    for i in (15, 17):
        assert "light beige quilted leather handbag" in prompts[i] and "gold chain" in prompts[i]


def test_focused_shot_keeps_actor_names_and_reactions_in_studio(tmp_path):
    chars = [{"name": "沈", "ref_key": "shen"}, {"name": "陆", "ref_key": "lu"}]
    scenes = [{"cast": ["沈", "陆"], "beats": [{
        "scale": "two_shot", "speaker": "沈", "line": "你看。", "listener": "陆", "reaction": "陆的手停住。",
        "action": "沈放下合同。", "prop_state": "红印朝上", "camera": "Locked-off two-shot.",
    }]}]
    spec, _ = _export(tmp_path, scenes, chars)
    row, = prod._build_studio_shots_payload(spec)
    assert row["cast"] == ["沈", "陆"] and row["listener"] == "陆"
    assert row["dialogue"] == "沈：你看。" and row["subtitle"] == "你看。"
    assert row["reaction"] == "陆的手停住。" and row["prompt"] == "沈放下合同。"
    assert row["camera"] and row["prop_state"] == "红印朝上"


def test_ep04_fast_cli_builds_h3_inputs_without_changing_lines(tmp_path, monkeypatch):
    source = Path(__file__).parent / "productions" / "render_day30_deed_reversal_ep04_h3.py"
    path = tmp_path / "scripts" / "productions" / source.name
    path.parent.mkdir(parents=True)
    shutil.copy2(source, path)
    original = next(ast.literal_eval(item.value) for item in ast.parse(path.read_text(encoding="utf-8")).body
                    if isinstance(item, ast.AnnAssign) and item.target.id == "_RAW_SHOTS")
    built = []

    def check_inputs(spec, *, only):
        assert only == {1, 6, 9, 12, 14, 15, 16, 17} and os.getenv("FILMKIT_FAST_TURBO") == "1"
        models = {key: f"{key}.safetensors" for key in ("diffusion", "encoder", "video_vae", "audio_vae")}
        for before, shot in zip(original, spec.shots):
            assert before["idx"] == shot["idx"] and cine.scene_line_text(before) == shot["line"]
            assert (before["beats"][0].get("speaker") or "") == shot["speaker"]
            assert set(shot["refs"]) <= set(spec.ref_files)
            prompt = spec.h3_prompt(shot, has_voice_anchor=False)
            graph = prod.graphs.h3_reference_graph(
                {**prod.DEFAULT_H3_CFG, **prod.graphs.H3_TURBO_PRESET}, models, prompt, shot["seed"], shot["length"],
                [spec.ref_files[k].name for k in shot["refs"]], f"test_{shot['idx']}",
            )
            assert graph["5"]["inputs"]["prompt"] == prompt and graph["5"]["inputs"]["length"] == shot["length"]
            built.append(shot["idx"])

    monkeypatch.setenv("FILMKIT_FAST_TURBO", "0")
    monkeypatch.setattr(prod, "render", check_inputs)
    prod.main([str(path), "render", "--shots", "1,6,9,12,14,15,16,17", "--fast"])
    assert built == list(range(1, 21))
