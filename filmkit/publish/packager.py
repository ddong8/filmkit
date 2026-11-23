"""多平台视频分发包装引擎：
- 自动解析剧集成片 MP4
- 抽取 3 张高清晰度候选封面
- FFmpeg `-c copy` 无损差异化封装（为每个平台生成独立 SHA-256 / MD5，防跨平台搬运限流）
- LLM 生成各平台差异化标题/简介/话题（离线自动回退高质量规则文案）
- 打包全平台可下载 ZIP（兼容第三方分发客户端或手工兜底）
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from filmkit import video as vid

PLATFORM_ORDER = [
    "weixin_channels",
    "douyin",
    "xiaohongshu",
    "kuaishou",
    "bilibili",
    "youtube",
]

PLATFORMS: dict[str, dict[str, Any]] = {
    "weixin_channels": {
        "id": "weixin_channels",
        "name": "微信视频号",
        "adapter": "playwright",
        "login_url": "https://channels.weixin.qq.com/platform/login",
        "upload_url": "https://channels.weixin.qq.com/platform/post/create",
        "max_title": 30,
        "max_desc": 1000,
        "max_tags": 5,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": "完整独立微电影视角、情感共鸣与现实话题，避免「第X集/追更/合集」等易触发短剧组件误判的词",
    },
    "douyin": {
        "id": "douyin",
        "name": "抖音",
        "adapter": "playwright",
        "login_url": "https://creator.douyin.com/",
        "upload_url": "https://creator.douyin.com/creator-micro/content/upload",
        "max_title": 30,
        "max_desc": 1000,
        "max_tags": 5,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": "前 3 秒冲突钩子标题 + 紧凑高能剧情摘要 + 3~5 个高热剧情标签",
    },
    "xiaohongshu": {
        "id": "xiaohongshu",
        "name": "小红书",
        "adapter": "playwright",
        "login_url": "https://creator.xiaohongshu.com/login",
        "upload_url": "https://creator.xiaohongshu.com/publish/publish?from=menu&target=video",
        "max_title": 20,
        "max_desc": 1000,
        "max_tags": 8,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": "20字以内情绪共鸣短标题 + 真诚讨论式结尾提问 + 5~8 个垂直细分话题",
    },
    "kuaishou": {
        "id": "kuaishou",
        "name": "快手",
        "adapter": "playwright",
        "login_url": "https://cp.kuaishou.com/profile",
        "upload_url": "https://cp.kuaishou.com/article/publish/video",
        "max_title": 30,
        "max_desc": 500,
        "max_tags": 4,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": "接地气直给反转标题 + 爽点一目了然的简明文案",
    },
    "bilibili": {
        "id": "bilibili",
        "name": "B站",
        "adapter": "biliup",
        "login_url": "https://passport.bilibili.com/login",
        "upload_url": "https://member.bilibili.com/platform/upload/video/frame",
        "max_title": 80,
        "max_desc": 2000,
        "max_tags": 10,
        "supports_draft": False,
        "supports_schedule": True,
        "style_hint": "完整剧情向/AI原创微电影标题 + 清晰故事梗概 + 影视短片与AI创作分区标签",
    },
    "youtube": {
        "id": "youtube",
        "name": "YouTube Shorts",
        "adapter": "youtube_api",
        "login_url": "https://studio.youtube.com",
        "upload_url": "https://www.googleapis.com/upload/youtube/v3/videos",
        "max_title": 100,
        "max_desc": 5000,
        "max_tags": 10,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": "吸睛剧情标题 + 简短简介 + #Shorts 话题",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def resolve_episode_video(
    root: Path,
    proj: dict[str, Any],
    ep: dict[str, Any],
    last_task: dict[str, Any] | None = None,
) -> Path | None:
    """按优先级查找剧集已落盘的成片 MP4。"""
    root = Path(root)
    candidates: list[Path] = []
    if last_task and last_task.get("final_output"):
        p = Path(str(last_task["final_output"]))
        candidates.append(p if p.is_absolute() else (root / p))
    slug_name = f"{proj.get('slug', '')}_{ep.get('slug', '')}".strip("_")
    if slug_name:
        candidates.append(root / "films" / slug_name / f"{slug_name}_final.mp4")
        candidates.append(root / "films" / slug_name / f"{slug_name}_clean_film_nosr.mp4")
        candidates.append(root / "films" / slug_name / f"{slug_name}_full_movie_nosr.mp4")
    ep_slug = (ep.get("slug") or "").strip()
    if ep_slug:
        candidates.append(root / "films" / ep_slug / f"{ep_slug}_final.mp4")
    for c in candidates:
        try:
            rp = c.resolve()
            if rp.is_file() and rp.stat().st_size > 20_000:
                return rp
        except OSError:
            continue
    return None


def extract_cover_candidates(
    video_path: Path,
    out_dir: Path,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    count: int = 3,
) -> list[Path]:
    """从成片前/中/后三段自动抽取清晰关键帧作为封面候选。"""
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    ffprobe = ffprobe or vid.find_ffprobe(ffmpeg)
    video_path = Path(video_path)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dur = max(1.0, float(vid.probe_duration(video_path, ffmpeg, ffprobe) or 3.0))
    ratios = [0.12, 0.45, 0.78] if count == 3 else [i / float(count + 1) for i in range(1, count + 1)]
    covers: list[Path] = []
    for idx, r in enumerate(ratios[:count], 1):
        ts = max(0.1, min(dur - 0.2, dur * r))
        dst = out_dir / f"cover_{idx:02d}.jpg"
        try:
            vid.run([
                ffmpeg, "-y", "-v", "error",
                "-ss", f"{ts:.3f}", "-i", str(video_path),
                "-frames:v", "1", "-q:v", "2", str(dst),
            ])
        except vid.FFmpegError:
            continue
        if dst.is_file() and dst.stat().st_size > 1024:
            covers.append(dst)
    return covers


def dedup_remux_video(
    src_video: Path,
    dst_video: Path,
    platform_id: str,
    episode_slug: str,
    *,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    enable_dedup: bool = True,
) -> dict[str, Any]:
    """为指定平台做无损流复制重封（-c copy），写入平台专属容器元数据确保各平台文件 SHA-256 独立且零画质损失。"""
    import shutil

    src_video = Path(src_video)
    dst_video = Path(dst_video)
    dst_video.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = ffmpeg or vid.find_ffmpeg(None)
    ffprobe = ffprobe or vid.find_ffprobe(ffmpeg)

    if not enable_dedup:
        if src_video.resolve() != dst_video.resolve():
            shutil.copy2(src_video, dst_video)
    else:
        nonce = hashlib.sha256(f"{platform_id}:{episode_slug}:{int(time.time())}".encode("utf-8")).hexdigest()[:12]
        ts_offset = (sum(ord(ch) for ch in platform_id) % 47) + 3
        iso_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - ts_offset * 60))
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(src_video),
            "-map", "0:v:0", "-map", "0:a?",
            "-c", "copy",
            "-metadata", f"title={episode_slug}_{platform_id}",
            "-metadata", f"comment=filmkit:{platform_id}:{nonce}",
            "-metadata", f"creation_time={iso_time}",
            "-movflags", "+faststart",
            str(dst_video),
        ])

    return {
        "path": str(dst_video),
        "size_bytes": dst_video.stat().st_size,
        "sha256": sha256_file(dst_video),
        "duration": round(float(vid.probe_duration(dst_video, ffmpeg, ffprobe) or 0.0), 2),
    }


def _clean_tags(raw: Any, max_tags: int) -> list[str]:
    if isinstance(raw, str):
        items = re.split(r"[,，#\s]+", raw)
    elif isinstance(raw, list):
        items = [str(x) for x in raw]
    else:
        items = []
    out: list[str] = []
    for t in items:
        s = re.sub(r"^[#\s]+|[#\s]+$", "", t).strip()
        if s and s not in out:
            out.append(s[:20])
        if len(out) >= max_tags:
            break
    return out


def _fallback_platform_copy(
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    platforms: list[str],
) -> dict[str, dict[str, Any]]:
    """无 LLM 密钥或网关超时时的差异化高质量兜底文案（避免各平台标题文案完全一致）。"""
    proj_name = (proj.get("name") or "原创微电影").strip()
    ep_title = (ep.get("title") or "").strip()
    story = (ep.get("story_text") or "").strip()
    lines = [
        vid.strip_speaker_prefix(str(s.get("dialogue") or ""))
        for s in shots
        if (s.get("dialogue") or "").strip()
    ]
    hook_line = next((ln for ln in lines if len(ln) >= 8), story[:45] or proj_name)
    hook_short = hook_line[:24].rstrip("，。！？,.;")
    summary = story[:140] if story else " ".join(lines[:3])[:140]

    # 视频号自动清理易触发短剧组件误判的分集字眼
    clean_proj = re.sub(r"第\s*\d+\s*集", "", f"{proj_name} {ep_title}").strip() or proj_name
    templates: dict[str, dict[str, Any]] = {
        "weixin_channels": {
            "title": f"{clean_proj[:20]}：{hook_short[:12]}"[:30],
            "description": f"{summary}\n一口气看完完整故事结局，欢迎在评论区聊聊你的看法。",
            "tags": ["原创微电影", "人性故事", "反转剧情", "家庭情感", "好剧推荐"],
        },
        "douyin": {
            "title": f"「{hook_short[:18]}」结局太解气！"[:30],
            "description": f"{summary}\n看到最后一步反转，你猜到了吗？",
            "tags": ["高能反转", "原创剧情", "影视微电影", "现实题材"],
        },
        "xiaohongshu": {
            "title": f"{hook_short[:16]}｜后劲好大"[:20],
            "description": f"{summary}\n如果是你遇到这种情况，会怎么选？评论区聊聊。",
            "tags": ["原创短片", "剧情反转", "人间清醒", "微电影推荐", "情感共鸣", "职场与家庭"],
        },
        "kuaishou": {
            "title": f"{hook_short[:20]}，最后全员沉默！"[:30],
            "description": f"{summary}\n完整版一次性播完，真实又解气。",
            "tags": ["反转故事", "原创微电影", "真实剧情", "推荐"],
        },
        "bilibili": {
            "title": f"【原创微电影】{proj_name}｜{hook_short}"[:80],
            "description": f"作品：{proj_name} {ep_title}\n剧情简介：{summary}\n本片由 AI 影视流水线制作，一次完整呈现全篇结局。",
            "tags": ["微电影", "AI短片", "原创剧情", "反转", "悬疑情感"],
        },
        "youtube": {
            "title": f"{proj_name} - {hook_short} #Shorts"[:100],
            "description": f"{summary}\n#Shorts #ShortFilm #Drama",
            "tags": ["Shorts", "ShortFilm", "Drama", "AIStory"],
        },
    }
    result: dict[str, dict[str, Any]] = {}
    for pid in platforms:
        meta = PLATFORMS.get(pid)
        if not meta:
            continue
        tpl = templates.get(pid) or templates["douyin"]
        result[pid] = {
            "title": str(tpl["title"])[: meta["max_title"]],
            "description": str(tpl["description"])[: meta["max_desc"]],
            "tags": _clean_tags(tpl["tags"], meta["max_tags"]),
            "source": "rule_fallback",
        }
    return result


def generate_platform_copy(
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    platforms: list[str],
    settings: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """调用已配置 LLM 为勾选的每个平台生成差异化标题/简介/标签；网关不可用时安全回退规则模板。"""
    valid_platforms = [p for p in platforms if p in PLATFORMS]
    if not valid_platforms:
        return {}
    fallback = _fallback_platform_copy(proj, ep, shots, valid_platforms)

    lines_preview = "\n".join(
        f"- 镜{i}: {vid.strip_speaker_prefix(str(s.get('dialogue') or ''))}"
        for i, s in enumerate(shots[:12], 1)
        if (s.get("dialogue") or "").strip()
    )
    plat_specs = "\n".join(
        f"- `{pid}` ({PLATFORMS[pid]['name']}): 标题<={PLATFORMS[pid]['max_title']}字，标签<={PLATFORMS[pid]['max_tags']}个，风格要求：{PLATFORMS[pid]['style_hint']}"
        for pid in valid_platforms
    )
    prompt = (
        "你是资深短视频与微电影多平台宣发总监。请为下面这部原创视频，针对每个目标平台生成**完全差异化**的标题、简介和话题标签（绝不能跨平台照抄同一文案，防止算法判定同质化搬运）。\n"
        f"项目名：{proj.get('name', '')}\n"
        f"剧集名：{ep.get('title', '')}\n"
        f"剧情梗概：{(ep.get('story_text') or '')[:600]}\n"
        f"核心台词摘录：\n{lines_preview[:900]}\n\n"
        f"目标平台规格：\n{plat_specs}\n\n"
        "请严格仅输出一个 JSON 对象，key 为平台 ID，每个值包含 `title`(字符串)、`description`(字符串)、`tags`(字符串数组，不含 # 号)。不要输出任何额外说明或 Markdown 以外的文字。"
    )

    parsed: dict[str, Any] | None = None
    try:
        from filmkit.serve import engines
        provider = (settings.get("llm_provider") or "gemini").strip()
        if provider == "openai_compat" and settings.get("llm_base_url") and settings.get("llm_api_key"):
            _, parsed = engines._call_openai_compat_storyboard(prompt, settings)
        else:
            from scripts import gen_storyboard as gs
            key = gs._api_key()
            if key:
                explicit_model = (settings.get("gemini_model") or "").strip() or None
                models = gs.rank_gemini_models(key, explicit_model)
                model_name = models[0] if models else "gemini-2.5-flash"
                url = f"{gs.API_ROOT}/models/{model_name}:generateContent"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
                }
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "x-goog-api-key": key},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = (
                    ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}]
                )[0].get("text") or ""
                if txt.strip():
                    parsed = engines._extract_json_block(txt)
    except Exception:
        parsed = None

    if not isinstance(parsed, dict):
        return fallback

    out: dict[str, dict[str, Any]] = {}
    for pid in valid_platforms:
        meta = PLATFORMS[pid]
        raw = parsed.get(pid)
        if not isinstance(raw, dict):
            out[pid] = fallback[pid]
            continue
        title = str(raw.get("title") or fallback[pid]["title"]).strip()[: meta["max_title"]]
        desc = str(raw.get("description") or fallback[pid]["description"]).strip()[: meta["max_desc"]]
        tags = _clean_tags(raw.get("tags"), meta["max_tags"]) or fallback[pid]["tags"]
        out[pid] = {
            "title": title,
            "description": desc,
            "tags": tags,
            "source": "llm",
        }
    return out


def build_publish_zip(
    root: Path,
    jobs: list[dict[str, Any]],
    zip_path: Path,
) -> Path:
    """将各平台差异化 MP4、封面与文案汇总打包为 ZIP，支持一键下载或导入蚁小二/易媒助手等客户端。"""
    root = Path(root)
    zip_path = Path(zip_path)
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as zf:
        for job in jobs:
            pid = job["platform"]
            plat_name = (PLATFORMS.get(pid) or {}).get("name", pid)
            folder = f"{pid}"
            tags = list(job.get("tags") or [])
            tags_str = " ".join(f"#{t}" for t in tags)
            copy_txt = (
                f"平台：{plat_name} ({pid})\n"
                f"模式：{job.get('mode', 'draft')}\n"
                f"标题：{job.get('title', '')}\n"
                f"话题：{tags_str}\n"
                f"定时：{job.get('scheduled_at') or '立即/手动确认'}\n"
                f"视频 SHA-256：{job.get('video_sha256', '')}\n\n"
                f"简介正文：\n{job.get('description', '')}\n"
            )
            zf.writestr(f"{folder}/copy.txt", copy_txt.encode("utf-8"))
            entry = {
                "job_id": job["id"],
                "platform": pid,
                "platform_name": plat_name,
                "title": job.get("title", ""),
                "description": job.get("description", ""),
                "tags": tags,
                "scheduled_at": job.get("scheduled_at") or "",
                "video_sha256": job.get("video_sha256") or "",
                "files": {"copy": f"{folder}/copy.txt"},
            }
            vrel = (job.get("video_path") or "").strip()
            if vrel:
                vabs = Path(vrel) if Path(vrel).is_absolute() else (root / vrel.lstrip("/")).resolve()
                if vabs.is_file():
                    arc_v = f"{folder}/{vabs.name}"
                    zf.write(vabs, arc_v)
                    entry["files"]["video"] = arc_v
            crel = (job.get("cover_path") or "").strip()
            if crel:
                cabs = Path(crel) if Path(crel).is_absolute() else (root / crel.lstrip("/")).resolve()
                if cabs.is_file():
                    arc_c = f"{folder}/{cabs.name}"
                    zf.write(cabs, arc_c)
                    entry["files"]["cover"] = arc_c
            manifest.append(entry)
        zf.writestr("manifest.json", json.dumps({"platforms": manifest}, ensure_ascii=False, indent=2).encode("utf-8"))
    return zip_path
