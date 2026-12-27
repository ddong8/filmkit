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
    "tiktok",
]

PLATFORMS: dict[str, dict[str, Any]] = {
    "weixin_channels": {
        "id": "weixin_channels",
        "name": "微信视频号",
        "adapter": "playwright",
        "login_url": "https://channels.weixin.qq.com/platform",
        "upload_url": "https://channels.weixin.qq.com/platform/post/create",
        "max_title": 30,
        "max_desc": 1000,
        "max_tags": 3,
        "supports_draft": True,
        "supports_schedule": True,
        "style_hint": (
            "1-2分钟中国日常爆梗/生活搞笑反转口吻（彻底去短剧化），短标题 10-16 字且为一整句完整吸睛笑点，"
            "正文必须清晰交代这是一条单集完整生活搞笑段子（含开头冲突与反转结局，避免被视频号机审误判为不完整短剧切片），"
            "严禁套用「看到最后你有什么感触」「欢迎在评论区聊聊」等泛化营销话术；"
            "严禁出现「短剧/微短剧/好剧/剧情/反转剧情/微电影/第X集/追更/合集/大结局/工厂」等易触发视频号短剧组件限流的词；"
            "话题标签最多 3 个，仅限生活日常/搞笑反转/AI影像等非短剧类垂直词"
        ),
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
    "tiktok": {
        "id": "tiktok",
        "name": "TikTok",
        "adapter": "tiktok_api",
        "login_url": "https://www.tiktok.com/tiktokstudio/upload",
        "upload_url": "https://open.tiktokapis.com/v2/post/publish/video/init/",
        "max_title": 150,
        "max_desc": 2200,
        "max_tags": 8,
        "supports_draft": True,
        "supports_schedule": False,
        "style_hint": "强开场冲突钩子短句（支持中英双语）+ 紧扣竖屏短剧/微电影海外标签 (#ShortDrama #VerticalDrama #FYP)",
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
        # 彻底清空上游工程元数据（绝不写入 filmkit / ep01 / 平台标识），仅用各平台差异化中性拍摄时间戳保证跨平台 SHA-256 严格唯一
        plat_seed = int(hashlib.sha256(f"{platform_id}:{episode_slug}".encode("utf-8")).hexdigest()[:6], 16)
        sec_offset = 180 + (plat_seed % 7200)
        iso_time = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - sec_offset))
        vid.run([
            ffmpeg, "-y", "-v", "error",
            "-i", str(src_video),
            "-map", "0:v:0", "-map", "0:a?",
            "-map_metadata", "-1",
            "-c", "copy",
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


# 微信视频号强风控高敏词（命中极易被机审归类为“未通过官方合规短剧组件承载”而限流）
WEIXIN_FORBIDDEN_TAG_SUBSTRINGS: tuple[str, ...] = (
    "短剧",
    "微短剧",
    "好剧",
    "剧情",
    "剧集",
    "热剧",
    "爆剧",
    "追剧",
    "追更",
    "微电影",
    "大结局",
    "合集",
    "工厂",
    "切片",
    "推剧",
)
WEIXIN_SAFE_FALLBACK_TAGS: tuple[str, ...] = ("生活日常", "搞笑反转", "AI影像")

_INTERNAL_BUILD_NOISE_RE = re.compile(
    r"(?:[（(][^）)]*(?:nosr|1080p|576p|720p|无分集|视频号纯净版|纯净版|母版|完整版)[^）)]*[）)])"
    r"|(?:\d+\s*分(?:\s*\d+\s*秒|半)?\s*完整(?:微电影|短片|成片)?(?:母版|版)?)"
    r"|(?:完整微电影(?:母版|版)?|视频号纯净版|纯净电影版|微电影母版|母版)"
    r"|(?:\b(?:nosr|1080p|576p|full_movie|clean_film)\b)",
    re.IGNORECASE,
)
_WEIXIN_TEXT_DRAMA_RE = re.compile(
    r"(?:第\s*\d+\s*[集话期章节])"
    r"|(?:开源短剧工厂|微短剧|短剧|好剧推荐|反转剧情|热剧|爆剧|追剧|追更|微电影|大结局|未完待续|下集更精彩|合集)",
    re.IGNORECASE,
)


def _strip_internal_build_noise(text: str) -> str:
    s = _INTERNAL_BUILD_NOISE_RE.sub(" ", str(text or ""))
    s = re.sub(r"[\s·|/｜\-_:：]+", " ", s).strip()
    return s


def _is_weixin_forbidden_tag(tag: str) -> bool:
    t = str(tag or "").strip()
    if not t:
        return True
    if re.search(r"第\s*\d+\s*[集话期]", t):
        return True
    if any(bad in t for bad in WEIXIN_FORBIDDEN_TAG_SUBSTRINGS):
        return True
    return False


def sanitize_weixin_copy(
    title: str,
    description: str,
    tags: Any,
    *,
    fallback_title: str = "",
    max_title: int | None = None,
    max_desc: int | None = None,
    max_tags: int | None = None,
    ensure_complete_ending: bool = True,
) -> tuple[str, str, list[str], list[str]]:
    """清洗微信视频号标题/简介/话题：去除内部构建词与短剧高敏触发词，返回 (title, desc, tags, removed_tags)。"""
    meta = PLATFORMS["weixin_channels"]
    t_lim = max_title if max_title is not None else int(meta["max_title"])
    d_lim = max_desc if max_desc is not None else int(meta["max_desc"])
    tag_lim = max_tags if max_tags is not None else int(meta["max_tags"])

    def _clean_text(val: str) -> str:
        s = _INTERNAL_BUILD_NOISE_RE.sub("", str(val or ""))
        s = _WEIXIN_TEXT_DRAMA_RE.sub("", s)
        # 清理文案正文中内联写死的高敏 #标签
        s = re.sub(r"#[^\s#]+", lambda m: "" if _is_weixin_forbidden_tag(m.group(0)[1:]) else m.group(0), s)
        s = re.sub(r"[ \t]{2,}", " ", s)
        s = re.sub(r"\n{3,}", "\n\n", s)
        return s.strip(" ：:，,。·|-")

    clean_title = _clean_text(title)
    if not clean_title and fallback_title:
        clean_title = _clean_text(fallback_title)
    clean_title = clean_title[:t_lim].strip()

    clean_desc = _clean_text(description)[:d_lim].strip()
    if ensure_complete_ending and "完整" not in clean_desc:
        suffix = "全篇完整结局一次看完。"
        if clean_desc:
            keep_len = max(0, d_lim - len(suffix) - 1)
            clean_desc = (clean_desc[:keep_len].rstrip() + "\n" + suffix).strip()
        else:
            clean_desc = suffix[:d_lim]

    raw_tags = _clean_tags(tags, max_tags=20)
    kept: list[str] = []
    removed: list[str] = []
    for t in raw_tags:
        if _is_weixin_forbidden_tag(t):
            removed.append(t)
            continue
        # 单独的 #AI 无具体垂类指向，统一规范为更垂直的 #AI影像（仍须配合后台官方“视频标注 -> 内容由AI生成”）
        norm = "AI影像" if t.upper() == "AI" else t
        if norm not in kept and len(kept) < tag_lim:
            kept.append(norm)
    if not kept:
        kept = list(WEIXIN_SAFE_FALLBACK_TAGS[:tag_lim])
    return clean_title, clean_desc, kept[:tag_lim], removed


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


_GENRE_PUBLISH_PROFILES: dict[str, dict[str, Any]] = {
    "product_commercial": {
        "label": "品牌商业广告 / 产品实拍种草",
        "llm_guidance": (
            "以产品核心卖点、高级工业质感与真实生活使用场景种草为核心，禁用“悬疑反转/狗血短剧/结局”话术；"
            "标题突出高级质感与种草利益点，标签围绕品牌广告、产品实拍、质感美学与好物推荐。"
        ),
        "title_tpl": {
            "douyin": "{hook}｜这实拍质感太高级了",
            "xiaohongshu": "{hook}｜把高级感拍成电影",
            "kuaishou": "{hook}，实拍细节太顶了",
            "bilibili": "【商业质感短片】{proj}{extra}",
            "youtube": "{proj}{extra} #Commercial #Shorts",
        },
        "desc_tail": {
            "douyin": "每一帧都是商业实拍质感，你最心动哪个细节？",
            "xiaohongshu": "好的设计经得起微距镜头考验，你被哪个画面种草了？",
            "kuaishou": "高级质感肉眼可见，喜欢这类实拍短片记得点赞收藏。",
            "bilibili": "本片采用商业电影级布光与实拍质感打造，呈现产品细节美学。",
            "youtube": "#Shorts #Commercial #ProductFilm #Cinematography",
        },
        "tags": {
            "douyin": ["品牌广告", "商业质感", "产品实拍", "好物推荐"],
            "xiaohongshu": ["质感美学", "产品实拍", "高级感好物", "品牌短片", "生活方式", "视觉美学"],
            "kuaishou": ["好物推荐", "实拍质感", "品牌短片", "品质生活"],
            "bilibili": ["商业广告", "影视级实拍", "创意短片", "视觉美学", "产品摄影"],
            "youtube": ["Shorts", "Commercial", "ProductFilm", "Cinematography"],
        },
    },
    "music_video_rhythm": {
        "label": "音乐 MV / 节奏卡点视觉大片",
        "llm_guidance": (
            "以视听节奏、旋律氛围、踩点转场与情绪张力为核心，禁用“剧情反转/短剧”话术；"
            "标签围绕原创MV、音乐视觉、卡点剪辑与视听氛围。"
        ),
        "title_tpl": {
            "douyin": "{hook}｜戴上耳机看这一段踩点",
            "xiaohongshu": "{hook}｜氛围感拉满的音乐视觉",
            "kuaishou": "{hook}，这节奏踩点太爽了",
            "bilibili": "【原创音乐MV】{proj}{extra}",
            "youtube": "{proj}{extra} | Official Visual MV #Shorts",
        },
        "desc_tail": {
            "douyin": "建议戴耳机观看，哪一帧踩点最戳你？",
            "xiaohongshu": "光影和旋律一起流动的感觉，单曲循环了。",
            "kuaishou": "戴耳机体验拉满，喜欢这首氛围感 MV 记得点个赞。",
            "bilibili": "原创节奏卡点音乐视觉短片，建议全屏戴耳机感受声画同步。",
            "youtube": "#Shorts #MusicVideo #VisualArt #CinematicMV",
        },
        "tags": {
            "douyin": ["原创MV", "音乐视觉", "踩点剪辑", "氛围感"],
            "xiaohongshu": ["音乐MV", "氛围感大片", "视听盛宴", "光影美学", "踩点剪辑", "创意短片"],
            "kuaishou": ["原创MV", "卡点视频", "氛围感", "音乐短片"],
            "bilibili": ["MV", "原创音乐视觉", "踩点", "氛围感", "AI影像"],
            "youtube": ["Shorts", "MusicVideo", "VisualArt", "MV"],
        },
    },
    "cinematic_documentary": {
        "label": "人文纪录片 / 科普纪实短片",
        "llm_guidance": (
            "以纪实温度、真实观察与知识/人文洞察为核心，克制真诚不浮夸，禁用“狗血反转/短剧”话术；"
            "标签围绕人文纪录片、纪实影像、科普短片与真实记录。"
        ),
        "title_tpl": {
            "douyin": "{hook}｜镜头记录真实人间烟火",
            "xiaohongshu": "{hook}｜真实才最动人",
            "kuaishou": "{hook}，值得静下心看完的纪实短片",
            "bilibili": "【人文纪实短片】{proj}{extra}",
            "youtube": "{proj}{extra} | Documentary Short #Shorts",
        },
        "desc_tail": {
            "douyin": "慢下来看一段真实记录，你印象最深的是哪一幕？",
            "xiaohongshu": "没有刻意滤镜，只有真实的光影与生活细节。",
            "kuaishou": "用心记录生活本来的样子，看完很有触动。",
            "bilibili": "人文纪实风格原创短片，聚焦真实细节与自然光影。",
            "youtube": "#Shorts #Documentary #HumanStory #Cinema",
        },
        "tags": {
            "douyin": ["人文纪录片", "纪实影像", "真实记录", "科普短片"],
            "xiaohongshu": ["人文纪录片", "纪实摄影", "人间烟火", "治愈系", "科普分享", "好片推荐"],
            "kuaishou": ["纪录片", "真实记录", "人间烟火", "科普"],
            "bilibili": ["纪录片", "人文纪实", "科普", "短片", "真实记录"],
            "youtube": ["Shorts", "Documentary", "Storytelling", "Cinema"],
        },
    },
    "action_scifi_blockbuster": {
        "label": "动作武打 / 科幻视效大片",
        "llm_guidance": (
            "以大银幕动作张力、科幻奇观与肾上腺素快切为核心，突出视效冲击力；"
            "标签围绕科幻大片、动作短片、电影视效与高燃剪辑。"
        ),
        "title_tpl": {
            "douyin": "{hook}｜全程高燃电影级动作视效",
            "xiaohongshu": "{hook}｜这科幻视效像院线大片",
            "kuaishou": "{hook}，这打戏和特效太炸了",
            "bilibili": "【科幻动作短片】{proj}{extra}",
            "youtube": "{proj}{extra} | Sci-Fi Action Short #Shorts",
        },
        "desc_tail": {
            "douyin": "高能快切全程无尿点，哪个动作镜头最炸裂？",
            "xiaohongshu": "把动作科幻拍出院线大银幕质感，建议横屏/全屏看。",
            "kuaishou": "硬核动作加科幻视效，一口气看到底太爽了。",
            "bilibili": "硬核动作与科幻视效原创电影短片，建议全屏高码率观看。",
            "youtube": "#Shorts #SciFi #ActionFilm #VFX",
        },
        "tags": {
            "douyin": ["科幻大片", "动作短片", "高燃视效", "电影质感"],
            "xiaohongshu": ["科幻短片", "动作大片", "电影美学", "视觉震撼", "高燃剪辑", "AI电影"],
            "kuaishou": ["科幻大片", "动作电影", "高燃", "视效"],
            "bilibili": ["科幻短片", "动作", "影视视效", "AI电影", "高燃"],
            "youtube": ["Shorts", "SciFi", "Action", "ShortFilm"],
        },
    },
    "feature_film_trailer": {
        "label": "院线电影预告片 / 章节式史诗微电影",
        "llm_guidance": (
            "以三幕悬念递进、宏大世界观与院线级电影史诗感为核心，营造大银幕期待值；"
            "标签围绕电影预告、院线质感、史诗短片与原创电影。"
        ),
        "title_tpl": {
            "douyin": "{hook}｜院线级质感先导预告",
            "xiaohongshu": "{hook}｜每一帧都像院线电影",
            "kuaishou": "{hook}，这先导预告直接把期待值拉满",
            "bilibili": "【院线级先导预告】{proj}{extra}",
            "youtube": "{proj}{extra} | Official Teaser Trailer #Shorts",
        },
        "desc_tail": {
            "douyin": "大银幕史诗氛围拉满，你最期待下一章揭晓什么？",
            "xiaohongshu": "光影构图和配乐节奏太有电影感了，期待正片。",
            "kuaishou": "院线级先导片，悬念感拉满。",
            "bilibili": "宽银幕电影质感先导预告与章节式微电影，欢迎三连催更下一章。",
            "youtube": "#Shorts #Trailer #Cinema #OriginalFilm",
        },
        "tags": {
            "douyin": ["电影预告", "院线质感", "原创微电影", "史诗大片"],
            "xiaohongshu": ["电影预告", "院线质感", "电影美学", "视觉史诗", "微电影", "好片分享"],
            "kuaishou": ["电影预告", "微电影", "院线大片", "悬念"],
            "bilibili": ["电影预告", "微电影", "宽银幕", "AI电影", "原创短片"],
            "youtube": ["Shorts", "Trailer", "ShortFilm", "Cinema"],
        },
    },
    "guofeng_xuanhuan_epic": {
        "label": "国风玄幻 2.5D/3D 史诗漫剧",
        "llm_guidance": "以东方国风美学、玄幻世界观与高燃名场面为核心，标签围绕国漫、国风玄幻、AI漫剧与原创动画。",
        "title_tpl": {
            "douyin": "{hook}｜国风玄幻名场面太燃了",
            "xiaohongshu": "{hook}｜东方玄幻国漫美学封神",
            "kuaishou": "{hook}，这国漫特效太震撼了",
            "bilibili": "【国风玄幻漫剧】{proj}{extra}",
            "youtube": "{proj}{extra} | Chinese Fantasy Donghua #Shorts",
        },
        "desc_tail": {
            "douyin": "东方美学配史诗配乐，哪一幕最戳你的国漫魂？",
            "xiaohongshu": "光影和服化道太有东方奇幻韵味了。",
            "kuaishou": "高燃国风玄幻原创漫剧，一口气看完超解压。",
            "bilibili": "原创国风玄幻视觉短片，致敬东方奇幻美学。",
            "youtube": "#Shorts #Donghua #ChineseFantasy #Anime",
        },
        "tags": {
            "douyin": ["国风玄幻", "原创国漫", "AI漫剧", "东方美学"],
            "xiaohongshu": ["国漫", "国风美学", "东方玄幻", "原创动画", "AI漫剧", "视觉盛宴"],
            "kuaishou": ["国漫", "国风玄幻", "原创动画", "高燃"],
            "bilibili": ["国创", "国风玄幻", "漫剧", "AI动画", "原创短片"],
            "youtube": ["Shorts", "Donghua", "Anime", "Fantasy"],
        },
    },
    "guofeng_3d_dark": {
        "label": "暗黑国风 3D 奇幻漫剧",
        "llm_guidance": "以暗黑中式奇幻氛围、冷峻叙事与精良 3D 国漫质感为核心，标签围绕暗黑国漫、中式奇幻与原创动画。",
        "title_tpl": {
            "douyin": "{hook}｜暗黑中式奇幻氛围拉满",
            "xiaohongshu": "{hook}｜冷峻暗黑国风美学太绝了",
            "kuaishou": "{hook}，中式暗黑奇幻后劲太大",
            "bilibili": "【暗黑国风3D】{proj}{extra}",
            "youtube": "{proj}{extra} | Dark Chinese Fantasy #Shorts",
        },
        "desc_tail": {
            "douyin": "中式暗黑奇幻氛围拉满，细节藏在每一帧里。",
            "xiaohongshu": "又冷又美的暗黑国风，越品越有味道。",
            "kuaishou": "暗黑国风原创奇幻短片，值得反复刷。",
            "bilibili": "暗黑中式奇幻 3D 原创短片，沉浸式东方悬疑氛围。",
            "youtube": "#Shorts #DarkFantasy #Donghua #Anime",
        },
        "tags": {
            "douyin": ["暗黑国风", "中式奇幻", "国漫", "AI漫剧"],
            "xiaohongshu": ["暗黑国风", "国漫美学", "中式奇幻", "悬疑动画", "原创短片", "氛围感"],
            "kuaishou": ["暗黑国风", "国漫", "奇幻故事", "原创动画"],
            "bilibili": ["国创", "暗黑奇幻", "3D动画", "AI漫剧", "中式美学"],
            "youtube": ["Shorts", "DarkFantasy", "Donghua", "Anime"],
        },
    },
    "suspense_anime": {
        "label": "暗黑悬疑推理漫剧",
        "llm_guidance": "以悬疑推理线索、细思极恐氛围与高能揭晓为核心，标签围绕悬疑漫剧、推理动画与细思极恐。",
        "title_tpl": {
            "douyin": "{hook}｜细思极恐的悬疑细节",
            "xiaohongshu": "{hook}｜看完背脊发凉的悬疑短片",
            "kuaishou": "{hook}，你发现藏在画面里的线索了吗",
            "bilibili": "【暗黑悬疑漫剧】{proj}{extra}",
            "youtube": "{proj}{extra} | Mystery Thriller Anime #Shorts",
        },
        "desc_tail": {
            "douyin": "每一个镜头都有伏笔，你看懂最后真相了吗？",
            "xiaohongshu": "细节控狂喜的悬疑短片，评论区对一下答案。",
            "kuaishou": "悬疑反转一步步逼近真相，胆小慎入但真好看。",
            "bilibili": "暗黑悬疑原创动画短片，欢迎弹幕一起推理细节。",
            "youtube": "#Shorts #Mystery #Thriller #Anime",
        },
        "tags": {
            "douyin": ["悬疑漫剧", "细思极恐", "推理短片", "反转"],
            "xiaohongshu": ["悬疑短片", "推理故事", "细思极恐", "暗黑动漫", "高能反转", "好片分享"],
            "kuaishou": ["悬疑故事", "漫剧", "推理", "反转"],
            "bilibili": ["悬疑", "推理", "暗黑动画", "原创漫剧", "细思极恐"],
            "youtube": ["Shorts", "Mystery", "Thriller", "Anime"],
        },
    },
}


def get_genre_publish_profile(preset: str = "") -> dict[str, Any] | None:
    """返回指定题材的多平台宣发风格配置；剧情短剧/生活爆梗默认返回 None 沿用经典爆款短剧模板。"""
    return _GENRE_PUBLISH_PROFILES.get((preset or "").strip().lower())


def _fallback_platform_copy(
    proj: dict[str, Any],
    ep: dict[str, Any],
    shots: list[dict[str, Any]],
    platforms: list[str],
) -> dict[str, dict[str, Any]]:
    """无 LLM 密钥或网关超时时的差异化高质量兜底文案（避免各平台标题文案完全一致，视频号严控去短剧化）。"""
    proj_name = _strip_internal_build_noise(proj.get("name") or "") or "温暖故事"
    ep_title = _strip_internal_build_noise(ep.get("title") or "")
    story = _strip_internal_build_noise(ep.get("story_text") or "")
    lines = []
    for s in shots:
        dl = _strip_internal_build_noise(vid.strip_speaker_prefix(str(s.get("dialogue") or "")))
        if dl:
            lines.append(dl)
    hook_line = next((ln for ln in lines if len(ln) >= 8), story[:45] if story else "")
    hook_short = hook_line[:24].rstrip("，。！？,.;")
    summary = story[:140] if story else (" ".join(lines[:3])[:140] if lines else "")

    wx_raw_title = proj_name[:22].rstrip("，。！？,.;：:")
    wx_raw_desc = (
        f"一分钟完整生活搞笑日常：{summary}\n全篇完整结局一次看完，身边是不是也有同款亲戚？"
        if summary
        else f"一分钟完整生活日常《{proj_name}》，全篇完整结局一次看完。"
    )
    wx_title, wx_desc, wx_tags, _ = sanitize_weixin_copy(
        wx_raw_title,
        wx_raw_desc,
        list(WEIXIN_SAFE_FALLBACK_TAGS),
        fallback_title=proj_name,
    )
    dy_hook = hook_short or proj_name
    gprof = get_genre_publish_profile(str(proj.get("preset") or ""))
    if gprof:
        extra_zh = f"｜{hook_short}" if hook_short else ""
        extra_en = f" - {hook_short}" if hook_short else ""
        wx_raw_title = proj_name[:22].rstrip("，。！？,.;：:")
        wx_raw_desc = f"{gprof['label']}《{proj_name}》：{summary or gprof['desc_tail']['douyin']}"
        wx_title, wx_desc, wx_tags, _ = sanitize_weixin_copy(
            wx_raw_title, wx_raw_desc, list(gprof["tags"]["douyin"]), fallback_title=proj_name,
        )
        templates = {
            "weixin_channels": {"title": wx_title, "description": wx_desc, "tags": wx_tags},
            "douyin": {
                "title": gprof["title_tpl"]["douyin"].format(hook=dy_hook[:16], proj=proj_name, extra=extra_zh)[:30],
                "description": f"{summary or proj_name}\n{gprof['desc_tail']['douyin']}",
                "tags": list(gprof["tags"]["douyin"]),
            },
            "xiaohongshu": {
                "title": gprof["title_tpl"]["xiaohongshu"].format(hook=dy_hook[:12], proj=proj_name, extra=extra_zh)[:20],
                "description": f"{summary or proj_name}\n{gprof['desc_tail']['xiaohongshu']}",
                "tags": list(gprof["tags"]["xiaohongshu"]),
            },
            "kuaishou": {
                "title": gprof["title_tpl"]["kuaishou"].format(hook=dy_hook[:18], proj=proj_name, extra=extra_zh)[:30],
                "description": f"{summary or proj_name}\n{gprof['desc_tail']['kuaishou']}",
                "tags": list(gprof["tags"]["kuaishou"]),
            },
            "bilibili": {
                "title": gprof["title_tpl"]["bilibili"].format(hook=dy_hook[:20], proj=proj_name, extra=extra_zh)[:80],
                "description": f"作品：{proj_name}{(' ' + ep_title) if ep_title else ''}\n类型：{gprof['label']}\n简介：{summary or proj_name}\n{gprof['desc_tail']['bilibili']}",
                "tags": list(gprof["tags"]["bilibili"]),
            },
            "youtube": {
                "title": gprof["title_tpl"]["youtube"].format(hook=dy_hook[:24], proj=proj_name, extra=extra_en)[:100],
                "description": f"{summary or proj_name}\n{gprof['desc_tail']['youtube']}",
                "tags": list(gprof["tags"]["youtube"]),
            },
            "tiktok": {
                "title": f"{proj_name}{extra_zh} | {gprof['label']}"[:150],
                "description": f"{summary or proj_name}\n{gprof['desc_tail']['youtube']} #TikTok #FYP",
                "tags": list(dict.fromkeys([*gprof["tags"]["youtube"], "VerticalFilm", "FYP"]))[:8],
            },
        }
    else:
        templates: dict[str, dict[str, Any]] = {
            "weixin_channels": {
                "title": wx_title,
                "description": wx_desc,
                "tags": wx_tags,
            },
            "douyin": {
                "title": f"「{dy_hook[:18]}」结局太戳心！"[:30],
                "description": f"{summary or proj_name}\n看到最后一步反转，你猜到了吗？",
                "tags": ["高能反转", "原创剧情", "影视微电影", "现实题材"],
            },
            "xiaohongshu": {
                "title": f"{dy_hook[:16]}｜后劲好大"[:20],
                "description": f"{summary or proj_name}\n如果是你遇到这种情况，会怎么选？评论区聊聊。",
                "tags": ["原创短片", "情感共鸣", "人间清醒", "真实故事", "家庭与成长", "好片分享"],
            },
            "kuaishou": {
                "title": f"{dy_hook[:20]}，最后全员破防！"[:30],
                "description": f"{summary or proj_name}\n完整版一次性播完，真实又扎心。",
                "tags": ["反转故事", "原创短片", "真实情感", "推荐"],
            },
            "bilibili": {
                "title": f"【AI原创短片】{proj_name}{('｜' + hook_short) if hook_short else ''}"[:80],
                "description": f"作品：{proj_name}{(' ' + ep_title) if ep_title else ''}\n内容简介：{summary or proj_name}\n本片由 AI 影视流水线原创制作，一次完整呈现全篇结局。",
                "tags": ["短片", "AI影像", "原创故事", "情感", "现实题材"],
            },
            "youtube": {
                "title": f"{proj_name}{(' - ' + hook_short) if hook_short else ''} #Shorts"[:100],
                "description": f"{summary or proj_name}\n#Shorts #ShortFilm #AIStory",
                "tags": ["Shorts", "ShortFilm", "Story", "AIStory"],
            },
            "tiktok": {
                "title": f"{proj_name}{(' · ' + hook_short) if hook_short else ''}"[:150],
                "description": f"{summary or proj_name}\nWait for the twist at the end. #ShortDrama #VerticalDrama #CinematicShort #FYP",
                "tags": ["ShortDrama", "VerticalDrama", "PlotTwist", "CinematicShort", "AIStory", "FYP"],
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
    gprof = get_genre_publish_profile(str(proj.get("preset") or ""))
    genre_clause = (
        f"作品题材：{gprof['label']}\n题材专属宣发要求：{gprof['llm_guidance']}\n"
        if gprof
        else "作品题材：真人剧情短片 / 爆梗微故事\n"
    )
    prompt = (
        "你是资深短视频与微电影多平台宣发总监。请为下面这部原创视频，针对每个目标平台生成**完全差异化**的标题、简介和话题标签（绝不能跨平台照抄同一文案，防止算法判定同质化搬运）。\n"
        f"{genre_clause}"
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
        provider = (settings.get("llm_provider") or "gemini").strip().lower()
        if provider == "antigravity":
            from filmkit import antigravity_llm as agy_llm

            _, parsed = agy_llm.call_antigravity_json(
                prompt,
                model=str(settings.get("antigravity_model") or settings.get("llm_model") or "").strip(),
                timeout=60,
            )
        elif provider == "openai_compat" and settings.get("llm_base_url") and settings.get("llm_api_key"):
            _, parsed = engines._call_openai_compat_storyboard(prompt, settings)
        else:
            import os
            from filmkit import google_models as gm
            from filmkit import storyboard as gs

            key = "" if gm.zero_gemini_mode() else gs._api_key()
            if key:
                explicit_model = (settings.get("gemini_model") or "").strip() or None
                models = gs.rank_gemini_models(key, explicit_model)
                model_name = models[0] if models else gm.DEFAULT_BREAKDOWN_MODEL
                url = f"{gs.api_root()}/models/{model_name}:generateContent"
                headers = {"Content-Type": "application/json", "x-goog-api-key": key, "User-Agent": "filmkit/1.0"}
                proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
                if proxy_secret:
                    headers["X-Proxy-Secret"] = proxy_secret
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
                }
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers=headers,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=45) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                txt = gm.extract_gemini_text(data)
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
        if pid == "weixin_channels":
            title, desc, tags, _ = sanitize_weixin_copy(
                title,
                desc,
                tags,
                fallback_title=fallback[pid]["title"],
                max_title=meta["max_title"],
                max_desc=meta["max_desc"],
                max_tags=meta["max_tags"],
            )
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
                f"合集：{job.get('collection_name') or '无'}\n"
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
                "collection_name": job.get("collection_name") or "",
                "scheduled_at": job.get("scheduled_at") or "",
                "video_sha256": job.get("video_sha256") or "",
                "files": {"copy": f"{folder}/copy.txt"},
            }
            allowed_roots = ((root / "films").resolve(), (root / "assets").resolve())

            def _safe_bundle_file(raw_rel: str) -> Path | None:
                if not raw_rel:
                    return None
                cand = Path(raw_rel)
                if cand.is_absolute():
                    resolved = cand.resolve()
                else:
                    resolved = (root / raw_rel.lstrip("/\\")).resolve()
                if not any(resolved.is_relative_to(base) for base in allowed_roots):
                    return None
                return resolved if resolved.is_file() else None

            vrel = (job.get("video_path") or "").strip()
            vabs = _safe_bundle_file(vrel)
            if vabs is not None:
                arc_v = f"{folder}/{vabs.name}"
                zf.write(vabs, arc_v)
                entry["files"]["video"] = arc_v
            crel = (job.get("cover_path") or "").strip()
            cabs = _safe_bundle_file(crel)
            if cabs is not None:
                arc_c = f"{folder}/{cabs.name}"
                zf.write(cabs, arc_c)
                entry["files"]["cover"] = arc_c
            manifest.append(entry)
        zf.writestr("manifest.json", json.dumps({"platforms": manifest}, ensure_ascii=False, indent=2).encode("utf-8"))
    return zip_path


def extract_emotion_peak_cover(
    src_mp4: str | Path,
    out_jpg: str | Path,
    *,
    ffmpeg: str | None = None,
    candidates: int = 8,
) -> dict[str, Any]:
    """情绪峰值与锐度联合自动挑封面（0-GPU）：
    综合各时间段音频人声爆发能量（冲突峰值）与拉普拉斯画面清晰度，避开黑场/片尾淡出，自动截取高点击率封面帧。
    """
    import array
    import math
    import subprocess
    import tempfile

    src = Path(src_mp4)
    dst = Path(out_jpg)
    if not src.is_file():
        raise FileNotFoundError(f"视频不存在: {src}")
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    dur = float(vid.probe_duration(src, ff, fp) or 10.0)
    t_lo = min(dur * 0.08, 2.5)
    t_hi = max(t_lo + 0.5, dur * 0.88)
    n_cand = max(3, min(16, int(candidates)))
    times = [round(t_lo + (t_hi - t_lo) * (i / max(1, n_cand - 1)), 2) for i in range(n_cand)]

    # 1) 提取 8kHz 单声道波形，统计每个候选点附近 ±0.8s 的人声冲突能量
    energy_at: dict[float, float] = {t: 0.5 for t in times}
    try:
        proc = subprocess.run(
            [ff, "-v", "error", "-i", str(src), "-vn", "-af", "highpass=f=240,lowpass=f=3400,aresample=8000", "-ac", "1", "-f", "s16le", "-"],
            capture_output=True, timeout=30,
        )
        if proc.returncode == 0 and len(proc.stdout) >= 1600:
            pcm = array.array("h")
            pcm.frombytes(proc.stdout[: (len(proc.stdout) // 2) * 2])
            sr = 8000
            raw_rms: list[float] = []
            for t in times:
                i0 = max(0, int((t - 0.8) * sr))
                i1 = min(len(pcm), int((t + 0.8) * sr))
                seg = pcm[i0:i1]
                rms = math.sqrt(sum(v * v for v in seg) / max(1, len(seg))) if seg else 0.0
                raw_rms.append(rms)
            mx = max(raw_rms) or 1.0
            energy_at = {t: r / mx for t, r in zip(times, raw_rms)}
    except Exception:
        pass

    # 2) 对每个候选点抽帧测拉普拉斯清晰度 + 亮度适中度（避开死黑或死白过曝）
    best_t = times[len(times) // 2]
    best_score = -1.0
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="filmkit_peakcov_") as td:
        td_p = Path(td)
        best_file: Path | None = None
        for idx, t in enumerate(times):
            cand_p = td_p / f"c_{idx:02d}.jpg"
            try:
                vid.run([ff, "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1", "-q:v", "2", str(cand_p)])
            except Exception:
                continue
            if not cand_p.is_file():
                continue
            sharp = 50.0
            luma_ok = 1.0
            try:
                import cv2
                import numpy as np

                im = cv2.imread(str(cand_p), cv2.IMREAD_GRAYSCALE)
                if im is not None and im.size > 0:
                    sharp = float(cv2.Laplacian(im, cv2.CV_64F).var())
                    mean_l = float(np.mean(im))
                    if mean_l < 28.0 or mean_l > 230.0:
                        luma_ok = 0.25
            except Exception:
                pass
            sharp_norm = min(1.0, sharp / 320.0)
            score = luma_ok * (0.55 * energy_at.get(t, 0.5) + 0.45 * sharp_norm)
            if score > best_score:
                best_score = score
                best_t = t
                best_file = cand_p
        if best_file is not None and best_file.is_file():
            dst.write_bytes(best_file.read_bytes())
        else:
            vid.run([ff, "-y", "-v", "error", "-ss", f"{best_t:.2f}", "-i", str(src), "-frames:v", "1", "-q:v", "2", str(dst)])
    return {"cover_path": str(dst), "peak_sec": best_t, "score": round(max(0.0, best_score), 4)}


def build_viral_hook_trailer(
    episode_mp4s: list[str | Path],
    out_mp4: str | Path,
    *,
    max_sec: float = 32.0,
    clip_sec: float = 8.0,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """自动将前 1~3 集的高能冲突片段快剪为 30 秒竖屏引流预告片（供抖音/视频号/YouTube Shorts 导流正片）。"""
    import tempfile

    srcs = [Path(p) for p in episode_mp4s if Path(p).is_file()]
    if not srcs:
        raise FileNotFoundError("未提供有效剧集 MP4")
    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    dst = Path(out_mp4)
    dst.parent.mkdir(parents=True, exist_ok=True)
    picked = srcs[: max(1, min(4, int(round(max_sec / max(4.0, clip_sec)))))]
    per_sec = max(3.0, min(clip_sec, max_sec / len(picked)))

    with tempfile.TemporaryDirectory(prefix="filmkit_trailer_") as td:
        td_p = Path(td)
        segs: list[Path] = []
        for idx, s in enumerate(picked):
            dur = float(vid.probe_duration(s, ff, fp) or per_sec)
            # 第 1 集直接取前 3 秒强冲突开场；后续集数取中后段情绪峰值窗口
            if idx == 0:
                ss = 0.0
            else:
                pk = extract_emotion_peak_cover(s, td_p / f"pk_{idx}.jpg", ffmpeg=ff, candidates=6)
                ss = max(0.0, min(max(0.0, dur - per_sec), float(pk["peak_sec"]) - per_sec * 0.4))
            seg_p = td_p / f"seg_{idx:02d}.mp4"
            use_d = min(per_sec, max(1.0, dur - ss))
            vid.run([
                ff, "-y", "-v", "error", "-ss", f"{ss:.2f}", "-i", str(s), "-t", f"{use_d:.2f}",
                "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "160k", str(seg_p),
            ])
            segs.append(seg_p)
        list_f = td_p / "concat.txt"
        list_f.write_text("\n".join(f"file '{p.as_posix()}'" for p in segs) + "\n", encoding="utf-8")
        vid.run([
            ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(list_f),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(dst),
        ])
    final_dur = float(vid.probe_duration(dst, ff, fp) or 0.0)
    return {"trailer_path": str(dst), "segment_count": len(segs), "duration_sec": round(final_dur, 2)}


def embed_ai_compliance_metadata(
    src_mp4: str | Path,
    out_mp4: str | Path,
    *,
    generator: str = "FilmKit AI Studio (MiniMax-H3)",
    c2pa_manifest_json: str | Path | None = None,
    ffmpeg: str | None = None,
) -> dict[str, Any]:
    """在 MP4 封装层写入符合 TikTok / YouTube / 抖音合规要求的 AI 生成隐式元数据，并可选调用 c2patool 签发 C2PA 内容凭证。"""
    import shutil
    import subprocess

    src = Path(src_mp4)
    dst = Path(out_mp4)
    if not src.is_file():
        raise FileNotFoundError(f"成片不存在: {src}")
    ff = ffmpeg or vid.find_ffmpeg(None)
    dst.parent.mkdir(parents=True, exist_ok=True)
    ai_note = f"AI-generated content created by {generator} (AIGC/C2PA disclosure)"
    vid.run([
        ff, "-y", "-v", "error", "-i", str(src),
        "-map", "0", "-c", "copy", "-movflags", "+faststart+use_metadata_tags",
        "-metadata", f"comment={ai_note}",
        "-metadata", "ai_generated=true",
        "-metadata", f"aigc_generator={generator}",
        "-metadata", "digital_source_type=trainedAlgorithmicMedia",
        str(dst),
    ])
    c2pa_signed = False
    c2pa_bin = shutil.which("c2patool")
    if c2pa_bin and c2pa_manifest_json and Path(c2pa_manifest_json).is_file():
        signed_tmp = dst.with_suffix(".c2pa.mp4")
        proc = subprocess.run(
            [c2pa_bin, str(dst), "-m", str(c2pa_manifest_json), "-o", str(signed_tmp), "-f"],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode == 0 and signed_tmp.is_file() and signed_tmp.stat().st_size > 10_000:
            signed_tmp.replace(dst)
            c2pa_signed = True
        else:
            signed_tmp.unlink(missing_ok=True)
    return {
        "output_path": str(dst),
        "metadata_embedded": dst.is_file(),
        "c2pa_signed": c2pa_signed,
        "generator": generator,
    }
