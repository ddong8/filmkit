#!/usr/bin/env python3
"""FilmKit v4.8 多智能体编剧室（Writers' Room）全栈回归测试（0-GPU 离线可跑）。"""
from __future__ import annotations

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

from filmkit import script_review as sr_mod
from filmkit import writers_room as wr_mod
from filmkit.serve.server import FilmServer


def test_voice_card_story_ledger_and_deterministic_audit() -> None:
    # 1) 机械人物语态卡规整与格式化
    vc = wr_mod.normalize_voice_card({
        "secret_motive": "暗中查出军印押票真伪，不打草惊蛇",
        "speech_syntax": "6-14字短反问句，直戳物证，零废话",
        "deflection_tactic": "反问细节把压力甩回对方",
        "forbidden_words": "从长计议，令人震惊，怎么会这样",
        "anchor_lines": ["疏勒官仓，怎会有玉门红泥？", "草心裹着冷盐霜——谁帮你拆的封？"],
    })
    assert len(vc["forbidden_words"]) == 3 and len(vc["anchor_lines"]) == 2
    chars = [{"name": "沈归", "role": "主角", "voice_card": vc}]
    p_vc = wr_mod.format_voice_cards_prompt(chars)
    assert "标杆示范原句=" in p_vc and "疏勒官仓，怎会有玉门红泥？" in p_vc and "禁用口吻=" in p_vc

    # 2) 跨集因果伏笔账本合并：旧伏笔回收移出 open_hooks，信息差同步消除 blind_to
    base_ld = wr_mod.normalize_story_ledger({
        "open_hooks": [
            {"id": "H01", "setup": "后仓粮册与军印押票在大火中下落不明", "planted_ep": "ep07", "urgency": "high"},
            {"id": "H02", "setup": "冯破在火光中隐隐露出的反常神情", "planted_ep": "ep07", "urgency": "high"},
        ],
        "knowledge_gaps": {
            "沈归": {"knows": ["草料有玉门红泥与毒盐霜"], "blind_to": ["冯破私藏半枚烧焦军印"]},
        },
        "relationships": {"沈归->冯破": "暗中起疑，暂未摊牌"},
        "prop_states": {"军印押票": "疑似在后仓火场烧毁"},
    })
    merged = wr_mod.merge_story_ledger(
        base_ld,
        {
            "paid_off_hooks": [{"id": "H01", "setup": "后仓粮册与军印押票在大火中下落不明", "payoff": "在焦灰瓦砾下挖出铁匣残片"}],
            "open_hooks": [{"id": "H03", "setup": "铁匣残片上刻着敦煌太守府暗记", "urgency": "high"}],
            "knowledge_gaps": {"沈归": {"knows": ["冯破私藏半枚烧焦军印"]}},
            "prop_states": {"军印押票": "沈归暗中收走半枚铁匣残片"},
            "episode_log": ["废墟验灰挖出铁匣残片，钱书吏尸身疑点指向太守府"],
        },
        episode_tag="ep08",
    )
    assert all(h["id"] != "H01" for h in merged["open_hooks"])
    assert any(h["id"] == "H01" and h["resolved_ep"] == "ep08" for h in merged["paid_off_hooks"])
    assert any("太守府暗记" in h["setup"] for h in merged["open_hooks"])
    assert "冯破私藏半枚烧焦军印" in merged["knowledge_gaps"]["沈归"]["knows"]
    assert "冯破私藏半枚烧焦军印" not in merged["knowledge_gaps"]["沈归"]["blind_to"]

    # 3) 确定性去 AI 味 + OOC 硬检：烂稿必被抓，精修稿高分过
    bad_draft = {
        "hook_3s": "天气晴朗，主角走在路上欣赏风景",
        "cliffhanger": "",
        "scenes": [{
            "scene_idx": 1,
            "location": "驿站",
            "conflict": "内心无比复杂的寒暄",
            "twist": "",
            "beats": [{
                "at": 0.0,
                "speaker": "沈归",
                "objective": "",
                "subtext": "",
                "physical_tell": "",
                "line": "我恨你是因为你一直看不起我，咱们从长计议，怎么会这样！",
            }],
        }],
    }
    bad_ev = wr_mod.audit_writers_room_draft(bad_draft, characters=chars, story_ledger=base_ld)
    assert bad_ev["overall_score"] < 70, bad_ev
    issues_txt = " ".join(f["issue"] for f in bad_ev["findings"])
    assert "AI 模板" in issues_txt and "禁用词「从长计议」" in issues_txt and "慢热" in issues_txt

    good_draft = {
        "hook_3s": "沈归用青铜书刀从余烬里挑出带油腥的残片，直接递到冯破眼前",
        "cliffhanger": "冯破袖口滑落半枚烧黑军印，沈归不动声色踩住那枚铁屑",
        "scenes": [
            {
                "scene_idx": 1, "location": "焦黑后仓废墟", "conflict": "抢先封锁火场 vs 掘灰验油",
                "twist": "灰底翻出西域火油残罐而非柴草自燃",
                "beats": [
                    {"at": 0.0, "speaker": "沈归", "objective": "试探冯破是否心虚阻挠验灰", "subtext": "这火是你放的还是替人擦屁股？",
                     "physical_tell": "书刀挑起带火油黑渍的焦木凑近冯破鼻尖", "line": "后仓只存干草，哪来的西域猛火油？"},
                    {"at": 4.2, "speaker": "冯破", "objective": "强行接管现场赶走沈归", "subtext": "绝不能让他挖到最底层铁匣",
                     "physical_tell": "按住刀柄往前跨半步挡住灰堆", "line": "军中火案归校尉署，你一介啬夫越界了。"},
                ],
            },
            {
                "scene_idx": 2, "location": "废墟东墙根", "conflict": "压下证物",
                "twist": "焦灰下露出刻着太守府印记的半枚铁匣与军印押票残角",
                "beats": [
                    {"at": 0.0, "speaker": "沈归", "objective": "亮出半角军印逼冯破变色", "subtext": "你挡得住灰堆，挡不住印文",
                     "physical_tell": "慢条斯理用衣袖擦亮半角焦黑军印押票", "line": "铁匣烧不化——冯司马，这印你认得吧？"},
                ],
            },
            {
                "scene_idx": 3, "location": "驿站暗廊", "conflict": "封口威胁",
                "twist": "暗巷传出钱书吏求救半声即戛然而止",
                "beats": [
                    {"at": 0.0, "speaker": "冯破", "objective": "压迫沈归交出残角", "subtext": "活命就闭嘴",
                     "physical_tell": "虎口青筋暴起却松开刀柄冷盯沈归", "line": "押票烧干净了，对谁都体面。"},
                ],
            },
        ],
    }
    good_ev = wr_mod.audit_writers_room_draft(good_draft, characters=chars, story_ledger=base_ld)
    assert good_ev["overall_score"] >= 86 and not any(f["severity"] == "error" for f in good_ev["findings"]), good_ev

    # 4) script_review.py 确定性审定也能抓出 AI 味与语态卡禁词
    sr_rep = sr_mod.audit_script_deterministic(
        {"title": "测试", "story_text": "一段足够长的冲突测试梗概故事内容用来检查台词和潜台词问题。"},
        [{"idx": 1, "duration": 4.0, "cast": ["沈归"], "dialogue": "咱们从长计议，真是令人震惊", "prompt": "沈归内心无比复杂地看着灰堆"}],
        characters=chars,
    )
    sr_titles = " ".join(f["title"] for f in sr_rep["findings"])
    assert "从长计议" in sr_titles, sr_titles

    # 5) 独立演员围读试戏体检：声音坍塌 + 单场 15s 超字 + 盲区信息差穿帮 + 分题材 Few-Shot 与结构指纹
    tr_draft = {
        "scenes": [{
            "scene_idx": 1, "location": "废墟",
            "beats": [
                {"speaker": "沈归", "line": "冯破私藏半枚烧焦军印我早就清清楚楚知道了你别装蒜了！"},
                {"speaker": "沈归", "line": "今天非把这二十个字全都一口气说完不给镜头留任何喘息！"},
                {"speaker": "冯破", "line": "我也说同样长度的这句话凑满二十个字听着像同一个人！"},
                {"speaker": "冯破", "line": "我也再说同样长度的这句话凑满二十个字毫无语态区别！"},
                {"speaker": "赵虎", "line": "我也说同样长度的这句话凑满二十个字全员一个播音腔！"},
                {"speaker": "赵虎", "line": "我也再说同样长度的这句话凑满二十个字完全声音坍塌！"},
            ],
        }],
    }
    tr_issues = wr_mod.audit_actor_table_read(tr_draft, characters=chars, story_ledger=base_ld)
    tr_txt = " ".join(x["issue"] for x in tr_issues)
    assert "盲区" in tr_txt and "超" in tr_txt and "声音坍塌" in tr_txt, tr_issues
    assert "正反标杆对照" in wr_mod.pick_genre_few_shot("西汉古装历史悬疑")
    fp = wr_mod.extract_episode_structure_fingerprint({"title": "第7集"}, [{"emotion": "tension", "location": "疏勒官仓", "dialogue": "马蹄红泥"}])
    assert fp["prev_title"] == "第7集" and "疏勒官仓" in fp["prev_locations"]
    ex = wr_mod.extract_style_exemplars([[{"beats": [{"speaker": "沈归", "line": "草心裹着冷盐霜——谁帮你拆的封？"}]}]])
    assert len(ex) == 1 and "沈归" in ex[0]


def test_multi_round_writers_room_and_stage_model_routing() -> None:
    # 1) 分阶段跨模型接力路由 + 动态自动发现最新 Claude（绝不硬编码死版本号）
    st_relay = {
        "llm_provider": "gemini",
        "gemini_model": "",
        "writers_room_dialogue_base_url": "https://oneapi.example.com/v1",
        "writers_room_dialogue_api_key": "sk-test-dialogue",
        "writers_room_dialogue_model": "auto:claude",
    }
    with patch.object(wr_mod, "discover_openai_compat_model", return_value="claude-opus-4-7"):
        r_arch = wr_mod.resolve_stage_route("architect", st_relay)
        r_dlg = wr_mod.resolve_stage_route("dialogue", st_relay)
        r_dir = wr_mod.resolve_stage_route("director", st_relay)
    assert r_arch["provider"] == "gemini" and r_arch["role"] == "script"
    assert r_dlg["provider"] == "openai_compat" and r_dlg["model"] == "claude-opus-4-7"
    assert r_dir["provider"] == "gemini" and r_dir["role"] == "breakdown"
    # 验证版本排序函数：更高大版本永远排前，同版本 opus > sonnet > haiku
    ranked_c = sorted(["claude-3-5-sonnet", "claude-sonnet-4-6", "claude-opus-4-6", "claude-haiku-4-5"], key=lambda m: wr_mod._compat_model_rank_key(m, "claude"), reverse=True)
    assert ranked_c[0] == "claude-opus-4-6" and ranked_c[1] == "claude-sonnet-4-6", ranked_c

    # 1b) invoke_stage_json 偶发截断/损坏 JSON 自动降温重试恢复
    parse_calls = {"n": 0}
    def _flaky_json(_stage: str, _prompt: str, _st: dict) -> str:
        parse_calls["n"] += 1
        return '{"scenes": [{"scene_idx": 1' if parse_calls["n"] == 1 else '{"ok": true, "scenes": [{"scene_idx": 1}]}'
    _, rec_obj = wr_mod.invoke_stage_json("dialogue", "test", {}, llm_caller=_flaky_json)
    assert parse_calls["n"] == 2 and rec_obj and rec_obj["ok"] is True

    # 2) 3 路提案头脑风暴择优 + 真多轮结构/对白分级回炉闭环
    calls: list[tuple[str, str]] = []
    arch_n = {"n": 0}
    critic_n = {"n": 0}
    dlg_n = {"n": 0}

    def _mock_llm(stage: str, prompt: str, _st: dict) -> str:
        calls.append((stage, prompt))
        if stage == "architect":
            arch_n["n"] += 1
            if "创意头脑风暴" in prompt or "差异化要求" in prompt:
                return json.dumps({
                    "pitches": [
                        {"id": "A", "angle": "智斗反杀", "episode_title": "灰下铁匣，暗印惊心", "logline": "验灰查火油", "hook_3s": "书刀挑蓝灰", "midpoint_twist": "两拨黑手", "cliffhanger": "黑羽箭封口", "anti_formula_edge": "双线交叉剪辑", "score": 91},
                        {"id": "B", "angle": "双线险逃", "episode_title": "暗巷截人", "logline": "追逃", "hook_3s": "奔跑", "midpoint_twist": "遇伏", "cliffhanger": "围堵", "anti_formula_edge": "快节奏", "score": 82},
                        {"id": "C", "angle": "人心背刺", "episode_title": "疑云再生", "logline": "内讧", "hook_3s": "争吵", "midpoint_twist": "反水", "cliffhanger": "拔刀", "anti_formula_edge": "强心理", "score": 84},
                    ],
                    "winner_id": "A",
                    "selection_reason": "方案A兼具双线推进与非本部箭羽反转，最不落俗套",
                }, ensure_ascii=False)
            if arch_n["n"] >= 3:
                assert "本轮结构级打回修补任务" in prompt
            return json.dumps({
                "episode_title": "灰下铁匣，暗印惊心",
                "logline": "沈归在焦黑后仓废墟抢先验灰，逼出冯破隐藏的军印秘密",
                "hook_3s": "书刀从余烬挑出西域火油黑渍，直怼冯破鼻尖",
                "cliffhanger": "瓦砾下露出半枚带太守府暗记的烧焦军印",
                "scenes": [
                    {"scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破"], "emotion": "tension",
                     "goal": "验灰查起火原因", "conflict": "冯破强行封锁火场", "info_gap": "沈归嗅出猛火油", "twist": "发现并非自燃", "beats_outline": ["挑灰", "阻拦"]},
                    {"scene_idx": 2, "location": "东墙瓦砾堆", "cast": ["沈归", "冯破"], "emotion": "reveal",
                     "goal": "掘出铁匣", "conflict": "冯破按刀威慑", "info_gap": "军印押票残角暴露", "twist": "印文指向太守府", "beats_outline": ["亮残角", "变色"]},
                    {"scene_idx": 3, "location": "驿站暗廊", "cast": ["沈归", "冯破"], "emotion": "twist",
                     "goal": "追问钱书吏下落", "conflict": "冯破反咬一口", "info_gap": "巷尾传来求救半声", "twist": "灭口仍在继续", "beats_outline": ["逼视", "暗巷异响"]},
                ],
                "ledger_updates": {
                    "open_hooks": [{"id": "H08", "setup": "半枚太守府暗记铁匣", "urgency": "high"}],
                    "paid_off_hooks": [{"id": "H01", "setup": "后仓粮册下落", "payoff": "火场挖出残角"}],
                    "episode_log": ["废墟验灰证实人为纵火，铁匣指向太守府"],
                },
            }, ensure_ascii=False)
        if stage == "dialogue":
            dlg_n["n"] += 1
            if dlg_n["n"] == 1:
                return json.dumps({
                    "episode_title": "灰下铁匣，暗印惊心",
                    "logline": "沈归验灰逼问冯破",
                    "hook_3s": "天气晴朗，两人见面寒暄",
                    "cliffhanger": "待续",
                    "scenes": [{
                        "scene_idx": 1, "location": "废墟", "cast": ["沈归", "冯破"], "emotion": "tension",
                        "conflict": "内心无比复杂", "twist": "",
                        "beats": [{"at": 0.0, "speaker": "沈归", "objective": "", "subtext": "", "physical_tell": "", "line": "怎么会这样，令人震惊！"}],
                    }],
                }, ensure_ascii=False)
            # 第 2 轮收到打回意见，输出高质量潜台词终稿
            assert "本轮严苛审稿打回意见" in prompt
            return json.dumps({
                "episode_title": "灰下铁匣，暗印惊心",
                "logline": "沈归在余烬中挖出猛火油与半枚军印，直逼冯破底牌",
                "hook_3s": "沈归用青铜书刀挑起带西域火油黑渍的焦木凑到冯破眼前",
                "cliffhanger": "暗巷突然传出钱书吏半声呼救，冯破直视镜头冷笑按剑",
                "scenes": [
                    {"scene_idx": 1, "location": "焦黑后仓废墟", "cast": ["沈归", "冯破"], "emotion": "tension",
                     "conflict": "验灰 vs 封场", "twist": "焦木渗出猛火油", "sound_cue": "crackling embers and boots on wet ash",
                     "beats": [
                         {"at": 0.0, "speaker": "沈归", "objective": "试探冯破反应", "subtext": "这火是你放的？", "physical_tell": "书刀轻刮焦木露出油光", "line": "干草起火，怎会滴出西域猛火油？", "tone": "calm", "eyeline_hint": "near_axis"},
                         {"at": 4.2, "speaker": "冯破", "objective": "强压沈归退开", "subtext": "别逼我动刀", "physical_tell": "铁甲靴一脚碾碎焦木", "line": "火案归军署，啬夫手伸太长了。", "tone": "hostile", "eyeline_hint": "each_other"},
                     ]},
                    {"scene_idx": 2, "location": "东墙瓦砾堆", "cast": ["沈归", "冯破"], "emotion": "reveal",
                     "conflict": "抢证物", "twist": "半角军印押票现身", "sound_cue": "ceramic shards scraping and metal clink",
                     "beats": [
                         {"at": 0.0, "speaker": "沈归", "objective": "亮出底牌逼冯破失态", "subtext": "印文烧不掉", "physical_tell": "双指捻起半角烧焦军印押票举到日光下", "line": "铁匣烧不化——这军印冯司马眼熟？", "tone": "razor-sharp", "eyeline_hint": "near_axis"},
                     ]},
                    {"scene_idx": 3, "location": "驿站暗廊", "cast": ["沈归", "冯破"], "emotion": "twist",
                     "conflict": "摊牌边缘", "twist": "钱书吏暗巷求救戛然而止", "sound_cue": "distant muffled shout and wind howling",
                     "beats": [
                         {"at": 0.0, "speaker": "冯破", "objective": "震慑沈归封口", "subtext": "下一个就是你", "physical_tell": "缓缓转正面向镜头，拇指顶开半寸剑格", "line": "钱书吏跑了，押票也没了——懂吗？", "tone": "chilling", "eyeline_hint": "to_camera"},
                     ]},
                ],
                "ledger_updates": {
                    "open_hooks": [{"id": "H08", "setup": "半枚太守府暗记铁匣", "urgency": "high"}],
                    "paid_off_hooks": [{"id": "H01", "setup": "后仓粮册下落", "payoff": "火场挖出残角"}],
                    "episode_log": ["废墟验灰证实人为纵火，铁匣指向太守府"],
                },
            }, ensure_ascii=False)
        if stage == "critic":
            critic_n["n"] += 1
            if critic_n["n"] == 1:
                return json.dumps({
                    "scores": {"hook": 55, "pacing_density": 60, "character_voice": 58, "subtext": 52, "causality": 65, "continuity_payoff": 60},
                    "verdict": "revise",
                    "summary": "开场慢热、台词 AI 味重，缺少潜台词与物理证物交锋",
                    "findings": [{"severity": "error", "category": "subtext", "scene_idx": 1, "issue": "台词直白且模板化", "rewrite_directive": "改为借猛火油与铁匣军印针锋相对"}],
                }, ensure_ascii=False)
            return json.dumps({
                "scores": {"hook": 93, "pacing_density": 90, "character_voice": 92, "subtext": 94, "causality": 91, "continuity_payoff": 92},
                "verdict": "pass",
                "summary": "三场环环相扣，人物语态鲜明，潜台词带锋芒",
                "findings": [],
            }, ensure_ascii=False)
        if stage == "director":
            return json.dumps({
                "style": "Prestige Western Han historical cinema, dry matte skin, natural lens depth",
                "h3_scenes": [
                    {"idx": 1, "length": 328, "duration": 13.7, "location": "Charred granary ruins", "cast": ["沈归", "冯破"], "emotion": "tension",
                     "sound": "crackling embers, heavy boots on wet ash",
                     "beats": [{"at": 0.0, "speaker": "沈归", "scale": "closeup", "eyeline": "near_axis", "camera": "Handheld push-in", "action": "Lifts oiled charred timber", "micro_acting": "Eyes narrow", "line": "干草起火，怎会滴出西域猛火油？", "tone": "calm"}]},
                ],
            }, ensure_ascii=False)
        return "{}"

    res = wr_mod.run_writers_room(
        "承接火烧后仓，沈归验灰追查军印押票与冯破疑点",
        title="灰下铁匣",
        episode_num=8,
        num_scenes=3,
        output_format="h3_scenes",
        max_rounds=3,
        target_score=85,
        story_ledger={"open_hooks": [{"id": "H01", "setup": "后仓粮册下落", "planted_ep": "ep07"}]},
        llm_caller=_mock_llm,
    )
    assert len(res["rounds"]) == 2, res["rounds"]
    assert res["pitch_selection"] and res["pitch_selection"]["winner_id"] == "A"
    assert arch_n["n"] == 3, f"应依次触发 1a 提案择优 + 1b 架构 + 第2轮结构级修补: {arch_n}"
    assert res["rounds"][0]["revision_route"] == "structural+dialogue"
    assert res["rounds"][0]["overall_score"] < 75 and res["rounds"][1]["overall_score"] >= 88
    assert res["overall_score"] == res["rounds"][1]["overall_score"]
    assert dlg_n["n"] == 2 and critic_n["n"] == 2
    assert any(h["id"] == "H08" for h in res["updated_story_ledger"]["open_hooks"])
    assert res["director_spec"]["h3_scenes"][0]["beats"][0]["eyeline"] == "near_axis"
    md = wr_mod.render_writers_room_markdown(res)
    assert "灰下铁匣，暗印惊心" in md and "潜台词" in md and "3 路提案头脑风暴择优" in md

    # 3) 防倒退保护：若第 2 轮改稿反而比第 1 轮低分，必须保留第 1 轮最高分稿
    reg_crit = {"n": 0}
    reg_dlg = {"n": 0}

    def _regress_llm(stage: str, _prompt: str, _st: dict) -> str:
        if stage == "architect":
            return json.dumps({"episode_title": "T", "logline": "L", "hook_3s": "H123456", "cliffhanger": "C123456", "scenes": [{"scene_idx": 1, "location": "A", "cast": ["甲"], "emotion": "tension", "goal": "g", "conflict": "c", "twist": "t", "beats_outline": ["b"]}]}, ensure_ascii=False)
        if stage == "dialogue":
            reg_dlg["n"] += 1
            tag = "第一轮好台词" if reg_dlg["n"] == 1 else "第二轮烂台词"
            return json.dumps({"episode_title": "T", "logline": "L", "hook_3s": "强冲突起手画面", "cliffhanger": "强悬念定格镜头", "scenes": [{"scene_idx": 1, "location": "A", "cast": ["甲"], "emotion": "tension", "conflict": "c", "twist": "t1", "beats": [{"at": 0.0, "speaker": "甲", "objective": "o", "subtext": "s", "physical_tell": "p", "line": tag}]}]}, ensure_ascii=False)
        if stage == "critic":
            reg_crit["n"] += 1
            sc = 82 if reg_crit["n"] == 1 else 62
            return json.dumps({"scores": {k: sc for k in ("hook", "pacing_density", "character_voice", "subtext", "causality", "continuity_payoff")}, "verdict": "revise", "summary": "s", "findings": [{"severity": "warn", "category": "subtext", "scene_idx": 1, "issue": "i", "rewrite_directive": "r"}]}, ensure_ascii=False)
        return json.dumps({"style": "s", "shots": [{"duration": 3.5, "cast": ["甲"], "dialogue": "第一轮好台词", "prompt": "p"}]}, ensure_ascii=False)

    res_reg = wr_mod.run_writers_room("测试防倒退", pitch_count=1, max_rounds=2, target_score=90, llm_caller=_regress_llm)
    assert res_reg["overall_score"] == res_reg["rounds"][0]["overall_score"]
    assert res_reg["literary_script"]["scenes"][0]["beats"][0]["line"] == "第一轮好台词"


def _req(op, url: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    with op.open(req, timeout=20) as r:
        return r.status, json.loads(r.read().decode("utf-8"))


def test_studio_api_writers_room_voice_card_and_ledger_e2e() -> None:
    import http.cookiejar

    with tempfile.TemporaryDirectory(prefix="filmkit_v48_wr_") as td:
        root = Path(td)
        (root / "configs").mkdir()
        (root / "assets").mkdir()
        srv = FilmServer(root, port=0, workers=1, max_attempts=1, vram_check=False, auth_password="wr-pw")
        srv.start()
        threading.Thread(target=srv.run_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.port}"
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        try:
            _req(op, f"{base}/api/login", "POST", {"password": "wr-pw"})
            # 1) 设置项保存与密钥脱敏
            st_c, st_r = _req(op, f"{base}/api/studio/settings", "PUT", {
                "writers_room_enabled": True,
                "writers_room_max_rounds": 3,
                "writers_room_target_score": 88,
                "writers_room_dialogue_model": "claude-sonnet-4-6",
                "writers_room_dialogue_base_url": "https://oneapi.example.com/v1",
                "writers_room_dialogue_api_key": "sk-secret-key-999",
            })
            assert st_c == 200
            assert st_r["settings"]["writers_room_max_rounds"] == 3
            assert st_r["settings"]["writers_room_dialogue_api_key"] == ""
            assert st_r["settings"]["writers_room_dialogue_api_key_set"] is True

            # 2) 项目 + 角色（带机械语态卡）+ 因果伏笔账本 CRUD
            _, p_r = _req(op, f"{base}/api/studio/projects", "POST", {"name": "悬泉置测试", "preset": "live_action_drama"})
            pid = p_r["project"]["id"]
            _, ch_r = _req(op, f"{base}/api/studio/projects/{pid}/characters", "POST", {
                "name": "沈归", "role": "主角", "look": "Han scribe",
                "voice_card": {
                    "secret_motive": "暗查军印去向",
                    "speech_syntax": "短反问句",
                    "anchor_lines": ["这军印，冯司马眼熟？"],
                },
            })
            assert ch_r["character"]["voice_card"]["secret_motive"] == "暗查军印去向"

            _, ld_put = _req(op, f"{base}/api/studio/projects/{pid}/story-ledger", "PUT", {
                "open_hooks": [{"id": "H01", "setup": "火场铁匣去向不明", "planted_ep": "ep07", "urgency": "high"}],
                "relationships": {"沈归->冯破": "暗中起疑"},
            })
            assert len(ld_put["story_ledger"]["open_hooks"]) == 1

            # 3) 建剧集并调用 /episodes/{eid}/writers-room
            _, ep_r = _req(op, f"{base}/api/studio/projects/{pid}/episodes", "POST", {
                "title": "第8集", "slug": "ep08", "engine": "h3", "story_text": "废墟验灰查铁匣",
            })
            eid = ep_r["episode"]["id"]
            fake_wr = {
                "episode_title": "灰下铁匣",
                "logline": "废墟验灰挖出铁匣",
                "hook_3s": "书刀挑起火油焦木",
                "cliffhanger": "冯破按剑冷盯镜头",
                "overall_score": 91,
                "scores": {"hook": 92, "subtext": 91},
                "summary": "终审通过",
                "findings": [],
                "rounds": [{"round": 1, "overall_score": 91, "scores": {"hook": 92}, "summary": "pass"}],
                "models_used": {"architect": "gemini-4-carbon", "dialogue": "claude-sonnet-4-6"},
                "elapsed_sec": 8.2,
                "literary_script": {"scenes": []},
                "director_spec": {
                    "style": "Han dynasty cinema realism",
                    "shots": [
                        {"hero": True, "duration": 4.2, "shot_scale": "closeup", "camera_angle": "eye_level", "eyeline": "near_axis",
                         "cast": ["沈归"], "dialogue": "干草起火，哪来的猛火油？", "prompt": "Close-up of Shen lifting charred timber"},
                        {"hero": True, "duration": 3.8, "shot_scale": "closeup", "camera_angle": "low_angle", "eyeline": "to_camera",
                         "cast": ["冯破"], "dialogue": "押票烧干净了，懂吗？", "prompt": "Feng staring directly at camera"},
                    ],
                },
                "updated_story_ledger": wr_mod.merge_story_ledger(
                    ld_put["story_ledger"],
                    {"open_hooks": [{"id": "H02", "setup": "太守府暗记", "urgency": "high"}], "paid_off_hooks": [{"id": "H01", "setup": "火场铁匣去向不明", "payoff": "已挖出铁匣残角"}]},
                    episode_tag="ep08",
                ),
                "output_format": "studio_shots",
            }
            with patch.object(wr_mod, "run_writers_room", return_value=fake_wr):
                c_wr, r_wr = _req(op, f"{base}/api/studio/episodes/{eid}/writers-room", "POST", {
                    "story_text": "承接火烧后仓，废墟验灰", "shots": 6, "apply_to_episode": True, "update_ledger": True,
                })
            assert c_wr == 200 and r_wr["writers_room"]["overall_score"] == 91
            assert len(r_wr["shots"]) == 2 and r_wr["shots"][1]["eyeline"] == "to_camera"
            assert any(h["id"] == "H02" for h in r_wr["story_ledger"]["open_hooks"])

            # 4) 一键续拍第 9 集自动继承因果伏笔账本
            c_nx, r_nx = _req(op, f"{base}/api/studio/projects/{pid}/next-episode", "POST", {"story_hint": "追查太守府暗记"})
            assert c_nx == 201 and "太守府暗记" in r_nx["episode"]["story_text"]

            # 5) 前端 UI 关键接入核验
            assert "writers_room_dialogue_model" in (ROOT / "web/src/components/SettingsView.tsx").read_text(encoding="utf-8")
            assert "writers_room_pitch_count" in (ROOT / "web/src/components/SettingsView.tsx").read_text(encoding="utf-8")
            assert "voice_card" in (ROOT / "web/src/components/CharacterBible.tsx").read_text(encoding="utf-8")
            assert "runWritersRoom" in (ROOT / "web/src/components/StoryboardStudio.tsx").read_text(encoding="utf-8")
            assert "WritersRoomPanel" in (ROOT / "web/src/components/StoryboardStudio.tsx").read_text(encoding="utf-8")
            assert (ROOT / "web/src/components/studio/WritersRoomPanel.tsx").is_file()
        finally:
            srv.stop()


if __name__ == "__main__":
    test_voice_card_story_ledger_and_deterministic_audit()
    test_multi_round_writers_room_and_stage_model_routing()
    test_studio_api_writers_room_voice_card_and_ledger_e2e()
    print("=== ALL v4.8 WRITERS ROOM TESTS PASSED ===")
