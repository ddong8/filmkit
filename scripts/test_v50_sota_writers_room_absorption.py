"""FilmKit v5.0 多智能体编剧室 SOTA 五大支柱吸收全量离线回归测试。

验证：
1) Beyond Direct Generation / DSR (arXiv:2510.23163)：零 JSON 自由文学起稿 -> 结构化双层剧本解耦 + 异常降级；
2) huoren-write / humanize-writing：破折号腔 / 工整排比 / AI 模板书面语确定性硬检 + 活人感精修关 + 确定性安全回滚；
3) OpenDFM/ibsen + Magnet：多角色隔离分身飙戏（严格验证 Actor A 看不见 Actor B 私密动机与情报）+ 导演中途物理转折注入；
4) DraMaze + StoryGraph：实体状态图谱（已死角色复生/已毁道具完好复现穿帮雷达，支持回忆场景豁免）、未来伏笔倒推树提前催种、反转套路冷却记忆；
5) 多模型文学路由与演播台设置闭环：全部 4 个文学创作阶段（ibsen_roleplay/prose_draft/dialogue/humanize）统一路由到独立中文文学模型，结构/审稿/导演留守主模型，StudioStore/Schema 完整持久化。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import writers_room as wr
from filmkit.serve.studio_schemas import SettingsPatchReq
from filmkit.serve.studio_store import DEFAULT_SETTINGS, StudioStore


SAMPLE_CHARS = [
    {
        "name": "沈砚",
        "role": "边驿书佐",
        "look": "清瘦冷峻、青褐麻衣",
        "voice_card": {
            "secret_motive": "暗中查明三年前父亲惨死于官粮黑账的幕后主使",
            "speech_syntax": "冷峻短句、借物证反问、不废话",
            "deflection_tactic": "把话题拽回账册数字与物理破绽",
            "forbidden_words": ["竟然如此", "从长计议"],
            "anchor_lines": ["干草烧不出黑蓝油灰。", "签押之前，先看泥封。"],
        },
    },
    {
        "name": "康阿史那",
        "role": "西域商队头领",
        "look": "鹰鼻络腮胡、皮裘佩刀",
        "voice_card": {
            "secret_motive": "藏匿装有私盐与密信的夹层驼箱，天亮前必须过关",
            "speech_syntax": "笑里藏刀、半截话试探、反手压价",
            "deflection_tactic": "拿通关文书和胡商规矩压人",
            "forbidden_words": ["显而易见"],
            "anchor_lines": ["驿丞好眼力，可惜看错了箱子。", "天亮之前，这笔账算得清吗？"],
        },
    },
]


def _make_clean_draft(em_dash_heavy: bool = False, dead_char_leak: bool = False) -> dict:
    if em_dash_heavy:
        l1 = "你别装了——这封泥根本不是官印——不是你干的，而是谁干的？"
        l2 = "我理解你的焦虑——不仅账本有问题，而且这就是多管闲事的代价！"
        tell1 = "一字一顿地逼近半步，嘴角微微上扬，空气仿佛凝固。"
        tell2 = "深吸一口气，眼神锐利如刀，眼底闪过一丝寒意。"
    else:
        l1 = "官印左角缺口，你昨晚碰过蜡封。"
        l2 = "驿丞好眼力，可惜这箱子里装的是干姜。"
        tell1 = "书刀尖挑起蜡封残渣，递到油灯下照了半寸。"
        tell2 = "拇指缓缓摩挲刀柄铜环，眼皮抬都没抬。"

    scenes = [
        {
            "scene_idx": 1,
            "location": "悬泉置驿仓油灯下",
            "cast": ["沈砚", "康阿史那"] + (["赵老七"] if dead_char_leak else []),
            "emotion": "confrontation",
            "conflict": "沈砚当众拆穿驼箱蜡封被动过手脚",
            "twist": "油灯晃动，箱底渗出黑蓝油渍",
            "spatial_state": {
                "沈砚": {"start": "驿仓木案旁", "end": "驼箱前一步", "transition_reason": ""},
                "康阿史那": {"start": "驼箱右侧", "end": "驼箱右侧按刀", "transition_reason": ""},
            },
            "sound_cue": "dry wind rattling wooden latch, oil lamp crackle",
            "beats": [
                {
                    "at": 0.0,
                    "speaker": "沈砚",
                    "objective": "逼康阿史那当场开箱露馅",
                    "subtext": "我已摸清你夹层藏了军油",
                    "physical_tell": tell1,
                    "line": l1,
                    "tone": "压低气声冷笑半拍，尾字骤然落重",
                    "eyeline_hint": "to_camera",
                },
                {
                    "at": 5.5,
                    "speaker": "康阿史那",
                    "objective": "把水搅浑逼沈砚退让",
                    "subtext": "你手里没实证不敢动我的货",
                    "physical_tell": tell2,
                    "line": l2,
                    "tone": "先拖长笑腔再骤然收冷，咬字沉稳",
                    "eyeline_hint": "to_camera",
                },
            ],
        },
        {
            "scene_idx": 2,
            "location": "悬泉置驿仓油灯下",
            "cast": ["沈砚", "康阿史那"],
            "emotion": "climax",
            "conflict": "沈砚当场点火试油，箱底夹层曝光",
            "twist": "暗格滚出带宫印的半枚虎符",
            "spatial_state": {
                "沈砚": {"start": "驼箱前一步", "end": "蹲身拾起虎符", "transition_reason": ""},
                "康阿史那": {"start": "驼箱右侧按刀", "end": "拔刀出鞘半寸", "transition_reason": ""},
            },
            "sound_cue": "blade scraping scabbard, metallic clink on stone",
            "beats": [
                {
                    "at": 0.0,
                    "speaker": "赵老七" if dead_char_leak else "沈砚",
                    "objective": "用实物铁证锁死对方退路",
                    "subtext": "私藏军符已是死罪",
                    "physical_tell": "夹起沾灰碎布凑近灯芯，蓝火腾地窜起半尺。",
                    "line": "干姜点得着蓝火？再编一句听听。" if not dead_char_leak else "我赵老七亲手把完好虎符递给你。",
                    "tone": "短促喘息后冷然反问，节奏突然加快",
                    "eyeline_hint": "to_camera",
                },
                {
                    "at": 6.0,
                    "speaker": "康阿史那",
                    "objective": "震慑沈砚封口保命",
                    "subtext": "这半枚符你拿不稳",
                    "physical_tell": "铁鞘重重磕在箱沿，目光直锁沈砚咽喉。",
                    "line": "看清这半枚铜符，你兜得住吗？",
                    "tone": "嗓音低沉沙哑，尾音逼近压迫",
                    "eyeline_hint": "to_camera",
                },
            ],
        },
    ]
    return {
        "episode_title": "蜡封惊变",
        "logline": "沈砚深夜验驼箱蜡封破绽，逼出康阿史那夹层军符反制",
        "hook_3s": "书刀尖挑开驼箱蜡封，黑蓝油灰当众滴落灯芯爆出蓝火",
        "cliffhanger": "暗格滚出带宫印的半枚虎符，康阿史那拔刀半寸直指咽喉",
        "scenes": scenes,
        "ledger_updates": {
            "open_hooks": [{"id": "H_NEW1", "setup": "半枚带宫印的铜虎符另一半下落不明", "urgency": "high"}],
            "entity_graph": {
                "characters": {"康阿史那": {"status": "alive", "location": "悬泉置驿仓", "condition": "持刀对峙"}},
                "props": {"半枚虎符": {"holder": "沈砚", "status": "intact", "location": "驿仓地面"}},
            },
        },
    }


def test_pillar1_dsr_prose_decoupling_and_fallback() -> None:
    arch_plan = {
        "episode_title": "蜡封惊变",
        "logline": "验箱逼出军符",
        "hook_3s": "蜡封滴蓝油",
        "cliffhanger": "半枚虎符落地",
        "scenes": _make_clean_draft()["scenes"],
    }
    ibsen_mock = {
        "scene_idx": 2,
        "formatted_transcript": "- 轮1 沈砚 [暗想:试探他底线] (动作:挑蜡封): 「干姜点得着蓝火？」",
    }
    prose_prompt = wr._build_dsr_prose_prompt(
        architect_plan=arch_plan,
        characters=SAMPLE_CHARS,
        story_ledger={},
        genre="古装悬疑",
        episode_num=3,
        ibsen_result=ibsen_mock,
    )
    assert "严禁输出任何 JSON" in prose_prompt
    assert "干姜点得着蓝火" in prose_prompt

    seen_stages: list[str] = []
    seen_dialogue_prompt: list[str] = []

    def mock_caller(stage: str, prompt: str, cfg: dict) -> str:
        seen_stages.append(stage)
        if stage == "prose_draft":
            return "【第1场】油灯昏黄，沈砚用青铜书刀尖轻轻挑起蜡封残渣，连眼皮都没抬：「官印左角缺口，你昨晚碰过蜡封。」\n【第2场】蓝火骤起，半枚虎符滚落青砖。"
        if stage == "dialogue":
            seen_dialogue_prompt.append(prompt)
            return json.dumps(_make_clean_draft(), ensure_ascii=False)
        if stage == "architect":
            return json.dumps(arch_plan, ensure_ascii=False)
        if stage == "critic":
            return json.dumps({
                "scores": {"hook": 90, "pacing_density": 88, "character_voice": 90, "subtext": 89, "causality": 90, "continuity_payoff": 88},
                "verdict": "pass", "summary": "节奏锋利", "findings": [],
            }, ensure_ascii=False)
        return json.dumps({"style": "cinema", "shots": [{"duration": 3.0, "prompt": "test", "dialogue": "沈砚：官印左角缺口。"}]}, ensure_ascii=False)

    res = wr.run_writers_room(
        "沈砚验箱逼出虎符",
        title="蜡封惊变",
        episode_num=3,
        num_scenes=2,
        pitch_count=1,
        characters=SAMPLE_CHARS,
        enable_dsr_prose=True,
        enable_ibsen_roleplay=False,
        enable_humanizer=False,
        enable_blind_attribution=False,
        max_rounds=1,
        llm_caller=mock_caller,
    )
    assert "prose_draft" in seen_stages
    assert seen_stages.index("prose_draft") < seen_stages.index("dialogue")
    assert "油灯昏黄，沈砚用青铜书刀尖轻轻挑起蜡封残渣" in res["dsr_prose"]
    assert seen_dialogue_prompt and "DSR 自由文学剧本母稿" in seen_dialogue_prompt[0]
    assert "油灯昏黄" in seen_dialogue_prompt[0]

    # 测试 prose_draft 异常时自动优雅降级而不崩整条链路
    def failing_prose_caller(stage: str, prompt: str, cfg: dict) -> str:
        if stage == "prose_draft":
            raise RuntimeError("transient prose timeout")
        return mock_caller(stage, prompt, cfg)

    res_fb = wr.run_writers_room(
        "沈砚验箱逼出虎符",
        title="蜡封惊变",
        num_scenes=2,
        pitch_count=1,
        characters=SAMPLE_CHARS,
        enable_dsr_prose=True,
        enable_ibsen_roleplay=False,
        enable_humanizer=False,
        enable_blind_attribution=False,
        max_rounds=1,
        llm_caller=failing_prose_caller,
    )
    assert res_fb["dsr_prose"] == ""
    assert res_fb["overall_score"] >= 80


def test_pillar2_huoren_write_ai_flavor_audit_and_humanizer_rollback() -> None:
    dirty = _make_clean_draft(em_dash_heavy=True)
    clean = _make_clean_draft(em_dash_heavy=False)

    af_dirty = wr.audit_chinese_ai_flavor(dirty)
    assert not af_dirty["passed"]
    assert af_dirty["em_dash_ratio"] >= 0.45
    assert af_dirty["parallel_hits"] >= 2
    assert af_dirty["flavor_hits"] >= 3

    af_clean = wr.audit_chinese_ai_flavor(clean)
    assert af_clean["passed"]
    assert af_clean["em_dash_ratio"] == 0.0
    assert af_clean["parallel_hits"] == 0
    assert af_clean["flavor_hits"] == 0

    # 1) 正常去 AI 味精修生效 + 自动保底保留 spatial_state 与 ledger_updates
    clean_stripped = json.loads(json.dumps(clean, ensure_ascii=False))
    clean_stripped.pop("ledger_updates", None)
    clean_stripped["scenes"][0].pop("spatial_state", None)

    def good_hum_caller(stage: str, prompt: str, cfg: dict) -> str:
        assert stage == "humanize"
        assert "破折号" in prompt
        return json.dumps(clean_stripped, ensure_ascii=False)

    out_ok, meta_ok = wr._run_humanizer_pass(
        dirty,
        characters=SAMPLE_CHARS,
        story_ledger={},
        genre="古装悬疑",
        settings={},
        llm_caller=good_hum_caller,
        log=lambda _m: None,
    )
    assert meta_ok["applied"] is True
    assert meta_ok["after_em_dash_ratio"] < meta_ok["before_em_dash_ratio"]
    assert meta_ok["after_flavor_hits"] < meta_ok["before_flavor_hits"]
    assert out_ok.get("ledger_updates") == dirty["ledger_updates"]
    assert out_ok["scenes"][0].get("spatial_state") == dirty["scenes"][0]["spatial_state"]

    # 2) 精修误删场次 -> 必须触发安全回滚保留原稿
    broken_scenes = json.loads(json.dumps(clean, ensure_ascii=False))
    broken_scenes["scenes"] = broken_scenes["scenes"][:1]

    out_rb1, meta_rb1 = wr._run_humanizer_pass(
        dirty,
        characters=SAMPLE_CHARS,
        story_ledger={},
        genre="古装悬疑",
        settings={},
        llm_caller=lambda st, pr, cf: json.dumps(broken_scenes, ensure_ascii=False),
        log=lambda _m: None,
    )
    assert meta_rb1["applied"] is False
    assert "scene_structure_mismatch" in meta_rb1["rollback_reason"]
    assert out_rb1 == dirty

    # 3) 精修引入死人复活硬错 -> 必须触发安全回滚
    ledger_dead = {"entity_graph": {"characters": {"赵老七": {"status": "dead", "location": "乱葬岗", "condition": "已被灭口"}}}}
    bad_dead = _make_clean_draft(em_dash_heavy=False, dead_char_leak=True)
    out_rb2, meta_rb2 = wr._run_humanizer_pass(
        dirty,
        characters=SAMPLE_CHARS,
        story_ledger=ledger_dead,
        genre="古装悬疑",
        settings={},
        llm_caller=lambda st, pr, cf: json.dumps(bad_dead, ensure_ascii=False),
        log=lambda _m: None,
    )
    assert meta_rb2["applied"] is False
    assert "introduced_errors" in meta_rb2["rollback_reason"]
    assert out_rb2 == dirty


def test_pillar3_ibsen_strict_information_isolation_and_director_twist() -> None:
    arch_plan = _make_clean_draft()
    ledger = {
        "knowledge_gaps": {
            "沈砚": {
                "knows": ["官粮黑账密码本藏在祠堂牌位后"],
                "blind_to": ["康阿史那驼箱夹层有西域密信"],
            },
            "康阿史那": {
                "knows": ["军中接应人亥时三刻在北门举蓝灯"],
                "blind_to": ["沈砚父亲死于三年前官粮案"],
            },
        }
    }
    captured_prompts: list[tuple[str, str]] = []

    def ibsen_caller(stage: str, prompt: str, cfg: dict) -> str:
        assert stage == "ibsen_roleplay"
        actor = "沈砚" if "剧中人物「沈砚」" in prompt else "康阿史那"
        captured_prompts.append((actor, prompt))
        if actor == "沈砚":
            return json.dumps({
                "inner_thought": "先试他敢不敢开箱",
                "action": "刀背轻敲木箱铜锁",
                "line": "这锁头换过新铜钉，谁动的手？",
            }, ensure_ascii=False)
        return json.dumps({
            "inner_thought": "稳住不能露怯",
            "action": "抬手拨开灯罩阴影",
            "line": "风沙吹坏的锁，驿丞连这都要管？",
        }, ensure_ascii=False)

    res = wr.run_ibsen_scene_improvisation(
        arch_plan,
        characters=SAMPLE_CHARS,
        story_ledger=ledger,
        llm_caller=ibsen_caller,
        max_turns=4,
    )
    assert not res["skipped"]
    assert res["scene_idx"] == 2  # 自动挑中 climax 最高张力场
    assert len(res["turns"]) == 4
    assert [p[0] for p in captured_prompts] == ["沈砚", "康阿史那", "沈砚", "康阿史那"]

    # 严格验证视角信息隔离：沈砚看不到康阿史那的秘密动机与私有情报，反之亦然！
    shen_prompt = captured_prompts[0][1]
    assert "三年前父亲惨死于官粮黑账" in shen_prompt
    assert "官粮黑账密码本藏在祠堂牌位后" in shen_prompt
    assert "装有私盐与密信的夹层驼箱" not in shen_prompt
    assert "北门举蓝灯" not in shen_prompt

    kang_prompt = captured_prompts[1][1]
    assert "装有私盐与密信的夹层驼箱" in kang_prompt
    assert "北门举蓝灯" in kang_prompt
    assert "三年前父亲惨死于官粮黑账" not in kang_prompt
    assert "官粮黑账密码本藏在祠堂牌位后" not in kang_prompt
    assert "这锁头换过新铜钉" in kang_prompt  # 能看见对手刚刚说出口的公开台词

    # 验证第 3 轮（mid_turn）导演临场注入物理转折
    assert "导演临场突发事件注入" in captured_prompts[2][1]
    assert "半枚虎符" in captured_prompts[2][1]


def test_pillar4_storygraph_plot_hole_radar_and_dramaze_payoff_tree() -> None:
    base = wr.normalize_story_ledger({
        "entity_graph": {
            "characters": {
                "赵老七": {"status": "dead", "location": "枯井", "condition": "第2集已被灭口"},
                "沈砚": {"status": "alive", "location": "悬泉置", "condition": "左肩轻伤"},
            },
            "props": {
                "密账木简": {"holder": "沈砚", "status": "destroyed", "location": "已烧成灰"},
            },
        },
        "future_payoff_tree": [
            {
                "id": "FP01",
                "target_ep": 8,
                "must_plant_by_ep": 5,
                "required_clue": "康阿史那左手虎口有军匠烙印",
                "payoff": "第8集公堂验疤指认其真实身份",
                "planted": False,
            },
            {
                "id": "FP02",
                "target_ep": 30,
                "must_plant_by_ep": 26,
                "required_clue": "终局圣旨暗纹",
                "payoff": "大结局翻盘",
                "planted": False,
            },
        ],
        "trope_cooldown": [
            {"ep": "ep03", "twist_type": "火场验灰反杀", "conflict_pattern": "当众拆穿物证"},
        ],
    })

    # 1) DraMaze 倒推树仅在第 5 集提前唤起紧迫暗桩 FP01，不把 20 集后的远期暗桩噪音灌进来
    prompt_ep5 = wr.format_story_ledger_prompt(base, current_ep=5)
    assert "FP01" in prompt_ep5
    assert "康阿史那左手虎口有军匠烙印" in prompt_ep5
    assert "FP02" not in prompt_ep5
    assert "火场验灰反杀" in prompt_ep5

    # 2) StoryGraph 穿帮雷达：死人赵老七开口 + 已烧毁的密账木简完好递出 -> 必报 error
    bad_draft = _make_clean_draft(dead_char_leak=True)
    bad_draft["scenes"][0]["beats"][0]["physical_tell"] = "拿出密账木简翻开逐条宣读。"
    sg_bad = wr.audit_storygraph_continuity(bad_draft, story_ledger=base)
    assert not sg_bad["passed"]
    errs = [f for f in sg_bad["findings"] if f.get("severity") == "error"]
    assert any("赵老七" in e["issue"] for e in errs)
    assert any("密账木简" in e["issue"] for e in errs)

    # 3) 回忆/闪回场景中出现已死角色 & 提及焦灰残片 -> 不得误报
    flashback_draft = {
        "scenes": [
            {
                "scene_idx": 1,
                "location": "三年前驿站走廊（闪回回忆）",
                "cast": ["赵老七", "沈砚"],
                "beats": [
                    {
                        "speaker": "赵老七",
                        "physical_tell": "把残片和密账木简灰烬扫进袖口。",
                        "line": "记住这口枯井。",
                    }
                ],
            }
        ]
    }
    sg_ok = wr.audit_storygraph_continuity(flashback_draft, story_ledger=base)
    assert sg_ok["passed"]

    # 4) merge_story_ledger 合并更新实体图谱、标记未来暗桩已埋、追加冷却套路
    merged = wr.merge_story_ledger(
        base,
        {
            "entity_graph": {
                "characters": {"沈砚": {"status": "injured", "location": "北门哨塔", "condition": "臂中冷箭"}},
                "props": {"半枚虎符": {"holder": "沈砚", "status": "intact", "location": "贴身暗袋"}},
            },
            "future_payoff_tree": [{"id": "FP01", "planted": True}],
            "trope_cooldown": [{"twist_type": "双线密信掉包", "conflict_pattern": "借刀内讧"}],
        },
        episode_tag="ep05",
    )
    assert merged["entity_graph"]["characters"]["沈砚"]["status"] == "injured"
    assert merged["entity_graph"]["characters"]["赵老七"]["status"] == "dead"  # 旧状态保留
    assert merged["entity_graph"]["props"]["半枚虎符"]["holder"] == "沈砚"
    fp1 = next(x for x in merged["future_payoff_tree"] if x["id"] == "FP01")
    assert fp1["planted"] is True and fp1["planted_ep"] == "ep05"
    assert any(x["twist_type"] == "双线密信掉包" and x["ep"] == "ep05" for x in merged["trope_cooldown"])


def test_pillar5_multimodel_literary_stage_routing_and_studio_settings() -> None:
    st = {
        "writers_room_dialogue_base_url": "https://oneapi.example.com/v1",
        "writers_room_dialogue_api_key": "sk-test-literary",
        "writers_room_dialogue_model": "claude-sonnet-latest",
        "writers_room_dsr_prose": True,
        "writers_room_ibsen_roleplay": True,
        "writers_room_humanizer": True,
    }
    for lit_stage in ("ibsen_roleplay", "prose_draft", "dialogue", "humanize"):
        route = wr.resolve_stage_route(lit_stage, st)
        assert route["provider"] == "openai_compat", f"{lit_stage} should route to openai_compat, got {route}"
        assert route["model"] == "claude-sonnet-latest"
        assert route["base_url"] == "https://oneapi.example.com/v1"

    for struct_stage in ("architect", "critic", "director"):
        route = wr.resolve_stage_route(struct_stage, st)
        assert route["provider"] == "gemini", f"{struct_stage} should stay on gemini, got {route}"

    # 端到端全 8 阶段联调（通过 settings 驱动开启全部三大新支柱）
    stage_log: list[str] = []

    def e2e_caller(stage: str, prompt: str, cfg: dict) -> str:
        stage_log.append(stage)
        if stage == "architect" and "创意提案" in prompt:
            return json.dumps({
                "pitches": [
                    {"id": "A", "angle": "物证反杀流", "episode_title": "蜡封惊变", "logline": "验箱逼符", "hook_3s": "蓝油露馅", "midpoint_twist": "蓝火起", "cliffhanger": "虎符落地", "anti_formula_edge": "无废话反杀", "score": 91},
                    {"id": "B", "angle": "双线逃亡流", "episode_title": "暗夜追箱", "logline": "抢箱", "hook_3s": "追兵到", "midpoint_twist": "桥断", "cliffhanger": "合围", "anti_formula_edge": "快节奏", "score": 82},
                ],
                "winner_id": "A",
                "selection_reason": "A 方案物理物证硬核且反转够辣",
            }, ensure_ascii=False)
        if stage == "architect":
            return json.dumps(_make_clean_draft(), ensure_ascii=False)
        if stage == "ibsen_roleplay":
            return json.dumps({"inner_thought": "压住他", "action": "敲桌沿", "line": "箱底有油，你自己掀还是我掀？"}, ensure_ascii=False)
        if stage == "prose_draft":
            return "【第1场】油灯一晃，沈砚刀尖一挑，黑蓝油灰落进灯芯。\n【第2场】康阿史那按紧刀柄，半枚虎符当啷坠地。"
        if stage == "dialogue":
            return json.dumps(_make_clean_draft(em_dash_heavy=True), ensure_ascii=False)
        if stage == "humanize":
            return json.dumps(_make_clean_draft(em_dash_heavy=False), ensure_ascii=False)
        if stage == "blind_attribution":
            return json.dumps({"guesses": [{"id": f"L{i}", "speaker": ("沈砚" if i % 2 == 1 else "康阿史那")} for i in range(1, 5)]}, ensure_ascii=False)
        if stage == "critic":
            return json.dumps({
                "scores": {"hook": 91, "pacing_density": 89, "character_voice": 92, "subtext": 90, "causality": 91, "continuity_payoff": 88},
                "verdict": "pass", "summary": "全篇活人感与信息差张力极佳", "findings": [],
            }, ensure_ascii=False)
        return json.dumps({"style": "cinema", "h3_scenes": [{"idx": 1, "length": 277, "beats": []}]}, ensure_ascii=False)

    res = wr.run_writers_room(
        "沈砚深夜验驼箱蜡封破绽，逼出康阿史那夹层虎符",
        title="蜡封惊变",
        episode_num=4,
        num_scenes=2,
        pitch_count=2,
        characters=SAMPLE_CHARS,
        output_format="h3_scenes",
        max_rounds=2,
        target_score=85,
        settings=st,
        llm_caller=e2e_caller,
    )
    for req_stage in ("architect", "ibsen_roleplay", "prose_draft", "dialogue", "humanize", "critic", "director"):
        assert req_stage in stage_log, f"missing stage {req_stage} in {stage_log}"
    assert res["humanizer"]["applied"] is True
    assert res["ai_flavor_audit"]["passed"] is True
    assert res["storygraph_audit"]["passed"] is True
    assert any(x["twist_type"] == "物证反杀流" for x in res["updated_story_ledger"]["trope_cooldown"])

    md = wr.render_writers_room_markdown(res)
    assert "IBSEN 隔离角色分身片场飙戏实录" in md
    assert "huoren-write 中文活人感去 AI 味精修" in md

    # StudioStore 与 SettingsPatchReq 持久化校验
    assert DEFAULT_SETTINGS["writers_room_dsr_prose"] is True
    assert DEFAULT_SETTINGS["writers_room_ibsen_roleplay"] is True
    assert DEFAULT_SETTINGS["writers_room_humanizer"] is True
    patch = SettingsPatchReq(writers_room_dsr_prose=False, writers_room_ibsen_roleplay=True, writers_room_humanizer=False)
    assert patch.writers_room_dsr_prose is False
    with tempfile.TemporaryDirectory() as td:
        store = StudioStore(Path(td) / "studio.db")
        s0 = store.get_settings()
        assert s0["writers_room_dsr_prose"] is True
        assert s0["writers_room_ibsen_roleplay"] is True
        assert s0["writers_room_humanizer"] is True
        store.update_settings({"writers_room_dsr_prose": False, "writers_room_humanizer": False})
        s1 = store.get_settings()
        assert s1["writers_room_dsr_prose"] is False
        assert s1["writers_room_ibsen_roleplay"] is True
        assert s1["writers_room_humanizer"] is False


if __name__ == "__main__":
    test_pillar1_dsr_prose_decoupling_and_fallback()
    test_pillar2_huoren_write_ai_flavor_audit_and_humanizer_rollback()
    test_pillar3_ibsen_strict_information_isolation_and_director_twist()
    test_pillar4_storygraph_plot_hole_radar_and_dramaze_payoff_tree()
    test_pillar5_multimodel_literary_stage_routing_and_studio_settings()
    print("ALL v5.0 SOTA WRITERS ROOM ABSORPTION TESTS PASSED")
