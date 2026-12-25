#!/usr/bin/env python3
"""v3.3.0 核心武器/道具圣经（Prop Bible）、实战物理提示词、战场连续底噪、多季大纲账本与 H3 首帧锁定预演测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine, sfx as sfx_mod, video as vid


def test_prop_bible_tactical_prompt_and_battlefield_sfx() -> None:
    # 1) 武器动作 H3 提示词自动注入刚体枪管与实战物理约束
    sh = {
        "idx": 5, "shot_scale": "medium_wide", "camera_angle": "low_angle",
        "camera_move": "handheld", "eyeline": "off_right", "weapon_action": True,
        "prop_refs": ["rifle_sniper"], "location": "雨夜北宋城头垛口",
        "action": "Sniper Xie steadies his bolt-action rifle on wet stone and fires into the dark below",
        "line": "目标锁定，三百米风偏修正，开火！",
    }
    p = cine.build_cinema_h3_prompt(sh, has_voice_anchor=True)
    assert "rigid straight steel barrel" in p and "muzzle flash" in p
    assert "<d>[Chinese] 目标锁定，三百米风偏修正，开火！ </d>" in p and "<Audio 1>" in p

    # 2) 战场/雨夜城墙底噪自动推断与生成
    assert sfx_mod.infer_room_tone_for_episode([{"prompt": "雨夜北宋城墙烽火攻城"}]) == "rain_battlefield"
    assert sfx_mod.infer_room_tone_for_episode([{"prompt": "北宋城头狂风呼啸"}]) == "wind_city_wall"
    assert sfx_mod.infer_room_tone_for_episode([{"prompt": "深夜军营篝火"}]) == "campfire_night"
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        out_m4a = Path(td) / "rt.m4a"
        sfx_mod.build_continuous_room_tone(ff, out_m4a, tone="rain_battlefield", total_sec=2.0)
        assert out_m4a.is_file() and out_m4a.stat().st_size > 4_000
    print("[PASS] 1) 实战武器几何刚体提示词 & 战场/城头/军营连续底噪全通")


def test_prop_bible_and_season_plan_api_end_to_end() -> None:
    from filmkit.serve.server import FilmServer

    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="")
        srv.start()
        th = threading.Thread(target=srv.run_forever, daemon=True)
        th.start()
        for _ in range(50):
            if srv.port:
                break
            time.sleep(0.05)
        base = f"http://127.0.0.1:{srv.port}"

        def _jreq(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if data is not None else {}
            req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        try:
            code, p = _jreq("POST", "/api/studio/projects", {"name": "铁血入汴梁", "slug": "iron_song", "aspect": "vertical"})
            assert code == 201
            pid = p["project"]["id"]

            # 创建武器与盔甲道具
            code, pr = _jreq("POST", f"/api/studio/projects/{pid}/props", {
                "name": "CS/LR4高精狙击步枪",
                "category": "weapon",
                "description": "哑光黑色烤蓝钢重型枪管、8倍战术光学瞄具与两脚架",
            })
            assert code == 201, pr
            prid = pr["prop"]["id"]

            # AI 一键生成标准道具参考图（mock 生图）
            def fake_gen(prompt, ref_paths, settings, out_path, aspect="square"):
                assert "CS/LR4" in prompt and ref_paths == []
                vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x222831:s=256x256:d=0.1", "-frames:v", "1", str(out_path)])
                return Path(out_path)

            with mock.patch("filmkit.serve.engines._generate_via_gemini_image", side_effect=fake_gen):
                code, gen_res = _jreq("POST", f"/api/studio/props/{prid}/generate-ref")
            assert code == 200, gen_res
            assert gen_res["prop"]["reference_path"].endswith(".jpg")

            code, lst = _jreq("GET", f"/api/studio/projects/{pid}/props")
            assert code == 200 and len(lst["props"]) == 1

            # 多季大纲状态账本读写
            plan_body = {
                "title": "铁血入汴梁·第一季",
                "worldview": "五人现代特战小队携轻武器穿越靖康前夜北宋汴梁城",
                "episodes": [
                    {"ep_num": 1, "title": "雨夜城头，一枪定乾坤", "location": "北宋雨夜城头", "wardrobe": "迷彩战术背心", "props": "CS/LR4高精狙", "conflict": "金兵夜袭登城", "cliffhanger": "宋军守将跪问来历"},
                    {"ep_num": 2, "title": "铁骑破阵，火网封喉", "location": "晨雾护城河桥头", "wardrobe": "防弹衣配宋军披风", "props": "191步枪+烟雾弹", "conflict": "重骑冲锋", "cliffhanger": "神秘使者奉旨召见"},
                ],
            }
            code, saved = _jreq("PUT", f"/api/studio/projects/{pid}/season-plan", plan_body)
            assert code == 200 and len(saved["plan"]["episodes"]) == 2
            code, loaded = _jreq("GET", f"/api/studio/projects/{pid}/season-plan")
            assert code == 200 and loaded["plan"]["episodes"][1]["location"] == "晨雾护城河桥头"

            # 删除道具
            code, d = _jreq("DELETE", f"/api/studio/props/{prid}")
            assert code == 200 and d["ok"] is True
        finally:
            srv.stop()
    print("[PASS] 2) Web 演播台 Prop Bible CRUD + AI出参考图 + 多季大纲状态机 API 全通")


def test_iron_song_pilot_blueprint_and_h3_graph() -> None:
    from filmkit import graphs, production as prod

    pilot = ROOT / "scripts" / "productions" / "render_iron_song_ep01_h3.py"
    spec, _ = prod.load_spec(pilot)
    assert spec.strict_cinematography is True and spec.auto_first_frame is True
    assert len(spec.prop_bible) == 3 and len(spec.shots) == 9
    div = cine.audit_storyboard_diversity(spec.shots)
    assert div["score"] >= 90, f"先导集分镜多样性评分不足: {div}"
    dummy = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors",
        "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = dict(prod.DEFAULT_H3_CFG)
    for s in spec.shots:
        all_refs = list(s.get("refs") or []) + [pk for pk in (s.get("prop_refs") or []) if pk not in (s.get("refs") or [])]
        assert all_refs, f"镜 {s['idx']} 至少应绑定角色或道具圣经参考图"
        g = graphs.h3_reference_graph(
            cfg, dummy, spec.h3_prompt(s, has_voice_anchor=bool(s.get("use_anchor"))),
            s["seed"], int(s["length"]), [f"{k}.jpg" for k in all_refs], f"t_s{s['idx']:02d}",
            first_frame="ff.jpg",
        )
        assert "5" in g
    print(f"[PASS] 3) 《铁血入汴梁》先导集分镜审计 ({div['score']}/100) + 全 9 镜首帧/道具圣经 H3 图谱校验全通")

    # 4) 验证 generate_wardrobe_identity_ref 带 harmonize_anchor 时真实 FFmpeg 肤色对齐（回归防参序错位）
    ff = vid.find_ffmpeg(None)
    with tempfile.TemporaryDirectory() as td:
        td_p = Path(td)
        face = td_p / "face.jpg"
        anc = td_p / "anchor.jpg"
        out = td_p / "out_costar.jpg"
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xd8b8a4:s=256x256:d=0.1", "-frames:v", "1", str(face)])
        vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0xd8b8a4:s=256x256:d=0.1", "-frames:v", "1", str(anc)])

        def _fake_wardrobe(prompt, ref_paths, settings, out_path, aspect="vertical"):
            vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x886644:s=256x256:d=0.1", "-frames:v", "1", str(out_path)])
            return Path(out_path)

        with mock.patch("filmkit.serve.engines._generate_via_gemini_image", side_effect=_fake_wardrobe):
            res = cine.generate_wardrobe_identity_ref(
                face, out, character_desc="配角", outfit_desc="战术夹克", harmonize_anchor=anc, harmonize_strength=0.6
            )
        assert res.is_file() and res.stat().st_size > 200
        y_after = vid.probe_portrait_yuv_stats(ff, res)
        assert y_after is not None and y_after[0] > 115.0, f"应温和拉亮趋近主角基准照且保黑位不抬灰: {y_after}"
    print("[PASS] 4) 换装定妆照 harmonize_anchor 真实 FFmpeg 光色对齐回归全通")


if __name__ == "__main__":
    test_prop_bible_tactical_prompt_and_battlefield_sfx()
    test_prop_bible_and_season_plan_api_end_to_end()
    test_iron_song_pilot_blueprint_and_h3_graph()
    print("=== ALL v3.3 PROP BIBLE & TACTICAL H3 TESTS PASSED ===")
