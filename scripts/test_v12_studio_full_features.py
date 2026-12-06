#!/usr/bin/env python3
"""v12 演播台完整闭环回归测试（0-GPU）:
1) Scene Bible 常驻场景空景库 CRUD + 上传空景图 + AI 生成纯空景（强制 ref_paths=[] 且提示词禁人物防鬼影）
2) 分镜 last_frame 尾帧锚定上传/清除 + scene_id 绑定 + compile_episode_config 输出 last_frame & scene_reference
3) scene_ref_path 与 last_frame_path 全链路透传验证（单镜生图 / 批量生图 / 单镜 I2V / 单集批量 I2V / 全项目跨集连跑）
4) SQLite 持久化 batch_jobs：完成态与错误跨重启保留，意外残留 running=True 启动自动回收为 interrupted=True
5) 项目预设列表 GET /presets、按预设建项目、切换预设同步画风 apply_preset_style、删除项目级联清 scenes
6) GET /episodes/{eid} 返回 scenes 与 has_video；viral_skit / skit_variety 设置持久化
"""
from __future__ import annotations

import io
import json
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit.serve import engines
from filmkit.serve.server import FilmServer
from filmkit.serve.studio_store import StudioStore

# 1x1 valid PNG bytes
_TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0"
    b"\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _req(base: str, method: str, path: str, body: dict | bytes | None = None, content_type: str = "application/json"):
    headers: dict[str, str] = {}
    data: bytes | None = None
    if isinstance(body, dict):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif isinstance(body, bytes):
        data = body
        headers["Content-Type"] = content_type
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8"))


def _boot(root: Path) -> tuple[FilmServer, str]:
    srv = FilmServer(root, port=0, auth_password="")
    srv.start()
    threading.Thread(target=srv.run_forever, daemon=True).start()
    time.sleep(0.35)
    return srv, f"http://127.0.0.1:{srv.port}"


def test_scene_bible_and_propagation():
    img_calls: list[dict] = []
    i2v_calls: list[dict] = []

    orig_gen_img = engines.generate_image_asset
    orig_anim_i2v = engines.animate_shot_i2v

    def fake_gen_img(prompt, aspect, ref_paths, settings, out_path):
        img_calls.append({
            "prompt": prompt,
            "aspect": aspect,
            "ref_paths": [Path(p) for p in (ref_paths or [])],
            "out_path": Path(out_path),
        })
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(_TINY_PNG)
        return Path(out_path), "mock_img:test"

    def fake_anim_i2v(image_path, prompt, aspect, duration, settings, out_path, **kwargs):
        i2v_calls.append({
            "image_path": Path(image_path),
            "scene_ref_path": kwargs.get("scene_ref_path"),
            "last_frame_path": kwargs.get("last_frame_path"),
            "comfy_host": kwargs.get("comfy_host"),
        })
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_bytes(b"FAKE_MP4_DATA" * 64)
        return Path(out_path), "comfy_h3+qc9.2:test_bf16"

    engines.generate_image_asset = fake_gen_img
    engines.animate_shot_i2v = fake_anim_i2v
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            srv, base = _boot(root)
            try:
                # 1) 预设列表与按预设建项目
                presets = _req(base, "GET", "/api/studio/presets")["presets"]
                assert "chinese_viral_skit" in presets and len(presets) >= 6, list(presets.keys())

                created = _req(base, "POST", "/api/studio/projects", {
                    "name": "老街面馆测试剧",
                    "preset": "guofeng_3d_dark",
                    "aspect": "vertical",
                })
                proj = created["project"]
                ep = created["default_episode"]
                assert proj["preset"] == "guofeng_3d_dark"

                # 切换预设 + apply_preset_style
                patched_proj = _req(base, "PATCH", f"/api/studio/projects/{proj['id']}", {
                    "preset": "chinese_viral_skit",
                    "apply_preset_style": True,
                })["project"]
                assert patched_proj["preset"] == "chinese_viral_skit"
                assert patched_proj["style"] == presets["chinese_viral_skit"]["style"]

                # 2) 创建角色并上传定妆图（用来验证生成场景空景时绝不会混入角色参考图）
                char = _req(base, "POST", f"/api/studio/projects/{proj['id']}/characters", {
                    "name": "老陈",
                    "look": "middle-aged Chinese noodle shop owner",
                })["character"]
                _req(
                    base, "POST",
                    f"/api/studio/characters/{char['id']}/reference?filename=laochen.png",
                    _TINY_PNG, "image/png",
                )

                # 3) Scene Bible CRUD + AI 纯空景生成（严禁带角色参考图）
                sc = _req(base, "POST", f"/api/studio/projects/{proj['id']}/scenes", {
                    "name": "老街面馆内景",
                    "description": "warm neighborhood Chinese noodle shop interior, wooden tables, steam",
                })["scene"]
                assert sc["name"] == "老街面馆内景"

                gen_sc = _req(base, "POST", f"/api/studio/scenes/{sc['id']}/generate-ref", {})
                sc = gen_sc["scene"]
                assert sc["reference_path"], gen_sc
                assert len(img_calls) == 1
                assert img_calls[0]["ref_paths"] == [], f"场景空景生成不应传角色参考图: {img_calls[0]['ref_paths']}"
                assert "ZERO people" in img_calls[0]["prompt"] and "NO characters" in img_calls[0]["prompt"]

                # 手动替换空景图
                up_sc = _req(
                    base, "POST",
                    f"/api/studio/scenes/{sc['id']}/reference?filename=noodle_shop.png",
                    _TINY_PNG, "image/png",
                )["scene"]
                assert up_sc["reference_path"] != sc["reference_path"]
                sc = up_sc

                # 4) 添加分镜，绑定 scene_id、cast，上传 last_frame_path
                s1 = _req(base, "POST", f"/api/studio/episodes/{ep['id']}/shots", {
                    "prompt": "noodle shop owner wiping counter",
                    "dialogue": "老陈: 今天这碗面管够。",
                    "cast": ["老陈"],
                    "scene_id": sc["id"],
                })["shot"]
                assert s1["scene_id"] == sc["id"]

                s1 = _req(
                    base, "POST",
                    f"/api/studio/shots/{s1['id']}/last-frame?filename=s1_end.png",
                    _TINY_PNG, "image/png",
                )["shot"]
                assert s1["last_frame_path"], s1

                # GET /episodes/{eid} 必须返回 scenes 且初始 has_video=False
                det = _req(base, "GET", f"/api/studio/episodes/{ep['id']}")
                assert len(det["scenes"]) == 1 and det["scenes"][0]["id"] == sc["id"]
                assert det["has_video"] is False

                # 5) 单镜 AI 出图：同时传入场景空景图与角色定妆图
                _req(base, "POST", f"/api/studio/shots/{s1['id']}/generate", {"count": 1})
                assert len(img_calls) == 2
                ref_names = [p.name for p in img_calls[1]["ref_paths"]]
                assert len(ref_names) == 2, f"应同时传入场景空景+角色定妆，实际: {ref_names}"
                assert Path(sc["reference_path"]).name == ref_names[0], f"场景板应排在首位: {ref_names}"

                # 6) compile_episode_config 必须输出 last_frame 与 scene_reference
                cfg, yaml_txt = srv.studio.compile_episode_config(root, ep["id"])
                assert "last_frame" in cfg["shots"][0] and "scene_reference" in cfg["shots"][0], cfg["shots"][0]
                assert "last_frame:" in yaml_txt and "scene_reference:" in yaml_txt

                # 7) 单镜 I2V 透传 scene_ref_path & last_frame_path
                anim_res = _req(base, "POST", f"/api/studio/shots/{s1['id']}/animate", {})
                assert "+qc9.2" in anim_res["source"]
                assert len(i2v_calls) == 1
                assert i2v_calls[0]["scene_ref_path"] is not None and i2v_calls[0]["scene_ref_path"].is_file()
                assert i2v_calls[0]["last_frame_path"] is not None and i2v_calls[0]["last_frame_path"].is_file()

                # 8) 添加第2镜并测试后端 batch-generate + batch-animate 透传
                s2 = _req(base, "POST", f"/api/studio/episodes/{ep['id']}/shots", {
                    "prompt": "steam rising over noodle bowl",
                    "cast": ["老陈"],
                    "scene_id": sc["id"],
                })["shot"]
                s2 = _req(
                    base, "POST",
                    f"/api/studio/shots/{s2['id']}/last-frame?filename=s2_end.png",
                    _TINY_PNG, "image/png",
                )["shot"]
                _req(base, "POST", f"/api/studio/episodes/{ep['id']}/batch-generate", {"force": False, "max_workers": 2})
                deadline = time.time() + 10
                while time.time() < deadline:
                    bst = _req(base, "GET", f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                    if not bst["running"] and bst["mode"] == "generate":
                        break
                    time.sleep(0.1)
                assert bst["succeeded"] == 1 and bst["failed"] == 0, bst
                assert len(img_calls) == 3 and len(img_calls[2]["ref_paths"]) == 2

                _req(base, "POST", f"/api/studio/episodes/{ep['id']}/batch-animate", {"force": False, "chain_frames": False})
                deadline = time.time() + 10
                while time.time() < deadline:
                    bst = _req(base, "GET", f"/api/studio/episodes/{ep['id']}/batch-status")["batch"]
                    if not bst["running"] and bst["mode"] == "animate":
                        break
                    time.sleep(0.1)
                assert bst["succeeded"] == 1 and bst["failed"] == 0, bst
                assert len(i2v_calls) == 2
                assert i2v_calls[1]["scene_ref_path"] is not None and i2v_calls[1]["last_frame_path"] is not None

                # 9) 第2集测试跨集热复用 batch-animate-episodes 透传
                ep2 = _req(base, "POST", f"/api/studio/projects/{proj['id']}/episodes", {"title": "第2集"})["episode"]
                s3 = _req(base, "POST", f"/api/studio/episodes/{ep2['id']}/shots", {
                    "prompt": "evening lantern in noodle shop",
                    "scene_id": sc["id"],
                })["shot"]
                _req(base, "POST", f"/api/studio/shots/{s3['id']}/upload?filename=s3.png", _TINY_PNG, "image/png")
                _req(base, "POST", f"/api/studio/shots/{s3['id']}/last-frame?filename=s3_end.png", _TINY_PNG, "image/png")
                _req(base, "POST", f"/api/studio/projects/{proj['id']}/batch-animate-episodes", {"force": False})
                deadline = time.time() + 10
                while time.time() < deadline:
                    pbst = _req(base, "GET", f"/api/studio/projects/{proj['id']}/batch-animate-status")["batch"]
                    if not pbst["running"] and pbst["mode"] == "project_animate":
                        break
                    time.sleep(0.1)
                assert pbst["succeeded"] == 1 and pbst["done_episodes"] == 1, pbst
                assert len(i2v_calls) == 3
                assert i2v_calls[2]["scene_ref_path"] is not None and i2v_calls[2]["last_frame_path"] is not None

                # 10) 成片文件落盘后 GET /episodes/{eid} 返回 has_video=True
                slug_name = f"{proj['slug']}_{ep['slug']}"
                final_mp4 = root / "films" / slug_name / f"{slug_name}_final.mp4"
                final_mp4.parent.mkdir(parents=True, exist_ok=True)
                final_mp4.write_bytes(b"FAKE_FINAL_MP4" * 2000)
                det2 = _req(base, "GET", f"/api/studio/episodes/{ep['id']}")
                assert det2["has_video"] is True

                # 11) viral_skit / skit_variety 设置持久化
                st_res = _req(base, "PUT", "/api/studio/settings", {
                    "default_export_profile": "viral_skit",
                    "default_subtitle_preset": "skit_variety",
                })["settings"]
                assert st_res["default_export_profile"] == "viral_skit"
                assert st_res["default_subtitle_preset"] == "skit_variety"

                # 12) 删除场景会清空分镜 scene_id；清除 last_frame_path 生效
                _req(base, "PATCH", f"/api/studio/shots/{s1['id']}", {"last_frame_path": ""})
                _req(base, "DELETE", f"/api/studio/scenes/{sc['id']}")
                det3 = _req(base, "GET", f"/api/studio/episodes/{ep['id']}")
                assert det3["scenes"] == []
                s1_after = next(s for s in det3["shots"] if s["id"] == s1["id"])
                assert s1_after["scene_id"] == "" and s1_after["last_frame_path"] == ""

                # 13) 删除项目级联清理 scenes
                sc_tmp = _req(base, "POST", f"/api/studio/projects/{proj['id']}/scenes", {"name": "临时场景"})["scene"]
                assert srv.studio.get_scene(sc_tmp["id"]) is not None
                _req(base, "DELETE", f"/api/studio/projects/{proj['id']}")
                assert srv.studio.get_scene(sc_tmp["id"]) is None
            finally:
                srv.stop()
    finally:
        engines.generate_image_asset = orig_gen_img
        engines.animate_shot_i2v = orig_anim_i2v
    print("[PASS] scene bible CRUD, empty-plate isolation, last-frame/scene-ref propagation, presets & settings")


def test_persistent_batch_jobs_survive_restart():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = root / ".filmkit_serve" / "studio.db"
        store1 = StudioStore(db)
        store1.save_batch_job("episode:ep_done", "episode", {
            "running": False, "mode": "animate", "total": 8, "done": 8,
            "succeeded": 7, "failed": 1, "errors": ["#4: timeout"],
        })
        store1.save_batch_job("episode:ep_crash", "episode", {
            "running": True, "mode": "generate", "total": 6, "done": 3,
            "succeeded": 3, "failed": 0, "errors": [],
        })
        store1.save_batch_job("project:proj_crash", "project", {
            "running": True, "mode": "project_animate", "workers": 2,
            "total_episodes": 2, "done_episodes": 1, "total_shots": 12, "done_shots": 6,
            "succeeded": 6, "failed": 0, "errors": [],
        })
        store1.close()

        # 模拟重启：重新打开 StudioStore 并启动 FilmServer
        srv, base = _boot(root)
        try:
            done_st = _req(base, "GET", "/api/studio/episodes/ep_done/batch-status")["batch"]
            assert done_st["running"] is False and done_st["succeeded"] == 7 and done_st["errors"] == ["#4: timeout"], done_st

            crash_st = _req(base, "GET", "/api/studio/episodes/ep_crash/batch-status")["batch"]
            assert crash_st["running"] is False and crash_st.get("interrupted") is True, crash_st
            assert crash_st["done"] == 3 and crash_st["succeeded"] == 3, crash_st
            assert any("中断" in e for e in crash_st["errors"]), crash_st

            p_crash_st = _req(base, "GET", "/api/studio/projects/proj_crash/batch-animate-status")["batch"]
            assert p_crash_st["running"] is False and p_crash_st.get("interrupted") is True, p_crash_st
            assert p_crash_st["done_episodes"] == 1 and p_crash_st["done_shots"] == 6, p_crash_st
        finally:
            srv.stop()
    print("[PASS] persistent SQLite batch_jobs recover stale running jobs and retain progress across restarts")


if __name__ == "__main__":
    test_scene_bible_and_propagation()
    test_persistent_batch_jobs_survive_restart()
    print("ALL_V12_STUDIO_FULL_FEATURES_TESTS_PASSED")
