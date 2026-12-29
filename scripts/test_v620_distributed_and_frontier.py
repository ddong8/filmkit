"""v6.2.0 多副本分布式协同、可观测性、对象存储、逐镜出海对口型、两段式精拍与自动质检自愈全量测试。"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.publish import overseas_dub
from filmkit.serve import cluster_coord, engines, media_cdn, metrics, qc_autoheal, storage_backend
from filmkit.serve.engine_adapters import hybrid_router, lipsync_cloud
from filmkit.serve.server import FilmServer


class _Resp:
    def __init__(self, status_code: int, raw: bytes):
        self.status_code = status_code
        self.raw = raw
        self.text = raw.decode("utf-8", errors="replace")

    def json(self):
        return json.loads(self.text)


class _LiveClient:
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

    def _req(self, method: str, path: str, *, json_body=None, headers: dict[str, str] | None = None) -> _Resp:
        hdrs = dict(headers or {})
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return _Resp(r.status, r.read())
        except urllib.error.HTTPError as exc:
            return _Resp(exc.code, exc.read())

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> _Resp:
        return self._req("GET", path, headers=headers)

    def post(self, path: str, *, json=None, headers: dict[str, str] | None = None) -> _Resp:
        return self._req("POST", path, json_body=json, headers=headers)


def test_cluster_coordinator_metrics_and_storage_abstraction():
    # 1) Advisory lock key 确定性与有符号 int64 范围
    k1 = cluster_coord.advisory_lock_key("leader", "prewarm_cdn")
    k2 = cluster_coord.advisory_lock_key("leader", "prewarm_cdn")
    k3 = cluster_coord.advisory_lock_key("leader", "compute_watchdog")
    assert k1 == k2 and k1 != k3
    assert -(2**63) <= k1 < 2**63

    coord = cluster_coord.ClusterCoordinator(pg_url="", instance_id="inst-a")
    assert coord.try_acquire_leader("prewarm_cdn") is True
    assert coord.is_leader("prewarm_cdn") is True
    assert coord.status()["mode"] == "local_single"
    coord.release_leader("prewarm_cdn")
    assert coord.is_leader("prewarm_cdn") is False
    coord.close()

    # 2) Prometheus 路由归一化防基数爆炸
    assert metrics.normalize_route_label("/api/studio/projects/a1b2c3d4e5/episodes") == "/api/studio/projects/:id/episodes"
    assert metrics.normalize_route_label("/assets/index-B8rLQF9Q.js") == "/assets/:file"

    # 3) 对象存储镜像 + 冷节点拉回本地热缓存（Mock S3 客户端）
    with tempfile.TemporaryDirectory(prefix="fk_v62_stor_") as td_s:
        td = Path(td_s)
        bucket_store: dict[tuple[str, str], bytes] = {}

        class _FakeS3:
            def upload_file(self, filename: str, bucket: str, key: str):
                bucket_store[(bucket, key)] = Path(filename).read_bytes()

            def download_file(self, bucket: str, key: str, filename: str):
                data = bucket_store[(bucket, key)]
                Path(filename).write_bytes(data)

        cfg = media_cdn.S3Config(
            endpoint="https://r2.example.com",
            bucket="filmkit-media",
            access_key="ak",
            secret_key="sk",
            region="auto",
            prefix="prod",
            public_base_url="https://cdn.example.com",
        )
        backend = storage_backend.MediaStorageBackend(td, s3_cfg=cfg, s3_client=_FakeS3())
        assert backend.mode == "s3_mirror_hot_cache" and backend.multi_node_ready is True

        f_local = td / "assets" / "demo" / "shot1.mp4"
        f_local.parent.mkdir(parents=True, exist_ok=True)
        f_local.write_bytes(b"FAKE_MP4_PAYLOAD_12345")
        up = backend.mirror_to_remote("assets/demo/shot1.mp4")
        assert up["mirrored"] is True and up["public_url"].endswith("/prod/media/assets/demo/shot1.mp4")

        # 模拟冷节点本地文件缺失 -> ensure_local 自动从对象存储拉回
        f_local.unlink()
        assert not f_local.exists()
        pulled = backend.ensure_local("assets/demo/shot1.mp4")
        assert pulled is not None and pulled.read_bytes() == b"FAKE_MP4_PAYLOAD_12345"


def test_per_shot_overseas_lipsync_and_cloud_adapter():
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="fk_v62_lip_") as td_s:
        td = Path(td_s)
        # 1) 测试云端商业对口型适配器（Sync Labs 提交 + 轮询 + 下载）
        src_v = td / "src.mp4"
        subprocess.run(
            [
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x1e293b:s=360x640:r=24:d=4.5",
                "-f", "lavfi", "-i", "sine=frequency=220:duration=4.5:sample_rate=24000",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                str(src_v),
            ],
            check=True, capture_output=True,
        )
        sample_wav = td / "dlg.wav"
        subprocess.run(
            [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1.0:sample_rate=24000", str(sample_wav)],
            check=True, capture_output=True,
        )

        calls: list[tuple[str, str]] = []

        def _fake_http(url, *, method="GET", headers=None, payload=None, timeout=30.0):
            calls.append((method, url))
            if method == "POST":
                return {"id": "sync_job_1", "status": "PENDING"}
            return {"id": "sync_job_1", "status": "COMPLETED", "outputUrl": "https://cdn.sync.so/out.mp4"}

        def _fake_dl(_url, dst: Path):
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src_v.read_bytes())
            return dst

        cloud_res = lipsync_cloud.run_cloud_lipsync(
            src_v,
            sample_wav,
            td / "cloud_out.mp4",
            lang="en",
            settings={"lipsync_cloud_provider": "sync_labs", "lipsync_cloud_api_key": "sk-test-sync"},
            poll_interval=0.01,
            http_json_fn=_fake_http,
            download_fn=_fake_dl,
        )
        assert cloud_res["provider"] == "sync_labs" and cloud_res["model"] == "sync-3"
        assert len(calls) == 2

        # 2) 逐镜精准对口型切片：4.5s 片源中只有 1.0-2.2s 和 3.0-4.0s 有对白 -> 仅切出 2 个对白片段送入对口型，空镜零损耗保留
        def _fake_tts(_txt: str, _voice: str, dst: Path) -> Path:
            w = dst.with_suffix(".wav")
            w.write_bytes(sample_wav.read_bytes())
            return w

        sliced_durs: list[float] = []

        def _seg_lip(clip_v: Path, _wav: Path, _lang: str) -> Path:
            sliced_durs.append(float(vid.probe_duration(clip_v, ff, fp) or 0.0))
            return clip_v

        pkg = overseas_dub.synthesize_overseas_dub_video(
            src_v,
            [
                overseas_dub.DubCue(idx=1, start_sec=1.0, end_sec=2.2, source_text="第一句", target_text="Line one."),
                overseas_dub.DubCue(idx=2, start_sec=3.0, end_sec=4.0, source_text="第二句", target_text="Line two."),
            ],
            "en",
            td / "out_per_shot",
            tts_synth=_fake_tts,
            lip_sync_runner=_seg_lip,
            per_shot_lip_sync=True,
            burn_subtitles=False,
            ffmpeg=ff,
        )
        assert pkg["lip_synced"] is True
        assert pkg["lip_synced_segments"] == 2
        assert len(sliced_durs) == 2 and all(d < 2.0 for d in sliced_durs)
        assert vid.mp4_valid(Path(pkg["dubbed_video"]), ff, fp)


def test_unified_routing_draft_to_hero_autoheal_metrics_and_agent_sync():
    with tempfile.TemporaryDirectory(prefix="fk_v62_srv_") as td_s:
        td = Path(td_s)
        srv = FilmServer(td, port=0, auth_password="")
        client = _LiveClient(srv)
        try:
            # 1) /metrics & /readyz & /storage/status 全面核验
            rm = client.get("/metrics")
            assert rm.status_code == 200
            assert "filmkit_up{" in rm.text and "filmkit_inventory_total{" in rm.text
            assert "filmkit_http_requests_total{" in rm.text

            rz = client.get("/readyz").json()
            assert rz["ready"] is True and "cluster" in rz

            ss = client.get("/api/studio/storage/status").json()
            assert ss["media_storage"]["mode"] == "local_pvc" and "cluster" in ss

            # 2) 单轨路由（含 volc_ark 与 draft_fast）+ 两段式草稿升精拍（含 180° 轴线护栏与剧情确认铁律）
            st_draft = {"comfy_host": "http://127.0.0.1:8188", "hybrid_routing_enabled": True, "hybrid_routing_policy": "draft_fast"}
            assert engines.resolve_shot_video_engine({"dialogue": "你好"}, {}, st_draft, comfy_ready=True) == "comfy_ltx25"
            st_ark = {"video_api_base_url": "https://ark.cn-beijing.volces.com/api/v3", "video_api_key": "k", "hybrid_routing_enabled": True, "hybrid_routing_policy": "quality_first"}
            assert engines.resolve_shot_video_engine({"dialogue": "你好"}, {}, st_ark, comfy_ready=False) == "openai_compat"

            p = client.post("/api/studio/projects", json={"name": "v62精拍剧"}).json()["project"]
            ep = client.post(f"/api/studio/projects/{p['id']}/episodes", json={"title": "第1集"}).json()["episode"]
            s1 = client.post(
                f"/api/studio/episodes/{ep['id']}/shots",
                json={"duration": 4.0, "shot_scale": "two_shot", "cast": ["甲", "乙"], "dialogue": "交出账本！", "prompt": "two characters face off"},
            ).json()["shot"]
            s2 = client.post(
                f"/api/studio/episodes/{ep['id']}/shots",
                json={"duration": 3.0, "shot_scale": "wide", "cast": [], "dialogue": "", "prompt": "rainy courtyard"},
            ).json()["shot"]
            srv.studio.add_shot_candidate(s1["id"], kind="clip", path="assets/s1.mp4", source="comfy_ltx25+qc8.5")
            srv.studio.add_shot_candidate(s2["id"], kind="clip", path="assets/s2.mp4", source="comfy_h3+qc4.1!")

            # 未确认剧情时禁止升级旗舰精拍（409 拦截）
            r_block = client.post(f"/api/studio/episodes/{ep['id']}/upgrade-draft-to-hero", json={})
            assert r_block.status_code == 409

            # 确认剧情后成功规划升级并给双人镜注入 180° 空间轴线护栏
            srv.studio.confirm_episode_story(ep["id"], True)
            r_up = client.post(
                f"/api/studio/episodes/{ep['id']}/upgrade-draft-to-hero",
                json={"apply_spatial_guardrail": True, "launch_batch": False},
            )
            assert r_up.status_code == 200
            up_body = r_up.json()
            assert up_body["guardrails_applied"] == 1
            s1_after = srv.studio.get_shot(s1["id"])
            assert "180-degree" in (s1_after["prompt"] or "")
            assert hybrid_router.build_180_spatial_guardrail(s1) != ""

            # 3) 瑕疵镜闭环自动自愈（重拍 -> 复检 -> 更优才自动上位，不碰合格镜）
            mock_clip = td / "assets" / "healed_s2.mp4"
            mock_clip.parent.mkdir(parents=True, exist_ok=True)
            mock_clip.write_bytes(b"0" * 4096)

            def _mock_reroll(_shot, attempt: int, _strategy: dict):
                return "assets/healed_s2.mp4", f"comfy_h3_try{attempt}"

            def _mock_qc(_p: Path, _shot: dict):
                return {"passed": True, "score": 8.9, "issues": []}

            ah = qc_autoheal.run_episode_qc_autoheal(
                srv.studio, td, ep["id"], min_score=7.5, max_attempts=2, reroll_fn=_mock_reroll, qc_fn=_mock_qc
            )
            assert ah["target_count"] == 1 and ah["healed_count"] == 1 and ah["promoted_shots"] == [s2["id"]]
            s2_after = srv.studio.get_shot(s2["id"])
            assert "qc8.9" in (s2_after["active_candidate"]["source"] or "") and "!" not in (s2_after["active_candidate"]["source"] or "")

            # 4) 跨副本批量取消信号
            srv.studio.save_batch_job(f"episode:{ep['id']}", "episode", {"running": True, "mode": "animate", "total": 2, "done": 0})
            rc = client.post(f"/api/studio/episodes/{ep['id']}/batch-cancel")
            assert rc.status_code == 200 and rc.json()["canceled"] is True
            assert srv.studio.is_batch_cancel_requested(f"episode:{ep['id']}") is True

            # 5) 分发代理自动回采外部平台战报（零人工数据飞轮）
            srv.studio.update_settings({"publish_agent_token": "agent-secret-tok"})
            r_ag = client.post(
                "/api/studio/publish/agent/metrics-report",
                headers={"x-publish-agent-token": "agent-secret-tok"},
                json={
                    "agent_id": "mac-publisher-1",
                    "items": [
                        {
                            "episode_id": ep["id"],
                            "platform": "weixin_channels",
                            "views": 12000,
                            "hook_3s_rate": 64.5,
                            "retention_30s_rate": 42.0,
                            "completion_rate": 29.0,
                        }
                    ],
                },
            )
            assert r_ag.status_code == 200 and r_ag.json()["saved_count"] == 1
            r_ext = client.get(f"/api/studio/projects/{p['id']}/external-metrics").json()
            assert len(r_ext["items"]) == 1
            assert r_ext["agent_last_sync"]["agent_id"] == "mac-publisher-1"
        finally:
            srv.stop()


def test_live_http_autoheal_and_media_storage_hot_paths():
    """端到端验证 v6.2.1 两大真热路径闭环：
    1) POST /episodes/{eid}/reroll-qc-failed (auto_heal=True, sync_run=True) 真实执行 run_episode_qc_autoheal，
       既验证达标候选自动上位，也验证低分重试自动回退不降级；
    2) POST /api/assets/upload 自动异步镜像到远端对象存储，删除本地文件后 GET /api/assets 与 GET /api/film
       透明从对象存储回源热缓存返回 HTTP 200 与完整字节。
    """
    with tempfile.TemporaryDirectory(prefix="fk_v621_hot_") as td_s:
        td = Path(td_s)
        srv = FilmServer(td, port=0, auth_password="")
        bucket_store: dict[tuple[str, str], bytes] = {}
        uploaded_ev = threading.Event()

        class _FakeS3:
            def upload_file(self, filename: str, bucket: str, key: str):
                bucket_store[(bucket, key)] = Path(filename).read_bytes()
                uploaded_ev.set()

            def download_file(self, bucket: str, key: str, filename: str):
                Path(filename).write_bytes(bucket_store[(bucket, key)])

        s3_cfg = media_cdn.S3Config(
            endpoint="https://r2.example.com",
            bucket="filmkit-live",
            access_key="ak",
            secret_key="sk",
            region="auto",
            prefix="prod",
            public_base_url="https://cdn.example.com",
        )
        srv._media_storage_override = storage_backend.MediaStorageBackend(td, s3_cfg=s3_cfg, s3_client=_FakeS3())
        client = _LiveClient(srv)
        try:
            # 1) 测试 live HTTP auto_heal=True（含成功自愈上位 + 低分重试防降级回退）
            p = client.post("/api/studio/projects", json={"name": "热路径自愈剧"}).json()["project"]
            ep = client.post(f"/api/studio/projects/{p['id']}/episodes", json={"title": "第1集"}).json()["episode"]
            s_ok = client.post(f"/api/studio/episodes/{ep['id']}/shots", json={"duration": 3.5, "prompt": "shot ok"}).json()["shot"]
            s_bad = client.post(f"/api/studio/episodes/{ep['id']}/shots", json={"duration": 3.5, "prompt": "shot bad"}).json()["shot"]
            s_low = client.post(f"/api/studio/episodes/{ep['id']}/shots", json={"duration": 3.5, "prompt": "shot low"}).json()["shot"]

            srv.studio.add_shot_candidate(s_ok["id"], kind="clip", path="assets/ok.mp4", source="comfy_h3+qc8.8")
            srv.studio.add_shot_candidate(s_bad["id"], kind="clip", path="assets/bad.mp4", source="comfy_h3+qc4.0!")
            s_low_init = srv.studio.add_shot_candidate(s_low["id"], kind="clip", path="assets/low.mp4", source="comfy_h3+qc7.0")
            orig_low_cid = s_low_init["active_candidate_id"]

            heal_file = td / "assets" / "healed_http.mp4"
            heal_file.parent.mkdir(parents=True, exist_ok=True)
            heal_file.write_bytes(b"HEALED_VIDEO_BYTES" * 200)

            def _srv_reroll(shot: dict, attempt: int, _strategy: dict):
                return "assets/healed_http.mp4", f"comfy_h3_t{attempt}"

            def _srv_qc(_p: Path, shot: dict):
                if shot["id"] == s_bad["id"]:
                    return {"passed": True, "score": 8.7, "issues": []}
                # s_low 重试分数更低（5.2 失败） -> 必须保留原有 7.0 候选，绝不降级
                return {"passed": False, "score": 5.2, "issues": ["retry worse"]}

            srv._autoheal_reroll_fn = _srv_reroll
            srv._autoheal_qc_fn = _srv_qc

            r_ah = client.post(
                f"/api/studio/episodes/{ep['id']}/reroll-qc-failed",
                json={"auto_heal": True, "min_qc_score": 7.5, "max_attempts": 1, "sync_run": True},
            )
            assert r_ah.status_code == 200, r_ah.text
            ah_body = r_ah.json()
            assert ah_body["auto_heal"] is True
            assert ah_body["report"]["healed_count"] == 1
            assert s_bad["id"] in ah_body["report"]["promoted_shots"]
            assert s_low["id"] in ah_body["report"]["still_failed"]
            assert "qc8.7" in srv.studio.get_shot(s_bad["id"])["active_candidate"]["source"]
            # 验证防降级保护：s_low 仍停留在原有更高分的 7.0 候选
            assert srv.studio.get_shot(s_low["id"])["active_candidate_id"] == orig_low_cid

            # 2) 测试上传自动镜像 + 冷节点本地删文件后 GET /api/assets 自动回源热缓存
            raw_payload = b"COLD_NODE_ASSET_CONTENT_V621"
            req_up = urllib.request.Request(
                f"{client.base}/api/assets/upload?title=coldtest&filename=hero.png",
                data=raw_payload,
                headers={"Content-Type": "application/octet-stream"},
                method="POST",
            )
            with urllib.request.urlopen(req_up, timeout=10) as r:
                up_info = json.loads(r.read().decode("utf-8"))
            assert uploaded_ev.wait(timeout=5.0), "后台对象存储异步镜像未触发"
            local_asset = td / up_info["root_path"]
            assert local_asset.is_file()
            local_asset.unlink()
            assert not local_asset.exists()

            # 冷节点 GET /api/assets 自动拉回并返回 200 与完全一致字节
            r_get = client.get(f"/api/assets?path={up_info['root_path']}")
            assert r_get.status_code == 200 and r_get.raw == raw_payload
            assert local_asset.is_file()

            # 3) 测试冷节点 GET /api/film 自动回源拉回缺失成片
            film_rel = "films/cold_ep/cold_ep_final.mp4"
            film_bytes = b"MP4_COLD_FILM_BYTES" * 100
            bucket_store[("filmkit-live", f"prod/media/{film_rel}")] = film_bytes
            t = srv.store.add_task("冷节点成片", "title: cold", "local", "films/cold_ep")
            srv.store.claim(t["id"], root=td)
            srv.store.finish(t["id"], "succeeded", exit_code=0, final_output=film_rel)
            r_film = client.get(f"/api/film?id={t['id']}")
            assert r_film.status_code == 200 and r_film.raw == film_bytes
        finally:
            srv.stop()


if __name__ == "__main__":
    test_cluster_coordinator_metrics_and_storage_abstraction()
    test_per_shot_overseas_lipsync_and_cloud_adapter()
    test_unified_routing_draft_to_hero_autoheal_metrics_and_agent_sync()
    test_live_http_autoheal_and_media_storage_hot_paths()
    print("ALL v6.2.1 distributed, hot-path & frontier tests PASSED!")
