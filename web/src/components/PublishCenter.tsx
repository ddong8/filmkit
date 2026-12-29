import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Download,
  ExternalLink,
  KeyRound,
  Layers,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
} from "lucide-react";
import { UnauthorizedError } from "../api/client";
import {
  studioApi,
  type Episode,
  type EpisodePublishOverview,
  type PublishAgentInfo,
  type PublishCookieHealthResponse,
  type PublishJob,
  type PublishPlatformMeta,
} from "../api/studio";
import { OverseasDubPanel } from "./studio/OverseasDubPanel";

interface Props {
  projectId: string;
  projectName?: string;
  episodes: Episode[];
  activeEpisodeId: string | null;
  onSelectEpisode: (eid: string) => void;
  onUnauthorized: () => void;
}

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  prepared: { label: "待推送", cls: "border-slate-700 bg-slate-950 text-slate-300" },
  queued: { label: "排队中", cls: "border-blue-800 bg-blue-950/60 text-blue-300" },
  dispatched: { label: "代理执行中", cls: "border-blue-700 bg-blue-950/70 text-blue-200" },
  downloading: { label: "拉取素材", cls: "border-blue-800 bg-blue-950/60 text-blue-300" },
  uploading: { label: "上传填表中", cls: "border-blue-700 bg-blue-950/70 text-blue-200" },
  awaiting_user: { label: "需本机扫码/验证", cls: "border-amber-600 bg-amber-950/70 text-amber-200" },
  draft_saved: { label: "已存草稿", cls: "border-emerald-700 bg-emerald-950/60 text-emerald-300" },
  published: { label: "已发布", cls: "border-emerald-600 bg-emerald-950/80 text-emerald-200" },
  failed: { label: "失败", cls: "border-red-700 bg-red-950/60 text-red-300" },
};

const ACTIVE_STATES = new Set(["queued", "dispatched", "downloading", "uploading", "awaiting_user"]);

export function PublishCenter({
  projectId,
  projectName = "",
  episodes,
  activeEpisodeId,
  onSelectEpisode,
  onUnauthorized,
}: Props) {
  const [platforms, setPlatforms] = useState<PublishPlatformMeta[]>([]);
  const [agent, setAgent] = useState<PublishAgentInfo | null>(null);
  const [cookieHealth, setCookieHealth] = useState<PublishCookieHealthResponse | null>(null);
  const [overview, setOverview] = useState<EpisodePublishOverview | null>(null);
  const [selectedPlatforms, setSelectedPlatforms] = useState<string[]>([
    "weixin_channels",
    "douyin",
    "xiaohongshu",
    "kuaishou",
    "bilibili",
  ]);
  const [defaultMode, setDefaultMode] = useState<"draft" | "publish">("draft");
  const [collectionName, setCollectionName] = useState<string>(projectName);
  const [defaultAutoSubmit, setDefaultAutoSubmit] = useState<boolean>(false);
  const [seriesOpen, setSeriesOpen] = useState<boolean>(false);
  const [seriesStartAt, setSeriesStartAt] = useState<string>("");
  const [seriesIntervalHours, setSeriesIntervalHours] = useState<number>(24);
  const [seriesAutoDispatch, setSeriesAutoDispatch] = useState<boolean>(false);
  const [busy, setBusy] = useState<string>("");
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [draftEdits, setDraftEdits] = useState<
    Record<
      string,
      {
        title: string;
        description: string;
        tagsText: string;
        scheduled_at: string;
        collection_name: string;
        auto_submit: boolean;
        mode: "draft" | "publish";
      }
    >
  >({});

  useEffect(() => {
    setCollectionName(projectName);
  }, [projectName]);

  const loadAll = useCallback(async () => {
    try {
      const [platRes, healthRes, ovRes] = await Promise.all([
        studioApi.getPublishPlatforms(),
        studioApi.getPublishCookieHealth().catch(() => null),
        activeEpisodeId ? studioApi.getEpisodePublish(activeEpisodeId) : Promise.resolve(null),
      ]);
      setPlatforms(platRes.platforms);
      setAgent(platRes.agent);
      if (healthRes) setCookieHealth(healthRes);
      if (ovRes) {
        setOverview(ovRes);
        setDraftEdits((prev) => {
          const next = { ...prev };
          for (const j of ovRes.jobs) {
            if (!next[j.id]) {
              next[j.id] = {
                title: j.title,
                description: j.description,
                tagsText: (j.tags || []).join(" "),
                scheduled_at: j.scheduled_at || "",
                collection_name: j.collection_name || "",
                auto_submit: Boolean(j.auto_submit),
                mode: j.mode === "publish" ? "publish" : "draft",
              };
            }
          }
          return next;
        });
      } else {
        setOverview(null);
      }
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }, [activeEpisodeId, onUnauthorized]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // 有进行中的分发任务时自动轮询本机代理状态（依赖稳定 ID 串避免每 3s 重建定时器）
  const activeJobIdsKey = (overview?.jobs || [])
    .filter((j) => ACTIVE_STATES.has(j.status))
    .map((j) => j.id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!activeJobIdsKey) return;
    let cancelled = false;
    let inflight = false;
    const ids = activeJobIdsKey.split(",").filter(Boolean);
    const timer = setInterval(async () => {
      if (cancelled || inflight || document.hidden) return;
      inflight = true;
      try {
        await Promise.all(ids.map((jid) => studioApi.syncPublishJob(jid)));
        if (!cancelled) await loadAll();
      } catch {
        // ignore transient poll errors
      } finally {
        inflight = false;
      }
    }, 3000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [activeJobIdsKey, loadAll]);

  function togglePlatform(pid: string) {
    setSelectedPlatforms((prev) =>
      prev.includes(pid) ? prev.filter((x) => x !== pid) : [...prev, pid]
    );
  }

  async function handlePrepare(forceCopy = false) {
    if (!activeEpisodeId) return;
    if (selectedPlatforms.length === 0) {
      setNotice({ text: "请先至少勾选一个目标平台", ok: false });
      return;
    }
    setBusy("prepare");
    setNotice(null);
    try {
      const res = await studioApi.prepareEpisodePublish(activeEpisodeId, {
        platforms: selectedPlatforms,
        mode: defaultMode,
        force_copy: forceCopy,
        collection_name: collectionName.trim(),
        auto_submit: defaultMode === "publish" && defaultAutoSubmit,
      });
      setDraftEdits({});
      await loadAll();
      setNotice({
        text: `已生成 ${res.jobs.length} 个平台的差异化标题/封面与无损去重 MP4（独立 SHA-256），并打包可下载 ZIP`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "生成发布包失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  async function handleBatchSeriesSchedule() {
    if (!projectId) return;
    if (selectedPlatforms.length === 0) {
      setNotice({ text: "请先勾选目标发布平台", ok: false });
      return;
    }
    setBusy("series");
    setNotice(null);
    try {
      const isoStart = seriesStartAt ? new Date(seriesStartAt).toISOString() : "";
      const res = await studioApi.batchScheduleSeriesPublish(projectId, {
        platforms: selectedPlatforms,
        start_at: isoStart,
        interval_hours: seriesIntervalHours,
        mode: defaultMode,
        collection_name: collectionName.trim(),
        auto_submit: defaultMode === "publish" && defaultAutoSubmit,
        auto_dispatch: seriesAutoDispatch,
      });
      setDraftEdits({});
      await loadAll();
      setNotice({
        text: `整剧排期完成：已为 ${res.scheduled_episodes} 集生成 ${res.total_jobs} 条差异化任务${
          res.dispatched_count > 0 ? `，并自动入队 ${res.dispatched_count} 条` : ""
        }${res.skipped_episodes.length > 0 ? `（跳过未成片 ${res.skipped_episodes.length} 集）` : ""}`,
        ok: res.errors.length === 0,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "整剧排期失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  async function handleSaveJob(job: PublishJob) {
    const ed = draftEdits[job.id];
    if (!ed) return;
    setBusy(`save-${job.id}`);
    try {
      const tags = ed.tagsText
        .split(/[\s,，#]+/)
        .map((x) => x.trim())
        .filter(Boolean);
      const res = await studioApi.patchPublishJob(job.id, {
        title: ed.title,
        description: ed.description,
        tags,
        mode: ed.mode,
        scheduled_at: ed.scheduled_at,
        collection_name: ed.collection_name,
        auto_submit: ed.auto_submit,
      });
      if (res?.job) {
        setDraftEdits((prev) => ({
          ...prev,
          [res.job.id]: {
            title: res.job.title,
            description: res.job.description,
            tagsText: (res.job.tags || []).join(" "),
            scheduled_at: res.job.scheduled_at || "",
            collection_name: res.job.collection_name || "",
            auto_submit: Boolean(res.job.auto_submit),
            mode: res.job.mode === "publish" ? "publish" : "draft",
          },
        }));
      }
      await loadAll();
      setNotice({ text: "发布文案与定时设置已保存", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  async function handleDispatchOne(job: PublishJob, force = false) {
    setBusy(`dispatch-${job.id}`);
    setNotice(null);
    try {
      if (draftEdits[job.id]) {
        const ed = draftEdits[job.id];
        await studioApi.patchPublishJob(job.id, {
          title: ed.title,
          description: ed.description,
          tags: ed.tagsText.split(/[\s,，#]+/).map((x) => x.trim()).filter(Boolean),
          mode: ed.mode,
          scheduled_at: ed.scheduled_at,
          collection_name: ed.collection_name,
          auto_submit: ed.auto_submit,
        });
      }
      await studioApi.dispatchPublishJob(job.id, force);
      await loadAll();
      setNotice({ text: `已派发至本机 Mac 分发代理（${job.platform}）`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "推送失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  async function handleDispatchBatch() {
    if (!activeEpisodeId) return;
    setBusy("batch");
    setNotice(null);
    try {
      const res = await studioApi.dispatchBatchPublish(activeEpisodeId, {});
      await loadAll();
      setNotice({
        text: `批量推送已提交：成功派发 ${res.dispatched.length} 个平台${
          res.errors.length ? `，跳过/失败 ${res.errors.length} 个` : ""
        }`,
        ok: res.errors.length === 0,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "批量推送失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  async function handleTriggerLogin(platform: string) {
    setBusy(`login-${platform}`);
    setNotice(null);
    try {
      const res = await studioApi.triggerPublishLogin(platform);
      setNotice({ text: res.message || "已在本机拉起扫码登录窗口", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "触发登录失败", ok: false });
    } finally {
      setBusy("");
    }
  }

  const platMap = Object.fromEntries(platforms.map((p) => [p.id, p]));
  const preparedCount = (overview?.jobs || []).filter((j) => j.status === "prepared").length;

  return (
    <div className="space-y-4">
      {/* 1. 顶部剧集选择与本机分发代理状态 */}
      <div className="min-w-0 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={activeEpisodeId || ""}
            onChange={(e) => onSelectEpisode(e.target.value)}
            className="w-full min-w-0 max-w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm font-medium text-slate-100 sm:w-auto sm:min-w-[160px] sm:max-w-64 sm:flex-1"
          >
            {episodes.map((ep) => (
              <option key={ep.id} value={ep.id}>
                {ep.title}
              </option>
            ))}
          </select>

          <span
            className={`inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium break-words ${
              agent?.online
                ? "border-emerald-700 bg-emerald-950/60 text-emerald-300"
                : "border-amber-700/80 bg-amber-950/40 text-amber-200"
            }`}
          >
            <span className={`h-2 w-2 shrink-0 rounded-full ${agent?.online ? "bg-emerald-400" : "bg-amber-400"}`} />
            <span className="min-w-0 break-words">
              {agent?.online
                ? `本机 Mac 分发代理在线 (${agent.patchright ? "Patchright" : "Playwright"} · ${agent.chrome ? "Chrome" : "Chromium"}${agent.biliup ? " + biliup" : ""})`
                : "本机 Mac 分发代理未连接（仍可生成并下载全平台发布包）"}
            </span>
          </span>

          <button
            type="button"
            onClick={loadAll}
            className="ml-auto inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            刷新状态
          </button>
        </div>

        {!agent?.online && (
          <div className="mt-3 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs leading-relaxed text-slate-300 break-words">
            在你的 Mac 终端运行启动本机分发代理（登录 Cookie 仅留本机，不上云端）：
            <code className="ml-1.5 break-all rounded bg-slate-900 px-1.5 py-0.5 text-blue-300">
              python make_film.py publish-agent --tunnel
            </code>
            ，再把输出的加密隧道地址与 Token 填入「引擎设置 → 多平台分发代理」。
          </div>
        )}

        {cookieHealth && cookieHealth.warnings.length > 0 && (
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-amber-700/80 bg-amber-950/40 px-3 py-2 text-xs text-amber-200">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <div className="min-w-0 space-y-0.5">
              {cookieHealth.warnings.map((w, idx) => (
                <div key={idx}>{w}</div>
              ))}
            </div>
          </div>
        )}

        {/* 目标平台勾选与一键扫码登录 */}
        <div className="mt-3 border-t border-slate-800 pt-3">
          <div className="mb-2 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
            <span className="text-xs font-medium text-slate-300">选择目标分发平台（支持全平台 AI 声明、封面/话题自动填充与一键扫码续期）</span>
            <select
              value={defaultMode}
              onChange={(e) => {
                const nextM = e.target.value as "draft" | "publish";
                setDefaultMode(nextM);
                setDefaultAutoSubmit(nextM === "publish");
              }}
              className="w-full min-w-0 max-w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 sm:w-auto sm:max-w-xs"
            >
              <option value="draft">默认模式：自动上传填表存草稿（推荐最稳）</option>
              <option value="publish">默认模式：自动提交/定时发布</option>
            </select>
          </div>

          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {platforms.map((p) => {
              const checked = selectedPlatforms.includes(p.id);
              const logged = Boolean(p.agent_status?.logged_in);
              const health = p.agent_status?.cookie_health;
              const adapterText =
                p.adapter === "biliup"
                  ? "biliup 直传"
                  : p.adapter === "youtube_api"
                  ? "YouTube 官方 API"
                  : p.adapter === "tiktok_api"
                  ? "TikTok 官方 API v2"
                  : p.agent_status?.engine === "patchright"
                  ? "本机 Chrome (Patchright)"
                  : "本机可见 Chrome";
              return (
                <div
                  key={p.id}
                  className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs transition ${
                    checked
                      ? "border-blue-600/80 bg-blue-950/30 text-slate-100"
                      : "border-slate-800 bg-slate-950 text-slate-400"
                  }`}
                >
                  <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => togglePlatform(p.id)}
                      className="h-4 w-4 shrink-0 rounded accent-blue-600"
                    />
                    <div className="min-w-0">
                      <div className="flex items-center gap-1.5">
                        <span className="truncate font-medium text-slate-100">{p.name}</span>
                        {agent?.online && health === "expiring" && (
                          <span className="shrink-0 rounded bg-amber-950 px-1.5 py-0.5 text-[10px] text-amber-300">即将到期</span>
                        )}
                        {agent?.online && health === "expired" && (
                          <span className="shrink-0 rounded bg-red-950 px-1.5 py-0.5 text-[10px] text-red-300">已过期</span>
                        )}
                      </div>
                      <div className="truncate text-[11px] text-slate-400">
                        {adapterText}
                        {agent?.online ? (logged ? " · 已登录" : " · 未登录") : ""}
                      </div>
                    </div>
                  </label>
                  {agent?.online && (
                    <button
                      type="button"
                      disabled={busy === `login-${p.id}`}
                      onClick={() => handleTriggerLogin(p.id)}
                      className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-50"
                    >
                      <KeyRound className="h-3 w-3" />
                      {logged ? "重登" : "扫码登录"}
                    </button>
                  )}
                </div>
              );
            })}
          </div>

          {/* 自动化增强参数行（合集绑定 + 分级自动提交） */}
          <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs">
              <Layers className="h-3.5 w-3.5 shrink-0 text-blue-400" />
              <span className="shrink-0 text-slate-400">合集名</span>
              <input
                value={collectionName}
                onChange={(e) => setCollectionName(e.target.value)}
                placeholder="可选，如：调香室暗战"
                className="min-w-0 flex-1 bg-transparent text-slate-100 placeholder-slate-500 outline-none"
              />
            </div>
            <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={defaultMode === "publish" && defaultAutoSubmit}
                disabled={defaultMode !== "publish"}
                onChange={(e) => setDefaultAutoSubmit(e.target.checked)}
                className="h-4 w-4 shrink-0 rounded accent-blue-600"
              />
              <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
              <span className="min-w-0 truncate">
                无验证码/风控弹窗时自动点击提交（遇验证立即暂停交给你处理）
              </span>
            </label>
          </div>
        </div>

        {/* 主操作按钮 */}
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-3">
          <button
            type="button"
            disabled={busy === "prepare" || !activeEpisodeId || !overview?.video}
            onClick={() => handlePrepare(false)}
            className="inline-flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-45 sm:w-auto"
          >
            <Sparkles className="h-4 w-4 shrink-0" />
            {busy === "prepare" ? "生成中…" : "一键生成各平台差异化发布包"}
          </button>

          <button
            type="button"
            disabled={busy === "batch" || preparedCount === 0}
            onClick={handleDispatchBatch}
            className="inline-flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg border border-emerald-700 bg-emerald-950/60 px-4 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-900/60 disabled:opacity-40 sm:w-auto"
          >
            <Send className="h-4 w-4 shrink-0" />
            {busy === "batch" ? "推送中…" : `批量推送待发任务 (${preparedCount})`}
          </button>

          <button
            type="button"
            onClick={() => setSeriesOpen((v) => !v)}
            className={`inline-flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg border px-3.5 py-2 text-xs font-semibold sm:w-auto ${
              seriesOpen
                ? "border-blue-500 bg-blue-950/50 text-blue-200"
                : "border-slate-700 bg-slate-950 text-slate-200 hover:border-blue-500"
            }`}
          >
            <CalendarClock className="h-4 w-4 shrink-0 text-blue-400" />
            整剧定时排期连发 ({episodes.length} 集)
          </button>

          {overview?.has_zip && overview.zip_url && (
            <a
              href={overview.zip_url}
              className="inline-flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3.5 py-2 text-xs font-medium text-slate-200 hover:border-blue-500 sm:w-auto"
            >
              <Download className="h-4 w-4 shrink-0 text-blue-400" />
              下载全平台发布包 (.zip)
            </a>
          )}

          {overview?.video ? (
            <span className="w-full break-all text-xs text-slate-400 sm:ml-auto sm:w-auto">
              当前成片：{overview.video.name} ({(overview.video.size_bytes / 1024 / 1024).toFixed(1)} MB)
            </span>
          ) : (
            <span className="w-full text-xs text-amber-300 sm:ml-auto sm:w-auto">
              本集尚未渲染出成片 MP4，请先在「故事板工作室」点击一键合成成片
            </span>
          )}
        </div>

        {seriesOpen && (
          <div className="mt-3 space-y-3 rounded-lg border border-blue-900/70 bg-slate-950 p-3.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-slate-100">
                整剧一键错峰排期连发（按集数顺序为全部已成片剧集批量生成发布包）
              </span>
              <span className="text-[11px] text-slate-400">
                已勾选 {selectedPlatforms.length} 个平台 · 合并至合集「{collectionName || projectName || "默认"}」
              </span>
            </div>
            <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">第 1 集发布起始时间（留空自动 5 小时后整点起）</label>
                <input
                  type="datetime-local"
                  value={seriesStartAt}
                  onChange={(e) => setSeriesStartAt(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">每集错峰间隔（小时）</label>
                <select
                  value={seriesIntervalHours}
                  onChange={(e) => setSeriesIntervalHours(Number(e.target.value))}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value={0}>不定时（立即入草稿箱/发布）</option>
                  <option value={6}>每 6 小时发一集</option>
                  <option value={12}>每 12 小时发一集（早晚双更）</option>
                  <option value={24}>每 24 小时发一集（每日准点追更，推荐）</option>
                  <option value={48}>每 48 小时发一集</option>
                </select>
              </div>
              <div className="flex items-end">
                <label className="flex cursor-pointer items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-3 py-1.5 text-xs text-slate-200">
                  <input
                    type="checkbox"
                    checked={seriesAutoDispatch}
                    onChange={(e) => setSeriesAutoDispatch(e.target.checked)}
                    className="h-4 w-4 rounded accent-blue-600"
                  />
                  <span>生成后立即排入 Mac 分发队列</span>
                </label>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={busy === "series"}
                onClick={handleBatchSeriesSchedule}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-45"
              >
                <CalendarClock className="h-3.5 w-3.5" />
                {busy === "series" ? "正在为整剧批量生成与排期…" : "执行整剧一键排期"}
              </button>
              <span className="text-[11px] text-slate-400">
                支持抖音 / 视频号 / 小红书 / 快手 / B站 / YouTube 原生定时；TikTok 暂自动写入草稿或立即发布。
              </span>
            </div>
          </div>
        )}

        {notice && (
          <div
            className={`mt-2.5 rounded-lg border px-3 py-2 text-xs ${
              notice.ok
                ? "border-emerald-800 bg-emerald-950/40 text-emerald-300"
                : "border-red-800 bg-red-950/40 text-red-300"
            }`}
          >
            {notice.text}
          </div>
        )}
      </div>

      {/* 2. 各平台差异化发布卡片列表 */}
      {(overview?.jobs || []).length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-8 text-center text-xs text-slate-400">
          尚未为本集生成多平台发布包。勾选上方平台后点击「一键生成各平台差异化发布包」，系统将自动抽 3 张高清封面、生成各平台差异化文案，并用 FFmpeg 无损重封为各平台独立 SHA-256 文件。
        </div>
      ) : (
        <div className="space-y-3">
          {(overview?.jobs || []).map((job) => {
            const meta = platMap[job.platform];
            const badge = STATUS_BADGE[job.status] || STATUS_BADGE.prepared;
            const ed = draftEdits[job.id] || {
              title: job.title,
              description: job.description,
              tagsText: (job.tags || []).join(" "),
              scheduled_at: job.scheduled_at || "",
              collection_name: job.collection_name || "",
              auto_submit: Boolean(job.auto_submit),
              mode: job.mode,
            };
            return (
              <div key={job.id} className="rounded-xl border border-slate-800 bg-slate-900 p-4">
                <div className="mb-3 flex flex-wrap items-center gap-2 border-b border-slate-800 pb-2.5">
                  <span className="text-sm font-semibold text-slate-100">
                    {meta?.name || job.platform}
                  </span>
                  <span className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${badge.cls}`}>
                    {badge.label}
                  </span>
                  {job.video_sha256 && (
                    <span className="rounded bg-slate-950 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                      SHA256: {job.video_sha256.slice(0, 12)}
                    </span>
                  )}
                  {job.already_published && job.status === "prepared" && (
                    <span className="inline-flex items-center gap-1 rounded bg-amber-950/60 px-2 py-0.5 text-[11px] text-amber-300">
                      <AlertTriangle className="h-3 w-3" />
                      本平台已有推送记录
                    </span>
                  )}
                  {job.published_url && (
                    <a
                      href={job.published_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300"
                    >
                      打开后台
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                  <button
                    type="button"
                    onClick={async () => {
                      await studioApi.deletePublishJob(job.id);
                      await loadAll();
                    }}
                    className="ml-auto rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-red-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>

                <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
                  {/* 左侧封面选择 */}
                  <div className="min-w-0 space-y-2 lg:col-span-4">
                    <div className="aspect-video overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
                      {job.cover_path ? (
                        <img
                          src={`/api/assets?path=${encodeURIComponent(job.cover_path)}`}
                          alt=""
                          className="h-full w-full object-contain"
                        />
                      ) : (
                        <div className="flex h-full items-center justify-center text-xs text-slate-500">
                          无封面
                        </div>
                      )}
                    </div>
                    {(overview?.covers || []).length > 0 && (
                      <div className="flex flex-wrap gap-1.5 pb-1">
                        {overview?.covers.map((c) => {
                          const picked = job.cover_path === c.path;
                          return (
                            <button
                              key={c.path}
                              type="button"
                              onClick={async () => {
                                await studioApi.patchPublishJob(job.id, { cover_path: c.path });
                                await loadAll();
                              }}
                              className={`h-12 w-16 shrink-0 overflow-hidden rounded border ${
                                picked ? "border-blue-500 ring-2 ring-blue-500/40" : "border-slate-700 opacity-75"
                              }`}
                            >
                              <img src={c.url} alt="" className="h-full w-full object-cover" />
                            </button>
                          );
                        })}
                      </div>
                    )}
                  </div>

                  {/* 右侧差异化文案编辑与操作 */}
                  <div className="min-w-0 space-y-2.5 lg:col-span-8">
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <div className="min-w-0 sm:col-span-2">
                        <label className="mb-1 block text-[11px] text-slate-400">
                          标题（上限 {meta?.max_title ?? 30} 字）
                        </label>
                        <input
                          value={ed.title}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({ ...prev, [job.id]: { ...ed, title: e.target.value } }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">推送模式</label>
                        <select
                          value={ed.mode}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({
                              ...prev,
                              [job.id]: { ...ed, mode: e.target.value as "draft" | "publish" },
                            }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                        >
                          <option value="draft">存草稿箱/预览确认</option>
                          <option value="publish">直接/定时发布</option>
                        </select>
                      </div>
                    </div>

                    <div>
                      <label className="mb-1 block text-[11px] text-slate-400">平台专属简介</label>
                      <textarea
                        rows={2}
                        value={ed.description}
                        onChange={(e) =>
                          setDraftEdits((prev) => ({ ...prev, [job.id]: { ...ed, description: e.target.value } }))
                        }
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                      />
                    </div>

                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">
                          话题标签（空格分隔，上限 {meta?.max_tags ?? 5} 个）
                        </label>
                        <input
                          value={ed.tagsText}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({ ...prev, [job.id]: { ...ed, tagsText: e.target.value } }))
                          }
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">定时发布（可选 ISO 时间，留空即刻）</label>
                        <input
                          value={ed.scheduled_at}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({ ...prev, [job.id]: { ...ed, scheduled_at: e.target.value } }))
                          }
                          placeholder="2026-12-28T18:00:00+08:00"
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                        />
                      </div>
                      <div>
                        <label className="mb-1 block text-[11px] text-slate-400">关联平台合集（可选）</label>
                        <input
                          value={ed.collection_name}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({
                              ...prev,
                              [job.id]: { ...ed, collection_name: e.target.value },
                            }))
                          }
                          placeholder="如：调香室暗战"
                          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                        />
                      </div>
                    </div>

                    {ed.mode === "publish" && (
                      <label className="flex cursor-pointer items-center gap-2 text-[11px] text-slate-300">
                        <input
                          type="checkbox"
                          checked={ed.auto_submit}
                          onChange={(e) =>
                            setDraftEdits((prev) => ({
                              ...prev,
                              [job.id]: { ...ed, auto_submit: e.target.checked },
                            }))
                          }
                          className="h-3.5 w-3.5 rounded accent-blue-600"
                        />
                        <span>自动提交发布（无验证码弹窗时直接点击发表/发布；不勾选则填完表暂停等你最后一眼确认）</span>
                      </label>
                    )}

                    <div className="flex flex-wrap items-center gap-2 pt-1">
                      <button
                        type="button"
                        disabled={busy === `save-${job.id}`}
                        onClick={() => handleSaveJob(job)}
                        className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500"
                      >
                        保存文案
                      </button>
                      <button
                        type="button"
                        disabled={busy === `dispatch-${job.id}`}
                        onClick={() => handleDispatchOne(job, Boolean(job.already_published))}
                        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-40"
                      >
                        <Send className="h-3.5 w-3.5" />
                        {busy === `dispatch-${job.id}`
                          ? "派发中…"
                          : job.status === "failed"
                          ? "重试推送"
                          : "推送到本平台"}
                      </button>
                      {["queued", "dispatched", "downloading", "uploading", "awaiting_user"].includes(job.status) && (
                        <button
                          type="button"
                          disabled={busy === `sync-${job.id}`}
                          onClick={async () => {
                            setBusy(`sync-${job.id}`);
                            setNotice(null);
                            try {
                              const r = await studioApi.syncPublishJob(job.id);
                              await loadAll();
                              setNotice(
                                r.sync_error
                                  ? { text: `同步提示：${r.sync_error}`, ok: false }
                                  : { text: `${meta?.name || job.platform} 状态已同步 (${r.job.status})`, ok: true }
                              );
                            } catch (err) {
                              if (err instanceof UnauthorizedError) return onUnauthorized();
                              setNotice({ text: err instanceof Error ? err.message : "同步失败", ok: false });
                            } finally {
                              setBusy("");
                            }
                          }}
                          className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-40"
                        >
                          <RefreshCw className={`h-3.5 w-3.5 ${busy === `sync-${job.id}` ? "animate-spin" : ""}`} />
                          同步状态
                        </button>
                      )}
                      {job.status === "awaiting_user" && (
                        <button
                          type="button"
                          disabled={busy === `confirm-${job.id}`}
                          onClick={async () => {
                            setBusy(`confirm-${job.id}`);
                            setNotice(null);
                            try {
                              await studioApi.confirmPublishJob(job.id);
                              await loadAll();
                              setNotice({ text: "已通知本机代理继续执行", ok: true });
                            } catch (err) {
                              if (err instanceof UnauthorizedError) return onUnauthorized();
                              setNotice({ text: err instanceof Error ? err.message : "确认失败", ok: false });
                            } finally {
                              setBusy("");
                            }
                          }}
                          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-40"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          已在 Chrome 完成扫码/验证，继续
                        </button>
                      )}
                    </div>

                    {job.error && (
                      <div className="rounded-lg border border-red-800 bg-red-950/40 px-2.5 py-1.5 text-[11px] text-red-300">
                        {job.error}
                      </div>
                    )}
                    {job.logs && job.logs.length > 0 && (
                      <div className="max-h-24 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-[11px] text-slate-400">
                        {job.logs.slice(-6).map((ln, i) => (
                          <div key={i}>{ln}</div>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {activeEpisodeId && (
        <OverseasDubPanel episodeId={activeEpisodeId} onUnauthorized={onUnauthorized} />
      )}
    </div>
  );
}
