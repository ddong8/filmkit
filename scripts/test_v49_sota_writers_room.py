#!/usr/bin/env python3
"""FilmKit v4.9 SOTA 编剧室补全项回归测试（盲测去角色名归因 / 空间动线防瞬移 / 40集超长剧 Lorebook Hybrid RAG / 一键导出可执行 H3 制片脚本）。"""
from __future__ import annotations

import http.cookiejar
import json
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import lorebook as lb_mod
from filmkit import production as prod_mod
from filmkit import writers_room as wr_mod
from filmkit.serve.server import FilmServer


def _sample_characters() -> list[dict]:
    return [
        {
            "name": "沈归",
            "role": "悬泉置啬夫",
            "look": "Western Han frontier scribe in worn slate linen robe",
            "voice": "zh-CN-YunxiNeural",
            "voice_card": {
                "secret_motive": "追查假军印与边仓火油源头",
                "speech_syntax": "6-14字冷静反问句，直指物证破绽",
                "deflection_tactic": "反抛物理细节逼对方露怯",
                "forbidden_words": ["怎么会这样", "饶命啊"],
                "anchor_lines": ["疏勒官仓，怎会有玉门红泥？", "草心裹着冷盐霜——谁帮你拆的封？"],
            },
        },
        {
            "name": "冯破",
            "role": "军侯司马",
            "look": "Western Han frontier military officer in dark iron lamellar armor",
            "voice": "zh-CN-YunjianNeural",
            "voice_card": {
                "secret_motive": "遮掩军印押票真正流向，防止追到幕后",
                "speech_syntax": "短促强硬命令与军法压迫句，极少解释",
                "deflection_tactic": "以军法封场压人闭嘴",
                "forbidden_words": ["请多指教", "小的冤枉"],
                "anchor_lines": ["住手！军情封仓，违者按军法拿问！", "滚出去，这里轮不到啬夫插手！"],
            },
        },
        {
            "name": "钱书吏",
            "role": "油滑粮官书吏",
            "look": "Middle-aged Han clerk with ink-stained sleeves",
            "voice": "zh-CN-YunyangNeural",
            "voice_card": {
                "secret_motive": "两边讨好保命",
                "speech_syntax": "急促求饶狡辩口吻，常喊大人和小的",
                "deflection_tactic": "哭穷甩锅喊冤枉",
                "forbidden_words": ["按军法拿问"],
                "anchor_lines": ["大人饶命，小的真不是存心瞒报啊！", "小的冤枉，这账册都是上面压下来的！"],
            },
        },
    ]


def test_blind_line_attribution_and_rewrite_trigger() -> None:
    chars = _sample_characters()
    # 1) 离线确定性盲测：语态差异鲜明的 6 句台词，应高准确率归因通过
    distinct_draft = {
        "scenes": [
            {
                "scene_idx": 1,
                "location": "焦黑后仓废墟",
                "beats": [
                    {"speaker": "沈归", "line": "官仓干草，怎会烧出玉门红泥与油垢？"},
                    {"speaker": "冯破", "line": "住手！军情封仓，按军法拿问！"},
                    {"speaker": "钱书吏", "line": "大人饶命，小的真不是有意藏起账册！"},
                    {"speaker": "沈归", "line": "草心冷盐霜未化——谁帮你拆的封？"},
                    {"speaker": "冯破", "line": "闭嘴！滚出去，轮不到你多嘴！"},
                    {"speaker": "钱书吏", "line": "小的冤枉啊大人，真不是小的放的火！"},
                ],
            }
        ]
    }
    det_res = wr_mod.run_blind_line_attribution(distinct_draft, characters=chars, use_llm=False, min_accuracy=0.80)
    assert not det_res["skipped"] and det_res["method"] == "deterministic"
    assert det_res["accuracy"] >= 0.83 and det_res["passed"] is True, det_res

    # 2) LLM 盲测归因 < 80% 触发声音坍塌惩罚，并在编剧室循环内驱动第 2 轮改稿修复至 100%
    ba_round = {"n": 0}
    dlg_round = {"n": 0}

    def _mock_llm(stage: str, prompt: str, _st: dict) -> str:
        if stage == "architect":
            return json.dumps({
                "episode_title": "灰下双印",
                "logline": "沈归验灰逼问冯破与钱书吏，扯出太守府军印",
                "hook_3s": "青铜书刀挑起蓝黑猛火油残灰",
                "cliffhanger": "瓦砾下现出半枚带太守府暗记的铁匣",
                "scenes": [
                    {
                        "scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破", "钱书吏"],
                        "emotion": "tension", "goal": "验灰查火源", "conflict": "封仓对抗", "twist": "猛火油现形",
                        "spatial_state": {
                            "沈归": {"start": "后仓废墟灰堆旁", "end": "后仓废墟灰堆旁", "transition_reason": ""},
                            "冯破": {"start": "后仓废墟入口", "end": "后仓废墟灰堆旁", "transition_reason": ""},
                            "钱书吏": {"start": "后仓废墟檐下", "end": "后仓废墟檐下", "transition_reason": ""},
                        },
                        "beats_outline": ["挑灰", "喝止", "求饶"],
                    },
                ],
            }, ensure_ascii=False)
        if stage == "dialogue":
            dlg_round["n"] += 1
            if dlg_round["n"] == 2:
                assert "盲测去角色名台词归因准确率仅" in prompt, "第 2 轮改稿必须收到盲测混淆反馈"
            return json.dumps({
                "episode_title": "灰下双印",
                "logline": "沈归验灰逼问冯破与钱书吏",
                "hook_3s": "书刀挑起蓝黑火油灰凑近冯破鼻尖",
                "cliffhanger": "半枚焦黑军印从瓦砾下滑出",
                "scenes": [
                    {
                        "scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破", "钱书吏"],
                        "emotion": "tension", "conflict": "验灰对抗", "twist": "火油露馅",
                        "spatial_state": {
                            "沈归": {"start": "后仓废墟灰堆旁", "end": "后仓废墟灰堆旁", "transition_reason": ""},
                            "冯破": {"start": "后仓废墟入口", "end": "后仓废墟灰堆旁", "transition_reason": ""},
                            "钱书吏": {"start": "后仓废墟檐下", "end": "后仓废墟檐下", "transition_reason": ""},
                        },
                        "beats": [
                            {"at": 0.0, "speaker": "沈归", "objective": "查油源", "subtext": "人为纵火", "physical_tell": "书刀刮灰", "line": "官仓干草，怎会烧出黑油？"},
                            {"at": 3.0, "speaker": "冯破", "objective": "封场", "subtext": "不准再挖", "physical_tell": "按住刀柄", "line": "住手！军情封仓按军法拿问！"},
                            {"at": 6.0, "speaker": "钱书吏", "objective": "脱罪", "subtext": "怕被灭口", "physical_tell": "抱头蹲下", "line": "大人饶命，小的真不知情！"},
                            {"at": 9.0, "speaker": "沈归", "objective": "逼供", "subtext": "谁开的锁", "physical_tell": "举起残锁", "line": "锁舌无撬痕——谁交的钥匙？"},
                        ],
                    }
                ],
            }, ensure_ascii=False)
        if stage == "blind_attribution":
            ba_round["n"] += 1
            # 第 1 轮故意猜错一半（50% < 80%），第 2 轮全部猜对（100%）
            # 从 prompt 里提取真实顺序，模拟独立评测员返回
            import re as _re
            ids_lines = _re.findall(r"- (L\d+): 「([^」]+)」", prompt)
            guesses = []
            for idx, (lid, txt) in enumerate(ids_lines):
                if "怎会" in txt or "谁交的" in txt:
                    true_spk = "沈归"
                elif "军法" in txt:
                    true_spk = "冯破"
                else:
                    true_spk = "钱书吏"
                pred = ("冯破" if true_spk == "沈归" else "沈归") if (ba_round["n"] == 1 and idx < 2) else true_spk
                guesses.append({"id": lid, "speaker": pred, "reason": "句法判断"})
            return json.dumps({"guesses": guesses}, ensure_ascii=False)
        if stage == "critic":
            sc = 82 if ba_round["n"] == 1 else 93
            return json.dumps({
                "scores": {"hook": 90, "pacing_density": 88, "character_voice": sc, "subtext": 90, "causality": 90, "continuity_payoff": 89},
                "verdict": "revise" if ba_round["n"] == 1 else "pass",
                "summary": "第1轮声音趋同，第2轮拉开声线差距",
                "findings": [],
            }, ensure_ascii=False)
        return json.dumps({"style": "Han realism", "h3_scenes": []}, ensure_ascii=False)

    res = wr_mod.run_writers_room(
        "废墟验灰对峙", title="灰下双印", episode_num=8, num_scenes=2, pitch_count=1,
        characters=chars, max_rounds=2, target_score=86, output_format="h3_scenes", llm_caller=_mock_llm,
    )
    assert ba_round["n"] == 2 and dlg_round["n"] == 2
    assert res["rounds"][0]["blind_accuracy"] == 0.5
    assert res["rounds"][1]["blind_accuracy"] == 1.0
    assert res["blind_attribution"]["passed"] is True and res["blind_attribution"]["accuracy"] == 1.0


def test_spatial_blocking_tracker_catches_teleport() -> None:
    # 1) 跨场无物理移动动因直接换地点 -> 必须报 spatial_teleport 阻断级错误
    teleport_draft = {
        "hook_3s": "书刀挑起猛火油灰堆",
        "cliffhanger": "瓦砾下露出太守府半枚军印",
        "scenes": [
            {
                "scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破"],
                "conflict": "验灰封场", "twist": "发现火油",
                "spatial_state": {
                    "冯破": {"start": "后仓废墟北墙", "end": "后仓废墟北墙", "transition_reason": ""},
                },
                "beats": [{"at": 0.0, "speaker": "冯破", "objective": "封场", "subtext": "挡灰", "physical_tell": "踩住灰堆", "line": "后仓归军署管！"}],
            },
            {
                "scene_idx": 2, "location": "城外烽燧塔顶", "cast": ["冯破"],
                "conflict": "发信号", "twist": "暗传消息",
                "spatial_state": {
                    "冯破": {"start": "十里外烽燧塔顶", "end": "十里外烽燧塔顶", "transition_reason": ""},
                },
                "beats": [{"at": 0.0, "speaker": "冯破", "objective": "传信", "subtext": "灭口", "physical_tell": "举火折", "line": "火已经点干净了。"}],
            },
        ],
    }
    sp_bad = wr_mod.audit_spatial_blocking(teleport_draft)
    assert sp_bad["passed"] is False and len(sp_bad["teleports"]) == 1
    assert sp_bad["teleports"][0]["character"] == "冯破"
    det_bad = wr_mod.audit_writers_room_draft(teleport_draft)
    assert any(f.get("code") == "spatial_teleport" and f.get("severity") == "error" for f in det_bad["findings"])
    # 空间瞬移属于 causality 错误，必须路由到结构级回炉！
    assert wr_mod._needs_structural_revision(det_bad) is True

    # 2) 补上合理的物理移动动因 transition_reason 后 -> 通过校验
    teleport_draft["scenes"][1]["spatial_state"]["冯破"]["transition_reason"] = "趁火场混乱骑快马绕西坡疾驰半个时辰登塔"
    sp_ok = wr_mod.audit_spatial_blocking(teleport_draft)
    assert sp_ok["passed"] is True and len(sp_ok["teleports"]) == 0, sp_ok


def test_40_episode_lorebook_hybrid_rag_and_h3_script_export() -> None:
    # 1) 40 集超长剧压力测试：在第 2 集埋下「左肩胡人狼牙箭旧伤」与「玄铁暗桩玉佩」，用 38 集 150+ 条干扰记忆掩埋，在第 40 集召回必须命中 Top-5！
    entries: list[dict] = [
        {
            "episode_num": 2,
            "category": "injury",
            "title": "沈归左肩胡人狼牙箭旧伤",
            "content": "第2集戈壁遭遇黑骑伏击，沈归左肩中狼牙毒箭，留有遇寒便剧痛抖手的旧伤暗疾。",
            "entities": ["沈归", "狼牙毒箭", "黑骑"],
            "importance": 5,
            "status": "active",
        },
        {
            "episode_num": 2,
            "category": "hook",
            "title": "H02: 龟兹商队暗藏半块玄铁虎符",
            "content": "第2集驿卒临死塞给沈归半块玄铁虎符，称另一半在敦煌太守密室，尚未查明归属。",
            "entities": ["沈归", "玄铁虎符", "敦煌太守"],
            "importance": 5,
            "status": "open",
        },
    ]
    for ep_i in range(3, 40):
        for k in range(4):
            entries.append({
                "episode_num": ep_i,
                "category": "event",
                "title": f"第{ep_i}集常规驿站公文流转事件{k}",
                "content": f"第{ep_i}集驿卒清点日常草料麦麸马匹数目并登记传舍竹简第{k}卷。",
                "entities": ["驿卒", "草料", f"竹简{ep_i}"],
                "importance": 2,
                "status": "active",
            })

    merged = lb_mod.merge_lore_entries([], entries)
    assert len(merged) == 2 + 37 * 4, f"应完整保留全部 150 条超长剧记忆不截断，实得 {len(merged)}"

    hits = lb_mod.query_lorebook_hybrid(
        merged,
        "第40集大雪夜对决敦煌太守，沈归拔刀时左肩旧伤发作并亮出当年半块玄铁虎符",
        entities=["沈归", "敦煌太守"],
        current_ep=40,
        top_k=5,
    )
    top_titles = [h["title"] for h in hits]
    assert any("左肩胡人狼牙箭旧伤" in t for t in top_titles), f"未在 Top-5 召回第2集伤势: {top_titles}"
    assert any("玄铁虎符" in t for t in top_titles), f"未在 Top-5 召回第2集长线暗桩: {top_titles}"
    prompt_txt = lb_mod.format_lorebook_prompt(hits)
    assert "EP02/injury" in prompt_txt and "EP02/hook·open" in prompt_txt

    # 2) 一键导出可执行 MiniMax-H3 Python 制片脚本 + 真正通过 filmkit.production.load_spec 校验！
    chars = _sample_characters()
    wr_result = {
        "episode_title": "灰下铁匣，暗印惊心",
        "logline": "沈归验灰挖出猛火油与半枚太守府军印",
        "hook_3s": "青铜书刀挑起蓝黑油灰凑近冯破鼻尖",
        "cliffhanger": "瓦砾下露出刻着敦煌太守府暗记的铁匣残角",
        "overall_score": 91,
        "director_spec": {
            "style": "Prestige Western Han historical cinema, ARRI Alexa 35, dry matte skin with real pores",
            "h3_scenes": [
                {
                    "idx": 1, "length": 328, "duration": 13.7,
                    "location": "Charred Han granary ruins at grey dawn",
                    "cast": ["沈归", "冯破"],
                    "emotion": "tension",
                    "sound": "crackling dying embers, boots crunching on wet charred timber, desert wind",
                    "beats": [
                        {
                            "at": 0.0, "speaker": "沈归", "focus": "沈归", "scale": "closeup", "eyeline": "near_axis",
                            "camera": "Handheld push-in on 沈归 holding bronze scribe knife",
                            "action": "沈归 lifts glistening black oil-soaked ash toward 冯破",
                            "micro_acting": "Steady cold eyes shift down to the charred wood then snap up",
                            "line": "官仓干草，怎会烧出西域猛火油？", "tone": "calm, razor-sharp",
                        },
                        {
                            "at": 5.5, "speaker": "冯破", "focus": "冯破", "scale": "medium", "eyeline": "each_other",
                            "camera": "Whip-pan to 冯破 stepping forward in iron armor",
                            "action": "冯破 crushes the charred timber under his iron-plated boot",
                            "micro_acting": "Jaw tightens, thumb snaps onto bronze sword guard",
                            "line": "军情封仓，啬夫越界了！", "tone": "hostile, clipped",
                        },
                    ],
                },
                {
                    "idx": 2, "length": 311, "duration": 13.0,
                    "location": "East rubble wall of granary courtyard",
                    "cast": ["沈归", "冯破"],
                    "emotion": "twist",
                    "sound": "scraping pottery shards, metallic clink of scorched iron box",
                    "beats": [
                        {
                            "at": 0.0, "speaker": "沈归", "focus": "沈归", "scale": "extreme_closeup", "eyeline": "to_camera",
                            "camera": "Slow ominous push-in toward 沈归 holding half-melted seal",
                            "action": "沈归 wipes soot off the iron military seal fragment",
                            "micro_acting": "Faint chilling smirk, unwavering eye contact",
                            "line": "铁匣烧不化——这印，冯司马眼熟？", "tone": "chilling, quiet",
                        },
                    ],
                },
            ],
        },
    }
    with tempfile.TemporaryDirectory(prefix="filmkit_v49_export_") as td:
        out_py = Path(td) / "render_xuanquan_zhi_ep08_h3.py"
        code, saved = lb_mod.export_h3_production_script(
            wr_result,
            project_slug="xuanquan_zhi",
            project_name="悬泉置",
            episode_num=8,
            characters=chars,
            out_path=out_py,
            template_script_path=ROOT / "scripts/productions/render_xuanquan_zhi_ep07_h3.py",
        )
        assert saved and saved.is_file() and "SHOTS:" in code
        assert "{shen}" in code and "{feng}" in code
        spec, mod = prod_mod.load_spec(saved)
        assert spec.slug == "xuanquan_zhi_ep08"
        assert len(spec.shots) == 2
        assert spec.shots[0]["length"] == 328
        assert spec.shots[0]["beats"][0]["speaker"] == "shen"
        prompt_test = spec.h3_prompt(spec.shots[0], has_voice_anchor=True)
        assert "xqz_shen," in prompt_test and "官仓干草" in prompt_test


def _req(op, url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    with op.open(req, timeout=20) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_studio_api_lorebook_and_export_script_e2e() -> None:
    with tempfile.TemporaryDirectory(prefix="filmkit_v49_api_") as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="sota-pw")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        try:
            _req(op, f"{base}/api/login", "POST", {"password": "sota-pw"})
            _, p_r = _req(op, f"{base}/api/studio/projects", "POST", {"name": "悬泉置长剧", "slug": "xuanquan_zhi", "preset": "live_action_drama"})
            pid = p_r["project"]["id"]
            for ch in _sample_characters()[:2]:
                _req(op, f"{base}/api/studio/projects/{pid}/characters", "POST", ch)

            # 1) 手工录入早期第 2 集伤势暗桩到 Lorebook 并 Hybrid RAG 检索
            c_add, r_add = _req(op, f"{base}/api/studio/projects/{pid}/lorebook", "POST", {
                "episode_num": 2, "category": "injury",
                "title": "沈归左肩箭伤", "content": "第2集左肩中胡人狼牙毒箭留暗疾",
                "entities": ["沈归", "狼牙毒箭"], "importance": 5, "status": "active",
            })
            assert c_add == 201 and r_add["total"] == 1

            c_q, r_q = _req(op, f"{base}/api/studio/projects/{pid}/lorebook?q=%E5%B7%A6%E8%82%A9%E7%AE%AD%E4%BC%A4&current_ep=30")
            assert c_q == 200 and r_q["total"] == 1 and r_q["entries"][0]["title"] == "沈归左肩箭伤"

            # 2) 创建剧集并跑编剧室（验证 blind_attribution / spatial_blocking / new_lore_entries 全链路落库）
            _, ep_r = _req(op, f"{base}/api/studio/projects/{pid}/episodes", "POST", {
                "title": "第8集", "slug": "ep08", "engine": "h3", "story_text": "废墟验灰查铁匣",
            })
            eid = ep_r["episode"]["id"]
            fake_wr = {
                "episode_title": "灰下铁匣",
                "logline": "废墟验灰挖出铁匣",
                "hook_3s": "书刀挑起猛火油灰",
                "cliffhanger": "瓦砾露出太守府半枚军印",
                "overall_score": 92,
                "scores": {"hook": 93, "pacing_density": 90, "character_voice": 92, "subtext": 93, "causality": 91, "continuity_payoff": 92},
                "summary": "终审通过",
                "findings": [],
                "rounds": [{"round": 1, "overall_score": 92, "scores": {"hook": 93}, "blind_accuracy": 0.92, "spatial_teleports": 0, "summary": "pass"}],
                "blind_attribution": {"skipped": False, "method": "llm", "accuracy": 0.92, "min_accuracy": 0.80, "passed": True, "total_lines": 12, "correct_lines": 11, "confused": []},
                "spatial_blocking": {"passed": True, "tracked_characters": 2, "teleports": [], "trails": {"沈归": [{"scene_idx": 1, "start": "废墟", "end": "废墟"}]}},
                "lorebook_hits": r_q["entries"],
                "new_lore_entries": [{"episode_num": 8, "category": "hook", "title": "太守府暗记铁匣", "content": "焦灰挖出刻敦煌太守暗记铁匣", "entities": ["沈归", "铁匣"], "importance": 5, "status": "open"}],
                "models_used": {"architect": "gemini-4-carbon"},
                "elapsed_sec": 6.5,
                "literary_script": {
                    "scenes": [{
                        "scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破"], "emotion": "tension",
                        "spatial_state": {"沈归": {"start": "灰堆旁", "end": "灰堆旁", "transition_reason": ""}},
                        "beats": [{"at": 0.0, "speaker": "沈归", "objective": "验油", "subtext": "揭穿纵火", "physical_tell": "挑焦木", "line": "官仓干草，哪来的猛火油？", "eyeline_hint": "near_axis"}],
                    }],
                },
                "director_spec": {
                    "style": "Han dynasty cinema realism",
                    "shots": [{"hero": True, "duration": 4.0, "shot_scale": "closeup", "camera_angle": "eye_level", "eyeline": "near_axis", "cast": ["沈归"], "dialogue": "官仓干草，哪来的猛火油？", "prompt": "Close-up of Shen"}],
                },
                "updated_story_ledger": wr_mod.normalize_story_ledger({"open_hooks": [{"id": "H08", "setup": "太守府暗记铁匣", "urgency": "high"}]}),
                "output_format": "studio_shots",
            }
            with patch.object(wr_mod, "run_writers_room", return_value=fake_wr):
                c_wr, r_wr = _req(op, f"{base}/api/studio/episodes/{eid}/writers-room", "POST", {"story_text": "废墟验灰查铁匣"})
            assert c_wr == 200
            assert r_wr["writers_room"]["blind_attribution"]["accuracy"] == 0.92
            assert r_wr["writers_room"]["spatial_blocking"]["passed"] is True

            # 验证 new_lore_entries 已自动合入项目持久化 Lorebook
            _, lb_after = _req(op, f"{base}/api/studio/projects/{pid}/lorebook")
            assert lb_after["total"] >= 2 and any("太守府暗记铁匣" in e["title"] for e in lb_after["entries"])

            # 3) 全剧重建 Lorebook 索引接口
            c_rb, r_rb = _req(op, f"{base}/api/studio/projects/{pid}/lorebook/rebuild", "POST", {})
            assert c_rb == 200 and r_rb["total"] >= 2

            # 4) 一键导出可执行 MiniMax-H3 Python 制片脚本接口 + 语法校验 + load_spec 验证
            c_exp, r_exp = _req(op, f"{base}/api/studio/episodes/{eid}/writers-room/export-script", "POST", {"episode_num": 8})
            assert c_exp == 200 and r_exp["filename"] == "render_xuanquan_zhi_ep08_h3.py"
            assert r_exp["scene_count"] == 1
            compile(r_exp["script_code"], r_exp["filename"], "exec")
            exp_file = root / r_exp["filename"]
            exp_file.write_text(r_exp["script_code"], encoding="utf-8")
            sp_loaded, _ = prod_mod.load_spec(exp_file)
            assert sp_loaded.slug == "xuanquan_zhi_ep08" and len(sp_loaded.shots) == 1

            # 5) 前端面板接入检查
            wr_tsx = (ROOT / "web/src/components/studio/WritersRoomPanel.tsx").read_text(encoding="utf-8")
            assert "blind_attribution" in wr_tsx and "spatial_blocking" in wr_tsx
            assert "rebuildLorebook" in wr_tsx and "exportWritersRoomScript" in wr_tsx
        finally:
            srv.stop()


if __name__ == "__main__":
    test_blind_line_attribution_and_rewrite_trigger()
    test_spatial_blocking_tracker_catches_teleport()
    test_40_episode_lorebook_hybrid_rag_and_h3_script_export()
    test_studio_api_lorebook_and_export_script_e2e()
    print("=== ALL v4.9 SOTA WRITERS ROOM TESTS PASSED ===")
