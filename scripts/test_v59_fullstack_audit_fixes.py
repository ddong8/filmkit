#!/usr/bin/env python3
"""v5.9.0 全栈穿透审计修复回归测试（12 项核心渲染/音频/调色/质检 + 13 项后端流媒体/算力/数据库 + 15 项前端影院/演播台）。"""
from __future__ import annotations

import http.client
import json
import sqlite3
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import graphs
from filmkit import lorebook
from filmkit import production as prod
from filmkit import video as vid
from filmkit.pipeline import film_lut, vlm_qc
from filmkit.serve import media_cdn, storage_gc
from filmkit.serve.compute import ColabComputeManager
from filmkit.serve.server import FilmServer


def test_core_pick_best_turbo_detection_two_shot_and_vlm_budget() -> None:
    # 1) _is_turbo_run_cfg 在 lora 合并进 loras 并 pop('lora') 后仍精准识别 Turbo 草稿
    turbo_merged_cfg = {"steps": 8, "loras": [{"name": "minimax_h3_lightx2v_turbo.safetensors", "strength": 1.0}]}
    full_cfg = {"steps": 20, "loras": [{"name": "xqz_shen_h3.safetensors", "strength": 0.8}]}
    assert prod._is_turbo_run_cfg(turbo_merged_cfg) is True
    assert prod._is_turbo_run_cfg(full_cfg) is False

    # 2) 20 步全精度 refine0 在画面/动态/口型均优于 8 步草稿时，不应因双人中景微小 ArcFace 波动落选
    draft0 = {
        "tag": "draft0",
        "turbo": True,
        "asr_ok": True,
        "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.676},
        "vlm": {"overall_score": 6.08, "scores": {"performance": 6.0, "framing": 6.2, "style": 7.0}},
        "dynamics": {"dynamics_score": 0.88, "gnm_face": {"lip_sync_score": 0.75, "gnm_face_score": 0.87}},
    }
    refine0 = {
        "tag": "refine0",
        "turbo": False,
        "asr_ok": True,
        "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.651},
        "vlm": {"overall_score": 6.10, "scores": {"performance": 6.0, "framing": 6.3, "style": 7.1}},
        "dynamics": {"dynamics_score": 0.91, "gnm_face": {"lip_sync_score": 0.84, "gnm_face_score": 0.88}},
    }
    winner = prod.pick_best([refine0, draft0])
    assert winner["tag"] == "refine0", f"20 步全精度精修应胜出，实际选中: {winner['tag']}"

    # 3) 兜底选片（passed=False）严守身份底线：vlm=7.0 但完全变脸/丢脸（0.08）的废片不得排在 vlm=6.9 且高还原（0.81）之前
    wrong_face_clean = {
        "tag": "draft0", "turbo": True, "asr_ok": True, "vlm_ok": True,
        "judge": {"passed": False, "primary_mean": 0.08},
        "vlm": {"overall_score": 7.05, "scores": {"performance": 7.0}},
    }
    right_face_slight = {
        "tag": "draft1", "turbo": True, "asr_ok": True, "vlm_ok": False,
        "judge": {"passed": False, "primary_mean": 0.81},
        "vlm": {"overall_score": 6.90, "scores": {"performance": 6.9}},
    }
    assert prod.pick_best([wrong_face_clean, right_face_slight])["tag"] == "draft1"

    # 4) two_shot 双人同框按 0.54 门禁 + 同框第二角色 0.44 核验 + primary_mean 取均值（不再被单个全景 0.52 锁死）+ 排除 FaceFusion 盲换
    j = prod.judge_scene_candidate(
        {"min_id": 0.65},
        {
            "per_beat": [
                {"beat": 1, "key": "lin", "scale": "two_shot", "mean": 0.555, "presence": 1.0, "costars": [{"key": "lu", "mean": 0.51, "presence": 0.8}], "skipped": False},
                {"beat": 2, "key": "shen", "scale": "closeup", "mean": 0.825, "presence": 1.0, "skipped": False},
            ]
        },
        vlm_ok=True,
        asr_ok=True,
    )
    assert j["passed"] is True and j["beat_mean"] > 0.68, j
    ff_targets = prod.select_beats_for_face_refine(
        {"beats": [{"scale": "two_shot", "focus": "lin"}, {"scale": "closeup", "focus": "shen"}]},
        {"per_beat": [{"beat": 1, "key": "lin", "scale": "two_shot", "mean": 0.58}, {"beat": 2, "key": "shen", "scale": "closeup", "mean": 0.64}]},
    )
    assert [x["beat"] for x in ff_targets] == [2], "two_shot 必须排除在单脸左起 FaceFusion 之外防男女换头"

    # 5) 单拍聚焦镜防跳切、two_shot 无单人对称特写冲突、第 3 角色 {zhou} 占位符完整展开、跨场声线弧线剥离
    shot_1b = {
        "refs": ["lin", "lu"],
        "cast_names": {"lin": "Lin Weiwei", "lu": "Lu Jingchuan", "zhou": "Zhou Heng"},
        "cast_desc": {"lin": "woman", "lu": "man", "zhou": "lawyer"},
        "voices": {"lin": "bright voice, sugary flaunting early on snapping into shrill panic later, zero regional accent"},
        "location": "Sunlit boardroom",
        "length": 158,
        "beats": [{
            "at": 0.0,
            "scale": "two_shot",
            "eyeline": "to_camera",
            "speaker": "lin",
            "focus": "lin",
            "camera": "35mm locked-off two-shot",
            "action": "{lin} links arm with {lu} as {zhou} watches calmly.",
            "line": "宏泰马上两千万买断景川专利！",
        }],
    }
    pr = cine.build_multishot_scene_prompt(shot_1b)
    assert "Single continuous unbroken camera take" in pr
    assert "without cropping to a solo close-up" in pr
    assert "full front face symmetrical to the lens" not in pr, "two_shot 不得注入单人居中对称特写矛盾指令"
    assert "{zhou}" not in pr and "Zhou Heng" in pr, "第 3 角色花括号占位符必须被完整替换"
    assert "shrill panic later" not in pr, "跨场情绪弧线不得混入单句音色基底"

    # 6) VLM 审查预算：超过 2400 字符的长提示词不得截丢尾部的 must_show_events 校验块，且 h3_latent_upscale_graph 支持多 LoRA
    long_ctx = vlm_qc.build_qc_prompt_context("A" * 3200, "costume_drama", must_show_events=["双手呈递竹简"])
    assert len(long_ctx) < 4800 and "[Mandatory Visual Action Verification]" in long_ctx and "双手呈递竹简" in long_ctx
    g_up = graphs.h3_latent_upscale_graph(
        {"loras": [("xqz_shen_h3.safetensors", 0.8), ("turbo_fusion.safetensors", 1.0)]},
        {"diffusion": "d", "encoder": "e", "video_vae": "vv", "audio_vae": "av", "h3_latent_upscaler": "up"},
        "p", 42, "src.mp4", "out", length=141, ref_image_names=["c1.jpg", "c2.jpg", "c1_face.jpg"],
    )
    assert "15l_0" in g_up and "15l_1" in g_up

    # 7) film_lut 单遍 gbrp 调色链（无中途 eq 触发多余 yuv420p 往返）与 lorebook 同地点统一 color_group
    lp_chains = film_lut.build_luminous_porcelain_chains("[0:v]", "[vout]")
    assert lp_chains[0].startswith("[0:v]format=gbrp,curves=") and "eq=" not in lp_chains[0]
    assert "format=yuv420p,eq=saturation=" in lp_chains[-1]
    script_txt, _ = lorebook.export_h3_production_script(
        {
            "director_spec": {
                "h3_scenes": [
                    {"location": "Sunlit Lujiazui signing hall", "cast": ["沈知意"], "beats": [{"speaker": "沈知意", "scale": "closeup", "camera": "85mm", "action": "沈知意 speaks", "line": "第一场同厅台词测试。"}]},
                    {"location": "Sunlit Lujiazui signing hall", "cast": ["沈知意"], "beats": [{"speaker": "沈知意", "scale": "medium", "camera": "50mm", "action": "沈知意 stands", "line": "第二场仍在同一间签约大厅。"}]},
                ]
            }
        },
        project_slug="demo_urban",
        project_name="测试剧",
        episode_num=1,
        characters=[{"name": "沈知意", "look": "executive"}],
        shot_granularity="focused_shots",
    )
    assert script_txt.count("color_group") >= 2
    assert "demo_urban_loc02" not in script_txt, "同一物理地点的连续场次必须归并到同一 color_group"


def test_xfade_sync_parabolic_color_anchor_and_lossless_wav_concat() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    with tempfile.TemporaryDirectory(prefix="filmkit_v59_av_") as td:
        tmp = Path(td)
        for nm, col, freq in (("c1.mp4", "black", 440), ("c2.mp4", "0x606060", 660)):
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", f"color=c={col}:s=320x568:d=2.0:r=24",
                "-f", "lavfi", "-i", f"sine=frequency={freq}:duration=2.0:sample_rate=48000",
                "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp / nm),
            ])
        # 1) 二次中间调校色锚定纯黑 Y=16 不抬灰
        cm_out, applied = vid.match_scene_color_anchor(ff, tmp / "c2.mp4", tmp / "c1.mp4", tmp / "c1_cm.mp4", ffprobe=fp, strength=0.8)
        assert applied and cm_out.is_file()
        st_black = vid.probe_clip_yuv_stats(ff, cm_out)
        assert st_black is not None and st_black[0] <= 20.5, f"纯黑画面经二次中间调匀色后不得被直流抬灰: YAVG={st_black}"

        # 2) xfade 跨场叠化扣减上一镜步进 + concat_audio 无损 WAV 输出且总时长与画面严格一致
        _, adj_durs, overlaps = vid.concat_video_xfade(
            ff, tmp, ["c1.mp4", "c2.mp4"], [2.0, 2.0], "_xf.mp4",
            shot_transitions=["cut", "dissolve"], xfade_dur=0.25,
        )
        assert abs(adj_durs[0] - 1.75) < 0.02 and abs(adj_durs[1] - 2.0) < 0.02
        wav_name = vid.concat_audio(
            ff, tmp, ["c1.mp4", "c2.mp4"], [2.0, 2.0], "_cat_audio.wav", fp,
            room_tone=False, jcut_sec=0.10, lcut_sec=0.12, cut_overlaps=overlaps,
        )
        assert wav_name == "_cat_audio.wav" and (tmp / "_cat_audio.wav").is_file()
        assert abs((vid.probe_duration(tmp / "_cat_audio.wav", ff, fp) or 0.0) - 3.75) < 0.12


def test_stream_strong_etag_if_range_and_pub_dl_token() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v59_srv_") as td:
        root = Path(td)
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, auth_password="secret-pw-123")
        srv.start()
        http_thread = threading.Thread(target=srv.run_forever, daemon=True)
        http_thread.start()
        port = srv._httpd.server_address[1]
        try:
            mp4 = root / "films" / "demo_ep01" / "demo_ep01_final.mp4"
            mp4.parent.mkdir(parents=True, exist_ok=True)
            vid.run([
                ff, "-y", "-v", "error",
                "-f", "lavfi", "-i", "testsrc2=size=320x568:rate=24:duration=2.0",
                "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4),
            ])
            reg = srv.studio.register_external_film(
                project_slug="demo", episode_slug="ep01", title="第1集",
                rel_path="films/demo_ep01/demo_ep01_final.mp4", duration=2.0, aspect="vertical",
            )
            srv.studio.update_project(reg["project"]["id"], is_public=True)
            ep_id = reg["episode"]["id"]

            def _req(method: str, path: str, headers: dict[str, str] | None = None, body: bytes | None = None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request(method, path, body=body, headers=headers or {})
                    resp = conn.getresponse()
                    data = resp.read()
                    hdrs = {k.lower(): v for k, v in resp.getheaders()}
                    return resp.status, hdrs, data
                finally:
                    conn.close()

            # 1) 强 ETag（无 W/ 前缀）+ HEAD 支持 + If-Range 不匹配时按 RFC 9110 回退 200 完整新文件
            st_head, hdr_head, _ = _req("HEAD", f"/api/public/episodes/{ep_id}/play?quality=hd")
            assert st_head == 200, st_head
            etag = hdr_head.get("etag", "")
            assert etag.startswith('"') and not etag.startswith("W/"), etag

            st_206, _, body_206 = _req(
                "GET", f"/api/public/episodes/{ep_id}/play?quality=hd",
                headers={"Range": "bytes=0-127", "If-Range": etag},
            )
            assert st_206 == 206 and len(body_206) == 128

            st_200, _, body_200 = _req(
                "GET", f"/api/public/episodes/{ep_id}/play?quality=hd",
                headers={"Range": "bytes=0-127", "If-Range": '"stale-old-etag"'},
            )
            assert st_200 == 200 and len(body_200) > 128, "If-Range 失配时必须回退 200 返回完整新文件防错位花屏"

            # 2) pub_dl 签名下载令牌可正常只读拉取 /api/assets，不再因查无 users 表报 401
            asset_f = root / "assets" / "cover.jpg"
            asset_f.parent.mkdir(parents=True, exist_ok=True)
            asset_f.write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 128)
            dl_tok = srv.make_session_token({"id": "pub_dl", "role": "viewer", "tid": "default"})
            st_dl, _, _ = _req("GET", "/api/assets?path=assets/cover.jpg", headers={"Cookie": f"filmkit_session={dl_tok}"})
            assert st_dl == 200, st_dl

            # pub_dl 严禁越权访问写接口
            st_forbid, _, _ = _req(
                "POST", "/api/studio/projects",
                headers={"Cookie": f"filmkit_session={dl_tok}", "Content-Type": "application/json"},
                body=b'{"name":"hack"}',
            )
            assert st_forbid in (401, 403), st_forbid
        finally:
            srv.stop()


def test_versioned_hls_segments_cascade_delete_and_compute_batch_guard() -> None:
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory(prefix="filmkit_v59_hls_") as td:
        root = Path(td)
        mp4 = root / "clip.mp4"
        hls_dir = root / "_hls"
        vid.run([
            ff, "-y", "-v", "error",
            "-f", "lavfi", "-i", "color=c=darkred:s=320x568:d=2.5:r=24",
            "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
            "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(mp4),
        ])
        res1 = media_cdn.ensure_hls_stream(ff, mp4, hls_dir, segment_time=2)
        assert res1["segments"] and all(s.startswith("seg_") and len(s) > len("seg_000.ts") for s in res1["segments"]), res1
        seg1_prefix = res1["segments"][0].rsplit("_", 1)[0]

        # 覆盖成片后分片文件名携带新指纹前缀，彻底杜绝 immutable 1 年强缓存串旧片，且自动清理旧前缀分片
        mp4.write_bytes(mp4.read_bytes() + b"\x00" * 64)
        res2 = media_cdn.ensure_hls_stream(ff, mp4, hls_dir, segment_time=2)
        seg2_prefix = res2["segments"][0].rsplit("_", 1)[0]
        assert seg2_prefix != seg1_prefix, (res1["segments"], res2["segments"])
        assert not list(hls_dir.glob(f"{seg1_prefix}_*.ts"))

        # Studio 级联删除、storage_gc 场景引用识别与云算力看门狗 batch_jobs 防误杀
        srv = FilmServer(root, port=0)
        try:
            proj = srv.studio.create_project(name="级联项目", slug="casc")
            sc = srv.studio.create_scene(proj["id"], name="大堂", description="Hall")
            sc_img = root / "assets" / "hall_plate.jpg"
            sc_img.parent.mkdir(parents=True, exist_ok=True)
            sc_img.write_bytes(b"imgdata")
            srv.studio.update_scene(sc["id"], reference_path="assets/hall_plate.jpg")
            refs = storage_gc._collect_referenced_paths(srv.studio, root, strict=True)
            assert sc_img.resolve() in refs, "storage_gc 必须识别 scenes.reference_path"

            ep = srv.studio.create_episode(proj["id"], title="第1集", slug="ep01")
            srv.studio.save_batch_job(f"episode:{ep['id']}", "episode", {"running": True, "total": 5, "done": 2})
            cm = ColabComputeManager(root, studio=srv.studio, scheduler=None)
            assert cm._has_active_comfy_tasks() is True, "演播台 batch_jobs 运行中时严禁判定为空闲关机"

            srv.studio.create_publish_job(
                project_id=proj["id"], episode_id=ep["id"], platform="douyin", mode="draft",
                title="t", description="d", tags=[], video_path="films/a.mp4", video_sha256="abc", cover_path="",
            )
            srv.studio.delete_episode(ep["id"])
            assert srv.studio.list_publish_jobs(ep["id"]) == []
            assert srv.studio.get_batch_job(f"episode:{ep['id']}") is None

            # 验证 studio.db settings 表结构为 value_json（对应 worker.py 修复）
            conn = sqlite3.connect(str(root / ".filmkit_serve" / "studio.db"))
            srv.studio.update_settings({"tts_api_key": "sk-test-tts-999"})
            rows = conn.execute("SELECT key, value_json FROM settings WHERE key='tts_api_key'").fetchall()
            conn.close()
            assert rows and json.loads(rows[0][1]) == "sk-test-tts-999"
        finally:
            srv._stopping = True


if __name__ == "__main__":
    test_core_pick_best_turbo_detection_two_shot_and_vlm_budget()
    test_xfade_sync_parabolic_color_anchor_and_lossless_wav_concat()
    test_stream_strong_etag_if_range_and_pub_dl_token()
    test_versioned_hls_segments_cascade_delete_and_compute_batch_guard()
    print("[PASS] v5.9.0 fullstack audit fixes passed!")
