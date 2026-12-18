"""v2.0.1 全链路最优补齐回归测试（纯标准库 + FFmpeg + FilmServer，CI Python 3.12 零额外依赖）：
1) 云端适配器（Gemini Omni + Volc Ark Seedance 单镜/多镜）注入全题材导演法则
2) 全 12 类题材自动配乐映射与离线多风格合成（action_epic / commercial_groove / documentary_calm / mv_electronic / trailer_epic）
3) 纯标准库音频 BPM 自动测速（120 BPM 合成脉冲实测）与 HTTP /detect-bpm 接口
4) 跨集连续性 LLM 语义提炼 + 离线规则自动兜底
5) auto 真实 ComfyUI 离线探活自动回落云引擎 + 跨集/混排并发调度（不误报缺少 ComfyUI）
6) 秒级快封完整对齐：xfade 转场 + 点状 SFX 排轨 + auto 题材母带封装 + 缓存命中
7) 建项目自动联动题材默认转场/音量/闪避/BPM/推荐画幅
"""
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import sfx as sfx_mod, video as vid
from filmkit.serve import engines, routes_continuity
from filmkit.serve.engine_adapters import gemini_omni, volc_ark
from filmkit.serve.server import FilmServer


def _req(base: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    r = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw.strip().startswith("{") else {"raw": raw})
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="ignore")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = {"raw": raw}
        return e.code, parsed


def _make_clip(ffmpeg: str, out_path: Path, *, color: str = "#334455", dur: float = 2.5) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=360x640:r=24:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=300:sample_rate=48000:duration={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-shortest", str(out_path),
    ])


def _make_120bpm_track(ffmpeg: str, out_path: Path, dur: float = 10.0) -> None:
    """生成带清晰 120 BPM（每 0.5 秒一次重低音脉冲）节拍的测试音轨。"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i",
        f"aevalsrc='0.7*sin(2*PI*75*t)*exp(-24*mod(t,0.5))':s=48000:d={dur:.1f}",
        "-c:a", "libmp3lame", "-b:a", "128k", "-ac", "2", str(out_path),
    ])


def test_cloud_adapters_genre_rules() -> None:
    cases = [
        ("action_scifi_blockbuster", "Crisp high-shutter action choreography"),
        ("product_commercial", "Commercial tabletop & lifestyle precision"),
        ("cinematic_documentary", "Observational documentary authenticity"),
        ("music_video_rhythm", "Stylized music-video visual rhythm"),
        ("feature_film_trailer", "Theatrical widescreen feature gravitas"),
    ]
    for preset, kw in cases:
        p_omni = gemini_omni.build_gemini_omni_prompt("hero action", engines._split_dialogue_speaker, preset=preset)
        p_ark = volc_ark.build_volc_ark_prompt("hero action", engines._split_dialogue_speaker, preset=preset)
        p_ms, _, _ = volc_ark.build_volc_ark_multishot_prompt(
            [{"duration": 3.0, "prompt": "shot one"}, {"duration": 3.0, "prompt": "shot two"}],
            engines._split_dialogue_speaker,
            preset=preset,
        )
        assert kw in p_omni, f"gemini_omni missing rule for {preset}"
        assert kw in p_ark, f"volc_ark missing rule for {preset}"
        assert kw in p_ms, f"volc_ark multishot missing rule for {preset}"
    print("[PASS] Gemini Omni 与火山方舟 Seedance 单镜/多镜全题材法则注入校验通过")


def test_genre_bgm_and_bpm_detection() -> None:
    ff = vid.find_ffmpeg(None)
    expected_moods = {
        "action_scifi_blockbuster": "action_epic",
        "product_commercial": "commercial_groove",
        "cinematic_documentary": "documentary_calm",
        "music_video_rhythm": "mv_electronic",
        "feature_film_trailer": "trailer_epic",
    }
    with tempfile.TemporaryDirectory(prefix="fk_v201_bgm_") as td:
        tmp = Path(td)
        for preset, mood in expected_moods.items():
            got_mood = sfx_mod.resolve_bgm_mood(preset)
            assert got_mood == mood, f"{preset}: expected {mood}, got {got_mood}"
            prompt, p_mood = sfx_mod.compose_episode_bgm_prompt(preset, "test story", total_sec=30.0)
            assert p_mood == mood and len(prompt) > 40
            mp3 = tmp / f"{mood}.mp3"
            sfx_mod.build_cinematic_bgm(ff, mp3, mood=mood, total_sec=20.0)
            assert mp3.is_file() and mp3.stat().st_size > 16000, f"failed synth for {mood}"

        # 实测 120 BPM 脉冲音轨自动测速
        beat_mp3 = tmp / "beat_120.mp3"
        _make_120bpm_track(ff, beat_mp3, dur=10.0)
        bpm, conf = vid.detect_audio_bpm(ff, beat_mp3)
        assert 116.0 <= bpm <= 124.0, f"expected ~120 BPM, got {bpm} (conf={conf})"
        assert conf >= 0.20, f"expected strong confidence, got {conf}"
    print(f"[PASS] 全 5 类新题材离线配乐合成与 120 BPM 自动测速通过 (实测 {bpm} BPM, conf={conf})")


def test_smart_continuity_llm_and_fallback() -> None:
    ep = {"title": "第3集"}
    chars = [{"name": "林知夏", "look": "米白色羊绒套装"}]
    shots = [
        {"cast": ["林知夏"], "prompt": "night rooftop, Lin changed into a dark trenchcoat and handed the USB drive to Gu", "dialogue": "林知夏: 明天见分晓。"}
    ]
    # 1) 有 LLM 回调时语义增强叠加规则
    def _fake_llm(_prompt: str, _st: dict) -> str:
        return json.dumps({
            "wardrobe": {"林知夏": "深色长风衣"},
            "props": {"顾老": "加密U盘"},
            "injuries": {"林知夏": "右手轻微擦伤"},
            "time_of_day": "夜晚",
            "weather": "大风",
            "plot_threads": ["加密U盘已交到顾老手中"],
            "notes": "AI 语义提炼完成",
        }, ensure_ascii=False)

    st_llm, method_llm = routes_continuity.extract_episode_continuity_smart(
        ep, shots, chars, {}, use_llm=True, llm_caller=_fake_llm
    )
    assert method_llm == "llm+rules"
    assert st_llm["wardrobe"]["林知夏"] == "深色长风衣"
    assert st_llm["props"]["顾老"] == "加密U盘"
    assert st_llm["weather"] == "大风"

    # 2) LLM 异常或无 Key 时静默回退规则基线
    def _broken_llm(_prompt: str, _st: dict) -> str:
        raise RuntimeError("network timeout")

    st_fb, method_fb = routes_continuity.extract_episode_continuity_smart(
        ep, shots, chars, {}, use_llm=True, llm_caller=_broken_llm
    )
    assert method_fb == "rules"
    assert st_fb["time_of_day"] == "夜晚"
    print("[PASS] 跨集连续性 LLM 语义提炼与离线规则兜底校验通过")


def test_server_auto_probe_mixed_batch_bpm_and_fast_repack() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="fk_v201_srv_") as td:
        root = Path(td)
        (root / "configs").mkdir(exist_ok=True)
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            # 1) 验证建项目联动题材默认参数（MV 题材自动关闪避、设 BPM 120、默认高配乐音量）
            code, pr_res = _req(base, "GET", "/api/studio/presets")
            assert code == 200
            assert pr_res["presets"]["action_scifi_blockbuster"]["default_aspect"] == "landscape"
            assert pr_res["presets"]["feature_film_trailer"]["default_aspect"] == "landscape"

            code, mv = _req(base, "POST", "/api/studio/projects", {
                "name": "MV联动测试",
                "preset": "music_video_rhythm",
                "aspect": "landscape",
            })
            assert code == 201
            mv_ep = mv["default_episode"]
            assert mv_ep["duck_bgm"] is False
            assert mv_ep["bgm_volume"] >= 0.80
            assert abs(mv_ep["bpm"] - 120.0) < 0.01
            assert mv_ep["transition"] == "cut"

            # 2) 验证 /detect-bpm HTTP 接口自动测速并写回剧集
            bgm_rel = "assets/bgm/pulse120.mp3"
            _make_120bpm_track(ff, root / bgm_rel, dur=10.0)
            _req(base, "PATCH", f"/api/studio/episodes/{mv_ep['id']}", {"bgm_path": bgm_rel, "bpm": 0.0})
            code, det = _req(base, "POST", f"/api/studio/episodes/{mv_ep['id']}/detect-bpm?apply=true")
            assert code == 200 and det["ok"]
            assert 116 <= det["applied_bpm"] <= 124
            assert 116 <= det["episode"]["bpm"] <= 124

            # 3) 验证 auto 真实 ComfyUI 离线探活：comfy_host 指向离线端口时，对白特写也能自动回落到已配云引擎（而非误判本地在线）
            srv.studio.update_settings({
                "video_i2v_engine": "auto",
                "comfy_host": "http://127.0.0.1:19999",
                "llm_provider": "gemini",
                "llm_api_key": "fake-gem-key",
            })
            code, drama = _req(base, "POST", "/api/studio/projects", {
                "name": "多引擎自动回落测试",
                "preset": "live_action_drama",
                "aspect": "vertical",
            })
            assert code == 201
            dpid = drama["project"]["id"]
            deid = drama["default_episode"]["id"]
            _, ds1 = _req(base, "POST", f"/api/studio/episodes/{deid}/shots", {
                "duration": 3.0, "shot_scale": "closeup", "dialogue": "林知夏: 测试对白", "prompt": "closeup talking"
            })
            _, ds2 = _req(base, "POST", f"/api/studio/episodes/{deid}/shots", {
                "duration": 3.0, "shot_scale": "wide", "prompt": "aerial chase scene"
            })
            # 放首帧图片占位
            img_rel = "assets/test/frame.png"
            (root / img_rel).parent.mkdir(parents=True, exist_ok=True)
            (root / img_rel).write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
            srv.studio.add_shot_candidate(ds1["shot"]["id"], path=img_rel, kind="image", source="test")
            srv.studio.add_shot_candidate(ds2["shot"]["id"], path=img_rel, kind="image", source="test")

            recorded_engines: list[str] = []

            def _fake_animate(src_img, prompt, aspect, dur, st_exec, target, **kwargs):
                recorded_engines.append(str(st_exec.get("video_i2v_engine") or ""))
                _make_clip(ff, Path(target), color="#335577", dur=2.2)
                return Path(target), f"{st_exec.get('video_i2v_engine')}:mock"

            with mock.patch.object(engines, "animate_shot_i2v", side_effect=_fake_animate):
                # 单镜触发：ComfyUI 离线 -> 自动回落 gemini_omni
                code, a1 = _req(base, "POST", f"/api/studio/shots/{ds1['shot']['id']}/animate")
                assert code == 200 and a1["resolved_engine"] == "gemini_omni", f"expected fallback to gemini_omni, got {code} {a1}"

                # 跨集批量：ComfyUI 离线且全部自动路由云端 -> 不误报“尚未配置或启动 ComfyUI 云算力”
                code, pb = _req(base, "POST", f"/api/studio/projects/{dpid}/batch-animate-episodes", {"force": False})
                assert code == 200, f"project batch should succeed on auto cloud fallback: {code} {pb}"
                for _ in range(40):
                    _, st_pb = _req(base, "GET", f"/api/studio/projects/{dpid}/batch-animate-status")
                    if not st_pb["batch"]["running"]:
                        break
                    time.sleep(0.1)
                assert st_pb["batch"]["succeeded"] >= 1 and st_pb["batch"]["failed"] == 0, f"project batch err: {st_pb}"

            # 4) 验证秒级快封完整对齐（xfade dissolve 转场 + 点状 SFX + auto 题材母带 clean_digital + 二次命中缓存）
            code, ad = _req(base, "POST", "/api/studio/projects", {
                "name": "商业广告快封对齐测试",
                "preset": "product_commercial",
                "aspect": "vertical",
            })
            assert code == 201
            ad_eid = ad["default_episode"]["id"]
            srv.studio.update_settings({"film_mastering": "auto"})
            _req(base, "PATCH", f"/api/studio/episodes/{ad_eid}", {"transition": "dissolve", "transition_duration": 0.35})
            _, as1 = _req(base, "POST", f"/api/studio/episodes/{ad_eid}/shots", {
                "duration": 2.5, "dialogue": "旁白: 奢华质感，一眼心动。", "prompt": "hero bottle"
            })
            _, as2 = _req(base, "POST", f"/api/studio/episodes/{ad_eid}/shots", {
                "duration": 2.5, "dialogue": "旁白: 限时专享。", "prompt": "closing packshot"
            })
            _req(base, "PATCH", f"/api/studio/shots/{as1['shot']['id']}", {"sfx": "whoosh"})
            _make_clip(ff, root / "assets/ad_fp/s01.mp4", color="#223344", dur=2.5)
            _make_clip(ff, root / "assets/ad_fp/s02.mp4", color="#445566", dur=2.5)
            srv.studio.add_shot_candidate(as1["shot"]["id"], path="assets/ad_fp/s01.mp4", kind="clip", source="volc_ark:seedance")
            srv.studio.add_shot_candidate(as2["shot"]["id"], path="assets/ad_fp/s02.mp4", kind="clip", source="volc_ark:seedance")

            code, fr1 = _req(base, "POST", f"/api/studio/episodes/{ad_eid}/fast-repack")
            assert code == 200 and fr1["ok"], f"fast-repack failed: {code} {fr1}"
            assert fr1["film_mastering"] == "clean_digital", f"expected clean_digital, got {fr1}"
            assert fr1["sfx_applied"] == 1
            assert fr1["transition"] == "xfade:dissolve"
            assert fr1["encoded_segments"] == 2 and fr1["reused_segments"] == 0

            code, fr2 = _req(base, "POST", f"/api/studio/episodes/{ad_eid}/fast-repack")
            assert code == 200 and fr2["ok"]
            assert fr2["reused_segments"] == 2 and fr2["encoded_segments"] == 0

            print(
                f"[PASS] 服务端全链路校验通过 (auto离线回落={a1['resolved_engine']}, "
                f"bpm={det['applied_bpm']}, fast_repack={fr1['transition']}/{fr1['film_mastering']}/sfx={fr1['sfx_applied']})"
            )
        finally:
            srv.stop()


if __name__ == "__main__":
    test_cloud_adapters_genre_rules()
    test_genre_bgm_and_bpm_detection()
    test_smart_continuity_llm_and_fallback()
    test_server_end_to_end = test_server_auto_probe_mixed_batch_bpm_and_fast_repack
    test_server_end_to_end()
    print("ALL v2.0.1 POLISH TESTS PASSED")
