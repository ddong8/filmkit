#!/usr/bin/env python3
"""v15 全平台工程化优化回归测试（覆盖 P0/P1/P2 全部新增能力与负向边界用例）：
1) ComfyClient.ensure_model_clean 跨模型切显存（严守 R-NO-FREE-BUSY-BACKEND）
2) Colab 热卡免重启增量补装模型 (/install-models) 与控制通道 AST 校验
3) 远端 CUDA GPU 真人锁脸 (/face-lock) + 自动降级本地 + 全引擎锁脸钩子
4) 原生音频 ASR 听写质检 + 热卡自动重抽 + fail-open
5) 剧情确认门禁（增删改排分镜自动清零 story_confirmed；选候选/试听不误清）
6) Scheduler 默认 upscale=False 与 CLI --proxy + --upscale 互斥保护
7) Studio SeedVR2 长镜分段防 OOM 超分 + 原音轨无损回挂
8) 视频号 LLM 分支与模板分支确定性「完整」结局兜底
9) verify.py 负向实测：黑屏 >10% 拦截、音轨截断 >1s 拦截、定格 >=2s 警告
10) 单集成本台账/预算警戒、剧集接触表质检接口、SQLite 在线热备份与通用系列编排器 dry-run
"""
from __future__ import annotations

import ast
import base64
import http.cookiejar
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.comfy import ComfyClient
from filmkit.pipeline import audio_sync, face_lock, shots as shots_mod, verify as verify_mod
from filmkit.publish import packager
from filmkit.serve import compute, engines
from filmkit.serve.scheduler import Scheduler
from filmkit.serve.server import FilmServer
from filmkit.serve.store import TaskStore
from filmkit.serve.studio_store import StudioStore


def _make_test_mp4(ff: str, dst: Path, dur: float = 2.0, *, black: bool = False, freeze: bool = False,
                   audio_dur: float | None = None, w: int = 320, h: int = 180) -> Path:
    a_dur = dur if audio_dur is None else audio_dur
    if black:
        v_src = f"color=c=black:s={w}x{h}:r=24:d={dur}"
    elif freeze:
        v_src = f"color=c=0x224466:s={w}x{h}:r=24:d={dur}"
    else:
        v_src = f"testsrc2=s={w}x{h}:r=24:d={dur}"
    cmd = [ff, "-y", "-v", "error", "-f", "lavfi", "-i", v_src]
    if a_dur > 0:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={a_dur}"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-t", str(dur), str(dst)]
    else:
        cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", str(dst)]
    subprocess.run(cmd, check=True)
    return dst


def test_comfy_ensure_model_clean_respects_busy():
    c = ComfyClient("http://127.0.0.1:9999")
    free_calls = []
    busy_flag = [False]
    c.free = lambda *a, **k: (free_calls.append(1), setattr(c, "_active_model_key", ""), True)[-1]
    c.busy = lambda: busy_flag[0]

    assert c.ensure_model_clean("gen:ref2va_bf16") is False
    assert len(free_calls) == 0
    # 同模型不重复清显存
    assert c.ensure_model_clean("gen:ref2va_bf16") is False
    assert len(free_calls) == 0
    # 后端正忙时严禁调 /free
    busy_flag[0] = True
    assert c.ensure_model_clean("gen:fl2va_bf16") is False
    assert len(free_calls) == 0
    # 后端空闲切重型模型时主动清一次
    busy_flag[0] = False
    assert c.ensure_model_clean("gen:fl2va_bf16") is True
    assert len(free_calls) == 1
    assert c.ensure_model_clean("upscale:seedvr2_7b_fp16") is True
    assert len(free_calls) == 2
    print("[PASS] ComfyClient.ensure_model_clean respects busy & frees on model switch")


def test_compute_hot_install_and_remote_facelock(tmp: Path, ff: str):
    # 1) 验证控制端脚本 AST 含 /install-models 与 /face-lock
    launch_code = compute._build_launch_code("tok_v15", with_indextts=False, dual_worker=True)
    ast.parse(launch_code)
    assert "/install-models" in launch_code and "/face-lock" in launch_code

    sample_mp4 = _make_test_mp4(ff, tmp / "fl_in.mp4", dur=1.2)
    sample_jpg = tmp / "face_src.jpg"
    subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=160x160:d=0.1", "-frames:v", "1", str(sample_jpg)], check=True)
    mp4_bytes = sample_mp4.read_bytes()

    calls = {"install": [], "facelock": []}

    class _MockCtrl(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            if self.headers.get("Authorization") != "Bearer tok_v15":
                self.send_response(401)
                self.end_headers()
                return
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or "0")).decode("utf-8"))
            if self.path == "/install-models":
                calls["install"].append(body)
                resp = {"ok": True, "installed": [{"file": x[2], "gb": 16.5, "cached": False} for x in body["items"]]}
            elif self.path == "/face-lock":
                calls["facelock"].append({"n_targets": len(body.get("targets") or []), "model": body.get("swapper_model")})
                resp = {
                    "ok": True,
                    "video_b64": base64.b64encode(mp4_bytes).decode("ascii"),
                    "meta": {"applied": True, "backend": "remote_gpu", "labels": ["苏轼"]},
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(resp).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = HTTPServer(("127.0.0.1", 0), _MockCtrl)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        ctrl_url = f"http://127.0.0.1:{port}"
        st = StudioStore(tmp / "c_studio.db")
        mgr = compute.ColabComputeManager(tmp, st)
        with mgr._lock:
            mgr._state.update({
                "status": "ready",
                "control_url": ctrl_url,
                "control_token": "tok_v15",
                "models": ["h3_bf16", "h3_ref2va_bf16"],
            })
        res = mgr.install_models("seedvr2_fp16")
        assert res["ok"] is True and res["via"] == "control_channel"
        assert "seedvr2_fp16" in res["models"]
        assert len(calls["install"]) == 1 and len(calls["install"][0]["items"]) == 2
        assert mgr.get_control_channel() == (ctrl_url, "tok_v15")

        # 2) 远端 GPU 锁脸测试
        fl_out = tmp / "fl_out.mp4"
        out_p, meta = face_lock.lock_video_faces(
            sample_mp4, fl_out,
            targets=[{"source": sample_jpg, "label": "苏轼", "mode": "one"}],
            settings={"face_lock_backend": "auto", "_compute_control_url": ctrl_url, "_compute_control_token": "tok_v15"},
        )
        assert meta["applied"] is True and meta["backend"] == "remote_gpu"
        assert meta.get("color_match") is True
        assert out_p.is_file() and out_p.stat().st_size > 10_000 and vid.mp4_valid(out_p, ff)
        assert len(calls["facelock"]) == 1
        st.close()
    finally:
        srv.shutdown()
        srv.server_close()
    print("[PASS] Hot /install-models & remote GPU /face-lock verified")


def test_audio_asr_qc_and_reroll(tmp: Path, ff: str):
    clip = _make_test_mp4(ff, tmp / "asr_clip.mp4", dur=1.5)
    # 1) 通过场景
    r_ok = audio_sync.evaluate_shot_audio(
        clip, "苏轼：停薪贬到黄州，每天只敢花一百五。",
        settings={"asr_qc_enabled": True, "asr_qc_min_ratio": 0.85},
        ffmpeg=ff,
        asr_caller=lambda _p, _l: {"spoken_text": "停薪贬到黄州，每天只敢花一百五。", "complete": True, "accent_issues": "无", "match_ratio": 1.0},
    )
    assert r_ok["passed"] is True and r_ok["skipped"] is False and r_ok["match_ratio"] == 1.0

    # 2) 吞字+口音异常拦截
    r_bad = audio_sync.evaluate_shot_audio(
        clip, "停薪贬到黄州，每天只敢花一百五。",
        settings={"asr_qc_enabled": True, "asr_qc_min_ratio": 0.85},
        ffmpeg=ff,
        asr_caller=lambda _p, _l: {"spoken_text": "停薪贬到黄州", "complete": False, "missing": "每天只敢花一百五", "accent_issues": "东北腔较重", "match_ratio": 0.45},
    )
    assert r_bad["passed"] is False and len(r_bad["issues"]) >= 2
    reroll_p = audio_sync.build_audio_reroll_prompt("Base prompt", r_bad)
    assert "[Audio Reroll Fix]" in reroll_p and "Mandarin" in reroll_p

    # 3) shots.generate_shot ASR 不通过触发热卡自动重抽
    asr_calls = []

    def _fake_asr(_p, _l):
        asr_calls.append(1)
        if len(asr_calls) == 1:
            return {"spoken_text": "停薪贬到", "complete": False, "accent_issues": "含糊", "match_ratio": 0.4}
        return {"spoken_text": "停薪贬到黄州，每天只敢花一百五。", "complete": True, "accent_issues": "无", "match_ratio": 1.0}

    submitted = []

    class _FakeClient:
        def has_node(self, _n):
            return False

        def ensure_model_clean(self, _k):
            return False

        def submit(self, g):
            submitted.append(g)
            return f"pid_{len(submitted)}"

        def wait(self, pid, timeout=60, **kw):
            return {"outputs": {"1": {"videos": [{"filename": f"{pid}.mp4", "type": "output"}]}}}

        def outputs(self, entry, kinds=("videos",)):
            return entry["outputs"]["1"]["videos"]

        def download(self, _ref, dest):
            Path(dest).write_bytes(clip.read_bytes())

    out_gen = tmp / "gen_asr_reroll.mp4"
    shots_mod.generate_shot(
        _FakeClient(),
        {"title": "t", "engine": "h3", "width": 768, "height": 1344, "fps": 24, "steps": 12,
         "timeout_generate": 60, "vlm_qc_enabled": False, "asr_qc_enabled": True, "vlm_qc_max_retries": 1},
        {"diffusion": "h3.safetensors", "encoder": "enc.safetensors", "video_vae": "vae.safetensors", "audio_vae": "avae.safetensors"},
        1,
        {"prompt": "Test shot", "dialogue": "苏轼：停薪贬到黄州，每天只敢花一百五。"},
        61, out_gen, ffmpeg=ff, asr_qc_caller=_fake_asr,
    )
    assert len(submitted) == 2 and len(asr_calls) == 2 and out_gen.is_file()
    print("[PASS] ASR QC evaluate_shot_audio & hot-GPU reroll verified")


def test_story_confirmed_invalidation(tmp: Path):
    st = StudioStore(tmp / "story_gate.db")
    p = st.create_project("测试剧", "t_gate")
    ep = st.create_episode(p["id"], "第1集", "ep01")
    s1 = st.add_shot(ep["id"], dialogue="你好", prompt="shot 1")
    s2 = st.add_shot(ep["id"], dialogue="再见", prompt="shot 2")

    # 确认剧情后：仅改 active_candidate_id / tts_preview_path 不应误清确认
    st.confirm_episode_story(ep["id"], True)
    assert st.get_episode(ep["id"])["story_confirmed"] is True
    st.update_shot(s1["id"], tts_preview_path="assets/tts.mp3")
    assert st.get_episode(ep["id"])["story_confirmed"] is True

    # 改对白 -> 必须自动清零
    st.update_shot(s1["id"], dialogue="改过的台词")
    assert st.get_episode(ep["id"])["story_confirmed"] is False

    # 新增分镜 -> 清零
    st.confirm_episode_story(ep["id"], True)
    s3 = st.add_shot(ep["id"], dialogue="第三镜", prompt="shot 3")
    assert st.get_episode(ep["id"])["story_confirmed"] is False

    # 调整分镜顺序 -> 清零
    st.confirm_episode_story(ep["id"], True)
    st.reorder_shots(ep["id"], [s2["id"], s1["id"], s3["id"]])
    assert st.get_episode(ep["id"])["story_confirmed"] is False

    # 删除分镜 -> 清零
    st.confirm_episode_story(ep["id"], True)
    st.delete_shot(s3["id"])
    assert st.get_episode(ep["id"])["story_confirmed"] is False
    st.close()
    print("[PASS] R-STORY-BEFORE-UPSCALE invalidation on add/update/reorder/delete verified")


def test_scheduler_upscale_default_and_proxy_guard(tmp: Path):
    ts = TaskStore(tmp / "q.db")
    sched = Scheduler(ts, tmp, vram_check=False)
    # 没写 upscale 字段的 external 静态图任务不再误判需要 ComfyUI，非 external 任务默认 upscale=False 不虚高峰值
    t_h3 = {"config_text": "engine: h3\nshots:\n  - prompt: a\n"}
    assert sched._est_peak(t_h3) < 20.0  # H3=19.5，而不是超分的 20.3
    t_h3_up = {"config_text": "engine: h3\nupscale: true\nshots:\n  - prompt: a\n"}
    assert sched._est_peak(t_h3_up) >= 20.0
    ts.close()

    # 检查 make_film.py 强制 --proxy 禁用超分
    mf_src = (ROOT / "make_film.py").read_text(encoding="utf-8")
    assert "and not args.no_upscale and not args.proxy" in mf_src
    print("[PASS] Scheduler default upscale=False & CLI --proxy upscale guard verified")


def test_studio_segmented_seedvr2_upscale(tmp: Path, ff: str):
    long_clip = _make_test_mp4(ff, tmp / "long_6s.mp4", dur=6.0, w=320, h=180)
    up_stub = _make_test_mp4(ff, tmp / "up_stub.mp4", dur=3.0, w=1920, h=1080)
    submits = []

    class _FakeSrClient:
        def ensure_model_clean(self, _k):
            return True

        def upload(self, p):
            return {"name": Path(p).name}

        def submit(self, g):
            submits.append(g)
            return f"sr_{len(submits)}"

        def wait(self, pid, timeout=2400):
            return {"outputs": {"9": {"videos": [{"filename": f"{pid}.mp4", "type": "output"}]}}}

        def outputs(self, entry, kinds=("videos",)):
            return entry["outputs"]["9"]["videos"]

        def download(self, _ref, dest):
            Path(dest).write_bytes(up_stub.read_bytes())

    out_sr = tmp / "out_seg_1080p.mp4"
    with mock.patch("filmkit.graphs.resolve_all", return_value=({"upscale": "seedvr2_7b_fp16.safetensors", "upscale_vae": "ema_vae_fp16.safetensors"}, [])), \
         mock.patch("filmkit.graphs.seedvr2_graph", return_value={"1": {}}):
        _, tag = engines.upscale_clip_via_seedvr2(
            long_clip,
            {"upscale_res": 1080, "upscale_model": "7b_fp16", "upscale_segment_frames": 72},
            out_sr,
            client=_FakeSrClient(),
        )
    assert len(submits) == 2, f"expected 2 segments for 144 frames / 72, got {len(submits)}"
    assert "seedvr2:" in tag and out_sr.is_file()
    ffp = vid.find_ffprobe(ff)
    assert vid.has_audio(out_sr, ff, ffp), "segmented upscale lost original audio!"
    print("[PASS] Studio segmented SeedVR2 upscale (2 segments + lossless audio remux) verified")


def test_weixin_copy_deterministic_complete_guard():
    # 1) LLM 返回漏掉「完整」且含高敏词，sanitize_weixin_copy 必须确定性清洗并补齐完整结局说明
    t, d, tags, removed = packager.sanitize_weixin_copy(
        "第1集：大结局爆笑日常（1080p纯净版）",
        "一段有趣的黄州生活片段，看完心情舒畅。",
        ["短剧", "AI", "生活日常"],
    )
    assert "第1集" not in t and "大结局" not in t and "1080p" not in t
    assert "完整" in d
    assert "短剧" in removed and "AI影像" in tags

    # 2) 验证 generate_platform_copy 的 LLM 分支同样确定性包含「完整」
    fake_llm_json = json.dumps({
        "weixin_channels": {
            "title": "黄州炖肉日常",
            "description": "今天花一百五十文买肉慢慢炖，香气扑鼻。",
            "tags": ["AI", "美食日常"],
        }
    }, ensure_ascii=False)
    fake_resp = mock.MagicMock()
    fake_resp.__enter__.return_value.read.return_value = json.dumps({
        "candidates": [{"content": {"parts": [{"text": fake_llm_json}]}}]
    }).encode("utf-8")
    with mock.patch("scripts.gen_storyboard._api_key", return_value="fake-key"), \
         mock.patch("scripts.gen_storyboard.rank_gemini_models", return_value=["gemini-2.5-flash"]), \
         mock.patch("urllib.request.urlopen", return_value=fake_resp):
        res = packager.generate_platform_copy(
            {"name": "苏东坡黄州打工日记"},
            {"title": "第1集", "story_text": "黄州炖肉"},
            [],
            ["weixin_channels"],
            {"llm_provider": "gemini"},
        )
    assert res["weixin_channels"]["source"] == "llm"
    assert "完整" in res["weixin_channels"]["description"]
    print("[PASS] Weixin Channels LLM & rule-fallback deterministic completeness guard verified")


def test_verify_negative_cases(tmp: Path, ff: str):
    ffp = vid.find_ffprobe(ff)
    # 1) 正常片通过
    good = _make_test_mp4(ff, tmp / "v_good.mp4", dur=2.5, audio_dur=2.5)
    ok, errs, _ = verify_mod.verify(good, ff, ffp)
    assert ok is True and not errs, f"expected pass, got errs={errs}"

    # 2) 全黑画面 >10% 拦截
    blk = _make_test_mp4(ff, tmp / "v_black.mp4", dur=2.5, black=True, audio_dur=2.5)
    ok_b, errs_b, _ = verify_mod.verify(blk, ff, ffp)
    assert ok_b is False and any("全黑" in e for e in errs_b), f"expected black fail, got {ok_b} {errs_b}"

    # 3) 音轨截断 (>1s 短于视频) 拦截
    trunc = _make_test_mp4(ff, tmp / "v_trunc.mp4", dur=3.5, audio_dur=1.2)
    ok_t, errs_t, _ = verify_mod.verify(trunc, ff, ffp)
    assert ok_t is False and any("音轨截断" in e for e in errs_t), f"expected audio trunc fail, got {ok_t} {errs_t}"

    # 4) 连续定格 >=2s 告警
    frz = _make_test_mp4(ff, tmp / "v_freeze.mp4", dur=3.0, freeze=True, audio_dur=3.0)
    ok_f, _, warns_f = verify_mod.verify(frz, ff, ffp)
    assert ok_f is True and any("静止" in w for w in warns_f), f"expected freeze warning, got {warns_f}"
    print("[PASS] verify.py negative cases (black fail, audio trunc fail, freeze warning, clean pass) verified")


def test_analytics_qc_panel_backup_and_series_runner(tmp: Path, ff: str):
    srv_root = tmp / "srv"
    srv_root.mkdir()
    srv = FilmServer(srv_root, port=0, workers=1, vram_check=False, auth_password="pw", log=lambda *a, **k: None)
    srv.start()
    th = threading.Thread(target=srv.run_forever, daemon=True)
    th.start()
    time.sleep(0.35)
    base = f"http://127.0.0.1:{srv.port}"
    try:
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

        def _req(path: str, method: str = "GET", payload: dict | None = None):
            data = json.dumps(payload).encode("utf-8") if payload is not None else None
            hdrs = {"Content-Type": "application/json"} if data else {}
            req = urllib.request.Request(base + path, data=data, headers=hdrs, method=method)
            with op.open(req, timeout=15) as r:
                return r.status, r.read()

        _req("/api/login", "POST", {"password": "pw"})

        # 设置月度/CU 警戒线并写入分集用量
        _req("/api/studio/settings", "PUT", {"monthly_budget_usd": 1.0, "daily_cu_limit": 5.0})
        proj = srv.studio.list_projects()[0]
        ep = srv.studio.list_episodes(proj["id"])[0]
        clip_rel = f"assets/{proj['slug']}_{ep['slug']}/s01.mp4"
        clip_abs = srv_root / clip_rel
        clip_abs.parent.mkdir(parents=True, exist_ok=True)
        _make_test_mp4(ff, clip_abs, dur=1.5)
        sh = srv.studio.add_shot(ep["id"], dialogue="测试台词", prompt="test")
        srv.studio.add_shot_candidate(sh["id"], path=clip_rel, kind="clip", source="comfy_h3+fl+seedvr2:7b_fp16")
        srv.studio.record_usage(
            action="shot_i2v", engine="comfy_h3", model="h3_bf16", target_id=sh["id"],
            project_id=proj["id"], episode_id=ep["id"], duration_ms=12000, status="ok",
            est_cost_usd=1.25, compute_units=6.5,
        )

        # 1) 验证单集成本与预算告警
        code, raw = _req("/api/studio/analytics?limit=20")
        assert code == 200
        an = json.loads(raw.decode("utf-8"))
        assert len(an["by_episode"]) == 1 and an["by_episode"][0]["episode_id"] == ep["id"]
        assert an["budget"]["month_over_budget"] is True and an["budget"]["day_over_cu"] is True

        # 2) 验证剧集接触表质检接口
        code_q, raw_q = _req(f"/api/studio/episodes/{ep['id']}/qc-summary?rebuild=true")
        assert code_q == 200
        qc = json.loads(raw_q.decode("utf-8"))
        assert qc["totals"]["ready_clips"] == 1 and qc["totals"]["upscaled"] == 1 and qc["totals"]["face_locked"] == 1
        assert qc["contact_sheet_path"] and (srv_root / qc["contact_sheet_path"]).is_file()

        # 3) 验证 SQLite 零停机在线热备份下载
        code_b, raw_b = _req("/api/studio/storage/backup")
        assert code_b == 200 and raw_b[:15] == b"SQLite format 3"
        bk_chk = tmp / "downloaded_backup.db"
        bk_chk.write_bytes(raw_b)
        con = sqlite3.connect(str(bk_chk))
        cnt = con.execute("SELECT COUNT(*) FROM usage_logs").fetchone()[0]
        con.close()
        assert cnt >= 1
    finally:
        srv.stop()

    # 4) 验证通用多集热卡编排器 run_series_hot.py --dry-run
    manifest_p = tmp / "series.json"
    manifest_p.write_text(json.dumps({
        "series_slug": "demo_trilogy",
        "face_lock_enabled": True,
        "episodes": [
            {"slug": "ep01", "title": "第1集", "shots": [{"prompt": "a", "dialogue": "苏轼：你好"}]},
            {"slug": "ep02", "title": "第2集", "shots": [{"prompt": "b", "dialogue": ""}]},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    out = subprocess.check_output(
        [sys.executable, str(ROOT / "scripts" / "run_series_hot.py"), "--manifest", str(manifest_p), "--confirm-and-upscale", "--dry-run"],
        text=True,
    )
    plan = json.loads(out)
    assert plan["total_shots"] == 2 and plan["do_upscale"] is True and len(plan["stages"]) == 4
    print("[PASS] Per-episode analytics/budget, QC contact sheet, SQLite hot backup & run_series_hot dry-run verified")


def test_upscale_matte_blend_deoil_and_defaults(tmp: Path, ff: str):
    """验证超分去油高光抑制融合、独立去油滤镜、natural 高光滚落收口、wavelet 色彩校正与 GPEN 默认强度。"""
    from filmkit import graphs
    from filmkit.pipeline import face_lock
    from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore

    assert face_lock.DEFAULT_FACE_LOCK_ENHANCER_BLEND == 65
    assert DEFAULT_SETTINGS["face_lock_enhancer_blend"] == 65
    assert DEFAULT_SETTINGS["upscale_color_correction"] == "wavelet"
    assert DEFAULT_SETTINGS["upscale_matte_blend"] is False

    f_nat = vid.resolve_film_finish_filter("natural")
    assert f_nat and "curves=" in f_nat and "noise=" in f_nat and "contrast=1.015" not in f_nat and "vignette" not in f_nat, f_nat
    assert vid.resolve_film_finish_filter("matte") == f_nat

    g = graphs.seedvr2_graph({"upscale_res": 1080}, {"upscale": "seedvr2_7b_fp16.safetensors", "upscale_vae": "ema_vae.safetensors"}, "in.mp4", "pref")
    assert g["13"]["inputs"]["color_correction_method"] == "wavelet"

    # 验证 Studio 编译配置透传 color_correction 与 upscale_matte_blend
    st_db = tmp / "matte_studio.db"
    st = StudioStore(st_db)
    try:
        proj = st.create_project(name="MatteTest", slug="matte_test")
        ep = st.create_episode(proj["id"], title="EP1", slug="ep1", engine="h3")
        st.replace_episode_shots(ep["id"], [{"shot_type": "clip", "duration": 3.0, "prompt": "p", "dialogue": ""}])
        compiled, _ = st.compile_episode_config(tmp, ep["id"])
        assert compiled["color_correction"] == "wavelet"
        assert compiled["upscale_matte_blend"] is False
    finally:
        st.close()

    # 端到端真 FFmpeg 验证 blend_upscale_matte 与 apply_deoil_post（含非 16:9 尺寸如 288x504 -> 540x945 与无损保留音轨）
    fp = vid.find_ffprobe(ff)
    src_lo = tmp / "deoil_src_lo.mp4"
    sr_hi = tmp / "deoil_sr_hi.mp4"
    out_blend = tmp / "deoil_out_blend.mp4"
    out_post = tmp / "deoil_out_post.mp4"
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=288x504:rate=24:duration=1.2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(src_lo),
    ])
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=540x946:rate=24:duration=1.2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(sr_hi),
    ])
    vid.blend_upscale_matte(ff, src_lo, sr_hi, out_blend, ffprobe=fp, preset="ultrafast", threads=2)
    assert vid.mp4_valid(out_blend, ff, fp) and vid.has_audio(out_blend, ff, fp)
    assert vid.probe_resolution(out_blend, ff, fp) == (540, 946)

    vid.apply_deoil_post(ff, sr_hi, out_post, ffprobe=fp, preset="ultrafast", threads=2)
    assert vid.mp4_valid(out_post, ff, fp) and vid.has_audio(out_post, ff, fp)
    assert vid.probe_resolution(out_post, ff, fp) == (540, 946)
    print("[PASS] Upscale matte specular-suppression blend, standalone de-oil post & wavelet/GPEN defaults verified")


def main():
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v15_") as td:
        tmp = Path(td)
        test_comfy_ensure_model_clean_respects_busy()
        test_compute_hot_install_and_remote_facelock(tmp, ff)
        test_audio_asr_qc_and_reroll(tmp, ff)
        test_story_confirmed_invalidation(tmp)
        test_scheduler_upscale_default_and_proxy_guard(tmp)
        test_studio_segmented_seedvr2_upscale(tmp, ff)
        test_weixin_copy_deterministic_complete_guard()
        test_verify_negative_cases(tmp, ff)
        test_analytics_qc_panel_backup_and_series_runner(tmp, ff)
        test_upscale_matte_blend_deoil_and_defaults(tmp, ff)
    print("ALL_V15_FULL_PLATFORM_OPTIMIZATION_TESTS_PASSED")


if __name__ == "__main__":
    main()
