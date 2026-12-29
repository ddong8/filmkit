import { useEffect, useState } from "react";
import { Sparkles, TrendingUp } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type Project, type RetentionFeedbackReport } from "../../api/studio";

interface Props {
  onUnauthorized: () => void;
}

export function RetentionFeedbackCard({ onUnauthorized }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedPid, setSelectedPid] = useState<string>("");
  const [report, setReport] = useState<RetentionFeedbackReport | null>(null);

  useEffect(() => {
    studioApi
      .listProjects()
      .then((res) => {
        const list = res.projects || [];
        setProjects(list);
        if (list.length > 0) setSelectedPid(list[0].id);
      })
      .catch((err) => {
        if (err instanceof UnauthorizedError) onUnauthorized();
      });
  }, [onUnauthorized]);

  useEffect(() => {
    if (!selectedPid) return;
    studioApi
      .getRetentionFeedback(selectedPid, 30)
      .then(setReport)
      .catch((err) => {
        if (err instanceof UnauthorizedError) onUnauthorized();
      });
  }, [selectedPid, onUnauthorized]);

  if (projects.length === 0) return null;

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Sparkles className="h-4 w-4 shrink-0 text-amber-400" />
            观众留存数据反哺编剧室（自动注入下一集创作）
          </h3>
          <p className="mt-0.5 text-[11px] text-slate-400">
            实时诊断公开站 3 秒留存、30 秒留存与完播瓶颈，生成编剧室下一集钩子与节奏优化指令
          </p>
        </div>
        <select
          value={selectedPid}
          onChange={(e) => setSelectedPid(e.target.value)}
          className="min-h-8 max-w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-100"
        >
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
      </div>

      {report && (
        <div className="space-y-2.5">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">3 秒留存率</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.hook_3s_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">30 秒留存率</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.retention_30s_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">平均完播率</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.avg_completion_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">诊断样本</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.sample_views} 次（{report.scope === "project" ? "本项目" : report.scope === "global" ? "全站" : "冷启动"}）
              </div>
            </div>
          </div>

          <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950 p-3">
            <div className="flex items-center gap-1.5 text-xs font-medium text-slate-200">
              <TrendingUp className="h-3.5 w-3.5 text-emerald-400" />
              下一集编剧室自动注入建议
            </div>
            {report.directives.map((d, i) => (
              <div key={i} className="text-xs leading-relaxed text-slate-300">
                {i + 1}) {d}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
