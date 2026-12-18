"""跨集连续性圣经路由（Continuity Bible State Machine）：
管理项目级的角色服装、随身道具、伤情/物理状态、时间/天气与未解伏笔，支持单集结束一键自动提炼并注入下一集拆镜与生成提示词。
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, HTTPException

from filmkit.serve.studio_schemas import ContinuityPatchReq

_TIME_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"深夜|午夜|半夜|夜里|夜晚|夜色|midnight|late night|nighttime|\bnight\b", re.I), "夜晚"),
    (re.compile(r"黄昏|傍晚|夕阳|日落|落日|dusk|sunset|twilight|golden hour", re.I), "黄昏"),
    (re.compile(r"清晨|黎明|拂晓|天亮|dawn|early morning|sunrise", re.I), "清晨"),
    (re.compile(r"午后|下午|afternoon", re.I), "午后"),
    (re.compile(r"白天|上午|正午|晴日|阳光|daylight|daytime|morning|midday", re.I), "白天"),
]

_WEATHER_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"雷雨|暴雨|倾盆大雨|thunderstorm|heavy rain|pouring rain", re.I), "暴雨"),
    (re.compile(r"下雨|雨夜|细雨|淋雨|雨水|raining|rainy|\brain\b", re.I), "雨"),
    (re.compile(r"大雪|飘雪|雪夜|雪地|snowing|snowy|\bsnow\b", re.I), "雪"),
    (re.compile(r"大雾|迷雾|晨雾|薄雾|foggy|misty|\bfog\b|\bmist\b", re.I), "雾"),
    (re.compile(r"大风|狂风|寒风|windy|gusty", re.I), "大风"),
    (re.compile(r"晴朗|晴天|艳阳|sunny|clear sky", re.I), "晴"),
]

_WARDROBE_ZH_RE = re.compile(
    r"(?:身穿|穿着|一身|身着|换上|披着|戴着)([^，,。；;！!\n]{2,26}(?:西装|风衣|大衣|长裙|礼服|衬衫|外套|夹克|卫衣|毛衣|旗袍|汉服|古装|战甲|铠甲|制服|白大褂|裙|衣|衫|服|袍|装))"
)
_WARDROBE_EN_RE = re.compile(
    r"(?:wearing|dressed in|in a|in an)\s+([a-z0-9\-\s]{3,42}?(?:suit|coat|jacket|dress|gown|shirt|hoodie|sweater|armor|robe|uniform|blazer|trench))",
    re.I,
)
_PROP_ZH_RE = re.compile(
    r"(?:手持|手里拿着|手中握着|紧握|举着|拿着|握着|拎着|递出|掏出|抱着|带着)([^，,。；;！!\n]{1,18})"
)
_PROP_EN_RE = re.compile(
    r"(?:holding|clutching|carrying|gripping|wielding)\s+(?:a |an |the )?([a-z0-9\-\s]{2,32})",
    re.I,
)
_INJURY_RE = re.compile(
    r"(右臂受伤|左臂受伤|额头流血|嘴角带血|缠着绷带|浑身淋湿|淋湿|眼眶泛红|泪痕|擦伤|淤青|伤口|骨折|绷带|bloodstained|bleeding|bruised|bandaged|soaked|tear-stained|wounded|scarred)",
    re.I,
)


def extract_episode_continuity_state(
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    characters: list[dict[str, Any]],
) -> dict[str, Any]:
    """从整集分镜、角色设定与结尾对白确定性地提炼跨集连续性状态（纯离线毫秒级可用）。"""
    wardrobe: dict[str, str] = {}
    props: dict[str, str] = {}
    injuries: dict[str, str] = {}
    time_of_day = ""
    weather = ""
    plot_threads: list[str] = []

    char_names = [str(c.get("name") or "").strip() for c in characters if str(c.get("name") or "").strip()]

    # 先从角色定妆描述提取默认服装基线
    for c in characters:
        cname = str(c.get("name") or "").strip()
        look = str(c.get("look") or "").strip()
        if not cname or not look:
            continue
        m_zh = _WARDROBE_ZH_RE.search(look)
        if m_zh:
            wardrobe[cname] = m_zh.group(1).strip()
            continue
        m_en = _WARDROBE_EN_RE.search(look)
        if m_en:
            wardrobe[cname] = m_en.group(1).strip()

    # 按分镜顺序扫描：越靠后的镜头状态越新，覆盖前面的旧状态
    for s in shots:
        prompt = str(s.get("prompt") or "")
        acting = str(s.get("acting") or "")
        dial = str(s.get("dialogue") or "")
        text_all = " ".join(x for x in (prompt, acting, dial) if x)
        cast = [str(x).strip() for x in (s.get("cast") or []) if str(x).strip()]
        if not cast:
            cast = [n for n in char_names if n in text_all]

        for pat, label in _TIME_RULES:
            if pat.search(text_all):
                time_of_day = label
                break
        for pat, label in _WEATHER_RULES:
            if pat.search(text_all):
                weather = label
                break

        owner = cast[0] if cast else (char_names[0] if char_names else "主角")
        m_w = _WARDROBE_ZH_RE.search(text_all) or _WARDROBE_EN_RE.search(text_all)
        if m_w:
            wardrobe[owner] = m_w.group(1).strip()

        m_p = _PROP_ZH_RE.search(text_all) or _PROP_EN_RE.search(text_all)
        if m_p:
            prop_txt = m_p.group(1).strip().rstrip(".,，。；;！")
            if prop_txt:
                props[owner] = prop_txt[:36]

        m_inj = _INJURY_RE.search(text_all)
        if m_inj:
            injuries[owner] = m_inj.group(1).strip()

    # 提炼本集结尾悬念 / 未完主线（优先结尾两镜有情绪张力或问句的对白）
    tail_shots = shots[-2:] if len(shots) >= 2 else shots
    ep_title = str(ep.get("title") or ep.get("slug") or "").strip()
    for s in tail_shots:
        line = str(s.get("subtitle") or s.get("dialogue") or "").strip()
        if not line:
            continue
        if len(line) > 48:
            line = line[:46] + "…"
        tag = f"[{ep_title}] {line}" if ep_title else line
        if tag not in plot_threads:
            plot_threads.append(tag)

    notes = f"已从《{ep_title}》共 {len(shots)} 镜自动归档结尾连续性状态" if ep_title else ""
    return {
        "wardrobe": wardrobe,
        "props": props,
        "injuries": injuries,
        "time_of_day": time_of_day,
        "weather": weather,
        "plot_threads": plot_threads,
        "notes": notes,
    }


def register_continuity_routes(router: APIRouter, studio: Any) -> None:
    """将项目跨集连续性圣经接口挂到 Studio API router。"""

    @router.get("/projects/{pid}/continuity")
    def get_project_continuity(pid: str):
        if not studio.get_project(pid):
            raise HTTPException(status_code=404, detail="项目不存在")
        return {
            "project_id": pid,
            "continuity": studio.get_project_continuity(pid),
            "prompt_summary": studio.format_continuity_prompt(pid),
        }

    @router.put("/projects/{pid}/continuity")
    def put_project_continuity(pid: str, body: ContinuityPatchReq):
        updated = studio.update_project_continuity(pid, body.model_dump())
        if updated is None:
            raise HTTPException(status_code=404, detail="项目不存在")
        return {
            "project_id": pid,
            "continuity": updated,
            "prompt_summary": studio.format_continuity_prompt(pid),
        }

    @router.post("/episodes/{eid}/extract-continuity")
    def extract_episode_continuity(eid: str):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        chars = studio.list_characters(proj["id"])
        extracted = extract_episode_continuity_state(ep, shots, chars)
        merged = studio.update_project_continuity(proj["id"], extracted, merge=True)
        return {
            "project_id": proj["id"],
            "episode_id": eid,
            "extracted": extracted,
            "continuity": merged,
            "prompt_summary": studio.format_continuity_prompt(proj["id"]),
        }
