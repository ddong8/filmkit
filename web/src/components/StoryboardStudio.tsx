import { lazy, Suspense, useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Columns2,
  Copy,
  Download,
  ExternalLink,
  Film,
  Image as ImageIcon,
  Layers,
  Link2,
  Mic,
  Music,
  Pencil,
  Play,
  Plus,
  Scissors,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Type,
  Upload,
  Volume2,
  Wand2,
  X,
  Zap,
} from "lucide-react";
import { UnauthorizedError, type TaskItem } from "../api/client";
import {
  candidateUrl,
  studioApi,
  type BgmItem,
  type Character,
  type Episode,
  type EpisodeBatchStatus,
  type EpisodeDetail,
  type Project,
  type ProjectBatchStatus,
  type SceneAsset,
  type Shot,
} from "../api/studio";
import { AdaptiveVideo } from "./studio/AdaptiveVideo";
import {
  AUDIO_BRIDGE_OPTIONS,
  CAMERA_ANGLE_OPTIONS,
  EMOTION_OPTIONS,
  EYELINE_OPTIONS,
  MOTION_OPTIONS,
  SHOT_SCALE_OPTIONS,
  SPEAKER_SIDE_OPTIONS,
  TRANSITION_OPTIONS,
  VOICE_SPACE_OPTIONS,
  parseQcBadge,
  qcBadgeTone,
} from "./studio/studioConstants";

const EpisodeQcPanel = lazy(() => import("./studio/EpisodeQcPanel").then(m => ({ default: m.EpisodeQcPanel })));
const CandidateCompareModal = lazy(() => import("./studio/CandidateCompareModal").then(m => ({ default: m.CandidateCompareModal })));
const ContinuityBiblePanel = lazy(() => import("./studio/ContinuityBiblePanel").then(m => ({ default: m.ContinuityBiblePanel })));
const ScriptReviewPanel = lazy(() => import("./studio/ScriptReviewPanel").then(m => ({ default: m.ScriptReviewPanel })));
const MultiTrackTimeline = lazy(() => import("./studio/MultiTrackTimeline").then(m => ({ default: m.MultiTrackTimeline })));
const SeriesCompileModal = lazy(() => import("./studio/SeriesCompileModal").then(m => ({ default: m.SeriesCompileModal })));
const PropBibleModal = lazy(() => import("./studio/PropBibleModal").then(m => ({ default: m.PropBibleModal })));
const WritersRoomPanel = lazy(() => import("./studio/WritersRoomPanel").then(m => ({ default: m.WritersRoomPanel })));
const StudioRouteAndSpecModal = lazy(() => import("./studio/StudioRouteAndSpecModal").then(m => ({ default: m.StudioRouteAndSpecModal })));

interface Props {
  project: Project;
  episodes: Episode[];
  activeEpisodeId: string | null;
  detail: EpisodeDetail | null;
  videoI2vEngine?: "auto" | "comfy_h3" | "comfy_ltx25" | "comfy_wan22" | "gemini_omni" | "openai_compat";
  isVolcArkVideo?: boolean;
  onSelectEpisode: (eid: string) => void;
  onRefreshAll: () => Promise<void>;
  onRendered: (task: TaskItem) => void;
  onUnauthorized: () => void;
}

export function StoryboardStudio({
  project,
  episodes,
  activeEpisodeId,
  detail,
  videoI2vEngine = "comfy_h3",
  isVolcArkVideo = false,
  onSelectEpisode,
  onRefreshAll,
  onRendered,
  onUnauthorized,
}: Props) {
  const [showAiBox, setShowAiBox] = useState(() => (detail?.shots?.length ?? 0) === 0);
  const [showPackaging, setShowPackaging] = useState(false);
  const [showContinuityDrawer, setShowContinuityDrawer] = useState(false);
  const [showWritersArchive, setShowWritersArchive] = useState(false);
  const [showRouteSpecModal, setShowRouteSpecModal] = useState(false);
  const [storyText, setStoryText] = useState("");
  const [shotCount, setShotCount] = useState(6);
  const [aiBusy, setAiBusy] = useState(false);
  const [renderBusy, setRenderBusy] = useState(false);
  const [busyShotId, setBusyShotId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [creatingEp, setCreatingEp] = useState(false);
  const [newEpTitle, setNewEpTitle] = useState("");
  const [renamingEp, setRenamingEp] = useState(false);
  const [renameEpTitle, setRenameEpTitle] = useState("");
  const [confirmDeleteEp, setConfirmDeleteEp] = useState(false);
  const [styleDraft, setStyleDraft] = useState(project.style || "");
  const [bgmList, setBgmList] = useState<BgmItem[]>([]);
  const [bgmUploading, setBgmUploading] = useState(false);
  const [showAiBgm, setShowAiBgm] = useState(false);
  const [aiBgmPrompt, setAiBgmPrompt] = useState("");
  const [aiBgmName, setAiBgmName] = useState("episode_bgm");
  const [aiBgmBusy, setAiBgmBusy] = useState(false);
  const [serverBatch, setServerBatch] = useState<EpisodeBatchStatus | null>(null);
  const [projectBatch, setProjectBatch] = useState<ProjectBatchStatus | null>(null);
  const [bannerDraft, setBannerDraft] = useState(detail?.episode?.title_banner || "");
  const [showEpisodeVideo, setShowEpisodeVideo] = useState(false);
  const [episodeVideoSrc, setEpisodeVideoSrc] = useState<string>("");
  const [expandedAdvShots, setExpandedAdvShots] = useState<Record<string, boolean>>({});
  const [compareShot, setCompareShot] = useState<Shot | null>(null);
  const [fastRepackBusy, setFastRepackBusy] = useState(false);
  const [showTimeline, setShowTimeline] = useState(false);
  const [trimDraft, setTrimDraft] = useState<Record<string, { start: number; end: number }>>({});
  const [nextEpBusy, setNextEpBusy] = useState(false);
  const [confirmUpBusy, setConfirmUpBusy] = useState(false);
  const [showCompileModal, setShowCompileModal] = useState(false);
  const [showPropModal, setShowPropModal] = useState(false);
  const [diversifyBusy, setDiversifyBusy] = useState(false);
  const [cinemaAudit, setCinemaAudit] = useState<{
    score: number;
    passed: boolean;
    issues: string[];
    crossIssues: string[];
  } | null>(null);

  const episode = detail?.episode || null;
  const shots = detail?.shots || [];
  const characters: Character[] = detail?.characters || [];
  const scenes: SceneAsset[] = detail?.scenes || [];
  const hasEpisodeVideo = Boolean(detail?.has_video);
  const unavailable = shots.filter((s) => s.active_candidate?.revision === "missing");
  const readyCount = shots.filter((s) => s.shot_type === "comfy" || Boolean(s.active_candidate)).length - unavailable.length;
  const clipCount = shots.filter((s) => s.active_candidate && s.active_candidate.id === s.active_candidate_id
    && ["clip", "video"].includes(s.active_candidate.kind) && s.active_candidate.revision !== "missing").length;
  const allClipsReady = shots.length > 0 && clipCount === shots.length;
  const missingShots = shots.filter((s) => s.shot_type !== "comfy" && !s.active_candidate);
  const qcFailedShots = shots.filter((s) => {
    const b = parseQcBadge(s.active_candidate?.source);
    return Boolean(b && b.failed);
  });
  const totalDur = shots.reduce((acc, s) => acc + (Number(s.duration) || 0), 0);

  useEffect(() => {
    setBannerDraft(detail?.episode?.title_banner || "");
    setRenameEpTitle(detail?.episode?.title || "");
    setStoryText(detail?.episode?.story_text ?? "");
    setRenamingEp(false);
    setConfirmDeleteEp(false);
    if (detail) {
      setShowAiBox((detail.shots?.length ?? 0) === 0);
    }
  }, [detail?.episode?.id, detail?.episode?.title_banner, detail?.episode?.title, detail?.episode?.story_text]);

  useEffect(() => {
    setStyleDraft(project.style || "");
  }, [project.id, project.style]);

  useEffect(() => {
    if (!episode?.id || shots.length < 2) {
      setCinemaAudit(null);
      return;
    }
    let alive = true;
    studioApi
      .getStoryboardAudit(episode.id)
      .then((res) => {
        if (!alive) return;
        setCinemaAudit({
          score: res.audit?.score ?? 100,
          passed: Boolean(res.audit?.passed),
          issues: res.audit?.issues || [],
          crossIssues: res.cross_episode?.issues || [],
        });
      })
      .catch(() => {
        if (alive) setCinemaAudit(null);
      });
    return () => {
      alive = false;
    };
  }, [episode?.id, shots.length, totalDur]);

  useEffect(() => {
    if (!episode?.id) return;
    studioApi
      .getBatchStatus(episode.id)
      .then((res) => {
        if (res.batch && (res.batch.running || res.batch.interrupted || (res.batch.errors && res.batch.errors.length > 0))) {
          setServerBatch(res.batch);
        }
      })
      .catch(() => {});
  }, [episode?.id]);

  useEffect(() => {
    if (!project.id) return;
    studioApi
      .getProjectBatchAnimateStatus(project.id)
      .then((res) => {
        if (res.batch && (res.batch.running || res.batch.interrupted || (res.batch.errors && res.batch.errors.length > 0))) {
          setProjectBatch(res.batch);
        }
      })
      .catch(() => {});
  }, [project.id]);

  const episodeVideoRev = `${detail?.preview_version || ""}:${episode?.updated_at ?? ""}:${episode?.last_task_id || ""}`;

  useEffect(() => {
    if (!episode?.id || !hasEpisodeVideo) {
      setEpisodeVideoSrc("");
      return;
    }
    let cancelled = false;
    const revParam = encodeURIComponent(episodeVideoRev);
    studioApi
      .checkEpisodeStreamVideo(episode.id)
      .then((chk) => {
        if (cancelled) return;
        const ts = Date.now();
        setEpisodeVideoSrc(
          chk.ready
            ? `/api/studio/episodes/${episode.id}/stream-video?v=${revParam}&t=${ts}`
            : `/api/studio/episodes/${episode.id}/video?v=${revParam}&t=${ts}`
        );
      })
      .catch(() => {
        if (!cancelled) {
          setEpisodeVideoSrc(`/api/studio/episodes/${episode.id}/video?v=${revParam}&t=${Date.now()}`);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [episode?.id, hasEpisodeVideo, episodeVideoRev]);

  useEffect(() => {
    if (!episode?.id || !serverBatch?.running) return;
    let cancelled = false;
    let inflight = false;
    let consecutiveErrors = 0;
    const epId = episode.id;
    const timer = setInterval(async () => {
      if (cancelled || inflight || document.hidden) return;
      inflight = true;
      try {
        const res = await studioApi.getBatchStatus(epId);
        if (cancelled) return;
        consecutiveErrors = 0;
        setServerBatch(res.batch);
        if (!res.batch.running) {
          await onRefreshAll();
          if (cancelled) return;
          const modeName =
            res.batch.mode === "upscale"
              ? "1080P 批量超分"
              : res.batch.mode === "generate"
              ? "后台批量补图"
              : "批量转动态";
          setNotice({
            text: `${modeName}结束：成功 ${res.batch.succeeded}/${res.batch.total}${
              res.batch.failed ? `，失败 ${res.batch.failed}` : ""
            }`,
            ok: res.batch.failed === 0,
          });
        }
      } catch {
        consecutiveErrors += 1;
        if (consecutiveErrors >= 5 && !cancelled) {
          clearInterval(timer);
          setServerBatch((prev) => (prev ? { ...prev, running: false, interrupted: true } : prev));
          setNotice({ text: "批量进度轮询连续多次网络异常，已暂停轮询，可刷新或重新查看状态", ok: false });
        }
      } finally {
        inflight = false;
      }
    }, 2500);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [episode?.id, serverBatch?.running, onRefreshAll]);

  useEffect(() => {
    if (!project.id || !projectBatch?.running) return;
    let cancelled = false;
    let inflight = false;
    let consecutiveErrors = 0;
    const pid = project.id;
    const timer = setInterval(async () => {
      if (cancelled || inflight || document.hidden) return;
      inflight = true;
      try {
        const res = await studioApi.getProjectBatchAnimateStatus(pid);
        if (cancelled) return;
        consecutiveErrors = 0;
        setProjectBatch(res.batch);
        if (!res.batch.running) {
          await onRefreshAll();
          if (cancelled) return;
          setNotice({
            text: `全项目多集连跑结束：完成 ${res.batch.done_episodes}/${res.batch.total_episodes} 集，成功 ${res.batch.succeeded}/${res.batch.total_shots} 镜${
              res.batch.failed ? `，失败 ${res.batch.failed}` : ""
            }`,
            ok: res.batch.failed === 0,
          });
        }
      } catch {
        consecutiveErrors += 1;
        if (consecutiveErrors >= 5 && !cancelled) {
          clearInterval(timer);
          setProjectBatch((prev) => (prev ? { ...prev, running: false, interrupted: true } : prev));
          setNotice({ text: "跨集连跑进度轮询连续异常，已暂停轮询，请检查网络后刷新", ok: false });
        }
      } finally {
        inflight = false;
      }
    }, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [project.id, projectBatch?.running, onRefreshAll]);

  useEffect(() => {
    studioApi
      .listBgm()
      .then((res) => setBgmList(res.items))
      .catch(() => {});
  }, []);

  async function handleUploadBgm(file?: File) {
    if (!file || !episode) return;
    setBgmUploading(true);
    setNotice(null);
    try {
      const res = await studioApi.uploadBgm(file);
      const listRes = await studioApi.listBgm();
      setBgmList(listRes.items);
      await studioApi.patchEpisode(episode.id, { bgm_path: res.item.path });
      await onRefreshAll();
      setNotice({ text: `BGM「${res.item.name}」已上传并应用到本集`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "BGM 上传失败", ok: false });
    } finally {
      setBgmUploading(false);
    }
  }

  async function handleGenerateAiBgm() {
    if (!episode || !aiBgmPrompt.trim()) return;
    setAiBgmBusy(true);
    setNotice(null);
    try {
      const res = await studioApi.generateBgm(aiBgmPrompt.trim(), aiBgmName.trim() || `${episode.slug}_bgm`);
      const listRes = await studioApi.listBgm();
      setBgmList(listRes.items);
      await studioApi.patchEpisode(episode.id, { bgm_path: res.item.path });
      setShowAiBgm(false);
      await onRefreshAll();
      setNotice({ text: `AI 配乐「${res.item.name}」已生成并应用到本集`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "AI 配乐生成失败", ok: false });
    } finally {
      setAiBgmBusy(false);
    }
  }

  async function handleAutoComposeBgm() {
    if (!episode) return;
    setAiBgmBusy(true);
    setNotice(null);
    try {
      const res = await studioApi.autoGenerateBgm(episode.id);
      const listRes = await studioApi.listBgm();
      setBgmList(listRes.items);
      setShowAiBgm(false);
      await onRefreshAll();
      setNotice({
        text: `已按本集剧情与情绪弧线自动谱曲「${res.item.name}」(${res.item.model || res.item.mood || "score"})`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "一键智能配乐失败", ok: false });
    } finally {
      setAiBgmBusy(false);
    }
  }

  async function handleBatchGenerateMissing() {
    if (!episode) return;
    if (missingShots.length === 0) {
      setNotice({ text: "所有分镜均已装配素材，无需批量补图", ok: true });
      return;
    }
    setNotice(null);
    try {
      const res = await studioApi.batchGenerate(episode.id, { force: false, max_workers: 3 });
      setServerBatch(res.batch);
      setNotice({
        text: `已启动后台并发补图（共 ${res.batch.total} 镜），切屏或锁屏不中断…`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "启动后台补图失败", ok: false });
    }
  }

  async function handleRenameEpisode() {
    if (!episode || !renameEpTitle.trim()) return;
    try {
      await studioApi.patchEpisode(episode.id, { title: renameEpTitle.trim() });
      setRenamingEp(false);
      await onRefreshAll();
      setNotice({ text: "剧集名称已更新", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "重命名失败", ok: false });
    }
  }

  async function handleDeleteEpisode() {
    if (!episode) return;
    try {
      await studioApi.deleteEpisode(episode.id);
      setConfirmDeleteEp(false);
      setRenamingEp(false);
      await onRefreshAll();
      setNotice({ text: "已删除该剧集", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "删除剧集失败", ok: false });
    }
  }

  async function handleProjectBatchAnimate() {
    setNotice(null);
    try {
      const res = await studioApi.batchAnimateProject(project.id, { force: false, chain_frames: true });
      setProjectBatch(res.batch);
      setNotice({
        text: res.batch.total_shots
          ? `已启动全项目多集热复用连跑：${res.batch.total_episodes} 集 · ${res.batch.total_shots} 镜（${res.batch.workers} 路并行）`
          : "当前项目所有剧集分镜均已是动态视频，无需重跑",
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "启动全项目多集连跑失败", ok: false });
    }
  }

  async function handleUploadLastFrame(sid: string, file?: File) {
    if (!file) return;
    setBusyShotId(`lf-${sid}`);
    setNotice(null);
    try {
      await studioApi.uploadShotLastFrame(sid, file);
      await onRefreshAll();
      setNotice({ text: "尾帧锚定图已上传，图生视频将启用首尾双帧锁", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传尾帧失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleUsePrevLastFrame(sid: string) {
    setBusyShotId(`link-${sid}`);
    setNotice(null);
    try {
      await studioApi.usePrevLastFrame(sid);
      await onRefreshAll();
      setNotice({ text: "已提取上一镜尾帧作为本镜首帧候选", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "提取上一镜尾帧失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleLipsyncShot(sid: string) {
    setBusyShotId(`lip-${sid}`);
    setNotice(null);
    try {
      const res = await studioApi.lipsyncShot(sid);
      await onRefreshAll();
      setNotice({ text: `单镜对口型完成 (${res.source})`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "单镜对口型失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleCreateEpisode() {
    const title = newEpTitle.trim() || `第${episodes.length + 1}集`;
    try {
      const res = await studioApi.createEpisode(project.id, {
        title,
        aspect: project.aspect,
        engine: project.default_engine,
      });
      setNewEpTitle("");
      setCreatingEp(false);
      await onRefreshAll();
      onSelectEpisode(res.episode.id);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "创建剧集失败", ok: false });
    }
  }

  async function handleBreakdown() {
    if (!episode) return;
    const text = (storyText || episode.story_text || "").trim();
    if (!text) {
      setNotice({ text: "请输入故事梗概或粘贴小说章节", ok: false });
      return;
    }
    setAiBusy(true);
    setNotice({ text: "正在快速拆解分镜、角色与台词…", ok: true });
    try {
      const res = await studioApi.aiBreakdown(episode.id, text, shotCount);
      setNotice({
        text: `快速拆镜完成 (${res.model})：已生成 ${res.shots.length} 镜并同步 ${res.characters.length} 位角色`,
        ok: true,
      });
      setShowAiBox(false);
      await onRefreshAll();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "AI 拆镜失败", ok: false });
    } finally {
      setAiBusy(false);
    }
  }

  async function handleWritersRoom() {
    if (!episode) return;
    const text = (storyText || episode.story_text || "").trim();
    if (!text) {
      setNotice({ text: "请输入故事梗概或本集剧情方向", ok: false });
      return;
    }
    setAiBusy(true);
    setNotice({ text: "多智能体编剧室运行中（结构师 -> 语态卡潜台词对白 -> 裁判多轮改稿 -> 导演转译）…", ok: true });
    try {
      const res = await studioApi.runWritersRoom(episode.id, {
        story_text: text,
        shots: shotCount,
        num_scenes: Math.max(3, Math.min(6, Math.round(shotCount / 2))),
        apply_to_episode: true,
        update_ledger: true,
      });
      const wr = res.writers_room;
      setNotice({
        text: `编剧室精写完成（终审 ${wr.overall_score}/100，${wr.rounds.length} 轮，耗时 ${wr.elapsed_sec}s）：已生成 ${res.shots.length} 镜并更新跨集伏笔账本`,
        ok: true,
      });
      setShowAiBox(false);
      await onRefreshAll();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "多智能体编剧室运行失败", ok: false });
    } finally {
      setAiBusy(false);
    }
  }

  async function handlePatchShot(sid: string, patch: Partial<Shot>) {
    try {
      await studioApi.patchShot(sid, patch);
      await onRefreshAll();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    }
  }

  async function handleMove(index: number, delta: -1 | 1) {
    if (!episode) return;
    const next = index + delta;
    if (next < 0 || next >= shots.length) return;
    const ids = shots.map((s) => s.id);
    [ids[index], ids[next]] = [ids[next], ids[index]];
    try {
      await studioApi.reorderShots(episode.id, ids);
      await onRefreshAll();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
    }
  }

  async function handleUpload(sid: string, file?: File) {
    if (!file) return;
    setBusyShotId(sid);
    setNotice(null);
    try {
      await studioApi.uploadShotAsset(sid, file);
      await onRefreshAll();
      setNotice({ text: "素材已上传并加入候选条", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleGenerateShot(sid: string) {
    setBusyShotId(sid);
    setNotice(null);
    try {
      await studioApi.generateShotImages(sid, 1);
      await onRefreshAll();
      setNotice({ text: "已生成新候选画面并自动选中", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "生图失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleTtsPreview(sid: string) {
    setBusyShotId(`tts-${sid}`);
    setNotice(null);
    try {
      await studioApi.ttsPreviewShot(sid);
      await onRefreshAll();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "配音试听失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleAnimateShot(sid: string) {
    setBusyShotId(`i2v-${sid}`);
    setNotice(null);
    try {
      const res = await studioApi.animateShot(sid);
      await onRefreshAll();
      setNotice({ text: `图转动态视频完成 (${res.source})，已切换为动态候选`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "图转动态视频失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleSyncAudioDurations() {
    if (!episode) return;
    setBusyShotId("sync-audio");
    setNotice(null);
    try {
      const res = await studioApi.syncAudioDurations(episode.id);
      await onRefreshAll();
      setNotice({
        text: `以声定画完成：已为 ${res.adjusted.length} 镜合成配音并按人声时长自动校准镜头秒数`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "以声定画对齐失败", ok: false });
    } finally {
      setBusyShotId(null);
    }
  }

  async function handleConfirmStory() {
    if (!episode) return;
    const nextVal = unavailable.length === 0 && (!episode.story_confirmed || (allClipsReady && !episode.media_confirmed));
    setNotice(null);
    try {
      const { episode: updated } = await studioApi.confirmStory(episode.id, nextVal, detail?.preview_version);
      await onRefreshAll();
      if (nextVal && !allClipsReady) {
        setNotice({ text: "剧情已确认。待每一镜选好动态视频后，请复核画面再超分。", ok: true });
        return;
      }
      if (nextVal && !updated.media_confirmed) {
        setNotice({ text: "剧情已确认，部分素材缺失或已变化。请检查分镜并重新复核画面。", ok: false });
        return;
      }
      setNotice({
        text: nextVal
          ? "已标记本集剧情确认无误，已解锁「一键 1080P 超分」与超分渲染"
          : "已撤销剧情确认，本集将重新锁定在剧情版模式（不自动超分）",
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      await onRefreshAll().catch(() => undefined);
      setNotice({ text: err instanceof Error ? err.message : "操作失败", ok: false });
    }
  }

  async function handleRerollQcFailed() {
    if (!episode || qcFailedShots.length === 0) return;
    setNotice(null);
    try {
      const res = await studioApi.rerollQcFailedShots(episode.id);
      if (res.batch) setServerBatch(res.batch);
      setNotice({
        text: `已启动批量定向重拍 ${res.failed_count} 个未过检瑕疵镜（镜号：${res.shot_orders.map((n) => `#${n}`).join("、")}），已合格镜头不受影响`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "启动瑕疵镜重拍失败", ok: false });
    }
  }

  async function handleBatchAnimate() {
    if (!episode) return;
    setNotice(null);
    try {
      await studioApi.batchAnimate(episode.id, { force: false, chain_frames: true });
      const st = await studioApi.getBatchStatus(episode.id);
      setServerBatch(st.batch);
      setNotice({
        text:
          videoI2vEngine === "gemini_omni"
            ? "已启动后台批量转动态（Gemini Omni 多图原照锁脸并发直出，免抢卡）…"
            : isVolcArkVideo
            ? "已启动后台批量转动态（火山方舟 Seedance 并发直出，自动原生音画同出）…"
            : "已启动后台批量转动态（原分辨率原生音画 + 自动声纹锁定 + 场景/尾帧锁）…",
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "启动批量转动态失败", ok: false });
    }
  }

  async function handleBatchUpscale() {
    if (!episode) return;
    setNotice(null);
    try {
      await studioApi.batchUpscale(episode.id, { force: false });
      const st = await studioApi.getBatchStatus(episode.id);
      setServerBatch(st.batch);
      const wTag = st.batch.workers && st.batch.workers > 1 ? `（${st.batch.workers} 路并行）` : "";
      setNotice({ text: `已启动确认剧情后的 1080P 批量超分${wTag}…`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      await onRefreshAll().catch(() => undefined);
      setNotice({ text: err instanceof Error ? err.message : "启动批量超分失败", ok: false });
    }
  }

  async function handleConfirmAndUpscale() {
    if (!episode) return;
    setConfirmUpBusy(true);
    setNotice(null);
    try {
      const res = await studioApi.confirmAndUpscaleEpisode(episode.id, {
        force: false,
        auto_install_model: true,
        preview_version: detail?.preview_version,
      });
      await onRefreshAll();
      const st = await studioApi.getBatchStatus(episode.id);
      setServerBatch(st.batch);
      const wTag = st.batch.workers && st.batch.workers > 1 ? `（${st.batch.workers} 路并行）` : "";
      const instTag = res.installed_models?.ok ? "（已热补装 SeedVR2 7B FP16）" : "";
      setNotice({ text: `已确认剧情并启动 1080P 防油超分${wTag}${instTag}…`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      await onRefreshAll().catch(() => undefined);
      setNotice({ text: err instanceof Error ? err.message : "一键确认并超分失败", ok: false });
    } finally {
      setConfirmUpBusy(false);
    }
  }

  async function handleCreateNextSeriesEpisode() {
    setNextEpBusy(true);
    setNotice(null);
    try {
      const res = await studioApi.createNextEpisode(project.id, { inherit_bgm: true });
      await onRefreshAll();
      onSelectEpisode(res.episode.id);
      setNotice({
        text: `已创建 ${res.episode.title}（${res.episode.slug}），自动继承 ${res.cast_count} 位角色定妆与 ${res.voice_anchor_count} 条声纹锚点`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "一键续拍下一集失败", ok: false });
    } finally {
      setNextEpBusy(false);
    }
  }

  async function handleRender() {
    if (!episode) return;
    setRenderBusy(true);
    setNotice(null);
    try {
      const res = await studioApi.renderEpisode(episode.id);
      setNotice({ text: "已提交合成队列，正在生成成片…", ok: true });
      onRendered(res.task);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      await onRefreshAll().catch(() => undefined);
      setNotice({ text: err instanceof Error ? err.message : "合成提交失败", ok: false });
    } finally {
      setRenderBusy(false);
    }
  }

  async function handleCopyPrompt(sid: string, prompt: string) {
    const full = [project.style, prompt].filter(Boolean).join(", ");
    await navigator.clipboard.writeText(full);
    setCopiedId(sid);
    setTimeout(() => setCopiedId((cur) => (cur === sid ? null : cur)), 1500);
  }

  return (
    <div className="space-y-4">
      {/* 精简 2 行商业制作指挥条（常用操作一屏直达，包装配乐与高级工具按需抽屉展开，零彩虹按钮堆叠） */}
      <div className="min-w-0 space-y-3 rounded-lg border border-[#22222E] bg-[#111117] p-3.5 md:p-4">
        {/* 第 1 行：剧集选择、关键进度指标与唯一主行动入口 */}
        <div className="flex flex-col gap-2.5 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:min-w-[260px] sm:flex-1">
            <div className="flex w-full min-w-0 items-center gap-1.5 sm:w-auto sm:flex-1 sm:max-w-md">
              <select
                value={activeEpisodeId || ""}
                onChange={(e) => onSelectEpisode(e.target.value)}
                aria-label="切换当前剧集"
                className="min-w-0 flex-1 rounded-md border border-[#2B2B38] bg-[#0B0B10] px-3 py-2 text-sm font-medium text-[#F6F4EF] outline-none transition-colors duration-150 focus:border-[#52526A]"
              >
                {episodes.map((ep) => (
                  <option key={ep.id} value={ep.id} className="bg-[#121218]">
                    {ep.title} ({ep.id === episode?.id ? readyCount : ep.ready_count ?? 0}/{ep.shot_count ?? 0} 镜)
                  </option>
                ))}
              </select>

              {episode && (
                <button
                  type="button"
                  onClick={() => {
                    setCreatingEp(false);
                    setConfirmDeleteEp(false);
                    setRenameEpTitle(episode.title);
                    setRenamingEp((v) => !v);
                  }}
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-[#282836] bg-[#161620] text-xs text-[#A8A8B6] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF]"
                  title="重命名或删除当前剧集"
                >
                  <Pencil className="h-3.5 w-3.5 shrink-0" />
                </button>
              )}
            </div>

            <div className="flex w-full items-center gap-1.5 sm:w-auto">
              <button
                type="button"
                onClick={() => {
                  setRenamingEp(false);
                  setCreatingEp((v) => !v);
                }}
                className="inline-flex min-h-9 flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md border border-[#282836] bg-[#161620] px-2.5 py-1.5 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] sm:flex-initial"
              >
                <Plus className="h-3.5 w-3.5 shrink-0" />
                新集
              </button>

              <button
                type="button"
                disabled={nextEpBusy}
                onClick={handleCreateNextSeriesEpisode}
                className="inline-flex min-h-9 flex-1 items-center justify-center gap-1 whitespace-nowrap rounded-md border border-[#282836] bg-[#161620] px-2.5 py-1.5 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-45 sm:flex-initial"
              >
                <Zap className="h-3.5 w-3.5 shrink-0 text-[#D8A85A]" />
                {nextEpBusy ? "续建中…" : "续写下集"}
              </button>
            </div>

            <span className="hidden text-xs text-[#848494] tabular-nums xl:inline">
              素材 {readyCount}/{shots.length} · 时长 {totalDur.toFixed(1)}s · 角色 {characters.length} · 场景 {scenes.length}
            </span>
          </div>

          <div className="flex w-full items-center gap-2 lg:w-auto lg:shrink-0">
            {episode && (
              <button
                type="button"
                onClick={handleConfirmStory}
                disabled={unavailable.length > 0 && !episode.story_confirmed}
                title={unavailable.length > 0 && !episode.story_confirmed ? "存在缺失素材，请先补齐后再确认剧情" : undefined}
                className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md border px-3 py-1.5 text-xs font-medium transition-colors duration-150 disabled:opacity-45 lg:flex-initial ${
                  episode.story_confirmed && episode.media_confirmed
                    ? "border-emerald-700/70 bg-emerald-950/50 text-emerald-300 hover:bg-emerald-900/40"
                    : "border-[#363646] bg-[#181822] text-[#E4E2DC] hover:border-[#D8A85A]"
                }`}
              >
                <Check className="h-3.5 w-3.5 shrink-0" />
                {episode.story_confirmed
                  ? unavailable.length > 0
                    ? "撤销确认（缺素材）"
                    : episode.media_confirmed || !allClipsReady
                      ? "剧情已确认"
                      : "复核新画面"
                  : "确认剧情"}
              </button>
            )}

            <button
              type="button"
              disabled={renderBusy || !episode || shots.length === 0 || unavailable.length > 0}
              onClick={handleRender}
              className="inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-md bg-[#E12D39] px-4 py-1.5 text-xs font-semibold text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B] disabled:opacity-45 lg:flex-initial"
            >
              <Play className="h-3.5 w-3.5 shrink-0 fill-current" />
              {renderBusy ? "提交中…" : `合成成片 (${readyCount}/${shots.length})`}
            </button>
          </div>
        </div>

        {/* 第 2 行：统一单色工作流工具带 + 按需展开抽屉开关 */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#1D1D28] pt-2.5">
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={Boolean(serverBatch?.running) || missingShots.length === 0}
              onClick={handleBatchGenerateMissing}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#262634] bg-[#161620] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-40"
            >
              <Wand2 className="h-3.5 w-3.5 shrink-0 text-[#A8A8B6]" />
              {serverBatch?.running && serverBatch.mode === "generate"
                ? `补图 ${serverBatch.done}/${serverBatch.total}`
                : `批量补图 (${missingShots.length})`}
            </button>

            <button
              type="button"
              disabled={
                Boolean(serverBatch?.running) ||
                !episode ||
                (videoI2vEngine === "gemini_omni" || isVolcArkVideo ? shots.length === 0 : readyCount === 0)
              }
              onClick={handleBatchAnimate}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#262634] bg-[#161620] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-40"
            >
              <Film className="h-3.5 w-3.5 shrink-0 text-[#A8A8B6]" />
              {serverBatch?.running && serverBatch.mode === "animate"
                ? `动效 ${serverBatch.done}/${serverBatch.total}`
                : videoI2vEngine === "gemini_omni"
                ? "批量锁脸转动态"
                : "批量转动态"}
            </button>

            {qcFailedShots.length > 0 && (
              <button
                type="button"
                disabled={Boolean(serverBatch?.running)}
                onClick={handleRerollQcFailed}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-amber-700/80 bg-amber-950/50 px-2.5 py-1 text-xs font-medium text-amber-200 transition-colors duration-150 hover:border-amber-500 hover:text-white disabled:opacity-40"
              >
                <Zap className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                {`重拍瑕疵镜 (${qcFailedShots.length})`}
              </button>
            )}

            {serverBatch?.running && episode && (
              <button
                type="button"
                onClick={() => {
                  studioApi.cancelEpisodeBatch(episode.id).catch(() => {});
                }}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-red-800/80 bg-red-950/40 px-2.5 py-1 text-xs font-medium text-red-200 transition-colors duration-150 hover:border-red-500 hover:text-white"
              >
                取消批量
              </button>
            )}

            <button
              type="button"
              disabled={Boolean(serverBatch?.running) || confirmUpBusy || !episode || !allClipsReady}
              title={allClipsReady ? undefined : "需为每一镜选好动态视频后才能超分"}
              onClick={episode?.media_confirmed ? handleBatchUpscale : handleConfirmAndUpscale}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#262634] bg-[#161620] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-40"
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#D8A85A]" />
              {serverBatch?.running && serverBatch.mode === "upscale"
                ? `超分 ${serverBatch.done}/${serverBatch.total}${serverBatch.workers && serverBatch.workers > 1 ? ` (${serverBatch.workers}路)` : ""}`
                : confirmUpBusy
                ? "热卡准备中…"
                : episode?.media_confirmed
                ? "1080P 超分"
                : "确认并1080P超分"}
            </button>

            <button
              type="button"
              disabled={busyShotId === "sync-audio" || !episode || shots.length === 0}
              onClick={handleSyncAudioDurations}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#262634] bg-[#161620] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-40"
            >
              <Volume2 className="h-3.5 w-3.5 shrink-0 text-[#A8A8B6]" />
              {busyShotId === "sync-audio" ? "对齐配音…" : "以声定画"}
            </button>

            <button
              type="button"
              disabled={!episode || shots.length === 0}
              onClick={() => setShowTimeline((v) => !v)}
              className={`inline-flex min-h-8 items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors duration-150 disabled:opacity-40 ${
                showTimeline
                  ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                  : "border-[#262634] bg-[#161620] text-[#D8D6D0] hover:border-[#48485E] hover:text-[#F6F4EF]"
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" />
              {showTimeline ? "收起时间轴" : "多轨时间轴"}
            </button>

            <button
              type="button"
              disabled={fastRepackBusy || !episode || clipCount === 0 || clipCount < shots.length}
              onClick={async () => {
                if (!episode) return;
                setFastRepackBusy(true);
                setNotice(null);
                try {
                  const res = await studioApi.fastRepackEpisode(episode.id);
                  setEpisodeVideoSrc(res.video_url);
                  setShowEpisodeVideo(true);
                  const extras = [
                    res.clause_aligned_subs ? `词句对齐 ${res.clause_aligned_subs} 条` : "",
                    res.color_matched_segments ? `光色对齐 ${res.color_matched_segments} 镜` : "",
                    res.overlays_applied ? `产品叠加 ${res.overlays_applied} 镜` : "",
                    res.bpm_snapped ? `BPM 踩点 ${res.bpm_snapped} 镜` : "",
                    res.sfx_applied ? `SFX ${res.sfx_applied} 处` : "",
                    res.lcut_applied ? `真 L-Cut ${res.lcut_applied} 处` : "",
                    res.karaoke_subs ? "卡点字幕" : "",
                    res.film_mastering && res.film_mastering !== "none" ? `母带 ${res.film_mastering}` : "",
                  ].filter(Boolean);
                  setNotice({
                    text: `秒级快封完成（${res.elapsed_sec}s，复用 ${res.reused_segments} 镜缓存 / 编码 ${res.encoded_segments} 镜，${res.resolution}${extras.length ? " · " + extras.join(" · ") : ""}）`,
                    ok: true,
                  });
                  await onRefreshAll();
                } catch (err) {
                  if (err instanceof UnauthorizedError) return onUnauthorized();
                  setNotice({ text: err instanceof Error ? err.message : "秒级快封失败", ok: false });
                } finally {
                  setFastRepackBusy(false);
                }
              }}
              className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#262634] bg-[#161620] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-40"
            >
              <Zap className="h-3.5 w-3.5 shrink-0 text-[#A8A8B6]" />
              {fastRepackBusy ? "快封中…" : "秒级快封"}
            </button>
          </div>

          <div className="grid w-full grid-cols-2 gap-1.5 sm:flex sm:w-auto sm:flex-wrap sm:items-center">
            <button
              type="button"
              onClick={() => setShowRouteSpecModal(true)}
              disabled={!episode}
              className="inline-flex min-h-8 items-center justify-center gap-1 rounded-md border border-[#242430] bg-[#14141C] px-2 py-1 text-xs text-[#A8A8B6] transition-colors duration-150 hover:border-[#444458] hover:text-[#F6F4EF] disabled:opacity-40 sm:px-2.5"
            >
              <SlidersHorizontal className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">路由与规格</span>
            </button>

            <button
              type="button"
              onClick={() => setShowPackaging((v) => !v)}
              className={`inline-flex min-h-8 items-center justify-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors duration-150 sm:px-2.5 ${
                showPackaging
                  ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                  : "border-[#242430] bg-[#14141C] text-[#A8A8B6] hover:border-[#444458] hover:text-[#F6F4EF]"
              }`}
            >
              <Music className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">配乐包装</span>
              {showPackaging ? <ChevronUp className="hidden h-3 w-3 sm:inline" /> : <ChevronDown className="hidden h-3 w-3 sm:inline" />}
            </button>

            <button
              type="button"
              onClick={() => setShowContinuityDrawer((v) => !v)}
              className={`inline-flex min-h-8 items-center justify-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors duration-150 sm:px-2.5 ${
                showContinuityDrawer
                  ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                  : "border-[#242430] bg-[#14141C] text-[#A8A8B6] hover:border-[#444458] hover:text-[#F6F4EF]"
              }`}
            >
              <Layers className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">连戏质检</span>
              {showContinuityDrawer ? <ChevronUp className="hidden h-3 w-3 sm:inline" /> : <ChevronDown className="hidden h-3 w-3 sm:inline" />}
            </button>

            <button
              type="button"
              onClick={() => setShowWritersArchive((v) => !v)}
              className={`inline-flex min-h-8 items-center justify-center gap-1 rounded-md border px-2 py-1 text-xs transition-colors duration-150 sm:px-2.5 ${
                showWritersArchive
                  ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                  : "border-[#242430] bg-[#14141C] text-[#A8A8B6] hover:border-[#444458] hover:text-[#F6F4EF]"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">编剧档案</span>
              {showWritersArchive ? <ChevronUp className="hidden h-3 w-3 sm:inline" /> : <ChevronDown className="hidden h-3 w-3 sm:inline" />}
            </button>
          </div>
        </div>

        {creatingEp && (
          <div className="mt-3 flex gap-2 border-t border-[#1E1E2A] pt-3">
            <input
              value={newEpTitle}
              onChange={(e) => setNewEpTitle(e.target.value)}
              placeholder={`第${episodes.length + 1}集：标题`}
              className="min-w-0 flex-1 rounded-md border border-[#2B2B38] bg-[#0B0B10] px-3 py-1.5 text-sm text-[#F6F4EF]"
            />
            <button
              type="button"
              onClick={handleCreateEpisode}
              className="shrink-0 rounded-md bg-[#E12D39] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#C81E2B]"
            >
              创建
            </button>
          </div>
        )}

        {renamingEp && episode && (
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-[#1E1E2A] pt-3">
            <input
              value={renameEpTitle}
              onChange={(e) => setRenameEpTitle(e.target.value)}
              placeholder="修改本集标题"
              className="min-w-0 flex-1 rounded-md border border-[#2B2B38] bg-[#0B0B10] px-3 py-1.5 text-sm text-[#F6F4EF]"
            />
            <button
              type="button"
              onClick={handleRenameEpisode}
              className="min-h-9 shrink-0 rounded-md bg-[#E12D39] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#C81E2B]"
            >
              保存标题
            </button>
            {episodes.length > 1 && !confirmDeleteEp && (
              <button
                type="button"
                onClick={() => setConfirmDeleteEp(true)}
                className="inline-flex min-h-9 shrink-0 items-center gap-1 rounded-md border border-red-800/80 bg-red-950/40 px-3 py-1.5 text-xs text-red-300 hover:bg-red-900/50"
              >
                <Trash2 className="h-3.5 w-3.5 shrink-0" />
                删除本集
              </button>
            )}
            {episodes.length > 1 && confirmDeleteEp && (
              <button
                type="button"
                onClick={handleDeleteEpisode}
                className="inline-flex min-h-9 shrink-0 items-center gap-1 rounded-md bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500"
              >
                确认删除本集
              </button>
            )}
          </div>
        )}

        {/* 按需展开抽屉 A：画幅 / 引擎 / 交付规格 / ASS 字幕 / 片头卡 / BGM 与 BPM */}
        {showPackaging && episode && (
          <div className="grid grid-cols-1 gap-2 border-t border-[#1E1E2A] pt-3 [&>*]:min-w-0 sm:grid-cols-2 lg:grid-cols-6">
            <select
              value={episode.aspect}
              onChange={async (e) => {
                await studioApi.patchEpisode(episode.id, { aspect: e.target.value });
                await onRefreshAll();
              }}
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs text-[#E4E2DC]"
            >
              <option value="vertical">9:16 竖屏</option>
              <option value="landscape">16:9 横屏</option>
              <option value="square">1:1 方屏</option>
            </select>

            <select
              value={episode.engine}
              onChange={async (e) => {
                await studioApi.patchEpisode(episode.id, { engine: e.target.value });
                await onRefreshAll();
              }}
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs text-[#E4E2DC] lg:col-span-2"
            >
              <option value="external">混合直出 (Flow + AI 图)</option>
              <option value="h3">ComfyUI MiniMax-H3</option>
              <option value="ltx25">ComfyUI LTX-2.5</option>
            </select>

            <select
              value={episode.export_profile || "standard"}
              onChange={async (e) => {
                await studioApi.patchEpisode(episode.id, {
                  export_profile: e.target.value as Episode["export_profile"],
                });
                await onRefreshAll();
              }}
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs text-[#E4E2DC] outline-none lg:col-span-3"
            >
              <option value="viral_skit" className="bg-[#121218]">爆梗轻综艺版（30fps 去短剧指纹）</option>
              <option value="clean_film" className="bg-[#121218]">纯净电影版（去说话人/无尾卡）</option>
              <option value="standard" className="bg-[#121218]">标准花字短剧版</option>
            </select>

            <label className="flex min-w-0 items-center gap-1.5 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs text-[#8E8E9E] lg:col-span-2">
              <Type className="h-3.5 w-3.5 shrink-0 text-[#D8A85A]" />
              <select
                value={episode.subtitle_preset || "manga_gold"}
                onChange={async (e) => {
                  await studioApi.patchEpisode(episode.id, { subtitle_preset: e.target.value });
                  await onRefreshAll();
                }}
                className="min-w-0 flex-1 bg-transparent text-xs text-[#E4E2DC] outline-none"
                title="字幕花字样式模板"
              >
                <option value="skit_variety" className="bg-[#121218]">爆梗轻综艺亮色花字 (ASS)</option>
                <option value="cinema_sub" className="bg-[#121218]">电影柔和白字 (ASS)</option>
                <option value="manga_gold" className="bg-[#121218]">国漫金边花字 (ASS)</option>
                <option value="cyber_neon" className="bg-[#121218]">都市霓虹花字 (ASS)</option>
                <option value="classic_srt" className="bg-[#121218]">经典 SRT 字幕</option>
              </select>
            </label>

            <input
              value={bannerDraft}
              onChange={(e) => setBannerDraft(e.target.value)}
              onBlur={async () => {
                if (bannerDraft !== (episode.title_banner || "")) {
                  await studioApi.patchEpisode(episode.id, { title_banner: bannerDraft });
                  await onRefreshAll();
                }
              }}
              placeholder="片头标题卡 / 顶部段子贴条（可选）"
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs text-[#E4E2DC] outline-none lg:col-span-4"
            />

            <div className="flex min-w-0 items-center gap-1.5 sm:col-span-2 lg:col-span-4">
              <div className="flex min-w-0 flex-1 items-center gap-1.5 rounded-md border border-[#282836] bg-[#0B0B10] px-2 py-1.5">
                <Music className="h-3.5 w-3.5 shrink-0 text-[#A8A8B6]" />
                <select
                  value={episode.bgm_path || ""}
                  onChange={async (e) => {
                    await studioApi.patchEpisode(episode.id, { bgm_path: e.target.value });
                    await onRefreshAll();
                  }}
                  className="min-w-0 flex-1 bg-transparent text-xs text-[#E4E2DC] outline-none"
                >
                  <option value="" className="bg-[#121218]">无背景音乐 BGM</option>
                  {bgmList.map((b) => (
                    <option key={b.path} value={b.path} className="bg-[#121218]">
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
              <label
                className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-md border border-[#282836] bg-[#161620] px-2.5 py-1.5 text-xs text-[#D8D6D0] hover:border-[#48485E]"
                title="上传 MP3/WAV 背景音乐到 BGM 库"
              >
                <Upload className="h-3.5 w-3.5 shrink-0" />
                {bgmUploading ? "…" : "上传"}
                <input
                  type="file"
                  accept="audio/*"
                  className="hidden"
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    e.target.value = "";
                    handleUploadBgm(f);
                  }}
                />
              </label>
              <button
                type="button"
                onClick={() => setShowAiBgm((v) => !v)}
                className={`inline-flex shrink-0 items-center gap-1 rounded-md border px-2.5 py-1.5 text-xs transition-colors duration-150 ${
                  showAiBgm
                    ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                    : "border-[#282836] bg-[#161620] text-[#D8D6D0] hover:border-[#48485E]"
                }`}
                title="用 Lyria AI 生成本集专属电影配乐"
              >
                <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#D8A85A]" />
                AI 配乐
              </button>
            </div>

            <div className="flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-[#282836] bg-[#0B0B10] px-2.5 py-1.5 text-xs sm:col-span-2 lg:col-span-2">
              <label
                className="inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-[#D4D2CC]"
                title="对白说话时自动压低背景音乐音量（FFmpeg sidechaincompress）"
              >
                <input
                  type="checkbox"
                  checked={episode.duck_bgm !== false}
                  onChange={async (e) => {
                    await studioApi.patchEpisode(episode.id, { duck_bgm: e.target.checked });
                    await onRefreshAll();
                  }}
                  className="h-3.5 w-3.5 shrink-0 rounded accent-[#E12D39]"
                />
                <span>BGM 闪避</span>
              </label>
              <label
                className="inline-flex items-center gap-1 whitespace-nowrap text-[11px] text-[#8E8E9E]"
                title="MV / 预告片音乐踩点拍速（0=关闭；填 120 等即按 BPM 拍点网格自动对齐切镜）"
              >
                <span>BPM</span>
                <input
                  type="number"
                  min={0}
                  max={240}
                  step={1}
                  defaultValue={episode.bpm || 0}
                  key={`bpm-${episode.id}-${episode.bpm || 0}`}
                  onBlur={async (e) => {
                    const val = Math.max(0, Math.min(240, Number(e.target.value) || 0));
                    if (val !== (episode.bpm || 0)) {
                      await studioApi.patchEpisode(episode.id, { bpm: val });
                      await onRefreshAll();
                    }
                  }}
                  className="w-12 rounded border border-[#2B2B38] bg-[#14141C] px-1 py-0.5 text-[11px] text-[#F6F4EF] outline-none"
                />
              </label>
              {(episode.bgm_path || project.bgm_path) && (
                <button
                  type="button"
                  disabled={busyShotId === "detect-bpm"}
                  onClick={async () => {
                    setBusyShotId("detect-bpm");
                    setNotice(null);
                    try {
                      const r = await studioApi.detectEpisodeBpm(episode.id, true);
                      setNotice({
                        text: `已从配乐自动测出拍速 ${r.bpm} BPM（置信度 ${(r.confidence * 100).toFixed(0)}%）并写入本集`,
                        ok: true,
                      });
                      await onRefreshAll();
                    } catch (err) {
                      if (err instanceof UnauthorizedError) return onUnauthorized();
                      setNotice({ text: err instanceof Error ? err.message : "BPM 自动测速失败", ok: false });
                    } finally {
                      setBusyShotId(null);
                    }
                  }}
                  className="inline-flex shrink-0 items-center rounded border border-[#2B2B38] bg-[#161620] px-1.5 py-0.5 text-[11px] text-[#D8A85A] hover:border-[#48485E] disabled:opacity-45"
                >
                  {busyShotId === "detect-bpm" ? "测速…" : "测速"}
                </button>
              )}
              {((episode.bpm || 0) > 0 || episode.bgm_path || project.bgm_path) && shots.length > 0 && (
                <button
                  type="button"
                  disabled={busyShotId === "sync-bpm"}
                  onClick={async () => {
                    setBusyShotId("sync-bpm");
                    setNotice(null);
                    try {
                      const r = await studioApi.syncBpmDurations(episode.id);
                      setNotice({
                        text: `已按 ${r.bpm} BPM 拍点网格对齐全集 ${r.adjusted.length} 镜时长（生视频即踩点）`,
                        ok: true,
                      });
                      await onRefreshAll();
                    } catch (err) {
                      if (err instanceof UnauthorizedError) return onUnauthorized();
                      setNotice({ text: err instanceof Error ? err.message : "按拍对齐时长失败", ok: false });
                    } finally {
                      setBusyShotId(null);
                    }
                  }}
                  className="inline-flex shrink-0 items-center rounded border border-[#2B2B38] bg-[#161620] px-1.5 py-0.5 text-[11px] text-emerald-300 hover:border-[#48485E] disabled:opacity-45"
                >
                  {busyShotId === "sync-bpm" ? "对齐…" : "按拍对齐"}
                </button>
              )}
            </div>
          </div>
        )}

        {/* 按需展开抽屉 B：连戏圣经 / 剧情审定 / 道具库 / 合集海报 / 全项目连跑 */}
        {showContinuityDrawer && (
          <div className="space-y-2.5 border-t border-[#1E1E2A] pt-3">
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => setShowPropModal(true)}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#282836] bg-[#161620] px-3 py-1 text-xs font-medium text-[#D8D6D0] hover:border-[#48485E] hover:text-[#F6F4EF]"
              >
                <Wand2 className="h-3.5 w-3.5 text-[#D8A85A]" />
                道具与武器圣经
              </button>
              <button
                type="button"
                onClick={() => setShowCompileModal(true)}
                className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#282836] bg-[#161620] px-3 py-1 text-xs font-medium text-[#D8D6D0] hover:border-[#48485E] hover:text-[#F6F4EF]"
              >
                <Layers className="h-3.5 w-3.5 text-[#A8A8B6]" />
                全季合集与海报
              </button>
              {episodes.length > 1 && (
                <button
                  type="button"
                  disabled={Boolean(projectBatch?.running)}
                  onClick={handleProjectBatchAnimate}
                  className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#282836] bg-[#161620] px-3 py-1 text-xs font-medium text-[#D8D6D0] hover:border-[#48485E] hover:text-[#F6F4EF] disabled:opacity-50"
                >
                  <Layers className="h-3.5 w-3.5 text-[#E12D39]" />
                  {projectBatch?.running
                    ? `多集连跑 ${projectBatch.done_episodes}/${projectBatch.total_episodes}集 (${projectBatch.done_shots}/${projectBatch.total_shots}镜)`
                    : `全项目多集连跑 (${episodes.length}集)`}
                </button>
              )}
              <a
                href="https://labs.google/fx/tools/flow"
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center gap-1 text-xs text-[#9A9AA8] hover:text-[#F6F4EF] sm:ml-auto"
              >
                Google Flow 网页端
                <ExternalLink className="h-3 w-3" />
              </a>
            </div>

            <Suspense fallback={null}>
              <ContinuityBiblePanel
                projectId={project.id}
                episodeId={episode?.id || null}
                onUnauthorized={onUnauthorized}
              />
            </Suspense>

            <Suspense fallback={null}>
              <ScriptReviewPanel
                episodeId={episode?.id || null}
                shots={shots}
                onRefreshEpisode={onRefreshAll}
                onUnauthorized={onUnauthorized}
              />
            </Suspense>
          </div>
        )}

        {showPackaging && showAiBgm && episode && (
          <div className="mt-2.5 grid grid-cols-1 gap-2 rounded-md border border-[#262634] bg-[#0B0B10] p-3 [&>*]:min-w-0 sm:grid-cols-12">
            <input
              value={aiBgmPrompt}
              onChange={(e) => setAiBgmPrompt(e.target.value)}
              placeholder="输入配乐风格描述（如：lighthearted Chinese urban comedy acoustic guitar, instrumental only）"
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#14141C] px-2.5 py-1.5 text-xs text-[#F6F4EF] sm:col-span-7"
            />
            <input
              value={aiBgmName}
              onChange={(e) => setAiBgmName(e.target.value)}
              placeholder="文件名（如 ep01_bgm）"
              className="w-full min-w-0 rounded-md border border-[#282836] bg-[#14141C] px-2.5 py-1.5 text-xs text-[#F6F4EF] sm:col-span-3"
            />
            <button
              type="button"
              disabled={aiBgmBusy || !aiBgmPrompt.trim()}
              onClick={handleGenerateAiBgm}
              className="inline-flex min-h-8 items-center justify-center gap-1 rounded-md bg-[#E12D39] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#C81E2B] disabled:opacity-50 sm:col-span-2"
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              {aiBgmBusy ? "生成中…" : "AI 生成配乐"}
            </button>
            <button
              type="button"
              disabled={aiBgmBusy}
              onClick={handleAutoComposeBgm}
              className="inline-flex min-h-8 items-center justify-center gap-1 rounded-md border border-[#2B2B38] bg-[#161620] px-3 py-1.5 text-xs font-medium text-[#E0DFDA] hover:border-[#48485E] disabled:opacity-50 sm:col-span-12"
            >
              <Music className="h-3.5 w-3.5 shrink-0 text-[#D8A85A]" />
              {aiBgmBusy ? "智能谱曲中…" : "免手写提示词：一键按本集剧情与情绪弧线自动谱写并绑定电影配乐"}
            </button>
          </div>
        )}

        {/* 缺失素材预警（有缺失时精准提示，无缺失不占行） */}
        {unavailable.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-amber-300">
            <button
              type="button"
              className="underline underline-offset-2"
              onClick={() => document.getElementById(`shot-card-${unavailable[0].id}`)?.scrollIntoView({ block: "center" })}
            >
              检测到 {unavailable.length} 镜素材缺失，点击定位第 {unavailable[0].sort_order} 镜
            </button>
          </div>
        )}

        {/* 持久化批量任务进度 / 中断 / 报错条 */}
        {serverBatch && (serverBatch.running || serverBatch.interrupted || serverBatch.errors.length > 0) && (
          <div
            className={`mt-2.5 flex flex-col gap-1.5 rounded-lg border px-3 py-2 text-xs ${
              serverBatch.running
                ? "border-blue-800/80 bg-blue-950/30 text-blue-200"
                : serverBatch.interrupted
                ? "border-amber-800/80 bg-amber-950/30 text-amber-200"
                : "border-red-900/60 bg-red-950/30 text-red-200"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">
                {serverBatch.running
                  ? `后台批量进行中（${
                      serverBatch.mode === "upscale"
                        ? "1080P 超分"
                        : serverBatch.mode === "generate"
                        ? "并发补图"
                        : "批量转动态"
                    }）：已完成 ${serverBatch.done}/${serverBatch.total} · 成功 ${serverBatch.succeeded}${
                      serverBatch.failed ? ` · 失败 ${serverBatch.failed}` : ""
                    }${serverBatch.current_shot ? ` · 当前 #${serverBatch.current_shot}` : ""}`
                  : serverBatch.interrupted
                  ? "上次后台批量任务因服务更新中断（已完成分镜已保留，可重新点击批量继续）"
                  : `最近一次批量任务含 ${serverBatch.errors.length} 条异常`}
              </span>
              {!serverBatch.running && (
                <button
                  type="button"
                  onClick={() => setServerBatch(null)}
                  className="shrink-0 rounded p-0.5 opacity-70 hover:opacity-100"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            {serverBatch.errors.length > 0 && (
              <div className="max-h-20 overflow-y-auto font-mono text-[11px] opacity-90">
                {serverBatch.errors.slice(-4).map((e, i) => (
                  <div key={i}>{e}</div>
                ))}
              </div>
            )}
          </div>
        )}

        {projectBatch && (projectBatch.running || projectBatch.interrupted || projectBatch.errors.length > 0) && (
          <div className="mt-2.5 flex flex-col gap-1 rounded-lg border border-blue-800/70 bg-blue-950/30 px-3 py-2 text-xs text-blue-200">
            <div className="flex items-center justify-between gap-2">
              <span className="font-medium">
                {projectBatch.running
                  ? `全项目多集热复用连跑中：${projectBatch.done_episodes}/${projectBatch.total_episodes} 集 · ${projectBatch.done_shots}/${projectBatch.total_shots} 镜（${projectBatch.workers} 路并行）`
                  : projectBatch.interrupted
                  ? "全项目多集连跑因更新中断，可重新点击继续（已完成分镜自动跳过）"
                  : `全项目多集连跑异常：${projectBatch.errors.length} 条`}
              </span>
              {!projectBatch.running && (
                <button
                  type="button"
                  onClick={() => setProjectBatch(null)}
                  className="shrink-0 rounded p-0.5 opacity-70 hover:opacity-100"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            {projectBatch.errors.length > 0 && (
              <div className="max-h-20 overflow-y-auto font-mono text-[11px] text-amber-200">
                {projectBatch.errors.slice(-4).map((e, i) => (
                  <div key={i}>{e}</div>
                ))}
              </div>
            )}
          </div>
        )}

        {notice && (
          <div
            className={`mt-2.5 rounded-lg border px-3 py-2 text-xs ${
              notice.ok
                ? "border-emerald-900/60 bg-emerald-950/30 text-emerald-300"
                : "border-red-900/60 bg-red-950/40 text-red-300"
            }`}
          >
            {notice.text}
          </div>
        )}
      </div>

      {/* 本集最新成片内联预览卡片 */}
      {episode && hasEpisodeVideo && (
        <div className="rounded-xl border border-emerald-900/60 bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
            <button
              type="button"
              onClick={() => setShowEpisodeVideo((v) => !v)}
              className="inline-flex min-w-0 items-center gap-2 text-left text-xs font-semibold text-emerald-300"
            >
              <Play className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">本集已有最新成片（点击{showEpisodeVideo ? "收起" : "展开"}预览）</span>
              {showEpisodeVideo ? <ChevronUp className="h-3.5 w-3.5 shrink-0" /> : <ChevronDown className="h-3.5 w-3.5 shrink-0" />}
            </button>
            <div className="flex flex-wrap items-center gap-1.5">
              <a
                href={`/api/studio/episodes/${episode.id}/hls/master.m3u8`}
                target="_blank"
                rel="noreferrer"
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-300 hover:border-cyan-500 hover:text-cyan-200"
                title="2 秒自适应 HLS 分片流清单（首次访问自动生成并缓存）"
              >
                <Play className="h-3 w-3 shrink-0" />
                HLS 流
              </a>
              <button
                type="button"
                disabled={busyShotId === "cdn-sync"}
                onClick={async () => {
                  setBusyShotId("cdn-sync");
                  setNotice(null);
                  try {
                    const r = await studioApi.syncEpisodeCdn(episode.id);
                    const man = r.manifest;
                    const url = man?.hls_url || man?.mp4_url || "";
                    setNotice({
                      text: `已生成 2 秒 HLS 分片并推送至对象存储/CDN（${man?.uploaded_files || 0} 文件）：${url}`,
                      ok: true,
                    });
                  } catch (err) {
                    if (err instanceof UnauthorizedError) return onUnauthorized();
                    setNotice({
                      text: err instanceof Error ? err.message : "HLS/CDN 同步失败",
                      ok: false,
                    });
                  } finally {
                    setBusyShotId(null);
                  }
                }}
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-cyan-800/70 bg-cyan-950/40 px-2.5 py-1 text-[11px] text-cyan-200 hover:border-cyan-500 disabled:opacity-45"
                title="将本集成片与 2 秒 HLS 分片一键推送到 MinIO/S3 CDN"
              >
                <Sparkles className="h-3 w-3 shrink-0" />
                {busyShotId === "cdn-sync" ? "推送中…" : "推送 CDN"}
              </button>
              <a
                href={`/api/studio/episodes/${episode.id}/video`}
                download
                className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 hover:border-blue-500"
              >
                <Download className="h-3 w-3 shrink-0" />
                下载原画 MP4
              </a>
            </div>
          </div>
          {showEpisodeVideo && episodeVideoSrc && (
            <div className="border-t border-slate-800 p-3">
              <AdaptiveVideo
                key={`${episode.id}:${episodeVideoSrc}`}
                controls
                playsInline
                hlsUrl={`/api/studio/episodes/${episode.id}/hls/master.m3u8?v=${encodeURIComponent(episodeVideoSrc)}`}
                fallbackSrc={episodeVideoSrc}
                onError={() => {
                  const fallback = `/api/studio/episodes/${episode.id}/video?t=${Date.now()}`;
                  if (!episodeVideoSrc.includes("/video")) {
                    setEpisodeVideoSrc(fallback);
                  }
                }}
                className="mx-auto max-h-[65dvh] w-full rounded-lg bg-black object-contain"
              />
            </div>
          )}
        </div>
      )}

      {/* 多轨可视化时间轴编辑器（画轨缩略图 + 真实人声波形 + 字幕轨 + BGM/SFX + BPM拍点） */}
      {showTimeline && episode && (
        <Suspense fallback={<div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-xs text-slate-400">正在加载多轨时间轴…</div>}>
          <MultiTrackTimeline
            episodeId={episode.id}
            onUnauthorized={onUnauthorized}
            onChanged={onRefreshAll}
          />
        </Suspense>
      )}

      {/* 可折叠 AI 剧本拆镜与全局画风面板 */}
      <div className="rounded-xl border border-slate-800 bg-slate-900">
        <button
          type="button"
          onClick={() => setShowAiBox((v) => !v)}
          className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-semibold text-slate-100"
        >
          <span className="inline-flex items-center gap-2">
            <Sparkles className="h-4 w-4 text-blue-400" />
            AI 剧本拆镜与全局画风
          </span>
          {showAiBox ? <ChevronUp className="h-4 w-4 text-slate-400" /> : <ChevronDown className="h-4 w-4 text-slate-400" />}
        </button>

        {showAiBox && (
          <div className="space-y-3 border-t border-slate-800 p-4">
            <div>
              <label className="mb-1 block text-xs text-slate-400">系列全局画风 Prompt（所有镜头共享，失焦自动保存）</label>
              <input
                value={styleDraft}
                onChange={(e) => setStyleDraft(e.target.value)}
                onBlur={async () => {
                  if (styleDraft !== project.style) {
                    await studioApi.patchProject(project.id, { style: styleDraft });
                    await onRefreshAll();
                  }
                }}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs text-slate-400">故事梗概或小说章节正文</label>
              <textarea
                rows={4}
                value={storyText}
                onChange={(e) => setStoryText(e.target.value)}
                onBlur={async () => {
                  if (episode && storyText !== (episode.story_text || "")) {
                    await studioApi.patchEpisode(episode.id, { story_text: storyText });
                    await onRefreshAll();
                  }
                }}
                placeholder="粘贴本集小说或剧情大纲，Gemini 会结合角色库自动拆出连续分镜、中文对白与英文画面 Prompt…"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
              />
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <label className="inline-flex items-center gap-2 text-xs text-slate-400">
                目标分镜数
                <input
                  type="number"
                  min={2}
                  max={24}
                  value={shotCount}
                  onChange={(e) => setShotCount(Math.max(2, Math.min(24, Number(e.target.value) || 6)))}
                  className="w-16 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-center text-sm text-slate-100"
                />
              </label>
              <button
                type="button"
                disabled={aiBusy || !episode}
                onClick={handleWritersRoom}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {aiBusy ? "编剧室精写中…" : "AI 编剧室精写（4 阶段闭环）"}
              </button>
              <button
                type="button"
                disabled={aiBusy || !episode}
                onClick={handleBreakdown}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-500 disabled:opacity-50"
              >
                {aiBusy ? "处理中…" : "快速单轮拆镜"}
              </button>
            </div>
            {episode?.writers_room_report && (
              <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs text-slate-300">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-slate-100">
                    编剧室终审 {episode.writers_room_report.overall_score}/100 · 共 {episode.writers_room_report.rounds?.length || 1} 轮
                  </span>
                  <span className="text-[11px] text-slate-400">
                    黄金3秒：{episode.writers_room_report.hook_3s || "已设定"}
                  </span>
                </div>
                {episode.writers_room_report.cliffhanger && (
                  <p className="text-[11px] text-slate-400">结尾悬念：{episode.writers_room_report.cliffhanger}</p>
                )}
                {episode.writers_room_report.summary && (
                  <p className="text-[11px] text-slate-300">{episode.writers_room_report.summary}</p>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {/* 多智能体编剧室双层潜台词剧本与跨集因果伏笔账本（由顶栏「编剧室档案」抽屉控制，避免常驻占高） */}
      {showWritersArchive && (
        <Suspense fallback={null}>
          <WritersRoomPanel
            projectId={project.id}
            episodeId={episode?.id || ""}
            report={episode?.writers_room_report}
            onUnauthorized={onUnauthorized}
          />
        </Suspense>
      )}

      {/* 剧集可视化质检接触表与 ASR 语音体检（归入「连戏质检」抽屉，保持首屏故事板高信息密度） */}
      {showContinuityDrawer && episode && shots.length > 0 && (
        <Suspense fallback={null}>
          <EpisodeQcPanel episodeId={episode.id} onUnauthorized={onUnauthorized} />
        </Suspense>
      )}

      {/* 可视化时间轴概览条 + 电影分镜多样性体检 */}
      {shots.length > 0 && (
        <div className="space-y-2 rounded-lg border border-[#22222E] bg-[#111117] px-3.5 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#8E8E9E]">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-medium text-[#C8C6D0]">分镜时间轴</span>
              {cinemaAudit && shots.length >= 4 && (
                <span
                  className={`inline-flex items-center rounded border px-2 py-0.5 text-[11px] font-medium tabular-nums ${
                    cinemaAudit.score >= 85
                      ? "border-emerald-800/70 bg-emerald-950/50 text-emerald-300"
                      : cinemaAudit.score >= 65
                      ? "border-[#4A3820] bg-[#1B150E] text-[#E2B878]"
                      : "border-[#4D2429] bg-[#1D1114] text-[#F08E96]"
                  }`}
                >
                  景别多样性 {cinemaAudit.score}/100
                </span>
              )}
              {cinemaAudit && cinemaAudit.score < 85 && episode && (
                <button
                  type="button"
                  disabled={diversifyBusy}
                  onClick={async () => {
                    setDiversifyBusy(true);
                    setNotice(null);
                    try {
                      const res = await studioApi.diversifyStoryboard(episode.id);
                      await onRefreshAll();
                      setCinemaAudit({
                        score: res.after.score,
                        passed: res.after.issues.length === 0,
                        issues: res.after.issues,
                        crossIssues: [],
                      });
                      setNotice({
                        text: `已按电影多景别语言优化 ${res.changed_shots} 个分镜（多样性 ${res.before.score} → ${res.after.score}/100）`,
                        ok: true,
                      });
                    } catch (err) {
                      if (err instanceof UnauthorizedError) return onUnauthorized();
                      setNotice({ text: err instanceof Error ? err.message : "电影化排景失败", ok: false });
                    } finally {
                      setDiversifyBusy(false);
                    }
                  }}
                  className="inline-flex items-center gap-1 rounded border border-[#343444] bg-[#181822] px-2 py-0.5 text-[11px] font-medium text-[#E4E2DC] transition-colors duration-150 hover:border-[#E12D39] hover:text-[#F6F4EF] disabled:opacity-45"
                >
                  <Wand2 className="h-3 w-3 text-[#E12D39]" />
                  {diversifyBusy ? "优化排景中…" : "一键电影化排景"}
                </button>
              )}
            </div>
            <span className="tabular-nums">共 {shots.length} 镜 · {totalDur.toFixed(1)}s</span>
          </div>
          {cinemaAudit && (cinemaAudit.issues.length > 0 || cinemaAudit.crossIssues.length > 0) && shots.length >= 4 && (
            <div className="flex flex-wrap gap-1.5 text-[11px]">
              {[...cinemaAudit.issues, ...cinemaAudit.crossIssues].slice(0, 3).map((msg, mi) => (
                <span
                  key={mi}
                  className="rounded border border-[#3A2E1E] bg-[#17130E] px-2 py-0.5 text-[#D8B47A]"
                >
                  {msg}
                </span>
              ))}
            </div>
          )}
          <div className="grid grid-cols-4 gap-1.5 sm:flex sm:flex-wrap">
            {shots.map((s, idx) => {
              const ready = s.shot_type === "comfy" || Boolean(s.active_candidate);
              return (
                <button
                  key={s.id}
                  type="button"
                  onClick={() =>
                    document.getElementById(`shot-card-${s.id}`)?.scrollIntoView({ behavior: "smooth", block: "center" })
                  }
                  className={`min-h-9 min-w-0 rounded-md border px-2 py-1 text-left text-[11px] transition sm:min-w-16 ${
                    ready
                      ? "border-emerald-700/60 bg-emerald-950/50 text-emerald-200 hover:border-emerald-400"
                      : "border-slate-700 bg-slate-950 text-slate-400 hover:border-blue-500"
                  }`}
                >
                  <div className="truncate font-semibold">#{String(idx + 1).padStart(2, "0")}</div>
                  <div className="truncate text-[10px] opacity-80">
                    {s.duration}s{s.shot_scale ? ` · ${s.shot_scale}` : ""}
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* 分镜故事板卡片列表 */}
      <div className="space-y-3">
        {shots.map((shot, idx) => {
          const active = shot.active_candidate;
          const previewUrl = active ? candidateUrl(active) : null;
          const ttsUrl = shot.tts_preview_path ? `/api/assets?path=${encodeURIComponent(shot.tts_preview_path)}` : null;
          const activeQc = parseQcBadge(active?.source);
          const boundScene = shot.scene_id ? scenes.find((sc) => sc.id === shot.scene_id) : null;
          const advOpen = Boolean(expandedAdvShots[shot.id]);
          const hasAdvMeta = Boolean(
            shot.scene_id ||
              shot.last_frame_path ||
              shot.shot_scale ||
              shot.camera_angle ||
              shot.eyeline ||
              shot.acting ||
              shot.sfx ||
              shot.overlay_text ||
              shot.link_prev ||
              shot.lip_sync ||
              (shot.cast && shot.cast.length > 0)
          );

          return (
            <div
              id={`shot-card-${shot.id}`}
              key={shot.id}
              className="rounded-xl border border-slate-800 bg-slate-900 p-3.5 md:p-4"
            >
              {/* 卡片顶栏 */}
              <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-[#20202C] pb-2.5">
                <span className="rounded border border-[#2C2C3A] bg-[#181822] px-2 py-0.5 font-mono text-xs font-semibold text-[#F6F4EF] tabular-nums">
                  #{String(idx + 1).padStart(2, "0")}
                </span>

                <div className="inline-flex items-center gap-0.5">
                  <button
                    type="button"
                    disabled={idx === 0}
                    onClick={() => handleMove(idx, -1)}
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 disabled:opacity-30"
                    title="上移"
                  >
                    <ArrowUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    disabled={idx === shots.length - 1}
                    onClick={() => handleMove(idx, 1)}
                    className="rounded p-1 text-slate-400 hover:bg-slate-800 disabled:opacity-30"
                    title="下移"
                  >
                    <ArrowDown className="h-3.5 w-3.5" />
                  </button>
                </div>

                <select
                  value={shot.shot_type}
                  onChange={(e) =>
                    handlePatchShot(shot.id, { shot_type: e.target.value as Shot["shot_type"] })
                  }
                  className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
                >
                  <option value="image">静态图运镜</option>
                  <option value="clip">动态视频</option>
                  <option value="comfy">ComfyUI 直出</option>
                </select>

                {shot.shot_type === "image" && (
                  <select
                    value={shot.motion}
                    onChange={(e) => handlePatchShot(shot.id, { motion: e.target.value })}
                    className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
                  >
                    {MOTION_OPTIONS.map(([val, label]) => (
                      <option key={val} value={val}>
                        {label}
                      </option>
                    ))}
                  </select>
                )}

                <label className="inline-flex items-center gap-1 text-xs text-slate-400">
                  时长
                  <input
                    key={`dur-${shot.id}-${shot.duration}`}
                    type="number"
                    step="0.01"
                    min="1"
                    max="30"
                    defaultValue={shot.duration}
                    onBlur={(e) => {
                      const v = Number(e.target.value);
                      if (v > 0 && v !== shot.duration) handlePatchShot(shot.id, { duration: v });
                    }}
                    className="w-16 rounded-md border border-slate-700 bg-slate-950 px-1.5 py-1 text-center text-xs text-slate-100"
                  />
                  s
                </label>

                {activeQc && (
                  <span
                    className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium tabular-nums ${qcBadgeTone(
                      activeQc.score,
                      activeQc.failed
                    )}`}
                  >
                    QC {activeQc.label}
                    {activeQc.retries > 0 ? ` · 重抽${activeQc.retries}次` : ""}
                    {activeQc.pending ? " · 在线检查未完成" : activeQc.failed ? " · 请检查素材或改选" : ""}
                  </span>
                )}

                {boundScene && (
                  <span className="max-w-36 truncate rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300">
                    场景: {boundScene.name}
                  </span>
                )}

                {shot.last_frame_path && (
                  <span className="rounded-full border border-blue-800/80 bg-blue-950/40 px-2 py-0.5 text-[11px] text-blue-300">
                    双帧锁
                  </span>
                )}

                <button
                  type="button"
                  onClick={async () => {
                    await studioApi.deleteShot(shot.id);
                    await onRefreshAll();
                  }}
                  className="ml-auto rounded p-1.5 text-slate-500 hover:bg-slate-800 hover:text-red-400"
                  title="删除此镜"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>

              {/* 主内容双栏: 左侧画面舞台 + 候选条 / 右侧对白配音 + Prompt */}
              <div className="grid grid-cols-1 gap-4 md:grid-cols-12">
                <div className="min-w-0 space-y-2.5 md:col-span-5">
                  <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
                    {previewUrl ? (
                      active?.kind === "clip" ? (
                        <video
                          key={previewUrl}
                          controls
                          playsInline
                          preload="metadata"
                          src={previewUrl}
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <img
                          src={previewUrl}
                          alt={`Shot ${idx + 1}`}
                          className="h-full w-full object-contain"
                        />
                      )
                    ) : (
                      <div className="flex flex-col items-center gap-1.5 text-slate-500">
                        {shot.shot_type === "clip" ? (
                          <Film className="h-7 w-7" />
                        ) : (
                          <ImageIcon className="h-7 w-7" />
                        )}
                        <span className="px-2 text-center text-xs">
                          {active?.revision === "missing" ? "素材缺失，请重新上传或切换候选" : "尚未装配画面"}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* 多候选抽卡条 */}
                  {shot.candidates.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pb-1">
                      <span className="shrink-0 text-[11px] text-slate-500">候选({shot.candidates.length}):</span>
                      {shot.candidates.map((cand, cIdx) => {
                        const isPicked = active?.id === cand.id;
                        const cUrl = candidateUrl(cand);
                        return (
                          <button
                            key={cand.id}
                            type="button"
                            disabled={!cUrl}
                            onClick={async () => {
                              await studioApi.pickCandidate(shot.id, cand.id);
                              await onRefreshAll();
                            }}
                            className={`relative h-11 w-14 shrink-0 overflow-hidden rounded border transition ${
                              isPicked ? "border-blue-400 ring-2 ring-blue-500/40" : "border-slate-700 opacity-70 hover:opacity-100"
                            }`}
                            title={`候选 ${cIdx + 1} (${cand.source})`}
                          >
                            {!cUrl ? (
                              <span className="text-[10px] text-amber-300">缺失</span>
                            ) : cand.kind === "clip" ? (
                              <div className="flex h-full w-full flex-col items-center justify-center bg-slate-900 text-[10px] leading-tight text-blue-300">
                                <span>MP4 #{cIdx + 1}</span>
                                {(() => {
                                  const cq = parseQcBadge(cand.source);
                                  return cq ? (
                                    <span className={cq.failed ? "text-red-300" : (cq.score ?? 0) >= 8 ? "text-emerald-300" : "text-amber-300"}>
                                      {cq.label}
                                    </span>
                                  ) : null;
                                })()}
                              </div>
                            ) : (
                              <img src={cUrl} alt="" className="h-full w-full object-cover" />
                            )}
                          </button>
                        );
                      })}
                      {shot.candidates.length >= 2 && (
                        <button
                          type="button"
                          onClick={() => setCompareShot(shot)}
                          className="inline-flex h-11 items-center gap-1 rounded border border-blue-700/70 bg-blue-950/40 px-2 text-[11px] font-medium text-blue-300 hover:border-blue-500"
                        >
                          <Columns2 className="h-3.5 w-3.5" />
                          并排对比
                        </button>
                      )}
                    </div>
                  )}

                  {active?.kind === "clip" && (
                    <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5 text-[11px] text-slate-300">
                      <Scissors className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                      <span>裁头(秒)</span>
                      <input
                        type="number"
                        step={0.1}
                        min={0}
                        max={4}
                        value={trimDraft[shot.id]?.start ?? shot.trim_start ?? 0}
                        onChange={(e) =>
                          setTrimDraft((prev) => ({
                            ...prev,
                            [shot.id]: {
                              start: Math.max(0, Number(e.target.value) || 0),
                              end: prev[shot.id]?.end ?? shot.trim_end ?? 0,
                            },
                          }))
                        }
                        className="w-14 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[11px] text-slate-100"
                      />
                      <span>裁尾(秒)</span>
                      <input
                        type="number"
                        step={0.1}
                        min={0}
                        max={4}
                        value={trimDraft[shot.id]?.end ?? shot.trim_end ?? 0}
                        onChange={(e) =>
                          setTrimDraft((prev) => ({
                            ...prev,
                            [shot.id]: {
                              start: prev[shot.id]?.start ?? shot.trim_start ?? 0,
                              end: Math.max(0, Number(e.target.value) || 0),
                            },
                          }))
                        }
                        className="w-14 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[11px] text-slate-100"
                      />
                      <button
                        type="button"
                        disabled={busyShotId === `trim-${shot.id}`}
                        onClick={async () => {
                          const ts = trimDraft[shot.id]?.start ?? shot.trim_start ?? 0;
                          const te = trimDraft[shot.id]?.end ?? shot.trim_end ?? 0;
                          setBusyShotId(`trim-${shot.id}`);
                          setNotice(null);
                          try {
                            const r = await studioApi.trimShot(shot.id, ts, te);
                            setNotice({
                              text: r.trimmed ? `镜 #${shot.sort_order} 已裁帧生成新候选（${r.duration}s）` : "裁帧参数已清零",
                              ok: true,
                            });
                            await onRefreshAll();
                          } catch (err) {
                            if (err instanceof UnauthorizedError) return onUnauthorized();
                            setNotice({ text: err instanceof Error ? err.message : "单镜裁帧失败", ok: false });
                          } finally {
                            setBusyShotId(null);
                          }
                        }}
                        className="ml-auto rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-blue-300 hover:border-blue-500 disabled:opacity-50"
                      >
                        {busyShotId === `trim-${shot.id}` ? "裁切中…" : "生成裁切版"}
                      </button>
                    </div>
                  )}

                  {/* 单镜引擎路由 & 商业广告透明 PNG 叠加层 */}
                  <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-1.5 text-[11px] text-slate-300">
                    <span className="shrink-0 text-slate-400">引擎</span>
                    <select
                      value={shot.engine_override || ""}
                      onChange={async (e) => {
                        await studioApi.patchShot(shot.id, { engine_override: e.target.value });
                        await onRefreshAll();
                      }}
                      className="min-w-0 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[11px] text-slate-100 outline-none focus:border-blue-500"
                    >
                      <option value="">跟随全局</option>
                      <option value="auto">智能混排</option>
                      <option value="comfy_h3">H3 锁脸对白</option>
                      <option value="comfy_wan22">本地 Wan 2.2 (+LoRA)</option>
                      <option value="openai_compat">火山 Seedance / 商业云</option>
                      <option value="gemini_omni">Gemini Omni</option>
                    </select>

                    <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-200 hover:border-blue-500">
                      <Layers className="h-3 w-3 shrink-0 text-amber-400" />
                      {shot.product_overlay_path ? "更换产品叠加" : "产品/Logo叠加"}
                      <input
                        type="file"
                        accept="image/png,image/webp,image/jpeg"
                        className="hidden"
                        onChange={async (e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          if (!f) return;
                          setBusyShotId(`ov-${shot.id}`);
                          setNotice(null);
                          try {
                            await studioApi.uploadShotProductOverlay(
                              shot.id,
                              f,
                              shot.product_overlay_pos || "bottom_right"
                            );
                            setNotice({ text: `镜 #${shot.sort_order} 已绑定像素级产品/Logo 叠加图`, ok: true });
                            await onRefreshAll();
                          } catch (err) {
                            if (err instanceof UnauthorizedError) return onUnauthorized();
                            setNotice({ text: err instanceof Error ? err.message : "上传叠加图失败", ok: false });
                          } finally {
                            setBusyShotId(null);
                          }
                        }}
                      />
                    </label>

                    {shot.product_overlay_path && (
                      <>
                        <select
                          value={shot.product_overlay_pos || "bottom_right"}
                          onChange={async (e) => {
                            await studioApi.patchShot(shot.id, { product_overlay_pos: e.target.value });
                            await onRefreshAll();
                          }}
                          className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[11px] text-slate-200"
                        >
                          <option value="bottom_right">右下角</option>
                          <option value="bottom_left">左下角</option>
                          <option value="top_right">右上角</option>
                          <option value="top_left">左上角</option>
                          <option value="center">居中</option>
                        </select>
                        <button
                          type="button"
                          onClick={async () => {
                            await studioApi.patchShot(shot.id, { product_overlay_path: "" });
                            await onRefreshAll();
                          }}
                          className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[11px] text-rose-300 hover:border-rose-500"
                        >
                          清除
                        </button>
                      </>
                    )}
                  </div>

                  {/* 画面操作按钮 */}
                  <div className="grid grid-cols-2 gap-1.5 sm:flex sm:flex-wrap">
                    <button
                      type="button"
                      disabled={busyShotId === shot.id}
                      onClick={() => handleGenerateShot(shot.id)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-md border border-[#E12D39]/45 bg-[#E12D39]/14 px-2.5 py-1.5 text-xs font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#E12D39]/25 disabled:opacity-50 sm:flex-1"
                    >
                      <Sparkles className="h-3.5 w-3.5 shrink-0 text-[#E12D39]" />
                      {busyShotId === shot.id ? "处理中…" : "AI 出图"}
                    </button>

                    <button
                      type="button"
                      disabled={
                        busyShotId === `i2v-${shot.id}` ||
                        (!shot.candidates.some((c) => c.kind === "image") &&
                          !(
                            shot.engine_override && shot.engine_override !== "auto"
                              ? shot.engine_override === "openai_compat" && isVolcArkVideo
                              : isVolcArkVideo
                          ) &&
                          !(
                            (shot.engine_override && shot.engine_override !== "auto"
                              ? shot.engine_override
                              : videoI2vEngine) === "gemini_omni" &&
                            (Boolean(shot.scene_id) ||
                              (shot.cast || []).some((nm) =>
                                characters.some((ch) => ch.name === nm && Boolean(ch.reference_path))
                              ))
                          ))
                      }
                      onClick={() => handleAnimateShot(shot.id)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-md border border-[#2B2B38] bg-[#161620] px-2.5 py-1.5 text-xs font-medium text-[#E4E2DC] transition-colors duration-150 hover:border-[#4A4A60] hover:text-[#F6F4EF] disabled:opacity-40 sm:flex-1"
                    >
                      <Film className="h-3.5 w-3.5 shrink-0" />
                      {busyShotId === `i2v-${shot.id}`
                        ? "生成视频…"
                        : (shot.engine_override && shot.engine_override !== "auto"
                            ? shot.engine_override
                            : videoI2vEngine) === "gemini_omni"
                        ? "锁脸转动态"
                        : "转动态"}
                    </button>

                    <label className="inline-flex min-h-9 cursor-pointer items-center justify-center gap-1 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500 sm:flex-1">
                      <Upload className="h-3.5 w-3.5 shrink-0" />
                      上传素材
                      <input
                        type="file"
                        accept="image/*,video/*"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          handleUpload(shot.id, f);
                        }}
                      />
                    </label>

                    <button
                      type="button"
                      onClick={() => handleCopyPrompt(shot.id, shot.prompt)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-300 hover:border-blue-500"
                      title="复制带全局画风的完整英文 Prompt 去 Google Flow"
                    >
                      {copiedId === shot.id ? <Check className="h-3.5 w-3.5 shrink-0 text-emerald-400" /> : <Copy className="h-3.5 w-3.5 shrink-0" />}
                      复制
                    </button>

                    {idx > 0 && (
                      <button
                        type="button"
                        disabled={busyShotId === `link-${shot.id}`}
                        onClick={() => handleUsePrevLastFrame(shot.id)}
                        className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-40 sm:flex-1"
                        title="提取上一镜尾帧作为本镜首帧，确保相邻镜头连贯"
                      >
                        <Link2 className="h-3.5 w-3.5 shrink-0 text-blue-400" />
                        {busyShotId === `link-${shot.id}` ? "提取中…" : "承接尾帧"}
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={busyShotId === `lip-${shot.id}` || !shot.dialogue.trim() || !active}
                      onClick={() => handleLipsyncShot(shot.id)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-40 sm:flex-1"
                      title="对当前画面执行 InfiniteTalk 音画对口型"
                    >
                      <Mic className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
                      {busyShotId === `lip-${shot.id}` ? "对口型中…" : "对口型"}
                    </button>
                  </div>
                </div>

                {/* 右侧台词配音与画面描述 */}
                <div className="min-w-0 space-y-3 md:col-span-7">
                  <div>
                    <div className="mb-1 flex items-center justify-between gap-2">
                      <label className="text-xs text-slate-400">角色对白（格式「角色名: 台词」，自动匹配角色库音色与字幕）</label>
                      <button
                        type="button"
                        disabled={!shot.dialogue.trim() || busyShotId === `tts-${shot.id}`}
                        onClick={() => handleTtsPreview(shot.id)}
                        className="inline-flex items-center gap-1 rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-40"
                      >
                        <Volume2 className="h-3 w-3" />
                        {busyShotId === `tts-${shot.id}` ? "合成中…" : "试听配音"}
                      </button>
                    </div>
                    <input
                      key={`dlg-${shot.id}-${shot.dialogue}`}
                      defaultValue={shot.dialogue}
                      onBlur={(e) => {
                        if (e.target.value !== shot.dialogue) {
                          handlePatchShot(shot.id, { dialogue: e.target.value });
                        }
                      }}
                      placeholder="林墨: 这座古墓的封印已经松动了…"
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
                    />
                    {ttsUrl && (
                      <audio key={ttsUrl} controls src={ttsUrl} className="mt-2 h-8 w-full" />
                    )}
                  </div>

                  <div>
                    <label className="mb-1 block text-xs text-slate-400">画面描述 Prompt（英文，供 AI 生图 / Google Flow / ComfyUI）</label>
                    <textarea
                      key={`pmt-${shot.id}-${shot.prompt}`}
                      rows={4}
                      defaultValue={shot.prompt}
                      onBlur={(e) => {
                        if (e.target.value !== shot.prompt) {
                          handlePatchShot(shot.id, { prompt: e.target.value });
                        }
                      }}
                      placeholder="Medium shot, cinematic anime lighting..."
                      className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-200 outline-none focus:border-blue-500"
                    />
                  </div>
                </div>
              </div>

              {/* 折叠式导演高级参数 & 场景/尾帧锁抽屉 */}
              <div className="mt-3 border-t border-slate-800 pt-2.5">
                <button
                  type="button"
                  onClick={() =>
                    setExpandedAdvShots((prev) => ({ ...prev, [shot.id]: !prev[shot.id] }))
                  }
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1 text-left text-xs text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                >
                  <span className="inline-flex min-w-0 items-center gap-1.5">
                    <SlidersHorizontal className="h-3.5 w-3.5 shrink-0 text-blue-400" />
                    <span className="truncate font-medium">
                      导演高级参数 · 场景/尾帧锁 · 出场角色
                      {hasAdvMeta ? "（已配置）" : ""}
                    </span>
                  </span>
                  {advOpen ? (
                    <ChevronUp className="h-3.5 w-3.5 shrink-0" />
                  ) : (
                    <ChevronDown className="h-3.5 w-3.5 shrink-0" />
                  )}
                </button>

                {advOpen && (
                  <div className="mt-2.5 space-y-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    {/* 1) 常驻场景空景锁 + 尾帧锚定图 */}
                    <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">
                          绑定常驻场景空景板（Scene Bible &lt;Picture 1&gt;）
                        </label>
                        <select
                          value={shot.scene_id || ""}
                          onChange={(e) => handlePatchShot(shot.id, { scene_id: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
                        >
                          <option value="">不绑定常驻场景</option>
                          {scenes.map((sc) => (
                            <option key={sc.id} value={sc.id}>
                              {sc.name}
                              {sc.reference_path ? "" : "（未配空景图）"}
                            </option>
                          ))}
                        </select>
                      </div>

                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">
                          尾帧锚定图（首尾双帧锁，防止后半段人物出画）
                        </label>
                        <div className="flex flex-wrap items-center gap-2">
                          {shot.last_frame_path && (
                            <img
                              src={`/api/assets?path=${encodeURIComponent(shot.last_frame_path)}`}
                              alt="尾帧"
                              className="h-9 w-12 shrink-0 rounded border border-blue-700 object-cover"
                            />
                          )}
                          <label className="inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500">
                            <Upload className="h-3.5 w-3.5 shrink-0" />
                            {busyShotId === `lf-${shot.id}`
                              ? "上传中…"
                              : shot.last_frame_path
                              ? "更换尾帧"
                              : "上传尾帧图"}
                            <input
                              type="file"
                              accept="image/*"
                              className="hidden"
                              onChange={(e) => {
                                const f = e.target.files?.[0];
                                e.target.value = "";
                                handleUploadLastFrame(shot.id, f);
                              }}
                            />
                          </label>
                          {shot.last_frame_path && (
                            <button
                              type="button"
                              onClick={() => handlePatchShot(shot.id, { last_frame_path: "" })}
                              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-400 hover:text-red-300"
                            >
                              清除
                            </button>
                          )}
                        </div>
                      </div>
                    </div>

                    {/* 2) 出场角色锁脸 */}
                    {characters.length > 0 && (
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">
                          本镜出场角色（勾选后生图自动传入对应定妆照锁脸）
                        </label>
                        <div className="flex flex-wrap gap-1.5">
                          {characters.map((c) => {
                            const selected = (shot.cast || []).includes(c.name);
                            return (
                              <button
                                key={c.id}
                                type="button"
                                onClick={() => {
                                  const next = selected
                                    ? (shot.cast || []).filter((n) => n !== c.name)
                                    : [...(shot.cast || []), c.name];
                                  handlePatchShot(shot.id, { cast: next });
                                }}
                                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                                  selected
                                    ? "border-blue-500 bg-blue-600/25 text-blue-200"
                                    : "border-slate-700 bg-slate-900 text-slate-400 hover:border-slate-500"
                                }`}
                              >
                                {selected ? <Check className="h-3 w-3 shrink-0" /> : <Plus className="h-3 w-3 shrink-0" />}
                                {c.name}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    {/* 3) 景别 / 机位 / 转场 / 声场 / 情绪弧线 / 声画桥接 */}
                    <div className="grid grid-cols-2 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">景别</label>
                        <select
                          value={shot.shot_scale || ""}
                          onChange={(e) => handlePatchShot(shot.id, { shot_scale: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {SHOT_SCALE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">机位角度</label>
                        <select
                          value={shot.camera_angle || ""}
                          onChange={(e) => handlePatchShot(shot.id, { camera_angle: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {CAMERA_ANGLE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">视线方向</label>
                        <select
                          value={shot.eyeline || ""}
                          onChange={(e) => handlePatchShot(shot.id, { eyeline: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {EYELINE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">切镜转场</label>
                        <select
                          value={shot.transition || ""}
                          onChange={(e) => handlePatchShot(shot.id, { transition: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {TRANSITION_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">人声声场</label>
                        <select
                          value={shot.voice_space || ""}
                          onChange={(e) => handlePatchShot(shot.id, { voice_space: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {VOICE_SPACE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">情绪弧线 (BGM)</label>
                        <select
                          value={shot.emotion || ""}
                          onChange={(e) => handlePatchShot(shot.id, { emotion: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {EMOTION_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">声画桥接 (J/L-Cut)</label>
                        <select
                          value={shot.audio_bridge || ""}
                          onChange={(e) => handlePatchShot(shot.id, { audio_bridge: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {AUDIO_BRIDGE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">双人同框说话方位</label>
                        <select
                          value={shot.speaker_side || ""}
                          onChange={(e) => handlePatchShot(shot.id, { speaker_side: e.target.value })}
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                        >
                          {SPEAKER_SIDE_OPTIONS.map(([val, label]) => (
                            <option key={val} value={val}>
                              {label}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    {/* 4) 表演情绪 / 音效 / 画面花字 */}
                    <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">表演情绪与动作指导</label>
                        <input
                          key={`act-${shot.id}-${shot.acting || ""}`}
                          defaultValue={shot.acting || ""}
                          onBlur={(e) => {
                            if (e.target.value !== (shot.acting || "")) {
                              handlePatchShot(shot.id, { acting: e.target.value });
                            }
                          }}
                          placeholder="如：压低嗓音冷笑、挑眉停顿"
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">环境音效 SFX</label>
                        <input
                          key={`sfx-${shot.id}-${shot.sfx || ""}`}
                          defaultValue={shot.sfx || ""}
                          onBlur={(e) => {
                            if (e.target.value !== (shot.sfx || "")) {
                              handlePatchShot(shot.id, { sfx: e.target.value });
                            }
                          }}
                          placeholder="如：筷子拍桌声、窗外雨声"
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">画面贴条/花字</label>
                        <input
                          key={`ov-${shot.id}-${shot.overlay_text || ""}`}
                          defaultValue={shot.overlay_text || ""}
                          onBlur={(e) => {
                            if (e.target.value !== (shot.overlay_text || "")) {
                              handlePatchShot(shot.id, { overlay_text: e.target.value });
                            }
                          }}
                          placeholder="如：三分钟后…"
                          className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
                        />
                      </div>
                    </div>

                    {/* 5) 连续性开关 */}
                    <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
                      <label className="inline-flex cursor-pointer items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={Boolean(shot.link_prev)}
                          onChange={(e) => handlePatchShot(shot.id, { link_prev: e.target.checked })}
                          className="h-3.5 w-3.5 shrink-0 rounded accent-blue-600"
                        />
                        <span>批量转动态自动承接上一镜尾帧 (link_prev)</span>
                      </label>
                      <label className="inline-flex cursor-pointer items-center gap-1.5">
                        <input
                          type="checkbox"
                          checked={Boolean(shot.lip_sync)}
                          onChange={(e) => handlePatchShot(shot.id, { lip_sync: e.target.checked })}
                          className="h-3.5 w-3.5 shrink-0 rounded accent-blue-600"
                        />
                        <span>渲染阶段启用对口型 (lip_sync)</span>
                      </label>
                    </div>
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* 新增分镜 */}
      {episode && (
        <button
          type="button"
          onClick={async () => {
            await studioApi.addShot(episode.id, {});
            await onRefreshAll();
          }}
          className="flex min-h-11 w-full items-center justify-center gap-1.5 rounded-xl border border-dashed border-slate-700 bg-slate-900/50 text-xs font-medium text-slate-300 transition hover:border-blue-500 hover:text-blue-300"
        >
          <Plus className="h-4 w-4" />
          新增一个分镜卡片
        </button>
      )}

      {compareShot && (
        <Suspense fallback={null}>
          <CandidateCompareModal
            shot={compareShot}
            onClose={() => setCompareShot(null)}
            onPick={async (sid, cid) => {
              await studioApi.pickCandidate(sid, cid);
              await onRefreshAll();
            }}
          />
        </Suspense>
      )}

      {showCompileModal && (
        <Suspense fallback={null}>
          <SeriesCompileModal
            project={project}
            open={showCompileModal}
            onClose={() => setShowCompileModal(false)}
            onUnauthorized={onUnauthorized}
          />
        </Suspense>
      )}

      {showPropModal && (
        <Suspense fallback={null}>
          <PropBibleModal
            project={project}
            open={showPropModal}
            onClose={() => setShowPropModal(false)}
            onUnauthorized={onUnauthorized}
          />
        </Suspense>
      )}

      {showRouteSpecModal && episode && (
        <Suspense fallback={null}>
          <StudioRouteAndSpecModal
            projectId={project.id}
            episodeId={episode.id}
            episodeTitle={episode.title}
            onClose={() => setShowRouteSpecModal(false)}
            onImported={onRefreshAll}
            onUnauthorized={onUnauthorized}
          />
        </Suspense>
      )}
    </div>
  );
}
