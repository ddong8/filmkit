"""剪辑、声音和成片保护的离线回归。仅调用本地 FFmpeg，不调用模型。"""
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException
import pytest
import yaml

from filmkit import video as vid
from filmkit.pipeline import audio_post
from filmkit.pipeline.assemble import assemble
from filmkit.pipeline.render_cache import copy_verified, file_digest
from filmkit.serve.routes_qc_storage import register_qc_storage_routes
from filmkit.serve.studio_store import StudioStore


def clip(path, seconds=4):
    ff = vid.find_ffmpeg(None)
    vid.run([ff, "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=480x320:r=24:d={seconds}",
             "-an", "-c:v", "libx264", "-preset", "ultrafast", str(path)])


def test_partial_keeps_master_and_subtitles(tmp_path):
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    work = tmp_path / "work"
    config = tmp_path / "episode.yaml"
    src = tmp_path / "source.mp4"
    clip(src)
    cfg = dict(title="review", engine="external", width=480, height=320, tts="none",
               audio_mode="native", room_tone="off", film_finish=False, neural_foley=False,
               transition="cut", trim_dead_air=False, upscale=False,
               shots=[{"clip": str(src), "subtitle": t} for t in ("早上好。", "进来吧。")])

    def render(*args):
        config.write_text(yaml.safe_dump(cfg), encoding="utf-8")
        subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "make_film.py"),
                        str(config), "--workdir", str(work), "--no-upscale", *args], check=True)

    render()
    master = work / "review_final.mp4"
    sidecars = [master, work / "review.srt", work / ".review.draft.json"]
    hashes = [file_digest(f) for f in sidecars]
    assert all(hashes) and vid.probe_duration(master, ff, fp) == pytest.approx(8, abs=.08)
    cfg["shots"][1]["start"] = .45
    render("--shots", "1")
    assert hashes == [file_digest(f) for f in sidecars]
    assert vid.probe_duration(work / "review_partial.mp4", ff, fp) == pytest.approx(4, abs=.08)
    assert "进来吧" not in (work / "review_partial.srt").read_text(encoding="utf-8")
    copy_verified(src, master)
    previous, = (work / ".versions").iterdir()
    assert file_digest(previous) == hashes[0]


def test_only_rewritten_lines_expire_in_old_voice_cache(tmp_path, monkeypatch):
    from filmkit.pipeline import render_cache as rc
    lines = [(1, "他是我外甥儿。", "", {}), (2, "她是我女儿。", "", {}), (3, "我不稀罕。", "", {})]
    new = rc._dialogue_keys({}, "omnivoice", lines, tmp_path / "test.yaml", rc.SourceDigests())
    monkeypatch.setattr(rc, "_legacy_rewrote_line", lambda *_: False)
    old = rc._dialogue_keys({}, "omnivoice", lines, tmp_path / "test.yaml", rc.SourceDigests())
    assert [a == b for a, b in zip(new, old)] == [False, True, False]


def test_repack_and_new_dub(tmp_path):
    from filmkit.pipeline import budget

    st = StudioStore(tmp_path / "studio.db")
    try:
        project = st.create_project("试镜", preset="chinese_viral_skit")
        ep = st.create_episode(project["id"], "第1集", engine="h3")
        eid = ep["id"]
        shot, = st.replace_episode_shots(eid, [{"duration": 4, "dialogue": "妈妈：进来吧。", "prompt": "close up"}])
        st.update_settings({"tts_engine": "omnivoice", "room_tone": "off"})
        st.update_shot(shot["id"], audio_gain=0, keyframes=[{"t": 0}, {"t": 1, "scale": 1.2}])
        cfg, _ = st.compile_episode_config(tmp_path, eid)
        assert cfg["shots"][0]["audio_gain"] == 0 and cfg["shots"][0]["keyframes"][-1]["scale"] == 1.2
        assert cfg["suppress_native_speech"] and cfg["redrive_dubbed_lips"] and cfg["native_volume"] == .35
        assert budget.needs_lips(cfg)
        cfg["shots"][0]["lip_sync"] = False
        assert not budget.needs_lips(cfg)
        assert not cfg.get("top_badge") and not cfg.get("outro_badge")
        clip(tmp_path / "silent.mp4")
        st.add_shot_candidate(shot["id"], path="silent.mp4", kind="clip", source="comfy_h3")
        slug = f"{project['slug']}_{ep['slug']}"
        master = tmp_path / "films" / slug / f"{slug}_final.mp4"
        master.parent.mkdir(parents=True)
        master.write_bytes(b"approved")
        router = APIRouter()
        register_qc_storage_routes(router, SimpleNamespace(root=tmp_path), st, lambda *_: None)
        repack = next(x.endpoint for x in router.routes if x.path.endswith("fast-repack"))
        for engine, reason in [("omnivoice", "独立配音"), ("native_h3", "原声")]:
            st.update_settings({"tts_engine": engine})
            with pytest.raises(HTTPException) as exc:
                repack(eid)
            assert exc.value.status_code == 409 and reason in exc.value.detail
            assert master.read_bytes() == b"approved"
    finally:
        st.close()


def test_midpoint_opacity_respects_all_keyframes(tmp_path):
    from filmkit.pipeline.keyframes import apply_keyframes

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    source = tmp_path / "source.mp4"
    clip(source, 2)
    out = apply_keyframes(ff, fp, source, tmp_path / "edited.mp4",
                          [{"t": 0}, {"t": .5, "opacity": .25}, {"t": 1}])
    # 用实际解码帧的平均亮度，避免缩成 1 像素时的重采样及色域变换。
    frames = subprocess.check_output([ff, "-v", "error", "-i", str(out),
                                      "-pix_fmt", "gray", "-f", "rawvideo", "-"])
    size = 480 * 320
    assert len(frames) == 48 * size
    first, middle, last = (sum(frames[i*size:(i+1)*size]) / size for i in (0, 24, 47))
    assert first > 100 and last > 100
    assert middle / first == pytest.approx(.25, abs=.035)


def test_mixed_transitions_keyframes_and_gain(tmp_path, monkeypatch):
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    clip(tmp_path / "src.mp4", 2)
    shots = [{"transition": "cut", "keyframes": [{"t": 0}, {"t": 1, "scale": 1.25}], "audio_gain": 0},
             {"transition": "dissolve", "audio_gain": 1.3}, {"transition": "flash"}]
    cfg = dict(title="edit", width=480, height=320, shots=shots, transition_duration=.25,
               scene_color_match=False, true_lcut_enabled=False, room_tone="off", film_finish=False)

    def audio(*args, **kwargs):
        assert kwargs["shot_gains"] == [0, 1.3, None]
        assert args[2][0] == "_kf_00.mp4" and (tmp_path / args[2][0]).is_file()
        assert kwargs["cut_overlaps"] == [0, .25, 0]

    real_finalize = vid.finalize

    def finalize(*args, **kwargs):
        assert kwargs["total"] == 5.75
        assert "st=3.750" in kwargs["transition_filter"] and "color=white" in kwargs["transition_filter"]
        return real_finalize(*args, **kwargs)

    monkeypatch.setattr(vid, "concat_audio", audio)
    monkeypatch.setattr(vid, "finalize", finalize)
    out = assemble(cfg, tmp_path, ff, fp, ["src.mp4"] * 3, [2.] * 3, [])
    assert vid.probe_duration(out, ff, fp) == pytest.approx(5.75, abs=.09)


def test_foley_uses_visual_starts_and_validated_content(tmp_path, monkeypatch):
    cmds = []
    monkeypatch.setattr(vid, "run", cmds.append)
    src, audio = tmp_path / "src.mp4", tmp_path / "sound.m4a"
    src.write_bytes(b"original")
    generated = []

    def generate(client, ff, video, text, dest, **kwargs):
        generated.append(text)
        dest.write_bytes(video.read_bytes())
        return dest

    monkeypatch.setattr(audio_post, "generate_neural_foley_clip", generate)

    def run():
        return audio_post.cached_foley_clip(None, "test", "ff", src, "door", audio,
                                            duration=2., seed=1, prefix="take")

    assert run() == run() == audio and len(generated) == 1
    src.write_bytes(b"retake")
    run()
    assert audio.read_bytes() == b"retake"
    audio.write_bytes(b"old")
    run()
    assert len(generated) == 3 and audio.read_bytes() == b"retake"
    audio_post.align_foley_clips("ff", [None, audio, None], [0., 1.75, 3.5], [1.75, 2., 2.], 5.5, tmp_path / "mix.wav")
    graph = cmds[0][cmds[0].index("-filter_complex") + 1]
    assert "adelay=84000S:all=1" in graph and "whole_dur=5.500000" in graph
