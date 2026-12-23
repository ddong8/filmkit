"""多智能体编剧室（Writers' Room v3 · FilmKit v5.0）。

融合 2025-2026 顶会论文与开源短剧编剧 SOTA 方法论（ICLR 2025 Agents' Room、SIGGRAPH Asia FilmAgent、
Beyond Direct Generation / DSR arXiv:2510.23163、OpenDFM/ibsen + Magnet 角色隔离飙戏、
laoguo2025/huoren-write + humanize-writing 中文活人感去 AI 味、DraMaze + sunzaimei/storygraph
实体图谱与未来伏笔倒推树、DramaBench / CML-Bench / STAGE），实现 8 阶段闭环与多模型按专长接力：

1) Stage 0 · Lorebook Hybrid RAG + StoryGraph 实体图谱 + DraMaze 未来伏笔倒推与反转冷却记忆。
2) Stage 1a/1b · 3 路差异化提案择优 + 故事结构师（严密因果、空间动线 spatial_state、实体图谱更新）。
3) Stage 1.8 · IBSEN 隔离多角色分身片场飙戏（各 Actor 互不可见对手底牌与私有情报，导演中途注入物理转折）。
4) Stage 2a · DSR 自由文学创作阶段（零 JSON 枷锁纯文学写活全集张力与口语火花）。
5) Stage 2b · 对白医生（忠实承接 DSR 文学母稿与 IBSEN 飙戏高光，输出带潜台词/物理泄密动作的双层 JSON）。
6) Stage 2.4 · huoren-write 中文活人感去 AI 味精修关（破折号腔/工整排比/书面套话清洗 + 确定性安全回滚）。
7) Stage 3 · 6 维严苛裁判 + 盲测归因 + 空间防瞬移 + StoryGraph 穿帮雷达 + 结构/对白分级回炉。
8) Stage 4 · 视听导演转译（studio_shots / h3_scenes）并自动回写因果账本、实体图谱与反转冷却记录。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from filmkit import cinematography as cine
from filmkit import google_models as gm
from filmkit import lorebook as lb
from filmkit import storyboard as gs

# 典型 AI 编剧“体检报告式”高频模板词与书面说教腔（确定性硬检）
AI_CLICHE_PATTERNS: tuple[str, ...] = (
    "内心无比复杂", "空气中弥漫着", "嘴角勾起一抹", "瞳孔地震", "不由自主地",
    "令人震惊", "怎么会这样", "竟然如此", "幡然悔悟", "怒火中烧",
    "咬牙切齿地说", "冷笑一声说", "绝望地看着", "眼神中闪过一丝",
    "从长计议", "众所周知", "显而易见", "总而言之", "归根结底",
    "换句话说", "毫无疑问", "值得一提的是", "规矩不能坏", "你以为你是谁",
)

# 慢热/无效开场信号（前 3 秒钩子硬拦截）
SLOW_OPENING_PATTERNS: tuple[str, ...] = (
    "天气晴朗", "阳光明媚", "清晨的阳光", "这一天", "很久以前", "某年某月",
    "早上好", "你好啊", "好久不见", "走在路上欣赏", "缓缓醒来",
)

# 情感直白外泄词（检测角色是否直接把潜台词当台词念出来）
EXPLICIT_FEELING_EXPLAINERS: tuple[str, ...] = (
    "我恨你是因为", "我嫉妒你", "你一直看不起我", "我现在非常愤怒",
    "我其实一直在怀疑你", "我的真实目的是", "之所以这么做是因为",
)

# 分题材正反 Few-Shot 标杆库（高分潜台词范例 vs 典型 AI 味反例）
GENRE_FEW_SHOT_CONTRASTS: dict[str, str] = {
    "historical_suspense": (
        "【古装权谋悬疑·正反标杆对照】\n"
        "- 反例（AI 味直白说教，严禁）：「你竟然背叛了朝廷，我内心无比复杂，你怎么会这样做出如此令人震惊的事！」\n"
        "- 正例（借物证发难 + 动作泄密，必学）：\n"
        "  · 动作：青铜书刀尖挑起一撮发蓝油灰凑近鼻翼，眼皮不抬。\n"
        "  · 台词：「官仓干草，怎会烧出黑蓝油垢？」（潜台词：这火是人为泼了军中猛火油）\n"
        "  · 对手动作：按住刀柄往前跨半步，铁靴碾碎焦木，嗓音反常压低。\n"
        "  · 对手台词：「军情封仓——误了拿贼，按军法论。」（潜台词：别再刨灰，否则死在现场）"
    ),
    "modern_urban": (
        "【现代都市情感/商战·正反标杆对照】\n"
        "- 反例（AI 味播音腔，严禁）：「我恨你是因为这七年你从来没有尊重过我的付出，我今天彻底醒悟了！」\n"
        "- 正例（借日常杂务藏刀 + 留白，必学）：\n"
        "  · 动作：把两把备用钥匙轻轻推过餐桌，顺手擦掉杯底水渍。\n"
        "  · 台词：「物业费我缴到月底，密码明天换。」（潜台词：七年婚姻到此为止，无需废话）"
    ),
    "viral_skit": (
        "【爆梗反转短剧·正反标杆对照】\n"
        "- 反例（AI 味平铺直叙，严禁）：「大家好，今天我去相亲，对方非常傲慢，结果最后他发现我是老板。」\n"
        "- 正例（0 秒冲突切入 + 短促反杀，必学）：\n"
        "  · 动作：直接把账单拍在对方刚摆好的车钥匙旁，端起茶抿一口。\n"
        "  · 台词：「这杯茶八百——AA 还是你把车抵押在这儿？」"
    ),
    "warm_drama": (
        "【温情现实剧·正反标杆对照】\n"
        "- 反例（AI 味煽情拔高，严禁）：「爷爷，您对我的爱如山般沉重，我永远不会忘记您的辛劳！」\n"
        "- 正例（笨拙细节 + 口是心非，必学）：\n"
        "  · 动作：把温热的熟鸡蛋硬塞进孙子书包夹层，拍掉手上的土转身就走。\n"
        "  · 台词：「路上别买那十块钱一瓶的甜水，车票放里兜。」"
    ),
}

WRITERS_ROOM_STAGES = (
    "architect",
    "ibsen_roleplay",
    "prose_draft",
    "dialogue",
    "humanize",
    "critic",
    "director",
    "blind_attribution",
)
# 文学创作与中文活人台词阶段：配置独立网关（如 Claude / DeepSeek）时统一走中文文学旗舰模型，结构与分镜继续走主模型
_LITERARY_VOICE_STAGES = frozenset({"ibsen_roleplay", "prose_draft", "dialogue", "humanize"})

# 源自 huoren-write / humanize-writing 的中文短剧「AI 味/客服腔/工整排比」高频指纹
AI_FLAVOR_PATTERNS: tuple[str, ...] = (
    "一字一顿", "嘴角微微上扬", "眼底闪过", "深吸一口气", "缓缓开口",
    "声音低沉而坚定", "空气仿佛凝固", "眼神锐利如刀", "脸色瞬间苍白",
    "我理解你的", "你不必如此", "这说明了一件事", "事实证明", "换言之",
    "与此同时", "不可否认", "值得一提的是", "不得不说", "无论如何都要",
)
PARALLEL_SLOGAN_REGEXES: tuple[re.Pattern[str], ...] = (
    re.compile(r"不是[^，。！？]{2,14}[，,]而是"),
    re.compile(r"不仅[^，。！？]{2,14}[，,]而且"),
    re.compile(r"既[^，。！？]{2,12}[，,]又"),
    re.compile(r"只有[^，。！？]{2,14}[，,]才"),
    re.compile(r"这就是[^，。！？]{2,14}的代价"),
)

StageLLMCaller = Callable[[str, str, dict[str, Any]], str]

_COMPAT_MODELS_LOCK = threading.Lock()
_COMPAT_MODELS_CACHE: dict[str, tuple[float, list[str]]] = {}


def pick_genre_few_shot(genre: str) -> str:
    g = str(genre or "").strip().lower()
    if any(k in g for k in ("汉", "唐", "宋", "明", "古装", "历史", "悬疑", "权谋", "驿", "武侠", "historical", "suspense")):
        return GENRE_FEW_SHOT_CONTRASTS["historical_suspense"]
    if any(k in g for k in ("爆梗", "喜剧", "反转", "搞笑", "skit", "comedy")):
        return GENRE_FEW_SHOT_CONTRASTS["viral_skit"]
    if any(k in g for k in ("温情", "亲情", "治愈", "农村", "童年", "warm", "heal")):
        return GENRE_FEW_SHOT_CONTRASTS["warm_drama"]
    return GENRE_FEW_SHOT_CONTRASTS["modern_urban"]


# =====================================================================
# 1) 机械人物语态卡（Mechanical Voice Card）
# =====================================================================
def _empty_voice_card() -> dict[str, Any]:
    return {
        "secret_motive": "",
        "speech_syntax": "",
        "deflection_tactic": "",
        "forbidden_words": [],
        "anchor_lines": [],
    }


def normalize_voice_card(raw: Any) -> dict[str, Any]:
    """把角色机械语态卡规整为统一结构（兼容空值、纯字符串与 dict）。"""
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return _empty_voice_card()
        if s.startswith("{"):
            try:
                raw = json.loads(s)
            except Exception:
                return {**_empty_voice_card(), "speech_syntax": s[:300]}
        else:
            return {**_empty_voice_card(), "speech_syntax": s[:300]}
    if not isinstance(raw, dict):
        return _empty_voice_card()
    anchors_raw = raw.get("anchor_lines")
    if isinstance(anchors_raw, str):
        anchors = [x.strip() for x in re.split(r"[\n|；;]+", anchors_raw) if x.strip()]
    elif isinstance(anchors_raw, list):
        anchors = [str(x).strip() for x in anchors_raw if str(x or "").strip()]
    else:
        anchors = []
    forbid_raw = raw.get("forbidden_words")
    if isinstance(forbid_raw, str):
        forbids = [x.strip() for x in re.split(r"[,，、\n]+", forbid_raw) if x.strip()]
    elif isinstance(forbid_raw, list):
        forbids = [str(x).strip() for x in forbid_raw if str(x or "").strip()]
    else:
        forbids = []
    return {
        "secret_motive": str(raw.get("secret_motive") or "").strip()[:300],
        "speech_syntax": str(raw.get("speech_syntax") or "").strip()[:300],
        "deflection_tactic": str(raw.get("deflection_tactic") or "").strip()[:240],
        "forbidden_words": forbids[:12],
        "anchor_lines": anchors[:5],
    }


def has_voice_card_content(card: Any) -> bool:
    c = normalize_voice_card(card)
    return bool(
        c["secret_motive"] or c["speech_syntax"] or c["deflection_tactic"]
        or c["forbidden_words"] or c["anchor_lines"]
    )


def format_voice_cards_prompt(characters: list[dict[str, Any]] | None) -> str:
    """将角色表与机械语态卡格式化为强约束编剧指令块。"""
    lines: list[str] = []
    for ch in characters or []:
        if not isinstance(ch, dict):
            continue
        name = str(ch.get("name") or "").strip()
        if not name:
            continue
        role = str(ch.get("role") or "").strip()
        look = str(ch.get("look") or "").strip()[:120]
        vc = normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))
        head = f"- {name}" + (f"（{role}）" if role else "")
        parts: list[str] = []
        if vc["secret_motive"]:
            parts.append(f"暗线/私心={vc['secret_motive']}")
        if vc["speech_syntax"]:
            parts.append(f"句法节奏={vc['speech_syntax']}")
        if vc["deflection_tactic"]:
            parts.append(f"被逼急回避策略={vc['deflection_tactic']}")
        if vc["forbidden_words"]:
            parts.append(f"禁用口吻={'/'.join(vc['forbidden_words'])}")
        if vc["anchor_lines"]:
            quoted = " | ".join(f"「{x}」" for x in vc["anchor_lines"])
            parts.append(f"标杆示范原句={quoted}")
        if not parts and look:
            parts.append(f"形象={look}")
        lines.append(head + ("：" + "；".join(parts) if parts else ""))
    return "\n".join(lines) if lines else "(暂无建档角色，请按剧情自行塑造性格与句法迥异的角色)"


# =====================================================================
# 2) 跨集因果伏笔账本（Story Ledger）+ 上集结构指纹 + 历史风格锚点
# =====================================================================
def normalize_story_ledger(raw: Any) -> dict[str, Any]:
    """规整跨集因果伏笔账本：未回收伏笔 / 已回收伏笔 / 信息差矩阵 / 关系恩怨 / 道具流向 / 集数因果志。"""
    d = raw if isinstance(raw, dict) else {}

    def _clean_hooks(items: Any, *, resolved: bool = False) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        seen: set[str] = set()
        if not isinstance(items, list):
            return out
        for i, it in enumerate(items, 1):
            if isinstance(it, str):
                setup = it.strip()
                if not setup or setup in seen:
                    continue
                seen.add(setup)
                row = {"id": f"H{i:02d}", "setup": setup[:240], "planted_ep": "", "urgency": "normal"}
                if resolved:
                    row["payoff"] = ""
                    row["resolved_ep"] = ""
                out.append(row)
            elif isinstance(it, dict):
                setup = str(it.get("setup") or it.get("title") or it.get("text") or "").strip()
                if not setup or setup in seen:
                    continue
                seen.add(setup)
                urg = str(it.get("urgency") or "normal").strip().lower()
                row = {
                    "id": str(it.get("id") or f"H{i:02d}").strip()[:24],
                    "setup": setup[:240],
                    "planted_ep": str(it.get("planted_ep") or "").strip()[:32],
                    "urgency": urg if urg in ("high", "normal", "low") else "normal",
                }
                if resolved:
                    row["payoff"] = str(it.get("payoff") or "").strip()[:240]
                    row["resolved_ep"] = str(it.get("resolved_ep") or "").strip()[:32]
                out.append(row)
        return out[:30]

    def _clean_str_map(m: Any, limit: int = 30) -> dict[str, str]:
        if not isinstance(m, dict):
            return {}
        out: dict[str, str] = {}
        for k, v in m.items():
            ks, vs = str(k or "").strip()[:80], str(v or "").strip()[:240]
            if ks and vs:
                out[ks] = vs
            if len(out) >= limit:
                break
        return out

    kg_raw = d.get("knowledge_gaps")
    kg: dict[str, dict[str, list[str]]] = {}
    if isinstance(kg_raw, dict):
        for k, v in kg_raw.items():
            ks = str(k or "").strip()[:60]
            if not ks:
                continue
            if isinstance(v, dict):
                knows = [str(x).strip()[:160] for x in (v.get("knows") or []) if str(x or "").strip()][:10]
                blind = [str(x).strip()[:160] for x in (v.get("blind_to") or []) if str(x or "").strip()][:10]
                if knows or blind:
                    kg[ks] = {"knows": knows, "blind_to": blind}
            elif isinstance(v, str) and v.strip():
                kg[ks] = {"knows": [v.strip()[:160]], "blind_to": []}

    ep_log_raw = d.get("episode_log")
    ep_log = [str(x).strip()[:240] for x in (ep_log_raw or []) if str(x or "").strip()][:30] if isinstance(ep_log_raw, list) else []

    # StoryGraph 实体物理状态图谱（追踪角色生死/伤势/拘押与道具归属/损毁，供 Plot-Hole Radar 零毫秒硬检）
    eg_raw = d.get("entity_graph") if isinstance(d.get("entity_graph"), dict) else {}
    eg_chars: dict[str, dict[str, str]] = {}
    for ck, cv in (eg_raw.get("characters") or {}).items() if isinstance(eg_raw.get("characters"), dict) else []:
        name = str(ck or "").strip()[:60]
        if not name:
            continue
        if isinstance(cv, dict):
            st_val = str(cv.get("status") or "alive").strip().lower()
            if st_val not in ("alive", "injured", "captured", "dead", "missing"):
                st_val = "alive"
            eg_chars[name] = {
                "status": st_val,
                "location": str(cv.get("location") or "").strip()[:80],
                "condition": str(cv.get("condition") or "").strip()[:120],
                "last_ep": str(cv.get("last_ep") or "").strip()[:24],
            }
        elif isinstance(cv, str) and cv.strip():
            eg_chars[name] = {"status": "alive", "location": "", "condition": cv.strip()[:120], "last_ep": ""}
    eg_props: dict[str, dict[str, str]] = {}
    for pk, pv in (eg_raw.get("props") or {}).items() if isinstance(eg_raw.get("props"), dict) else []:
        pname = str(pk or "").strip()[:60]
        if not pname:
            continue
        if isinstance(pv, dict):
            pst = str(pv.get("status") or "intact").strip().lower()
            if pst not in ("intact", "damaged", "destroyed", "hidden", "lost"):
                pst = "intact"
            eg_props[pname] = {
                "holder": str(pv.get("holder") or "").strip()[:60],
                "status": pst,
                "location": str(pv.get("location") or "").strip()[:80],
                "last_ep": str(pv.get("last_ep") or "").strip()[:24],
            }
        elif isinstance(pv, str) and pv.strip():
            eg_props[pname] = {"holder": "", "status": "intact", "location": pv.strip()[:80], "last_ep": ""}

    # DraMaze 未来感知伏笔倒推树（Backward Narrative Dependency Tree：从未来高潮倒推前置必埋线索）
    fpt_out: list[dict[str, Any]] = []
    seen_fpt: set[str] = set()
    for fi, item in enumerate(d.get("future_payoff_tree") or [], 1) if isinstance(d.get("future_payoff_tree"), list) else []:
        if not isinstance(item, dict):
            continue
        clue = str(item.get("required_clue") or item.get("clue") or item.get("setup") or "").strip()[:200]
        payoff = str(item.get("payoff") or "").strip()[:200]
        if not clue and not payoff:
            continue
        fid = str(item.get("id") or f"FP{fi:02d}").strip()[:24]
        dedup_k = f"{fid}:{clue}"
        if dedup_k in seen_fpt:
            continue
        seen_fpt.add(dedup_k)
        target_ep = max(1, int(item.get("target_ep") or 1))
        plant_by = max(1, int(item.get("must_plant_by_ep") or max(1, target_ep - 2)))
        fpt_out.append({
            "id": fid,
            "target_ep": target_ep,
            "must_plant_by_ep": min(plant_by, target_ep),
            "required_clue": clue,
            "payoff": payoff,
            "planted": bool(item.get("planted", False)),
            "planted_ep": str(item.get("planted_ep") or "").strip()[:24],
        })

    # DraMaze 反转套路冷却记忆（近 8 集已用反转招式，杜绝长剧三板斧疲劳）
    tc_out: list[dict[str, str]] = []
    for item in (d.get("trope_cooldown") or []) if isinstance(d.get("trope_cooldown"), list) else []:
        if isinstance(item, dict):
            tw = str(item.get("twist_type") or item.get("angle") or "").strip()[:60]
            cp = str(item.get("conflict_pattern") or "").strip()[:80]
            ep_s = str(item.get("ep") or "").strip()[:24]
            if tw or cp:
                tc_out.append({"ep": ep_s, "twist_type": tw, "conflict_pattern": cp})
        elif isinstance(item, str) and item.strip():
            tc_out.append({"ep": "", "twist_type": item.strip()[:60], "conflict_pattern": ""})

    return {
        "open_hooks": _clean_hooks(d.get("open_hooks"), resolved=False),
        "paid_off_hooks": _clean_hooks(d.get("paid_off_hooks"), resolved=True),
        "knowledge_gaps": kg,
        "relationships": _clean_str_map(d.get("relationships")),
        "prop_states": _clean_str_map(d.get("prop_states")),
        "episode_log": ep_log,
        "entity_graph": {"characters": eg_chars, "props": eg_props},
        "future_payoff_tree": fpt_out[:24],
        "trope_cooldown": tc_out[-8:],
    }


def merge_story_ledger(base_raw: Any, delta_raw: Any, *, episode_tag: str = "") -> dict[str, Any]:
    """把本集新产出的伏笔/回收/信息差/关系/道具增量安全合入项目因果账本。"""
    base = normalize_story_ledger(base_raw)
    delta = normalize_story_ledger(delta_raw)
    ep_tag = str(episode_tag or "").strip()

    paid = list(base["paid_off_hooks"])
    paid_setups = {x["setup"] for x in paid}
    paid_ids = {x["id"] for x in paid}
    resolved_keys: set[str] = set()
    for p in delta["paid_off_hooks"]:
        resolved_keys.add(p["id"])
        resolved_keys.add(p["setup"])
        if p["setup"] not in paid_setups:
            paid.append({**p, "resolved_ep": p.get("resolved_ep") or ep_tag})
            paid_setups.add(p["setup"])
            paid_ids.add(p["id"])

    open_hooks: list[dict[str, str]] = [
        h for h in base["open_hooks"]
        if h["id"] not in resolved_keys and h["setup"] not in resolved_keys
    ]
    open_setups = {h["setup"] for h in open_hooks}
    next_id = len(open_hooks) + len(paid) + 1
    for nh in delta["open_hooks"]:
        if nh["setup"] in open_setups or nh["setup"] in paid_setups:
            continue
        hid = nh["id"] if (nh["id"] and nh["id"] not in paid_ids) else f"H{next_id:02d}"
        next_id += 1
        open_hooks.append({
            "id": hid,
            "setup": nh["setup"],
            "planted_ep": nh.get("planted_ep") or ep_tag,
            "urgency": nh.get("urgency") or "normal",
        })
        open_setups.add(nh["setup"])

    kg = {k: {"knows": list(v["knows"]), "blind_to": list(v["blind_to"])} for k, v in base["knowledge_gaps"].items()}
    for ch, kv in delta["knowledge_gaps"].items():
        cur = kg.setdefault(ch, {"knows": [], "blind_to": []})
        for item in kv["knows"]:
            if item not in cur["knows"]:
                cur["knows"].append(item)
            if item in cur["blind_to"]:
                cur["blind_to"].remove(item)
        for item in kv["blind_to"]:
            if item not in cur["blind_to"] and item not in cur["knows"]:
                cur["blind_to"].append(item)
        cur["knows"] = cur["knows"][-10:]
        cur["blind_to"] = cur["blind_to"][-10:]

    rels = {**base["relationships"], **delta["relationships"]}
    props = {**base["prop_states"], **delta["prop_states"]}

    ep_log = list(base["episode_log"])
    for entry in delta["episode_log"]:
        tagged = f"{ep_tag}: {entry}" if (ep_tag and not entry.startswith(ep_tag)) else entry
        if tagged not in ep_log:
            ep_log.append(tagged)

    # 合并 StoryGraph 实体物理状态图谱
    eg_chars = {k: dict(v) for k, v in (base.get("entity_graph", {}).get("characters") or {}).items()}
    for ck, cv in (delta.get("entity_graph", {}).get("characters") or {}).items():
        merged_c = dict(eg_chars.get(ck) or {})
        merged_c.update({k: v for k, v in cv.items() if v})
        if ep_tag:
            merged_c["last_ep"] = ep_tag
        eg_chars[ck] = merged_c
    eg_props = {k: dict(v) for k, v in (base.get("entity_graph", {}).get("props") or {}).items()}
    for pk, pv in (delta.get("entity_graph", {}).get("props") or {}).items():
        merged_p = dict(eg_props.get(pk) or {})
        merged_p.update({k: v for k, v in pv.items() if v})
        if ep_tag:
            merged_p["last_ep"] = ep_tag
        eg_props[pk] = merged_p

    # 合并 DraMaze 未来伏笔倒推树（支持仅传 {"id": "FP01", "planted": true} 轻量回写或追加新规划）
    fpt_map: dict[str, dict[str, Any]] = {x["id"]: dict(x) for x in (base.get("future_payoff_tree") or [])}
    raw_fpt_delta = delta_raw.get("future_payoff_tree") if isinstance(delta_raw, dict) and isinstance(delta_raw.get("future_payoff_tree"), list) else []
    for item in raw_fpt_delta:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("id") or "").strip()[:24]
        if fid and fid in fpt_map:
            cur_fp = fpt_map[fid]
            if item.get("planted"):
                cur_fp["planted"] = True
                cur_fp["planted_ep"] = str(item.get("planted_ep") or ep_tag).strip()[:24]
            if str(item.get("required_clue") or "").strip():
                cur_fp["required_clue"] = str(item["required_clue"]).strip()[:200]
            if str(item.get("payoff") or "").strip():
                cur_fp["payoff"] = str(item["payoff"]).strip()[:200]
    for item in delta.get("future_payoff_tree") or []:
        fid = item["id"]
        if fid not in fpt_map:
            fpt_map[fid] = dict(item)

    # 合并 DraMaze 反转套路冷却队列
    trope_cd = list(base.get("trope_cooldown") or [])
    for item in delta.get("trope_cooldown") or []:
        row = dict(item)
        if ep_tag and not row.get("ep"):
            row["ep"] = ep_tag
        if row not in trope_cd:
            trope_cd.append(row)

    return normalize_story_ledger({
        "open_hooks": open_hooks,
        "paid_off_hooks": paid,
        "knowledge_gaps": kg,
        "relationships": rels,
        "prop_states": props,
        "episode_log": ep_log[-30:],
        "entity_graph": {"characters": eg_chars, "props": eg_props},
        "future_payoff_tree": list(fpt_map.values()),
        "trope_cooldown": trope_cd[-8:],
    })


def format_story_ledger_prompt(ledger_raw: Any, *, current_ep: int = 0) -> str:
    """将因果伏笔账本 + StoryGraph 实体图谱 + DraMaze 未来伏笔倒推树与套路冷却渲染为高信噪比编剧上下文。"""
    ld = normalize_story_ledger(ledger_raw)
    lines: list[str] = []
    if ld["episode_log"]:
        lines.append("【已播剧情因果线】\n" + "\n".join(f"- {x}" for x in ld["episode_log"][-6:]))
    if ld["open_hooks"]:
        lines.append(
            "【未回收伏笔（本集至少须推进或回收 1 条，并新埋 1~2 条结尾悬念）】\n"
            + "\n".join(
                f"- [{h['id']}/{h['urgency']}] {h['setup']}" + (f"（埋于 {h['planted_ep']}）" if h["planted_ep"] else "")
                for h in ld["open_hooks"][:12]
            )
        )
    # DraMaze 未来感知伏笔倒推树：提前 2~6 集提醒必须顺手埋下的草蛇灰线
    fpt = ld.get("future_payoff_tree") or []
    due_plants = [
        x for x in fpt
        if not x.get("planted") and (current_ep <= 0 or (int(x.get("must_plant_by_ep") or 1) - 2 <= current_ep <= int(x.get("target_ep") or 999)))
    ]
    if due_plants:
        lines.append(
            "【未来高潮伏笔倒推清单（DraMaze Backward Payoff Tree，本集需自然顺手埋下草蛇灰线）】\n"
            + "\n".join(
                f"- [{x['id']} 须于 EP{int(x['must_plant_by_ep']):02d} 前埋下 -> EP{int(x['target_ep']):02d} 回收] 必埋物证/细节：{x['required_clue']}（未来反转：{x['payoff']}）"
                for x in due_plants[:6]
            )
        )
    # DraMaze 近期套路冷却期：避免连着两三集重复同一种反转套路
    tcd = ld.get("trope_cooldown") or []
    if tcd:
        lines.append(
            "【近期已用反转套路冷却期（DraMaze 反套路疲劳，严禁重复近 2 集相同招式）】\n"
            + "\n".join(
                f"- {x.get('ep') or '近期'} 已用：{x.get('twist_type', '')}" + (f" / 冲突形态：{x['conflict_pattern']}" if x.get("conflict_pattern") else "")
                for x in tcd[-4:]
            )
        )
    # StoryGraph 实体物理状态图谱：生死/拘押/损毁道具硬约束
    eg = ld.get("entity_graph") or {}
    eg_lines: list[str] = []
    for ch, cst in list((eg.get("characters") or {}).items())[:14]:
        st_tag = cst.get("status", "alive")
        detail = "，".join(x for x in (cst.get("location"), cst.get("condition")) if x)
        eg_lines.append(f"- 人物「{ch}」状态={st_tag}" + (f"（{detail}）" if detail else ""))
    for pn, pst in list((eg.get("props") or {}).items())[:14]:
        p_tag = pst.get("status", "intact")
        holder = f"持有者={pst['holder']}" if pst.get("holder") else ""
        loc = f"位置={pst['location']}" if pst.get("location") else ""
        detail = "，".join(x for x in (holder, loc) if x)
        eg_lines.append(f"- 道具「{pn}」状态={p_tag}" + (f"（{detail}）" if detail else ""))
    if eg_lines:
        lines.append("【实体状态图谱（StoryGraph 连续性硬约束：已死人物不得复活出场、已毁道具不得完好复用）】\n" + "\n".join(eg_lines))
    if ld["knowledge_gaps"]:
        kg_lines = []
        for ch, kv in ld["knowledge_gaps"].items():
            seg = []
            if kv["knows"]:
                seg.append("已知: " + "；".join(kv["knows"][:4]))
            if kv["blind_to"]:
                seg.append("尚不知情: " + "；".join(kv["blind_to"][:4]))
            if seg:
                kg_lines.append(f"- {ch}（{' | '.join(seg)}）")
        if kg_lines:
            lines.append("【角色信息差矩阵（严禁让角色说出自己尚不知情的情报）】\n" + "\n".join(kg_lines))
    if ld["relationships"]:
        lines.append("【信任与恩怨状态】\n" + "\n".join(f"- {k}: {v}" for k, v in list(ld["relationships"].items())[:12]))
    if ld["prop_states"]:
        lines.append("【关键证物/道具物理流向】\n" + "\n".join(f"- {k}: {v}" for k, v in list(ld["prop_states"].items())[:12]))
    return "\n\n".join(lines)


def extract_episode_structure_fingerprint(
    prev_episode: dict[str, Any] | None,
    prev_shots: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """提取上一集结构指纹（开场手法/情绪弧线/场景/末场钩子），供编剧室强制反雷同。"""
    ep = prev_episode if isinstance(prev_episode, dict) else {}
    shots = list(prev_shots or [])
    wr = ep.get("writers_room_report") if isinstance(ep.get("writers_room_report"), dict) else {}
    emotions = [str(s.get("emotion") or "").strip() for s in shots if str(s.get("emotion") or "").strip()]
    locations = []
    for s in shots:
        loc = str(s.get("location") or "").strip()
        if loc and loc not in locations:
            locations.append(loc[:60])
    first_line = str(shots[0].get("dialogue") or shots[0].get("line") or "").strip() if shots else ""
    last_line = str(shots[-1].get("dialogue") or shots[-1].get("line") or "").strip() if shots else ""
    return {
        "prev_title": str(ep.get("title") or "").strip(),
        "prev_hook_3s": str(wr.get("hook_3s") or first_line)[:140],
        "prev_cliffhanger": str(wr.get("cliffhanger") or last_line)[:140],
        "prev_emotions": emotions[:8],
        "prev_locations": locations[:6],
    }


def extract_style_exemplars(
    prev_shots_groups: list[list[dict[str, Any]]] | None,
    *,
    limit: int = 6,
) -> list[str]:
    """从历史已拍高分集自动抽取锋利原声台词样本，作为全季文风一致性锚点。"""
    picks: list[str] = []
    seen: set[str] = set()
    for shots in prev_shots_groups or []:
        for s in shots or []:
            beats = s.get("beats") if isinstance(s.get("beats"), list) else [s]
            for b in beats:
                line = str(b.get("line") or b.get("dialogue") or "").strip()
                if not line:
                    continue
                n_u = _count_cn_units(line)
                if 6 <= n_u <= 20 and not any(p in line for p in AI_CLICHE_PATTERNS):
                    spk = str(b.get("speaker") or "").strip()
                    item = f"{spk}：「{line}」" if (spk and "：" not in line and ":" not in line) else f"「{line}」"
                    if item not in seen:
                        seen.add(item)
                        picks.append(item)
                if len(picks) >= limit:
                    return picks
    return picks


# =====================================================================
# 3) 分阶段多模型路由（支持 Gemini 深度思考 + 自动发现 OpenAI 兼容最新 Claude）
# =====================================================================
def _extract_json_obj(raw_text: str) -> dict[str, Any] | None:
    txt = (raw_text or "").strip()
    if not txt:
        return None
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    for cand in (txt, re.sub(r",\s*([}\]])", r"\1", txt)):
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    m = re.search(r"\{.*\}", txt, re.S)
    if m:
        body = m.group(0)
        for cand in (body, re.sub(r",\s*([}\]])", r"\1", body)):
            try:
                obj = json.loads(cand)
                if isinstance(obj, dict):
                    return obj
            except Exception:
                pass
    return None


def _compat_model_rank_key(model_id: str, family: str = "claude") -> tuple[int, tuple[int, ...], int, str]:
    """按语义版本号与家族阶梯动态排序 OpenAI 兼容网关模型（绝不硬编码死版本号）。"""
    low = (model_id or "").strip().lower()
    fam = (family or "claude").strip().lower()
    fam_hit = 1 if fam in low else 0
    nums = tuple(int(x) for x in re.findall(r"\d+", low)[:4]) or (0,)
    # Claude 家族内：opus > sonnet > haiku；通用家族内：reasoner/pro/max > chat/flash
    tier = 0
    if "claude" in low:
        if "opus" in low:
            tier = 30
        elif "sonnet" in low:
            tier = 25
        elif "haiku" in low:
            tier = 10
    elif "deepseek" in low:
        tier = 24 if ("r1" in low or "reason" in low) else 18
    elif "gpt" in low:
        tier = 20
    # 剔除 thinking/preview 日期长后缀略微降权（稳定别名为佳），但更高大版本永远排前
    pen = -1 if any(t in low for t in ("mini", "nano", "lite", "haiku")) else 0
    return (fam_hit, nums, tier + pen, low)


def discover_openai_compat_model(
    base_url: str,
    api_key: str,
    *,
    family: str = "claude",
    ttl_sec: float = 600.0,
    timeout: float = 10.0,
) -> str:
    """动态向 `{base_url}/models` 查询可用模型并按版本号选出指定家族（默认 Claude）最新最高档模型。"""
    u = (base_url or "").strip().rstrip("/")
    k = (api_key or "").strip()
    if not u or not k:
        return ""
    if not u.endswith("/models"):
        u = f"{u}/models"
    ck = f"{u}:{hashlib.sha256(k.encode('utf-8')).hexdigest()[:10]}"
    now = time.time()
    models: list[str] = []
    with _COMPAT_MODELS_LOCK:
        hit = _COMPAT_MODELS_CACHE.get(ck)
        if hit and (now - hit[0]) < max(10.0, float(ttl_sec)):
            models = list(hit[1])
    if not models:
        try:
            req = urllib.request.Request(u, headers={"Authorization": f"Bearer {k}", "User-Agent": "filmkit/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            models = [
                str(m.get("id") or "").strip()
                for m in (data.get("data") or [])
                if isinstance(m, dict) and str(m.get("id") or "").strip()
            ]
            if models:
                with _COMPAT_MODELS_LOCK:
                    _COMPAT_MODELS_CACHE[ck] = (now, list(models))
        except Exception:
            return ""
    if not models:
        return ""
    # 过滤非对话模型（embedding / tts / whisper / image / video）
    bad = ("embed", "whisper", "tts", "dall-e", "flux", "midjourney", "sora", "kling", "seedance", "rerank")
    chat_mods = [m for m in models if not any(b in m.lower() for b in bad)]
    pool = chat_mods or models
    fam = (family or "claude").strip().lower()
    fam_pool = [m for m in pool if fam in m.lower()] or pool
    fam_pool.sort(key=lambda m: _compat_model_rank_key(m, fam), reverse=True)
    return fam_pool[0]


def resolve_stage_route(stage: str, settings: dict[str, Any] | None = None) -> dict[str, str]:
    """按编剧阶段解析路由：文学/对白/角色飙戏/活人润色阶段统一走独立中文文学网关（如 Claude / DeepSeek），结构与分镜走主模型。"""
    st = settings or {}
    stg = stage if stage in WRITERS_ROOM_STAGES else "architect"
    cfg_stg = "critic" if stg == "blind_attribution" else ("dialogue" if stg in _LITERARY_VOICE_STAGES else stg)
    main_provider = str(st.get("llm_provider") or "gemini").strip().lower()
    stage_model = str(st.get(f"writers_room_{cfg_stg}_model") or "").strip()

    if stg in _LITERARY_VOICE_STAGES:
        d_base = str(
            st.get("writers_room_dialogue_base_url")
            or os.environ.get("FILMKIT_DIALOGUE_LLM_BASE_URL")
            or os.environ.get("ONEAPI_BASE_URL")
            or ""
        ).strip()
        d_key = str(
            st.get("writers_room_dialogue_api_key")
            or os.environ.get("FILMKIT_DIALOGUE_LLM_API_KEY")
            or os.environ.get("ONEAPI_API_KEY")
            or ""
        ).strip()
        d_mod = stage_model or str(os.environ.get("FILMKIT_DIALOGUE_LLM_MODEL") or "").strip()
        if d_base and d_key:
            eff_mod = d_mod
            if not eff_mod or eff_mod.lower() in ("auto", "auto:claude", "claude:latest"):
                eff_mod = discover_openai_compat_model(d_base, d_key, family="claude") or "claude-sonnet-4-6"
            elif eff_mod.lower().startswith("auto:"):
                fam = eff_mod.split(":", 1)[1].strip() or "claude"
                eff_mod = discover_openai_compat_model(d_base, d_key, family=fam) or eff_mod
            return {"provider": "openai_compat", "base_url": d_base, "api_key": d_key, "model": eff_mod, "stage": stg}
        if d_mod and main_provider == "openai_compat":
            mb = str(st.get("llm_base_url") or "").strip()
            mk = str(st.get("llm_api_key") or "").strip()
            eff_mod = d_mod
            if eff_mod.lower().startswith("auto:") and mb and mk:
                eff_mod = discover_openai_compat_model(mb, mk, family=eff_mod.split(":", 1)[1].strip() or "claude") or eff_mod
            return {"provider": "openai_compat", "base_url": mb, "api_key": mk, "model": eff_mod, "stage": stg}

    if main_provider == "openai_compat" and str(st.get("llm_base_url") or "").strip() and str(st.get("llm_api_key") or "").strip():
        mb = str(st.get("llm_base_url") or "").strip()
        mk = str(st.get("llm_api_key") or "").strip()
        eff_mod = stage_model or str(st.get("llm_model") or "").strip()
        if not eff_mod or eff_mod.lower().startswith("auto"):
            fam = eff_mod.split(":", 1)[1].strip() if ":" in eff_mod else "claude"
            eff_mod = discover_openai_compat_model(mb, mk, family=fam) or "gpt-4o"
        return {"provider": "openai_compat", "base_url": mb, "api_key": mk, "model": eff_mod, "stage": stg}

    role = "breakdown" if stg == "director" else "script"
    explicit = stage_model or str(st.get("gemini_model") or "").strip()
    return {"provider": "gemini", "role": role, "model": explicit, "stage": stg}


def _call_openai_compat_text(
    base_url: str,
    api_key: str,
    model: str,
    prompt: str,
    *,
    temperature: float = 0.6,
    timeout: int = 150,
    system_prompt: str = "",
) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    sys_msg = system_prompt or "你是顶级华语爆款影视编剧室专家。请严格只输出有效 JSON 对象，不要附加 markdown 围栏或解释文字。"
    payload = {
        "model": model,
        "temperature": float(temperature),
        "messages": [
            {"role": "system", "content": sys_msg},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "User-Agent": "filmkit/1.0"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError("OpenAI 兼容编剧接口未返回候选文本")
    return str(((choices[0].get("message") or {}).get("content")) or "").strip()


def _call_gemini_stage_text(
    prompt: str,
    *,
    role: str = "script",
    explicit_model: str = "",
    temperature: float = 0.65,
    enable_thinking: bool = True,
    thinking_budget: int = 4096,
    timeout: int = 180,
    json_mode: bool = True,
) -> tuple[str, str]:
    key = gs._api_key()
    api_base = os.environ.get("GEMINI_API_BASE", "")
    proxy_secret = os.environ.get("GEMINI_PROXY_SECRET", "")
    models = gm.rank_reasoning_models(
        key, explicit=explicit_model, role=role, api_base=api_base, proxy_secret=proxy_secret,
    )
    last_err: Exception | None = None
    for model in models[:4]:
        gen_cfg: dict[str, Any] = {
            "temperature": float(temperature),
            "maxOutputTokens": 16384,
        }
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        use_think = bool(
            enable_thinking
            and thinking_budget > 0
            and any(k in model.lower() for k in ("gemini-4", "gemini-2.5", "gemini-3", "carbon", "neon"))
        )
        if use_think:
            gen_cfg["thinkingConfig"] = {"thinkingBudget": int(thinking_budget)}
        payload = {"contents": [{"parts": [{"text": prompt}]}], "generationConfig": gen_cfg}
        url = f"{gs.api_root()}/models/{model}:generateContent"
        try:
            resp = gs._request_json(url, key, payload=payload, timeout=timeout)
            text = gm.extract_gemini_text(resp)
            if text:
                return model, text
        except RuntimeError as exc:
            last_err = exc
            code = getattr(exc, "status_code", None)
            if code == 400 and ("thinking" in str(exc).lower() or "maxoutputtokens" in str(exc).lower()):
                gen_cfg.pop("thinkingConfig", None)
                if "maxoutputtokens" in str(exc).lower():
                    gen_cfg["maxOutputTokens"] = 8192
                try:
                    resp = gs._request_json(url, key, payload=payload, timeout=timeout)
                    text = gm.extract_gemini_text(resp)
                    if text:
                        return model, text
                except Exception as exc2:
                    last_err = exc2
                    continue
            if code in (404, 429, 500, 502, 503, 504) or getattr(exc, "retryable", False):
                continue
            raise
    if last_err:
        raise last_err
    raise RuntimeError("未找到可用的 Gemini 编剧推理模型")


def invoke_stage_text(
    stage: str,
    prompt: str,
    settings: dict[str, Any] | None = None,
    *,
    system_prompt: str = "",
    temperature: float = 0.80,
    llm_caller: StageLLMCaller | None = None,
    timeout: int = 180,
) -> tuple[str, str]:
    """零 JSON 束缚自由文学创作通道（供 DSR 自由散文剧本与 IBSEN 角色分身即兴飙戏使用）。"""
    st = settings or {}
    if llm_caller is not None:
        return f"custom:{stage}", str(llm_caller(stage, prompt, st) or "").strip()
    route = resolve_stage_route(stage, st)
    if route["provider"] == "openai_compat":
        txt = _call_openai_compat_text(
            route["base_url"], route["api_key"], route["model"], prompt,
            temperature=float(temperature), timeout=timeout,
            system_prompt=system_prompt or "你是华语顶级电视剧编剧与台词大师。请直接用纯文学中文自由创作，严禁输出任何 JSON 或工程字段。",
        )
        return f"openai:{route['model']}", txt
    want_think = bool(st.get("writers_room_thinking", True)) and stage == "prose_draft"
    mod, txt = _call_gemini_stage_text(
        prompt,
        role=route.get("role") or "script",
        explicit_model=route.get("model") or "",
        temperature=float(temperature),
        enable_thinking=want_think,
        thinking_budget=2048 if want_think else 0,
        timeout=timeout,
        json_mode=False,
    )
    return mod, str(txt or "").strip()


def invoke_stage_json(
    stage: str,
    prompt: str,
    settings: dict[str, Any] | None = None,
    *,
    temperature: float = 0.65,
    llm_caller: StageLLMCaller | None = None,
    timeout: int = 180,
    max_parse_retries: int = 1,
) -> tuple[str, dict[str, Any] | None]:
    """按阶段路由调用 LLM 并安全解析 JSON 对象（解析失败/偶发截断自动降温重试 1 次），返回 (model_used, parsed_dict)。"""
    st = settings or {}
    cur_prompt = prompt
    cur_temp = float(temperature)
    last_mod = ""
    for attempt in range(max(0, int(max_parse_retries)) + 1):
        if llm_caller is not None:
            raw = llm_caller(stage, cur_prompt, st)
            last_mod = f"custom:{stage}"
        else:
            route = resolve_stage_route(stage, st)
            if route["provider"] == "openai_compat":
                raw = _call_openai_compat_text(
                    route["base_url"], route["api_key"], route["model"], cur_prompt,
                    temperature=cur_temp, timeout=timeout,
                )
                last_mod = f"openai:{route['model']}"
            else:
                want_think = bool(st.get("writers_room_thinking", True)) and stage in ("architect", "dialogue", "critic") and attempt == 0
                budget = 4096 if stage in ("architect", "critic") else 2048
                last_mod, raw = _call_gemini_stage_text(
                    cur_prompt,
                    role=route.get("role") or "script",
                    explicit_model=route.get("model") or "",
                    temperature=cur_temp,
                    enable_thinking=want_think,
                    thinking_budget=budget,
                    timeout=timeout,
                )
        parsed = _extract_json_obj(raw)
        if parsed is not None:
            return last_mod, parsed
        cur_temp = max(0.2, cur_temp - 0.25)
        cur_prompt = (
            prompt
            + "\n\n【格式修正重试】上次输出 JSON 语法损坏或被截断！请大幅精简非核心说明字数（字符串内引号一律改用中文书名号或「」严禁使用未转义英文双引号），确保完整闭合返回合法紧凑 JSON 对象！"
        )
    return last_mod, None


def _dump_full_json(obj: Any, *, max_chars: int = 32000) -> str:
    """完整序列化剧本供裁判/改稿/导演审阅（严禁 5K 截断导致尾场丢失）。"""
    txt = json.dumps(obj, ensure_ascii=False)
    if len(txt) <= max_chars:
        return txt
    # 极端超长时优先精简非关键说明字段，绝不拦腰截断末尾场次
    if isinstance(obj, dict) and isinstance(obj.get("scenes"), list):
        slim = {
            k: v for k, v in obj.items() if k != "scenes"
        }
        slim["scenes"] = [
            {
                "scene_idx": sc.get("scene_idx"),
                "location": str(sc.get("location") or "")[:120],
                "cast": sc.get("cast") or [],
                "emotion": sc.get("emotion") or "",
                "conflict": str(sc.get("conflict") or "")[:140],
                "twist": str(sc.get("twist") or "")[:140],
                "spatial_state": sc.get("spatial_state") if isinstance(sc.get("spatial_state"), dict) else {},
                "sound_cue": str(sc.get("sound_cue") or "")[:120],
                "beats": [
                    {
                        "at": b.get("at"),
                        "speaker": b.get("speaker") or "",
                        "objective": str(b.get("objective") or "")[:90],
                        "subtext": str(b.get("subtext") or "")[:100],
                        "physical_tell": str(b.get("physical_tell") or "")[:120],
                        "line": str(b.get("line") or ""),
                        "tone": str(b.get("tone") or "")[:40],
                        "eyeline_hint": str(b.get("eyeline_hint") or ""),
                    }
                    for b in (sc.get("beats") or []) if isinstance(b, dict)
                ],
            }
            for sc in obj["scenes"] if isinstance(sc, dict)
        ]
        return json.dumps(slim, ensure_ascii=False)[:max_chars]
    return txt[:max_chars]


# =====================================================================
# 4) 确定性硬检 + 独立演员围读口语/信息差体检（Table-Read Audit）
# =====================================================================
def _count_cn_units(text: str) -> int:
    s = re.sub(r"^[^：:]{1,8}[：:]", "", str(text or "").strip())
    return len(re.findall(r"[\u4e00-\u9fff]|[A-Za-z0-9]+", s))


def audit_actor_table_read(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    story_ledger: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """独立演员围读试戏体检：检出跨角色声音坍塌、单场口播字数超载（15s 念不完）与盲区信息穿帮。"""
    scenes = list(draft.get("scenes") or [])
    issues: list[dict[str, Any]] = []
    speaker_lens: dict[str, list[int]] = {}
    ld = normalize_story_ledger(story_ledger)
    blind_map = {k: list(v.get("blind_to") or []) for k, v in ld["knowledge_gaps"].items()}

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        scene_spoken_chars = 0
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            line = str(b.get("line") or b.get("dialogue") or "").strip()
            spk = str(b.get("speaker") or "").strip()
            if not line:
                continue
            n_u = _count_cn_units(line)
            scene_spoken_chars += n_u
            if spk:
                speaker_lens.setdefault(spk, []).append(n_u)
                # 盲区信息差硬检：若角色台词同时命中其 blind_to 条目中的核心实词，触发预警
                for blind_fact in blind_map.get(spk) or []:
                    kws = [w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", blind_fact) if w not in ("自己", "他们", "究竟", "真正", "是否", "已经", "如何")]
                    hits = [kw for kw in set(kws) if kw in line]
                    if len(hits) >= 2:
                        issues.append({
                            "severity": "warn", "category": "continuity_payoff", "scene_idx": s_idx,
                            "issue": f"第 {s_idx} 场角色「{spk}」疑似越界说出尚不知情的情报（命中盲区词：{'/'.join(hits[:3])}）",
                            "rewrite_directive": f"严守信息差：角色「{spk}」尚不知「{blind_fact[:36]}」，改为基于其肉眼可见异象的试探句",
                        })
        # MiniMax-H3 单场最长 15.08s：通过控制单场开口拍数 <= 3 拍（24~48 字完整自然人话 + 留白/双人同框互动）保证从容语速，绝不把台词砍成谜语短词
        spoken_beats_in_scene = sum(
            1 for b in (sc.get("beats") or [])
            if isinstance(b, dict) and str(b.get("line") or b.get("dialogue") or "").strip()
        )
        if scene_spoken_chars > 52 or spoken_beats_in_scene >= 4:
            issues.append({
                "severity": "warn", "category": "pacing_density", "scene_idx": s_idx,
                "issue": f"第 {s_idx} 场对白共 {scene_spoken_chars} 字 / {spoken_beats_in_scene} 句开口，超出 15 秒电影从容节奏上限（目标 24~48 字、每场最多 2~3 句开口）",
                "rewrite_directive": "减少单场切镜与说话轮次（每场只排 2~3 拍），写出 12~24 字信息清晰完整的自然人话并留出 1 拍双人互动或无声破防反应，控制单场总字数 <= 48 字",
            })

    # 跨角色句长同质化（Voice Collapse）检测：至少 3 位角色且每人 >=2 句时，若均值极差 < 1.2 字提示语态趋同
    multi_spk = {k: (sum(v) / len(v)) for k, v in speaker_lens.items() if len(v) >= 2}
    if len(multi_spk) >= 3:
        spread = max(multi_spk.values()) - min(multi_spk.values())
        if spread < 1.2:
            issues.append({
                "severity": "warn", "category": "character_voice", "scene_idx": 0,
                "issue": f"跨角色台词平均句长极差仅 {spread:.1f} 字，存在声音坍塌（全员同一节奏播音腔）风险",
                "rewrite_directive": "拉开角色句法差距：行动派压至 5-10 字短急句，谋略派用冷静反问，油滑派加打断与急促求饶句",
            })
    return issues


_COMMON_CN_SURNAMES = (
    "陈李张刘王杨黄赵周吴徐孙胡朱高林何郭马罗梁宋郑谢韩唐冯于董萧程曹袁邓许傅沈曾彭吕苏卢蒋蔡贾丁魏薛叶阎余潘杜戴夏钟汪田任姜范方石姚谭廖邹熊金陆郝孔白崔康毛邱秦江史顾侯邵孟龙万段雷钱汤尹黎易常武乔贺赖龚文"
)
_MYSTERY_TITLE_RE = re.compile(rf"([{_COMMON_CN_SURNAMES}])(?:董|总|局|厅|书记|老板|会长|行长|院|爷)")
_GADGET_HALLUCINATION_CN_RE = re.compile(
    r"(?:执法记录仪|领夹录音|微型摄像|微型录音|隐藏录音|对讲机|body[- ]?cam|walkie[- ]?talkie|lapel\s+(?:camera|recorder))",
    re.IGNORECASE,
)


def audit_narrative_watchability(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    story_ledger: dict[str, Any] | None = None,
    genre: str = "",
) -> list[dict[str, Any]]:
    """叙事观赏性四大硬检（根治「一人一句轮流报幕」「半截电报谜语短词」「末场天降神秘大佬」「保安对讲机违和道具」）：
    1) 反轮流报幕（Anti-Turn-Taking Roulette）：全集 >=6 句开口却 0 次同一角色连续追击（100% A->B->C->D 轮换），告警要求加入主角 2~3 拍连续剥皮反杀段与双人同框交锋；
    2) 反电报谜语短词（Anti-Cryptic-Telegraph）：全集 >=5 句开口且均长 <9.5 字，告警要求恢复 12~24 字信息清楚、前因后果完整的自然人话；
    3) 防末场天降未铺垫大佬（Unintroduced Last-Act Mystery Title）：末场首次冒出前文/人物表/账本均未提及的「陈董/王总」等神秘称谓；
    4) 防违和电子小道具幻觉（Anti-Gadget Hallucination）：非警匪/军事剧编造执法记录仪、领夹录音、对讲机等易被视频模型画成黑砖对讲机的词。
    """
    issues: list[dict[str, Any]] = []
    scenes = [s for s in (draft.get("scenes") or []) if isinstance(s, dict)]
    if not scenes:
        return issues

    spk_seq: list[str] = []
    line_lens: list[int] = []
    is_tactical_genre = any(k in str(genre or "").lower() for k in ("刑侦", "警匪", "军事", "特种", "谍战", "police", "military", "tactical"))

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            spk = str(b.get("speaker") or "").strip()
            line = str(b.get("line") or b.get("dialogue") or "").strip()
            tell = str(b.get("physical_tell") or b.get("action") or "").strip()
            if line:
                n_u = _count_cn_units(line)
                if n_u > 0:
                    line_lens.append(n_u)
                if spk:
                    spk_seq.append(spk)
            if not is_tactical_genre:
                m_gad = _GADGET_HALLUCINATION_CN_RE.search(f"{tell} {line}")
                if m_gad:
                    issues.append({
                        "severity": "warn",
                        "category": "causality",
                        "scene_idx": s_idx,
                        "issue": f"第 {s_idx} 场出现易诱发视频模型生成保安黑对讲机幻觉的违和道具「{m_gad.group(0)}」",
                        "rewrite_directive": "改为符合剧情身份的实体纸质/物件证据（如加盖钢印的公证书、不动产证、银行流水回单、竹简官印），严禁使用执法记录仪/领夹录音/对讲机",
                    })

    # 1) 一人一句机械轮流报幕检测
    if len(spk_seq) >= 6:
        consecutive_same = sum(1 for a, b in zip(spk_seq, spk_seq[1:]) if a == b)
        if consecutive_same == 0:
            issues.append({
                "severity": "warn",
                "category": "pacing_density",
                "scene_idx": 0,
                "issue": f"全集 {len(spk_seq)} 句台词呈 100% 机械「一人一句轮流报幕」（零同一角色连续追击段），缺乏主次压迫感与观赏爽感",
                "rewrite_directive": "打破 A->B->C->D 轮流点名：在高潮反杀段安排主角连续 2~3 拍层层剥皮追击（如先亮物证、再揭底牌、最后封死退路），穿插双人同框互动（two_shot）与对手哑口无言的纯沉默破防反应镜",
            })

    # 2) 电报谜语碎词检测
    if len(line_lens) >= 5:
        avg_len = sum(line_lens) / len(line_lens)
        if avg_len < 9.5:
            issues.append({
                "severity": "warn",
                "category": "causality",
                "scene_idx": 0,
                "issue": f"全集台词平均句长仅 {avg_len:.1f} 字，碎成半截电报谜语，观众难以听懂前因后果与爽点筹码",
                "rewrite_directive": "写出 12~24 字信息完整、筹码与因果一听就懂的饱满活人台词，通过每场只排 2~3 拍来保证从容语速，严禁为凑字数把完整句子砍成谜语短词",
            })

    # 3) 末场天降零铺垫大佬称谓检测（如末场突然冒出「陈董」）
    if len(scenes) >= 2:
        known_corpus = json.dumps(characters or [], ensure_ascii=False) + " " + json.dumps(story_ledger or {}, ensure_ascii=False)
        known_corpus += " " + json.dumps(scenes[:-1], ensure_ascii=False)
        last_sc = scenes[-1]
        last_idx = int(last_sc.get("scene_idx") or len(scenes))
        last_lines = " ".join(
            str(b.get("line") or b.get("dialogue") or "")
            for b in (last_sc.get("beats") or []) if isinstance(b, dict)
        )
        seen_titles: set[str] = set()
        for m_t in _MYSTERY_TITLE_RE.finditer(last_lines):
            title_tok = m_t.group(0)
            surname = m_t.group(1)
            if title_tok in seen_titles:
                continue
            seen_titles.add(title_tok)
            if title_tok not in known_corpus and not any(str(c.get("name") or "").startswith(surname) for c in (characters or []) if isinstance(c, dict)):
                issues.append({
                    "severity": "warn",
                    "category": "causality",
                    "scene_idx": last_idx,
                    "issue": f"末场（第 {last_idx} 场）台词突然冒出前文零铺垫的陌生称谓「{title_tok}」，观众不知其身份，高潮反转悬空",
                    "rewrite_directive": f"若高潮涉及「{title_tok}」，必须在第 1 场提前铺垫其收购/裁决身份与筹码；否则直接改为由主角本人或已出场角色亮出实名产权/公证底牌完成绝杀",
                })

    return issues


_TRAVEL_VERBS: tuple[str, ...] = (
    "赶", "冲", "跑", "绕", "潜", "撤", "奔", "推门", "跨", "折返",
    "尾随", "押", "带", "移", "步", "进入", "走出", "回到", "抵达",
    "翻墙", "穿过", "退入", "转入", "追至", "奔至", "赶至", "绕行",
)
_LOC_STOP_WORDS: tuple[str, ...] = ("夜", "晨", "昏暗", "火光", "微光", "内", "外", "中", "里", "旁", "处", "侧")


def _loc_core_tokens(loc: str) -> set[str]:
    s = re.sub(r"[\s,，。、；;：:()（）\[\]【】\-—]+", "", str(loc or "").strip().lower())
    for sw in _LOC_STOP_WORDS:
        s = s.replace(sw, "")
    if not s:
        return set()
    toks: set[str] = set()
    for en in re.findall(r"[a-z0-9]{2,}", s):
        toks.add(en)
    for zh in re.findall(r"[\u4e00-\u9fff]+", s):
        if len(zh) <= 2:
            toks.add(zh)
        else:
            for i in range(len(zh) - 1):
                toks.add(zh[i : i + 2])
    return toks


def _locations_match(loc_a: str, loc_b: str) -> bool:
    a, b = str(loc_a or "").strip().lower(), str(loc_b or "").strip().lower()
    if not a or not b:
        return True
    if a == b or a in b or b in a:
        return True
    ta, tb = _loc_core_tokens(a), _loc_core_tokens(b)
    if not ta or not tb:
        return True
    return len(ta & tb) > 0


def audit_spatial_blocking(draft: dict[str, Any]) -> dict[str, Any]:
    """跨场空间动线与物理移动一致性硬追踪：杜绝角色在相邻两场间无过渡瞬移穿帮。"""
    scenes = list(draft.get("scenes") or [])
    last_pos: dict[str, tuple[int, str]] = {}
    trails: dict[str, list[dict[str, Any]]] = {}
    teleports: list[dict[str, Any]] = []
    findings: list[dict[str, Any]] = []
    covered_scenes = 0

    for si, sc in enumerate(scenes, 1):
        if not isinstance(sc, dict):
            continue
        s_idx = int(sc.get("scene_idx") or si)
        sp_raw = sc.get("spatial_state")
        if not isinstance(sp_raw, dict) or not sp_raw:
            continue
        covered_scenes += 1
        phys_logic = str(sc.get("physical_logic") or "").strip()
        beats_list = [b for b in (sc.get("beats") or []) if isinstance(b, dict)]
        first_beat_blob = " ".join(
            str(beats_list[0].get(k) or "") for k in ("physical_tell", "action", "line")
        ) if beats_list else ""
        scene_context_blob = f"{phys_logic} {first_beat_blob}"

        for raw_ch, raw_st in sp_raw.items():
            ch = str(raw_ch or "").strip()
            if not ch:
                continue
            if isinstance(raw_st, dict):
                st_loc = str(raw_st.get("start") or raw_st.get("from") or sc.get("location") or "").strip()
                ed_loc = str(raw_st.get("end") or raw_st.get("to") or st_loc).strip()
                reason = str(raw_st.get("transition_reason") or raw_st.get("travel") or "").strip()
            else:
                st_loc = str(raw_st or "").strip()
                ed_loc = st_loc
                reason = ""
            if not st_loc and not ed_loc:
                continue

            trails.setdefault(ch, []).append({
                "scene_idx": s_idx,
                "start": st_loc,
                "end": ed_loc or st_loc,
                "transition_reason": reason,
            })

            if ch in last_pos:
                prev_sidx, prev_end = last_pos[ch]
                if not _locations_match(prev_end, st_loc):
                    explained_in_reason = len(re.sub(r"[\s，。、；;：:\-]+", "", reason)) >= 4
                    explained_in_context = (
                        ch in scene_context_blob and any(v in scene_context_blob for v in _TRAVEL_VERBS)
                    )
                    if not explained_in_reason and not explained_in_context:
                        tp = {
                            "character": ch,
                            "from_scene": prev_sidx,
                            "from_location": prev_end,
                            "to_scene": s_idx,
                            "to_location": st_loc,
                        }
                        teleports.append(tp)
                        findings.append({
                            "severity": "error",
                            "category": "causality",
                            "code": "spatial_teleport",
                            "scene_idx": s_idx,
                            "issue": (
                                f"第 {s_idx} 场角色「{ch}」发生跨场空间瞬移穿帮："
                                f"第 {prev_sidx} 场结束位于「{prev_end}」，本场起手直接出现在「{st_loc}」且缺少物理移动动因"
                            ),
                            "rewrite_directive": (
                                f"补齐「{ch}」从「{prev_end}」移动到「{st_loc}」的物理路线、时间差或引开守卫动因，"
                                f"并写入第 {s_idx} 场的 spatial_state.{ch}.transition_reason 与首拍动作"
                            ),
                        })

            last_pos[ch] = (s_idx, ed_loc or st_loc)

    return {
        "passed": len(teleports) == 0,
        "tracked_characters": len(trails),
        "scene_coverage": covered_scenes,
        "total_scenes": len(scenes),
        "teleports": teleports,
        "trails": trails,
        "findings": findings,
    }


def _deterministic_blind_guess(
    items: list[dict[str, Any]],
    speaker_pool: list[str],
    characters: list[dict[str, Any]] | None,
) -> dict[str, tuple[str, str]]:
    """离线确定性声线特征匹配（按语态卡句长/标点/标杆词干/禁词盲猜说话人）。"""
    vc_map: dict[str, dict[str, Any]] = {}
    for ch in characters or []:
        if not isinstance(ch, dict):
            continue
        cn = str(ch.get("name") or "").strip()
        if cn:
            vc_map[cn] = normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))

    # 为每位角色预抽特征（标杆句词干、句法偏好、禁词）
    profiles: dict[str, dict[str, Any]] = {}
    for spk in speaker_pool:
        vc = vc_map.get(spk) or _empty_voice_card()
        anchor_toks = set(lb._tokenize_mixed(" ".join(vc["anchor_lines"])))
        motive_toks = set(lb._tokenize_mixed(f"{vc['secret_motive']} {vc['deflection_tactic']}"))
        syn = vc["speech_syntax"]
        profiles[spk] = {
            "anchor_toks": anchor_toks,
            "motive_toks": motive_toks,
            "forbids": list(vc["forbidden_words"]),
            "wants_question": any(k in syn for k in ("反问", "质问", "问句", "?")),
            "wants_short": any(k in syn for k in ("短", "急", "断喝", "硬", "干脆", "少废话")),
            "wants_exclaim": any(k in syn for k in ("命令", "暴躁", "狠", "喝", "吼", "压迫")),
            "wants_plead": any(k in syn for k in ("求饶", "油滑", "狡辩", "慌", "讨好", "结巴")),
            "has_card": has_voice_card_content(vc),
        }

    guesses: dict[str, tuple[str, str]] = {}
    for it in items:
        line = it["line"]
        l_toks = set(lb._tokenize_mixed(line))
        n_u = _count_cn_units(line)
        best_spk = speaker_pool[0]
        best_sc = -1e9
        best_why = "语态特征匹配"
        for spk in speaker_pool:
            pf = profiles[spk]
            sc = 0.0
            why_parts: list[str] = []
            for fw in pf["forbids"]:
                if fw and fw in line:
                    sc -= 5.0
            ov_a = len(l_toks & pf["anchor_toks"])
            if ov_a:
                sc += ov_a * 2.8
                why_parts.append(f"命中标杆语感({ov_a})")
            ov_m = len(l_toks & pf["motive_toks"])
            if ov_m:
                sc += ov_m * 1.4
            if pf["wants_question"] and ("？" in line or "?" in line or any(w in line for w in ("怎", "哪来", "何", "岂", "吗"))):
                sc += 2.2
                why_parts.append("反问句法")
            if pf["wants_short"] and n_u <= 10:
                sc += 1.6
                why_parts.append("极短硬句")
            if pf["wants_exclaim"] and ("！" in line or "!" in line or any(w in line for w in ("滚", "住手", "军法", "拿", "闭嘴", "死"))):
                sc += 2.0
                why_parts.append("强压迫命令口吻")
            if pf["wants_plead"] and any(w in line for w in ("大人", "小的", "饶", "真不是", "冤枉", "求")):
                sc += 2.4
                why_parts.append("油滑求饶口吻")
            # 稳定微小次序打散避免完全并列偏置
            if sc > best_sc:
                best_sc = sc
                best_spk = spk
                best_why = "、".join(why_parts) or "句法节奏匹配"
        guesses[it["id"]] = (best_spk, best_why)
    return guesses


def run_blind_line_attribution(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
    llm_caller: StageLLMCaller | None = None,
    min_accuracy: float = 0.80,
    use_llm: bool = True,
) -> dict[str, Any]:
    """独立盲测去角色名台词归因（Blind Line Attribution Test · Anti-Voice-Collapse）。

    剥离所有说话人名字与场次提示，随机打乱全部台词并编号 L01..LN，让独立评测者仅凭口吻、句法节奏与
    机械人物语态卡反推每句是谁说的。若归因准确率 < min_accuracy（默认 80%），说明存在声音坍塌，
    自动输出混淆角色对与精准台词重写指令打回对白医生。
    """
    raw_lines: list[dict[str, Any]] = []
    for si, sc in enumerate(draft.get("scenes") or [], 1):
        if not isinstance(sc, dict):
            continue
        s_idx = int(sc.get("scene_idx") or si)
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            spk = str(b.get("speaker") or "").strip()
            line = str(b.get("line") or b.get("dialogue") or "").strip()
            if spk and _count_cn_units(line) >= 3:
                raw_lines.append({"scene_idx": s_idx, "speaker": spk, "line": line})

    actual_speakers = list(dict.fromkeys(x["speaker"] for x in raw_lines))
    if len(raw_lines) < 4 or len(actual_speakers) < 2:
        return {
            "skipped": True,
            "reason": "对白句数不足 4 句或说话角色少于 2 位，跳过盲测归因",
            "method": "skipped",
            "accuracy": 1.0,
            "min_accuracy": float(min_accuracy),
            "passed": True,
            "total_lines": len(raw_lines),
            "correct_lines": len(raw_lines),
            "per_character": {},
            "confused": [],
            "findings": [],
        }

    # 确定性洗牌并匿名编号 L01..LN（保证测试与复现完全一致）
    seed_hex = hashlib.sha256(
        json.dumps([x["line"] for x in raw_lines], ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:12]
    rng = random.Random(int(seed_hex, 16))
    shuffled = list(raw_lines)
    rng.shuffle(shuffled)
    items: list[dict[str, Any]] = []
    for idx, x in enumerate(shuffled, 1):
        items.append({"id": f"L{idx:02d}", **x})

    char_names = [str(c.get("name") or "").strip() for c in (characters or []) if isinstance(c, dict) and str(c.get("name") or "").strip()]
    speaker_pool = list(dict.fromkeys(actual_speakers + char_names))
    guessed_map: dict[str, tuple[str, str]] = {}
    method = "deterministic"
    model_used = ""

    if use_llm:
        vc_block = format_voice_cards_prompt(characters)
        anon_lines = "\n".join(f"- {it['id']}: 「{it['line']}」" for it in items)
        prompt = (
            "你是独立剧本盲测声音鉴定师（Blind Line Attribution Evaluator）。\n"
            "下方是一组已剥离角色名、打乱顺序的中文台词。请严格且仅凭「人物机械语态卡、句法长短、口癖压迫感与潜台词立场」，"
            "逐句盲猜每一句台词属于哪一位候选角色！不要臆造候选列表外的名字。\n\n"
            f"候选角色列表：{', '.join(speaker_pool)}\n"
            f"角色机械语态卡：\n{vc_block}\n\n"
            f"匿名打乱台词列表（共 {len(items)} 句）：\n{anon_lines}\n\n"
            "严格返回紧凑 JSON（不要 markdown 围栏）：\n"
            "{\n"
            '  "guesses": [\n'
            '    {"id": "L01", "speaker": "候选角色名之一", "reason": "8字内依据"}\n'
            "  ]\n"
            "}\n"
        )
        try:
            m_ba, parsed = invoke_stage_json(
                "blind_attribution",
                prompt,
                settings,
                temperature=0.1,
                llm_caller=llm_caller,
                timeout=90,
                max_parse_retries=0,
            )
            model_used = m_ba
            if isinstance(parsed, dict) and parsed.get("guesses") is not None:
                raw_g = parsed["guesses"]
                if isinstance(raw_g, dict):
                    for lid, val in raw_g.items():
                        guessed_map[str(lid).strip().upper()] = (str(val or "").strip(), "")
                elif isinstance(raw_g, list):
                    for g in raw_g:
                        if isinstance(g, dict) and g.get("id"):
                            guessed_map[str(g["id"]).strip().upper()] = (
                                str(g.get("speaker") or "").strip(),
                                str(g.get("reason") or "").strip()[:40],
                            )
                if len(guessed_map) >= max(2, len(items) // 2):
                    method = "llm"
                else:
                    guessed_map = {}
            elif llm_caller is not None:
                # 兼容旧版自定义 mock llm_caller（未实现 blind_attribution 阶段时优雅跳过）
                return {
                    "skipped": True,
                    "reason": "自定义模型桩未返回盲测归因 guesses 字段，已优雅跳过",
                    "method": "skipped",
                    "accuracy": 1.0,
                    "min_accuracy": float(min_accuracy),
                    "passed": True,
                    "total_lines": len(items),
                    "correct_lines": len(items),
                    "per_character": {},
                    "confused": [],
                    "findings": [],
                }
        except Exception:
            guessed_map = {}

    if not guessed_map:
        guessed_map = _deterministic_blind_guess(items, speaker_pool, characters)
        method = "deterministic"

    correct = 0
    per_char: dict[str, dict[str, Any]] = {}
    confused: list[dict[str, Any]] = []
    pair_counts: dict[str, int] = {}

    for it in items:
        actual = it["speaker"]
        pred, why = guessed_map.get(it["id"], ("", ""))
        st_c = per_char.setdefault(actual, {"total": 0, "correct": 0, "accuracy": 0.0})
        st_c["total"] += 1
        if pred == actual:
            correct += 1
            st_c["correct"] += 1
        else:
            confused.append({
                "id": it["id"],
                "scene_idx": it["scene_idx"],
                "line": it["line"],
                "actual": actual,
                "predicted": pred or "未知",
                "reason": why,
            })
            pk = f"{actual} -> 误判为 {pred or '未知'}"
            pair_counts[pk] = pair_counts.get(pk, 0) + 1

    for st_c in per_char.values():
        st_c["accuracy"] = round(st_c["correct"] / max(1, st_c["total"]), 3)

    acc = round(correct / max(1, len(items)), 3)
    passed = acc >= float(min_accuracy)
    findings: list[dict[str, Any]] = []
    if not passed:
        top_pairs = sorted(pair_counts.items(), key=lambda x: -x[1])[:3]
        pairs_txt = "；".join(f"{k}({v}句)" for k, v in top_pairs)
        sample_lines = " | ".join(
            f"第{c['scene_idx']}场「{c['line'][:18]}」(实为{c['actual']}却像{c['predicted']})"
            for c in confused[:3]
        )
        findings.append({
            "severity": "error" if acc < 0.65 else "warn",
            "category": "character_voice",
            "code": "blind_attribution_low",
            "scene_idx": confused[0]["scene_idx"] if confused else 0,
            "issue": (
                f"盲测去角色名台词归因准确率仅 {acc * 100:.0f}%（{correct}/{len(items)}，目标 >= {float(min_accuracy) * 100:.0f}%），"
                f"存在明显角色声音混淆：{pairs_txt}"
            ),
            "rewrite_directive": (
                f"按各自机械语态卡重写易混淆台词（{sample_lines}），彻底拉开句长、口癖、反问/命令句法与标杆示范语感"
            ),
        })

    return {
        "skipped": False,
        "method": method,
        "model": model_used,
        "accuracy": acc,
        "min_accuracy": float(min_accuracy),
        "passed": passed,
        "total_lines": len(items),
        "correct_lines": correct,
        "per_character": per_char,
        "confused": confused,
        "findings": findings,
    }


def audit_storygraph_continuity(
    draft: dict[str, Any],
    story_ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """StoryGraph Plot-Hole Radar：0 毫秒查出已死/失踪人物无解释复活出场、已毁道具被当完好物件复用等硬穿帮。"""
    ld = normalize_story_ledger(story_ledger)
    eg = ld.get("entity_graph") or {}
    eg_chars = eg.get("characters") or {}
    eg_props = eg.get("props") or {}
    findings: list[dict[str, Any]] = []
    if not eg_chars and not eg_props:
        return {"passed": True, "findings": [], "checked_chars": 0, "checked_props": 0}

    scenes = list(draft.get("scenes") or [])
    flashback_kws = ("回忆", "闪回", "梦境", "当年", "旧事", "幻觉", "尸体", "尸身", "灵位", "遗体")
    escape_kws = ("越狱", "逃脱", "获释", "提审", "押上堂", "押解", "劫走", "放归", "潜逃", "死而复生", "假死")
    broken_ok_kws = ("残片", "灰烬", "碎屑", "焦灰", "已毁", "被烧", "断刃", "残渣", "遗物", "残骸")

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        sc_blob = json.dumps(sc, ensure_ascii=False)
        is_flashback = any(k in sc_blob for k in flashback_kws)
        cast_names = {str(x or "").strip() for x in (sc.get("cast") or []) if str(x or "").strip()}
        speakers = {
            str(b.get("speaker") or "").strip()
            for b in (sc.get("beats") or [])
            if isinstance(b, dict) and str(b.get("speaker") or "").strip() and str(b.get("line") or "").strip()
        }
        present = cast_names | speakers
        for ch_name, cst in eg_chars.items():
            st = str(cst.get("status") or "alive").lower()
            if ch_name not in present or is_flashback:
                continue
            if st == "dead" and ch_name in speakers and not any(k in sc_blob for k in escape_kws):
                findings.append({
                    "severity": "error",
                    "code": "storygraph_dead_char",
                    "category": "causality",
                    "scene_idx": s_idx,
                    "issue": f"第 {s_idx} 场出现已死亡角色「{ch_name}」开口说话且未标明回忆/闪回或假死反转（StoryGraph 阻断）",
                    "rewrite_directive": f"移出「{ch_name}」的存活对白，或明确标注闪回/补足假死脱身因果链",
                })
            elif st == "captured" and ch_name in speakers and not any(k in sc_blob for k in ("审", "牢", "狱", "押", "绑", "捆", *escape_kws)):
                findings.append({
                    "severity": "warn",
                    "code": "storygraph_captured_char",
                    "category": "causality",
                    "scene_idx": s_idx,
                    "issue": f"第 {s_idx} 场被关押/俘虏角色「{ch_name}」自由发言却未交代提审或脱困过场",
                    "rewrite_directive": f"补齐「{ch_name}」在监押/提审中的物理状态，或先写脱困路线",
                })

        for pname, pst in eg_props.items():
            st = str(pst.get("status") or "intact").lower()
            if st == "destroyed" and pname in sc_blob and not is_flashback and not any(k in sc_blob for k in broken_ok_kws):
                findings.append({
                    "severity": "error",
                    "code": "storygraph_destroyed_prop",
                    "category": "causality",
                    "scene_idx": s_idx,
                    "issue": f"第 {s_idx} 场复用已在前集损毁/烧毁的道具「{pname}」却未体现其残毁状态（StoryGraph 阻断）",
                    "rewrite_directive": f"改用「{pname}」的残片/灰烬，或交代该物件另有备份/副本来源",
                })

    return {
        "passed": not any(f.get("severity") == "error" for f in findings),
        "findings": findings,
        "checked_chars": len(eg_chars),
        "checked_props": len(eg_props),
    }


def audit_chinese_ai_flavor(draft: dict[str, Any]) -> dict[str, Any]:
    """源自 huoren-write / humanize-writing 的中文活人感去 AI 味指纹体检：抓破折号腔、工整排比与客服/书面模板词。"""
    scenes = list(draft.get("scenes") or [])
    spoken_lines: list[tuple[int, str, str]] = []
    flavor_hits: list[tuple[int, str]] = []
    parallel_hits: list[tuple[int, str]] = []
    em_dash_lines = 0

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            line = str(b.get("line") or b.get("dialogue") or "").strip()
            tell = str(b.get("physical_tell") or "").strip()
            spk = str(b.get("speaker") or "").strip()
            blob = f"{line} {tell}"
            for pat in AI_FLAVOR_PATTERNS:
                if pat in blob:
                    flavor_hits.append((s_idx, pat))
            if line:
                spoken_lines.append((s_idx, spk, line))
                if "——" in line or "--" in line:
                    em_dash_lines += 1
                for rgx in PARALLEL_SLOGAN_REGEXES:
                    m = rgx.search(line)
                    if m:
                        parallel_hits.append((s_idx, m.group(0)))

    total_spoken = len(spoken_lines)
    em_dash_ratio = round(em_dash_lines / total_spoken, 3) if total_spoken > 0 else 0.0
    findings: list[dict[str, Any]] = []
    if total_spoken >= 4 and ((em_dash_lines >= 3 and em_dash_ratio > 0.25) or em_dash_ratio >= 0.45):
        findings.append({
            "severity": "warn",
            "code": "ai_em_dash_overuse",
            "category": "character_voice",
            "scene_idx": 0,
            "issue": f"全集 {em_dash_lines}/{total_spoken} 句台词（{em_dash_ratio * 100:.0f}%）使用「——」破折号转折，AI 破折号腔过重",
            "rewrite_directive": "整集破折号压到 <=2 处，其余改为逗号/句号断句、自然打断或半截口语",
        })
    for s_idx, pat in flavor_hits[:5]:
        findings.append({
            "severity": "warn",
            "code": "ai_flavor_template",
            "category": "subtext",
            "scene_idx": s_idx,
            "issue": f"第 {s_idx} 场出现中文 AI 书面/模板指纹「{pat}」",
            "rewrite_directive": f"删除「{pat}」，改写为脱口而出的口语短句或冷硬白描动作",
        })
    for s_idx, seg in parallel_hits[:4]:
        findings.append({
            "severity": "warn",
            "code": "ai_parallel_slogan",
            "category": "character_voice",
            "scene_idx": s_idx,
            "issue": f"第 {s_idx} 场台词出现工整排比/鸡汤金句腔「{seg}」",
            "rewrite_directive": "打散对称句式，改成带生活毛边、不那么工整但直戳痛处的真人口语",
        })

    return {
        "passed": len(findings) == 0,
        "total_spoken": total_spoken,
        "em_dash_lines": em_dash_lines,
        "em_dash_ratio": em_dash_ratio,
        "flavor_hits": len(flavor_hits),
        "parallel_hits": len(parallel_hits),
        "findings": findings,
    }


def audit_writers_room_draft(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    story_ledger: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """0 毫秒确定性编剧硬检 + 独立演员围读体检。"""
    scenes = list(draft.get("scenes") or [])
    findings: list[dict[str, Any]] = []
    scores = {
        "hook": 90,
        "pacing_density": 88,
        "character_voice": 88,
        "subtext": 88,
        "causality": 90,
        "continuity_payoff": 88,
    }
    if not scenes:
        return {
            "overall_score": 0,
            "scores": {k: 0 for k in scores},
            "findings": [{"severity": "error", "category": "pacing_density", "scene_idx": 1, "issue": "文学剧本缺少场次", "rewrite_directive": "至少产出 3~6 场完整冲突推进戏"}],
            "metrics": {"scene_count": 0, "beat_count": 0, "cliche_hits": 0},
        }

    char_forbid: dict[str, list[str]] = {}
    for ch in characters or []:
        cname = str(ch.get("name") or "").strip()
        vc = normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))
        if cname and vc["forbidden_words"]:
            char_forbid[cname] = list(vc["forbidden_words"])

    all_beats: list[tuple[int, dict[str, Any]]] = []
    speaker_lens: dict[str, list[int]] = {}
    cliche_hits = 0
    subtext_missing = 0
    subtext_leaks = 0
    tell_missing = 0
    long_lines = 0

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        beats = list(sc.get("beats") or [])
        if not beats:
            findings.append({
                "severity": "error", "category": "pacing_density", "scene_idx": s_idx,
                "issue": f"第 {s_idx} 场缺少具体节拍（beats）",
                "rewrite_directive": "每场至少拆出 2~4 拍可观测物理动作与对白交锋",
            })
            scores["pacing_density"] -= 15
            continue
        for b in beats:
            if not isinstance(b, dict):
                continue
            all_beats.append((s_idx, b))
            line = str(b.get("line") or b.get("dialogue") or "").strip()
            subtext = str(b.get("subtext") or "").strip()
            objective = str(b.get("objective") or "").strip()
            tell = str(b.get("physical_tell") or b.get("micro_acting") or b.get("action") or "").strip()
            spk = str(b.get("speaker") or "").strip()
            blob = f"{line} {tell} {sc.get('conflict') or ''}"

            for pat in AI_CLICHE_PATTERNS:
                if pat in blob:
                    cliche_hits += 1
                    findings.append({
                        "severity": "warn", "category": "subtext", "scene_idx": s_idx,
                        "issue": f"第 {s_idx} 场出现 AI 模板/情绪总结词「{pat}」",
                        "rewrite_directive": f"删掉「{pat}」，改用具体物理微动作与口语化短句表现潜台词",
                    })
                    scores["subtext"] -= 8
                    break

            if spk and line and spk in char_forbid:
                for fw in char_forbid[spk]:
                    if fw and fw in line:
                        findings.append({
                            "severity": "error", "category": "character_voice", "scene_idx": s_idx,
                            "issue": f"第 {s_idx} 场角色「{spk}」说出语态卡禁用词「{fw}」",
                            "rewrite_directive": f"按「{spk}」的机械语态卡和标杆示范原句重写此句，严禁出现「{fw}」",
                        })
                        scores["character_voice"] -= 14

            if line:
                n_u = _count_cn_units(line)
                if spk:
                    speaker_lens.setdefault(spk, []).append(n_u)
                if n_u > 26:
                    long_lines += 1
                    findings.append({
                        "severity": "warn", "category": "pacing_density", "scene_idx": s_idx,
                        "issue": f"第 {s_idx} 场单句台词偏长（{n_u} 字），单拍内语速容易发赶",
                        "rewrite_directive": "精炼为 12~24 字信息清晰、节奏从容的自然口语完整句，超出信息放入下一拍连击递进",
                    })
                    scores["pacing_density"] -= 6
                if not subtext or not objective:
                    subtext_missing += 1
                if not tell:
                    tell_missing += 1
                for exp in EXPLICIT_FEELING_EXPLAINERS:
                    if exp in line:
                        subtext_leaks += 1
                        findings.append({
                            "severity": "warn", "category": "subtext", "scene_idx": s_idx,
                            "issue": f"第 {s_idx} 场台词直白自爆内心（「{exp}」），缺乏潜台词张力",
                            "rewrite_directive": "改为借眼前具体物件/规矩/动作发难，让观众自己读出话外之音",
                        })
                        scores["subtext"] -= 10
                        break

    first_sc = scenes[0]
    first_beats = list(first_sc.get("beats") or [])
    hook_blob = (
        str(draft.get("hook_3s") or "") + " "
        + str(first_sc.get("conflict") or "") + " "
        + (str(first_beats[0].get("line") or "") + " " + str(first_beats[0].get("physical_tell") or first_beats[0].get("action") or "") if first_beats else "")
    )
    if any(p in hook_blob for p in SLOW_OPENING_PATTERNS):
        findings.append({
            "severity": "error", "category": "hook", "scene_idx": 1,
            "issue": "第 1 场开篇属于慢热铺垫/寒暄，违反短剧黄金 3 秒强冲突铁律",
            "rewrite_directive": "删去开场铺垫，第 1 拍直接切入证物异样、当众质问或生死危机瞬间",
        })
        scores["hook"] -= 25
    elif len(str(draft.get("hook_3s") or "").strip()) < 6:
        scores["hook"] -= 8

    cliff = str(draft.get("cliffhanger") or "").strip()
    if len(cliff) < 6:
        findings.append({
            "severity": "warn", "category": "hook", "scene_idx": len(scenes),
            "issue": "缺少明确的结尾追更悬念（Cliffhanger）设计",
            "rewrite_directive": "末场收尾必须卡在反转揭露、新危机突至或核心人物可疑举动的最高张力点",
        })
        scores["hook"] -= 12

    spoken_total = sum(len(v) for v in speaker_lens.values())
    if spoken_total >= 1 and subtext_missing > spoken_total * 0.4:
        findings.append({
            "severity": "warn", "category": "subtext", "scene_idx": 0,
            "issue": f"共有 {subtext_missing}/{spoken_total} 句对白缺少隐藏目标或潜台词设计",
            "rewrite_directive": "为每句关键对白补齐 objective（想逼对方干什么）与 subtext（嘴上没说的真实意图）",
        })
        scores["subtext"] -= 12
    if spoken_total >= 1 and tell_missing > spoken_total * 0.4:
        findings.append({
            "severity": "warn", "category": "causality", "scene_idx": 0,
            "issue": f"共有 {tell_missing}/{spoken_total} 拍缺少可观测物理泄密动作（physical_tell）",
            "rewrite_directive": "为角色配上手部/道具/视线微动作，禁止站桩纯念词",
        })
        scores["causality"] -= 10

    ld = normalize_story_ledger(story_ledger)
    if ld["open_hooks"]:
        full_text = json.dumps(draft, ensure_ascii=False)
        touched = False
        for h in ld["open_hooks"][:8]:
            kws = [w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", h["setup"]) if w not in ("没有", "已经", "突然", "发现")]
            if any(kw in full_text for kw in kws[:6]):
                touched = True
                break
        if not touched and not (draft.get("ledger_updates") or {}).get("paid_off_hooks"):
            findings.append({
                "severity": "warn", "category": "continuity_payoff", "scene_idx": 0,
                "issue": "本集未明显呼应或推进已有跨集未回收伏笔，容易写散",
                "rewrite_directive": f"至少承接推进 1 条旧伏笔（如：{ld['open_hooks'][0]['setup'][:40]}），并在 ledger_updates 中记录进展",
            })
            scores["continuity_payoff"] -= 15

    twists = [str(sc.get("twist") or "").strip() for sc in scenes if str(sc.get("twist") or "").strip()]
    if len(scenes) >= 3 and len(twists) < 2:
        findings.append({
            "severity": "warn", "category": "pacing_density", "scene_idx": 0,
            "issue": f"全集 {len(scenes)} 场仅有 {len(twists)} 处有效局势反转/升级，中段容易发平",
            "rewrite_directive": "确保至少每 1~2 场出现一次信息差反转、反制或危机升级",
        })
        scores["pacing_density"] -= 12

    # 合并独立演员围读试戏体检
    for tr in audit_actor_table_read(draft, characters=characters, story_ledger=story_ledger):
        findings.append(tr)
        cat = tr.get("category")
        if cat in scores:
            scores[cat] -= 6

    # 合并 v5.8 叙事观赏性体检（反一人一句轮流报幕 / 反电报谜语短词 / 防末场天降陌生大佬 / 防违和电子道具）
    for wf in audit_narrative_watchability(draft, characters=characters, story_ledger=story_ledger):
        findings.append(wf)
        cat = wf.get("category")
        if cat in scores:
            scores[cat] -= 8

    # 合并跨场空间动线与物理防瞬移硬追踪
    spatial_rep = audit_spatial_blocking(draft)
    for sf in spatial_rep["findings"]:
        findings.append(sf)
        scores["causality"] -= 18

    # 合并 StoryGraph 实体状态图谱连续性硬检（已死人物/已毁道具穿帮雷达）
    sg_rep = audit_storygraph_continuity(draft, story_ledger=story_ledger)
    for sgf in sg_rep["findings"]:
        findings.append(sgf)
        scores["causality"] -= 22 if sgf.get("severity") == "error" else 8

    # 合并 huoren-write 中文活人感 AI 指纹体检（破折号腔 / 工整排比 / 模板书面语）
    af_rep = audit_chinese_ai_flavor(draft)
    for aff in af_rep["findings"]:
        findings.append(aff)
        cat = aff.get("category")
        if cat in scores:
            scores[cat] -= 6

    for k in scores:
        scores[k] = max(20, min(100, int(scores[k])))

    overall = round(
        scores["hook"] * 0.20
        + scores["pacing_density"] * 0.18
        + scores["character_voice"] * 0.18
        + scores["subtext"] * 0.18
        + scores["causality"] * 0.13
        + scores["continuity_payoff"] * 0.13
    )
    err_cnt = sum(1 for f in findings if f.get("severity") == "error")
    if err_cnt >= 2:
        overall = min(overall, 62)
    elif err_cnt == 1:
        overall = min(overall, 74)
    return {
        "overall_score": overall,
        "scores": scores,
        "findings": findings,
        "spatial_blocking": spatial_rep,
        "storygraph_audit": sg_rep,
        "ai_flavor_audit": af_rep,
        "metrics": {
            "scene_count": len(scenes),
            "beat_count": len(all_beats),
            "spoken_count": spoken_total,
            "cliche_hits": cliche_hits,
            "subtext_missing": subtext_missing,
            "subtext_leaks": subtext_leaks,
            "long_lines": long_lines,
            "spatial_teleports": len(spatial_rep["teleports"]),
            "storygraph_errors": sum(1 for x in sg_rep["findings"] if x.get("severity") == "error"),
            "em_dash_ratio": af_rep["em_dash_ratio"],
            "ai_flavor_hits": af_rep["flavor_hits"] + af_rep["parallel_hits"],
        },
    }


# =====================================================================
# 5) 5 阶段多智能体 Prompt 构造器（含 3 路提案择优、反雷同、全季弧光、结构级回炉）
# =====================================================================
def _format_anti_formula_block(
    prev_fingerprint: dict[str, Any] | None,
    season_plan: dict[str, Any] | None,
) -> str:
    blocks: list[str] = []
    fp = prev_fingerprint if isinstance(prev_fingerprint, dict) else {}
    if fp.get("prev_title") or fp.get("prev_hook_3s") or fp.get("prev_locations"):
        blocks.append(
            "【跨集防套路雷同硬约束（禁止复刻上一集三板斧）】\n"
            f"- 上一集：《{fp.get('prev_title', '')}》\n"
            f"- 上集开场手法：{fp.get('prev_hook_3s', '无')}\n"
            f"- 上集结尾钩子：{fp.get('prev_cliffhanger', '无')}\n"
            f"- 上集常用场景：{', '.join(fp.get('prev_locations') or []) or '无'}\n"
            "- 本集铁律：严禁重复“同地点验物 -> 抓人对峙 -> 同类型意外打断”的模板顺序，必须变换空间调度、双线剪辑或高潮反转形态！"
        )
    if isinstance(season_plan, dict) and season_plan:
        blocks.append(f"【全季弧光与分集大纲锚点（必须服务季线升级）】\n{json.dumps(season_plan, ensure_ascii=False)[:1800]}")
    return "\n\n".join(blocks)


def _build_pitch_brainstorm_prompt(
    *,
    topic: str,
    title: str,
    genre: str,
    pitch_count: int,
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    prev_fingerprint: dict[str, Any] | None,
    season_plan: dict[str, Any] | None,
    episode_num: int,
    lorebook_hits: list[dict[str, Any]] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger, current_ep=episode_num)
    af_block = _format_anti_formula_block(prev_fingerprint, season_plan)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    return (
        "你是华语顶流影视剧编剧室的创意主脑（Brainstorm & Showrunner Agent）。\n"
        f"请围绕第 {episode_num} 集《{title or '未命名'}》，一口气拿出 {pitch_count} 个反转路线、叙事节奏、高潮形态截然不同的创意提案，"
        "并模拟毒舌制片人从「反套路新颖度 / 黄金3秒抓眼度 / 因果严密性 / 结尾追更钩子」横向盲选出第 1 名！\n\n"
        "差异化要求（禁止 3 个提案换汤不换药）：\n"
        "- 提案 A（硬核智斗/物证反转流）：靠严密细节破绽、借力打力、当面设局反杀；\n"
        "- 提案 B（双线抢时间/生死险境流）：空间平行交叉剪辑、倒计时压迫、局势瞬间逆转；\n"
        "- 提案 C（人心博弈/信任崩裂流）：利用角色私心与信息差让对手内讧或盟友身份骤然反转。\n\n"
        f"题材风格：{genre or '古装历史悬疑精品短剧'}\n"
        f"本集核心指令/梗概：\n{topic.strip()}\n\n"
        f"角色档案与私心暗线：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n{af_block}\n\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        "{\n"
        '  "pitches": [\n'
        "    {\n"
        '      "id": "A",\n'
        '      "angle": "智斗反杀/双线险逃/人心背刺",\n'
        '      "episode_title": "8-12字抓眼分集标题",\n'
        '      "logline": "一句话核心冲突",\n'
        '      "hook_3s": "0-3秒炸裂开场画面与冲突",\n'
        '      "midpoint_twist": "中段意想不到但合乎逻辑的局势翻转",\n'
        '      "cliffhanger": "结尾最令人窒息的追更钩子",\n'
        '      "anti_formula_edge": "相比上一集或俗套短剧最反套路的亮点",\n'
        '      "score": 88\n'
        "    }\n"
        "  ],\n"
        '  "winner_id": "A",\n'
        '  "selection_reason": "为什么选中该提案、淘汰其余提案的具体理由（2句）"\n'
        "}\n"
    )


def _build_architect_prompt(
    *,
    topic: str,
    title: str,
    genre: str,
    num_scenes: int,
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    continuity_summary: str,
    episode_num: int,
    winning_pitch: dict[str, Any] | None = None,
    prev_fingerprint: dict[str, Any] | None = None,
    season_plan: dict[str, Any] | None = None,
    lorebook_hits: list[dict[str, Any]] | None = None,
    structural_feedback: list[dict[str, Any]] | None = None,
    previous_plan: dict[str, Any] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger, current_ep=episode_num)
    af_block = _format_anti_formula_block(prev_fingerprint, season_plan)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    cont_block = f"【画面连戏约束】\n{continuity_summary.strip()}\n" if (continuity_summary or "").strip() else ""
    pitch_block = (
        f"【已胜出的编剧室最佳提案（必须以此为核心骨架深化，不得退回平庸套路）】\n{json.dumps(winning_pitch, ensure_ascii=False)}\n"
        if winning_pitch else ""
    )
    rev_block = ""
    if structural_feedback and previous_plan:
        fb_lines = [
            f"- [第{f.get('scene_idx') or '全'}场/{f.get('category', '')}] {f.get('issue', '')} -> 结构修补要求：{f.get('rewrite_directive', '')}"
            for f in structural_feedback[:12]
        ]
        rev_block = (
            "\n【本轮结构级打回修补任务（必须从物理逻辑、空间调度、角色脱身/汇合因果与结尾落地彻底修好！）】\n"
            + "\n".join(fb_lines)
            + f"\n上一版待修结构蓝图：\n{_dump_full_json(previous_plan, max_chars=18000)}\n"
        )
    return (
        "你是华语顶级爆款影视剧（《长安十二时辰》《风起陇西》《持械入宋》级水准）的首席故事架构师（Architect Agent）。\n"
        "本阶段只做「戏剧结构、严密物理因果、空间调度过场、信息差与反转设计」，严禁操心英文画面 Prompt！\n\n"
        "硬性创作铁律：\n"
        f"1) 本集共规划恰好 {num_scenes} 场高观赏性电影推进戏（每场 13~15 秒只排 2~3 拍精炼镜头、绝不硬塞 4~5 次碎切！单场对白控制在 24~48 字以内、每场 1~3 句开口，让每句都能写成 12~24 字信息完整、前因后果清晰、情绪饱满的自然活人话，同时留足动作互动与无声破防反应留白）；\n"
        "2) 黄金 3 秒与清晰筹码（第 1 场）：开局直接亮明具体冲突筹码（哪套房/哪笔钱/哪份合同/哪件证物、谁在逼谁做什么），让新观众第一眼就完全看懂局势，严禁没头没脑的半截黑话谜语，严禁末场突然天降前文零铺垫的陌生大佬（如某董/某总）；\n"
        "3) 打破「一人一句轮流报幕」：严禁全集 A->B->C->D 像视频会议一样轮流一人说一句！必须在高潮反杀场安排主角连续 2~3 拍层层剥皮追击（连击递进亮底牌），并穿插双人同框当面交锋（挽臂挑衅、当面递函、甩包翻脸）与对手无声破防反应；\n"
        "4) 物理与空间因果严密：任何角色离开盯防、转场汇合、取证反制都必须写出经得起推敲的物理逻辑，都市/古装文戏一律用真实纸质契约/钢印公证/账册信物，严禁编造执法记录仪、领夹录音笔、对讲机等违和保安小道具；\n"
        "5) 严守信息差矩阵与结尾强高潮/悬念：每场明确「谁比谁多知道一条情报」，结尾爽点或悬念必须真正落到末场的具体动作与台词拍中。\n\n"
        f"剧集信息：第 {episode_num} 集《{title or '未命名'}》｜题材/风格：{genre or '古装历史悬疑精品短剧'}\n"
        f"本集核心指令/梗概：\n{topic.strip()}\n\n"
        f"{pitch_block}\n"
        f"角色档案与机械语态卡：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n{af_block}\n{cont_block}{rev_block}\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        "{\n"
        '  "episode_title": "精炼有悬念感的8-12字分集标题",\n'
        '  "logline": "一句话核心戏剧冲突（谁为了什么必须在倒计时内对抗谁）",\n'
        '  "hook_3s": "开场前3秒抓眼画面与冲突爆点",\n'
        '  "cliffhanger": "结尾最后3秒留人悬念钩子",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "scene_idx": 1,\n'
        '      "location": "具体物理地点与时段光影（必须有真实可拍道具与空间层次）",\n'
        '      "cast": ["出场角色名1", "出场角色名2"],\n'
        '      "emotion": "setup|tension|confrontation|reveal|climax|twist",\n'
        '      "goal": "本场核心人物的显性行动目标",\n'
        '      "conflict": "本场阻碍与对抗焦点",\n'
        '      "info_gap": "本场信息差（谁知道什么，谁蒙在鼓里）",\n'
        '      "physical_logic": "本场空间调度、物证来源与人物去向的严密物理逻辑",\n'
        '      "spatial_state": {"出场角色名1": {"start": "本场入场时精确位置", "end": "本场结束时精确位置", "transition_reason": "若与上一场结束位置不同必须写明物理移动路线与时间差；否则留空"}},\n'
        '      "twist": "本场结尾的局势转折或新发现",\n'
        '      "beats_outline": ["拍1: 具体动作与冲突起手", "拍2: 反击/试探与道具细节", "拍3: 变故或眼神压迫收口"]\n'
        "    }\n"
        "  ],\n"
        '  "ledger_updates": {\n'
        '    "open_hooks": [{"id": "H_NEW1", "setup": "本集新埋的未回收伏笔", "urgency": "high"}],\n'
        '    "paid_off_hooks": [{"id": "旧伏笔ID或摘要", "setup": "旧伏笔内容", "payoff": "本集如何推进或回收"}],\n'
        '    "knowledge_gaps": {"角色名": {"knows": ["新获知的情报"], "blind_to": ["仍不知道的真相"]}},\n'
        '    "relationships": {"角色A->角色B": "本集后关系/信任变化"},\n'
        '    "prop_states": {"关键证物名": "本集后的物理归属与状态"},\n'
        '    "entity_graph": {"characters": {"角色名": {"status": "alive|injured|captured|dead|missing", "location": "集末所在", "condition": "伤势/处境"}}, "props": {"关键道具": {"holder": "持有者", "status": "intact|damaged|destroyed|hidden|lost", "location": "位置"}}},\n'
        '    "future_payoff_tree": [{"id": "FP01", "planted": true}],\n'
        '    "trope_cooldown": [{"twist_type": "本集核心反转招式类型", "conflict_pattern": "本集冲突形态"}],\n'
        '    "episode_log": ["本集一句话因果结案记录"]\n'
        "  }\n"
        "}\n"
    )


def run_ibsen_scene_improvisation(
    architect_plan: dict[str, Any],
    *,
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    settings: dict[str, Any] | None = None,
    llm_caller: StageLLMCaller | None = None,
    max_turns: int = 4,
    log_fn: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """IBSEN (OpenDFM/ibsen) + Magnet 隔离多角色分身飙戏：
    自动锁定全集张力最高的多人对峙场，让角色分身互不可见对方底牌与私有情报，在导演节点触发下真实即兴交锋 3~4 轮，产出真博弈感台词素材。"""
    log = log_fn or (lambda _m: None)
    scenes = [s for s in (architect_plan.get("scenes") or []) if isinstance(s, dict)]
    if not scenes:
        return {"skipped": True, "reason": "no_scenes", "turns": [], "formatted_transcript": ""}

    # 优先选高潮/对抗/反转且 >=2 位有档案角色同框的核心场次
    char_by_name = {str(c.get("name") or "").strip(): c for c in (characters or []) if isinstance(c, dict) and str(c.get("name") or "").strip()}
    prio_emo = {"climax": 4, "confrontation": 3, "twist": 3, "reveal": 2, "tension": 1}

    def _scene_score(sc: dict[str, Any]) -> tuple[int, int, int]:
        cast_known = [nm for nm in (sc.get("cast") or []) if str(nm or "").strip() in char_by_name]
        emo_w = prio_emo.get(str(sc.get("emotion") or "").strip().lower(), 0)
        return (1 if len(cast_known) >= 2 else 0, emo_w, int(sc.get("scene_idx") or 0))

    target_sc = max(scenes, key=_scene_score)
    participants = [str(nm).strip() for nm in (target_sc.get("cast") or []) if str(nm).strip() in char_by_name][:3]
    if len(participants) < 2:
        participants = list(char_by_name.keys())[:2]
    if len(participants) < 2:
        return {"skipped": True, "reason": "need_at_least_2_characters", "turns": [], "formatted_transcript": ""}

    ld = normalize_story_ledger(story_ledger)
    kg = ld.get("knowledge_gaps") or {}
    turns: list[dict[str, Any]] = []
    models_hit: list[str] = []
    n_turns = max(2, min(6, int(max_turns or 4)))
    s_idx = int(target_sc.get("scene_idx") or 1)
    loc = str(target_sc.get("location") or "").strip()
    conflict = str(target_sc.get("conflict") or "").strip()
    twist = str(target_sc.get("twist") or "").strip()
    mid_turn = max(2, n_turns // 2 + 1)

    for ti in range(1, n_turns + 1):
        actor_name = participants[(ti - 1) % len(participants)]
        actor_obj = char_by_name.get(actor_name) or {}
        vc = normalize_voice_card(actor_obj.get("voice_card") or actor_obj.get("voice_card_json"))
        # 严守信息隔离：该 Actor 只能看到自己的 knows，绝不能看到对手的秘密动机与私有底牌！
        my_kg = kg.get(actor_name) or {}
        my_knows = "；".join(my_kg.get("knows") or []) or "仅凭现场眼见之物判断"
        my_blind = "；".join(my_kg.get("blind_to") or []) or "不知道对手藏着的真实底牌"
        visible_hist = "\n".join(
            f"- {t['speaker']}（动作：{t['action']}）：「{t['line']}」"
            for t in turns
        ) or "（刚入场，尚未有人开口）"
        director_cue = (
            f"【导演临场突发事件注入】就在此刻，现场突发转折：{twist}！你必须立刻临场应对！"
            if (ti == mid_turn and twist) else
            f"【导演节拍提示】围绕「{conflict}」试探或施压对手，别把底牌一次交完。"
        )
        actor_prompt = (
            f"你现在就是剧中人物「{actor_name}」（不是编剧，也不是旁白），正在真实片场与 {', '.join(p for p in participants if p != actor_name)} 面对面飙戏。\n"
            "严格保持视角隔离：你完全不知道对手心里在盘算什么，只能从对手刚才说的话和动作里猜、套话、反击或装傻。\n\n"
            f"【你的私密人设与语态】\n"
            f"- 秘密动机：{vc.get('secret_motive') or actor_obj.get('role') or '保住自身筹码'}\n"
            f"- 说话习惯：{vc.get('speech_syntax') or '简短锋利、带真实口语停顿'}\n"
            f"- 遇压防御本能：{vc.get('deflection_tactic') or '反问或借现场物件转移压力'}\n"
            f"- 禁用词：{', '.join(vc.get('forbidden_words') or []) or '无'}\n"
            f"- 你的口吻示范：{' / '.join(vc.get('anchor_lines') or []) or '无'}\n"
            f"- 你目前掌握的情报：{my_knows}\n"
            f"- 你绝对不知道的盲区（严禁提前说漏嘴）：{my_blind}\n\n"
            f"【当前场景】第 {s_idx} 场 · {loc}\n"
            f"【场上已发生的对话与动作】\n{visible_hist}\n\n"
            f"{director_cue}\n\n"
            "请以「你此刻的真实第一反应」只回复一个紧凑 JSON（简体中文，无 markdown 围栏）：\n"
            '{"inner_thought": "20字内此刻心底真实盘算（绝不出口）", "action": "25字内此时手眼或道具微动作", "line": "10-22字信息清晰、脱口而出的自然电影台词（严禁半截电报谜语、破折号腔与排比）"}\n'
        )
        try:
            mod, ans = invoke_stage_json("ibsen_roleplay", actor_prompt, settings, temperature=0.82, llm_caller=llm_caller, max_parse_retries=0)
            if mod:
                models_hit.append(mod)
            if isinstance(ans, dict) and str(ans.get("line") or "").strip():
                turns.append({
                    "turn": ti,
                    "speaker": actor_name,
                    "inner_thought": str(ans.get("inner_thought") or "").strip()[:80],
                    "action": str(ans.get("action") or "").strip()[:100],
                    "line": str(ans.get("line") or "").strip()[:60],
                })
        except Exception as exc:
            log(f"[WRITERS ROOM] IBSEN 第 {ti} 轮角色飙戏异常跳过: {exc}")
            break

    transcript = "\n".join(
        f"- 轮{t['turn']} {t['speaker']} [暗想:{t['inner_thought']}] (动作:{t['action']}): 「{t['line']}」"
        for t in turns
    )
    return {
        "skipped": len(turns) == 0,
        "scene_idx": s_idx,
        "location": loc,
        "participants": participants,
        "turns": turns,
        "models": sorted(set(models_hit)),
        "formatted_transcript": transcript,
    }


def _build_dsr_prose_prompt(
    *,
    architect_plan: dict[str, Any],
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    genre: str = "",
    episode_num: int = 1,
    lorebook_hits: list[dict[str, Any]] | None = None,
    ibsen_result: dict[str, Any] | None = None,
) -> str:
    """Beyond Direct Generation (DSR, arXiv:2510.23163) Stage 1：彻底卸掉 JSON 与格式枷锁，纯文学沉浸式写出全集高张力场景戏。"""
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger, current_ep=episode_num)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    fs_block = pick_genre_few_shot(genre)
    ibsen_block = ""
    if isinstance(ibsen_result, dict) and ibsen_result.get("formatted_transcript"):
        ibsen_block = (
            f"\n【IBSEN 隔离角色分身片场飙戏实录（第 {ibsen_result.get('scene_idx')} 场高潮鲜活交锋，请吸收其中最锋利、最出人意料的试探与台词火花）】\n"
            f"{ibsen_result['formatted_transcript']}\n"
        )
    return (
        "你是华语顶级电视剧首席文学编剧（擅长《长安十二时辰》《漫长的季节》《风起陇西》级别的写实张力与活人口语）。\n"
        "【DSR 自由文学创作阶段——严禁输出任何 JSON、字段名、花括号或工程参数！】\n"
        "请完全抛开格式束缚，像写一篇刀刀见血、画面感极强的电影文学剧本/短篇小说一样，把下面全集每一场戏沉浸式写活：\n\n"
        "活人文学铁律：\n"
        "1) 像真人说话那样写对白：有半截话、有打断、有答非所问的试探、有装傻充愣、有笑里藏刀；严禁工整排比句、严禁鸡汤金句、全集破折号「——」不超过 2 处；\n"
        "2) 写「具体可感的小动作与物证反应」，严禁「内心无比复杂」「一字一顿」「嘴角微微上扬」「深吸一口气」「空气仿佛凝固」这类 AI 网文废话；\n"
        "3) 严格按场次顺序写满全部场次（标清【第1场】…【第N场】），每场控制在 3~5 句刀锋对白与 1~2 个无声冷停顿，把每一场的暗流、信息差和结尾钩子推到极致。\n\n"
        f"{fs_block}\n"
        f"角色语态与私心：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n{ibsen_block}\n"
        f"故事结构师蓝图：\n{_dump_full_json(architect_plan, max_chars=18000)}\n\n"
        "请直接输出纯中文电影文学剧本正文（分【第1场】【第2场】…完整写出每场的环境、动作与鲜活对白）："
    )


def _build_humanizer_prompt(
    *,
    draft: dict[str, Any],
    characters: list[dict[str, Any]],
    ai_flavor_report: dict[str, Any],
    genre: str = "",
) -> str:
    """源自 laoguo2025/huoren-write 与 geyadawang-boop/humanize-writing 的中文短剧活人感去 AI 味精修关。"""
    vc_block = format_voice_cards_prompt(characters)
    issue_lines = "\n".join(
        f"- [第{f.get('scene_idx') or '全'}场] {f.get('issue', '')} -> {f.get('rewrite_directive', '')}"
        for f in (ai_flavor_report.get("findings") or [])[:10]
    ) or "- 全面检查全剧台词，把所有像「书面写出来」的句子洗成真人脱口而出的活人口语"
    return (
        "你是华语顶流短剧「去 AI 味与活人感精修师」（融合 huoren-write 反模板法则）。\n"
        "你的唯一任务：在 100% 保留原有剧情因果、场次数量、出场人物、`spatial_state`、`ledger_updates` 和核心反转的前提下，把剧本中残留的「AI 腔、书面腔、工整排比、破折号腔」彻底洗成真正有呼吸、有毛边、演员一开口就立住的活人台词！\n\n"
        "去 AI 味硬手术清单：\n"
        "1) 破折号瘦身：全集所有台词加起来最多保留 2 处「——」，其余全部拆成自然短句、逗号停顿、反问或口语打断；\n"
        "2) 消灭工整排比与金句腔：凡是「不是……而是……」「不仅……而且……」「既……又……」「这就是……的代价」一律打碎重说；\n"
        "3) 消灭 AI 动作套话：把「一字一顿」「嘴角微微上扬」「眼底闪过」「深吸一口气」「空气仿佛凝固」替换成具体手眼/道具冷白描；\n"
        "4) 强化口语毛边与声学张力：保留 `tone` 里的具体声学表演细节（呼吸、冷笑、语速骤变、咬字停顿），单句口播保持 6~18 字以利实拍口型；\n"
        "5) 严禁删减场次、严禁改坏角色名、严禁丢失 `spatial_state` 或 `ledger_updates`，文本内部引用用中文「」不用英文双引号。\n\n"
        f"题材：{genre or '中文精品剧情短剧'}\n"
        f"角色语态卡：\n{vc_block}\n\n"
        f"【本轮检出的 AI 指纹清单】\n{issue_lines}\n\n"
        f"待精修完整 JSON 剧本：\n{_dump_full_json(draft, max_chars=26000)}\n\n"
        "请直接返回去 AI 味精修后的同结构完整紧凑 JSON 对象（不要 markdown 围栏）："
    )


def _build_dialogue_prompt(
    *,
    architect_plan: dict[str, Any],
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    genre: str = "",
    episode_num: int = 1,
    style_exemplars: list[str] | None = None,
    lorebook_hits: list[dict[str, Any]] | None = None,
    dsr_prose: str = "",
    ibsen_transcript: str = "",
    rewrite_feedback: list[dict[str, Any]] | None = None,
    previous_draft: dict[str, Any] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger, current_ep=episode_num)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    fs_block = pick_genre_few_shot(genre)
    ex_block = (
        "\n【本剧历史已定稿锋利原句风格锚点（延续同等质感与密度）】\n"
        + "\n".join(f"- {x}" for x in (style_exemplars or [])[:6])
        + "\n"
        if style_exemplars else ""
    )
    dsr_block = (
        "\n【DSR 自由文学剧本母稿（请完整忠实提炼其中最有活人感、最具张力的对白与物理微动作，严禁在转 JSON 时把鲜活台词洗回干瘪汇报体！）】\n"
        f"{dsr_prose[:10000]}\n"
        if (dsr_prose or "").strip() else ""
    )
    ibsen_block = (
        "\n【IBSEN 角色隔离飙戏高光实录（优先吸收其中最锋利、带真实信息差反击的台词）】\n"
        f"{ibsen_transcript[:3000]}\n"
        if (ibsen_transcript or "").strip() and not (dsr_prose or "").strip() else ""
    )
    fb_block = ""
    if rewrite_feedback:
        fb_lines = [
            f"- [第{f.get('scene_idx') or '全'}场/{f.get('category', '')}] {f.get('issue', '')} -> 必须改法：{f.get('rewrite_directive', '')}"
            for f in rewrite_feedback[:15]
        ]
        fb_block = (
            "\n【本轮严苛审稿打回意见（必须逐条改透并完整保留全部场次高潮与结尾，严禁遗漏任何场次！）】\n"
            + "\n".join(fb_lines)
            + f"\n上一轮完整待改稿：\n{_dump_full_json(previous_draft or {}, max_chars=26000)}\n"
        )
    return (
        "你是华语顶流影视对白医生（Dialogue Doctor）兼演员围读导演（Table-Read Director）。\n"
        "请严格按照故事结构师的最新全部场次蓝图（以及 DSR 文学母稿/角色飙戏火花），输出极其自然、带刀锋与潜台词的「双层文学剧本 JSON」。\n\n"
        "去 AI 味与可拍性铁律（违者直接打回）：\n"
        "1) 严禁任何情绪总结词与 AI 模板腔（如：内心无比复杂、空气中弥漫、嘴角勾起、一字一顿、深吸一口气、瞳孔地震、怒火中烧、怎么会这样、从长计议、令人震惊）；\n"
        "2) 强制双层潜台词：每一拍必须写 `objective`（想逼对方干什么）、`subtext`（藏在心底没明说的真实意图）、`physical_tell`（暴露真实情绪的细微物理动作），最后才写出口的 `line`；\n"
        "3) 嘴上永远不直接念出潜台词，也不允许角色替编剧做全知科普（严格遵守信息差矩阵 `blind_to`）；\n"
        "4) 严格拉开角色声线差距：对照机械语态卡与标杆原句，让每个角色句长、口癖、压迫感迥异；\n"
        "5) 叙事清晰度与反轮流报幕铁律（最高优先级）：单句口播以 12~24 字信息完整、前因后果清晰、情绪爽点饱满的自然人话为主（可穿插少量 6~11 字犀利反问或打断，严禁把完整意思砍成 4~8 字谁都听不懂的电报谜语！）；通过每场只排 2~3 拍（单场总对白控制在 24~48 字）来保证从容电影语速！严禁全集 A->B->C->D 一人一句机械轮流报幕——高潮反杀必须写出主角连续 2~3 拍层层剥皮追击（同一角色跨拍连击亮底牌）与对手哑口无言的纯沉默破防拍；严禁末场天降前文未铺垫的陌生大佬（如某董/某总），都市/古装文戏严禁出现执法记录仪、领夹录音、对讲机等违和道具，且必须完整写满全部场次；\n"
        "6) 反平淡与去念稿铁律：严禁汇报总结体白开水台词（如「案子破了，但这笔账才刚起头」「今后务必双人核秤」）；每一句都必须带锋芒、反问、设套、打断或笑里藏刀；慎用破折号「——」（整集不超过 2 处，多用短句、半截话与自然停顿，杜绝工整排比）；`tone` 必须写具体声学表演指示（如「先停顿半拍压低气声冷笑再重字逼问」「呼吸微顿带着克制颤音低声反问」「沉住气缓慢逼近尾音骤冷」），禁止只写「冷静/坚定/认真」等空泛标签，也禁止全篇写「语速骤快/急促抢拍」导致全集发赶；\n"
        "7) JSON 精简规范：`objective`/`subtext` 各限 25 字内、`physical_tell` 限 45 字内、`actor_ooc_check` 限 18 字内；文本内部引用一律用中文「」严禁使用未转义英文双引号。\n\n"
        f"{fs_block}\n{ex_block}\n"
        f"角色机械语态卡：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n{dsr_block}{ibsen_block}"
        f"故事架构蓝图（全部场次与 spatial_state 必须完整落地）：\n{_dump_full_json(architect_plan, max_chars=22000)}\n"
        f"{fb_block}\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        "{\n"
        '  "episode_title": "分集标题",\n'
        '  "logline": "一句话核心冲突",\n'
        '  "hook_3s": "开场前3秒视觉与台词爆点",\n'
        '  "cliffhanger": "结尾悬念定格",\n'
        '  "scenes": [\n'
        "    {\n"
        '      "scene_idx": 1,\n'
        '      "location": "具体地点与光影",\n'
        '      "cast": ["角色名1", "角色名2"],\n'
        '      "emotion": "setup|tension|confrontation|reveal|climax|twist",\n'
        '      "conflict": "本场对抗焦点",\n'
        '      "twist": "本场局势转折",\n'
        '      "spatial_state": {"角色名1": {"start": "入场精确位置", "end": "离场精确位置", "transition_reason": "跨场移动物理动因，同地点留空"}},\n'
        '      "sound_cue": "本场真实物理环境拟音（英文或中文，如焦木噼啪、马蹄砂砾、铁器出鞘）",\n'
        '      "beats": [\n'
        "        {\n"
        '          "at": 0.0,\n'
        '          "speaker": "说话角色名（无台词纯动作拍留空）",\n'
        '          "objective": "角色此刻想逼对方做什么",\n'
        '          "subtext": "角色藏在心底没明说的真实意图",\n'
        '          "physical_tell": "具体可拍的物理微动作与视线转移",\n'
        '          "line": "12-24字信息清晰完整、带情绪锋芒的自然中文台词（纯动作/沉默破防拍留空）",\n'
        '          "tone": "具体声学表演指示（如：先停顿半拍压低气声冷笑再重字逼问 / 呼吸微顿带着克制颤音低声反问，节奏从容有气口）",\n'
        '          "eyeline_hint": "to_camera（所有开口说话特写/中景默认正脸直视镜头）|at_prop|ots|wide",\n'
        '          "actor_ooc_check": "演员围读一句自检"\n'
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        '  "ledger_updates": { ...保留或补充自架构蓝图的伏笔/信息差/关系/道具/entity_graph/trope_cooldown更新... }\n'
        "}\n"
    )


def _build_critic_prompt(
    *,
    draft: dict[str, Any],
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    det_audit: dict[str, Any],
    target_score: int,
    episode_num: int = 1,
    prev_fingerprint: dict[str, Any] | None = None,
    lorebook_hits: list[dict[str, Any]] | None = None,
    blind_attribution: dict[str, Any] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger, current_ep=episode_num)
    af_block = _format_anti_formula_block(prev_fingerprint, None)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    ba_line = ""
    if isinstance(blind_attribution, dict) and not blind_attribution.get("skipped"):
        ba_line = (
            f"独立盲测去角色名台词归因结果：准确率 {blind_attribution.get('accuracy', 1.0) * 100:.0f}%"
            f"（{blind_attribution.get('correct_lines', 0)}/{blind_attribution.get('total_lines', 0)}，方法={blind_attribution.get('method')}）\n"
        )
    sp_rep = det_audit.get("spatial_blocking") if isinstance(det_audit.get("spatial_blocking"), dict) else {}
    sp_line = (
        f"跨场空间动线追踪结果：{'通过' if sp_rep.get('passed', True) else '检出瞬移穿帮'}（追踪 {sp_rep.get('tracked_characters', 0)} 人，穿帮 {len(sp_rep.get('teleports') or [])} 处）\n"
        if sp_rep else ""
    )
    return (
        "你是出了名毒舌、按院线与头部爆款微短剧标准把关的资深剧本总监裁判（Critic Agent，对标 DramaBench 6 维评审）。\n"
        "请仔细通读下方【完整未截断】的全部场次双层剧本，按 6 个维度独立打分（0-100）。既绝不客套放水，也公平认可真正写得老辣、逻辑严密、潜台词锋利的剧本！\n\n"
        "评审 6 维标准：\n"
        "1) hook：前 3 秒是否一秒入戏 + 末场结尾悬念是否真正落在具体动作/台词里让人非看下一集不可；\n"
        "2) pacing_density：65~95 秒内冲突升级和局势反转密度，单场对白有无过载注水，是否避免复刻上一集老套路；\n"
        "3) character_voice：对照机械语态卡与盲测归因结果，每个角色说话是否截然不同、零 OOC、零播音腔；\n"
        "4) subtext：台词是否藏锋有话外之音、嘴上聊事心里藏刀、动作与语言有张力错位；\n"
        "5) causality：空间调度（spatial_state 跨场动线严密零瞬移）、人物脱身/汇合、物理物证与动作爆发是否完全经得起推敲且可拍摄；\n"
        "6) continuity_payoff：是否严守角色信息差（不让不知情者全知剧透）、承接超长剧历史记忆库、推进旧伏笔并自然埋下新钩子。\n\n"
        f"及格目标线：{target_score}/100\n"
        f"{ba_line}{sp_line}"
        f"规则与围读体检已检出问题：{json.dumps(det_audit.get('findings') or [], ensure_ascii=False)}\n"
        f"角色语态卡：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n{af_block}\n"
        f"完整待审文学剧本（共 {len(draft.get('scenes') or [])} 场）：\n{_dump_full_json(draft, max_chars=32000)}\n\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        "{\n"
        '  "scores": {"hook": 86, "pacing_density": 85, "character_voice": 88, "subtext": 87, "causality": 86, "continuity_payoff": 86},\n'
        '  "verdict": "pass|revise",\n'
        '  "summary": "2-3 句犀利具体的总监点评",\n'
        '  "findings": [\n'
        '    {"severity": "error|warn", "category": "hook|pacing_density|character_voice|subtext|causality|continuity_payoff", "scene_idx": 2, "issue": "具体毛病", "rewrite_directive": "可直接照改的具体方案与示范句方向"}\n'
        "  ]\n"
        "}\n"
    )


def _build_director_prompt(
    *,
    locked_draft: dict[str, Any],
    characters: list[dict[str, Any]],
    engine: str,
    aspect: str,
    output_format: str,
    num_shots: int,
    preset: str,
    continuity_summary: str,
) -> str:
    char_lines = [
        f"- {c.get('name', '')}: look={str(c.get('look') or '')[:140]!r}, voice={str(c.get('voice') or '')!r}"
        for c in characters if c.get("name")
    ]
    ratio_hint = {"vertical": "9:16 竖屏特写与近景为主", "square": "1:1 方屏", "landscape": "16:9 横屏电影构图"}.get(aspect, "9:16 竖屏")

    if output_format == "h3_scenes":
        return (
            "你是精通 MiniMax-H3 原生 10~15 秒多镜头长场拍摄的资深影视分镜导演（Director Agent）。\n"
            "下方是一份已经通过编剧室终审锁定的完整文学剧本——严禁擅自篡改台词含义或删减场次，你的唯一任务是将其精准转译为可直接送拍的 MiniMax-H3 整场戏分镜 JSON！\n\n"
            "拍摄硬规则：\n"
            f"1) 画幅：{ratio_hint}；保持原剧本全部场次顺序，每场时长 13~15 秒（24fps 对应 `length` 为 311/328/345/362 帧的 17k+5 网格），每场严格按原剧本 2~3 拍编排，禁止擅自拆碎成 4~5 拍；\n"
            "2) 把文学剧本里的 `physical_tell` 转成简洁干净的英文电影画面（`camera` 写明机位/焦段与显式 H3 三段式运镜，`action` 写明物理动作与自然表情，`micro_acting` 限 15 词以内纯动作描写——严禁写 `Baseline:` / `Gaze shift:` / `Physiological reaction:` 等临床前缀，严禁编造 `lapel camera` / `body-cam` / `voice recorder` / `walkie-talkie` 等电子小道具！）；\n"
            "2a) 双人同框飙戏与反单人轮流点名（重要）：凡是两人当面挑衅、挽臂炫耀、递交文件、夺物翻脸或贴身对峙的拍，优先使用 `scale: \"two_shot\"` 或 `\"ots\"` 把两名角色排进同一画面真实互动，全集双人同框/过肩拍不少于 25%，彻底杜绝全片都是单人孤立半身像轮流切镜；\n"
            "2b) 运镜多样性与防「由远及近」推近泛滥铁律（2026 MiniMax-H3 电影规范）：每场戏最多只允许 1 拍使用 push-in/dolly-in（专留给情绪爆点或真相反转），全集 push-in 严格 <= 20% 且严禁连续两拍推近！其余拍必须积极轮换：① 锁定三脚架定机位（locked-off tripod shot, zero forward push-in or zoom，靠人物走位和微表演制造压迫）、② 前后景移焦（stationary camera racking crisp focus from foreground prop onto the eyes）、③ 横向滑轨横移（trucks left/right with medium amplitude at steady speed, constant distance with zero push-in）、④ 由近及远后拉揭示环境（pulls steadily backward revealing the room）、⑤ 水平摇镜（pans smoothly left/right）、⑥ 垂直升降（pedestals up/down）与⑦ 等距弧线绕拍（constant-distance arc）；每拍必须写清运镜向量或锁定锚点，杜绝留白让模型自动飘成前推！\n"
            "3) 视线硬规范（必须遵守）：所有人物开口说话的特写和中景镜头默认必须使用 `eyeline: \"to_camera\"`（正脸 0 度对准镜头、双眼直视镜头自然说话，配合真实眨眼与微表情，严禁说话时把脸偏转 30~45° 看向画外）；仅纯远景入场(`wide`)、纯道具大特写(`at_prop`)或极少数背影过肩(`ots`)才使用非正对视线；\n"
            "3b) 3D 场景光源地理锁 + 动作遮丑快切 + 带字信物防乱码（2026 院线级短剧铁律）：每场戏必须输出 `light_geography` 锁死主光与阴影方位（例如主光恒定在镜头左侧 3/4、右侧柔和补光，同一场所有正反打/切镜绝不左右翻光）；遇到拔刀/擒拿/摔杯/近身格斗等复杂肢体交互时，严禁单拍连续扭打 >4 秒，必须按「起势 1s -> 撞击瞬切 -> 对手震惊反应」切镜遮丑；遇到竹简/密信/官印/合同/手机屏等带字信物时，动作需保持信物短暂静止清晰、严禁高速翻甩或生成乱码字符；\n"
            "4) 英文 `sound` 写明具体物理拟音词（供 MMAudio v2 44k 帧级拟音使用）；\n"
            "5) 原样忠实保留每拍中文 `line`（不丢字不注水），每场优先铺满 14.3~15.08 秒并给每个说话拍预留 3.8~5.2 秒充足发声与句间气口、无台词反应/动作拍预留 2.4~3.6 秒留白；并把 `tone` 译成具体的英文声学表演指示（写明呼吸换气、音高起伏、重音停顿与从容电影语速，例如 `short dry exhale, half-beat pause, voice dropping low then landing firmly on the final word with deliberate cinematic cadence`，严禁只写 calm/firm 等平淡标签，也严禁滥用 hurried/rushed 导致语速发赶）。\n\n"
            f"角色外貌表：\n{chr(10).join(char_lines) or '(见剧本角色)'}\n"
            f"{('画面连戏约束：' + continuity_summary) if continuity_summary else ''}\n"
            f"终审锁定完整文学剧本：\n{_dump_full_json(locked_draft, max_chars=32000)}\n\n"
            "严格返回紧凑 JSON（不要 markdown 围栏）：\n"
            "{\n"
            '  "style": "英文全局院线电影摄影风格描述（按题材自然匹配：现代/都市/治愈走清透柔光白皙人像质感，古装/战争走对应时代电影光影，严禁把所有题材写死为粗糙哑光）",\n'
            '  "h3_scenes": [\n'
            "    {\n"
            '      "idx": 1,\n'
            '      "length": 328,\n'
            '      "duration": 13.7,\n'
            '      "location": "Detailed English location & lighting description",\n'
            '      "light_geography": "Explicit 3D key-light direction lock across all cuts in this scene (e.g. warm lamp key fixed on camera-left 3/4, cool fill on camera-right, never flipping between cuts)",\n'
            '      "cast": ["角色名1", "角色名2"],\n'
            '      "emotion": "setup|tension|confrontation|reveal|climax|twist",\n'
            '      "sound": "Detailed English physical foley soundscape for MMAudio v2",\n'
            '      "beats": [\n'
            "        {\n"
            '          "at": 0.0,\n'
            '          "speaker": "角色名或空",\n'
            '          "focus": "镜头焦点角色名",\n'
            '          "scale": "wide|medium_wide|two_shot|medium|ots|closeup|extreme_closeup",\n'
            '          "camera_angle": "eye_level|low_angle|high_angle|over_shoulder|dutch",\n'
            '          "eyeline": "near_axis|off_left|off_right|each_other|at_prop|to_camera",\n'
            '          "camera": "Detailed English cinema framing + explicit H3 3-part camera move (e.g. locked-off tripod with zero forward push-in / rack focus / trucks left at steady speed / pulls backward revealing the room / pedestals up; max 1 push-in per scene)",\n'
            '          "action": "Detailed English physical acting and prop interaction",\n'
            '          "micro_acting": "3-beat observable physiological micro-acting in English",\n'
            '          "subtext": "保留自文学剧本的潜台词说明",\n'
            '          "line": "锁定版中文台词（纯动作拍留空）",\n'
            '          "tone": "calm, razor-sharp"\n'
            "        }\n"
            "      ]\n"
            "    }\n"
            "  ]\n"
            "}\n"
        )

    return (
        "你是资深影视分镜导演（Director Agent）。请把下方已通过编剧室终审锁定的完整双层文学剧本，"
        f"忠实转译为约 {num_shots} 条演播台可执行分镜 JSON（绝对忠实保留每一句锁定中文台词与潜台词张力）。\n\n"
        f"画幅：{ratio_hint}；目标引擎：{engine}；题材预设：{preset or 'live_action_drama'}。\n"
        "分镜硬规范：\n"
        "1) 景别与运镜交替：`wide` / `medium_wide` / `ots` / `medium` / `closeup` / `extreme_closeup` 错落推进，禁止连续 >2 镜同景别同角度；运镜积极轮换 `locked_static` / `rack_focus` / `truck_left` / `truck_right` / `dolly_out` / `pan_left` / `pan_right` / `pedestal_up` / `arc_orbit`，`zoom_in`/`dolly_in` 全集严格 <= 20% 且严禁连续推近；\n"
        "2) 视线硬规范：所有人物开口说话的特写/中景镜头默认使用 `eyeline: \"to_camera\"`（正脸与双眼直接对准镜头自然说话，杜绝长期侧脸偏镜）；仅全景走位/纯道具特写才用非正对视线；\n"
        "2b) 3D 场景光源地理锁 + 动作快切防穿帮：同场景连续镜头的 `prompt` 必须锁死同一主光方位（如主光固定镜头左侧、右侧补光，严禁正反打翻光）；复杂近身格斗/摔物用「起势 -> 撞击瞬切 -> 反应」短拍规避多手畸变；带字信物（竹简/合同/手机屏/印章）须保持短暂稳定对焦不乱转防乱码；\n"
        "3) `prompt` 必须写细致的英文电影画面描述，把文学剧本里的 `physical_tell` 具象化为镜头、光线、道具交互与自然微动作（按题材匹配清透柔光人像或对应时代电影质感，无文字水印）；\n"
        "4) `acting` 把 `subtext` 与 `tone` 凝练为给视频模型与配音的表演指导；\n"
        "5) 时长按台词字数与动作节拍错落分布（动作/反应拍 2.0~3.2s，对白拍 3.4~5.8s）。\n\n"
        f"角色表：\n{chr(10).join(char_lines) or '(见剧本角色)'}\n"
        f"{('画面连戏约束：' + continuity_summary) if continuity_summary else ''}\n"
        f"终审锁定完整文学剧本：\n{_dump_full_json(locked_draft, max_chars=32000)}\n\n"
        "严格返回紧凑 JSON（不要 markdown 围栏）：\n"
        "{\n"
        '  "style": "英文全局院线电影摄影风格",\n'
        '  "voices": {"角色名": "zh-CN-YunjianNeural 或 zh-CN-YunxiNeural 或 zh-CN-XiaoxiaoNeural"},\n'
        '  "shots": [\n'
        "    {\n"
        '      "hero": true,\n'
        '      "duration": 4.2,\n'
        '      "motion": "locked_static|rack_focus|truck_left|truck_right|dolly_out|pan_left|pan_right|pedestal_up|arc_orbit|zoom_in",\n'
        '      "shot_scale": "wide|medium_wide|medium|ots|closeup|extreme_closeup",\n'
        '      "camera_angle": "eye_level|low_angle|high_angle|dutch",\n'
        '      "eyeline": "near_axis|off_left|off_right|each_other|at_prop|to_camera",\n'
        '      "lip_sync": true,\n'
        '      "link_prev": false,\n'
        '      "cast": ["角色名"],\n'
        '      "dialogue": "锁定版中文台词（纯动作拍留空）",\n'
        '      "subtitle": "对应字幕",\n'
        '      "acting": "潜台词与表演语气指导",\n'
        '      "voice_space": "indoor_room|outdoor_street|hall_reverb|warm_living_room|car_interior",\n'
        '      "transition": "cut|dissolve|flash",\n'
        '      "emotion": "setup|tension|pause|twist|climax|heal",\n'
        '      "audio_bridge": "jcut|lcut|jlcut|none",\n'
        '      "sfx": "可选音效",\n'
        '      "prompt": "Detailed English visual cinema prompt capturing the physical tell and framing"\n'
        "    }\n"
        "  ]\n"
        "}\n"
    )


# =====================================================================
# 6) 确定性转化兜底 & 裁判融合
# =====================================================================
def _draft_to_fallback_shots(draft: dict[str, Any], *, output_format: str) -> dict[str, Any]:
    """当视听导演阶段偶发超时时，把已锁定的文学剧本确定性转换为可拍分镜，保证链路不中断。"""
    scenes = list(draft.get("scenes") or [])
    if output_format == "h3_scenes":
        h3_scenes = []
        for si, sc in enumerate(scenes, 1):
            beats_out = []
            raw_beats = list(sc.get("beats") or [])
            cur_t = 0.0
            for bi, b in enumerate(raw_beats):
                line = str(b.get("line") or "").strip()
                tell = str(b.get("physical_tell") or b.get("action") or "").strip()
                eye = str(b.get("eyeline_hint") or ("near_axis" if line else "at_prop")).strip().lower()
                if eye not in cine.EYELINE_DIRECTIVES:
                    eye = "near_axis"
                sc_name = "wide" if (si == 1 and bi == 0) else ("closeup" if line else "extreme_closeup")
                beats_out.append({
                    "at": round(float(b.get("at") if b.get("at") is not None else cur_t), 2),
                    "speaker": str(b.get("speaker") or "").strip(),
                    "focus": str(b.get("speaker") or ((sc.get("cast") or [""])[0])).strip(),
                    "scale": sc_name,
                    "camera_angle": "low_angle" if bi == 0 else "eye_level",
                    "eyeline": eye,
                    "camera": f"Cinematic {sc_name} handheld shot in {sc.get('location') or 'the scene'}",
                    "action": tell or "Natural subtle tension and reaction",
                    "micro_acting": f"Subtext: {b.get('subtext') or 'restrained tension'}; observable micro-expression shift.",
                    "subtext": str(b.get("subtext") or ""),
                    "line": line,
                    "tone": str(b.get("tone") or "restrained, sharp"),
                })
                cur_t += max(3.2, min(5.4, (_count_cn_units(line) / 2.5 + 1.3) if line else 2.8))
            total_f = max(243, min(362, int(round(cur_t * 24))))
            k = max(14, round((total_f - 5) / 17.0))
            h3_scenes.append({
                "idx": int(sc.get("scene_idx") or si),
                "length": 17 * k + 5,
                "duration": round((17 * k + 5) / 24.0, 2),
                "location": str(sc.get("location") or ""),
                "cast": list(sc.get("cast") or []),
                "emotion": str(sc.get("emotion") or "tension"),
                "sound": str(sc.get("sound_cue") or "realistic cinematic environmental foley, subtle footsteps and cloth rustle"),
                "beats": beats_out,
            })
        return {"style": "High-clarity Chinese cinema photography, soft flattering key light, clear luminous natural skin, organic lens depth", "h3_scenes": h3_scenes}

    shots_out: list[dict[str, Any]] = []
    for si, sc in enumerate(scenes, 1):
        loc = str(sc.get("location") or "").strip()
        sc_cast = list(sc.get("cast") or [])
        emo = str(sc.get("emotion") or "tension").strip()
        for bi, b in enumerate(sc.get("beats") or []):
            line = str(b.get("line") or "").strip()
            spk = str(b.get("speaker") or "").strip()
            tell = str(b.get("physical_tell") or b.get("action") or "").strip()
            sub = str(b.get("subtext") or "").strip()
            tone = str(b.get("tone") or "").strip()
            eye = str(b.get("eyeline_hint") or ("near_axis" if line else "at_prop")).strip().lower()
            if eye not in cine.EYELINE_DIRECTIVES:
                eye = "near_axis"
            dur = round(max(2.8, min(6.2, (_count_cn_units(line) / 2.5 + 1.3) if line else 2.8)), 2)
            fb_motions = ("locked_static", "rack_focus", "truck_left", "dolly_out", "pan_right", "truck_right", "pedestal_up", "arc_orbit")
            chosen_motion = "dolly_in" if (emo in ("climax", "twist") and bi == len(sc.get("beats") or []) - 1) else fb_motions[(si * 3 + bi) % len(fb_motions)]
            shots_out.append({
                "hero": bool(bi == 0 or emo in ("climax", "twist")),
                "duration": dur,
                "motion": chosen_motion,
                "camera_move": chosen_motion,
                "shot_scale": "wide" if (si == 1 and bi == 0) else ("closeup" if line else "extreme_closeup"),
                "camera_angle": "low_angle" if emo in ("climax", "confrontation") else "eye_level",
                "eyeline": eye,
                "lip_sync": bool(line),
                "link_prev": bool(bi > 0),
                "cast": [spk] if spk else sc_cast[:2],
                "dialogue": f"{spk}：{line}" if (spk and line and "：" not in line and ":" not in line) else line,
                "subtitle": line,
                "acting": "；".join(x for x in (tone, f"潜台词：{sub}" if sub else "") if x),
                "voice_space": "indoor_room",
                "transition": "cut" if (shots_out and bi > 0) else "",
                "emotion": emo,
                "audio_bridge": "jcut" if bi > 0 else "none",
                "sfx": "",
                "prompt": f"Prestige Chinese live-action cinema scene at {loc or 'story location'}. {tell or 'Character reacts with sharp restrained tension'}.",
            })
    return {
        "style": "High-clarity Chinese live-action drama cinematography, soft flattering key light, clear luminous skin texture, natural lens depth",
        "voices": {},
        "shots": shots_out,
    }


def _merge_critic_scores(det_audit: dict[str, Any], llm_critic: dict[str, Any] | None) -> dict[str, Any]:
    """融合确定性 AI 味/围读硬检与 LLM 6 维毒舌裁判打分（规则 35% + 语义裁判 65%）。"""
    det_scores = dict(det_audit["scores"])
    merged_scores = dict(det_scores)
    findings = list(det_audit["findings"])
    summary = ""

    if isinstance(llm_critic, dict):
        ls = llm_critic.get("scores") if isinstance(llm_critic.get("scores"), dict) else {}
        for k in merged_scores:
            if k in ls:
                try:
                    lv = max(0, min(100, int(round(float(ls[k])))))
                    merged_scores[k] = int(round(det_scores[k] * 0.35 + lv * 0.65))
                except (TypeError, ValueError):
                    pass
        seen = {(int(f.get("scene_idx") or 0), str(f.get("issue") or "")[:30]) for f in findings}
        for item in llm_critic.get("findings") or []:
            if not isinstance(item, dict):
                continue
            issue = str(item.get("issue") or "").strip()
            rw = str(item.get("rewrite_directive") or "").strip()
            if not issue:
                continue
            si = int(item.get("scene_idx") or 0) if str(item.get("scene_idx") or "").isdigit() else 0
            key = (si, issue[:30])
            if key in seen:
                continue
            seen.add(key)
            findings.append({
                "severity": str(item.get("severity") or "warn").strip().lower(),
                "category": str(item.get("category") or "subtext").strip().lower(),
                "scene_idx": si,
                "issue": issue,
                "rewrite_directive": rw or "重写对应场次，强化潜台词与人物语态辨识度",
            })
        summary = str(llm_critic.get("summary") or "").strip()

    overall = round(
        merged_scores["hook"] * 0.20
        + merged_scores["pacing_density"] * 0.18
        + merged_scores["character_voice"] * 0.18
        + merged_scores["subtext"] * 0.18
        + merged_scores["causality"] * 0.13
        + merged_scores["continuity_payoff"] * 0.13
    )
    err_cnt = sum(1 for f in findings if f.get("severity") == "error")
    if err_cnt > 0:
        overall = min(overall, 78)
    return {
        "overall_score": overall,
        "scores": merged_scores,
        "findings": findings,
        "error_count": err_cnt,
        "summary": summary or f"编剧室综合评分 {overall}/100（阻断 {err_cnt} 项，待打磨 {len(findings)} 项）",
    }


def _needs_structural_revision(ev: dict[str, Any]) -> bool:
    """判断本轮打回是否涉及结构/因果硬伤（需要结构师先修骨架，再由对白医生精修台词）。"""
    sc = ev.get("scores") or {}
    structural_cats = ("hook", "pacing_density", "causality", "continuity_payoff")
    if any(int(sc.get(k, 100)) < 80 for k in structural_cats):
        return True
    return any(
        f.get("severity") == "error" and f.get("category") in structural_cats
        for f in (ev.get("findings") or [])
    )


def _preserve_draft_metadata(orig: dict[str, Any], cand: dict[str, Any]) -> dict[str, Any]:
    """确保精修/改稿产物不丢失原有账本更新与跨场空间动线字段。"""
    out = dict(cand)
    if not out.get("ledger_updates") and orig.get("ledger_updates"):
        out["ledger_updates"] = orig["ledger_updates"]
    orig_scenes = [s for s in (orig.get("scenes") or []) if isinstance(s, dict)]
    cand_scenes = [s for s in (out.get("scenes") or []) if isinstance(s, dict)]
    if len(orig_scenes) == len(cand_scenes):
        merged_scenes: list[dict[str, Any]] = []
        for os_i, cs_i in zip(orig_scenes, cand_scenes):
            sc_copy = dict(cs_i)
            if not sc_copy.get("spatial_state") and os_i.get("spatial_state"):
                sc_copy["spatial_state"] = os_i["spatial_state"]
            if not sc_copy.get("sound_cue") and os_i.get("sound_cue"):
                sc_copy["sound_cue"] = os_i["sound_cue"]
            merged_scenes.append(sc_copy)
        out["scenes"] = merged_scenes
    return out


def _run_humanizer_pass(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    genre: str,
    settings: dict[str, Any],
    llm_caller: StageLLMCaller | None,
    log: Callable[[str], None],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """执行 huoren-write 去 AI 味活人感精修关，内置确定性安全回滚守卫。"""
    pre_det = audit_writers_room_draft(draft, characters=characters, story_ledger=story_ledger)
    pre_af = pre_det.get("ai_flavor_audit") or audit_chinese_ai_flavor(draft)
    meta: dict[str, Any] = {
        "applied": False,
        "model": "",
        "before_em_dash_ratio": pre_af.get("em_dash_ratio", 0.0),
        "after_em_dash_ratio": pre_af.get("em_dash_ratio", 0.0),
        "before_flavor_hits": int(pre_af.get("flavor_hits", 0)) + int(pre_af.get("parallel_hits", 0)),
        "after_flavor_hits": int(pre_af.get("flavor_hits", 0)) + int(pre_af.get("parallel_hits", 0)),
        "rollback_reason": "",
    }
    hum_prompt = _build_humanizer_prompt(
        draft=draft,
        characters=characters,
        ai_flavor_report=pre_af,
        genre=genre,
    )
    try:
        m_hum, hum_raw = invoke_stage_json("humanize", hum_prompt, settings, temperature=0.62, llm_caller=llm_caller)
        meta["model"] = m_hum
    except Exception as exc:
        meta["rollback_reason"] = f"invoke_error: {exc}"
        log(f"[WRITERS ROOM] Stage 2.4 去 AI 味精修跳过: {exc}")
        return draft, meta

    orig_scenes = [s for s in (draft.get("scenes") or []) if isinstance(s, dict)]
    hum_scenes = [s for s in ((hum_raw or {}).get("scenes") or []) if isinstance(s, dict)]
    if not isinstance(hum_raw, dict) or len(hum_scenes) != len(orig_scenes) or any(not (s.get("beats") or []) for s in hum_scenes):
        meta["rollback_reason"] = f"scene_structure_mismatch({len(hum_scenes)}!={len(orig_scenes)})"
        log(f"[WRITERS ROOM] Stage 2.4 去 AI 味精修因场次结构变动安全回滚 ({meta['rollback_reason']})")
        return draft, meta

    cand = _preserve_draft_metadata(draft, hum_raw)
    post_det = audit_writers_room_draft(cand, characters=characters, story_ledger=story_ledger)
    post_af = post_det.get("ai_flavor_audit") or audit_chinese_ai_flavor(cand)
    pre_errs = sum(1 for f in pre_det["findings"] if f.get("severity") == "error")
    post_errs = sum(1 for f in post_det["findings"] if f.get("severity") == "error")
    if post_errs > pre_errs:
        meta["rollback_reason"] = f"introduced_errors({pre_errs}->{post_errs})"
        log(f"[WRITERS ROOM] Stage 2.4 去 AI 味精修引入硬错，自动回滚 ({meta['rollback_reason']})")
        return draft, meta

    after_hits = int(post_af.get("flavor_hits", 0)) + int(post_af.get("parallel_hits", 0))
    improved_flavor = (
        post_af.get("em_dash_ratio", 0.0) < pre_af.get("em_dash_ratio", 0.0)
        or after_hits < meta["before_flavor_hits"]
        or post_det["overall_score"] >= pre_det["overall_score"] - 3
    )
    if not improved_flavor:
        meta["rollback_reason"] = f"score_drop({pre_det['overall_score']}->{post_det['overall_score']})"
        log(f"[WRITERS ROOM] Stage 2.4 去 AI 味精修分值下滑，自动回滚 ({meta['rollback_reason']})")
        return draft, meta

    meta["applied"] = True
    meta["after_em_dash_ratio"] = post_af.get("em_dash_ratio", 0.0)
    meta["after_flavor_hits"] = after_hits
    log(
        f"[WRITERS ROOM] Stage 2.4 huoren-write 去 AI 味精修生效 ({m_hum}): "
        f"破折号率 {meta['before_em_dash_ratio'] * 100:.0f}%->{meta['after_em_dash_ratio'] * 100:.0f}% | "
        f"AI腔命中 {meta['before_flavor_hits']}->{after_hits}"
    )
    return cand, meta


# =====================================================================
# 7) 多智能体编剧室主调度入口（v3 完整 8 阶段闭环）
# =====================================================================
def run_writers_room(
    topic: str,
    *,
    title: str = "",
    episode_num: int = 1,
    genre: str = "",
    num_scenes: int = 5,
    num_shots: int = 12,
    characters: list[dict[str, Any]] | None = None,
    story_ledger: dict[str, Any] | None = None,
    lorebook_entries: list[dict[str, Any]] | None = None,
    continuity_summary: str = "",
    prev_fingerprint: dict[str, Any] | None = None,
    season_plan: dict[str, Any] | None = None,
    style_exemplars: list[str] | None = None,
    pitch_count: int | None = None,
    enable_blind_attribution: bool = True,
    blind_min_accuracy: float = 0.80,
    enable_dsr_prose: bool | None = None,
    enable_ibsen_roleplay: bool | None = None,
    enable_humanizer: bool | None = None,
    ibsen_max_turns: int = 4,
    engine: str = "h3",
    aspect: str = "vertical",
    output_format: str = "studio_shots",
    max_rounds: int = 2,
    target_score: int = 85,
    settings: dict[str, Any] | None = None,
    llm_caller: StageLLMCaller | None = None,
    initial_draft: dict[str, Any] | None = None,
    log_fn: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """执行完整多智能体编剧室（v5.0）：Lorebook Hybrid RAG + StoryGraph/DraMaze -> 3路提案择优 -> 结构师 -> IBSEN隔离角色飙戏 -> DSR零JSON自由文学起稿 -> 双层对白医生 -> huoren-write活人感去AI味精修 -> 盲测归因+空间防瞬移+StoryGraph穿帮雷达+6维裁判分级回炉 -> 视听导演。"""
    t_start = time.time()
    log = log_fn or (lambda _m: None)
    st = dict(settings or {})
    chars = list(characters or [])
    base_ledger = normalize_story_ledger(story_ledger)
    n_scenes = max(2, min(8, int(num_scenes or 5)))
    n_shots = max(4, min(24, int(num_shots or 12)))
    max_rd = max(1, min(4, int(max_rounds or 2)))
    tgt = max(65, min(98, int(target_score or 85)))
    p_cnt = int(pitch_count if pitch_count is not None else (st.get("writers_room_pitch_count") if st.get("writers_room_pitch_count") is not None else 3))
    p_cnt = max(1, min(3, p_cnt))

    # 生产环境默认全开 DSR / IBSEN / Humanizer；旧版单测透传自定义 llm_caller 且未显式声明时自动兼容关闭
    def _resolve_toggle(arg_val: bool | None, st_key: str) -> bool:
        if arg_val is not None:
            return bool(arg_val)
        if st_key in st and st[st_key] is not None:
            return bool(st[st_key])
        return llm_caller is None

    use_dsr = _resolve_toggle(enable_dsr_prose, "writers_room_dsr_prose")
    use_ibsen = _resolve_toggle(enable_ibsen_roleplay, "writers_room_ibsen_roleplay")
    use_humanizer = _resolve_toggle(enable_humanizer, "writers_room_humanizer")

    models_used: dict[str, str] = {}
    pitch_selection: dict[str, Any] | None = None
    winning_pitch: dict[str, Any] | None = None
    ibsen_res: dict[str, Any] | None = None
    dsr_prose = ""
    humanizer_meta: dict[str, Any] = {"applied": False, "model": "", "rollback_reason": "disabled"}

    # ---------- Stage 0: 超长剧 Lorebook Hybrid RAG 精准召回 ----------
    char_names_q = [str(c.get("name") or "").strip() for c in chars if isinstance(c, dict) and c.get("name")]
    lore_hits = (
        lb.query_lorebook_hybrid(
            lorebook_entries,
            f"{title} {topic}",
            entities=char_names_q,
            current_ep=episode_num,
            top_k=12,
        )
        if lorebook_entries else []
    )
    if lore_hits:
        log(f"[WRITERS ROOM] Lorebook Hybrid RAG 命中 {len(lore_hits)}/{len(lorebook_entries or [])} 条历史记忆与暗桩")

    # ---------- Stage 1a + 1b + 1.8 + 2a + 2b + 2.4 ----------
    if initial_draft is not None:
        architect_plan = dict(initial_draft)
        cur_draft = dict(initial_draft)
        log("[WRITERS ROOM] 载入既有剧本初稿，直入去 AI 味精修与多轮审稿闭环")
        if use_humanizer:
            cur_draft, humanizer_meta = _run_humanizer_pass(
                cur_draft,
                characters=chars,
                story_ledger=base_ledger,
                genre=genre,
                settings=st,
                llm_caller=llm_caller,
                log=log,
            )
            if humanizer_meta.get("model"):
                models_used["humanize"] = humanizer_meta["model"]
    else:
        if p_cnt >= 2:
            log(f"[WRITERS ROOM] Stage 1a 创意头脑风暴：{p_cnt} 路差异化反转提案横向择优...")
            bs_prompt = _build_pitch_brainstorm_prompt(
                topic=topic, title=title, genre=genre, pitch_count=p_cnt,
                characters=chars, story_ledger=base_ledger,
                prev_fingerprint=prev_fingerprint, season_plan=season_plan,
                episode_num=episode_num, lorebook_hits=lore_hits,
            )
            try:
                m_bs, bs_res = invoke_stage_json("architect", bs_prompt, st, temperature=0.82, llm_caller=llm_caller)
                if bs_res and isinstance(bs_res.get("pitches"), list) and bs_res["pitches"]:
                    models_used["brainstorm"] = m_bs
                    win_id = str(bs_res.get("winner_id") or "").strip().upper()
                    winning_pitch = next(
                        (p for p in bs_res["pitches"] if isinstance(p, dict) and str(p.get("id") or "").strip().upper() == win_id),
                        None,
                    )
                    if winning_pitch is None:
                        pitches_valid = [p for p in bs_res["pitches"] if isinstance(p, dict)]
                        winning_pitch = max(pitches_valid, key=lambda x: float(x.get("score") or 0)) if pitches_valid else None
                    pitch_selection = {
                        "pitches": bs_res["pitches"][:3],
                        "winner_id": (winning_pitch or {}).get("id") or win_id,
                        "selection_reason": str(bs_res.get("selection_reason") or "").strip(),
                    }
                    log(
                        f"[WRITERS ROOM] Stage 1a 择优完成 ({m_bs}): 胜出方案 [{pitch_selection['winner_id']}] "
                        f"《{(winning_pitch or {}).get('episode_title') or title}》 — {pitch_selection['selection_reason'][:80]}"
                    )
            except Exception as exc:
                log(f"[WRITERS ROOM] Stage 1a 提案择优跳过并直入架构: {exc}")

        log(f"[WRITERS ROOM] Stage 1b 故事结构师起草 {n_scenes} 场严密因果、空间动线与实体图谱骨架...")
        arch_prompt = _build_architect_prompt(
            topic=topic, title=title, genre=genre, num_scenes=n_scenes,
            characters=chars, story_ledger=base_ledger,
            continuity_summary=continuity_summary, episode_num=episode_num,
            winning_pitch=winning_pitch, prev_fingerprint=prev_fingerprint,
            season_plan=season_plan, lorebook_hits=lore_hits,
        )
        m_arch, architect_plan = invoke_stage_json("architect", arch_prompt, st, temperature=0.72, llm_caller=llm_caller)
        models_used["architect"] = m_arch
        if not architect_plan or not architect_plan.get("scenes"):
            raise RuntimeError("故事结构师未返回有效场次结构 JSON")
        log(f"[WRITERS ROOM] Stage 1b 完成 ({m_arch}): 《{architect_plan.get('episode_title') or title}》 共 {len(architect_plan.get('scenes') or [])} 场")

        # ---------- Stage 1.8: IBSEN 隔离多角色分身片场即兴飙戏 ----------
        if use_ibsen and len(chars) >= 2:
            log("[WRITERS ROOM] Stage 1.8 IBSEN 隔离角色分身飙戏（盲视对手底牌，激发真博弈台词）...")
            ibsen_res = run_ibsen_scene_improvisation(
                architect_plan,
                characters=chars,
                story_ledger=base_ledger,
                settings=st,
                llm_caller=llm_caller,
                max_turns=ibsen_max_turns,
                log_fn=log,
            )
            if ibsen_res and not ibsen_res.get("skipped"):
                if ibsen_res.get("models"):
                    models_used["ibsen_roleplay"] = ",".join(ibsen_res["models"])
                log(
                    f"[WRITERS ROOM] Stage 1.8 飙戏完成: 第 {ibsen_res.get('scene_idx')} 场 "
                    f"({' vs '.join(ibsen_res.get('participants') or [])}) 共 {len(ibsen_res.get('turns') or [])} 轮"
                )

        # ---------- Stage 2a: DSR Beyond Direct Generation 零 JSON 自由文学创作 ----------
        if use_dsr:
            log("[WRITERS ROOM] Stage 2a DSR 自由文学创作（卸掉 JSON 枷锁，纯文学沉浸式写活全集对白与暗流）...")
            prose_prompt = _build_dsr_prose_prompt(
                architect_plan=architect_plan,
                characters=chars,
                story_ledger=base_ledger,
                genre=genre,
                episode_num=episode_num,
                lorebook_hits=lore_hits,
                ibsen_result=ibsen_res,
            )
            try:
                m_prose, raw_prose = invoke_stage_text("prose_draft", prose_prompt, st, temperature=0.82, llm_caller=llm_caller)
                if raw_prose and len(raw_prose.strip()) >= 40:
                    dsr_prose = raw_prose.strip()
                    models_used["prose_draft"] = m_prose
                    log(f"[WRITERS ROOM] Stage 2a DSR 自由文学母稿完成 ({m_prose}): {len(dsr_prose)} 字")
            except Exception as exc:
                log(f"[WRITERS ROOM] Stage 2a DSR 自由起稿跳过并直入对白编译: {exc}")

        # ---------- Stage 2b: 对白医生（忠实编译 DSR 文学母稿/IBSEN 火花 -> 双层剧本 JSON） ----------
        log("[WRITERS ROOM] Stage 2b 对白医生按机械语态卡与潜台词规范编译双层剧本...")
        dlg_prompt = _build_dialogue_prompt(
            architect_plan=architect_plan, characters=chars, story_ledger=base_ledger,
            genre=genre, episode_num=episode_num, style_exemplars=style_exemplars,
            lorebook_hits=lore_hits, dsr_prose=dsr_prose,
            ibsen_transcript=str((ibsen_res or {}).get("formatted_transcript") or ""),
        )
        m_dlg, cur_draft = invoke_stage_json("dialogue", dlg_prompt, st, temperature=0.70, llm_caller=llm_caller)
        models_used["dialogue"] = m_dlg
        if not cur_draft or not cur_draft.get("scenes"):
            raise RuntimeError("对白医生未返回有效双层文学剧本 JSON")
        if not cur_draft.get("ledger_updates") and architect_plan.get("ledger_updates"):
            cur_draft["ledger_updates"] = architect_plan["ledger_updates"]
        log(f"[WRITERS ROOM] Stage 2b 初稿完成 ({m_dlg})")

        # ---------- Stage 2.4: huoren-write 中文活人感去 AI 味精修 ----------
        if use_humanizer:
            cur_draft, humanizer_meta = _run_humanizer_pass(
                cur_draft,
                characters=chars,
                story_ledger=base_ledger,
                genre=genre,
                settings=st,
                llm_caller=llm_caller,
                log=log,
            )
            if humanizer_meta.get("model"):
                models_used["humanize"] = humanizer_meta["model"]

    # ---------- Stage 3: 空间防瞬移 + StoryGraph 穿帮雷达 + AI味硬检 + 盲测归因 + 6 维严苛裁判 + 分级回炉 ----------
    rounds_history: list[dict[str, Any]] = []
    best_draft = cur_draft
    best_eval: dict[str, Any] = {"overall_score": -1, "scores": {}, "findings": [], "summary": ""}
    best_blind_attr: dict[str, Any] | None = None
    best_spatial: dict[str, Any] | None = None
    best_ai_flavor: dict[str, Any] | None = None
    best_storygraph: dict[str, Any] | None = None

    for rd in range(1, max_rd + 1):
        det = audit_writers_room_draft(cur_draft, characters=chars, story_ledger=base_ledger)
        spatial_rep = det.get("spatial_blocking") or audit_spatial_blocking(cur_draft)
        ai_flavor_rep = det.get("ai_flavor_audit") or audit_chinese_ai_flavor(cur_draft)
        sg_rep = det.get("storygraph_audit") or audit_storygraph_continuity(cur_draft, story_ledger=base_ledger)
        blind_attr: dict[str, Any] | None = None
        if enable_blind_attribution:
            blind_attr = run_blind_line_attribution(
                cur_draft,
                characters=chars,
                settings=st,
                llm_caller=llm_caller,
                min_accuracy=blind_min_accuracy,
                use_llm=True,
            )
            if blind_attr.get("model"):
                models_used["blind_attribution"] = blind_attr["model"]
            if not blind_attr.get("skipped"):
                log(
                    f"[WRITERS ROOM] Stage 2.8 盲测去角色名台词归因 ({blind_attr.get('method')}): "
                    f"准确率 {blind_attr['accuracy'] * 100:.0f}% ({blind_attr['correct_lines']}/{blind_attr['total_lines']})"
                )
                if not blind_attr.get("passed"):
                    det["findings"].extend(blind_attr["findings"])
                    det["scores"]["character_voice"] = min(
                        int(det["scores"]["character_voice"]),
                        max(35, int(round(blind_attr["accuracy"] * 95))),
                    )

        crit_prompt = _build_critic_prompt(
            draft=cur_draft, characters=chars, story_ledger=base_ledger,
            det_audit=det, target_score=tgt, episode_num=episode_num,
            prev_fingerprint=prev_fingerprint, lorebook_hits=lore_hits,
            blind_attribution=blind_attr,
        )
        m_crit, llm_crit = invoke_stage_json("critic", crit_prompt, st, temperature=0.32, llm_caller=llm_caller)
        models_used["critic"] = m_crit
        ev = _merge_critic_scores(det, llm_crit)
        rev_route = "structural+dialogue" if _needs_structural_revision(ev) else "dialogue_only"
        rounds_history.append({
            "round": rd,
            "overall_score": ev["overall_score"],
            "scores": ev["scores"],
            "error_count": ev["error_count"],
            "findings_count": len(ev["findings"]),
            "revision_route": rev_route,
            "blind_accuracy": None if (not blind_attr or blind_attr.get("skipped")) else blind_attr["accuracy"],
            "spatial_teleports": len(spatial_rep.get("teleports") or []),
            "em_dash_ratio": ai_flavor_rep.get("em_dash_ratio", 0.0),
            "storygraph_errors": sum(1 for x in (sg_rep.get("findings") or []) if x.get("severity") == "error"),
            "summary": ev["summary"],
            "findings": ev["findings"],
        })
        log(
            f"[WRITERS ROOM] Stage 3 第 {rd}/{max_rd} 轮审稿 ({m_crit}): "
            f"综合 {ev['overall_score']}/100 (目标 {tgt}) | 分项={ev['scores']} | 缺陷={len(ev['findings'])} 项"
        )
        if ev["overall_score"] > best_eval["overall_score"]:
            best_draft = cur_draft
            best_eval = ev
            best_blind_attr = blind_attr
            best_spatial = spatial_rep
            best_ai_flavor = ai_flavor_rep
            best_storygraph = sg_rep
        if ev["overall_score"] >= tgt and ev["error_count"] == 0:
            log(f"[WRITERS ROOM] 第 {rd} 轮已达标 ({ev['overall_score']} >= {tgt})，锁定文学定稿！")
            break
        if rd < max_rd:
            if rev_route == "structural+dialogue":
                log(f"[WRITERS ROOM] 检出结构/空间因果短板，先由结构师修补骨架（第 {rd + 1} 轮），再由对白医生精修台词...")
                s_prompt = _build_architect_prompt(
                    topic=topic, title=title, genre=genre, num_scenes=n_scenes,
                    characters=chars, story_ledger=base_ledger,
                    continuity_summary=continuity_summary, episode_num=episode_num,
                    winning_pitch=winning_pitch, prev_fingerprint=prev_fingerprint,
                    season_plan=season_plan, lorebook_hits=lore_hits,
                    structural_feedback=ev["findings"], previous_plan=architect_plan,
                )
                try:
                    m_sr, fixed_plan = invoke_stage_json("architect", s_prompt, st, temperature=0.55, llm_caller=llm_caller)
                    if fixed_plan and fixed_plan.get("scenes"):
                        architect_plan = fixed_plan
                        models_used[f"architect_r{rd + 1}"] = m_sr
                except Exception as exc:
                    log(f"[WRITERS ROOM] 结构修补跳过，沿用原骨架进对白重写: {exc}")
            else:
                log(f"[WRITERS ROOM] 结构过关，定向打回对白医生精修潜台词与角色声线（第 {rd + 1} 轮）...")

            rw_prompt = _build_dialogue_prompt(
                architect_plan=architect_plan,
                characters=chars,
                story_ledger=base_ledger,
                genre=genre,
                episode_num=episode_num,
                style_exemplars=style_exemplars,
                lorebook_hits=lore_hits,
                dsr_prose=dsr_prose,
                rewrite_feedback=ev["findings"],
                previous_draft=cur_draft,
            )
            m_rw, next_draft = invoke_stage_json("dialogue", rw_prompt, st, temperature=0.66, llm_caller=llm_caller)
            models_used[f"dialogue_r{rd + 1}"] = m_rw
            if next_draft and next_draft.get("scenes"):
                if not next_draft.get("ledger_updates") and architect_plan.get("ledger_updates"):
                    next_draft["ledger_updates"] = architect_plan["ledger_updates"]
                cur_draft = next_draft
                if use_humanizer:
                    rw_af = audit_chinese_ai_flavor(cur_draft)
                    if rw_af.get("findings"):
                        cur_draft, hum_rw_meta = _run_humanizer_pass(
                            cur_draft,
                            characters=chars,
                            story_ledger=base_ledger,
                            genre=genre,
                            settings=st,
                            llm_caller=llm_caller,
                            log=log,
                        )
                        if hum_rw_meta.get("applied"):
                            humanizer_meta = hum_rw_meta
                            if hum_rw_meta.get("model"):
                                models_used[f"humanize_r{rd + 1}"] = hum_rw_meta["model"]
            else:
                log("[WRITERS ROOM] 定向重写未返回有效 JSON，保留当前最高分版本")
                break

    # ---------- Stage 4: 视听导演转译 ----------
    log(f"[WRITERS ROOM] Stage 4/4 视听导演将终审锁定剧本转译为 {output_format} 分镜...")
    dir_prompt = _build_director_prompt(
        locked_draft=best_draft,
        characters=chars,
        engine=engine,
        aspect=aspect,
        output_format=output_format,
        num_shots=n_shots,
        preset=genre,
        continuity_summary=continuity_summary,
    )
    director_spec: dict[str, Any] | None = None
    try:
        m_dir, director_spec = invoke_stage_json("director", dir_prompt, st, temperature=0.45, llm_caller=llm_caller)
        models_used["director"] = m_dir
    except Exception as exc:
        log(f"[WRITERS ROOM] 导演阶段调用异常，启用确定性转译兜底: {exc}")
        models_used["director"] = "fallback_rules"

    if output_format == "h3_scenes":
        if not director_spec or not director_spec.get("h3_scenes"):
            director_spec = _draft_to_fallback_shots(best_draft, output_format="h3_scenes")
        if isinstance(director_spec.get("h3_scenes"), list) and director_spec["h3_scenes"]:
            director_spec["h3_scenes"] = cine.enforce_camera_choreography(director_spec["h3_scenes"])
            director_spec["camera_choreography_audit"] = cine.audit_camera_choreography(director_spec["h3_scenes"])
    else:
        if not director_spec or not director_spec.get("shots"):
            director_spec = _draft_to_fallback_shots(best_draft, output_format="studio_shots")
        if isinstance(director_spec.get("shots"), list) and director_spec["shots"]:
            director_spec["shots"] = cine.enforce_storyboard_diversity(director_spec["shots"])
            director_spec["shots"] = cine.enforce_camera_choreography(director_spec["shots"])
            director_spec["storyboard_audit"] = cine.audit_storyboard_diversity(director_spec["shots"])
            director_spec["camera_choreography_audit"] = cine.audit_camera_choreography(director_spec["shots"])

    # ---------- 更新跨集因果伏笔账本 + StoryGraph/DraMaze 冷却记忆 + 沉淀超长剧 Lorebook 条目 ----------
    ep_tag = f"ep{int(episode_num):02d}"
    ledger_delta = dict(best_draft.get("ledger_updates") or architect_plan.get("ledger_updates") or {})
    if not ledger_delta.get("episode_log") and best_draft.get("logline"):
        ledger_delta["episode_log"] = [f"{best_draft.get('episode_title') or title}：{best_draft['logline']}"]
    if not ledger_delta.get("trope_cooldown") and isinstance(winning_pitch, dict) and winning_pitch.get("angle"):
        ledger_delta["trope_cooldown"] = [{
            "twist_type": str(winning_pitch.get("angle") or "").strip()[:60],
            "conflict_pattern": str(best_draft.get("logline") or "").strip()[:60],
        }]
    updated_ledger = merge_story_ledger(base_ledger, ledger_delta, episode_tag=ep_tag)
    new_lore_entries = lb.extract_lore_entries_from_writers_room(
        {"literary_script": best_draft, "updated_story_ledger": updated_ledger},
        episode_num=episode_num,
    )

    elapsed = round(time.time() - t_start, 2)
    log(f"[WRITERS ROOM DONE] 终审评分 {best_eval['overall_score']}/100 | 共 {len(rounds_history)} 轮 | 耗时 {elapsed}s")

    return {
        "episode_title": str(best_draft.get("episode_title") or title or f"第{episode_num}集").strip(),
        "logline": str(best_draft.get("logline") or "").strip(),
        "hook_3s": str(best_draft.get("hook_3s") or "").strip(),
        "cliffhanger": str(best_draft.get("cliffhanger") or "").strip(),
        "overall_score": best_eval["overall_score"],
        "scores": best_eval["scores"],
        "summary": best_eval["summary"],
        "findings": best_eval["findings"],
        "rounds": rounds_history,
        "pitch_selection": pitch_selection,
        "ibsen_improvisation": ibsen_res,
        "dsr_prose": dsr_prose,
        "humanizer": humanizer_meta,
        "ai_flavor_audit": best_ai_flavor,
        "storygraph_audit": best_storygraph,
        "blind_attribution": best_blind_attr,
        "spatial_blocking": best_spatial,
        "lorebook_hits": lore_hits,
        "new_lore_entries": new_lore_entries,
        "models_used": models_used,
        "elapsed_sec": elapsed,
        "literary_script": best_draft,
        "director_spec": director_spec,
        "updated_story_ledger": updated_ledger,
        "output_format": output_format,
    }


def render_writers_room_markdown(result: dict[str, Any]) -> str:
    """将多智能体编剧室产物格式化为易读 Markdown 审稿与文学剧本报告。"""
    lines = [
        f"# 多智能体编剧室成稿报告：{result.get('episode_title', '')}",
        f"- 综合终审评分：{result.get('overall_score', 0)}/100（共 {len(result.get('rounds') or [])} 轮迭代，耗时 {result.get('elapsed_sec', 0)}s）",
        f"- 阶段模型路由：{json.dumps(result.get('models_used') or {}, ensure_ascii=False)}",
        f"- 核心冲突（Logline）：{result.get('logline', '')}",
        f"- 黄金 3 秒钩子：{result.get('hook_3s', '')}",
        f"- 结尾悬念（Cliffhanger）：{result.get('cliffhanger', '')}",
        f"- 总监终评：{result.get('summary', '')}",
    ]
    ps = result.get("pitch_selection")
    if isinstance(ps, dict) and ps.get("pitches"):
        lines.append(f"\n## 3 路提案头脑风暴择优（胜出：方案 {ps.get('winner_id', '')}）")
        if ps.get("selection_reason"):
            lines.append(f"- 选中理由：{ps['selection_reason']}")
        for p in ps["pitches"]:
            if isinstance(p, dict):
                mark = "★ 胜出" if str(p.get("id") or "") == str(ps.get("winner_id") or "") else "备选"
                lines.append(
                    f"- [{mark} · 方案 {p.get('id')} / {p.get('angle', '')} / {p.get('score', '')}分] 《{p.get('episode_title', '')}》：{p.get('logline', '')} | 反套路亮点：{p.get('anti_formula_edge', '')}"
                )
    lines.append("\n## 迭代打分轨迹")
    for rd in result.get("rounds") or []:
        ba_tag = f" | 盲测归因={rd['blind_accuracy'] * 100:.0f}%" if rd.get("blind_accuracy") is not None else ""
        lines.append(
            f"- 第 {rd.get('round')} 轮：**{rd.get('overall_score')}/100** ({rd.get('revision_route', '')}{ba_tag}) | 分项={json.dumps(rd.get('scores') or {}, ensure_ascii=False)} | 缺陷 {rd.get('findings_count', 0)} 项 — {rd.get('summary', '')}"
        )
    ba = result.get("blind_attribution")
    if isinstance(ba, dict) and not ba.get("skipped"):
        lines.append(
            f"\n## 盲测去角色名台词归因（{ba.get('method', '')}）\n"
            f"- 归因准确率：{ba.get('accuracy', 0) * 100:.1f}%（{ba.get('correct_lines', 0)}/{ba.get('total_lines', 0)}，及格线 {ba.get('min_accuracy', 0.8) * 100:.0f}%，{'通过' if ba.get('passed') else '待强化声线'}）"
        )
        for cf in (ba.get("confused") or [])[:5]:
            lines.append(f"- 混淆句 [{cf.get('id')}/第{cf.get('scene_idx')}场]：「{cf.get('line', '')}」（实为 {cf.get('actual')}，误判为 {cf.get('predicted')}）")
    ib = result.get("ibsen_improvisation")
    if isinstance(ib, dict) and not ib.get("skipped") and ib.get("turns"):
        lines.append(
            f"\n## IBSEN 隔离角色分身片场飙戏实录（第 {ib.get('scene_idx')} 场 · {' vs '.join(ib.get('participants') or [])}）"
        )
        for t in ib["turns"]:
            if isinstance(t, dict):
                lines.append(f"- 轮{t.get('turn')} {t.get('speaker')}（动作：{t.get('action', '')}）：「{t.get('line', '')}」（暗想：{t.get('inner_thought', '')}）")
    hum = result.get("humanizer")
    af = result.get("ai_flavor_audit")
    if isinstance(hum, dict) and hum.get("model"):
        status = "已生效" if hum.get("applied") else f"已回滚({hum.get('rollback_reason', '')})"
        lines.append(
            f"\n## huoren-write 中文活人感去 AI 味精修（{status} · {hum.get('model')}）\n"
            f"- 破折号腔占比：{float(hum.get('before_em_dash_ratio') or 0) * 100:.0f}% -> {float(hum.get('after_em_dash_ratio') or 0) * 100:.0f}% | "
            f"AI 模板/工整排比命中：{hum.get('before_flavor_hits', 0)} -> {hum.get('after_flavor_hits', 0)}"
        )
    elif isinstance(af, dict):
        lines.append(
            f"\n## 中文活人感体检（{'通过' if af.get('passed') else '有待精修'}）\n"
            f"- 破折号腔占比：{float(af.get('em_dash_ratio') or 0) * 100:.0f}% | AI 模板命中：{af.get('flavor_hits', 0)} | 排比命中：{af.get('parallel_hits', 0)}"
        )
    sg = result.get("storygraph_audit")
    if isinstance(sg, dict) and sg.get("findings"):
        lines.append(f"\n## StoryGraph 实体状态图谱穿帮检查（{'通过' if sg.get('passed') else '检出穿帮'}）")
        for sf in sg["findings"][:6]:
            lines.append(f"- [{sf.get('severity', 'warn')}/第{sf.get('scene_idx', 0)}场] {sf.get('issue', '')}")
    sb = result.get("spatial_blocking")
    if isinstance(sb, dict) and sb.get("tracked_characters"):
        lines.append(
            f"\n## 跨场空间动线与防瞬移校验（{'通过' if sb.get('passed') else '检出穿帮'}，追踪 {sb.get('tracked_characters')} 人）"
        )
        for ch, segs in (sb.get("trails") or {}).items():
            path_txt = " -> ".join(
                f"S{seg['scene_idx']}[{seg['start']}->{seg['end']}" + (f"({seg['transition_reason'][:20]})" if seg.get("transition_reason") else "") + "]"
                for seg in segs
            )
            lines.append(f"- {ch}：{path_txt}")
    lh = result.get("lorebook_hits") or []
    if lh:
        lines.append(f"\n## 超长剧 Lorebook Hybrid RAG 精准召回（{len(lh)} 条）")
        for h in lh[:8]:
            lines.append(f"- [EP{int(h.get('episode_num') or 0):02d}/{h.get('category', 'event')}] {h.get('title', '')}：{h.get('content', '')}")
    lines.append("\n## 终审锁定双层文学剧本（含隐藏目标 / 潜台词 / 泄密动作 / 空间动线）")
    lit = result.get("literary_script") or {}
    for sc in lit.get("scenes") or []:
        lines.append(f"\n### 第 {sc.get('scene_idx')} 场 · {sc.get('location', '')}（{sc.get('emotion', '')}）")
        if sc.get("conflict"):
            lines.append(f"- 对抗焦点：{sc['conflict']}")
        if sc.get("twist"):
            lines.append(f"- 局势转折：{sc['twist']}")
        if isinstance(sc.get("spatial_state"), dict) and sc["spatial_state"]:
            sp_items = [
                f"{ch}({st.get('start', '')}->{st.get('end', '')}" + (f" · {st['transition_reason']}" if st.get("transition_reason") else "") + ")"
                for ch, st in sc["spatial_state"].items() if isinstance(st, dict)
            ]
            if sp_items:
                lines.append(f"- 空间动线：{'；'.join(sp_items)}")
        for b in sc.get("beats") or []:
            spk = b.get("speaker") or "【动作/反应拍】"
            line_txt = f"「{b['line']}」" if b.get("line") else "（无对白）"
            lines.append(f"- `t={b.get('at', 0)}s` {spk} {line_txt}")
            if b.get("objective") or b.get("subtext"):
                lines.append(f"  - 隐藏目标：{b.get('objective', '')} ｜ 潜台词：{b.get('subtext', '')}")
            if b.get("physical_tell"):
                lines.append(f"  - 泄密动作：{b['physical_tell']}（视线：{b.get('eyeline_hint', '')}）")
    ld = normalize_story_ledger(result.get("updated_story_ledger"))
    lines.append("\n## 更新后的跨集因果伏笔账本（Story Ledger）")
    if ld["open_hooks"]:
        lines.append("### 未回收伏笔")
        for h in ld["open_hooks"]:
            lines.append(f"- [{h['id']}/{h['urgency']}] {h['setup']}（{h.get('planted_ep', '')}）")
    if ld["paid_off_hooks"]:
        lines.append("### 已推进/回收伏笔")
        for h in ld["paid_off_hooks"]:
            lines.append(f"- [{h['id']}] {h['setup']} -> {h.get('payoff', '')}（{h.get('resolved_ep', '')}）")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m filmkit.writers_room", description="FilmKit 多智能体编剧室 CLI")
    ap.add_argument("--topic", required=True, help="本集剧情梗概或创作指令")
    ap.add_argument("--title", default="", help="分集标题")
    ap.add_argument("--ep", type=int, default=1, help="集数序号")
    ap.add_argument("--genre", default="古装历史悬疑精品短剧", help="题材风格")
    ap.add_argument("--scenes", type=int, default=5, help="场次数（2~8）")
    ap.add_argument("--shots", type=int, default=12, help="目标分镜数（studio_shots 模式）")
    ap.add_argument("--pitches", type=int, default=3, help="3 路提案头脑风暴数（1~3）")
    ap.add_argument("--format", dest="fmt", choices=["h3_scenes", "studio_shots"], default="h3_scenes")
    ap.add_argument("--rounds", type=int, default=2, help="审稿改稿最大轮次（1~4）")
    ap.add_argument("--target-score", type=int, default=86, help="达标分数线")
    ap.add_argument("--no-dsr", action="store_true", help="关闭 DSR 零 JSON 自由文学起稿阶段")
    ap.add_argument("--no-ibsen", action="store_true", help="关闭 IBSEN 隔离角色分身片场飙戏阶段")
    ap.add_argument("--no-humanizer", action="store_true", help="关闭 huoren-write 中文活人感去 AI 味精修关")
    ap.add_argument("--characters-json", default="", help="角色语态卡 JSON 文件路径")
    ap.add_argument("--ledger-json", default="", help="跨集因果伏笔账本 JSON 文件路径")
    ap.add_argument("--lorebook-json", default="", help="超长剧 Lorebook 记忆库 JSON 文件路径（自动 Hybrid RAG 检索并回写新条目）")
    ap.add_argument("--prev-script", default="", help="可选：上一集制片脚本路径，自动提取结构指纹防雷同与原声风格锚点")
    ap.add_argument("--export-script", default="", help="可选：一键导出可执行 MiniMax-H3 制片脚本 (.py) 路径")
    ap.add_argument("--project-slug", default="series", help="导出制片脚本时的项目 slug（如 xuanquan_zhi）")
    ap.add_argument("--project-name", default="", help="导出制片脚本时的项目中文名（如 悬泉置）")
    ap.add_argument("--template-script", default="", help="导出制片脚本时复用定妆照/声纹的上一集模板脚本路径（默认同 --prev-script）")
    ap.add_argument("--out-dir", required=True, help="输出目录")
    args = ap.parse_args(argv)

    from filmkit import production as prod
    prod.load_gemini_credentials()

    chars = json.loads(Path(args.characters_json).read_text(encoding="utf-8")) if args.characters_json and Path(args.characters_json).is_file() else []
    ledger = json.loads(Path(args.ledger_json).read_text(encoding="utf-8")) if args.ledger_json and Path(args.ledger_json).is_file() else {}
    lore_entries: list[dict[str, Any]] = []
    lore_path = Path(args.lorebook_json) if args.lorebook_json else None
    if lore_path and lore_path.is_file():
        raw_lb = json.loads(lore_path.read_text(encoding="utf-8"))
        lore_entries = raw_lb if isinstance(raw_lb, list) else list(raw_lb.get("entries") or [])
    prev_fp = None
    exemplars: list[str] = []
    if args.prev_script and Path(args.prev_script).is_file():
        prev_spec, _ = prod.load_spec(Path(args.prev_script))
        prev_fp = extract_episode_structure_fingerprint({"title": prev_spec.title}, prev_spec.shots)
        exemplars = extract_style_exemplars([prev_spec.shots])
    res = run_writers_room(
        args.topic,
        title=args.title,
        episode_num=args.ep,
        genre=args.genre,
        num_scenes=args.scenes,
        num_shots=args.shots,
        pitch_count=args.pitches,
        characters=chars,
        story_ledger=ledger,
        lorebook_entries=lore_entries,
        prev_fingerprint=prev_fp,
        style_exemplars=exemplars,
        output_format=args.fmt,
        max_rounds=args.rounds,
        target_score=args.target_score,
        enable_dsr_prose=not args.no_dsr,
        enable_ibsen_roleplay=not args.no_ibsen,
        enable_humanizer=not args.no_humanizer,
        log_fn=lambda m: print(m, flush=True),
    )
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "writers_room_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "writers_room_report.md").write_text(render_writers_room_markdown(res), encoding="utf-8")
    (out_dir / "story_ledger_updated.json").write_text(
        json.dumps(res["updated_story_ledger"], ensure_ascii=False, indent=2), encoding="utf-8",
    )
    merged_lore = lb.merge_lore_entries(lore_entries, res.get("new_lore_entries") or [])
    (out_dir / "lorebook_updated.json").write_text(json.dumps(merged_lore, ensure_ascii=False, indent=2), encoding="utf-8")
    if lore_path is not None:
        lore_path.parent.mkdir(parents=True, exist_ok=True)
        lore_path.write_text(json.dumps(merged_lore, ensure_ascii=False, indent=2), encoding="utf-8")
    exported_info = ""
    if args.export_script:
        tpl_p = Path(args.template_script) if args.template_script else (Path(args.prev_script) if args.prev_script else None)
        _, sp = lb.export_h3_production_script(
            res,
            project_slug=args.project_slug or "series",
            project_name=args.project_name or args.project_slug or "精品短剧",
            episode_num=args.ep,
            characters=chars,
            out_path=Path(args.export_script),
            template_script_path=tpl_p,
        )
        exported_info = f" | EXPORTED_SCRIPT -> {sp}"
    print(f"SAVED -> {out_dir / 'writers_room_report.md'} | {out_dir / 'writers_room_result.json'}{exported_info}", flush=True)


if __name__ == "__main__":
    main()
