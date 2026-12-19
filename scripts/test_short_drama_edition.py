"""AI 短剧量产版端到端回归测试:
1) 真人写实短剧预设与防画风覆盖
2) 多机位/景别/正反打/口型标记 AI 拆镜
3) 后台并发批量生图 (batch-generate) & 进度轮询 (batch-status)
4) 相邻镜头尾帧提取衔接 (use-prev-last-frame, 真实 FFmpeg 抽帧)
5) 后台批量转动态 (batch-animate) + 自动首尾帧串联
6) 单镜一键对口型 (shots/{sid}/lipsync)
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve import engines
from filmkit.serve.server import FilmServer


def _req(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def main():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        import threading
        srv = FilmServer(work, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.4)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            # 1) Presets & Live-Action Drama Project Creation
            presets = _req(base, "GET", "/api/studio/presets")["presets"]
            assert "live_action_drama" in presets
            created = _req(base, "POST", "/api/studio/projects", {
                "name": "豪门暗局",
                "preset": "live_action_drama",
                "aspect": "vertical",
            })
            proj = created["project"]
            ep = created["default_episode"]
            assert proj["preset"] == "live_action_drama"
            assert "Chinese S+" in proj["style"] or "85mm" in proj["style"]
            assert ep["subtitle_preset"] == "cinema_sub"
            print("[PASS] live-action short drama preset & auto style")

            # 2) Multi-camera AI breakdown (shot/reverse-shot + preserves live-action style)
            fake_spec = {
                "style": "anime style that must NOT overwrite live-action style",
                "voices": {"林晚": "Despina", "沈砚": "Orus"},
                "shots": [
                    {
                        "prompt": "rainy penthouse living room, tense confrontation",
                        "dialogue": "林晚: 你早就知道这份遗嘱是假的？",
                        "cast": ["林晚", "沈砚"],
                        "shot_scale": "wide",
                        "camera_angle": "eye_level",
                        "lip_sync": False,
                        "link_prev": False,
                        "acting": "in a sharp cold voice",
                    },
                    {
                        "prompt": "woman glaring across glass table",
                        "dialogue": "林晚: 回答我！",
                        "cast": ["林晚"],
                        "shot_scale": "ots",
                        "camera_angle": "low_angle",
                        "lip_sync": True,
                        "link_prev": True,
                        "acting": "in an angry trembling voice",
                    },
                    {
                        "prompt": "man smirking slowly in shadows",
                        "dialogue": "沈砚: 你以为，是谁把你请回来的？",
                        "cast": ["沈砚"],
                        "shot_scale": "closeup",
                        "camera_angle": "dutch",
                        "lip_sync": True,
                        "link_prev": True,
                        "acting": "in a calm chilling whisper",
                    },
                ],
            }
            with patch.object(engines, "run_ai_breakdown", return_value=("mock-director", fake_spec)):
                bd = _req(base, "POST", f"/api/studio/episodes/{ep['id']}/ai-breakdown", {
                    "story_text": "豪门遗嘱反转冲突测试剧本",
                    "shots": 3,
                })
            assert "Chinese S+" in bd["project"]["style"] or "85mm" in bd["project"]["style"]  # style preserved!
            shots = bd["shots"]
            assert len(shots) == 3
            assert shots[0]["shot_scale"] == "wide"
            assert shots[1]["shot_scale"] == "ots" and shots[1]["lip_sync"] is True and shots[1]["link_prev"] is True
            assert shots[2]["camera_angle"] == "dutch" and shots[2]["acting"] == "in a calm chilling whisper"
            print("[PASS] multi-camera short drama breakdown & style lock")

            # Helper to generate real tiny valid PNG/MP4 fixtures via ffmpeg
            def _fake_gen_img(prompt, aspect, ref_paths, st, out_path: Path):
                out_path.parent.mkdir(parents=True, exist_ok=True)
                vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=360x640:d=0.1", "-frames:v", "1", str(out_path)])
                return out_path, "mock_img:pro"

            def _fake_anim(img_path, prompt, aspect, dur, st, out_path: Path, **kw):
                out_path.parent.mkdir(parents=True, exist_ok=True)
                vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x334155:s=360x640:r=24:d=1.0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)])
                return out_path, "mock_i2v:kling"

            def _fake_lipsync(media_path, audio_path, aspect, st, out_path: Path, **kw):
                out_path.parent.mkdir(parents=True, exist_ok=True)
                vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x0f172a:s=360x640:r=24:d=1.0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(out_path)])
                return out_path, "comfy_infinitetalk:v2v"

            async def _fake_tts(text, voice, out_path: Path, **kw):
                out_path.parent.mkdir(parents=True, exist_ok=True)
                vid.run([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.8", "-c:a", "libmp3lame", str(out_path)])
                return out_path, "gemini_tts:mock"

            # 3) Concurrent background batch-generate
            with patch.object(engines, "generate_image_asset", side_effect=_fake_gen_img):
                _req(base, "POST", f"/api/studio/episodes/{ep['id']}/batch-generate", {"force": False, "max_workers": 3})
                for _ in range(50):
                    st_b = _req(base, "GET", f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                    if not st_b["running"]:
                        break
                    time.sleep(0.1)
                assert st_b["succeeded"] == 3 and st_b["failed"] == 0
            print("[PASS] concurrent background batch-generate (3/3)")

            # 4) Background batch-animate with frame chaining
            with patch.object(engines, "animate_shot_i2v", side_effect=_fake_anim):
                _req(base, "POST", f"/api/studio/episodes/{ep['id']}/batch-animate", {"force": False, "chain_frames": True})
                for _ in range(80):
                    st_b = _req(base, "GET", f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                    if not st_b["running"]:
                        break
                    time.sleep(0.1)
                assert st_b["succeeded"] == 3 and st_b["failed"] == 0
            ep_after = _req(base, "GET", f"/api/studio/episodes/{ep['id']}")
            assert all(s["active_candidate"]["kind"] == "clip" for s in ep_after["shots"])
            # Shot 2 should have a prev_last_frame candidate extracted from Shot 1's clip!
            assert any(c["source"] == "prev_last_frame" for c in ep_after["shots"][1]["candidates"])
            print("[PASS] batch-animate + automatic last-frame chaining")

            # 5) Explicit use-prev-last-frame endpoint on shot 3
            res_link = _req(base, "POST", f"/api/studio/shots/{shots[2]['id']}/use-prev-last-frame", {})
            assert res_link["shot"]["active_candidate"]["source"] == "prev_last_frame"
            print("[PASS] explicit use-prev-last-frame extraction")

            # 6) Single-shot lipsync endpoint on shot 2
            with patch.object(engines, "synth_preview_tts", side_effect=_fake_tts), \
                 patch.object(engines, "lipsync_shot_video", side_effect=_fake_lipsync):
                res_lip = _req(base, "POST", f"/api/studio/shots/{shots[1]['id']}/lipsync", {})
            assert res_lip["source"] == "comfy_infinitetalk:v2v"
            assert res_lip["shot"]["active_candidate"]["kind"] == "clip"
            print("[PASS] single-shot InfiniteTalk lipsync endpoint")

            print("ALL SHORT DRAMA EDITION TESTS PASSED!")
        finally:
            srv.stop()


def test_suite():
    main()


if __name__ == "__main__":
    main()
