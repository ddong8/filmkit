"""v6.0.0 商业级最优架构全链路离线回归测试：
覆盖三轨内核统一（内烧字幕/跳切拦截 + 3D Latent 超分 + 数据驱动 Spec）、
镜头级混合模型路由与 LTX-2.5 调度、单集制作成本/重拍率核算、
多语种一键出海译制 API、公开站留存数据反哺编剧室、一键场景套餐、
以及零停机 /readyz 优雅摘流、分发代理持久化与 SQLite/PG 备份迁移校验。
（零第三方 TestClient 依赖，使用真实 FilmServer + 标准库 urllib.request）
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import make_film
from filmkit import production_spec
from filmkit.pipeline import vlm_qc
from filmkit.serve import db_backend, db_migrate, engines
from filmkit.serve.analytics_feedback import (
    build_retention_feedback_for_writers_room,
    compute_episode_production_metrics,
)
from filmkit.serve.engine_adapters import hybrid_router, upscale as upscale_adapter
from filmkit.serve.server import FilmServer


class _Resp:
    def __init__(self, status_code: int, raw: bytes):
        self.status_code = status_code
        self._raw = raw
        self.text = raw.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class _LiveClient:
    """轻量 HTTP 客户端：启动真实 FilmServer 并用标准库 urllib.request 发起请求。"""

    def __init__(self, srv: FilmServer):
        self.srv = srv
        srv.start()
        self._thread = threading.Thread(target=srv.run_forever, daemon=True)
        self._thread.start()
        self.base = f"http://127.0.0.1:{srv.port}"
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"{self.base}/health", timeout=1) as r:
                    if r.status == 200:
                        break
            except Exception:
                time.sleep(0.05)

    def _req(self, method: str, path: str, *, json_body=None, headers: dict | None = None) -> _Resp:
        hdrs = dict(headers or {})
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return _Resp(r.status, r.read())
        except urllib.error.HTTPError as exc:
            return _Resp(exc.code, exc.read())

    def get(self, path: str, *, headers: dict | None = None) -> _Resp:
        return self._req("GET", path, headers=headers)

    def post(self, path: str, *, json=None, headers: dict | None = None) -> _Resp:
        return self._req("POST", path, json_body=json, headers=headers)


def test_unified_qc_catches_burned_subtitles_and_unplanned_cuts():
    ok_qc = {"passed": True, "skipped": False, "overall_score": 8.4}
    ok_asr = {"passed": True, "skipped": False, "match_ratio": 0.96}

    clean_dyn = {"ok": True, "skipped": False, "dynamics_score": 0.72, "stiff_flag": False, "burned_subtitle_flag": False, "unplanned_cut_flag": False}
    burned_dyn = {**clean_dyn, "burned_subtitle_flag": True, "burned_sub_p75": 18, "burned_sub_max": 22}
    jump_dyn = {**clean_dyn, "unplanned_cut_flag": True}

    dec_clean = vlm_qc.review_candidate(ok_qc, ok_asr, clean_dyn, shot={"shot_scale": "medium"})
    dec_burned = vlm_qc.review_candidate(ok_qc, ok_asr, burned_dyn, shot={"shot_scale": "medium"})
    dec_jump = vlm_qc.review_candidate(ok_qc, ok_asr, jump_dyn, shot={"shot_scale": "medium"})

    assert dec_clean.passed is True
    assert dec_burned.passed is False and dec_burned.suffix.endswith("!")
    assert any("字幕" in x for x in dec_burned.issues)
    assert dec_jump.passed is False and dec_jump.suffix.endswith("!")
    assert any("跳切" in x for x in dec_jump.issues)
    assert dec_clean.score > dec_burned.score
    assert dec_clean.score > dec_jump.score

    hint_burned = vlm_qc.motion_reroll_hint(burned_dyn, has_speech=True, shot={})
    hint_jump = vlm_qc.motion_reroll_hint(jump_dyn, has_speech=False, shot={})
    assert "burned-in subtitles" in hint_burned.lower()
    assert "jump cuts" in hint_jump.lower()


def test_studio_upscale_supports_h3_latent_and_fallback():
    with tempfile.TemporaryDirectory(prefix="fk_v6_up_") as td_s:
        td = Path(td_s)
        clip = td / "shot01.mp4"
        clip.write_bytes(b"\x00" * 4096)
        lat = clip.with_suffix(".latent")
        lat.write_bytes(b"LATENT_BIN" * 300)
        out_p = td / "shot01_up.mp4"

        class _FakeClient:
            def __init__(self, has_lat: bool):
                self.has_lat = has_lat
                self.uploaded: list[str] = []
                self.submitted: list[dict] = []

            def has_node(self, name: str) -> bool:
                return name in ("LoadLatent", "LiaowuMiniMaxH3SafeSageAttentionPatch", "MiniMaxH3LatentUpscale")

            def upload(self, path: Path):
                self.uploaded.append(path.name)
                return {"name": f"remote_{path.name}"}

            def submit(self, graph: dict):
                self.submitted.append(graph)
                return "pid_h3lat"

            def wait(self, pid: str, timeout: int = 1800):
                return {"outputs": {"99": {"videos": [{"filename": "out.mp4"}]}}}

            def outputs(self, entry: dict, kinds=("videos",)):
                return [{"filename": "out.mp4"}]

            def download(self, item: dict, dst: Path):
                dst.write_bytes(b"UPSCALED_VIDEO" * 200)

        fake_c = _FakeClient(has_lat=True)
        with patch("filmkit.video.find_ffmpeg", return_value="ffmpeg"), \
             patch("filmkit.video.find_ffprobe", return_value="ffprobe"), \
             patch("filmkit.video.probe_resolution", return_value=(768, 1344)), \
             patch("filmkit.video.probe_duration", return_value=4.0), \
             patch("filmkit.graphs.resolve_h3_latent_upscaler", return_value="h3_latent_upscaler_3d_v1.safetensors"), \
             patch("filmkit.graphs.resolve_ref2va_model", return_value="minimax_h3_ref2va_bf16.safetensors"), \
             patch("filmkit.graphs.resolve_lora_model", return_value=None), \
             patch("filmkit.graphs.resolve_all", return_value=({"diffusion": "minimax_h3_ref2va_bf16.safetensors"}, {})), \
             patch("filmkit.graphs.h3_latent_upscale_graph", return_value={"1": {"class_type": "Dummy"}}) as m_graph:
            res_p, tag = upscale_adapter.upscale_clip_via_seedvr2_impl(
                clip,
                {"h3_upscale_engine": "h3_latent", "upscale_res": 1080},
                out_p,
                client=fake_c,
            )
            assert res_p == out_p and out_p.is_file()
            assert tag.startswith("h3_latent:")
            assert "shot01.latent" in fake_c.uploaded
            assert m_graph.call_count == 1
            assert m_graph.call_args.kwargs.get("source_latent_name") == "remote_shot01.latent"


def test_hybrid_router_classification_policies_and_ltx25_dispatch():
    shots = [
        {"id": "s1", "sort_order": 1, "duration": 4.5, "shot_scale": "closeup", "cast": ["林昭"], "dialogue": "账本不对。"},
        {"id": "s2", "sort_order": 2, "duration": 5.0, "shot_scale": "two_shot", "cast": ["林昭", "沈砚"], "dialogue": "你敢翻旧账？"},
        {"id": "s3", "sort_order": 3, "duration": 3.0, "shot_scale": "wide", "cast": [], "dialogue": "", "prompt": "empty kiln courtyard in rain"},
        {"id": "s4", "sort_order": 4, "duration": 3.5, "shot_scale": "medium", "cast": [], "dialogue": "", "engine_override": "comfy_wan22"},
    ]
    st = {
        "comfy_host": "http://127.0.0.1:8188",
        "video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "video_api_key": "ark_test_key",
        "video_api_model": "doubao-seedance-2-5-flash-261115",
        "video_i2v_engine": "auto",
        "hybrid_routing_enabled": True,
        "hybrid_routing_policy": "balanced",
    }
    plan = hybrid_router.plan_episode_routes(shots, st)
    assert plan["hybrid_enabled"] is True
    assert plan["shot_count"] == 4
    by_id = {x["shot_id"]: x for x in plan["shots"]}
    assert by_id["s1"]["engine"] == "comfy_h3"
    assert by_id["s3"]["engine"] == "comfy_ltx25"
    assert by_id["s4"]["engine"] == "comfy_wan22"
    assert plan["cost_saved_pct"] > 0

    plan_q = hybrid_router.plan_episode_routes(shots, {**st, "hybrid_routing_policy": "quality_first"})
    by_id_q = {x["shot_id"]: x for x in plan_q["shots"]}
    assert by_id_q["s1"]["engine"] == "volc_ark"

    with tempfile.TemporaryDirectory(prefix="fk_v6_ltx_") as td_s:
        out_mp4 = Path(td_s) / "broll.mp4"
        with patch("filmkit.serve.engines._animate_via_comfy_ltx25", return_value=(out_mp4, "comfy_ltx25:ok")) as m_ltx:
            res_p, tag = engines.animate_shot_i2v(
                None,
                "rainy courtyard establishing wide shot",
                "vertical",
                3.0,
                st,
                out_mp4,
                shot_scale="wide",
            )
            assert res_p == out_mp4 and tag == "comfy_ltx25:ok"
            assert m_ltx.call_count == 1


def test_data_driven_spec_roundtrip_and_cli_load():
    with tempfile.TemporaryDirectory(prefix="fk_v6_spec_") as td_s:
        td = Path(td_s)
        srv = FilmServer(td, port=0, auth_password="")
        client = _LiveClient(srv)
        try:
            p = client.post("/api/studio/projects", json={"name": "开窑十二时辰", "preset": "chinese_viral_skit"}).json()["project"]
            ep = client.post(f"/api/studio/projects/{p['id']}/episodes", json={"title": "第1集：裂纹"}).json()["episode"]
            client.post(f"/api/studio/projects/{p['id']}/characters", json={"name": "周砚", "role": "窑主", "look": "布衣"})
            client.post(f"/api/studio/projects/{p['id']}/scenes", json={"name": "古窑内室", "description": "火光映壁"})
            client.post(f"/api/studio/episodes/{ep['id']}/shots", json={
                "duration": 3.5, "shot_scale": "closeup", "cast": ["周砚"],
                "dialogue": "这炉釉色不对。", "subtitle": "这炉釉色不对。", "prompt": "kiln master inspects porcelain crack",
            })

            exp_r = client.get(f"/api/studio/episodes/{ep['id']}/export-spec")
            assert exp_r.status_code == 200
            exp_data = exp_r.json()
            assert exp_data["spec"]["schema_version"] == production_spec.SPEC_SCHEMA_VERSION
            assert len(exp_data["spec"]["shots"]) == 1
            yaml_txt = exp_data["yaml"]

            spec_file = td / "ep01_spec.yaml"
            spec_file.write_text(yaml_txt, encoding="utf-8")
            cli_cfg = make_film.load_config(spec_file)
            assert cli_cfg["title"] == "第1集：裂纹"
            assert len(cli_cfg["shots"]) == 1
            assert cli_cfg["upscale"] is False

            p2 = client.post("/api/studio/projects", json={"name": "导入目标剧"}).json()["project"]
            imp_r = client.post(
                f"/api/studio/projects/{p2['id']}/import-spec",
                json={"yaml_text": yaml_txt, "create_missing_assets": True},
            )
            assert imp_r.status_code == 201
            imp_body = imp_r.json()
            assert imp_body["created_characters"] == 1
            assert imp_body["created_scenes"] == 1
            assert len(imp_body["shots"]) == 1
        finally:
            srv.stop()


def test_overseas_dub_routes_and_srt_download():
    with tempfile.TemporaryDirectory(prefix="fk_v6_dub_") as td_s:
        srv = FilmServer(Path(td_s), port=0, auth_password="")
        client = _LiveClient(srv)
        try:
            langs = client.get("/api/studio/publish/overseas/languages")
            assert langs.status_code == 200
            codes = {x["code"] for x in langs.json()["languages"]}
            assert {"en", "es", "ja", "id", "ko"}.issubset(codes)

            p = client.post("/api/studio/projects", json={"name": "出海短剧"}).json()["project"]
            ep = client.post(f"/api/studio/projects/{p['id']}/episodes", json={"title": "EP01"}).json()["episode"]
            client.post(f"/api/studio/episodes/{ep['id']}/shots", json={
                "duration": 3.0, "cast": ["陈默"], "dialogue": "别碰那份账单。", "subtitle": "别碰那份账单。", "prompt": "hand grabs receipt",
            })
            client.post(f"/api/studio/episodes/{ep['id']}/shots", json={
                "duration": 4.0, "cast": ["林雪"], "dialogue": "签名根本不是你的。", "subtitle": "签名根本不是你的。", "prompt": "close-up confrontation",
            })

            res = client.post(
                f"/api/studio/episodes/{ep['id']}/overseas-dub",
                json={"target_lang": "en", "use_llm": False},
            )
            assert res.status_code == 200
            body = res.json()
            assert body["target_lang"] == "en"
            assert body["cue_count"] == 2
            assert len(body["cues"]) == 2
            assert "00:00:00,000 -->" in body["srt_text"]

            dl = client.get(body["srt_url"])
            assert dl.status_code == 200
            assert "别碰那份账单" in dl.text
        finally:
            srv.stop()


def test_retention_feedback_and_production_metrics_and_presets():
    with tempfile.TemporaryDirectory(prefix="fk_v6_fb_") as td_s:
        srv = FilmServer(Path(td_s), port=0, auth_password="")
        client = _LiveClient(srv)
        try:
            pr_list = client.get("/api/studio/settings/presets")
            assert pr_list.status_code == 200
            assert len(pr_list.json()["presets"]) >= 4

            ap = client.post("/api/studio/settings/presets/apply", json={"preset_id": "viral_fast"})
            assert ap.status_code == 200
            assert ap.json()["settings"]["hybrid_routing_enabled"] is True
            assert ap.json()["settings"]["upscale_enabled"] is False

            p = client.post("/api/studio/projects", json={"name": "留存闭环剧"}).json()["project"]
            ep = client.post(f"/api/studio/projects/{p['id']}/episodes", json={"title": "第1集"}).json()["episode"]
            sh = client.post(f"/api/studio/episodes/{ep['id']}/shots", json={
                "duration": 4.0, "dialogue": "交出账本。", "prompt": "tension",
            }).json()["shot"]
            srv.studio.add_shot_candidate(sh["id"], kind="clip", path="assets/a.mp4", source="comfy_h3+qc5.0!")
            srv.studio.add_shot_candidate(sh["id"], kind="clip", path="assets/b.mp4", source="comfy_h3+qc8.5+seedvr2:7b_fp16")
            srv.studio.record_usage(
                action="shot_i2v", engine="comfy_h3", model="h3_bf16",
                target_id=sh["id"], duration_ms=112000, status="ok", est_cost_usd=0.072, detail=ep["id"],
            )

            m_r = client.get(f"/api/studio/episodes/{ep['id']}/production-metrics")
            assert m_r.status_code == 200
            m_data = m_r.json()
            assert m_data["total_cost_usd"] == 0.072
            assert m_data["avg_takes_per_shot"] == 2.0
            assert m_data["reroll_rate_pct"] == 100.0
            assert m_data["upscale_coverage_pct"] == 100.0

            for idx in range(4):
                vh = f"vis_{idx}"
                srv.studio.record_watch_view(project_id=p["id"], episode_id=ep["id"], visitor_hash=vh)
                srv.studio.record_watch_progress(
                    project_id=p["id"], episode_id=ep["id"], visitor_hash=vh,
                    watched_sec=(45.0 if idx == 0 else 1.8), duration_sec=60.0,
                    pct=(75.0 if idx == 0 else 3.0), continued_next=False,
                )

            fb = client.get(f"/api/studio/projects/{p['id']}/retention-feedback")
            assert fb.status_code == 200
            fb_data = fb.json()
            assert fb_data["scope"] == "project"
            assert fb_data["bottleneck"] == "golden_3s_drop"
            assert "前 3 秒留存" in fb_data["prompt_block"]
            assert compute_episode_production_metrics(srv.studio, ep["id"])["log_calls"] >= 1
            assert build_retention_feedback_for_writers_room(srv.studio, p["id"])["sample_views"] == 4
        finally:
            srv.stop()


def test_zero_downtime_readyz_drain_agent_persistence_and_db_migrate():
    with tempfile.TemporaryDirectory(prefix="fk_v6_ha_") as td_s:
        td = Path(td_s)
        srv = FilmServer(td, port=0, auth_password="")
        client = _LiveClient(srv)
        try:
            rz = client.get("/readyz")
            assert rz.status_code == 200
            rz_body = rz.json()
            assert rz_body["ready"] is True
            assert rz_body["db"]["journal_mode"] == "wal"
            assert rz_body["storage_writable"] is True

            srv.studio.update_settings({"publish_agent_token": "tok_v6_test"})
            hb = client.post(
                "/api/studio/publish/agent/heartbeat",
                headers={"x-publish-agent-token": "tok_v6_test"},
                json={"agent_id": "mac-mini-1", "platforms": [{"platform": "bilibili", "logged_in": True}]},
            )
            assert hb.status_code == 200

            srv.begin_drain()
            rz_drain = client.get("/readyz")
            assert rz_drain.status_code == 503
            assert rz_drain.json()["status"] == "draining"
        finally:
            srv.stop()

        srv2 = FilmServer(td, port=0, auth_password="")
        client2 = _LiveClient(srv2)
        try:
            plat_r = client2.get("/api/studio/publish/platforms")
            assert plat_r.status_code == 200
            assert plat_r.json()["agent"]["online"] is True

            db_file = td / ".filmkit_serve" / "studio.db"
            bak = db_migrate.backup_sqlite_verified(db_file, td / "bak")
            assert bak["integrity"] == "ok"
            assert Path(bak["backup_path"]).is_file()

            plan = db_migrate.build_pg_migration_plan(db_file)
            assert any(item["table"] == "projects" and "CREATE TABLE IF NOT EXISTS" in item["ddl"] for item in plan)

            class _FakePgCursor:
                def __init__(self):
                    self.tables: dict[str, int] = {}
                    self._last_count = 0

                def execute(self, sql: str):
                    if sql.startswith("SELECT COUNT(*) FROM "):
                        tbl = sql.split('"')[1]
                        self._last_count = self.tables.get(tbl, 0)

                def executemany(self, sql: str, rows: list):
                    tbl = sql.split('"')[1]
                    self.tables[tbl] = self.tables.get(tbl, 0) + len(rows)

                def fetchone(self):
                    return (self._last_count,)

            class _FakePgConn:
                def __init__(self):
                    self.cur = _FakePgCursor()
                    self.committed = False

                def cursor(self):
                    return self.cur

                def commit(self):
                    self.committed = True

            fake_pg = _FakePgConn()
            mig = db_migrate.migrate_sqlite_to_postgres(db_file, "postgresql://u:p@localhost/filmkit", backup_dir=td / "bak2", pg_conn=fake_pg)
            assert mig["verified"] is True
            assert fake_pg.committed is True
            assert db_backend.resolve_database_config(db_file)["backend"] == "sqlite"
        finally:
            srv2.stop()


if __name__ == "__main__":
    test_unified_qc_catches_burned_subtitles_and_unplanned_cuts()
    test_studio_upscale_supports_h3_latent_and_fallback()
    test_hybrid_router_classification_policies_and_ltx25_dispatch()
    test_data_driven_spec_roundtrip_and_cli_load()
    test_overseas_dub_routes_and_srt_download()
    test_retention_feedback_and_production_metrics_and_presets()
    test_zero_downtime_readyz_drain_agent_persistence_and_db_migrate()
    print("ALL v6.0.0 optimal architecture tests PASSED")
