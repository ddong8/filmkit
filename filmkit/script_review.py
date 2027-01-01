"""前期剧情与分镜审定引擎（0-GPU 内容把关 · v3.7.0）。

在烧任何首帧生图或云端 GPU 算力之前，从 6 个维度对剧集故事梗概与分镜脚本做结构化审定：
1) narrative（叙事与钩子）：前 3 秒强开场钩子、冲突推进、结尾悬念与情绪曲线；
2) dialogue（台词与语速）：按中文口语语速（约 4.5 字/秒）校验是否念得完、书面翻译腔与对白自然度；
3) continuity（设定与连戏）：交叉核对角色圣经、道具圣经、场景圣经、多季大纲与前集连戏状态，拦截漏建角色与跨集设定冲突；
4) causality（物理因果与可拍性）：拦截单镜塞入长台词+高爆发物理动作过载、口头宣布开火/爆炸却缺少紧随结果镜；
5) cinematography（电影分镜语言）：复用景别、角度、视线与长短镜节奏审计；
6) viral（爆款情绪与题材合规 · v6.3）：钩子四型与前 3 秒信息点、15 秒切片情绪曲线与平段、30 秒内反转、结尾 5 秒钩子、
   五类爽点密度与打脸围观反应链、隔夜仇/伪爽点毒点、感叹号滥用/单句过长/术语堆叠、对白占比、一类审核题材风险。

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
from filmkit.cut_review import opening_candidates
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


# ---------- 6. viral（爆款情绪与题材合规 · v6.3）----------
# 项目内部试拍参考值：钩子四型 + 前 3 秒 ≥3 个新信息点 + 6 秒内亮出主角诉求；每 15 秒切片情绪强度 1-5 分、
# 相邻持平 ≥3 次判节奏不合格；30 秒内一个小反转；结尾 5 秒钩子；五类爽点每分钟 3-4 个；
# 毒点（隔夜仇/伪爽点）；台词短狠可传播（限感叹号与术语密度）；题材一类审核风险关键词。
VIRAL_PAYOFF_TYPES: dict[str, str] = {
    "face_slap": "逆袭打脸",
    "identity_reversal": "身份反转",
    "truth_reveal": "真相揭露",
    "warmth": "温情瞬间",
    "spectacle": "视觉奇观",
}
_PAYOFF_ALIASES: dict[str, str] = {
    "face_slap": "face_slap", "faceslap": "face_slap", "slap": "face_slap", "comeback": "face_slap",
    "逆袭打脸": "face_slap", "打脸": "face_slap", "逆袭": "face_slap",
    "identity_reversal": "identity_reversal", "identity": "identity_reversal", "身份反转": "identity_reversal", "掉马": "identity_reversal",
    "truth_reveal": "truth_reveal", "truth": "truth_reveal", "reveal": "truth_reveal", "真相揭露": "truth_reveal", "真相": "truth_reveal",
    "warmth": "warmth", "warm": "warmth", "heal": "warmth", "温情瞬间": "warmth", "温情": "warmth",
    "spectacle": "spectacle", "vfx": "spectacle", "视觉奇观": "spectacle", "奇观": "spectacle",
}
# 情绪标签 → 1-5 强度（未知或空标签按台词/关键词推断）
_EMOTION_INTENSITY: dict[str, int] = {
    "setup": 1, "calm": 1, "neutral": 1, "establishing": 1, "quiet": 1, "daily": 1, "铺垫": 1, "平静": 1,
    "heal": 2, "warm": 2, "sad": 2, "melancholy": 2, "tender": 2, "温情": 2, "悲伤": 2,
    "tension": 3, "suspense": 3, "confrontation": 3, "conflict": 3, "anger": 3, "fear": 3, "resolve": 3,
    "threat": 3, "紧张": 3, "悬疑": 3, "对峙": 3, "愤怒": 3,
    "shock": 4, "reveal": 4, "twist": 4, "reversal": 4, "payoff": 4, "humiliation": 4, "spectacle": 4,
    "震惊": 4, "揭露": 4, "反转": 4,
    "climax": 5, "cliffhanger": 5, "高潮": 5, "爆发": 5,
}
_TWIST_EMOTIONS = ("twist", "reversal", "reveal", "反转", "揭露")
_END_HOOK_EMOTIONS = ("cliffhanger", "twist", "reversal", "reveal", "suspense", "悬念", "反转")
_STRONG_OPEN_EMOTIONS = ("shock", "tension", "conflict", "confrontation", "anger", "climax", "twist", "threat", "fear", "humiliation")
_REACTION_EMOTIONS = ("shock", "fear", "regret", "stunned", "awe", "panic", "震惊", "恐惧")
# 施压/铺垫段里的「跪下」「求我」是压而不是爽，不计为打脸兑现
_PRESSURE_EMOTIONS = ("setup", "calm", "neutral", "conflict", "tension", "threat", "confrontation", "suspense", "紧张", "对峙", "铺垫")

_CONFLICT_CN = (
    "摔", "砸", "扇", "耳光", "推开", "逼", "跪", "掐", "撕", "吼", "刀", "剑", "血", "踹", "揪住", "抢", "退婚",
    "滚", "休书", "杀", "斩", "围住", "拦住", "对峙", "逼宫", "当众", "羞辱", "拍桌",
)
_CONFLICT_EN = (
    "smash", "crash", "slam", "shatter", "slap", "shove", "grab", "throw", "hurl", "sweep", "splash", "kneel",
    "choke", "stab", "sword", "blade", "blood", "punch", "kick", "rip", "tear", "corner", "threaten", "pin",
)
_QUESTION_CN = ("？", "?", "谁", "为什么", "怎么回事", "凭什么", "到底")
_RESULT_PREVIEW_CN = ("三天后", "最后", "结局", "后悔", "我回来了", "重生", "前世", "上一世", "死", "跪着求", "等着瞧")
_COUNTER_INTUITIVE_CN = ("竟然", "居然", "反而", "明明", "没想到", "偏偏", "不是", "根本")
_TWIST_CN = ("竟然", "原来", "居然", "没想到", "真相", "其实是", "根本不是", "反转", "竟是", "是你", "身份", "假的")
_END_HOOK_CN = (
    "到底", "究竟", "是谁", "等着", "下一个", "门外", "突然", "来了", "还没完", "才刚开始", "你以为", "不对",
    "等等", "明天", "今晚", "三日后",
)
_FACE_SLAP_CN = ("打脸", "跪下", "跪着", "道歉", "认错", "闭嘴", "后悔", "求我", "不可能", "怎么可能", "你也配", "滚出去", "有眼无珠")
_FACE_SLAP_EN = ("kneel", "slap", "apolog", "humiliat", "bow down", "grovel")
_IDENTITY_CN = ("身份", "竟是", "原来是你", "真正的", "隐藏", "你到底是谁", "真身", "化形", "才是真")
# 尊称/头衔常作角色名出现，只有和揭示语气同句时才算身份反转
_IDENTITY_TITLES = ("少主", "宗主", "帝君", "王爷", "世子", "首富", "掌门", "继承人", "太子", "公主")
_IDENTITY_MARKERS = ("竟", "原来", "才是", "就是", "居然", "没想到")
_IDENTITY_EN = ("identity", "heir", "true form", "unmask", "disguise")
_TRUTH_CN = ("真相", "证据", "录音", "账本", "监控", "原来", "揭穿", "露馅", "是你干的", "罪证", "供词")
_TRUTH_EN = ("evidence", "proof", "recording", "exposes", "confession")
_WARMTH_CN = ("别怕", "我在", "谢谢你", "回家", "抱住", "护着", "有我在", "不哭", "娘", "相依")
_WARMTH_EN = ("hug", "embrace", "tears of relief", "comfort", "holds her hand", "holds his hand")
_SPECTACLE_CN = (
    "金光", "雷劫", "剑气", "法阵", "符箓", "灵力", "真龙", "凤凰", "异象", "天降", "法相", "结界", "妖气", "神兽",
    "御剑", "天雷", "阵法", "异能", "觉醒",
)
_SPECTACLE_EN = ("lightning bolt", "dragon", "glowing rune", "golden aura", "spirit aura", "sigil", "spell", "phoenix", "portal", "celestial", "sword qi")
_REACTION_LAYERS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "mock": (("嘲讽", "冷笑", "嗤笑", "就凭你", "废物", "可笑", "笑话", "哄笑"), ("sneer", "mock", "laugh", "scoff", "smirk")),
    "shock": (("震惊", "愣住", "呆住", "不可能", "怎么可能", "倒吸", "脸色", "僵"), ("gasp", "freeze", "stunned", "jaw drop", "frozen")),
    "fear_regret": (("后悔", "求", "腿软", "跪", "不敢", "害怕", "发抖", "冷汗"), ("fear", "regret", "tremble", "kneel", "sweat", "panic")),
    "worship": (("崇拜", "拜见", "恭迎", "鼓掌", "叫好", "大人", "服了", "行礼"), ("bow", "cheer", "applaud", "awe", "salute")),
}
_POISON_GRUDGE_CN = ("算了", "我忍", "忍一忍", "不跟你计较", "放过你", "原谅你", "是我的错", "我认了", "退一步", "息事宁人", "就这样吧")
# 专业术语/行业黑话（播报式堆叠会让观众出戏；玄幻境界名同理）
_JARGON_TERMS = (
    "背锅函", "对赌", "研发权", "市值", "董事会", "做空", "放空", "开盘", "敲钟", "热搜", "水军", "结算卡", "回执",
    "越权", "流水", "专线", "致敏", "配方", "全检", "港股", "股价", "期权", "融资", "估值", "并购", "尽调", "财报",
    "审计", "资金链", "杠杆", "爆仓", "清盘", "质押", "股权", "协议", "条款", "合规", "风控", "公关", "KPI", "ROI",
    "算法", "服务器", "数据库", "舆情", "违约金", "保证金", "账户", "转账", "授权书", "委托书", "公证", "律师函",
    "留样", "盲买", "批文", "标书", "招标", "中标", "控股", "增持", "减持", "停牌", "涨停", "跌停", "做市",
    "筑基", "金丹", "元婴", "化神", "灵根", "丹田", "经脉", "渡劫", "大乘",
)
_NUM_STAKE_RE = re.compile(
    r"(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百千]{2,}|[一二两三四五六七八九十百千](?=[万亿]))"
    r"(?:万|亿|%|％|号|倍|分钟|分|点|秒|个点)"
)
_SENT_SPLIT_RE = re.compile(r"[。！？!?；;…\n]+")
# 题材一类审核风险：主要剧情涉及政治/军事/外交/国家安全/民族/宗教/司法/公安需报国家局审核
_COMPLIANCE_RISK_WORDS: dict[str, tuple[str, ...]] = {
    "政治": ("政府", "市长", "省长", "书记", "政变", "选举", "国家领导", "国务院", "政权", "人大", "政协"),
    "军事": ("解放军", "部队", "军区", "战区", "国防", "导弹", "军方", "特种兵", "军委"),
    "外交": ("外交部", "大使馆", "领事馆", "外交官", "建交", "断交"),
    "国家安全": ("国安", "国家安全", "间谍", "情报局", "特工", "策反", "泄密"),
    "民族": ("民族矛盾", "少数民族", "民族分裂", "种族"),
    "宗教": ("伊斯兰", "基督教", "天主教", "佛教协会", "藏传", "清真寺", "喇嘛", "教会"),
    "司法": ("法院", "检察院", "法官", "检察官", "庭审", "判决书", "审判长"),
    "公安": ("公安", "警察", "刑警", "派出所", "警局", "警官", "民警", "特警"),
}
_REAL_FIGURE_WORDS = (
    "秦始皇", "嬴政", "汉武帝", "刘彻", "李世民", "武则天", "赵匡胤", "朱元璋", "朱棣", "康熙", "雍正", "乾隆", "慈禧",
    "诸葛亮", "曹操", "刘备", "孙权", "岳飞", "包拯", "和珅", "纪晓岚", "毛泽东", "孙中山", "蒋介石",
)
_CLASSIC_NOVEL_WORDS = ("西游记", "红楼梦", "水浒", "三国演义", "孙悟空", "猪八戒", "唐僧", "林黛玉", "贾宝玉", "宋江", "武松", "潘金莲")
_GENRE_HINTS: dict[str, tuple[str, ...]] = {
    "xuanhuan": ("修仙", "宗门", "灵力", "筑基", "金丹", "元婴", "渡劫", "仙尊", "魔尊", "灵根", "秘境", "法宝"),
    "zhiguai": ("妖", "鬼", "狐仙", "志怪", "画皮", "阴差", "城隍", "山精", "精怪", "符咒", "道长"),
    "yineng": ("异能", "觉醒", "超能", "能力者", "读心", "预知", "时间回溯", "系统"),
    "history_intrigue": ("王爷", "世子", "侯府", "嫡女", "庶女", "皇子", "太子", "宰相", "后宫", "王府", "将军府", "家主", "江湖"),
    "urban_corporate": ("董事会", "总裁", "公司", "热搜", "股价", "项目", "合同", "公关", "总监"),
}


def _kw_hits(text: str, cn_words: tuple[str, ...], en_words: tuple[str, ...] = ()) -> list[str]:
    """中文按子串、英文按词首边界命中（避免 rainfall 命中 fall 这类误报）。"""
    low = (text or "").lower()
    hits = [w for w in cn_words if w and w in text]
    for w in en_words:
        if re.search(r"\b" + re.escape(w), low):
            hits.append(w)
    return hits


def _shot_spoken(s: dict[str, Any]) -> str:
    """取镜头出场台词（去角色名前缀），兼容整场戏 beats 写法。"""
    line = str(s.get("dialogue") or s.get("line") or "").strip()
    if not line and isinstance(s.get("beats"), list):
        line = " ".join(str(b.get("line") or "").strip() for b in s["beats"] if isinstance(b, dict) and b.get("line"))
    return split_dialogue_speaker(line, s.get("cast"))[1] if line else ""


def _shot_visual(s: dict[str, Any]) -> str:
    parts = [str(s.get(k) or "") for k in ("prompt", "action", "acting", "tone", "reaction")]
    if isinstance(s.get("beats"), list):
        parts += [str(b.get("action") or "") for b in s["beats"] if isinstance(b, dict)]
    return " ".join(p for p in parts if p).strip()


def split_spoken_sentences(text: str) -> list[str]:
    """按句末标点切出单句（逗号不断句），只保留有字的句子。"""
    return [x.strip(" ，,、") for x in _SENT_SPLIT_RE.split(text or "") if _SPEECH_CN_CHAR_RE.search(x)]


def count_jargon_terms(text: str) -> tuple[int, list[str]]:
    """一句台词里的专业名词 + 数字筹码个数（≥3 视为术语堆叠的播报腔）。"""
    terms = [w for w in _JARGON_TERMS if w in (text or "")]
    nums = _NUM_STAKE_RE.findall(text or "")
    return len(set(terms)) + len(nums), terms + nums


def classify_payoff(s: dict[str, Any]) -> str:
    """按显式 payoff_type 或台词/画面关键词把镜头归入五类爽点之一，未命中返回空串。"""
    explicit = str(s.get("payoff_type") or "").strip().lower()
    if explicit:
        return _PAYOFF_ALIASES.get(explicit, "")
    spoken = _shot_spoken(s)
    visual = _shot_visual(s)
    blob = f"{spoken} {visual}"
    emo = str(s.get("emotion") or "").strip().lower()
    if _kw_hits(blob, _IDENTITY_CN, _IDENTITY_EN) or (
        _kw_hits(spoken, _IDENTITY_TITLES) and _kw_hits(spoken, _IDENTITY_MARKERS)
    ):
        return "identity_reversal"
    if emo not in _PRESSURE_EMOTIONS and _kw_hits(blob, _FACE_SLAP_CN, _FACE_SLAP_EN):
        return "face_slap"
    if emo in ("reveal", "揭露") or _kw_hits(blob, _TRUTH_CN, _TRUTH_EN):
        return "truth_reveal"
    if emo in ("spectacle", "vfx") or _kw_hits(blob, _SPECTACLE_CN, _SPECTACLE_EN):
        return "spectacle"
    if emo in ("heal", "warm", "温情") or _kw_hits(blob, _WARMTH_CN, _WARMTH_EN):
        return "warmth"
    if emo in ("twist", "reversal", "反转"):
        return "identity_reversal"
    return ""


def shot_intensity(s: dict[str, Any]) -> int:
    """单镜情绪强度 1-5：优先情绪标签，空标签按冲突/反转关键词与台词推断（感叹号不加分，防伪激动）。"""
    emo = str(s.get("emotion") or "").strip().lower()
    if emo in _EMOTION_INTENSITY:
        return _EMOTION_INTENSITY[emo]
    spoken = _shot_spoken(s)
    blob = f"{spoken} {_shot_visual(s)}"
    if _kw_hits(blob, _TWIST_CN):
        return 4
    if _kw_hits(blob, _CONFLICT_CN, _CONFLICT_EN):
        return 3
    return 2 if spoken else 1


def _spoken_prefix(line: str, seconds: float) -> str:
    """按审稿语速估计一段时间能说出的字数，不把刚切入的长镜整句算到开场。"""
    limit = max(0, int(seconds * 4.5))
    for n, match in enumerate(_CJK_OR_WORD_RE.finditer(line)):
        if n >= limit:
            return line[:match.start()].strip()
    return line


def _has_dialogue_content(text: str) -> bool:
    body = text.strip(" ，。！!？?")
    return body not in ("", "喂", "你好", "您好") and not re.fullmatch(r".{0,2}(?:先生|小姐|老师|总|主任)", body)


def audit_viral_hooks(shots: list[dict[str, Any]], story_text: str = "") -> dict[str, Any]:
    """爆款情绪与题材合规确定性审计：返回 viral 分（0-100）、带扣分的发现列表与可视化指标。"""
    shots = [s for s in (shots or []) if isinstance(s, dict)]
    items: list[dict[str, Any]] = []
    score = 92

    def _hit(sev: str, title: str, detail: str, suggestion: str, deduct: int, shot_idx: int | None = None) -> None:
        nonlocal score
        score -= deduct
        items.append({"severity": sev, "title": title, "detail": detail, "suggestion": suggestion, "shot_idx": shot_idx})

    if not shots:
        return {"score": 30, "findings": items, "metrics": {"applicable": False}}

    timeline: list[tuple[int, float, float, dict[str, Any]]] = []
    t = 0.0
    for i, s in enumerate(shots, 1):
        idx = int(s.get("sort_order") or s.get("idx") or i)
        dur = max(0.1, float(s.get("duration") or cine.infer_duration_sec(s)))
        timeline.append((idx, t, dur, s))
        t += dur
    total = t

    speech = []
    for idx, st, dur, shot in timeline:
        line = _shot_spoken(shot)
        if line:
            start = st + min(dur, max(0.0, float(shot.get("speech_start") or 0)))
            speech.append({"shot_idx": idx, "start_sec": round(start, 3),
                           "end_sec": round(st + dur, 3), "text": line})
    spoken_lines = [(s["shot_idx"], s["start_sec"], s["text"]) for s in speech]
    candidates = opening_candidates(speech, total)
    all_text = story_text + " " + " ".join(f"{_shot_spoken(s)} {_shot_visual(s)}" for s in shots)

    # --- 6.1 开场钩子：前 3 秒信息点、人物冲突、钩子四型；6 秒内亮出诉求 ---
    open_shots = [x for x in timeline if x[1] < 3.0]
    open_cast: set[str] = set()
    open_sents = 0
    open_blob = ""
    open_emos = []
    prefixes = []
    for _idx, _st, _d, s in open_shots:
        available = min(3.0 - _st, _d)
        if available >= 0.5 and not s.get("no_face"):
            open_cast.update(str(c).strip() for c in (s.get("cast") or s.get("refs") or []) if str(c).strip())
        sp = _spoken_prefix(_shot_spoken(s), available - max(0.0, float(s.get("speech_start") or 0)))
        if sp:
            prefixes.append(sp)
        open_sents += len(split_spoken_sentences(sp))
        open_blob += f" {sp}"
        if available >= 0.5:
            open_blob += f" {_shot_visual(s)}"
            open_emos.append(str(s.get("emotion") or "").strip().lower())
    open_spoken = " ".join(prefixes)
    conflict_open = bool(_kw_hits(open_blob, _CONFLICT_CN, _CONFLICT_EN))
    hook_types = []
    if conflict_open or any(e in _STRONG_OPEN_EMOTIONS for e in open_emos):
        hook_types.append("冲突前置")
    if _kw_hits(open_spoken, _QUESTION_CN):
        hook_types.append("悬念提问")
    if _kw_hits(open_spoken, _RESULT_PREVIEW_CN):
        hook_types.append("强结果预告")
    if _kw_hits(open_spoken, _COUNTER_INTUITIVE_CN):
        hook_types.append("反常识")
    for _i, _s, _d, s in open_shots:
        if min(3.0 - _s, _d) < 0.5:
            continue
        ht = str(s.get("hook_type") or "").strip()
        if ht and ht not in hook_types:
            hook_types.append(ht)
    info_points = (
        min(2, len(open_cast)) + min(2, open_sents) + int(conflict_open)
        + int(any(e in _STRONG_OPEN_EMOTIONS for e in open_emos))
        + int(bool(_NUM_STAKE_RE.search(open_spoken) or _kw_hits(open_spoken, _QUESTION_CN)))
    )
    # 区分情绪标签、无脸道具动作与真正能交代人物困境的对白。
    visual_hook = any(s.get("hook_type") or s.get("payoff_type") for _, st, d, s in open_shots
                      if min(3.0 - st, d) >= 0.5)
    spoken_hook = bool(_kw_hits(open_spoken, _CONFLICT_CN + _QUESTION_CN + _COUNTER_INTUITIVE_CN + _RESULT_PREVIEW_CN)
                       or _NUM_STAKE_RE.search(open_spoken))
    prop_first = not (shots[0].get("cast") or shots[0].get("refs")) or shots[0].get("no_face")
    weak_opening = not visual_hook and not spoken_hook and (
        (not open_cast and not open_spoken) or (prop_first and not _shot_spoken(shots[0]) and len(open_spoken) < 4)
    )
    if weak_opening:
        suggestion = "先展示人物的抉择或异常后果，再交代道具的来历。若靠无声动作讲故事，请在剧情版核对能否看懂。"
        if candidates:
            suggestion += f" 可对照试剪第 {candidates[0]['shot_idx']} 镜的「{candidates[0]['text']}」。"
        _hit(
            "warn", "开场 3 秒钩子偏弱，需核对人物困境",
            "按分镜和估计语速，开场主要是环境或道具，尚无清晰的对白线索。", suggestion,
            12, shot_idx=open_shots[0][0] if open_shots else 1,
        )
    if info_points <= 1:
        _hit("warn", f"前 3 秒新信息点不足（约 {info_points} 个，标准 ≥3）",
             "开场缺少人物、筹码、冲突动作等新信息，观众无法在 3 秒内建立期待。",
             "在前 3 秒同时给出：谁（人物）+ 要什么/失去什么（筹码）+ 冲突动作或反常画面。", 10, shot_idx=1)
    elif info_points == 2:
        _hit("info", f"前 3 秒新信息点偏少（约 {info_points} 个，标准 ≥3）",
             "开场信息密度刚过线，可再叠一个人物或筹码信息。",
             "补一句点明筹码的短台词，或让对手在画面中出现并施压。", 5, shot_idx=1)
    if not hook_types:
        _hit("warn", "开场未命中钩子四型",
             "前 3 秒既无冲突前置，也无悬念提问、强结果预告或反常识画面。",
             "任选一型落到首镜：冲突前置（当众羞辱/摔物）、悬念提问（“你到底是谁？”）、强结果预告、反常识奇观。", 8, shot_idx=1)
    goal_line_at = next((st for _idx, st, sp in spoken_lines if _has_dialogue_content(sp)), None)
    if not any(_has_dialogue_content(_spoken_prefix(sp, 6 - st)) for _idx, st, sp in spoken_lines if st < 6):
        _hit("warn", "6 秒内请核对主角诉求是否清楚",
             "前六秒未识别到称呼和寒暄之外的对白，请复核主角的动作是否表达了明确意图。",
             "在 6 秒内用一句短台词或明确动作亮出主角目标/困境（如“今天不交出这块玉，你别想出这个门”）。", 8, shot_idx=1)

    # --- 6.2 每 15 秒切片情绪强度曲线与平段 ---
    n_slices = max(1, int((total + 14.999) // 15))
    if n_slices > 1 and total - (n_slices - 1) * 15 < 5.0:
        n_slices -= 1  # 末尾不足 5 秒的碎片并入上一片
    curve: list[int] = []
    for k in range(n_slices):
        a = k * 15.0
        b = total if k == n_slices - 1 else (k + 1) * 15.0
        weighted = 0.0
        cover = 0.0
        peak = 1
        for _idx, st, dur, s in timeline:
            ov = min(b, st + dur) - max(a, st)
            if ov <= 0:
                continue
            lv = shot_intensity(s)
            weighted += lv * ov
            cover += ov
            peak = max(peak, lv)
        mean = weighted / cover if cover else 1.0
        curve.append(max(1, min(5, int(0.5 * mean + 0.5 * peak + 0.5))))
    flat_pairs = sum(1 for k in range(1, len(curve)) if curve[k] == curve[k - 1])
    if len(curve) >= 4 and flat_pairs >= 3:
        _hit("warn", f"情绪曲线平段过多（相邻 15 秒切片持平 {flat_pairs} 次）",
             f"15 秒切片情绪强度为 {curve}，请结合试映流失时点检查平段。",
             "按“压→反压→爽→钩子”重排：每 15 秒至少升或降一档，平段插入对手反扑、信息反转或围观者反应。", 10)

    # --- 6.3 首个反转时间点 ---
    first_twist: float | None = None
    for idx, st, _d, s in timeline:
        emo = str(s.get("emotion") or "").strip().lower()
        if emo in _TWIST_EMOTIONS or _kw_hits(_shot_spoken(s), _TWIST_CN) or classify_payoff(s) in ("identity_reversal", "truth_reveal"):
            first_twist = st
            break
    if total >= 30.0:
        if first_twist is None:
            _hit("warn", "全集没有可识别的反转", "未找到 twist/reveal 情绪标注或“原来/竟然/真相”类反转台词。",
                 "在 30 秒内安排一个小反转（信息差翻面、证据亮出、对手底牌被看穿），并把该镜 emotion 标为 twist/reveal。", 14)
        elif first_twist > 30.0:
            _hit("warn", f"首个反转出现在 {first_twist:.0f}s，晚于 30 秒",
                 "本次按 30 秒试拍窗口提示，请复核此前有没有能推动局势变化的动作或线索。",
                 "把第一次局势翻面提前到 30 秒内：让主角更早亮出一条反制线索或让对手说漏一句。", 8)

    # --- 6.4 结尾 5 秒钩子 ---
    end_shots = [x for x in timeline if x[1] + x[2] > total - 5.0]
    end_emos = {str(s.get("emotion") or "").strip().lower() for _i, _s, _d, s in end_shots}
    end_spoken = " ".join(_shot_spoken(s) for _i, _s, _d, s in end_shots)
    end_marked = any(s.get("cliffhanger") or s.get("outro") or s.get("hook_type") for _i, _s, _d, s in end_shots)
    strong_end = bool(end_emos & set(_END_HOOK_EMOTIONS)) or bool(_kw_hits(end_spoken, _END_HOOK_CN + ("？", "?"))) or end_marked
    last_idx = timeline[-1][0]
    if not strong_end:
        if end_emos & {"climax", "高潮"}:
            _hit("info", "结尾 5 秒是宣言型收口，缺未解悬念",
                 "末镜以高潮宣言结束，但没有把主线悬念再抛出去，追更动力偏弱。",
                 "宣言后补一个 1-2 秒的悬念拍：新威胁登场、底牌只亮一半或一句未答的追问，并绑定主线。", 4, shot_idx=last_idx)
        else:
            _hit("warn", "结尾 5 秒没有追更钩子",
                 "最后 5 秒既没有悬念/反转情绪，也没有未解追问，观众没有理由点下一集。",
                 "末镜加入绑定主线的钩子：反派后手、身份即将曝光、倒计时将至等，emotion 标为 cliffhanger。", 10, shot_idx=last_idx)

    # --- 6.5 五类爽点密度 + 围观者反应链 + 伪爽点 ---
    payoff_beats: list[dict[str, Any]] = []
    for k, (idx, st, _d, s) in enumerate(timeline):
        ptype = classify_payoff(s)
        emo = str(s.get("emotion") or "").strip().lower()
        if not ptype and emo in ("climax", "payoff", "高潮") and k + 1 < len(timeline):
            nxt = timeline[k + 1][3]
            nxt_emo = str(nxt.get("emotion") or "").strip().lower()
            if nxt_emo in _REACTION_EMOTIONS or _kw_hits(_shot_visual(nxt) + _shot_spoken(nxt), *_REACTION_LAYERS["shock"]):
                ptype = "face_slap"
        if not ptype:
            continue
        if payoff_beats and payoff_beats[-1]["type"] == ptype and payoff_beats[-1]["end"] == k - 1:
            payoff_beats[-1]["end"] = k  # 相邻同类镜头属同一个爽点拍
            continue
        payoff_beats.append({"type": ptype, "label": VIRAL_PAYOFF_TYPES[ptype], "shot_idx": idx, "at": round(st, 1), "start": k, "end": k})
    minutes = max(total / 60.0, 0.25)
    per_min = len(payoff_beats) / minutes
    payoff_counts = {v: sum(1 for p in payoff_beats if p["type"] == k) for k, v in VIRAL_PAYOFF_TYPES.items()}
    if total >= 30.0:
        if per_min < 1.5:
            _hit("warn", f"爽点密度过低（{per_min:.1f} 个/分钟，标准 3-4）",
                 f"全集识别到 {len(payoff_beats)} 个情绪爆点：{payoff_counts}。",
                 "按五类爽点（逆袭打脸/身份反转/真相揭露/温情瞬间/视觉奇观）补足，每 15-20 秒落一个爆点。", 15)
        elif per_min < 3.0:
            _hit("warn", f"爽点密度偏低（{per_min:.1f} 个/分钟，标准 3-4）",
                 f"全集识别到 {len(payoff_beats)} 个情绪爆点：{payoff_counts}。",
                 "在平段补一个打脸或身份反转拍，并给围观者反应镜。", 10)
        if len({p["type"] for p in payoff_beats}) < 2:
            _hit("info", "爽点类型单一",
                 f"只出现 {sorted({p['label'] for p in payoff_beats}) or '无'}，观众情绪容易疲劳。",
                 "至少混搭两类爽点，例如真相揭露后紧跟逆袭打脸，或在高压后给一个温情瞬间。", 4)
    thin_chain: list[int] = []
    for p in payoff_beats:
        if p["type"] != "face_slap" or p["end"] >= len(timeline) - 1:
            continue
        before = " ".join(_shot_spoken(x[3]) + " " + _shot_visual(x[3]) for x in timeline[max(0, p["start"] - 3):p["start"]])
        after_shots = timeline[p["end"] + 1:p["end"] + 4]
        after = " ".join(_shot_spoken(x[3]) + " " + _shot_visual(x[3]) for x in after_shots)
        after_emos = {str(x[3].get("emotion") or "").strip().lower() for x in after_shots}
        layers = int(bool(_kw_hits(before, *_REACTION_LAYERS["mock"])))
        layers += int(bool(_kw_hits(after, *_REACTION_LAYERS["shock"])) or bool(after_emos & {"shock", "stunned", "震惊"}))
        layers += int(bool(_kw_hits(after, *_REACTION_LAYERS["fear_regret"])) or bool(after_emos & {"fear", "regret", "恐惧"}))
        layers += int(bool(_kw_hits(after, *_REACTION_LAYERS["worship"])) or bool(after_emos & {"awe"}))
        if layers < 2:
            thin_chain.append(p["shot_idx"])
    if thin_chain:
        _hit("info", "打脸缺少围观者反应链",
             f"镜 {thin_chain} 的打脸爽点只有单层反应，围观者“嘲讽→震惊→恐惧/懊悔→崇拜”四层链不完整。",
             "打脸前让围观者先嘲讽，打脸后依次给震惊、懊悔/恐惧、服气/崇拜的反应镜（可无台词，1-2 秒）。", 4, shot_idx=thin_chain[0])
    fake_payoffs = [
        idx for k, (idx, _st, _d, s) in enumerate(timeline)
        if str(s.get("emotion") or "").strip().lower() in ("climax", "高潮") and k < len(timeline) - 1
        and not any(p["start"] <= k <= p["end"] for p in payoff_beats)
    ]
    if fake_payoffs:
        _hit("info", "疑似伪爽点：标了高潮却没有兑现",
             f"镜 {fake_payoffs} 标注 climax，但既无打脸/反转/揭露内容，也无对手反应镜。",
             "高潮镜必须让对手付出可见代价（认错、失势、底牌被夺），并紧跟反应镜。", 4, shot_idx=fake_payoffs[0])

    # --- 6.6 毒点：隔夜仇 ---
    poison_hits = 0
    for idx, st, _d, s in timeline:
        hits = _kw_hits(_shot_spoken(s), _POISON_GRUDGE_CN)
        if not hits:
            continue
        late = total > 0 and st >= total * 0.7
        if late and poison_hits < 2:
            poison_hits += 1
            _hit("warn", f"镜 #{idx} 隔夜仇毒点风险（「{hits[0]}」）",
                 "结尾段主角无故忍让或轻易放过反派，观众憋屈感无法释放，是短剧头号弃剧点。",
                 "改为当场反压：主角立即亮出底牌让反派付出代价；若剧情需要隐忍，必须在本集内给出反击信号。", 8, shot_idx=idx)
        elif not late:
            _hit("info", f"镜 #{idx} 出现忍让台词（「{hits[0]}」）",
                 "前段的忍让可作为“压”，但必须在后续 15-30 秒内接上“反压”，否则会变成隔夜仇。",
                 "检查本镜之后是否有主角反击与反派受挫的镜头。", 2, shot_idx=idx)

    # --- 6.7 台词：感叹号滥用、单句过长、术语堆叠、对白占比 ---
    n_lines = len(spoken_lines)
    excl_lines = [idx for idx, _st, sp in spoken_lines if ("！" in sp or "!" in sp)]
    n_sent = sum(len(split_spoken_sentences(sp)) for _i, _s, sp in spoken_lines)
    n_excl = sum(sp.count("！") + sp.count("!") for _i, _s, sp in spoken_lines)
    excl_ratio = len(excl_lines) / n_lines if n_lines else 0.0
    if n_lines >= 4 and excl_ratio >= 0.5:
        heavy = excl_ratio >= 0.75
        _hit("warn", f"感叹号滥用（{len(excl_lines)}/{n_lines} 句台词带感叹号）",
             f"全集 {n_sent} 个单句里有 {n_excl} 个感叹号，人人都在喊等于没人在喊，情绪没有落差。",
             "只给真正的爆点句留感叹号（全集 ≤30%），其余改成冷句、反问或半截话，用压低的语气制造威胁感。",
             12 if heavy else 8, shot_idx=excl_lines[0])
    long_sents: list[tuple[int, int]] = []
    for idx, _st, sp in spoken_lines:
        for sent in split_spoken_sentences(sp):
            n = len(_SPEECH_CN_CHAR_RE.findall(sent))
            if n > 16:
                long_sents.append((idx, n))
    if n_sent and long_sents:
        ratio = len(long_sents) / n_sent
        if ratio >= 0.3 or any(n > 24 for _i, n in long_sents):
            _hit("warn", f"单句过长（{len(long_sents)} 句超过 16 字）",
                 f"超长单句集中在镜 {sorted({i for i, _n in long_sents})[:8]}，短剧台词要短、狠、可传播。",
                 "把长句拆成“短判断 + 短追问”，每句 ≤16 字，信息交给动作和道具。", 6, shot_idx=long_sents[0][0])
        else:
            _hit("info", f"有 {len(long_sents)} 句台词超过 16 字", "个别单句偏长，念出来会拖。",
                 "能删的修饰语删掉，保留动词和筹码。", 2, shot_idx=long_sents[0][0])
    stacked: list[tuple[int, list[str]]] = []
    for idx, _st, sp in spoken_lines:
        cnt, terms = count_jargon_terms(sp)
        if cnt >= 3:
            stacked.append((idx, terms))
    if n_lines and stacked:
        ratio = len(stacked) / n_lines
        if len(stacked) >= 3 or ratio >= 0.25:
            sample = "、".join(stacked[0][1][:4])
            _hit("warn", f"术语/数字堆叠的播报腔（{len(stacked)}/{n_lines} 句）",
                 f"多句台词一口气塞入 3 个以上专业名词或金额数字（如镜 #{stacked[0][0]}：{sample}），像叙述者在报信息而不是角色在对戏。",
                 "每句最多保留 1 个术语或 1 个数字筹码，其余换成角色的欲望与立场（“你签，还是我替你签？”），信息交给道具特写。",
                 14 if ratio >= 0.5 else 10, shot_idx=stacked[0][0])
        else:
            _hit("info", f"镜 #{stacked[0][0]} 术语偏密", f"该句含 {', '.join(stacked[0][1][:5])}。",
                 "拆掉一半术语，保留观众一听就懂的那个。", 3, shot_idx=stacked[0][0])
    dialogue_ratio = n_lines / len(shots)
    if len(shots) >= 3 and dialogue_ratio < 0.4:
        _hit("warn", f"对白占比过低（{dialogue_ratio:.0%}）",
             "平台只收对话型剧本，无对白镜过多会被判为 MV/空镜拼接，人物关系也立不起来。",
             "把关键转折改成两人对戏，空镜压缩到 1-2 秒作为节奏点。", 10)

    # --- 6.8 题材分类与合规风险 ---
    genre_scores = {g: len(_kw_hits(all_text, kws)) for g, kws in _GENRE_HINTS.items()}
    genre_guess = max(genre_scores, key=lambda g: genre_scores[g]) if any(genre_scores.values()) else "unknown"
    compliance: dict[str, list[str]] = {}
    for cat, words in _COMPLIANCE_RISK_WORDS.items():
        hits = _kw_hits(all_text, words)
        if hits:
            compliance[cat] = sorted(set(hits))
    comp_deduct = 0
    for cat, hits in compliance.items():
        shot_hits = sum(1 for s in shots if _kw_hits(f"{_shot_spoken(s)} {_shot_visual(s)}", _COMPLIANCE_RISK_WORDS[cat]))
        in_story = bool(_kw_hits(story_text, _COMPLIANCE_RISK_WORDS[cat]))
        if shot_hits >= 2 or in_story:
            d = 10 if comp_deduct < 20 else 0
            comp_deduct += d
            _hit("warn", f"题材合规风险：主线涉及「{cat}」（{'、'.join(hits[:4])}）",
                 f"主要剧情涉及{cat}的 AI 剧属一类，需报国家广电总局审核，周期长、驳回率高。",
                 "把主线冲突改落在家族/商战/江湖/宗门/智斗，相关机构只作背景，不出现具体职务与执法过程。", d)
        else:
            _hit("info", f"题材合规提示：出现「{cat}」相关词（{'、'.join(hits[:3])}）",
                 f"零星提及{cat}一般不影响分类，但不要让它成为推动主线的关键力量。",
                 "保持为背景信息，避免出现具体机构名称与执法/审判过程。", 3)
    figures = sorted(set(_kw_hits(all_text, _REAL_FIGURE_WORDS)))
    if figures:
        _hit("warn", f"仿冒真实历史/公众人物风险（{'、'.join(figures[:4])}）",
             "AI 短剧不宜直接演绎或戏说真实历史人物与公众人物。", "改为架空王朝与虚构人物名，保留权谋结构。", 8)
    classics = sorted(set(_kw_hits(all_text, _CLASSIC_NOVEL_WORDS)))
    if classics:
        _hit("warn", f"魔改名著风险（{'、'.join(classics[:4])}）",
             "直接使用四大名著人物/情节进行颠覆性改编易被下架。", "改为原创世界观与原创角色，只借鉴母题。", 8)

    score = max(0, min(100, int(score)))
    metrics = {
        "applicable": True,
        "total_duration_sec": round(total, 1),
        "opening_basis": "script_estimate",
        "opening_text": open_spoken,
        "opening_candidates": candidates,
        "weak_opening": weak_opening,
        "open_info_points": info_points,
        "hook_types": hook_types,
        "goal_line_at_sec": round(goal_line_at, 1) if goal_line_at is not None else None,
        "intensity_curve": curve,
        "flat_pairs": flat_pairs,
        "first_twist_sec": round(first_twist, 1) if first_twist is not None else None,
        "end_hook": bool(strong_end),
        "payoff_beats": [{k: v for k, v in p.items() if k not in ("start", "end")} for p in payoff_beats],
        "payoff_counts": payoff_counts,
        "payoffs_per_min": round(per_min, 2),
        "exclaim_line_ratio": round(excl_ratio, 2),
        "long_sentence_count": len(long_sents),
        "jargon_stacked_lines": len(stacked),
        "dialogue_ratio": round(dialogue_ratio, 2),
        "genre_guess": genre_guess,
        "compliance_risks": compliance,
    }
    return {"score": score, "findings": items, "metrics": metrics}


_SCORE_WEIGHTS_V63 = {
    "narrative": 0.18, "dialogue": 0.16, "continuity": 0.16, "causality": 0.16, "cinematography": 0.12, "viral": 0.22,
}
_SCORE_WEIGHTS_LEGACY = {"narrative": 0.24, "dialogue": 0.22, "continuity": 0.20, "causality": 0.20, "cinematography": 0.14}
SCRIPT_REVIEW_CATEGORIES = ("narrative", "dialogue", "continuity", "causality", "cinematography", "viral")
VIRAL_LLM_RUBRIC = (
    "6. 爆款情绪（viral，对标头部 AI 短剧量化标准，逐条核对并给 0-100 分）：\n"
    "   a) 钩子四型（冲突前置/悬念提问/强结果预告/反常识）至少命中一型；前 3 秒≥3 个新信息点；6 秒内让观众知道主角要什么；\n"
    "   b) 每 15 秒切片给情绪强度打 1-5 分，相邻持平达 3 次判节奏不合格；30 秒内必须有一个小反转；结尾 5 秒必须有绑定主线悬念的钩子；\n"
    "   c) 五类爽点（逆袭打脸/身份反转/真相揭露/温情瞬间/视觉奇观）每分钟 3-4 个；反派要有阶段性胜利；节拍走「压→反压→爽→钩子」循环；"
    "打脸要有围观者「嘲讽→震惊→恐惧/懊悔→崇拜」反应链；\n"
    "   d) 毒点：隔夜仇（主角无故忍让、反派被轻易放过）、伪爽点（标了高潮却没让对手付出可见代价）；\n"
    "   e) 台词短、狠、可传播：单句≤16 字，感叹号只留给爆点句，一句最多 1 个术语或数字筹码；角色从自身欲望与立场对戏，而不是替叙述者报信息；至少 1 句可传播金句；\n"
    "   f) 题材合规：主要剧情涉及政治、军事、外交、国家安全、民族、宗教、司法、公安的属一类（需国家局审核），权谋主线宜落在家族/商战/江湖/智斗；"
    "不魔改名著、不仿冒真实公众人物/历史人物。这类问题 category 用 viral。\n"
)


def weighted_overall_score(scores: dict[str, Any]) -> int:
    """六维加权综合分（爆款情绪占 22%）；旧报告无 viral 维度时沿用五维权重。"""
    weights = _SCORE_WEIGHTS_V63 if "viral" in scores else _SCORE_WEIGHTS_LEGACY
    return round(sum(float(scores.get(k) or 0) * w for k, w in weights.items()))


def review_risks(report: dict[str, Any]) -> list[str]:
    """全流程共用的复核条件。单一低分、无对白、慢镜头以及仅未命中钩子关键词但开场不弱的剧本均不单独拦截。"""
    reasons = [str(f["title"]) for f in report.get("findings", []) if f.get("severity") == "error"]
    metrics = report.get("metrics") or {}
    viral = metrics.get("viral") or {}
    if viral.get("weak_opening") and metrics.get("spoken_shots", 0) >= 3:
        if viral.get("jargon_stacked_lines", 0) >= 2:
            reasons.append("开场困境不清且多句术语堆叠，请先把一条有代价的选择放到前面")
        if viral.get("flat_pairs", 0) >= 3 or viral.get("long_sentence_count", 0) >= 3:
            reasons.append("开场线索偏弱且中段平缓或长句集中，请试读对白并核对对手反应")
    return list(dict.fromkeys(reasons))


def audit_script_deterministic(
    episode: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    characters: list[dict[str, Any]] | None = None,
    scenes: list[dict[str, Any]] | None = None,
    props: list[dict[str, Any]] | None = None,
    continuity: dict[str, Any] | None = None,
    season_plan: dict[str, Any] | None = None,
    reused_clip_ids: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """纯离线 0-GPU 确定性剧情与分镜审定，输出 6 维得分（含 viral 爆款情绪）、结构化问题列表与可执行修改建议。"""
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

        # 复用既有视频时不再生成画面，仍须逐镜审查对白和剧情。
        if not prompt and s.get("id") not in reused_clip_ids:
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

    # ---------- 6. 爆款情绪与题材合规 ----------
    viral = audit_viral_hooks(shots, story_text)
    scores["viral"] = viral["score"]
    for it in viral["findings"]:
        _add(it["severity"], "viral", it["title"], it["detail"], it["suggestion"], shot_idx=it.get("shot_idx"))

    for k in scores:
        scores[k] = max(0, min(100, int(scores[k])))

    overall = weighted_overall_score(scores)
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
        f"综合评分 {overall}/100（爆款情绪 {scores['viral']}/100，阻断问题 {err_cnt} 项、优化建议 {warn_cnt} 项）。"
    )
    if verdict == "pass":
        summary += "剧本结构、语速与连戏基础达标，可审定通过并进入生图/开拍。"
    elif verdict == "needs_revision":
        summary += "建议先按提示优化钩子、情绪曲线、爽点、因果链或连戏细节，再定稿锁版开拍。"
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
            "viral": viral["metrics"],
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
        f"{s.get('shot_scale') or 'medium'}/{s.get('camera_angle') or 'eye_level'}, emotion={s.get('emotion') or '-'}, cast={s.get('cast') or []}): "
        f"画面={str(s.get('prompt') or s.get('action') or '')[:180]} | 台词={str(s.get('dialogue') or s.get('line') or '')[:100]}"
        for i, s in enumerate(shots or [], 1)
    ) or "(无分镜)"
    cont_txt = json.dumps(continuity or {}, ensure_ascii=False)[:600]
    season_txt = json.dumps(season_plan or {}, ensure_ascii=False)[:800]

    prompt = (
        "你是顶级爆款中文短剧（如《持械入宋》级别）的资深剧本总监与执行制片。请在开拍烧 GPU 算力前，对下面这集的剧本与分镜做严格审定。\n"
        "重点审查 6 件事：\n"
        "1. 叙事与爽点节奏：前 3 秒钩子够不够强？冲突推进有没有注水？结尾是否留住观众追更？\n"
        "2. 逻辑漏洞与人物 OOC：角色行为动机是否合理？是否与历史/军事/现实常识或前集设定冲突？\n"
        "3. 台词自然度与潜台词：是否顺口像真人说话？有没有尴尬说教/翻译腔？\n"
        "4. 分镜物理因果闭环：喊开火/动作触发后，有没有独立镜头把物理结果和对手反应演出来？\n"
        "5. AI 可拍性：单镜有没有塞太多人物或复杂并发动作导致 AI 必然崩坏？\n"
        f"{VIRAL_LLM_RUBRIC}\n"
        "严格返回紧凑 JSON（简体中文，不要 markdown 围栏）：\n"
        '{"scores": {"narrative": 85, "dialogue": 82, "continuity": 90, "causality": 78, "viral": 70}, '
        '"summary": "2-3 句犀利具体的审定总评", '
        '"viral_detail": {"hook_type": "冲突前置|悬念提问|强结果预告|反常识|无", "intensity_curve": [3, 4, 3, 5], '
        '"first_twist_sec": 18, "payoff_beats": [{"shot_idx": 6, "type": "逆袭打脸|身份反转|真相揭露|温情瞬间|视觉奇观"}], '
        '"poison_points": ["隔夜仇/伪爽点具体位置"], "golden_lines": ["可传播金句原文"], '
        '"compliance_class": "一类|二类|三类", "compliance_reason": "分类理由"}, '
        '"findings": [{"severity": "error|warn|info", "category": "narrative|dialogue|continuity|causality|cinematography|viral", '
        '"shot_idx": 5, "title": "简短问题标题", "detail": "具体问题说明", "suggestion": "可直接执行的改法"}]}\n\n'
        f"规则层已算出的爆款指标（供参考，可纠正）：{json.dumps(base['metrics'].get('viral') or {}, ensure_ascii=False)[:900]}\n"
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
    for k in ("narrative", "dialogue", "continuity", "causality", "viral"):
        if k in llm_scores and k in merged_scores:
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
        if cat not in SCRIPT_REVIEW_CATEGORIES:
            cat = "narrative"
        merged_findings.append(_make_finding(
            f"ai{llm_seq:02d}",
            str(item.get("severity") or "warn").strip().lower(),
            cat, title, detail,
            str(item.get("suggestion") or "按审定意见微调对应分镜或对白。").strip(),
            shot_idx=s_idx, source="llm",
        ))

    overall = weighted_overall_score(merged_scores)
    err_cnt = sum(1 for f in merged_findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in merged_findings if f["severity"] == "warn")
    verdict = "fail" if (err_cnt > 0 or overall < 65) else ("needs_revision" if (warn_cnt >= 3 or overall < 80) else "pass")
    llm_sum = str(llm_data.get("summary") or "").strip()
    summary = f"{llm_sum}（规则+AI综合评分 {overall}/100，阻断 {err_cnt} 项、建议 {warn_cnt} 项）" if llm_sum else base["summary"]
    viral_metrics = dict(base["metrics"].get("viral") or {})
    if isinstance(llm_data.get("viral_detail"), dict):
        viral_metrics["llm"] = llm_data["viral_detail"]

    out = dict(base)
    out.update({
        "method": "llm+rules",
        "overall_score": overall,
        "scores": merged_scores,
        "verdict": verdict,
        "summary": summary,
        "findings": merged_findings,
        "metrics": {**base["metrics"], "error_count": err_cnt, "warn_count": warn_cnt, "viral": viral_metrics},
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
            "所有原镜头保留原 shot_id（不随调整顺序改变），补插镜头的 shot_id 必须为空串。未要求修改时保留原时长和手工字幕，未指定的景别、机位仍留空。"
            "改写台词时让角色从自身欲望与立场对戏（不替叙述者报信息），单句≤16 字、一句最多 1 个术语或数字筹码、感叹号只留给爆点句；"
            "爆款情绪类意见按「压→反压→爽→钩子」补拍，打脸后补围观者反应镜，禁止隔夜仇。严格返回紧凑 JSON：\n"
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
                if cleaned.count("！") + cleaned.count("!") >= 2:
                    # 感叹号滥用：只保留句末爆点那一个，前面的改成逗号
                    tail_mark = cleaned[-1] if cleaned[-1] in "！!" else ""
                    body = cleaned[:-1] if tail_mark else cleaned
                    cleaned = body.replace("！", "，").replace("!", "，") + tail_mark
                if cleaned != line:
                    ns["dialogue"] = cleaned
                    ns["subtitle"] = synced_subtitle(line, ns.get("subtitle") or "", cleaned)
                    ns["tts_preview_path"] = ""
                    fixed_items.append(f"镜#{i}去书面腔/减感叹号")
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
