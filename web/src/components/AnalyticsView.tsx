import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Clock,
  Database,
  DollarSign,
  Eye,
  Film,
  Layers,
  PlayCircle,
  RefreshCw,
  Smartphone,
  Sparkles,
  TrendingUp,
  Users,
} from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type AnalyticsSummary } from "../api/studio";
import { RetentionFeedbackCard } from "./studio/RetentionFeedbackCard";

interface Props {
  onUnauthorized: () => void;
}

function percent(value?: number): string {
  return value == null ? "—" : value.toFixed(1) + "%";
}

const ACTION_LABELS: Record<string, string> = {
  ai_breakdown: "AI 剧本拆镜",
  shot_image: "分镜 AI 生图",
  shot_i2v: "分镜动态视频",
  shot_upscale: "1080P 超分",
  char_ref_image: "角色定妆生成",
  shot_tts: "分镜配音试听",
  tts_preview: "音色试听",
  compute_session: "Colab GPU 会话",
  render_submit: "提交成片合成",
};

function fmtTime(ts: number): string {
  const d = new Date(ts * 1000);
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  const hh = String(d.getHours()).padStart(2, "0");
  const mi = String(d.getMinutes()).padStart(2, "0");
  const ss = String(d.getSeconds()).padStart(2, "0");
  return `${mm}-${dd} ${hh}:${mi}:${ss}`;
}

export function AnalyticsView({ onUnauthorized }: Props) {
  const [data, setData] = useState<AnalyticsSummary | null>(null);
  const [watchDays, setWatchDays] = useState<number>(30);
  const [watchTab, setWatchTab] = useState<"drama" | "episode">("drama");
  const [loading, setLoading] = useState(false);
  const [revision, setRevision] = useState(0);
  const [loadError, setLoadError] = useState(false);
  const requestId = useRef(0);

  const load = useCallback(async (daysArg?: number) => {
    const targetDays = daysArg ?? watchDays;
    const id = ++requestId.current;
    setLoading(true);
    setLoadError(false);
    try {
      const next = await studioApi.getAnalytics(50, targetDays);
      if (id === requestId.current) setData(next);
    } catch (err) {
      if (id !== requestId.current) return;
      if (err instanceof UnauthorizedError) onUnauthorized();
      else setLoadError(true);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  }, [onUnauthorized, watchDays]);

  useEffect(() => {
    void load(watchDays);
    return () => { requestId.current += 1; };
  }, [load, watchDays]);

  if (!data) {
    if (loadError) return (
      <button type="button" onClick={() => void load()} className="p-6 text-xs text-cyan-300">
        未能读取看板，点击重试
      </button>
    );
    return <div className="p-6 text-xs text-slate-400">正在加载数据看板…</div>;
  }

  const watch = data.watch_analytics?.summary;

  const kpis = [
    { label: "影视项目", value: data.inventory.projects, icon: Layers, accent: "text-blue-400" },
    { label: "剧集总数", value: data.inventory.episodes, icon: Film, accent: "text-indigo-400" },
    { label: "分镜卡片", value: data.inventory.shots, icon: Sparkles, accent: "text-amber-400" },
    { label: "角色资产", value: data.inventory.characters, icon: Users, accent: "text-cyan-400" },
    {
      label: "成功成片",
      value: `${data.render_tasks.done}/${data.render_tasks.total}`,
      icon: Activity,
      accent: "text-emerald-400",
    },
    {
      label: "累计预估成本",
      value: `$${data.totals.est_cost_usd.toFixed(3)}`,
      icon: DollarSign,
      accent: "text-rose-400",
    },
  ];

  return (
    <div className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-slate-100">数据统计与成本审计看板</h2>
          <p className="text-xs text-slate-400">
            实时记录 AI 拆镜、生图、配音与成片合成的引擎调用频次、耗时及预估费用
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <a
            href={studioApi.storageBackupUrl()}
            download
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-emerald-500"
          >
            <Database className="h-3.5 w-3.5 text-emerald-400" />
            导出数据库热备份
          </a>
          <button
            type="button"
            disabled={loading}
            onClick={() => { setRevision((n) => n + 1); void load(watchDays); }}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新数据
          </button>
        </div>
      </div>

      {loadError && <p role="alert" className="text-xs text-rose-300">更新失败，当前仍展示上一次读取的数据。</p>}
      <RetentionFeedbackCard onUnauthorized={onUnauthorized} revision={revision} />

      {/* 观众观看与完播数据看板（公开站 https://film.ihasy.com 实时聚合） */}
      {data.watch_analytics && watch && (
        <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3 sm:p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
                <BarChart3 className="h-4 w-4 text-rose-400" />
                公开站观看表现 · 近 {data.watch_analytics.days} 天
              </h3>
              <p className="mt-0.5 text-[11px] text-slate-400">
                同一访客同一集在 30 分钟内只计一次播放。留存按访客与剧集去重，观看至片尾按 100% 进度统计。
              </p>
            </div>
            <div className="flex items-center gap-1 rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-[11px]">
              {[7, 30, 90].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => setWatchDays(d)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    watchDays === d
                      ? "bg-blue-600 text-white"
                      : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  近 {d} 天
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
            {[
              {
                label: "播放量",
                value: watch.total_views.toLocaleString(),
                sub: "站内播放事件",
                icon: Eye,
                accent: "text-rose-400",
              },
              {
                label: "独立访客",
                value: watch.unique_viewers.toLocaleString(),
                sub: "匿名标识去重",
                icon: Users,
                accent: "text-blue-400",
              },
              {
                label: "观看至片尾",
                value: watch.total_views ? percent(watch.full_watch_rate) : "—",
                sub: "达到 85% 进度 " + (watch.total_views ? percent(watch.avg_completion_rate) : "—"),
                icon: PlayCircle,
                accent: "text-emerald-400",
              },
              {
                label: "24 小时追看",
                value: watch.ep1_finished_uv ? percent(watch.ep2_after_finish_24h_rate) : "—",
                sub: watch.ep1_finished_uv ? (watch.ep2_after_finish_24h_uv ?? 0) + " / " + watch.ep1_finished_uv + " 个访客" : "暂无首集完播样本",
                icon: TrendingUp,
                accent: "text-amber-400",
              },
              {
                label: "平均观看时长",
                value: `${Math.round(data.watch_analytics.summary.avg_watch_sec)}s`,
                sub: "单集有效停留",
                icon: Clock,
                accent: "text-cyan-400",
              },
              {
                label: "移动端占比",
                value: `${data.watch_analytics.summary.mobile_ratio.toFixed(1)}%`,
                sub: `移动 ${data.watch_analytics.summary.mobile_views} / 桌面 ${data.watch_analytics.summary.desktop_views}`,
                icon: Smartphone,
                accent: "text-indigo-400",
              },
            ].map(({ label, value, sub, icon: Icon, accent }) => (
              <div key={label} className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="flex items-center justify-between gap-1">
                  <span className="truncate text-[11px] text-slate-400">{label}</span>
                  <Icon className={`h-3.5 w-3.5 shrink-0 ${accent}`} />
                </div>
                <div className="mt-1.5 text-lg font-bold tabular-nums text-slate-100">{value}</div>
                <div className="mt-0.5 text-[11px] leading-relaxed text-slate-400">{sub}</div>
              </div>
            ))}
          </div>

          {/* 观众留存漏斗（3秒钩子 → 30秒剧情 → 完播 → 追更下集） */}
          {data.watch_analytics.retention_funnel && data.watch_analytics.retention_funnel.length > 0 && (
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                <span>观看留存</span>
                <span className="tabular-nums text-amber-300">
                  开播首集后进入次集 {watch.ep1_uv ? percent(watch.ep1_to_ep2_rate) : "—"}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-2 lg:grid-cols-5">
                {data.watch_analytics.retention_funnel.map((st, idx) => (
                  <div key={st.stage} className="rounded-md border border-slate-800/80 bg-slate-900/70 p-2">
                    <div className="flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-400">
                      <span>{st.stage === "sequel" ? "24 小时追看" : st.label}</span>
                      <span className="break-all font-mono text-slate-300">
                        {st.base === 0 ? "暂无样本" : st.base ? st.count + " / " + st.base : st.count}
                      </span>
                    </div>
                    <div className="mt-1 text-sm font-bold tabular-nums text-slate-100">
                      {(st.base ?? (st.stage === "sequel" ? watch.ep1_finished_uv : watch.total_views)) ? percent(st.rate) : "—"}
                    </div>
                    <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                      <div
                        className={`h-full rounded-full ${
                          idx === 0
                            ? "bg-rose-500"
                            : idx === 1
                              ? "bg-amber-400"
                              : idx === 2
                                ? "bg-cyan-400"
                                : idx === 3
                                  ? "bg-emerald-400"
                                  : "bg-indigo-400"
                        }`}
                        style={{ width: `${Math.max(0, Math.min(100, st.rate))}%` }}
                      />
                    </div>
                  </div>
                ))}
              </div>
              <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
                3 秒和 30 秒留存只统计能确认片长达到对应时长的播放。横线表示暂无适用样本。
                24 小时追看以有第二集且看完首集的访客为分母，统计随后 24 小时内进入第二集并观看至少 3 秒的访客，包含自动连播。
              </p>
            </div>
          )}

          {/* 每日播放趋势柱图 */}
          {data.watch_analytics.daily_trend.length > 0 && (() => {
            const trend = data.watch_analytics.daily_trend.slice(-14);
            const maxViews = Math.max(1, ...trend.map((t) => t.views));
            return (
              <div className="rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="mb-2 flex items-center justify-between text-[11px] text-slate-400">
                  <span>近 {trend.length} 日播放趋势</span>
                  <span className="tabular-nums">峰值 {Math.max(...trend.map((t) => t.views))} 次/日</span>
                </div>
                <div className="flex h-24 items-end gap-1.5">
                  {trend.map((day) => {
                    const hPct = (day.views / maxViews) * 100;
                    return (
                      <div key={day.date} className="flex min-w-0 flex-1 flex-col items-center gap-1">
                        <div className="flex h-16 w-full items-end">
                          <div
                            title={`${day.date}: ${day.views} 次播放 / ${day.uv} UV`}
                            className={`w-full rounded-t ${day.views > 0 ? "bg-rose-500" : "bg-slate-800"}`}
                            style={{ height: `${hPct}%` }}
                          />
                        </div>
                        <span className="w-full truncate text-center font-mono text-[9px] text-slate-500">
                          {day.date.slice(5)}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })()}

          {/* 按剧目 / 按分集切换榜 */}
          <div>
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="inline-flex rounded-lg border border-slate-800 bg-slate-950 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setWatchTab("drama")}
                  className={`rounded-md px-3 py-1 font-medium ${
                    watchTab === "drama" ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  按剧目表现 ({data.watch_analytics.by_drama.length})
                </button>
                <button
                  type="button"
                  onClick={() => setWatchTab("episode")}
                  className={`rounded-md px-3 py-1 font-medium ${
                    watchTab === "episode" ? "bg-slate-800 text-slate-100" : "text-slate-400 hover:text-slate-200"
                  }`}
                >
                  按单集完播 ({data.watch_analytics.by_episode.length})
                </button>
              </div>
            </div>

            {watchTab === "drama" ? (
              data.watch_analytics.by_drama.length === 0 ? (
                <p className="py-4 text-center text-xs text-slate-500">
                  当前时间范围内暂无播放记录。
                </p>
              ) : (
                <>
                  <div className="space-y-2 sm:hidden">
                    {data.watch_analytics.by_drama.map((d) => (
                      <div key={`wd-m-${d.project_id}`} className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs">
                        <div className="flex items-center justify-between gap-2">
                          <span className="min-w-0 truncate font-medium text-slate-100">{d.project_name}</span>
                          <span className="shrink-0 font-mono text-rose-300">{d.views_count} 播放</span>
                        </div>
                        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                          <span>UV {d.unique_viewers}</span>
                          <span>3 秒留存 {d.hook_3s_samples === 0 ? "—" : percent(d.hook_3s_rate)}</span>
                          <span>看至片尾 {percent(d.full_watch_rate)}</span>
                          <span>首集到次集 {d.ep1_uv ? percent(d.ep1_to_ep2_rate) : "—"}</span>
                          <span>达到 85% {percent(d.completion_rate)}</span>
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="hidden overflow-x-auto sm:block">
                    <table className="w-full min-w-[540px] text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-800 text-slate-400">
                          <th className="py-2 pr-3 font-medium">短剧作品</th>
                          <th className="py-2 pr-3 font-medium">播放量</th>
                          <th className="py-2 pr-3 font-medium">独立访客</th>
                          <th className="py-2 pr-3 font-medium">3s留存</th>
                          <th className="py-2 pr-3 font-medium">看至片尾</th>
                          <th className="py-2 pr-3 font-medium">首集到次集</th>
                          <th className="py-2 text-right font-medium">达到 85%</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70 text-slate-200">
                        {data.watch_analytics.by_drama.map((d) => (
                          <tr key={`wd-${d.project_id}`}>
                            <td className="max-w-64 truncate py-2 pr-3 font-medium text-slate-100">{d.project_name}</td>
                            <td className="py-2 pr-3 font-mono text-rose-300">{d.views_count}</td>
                            <td className="py-2 pr-3 font-mono text-slate-300">{d.unique_viewers}</td>
                            <td className="py-2 pr-3 font-mono text-cyan-300">{d.hook_3s_samples === 0 ? "—" : percent(d.hook_3s_rate)}</td>
                            <td className="py-2 pr-3 font-mono text-emerald-400">{percent(d.full_watch_rate)}</td>
                            <td className="py-2 pr-3 font-mono text-amber-300">{d.ep1_uv ? percent(d.ep1_to_ep2_rate) : "—"}</td>
                            <td className="py-2 text-right font-mono text-slate-300">{percent(d.completion_rate)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </>
              )
            ) : data.watch_analytics.by_episode.length === 0 ? (
              <p className="py-4 text-center text-xs text-slate-500">暂无单集观看记录</p>
            ) : (
              <>
                <div className="space-y-2 sm:hidden">
                  {data.watch_analytics.by_episode.map((ep) => (
                    <div key={`we-m-${ep.episode_id}`} className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="min-w-0 truncate font-medium text-slate-100">
                          {ep.project_name} · {ep.episode_title}
                        </span>
                        <span className="shrink-0 font-mono text-rose-300">{ep.views_count} 播放</span>
                      </div>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                        <span>UV {ep.unique_viewers}</span>
                        <span>看至片尾 {percent(ep.full_watch_rate)}</span>
                        <span>下集切换 {percent(ep.sequel_rate)}</span>
                        <span>均时 {Math.round(ep.avg_watch_sec)}s</span>
                      </div>
                    </div>
                  ))}
                </div>
                <div className="hidden overflow-x-auto sm:block">
                  <table className="w-full min-w-[560px] text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-800 text-slate-400">
                        <th className="py-2 pr-3 font-medium">剧目 / 分集</th>
                        <th className="py-2 pr-3 font-medium">播放量</th>
                        <th className="py-2 pr-3 font-medium">独立访客</th>
                        <th className="py-2 pr-3 font-medium">看至片尾</th>
                        <th className="py-2 pr-3 font-medium">下集切换率</th>
                        <th className="py-2 text-right font-medium">平均停留</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70 text-slate-200">
                      {data.watch_analytics.by_episode.map((ep) => (
                        <tr key={`we-${ep.episode_id}`}>
                          <td className="max-w-72 truncate py-2 pr-3">
                            <span className="text-slate-400">{ep.project_name} · </span>
                            <span className="text-slate-100">{ep.episode_title}</span>
                          </td>
                          <td className="py-2 pr-3 font-mono text-rose-300">{ep.views_count}</td>
                          <td className="py-2 pr-3 font-mono text-slate-300">{ep.unique_viewers}</td>
                          <td className="py-2 pr-3 font-mono text-emerald-400">{percent(ep.full_watch_rate)}</td>
                          <td className="py-2 pr-3 font-mono text-amber-300">{ep.sequel_rate.toFixed(1)}%</td>
                          <td className="py-2 text-right font-mono text-slate-400">{Math.round(ep.avg_watch_sec)}s</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </div>
        </div>
      )}

      {/* 月度预算 / 日算力软警戒提示 */}
      {data.budget && (data.budget.month_over_budget || data.budget.day_over_cu) && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-700/80 bg-amber-950/40 px-3.5 py-2.5 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div className="min-w-0 space-y-0.5">
            {data.budget.month_over_budget && (
              <div>
                近 30 天累计预估费用已达 ${data.budget.month_cost_usd.toFixed(2)}，达到月度警戒线 ${data.budget.monthly_budget_usd.toFixed(2)}。
              </div>
            )}
            {data.budget.day_over_cu && (
              <div>
                近 24 小时 Colab 算力消耗已达 {data.budget.day_cu.toFixed(2)} CU，达到日警戒线 {data.budget.daily_cu_limit.toFixed(2)} CU。
              </div>
            )}
          </div>
        </div>
      )}

      {/* KPI 卡片 */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {kpis.map(({ label, value, icon: Icon, accent }) => (
          <div key={label} className="rounded-xl border border-slate-800 bg-slate-900 p-3.5">
            <div className="flex items-center justify-between">
              <span className="text-[11px] text-slate-400">{label}</span>
              <Icon className={`h-4 w-4 ${accent}`} />
            </div>
            <div className="mt-2 text-lg font-bold text-slate-100">{value}</div>
          </div>
        ))}
      </div>

      {/* 单集成本与引擎对比看板 */}
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-100">单集成本核算与引擎对比</h3>
          <span className="text-[11px] text-slate-400">
            累计 Colab 消耗 {Number(data.totals.total_cu || 0).toFixed(2)} CU · 近30天 ${Number(data.budget?.month_cost_usd || 0).toFixed(3)}
          </span>
        </div>
        {!data.by_episode || data.by_episode.length === 0 ? (
          <p className="py-4 text-center text-xs text-slate-500">
            暂无分集维度成本记录；执行单镜/批量转动态、1080P 超分或 AI 拆镜后将自动按剧集归集。
          </p>
        ) : (
          <>
            <div className="space-y-2 sm:hidden">
              {data.by_episode.map((ep) => (
                <div
                  key={`ep-m-${ep.episode_id}`}
                  className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 truncate font-medium text-slate-100">
                      {ep.project_name ? `${ep.project_name} · ` : ""}{ep.episode_title}
                    </span>
                    <span className="shrink-0 font-mono text-emerald-300">
                      ${Number(ep.total_cost_usd || 0).toFixed(3)}
                    </span>
                  </div>
                  <div className="mt-1 break-all font-mono text-[11px] text-blue-300">
                    {ep.engines || "-"}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>调用 {ep.ok_calls}/{ep.calls}</span>
                    <span>耗时 {Math.round(Number(ep.total_ms || 0) / 1000)}s</span>
                  </div>
                </div>
              ))}
            </div>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full min-w-[540px] text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2 pr-3 font-medium">项目 / 剧集</th>
                    <th className="py-2 pr-3 font-medium">使用引擎</th>
                    <th className="py-2 pr-3 font-medium">成功 / 调用</th>
                    <th className="py-2 pr-3 font-medium">累计耗时</th>
                    <th className="py-2 text-right font-medium">单集预估成本</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 text-slate-200">
                  {data.by_episode.map((ep) => (
                    <tr key={`ep-${ep.episode_id}`}>
                      <td className="max-w-60 truncate py-2 pr-3">
                        <span className="text-slate-400">{ep.project_name ? `${ep.project_name} · ` : ""}</span>
                        <span className="text-slate-100">{ep.episode_title}</span>
                      </td>
                      <td className="max-w-44 truncate py-2 pr-3 font-mono text-[11px] text-blue-300">
                        {ep.engines || "-"}
                      </td>
                      <td className="py-2 pr-3">
                        <span className="text-emerald-400">{ep.ok_calls}</span> / {ep.calls}
                      </td>
                      <td className="py-2 pr-3 text-slate-400">
                        {Math.round(Number(ep.total_ms || 0) / 1000)}s
                      </td>
                      <td className="py-2 text-right font-mono text-emerald-300">
                        ${Number(ep.total_cost_usd || 0).toFixed(4)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {/* 按引擎分布统计 */}
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h3 className="mb-3 text-sm font-semibold text-slate-100">各引擎调用与成本分布</h3>
        {data.by_engine.length === 0 ? (
          <p className="py-4 text-center text-xs text-slate-500">
            暂无引擎调用记录；运行一次 AI 拆镜、配音试听或提交成片渲染后会立即统计。
          </p>
        ) : (
          <>
            <div className="space-y-2 sm:hidden">
              {data.by_engine.map((row, idx) => (
                <div
                  key={`m-${row.action}-${row.engine}-${row.model}-${idx}`}
                  className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-slate-100">{ACTION_LABELS[row.action] || row.action}</span>
                    <span className="font-mono text-slate-200">${Number(row.total_cost_usd || 0).toFixed(4)}</span>
                  </div>
                  <div className="mt-1 break-all font-mono text-[11px] text-blue-300">
                    {[row.engine, row.model].filter(Boolean).join(" · ") || "-"}
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span>
                      成功 <span className="text-emerald-400">{row.ok_calls}</span> / {row.calls}
                    </span>
                    <span>平均 {Math.round(row.avg_ms || 0)} ms</span>
                  </div>
                </div>
              ))}
            </div>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full min-w-[520px] text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2 pr-3 font-medium">操作类型</th>
                    <th className="py-2 pr-3 font-medium">引擎</th>
                    <th className="py-2 pr-3 font-medium">模型 / 规格</th>
                    <th className="py-2 pr-3 font-medium">成功 / 总次</th>
                    <th className="py-2 pr-3 font-medium">平均耗时</th>
                    <th className="py-2 text-right font-medium">预估费用</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 text-slate-200">
                  {data.by_engine.map((row, idx) => (
                    <tr key={`${row.action}-${row.engine}-${row.model}-${idx}`}>
                      <td className="py-2 pr-3">{ACTION_LABELS[row.action] || row.action}</td>
                      <td className="py-2 pr-3 font-mono text-[11px] text-blue-300">{row.engine || "-"}</td>
                      <td className="max-w-44 truncate py-2 pr-3 font-mono text-[11px] text-slate-300">
                        {row.model || "-"}
                      </td>
                      <td className="py-2 pr-3">
                        <span className="text-emerald-400">{row.ok_calls}</span> / {row.calls}
                      </td>
                      <td className="py-2 pr-3 text-slate-400">{Math.round(row.avg_ms || 0)} ms</td>
                      <td className="py-2 text-right font-mono">${Number(row.total_cost_usd || 0).toFixed(4)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>

      {/* 近期操作审计流水 */}
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-semibold text-slate-100">近期审计流水（最新 50 条）</h3>
          <span className="text-[11px] text-slate-400">
            总调用 {data.totals.calls} 次 · 成功 {data.totals.ok_calls} 次
          </span>
        </div>
        {data.recent.length === 0 ? (
          <p className="py-4 text-center text-xs text-slate-500">暂无审计记录</p>
        ) : (
          <>
            <div className="space-y-2 sm:hidden">
              {data.recent.map((item) => (
                <div
                  key={`m-${item.id}`}
                  className="rounded-lg border border-slate-800 bg-slate-950 p-3 text-xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium text-slate-100">
                      {ACTION_LABELS[item.action] || item.action}
                    </span>
                    <span
                      className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] ${
                        item.status === "ok"
                          ? "bg-emerald-950 text-emerald-400"
                          : "bg-red-950 text-red-300"
                      }`}
                    >
                      {item.status === "ok" ? "成功" : "失败"}
                    </span>
                  </div>
                  <div className="mt-1 break-all font-mono text-[11px] text-slate-300">
                    {[item.engine, item.model].filter(Boolean).join(" · ") || "-"}
                  </div>
                  <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                    <span className="font-mono">{fmtTime(item.created_at)}</span>
                    <span>{item.duration_ms} ms</span>
                  </div>
                  {item.detail && (
                    <div className="mt-1 break-all text-[11px] text-slate-400">{item.detail}</div>
                  )}
                </div>
              ))}
            </div>
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full min-w-[580px] text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800 text-slate-400">
                    <th className="py-2 pr-3 font-medium">时间</th>
                    <th className="py-2 pr-3 font-medium">操作</th>
                    <th className="py-2 pr-3 font-medium">引擎 / 模型</th>
                    <th className="py-2 pr-3 font-medium">状态</th>
                    <th className="py-2 pr-3 font-medium">耗时</th>
                    <th className="py-2 font-medium">详情</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 text-slate-200">
                  {data.recent.map((item) => (
                    <tr key={item.id}>
                      <td className="whitespace-nowrap py-2 pr-3 font-mono text-[11px] text-slate-400">
                        {fmtTime(item.created_at)}
                      </td>
                      <td className="whitespace-nowrap py-2 pr-3">
                        {ACTION_LABELS[item.action] || item.action}
                      </td>
                      <td className="max-w-44 truncate py-2 pr-3 font-mono text-[11px] text-slate-300">
                        {[item.engine, item.model].filter(Boolean).join(" · ") || "-"}
                      </td>
                      <td className="whitespace-nowrap py-2 pr-3">
                        <span
                          className={`rounded-full px-2 py-0.5 text-[10px] ${
                            item.status === "ok"
                              ? "bg-emerald-950 text-emerald-400"
                              : "bg-red-950 text-red-300"
                          }`}
                        >
                          {item.status === "ok" ? "成功" : "失败"}
                        </span>
                      </td>
                      <td className="whitespace-nowrap py-2 pr-3 text-slate-400">{item.duration_ms} ms</td>
                      <td className="max-w-60 truncate py-2 text-slate-400" title={item.detail}>
                        {item.detail || "-"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
