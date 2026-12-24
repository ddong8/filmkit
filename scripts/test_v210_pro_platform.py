"""v2.1.0 Pro Platform 全链路回归测试（纯 Python 标准库 + FFmpeg + 本地 Mock HTTP）：
1) 多轨可视化时间轴（真实波形抽取 / 3帧缩略图胶片条 / BPM 节拍网格 / 批量裁剪与排序保存）
2) 多租户账号体系与 RBAC 隔离（旧单口令兼容 / 团队多用户登录 / tenant 跨租户拦截 / private 项目隔离 / viewer 写保护 / 受信 SSO 反代头）
3) 自适应 2 秒 HLS 流 + 纯标准库 AWS SigV4 S3/MinIO CDN 上传 + 302 边缘加速 + filmkit-backups/ 安全红线拦截
4) 常驻 GPU 集群池并发探活、队列负载感知调度与一键远端节点安装脚本
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve import gpu_pool, media_cdn
from filmkit.serve.server import FilmServer


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _make_client():
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPCookieProcessor(jar),
    )
    return opener, jar


def _req(opener, base: str, method: str, path: str, body=None, headers: dict | None = None):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=20) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            parsed = json.loads(raw.decode("utf-8")) if "json" in ctype else raw
            return int(resp.status), parsed, dict(resp.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except Exception:
            parsed = raw
        return int(e.code), parsed, dict(e.headers)


def _gen_tone_clip(ff: str, out_mp4: Path, freq: int, dur: float = 2.4) -> None:
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c=0x264653:s=320x568:r=24:d={dur}",
        "-f", "lavfi", "-i", f"sine=frequency={freq}:sample_rate=44100:duration={dur}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k",
        str(out_mp4),
    ])


def _start_mock_s3():
    store: dict[str, bytes] = {}
    auth_headers: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_HEAD(self):
            auth_headers.append(self.headers.get("Authorization", ""))
            self.send_response(200)
            self.end_headers()

        def do_PUT(self):
            auth_headers.append(self.headers.get("Authorization", ""))
            ln = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(ln) if ln > 0 else b""
            store[self.path.lstrip("/")] = body
            self.send_response(200)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", store, auth_headers


def _start_mock_comfy(gpu_name: str, vram_total_gb: float, vram_free_gb: float, queue_running: int):
    state = {"down": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            if state["down"]:
                self.send_response(503)
                self.end_headers()
                return
            if self.path == "/system_stats":
                payload = {
                    "devices": [{
                        "name": gpu_name,
                        "vram_total": int(vram_total_gb * (1024 ** 3)),
                        "vram_free": int(vram_free_gb * (1024 ** 3)),
                    }]
                }
            elif self.path == "/queue":
                payload = {
                    "queue_running": [["id", i] for i in range(queue_running)],
                    "queue_pending": [],
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", state


def test_cdn_backup_redline():
    for bad in ("filmkit-backups", "filmkit-backups/ep01", "backups", "FILMKIT-BACKUPS/x"):
        try:
            media_cdn.sanitize_cdn_prefix(bad)
            raise AssertionError(f"应当拦截危险前缀: {bad}")
        except ValueError:
            pass
    assert media_cdn.sanitize_cdn_prefix("filmkit-cdn") == "filmkit-cdn"
    print("  [PASS] filmkit-backups/ 安全红线前缀拦截正常")


def test_full_pro_platform():
    ff = vid.find_ffmpeg(None)
    s3_srv, s3_url, s3_store, s3_auths = _start_mock_s3()
    gpu_busy_srv, gpu_busy_url, _gpu_busy_state = _start_mock_comfy("NVIDIA RTX 4090 (Busy)", 24.0, 12.0, queue_running=2)
    gpu_idle_srv, gpu_idle_url, gpu_idle_state = _start_mock_comfy("NVIDIA RTX 4090 (Idle)", 24.0, 21.5, queue_running=0)

    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            srv = FilmServer(root, port=0, workers=0, auth_password="admin_secret")
            srv.start()
            threading.Thread(target=srv.run_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.port}"

            try:
                # 1. 多租户与 RBAC 鉴权测试
                anon_op, _ = _make_client()
                code, _, _ = _req(anon_op, base, "GET", "/api/studio/projects")
                assert code == 401, f"未登录应当 401，实际 {code}"

                admin_op, _ = _make_client()
                code, data, _ = _req(admin_op, base, "POST", "/api/login", {"password": "admin_secret"})
                assert code == 200 and data.get("ok"), f"旧单口令登录失败: {code} {data}"
                code, me, _ = _req(admin_op, base, "GET", "/api/auth/me")
                assert code == 200 and me["user"]["role"] == "admin"

                # 密码过短(<6位)应当 400 拦截
                code, _, _ = _req(admin_op, base, "POST", "/api/studio/users", {
                    "username": "weak_u", "password": "123", "role": "editor",
                })
                assert code == 400, f"弱密码应当 400，实际 {code}"

                # 创建三个团队成员：tenant_a(editor/viewer) 与 tenant_b(editor)
                code, r1, _ = _req(admin_op, base, "POST", "/api/studio/users", {
                    "username": "editor_a", "password": "pass_a123", "display_name": "A组导演",
                    "role": "editor", "tenant_id": "tenant_a",
                })
                assert code == 201 and r1["user"]["tenant_id"] == "tenant_a", f"创建失败: {code} {r1}"
                code, r2, _ = _req(admin_op, base, "POST", "/api/studio/users", {
                    "username": "viewer_a", "password": "pass_va123", "display_name": "A组制片审片",
                    "role": "viewer", "tenant_id": "tenant_a",
                })
                assert code == 201, f"创建失败: {code} {r2}"
                code, r3, _ = _req(admin_op, base, "POST", "/api/studio/users", {
                    "username": "editor_b", "password": "pass_b123", "display_name": "B组导演",
                    "role": "editor", "tenant_id": "tenant_b",
                })
                assert code == 201, f"创建失败: {code} {r3}"

                # editor_a 登录并创建团队项目 + 私有项目
                ed_a_op, _ = _make_client()
                code, _, _ = _req(ed_a_op, base, "POST", "/api/login", {"username": "editor_a", "password": "pass_a123"})
                assert code == 200
                code, pa_team, _ = _req(ed_a_op, base, "POST", "/api/studio/projects", {
                    "name": "A组团队短剧", "visibility": "team", "preset": "chinese_viral_skit",
                })
                assert code == 201
                pid_team = pa_team["project"]["id"]
                eid_team = pa_team["default_episode"]["id"]
                slug_team = f"{pa_team['project']['slug']}_{pa_team['default_episode']['slug']}"

                code, pa_priv, _ = _req(ed_a_op, base, "POST", "/api/studio/projects", {
                    "name": "A组个人私密项目", "visibility": "private",
                })
                assert code == 201
                pid_priv = pa_priv["project"]["id"]

                # editor_b（不同租户）既看不到 A 组列表，直查 A 组剧集与用户列表也被 403 拦截
                ed_b_op, _ = _make_client()
                code, _, _ = _req(ed_b_op, base, "POST", "/api/login", {"username": "editor_b", "password": "pass_b123"})
                assert code == 200
                code, b_projs, _ = _req(ed_b_op, base, "GET", "/api/studio/projects")
                assert code == 200 and len(b_projs["projects"]) == 0, f"B 组不应看到 A 组项目: {b_projs}"
                code, _, _ = _req(ed_b_op, base, "GET", f"/api/studio/projects/{pid_team}/episodes")
                assert code == 403, f"跨租户直查项目应当 403，实际 {code}"
                code, _, _ = _req(ed_b_op, base, "GET", "/api/studio/users")
                assert code == 403, f"非管理员查用户列表应当 403，实际 {code}"

                # viewer_a（同租户只读观察者）可看团队项目、看不到私有项目、禁止一切写操作
                vw_a_op, _ = _make_client()
                code, _, _ = _req(vw_a_op, base, "POST", "/api/login", {"username": "viewer_a", "password": "pass_va123"})
                assert code == 200
                code, va_projs, _ = _req(vw_a_op, base, "GET", "/api/studio/projects")
                va_ids = [p["id"] for p in va_projs["projects"]]
                assert pid_team in va_ids and pid_priv not in va_ids, f"viewer 可见性异常: {va_ids}"
                code, _, _ = _req(vw_a_op, base, "POST", "/api/studio/projects", {"name": "非法写入"})
                assert code == 403, f"viewer 写入应当 403，实际 {code}"

                # 受信 SSO 反代头测试
                os.environ["FILMKIT_TRUST_SSO_HEADER"] = "1"
                try:
                    sso_op, _ = _make_client()
                    code, sso_me, _ = _req(sso_op, base, "GET", "/api/auth/me", headers={
                        "X-Filmkit-User": "sso_alice",
                        "X-Filmkit-Role": "editor",
                        "X-Filmkit-Tenant": "tenant_sso",
                    })
                    assert code == 200 and sso_me["user"]["username"] == "sso_alice"
                    assert sso_me["user"]["tenant_id"] == "tenant_sso"
                finally:
                    os.environ.pop("FILMKIT_TRUST_SSO_HEADER", None)
                print("  [PASS] 多租户账号、跨租户隔离、私有项目、viewer 只读门禁与 SSO 头全部通过")

                # 2. 多轨可视化时间轴测试（真实声波 + 缩略图胶片条 + BPM 拍点 + 裁剪与重排保存）
                clip1_rel = f"assets/{slug_team}/shot_01.mp4"
                clip2_rel = f"assets/{slug_team}/shot_02.mp4"
                _gen_tone_clip(ff, root / clip1_rel, freq=440, dur=2.2)
                _gen_tone_clip(ff, root / clip2_rel, freq=660, dur=2.6)

                _, sr1, _ = _req(admin_op, base, "POST", f"/api/studio/episodes/{eid_team}/shots", {
                    "shot_type": "clip", "duration": 2.2, "dialogue": "开场第一句台词", "subtitle": "开场第一句台词", "sfx": "whoosh",
                })
                _, sr2, _ = _req(admin_op, base, "POST", f"/api/studio/episodes/{eid_team}/shots", {
                    "shot_type": "clip", "duration": 2.6, "dialogue": "第二镜反转台词", "subtitle": "第二镜反转台词", "sfx": "boom",
                })
                s1, s2 = sr1["shot"], sr2["shot"]
                _req(admin_op, base, "PATCH", f"/api/studio/shots/{s1['id']}", {"sfx": "whoosh"})
                _req(admin_op, base, "PATCH", f"/api/studio/shots/{s2['id']}", {"sfx": "boom"})
                srv.studio.add_shot_candidate(s1["id"], path=clip1_rel, kind="clip", source="test")
                srv.studio.add_shot_candidate(s2["id"], path=clip2_rel, kind="clip", source="test")
                srv.studio.update_episode(eid_team, bpm=120.0)

                code, tl, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/timeline")
                assert code == 200, f"GET timeline 失败: {code} {tl}"
                assert len(tl["clips"]) == 2
                assert tl["bpm"] == 120.0
                assert len(tl["beats"]) >= 8 and abs(tl["beats"][1] - 0.5) < 0.01
                assert len(tl["clips"][0]["waveform"]) == 36
                assert max(tl["clips"][0]["waveform"]) > 0.5, f"真实波形应非零: {tl['clips'][0]['waveform']}"
                assert len(tl["subtitles"]) == 2
                assert len(tl["sfx_markers"]) == 2

                # 缩略图 3 帧胶片条
                code, jpg_bytes, hdrs = _req(admin_op, base, "GET", f"/api/studio/shots/{s1['id']}/filmstrip")
                assert code == 200 and isinstance(jpg_bytes, (bytes, bytearray)) and jpg_bytes[:2] == b"\xff\xd8"

                # 时间轴批量保存（裁剪 + 改字幕 + 调换顺序）
                code, applied, _ = _req(admin_op, base, "POST", f"/api/studio/episodes/{eid_team}/timeline/apply", {
                    "bpm": 128.0,
                    "shot_order": [s2["id"], s1["id"]],
                    "clips": [
                        {"shot_id": s1["id"], "trim_start": 0.25, "trim_end": 0.15, "subtitle": "修订后的首镜字幕", "sfx": "impact"},
                        {"shot_id": s2["id"], "trim_start": 0.1, "trim_end": 0.0, "transition": "flash"},
                    ],
                })
                assert code == 200 and applied["ok"]
                re_shots = srv.studio.list_shots(eid_team)
                assert [x["id"] for x in re_shots] == [s2["id"], s1["id"]], f"重排未生效: {re_shots}"
                assert abs(float(re_shots[1]["trim_start"]) - 0.25) < 0.01
                assert re_shots[1]["subtitle"] == "修订后的首镜字幕"
                assert float(srv.studio.get_episode(eid_team)["bpm"]) == 128.0
                print("  [PASS] 多轨时间轴真实波形、3帧缩略图条、BPM拍点标尺、裁剪与排序保存全部通过")

                # 3. 自适应 HLS + 纯标准库 AWS SigV4 S3/MinIO CDN + 302 边缘加速
                final_mp4 = root / "films" / slug_team / f"{slug_team}_final.mp4"
                final_mp4.parent.mkdir(parents=True, exist_ok=True)
                vid.run([
                    ff, "-y", "-v", "error",
                    "-f", "lavfi", "-i", "testsrc2=size=360x640:rate=24:duration=4.5",
                    "-f", "lavfi", "-i", "sine=frequency=520:sample_rate=44100:duration=4.5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k",
                    str(final_mp4),
                ])

                # 先校验非法备份前缀被接口 400 拒绝
                code, err_res, _ = _req(admin_op, base, "PUT", "/api/studio/settings", {
                    "cdn_s3_prefix": "filmkit-backups/hack",
                })
                assert code == 400, f"应当拒绝写入 filmkit-backups: {code} {err_res}"

                # 本地自适应 2 秒 HLS 流直接可用
                code, master_raw, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/hls/master.m3u8")
                assert code == 200 and b"#EXTM3U" in master_raw and b"index.m3u8" in master_raw
                code, idx_raw, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/hls/index.m3u8")
                first_seg = next((ln.strip() for ln in idx_raw.decode("utf-8", errors="replace").splitlines() if ln.strip().endswith("_000.ts")), "")
                assert code == 200 and first_seg.startswith("seg_"), idx_raw
                code, ts_raw, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/hls/{first_seg}")
                assert code == 200 and len(ts_raw) > 1024 and ts_raw[0] == 0x47  # MPEG-TS sync byte

                # 配置 Mock S3 + 公网 CDN 域名并探测 + 同步
                code, st_res, _ = _req(admin_op, base, "PUT", "/api/studio/settings", {
                    "cdn_s3_endpoint": s3_url,
                    "cdn_s3_bucket": "memento",
                    "cdn_s3_access_key": "test_ak",
                    "cdn_s3_secret_key": "super_secret_sk",
                    "cdn_s3_prefix": "filmkit-cdn",
                    "cdn_public_base_url": "https://cdn.example.com",
                })
                assert code == 200
                assert st_res["settings"]["cdn_s3_secret_key"] == "" and st_res["settings"]["cdn_s3_secret_key_set"] is True

                code, pr, _ = _req(admin_op, base, "POST", "/api/studio/cdn/probe")
                assert code == 200 and pr["ok"] is True, f"CDN 探测失败: {code} {pr}"

                code, sync_res, _ = _req(admin_op, base, "POST", f"/api/studio/episodes/{eid_team}/cdn-sync")
                assert code == 200 and sync_res["ok"] is True
                man = sync_res["manifest"]
                assert man["uploaded_files"] >= 4
                assert any(k.endswith("master.m3u8") for k in s3_store.keys())
                assert any(k.endswith(first_seg) for k in s3_store.keys())
                assert all("filmkit-backups" not in k for k in s3_store.keys())
                assert all(h.startswith("AWS4-HMAC-SHA256 Credential=test_ak/") for h in s3_auths)

                code, cst, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/cdn-status")
                assert code == 200 and cst["cdn_synced"] is True and cst["hls_ready"] is True

                # 验证开启公网 CDN 域名后 HLS 与 MP4 均走 302 边缘加速
                noredir_jar = http.cookiejar.CookieJar()
                noredir_op = urllib.request.build_opener(
                    urllib.request.ProxyHandler({}),
                    urllib.request.HTTPCookieProcessor(noredir_jar),
                    _NoRedirect(),
                )
                _req(noredir_op, base, "POST", "/api/login", {"password": "admin_secret"})
                code, _, rh = _req(noredir_op, base, "GET", f"/api/studio/episodes/{eid_team}/hls/master.m3u8")
                assert code == 302 and rh.get("location", "").startswith("https://cdn.example.com/filmkit-cdn/"), f"期望 302 CDN: {code} {rh}"
                code, _, rh2 = _req(noredir_op, base, "GET", f"/api/studio/episodes/{eid_team}/stream-video?redirect=true")
                assert code == 302 and rh2.get("location", "").startswith("https://cdn.example.com/filmkit-cdn/"), f"期望 302 MP4: {code} {rh2}"
                code, chk, _ = _req(admin_op, base, "GET", f"/api/studio/episodes/{eid_team}/stream-video?check=true")
                assert code == 200 and chk.get("cdn_synced") is True and chk.get("hls_url", "").endswith("/hls/master.m3u8")
                print("  [PASS] 自适应 2 秒 HLS、AWS SigV4 对象存储同步、密钥脱敏与 302 CDN 分发全部通过")

                # 3.5 全子路由 IDOR 跨租户与私有项目越权封口 + 管理员专属备份/配置/清理校验
                for method, bad_path, body in [
                    ("GET", f"/api/studio/episodes/{eid_team}/timeline", None),
                    ("GET", f"/api/studio/shots/{s1['id']}/filmstrip", None),
                    ("GET", f"/api/studio/episodes/{eid_team}/hls/master.m3u8", None),
                    ("GET", f"/api/studio/episodes/{eid_team}/cdn-status", None),
                    ("GET", f"/api/studio/projects/{pid_team}/continuity", None),
                    ("PATCH", f"/api/studio/shots/{s1['id']}", {"subtitle": "跨租户越权篡改"}),
                    ("GET", "/api/studio/storage/backup", None),
                    ("PUT", "/api/studio/settings", {"cdn_s3_bucket": "hijack"}),
                    ("POST", "/api/studio/storage/cleanup", {"retention_days": 7, "dry_run": True}),
                ]:
                    c_idor, _, _ = _req(ed_b_op, base, method, bad_path, body)
                    assert c_idor == 403, f"跨租户/非管理员访问 {method} {bad_path} 应当 403，实际 {c_idor}"
                # 同租户 viewer_a 也不得直查 editor_a 的 private 项目连续性
                c_priv, _, _ = _req(vw_a_op, base, "GET", f"/api/studio/projects/{pid_priv}/continuity")
                assert c_priv == 403, f"同租户 viewer 直查他人 private 项目应当 403，实际 {c_priv}"
                print("  [PASS] 全子路由多租户 IDOR 越权拦截（时间轴/缩略图/HLS/CDN/连续性/分镜/备份/配置）全部通过")

                # 4. 常驻独立 GPU 集群池探活、后台自动心跳故障摘除与恢复、负载感知路由与安装脚本
                code, n1, _ = _req(admin_op, base, "POST", "/api/studio/gpu-nodes", {
                    "name": "autodl-4090-busy", "comfy_url": gpu_busy_url, "priority": 10, "capabilities": ["h3", "seedvr2"],
                })
                assert code == 201
                code, n2, _ = _req(admin_op, base, "POST", "/api/studio/gpu-nodes", {
                    "name": "runpod-4090-idle", "comfy_url": gpu_idle_url, "priority": 50, "capabilities": ["h3", "seedvr2"],
                })
                assert code == 201

                code, g_list, _ = _req(admin_op, base, "GET", "/api/studio/gpu-nodes")
                assert code == 200 and g_list.get("monitor", {}).get("running") is True

                code, probed, _ = _req(admin_op, base, "POST", "/api/studio/gpu-nodes/probe")
                assert code == 200 and probed["online_count"] == 2 and probed["total_count"] == 2
                ranked = gpu_pool.select_cluster_worker_urls(srv.studio, capability="h3", max_nodes=4)
                assert ranked == [gpu_idle_url, gpu_busy_url], f"空闲节点应优先于忙碌节点: {ranked}"

                # 模拟后台自动心跳巡检：节点故障自动摘除 -> 节点恢复自动回归调度队列
                fast_mon = gpu_pool.GpuPoolMonitor(srv.studio, interval_sec=0.25, timeout=1.0)
                fast_mon.start()
                try:
                    gpu_idle_state["down"] = True
                    deadline = time.time() + 4.0
                    ejected = False
                    while time.time() < deadline:
                        if gpu_pool.select_cluster_worker_urls(srv.studio, capability="h3", max_nodes=4) == [gpu_busy_url]:
                            ejected = True
                            break
                        time.sleep(0.15)
                    assert ejected, "后台心跳未自动摘除故障 GPU 节点"

                    gpu_idle_state["down"] = False
                    deadline = time.time() + 4.0
                    recovered = False
                    while time.time() < deadline:
                        if gpu_pool.select_cluster_worker_urls(srv.studio, capability="h3", max_nodes=4) == [gpu_idle_url, gpu_busy_url]:
                            recovered = True
                            break
                        time.sleep(0.15)
                    assert recovered, "后台心跳未自动恢复重新上线的 GPU 节点"
                finally:
                    fast_mon.stop()

                code, script_raw, _ = _req(admin_op, base, "GET", "/api/studio/gpu-nodes/bootstrap-script")
                assert code == 200 and b"#!/usr/bin/env bash" in script_raw and b"ComfyUI" in script_raw
                print("  [PASS] 常驻 GPU 集群并发探活、后台心跳自动摘除与自愈恢复、队列优先调度与安装脚本全部通过")

            finally:
                srv.stop()
    finally:
        s3_srv.shutdown()
        gpu_busy_srv.shutdown()
        gpu_idle_srv.shutdown()


if __name__ == "__main__":
    print("Running v2.1.0 Pro Platform regression suite...")
    test_cdn_backup_redline()
    test_full_pro_platform()
    print("ALL v2.1.0 PRO PLATFORM TESTS PASSED!")
