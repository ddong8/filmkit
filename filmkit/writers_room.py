"""多智能体编剧室（Writers' Room v2 · FilmKit v4.8）。

基于 2025-2026 顶会与短剧工业化实证方法（ICLR 2025 Agents' Room、SIGGRAPH Asia FilmAgent、
DramaBench / CML-Bench / STAGE、R2 因果账本与微短剧双层潜台词工作流），把「写好故事」与
「填视听分镜工程 JSON」彻底解耦，并拉齐行业最优的 5 阶段闭环与跨模型接力：

1) Stage 1 · 3 路差异化大纲头脑风暴 + 横向盲选择优（Diverge-then-Select Architect）：
   先结合项目圣经、全季弧光（Season Plan）、上一集结构指纹（防连续两集三板斧复刻）与跨集因果
   伏笔账本（Story Ledger），并行生成 3 个反转路径截然不同的提案，由裁判盲选最优提案后再细化
   为 5 场高密度戏剧结构（完全不碰镜头/JSON 技术字段）。
2) Stage 2 · 对白医生（内置分题材正反 Few-Shot 标杆库 + 历史高分集风格锚点 + 机械人物语态卡）：
   输出带 objective（隐藏目标）/ subtext（潜台词）/ physical_tell（泄密微动作）/ line（出口台词）
   的双层剧本，杜绝全员播音腔（Voice Collapse）与体检报告式直白台词。支持独立配置 OpenAI 兼容网关
   （如 oneapi.aiphacas.com）动态自动发现最新 Claude 模型做中文对白精修接力。
3) Stage 2.5 · 独立演员围读试戏与口语节奏硬检（Table-Read & Anti-Collapse Audit）：
   独立校验跨角色句长差异度（防 Voice Collapse）、每场台词总字数 vs 10-15 秒物理可播时长上限、
   角色禁词与信息差盲区（blind_to）穿帮。
4) Stage 3 · 严苛 6 维裁判 + 结构级/对白级智能定向回炉闭环（Structural & Dialogue Revision Routing）：
   完整传递全剧本（严禁截断尾场！），融合确定性硬检与 6 维 LLM 裁判打分。当结构维度
   （hook / pacing_density / causality / continuity_payoff）低分或存在逻辑硬伤时，先由故事
   结构师修补场次因果与脱身逻辑，再由对白医生精修台词；全程保留得分最高版本。
5) Stage 4 · 视听导演转译（Director）：
   把终审锁定文学剧本转译为演播台分镜（studio_shots）或 MiniMax-H3 10-15 秒整场戏脚本
   （h3_scenes），自动落盘更新后的因果伏笔账本供下一集继承。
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

WRITERS_ROOM_STAGES = ("architect", "dialogue", "critic", "director", "blind_attribution")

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

    return {
        "open_hooks": _clean_hooks(d.get("open_hooks"), resolved=False),
        "paid_off_hooks": _clean_hooks(d.get("paid_off_hooks"), resolved=True),
        "knowledge_gaps": kg,
        "relationships": _clean_str_map(d.get("relationships")),
        "prop_states": _clean_str_map(d.get("prop_states")),
        "episode_log": ep_log,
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

    return normalize_story_ledger({
        "open_hooks": open_hooks,
        "paid_off_hooks": paid,
        "knowledge_gaps": kg,
        "relationships": rels,
        "prop_states": props,
        "episode_log": ep_log[-30:],
    })


def format_story_ledger_prompt(ledger_raw: Any) -> str:
    """将因果伏笔账本渲染为高信噪比编剧上下文。"""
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
    """按编剧阶段解析路由：支持对白精修单独走 Claude/DeepSeek 等 OpenAI 兼容网关（支持 auto:claude 动态选型）。"""
    st = settings or {}
    stg = stage if stage in WRITERS_ROOM_STAGES else "architect"
    cfg_stg = "critic" if stg == "blind_attribution" else stg
    main_provider = str(st.get("llm_provider") or "gemini").strip().lower()
    stage_model = str(st.get(f"writers_room_{cfg_stg}_model") or "").strip()

    if stg == "dialogue":
        d_base = str(st.get("writers_room_dialogue_base_url") or os.environ.get("FILMKIT_DIALOGUE_LLM_BASE_URL") or "").strip()
        d_key = str(st.get("writers_room_dialogue_api_key") or os.environ.get("FILMKIT_DIALOGUE_LLM_API_KEY") or "").strip()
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


def _call_openai_compat_text(base_url: str, api_key: str, model: str, prompt: str, *, temperature: float = 0.6, timeout: int = 150) -> str:
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    payload = {
        "model": model,
        "temperature": float(temperature),
        "messages": [
            {"role": "system", "content": "你是顶级华语爆款影视编剧室专家。请严格只输出有效 JSON 对象，不要附加 markdown 围栏或解释文字。"},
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
            "responseMimeType": "application/json",
            "temperature": float(temperature),
            "maxOutputTokens": 16384,
        }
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
        # MiniMax-H3 单场最长 15s（~60-68 字自然口播极限），超过 72 字必然急促抢拍
        if scene_spoken_chars > 72:
            issues.append({
                "severity": "warn", "category": "pacing_density", "scene_idx": s_idx,
                "issue": f"第 {s_idx} 场对白总字数达 {scene_spoken_chars} 字，超出 15 秒整场自然口播上限（约 62 字）",
                "rewrite_directive": "删去 1~2 句解释性废话或改用无台词动作/眼神拍承接，控制单场对白 <= 60 字",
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
                if n_u > 24:
                    long_lines += 1
                    findings.append({
                        "severity": "warn", "category": "pacing_density", "scene_idx": s_idx,
                        "issue": f"第 {s_idx} 场台词过长（{n_u} 字），短剧节奏拖沓且 AI 口型易抢拍",
                        "rewrite_directive": "压短至 8~18 字以内的锋利短句，删去铺垫废话",
                    })
                    scores["pacing_density"] -= 7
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

    # 合并跨场空间动线与物理防瞬移硬追踪
    spatial_rep = audit_spatial_blocking(draft)
    for sf in spatial_rep["findings"]:
        findings.append(sf)
        scores["causality"] -= 18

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
        "metrics": {
            "scene_count": len(scenes),
            "beat_count": len(all_beats),
            "spoken_count": spoken_total,
            "cliche_hits": cliche_hits,
            "subtext_missing": subtext_missing,
            "subtext_leaks": subtext_leaks,
            "long_lines": long_lines,
            "spatial_teleports": len(spatial_rep["teleports"]),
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
    ld_block = format_story_ledger_prompt(story_ledger)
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
    ld_block = format_story_ledger_prompt(story_ledger)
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
        f"1) 本集共规划恰好 {num_scenes} 场高密度推进戏（总时长约 65~85 秒，每场 11~15 秒、含 2~4 拍，单场对白严格 <= 55 字以保证自然口播节奏）；\n"
        "2) 黄金 3 秒（第 1 场第 1 拍）：开局即危机/反常证物/突发冲突，严禁天气描写、寒暄或背景旁白；\n"
        "3) 物理与空间因果严密：任何角色离开盯防、转场汇合、火场取证、突袭封口都必须写出经得起推敲的物理诱因与过场，严禁降智骗走或瞬移闪现；\n"
        "4) 严守信息差矩阵：每场明确「谁比谁多知道一条情报」，绝不允许角色说出自己尚不知情的情报；\n"
        "5) 结尾强悬念（Cliffhanger）必须真正落到末场的具体动作与台词拍中，严禁只写在摘要里。\n\n"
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
        '    "episode_log": ["本集一句话因果结案记录"]\n'
        "  }\n"
        "}\n"
    )


def _build_dialogue_prompt(
    *,
    architect_plan: dict[str, Any],
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    genre: str = "",
    style_exemplars: list[str] | None = None,
    lorebook_hits: list[dict[str, Any]] | None = None,
    rewrite_feedback: list[dict[str, Any]] | None = None,
    previous_draft: dict[str, Any] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger)
    lb_block = lb.format_lorebook_prompt(lorebook_hits)
    fs_block = pick_genre_few_shot(genre)
    ex_block = (
        "\n【本剧历史已定稿锋利原句风格锚点（延续同等质感与密度）】\n"
        + "\n".join(f"- {x}" for x in (style_exemplars or [])[:6])
        + "\n"
        if style_exemplars else ""
    )
    fb_block = ""
    if rewrite_feedback:
        fb_lines = [
            f"- [第{f.get('scene_idx') or '全'}场/{f.get('category', '')}] {f.get('issue', '')} -> 必须改法：{f.get('rewrite_directive', '')}"
            for f in rewrite_feedback[:15]
        ]
        fb_block = (
            "\n【本轮严苛审稿打回意见（必须逐条改透并完整保留全部 5 场高潮与结尾，严禁遗漏任何场次！）】\n"
            + "\n".join(fb_lines)
            + f"\n上一轮完整待改稿：\n{_dump_full_json(previous_draft or {}, max_chars=26000)}\n"
        )
    return (
        "你是华语顶流影视对白医生（Dialogue Doctor）兼演员围读导演（Table-Read Director）。\n"
        "请严格按照故事结构师的最新全部场次蓝图，写出极其自然、带刀锋与潜台词的「双层文学剧本」。\n\n"
        "去 AI 味与可拍性铁律（违者直接打回）：\n"
        "1) 严禁任何情绪总结词与 AI 模板腔（如：内心无比复杂、空气中弥漫、嘴角勾起、瞳孔地震、怒火中烧、怎么会这样、从长计议、令人震惊）；\n"
        "2) 强制双层潜台词：每一拍必须写 `objective`（想逼对方干什么）、`subtext`（藏在心底没明说的真实意图）、`physical_tell`（暴露真实情绪的细微物理动作），最后才写出口的 `line`；\n"
        "3) 嘴上永远不直接念出潜台词，也不允许角色替编剧做全知科普（严格遵守信息差矩阵 `blind_to`）；\n"
        "4) 严格拉开角色声线差距：对照机械语态卡与标杆原句，让每个角色句长、口癖、压迫感迥异；\n"
        "5) 单句口播严格控制在 6~18 字，每场对白总字数控制在 35~58 字（留出 1~2 个无台词动作/眼神拍制造呼吸感），且必须完整写满全部场次（从第 1 场到末场结尾定格一个不能少！）；\n"
        "6) 反平淡与去念稿铁律：严禁汇报总结体白开水台词（如「案子破了，但这笔账才刚起头」「今后务必双人核秤」）；每一句都必须带锋芒、反问、设套、打断或笑里藏刀，善用破折号「——」与省略号「……」制造真实换气停顿与语义急转；`tone` 必须写具体声学表演指示（如「先压低气声冷笑半拍再骤然咬字逼问」「急促喘气发颤语速骤快尾音破音」「咬牙低吼猛然拔高」），禁止只写「冷静/坚定/认真」等空泛标签；\n"
        "7) JSON 精简规范：`objective`/`subtext` 各限 25 字内、`physical_tell` 限 45 字内、`actor_ooc_check` 限 18 字内；文本内部引用一律用中文「」严禁使用未转义英文双引号。\n\n"
        f"{fs_block}\n{ex_block}\n"
        f"角色机械语态卡：\n{vc_block}\n\n"
        f"{ld_block}\n{lb_block}\n"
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
        '          "line": "6-18字口语化带锋芒中文台词（纯动作拍留空）",\n'
        '          "tone": "具体声学表演指示（如：先压低气声冷笑再突然咬字逼问 / 急促换气语速骤快尾音微颤）",\n'
        '          "eyeline_hint": "to_camera（所有开口说话特写/中景默认正脸直视镜头）|at_prop|ots|wide",\n'
        '          "actor_ooc_check": "演员围读一句自检"\n'
        "        }\n"
        "      ]\n"
        "    }\n"
        "  ],\n"
        '  "ledger_updates": { ...保留或补充自架构蓝图的伏笔/信息差/关系/道具更新... }\n'
        "}\n"
    )


def _build_critic_prompt(
    *,
    draft: dict[str, Any],
    characters: list[dict[str, Any]],
    story_ledger: dict[str, Any],
    det_audit: dict[str, Any],
    target_score: int,
    prev_fingerprint: dict[str, Any] | None = None,
    lorebook_hits: list[dict[str, Any]] | None = None,
    blind_attribution: dict[str, Any] | None = None,
) -> str:
    vc_block = format_voice_cards_prompt(characters)
    ld_block = format_story_ledger_prompt(story_ledger)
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
            f"1) 画幅：{ratio_hint}；保持原剧本全部场次顺序，每场时长 10~15 秒（24fps 对应 `length` 为 243/277/311/328/345 帧的 17k+5 网格）；\n"
            "2) 把文学剧本里的 `physical_tell` 转成精准英文电影画面与三拍微表演（`camera` 写明机位/焦段/有动机运镜，`action` 写明物理动作与可观测微表情，`micro_acting` 补强基线->眼神转移->生理反应）；\n"
            "3) 视线硬规范（必须遵守）：所有人物开口说话的特写和中景镜头默认必须使用 `eyeline: \"to_camera\"`（正脸 0 度对准镜头、双眼直视镜头自然说话，配合真实眨眼与微表情，严禁说话时把脸偏转 30~45° 看向画外）；仅纯远景入场(`wide`)、纯道具大特写(`at_prop`)或极少数背影过肩(`ots`)才使用非正对视线；\n"
            "4) 英文 `sound` 写明具体物理拟音词（供 MMAudio v2 44k 帧级拟音使用）；\n"
            "5) 原样忠实保留每拍中文 `line`（不丢字不注水），并把 `tone` 译成具体的英文声学表演指示（写明呼吸换气、音高起伏、重音停顿与语速变化，例如 `short dry exhale, voice dropping low then snapping sharp on the final word with uneven dramatic cadence`，严禁只写 calm/firm 等平淡标签）。\n\n"
            f"角色外貌表：\n{chr(10).join(char_lines) or '(见剧本角色)'}\n"
            f"{('画面连戏约束：' + continuity_summary) if continuity_summary else ''}\n"
            f"终审锁定完整文学剧本：\n{_dump_full_json(locked_draft, max_chars=32000)}\n\n"
            "严格返回紧凑 JSON（不要 markdown 围栏）：\n"
            "{\n"
            '  "style": "英文全局院线电影摄影风格描述（dry matte skin, real pores, natural lens depth）",\n'
            '  "h3_scenes": [\n'
            "    {\n"
            '      "idx": 1,\n'
            '      "length": 328,\n'
            '      "duration": 13.7,\n'
            '      "location": "Detailed English location & lighting description",\n'
            '      "cast": ["角色名1", "角色名2"],\n'
            '      "emotion": "setup|tension|confrontation|reveal|climax|twist",\n'
            '      "sound": "Detailed English physical foley soundscape for MMAudio v2",\n'
            '      "beats": [\n'
            "        {\n"
            '          "at": 0.0,\n'
            '          "speaker": "角色名或空",\n'
            '          "focus": "镜头焦点角色名",\n'
            '          "scale": "wide|medium_wide|medium|ots|closeup|extreme_closeup",\n'
            '          "camera_angle": "eye_level|low_angle|high_angle|over_shoulder|dutch",\n'
            '          "eyeline": "near_axis|off_left|off_right|each_other|at_prop|to_camera",\n'
            '          "camera": "Detailed English cinema camera framing and motivated movement",\n'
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
        "1) 景别交替：`wide` / `medium_wide` / `ots` / `medium` / `closeup` / `extreme_closeup` 错落推进，禁止连续 >2 镜同景别同角度；\n"
        "2) 视线硬规范：所有人物开口说话的特写/中景镜头默认使用 `eyeline: \"to_camera\"`（正脸与双眼直接对准镜头自然说话，杜绝长期侧脸偏镜）；仅全景走位/纯道具特写才用非正对视线；\n"
        "3) `prompt` 必须写细致的英文电影画面描述，把文学剧本里的 `physical_tell` 具象化为镜头、光线、道具交互与自然微动作（真实华语质感、哑光自然肤质，无文字水印）；\n"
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
        '      "motion": "zoom_in|zoom_out|pan_left|pan_right|static",\n'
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
                cur_t += max(2.8, min(5.0, (_count_cn_units(line) / 4.0 + 1.2) if line else 2.6))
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
        return {"style": "Prestige Chinese cinema realism, dry matte skin with real pores, natural lens depth", "h3_scenes": h3_scenes}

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
            dur = round(max(2.4, min(5.8, (_count_cn_units(line) / 4.0 + 1.1) if line else 2.6)), 2)
            shots_out.append({
                "hero": bool(bi == 0 or emo in ("climax", "twist")),
                "duration": dur,
                "motion": "zoom_in" if line else "pan_left",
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
        "style": "Prestige Chinese live-action drama cinematography, natural matte skin texture, dramatic practical lighting",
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


# =====================================================================
# 7) 多智能体编剧室主调度入口（v2 完整 5 阶段闭环）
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
    """执行完整多智能体编剧室（v4.9）：Lorebook Hybrid RAG -> 3路提案择优 -> 含空间动线结构师 -> 语态卡/Few-Shot对白医生 -> 盲测归因+空间防瞬移+6维裁判(结构/对白分级回炉) -> 视听导演。"""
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
    models_used: dict[str, str] = {}
    pitch_selection: dict[str, Any] | None = None
    winning_pitch: dict[str, Any] | None = None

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

    # ---------- Stage 1a + 1b: 3 路提案头脑风暴择优 + 故事结构师 ----------
    if initial_draft is not None:
        architect_plan = dict(initial_draft)
        cur_draft = dict(initial_draft)
        log("[WRITERS ROOM] 载入既有剧本初稿，直入多轮审稿与结构/对白分级精修闭环")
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

        log(f"[WRITERS ROOM] Stage 1b 故事结构师起草 {n_scenes} 场严密因果、空间动线与信息差骨架...")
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

        # ---------- Stage 2: 对白医生（Few-Shot 正反标杆 + 机械语态卡 + 历史风格锚点） ----------
        log("[WRITERS ROOM] Stage 2/4 对白医生按机械语态卡与潜台词规范撰写双层剧本...")
        dlg_prompt = _build_dialogue_prompt(
            architect_plan=architect_plan, characters=chars, story_ledger=base_ledger,
            genre=genre, style_exemplars=style_exemplars, lorebook_hits=lore_hits,
        )
        m_dlg, cur_draft = invoke_stage_json("dialogue", dlg_prompt, st, temperature=0.70, llm_caller=llm_caller)
        models_used["dialogue"] = m_dlg
        if not cur_draft or not cur_draft.get("scenes"):
            raise RuntimeError("对白医生未返回有效双层文学剧本 JSON")
        if not cur_draft.get("ledger_updates") and architect_plan.get("ledger_updates"):
            cur_draft["ledger_updates"] = architect_plan["ledger_updates"]
        log(f"[WRITERS ROOM] Stage 2 初稿完成 ({m_dlg})")

    # ---------- Stage 3: 空间防瞬移 + 盲测归因 + 独立围读 + 6 维严苛裁判 + 结构/对白分级回炉 ----------
    rounds_history: list[dict[str, Any]] = []
    best_draft = cur_draft
    best_eval: dict[str, Any] = {"overall_score": -1, "scores": {}, "findings": [], "summary": ""}
    best_blind_attr: dict[str, Any] | None = None
    best_spatial: dict[str, Any] | None = None

    for rd in range(1, max_rd + 1):
        det = audit_writers_room_draft(cur_draft, characters=chars, story_ledger=base_ledger)
        spatial_rep = det.get("spatial_blocking") or audit_spatial_blocking(cur_draft)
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
            det_audit=det, target_score=tgt, prev_fingerprint=prev_fingerprint,
            lorebook_hits=lore_hits, blind_attribution=blind_attr,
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
                style_exemplars=style_exemplars,
                lorebook_hits=lore_hits,
                rewrite_feedback=ev["findings"],
                previous_draft=cur_draft,
            )
            m_rw, next_draft = invoke_stage_json("dialogue", rw_prompt, st, temperature=0.66, llm_caller=llm_caller)
            models_used[f"dialogue_r{rd + 1}"] = m_rw
            if next_draft and next_draft.get("scenes"):
                if not next_draft.get("ledger_updates") and architect_plan.get("ledger_updates"):
                    next_draft["ledger_updates"] = architect_plan["ledger_updates"]
                cur_draft = next_draft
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
    else:
        if not director_spec or not director_spec.get("shots"):
            director_spec = _draft_to_fallback_shots(best_draft, output_format="studio_shots")
        if isinstance(director_spec.get("shots"), list) and director_spec["shots"]:
            director_spec["shots"] = cine.enforce_storyboard_diversity(director_spec["shots"])
            director_spec["storyboard_audit"] = cine.audit_storyboard_diversity(director_spec["shots"])

    # ---------- 更新跨集因果伏笔账本 + 沉淀超长剧 Lorebook 条目 ----------
    ep_tag = f"ep{int(episode_num):02d}"
    ledger_delta = best_draft.get("ledger_updates") or architect_plan.get("ledger_updates") or {}
    if not ledger_delta.get("episode_log") and best_draft.get("logline"):
        ledger_delta = {**ledger_delta, "episode_log": [f"{best_draft.get('episode_title') or title}：{best_draft['logline']}"]}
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
