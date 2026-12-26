"""跨集连续性圣经路由（Continuity Bible State Machine）：
管理项目级的角色服装、随身道具、伤情/物理状态、时间/天气与未解伏笔，支持单集结束一键自动提炼并注入下一集拆镜与生成提示词。
"""
from __future__ import annotations

import json
import os
import re
import urllib.request
from typing import Any, Callable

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


def _extract_continuity_via_llm(
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    characters: list[dict[str, Any]],
    settings: dict[str, Any] | None,
    *,
    llm_caller: Callable[[str, dict[str, Any]], str] | None = None,
) -> dict[str, Any] | None:
    """有 LLM Key 时优先通过语义结构化提炼本集结尾连续性（精准识别换装、道具转交、情绪与伏笔）；无 Key 或异常时安全返回 None 回落确定性规则。"""
    st = settings or {}
    from filmkit.serve import engines as _eng

    char_lines = [f"- {c.get('name', '')}: {c.get('look', '')}" for c in characters if c.get("name")]
    shot_lines = []
    for i, s in enumerate(shots, 1):
        shot_lines.append(
            f"Shot {i}: cast={s.get('cast') or []} | prompt={str(s.get('prompt') or '')[:180]} | "
            f"acting={str(s.get('acting') or '')[:80]} | dialogue={str(s.get('dialogue') or '')[:100]}"
        )
    prompt = (
        "You are a film continuity supervisor. Extract the EXACT ENDING continuity state at the close of this episode "
        "as strict valid JSON with keys:\n"
        '{"wardrobe": {"CharacterName": "ending outfit"}, "props": {"CharacterName": "held/carried prop"}, '
        '"injuries": {"CharacterName": "visible injury or physical state"}, '
        '"time_of_day": "白天/黄昏/夜晚/清晨/午后", "weather": "晴/雨/暴雨/雪/雾/大风 or empty", '
        '"plot_threads": ["unresolved cliffhanger or next-episode hook"], "notes": "concise Chinese summary"}\n'
        "Return JSON only, in Simplified Chinese.\n"
        f"Episode Title: {ep.get('title', '')}\n"
        f"Characters:\n{chr(10).join(char_lines) or '(none)'}\n"
        f"Shots:\n{chr(10).join(shot_lines) or '(none)'}\n"
    )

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
                    system_prompt="Return strict valid JSON only.",
                    model=str(st.get("antigravity_model") or st.get("llm_model") or "").strip(),
                    timeout=45,
                )
            except Exception:
                return None
        elif provider == "openai_compat" and llm_base and llm_key:
            from filmkit.serve.security import validate_outbound_url
            url = validate_outbound_url(_eng._resolve_endpoint(llm_base, "/chat/completions"))
            model = (st.get("llm_model") or "gemini-flash-latest").strip()
            payload = {
                "model": model,
                "temperature": 0.2,
                "messages": [
                    {"role": "system", "content": "Return strict valid JSON only."},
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
                with urllib.request.urlopen(req, timeout=18) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    raw_text = str((((body.get("choices") or [{}])[0]).get("message") or {}).get("content") or "")
            except Exception:
                return None
        else:
            from filmkit import google_models as gm

            g_key = llm_key or os.environ.get("GEMINI_API_KEY", "").strip()
            if not g_key:
                return None
            api_base = (os.environ.get("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/")
            proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
            model = gm.pick_best_model("script", g_key, explicit=(st.get("gemini_model") or "").strip(), api_base=api_base, proxy_secret=proxy_secret)
            url = f"{api_base}/v1beta/models/{model}:generateContent?key={g_key}"
            headers = {"Content-Type": "application/json", "User-Agent": "filmkit/1.0"}
            if proxy_secret:
                headers["X-Proxy-Secret"] = proxy_secret
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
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


def extract_episode_continuity_smart(
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    characters: list[dict[str, Any]],
    settings: dict[str, Any] | None = None,
    *,
    use_llm: bool = True,
    llm_caller: Callable[[str, dict[str, Any]], str] | None = None,
) -> tuple[dict[str, Any], str]:
    """智能跨集连续性提炼：先跑毫秒级确定性规则基线，有 LLM 时用语义结果叠加增强，返回 (state, method)。"""
    base = extract_episode_continuity_state(ep, shots, characters)
    if not use_llm:
        return base, "rules"
    llm_data = _extract_continuity_via_llm(ep, shots, characters, settings, llm_caller=llm_caller)
    if not llm_data:
        return base, "rules"
    merged = {
        "wardrobe": {**base["wardrobe"], **(llm_data.get("wardrobe") if isinstance(llm_data.get("wardrobe"), dict) else {})},
        "props": {**base["props"], **(llm_data.get("props") if isinstance(llm_data.get("props"), dict) else {})},
        "injuries": {**base["injuries"], **(llm_data.get("injuries") if isinstance(llm_data.get("injuries"), dict) else {})},
        "time_of_day": str(llm_data.get("time_of_day") or base["time_of_day"] or "").strip(),
        "weather": str(llm_data.get("weather") or base["weather"] or "").strip(),
        "plot_threads": list(dict.fromkeys(
            [str(x).strip() for x in (llm_data.get("plot_threads") or []) if str(x or "").strip()]
            + base["plot_threads"]
        ))[:20],
        "notes": str(llm_data.get("notes") or base["notes"] or "").strip(),
    }
    return merged, "llm+rules"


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
    def extract_episode_continuity(eid: str, use_llm: bool = True):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        shots = studio.list_shots(eid)
        chars = studio.list_characters(proj["id"])
        st = studio.get_settings() if hasattr(studio, "get_settings") else {}
        extracted, method = extract_episode_continuity_smart(ep, shots, chars, st, use_llm=bool(use_llm))
        merged = studio.update_project_continuity(proj["id"], extracted, merge=True)
        return {
            "project_id": proj["id"],
            "episode_id": eid,
            "method": method,
            "extracted": extracted,
            "continuity": merged,
            "prompt_summary": studio.format_continuity_prompt(proj["id"]),
        }
