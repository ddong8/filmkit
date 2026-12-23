#!/usr/bin/env python3
"""v5.4.0 公开短剧放映主页 + 受保护后台制作中心 (/studio) 端到端安全与媒体流回归测试。

验证项：
1) 开启站点口令鉴权后，访客免登录即可访问 /、/drama/*、/watch/* 与 /api/public/*，而 /api/studio/* 与 /api/tasks 仍严格返回 401；
2) visibility='private' 私密项目与未成片草稿严格隐藏，直打其 poster/play/hls 均返回 404；
3) 真实 MP4 成片自动懒抽取缓存 JPEG 海报（card/hero），/play 支持 HTTP 206 Range 拖动；
4) 内部工程标签（768P剧情版/1080P终极母带）在公开放映目录中自动清洗，分集按自然集数（ep01..ep10）严格排序；
5) 前端 SPA 兜底路由（/、/studio、/drama/xxx、/watch/xxx）全部 200 返回入口页面。
"""
from __future__ import annotations

import http.cookiejar
import json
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
from filmkit.serve.server import FilmServer


def _make_sample_mp4(ff: str, dst: Path, color: str = "0x1e3a5f", dur: float = 2.0) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", f"color=c={color}:size=270x480:rate=24:duration={dur:.1f}",
        "-f", "lavfi", "-i", f"sine=frequency=360:duration={dur:.1f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "48000", "-ac", "2", "-movflags", "+faststart",
        str(dst),
    ])
    return dst


def _http_call(
    opener: urllib.request.OpenerDirector,
    base: str,
    path: str,
    *,
    method: str = "GET",
    body: dict | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base}{path}", data=data, headers=hdrs, method=method)
    try:
        with opener.open(req, timeout=15) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, {k.lower(): v for k, v in exc.headers.items()}, exc.read()


def test_public_theater_catalog_security_and_media_streaming() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v54_theater_") as td:
        root = Path(td)
        srv = FilmServer(root, port=0, workers=1, auth_password="super-secret-studio-pass")
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{srv.port}"
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        try:
            # 等待 Uvicorn 就绪
            for _ in range(40):
                try:
                    st, _, _ = _http_call(opener, base, "/health")
                    if st == 200:
                        break
                except Exception:
                    pass
                time.sleep(0.1)

            # 1) 公开剧集：含第 1 集、第 2 集、第 10 集（检验自然排序 + 清洗工程后缀）
            pub_proj = srv.studio.create_project(
                name="悬泉置", slug="xuanquan_zhi", aspect="vertical",
                preset="costume_drama", visibility="team",
            )
            ep10 = srv.studio.create_episode(
                pub_proj["id"], title="第10集：铁骑破夜（768P剧情版）", slug="ep10",
                story_text="大漠孤驿风沙夜，沈明执印反杀。",
            )
            ep1 = srv.studio.create_episode(
                pub_proj["id"], title="第1集：书刀刮封泥，孤驿陷狼围（768P剧情版）", slug="ep01",
                story_text="河西汉驿悬泉置，一封被篡改的封泥密简拉开连环谜案。",
            )
            ep2 = srv.studio.create_episode(
                pub_proj["id"], title="第2集：黑沙锁门，草药验毒（1080P终极母带）", slug="ep02",
            )
            ep_full = srv.studio.create_episode(
                pub_proj["id"], title="完整微电影版（5分钟无分集 · 微信视频号合规版）", slug="full_movie",
                story_text="五集40镜无缝拼接版，零分集字样，适配微信视频号独立微电影合规发布。",
            )
            srv.studio.create_episode(pub_proj["id"], title="第11集：草稿未拍", slug="ep11")

            for ep_obj, col in ((ep1, "0x8b2c2c"), (ep2, "0x2c4a6e"), (ep10, "0x4e3c26"), (ep_full, "0x333344")):
                slug_dir = f"{pub_proj['slug']}_{ep_obj['slug']}"
                _make_sample_mp4(ff, root / "films" / slug_dir / f"{slug_dir}_final.mp4", color=col, dur=2.2)

            # 2) 私密项目（visibility='private'），即使有成片也必须彻底从公开接口隐藏
            priv_proj = srv.studio.create_project(
                name="内部测试片", slug="secret_draft", aspect="vertical", visibility="private",
            )
            priv_ep = srv.studio.create_episode(priv_proj["id"], title="第1集：私密样片", slug="ep01")
            _make_sample_mp4(ff, root / "films" / "secret_draft_ep01" / "secret_draft_ep01_final.mp4", color="0x111111", dur=1.6)

            # 3) 权限隔离：未登录访问后台接口必须 401，但公开目录与 SPA 入口 200
            assert _http_call(opener, base, "/api/studio/projects")[0] == 401
            assert _http_call(opener, base, "/api/tasks")[0] == 401
            for spa_path in ("/", "/studio", "/drama/xuanquan_zhi", f"/watch/{ep1['id']}"):
                st, hdrs, _ = _http_call(opener, base, spa_path)
                assert st == 200 and "text/html" in hdrs.get("content-type", ""), (spa_path, st, hdrs)

            # 4) 公开目录校验：仅含公开成片、自然排序 ep01->ep02->ep10->合集、内部备注已清洗、私密项目与草稿均不可见
            st, _, raw = _http_call(opener, base, "/api/public/catalog")
            assert st == 200, (st, raw)
            cat = json.loads(raw.decode("utf-8"))
            assert cat["total_dramas"] == 1, cat
            assert cat["total_episodes"] == 4, cat
            drama = cat["dramas"][0]
            assert drama["slug"] == "xuanquan_zhi"
            assert drama["category"] == "古装权谋"
            assert drama["episode_count"] == 3, drama
            assert [e["badge_label"] for e in drama["episodes"]] == ["1", "2", "10", "合集"], drama["episodes"]
            assert drama["episodes"][-1]["is_compilation"] is True
            assert "视频号" not in drama["synopsis"] and "无缝拼接" not in drama["synopsis"]
            assert "768P" not in drama["episodes"][0]["title"]
            assert "1080P" not in drama["episodes"][1]["title"]
            assert drama["episodes"][0]["title"] == "第1集 · 书刀刮封泥，孤驿陷狼围"
            assert drama["episodes"][0]["duration_sec"] >= 1.8

            # 5) 私密项目任何公开直链均 404
            assert _http_call(opener, base, "/api/public/dramas/secret_draft")[0] == 404
            assert _http_call(opener, base, f"/api/public/episodes/{priv_ep['id']}/poster")[0] == 404
            assert _http_call(opener, base, f"/api/public/episodes/{priv_ep['id']}/play")[0] == 404
            assert _http_call(opener, base, f"/api/public/episodes/{priv_ep['id']}/hls/master.m3u8")[0] == 404

            # 6) 真实 JPEG 海报懒抽取缓存 + 并发单飞防踩踏 + SPA no-cache/HEAD + HTTP 206 Range 播放验证
            st_home, hdrs_home, _ = _http_call(opener, base, "/")
            assert st_home == 200
            assert "no-cache" in (hdrs_home.get("cache-control") or "").lower(), hdrs_home
            st_head, _, _ = _http_call(opener, base, "/", method="HEAD")
            assert st_head == 200, f"HEAD / 应返回 200 而非 405，实际 {st_head}"
            st_head_studio, _, _ = _http_call(opener, base, "/studio", method="HEAD")
            assert st_head_studio == 200

            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
                futs = [
                    pool.submit(_http_call, opener, base, f"/api/public/episodes/{ep1['id']}/poster?size=card")
                    for _ in range(3)
                ] + [
                    pool.submit(_http_call, opener, base, f"/api/public/episodes/{ep1['id']}/backdrop")
                    for _ in range(3)
                ]
                results = [f.result() for f in futs]
            for r_st, r_hdrs, r_body in results:
                assert r_st == 200, r_st
                assert r_hdrs.get("content-type", "").startswith("image/jpeg")
                assert r_body[:3] == b"\xff\xd8\xff"

            st, hdrs, img_card = _http_call(opener, base, f"/api/public/episodes/{ep1['id']}/poster?size=card")
            assert st == 200
            assert hdrs.get("content-type", "").startswith("image/jpeg")
            assert img_card[:3] == b"\xff\xd8\xff"
            assert "public" in (hdrs.get("cache-control") or "")

            st, _, img_hero = _http_call(opener, base, f"/api/public/episodes/{ep1['id']}/poster?size=hero")
            assert st == 200 and img_hero[:3] == b"\xff\xd8\xff"

            st, hdrs_bd, img_bd = _http_call(opener, base, f"/api/public/episodes/{ep1['id']}/backdrop")
            assert st == 200 and img_bd[:3] == b"\xff\xd8\xff"
            assert hdrs_bd.get("content-type", "").startswith("image/jpeg")
            assert _http_call(opener, base, f"/api/public/episodes/{priv_ep['id']}/backdrop")[0] == 404

            st, hdrs, chunk = _http_call(
                opener, base, f"/api/public/episodes/{ep1['id']}/play?quality=hd",
                headers={"Range": "bytes=0-1023"},
            )
            assert st == 206, (st, hdrs)
            assert len(chunk) == 1024
            assert hdrs.get("accept-ranges") == "bytes"
            assert (hdrs.get("content-range") or "").startswith("bytes 0-1023/")

            # 7) 后台把悬泉置改为 private 后，公开目录立即实时下架（零陈旧缓存）
            st_login, _, _ = _http_call(opener, base, "/api/login", method="POST", body={"password": "super-secret-studio-pass"})
            assert st_login == 200
            st_patch, _, _ = _http_call(opener, base, f"/api/studio/projects/{pub_proj['id']}", method="PATCH", body={"visibility": "private"})
            assert st_patch == 200
            _, _, raw_after = _http_call(opener, base, "/api/public/catalog")
            cat_after = json.loads(raw_after.decode("utf-8"))
            assert cat_after["total_dramas"] == 0, cat_after
        finally:
            srv.stop()
            th.join(timeout=5)
    print("[PASS] v5.4.0 公开放映目录、权限隔离、海报缓存、206 Range 播放与实时上下架全通")


if __name__ == "__main__":
    test_public_theater_catalog_security_and_media_streaming()
