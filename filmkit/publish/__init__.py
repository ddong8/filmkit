"""filmkit 多平台视频分发中心：
1) packager: 多平台差异化 AI 文案、高清封面抽帧、FFmpeg 无损去重重封（独立 MD5/SHA256）、ZIP 发布包构建。
2) adapters: B站 (biliup)、YouTube Data API v3、以及微信视频号/抖音/小红书/快手本机可见浏览器（Playwright + Chrome）诚实半自动上传适配器。
3) agent: 运行在本机 Mac 的轻量 HTTP 分发代理（Cookie 与浏览器会话严格留在本地，不上云端；遇扫码/验证码主动暂停等待用户亲自操作）。
"""
from .packager import (
    PLATFORMS,
    PLATFORM_ORDER,
    build_publish_zip,
    dedup_remux_video,
    extract_cover_candidates,
    generate_platform_copy,
    resolve_episode_video,
)

__all__ = [
    "PLATFORMS",
    "PLATFORM_ORDER",
    "build_publish_zip",
    "dedup_remux_video",
    "extract_cover_candidates",
    "generate_platform_copy",
    "resolve_episode_video",
]
