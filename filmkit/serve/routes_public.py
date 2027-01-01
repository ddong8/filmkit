"""公开短剧放映厅只读路由 (/api/public/*)：
面向公网观众开放剧集目录、实时抽取缓存海报、Range/HLS 流畅播放；
严格只读、自动屏蔽 visibility='private' 私密项目与未成片草稿，绝不泄露后台提示词/密钥/配置。
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

from filmkit import video as vid
from filmkit.publish.packager import resolve_episode_video
from filmkit.serve import media_cdn
from filmkit.serve.stream_copy import ensure_stream_copy


class PublicWatchViewReq(BaseModel):
    visitor_id: str = ""
    referrer: str = ""


class PublicWatchProgressReq(BaseModel):
    visitor_id: str = ""
    watched_sec: float = 0.0
    duration_sec: float = 0.0
    pct: float | None = None
    continued_next: bool = False


_MOBILE_UA_RE = re.compile(r"(?:Mobile|Android|iPhone|iPad|iPod|MicroMessenger|HarmonyOS)", re.IGNORECASE)


def _classify_device_type(user_agent: str) -> str:
    return "mobile" if _MOBILE_UA_RE.search(user_agent or "") else "desktop"


def _compute_visitor_hash(request: Request, client_visitor_id: str = "") -> str:
    cid = str(client_visitor_id or "").strip()[:80]
    if cid:
        raw = f"cid:{cid}"
    else:
        fwd = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        ip = fwd or (request.client.host if request.client else "unknown")
        ua = (request.headers.get("user-agent") or "")[:160]
        raw = f"ip:{ip}|ua:{ua}"
    return hashlib.sha256(raw.encode("utf-8", errors="ignore")).hexdigest()[:24]

_SAFE_HLS_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.(?:m3u8|ts)$")
# 限制并发 FFmpeg 封面/巨幕抽帧数量，防止多张未命中缓存的海报同时抽帧打满 CPU 拖慢首页或触发探针超时
_MEDIA_GEN_SEM = threading.BoundedSemaphore(2)
_MEDIA_LOCKS_GUARD = threading.Lock()
_MEDIA_TARGET_LOCKS: dict[str, threading.Lock] = {}


def _target_lock(key: str) -> threading.Lock:
    with _MEDIA_LOCKS_GUARD:
        lk = _MEDIA_TARGET_LOCKS.get(key)
        if lk is None:
            lk = threading.Lock()
            _MEDIA_TARGET_LOCKS[key] = lk
            if len(_MEDIA_TARGET_LOCKS) > 512:
                # 仅清理当前空闲的旧锁，防止长期运行内存增长
                for old_k in list(_MEDIA_TARGET_LOCKS.keys())[:256]:
                    old_lk = _MEDIA_TARGET_LOCKS.get(old_k)
                    if old_lk is not None and not old_lk.locked():
                        _MEDIA_TARGET_LOCKS.pop(old_k, None)
        return lk
_INTERNAL_SUFFIX_RE = re.compile(
    r"[（(]\s*(?:(?:\d+\s*角色)?\s*(?:768[pP]|1080[pP]|576[pP]|4[kK]|15秒|完整微电影)|[^）)]*(?:视频号|合规版|纯净版|无分集))[^）)]*[）)]\s*$"
)
_INTERNAL_NOTE_RE = re.compile(
    r"(?:无缝拼接|零分集|追更尾卡|视频号|合规发布|合规版|纯净版|768[pP]|1080[pP]|终极母带|剧情版)"
)
_COMPILATION_SLUG_RE = re.compile(r"(?:full_movie|full_film|compile|complete|heji|合集)", re.IGNORECASE)
_COMPILATION_TITLE_RE = re.compile(r"(?:完整微电影版|无缝拼接|全集连播合集|合集版)")
_EP_SLUG_NUM_RE = re.compile(r"(?:ep|episode|e|第)\s*0*(\d+)", re.IGNORECASE)
_CN_NUM_MAP = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
_CN_EP_RE = re.compile(r"第([一二三四五六七八九十]+)[集幕回话]")

_CATEGORY_ORDER = ("全部", "古装权谋", "都市逆袭", "温情治愈", "悬疑奇幻", "轻松喜剧")


def _extract_episode_num(slug: str, title: str, fallback: int) -> int:
    for text in (slug or "", title or ""):
        m = _EP_SLUG_NUM_RE.search(text)
        if m:
            try:
                val = int(m.group(1))
                if val > 0:
                    return val
            except ValueError:
                pass
        cm = _CN_EP_RE.search(text)
        if cm:
            tok = cm.group(1)
            if tok in _CN_NUM_MAP:
                return _CN_NUM_MAP[tok]
            if tok.startswith("十") and len(tok) == 2 and tok[1] in _CN_NUM_MAP:
                return 10 + _CN_NUM_MAP[tok[1]]
    return fallback


def _is_compilation_ep(slug: str, title: str, total_eps: int) -> bool:
    if total_eps <= 1:
        return False
    if _COMPILATION_SLUG_RE.search(slug or ""):
        return True
    return bool(_COMPILATION_TITLE_RE.search(title or ""))


def _clean_public_title(raw_title: str, ep_num: int, *, is_compilation: bool = False) -> str:
    t = str(raw_title or "").strip()
    t = _INTERNAL_SUFFIX_RE.sub("", t).strip()
    if is_compilation:
        t = re.sub(r"^\d+分[半\d秒]*", "", t).strip()
        return t if (t and len(t) <= 24 and not _INTERNAL_NOTE_RE.search(t)) else "完整合集版"
    t = re.sub(r"^(第\s*\d+\s*集)\s*[：:·]\s*\1\s*[：:·]?\s*", r"\1 · ", t)
    t = re.sub(r"^(第\s*\d+\s*集)\s*[：:]\s*", r"\1 · ", t)
    t = re.sub(r"^(第[一二三四五六七八九十]+[集幕])\s*[：:·]\s*\1\s*[：:·]?\s*", r"\1 · ", t)
    t = re.sub(r"^(第[一二三四五六七八九十]+[集幕])\s*[：:]\s*", r"\1 · ", t)
    return t or f"第{ep_num}集"


def _classify_category(proj: dict[str, Any]) -> str:
    name = str(proj.get("name") or "")
    preset = str(proj.get("preset") or "").strip().lower()
    if any(k in name for k in ("爆笑", "番外", "催婚", "招标书", "搞笑", "打工日记")):
        return "轻松喜剧"
    if any(k in name for k in ("守墓人", "风雪", "世子", "红梅", "悬疑", "奇幻", "铁律")) or preset in (
        "suspense_anime",
        "guofeng_3d_dark",
        "guofeng_xuanhuan_epic",
    ):
        return "悬疑奇幻"
    if any(k in name for k in ("悬泉置", "汴梁", "入宋", "大唐", "御膳", "苏东坡", "古装")) or preset == "costume_drama":
        return "古装权谋"
    if any(
        k in name
        for k in (
            "遇见小时候",
            "妈妈",
            "土鸡蛋",
            "三轮车",
            "拍张照",
            "皱票子",
            "早市",
            "透明伞",
            "未读语音",
            "金婚",
            "恩人",
        )
    ):
        return "温情治愈"
    return "都市逆袭"


def _extract_synopsis(proj: dict[str, Any], clean_ep_titles: list[str], first_story: str) -> str:
    raw = str(first_story or "").strip()
    if raw and not raw.startswith("{") and not raw.startswith("[") and not _INTERNAL_NOTE_RE.search(raw):
        cleaned = re.sub(r"[#*`>\[\]]+", "", raw)
        cleaned = re.sub(r"\s+", " ", cleaned).strip()
        # 过滤纯英文 Prompt 或内部元数据文本，仅向观众展示自然中文简介
        cjk_count = sum(1 for ch in cleaned if "\u4e00" <= ch <= "\u9fff")
        if cjk_count >= 12:
            return cleaned[:68].rstrip("，,、；;") + ("…" if len(cleaned) > 68 else "")
    if clean_ep_titles:
        joined = "；".join(
            t.split(" · ", 1)[-1]
            for t in clean_ep_titles[:2]
            if t and not _INTERNAL_NOTE_RE.search(t) and t != "完整合集版"
        )
        if joined and joined != str(proj.get("name") or "").strip():
            return joined[:64] + ("…" if len(joined) > 64 else "")
    return f"原创{(_classify_category(proj))}短剧，全集高清连播。"


def _probe_public_meta(video_path: Path, ff: str, fp: str | None) -> dict[str, Any]:
    st = video_path.stat()
    sig = f"{st.st_mtime_ns}:{st.st_size}"
    meta_file = video_path.parent / f".{video_path.stem}.public_meta.json"
    if meta_file.is_file():
        try:
            cached = json.loads(meta_file.read_text(encoding="utf-8"))
            if cached.get("sig") == sig:
                return cached
        except Exception:
            pass
    dur = float(vid.probe_duration(video_path, ff, fp) or 0.0)
    res = vid.probe_resolution(video_path, ff, fp) or (0, 0)
    data = {
        "sig": sig,
        "duration_sec": round(dur, 1),
        "width": int(res[0] or 0),
        "height": int(res[1] or 0),
        "size_mb": round(st.st_size / (1024 * 1024), 1),
    }
    try:
        meta_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return data


def _ensure_episode_poster(video_path: Path, *, size: str = "card", duration_sec: float = 0.0) -> Path | None:
    """按视频 mtime_ns 指纹懒抽取并持久化缓存剧集高清封面帧（card=540px / hero=900px），零重复开销。"""
    if not video_path.is_file():
        return None
    st = video_path.stat()
    tag = "hero" if size == "hero" else "card"
    width = 900 if tag == "hero" else 540
    poster_dir = video_path.parent / "_public_posters"
    poster_dir.mkdir(parents=True, exist_ok=True)
    target = poster_dir / f"{video_path.stem}_{tag}_{st.st_mtime_ns}.jpg"
    if target.is_file() and target.stat().st_size > 2048:
        return target

    with _target_lock(str(target)):
        if target.is_file() and target.stat().st_size > 2048:
            return target
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        dur = float(duration_sec or 0.0)
        if dur <= 0.0:
            dur = float(vid.probe_duration(video_path, ff, fp) or 0.0)
        seek_t = min(2.4, max(0.35, dur * 0.16)) if dur > 0.8 else 0.2
        tmp = poster_dir / f".{target.name}.{threading.get_ident()}.tmp.jpg"
        try:
            with _MEDIA_GEN_SEM:
                vid.run([
                    ff, "-y", "-v", "error", "-threads", "2",
                    "-ss", f"{seek_t:.2f}",
                    "-i", str(video_path),
                    "-an", "-sn", "-dn",
                    "-frames:v", "1",
                    "-vf", f"scale={width}:-2:flags=lanczos",
                    "-q:v", "3",
                    str(tmp),
                ])
                if not tmp.is_file() or tmp.stat().st_size < 1024:
                    vid.run([
                        ff, "-y", "-v", "error", "-threads", "2",
                        "-i", str(video_path),
                        "-an", "-sn", "-dn",
                        "-frames:v", "1",
                        "-vf", f"scale={width}:-2:flags=lanczos",
                        "-q:v", "3",
                        str(tmp),
                    ])
            if tmp.is_file() and tmp.stat().st_size >= 1024:
                tmp.replace(target)
                # 清理同规格旧指纹缓存，防止磁盘膨胀
                for old in poster_dir.glob(f"{video_path.stem}_{tag}_*.jpg"):
                    if old != target:
                        old.unlink(missing_ok=True)
                return target
        except Exception:
            return None
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return None


def _ensure_episode_backdrop(video_path: Path, *, duration_sec: float = 0.0) -> Path | None:
    """为影视站巨幕头图生成 1600x720 宽银幕电影剧照：
    - 横屏片直接高精裁剪铺满；
    - 竖屏 9:16 短剧自动抽取全片前/中/后三幕标志性画面拼成无缝三联宽银幕剧照，居中高亮主视觉、左右微暗烘托文字与浮窗剧单。
    """
    if not video_path.is_file():
        return None
    st = video_path.stat()
    poster_dir = video_path.parent / "_public_posters"
    poster_dir.mkdir(parents=True, exist_ok=True)
    target = poster_dir / f"{video_path.stem}_backdrop_v3_{st.st_mtime_ns}.jpg"
    if target.is_file() and target.stat().st_size > 4096:
        return target

    dur = float(duration_sec or 0.0)
    with _target_lock(str(target)):
        if target.is_file() and target.stat().st_size > 4096:
            return target
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        if dur <= 0.0:
            dur = float(vid.probe_duration(video_path, ff, fp) or 0.0)
        res = vid.probe_resolution(video_path, ff, fp) or (768, 1344)
        is_landscape = int(res[0] or 0) >= int(res[1] or 0)
        tmp = poster_dir / f".{target.name}.{threading.get_ident()}.tmp.jpg"
        try:
            with _MEDIA_GEN_SEM:
                if is_landscape:
                    t0 = min(3.0, max(0.3, dur * 0.18)) if dur > 1.0 else 0.2
                    vid.run([
                        ff, "-y", "-v", "error", "-threads", "2",
                        "-ss", f"{t0:.2f}", "-i", str(video_path),
                        "-an", "-sn", "-dn",
                        "-frames:v", "1",
                        "-vf", "scale=1600:720:force_original_aspect_ratio=increase:flags=lanczos,crop=1600:720",
                        "-q:v", "2",
                        str(tmp),
                    ])
                else:
                    # 左屏：片头开场（0.25s 无字幕）；中屏：核心人物正脸特写；右屏：高潮场景
                    # 保留原片自然明亮度与肤色通透感，零人工 vignette 暗角与重压暗，仅裁上方 70% 主体区避开字幕
                    t_left = min(0.35, max(0.08, dur * 0.02)) if dur > 1.0 else 0.10
                    t_center = min(2.4, max(0.6, dur * 0.14)) if dur > 2.0 else max(0.15, dur * 0.35)
                    t_right = max(t_center + 0.5, dur * 0.68) if dur > 4.0 else min(max(0.25, dur * 0.78), max(0.25, dur - 0.15))
                    fc = (
                        "[0:v]crop=iw:ih*0.70:0:0,scale=534:720:force_original_aspect_ratio=increase:flags=lanczos,"
                        "crop=534:720:(iw-534)/2:(ih-720)*0.18,setsar=1[p0];"
                        "[1:v]crop=iw:ih*0.70:0:0,scale=532:720:force_original_aspect_ratio=increase:flags=lanczos,"
                        "crop=532:720:(iw-532)/2:(ih-720)*0.18,setsar=1[p1];"
                        "[2:v]crop=iw:ih*0.70:0:0,scale=534:720:force_original_aspect_ratio=increase:flags=lanczos,"
                        "crop=534:720:(iw-534)/2:(ih-720)*0.18,setsar=1[p2];"
                        "[p0][p1][p2]hstack=inputs=3[out]"
                    )
                    vid.run([
                        ff, "-y", "-v", "error", "-threads", "2",
                        "-ss", f"{t_left:.2f}", "-i", str(video_path),
                        "-ss", f"{t_center:.2f}", "-i", str(video_path),
                        "-ss", f"{t_right:.2f}", "-i", str(video_path),
                        "-an", "-sn", "-dn",
                        "-filter_complex", fc,
                        "-map", "[out]", "-frames:v", "1", "-q:v", "2",
                        str(tmp),
                    ])
            if tmp.is_file() and tmp.stat().st_size >= 2048:
                tmp.replace(target)
                for old in poster_dir.glob(f"{video_path.stem}_backdrop_*.jpg"):
                    if old != target:
                        old.unlink(missing_ok=True)
                return target
        except Exception:
            return _ensure_episode_poster(video_path, size="hero", duration_sec=dur)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    return _ensure_episode_poster(video_path, size="hero", duration_sec=dur)


def create_public_router(srv: Any, studio: Any, stream_file_fn: Any) -> APIRouter:
    router = APIRouter(prefix="/api/public", tags=["public-theater"])
    cache_lock = threading.Lock()
    build_lock = threading.Lock()
    catalog_cache: dict[str, Any] = {"sig": "", "ts": 0.0, "payload": None, "refreshing": False}

    def _public_episode_meta(eid: str) -> tuple[dict[str, Any], dict[str, Any]]:
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj or str(proj.get("visibility") or "team") == "private":
            raise HTTPException(status_code=404, detail="该作品未公开上映")
        return proj, ep

    def _public_episode_and_video(eid: str) -> tuple[dict[str, Any], dict[str, Any], Path]:
        proj, ep = _public_episode_meta(eid)
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        src = resolve_episode_video(srv.root, proj, ep, last_task)
        if (not src or not src.is_file()) and hasattr(srv, "ensure_media_local"):
            slug_name = f"{proj['slug']}_{ep['slug']}"
            pulled = srv.ensure_media_local(f"films/{slug_name}/{slug_name}_final.mp4")
            if pulled is not None and pulled.is_file():
                src = pulled
        if not src or not src.is_file():
            raise HTTPException(status_code=404, detail="该剧集尚未完成成片")
        return proj, ep, src

    from filmkit.serve.screenings import register_public_screenings

    register_public_screenings(router, srv, studio, stream_file_fn, _compute_visitor_hash)

    def _attach_watch_stats(payload: dict[str, Any]) -> dict[str, Any]:
        """在缓存目录之上实时叠加轻量 SQLite 播放量、UV、完播率与热播分，保证播放量计数即时可见且不破坏目录缓存。"""
        try:
            stats_map = studio.get_public_watch_stats_map()
        except Exception:
            return payload
        ep_map = stats_map.get("by_episode") or {}
        proj_map = stats_map.get("by_project") or {}
        enriched_dramas: list[dict[str, Any]] = []
        total_views = 0
        for d in payload.get("dramas") or []:
            ps = proj_map.get(d["id"]) or {}
            d_views = int(ps.get("views_count") or 0)
            total_views += d_views
            eps_out: list[dict[str, Any]] = []
            for e in d.get("episodes") or []:
                es = ep_map.get(e["id"]) or {}
                eps_out.append({
                    **e,
                    "views_count": int(es.get("views_count") or 0),
                    "unique_viewers": int(es.get("unique_viewers") or 0),
                    "completion_rate": float(es.get("completion_rate") or 0.0),
                })
            enriched_dramas.append({
                **d,
                "views_count": d_views,
                "unique_viewers": int(ps.get("unique_viewers") or 0),
                "completion_rate": float(ps.get("completion_rate") or 0.0),
                "hot_score": float(ps.get("hot_score") or 0.0),
                "episodes": eps_out,
            })
        return {
            **payload,
            "total_views": total_views,
            "dramas": enriched_dramas,
        }

    def _db_signature() -> str:
        try:
            with studio._lock:
                row = studio._conn.execute(
                    "SELECT (SELECT COUNT(*) FROM projects), (SELECT COALESCE(MAX(updated_at),0) FROM projects), "
                    "(SELECT COUNT(*) FROM episodes), (SELECT COALESCE(MAX(updated_at),0) FROM episodes)"
                ).fetchone()
            q_sig = ""
            if getattr(srv, "store", None) is not None and hasattr(srv.store, "_conn"):
                try:
                    with srv.store._lock:
                        q_row = srv.store._conn.execute(
                            "SELECT COUNT(*), COALESCE(MAX(finished_at),0) FROM tasks WHERE status='succeeded'"
                        ).fetchone()
                    q_sig = "|".join(str(x) for x in (q_row or ()))
                except Exception:
                    q_sig = ""
            return "|".join(str(x) for x in (row or ())) + (f"|{q_sig}" if q_sig else "")
        except Exception:
            return str(time.time())

    def _build_catalog() -> dict[str, Any]:
        ff = vid.find_ffmpeg(None)
        fp = vid.find_ffprobe(ff)
        projects = studio.list_projects(user=None, with_counts=False)
        dramas: list[dict[str, Any]] = []
        total_episodes = 0

        for proj in projects:
            if str(proj.get("visibility") or "team") == "private":
                continue
            raw_eps = studio.list_episodes(proj["id"])
            ep_items: list[dict[str, Any]] = []
            story_by_ep_id: dict[str, str] = {}
            latest_video_mtime = float(proj.get("updated_at") or 0.0)

            for idx, ep in enumerate(raw_eps, 1):
                last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
                src = resolve_episode_video(srv.root, proj, ep, last_task)
                if not src or not src.is_file():
                    continue
                meta = _probe_public_meta(src, ff, fp)
                mtime = src.stat().st_mtime
                if mtime > latest_video_mtime:
                    latest_video_mtime = mtime
                slug_s = str(ep.get("slug") or f"ep{idx:02d}")
                raw_t = str(ep.get("title") or "")
                is_comp = _is_compilation_ep(slug_s, raw_t, len(raw_eps))
                ep_num = 9999 if is_comp else _extract_episode_num(slug_s, raw_t, idx)
                clean_title = _clean_public_title(raw_t, ep_num, is_compilation=is_comp)
                eid = str(ep["id"])
                story_by_ep_id[eid] = str(ep.get("story_text") or "").strip()
                ep_slug_full = f"{proj['slug']}_{slug_s}"
                ep_film_dir = (srv.root / "films" / ep_slug_full).resolve()
                cdn_hls_url = f"/api/public/episodes/{eid}/hls/master.m3u8"
                cdn_play_url = f"/api/public/episodes/{eid}/play"
                man_p = ep_film_dir / "_cdn_manifest.json"
                if man_p.is_file():
                    try:
                        if man_p.stat().st_mtime >= mtime:
                            man = json.loads(man_p.read_text(encoding="utf-8"))
                            pub = str(man.get("public_base_url") or "").strip().rstrip("/")
                            pref = str(man.get("prefix") or "").strip().strip("/")
                            if pub and pref:
                                cdn_hls_url = f"{pub}/{pref}/{ep_slug_full}/hls/master.m3u8?v={int(mtime)}"
                                mp4_k = str(man.get("mp4_key") or "").strip().lstrip("/")
                                if mp4_k:
                                    cdn_play_url = f"{pub}/{mp4_k}?v={int(mtime)}"
                    except Exception:
                        pass
                ep_items.append({
                    "id": eid,
                    "slug": slug_s,
                    "episode_num": ep_num,
                    "is_compilation": is_comp,
                    "badge_label": "合集" if is_comp else str(ep_num),
                    "title": clean_title,
                    "aspect": str(ep.get("aspect") or proj.get("aspect") or "vertical"),
                    "duration_sec": float(meta.get("duration_sec") or 0.0),
                    "width": int(meta.get("width") or 0),
                    "height": int(meta.get("height") or 0),
                    "updated_at": round(max(float(ep.get("updated_at") or 0.0), mtime), 1),
                    "poster_url": f"/api/public/episodes/{eid}/poster?size=card&v={int(mtime)}",
                    "hero_poster_url": f"/api/public/episodes/{eid}/poster?size=hero&v={int(mtime)}",
                    "backdrop_url": f"/api/public/episodes/{eid}/backdrop?v={int(mtime)}",
                    "play_url": cdn_play_url,
                    "hd_url": f"/api/public/episodes/{eid}/play?quality=hd",
                    "hls_url": cdn_hls_url,
                })

            if not ep_items:
                continue

            # 正片分集严格按自然集数升序且编号去重，完整合集版统一置尾并标「合集」
            ep_items.sort(key=lambda x: (1 if x["is_compilation"] else 0, int(x["episode_num"]), str(x["slug"])))
            used_nums: set[int] = set()
            next_seq = 1
            for item in ep_items:
                if item["is_compilation"]:
                    item["episode_num"] = 0
                    item["badge_label"] = "合集"
                    continue
                n_val = int(item["episode_num"])
                if n_val <= 0 or n_val in used_nums:
                    while next_seq in used_nums:
                        next_seq += 1
                    n_val = next_seq
                used_nums.add(n_val)
                item["episode_num"] = n_val
                item["badge_label"] = str(n_val)
                next_seq = max(next_seq, n_val + 1)

            # 仅按排序后的首集提取干净简介，杜绝合集制片备注或尾集剧透污染首页
            first_story = ""
            for item in ep_items:
                if item["is_compilation"]:
                    continue
                cand_st = story_by_ep_id.get(item["id"], "")
                if cand_st and not _INTERNAL_NOTE_RE.search(cand_st):
                    first_story = cand_st
                    break

            regular_eps = [e for e in ep_items if not e["is_compilation"]]
            total_episodes += len(ep_items)
            category = _classify_category(proj)
            lead_ep = regular_eps[0] if regular_eps else ep_items[0]
            total_dur = round(sum(float(e["duration_sec"] or 0.0) for e in (regular_eps or ep_items)), 1)
            dramas.append({
                "id": str(proj["id"]),
                "slug": str(proj.get("slug") or proj["id"]),
                "name": str(proj.get("name") or "未命名短剧").strip(),
                "category": category,
                "aspect": str(proj.get("aspect") or lead_ep["aspect"] or "vertical"),
                "synopsis": _extract_synopsis(proj, [e["title"] for e in (regular_eps or ep_items)], first_story),
                "episode_count": len(regular_eps) if regular_eps else len(ep_items),
                "total_duration_sec": total_dur,
                "updated_at": round(latest_video_mtime, 1),
                "featured_episode_id": lead_ep["id"],
                "poster_url": lead_ep["poster_url"],
                "hero_poster_url": lead_ep["hero_poster_url"],
                "backdrop_url": lead_ep["backdrop_url"],
                "preview_posters": [e["poster_url"] for e in ep_items[:4]],
                "episodes": ep_items,
            })

        # 主推排序：优先长篇连载旗舰剧集（如《悬泉置》多集连播），其次按最新更新倒序
        dramas.sort(
            key=lambda d: (
                1 if int(d["episode_count"]) >= 3 else 0,
                int(d["episode_count"]) if int(d["episode_count"]) >= 3 else 0,
                float(d["updated_at"]),
            ),
            reverse=True,
        )
        categories_present = [c for c in _CATEGORY_ORDER if c == "全部" or any(d["category"] == c for d in dramas)]
        return {
            "brand": "原帧影视",
            "total_dramas": len(dramas),
            "total_episodes": total_episodes,
            "categories": categories_present,
            "featured_ids": [d["id"] for d in dramas[:7]],
            "dramas": dramas,
        }

    def _refresh_catalog_locked(sig: str) -> dict[str, Any]:
        with build_lock:
            payload = _build_catalog()
            with cache_lock:
                catalog_cache["sig"] = sig
                catalog_cache["ts"] = time.monotonic()
                catalog_cache["payload"] = payload
                catalog_cache["refreshing"] = False
            return payload

    def _spawn_background_refresh(sig: str) -> None:
        def _run() -> None:
            try:
                _refresh_catalog_locked(sig)
            except Exception:
                with cache_lock:
                    catalog_cache["refreshing"] = False

        threading.Thread(target=_run, daemon=True, name="public-catalog-refresh").start()

    def _startup_prewarm() -> None:
        # 延迟 1.5s 后台预热目录与缺失海报/巨幕，确保访客零等待且不影响单测快速启停
        time.sleep(1.5)
        if getattr(srv, "_stopping", False):
            return
        # 多副本单活选主：仅由夺得 PostgreSQL Advisory Lock 的主副本执行重量级海报预热与 R2 HLS 转码同步
        coord = getattr(srv, "coordinator", None)
        if coord is not None and hasattr(coord, "try_acquire_leader"):
            if not coord.try_acquire_leader("prewarm_cdn"):
                try:
                    _refresh_catalog_locked(_db_signature())
                except Exception:
                    pass
                return
        try:
            payload = _refresh_catalog_locked(_db_signature())
            for d in (payload.get("dramas") or [])[:40]:
                if getattr(srv, "_stopping", False):
                    return
                eid = str(d.get("featured_episode_id") or "")
                if not eid:
                    continue
                try:
                    _p, _e, src = _public_episode_and_video(eid)
                    _ensure_episode_poster(src, size="card")
                    if d["id"] in set(payload.get("featured_ids") or []):
                        _ensure_episode_backdrop(src)
                except Exception:
                    continue
            # 若环境或设置已配置对象存储 CDN (如 Cloudflare R2)，后台温和补齐缺失/过期的 ABR HLS + R2 同步
            try:
                st_cfg = studio.get_settings()
                if media_cdn.S3Config.from_settings(st_cfg) is not None:
                    ff = vid.find_ffmpeg(None)
                    synced_any = False
                    for d in payload.get("dramas") or []:
                        for ep_item in d.get("episodes") or []:
                            if getattr(srv, "_stopping", False):
                                return
                            eid = str(ep_item.get("id") or "")
                            if not eid:
                                continue
                            try:
                                proj_d, ep_d, src_d = _public_episode_and_video(eid)
                                slug_d = f"{proj_d['slug']}_{ep_d['slug']}"
                                man_d = (srv.root / "films" / slug_d / "_cdn_manifest.json").resolve()
                                if man_d.is_file() and man_d.stat().st_mtime >= src_d.stat().st_mtime:
                                    continue
                                media_cdn.sync_episode_to_cdn(srv.root, proj_d, ep_d, src_d, st_cfg, ffmpeg=ff)
                                synced_any = True
                            except Exception:
                                continue
                    if synced_any and not getattr(srv, "_stopping", False):
                        _refresh_catalog_locked(_db_signature())
            except Exception:
                pass
        except Exception:
            pass

    threading.Thread(target=_startup_prewarm, daemon=True, name="public-catalog-prewarm").start()

    @router.get("/catalog")
    def public_catalog():
        sig = _db_signature()
        now = time.monotonic()
        with cache_lock:
            cached = catalog_cache["payload"]
            if cached is not None:
                is_fresh = catalog_cache["sig"] == sig and (now - catalog_cache["ts"]) < 20.0
                if is_fresh:
                    return _attach_watch_stats(cached)
                # 仅在过期或新剧集落盘时异步刷新：若已有完整旧缓存且仅因 TTL 过期，先秒返旧数据零阻塞；
                # 若数据库签名已变化（如刚发布新剧/切私密），则同步 singleflight 刷新确保可见性与权限即时一致
                if catalog_cache["sig"] == sig:
                    if not catalog_cache["refreshing"]:
                        catalog_cache["refreshing"] = True
                        _spawn_background_refresh(sig)
                    return _attach_watch_stats(cached)
        return _attach_watch_stats(_refresh_catalog_locked(sig))

    @router.post("/episodes/{eid}/view")
    def public_episode_record_view(eid: str, request: Request, body: PublicWatchViewReq | None = None):
        proj, ep = _public_episode_meta(eid)
        vhash = _compute_visitor_hash(request, body.visitor_id if body else "")
        dev = _classify_device_type(request.headers.get("user-agent") or "")
        ref = (body.referrer if body and body.referrer else request.headers.get("referer") or "")[:200]
        return studio.record_watch_view(
            project_id=str(proj["id"]),
            episode_id=str(ep["id"]),
            visitor_hash=vhash,
            device_type=dev,
            referrer=ref,
        )

    @router.post("/episodes/{eid}/progress")
    def public_episode_record_progress(eid: str, request: Request, body: PublicWatchProgressReq):
        proj, ep = _public_episode_meta(eid)
        vhash = _compute_visitor_hash(request, body.visitor_id)
        dev = _classify_device_type(request.headers.get("user-agent") or "")
        return studio.record_watch_progress(
            project_id=str(proj["id"]),
            episode_id=str(ep["id"]),
            visitor_hash=vhash,
            watched_sec=body.watched_sec,
            duration_sec=body.duration_sec,
            pct=body.pct,
            continued_next=body.continued_next,
            device_type=dev,
        )

    @router.get("/dramas/{slug_or_id}")
    def public_drama_detail(slug_or_id: str):
        cat = public_catalog()
        needle = str(slug_or_id or "").strip()
        for d in cat["dramas"]:
            if d["id"] == needle or d["slug"] == needle:
                return {"drama": d}
        raise HTTPException(status_code=404, detail="短剧不存在或未公开上映")

    @router.get("/episodes/{eid}/poster")
    def public_episode_poster(eid: str, size: str = Query("card")):
        _proj, _ep, src = _public_episode_and_video(eid)
        poster = _ensure_episode_poster(src, size=("hero" if size == "hero" else "card"))
        if not poster or not poster.is_file():
            raise HTTPException(status_code=404, detail="封面生成失败")
        st = poster.stat()
        etag = f'W/"{st.st_mtime_ns:x}-{st.st_size:x}"'
        return FileResponse(
            str(poster),
            media_type="image/jpeg",
            headers={
                "Cache-Control": "public, max-age=86400, stale-while-revalidate=604800",
                "ETag": etag,
            },
        )

    @router.get("/episodes/{eid}/backdrop")
    def public_episode_backdrop(eid: str):
        _proj, _ep, src = _public_episode_and_video(eid)
        backdrop = _ensure_episode_backdrop(src)
        if not backdrop or not backdrop.is_file():
            raise HTTPException(status_code=404, detail="巨幕剧照生成失败")
        st = backdrop.stat()
        etag = f'W/"{st.st_mtime_ns:x}-{st.st_size:x}"'
        return FileResponse(
            str(backdrop),
            media_type="image/jpeg",
            headers={
                "Cache-Control": "public, max-age=86400, stale-while-revalidate=604800",
                "ETag": etag,
            },
        )

    @router.api_route("/episodes/{eid}/play", methods=["GET", "HEAD"])
    def public_episode_play(request: Request, eid: str, quality: str = Query("auto")):
        proj, ep, src = _public_episode_and_video(eid)
        slug = f"{proj['slug']}_{ep['slug']}"
        man_p = (srv.root / "films" / slug / "_cdn_manifest.json").resolve()
        if quality != "hd" and man_p.is_file():
            try:
                man = json.loads(man_p.read_text(encoding="utf-8"))
                mp4_u = str(man.get("mp4_url") or "").strip()
                raw_synced = man.get("synced_at")
                synced_at = 0.0
                if isinstance(raw_synced, (int, float)):
                    synced_at = float(raw_synced)
                elif isinstance(raw_synced, str) and raw_synced.strip():
                    s_val = raw_synced.strip()
                    try:
                        synced_at = float(s_val)
                    except ValueError:
                        from datetime import datetime as _dt
                        synced_at = _dt.fromisoformat(s_val.replace("Z", "+00:00")).timestamp()
                has_pub_domain = bool(str(man.get("public_base_url") or "").strip())
                # 私有桶预签名链接默认 24h 过期：仅在有效期内（<=22h）且清单不早于当前成片时才 302 跳转，否则自动走本地流
                is_fresh_cdn = man_p.stat().st_mtime >= src.stat().st_mtime and (
                    has_pub_domain or (synced_at > 0 and (time.time() - synced_at) < 79200)
                )
                if mp4_u and is_fresh_cdn:
                    return RedirectResponse(url=mp4_u, status_code=302)
            except Exception:
                pass
        target = src
        if quality != "hd":
            ready = ensure_stream_copy(src)
            if ready and ready.is_file():
                target = ready
        return stream_file_fn(request, target, "video/mp4")

    @router.api_route("/episodes/{eid}/hls/{asset_name}", methods=["GET", "HEAD"])
    def public_episode_hls(eid: str, asset_name: str):
        if not _SAFE_HLS_NAME.match(asset_name):
            raise HTTPException(status_code=400, detail="非法 HLS 文件名")
        proj, ep, src = _public_episode_and_video(eid)
        slug = f"{proj['slug']}_{ep['slug']}"
        film_dir = (srv.root / "films" / slug).resolve()
        cdn_manifest_p = film_dir / "_cdn_manifest.json"
        if cdn_manifest_p.is_file():
            try:
                if cdn_manifest_p.stat().st_mtime >= src.stat().st_mtime:
                    man = json.loads(cdn_manifest_p.read_text(encoding="utf-8"))
                    pub = str(man.get("public_base_url") or "").strip().rstrip("/")
                    if pub and man.get("prefix"):
                        return RedirectResponse(url=f"{pub}/{man['prefix']}/{slug}/hls/{asset_name}", status_code=302)
            except Exception:
                pass
        hls_dir = film_dir / "_hls"
        ff = vid.find_ffmpeg(None)
        media_cdn.ensure_hls_stream(ff, src, hls_dir)
        target = hls_dir / asset_name
        if not target.is_file():
            raise HTTPException(status_code=404, detail="HLS 分片不存在")
        ctype = "application/vnd.apple.mpegurl" if asset_name.endswith(".m3u8") else "video/mp2t"
        cache_hdr = "public, max-age=31536000, immutable" if asset_name.endswith(".ts") else "public, max-age=15"
        return FileResponse(str(target), media_type=ctype, headers={"Cache-Control": cache_hdr})

    return router
