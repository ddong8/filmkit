import type { TaskItem } from "../api/client";

const BADGE_CLASS: Record<TaskItem["status"], string> = {
  queued: "bg-slate-800 text-slate-300",
  running: "bg-amber-950 text-amber-300",
  succeeded: "bg-emerald-950 text-emerald-400",
  failed: "bg-red-950 text-red-400",
  canceled: "bg-slate-800 text-slate-400",
};

function fmtTime(ts?: number) {
  return ts ? new Date(ts * 1000).toLocaleTimeString() : "-";
}

interface Props {
  tasks: TaskItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}

export function TaskQueuePanel({ tasks, selectedId, onSelect }: Props) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <h2 className="mb-3 text-sm font-semibold text-slate-100">出片队列</h2>
      {tasks.length === 0 ? (
        <p className="text-xs text-slate-400">还没有任务</p>
      ) : (
        <div className="space-y-2 lg:max-h-[42vh] lg:overflow-y-auto lg:pr-1">
          {tasks.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => onSelect(t.id)}
              className={`flex w-full items-center gap-2.5 rounded-md border px-3 py-2.5 text-left transition-colors duration-150 ${
                t.id === selectedId
                  ? "border-[#E12D39] bg-[#181822]"
                  : "border-[#21212C] bg-[#0D0D12] hover:border-[#3A3A4C]"
              }`}
            >
              <span className="shrink-0 text-[11px] text-slate-500">P{t.priority || 0}</span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-slate-100">{t.title}</div>
                <div className="truncate text-[11px] text-slate-400">
                  {t.host} · {fmtTime(t.created_at)}
                </div>
              </div>
              <span
                className={`shrink-0 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                  BADGE_CLASS[t.status]
                }`}
              >
                {t.status}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
