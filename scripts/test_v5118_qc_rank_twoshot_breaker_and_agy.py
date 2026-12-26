#!/usr/bin/env python3
"""v5.11.8 综合回归测试：
1) _candidate_rank_key 拦截 VLM<=5.0 / artifact<=3.5 重影鬼脸废片（还原 Ep01 s06），且不把 VLM 偶发超时但本地人脸/台词全优的候选压在失真差片之下（还原 Ep02 s02）；
2) build_multishot_scene_prompt / build_cinema_h3_prompt 自动注入双人同框防切走、仅发声人开口听者闭嘴静听与禁悬浮伪造字幕约束（还原 Ep04 s01/s11、Ep05 s08）；
3) Gemini HTTP 401/402/403 确定性进程级熔断与可操作账单/鉴权提示（vlm_qc + audio_sync 共享熔断，后续镜头零无效请求）；
4) Antigravity CLI (`agy`) 作为一等编剧引擎（llm_provider="antigravity"）打通 writers_room / engines / script_review / routes_continuity / packager 与 Studio 设置。
"""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_01_candidate_rank_key_ghost_face_and_vlm_timeout() -> None:
    from filmkit import production as prod

    # 1a) 还原 Ep01 s06：fast0 出现巨幅双曝光鬼脸（VLM=4.5, artifact=3.0）但 ASR=1.0；
    #     fast1 干净无鬼脸（VLM=6.34, artifact=7.0, ID=0.695）但 ASR=0.96 未达 1.0。
    ghost_fast0 = {
        "tag": "fast0",
        "judge": {"passed": False, "primary_mean": 0.6726, "beat_mean": 0.6726, "shot_scale": "closeup"},
        "identity": {"per_beat": [{"beat": 1, "key": "cheng", "mean": 0.6726, "presence": 1.0, "scale": "closeup"}]},
        "vlm": {
            "passed": False, "skipped": False, "overall_score": 4.5, "min_subscore": 3.0,
            "scores": {"identity": 7.0, "style": 3.5, "framing": 4.5, "artifact": 3.0, "performance": 4.5},
        },
        "asr": {"passed": True, "skipped": False, "match_ratio": 1.0},
        "asr_ok": True,
        "vlm_ok": False,
        "dynamics": {"dynamics_score": 0.88, "gnm_face": {"face_distortion_flag": False}},
    }
    clean_fast1 = {
        "tag": "fast1",
        "judge": {"passed": False, "primary_mean": 0.6946, "beat_mean": 0.6946, "shot_scale": "closeup"},
        "identity": {"per_beat": [{"beat": 1, "key": "cheng", "mean": 0.6946, "presence": 1.0, "scale": "closeup"}]},
        "vlm": {
            "passed": True, "skipped": False, "overall_score": 6.34, "min_subscore": 5.5,
            "scores": {"identity": 7.0, "style": 6.5, "framing": 6.2, "artifact": 6.5, "performance": 5.5},
        },
        "asr": {"passed": False, "skipped": False, "match_ratio": 0.96},
        "asr_ok": False,
        "vlm_ok": True,
        "dynamics": {"dynamics_score": 0.91, "gnm_face": {"face_distortion_flag": False}},
    }
    assert prod._candidate_rank_key(clean_fast1) > prod._candidate_rank_key(ghost_fast0), (
        "VLM=6.34 干净候选必须胜出，绝不能选 VLM=4.5/artifact=3.0 双曝光鬼脸"
    )

    # 1b) 还原 Ep02 s02：fast0 存在面部失真 + 人脸 0.459 + VLM=5.7 失败；
    #     fast1 仅因 VLM 偶发超时待复核，但 ASR=1.0、人脸 0.586、动态 0.90 且无面部失真。
    distorted_fast0 = {
        "tag": "fast0",
        "judge": {"passed": False, "primary_mean": 0.4586, "beat_mean": 0.4586, "shot_scale": "medium"},
        "identity": {"per_beat": [{"beat": 1, "key": "gu", "mean": 0.4586, "presence": 0.83, "scale": "medium"}]},
        "vlm": {
            "passed": False, "skipped": False, "overall_score": 5.7, "min_subscore": 5.0,
            "scores": {"identity": 5.5, "style": 6.0, "framing": 5.5, "artifact": 5.5, "performance": 6.0},
        },
        "asr": {"passed": True, "skipped": False, "match_ratio": 1.0},
        "asr_ok": True,
        "vlm_ok": False,
        "dynamics": {"dynamics_score": 0.70, "gnm_face": {"face_distortion_flag": True}},
    }
    clean_vlm_pending_fast1 = {
        "tag": "fast1",
        "judge": {"passed": False, "primary_mean": 0.5857, "beat_mean": 0.5857, "shot_scale": "medium"},
        "identity": {"per_beat": [{"beat": 1, "key": "gu", "mean": 0.5857, "presence": 1.0, "scale": "medium"}]},
        "vlm": {"passed": False, "skipped": True, "review_pending": True, "degraded": True, "overall_score": 0.0},
        "asr": {"passed": True, "skipped": False, "match_ratio": 1.0},
        "asr_ok": True,
        "vlm_ok": False,
        "dynamics": {"dynamics_score": 0.90, "gnm_face": {"face_distortion_flag": False}},
    }
    assert prod._candidate_rank_key(clean_vlm_pending_fast1) > prod._candidate_rank_key(distorted_fast0), (
        "仅 VLM 偶发超时且本地指标全优的候选不应败给已判面部失真的失败候选"
    )

    # 1c) 已通过全量质检的候选仍永远排在 pending 候选之前
    verified_pass = {**distorted_fast0, "tag": "pass", "judge": {**distorted_fast0["judge"], "passed": True}, "vlm_ok": True, "dynamics": {"dynamics_score": 0.85, "gnm_face": {"face_distortion_flag": False}}}
    assert prod._candidate_rank_key(verified_pass) > prod._candidate_rank_key(clean_vlm_pending_fast1)
    print("[PASS] 1) _candidate_rank_key 重影拦截与 VLM 超时合理排序回归通过")


def test_02_twoshot_speaker_guard_and_zero_burned_subtitles() -> None:
    from filmkit import cinematography as cine

    # 2a) 双人中景镜（Ep05 s08 场景）应锁连续构图 + 仅发声人开口听者闭嘴 + 禁内嵌伪造字幕
    med_two = {
        "refs": ["zhou", "cheng"],
        "cast_names": {"zhou": "周明轩", "cheng": "程耀祖"},
        "voices": {"zhou": "deep steady male Mandarin"},
        "_first_frame_only": True,
        "beats": [{
            "at": 0.0,
            "scale": "medium",
            "eyeline": "each_other",
            "camera": "35mm grounded medium two-shot inside the ER bay",
            "action": "{zhou} steps firmly beside {cheng}",
            "speaker": "zhou",
            "listener": "cheng",
            "line": "程耀祖，冷静点！",
            "tone": "firm authority",
        }],
    }
    p_med = cine.build_multishot_scene_prompt(med_two)
    assert "without cutting away from the speaker" in p_med
    assert "speaks while 程耀祖 listens silently with mouth closed" in p_med
    # 不引入容易引发“粉红大象”幻觉的 subtitles/captions 否定词
    assert "subtitles" not in p_med.lower() and "captions" not in p_med.lower()

    # 2b) 无台词纯道具特写不注入对白/闭嘴语句
    p_macro = cine.build_multishot_scene_prompt({
        "refs": [],
        "_first_frame_only": True,
        "beats": [{
            "at": 0.0, "scale": "extreme_closeup", "no_face": True,
            "camera": "100mm macro of stainless tray",
            "action": "Gloved hand places clear glass vial",
        }],
    })
    assert "mouth closed" not in p_macro
    assert "subtitles" not in p_macro.lower()
    print("[PASS] 2) 双人同框防张冠李戴对口型（且零粉红大象字幕词）回归通过")


def test_03_gemini_402_circuit_breaker_vlm_and_asr() -> None:
    from filmkit import google_models as gm
    from filmkit.pipeline import audio_sync, vlm_qc

    gm.reset_gemini_fatal_error()
    try:
        err_body = io.BytesIO(b'{"error":{"code":402,"message":"Your prepayment credits are depleted."}}')
        err_402 = urllib.error.HTTPError("https://gemini-gw.ihasy.com/v1beta", 402, "Payment Required", {}, err_body)
        call_count = {"n": 0}

        def fake_urlopen(*args, **kwargs):
            call_count["n"] += 1
            raise err_402

        with tempfile.TemporaryDirectory() as td:
            fake_clip = Path(td) / "clip.mp4"
            fake_clip.write_bytes(b"fake")
            fake_jpg = Path(td) / "strip.jpg"
            fake_jpg.write_bytes(b"\xff\xd8\xff\xd9")

            with mock.patch("filmkit.pipeline.vlm_qc.build_qc_strip", side_effect=lambda _c, out, **_kw: Path(out).write_bytes(b"\xff\xd8\xff\xd9")), \
                 mock.patch("filmkit.pipeline.vlm_qc.resolve_vlm_credentials", return_value=("gemini", "test-key", "", "gemini-4-helium")), \
                 mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                logs: list[str] = []
                r1 = vlm_qc.evaluate_shot_clip(fake_clip, settings={"vlm_qc_enabled": True}, log=logs.append)
                assert r1["review_pending"] and r1["reason"] == "circuit_open_http_402"
                assert any("402" in msg and "aistudio.google.com/billing" in msg for msg in logs)
                assert call_count["n"] == 1

                # 第二次 VLM 应直接 0ms 熔断，不再发 HTTP 请求
                r2 = vlm_qc.evaluate_shot_clip(fake_clip, settings={"vlm_qc_enabled": True}, log=logs.append)
                assert r2["review_pending"] and r2["reason"] == "circuit_open_http_402"
                assert call_count["n"] == 1

            # 同进程内 ASR 也应立刻共享熔断状态，不发任何 HTTP 请求
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                r_asr = audio_sync.evaluate_shot_audio(
                    fake_clip,
                    "测试一句中文台词",
                    settings={"asr_qc_enabled": True, "gemini_api_key": "test-key"},
                )
                assert r_asr["degraded"] and r_asr["reason"] == "circuit_open_http_402"
                assert "aistudio.google.com/billing" in r_asr.get("degraded_reason", "")
                assert call_count["n"] == 1
    finally:
        gm.reset_gemini_fatal_error()
    print("[PASS] 3) Gemini HTTP 402 共享进程级熔断与账单指引回归通过")


def test_04_antigravity_cli_screenwriter_all_modules() -> None:
    from filmkit import antigravity_llm as agy_llm
    from filmkit import script_review, writers_room
    from filmkit.publish import packager
    from filmkit.serve import engines, routes_continuity, studio_store

    with tempfile.TemporaryDirectory() as td:
        fake_agy = Path(td) / "agy"
        fake_agy.write_text(
            "#!/usr/bin/env python3\n"
            "import json, sys\n"
            "args = sys.argv[1:]\n"
            "prompt = next((a[3:] for a in args if a.startswith('-p=')), '')\n"
            "if '散文' in prompt or '纯文学' in prompt:\n"
            "    print('凌晨三点的急诊灯白得晃眼，林知微把听诊器轻轻放上不锈钢盘。')\n"
            "elif '目标平台规格' in prompt or 'douyin' in prompt:\n"
            "    print(json.dumps({'douyin': {'title': '凌晨三点急诊室', 'description': '针眼里的真相', 'tags': ['悬疑', '医疗']}}, ensure_ascii=False))\n"
            "elif 'film continuity supervisor' in prompt.lower():\n"
            "    print(json.dumps({'wardrobe': {'林知微': '白大褂'}, 'props': {}, 'injuries': {}, 'time_of_day': '夜晚', 'weather': '', 'plot_threads': ['神秘针剂'], 'notes': '连贯无穿帮'}, ensure_ascii=False))\n"
            "elif 'script doctor' in prompt.lower():\n"
            "    print(json.dumps({'overall_score': 9.2, 'strengths': ['钩子极强'], 'issues': []}, ensure_ascii=False))\n"
            "else:\n"
            "    print(json.dumps({'title': '急诊室疑云', 'shots': [{'idx': 1, 'prompt': 'bright ER bay', 'dialogue': '立刻抢救', 'duration': 5.0}]}, ensure_ascii=False))\n",
            encoding="utf-8",
        )
        fake_agy.chmod(fake_agy.stat().st_mode | stat.S_IEXEC)

        with mock.patch.dict(os.environ, {"FILMKIT_AGY_BIN": str(fake_agy)}, clear=False):
            assert agy_llm.antigravity_available()
            assert agy_llm.find_agy_binary() == str(fake_agy)

            # 4a) writers_room 路由 + 自由散文 + JSON 阶段
            st = {"llm_provider": "antigravity", "antigravity_model": "pro"}
            route = writers_room.resolve_stage_route("architect", st)
            assert route["provider"] == "antigravity" and route["model"] == "pro"
            m_txt, txt = writers_room.invoke_stage_text("prose_draft", "写一段散文开场", st)
            assert m_txt == "antigravity:pro" and "林知微" in txt
            m_js, obj = writers_room.invoke_stage_json("architect", "返回故事结构 JSON", st)
            assert m_js == "antigravity:pro" and isinstance(obj, dict) and obj.get("title") == "急诊室疑云"

            # 4b) Studio run_ai_breakdown
            used_m, spec = engines.run_ai_breakdown(
                "凌晨三点急诊室，林知微发现针眼异常",
                4,
                [{"name": "林知微", "look": "white coat", "voice": "zh-CN-XiaoxiaoNeural"}],
                "h3",
                "vertical",
                st,
            )
            assert used_m == "antigravity:pro" and isinstance(spec, dict) and len(spec.get("shots") or []) == 1

            # 4c) script_review _invoke_llm_json
            rev = script_review._invoke_llm_json("Please score this drama script", st)
            assert isinstance(rev, dict) and rev.get("overall_score") == 9.2

            # 4d) routes_continuity
            cont = routes_continuity._extract_continuity_via_llm(
                {"title": "第1集"},
                [{"idx": 1, "prompt": "ER bay", "dialogue": "立刻抢救"}],
                [{"name": "林知微", "look": "白大褂"}],
                st,
            )
            assert isinstance(cont, dict) and cont.get("notes") == "连贯无穿帮"

            # 4e) publish packager copywriting
            copy_map = packager.generate_platform_copy(
                {"name": "凌晨三点急诊室"},
                {"title": "第1集", "story_text": "急诊室疑云"},
                [{"dialogue": "立刻抢救"}],
                ["douyin"],
                st,
            )
            assert copy_map["douyin"]["source"] == "llm" and copy_map["douyin"]["title"] == "凌晨三点急诊室"

            # 4f) studio_store 默认设置含 antigravity_model
            assert "antigravity_model" in studio_store.DEFAULT_SETTINGS

    # 4g) 未找到 agy 时给出明确可操作中文报错
    with mock.patch("filmkit.antigravity_llm.find_agy_binary", return_value=None):
        try:
            agy_llm.call_antigravity_text("hello")
            raise AssertionError("缺失 agy 时应抛错")
        except RuntimeError as exc:
            assert "FILMKIT_AGY_BIN" in str(exc) and "openai_compat" in str(exc)

    print("[PASS] 4) Antigravity CLI 零 Gemini API 编剧通道全链路回归通过")


def main() -> None:
    test_01_candidate_rank_key_ghost_face_and_vlm_timeout()
    test_02_twoshot_speaker_guard_and_zero_burned_subtitles()
    test_03_gemini_402_circuit_breaker_vlm_and_asr()
    test_04_antigravity_cli_screenwriter_all_modules()
    print("=== ALL V5.11.8 TESTS PASSED ===")


if __name__ == "__main__":
    main()
