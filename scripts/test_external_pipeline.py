#!/usr/bin/env python3
"""验证 Google Pro + filmkit 外部混合管线(无需 ComfyUI / 无需外网 API Key):
1) 验证 gen_storyboard.build_storyboard_config + render_flow_prompt_sheet
2) 用 ffmpeg 生成合成测试图片与测试视频片段
3) 跑通 make_film.py --check 与端到端成片渲染(含静态图 Ken Burns 运镜 + 外部 clip + 字幕 + 转场)
4) 跑通 make_film.py verify 成片质量自检
"""
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from scripts.gen_storyboard import build_storyboard_config, render_flow_prompt_sheet


def test_storyboard_builder():
    spec = {
        "style": "anime style, dramatic lighting",
        "voices": {"林墨": "zh-CN-YunjianNeural"},
        "shots": [
            {"hero": False, "duration": 3.0, "motion": "zoom_in", "cast": ["林墨"],
             "dialogue": "林墨: 这座古墓不对劲。", "prompt": "Wide shot of an ancient gate"},
            {"hero": True, "duration": 2.5, "cast": ["林墨"],
             "subtitle": "剑气破阵!", "prompt": "Dynamic sword slash breaking stone seal"},
        ],
    }
    cfg = build_storyboard_config(spec, title="ep_test", engine="external", aspect="vertical")
    assert cfg["engine"] == "external"
    assert cfg["upscale"] is False
    assert (cfg["width"], cfg["height"]) == (1080, 1920)
    assert cfg["shots"][0]["image"].endswith("_shot01_panel.png")
    assert cfg["shots"][0]["motion"] == "zoom_in"
    assert cfg["shots"][1]["clip"].endswith("_shot02_veo.mp4")
    sheet = render_flow_prompt_sheet(cfg)
    assert "Veo 3.1" in sheet and "Nano Banana" in sheet
    print("[PASS] test_storyboard_builder")


def test_external_e2e_render():
    import yaml
    ffmpeg = vid.find_ffmpeg(None)
    ffprobe = vid.find_ffprobe(ffmpeg)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        img1 = tmp_dir / "panel1.png"
        img2 = tmp_dir / "panel2.png"
        clip3 = tmp_dir / "veo_clip.mp4"

        # 生成两张高饱和彩色渐变测试图(避免触发 blackdetect / freezedetect)
        vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24",
                 "-frames:v", "1", str(img1)])
        vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "smptebars=size=720x1280:rate=24",
                 "-frames:v", "1", str(img2)])
        # 生成一段带原生音频的 2.5 秒测试视频(结尾淡出避免误触发人声硬切告警),模拟 Veo 3.1 导出片段
        vid.run([ffmpeg, "-y",
                 "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=24:duration=2.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:duration=2.5",
                 "-af", "volume=0.2,afade=t=out:st=1.9:d=0.6",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(clip3)])

        cfg_path = tmp_dir / "ep_e2e.yaml"
        workdir = tmp_dir / "out"
        cfg = {
            "title": "ep_e2e",
            "engine": "external",
            "width": 540,
            "height": 960,
            "fps": 24,
            "upscale": False,
            "transition": "fade",
            "transition_duration": 0.3,
            "audio_mode": "mix",
            "shots": [
                {"image": str(img1), "duration": 2.5, "motion": "zoom_in", "subtitle": "第一镜: 静态分镜运镜"},
                {"image": str(img2), "duration": 2.5, "motion": "pan_right", "subtitle": "第二镜: 横移运镜"},
                {"clip": str(clip3), "subtitle": "第三镜: Veo 外部片段接入"},
            ],
        }
        cfg_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")

        for cmd in (
            [sys.executable, str(ROOT / "make_film.py"), str(cfg_path), "--check"],
            [sys.executable, str(ROOT / "make_film.py"), str(cfg_path), "--workdir", str(workdir)],
        ):
            proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8")
            if proc.returncode != 0:
                print(proc.stdout)
                print(proc.stderr)
                raise AssertionError(f"命令失败 ({proc.returncode}): {' '.join(cmd)}")

        final_mp4 = workdir / "ep_e2e_final.mp4"
        assert final_mp4.is_file(), "未生成成片 ep_e2e_final.mp4"
        dur = vid.probe_duration(final_mp4, ffmpeg, ffprobe)
        assert 7.0 <= dur <= 8.0, f"预期总时长约 7.5s,实际 {dur:.2f}s"

        vproc = subprocess.run(
            [sys.executable, str(ROOT / "make_film.py"), "verify", str(final_mp4)],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        )
        assert vproc.returncode == 0, f"verify 失败:\n{vproc.stdout}\n{vproc.stderr}"
        assert "[warn]" not in vproc.stdout, f"触发意外告警:\n{vproc.stdout}"
        print(f"[PASS] test_external_e2e_render (dur={dur:.2f}s)")


if __name__ == "__main__":
    test_storyboard_builder()
    test_external_e2e_render()
    print("ALL EXTERNAL PIPELINE TESTS PASSED")
