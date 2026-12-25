"""v3.4.0 全面优化回归测试：
覆盖安全加固、RBAC/多租户隔离、核心管线崩溃修复、算力防漏关、存储 GC/CDN 防护、三大业务铁律与包边界解耦。
零 httpx 依赖（纯 uvicorn + urllib），支持直接运行 (`python -I scripts/test_v340_full_optimization.py`) 与 `pytest` 运行。
"""
from __future__ import annotations

import http.cookiejar
import json
import os
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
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
        self.headers = headers

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8"))


class _SessionClient:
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

    def get(self, path: str, *, headers: dict[str, str] | None = None) -> _Resp:
        return self.request("GET", path, headers=headers)

    def post(self, path: str, *, json: Any = None, headers: dict[str, str] | None = None) -> _Resp:
        return self.request("POST", path, json_body=json, headers=headers)

    def put(self, path: str, *, json: Any = None, headers: dict[str, str] | None = None) -> _Resp:
        return self.request("PUT", path, json_body=json, headers=headers)

    def patch(self, path: str, *, json: Any = None, headers: dict[str, str] | None = None) -> _Resp:
        return self.request("PATCH", path, json_body=json, headers=headers)


@contextmanager
def _serve_asgi(app: Any):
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
        except urllib.error.HTTPError:
            break
        except Exception:
            time.sleep(0.05)
    try:
        yield base
    finally:
        server.should_exit = True
        th.join(timeout=3.0)


def _make_solid_mp4(ffmpeg: str, dst: Path, *, duration: float = 1.0, fps: int = 24, size: str = "128x128") -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c=0x2a4d69:s={size}:r={fps}:d={duration}",
            "-f", "lavfi", "-i", f"anullsrc=r=24000:cl=mono:d={duration}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(dst),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return dst


def test_security_primitives_and_ssrf():
    from filmkit.serve.security import (
        LoginRateLimiter,
        derive_session_hmac_key,
        is_trusted_proxy_ip,
        safe_resolve_under,
        sanitize_shell_comment,
        validate_colab_binary_setting,
        validate_outbound_url,
        validate_safe_id,
    )

    with tempfile.TemporaryDirectory() as td:
        base = Path(td) / "work"
        sibling = Path(td) / "work_evil"
        base.mkdir()
        sibling.mkdir()
        evil_file = sibling / "secret.txt"
        evil_file.write_text("top-secret", encoding="utf-8")

        # 防 ../ 与同前缀兄弟目录绕过
        for bad in ("../work_evil/secret.txt", str(evil_file), ""):
            try:
                safe_resolve_under(base, bad)
                raise AssertionError(f"应当拦截越界路径: {bad}")
            except ValueError:
                pass
        ok_p = safe_resolve_under(base, "sub/a.txt")
        assert ok_p.is_relative_to(base.resolve())

        # validate_safe_id
        assert validate_safe_id("job_123-abc.1") == "job_123-abc.1"
        for bad_id in ("../evil", "a/b", "a..b", ""):
            try:
                validate_safe_id(bad_id)
                raise AssertionError(f"应当拦截非法 ID: {bad_id}")
            except ValueError:
                pass

        # sanitize_shell_comment
        cleaned = sanitize_shell_comment("hero\nrm -rf / `id` $HOME")
        assert "\n" not in cleaned and "`" not in cleaned and "$" not in cleaned

        # Colab 二进制白名单
        assert validate_colab_binary_setting("colab") == "colab"
        assert validate_colab_binary_setting("/usr/local/bin/colab-mcp") == "/usr/local/bin/colab-mcp"
        for bad_bin in ("/bin/sh", "bash", "curl", "colab;id"):
            try:
                validate_colab_binary_setting(bad_bin)
                raise AssertionError(f"应当拦截非法二进制: {bad_bin}")
            except ValueError:
                pass

        # SSRF 校验
        assert validate_outbound_url("https://api.example.com/v1") == "https://api.example.com/v1"
        for bad_url in (
            "file:///etc/passwd",
            "gopher://127.0.0.1:6379/_INFO",
            "http://169.254.169.254/latest/meta-data/",
            "http://100.100.100.200/latest/meta-data/",
            "http://metadata.google.internal/",
        ):
            try:
                validate_outbound_url(bad_url)
                raise AssertionError(f"应当拦截 SSRF URL: {bad_url}")
            except ValueError:
                pass
        try:
            validate_outbound_url("http://127.0.0.1:8188", allow_private=False)
            raise AssertionError("allow_private=False 应当拦截 127.0.0.1")
        except ValueError:
            pass

        # 反代 IP 校验
        assert is_trusted_proxy_ip("127.0.0.1") is True
        assert is_trusted_proxy_ip("10.42.0.5") is True
        assert is_trusted_proxy_ip("8.8.8.8") is False

        # 0600 持久化盐派生会话密钥
        k1 = derive_session_hmac_key(base, "my-admin-pass")
        k2 = derive_session_hmac_key(base, "my-admin-pass")
        assert k1 == k2 and len(k1) == 32
        sec_file = base / ".filmkit_serve" / ".session_secret"
        assert sec_file.is_file()
        if os.name == "posix":
            assert stat.S_IMODE(sec_file.stat().st_mode) == 0o600

        # 登录限流
        from fastapi import HTTPException
        lim = LoginRateLimiter(max_attempts=3, window_sec=60, lock_sec=60)
        for _ in range(3):
            lim.check("1.2.3.4")
            lim.record_failure("1.2.3.4")
        try:
            lim.check("1.2.3.4")
            raise AssertionError("超过阈值应触发 429 限流")
        except HTTPException as exc:
            assert exc.status_code == 429
        lim.record_success("1.2.3.4")
        lim.check("1.2.3.4")


def test_publish_zip_lfi_and_agent_security():
    import zipfile
    from filmkit.publish.agent import _download_media, create_publisher_app
    from filmkit.publish.packager import build_publish_zip

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "films" / "ep1").mkdir(parents=True)
        (root / "assets" / "ep1").mkdir(parents=True)
        good_vid = root / "films" / "ep1" / "ok.mp4"
        good_vid.write_bytes(b"FAKE-MP4")
        good_cov = root / "assets" / "ep1" / "cover.jpg"
        good_cov.write_bytes(b"FAKE-JPG")
        secret_db = root / "studio.db"
        secret_db.write_bytes(b"SENSITIVE-DB")

        out_zip = root / "out.zip"
        build_publish_zip(
            root,
            [
                {
                    "id": "j1",
                    "platform": "douyin",
                    "title": "安全测试",
                    "video_path": "../studio.db",
                    "cover_path": "/etc/passwd",
                },
                {
                    "id": "j2",
                    "platform": "bilibili",
                    "title": "正常测试",
                    "video_path": "films/ep1/ok.mp4",
                    "cover_path": "assets/ep1/cover.jpg",
                },
            ],
            out_zip,
        )
        with zipfile.ZipFile(out_zip) as zf:
            names = set(zf.namelist())
            assert "douyin/studio.db" not in names
            assert "douyin/passwd" not in names
            assert "bilibili/ok.mp4" in names
            assert "bilibili/cover.jpg" in names

        # Publisher agent 安全加固
        app = create_publisher_app(
            token="agent-secret-token",
            profiles_root=root / "profiles",
            staging_root=root / "staging",
        )
        with _serve_asgi(app) as base:
            client = _SessionClient(base)
            r_unauth = client.get("/health")
            assert r_unauth.status_code == 200
            j_unauth = r_unauth.json()
            assert j_unauth.get("ok") is True
            assert "profiles_root" not in j_unauth and "platforms" not in j_unauth

            r_auth = client.get("/health", headers={"Authorization": "Bearer agent-secret-token"})
            assert r_auth.status_code == 200
            assert "profiles_root" in r_auth.json()

            r_bad_id = client.post(
                "/jobs",
                headers={"Authorization": "Bearer agent-secret-token"},
                json={"job_id": "../../escape", "platform": "douyin", "title": "t"},
            )
            assert r_bad_id.status_code == 400

        try:
            _download_media("file:///etc/passwd", root / "staging" / "x.bin")
            raise AssertionError("_download_media 应拦截 file:// 协议")
        except ValueError:
            pass


def test_rbac_tenant_isolation_and_api_hardening():
    from filmkit.serve.server import FilmServer, create_app

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="super-admin-password")
        try:
            app = create_app(srv)
            u_a = srv.studio.create_user("alice", "pass-alice-123", display_name="Alice", role="editor", tenant_id="tenant_a")
            u_b = srv.studio.create_user("bob", "pass-bob-123", display_name="Bob", role="editor", tenant_id="tenant_b")
            assert u_a["tenant_id"] == "tenant_a" and u_b["tenant_id"] == "tenant_b"

            with _serve_asgi(app) as base:
                c_anon = _SessionClient(base)
                c_admin = _SessionClient(base)
                admin_hdrs = {"Authorization": "Bearer super-admin-password"}

                c_alice = _SessionClient(base)
                assert c_alice.post("/api/login", json={"username": "alice", "password": "pass-alice-123"}).status_code == 200

                c_bob = _SessionClient(base)
                assert c_bob.post("/api/login", json={"username": "bob", "password": "pass-bob-123"}).status_code == 200

                # 1) 管理员专属端点拦截普通 editor
                for method, path, payload in [
                    ("POST", "/api/studio/engines/list-models", {"provider": "openai", "base_url": "https://api.openai.com/v1"}),
                    ("POST", "/api/studio/compute/start", {"backend": "colab_cli"}),
                    ("GET", "/api/studio/storage/health", None),
                    ("GET", "/api/studio/gpu-nodes", None),
                    ("POST", "/api/studio/gpu-nodes/probe", None),
                ]:
                    resp = c_alice.request(method, path, json_body=payload)
                    assert resp.status_code == 403, f"editor 访问 {method} {path} 应为 403，实际 {resp.status_code}"

                # 2) 管理员 SSRF / Colab RCE 配置拦截
                r_ssrf = c_admin.post(
                    "/api/studio/engines/list-models",
                    headers=admin_hdrs,
                    json={"provider": "openai", "base_url": "http://169.254.169.254/latest/meta-data"},
                )
                assert r_ssrf.status_code == 400
                r_rce = c_admin.put(
                    "/api/studio/settings",
                    headers=admin_hdrs,
                    json={"compute_colab_cli_bin": "/bin/sh"},
                )
                assert r_rce.status_code == 400

                # 3) /api/tasks 路径边界与跨租户隔离
                cfg_yaml = "title: tenant_test\nengine: external\nshots:\n  - prompt: test\n"
                r_bad_wd = c_alice.post("/api/tasks", json={"config_text": cfg_yaml, "workdir": "/etc"})
                assert r_bad_wd.status_code == 400

                r_ok = c_alice.post("/api/tasks", json={"config_text": cfg_yaml})
                assert r_ok.status_code == 201
                tid = r_ok.json()["task"]["id"]

                b_tasks = c_bob.get("/api/tasks").json()["tasks"]
                assert all(t["id"] != tid for t in b_tasks)
                assert c_bob.post(f"/api/cancel?id={tid}").status_code == 403
                assert c_bob.get(f"/api/log?id={tid}").status_code == 403
                assert c_admin.post(f"/api/cancel?id={tid}", headers=admin_hdrs).status_code == 200

                # 4) /timeline/apply 跨剧集 shot_id 越权防护
                p1 = srv.studio.create_project("剧A", owner_id=u_a["id"], tenant_id="tenant_a")
                ep1 = srv.studio.create_episode(p1["id"], "EP1")
                ep2 = srv.studio.create_episode(p1["id"], "EP2")
                sh2 = srv.studio.add_shot(ep2["id"], prompt="ep2 shot")
                r_cross = c_alice.post(
                    f"/api/studio/episodes/{ep1['id']}/timeline/apply",
                    json={"clips": [{"shot_id": sh2["id"], "trim_start": 0.0, "trim_end": 2.0}]},
                )
                assert r_cross.status_code == 403

                # 5) PATCH publish job cover_path 越界防护
                job = srv.studio.create_publish_job(
                    episode_id=ep1["id"],
                    project_id=p1["id"],
                    platform="douyin",
                    title="test",
                )
                r_bad_cov = c_alice.patch(
                    f"/api/studio/publish/jobs/{job['id']}",
                    json={"cover_path": "/etc/passwd"},
                )
                assert r_bad_cov.status_code == 400

                # 6) 无效 Range 头返回 416 而非 500
                demo = root / "assets" / "demo.txt"
                demo.parent.mkdir(parents=True, exist_ok=True)
                demo.write_text("hello world", encoding="utf-8")
                r_rng = c_admin.get(
                    "/api/assets?path=assets/demo.txt",
                    headers={**admin_hdrs, "Range": "bytes=abc-def"},
                )
                assert r_rng.status_code == 416

                # 7) /health 异步健康检查返回 ok
                assert c_anon.get("/health").status_code == 200
        finally:
            srv.stop()


def _write_minimal_png(dst: Path) -> Path:
    import struct
    import zlib

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    dst.parent.mkdir(parents=True, exist_ok=True)
    w, h = 16, 16
    raw = b"".join(b"\x00" + b"\x78\x8c\xa0" * w for _ in range(h))
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + _chunk(b"IDAT", zlib.compress(raw))
        + _chunk(b"IEND", b"")
    )
    dst.write_bytes(png)
    return dst


def test_yaml_strips_tts_api_key_and_lora_guard():
    from filmkit.serve.lora_trainer import prepare_lora_dataset, try_remote_ssh_train
    from filmkit.serve.studio_store import StudioStore

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        st = StudioStore(root / "studio.db")
        st.update_settings({"tts_api_key": "sk-very-secret-tts-key-999", "tts_engine": "omnivoice"})
        proj = st.create_project("密钥测试")
        ep = st.create_episode(proj["id"], "EP01")
        sh = st.add_shot(ep["id"], prompt="室内自然光", dialogue="你好世界")
        clip_p = root / "assets" / "shot1.mp4"
        clip_p.parent.mkdir(parents=True, exist_ok=True)
        clip_p.write_bytes(b"FAKE-MP4")
        st.add_shot_candidate(sh["id"], path="assets/shot1.mp4", kind="video", source="upload")
        _, yaml_text = st.compile_episode_config(root, ep["id"])
        assert "sk-very-secret-tts-key-999" not in yaml_text
        assert "tts_api_key" not in yaml_text

        _write_minimal_png(root / "assets" / "char.png")
        res = prepare_lora_dataset(
            root,
            {"id": "p1", "slug": "proj_sec"},
            {
                "id": "c1",
                "name": "林夏\nrm -rf /",
                "lora_trigger": "lx_face\n`id`",
                "reference_path": "assets/char.png",
            },
        )
        script_txt = Path(res["train_script"]).read_text(encoding="utf-8")
        assert "\nrm -rf /" not in script_txt
        assert "`id`" not in script_txt

        ok, msg = try_remote_ssh_train(
            "-oProxyCommand=id", "root", 22, Path(res["abs_dir"]), "out.safetensors", root / "out.safetensors"
        )
        assert ok is False and "非法" in msg


def test_compute_unverified_stop_storage_gc_and_cdn():
    from filmkit.serve.compute import ColabComputeManager
    from filmkit.serve.media_cdn import sanitize_cdn_prefix
    from filmkit.serve.storage_gc import cleanup_storage

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # 1) ColabComputeManager.stop() 在未核实释放时保留 stopping_unverified 与状态文件
        cm = ColabComputeManager(root, None)
        with cm._lock:
            cm._state.update({
                "status": "ready",
                "provider": "colab_cli",
                "control_url": "https://example.trycloudflare.com",
                "control_token": "tok",
            })
        cm._save_persisted()
        assert cm._state_file.is_file()

        with mock.patch("filmkit.serve.colab_release.release_colab", return_value=False):
            res = cm.stop(reason="test")
        assert res["status"] == "stopping_unverified"
        assert cm.get_status()["status"] == "stopping_unverified"
        assert cm._state_file.is_file()

        # 2) storage_gc 在数据库读取失败时中止清理，不误删活跃目录
        tmp_dir = root / "films" / "ep1" / "_work_old"
        tmp_dir.mkdir(parents=True)
        (tmp_dir / "keep.tmp").write_bytes(b"x" * 1024)

        class BrokenStudio:
            def list_projects(self):
                raise RuntimeError("database is locked")

        try:
            cleanup_storage(root, BrokenStudio(), retention_days=0, dry_run=False)
            raise AssertionError("DB 异常时 cleanup_storage 必须中止而非删除")
        except RuntimeError:
            pass
        assert tmp_dir.is_dir()

        # 3) CDN 前缀防路径穿越到 filmkit-backups
        assert sanitize_cdn_prefix("filmkit-cdn/ep01") == "filmkit-cdn/ep01"
        for bad_pref in ("filmkit-backups", "foo/../filmkit-backups", "../backups", "a/b/../../filmkit-backups/x"):
            try:
                sanitize_cdn_prefix(bad_pref)
                raise AssertionError(f"应当拦截非法 CDN 前缀: {bad_pref}")
            except ValueError:
                pass


def test_pipeline_crash_fixes_and_concurrency():
    from filmkit import video as vid
    from filmkit.pipeline.assemble import assemble
    from filmkit.pipeline.inpaint import drive_performance_liveportrait, inpaint_video_wan_vace
    from filmkit.pipeline.render_cache import RenderCache
    from filmkit.pipeline.shots import _perturb_seed
    from filmkit.serve.engines import _animate_via_comfy_wan22
    from filmkit.serve.scheduler import _has_yaml

    # 1) _perturb_seed 同时扰动 seed 与 noise_seed
    g = {
        "1": {"inputs": {"seed": 100}},
        "2": {"inputs": {"noise_seed": 200}},
    }
    g2 = _perturb_seed(g, 777)
    assert g2["1"]["inputs"]["seed"] == 877
    assert g2["2"]["inputs"]["noise_seed"] == 977
    assert g["1"]["inputs"]["seed"] == 100

    # 2) _has_yaml 检查 returncode
    with mock.patch("subprocess.run", return_value=mock.Mock(returncode=1)):
        assert _has_yaml("/fake/python") is False
    with mock.patch("subprocess.run", return_value=mock.Mock(returncode=0)):
        assert _has_yaml("/fake/python") is True

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        # 3) Wan VACE / LivePortrait / Comfy Wan2.2 正确解包 client.upload()["name"] 并取 outs[-1]
        ff = vid.find_ffmpeg()
        dummy_vid = _make_solid_mp4(ff, root / "in.mp4", duration=1.0, fps=24) if ff else (root / "in.mp4")
        if not ff:
            dummy_vid.write_bytes(b"MP4")
        dummy_img = _write_minimal_png(root / "in.png")

        class FakeComfyClient:
            instances: list["FakeComfyClient"] = []

            def __init__(self, host: str):
                self.host = host
                self.downloaded: list[str] = []
                self.submitted: list[dict[str, Any]] = []
                FakeComfyClient.instances.append(self)

            def has_node(self, name: str) -> bool:
                return True

            def upload(self, path):
                return {"name": Path(path).name, "subfolder": "", "type": "input"}

            def submit(self, graph):
                self.submitted.append(graph)
                return "pid-1"

            def wait(self, pid, timeout=600):
                return {"outputs": {}}

            @staticmethod
            def outputs(entry, kinds=("videos", "gifs")):
                return [{"filename": "preview.png"}, {"filename": "final_out.mp4"}]

            def download(self, item, dest):
                self.downloaded.append(item["filename"])
                Path(dest).write_bytes(b"OUT-MP4")
                return Path(dest)

        fake_wan_models = (
            {
                "wan_vace": "wan2.1_vace_14B_fp8_e4m3fn.safetensors",
                "wan_high_noise": "wan2.2_i2v_high.safetensors",
                "wan_low_noise": "wan2.2_i2v_low.safetensors",
                "wan_mode": "dual_14b",
                "wan_encoder": "umt5_xxl.safetensors",
                "wan_vae": "wan_2.1_vae.safetensors",
            },
            [],
        )
        def _has_str_input(graph: dict[str, Any], expected: str) -> bool:
            for node in graph.values():
                for v in (node.get("inputs") or {}).values():
                    if v == expected:
                        return True
                    assert not (isinstance(v, dict) and "subfolder" in v), f"upload dict 未解包: {v}"
            return False

        with (
            mock.patch("filmkit.comfy.ComfyClient", FakeComfyClient),
            mock.patch("filmkit.graphs.resolve_wan22_models", return_value=fake_wan_models),
        ):
            inpaint_video_wan_vace("http://127.0.0.1:8188", dummy_vid, dummy_img, "fix hand", root / "vace_out.mp4")
            c1 = FakeComfyClient.instances[-1]
            assert c1.downloaded == ["final_out.mp4"]
            assert _has_str_input(c1.submitted[0], "in.mp4")
            assert _has_str_input(c1.submitted[0], "in.png")

            drive_performance_liveportrait("http://127.0.0.1:8188", dummy_img, dummy_vid, root / "lp_out.mp4")
            c2 = FakeComfyClient.instances[-1]
            assert c2.downloaded == ["final_out.mp4"]
            assert _has_str_input(c2.submitted[0], "in.png")
            assert _has_str_input(c2.submitted[0], "in.mp4")

            _animate_via_comfy_wan22(
                dummy_img, "walk naturally", "vertical", 3.0, {"comfy_host": "http://127.0.0.1:8188"}, root / "wan22_out.mp4"
            )
            c3 = FakeComfyClient.instances[-1]
            assert c3.downloaded == ["final_out.mp4"]
            assert _has_str_input(c3.submitted[0], "in.png")

        # 4) RenderCache 多线程并发安全
        cache = RenderCache(
            {"title": "t", "shots": []},
            root / "cfg.yaml",
            root,
            ready=lambda p: Path(p).is_file() and Path(p).stat().st_size > 0,
            force=False,
        )
        errs = []

        def _worker(idx: int):
            try:
                f = root / f"f_{idx}.mp4"
                f.write_bytes(b"0" * 1024)
                for j in range(15):
                    cache.check(f, f"key-{idx}-{j}")
                    cache.commit(f)
            except Exception as exc:
                errs.append(exc)

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errs

        # 5) concat_video 并发调用不互相覆盖临时 _list.txt，且 split_by_frames 实测 30fps 不丢尾帧
        ff = vid.find_ffmpeg()
        if ff:
            fp = vid.find_ffprobe(ff)
            c_a = _make_solid_mp4(ff, root / "a.mp4", duration=0.5, fps=24)
            c_b = _make_solid_mp4(ff, root / "b.mp4", duration=0.5, fps=24)
            concat_errs = []

            def _run_concat(i: int):
                try:
                    vid.concat_video(ff, root, [c_a.name, c_b.name], f"merged_{i}.mp4")
                except Exception as exc:
                    concat_errs.append(exc)

            cts = [threading.Thread(target=_run_concat, args=(i,)) for i in range(4)]
            for t in cts:
                t.start()
            for t in cts:
                t.join()
            assert not concat_errs, f"concat_video 并发失败: {concat_errs}"
            for i in range(4):
                assert (root / f"merged_{i}.mp4").stat().st_size > 1000
            assert not list(root.glob("._list_*.txt"))

            # 30fps 2.2s 视频（约 66 帧），按 57 帧切片时剩余 ~9 帧（<16 帧）应并入最后一段而不丢弃
            src30 = _make_solid_mp4(ff, root / "fps30.mp4", duration=2.2, fps=30)
            parts_dir = root / "parts"
            parts_dir.mkdir(parents=True, exist_ok=True)
            parts, total_frames = vid.split_by_frames(ff, src30, parts_dir, "seg", 57, fps=24)
            assert total_frames >= 64, f"应按真实 30fps 探测总帧数，实际 {total_frames}"
            assert len(parts) == 1
            dur_part = float(vid.probe_duration(parts_dir / parts[0], ff, fp) or 0.0)
            assert dur_part >= 2.0, f"尾段不应被丢弃，实际时长 {dur_part}"

            # assemble 传入 kept_shot_indices (1-based) 对齐被跳过的分镜
            cfg = {
                "title": "subset_test",
                "fps": 24,
                "shots": [
                    {"prompt": "s0", "dialogue": "第一句"},
                    {"prompt": "s1_skipped", "dialogue": "被跳过"},
                    {"prompt": "s2", "dialogue": "第三句"},
                ],
                "subtitles": False,
                "burn_subtitles": False,
            }
            out_asm = assemble(
                cfg,
                root,
                ff,
                fp,
                [c_a.name, c_b.name],
                [0.5, 0.5],
                [],
                kept_shot_indices=[1, 3],
            )
            assert Path(out_asm).is_file() and Path(out_asm).stat().st_size > 1000


def test_three_business_rules_and_decoupling():
    import yaml
    import filmkit.storyboard as sb_pkg
    import scripts.gen_storyboard as sb_script
    from filmkit.pipeline import vlm_qc
    from filmkit.serve.engines import CURATED_VOICES, build_h3_multimodal_prompt
    from filmkit.serve.server import FilmServer, create_app
    from filmkit.serve.studio_store import DEFAULT_SETTINGS

    # 1) R-NATURAL-DEAI-REALISM: 默认 none 原生直出，保留可选 auto/luminous_porcelain/natural_doc
    assert DEFAULT_SETTINGS["film_mastering"] == "none"

    # 2) R-MANDARIN-VOICE-ONLY: 无东北话音色 + H3 多模态提示词清洗方言并加普通话约束
    voice_ids = [v["id"] for v in CURATED_VOICES]
    assert "zh-CN-liaoning-XiaobeiNeural" not in voice_ids
    cs_text = (ROOT / "filmkit" / "serve" / "compute_scripts.py").read_text(encoding="utf-8")
    assert "zh-CN-liaoning-XiaobeiNeural" not in cs_text
    h3_p = build_h3_multimodal_prompt(
        "客厅自然光交流",
        dialogue="（东北口音）别闹了，快吃饭吧",
        speaker_info={"name": "张三"},
        has_voice_ref=True,
    )
    assert "Mandarin" in h3_p
    assert "东北口音" not in h3_p

    # 3) R-STORY-BEFORE-UPSCALE: 空剧集（无镜头视频且无成片）禁止确认并超分
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        srv = FilmServer(root, port=0, auth_password="")
        try:
            app = create_app(srv)
            p = srv.studio.create_project("铁律测试")
            ep = srv.studio.create_episode(p["id"], "EP01")
            srv.studio.add_shot(ep["id"], prompt="空分镜尚未渲染")
            with _serve_asgi(app) as base:
                client = _SessionClient(base)
                r = client.post(f"/api/studio/episodes/{ep['id']}/confirm-and-upscale", json={})
                assert r.status_code == 400
        finally:
            srv.stop()

    # 4) VLM QC 异常时不覆盖已失败的人脸 ID 硬门槛
    with tempfile.TemporaryDirectory() as td:
        fake_clip = Path(td) / "clip.mp4"
        fake_clip.write_bytes(b"MP4")
        fake_strip = Path(td) / "strip.jpg"
        fake_strip.write_bytes(b"JPG")

        def _boom(*args, **kwargs):
            raise RuntimeError("VLM API 503")

        with (
            mock.patch.object(vlm_qc, "build_qc_strip", return_value=fake_strip),
            mock.patch.object(
                vlm_qc,
                "compute_face_identity_similarity",
                return_value={"passed": False, "similarity": 0.12, "min_sim": 0.45},
            ),
        ):
            res = vlm_qc.evaluate_shot_clip(
                fake_clip,
                ref_face_paths=[fake_strip],
                settings={"vlm_qc_api_key": "dummy"},
                vision_caller=_boom,
            )
            assert res["passed"] is False
            assert res.get("degraded") is True

    # 5) 包边界解耦与配置/模型清单一致性
    assert sb_script is sb_pkg
    models_raw = (ROOT / "filmkit" / "models.yaml").read_text(encoding="utf-8")
    assert "F:/" not in models_raw and "D:/dev/" not in models_raw
    models_doc = yaml.safe_load(models_raw)
    assert "minimax_h3_ref2va_pruned_bf16.safetensors" in models_raw
    assert "seedvr2_7b_fp16.safetensors" in models_raw
    assert isinstance(models_doc.get("groups"), dict) and "h3" in models_doc["groups"]
    assert "doubao-seedance-2-5-flash-261115" in (ROOT / "filmkit" / "serve" / "engine_adapters" / "volc_ark.py").read_text(encoding="utf-8")
    assert "doubao-seedance-2-5-flash-261115" in (ROOT / "make_film.py").read_text(encoding="utf-8")


def main():
    tests = [
        test_security_primitives_and_ssrf,
        test_publish_zip_lfi_and_agent_security,
        test_rbac_tenant_isolation_and_api_hardening,
        test_yaml_strips_tts_api_key_and_lora_guard,
        test_compute_unverified_stop_storage_gc_and_cdn,
        test_pipeline_crash_fixes_and_concurrency,
        test_three_business_rules_and_decoupling,
    ]
    for fn in tests:
        fn()
        print(f"OK  {fn.__name__}")
    print(f"ALL {len(tests)} v3.4.0 optimization regression tests passed!")


if __name__ == "__main__":
    main()
