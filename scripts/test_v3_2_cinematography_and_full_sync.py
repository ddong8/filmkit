#!/usr/bin/env python3
"""v3.2.0 电影级多景别反站桩分镜引擎、跨集换装换大场景解耦与演播台全分镜同步回归测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine, production as prod, studio_sync, video as vid


def test_audit_catches_talking_head_and_passes_cinema() -> None:
    # 1) 反例：9 镜全部 85mm 平视站桩等长对白（复现旧模板）
    monotone = [
        {"idx": i, "speaker": "lead", "shot_scale": "medium", "camera_angle": "eye_level",
         "eyeline": "to_camera", "length": 141, "line": f"第{i}句台词"}
        for i in range(1, 10)
    ]
    res_bad = cine.audit_storyboard_diversity(monotone)
    assert res_bad["passed"] is False, res_bad
    assert res_bad["score"] <= 40, res_bad
    assert len(res_bad["issues"]) >= 4, res_bad

    # 2) 正例：电影多景别（wide + ots + closeup + extreme_closeup）、多机位角度、长短镜节奏与非正脸 180 度视线
    cinema_shots = [
        {"idx": 1, "speaker": "lu", "shot_scale": "wide", "camera_angle": "eye_level", "camera_move": "tracking",
         "eyeline": "off_right", "duration": 3.8, "location": "雨夜上海外滩车库入口", "outfit": "深黑羊绒长风衣", "line": "拦住她的车！"},
        {"idx": 2, "speaker": "lead", "shot_scale": "ots", "camera_angle": "over_shoulder", "camera_move": "handheld",
         "eyeline": "off_left", "duration": 4.8, "location": "迈巴赫后座车内", "outfit": "驼色风衣+真丝高领", "line": "陆总，雨夜截车可是违法的。"},
        {"idx": 3, "speaker": "", "shot_scale": "extreme_closeup", "camera_angle": "high_angle", "camera_move": "static",
         "eyeline": "at_prop", "duration": 2.4, "location": "迈巴赫后座车内", "outfit": "驼色风衣", "line": ""},
        {"idx": 4, "speaker": "lu", "shot_scale": "closeup", "camera_angle": "high_angle", "camera_move": "dolly_in",
         "eyeline": "off_right", "duration": 4.2, "location": "雨夜车窗外", "outfit": "深黑羊绒长风衣", "line": "把U盘交出来，否则谁也别走！"},
        {"idx": 5, "speaker": "lead", "shot_scale": "medium_wide", "camera_angle": "low_angle", "camera_move": "dolly_out",
         "eyeline": "off_left", "duration": 5.2, "location": "雨夜车库廊柱下", "outfit": "驼色风衣+真丝高领", "line": "看看你身后的警灯，已经晚了。"},
        {"idx": 6, "speaker": "lead", "shot_scale": "closeup", "camera_angle": "low_angle", "camera_move": "dolly_in",
         "eyeline": "to_camera", "duration": 4.6, "location": "雨夜车库廊柱下", "outfit": "驼色风衣", "line": "这一局，你从头输到尾。"},
    ]
    res_good = cine.audit_storyboard_diversity(cinema_shots)
    assert res_good["passed"] is True, res_good
    assert res_good["score"] == 100, res_good

    # 3) 自动纠偏：把单调站桩分镜确定性升级为合格多景别电影分镜
    fixed = cine.enforce_storyboard_diversity(monotone)
    res_fixed = cine.audit_storyboard_diversity(fixed)
    assert res_fixed["score"] >= 85, res_fixed
    assert len(res_fixed["metrics"]["distinct_scales"]) >= 3
    assert res_fixed["metrics"]["duration_spread_sec"] >= 1.2

    # 4) 摄影指令编译验证
    ots_prompt = cine.compile_shot_cinematography(cinema_shots[1])
    assert "50mm" in ots_prompt and "Over-The-Shoulder" in ots_prompt and "180-degree" in ots_prompt
    wide_prompt = cine.compile_shot_cinematography(cinema_shots[0])
    assert "28mm" in wide_prompt and "雨夜上海外滩车库入口" in wide_prompt and "深黑羊绒长风衣" in wide_prompt
    print(f"[PASS] 1) 电影分镜多样性审计 (反例={res_bad['score']} / 正例={res_good['score']} / 自动纠偏={res_fixed['score']})")


def test_cross_episode_anti_repetition_and_wardrobe_decoupling() -> None:
    ep1 = [
        {"speaker": "lu", "shot_scale": "medium", "location": "暗蓝发布会厅", "outfit": "深蓝西装"},
        {"speaker": "lead", "shot_scale": "medium", "location": "暗蓝发布会厅", "outfit": "深蓝西装"},
        {"speaker": "suman", "shot_scale": "medium", "location": "暗蓝发布会厅", "outfit": "白西装裙"},
        {"speaker": "chen", "shot_scale": "medium", "location": "暗蓝发布会厅", "outfit": "黑中山装"},
    ]
    # 照抄上集 -> 必须拦截
    cmp_bad = cine.compare_episode_blueprints(ep1, list(ep1))
    assert cmp_bad["passed"] is False and len(cmp_bad["issues"]) >= 3, cmp_bad

    # 换场景、换服装、换景别节奏 -> 放行
    ep2_fresh = [
        {"speaker": "lead", "shot_scale": "wide", "location": "日光落地窗咖啡厅", "outfit": "米白针织风衣"},
        {"speaker": "suman", "shot_scale": "ots", "location": "日光落地窗咖啡厅", "outfit": "酒红真丝衬衫"},
        {"speaker": "lu", "shot_scale": "closeup", "location": "地下车库豪车内", "outfit": "黑色夹克"},
        {"speaker": "lead", "shot_scale": "extreme_closeup", "location": "日光落地窗咖啡厅", "outfit": "米白针织风衣"},
    ]
    cmp_ok = cine.compare_episode_blueprints(ep1, ep2_fresh)
    assert cmp_ok["passed"] is True, cmp_ok

    # 验证身份与换装解耦生图只传纯脸部参考照 + 新服装提示词
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        face = td_p / "face_crop.jpg"
        face.write_bytes(b"\xff\xd8\xff" + b"0" * 512)
        out_ref = td_p / "lead_rain_trench.jpg"
        captured = {}

        def fake_gen(prompt, ref_paths, settings, out_path, aspect="vertical"):
            captured["prompt"] = prompt
            captured["aspect"] = aspect
            captured["refs"] = [Path(p).name for p in ref_paths]
            Path(out_path).write_bytes(b"\xff\xd8\xff" + b"1" * 1024)
            return Path(out_path)

        with mock.patch("filmkit.serve.engines._generate_via_gemini_image", side_effect=fake_gen):
            res_p = cine.generate_wardrobe_identity_ref(
                face, out_ref,
                character_desc="Shen Zhiyi",
                outfit_desc="camel cashmere trench coat over ivory silk turtleneck",
                scene_lighting="overcast rainy Shanghai daylight",
            )
        assert res_p.is_file()
        assert captured["refs"] == ["face_crop.jpg"]
        assert "camel cashmere trench coat" in captured["prompt"]
        assert "overcast rainy Shanghai daylight" in captured["prompt"]
    print("[PASS] 2) 跨集防模板复刻检测 & 纯脸部身份与换装解耦生图")


def test_full_shot_studio_sync_and_storyboard_audit_api() -> None:
    from filmkit.serve.server import FilmServer

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="")
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        for _ in range(50):
            if srv.port:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{srv.port}"

        def _jreq(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if data is not None else {}
            req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        try:
            # 准备真实成片与 6 条单镜片段到 films/demo_ep01/
            ep_dir = root / "films" / "demo_ep01"
            shots_dir = ep_dir / "shots"
            shots_dir.mkdir(parents=True, exist_ok=True)
            final_mp4 = ep_dir / "demo_ep01_final.mp4"
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=1.2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(final_mp4),
            ])
            shots_meta = []
            for i in range(1, 7):
                sp = shots_dir / f"shot_{i:02d}.mp4"
                sp.write_bytes(final_mp4.read_bytes())
                shots_meta.append({
                    "idx": i,
                    "speaker": "lead" if i % 2 == 0 else "lu",
                    "dialogue": f"第{i}镜真实台词内容",
                    "subtitle": f"第{i}镜真实台词内容",
                    "prompt": f"medium eye-level talking shot {i}",
                    "shot_scale": "medium",
                    "camera_angle": "eye_level",
                    "duration": 5.8,
                    "clip_rel_path": f"films/demo_ep01/shots/shot_{i:02d}.mp4",
                })

            code, reg = _jreq("POST", "/api/studio/films/register", {
                "project_slug": "demo",
                "episode_slug": "ep01",
                "title": "第1集：完整拆镜同步测试",
                "project_name": "电影感演示剧",
                "rel_path": "films/demo_ep01/demo_ep01_final.mp4",
                "duration": 34.8,
                "aspect": "vertical",
                "shots": shots_meta,
                "characters": [
                    {"name": "沈知意", "look": "知性冷艳", "voice_anchor": "assets/lead.wav"},
                    {"name": "陆承泽", "look": "冷峻CEO", "voice_anchor": "assets/lu.wav"},
                ],
            })
            assert code == 200, reg
            assert reg["shot_count"] == 6
            eid = reg["episode"]["id"]
            pid = reg["project"]["id"]

            # 校验演播台能查到全部 6 条独立分镜卡片 + 2 位角色
            _, det = _jreq("GET", f"/api/studio/episodes/{eid}")
            assert len(det["shots"]) == 6
            assert det["shots"][0]["dialogue"] == "第1镜真实台词内容"
            assert det["shots"][0]["active_candidate"]["path"] == "films/demo_ep01/shots/shot_01.mp4"
            assert len(det["characters"]) == 2

            # 校验分镜多样性审计接口准确识别这 6 条全是站桩 medium
            code, aud = _jreq("GET", f"/api/studio/episodes/{eid}/storyboard-audit")
            assert code == 200, aud
            assert aud["audit"]["passed"] is False and aud["audit"]["score"] <= 45, aud

            # 校验一键电影化排景接口把 6 镜升级为高多样性电影语言且保留全部单镜视频候选
            code, div = _jreq("POST", f"/api/studio/episodes/{eid}/diversify-storyboard")
            assert code == 200, div
            assert div["changed_shots"] >= 4
            assert div["after"]["score"] >= 85, div
            _, det2 = _jreq("GET", f"/api/studio/episodes/{eid}")
            assert all(s.get("active_candidate") for s in det2["shots"]), "一键排景不得丢失已渲染片段"
        finally:
            srv.stop()
    print("[PASS] 3) 演播台全分镜同步 + 电影分镜多样性审计 API + 一键电影化排景 API 全通")


def test_v321_edge_cases_wordless_ots_wide_multiscene_and_aspect() -> None:
    import types
    from scripts import gen_storyboard as gs

    # 1) 横屏 16:9 / 竖屏 9:16 / 方屏 1:1 分辨率动态解析 + 无脸道具镜 face_refs_for 不崩 KeyError
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        ff = vid.find_ffmpeg(None)
        lead_img = td_p / "lead.jpg"
        lu_img = td_p / "lu.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xdcb49a:s=260x340:d=0.1", "-frames:v", "1", str(lead_img)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x8899aa:s=260x340:d=0.1", "-frames:v", "1", str(lu_img)])
        mod = types.SimpleNamespace(
            FILM_SLUG="cinema_demo",
            FILM_TITLE="横屏电影演示",
            ASPECT="landscape",
            SHOTS=[
                {"idx": 1, "shot_scale": "extreme_closeup", "no_face": True, "refs": [], "arcface_ref": "", "seed": 1, "line": ""},
                {"idx": 2, "shot_scale": "ots", "refs": ["lead", "lu"], "arcface_ref": "lead", "ots_foreground_refs": ["lu"], "seed": 2, "line": "雨夜截车可是违法的。"},
                {"idx": 3, "shot_scale": "wide", "refs": ["lu"], "arcface_ref": "lu", "seed": 3, "line": "站住！"},
            ],
            REF_FILES={"lead": lead_img, "lu": lu_img},
            h3_prompt=lambda s, has_voice_anchor=False: cine.build_cinema_h3_prompt(s, has_voice_anchor=has_voice_anchor),
            FILM_DIR=td_p,
        )
        spec = prod.FilmSpec.from_module(mod)
        assert spec.aspect == "landscape"
        assert spec.resolution_768p() == (1344, 768)
        assert spec.resolution_1080p() == (1890, 1080)

        # 无脸道具特写：face_refs_for 返回 [] 且 judge_candidate 跳过人脸校验直接放行
        assert spec.face_refs_for(spec.shots[0]) == []
        j_prop = prod.judge_candidate(spec.shots[0], {"skipped": True, "per_ref": []}, [], vlm_ok=True, asr_ok=True)
        assert j_prop["passed"] is True, j_prop

        # OTS 过肩镜：自动跳过前景背影 lu，且 3/4 侧脸主讲人 0.64 放行
        assert spec.face_refs_for(spec.shots[1]) == ["lead"]
        j_ots = prod.judge_candidate(
            spec.shots[1],
            {"skipped": False, "per_ref": [{"mean": 0.64, "max": 0.70, "presence": 0.8}]},
            ["lead"], vlm_ok=True, asr_ok=True,
        )
        assert j_ots["passed"] is True, j_ots

        # 广角全景 wide：远景小脸 0.54、在画 60% 放行（不再被 0.72 误杀）
        j_wide = prod.judge_candidate(
            spec.shots[2],
            {"skipped": False, "per_ref": [{"mean": 0.54, "max": 0.60, "presence": 0.6}]},
            ["lu"], vlm_ok=True, asr_ok=True,
        )
        assert j_wide["passed"] is True, j_wide

        # 2) 无台词提示词严格不含 <d>[Chinese] 防止 H3 乱念胡话；有台词镜正确包含
        p_silent = cine.build_cinema_h3_prompt(spec.shots[0])
        assert "<d>" not in p_silent and "ZERO speech" in p_silent, p_silent
        p_spoken = cine.build_cinema_h3_prompt(spec.shots[1], has_voice_anchor=True)
        assert "<d>[Chinese] 雨夜截车可是违法的。 </d>" in p_spoken and "<Audio 1>" in p_spoken

        # 3) 多场景 _assemble 实跑：无台词镜不跑 ASR、不插空字幕，且按 scene_id 分组校色不跨昼夜
        ff = vid.find_ffmpeg(None)
        raw_clips = []
        multi_shots = [
            {"idx": 1, "scene_id": "day_cafe", "shot_scale": "wide", "line": "阳光咖啡厅第一镜", "speaker": "lead", "seed": 1, "refs": ["lead"], "arcface_ref": "lead"},
            {"idx": 2, "scene_id": "day_cafe", "shot_scale": "ots", "line": "阳光咖啡厅第二镜", "speaker": "lu", "seed": 2, "refs": ["lu"], "arcface_ref": "lu"},
            {"idx": 3, "scene_id": "rainy_garage", "shot_scale": "extreme_closeup", "no_face": True, "line": "", "speaker": "", "seed": 3, "refs": [], "arcface_ref": ""},
            {"idx": 4, "scene_id": "rainy_garage", "shot_scale": "closeup", "line": "雨夜车库对峙", "speaker": "lead", "seed": 4, "refs": ["lead"], "arcface_ref": "lead"},
        ]
        spec.shots = multi_shots
        spec.color_anchor_shot = 1
        spec.bgm_prompt = ""
        for i in range(1, 5):
            c = td_p / f"s{i}.mp4"
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=1.2",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(c),
            ])
            raw_clips.append(c)

        color_pairs: list[tuple[str, str]] = []

        def fake_match_color(ff_bin, ref_p, tgt_p, dst_p, **kw):
            color_pairs.append((Path(ref_p).name, Path(tgt_p).name))
            Path(dst_p).write_bytes(Path(tgt_p).read_bytes())
            return Path(dst_p), True

        asr_lines: list[str] = []

        def fake_asr(ff_bin, seg_p, line_txt, **kw):
            asr_lines.append(line_txt)
            return {"match_ratio": 1.0, "accent_issues": "无", "segments": []}

        with mock.patch.object(prod, "load_gemini_credentials", return_value=("", "", "")), \
             mock.patch.object(vid, "match_scene_color_anchor", side_effect=fake_match_color), \
             mock.patch("filmkit.pipeline.audio_sync.asr_audit_clip", side_effect=fake_asr), \
             mock.patch("filmkit.pipeline.verify.verify", return_value=(True, [], [])):
            out_mp4, _ = prod._assemble(spec, raw_clips, w_out=640, h_out=360, work=td_p / "wk", out_name="out.mp4", crf=23, sub_outline=8)
        assert out_mp4.is_file()
        # 校验：仅 3 条有台词镜进了 ASR，第 3 镜无台词空镜未跑 ASR
        assert len(asr_lines) == 3 and "" not in asr_lines, asr_lines
        # 校验：按场景分组校色 — 镜2 只对齐镜1（day_cafe），镜4 只对齐镜3（rainy_garage），绝不跨昼夜对齐！
        assert ("seg_01.mp4", "seg_02.mp4") in color_pairs, color_pairs
        assert ("seg_03.mp4", "seg_04.mp4") in color_pairs, color_pairs
        assert ("seg_01.mp4", "seg_03.mp4") not in color_pairs and ("seg_01.mp4", "seg_04.mp4") not in color_pairs, color_pairs

        # 校验 build_sheets 遇到无脸空镜（arcface_ref=""）不崩 KeyError
        spec.raw_dir.mkdir(parents=True, exist_ok=True)
        for i, rc in enumerate(raw_clips, 1):
            (spec.raw_dir / f"shot_{i:02d}_raw.mp4").write_bytes(rc.read_bytes())
        spec.artifact_dir = td_p
        prod.build_sheets(spec, out_mp4)
        assert (td_p / f"{spec.slug}_cast_vs_shots.jpg").is_file()

    # 4) 动态 api_root() 实时响应环境变量变化
    import os
    with mock.patch.dict(os.environ, {"GEMINI_API_BASE": "https://custom-gw.example.com/"}):
        assert gs.api_root() == "https://custom-gw.example.com/v1beta"
    print("[PASS] 4) v3.2.1 全场景极限边界（无脸/无台词镜、OTS/wide 景别门禁、多场景分组校色、横屏 16:9、动态生图网关）全通")


if __name__ == "__main__":
    test_audit_catches_talking_head_and_passes_cinema()
    test_cross_episode_anti_repetition_and_wardrobe_decoupling()
    test_full_shot_studio_sync_and_storyboard_audit_api()
    test_v321_edge_cases_wordless_ots_wide_multiscene_and_aspect()
    print("=== ALL v3.2 CINEMATOGRAPHY & FULL SYNC TESTS PASSED ===")
