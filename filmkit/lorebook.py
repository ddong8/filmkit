"""超长剧历史检索库（Lorebook Hybrid RAG · 支持 30~60+ 集零失忆）与可执行 H3 制片脚本一键导出（v4.9）。

核心能力：
1) Lorebook Hybrid RAG（纯 Python 标准库，零外部向量库依赖）：
   - 打破单 JSON 30 条上限，持久化存储 1~60+ 集全部历史事件、伏笔、伤势、道具流向、关系与核心金句；
   - 混合打分：实体图谱精确匹配（出场角色/道具/地点）+ 中英文双粒度词干/2-gram BM25 相似度 + 重要度与未回收长线伏笔保底 + 温和近因平滑，确保写第 35 集时依然能精准召回第 2 集埋下的暗桩或旧伤。
2) 一键导出可执行 MiniMax-H3 制片脚本（export_h3_production_script）：
   - 将多智能体编剧室产出的 `h3_scenes` 直接编译为符合 `filmkit.production.load_spec` 规范的独立 Python 制片脚本，自动复用上一集角色定妆照、声纹锚点与角色 LoRA，并通过 `compile()` 语法强校验后再落盘。
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

LORE_CATEGORIES = ("hook", "event", "injury", "prop", "relationship", "secret", "dialogue", "location")


def _tokenize_mixed(text: str) -> list[str]:
    """中英文混合双粒度分词：英文/数字词 + 中文 2-gram 与连续词块，免外部依赖实现高精度中文检索。"""
    s = str(text or "").strip().lower()
    if not s:
        return []
    tokens: list[str] = []
    for en in re.findall(r"[a-z0-9_]{2,}", s):
        tokens.append(en)
    for zh_run in re.findall(r"[\u4e00-\u9fff]+", s):
        if len(zh_run) <= 2:
            tokens.append(zh_run)
        else:
            for i in range(len(zh_run) - 1):
                tokens.append(zh_run[i : i + 2])
            if len(zh_run) <= 6:
                tokens.append(zh_run)
    return tokens


def normalize_lore_entry(raw: Any, *, default_ep: int = 1) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    title = str(raw.get("title") or "").strip()[:120]
    content = str(raw.get("content") or raw.get("text") or "").strip()[:400]
    if not title and not content:
        return None
    if not title:
        title = content[:40]
    if not content:
        content = title
    cat = str(raw.get("category") or "event").strip().lower()
    if cat not in LORE_CATEGORIES:
        cat = "event"
    status = str(raw.get("status") or "active").strip().lower()
    if status not in ("open", "resolved", "active"):
        status = "active"
    try:
        ep_num = max(0, int(raw.get("episode_num") if raw.get("episode_num") is not None else default_ep))
    except (TypeError, ValueError):
        ep_num = max(0, int(default_ep))
    try:
        imp = max(1, min(5, int(raw.get("importance") if raw.get("importance") is not None else 3)))
    except (TypeError, ValueError):
        imp = 3
    ents_raw = raw.get("entities")
    if isinstance(ents_raw, str):
        ents = [x.strip() for x in re.split(r"[,，、\s]+", ents_raw) if x.strip()]
    elif isinstance(ents_raw, list):
        ents = [str(x).strip() for x in ents_raw if str(x or "").strip()]
    else:
        ents = []
    eid = str(raw.get("id") or f"L_ep{ep_num:02d}_{cat[:3]}_{abs(hash(title)) % 10000:04d}").strip()[:48]
    return {
        "id": eid,
        "episode_num": ep_num,
        "category": cat,
        "title": title,
        "content": content,
        "entities": list(dict.fromkeys(ents))[:16],
        "importance": imp,
        "status": status,
        "created_at": float(raw.get("created_at") or time.time()),
    }


def merge_lore_entries(existing: list[dict[str, Any]] | None, incoming: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """幂等合并超长剧 Lorebook 条目（按 episode_num + category + title 去重，不设 30 条硬截断）。"""
    by_key: dict[tuple[int, str, str], dict[str, Any]] = {}
    for raw in list(existing or []) + list(incoming or []):
        item = normalize_lore_entry(raw)
        if not item:
            continue
        k = (item["episode_num"], item["category"], item["title"])
        prev = by_key.get(k)
        if prev is None:
            by_key[k] = item
        else:
            # 合并实体标签与更高重要度/最新状态
            merged_ents = list(dict.fromkeys(prev["entities"] + item["entities"]))[:16]
            by_key[k] = {
                **prev,
                "content": item["content"] if len(item["content"]) >= len(prev["content"]) else prev["content"],
                "entities": merged_ents,
                "importance": max(prev["importance"], item["importance"]),
                "status": "resolved" if (prev["status"] == "resolved" or item["status"] == "resolved") else item["status"],
            }
    out = list(by_key.values())
    out.sort(key=lambda x: (x["episode_num"], -x["importance"], x["id"]))
    return out


def extract_lore_entries_from_writers_room(result: dict[str, Any], *, episode_num: int = 1) -> list[dict[str, Any]]:
    """从多智能体编剧室成稿（双层文学剧本 + 伏笔账本）自动沉淀结构化 Lorebook 条目。"""
    entries: list[dict[str, Any]] = []
    ep_n = max(1, int(episode_num or 1))
    lit = result.get("literary_script") if isinstance(result.get("literary_script"), dict) else {}
    ld = result.get("updated_story_ledger") if isinstance(result.get("updated_story_ledger"), dict) else {}

    # 1) 每场关键转折与空间事件
    for sc in lit.get("scenes") or []:
        if not isinstance(sc, dict):
            continue
        cast = [str(x).strip() for x in (sc.get("cast") or []) if str(x or "").strip()]
        loc = str(sc.get("location") or "").strip()
        twist = str(sc.get("twist") or sc.get("conflict") or "").strip()
        if twist:
            entries.append({
                "episode_num": ep_n,
                "category": "event",
                "title": f"第{ep_n}集第{sc.get('scene_idx', '')}场转折",
                "content": f"[{loc}] {twist}" if loc else twist,
                "entities": cast + ([loc[:20]] if loc else []),
                "importance": 4 if sc.get("emotion") in ("climax", "twist", "reveal") else 3,
                "status": "active",
            })

    # 2) 伏笔（未回收高优保底）
    for h in ld.get("open_hooks") or []:
        if not isinstance(h, dict) or not h.get("setup"):
            continue
        urg = str(h.get("urgency") or "normal").lower()
        entries.append({
            "episode_num": ep_n,
            "category": "hook",
            "title": str(h.get("id") or "伏笔") + ": " + str(h["setup"])[:36],
            "content": str(h["setup"]),
            "entities": [w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", str(h["setup"]))[:6]],
            "importance": 5 if urg == "high" else (4 if urg == "normal" else 3),
            "status": "open",
        })
    for h in ld.get("paid_off_hooks") or []:
        if not isinstance(h, dict) or not h.get("setup"):
            continue
        entries.append({
            "episode_num": ep_n,
            "category": "hook",
            "title": str(h.get("id") or "已收伏笔") + ": " + str(h["setup"])[:36],
            "content": f"{h['setup']} -> {h.get('payoff', '')}".strip(" ->"),
            "entities": [w for w in re.findall(r"[\u4e00-\u9fff]{2,4}", str(h["setup"]))[:6]],
            "importance": 3,
            "status": "resolved",
        })

    # 3) 道具状态、关系恩怨、信息差秘密
    for pk, pv in (ld.get("prop_states") or {}).items():
        entries.append({
            "episode_num": ep_n, "category": "prop", "title": str(pk),
            "content": f"{pk}：{pv}", "entities": [str(pk)], "importance": 4, "status": "active",
        })
    for rk, rv in (ld.get("relationships") or {}).items():
        ents = [x.strip() for x in re.split(r"->|—|-|与|和", str(rk)) if x.strip()]
        entries.append({
            "episode_num": ep_n, "category": "relationship", "title": str(rk),
            "content": f"{rk}：{rv}", "entities": ents, "importance": 4, "status": "active",
        })
    for ch, kv in (ld.get("knowledge_gaps") or {}).items():
        if isinstance(kv, dict):
            for known in kv.get("knows") or []:
                entries.append({
                    "episode_num": ep_n, "category": "secret", "title": f"{ch}已知情报",
                    "content": f"{ch}已查知：{known}", "entities": [str(ch)], "importance": 4, "status": "active",
                })

    return merge_lore_entries([], entries)


def extract_lore_entries_from_episode(
    episode: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    episode_num: int = 1,
) -> list[dict[str, Any]]:
    """从演播台既有剧集与分镜提取 Lorebook 条目（支持一键从全项目 1~60 集重建索引）。"""
    ep = episode if isinstance(episode, dict) else {}
    ep_n = max(1, int(episode_num or 1))
    entries: list[dict[str, Any]] = []
    wr = ep.get("writers_room_report")
    if isinstance(wr, dict) and (wr.get("literary_script") or wr.get("logline")):
        entries.extend(extract_lore_entries_from_writers_room(wr, episode_num=ep_n))
    story_txt = str(ep.get("story_text") or "").strip()
    if story_txt:
        entries.append({
            "episode_num": ep_n,
            "category": "event",
            "title": str(ep.get("title") or f"第{ep_n}集"),
            "content": story_txt[:360],
            "entities": list(dict.fromkeys(
                c for s in (shots or []) for c in (s.get("cast") or []) if str(c or "").strip()
            ))[:10],
            "importance": 4,
            "status": "active",
        })
    # 提取关键伤势/道具/反转镜头
    injury_kws = ("受伤", "中箭", "伤口", "中毒", "流血", "断指", "昏迷", "死")
    for s in shots or []:
        blob = f"{s.get('dialogue') or ''} {s.get('prompt') or ''}".strip()
        if not blob:
            continue
        cast = [str(x).strip() for x in (s.get("cast") or []) if str(x or "").strip()]
        if any(k in blob for k in injury_kws):
            entries.append({
                "episode_num": ep_n, "category": "injury", "title": f"第{ep_n}集伤势/生死事件",
                "content": blob[:240], "entities": cast, "importance": 5, "status": "active",
            })
        elif str(s.get("emotion") or "").lower() in ("twist", "climax", "reveal") and s.get("dialogue"):
            entries.append({
                "episode_num": ep_n, "category": "dialogue", "title": f"第{ep_n}集关键对白",
                "content": str(s["dialogue"])[:200], "entities": cast, "importance": 3, "status": "active",
            })
    return merge_lore_entries([], entries)


def query_lorebook_hybrid(
    entries: list[dict[str, Any]] | None,
    query_text: str,
    *,
    entities: list[str] | None = None,
    current_ep: int = 99,
    top_k: int = 12,
) -> list[dict[str, Any]]:
    """Hybrid RAG 检索：符号实体图谱匹配 + 中英文双粒度 BM25 + 重要度与长线未回收伏笔保底。"""
    norm_list = [x for x in (normalize_lore_entry(e) for e in (entries or [])) if x is not None]
    if not norm_list:
        return []

    q_tokens = _tokenize_mixed(query_text)
    q_entities = {str(e).strip().lower() for e in (entities or []) if str(e or "").strip()}
    # 从 query_text 里补抽可能被提及的实体名
    q_low = str(query_text or "").lower()

    # 构建 BM25 语料统计
    docs_toks: list[Counter[str]] = []
    df: Counter[str] = Counter()
    total_len = 0
    for item in norm_list:
        toks = _tokenize_mixed(f"{item['title']} {item['content']} {' '.join(item['entities'])}")
        cnt = Counter(toks)
        docs_toks.append(cnt)
        total_len += sum(cnt.values())
        for t in cnt.keys():
            df[t] += 1
    n_docs = len(norm_list)
    avgdl = max(1.0, total_len / n_docs)
    k1, b = 1.4, 0.7

    scored: list[tuple[float, dict[str, Any]]] = []
    for item, cnt in zip(norm_list, docs_toks):
        # 1) 符号实体图谱匹配分
        ent_score = 0.0
        item_ents = {e.lower() for e in item["entities"]}
        for qe in q_entities:
            if qe in item_ents or qe in item["content"].lower() or qe in item["title"].lower():
                ent_score += 3.5
        for ie in item_ents:
            if len(ie) >= 2 and ie in q_low and ie not in q_entities:
                ent_score += 2.2

        # 2) BM25 双粒度词干匹配分
        dl = max(1, sum(cnt.values()))
        bm25 = 0.0
        for qt in set(q_tokens):
            tf = cnt.get(qt, 0)
            if tf <= 0:
                continue
            idf = math.log(1.0 + (n_docs - df[qt] + 0.5) / (df[qt] + 0.5))
            bm25 += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / avgdl))

        # 3) 重要度 + 未回收高优长线伏笔保底 + 温和近因（跨 30 集绝不归零）
        imp_bonus = float(item["importance"]) * 0.45
        open_hook_bonus = 2.6 if (item["category"] == "hook" and item["status"] == "open" and item["importance"] >= 4) else 0.0
        ep_gap = max(0, int(current_ep) - int(item["episode_num"]))
        recency_bonus = 1.2 / (1.0 + 0.08 * ep_gap)

        total = round(ent_score + bm25 + imp_bonus + open_hook_bonus + recency_bonus, 3)
        # 如果既无查询匹配又不是高优未回收伏笔，则降权
        if ent_score == 0.0 and bm25 == 0.0 and open_hook_bonus == 0.0:
            total *= 0.25
        scored.append((total, {**item, "_score": round(total, 3)}))

    scored.sort(key=lambda x: (-x[0], -x[1]["importance"], -x[1]["episode_num"]))
    return [item for _, item in scored[: max(1, int(top_k))]]


def format_lorebook_prompt(hits: list[dict[str, Any]] | None) -> str:
    """把 Hybrid RAG 召回的历史前情片段渲染为紧凑编剧记忆卡片。"""
    if not hits:
        return ""
    lines = ["【超长剧 Lorebook 历史精准召回（跨集前情与早期暗桩，严禁前后矛盾）】"]
    for h in hits:
        tag = f"EP{int(h.get('episode_num') or 0):02d}/{h.get('category', 'event')}"
        st = f"·{h['status']}" if h.get("status") == "open" else ""
        lines.append(f"- [{tag}{st}] {h.get('title', '')}：{h.get('content', '')}")
    return "\n".join(lines)


# =====================================================================
# 一键导出可执行 MiniMax-H3 制片脚本
# =====================================================================
def _make_ref_key(name: str, existing: set[str]) -> str:
    known = {
        "沈归": "shen", "赵虎": "zhao", "冯破": "feng", "冯彪": "feng",
        "钱书吏": "qian", "钱仓曹": "qian", "苏合": "suhe", "苏禾": "suhe",
    }
    clean = str(name or "").strip()
    if clean in known and known[clean] not in existing:
        return known[clean]
    if clean in known:
        return known[clean]
    ascii_slug = re.sub(r"[^a-z0-9]+", "_", clean.lower()).strip("_")
    if ascii_slug and ascii_slug not in existing:
        return ascii_slug
    idx = len(existing) + 1
    while f"char{idx}" in existing:
        idx += 1
    return f"char{idx}"


def discover_character_loras(
    project_slug: str,
    ref_keys: list[str],
    *,
    loras_dir: Path | None = None,
    default_strength: float = 0.72,
    max_loras: int = 4,
) -> dict[str, tuple[str, float]]:
    """自动扫描 films/_loras 目录，为本集出场的所有已训练角色（主角+高频配角）发现并映射最新 H3 LoRA。"""
    ld = Path(loras_dir) if loras_dir else (Path(__file__).resolve().parent.parent / "films" / "_loras")
    if not ld.is_dir() or not ref_keys:
        return {}
    from filmkit.pipeline.h3_lora_trainer import is_same_project_lora_prefix

    slug_norm = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in str(project_slug or "").strip().lower()).strip("_")
    prefixes: list[str] = []
    if slug_norm:
        prefixes.append(slug_norm)
        parts = [p for p in slug_norm.split("_") if p]
        if len(parts) >= 2:
            initials = "".join(p[0] for p in parts)
            if initials and initials not in prefixes:
                prefixes.append(initials)
        # 兼容同项目拼音首字母缩写（如 xuanquan_zhi -> xqz），严禁跨项目误挂同名简称（如把 xqz_shen 挂到 day30_deed_reversal 的 shen）
        for p in sorted(ld.glob("*_h3*.safetensors"), key=lambda x: x.stat().st_mtime, reverse=True):
            stem_pref = p.name.split("_")[0].lower()
            if (
                stem_pref
                and stem_pref not in prefixes
                and is_same_project_lora_prefix(stem_pref, slug_norm)
                and any(p.name.startswith(f"{stem_pref}_{rk}_") for rk in ref_keys)
            ):
                prefixes.append(stem_pref)
    else:
        prefixes.append("")

    found: dict[str, tuple[str, float]] = {}
    st_val = max(0.1, min(1.2, float(default_strength)))
    for raw_k in ref_keys:
        rk = str(raw_k or "").strip()
        if not rk or rk in found:
            continue
        for pref in prefixes:
            trig = f"{pref}_{rk}" if pref else rk
            cands = sorted(ld.glob(f"{trig}_h3*.safetensors"), key=lambda p: p.stat().st_mtime, reverse=True)
            if not cands:
                cands = sorted(ld.glob(f"{trig}*.safetensors"), key=lambda p: p.stat().st_mtime, reverse=True)
            if cands:
                found[rk] = (cands[0].name, st_val)
                break
        if len(found) >= max(1, int(max_loras)):
            break
    return found


def export_h3_production_script(
    writers_room_result: dict[str, Any],
    *,
    project_slug: str,
    project_name: str,
    episode_num: int,
    characters: list[dict[str, Any]] | None = None,
    out_path: Path | None = None,
    template_script_path: Path | None = None,
    aspect: str = "vertical",
    lora_map: dict[str, tuple[str, float]] | None = None,
    genre: str = "",
    portrait_look: str = "auto",
    shot_granularity: str = "multishot_scenes",
) -> tuple[str, Path | None]:
    """把多智能体编剧室产出的 `h3_scenes` 一键编译为可执行 `filmkit.production` 制片脚本并通过语法校验。

    shot_granularity:
    - "multishot_scenes"（默认）：保留 13~15 秒整场多拍模式，并自动运行 rebalance_scene_pacing；
    - "focused_shots"：按原版爆款短剧《离婚冷静期》成功范式，将每个节拍拆为独立 5.2~7.3 秒（124~175 帧 17k+5 网格）聚焦单镜/双人同框镜，
      每镜仅传入实际登场的 1~2 位角色参考照（大幅提升 ArcFace 锁脸精度与 H3 3D 注意力渲染速度，零镜内乱切）。
    """
    from filmkit import cinematography as _cine

    res = writers_room_result if isinstance(writers_room_result, dict) else {}
    dir_spec = res.get("director_spec") if isinstance(res.get("director_spec"), dict) else {}
    h3_scenes = list(dir_spec.get("h3_scenes") or [])
    if not h3_scenes:
        from filmkit import writers_room as _wr
        h3_scenes = list(_wr._draft_to_fallback_shots(res.get("literary_script") or {}, output_format="h3_scenes").get("h3_scenes") or [])
    if not h3_scenes:
        raise ValueError("编剧室结果中缺少可导出的 h3_scenes 场次数据")

    ep_n = max(1, int(episode_num or 1))
    ep_slug = f"ep{ep_n:02d}"
    film_slug = f"{project_slug}_{ep_slug}"
    film_title = str(res.get("episode_title") or f"第{ep_n}集").strip()
    eff_genre = str(genre or res.get("genre") or project_name or "").strip()
    eff_look = _cine.resolve_portrait_look(portrait_look, genre=eff_genre, style_base=str(dir_spec.get("style") or ""))
    default_style = (
        "High-clarity Chinese modern cinema photography, soft diffused frontal beauty key light, fair clear translucent luminous skin, crisp eye catchlights, natural lens depth"
        if eff_look == "luminous_fair"
        else "Prestige Chinese cinema realism, flattering motivated cinematic lighting, healthy natural skin texture, natural lens depth"
    )
    style_base = str(dir_spec.get("style") or default_style).strip()
    default_film_finish = _cine.recommended_mastering_for_look(portrait_look, genre=eff_genre, style_base=style_base)
    is_historical = any(k in (eff_genre + " " + style_base).lower() for k in ("古装", "汉", "唐", "宋", "明", "清", "历史", "悬疑", "权谋", "武侠", "historical", "dynasty"))
    default_bgm_prompt = (
        "Prestige Chinese historical investigative suspense film score, acoustic orchestral strings, pipa, muted frame drums, "
        "building taut parallel-action suspense and dramatic cliffhanger peak; strictly instrumental, zero vocals"
        if is_historical
        else "Refined contemporary Chinese cinema drama score, warm acoustic piano, expressive solo cello and delicate modern strings "
        "with subtle emotional swells matching the scene beats; strictly instrumental, zero vocals"
    )

    # 若提供同项目参考模板脚本，尝试复用已有定妆照与声纹/角色描述
    tpl_mod: dict[str, Any] = {}
    prev_slug = ""
    if template_script_path and Path(template_script_path).is_file():
        prev_slug = Path(template_script_path).stem.replace("render_", "").replace("_h3", "")
        try:
            from filmkit import production as _prod
            prev_spec, mod = _prod.load_spec(Path(template_script_path))
            tpl_mod["cast_names"] = dict(getattr(mod, "CAST_NAMES", {}) or {})
            tpl_mod["cast_desc"] = dict(getattr(mod, "CAST_DESC", {}) or {})
            tpl_mod["voice_specs"] = dict(getattr(mod, "VOICE_SPECS", {}) or {})
            tpl_mod["ref_files"] = {k: str(v) for k, v in (prev_spec.ref_files or {}).items()}
            tpl_mod["anchors"] = {k: str(v) for k, v in (prev_spec.initial_anchors or {}).items()}
            tpl_mod["prev_film_dir"] = str(prev_spec.film_dir)
        except Exception:
            tpl_mod = {}

    # 建立中文角色名 -> ref_key 映射（优先尊重调用方显式指定的 ref_key）
    name_to_key: dict[str, str] = {}
    used_keys: set[str] = set()
    declared_keys: set[str] = set(tpl_mod.get("cast_names") or {})
    char_list = list(characters or [])
    for ch in char_list:
        cn = str(ch.get("name") or "").strip()
        if not cn:
            continue
        explicit_k = str(ch.get("ref_key") or "").strip().lower()
        k = explicit_k if (explicit_k and explicit_k not in used_keys) else _make_ref_key(cn, used_keys)
        name_to_key[cn] = k
        used_keys.add(k)
        declared_keys.add(k)
    for sc in h3_scenes:
        for cn in list(sc.get("cast") or []):
            cn_s = str(cn or "").strip()
            if cn_s and cn_s not in name_to_key:
                k = _make_ref_key(cn_s, used_keys)
                name_to_key[cn_s] = k
                used_keys.add(k)
        for b in sc.get("beats") or []:
            for fld in ("speaker", "focus"):
                cn_s = str(b.get(fld) or "").strip()
                if cn_s and cn_s not in name_to_key and cn_s not in used_keys:
                    k = _make_ref_key(cn_s, used_keys)
                    name_to_key[cn_s] = k
                    used_keys.add(k)

    def _to_key(raw_name: str) -> str:
        s = str(raw_name or "").strip()
        if s in name_to_key:
            return name_to_key[s]
        if s in used_keys:
            return s
        return ""

    cast_names: dict[str, str] = dict(tpl_mod.get("cast_names") or {})
    cast_desc: dict[str, str] = dict(tpl_mod.get("cast_desc") or {})
    voice_specs: dict[str, str] = dict(tpl_mod.get("voice_specs") or {})
    chars_meta: list[dict[str, Any]] = []
    for cn, k in name_to_key.items():
        ch_obj = next((c for c in char_list if str(c.get("name") or "").strip() == cn), {})
        cast_names.setdefault(k, cn)
        if ch_obj.get("look") and k not in cast_desc:
            cast_desc[k] = str(ch_obj["look"]).strip()
        default_skin_hint = "fair clear translucent luminous East Asian complexion" if eff_look == "luminous_fair" else "natural healthy East Asian complexion"
        cast_desc.setdefault(k, f"Authentic Chinese character {cn}, {default_skin_hint}")
        voice_specs.setdefault(k, f"natural crisp standard Mainland Mandarin voice for {cn}, zero regional accent")
        chars_meta.append({
            "name": cn,
            "look": cast_desc[k],
            "voice": str(ch_obj.get("voice") or "zh-CN-YunxiNeural"),
        })

    # 转换 h3_scenes 为 filmkit.production 标准 SHOTS 列表
    # 若调用方显式传入 characters（已定妆角色池），refs 仅保留定妆角色，防止编剧临时新增龙套生成不存在的 charN.jpg 导致 preflight 失败
    gran = str(shot_granularity or "multishot_scenes").strip().lower()
    shots_py: list[dict[str, Any]] = []
    if gran == "focused_shots":
        shot_seq = 0
        for si, sc in enumerate(h3_scenes, 1):
            sc_refs = []
            for cn in sc.get("cast") or []:
                rk = _to_key(cn)
                if rk and rk not in sc_refs and (not declared_keys or rk in declared_keys):
                    sc_refs.append(rk)
            if not sc_refs:
                pool_vals = [v for v in name_to_key.values() if not declared_keys or v in declared_keys] or list(name_to_key.values())
                sc_refs = pool_vals[:2]
            raw_beats = [b for b in (sc.get("beats") or []) if isinstance(b, dict)]
            for bi, b in enumerate(raw_beats, 1):
                shot_seq += 1
                spk_k = _to_key(b.get("speaker") or "")
                foc_k = _to_key(b.get("focus") or "") or spk_k
                cam = str(b.get("camera") or "").strip()
                act = str(b.get("action") or "").strip()
                micro = str(b.get("micro_acting") or "").strip()
                for cn, rk in name_to_key.items():
                    cam = cam.replace(cn, "{" + rk + "}")
                    act = act.replace(cn, "{" + rk + "}")
                    micro = micro.replace(cn, "{" + rk + "}")
                raw_eye = str(b.get("eyeline") or "").strip()
                line_s = str(b.get("line") or "").strip()
                has_line = bool(line_s)
                default_eye = "to_camera" if has_line else "near_axis"
                beat_refs: list[str] = []
                for cand_k in (spk_k, foc_k):
                    if cand_k and cand_k not in beat_refs and (not declared_keys or cand_k in declared_keys):
                        beat_refs.append(cand_k)
                blob_txt = f"{cam} {act} {micro}"
                for rk in sc_refs:
                    if len(beat_refs) >= 2:
                        break
                    if rk not in beat_refs and ("{" + rk + "}") in blob_txt:
                        beat_refs.append(rk)
                if not beat_refs and not bool(b.get("no_face")):
                    beat_refs = sc_refs[:1]
                b_scale_raw = str(b.get("scale") or "medium").strip().lower()
                if b_scale_raw == "ots":
                    default_eye = "each_other"
                elif b_scale_raw in ("wide", "extreme_closeup"):
                    default_eye = "near_axis"
                else:
                    default_eye = "to_camera" if line_s else "near_axis"
                beat_item: dict[str, Any] = {
                    "at": 0.0,
                    "scale": str(b.get("scale") or "medium").strip(),
                    "eyeline": raw_eye or default_eye,
                    "camera": cam,
                    "action": act,
                }
                if micro:
                    beat_item["micro_acting"] = micro
                if spk_k:
                    beat_item["speaker"] = spk_k
                if foc_k and (not declared_keys or foc_k in declared_keys):
                    beat_item["focus"] = foc_k
                elif bool(b.get("no_face")) or not beat_refs:
                    beat_item["no_face"] = True
                if line_s:
                    beat_item["line"] = line_s
                    beat_item["tone"] = str(b.get("tone") or "restrained, sharp").strip()
                n_chars = _cine.count_spoken_cn_chars(line_s)
                if n_chars == 0:
                    beat_len = 124   # 5.17s 沉默反应/动作镜 (k=7)
                elif n_chars <= 15:
                    beat_len = 141   # 5.88s 利落短句镜 (k=8)
                elif n_chars <= 23:
                    beat_len = 158   # 6.58s 完整叙事对白镜 (k=9)
                else:
                    beat_len = 175   # 7.29s 高能反杀长句镜 (k=10)
                loc_txt = str(sc.get("location") or "").strip()
                loc_slug = re.sub(r"\W+", "_", loc_txt.lower()).strip("_")[:28] or f"loc{si:02d}"
                shot_entry: dict[str, Any] = {
                    "idx": shot_seq,
                    "seed": 80000 + ep_n * 100 + shot_seq,
                    "length": beat_len,
                    "refs": beat_refs,
                    "scene_id": f"{film_slug}_s{si:02d}_b{bi:02d}",
                    "color_group": f"{film_slug}_{loc_slug}",
                    "location": loc_txt,
                    "lighting": str(sc.get("lighting") or "cinematic natural motivated lighting with clear facial readability").strip(),
                    "emotion": str(sc.get("emotion") or "tension").strip(),
                    "sound": str(sc.get("sound") or "realistic cinematic environmental foley, footsteps and cloth rustle").strip(),
                    "beats": [beat_item],
                }
                if str(sc.get("light_geography") or "").strip():
                    shot_entry["light_geography"] = str(sc.get("light_geography")).strip()
                shots_py.append(shot_entry)
    else:
        for si, sc in enumerate(h3_scenes, 1):
            sc_refs = []
            for cn in sc.get("cast") or []:
                rk = _to_key(cn)
                if rk and rk not in sc_refs and (not declared_keys or rk in declared_keys):
                    sc_refs.append(rk)
            if not sc_refs:
                pool_vals = [v for v in name_to_key.values() if not declared_keys or v in declared_keys] or list(name_to_key.values())
                sc_refs = pool_vals[:3]
            raw_beats = [b for b in (sc.get("beats") or []) if isinstance(b, dict)]
            max_beat_at = max((float(b.get("at") or 0.0) for b in raw_beats), default=0.0)
            last_has_line = bool(raw_beats and str(raw_beats[-1].get("line") or "").strip())
            need_frames = int(round((max_beat_at + (3.2 if last_has_line else 2.2)) * 24.0))
            raw_len = max(int(sc.get("length") or 328), need_frames)
            k_grid = max(14, min(21, int((raw_len - 5 + 16) // 17)))
            length_snapped = 17 * k_grid + 5
            clip_sec = length_snapped / 24.0
            max_allowed_at = max(1.0, clip_sec - (2.8 if last_has_line else 1.8))
            at_scale = (max_allowed_at / max_beat_at) if (max_beat_at > max_allowed_at and max_beat_at > 0) else 1.0
            beats_out = []
            for b in raw_beats:
                spk_k = _to_key(b.get("speaker") or "")
                foc_k = _to_key(b.get("focus") or "") or spk_k
                cam = str(b.get("camera") or "").strip()
                act = str(b.get("action") or "").strip()
                micro = str(b.get("micro_acting") or "").strip()
                for cn, rk in name_to_key.items():
                    cam = cam.replace(cn, "{" + rk + "}")
                    act = act.replace(cn, "{" + rk + "}")
                    micro = micro.replace(cn, "{" + rk + "}")
                raw_eye = str(b.get("eyeline") or "").strip()
                has_line = bool(str(b.get("line") or "").strip())
                b_scale_raw = str(b.get("scale") or "medium").strip().lower()
                if b_scale_raw == "ots":
                    default_eye = "each_other"
                elif b_scale_raw in ("wide", "extreme_closeup"):
                    default_eye = "near_axis"
                else:
                    default_eye = "to_camera" if has_line else "near_axis"
                beat_item = {
                    "at": round(float(b.get("at") or 0.0) * at_scale, 2),
                    "scale": str(b.get("scale") or "medium").strip(),
                    "eyeline": raw_eye or default_eye,
                    "camera": cam,
                    "action": act,
                }
                if micro:
                    beat_item["micro_acting"] = micro
                if spk_k:
                    beat_item["speaker"] = spk_k
                if foc_k and (not declared_keys or foc_k in declared_keys):
                    beat_item["focus"] = foc_k
                else:
                    beat_item["no_face"] = True
                line_s = str(b.get("line") or "").strip()
                if line_s:
                    beat_item["line"] = line_s
                    beat_item["tone"] = str(b.get("tone") or "restrained, sharp").strip()
                beats_out.append(beat_item)
            loc_txt = str(sc.get("location") or "").strip()
            loc_slug = re.sub(r"\W+", "_", loc_txt.lower()).strip("_")[:28] or f"loc{si:02d}"
            shot_entry = {
                "idx": int(sc.get("idx") or si),
                "seed": 80000 + ep_n * 100 + si,
                "length": length_snapped,
                "refs": sc_refs,
                "scene_id": f"{film_slug}_s{si:02d}",
                "color_group": f"{film_slug}_{loc_slug}",
                "location": loc_txt,
                "lighting": "cinematic dramatic practical lighting with clear facial readability",
                "emotion": str(sc.get("emotion") or "tension").strip(),
                "sound": str(sc.get("sound") or "realistic cinematic environmental foley, footsteps and cloth rustle").strip(),
                "beats": beats_out,
            }
            if str(sc.get("light_geography") or "").strip():
                shot_entry["light_geography"] = str(sc.get("light_geography")).strip()
            shots_py.append(shot_entry)

        # 电影呼吸感节奏重排：自动拉足 15.08s 帧长并按每拍真实发声字数与气口均衡分配时间窗，杜绝短窗抢拍
        from filmkit import cinematography as _cine_pace
        shots_py, _ = _cine_pace.rebalance_scene_pacing(shots_py)

    loras_cfg = dict(lora_map or {})
    if not loras_cfg:
        loras_cfg = discover_character_loras(project_slug, used_keys)
    if not loras_cfg and "shen" in used_keys and project_slug == "xuanquan_zhi":
        loras_cfg["shen"] = ("xqz_shen_h3_r16.safetensors", 0.75)

    code = f'''#!/usr/bin/env python3
"""《{project_name}》第 {ep_n} 集《{film_title}》({film_slug}) —— 由 FilmKit 多智能体编剧室自动导出。

终审评分：{res.get("overall_score", 0)}/100 | 核心冲突：{res.get("logline", "")}
黄金 3 秒：{res.get("hook_3s", "")}
结尾悬念：{res.get("cliffhanger", "")}
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import cinematography as cine

PROJECT_SLUG = {project_slug!r}
PROJECT_NAME = {project_name!r}
EPISODE_SLUG = {ep_slug!r}
EPISODE_NUM = {ep_n}
ASPECT = {aspect!r}
FILM_SLUG = {film_slug!r}
FILM_TITLE = {film_title!r}
FILM_DIR = ROOT / "films" / FILM_SLUG
ASSETS_DIR = FILM_DIR / "assets"
RAW_DIR = FILM_DIR / "clips_raw"
CAND_DIR = FILM_DIR / "_candidates"
ANCHOR_DIR = FILM_DIR / "voice_anchors"
WORK_DIR = FILM_DIR / "_work_768p_24fps"
STAGE_DIR = FILM_DIR / "_upload_stage"
SESSION_FILE = Path("/tmp/colab_g4_live_session.json")

STRICT_CINEMATOGRAPHY = False
AUTO_FIRST_FRAME = False
CHAIN_SCENE_KEYFRAMES = True
FILM_FINISH = {default_film_finish!r}
PORTRAIT_LOOK = {eff_look!r}
OUTPUT_FPS = 24
TRIM_DEAD_AIR = True
MULTI_ANGLE_REFS = False

CAST_NAMES = {json.dumps(cast_names, ensure_ascii=False, indent=4)}
CAST_DESC = {json.dumps(cast_desc, ensure_ascii=False, indent=4)}
VOICE_SPECS = {json.dumps(voice_specs, ensure_ascii=False, indent=4)}
CHARACTERS_META = {json.dumps(chars_meta, ensure_ascii=False, indent=4)}
STYLE_BASE = {style_base!r}
PREV_FILM_DIR = Path({str(tpl_mod.get("prev_film_dir") or (Path("films") / prev_slug if prev_slug else ""))!r})

_REF_KEYS = {repr(sorted(declared_keys) if declared_keys else list(cast_names.keys()))}
REF_FILES: dict[str, Path] = {{}}
for _rk in _REF_KEYS:
    _local = ASSETS_DIR / f"char_{{_rk}}.jpg"
    _prev = (PREV_FILM_DIR / "assets" / f"char_{{_rk}}.jpg") if str(PREV_FILM_DIR) else _local
    REF_FILES[_rk] = _local if _local.exists() else (_prev if _prev.exists() else _local)

INITIAL_ANCHORS: dict[str, Path] = {{}}
for _rk in CAST_NAMES:
    for _cand_dir in (ANCHOR_DIR, PREV_FILM_DIR / "voice_anchors" if str(PREV_FILM_DIR) else ANCHOR_DIR, ROOT / "films" / f"{{PROJECT_SLUG}}_ep01" / "voice_anchors"):
        _ap = _cand_dir / f"{{_rk}}_voice_anchor.wav"
        if _ap.exists():
            INITIAL_ANCHORS[_rk] = _ap
            break

_LORA_MAP = {repr(loras_cfg)}


def _scene(raw: dict[str, Any]) -> dict[str, Any]:
    refs = list(raw.get("refs") or [])
    out = {{
        **raw,
        "cast_names": CAST_NAMES,
        "cast_desc": {{k: CAST_DESC[k] for k in refs if k in CAST_DESC}},
        "voices": {{k: VOICE_SPECS[k] for k in refs if k in VOICE_SPECS}},
        "min_id": 0.65,
    }}
    loras = [_LORA_MAP[k] for k in refs if k in _LORA_MAP]
    if loras:
        out["loras"] = loras
    return out


_RAW_SHOTS: list[dict[str, Any]] = {repr(shots_py)}
SHOTS: list[dict[str, Any]] = [_scene(x) for x in _RAW_SHOTS]


def h3_prompt(s: dict[str, Any], *, has_voice_anchor: bool) -> str:
    spk = str(s.get("speaker") or "")
    prompt = cine.build_cinema_h3_prompt(
        s,
        style_base=STYLE_BASE,
        voice_spec=VOICE_SPECS.get(spk, ""),
        has_voice_anchor=has_voice_anchor,
        action_physics=False,
        portrait_look=PORTRAIT_LOOK,
    )
    for _rk in (s.get("refs") or []):
        if _rk in _LORA_MAP:
            _trig = str(_LORA_MAP[_rk][0]).split("_h3")[0].replace(".safetensors", "").strip("_")
            if _trig and _trig not in prompt:
                prompt = _trig + ", " + prompt
    return prompt


PERSON_OF: dict[str, str] = {{}}
BGM_FILE = FILM_DIR / f"score_{{FILM_SLUG}}.mp3"
BGM_PROMPT = {default_bgm_prompt!r}
BGM_VOLUME = 0.25
ROOM_TONE = "warm_indoor"
COLOR_ANCHOR_SHOT = None
FACE_CLOSEUP_REFS = True
MIN_TAKES = 3
DRAFT_TAKES = 4
REFINE_TAKES = 1
MAX_TRIES = 4


if __name__ == "__main__":
    from filmkit.production import main as _prod_main

    _prod_main([__file__, *(sys.argv[1:] or ["preflight"])])
'''
    # 语法硬校验：确保导出脚本 100% 合法可执行
    compile(code, f"render_{film_slug}_h3.py", "exec")
    saved_path: Path | None = None
    if out_path is not None:
        saved_path = Path(out_path)
        saved_path.parent.mkdir(parents=True, exist_ok=True)
        saved_path.write_text(code, encoding="utf-8")
    return code, saved_path
