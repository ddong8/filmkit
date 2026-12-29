import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BarChart3,
  Clapperboard,
  Film,
  FolderPlus,
  LayoutGrid,
  LogOut,
  Pencil,
  Play,
  Send,
  Settings,
  Trash2,
  Users,
} from "lucide-react";
import { api, UnauthorizedError, type TaskItem } from "./api/client";
import { fetchPublicCatalog, readCachedPublicCatalog, type PublicCatalog, type PublicDrama } from "./api/public";
import {
  isVolcArkVideoSettings,
  studioApi,
  type Character,
  type Episode,
  type EpisodeDetail,
  type PresetInfo,
  type Project,
  type SceneAsset,
  type VoiceOption,
} from "./api/studio";
import { LoginModal } from "./components/LoginModal";
import { CinemaHome } from "./components/theater/CinemaHome";
import { loadWatchHistory, type WatchProgressEntry } from "./components/theater/watchHistory";

const TheaterPlayer = lazy(() =>
  import("./components/theater/TheaterPlayer").then((m) => ({ default: m.TheaterPlayer }))
);
const ComputeControlBar = lazy(() => import("./components/ComputeControlBar").then(m => ({ default: m.ComputeControlBar })));
const StoryboardStudio = lazy(() => import("./components/StoryboardStudio").then(m => ({ default: m.StoryboardStudio })));
const TaskDetailPanel = lazy(() => import("./components/TaskDetailPanel").then(m => ({ default: m.TaskDetailPanel })));
const TaskQueuePanel = lazy(() => import("./components/TaskQueuePanel").then(m => ({ default: m.TaskQueuePanel })));
const AnalyticsView = lazy(() => import("./components/AnalyticsView").then(m => ({ default: m.AnalyticsView })));
const CharacterBible = lazy(() => import("./components/CharacterBible").then(m => ({ default: m.CharacterBible })));
const PublishCenter = lazy(() => import("./components/PublishCenter").then(m => ({ default: m.PublishCenter })));
const SettingsView = lazy(() => import("./components/SettingsView").then(m => ({ default: m.SettingsView })));

type NavKey = "studio" | "characters" | "theater" | "publish" | "analytics" | "settings";

type AppRoute =
  | { mode: "home" }
  | { mode: "drama"; dramaSlug: string }
  | { mode: "watch"; episodeId: string }
  | { mode: "studio" };

function parseAppRoute(pathname: string): AppRoute {
  const clean = (pathname || "/").replace(/\/+$/, "") || "/";
  if (clean === "/studio" || clean.startsWith("/studio/")) {
    return { mode: "studio" };
  }
  if (clean.startsWith("/watch/")) {
    const eid = decodeURIComponent(clean.slice("/watch/".length).split("/")[0] || "");
    if (eid) return { mode: "watch", episodeId: eid };
  }
  if (clean.startsWith("/drama/")) {
    const slug = decodeURIComponent(clean.slice("/drama/".length).split("/")[0] || "");
    if (slug) return { mode: "drama", dramaSlug: slug };
  }
  return { mode: "home" };
}

export function App() {
  const [route, setRoute] = useState<AppRoute>(() => parseAppRoute(window.location.pathname));

  // 公开放映目录与本地观影记录（优先秒出本地缓存，再静默拉取最新剧集，网络瞬断不闪红屏）
  const [catalog, setCatalog] = useState<PublicCatalog | null>(() => readCachedPublicCatalog());
  const [catalogLoading, setCatalogLoading] = useState(false);
  const [catalogError, setCatalogError] = useState("");
  const [watchHistory, setWatchHistory] = useState<WatchProgressEntry[]>(() => loadWatchHistory());

  const [authChecked, setAuthChecked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);

  const [nav, setNav] = useState<NavKey>("studio");
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjId, setActiveProjId] = useState<string | null>(null);
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [activeEpId, setActiveEpId] = useState<string | null>(null);
  const [epDetail, setEpDetail] = useState<EpisodeDetail | null>(null);
  const [fallbackChars, setFallbackChars] = useState<Character[]>([]);
  const [fallbackScenes, setFallbackScenes] = useState<SceneAsset[]>([]);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [presets, setPresets] = useState<Record<string, PresetInfo>>({});
  const [videoI2vEngine, setVideoI2vEngine] = useState<"auto" | "comfy_h3" | "comfy_ltx25" | "comfy_wan22" | "gemini_omni" | "openai_compat">("comfy_h3");
  const [isVolcArkVideo, setIsVolcArkVideo] = useState(false);

  const [creatingProj, setCreatingProj] = useState(false);
  const [newProjName, setNewProjName] = useState("");
  const [newProjPreset, setNewProjPreset] = useState("chinese_viral_skit");
  const [newProjAspect, setNewProjAspect] = useState("vertical");

  const [editingProj, setEditingProj] = useState(false);
  const [editProjName, setEditProjName] = useState("");
  const [editProjPreset, setEditProjPreset] = useState("chinese_viral_skit");
  const [editProjVisibility, setEditProjVisibility] = useState<"team" | "private">("team");
  const [applyPresetStyle, setApplyPresetStyle] = useState(false);
  const [confirmDeleteProj, setConfirmDeleteProj] = useState(false);
  const [projNotice, setProjNotice] = useState<string>("");

  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [selectedTask, setSelectedTask] = useState<TaskItem | null>(null);
  const [logs, setLogs] = useState<string[]>([]);

  const isStudioRoute = route.mode === "studio";

  const navigate = useCallback((path: string, { replace = false } = {}) => {
    const nextRoute = parseAppRoute(path);
    if (window.location.pathname !== path) {
      if (replace) {
        window.history.replaceState({}, "", path);
      } else {
        window.history.pushState({}, "", path);
      }
    }
    setRoute(nextRoute);
    if (!replace) {
      window.scrollTo({ top: 0 });
    }
  }, []);

  useEffect(() => {
    const onPopState = () => setRoute(parseAppRoute(window.location.pathname));
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const loadPublicCatalog = useCallback(async () => {
    setCatalogLoading(true);
    setCatalogError("");
    try {
      const data = await fetchPublicCatalog();
      setCatalog(data);
    } catch (err) {
      // 若本地已有有效目录快照，则保持页面可用不弹错误屏；仅在完全无数据时展示可重试提示
      setCatalog((cur) => {
        if (!cur) {
          setCatalogError(err instanceof Error ? err.message : "加载放映目录失败");
        }
        return cur;
      });
    } finally {
      setCatalogLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isStudioRoute) {
      loadPublicCatalog();
    }
  }, [isStudioRoute, loadPublicCatalog]);

  const handleUnauthorized = useCallback(() => setAuthenticated(false), []);

  const refreshTasks = useCallback(async () => {
    try {
      const { tasks: list } = await api.listTasks();
      setTasks(list);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }, [handleUnauthorized]);

  const loadSeqRef = useRef(0);
  const epSeqRef = useRef(0);
  const tasksBusyRef = useRef(false);

  const loadStudio = useCallback(
    async (preferProjId?: string | null, preferEpId?: string | null) => {
      const seq = ++loadSeqRef.current;
      try {
        const [{ projects: plist }, { voices: vlist }, presetRes, settingsRes] = await Promise.all([
          studioApi.listProjects(),
          studioApi.listVoices(),
          studioApi.listPresets().catch(() => ({ presets: {} as Record<string, PresetInfo> })),
          studioApi.getSettings().catch(() => null),
        ]);
        if (seq !== loadSeqRef.current) return;
        setProjects(plist);
        setVoices(vlist);
        if (settingsRes?.settings?.video_i2v_engine) {
          setVideoI2vEngine(settingsRes.settings.video_i2v_engine);
        }
        setIsVolcArkVideo(isVolcArkVideoSettings(settingsRes?.settings));
        if (presetRes.presets && Object.keys(presetRes.presets).length > 0) {
          setPresets(presetRes.presets);
        }
        const pid =
          (preferProjId && plist.some((p) => p.id === preferProjId) ? preferProjId : null) ||
          (activeProjId && plist.some((p) => p.id === activeProjId) ? activeProjId : null) ||
          plist[0]?.id ||
          null;
        setActiveProjId(pid);
        if (!pid) {
          setEpisodes([]);
          setActiveEpId(null);
          setEpDetail(null);
          setFallbackChars([]);
          setFallbackScenes([]);
          return;
        }
        const { episodes: elist } = await studioApi.listEpisodes(pid);
        if (seq !== loadSeqRef.current) return;
        setEpisodes(elist);
        const eid =
          (preferEpId && elist.some((e) => e.id === preferEpId) ? preferEpId : null) ||
          (activeEpId && elist.some((e) => e.id === activeEpId) ? activeEpId : null) ||
          elist[0]?.id ||
          null;
        setActiveEpId(eid);
        if (eid) {
          const epSeq = ++epSeqRef.current;
          const det = await studioApi.getEpisode(eid);
          if (seq !== loadSeqRef.current || epSeq !== epSeqRef.current) return;
          setEpDetail(det);
          setFallbackChars(det.characters || []);
          setFallbackScenes(det.scenes || []);
        } else {
          setEpDetail(null);
          const [chRes, scRes] = await Promise.all([
            studioApi.listCharacters(pid).catch(() => ({ characters: [] as Character[] })),
            studioApi.listScenes(pid).catch(() => ({ scenes: [] as SceneAsset[] })),
          ]);
          if (seq !== loadSeqRef.current) return;
          setFallbackChars(chRes.characters || []);
          setFallbackScenes(scRes.scenes || []);
        }
      } catch (err) {
        if (err instanceof UnauthorizedError) handleUnauthorized();
      }
    },
    [activeProjId, activeEpId, handleUnauthorized]
  );

  useEffect(() => {
    if (!isStudioRoute) return;
    api
      .authStatus()
      .then((st) => {
        setAuthRequired(st.auth_required);
        setAuthenticated(!st.auth_required || st.authenticated);
      })
      .catch(() => setAuthenticated(true))
      .finally(() => setAuthChecked(true));
  }, [isStudioRoute]);

  useEffect(() => {
    if (!isStudioRoute || !authenticated) return;
    loadStudio();
    refreshTasks();
    const timer = setInterval(() => {
      if (document.hidden || tasksBusyRef.current) return;
      tasksBusyRef.current = true;
      refreshTasks().finally(() => {
        tasksBusyRef.current = false;
      });
    }, 4000);
    return () => clearInterval(timer);
  }, [isStudioRoute, authenticated]); // eslint-disable-line react-hooks/exhaustive-deps

  const selectTask = useCallback(
    async (id: string) => {
      setSelectedTaskId(id);
      setNav("theater");
      try {
        setSelectedTask(await api.getTask(id));
      } catch (err) {
        if (err instanceof UnauthorizedError) handleUnauthorized();
      }
    },
    [handleUnauthorized]
  );

  useEffect(() => {
    if (!isStudioRoute || !authenticated || !selectedTaskId) return;
    setLogs([]);
    let stopped = false;
    let lastSeq = 0;
    let retryCount = 0;
    let es: EventSource | null = null;
    let timer: number | null = null;

    const connect = () => {
      if (stopped) return;
      const qs = `id=${encodeURIComponent(selectedTaskId)}&after=${lastSeq}`;
      const stream = new EventSource(`/api/log?${qs}`);
      es = stream;
      stream.onopen = () => {
        retryCount = 0;
      };
      stream.onmessage = (ev) => {
        if (stopped) return;
        if (ev.data === "__DONE__") {
          stopped = true;
          stream.close();
          refreshTasks();
          api.getTask(selectedTaskId).then(setSelectedTask).catch(() => {});
          return;
        }
        const evId = Number(ev.lastEventId);
        if (Number.isFinite(evId) && evId > lastSeq) {
          lastSeq = evId;
        } else {
          lastSeq += 1;
        }
        setLogs((prev) => (prev.length >= 2000 ? [...prev.slice(-1999), ev.data] : [...prev, ev.data]));
      };
      stream.onerror = () => {
        stream.close();
        if (stopped || retryCount >= 5) return;
        const delayMs = Math.min(15000, 1500 * Math.pow(2, retryCount));
        retryCount += 1;
        timer = window.setTimeout(connect, delayMs);
      };
    };

    connect();
    return () => {
      stopped = true;
      if (timer !== null) window.clearTimeout(timer);
      if (es) es.close();
    };
  }, [isStudioRoute, authenticated, selectedTaskId, refreshTasks]);

  async function handleCreateProject() {
    if (!newProjName.trim()) return;
    setProjNotice("");
    try {
      const res = await studioApi.createProject({
        name: newProjName.trim(),
        preset: newProjPreset,
        aspect: newProjAspect,
      });
      setNewProjName("");
      setCreatingProj(false);
      await loadStudio(res.project.id, res.default_episode.id);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
      else setProjNotice(err instanceof Error ? err.message : "创建项目失败");
    }
  }

  function openEditProject() {
    const cur = projects.find((p) => p.id === activeProjId);
    if (!cur) return;
    setCreatingProj(false);
    setConfirmDeleteProj(false);
    setProjNotice("");
    setEditProjName(cur.name);
    setEditProjPreset(cur.preset || "chinese_viral_skit");
    setEditProjVisibility(cur.visibility === "private" ? "private" : "team");
    setApplyPresetStyle(false);
    setEditingProj((v) => !v);
  }

  async function handleSaveProject() {
    if (!activeProjId || !editProjName.trim()) return;
    setProjNotice("");
    try {
      await studioApi.patchProject(activeProjId, {
        name: editProjName.trim(),
        preset: editProjPreset,
        visibility: editProjVisibility,
        apply_preset_style: applyPresetStyle,
      });
      setEditingProj(false);
      await loadStudio(activeProjId, activeEpId);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
      else setProjNotice(err instanceof Error ? err.message : "保存项目失败");
    }
  }

  async function handleDeleteProject() {
    if (!activeProjId) return;
    setProjNotice("");
    try {
      await studioApi.deleteProject(activeProjId);
      setEditingProj(false);
      setConfirmDeleteProj(false);
      setActiveProjId(null);
      setActiveEpId(null);
      await loadStudio(null, null);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
      else setProjNotice(err instanceof Error ? err.message : "删除项目失败");
    }
  }

  async function handleSelectProject(pid: string) {
    setActiveProjId(pid);
    setActiveEpId(null);
    await loadStudio(pid, null);
  }

  async function handleSelectEpisode(eid: string) {
    setActiveEpId(eid);
    const seq = ++epSeqRef.current;
    try {
      const det = await studioApi.getEpisode(eid);
      if (seq !== epSeqRef.current) return;
      setEpDetail(det);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  async function handleTaskAction(action: "cancel" | "retry" | "delete") {
    if (!selectedTaskId) return;
    try {
      await api.actionTask(selectedTaskId, action);
      if (action === "delete") {
        setSelectedTaskId(null);
        setSelectedTask(null);
        setLogs([]);
      } else {
        setSelectedTask(await api.getTask(selectedTaskId));
      }
      refreshTasks();
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  const activeProject = projects.find((p) => p.id === activeProjId) || null;
  const runningCount = tasks.filter((t) => t.status === "running" || t.status === "queued").length;

  const navItems: Array<{
    key: NavKey;
    label: string;
    shortLabel: string;
    group: "produce" | "operate";
    icon: typeof LayoutGrid;
    badge?: number;
  }> = [
    { key: "studio", label: "故事板工作室", shortLabel: "故事板", group: "produce", icon: LayoutGrid },
    {
      key: "characters",
      label: "角色与场景库",
      shortLabel: "资产",
      group: "produce",
      icon: Users,
      badge: ((epDetail?.characters ?? fallbackChars).length || 0) + ((epDetail?.scenes ?? fallbackScenes).length || 0),
    },
    { key: "theater", label: "渲染与成片", shortLabel: "成片", group: "produce", icon: Film, badge: runningCount > 0 ? runningCount : undefined },
    { key: "publish", label: "多平台分发", shortLabel: "分发", group: "operate", icon: Send },
    { key: "analytics", label: "数据与成本", shortLabel: "数据", group: "operate", icon: BarChart3 },
    { key: "settings", label: "引擎设置", shortLabel: "设置", group: "operate", icon: Settings },
  ];

  const activeWatchTarget = useMemo<{ drama: PublicDrama; episodeId?: string } | null>(() => {
    const list = catalog?.dramas ?? [];
    if (!list.length) return null;
    if (route.mode === "watch") {
      for (const d of list) {
        if (d.episodes.some((e) => e.id === route.episodeId)) {
          return { drama: d, episodeId: route.episodeId };
        }
      }
      return null;
    }
    if (route.mode === "drama") {
      const found = list.find((d) => d.slug === route.dramaSlug || d.id === route.dramaSlug);
      return found ? { drama: found, episodeId: found.featured_episode_id } : null;
    }
    return null;
  }, [catalog, route]);

  const handleOpenWatch = useCallback(
    (drama: PublicDrama, episodeId?: string) => {
      const targetEid = episodeId || drama.featured_episode_id || drama.episodes[0]?.id;
      if (targetEid) {
        navigate(`/watch/${encodeURIComponent(targetEid)}`);
      } else {
        navigate(`/drama/${encodeURIComponent(drama.slug)}`);
      }
    },
    [navigate]
  );

  // 公开放映前厅（主页与沉浸播放器，免登录直达）
  if (!isStudioRoute) {
    if (route.mode === "watch" || route.mode === "drama") {
      if (activeWatchTarget) {
        return (
          <Suspense
            fallback={
              <div className="flex min-h-[100dvh] items-center justify-center bg-[#08080B] text-sm text-[#9A9AA8]">
                正在进入放映厅…
              </div>
            }
          >
            <TheaterPlayer
              drama={activeWatchTarget.drama}
              initialEpisodeId={activeWatchTarget.episodeId}
              allDramas={catalog?.dramas ?? []}
              history={watchHistory}
              onProgressUpdated={setWatchHistory}
              onBackHome={() => navigate("/")}
              onSwitchDrama={handleOpenWatch}
              onEpisodeUrlChange={(eid) => navigate(`/watch/${encodeURIComponent(eid)}`, { replace: true })}
              onOpenStudio={() => navigate("/studio")}
            />
          </Suspense>
        );
      }
      if (catalogLoading || (!catalog && !catalogError)) {
        return (
          <div className="flex min-h-[100dvh] items-center justify-center bg-[#08080B] text-sm text-[#9A9AA8]">
            正在进入放映厅…
          </div>
        );
      }
      return (
        <div className="flex min-h-[100dvh] flex-col items-center justify-center gap-4 bg-[#08080B] px-6 text-center text-[#F6F4EF]">
          <p className="text-base font-medium">该短剧不存在或暂未公开上映</p>
          <button
            type="button"
            onClick={() => navigate("/")}
            className="rounded-md bg-[#E12D39] px-5 py-2 text-sm font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
          >
            返回放映主页
          </button>
        </div>
      );
    }

    return (
      <CinemaHome
        catalog={catalog}
        loading={catalogLoading}
        error={catalogError}
        history={watchHistory}
        onHistoryCleared={() => setWatchHistory([])}
        onWatchDrama={handleOpenWatch}
        onOpenStudio={() => navigate("/studio")}
        onRetry={loadPublicCatalog}
      />
    );
  }

  if (!authChecked) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-[#0A0A0D] text-sm text-[#9A9AA8]">
        正在校验制作中心权限…
      </div>
    );
  }

  if (authRequired && !authenticated) {
    return (
      <div className="min-h-[100dvh] w-full bg-[#0A0A0D] text-[#F6F4EF]">
        <LoginModal
          onLogin={async (pw, uname) => {
            await api.login(pw, uname || "");
            setAuthenticated(true);
          }}
          onBackHome={() => navigate("/")}
        />
      </div>
    );
  }

  return (
    <div className="studio-shell min-h-[100dvh] w-full overflow-x-clip bg-[#0A0A0D] pb-[env(safe-area-inset-bottom)] text-[#F6F4EF]">
      {/* 顶部栏（单行精致架构，对齐主流 Agent 工作台） */}
      <header className="border-b border-[#1E1E28] bg-[#0D0D12]/95 px-3 py-2.5 lg:sticky lg:top-0 lg:z-20 lg:px-5 lg:backdrop-blur">
        <div className="mx-auto flex max-w-[1600px] flex-wrap items-center gap-2.5">
          <div className="flex min-w-0 items-center gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-[#E12D39] text-white">
              <Clapperboard className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-[14px] font-semibold leading-tight text-[#F6F4EF]">原帧影视 · 制作中心</h1>
              <p className="hidden text-[11px] text-[#7F7F8E] sm:block">AI 短剧导演、分镜与全链路出片工作台</p>
            </div>
            <a
              href="/"
              onClick={(e) => {
                e.preventDefault();
                navigate("/");
              }}
              className="ml-1 inline-flex min-h-8 shrink-0 items-center gap-1.5 rounded-md border border-[#272734] bg-[#15151E] px-2.5 py-1 text-xs font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#46465C] hover:text-[#F6F4EF]"
            >
              <Play className="h-3 w-3 fill-current text-[#E12D39]" />
              <span>放映主页</span>
            </a>
          </div>

          <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:ml-auto sm:w-auto sm:justify-end">
            <Suspense fallback={null}>
              <ComputeControlBar
                authenticated={authenticated}
                onUnauthorized={handleUnauthorized}
              />
            </Suspense>

            <select
              value={activeProjId || ""}
              onChange={(e) => handleSelectProject(e.target.value)}
              aria-label="切换短剧项目"
              className="min-w-0 flex-1 rounded-md border border-[#282836] bg-[#14141D] px-2.5 py-1.5 text-xs font-medium text-[#F6F4EF] outline-none transition-colors duration-150 focus:border-[#525268] sm:max-w-56 sm:flex-initial"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id} className="bg-[#121218]">
                  {p.name}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => {
                setEditingProj(false);
                setCreatingProj((v) => !v);
              }}
              className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#282836] bg-[#14141D] px-2.5 py-1 text-xs text-[#D4D2CC] transition-colors duration-150 hover:border-[#4A4A5E] hover:text-[#F6F4EF]"
              title="新建项目"
            >
              <FolderPlus className="h-3.5 w-3.5 shrink-0" />
              <span className="hidden sm:inline">新项目</span>
            </button>

            {activeProject && (
              <button
                type="button"
                onClick={openEditProject}
                className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#282836] bg-[#14141D] px-2.5 py-1 text-xs text-[#C2C0CC] transition-colors duration-150 hover:border-[#4A4A5E] hover:text-[#F6F4EF]"
                title="管理当前项目（改名 / 题材预设 / 公开状态 / 删除）"
              >
                <Pencil className="h-3.5 w-3.5 shrink-0" />
                <span className="hidden sm:inline">项目设置</span>
              </button>
            )}

            {authRequired && authenticated && (
              <button
                type="button"
                onClick={async () => {
                  await api.logout();
                  setAuthenticated(false);
                }}
                className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#282836] px-2.5 py-1 text-xs text-[#A1A1AF] transition-colors duration-150 hover:border-[#4A4A5E] hover:text-[#F6F4EF]"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">退出</span>
              </button>
            )}
          </div>
        </div>

        {creatingProj && (
          <div className="mx-auto mt-2.5 grid max-w-[1440px] grid-cols-1 gap-2 border-t border-slate-800 pt-2.5 [&>*]:min-w-0 sm:grid-cols-12">
            <input
              value={newProjName}
              onChange={(e) => setNewProjName(e.target.value)}
              placeholder="输入新项目名称（如：老街面馆爆梗）"
              className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 sm:col-span-4"
            />
            <select
              value={newProjPreset}
              onChange={(e) => {
                const key = e.target.value;
                setNewProjPreset(key);
                const recAspect = presets[key]?.default_aspect;
                setNewProjAspect(recAspect || "vertical");
              }}
              className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 sm:col-span-4"
            >
              {Object.keys(presets).length > 0 ? (
                Object.entries(presets).map(([key, info]) => (
                  <option key={key} value={key}>
                    {info.label}
                  </option>
                ))
              ) : (
                <option value="chinese_viral_skit">1-2分钟本土生活爆梗（视频号推荐）</option>
              )}
            </select>
            <select
              value={newProjAspect}
              onChange={(e) => setNewProjAspect(e.target.value)}
              className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 sm:col-span-2"
            >
              <option value="vertical">9:16 竖屏</option>
              <option value="landscape">16:9 横屏</option>
              <option value="square">1:1 方屏</option>
            </select>
            <button
              type="button"
              disabled={!newProjName.trim()}
              onClick={handleCreateProject}
              className="min-h-9 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50 sm:col-span-2"
            >
              创建项目
            </button>
          </div>
        )}

        {editingProj && activeProject && (
          <div className="mx-auto mt-2.5 space-y-2 border-t border-slate-800 pt-2.5 max-w-[1440px]">
            <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-12">
              <input
                value={editProjName}
                onChange={(e) => setEditProjName(e.target.value)}
                placeholder="项目名称"
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 sm:col-span-4"
              />
              <select
                value={editProjPreset}
                onChange={(e) => setEditProjPreset(e.target.value)}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 sm:col-span-5"
              >
                {Object.entries(presets).map(([key, info]) => (
                  <option key={key} value={key}>
                    {info.label}
                  </option>
                ))}
              </select>
              <div className="flex flex-wrap items-center gap-2 sm:col-span-3 sm:justify-end">
                <button
                  type="button"
                  onClick={handleSaveProject}
                  className="min-h-9 flex-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 sm:flex-initial"
                >
                  保存修改
                </button>
                {projects.length > 1 && !confirmDeleteProj && (
                  <button
                    type="button"
                    onClick={() => setConfirmDeleteProj(true)}
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-red-800/80 bg-red-950/40 px-3 py-1.5 text-xs text-red-300 hover:bg-red-900/50"
                  >
                    <Trash2 className="h-3.5 w-3.5 shrink-0" />
                    删除
                  </button>
                )}
                {projects.length > 1 && confirmDeleteProj && (
                  <button
                    type="button"
                    onClick={handleDeleteProject}
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500"
                  >
                    确认删除项目
                  </button>
                )}
              </div>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-400">
              <div className="flex flex-wrap items-center gap-4">
                <label className="inline-flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={applyPresetStyle}
                    onChange={(e) => setApplyPresetStyle(e.target.checked)}
                    className="h-3.5 w-3.5 shrink-0 rounded accent-blue-600"
                  />
                  <span>切换预设时同步重置项目全局画风 Prompt</span>
                </label>
                <label className="inline-flex items-center gap-2">
                  <span>放映主页展示：</span>
                  <select
                    value={editProjVisibility}
                    onChange={(e) => setEditProjVisibility(e.target.value === "private" ? "private" : "team")}
                    className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200"
                  >
                    <option value="team">公开上映（主页可见）</option>
                    <option value="private">仅后台私密（主页隐藏）</option>
                  </select>
                </label>
              </div>
              {projNotice && <span className="text-red-400">{projNotice}</span>}
            </div>
          </div>
        )}
      </header>

      {/* 移动端与平板吸顶导航 */}
      <nav className="sticky top-0 z-20 grid grid-cols-6 gap-0.5 border-b border-[#1E1E28] bg-[#0D0D12]/96 px-1 py-1 backdrop-blur lg:hidden">
        {navItems.map(({ key, shortLabel, icon: Icon, badge }) => {
          const active = nav === key;
          return (
            <button
              key={key}
              type="button"
              onClick={() => setNav(key)}
              className={`relative flex min-h-11 min-w-0 flex-col items-center justify-center rounded-md px-0.5 py-1 text-[11px] font-medium transition-colors duration-150 ${
                active ? "bg-[#181822] text-[#F6F4EF]" : "text-[#8A8A9A] hover:text-[#D8D6D0]"
              }`}
            >
              <Icon className={`mb-0.5 h-3.5 w-3.5 shrink-0 ${active ? "text-[#E12D39]" : ""}`} />
              <span className="truncate tabular-nums">
                {shortLabel}
                {badge ? `(${badge})` : ""}
              </span>
              {active && <span className="absolute inset-x-2 bottom-0 h-[2px] bg-[#E12D39]" />}
            </button>
          );
        })}
      </nav>

      {/* 主体布局: 桌面端固定左侧导航轨 + 右侧宽画布工作区 */}
      <div className="mx-auto flex max-w-[1600px] lg:min-h-[calc(100dvh-3.5rem)]">
        <aside className="hidden w-56 shrink-0 border-r border-[#1C1C26] bg-[#0C0C11] lg:block">
          <div className="sticky top-14 flex h-[calc(100dvh-3.5rem)] flex-col justify-between p-3">
            <div className="space-y-5">
              {(
                [
                  ["produce", "创作生产"],
                  ["operate", "发行与配置"],
                ] as const
              ).map(([grpKey, grpTitle]) => (
                <div key={grpKey}>
                  <div className="mb-1.5 px-2.5 text-[11px] font-medium text-[#6C6C7C]">
                    {grpTitle}
                  </div>
                  <div className="space-y-0.5">
                    {navItems
                      .filter((item) => item.group === grpKey)
                      .map(({ key, label, icon: Icon, badge }) => {
                        const active = nav === key;
                        return (
                          <button
                            key={key}
                            type="button"
                            onClick={() => setNav(key)}
                            className={`relative flex w-full items-center gap-2.5 rounded-md px-2.5 py-2 text-left text-[13px] font-medium transition-colors duration-150 ${
                              active
                                ? "bg-[#181822] text-[#F6F4EF]"
                                : "text-[#9A9AA8] hover:bg-[#14141D] hover:text-[#E4E2DC]"
                            }`}
                          >
                            {active && (
                              <span className="absolute bottom-1.5 left-0 top-1.5 w-[2px] rounded-r bg-[#E12D39]" />
                            )}
                            <Icon
                              className={`h-4 w-4 shrink-0 ${
                                active ? "text-[#E12D39]" : "text-[#7A7A8A]"
                              }`}
                            />
                            <span className="flex-1 truncate">{label}</span>
                            {badge !== undefined && badge > 0 && (
                              <span className="text-[11px] text-[#848494] tabular-nums">
                                {badge}
                              </span>
                            )}
                          </button>
                        );
                      })}
                  </div>
                </div>
              ))}
            </div>

            {activeProject && (
              <div className="border-t border-[#1C1C26] pt-3 text-[12px]">
                <div className="truncate font-medium text-[#E0DFDA]">{activeProject.name}</div>
                <div className="mt-1 flex items-center gap-2 text-[11px] text-[#848494] tabular-nums">
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      activeProject.visibility === "private" ? "bg-[#727280]" : "bg-emerald-400"
                    }`}
                  />
                  <span>{activeProject.visibility === "private" ? "仅后台私密" : "主页公开上映"}</span>
                  <span>·</span>
                  <span>{episodes.length} 集</span>
                </div>
              </div>
            )}
          </div>
        </aside>

        <main className="min-w-0 flex-1 p-3 sm:p-4 lg:p-6">
          <Suspense fallback={<div role="status" className="p-4 text-sm text-slate-400">正在加载工作区…</div>}>
          {nav === "studio" && activeProject && (
            <StoryboardStudio
              key={`${activeProject.id}-${activeEpId || ""}`}
              project={activeProject}
              episodes={episodes}
              activeEpisodeId={activeEpId}
              detail={epDetail}
              videoI2vEngine={videoI2vEngine}
              isVolcArkVideo={isVolcArkVideo}
              onSelectEpisode={handleSelectEpisode}
              onRefreshAll={() => loadStudio(activeProjId, activeEpId)}
              onRendered={(task) => {
                refreshTasks();
                selectTask(task.id);
              }}
              onUnauthorized={handleUnauthorized}
            />
          )}

          {nav === "characters" && activeProject && (
            <CharacterBible
              key={activeProject.id}
              projectId={activeProject.id}
              characters={epDetail?.characters ?? fallbackChars}
              scenes={epDetail?.scenes ?? fallbackScenes}
              voices={voices}
              onChanged={() => loadStudio(activeProjId, activeEpId)}
              onUnauthorized={handleUnauthorized}
            />
          )}

          {nav === "theater" && (
            <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
              <div className="min-w-0 xl:col-span-5">
                <TaskQueuePanel tasks={tasks} selectedId={selectedTaskId} onSelect={selectTask} />
              </div>
              <div className="min-w-0 xl:col-span-7">
                <TaskDetailPanel task={selectedTask} logs={logs} onAction={handleTaskAction} />
              </div>
            </div>
          )}

          {nav === "publish" && activeProject && (
            <PublishCenter
              projectId={activeProject.id}
              projectName={activeProject.name}
              episodes={episodes}
              activeEpisodeId={activeEpId}
              onSelectEpisode={handleSelectEpisode}
              onUnauthorized={handleUnauthorized}
            />
          )}

          {nav === "analytics" && <AnalyticsView onUnauthorized={handleUnauthorized} />}

          {nav === "settings" && (
            <SettingsView
              onUnauthorized={handleUnauthorized}
              onSaved={(st) => {
                if (st.video_i2v_engine) setVideoI2vEngine(st.video_i2v_engine);
                setIsVolcArkVideo(isVolcArkVideoSettings(st));
              }}
            />
          )}
          </Suspense>
        </main>
      </div>
    </div>
  );
}
