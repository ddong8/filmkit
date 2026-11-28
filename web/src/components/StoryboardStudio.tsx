import { useEffect, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  Film,
  Image as ImageIcon,
  Music,
  Play,
  Plus,
  Sparkles,
  Trash2,
  Type,
  Upload,
  Volume2,
  Wand2,
} from "lucide-react";
import { UnauthorizedError, type TaskItem } from "../api/client";
import {
  studioApi,
  type BgmItem,
  type Character,
  type Episode,
  type EpisodeDetail,
  type Project,
  type Shot,
} from "../api/studio";

interface Props {
  project: Project;
  episodes: Episode[];
  activeEpisodeId: string | null;
  detail: EpisodeDetail | null;
  onSelectEpisode: (eid: string) => void;
  onRefreshAll: () => Promise<void>;
  onRendered: (task: TaskItem) => void;
  onUnauthorized: () => void;
}

const MOTION_OPTIONS = [
  ["zoom_in", "缓慢推进"],
  ["zoom_in_handheld", "有机手持呼吸"],
  ["shock_zoom", "高潮震屏急推"],
  ["zoom_out", "缓慢拉远"],
  ["pan_left", "向左平移"],
  ["pan_right", "向右平移"],
  ["static", "静止画面"],
] as const;

export function StoryboardStudio({
  project,
  episodes,
  activeEpisodeId,
  detail,
  onSelectEpisode,
  onRefreshAll,
  onRendered,
  onUnauthorized,
}: Props) {
  const [showAiBox, setShowAiBox] = useState(true);
  const [storyText, setStoryText] = useState("");
  const [shotCount, setShotCount] = useState(6);
  const [aiBusy, setAiBusy] = useState(false);
  const [renderBusy, setRenderBusy] = useState(false);
  const [busyShotId, setBusyShotId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [audioMap, setAudioMap] = useState<Record<string, string>>({});
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [creatingEp, setCreatingEp] = useState(false);
  const [newEpTitle, setNewEpTitle] = useState("");
  const [styleDraft, setStyleDraft] = useState(project.style || "");
  const [bgmList, setBgmList] = useState<BgmItem[]>([]);
  const [bgmUploading, setBgmUploading] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ cur: number; total: number } | null>(null);
  const [serverBatch, setServerBatch] = useState<{
    running: boolean;
    mode: string;
    total: number;
    done: number;
    succeeded: number;
    failed: number;
    workers?: number;
    errors: string[];
  } | null>(null);
  const [bannerDraft, setBannerDraft] = useState(detail?.episode?.title_banner || "");

  const episode = detail?.episode || null;
  const shots = detail?.shots || [];
  const characters: Character[] = detail?.characters || [];
  const readyCount = shots.filter((s) => s.shot_type === "comfy" || Boolean(s.active_candidate)).length;
  const clipCount = shots.filter((s) => s.active_candidate?.kind === "clip").length;
  const missingShots = shots.filter((s) => s.shot_type !== "comfy" && !s.active_candidate);
  const totalDur = shots.reduce((acc, s) => acc + (Number(s.duration) || 0), 0);

  useEffect(() => {
    setBannerDraft(detail?.episode?.title_banner || "");
  }, [detail?.episode?.id, detail?.episode?.title_banner]);

  useEffect(() => {
    if (!episode?.id || !serverBatch?.running) return;
    const timer = setInterval(async () => {
      try {
        const res = await studioApi.getBatchStatus(episode.id);
        setServerBatch(res.batch);
        if (!res.batch.running) {
          await onRefreshAll();
          const modeName = res.batch.mode === "upscale" ? "1080P 批量超分" : "批量转动态";
          setNotice({
            text: `${modeName}结束：成功 ${res.batch.succeeded}/${res.batch.total}${
              res.batch.failed ? `，失败 ${res.batch.failed}` : ""
            }`,
            ok: res.batch.failed === 0,
          });
        }
      } catch {
        clearInterval(timer);
      }
    }, 2500);
    return () => clearInterval(timer);
  }, [episode?.id, serverBatch?.running, onRefreshAll]);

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

  async function handleBatchGenerateMissing() {
    if (missingShots.length === 0) {
      setNotice({ text: "所有分镜均已装配素材，无需批量补图", ok: true });
      return;
    }
    setNotice(null);
    let okCount = 0;
    for (let i = 0; i < missingShots.length; i++) {
      const s = missingShots[i];
      setBatchProgress({ cur: i + 1, total: missingShots.length });
      try {
        await studioApi.generateShotImages(s.id, 1);
        okCount += 1;
        await onRefreshAll();
      } catch (err) {
        if (err instanceof UnauthorizedError) {
          setBatchProgress(null);
          return onUnauthorized();
        }
        setBatchProgress(null);
        setNotice({
          text: `批量补图在第 ${i + 1}/${missingShots.length} 镜中止（已成功 ${okCount} 镜）：${
            err instanceof Error ? err.message : "生图失败"
          }`,
          ok: false,
        });
        return;
      }
    }
    setBatchProgress(null);
    setNotice({ text: `批量补图完成，共生成 ${okCount} 镜素材`, ok: true });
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
    setNotice({ text: "正在调用 Gemini 拆解分镜、角色与台词…", ok: true });
    try {
      const res = await studioApi.aiBreakdown(episode.id, text, shotCount);
      setNotice({
        text: `拆镜完成 (${res.model})：已生成 ${res.shots.length} 镜并同步 ${res.characters.length} 位角色`,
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
      const res = await studioApi.ttsPreviewShot(sid);
      setAudioMap((prev) => ({ ...prev, [sid]: res.url }));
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
    const nextVal = !episode.story_confirmed;
    setNotice(null);
    try {
      await studioApi.confirmStory(episode.id, nextVal);
      await onRefreshAll();
      setNotice({
        text: nextVal
          ? "已标记本集剧情确认无误，已解锁「一键 1080P 超分」与超分渲染"
          : "已撤销剧情确认，本集将重新锁定在剧情版模式（不自动超分）",
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "操作失败", ok: false });
    }
  }

  async function handleBatchAnimate() {
    if (!episode) return;
    setNotice(null);
    try {
      await studioApi.batchAnimate(episode.id, { force: false, chain_frames: true });
      const st = await studioApi.getBatchStatus(episode.id);
      setServerBatch(st.batch);
      setNotice({ text: "已启动后台批量转动态（576P 原生音画 + 自动声纹锁定）…", ok: true });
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
      setNotice({ text: err instanceof Error ? err.message : "启动批量超分失败", ok: false });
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
      {/* 顶部剧集控制条 */}
      <div className="min-w-0 rounded-xl border border-slate-800 bg-slate-900 p-3.5 md:p-4">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex w-full min-w-0 items-center gap-2 sm:w-auto sm:flex-1">
            <select
              value={activeEpisodeId || ""}
              onChange={(e) => onSelectEpisode(e.target.value)}
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm font-medium text-slate-100 sm:max-w-52"
            >
              {episodes.map((ep) => (
                <option key={ep.id} value={ep.id}>
                  {ep.title} ({ep.ready_count ?? 0}/{ep.shot_count ?? 0} 镜)
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => setCreatingEp((v) => !v)}
              className="inline-flex min-h-9 shrink-0 items-center gap-1 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500"
            >
              <Plus className="h-3.5 w-3.5 shrink-0" />
              新建剧集
            </button>
          </div>

          {episode && (
            <div className="grid w-full grid-cols-2 gap-2 [&>*]:min-w-0 sm:flex sm:w-auto sm:items-center">
              <select
                value={episode.aspect}
                onChange={async (e) => {
                  await studioApi.patchEpisode(episode.id, { aspect: e.target.value });
                  await onRefreshAll();
                }}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200 sm:w-auto"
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
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-200 sm:w-auto"
              >
                <option value="external">混合直出 (Flow + AI 图)</option>
                <option value="h3">ComfyUI MiniMax-H3</option>
                <option value="ltx25">ComfyUI LTX-2.5</option>
              </select>
            </div>
          )}

          <div className="grid w-full grid-cols-2 gap-2 sm:ml-auto sm:flex sm:w-auto sm:flex-wrap sm:items-center sm:justify-end">
            {episode && (
              <button
                type="button"
                onClick={handleConfirmStory}
                className={`inline-flex min-h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border px-2.5 py-2 text-xs font-medium transition sm:px-3 ${
                  episode.story_confirmed
                    ? "border-emerald-700 bg-emerald-950/60 text-emerald-300 hover:bg-emerald-900/50"
                    : "border-amber-700/70 bg-amber-950/30 text-amber-200 hover:border-amber-500"
                }`}
              >
                <Check className="h-3.5 w-3.5 shrink-0" />
                {episode.story_confirmed ? "已确认剧情" : "确认剧情"}
              </button>
            )}
            <button
              type="button"
              disabled={Boolean(serverBatch?.running) || !episode || readyCount === 0}
              onClick={handleBatchAnimate}
              className="inline-flex min-h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs font-medium text-slate-200 hover:border-blue-500 disabled:opacity-45 sm:px-3"
            >
              <Film className="h-3.5 w-3.5 shrink-0 text-blue-400" />
              {serverBatch?.running && serverBatch.mode === "animate"
                ? `动效 ${serverBatch.done}/${serverBatch.total}`
                : "批量转动态"}
            </button>
            <button
              type="button"
              disabled={Boolean(serverBatch?.running) || !episode?.story_confirmed || clipCount === 0}
              onClick={handleBatchUpscale}
              className="inline-flex min-h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-emerald-700/80 bg-emerald-950/40 px-2.5 py-2 text-xs font-medium text-emerald-200 hover:bg-emerald-900/50 disabled:opacity-40 sm:px-3"
            >
              <Sparkles className="h-3.5 w-3.5 shrink-0" />
              {serverBatch?.running && serverBatch.mode === "upscale"
                ? `超分 ${serverBatch.done}/${serverBatch.total}${serverBatch.workers && serverBatch.workers > 1 ? ` (${serverBatch.workers}路)` : ""}`
                : "1080P 超分"}
            </button>
            <button
              type="button"
              disabled={busyShotId === "sync-audio" || !episode || shots.length === 0}
              onClick={handleSyncAudioDurations}
              className="inline-flex min-h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs font-medium text-slate-200 hover:border-blue-500 disabled:opacity-45 sm:px-3"
            >
              <Volume2 className="h-3.5 w-3.5 shrink-0 text-blue-400" />
              {busyShotId === "sync-audio" ? "对齐配音中…" : "以声定画"}
            </button>
            <button
              type="button"
              disabled={renderBusy || !episode || shots.length === 0}
              onClick={handleRender}
              className="col-span-2 inline-flex min-h-10 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white shadow hover:bg-blue-500 disabled:opacity-45 sm:col-span-1"
            >
              <Play className="h-4 w-4 shrink-0" />
              {renderBusy ? "提交中…" : `一键合成成片 (${readyCount}/${shots.length})`}
            </button>
          </div>
        </div>

        {creatingEp && (
          <div className="mt-3 flex gap-2 border-t border-slate-800 pt-3">
            <input
              value={newEpTitle}
              onChange={(e) => setNewEpTitle(e.target.value)}
              placeholder={`第${episodes.length + 1}集：标题`}
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            />
            <button
              type="button"
              onClick={handleCreateEpisode}
              className="rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white"
            >
              创建
            </button>
          </div>
        )}

        {/* 商业级包装控制条: 交付规格 / ASS 字幕模板 / 片头标题卡 / BGM 与人声闪避 */}
        {episode && (
          <div className="mt-3 grid grid-cols-1 gap-2 border-t border-slate-800 pt-3 sm:grid-cols-2 lg:grid-cols-5">
            <select
              value={episode.export_profile || "standard"}
              onChange={async (e) => {
                await studioApi.patchEpisode(episode.id, {
                  export_profile: e.target.value as Episode["export_profile"],
                });
                await onRefreshAll();
              }}
              className="min-w-0 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
            >
              <option value="clean_film" className="bg-slate-900">纯净电影版（去说话人/无尾卡）</option>
              <option value="standard" className="bg-slate-900">标准花字短剧版</option>
            </select>

            <label className="flex min-w-0 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-400">
              <Type className="h-3.5 w-3.5 shrink-0 text-amber-400" />
              <select
                value={episode.subtitle_preset || "manga_gold"}
                onChange={async (e) => {
                  await studioApi.patchEpisode(episode.id, { subtitle_preset: e.target.value });
                  await onRefreshAll();
                }}
                className="min-w-0 flex-1 bg-transparent text-xs text-slate-200 outline-none"
                title="字幕花字样式模板"
              >
                <option value="manga_gold" className="bg-slate-900">国漫金边花字 (ASS)</option>
                <option value="cinema_sub" className="bg-slate-900">电影柔和白字 (ASS)</option>
                <option value="cyber_neon" className="bg-slate-900">都市霓虹花字 (ASS)</option>
                <option value="classic_srt" className="bg-slate-900">经典 SRT 字幕</option>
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
              placeholder="片头标题卡（可选，前 3 秒弹出）"
              className="min-w-0 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
            />

            <div className="flex min-w-0 items-center gap-1.5">
              <div className="flex min-w-0 flex-1 items-center gap-1.5 rounded-lg border border-slate-800 bg-slate-950 px-2 py-1.5">
                <Music className="h-3.5 w-3.5 shrink-0 text-blue-400" />
                <select
                  value={episode.bgm_path || ""}
                  onChange={async (e) => {
                    await studioApi.patchEpisode(episode.id, { bgm_path: e.target.value });
                    await onRefreshAll();
                  }}
                  className="min-w-0 flex-1 bg-transparent text-xs text-slate-200 outline-none"
                >
                  <option value="" className="bg-slate-900">无背景音乐 BGM</option>
                  {bgmList.map((b) => (
                    <option key={b.path} value={b.path} className="bg-slate-900">
                      {b.name}
                    </option>
                  ))}
                </select>
              </div>
              <label
                className="inline-flex shrink-0 cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500"
                title="上传 MP3/WAV 背景音乐到 BGM 库"
              >
                <Upload className="h-3.5 w-3.5" />
                {bgmUploading ? "…" : "BGM"}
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
            </div>

            <div className="flex min-w-0 items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs">
              <label
                className="inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-slate-300"
                title="对白说话时自动压低背景音乐音量（FFmpeg sidechaincompress）"
              >
                <input
                  type="checkbox"
                  checked={episode.duck_bgm !== false}
                  onChange={async (e) => {
                    await studioApi.patchEpisode(episode.id, { duck_bgm: e.target.checked });
                    await onRefreshAll();
                  }}
                  className="h-3.5 w-3.5 shrink-0 rounded accent-blue-500"
                />
                <span>BGM 闪避</span>
              </label>
              <button
                type="button"
                disabled={Boolean(batchProgress) || missingShots.length === 0}
                onClick={handleBatchGenerateMissing}
                className="inline-flex shrink-0 items-center gap-1 rounded bg-blue-600/20 px-2 py-0.5 text-[11px] font-medium text-blue-300 hover:bg-blue-600/30 disabled:opacity-40"
                title="对所有尚未装配素材的分镜顺序调用在线 AI 出图"
              >
                <Wand2 className="h-3 w-3" />
                {batchProgress
                  ? `${batchProgress.cur}/${batchProgress.total}`
                  : `批量补图(${missingShots.length})`}
              </button>
            </div>
          </div>
        )}

        {/* 就绪进度与全局提示 */}
        <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-slate-400">
          <span>
            素材进度 <strong className="text-slate-200">{readyCount}/{shots.length}</strong>
          </span>
          <span>
            预计总时长 <strong className="text-slate-200">{totalDur.toFixed(1)}s</strong>
          </span>
          <span>
            角色库 <strong className="text-slate-200">{characters.length} 人</strong>
          </span>
          <a
            href="https://labs.google/fx/tools/flow"
            target="_blank"
            rel="noopener noreferrer"
            className="ml-auto inline-flex items-center gap-1 text-blue-400 hover:text-blue-300"
          >
            Google Flow 网页端
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>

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
                value={storyText || episode?.story_text || ""}
                onChange={(e) => setStoryText(e.target.value)}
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
                onClick={handleBreakdown}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {aiBusy ? "Gemini 拆解中…" : "AI 拆解为分镜卡片"}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* 可视化时间轴概览条 */}
      {shots.length > 0 && (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
            <span>分镜时间轴概览（点击跳转）</span>
            <span>共 {shots.length} 镜 · {totalDur.toFixed(1)}s</span>
          </div>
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
                  <div className="text-[10px] opacity-80">{s.duration}s</div>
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
          const previewUrl = active ? `/api/assets?path=${encodeURIComponent(active.path)}` : null;
          const ttsUrl =
            audioMap[shot.id] ||
            (shot.tts_preview_path ? `/api/assets?path=${encodeURIComponent(shot.tts_preview_path)}` : null);

          return (
            <div
              id={`shot-card-${shot.id}`}
              key={shot.id}
              className="rounded-xl border border-slate-800 bg-slate-900 p-3.5 md:p-4"
            >
              {/* 卡片顶栏 */}
              <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-slate-800 pb-2.5">
                <span className="rounded-md bg-blue-600/20 px-2 py-0.5 text-xs font-bold text-blue-300">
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
                  <option value="clip">Veo 动态视频</option>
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
                    type="number"
                    step="0.5"
                    min="1"
                    max="20"
                    defaultValue={shot.duration}
                    onBlur={(e) => {
                      const v = Number(e.target.value);
                      if (v > 0 && v !== shot.duration) handlePatchShot(shot.id, { duration: v });
                    }}
                    className="w-14 rounded-md border border-slate-700 bg-slate-950 px-1.5 py-1 text-center text-xs text-slate-100"
                  />
                  s
                </label>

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
                        <span className="text-xs">尚未装配画面</span>
                      </div>
                    )}
                  </div>

                  {/* 多候选抽卡条 */}
                  {shot.candidates.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5 pb-1">
                      <span className="shrink-0 text-[11px] text-slate-500">候选({shot.candidates.length}):</span>
                      {shot.candidates.map((cand, cIdx) => {
                        const isPicked = active?.id === cand.id;
                        const cUrl = `/api/assets?path=${encodeURIComponent(cand.path)}`;
                        return (
                          <button
                            key={cand.id}
                            type="button"
                            onClick={async () => {
                              await studioApi.pickCandidate(shot.id, cand.id);
                              await onRefreshAll();
                            }}
                            className={`relative h-11 w-14 shrink-0 overflow-hidden rounded border transition ${
                              isPicked ? "border-blue-400 ring-2 ring-blue-500/40" : "border-slate-700 opacity-70 hover:opacity-100"
                            }`}
                            title={`候选 ${cIdx + 1} (${cand.source})`}
                          >
                            {cand.kind === "clip" ? (
                              <div className="flex h-full w-full items-center justify-center bg-slate-900 text-[10px] text-blue-300">
                                MP4 #{cIdx + 1}
                              </div>
                            ) : (
                              <img src={cUrl} alt="" className="h-full w-full object-cover" />
                            )}
                          </button>
                        );
                      })}
                    </div>
                  )}

                  {/* 画面操作按钮 */}
                  <div className="grid grid-cols-2 gap-1.5 sm:flex sm:flex-wrap">
                    <button
                      type="button"
                      disabled={busyShotId === shot.id}
                      onClick={() => handleGenerateShot(shot.id)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-lg bg-blue-600/20 px-2.5 py-1.5 text-xs font-medium text-blue-300 hover:bg-blue-600/30 disabled:opacity-50 sm:flex-1"
                    >
                      <Sparkles className="h-3.5 w-3.5 shrink-0" />
                      {busyShotId === shot.id ? "处理中…" : "AI 出图"}
                    </button>

                    <button
                      type="button"
                      disabled={
                        busyShotId === `i2v-${shot.id}` ||
                        !shot.candidates.some((c) => c.kind === "image")
                      }
                      onClick={() => handleAnimateShot(shot.id)}
                      className="inline-flex min-h-9 items-center justify-center gap-1 whitespace-nowrap rounded-lg border border-blue-700/70 bg-blue-950/40 px-2.5 py-1.5 text-xs font-medium text-blue-200 hover:bg-blue-900/50 disabled:opacity-40 sm:flex-1"
                    >
                      <Film className="h-3.5 w-3.5 shrink-0" />
                      {busyShotId === `i2v-${shot.id}` ? "生成视频…" : "转动态"}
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
    </div>
  );
}
