#!/usr/bin/env python3
"""v5.7.0 电影级台词松弛节奏与呼吸留白体系回归测试。

验证项：
1) count_spoken_cn_chars 与 audit_dialogue_pacing 准确检出高密度抢拍场景与低无声留白；
2) rebalance_scene_pacing 自动扩足 15.08s (362f) 帧长并按字数+气口重分配节拍时间窗，显著降低峰值字/秒；
3) _compile_expressive_vocal_direction 去除 accelerating pace / hurried 等加速赶拍词，同时保留情绪起伏；
4) build_multishot_scene_prompt 注入电影从容语速指令，并为无台词节拍显式写入沉默留白提示；
5) writers_room 编剧室字数硬指标收紧到 22~36 字/场、4~13 字/句，围读审计精准拦截 >44 字或 >=4 句连续开口；
6) lorebook.export_h3_production_script 导出 H3 剧本时自动触发节奏呼吸重排。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine
from filmkit import lorebook
from filmkit import writers_room as wr


def test_audit_and_rebalance_scene_pacing() -> None:
    assert cine.count_spoken_cn_chars("都尉府上月换了新印——你这旧泥，哪来的？") == 16
    assert cine.count_spoken_cn_chars("  …… ") == 0

    cramped_scene = [{
        "idx": 1,
        "length": 328,  # 13.67s，原本太短
        "beats": [
            {"at": 0.0, "speaker": "shen", "line": "简上写昨夜亥时领精料十石。"},     # 12字
            {"at": 4.2, "speaker": "feng", "line": "放屁！老子半粒没见！"},            # 8字
            {"at": 8.8, "speaker": "", "line": ""},                                    # 无声拍
            {"at": 10.9, "speaker": "qian", "line": "墨是新改的！唯你管车轴的副卫来过！"},  # 15字挤进2.77s = 5.4字/s！
        ],
    }]
    before = cine.audit_dialogue_pacing(cramped_scene)
    assert not before["passed"], f"预期检出末拍抢拍，实际: {before}"
    assert before["max_beat_cps"] > 5.0

    rebalanced, stats = cine.rebalance_scene_pacing(cramped_scene)
    assert stats["expanded_scenes"] == 1
    assert rebalanced[0]["length"] == 362, f"应扩足至 362 帧 (15.08s)，实际: {rebalanced[0]['length']}"

    after = cine.audit_dialogue_pacing(rebalanced)
    assert after["max_beat_cps"] < before["max_beat_cps"] - 1.5, (before, after)
    assert after["max_beat_cps"] <= 3.1, after
    # 15 字末拍窗口应显著宽于 8 字第二拍窗口
    wins = cine.scene_beat_windows(rebalanced[0])
    dur_b2 = wins[1][1] - wins[1][0]
    dur_b4 = wins[3][1] - wins[3][0]
    assert dur_b4 > dur_b2 + 0.6, f"长句拍应获更宽时间窗: b2={dur_b2:.2f}s, b4={dur_b4:.2f}s"


def test_unhurried_vocal_direction_and_silent_beat_prompt() -> None:
    prep_ang, style_ang, _ = cine._compile_expressive_vocal_direction("furious, barked", "booming voice")
    assert "accelerating pace" not in style_ang.lower()
    assert prep_ang == ""
    assert "surging volume" in style_ang.lower() and "explosive pitch spikes" not in style_ang.lower()

    prep_pan, style_pan, _ = cine._compile_expressive_vocal_direction("panicked, urgent", "tremulous voice")
    assert "hurried" not in prep_pan.lower()
    assert "breathless" not in style_pan.lower()
    assert prep_pan == "" and "pause" in style_pan.lower()

    prompt = cine.build_multishot_scene_prompt({
        "refs": ["shen"],
        "cast_names": {"shen": "Shen Gui"},
        "cast_desc": {"shen": "Han magistrate"},
        "voices": {"shen": "deep voice"},
        "location": "Dimly lit relay courtyard",
        "length": 362,
        "beats": [
            {"at": 0.0, "scale": "wide", "camera": "Locked-off tripod wide shot", "action": "Shen Gui studies the bronze seal in silence."},
            {"at": 3.5, "scale": "closeup", "camera": "50mm static closeup", "speaker": "shen", "line": "新印换了。你这泥，哪来的？", "tone": "low, deliberate pause"},
        ],
    })
    assert "2.0-2.5" in prompt
    assert "Silent visual breathing beat with zero spoken dialogue" in prompt
    assert "never rushed" in prompt.lower()


def test_writers_room_cinema_pacing_budget_and_audit() -> None:
    # 1) 围读审计：超过 44 字或单场 >=4 句连续开口应触发告警
    dense_draft = {
        "scenes": [{
            "scene_idx": 1,
            "beats": [
                {"speaker": "沈归", "line": "都尉府上月就换了新印你这旧泥哪来的"},
                {"speaker": "冯彪", "line": "放屁老子半粒没见你休要血口喷人"},
                {"speaker": "钱仓曹", "line": "墨是新改的昨晚只有你的人进过库"},
                {"speaker": "苏合", "line": "石漆里混着松脂正是车轴膏"},
            ],
        }],
    }
    issues = wr.audit_actor_table_read(dense_draft, story_ledger={})
    assert any(it.get("category") == "pacing_density" for it in issues), issues

    # 2) 精简电影节奏（32 字 / 3 句 + 1 默拍）应干净通过围读节奏审计
    airy_draft = {
        "scenes": [{
            "scene_idx": 1,
            "beats": [
                {"speaker": "", "line": ""},
                {"speaker": "沈归", "line": "新印上月换了。你这旧泥，哪来的？"},
                {"speaker": "冯彪", "line": "别血口喷人！"},
                {"speaker": "苏合", "line": "油里混着松脂——车轴膏。"},
            ],
        }],
    }
    airy_issues = wr.audit_actor_table_read(airy_draft, story_ledger={})
    assert not any(it.get("category") == "pacing_density" for it in airy_issues), airy_issues

    # 3) 架构师与对白医生提示词均已切换到 24~48 字/场（2~3 拍/场）、12~24 字完整自然人话标准
    arch_p = wr._build_architect_prompt(topic="测试", title="测试集", genre="古装悬疑", num_scenes=5, characters=[], story_ledger={}, continuity_summary="", episode_num=1)
    dlg_p = wr._build_dialogue_prompt(architect_plan={"scenes": []}, characters=[], story_ledger={})
    assert "24~48 字" in arch_p
    assert "24~48 字" in dlg_p and "12~24 字" in dlg_p


def test_lorebook_export_applies_pacing_rebalance() -> None:
    code, _ = lorebook.export_h3_production_script(
        {
            "episode_title": "松脂暗印",
            "overall_score": 90,
            "director_spec": {
                "style": "Cinema realism",
                "h3_scenes": [{
                    "idx": 1,
                    "length": 311,
                    "location": "Granary courtyard",
                    "cast": ["沈归", "冯彪"],
                    "beats": [
                        {"at": 0.0, "speaker": "沈归", "scale": "medium", "camera": "Static shot", "action": "Looks down", "line": "新印上月换了。"},
                        {"at": 3.0, "speaker": "", "scale": "closeup", "camera": "Rack focus", "action": "Tight silence"},
                        {"at": 5.0, "speaker": "冯彪", "scale": "closeup", "camera": "Static closeup", "action": "Stares hard", "line": "你敢污蔑军功？"},
                        {"at": 10.5, "speaker": "沈归", "scale": "closeup", "camera": "Static closeup", "action": "Raises tally", "line": "那这半块玄鸟铜牌，是谁掉进粮窖里的？"},
                    ],
                }],
            },
        },
        project_slug="xuanquan_zhi",
        project_name="悬泉置",
        episode_num=99,
        characters=[{"name": "沈归"}, {"name": "冯彪"}],
    )
    tree = ast.parse(code)
    raw = None
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            tgt = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if getattr(tgt, "id", "") == "_RAW_SHOTS":
                raw = ast.literal_eval(node.value)
    assert raw and len(raw) == 2, f"15秒内放不下完整对白和停顿，应按原拍拆段，实际: {raw}"
    assert all(124 <= s["length"] <= 362 and (s["length"] - 5) % 17 == 0 for s in raw)
    assert [b["source_beat_idx"] for s in raw for b in s["beats"]] == [1, 2, 3, 4]
    pacing = cine.audit_dialogue_pacing(raw)
    assert pacing["max_beat_cps"] <= 2.4, pacing


if __name__ == "__main__":
    test_audit_and_rebalance_scene_pacing()
    test_unhurried_vocal_direction_and_silent_beat_prompt()
    test_writers_room_cinema_pacing_budget_and_audit()
    test_lorebook_export_applies_pacing_rebalance()
    print("[PASS] v5.7.0 cinema dialogue pacing & breath cadence tests passed!")
