#!/usr/bin/env python3
"""FilmKit v5.12.0 离线回归测试：
1) 网站观看统计与完播留存看板（30 分钟去重播放量、独立访客 UV、单调完播进度、追更转化率、目录实时叠加与后台聚合）。
2) 多平台自动化分发增强（TikTok 官方 Content Posting API v2、整剧一键错峰定时排期连发、合集与分级自动提交、Cookie 健康度检测、零 Gemini 规则文案）。
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.publish import adapters, packager
from filmkit.serve.server import FilmServer


def _req(base: str, method: str, path: str, body=None, headers=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if body is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read()


def _req_json(base: str, method: str, path: str, body=None, headers=None):
    st, raw = _req(base, method, path, body=body, headers=headers)
    return st, json.loads(raw.decode("utf-8"))


def _req_status(base: str, method: str, path: str, body=None, headers=None):
    try:
        st, raw = _req(base, method, path, body=body, headers=headers)
        return st, json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", errors="replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"detail": raw}


def _make_dummy_mp4(path: Path) -> None:
    """使用真实 FFmpeg 生成 2.0s 合法竖屏测试成片（>20KB），覆盖 resolve_episode_video / 抽封面 / 无损去重重封全链路。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    ff = vid.find_ffmpeg(None)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", "testsrc2=size=480x854:rate=24:duration=2.0",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=24000:duration=2.0",
        "-t", "2.0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
        "-c:a", "aac", "-b:a", "96k",
        str(path),
    ])


def _seed_public_series(root: Path, base: str) -> tuple[dict, list[dict]]:
    st_p, d_p = _req_json(base, "POST", "/api/studio/projects", {
        "name": "调香室暗战测试剧",
        "slug": "perfume_test",
        "aspect": "vertical",
        "preset": "live_action_drama",
        "visibility": "team",
    })
    assert st_p == 201
    proj = d_p["project"]
    ep1 = d_p["default_episode"]
    st_e2, d_e2 = _req_json(base, "POST", f"/api/studio/projects/{proj['id']}/episodes", {
        "title": "第2集：反转揭幕",
        "slug": "ep02",
        "aspect": "vertical",
    })
    assert st_e2 == 201
    ep2 = d_e2["episode"]

    for ep in (ep1, ep2):
        slug_dir = f"{proj['slug']}_{ep['slug']}"
        mp4 = root / "films" / slug_dir / f"{slug_dir}_final.mp4"
        _make_dummy_mp4(mp4)
    return proj, [ep1, ep2]


def _start_srv(root: Path) -> tuple[FilmServer, str]:
    srv = FilmServer(root, port=0, auth_password="")
    srv.start()
    threading.Thread(target=srv.run_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.port}"
    for _ in range(30):
        try:
            urllib.request.urlopen(f"{base}/health", timeout=1)
            break
        except Exception:
            time.sleep(0.08)
    return srv, base


def test_watch_analytics_dedup_progress_catalog_and_dashboard() -> None:
    with tempfile.TemporaryDirectory(prefix="fk_v5120_watch_") as td:
        root = Path(td)
        srv, base = _start_srv(root)
        try:
            proj, eps = _seed_public_series(root, base)
            ep1, ep2 = eps[0], eps[1]

            # 1) 访客 A（移动端）观看第 1 集：同 30 分钟窗口内重复上报自动去重
            st1, d1 = _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/view",
                {"visitor_id": "vis_alpha_001", "referrer": "https://film.ihasy.com/"},
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile"},
            )
            assert st1 == 200 and d1["ok"] is True and d1["deduplicated"] is False and d1["views_count"] == 1

            st_dup, d_dup = _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/view",
                {"visitor_id": "vis_alpha_001"},
                headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile"},
            )
            assert st_dup == 200 and d_dup["deduplicated"] is True and d_dup["views_count"] == 1

            # 2) 访客 B（桌面端）观看第 1 集 -> 播放量 +1，UV=2
            st2, d2 = _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/view",
                {"visitor_id": "vis_beta_002"},
                headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0"},
            )
            assert st2 == 200 and d2["deduplicated"] is False and d2["views_count"] == 2

            # 3) 完播进度单调上报：25% -> 92%（完播）-> 30%（不能回退）+ 追更下一集
            _, p1 = _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/progress",
                {"visitor_id": "vis_alpha_001", "watched_sec": 15.0, "duration_sec": 60.0, "pct": 25.0},
            )
            assert p1["completed"] is False

            _, p2 = _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/progress",
                {"visitor_id": "vis_alpha_001", "watched_sec": 55.2, "duration_sec": 60.0, "pct": 92.0, "continued_next": True},
            )
            assert p2["completed"] is True and p2["continued_next"] is True

            _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/progress",
                {"visitor_id": "vis_alpha_001", "watched_sec": 18.0, "duration_sec": 60.0, "pct": 30.0},
            )
            _req_json(
                base, "POST", f"/api/public/episodes/{ep1['id']}/progress",
                {"visitor_id": "vis_beta_002", "watched_sec": 30.0, "duration_sec": 60.0, "pct": 50.0},
            )

            # 访客 A 观看第 2 集并完播
            _req_json(base, "POST", f"/api/public/episodes/{ep2['id']}/view", {"visitor_id": "vis_alpha_001"})
            _req_json(
                base, "POST", f"/api/public/episodes/{ep2['id']}/progress",
                {"visitor_id": "vis_alpha_001", "watched_sec": 58.0, "duration_sec": 60.0, "pct": 96.7},
            )

            # 4) 公开目录实时叠加播放量与热播分（不破坏缓存）
            _, cat = _req_json(base, "GET", "/api/public/catalog")
            assert cat["total_views"] == 3
            drama = next(d for d in cat["dramas"] if d["id"] == proj["id"])
            assert drama["views_count"] == 3
            assert drama["unique_viewers"] == 2
            assert drama["hot_score"] > 0
            e1_pub = next(e for e in drama["episodes"] if e["id"] == ep1["id"])
            assert e1_pub["views_count"] == 2
            assert e1_pub["completion_rate"] == 50.0

            # 5) 后台数据看板 API 校验
            _, dash = _req_json(base, "GET", "/api/studio/analytics?days=30")
            wa = dash["watch_analytics"]
            assert wa["summary"]["total_views"] == 3
            assert wa["summary"]["unique_viewers"] == 2
            assert wa["summary"]["mobile_views"] == 1
            assert wa["summary"]["desktop_views"] == 2
            assert 66.0 <= wa["summary"]["avg_completion_rate"] <= 67.0
            assert 33.0 <= wa["summary"]["sequel_conversion_rate"] <= 34.0
            assert len(wa["by_drama"]) == 1
            assert len(wa["by_episode"]) == 2
            assert len(wa["daily_trend"]) == 30

            # 独立 watch 接口校验
            _, wa2 = _req_json(base, "GET", "/api/studio/analytics/watch?days=7")
            assert wa2["days"] == 7 and wa2["summary"]["total_views"] == 3

            # 6) 私密项目禁止公开上报观看
            _req_json(base, "PATCH", f"/api/studio/projects/{proj['id']}", {"visibility": "private"})
            st_priv, _ = _req_status(base, "POST", f"/api/public/episodes/{ep1['id']}/view", {"visitor_id": "vis_x"})
            assert st_priv == 404
        finally:
            srv.stop()


def test_batch_series_scheduler_tiktok_copy_and_cookie_health() -> None:
    with tempfile.TemporaryDirectory(prefix="fk_v5120_pub_") as td:
        root = Path(td)
        old_zero = os.environ.get("FILMKIT_ZERO_GEMINI")
        os.environ["FILMKIT_ZERO_GEMINI"] = "1"
        srv, base = _start_srv(root)
        try:
            proj, eps = _seed_public_series(root, base)

            # 1) 验证 TikTok 已纳入平台注册表与零 API 规则文案生成
            _, plat_res = _req_json(base, "GET", "/api/studio/publish/platforms")
            plat_ids = [p["id"] for p in plat_res["platforms"]]
            assert "tiktok" in plat_ids
            copies = packager.generate_platform_copy(
                proj, eps[0], [{"dialogue": "她闻了一口封样，脸色骤变：原料被人换了！"}],
                ["weixin_channels", "douyin", "tiktok"], {"llm_provider": "gemini"},
            )
            assert set(copies.keys()) == {"weixin_channels", "douyin", "tiktok"}
            assert copies["tiktok"]["source"] == "rule_fallback"
            assert "ShortDrama" in copies["tiktok"]["tags"]

            # 2) 整剧一键定时排期连发（两集错峰 24 小时 + 合集名 + auto_submit + auto_dispatch）
            start_iso = "2026-12-28T18:00:00+08:00"
            st_b, bd = _req_json(
                base, "POST", f"/api/studio/projects/{proj['id']}/publish/batch-series",
                {
                    "platforms": ["douyin", "tiktok"],
                    "start_at": start_iso,
                    "interval_hours": 24,
                    "mode": "publish",
                    "collection_name": "调香室暗战",
                    "auto_submit": True,
                    "auto_dispatch": True,
                },
            )
            assert st_b == 200
            assert bd["scheduled_episodes"] == 2
            assert bd["total_jobs"] == 4
            assert bd["dispatched_count"] == 4
            assert bd["schedule_plan"][0]["scheduled_at"] == "2026-12-28T18:00:00+08:00"
            assert bd["schedule_plan"][1]["scheduled_at"] == "2026-12-29T18:00:00+08:00"

            dy_jobs = [j for j in bd["jobs"] if j["platform"] == "douyin"]
            tk_jobs = [j for j in bd["jobs"] if j["platform"] == "tiktok"]
            assert len(dy_jobs) == 2 and dy_jobs[0]["scheduled_at"] == "2026-12-28T18:00:00+08:00"
            assert dy_jobs[1]["scheduled_at"] == "2026-12-29T18:00:00+08:00"
            assert all(j["collection_name"] == "调香室暗战" and j["auto_submit"] is True for j in dy_jobs)
            assert all(j["scheduled_at"] == "" for j in tk_jobs)

            # 验证 ZIP 打包内 manifest.json 包含 collection_name
            st_zip, raw_zip = _req(base, "GET", f"/api/studio/episodes/{eps[0]['id']}/publish/bundle.zip")
            assert st_zip == 200
            with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                assert all(p.get("collection_name") == "调香室暗战" for p in manifest["platforms"])

            # 3) 模拟本机 Mac 分发代理上报心跳含 Cookie 过期/即将到期健康度 -> cookie-health 接口准确预警
            st_hb, _ = _req_json(
                base, "POST", "/api/studio/publish/agent/heartbeat",
                {
                    "agent_id": "mac-test",
                    "playwright": True,
                    "patchright": True,
                    "biliup": True,
                    "chrome": True,
                    "platforms": [
                        {"platform": "douyin", "name": "抖音", "logged_in": True, "cookie_health": "expiring", "cookie_age_days": 22.0, "engine": "patchright", "note": "即将到期"},
                        {"platform": "weixin_channels", "name": "微信视频号", "logged_in": False, "cookie_health": "expired", "cookie_age_days": 30.0, "engine": "patchright", "note": "已过期"},
                    ],
                    "active_job_ids": [],
                },
            )
            assert st_hb == 200
            _, ch = _req_json(base, "GET", "/api/studio/publish/cookie-health")
            assert ch["agent_online"] is True
            assert ch["patchright"] is True
            assert len(ch["warnings"]) == 2
            assert any("抖音" in w for w in ch["warnings"])
            assert any("微信视频号" in w for w in ch["warnings"])

            # 4) 验证 claim 返回 collection_name 与 auto_submit
            _, cl_res = _req_json(
                base, "POST", "/api/studio/publish/agent/claim",
                {"agent_id": "mac-test", "platforms": ["douyin"]},
            )
            claim = cl_res["job"]
            assert claim is not None
            assert claim["collection_name"] == "调香室暗战"
            assert claim["auto_submit"] is True
        finally:
            srv.stop()
            if old_zero is None:
                os.environ.pop("FILMKIT_ZERO_GEMINI", None)
            else:
                os.environ["FILMKIT_ZERO_GEMINI"] = old_zero


def test_tiktok_api_v2_and_cookie_health_inspection() -> None:
    with tempfile.TemporaryDirectory(prefix="fk_v5120_tk_") as td:
        prof_root = Path(td) / "profiles"
        tk_dir = adapters.profile_dir_for("tiktok", prof_root)
        tok_file = tk_dir / "token.json"
        tok_file.write_text(json.dumps({
            "access_token": "old_tok",
            "refresh_token": "ref_tok_123",
            "client_key": "ck_1",
            "client_secret": "cs_1",
            "expires_at": time.time() - 60,
        }), encoding="utf-8")

        mp4 = Path(td) / "clip.mp4"
        mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"A" * 4096)

        calls: list[tuple[str, str]] = []

        class _FakeResp:
            def __init__(self, body: dict, status: int = 200):
                self._raw = json.dumps(body).encode("utf-8")
                self.status = status

            def read(self) -> bytes:
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=30):
            url = req.full_url if isinstance(req, urllib.request.Request) else str(req)
            method = req.get_method() if isinstance(req, urllib.request.Request) else "GET"
            calls.append((method, url))
            if "oauth/token" in url:
                return _FakeResp({"access_token": "fresh_tok_999", "refresh_token": "ref_tok_456", "expires_in": 86400})
            if "post/publish/video/init" in url:
                body = json.loads(req.data.decode("utf-8"))
                assert body["post_info"]["is_aigc"] is True
                return _FakeResp({"data": {"publish_id": "pub_tk_001", "upload_url": "https://upload.tiktokapis.com/chunk/1"}, "error": {"code": "ok"}})
            if "upload.tiktokapis.com" in url:
                assert req.get_header("Content-range").startswith("bytes 0-")
                return _FakeResp({}, status=201)
            if "status/fetch" in url:
                return _FakeResp({"data": {"status": "PUBLISH_COMPLETE"}, "error": {"code": "ok"}})
            raise AssertionError(f"unexpected url: {url}")

        logs: list[str] = []
        with patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            res = adapters.publish_via_tiktok_api(
                {"title": "Perfume Sabotage Ep1", "tags": ["ShortDrama", "PlotTwist"], "mode": "publish"},
                mp4,
                None,
                profiles_root=prof_root,
                on_log=logs.append,
            )
        assert res["status"] == "published"
        assert "pub_tk_001" in res["detail"]
        assert len(calls) == 4
        saved_tok = json.loads(tok_file.read_text(encoding="utf-8"))
        assert saved_tok["access_token"] == "fresh_tok_999"

        # Chromium Cookies SQLite 健康度检测（expiring < 48h）
        dy_dir = adapters.profile_dir_for("douyin", prof_root)
        cookies_db = dy_dir / "Default" / "Cookies"
        cookies_db.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(cookies_db))
        conn.execute(
            "CREATE TABLE cookies (host_key TEXT, name TEXT, expires_utc INTEGER, encrypted_value BLOB, value TEXT)"
        )
        exp_us = int((time.time() + 12 * 3600 + 11644473600) * 1_000_000)
        conn.execute(
            "INSERT INTO cookies VALUES ('.douyin.com', 'sessionid', ?, ?, 'val123')",
            (exp_us, b"enc"),
        )
        conn.commit()
        conn.close()
        st = adapters.detect_platform_status("douyin", prof_root)
        assert st["logged_in"] is True
        assert st["cookie_health"] == "expiring"
        assert st["expires_in_hours"] is not None and 10.0 <= st["expires_in_hours"] <= 13.0


if __name__ == "__main__":
    test_watch_analytics_dedup_progress_catalog_and_dashboard()
    test_batch_series_scheduler_tiktok_copy_and_cookie_health()
    test_tiktok_api_v2_and_cookie_health_inspection()
    print("ALL v5.12.0 ANALYTICS & AUTO-PUBLISH TESTS PASSED")
