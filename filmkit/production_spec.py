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
            "face_lock_source": str(c.get("face_lock_source") or c.get("real_face_path") or "").strip(),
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
            **_review_fields(sh),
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
        "script_review_policy": str(raw.get("script_review_policy") or "").strip(),
        "routing_policy": str(raw.get("routing_policy") or "balanced").strip(),
        "face_lock_auto": bool(raw.get("face_lock_auto", False)),
        "characters": characters,
        "scenes": scenes,
        "shots": shots,
    }


def _review_fields(shot: dict[str, Any]) -> dict[str, Any]:
    # 保持无新增标注的旧分镜渲染键不变。
    return {key: shot[key] for key in ("speech_start", "payoff_type", "hook_type") if key in shot}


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
            **_review_fields(s),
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
        "script_review_policy": str(ep.get("script_review_policy") or "").strip(),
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


def _snap_h3_frames(duration_sec: float, fps: int = 24) -> int:
    raw = max(39, min(362, int(round(max(1.8, float(duration_sec or 4.0)) * fps))))
    k = max(2, round((raw - 5) / 17.0))
    return 17 * k + 5


def spec_to_film_spec(
    spec: dict[str, Any],
    *,
    root_dir: str | Path | None = None,
    hybrid_routing: bool = False,
    hybrid_policy: str = "",
    hybrid_settings: dict[str, Any] | None = None,
) -> Any:
    """将标准 filmkit.spec/v6 规格直接编译为 filmkit.production.FilmSpec，彻底消除手工单集 Python 脚本。"""
    from filmkit import production as prod

    norm = normalize_spec_dict(spec)
    base_root = Path(root_dir).resolve() if root_dir else prod.ROOT
    proj_slug = str(norm.get("project_slug") or norm["project_name"]).strip().replace(" ", "_")
    ep_slug = str(norm.get("episode_slug") or "ep01").strip().replace(" ", "_")
    slug = f"{proj_slug}_{ep_slug}"

    ref_files: dict[str, Path] = {}
    face_lock_sources: dict[str, Path] = {}
    person_of: dict[str, str] = {}
    initial_anchors: dict[str, Path] = {}
    char_by_name: dict[str, str] = {}
    for idx_c, c in enumerate(norm["characters"], 1):
        cname = c["name"]
        ckey = f"c{idx_c}"
        char_by_name[cname] = ckey
        person_of[ckey] = cname
        rp = str(c.get("reference_path") or "").strip()
        if rp:
            p_abs = Path(rp) if Path(rp).is_absolute() else (base_root / rp.lstrip("/"))
            if p_abs.is_file():
                ref_files[ckey] = p_abs.resolve()
        flp = str(c.get("face_lock_source") or "").strip()
        if flp:
            fl_abs = Path(flp) if Path(flp).is_absolute() else (base_root / flp.lstrip("/"))
            if fl_abs.is_file():
                face_lock_sources[ckey] = fl_abs.resolve()
        vp = str(c.get("voice_ref_path") or "").strip()
        if vp:
            v_abs = Path(vp) if Path(vp).is_absolute() else (base_root / vp.lstrip("/"))
            if v_abs.is_file():
                initial_anchors[ckey] = v_abs.resolve()

    scene_bible: dict[str, dict[str, Any]] = {}
    for idx_sc, sc in enumerate(norm["scenes"], 1):
        s_id = f"sc{idx_sc}"
        sp = str(sc.get("reference_path") or "").strip()
        s_abs = (Path(sp) if Path(sp).is_absolute() else (base_root / sp.lstrip("/"))) if sp else None
        scene_bible[sc["name"]] = {
            "id": s_id,
            "name": sc["name"],
            "description": sc.get("description", ""),
            "path": s_abs.resolve() if (s_abs and s_abs.is_file()) else None,
        }

    prod_shots: list[dict[str, Any]] = []
    for idx_s, s in enumerate(norm["shots"], 1):
        cast_keys = [char_by_name[nm] for nm in (s.get("cast") or []) if nm in char_by_name]
        spk = cast_keys[0] if cast_keys else ""
        dial = str(s.get("dialogue") or "").strip()
        prod_shots.append({
            "idx": idx_s,
            "seed": 4200 + idx_s * 131,
            "length": _snap_h3_frames(float(s.get("duration") or 4.0)),
            "duration": float(s.get("duration") or 4.0),
            "refs": cast_keys,
            "cast": list(s.get("cast") or []),
            "speaker": spk,
            "line": dial,
            "dialogue": dial,
            "subtitle": str(s.get("subtitle") or dial).strip(),
            "prompt": str(s.get("prompt") or "").strip(),
            "action": str(s.get("prompt") or "").strip(),
            "shot_scale": str(s.get("shot_scale") or "medium"),
            "camera_angle": str(s.get("camera_angle") or "eye_level"),
            "eyeline": str(s.get("eyeline") or ""),
            "acting": str(s.get("acting") or ""),
            "emotion": str(s.get("emotion") or ""),
            **_review_fields(s),
            "audio_bridge": str(s.get("audio_bridge") or ""),
            "sfx": str(s.get("sfx") or ""),
            "engine_override": str(s.get("engine_override") or ""),
            "must_show_events": list(s.get("must_show_events") or []),
            "continuity_id": str(s.get("continuity_id") or ""),
        })

    def _build_h3_prompt(shot: dict[str, Any], *, has_voice_anchor: bool = False) -> str:
        from filmkit.serve import engines as eng_mod

        spk_key = str(shot.get("speaker") or "")
        spk_name = person_of.get(spk_key, spk_key)
        return eng_mod.build_h3_multimodal_prompt(
            str(shot.get("prompt") or shot.get("action") or ""),
            dialogue=str(shot.get("dialogue") or shot.get("line") or ""),
            acting=str(shot.get("acting") or ""),
            speaker_info=({"name": spk_name} if spk_name else None),
            sfx=str(shot.get("sfx") or ""),
            preset=str(norm.get("preset") or "chinese_viral_skit"),
            shot_scale=str(shot.get("shot_scale") or "medium"),
            eyeline=str(shot.get("eyeline") or ""),
            has_voice_ref=has_voice_anchor,
        )

    eff_policy = str(hybrid_policy or norm.get("routing_policy") or "balanced").strip().lower()
    eff_hybrid = bool(hybrid_routing or any(s.get("engine_override") for s in prod_shots))
    film_dir = base_root / "films" / slug
    return prod.FilmSpec(
        slug=slug,
        title=norm["title"],
        story_text=norm["story_text"],
        script_review_policy=norm["script_review_policy"],
        shots=prod_shots,
        ref_files=ref_files,
        face_lock_sources=face_lock_sources,
        face_lock_auto=bool(norm.get("face_lock_auto", False)),
        h3_prompt=_build_h3_prompt,
        project_slug=proj_slug,
        project_name=norm["project_name"],
        episode_slug=ep_slug,
        aspect=norm["aspect"],
        preset=norm["preset"],
        film_dir=film_dir,
        session_file=film_dir / "session.json",
        artifact_dir=film_dir / "artifacts",
        initial_anchors=initial_anchors,
        person_of=person_of,
        scene_bible=scene_bible,
        characters_meta=norm["characters"],
        hybrid_routing_enabled=eff_hybrid,
        hybrid_routing_policy=eff_policy,
        hybrid_settings=dict(hybrid_settings or {}),
    )


def main(argv: list[str] | None = None) -> None:
    """CLI 入口：一条命令直接运行标准 YAML/JSON 剧集规格（支持混合路由），告别手工单集 Python 脚本。"""
    import argparse
    from filmkit import production as prod
    from filmkit.production_preflight import SCRIPT_REVIEW_POLICIES

    ap = argparse.ArgumentParser(description="FilmKit 数据驱动剧集规格执行器（filmkit.spec/v6）")
    ap.add_argument("spec_path", help="YAML/JSON 剧集规格文件路径")
    ap.add_argument("action", nargs="?", default="preflight",
                    choices=["review", "approve-script", "preflight", "render", "master", "confirm", "upscale", "all", "route-preview"])
    ap.add_argument("--script-review-policy", choices=SCRIPT_REVIEW_POLICIES, help="风险复核、逐稿批准或仅警告")
    ap.add_argument("--review-id", default="", help="已审阅的剧本版本")
    ap.add_argument("--note", default="", help="剧本批准或成片确认时记录的意见")
    ap.add_argument("--host", default="", help="ComfyUI 地址")
    ap.add_argument("--hybrid", action="store_true", help="开启镜头级混合模型路由")
    ap.add_argument("--hybrid-policy", default="balanced", choices=["quality_first", "balanced", "speed_economy"])
    args = ap.parse_args(argv)

    raw_spec = load_spec_file(args.spec_path)
    if args.action == "route-preview":
        from filmkit.serve.engine_adapters.hybrid_router import plan_episode_routes

        st = {
            "comfy_host": args.host or "http://127.0.0.1:8188",
            "video_i2v_engine": "auto" if args.hybrid else "comfy_h3",
            "hybrid_routing_enabled": bool(args.hybrid),
            "hybrid_routing_policy": args.hybrid_policy,
        }
        plan = plan_episode_routes(raw_spec["shots"], st)
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return

    fspec = spec_to_film_spec(
        raw_spec,
        hybrid_routing=bool(args.hybrid),
        hybrid_policy=args.hybrid_policy,
        hybrid_settings=({"comfy_host": args.host} if args.host else {}),
    )
    if args.script_review_policy:
        fspec.script_review_policy = args.script_review_policy
    fspec.film_dir.mkdir(parents=True, exist_ok=True)
    _output_guard = prod.lock_output(fspec.film_dir)
    if args.action == "review":
        prod.review_script(fspec)
    elif args.action == "approve-script":
        prod.approve_script(fspec, review_id=args.review_id, note=args.note)
    elif args.action == "preflight":
        prod.preflight(fspec)
    elif args.action == "render":
        prod.render(fspec, comfy_url=(args.host or None))
    elif args.action == "master":
        prod.master(fspec)
    elif args.action == "confirm":
        prod.confirm_story(fspec, note=args.note)
    elif args.action == "upscale":
        prod.upscale(fspec, comfy_url=(args.host or None))
    elif args.action == "all":
        prod.render(fspec, comfy_url=(args.host or None))
        prod.master(fspec)


if __name__ == "__main__":
    main()
