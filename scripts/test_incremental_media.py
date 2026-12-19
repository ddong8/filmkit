"""纯离线的逐句配音和单次渲染摘要回归。"""
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from filmkit.pipeline import dialogue
from filmkit.pipeline import render_cache as rc


def test_shared_input_hash_and_same_name_replacement(tmp_path):
    src = tmp_path / "cut.mp4"
    src.write_bytes(b"x" * 65536)
    cfg = {"shots": [{"clip": src.name, "start": i} for i in range(8)]}
    yaml_path = tmp_path / "config.yaml"
    sources = rc.SourceDigests()
    cache = rc.RenderCache(cfg, yaml_path, tmp_path, Path.is_file, False, sources=sources)
    with patch.object(rc, "file_digest", wraps=rc.file_digest) as digest:
        version = rc.story_version(cfg, yaml_path, sources=sources)
        keys = [cache.generation(n, s, [], None, None, None) for n, s in enumerate(cfg["shots"], 1)]
        assert len(set(keys)) == 8 and digest.call_count == 1
        old = src.stat()
        replacement = tmp_path / "new"
        replacement.write_bytes(b"y" * 65536)
        os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
        replacement.replace(src)
        assert cache.generation(1, cfg["shots"][0], [], None, None, None) != keys[0]
        assert rc.story_version(cfg, yaml_path, sources=sources) != version
        assert digest.call_count == 2
        src.unlink()
        assert sources(src) is None


def test_source_changed_during_read_not_cached(tmp_path):
    src = tmp_path / "moving"
    src.write_bytes(b"old")
    sources = rc.SourceDigests()
    before = rc.file_digest(src)

    def change(path):
        path.write_bytes(b"updated")
        return before

    with patch.object(rc, "file_digest", change), pytest.raises(OSError, match="素材已变化"):
        sources(src)
    assert sources(src) == rc.file_digest(src) != before


def test_line_reuse_with_real_dispatch_and_staged_writes(tmp_path):
    cfg = {"title": "test", "tts": "indextts", "tts_base_url": "https://fixture.invalid",
           "shots": [{"dialogue": f"甲：第{i}句"} for i in range(20)]}
    calls = []
    config = tmp_path / "movie.yaml"

    def synth(subset, stage):
        return dialogue.synth_dialogue_audio(cfg, stage, config, cfg["shots"], None, None, lines=subset)[1]

    def fake_http(cfg, lines, ddir, config_path=None):
        calls.append([text for _, text, _, _ in lines])
        paths = []
        for i, (_, text, _, _) in enumerate(lines):
            p = ddir / f"d{i:02d}.mp3"
            p.write_bytes(text.encode())
            if text == "服务异常":
                raise RuntimeError("合成异常")
            paths.append(p)
        return paths

    def run(required=False):
        lines, paths = rc.dialogue_tracks(tmp_path, cfg, config, required, synth_batch=synth)
        assert [p.read_text(encoding="utf-8") for p in paths] == [line[1] for line in lines]
        return paths

    with patch.object(dialogue, "_synth_http_tts", fake_http):
        original = run()
        assert len(calls.pop()) == 20
        unchanged = original[0].stat().st_mtime_ns
        cfg["tts_concurrency"] = 2
        run()
        assert not calls
        cfg["shots"][9]["dialogue"] = "甲：新句"
        with pytest.raises(SystemExit, match="已确认的对白"):
            run(required=True)
        assert not calls
        assert run() == original
        assert calls.pop() == ["新句"]
        assert original[0].stat().st_mtime_ns == unchanged
        cfg["shots"].reverse()
        run()
        assert not calls
        original[0].write_bytes(b"damaged")
        with pytest.raises(SystemExit, match="已确认的对白"):
            run(required=True)
        run()
        assert calls.pop() == ["第19句"]
        run(required=True)
        cfg["shots"][0]["dialogue"] = "甲：服务异常"
        with pytest.raises(RuntimeError, match="合成异常"):
            run()
        assert original[0].read_text(encoding="utf-8") == "第19句"
        cfg["shots"][0]["dialogue"] = "甲：第19句"
        run(required=True)
        assert not list(tmp_path.glob(".tts-*"))


@pytest.mark.parametrize("mode,field", [
    ("cosyvoice", "voices"), ("omnivoice", "voices"), ("indextts", "voice_refs"),
    ("openai_tts", "voices"), ("cosyvoice3", "voice_refs"),
])
def test_reference_change_only_revoices_affected_speaker(tmp_path, mode, field):
    config = tmp_path / "cfg.yaml"
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"before")
    cfg = {"title": "test", "tts": mode, field: {"乙": ref.name},
           "shots": [{"dialogue": ["甲：早上好", "乙：早上好"]}, {"dialogue": "甲：早上好"}]}
    calls = []

    def synth(lines, stage):
        calls.append([speaker for _, _, speaker, _ in lines])
        paths = []
        for i, (_, _, speaker, _) in enumerate(lines):
            path = stage / f"voice{i}.wav"
            path.write_bytes(ref.read_bytes() if speaker == "乙" else str(i).encode())
            paths.append(path)
        return paths

    def render():
        return rc.dialogue_tracks(tmp_path, cfg, config, False, synth_batch=synth)[1]

    version = rc.story_version(cfg, config)
    paths = render()
    assert calls == [["甲", "乙", "甲"]]
    ref.write_bytes(b"second")
    assert version != rc.story_version(cfg, config)
    assert render() == paths
    assert calls[-1] == ["乙"]
    assert [p.read_bytes() for p in paths] == [b"0", b"second", b"2"]
    cfg["voice_pitches"] = {"甲": "+2Hz"}
    render()
    assert calls[-1] == ["甲", "甲"]
    assert len(calls) == 3


def test_legacy_review_keeps_validated_dialogue(tmp_path):
    cfg = {"title": "review", "shots": [{"dialogue": "甲：你好"}]}
    lines = dialogue._collect_dialogue_lines(cfg["shots"])
    path = tmp_path / "line.wav"
    path.write_bytes(b"reviewed")
    rc.write_record(tmp_path / ".review.dialogue.json", {
        "input": rc.digest(("edge_tts", lines, [], None, None, None, {})),
        "files": [{"path": path.name, "sha256": rc.file_digest(path)}],
    })
    assert rc.dialogue_tracks(tmp_path, cfg, "", True) == (lines, [path])


@pytest.mark.parametrize("field, speaker", [("voice_refs", "甲"), ("voices", "_default")])
def test_legacy_reference_audio_must_have_a_matching_digest(tmp_path, field, speaker):
    ref = tmp_path / "timbre.wav"
    ref.write_bytes(b"reference")
    cfg = {"title": "old", "tts": "indextts", field: {speaker: ref.name}, "shots": [{"dialogue": "甲：你好"}]}
    config = tmp_path / "film.yaml"
    lines = dialogue._collect_dialogue_lines(cfg["shots"])
    path = tmp_path / "line.wav"
    path.write_bytes(b"reviewed")
    refs = [(speaker, rc.file_digest(ref))] if field == "voice_refs" else []
    rc.write_record(tmp_path / ".old.dialogue.json", {
        "input": rc.digest(("indextts", lines, refs, cfg.get("voices"), None, None, {})),
        "files": [{"path": path.name, "sha256": rc.file_digest(path)}],
    })
    if field == "voice_refs":
        assert rc.dialogue_tracks(tmp_path, cfg, config, True) == (lines, [path])
    ref.write_bytes(b"changed")
    with pytest.raises(SystemExit, match="已确认的对白"):
        rc.dialogue_tracks(tmp_path, cfg, config, True)


def test_cli_reuses_video_and_unchanged_voice(tmp_path, ff):
    """真实 FFmpeg 混音和出片自检。模拟 HTTP 语音服务只返回本地合成音调。"""
    import io
    import json
    import sys
    import yaml
    import make_film
    from filmkit import video

    clip = tmp_path / "plate.mp4"
    video.run([ff, "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=384x256:rate=24:duration=2",
               "-c:v", "libx264", str(clip)])
    tones = {}
    for text, hz in (("早上好", 440), ("再见", 660), ("明天见", 880)):
        audio = tmp_path / f"{hz}.mp3"
        video.run([ff, "-v", "error", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration=0.65", str(audio)])
        tones[text] = audio.read_bytes()

    requests = []

    def respond(req, timeout):
        assert req.full_url == "https://fixture.invalid/v1/audio/speech"
        text = json.loads(req.data)["input"]
        requests.append(text)
        return io.BytesIO(tones[text])

    cfg = {"title": "dub", "engine": "external", "width": 384, "height": 256,
           "tts": "openai_tts", "tts_base_url": "https://fixture.invalid", "tts_concurrency": 1,
           "shots": [{"clip": clip.name, "dialogue": "甲：早上好"}, {"clip": clip.name, "dialogue": "乙：再见"}]}
    config = tmp_path / "draft.yaml"
    work = tmp_path / "film"

    def render(*options):
        config.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
        args = ["make_film.py", str(config), "--workdir", str(work), *options]
        with patch.object(sys, "argv", args), patch("urllib.request.urlopen", respond):
            make_film.main()

    render("--no-upscale")
    assert requests == ["早上好", "再见"]
    cached = [work / "dialogue/d00.mp3", *sorted((work / "video").glob("*_gen.mp4"))]
    assert len(cached) == 3
    before = [path.stat().st_mtime_ns for path in cached]
    requests.clear()
    cfg["shots"][1]["dialogue"] = "乙：明天见"
    render("--no-upscale")
    assert requests == ["明天见"]
    assert (work / "dialogue/d01.mp3").read_bytes() == tones["明天见"]
    assert before == [path.stat().st_mtime_ns for path in cached]
    render("--confirm-story")
    assert rc.read_record(work / ".dub.approved.json")["film"] == rc.file_digest(work / "dub_final.mp4")


def test_narration_empty_speaker_key_invalidates_cache(tmp_path):
    """旁白（speaker=None）修改 voices[''] 或 voice_rates[''] 时必须使缓存键失效。"""
    cfg_path = tmp_path / "narr.yaml"
    lines = [(1, "这是一句旁白", None, {})]
    c1 = {
        "tts": "edge_tts",
        "voices": {"": "zh-CN-YunxiNeural"},
        "voice_rates": {"": "+0%"},
        "voice_pitches": {"": "+0Hz"},
        "shots": [{"dialogue": "这是一句旁白"}],
    }
    c2 = {**c1, "voices": {"": "zh-CN-XiaoxiaoNeural"}}
    c3 = {**c1, "voice_rates": {"": "+20%"}}
    k1 = rc._dialogue_keys(c1, "edge_tts", lines, cfg_path, rc.SourceDigests())
    k2 = rc._dialogue_keys(c2, "edge_tts", lines, cfg_path, rc.SourceDigests())
    k3 = rc._dialogue_keys(c3, "edge_tts", lines, cfg_path, rc.SourceDigests())
    assert k1 != k2 and k1 != k3 and k2 != k3

