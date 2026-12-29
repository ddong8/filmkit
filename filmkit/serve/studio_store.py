"""商业级漫剧工作台结构化存储(SQLite):
管理 项目(projects) -> 角色资产库(characters) -> 剧集(episodes) -> 分镜与多候选抽卡(shots) -> 系统引擎配置(settings)。
"""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any

from filmkit.pipeline.vlm_qc import is_qc_failed_source
from filmkit.pipeline.voice_source import studio_voice
from filmkit.serve.studio_schemas import shot_direction

_SLUG_RE = re.compile(r"[^A-Za-z0-9_\-]+")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS episode_reviews (
    episode_id TEXT PRIMARY KEY,
    selection_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS script_revision_previews (
    id TEXT PRIMARY KEY,
    episode_id TEXT NOT NULL,
    source_hash TEXT NOT NULL,
    revised_json TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS projects (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    slug           TEXT NOT NULL UNIQUE,
    style          TEXT NOT NULL DEFAULT '',
    aspect         TEXT NOT NULL DEFAULT 'vertical',
    default_engine TEXT NOT NULL DEFAULT 'external',
    bgm_path       TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    role           TEXT NOT NULL DEFAULT '',
    look           TEXT NOT NULL DEFAULT '',
    voice          TEXT NOT NULL DEFAULT 'zh-CN-YunxiNeural',
    rate           TEXT NOT NULL DEFAULT '+0%',
    pitch          TEXT NOT NULL DEFAULT '+0Hz',
    reference_path TEXT NOT NULL DEFAULT '',
    voice_ref_path TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chars_project ON characters(project_id);

CREATE TABLE IF NOT EXISTS scenes (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    description    TEXT NOT NULL DEFAULT '',
    reference_path TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_scenes_project ON scenes(project_id);

CREATE TABLE IF NOT EXISTS props (
    id             TEXT PRIMARY KEY,
    project_id     TEXT NOT NULL,
    name           TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'weapon',
    description    TEXT NOT NULL DEFAULT '',
    reference_path TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_props_project ON props(project_id);

CREATE TABLE IF NOT EXISTS batch_jobs (
    scope_key    TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batch_jobs_kind ON batch_jobs(kind, updated_at DESC);

CREATE TABLE IF NOT EXISTS episodes (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL,
    title               TEXT NOT NULL,
    slug                TEXT NOT NULL,
    aspect              TEXT NOT NULL DEFAULT 'vertical',
    engine              TEXT NOT NULL DEFAULT 'external',
    transition          TEXT NOT NULL DEFAULT 'cut',
    transition_duration REAL NOT NULL DEFAULT 0.35,
    subtitle_preset     TEXT NOT NULL DEFAULT 'manga_gold',
    title_banner        TEXT NOT NULL DEFAULT '',
    duck_bgm            INTEGER NOT NULL DEFAULT 1,
    bgm_volume          REAL NOT NULL DEFAULT 0.32,
    bgm_path            TEXT NOT NULL DEFAULT '',
    story_text          TEXT NOT NULL DEFAULT '',
    last_task_id        TEXT NOT NULL DEFAULT '',
    story_confirmed     INTEGER NOT NULL DEFAULT 0,
    story_confirmed_at  REAL NOT NULL DEFAULT 0,
    script_review_status TEXT NOT NULL DEFAULT 'draft',
    script_approved_at  REAL NOT NULL DEFAULT 0,
    script_approved_by  TEXT NOT NULL DEFAULT '',
    script_review_hash  TEXT NOT NULL DEFAULT '',
    export_profile      TEXT NOT NULL DEFAULT 'standard',
    created_at          REAL NOT NULL,
    updated_at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_eps_project ON episodes(project_id, created_at);

CREATE TABLE IF NOT EXISTS shots (
    id                  TEXT PRIMARY KEY,
    episode_id          TEXT NOT NULL,
    sort_order          INTEGER NOT NULL,
    shot_type           TEXT NOT NULL DEFAULT 'image',
    duration            REAL NOT NULL DEFAULT 3.5,
    motion              TEXT NOT NULL DEFAULT 'locked_static',
    cast_json           TEXT NOT NULL DEFAULT '[]',
    dialogue            TEXT NOT NULL DEFAULT '',
    subtitle            TEXT NOT NULL DEFAULT '',
    prompt              TEXT NOT NULL DEFAULT '',
    active_candidate_id TEXT NOT NULL DEFAULT '',
    candidates_json     TEXT NOT NULL DEFAULT '[]',
    tts_preview_path    TEXT NOT NULL DEFAULT '',
    updated_at          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_shots_ep ON shots(episode_id, sort_order);

CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS usage_logs (
    id           TEXT PRIMARY KEY,
    action       TEXT NOT NULL,
    engine       TEXT NOT NULL DEFAULT '',
    model        TEXT NOT NULL DEFAULT '',
    target_id    TEXT NOT NULL DEFAULT '',
    duration_ms  INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ok',
    est_cost_usd REAL NOT NULL DEFAULT 0.0,
    detail       TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_created ON usage_logs(created_at DESC);

CREATE TABLE IF NOT EXISTS publish_jobs (
    id            TEXT PRIMARY KEY,
    project_id    TEXT NOT NULL,
    episode_id    TEXT NOT NULL,
    platform      TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'prepared',
    mode          TEXT NOT NULL DEFAULT 'draft',
    title         TEXT NOT NULL DEFAULT '',
    description   TEXT NOT NULL DEFAULT '',
    tags_json     TEXT NOT NULL DEFAULT '[]',
    cover_path    TEXT NOT NULL DEFAULT '',
    video_path    TEXT NOT NULL DEFAULT '',
    video_sha256  TEXT NOT NULL DEFAULT '',
    scheduled_at  TEXT NOT NULL DEFAULT '',
    agent_job_id  TEXT NOT NULL DEFAULT '',
    published_url TEXT NOT NULL DEFAULT '',
    error         TEXT NOT NULL DEFAULT '',
    logs_json     TEXT NOT NULL DEFAULT '[]',
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_pub_ep ON publish_jobs(episode_id, created_at DESC);

CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL DEFAULT '',
    role          TEXT NOT NULL DEFAULT 'editor',
    password_hash TEXT NOT NULL DEFAULT '',
    salt          TEXT NOT NULL DEFAULT '',
    tenant_id     TEXT NOT NULL DEFAULT 'default',
    active        INTEGER NOT NULL DEFAULT 1,
    created_at    REAL NOT NULL,
    updated_at    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_tenant ON users(tenant_id, active);

CREATE TABLE IF NOT EXISTS gpu_nodes (
    id                TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    comfy_url         TEXT NOT NULL,
    control_url       TEXT NOT NULL DEFAULT '',
    control_token     TEXT NOT NULL DEFAULT '',
    ssh_host          TEXT NOT NULL DEFAULT '',
    ssh_port          INTEGER NOT NULL DEFAULT 22,
    ssh_user          TEXT NOT NULL DEFAULT 'root',
    capabilities_json TEXT NOT NULL DEFAULT '["h3","seedvr2"]',
    gpu_model         TEXT NOT NULL DEFAULT '',
    vram_gb           REAL NOT NULL DEFAULT 0.0,
    max_concurrency   INTEGER NOT NULL DEFAULT 1,
    priority          INTEGER NOT NULL DEFAULT 100,
    enabled           INTEGER NOT NULL DEFAULT 1,
    status            TEXT NOT NULL DEFAULT 'unknown',
    vram_free_gb      REAL NOT NULL DEFAULT 0.0,
    queue_depth       INTEGER NOT NULL DEFAULT 0,
    last_seen         REAL NOT NULL DEFAULT 0.0,
    last_error        TEXT NOT NULL DEFAULT '',
    created_at        REAL NOT NULL,
    updated_at        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_gpu_nodes_enabled ON gpu_nodes(enabled, priority);

CREATE TABLE IF NOT EXISTS lora_jobs (
    id                TEXT PRIMARY KEY,
    character_id      TEXT NOT NULL,
    project_id        TEXT NOT NULL,
    base_model        TEXT NOT NULL DEFAULT 'wan22',
    trigger_word      TEXT NOT NULL DEFAULT '',
    rank              INTEGER NOT NULL DEFAULT 32,
    epochs            INTEGER NOT NULL DEFAULT 12,
    learning_rate     REAL NOT NULL DEFAULT 0.0001,
    sample_count      INTEGER NOT NULL DEFAULT 0,
    status            TEXT NOT NULL DEFAULT 'dataset_ready',
    progress          INTEGER NOT NULL DEFAULT 0,
    dataset_dir       TEXT NOT NULL DEFAULT '',
    output_lora_name  TEXT NOT NULL DEFAULT '',
    command_script    TEXT NOT NULL DEFAULT '',
    log_text          TEXT NOT NULL DEFAULT '',
    created_at        REAL NOT NULL,
    updated_at        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_lora_jobs_char ON lora_jobs(character_id, created_at DESC);

CREATE TABLE IF NOT EXISTS script_reviews (
    id             TEXT PRIMARY KEY,
    episode_id     TEXT NOT NULL,
    method         TEXT NOT NULL DEFAULT 'rules',
    overall_score  INTEGER NOT NULL DEFAULT 0,
    scores_json    TEXT NOT NULL DEFAULT '{}',
    verdict        TEXT NOT NULL DEFAULT 'needs_revision',
    summary        TEXT NOT NULL DEFAULT '',
    findings_json  TEXT NOT NULL DEFAULT '[]',
    metrics_json   TEXT NOT NULL DEFAULT '{}',
    script_hash    TEXT NOT NULL DEFAULT '',
    created_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_reviews_ep ON script_reviews(episode_id, created_at DESC);

CREATE TABLE IF NOT EXISTS script_annotations (
    id             TEXT PRIMARY KEY,
    episode_id     TEXT NOT NULL,
    shot_id        TEXT NOT NULL DEFAULT '',
    shot_idx       INTEGER,
    author         TEXT NOT NULL DEFAULT '导演',
    severity       TEXT NOT NULL DEFAULT 'warn',
    comment        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',
    created_at     REAL NOT NULL,
    updated_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_ann_ep ON script_annotations(episode_id, created_at DESC);

CREATE TABLE IF NOT EXISTS script_revisions (
    id             TEXT PRIMARY KEY,
    episode_id     TEXT NOT NULL,
    method         TEXT NOT NULL DEFAULT 'manual',
    summary        TEXT NOT NULL DEFAULT '',
    story_text     TEXT NOT NULL DEFAULT '',
    shots_json     TEXT NOT NULL DEFAULT '[]',
    diff_json      TEXT NOT NULL DEFAULT '{}',
    created_at     REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_script_rev_ep ON script_revisions(episode_id, created_at DESC);

CREATE TABLE IF NOT EXISTS watch_events (
    id           TEXT PRIMARY KEY,
    project_id   TEXT NOT NULL,
    episode_id   TEXT NOT NULL,
    visitor_hash TEXT NOT NULL,
    device_type  TEXT NOT NULL DEFAULT 'desktop',
    referrer     TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_watch_events_ep_vis ON watch_events(episode_id, visitor_hash, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_watch_events_created ON watch_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_watch_events_proj ON watch_events(project_id, created_at DESC);

CREATE TABLE IF NOT EXISTS watch_progress (
    visitor_hash   TEXT NOT NULL,
    episode_id     TEXT NOT NULL,
    project_id     TEXT NOT NULL,
    max_pct        REAL NOT NULL DEFAULT 0.0,
    watched_sec    REAL NOT NULL DEFAULT 0.0,
    duration_sec   REAL NOT NULL DEFAULT 0.0,
    completed      INTEGER NOT NULL DEFAULT 0,
    continued_next INTEGER NOT NULL DEFAULT 0,
    device_type    TEXT NOT NULL DEFAULT 'desktop',
    updated_at     REAL NOT NULL,
    PRIMARY KEY (visitor_hash, episode_id)
);
CREATE INDEX IF NOT EXISTS idx_watch_progress_proj ON watch_progress(project_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_watch_progress_ep ON watch_progress(episode_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS external_platform_metrics (
    id                 TEXT PRIMARY KEY,
    project_id         TEXT NOT NULL,
    episode_id         TEXT NOT NULL DEFAULT '',
    platform           TEXT NOT NULL,
    views              INTEGER NOT NULL DEFAULT 0,
    hook_3s_rate       REAL NOT NULL DEFAULT 0.0,
    retention_30s_rate REAL NOT NULL DEFAULT 0.0,
    completion_rate    REAL NOT NULL DEFAULT 0.0,
    avg_watch_sec      REAL NOT NULL DEFAULT 0.0,
    likes              INTEGER NOT NULL DEFAULT 0,
    shares             INTEGER NOT NULL DEFAULT 0,
    comments           INTEGER NOT NULL DEFAULT 0,
    note               TEXT NOT NULL DEFAULT '',
    recorded_at        REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ext_metrics_proj ON external_platform_metrics(project_id, recorded_at DESC);
"""


QC_FAIL_POLICIES = ("block_render", "warn", "block")
H3_SPEED_TIERS: dict[str, dict[str, Any]] = {
    "quality": {"steps": 24, "teacache": False, "teacache_thresh": 0.10, "label": "画质优先（24步 + Spectrum无损加速，关闭TeaCache）"},
    "balanced": {"steps": 18, "teacache": False, "teacache_thresh": 0.08, "label": "均衡推荐（18步 + Spectrum无损加速，口型零漂移）"},
    "fast": {"steps": 16, "teacache": False, "teacache_thresh": 0.10, "label": "极速出片（16步 + Spectrum无损加速，关闭TeaCache）"},
}


def resolve_h3_speed_tier(settings: dict[str, Any]) -> tuple[int, bool, float]:
    """根据 h3_speed_tier 解析生效的 (steps, teacache_enabled, teacache_thresh)；custom 时尊重手动字段。"""
    tier = str(settings.get("h3_speed_tier") or "custom").strip().lower()
    if tier in H3_SPEED_TIERS:
        p = H3_SPEED_TIERS[tier]
        return int(p["steps"]), bool(p["teacache"]), float(p["teacache_thresh"])
    steps = max(12, min(30, int(settings.get("h3_steps") or 18)))
    tc = bool(settings.get("compute_h3_teacache", False))
    th = max(0.05, min(0.20, float(settings.get("compute_h3_teacache_thresh") or 0.10)))
    return steps, tc, th


def normalize_qc_fail_policy(value: Any) -> str:
    v = str(value or "").strip().lower()
    return v if v in QC_FAIL_POLICIES else "block_render"


def qc_failed_shot_numbers(shots: list[dict[str, Any]]) -> list[int]:
    """返回当前选用候选未通过质检的镜号（从 1 开始，按分镜顺序）。"""
    out: list[int] = []
    for i, s in enumerate(shots or [], 1):
        act = s.get("active_candidate") or {}
        if act and is_qc_failed_source(act.get("source")):
            out.append(i)
    return out

DEFAULT_SETTINGS: dict[str, Any] = {
    "llm_provider": "gemini",                # gemini | openai_compat | antigravity
    "llm_base_url": "",
    "llm_api_key": "",
    "llm_model": "",
    "gemini_model": "",
    "antigravity_model": "",                 # 可选 Antigravity CLI (`agy --model`) 指定模型名，留空用默认模型
    "image_engine": "gemini_image",          # gemini_image | openai_compat | manual
    "gemini_image_model": "gemini-nano-banana-3",
    "openai_image_base_url": "",
    "openai_image_api_key": "",
    "openai_image_model": "seedream-4.5",
    "tts_engine": "native_h3",               # native_h3 | gemini_tts | indextts | cosyvoice3 | fish_speech | openai_tts | edge_tts | cosyvoice
    "tts_fallback_engine": "edge_tts",       # 静态分镜粗剪/单句试听或云算力关闭时自动回退的配音引擎
    "tts_base_url": "",
    "tts_api_key": "",
    "tts_model": "gemini-3.8-flash-tts",
    "upscale_enabled": False,                # 默认遵循「先完成剧情，确认无误后再超分」(R-STORY-BEFORE-UPSCALE)，避免剧情返工浪费超分算力
    "require_script_approval_before_shoot": False,  # 可选开拍前硬门禁：开启后未通过「前期剧情审定 approved」的剧集拦截批量生图/转动态，防止未审先烧算力
    "upscale_model": "7b_fp16",              # 7b_fp16 | 7b_sharp_fp16 | 7b_int8 | 3b_int8
    "upscale_segment_frames": 121,           # Studio/CLI 长镜 SeedVR2 超分自动切段帧数阈值（防长镜/24G卡 OOM）
    "upscale_color_correction": "wavelet",   # SeedVR2 色彩校正：wavelet（柔和防油光，推荐）| lab | adain | none
    "upscale_matte_blend": False,            # 超分后可选哑光高光融合（默认关闭，避免 SeedVR2/FlashVSR 后二次有损压制）
    "auto_voice_anchor": True,               # H3 首次出声自动提取 3~4.5s 干净声纹锚点，后续同角色自动启用 ref2va (<Audio 1>) 锁声线
    "video_i2v_engine": "comfy_h3",          # auto（镜头级智能混拍）| comfy_h3 | comfy_ltx25 | comfy_wan22 | gemini_omni | openai_compat
    "hybrid_routing_enabled": False,         # 镜头级智能混合路由开关：按特写/多人/空镜自动调度最优模型与成本档
    "hybrid_routing_policy": "balanced",     # quality_first（画质优先）| balanced（商业平衡）| speed_economy（极速省钱）
    "preferred_hero_engine": "auto",         # 主角特写/对白镜首选引擎：auto | comfy_h3 | volc_ark | openai_compat | gemini_omni
    "preferred_broll_engine": "auto",        # 空镜/过渡/反应镜首选引擎：auto | comfy_ltx25 | comfy_wan22 | comfy_h3
    "gemini_omni_model": "gemini-omni-1.2-flash",  # 官方 Google Gemini Omni 模型 ID（可随官方更新配置，不硬编码）
    "gemini_omni_task": "auto",              # auto（有角色/场景原照走 reference_to_video，否则 image_to_video）| reference_to_video | image_to_video
    "gemini_omni_face_crop": True,           # 自动对角色原照做纯像素人脸特写裁切（零 AI 重绘，大幅提升真人相似度）
    "gemini_omni_resolution": "720p",        # 360p | 720p | 1080p
    "gemini_omni_concurrency": 3,            # 批量并发路数（1~4，免抢卡云端并发）
    "video_api_base_url": "",
    "video_api_key": "",
    "video_api_model": "kling-3.0",
    "volc_seedance_resolution": "720p",      # 火山方舟 Seedance 分辨率: 480p | 720p | 1080p
    "comfy_host": "http://127.0.0.1:8188",
    "comfy_worker_hosts": "",                # 多 Worker 并发超分地址（逗号分隔，大显存 GPU 双路启动时自动回填）
    # auto：装了官方 Colab 命令行工具且授权过就用它（无人值守），否则用浏览器 colab-mcp；也可固定 colab_cli / colab_mcp / manual
    "compute_provider": "auto",
    "compute_colab_mcp_bin": "",
    "compute_colab_cli_bin": "",
    "compute_colab_gpus": "G4,A100,H100",    # 按顺序申请（96GB/80GB 大显存优先，避免双路超分误落 22.5GB L4）
    "compute_colab_high_mem": True,
    "compute_colab_session": "filmkit",
    "compute_models": "h3_bf16,h3_ref2va_bf16,seedvr2_fp16",  # 默认预装 H3 BF16 高精 + ref2va BF16 声纹锁 + Qwen3-VL INT8 + SeedVR2 7B FP16
    "compute_dual_worker": True,             # >=75GB 大显存 GPU 自动启双路 Worker（SeedVR2 2x 并行超分；INT8 下支持双路 H3，BF16 自动单路防 OOM）
    "compute_h3_safe_sage_attention": True,  # 提速档 B：自动安装并启用 H3 SafeSageAttention FP8 CUDA 加速补丁（节点不存在时自动回退）
    "compute_h3_teacache": False,            # 提速档 C（可选）：ComfyUI-TeaCache 无训练跳步缓存，保守阈值 0.10 可再提速 ~25%
    "compute_h3_teacache_thresh": 0.10,      # TeaCache 相对 L1 阈值（0.06~0.16，越低越保真）
    "compute_colab_auto_attach": True,       # Colab CLI 遇 503 时自动扫描并接管云端已活跃 GPU 实例（如浏览器手动开的 G4）
    "compute_ssh_host": "",                  # 常驻独立 GPU 服务器主机（AutoDL / RunPod / 内网 GPU，compute_provider=ssh_gpu 时生效）
    "compute_ssh_port": 22,                  # 常驻 GPU 服务器 SSH 端口
    "compute_ssh_user": "root",              # 常驻 GPU 服务器 SSH 用户名
    "compute_ssh_key_path": "",              # 可选 SSH 私钥路径（留空走系统默认密钥或 ssh-agent）
    "compute_ssh_remote_comfy_port": 8188,   # 远端 ComfyUI 端口
    "compute_ssh_remote_ctrl_port": 8199,    # 远端控制通道端口（可选，0=不转发）
    "h3_speed_tier": "custom",               # H3 推理档位：custom（按下方手动步数/TeaCache）| quality | balanced | fast
    "vlm_qc_enabled": True,                  # 热卡在线 VLM 视觉质检：每镜生成完自动抽帧打分，画风漂移/假表情/镜内硬切时趁热卡当场重抽
    "vlm_qc_model": "auto",
    "vlm_qc_network_retries": 1,             # 仅重试现有素材评分，不生成新视频
    "vlm_qc_min_score": 6.3,                 # 在线质检最低及格分（0~10）
    "vlm_qc_max_retries": 1,                 # 单镜热卡自动重抽上限（0~2）
    "qc_fail_policy": "block_render",        # 重抽用完仍未过质检：block_render（保留素材标红，合成成片/批量超分前拦截，默认）| warn（只提示）| block（生成时直接丢弃）
    "asr_qc_enabled": True,                  # 热卡原生对白 ASR 听写质检：校验标准普通话清晰度与台词完整性，不达标自动重抽
    "asr_qc_min_ratio": 0.85,                # ASR 逐字覆盖率最低门槛（0.50~1.00）
    "voice_qc_enabled": True,                # 跨镜声纹音色一致性门禁（MFCC13 + YIN 基频，拦截同角色跨镜变声）
    "voice_qc_min_sim": 0.62,                # 跨镜声纹最低相似度门槛（0.45~0.90，实测同人 >=0.65、异人 <=0.58）
    "h3_precision": "bf16",                  # bf16（高精无量化 40GB + Qwen3-VL INT8，80G/96G 推荐）| int8（21GB 轻量速出，24G 适用）
    "h3_resolution": "768p",                 # 768p（768x1344 官方原生高清画质，推荐）| 576p（576x1024 剧情速出）
    "h3_steps": 18,                          # MiniMax-H3 默认采样步数（18步 BF16 + Spectrum 无损加速，兼顾速度与原生质感，12~30 可调）
    "h3_ref_image_size": "max",              # ref2va 角色参考图分辨率：max（2048px 短边保真锁脸，推荐）| match
    "face_lock_enabled": False,              # 真人生物特征逐帧锁脸（FaceFusion HyperSwap 256 + GPEN-BFR-512，真人微电影推荐开启）
    "face_lock_backend": "auto",             # auto（有远端 GPU 控制通道优先 CUDA 秒级锁脸，否则降级本机）| remote_gpu | local
    "face_lock_model": "hyperswap_1b_256",   # 真人锁脸模型（hyperswap_1b_256 保留皱纹与多角度）
    "face_lock_enhancer": "gpen_bfr_512",    # 真人皮肤纹理还原器（gpen_bfr_512 保留五官清晰与眼神光，none 关闭）
    "face_lock_enhancer_blend": 65,          # 纹理融合权重（0~100，60~70 还原清晰眼神光与五官锐度；超分阶段另由 matte blend 防油）
    "face_lock_color_match": True,           # 锁脸后自动对齐原片片场光影色温（仅拦截 B>218 真油斑，绝不压暗白皙肤色与眼神光）
    "face_lock_temporal_blend": 0.0,         # 锁脸后时序降噪强度（默认 0.0 杜绝糊眼糊嘴；仅抖动严重时微调 0.05~0.15）
    "face_lock_angle_adaptive": True,        # 大角度/远近景自适应掩码（box+occlusion+region）与景别权重收敛
    "face_lock_skip_if_sim_ge": 0.62,        # 原生 512 维 ArcFace 已达该阈值时自动跳过 256px 换脸防 3/4 侧脸被磨皮塑料化（0=始终强制换脸）
    "face_lock_facefusion_dir": "",          # FaceFusion 安装目录（留空自动查找 ~/.filmkit/facefusion）
    "audio_jcut_sec": 0.0,                   # 电影级 J-Cut 声画前导时长（秒，0=关闭，避免普通切镜人声抢话叠音）
    "audio_lcut_sec": 0.0,                   # 电影级 L-Cut 声音延尾时长（秒，0=关闭；反应镜仍由 true_lcut_enabled 精准衔接）
    "bgm_emotion_curve": False,              # 动态三幕/逐镜 BGM 情绪音量包络（默认关闭，避免背景乐随标签频繁忽大忽小）
    "bgm_vocal_pocket": True,                # BGM 人声 2.2kHz 频段雕刻让位 + 短乐无缝自动循环
    "scene_color_match": False,              # 同场景跨镜曝光与白平衡自动对齐（默认关闭，避免按远景第1镜把特写肤色拉灰）
    "true_lcut_enabled": True,               # 说话镜切反应镜自动真 L-Cut（画面提前切入反应镜，原声尾句自然说完）
    "mandarin_strict_clone": True,           # 语音克隆强制纯普通话文本清洗与普通话指令（仅克隆音色，去方言口音）
    "shot_loudness_match": True,             # 多镜拼接前逐镜人声响度自动对齐（统一至 -16 LUFS，静音空镜不动）
    "film_mastering": "none",                # 整片电影母带封装：none（默认原生直出零色偏锐化）| auto | luminous_porcelain | luminous_portrait | natural_2383 | cinema_35mm | natural_doc | clean_digital
    "portrait_look": "auto",                 # 人物肤质与面光审美档位：auto（现代默认白皙通透，边塞/战损自动保留电影粗粝）| luminous_fair | natural_balanced | gritty_cinema
    "room_tone": "none",                     # 同场景连续底噪：none（保留 H3 原生现场底噪，不二次叠加合成粉噪）| auto | warm_indoor | office_ac | street_distant | night_quiet | rain_window | hall_air
    "room_tone_volume": 0.04,                # 连续底噪音量（0.0~0.25，开启时极轻黏合切镜）
    "subtitle_karaoke": False,               # 词级卡点渐亮字幕（默认关闭，保持纯净影视单行字幕高级感）
    "adapt_video_to_speech": True,           # 台词长于画面时无感微缓速延展画面匹配配音，避免人声加速发赶或切镜截断
    "face_id_qc_enabled": True,              # 生物特征人脸余弦相似度门禁（装有 InsightFace 或 FaceFusion 时严格拦截变脸）
    "face_id_min_sim": 0.55,                 # 人脸向量余弦相似度最低阈值（0.35~0.85）
    "multi_shot_enabled": True,              # 商业多镜通道（Seedance 2.0/2.5 & Kling 3.0）自动将同场景分镜编组生成
    "lip_redrive_mode": "auto",              # 后期配音像素级口型重驱动后端：auto | latentsync | musetalk | infinitetalk | off
    "compute_with_indextts": False,          # H3 原生音画模式默认不装 IndexTTS-2（省 2 分钟冷启）；切 InfiniteTalk/IndexTTS 时可勾选
    "compute_gdrive_cache": True,            # 默认开启 Colab Google Drive 模型缓存，下次免重下
    "compute_gdrive_dir": "/content/drive/MyDrive/filmkit_models",
    "compute_auto_start": False,
    "compute_auto_shutdown_min": 15,
    "compute_hourly_cu_rate": 12.0,
    "monthly_budget_usd": 0.0,               # 月度预算软警戒线（USD，0 表示不限，超限在看板提示）
    "daily_cu_limit": 0.0,                   # 日算力消耗软警戒线（Colab CU，0 表示不限）
    "default_aspect": "vertical",
    "default_transition": "cut",
    "default_subtitle_preset": "cinema_sub",
    "default_export_profile": "clean_film",  # clean_film（去说话人前缀/无片头尾卡/自然淡出）| standard（标准花字短剧）
    "publish_agent_url": "",                       # 可选：推模式下的本机分发代理地址；留空时由 Mac 代理主动来取任务（拉模式，推荐）
    "publish_agent_token": "",                     # 本机 Mac 分发代理 Bearer Token（与 ~/.secrets/filmkit_publish_token 一致）
    "publish_default_mode": "draft",               # draft（自动上传填表保存草稿，最稳）| publish（自动提交/定时发布）
    "publish_dedup_remux": True,                   # 为各平台做 FFmpeg -c copy 无损差异化重封，消除全网同 MD5 搬运限流
    "cdn_s3_endpoint": "",                         # S3 / MinIO 对象存储端点（如 http://minio.memento.svc.cluster.local:9000）
    "cdn_s3_bucket": "memento",                    # 对象存储桶名
    "cdn_s3_access_key": "",                       # 对象存储 Access Key
    "cdn_s3_secret_key": "",                       # 对象存储 Secret Key
    "cdn_s3_prefix": "filmkit-cdn",                # CDN 媒体前缀（严禁写入 filmkit-backups/）
    "cdn_s3_region": "us-east-1",                  # S3 签名区域
    "cdn_public_base_url": "",                     # 可选公网 CDN 域名（配置后 HLS/视频可直接 302 边缘加速分发）
    "cdn_auto_upload": False,                      # 快封/成片落地后自动同步 HLS 与 MP4 到对象存储 CDN
    "wan_steps": 20,                               # 本地开源 Wan 2.2 采样步数（12~35）
    "wan_cfg": 3.5,                                # 本地开源 Wan 2.2 CFG 引导系数
    "wan_shift": 5.0,                              # 本地开源 Wan 2.2 SD3 Shift 调度参数
    "output_fps": 24,                              # 成片电影原生帧率（24fps 消除 24->30 硬复制卡顿，轻综艺可按需切 30）
    "h3_scene_mode": True,                         # MiniMax-H3 演播台默认整场戏原生多镜头模式（10~15 秒防呆板拼凑）
    "h3_face_closeup_refs": True,                  # 自动从定妆照裁出 1024x1024 大脸特写增强锁脸
    "h3_multi_angle_refs": True,                   # 存在 3/4 侧脸参考照时自动挂载防转头/OTS 变脸
    "h3_turbo_draft_takes": 0,                     # Turbo 8 步快抽草稿次数（0=默认 18 步全精度+Spectrum 直出无口型漂移，按需可设 2~4）
    "h3_upscale_engine": "seedvr2",                # 确认剧情后 1080P 超分后端：seedvr2（演播台实际默认）| h3_latent（H3原生3D潜空间超分）
    "h3_sol_vae_enabled": True,                    # 自动优先启用高速蒸馏 Sol-H3-VAE 解码
    "h3_sol_attn_enabled": False,                  # 可选启用 NVIDIA SolAttentionPatch Triton 稀疏注意力加速
    "h3_save_video_latent": True,                  # 生成时随片落盘 24 通道原始视频 Latent 供零损直超 1080P
    "h3_auto_character_loras": True,               # 自动按出场角色装配 films/_loras 下已练好的 H3 角色 LoRA 与触发词
    "cinema_audio_polish": False,                  # 演播台母带封装可选电影 ADR 对白精修（默认关闭，保留 H3 原生自然现场对白）
    "neural_foley": True,                          # 演播台母带封装支持 ComfyUI MMAudio v2 / HunyuanVideo-Foley 帧级神经拟音
    "writers_room_enabled": True,                  # 多智能体编剧室（3路提案 -> 结构师 -> IBSEN飙戏 -> DSR自由起稿 -> 双层对白 -> 去AI味精修 -> 6维裁判 -> 视听导演）
    "writers_room_pitch_count": 3,                 # Stage 1a 差异化提案头脑风暴路数（1~3，3=智斗/险逃/背刺择优）
    "writers_room_max_rounds": 2,                  # 编剧室审稿-改稿自动迭代最大轮次（1~4）
    "writers_room_target_score": 85,               # 编剧室达标分数线（未达标自动打回定向重写）
    "writers_room_thinking": True,                 # Gemini 编剧/审稿阶段开启深度思考模式
    "writers_room_dsr_prose": True,                # DSR 自由文学创作阶段（零 JSON 枷锁纯文学写活后再编译结构化剧本）
    "writers_room_ibsen_roleplay": True,           # IBSEN 隔离多角色分身片场飙戏（盲视对手底牌激发真博弈台词）
    "writers_room_humanizer": True,                # huoren-write 中文活人感去 AI 味精修关（破折号/排比/书面腔清洗 + 自动回滚）
    "writers_room_architect_model": "",            # 可选：故事结构师专用模型（留空自动选 Gemini 4 Carbon 或主网关）
    "writers_room_dialogue_model": "",             # 可选：对白医生去 AI 味专用模型（如 claude-sonnet-4-6）
    "writers_room_dialogue_base_url": "",          # 可选：对白医生独立 OpenAI 兼容网关地址（实现跨模型接力）
    "writers_room_dialogue_api_key": "",           # 可选：对白医生独立 API Key（接口自动脱敏）
    "writers_room_critic_model": "",               # 可选：严苛裁判专用模型
    "writers_room_director_model": "",             # 可选：视听导演分镜转译模型（留空走 Gemini 4 Neon）
}


_VALID_ENGINE_OVERRIDES = frozenset({"", "auto", "comfy_h3", "comfy_wan22", "gemini_omni", "openai_compat"})
_VALID_OVERLAY_POSITIONS = frozenset({"bottom_right", "bottom_left", "top_right", "top_left", "center"})


def _normalize_engine_override(val: Any) -> str:
    s = str(val or "").strip().lower()
    return s if s in _VALID_ENGINE_OVERRIDES else ""


def _normalize_overlay_pos(val: Any) -> str:
    s = str(val or "").strip().lower()
    return s if s in _VALID_OVERLAY_POSITIONS else "bottom_right"


def _normalize_continuity(data: Any) -> dict[str, Any]:
    raw = data if isinstance(data, dict) else {}

    def _clean_map(m: Any) -> dict[str, str]:
        if not isinstance(m, dict):
            return {}
        out: dict[str, str] = {}
        for k, v in m.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs:
                out[ks] = vs
        return out

    threads_raw = raw.get("plot_threads")
    threads = [str(x).strip() for x in (threads_raw or []) if str(x or "").strip()] if isinstance(threads_raw, list) else []
    from filmkit import writers_room as _wr
    ledger = _wr.normalize_story_ledger(raw.get("story_ledger"))
    return {
        "wardrobe": _clean_map(raw.get("wardrobe")),
        "props": _clean_map(raw.get("props")),
        "injuries": _clean_map(raw.get("injuries")),
        "time_of_day": str(raw.get("time_of_day") or "").strip(),
        "weather": str(raw.get("weather") or "").strip(),
        "plot_threads": threads[:20],
        "notes": str(raw.get("notes") or "").strip(),
        "story_ledger": ledger,
    }


def make_slug(text: str, prefix: str = "item") -> str:
    s = _SLUG_RE.sub("_", (text or "").strip()).strip("_").lower()
    return s or f"{prefix}_{uuid.uuid4().hex[:6]}"


class StudioStore:
    def __init__(self, db_path: Path, *, db_url: str | None = None):
        db_path = Path(db_path)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        self._asset_root = self._data_root().resolve()
        self._lock = threading.RLock()
        self._editing = False
        from filmkit.serve.pg_compat import open_filmkit_db
        self._conn = open_filmkit_db(db_path, db_url=db_url, timeout=15.0)
        self.is_postgres = bool(getattr(self._conn, "is_postgres", False))
        if not self.is_postgres:
            from filmkit.serve.store import backup_before_schema
            shot_columns = {r["name"] for r in self._conn.execute("PRAGMA table_info(shots)")}
            if shot_columns and "direction_json" not in shot_columns:
                backup_before_schema(self._conn, db_path, "shots_direction")
            elif self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='episode_reviews'").fetchone():
                backup_before_schema(self._conn, db_path, "script_revision_previews")
            else:
                backup_before_schema(self._conn, db_path, "episode_reviews")
        with self._lock:
            self._conn.executescript(_SCHEMA)
            self._migrate()
            self._recover_interrupted_batch_jobs_locked()
            self._conn.commit()
        self._ensure_default_project()

    def lock_batch(self, scope):
        from filmkit.pipeline.render_cache import digest, lock_output
        directory = self.db_path.parent / "batch_locks" / digest(scope)
        directory.mkdir(parents=True, exist_ok=True)
        try:
            return lock_output(directory)
        except SystemExit:
            return None

    def _recover_interrupted_batch_jobs_locked(self) -> int:
        """进程重启时把持久化表中残留 running=True 的批量记录回收为 interrupted=True，保留进度与错误日志。"""
        rows = self._conn.execute("SELECT scope_key, payload_json FROM batch_jobs").fetchall()
        recovered = 0
        now = time.time()
        for r in rows:
            try:
                data = json.loads(r["payload_json"] or "{}")
            except Exception:
                continue
            if not isinstance(data, dict) or not data.get("running"):
                continue
            data["running"] = False
            data["interrupted"] = True
            data["updated_at"] = now
            errs = list(data.get("errors") or [])
            note = "服务重启导致批量任务中断，已完成分镜已自动保存，可再次点击续跑"
            if not any("中断" in str(x) for x in errs):
                errs.append(note)
            data["errors"] = errs[-50:]
            guard = self.lock_batch(r["scope_key"])
            if guard is None:
                continue
            with guard:
                recovered += self._conn.execute(
                    "UPDATE batch_jobs SET payload_json=?, updated_at=? WHERE scope_key=? AND payload_json=?",
                    (json.dumps(data, ensure_ascii=False), now, r["scope_key"], r["payload_json"]),
                ).rowcount
        return recovered

    def recover_abandoned_batches(self):
        with self._lock, self._conn:
            return self._recover_interrupted_batch_jobs_locked()

    def _migrate(self):
        """对历史库做安全增量迁移，避免旧数据丢失。"""
        migrations = [
            ("projects", "preset", "TEXT NOT NULL DEFAULT 'suspense_anime'"),
            ("projects", "continuity_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("projects", "lorebook_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("projects", "owner_id", "TEXT NOT NULL DEFAULT ''"),
            ("projects", "tenant_id", "TEXT NOT NULL DEFAULT 'default'"),
            ("projects", "visibility", "TEXT NOT NULL DEFAULT 'team'"),
            ("characters", "rate", "TEXT NOT NULL DEFAULT '+0%'"),
            ("characters", "pitch", "TEXT NOT NULL DEFAULT '+0Hz'"),
            ("characters", "voice_ref_path", "TEXT NOT NULL DEFAULT ''"),
            ("characters", "voice_ref_text", "TEXT NOT NULL DEFAULT ''"),
            ("characters", "lora_path", "TEXT NOT NULL DEFAULT ''"),
            ("characters", "lora_trigger", "TEXT NOT NULL DEFAULT ''"),
            ("characters", "lora_strength", "REAL NOT NULL DEFAULT 0.85"),
            ("characters", "lora_base_model", "TEXT NOT NULL DEFAULT 'wan22'"),
            ("characters", "lora_status", "TEXT NOT NULL DEFAULT ''"),
            ("characters", "lora_dataset_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("characters", "voice_card_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("episodes", "subtitle_preset", "TEXT NOT NULL DEFAULT 'manga_gold'"),
            ("episodes", "title_banner", "TEXT NOT NULL DEFAULT ''"),
            ("episodes", "end_card", "TEXT NOT NULL DEFAULT ''"),
            ("episodes", "duck_bgm", "INTEGER NOT NULL DEFAULT 1"),
            ("episodes", "bgm_volume", "REAL NOT NULL DEFAULT 0.32"),
            ("episodes", "story_confirmed", "INTEGER NOT NULL DEFAULT 0"),
            ("episodes", "story_confirmed_at", "REAL NOT NULL DEFAULT 0"),
            ("episodes", "script_review_status", "TEXT NOT NULL DEFAULT 'draft'"),
            ("episodes", "script_approved_at", "REAL NOT NULL DEFAULT 0"),
            ("episodes", "script_approved_by", "TEXT NOT NULL DEFAULT ''"),
            ("episodes", "script_review_hash", "TEXT NOT NULL DEFAULT ''"),
            ("episodes", "export_profile", "TEXT NOT NULL DEFAULT 'standard'"),
            ("episodes", "bpm", "REAL NOT NULL DEFAULT 0.0"),
            ("episodes", "writers_room_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("shots", "transition", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "sfx", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "fx", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "acting", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "voice_space", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "overlay_text", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "shot_scale", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "camera_angle", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "eyeline", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "lip_sync", "INTEGER NOT NULL DEFAULT 0"),
            ("shots", "link_prev", "INTEGER NOT NULL DEFAULT 0"),
            ("shots", "scene_id", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "direction_json", "TEXT NOT NULL DEFAULT '{}'"),
            ("shots", "last_frame_path", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "emotion", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "audio_bridge", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "speaker_side", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "trim_start", "REAL NOT NULL DEFAULT 0.0"),
            ("shots", "trim_end", "REAL NOT NULL DEFAULT 0.0"),
            ("shots", "engine_override", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "product_overlay_path", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "product_overlay_pos", "TEXT NOT NULL DEFAULT 'bottom_right'"),
            ("shots", "driving_video_path", "TEXT NOT NULL DEFAULT ''"),
            ("shots", "keyframes_json", "TEXT NOT NULL DEFAULT '[]'"),
            ("shots", "audio_gain", "REAL NOT NULL DEFAULT 1.0"),
            ("shots", "inpaint_mask_json", "TEXT NOT NULL DEFAULT ''"),
            ("usage_logs", "project_id", "TEXT NOT NULL DEFAULT ''"),
            ("usage_logs", "episode_id", "TEXT NOT NULL DEFAULT ''"),
            ("usage_logs", "compute_units", "REAL NOT NULL DEFAULT 0.0"),
            ("publish_jobs", "collection_name", "TEXT NOT NULL DEFAULT ''"),
            ("publish_jobs", "auto_submit", "INTEGER NOT NULL DEFAULT 0"),
        ]
        for table, col, spec in migrations:
            cols = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if col not in cols:
                self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {spec}")
        # 存量已确认剧集迁移回填：升级新增 episode_reviews 表时保留原有已确认状态，不误退回「复核新画面」
        missing_reviews = self._conn.execute(
            "SELECT e.id FROM episodes e "
            "LEFT JOIN episode_reviews r ON r.episode_id = e.id "
            "WHERE e.story_confirmed = 1 AND r.episode_id IS NULL"
        ).fetchall()
        for r in missing_reviews:
            eid = r["id"]
            selection = self._review_snapshot(self._selection_rows(eid))
            self._conn.execute(
                "INSERT OR IGNORE INTO episode_reviews(episode_id, selection_json) VALUES (?, ?)",
                (eid, json.dumps(selection)),
            )
        # 迁移后补建多租户/高频状态查询复合索引
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_projects_tenant_created ON projects(tenant_id, created_at DESC)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_pub_status_agent ON publish_jobs(status, agent_job_id)")
        self._conn.execute("CREATE INDEX IF NOT EXISTS idx_usage_ep_created ON usage_logs(episode_id, created_at DESC)")
        # 一次性幂等清理老库残留的旧版负优化默认值，写入标记避免覆写用户后续手动开启的设置
        mig_row = self._conn.execute(
            "SELECT value_json FROM settings WHERE key='v5115_clean_defaults_migrated'"
        ).fetchone()
        if not mig_row:
            legacy_clean_map: dict[str, tuple[Any, Any]] = {
                "upscale_matte_blend": (True, False),
                "scene_color_match": (True, False),
                "room_tone": ("auto", "none"),
                "film_mastering": ("auto", "none"),
            }
            for s_key, (old_val, new_val) in legacy_clean_map.items():
                cur_row = self._conn.execute(
                    "SELECT value_json FROM settings WHERE key=?", (s_key,)
                ).fetchone()
                if not cur_row:
                    continue
                try:
                    cur_val = json.loads(cur_row["value_json"])
                except Exception:
                    continue
                if cur_val == old_val:
                    self._conn.execute(
                        "UPDATE settings SET value_json=? WHERE key=?",
                        (json.dumps(new_val, ensure_ascii=False), s_key),
                    )
            self._conn.execute(
                "INSERT INTO settings(key, value_json) VALUES('v5115_clean_defaults_migrated', 'true') "
                "ON CONFLICT(key) DO UPDATE SET value_json='true'"
            )

    def close(self):
        with self._lock:
            try:
                self._conn.commit()
                self._conn.close()
            except Exception:
                pass

    def backup_to(self, dst_path: Path, *, keep_latest: int = 7, prune_prefix: str = "") -> Path:
        """零停机一致性热备份：SQLite 走 Online Backup API，PostgreSQL 导出带完整性校验的 SQLite 快照。"""
        if self.is_postgres:
            from filmkit.serve.db_backend import export_pg_snapshot_to_sqlite
            export_pg_snapshot_to_sqlite(self._conn, Path(dst_path), lock=self._lock)
            return Path(dst_path)
        from filmkit.serve.security import sqlite_online_backup
        sqlite_online_backup(
            self._conn, Path(dst_path), lock=self._lock, keep_latest=keep_latest, prune_prefix=prune_prefix,
        )
        return Path(dst_path)

    def record_external_platform_metric(
        self,
        project_id: str,
        *,
        platform: str,
        views: int,
        hook_3s_rate: float = 0.0,
        retention_30s_rate: float = 0.0,
        completion_rate: float = 0.0,
        avg_watch_sec: float = 0.0,
        likes: int = 0,
        shares: int = 0,
        comments: int = 0,
        episode_id: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        mid = f"extm_{uuid.uuid4().hex[:10]}"
        now = time.time()
        plat = str(platform or "weixin_channels").strip().lower()
        row = {
            "id": mid,
            "project_id": str(project_id),
            "episode_id": str(episode_id or ""),
            "platform": plat,
            "views": max(0, int(views or 0)),
            "hook_3s_rate": round(max(0.0, min(100.0, float(hook_3s_rate or 0.0))), 2),
            "retention_30s_rate": round(max(0.0, min(100.0, float(retention_30s_rate or 0.0))), 2),
            "completion_rate": round(max(0.0, min(100.0, float(completion_rate or 0.0))), 2),
            "avg_watch_sec": round(max(0.0, float(avg_watch_sec or 0.0)), 1),
            "likes": max(0, int(likes or 0)),
            "shares": max(0, int(shares or 0)),
            "comments": max(0, int(comments or 0)),
            "note": str(note or "")[:240],
            "recorded_at": now,
        }
        with self._lock:
            self._conn.execute(
                "INSERT INTO external_platform_metrics "
                "(id, project_id, episode_id, platform, views, hook_3s_rate, retention_30s_rate, "
                "completion_rate, avg_watch_sec, likes, shares, comments, note, recorded_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    row["id"], row["project_id"], row["episode_id"], row["platform"],
                    row["views"], row["hook_3s_rate"], row["retention_30s_rate"],
                    row["completion_rate"], row["avg_watch_sec"],
                    row["likes"], row["shares"], row["comments"], row["note"], row["recorded_at"],
                ),
            )
            self._conn.commit()
        return row

    def list_external_platform_metrics(
        self,
        project_id: str | None = None,
        *,
        days: int = 90,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        since = time.time() - max(1, int(days or 90)) * 86400.0
        lim = max(1, min(1000, int(limit or 200)))
        with self._lock:
            if project_id:
                rows = self._conn.execute(
                    "SELECT * FROM external_platform_metrics "
                    "WHERE project_id = ? AND recorded_at >= ? ORDER BY recorded_at DESC LIMIT ?",
                    (str(project_id), since, lim),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM external_platform_metrics "
                    "WHERE recorded_at >= ? ORDER BY recorded_at DESC LIMIT ?",
                    (since, lim),
                ).fetchall()
        return [dict(r) for r in rows]

    def _ensure_default_project(self):
        if self.list_projects():
            return
        proj = self.create_project(
            name="默认漫剧系列",
            slug="default_series",
            style="anime cinematic style, rich dramatic lighting, clean linework, masterpiece, high detail",
            aspect="vertical",
        )
        self.create_episode(proj["id"], title="第1集", slug="ep01", aspect="vertical", engine="external")

    # ---------- Settings ----------
    def get_settings(self) -> dict[str, Any]:
        out = dict(DEFAULT_SETTINGS)
        with self._lock:
            rows = self._conn.execute("SELECT key, value_json FROM settings").fetchall()
        for r in rows:
            if r["key"] == "v5115_clean_defaults_migrated":
                continue
            try:
                out[r["key"]] = json.loads(r["value_json"])
            except Exception:
                pass
        return out

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        allowed = set(DEFAULT_SETTINGS.keys())
        with self._lock, self._conn:
            for k, v in patch.items():
                if k not in allowed:
                    continue
                self._conn.execute(
                    "INSERT INTO settings(key, value_json) VALUES(?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
                    (k, json.dumps(v, ensure_ascii=False)),
                )
        return self.get_settings()

    # ---------- Projects ----------
    def list_projects(self, user: dict[str, Any] | None = None, *, with_counts=False) -> list[dict[str, Any]]:
        counts = """
            , (SELECT COUNT(*) FROM episodes WHERE project_id=p.id) AS episode_count
            , (SELECT COUNT(*) FROM characters WHERE project_id=p.id) AS character_count
            , (SELECT COUNT(*) FROM scenes WHERE project_id=p.id) AS scene_count
        """ if with_counts else ""
        with self._lock:
            rows = self._conn.execute(f"SELECT p.* {counts} FROM projects p ORDER BY p.created_at DESC").fetchall()
            all_projs = [dict(r) for r in rows]
        if not user or str(user.get("role") or "admin") == "admin":
            return all_projs
        uid = str(user.get("id") or "")
        tid = str(user.get("tenant_id") or "default")
        out: list[dict[str, Any]] = []
        for p in all_projs:
            p_tid = str(p.get("tenant_id") or "default")
            p_vis = str(p.get("visibility") or "team")
            p_own = str(p.get("owner_id") or "")
            if p_tid != tid:
                continue
            if p_vis == "team" or not p_own or p_own == uid:
                out.append(p)
        return out

    def get_project(self, pid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
            return dict(row) if row else None

    def create_project(self, name: str, slug: str = "", style: str = "", aspect: str = "vertical",
                       default_engine: str = "external", preset: str = "chinese_viral_skit",
                       owner_id: str = "", tenant_id: str = "default", visibility: str = "team") -> dict[str, Any]:
        now = time.time()
        pid = uuid.uuid4().hex[:10]
        base_slug = make_slug(slug or name, "proj")
        final_slug = base_slug
        vis = visibility if visibility in ("team", "private") else "team"
        with self._lock:
            suffix = 1
            while self._conn.execute("SELECT 1 FROM projects WHERE slug=?", (final_slug,)).fetchone():
                suffix += 1
                final_slug = f"{base_slug}_{suffix}"
            self._conn.execute(
                "INSERT INTO projects(id,name,slug,style,aspect,default_engine,bgm_path,preset,owner_id,tenant_id,visibility,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pid, name.strip(), final_slug, style.strip(), aspect, default_engine, "",
                 (preset or "suspense_anime").strip(), (owner_id or "").strip(),
                 (tenant_id or "default").strip() or "default", vis, now, now),
            )
            self._conn.commit()
        return self.get_project(pid)

    def update_project(self, pid: str, **fields) -> dict[str, Any] | None:
        allowed = {"name", "style", "aspect", "default_engine", "bgm_path", "preset", "visibility", "tenant_id"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "visibility" in updates and updates["visibility"] not in ("team", "private"):
            updates["visibility"] = "team"
        if not updates:
            return self.get_project(pid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE projects SET {sql} WHERE id=?", (*updates.values(), pid))
            self._conn.commit()
        return self.get_project(pid)

    def get_project_continuity(self, pid: str) -> dict[str, Any]:
        proj = self.get_project(pid)
        if not proj:
            return _normalize_continuity({})
        try:
            parsed = json.loads(proj.get("continuity_json") or "{}")
        except Exception:
            parsed = {}
        return _normalize_continuity(parsed)

    def update_project_continuity(self, pid: str, data: dict[str, Any], *, merge: bool = False) -> dict[str, Any] | None:
        if not self.get_project(pid):
            return None
        cur = self.get_project_continuity(pid) if merge else _normalize_continuity({})
        incoming = data if isinstance(data, dict) else {}
        if merge:
            for mk in ("wardrobe", "props", "injuries"):
                if isinstance(incoming.get(mk), dict):
                    merged_map = dict(cur[mk])
                    for k, v in incoming[mk].items():
                        ks, vs = str(k or "").strip(), str(v or "").strip()
                        if ks and vs:
                            merged_map[ks] = vs
                    cur[mk] = merged_map
            for sk in ("time_of_day", "weather", "notes"):
                if incoming.get(sk) is not None and str(incoming.get(sk)).strip():
                    cur[sk] = str(incoming.get(sk)).strip()
            if isinstance(incoming.get("plot_threads"), list):
                seen = list(cur["plot_threads"])
                for item in incoming["plot_threads"]:
                    s = str(item or "").strip()
                    if s and s not in seen:
                        seen.append(s)
                cur["plot_threads"] = seen[:20]
            if isinstance(incoming.get("story_ledger"), dict):
                from filmkit import writers_room as _wr
                cur["story_ledger"] = _wr.merge_story_ledger(cur.get("story_ledger"), incoming["story_ledger"])
            norm = _normalize_continuity(cur)
        else:
            merged = dict(self.get_project_continuity(pid))
            for key in ("wardrobe", "props", "injuries", "time_of_day", "weather", "plot_threads", "notes", "story_ledger"):
                if key in incoming and incoming[key] is not None:
                    merged[key] = incoming[key]
            norm = _normalize_continuity(merged)
        now = time.time()
        with self._lock:
            self._conn.execute(
                "UPDATE projects SET continuity_json=?, updated_at=? WHERE id=?",
                (json.dumps(norm, ensure_ascii=False), now, pid),
            )
            self._conn.commit()
        return norm

    def format_continuity_prompt(self, pid: str, *, ledger=None, include_ledger: bool = True) -> str:
        c = self.get_project_continuity(pid)
        lines: list[str] = []
        if c["time_of_day"] or c["weather"]:
            tw = ", ".join(x for x in (c["time_of_day"], c["weather"]) if x)
            lines.append(f"- Time & Weather: {tw}")
        if c["wardrobe"]:
            items = "; ".join(f"{k}: {v}" for k, v in c["wardrobe"].items())
            lines.append(f"- Character Wardrobe: {items}")
        if c["props"]:
            items = "; ".join(f"{k}: {v}" for k, v in c["props"].items())
            lines.append(f"- Carried Props / Objects: {items}")
        if c["injuries"]:
            items = "; ".join(f"{k}: {v}" for k, v in c["injuries"].items())
            lines.append(f"- Physical State / Injuries / Makeup: {items}")
        if include_ledger:
            if c["plot_threads"]:
                lines.append(f"- Active Plot Threads: {' | '.join(c['plot_threads'])}")
            if c["notes"]:
                lines.append(f"- Continuity Notes: {c['notes']}")
            from filmkit import writers_room as _wr
            ld_txt = _wr.format_story_ledger_prompt(c.get("story_ledger") if ledger is None else ledger)
            if ld_txt:
                lines.append(ld_txt)
        return "\n".join(lines)

    def get_story_ledger(self, pid: str) -> dict[str, Any]:
        from filmkit import writers_room as _wr
        return _wr.normalize_story_ledger(self.get_project_continuity(pid).get("story_ledger"))

    def episode_history(self, pid, eid):
        episodes = sorted(self.list_episodes(pid), key=lambda e: (e["created_at"], e["id"]))
        index = next(i for i, episode in enumerate(episodes) if episode["id"] == eid)
        return list(reversed(episodes[:index])), episodes[index + 1:]

    def writing_context(self, ep):
        """旧集重写只用之前已发生的剧情。全季大纲仍保留后续计划。"""
        from filmkit import writers_room as wr
        pid = ep["project_id"]
        previous, later = self.episode_history(pid, ep["id"])
        number = len(previous) + 1
        groups = []
        fingerprint = None
        for episode in previous[:3]:
            rows = self.list_shots(episode["id"])
            if rows:
                groups.append(rows)
                if fingerprint is None:
                    fingerprint = wr.extract_episode_structure_fingerprint(episode, rows)
        ledger = self.get_story_ledger(pid)
        prior_report = (previous[0].get("writers_room_report") or {}) if previous else {}
        prior = prior_report.get("ledger_after") or (ep.get("writers_room_report") or {}).get("ledger_before")
        if prior is not None and (later or ep.get("writers_room_report")):
            ledger = wr.normalize_story_ledger(prior)
        else:
            # 老项目没有按集快照，至少隔离有明确集号的历史事实。
            def before(value):
                tag = re.match(r"^(?:ep\s*|第\s*)?(\d+)(?:集|\b)", str(value or "").strip(), re.I)
                return not tag or int(tag[1]) < number

            ledger["episode_log"] = [x for x in ledger["episode_log"] if before(x)]
            ledger["trope_cooldown"] = [x for x in ledger["trope_cooldown"] if before(x.get("ep"))]
            ledger["open_hooks"] = [x for x in ledger["open_hooks"] if before(x.get("planted_ep"))]
            for hook in ledger["paid_off_hooks"]:
                if before(hook["planted_ep"]) and not before(hook["resolved_ep"]) and hook["planted_ep"]:
                    ledger["open_hooks"].append({k: hook[k] for k in ("id", "setup", "planted_ep", "urgency")})
            ledger["paid_off_hooks"] = [x for x in ledger["paid_off_hooks"] if before(x["resolved_ep"]) and before(x["planted_ep"])]
        return {
            "episode_num": number, "story_ledger": ledger,
            "lorebook_entries": [x for x in self.get_lorebook(pid) if x["episode_num"] < number],
            "continuity_summary": self.format_continuity_prompt(pid, ledger=ledger),
            "prev_fingerprint": fingerprint, "season_plan": self.get_season_plan(pid) if hasattr(self, "get_season_plan") else {},
            "style_exemplars": wr.extract_style_exemplars(groups, limit=6),
        }, not later

    def update_story_ledger(self, pid: str, data: dict[str, Any], *, merge: bool = True, episode_tag: str = "") -> dict[str, Any] | None:
        if not self.get_project(pid):
            return None
        from filmkit import writers_room as _wr
        if merge:
            new_ld = _wr.merge_story_ledger(self.get_story_ledger(pid), data, episode_tag=episode_tag)
        else:
            new_ld = _wr.normalize_story_ledger(data)
        self.update_project_continuity(pid, {"story_ledger": new_ld}, merge=False)
        return new_ld

    def get_lorebook(self, pid: str) -> list[dict[str, Any]]:
        proj = self.get_project(pid)
        if not proj:
            return []
        try:
            raw = json.loads(proj.get("lorebook_json") or "[]")
        except Exception:
            raw = []
        from filmkit import lorebook as _lb
        return _lb.merge_lore_entries([], raw if isinstance(raw, list) else [])

    def update_lorebook(self, pid: str, entries: list[dict[str, Any]], *, merge: bool = True) -> list[dict[str, Any]] | None:
        if not self.get_project(pid):
            return None
        from filmkit import lorebook as _lb
        cur = self.get_lorebook(pid) if merge else []
        merged = _lb.merge_lore_entries(cur, entries)
        now = time.time()
        with self._lock:
            self._conn.execute(
                "UPDATE projects SET lorebook_json=?, updated_at=? WHERE id=?",
                (json.dumps(merged, ensure_ascii=False), now, pid),
            )
            self._conn.commit()
        return merged

    def query_lorebook(
        self,
        pid: str,
        query_text: str = "",
        *,
        entities: list[str] | None = None,
        current_ep: int = 99,
        top_k: int = 20,
    ) -> list[dict[str, Any]]:
        entries = self.get_lorebook(pid)
        if not entries:
            return []
        if not (query_text or "").strip() and not entities:
            return entries[: max(1, int(top_k))]
        from filmkit import lorebook as _lb
        return _lb.query_lorebook_hybrid(
            entries, query_text, entities=entities, current_ep=current_ep, top_k=top_k,
        )

    def rebuild_lorebook(self, pid: str) -> list[dict[str, Any]] | None:
        if not self.get_project(pid):
            return None
        from filmkit import lorebook as _lb
        eps = sorted(self.list_episodes(pid), key=lambda e: float(e.get("created_at") or 0.0))
        extracted: list[dict[str, Any]] = []
        for idx, ep in enumerate(eps, 1):
            shots = self.list_shots(ep["id"])
            extracted.extend(_lb.extract_lore_entries_from_episode(ep, shots, episode_num=idx))
        # 同时把项目当前 Story Ledger 中手填/历史伏笔合入 Lorebook，避免手工条目丢失
        ld = self.get_story_ledger(pid)
        extracted.extend(
            _lb.extract_lore_entries_from_writers_room({"updated_story_ledger": ld}, episode_num=max(1, len(eps)))
        )
        return self.update_lorebook(pid, extracted, merge=True)

    def delete_project(self, pid: str) -> bool:
        with self._lock, self._conn:
            eps = self._conn.execute("SELECT id FROM episodes WHERE project_id=?", (pid,)).fetchall()
            for e in eps:
                eid = e["id"]
                self._conn.execute("DELETE FROM shots WHERE episode_id=?", (eid,))
                for tbl in ("episode_reviews", "publish_jobs", "script_reviews", "script_annotations", "script_revisions", "script_revision_previews"):
                    self._conn.execute(f"DELETE FROM {tbl} WHERE episode_id=?", (eid,))
                self._conn.execute("DELETE FROM batch_jobs WHERE scope_key=?", (f"episode:{eid}",))
            chars = self._conn.execute("SELECT id FROM characters WHERE project_id=?", (pid,)).fetchall()
            for ch in chars:
                self._conn.execute("DELETE FROM lora_jobs WHERE character_id=?", (ch["id"],))
            self._conn.execute("DELETE FROM batch_jobs WHERE scope_key=?", (f"project:{pid}",))
            self._conn.execute("DELETE FROM episodes WHERE project_id=?", (pid,))
            self._conn.execute("DELETE FROM characters WHERE project_id=?", (pid,))
            self._conn.execute("DELETE FROM scenes WHERE project_id=?", (pid,))
            self._conn.execute("DELETE FROM props WHERE project_id=?", (pid,))
            cur = self._conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            return cur.rowcount > 0

    # ---------- Characters ----------
    def _hydrate_character(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        try:
            d["lora_dataset"] = json.loads(d.pop("lora_dataset_json", "[]") or "[]")
        except Exception:
            d["lora_dataset"] = []
        d["lora_path"] = str(d.get("lora_path") or "").strip()
        d["lora_trigger"] = str(d.get("lora_trigger") or "").strip()
        d["lora_strength"] = float(d.get("lora_strength") if d.get("lora_strength") is not None else 0.85)
        d["lora_base_model"] = str(d.get("lora_base_model") or "wan22").strip()
        d["lora_status"] = str(d.get("lora_status") or "").strip()
        from filmkit import writers_room as _wr
        raw_vc = d.pop("voice_card_json", "{}")
        d["voice_card"] = _wr.normalize_voice_card(raw_vc)
        return d

    def list_characters(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM characters WHERE project_id=? ORDER BY created_at ASC", (project_id,)
            ).fetchall()
            return [self._hydrate_character(r) for r in rows]

    def get_character(self, cid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM characters WHERE id=?", (cid,)).fetchone()
            return self._hydrate_character(row) if row else None

    def create_character(self, project_id: str, name: str, role: str = "", look: str = "",
                         voice: str = "zh-CN-YunxiNeural", reference_path: str = "",
                         rate: str = "+0%", pitch: str = "+0Hz", voice_ref_path: str = "",
                         voice_ref_text: str = "", voice_card: dict[str, Any] | None = None) -> dict[str, Any]:
        now = time.time()
        cid = uuid.uuid4().hex[:10]
        from filmkit import writers_room as _wr
        vc_json = json.dumps(_wr.normalize_voice_card(voice_card), ensure_ascii=False)
        with self._lock:
            self._conn.execute(
                "INSERT INTO characters(id,project_id,name,role,look,voice,rate,pitch,reference_path,voice_ref_path,voice_ref_text,voice_card_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cid, project_id, name.strip(), role.strip(), look.strip(),
                 voice.strip() or "zh-CN-YunxiNeural",
                 (rate or "+0%").strip(), (pitch or "+0Hz").strip(),
                 reference_path.strip(), voice_ref_path.strip(), (voice_ref_text or "").strip(), vc_json, now, now),
            )
            self._conn.commit()
        return self.get_character(cid)

    def upsert_character_by_name(self, project_id: str, name: str, voice: str = "", look: str = "") -> dict[str, Any]:
        clean = (name or "").strip()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM characters WHERE project_id=? AND name=?", (project_id, clean)
            ).fetchone()
            if row:
                return dict(row)
        return self.create_character(project_id, clean, look=look, voice=voice or "zh-CN-YunxiNeural")

    def update_character(self, cid: str, **fields) -> dict[str, Any] | None:
        allowed = {
            "name", "role", "look", "voice", "rate", "pitch", "reference_path",
            "voice_ref_path", "voice_ref_text",
            "lora_path", "lora_trigger", "lora_strength", "lora_base_model", "lora_status",
        }
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "lora_dataset" in fields and isinstance(fields["lora_dataset"], list):
            updates["lora_dataset_json"] = json.dumps(fields["lora_dataset"], ensure_ascii=False)
        if "voice_card" in fields and fields["voice_card"] is not None:
            from filmkit import writers_room as _wr
            updates["voice_card_json"] = json.dumps(_wr.normalize_voice_card(fields["voice_card"]), ensure_ascii=False)
        if not updates:
            return self.get_character(cid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE characters SET {sql} WHERE id=?", (*updates.values(), cid))
            self._conn.commit()
        return self.get_character(cid)

    def capture_character_voice(self, cid: str, previous: str, path: str) -> bool:
        """采样期间用户上传的音色和并发镜头已选定的基准始终优先。"""
        with self._lock:
            updated = self._conn.execute(
                "UPDATE characters SET voice_ref_path=?, updated_at=? WHERE id=? AND voice_ref_path=?",
                (path, time.time(), cid, previous),
            )
            self._conn.commit()
            return updated.rowcount == 1

    def delete_character(self, cid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM characters WHERE id=?", (cid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Scenes (常驻场景空景库 Scene Bible) ----------
    def list_scenes(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM scenes WHERE project_id=? ORDER BY created_at ASC", (project_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_scene(self, scid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM scenes WHERE id=?", (scid,)).fetchone()
            return dict(row) if row else None

    def create_scene(self, project_id: str, name: str, description: str = "",
                     reference_path: str = "") -> dict[str, Any]:
        now = time.time()
        scid = uuid.uuid4().hex[:10]
        with self._lock:
            self._conn.execute(
                "INSERT INTO scenes(id,project_id,name,description,reference_path,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (scid, project_id, name.strip(), description.strip(), reference_path.strip(), now, now),
            )
            self._conn.commit()
        return self.get_scene(scid)

    def update_scene(self, scid: str, **fields) -> dict[str, Any] | None:
        allowed = {"name", "description", "reference_path"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.get_scene(scid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE scenes SET {sql} WHERE id=?", (*updates.values(), scid))
            self._conn.commit()
        return self.get_scene(scid)

    def delete_scene(self, scid: str) -> bool:
        with self._lock:
            self._conn.execute("UPDATE shots SET scene_id='' WHERE scene_id=?", (scid,))
            cur = self._conn.execute("DELETE FROM scenes WHERE id=?", (scid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Props / Weapon / Gear Bible (v3.3) ----------
    def list_props(self, project_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM props WHERE project_id=? ORDER BY created_at ASC", (project_id,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_prop(self, prid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM props WHERE id=?", (prid,)).fetchone()
            return dict(row) if row else None

    def create_prop(
        self,
        project_id: str,
        name: str,
        category: str = "weapon",
        description: str = "",
        reference_path: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        prid = uuid.uuid4().hex[:10]
        cat = str(category or "weapon").strip().lower()
        if cat not in ("weapon", "gear", "vehicle", "artifact"):
            cat = "weapon"
        with self._lock:
            self._conn.execute(
                "INSERT INTO props(id,project_id,name,category,description,reference_path,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (prid, project_id, name.strip(), cat, description.strip(), reference_path.strip(), now, now),
            )
            self._conn.commit()
        return self.get_prop(prid)

    def update_prop(self, prid: str, **fields) -> dict[str, Any] | None:
        allowed = {"name", "category", "description", "reference_path"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "category" in updates and str(updates["category"]).strip().lower() not in ("weapon", "gear", "vehicle", "artifact"):
            updates["category"] = "weapon"
        if not updates:
            return self.get_prop(prid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE props SET {sql} WHERE id=?", (*updates.values(), prid))
            self._conn.commit()
        return self.get_prop(prid)

    def delete_prop(self, prid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM props WHERE id=?", (prid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Persistent Batch Jobs ----------
    def save_batch_job(self, scope_key: str, kind: str, payload: dict[str, Any]) -> None:
        now = time.time()
        clean = dict(payload)
        clean["updated_at"] = float(clean.get("updated_at") or now)
        with self._lock:
            self._conn.execute(
                "INSERT INTO batch_jobs(scope_key, kind, payload_json, updated_at) VALUES(?, ?, ?, ?) "
                "ON CONFLICT(scope_key) DO UPDATE SET kind=excluded.kind, payload_json=excluded.payload_json, updated_at=excluded.updated_at",
                (scope_key, kind, json.dumps(clean, ensure_ascii=False), now),
            )
            self._conn.commit()

    def get_batch_job(self, scope_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM batch_jobs WHERE scope_key=?", (scope_key,)
            ).fetchone()
        if not row:
            return None
        try:
            data = json.loads(row["payload_json"] or "{}")
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def list_batch_jobs(self, kind: str | None = None) -> dict[str, dict[str, Any]]:
        with self._lock:
            if kind:
                rows = self._conn.execute(
                    "SELECT scope_key, payload_json FROM batch_jobs WHERE kind=? ORDER BY updated_at DESC",
                    (kind,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT scope_key, payload_json FROM batch_jobs ORDER BY updated_at DESC"
                ).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            try:
                data = json.loads(r["payload_json"] or "{}")
                if isinstance(data, dict):
                    out[r["scope_key"]] = data
            except Exception:
                pass
        return out

    # ---------- Episodes ----------
    @contextmanager
    def edit_transaction(self):
        """时间线、剧本修订可组合多次写入，只在最外层提交或回滚。"""
        with self._lock:
            if self._editing:
                yield
                return
            with self._conn:
                self._conn.execute("BEGIN IMMEDIATE")
                self._editing = True
                try:
                    yield
                finally:
                    self._editing = False

    def _data_root(self) -> Path:
        root = self.db_path.parent
        return root.parent if root.name == ".filmkit_serve" else root

    @staticmethod
    def _active_candidate_from_row(active_candidate_id: str, candidates_json: str) -> dict[str, Any]:
        if not candidates_json or candidates_json == "[]":
            return {}
        cands = json.loads(candidates_json or "[]")
        active = next((c for c in cands if c.get("id") == active_candidate_id), None)
        if active is None and cands:
            active = cands[-1]
        return active or {}

    def _selection_rows(self, eid, *, full=False):
        columns = "*" if full else "id, sort_order, updated_at, active_candidate_id, candidates_json"
        return self._conn.execute(
            f"SELECT {columns} FROM shots WHERE episode_id=? ORDER BY sort_order, id", (eid,)
        ).fetchall()

    def _candidate_path(self, rel):
        if not rel:
            return None
        try:
            path = (self._asset_root / rel.lstrip("/")).resolve()
            return path if path.is_relative_to(self._asset_root) else None
        except (OSError, ValueError, RuntimeError):
            return None

    def candidate_stamp(self, candidate, cache):
        """一次请求内相同文件只查一次状态。缺失、空文件及无效路径都不可用。"""
        from filmkit.pipeline.render_cache import file_stamp
        rel = str(candidate.get("path") or "")
        if rel not in cache:
            path = self._candidate_path(rel)
            try:
                cache[rel] = file_stamp(path) if path else None
            except (OSError, ValueError):
                cache[rel] = None
        return cache[rel]

    @staticmethod
    def candidate_revision(stamp):
        from filmkit.pipeline.render_cache import digest
        return digest(stamp)[:16] if stamp else "missing"

    @staticmethod
    def preview_version(shots, story_text=""):
        """绑定剧情正文、分镜和选用素材，不包含未选备份的文件状态。"""
        from filmkit.pipeline.render_cache import digest
        ignored = {"updated_at", "tts_preview_path", "candidates", "active_candidate", "active_candidate_id"}
        return digest([str(story_text or "").strip(), {
            shot["id"]: ({k: v for k, v in shot.items() if k not in ignored},
                         active.get("id"), active.get("revision"))
            for shot, active in shots
        }])

    def _review_snapshot(self, rows, expected_version=None, story_text=""):
        from filmkit.pipeline.render_cache import SourceDigests
        sources = SourceDigests()
        selection = {}
        preview = []
        for row in rows:
            active = self._active_candidate_from_row(row["active_candidate_id"], row["candidates_json"])
            origin = active.get("origin_id") or active.get("id", "")
            item = {"origin": origin, "files": [], "stamps": {}}
            stamp = None
            path = self._candidate_path(active.get("path"))
            if path:
                stamp, signature = sources.snapshot(path)
                if signature:
                    item["files"].append(signature)
                    item["stamps"][active["id"]] = stamp
            if expected_version is not None:
                if active:
                    active["revision"] = self.candidate_revision(stamp)
                preview.append((self._hydrate_shot(row), active))
            selection[row["id"]] = item
        if expected_version is not None and self.preview_version(preview, story_text) != expected_version:
            raise ValueError("预览后分镜或选用素材已变化，请复核新画面后再确认")
        return selection

    @staticmethod
    @lru_cache(maxsize=4096)
    def _preview_digest(path, stamp):
        """旧审核记录没有文件状态。只在浏览时按当前文件状态复用校验结果。"""
        from filmkit.pipeline.render_cache import file_digest, file_stamp
        signature = file_digest(path)
        if not signature or file_stamp(path) != stamp:
            raise OSError("读取期间素材已变化")
        return signature

    def _selection_matches(self, reviewed, selections, *, verify_files=False, sources=None, stamps=None):
        """浏览时核对文件状态，旧快照和变化文件比对内容。超分前始终校验 SHA-256。"""
        from filmkit.pipeline.render_cache import SourceDigests
        if not selections or not isinstance(reviewed, dict) or len(reviewed) != len(selections):
            return False
        if verify_files and sources is None:
            sources = SourceDigests()
        if stamps is None:
            stamps = {}
        for row, active in selections:
            item = reviewed.get(row["id"])
            if not isinstance(item, dict) or item.get("origin") != (active.get("origin_id") or active.get("id", "")):
                return False
            # 剧情可以在首帧阶段确认，超分必须逐镜有明确选用并复核过的动态片。
            if active.get("kind") not in ("clip", "video") or active.get("id") != row["active_candidate_id"]:
                return False
            if not active.get("path") or not isinstance(item.get("files"), list) or not item["files"]:
                return False
            try:
                if verify_files:
                    path = self._candidate_path(active["path"])
                    signature = sources(path) if path else None
                else:
                    stamp = self.candidate_stamp(active, stamps)
                    if not stamp:
                        return False
                    saved = item.get("stamps")
                    if isinstance(saved, dict) and saved.get(active["id"]) in (stamp, list(stamp)):
                        continue
                    path = self._candidate_path(active["path"])
                    if not path:
                        return False
                    signature = self._preview_digest(path, stamp)
                if not signature or signature not in item["files"]:
                    return False
            except (OSError, ValueError):
                return False
        return True

    def _selections(self, rows):
        return [(row, self._active_candidate_from_row(row["active_candidate_id"], row["candidates_json"]))
                for row in rows]

    @staticmethod
    def _parse_review(raw):
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (ValueError, TypeError):
            return None

    def media_reviewed(self, eid, *, verify_files=False, sources=None):
        with self._lock:
            row = self._conn.execute(
                "SELECT selection_json FROM episode_reviews JOIN episodes ON episodes.id=episode_id "
                "WHERE episode_id=? AND story_confirmed=1", (eid,)).fetchone()
            if not row:
                return False
            rows = self._selection_rows(eid)
        return self._selection_matches(self._parse_review(row[0]), self._selections(rows),
                                       verify_files=verify_files, sources=sources)

    def _hydrate_episode(self, row: sqlite3.Row | dict, *, media_confirmed: bool | None = None) -> dict[str, Any]:
        d = dict(row)
        d["duck_bgm"] = bool(d.get("duck_bgm", 1))
        d["story_confirmed"] = bool(d.get("story_confirmed", 0))
        if media_confirmed is None:
            d["media_confirmed"] = d["story_confirmed"] and self.media_reviewed(d["id"])
        else:
            d["media_confirmed"] = d["story_confirmed"] and bool(media_confirmed)
        d["story_confirmed_at"] = float(d.get("story_confirmed_at") or 0.0)
        raw_srs = str(d.get("script_review_status") or "draft").strip().lower()
        d["script_review_status"] = raw_srs if raw_srs in ("draft", "reviewing", "changes_requested", "approved") else "draft"
        d["script_approved_at"] = float(d.get("script_approved_at") or 0.0)
        d["script_approved_by"] = str(d.get("script_approved_by") or "")
        d["script_review_hash"] = str(d.get("script_review_hash") or "")
        d["export_profile"] = (d.get("export_profile") or "standard").strip() or "standard"
        d["bpm"] = max(0.0, float(d.get("bpm") or 0.0))
        try:
            wr_raw = json.loads(d.pop("writers_room_json", "{}") or "{}")
            d["writers_room_report"] = wr_raw if isinstance(wr_raw, dict) and wr_raw else None
        except Exception:
            d["writers_room_report"] = None
        return d

    def list_episodes(self, project_id: str, *, with_stats=False) -> list[dict[str, Any]]:
        """同一项目只读剧集和精简分镜两次，文件检查和 JSON 解析均在数据库锁外。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT e.*, r.selection_json AS _review FROM episodes e "
                "LEFT JOIN episode_reviews r ON r.episode_id=e.id AND e.story_confirmed=1 "
                "WHERE e.project_id=? ORDER BY e.created_at DESC", (project_id,)
            ).fetchall()
            shot_rows = []
            if rows and (with_stats or any(r["_review"] for r in rows)):
                query = (
                    "SELECT s.episode_id, s.id, s.shot_type, s.duration, s.active_candidate_id, s.candidates_json "
                    "FROM episodes e JOIN shots s ON s.episode_id=e.id WHERE e.project_id=?"
                )
                if not with_stats:
                    query += " AND e.story_confirmed=1"
                shot_rows = self._conn.execute(query, (project_id,)).fetchall()
        by_episode = {}
        for shot in shot_rows:
            by_episode.setdefault(shot["episode_id"], []).append(shot)
        episodes = []
        stamps = {}
        for row in rows:
            selections = self._selections(by_episode.get(row["id"], ()))
            data = dict(row)
            reviewed = self._parse_review(data.pop("_review"))
            confirmed = self._selection_matches(reviewed, selections, stamps=stamps)
            ep = self._hydrate_episode(data, media_confirmed=confirmed)
            if with_stats:
                ready = sum(
                    bool(self.candidate_stamp(active, stamps)) if active else shot["shot_type"] == "comfy"
                    for shot, active in selections
                )
                duration = sum(float(shot["duration"] or 0) for shot, _ in selections)
                ep.update(shot_count=len(selections), ready_count=ready, total_duration=round(duration, 1))
            episodes.append(ep)
        return episodes

    def get_episode(self, eid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM episodes WHERE id=?", (eid,)).fetchone()
        return self._hydrate_episode(row) if row else None

    def create_episode(self, project_id: str, title: str, slug: str = "", aspect: str = "vertical",
                       engine: str = "external", story_text: str = "",
                       subtitle_preset: str = "", title_banner: str = "",
                       export_profile: str = "", bpm: float = 0.0) -> dict[str, Any]:
        now = time.time()
        eid = uuid.uuid4().hex[:10]
        ep_slug = make_slug(slug or title, f"ep_{eid[:4]}")
        st = self.get_settings()
        proj = self.get_project(project_id)
        proj_preset = (proj or {}).get("preset") or ""
        default_profile = "viral_skit" if proj_preset == "chinese_viral_skit" else (st.get("default_export_profile") or "clean_film")
        default_sub = "skit_variety" if proj_preset == "chinese_viral_skit" else (st.get("default_subtitle_preset") or "manga_gold")
        preset = subtitle_preset or default_sub
        profile = (export_profile or default_profile).strip() or "clean_film"
        if profile not in ("viral_skit", "clean_film", "standard"):
            profile = "clean_film"
        bpm_val = max(0.0, min(240.0, float(bpm or 0.0)))
        with self._lock:
            self._conn.execute(
                "INSERT INTO episodes(id,project_id,title,slug,aspect,engine,transition,transition_duration,"
                "subtitle_preset,title_banner,duck_bgm,bgm_volume,"
                "bgm_path,story_text,last_task_id,story_confirmed,story_confirmed_at,export_profile,bpm,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (eid, project_id, title.strip(), ep_slug, aspect, engine, "fade", 0.35,
                 preset, title_banner.strip(), 1, 0.32, "", story_text, "", 0, 0.0, profile, bpm_val, now, now),
            )
            self._conn.commit()
        return self.get_episode(eid)

    def update_episode(self, eid: str, *, expected_version: str | None = None, require_media=False, **fields) -> dict[str, Any] | None:
        allowed = {"title", "slug", "aspect", "engine", "transition", "transition_duration",
                   "subtitle_preset", "title_banner", "end_card", "duck_bgm", "bgm_volume",
                   "bgm_path", "story_text", "last_task_id",
                   "story_confirmed", "story_confirmed_at",
                   "script_review_status", "script_approved_at", "script_approved_by", "script_review_hash",
                   "export_profile", "bpm", "writers_room_json"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if "writers_room_report" in fields and isinstance(fields["writers_room_report"], dict):
            updates["writers_room_json"] = json.dumps(fields["writers_room_report"], ensure_ascii=False)
        if not updates:
            return self.get_episode(eid)
        if "story_text" in updates and "script_review_status" not in updates:
            cur_ep = self.get_episode(eid)
            if cur_ep and str(cur_ep.get("story_text") or "").strip() != str(updates["story_text"] or "").strip():
                updates["story_confirmed"] = False
                updates["story_confirmed_at"] = 0.0
                if cur_ep.get("script_review_status") == "approved":
                    updates["script_review_status"] = "draft"
                    updates["script_approved_at"] = 0.0
                    updates["script_review_hash"] = ""
        if "duck_bgm" in updates:
            updates["duck_bgm"] = 1 if updates["duck_bgm"] else 0
        if "bpm" in updates:
            updates["bpm"] = max(0.0, min(240.0, float(updates["bpm"] or 0.0)))
        if "story_confirmed" in updates:
            flag = bool(updates["story_confirmed"])
            updates["story_confirmed"] = 1 if flag else 0
            if "story_confirmed_at" not in updates:
                updates["story_confirmed_at"] = time.time() if flag else 0.0
        if "export_profile" in updates and updates["export_profile"] not in ("viral_skit", "clean_film", "standard"):
            updates["export_profile"] = "standard"
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        selection = None
        if updates.get("story_confirmed"):
            # 大视频逐字节校验期间允许其他页面读写。提交时在同一事务内复查分镜和文件状态。
            with self._lock:
                previous = self._conn.execute("SELECT updated_at, story_text FROM episodes WHERE id=?", (eid,)).fetchone()
                if not previous:
                    return None
                rows = self._selection_rows(eid, full=expected_version is not None)
            selection = self._review_snapshot(rows, expected_version, previous["story_text"])
            if require_media and not self._selection_matches(selection, self._selections(rows)):
                raise ValueError("请逐镜选择可用的动态视频后再确认超分")
        with self.edit_transaction():
            if selection is None:
                self._conn.execute(f"UPDATE episodes SET {sql} WHERE id=?", (*updates.values(), eid))
            else:
                changed = self._conn.execute(
                    f"UPDATE episodes SET {sql} WHERE id=? AND updated_at=?", (*updates.values(), eid, previous[0])
                )
                if changed.rowcount != 1 or self._selection_rows(eid, full=expected_version is not None) != rows:
                    raise ValueError("复核期间分镜已变化，请刷新后再确认")
                stamps = {}
                for row, active in self._selections(rows):
                    if active and self.candidate_stamp(active, stamps) != selection[row["id"]]["stamps"].get(active["id"]):
                        raise ValueError("复核期间素材已变化，请刷新后再确认")
                self._conn.execute("INSERT OR REPLACE INTO episode_reviews VALUES (?,?)",
                                   (eid, json.dumps(selection)))
        return self.get_episode(eid)

    def confirm_episode_story(self, eid: str, confirmed: bool = True, *, expected_version=None, require_media=False) -> dict[str, Any] | None:
        """打上或撤销「剧情已确认」标记（R-STORY-BEFORE-UPSCALE 硬门槛）。"""
        return self.update_episode(
            eid,
            expected_version=expected_version,
            require_media=require_media,
            story_confirmed=bool(confirmed),
            story_confirmed_at=time.time() if confirmed else 0.0,
        )

    def delete_episode(self, eid: str) -> bool:
        with self._lock:
            self._conn.execute("DELETE FROM shots WHERE episode_id=?", (eid,))
            for tbl in ("episode_reviews", "publish_jobs", "script_reviews", "script_annotations", "script_revisions", "script_revision_previews"):
                self._conn.execute(f"DELETE FROM {tbl} WHERE episode_id=?", (eid,))
            self._conn.execute("DELETE FROM batch_jobs WHERE scope_key=?", (f"episode:{eid}",))
            cur = self._conn.execute("DELETE FROM episodes WHERE id=?", (eid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Shots ----------
    def _hydrate_shot(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d.update(shot_direction(json.loads(d.pop("direction_json", "{}") or "{}")))
        d["cast"] = json.loads(d.pop("cast_json", "[]") or "[]")
        d["candidates"] = json.loads(d.pop("candidates_json", "[]") or "[]")
        d["lip_sync"] = bool(d.get("lip_sync", 0))
        d["link_prev"] = bool(d.get("link_prev", 0))
        d["scene_id"] = d.get("scene_id") or ""
        d["eyeline"] = d.get("eyeline") or ""
        d["last_frame_path"] = d.get("last_frame_path") or ""
        d["emotion"] = d.get("emotion") or ""
        d["audio_bridge"] = d.get("audio_bridge") or ""
        d["speaker_side"] = d.get("speaker_side") or ""
        d["trim_start"] = max(0.0, float(d.get("trim_start") or 0.0))
        d["trim_end"] = max(0.0, float(d.get("trim_end") or 0.0))
        d["engine_override"] = _normalize_engine_override(d.get("engine_override"))
        d["product_overlay_path"] = str(d.get("product_overlay_path") or "").strip()
        d["product_overlay_pos"] = _normalize_overlay_pos(d.get("product_overlay_pos"))
        d["driving_video_path"] = str(d.get("driving_video_path") or "").strip()
        try:
            d["keyframes"] = json.loads(d.pop("keyframes_json", "[]") or "[]")
        except Exception:
            d["keyframes"] = []
        d["audio_gain"] = max(0.0, min(2.0, float(d.get("audio_gain") if d.get("audio_gain") is not None else 1.0)))
        d["inpaint_mask_json"] = str(d.get("inpaint_mask_json") or "")
        active = next((c for c in d["candidates"] if c["id"] == d["active_candidate_id"]), None)
        if active is None and d["candidates"]:
            active = d["candidates"][-1]
        d["active_candidate"] = active
        return d

    def list_shots(self, episode_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM shots WHERE episode_id=? ORDER BY sort_order ASC, id ASC", (episode_id,)
            ).fetchall()
            return [self._hydrate_shot(r) for r in rows]

    def get_shot(self, sid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM shots WHERE id=?", (sid,)).fetchone()
            return self._hydrate_shot(row) if row else None

    def replace_episode_shots(self, episode_id: str, shots_data: list[dict[str, Any]], *,
                              restore_state: bool = False,
                              writers_room_report: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        now = time.time()
        ids = []
        with self.edit_transaction():
            self._conn.execute("DELETE FROM shots WHERE episode_id=?", (episode_id,))
            # 覆盖分镜意味着剧情发生变更，自动重置「剧情已确认」与前置「剧本审定通过」标记
            self._conn.execute(
                "UPDATE episodes SET story_confirmed=0, story_confirmed_at=0, "
                "script_review_status=CASE WHEN script_review_status='approved' THEN 'draft' ELSE script_review_status END, "
                "script_approved_at=CASE WHEN script_review_status='approved' THEN 0 ELSE script_approved_at END, "
                "script_review_hash=CASE WHEN script_review_status='approved' THEN '' ELSE script_review_hash END, "
                "updated_at=? WHERE id=?",
                (now, episode_id),
            )
            for idx, s in enumerate(shots_data, 1):
                # 仅服务端同集快照可带回镜号与素材，普通拆镜和新增镜头始终使用新号。
                restore = restore_state and s.get("episode_id") == episode_id and bool(s.get("id"))
                sid = s["id"] if restore else uuid.uuid4().hex[:10]
                ids.append(sid)
                self._conn.execute(
                    "INSERT INTO shots(id,episode_id,sort_order,shot_type,duration,motion,cast_json,"
                    "dialogue,subtitle,prompt,active_candidate_id,candidates_json,tts_preview_path,"
                    "transition,sfx,fx,acting,voice_space,overlay_text,shot_scale,camera_angle,eyeline,lip_sync,link_prev,scene_id,last_frame_path,emotion,audio_bridge,speaker_side,engine_override,product_overlay_path,product_overlay_pos,direction_json,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        sid, episode_id, idx,
                        s.get("shot_type", "image"),
                        float(s.get("duration") or 3.5),
                        s.get("motion") or "locked_static",
                        json.dumps(s.get("cast") or [], ensure_ascii=False),
                        s.get("dialogue") or "",
                        s.get("subtitle") or "",
                        s.get("prompt") or "",
                        (s.get("active_candidate_id") or "") if restore else "",
                        json.dumps(s.get("candidates") or [], ensure_ascii=False) if restore else "[]",
                        (s.get("tts_preview_path") or "") if restore else "",
                        s.get("transition") or "",
                        s.get("sfx") or "",
                        s.get("fx") or "",
                        s.get("acting") or "",
                        s.get("voice_space") or "",
                        s.get("overlay_text") or "",
                        s.get("shot_scale") or "",
                        s.get("camera_angle") or "",
                        s.get("eyeline") or "",
                        1 if s.get("lip_sync", bool(s.get("dialogue"))) else 0,
                        1 if s.get("link_prev") else 0,
                        s.get("scene_id") or "",
                        s.get("last_frame_path") or "",
                        s.get("emotion") or "",
                        s.get("audio_bridge") or "",
                        s.get("speaker_side") or "",
                        _normalize_engine_override(s.get("engine_override")),
                        str(s.get("product_overlay_path") or "").strip(),
                        _normalize_overlay_pos(s.get("product_overlay_pos")),
                        json.dumps(shot_direction(s), ensure_ascii=False, sort_keys=True),
                        now,
                    ),
                )
                if restore:
                    self._conn.execute(
                        "UPDATE shots SET trim_start=?,trim_end=?,keyframes_json=?,audio_gain=?,"
                        "driving_video_path=?,inpaint_mask_json=? WHERE id=?",
                        (s.get("trim_start", 0), s.get("trim_end", 0),
                         json.dumps(s.get("keyframes") or [], ensure_ascii=False), s.get("audio_gain", 1.0),
                         s.get("driving_video_path") or "", s.get("inpaint_mask_json") or "", sid),
                    )
            if writers_room_report is not None:
                # 报告与该次应用产生的镜号一起提交，重排后仍能找回原机位。
                report = {**writers_room_report, "applied_shot_ids": ids} if writers_room_report else {}
                self._conn.execute("UPDATE episodes SET writers_room_json=? WHERE id=?",
                                   (json.dumps(report, ensure_ascii=False), episode_id))
        return self.list_shots(episode_id)

    def _invalidate_script_approval_locked(self, episode_id: str, now: float | None = None) -> None:
        """剧本文本或分镜脚本变更后自动撤销前置「剧本审定通过」标记，防止改稿后沿用旧批准。"""
        if not episode_id:
            return
        ts = now if now is not None else time.time()
        self._conn.execute(
            "UPDATE episodes SET script_review_status='draft', script_approved_at=0, script_review_hash='', updated_at=? "
            "WHERE id=? AND script_review_status='approved'",
            (ts, episode_id),
        )

    _SCRIPT_MUTATION_FIELDS = frozenset({
        "direction_json",
        "duration", "cast_json", "dialogue", "subtitle", "prompt", "acting",
        "shot_scale", "camera_angle", "eyeline", "emotion", "sort_order", "scene_id",
    })

    def _invalidate_story_confirmed_locked(self, episode_id: str, now: float | None = None) -> None:
        """任意剧情相关分镜增删改排后自动重置该集「剧情已确认」标记，守牢 R-STORY-BEFORE-UPSCALE 硬门槛。"""
        if not episode_id:
            return
        ts = now if now is not None else time.time()
        self._conn.execute(
            "UPDATE episodes SET story_confirmed=0, story_confirmed_at=0, updated_at=? WHERE id=? AND story_confirmed!=0",
            (ts, episode_id),
        )

    def add_shot(self, episode_id: str, **fields) -> dict[str, Any]:
        now = time.time()
        sid = uuid.uuid4().hex[:10]
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) AS m FROM shots WHERE episode_id=?", (episode_id,)
            ).fetchone()
            order = int(row["m"]) + 1
            self._conn.execute(
                "INSERT INTO shots(id,episode_id,sort_order,shot_type,duration,motion,cast_json,"
                "dialogue,subtitle,prompt,active_candidate_id,candidates_json,tts_preview_path,scene_id,last_frame_path,speaker_side,engine_override,product_overlay_path,product_overlay_pos,lip_sync,audio_bridge,direction_json,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sid, episode_id, order,
                    fields.get("shot_type") or "image",
                    float(fields.get("duration") or 3.5),
                    fields.get("motion") or "locked_static",
                    json.dumps(fields.get("cast") or [], ensure_ascii=False),
                    fields.get("dialogue") or "",
                    fields.get("subtitle") or "",
                    fields.get("prompt") or "",
                    "", "[]", "",
                    fields.get("scene_id") or "",
                    fields.get("last_frame_path") or "",
                    fields.get("speaker_side") or "",
                    _normalize_engine_override(fields.get("engine_override")),
                    str(fields.get("product_overlay_path") or "").strip(),
                    _normalize_overlay_pos(fields.get("product_overlay_pos")),
                    int(bool(fields.get("dialogue") if fields.get("lip_sync") is None else fields["lip_sync"])),
                    fields.get("audio_bridge") or "",
                    json.dumps(shot_direction(fields), ensure_ascii=False, sort_keys=True),
                    now,
                ),
            )
            self._invalidate_story_confirmed_locked(episode_id, now)
            self._invalidate_script_approval_locked(episode_id, now)
            self._conn.commit()
        return self.get_shot(sid)

    _STORY_MUTATION_FIELDS = frozenset({
        "direction_json",
        "duration", "motion", "transition", "sfx", "fx",
        "acting", "voice_space", "overlay_text", "shot_scale", "camera_angle", "eyeline",
        "scene_id", "last_frame_path", "emotion", "audio_bridge", "speaker_side",
        "dialogue", "subtitle", "prompt",
        "sort_order", "lip_sync", "link_prev", "cast_json", "trim_start", "trim_end",
        "keyframes_json", "driving_video_path", "inpaint_mask_json", "product_overlay_path", "product_overlay_pos",
    })

    def update_shot(self, sid: str, **fields) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        for k in ("shot_type", "duration", "motion", "transition", "sfx", "fx",
                  "acting", "voice_space", "overlay_text",
                  "shot_scale", "camera_angle", "eyeline", "scene_id", "last_frame_path",
                  "emotion", "audio_bridge", "speaker_side", "trim_start", "trim_end",
                  "engine_override", "product_overlay_path", "product_overlay_pos",
                  "driving_video_path", "audio_gain", "inpaint_mask_json",
                  "dialogue", "subtitle", "prompt",
                  "active_candidate_id", "tts_preview_path", "sort_order"):
            if k in fields and fields[k] is not None:
                if k == "engine_override":
                    updates[k] = _normalize_engine_override(fields[k])
                elif k == "product_overlay_pos":
                    updates[k] = _normalize_overlay_pos(fields[k])
                elif k == "audio_gain":
                    updates[k] = max(0.0, min(2.0, float(fields[k])))
                else:
                    updates[k] = fields[k]
        for bk in ("lip_sync", "link_prev"):
            if bk in fields and fields[bk] is not None:
                updates[bk] = 1 if fields[bk] else 0
        if "cast" in fields and fields["cast"] is not None:
            updates["cast_json"] = json.dumps(fields["cast"], ensure_ascii=False)
        if "keyframes" in fields and fields["keyframes"] is not None:
            from filmkit.pipeline import keyframes as kf_mod
            updates["keyframes_json"] = json.dumps(kf_mod.normalize_keyframes(fields["keyframes"]), ensure_ascii=False)
        direction = shot_direction(fields)
        if not updates and not direction:
            return self.get_shot(sid)
        now = time.time()
        updates["updated_at"] = now
        with self.edit_transaction():
            ep_row = self._conn.execute("SELECT * FROM shots WHERE id=?", (sid,)).fetchone()
            if ep_row:
                if "dialogue" in updates and "subtitle" not in updates:
                    from filmkit.script_review import synced_subtitle
                    updates["subtitle"] = synced_subtitle(ep_row["dialogue"], ep_row["subtitle"], updates["dialogue"])
                if any(k in updates and updates[k] != ep_row[k] for k in ("dialogue", "acting", "emotion", "cast_json")):
                    updates["tts_preview_path"] = ""
                previous = json.loads(ep_row["direction_json"] or "{}")
                if "motion" in updates and updates["motion"] != ep_row["motion"] and "camera" not in direction:
                    # 旧导演文案的推镜提示不能与用户重新指定的固定镜头同时送出。
                    camera = str(previous.get("camera") or "")
                    if camera:
                        direction["camera"] = ""
                        if camera in ep_row["prompt"] and "prompt" not in updates:
                            updates["prompt"] = ep_row["prompt"].replace(camera, "", 1).strip()
                if direction:
                    merged = {**previous, **direction}
                    updates["direction_json"] = json.dumps(merged, ensure_ascii=False, sort_keys=True)
            sql = ", ".join(f"{k}=?" for k in updates)
            story_changed = ep_row and any(
                ep_row[k] != value and (k in self._STORY_MUTATION_FIELDS or
                                        (k == "shot_type" and "active_candidate_id" not in updates))
                for k, value in updates.items()
            )
            script_changed = ep_row and any(
                ep_row[k] != value and k in self._SCRIPT_MUTATION_FIELDS
                for k, value in updates.items()
            )
            self._conn.execute(f"UPDATE shots SET {sql} WHERE id=?", (*updates.values(), sid))
            if story_changed and ep_row:
                self._invalidate_story_confirmed_locked(ep_row["episode_id"], now)
            if script_changed and ep_row:
                self._invalidate_script_approval_locked(ep_row["episode_id"], now)
        return self.get_shot(sid)

    def add_shot_candidate(self, sid: str, *, path: str, kind: str, source: str,
                           derived_from: str = "") -> dict[str, Any] | None:
        with self._lock, self._conn:
            self._conn.execute("BEGIN IMMEDIATE")
            return self._append_candidate(sid, path, kind, source, derived_from)

    def _append_candidate(self, sid, path, kind, source, derived_from):
        shot = self.get_shot(sid)
        if not shot:
            return None
        cands = list(shot["candidates"])
        cid = uuid.uuid4().hex[:8]
        cands.append({
            "id": cid,
            "path": path,
            "kind": kind,
            "source": source,
            "created_at": time.time(),
        })
        shot_type = "clip" if kind == "clip" else "image"
        if derived_from:
            from filmkit.pipeline.render_cache import SourceDigests
            parent = shot.get("active_candidate") or {}
            eid = shot["episode_id"]
            if parent.get("id") != derived_from or not self.media_reviewed(eid):
                raise ValueError("确认版本已变化，停止回写过期超分片段")
            cands[-1]["origin_id"] = parent.get("origin_id") or derived_from
            root = self._data_root()
            reviewed = json.loads(self._conn.execute(
                "SELECT selection_json FROM episode_reviews WHERE episode_id=?", (eid,)).fetchone()[0])
            files = reviewed[sid]["files"]
            sources = SourceDigests()
            stamp, signature = sources.snapshot(root / path.lstrip("/"))
            original = sources(root / parent["path"].lstrip("/"))
            if not signature or not original or original not in files:
                raise ValueError("超分源片已变化或产物不存在")
            if signature not in files:
                files.append(signature)
            reviewed[sid].setdefault("stamps", {})[cid] = stamp
            self._conn.execute("UPDATE episode_reviews SET selection_json=? WHERE episode_id=?",
                               (json.dumps(reviewed), eid))
        self._conn.execute(
            "UPDATE shots SET candidates_json=?, active_candidate_id=?, shot_type=?, updated_at=? WHERE id=?",
            (json.dumps(cands, ensure_ascii=False), cid, shot_type, time.time(), sid),
        )
        return self.get_shot(sid)

    def reorder_shots(self, episode_id: str, shot_ids: list[str]) -> list[dict[str, Any]]:
        now = time.time()
        with self.edit_transaction():
            for idx, sid in enumerate(shot_ids, 1):
                self._conn.execute(
                    "UPDATE shots SET sort_order=?, updated_at=? WHERE id=? AND episode_id=?",
                    (idx, now, sid, episode_id),
                )
            self._invalidate_story_confirmed_locked(episode_id, now)
            self._invalidate_script_approval_locked(episode_id, now)
        return self.list_shots(episode_id)

    def delete_shot(self, sid: str) -> bool:
        with self._lock, self._conn:
            ep_row = self._conn.execute("SELECT episode_id FROM shots WHERE id=?", (sid,)).fetchone()
            cur = self._conn.execute("DELETE FROM shots WHERE id=?", (sid,))
            if cur.rowcount > 0 and ep_row:
                self._invalidate_story_confirmed_locked(ep_row["episode_id"])
                self._invalidate_script_approval_locked(ep_row["episode_id"])
            return cur.rowcount > 0

    # ---------- 前期剧情与分镜审定（v3.7.0：审定报告、逐镜批注、修订历史、状态机） ----------
    def episode_script_hash(self, eid: str) -> str:
        from filmkit.script_review import compute_script_hash

        ep = self.get_episode(eid)
        if not ep:
            return ""
        shots = self.list_shots(eid)
        return compute_script_hash(ep.get("story_text", ""), shots)

    def is_script_approved_fresh(self, eid: str) -> bool:
        ep = self.get_episode(eid)
        if not ep or ep.get("script_review_status") != "approved":
            return False
        saved_hash = str(ep.get("script_review_hash") or "").strip()
        if not saved_hash:
            return False
        return saved_hash == self.episode_script_hash(eid)

    def set_script_review_decision(
        self,
        eid: str,
        status: str,
        *,
        reviewer: str = "",
        note: str = "",
    ) -> dict[str, Any] | None:
        st_val = str(status or "draft").strip().lower()
        if st_val not in ("draft", "reviewing", "changes_requested", "approved"):
            raise ValueError(f"不支持的审定状态: {status}")
        ep = self.get_episode(eid)
        if not ep:
            return None
        now = time.time()
        rev_by = (reviewer or "").strip()
        cur_hash = self.episode_script_hash(eid)
        if st_val == "approved":
            updated = self.update_episode(
                eid,
                script_review_status="approved",
                script_approved_at=now,
                script_approved_by=rev_by or "导演",
                script_review_hash=cur_hash,
            )
        else:
            updated = self.update_episode(
                eid,
                script_review_status=st_val,
                script_approved_at=0.0,
                script_approved_by=rev_by,
                script_review_hash="",
            )
        if (note or "").strip():
            sev = "error" if st_val == "changes_requested" else "info"
            self.add_script_annotation(
                eid, note.strip(), severity=sev, author=rev_by or "导演",
            )
        return updated

    def save_script_review(self, eid: str, report: dict[str, Any]) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:10]
        now = time.time()
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO script_reviews(id,episode_id,method,overall_score,scores_json,verdict,summary,findings_json,metrics_json,script_hash,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    rid, eid,
                    str(report.get("method") or "rules"),
                    int(report.get("overall_score") or 0),
                    json.dumps(report.get("scores") or {}, ensure_ascii=False),
                    str(report.get("verdict") or "needs_revision"),
                    str(report.get("summary") or ""),
                    json.dumps(report.get("findings") or [], ensure_ascii=False),
                    json.dumps(report.get("metrics") or {}, ensure_ascii=False),
                    str(report.get("script_hash") or ""),
                    now,
                ),
            )
            # 若仍处于草稿态，首次审稿自动推进为 reviewing
            self._conn.execute(
                "UPDATE episodes SET script_review_status='reviewing', updated_at=? WHERE id=? AND script_review_status='draft'",
                (now, eid),
            )
        return self.get_latest_script_review(eid) or {"id": rid, **report, "created_at": now}

    def _hydrate_script_review(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        return {
            "id": d["id"],
            "episode_id": d["episode_id"],
            "method": d["method"],
            "overall_score": int(d["overall_score"]),
            "scores": json.loads(d.get("scores_json") or "{}"),
            "verdict": d["verdict"],
            "summary": d["summary"],
            "findings": json.loads(d.get("findings_json") or "[]"),
            "metrics": json.loads(d.get("metrics_json") or "{}"),
            "script_hash": d["script_hash"],
            "created_at": float(d["created_at"]),
        }

    def get_latest_script_review(self, eid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM script_reviews WHERE episode_id=? ORDER BY created_at DESC LIMIT 1", (eid,)
            ).fetchone()
        return self._hydrate_script_review(row) if row else None

    def add_script_annotation(
        self,
        eid: str,
        comment: str,
        *,
        shot_id: str = "",
        shot_idx: int | None = None,
        severity: str = "warn",
        author: str = "导演",
    ) -> dict[str, Any]:
        aid = uuid.uuid4().hex[:10]
        now = time.time()
        sev = severity if severity in ("error", "warn", "info") else "warn"
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO script_annotations(id,episode_id,shot_id,shot_idx,author,severity,comment,status,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (aid, eid, (shot_id or "").strip(), shot_idx, (author or "导演").strip(), sev, comment.strip(), "open", now, now),
            )
        return self.get_script_annotation(aid) or {"id": aid}

    def get_script_annotation(self, aid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM script_annotations WHERE id=?", (aid,)).fetchone()
        return dict(row) if row else None

    def list_script_annotations(self, eid: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM script_annotations WHERE episode_id=? ORDER BY CASE WHEN status='open' THEN 0 ELSE 1 END, created_at DESC",
                (eid,),
            ).fetchall()
        return [dict(r) for r in rows]

    def update_script_annotation(self, aid: str, *, status: str | None = None, comment: str | None = None) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        if status is not None and status in ("open", "resolved"):
            updates["status"] = status
        if comment is not None and comment.strip():
            updates["comment"] = comment.strip()
        if not updates:
            return self.get_script_annotation(aid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self.edit_transaction():
            self._conn.execute(f"UPDATE script_annotations SET {sql} WHERE id=?", (*updates.values(), aid))
        return self.get_script_annotation(aid)

    def delete_script_annotation(self, aid: str) -> bool:
        with self._lock, self._conn:
            cur = self._conn.execute("DELETE FROM script_annotations WHERE id=?", (aid,))
            return cur.rowcount > 0

    def save_revision_preview(self, eid: str, source_hash: str, revised: dict) -> str:
        """暂存预览供不同请求精确应用，不写入正式修订历史。"""
        token = uuid.uuid4().hex
        now = time.time()
        with self.edit_transaction():
            self._conn.execute(
                "DELETE FROM script_revision_previews WHERE created_at<? OR id IN "
                "(SELECT id FROM script_revision_previews ORDER BY created_at DESC LIMIT -1 OFFSET 63)",
                (now - 3600,),
            )
            self._conn.execute(
                "INSERT INTO script_revision_previews VALUES(?,?,?,?,?)",
                (token, eid, source_hash, json.dumps(revised, ensure_ascii=False), now),
            )
        return token

    def take_revision_preview(self, eid: str, token: str, source_hash: str) -> dict | None:
        with self.edit_transaction():
            row = self._conn.execute(
                "SELECT revised_json FROM script_revision_previews WHERE id=? AND episode_id=? "
                "AND source_hash=? AND created_at>=?", (token, eid, source_hash, time.time() - 3600),
            ).fetchone()
            if not row:
                return None
            self._conn.execute("DELETE FROM script_revision_previews WHERE id=?", (token,))
            return json.loads(row[0])

    def save_script_revision(
        self,
        eid: str,
        *,
        method: str = "rules",
        summary: str = "",
        story_text: str = "",
        shots: list[dict[str, Any]] | None = None,
        diff: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rev_id = uuid.uuid4().hex[:10]
        now = time.time()
        with self.edit_transaction():
            self._conn.execute(
                "INSERT INTO script_revisions(id,episode_id,method,summary,story_text,shots_json,diff_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?)",
                (
                    rev_id, eid, str(method or "rules"), str(summary or ""),
                    str(story_text or ""),
                    json.dumps(shots or [], ensure_ascii=False),
                    json.dumps(diff or {}, ensure_ascii=False),
                    now,
                ),
            )
        return self.get_script_revision(rev_id) or {"id": rev_id}

    def get_script_revision(self, rev_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM script_revisions WHERE id=?", (rev_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        return {
            "id": d["id"],
            "episode_id": d["episode_id"],
            "method": d["method"],
            "summary": d["summary"],
            "story_text": d["story_text"],
            "shots": json.loads(d.get("shots_json") or "[]"),
            "diff": json.loads(d.get("diff_json") or "{}"),
            "created_at": float(d["created_at"]),
        }

    def list_script_revisions(self, eid: str, *, limit: int = 12) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM script_revisions WHERE episode_id=? ORDER BY created_at DESC LIMIT ?",
                (eid, max(1, min(30, int(limit)))),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            out.append({
                "id": d["id"],
                "episode_id": d["episode_id"],
                "method": d["method"],
                "summary": d["summary"],
                "diff": json.loads(d.get("diff_json") or "{}"),
                "shot_count": len(json.loads(d.get("shots_json") or "[]")),
                "created_at": float(d["created_at"]),
            })
        return out

    # ---------- 命令行脚本出的成片自动登记成剧集 ----------
    def register_external_film(
        self,
        *,
        project_slug: str,
        episode_slug: str,
        title: str,
        rel_path: str,
        duration: float = 0.0,
        aspect: str = "vertical",
        project_name: str = "",
        note: str = "",
        shots_meta: list[dict[str, Any]] | None = None,
        characters_meta: list[dict[str, Any]] | None = None,
        tenant_id: str = "default",
        owner_id: str = "",
    ) -> dict[str, Any]:
        """把已放到 films/<项目>_<剧集>/ 下的成片登记成演播台剧集（已存在就更新）：
        - 若传入 shots_meta，自动拆分成全部真实分镜卡片（含每镜台词、景别、机位、动作提示词与单镜视频候选）；
        - 若传入 characters_meta，自动补全项目角色圣经（姓名、外貌、声纹锚点），方便后续一键续拍；
        - 若未传 shots_meta，保持向后兼容登记 1 条整片镜头；清掉 last_task_id 让整片播放直出最新母带。
        """
        t_id = (tenant_id or "default").strip() or "default"
        proj = next(
            (p for p in self.list_projects() if p["slug"] == project_slug and str(p.get("tenant_id") or "default") == t_id),
            None,
        )
        if not proj:
            proj = self.create_project(
                project_name or project_slug, slug=project_slug, aspect=aspect,
                tenant_id=t_id, owner_id=owner_id,
            )

        if characters_meta:
            existing_chars = {c["name"]: c for c in self.list_characters(proj["id"])}
            for cm in characters_meta:
                cname = str(cm.get("name") or "").strip()
                if not cname:
                    continue
                if cname not in existing_chars:
                    ch = self.create_character(
                        proj["id"],
                        name=cname,
                        look=str(cm.get("look") or ""),
                        voice=str(cm.get("voice") or ""),
                    )
                    ref_img = str(cm.get("reference_path") or cm.get("portrait_path") or "").strip()
                    ref_aud = str(cm.get("voice_ref_path") or cm.get("voice_anchor") or "").strip()
                    if ref_img or ref_aud:
                        patch_c = {}
                        if ref_img:
                            patch_c["reference_path"] = ref_img
                        if ref_aud:
                            patch_c["voice_ref_path"] = ref_aud
                        self.update_character(ch["id"], **patch_c)
                    existing_chars[cname] = ch

        ep = next((e for e in self.list_episodes(proj["id"]) if e["slug"] == episode_slug), None)
        created = ep is None
        if created:
            ep = self.create_episode(proj["id"], title=title or episode_slug, slug=episode_slug, aspect=aspect,
                                     engine="external", subtitle_preset="cinema_sub")
        self.update_episode(ep["id"], title=title or ep["title"], last_task_id="")
        is_1080p_master = (
            "1080p" in (title or "").lower()
            or "1080p" in (note or "").lower()
            or (bool(shots_meta) and all("1080p" in str(s.get("source") or "").lower() for s in shots_meta))
        )

        if shots_meta:
            rows_in = []
            for s in shots_meta:
                rows_in.append({
                    **shot_direction(s),
                    "scene_id": str(s.get("scene_id") or ""),
                    "audio_bridge": str(s.get("audio_bridge") or ""),
                    "shot_type": "clip",
                    "duration": round(float(s.get("duration") or 5.0), 2),
                    "motion": str(s.get("camera_move") or s.get("motion") or "locked_static"),
                    "cast": list(s.get("cast") or ([s["speaker"]] if s.get("speaker") else [])),
                    "dialogue": str(s.get("dialogue") or s.get("line") or ""),
                    "subtitle": str(s.get("subtitle") or s.get("dialogue") or s.get("line") or ""),
                    "prompt": str(s.get("prompt") or s.get("action") or ""),
                    "acting": str(s.get("acting") or s.get("tone") or ""),
                    "overlay_text": str(s.get("overlay_text") or s.get("overlay") or ""),
                    "shot_scale": str(s.get("shot_scale") or ""),
                    "camera_angle": str(s.get("camera_angle") or ""),
                    "eyeline": str(s.get("eyeline") or ""),
                    "emotion": str(s.get("emotion") or ""),
                    "lip_sync": bool(s.get("lip_sync", bool(s.get("dialogue") or s.get("line")))),
                })
            created_shots = self.replace_episode_shots(ep["id"], rows_in)
            for shot_row, s_meta in zip(created_shots, shots_meta):
                clip_rel = str(s_meta.get("clip_rel_path") or rel_path).lstrip("/")
                src_tag = str(s_meta.get("source") or note or "external_shot")
                self.add_shot_candidate(shot_row["id"], path=clip_rel, kind="clip", source=src_tag)
            if is_1080p_master:
                self.confirm_episode_story(ep["id"], confirmed=True)
            return {
                "project": self.get_project(proj["id"]),
                "episode": self.get_episode(ep["id"]),
                "created": created,
                "shot_count": len(created_shots),
            }

        shots = self.list_shots(ep["id"])
        dur_val = round(float(duration or 0.0), 2)
        if len(shots) != 1:
            shots = self.replace_episode_shots(ep["id"], [{
                "shot_type": "clip", "duration": dur_val, "motion": "none",
                "dialogue": note or "整片成片", "subtitle": title or "", "prompt": f"external film {rel_path}",
            }])
        else:
            self.confirm_episode_story(ep["id"], confirmed=False)
        shot = shots[0]
        same = next((c for c in shot["candidates"] if c.get("path") == rel_path), None)
        if same:
            with self._lock:
                self._conn.execute(
                    "UPDATE shots SET active_candidate_id=?, duration=CASE WHEN ?>0 THEN ? ELSE duration END, updated_at=? WHERE id=?",
                    (same["id"], dur_val, dur_val, time.time(), shot["id"]),
                )
                self._conn.commit()
        else:
            if dur_val > 0:
                self.update_shot(shot["id"], duration=dur_val)
            self.add_shot_candidate(shot["id"], path=rel_path, kind="clip", source=note or "external_film")
        if is_1080p_master:
            self.confirm_episode_story(ep["id"], confirmed=True)
        return {"project": self.get_project(proj["id"]), "episode": self.get_episode(ep["id"]), "created": created, "shot_count": len(shots)}

    # ---------- Multi-Platform Publish Jobs ----------
    def _hydrate_publish_job(self, row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        d["logs"] = json.loads(d.pop("logs_json", "[]") or "[]")
        d["collection_name"] = str(d.get("collection_name") or "")
        d["auto_submit"] = bool(d.get("auto_submit", 0))
        return d

    def list_publish_jobs(self, episode_id: str | None = None, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            if episode_id:
                rows = self._conn.execute(
                    "SELECT * FROM publish_jobs WHERE episode_id=? ORDER BY created_at DESC LIMIT ?",
                    (episode_id, int(limit)),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM publish_jobs ORDER BY created_at DESC LIMIT ?",
                    (int(limit),),
                ).fetchall()
            return [self._hydrate_publish_job(r) for r in rows]

    def get_publish_job(self, jid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM publish_jobs WHERE id=?", (jid,)).fetchone()
            return self._hydrate_publish_job(row) if row else None

    def has_completed_publish(self, episode_id: str, platform: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM publish_jobs WHERE episode_id=? AND platform=? AND status IN ('published', 'draft_saved') "
                "ORDER BY updated_at DESC LIMIT 1",
                (episode_id, platform),
            ).fetchone()
            return self._hydrate_publish_job(row) if row else None

    def create_publish_job(
        self,
        *,
        project_id: str,
        episode_id: str,
        platform: str,
        mode: str = "draft",
        title: str = "",
        description: str = "",
        tags: list[str] | None = None,
        cover_path: str = "",
        video_path: str = "",
        video_sha256: str = "",
        scheduled_at: str = "",
        collection_name: str = "",
        auto_submit: bool = False,
        status: str = "prepared",
    ) -> dict[str, Any]:
        jid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO publish_jobs(id,project_id,episode_id,platform,status,mode,title,description,"
                "tags_json,cover_path,video_path,video_sha256,scheduled_at,collection_name,auto_submit,"
                "agent_job_id,published_url,error,logs_json,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    jid, project_id, episode_id, platform, status,
                    mode if mode in ("draft", "publish") else "draft",
                    title, description, json.dumps(list(tags or []), ensure_ascii=False),
                    cover_path, video_path, video_sha256, scheduled_at,
                    str(collection_name or "").strip()[:80], 1 if auto_submit else 0,
                    "", "", "", "[]", now, now,
                ),
            )
            self._conn.commit()
        return self.get_publish_job(jid)

    def update_publish_job(self, jid: str, **fields) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        for k in (
            "status", "mode", "title", "description", "cover_path", "video_path",
            "video_sha256", "scheduled_at", "collection_name", "agent_job_id", "published_url", "error",
        ):
            if k in fields and fields[k] is not None:
                updates[k] = str(fields[k]).strip()[:80] if k == "collection_name" else fields[k]
        if "auto_submit" in fields and fields["auto_submit"] is not None:
            updates["auto_submit"] = 1 if fields["auto_submit"] else 0
        if "mode" in updates and updates["mode"] not in ("draft", "publish"):
            updates["mode"] = "draft"
        if "tags" in fields and fields["tags"] is not None:
            updates["tags_json"] = json.dumps(list(fields["tags"]), ensure_ascii=False)
        if "logs" in fields and fields["logs"] is not None:
            updates["logs_json"] = json.dumps(list(fields["logs"])[-100:], ensure_ascii=False)
        if not updates:
            return self.get_publish_job(jid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE publish_jobs SET {sql} WHERE id=?", (*updates.values(), jid))
            self._conn.commit()
        return self.get_publish_job(jid)

    def claim_publish_job(self, claim_tag: str, platforms: list[str] | None = None) -> dict[str, Any] | None:
        """拉模式：本机分发代理来取最早一条排队中的任务，原子地标成已认领。
        platforms 给了就只领这些平台的（没登录的平台的任务留在队列里，扫码后自动开始）。"""
        if platforms is not None and not platforms:
            return None
        with self._lock:
            sql = "SELECT id FROM publish_jobs WHERE status='queued' AND agent_job_id=''"
            args: tuple[Any, ...] = ()
            if platforms is not None:
                sql += f" AND platform IN ({','.join('?' * len(platforms))})"
                args = tuple(platforms)
            row = self._conn.execute(sql + " ORDER BY updated_at ASC LIMIT 1", args).fetchone()
            if not row:
                return None
            now = time.time()
            cur = self._conn.execute(
                "UPDATE publish_jobs SET status='dispatched', agent_job_id=?, updated_at=? "
                "WHERE id=? AND status='queued' AND agent_job_id=''",
                (claim_tag, now, row["id"]),
            )
            self._conn.commit()
            if cur.rowcount != 1:
                return None
        return self.get_publish_job(row["id"])

    def list_claimed_publish_jobs(self, claim_prefix: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM publish_jobs WHERE agent_job_id LIKE ? AND status NOT IN "
                "('published', 'draft_saved', 'failed', 'prepared', 'needs_publish_mode')",
                (claim_prefix + "%",),
            ).fetchall()
            return [self._hydrate_publish_job(r) for r in rows]

    def delete_publish_job(self, jid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM publish_jobs WHERE id=?", (jid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Multi-Tenant Users & RBAC ----------
    @staticmethod
    def _hash_password(password: str, salt: str) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()

    @staticmethod
    def _public_user(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
        d = dict(row)
        d.pop("password_hash", None)
        d.pop("salt", None)
        d["active"] = bool(d.get("active", 1))
        return d

    def list_users(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM users ORDER BY created_at ASC").fetchall()
            return [self._public_user(r) for r in rows]

    def get_user(self, uid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            return self._public_user(row) if row else None

    def get_user_by_username(self, username: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE username=?", (username.strip().lower(),)).fetchone()
            return self._public_user(row) if row else None

    def create_user(
        self,
        username: str,
        password: str,
        *,
        display_name: str = "",
        role: str = "editor",
        tenant_id: str = "default",
    ) -> dict[str, Any]:
        uname = re.sub(r"[^a-z0-9_.\-]", "", (username or "").strip().lower())
        if len(uname) < 2 or len(uname) > 32:
            raise ValueError("用户名需为 2~32 位字母/数字/下划线")
        if len(password or "") < 6:
            raise ValueError("用户密码长度至少 6 位")
        r = role if role in ("admin", "editor", "viewer") else "editor"
        tid = (tenant_id or "default").strip() or "default"
        uid = uuid.uuid4().hex[:10]
        salt = secrets.token_hex(16)
        phash = self._hash_password(password, salt)
        now = time.time()
        with self._lock:
            if self._conn.execute("SELECT 1 FROM users WHERE username=?", (uname,)).fetchone():
                raise ValueError(f"用户名 {uname} 已存在")
            self._conn.execute(
                "INSERT INTO users(id,username,display_name,role,password_hash,salt,tenant_id,active,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?)",
                (uid, uname, (display_name or uname).strip(), r, phash, salt, tid, 1, now, now),
            )
            self._conn.commit()
        return self.get_user(uid)

    def authenticate_user(self, username: str, password: str) -> dict[str, Any] | None:
        uname = (username or "").strip().lower()
        if not uname or not password:
            return None
        with self._lock:
            row = self._conn.execute("SELECT * FROM users WHERE username=?", (uname,)).fetchone()
        if not row or not bool(row["active"]):
            return None
        expected = self._hash_password(password, str(row["salt"] or ""))
        if not hmac.compare_digest(expected, str(row["password_hash"] or "")):
            return None
        return self._public_user(row)

    def update_user(self, uid: str, **fields) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        if fields.get("display_name") is not None:
            updates["display_name"] = str(fields["display_name"]).strip()
        if fields.get("role") in ("admin", "editor", "viewer"):
            updates["role"] = fields["role"]
        if fields.get("tenant_id") is not None:
            updates["tenant_id"] = str(fields["tenant_id"]).strip() or "default"
        if fields.get("active") is not None:
            updates["active"] = 1 if fields["active"] else 0
        if fields.get("password"):
            pwd = str(fields["password"])
            if len(pwd) < 6:
                raise ValueError("新密码长度至少 6 位")
            salt = secrets.token_hex(16)
            updates["salt"] = salt
            updates["password_hash"] = self._hash_password(pwd, salt)
        if not updates:
            return self.get_user(uid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE users SET {sql} WHERE id=?", (*updates.values(), uid))
            self._conn.commit()
        return self.get_user(uid)

    def delete_user(self, uid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM users WHERE id=?", (uid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Permanent GPU Cluster Pool ----------
    @staticmethod
    def _hydrate_gpu_node(row: sqlite3.Row, *, mask_token: bool = False) -> dict[str, Any]:
        d = dict(row)
        try:
            caps = json.loads(d.pop("capabilities_json", "[]") or "[]")
            d["capabilities"] = [str(x).strip().lower() for x in caps if str(x or "").strip()] if isinstance(caps, list) else ["h3", "seedvr2"]
        except Exception:
            d["capabilities"] = ["h3", "seedvr2"]
        d["enabled"] = bool(d.get("enabled", 1))
        d["control_token_set"] = bool(d.get("control_token"))
        if mask_token:
            d["control_token"] = ""
        return d

    def list_gpu_nodes(self, *, enabled_only: bool = False, mask_token: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            sql = "SELECT * FROM gpu_nodes" + (" WHERE enabled=1" if enabled_only else "") + " ORDER BY priority ASC, created_at ASC"
            rows = self._conn.execute(sql).fetchall()
            return [self._hydrate_gpu_node(r, mask_token=mask_token) for r in rows]

    def get_gpu_node(self, nid: str, *, mask_token: bool = False) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM gpu_nodes WHERE id=?", (nid,)).fetchone()
            return self._hydrate_gpu_node(row, mask_token=mask_token) if row else None

    def create_gpu_node(
        self,
        *,
        name: str,
        comfy_url: str,
        control_url: str = "",
        control_token: str = "",
        ssh_host: str = "",
        ssh_port: int = 22,
        ssh_user: str = "root",
        capabilities: list[str] | None = None,
        gpu_model: str = "",
        vram_gb: float = 0.0,
        max_concurrency: int = 1,
        priority: int = 100,
        enabled: bool = True,
    ) -> dict[str, Any]:
        clean_url = (comfy_url or "").strip().rstrip("/")
        if not clean_url.startswith(("http://", "https://")):
            raise ValueError("ComfyUI 节点地址必须以 http:// 或 https:// 开头")
        nid = uuid.uuid4().hex[:10]
        now = time.time()
        caps = [str(x).strip().lower() for x in (capabilities or ["h3", "seedvr2"]) if str(x or "").strip()]
        with self._lock:
            self._conn.execute(
                "INSERT INTO gpu_nodes(id,name,comfy_url,control_url,control_token,ssh_host,ssh_port,ssh_user,"
                "capabilities_json,gpu_model,vram_gb,max_concurrency,priority,enabled,status,vram_free_gb,queue_depth,"
                "last_seen,last_error,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    nid, (name or clean_url).strip(), clean_url,
                    (control_url or "").strip().rstrip("/"), (control_token or "").strip(),
                    (ssh_host or "").strip(), max(1, int(ssh_port or 22)), (ssh_user or "root").strip(),
                    json.dumps(caps, ensure_ascii=False), (gpu_model or "").strip(),
                    max(0.0, float(vram_gb or 0.0)), max(1, min(8, int(max_concurrency or 1))),
                    int(priority if priority is not None else 100), 1 if enabled else 0,
                    "unknown", 0.0, 0, 0.0, "", now, now,
                ),
            )
            self._conn.commit()
        return self.get_gpu_node(nid)

    def update_gpu_node(self, nid: str, **fields) -> dict[str, Any] | None:
        updates: dict[str, Any] = {}
        for k in ("name", "comfy_url", "control_url", "ssh_host", "ssh_user", "gpu_model", "status", "last_error"):
            if k in fields and fields[k] is not None:
                v = str(fields[k]).strip()
                if k in ("comfy_url", "control_url"):
                    v = v.rstrip("/")
                    if v and not v.startswith(("http://", "https://")):
                        raise ValueError(f"{k} 必须以 http:// 或 https:// 开头")
                updates[k] = v
        if fields.get("control_token"):
            updates["control_token"] = str(fields["control_token"]).strip()
        for nk in ("ssh_port", "max_concurrency", "priority", "queue_depth"):
            if nk in fields and fields[nk] is not None:
                updates[nk] = int(fields[nk])
        for fk in ("vram_gb", "vram_free_gb", "last_seen"):
            if fk in fields and fields[fk] is not None:
                updates[fk] = float(fields[fk])
        if "enabled" in fields and fields["enabled"] is not None:
            updates["enabled"] = 1 if fields["enabled"] else 0
        if "capabilities" in fields and isinstance(fields["capabilities"], list):
            caps = [str(x).strip().lower() for x in fields["capabilities"] if str(x or "").strip()]
            updates["capabilities_json"] = json.dumps(caps, ensure_ascii=False)
        if not updates:
            return self.get_gpu_node(nid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE gpu_nodes SET {sql} WHERE id=?", (*updates.values(), nid))
            self._conn.commit()
        return self.get_gpu_node(nid)

    def delete_gpu_node(self, nid: str) -> bool:
        with self._lock:
            cur = self._conn.execute("DELETE FROM gpu_nodes WHERE id=?", (nid,))
            self._conn.commit()
            return cur.rowcount > 0

    # ---------- Character LoRA Training Jobs ----------
    def create_lora_job(
        self,
        character_id: str,
        project_id: str,
        *,
        base_model: str = "wan22",
        trigger_word: str = "",
        rank: int = 32,
        epochs: int = 12,
        learning_rate: float = 1e-4,
        sample_count: int = 0,
        status: str = "dataset_ready",
        dataset_dir: str = "",
        output_lora_name: str = "",
        command_script: str = "",
        log_text: str = "",
    ) -> dict[str, Any]:
        jid = uuid.uuid4().hex[:10]
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO lora_jobs(id,character_id,project_id,base_model,trigger_word,rank,epochs,"
                "learning_rate,sample_count,status,progress,dataset_dir,output_lora_name,command_script,log_text,created_at,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    jid, character_id, project_id, base_model, trigger_word, int(rank), int(epochs),
                    float(learning_rate), int(sample_count), status, 0, dataset_dir, output_lora_name,
                    command_script, log_text, now, now,
                ),
            )
            self._conn.commit()
        return self.get_lora_job(jid)

    def get_lora_job(self, jid: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM lora_jobs WHERE id=?", (jid,)).fetchone()
            return dict(row) if row else None

    def list_lora_jobs(self, character_id: str, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM lora_jobs WHERE character_id=? ORDER BY created_at DESC LIMIT ?",
                (character_id, max(1, int(limit))),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_lora_job(self, jid: str, **fields) -> dict[str, Any] | None:
        allowed = {"status", "progress", "output_lora_name", "log_text", "command_script"}
        updates = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not updates:
            return self.get_lora_job(jid)
        updates["updated_at"] = time.time()
        sql = ", ".join(f"{k}=?" for k in updates)
        with self._lock:
            self._conn.execute(f"UPDATE lora_jobs SET {sql} WHERE id=?", (*updates.values(), jid))
            self._conn.commit()
        return self.get_lora_job(jid)

    # ---------- Usage & Cost Audit ----------
    def record_usage(self, *, action: str, engine: str = "", model: str = "", target_id: str = "",
                     duration_ms: int = 0, status: str = "ok", est_cost_usd: float = 0.0,
                     detail: str = "", project_id: str = "", episode_id: str = "",
                     compute_units: float = 0.0) -> dict[str, Any]:
        uid = uuid.uuid4().hex[:12]
        now = time.time()
        with self._lock:
            self._conn.execute(
                "INSERT INTO usage_logs(id,action,engine,model,target_id,duration_ms,status,est_cost_usd,detail,"
                "project_id,episode_id,compute_units,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    uid, action, engine, model, target_id, int(duration_ms), status,
                    float(est_cost_usd), detail[:300], str(project_id or ""), str(episode_id or ""),
                    float(compute_units or 0.0), now,
                ),
            )
            self._conn.commit()
        return {"id": uid, "action": action, "engine": engine, "model": model, "status": status, "created_at": now}

    def get_usage_summary(self, limit: int = 40) -> dict[str, Any]:
        now = time.time()
        day_since = now - 86400.0
        month_since = now - 30.0 * 86400.0
        st = self.get_settings()
        with self._lock:
            projects_cnt = self._conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
            episodes_cnt = self._conn.execute("SELECT COUNT(*) FROM episodes").fetchone()[0]
            shots_cnt = self._conn.execute("SELECT COUNT(*) FROM shots").fetchone()[0]
            chars_cnt = self._conn.execute("SELECT COUNT(*) FROM characters").fetchone()[0]
            scenes_cnt = self._conn.execute("SELECT COUNT(*) FROM scenes").fetchone()[0]

            by_engine = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT action, engine, model, COUNT(*) AS calls, "
                    "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                    "ROUND(SUM(est_cost_usd), 4) AS total_cost_usd, "
                    "ROUND(SUM(compute_units), 3) AS total_cu, "
                    "ROUND(AVG(duration_ms), 0) AS avg_ms "
                    "FROM usage_logs GROUP BY action, engine, model ORDER BY calls DESC"
                ).fetchall()
            ]
            by_episode = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT u.episode_id, COALESCE(MAX(e.title), u.episode_id) AS episode_title, "
                    "COALESCE(MAX(p.name), '') AS project_name, "
                    "COUNT(*) AS calls, "
                    "SUM(CASE WHEN u.status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                    "ROUND(SUM(u.est_cost_usd), 4) AS total_cost_usd, "
                    "ROUND(SUM(u.compute_units), 3) AS total_cu, "
                    "SUM(u.duration_ms) AS total_ms, "
                    "GROUP_CONCAT(DISTINCT u.engine) AS engines "
                    "FROM usage_logs u "
                    "LEFT JOIN episodes e ON e.id = u.episode_id "
                    "LEFT JOIN projects p ON p.id = COALESCE(NULLIF(u.project_id, ''), e.project_id) "
                    "WHERE u.episode_id != '' "
                    "GROUP BY u.episode_id ORDER BY MAX(u.created_at) DESC LIMIT 30"
                ).fetchall()
            ]
            totals = self._conn.execute(
                "SELECT COUNT(*) AS total_calls, "
                "SUM(CASE WHEN status='ok' THEN 1 ELSE 0 END) AS ok_calls, "
                "ROUND(COALESCE(SUM(est_cost_usd), 0), 4) AS total_cost_usd, "
                "ROUND(COALESCE(SUM(compute_units), 0), 3) AS total_cu "
                "FROM usage_logs"
            ).fetchone()
            month_cost = float(self._conn.execute(
                "SELECT ROUND(COALESCE(SUM(est_cost_usd), 0), 4) FROM usage_logs WHERE created_at >= ?",
                (month_since,),
            ).fetchone()[0] or 0.0)
            day_cu = float(self._conn.execute(
                "SELECT ROUND(COALESCE(SUM(compute_units), 0), 3) FROM usage_logs WHERE created_at >= ?",
                (day_since,),
            ).fetchone()[0] or 0.0)
            recent = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT * FROM usage_logs ORDER BY created_at DESC LIMIT ?", (int(limit),)
                ).fetchall()
            ]
        monthly_limit = float(st.get("monthly_budget_usd") or 0.0)
        daily_cu_limit = float(st.get("daily_cu_limit") or 0.0)
        return {
            "inventory": {
                "projects": projects_cnt,
                "episodes": episodes_cnt,
                "shots": shots_cnt,
                "characters": chars_cnt,
                "scenes": scenes_cnt,
            },
            "totals": {
                "calls": int(totals["total_calls"] or 0),
                "ok_calls": int(totals["ok_calls"] or 0),
                "est_cost_usd": float(totals["total_cost_usd"] or 0.0),
                "total_cu": float(totals["total_cu"] or 0.0),
            },
            "budget": {
                "month_cost_usd": month_cost,
                "monthly_budget_usd": monthly_limit,
                "month_over_budget": bool(monthly_limit > 0 and month_cost >= monthly_limit),
                "day_cu": day_cu,
                "daily_cu_limit": daily_cu_limit,
                "day_over_cu": bool(daily_cu_limit > 0 and day_cu >= daily_cu_limit),
            },
            "by_engine": by_engine,
            "by_episode": by_episode,
            "recent": recent,
        }

    # ---------- Website Watch Analytics (Public Theater Views & Retention) ----------
    def record_watch_view(
        self,
        *,
        project_id: str,
        episode_id: str,
        visitor_hash: str,
        device_type: str = "desktop",
        referrer: str = "",
        dedup_sec: float = 1800.0,
    ) -> dict[str, Any]:
        """记录一次公开放映厅剧集观看（同访客+同剧集在 dedup_sec 窗口内自动去重防刷）。"""
        now = time.time()
        vis = str(visitor_hash or "").strip()[:64] or "anon"
        dev = "mobile" if str(device_type or "").strip().lower() == "mobile" else "desktop"
        ref = str(referrer or "").strip()[:200]
        deduplicated = False
        with self._lock:
            recent_row = self._conn.execute(
                "SELECT id FROM watch_events WHERE episode_id=? AND visitor_hash=? AND created_at>=? LIMIT 1",
                (episode_id, vis, now - max(0.0, float(dedup_sec))),
            ).fetchone()
            if recent_row:
                deduplicated = True
            else:
                self._conn.execute(
                    "INSERT INTO watch_events(id,project_id,episode_id,visitor_hash,device_type,referrer,created_at) "
                    "VALUES(?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex[:12], project_id, episode_id, vis, dev, ref, now),
                )
            self._conn.execute(
                "INSERT OR IGNORE INTO watch_progress("
                "visitor_hash,episode_id,project_id,max_pct,watched_sec,duration_sec,completed,continued_next,device_type,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?)",
                (vis, episode_id, project_id, 0.0, 0.0, 0.0, 0, 0, dev, now),
            )
            self._conn.commit()
            cnt_row = self._conn.execute(
                "SELECT COUNT(*) FROM watch_events WHERE episode_id=?",
                (episode_id,),
            ).fetchone()
            views_count = int(cnt_row[0] if cnt_row else 0)
        return {"ok": True, "deduplicated": deduplicated, "views_count": views_count}

    def record_watch_progress(
        self,
        *,
        project_id: str,
        episode_id: str,
        visitor_hash: str,
        watched_sec: float = 0.0,
        duration_sec: float = 0.0,
        pct: float | None = None,
        continued_next: bool = False,
        device_type: str = "desktop",
    ) -> dict[str, Any]:
        """单调上报观众完播进度与追更下一集转化行为（同访客同剧集保留最高完播占比）。"""
        now = time.time()
        vis = str(visitor_hash or "").strip()[:64] or "anon"
        dev = "mobile" if str(device_type or "").strip().lower() == "mobile" else "desktop"
        w_sec = max(0.0, float(watched_sec or 0.0))
        d_sec = max(0.0, float(duration_sec or 0.0))
        if pct is not None:
            eff_pct = max(0.0, min(100.0, float(pct)))
        elif d_sec > 0.1:
            eff_pct = max(0.0, min(100.0, (w_sec / d_sec) * 100.0))
        else:
            eff_pct = 0.0
        comp = 1 if eff_pct >= 85.0 else 0
        cont = 1 if continued_next else 0
        with self._lock:
            self._conn.execute(
                "INSERT INTO watch_progress("
                "visitor_hash,episode_id,project_id,max_pct,watched_sec,duration_sec,completed,continued_next,device_type,updated_at"
                ") VALUES(?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(visitor_hash, episode_id) DO UPDATE SET "
                "max_pct=MAX(watch_progress.max_pct, excluded.max_pct), "
                "watched_sec=MAX(watch_progress.watched_sec, excluded.watched_sec), "
                "duration_sec=MAX(watch_progress.duration_sec, excluded.duration_sec), "
                "completed=MAX(watch_progress.completed, excluded.completed), "
                "continued_next=MAX(watch_progress.continued_next, excluded.continued_next), "
                "device_type=excluded.device_type, "
                "updated_at=excluded.updated_at",
                (vis, episode_id, project_id, round(eff_pct, 2), round(w_sec, 2), round(d_sec, 2), comp, cont, dev, now),
            )
            self._conn.commit()
        return {"ok": True, "max_pct": round(eff_pct, 2), "completed": bool(comp), "continued_next": bool(cont)}

    def get_public_watch_stats_map(self) -> dict[str, Any]:
        """为公开目录提供极轻量实时播放量、UV、完播率与热播分映射。"""
        recent_cutoff = time.time() - 7.0 * 86400.0
        with self._lock:
            ep_ev = self._conn.execute(
                "SELECT episode_id, COUNT(*) AS views_count, COUNT(DISTINCT visitor_hash) AS uv "
                "FROM watch_events GROUP BY episode_id"
            ).fetchall()
            ep_pr = self._conn.execute(
                "SELECT episode_id, COUNT(*) AS n, AVG(completed) AS comp_rate "
                "FROM watch_progress GROUP BY episode_id"
            ).fetchall()
            proj_ev = self._conn.execute(
                "SELECT project_id, COUNT(*) AS views_count, COUNT(DISTINCT visitor_hash) AS uv, "
                "SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END) AS recent_views "
                "FROM watch_events GROUP BY project_id",
                (recent_cutoff,),
            ).fetchall()
            proj_pr = self._conn.execute(
                "SELECT project_id, COUNT(*) AS n, AVG(completed) AS comp_rate "
                "FROM watch_progress GROUP BY project_id"
            ).fetchall()

        ep_comp = {str(r["episode_id"]): round(float(r["comp_rate"] or 0.0) * 100.0, 1) for r in ep_pr}
        proj_comp = {str(r["project_id"]): round(float(r["comp_rate"] or 0.0) * 100.0, 1) for r in proj_pr}

        by_episode: dict[str, dict[str, Any]] = {}
        for r in ep_ev:
            eid = str(r["episode_id"])
            by_episode[eid] = {
                "views_count": int(r["views_count"] or 0),
                "unique_viewers": int(r["uv"] or 0),
                "completion_rate": ep_comp.get(eid, 0.0),
            }

        by_project: dict[str, dict[str, Any]] = {}
        for r in proj_ev:
            pid = str(r["project_id"])
            total_v = int(r["views_count"] or 0)
            recent_v = int(r["recent_views"] or 0)
            cr = proj_comp.get(pid, 0.0)
            by_project[pid] = {
                "views_count": total_v,
                "unique_viewers": int(r["uv"] or 0),
                "completion_rate": cr,
                "hot_score": round(recent_v * 3.0 + total_v + cr * 0.25, 2),
            }
        return {"by_episode": by_episode, "by_project": by_project}

    def get_watch_analytics_overview(
        self,
        *,
        days: int = 30,
        allowed_project_ids: set[str] | None = None,
    ) -> dict[str, Any]:
        """汇总网站观看数据看板指标（总播放、独立访客 UV、完播率、平均时长、追更转化率、终端分布、剧集榜与每日趋势）。"""
        win_days = max(1, min(90, int(days or 30)))
        now = time.time()
        since = now - win_days * 86400.0
        with self._lock:
            ev_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, device_type, created_at FROM watch_events"
                ).fetchall()
            ]
            pr_rows = [
                dict(r)
                for r in self._conn.execute(
                    "SELECT project_id, episode_id, visitor_hash, max_pct, watched_sec, duration_sec, "
                    "completed, continued_next, device_type, updated_at FROM watch_progress"
                ).fetchall()
            ]
            proj_map = {
                str(r["id"]): {"name": str(r["name"] or ""), "slug": str(r["slug"] or "")}
                for r in self._conn.execute("SELECT id, name, slug FROM projects").fetchall()
            }
            ep_map = {
                str(r["id"]): {
                    "title": str(r["title"] or ""),
                    "slug": str(r["slug"] or ""),
                    "project_id": str(r["project_id"] or ""),
                    "created_at": float(r["created_at"] or 0.0),
                }
                for r in self._conn.execute("SELECT id, title, slug, project_id, created_at FROM episodes").fetchall()
            }

        if allowed_project_ids is not None:
            ev_rows = [r for r in ev_rows if r["project_id"] in allowed_project_ids]
            pr_rows = [r for r in pr_rows if r["project_id"] in allowed_project_ids]

        total_views = len(ev_rows)
        all_uv = {r["visitor_hash"] for r in ev_rows}
        period_evs = [r for r in ev_rows if float(r["created_at"] or 0.0) >= since]
        period_views = len(period_evs)
        period_uv = len({r["visitor_hash"] for r in period_evs})

        mobile_views = sum(1 for r in ev_rows if r["device_type"] == "mobile")
        desktop_views = total_views - mobile_views
        mobile_ratio = round((mobile_views / total_views) * 100.0, 1) if total_views > 0 else 0.0

        pr_total = len(pr_rows)
        avg_completion_rate = (
            round(sum(int(r["completed"] or 0) for r in pr_rows) / pr_total * 100.0, 1) if pr_total > 0 else 0.0
        )
        avg_watch_sec = (
            round(sum(float(r["watched_sec"] or 0.0) for r in pr_rows) / pr_total, 1) if pr_total > 0 else 0.0
        )
        sequel_conversion_rate = (
            round(sum(int(r["continued_next"] or 0) for r in pr_rows) / pr_total * 100.0, 1) if pr_total > 0 else 0.0
        )
        # 5 阶观众留存漏斗统计（3 秒钩子 / 30 秒剧情留存 / 50% 中段 / 85% 完播 / 连播追更 + 首集->次集跨集留存）
        hook_3s_n = sum(
            1 for r in pr_rows if float(r["watched_sec"] or 0.0) >= 3.0 or float(r["max_pct"] or 0.0) >= 5.0
        )
        stay_30s_n = sum(
            1 for r in pr_rows if float(r["watched_sec"] or 0.0) >= 30.0 or float(r["max_pct"] or 0.0) >= 50.0
        )
        mid_50pct_n = sum(1 for r in pr_rows if float(r["max_pct"] or 0.0) >= 50.0)
        comp_total_n = sum(1 for r in pr_rows if int(r["completed"] or 0) > 0)
        cont_total_n = sum(1 for r in pr_rows if int(r["continued_next"] or 0) > 0)
        funnel_base = max(total_views, pr_total)
        hook_3s_rate = round((hook_3s_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0
        retention_30s_rate = round((stay_30s_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0
        retention_50pct_rate = round((mid_50pct_n / pr_total) * 100.0, 1) if pr_total > 0 else 0.0

        # 按项目识别首集与次集（优先解析 epNN / 第N集，否则按 created_at 升序），核算真实跨集追剧 UV 转化率
        proj_eps_sorted: dict[str, list[tuple[int, float, str, str]]] = {}
        for eid_k, em_v in ep_map.items():
            pid_k = em_v["project_id"]
            if not pid_k:
                continue
            slug_l = em_v["slug"].lower()
            if "full" in slug_l or "compilation" in slug_l or "heji" in slug_l:
                continue
            m_ep = re.search(r"(?:ep|e)0*(\d+)", slug_l) or re.search(r"第\s*0*(\d+)\s*集", em_v["title"])
            ep_num = int(m_ep.group(1)) if m_ep else 9999
            proj_eps_sorted.setdefault(pid_k, []).append((ep_num, float(em_v.get("created_at") or 0.0), slug_l, eid_k))
        proj_ep1_id: dict[str, str] = {}
        proj_ep2_plus_ids: dict[str, set[str]] = {}
        for pid_k, items in proj_eps_sorted.items():
            items.sort(key=lambda x: (x[0], x[1], x[2]))
            if len(items) >= 2:
                proj_ep1_id[pid_k] = items[0][3]
                proj_ep2_plus_ids[pid_k] = {x[3] for x in items[1:]}

        proj_ep1_uv: dict[str, set[str]] = {}
        proj_ep2_uv: dict[str, set[str]] = {}
        for r in ev_rows:
            pid_k = str(r["project_id"])
            eid_k = str(r["episode_id"])
            vh = str(r["visitor_hash"])
            if proj_ep1_id.get(pid_k) == eid_k:
                proj_ep1_uv.setdefault(pid_k, set()).add(vh)
            elif eid_k in proj_ep2_plus_ids.get(pid_k, set()):
                proj_ep2_uv.setdefault(pid_k, set()).add(vh)
        ep1_uv_total = sum(len(s) for s in proj_ep1_uv.values())
        ep1_to_ep2_uv_total = sum(
            len(uv1 & proj_ep2_uv.get(pid_k, set())) for pid_k, uv1 in proj_ep1_uv.items()
        )
        ep1_to_ep2_rate = round((ep1_to_ep2_uv_total / ep1_uv_total) * 100.0, 1) if ep1_uv_total > 0 else 0.0

        # 按剧集与按项目聚合
        drama_agg: dict[str, dict[str, Any]] = {}
        ep_agg: dict[str, dict[str, Any]] = {}
        for r in ev_rows:
            pid = str(r["project_id"])
            eid = str(r["episode_id"])
            d_ent = drama_agg.setdefault(
                pid, {"views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            d_ent["views"] += 1
            d_ent["uv"].add(r["visitor_hash"])
            e_ent = ep_agg.setdefault(
                eid, {"project_id": pid, "views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            e_ent["views"] += 1
            e_ent["uv"].add(r["visitor_hash"])

        for r in pr_rows:
            pid = str(r["project_id"])
            eid = str(r["episode_id"])
            is_h3 = 1 if (float(r["watched_sec"] or 0.0) >= 3.0 or float(r["max_pct"] or 0.0) >= 5.0) else 0
            is_s30 = 1 if (float(r["watched_sec"] or 0.0) >= 30.0 or float(r["max_pct"] or 0.0) >= 50.0) else 0
            d_ent = drama_agg.setdefault(
                pid, {"views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            d_ent["pr_n"] += 1
            d_ent["h3"] += is_h3
            d_ent["s30"] += is_s30
            d_ent["comp"] += int(r["completed"] or 0)
            d_ent["cont"] += int(r["continued_next"] or 0)
            d_ent["w_sum"] += float(r["watched_sec"] or 0.0)
            e_ent = ep_agg.setdefault(
                eid, {"project_id": pid, "views": 0, "uv": set(), "pr_n": 0, "h3": 0, "s30": 0, "comp": 0, "cont": 0, "w_sum": 0.0}
            )
            e_ent["pr_n"] += 1
            e_ent["h3"] += is_h3
            e_ent["s30"] += is_s30
            e_ent["comp"] += int(r["completed"] or 0)
            e_ent["cont"] += int(r["continued_next"] or 0)
            e_ent["w_sum"] += float(r["watched_sec"] or 0.0)

        by_drama: list[dict[str, Any]] = []
        for pid, agg in drama_agg.items():
            pm = proj_map.get(pid) or {"name": pid, "slug": pid}
            n_pr = agg["pr_n"]
            h3_r = round(agg["h3"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            s30_r = round(agg["s30"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            comp_r = round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            seq_r = round(agg["cont"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0
            uv1 = proj_ep1_uv.get(pid, set())
            d_ep12_r = round(len(uv1 & proj_ep2_uv.get(pid, set())) / len(uv1) * 100.0, 1) if uv1 else seq_r
            # 综合爆款留存分（0~100）：前 3 秒钩子 25% + 30 秒留存 25% + 完播 30% + 首集追更转化 20%
            hit_score = round(0.25 * h3_r + 0.25 * s30_r + 0.30 * comp_r + 0.20 * d_ep12_r, 1) if n_pr > 0 else 0.0
            by_drama.append({
                "project_id": pid,
                "project_name": pm["name"] or pid,
                "slug": pm["slug"] or pid,
                "views_count": agg["views"],
                "unique_viewers": len(agg["uv"]),
                "hook_3s_rate": h3_r,
                "retention_30s_rate": s30_r,
                "completion_rate": comp_r,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
                "sequel_rate": seq_r,
                "ep1_to_ep2_rate": d_ep12_r,
                "hit_score": hit_score,
            })
        by_drama.sort(key=lambda x: (x["views_count"], x["hit_score"], x["unique_viewers"]), reverse=True)

        by_episode: list[dict[str, Any]] = []
        for eid, agg in ep_agg.items():
            em = ep_map.get(eid) or {"title": eid, "slug": eid, "project_id": agg["project_id"]}
            pid = em["project_id"] or agg["project_id"]
            pm = proj_map.get(pid) or {"name": pid, "slug": pid}
            n_pr = agg["pr_n"]
            by_episode.append({
                "episode_id": eid,
                "project_id": pid,
                "project_name": pm["name"] or pid,
                "episode_title": em["title"] or eid,
                "views_count": agg["views"],
                "unique_viewers": len(agg["uv"]),
                "hook_3s_rate": round(agg["h3"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "retention_30s_rate": round(agg["s30"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "completion_rate": round(agg["comp"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
                "avg_watch_sec": round(agg["w_sum"] / n_pr, 1) if n_pr > 0 else 0.0,
                "continued_next_count": agg["cont"],
                "sequel_rate": round(agg["cont"] / n_pr * 100.0, 1) if n_pr > 0 else 0.0,
            })
        by_episode.sort(key=lambda x: (x["views_count"], x["completion_rate"]), reverse=True)

        # 每日趋势（近 win_days 天，按本地日期聚合）
        day_buckets: dict[str, dict[str, Any]] = {}
        for offset in range(min(win_days, 30) - 1, -1, -1):
            day_str = time.strftime("%Y-%m-%d", time.localtime(now - offset * 86400.0))
            day_buckets[day_str] = {"views": 0, "uv": set()}
        for r in period_evs:
            day_str = time.strftime("%Y-%m-%d", time.localtime(float(r["created_at"] or 0.0)))
            if day_str in day_buckets:
                day_buckets[day_str]["views"] += 1
                day_buckets[day_str]["uv"].add(r["visitor_hash"])
        daily_trend = [
            {"date": d_str, "views": b["views"], "uv": len(b["uv"])}
            for d_str, b in day_buckets.items()
        ]
        retention_funnel = [
            {"stage": "play", "label": "开始播放", "count": funnel_base, "rate": 100.0 if funnel_base > 0 else 0.0},
            {"stage": "hook_3s", "label": "3秒钩子留存", "count": hook_3s_n, "rate": hook_3s_rate},
            {"stage": "stay_30s", "label": "30秒剧情留存", "count": stay_30s_n, "rate": retention_30s_rate},
            {"stage": "complete", "label": "单集完播(≥85%)", "count": comp_total_n, "rate": avg_completion_rate},
            {"stage": "sequel", "label": "追更连播下集", "count": cont_total_n, "rate": sequel_conversion_rate},
        ]

        return {
            "days": win_days,
            "summary": {
                "total_views": total_views,
                "unique_viewers": len(all_uv),
                "period_views": period_views,
                "period_uv": period_uv,
                "hook_3s_rate": hook_3s_rate,
                "retention_30s_rate": retention_30s_rate,
                "retention_50pct_rate": retention_50pct_rate,
                "avg_completion_rate": avg_completion_rate,
                "avg_watch_sec": avg_watch_sec,
                "sequel_conversion_rate": sequel_conversion_rate,
                "ep1_to_ep2_rate": ep1_to_ep2_rate,
                "mobile_ratio": mobile_ratio,
                "mobile_views": mobile_views,
                "desktop_views": desktop_views,
            },
            "retention_funnel": retention_funnel,
            "device_breakdown": [
                {"device": "mobile", "label": "移动端", "views": mobile_views, "pct": mobile_ratio},
                {
                    "device": "desktop",
                    "label": "桌面端",
                    "views": desktop_views,
                    "pct": round(100.0 - mobile_ratio, 1) if total_views > 0 else 0.0,
                },
            ],
            "by_drama": by_drama[:40],
            "by_episode": by_episode[:60],
            "daily_trend": daily_trend,
        }

    # ---------- Compiler to filmkit YAML ----------
    def compile_episode_config(self, root: Path, episode_id: str) -> tuple[dict[str, Any], str]:
        """把结构化剧集与分镜编译成标准 filmkit YAML 字典与文本。"""
        import yaml
        ep = self.get_episode(episode_id)
        if not ep:
            raise ValueError("剧集不存在")
        proj = self.get_project(ep["project_id"])
        if not proj:
            raise ValueError("项目不存在")
        chars = self.list_characters(proj["id"])
        scenes = self.list_scenes(proj["id"])
        scenes_by_id = {sc["id"]: sc for sc in scenes}
        shots = self.list_shots(ep["id"])
        if not shots:
            raise ValueError("剧集还没有分镜")

        st = self.get_settings()
        bad = qc_failed_shot_numbers(shots)
        if bad and normalize_qc_fail_policy(st.get("qc_fail_policy")) != "warn":
            raise ValueError(f"第 {'、'.join(map(str, bad))} 镜未通过质检或待复核，请先检查选用素材")
        aspect = ep.get("aspect") or proj.get("aspect") or "vertical"
        engine = ep.get("engine") or proj.get("default_engine") or "external"
        from filmkit.serve import engines as eng

        h3_resolution = (st.get("h3_resolution") or "768p").strip().lower()
        h3_fl2va_alias, _h3_ref2va_alias, h3_enc_alias = eng.resolve_h3_precision_specs(st)
        if engine == "h3":
            dims = eng.resolve_h3_dims(aspect, h3_resolution)
        else:
            dims = {
                "external": {"vertical": (1080, 1920), "square": (1080, 1080), "landscape": (1920, 1080)},
                "ltx25":    {"vertical": (576, 1024),  "square": (768, 768),   "landscape": (1344, 768)},
            }.get(engine, {"vertical": (1080, 1920), "square": (1080, 1080), "landscape": (1920, 1080)}).get(
                aspect, (1080, 1920)
            )

        tts_engine = (st.get("tts_engine") or "edge_tts").strip()
        voices: dict[str, str] = {}
        voice_rates: dict[str, str] = {}
        voice_pitches: dict[str, str] = {}
        voice_refs: dict[str, str] = {}
        voice_ref_texts: dict[str, str] = {}
        for c in chars:
            voice_path = studio_voice(root, c)
            if voice_path:
                voice_refs[c["name"]] = str(voice_path)
            if (c.get("voice_ref_text") or "").strip():
                voice_ref_texts[c["name"]] = str(c["voice_ref_text"]).strip()
            if tts_engine == "cosyvoice" and voice_path:
                voices[c["name"]] = str(voice_path)
            elif c.get("voice"):
                voices[c["name"]] = c["voice"]
            if c.get("rate") and c["rate"] != "+0%":
                voice_rates[c["name"]] = c["rate"]
            if c.get("pitch") and c["pitch"] != "+0Hz":
                voice_pitches[c["name"]] = c["pitch"]

        char_map = {}
        for c in chars:
            entry: dict[str, Any] = {"voice": c["voice"], "look": c["look"]}
            if c.get("reference_path"):
                entry["reference"] = f"../{c['reference_path'].lstrip('/')}"
            char_map[c["name"]] = entry

        chars_by_name = {c["name"]: c for c in chars}
        proj_preset = (proj.get("preset") or "chinese_viral_skit").strip()
        bgm_rel = ep.get("bgm_path") or proj.get("bgm_path")
        has_bgm = bool(bgm_rel and (root / bgm_rel.lstrip("/")).resolve().is_file())

        spoken_shots_total = 0
        spoken_shots_h3_clip = 0
        spoken_shots_native_generation = 0
        spoken_shots_clip = 0

        compiled_shots = []
        for idx, s in enumerate(shots, 1):
            item: dict[str, Any] = {}
            active = s.get("active_candidate")
            dial_str = (s.get("dialogue") or "").strip()
            if dial_str:
                spoken_shots_total += 1
            if active and active.get("path"):
                rel = f"../{active['path'].lstrip('/')}"
                is_clip_cand = (
                    active.get("kind") in ("clip", "video")
                    or Path(active["path"]).suffix.lower() in (".mp4", ".mov", ".webm", ".mkv")
                )
                if is_clip_cand:
                    item["clip"] = rel
                    ts = max(0.0, float(s.get("trim_start") or 0.0))
                    te = max(0.0, float(s.get("trim_end") or 0.0))
                    if ts > 0.0:
                        item["trim_start"] = round(ts, 3)
                    if te > 0.0:
                        item["trim_end"] = round(te, 3)
                    if dial_str:
                        spoken_shots_clip += 1
                        src_low = str(active.get("source") or "").lower()
                        if any(k in src_low for k in ("h3", "gemini_omni", "omni", "volc_ark_audio")):
                            spoken_shots_h3_clip += 1
                elif engine == "h3":
                    # H3 引擎下静态分镜图直接作为 MiniMaxH3ImageToVideo 的首帧锚点，而不是回退成静态 Ken Burns 运镜
                    item["first_frame"] = rel
                    item["seed"] = 1000 + idx
                else:
                    item["image"] = rel
                    item["motion"] = s.get("motion") or "locked_static"
                    item["duration"] = round(float(s.get("duration") or 3.5), 2)
            elif engine == "external":
                raise ValueError(f"第 {idx} 镜尚未上传或生成素材,无法直接合成成片")
            else:
                item["seed"] = 1000 + idx
                if engine != "h3":
                    item["length"] = max(61, int(round(float(s.get("duration") or 3.5) * 24)))
            if engine == "h3" and "clip" not in item:
                try:
                    item["length"] = eng.estimate_h3_frame_length(
                        float(s.get("duration") or 4.0), dialogue=dial_str, fps=24,
                        scene_mode=bool(st.get("h3_scene_mode", True)), allow_long=True,
                    )
                except ValueError as exc:
                    raise ValueError(f"第 {idx} 镜：{exc}") from exc
                if item["length"] > 362:
                    item["context_windows"] = True
            if s.get("keyframes"):
                item["keyframes"] = s["keyframes"]
            if s.get("audio_gain") is not None and s["audio_gain"] != 1.0:
                item["audio_gain"] = s["audio_gain"]
            if s.get("transition"):
                item["transition"] = s["transition"]
            if s.get("sfx"):
                item["sfx"] = s["sfx"]
            if s.get("fx"):
                item["fx"] = s["fx"]
            if s.get("acting"):
                item["acting"] = s["acting"]
            if s.get("voice_space"):
                item["voice_space"] = s["voice_space"]
            if s.get("overlay_text"):
                item["overlay_text"] = s["overlay_text"]
            if s.get("shot_scale"):
                item["shot_scale"] = s["shot_scale"]
            if s.get("camera_angle"):
                item["camera_angle"] = s["camera_angle"]
            if s.get("eyeline"):
                item["eyeline"] = s["eyeline"]
            item.update(shot_direction(s))
            if s.get("motion"):
                item["motion"] = s["motion"]
            item["lip_sync"] = bool(s["lip_sync"])
            scene_id = s.get("scene_id") or s.get("continuity_id") or s.get("scene_idx")
            if scene_id:
                item["scene_id"] = str(scene_id)
            if s.get("link_prev"):
                item["link_prev"] = True
            if s.get("emotion"):
                item["emotion"] = s["emotion"]
            if s.get("audio_bridge"):
                item["audio_bridge"] = s["audio_bridge"]
            if s.get("speaker_side"):
                item["speaker_side"] = s["speaker_side"]
            if s.get("engine_override"):
                item["engine_override"] = _normalize_engine_override(s["engine_override"])
            ov_rel = (s.get("product_overlay_path") or "").strip()
            if ov_rel and (root / ov_rel.lstrip("/")).resolve().is_file():
                item["product_overlay"] = f"../{ov_rel.lstrip('/')}"
                item["product_overlay_pos"] = _normalize_overlay_pos(s.get("product_overlay_pos"))
            last_rel = (s.get("last_frame_path") or "").strip()
            if last_rel and (root / last_rel.lstrip("/")).resolve().is_file():
                item["last_frame"] = f"../{last_rel.lstrip('/')}"
            sc_obj = scenes_by_id.get((s.get("scene_id") or "").strip())
            if sc_obj and sc_obj.get("reference_path"):
                sc_rel = sc_obj["reference_path"].lstrip("/")
                if (root / sc_rel).resolve().is_file():
                    item["scene_reference"] = f"../{sc_rel}"
            if s.get("cast"):
                item["cast"] = s["cast"]
            if s.get("dialogue"):
                item["dialogue"] = s["dialogue"]
            if s.get("subtitle"):
                item["subtitle"] = s["subtitle"]
            if s.get("prompt") or s.get("prop_state") or s.get("must_show_events") or s.get("reaction"):
                if engine == "h3" and "clip" not in item:
                    spk_name, _ = eng._split_dialogue_speaker(dial_str, s.get("cast"))
                    shot_vref = voice_refs.get(spk_name) if spk_name else None
                    if shot_vref and Path(shot_vref).is_file():
                        item["voice_ref"] = shot_vref
                    item["prompt"] = eng.build_h3_multimodal_prompt(
                        eng.directed_action(s),
                        style=proj.get("style") or "",
                        shot_scale=s.get("shot_scale") or "",
                        camera_angle=s.get("camera_angle") or "",
                        eyeline="" if s.get("no_face") else s.get("eyeline") or "",
                        motion=s.get("motion") or "",
                        dialogue=dial_str,
                        acting=s.get("acting") or "",
                        speaker_info=chars_by_name.get(spk_name),
                        other_cast=s.get("cast") or [],
                        sfx=s.get("sfx") or "",
                        voice_space=s.get("voice_space") or "",
                        preset=proj_preset,
                        has_first_frame=bool(item.get("first_frame")),
                        has_bgm=has_bgm,
                        has_voice_ref=bool(item.get("voice_ref")),
                    )
                else:
                    item["prompt"] = eng.directed_action(s)
            if dial_str and "clip" not in item and "image" not in item:
                route = item.get("engine_override") or st.get("video_i2v_engine")
                if engine == "h3" or route in ("gemini_omni", "volc_ark_audio"):
                    spoken_shots_native_generation += 1
            compiled_shots.append(item)

        # 原生音画智能判断：
        # 1) 用户显式选择声音克隆引擎（omnivoice / cosyvoice / cosyvoice3 / indextts / fish_speech）时，
        #    尊重克隆配音覆盖需求：自动压制原视频人声频段防叠音，并在口型模式开启时联动嘴部像素重驱动；
        # 2) 默认 native_h3 或非克隆配音引擎遇到 H3/Omni 原生音画成片时，跳过外部 TTS 杜绝双重叠音。
        explicit_clone_override = tts_engine in ("omnivoice", "cosyvoice", "cosyvoice3", "indextts", "fish_speech")
        use_native_dialogue = (
            False
            if explicit_clone_override
            else (
                (tts_engine in ("native_h3", "native", "none") and (
                    engine == "h3" or (spoken_shots_total > 0 and spoken_shots_clip == spoken_shots_total)
                ))
                or (spoken_shots_total > 0 and spoken_shots_h3_clip == spoken_shots_total)
            )
        )
        replacing_native_speech = bool(
            explicit_clone_override and (spoken_shots_h3_clip or spoken_shots_native_generation)
        )
        effective_tts = tts_engine
        if use_native_dialogue:
            effective_tts = "none"
        elif effective_tts in ("native_h3", "native", "none"):
            # 静态分镜粗剪阶段无原生语音，自动回退试听配音引擎保证粗剪有声
            effective_tts = (st.get("tts_fallback_engine") or "edge_tts").strip() or "edge_tts"

        sub_preset = (ep.get("subtitle_preset") or st.get("default_subtitle_preset") or "cinema_sub").strip()
        if sub_preset not in ("skit_variety", "cinema_sub", "manga_gold", "cyber_neon", "classic_srt"):
            sub_preset = "skit_variety" if proj_preset == "chinese_viral_skit" else "cinema_sub"
        # 全部题材默认原生直出（none），不再强设暗角电影收口或自动强裁尾段气口（与 CLI 对齐）
        film_finish: Any = "none"
        natural_audio_glue = False
        trim_dead_air = bool(ep.get("trim_dead_air", False))

        # R-STORY-BEFORE-UPSCALE：首帧或纯文本即便已确认剧情，也必须先看过生成的动态片。
        story_confirmed = bool(ep.get("story_confirmed", False))
        from filmkit.pipeline.render_cache import SourceDigests, story_version
        sources = SourceDigests()
        allow_upscale = (
            story_confirmed
            and bool(st.get("upscale_enabled", False))
            and all(sh.get("clip") for sh in compiled_shots)
            and self.media_reviewed(episode_id, verify_files=True, sources=sources)
        )
        export_profile = (ep.get("export_profile") or "standard").strip().lower()
        if export_profile not in ("viral_skit", "clean_film", "standard"):
            export_profile = "standard"
        is_clean_film = export_profile == "clean_film"
        is_viral_skit = export_profile == "viral_skit"

        is_mv_no_speech = proj_preset == "music_video_rhythm" and spoken_shots_total == 0
        raw_mastering = str(st.get("film_mastering") or "none").strip()
        if raw_mastering == "auto":
            raw_mastering = str((eng.PROJECT_PRESETS.get(proj_preset) or {}).get("default_mastering") or "none")
        eff_bgm_vol = float(ep.get("bgm_volume") if ep.get("bgm_volume") is not None else 0.32)
        if is_mv_no_speech:
            eff_bgm_vol = max(eff_bgm_vol, 0.78)
        eff_duck_bgm = False if is_mv_no_speech else bool(ep.get("duck_bgm", True))

        eff_h3_steps, eff_teacache, eff_teacache_th = resolve_h3_speed_tier(st)
        cfg: dict[str, Any] = {
            "title": f"{proj['slug']}_{ep['slug']}",
            "engine": engine,
            "width": dims[0],
            "height": dims[1],
            "fps": 24,
            "steps": eff_h3_steps if engine == "h3" else 30,
            "upscale": allow_upscale,
            "story_confirmed": story_confirmed,
            "export_profile": export_profile,
            "bpm": max(0.0, float(ep.get("bpm") or 0.0)),
            "video_i2v_engine": str(st.get("video_i2v_engine") or "comfy_h3").strip(),
            "strip_speaker_prefix": is_clean_film or is_viral_skit,
            "auto_voice_anchor": bool(st.get("auto_voice_anchor", True)),
            "h3_safe_sage_attention": bool(st.get("compute_h3_safe_sage_attention", True)),
            "h3_teacache": eff_teacache,
            "h3_teacache_thresh": eff_teacache_th,
            "vlm_qc_enabled": bool(st.get("vlm_qc_enabled", True)),
            "vlm_qc_model": str(st.get("vlm_qc_model") or "auto").strip(),
            "vlm_qc_network_retries": max(0, min(2, int(st.get("vlm_qc_network_retries", 1)))),
            "vlm_qc_min_score": float(st.get("vlm_qc_min_score") or 6.3),
            "vlm_qc_max_retries": max(0, min(2, int(st.get("vlm_qc_max_retries", 1)))),
            "qc_fail_policy": normalize_qc_fail_policy(st.get("qc_fail_policy")),
            "asr_qc_enabled": bool(st.get("asr_qc_enabled", True)),
            "asr_qc_min_ratio": float(st.get("asr_qc_min_ratio") or 0.85),
            "voice_qc_enabled": bool(st.get("voice_qc_enabled", True)),
            "voice_qc_min_sim": float(st.get("voice_qc_min_sim") or 0.62),
            "upscale_segment_frames": int(st.get("upscale_segment_frames", 121) or 121),
            "color_correction": str(st.get("upscale_color_correction") or "wavelet").strip().lower(),
            "upscale_matte_blend": bool(st.get("upscale_matte_blend", False)),
            "face_lock_enabled": bool(st.get("face_lock_enabled", False)),
            "face_lock_backend": str(st.get("face_lock_backend") or "auto").strip(),
            "face_lock_color_match": bool(st.get("face_lock_color_match", True)),
            "face_lock_temporal_blend": float(st.get("face_lock_temporal_blend", 0.0) or 0.0),
            "face_lock_angle_adaptive": bool(st.get("face_lock_angle_adaptive", True)),
            "face_lock_skip_if_sim_ge": float(st.get("face_lock_skip_if_sim_ge", 0.62) if st.get("face_lock_skip_if_sim_ge") is not None else 0.62),
            "audio_jcut_sec": float(st.get("audio_jcut_sec", 0.0) or 0.0),
            "audio_lcut_sec": float(st.get("audio_lcut_sec", 0.0) or 0.0),
            "bgm_emotion_curve": bool(st.get("bgm_emotion_curve", False)),
            "bgm_vocal_pocket": bool(st.get("bgm_vocal_pocket", True)),
            "scene_color_match": bool(st.get("scene_color_match", False)),
            "true_lcut_enabled": bool(st.get("true_lcut_enabled", True)),
            "mandarin_strict_clone": bool(st.get("mandarin_strict_clone", True)),
            "shot_loudness_match": bool(st.get("shot_loudness_match", True)),
            "cinema_audio_polish": bool(st.get("cinema_audio_polish", False)),
            "neural_foley": bool(st.get("neural_foley", True)),
            "comfy_url": str(st.get("comfy_host") or "").strip(),
            "film_mastering": raw_mastering,
            "room_tone": str(st.get("room_tone") or "none").strip(),
            "room_tone_volume": float(st.get("room_tone_volume", 0.04) or 0.04),
            "subtitle_karaoke": (True if is_viral_skit else (False if is_clean_film else bool(st.get("subtitle_karaoke", False)))),
            "adapt_video_to_speech": bool(st.get("adapt_video_to_speech", True)),
            "preset_key": proj_preset,
            "suppress_native_speech": replacing_native_speech,
            "redrive_dubbed_lips": bool(replacing_native_speech and str(st.get("lip_redrive_mode") or "auto").strip().lower() not in ("off", "none")),
            "face_id_qc_enabled": bool(st.get("face_id_qc_enabled", True)),
            "face_id_min_sim": float(st.get("face_id_min_sim", 0.55) or 0.55),
            "multi_shot_enabled": bool(st.get("multi_shot_enabled", True)),
            "lip_redrive_mode": str(st.get("lip_redrive_mode") or "auto").strip().lower(),
            "keep_native_audio": True,
            "transition": ep.get("transition") or "cut",
            "transition_duration": float(ep.get("transition_duration") or 0.35),
            "subtitle_preset": sub_preset,
            "subtitle_split": True,
            "loudnorm": True,
            "target_lufs": -15.0,
            "film_finish": film_finish,
            "natural_audio_glue": natural_audio_glue,
            "trim_dead_air": trim_dead_air,
            "duck_bgm": eff_duck_bgm,
            "bgm_volume": eff_bgm_vol,
            "native_volume": 1.0 if use_native_dialogue else (0.35 if replacing_native_speech else 0.6),
            "audio_mode": "mix" if has_bgm else ("native" if use_native_dialogue else "mix"),
            "style": proj.get("style") or "",
            "voices": voices,
            "shots": compiled_shots,
        }
        if is_viral_skit:
            cfg["output_fps"] = 30
            cfg["video_fade_out"] = 0.0
            cfg["top_badge"] = (ep.get("title_banner") or "").strip()
            cfg["outro_badge"] = (ep.get("end_card") or "").strip()
        elif is_clean_film:
            cfg["video_fade_out"] = 0.6
        if engine == "h3":
            cfg["diffusion"] = h3_fl2va_alias
            cfg["encoder"] = h3_enc_alias
            cfg["h3_resolution"] = h3_resolution
            cfg["ref_image_size"] = str(st.get("h3_ref_image_size") or "max").strip() or "max"
        if cfg.get("upscale"):
            cfg["upscale_model"] = (st.get("upscale_model") or "7b_fp16").strip()
        worker_hosts = [h.strip() for h in str(st.get("comfy_worker_hosts") or "").split(",") if h.strip()]
        if len(worker_hosts) >= 2:
            cfg["comfy_hosts"] = worker_hosts
        if not is_clean_film and not is_viral_skit and ep.get("title_banner"):
            cfg["title_banner"] = ep["title_banner"].strip()
        if not is_clean_film and not is_viral_skit and ep.get("end_card"):
            cfg["end_card"] = ep["end_card"].strip()
        if voice_rates:
            cfg["voice_rates"] = voice_rates
        if voice_pitches:
            cfg["voice_pitches"] = voice_pitches
        if voice_refs:
            cfg["voice_refs"] = voice_refs
        if voice_ref_texts:
            cfg["voice_ref_texts"] = voice_ref_texts
        if effective_tts == "none":
            cfg["tts"] = "none"
        elif effective_tts == "gemini_tts":
            cfg["tts"] = "gemini_tts"
            cfg["tts_model"] = st.get("tts_model") or "gemini-3.8-flash-tts"
            # 安全规则：绝不把明文 tts_api_key 写入可回显/落盘的 YAML，由 worker 运行期经环境变量安全注入
        elif effective_tts in ("openai_tts", "indextts", "cosyvoice3", "fish_speech") and st.get("tts_base_url"):
            cfg["tts"] = effective_tts
            cfg["tts_base_url"] = st["tts_base_url"]
            cfg["tts_model"] = st.get("tts_model") or (
                "indextts-2.5" if effective_tts == "indextts"
                else "cosyvoice-3.0" if effective_tts == "cosyvoice3"
                else "fish-speech-s1"
            )
        elif effective_tts == "omnivoice":
            cfg["tts"] = "omnivoice"
            if st.get("tts_base_url"):
                cfg["tts_base_url"] = st["tts_base_url"]
        elif effective_tts == "cosyvoice":
            cfg["tts"] = "cosyvoice"
        if char_map and engine != "external":
            cfg["characters"] = char_map
        if has_bgm and bgm_rel:
            cfg["bgm"] = str((root / bgm_rel.lstrip("/")).resolve())
        # 若全局或任意单镜启用了多引擎混排/云端视频引擎，导出非敏感云端路由参数供 CLI make_film.py 按镜路由（密钥从环境变量读取）
        wants_cloud_route = (
            cfg.get("video_i2v_engine") in ("auto", "gemini_omni", "openai_compat")
            or any(sh.get("engine_override") in ("auto", "gemini_omni", "openai_compat") for sh in compiled_shots)
        )
        if wants_cloud_route:
            if st.get("video_api_base_url"):
                cfg["video_api_base_url"] = str(st["video_api_base_url"]).strip()
            if st.get("video_api_model"):
                cfg["video_api_model"] = str(st["video_api_model"]).strip()
            if st.get("volc_seedance_resolution"):
                cfg["volc_seedance_resolution"] = str(st["volc_seedance_resolution"]).strip()
            if st.get("gemini_omni_model"):
                cfg["gemini_omni_model"] = str(st["gemini_omni_model"]).strip()
            if st.get("gemini_omni_task"):
                cfg["gemini_omni_task"] = str(st["gemini_omni_task"]).strip()
            if st.get("gemini_omni_resolution"):
                cfg["gemini_omni_resolution"] = str(st["gemini_omni_resolution"]).strip()
        if allow_upscale:
            from make_film import DEFAULTS
            cfg["studio_episode"] = episode_id
            cfg["studio_confirmed_at"] = ep["story_confirmed_at"]
            cfg["studio_selection"] = [[s["id"], s["active_candidate_id"]] for s in shots]
            cfg["studio_review"] = story_version({**DEFAULTS, **cfg}, root / "configs" / "episode.yaml", sources=sources)
        return cfg, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)
