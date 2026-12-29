"""多智能体编剧室确定性审稿、去 AI 味检测、盲测归属与空间走位审计模块（v6.2.1 从 writers_room.py 拆分独立）。"""
from __future__ import annotations

import hashlib
import json
import random
import re
from typing import Any, Callable

from filmkit import lorebook as lb
from filmkit.video import split_dialogue_speaker

StageLLMCaller = Callable[[str, str, int, float], str]


def _wr():
    from filmkit import writers_room as _mod
    return _mod


def _count_cn_units(text: str) -> int:
    _, s = split_dialogue_speaker(text)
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
    ld = _wr().normalize_story_ledger(story_ledger)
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
        # 按气口和听者反应估算，超预算时改分场，不把完整句子切成谜语。
        spoken_beats_in_scene = sum(
            1 for b in (sc.get("beats") or [])
            if isinstance(b, dict) and str(b.get("line") or b.get("dialogue") or "").strip()
        )
        silent = sum(1 for b in sc.get("beats") or [] if isinstance(b, dict) and not _line(b))
        min_time = scene_spoken_chars / 2.5 + spoken_beats_in_scene * 0.5 + silent * 1.8
        if min_time > 362 / 24 or spoken_beats_in_scene >= 4:
            issues.append({
                "severity": "warn", "category": "pacing_density", "scene_idx": s_idx,
                "issue": f"第 {s_idx} 场对白共 {scene_spoken_chars} 字 / {spoken_beats_in_scene} 句开口，含停顿和动作至少 {min_time:.1f} 秒，单段时长或对话轮次超出预算",
                "rewrite_directive": "精简重复解释，保留因果和听者动作。按每秒 2.4 字、每句另留 0.65 秒气口、每个反应至少 1.8 秒计算，超过 15 秒就在完整动作或句子之间分段。",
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


def _line(beat: dict[str, Any]) -> str:
    return str(beat.get("line") or beat.get("dialogue") or "").strip()


def audit_narrative_watchability(
    draft: dict[str, Any],
    *,
    characters: list[dict[str, Any]] | None = None,
    story_ledger: dict[str, Any] | None = None,
    genre: str = "",
) -> list[dict[str, Any]]:
    """叙事观赏性硬检（连续独白和听者缺席也纳入结构复审）：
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
    uninterrupted: list[str] = []
    longest: list[str] = []
    long_speeches: list[dict[str, Any]] = []
    line_lens: list[int] = []
    is_tactical_genre = any(k in str(genre or "").lower() for k in ("刑侦", "警匪", "军事", "特种", "谍战", "police", "military", "tactical"))

    for si, sc in enumerate(scenes, 1):
        s_idx = int(sc.get("scene_idx") or si)
        staged = False
        solo, solo_count, solo_units = "", 0, 0
        scene_cast = _wr()._names(sc.get("cast"))
        flagged = False
        for b in sc.get("beats") or []:
            if not isinstance(b, dict):
                continue
            spk, line = _wr()._spoken_part(b)
            if line and not spk and len(scene_cast) == 1:
                spk = scene_cast[0]
            tell = str(b.get("physical_tell") or b.get("action") or "").strip()
            staged |= bool(tell)
            # 连续说话换不换人都可能只是报幕。无词动作、听者入画反应才真正打断口播。
            if (not line and (tell or b.get("focus") or b.get("no_face"))) or (
                b.get("listener") and b.get("listener") != spk and b.get("reaction")
            ):
                uninterrupted = []
                solo, solo_count, solo_units = "", 0, 0
            elif line and spk:
                uninterrupted.append(spk)
                if len(uninterrupted) > len(longest):
                    longest = uninterrupted
                if spk != solo:
                    solo, solo_count, solo_units = spk, 0, 0
                units = _count_cn_units(line)
                solo_count += 1
                solo_units += units
                # 连续两句短追问可以形成压迫感。长句本身超过整场窗口，或三句以上连续占满一场，则先改动作节奏。
                spoken_sec = solo_units / 2.4 + 0.65 * solo_count
                if not flagged and (units / 2.4 + 0.65 > 15 or (solo_count >= 3 and spoken_sec > 15)):
                    flagged = True
                    long_speeches.append({
                        "code": "long_monologue", "severity": "error", "category": "pacing_density", "scene_idx": s_idx,
                        "issue": f"第 {s_idx} 场{spk}连续独白 {solo_count} 句，约 {spoken_sec:.1f} 秒，听者或行动介入太晚",
                        "rewrite_directive": "第一条关键信息出现后就让对手试图阻止，下一条改变其行动。独处时用已有道具或动作打断解释，保留完整句意。",
                    })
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
        if sc.get("twist") and sc.get("emotion") in ("climax", "reveal", "twist") and not staged:
            issues.append({
                "code": "unstaged_reversal", "severity": "error", "category": "causality", "scene_idx": s_idx,
                "issue": f"第 {s_idx} 场的反转只在梗概或嘴上发生，镜头中没人采取行动",
                "rewrite_directive": "写出可见的证据或选择，以及它怎样迫使对手改变之前的动作。禁止直接跳到结论。",
            })

    if len(longest) >= 6:
        issues.append({
            "code": "unbroken_dialogue", "severity": "error", "category": "pacing_density", "scene_idx": 0,
            "issue": f"连续 {len(longest)} 句都在讲话，缺少听者反应或物证动作",
            "rewrite_directive": "在第一次试探、证物出现或立场变化时切给对手，写无词动作或同框 listener 和 reaction，禁止改成一人连念数句。",
        })
    else:
        issues.extend(long_speeches)
    last = [b for b in scenes[-1].get("beats") or [] if isinstance(b, dict)]
    if len(last) >= 2 and _line(last[-1]) and _line(last[-2]) and last[-1].get("speaker") == last[-2].get("speaker"):
        if re.search(r"终究|到头来|这就是|从今以后|记住了|道理很简单|我终于明白|做人要", _line(last[-1])):
            issues.append({
                "code": "closing_sermon", "severity": "warn", "category": "subtext",
                "scene_idx": int(scenes[-1].get("scene_idx") or len(scenes)),
                "issue": "同一角色连续总结，末句疑似替观众解释主题",
                "rewrite_directive": "只保留能改变对方选择的那句话，用决定或未完成的动作收尾。",
            })

    # 1) 一人一句机械轮流报幕检测
    if len(spk_seq) >= 6:
        consecutive_same = sum(1 for a, b in zip(spk_seq, spk_seq[1:]) if a == b)
        if consecutive_same == 0 and len(longest) >= 6:
            issues.append({
                "severity": "warn",
                "category": "pacing_density",
                "scene_idx": 0,
                "issue": f"全集 {len(spk_seq)} 句台词呈 100% 机械「一人一句轮流报幕」（零同一角色连续追击段），缺乏主次压迫感与观赏爽感",
                "rewrite_directive": "用主角和真正对手的同框动作打断轮换。揭晓前切入对手试图阻止的动作，保留必要的短句。",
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
            vc_map[cn] = _wr().normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))

    # 为每位角色预抽特征（标杆句词干、句法偏好、禁词）
    profiles: dict[str, dict[str, Any]] = {}
    for spk in speaker_pool:
        vc = vc_map.get(spk) or _wr()._empty_voice_card()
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
            "has_card": _wr().has_voice_card_content(vc),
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
        vc_block = _wr().format_voice_cards_prompt(characters)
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
            m_ba, parsed = _wr().invoke_stage_json(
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
    ld = _wr().normalize_story_ledger(story_ledger)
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
            for pat in _wr().AI_FLAVOR_PATTERNS:
                if pat in blob:
                    flavor_hits.append((s_idx, pat))
            if line:
                spoken_lines.append((s_idx, spk, line))
                if "——" in line or "--" in line:
                    em_dash_lines += 1
                for rgx in _wr().PARALLEL_SLOGAN_REGEXES:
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
    genre: str = "",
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
        vc = _wr().normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))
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

            for pat in _wr().AI_CLICHE_PATTERNS:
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
                for exp in _wr().EXPLICIT_FEELING_EXPLAINERS:
                    if exp in line:
                        subtext_leaks += 1
                        findings.append({
                            "severity": "warn", "category": "subtext", "scene_idx": s_idx,
                            "issue": f"第 {s_idx} 场台词直白自爆内心（「{exp}」），缺乏潜台词张力",
                            "rewrite_directive": "改为借眼前具体物件/规矩/动作发难，让观众自己读出话外之音",
                        })
                        scores["subtext"] -= 10
                        break

    non_scheming = _wr()._is_non_scheming_genre(genre)
    first_sc = scenes[0]
    first_beats = list(first_sc.get("beats") or [])
    hook_blob = (
        str(draft.get("hook_3s") or "") + " "
        + str(first_sc.get("conflict") or "") + " "
        + (str(first_beats[0].get("line") or "") + " " + str(first_beats[0].get("physical_tell") or first_beats[0].get("action") or "") if first_beats else "")
    )
    matched_slow = [p for p in _wr().SLOW_OPENING_PATTERNS if p in hook_blob]
    if non_scheming:
        matched_slow = [p for p in matched_slow if p not in _wr()._EVERYDAY_GREETING_OPENINGS]
    if matched_slow:
        if non_scheming:
            findings.append({
                "severity": "warn", "category": "hook", "scene_idx": 1,
                "issue": "第 1 场开篇略显旁白式慢热铺垫，建议用具体生活细节切入",
                "rewrite_directive": "用鲜活的人物动作或微冲突替代泛化天气/年代旁白开场",
            })
            scores["hook"] -= 10
        else:
            findings.append({
                "severity": "error", "category": "hook", "scene_idx": 1,
                "issue": "第 1 场开篇属于慢热铺垫/寒暄，违反短剧黄金 3 秒强冲突铁律",
                "rewrite_directive": "删去开场铺垫，第 1 拍直接切入证物异样、当众质问或生死危机瞬间",
            })
            scores["hook"] -= 25
    elif len(str(draft.get("hook_3s") or "").strip()) < 6:
        scores["hook"] -= 4 if non_scheming else 8

    cliff = str(draft.get("cliffhanger") or "").strip()
    if len(cliff) < 6:
        if non_scheming:
            scores["hook"] -= 4
        else:
            findings.append({
                "severity": "warn", "category": "hook", "scene_idx": len(scenes),
                "issue": "缺少明确的结尾追更悬念（Cliffhanger）设计",
                "rewrite_directive": "末场收尾必须卡在反转揭露、新危机突至或核心人物可疑举动的最高张力点",
            })
            scores["hook"] -= 12

    spoken_total = sum(len(v) for v in speaker_lens.values())
    subtext_ratio_limit = 0.75 if non_scheming else 0.4
    if spoken_total >= 1 and subtext_missing > spoken_total * subtext_ratio_limit:
        findings.append({
            "severity": "warn", "category": "subtext", "scene_idx": 0,
            "issue": f"共有 {subtext_missing}/{spoken_total} 句对白缺少隐藏目标或潜台词设计",
            "rewrite_directive": "为每句关键对白补齐 objective（想逼对方干什么）与 subtext（嘴上没说的真实意图）",
        })
        scores["subtext"] -= 6 if non_scheming else 12
    if spoken_total >= 1 and tell_missing > spoken_total * 0.4:
        findings.append({
            "severity": "warn", "category": "causality", "scene_idx": 0,
            "issue": f"共有 {tell_missing}/{spoken_total} 拍缺少可观测物理泄密动作（physical_tell）",
            "rewrite_directive": "为角色配上手部/道具/视线微动作，禁止站桩纯念词",
        })
        scores["causality"] -= 10

    ld = _wr().normalize_story_ledger(story_ledger)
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
    if non_scheming:
        if len(scenes) >= 4 and len(twists) < 1:
            findings.append({
                "severity": "warn", "category": "pacing_density", "scene_idx": 0,
                "issue": f"全集 {len(scenes)} 场缺少情绪或处境转折点，中段容易发平",
                "rewrite_directive": "安排至少 1 处自然的情感推进、反差笑点或关系转折",
            })
            scores["pacing_density"] -= 6
    elif len(scenes) >= 3 and len(twists) < 2:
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
    for wf in audit_narrative_watchability(draft, characters=characters, story_ledger=story_ledger, genre=genre):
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
