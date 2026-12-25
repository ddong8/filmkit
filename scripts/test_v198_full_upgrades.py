#!/usr/bin/env python3
"""v1.9.8 全量升级回归单测。

覆盖：
1) 多人镜头按人定向锁脸（apply_shot_face_lock：女主达标跳过，仅对低于阈值的配角做定向换脸）
2) 配角定妆照 5200K 光色自动拉齐主角（harmonize_portrait_to_anchor）
3) 平衡选片打分（balanced_candidate_score 与 production.pick_best：灵动自然 0.75+8.5 胜过呆滞 0.84+5.5）
4) 跨镜纯声学声纹一致性门禁（compute_voice_timbre_similarity：同音高共振峰通过、异声区拦截）
5) H3 推理提速档位解析（resolve_h3_speed_tier）与 bench_h3_speed_tier.py --dry-run
6) 常驻独立 GPU SSH 后端配置校验与安全断连
7) 端到端 HTTP 验证：单镜首尾裁帧 /trim、5 时刻动态连拍 /motion-strip、秒级快封 /fast-repack（含二封缓存命中）、
   整集跨镜声纹体检 /qc-audit (run_voice=True)、存储健康 /storage/health 与 /storage/cleanup（硬保护 filmkit-backups/）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import production as prod_mod, video as vid
from filmkit.pipeline import audio_sync, face_lock, vlm_qc
from filmkit.serve import compute as compute_mod, storage_gc
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import resolve_h3_speed_tier


def _http_json(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def _make_sample_clip(ff: str, out_mp4: Path, *, dur: float = 2.4, color: str = "0x305070", freq: int = 220) -> None:
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=24:d={dur}",
            "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=48000:duration={dur}",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", str(out_mp4),
        ],
        check=True,
    )


def test_selective_multi_person_face_lock() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v198_fl_") as td:
        tmp = Path(td)
        lead = tmp / "lead.jpg"
        costar = tmp / "bailu.jpg"
        clip = tmp / "two_shot.mp4"
        for p in (lead, costar, clip):
            p.write_bytes(b"0" * 1024)

        def _fake_sim(ref_p: Path, clip_p: Path, **kw):
            if Path(ref_p).name == "lead.jpg":
                return {"passed": True, "skipped": False, "similarity": 0.82, "method": "arcface_facefusion"}
            return {"passed": False, "skipped": False, "similarity": 0.44, "method": "arcface_facefusion"}

        captured_targets: list = []

        def _fake_lock(src, out, *, targets, **kw):
            captured_targets.extend(targets)
            Path(out).write_bytes(b"swapped_video")
            return Path(out), {"applied": True, "labels": [t["label"] for t in targets]}

        with mock.patch.object(vlm_qc, "compute_face_identity_similarity", side_effect=_fake_sim), \
             mock.patch.object(face_lock, "lock_video_faces", side_effect=_fake_lock):
            applied, meta = face_lock.apply_shot_face_lock(
                clip,
                [(lead, "女主"), (costar, "白露")],
                {"face_lock_enabled": True, "face_lock_skip_if_sim_ge": 0.75},
                log=lambda _m: None,
            )
            assert applied is True, meta
            assert len(captured_targets) == 1 and captured_targets[0]["label"] == "白露" and captured_targets[0]["position"] == 1
            assert len(meta.get("skipped_roles") or []) == 1 and meta["skipped_roles"][0]["label"] == "女主"

        # 两人均达标时直接跳过整个 FaceFusion 流程
        def _both_good(*a, **kw):
            return {"passed": True, "skipped": False, "similarity": 0.81, "method": "arcface_facefusion"}

        with mock.patch.object(vlm_qc, "compute_face_identity_similarity", side_effect=_both_good), \
             mock.patch.object(face_lock, "lock_video_faces", side_effect=AssertionError("should not swap")):
            applied2, meta2 = face_lock.apply_shot_face_lock(
                clip,
                [(lead, "女主"), (costar, "白露")],
                {"face_lock_enabled": True, "face_lock_skip_if_sim_ge": 0.75},
                log=lambda _m: None,
            )
            assert applied2 is False and meta2["reason"] == "native_sim_sufficient"
    print("[PASS] selective multi-person face-lock skips high-sim lead and swaps only low-sim co-star")


def test_portrait_harmonize_and_balanced_pick() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="test_v198_harm_") as td:
        tmp = Path(td)
        anchor = tmp / "lead_cool.png"
        costar = tmp / "costar_warm.png"
        out = tmp / "costar_harm.png"
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xDFDCE6:s=256x320:d=0.1", "-frames:v", "1", str(anchor)], check=True)
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xA88450:s=256x320:d=0.1", "-frames:v", "1", str(costar)], check=True)
        ref_before = vid.probe_portrait_yuv_stats(ff, anchor)
        tgt_before = vid.probe_portrait_yuv_stats(ff, costar)
        assert ref_before and tgt_before
        _, applied = vid.harmonize_portrait_to_anchor(ff, anchor, costar, out, strength=0.6)
        assert applied is True and out.is_file()
        tgt_after = vid.probe_portrait_yuv_stats(ff, out)
        assert tgt_after and abs(ref_before[0] - tgt_after[0]) < abs(ref_before[0] - tgt_before[0])

    # 平衡选片：生动表演(0.75 id + 8.5 perf) 应胜过僵硬呆脸(0.84 id + 5.5 perf)
    s_alive = vlm_qc.balanced_candidate_score(0.75, 7.8, 8.5)
    s_stiff = vlm_qc.balanced_candidate_score(0.84, 7.6, 5.5)
    assert s_alive > s_stiff, (s_alive, s_stiff)
    picked = prod_mod.pick_best([
        {"attempt": 0, "judge": {"passed": True, "primary_mean": 0.84}, "asr_ok": True, "vlm_ok": True,
         "vlm": {"overall_score": 7.6, "scores": {"performance": 5.5}}},
        {"attempt": 1, "judge": {"passed": True, "primary_mean": 0.75}, "asr_ok": True, "vlm_ok": True,
         "vlm": {"overall_score": 7.8, "scores": {"performance": 8.5}}},
    ])
    assert picked["attempt"] == 1
    # 防硬切跳景别反超：平滑中景(0.75 id, framing=6.5, style=7.5) 必须胜过突然切室内大头(0.79 id, framing=3.0, style=3.5)
    picked_steady = prod_mod.pick_best([
        {"attempt": 0, "judge": {"passed": False, "primary_mean": 0.75}, "asr_ok": True, "vlm_ok": False,
         "vlm": {"overall_score": 6.4, "scores": {"performance": 6.5, "framing": 6.5, "style": 7.5}}},
        {"attempt": 1, "judge": {"passed": False, "primary_mean": 0.79}, "asr_ok": True, "vlm_ok": False,
         "vlm": {"overall_score": 5.1, "scores": {"performance": 6.0, "framing": 3.0, "style": 3.5}}},
    ])
    assert picked_steady["attempt"] == 0, picked_steady
    print("[PASS] portrait 5200K anchor harmonization & balanced identity+performance candidate ranking verified")


def test_voice_timbre_consistency() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="test_v198_vsim_") as td:
        tmp = Path(td)
        a_same1 = tmp / "spk_a1.wav"
        a_same2 = tmp / "spk_a2.wav"
        b_diff = tmp / "spk_b.wav"
        # 用多谐波模拟不同声道共振峰的说话人
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.4*sin(2*PI*220*t)+0.25*sin(2*PI*660*t)+0.15*sin(2*PI*1320*t):s=16000:d=2.0", str(a_same1)], check=True)
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.35*sin(2*PI*230*t)+0.22*sin(2*PI*690*t)+0.14*sin(2*PI*1380*t):s=16000:d=2.0", str(a_same2)], check=True)
        subprocess.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "aevalsrc=0.45*sin(2*PI*110*t)+0.3*sin(2*PI*330*t)+0.2*sin(2*PI*3200*t):s=16000:d=2.0", str(b_diff)], check=True)
        r_same = audio_sync.compute_voice_timbre_similarity(ff, a_same1, a_same2)
        r_diff = audio_sync.compute_voice_timbre_similarity(ff, a_same1, b_diff)
        assert not r_same["skipped"] and not r_diff["skipped"]
        assert r_same["similarity"] > r_diff["similarity"] + 0.15, (r_same, r_diff)
        assert r_same["passed"] is True and r_diff["passed"] is False, (r_same, r_diff)
    print("[PASS] pure-stdlib MFCC13+YIN cross-shot voice timbre consistency gate verified")


def test_speed_tiers_and_ssh_gpu_config() -> None:
    assert resolve_h3_speed_tier({"h3_speed_tier": "quality"}) == (24, False, 0.10)
    assert resolve_h3_speed_tier({"h3_speed_tier": "balanced"}) == (18, False, 0.08)
    assert resolve_h3_speed_tier({"h3_speed_tier": "fast"}) == (16, False, 0.10)
    assert resolve_h3_speed_tier({"h3_speed_tier": "custom", "h3_steps": 22, "compute_h3_teacache": True, "compute_h3_teacache_thresh": 0.09}) == (22, True, 0.09)

    import importlib.util
    spec = importlib.util.spec_from_file_location("bench_h3", ROOT / "scripts" / "bench_h3_speed_tier.py")
    assert spec and spec.loader
    bm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bm)
    if (ROOT / "scripts" / "productions" / "render_auction_reveal_h3.py").is_file():
        res = bm.run_benchmark(str(ROOT / "scripts" / "productions" / "render_auction_reveal_h3.py"), 2, dry_run=True)
        assert res["dry_run"] is True and res["tiers"]["balanced"]["teacache"] is False and res["tiers"]["quality"]["teacache"] is False

    with tempfile.TemporaryDirectory(prefix="test_v198_ssh_") as td:
        mgr = compute_mod.ColabComputeManager(Path(td), studio=None)
        try:
            mgr._start_ssh_tunnel({"compute_ssh_host": ""})
            raise AssertionError("empty host should raise")
        except RuntimeError as exc:
            assert "compute_ssh_host" in str(exc)
    print("[PASS] H3 speed tiers, benchmark dry-run & SSH GPU provider validation verified")


def test_studio_trim_motion_fast_repack_and_storage_gc() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="test_v198_e2e_") as td:
        root = Path(td)
        (root / "configs").mkdir()
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            _, pr = _http_json(f"{base}/api/studio/projects", "POST", {"name": "全改实测", "aspect": "vertical"})
            p = pr["project"]
            _, er = _http_json(f"{base}/api/studio/projects/{p['id']}/episodes", "POST", {"title": "第1集"})
            ep = er["episode"]
            _, sr1 = _http_json(f"{base}/api/studio/episodes/{ep['id']}/shots", "POST", {"prompt": "镜1", "dialogue": "女主：你好世界", "duration": 2.4})
            _, sr2 = _http_json(f"{base}/api/studio/episodes/{ep['id']}/shots", "POST", {"prompt": "镜2", "dialogue": "女主：再来一句", "duration": 2.4})
            sh1, sh2 = sr1["shot"], sr2["shot"]

            c1_rel = f"assets/{p['slug']}_{ep['slug']}/s1.mp4"
            c2_rel = f"assets/{p['slug']}_{ep['slug']}/s2.mp4"
            (root / c1_rel).parent.mkdir(parents=True, exist_ok=True)
            _make_sample_clip(ff, root / c1_rel, dur=2.4, color="0x334455", freq=220)
            _make_sample_clip(ff, root / c2_rel, dur=2.4, color="0x554433", freq=225)
            srv.studio.add_shot_candidate(sh1["id"], path=c1_rel, kind="clip", source="comfy_h3+qc8.2+asr1.00:h3")
            srv.studio.add_shot_candidate(sh2["id"], path=c2_rel, kind="clip", source="comfy_h3+qc8.1+asr1.00:h3")

            # 1) 单镜 5 时刻动态连拍条
            with urllib.request.urlopen(f"{base}/api/studio/shots/{sh1['id']}/motion-strip", timeout=20) as resp:
                jpg = resp.read()
                assert resp.status == 200 and jpg[:2] == b"\xff\xd8" and len(jpg) > 2000

            # 2) 单镜首尾裁帧
            st_t, body_t = _http_json(f"{base}/api/studio/shots/{sh1['id']}/trim", "POST", {"trim_start": 0.3, "trim_end": 0.4})
            assert st_t == 200 and body_t["trimmed"] is True and 1.4 <= body_t["duration"] <= 1.9, (st_t, body_t)

            # 3) 秒级快封（首封编码 2 镜；二封仅改字幕复用全部 2 镜缓存）
            st_f1, b_f1 = _http_json(f"{base}/api/studio/episodes/{ep['id']}/fast-repack", "POST")
            assert st_f1 == 200 and b_f1["ok"] is True and b_f1["encoded_segments"] == 2 and b_f1["reused_segments"] == 0, (st_f1, b_f1)
            _http_json(f"{base}/api/studio/shots/{sh1['id']}", "PATCH", {"subtitle": "改完的新字幕"})
            st_f2, b_f2 = _http_json(f"{base}/api/studio/episodes/{ep['id']}/fast-repack", "POST")
            assert st_f2 == 200 and b_f2["reused_segments"] == 2 and b_f2["encoded_segments"] == 0, (st_f2, b_f2)

            # 4) 整集跨镜声纹体检
            st_q, b_q = _http_json(f"{base}/api/studio/episodes/{ep['id']}/qc-audit", "POST", {"run_voice": True})
            assert st_q == 200 and b_q["totals"]["voice_checked"] == 1 and b_q["totals"]["voice_passed"] == 1, b_q["totals"]

            # 5) 存储治理安全红线：清理旧 _work_ 临时目录，但硬保护 filmkit-backups/ 和 final.mp4
            old_t = time.time() - 10 * 86400
            tmp_work = root / "films" / "demo" / "_work_768p_30fps"
            tmp_work.mkdir(parents=True)
            (tmp_work / "junk.mp4").write_bytes(b"x" * 20480)
            os.utime(tmp_work, (old_t, old_t))
            bk_file = root / "films" / "filmkit-backups" / "_work_keep" / "precious.mp4"
            bk_file.parent.mkdir(parents=True)
            bk_file.write_bytes(b"precious")
            os.utime(bk_file.parent, (old_t, old_t))
            final_file = root / "films" / "demo" / "demo_final.mp4"
            final_file.write_bytes(b"master")
            os.utime(final_file, (old_t, old_t))

            st_h, b_h = _http_json(f"{base}/api/studio/storage/health?retention_days=7")
            assert st_h == 200 and b_h["reclaimable_count"] >= 1, b_h
            st_c, b_c = _http_json(f"{base}/api/studio/storage/cleanup", "POST", {"dry_run": False, "retention_days": 7})
            assert st_c == 200 and b_c["deleted_count"] >= 1
            assert not tmp_work.exists()
            assert bk_file.is_file(), "filmkit-backups/ MUST NEVER BE DELETED!"
            assert final_file.is_file(), "final master MUST NEVER BE DELETED!"
        finally:
            srv.stop()
    print("[PASS] Studio /motion-strip, /trim, /fast-repack cache reuse, /qc-audit voice & safe storage GC verified")


if __name__ == "__main__":
    test_selective_multi_person_face_lock()
    test_portrait_harmonize_and_balanced_pick()
    test_voice_timbre_consistency()
    test_speed_tiers_and_ssh_gpu_config()
    test_studio_trim_motion_fast_repack_and_storage_gc()
    print("ALL_V198_FULL_UPGRADES_TESTS_PASSED")
