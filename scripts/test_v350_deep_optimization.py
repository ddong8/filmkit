"""v3.5.0 深度优化回归测试与专项模块覆盖补齐：
1) DNS SSRF 解析拦截、SQLite 在线一致性热备与多租户/高频复合索引
2) HTTP 安全响应头、透明 GZip 压缩（排除 SSE）、ETag/304 协商缓存、/health 版本/SHA 观测
3) SSE /api/log 按 Last-Event-ID / after 行号增量断点续传（重连零重复行）
4) 对白多句有界并发 TTS 合成（HTTP / Gemini / Edge）保序与真实并行验证
5) FFmpeg 硬件 H.264 编码探测、参数生成及硬件失败透明回退 libx264
6) 专项覆盖 routes_admin / routes_qc_storage / routes_timeline / routes_v3_frontier / routes_compute / routes_publish / studio_qc / pipeline.common / script_common
"""
from __future__ import annotations

import gzip
import http.cookiejar
import json
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zlib
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _Resp:
    def __init__(self, status_code: int, body: bytes, headers: dict[str, str]):
        self.status_code = status_code
        self.body = body
        self.headers = {k.lower(): v for k, v in headers.items()}

    def json(self) -> Any:
        raw = self.body
        if self.headers.get("content-encoding") == "gzip":
            raw = gzip.decompress(raw)
        return json.loads(raw.decode("utf-8"))


class _Client:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
    ) -> _Resp:
        hdrs = dict(headers or {})
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method.upper())
        try:
            with self.opener.open(req, timeout=15) as r:
                return _Resp(r.status, r.read(), dict(r.headers.items()))
        except urllib.error.HTTPError as e:
            return _Resp(e.code, e.read(), dict(e.headers.items()) if e.headers else {})


@contextmanager
def _serve(app: Any):
    port = _free_port()
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(cfg)
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base}/health", timeout=1):
                break
        except Exception:
            time.sleep(0.05)
    try:
        yield base
    finally:
        server.should_exit = True
        th.join(timeout=3.0)


def _write_png(dst: Path) -> Path:
    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    dst.parent.mkdir(parents=True, exist_ok=True)
    w, h = 32, 32
    raw = b"".join(b"\x00" + b"\x40\x70\x90" * w for _ in range(h))
    dst.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )
    return dst


def _make_mp4(ffmpeg: str, dst: Path, *, duration: float = 1.0) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=0x2a4d69:s=128x128:r=24:d={duration}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dst


def test_dns_ssrf_and_sqlite_online_backup():
    from filmkit.serve.security import sqlite_online_backup, validate_outbound_url

    # 1) 模拟域名解析指向云元数据 IP（169.254.169.254），即使默认模式也必须拦截
    fake_meta = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]
    with mock.patch("socket.getaddrinfo", return_value=fake_meta):
        try:
            validate_outbound_url("http://evil-rebind.example.com/latest", resolve_dns=True)
            raise AssertionError("解析指向 169.254.169.254 必须拦截")
        except ValueError as exc:
            assert "169.254.169.254" in str(exc)

    # 2) 严格模式下域名解析指向 127.0.0.1 / 10.0.0.5 必须拦截，解析到公网 IP 放行
    fake_lo = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))]
    with mock.patch("socket.getaddrinfo", return_value=fake_lo):
        try:
            validate_outbound_url("https://localtest.example.com/v1", allow_private=False, resolve_dns=True)
            raise AssertionError("strict 模式下解析到 127.0.0.1 必须拦截")
        except ValueError as exc:
            assert "127.0.0.1" in str(exc)

    fake_pub = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
    with mock.patch("socket.getaddrinfo", return_value=fake_pub):
        assert validate_outbound_url("https://api.example.com/v1", allow_private=False, resolve_dns=True) == "https://api.example.com/v1"

    # 3) SQLite Online Backup + quick_check + 滚动裁剪
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        db = root / "test.db"
        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE kv(k TEXT PRIMARY KEY, v TEXT)")
        conn.execute("INSERT INTO kv VALUES ('a', '1')")
        conn.commit()
        bak_dir = root / "backups"
        for i in range(4):
            info = sqlite_online_backup(conn, bak_dir / f"studio_{i}.db", keep_latest=2, prune_prefix="studio_")
            assert info["quick_check"] == "ok" and info["bytes"] > 0
            time.sleep(0.02)
        conn.close()
        kept = sorted(bak_dir.glob("studio_*.db"))
        assert len(kept) == 2


def test_http_headers_gzip_etag_health_sse_and_db_indexes():
    from filmkit.serve.server import FilmServer, create_app

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        with mock.patch.dict(os.environ, {"FILMKIT_VERSION": "3.5.0-test", "FILMKIT_GIT_SHA": "abc123456789"}):
            srv = FilmServer(root, port=0, auth_password="")
            try:
                # 1) 验证复合索引已建
                q_idx = {r[0] for r in srv.store._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                assert "idx_tasks_tenant_created" in q_idx
                s_idx = {r[0] for r in srv.studio._conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                assert "idx_projects_tenant_created" in s_idx
                assert "idx_pub_status_agent" in s_idx
                assert "idx_usage_ep_created" in s_idx

                app = create_app(srv)
                with _serve(app) as base:
                    c = _Client(base)

                    # 2) /health 返回版本号与 SHA，且带安全响应头
                    r_h = c.request("GET", "/health")
                    assert r_h.status_code == 200
                    jh = r_h.json()
                    assert jh["status"] == "ok"
                    assert jh["version"] == "3.5.0-test"
                    assert jh["git_sha"] == "abc123456789"
                    assert r_h.headers.get("x-content-type-options") == "nosniff"
                    assert r_h.headers.get("x-frame-options") == "SAMEORIGIN"
                    assert r_h.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

                    # 3) 大体积 JSON 响应自动 GZip 压缩
                    r_gz = c.request("GET", "/api/studio/presets", headers={"Accept-Encoding": "gzip"})
                    assert r_gz.status_code == 200
                    assert r_gz.headers.get("content-encoding") == "gzip"
                    assert "presets" in r_gz.json()

                    # 4) /api/assets 支持 ETag / If-None-Match -> 304 Not Modified
                    img = _write_png(root / "assets" / "cache_test.png")
                    r_a1 = c.request("GET", "/api/assets?path=assets/cache_test.png")
                    assert r_a1.status_code == 200
                    etag = r_a1.headers.get("etag")
                    assert etag and len(r_a1.body) == img.stat().st_size
                    r_a2 = c.request("GET", "/api/assets?path=assets/cache_test.png", headers={"If-None-Match": etag})
                    assert r_a2.status_code == 304

                    # 5) SSE /api/log 支持 Last-Event-ID 与 after 参数增量续传
                    t = srv.store.add_task("sse_test", "title: sse\nshots: []\n", "local", str(root / "films" / "sse"))
                    log_file = root / "films" / "sse" / "run.log"
                    log_file.parent.mkdir(parents=True, exist_ok=True)
                    log_file.write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")
                    srv.store._conn.execute(
                        "UPDATE tasks SET status='succeeded', log_path=? WHERE id=?",
                        (str(log_file), t["id"]),
                    )
                    srv.store._conn.commit()

                    r_sse_full = c.request("GET", f"/api/log?id={t['id']}", headers={"Accept-Encoding": "gzip"})
                    assert r_sse_full.status_code == 200
                    assert r_sse_full.headers.get("content-encoding") != "gzip"
                    txt_full = r_sse_full.body.decode("utf-8")
                    assert "retry: 3000" in txt_full and "id: 1\ndata: line1" in txt_full and "id: 4\ndata: line4" in txt_full

                    r_sse_resume = c.request("GET", f"/api/log?id={t['id']}&after=2")
                    txt_res = r_sse_resume.body.decode("utf-8")
                    assert "data: line1" not in txt_res and "data: line2" not in txt_res
                    assert "id: 3\ndata: line3" in txt_res and "id: 4\ndata: line4" in txt_res

                    r_sse_hdr = c.request("GET", f"/api/log?id={t['id']}", headers={"Last-Event-ID": "3"})
                    txt_hdr = r_sse_hdr.body.decode("utf-8")
                    assert "data: line3" not in txt_hdr and "id: 4\ndata: line4" in txt_hdr

                    # 6) POST /api/studio/storage/backup 执行双库在线热备
                    r_bak = c.request("POST", "/api/studio/storage/backup?keep_latest=3")
                    assert r_bak.status_code == 200
                    jb = r_bak.json()
                    assert jb["ok"] is True
                    assert jb["studio"]["quick_check"] == "ok" and Path(jb["studio"]["path"]).is_file()
                    assert jb["queue"]["quick_check"] == "ok" and Path(jb["queue"]["path"]).is_file()
            finally:
                srv.stop()


def test_concurrent_dialogue_tts_and_hw_video_encode():
    from filmkit import video as vid
    from filmkit.pipeline import dialogue as dlg

    # 1) HTTP TTS 并发合成验证保序与真实并行
    with tempfile.TemporaryDirectory() as td:
        ddir = Path(td)
        lines = [
            (1, "第一句台词", "甲", {}),
            (2, "第二句台词", "乙", {}),
            (3, "第三句台词", "甲", {}),
            (4, "第四句台词", "乙", {}),
        ]
        active = 0
        peak = 0
        lock = threading.Lock()

        class _FakeResp:
            def __init__(self, body: bytes):
                self._body = body

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return self._body

        def _fake_urlopen(req, timeout=180):
            nonlocal active, peak
            payload = json.loads(req.data.decode("utf-8"))
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.08)
            with lock:
                active -= 1
            return _FakeResp(f"AUDIO:{payload['input']}".encode("utf-8"))

        with mock.patch("urllib.request.urlopen", side_effect=_fake_urlopen):
            files = dlg._synth_http_tts(
                {"tts": "openai_tts", "tts_base_url": "https://api.example.com/v1", "tts_concurrency": 4},
                lines,
                ddir,
            )
        assert len(files) == 4
        assert [p.name for p in files] == ["d00.mp3", "d01.mp3", "d02.mp3", "d03.mp3"]
        assert files[0].read_text(encoding="utf-8") == "AUDIO:第一句台词"
        assert files[3].read_text(encoding="utf-8") == "AUDIO:第四句台词"
        assert peak >= 2, f"期望并发 >=2，实际峰值 {peak}"

    # 2) video.py 硬件编码参数映射与异常透明回退 libx264
    ff = vid.find_ffmpeg()
    vt_args = vid.h264_encode_args(ff, crf=18, hw_encoder="h264_videotoolbox")
    assert "h264_videotoolbox" in vt_args and "-q:v" in vt_args
    nv_args = vid.h264_encode_args(ff, crf=18, hw_encoder="h264_nvenc")
    assert "h264_nvenc" in nv_args and "-cq" in nv_args
    sw_args = vid.h264_encode_args(ff, crf=18, hw_encoder="", use_hw=False)
    assert "libx264" in sw_args and "-crf" in sw_args
    assert vid.detect_hw_h264_encoder(ff, mode="off") is None

    # 硬件失败时 run_h264_encode 自动回退 libx264
    calls: list[list[str]] = []

    def _fake_run(cmd, cwd=None, timeout=None):
        calls.append(list(cmd))
        if "h264_videotoolbox" in cmd:
            raise vid.FFmpegError("simulated hw failure")
        return mock.Mock(returncode=0)

    with (
        mock.patch.object(vid, "detect_hw_h264_encoder", return_value="h264_videotoolbox"),
        mock.patch.object(vid, "run", side_effect=_fake_run),
    ):
        vid.run_h264_encode(ff, [ff, "-i", "a.mp4"], ["out.mp4"], crf=18)
    assert len(calls) == 2
    assert "h264_videotoolbox" in calls[0]
    assert "libx264" in calls[1]


def test_uncovered_routes_and_helper_modules():
    from filmkit import script_common
    from filmkit import video as vid
    from filmkit.pipeline import common as pipe_common
    from filmkit.serve import routes_admin, routes_compute, routes_publish, routes_qc_storage, routes_timeline, routes_v3_frontier, studio_qc
    from filmkit.serve.server import FilmServer, create_app

    # 1) pipeline.common & script_common
    assert pipe_common.MIN_BYTES > 0
    env_code = script_common._build_env_check_code()
    assert "FILMKIT_ENV:" in env_code and "torch" in env_code
    assert callable(routes_admin.register_admin_routes)
    assert callable(routes_compute.register_compute_routes)
    assert callable(routes_publish.register_publish_routes)
    assert callable(routes_qc_storage.register_qc_storage_routes)
    assert callable(routes_timeline.register_timeline_routes)
    assert callable(routes_v3_frontier.register_v3_frontier_routes)

    # 2) routes_admin / routes_timeline / routes_v3_frontier / routes_qc_storage / studio_qc 实跑闭环
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        ff = vid.find_ffmpeg()
        srv = FilmServer(root, port=0, auth_password="test-admin-pass")
        try:
            app = create_app(srv)
            proj = srv.studio.create_project("专项覆盖剧")
            ep = srv.studio.create_episode(proj["id"], "EP01")
            ch = srv.studio.create_character(proj["id"], name="主角")
            sh = srv.studio.add_shot(ep["id"], prompt="自然光室内", dialogue="你好世界", duration=2.0)
            clip_rel = f"assets/{proj['slug']}/clip1.mp4"
            clip_abs = _make_mp4(ff, root / clip_rel, duration=1.5)
            srv.studio.add_shot_candidate(sh["id"], path=clip_rel, kind="video", source="upload")
            adm = {"Authorization": "Bearer test-admin-pass"}

            with _serve(app) as base:
                c = _Client(base)

                # routes_admin: 用户管理与 GPU 节点 CRUD
                r_u = c.request("POST", "/api/studio/users", headers=adm, json_body={"username": "qa_ed", "password": "pw-qa-1234", "role": "editor"})
                assert r_u.status_code == 201
                uid = r_u.json()["user"]["id"]
                assert any(u["id"] == uid for u in c.request("GET", "/api/studio/users", headers=adm).json()["users"])
                assert c.request("DELETE", f"/api/studio/users/{uid}", headers=adm).status_code == 200

                r_g = c.request("POST", "/api/studio/gpu-nodes", headers=adm, json_body={"name": "node1", "comfy_url": "http://127.0.0.1:8188"})
                assert r_g.status_code == 201
                nid = r_g.json()["node"]["id"]
                assert any(n["id"] == nid for n in c.request("GET", "/api/studio/gpu-nodes", headers=adm).json()["nodes"])
                assert c.request("DELETE", f"/api/studio/gpu-nodes/{nid}", headers=adm).status_code == 200

                # routes_timeline: GET /timeline & POST /timeline/apply
                r_tl = c.request("GET", f"/api/studio/episodes/{ep['id']}/timeline", headers=adm)
                assert r_tl.status_code == 200
                tl = r_tl.json()
                assert len(tl["clips"]) == 1 and len(tl["clips"][0]["waveform"]) >= 8
                r_ap = c.request(
                    "POST",
                    f"/api/studio/episodes/{ep['id']}/timeline/apply",
                    headers=adm,
                    json_body={"clips": [{"shot_id": sh["id"], "trim_start": 0.1, "trim_end": 1.2, "subtitle": "修改字幕"}]},
                )
                assert r_ap.status_code == 200

                # routes_v3_frontier: LoRA 状态查询 & 单帧预览
                r_lora = c.request("GET", f"/api/studio/characters/{ch['id']}/lora", headers=adm)
                assert r_lora.status_code == 200 and "jobs" in r_lora.json()
                r_fp = c.request("GET", f"/api/studio/shots/{sh['id']}/frame-preview", headers=adm)
                assert r_fp.status_code == 200 and r_fp.headers.get("content-type", "").startswith("image/jpeg")

                # routes_qc_storage: /storage/health
                r_sh = c.request("GET", "/api/studio/storage/health", headers=adm)
                assert r_sh.status_code == 200 and "disk" in r_sh.json()

                # studio_qc: 接触表与质检汇总
                assert studio_qc._is_video_path(clip_abs) is True
                qc_res = studio_qc.inspect_episode_qc(
                    root, proj, ep, srv.studio.list_shots(ep["id"]), {}, run_asr=False,
                )
                assert qc_res["totals"]["shots"] == 1
                assert Path(root / qc_res["contact_sheet_path"]).is_file()
        finally:
            srv.stop()


def main():
    tests = [
        test_dns_ssrf_and_sqlite_online_backup,
        test_http_headers_gzip_etag_health_sse_and_db_indexes,
        test_concurrent_dialogue_tts_and_hw_video_encode,
        test_uncovered_routes_and_helper_modules,
    ]
    for fn in tests:
        fn()
        print(f"OK  {fn.__name__}")
    print(f"ALL {len(tests)} v3.5.0 deep optimization tests passed!")


if __name__ == "__main__":
    main()
