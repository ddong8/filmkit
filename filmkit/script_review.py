"""前期剧情与分镜审定引擎（0-GPU 内容把关 · v3.7.0）。

在烧任何首帧生图或云端 GPU 算力之前，从 5 个维度对剧集故事梗概与分镜脚本做结构化审定：
1) narrative（叙事与钩子）：前 3 秒强开场钩子、冲突推进、结尾悬念与情绪曲线；
2) dialogue（台词与语速）：按中文口语语速（约 4.5 字/秒）校验是否念得完、书面翻译腔与对白自然度；
3) continuity（设定与连戏）：交叉核对角色圣经、道具圣经、场景圣经、多季大纲与前集连戏状态，拦截漏建角色与跨集设定冲突；
4) causality（物理因果与可拍性）：拦截单镜塞入长台词+高爆发物理动作过载、口头宣布开火/爆炸却缺少紧随结果镜；
5) cinematography（电影分镜语言）：复用景别、角度、视线与长短镜节奏审计。

支持：
- 纯离线确定性规则引擎（零 API Key、零 GPU，毫秒级出报告）；
- 有 Gemini / OpenAI-compat Key 时自动叠加长上下文编剧级 LLM 深度语义审稿（失败安全回落规则层）；
- 按审定发现 + 人工批注一键修订剧本与分镜，生成结构化字段 diff 供审核与回滚。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.request
from typing import Any, Callable

from filmkit import cinematography as cine
from filmkit.speech import split_dialogue_speaker

SCRIPT_REVIEW_STATUSES = ("draft", "reviewing", "changes_requested", "approved")

_CJK_OR_WORD_RE = re.compile(r"[\u4e00-\u9fff]|[A-Za-z0-9]+")
_SPEECH_CN_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
_TRIGGER_ACTION_WORDS = (
    "开火", "射击", "发射", "开枪", "引爆", "炸", "斩", "劈", "放箭", "冲锋", "杀",
    "fire", "shoot", "trigger", "explode", "detonate", "slash",
)
_REACTION_OR_IMPACT_WORDS = (
    "中弹", "断旗", "炸裂", "爆炸", "火光", "火星", "枪口焰", "后坐力", "坠马", "倒地", "惊骇", "震惊", "止步", "崩裂", "鲜血", "飞溅",
    "muzzle", "flash", "recoil", "snap", "shatter", "impact", "spark", "shock", "stagger", "collapse", "fall", "panic",
)
_BOOKISH_CLICHES = (
    "总而言之", "综上所述", "众所周知", "显而易见", "毋庸置疑", "不仅如此", "与此同时", "由此可见", "简而言之",
)
_DAY_WORDS = ("白天", "烈日", "正午", "艳阳", "阳光明媚", "清晨", "daylight", "noon", "sunny")
_NIGHT_WORDS = ("夜晚", "雨夜", "深夜", "午夜", "黑夜", "月光", "火把", "night", "midnight", "moonlight")


def compute_script_hash(story_text: str, shots: list[dict[str, Any]]) -> str:
    """计算剧本正文与分镜文本/时长的稳定 SHA-256 摘要，剧本或分镜一改立即使旧审定失效。"""
    norm_shots = []
    for i, s in enumerate(shots or [], 1):
        if not isinstance(s, dict):
            continue
        norm_shots.append({
            "idx": int(s.get("sort_order") or s.get("idx") or i),
            "duration": round(float(s.get("duration") or cine.infer_duration_sec(s)), 2),
            "cast": list(s.get("cast") or s.get("refs") or []),
            "dialogue": str(s.get("dialogue") or s.get("line") or "").strip(),
            "subtitle": str(s.get("subtitle") or "").strip(),
            "prompt": str(s.get("prompt") or s.get("action") or "").strip(),
            "acting": str(s.get("acting") or s.get("tone") or "").strip(),
            "shot_scale": str(s.get("shot_scale") or "").strip(),
            "camera_angle": str(s.get("camera_angle") or "").strip(),
            "emotion": str(s.get("emotion") or "").strip(),
        })
    payload = {"story_text": str(story_text or "").strip(), "shots": norm_shots}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def synced_subtitle(old_dialogue: str, subtitle: str, dialogue: str) -> str:
    """自动生成的原句和去角色名前缀两种字幕跟随改词，独立编辑的字幕原样保留。"""
    old = str(old_dialogue or "").strip()
    sub = str(subtitle or "").strip()
    if sub and sub == old:
        return str(dialogue or "").strip()
    if sub and sub == split_dialogue_speaker(old)[1]:
        return split_dialogue_speaker(dialogue)[1]
    return subtitle or ""


def _count_spoken_units(dialogue: str, cast=None) -> int:
    _, txt = split_dialogue_speaker(dialogue, cast)
    return len(_SPEECH_CN_CHAR_RE.findall(txt))


def _make_finding(
    fid: str,
    severity: str,
    category: str,
    title: str,
    detail: str,
    suggestion: str,
    *,
    shot_idx: int | None = None,
    source: str = "rules",
) -> dict[str, Any]:
    return {
        "id": fid,
        "severity": severity if severity in ("error", "warn", "info") else "warn",
        "category": category,
        "shot_idx": shot_idx,
        "title": title,
        "detail": detail,
        "suggestion": suggestion,
        "source": source,
    }


def audit_script_deterministic(
    episode: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    characters: list[dict[str, Any]] | None = None,
    scenes: list[dict[str, Any]] | None = None,
    props: list[dict[str, Any]] | None = None,
    continuity: dict[str, Any] | None = None,
    season_plan: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """纯离线 0-GPU 确定性剧情与分镜审定，输出 5 维得分、结构化问题列表与可执行修改建议。"""
    story_text = str(episode.get("story_text") or "").strip()
    shots = list(shots or [])
    chars = list(characters or [])
    char_names = {str(c.get("name") or "").strip() for c in chars if str(c.get("name") or "").strip()}
    prop_list = list(props or [])
    scene_list = list(scenes or [])
    cont = dict(continuity or {})

    findings: list[dict[str, Any]] = []
    scores = {
        "narrative": 88,
        "dialogue": 92,
        "continuity": 94,
        "causality": 92,
        "cinematography": 100,
    }
    seq = 0

    def _add(sev: str, cat: str, title: str, detail: str, suggestion: str, shot_idx: int | None = None) -> None:
        nonlocal seq
        seq += 1
        findings.append(_make_finding(f"r{seq:02d}", sev, cat, title, detail, suggestion, shot_idx=shot_idx, source="rules"))

    # ---------- 1. 基础完整度与叙事结构 ----------
    if not shots:
        scores["narrative"] = 25
        scores["cinematography"] = 0
        _add("error", "narrative", "尚未拆解分镜", "当前剧集分镜为空，无法进行镜头级审定与开拍。", "先填写故事梗概并执行 AI 拆镜，或手动添加分镜。")
    if len(story_text) < 20 and len(shots) < 3:
        scores["narrative"] -= 25
        _add("warn", "narrative", "故事梗概过于简略", f"故事正文仅 {len(story_text)} 字，缺少明确冲突与转折设定。", "补充本集核心冲突、爽点反转与结尾钩子（建议 80–400 字）。")

    total_dur = 0.0
    spoken_count = 0
    for i, s in enumerate(shots, 1):
        idx = int(s.get("sort_order") or s.get("idx") or i)
        dur = float(s.get("duration") or cine.infer_duration_sec(s))
        total_dur += dur
        line = str(s.get("dialogue") or s.get("line") or "").strip()
        prompt = str(s.get("prompt") or s.get("action") or "").strip()

        if not prompt:
            scores["causality"] -= 12
            _add("error", "causality", f"镜 #{idx} 缺少画面动作描述", "提示词/动作描述为空，开拍时模型无法生成有效镜头。", "补充具体的镜头主体动作、环境与光线描写。", shot_idx=idx)

        # ---------- 2. 台词语速与书面腔 ----------
        if line:
            spoken_count += 1
            n_chars = _count_spoken_units(line, s.get("cast"))
            cps = n_chars / max(0.8, dur - 0.35)
            if cps > 4.6 and n_chars >= 12:
                scores["dialogue"] -= 14
                need_sec = round(n_chars / 3.6 + 0.5, 1)
                _add(
                    "error", "dialogue",
                    f"镜 #{idx} 台词过长念不完（{n_chars} 字 / {dur:.1f}s）",
                    f"按中文自然影视语速约 {cps:.1f} 字/秒，极易出现赶拍吞字或画面切镜截断。",
                    f"精简台词至 {max(6, int((dur - 0.5) * 3.6))} 字以内，或把镜头延长至 {min(6.5, need_sec):.1f}s / 拆为两镜。",
                    shot_idx=idx,
                )
            elif cps > 3.9 and n_chars >= 10:
                scores["dialogue"] -= 6
                _add(
                    "warn", "dialogue",
                    f"镜 #{idx} 台词语速偏赶（{n_chars} 字 / {dur:.1f}s）",
                    f"当前语速约 {cps:.1f} 字/秒（自然从容影视语速建议 3.2~3.8 字/秒），留白与情绪停顿空间偏少。",
                    "适度删去虚词或增加 0.5s 表演停顿。",
                    shot_idx=idx,
                )
            hit_bookish = [w for w in _BOOKISH_CLICHES if w in line]
            if hit_bookish:
                scores["dialogue"] -= 8
                _add(
                    "warn", "dialogue",
                    f"镜 #{idx} 台词存在书面说明腔",
                    f"台词包含书面词「{'、'.join(hit_bookish)}」，缺乏短剧人物口语冲击力。",
                    "改为短句口语和带情绪潜台词的直接对话。",
                    shot_idx=idx,
                )
            from filmkit import writers_room as _wr
            hit_ai = [w for w in _wr.AI_CLICHE_PATTERNS if w in line or w in prompt]
            if hit_ai and not hit_bookish:
                scores["dialogue"] -= 8
                _add(
                    "warn", "dialogue",
                    f"镜 #{idx} 出现 AI 模板/直白情绪词「{hit_ai[0]}」",
                    "台词或动作描写带有典型 AI 体检报告腔，缺少真实电影潜台词与物理表现。",
                    "删去情绪总结词，改用具体物理微动作和借题发挥的口语短句。",
                    shot_idx=idx,
                )
            # 按角色机械语态卡检查禁词（OOC）
            cast_for_shot = [str(x).strip() for x in (s.get("cast") or []) if str(x).strip()]
            spk_guess = str(s.get("speaker") or "").strip() or split_dialogue_speaker(line, cast_for_shot)[0]
            if spk_guess:
                for ch in chars:
                    if str(ch.get("name") or "").strip() == spk_guess:
                        vc = _wr.normalize_voice_card(ch.get("voice_card") or ch.get("voice_card_json"))
                        for fw in vc["forbidden_words"]:
                            if fw and fw in line:
                                scores["dialogue"] -= 10
                                _add(
                                    "warn", "dialogue",
                                    f"镜 #{idx} 角色「{spk_guess}」台词命中语态卡禁词「{fw}」",
                                    f"角色「{spk_guess}」说出了设定禁止的口吻词，存在人物 OOC 风险。",
                                    f"按「{spk_guess}」的机械语态卡与标杆原句改写。",
                                    shot_idx=idx,
                                )
                                break

    # 前 3 秒钩子与结尾悬念检查
    if shots:
        first_blob = (str(shots[0].get("prompt") or shots[0].get("action") or "") + " " + str(shots[0].get("dialogue") or shots[0].get("line") or "")).strip()
        if len(first_blob) < 12:
            scores["narrative"] -= 12
            _add("warn", "narrative", "首镜前 3 秒钩子偏弱", "第 1 镜信息量过薄，开场难以抓住观众注意力。", "在首镜直接抛入强视觉反差、危机压迫或核心悬念台词。", shot_idx=1)
        last_s = shots[-1]
        last_emo = str(last_s.get("emotion") or "").strip().lower()
        last_line = str(last_s.get("dialogue") or last_s.get("line") or "").strip()
        last_outro = str(last_s.get("outro") or "").strip()
        if len(shots) >= 4 and not last_line and not last_outro and last_emo not in ("climax", "twist", "reveal", "heal", "cliffhanger"):
            scores["narrative"] -= 8
            _add("info", "narrative", "尾镜收口钩子可加强", "最后一镜未标注高潮/反转情绪或追更悬念提示。", "在尾镜加入反差宣言、悬念定格或下集预告钩子。", shot_idx=len(shots))

    # ---------- 3. 动作物理因果闭环检查 ----------
    act_audit = cine.audit_action_causality(shots)
    for ov in act_audit["overloaded_shots"]:
        scores["causality"] -= 14
        _add(
            "warn", "causality",
            f"镜 #{ov['idx']} 长台词与爆发动作过载",
            f"单镜 {ov['duration']:.1f}s 同时塞入 {ov['dialogue_chars']} 字台词和强物理爆发动作，单模型容易只顾对口型而漏演物理爆点。",
            "拆成「对白铺垫镜 + 1.5-2.2s 无台词纯物理动作爆点短镜」，或精简台词到 8 字以内并配置 must_show_events。",
            shot_idx=ov["idx"],
        )

    for i, s in enumerate(shots):
        idx = int(s.get("sort_order") or s.get("idx") or (i + 1))
        cur_blob = (str(s.get("dialogue") or s.get("line") or "") + " " + str(s.get("prompt") or s.get("action") or "")).lower()
        if any(k in cur_blob for k in _TRIGGER_ACTION_WORDS):
            # 检查本镜或紧随下一镜是否明确写了物理结果/反应描写
            next_blob = ""
            if i + 1 < len(shots):
                ns = shots[i + 1]
                next_blob = (str(ns.get("dialogue") or ns.get("line") or "") + " " + str(ns.get("prompt") or ns.get("action") or "")).lower()
            has_payoff = any(k in cur_blob or k in next_blob for k in _REACTION_OR_IMPACT_WORDS)
            if not has_payoff:
                scores["causality"] -= 12
                _add(
                    "warn", "causality",
                    f"镜 #{idx} 触发动作缺少明确物理后果",
                    "本镜出现开火/袭击类触发指令，但本镜及紧随下一镜均未描写清晰的物理结果（如枪口焰、目标受击、物体炸裂或敌方惊骇反应）。",
                    "在紧随其后插入 1.5-2.5s 物理命中/目标反应镜头，形成完整的因果爽感闭环。",
                    shot_idx=idx,
                )

    # ---------- 4. 跨集设定、角色/道具/场景圣经一致性 ----------
    if char_names:
        missing_cast_seen: set[str] = set()
        for i, s in enumerate(shots, 1):
            idx = int(s.get("sort_order") or s.get("idx") or i)
            for cname in (s.get("cast") or []):
                cn = str(cname or "").strip()
                if cn and cn not in char_names and cn not in missing_cast_seen:
                    missing_cast_seen.add(cn)
                    scores["continuity"] -= 12
                    _add(
                        "error", "continuity",
                        f"角色「{cn}」未在角色圣经建档",
                        f"镜 #{idx} 引用了角色「{cn}」，但项目角色库中不存在该角色，开拍时将无法锁脸和锁声线。",
                        f"在角色圣经新建「{cn}」并生成定妆照，或修正分镜中的角色名拼写。",
                        shot_idx=idx,
                    )

    # 昼夜连续性冲突排查（对比连戏账本 time_of_day vs 首镜画面描述）
    cont_tod = str(cont.get("time_of_day") or "").strip().lower()
    if cont_tod and shots:
        first_txt = (str(shots[0].get("prompt") or shots[0].get("action") or "") + " " + story_text[:120]).lower()
        cont_is_night = any(w in cont_tod for w in ("夜", "晚", "night"))
        cont_is_day = any(w in cont_tod for w in ("白", "晨", "午", "day"))
        has_time_jump = any(w in (story_text + " " + first_txt) for w in ("次日", "第二天", "翌日", "三天后", "天亮", "入夜", "黄昏", "next day"))
        if cont_is_night and any(w in first_txt for w in _DAY_WORDS) and not has_time_jump:
            scores["continuity"] -= 10
            _add(
                "warn", "continuity",
                "跨集昼夜时间线疑似跳变",
                f"上一集连戏账本结尾时段为「{cont.get('time_of_day')}」，但本集首镜直接出现白天/日光描写且未交待时间跳转。",
                "若承接上集请保持夜景光影，若已过一夜请在开场压屏或台词明确交待“次日清晨”。",
                shot_idx=1,
            )
        elif cont_is_day and any(w in first_txt for w in _NIGHT_WORDS) and not has_time_jump:
            scores["continuity"] -= 10
            _add(
                "warn", "continuity",
                "跨集昼夜时间线疑似跳变",
                f"上一集连戏账本结尾时段为「{cont.get('time_of_day')}」，但本集首镜直接切为夜景且未交待时间推进。",
                "补充时间过渡说明或对齐上集时段光影。",
                shot_idx=1,
            )

    # 伤势/连戏道具提醒（英文 prompt 常见音译名，需同时对照 cast 列表判断角色是否在本集出场）
    cont_injuries = cont.get("injuries") if isinstance(cont.get("injuries"), dict) else {}
    if cont_injuries and shots:
        all_cast = {
            str(c or "").strip()
            for s in shots
            for c in (s.get("cast") or [])
            if str(c or "").strip()
        }
        all_txt = (
            story_text
            + " "
            + " ".join(
                f"{s.get('prompt') or ''} {s.get('action') or ''} {s.get('dialogue') or ''}"
                for s in shots
            )
        )
        for who, inj in cont_injuries.items():
            who_s = str(who or "").strip()
            inj_s = str(inj or "").strip()
            if (who_s in all_cast or who_s in all_txt) and inj_s and inj_s[:2] not in all_txt:
                scores["continuity"] -= 6
                _add(
                    "info", "continuity",
                    f"上集连戏伤势/状态未在分镜体现（{who_s}）",
                    f"连戏账本记录「{who_s}」结尾状态为「{inj_s}」，本集分镜描写中未显式提及。",
                    "如仍处于同一时间线，建议在相关近景提示词补上对应战损/伤痕细节以增强连续感。",
                )

    # 场景圣经覆盖提醒
    if shots and not scene_list and len(shots) >= 4:
        scores["continuity"] -= 5
        _add(
            "info", "continuity",
            "尚未建立场景空景母图（Scene Bible）",
            "当前项目尚未配置场景基准空景板，多镜独立生首帧易出现建筑材质与背景光影漂移。",
            "在「角色与场景资产」里为主要场景生成纯无人基准空景板并绑定至对应分镜。",
        )

    # ---------- 5. 分镜电影语言审计 ----------
    div = cine.audit_storyboard_diversity(shots) if shots else {"score": 0, "issues": [], "metrics": {}}
    scores["cinematography"] = int(div.get("score") or 0)
    for iss in (div.get("issues") or []):
        _add("warn", "cinematography", "分镜构图/节奏模板化风险", iss, "在审定前点击「一键电影化排景」或手动拉开 wide/OTS/closeup/特写与时长节奏。")

    for k in scores:
        scores[k] = max(0, min(100, int(scores[k])))

    overall = round(
        scores["narrative"] * 0.24
        + scores["dialogue"] * 0.22
        + scores["continuity"] * 0.20
        + scores["causality"] * 0.20
        + scores["cinematography"] * 0.14
    )
    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warn")
    if err_cnt > 0 or overall < 65:
        verdict = "fail"
    elif warn_cnt >= 3 or overall < 80:
        verdict = "needs_revision"
    else:
        verdict = "pass"

    summary = (
        f"共审定 {len(shots)} 镜（总时长约 {total_dur:.1f}s，对白镜 {spoken_count} 镜），"
        f"综合评分 {overall}/100（阻断问题 {err_cnt} 项、优化建议 {warn_cnt} 项）。"
    )
    if verdict == "pass":
        summary += "剧本结构、语速与连戏基础达标，可审定通过并进入生图/开拍。"
    elif verdict == "needs_revision":
        summary += "建议先按提示优化节奏、因果链或连戏细节，再定稿锁版开拍。"
    else:
        summary += "存在阻断级缺陷（如缺画面描述、超长台词或未建档角色），建议先修复再开拍。"

    return {
        "method": "rules",
        "overall_score": overall,
        "scores": scores,
        "verdict": verdict,
        "summary": summary,
        "findings": findings,
        "metrics": {
            "shot_count": len(shots),
            "spoken_shots": spoken_count,
            "total_duration_sec": round(total_dur, 1),
            "error_count": err_cnt,
            "warn_count": warn_cnt,
            "prop_count": len(prop_list),
            "scene_count": len(scene_list),
            "overloaded_action_shots": len(act_audit["overloaded_shots"]),
            "fast_action_beats": act_audit["fast_action_beats"],
        },
        "script_hash": compute_script_hash(story_text, shots),
    }


def _invoke_llm_json(
    prompt: str,
    settings: dict[str, Any] | None,
    *,
    llm_caller: Callable[[str, dict[str, Any]], str] | None = None,
    timeout: int = 35,
) -> dict[str, Any] | None:
    """统一调用 Gemini / OpenAI-compat 返回严格 JSON；无 Key 或异常安全返回 None。"""
    from filmkit.serve import engines as _eng

    st = settings or {}
    raw_text = ""
    if llm_caller is not None:
        try:
            raw_text = llm_caller(prompt, st) or ""
        except Exception:
            return None
    else:
        provider = (st.get("llm_provider") or "gemini").strip().lower()
        llm_key = (st.get("llm_api_key") or "").strip()
        llm_base = (st.get("llm_base_url") or "").strip()
        if provider == "antigravity":
            from filmkit import antigravity_llm as agy_llm

            try:
                _, raw_text = agy_llm.call_antigravity_text(
                    prompt,
                    system_prompt="You are a senior Chinese short-drama script doctor. Return strict valid JSON only.",
                    model=str(st.get("antigravity_model") or st.get("llm_model") or "").strip(),
                    timeout=max(45, int(timeout or 60)),
                )
            except Exception:
                return None
        elif provider == "openai_compat" and llm_base and llm_key:
            from filmkit.serve.security import validate_outbound_url
            url = validate_outbound_url(_eng._resolve_endpoint(llm_base, "/chat/completions"))
            model = (st.get("llm_model") or "gemini-flash-latest").strip()
            payload = {
                "model": model,
                "temperature": 0.25,
                "messages": [
                    {"role": "system", "content": "You are a senior Chinese short-drama script doctor. Return strict valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {llm_key}"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    raw_text = str((((body.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
            except Exception:
                return None
        else:
            from filmkit import google_models as gm

            g_key = llm_key or os.environ.get("GEMINI_API_KEY", "").strip()
            if not g_key:
                sec_file = os.path.expanduser("~/.secrets/gemini_api_key")
                if os.path.isfile(sec_file):
                    try:
                        g_key = open(sec_file, encoding="utf-8").read().strip()
                    except OSError:
                        g_key = ""
            if not g_key:
                return None
            api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
            proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
            explicit_m = (st.get("gemini_model") or "").strip()
            model = gm.pick_best_model("script", g_key, explicit=explicit_m, api_base=api_base, proxy_secret=proxy_secret)
            url = f"{api_base}/v1beta/models/{model}:generateContent"
            headers = {"Content-Type": "application/json", "x-goog-api-key": g_key, "User-Agent": "filmkit/1.0"}
            if proxy_secret:
                headers["X-Proxy-Secret"] = proxy_secret
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.25, "responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=max(timeout, 60.0)) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    raw_text = gm.extract_gemini_text(body)
            except Exception:
                return None

    if not raw_text.strip():
        return None
    try:
        parsed = _eng._extract_json_block(raw_text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def audit_script_smart(
    episode: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    characters: list[dict[str, Any]] | None = None,
    scenes: list[dict[str, Any]] | None = None,
    props: list[dict[str, Any]] | None = None,
    continuity: dict[str, Any] | None = None,
    season_plan: dict[str, Any] | None = None,
    settings: dict[str, Any] | None = None,
    use_llm: bool = True,
    llm_caller: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    """前期剧本与分镜深度审定：确定性规则底座 + 可选长上下文大模型编剧语义审稿。"""
    base = audit_script_deterministic(
        episode, shots,
        characters=characters, scenes=scenes, props=props,
        continuity=continuity, season_plan=season_plan,
    )
    if not use_llm:
        return base

    char_desc = "\n".join(
        f"- {c.get('name', '')} ({c.get('role', '')}): {str(c.get('look') or '')[:120]}"
        for c in (characters or []) if c.get("name")
    ) or "(未建档)"
    prop_desc = "\n".join(
        f"- {p.get('name', '')} [{p.get('category', '')}]: {str(p.get('description') or '')[:100]}"
        for p in (props or []) if p.get("name")
    ) or "(无)"
    shot_desc = "\n".join(
        f"镜#{int(s.get('sort_order') or s.get('idx') or i)} ({float(s.get('duration') or 4.0):.1f}s, "
        f"{s.get('shot_scale') or 'medium'}/{s.get('camera_angle') or 'eye_level'}, cast={s.get('cast') or []}): "
        f"画面={str(s.get('prompt') or s.get('action') or '')[:180]} | 台词={str(s.get('dialogue') or s.get('line') or '')[:100]}"
        for i, s in enumerate(shots or [], 1)
    ) or "(无分镜)"
    cont_txt = json.dumps(continuity or {}, ensure_ascii=False)[:600]
    season_txt = json.dumps(season_plan or {}, ensure_ascii=False)[:800]

    prompt = (
        "你是顶级爆款中文短剧（如《持械入宋》级别）的资深剧本总监与执行制片。请在开拍烧 GPU 算力前，对下面这集的剧本与分镜做严格审定。\n"
        "重点审查 5 件事：\n"
        "1. 叙事与爽点节奏：前 3 秒钩子够不够强？冲突推进有没有注水？结尾是否留住观众追更？\n"
        "2. 逻辑漏洞与人物 OOC：角色行为动机是否合理？是否与历史/军事/现实常识或前集设定冲突？\n"
        "3. 台词自然度与潜台词：是否顺口像真人说话？有没有尴尬说教/翻译腔？\n"
        "4. 分镜物理因果闭环：喊开火/动作触发后，有没有独立镜头把物理结果和对手反应演出来？\n"
        "5. AI 可拍性：单镜有没有塞太多人物或复杂并发动作导致 AI 必然崩坏？\n\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        '{"scores": {"narrative": 85, "dialogue": 82, "continuity": 90, "causality": 78}, '
        '"summary": "2-3 句犀利具体的审定总评", '
        '"findings": [{"severity": "error|warn|info", "category": "narrative|dialogue|continuity|causality|cinematography", '
        '"shot_idx": 5, "title": "简短问题标题", "detail": "具体问题说明", "suggestion": "可直接执行的改法"}]}\n\n'
        f"剧集标题：{episode.get('title', '')}\n"
        f"故事梗概：{str(episode.get('story_text') or '')[:1500]}\n"
        f"角色圣经：\n{char_desc}\n"
        f"道具圣经：\n{prop_desc}\n"
        f"跨集连戏状态：{cont_txt}\n"
        f"多季大纲：{season_txt}\n"
        f"当前分镜列表：\n{shot_desc}\n"
    )

    llm_data = _invoke_llm_json(prompt, settings, llm_caller=llm_caller)
    if not llm_data:
        return base

    merged_scores = dict(base["scores"])
    llm_scores = llm_data.get("scores") if isinstance(llm_data.get("scores"), dict) else {}
    for k in ("narrative", "dialogue", "continuity", "causality"):
        if k in llm_scores:
            try:
                v = max(0, min(100, int(round(float(llm_scores[k])))))
                # 规则层与语义层加权融合，避免大模型漏掉硬性字数/缺建档错误
                merged_scores[k] = int(round(merged_scores[k] * 0.4 + v * 0.6))
            except (TypeError, ValueError):
                pass

    merged_findings = list(base["findings"])
    seen_titles = {(f.get("shot_idx"), str(f.get("title") or "").strip()) for f in merged_findings}
    llm_seq = 0
    for item in (llm_data.get("findings") or []):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        detail = str(item.get("detail") or "").strip()
        if not title or not detail:
            continue
        raw_idx = item.get("shot_idx")
        s_idx = int(raw_idx) if isinstance(raw_idx, (int, float)) and int(raw_idx) > 0 else None
        if (s_idx, title) in seen_titles:
            continue
        seen_titles.add((s_idx, title))
        llm_seq += 1
        cat = str(item.get("category") or "narrative").strip().lower()
        if cat not in ("narrative", "dialogue", "continuity", "causality", "cinematography"):
            cat = "narrative"
        merged_findings.append(_make_finding(
            f"ai{llm_seq:02d}",
            str(item.get("severity") or "warn").strip().lower(),
            cat, title, detail,
            str(item.get("suggestion") or "按审定意见微调对应分镜或对白。").strip(),
            shot_idx=s_idx, source="llm",
        ))

    overall = round(
        merged_scores["narrative"] * 0.24
        + merged_scores["dialogue"] * 0.22
        + merged_scores["continuity"] * 0.20
        + merged_scores["causality"] * 0.20
        + merged_scores["cinematography"] * 0.14
    )
    err_cnt = sum(1 for f in merged_findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in merged_findings if f["severity"] == "warn")
    verdict = "fail" if (err_cnt > 0 or overall < 65) else ("needs_revision" if (warn_cnt >= 3 or overall < 80) else "pass")
    llm_sum = str(llm_data.get("summary") or "").strip()
    summary = f"{llm_sum}（规则+AI综合评分 {overall}/100，阻断 {err_cnt} 项、建议 {warn_cnt} 项）" if llm_sum else base["summary"]

    out = dict(base)
    out.update({
        "method": "llm+rules",
        "overall_score": overall,
        "scores": merged_scores,
        "verdict": verdict,
        "summary": summary,
        "findings": merged_findings,
        "metrics": {**base["metrics"], "error_count": err_cnt, "warn_count": warn_cnt},
    })
    return out


def compute_script_diff(
    old_story: str,
    old_shots: list[dict[str, Any]],
    new_story: str,
    new_shots: list[dict[str, Any]],
) -> dict[str, Any]:
    """计算剧本修订前后的可读结构化差异（供前端高亮展示与人工确认）。"""
    shot_diffs: list[dict[str, Any]] = []
    old_by_id = {s["id"]: i for i, s in enumerate(old_shots) if s.get("id")}
    aligned = any(s.get("id") in old_by_id for s in new_shots)
    pairs = []
    retained = set()
    for i, row in enumerate(new_shots):
        original = old_by_id.get(row.get("id")) if aligned else (i if i < len(old_shots) else None)
        pairs.append((i, original, row))
        retained.add(original)
    pairs.extend((i, i, None) for i in range(len(old_shots)) if i not in retained)
    for i, original, n in pairs:
        o = old_shots[original] if original is not None else None
        if o is None and n is not None:
            shot_diffs.append({"shot_idx": i + 1, "change": "added", "after": {
                "dialogue": n.get("dialogue", ""), "prompt": n.get("prompt", ""), "duration": n.get("duration", 3.5),
            }})
        elif n is None and o is not None:
            shot_diffs.append({"shot_idx": i + 1, "change": "removed", "before": {
                "dialogue": o.get("dialogue", ""), "prompt": o.get("prompt", ""), "duration": o.get("duration", 3.5),
            }})
        elif o is not None and n is not None:
            fields_changed: dict[str, dict[str, Any]] = {}
            if i != original:
                fields_changed["sort_order"] = {"before": original + 1, "after": i + 1}
            for fk in ("dialogue", "subtitle", "prompt", "cast", "acting", "shot_scale", "camera_angle",
                       "eyeline", "duration", "emotion"):
                ov = o.get(fk)
                nv = n.get(fk)
                if fk == "duration":
                    if round(float(ov or 0), 2) != round(float(nv or 0), 2):
                        fields_changed[fk] = {"before": round(float(ov or 0), 2), "after": round(float(nv or 0), 2)}
                elif fk == "cast" and (ov or []) != (nv or []):
                    fields_changed[fk] = {"before": "、".join(map(str, ov or [])), "after": "、".join(map(str, nv or []))}
                elif fk == "cast":
                    continue
                elif str(ov or "").strip() != str(nv or "").strip():
                    fields_changed[fk] = {"before": str(ov or ""), "after": str(nv or "")}
            if fields_changed:
                shot_diffs.append({"shot_idx": i + 1, "change": "modified", "fields": fields_changed})
    return {
        "story_changed": str(old_story or "").strip() != str(new_story or "").strip(),
        "old_shot_count": len(old_shots),
        "new_shot_count": len(new_shots),
        "changed_shots": len(shot_diffs),
        "shot_diffs": shot_diffs,
    }


def _revision_sources(old_shots, proposed):
    """按原镜号绑定导演和剪辑数据。旧模型不回传镜号时只匹配唯一原文或等长改稿。"""
    by_id = {str(s.get("id") or i): s for i, s in enumerate(old_shots, 1)}
    by_num = {str(i): s for i, s in enumerate(old_shots, 1)}
    used = set()
    positional = len(proposed) == len(old_shots) and not any(
        k in raw for raw in proposed for k in ("shot_id", "id", "source_idx", "idx")
    )
    for idx, raw in enumerate(proposed):
        if "shot_id" in raw or "id" in raw:
            source = by_id.get(str(raw.get("shot_id", raw.get("id"))))
        elif "source_idx" in raw or "idx" in raw:
            source = by_num.get(str(raw.get("source_idx", raw.get("idx"))))
        else:
            matches = [s for s in old_shots if any(
                raw.get(k) and raw[k] == s.get(k) for k in ("dialogue", "prompt")
            )]
            source = matches[0] if len(matches) == 1 else (old_shots[idx] if positional else None)
        if source is None or id(source) in used:
            yield {}
        else:
            used.add(id(source))
            yield source


def revise_script_with_feedback(
    episode: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    findings: list[dict[str, Any]] | None = None,
    annotations: list[dict[str, Any]] | None = None,
    instruction: str = "",
    characters: list[dict[str, Any]] | None = None,
    settings: dict[str, Any] | None = None,
    use_llm: bool = True,
    llm_caller: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any]:
    """根据审定问题、人工逐镜批注与额外修改意见，一键智能修订剧本与分镜并返回结构化 diff。

    - 有 LLM 时优先由编剧模型按批注精确改写台词、补拆物理因果短镜与优化构图提示词；
    - 无 LLM 或离线模式时执行确定性自动精修（修复超长台词时长、反站桩多景别重排、去除书面腔连接词）。
    """
    old_story = str(episode.get("story_text") or "").strip()
    old_shots = [dict(s) for s in (shots or [])]

    fb_lines: list[str] = []
    for f in (findings or []):
        if isinstance(f, dict) and f.get("severity") in ("error", "warn"):
            tag = f"镜#{f['shot_idx']}" if f.get("shot_idx") else "全集"
            fb_lines.append(f"- [审定/{tag}] {f.get('title', '')}：{f.get('suggestion') or f.get('detail', '')}")
    for a in (annotations or []):
        if isinstance(a, dict) and str(a.get("status") or "open") == "open":
            tag = f"镜#{a['shot_idx']}" if a.get("shot_idx") else "全集"
            fb_lines.append(f"- [人工批注/{tag}] {a.get('comment', '')}")
    if (instruction or "").strip():
        fb_lines.append(f"- [额外要求] {instruction.strip()}")

    method = "rules"
    new_story = old_story
    new_shots: list[dict[str, Any]] = []
    rev_summary = ""

    if use_llm and old_shots and fb_lines:
        cur_json = json.dumps([
            {
                "idx": i + 1,
                "shot_id": str(s.get("id") or i + 1),
                "duration": round(float(s.get("duration") or 4.0), 2),
                "cast": list(s.get("cast") or []),
                "dialogue": str(s.get("dialogue") or ""),
                "subtitle": str(s.get("subtitle") or ""),
                "prompt": str(s.get("prompt") or ""),
                "acting": str(s.get("acting") or ""),
                "shot_scale": str(s.get("shot_scale") or ""),
                "camera_angle": str(s.get("camera_angle") or ""),
                "emotion": str(s.get("emotion") or ""),
            }
            for i, s in enumerate(old_shots)
        ], ensure_ascii=False)
        char_names = [str(c.get("name") or "") for c in (characters or []) if c.get("name")]
        prompt = (
            "你是资深中文短剧编剧与分镜导演。请严格按以下审定意见与人工批注，最小必要范围修订本集剧本与分镜（保留原有核心故事与已建档角色名，不删减必要剧情，可按需要补拆 1.5-2.2s 纯物理动作爆点短镜）。\n"
            "所有原镜头保留原 shot_id（不随调整顺序改变），补插镜头的 shot_id 必须为空串。未要求修改时保留原时长和手工字幕，未指定的景别、机位仍留空。严格返回紧凑 JSON：\n"
            '{"summary": "一句话概括本次修订点", "story_text": "修订后的故事梗概", '
            '"shots": [{"shot_id": "原镜号或空串", "duration": 4.0, "cast": ["角色名"], "dialogue": "口语化自然台词或空", "subtitle": "对应字幕", '
            '"prompt": "具体英文或中文电影画面动作描述", "acting": "表演情绪", "shot_scale": "wide|medium_wide|medium|ots|closeup|extreme_closeup", '
            '"camera_angle": "eye_level|low_angle|high_angle|over_shoulder|dutch", "emotion": "setup|tension|climax|twist|reveal|heal"}]}\n\n'
            f"可用角色名：{char_names}\n"
            f"原故事梗概：{old_story[:1500]}\n"
            f"原分镜 JSON：{cur_json}\n"
            f"需落实的审定与批注：\n{chr(10).join(fb_lines[:25])}\n"
        )
        llm_res = _invoke_llm_json(prompt, settings, llm_caller=llm_caller, timeout=45)
        if (llm_res and isinstance(llm_res.get("shots"), list) and llm_res["shots"]
                and all(isinstance(s, dict) for s in llm_res["shots"])):
            method = "llm"
            new_story = str(llm_res.get("story_text") or old_story).strip()
            rev_summary = str(llm_res.get("summary") or "按审定意见完成 AI 智能修订").strip()
            for raw_s, source in zip(llm_res["shots"], _revision_sources(old_shots, llm_res["shots"])):
                base_s = dict(source)
                old_line = source.get("dialogue") or ""
                line = str(raw_s["dialogue"] if raw_s.get("dialogue") is not None else old_line).strip()
                old_sub = source.get("subtitle") or ""
                sub = synced_subtitle(old_line, old_sub, line)
                if raw_s.get("subtitle") is not None and raw_s["subtitle"] != old_sub:
                    proposed = str(raw_s["subtitle"]).strip()
                    if not old_sub or sub != old_sub or proposed not in (line, split_dialogue_speaker(line)[1]):
                        sub = proposed
                base_s.update({
                    "duration": max(0.4, min(max(10.0, float(source.get("duration") or 0)),
                                              float(raw_s.get("duration") or source.get("duration") or 4.0))),
                    "cast": list(raw_s.get("cast") if isinstance(raw_s.get("cast"), list) else (base_s.get("cast") or [])),
                    "dialogue": line,
                    "subtitle": sub,
                    "prompt": str(raw_s.get("prompt") or base_s.get("prompt") or "").strip(),
                    "acting": str(raw_s.get("acting") if raw_s.get("acting") is not None else (base_s.get("acting") or "")).strip(),
                    "shot_scale": str(raw_s.get("shot_scale") or base_s.get("shot_scale") or ("" if source else "medium")).strip(),
                    "camera_angle": str(raw_s.get("camera_angle") or base_s.get("camera_angle") or ("" if source else "eye_level")).strip(),
                    "emotion": str(raw_s.get("emotion") if raw_s.get("emotion") is not None else (base_s.get("emotion") or "")).strip(),
                })
                if any(base_s.get(k) != source.get(k) for k in ("dialogue", "cast", "acting", "emotion")):
                    base_s["tts_preview_path"] = ""
                new_shots.append(base_s)

    if not new_shots:
        # 确定性自动精修回落：1) 清理书面腔连接词 2) 按台词字数校准镜头时长 3) 自动反站桩电影化景别重排
        adjusted: list[dict[str, Any]] = []
        fixed_items: list[str] = []
        for i, s in enumerate(old_shots, 1):
            ns = dict(s)
            line = str(ns.get("dialogue") or "").strip()
            if line:
                cleaned = line
                for cliche in _BOOKISH_CLICHES:
                    cleaned = cleaned.replace(cliche + "，", "").replace(cliche, "")
                cleaned = cleaned.strip("，, ")
                if cleaned != line:
                    ns["dialogue"] = cleaned
                    ns["subtitle"] = synced_subtitle(line, ns.get("subtitle") or "", cleaned)
                    ns["tts_preview_path"] = ""
                    fixed_items.append(f"镜#{i}去书面腔")
                n_chars = _count_spoken_units(cleaned, ns.get("cast"))
                cur_dur = float(ns.get("duration") or 3.5)
                if n_chars >= 10 and (n_chars / max(0.8, cur_dur - 0.35)) > 5.0:
                    want_dur = min(10.0, round(n_chars / 4.2 + 0.5, 1))
                    if want_dur > cur_dur + 0.15:
                        ns["duration"] = want_dur
                        fixed_items.append(f"镜#{i}延至{want_dur:.1f}s")
            adjusted.append(ns)
        new_shots = cine.enforce_storyboard_diversity(adjusted)
        for original, edited in zip(adjusted, new_shots):
            if original.get("dialogue") or original.get("active_candidate") or float(original.get("duration") or 0) >= 6.5:
                edited["duration"] = max(float(edited.get("duration") or 0), float(original.get("duration") or 3.5))
        rev_summary = (
            "离线确定性自动精修：" + "、".join(fixed_items[:6])
            if fixed_items
            else "离线确定性自动精修：已优化分镜景别、机位角度与长短镜节奏"
        )

    diff = compute_script_diff(old_story, old_shots, new_story, new_shots)
    return {
        "method": method,
        "summary": rev_summary,
        "story_text": new_story,
        "shots": new_shots,
        "diff": diff,
    }
