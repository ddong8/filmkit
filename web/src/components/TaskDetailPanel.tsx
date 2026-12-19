import { useEffect, useRef } from "react";
import { Download, RotateCcw, Square, Trash2 } from "lucide-react";
import type { TaskItem } from "../api/client";

interface Props {
  task: TaskItem | null;
  logs: string[];
  onAction: (action: "cancel" | "retry" | "delete") => void;
}

function fmtTime(ts?: number) {
  return ts ? new Date(ts * 1000).toLocaleTimeString() : "-";
}

function fmtDur(t1?: number, t2?: number) {
  return t1 && t2 ? `${((t2 - t1) / 60).toFixed(1)} 分` : "-";
}

export function TaskDetailPanel({ task, logs, onAction }: Props) {
  const logRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (logRef.current) {
      logRef.current.scrollTop = logRef.current.scrollHeight;
    }
  }, [logs]);

  if (!task) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h2 className="mb-2 text-sm font-semibold text-slate-100">任务详情与成片</h2>
        <p className="text-xs text-slate-400">点选一个任务查看实时日志与成片播放</p>
      </div>
    );
  }

  const hasFilm = task.status === "succeeded" && Boolean(task.final_output);

  return (
    <div id="task-detail" className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex items-center gap-2">
        <h2 className="min-w-0 flex-1 truncate text-base font-semibold text-slate-100">
          {task.title}
        </h2>
        <span className="shrink-0 rounded-full bg-slate-800 px-2.5 py-0.5 text-xs text-slate-200">
          {task.status}
        </span>
      </div>

      <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-400">
        <span>id {task.id}</span>
        <span className="break-all">{task.host}</span>
        <span>开始 {fmtTime(task.started_at)}</span>
        <span>用时 {fmtDur(task.started_at, task.finished_at)}</span>
      </div>

      <div className="mt-3 flex flex-wrap gap-2">
        {(task.status === "queued" || task.status === "running") && (
          <button
            type="button"
            onClick={() => onAction("cancel")}
            className="inline-flex min-h-9 items-center gap-1 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-500"
          >
            <Square className="h-3.5 w-3.5" />
            取消
          </button>
        )}
        {["succeeded", "failed", "canceled"].includes(task.status) && (
          <button
            type="button"
            onClick={() => onAction("retry")}
            className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            重跑
          </button>
        )}
        <button
          type="button"
          onClick={() => onAction("delete")}
          className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-300 hover:border-red-500 hover:text-red-300"
        >
          <Trash2 className="h-3.5 w-3.5" />
          删除
        </button>
      </div>

      {task.error && (
        <pre className="mt-3 whitespace-pre-wrap break-all rounded-lg border border-red-900/60 bg-red-950/40 p-2.5 text-xs text-red-300">
          {task.error}
        </pre>
      )}

      <div className="mt-3">
        <div className="mb-1 text-xs text-slate-400">实时日志</div>
        <div
          ref={logRef}
          className="h-56 overflow-y-auto whitespace-pre-wrap break-all rounded-lg border border-slate-800 bg-slate-950 p-2.5 font-mono text-xs text-slate-300"
        >
          {logs.length === 0 ? "等待日志…" : logs.join("\n")}
        </div>
      </div>

      {hasFilm && (
        <div className="mt-4">
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-slate-300">成片预览</span>
            <a
              href={`/api/film?id=${encodeURIComponent(task.id)}&download=1`}
              download
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1 text-xs text-slate-200 hover:border-blue-500"
            >
              <Download className="h-3.5 w-3.5" />
              下载 MP4
            </a>
          </div>
          <video
            key={task.id}
            controls
            playsInline
            preload="metadata"
            src={`/api/film?id=${encodeURIComponent(task.id)}#t=0.1`}
            className="max-h-[65dvh] w-full rounded-lg bg-black lg:max-h-96"
          />
        </div>
      )}
    </div>
  );
}
