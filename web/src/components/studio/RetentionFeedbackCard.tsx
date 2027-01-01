import { useEffect, useState, type FormEvent } from "react";
import { Plus, RefreshCw, Sparkles, TrendingUp } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type Episode, type Project, type RetentionFeedbackReport } from "../../api/studio";
import { ScreeningPanel } from "./ScreeningPanel";

interface Props {
  onUnauthorized: () => void;
  revision?: number;
}

const platformLabels: Record<string, string> = {
  weixin_channels: "视频号",
  douyin: "抖音",
  xiaohongshu: "小红书",
  bilibili: "B站",
  kuaishou: "快手",
  youtube: "YouTube",
  tiktok: "TikTok",
};

const rateFields = [
  ["hook_3s_rate", "3 秒留存"],
  ["retention_30s_rate", "30 秒留存"],
  ["completion_rate", "平台完播率"],
] as const;
const summaryFields = [
  ["hook_3s_rate", "3 秒留存"],
  ["retention_30s_rate", "30 秒留存"],
  ["avg_completion_rate", "综合完播率"],
] as const;

const input = "mt-1.5 block min-h-10 w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-xs text-slate-100 outline-none placeholder:text-slate-500 focus:border-cyan-500 focus:ring-2 focus:ring-cyan-500/15";
const action = "inline-flex min-h-9 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-100 transition hover:border-cyan-500 disabled:opacity-50";
const pct = (n: number | null | undefined) => n == null ? "—" : n.toFixed(1) + "%";

function PlatformReport({
  pid, onUnauthorized, revision,
}: Props & { pid: string }) {
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [report, setReport] = useState<RetentionFeedbackReport | null>(null);
  const [lastSync, setLastSync] = useState<number | null>(null);
  const [reload, setReload] = useState(0);
  const [showAdd, setShowAdd] = useState(false);
  const [saving, setSaving] = useState(false);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    Promise.all([
      studioApi.getRetentionFeedback(pid, 90),
      studioApi.listExternalMetrics(pid, 90),
      studioApi.listEpisodes(pid),
    ]).then(([fb, external, eps]) => {
      if (!active) return;
      setReport(fb);
      setEpisodes(eps.episodes);
      setLastSync(external.agent_last_sync?.synced_at ?? null);
    }).catch((err) => {
      if (!active) return;
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setError("读取剧目数据失败，请刷新后重试。");
    }).finally(() => {
      if (active) setLoading(false);
    });
    return () => { active = false; };
  }, [pid, revision, reload, onUnauthorized]);

  async function saveMetric(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || loading || !report) return;
    const form = new FormData(event.currentTarget);
    const text = (name: string) => String(form.get(name) ?? "").trim();
    const number = (name: string) => text(name) === "" ? undefined : Number(text(name));
    setError("");
    setNotice("");
    if (!Number.isSafeInteger(number("views")) || !text("views")) {
      setError("请填写平台实际记录的播放次数。");
      return;
    }
    setSaving(true);
    try {
      const saved = await studioApi.addExternalMetric(pid, {
        platform: text("platform"),
        episode_id: text("episode_id"),
        version: text("version"),
        window: text("window") || "cumulative",
        views: Number(text("views")),
        hook_3s_rate: number("hook_3s_rate"),
        retention_30s_rate: number("retention_30s_rate"),
        completion_rate: number("completion_rate"),
        avg_watch_sec: number("avg_watch_sec"),
        note: text("note"),
      });
      setReport(saved.feedback);
      setReload((n) => n + 1);
      setShowAdd(false);
      setNotice(saved.saved_count ? "战报已保存，当前剧目数据已更新。" : "这份战报已记录，未重复计入。");
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setError(err instanceof Error ? err.message : "保存失败，请检查填写内容。");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="min-w-0 space-y-3 border-t border-slate-800 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h4 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <TrendingUp className="h-4 w-4 text-emerald-400" />近 90 天 · 本剧留存
          </h4>
          <p className="mt-1 text-[11px] leading-relaxed text-slate-400">
            站内按访客与剧集去重，站外按平台有效播放量加权。综合数据仅用于发现线索，请分渠道比较版本。
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setReload((n) => n + 1)} className={action} disabled={loading || saving} aria-label="刷新本剧留存">
            <RefreshCw className={loading ? "h-3.5 w-3.5 animate-spin" : "h-3.5 w-3.5"} />
          </button>
          <button type="button" aria-expanded={showAdd} className={action} disabled={saving}
            onClick={() => { setShowAdd(!showAdd); setNotice(""); }}>
            <Plus className="h-3.5 w-3.5" />{showAdd ? "取消录入" : "录入外部平台战报"}
          </button>
        </div>
      </div>

      {showAdd && (
        <form onSubmit={saveMetric} className="min-w-0 rounded-xl border border-slate-700 bg-slate-950/60 p-3 text-xs text-slate-300 sm:p-4">
          <p className="mb-3 leading-relaxed text-slate-400">
            只填平台实际提供的指标。留空表示未提供，填 0 表示实测为零。相同平台、剧集与版本按最后录入的统计窗口汇总。
          </p>
          <fieldset disabled={loading || saving || !report} className="grid min-w-0 grid-cols-2 gap-3 lg:grid-cols-4 [&>label]:min-w-0">
            <label>平台
              <select name="platform" className={input} required defaultValue="">
                <option disabled value="">选择平台</option>
                {Object.entries(platformLabels).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
              </select>
            </label>
            <label>剧集
              <select name="episode_id" className={input}>
                <option value="">全剧汇总</option>
                {episodes.map((ep) => <option key={ep.id} value={ep.id}>{ep.title}</option>)}
              </select>
            </label>
            <label>剪辑版本<input name="version" placeholder="版本名称" maxLength={64} className={input} /></label>
            <label>统计窗口<input name="window" placeholder="默认累计" maxLength={64} className={input} /></label>
            <label>播放次数<input name="views" type="number" inputMode="numeric" min={0} step={1} required className={input} /></label>
            {rateFields.map(([id, name]) => (
              <label key={id}>{name}（%）<input name={id} type="number" inputMode="decimal" min={0} max={100} step="0.01" className={input} /></label>
            ))}
            <label>平均观看（秒）<input name="avg_watch_sec" type="number" inputMode="decimal" min={0} step="any" className={input} /></label>
            <label className="lg:col-span-3">来源备注<input name="note" maxLength={240} placeholder="作品编号或统计来源" className={input} /></label>
            <button type="submit" disabled={loading || saving} className="col-span-2 min-h-10 rounded-lg bg-blue-600 px-4 font-medium text-white hover:bg-blue-500 disabled:opacity-50 lg:col-span-4 lg:justify-self-end">
              {saving ? "保存中…" : "保存并反哺"}
            </button>
          </fieldset>
        </form>
      )}
      {error && <p role="alert" className="break-words text-xs text-rose-300">{error}</p>}
      {notice && <p role="status" className="text-xs text-emerald-300">{notice}</p>}
      {report && (
        <>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-4">
            {summaryFields.map(([key, title]) => {
              const count = report.metric_samples?.[key] ?? 0;
              return (
                <div key={key} className="min-w-0 rounded-xl border border-slate-800 bg-slate-950/80 p-3 tabular-nums">
                  <div className="text-xs text-slate-400">{title}</div>
                  <div className="my-1 text-lg font-semibold text-slate-100">{count ? pct(report.metrics[key]) : "—"}</div>
                  <div className="break-words text-[11px] text-slate-400">
                    {count ? count.toLocaleString() + " 个样本" : "暂无适用样本"}
                    {count > 0 && report.metric_sufficient?.[key] === false && (
                      <span className="ml-1 text-amber-300">仅供观察</span>
                    )}
                  </div>
                </div>
              );
            })}
            <div className="min-w-0 rounded-xl border border-slate-800 bg-slate-950/80 p-3 tabular-nums">
              <div className="text-xs text-slate-400">播放记录</div>
              <div className="my-1 break-words text-lg font-semibold text-slate-100">{report.sample_views.toLocaleString()}</div>
              <div className="break-words text-[11px] text-slate-400">站外 {(report.external_views ?? 0).toLocaleString()} 次</div>
            </div>
          </div>
          <div className="rounded-lg bg-slate-950/60 p-3 text-xs leading-relaxed text-slate-300">
            <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
              <span className={report.sample_sufficient ? "text-emerald-300" : "text-amber-300"}>
                {report.sample_sufficient ? "下一集仅参考样本充足的指标" : "样本积累中 · 暂不影响下一集"}
              </span>
              {lastSync && <span className="text-[11px] text-slate-400">最近同步 {new Date(lastSync * 1000).toLocaleString("zh-CN")}</span>}
            </div>
            {report.directives.map((line, index) => <p key={index}>{line}</p>)}
          </div>
          {!!report.segments?.length && (
            <details className="min-w-0 rounded-lg border border-slate-800 bg-slate-950/60 text-xs">
              <summary className="cursor-pointer p-3 font-medium text-slate-200">按渠道和剪辑版本查看 · {report.segments.length} 组</summary>
              <div className="max-h-96 divide-y divide-slate-800 overflow-y-auto px-3">
                <p className="pb-3 text-[11px] leading-relaxed text-slate-400">
                  按已上报的剧集和版本明细统计，不重复叠加对应的全剧汇总和未分版本总量。横线表示未提供。
                </p>
                {report.segments.map((row) => (
                  <div key={JSON.stringify([row.platform, row.episode_id, row.version])} className="grid min-w-0 gap-2 py-3 sm:grid-cols-2">
                    <div className="min-w-0 break-words text-slate-300">
                      <span className="font-medium text-cyan-300">{platformLabels[row.platform] ?? row.platform}</span>
                      {" · "}{row.episode_id ? episodes.find((ep) => ep.id === row.episode_id)?.title || "存档剧集" : "全剧汇总"}
                      <div className="mt-1 text-[11px] text-slate-400">{row.version || "未标版本"} · {row.window === "cumulative" ? "累计" : row.window} · {row.views.toLocaleString()} 次播放</div>
                    </div>
                    <div className="grid grid-cols-3 gap-1">
                      {rateFields.map(([id, name]) => (
                        <div key={id} className="min-w-0 text-[11px] text-slate-400">
                          {name}<div className="mt-1 text-xs tabular-nums text-slate-100">{pct(row[id])}</div>
                        </div>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </details>
          )}
        </>
      )}
    </div>
  );
}

export function RetentionFeedbackCard({ onUnauthorized, revision }: Props) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedPid, setSelectedPid] = useState("");
  const [error, setError] = useState(false);
  useEffect(() => {
    let active = true;
    studioApi.listProjects().then(({ projects: list }) => {
      if (!active) return;
      setError(false);
      setProjects(list);
      setSelectedPid((id) => list.some((p) => p.id === id) ? id : list[0]?.id ?? "");
    }).catch((err) => {
      if (!active) return;
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setError(true);
    });
    return () => { active = false; };
  }, [onUnauthorized, revision]);

  if (error) return <p role="alert" className="text-xs text-rose-300">读取剧目列表失败，请刷新数据。</p>;
  if (!selectedPid) return null;

  return (
    <section className="min-w-0 space-y-4 rounded-2xl border border-slate-800 bg-slate-900 p-3 sm:p-5">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-3">
        <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          <Sparkles className="h-4 w-4 shrink-0 text-amber-400" />观众留存数据反哺编剧室
        </h3>
        <select aria-label="选择复盘剧目" value={selectedPid} onChange={(e) => setSelectedPid(e.target.value)}
          className="min-h-10 w-full min-w-0 max-w-full truncate rounded-lg border border-slate-700 bg-slate-950 px-3 text-xs text-slate-100 focus:border-cyan-500 sm:w-72">
          {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
        </select>
      </div>
      <ScreeningPanel key={selectedPid} pid={selectedPid} />
      <PlatformReport key={"report-" + selectedPid} pid={selectedPid} onUnauthorized={onUnauthorized} revision={revision} />
    </section>
  );
}
