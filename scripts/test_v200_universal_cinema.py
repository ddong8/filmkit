"""v2.0.0 全题材电影/短剧/漫剧/广告/纪录片/MV 端到端离线回归测试（纯标准库 + FFmpeg + FilmServer，CI Python 3.12 零额外依赖）。"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve import engines
from filmkit.serve.server import FilmServer


def _make_minimal_rgba_png(w: int = 64, h: int = 32, rgba: tuple[int, int, int, int] = (230, 60, 40, 220)) -> bytes:
    """用纯标准库 zlib+struct 生成真实带 Alpha 通道的 RGBA PNG，无需 Pillow。"""
    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    row = b"\x00" + bytes(rgba) * w
    raw = row * h
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, level=6))
        + _chunk(b"IEND", b"")
    )


def _req(base: str, method: str, path: str, body: dict | bytes | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = None
    hdrs = dict(headers or {})
    if isinstance(body, dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
    r = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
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


def _make_test_clip(ffmpeg: str, out_path: Path, *, color: str, dur: float = 3.45, freq: int = 320) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:s=360x640:r=24:d={dur:.2f}",
        "-f", "lavfi", "-i",
        f"aevalsrc='0.25*sin(2*PI*{freq}*t)*(between(t,0.25,1.2)+between(t,1.65,2.75))':s=48000:d={dur:.2f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        "-shortest", str(out_path),
    ])


def _make_test_bgm(ffmpeg: str, out_path: Path, dur: float = 6.0) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ffmpeg, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"sine=frequency=220:sample_rate=48000:duration={dur:.2f}",
        "-c:a", "aac", "-b:a", "128k", "-ac", "2", str(out_path),
    ])


def test_12_presets_and_genre_rules() -> None:
    expected = {
        "chinese_viral_skit",
        "live_action_drama",
        "urban_romance",
        "costume_drama",
        "guofeng_xuanhuan_epic",
        "guofeng_3d_dark",
        "suspense_anime",
        "action_scifi_blockbuster",
        "product_commercial",
        "cinematic_documentary",
        "music_video_rhythm",
        "feature_film_trailer",
    }
    assert expected.issubset(set(engines.PROJECT_PRESETS.keys())), f"missing presets: {expected - set(engines.PROJECT_PRESETS.keys())}"
    assert len(engines.PROJECT_PRESETS) >= 12
    for key in expected:
        meta = engines.PROJECT_PRESETS[key]
        assert meta.get("label") and meta.get("style") and meta.get("subtitle_preset"), f"incomplete preset: {key}"
        assert key in engines._H3_PRESET_MUSIC, f"missing _H3_PRESET_MUSIC for {key}"

    # 验证题材专属导演法则注入到 H3 提示词
    for gkey, kw in [
        ("action_scifi_blockbuster", "Crisp high-shutter action choreography"),
        ("product_commercial", "Commercial tabletop & lifestyle precision"),
        ("cinematic_documentary", "Observational documentary authenticity"),
        ("music_video_rhythm", "Stylized music-video visual rhythm"),
        ("feature_film_trailer", "Theatrical widescreen feature gravitas"),
    ]:
        p = engines.build_h3_multimodal_prompt("hero shot", preset=gkey)
        assert kw in p, f"missing genre shot rule for {gkey}: {p}"
    print("[PASS] 12 全题材预设与导演法则校验通过")


def test_per_shot_engine_router() -> None:
    proj_drama = {"preset": "live_action_drama"}
    proj_action = {"preset": "action_scifi_blockbuster"}
    proj_ad = {"preset": "product_commercial"}

    st_both = {
        "video_i2v_engine": "auto",
        "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "video_api_key": "ark-key-123",
        "llm_provider": "gemini",
        "llm_api_key": "gem-key-123",
    }
    st_omni_only = {
        "video_i2v_engine": "auto",
        "llm_provider": "gemini",
        "llm_api_key": "gem-key-123",
    }
    st_local_only = {"video_i2v_engine": "auto"}

    # 1) 单镜显式覆盖最高优先级
    assert engines.resolve_shot_video_engine({"engine_override": "gemini_omni"}, proj_drama, st_both) == "gemini_omni"
    assert engines.resolve_shot_video_engine({"engine_override": "openai_compat"}, proj_drama, st_both) == "openai_compat"
    assert engines.resolve_shot_video_engine({"engine_override": "comfy_h3"}, proj_action, st_both) == "comfy_h3"

    # 2) auto 混排：对白特写锁脸 -> H3；动作大片/广角爆炸/商业产品 -> 商业云（火山 Ark 优先，其次 Omni）
    assert engines.resolve_shot_video_engine(
        {"shot_scale": "closeup", "prompt": "woman talking"}, proj_drama, st_both,
        has_cast_refs=True, has_dialogue=True, comfy_ready=True,
    ) == "comfy_h3"
    assert engines.resolve_shot_video_engine(
        {"shot_scale": "wide", "prompt": "car chase explosion on bridge"}, proj_drama, st_both,
        has_cast_refs=False, has_dialogue=False, comfy_ready=True,
    ) == "openai_compat"
    assert engines.resolve_shot_video_engine(
        {"shot_scale": "medium", "prompt": "luxury perfume bottle on glass"}, proj_ad, st_omni_only,
        has_cast_refs=False, has_dialogue=False, comfy_ready=True,
    ) == "gemini_omni"
    # 3) 无云 Key 时安全回落 H3
    assert engines.resolve_shot_video_engine(
        {"shot_scale": "wide", "prompt": "sci-fi battle"}, proj_action, st_local_only,
        comfy_ready=True,
    ) == "comfy_h3"
    # 4) 全局固定 comfy_h3 但单镜显式 auto 时仍按智能路由走
    st_fixed = dict(st_both, video_i2v_engine="comfy_h3")
    assert engines.resolve_shot_video_engine(
        {"engine_override": "auto", "shot_scale": "wide", "prompt": "drone aerial city"}, proj_drama, st_fixed,
        comfy_ready=True,
    ) == "openai_compat"
    print("[PASS] 单镜多引擎智能路由校验通过")


def test_bpm_and_product_overlay_unit() -> None:
    assert abs(vid.snap_duration_to_bpm(3.45, 120.0, trim_only=True) - 3.0) < 0.01
    assert abs(vid.snap_duration_to_bpm(3.90, 120.0, trim_only=False) - 4.0) < 0.01
    assert abs(vid.snap_duration_to_bpm(2.65, 120.0, trim_only=True) - 2.5) < 0.01
    assert abs(vid.snap_duration_to_bpm(4.0, 0.0) - 4.0) < 0.01

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="fk_v200_ov_") as td:
        tmp = Path(td)
        clip = tmp / "in.mp4"
        ov = tmp / "logo.png"
        out = tmp / "out.mp4"
        _make_test_clip(ff, clip, color="#224466", dur=2.0)
        ov.write_bytes(_make_minimal_rgba_png(80, 40, (255, 80, 30, 240)))
        res_p, applied = vid.apply_product_overlay(ff, clip, ov, out, position="bottom_right", ffprobe=fp)
        assert applied and res_p.is_file() and res_p.stat().st_size > 4000
        assert vid.has_audio(res_p, ff, fp), "叠加产品图后音轨应无损保留"
    print("[PASS] BPM 踩点网格与像素级透明 PNG 产品叠加单测通过")


def test_server_end_to_end() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="fk_v200_srv_") as td:
        root = Path(td)
        (root / "configs").mkdir(exist_ok=True)
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            # 1) 验证 /api/studio/presets 返回全部 12 类预设
            code, pr = _req(base, "GET", "/api/studio/presets")
            assert code == 200 and len(pr["presets"]) >= 12

            # 2) 创建商业广告项目 + 跨集连续性 CRUD + 自动提炼
            code, created = _req(base, "POST", "/api/studio/projects", {
                "name": "高定广告与连续剧测试",
                "preset": "product_commercial",
                "aspect": "vertical",
            })
            assert code == 201
            pid = created["project"]["id"]
            eid = created["default_episode"]["id"]

            # 创建角色
            code, _ = _req(base, "POST", f"/api/studio/projects/{pid}/characters", {
                "name": "林知夏",
                "look": "身穿米白色羊绒套装，气质干练",
            })
            assert code == 201

            # 初始连续性为空
            code, c0 = _req(base, "GET", f"/api/studio/projects/{pid}/continuity")
            assert code == 200 and c0["prompt_summary"] == ""

            # 手动写入连续性
            code, c1 = _req(base, "PUT", f"/api/studio/projects/{pid}/continuity", {
                "wardrobe": {"林知夏": "米白色羊绒套装"},
                "props": {"林知夏": "黑色录音笔"},
                "time_of_day": "黄昏",
                "plot_threads": ["幕后买家身份未揭晓"],
            })
            assert code == 200
            assert "米白色羊绒套装" in c1["prompt_summary"]
            assert "黑色录音笔" in c1["prompt_summary"]

            # 设置本集 BPM=120，添加两镜（不同亮度 + 中文两句对白 + 单镜 engine_override）
            code, ep_upd = _req(base, "PATCH", f"/api/studio/episodes/{eid}", {"bpm": 120.0})
            assert code == 200 and abs(ep_upd["episode"]["bpm"] - 120.0) < 0.01

            code, sh1 = _req(base, "POST", f"/api/studio/episodes/{eid}/shots", {
                "duration": 3.45,
                "cast": ["林知夏"],
                "dialogue": "林知夏: 暴雨夜里，真相终于浮出水面！",
                "subtitle": "暴雨夜里，真相终于浮出水面！",
                "prompt": "深夜暴雨街头，林知夏身穿黑色长风衣，手里拿着真伪鉴定书，额头流血但眼神坚定",
                "engine_override": "comfy_h3",
            })
            assert code == 201
            sid1 = sh1["shot"]["id"]
            assert sh1["shot"]["engine_override"] == "comfy_h3"

            code, sh2 = _req(base, "POST", f"/api/studio/episodes/{eid}/shots", {
                "duration": 3.45,
                "cast": ["林知夏"],
                "dialogue": "林知夏: 明天拍卖会，你逃不掉了吗？",
                "subtitle": "明天拍卖会，你逃不掉了吗？",
                "prompt": "wide shot luxury product showcase in sunlit hall",
                "engine_override": "auto",
            })
            assert code == 201
            sid2 = sh2["shot"]["id"]

            # 3) 自动提炼本集连续性并合并
            code, ext = _req(base, "POST", f"/api/studio/episodes/{eid}/extract-continuity")
            assert code == 200
            cont = ext["continuity"]
            assert cont["time_of_day"] == "夜晚", f"expected 夜晚, got {cont}"
            assert cont["weather"] == "暴雨", f"expected 暴雨, got {cont}"
            assert "黑色长风衣" in cont["wardrobe"].get("林知夏", "")
            assert "真伪鉴定书" in cont["props"].get("林知夏", "")
            assert "额头流血" in cont["injuries"].get("林知夏", "")
            assert len(cont["plot_threads"]) >= 2

            # 4) 给镜 1 上传像素级透明 PNG 产品/Logo 叠加图
            png_bytes = _make_minimal_rgba_png(96, 48, (240, 180, 40, 235))
            code, ov_res = _req(
                base, "POST", f"/api/studio/shots/{sid1}/product-overlay?position=top_right&filename=brand.png",
                body=png_bytes, headers={"Content-Type": "application/octet-stream"},
            )
            assert code == 200 and ov_res["shot"]["product_overlay_pos"] == "top_right"
            assert ov_res["shot"]["product_overlay_path"].endswith(".png")

            # 校验 compile_episode_config 正确编译 product_overlay / bpm / auto mastering（本用例显式开启跨镜光色对齐）
            srv.studio.update_settings({"film_mastering": "auto", "scene_color_match": True})
            # 给两镜放真实动态片段（镜 1 偏暗，镜 2 偏亮，触发跨镜光色对齐）
            slug = f"{created['project']['slug']}_{created['default_episode']['slug']}"
            c1_rel = f"assets/{slug}/s01.mp4"
            c2_rel = f"assets/{slug}/s02.mp4"
            _make_test_clip(ff, root / c1_rel, color="#2a2a38", dur=3.45, freq=280)
            _make_test_clip(ff, root / c2_rel, color="#c8c4b0", dur=3.45, freq=340)
            srv.studio.add_shot_candidate(sid1, path=c1_rel, kind="clip", source="comfy_h3:bf16")
            srv.studio.add_shot_candidate(sid2, path=c2_rel, kind="clip", source="volc_ark:seedance")

            # 写入缓存 ASR 分句结果验证快封词句对齐读取
            asr_cache_p = root / "assets" / slug / "qc_asr_cache.json"
            asr_cache_p.write_text(json.dumps({
                f"{sid1}:{c1_rel}": {
                    "passed": True,
                    "spoken_text": "暴雨夜里，真相终于浮出水面！",
                    "segments": [
                        {"start": 0.25, "end": 1.25, "text": "暴雨夜里，"},
                        {"start": 1.65, "end": 2.75, "text": "真相终于浮出水面！"},
                    ],
                }
            }, ensure_ascii=False), encoding="utf-8")

            cfg, _ = srv.studio.compile_episode_config(root, eid)
            assert cfg["film_mastering"] == "clean_digital", f"expected clean_digital, got {cfg['film_mastering']}"
            assert abs(cfg["bpm"] - 120.0) < 0.01
            assert cfg["shots"][0].get("product_overlay"), "compile_episode_config 应写入 product_overlay"
            assert cfg["shots"][0].get("product_overlay_pos") == "top_right"

            # 5) 第一次广播级秒级快封：验证产品叠加 + BPM 踩点 + 跨镜光色对齐 + 词句级字幕对齐
            code, r1 = _req(base, "POST", f"/api/studio/episodes/{eid}/fast-repack")
            assert code == 200 and r1.get("ok"), f"fast-repack failed: {code} {r1}"
            assert r1["encoded_segments"] == 2 and r1["reused_segments"] == 0
            assert r1["overlays_applied"] == 1
            assert r1["bpm_snapped"] >= 1
            assert r1["color_matched_segments"] >= 1, f"expected color matching on brightness delta: {r1}"
            assert r1["clause_aligned_subs"] >= 3, f"expected clause-aligned subs >=3: {r1}"
            assert abs(r1["duration_sec"] - 6.0) < 0.35, f"BPM 120 应把 2x3.45s 对齐到约 6.0s，实测 {r1['duration_sec']}"

            # 6) 第二次快封：全部命中缓存（0 重编码）
            code, r2 = _req(base, "POST", f"/api/studio/episodes/{eid}/fast-repack")
            assert code == 200 and r2.get("ok")
            assert r2["reused_segments"] == 2 and r2["encoded_segments"] == 0
            assert r2["overlays_applied"] == 1
            assert r2["color_matched_segments"] >= 1

            # 7) 验证 MV 题材无对白模式：自动关闭 duck_bgm 并提高音乐主轨音量
            code, mv_p = _req(base, "POST", "/api/studio/projects", {
                "name": "MV 节奏测试",
                "preset": "music_video_rhythm",
                "aspect": "landscape",
            })
            assert code == 201
            mv_eid = mv_p["default_episode"]["id"]
            bgm_rel = "assets/bgm/mv_track.m4a"
            _make_test_bgm(ff, root / bgm_rel, dur=5.0)
            _req(base, "PATCH", f"/api/studio/episodes/{mv_eid}", {"bgm_path": bgm_rel, "bpm": 120.0})
            _, mvs1 = _req(base, "POST", f"/api/studio/episodes/{mv_eid}/shots", {"duration": 2.4, "prompt": "neon stage dance"})
            mv_clip = "assets/mv_test/s01.mp4"
            _make_test_clip(ff, root / mv_clip, color="#112244", dur=2.4)
            srv.studio.add_shot_candidate(mvs1["shot"]["id"], path=mv_clip, kind="clip", source="volc_ark:seedance")
            mv_cfg, _ = srv.studio.compile_episode_config(root, mv_eid)
            assert mv_cfg["duck_bgm"] is False and mv_cfg["bgm_volume"] >= 0.78
            code, mv_r = _req(base, "POST", f"/api/studio/episodes/{mv_eid}/fast-repack")
            assert code == 200 and mv_r.get("ok") and mv_r["bpm_snapped"] >= 1

            print(
                f"[PASS] 全链路服务端测试通过 (repack1={r1['elapsed_sec']}s, "
                f"repack2_cached={r2['elapsed_sec']}s, clauses={r1['clause_aligned_subs']}, "
                f"color_matched={r1['color_matched_segments']}, overlays={r1['overlays_applied']})"
            )
        finally:
            srv.stop()


if __name__ == "__main__":
    test_12_presets_and_genre_rules()
    test_per_shot_engine_router()
    test_bpm_and_product_overlay_unit()
    test_server_end_to_end()
    print("ALL v2.0.0 UNIVERSAL CINEMA TESTS PASSED")
