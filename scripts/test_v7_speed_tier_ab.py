#!/usr/bin/env python3
"""v7 提速档 A（双路跨集并发 H3）+ 提速档 B（SafeSageAttention + 20 步剧情版）回归验证。"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import make_film
from filmkit.serve import engines
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import DEFAULT_SETTINGS


def _req(base: str, method: str, path: str, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_defaults_enable_tier_a_and_tier_b():
    assert DEFAULT_SETTINGS["h3_steps"] == 24
    assert DEFAULT_SETTINGS["h3_pure_native"] is True
    assert DEFAULT_SETTINGS["h3_precision"] == "bf16"
    assert DEFAULT_SETTINGS["h3_resolution"] == "768p"
    assert DEFAULT_SETTINGS["compute_h3_safe_sage_attention"] is False
    assert DEFAULT_SETTINGS["compute_dual_worker"] is True
    assert make_film.DEFAULTS["steps"] == 24
    assert make_film.DEFAULTS["diffusion"] == "pruned_bf16"
    assert make_film.DEFAULTS["encoder"] == "int8"
    assert make_film.DEFAULTS["h3_pure_native"] is True
    assert make_film.DEFAULTS["h3_safe_sage_attention"] is False
    print("[PASS] Pure Native 24-step BF16/768P defaults verified")


def test_engines_h3_uses_20_steps_safe_sage_and_comfy_host_override():
    captured: dict = {}

    class FakeClient:
        def __init__(self, host, timeout=60):
            captured["host"] = host

        def has_node(self, name):
            return name == "LiaowuMiniMaxH3SafeSageAttentionPatch"

        def combo_options(self, node, field):
            if node == "UNETLoader":
                return ["minimax_h3_fl2va_pruned_int8_convrot.safetensors"]
            if node == "CLIPLoader":
                return ["qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"]
            if node == "VAELoader":
                return ["minimax_h3_video_vae_fp16.safetensors", "minimax_h3_audio_vae_fp32.safetensors"]
            return []

        def upload(self, path):
            return {"name": Path(path).name}

        def submit(self, graph):
            captured["graph"] = graph
            return "pid_1"

        def wait(self, pid, timeout=1800):
            return {"outputs": {}}

        def outputs(self, entry, kinds=()):
            return [{"filename": "out.mp4"}]

        def download(self, out, dst):
            Path(dst).write_bytes(b"fake-mp4")

    with tempfile.TemporaryDirectory() as td:
        img = Path(td) / "kf.jpg"
        img.write_bytes(b"jpg")
        out = Path(td) / "out.mp4"
        with patch("filmkit.comfy.ComfyClient", FakeClient):
            _, tag = engines.animate_shot_i2v(
                img,
                "close-up scene",
                "vertical",
                5.0,
                {"comfy_host": "http://w1:8188", "h3_steps": 20, "compute_h3_safe_sage_attention": True,
                 # FakeClient 返回占位字节，不对它抽帧、听写或读取宿主评分凭据。
                 "vlm_qc_enabled": False, "asr_qc_enabled": False},
                out,
                dialogue="周建国：把字签了吧。",
                upscale=False,
                comfy_host="http://w2:8189",
            )
    assert captured["host"] == "http://w2:8189", captured
    assert captured["graph"]["8"]["inputs"]["steps"] == 20, captured["graph"]["8"]
    assert "15b" in captured["graph"]
    assert captured["graph"]["15b"]["class_type"] == "LiaowuMiniMaxH3SafeSageAttentionPatch"
    assert tag.startswith("comfy_h3:")
    print("[PASS] H3 20-step + SafeSageAttention + comfy_host override verified")


def test_cross_episode_dual_worker_project_batch_animate():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        time.sleep(0.35)
        base = f"http://127.0.0.1:{srv.port}"
        try:
            st_code, st_res = _req(
                base,
                "PUT",
                "/api/studio/settings",
                {
                    "comfy_host": "http://w1:8188",
                    "comfy_worker_hosts": "http://w1:8188,http://w2:8189",
                    "h3_steps": 20,
                    "compute_h3_safe_sage_attention": True,
                },
            )
            assert st_code == 200 and st_res["settings"]["h3_steps"] == 20

            proj = _req(base, "POST", "/api/studio/projects", {"name": "金婚测试"})[1]["project"]
            pid = proj["id"]
            ep1 = _req(base, "POST", f"/api/studio/projects/{pid}/episodes", {"title": "第1集"})[1]["episode"]
            ep2 = _req(base, "POST", f"/api/studio/projects/{pid}/episodes", {"title": "第2集"})[1]["episode"]

            for ep in (ep1, ep2):
                for i in (1, 2):
                    sh = _req(
                        base,
                        "POST",
                        f"/api/studio/episodes/{ep['id']}/shots",
                        {"prompt": f"shot {i}", "dialogue": f"周建国：台词{i}", "duration": 4.0},
                    )[1]["shot"]
                    kf_rel = f"assets/test_{ep['slug']}_s{i}.jpg"
                    kf_abs = root / kf_rel
                    kf_abs.parent.mkdir(parents=True, exist_ok=True)
                    kf_abs.write_bytes(b"fake-jpg")
                    srv.studio.add_shot_candidate(sh["id"], path=kf_rel, kind="image", source="test")

            used_hosts: list[str] = []
            host_lock = threading.Lock()

            def fake_animate(src_img, full_prompt, aspect, duration, st_cfg, out_abs, **kwargs):
                h = kwargs.get("comfy_host") or st_cfg.get("comfy_host")
                with host_lock:
                    used_hosts.append(str(h))
                Path(out_abs).parent.mkdir(parents=True, exist_ok=True)
                Path(out_abs).write_bytes(b"fake-mp4-clip")
                time.sleep(0.05)
                return Path(out_abs), "comfy_h3:test"

            with patch.object(engines, "animate_shot_i2v", side_effect=fake_animate):
                code, go = _req(
                    base,
                    "POST",
                    f"/api/studio/projects/{pid}/batch-animate-episodes",
                    {"episode_ids": [ep1["id"], ep2["id"]], "chain_frames": False},
                )
                assert code == 200
                assert go["batch"]["workers"] == 2
                assert go["batch"]["total_shots"] == 4

                st = {}
                for _ in range(100):
                    st = _req(base, "GET", f"/api/studio/projects/{pid}/batch-animate-status")[1]["batch"]
                    if not st["running"]:
                        break
                    time.sleep(0.05)
                assert st["running"] is False, st
                assert st["succeeded"] == 4 and st["failed"] == 0, st
                assert st["done_episodes"] == 2, st
                assert len(used_hosts) == 4, used_hosts
        finally:
            srv.stop()
    print("[PASS] cross-episode dual-worker project batch-animate verified")


if __name__ == "__main__":
    test_defaults_enable_tier_a_and_tier_b()
    test_engines_h3_uses_20_steps_safe_sage_and_comfy_host_override()
    test_cross_episode_dual_worker_project_batch_animate()
    print("ALL_V7_SPEED_TIER_AB_TESTS_PASSED")
