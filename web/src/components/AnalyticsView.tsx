import { useCallback, useEffect, useState } from "react";
import { Activity, AlertTriangle, Database, DollarSign, Film, Layers, RefreshCw, Sparkles, Users } from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type AnalyticsSummary } from "../api/studio";

interface Props {
  onUnauthorized: () => void;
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
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setData(await studioApi.getAnalytics(50));
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    } finally {
      setLoading(false);
    }
  }, [onUnauthorized]);

  useEffect(() => {
    load();
  }, [load]);

  if (!data) {
    return <div className="p-6 text-xs text-slate-400">正在加载数据看板…</div>;
  }

  const kpis = [
    { label: "漫剧系列", value: data.inventory.projects, icon: Layers, accent: "text-blue-400" },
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
    <div className="space-y-4">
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
            onClick={load}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新数据
          </button>
        </div>
      </div>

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
