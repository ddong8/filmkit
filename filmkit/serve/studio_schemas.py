"""Studio FastAPI 请求模型定义（抽离自 studio_api.py，保持向后兼容 re-export）。"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class ProjectCreateReq(BaseModel):
    name: str
    slug: str = ""
    style: str = ""
    aspect: str = "vertical"
    default_engine: str = "external"
    preset: str = "chinese_viral_skit"
    visibility: str = "team"


class ProjectPatchReq(BaseModel):
    name: str | None = None
    style: str | None = None
    aspect: str | None = None
    default_engine: str | None = None
    bgm_path: str | None = None
    preset: str | None = None
    visibility: str | None = None
    apply_preset_style: bool = False


class SceneCreateReq(BaseModel):
    name: str
    description: str = ""


class ScenePatchReq(BaseModel):
    name: str | None = None
    description: str | None = None


class CharacterCreateReq(BaseModel):
    name: str
    role: str = ""
    look: str = ""
    voice: str = "zh-CN-YunxiNeural"
    rate: str = "+0%"
    pitch: str = "+0Hz"
    voice_ref_text: str = ""
    voice_card: dict[str, Any] | None = None


class CharacterPatchReq(BaseModel):
    name: str | None = None
    role: str | None = None
    look: str | None = None
    voice: str | None = None
    rate: str | None = None
    pitch: str | None = None
    voice_ref_text: str | None = None
    voice_card: dict[str, Any] | None = None
    lora_path: str | None = None
    lora_trigger: str | None = None
    lora_strength: float | None = None
    lora_base_model: str | None = None
    lora_status: str | None = None


class EpisodeCreateReq(BaseModel):
    title: str
    slug: str = ""
    aspect: str = "vertical"
    engine: str = "external"
    story_text: str = ""
    subtitle_preset: str = ""
    title_banner: str = ""
    export_profile: str = ""
    bpm: float = 0.0


class EpisodePatchReq(BaseModel):
    title: str | None = None
    aspect: str | None = None
    engine: str | None = None
    transition: str | None = None
    transition_duration: float | None = None
    subtitle_preset: str | None = None
    title_banner: str | None = None
    end_card: str | None = None
    duck_bgm: bool | None = None
    bgm_volume: float | None = None
    bgm_path: str | None = None
    story_text: str | None = None
    story_confirmed: bool | None = None
    export_profile: str | None = None
    bpm: float | None = None


class ContinuityPatchReq(BaseModel):
    wardrobe: dict[str, str] | None = None
    props: dict[str, str] | None = None
    injuries: dict[str, str] | None = None
    time_of_day: str | None = None
    weather: str | None = None
    plot_threads: list[str] | None = None
    notes: str | None = None


class ConfirmStoryReq(BaseModel):
    confirmed: bool = True
    preview_version: str | None = None


class BatchUpscaleReq(BaseModel):
    force: bool = False


class ProjectBatchAnimateReq(BaseModel):
    episode_ids: list[str] = Field(default_factory=list)
    force: bool = False
    chain_frames: bool = False


class CreativeBrief(BaseModel):
    audience: str = Field("", max_length=300)
    comparables: list[str] = Field(default_factory=list, max_length=12)


class BreakdownReq(CreativeBrief):
    story_text: str
    shots: int = 6
    use_writers_room: bool | None = None
    max_rounds: int | None = None
    target_score: int | None = None


class WritersRoomReq(CreativeBrief):
    story_text: str = ""
    title: str = ""
    num_scenes: int = 5
    shots: int = 18
    pitch_count: int | None = None
    max_rounds: int | None = None
    target_score: int | None = None
    output_format: str = "studio_shots"
    apply_to_episode: bool = True
    update_ledger: bool = True


class StoryLedgerPatchReq(BaseModel):
    open_hooks: list[Any] | None = None
    paid_off_hooks: list[Any] | None = None
    knowledge_gaps: dict[str, Any] | None = None
    relationships: dict[str, str] | None = None
    prop_states: dict[str, str] | None = None
    episode_log: list[str] | None = None
    merge: bool = False


class LorebookEntryReq(BaseModel):
    episode_num: int = 1
    category: str = "event"
    title: str = ""
    content: str = ""
    entities: list[str] | str = Field(default_factory=list)
    importance: int = 4
    status: str = "active"


class ExportScriptReq(BaseModel):
    shot_granularity: Literal["multishot_scenes", "focused_shots"] = "multishot_scenes"
    episode_num: int | None = None
    aspect: str = ""
    save_to_disk: bool = False


class ShotDirection(BaseModel):
    """编剧室、分镜增改与剪辑共用的导演标记，显式 False 不能丢。"""
    scene_idx: int | str | None = None
    continuity_id: str | None = None
    location: str | None = None
    speaker: str | None = None
    listener: str | None = None
    focus: str | None = None
    camera: str | None = None
    no_face: bool | None = None
    offscreen: bool | None = None
    voice_over: bool | None = None
    reaction: str | None = None
    reaction_cut: bool | None = None
    reaction_duration: float | None = Field(default=None, gt=0)
    prop_state: str | None = None
    prop_refs: list[str] | None = None
    must_show_events: list[str] | None = None
    continue_action: bool | None = None
    break_continuity: bool | None = None
    chain_tail: bool | None = None
    chain_tail_frames: int | None = Field(default=None, ge=0)


def shot_direction(data: dict[str, Any]) -> dict[str, Any]:
    return {key: data[key] for key in ShotDirection.model_fields if data.get(key) is not None}


class ShotCreateReq(ShotDirection):
    shot_type: str = "image"
    duration: float = 3.5
    motion: str = "locked_static"
    cast: list[str] = Field(default_factory=list)
    dialogue: str = ""
    subtitle: str = ""
    prompt: str = ""
    scene_id: str = ""
    lip_sync: bool | None = None
    audio_bridge: str = ""
    last_frame_path: str = ""
    speaker_side: str = ""
    engine_override: str = ""
    product_overlay_path: str = ""
    product_overlay_pos: str = "bottom_right"


class ShotPatchReq(ShotDirection):
    shot_type: str | None = None
    duration: float | None = None
    motion: str | None = None
    transition: str | None = None
    sfx: str | None = None
    fx: str | None = None
    acting: str | None = None
    voice_space: str | None = None
    overlay_text: str | None = None
    shot_scale: str | None = None
    camera_angle: str | None = None
    eyeline: str | None = None
    lip_sync: bool | None = None
    link_prev: bool | None = None
    scene_id: str | None = None
    last_frame_path: str | None = None
    emotion: str | None = None
    audio_bridge: str | None = None
    speaker_side: str | None = None
    trim_start: float | None = None
    trim_end: float | None = None
    engine_override: str | None = None
    product_overlay_path: str | None = None
    product_overlay_pos: str | None = None
    driving_video_path: str | None = None
    keyframes: list[dict[str, Any]] | None = None
    audio_gain: float | None = None
    cast: list[str] | None = None
    dialogue: str | None = None
    subtitle: str | None = None
    prompt: str | None = None


class ShotTrimReq(BaseModel):
    trim_start: float = 0.0
    trim_end: float = 0.0


class StorageCleanupReq(BaseModel):
    dry_run: bool = True
    retention_days: int = 7


class BatchGenerateReq(BaseModel):
    force: bool = False
    max_workers: int = 3


class BatchAnimateReq(BaseModel):
    force: bool = False
    chain_frames: bool = True
    max_workers: int = 3
    shot_ids: list[str] | None = None
    only_qc_failed: bool = False


class BgmGenerateReq(BaseModel):
    prompt: str
    name: str = "lyria_score"
    model: str = ""


class ReorderReq(BaseModel):
    shot_ids: list[str]


class PickCandidateReq(BaseModel):
    candidate_id: str


class GenerateShotReq(BaseModel):
    count: int = 1


class TtsTestReq(BaseModel):
    text: str
    voice: str = "zh-CN-YunxiNeural"
    rate: str = "+0%"
    pitch: str = "+0Hz"


class SettingsPatchReq(BaseModel):
    llm_provider: str | None = None
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    gemini_model: str | None = None
    antigravity_model: str | None = None
    image_engine: str | None = None
    gemini_image_model: str | None = None
    openai_image_base_url: str | None = None
    openai_image_api_key: str | None = None
    openai_image_model: str | None = None
    tts_engine: str | None = None
    tts_fallback_engine: str | None = None
    tts_base_url: str | None = None
    tts_api_key: str | None = None
    tts_model: str | None = None
    upscale_enabled: bool | None = None
    require_script_approval_before_shoot: bool | None = None
    review_story_risks_before_shoot: bool | None = None
    upscale_model: str | None = None
    upscale_segment_frames: int | None = None
    upscale_color_correction: str | None = None
    upscale_matte_blend: bool | None = None
    auto_voice_anchor: bool | None = None
    video_i2v_engine: str | None = None
    hybrid_routing_enabled: bool | None = None
    hybrid_routing_policy: str | None = None
    preferred_hero_engine: str | None = None
    preferred_broll_engine: str | None = None
    gemini_omni_model: str | None = None
    gemini_omni_task: str | None = None
    gemini_omni_face_crop: bool | None = None
    gemini_omni_resolution: str | None = None
    gemini_omni_concurrency: int | None = None
    video_api_base_url: str | None = None
    video_api_key: str | None = None
    video_api_model: str | None = None
    volc_seedance_resolution: str | None = None
    comfy_host: str | None = None
    comfy_worker_hosts: str | None = None
    compute_provider: str | None = None
    compute_colab_mcp_bin: str | None = None
    compute_colab_cli_bin: str | None = None
    compute_colab_gpus: str | None = None
    compute_colab_high_mem: bool | None = None
    compute_colab_session: str | None = None
    compute_models: str | None = None
    compute_dual_worker: bool | None = None
    compute_h3_safe_sage_attention: bool | None = None
    compute_h3_teacache: bool | None = None
    compute_h3_teacache_thresh: float | None = None
    compute_colab_auto_attach: bool | None = None
    compute_ssh_host: str | None = None
    compute_ssh_port: int | None = None
    compute_ssh_user: str | None = None
    compute_ssh_key_path: str | None = None
    compute_ssh_remote_comfy_port: int | None = None
    compute_ssh_remote_ctrl_port: int | None = None
    h3_speed_tier: str | None = None
    vlm_qc_enabled: bool | None = None
    vlm_qc_model: str | None = None
    vlm_qc_min_score: float | None = None
    vlm_qc_max_retries: int | None = None
    vlm_qc_network_retries: int | None = Field(default=None, ge=0, le=2)
    qc_fail_policy: str | None = None
    asr_qc_enabled: bool | None = None
    asr_qc_min_ratio: float | None = None
    voice_qc_enabled: bool | None = None
    voice_qc_min_sim: float | None = None
    h3_precision: str | None = None
    h3_resolution: str | None = None
    h3_steps: int | None = None
    h3_ref_image_size: str | None = None
    face_lock_enabled: bool | None = None
    face_lock_backend: str | None = None
    face_lock_model: str | None = None
    face_lock_enhancer: str | None = None
    face_lock_enhancer_blend: int | None = None
    face_lock_color_match: bool | None = None
    face_lock_temporal_blend: float | None = None
    face_lock_angle_adaptive: bool | None = None
    face_lock_skip_if_sim_ge: float | None = None
    face_lock_facefusion_dir: str | None = None
    audio_jcut_sec: float | None = None
    audio_lcut_sec: float | None = None
    bgm_emotion_curve: bool | None = None
    bgm_vocal_pocket: bool | None = None
    scene_color_match: bool | None = None
    true_lcut_enabled: bool | None = None
    mandarin_strict_clone: bool | None = None
    shot_loudness_match: bool | None = None
    film_mastering: str | None = None
    ai_label: bool | None = None
    ai_label_text: str | None = None
    portrait_look: str | None = None
    room_tone: str | None = None
    room_tone_volume: float | None = None
    subtitle_karaoke: bool | None = None
    adapt_video_to_speech: bool | None = None
    face_id_qc_enabled: bool | None = None
    face_id_min_sim: float | None = None
    multi_shot_enabled: bool | None = None
    lip_redrive_mode: str | None = None
    compute_with_indextts: bool | None = None
    compute_gdrive_cache: bool | None = None
    compute_gdrive_dir: str | None = None
    compute_auto_start: bool | None = None
    compute_auto_shutdown_min: int | None = None
    compute_hourly_cu_rate: float | None = None
    monthly_budget_usd: float | None = None
    daily_cu_limit: float | None = None
    default_aspect: str | None = None
    default_transition: str | None = None
    default_subtitle_preset: str | None = None
    default_export_profile: str | None = None
    publish_agent_url: str | None = None
    publish_agent_token: str | None = None
    publish_default_mode: str | None = None
    publish_dedup_remux: bool | None = None
    cdn_s3_endpoint: str | None = None
    cdn_s3_bucket: str | None = None
    cdn_s3_access_key: str | None = None
    cdn_s3_secret_key: str | None = None
    cdn_s3_prefix: str | None = None
    cdn_s3_region: str | None = None
    cdn_public_base_url: str | None = None
    cdn_auto_upload: bool | None = None
    wan_steps: int | None = None
    wan_cfg: float | None = None
    wan_shift: float | None = None
    output_fps: int | None = None
    h3_scene_mode: bool | None = None
    h3_face_closeup_refs: bool | None = None
    h3_multi_angle_refs: bool | None = None
    h3_turbo_draft_takes: int | None = None
    h3_upscale_engine: str | None = None
    h3_sol_vae_enabled: bool | None = None
    h3_sol_attn_enabled: bool | None = None
    h3_save_video_latent: bool | None = None
    h3_auto_character_loras: bool | None = None
    cinema_audio_polish: bool | None = None
    neural_foley: bool | None = None
    writers_room_enabled: bool | None = None
    writers_room_pitch_count: int | None = None
    writers_room_max_rounds: int | None = None
    writers_room_target_score: int | None = None
    writers_room_thinking: bool | None = None
    writers_room_dsr_prose: bool | None = None
    writers_room_ibsen_roleplay: bool | None = None
    writers_room_humanizer: bool | None = None
    writers_room_architect_model: str | None = None
    writers_room_dialogue_model: str | None = None
    writers_room_dialogue_base_url: str | None = None
    writers_room_dialogue_api_key: str | None = None
    writers_room_critic_model: str | None = None
    writers_room_director_model: str | None = None


class PublishPrepareReq(BaseModel):
    platforms: list[str] = Field(default_factory=lambda: ["weixin_channels", "douyin", "xiaohongshu", "kuaishou", "bilibili"])
    mode: str = ""
    force_copy: bool = False
    collection_name: str = ""
    auto_submit: bool = False


class PublishJobPatchReq(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    cover_path: str | None = None
    mode: str | None = None
    scheduled_at: str | None = None
    collection_name: str | None = None
    auto_submit: bool | None = None


class PublishSeriesScheduleReq(BaseModel):
    platforms: list[str] = Field(default_factory=lambda: ["weixin_channels", "douyin", "xiaohongshu", "kuaishou", "bilibili"])
    episode_ids: list[str] = Field(default_factory=list)
    start_at: str = ""
    interval_hours: float = Field(default=24.0, ge=0.0, le=720.0)
    mode: str = "draft"
    collection_name: str = ""
    auto_submit: bool = False
    auto_dispatch: bool = False
    force_copy: bool = False


class PublishDispatchReq(BaseModel):
    force: bool = False


class PublishBatchDispatchReq(BaseModel):
    job_ids: list[str] = Field(default_factory=list)
    force: bool = False


class PublishAgentLoginReq(BaseModel):
    platform: str


class RegisterFilmReq(BaseModel):
    project_slug: str
    episode_slug: str
    title: str = ""
    rel_path: str
    duration: float = 0.0
    aspect: str = "vertical"
    project_name: str = ""
    note: str = ""
    shots: list[dict[str, Any]] = Field(default_factory=list)
    characters: list[dict[str, Any]] = Field(default_factory=list)


class PublishAgentHeartbeatReq(BaseModel):
    agent_id: str = "mac"
    playwright: bool = False
    patchright: bool = False
    biliup: bool = False
    chrome: bool = False
    platforms: list[dict[str, Any]] = Field(default_factory=list)
    active_job_ids: list[str] = Field(default_factory=list)


class PublishAgentClaimReq(BaseModel):
    agent_id: str = "mac"
    platforms: list[str] | None = None


class PublishAgentReportReq(BaseModel):
    job_id: str
    claim_tag: str = ""
    status: str
    published_url: str | None = None
    error: str | None = None
    logs: list[str] | None = None
    screenshot_path: str | None = None


class ComfyProbeReq(BaseModel):
    host: str


class ListGatewayModelsReq(BaseModel):
    base_url: str
    api_key: str = ""
    scope: str = ""


class ComputeStartReq(BaseModel):
    models: str | None = None
    gpus: str | None = None


class ComputeInstallModelsReq(BaseModel):
    models: str = "seedvr2_fp16"


class ComputeStopSessionReq(BaseModel):
    name: str = ""
    endpoint: str = ""


class ComputeExtendReq(BaseModel):
    minutes: int = 15


class ComputeBindReq(BaseModel):
    comfy_url: str
    control_url: str = ""
    control_token: str = ""
    tts_url: str = ""
    comfy_worker_urls: list[str] = Field(default_factory=list)


class EpisodeQcAuditReq(BaseModel):
    run_asr: bool = False
    run_face: bool = False
    run_voice: bool = False
    rebuild_sheet: bool = False
