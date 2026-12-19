import { useEffect, useState } from "react";
import { Check, Download, Film, Image as ImageIcon, Layers, Loader2, X } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type Project } from "../../api/studio";

interface SeriesEpBrief {
  id: string;
  slug: string;
  title: string;
  story_confirmed: boolean;
  has_video: boolean;
  size_mb: number;
  duration: number;
  video_url: string;
}

interface CompilationItem {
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
}

interface Props {
  project: Project;
  open: boolean;
  onClose: () => void;
  onUnauthorized: () => void;
}

function formatDuration(sec: number): string {
  const total = Math.max(0, Math.round(sec || 0));
  const m = Math.floor(total / 60);
  const s = total % 60;
  return m > 0 ? `${m}分${String(s).padStart(2, "0")}秒` : `${s}秒`;
}

export function SeriesCompileModal({ project, open, onClose, onUnauthorized }: Props) {
  const [loading, setLoading] = useState(false);
  const [compiling, setCompiling] = useState(false);
  const [episodes, setEpisodes] = useState<SeriesEpBrief[]>([]);
  const [compilations, setCompilations] = useState<CompilationItem[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [titleDraft, setTitleDraft] = useState("");
  const [badgeDraft, setBadgeDraft] = useState("");
  const [posterEpId, setPosterEpId] = useState("");
  const [transitionSec, setTransitionSec] = useState(0.25);
  const [activeComp, setActiveComp] = useState<CompilationItem | null>(null);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setNotice(null);
    studioApi
      .listProjectCompilations(project.id)
      .then((res) => {
        if (!alive) return;
        setEpisodes(res.episodes || []);
        setCompilations(res.compilations || []);
        const readyIds = (res.episodes || []).filter((e) => e.has_video).map((e) => e.id);
        setSelectedIds(readyIds);
        setPosterEpId(readyIds[0] || "");
        setTitleDraft(`${project.name}（全${Math.max(1, readyIds.length)}集完整合集）`);
        setBadgeDraft("");
        if ((res.compilations || []).length > 0) {
          setActiveComp(res.compilations[0]);
        } else {
          setActiveComp(null);
        }
      })
      .catch((err) => {
        if (!alive) return;
        if (err instanceof UnauthorizedError) return onUnauthorized();
        setNotice({ text: err instanceof Error ? err.message : "加载系列合集失败", ok: false });
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, project.id, project.name, onUnauthorized]);

  if (!open) return null;

  const readyEpisodes = episodes.filter((e) => e.has_video);
  const selectedTotalSec = episodes
    .filter((e) => selectedIds.includes(e.id))
    .reduce((sum, e) => sum + (e.duration || 0), 0);

  function toggleEpisode(eid: string) {
    setSelectedIds((prev) =>
      prev.includes(eid) ? prev.filter((id) => id !== eid) : [...prev, eid]
    );
  }

  async function handleCompile() {
    if (selectedIds.length === 0) {
      setNotice({ text: "请至少勾选 1 集已出片的剧集", ok: false });
      return;
    }
    setCompiling(true);
    setNotice(null);
    try {
      const res = await studioApi.compileProjectSeries(project.id, {
        episode_ids: selectedIds,
        title: titleDraft.trim(),
        subtitle_badge: badgeDraft.trim(),
        transition_sec: transitionSec,
        poster_episode_id: posterEpId || selectedIds[0],
      });
      const created = res.compilation;
      setCompilations((prev) => [created, ...prev.filter((x) => x.id !== created.id)]);
      setActiveComp(created);
      setNotice({
        text: `已合成 ${created.episode_count} 集完整合集（${formatDuration(created.duration)}，${created.size_mb} MB）并生成竖屏封面海报`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "合集合成失败", ok: false });
    } finally {
      setCompiling(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-3 sm:p-5">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-slate-900 text-slate-100 shadow-2xl">
        {/* 头部 */}
        <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <Layers className="h-4 w-4 shrink-0 text-sky-400" />
            <div className="min-w-0">
              <h3 className="truncate text-sm font-semibold text-slate-100">
                系列多集合集大电影 & 封面海报导出
              </h3>
              <p className="truncate text-xs text-slate-400">
                项目：{project.name} · 共 {readyEpisodes.length}/{episodes.length} 集已有成片
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-950 text-slate-300 hover:border-slate-500 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* 主体 */}
        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          {notice && (
            <div
              className={`rounded-xl border px-3.5 py-2.5 text-xs ${
                notice.ok
                  ? "border-emerald-700/70 bg-emerald-950/60 text-emerald-200"
                  : "border-rose-700/70 bg-rose-950/60 text-rose-200"
              }`}
            >
              {notice.text}
            </div>
          )}

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-12 text-xs text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              正在读取项目剧集与历史合集…
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              {/* 左列：选集与合成配置 */}
              <div className="space-y-3 lg:col-span-6">
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                  <div className="mb-2.5 flex items-center justify-between">
                    <span className="text-xs font-medium text-slate-200">
                      1) 勾选要合并的剧集（按集数顺序拼接）
                    </span>
                    <span className="text-[11px] text-sky-400">
                      已选 {selectedIds.length} 集 · 约 {formatDuration(selectedTotalSec)}
                    </span>
                  </div>
                  <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                    {episodes.map((ep) => {
                      const checked = selectedIds.includes(ep.id);
                      return (
                        <button
                          key={ep.id}
                          type="button"
                          disabled={!ep.has_video}
                          onClick={() => toggleEpisode(ep.id)}
                          className={`flex w-full items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left text-xs transition ${
                            !ep.has_video
                              ? "cursor-not-allowed border-slate-800/80 bg-slate-900/40 text-slate-500"
                              : checked
                              ? "border-sky-600/80 bg-sky-950/40 text-slate-100"
                              : "border-slate-800 bg-slate-900 text-slate-300 hover:border-slate-600"
                          }`}
                        >
                          <div className="flex min-w-0 items-center gap-2">
                            <span
                              className={`inline-flex h-4 w-4 shrink-0 items-center justify-center rounded border ${
                                checked
                                  ? "border-sky-500 bg-sky-600 text-white"
                                  : "border-slate-600 bg-slate-950"
                              }`}
                            >
                              {checked && <Check className="h-3 w-3" />}
                            </span>
                            <span className="truncate font-medium">{ep.title}</span>
                          </div>
                          <span className="shrink-0 text-[11px] text-slate-400">
                            {ep.has_video ? `${formatDuration(ep.duration)} · ${ep.size_mb}MB` : "未出片"}
                          </span>
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                  <div className="text-xs font-medium text-slate-200">2) 合集与封面海报参数</div>
                  <div className="space-y-1">
                    <label className="text-[11px] text-slate-400">合集名称</label>
                    <input
                      value={titleDraft}
                      onChange={(e) => setTitleDraft(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
                      placeholder="例如：百亿发布会，她亮出底牌（全3集完整合集）"
                    />
                  </div>
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div className="space-y-1">
                      <label className="text-[11px] text-slate-400">封面角标文案（留空自动填总时长）</label>
                      <input
                        value={badgeDraft}
                        onChange={(e) => setBadgeDraft(e.target.value)}
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-sky-500 focus:outline-none"
                        placeholder="全 3 集完整版合集"
                      />
                    </div>
                    <div className="space-y-1">
                      <label className="text-[11px] text-slate-400">封面主画面取自</label>
                      <select
                        value={posterEpId}
                        onChange={(e) => setPosterEpId(e.target.value)}
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-slate-100"
                      >
                        {readyEpisodes.map((e) => (
                          <option key={e.id} value={e.id}>
                            {e.title}
                          </option>
                        ))}
                      </select>
                    </div>
                  </div>
                  <div className="flex items-center justify-between gap-2 pt-1">
                    <label className="text-[11px] text-slate-400">集间淡入淡出时长</label>
                    <select
                      value={String(transitionSec)}
                      onChange={(e) => setTransitionSec(Number(e.target.value))}
                      className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
                    >
                      <option value="0">0 秒（紧凑硬切）</option>
                      <option value="0.25">0.25 秒（推荐自然呼吸）</option>
                      <option value="0.45">0.45 秒（电影章节感）</option>
                    </select>
                  </div>
                  <button
                    type="button"
                    disabled={compiling || selectedIds.length === 0}
                    onClick={handleCompile}
                    className="mt-1 inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-lg bg-sky-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-sky-500 disabled:opacity-45"
                  >
                    {compiling ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin" />
                        正在统一编码合成合集与封面海报…
                      </>
                    ) : (
                      <>
                        <Film className="h-4 w-4" />
                        一键合成完整合集 MP4 + 封面海报
                      </>
                    )}
                  </button>
                </div>
              </div>

              {/* 右列：最新产物预览与下载 */}
              <div className="space-y-3 lg:col-span-6">
                <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-3.5">
                  <div className="mb-2.5 flex items-center justify-between">
                    <span className="text-xs font-medium text-slate-200">3) 合集大电影与封面预览</span>
                    {compilations.length > 1 && (
                      <select
                        value={activeComp?.id || ""}
                        onChange={(e) => {
                          const found = compilations.find((x) => x.id === e.target.value) || null;
                          setActiveComp(found);
                        }}
                        className="max-w-[180px] truncate rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200"
                      >
                        {compilations.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.title}
                          </option>
                        ))}
                      </select>
                    )}
                  </div>

                  {activeComp ? (
                    <div className="space-y-3">
                      <div className="grid grid-cols-2 gap-2.5">
                        <div className="overflow-hidden rounded-lg border border-slate-800 bg-black">
                          <video
                            key={activeComp.video_url}
                            src={activeComp.video_url}
                            controls
                            playsInline
                            preload="metadata"
                            className="aspect-[9/16] max-h-64 w-full object-contain"
                          />
                        </div>
                        <div className="flex flex-col items-center justify-center overflow-hidden rounded-lg border border-slate-800 bg-black">
                          {activeComp.poster_url ? (
                            <img
                              src={activeComp.poster_url}
                              alt={activeComp.title}
                              className="aspect-[9/16] max-h-64 w-full object-contain"
                            />
                          ) : (
                            <span className="text-[11px] text-slate-500">暂无海报</span>
                          )}
                        </div>
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {activeComp.title} · {activeComp.episode_count} 集 · {formatDuration(activeComp.duration)} ·{" "}
                        {activeComp.size_mb} MB
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        <a
                          href={activeComp.video_url}
                          download
                          className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-sky-700 bg-sky-950/60 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-900/60"
                        >
                          <Download className="h-3.5 w-3.5" />
                          下载合集 MP4
                        </a>
                        {activeComp.poster_url && (
                          <a
                            href={activeComp.poster_url}
                            download
                            className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-emerald-700 bg-emerald-950/60 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-900/60"
                          >
                            <ImageIcon className="h-3.5 w-3.5" />
                            下载竖屏封面 JPG
                          </a>
                        )}
                      </div>
                    </div>
                  ) : (
                    <div className="flex flex-col items-center justify-center gap-2 py-12 text-center text-xs text-slate-500">
                      <Layers className="h-6 w-6 text-slate-600" />
                      <span>在左侧勾选已出片剧集后点击合成，即可一键生成完整大电影与竖屏海报</span>
                    </div>
                  )}
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
