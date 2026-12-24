#!/usr/bin/env python3
"""v1.9.7 系统性短板全量修复回归单测。

覆盖：
1) 多角色双脸查验（evaluate_shot_clip ref_face_paths 全员达标、点名失败角色）
2) 质检不合格拦截（shots.py .qc.json / ShotQCFailed / block_render、StudioStore / Studio API /render & /batch-upscale 400 门禁）
3) 主流程 build_h3_multimodal_prompt 自然表演 + 多人同框防出画 + 道具手部稳定约束
4) 公共制片模块 filmkit.production（judge_candidate / pick_best / confirm_story 哈希失效 / master 质检拦截）
5) Cloudflare 隧道原地自愈（restart_tunnels_on_session 与 ColabComputeManager 心跳 3 次失联先自愈再判离线）
6) 本地素材增量备份脚本筛选规则（跳过临时目录与日志，保留核心素材与成片）
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import colab_session, production as prod_mod
from filmkit.pipeline import shots as shots_mod, vlm_qc
from filmkit.serve import compute as compute_mod, engines
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import (
    is_qc_failed_source,
    normalize_qc_fail_policy,
    qc_failed_shot_numbers,
)


def test_multi_face_eval_and_issue_naming() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v197_mf_") as td:
        tmp = Path(td)
        r1 = tmp / "char_zhou.jpg"
        r2 = tmp / "char_bailu.jpg"
        clip = tmp / "two_shot.mp4"
        for p in (r1, r2, clip):
            p.write_bytes(b"fake")

        def _fake_sim(ref_image: Path, clip_path: Path, **kw):
            if Path(ref_image).name == "char_zhou.jpg":
                return {"passed": True, "skipped": False, "similarity": 0.74, "min_sim": 0.55, "method": "arcface_facefusion"}
            return {"passed": False, "skipped": False, "similarity": 0.41, "min_sim": 0.55, "method": "arcface_facefusion"}

        with mock.patch.object(vlm_qc, "compute_face_identity_similarity", side_effect=_fake_sim):
            res = vlm_qc.evaluate_shot_clip(
                clip,
                ref_face_paths=[r1, r2],
                settings={"vlm_qc_enabled": False, "face_id_qc_enabled": True, "face_id_min_sim": 0.55},
            )
            assert res["passed"] is False, res
            assert len(res["face_id"]["per_ref"]) == 2
            assert any("char_bailu" in iss and "0.41" in iss for iss in res["issues"]), res["issues"]
    print("[PASS] multi-face ref_face_paths checks every character and names failing role")


def test_shots_qc_sidecar_and_block_policy() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v197_shots_") as td:
        tmp = Path(td)
        dest = tmp / "demo_shot01_gen.mp4"

        def _fake_run_graph(client, graph, out_path, timeout, label, ffmpeg=None):
            Path(out_path).write_bytes(b"0" * 4096)

        calls = {"n": 0}

        def _fake_vlm(*a, **kw):
            calls["n"] += 1
            return {
                "passed": False, "skipped": False, "overall_score": 6.2,
                "issues": ["frozen blank face"], "fix_hint": "natural blinking",
            }

        models = {"diffusion": "h3.safetensors", "encoder": "q.safetensors", "video_vae": "v.safetensors", "audio_vae": "a.safetensors"}
        cfg = {
            "title": "demo", "engine": "h3", "width": 768, "height": 1344, "fps": 24, "steps": 20,
            "timeout_generate": 60, "vlm_qc_enabled": True, "vlm_qc_max_retries": 1, "qc_fail_policy": "warn",
        }
        shot = {"prompt": "test shot", "seed": 100}
        with mock.patch.object(shots_mod, "run_graph", side_effect=_fake_run_graph), \
             mock.patch.object(vlm_qc, "evaluate_shot_clip", side_effect=_fake_vlm):
            shots_mod.generate_shot(mock.MagicMock(), cfg, models, 1, shot, 61, dest)
            assert dest.is_file()
            failed = shots_mod.collect_qc_failures([dest])
            assert len(failed) == 1 and failed[0]["qc_failed"] is True and failed[0]["attempts"] == 2

            # block 策略下：抛出 ShotQCFailed 并移走成片防断点续跑误判完成
            dest2 = tmp / "demo_shot02_gen.mp4"
            cfg_block = dict(cfg, qc_fail_policy="block")
            raised = False
            try:
                shots_mod.generate_shot(mock.MagicMock(), cfg_block, models, 2, shot, 61, dest2)
            except shots_mod.ShotQCFailed:
                raised = True
            assert raised, "expected ShotQCFailed under qc_fail_policy=block"
            assert not dest2.is_file()
            assert dest2.with_name("demo_shot02_gen.qcfail.mp4").is_file()
    print("[PASS] shots.py writes .qc.json sidecar, collect_qc_failures, and ShotQCFailed block policy")


def _http_json(url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def test_studio_api_qc_fail_gate() -> None:
    assert normalize_qc_fail_policy("block_render") == "block_render"
    assert normalize_qc_fail_policy("invalid") == "block_render"
    assert is_qc_failed_source("comfy_h3_ref2va+qc6.4r1!+asr1.00:h3") is True
    assert is_qc_failed_source("comfy_h3_ref2va+qc7.8+asr1.00!:h3") is True
    assert is_qc_failed_source("comfy_h3_ref2va+qc7.8+asr1.00:h3") is False

    with tempfile.TemporaryDirectory(prefix="test_v197_api_") as td:
        root = Path(td)
        (root / "configs").mkdir()
        srv = FilmServer(root, port=0, workers=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            _, pr = _http_json(f"{base}/api/studio/projects", "POST", {"name": "质检拦截测试", "aspect": "vertical"})
            p = pr["project"]
            _, er = _http_json(f"{base}/api/studio/projects/{p['id']}/episodes", "POST", {"title": "第1集"})
            ep = er["episode"]
            _, sr = _http_json(
                f"{base}/api/studio/episodes/{ep['id']}/shots", "POST",
                {"prompt": "两人对峙", "dialogue": "周明轩：你配吗", "duration": 5.0},
            )
            sh = sr["shot"]
            clip_rel = f"studio_assets/{p['id']}/{ep['id']}/s1.mp4"
            clip_abs = root / clip_rel
            clip_abs.parent.mkdir(parents=True, exist_ok=True)
            clip_abs.write_bytes(b"0" * 4096)
            srv.studio.add_shot_candidate(sh["id"], path=clip_rel, kind="clip", source="comfy_h3_ref2va+qc6.3r1!+asr1.00:h3")
            srv.studio.update_episode(ep["id"], story_confirmed=True)
            assert qc_failed_shot_numbers(srv.studio.list_shots(ep["id"])) == [1]

            # 默认 block_render 必须拦截 render 与 batch-upscale
            st_r, body_r = _http_json(f"{base}/api/studio/episodes/{ep['id']}/render", "POST")
            msg_r = str(body_r.get("error") or body_r.get("detail") or "")
            assert st_r == 400 and "第 1 镜" in msg_r, (st_r, body_r)

            st_u, body_u = _http_json(f"{base}/api/studio/episodes/{ep['id']}/batch-upscale", "POST", {"force": False})
            msg_u = str(body_u.get("error") or body_u.get("detail") or "")
            assert st_u == 400 and "第 1 镜" in msg_u, (st_u, body_u)

            # 切为 warn 后允许提交合成
            st_p, body_p = _http_json(f"{base}/api/studio/settings", "PUT", {"qc_fail_policy": "warn"})
            assert st_p == 200 and body_p["settings"]["qc_fail_policy"] == "warn", (st_p, body_p)
            st_ok, body_ok = _http_json(f"{base}/api/studio/episodes/{ep['id']}/render", "POST")
            assert st_ok == 201, (st_ok, body_ok)
        finally:
            srv.stop()
    print("[PASS] Studio API /render & /batch-upscale block qc-failed shots under block_render and allow under warn")


def test_h3_prompt_natural_acting_and_multicast() -> None:
    p_solo = engines.build_h3_multimodal_prompt(
        "medium shot of Shen Zhiyi", dialogue="沈知意：眼光确实独到。", preset="live_action_drama",
    )
    assert "natural blinking" in p_solo
    assert "five fingers" in p_solo
    assert "Stage all listed on-screen characters naturally together" not in p_solo

    p_duo = engines.build_h3_multimodal_prompt(
        "medium two-shot in auction hall",
        dialogue="周明轩：你配看吗？",
        other_cast=["周明轩", "白露"],
        preset="live_action_drama",
    )
    assert "natural blinking" in p_duo
    assert "Stage all listed on-screen characters naturally together" in p_duo
    assert "five fingers" in p_duo
    print("[PASS] build_h3_multimodal_prompt injects natural acting, multi-cast framing lock & prop stability")


def test_production_module_gates() -> None:
    shot = {"idx": 8, "seed": 100, "speaker": "gu", "refs": ["gu", "lead_crop"], "arcface_ref": "gu", "min_id": 0.70, "line": "测试", "emotion": "climax"}
    ident_drop = {
        "skipped": False,
        "per_ref": [
            {"skipped": False, "mean": 0.77, "presence": 1.0},
            {"skipped": False, "mean": 0.23, "presence": 0.2},
        ],
    }
    j_bad = prod_mod.judge_candidate(shot, ident_drop, ["gu", "lead_crop"], vlm_ok=True, asr_ok=True)
    assert j_bad["passed"] is False and any("挤出画面" in r for r in j_bad["reasons"]), j_bad

    ident_good = {
        "skipped": False,
        "per_ref": [
            {"skipped": False, "mean": 0.78, "presence": 1.0},
            {"skipped": False, "mean": 0.65, "presence": 0.8},
        ],
    }
    j_ok = prod_mod.judge_candidate(shot, ident_good, ["gu", "lead_crop"], vlm_ok=True, asr_ok=True)
    assert j_ok["passed"] is True, j_ok

    picked = prod_mod.pick_best([
        {"attempt": 0, "judge": j_bad, "asr_ok": True, "vlm_ok": True, "vlm": {"overall_score": 8.5}},
        {"attempt": 1, "judge": j_ok, "asr_ok": True, "vlm_ok": True, "vlm": {"overall_score": 7.1}},
    ])
    assert picked["attempt"] == 1

    # confirm_story 与重拍失效校验
    with tempfile.TemporaryDirectory(prefix="test_v197_prod_") as td:
        tmp = Path(td)
        raw_dir = tmp / "clips_raw"
        raw_dir.mkdir()
        (raw_dir / "shot_01_raw.mp4").write_bytes(b"video_v1")
        (tmp / "demo_h3_768p_30fps_story.mp4").write_bytes(b"story")
        spec = prod_mod.FilmSpec(
            slug="demo", title="演示",
            shots=[{"idx": 1, "seed": 1, "speaker": "lead", "refs": ["lead"], "arcface_ref": "lead", "min_id": 0.7, "line": "你好", "emotion": "setup"}],
            ref_files={"lead": tmp / "ref.jpg"},
            h3_prompt=lambda s, has_voice_anchor=False: "p",
            film_dir=tmp,
        )
        # 未确认必须报错
        try:
            prod_mod._check_story_confirmed(spec)
            raise AssertionError("should fail before confirm")
        except SystemExit:
            pass
        with TestCase().assertRaises(SystemExit):
            prod_mod.confirm_story(spec, note="missing draft")
        prod_mod.write_record(tmp / ".story_draft.json", prod_mod._story_snapshot(
            spec, tmp / "demo_h3_768p_30fps_story.mp4"))
        prod_mod.confirm_story(spec, note="ok")
        prod_mod._check_story_confirmed(spec)
        # 重拍了 shot_01 后确认标记自动失效
        (raw_dir / "shot_01_raw.mp4").write_bytes(b"video_v2_reshot")
        try:
            prod_mod._check_story_confirmed(spec)
            raise AssertionError("should invalidate after shot change")
        except SystemExit as exc:
            assert "重拍过" in str(exc)
    print("[PASS] filmkit.production multi-face judge, pick_best & hash-locked confirm_story verified")


def test_tunnel_self_heal_and_watchdog() -> None:
    with tempfile.TemporaryDirectory(prefix="test_v197_heal_") as td:
        tmp = Path(td)
        sf = tmp / "session.json"
        sf.write_text(json.dumps({"cli_session": "s1", "comfy_url": "https://old.trycloudflare.com"}), encoding="utf-8")

        fake_cli = mock.MagicMock()
        fake_cli.exec_code.return_value = (
            'FILMKIT_TUNNELS:{"comfy_url":"https://new-comfy.trycloudflare.com",'
            '"comfy_url_2":"","control_url":"https://new-ctrl.trycloudflare.com","tts_url":""}\n'
        )
        healed = colab_session.restart_tunnels_on_session("s1", session_file=sf, cli=fake_cli, log=lambda _m: None)
        assert healed and healed["comfy_url"] == "https://new-comfy.trycloudflare.com"
        saved = json.loads(sf.read_text(encoding="utf-8"))
        assert saved["comfy_url"] == "https://new-comfy.trycloudflare.com"
        assert saved["control_url"] == "https://new-ctrl.trycloudflare.com"

        # ColabComputeManager 心跳连续 3 次失联时先调用 _try_heal_colab_tunnels，成功则保持 ready 不判离线
        mgr = compute_mod.ColabComputeManager(tmp, studio=None)
        mgr._state.update({
            "status": "ready", "provider": "colab_cli", "cli_session": "s1",
            "comfy_url": "https://old.trycloudflare.com", "control_url": "https://old-ctrl.trycloudflare.com",
        })
        mgr._missed_health = 2
        with mock.patch.object(mgr, "_probe_health", return_value=None), \
             mock.patch.object(mgr, "_wait_tunnel_ready", return_value=None), \
             mock.patch("filmkit.colab_session.restart_tunnels_on_session", return_value=healed):
            mgr._watchdog_tick()
            assert mgr._state["status"] == "ready"
            assert mgr._state["comfy_url"] == "https://new-comfy.trycloudflare.com"
            assert mgr._missed_health == 0
    print("[PASS] Cloudflare tunnel self-heal & ColabComputeManager watchdog auto-recovery verified")


def test_backup_filter_and_k8s_namespace() -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("backup_films", ROOT / "scripts" / "backup_films.py")
    assert spec and spec.loader
    bf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bf)
    with tempfile.TemporaryDirectory(prefix="test_v197_bk_") as td:
        fd = Path(td) / "demo_film"
        for rel in (
            "assets/char_a.jpg", "clips_raw/shot_01_raw.mp4", "demo_final.mp4", ".story_confirmed.json",
            "_work_768p_30fps/seg_01.mp4", "_candidates/shot_01_t0.mp4", "_backup_old/a.mp4", "render.log",
        ):
            p = fd / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"x")
        kept = {p.relative_to(fd).as_posix() for p in bf.collect_film_files(fd)}
        assert kept == {"assets/char_a.jpg", "clips_raw/shot_01_raw.mp4", "demo_final.mp4", ".story_confirmed.json"}, kept

    k8s_yaml = Path.home() / "dev" / "memento" / "deploy" / "k8s" / "studio.yaml"
    if k8s_yaml.is_file():
        txt = k8s_yaml.read_text(encoding="utf-8")
        assert txt.count("namespace: memento") >= 3, "studio.yaml must declare namespace: memento on all 3 resources"
    print("[PASS] backup_films filter & k8s studio.yaml namespace verified")


if __name__ == "__main__":
    test_multi_face_eval_and_issue_naming()
    test_shots_qc_sidecar_and_block_policy()
    test_studio_api_qc_fail_gate()
    test_h3_prompt_natural_acting_and_multicast()
    test_production_module_gates()
    test_tunnel_self_heal_and_watchdog()
    test_backup_filter_and_k8s_namespace()
    print("ALL_V197_FULL_FIXES_TESTS_PASSED")
