#!/usr/bin/env python3
"""v3.7.0 前期剧情与分镜审定工作台（0-GPU）全链路回归测试：
1) 确定性五维审定（台词语速/书面腔/未建档角色/跨集昼夜跳变/动作因果过载与缺结果镜）+ LLM 融合与降级 + CLI review 命令；
2) Studio REST API 全流程：审稿 -> 逐镜批注 CRUD -> dry_run Diff 预览 -> 一键修订与快照留档 -> 历史回滚；
3) 可选开拍前剧本审定硬门禁（require_script_approval_before_shoot）：未审拦截 409 -> 审定通过放行 -> 改台词自动失效重拦 -> 生图候选不误重置；
4) 真实 FFmpeg 0-GPU 有声动态分镜预演（Animatic）生成（含无图分镜卡 + 有图首帧混合）与 Range 流式播放校验。
"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import production as prod
from filmkit import script_review as sr_mod
from filmkit import video as vid
from filmkit.serve.server import FilmServer


def test_deterministic_and_llm_script_audit_and_cli() -> None:
    ep = {
        "title": "第2集：破晓突围",
        "story_text": "简短梗概。",
    }
    shots = [
        {
            "sort_order": 1, "duration": 2.5, "cast": ["林昭", "未建档配角"],
            "shot_scale": "medium", "camera_angle": "eye_level",
            "dialogue": "总而言之，众所周知我们必须立刻全线反击把城外三万金军全部消灭干净一个不留！",
            "prompt": "Bright sunny daylight over the city wall, Captain Lin shouting.",
            "weapon_action": True,
        },
        {
            "sort_order": 2, "duration": 4.5, "cast": ["林昭"],
            "shot_scale": "medium", "camera_angle": "eye_level",
            "dialogue": "开火！",
            "prompt": "Captain Lin points forward.",
            "weapon_action": True,
        },
        {
            "sort_order": 3, "duration": 4.5, "cast": ["林昭"],
            "shot_scale": "medium", "camera_angle": "eye_level",
            "dialogue": "",
            "prompt": "Soldiers walk calmly down a quiet corridor.",
        },
    ]
    chars = [{"name": "林昭", "role": "主角", "look": "短发特战队长"}]
    cont = {"time_of_day": "雨夜", "injuries": {"林昭": "左臂擦伤"}}

    rep = sr_mod.audit_script_deterministic(ep, shots, characters=chars, continuity=cont)
    assert rep["method"] == "rules"
    assert rep["verdict"] == "fail"
    titles = [f["title"] for f in rep["findings"]]
    assert any("台词过长" in t for t in titles), f"应检出超长台词: {titles}"
    assert any("书面说明腔" in t for t in titles), f"应检出书面腔: {titles}"
    assert any("未在角色圣经建档" in t for t in titles), f"应检出未建档角色: {titles}"
    assert any("昼夜时间线" in t for t in titles), f"应检出跨集昼夜跳变: {titles}"
    assert any("触发动作缺少明确物理后果" in t for t in titles), f"应检出开火缺少物理结果镜: {titles}"
    assert any("伤势" in t for t in titles), f"应提示连戏伤势未体现: {titles}"

    # LLM 深度语义审稿融合
    def fake_llm(prompt: str, settings: dict) -> str:
        assert "第2集：破晓突围" in prompt
        return json.dumps({
            "scores": {"narrative": 72, "dialogue": 65, "continuity": 70, "causality": 60},
            "summary": "开场冲突直给但中段因果链缺失。",
            "findings": [{
                "severity": "warn", "category": "narrative", "shot_idx": 3,
                "title": "尾镜缺乏追更钩子", "detail": "走廊步行收尾过于平淡。",
                "suggestion": "改为敌军援兵火把逼近城门的悬念定格。",
            }],
        }, ensure_ascii=False)

    rep_llm = sr_mod.audit_script_smart(
        ep, shots, characters=chars, continuity=cont, use_llm=True, llm_caller=fake_llm,
    )
    assert rep_llm["method"] == "llm+rules"
    assert any(f["title"] == "尾镜缺乏追更钩子" and f["source"] == "llm" for f in rep_llm["findings"])

    # LLM 异常时安全降级为 rules
    rep_fallback = sr_mod.audit_script_smart(
        ep, shots, characters=chars, continuity=cont, use_llm=True,
        llm_caller=lambda _p, _s: (_ for _ in ()).throw(RuntimeError("timeout")),
    )
    assert rep_fallback["method"] == "rules"

    # CLI production.review_script 验证
    pilot = ROOT / "scripts" / "productions" / "render_iron_song_ep01_h3.py"
    spec, _ = prod.load_spec(pilot)
    with tempfile.TemporaryDirectory() as td:
        spec.film_dir = Path(td)
        cli_rep = prod.review_script(spec, use_llm=False)
        assert cli_rep["overall_score"] >= 70
        assert (Path(td) / "script_review_report.json").is_file()
    print("[PASS] 1) 五维确定性审定 + LLM 语义融合/降级 + CLI review 命令全通")


def test_studio_script_review_lifecycle_gate_and_animatic_e2e() -> None:
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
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

        def _req(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"} if data is not None else {}
            req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=45) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8"))

        try:
            code, pr = _req("POST", "/api/studio/projects", {"name": "铁血审定测试", "slug": "review_demo", "aspect": "vertical"})
            assert code == 201
            pid = pr["project"]["id"]

            code, _ = _req("POST", f"/api/studio/projects/{pid}/characters", {"name": "林昭", "role": "主角", "look": "短发战术服"})
            assert code == 201

            code, ep_res = _req("POST", f"/api/studio/projects/{pid}/episodes", {
                "title": "第1集：雨夜城头",
                "story_text": "公元1126年雨夜，特战队长林昭带队空降北宋汴梁城头，力挽狂澜击退金兵先头部队。",
                "aspect": "vertical",
            })
            assert code == 201
            eid = ep_res["episode"]["id"]

            # 添加 3 条分镜（故意包含书面腔 + 超长语速供一键修订测试）
            shot_ids: list[str] = []
            for idx, (dur, dial, prompt) in enumerate((
                (2.2, "总而言之，大宋的城墙今晚由我们特战小队来守住绝不后退一步！", "Rainy night Northern Song city wall establishing shot"),
                (3.0, "开火！", "Sniper fires rifle with bright muzzle flash on wet stone wall"),
                (2.5, "", "Enemy general recoils in shock beside snapping red banner in rain"),
            ), 1):
                code, s_res = _req("POST", f"/api/studio/episodes/{eid}/shots", {
                    "duration": dur, "cast": ["林昭"], "dialogue": dial, "subtitle": dial, "prompt": prompt,
                })
                assert code == 201, s_res
                shot_ids.append(s_res["shot"]["id"])

            # 1) 初始状态为 draft
            code, st0 = _req("GET", f"/api/studio/episodes/{eid}/script-review")
            assert code == 200 and st0["script_review_status"] == "draft" and st0["script_approved_fresh"] is False

            # 2) 运行离线审定 -> 推进到 reviewing 且检出书面腔/超长语速
            code, aud = _req("POST", f"/api/studio/episodes/{eid}/script-review/audit", {"use_llm": False})
            assert code == 200 and aud["script_review_status"] == "reviewing"
            assert aud["review"]["overall_score"] > 0 and len(aud["review"]["findings"]) >= 1

            # 3) 逐镜批注 CRUD
            code, ann_res = _req("POST", f"/api/studio/episodes/{eid}/script-review/annotations", {
                "comment": "第1镜台词删掉书面词并放宽时长", "shot_id": shot_ids[0], "shot_idx": 1, "severity": "error",
            })
            assert code == 201 and ann_res["state"]["open_annotations"] == 1
            aid = ann_res["annotation"]["id"]

            # 4) 一键修订 dry_run=true -> 仅返回 Diff，不改库
            code, dry = _req("POST", f"/api/studio/episodes/{eid}/script-review/revise", {"use_llm": False, "dry_run": True})
            assert code == 200 and dry["dry_run"] is True and dry["diff"]["changed_shots"] >= 1

            # 5) 一键应用修订 dry_run=false -> 留存快照、自动清理书面腔与拉长时长、标记批注已解决
            code, rev = _req("POST", f"/api/studio/episodes/{eid}/script-review/revise", {"use_llm": False, "dry_run": False})
            assert code == 200 and rev["dry_run"] is False
            assert len(rev["state"]["revisions"]) == 1
            assert rev["state"]["open_annotations"] == 0
            assert "总而言之" not in rev["shots"][0]["dialogue"]
            assert float(rev["shots"][0]["duration"]) > 2.2
            rev_id = rev["revision"]["id"]

            # 6) 回滚至修订前版本 -> 恢复原台词且生成备份快照
            code, rb = _req("POST", f"/api/studio/episodes/{eid}/script-review/rollback/{rev_id}")
            assert code == 200 and rb["ok"] is True
            assert "总而言之" in rb["shots"][0]["dialogue"]
            assert len(rb["state"]["revisions"]) == 2
            cur_shot_id = rb["shots"][0]["id"]

            # 7) 开启开拍前剧本审定硬门禁 -> 未审定通过时拦截 batch-generate 和 batch-animate（409）
            code, _ = _req("PUT", "/api/studio/settings", {"require_script_approval_before_shoot": True})
            assert code == 200
            code, blk_gen = _req("POST", f"/api/studio/episodes/{eid}/batch-generate", {"force": False})
            err_gen = blk_gen.get("error") or blk_gen.get("detail") or ""
            assert code == 409 and "前期剧情审定" in err_gen, blk_gen
            code, blk_ani = _req("POST", f"/api/studio/episodes/{eid}/batch-animate", {"force": False})
            err_ani = blk_ani.get("error") or blk_ani.get("detail") or ""
            assert code == 409 and "前期剧情审定" in err_ani, blk_ani

            # 8) 人工审定通过 -> 解锁开拍！且新增候选图不误撤销剧本审定
            code, dec = _req("POST", f"/api/studio/episodes/{eid}/script-review/decision", {
                "status": "approved", "reviewer": "总制片", "note": "剧情与分镜定稿通过",
            })
            assert code == 200 and dec["script_review_status"] == "approved" and dec["script_approved_fresh"] is True

            # 给镜 1 放入一张真实测试首帧图，验证不破坏 approved 状态
            img_rel = "assets/review_demo_s1.jpg"
            img_abs = root / img_rel
            vid.run([ff, "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x1e293b:s=360x640:d=0.1", "-frames:v", "1", str(img_abs)])
            srv.studio.add_shot_candidate(cur_shot_id, path=img_rel, kind="image", source="manual")
            code, st_after_img = _req("GET", f"/api/studio/episodes/{eid}/script-review")
            assert code == 200 and st_after_img["script_approved_fresh"] is True, "生图候选不得误撤销已通过的剧本审定"

            # 修改分镜台词 -> 自动失效回到 draft，门禁重新拦截 409！
            code, _ = _req("PATCH", f"/api/studio/shots/{cur_shot_id}", {"dialogue": "改了一句新台词！"})
            assert code == 200
            code, st_invalid = _req("GET", f"/api/studio/episodes/{eid}/script-review")
            assert code == 200 and st_invalid["script_review_status"] == "draft" and st_invalid["script_approved_fresh"] is False
            code, blk_again = _req("POST", f"/api/studio/episodes/{eid}/batch-generate", {"force": False})
            assert code == 409, f"修改剧本后应重新拦截开拍，实际 {code}"

            # 9) 真实 FFmpeg 0-GPU 有声分镜预演（Animatic：镜1有首帧图 + 镜2/3无图分镜卡）
            code, anim = _req("POST", f"/api/studio/episodes/{eid}/script-review/animatic", {"synth_tts": False, "with_bgm": False})
            assert code == 200, anim
            assert anim["animatic"]["shot_count"] == 3 and anim["animatic"]["size_bytes"] > 10_000
            # 验证 Range 流式视频播放返回 206 + MP4 ftyp
            vreq = urllib.request.Request(base + anim["animatic"]["url"], headers={"Range": "bytes=0-31"})
            with urllib.request.urlopen(vreq, timeout=15) as vr:
                assert vr.status in (200, 206)
                head = vr.read(32)
                assert b"ftyp" in head, f"预演流应为有效 MP4: {head!r}"
            anim_file = Path(anim["animatic"]["path"])
            assert vid.mp4_valid(anim_file, ff, fp)

            # 10) 删除批注校验
            code, del_r = _req("DELETE", f"/api/studio/script-annotations/{aid}")
            assert code == 200 and del_r["ok"] is True
        finally:
            srv.stop()
    print("[PASS] 2) Studio 前期剧情审定全闭环（审稿/批注/Diff修订/回滚/硬门禁/改稿失效/0-GPU预演流）全通")


if __name__ == "__main__":
    test_deterministic_and_llm_script_audit_and_cli()
    test_studio_script_review_lifecycle_gate_and_animatic_e2e()
    print("=== ALL v3.7.0 PRE-PRODUCTION SCRIPT REVIEW TESTS PASSED ===")
