"""v6.3.0 四项深度优化回归测试：
1) stream_copy 热路径零阻塞秒播（sidecar 快检 + 后台补标 + 码率缓存）
2) overseas_dub 多语种 AI 标识本地化与平台原生声明关闭开关
3) screenings 异步渲染 preparing->draft、avg_watch_sec、CDN 302 分流与关闭清理
4) production/face_lock 真人原照锁脸基准（FACE_LOCK_SOURCES、real_face_mean、ROI 隔离、0.05 步长量化）
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import FastAPI, HTTPException, Request
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import production as prod
from filmkit import production_spec as pspec
from filmkit import video as vid
from filmkit.pipeline import face_lock
from filmkit.publish import overseas_dub
from filmkit.serve import media_cdn, screenings, stream_copy


def _make_tiny_mp4(path: Path, *, sec: float = 3.0, color: str = "0x336699") -> Path:
    ff = vid.find_ffmpeg(None)
    subprocess.run(
        [
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", f"color=c={color}:s=320x568:r=24:d={sec}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={sec}:sample_rate=48000",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-shortest", str(path),
        ],
        check=True,
    )
    return path


def test_stream_copy_hot_path_zero_blocking(tmp_path: Path, monkeypatch):
    """验证热路径 /play 不再触发同步 900ms ai_label_needed 阻塞，且历史无标成片在后台静默检查。"""
    mp4 = _make_tiny_mp4(tmp_path / "ep_verified.mp4", sec=2.0)
    vid.write_ai_label_sidecar(mp4, {"enabled": True, "text": "AI生成", "position": "top_right"})

    stream_copy._LABEL_OK_CACHE.clear()
    stream_copy._KBPS_CACHE.clear()
    probe_calls = 0
    orig_probe = stream_copy._probe_kbps

    def _counting_probe(src: Path, fp: str) -> float:
        nonlocal probe_calls
        probe_calls += 1
        return orig_probe(src, fp)

    def _must_not_run(*args, **kwargs):
        raise AssertionError("验证过 sidecar 的低码率成片绝不应在播放热路径调用 ai_label_needed")

    monkeypatch.setattr(stream_copy, "_probe_kbps", _counting_probe)
    monkeypatch.setattr(vid, "ai_label_needed", _must_not_run)

    t0 = time.perf_counter()
    res1 = stream_copy.ensure_stream_copy(mp4)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert res1 == mp4.resolve()
    assert probe_calls == 1
    assert elapsed_ms < 1500.0

    # 二次调用命中 _KBPS_CACHE + _LABEL_OK_CACHE，0 次 ffprobe、亚毫秒返回
    t1 = time.perf_counter()
    res2 = stream_copy.ensure_stream_copy(mp4)
    elapsed2_ms = (time.perf_counter() - t1) * 1000.0
    assert res2 == mp4.resolve()
    assert probe_calls == 1
    assert elapsed2_ms < 50.0

    # 无 sidecar 历史成片：立刻返回原片秒播，把 ai_label_needed 放到后台线程
    legacy = _make_tiny_mp4(tmp_path / "ep_legacy.mp4", sec=2.0)
    bg_called = threading.Event()

    def _bg_check(src, ff=None, fp=None):
        bg_called.set()
        return None  # 假装已有标识，避免测试跑真实转码

    monkeypatch.setattr(vid, "ai_label_needed", _bg_check)
    res_leg = stream_copy.ensure_stream_copy(legacy)
    assert res_leg == legacy.resolve()
    assert bg_called.wait(timeout=3.0), "历史无 sidecar 成片应在后台线程执行补标检查"


def test_overseas_dub_localized_ai_label_and_opt_out(tmp_path: Path):
    """出海译制按语种自动映射 AI 标识文案，并支持海外平台原生声明场景显式关闭硬烧。"""
    assert overseas_dub.resolve_overseas_ai_label("en")["text"] == "AI Generated"
    assert overseas_dub.resolve_overseas_ai_label("es")["text"] == "Generado por IA"
    assert overseas_dub.resolve_overseas_ai_label("id")["text"] == "Dibuat AI"
    assert overseas_dub.resolve_overseas_ai_label("ko")["text"] == "AI 생성"
    assert overseas_dub.resolve_overseas_ai_label("ja")["text"] == "AI生成"
    assert overseas_dub.resolve_overseas_ai_label("en", ai_label=False)["enabled"] is False
    assert overseas_dub.resolve_overseas_ai_label("en", ai_label_text="Synthetic Media")["text"] == "Synthetic Media"

    src = _make_tiny_mp4(tmp_path / "src_cn.mp4", sec=2.5)
    cues = [overseas_dub.DubCue(idx=1, start_sec=0.2, end_sec=1.8, source_text="真相在这里。", target_text="Here is the truth.")]

    def _fake_tts(text: str, voice: str, out_path: Path, rate: str = "+0%") -> Path:
        ff = vid.find_ffmpeg(None)
        subprocess.run(
            [ff, "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=520:duration=1.2:sample_rate=48000",
             "-c:a", "libmp3lame", str(out_path)],
            check=True,
        )
        return out_path

    with patch.object(overseas_dub, "_default_edge_tts_synth", side_effect=_fake_tts):
        pkg_en = overseas_dub.synthesize_overseas_dub_video(
            src, cues, target_lang="en", out_dir=tmp_path / "out_en", ai_label=True,
        )
        out_en = Path(pkg_en["dubbed_video"])
        assert out_en.is_file()
        assert "AI Generated" in str(pkg_en["ai_label"])
        side_en = vid.read_ai_label_sidecar(out_en)
        assert side_en and side_en["enabled"] is True and side_en["text"] == "AI Generated"

        pkg_off = overseas_dub.synthesize_overseas_dub_video(
            src, cues, target_lang="en", out_dir=tmp_path / "out_off", ai_label=False,
        )
        out_off = Path(pkg_off["dubbed_video"])
        assert out_off.is_file()
        side_off = vid.read_ai_label_sidecar(out_off)
        assert side_off and side_off["enabled"] is False

    # 验证 API 请求模型兼容新字段
    from filmkit.serve.routes_publish import OverseasDubReq
    req = OverseasDubReq(target_lang="es", ai_label=False, ai_label_text="Generado por IA")
    assert req.ai_label is False and req.ai_label_text == "Generado por IA"


def test_screening_async_render_avg_watch_cdn_and_cleanup(tmp_path: Path, monkeypatch):
    """试映异步渲染 preparing->draft、avg_watch_sec 统计、CDN 302 跳转、?direct=1 绕过及关闭清理。"""
    from contextlib import closing
    from filmkit.serve.routes_public import create_public_router
    from filmkit.serve.server import _stream_file_response
    from filmkit.serve.studio_api import create_studio_router
    from filmkit.serve.studio_store import StudioStore

    with closing(StudioStore(tmp_path / ".filmkit_serve" / "studio.db", db_url="")) as store:
        proj = store.create_project("试映升级剧", slug="trial_opt", tenant_id="team", owner_id="director")
        ep = store.create_episode(proj["id"], title="第1集", slug="ep01")
        ep_dir = tmp_path / "films" / f"{proj['slug']}_{ep['slug']}"
        ep_dir.mkdir(parents=True, exist_ok=True)
        _make_tiny_mp4(ep_dir / f"{proj['slug']}_{ep['slug']}_final.mp4", sec=8.0)

        def auth(request: Request):
            uid = request.headers.get("X-Actor")
            if not uid:
                raise HTTPException(401)
            request.state.user = {"id": uid, "tenant_id": "team", "role": "editor"}

        srv = SimpleNamespace(root=tmp_path, studio=store, store={})
        app = FastAPI()
        app.include_router(create_studio_router(srv, store, auth))
        app.include_router(create_public_router(srv, store, _stream_file_response))
        hdr = {"X-Actor": "director"}
        coll = f"/api/studio/projects/{proj['id']}/screenings"

        with TestClient(app, base_url="https://testserver") as client:
            # 1) 显式 async_render=True：立刻返回 preparing，后台完成转 draft
            res = client.post(
                coll,
                json={"episode_id": ep["id"], "start": 2.0, "end": 4.0, "minimum": 30, "async_render": True},
                headers=hdr,
            )
            assert res.status_code == 200, res.text
            body = res.json()
            sid = body["id"]
            assert body["state"] in ("preparing", "draft")
            deadline = time.time() + 20.0
            final_row = body
            while time.time() < deadline:
                cur = client.get(coll, headers=hdr).json()["items"][0]
                if cur["state"] in ("draft", "failed"):
                    final_row = cur
                    break
                time.sleep(0.15)
            assert final_row["state"] == "draft", f"异步试映渲染未转入 draft: {final_row}"
            assert final_row["arm_durations"]["A"] > 7.0
            assert 7.0 < final_row["arm_durations"]["B"] < 9.0

            # 2) open 后统计 avg_watch_sec（通过真实 join -> start -> watch 流程，推进虚拟时钟模拟观看时长）
            assert client.post(f"/api/studio/screenings/{sid}/open", headers=hdr).status_code == 200
            base_t = time.time()
            for vid_id, wsec in (("vis-opt-0001", 4.0), ("vis-opt-0002", 6.0)):
                with TestClient(app, base_url="https://testserver") as vc:
                    monkeypatch.setattr(screenings.time, "time", lambda: base_t)
                    r_j = vc.post(f"/api/public/screenings/{sid}/join", json={"visitor_id": vid_id})
                    assert r_j.status_code == 200, r_j.text
                    assert vc.post(
                        f"/api/public/screenings/{sid}/progress",
                        json={"visitor_id": vid_id, "event": "start", "seconds": 0.0},
                    ).status_code == 200
                    monkeypatch.setattr(screenings.time, "time", lambda: base_t + wsec)
                    r_w = vc.post(
                        f"/api/public/screenings/{sid}/progress",
                        json={"visitor_id": vid_id, "event": "watch", "seconds": wsec},
                    )
                    assert r_w.status_code == 200, r_w.text
            monkeypatch.setattr(screenings.time, "time", time.time)
            summary = client.get(coll, headers=hdr).json()["items"][0]
            active_arms = [a for a in summary["arms"] if a["n"] > 0]
            assert active_arms and all(a["avg_watch_sec"] >= 4.0 for a in active_arms)

            # 3) 写入模拟 _cdn.json，验证 play 默认 302 到 CDN，而 ?direct=1 返回 200 本地流
            cdn_dir = tmp_path / ".screenings" / sid
            assert cdn_dir.is_dir()
            cdn_file = cdn_dir / "_cdn.json"
            cdn_file.write_text(json.dumps({
                "urls": {"A": "https://cdn.example.test/screenings/A.mp4", "B": "https://cdn.example.test/screenings/B.mp4"},
                "keys": [f"screenings/{sid}/A.mp4", f"screenings/{sid}/B.mp4"],
            }), encoding="utf-8")
            with TestClient(app, base_url="https://testserver") as vc:
                info = vc.post(f"/api/public/screenings/{sid}/join", json={"visitor_id": "vis-cdn-0001"}).json()
                play_url = info["url"]
                arm_v = play_url.rsplit("/", 1)[-1]
                r_cdn = vc.get(play_url, follow_redirects=False)
                assert r_cdn.status_code == 302
                assert r_cdn.headers["location"] == f"https://cdn.example.test/screenings/{arm_v}.mp4"
                r_direct = vc.get(f"{play_url}?direct=1", follow_redirects=False)
                assert r_direct.status_code == 200

            # 4) 关闭试映自动清理本地缓存 + 触发 R2 删键（含 backups/ 前缀防护检查）
            deleted_keys: list[str] = []
            fake_cfg = media_cdn.S3Config(
                endpoint="https://r2.example.test",
                bucket="filmkit-test",
                access_key="ak",
                secret_key="sk",
            )
            with pytest.raises(ValueError):
                media_cdn.s3_delete_object(fake_cfg, "backups/should_never_delete.sql")

            monkeypatch.setattr(media_cdn.S3Config, "from_settings", staticmethod(lambda _s: fake_cfg))
            monkeypatch.setattr(media_cdn, "s3_delete_object", lambda _cfg, key: deleted_keys.append(key) or True)
            r_close = client.post(f"/api/studio/screenings/{sid}/closed", headers=hdr)
            assert r_close.status_code == 200, r_close.text
            assert not cdn_dir.exists()
            deadline_del = time.time() + 3.0
            while time.time() < deadline_del and not deleted_keys:
                time.sleep(0.05)
            assert f"screenings/{sid}/A.mp4" in deleted_keys


def test_production_real_face_lock_sources_and_roi(tmp_path: Path):
    """验证 FACE_LOCK_SOURCES 原生接入、real_face_mean 选镜优先、ROI 隔离及 0.05 blur 步长。"""
    assert face_lock.DEFAULT_FACE_LOCK_MASK_BLUR == 0.30
    assert face_lock.resolve_roi_pixels([0.0, 0.25, 0.5, 0.5], 768, 1344) == (0, 336, 384, 672)
    assert face_lock.resolve_roi_pixels([11, 21, 301, 401], 768, 1344) == (10, 20, 300, 400)

    sess_p = tmp_path / "session.json"
    sess_p.write_text(json.dumps({"control_url": "https://gpu.example.test/", "control_token": "tok123"}), encoding="utf-8")
    assert face_lock.read_session_face_lock_control(sess_p) == {
        "face_lock_control_url": "https://gpu.example.test",
        "face_lock_control_token": "tok123",
    }

    # FilmSpec 优先使用真人原照基准
    ai_ref = tmp_path / "char_linxi.jpg"
    real_ref = tmp_path / "face_closeup_real.jpg"
    ai_ref.write_bytes(b"fake-ai")
    real_ref.write_bytes(b"fake-real")
    spec = prod.FilmSpec(
        slug="test_ep01", title="Test", shots=[], ref_files={"linxi": ai_ref},
        face_lock_sources={"linxi": real_ref}, h3_prompt=lambda *_a, **_k: "",
    )
    assert spec.face_lock_source_for("linxi") == real_ref
    assert spec.real_face_anchor_for("linxi") == real_ref

    spec_same = prod.FilmSpec(
        slug="test_ep02", title="Test", shots=[], ref_files={"linxi": ai_ref},
        face_lock_sources={"linxi": ai_ref}, h3_prompt=lambda *_a, **_k: "",
    )
    assert spec_same.real_face_anchor_for("linxi") is None

    # select_beats_for_face_refine：样式定妆 0.85 但真人原照 0.52 仍被筛出；双人远景仅在显式配置 face_lock_roi 时放行
    shot_cu = {"idx": 8, "beats": [{"scale": "closeup", "focus": "linxi"}]}
    ident_cu = {"per_beat": [{"beat": 1, "key": "linxi", "scale": "closeup", "mean": 0.85, "real_face_mean": 0.52}]}
    t_cu = prod.select_beats_for_face_refine(shot_cu, ident_cu, min_sim=0.72)
    assert len(t_cu) == 1 and t_cu[0]["mean"] == 0.52

    shot_wide_no_roi = {"idx": 2, "beats": [{"scale": "wide", "focus": "linxi"}]}
    ident_wide = {"per_beat": [{"beat": 1, "key": "linxi", "scale": "wide", "mean": 0.45}]}
    assert prod.select_beats_for_face_refine(shot_wide_no_roi, ident_wide, min_sim=0.72) == []

    shot_wide_roi = {
        "idx": 2,
        "face_lock_roi": {"linxi": [0.0, 0.25, 0.47, 0.54]},
        "beats": [{"scale": "wide", "focus": "linxi"}],
    }
    t_roi = prod.select_beats_for_face_refine(shot_wide_roi, ident_wide, min_sim=0.72)
    assert len(t_roi) == 1 and t_roi[0]["roi"] == [0.0, 0.25, 0.47, 0.54]

    # production_spec YAML/dict 透传 face_lock_source + face_lock_auto
    raw_spec = {
        "project_name": "白昼回声",
        "title": "第2集",
        "face_lock_auto": True,
        "characters": [
            {"name": "林汐", "reference_path": str(ai_ref), "face_lock_source": str(real_ref)},
        ],
        "shots": [{"duration": 4.0, "cast": ["林汐"], "dialogue": "继续查。", "prompt": "工作室特写"}],
    }
    fspec = pspec.spec_to_film_spec(raw_spec, root_dir=tmp_path)
    assert fspec.face_lock_auto is True
    assert fspec.face_lock_source_for("c1") == real_ref.resolve()

    # 若仓库存在《白昼回声》第1集脚本，验证 FACE_LOCK_SOURCES 已挂接
    ep1_script = ROOT / "scripts" / "productions" / "render_daylight_echo_ep01_h3.py"
    if ep1_script.is_file():
        ep1_spec, _ = prod.load_spec(ep1_script)
        assert "linxi" in ep1_spec.face_lock_sources
        assert ep1_spec.face_lock_sources["linxi"].name == "face_closeup_real.jpg"
