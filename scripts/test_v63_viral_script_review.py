#!/usr/bin/env python3
"""v6.3 剧本审定「爆款情绪」维度（viral）回归测试。

覆盖：开场 3 秒钩子与信息点、6 秒内诉求、15 秒切片情绪曲线平段、30 秒内首个反转、结尾 5 秒钩子、
五类爽点密度与打脸围观者反应链、伪爽点、隔夜仇毒点、感叹号滥用、单句过长、术语堆叠、对白占比、
题材一类审核风险/真实人物/名著魔改；LLM rubric 合并；编剧室台词改写与爽点节拍约束；
以及《热搜撤不掉的十五分钟》第 1 集作为回归样例（旧口径 89 分放行，新口径必须降分并出 warn）。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import script_review as sr  # noqa: E402
from filmkit import writers_room as wr  # noqa: E402

# 《热搜撤不掉的十五分钟》第 1 集分镜（取自 render_hotsearch_15m_ep01_h3.py 的 SHOTS，镜长 = 帧数/24）。
HOTSEARCH_EP01 = [
    (3.04, [], "shock", "", "A sharply cuffed male sleeve sweeps the crystal champagne glass off balance, splashing liquid over a red-sealed folder"),
    (5.88, ["周明远", "林知夏"], "tension", "开盘只剩十五分钟！签了五百万背锅函立刻滚蛋！", "Zhou leans across the table tapping the blank white folder and barks his ultimatum"),
    (3.04, ["林知夏"], "calm", "", "Lin blots her wrist with a white tissue and raises a calm gaze"),
    (5.17, ["林知夏"], "calm", "新品昨晚才上，凌晨三点哪来五万过敏客？", "Lin slides the liability notice back and questions the impossible timeline"),
    (5.17, ["周明远"], "tension", "三百万撤热搜我都批了，你不背锅谁背？", "Zhou adjusts his glasses and tightens the vice"),
    (5.17, ["陆沉"], "tension", "明远，配方全检零致敏！撤热搜等于认造假！", "Lu rushes in clutching the safety testing binder"),
    (5.88, ["周明远", "陆沉"], "tension", "再跌就触发对赌！要么她背锅，要么交出研发权！", "Zhou faces Lu across his shoulder delivering the cold ultimatum"),
    (3.04, [], "reveal", "", "A fingertip taps the dark tablet screen revealing a traffic spike chart"),
    (5.88, ["林知夏"], "reveal", "三点零一分八百号齐发，分明是卡开盘做空！", "Lin leans forward with steel-calm precision"),
    (5.88, ["林知夏"], "climax", "你批的三百万绕了三道手，全进了水军结算卡！", "Lin drops the financial trail without giving Zhou room to breathe"),
    (3.04, ["周明远"], "shock", "", "Caught red-handed, Zhou freezes with clenched jaw"),
    (5.17, ["江屿"], "reveal", "周副总，你越权转走的三百万，我已冻结回执。", "Jiang stands beside the frosted-glass door speaking evenly"),
    (5.17, ["周明远"], "tension", "联手抗命！市值蒸发十亿，董事会饶不了你们！", "Forcing back panic, Zhou pivots with a furious corporate threat"),
    (5.17, ["陆沉"], "resolve", "林总监我信你！留样在楼下，你说怎么打！", "Lu stands solidly behind Lin pledging the lab"),
    (3.04, [], "suspense", "", "Crimson tail-lights pulse across the damp garage floor"),
    (5.17, ["周明远"], "suspense", "她查到流水了！马上加倍放空，掐断直播专线！", "Zhou hisses sabotage orders into his burner phone"),
    (5.17, ["林知夏", "江屿"], "resolve", "陆沉拿门店盲买样品！热搜不撤，马上开播！", "Lin mounts her smartphone onto the desk stand"),
    (5.88, ["林知夏"], "climax", "离敲钟还有十二分钟，今天我送你上热搜第一！", "Lin lifts her chin against the city skyline"),
]

# 爆款口径的玄幻正例：60 秒 12 镜，压→反压→爽→钩子完整、四层围观链、四类爽点、结尾悬念。
GOOD_XUANHUAN = [
    (["林渊", "赵家少主"], "conflict", "跪下，还是断你一条腿？", "赵家少主当众踩住林渊的手羞辱他"),
    (["赵家少主", "围观弟子"], "tension", "废物也配进宗门？", "围观弟子哄笑，赵家少主居高临下"),
    (["林渊"], "tension", "三息之内，你会求我。", "林渊缓缓抬头，指节沾着泥"),
    (["林渊", "赵家少主"], "twist", "你竟然觉醒了灵根？", "林渊掌心浮现金光法阵，碎石悬空"),
    (["林渊", "赵家少主"], "climax", "跪。", "林渊一掌震飞赵家少主，撞断石柱"),
    (["围观弟子"], "shock", "不可能！", "围观弟子目瞪口呆，有人后退半步"),
    (["赵家少主"], "fear", "林师兄，我错了……", "赵家少主腿软跪地，浑身发抖"),
    (["围观弟子"], "awe", "恭迎林师兄！", "众弟子齐齐行礼"),
    (["长老", "林渊"], "tension", "你的灵根，是谁给的？", "长老拦在山门前，袖中藏刀"),
    (["林渊", "长老"], "reveal", "原来，杀我爹娘的是你。", "林渊盯住长老袖口的旧血迹"),
    (["师妹", "林渊"], "heal", "别怕，我在。", "师妹握住林渊发抖的手"),
    (["长老"], "cliffhanger", "今夜子时，宗主要见你。", "长老转身，门外雷光照亮半张脸"),
]


def _hotsearch_shots() -> list[dict]:
    return [
        {"idx": i, "duration": d, "cast": c, "emotion": e, "dialogue": line, "prompt": p}
        for i, (d, c, e, line, p) in enumerate(HOTSEARCH_EP01, 1)
    ]


def _good_shots() -> list[dict]:
    return [
        {"idx": i, "duration": 5.0, "cast": c, "emotion": e, "dialogue": line, "prompt": p}
        for i, (c, e, line, p) in enumerate(GOOD_XUANHUAN, 1)
    ]


def _viral_titles(rep: dict, severity: str | None = None) -> list[str]:
    return [
        f["title"] for f in rep["findings"]
        if f["category"] == "viral" and (severity is None or f["severity"] == severity)
    ]


def _shot(dur: float, emotion: str = "", line: str = "", cast: list[str] | None = None, prompt: str = "两人对峙", **kw) -> dict:
    return {"duration": dur, "emotion": emotion, "dialogue": line, "cast": ["甲", "乙"] if cast is None else cast, "prompt": prompt, **kw}


# ---------------------------------------------------------------------------
# 回归样例：热搜第 1 集
# ---------------------------------------------------------------------------
def test_hotsearch_ep01_regression_drops_and_warns() -> None:
    rep = sr.audit_script_deterministic({"title": "热搜撤不掉的十五分钟 第1集", "story_text": "港股开盘前高管甩背锅函"}, _hotsearch_shots())
    warns = _viral_titles(rep, "warn")
    assert any("开场 3 秒钩子偏弱" in t for t in warns), warns
    assert any("感叹号滥用" in t for t in warns), warns
    assert any("术语/数字堆叠" in t for t in warns), warns
    assert rep["scores"]["viral"] < 50
    legacy = sr.weighted_overall_score({k: v for k, v in rep["scores"].items() if k != "viral"})
    assert rep["overall_score"] <= legacy - 8, (rep["overall_score"], legacy)
    assert rep["verdict"] != "pass"
    vm = rep["metrics"]["viral"]
    assert vm["exclaim_line_ratio"] >= 0.75 and vm["jargon_stacked_lines"] >= 6
    assert vm["genre_guess"] == "urban_corporate" and vm["compliance_risks"] == {}


def test_hotsearch_ep01_real_render_script_if_present() -> None:
    script = ROOT / "scripts" / "productions" / "render_hotsearch_15m_ep01_h3.py"
    if not script.is_file():
        pytest.skip("本机未放置热搜第 1 集制作脚本")
    from filmkit import production as prod

    spec, _ = prod.load_spec(script)
    with tempfile.TemporaryDirectory() as td:
        spec.film_dir = Path(td)
        rep = prod.review_script(spec, use_llm=False)
    assert rep["overall_score"] < 85 and rep["verdict"] != "pass"
    warns = _viral_titles(rep, "warn")
    assert any("开场 3 秒钩子偏弱" in t for t in warns)
    assert any("感叹号滥用" in t for t in warns)
    assert any("术语/数字堆叠" in t for t in warns)


def test_good_xuanhuan_sample_passes_viral() -> None:
    rep = sr.audit_script_deterministic({"title": "灵根", "story_text": "宗门废柴觉醒灵根反杀"}, _good_shots())
    assert _viral_titles(rep, "warn") == [] and _viral_titles(rep, "error") == []
    assert rep["scores"]["viral"] >= 85
    vm = rep["metrics"]["viral"]
    assert vm["open_info_points"] >= 3
    assert "冲突前置" in vm["hook_types"] and "悬念提问" in vm["hook_types"]
    assert vm["first_twist_sec"] == 15.0 and vm["end_hook"] is True
    assert vm["payoffs_per_min"] >= 3.0
    assert vm["payoff_counts"]["逆袭打脸"] == 1 and vm["payoff_counts"]["视觉奇观"] == 1
    assert vm["genre_guess"] == "xuanhuan"


# ---------------------------------------------------------------------------
# 逐维正反样例
# ---------------------------------------------------------------------------
def test_opening_hook_and_goal_window() -> None:
    weak = [_shot(3.0, "", "", cast=[], prompt="empty hallway, dust in light")] + [_shot(5.0, "tension", "我要回我的东西。") for _ in range(3)]
    rep = sr.audit_viral_hooks(weak)
    titles = [f["title"] for f in rep["findings"]]
    assert any("开场 3 秒钩子偏弱" in t for t in titles)
    assert any("前 3 秒新信息点不足" in t for t in titles)
    assert any("钩子四型" in t for t in titles)
    late = [_shot(7.0, "setup", "", cast=["甲"])] + [_shot(5.0, "tension", "还钱。")]
    assert any("6 秒内" in f["title"] for f in sr.audit_viral_hooks(late)["findings"])
    strong = sr.audit_viral_hooks(_good_shots())
    assert not any(("钩子" in f["title"] or "6 秒" in f["title"]) for f in strong["findings"])


def test_intensity_curve_flat_vs_varied() -> None:
    flat = [_shot(5.0, "tension", "你走不了。") for _ in range(18)]  # 90 秒 6 片全 3 分
    rep = sr.audit_viral_hooks(flat)
    assert rep["metrics"]["intensity_curve"] == [3] * 6 and rep["metrics"]["flat_pairs"] == 5
    assert any("情绪曲线平段过多" in f["title"] for f in rep["findings"])
    varied = sr.audit_viral_hooks(_good_shots())
    assert varied["metrics"]["flat_pairs"] < 3
    assert not any("平段" in f["title"] for f in varied["findings"])
    assert sr.shot_intensity({"emotion": "climax"}) == 5
    assert sr.shot_intensity({"emotion": "", "dialogue": "原来是你"}) == 4
    assert sr.shot_intensity({"emotion": "", "dialogue": "好", "prompt": "he grabs her wrist"}) == 3


def test_first_twist_timing() -> None:
    base = [_shot(5.0, "tension", "交出来。") for _ in range(8)]
    late = [dict(s) for s in base]
    late[7]["emotion"] = "twist"  # 35 秒才反转
    assert any("首个反转出现在 35s" in f["title"] for f in sr.audit_viral_hooks(late)["findings"])
    early = [dict(s) for s in base]
    early[3]["emotion"] = "reveal"
    assert sr.audit_viral_hooks(early)["metrics"]["first_twist_sec"] == 15.0
    assert not any("反转" in f["title"] for f in sr.audit_viral_hooks(early)["findings"])
    assert any("没有可识别的反转" in f["title"] for f in sr.audit_viral_hooks(base)["findings"])
    kw = [dict(s) for s in base]
    kw[2]["dialogue"] = "原来账本在你手里。"
    assert sr.audit_viral_hooks(kw)["metrics"]["first_twist_sec"] == 10.0


def test_end_hook_variants() -> None:
    head = [_shot(5.0, "tension", "你敢？")]
    none = head + [_shot(5.0, "calm", "", prompt="she walks away")]
    assert any(f["title"] == "结尾 5 秒没有追更钩子" and f["severity"] == "warn" for f in sr.audit_viral_hooks(none)["findings"])
    decl = head + [_shot(5.0, "climax", "我说到做到。")]
    assert any("宣言型收口" in f["title"] and f["severity"] == "info" for f in sr.audit_viral_hooks(decl)["findings"])
    cliff = head + [_shot(5.0, "cliffhanger", "门外站着的，是谁？")]
    rep = sr.audit_viral_hooks(cliff)
    assert rep["metrics"]["end_hook"] is True and not any("结尾" in f["title"] for f in rep["findings"])


def test_payoff_density_types_and_reaction_chain() -> None:
    kinds = ["face_slap", "identity_reversal", "truth_reveal", "warmth", "spectacle"]
    shots = []
    for k in kinds:
        shots.append(_shot(6.0, "tension", "你再说一遍。"))
        shots.append(_shot(6.0, "", "嗯。", payoff_type=k))
    rep = sr.audit_viral_hooks(shots)
    assert all(v == 1 for v in rep["metrics"]["payoff_counts"].values())
    assert rep["metrics"]["payoffs_per_min"] >= 3.0
    assert not any("爽点密度" in f["title"] or "爽点类型单一" in f["title"] for f in rep["findings"])
    dull = [_shot(5.0, "tension", "你再说一遍。") for _ in range(12)]
    dull_rep = sr.audit_viral_hooks(dull)
    assert any("爽点密度过低" in f["title"] for f in dull_rep["findings"])
    # 关键词分类
    assert sr.classify_payoff({"dialogue": "你到底是谁？"}) == "identity_reversal"
    assert sr.classify_payoff({"dialogue": "原来他才是少主。"}) == "identity_reversal"
    assert sr.classify_payoff({"dialogue": "少主到了。", "prompt": "赵家少主走进大殿"}) == ""
    assert sr.classify_payoff({"dialogue": "给我跪下道歉！"}) == "face_slap"
    assert sr.classify_payoff({"dialogue": "证据在这。"}) == "truth_reveal"
    assert sr.classify_payoff({"prompt": "天降雷劫，金光法阵铺满山门"}) == "spectacle"
    assert sr.classify_payoff({"dialogue": "别怕，我在。"}) == "warmth"
    assert sr.classify_payoff({"payoff_type": "逆袭打脸"}) == "face_slap"
    assert sr.classify_payoff({"dialogue": "今天天气不错。"}) == ""
    # climax + 对手震惊反应镜 → 打脸；只有单层反应 → 提示围观链单薄
    chain = [_shot(5.0, "tension", "你算什么？")] * 3 + [_shot(5.0, "climax", "现在呢？"), _shot(5.0, "shock", "", prompt="he freezes"), _shot(5.0, "calm", "走吧。")]
    rep2 = sr.audit_viral_hooks(chain)
    assert rep2["metrics"]["payoff_counts"]["逆袭打脸"] == 1
    assert any("围观者反应链" in f["title"] for f in rep2["findings"])
    good = sr.audit_viral_hooks(_good_shots())
    assert not any("围观者反应链" in f["title"] for f in good["findings"])
    fake = [_shot(5.0, "tension", "你算什么？"), _shot(5.0, "climax", "我说了算。"), _shot(5.0, "calm", "走吧。")]
    assert any("伪爽点" in f["title"] for f in sr.audit_viral_hooks(fake)["findings"])


def test_poison_grudge_late_vs_early() -> None:
    shots = [_shot(5.0, "tension", "你敢动她？") for _ in range(9)] + [_shot(5.0, "calm", "算了，放过你这一次。")]
    rep = sr.audit_viral_hooks(shots)
    assert any("隔夜仇毒点" in f["title"] and f["severity"] == "warn" for f in rep["findings"])
    early = [_shot(5.0, "tension", "我忍，先让他得意。")] + [_shot(5.0, "tension", "你敢动她？") for _ in range(9)]
    rep2 = sr.audit_viral_hooks(early)
    assert any("忍让台词" in f["title"] and f["severity"] == "info" for f in rep2["findings"])
    assert not any("隔夜仇毒点" in f["title"] for f in rep2["findings"])


def test_exclaim_long_sentence_jargon_dialogue_ratio() -> None:
    loud = [_shot(5.0, "tension", "你给我站住！") for _ in range(5)]
    assert any("感叹号滥用" in f["title"] for f in sr.audit_viral_hooks(loud)["findings"])
    calm = [_shot(5.0, "tension", "你给我站住。") for _ in range(4)] + [_shot(5.0, "climax", "跪下！")]
    assert not any("感叹号" in f["title"] for f in sr.audit_viral_hooks(calm)["findings"])

    long_lines = [_shot(6.0, "tension", "我早就知道你昨天晚上偷偷把那份合同藏进了书房最里面的抽屉") for _ in range(3)]
    assert any("单句过长" in f["title"] for f in sr.audit_viral_hooks(long_lines)["findings"])
    assert sr.split_spoken_sentences("站住。你敢走？") == ["站住", "你敢走"]

    n, terms = sr.count_jargon_terms("你批的三百万绕了三道手，全进了水军结算卡！")
    assert n >= 3 and "水军" in terms and "结算卡" in terms
    assert sr.count_jargon_terms("你今天别想走。")[0] == 0
    stacked = [_shot(5.0, "tension", "董事会要做空港股，市值蒸发十亿。") for _ in range(4)]
    assert any("术语/数字堆叠" in f["title"] for f in sr.audit_viral_hooks(stacked)["findings"])

    mute = [_shot(5.0, "tension", "", prompt="they stare") for _ in range(4)] + [_shot(5.0, "tension", "走。")]
    assert any("对白占比过低" in f["title"] for f in sr.audit_viral_hooks(mute)["findings"])
    assert not any("对白占比" in f["title"] for f in sr.audit_viral_hooks(_good_shots())["findings"])


def test_compliance_keywords_and_genre() -> None:
    police = [_shot(5.0, "tension", "警察马上到。"), _shot(5.0, "tension", "公安已经封了路。"), _shot(5.0, "reveal", "原来是你。")]
    rep = sr.audit_viral_hooks(police)
    assert any("主线涉及「公安」" in f["title"] and f["severity"] == "warn" for f in rep["findings"])
    assert "公安" in rep["metrics"]["compliance_risks"]
    once = [_shot(5.0, "tension", "法院的传票都不怕？"), _shot(5.0, "reveal", "原来是你。")]
    rep_once = sr.audit_viral_hooks(once)
    assert any("出现「司法」相关词" in f["title"] and f["severity"] == "info" for f in rep_once["findings"])
    story = sr.audit_viral_hooks(once[:1], story_text="一名特种兵卷入战区国防机密争夺")
    assert any("主线涉及「军事」" in f["title"] for f in story["findings"])
    figure = sr.audit_viral_hooks([_shot(5.0, "tension", "李世民要见你。")])
    assert any("真实历史/公众人物" in f["title"] for f in figure["findings"])
    classic = sr.audit_viral_hooks([_shot(5.0, "tension", "孙悟空偷了我的丹。")])
    assert any("魔改名著" in f["title"] for f in classic["findings"])
    clean = sr.audit_viral_hooks(_good_shots())
    assert clean["metrics"]["compliance_risks"] == {}
    assert sr.audit_viral_hooks([_shot(5.0, "tension", "王爷要退婚，嫡女不嫁世子。")])["metrics"]["genre_guess"] == "history_intrigue"


def test_llm_rubric_merge_and_weighting() -> None:
    seen: dict[str, str] = {}

    def fake_llm(prompt: str, _settings: dict) -> str:
        seen["prompt"] = prompt
        return json.dumps({
            "scores": {"narrative": 70, "dialogue": 60, "continuity": 90, "causality": 80, "viral": 40},
            "summary": "台词像报信息，开场没有人物冲突。",
            "viral_detail": {"hook_type": "无", "compliance_class": "三类", "golden_lines": []},
            "findings": [{"severity": "warn", "category": "viral", "shot_idx": 2, "title": "台词替叙述者报信息",
                          "detail": "术语和金额连发。", "suggestion": "改成角色立场对戏。"}],
        }, ensure_ascii=False)

    base = sr.audit_script_deterministic({"title": "热搜1"}, _hotsearch_shots())
    rep = sr.audit_script_smart({"title": "热搜1"}, _hotsearch_shots(), use_llm=True, llm_caller=fake_llm)
    assert "爆款情绪" in seen["prompt"] and "钩子四型" in seen["prompt"] and "隔夜仇" in seen["prompt"]
    assert '"viral": 70' in seen["prompt"] and "规则层已算出的爆款指标" in seen["prompt"]
    assert rep["method"] == "llm+rules"
    assert rep["scores"]["viral"] == round(base["scores"]["viral"] * 0.4 + 40 * 0.6)
    assert any(f["category"] == "viral" and f["source"] == "llm" for f in rep["findings"])
    assert rep["metrics"]["viral"]["llm"]["compliance_class"] == "三类"
    assert rep["metrics"]["viral"]["intensity_curve"] == base["metrics"]["viral"]["intensity_curve"]
    assert rep["overall_score"] == sr.weighted_overall_score(rep["scores"])
    # 旧报告（无 viral）保持五维权重
    legacy = {"narrative": 80, "dialogue": 80, "continuity": 80, "causality": 80, "cinematography": 80}
    assert sr.weighted_overall_score(legacy) == 80
    assert sr.weighted_overall_score({**legacy, "viral": 30}) == round(80 * 0.78 + 30 * 0.22)


def test_offline_revise_trims_exclamations() -> None:
    shots = [{"id": "a", "duration": 5.0, "dialogue": "开盘只剩十五分钟！签了背锅函立刻滚蛋！", "subtitle": "开盘只剩十五分钟！签了背锅函立刻滚蛋！", "prompt": "x"}]
    res = sr.revise_script_with_feedback({"story_text": ""}, shots, use_llm=False)
    line = res["shots"][0]["dialogue"]
    assert line == "开盘只剩十五分钟，签了背锅函立刻滚蛋！"
    assert res["shots"][0]["subtitle"] == line


# ---------------------------------------------------------------------------
# 编剧室：角色立场对戏、压→反压→爽→钩子、四层反应链、毒点与台词约束
# ---------------------------------------------------------------------------
def test_writers_room_viral_dialogue_block_and_prompts() -> None:
    block = wr.format_viral_dialogue_block("古装玄幻爽剧", stage="dialogue")
    for kw in ("角色立场对戏改写", "压→反压→爽→钩子", "嘲讽→震惊→恐惧/懊悔→崇拜", "隔夜仇", "伪爽点", "≤16 字", "1 个专业术语", "一类"):
        assert kw in block, kw
    soft = wr.format_viral_dialogue_block("温馨治愈家庭生活", stage="dialogue")
    assert "铺垫→小阻碍→暖点/笑点→余韵钩子" in soft and "嘲讽→震惊" not in soft
    assert "角色立场对戏改写" not in wr.format_viral_dialogue_block("古装", stage="architect")
    assert "角色立场对戏改写" in wr.format_viral_dialogue_block("古装", stage="humanizer")

    plan = {"episode_title": "灵根", "scenes": [{"scene_idx": 1, "location": "山门", "cast": ["林渊"]}]}
    dlg = wr._build_dialogue_prompt(architect_plan=plan, characters=[], story_ledger={}, genre="古装玄幻")
    assert "压→反压→爽→钩子" in dlg and "嘲讽→震惊→恐惧/懊悔→崇拜" in dlg
    arch = wr._build_architect_prompt(
        topic="废柴觉醒", title="灵根", genre="古装玄幻", num_scenes=4, characters=[],
        story_ledger={}, continuity_summary="", episode_num=1,
    )
    assert "爆款情绪结构硬约束" in arch and "30 秒内第一个小反转" in arch
    hum = wr._build_humanizer_prompt(draft=plan, characters=[], ai_flavor_report={}, genre="古装玄幻")
    assert "爆款台词打磨硬约束" in hum and "禁止替叙述者或观众报信息" in hum
    crit = wr._build_critic_prompt(draft=plan, characters=[], story_ledger={}, det_audit={}, target_score=85, genre="古装玄幻")
    assert "爆款情绪加审清单" in crit and "隔夜仇" in crit
