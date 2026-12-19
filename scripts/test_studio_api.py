#!/usr/bin/env python3
"""验证商业级 AI 漫剧工作室完整后端 API:
1) 项目 -> 角色资产库(含定妆照上传) -> 剧集 -> 分镜增删改与排序
2) 单镜多候选上传 + 候选切换 (四选一抽卡机制)
3) 系统设置保存与密钥脱敏
4) 剧集一键编译 YAML -> 入队渲染 -> HTTP 206 成片流式拉取
"""
import http.cookiejar
import json
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from filmkit import video as vid
from filmkit.serve.server import FilmServer


def _req(op, url, method="GET", body=None, headers=None):
    hdrs = dict(headers or {})
    data = None
    if isinstance(body, (dict, list)):
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, (bytes, bytearray)):
        data = bytes(body)
    r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with op.open(r, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def main():
    ffmpeg = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        (tmp_root / "configs").mkdir()
        (tmp_root / "assets").mkdir()
        (tmp_root / "make_film.py").symlink_to(ROOT / "make_film.py")
        (tmp_root / "filmkit").symlink_to(ROOT / "filmkit")
        (tmp_root / "scripts").symlink_to(ROOT / "scripts")

        srv = FilmServer(tmp_root, port=0, workers=1, max_attempts=1,
                         vram_check=True, auth_password="studio-test-pw")
        srv.start()
        t = threading.Thread(target=srv.run_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{srv.port}"
        try:
            op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            _req(op, f"{base}/api/login", "POST", {"password": "studio-test-pw"})

            # 1. 创建项目 + 默认剧集
            st, pres = _req(op, f"{base}/api/studio/projects", "POST", {
                "name": "古墓修仙传", "style": "xianxia anime style", "aspect": "vertical"
            })
            assert st == 201
            pid = pres["project"]["id"]
            eid = pres["default_episode"]["id"]

            # 2. 创建角色 + 上传定妆照 + 语速/音调 + 克隆参考人声
            img1 = tmp_root / "p1.png"
            img2 = tmp_root / "p2.png"
            bgm_wav = tmp_root / "bgm_test.wav"
            vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "testsrc2=size=480x854:rate=24", "-frames:v", "1", str(img1)])
            vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "smptebars=size=480x854:rate=24", "-frames:v", "1", str(img2)])
            vid.run([ffmpeg, "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=6", "-ar", "44100", "-ac", "2", str(bgm_wav)])
            raw1, raw2, raw_bgm = img1.read_bytes(), img2.read_bytes(), bgm_wav.read_bytes()

            _, cres = _req(op, f"{base}/api/studio/projects/{pid}/characters", "POST", {
                "name": "林墨", "role": "男主", "look": "young cultivator in dark blue robe",
                "voice": "zh-CN-YunjianNeural", "rate": "+10%", "pitch": "-5Hz",
            })
            cid = cres["character"]["id"]
            assert cres["character"]["rate"] == "+10%" and cres["character"]["pitch"] == "-5Hz"
            _, ref_res = _req(
                op, f"{base}/api/studio/characters/{cid}/reference?filename=linmo.png",
                "POST", raw1, {"Content-Type": "image/png"},
            )
            assert ref_res["character"]["reference_path"]
            _, vref_res = _req(
                op, f"{base}/api/studio/characters/{cid}/voice-ref?filename=linmo_voice.wav",
                "POST", raw_bgm, {"Content-Type": "audio/wav"},
            )
            assert vref_res["character"]["voice_ref_path"]
            print("[PASS] project & character bible (ref + voice-ref + rate/pitch)")

            # 2.5 上传 BGM 并为剧集启用 ASS 动态花字 + 片头卡 + 人声闪避
            _, bgm_up = _req(
                op, f"{base}/api/studio/bgm/upload?filename=epic_theme.wav",
                "POST", raw_bgm, {"Content-Type": "audio/wav"},
            )
            bgm_rel = bgm_up["item"]["path"]
            _, bgm_ls = _req(op, f"{base}/api/studio/bgm")
            assert any(it["path"] == bgm_rel for it in bgm_ls["items"])
            _, ep_pat = _req(op, f"{base}/api/studio/episodes/{eid}", "PATCH", {
                "subtitle_preset": "manga_gold",
                "title_banner": "第一集 · 剑起青云",
                "bgm_path": bgm_rel,
                "duck_bgm": True,
            })
            assert ep_pat["episode"]["subtitle_preset"] == "manga_gold"
            assert ep_pat["episode"]["title_banner"] == "第一集 · 剑起青云"
            assert ep_pat["episode"]["duck_bgm"] is True
            print("[PASS] BGM upload & ASS preset / title_banner / duck_bgm")

            # 3. 添加两镜 -> 上传多候选 -> 切换候选 -> 重排顺序
            _, s1 = _req(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                "duration": 2.4, "motion": "zoom_in",
                "dialogue": "林墨: 这把古剑的封印终于松动了。",
                "subtitle": "林墨: 这把古剑的封印终于松动了。",
                "prompt": "Wide shot of ancient sword tomb",
            })
            _, s2 = _req(op, f"{base}/api/studio/episodes/{eid}/shots", "POST", {
                "duration": 2.4, "motion": "pan_right",
                "subtitle": "第二镜: 剑灵苏醒",
                "prompt": "Close up of glowing spirit blade",
            })
            sid1, sid2 = s1["shot"]["id"], s2["shot"]["id"]

            # 给第 1 镜上传 2 个候选并切回第 1 个
            _, u1a = _req(op, f"{base}/api/studio/shots/{sid1}/upload?filename=a.png", "POST", raw1, {"Content-Type": "image/png"})
            _, u1b = _req(op, f"{base}/api/studio/shots/{sid1}/upload?filename=b.png", "POST", raw2, {"Content-Type": "image/png"})
            assert len(u1b["shot"]["candidates"]) == 2
            first_cid = u1a["shot"]["candidates"][0]["id"]
            _, picked = _req(op, f"{base}/api/studio/shots/{sid1}/pick", "POST", {"candidate_id": first_cid})
            assert picked["shot"]["active_candidate"]["id"] == first_cid

            # 给第 2 镜上传 1 个候选
            _req(op, f"{base}/api/studio/shots/{sid2}/upload?filename=c.png", "POST", raw2, {"Content-Type": "image/png"})

            # 重排顺序
            _, reord = _req(op, f"{base}/api/studio/episodes/{eid}/shots/reorder", "POST", {"shot_ids": [sid2, sid1]})
            assert [s["id"] for s in reord["shots"]] == [sid2, sid1]
            print("[PASS] multi-candidate picking & shot reorder")

            # 4. 系统设置保存与 API Key 脱敏(含 TTS Key)
            _, sres = _req(op, f"{base}/api/studio/settings", "PUT", {
                "image_engine": "openai_compat",
                "openai_image_base_url": "https://oneapi.example.com/v1",
                "openai_image_api_key": "sk-secret-value-123",
                "openai_image_model": "gpt-image-1",
                "tts_engine": "edge_tts",
                "tts_api_key": "sk-tts-secret-456",
            })
            assert sres["settings"]["openai_image_api_key"] == ""
            assert sres["settings"]["openai_image_api_key_set"] is True
            assert sres["settings"]["tts_api_key"] == ""
            assert sres["settings"]["tts_api_key_set"] is True
            # 留空再次保存不应清掉原 Key
            _, sres2 = _req(op, f"{base}/api/studio/settings", "PUT", {
                "openai_image_api_key": "",
                "tts_api_key": "",
            })
            assert sres2["settings"]["openai_image_api_key_set"] is True
            assert sres2["settings"]["tts_api_key_set"] is True
            print("[PASS] settings save & secret masking")

            # 5. 一键编译并合成剧集成片(ASS 动态花字 + 片头标题卡 + 对白 + BGM sidechaincompress 闪避)
            _, rres = _req(op, f"{base}/api/studio/episodes/{eid}/render", "POST", {})
            assert "subtitle_preset: manga_gold" in rres["yaml"]
            assert "duck_bgm: true" in rres["yaml"]
            tid = rres["task"]["id"]
            deadline = time.time() + 90
            task = None
            while time.time() < deadline:
                _, task = _req(op, f"{base}/api/task?id={tid}")
                if task["status"] in ("succeeded", "failed", "canceled"):
                    break
                time.sleep(0.5)
            assert task and task["status"] == "succeeded", f"渲染未成功: {task}"

            # 验证成片目录确实产出了 .ass 花字文件与成片 MP4
            ass_files = list((tmp_root / "films").rglob("*.ass"))
            assert ass_files and "TitleCard" in ass_files[0].read_text(encoding="utf-8")

            rng_req = urllib.request.Request(f"{base}/api/film?id={tid}", headers={"Range": "bytes=0-511"})
            with op.open(rng_req, timeout=5) as r:
                assert r.status == 206 and len(r.read()) == 512
            print("[PASS] studio episode compile -> ASS + BGM ducking render -> stream")

            # 6. 验证数据看板与审计流水
            _, ana = _req(op, f"{base}/api/studio/analytics")
            assert ana["inventory"]["projects"] >= 1
            assert ana["inventory"]["shots"] >= 2
            assert ana["render_tasks"]["done"] >= 1
            assert ana["totals"]["calls"] >= 1
            assert any(r["action"] == "render_submit" for r in ana["recent"])
            print("[PASS] analytics & usage audit logs")
        finally:
            srv.stop()

    print("ALL STUDIO API TESTS PASSED")


def test_suite():
    main()


if __name__ == "__main__":
    main()
