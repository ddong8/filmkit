import { UnauthorizedError, type TaskItem } from "./client";

export interface PresetInfo {
  label: string;
  style: string;
  subtitle_preset?: string;
  breakdown_rules?: string;
  preferred_engine?: string;
  default_mastering?: string;
  default_aspect?: string;
  default_transition?: string;
  default_duck_bgm?: boolean;
  default_bgm_volume?: number;
  default_bpm?: number;
  default_export_profile?: string;
}

export interface Project {
  id: string;
  name: string;
  slug: string;
  style: string;
  aspect: string;
  default_engine: string;
  bgm_path: string;
  preset?: string;
  visibility?: "team" | "private";
  episode_count?: number;
  character_count?: number;
  scene_count?: number;
}

export interface SceneAsset {
  id: string;
  project_id: string;
  name: string;
  description: string;
  reference_path: string;
  created_at?: number;
  updated_at?: number;
}

export interface CharacterVoiceCard {
  secret_motive?: string;
  speech_syntax?: string;
  deflection_tactic?: string;
  forbidden_words?: string[];
  anchor_lines?: string[];
}

export interface StoryLedgerHook {
  id: string;
  setup: string;
  planted_ep?: string;
  urgency?: "high" | "normal" | "low" | string;
  payoff?: string;
  resolved_ep?: string;
}

export interface StoryLedger {
  open_hooks: StoryLedgerHook[];
  paid_off_hooks: StoryLedgerHook[];
  knowledge_gaps: Record<string, { knows: string[]; blind_to: string[] }>;
  relationships: Record<string, string>;
  prop_states: Record<string, string>;
  episode_log: string[];
}

export interface WritersRoomPitch {
  opening_action?: string;
  choice?: string;
  payoff?: string;
  audience_fit?: string;
  risks?: string[];
  excluded?: string[];
  id: string;
  angle?: string;
  episode_title?: string;
  logline?: string;
  hook_3s?: string;
  midpoint_twist?: string;
  cliffhanger?: string;
  anti_formula_edge?: string;
  score?: number;
}

export interface WritersRoomPitchSelection {
  pitches: WritersRoomPitch[];
  winner_id: string;
  selection_reason?: string;
}

export interface WritersRoomLiteraryBeat {
  at?: number;
  speaker?: string;
  objective?: string;
  subtext?: string;
  physical_tell?: string;
  line?: string;
  tone?: string;
  eyeline_hint?: string;
}

export interface WritersRoomLiteraryScene {
  scene_idx?: number;
  location?: string;
  cast?: string[];
  emotion?: string;
  conflict?: string;
  twist?: string;
  spatial_state?: Record<string, { start?: string; end?: string; transition_reason?: string }>;
  beats?: WritersRoomLiteraryBeat[];
}

export interface WritersRoomLiteraryScript {
  scenes?: WritersRoomLiteraryScene[];
}

export interface BlindAttributionConfused {
  id: string;
  scene_idx: number;
  line: string;
  actual: string;
  predicted: string;
  reason?: string;
}

export interface BlindAttributionReport {
  skipped?: boolean;
  reason?: string;
  method?: string;
  model?: string;
  accuracy: number;
  min_accuracy: number;
  passed: boolean;
  total_lines: number;
  correct_lines: number;
  per_character?: Record<string, { total: number; correct: number; accuracy: number }>;
  confused?: BlindAttributionConfused[];
}

export interface SpatialBlockingReport {
  passed: boolean;
  tracked_characters: number;
  scene_coverage?: number;
  total_scenes?: number;
  teleports: Array<{
    character: string;
    from_scene: number;
    from_location: string;
    to_scene: number;
    to_location: string;
  }>;
  trails: Record<string, Array<{ scene_idx: number; start: string; end: string; transition_reason?: string }>>;
}

export interface LorebookEntry {
  id: string;
  episode_num: number;
  category: string;
  title: string;
  content: string;
  entities: string[];
  importance: number;
  status: "open" | "resolved" | "active" | string;
  created_at?: number;
  _score?: number;
}

export interface WritersRoomRound {
  round: number;
  overall_score: number;
  scores: Record<string, number>;
  error_count?: number;
  findings_count?: number;
  revision_route?: string;
  blind_accuracy?: number | null;
  spatial_teleports?: number;
  summary: string;
}

export interface WritersRoomReport {
  review_passed?: boolean;
  director_spec?: {
    direction_audit?: {
      restored_scenes: number[];
      paired_beats: number;
      reaction_cuts: number;
      spoken_beats: number;
    };
  };
  episode_title: string;
  logline: string;
  hook_3s: string;
  cliffhanger: string;
  overall_score: number;
  scores: Record<string, number>;
  summary: string;
  rounds: WritersRoomRound[];
  pitch_selection?: WritersRoomPitchSelection | null;
  ibsen_improvisation?: {
    skipped?: boolean;
    scene_idx?: number;
    participants?: string[];
    turns?: Array<{ turn?: number; speaker?: string; action?: string; line?: string; inner_thought?: string }>;
  } | null;
  humanizer?: {
    applied?: boolean;
    model?: string;
    before_em_dash_ratio?: number;
    after_em_dash_ratio?: number;
    before_flavor_hits?: number;
    after_flavor_hits?: number;
    rollback_reason?: string;
  } | null;
  ai_flavor_audit?: {
    passed?: boolean;
    em_dash_ratio?: number;
    flavor_hits?: number;
    parallel_hits?: number;
  } | null;
  storygraph_audit?: {
    passed?: boolean;
  } | null;
  blind_attribution?: BlindAttributionReport | null;
  spatial_blocking?: SpatialBlockingReport | null;
  lorebook_hits?: LorebookEntry[];
  models_used: Record<string, string>;
  elapsed_sec: number;
  literary_script?: WritersRoomLiteraryScript;
}

export interface Character {
  id: string;
  project_id: string;
  name: string;
  role: string;
  look: string;
  voice: string;
  rate: string;
  pitch: string;
  reference_path: string;
  voice_ref_path: string;
  voice_ref_text?: string;
  voice_card?: CharacterVoiceCard;
  lora_path?: string;
  lora_trigger?: string;
  lora_strength?: number;
  lora_base_model?: string;
  lora_status?: "" | "dataset_ready" | "training" | "ready" | "failed" | string;
  lora_dataset?: string[];
}

export function isVolcArkVideoSettings(
  settings?: Pick<StudioSettings, "video_i2v_engine" | "video_api_base_url" | "video_api_model"> | null
): boolean {
  if (!settings || (settings.video_i2v_engine || "").trim() !== "openai_compat") {
    return false;
  }
  const base = (settings.video_api_base_url || "").trim().toLowerCase();
  if (!base) return false;
  if (
    base.includes("volces.com") ||
    base.includes("volcengine.com") ||
    base.includes("bytepluses.com") ||
    base.includes("/contents/generations/tasks")
  ) {
    return true;
  }
  if (base.includes("/api/v3")) {
    const model = (settings.video_api_model || "").trim().toLowerCase();
    if (!model || model.includes("seedance") || model.includes("doubao") || model.includes("dreamina")) {
      return true;
    }
  }
  return false;
}

export interface Episode {
  id: string;
  project_id: string;
  title: string;
  slug: string;
  aspect: string;
  engine: string;
  transition: string;
  transition_duration: number;
  subtitle_preset: string;
  title_banner: string;
  end_card?: string;
  duck_bgm: boolean;
  bgm_volume: number;
  bgm_path: string;
  story_text: string;
  last_task_id: string;
  story_confirmed?: boolean;
  media_confirmed?: boolean;
  story_confirmed_at?: number;
  script_review_status?: "draft" | "reviewing" | "changes_requested" | "approved" | string;
  script_approved_at?: number;
  script_approved_by?: string;
  script_review_hash?: string;
  export_profile?: "viral_skit" | "clean_film" | "standard";
  bpm?: number;
  shot_count?: number;
  ready_count?: number;
  total_duration?: number;
  updated_at?: number;
  writers_room_report?: WritersRoomReport | null;
}

export interface ShotCandidate {
  id: string;
  path: string;
  revision?: string;
  kind: "image" | "clip";
  source: string;
  created_at: number;
}

export function candidateUrl(candidate: ShotCandidate): string | null {
  if (candidate.revision === "missing") return null;
  const version = candidate.revision ? `&v=${encodeURIComponent(candidate.revision)}` : "";
  return `/api/assets?path=${encodeURIComponent(candidate.path)}${version}`;
}

export interface Shot {
  id: string;
  episode_id: string;
  sort_order: number;
  shot_type: "image" | "clip" | "comfy";
  duration: number;
  motion: string;
  transition?: string;
  sfx?: string;
  fx?: string;
  acting?: string;
  voice_space?: string;
  overlay_text?: string;
  shot_scale?: string;
  camera_angle?: string;
  eyeline?: string;
  lip_sync?: boolean;
  link_prev?: boolean;
  scene_id?: string;
  last_frame_path?: string;
  emotion?: string;
  trim_start?: number;
  trim_end?: number;
  engine_override?: "" | "auto" | "comfy_h3" | "comfy_wan22" | "gemini_omni" | "openai_compat" | string;
  product_overlay_path?: string;
  product_overlay_pos?: "bottom_right" | "bottom_left" | "top_right" | "top_left" | "center" | string;
  driving_video_path?: string;
  keyframes?: TimelineKeyframe[];
  audio_gain?: number;
  audio_bridge?: string;
  speaker_side?: "left" | "right" | "center" | "" | string;
  cast: string[];
  dialogue: string;
  subtitle: string;
  prompt: string;
  active_candidate_id: string;
  candidates: ShotCandidate[];
  active_candidate: ShotCandidate | null;
  tts_preview_path: string;
}

export interface EpisodeDetail {
  project: Project;
  episode: Episode;
  preview_version?: string;
  characters: Character[];
  scenes?: SceneAsset[];
  shots: Shot[];
  last_task: TaskItem | null;
  has_video?: boolean;
}

export interface EpisodeBatchStatus {
  running: boolean;
  mode: string;
  total: number;
  done: number;
  succeeded: number;
  failed: number;
  workers?: number;
  current_shot?: number;
  interrupted?: boolean;
  errors: string[];
  updated_at?: number;
}

export interface ProjectBatchStatus {
  running: boolean;
  mode: string;
  workers: number;
  total_episodes: number;
  done_episodes: number;
  total_shots: number;
  done_shots: number;
  succeeded: number;
  failed: number;
  interrupted?: boolean;
  errors: string[];
  updated_at?: number;
}

export interface VoiceOption {
  id: string;
  label: string;
  gender: string;
}

export interface StudioSettings {
  llm_provider?: "gemini" | "openai_compat" | "antigravity";
  llm_base_url?: string;
  llm_api_key?: string;
  llm_api_key_set?: boolean;
  llm_model?: string;
  gemini_model: string;
  antigravity_model?: string;
  image_engine: "gemini_image" | "openai_compat" | "manual";
  gemini_image_model: string;
  openai_image_base_url: string;
  openai_image_api_key: string;
  openai_image_api_key_set?: boolean;
  openai_image_model: string;
  tts_engine: "native_h3" | "omnivoice" | "gemini_tts" | "edge_tts" | "indextts" | "cosyvoice3" | "fish_speech" | "openai_tts" | "cosyvoice";
  tts_fallback_engine?: string;
  tts_base_url: string;
  tts_api_key: string;
  tts_api_key_set?: boolean;
  tts_model: string;
  upscale_enabled?: boolean;
  require_script_approval_before_shoot?: boolean;
  review_story_risks_before_shoot?: boolean;
  upscale_model?: "7b_fp16" | "7b_sharp_fp16" | "7b_int8" | "3b_int8" | string;
  upscale_segment_frames?: number;
  upscale_color_correction?: "wavelet" | "lab" | "adain" | "none" | string;
  upscale_matte_blend?: boolean;
  auto_voice_anchor?: boolean;
  video_i2v_engine?: "auto" | "comfy_h3" | "comfy_ltx25" | "comfy_wan22" | "gemini_omni" | "openai_compat";
  hybrid_routing_enabled?: boolean;
  hybrid_routing_policy?: "quality_first" | "balanced" | "speed_economy" | string;
  preferred_hero_engine?: string;
  preferred_broll_engine?: string;
  wan_steps?: number;
  wan_cfg?: number;
  wan_shift?: number;
  gemini_omni_model?: string;
  gemini_omni_task?: "auto" | "reference_to_video" | "image_to_video" | string;
  gemini_omni_face_crop?: boolean;
  gemini_omni_resolution?: "360p" | "720p" | "1080p" | string;
  gemini_omni_concurrency?: number;
  video_api_base_url?: string;
  video_api_key?: string;
  video_api_key_set?: boolean;
  video_api_model?: string;
  volc_seedance_resolution?: "480p" | "720p" | "1080p" | string;
  comfy_host: string;
  comfy_worker_hosts?: string;
  compute_provider?: "auto" | "colab_cli" | "colab_mcp" | "ssh_gpu" | "manual";
  compute_colab_mcp_bin?: string;
  compute_colab_cli_bin?: string;
  compute_colab_gpus?: string;
  compute_colab_high_mem?: boolean;
  compute_colab_session?: string;
  compute_ssh_host?: string;
  compute_ssh_port?: number;
  compute_ssh_user?: string;
  compute_ssh_key_path?: string;
  compute_ssh_remote_comfy_port?: number;
  compute_ssh_remote_ctrl_port?: number;
  h3_speed_tier?: "custom" | "quality" | "balanced" | "fast" | string;
  compute_models?: string;
  compute_dual_worker?: boolean;
  h3_pure_native?: boolean;
  compute_h3_safe_sage_attention?: boolean;
  h3_realism_loras?: boolean;
  h3_fl2va_turbo8_enabled?: boolean;
  h3_sched_sol_attn_enabled?: boolean;
  h3_liteca_enabled?: boolean;
  h3_spectrum_enabled?: boolean;
  compute_h3_teacache?: boolean;
  compute_h3_teacache_thresh?: number;
  compute_colab_auto_attach?: boolean;
  vlm_qc_enabled?: boolean;
  vlm_qc_model?: string;
  vlm_qc_min_score?: number;
  vlm_qc_max_retries?: number;
  vlm_qc_network_retries?: number;
  qc_fail_policy?: "block_render" | "warn" | "block" | string;
  asr_qc_enabled?: boolean;
  asr_qc_min_ratio?: number;
  voice_qc_enabled?: boolean;
  voice_qc_min_sim?: number;
  h3_precision?: "bf16" | "int8" | string;
  h3_resolution?: "768p" | "576p" | string;
  h3_steps?: number;
  h3_ref_image_size?: "max" | "match" | string;
  output_fps?: number;
  h3_scene_mode?: boolean;
  h3_face_closeup_refs?: boolean;
  h3_multi_angle_refs?: boolean;
  h3_turbo_draft_takes?: number;
  h3_upscale_engine?: "h3_latent" | "seedvr2" | string;
  h3_sol_vae_enabled?: boolean;
  h3_sol_attn_enabled?: boolean;
  h3_save_video_latent?: boolean;
  h3_auto_character_loras?: boolean;
  cinema_audio_polish?: boolean;
  neural_foley?: boolean;
  writers_room_enabled?: boolean;
  writers_room_pitch_count?: number;
  writers_room_max_rounds?: number;
  writers_room_target_score?: number;
  writers_room_thinking?: boolean;
  writers_room_dsr_prose?: boolean;
  writers_room_ibsen_roleplay?: boolean;
  writers_room_humanizer?: boolean;
  writers_room_architect_model?: string;
  writers_room_dialogue_model?: string;
  writers_room_dialogue_base_url?: string;
  writers_room_dialogue_api_key?: string;
  writers_room_dialogue_api_key_set?: boolean;
  writers_room_critic_model?: string;
  writers_room_director_model?: string;
  face_lock_enabled?: boolean;
  face_lock_backend?: "auto" | "remote_gpu" | "local" | string;
  face_lock_model?: string;
  face_lock_enhancer?: string;
  face_lock_enhancer_blend?: number;
  face_lock_color_match?: boolean;
  face_lock_temporal_blend?: number;
  face_lock_angle_adaptive?: boolean;
  face_lock_skip_if_sim_ge?: number;
  face_lock_facefusion_dir?: string;
  audio_jcut_sec?: number;
  audio_lcut_sec?: number;
  bgm_emotion_curve?: boolean;
  bgm_vocal_pocket?: boolean;
  scene_color_match?: boolean;
  true_lcut_enabled?: boolean;
  mandarin_strict_clone?: boolean;
  shot_loudness_match?: boolean;
  film_mastering?: "auto" | "luminous_porcelain" | "luminous_portrait" | "natural_2383" | "cinema_35mm" | "natural_doc" | "clean_digital" | "none" | string;
  portrait_look?: "auto" | "luminous_fair" | "natural_balanced" | "gritty_cinema" | string;
  room_tone?: "auto" | "warm_indoor" | "office_ac" | "street_distant" | "night_quiet" | "rain_window" | "hall_air" | "none" | string;
  room_tone_volume?: number;
  subtitle_karaoke?: boolean;
  adapt_video_to_speech?: boolean;
  face_id_qc_enabled?: boolean;
  face_id_min_sim?: number;
  multi_shot_enabled?: boolean;
  lip_redrive_mode?: "auto" | "latentsync" | "musetalk" | "infinitetalk" | "off" | string;
  compute_with_indextts?: boolean;
  compute_gdrive_cache?: boolean;
  compute_gdrive_dir?: string;
  compute_auto_start?: boolean;
  compute_auto_shutdown_min?: number;
  compute_hourly_cu_rate?: number;
  monthly_budget_usd?: number;
  daily_cu_limit?: number;
  default_aspect: string;
  default_transition: string;
  default_subtitle_preset: string;
  default_export_profile?: "viral_skit" | "clean_film" | "standard";
  publish_agent_url?: string;
  publish_agent_token?: string;
  publish_agent_token_set?: boolean;
  publish_default_mode?: "draft" | "publish";
  publish_dedup_remux?: boolean;
  cdn_s3_endpoint?: string;
  cdn_s3_bucket?: string;
  cdn_s3_access_key?: string;
  cdn_s3_access_key_set?: boolean;
  cdn_s3_secret_key?: string;
  cdn_s3_secret_key_set?: boolean;
  cdn_s3_prefix?: string;
  cdn_s3_region?: string;
  cdn_public_base_url?: string;
  cdn_auto_upload?: boolean;
  gemini_key_set?: boolean;
  antigravity_cli_available?: boolean;
}

export interface ScriptReviewFinding {
  id: string;
  severity: "error" | "warn" | "info" | string;
  category: "narrative" | "dialogue" | "continuity" | "causality" | "cinematography" | "viral" | string;
  shot_idx: number | null;
  title: string;
  detail: string;
  suggestion: string;
  source?: string;
}

/** v6.3 爆款情绪维度的确定性指标（钩子/情绪曲线/反转/爽点/台词/题材合规） */
export interface ScriptReviewViralMetrics {
  applicable?: boolean;
  total_duration_sec?: number;
  open_info_points?: number;
  hook_types?: string[];
  goal_line_at_sec?: number | null;
  intensity_curve?: number[];
  flat_pairs?: number;
  first_twist_sec?: number | null;
  end_hook?: boolean;
  payoff_beats?: Array<{ type: string; label: string; shot_idx: number; at: number }>;
  payoff_counts?: Record<string, number>;
  payoffs_per_min?: number;
  exclaim_line_ratio?: number;
  long_sentence_count?: number;
  jargon_stacked_lines?: number;
  dialogue_ratio?: number;
  genre_guess?: string;
  compliance_risks?: Record<string, string[]>;
  llm?: Record<string, unknown>;
}

export interface ScriptReviewReport {
  id?: string;
  episode_id?: string;
  method: string;
  overall_score: number;
  scores: {
    narrative: number;
    dialogue: number;
    continuity: number;
    causality: number;
    cinematography: number;
    viral?: number;
  };
  verdict: "pass" | "needs_revision" | "fail" | string;
  summary: string;
  findings: ScriptReviewFinding[];
  metrics?: Record<string, unknown> & { viral?: ScriptReviewViralMetrics };
  script_hash?: string;
  created_at?: number;
}

export interface ScriptAnnotation {
  id: string;
  episode_id: string;
  shot_id: string;
  shot_idx: number | null;
  author: string;
  severity: "error" | "warn" | "info" | string;
  comment: string;
  status: "open" | "resolved" | string;
  created_at: number;
  updated_at: number;
}

export interface ScriptShotDiff {
  shot_idx: number;
  change: "added" | "removed" | "modified" | string;
  fields?: Record<string, { before: string | number; after: string | number }>;
  before?: { dialogue: string; prompt: string; duration: number };
  after?: { dialogue: string; prompt: string; duration: number };
}

export interface ScriptReviewDiff {
  story_changed: boolean;
  old_shot_count: number;
  new_shot_count: number;
  changed_shots: number;
  shot_diffs: ScriptShotDiff[];
}

export interface ScriptRevisionSummary {
  id: string;
  episode_id: string;
  method: string;
  summary: string;
  diff?: ScriptReviewDiff;
  shot_count: number;
  created_at: number;
}

export interface ScriptAnimaticInfo {
  url: string;
  size_bytes: number;
  updated_at: number;
  duration_sec?: number;
  shot_count?: number;
  tts_synthesized?: number;
  warnings?: string[];
}

export interface ScriptReviewState {
  episode_id: string;
  script_review_status: "draft" | "reviewing" | "changes_requested" | "approved" | string;
  script_approved_at: number;
  script_approved_by: string;
  script_approved_fresh: boolean;
  script_hash: string;
  review_stale: boolean;
  require_gate: boolean;
  latest_review: ScriptReviewReport | null;
  annotations: ScriptAnnotation[];
  open_annotations: number;
  revisions: ScriptRevisionSummary[];
  animatic: ScriptAnimaticInfo | null;
}

export interface StudioUser {
  id: string;
  username: string;
  display_name: string;
  role: "admin" | "editor" | "viewer" | string;
  tenant_id: string;
  active: boolean;
  created_at?: number;
}

export interface GpuPoolMonitorStatus {
  running: boolean;
  interval_sec: number;
  last_tick: number;
  probe_count: number;
  online_count: number;
  total_enabled: number;
}

export interface GpuClusterNode {
  id: string;
  name: string;
  comfy_url: string;
  control_url?: string;
  control_token_set?: boolean;
  ssh_host?: string;
  ssh_port?: number;
  ssh_user?: string;
  capabilities: string[];
  gpu_model: string;
  vram_gb: number;
  max_concurrency: number;
  priority: number;
  enabled: boolean;
  status: "online" | "offline" | "unknown" | string;
  vram_free_gb: number;
  queue_depth: number;
  last_seen: number;
  last_error: string;
}

export interface CdnManifest {
  slug: string;
  bucket: string;
  prefix: string;
  mp4_key: string;
  hls_master_key: string;
  mp4_url: string;
  hls_url: string;
  public_base_url: string;
  uploaded_files: number;
  synced_at: string;
}

export interface PublishPlatformAgentStatus {
  platform: string;
  name: string;
  adapter: string;
  ready: boolean;
  logged_in: boolean;
  profile_dir: string;
  note: string;
  cookie_age_days?: number | null;
  cookie_health?: "healthy" | "expiring" | "expired" | "missing" | string;
  expires_in_hours?: number | null;
  engine?: string;
}

export interface SettingsPresetItem {
  id: string;
  name: string;
  summary: string;
  badge: string;
  patch: Partial<StudioSettings>;
}

export interface EpisodeRouteShotPlan {
  shot_id: string;
  sort_order: number;
  duration: number;
  shot_scale: string;
  has_dialogue: boolean;
  engine: string;
  label: string;
  tier: string;
  reason: string;
  policy: string;
  est_cost_usd: number;
  est_wall_sec: number;
}

export interface EpisodeRoutePreview {
  hybrid_enabled: boolean;
  policy: string;
  available_engines: string[];
  shot_count: number;
  engine_breakdown: Record<string, number>;
  total_est_cost_usd: number;
  total_est_wall_sec: number;
  baseline_engine: string;
  cost_saved_pct: number;
  time_saved_pct: number;
  shots: EpisodeRouteShotPlan[];
}

export interface EpisodeProductionMetrics {
  episode_id: string;
  episode_title: string;
  shot_count: number;
  video_ready_shots: number;
  upscaled_shots: number;
  upscale_coverage_pct: number;
  qc_failed_shots: number;
  avg_takes_per_shot: number;
  reroll_rate_pct: number;
  first_pass_rate_pct: number;
  total_cost_usd: number;
  total_duration_sec: number;
  log_calls: number;
  error_calls: number;
  by_engine: Record<string, { calls: number; cost_usd: number; duration_sec: number }>;
  by_action: Record<string, { calls: number; cost_usd: number; duration_sec: number }>;
}

export interface RetentionFeedbackReport {
  sample_sufficient?: boolean;
  minimum_sample?: number;
  metric_samples?: Record<string, number>;
  metric_sufficient?: Record<string, boolean>;
  segments?: Array<{platform: string; episode_id: string; version: string; window: string; views: number;
    hook_3s_rate: number | null; retention_30s_rate: number | null; completion_rate: number | null}>;
  project_id: string;
  scope: "project" | "project_blended" | "global" | "global_blended" | "cold_start" | string;
  sample_views: number;
  external_views?: number;
  external_platforms?: string[];
  bottleneck: string;
  metrics: {
    hook_3s_rate: number;
    retention_30s_rate: number;
    retention_50pct_rate: number;
    avg_completion_rate: number;
    ep1_to_ep2_rate: number;
    avg_watch_sec: number;
  };
  directives: string[];
  top_dramas: Array<{ name: string; views: number; completion_rate: number }>;
  prompt_block: string;
}

export interface OverseasDubLanguage {
  code: string;
  label: string;
  unit: string;
  max_per_sec: number;
}

export interface OverseasDubCueItem {
  idx: number;
  start_sec: number;
  end_sec: number;
  speaker: string;
  source_text: string;
  target_text: string;
  pace_ratio: number;
  over_budget: boolean;
}

export interface OverseasDubResult {
  episode_id: string;
  target_lang: string;
  language_label: string;
  translation_mode: string;
  cue_count: number;
  over_budget_count: number;
  srt_url: string;
  dubbed_video_url?: string;
  lip_synced?: boolean;
  lip_sync_provider?: string;
  lip_synced_segments?: number;
  video_note?: string;
  srt_text: string;
  cues: OverseasDubCueItem[];
}

export interface DraftToHeroUpgradeResult {
  episode_id: string;
  guardrails_applied: number;
  plan: {
    stage: string;
    upgrade_count: number;
    skipped_count: number;
    shot_ids: string[];
    total_est_cost_usd: number;
    total_est_wall_sec: number;
  };
}

export interface ExternalPlatformMetric {
  id: string;
  project_id: string;
  episode_id: string;
  platform: string;
  views: number;
  hook_3s_rate: number;
  retention_30s_rate: number;
  completion_rate: number;
  avg_watch_sec: number;
  likes: number;
  shares: number;
  comments: number;
  note: string;
  recorded_at: number;
}

export interface PublishPlatformMeta {
  id: string;
  name: string;
  adapter: string;
  login_url: string;
  upload_url: string;
  max_title: number;
  max_desc: number;
  max_tags: number;
  supports_draft: boolean;
  supports_schedule: boolean;
  style_hint: string;
  agent_status: PublishPlatformAgentStatus | null;
}

export interface PublishAgentInfo {
  online: boolean;
  url: string;
  playwright: boolean;
  patchright?: boolean;
  biliup: boolean;
  chrome: boolean;
  error: string;
  platform_status: Record<string, PublishPlatformAgentStatus>;
}

export interface PublishCookieHealthItem {
  platform: string;
  name: string;
  logged_in: boolean;
  cookie_health: "healthy" | "expiring" | "expired" | "missing" | string;
  cookie_age_days: number | null;
  expires_in_hours: number | null;
  engine: string;
  note: string;
}

export interface PublishCookieHealthResponse {
  agent_online: boolean;
  patchright: boolean;
  platforms: PublishCookieHealthItem[];
  warnings: string[];
}

export interface PublishJob {
  id: string;
  project_id: string;
  episode_id: string;
  platform: string;
  status: "prepared" | "queued" | "downloading" | "uploading" | "awaiting_user" | "draft_saved" | "published" | "failed" | string;
  mode: "draft" | "publish";
  title: string;
  description: string;
  tags: string[];
  cover_path: string;
  video_path: string;
  video_sha256: string;
  scheduled_at: string;
  collection_name?: string;
  auto_submit?: boolean;
  agent_job_id: string;
  published_url: string;
  error: string;
  logs: string[];
  already_published?: boolean;
  created_at: number;
  updated_at: number;
}

export interface BatchSeriesPublishResponse {
  project_id: string;
  collection_name: string;
  scheduled_episodes: number;
  skipped_episodes: Array<{ episode_id: string; title: string; reason: string }>;
  schedule_plan: Array<{ episode_id: string; title: string; scheduled_at: string; job_count: number }>;
  total_jobs: number;
  dispatched_count: number;
  errors: Array<{ episode_id: string; job_id: string; platform: string; detail: string }>;
  jobs: PublishJob[];
}

export interface EpisodePublishOverview {
  episode: Episode;
  video: { name: string; path: string; size_bytes: number; url: string } | null;
  covers: Array<{ name: string; path: string; url: string }>;
  jobs: PublishJob[];
  has_zip: boolean;
  zip_url: string;
}

export interface ComputeLogEntry {
  ts: number;
  level: string;
  message: string;
}

export interface ComputeState {
  status: "offline" | "connecting" | "awaiting_gpu" | "booting" | "ready" | "stopping" | "error";
  stage: string;
  provider: string;
  gpu: string;
  vram_total_gb: number;
  vram_free_gb: number;
  gpu_util: number;
  ram_gb: number;
  disk_free_gb: number;
  comfy_version: string;
  comfy_url: string;
  comfy_worker_urls?: string[];
  has_control_channel: boolean;
  models: string[];
  started_at: number;
  uptime_sec: number;
  est_cu_used: number;
  hourly_cu_rate: number;
  busy: boolean;
  idle_sec: number;
  auto_shutdown_min: number;
  auto_shutdown_in_sec: number | null;
  error: string;
  logs: ComputeLogEntry[];
}

export interface ColabSessionItem {
  name: string;
  endpoint: string;
  hardware: string;
  shape: string;
  variant: string;
  status: string;
  raw: string;
}

export interface ColabAccountOverview {
  cli_installed: boolean;
  cli_authorized: boolean;
  balance_cu: number | null;
  usage_rate_per_hr: number | null;
  active_assignments: number;
  sessions: ColabSessionItem[];
  checked_at: number;
  error: string;
}

export interface BgmItem {
  name: string;
  path: string;
  size: number;
  url: string;
}

export interface UsageEngineStat {
  action: string;
  engine: string;
  model: string;
  calls: number;
  ok_calls: number;
  total_cost_usd: number;
  total_cu?: number;
  avg_ms: number;
}

export interface EpisodeCostStat {
  episode_id: string;
  episode_title: string;
  project_name: string;
  calls: number;
  ok_calls: number;
  total_cost_usd: number;
  total_cu: number;
  total_ms: number;
  engines: string;
}

export interface EpisodeQcShotItem {
  shot_id: string;
  sort_order: number;
  has_media: boolean;
  is_video: boolean;
  width: number;
  height: number;
  duration: number;
  source: string;
  upscaled: boolean;
  face_locked: boolean;
  qc_failed?: boolean;
  trim_start?: number;
  trim_end?: number;
  candidate_count?: number;
  dialogue: string;
  asr: {
    passed?: boolean;
    skipped?: boolean;
    match_ratio?: number;
    complete?: boolean;
    accent_issues?: string;
    spoken_text?: string;
    issues?: string[];
  } | null;
  faces?: Array<{
    name: string;
    mean: number;
    min: number;
    presence: number;
    passed: boolean;
  }>;
  voice_timbre?: {
    passed?: boolean;
    skipped?: boolean;
    similarity?: number;
    spec_similarity?: number;
    anchor_f0_hz?: number;
    clip_f0_hz?: number;
  } | null;
  dynamics?: {
    skipped?: boolean;
    dynamics_score?: number;
    dynamic_degree?: number;
    motion_smoothness?: number;
    av_sync_score?: number;
    stiff_flag?: boolean;
  } | null;
  gnm_face?: {
    skipped?: boolean;
    lip_sync_score?: number;
    lip_lag_ms?: number;
    expression_liveliness?: number;
    blink_events?: number;
    gaze_stare_ratio?: number;
    face_integrity?: number;
    gnm_face_score?: number;
    dead_stare_flag?: boolean;
    lip_frozen_flag?: boolean;
    flat_expression_flag?: boolean;
    face_distortion_flag?: boolean;
  } | null;
  motion_strip_url?: string;
}

export interface EpisodeQcSummary {
  episode_id: string;
  story_confirmed: boolean;
  contact_sheet_path: string;
  contact_sheet_url: string;
  totals: {
    shots: number;
    ready_clips: number;
    upscaled: number;
    face_locked: number;
    qc_failed?: number;
    asr_checked: number;
    asr_passed: number;
    voice_checked?: number;
    voice_passed?: number;
  };
  shots: EpisodeQcShotItem[];
}

export interface StorageHealthReport {
  root: string;
  disk: {
    total_gb: number;
    used_gb: number;
    free_gb: number;
    used_pct: number;
    level: "ok" | "warning" | "critical" | string;
    warning: boolean;
  };
  breakdown_mb: Record<string, number>;
  retention_days?: number;
  reclaimable_count: number;
  reclaimable_mb: number;
  items?: Array<{ path: string; kind: string; bytes: number }>;
  protected_note: string;
  dry_run?: boolean;
  deleted_count?: number;
  freed_mb?: number;
}

export interface FastRepackResult {
  ok: boolean;
  path: string;
  video_url: string;
  duration_sec: number;
  resolution: string;
  reused_segments: number;
  encoded_segments: number;
  clause_aligned_subs?: number;
  color_matched_segments?: number;
  overlays_applied?: number;
  bpm_snapped?: number;
  sfx_applied?: number;
  film_mastering?: string;
  transition?: string;
  karaoke_subs?: boolean;
  lcut_applied?: number;
  end_card_added?: boolean;
  top_badge?: string;
  elapsed_sec: number;
  warnings?: string[];
}

export interface ProjectContinuity {
  wardrobe: Record<string, string>;
  props: Record<string, string>;
  injuries: Record<string, string>;
  time_of_day: string;
  weather: string;
  plot_threads: string[];
  notes: string;
}

export interface TimelineKeyframe {
  t: number;
  scale: number;
  x: number;
  y: number;
  opacity: number;
  easing: "linear" | "ease_in_out" | "ease_out" | string;
}

export interface LoraJob {
  id: string;
  character_id: string;
  project_id: string;
  base_model: string;
  trigger_word: string;
  rank: number;
  epochs: number;
  learning_rate: number;
  sample_count: number;
  status: string;
  progress: number;
  dataset_dir: string;
  output_lora_name: string;
  command_script: string;
  log_text: string;
  created_at: number;
  updated_at: number;
}

export interface CharacterLoraInfo {
  character: Character;
  recommended_trigger: string;
  dataset_photos: string[];
  dataset_ready: boolean;
  bundle_url: string;
  jobs: LoraJob[];
}

export interface TimelineClip {
  shot_id: string;
  sort_order: number;
  start: number;
  duration: number;
  orig_duration: number;
  trim_start: number;
  trim_end: number;
  has_media: boolean;
  has_clip: boolean;
  filmstrip_url: string;
  media_url: string;
  waveform: number[];
  transition: string;
  sfx: string;
  emotion: string;
  engine_override: string;
  lip_sync: boolean;
  dialogue: string;
  subtitle: string;
  product_overlay_path: string;
  keyframes?: TimelineKeyframe[];
  audio_gain?: number;
  driving_video_path?: string;
}

export interface TimelineSubtitle {
  shot_id: string;
  sort_order: number;
  start: number;
  end: number;
  text: string;
}

export interface TimelineSfxMarker {
  shot_id: string;
  sort_order: number;
  time: number;
  name: string;
}

export interface EpisodeTimelineData {
  episode_id: string;
  project_id: string;
  title: string;
  total_duration: number;
  bpm: number;
  beats: number[];
  transition: string;
  has_video: boolean;
  video_url: string;
  hls_ready: boolean;
  hls_url: string;
  clips: TimelineClip[];
  subtitles: TimelineSubtitle[];
  sfx_markers: TimelineSfxMarker[];
  bgm: {
    path: string;
    name: string;
    volume: number;
    duck_bgm: boolean;
    waveform: number[];
  };
}

export interface UsageLogItem {
  id: string;
  action: string;
  engine: string;
  model: string;
  target_id: string;
  project_id?: string;
  episode_id?: string;
  duration_ms: number;
  status: string;
  est_cost_usd: number;
  compute_units?: number;
  detail: string;
  created_at: number;
}

interface WatchTimedSamples {
  hook_3s_samples?: number;
  retention_30s_samples?: number;
}

export interface WatchAnalyticsDramaStat extends WatchTimedSamples {
  ep1_uv?: number;
  full_watch_rate?: number;
  project_id: string;
  project_name: string;
  slug: string;
  views_count: number;
  unique_viewers: number;
  hook_3s_rate?: number;
  retention_30s_rate?: number;
  completion_rate: number;
  avg_watch_sec: number;
  sequel_rate: number;
  ep1_to_ep2_rate?: number;
  hit_score?: number;
}

export interface WatchAnalyticsEpisodeStat extends WatchTimedSamples {
  full_watch_rate?: number;
  episode_id: string;
  project_id: string;
  project_name: string;
  episode_title: string;
  views_count: number;
  unique_viewers: number;
  hook_3s_rate?: number;
  retention_30s_rate?: number;
  completion_rate: number;
  avg_watch_sec: number;
  continued_next_count: number;
  sequel_rate: number;
}

export interface WatchRetentionStage {
  stage: string;
  label: string;
  count: number;
  rate: number;
  base?: number;
}

export interface WatchAnalyticsOverview {
  days: number;
  summary: WatchTimedSamples & {
    hook_3s_uv?: number;
    retention_30s_uv?: number;
    total_views: number;
    unique_viewers: number;
    ep1_uv?: number;
    ep1_finished_uv?: number;
    ep2_after_finish_24h_uv?: number;
    ep2_after_finish_24h_rate?: number;
    full_watch_rate?: number;
    period_views: number;
    period_uv: number;
    hook_3s_rate?: number;
    retention_30s_rate?: number;
    retention_50pct_rate?: number;
    avg_completion_rate: number;
    avg_watch_sec: number;
    sequel_conversion_rate: number;
    ep1_to_ep2_rate?: number;
    mobile_ratio: number;
    mobile_views: number;
    desktop_views: number;
  };
  retention_funnel?: WatchRetentionStage[];
  device_breakdown: Array<{ device: string; label: string; views: number; pct: number }>;
  by_drama: WatchAnalyticsDramaStat[];
  by_episode: WatchAnalyticsEpisodeStat[];
  daily_trend: Array<{ date: string; views: number; uv: number }>;
}

export interface AnalyticsSummary {
  inventory: {
    projects: number;
    episodes: number;
    shots: number;
    characters: number;
    scenes?: number;
  };
  totals: {
    calls: number;
    ok_calls: number;
    est_cost_usd: number;
    total_cu?: number;
  };
  budget?: {
    month_cost_usd: number;
    monthly_budget_usd: number;
    month_over_budget: boolean;
    day_cu: number;
    daily_cu_limit: number;
    day_over_cu: boolean;
  };
  render_tasks: {
    total: number;
    done: number;
    failed: number;
    running: number;
  };
  by_engine: UsageEngineStat[];
  by_episode?: EpisodeCostStat[];
  recent: UsageLogItem[];
  watch_analytics?: WatchAnalyticsOverview;
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, { credentials: "same-origin", ...init });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401) throw new UnauthorizedError(data.error || "请先登录");
  if (!res.ok) throw new Error(data.error || (typeof data.detail === "string" ? data.detail : `HTTP ${res.status}`));
  return data as T;
}

const jsonInit = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export interface Screening {
  id: string;
  episode_id: string;
  next_id: string;
  start: number;
  end: number;
  duration: number;
  minimum: number;
  state: "preparing" | "draft" | "open" | "closed" | "failed";
  arms: { arm: "A" | "B"; n: number; hook: number; stay: number; finishes: number; follows: number; avg_watch_sec?: number }[];
  note: string;
}

export const studioApi = {
  listScreenings: (pid: string) => req<{items: Screening[]}>(`/api/studio/projects/${pid}/screenings`),
  prepareScreening: (
    pid: string,
    body: Pick<Screening, "episode_id" | "next_id" | "start" | "end" | "minimum"> & { async_render?: boolean },
  ) =>
    req<Screening>(`/api/studio/projects/${pid}/screenings`, jsonInit("POST", body)),
  toggleScreening: (id: string, action: "open" | "closed") =>
    req<Screening>(`/api/studio/screenings/${id}/${action}`, { method: "POST" }),
  listVoices: () => req<{ voices: VoiceOption[] }>("/api/studio/voices"),
  previewVoice: (text: string, voice: string, rate = "+0%", pitch = "+0Hz") =>
    req<{ url: string; engine?: string }>(
      "/api/studio/voices/preview",
      jsonInit("POST", { text, voice, rate, pitch })
    ),

  listBgm: () => req<{ items: BgmItem[] }>("/api/studio/bgm"),
  generateBgm: (prompt: string, name = "lyria_score", model = "lyria-3-pro-preview") =>
    req<{ item: BgmItem & { model?: string } }>(
      "/api/studio/bgm/generate",
      jsonInit("POST", { prompt, name, model })
    ),
  autoGenerateBgm: (eid: string) =>
    req<{
      item: BgmItem & { model?: string; engine?: string; mood?: string; prompt?: string };
      episode: Episode;
    }>(`/api/studio/episodes/${eid}/auto-bgm`, { method: "POST" }),
  uploadBgm: (file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ item: BgmItem }>("/api/studio/bgm/upload", {
      method: "POST",
      body: form,
    });
  },

  getAnalytics: (limit = 40, days = 30) =>
    req<AnalyticsSummary>(`/api/studio/analytics?limit=${limit}&days=${days}`),
  getWatchAnalytics: (days = 30) =>
    req<WatchAnalyticsOverview>(`/api/studio/analytics/watch?days=${days}`),
  storageBackupUrl: () => "/api/studio/storage/backup",
  computeInstallModels: (models = "seedvr2_fp16") =>
    req<{ ok: boolean; via: string; models: string[]; compute: ComputeState }>(
      "/api/studio/compute/install-models",
      jsonInit("POST", { models })
    ),
  getEpisodeQcSummary: (eid: string, rebuild = false) =>
    req<EpisodeQcSummary>(`/api/studio/episodes/${eid}/qc-summary${rebuild ? "?rebuild=true" : ""}`),
  runEpisodeQcAudit: (
    eid: string,
    payload?: { run_asr?: boolean; run_face?: boolean; run_voice?: boolean; rebuild_sheet?: boolean }
  ) => req<EpisodeQcSummary>(`/api/studio/episodes/${eid}/qc-audit`, jsonInit("POST", payload || {})),
  getStorageHealth: (retentionDays = 7) =>
    req<StorageHealthReport>(`/api/studio/storage/health?retention_days=${retentionDays}`),
  cleanupStorage: (payload: { dry_run: boolean; retention_days: number }) =>
    req<StorageHealthReport>("/api/studio/storage/cleanup", jsonInit("POST", payload)),

  getSettings: () => req<{ settings: StudioSettings }>("/api/studio/settings"),
  updateSettings: (patch: Partial<StudioSettings>) =>
    req<{ settings: StudioSettings }>("/api/studio/settings", jsonInit("PUT", patch)),
  probeComfy: (host: string) =>
    req<{ ok: boolean; gpu?: string; vram_free_gb?: number; error?: string }>(
      "/api/studio/engines/probe-comfy",
      jsonInit("POST", { host })
    ),
  listGatewayModels: (base_url: string, api_key = "", scope = "") =>
    req<{ models: string[] }>(
      "/api/studio/engines/list-models",
      jsonInit("POST", { base_url, api_key, scope })
    ),

  computeStatus: () => req<{ compute: ComputeState }>("/api/studio/compute/status"),
  computeAccount: (refresh = false) =>
    req<{ account: ColabAccountOverview; compute: ComputeState }>(
      `/api/studio/compute/account?refresh=${refresh ? "true" : "false"}`
    ),
  computeStopSession: (name: string, endpoint: string) =>
    req<{ ok: boolean; compute: ComputeState; account: ColabAccountOverview }>(
      "/api/studio/compute/sessions/stop",
      jsonInit("POST", { name, endpoint })
    ),
  computeStart: (models?: string, gpus?: string) =>
    req<{ compute: ComputeState }>(
      "/api/studio/compute/start",
      jsonInit("POST", { ...(models ? { models } : {}), ...(gpus ? { gpus } : {}) })
    ),
  computeStop: () => req<{ compute: ComputeState }>("/api/studio/compute/stop", { method: "POST" }),
  computeCheckGpu: () =>
    req<{ compute: ComputeState }>("/api/studio/compute/check-gpu", { method: "POST" }),
  computeExtend: (minutes = 15) =>
    req<{ compute: ComputeState }>("/api/studio/compute/extend", jsonInit("POST", { minutes })),
  computeBind: (comfy_url: string, control_url = "", control_token = "") =>
    req<{ compute: ComputeState }>(
      "/api/studio/compute/bind",
      jsonInit("POST", { comfy_url, control_url, control_token })
    ),

  listPresets: () => req<{ presets: Record<string, PresetInfo> }>("/api/studio/presets"),
  listProjects: () => req<{ projects: Project[] }>("/api/studio/projects"),
  createProject: (payload: {
    name: string;
    style?: string;
    aspect?: string;
    preset?: string;
    default_engine?: string;
  }) =>
    req<{ project: Project; default_episode: Episode }>(
      "/api/studio/projects",
      jsonInit("POST", payload)
    ),
  patchProject: (pid: string, patch: Partial<Project> & { apply_preset_style?: boolean }) =>
    req<{ project: Project }>(`/api/studio/projects/${pid}`, jsonInit("PATCH", patch)),
  deleteProject: (pid: string) =>
    req<{ ok: boolean }>(`/api/studio/projects/${pid}`, { method: "DELETE" }),

  listScenes: (pid: string) => req<{ scenes: SceneAsset[] }>(`/api/studio/projects/${pid}/scenes`),
  createScene: (pid: string, payload: { name: string; description?: string }) =>
    req<{ scene: SceneAsset }>(`/api/studio/projects/${pid}/scenes`, jsonInit("POST", payload)),
  patchScene: (scid: string, patch: Partial<Pick<SceneAsset, "name" | "description">>) =>
    req<{ scene: SceneAsset }>(`/api/studio/scenes/${scid}`, jsonInit("PATCH", patch)),
  deleteScene: (scid: string) =>
    req<{ ok: boolean }>(`/api/studio/scenes/${scid}`, { method: "DELETE" }),
  uploadSceneRef: (scid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ scene: SceneAsset; url: string }>(`/api/studio/scenes/${scid}/reference`, {
      method: "POST",
      body: form,
    });
  },
  generateSceneRef: (scid: string) =>
    req<{ scene: SceneAsset; source: string; url: string }>(
      `/api/studio/scenes/${scid}/generate-ref`,
      { method: "POST" }
    ),

  listCharacters: (pid: string) =>
    req<{ characters: Character[] }>(`/api/studio/projects/${pid}/characters`),
  createCharacter: (
    pid: string,
    payload: { name: string; role?: string; look?: string; voice?: string; rate?: string; pitch?: string }
  ) =>
    req<{ character: Character }>(
      `/api/studio/projects/${pid}/characters`,
      jsonInit("POST", payload)
    ),
  patchCharacter: (cid: string, patch: Partial<Character>) =>
    req<{ character: Character }>(`/api/studio/characters/${cid}`, jsonInit("PATCH", patch)),
  deleteCharacter: (cid: string) =>
    req<{ ok: boolean }>(`/api/studio/characters/${cid}`, { method: "DELETE" }),
  uploadCharacterRef: (cid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ character: Character; url: string }>(`/api/studio/characters/${cid}/reference`, {
      method: "POST",
      body: form,
    });
  },
  uploadCharacterVoiceRef: (cid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ character: Character; url: string }>(`/api/studio/characters/${cid}/voice-ref`, {
      method: "POST",
      body: form,
    });
  },
  generateCharacterRef: (cid: string) =>
    req<{ character: Character; source: string; url: string }>(
      `/api/studio/characters/${cid}/generate-ref`,
      { method: "POST" }
    ),

  listEpisodes: (pid: string) =>
    req<{ episodes: Episode[] }>(`/api/studio/projects/${pid}/episodes`),
  createEpisode: (pid: string, payload: { title: string; aspect?: string; engine?: string }) =>
    req<{ episode: Episode }>(`/api/studio/projects/${pid}/episodes`, jsonInit("POST", payload)),
  getEpisode: (eid: string) => req<EpisodeDetail>(`/api/studio/episodes/${eid}`),
  patchEpisode: (eid: string, patch: Partial<Episode>) =>
    req<{ episode: Episode }>(`/api/studio/episodes/${eid}`, jsonInit("PATCH", patch)),
  deleteEpisode: (eid: string) =>
    req<{ ok: boolean }>(`/api/studio/episodes/${eid}`, { method: "DELETE" }),
  confirmStory: (eid: string, confirmed = true, preview_version?: string) =>
    req<{ episode: Episode }>(`/api/studio/episodes/${eid}/confirm-story`, jsonInit("POST", { confirmed, preview_version })),
  batchGenerate: (eid: string, payload?: { force?: boolean; max_workers?: number }) =>
    req<{ batch: EpisodeBatchStatus }>(
      `/api/studio/episodes/${eid}/batch-generate`,
      jsonInit("POST", payload || {})
    ),
  batchAnimate: (eid: string, payload?: { force?: boolean; chain_frames?: boolean; max_workers?: number }) =>
    req<{ batch: EpisodeBatchStatus }>(
      `/api/studio/episodes/${eid}/batch-animate`,
      jsonInit("POST", payload || {})
    ),
  batchUpscale: (eid: string, payload?: { force?: boolean }) =>
    req<{ batch: EpisodeBatchStatus }>(
      `/api/studio/episodes/${eid}/batch-upscale`,
      jsonInit("POST", payload || {})
    ),
  getBatchStatus: (eid: string) =>
    req<{ batch: EpisodeBatchStatus }>(`/api/studio/episodes/${eid}/batch-status`),
  batchAnimateProject: (pid: string, payload?: { episode_ids?: string[]; force?: boolean; chain_frames?: boolean }) =>
    req<{ batch: ProjectBatchStatus }>(
      `/api/studio/projects/${pid}/batch-animate-episodes`,
      jsonInit("POST", payload || {})
    ),
  getProjectBatchAnimateStatus: (pid: string) =>
    req<{ batch: ProjectBatchStatus }>(`/api/studio/projects/${pid}/batch-animate-status`),
  checkEpisodeStreamVideo: (eid: string) =>
    req<{ ready: boolean; variant: string }>(`/api/studio/episodes/${eid}/stream-video?check=true`),

  aiBreakdown: (eid: string, story_text: string, shots: number, opts?: { audience?: string; comparables?: string[]; use_writers_room?: boolean; max_rounds?: number; target_score?: number }) =>
    req<{ model: string; project: Project; characters: Character[]; shots: Shot[]; writers_room?: WritersRoomReport; story_ledger?: StoryLedger }>(
      `/api/studio/episodes/${eid}/ai-breakdown`,
      jsonInit("POST", { story_text, shots, ...(opts || {}) })
    ),

  runWritersRoom: (
    eid: string,
    payload?: {
      story_text?: string;
      title?: string;
      num_scenes?: number;
      shots?: number;
      pitch_count?: number;
      audience?: string;
      comparables?: string[];
      max_rounds?: number;
      target_score?: number;
      output_format?: "studio_shots" | "h3_scenes";
      apply_to_episode?: boolean;
      update_ledger?: boolean;
    }
  ) =>
    req<{ writers_room: WritersRoomReport; story_ledger: StoryLedger; shots: Shot[] }>(
      `/api/studio/episodes/${eid}/writers-room`,
      jsonInit("POST", payload || {})
    ),

  getStoryLedger: (pid: string) =>
    req<{ project_id: string; story_ledger: StoryLedger; prompt_summary: string }>(
      `/api/studio/projects/${pid}/story-ledger`
    ),

  putStoryLedger: (pid: string, payload: Partial<StoryLedger> & { merge?: boolean }) =>
    req<{ project_id: string; story_ledger: StoryLedger; prompt_summary: string }>(
      `/api/studio/projects/${pid}/story-ledger`,
      jsonInit("PUT", payload)
    ),

  getLorebook: (pid: string, opts?: { q?: string; entities?: string; current_ep?: number; top_k?: number }) => {
    const sp = new URLSearchParams();
    if (opts?.q) sp.set("q", opts.q);
    if (opts?.entities) sp.set("entities", opts.entities);
    if (opts?.current_ep) sp.set("current_ep", String(opts.current_ep));
    if (opts?.top_k) sp.set("top_k", String(opts.top_k));
    const qs = sp.toString();
    return req<{ project_id: string; total: number; query: string; entries: LorebookEntry[] }>(
      `/api/studio/projects/${pid}/lorebook${qs ? `?${qs}` : ""}`
    );
  },

  addLorebookEntry: (
    pid: string,
    payload: { episode_num?: number; category?: string; title: string; content: string; entities?: string[]; importance?: number; status?: string }
  ) =>
    req<{ project_id: string; total: number; entries: LorebookEntry[] }>(
      `/api/studio/projects/${pid}/lorebook`,
      jsonInit("POST", payload)
    ),

  rebuildLorebook: (pid: string) =>
    req<{ project_id: string; total: number; entries: LorebookEntry[] }>(
      `/api/studio/projects/${pid}/lorebook/rebuild`,
      { method: "POST" }
    ),

  exportWritersRoomScript: (eid: string, payload?: {
    episode_num?: number;
    aspect?: string;
    save_to_disk?: boolean;
    shot_granularity?: "multishot_scenes" | "focused_shots";
  }) =>
    req<{ filename: string; episode_num: number; scene_count: number; saved_path: string; script_code: string }>(
      `/api/studio/episodes/${eid}/writers-room/export-script`,
      jsonInit("POST", payload || {})
    ),

  addShot: (eid: string, payload?: Partial<Shot>) =>
    req<{ shot: Shot }>(`/api/studio/episodes/${eid}/shots`, jsonInit("POST", payload || {})),
  patchShot: (sid: string, patch: Partial<Shot>) =>
    req<{ shot: Shot }>(`/api/studio/shots/${sid}`, jsonInit("PATCH", patch)),
  deleteShot: (sid: string) =>
    req<{ ok: boolean }>(`/api/studio/shots/${sid}`, { method: "DELETE" }),
  reorderShots: (eid: string, shot_ids: string[]) =>
    req<{ shots: Shot[] }>(`/api/studio/episodes/${eid}/shots/reorder`, jsonInit("POST", { shot_ids })),

  uploadShotAsset: (sid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ shot: Shot; url: string }>(`/api/studio/shots/${sid}/upload`, {
      method: "POST",
      body: form,
    });
  },
  generateShotImages: (sid: string, count = 1) =>
    req<{ shot: Shot }>(`/api/studio/shots/${sid}/generate`, jsonInit("POST", { count })),
  pickCandidate: (sid: string, candidate_id: string) =>
    req<{ shot: Shot }>(`/api/studio/shots/${sid}/pick`, jsonInit("POST", { candidate_id })),
  ttsPreviewShot: (sid: string) =>
    req<{ shot: Shot; voice: string; url: string }>(`/api/studio/shots/${sid}/tts-preview`, {
      method: "POST",
    }),
  uploadShotLastFrame: (sid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ shot: Shot; url: string }>(`/api/studio/shots/${sid}/last-frame`, {
      method: "POST",
      body: form,
    });
  },
  usePrevLastFrame: (sid: string) =>
    req<{ shot: Shot; url: string }>(`/api/studio/shots/${sid}/use-prev-last-frame`, {
      method: "POST",
    }),
  lipsyncShot: (sid: string) =>
    req<{ shot: Shot; source: string; url: string }>(`/api/studio/shots/${sid}/lipsync`, {
      method: "POST",
    }),
  animateShot: (sid: string) =>
    req<{ shot: Shot; source: string; url: string }>(`/api/studio/shots/${sid}/animate`, {
      method: "POST",
    }),
  syncAudioDurations: (eid: string) =>
    req<{
      adjusted: Array<{ shot_id: string; sort_order: number; audio_sec: number; duration: number }>;
      shots: Shot[];
    }>(`/api/studio/episodes/${eid}/sync-audio-durations`, { method: "POST" }),

  trimShot: (sid: string, trim_start: number, trim_end: number) =>
    req<{ shot: Shot; trimmed: boolean; duration: number; path?: string }>(
      `/api/studio/shots/${sid}/trim`,
      jsonInit("POST", { trim_start, trim_end })
    ),
  uploadShotProductOverlay: (sid: string, file: File, position = "bottom_right") => {
    const form = new FormData();
    form.append("file", file, file.name);
    form.append("position", position);
    return req<{ shot: Shot; path: string; url: string }>(
      `/api/studio/shots/${sid}/product-overlay?position=${encodeURIComponent(position)}`,
      { method: "POST", body: form }
    );
  },
  getProjectContinuity: (pid: string) =>
    req<{ project_id: string; continuity: ProjectContinuity; prompt_summary: string }>(
      `/api/studio/projects/${pid}/continuity`
    ),
  updateProjectContinuity: (pid: string, patch: Partial<ProjectContinuity>) =>
    req<{ project_id: string; continuity: ProjectContinuity; prompt_summary: string }>(
      `/api/studio/projects/${pid}/continuity`,
      jsonInit("PUT", patch)
    ),
  extractEpisodeContinuity: (eid: string, use_llm = true) =>
    req<{
      project_id: string;
      episode_id: string;
      method?: string;
      extracted: ProjectContinuity;
      continuity: ProjectContinuity;
      prompt_summary: string;
    }>(`/api/studio/episodes/${eid}/extract-continuity?use_llm=${use_llm ? "true" : "false"}`, { method: "POST" }),
  detectEpisodeBpm: (eid: string, apply = true) =>
    req<{ ok: boolean; bpm: number; applied_bpm: number; confidence: number; episode: Episode }>(
      `/api/studio/episodes/${eid}/detect-bpm?apply=${apply ? "true" : "false"}`,
      { method: "POST" }
    ),
  syncBpmDurations: (eid: string) =>
    req<{
      ok: boolean;
      bpm: number;
      auto_detected: boolean;
      adjusted: Array<{ shot_id: string; sort_order: number; old_duration: number; duration: number }>;
      shots: Shot[];
    }>(`/api/studio/episodes/${eid}/sync-bpm-durations`, { method: "POST" }),
  fastRepackEpisode: (eid: string) =>
    req<FastRepackResult>(`/api/studio/episodes/${eid}/fast-repack`, { method: "POST" }),
  getEpisodeTimeline: (eid: string) =>
    req<EpisodeTimelineData>(`/api/studio/episodes/${eid}/timeline`),
  applyEpisodeTimeline: (
    eid: string,
    payload: {
      clips?: Array<{
        shot_id: string;
        trim_start?: number;
        trim_end?: number;
        duration?: number;
        subtitle?: string;
        transition?: string;
        sfx?: string;
        keyframes?: TimelineKeyframe[];
        audio_gain?: number;
      }>;
      shot_order?: string[];
      bpm?: number;
      bgm_volume?: number;
      duck_bgm?: boolean;
    }
  ) =>
    req<{ ok: boolean; updated_clips: number; reordered: boolean; episode: Episode; shots: Shot[] }>(
      `/api/studio/episodes/${eid}/timeline/apply`,
      jsonInit("POST", payload)
    ),
  renderEpisode: (eid: string) =>
    req<{ task: TaskItem; yaml: string; compute_started?: boolean }>(
      `/api/studio/episodes/${eid}/render`,
      { method: "POST" }
    ),

  getPublishPlatforms: () =>
    req<{ platforms: PublishPlatformMeta[]; agent: PublishAgentInfo }>("/api/studio/publish/platforms"),
  getPublishCookieHealth: () =>
    req<PublishCookieHealthResponse>("/api/studio/publish/cookie-health"),
  triggerPublishLogin: (platform: string) =>
    req<{ ok: boolean; platform: string; message: string }>(
      "/api/studio/publish/agent/login",
      jsonInit("POST", { platform })
    ),
  getEpisodePublish: (eid: string) =>
    req<EpisodePublishOverview>(`/api/studio/episodes/${eid}/publish`),
  prepareEpisodePublish: (
    eid: string,
    payload: {
      platforms: string[];
      mode?: string;
      force_copy?: boolean;
      collection_name?: string;
      auto_submit?: boolean;
    }
  ) =>
    req<{
      covers: Array<{ name: string; path: string; url: string }>;
      jobs: PublishJob[];
      zip_url: string;
      dedup_remux: boolean;
    }>(`/api/studio/episodes/${eid}/publish/prepare`, jsonInit("POST", payload)),
  batchScheduleSeriesPublish: (
    pid: string,
    payload: {
      platforms: string[];
      episode_ids?: string[];
      start_at?: string;
      interval_hours?: number;
      mode?: "draft" | "publish";
      collection_name?: string;
      auto_submit?: boolean;
      auto_dispatch?: boolean;
      force_copy?: boolean;
    }
  ) =>
    req<BatchSeriesPublishResponse>(
      `/api/studio/projects/${pid}/publish/batch-series`,
      jsonInit("POST", payload)
    ),
  patchPublishJob: (
    jid: string,
    patch: Partial<
      Pick<
        PublishJob,
        "title" | "description" | "tags" | "cover_path" | "mode" | "scheduled_at" | "collection_name" | "auto_submit"
      >
    >
  ) =>
    req<{ job: PublishJob }>(`/api/studio/publish/jobs/${jid}`, jsonInit("PATCH", patch)),
  deletePublishJob: (jid: string) =>
    req<{ ok: boolean }>(`/api/studio/publish/jobs/${jid}`, { method: "DELETE" }),
  dispatchPublishJob: (jid: string, force = false) =>
    req<{ job: PublishJob }>(`/api/studio/publish/jobs/${jid}/dispatch`, jsonInit("POST", { force })),
  dispatchBatchPublish: (eid: string, payload?: { job_ids?: string[]; force?: boolean }) =>
    req<{ dispatched: PublishJob[]; errors: Array<{ job_id: string; platform: string; detail: string }> }>(
      `/api/studio/episodes/${eid}/publish/dispatch-batch`,
      jsonInit("POST", payload || {})
    ),
  syncPublishJob: (jid: string) =>
    req<{ job: PublishJob; sync_error?: string }>(`/api/studio/publish/jobs/${jid}/sync`),
  confirmPublishJob: (jid: string) =>
    req<{ job: PublishJob }>(`/api/studio/publish/jobs/${jid}/confirm`, { method: "POST" }),

  listUsers: () => req<{ users: StudioUser[] }>("/api/studio/users"),
  createUser: (payload: { username: string; password: string; display_name?: string; role?: string; tenant_id?: string }) =>
    req<{ user: StudioUser }>("/api/studio/users", jsonInit("POST", payload)),
  patchUser: (uid: string, patch: { display_name?: string; role?: string; tenant_id?: string; active?: boolean; password?: string }) =>
    req<{ user: StudioUser }>(`/api/studio/users/${uid}`, jsonInit("PATCH", patch)),
  deleteUser: (uid: string) =>
    req<{ ok: boolean }>(`/api/studio/users/${uid}`, { method: "DELETE" }),

  listGpuNodes: () => req<{ nodes: GpuClusterNode[]; monitor?: GpuPoolMonitorStatus | null }>("/api/studio/gpu-nodes"),
  createGpuNode: (payload: {
    name: string;
    comfy_url: string;
    control_url?: string;
    control_token?: string;
    ssh_host?: string;
    ssh_port?: number;
    ssh_user?: string;
    capabilities?: string[];
    priority?: number;
    enabled?: boolean;
  }) => req<{ node: GpuClusterNode }>("/api/studio/gpu-nodes", jsonInit("POST", payload)),
  patchGpuNode: (nid: string, patch: Partial<GpuClusterNode> & { control_token?: string }) =>
    req<{ node: GpuClusterNode }>(`/api/studio/gpu-nodes/${nid}`, jsonInit("PATCH", patch)),
  deleteGpuNode: (nid: string) =>
    req<{ ok: boolean }>(`/api/studio/gpu-nodes/${nid}`, { method: "DELETE" }),
  probeGpuNodes: () =>
    req<{ nodes: GpuClusterNode[]; online_count: number; total_count: number }>("/api/studio/gpu-nodes/probe", {
      method: "POST",
    }),

  probeCdn: () =>
    req<{ ok: boolean; detail: string; endpoint: string; bucket: string; prefix: string }>("/api/studio/cdn/probe", {
      method: "POST",
    }),
  syncEpisodeCdn: (eid: string) =>
    req<{ ok: boolean; manifest: CdnManifest }>(`/api/studio/episodes/${eid}/cdn-sync`, { method: "POST" }),
  getEpisodeCdnStatus: (eid: string) =>
    req<{ hls_ready: boolean; hls_url: string; cdn_synced: boolean; manifest: CdnManifest | null }>(
      `/api/studio/episodes/${eid}/cdn-status`
    ),

  getCharacterLora: (cid: string) =>
    req<CharacterLoraInfo>(`/api/studio/characters/${cid}/lora`),
  uploadCharacterLoraPhoto: (cid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ character: Character; path: string; url: string; dataset_photos: string[] }>(
      `/api/studio/characters/${cid}/lora/photos`,
      { method: "POST", body: form }
    );
  },
  removeCharacterLoraPhoto: (cid: string, path: string) =>
    req<{ character: Character; dataset_photos: string[] }>(
      `/api/studio/characters/${cid}/lora/photos?path=${encodeURIComponent(path)}`,
      { method: "DELETE" }
    ),
  trainCharacterLora: (
    cid: string,
    payload: {
      base_model?: string;
      trigger_word?: string;
      rank?: number;
      epochs?: number;
      learning_rate?: number;
      resolution?: number;
      dispatch_remote?: boolean;
    }
  ) =>
    req<{
      ok: boolean;
      dispatched_remote: boolean;
      job: LoraJob;
      character: Character;
      bundle_url: string;
      command_script: string;
    }>(`/api/studio/characters/${cid}/lora/train`, jsonInit("POST", payload)),
  uploadCharacterLoraWeight: (cid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ ok: boolean; character: Character; lora_path: string; meta: { tensors: number; bytes: number } }>(
      `/api/studio/characters/${cid}/lora/upload`,
      { method: "POST", body: form }
    );
  },

  uploadShotDrivingVideo: (sid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{ ok: boolean; shot: Shot; driving_video_path: string; url: string; duration: number }>(
      `/api/studio/shots/${sid}/driving-video`,
      { method: "POST", body: form }
    );
  },
  runShotPerformanceDrive: (
    sid: string,
    payload: {
      driving_multiplier?: number;
      eye_retargeting?: boolean;
      lip_retargeting?: boolean;
      relative_motion?: boolean;
      stitching?: boolean;
      use_vace_refine?: boolean;
      refine_prompt?: string;
      denoise?: number;
    }
  ) =>
    req<{ ok: boolean; shot: Shot; source: string; path: string; url: string }>(
      `/api/studio/shots/${sid}/performance-drive`,
      jsonInit("POST", payload)
    ),
  runShotInpaint: (
    sid: string,
    payload: {
      mode: "auto" | "wan_vace" | "delogo_clean";
      boxes: Array<{ x: number; y: number; w: number; h: number }>;
      strokes?: Array<{ points: Array<[number, number]>; radius: number }>;
      feather?: number;
      prompt?: string;
      denoise?: number;
      strength?: number;
    }
  ) =>
    req<{ ok: boolean; shot: Shot; source: string; path: string; mask_path: string; url: string }>(
      `/api/studio/shots/${sid}/inpaint`,
      jsonInit("POST", payload)
    ),

  createNextEpisode: (
    pid: string,
    payload?: { title?: string; story_hint?: string; inherit_bgm?: boolean }
  ) =>
    req<{
      episode: Episode;
      episode_num: number;
      inherited_from: string;
      inherited_cast: Array<{
        id: string;
        name: string;
        portrait_path: string;
        voice_anchor: string;
        lora_trigger: string;
        lora_path: string;
      }>;
      cast_count: number;
      voice_anchor_count: number;
    }>(`/api/studio/projects/${pid}/next-episode`, jsonInit("POST", payload || {})),

  listProjectCompilations: (pid: string) =>
    req<{
      project: Project;
      episodes: Array<{
        id: string;
        slug: string;
        title: string;
        story_confirmed: boolean;
        has_video: boolean;
        size_mb: number;
        duration: number;
        video_url: string;
      }>;
      compilations: Array<{
        id: string;
        title: string;
        badge: string;
        aspect: string;
        episode_ids: string[];
        episode_titles: string[];
        episode_count: number;
        duration: number;
        size_bytes: number;
        size_mb: number;
        video_url: string;
        poster_url: string;
        created_at: number;
      }>;
    }>(`/api/studio/projects/${pid}/compilations`),

  compileProjectSeries: (
    pid: string,
    payload: {
      episode_ids?: string[];
      title?: string;
      subtitle_badge?: string;
      transition_sec?: number;
      poster_episode_id?: string;
    }
  ) =>
    req<{
      compilation: {
        id: string;
        title: string;
        badge: string;
        aspect: string;
        episode_ids: string[];
        episode_titles: string[];
        episode_count: number;
        duration: number;
        size_bytes: number;
        size_mb: number;
        video_url: string;
        poster_url: string;
        created_at: number;
      };
    }>(`/api/studio/projects/${pid}/compile`, jsonInit("POST", payload)),

  confirmAndUpscaleEpisode: (
    eid: string,
    payload?: { force?: boolean; auto_install_model?: boolean; preview_version?: string }
  ) =>
    req<{
      episode: Episode;
      installed_models?: { ok?: boolean; warning?: string } | null;
      started: boolean;
      batch?: EpisodeBatchStatus;
    }>(`/api/studio/episodes/${eid}/confirm-and-upscale`, jsonInit("POST", payload || {})),

  getStoryboardAudit: (eid: string) =>
    req<{
      episode_id: string;
      audit: {
        passed: boolean;
        score: number;
        issues: string[];
        metrics: {
          shot_count: number;
          distinct_scales: string[];
          distinct_angles: string[];
          max_consecutive_same: number;
          duration_spread_sec: number;
          to_camera_ratio: number;
        };
      };
      cross_episode: {
        passed: boolean;
        issues: string[];
        prev_episode_id?: string;
        prev_episode_title?: string;
      };
    }>(`/api/studio/episodes/${eid}/storyboard-audit`),

  diversifyStoryboard: (eid: string) =>
    req<{
      episode_id: string;
      changed_shots: number;
      before: { score: number; issues: string[] };
      after: { score: number; issues: string[] };
      shots: Shot[];
    }>(`/api/studio/episodes/${eid}/diversify-storyboard`, { method: "POST" }),

  listProjectProps: (pid: string) =>
    req<{
      props: Array<{
        id: string;
        project_id: string;
        name: string;
        category: "weapon" | "gear" | "vehicle" | "artifact";
        description: string;
        reference_path: string;
        reference_url: string;
        created_at: number;
        updated_at: number;
      }>;
    }>(`/api/studio/projects/${pid}/props`),

  createProjectProp: (
    pid: string,
    payload: { name: string; category?: string; description?: string; reference_path?: string }
  ) =>
    req<{
      prop: {
        id: string;
        project_id: string;
        name: string;
        category: "weapon" | "gear" | "vehicle" | "artifact";
        description: string;
        reference_path: string;
        reference_url: string;
      };
    }>(`/api/studio/projects/${pid}/props`, jsonInit("POST", payload)),

  deleteProjectProp: (prid: string) =>
    req<{ ok: boolean }>(`/api/studio/props/${prid}`, { method: "DELETE" }),

  generatePropRef: (prid: string) =>
    req<{
      prop: {
        id: string;
        name: string;
        category: string;
        description: string;
        reference_path: string;
        reference_url: string;
      };
    }>(`/api/studio/props/${prid}/generate-ref`, { method: "POST" }),

  uploadPropRef: (prid: string, file: File) => {
    const form = new FormData();
    form.append("file", file, file.name);
    return req<{
      prop: {
        id: string;
        name: string;
        category: string;
        description: string;
        reference_path: string;
        reference_url: string;
      };
    }>(`/api/studio/props/${prid}/upload-ref`, { method: "POST", body: form });
  },

  getSeasonPlan: (pid: string) =>
    req<{
      project_id: string;
      plan: {
        title: string;
        worldview: string;
        episodes: Array<{
          ep_num: number;
          title: string;
          location: string;
          wardrobe: string;
          props: string;
          conflict: string;
          cliffhanger: string;
        }>;
      };
    }>(`/api/studio/projects/${pid}/season-plan`),

  saveSeasonPlan: (
    pid: string,
    payload: {
      title?: string;
      worldview?: string;
      episodes: Array<{
        ep_num: number;
        title: string;
        location: string;
        wardrobe: string;
        props: string;
        conflict: string;
        cliffhanger: string;
      }>;
    }
  ) => req<{ project_id: string; plan: unknown }>(`/api/studio/projects/${pid}/season-plan`, jsonInit("PUT", payload)),

  getScriptReview: (eid: string) =>
    req<ScriptReviewState>(`/api/studio/episodes/${eid}/script-review`),

  runScriptAudit: (eid: string, useLlm = true) =>
    req<ScriptReviewState & { review: ScriptReviewReport }>(
      `/api/studio/episodes/${eid}/script-review/audit`,
      jsonInit("POST", { use_llm: useLlm })
    ),

  decideScriptReview: (
    eid: string,
    payload: { status: "draft" | "reviewing" | "changes_requested" | "approved"; reviewer?: string; note?: string }
  ) =>
    req<ScriptReviewState & { episode: Episode }>(
      `/api/studio/episodes/${eid}/script-review/decision`,
      jsonInit("POST", payload)
    ),

  addScriptAnnotation: (
    eid: string,
    payload: { comment: string; shot_id?: string; shot_idx?: number | null; severity?: "error" | "warn" | "info"; author?: string }
  ) =>
    req<{ annotation: ScriptAnnotation; state: ScriptReviewState }>(
      `/api/studio/episodes/${eid}/script-review/annotations`,
      jsonInit("POST", payload)
    ),

  updateScriptAnnotation: (aid: string, payload: { status?: "open" | "resolved"; comment?: string }) =>
    req<{ annotation: ScriptAnnotation }>(
      `/api/studio/script-annotations/${aid}`,
      jsonInit("PATCH", payload)
    ),

  deleteScriptAnnotation: (aid: string) =>
    req<{ ok: boolean }>(`/api/studio/script-annotations/${aid}`, { method: "DELETE" }),

  reviseScript: (
    eid: string,
    payload: { instruction?: string; use_llm?: boolean; dry_run?: boolean; resolve_annotations?: boolean; preview_token?: string }
  ) =>
    req<{
      dry_run: boolean;
      preview_token?: string;
      story_text?: string;
      method: string;
      summary: string;
      diff: ScriptReviewDiff;
      state?: ScriptReviewState;
    }>(`/api/studio/episodes/${eid}/script-review/revise`, jsonInit("POST", payload)),

  rollbackScript: (eid: string, revId: string) =>
    req<{ ok: boolean; rolled_back_to: string; state: ScriptReviewState }>(
      `/api/studio/episodes/${eid}/script-review/rollback/${revId}`,
      { method: "POST" }
    ),

  generateAnimatic: (eid: string, payload?: { synth_tts?: boolean; with_bgm?: boolean }) =>
    req<{ animatic: ScriptAnimaticInfo; state: ScriptReviewState }>(
      `/api/studio/episodes/${eid}/script-review/animatic`,
      jsonInit("POST", payload || { synth_tts: true, with_bgm: true })
    ),

  getSettingsPresets: () =>
    req<{ presets: SettingsPresetItem[] }>("/api/studio/settings/presets"),

  applySettingsPreset: (presetId: string) =>
    req<{ preset: SettingsPresetItem; settings: StudioSettings }>(
      "/api/studio/settings/presets/apply",
      jsonInit("POST", { preset_id: presetId })
    ),

  previewEpisodeRoutes: (eid: string, opts?: { policy?: string; hybrid_enabled?: boolean }) => {
    const q = new URLSearchParams();
    if (opts?.policy) q.set("policy", opts.policy);
    if (opts?.hybrid_enabled !== undefined) q.set("hybrid_enabled", String(opts.hybrid_enabled));
    const qs = q.toString();
    return req<EpisodeRoutePreview>(`/api/studio/episodes/${eid}/route-preview${qs ? `?${qs}` : ""}`);
  },

  getEpisodeProductionMetrics: (eid: string) =>
    req<EpisodeProductionMetrics>(`/api/studio/episodes/${eid}/production-metrics`),

  getRetentionFeedback: (pid: string, days = 30) =>
    req<RetentionFeedbackReport>(`/api/studio/projects/${pid}/retention-feedback?days=${days}`),

  exportEpisodeSpec: (eid: string) =>
    req<{ spec: Record<string, unknown>; yaml: string }>(`/api/studio/episodes/${eid}/export-spec`),

  importProjectSpec: (
    pid: string,
    payload: { yaml_text?: string; spec?: Record<string, unknown>; episode_id?: string; create_missing_assets?: boolean }
  ) =>
    req<{ episode: Episode; shots: Shot[]; created_characters: number; created_scenes: number; schema_version: string }>(
      `/api/studio/projects/${pid}/import-spec`,
      jsonInit("POST", payload)
    ),

  getOverseasLanguages: () =>
    req<{ languages: OverseasDubLanguage[] }>("/api/studio/publish/overseas/languages"),

  generateOverseasDub: (
    eid: string,
    payload: {
      target_lang: string;
      srt_text?: string;
      use_llm?: boolean;
      render_video?: boolean;
      enable_lip_sync?: boolean;
      per_shot_lip_sync?: boolean;
      burn_subtitles?: boolean;
    }
  ) =>
    req<OverseasDubResult>(`/api/studio/episodes/${eid}/overseas-dub`, jsonInit("POST", payload)),

  listExternalMetrics: (pid: string, days = 90) =>
    req<{
      project_id: string;
      items: ExternalPlatformMetric[];
      agent_last_sync?: { agent_id?: string; synced_at?: number; saved_count?: number } | null;
    }>(
      `/api/studio/projects/${pid}/external-metrics?days=${days}`
    ),

  addExternalMetric: (
    pid: string,
    payload: {
      platform: string;
      version?: string;
      window?: string;
      views: number;
      hook_3s_rate?: number;
      retention_30s_rate?: number;
      completion_rate?: number;
      avg_watch_sec?: number;
      likes?: number;
      shares?: number;
      comments?: number;
      episode_id?: string;
      note?: string;
    }
  ) =>
    req<{ project_id: string; saved_count: number; items: ExternalPlatformMetric[]; feedback: RetentionFeedbackReport }>(
      `/api/studio/projects/${pid}/external-metrics`,
      jsonInit("POST", payload)
    ),

  rerollQcFailedShots: (
    eid: string,
    opts?: { auto_heal?: boolean; min_qc_score?: number; max_attempts?: number }
  ) =>
    req<{ episode_id: string; failed_count: number; shot_ids: string[]; shot_orders: number[]; batch: EpisodeBatchStatus | null }>(
      `/api/studio/episodes/${eid}/reroll-qc-failed`,
      opts ? jsonInit("POST", opts) : { method: "POST" }
    ),

  upgradeDraftToHero: (
    eid: string,
    opts?: { apply_spatial_guardrail?: boolean; only_draft_or_hero_tier?: boolean; launch_batch?: boolean; require_story_confirmed?: boolean }
  ) =>
    req<DraftToHeroUpgradeResult>(
      `/api/studio/episodes/${eid}/upgrade-draft-to-hero`,
      jsonInit("POST", opts || {})
    ),

  cancelEpisodeBatch: (eid: string) =>
    req<{ ok: boolean; canceled: boolean; batch: EpisodeBatchStatus | null }>(
      `/api/studio/episodes/${eid}/batch-cancel`,
      { method: "POST" }
    ),
};
