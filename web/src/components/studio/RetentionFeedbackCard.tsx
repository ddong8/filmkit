import { useEffect, useState } from "react";
import { Plus, Sparkles, TrendingUp } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type ExternalPlatformMetric,
  type Project,
  type RetentionFeedbackReport,
} from "../../api/studio";

interface Props {
  onUnauthorized: () => void;
}

const PLATFORM_LABELS: Record<string, string> = {
  weixin_channels: "视频号",
  douyin: "抖音",
  xiaohongshu: "小红书",
  bilibili: "B站",
  kuaishou: "快手",
  youtube: "YouTube",
  tiktok: "TikTok",
};

export function RetentionFeedbackCard({ onUnauthorized }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedPid, setSelectedPid] = useState<string>("");
  const [report, setReport] = useState<RetentionFeedbackReport | null>(null);
  const [extItems, setExtItems] = useState<ExternalPlatformMetric[]>([]);
  const [agentSync, setAgentSync] = useState<{ agent_id?: string; synced_at?: number; saved_count?: number } | null>(null);
  const [showAdd, setShowAdd] = useState(false);
  const [platform, setPlatform] = useState("weixin_channels");
  const [views, setViews] = useState("1000");
  const [hook3s, setHook3s] = useState("58");
  const [stay30s, setStay30s] = useState("36");
  const [compRate, setCompRate] = useState("24");
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState<string>("");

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
    Promise.all([
      studioApi.getRetentionFeedback(selectedPid, 90),
      studioApi.listExternalMetrics(selectedPid, 90),
    ])
      .then(([fb, ex]) => {
        setReport(fb);
        setExtItems(ex.items || []);
        setAgentSync(ex.agent_last_sync || null);
      })
      .catch((err) => {
        if (err instanceof UnauthorizedError) onUnauthorized();
      });
  }, [selectedPid, onUnauthorized]);

  async function handleSaveMetric() {
    if (!selectedPid) return;
    setSaving(true);
    setNotice("");
    try {
      const res = await studioApi.addExternalMetric(selectedPid, {
        platform,
        views: Math.max(0, Number(views) || 0),
        hook_3s_rate: Math.max(0, Math.min(100, Number(hook3s) || 0)),
        retention_30s_rate: Math.max(0, Math.min(100, Number(stay30s) || 0)),
        completion_rate: Math.max(0, Math.min(100, Number(compRate) || 0)),
      });
      setReport(res.feedback);
      setExtItems((prev) => [...res.items, ...prev]);
      setShowAdd(false);
      setNotice("已录入外部平台战报并刷新编剧室反哺建议");
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice(err instanceof Error ? err.message : "录入失败");
    } finally {
      setSaving(false);
    }
  }

  if (projects.length === 0) return null;

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Sparkles className="h-4 w-4 shrink-0 text-amber-400" />
            观众留存数据反哺编剧室（融合自有站 + 视频号/抖音/B站战报）
          </h3>
          <p className="mt-0.5 text-[11px] text-slate-400">
            按真实播放量加权融合多平台 3 秒留存与完播率，自动注入下一集编剧室钩子与节奏约束
            {agentSync?.synced_at ? (
              <span className="ml-2 rounded bg-emerald-950/70 px-1.5 py-0.5 text-[10px] text-emerald-300">
                代理自动回采已同步（{agentSync.saved_count ?? 0} 条）
              </span>
            ) : null}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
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
          <button
            type="button"
            onClick={() => setShowAdd((v) => !v)}
            className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500"
          >
            <Plus className="h-3.5 w-3.5" />
            录入外部平台战报
          </button>
        </div>
      </div>

      {showAdd && (
        <div className="grid grid-cols-2 gap-2.5 rounded-lg border border-slate-800 bg-slate-950 p-3 [&>*]:min-w-0 sm:grid-cols-6">
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">平台</label>
            <select
              value={platform}
              onChange={(e) => setPlatform(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100"
            >
              {Object.entries(PLATFORM_LABELS).map(([k, lbl]) => (
                <option key={k} value={k}>
                  {lbl}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">播放量</label>
            <input
              type="number"
              min={0}
              value={views}
              onChange={(e) => setViews(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">3秒留存 (%)</label>
            <input
              type="number"
              min={0}
              max={100}
              value={hook3s}
              onChange={(e) => setHook3s(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">30秒留存 (%)</label>
            <input
              type="number"
              min={0}
              max={100}
              value={stay30s}
              onChange={(e) => setStay30s(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">完播率 (%)</label>
            <input
              type="number"
              min={0}
              max={100}
              value={compRate}
              onChange={(e) => setCompRate(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-100"
            />
          </div>
          <div className="flex items-end">
            <button
              type="button"
              disabled={saving}
              onClick={handleSaveMetric}
              className="w-full rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
            >
              {saving ? "保存中…" : "保存并反哺"}
            </button>
          </div>
        </div>
      )}

      {notice && <div className="text-xs text-emerald-400">{notice}</div>}

      {report && (
        <div className="space-y-2.5">
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">融合 3 秒留存</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.hook_3s_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">融合 30 秒留存</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.retention_30s_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">融合完播率</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.metrics.avg_completion_rate.toFixed(1)}%
              </div>
            </div>
            <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
              <div className="text-[11px] text-slate-400">有效样本播放</div>
              <div className="mt-1 text-sm font-semibold text-slate-100">
                {report.sample_views.toLocaleString()} 次
              </div>
              {extItems.length > 0 && (
                <div className="mt-0.5 text-[10px] text-cyan-400">
                  含外部战报 {extItems.length} 条
                </div>
              )}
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
