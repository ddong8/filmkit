"""演播台存储健康检查与安全缓存清理模块。

安全红线（硬编码不可绕过）：
1) 严禁触碰 `filmkit-backups/`（活跃短剧工程异地备份目录）；
2) 严禁删除 `studio.db`、角色资产库 `assets/*/characters/`、场景库、任何分镜当前选用候选（active_candidate）及已发布成片（*_final.mp4 / *_story.mp4）；
3) 仅清理超过保留天数的临时渲染中间目录（_work_* / _candidates / _upload_stage / _backup* / *.part / *.tmp / *.log）及未被任何分镜引用的过期缓存图/孤儿临时文件；
4) 默认 dry_run=True 先返回可回收清单与体积，确认后再执行真实删除。
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path
from typing import Any

PROTECTED_DIR_NAMES = frozenset({"filmkit-backups", "backups", ".git", "characters", "scenes"})
PROTECTED_FILE_SUFFIXES = ("_final.mp4", "_story.mp4", ".db", ".db-wal", ".db-shm")
TEMP_DIR_PREFIXES = ("_work_", "_candidates", "_upload_stage", "_backup", "_fast_cache")
TEMP_FILE_SUFFIXES = (".part", ".tmp", ".log")
STALE_PREVIEW_PREFIXES = ("qc_contact_sheet", "motion_strip_")


def _is_protected_path(rel_parts: tuple[str, ...]) -> bool:
    for part in rel_parts:
        if part in PROTECTED_DIR_NAMES or "filmkit-backups" in part:
            return True
    return False


def _dir_size(path: Path) -> int:
    total = 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _collect_referenced_paths(studio: Any, root: Path, *, strict: bool = False) -> set[Path]:
    """收集数据库中所有项目/剧集/角色/场景/分镜正在引用的文件路径，绝不误删。

    strict=True 时（真实清理路径）禁止吞噬数据库异常，避免因锁超时返回空引用集导致误删活跃素材。
    """
    refs: set[Path] = set()
    if studio is None:
        return refs
    try:
        for p in studio.list_projects():
            if p.get("bgm_path"):
                refs.add((root / str(p["bgm_path"]).lstrip("/")).resolve())
            for c in studio.list_characters(p["id"]):
                for k in ("reference_path", "voice_ref_path", "lora_path"):
                    if c.get(k):
                        refs.add((root / str(c[k]).lstrip("/")).resolve())
                if c.get("voice_ref_path"):
                    from filmkit.pipeline.render_cache import read_record
                    binding = (root / str(c["voice_ref_path"]).lstrip("/")).resolve().with_suffix(".anchor.json")
                    if binding.is_file() and binding.is_relative_to(root.resolve()):
                        refs.add(binding)
                        clip = read_record(binding).get("clip")
                        if isinstance(clip, str) and (root / clip).resolve().is_relative_to(root.resolve()):
                            refs.add((root / clip).resolve())
                for lp in c.get("lora_dataset") or []:
                    if lp:
                        refs.add((root / str(lp).lstrip("/")).resolve())
            for sc in studio.list_scenes(p["id"]):
                for k in ("reference_path", "image_path"):
                    if sc.get(k):
                        refs.add((root / str(sc[k]).lstrip("/")).resolve())
            if hasattr(studio, "list_props"):
                for pr in studio.list_props(p["id"]):
                    if pr.get("reference_path"):
                        refs.add((root / str(pr["reference_path"]).lstrip("/")).resolve())
            for ep in studio.list_episodes(p["id"]):
                if ep.get("bgm_path"):
                    refs.add((root / str(ep["bgm_path"]).lstrip("/")).resolve())
                if hasattr(studio, "list_publish_jobs"):
                    for pj in studio.list_publish_jobs(ep["id"]):
                        for k in ("video_path", "cover_path"):
                            if pj.get(k):
                                refs.add((root / str(pj[k]).lstrip("/")).resolve())
                for sh in studio.list_shots(ep["id"]):
                    for k in ("tts_preview_path", "last_frame_path", "product_overlay_path", "driving_video_path"):
                        if sh.get(k):
                            refs.add((root / str(sh[k]).lstrip("/")).resolve())
                    for cand in sh.get("candidates") or []:
                        if cand.get("path"):
                            refs.add((root / str(cand["path"]).lstrip("/")).resolve())
    except Exception as exc:
        if strict:
            raise RuntimeError(f"扫描数据库活跃引用失败，已中止清理以防误删: {exc}") from exc
    return refs


def _scan_reclaim_items(root: Path, referenced: set[Path], *, retention_days: int) -> list[dict[str, Any]]:
    cutoff = time.time() - max(0, int(retention_days)) * 86400.0
    reclaim_items: list[dict[str, Any]] = []
    seen_dirs: set[Path] = set()

    films_dir = root / "films"
    if films_dir.is_dir():
        for film_sub in sorted(films_dir.iterdir()):
            if not film_sub.is_dir():
                continue
            for child in sorted(film_sub.iterdir()):
                rel = child.relative_to(root)
                if _is_protected_path(rel.parts):
                    continue
                try:
                    mtime = child.stat().st_mtime
                except OSError:
                    continue
                if child.is_dir() and any(child.name.startswith(pref) for pref in TEMP_DIR_PREFIXES):
                    if retention_days <= 0 or mtime <= cutoff:
                        sz = _dir_size(child)
                        reclaim_items.append({"path": rel.as_posix(), "kind": "temp_dir", "bytes": sz})
                        seen_dirs.add(child.resolve())
                elif child.is_file() and child.suffix.lower() in TEMP_FILE_SUFFIXES:
                    if retention_days <= 0 or mtime <= cutoff:
                        if not any(child.name.endswith(s) for s in PROTECTED_FILE_SUFFIXES):
                            reclaim_items.append({"path": rel.as_posix(), "kind": "temp_file", "bytes": child.stat().st_size})
        for qcr in films_dir.rglob("*_qcr*.mp4"):
            if not qcr.is_file():
                continue
            if any(sd in qcr.resolve().parents for sd in seen_dirs):
                continue
            rel = qcr.relative_to(root)
            if _is_protected_path(rel.parts) or qcr.resolve() in referenced:
                continue
            if retention_days <= 0 or qcr.stat().st_mtime <= cutoff:
                reclaim_items.append({"path": rel.as_posix(), "kind": "qc_temp", "bytes": qcr.stat().st_size})

    assets_dir = root / "assets"
    if assets_dir.is_dir():
        for p in assets_dir.rglob("*.jpg"):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            if _is_protected_path(rel.parts) or p.resolve() in referenced:
                continue
            if any(p.name.startswith(pref) for pref in STALE_PREVIEW_PREFIXES):
                if retention_days <= 0 or p.stat().st_mtime <= cutoff:
                    reclaim_items.append({"path": rel.as_posix(), "kind": "preview_cache", "bytes": p.stat().st_size})
    return reclaim_items


def inspect_storage(root: Path, studio: Any = None, *, retention_days: int = 7) -> dict[str, Any]:
    """统计磁盘水位、各目录占用与可安全回收项（零写操作）。"""
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    du = shutil.disk_usage(root)
    used_pct = round((du.used / du.total) * 100.0, 1) if du.total > 0 else 0.0
    referenced = _collect_referenced_paths(studio, root, strict=False)
    reclaim_items = _scan_reclaim_items(root, referenced, retention_days=retention_days)

    # 3) 根目录各子目录占用
    breakdown: dict[str, float] = {}
    for sub_name in ("films", "assets", "studio_assets", "configs", "logs"):
        sp = root / sub_name
        if sp.exists():
            breakdown[sub_name] = round(_dir_size(sp) / (1024**2), 2)

    reclaim_bytes = sum(int(x["bytes"]) for x in reclaim_items)
    level = "critical" if used_pct >= 90.0 else ("warning" if used_pct >= 80.0 else "ok")
    return {
        "root": str(root),
        "disk": {
            "total_gb": round(du.total / (1024**3), 2),
            "used_gb": round(du.used / (1024**3), 2),
            "free_gb": round(du.free / (1024**3), 2),
            "used_pct": used_pct,
            "level": level,
            "warning": used_pct >= 80.0,
        },
        "breakdown_mb": breakdown,
        "retention_days": int(retention_days),
        "reclaimable_count": len(reclaim_items),
        "reclaimable_mb": round(reclaim_bytes / (1024**2), 2),
        "items": reclaim_items[:120],
        "protected_note": "永不触碰 filmkit-backups/、studio.db、角色场景资产、在用候选与最终成片",
    }


def cleanup_storage(root: Path, studio: Any = None, *, retention_days: int = 7, dry_run: bool = True) -> dict[str, Any]:
    """执行安全缓存清理（默认 dry_run=True 只预览；dry_run=False 时严格校验库引用且不截断清理全量候选）。"""
    root = Path(root).resolve()
    if dry_run:
        info = inspect_storage(root, studio, retention_days=retention_days)
        return {"dry_run": True, "deleted_count": 0, "freed_mb": 0.0, **info}

    referenced = _collect_referenced_paths(studio, root, strict=True)
    all_items = _scan_reclaim_items(root, referenced, retention_days=retention_days)
    deleted = 0
    freed = 0
    errors: list[str] = []
    for item in all_items:
        rel = Path(item["path"])
        if _is_protected_path(rel.parts):
            continue
        target = (root / rel).resolve()
        try:
            target.relative_to(root)
        except ValueError:
            continue
        if target in referenced or any(target.name.endswith(s) for s in PROTECTED_FILE_SUFFIXES):
            continue
        try:
            sz = int(item["bytes"])
            if target.is_dir():
                shutil.rmtree(target)
            elif target.is_file():
                target.unlink()
            else:
                continue
            deleted += 1
            freed += sz
        except Exception as exc:
            errors.append(f"{item['path']}: {exc}")

    after = inspect_storage(root, studio, retention_days=retention_days)
    return {
        "dry_run": False,
        "deleted_count": deleted,
        "freed_mb": round(freed / (1024**2), 2),
        "errors": errors[:20],
        "disk": after["disk"],
        "breakdown_mb": after["breakdown_mb"],
        "reclaimable_count": after["reclaimable_count"],
        "reclaimable_mb": after["reclaimable_mb"],
        "protected_note": after["protected_note"],
    }
