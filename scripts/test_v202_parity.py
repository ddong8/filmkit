"""v2.0.2 全栈 6 项代码级短板补齐回归测试（纯标准库 + FFmpeg + FilmServer，CI Python 3.12 零额外依赖）：
1) 秒级快封完整拉平：viral_skit 卡点字幕/顶部贴条 + 说话镜切反应镜真 L-Cut + standard 片尾追更卡
2) 批量 1080P 超分按真实分辨率跳过已达 1080P 原生云端镜头（skipped_already_1080p）
3) 生视频前 /sync-bpm-durations 自动测速并一键按拍点对齐全集分镜时长
4) VLM 在线视觉质检按 12 类题材分科注入专检维度
5) 多平台分发文案按 12 类题材自动切换（广告/MV/纪录片/科幻动作/预告片/国漫）
6) CLI make_film.py 单镜多引擎路由与 compile_episode_config 字段编译校验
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

import make_film
from filmkit import video as vid
from filmkit.pipeline import vlm_qc
from filmkit.publish import packager
from filmkit.serve import engines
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


def _make_clip(ffmpeg: str, out_path: Path, *, size: str = "360x640", color: str = "#334455", dur: float = 3.0) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s={size}:r=24:d={dur:.2f}",
        "-f", "lavfi", "-i", f"sine=frequency=320:sample_rate=48000:duration={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2", "-shortest", str(out_path),
    ])


def _make_120bpm_track(ffmpeg: str, out_path: Path, dur: float = 10.0) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i",
        f"aevalsrc='0.7*sin(2*PI*75*t)*exp(-24*mod(t,0.5))':s=48000:d={dur:.1f}",
        "-c:a", "libmp3lame", "-b:a", "128k", "-ac", "2", str(out_path),
    ])


def test_vlm_qc_12_genre_criteria() -> None:
    assert set(engines.PROJECT_PRESETS.keys()).issubset(set(vlm_qc.GENRE_QC_CRITERIA.keys()))
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="fk_v202_qc_") as td:
        clip = Path(td) / "s.mp4"
        _make_clip(ff, clip, dur=2.0)

        seen_contexts: list[str] = []

        def _spy_vision(_strip: Path, ctx: str) -> str:
            seen_contexts.append(ctx)
            return json.dumps({
                "identity_score": 9.0, "style_score": 9.0, "framing_score": 9.0,
                "artifact_score": 9.0, "performance_score": 9.0, "issues": [], "fix_hint": "",
            })

        vlm_qc.evaluate_shot_clip(
            clip, prompt_context="luxury bottle", preset="product_commercial",
            settings={"vlm_qc_enabled": True}, ffmpeg=ff, vision_caller=_spy_vision,
        )
        vlm_qc.evaluate_shot_clip(
            clip, prompt_context="sword fight", preset="action_scifi_blockbuster",
            settings={"vlm_qc_enabled": True}, ffmpeg=ff, vision_caller=_spy_vision,
        )
        assert "[Genre-Specific Commercial Product QC]" in seen_contexts[0]
        assert "garbled product text" in seen_contexts[0]
        assert "[Genre-Specific Action & Sci-Fi QC]" in seen_contexts[1]
    print("[PASS] VLM 视觉质检 12 类题材分科专检维度校验通过")


def test_publish_copy_genre_adaptation() -> None:
    plats = ["weixin_channels", "douyin", "xiaohongshu", "kuaishou", "bilibili", "youtube"]
    cases = [
        ("product_commercial", "品牌广告", "商业质感短片", "高能反转"),
        ("music_video_rhythm", "原创MV", "原创音乐MV", "高能反转"),
        ("cinematic_documentary", "人文纪录片", "人文纪实短片", "高能反转"),
        ("action_scifi_blockbuster", "科幻大片", "科幻动作短片", "高能反转"),
        ("feature_film_trailer", "电影预告", "院线级先导预告", "高能反转"),
        ("guofeng_xuanhuan_epic", "国风玄幻", "国风玄幻漫剧", "高能反转"),
    ]
    for preset, dy_tag, bili_kw, forbidden_tag in cases:
        res = packager._fallback_platform_copy(
            {"name": "测试大片", "preset": preset},
            {"title": "第1集", "story_text": "一段精彩画面呈现。"},
            [{"dialogue": "旁白: 震撼来袭！"}],
            plats,
        )
        assert dy_tag in res["douyin"]["tags"], f"{preset} missing douyin tag {dy_tag}: {res['douyin']}"
        assert forbidden_tag not in res["douyin"]["tags"], f"{preset} should not use drama tag {forbidden_tag}"
        assert bili_kw in res["bilibili"]["title"], f"{preset} missing bilibili kw {bili_kw}: {res['bilibili']}"
        # 校验视频号严控合规不报异常且有有效标题
        assert res["weixin_channels"]["title"]

    # 真人剧情短剧仍保留经典反转爆款模板
    drama = packager._fallback_platform_copy(
        {"name": "拍卖会揭穿", "preset": "live_action_drama"},
        {"title": "第1集", "story_text": "她在拍卖会当场拆穿骗局。"},
        [{"dialogue": "林知夏: 这份鉴定书是假的！"}],
        plats,
    )
    assert "高能反转" in drama["douyin"]["tags"]
    print("[PASS] 多平台分发文案 12 类题材自动切换校验通过")


def test_cli_per_shot_engine_routing() -> None:
    cfg = {
        "preset_key": "live_action_drama",
        "video_i2v_engine": "auto",
        "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "video_api_key": "ark-demo",
        "gemini_api_key": "gem-demo",
    }
    eng1, _ = make_film._resolve_cli_shot_engine(
        cfg, {"shot_scale": "closeup", "dialogue": "林知夏: 你好", "prompt": "portrait"},
        has_cast_refs=True, has_dialogue=True, comfy_ready=True,
    )
    eng2, _ = make_film._resolve_cli_shot_engine(
        cfg, {"shot_scale": "wide", "prompt": "explosion car chase aerial"},
        has_cast_refs=False, has_dialogue=False, comfy_ready=True,
    )
    eng3, _ = make_film._resolve_cli_shot_engine(
        cfg, {"engine_override": "gemini_omni", "prompt": "closeup"},
        has_cast_refs=True, has_dialogue=True, comfy_ready=True,
    )
    assert eng1 == "comfy_h3"
    assert eng2 == "openai_compat"
    assert eng3 == "gemini_omni"
    print("[PASS] CLI make_film 单镜多引擎路由校验通过")


def test_server_fast_repack_lcut_bpm_sync_and_1080p_skip() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="fk_v202_srv_") as td:
        root = Path(td)
        (root / "configs").mkdir(exist_ok=True)
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            # 1) 验证 viral_skit 秒级快封：卡点字幕 + 顶部贴条 + 说话镜切静默反应镜真 L-Cut
            code, p1 = _req(base, "POST", "/api/studio/projects", {
                "name": "家宴反杀爆梗",
                "preset": "chinese_viral_skit",
                "aspect": "vertical",
            })
            assert code == 201
            eid1 = p1["default_episode"]["id"]
            _req(base, "PATCH", f"/api/studio/episodes/{eid1}", {
                "export_profile": "viral_skit",
                "title_banner": "家宴催婚反杀",
            })
            _, s1 = _req(base, "POST", f"/api/studio/episodes/{eid1}/shots", {
                "duration": 3.0, "dialogue": "林知夏: 今天把话说清楚！", "prompt": "talking closeup",
            })
            _, s2 = _req(base, "POST", f"/api/studio/episodes/{eid1}/shots", {
                "duration": 2.4, "dialogue": "", "prompt": "silent stunned reaction",
            })
            _req(base, "PATCH", f"/api/studio/shots/{s1['shot']['id']}", {"lip_sync": True})
            _req(base, "PATCH", f"/api/studio/shots/{s2['shot']['id']}", {"lip_sync": False})
            _make_clip(ff, root / "assets/skit/s01.mp4", size="360x640", color="#223344", dur=3.0)
            _make_clip(ff, root / "assets/skit/s02.mp4", size="360x640", color="#334455", dur=2.4)
            srv.studio.add_shot_candidate(s1["shot"]["id"], path="assets/skit/s01.mp4", kind="clip", source="comfy_h3:bf16")
            srv.studio.add_shot_candidate(s2["shot"]["id"], path="assets/skit/s02.mp4", kind="clip", source="comfy_h3:bf16")

            _req(base, "PUT", "/api/studio/settings", {"true_lcut_enabled": True})
            code, fr_skit = _req(base, "POST", f"/api/studio/episodes/{eid1}/fast-repack")
            assert code == 200 and fr_skit["ok"], f"viral_skit fast-repack failed: {code} {fr_skit}"
            assert fr_skit["karaoke_subs"] is True
            assert fr_skit["top_badge"] == "家宴催婚反杀"
            assert fr_skit["lcut_applied"] == 1, f"expected true L-Cut applied: {fr_skit}"

            # 2) 验证 standard 模式片尾追更卡 + end_slam SFX
            _req(base, "PATCH", f"/api/studio/episodes/{eid1}", {
                "export_profile": "standard",
                "end_card": "下集高能揭晓，点关注不迷路",
            })
            code, fr_std = _req(base, "POST", f"/api/studio/episodes/{eid1}/fast-repack")
            assert code == 200 and fr_std["ok"]
            assert fr_std["end_card_added"] is True
            assert fr_std["sfx_applied"] >= 1

            # 3) 验证生视频前 /sync-bpm-durations 自动测速并按拍点对齐全集时长
            code, p2 = _req(base, "POST", "/api/studio/projects", {
                "name": "MV拍点对齐",
                "preset": "music_video_rhythm",
                "aspect": "landscape",
            })
            assert code == 201
            eid2 = p2["default_episode"]["id"]
            bgm_rel = "assets/bgm/mv120.mp3"
            _make_120bpm_track(ff, root / bgm_rel, dur=10.0)
            _req(base, "PATCH", f"/api/studio/episodes/{eid2}", {"bgm_path": bgm_rel, "bpm": 0.0})
            _req(base, "POST", f"/api/studio/episodes/{eid2}/shots", {"duration": 3.45, "prompt": "verse 1"})
            _req(base, "POST", f"/api/studio/episodes/{eid2}/shots", {"duration": 2.65, "prompt": "chorus drop"})
            _req(base, "POST", f"/api/studio/episodes/{eid2}/shots", {"duration": 4.35, "prompt": "outro spin"})

            code, sb = _req(base, "POST", f"/api/studio/episodes/{eid2}/sync-bpm-durations")
            assert code == 200 and sb["ok"] and sb["auto_detected"] is True
            assert 116 <= sb["bpm"] <= 124
            # 120 BPM 下半小节为 1.0s，3.45->3.0, 2.65->3.0, 4.35->4.0
            durs_after = [s["duration"] for s in sb["shots"]]
            assert all(abs((d * (sb["bpm"] / 60.0)) - round(d * (sb["bpm"] / 60.0))) < 0.05 for d in durs_after), (
                f"durations not beat-aligned: {durs_after} at {sb['bpm']} BPM"
            )

            # 4) 验证批量 1080P 超分跳过原生已达 1080P 的云端镜头
            code, p3 = _req(base, "POST", "/api/studio/projects", {
                "name": "混排超分跳过1080P测试",
                "preset": "action_scifi_blockbuster",
                "aspect": "landscape",
            })
            assert code == 201
            eid3 = p3["default_episode"]["id"]
            _, u1 = _req(base, "POST", f"/api/studio/episodes/{eid3}/shots", {
                "duration": 2.0, "engine_override": "gemini_omni", "prompt": "1080p cloud shot",
            })
            _, u2 = _req(base, "POST", f"/api/studio/episodes/{eid3}/shots", {
                "duration": 2.0, "engine_override": "comfy_h3", "prompt": "576p h3 shot",
            })
            # 校验 compile_episode_config 导出 engine_override 与非敏感路由配置
            srv.studio.update_settings({
                "video_i2v_engine": "auto",
                "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
                "video_api_key": "super-secret-must-not-leak",
                "comfy_host": "http://127.0.0.1:8188",
            })
            _make_clip(ff, root / "assets/upmix/s01_1080.mp4", size="1920x1080", color="#112233", dur=1.5)
            _make_clip(ff, root / "assets/upmix/s02_576.mp4", size="640x360", color="#445566", dur=1.5)
            srv.studio.add_shot_candidate(u1["shot"]["id"], path="assets/upmix/s01_1080.mp4", kind="clip", source="gemini_omni:1080p")
            srv.studio.add_shot_candidate(u2["shot"]["id"], path="assets/upmix/s02_576.mp4", kind="clip", source="comfy_h3:bf16")

            cfg_comp, yaml_txt = srv.studio.compile_episode_config(root, eid3)
            assert cfg_comp["video_i2v_engine"] == "auto"
            assert cfg_comp["shots"][0]["engine_override"] == "gemini_omni"
            assert "super-secret-must-not-leak" not in yaml_txt, "YAML 不得泄露明文 API Key"

            _req(base, "POST", f"/api/studio/episodes/{eid3}/confirm-story", {"confirmed": True})

            upscaled_inputs: list[str] = []

            def _fake_upscale(raw_abs, st_cfg, sr_abs, client=None):
                upscaled_inputs.append(Path(raw_abs).name)
                _make_clip(ff, Path(sr_abs), size="1920x1080", color="#445566", dur=1.5)
                return Path(sr_abs), "seedvr2:mock"

            with mock.patch.object(engines, "upscale_clip_via_seedvr2", side_effect=_fake_upscale), \
                 mock.patch("filmkit.comfy.ComfyClient.free", return_value=True):
                code, bu = _req(base, "POST", f"/api/studio/episodes/{eid3}/batch-upscale", {"force": False})
                assert code == 200, f"batch-upscale failed: {code} {bu}"
                assert bu["batch"]["skipped_already_1080p"] == 1, f"expected 1 skipped 1080p clip: {bu}"
                assert bu["batch"]["total"] == 1, f"only 576p clip should be queued: {bu}"
                for _ in range(40):
                    _, b_st = _req(base, "GET", f"/api/studio/episodes/{eid3}/batch-status")
                    if not b_st["batch"]["running"]:
                        break
                    time.sleep(0.1)
                assert b_st["batch"]["succeeded"] == 1 and b_st["batch"]["failed"] == 0
                assert upscaled_inputs == ["s02_576.mp4"], f"should skip 1080p clip, upscaled={upscaled_inputs}"

            print(
                f"[PASS] 服务端全栈 6 项实测通过 (lcut={fr_skit['lcut_applied']}, "
                f"end_card={fr_std['end_card_added']}, bpm_sync={durs_after}, "
                f"skipped_1080p={bu['batch']['skipped_already_1080p']})"
            )
        finally:
            srv.stop()


if __name__ == "__main__":
    test_vlm_qc_12_genre_criteria()
    test_publish_copy_genre_adaptation()
    test_cli_per_shot_engine_routing()
    test_server_fast_repack_lcut_bpm_sync_and_1080p_skip()
    print("ALL v2.0.2 PARITY TESTS PASSED")
