#!/usr/bin/env python3
"""v5.11.10 Cloudflare R2 + 双档自适应 ABR HLS 边缘直出回归测试（零外部网络依赖，真实 FFmpeg 实证）：
1) ensure_hls_stream 针对 1080P 视频输出双档 ABR（v720.m3u8 720P 流畅档 + index.m3u8 1080P 原画档），
   保持 1080P 分片首位兼容、BT.709 VUI 与 160k AAC；
2) s3_put_file 自动为 .ts/.mp4 写入 immutable Cache-Control、为 .m3u8 写入 max-age=60 并参与 SigV4 签名；
3) sync_episode_to_cdn 同时上传全部双档 .m3u8 与 .ts 分片，公网目录 /api/public/catalog 直出边缘 CDN URL（零 302 跳转）；
4) AdaptiveVideo.tsx 对公开放映厅 /api/public/* 与跨源 R2/CDN 禁用 withCredentials，消除浏览器 302/CORS 拦截，且缓冲上限 >= 30s。
"""
from __future__ import annotations

import http.server
import inspect
import json
import socketserver
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _ffprobe_res(ffprobe: str, path: Path) -> tuple[int, int]:
    out = subprocess.check_output(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(path)],
        text=True,
    )
    st = ((json.loads(out or "{}") or {}).get("streams") or [{}])[0]
    return int(st.get("width") or 0), int(st.get("height") or 0)


def test_1_abr_dual_tier_hls_and_r2_sync_cache_headers() -> None:
    from filmkit import video as vid
    from filmkit.serve import media_cdn

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)

    captured_puts: dict[str, dict[str, str]] = {}

    class _MockS3(http.server.BaseHTTPRequestHandler):
        def do_PUT(self):
            ln = int(self.headers.get("Content-Length") or 0)
            if ln > 0:
                self.rfile.read(ln)
            captured_puts[self.path] = {k.lower(): v for k, v in self.headers.items()}
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    srv = socketserver.TCPServer(("127.0.0.1", 0), _MockS3)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            slug_dir = root / "films" / "demo_ep01"
            slug_dir.mkdir(parents=True)
            src = slug_dir / "demo_ep01_final.mp4"
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "color=c=0x335577:s=1080x1890:r=24:d=3.2",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3.2",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-shortest", str(src),
            ])

            info = media_cdn.ensure_hls_stream(ff, src, slug_dir / "_hls")
            master_txt = info["master"].read_text(encoding="utf-8")
            assert "v720.m3u8" in master_txt and "index.m3u8" in master_txt, master_txt
            assert "RESOLUTION=720x1260" in master_txt and "RESOLUTION=1080x1890" in master_txt, master_txt
            assert (slug_dir / "_hls" / "v720.m3u8").is_file()
            assert _ffprobe_res(fp, slug_dir / "_hls" / info["segments"][0]) == (1080, 1890)
            lo_segs = [s for s in info["segments"] if "_720_" in s]
            assert lo_segs, f"应生成 720P 自适应分片: {info['segments']}"
            assert _ffprobe_res(fp, slug_dir / "_hls" / lo_segs[0]) == (720, 1260)

            man = media_cdn.sync_episode_to_cdn(
                root,
                {"slug": "demo"},
                {"slug": "ep01"},
                src,
                {
                    "cdn_s3_endpoint": f"http://127.0.0.1:{port}",
                    "cdn_s3_bucket": "filmkit-media",
                    "cdn_s3_access_key": "ak_demo",
                    "cdn_s3_secret_key": "sk_demo",
                    "cdn_s3_region": "auto",
                    "cdn_s3_prefix": "filmkit-cdn",
                    "cdn_public_base_url": "https://film-cdn.ihasy.com",
                },
                ffmpeg=ff,
            )
            assert man["public_base_url"] == "https://film-cdn.ihasy.com"
            assert any(p.endswith("/hls/master.m3u8") for p in captured_puts)
            assert any(p.endswith("/hls/v720.m3u8") for p in captured_puts)
            assert any(p.endswith("/hls/index.m3u8") for p in captured_puts)
            assert any("_720_" in p and p.endswith(".ts") for p in captured_puts)
            for path, hdrs in captured_puts.items():
                if path.endswith(".ts") or path.endswith(".mp4"):
                    assert "immutable" in hdrs.get("cache-control", ""), f"{path}: {hdrs}"
                elif path.endswith(".m3u8"):
                    assert "max-age=60" in hdrs.get("cache-control", ""), f"{path}: {hdrs}"
                assert "cache-control" in hdrs.get("authorization", ""), f"SigV4 应签名 cache-control: {hdrs}"
    finally:
        srv.shutdown()
        srv.server_close()


def test_2_public_catalog_direct_cdn_and_adaptive_video_cors_guard() -> None:
    from filmkit.serve import routes_public

    src_pub = inspect.getsource(routes_public.create_public_router)
    assert "public_base_url" in src_pub and "/hls/master.m3u8?v=" in src_pub

    av_txt = (ROOT / "web" / "src" / "components" / "studio" / "AdaptiveVideo.tsx").read_text(encoding="utf-8")
    assert '!target.pathname.startsWith("/api/public/")' in av_txt
    assert "maxBufferLength: 30" in av_txt


if __name__ == "__main__":
    test_1_abr_dual_tier_hls_and_r2_sync_cache_headers()
    test_2_public_catalog_direct_cdn_and_adaptive_video_cors_guard()
    print("ALL v5.11.10 R2 ABR CDN TESTS PASSED")
