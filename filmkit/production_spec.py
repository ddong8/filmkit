"""数据驱动剧集规格引擎（v6.0.0）：
打通 Studio 数据库、YAML/JSON 剧集工程规格与 production.py FilmSpec 三轨统一，
让新剧制片不再依赖手写上百个独立 Python 脚本，同时 100% 兼容历史 render_*_h3.py 制片脚本。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SPEC_SCHEMA_VERSION = "filmkit.spec/v6"


def normalize_spec_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """标准化任意剧集规格字典（兼容 YAML/JSON 与 FilmSpec 导出格式）。"""
    if not isinstance(raw, dict):
        raise ValueError("剧集规格必须是 JSON/YAML 对象")

    title = str(raw.get("title") or raw.get("episode_title") or "").strip()
    project_name = str(raw.get("project_name") or raw.get("drama") or title or "未命名剧集").strip()
    aspect = str(raw.get("aspect") or "vertical").strip().lower()
    if aspect not in ("vertical", "landscape", "square"):
        aspect = "vertical"

    characters: list[dict[str, Any]] = []
    for c in list(raw.get("characters") or []):
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        characters.append({
            "name": name,
            "role": str(c.get("role") or "").strip(),
            "look": str(c.get("look") or c.get("appearance") or "").strip(),
            "voice": str(c.get("voice") or "zh-CN-YunxiNeural").strip(),
            "reference_path": str(c.get("reference_path") or c.get("image") or "").strip(),
            "voice_ref_path": str(c.get("voice_ref_path") or c.get("voice_ref") or "").strip(),
            "voice_card": c.get("voice_card") if isinstance(c.get("voice_card"), dict) else None,
        })

    scenes: list[dict[str, Any]] = []
    for sc in list(raw.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        sname = str(sc.get("name") or sc.get("id") or "").strip()
        if not sname:
            continue
        scenes.append({
            "name": sname,
            "description": str(sc.get("description") or sc.get("prompt") or "").strip(),
            "reference_path": str(sc.get("reference_path") or sc.get("image") or "").strip(),
        })

    raw_shots = list(raw.get("shots") or raw.get("h3_scenes") or [])
    if not raw_shots:
        raise ValueError("剧集规格缺少 shots 或 h3_scenes 分镜列表")

    shots: list[dict[str, Any]] = []
    for idx, sh in enumerate(raw_shots, 1):
        if not isinstance(sh, dict):
            continue
        dur = float(sh.get("duration") or sh.get("sec") or 4.0)
        dur = round(max(0.5, min(30.0, dur)), 2)
        cast = [str(x).strip() for x in (sh.get("cast") or sh.get("characters") or []) if str(x).strip()]
        dial = str(sh.get("dialogue") or "").strip()
        sub = str(sh.get("subtitle") or dial).strip()
        prompt = str(sh.get("prompt") or sh.get("visual") or "").strip()
        shots.append({
            "index": idx,
            "shot_type": str(sh.get("shot_type") or ("clip" if sh.get("hero") else "image")).strip(),
            "duration": dur,
            "motion": str(sh.get("motion") or "locked_static").strip(),
            "shot_scale": str(sh.get("shot_scale") or "medium").strip(),
            "camera_angle": str(sh.get("camera_angle") or "eye_level").strip(),
            "eyeline": str(sh.get("eyeline") or "").strip().lower(),
            "acting": str(sh.get("acting") or "").strip(),
            "emotion": str(sh.get("emotion") or "").strip(),
            "audio_bridge": str(sh.get("audio_bridge") or "").strip().lower(),
            "speaker_side": str(sh.get("speaker_side") or "").strip().lower(),
            "voice_space": str(sh.get("voice_space") or "indoor_room").strip(),
            "transition": str(sh.get("transition") or ("cut" if idx > 1 else "")).strip(),
            "sfx": str(sh.get("sfx") or "").strip(),
            "cast": cast,
            "dialogue": dial,
            "subtitle": sub,
            "prompt": prompt,
            "scene_name": str(sh.get("scene_name") or sh.get("scene_id") or "").strip(),
            "engine_override": str(sh.get("engine_override") or sh.get("engine") or "").strip(),
            "link_prev": bool(sh.get("link_prev", False)),
            "lip_sync": bool(sh.get("lip_sync", bool(dial))),
            "must_show_events": list(sh.get("must_show_events") or []),
            "continuity_id": str(sh.get("continuity_id") or "").strip(),
        })

    return {
        "schema_version": SPEC_SCHEMA_VERSION,
        "project_name": project_name,
        "project_slug": str(raw.get("project_slug") or raw.get("slug") or "").strip(),
        "preset": str(raw.get("preset") or "chinese_viral_skit").strip(),
        "style": str(raw.get("style") or "").strip(),
        "title": title or f"{project_name}_ep01",
        "episode_slug": str(raw.get("episode_slug") or "").strip(),
        "aspect": aspect,
        "engine": str(raw.get("engine") or "h3").strip(),
        "story_text": str(raw.get("story_text") or raw.get("synopsis") or "").strip(),
        "routing_policy": str(raw.get("routing_policy") or "balanced").strip(),
        "characters": characters,
        "scenes": scenes,
        "shots": shots,
    }


def export_episode_to_spec(
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    characters: list[dict[str, Any]] | None = None,
    scenes: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """将 Studio 剧集无损导出为标准数据驱动规格（可直接 YAML/JSON 落盘、跨环境复用或交给统一产线执行）。"""
    scene_map = {str(sc.get("id") or ""): str(sc.get("name") or "") for sc in (scenes or [])}
    out_chars = []
    for c in list(characters or []):
        item: dict[str, Any] = {
            "name": str(c.get("name") or "").strip(),
            "role": str(c.get("role") or "").strip(),
            "look": str(c.get("look") or "").strip(),
            "voice": str(c.get("voice") or "zh-CN-YunxiNeural").strip(),
            "reference_path": str(c.get("reference_path") or "").strip(),
            "voice_ref_path": str(c.get("voice_ref_path") or "").strip(),
        }
        if isinstance(c.get("voice_card"), dict) and c["voice_card"]:
            item["voice_card"] = c["voice_card"]
        if item["name"]:
            out_chars.append(item)

    out_scenes = []
    for sc in list(scenes or []):
        sname = str(sc.get("name") or "").strip()
        if sname:
            out_scenes.append({
                "name": sname,
                "description": str(sc.get("description") or "").strip(),
                "reference_path": str(sc.get("reference_path") or "").strip(),
            })

    out_shots = []
    for idx, s in enumerate(shots, 1):
        sid = str(s.get("scene_id") or "")
        out_shots.append({
            "index": idx,
            "shot_type": str(s.get("shot_type") or "image"),
            "duration": round(float(s.get("duration") or 4.0), 2),
            "motion": str(s.get("motion") or "locked_static"),
            "shot_scale": str(s.get("shot_scale") or "medium"),
            "camera_angle": str(s.get("camera_angle") or "eye_level"),
            "eyeline": str(s.get("eyeline") or ""),
            "acting": str(s.get("acting") or ""),
            "emotion": str(s.get("emotion") or ""),
            "audio_bridge": str(s.get("audio_bridge") or ""),
            "speaker_side": str(s.get("speaker_side") or ""),
            "voice_space": str(s.get("voice_space") or "indoor_room"),
            "transition": str(s.get("transition") or ("cut" if idx > 1 else "")),
            "sfx": str(s.get("sfx") or ""),
            "cast": list(s.get("cast") or []),
            "dialogue": str(s.get("dialogue") or ""),
            "subtitle": str(s.get("subtitle") or ""),
            "prompt": str(s.get("prompt") or ""),
            "scene_name": scene_map.get(sid, sid),
            "link_prev": bool(s.get("link_prev", False)),
            "lip_sync": bool(s.get("lip_sync", bool(s.get("dialogue")))),
        })

    return {
        "schema_version": SPEC_SCHEMA_VERSION,
        "project_name": str(proj.get("name") or "").strip(),
        "project_slug": str(proj.get("slug") or "").strip(),
        "preset": str(proj.get("preset") or "chinese_viral_skit").strip(),
        "style": str(proj.get("style") or "").strip(),
        "title": str(ep.get("title") or "").strip(),
        "episode_slug": str(ep.get("slug") or "").strip(),
        "aspect": str(ep.get("aspect") or proj.get("aspect") or "vertical").strip(),
        "engine": str(ep.get("engine") or proj.get("default_engine") or "h3").strip(),
        "story_text": str(ep.get("story_text") or "").strip(),
        "characters": out_chars,
        "scenes": out_scenes,
        "shots": out_shots,
    }


def load_spec_file(path: str | Path) -> dict[str, Any]:
    """从 YAML 或 JSON 文件读取并校验剧集规格。"""
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(f"剧集规格文件不存在: {p}")
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".json":
        raw = json.loads(text)
    else:
        import yaml
        raw = yaml.safe_load(text) or {}
    return normalize_spec_dict(raw)


def dump_spec_yaml(spec: dict[str, Any]) -> str:
    """将标准规格序列化为可读 UTF-8 YAML。"""
    import yaml
    return yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=120)
