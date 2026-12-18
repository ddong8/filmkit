import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, HardDrive, RefreshCw, ShieldCheck, Trash2 } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type StorageHealthReport } from "../../api/studio";

interface Props {
  onUnauthorized: () => void;
}

export function StorageHealthCard({ onUnauthorized }: Props) {
  const [days, setDays] = useState(7);
  const [data, setData] = useState<StorageHealthReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const load = useCallback(
    async (retDays = days) => {
      setBusy(true);
      setMsg("");
      try {
        setData(await studioApi.getStorageHealth(retDays));
      } catch (err) {
        if (err instanceof UnauthorizedError) return onUnauthorized();
        setMsg(err instanceof Error ? err.message : "读取磁盘状态失败");
      } finally {
        setBusy(false);
      }
    },
    [days, onUnauthorized]
  );

  useEffect(() => {
    load(days);
  }, [load, days]);

  async function runCleanup(dryRun: boolean) {
    setBusy(true);
    setMsg("");
    try {
      const res = await studioApi.cleanupStorage({ dry_run: dryRun, retention_days: days });
      setData(res);
      setMsg(
        dryRun
          ? `预览完成：可安全回收 ${res.reclaimable_count} 项，共 ${res.reclaimable_mb} MB`
          : `清理完成：已删 ${res.deleted_count ?? 0} 项临时缓存，释放 ${res.freed_mb ?? 0} MB`
      );
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setMsg(err instanceof Error ? err.message : "清理失败");
    } finally {
      setBusy(false);
    }
  }

  const pct = data?.disk.used_pct ?? 0;
  const barColor =
    pct >= 90 ? "bg-red-500" : pct >= 80 ? "bg-amber-500" : "bg-emerald-500";

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
          <HardDrive className="h-4 w-4 text-blue-400" />
          <span>存储容量水位与安全缓存治理</span>
          {data?.disk.warning && (
            <span className="inline-flex items-center gap-1 rounded-full border border-amber-700 bg-amber-950/70 px-2 py-0.5 text-[11px] font-medium text-amber-300">
              <AlertTriangle className="h-3 w-3" />
              磁盘已用 {pct}%
            </span>
          )}
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => load(days)}
          className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-50"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
          刷新
        </button>
      </div>

      {data && (
        <div className="mt-3 space-y-3">
          <div>
            <div className="mb-1 flex items-center justify-between text-xs text-slate-300">
              <span>
                已用 {data.disk.used_gb} GB / 共 {data.disk.total_gb} GB（剩余 {data.disk.free_gb} GB）
              </span>
              <span className="font-mono">{pct}%</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
              <div className={`h-full transition-all ${barColor}`} style={{ width: `${Math.min(100, pct)}%` }} />
            </div>
          </div>

          <div className="flex flex-wrap gap-2 text-[11px] text-slate-400">
            {Object.entries(data.breakdown_mb || {}).map(([k, v]) => (
              <span key={k} className="rounded border border-slate-800 bg-slate-950 px-2 py-0.5 font-mono">
                {k}: {v} MB
              </span>
            ))}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2.5 text-xs">
            <label className="flex items-center gap-1.5 text-slate-300">
              <span>保留天数</span>
              <input
                type="number"
                min={0}
                max={90}
                value={days}
                onChange={(e) => setDays(Math.max(0, Math.min(90, Number(e.target.value) || 0)))}
                className="w-16 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100"
              />
            </label>
            <button
              type="button"
              disabled={busy}
              onClick={() => runCleanup(true)}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-50"
            >
              预览可回收 ({data.reclaimable_mb} MB)
            </button>
            <button
              type="button"
              disabled={busy || data.reclaimable_count === 0}
              onClick={() => runCleanup(false)}
              className="inline-flex items-center gap-1 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-40"
            >
              <Trash2 className="h-3.5 w-3.5" />
              清理临时缓存
            </button>
          </div>

          <div className="flex items-center gap-1.5 text-[11px] text-emerald-300/90">
            <ShieldCheck className="h-3.5 w-3.5 shrink-0" />
            <span>{data.protected_note}</span>
          </div>
        </div>
      )}

      {msg && (
        <div className="mt-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200">
          {msg}
        </div>
      )}
    </div>
  );
}
