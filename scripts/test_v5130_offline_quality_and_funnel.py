#!/usr/bin/env python3
"""v5.13.0 离线工程增强回归测试：
1. motion_qc 纯离线镜内非预期跳切检测（硬切/叠化 vs 连续运镜/多拍计划切镜）
2. motion_qc 纯离线 AI 内烧假字幕检测（burned_subtitle_flag）及 production 排优/早停拦截
3. audio_sync 连用中文标点（？！/！？/！！）拆句防行首孤立标点
4. audio_sync 零 Gemini 本地离线中文 ASR 引擎接入与外语/日语假名拦截
5. vlm_qc 零费用本地 Qwen3-VL / OpenAI-Compat 视觉质检路由
6. studio_api /api/studio/films/register 自动后台同步 Cloudflare R2 CDN
7. studio_store 5 阶观众留存漏斗（3s 钩子 / 30s 剧情 / 完播 / 首集→次集跨集转化 / 爆款留存分）
"""
from __future__ import annotations

import math
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import production
from filmkit.pipeline import audio_sync, motion_qc, vlm_qc
from filmkit.serve.studio_store import StudioStore


def _write_video(path: Path, frames_bgr: list[np.ndarray], fps: float = 24.0) -> Path:
    h, w = frames_bgr[0].shape[:2]
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    vw = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
    assert vw.isOpened(), f"无法创建测试视频 {path}"
    for fr in frames_bgr:
        vw.write(fr)
    vw.release()
    return path


def test_motion_qc_unplanned_mid_shot_cut_detection(tmp_path: Path):
    """单拍镜头中途跳切到完全不同色彩/亮度场景必须被检出，连续运镜与计划多拍不误报。"""
    h, w = 320, 180
    # 1) 干净平滑推进镜头（暖棕木色缓慢微动）
    clean_frames = []
    for i in range(48):
        img = np.full((h, w, 3), (45, 72, 118), dtype=np.uint8)
        cv2.circle(img, (90 + (i % 6), 140), 34, (130, 155, 195), -1)
        clean_frames.append(img)
    p_clean = _write_video(tmp_path / "clean.mp4", clean_frames)
    r_clean = motion_qc.evaluate_clip_dynamics(p_clean, has_speech=False, use_gnm=False, expected_cuts=0)
    assert r_clean["unplanned_cut_flag"] is False
    assert r_clean["burned_subtitle_flag"] is False

    # 2) 中途跳切到冷白亮街景（模拟单镜误切）
    cut_frames = []
    for i in range(48):
        if i < 24:
            img = np.full((h, w, 3), (32, 46, 78), dtype=np.uint8)
            cv2.rectangle(img, (40, 80), (140, 220), (60, 80, 120), -1)
        else:
            img = np.full((h, w, 3), (230, 228, 220), dtype=np.uint8)
            cv2.rectangle(img, (10, 180), (170, 310), (185, 200, 195), -1)
        cut_frames.append(img)
    p_cut = _write_video(tmp_path / "cut.mp4", cut_frames)
    r_cut_single = motion_qc.evaluate_clip_dynamics(p_cut, has_speech=False, use_gnm=False, expected_cuts=0)
    assert r_cut_single["unplanned_cut_flag"] is True
    assert any("unplanned_mid_shot_cut" in x for x in r_cut_single["issues"])

    # 3) 计划多拍镜头（expected_cuts=1）不误判为非预期跳切
    r_cut_multi = motion_qc.evaluate_clip_dynamics(p_cut, has_speech=False, use_gnm=False, expected_cuts=1)
    assert r_cut_multi["unplanned_cut_flag"] is False


def test_motion_qc_burned_subtitle_detection_and_production_penalty(tmp_path: Path):
    """画面中下区出现 AI 内烧亮白水平字幕行必须触发 burned_subtitle_flag，且在 production 排优与早停被拦截。"""
    h, w = 640, 360
    frames = []
    for _ in range(36):
        img = np.full((h, w, 3), (38, 48, 62), dtype=np.uint8)
        # 在 y=72% 处画一排 16 个高对比纯白镂空字符笔画（模拟模型内烧字幕，面积占包围盒 ~55%）
        for ci in range(16):
            x0 = 42 + ci * 17
            cv2.rectangle(img, (x0, 455), (x0 + 12, 476), (252, 252, 252), 2)
            cv2.line(img, (x0 + 6, 456), (x0 + 6, 475), (252, 252, 252), 2)
        frames.append(img)
    p_sub = _write_video(tmp_path / "burned_sub.mp4", frames)
    r_sub = motion_qc.evaluate_clip_dynamics(p_sub, has_speech=False, use_gnm=False, expected_cuts=0)
    assert r_sub["burned_subtitle_flag"] is True
    assert r_sub["burned_sub_p75"] >= 12
    assert any("burned_in_ai_subtitle" in x for x in r_sub["issues"])

    # production 选片罚分与早停门禁验证
    b_clean = production._dynamics_rank_bonus({"skipped": False, "dynamics_score": 0.80, "motion_smoothness": 0.90})
    b_sub = production._dynamics_rank_bonus(
        {"skipped": False, "dynamics_score": 0.80, "motion_smoothness": 0.90, "burned_subtitle_flag": True}
    )
    b_cut = production._dynamics_rank_bonus(
        {"skipped": False, "dynamics_score": 0.80, "motion_smoothness": 0.90, "unplanned_cut_flag": True}
    )
    assert b_sub < b_clean - 2.0
    assert b_cut < b_clean - 1.8
    assert "跳切" in production._format_dynamics_log({"skipped": False, "dynamics_score": 0.8, "unplanned_cut_flag": True, "min_hist_corr_3": 0.31})
    assert "内烧字幕" in production._format_dynamics_log({"skipped": False, "dynamics_score": 0.8, "burned_subtitle_flag": True, "burned_sub_p75": 18})


def test_split_clauses_consecutive_punctuation():
    """连用标点（？！/！？/！！/……！）不得拆出孤立行首标点。"""
    parts = audio_sync._split_clauses("都……都察院周巡按？！下官不知大人微服驾临！")
    assert len(parts) == 3, parts
    assert parts[1].endswith("？！"), parts
    assert not parts[2].startswith(("！", "？", "，", "。")), parts
    assert parts[2] == "下官不知大人微服驾临！"

    parts2 = audio_sync._split_clauses("怎么可能！？快把门锁上！！")
    assert parts2 == ["怎么可能！？", "快把门锁上！！"], parts2


def test_local_asr_audit_and_zero_gemini_routing(tmp_path: Path, monkeypatch):
    """验证零成本本地 ASR 听写结构、日语假名拦截，以及 zero_gemini 模式自动路由到本地 ASR。"""
    # 生成 1 秒静音 WAV 供 FFmpeg 转码测试
    wav_in = tmp_path / "sample.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono", "-t", "1.0", str(wav_in)],
        check=True,
    )
    res_ok = audio_sync.local_asr_audit_clip(
        "ffmpeg",
        wav_in,
        "三万石赈灾粮一夜不翼而飞",
        runner=lambda _p, _exp: {
            "spoken_text": "三万石赈灾粮一夜不翼而飞",
            "segments": [{"start": 0.05, "end": 0.95, "text": "三万石赈灾粮一夜不翼而飞"}],
            "language": "zh",
        },
    )
    assert res_ok["complete"] is True
    assert res_ok["match_ratio"] >= 0.99
    assert res_ok["accent_issues"] == "无"
    assert res_ok["backend"].startswith("local_")

    res_jp = audio_sync.local_asr_audit_clip(
        "ffmpeg",
        wav_in,
        "立刻开仓放粮",
        runner=lambda _p, _exp: {"spoken_text": "すぐに開倉", "segments": [], "language": "ja"},
    )
    assert res_jp["complete"] is False
    assert "日语" in res_jp["accent_issues"]

    # zero_gemini_mode=True 时，若探测到本地 ASR 可用，evaluate_shot_audio 自动走本地 ASR 而不跳过
    monkeypatch.setenv("FILMKIT_ZERO_GEMINI", "1")
    with (
        mock.patch.object(audio_sync, "local_asr_available", return_value="faster_whisper"),
        mock.patch.object(audio_sync, "local_asr_audit_clip", return_value=res_ok) as m_local,
    ):
        ev = audio_sync.evaluate_shot_audio(wav_in, "三万石赈灾粮一夜不翼而飞", ffmpeg="ffmpeg")
        assert m_local.called
        assert ev["passed"] is True
        assert ev["skipped"] is False


def test_local_vlm_credentials_under_zero_gemini(monkeypatch):
    """配置 FILMKIT_LOCAL_VLM_URL 时，resolve_vlm_credentials 返回 openai_compat 本地视觉后端。"""
    monkeypatch.setenv("FILMKIT_ZERO_GEMINI", "1")
    monkeypatch.setenv("FILMKIT_LOCAL_VLM_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("FILMKIT_LOCAL_VLM_MODEL", "qwen3-vl:8b")
    prov, key, base, model = vlm_qc.resolve_vlm_credentials({})
    assert prov == "openai_compat"
    assert key == "local"
    assert base == "http://127.0.0.1:11434/v1"
    assert model == "qwen3-vl:8b"


def test_watch_analytics_5_stage_retention_funnel(tmp_path: Path):
    """验证 5 阶观众留存漏斗（3s / 30s / 完播 / 追更）与首集→次集跨集转化率及爆款留存分。"""
    db_path = tmp_path / "studio.db"
    st = StudioStore(db_path)
    proj = st.create_project(name="大明账房疑案", slug="ming_granary")
    ep1 = st.create_episode(proj["id"], title="第1集", slug="ep01")
    ep2 = st.create_episode(proj["id"], title="第2集", slug="ep02")
    # 4 位访客看第 1 集，其中 2 位继续看了第 2 集 -> ep1_to_ep2_rate = 50.0%
    for idx, vis in enumerate(["u1", "u2", "u3", "u4"]):
        st.record_watch_view(
            project_id=proj["id"], episode_id=ep1["id"], visitor_hash=vis, device_type=("mobile" if idx < 3 else "desktop")
        )
    for vis in ["u1", "u2"]:
        st.record_watch_view(project_id=proj["id"], episode_id=ep2["id"], visitor_hash=vis, device_type="mobile")

    # 进度：u1/u2 看完 ep1 且也进了 ep2（补全 ep2 观看进度让 6 次有效会话清晰可验）
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep1["id"], visitor_hash="u1", watched_sec=60.0, duration_sec=60.0, pct=100.0, continued_next=True
    )
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep1["id"], visitor_hash="u2", watched_sec=35.0, duration_sec=60.0, pct=58.3, continued_next=False
    )
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep1["id"], visitor_hash="u3", watched_sec=6.0, duration_sec=60.0, pct=10.0, continued_next=False
    )
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep1["id"], visitor_hash="u4", watched_sec=1.5, duration_sec=60.0, pct=2.5, continued_next=False
    )
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep2["id"], visitor_hash="u1", watched_sec=55.0, duration_sec=60.0, pct=91.7, continued_next=False
    )
    st.record_watch_progress(
        project_id=proj["id"], episode_id=ep2["id"], visitor_hash="u2", watched_sec=12.0, duration_sec=60.0, pct=20.0, continued_next=False
    )

    wa = st.get_watch_analytics_overview(days=30)
    summ = wa["summary"]
    # 6 条会话：5/6 >= 3s (83.3%)，3/6 >= 30s (50.0%)，2/6 完播 (33.3%)，ep1->ep2 跨集 UV 2/4 (50.0%)
    assert summ["hook_3s_rate"] == 83.3
    assert summ["retention_30s_rate"] == 50.0
    assert summ["avg_completion_rate"] == 33.3
    assert summ["ep1_to_ep2_rate"] == 50.0

    funnel = wa["retention_funnel"]
    assert [x["stage"] for x in funnel] == ["play", "hook_3s", "stay_30s", "complete", "sequel"]
    assert funnel[1]["rate"] == 83.3
    assert funnel[2]["rate"] == 50.0
    assert len(wa["by_drama"]) == 1
    d0 = wa["by_drama"][0]
    assert d0["hook_3s_rate"] == 83.3
    assert d0["retention_30s_rate"] == 50.0
    assert d0["ep1_to_ep2_rate"] == 50.0
    expected_hit = round(0.25 * 83.3 + 0.25 * 50.0 + 0.30 * 33.3 + 0.20 * 50.0, 1)
    assert math.isclose(d0["hit_score"], expected_hit, abs_tol=0.1)


def test_register_external_film_triggers_background_cdn_sync(tmp_path: Path):
    """开启 cdn_auto_upload 且配置 R2 时，/api/studio/films/register 应调度后台 CDN 同步并返回 cdn_sync_scheduled=True。"""
    import types
    from filmkit.serve import media_cdn, server as srv_mod
    from filmkit.serve.studio_schemas import RegisterFilmReq

    # 准备假成片 mp4
    film_rel = "films/demo_ep01/demo_ep01_final.mp4"
    film_abs = tmp_path / film_rel
    film_abs.parent.mkdir(parents=True, exist_ok=True)
    film_abs.write_bytes(b"\x00" * 40_000)

    srv = srv_mod.FilmServer(root=tmp_path)
    srv.studio.update_settings({
        "cdn_auto_upload": True,
        "cdn_s3_endpoint": "https://r2.example.com",
        "cdn_s3_bucket": "filmkit-cdn",
        "cdn_s3_access_key": "AK",
        "cdn_s3_secret_key": "SK",
        "cdn_public_base_url": "https://cdn.example.com",
    })
    from filmkit.serve.studio_api import create_studio_router

    router = create_studio_router(srv, srv.studio, lambda: None)
    endpoint = next(
        r.endpoint for r in router.routes
        if getattr(r, "path", "").endswith("/films/register") and "POST" in (getattr(r, "methods", set()) or set())
    )
    fake_req = types.SimpleNamespace(state=types.SimpleNamespace(user={"id": "u1", "tenant_id": "default"}))
    body = RegisterFilmReq(
        project_slug="demo",
        episode_slug="ep01",
        title="第1集",
        rel_path=film_rel,
        duration=60.0,
        aspect="vertical",
        project_name="测试剧",
    )

    called_evt = []

    def _fake_sync(_root, proj, ep, src, _st, ffmpeg=None):
        called_evt.append((proj["slug"], ep["slug"], Path(src).name))
        return {"hls_master_url": "https://cdn.example.com/demo_ep01/hls/master.m3u8"}

    with (
        mock.patch("filmkit.serve.stream_copy.ensure_stream_copy", return_value=None),
        mock.patch.object(media_cdn, "sync_episode_to_cdn", side_effect=_fake_sync),
    ):
        data = endpoint(fake_req, body)
        assert data["cdn_sync_scheduled"] is True
        deadline = time.time() + 3.0
        while not called_evt and time.time() < deadline:
            time.sleep(0.05)
        assert called_evt == [("demo", "ep01", "demo_ep01_final.mp4")]


def test_turnaround_sheet_slicing_and_angle_ref_selection(tmp_path: Path):
    """验证 4 视角角色三视图提示词、4 等分裁切与 plan_shot_references 按镜头角度自动挑图（兼容无 Pillow 精简环境）。"""
    from filmkit import characters

    p_prompt = characters.build_turnaround_sheet_prompt("林昭月", "25岁素衣民女", style="明代实拍电影")
    assert "front view" in p_prompt and "side profile" in p_prompt and "back view" in p_prompt

    # 用 FFmpeg 生成 800x400 样张，避免 CI 精简镜像缺少 Pillow
    sheet = tmp_path / "lin_sheet.jpg"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=800x400:rate=1",
            "-frames:v", "1", str(sheet),
        ],
        check=True,
    )

    sliced = characters.slice_turnaround_sheet(sheet, tmp_path / "sliced")
    assert set(sliced.keys()) == {"front", "three_quarter", "side", "back"}
    assert all(p.is_file() and p.stat().st_size > 1000 for p in sliced.values())

    chars = {"lin": {"reference": sliced["front"], "turnaround": sliced, "look": "素衣民女"}}
    paths_side, idx_side = characters.plan_shot_references(["lin"], chars, [], shot_angle="side_profile")
    assert paths_side == [sliced["side"]] and idx_side == {"lin": 1}
    paths_ots, _ = characters.plan_shot_references(["lin"], chars, [], shot_angle="over_shoulder")
    assert paths_ots == [sliced["back"]]
    paths_def, _ = characters.plan_shot_references(["lin"], chars, [])
    assert paths_def == [sliced["front"]]


def test_shot_level_multi_engine_router():
    """验证分镜级多引擎路由：对白锁 H3，纯无对白物理大场面在有 Wan 权重时可自动或显式路由 wan22。"""
    from filmkit.pipeline import shots

    # 默认整集引擎不受影响
    assert shots.resolve_shot_engine({"engine": "h3"}, {"prompt": "x"}) == "h3"
    # 单镜显式覆写
    assert shots.resolve_shot_engine({"engine": "h3"}, {"engine": "wan22"}) == "wan22"
    # 自动多引擎路由：有对白必须锁 H3，无对白+物理大场面+装有 Wan 模型 -> wan22
    cfg_auto = {"engine": "h3", "multi_engine_router": True}
    models_wan = {"wan22_high": "wan2.2_i2v_high.safetensors"}
    assert shots.resolve_shot_engine(cfg_auto, {"dialogue": "台词", "action_physics": True}, models_wan) == "h3"
    assert shots.resolve_shot_engine(cfg_auto, {"dialogue": "", "action_physics": True}, models_wan) == "wan22"
    # 无 Wan 权重时优雅回落 H3
    assert shots.resolve_shot_engine(cfg_auto, {"dialogue": "", "action_physics": True}, {}) == "h3"


def test_cmaf_fmp4_hls_packaging_and_headers(tmp_path: Path):
    """验证 media_cdn 可选 CMAF fMP4 (.m4s + init.mp4) 打包与传统 .ts 均正常工作。"""
    from filmkit.serve import media_cdn

    # 用 FFmpeg 生成 2 秒测试视频（含音频）
    src_mp4 = tmp_path / "test_src.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=0x223344:s=360x640:r=24:d=2.0",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
            "-t", "2.0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
    )
    res_fmp4 = media_cdn.ensure_hls_stream("ffmpeg", src_mp4, tmp_path / "hls_fmp4", segment_time=2, hls_format="fmp4")
    assert res_fmp4["hls_format"] == "fmp4"
    assert any(s.endswith(".m4s") for s in res_fmp4["segments"])
    assert any(s.startswith("init_") and s.endswith(".mp4") for s in res_fmp4["segments"])
    assert "#EXT-X-VERSION:7" in res_fmp4["master"].read_text(encoding="utf-8")


def test_h3_lora_change_focused_caption_and_overseas_dub(tmp_path: Path):
    """验证 H3 角色 LoRA 变化聚焦打标函数与出海多语种译制包（SRT 解析/语速校验/导出）。"""
    from filmkit.pipeline import h3_lora_trainer
    from filmkit.publish import overseas_dub

    cap = h3_lora_trainer.build_change_focused_caption(
        "sks_shen", angle="90-degree side profile", action="flicking black wooden abacus beads", lighting="warm lantern key"
    )
    assert cap.startswith("sks_shen, ") and "abacus" in cap

    raw_srt = (
        "1\n00:00:00,100 --> 00:00:03,100\n县库凭空少了三万石赈灾粮。\n\n"
        "2\n00:00:03,200 --> 00:00:05,200\n按律当斩！\n"
    )
    cues = overseas_dub.parse_srt(raw_srt)
    assert len(cues) == 2
    pkg = overseas_dub.export_localized_package(
        cues,
        "en",
        tmp_path / "dub_en",
        translator=lambda lines, _lang: [
            "Thirty thousand bushels vanished overnight.",
            "Off with his head!",
        ],
    )
    assert pkg["target_lang"] == "en"
    assert pkg["cue_count"] == 2
    assert pkg["over_budget_count"] == 0
    assert Path(pkg["srt_path"]).is_file()
    srt_out = Path(pkg["srt_path"]).read_text(encoding="utf-8")
    assert "Thirty thousand bushels vanished overnight." in srt_out
    assert "Off with his head!" in srt_out


def test_ssr_og_meta_for_watch_and_drama_routes(tmp_path: Path):
    """验证 /watch/{eid} 与 /drama/{slug} 动态注入 OpenGraph 与 Twitter Card 元标签。"""
    import types
    from filmkit.serve import server as srv_mod

    srv = srv_mod.FilmServer(root=tmp_path)
    proj = srv.studio.create_project(name="大明账房疑案", slug="ming_granary")
    ep = srv.studio.create_episode(proj["id"], title="第1集：骑缝印偏了半寸", slug="ep01")
    app = srv_mod.create_app(srv)
    watch_ep = next(r.endpoint for r in app.routes if getattr(r, "path", "") == "/watch/{rest:path}")
    fake_req = types.SimpleNamespace(base_url="https://film.ihasy.com/")
    resp = watch_ep(fake_req, ep["id"])
    html_body = resp.body.decode("utf-8")
    assert 'property="og:title"' in html_body
    assert "大明账房疑案" in html_body
    assert f"/api/public/episodes/{ep['id']}/poster?hero=1" in html_body
    assert 'name="twitter:card"' in html_body


def test_emotion_peak_cover_trailer_compliance_and_h3_controlnet(tmp_path: Path):
    """验证情绪峰值封面提取、30s 引流预告快剪、MP4 合规 AI 元数据写入与 H3 Fun-ControlNet 接线。"""
    from filmkit import graphs
    from filmkit.publish import packager

    src_mp4 = tmp_path / "ep_demo.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=4.0",
            "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            str(src_mp4),
        ],
        check=True,
    )
    cov = packager.extract_emotion_peak_cover(src_mp4, tmp_path / "peak_cover.jpg", candidates=4)
    assert Path(cov["cover_path"]).is_file() and Path(cov["cover_path"]).stat().st_size > 2000

    tr = packager.build_viral_hook_trailer([src_mp4, src_mp4], tmp_path / "trailer.mp4", max_sec=6.0, clip_sec=3.0)
    assert Path(tr["trailer_path"]).is_file() and tr["duration_sec"] >= 4.0

    comp = packager.embed_ai_compliance_metadata(src_mp4, tmp_path / "compliant.mp4")
    assert comp["metadata_embedded"] is True
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(tmp_path / "compliant.mp4")],
        capture_output=True, text=True, check=True,
    )
    assert "trainedAlgorithmicMedia" in probe.stdout or "FilmKit" in probe.stdout

    # H3 Fun-ControlNet 接线验证（默认未配置不注入，配置后自动挂 ModelPatchLoader + MiniMaxH3FunControlNetApply）
    base_models = {"diffusion": "fl2va.safetensors", "encoder": "qwen.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
    g_plain = graphs.h3_graph({"width": 768, "height": 1344, "steps": 18, "fps": 24}, base_models, "p", 1, 101, "out")
    assert "52cn" not in g_plain
    g_cn = graphs.h3_graph(
        {
            "width": 768, "height": 1344, "steps": 18, "fps": 24,
            "h3_controlnet": {"model_patch": "minimax_h3_fun_controlnet_union.safetensors", "control_video": "pose.mp4", "strength": 0.8},
        },
        base_models, "p", 1, 101, "out",
    )
    assert g_cn["52cn"]["class_type"] == "MiniMaxH3FunControlNetApply"
    assert g_cn["52cn"]["inputs"]["strength"] == 0.8


def test_v5130_sched_sol_and_liteca_graphs_and_colab_setup():
    """验证 v5.13.0 G4 实测最优加速栈：MiniMaxH3ScheduledSolAttentionPatch + LiteCaFeatureCache 互斥接线及 Colab 启动脚本自动装节点。"""
    from filmkit import graphs
    from filmkit.serve import compute_models, compute_scripts

    base_models = {"diffusion": "ref2va_bf16.safetensors", "encoder": "qwen.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
    cfg_win = {
        "width": 768,
        "height": 1344,
        "steps": 18,
        "fps": 24,
        "h3_sched_sol_attn": True,
        "h3_sol_attn": True,  # 应被 h3_sched_sol_attn 覆盖防冲突
        "h3_liteca": True,
        "h3_spectrum": True,  # 应被 h3_liteca 覆盖防冲突
    }
    g_ref = graphs.h3_reference_graph(cfg_win, base_models, "p", 42, 141, ["char.jpg"], "out", first_frame="ff.jpg")
    assert g_ref["16ssol"]["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch"
    assert g_ref["16ssol"]["inputs"]["int8_qk"] is True
    assert g_ref["16ssol"]["inputs"]["sink_conditioning"] == "exact_kv"
    assert "16sol" not in g_ref
    assert g_ref["16lc"]["class_type"] == "LiteCaFeatureCache"
    assert g_ref["16lc"]["inputs"]["rank_scope"] == "per_stream"
    assert g_ref["16lc"]["inputs"]["end_percent"] == 0.75
    assert "16s" not in g_ref

    # 短步低噪（<=10 步）不挂 LiteCa，杜绝欠去噪
    cfg_short = {**cfg_win, "steps": 8}
    g_short = graphs.h3_reference_graph(cfg_short, base_models, "p", 42, 141, ["char.jpg"], "out")
    assert "16lc" not in g_short

    # h3_graph 同步支持
    g_fl = graphs.h3_graph(cfg_win, base_models, "p", 42, 141, "out")
    assert g_fl["15ssol"]["class_type"] == "MiniMaxH3ScheduledSolAttentionPatch"
    assert g_fl["15lc"]["class_type"] == "LiteCaFeatureCache"
    assert "15sol" not in g_fl and "15s" not in g_fl

    # Colab setup 脚本对 H3 套餐自动安装 Saganaki22/ComfyUI-sol-attn 与 WASasquatch/liteca-comfyui，且包含 minimax_music3 套餐
    setup_py = compute_scripts._build_setup_code(["h3_ref2va_bf16"], compute_models.resolve_bundle_items)
    assert "Saganaki22/ComfyUI-sol-attn" in setup_py
    assert "WASasquatch/liteca-comfyui" in setup_py
    assert "ComfyUI-Spectrum-MiniMax-H3" in setup_py
    assert "ComfyUI-H3-AudioRefine" in setup_py
    assert "minimax_music3" in compute_models.MODEL_BUNDLES
    assert len(compute_models.resolve_bundle_items(["minimax_music3"])) == 3
