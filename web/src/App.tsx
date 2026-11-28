import { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  Clapperboard,
  Film,
  FolderPlus,
  LayoutGrid,
  LogOut,
  Send,
  Settings,
  Users,
} from "lucide-react";
import { api, UnauthorizedError, type TaskItem } from "./api/client";
import {
  studioApi,
  type Episode,
  type EpisodeDetail,
  type Project,
  type VoiceOption,
} from "./api/studio";
import { AnalyticsView } from "./components/AnalyticsView";
import { CharacterBible } from "./components/CharacterBible";
import { ComputeControlBar } from "./components/ComputeControlBar";
import { LoginModal } from "./components/LoginModal";
import { PublishCenter } from "./components/PublishCenter";
import { SettingsView } from "./components/SettingsView";
import { StoryboardStudio } from "./components/StoryboardStudio";
import { TaskDetailPanel } from "./components/TaskDetailPanel";
import { TaskQueuePanel } from "./components/TaskQueuePanel";

type NavKey = "studio" | "characters" | "theater" | "publish" | "analytics" | "settings";

export function App() {
  const [authChecked, setAuthChecked] = useState(false);
  const [authRequired, setAuthRequired] = useState(false);
  const [authenticated, setAuthenticated] = useState(false);

  const [nav, setNav] = useState<NavKey>("studio");
  const [projects, setProjects] = useState<Project[]>([]);
  const [activeProjId, setActiveProjId] = useState<string | null>(null);
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [activeEpId, setActiveEpId] = useState<string | null>(null);
  const [epDetail, setEpDetail] = useState<EpisodeDetail | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);

  const [creatingProj, setCreatingProj] = useState(false);
  const [newProjName, setNewProjName] = useState("");

  const [tasks, setTasks] = useState<TaskItem[]>([]);
  const [selectedTaskId, setSelectedTaskId] = useState<string | null>(null);
  const [selectedTask, setSelectedTask] = useState<TaskItem | null>(null);
  const [logs, setLogs] = useState<string[]>([]);

  const handleUnauthorized = useCallback(() => setAuthenticated(false), []);

  const refreshTasks = useCallback(async () => {
    try {
      const { tasks: list } = await api.listTasks();
      setTasks(list);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }, [handleUnauthorized]);

  const loadStudio = useCallback(
    async (preferProjId?: string | null, preferEpId?: string | null) => {
      try {
        const [{ projects: plist }, { voices: vlist }] = await Promise.all([
          studioApi.listProjects(),
          studioApi.listVoices(),
        ]);
        setProjects(plist);
        setVoices(vlist);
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
          return;
        }
        const { episodes: elist } = await studioApi.listEpisodes(pid);
        setEpisodes(elist);
        const eid =
          (preferEpId && elist.some((e) => e.id === preferEpId) ? preferEpId : null) ||
          (activeEpId && elist.some((e) => e.id === activeEpId) ? activeEpId : null) ||
          elist[0]?.id ||
          null;
        setActiveEpId(eid);
        if (eid) {
          const det = await studioApi.getEpisode(eid);
          setEpDetail(det);
        } else {
          setEpDetail(null);
        }
      } catch (err) {
        if (err instanceof UnauthorizedError) handleUnauthorized();
      }
    },
    [activeProjId, activeEpId, handleUnauthorized]
  );

  useEffect(() => {
    api
      .authStatus()
      .then((st) => {
        setAuthRequired(st.auth_required);
        setAuthenticated(!st.auth_required || st.authenticated);
      })
      .catch(() => setAuthenticated(true))
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    if (!authenticated) return;
    loadStudio();
    refreshTasks();
    const timer = setInterval(refreshTasks, 4000);
    return () => clearInterval(timer);
  }, [authenticated]); // eslint-disable-line react-hooks/exhaustive-deps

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
    if (!authenticated || !selectedTaskId) return;
    setLogs([]);
    const es = new EventSource(`/api/log?id=${encodeURIComponent(selectedTaskId)}`);
    es.onmessage = (ev) => {
      if (ev.data === "__DONE__") {
        es.close();
        refreshTasks();
        api.getTask(selectedTaskId).then(setSelectedTask).catch(() => {});
        return;
      }
      setLogs((prev) => [...prev, ev.data]);
    };
    es.onerror = () => es.close();
    return () => es.close();
  }, [authenticated, selectedTaskId, refreshTasks]);

  async function handleCreateProject() {
    if (!newProjName.trim()) return;
    try {
      const res = await studioApi.createProject({ name: newProjName.trim() });
      setNewProjName("");
      setCreatingProj(false);
      await loadStudio(res.project.id, res.default_episode.id);
    } catch (err) {
      if (err instanceof UnauthorizedError) handleUnauthorized();
    }
  }

  async function handleSelectProject(pid: string) {
    setActiveProjId(pid);
    setActiveEpId(null);
    await loadStudio(pid, null);
  }

  async function handleSelectEpisode(eid: string) {
    setActiveEpId(eid);
    try {
      setEpDetail(await studioApi.getEpisode(eid));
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

  const navItems: Array<{ key: NavKey; label: string; shortLabel: string; icon: typeof LayoutGrid; badge?: number }> = [
    { key: "studio", label: "故事板工作室", shortLabel: "故事板", icon: LayoutGrid },
    {
      key: "characters",
      label: "角色资产库",
      shortLabel: "角色",
      icon: Users,
      badge: epDetail?.characters.length || 0,
    },
    { key: "theater", label: "渲染与成片", shortLabel: "成片", icon: Film, badge: runningCount || tasks.length },
    { key: "publish", label: "多平台分发", shortLabel: "分发", icon: Send },
    { key: "analytics", label: "数据与成本", shortLabel: "数据", icon: BarChart3 },
    { key: "settings", label: "引擎设置", shortLabel: "设置", icon: Settings },
  ];

  return (
    <div className="min-h-[100dvh] w-full overflow-x-clip bg-slate-950 pb-[env(safe-area-inset-bottom)] text-slate-100">
      {authChecked && authRequired && !authenticated && (
        <LoginModal
          onLogin={async (pw) => {
            await api.login(pw);
            setAuthenticated(true);
          }}
        />
      )}

      {/* 顶部栏 */}
      <header className="border-b border-slate-800 bg-slate-900/95 px-3 py-2.5 md:sticky md:top-0 md:z-20 md:px-5 md:backdrop-blur">
        <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-2">
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white">
              <Clapperboard className="h-4 w-4" />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-sm font-bold leading-tight text-slate-100">filmkit Studio</h1>
              <p className="hidden text-[11px] text-slate-400 sm:block">AI 漫剧创作与多引擎生产平台</p>
            </div>
          </div>

          <div className="flex w-full min-w-0 flex-wrap items-center gap-2 sm:ml-auto sm:w-auto sm:justify-end">
            <ComputeControlBar
              authenticated={authenticated}
              onUnauthorized={handleUnauthorized}
            />

            <select
              value={activeProjId || ""}
              onChange={(e) => handleSelectProject(e.target.value)}
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 sm:max-w-52 sm:flex-initial"
            >
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => setCreatingProj((v) => !v)}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500"
              title="新建漫剧系列项目"
            >
              <FolderPlus className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">新项目</span>
            </button>

            {authRequired && authenticated && (
              <button
                type="button"
                onClick={async () => {
                  await api.logout();
                  setAuthenticated(false);
                }}
                className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-500"
              >
                <LogOut className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">退出</span>
              </button>
            )}
          </div>
        </div>

        {creatingProj && (
          <div className="mx-auto mt-2.5 flex max-w-[1440px] gap-2 border-t border-slate-800 pt-2.5">
            <input
              value={newProjName}
              onChange={(e) => setNewProjName(e.target.value)}
              placeholder="输入新漫剧系列名称（如：古墓修仙传）"
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100"
            />
            <button
              type="button"
              onClick={handleCreateProject}
              className="rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white"
            >
              创建项目
            </button>
          </div>
        )}
      </header>

      {/* 移动端吸顶导航 */}
      <nav className="sticky top-0 z-10 grid grid-cols-6 gap-1 border-b border-slate-800 bg-slate-900/95 p-1 backdrop-blur lg:hidden">
        {navItems.map(({ key, shortLabel, icon: Icon, badge }) => (
          <button
            key={key}
            type="button"
            onClick={() => setNav(key)}
            className={`flex min-h-10 min-w-0 flex-col items-center justify-center rounded-lg px-0.5 py-1 text-[10px] font-medium transition ${
              nav === key ? "bg-blue-600 text-white" : "text-slate-400 hover:bg-slate-800"
            }`}
          >
            <Icon className="mb-0.5 h-3.5 w-3.5 shrink-0" />
            <span className="truncate">
              {shortLabel}
              {badge ? `(${badge})` : ""}
            </span>
          </button>
        ))}
      </nav>

      {/* 主体布局: 桌面端左侧导航 + 右侧主画布 */}
      <div className="mx-auto flex max-w-[1440px] gap-5 p-3 md:p-5">
        <aside className="hidden w-56 shrink-0 lg:block">
          <div className="sticky top-20 space-y-1.5 rounded-xl border border-slate-800 bg-slate-900 p-2.5">
            {navItems.map(({ key, label, icon: Icon, badge }) => (
              <button
                key={key}
                type="button"
                onClick={() => setNav(key)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2.5 text-left text-sm font-medium transition ${
                  nav === key
                    ? "bg-blue-600 text-white shadow"
                    : "text-slate-300 hover:bg-slate-800"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="flex-1 truncate">{label}</span>
                {badge !== undefined && badge > 0 && (
                  <span
                    className={`rounded-full px-1.5 py-0.5 text-[10px] ${
                      nav === key ? "bg-white/20 text-white" : "bg-slate-800 text-slate-300"
                    }`}
                  >
                    {badge}
                  </span>
                )}
              </button>
            ))}
          </div>
        </aside>

        <main className="min-w-0 flex-1">
          {nav === "studio" && activeProject && (
            <StoryboardStudio
              key={`${activeProject.id}-${activeEpId || ""}`}
              project={activeProject}
              episodes={episodes}
              activeEpisodeId={activeEpId}
              detail={epDetail}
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
              projectId={activeProject.id}
              characters={epDetail?.characters || []}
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
              episodes={episodes}
              activeEpisodeId={activeEpId}
              onSelectEpisode={handleSelectEpisode}
              onUnauthorized={handleUnauthorized}
            />
          )}

          {nav === "analytics" && <AnalyticsView onUnauthorized={handleUnauthorized} />}

          {nav === "settings" && <SettingsView onUnauthorized={handleUnauthorized} />}
        </main>
      </div>
    </div>
  );
}
