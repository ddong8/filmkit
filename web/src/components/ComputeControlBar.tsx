import { useCallback, useEffect, useState } from "react";
import {
  Check,
  Clock,
  Copy,
  Cpu,
  Download,
  Link2,
  Power,
  RefreshCw,
  Square,
  Terminal,
  X,
} from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type ColabAccountOverview, type ComputeState } from "../api/studio";

interface Props {
  authenticated: boolean;
  onUnauthorized: () => void;
}

function fmtDuration(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  if (m > 0) return `${m}m ${String(r).padStart(2, "0")}s`;
  return `${r}s`;
}

function shortGpuName(raw: string): string {
  if (!raw) return "GPU";
  const m = raw.match(/(A100|H100|L4|T4|V100|4090\s*D?|4090|3090|A6000|RTX\s*\w+)/i);
  return m ? m[1].toUpperCase() : raw.slice(0, 14);
}

const MODEL_PRESETS = [
  { id: "h3_bf16,h3_ref2va_bf16,seedvr2_fp16", label: "MiniMax-H3 BF16 高精 + ref2va BF16 + SeedVR2 FP16（80G/96G 旗舰推荐）" },
  { id: "h3_bf16,h3_ref2va_bf16", label: "仅 MiniMax-H3 BF16 高精 + ref2va BF16（先出 768P 剧情版）" },
  { id: "h3,h3_ref2va,seedvr2_fp16", label: "MiniMax-H3 INT8 速出 + ref2va 声纹锁 + SeedVR2 7B FP16（省时/双路）" },
  { id: "h3,seedvr2_fp16", label: "MiniMax-H3 INT8 + SeedVR2 7B FP16 1080P" },
  { id: "h3,seedvr2", label: "MiniMax-H3 INT8 + SeedVR2 7B INT8（24G L4 均衡版）" },
  { id: "infinitetalk,seedvr2_fp16", label: "InfiniteTalk 对口型 + Wan 2.1 I2V + SeedVR2 7B FP16" },
  { id: "seedvr2_fp16", label: "仅 SeedVR2 7B FP16 最高画质超分（~17G，约 1 分钟）" },
  { id: "seedvr2_sharp_fp16", label: "仅 SeedVR2 7B Sharp FP16 锐利最高画质（~17G）" },
  { id: "wan22_i2v,seedvr2_fp16", label: "Wan 2.2 I2V 图生视频 + SeedVR2 FP16（A100）" },
  { id: "seedvr2", label: "仅 SeedVR2 7B INT8 超分（~8.2G，25 秒速启）" },
];

export function ComputeControlBar({ authenticated, onUnauthorized }: Props) {
  const [state, setState] = useState<ComputeState | null>(null);
  const [account, setAccount] = useState<ColabAccountOverview | null>(null);
  const [open, setOpen] = useState(false);
  const [models, setModels] = useState("h3_bf16,h3_ref2va_bf16,seedvr2_fp16");
  const [busyAction, setBusyAction] = useState<string>("");
  const [errMsg, setErrMsg] = useState<string>("");
  const [copied, setCopied] = useState(false);
  const [showBind, setShowBind] = useState(false);
  const [bindComfyUrl, setBindComfyUrl] = useState("");
  const [bindCtrlUrl, setBindCtrlUrl] = useState("");
  const [bindCtrlToken, setBindCtrlToken] = useState("");

  const fetchStatus = useCallback(async () => {
    try {
      const res = await studioApi.computeStatus();
      setState(res.compute);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }, [onUnauthorized]);

  const fetchAccount = useCallback(async (refresh = false) => {
    try {
      const res = await studioApi.computeAccount(refresh);
      setAccount(res.account);
      setState(res.compute);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    }
  }, [onUnauthorized]);

  useEffect(() => {
    if (!authenticated) return;
    fetchStatus();
    fetchAccount(false);
  }, [authenticated, fetchStatus, fetchAccount]);

  useEffect(() => {
    if (!authenticated) return;
    let inflight = false;
    const active = state && state.status !== "offline" && state.status !== "error";
    const interval = active || open ? 3000 : 12000;
    const t = setInterval(() => {
      if (document.hidden || inflight) return;
      inflight = true;
      fetchStatus().finally(() => {
        inflight = false;
      });
    }, interval);
    return () => clearInterval(t);
  }, [authenticated, state?.status, open, fetchStatus]);

  async function runAction(tag: string, fn: () => Promise<{ compute: ComputeState }>): Promise<boolean> {
    setBusyAction(tag);
    setErrMsg("");
    try {
      const res = await fn();
      setState(res.compute);
      return true;
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
      else setErrMsg(err instanceof Error ? err.message : "操作失败");
      return false;
    } finally {
      setBusyAction("");
    }
  }

  function handleCopyUrl(url: string) {
    navigator.clipboard?.writeText(url).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    });
  }

  const st = state?.status || "offline";
  const isRunning = st === "ready";
  const isTransitional = st === "connecting" || st === "awaiting_gpu" || st === "booting" || st === "stopping";

  const dotClass =
    st === "ready"
      ? "bg-emerald-400"
      : st === "awaiting_gpu" || st === "connecting" || st === "booting"
      ? "bg-amber-400 animate-pulse"
      : st === "stopping" || st === "error"
      ? "bg-red-400"
      : "bg-slate-500";

  const pillBorder =
    st === "ready"
      ? "border-emerald-700/70 bg-emerald-950/50 text-emerald-200"
      : st === "awaiting_gpu" || st === "connecting" || st === "booting"
      ? "border-amber-700/70 bg-amber-950/50 text-amber-200"
      : st === "error"
      ? "border-red-700/70 bg-red-950/50 text-red-200"
      : "border-[#282836] bg-[#14141D] text-[#C8C6D0] hover:border-[#4A4A5E] hover:text-[#F6F4EF]";

  const pillLabel =
    st === "ready"
      ? `${shortGpuName(state?.gpu || "")} · 余 ${state?.vram_free_gb ?? 0}G`
      : st === "awaiting_gpu"
      ? "待切 GPU"
      : st === "connecting"
      ? "连接 Colab…"
      : st === "booting"
      ? "部署算力…"
      : st === "stopping"
      ? "关闭中…"
      : st === "error"
      ? "算力异常"
      : "云算力";

  const vramUsed = Math.max(0, (state?.vram_total_gb || 0) - (state?.vram_free_gb || 0));
  const vramPct =
    state && state.vram_total_gb > 0 ? Math.min(100, Math.round((vramUsed / state.vram_total_gb) * 100)) : 0;

  return (
    <>
      <button
        type="button"
        onClick={() => {
          setOpen(true);
          fetchStatus();
        }}
        className={`inline-flex min-h-8 max-w-full items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition ${pillBorder}`}
      >
        <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} />
        <Cpu className="h-3.5 w-3.5 shrink-0" />
        <span className="truncate">{pillLabel}</span>
      </button>

      {open && (
        <div
          className="fixed inset-0 z-40 flex items-end justify-center bg-black/70 sm:items-center sm:p-4"
          onClick={() => setOpen(false)}
        >
          <div
            className="flex max-h-[90dvh] w-full max-w-2xl flex-col overflow-hidden rounded-t-2xl border border-slate-700 bg-slate-900 shadow-2xl sm:rounded-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            {/* 面板标题栏 */}
            <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
              <div className="flex min-w-0 items-center gap-2.5">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-800 text-blue-400">
                  <Cpu className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <h2 className="truncate text-sm font-semibold text-slate-100">
                    按需云算力调度（Colab Pro）
                  </h2>
                  <p className="truncate text-[11px] text-slate-400">
                    {state?.stage || "未启动，需要渲染 H3 / SeedVR2 时再一键拉起"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-800 hover:text-slate-100"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            {/* 内容滚动区 */}
            <div className="flex-1 space-y-4 overflow-y-auto p-4">
              {/* Colab 账户真实额度与活跃云端实例 */}
              {account && (
                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <div className="flex flex-wrap items-center gap-3">
                      <span className="text-slate-300">
                        Colab 余额：
                        <strong className="ml-1 font-semibold tabular-nums text-emerald-300">
                          {account.balance_cu != null ? `${account.balance_cu.toFixed(2)} CU` : "--"}
                        </strong>
                      </span>
                      <span className="tabular-nums text-slate-400">
                        速率：{account.usage_rate_per_hr != null ? `${account.usage_rate_per_hr.toFixed(2)} CU/时` : "--"}
                      </span>
                      <span className="tabular-nums text-slate-400">
                        在线实例：{account.active_assignments} 台
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => fetchAccount(true)}
                      className="inline-flex items-center gap-1 rounded border border-slate-700 px-2 py-0.5 text-[11px] text-slate-300 hover:border-blue-500"
                    >
                      <RefreshCw className="h-3 w-3" />
                      同步额度
                    </button>
                  </div>
                  {account.sessions.length > 0 && (
                    <div className="space-y-1.5 border-t border-slate-800 pt-2">
                      {account.sessions.map((s) => (
                        <div key={s.endpoint || s.name} className="flex items-center justify-between gap-2 text-[11px]">
                          <span className="min-w-0 truncate text-slate-300">
                            {s.name || "云端实例"} · {s.hardware || "GPU"} ({s.endpoint || s.raw})
                          </span>
                          <button
                            type="button"
                            disabled={busyAction !== ""}
                            onClick={async () => {
                              setBusyAction("stop-sess");
                              try {
                                const r = await studioApi.computeStopSession(s.name, s.endpoint);
                                setState(r.compute);
                                setAccount(r.account);
                              } catch (err) {
                                if (err instanceof UnauthorizedError) onUnauthorized();
                                else setErrMsg(err instanceof Error ? err.message : "释放实例失败");
                              } finally {
                                setBusyAction("");
                              }
                            }}
                            className="shrink-0 rounded bg-red-600 px-2 py-0.5 text-[11px] font-medium text-white hover:bg-red-500 disabled:opacity-50"
                          >
                            释放停表
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {/* 实时资源卡 */}
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="text-[11px] text-slate-400">运行状态</div>
                  <div className="mt-1 flex items-center gap-1.5 text-sm font-semibold text-slate-100">
                    <span className={`h-2 w-2 shrink-0 rounded-full ${dotClass}`} />
                    <span className="truncate">
                      {st === "ready"
                        ? "运行中"
                        : st === "awaiting_gpu"
                        ? "等待切卡"
                        : st === "booting" || st === "connecting"
                        ? "部署中"
                        : st === "stopping"
                        ? "关机中"
                        : st === "error"
                        ? "失败"
                        : "已关闭"}
                    </span>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="text-[11px] text-slate-400">云端 GPU</div>
                  <div className="mt-1 truncate text-sm font-semibold text-slate-100">
                    {state?.gpu ? shortGpuName(state.gpu) : "--"}
                  </div>
                  <div className="truncate text-[11px] text-slate-500">
                    {state?.vram_total_gb ? `${state.vram_free_gb} / ${state.vram_total_gb} GB 空闲` : "未分配"}
                  </div>
                </div>

                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="text-[11px] text-slate-400">本次计费时长</div>
                  <div className="mt-1 text-sm font-semibold text-slate-100">
                    {state?.uptime_sec ? fmtDuration(state.uptime_sec) : "0s"}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    约 {state?.est_cu_used?.toFixed(2) ?? "0.00"} 单元
                  </div>
                </div>

                <div className="rounded-xl border border-slate-800 bg-slate-950 p-3">
                  <div className="text-[11px] text-slate-400">闲置自动关机</div>
                  <div className="mt-1 text-sm font-semibold text-slate-100">
                    {st === "ready"
                      ? state?.busy
                        ? "任务运行中"
                        : state?.auto_shutdown_in_sec !== null && state?.auto_shutdown_in_sec !== undefined
                        ? fmtDuration(state.auto_shutdown_in_sec)
                        : "未开启"
                      : state?.auto_shutdown_min
                      ? `${state.auto_shutdown_min} 分钟`
                      : "未开启"}
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {state?.has_control_channel ? "双通道保护" : "本地 MCP 管控"}
                  </div>
                </div>
              </div>

              {/* 显存条 & 隧道地址 */}
              {isRunning && state && (
                <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950 p-3">
                  {state.vram_total_gb > 0 && (
                    <div>
                      <div className="mb-1 flex flex-wrap items-center justify-between gap-1 text-xs">
                        <span className="min-w-0 truncate text-slate-300">{state.gpu}</span>
                        <span className="shrink-0 text-slate-400">
                          已用 {vramUsed.toFixed(1)}G / {state.vram_total_gb}G（利用率 {state.gpu_util}%）
                        </span>
                      </div>
                      <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                        <div
                          className="h-full rounded-full bg-emerald-500 transition-all"
                          style={{ width: `${vramPct}%` }}
                        />
                      </div>
                    </div>
                  )}

                  {state.comfy_url && (
                    <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-2">
                      <span className="shrink-0 text-[11px] text-slate-400">ComfyUI 隧道</span>
                      <code className="min-w-0 flex-1 truncate text-xs text-blue-300">
                        {state.comfy_url}
                      </code>
                      <button
                        type="button"
                        onClick={() => handleCopyUrl(state.comfy_url)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-md border border-slate-700 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500"
                      >
                        {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
                        {copied ? "已复制" : "复制"}
                      </button>
                    </div>
                  )}
                </div>
              )}

              {/* awaiting_gpu 专属引导卡 */}
              {st === "awaiting_gpu" && (
                <div className="space-y-2 rounded-xl border border-amber-700/70 bg-amber-950/40 p-3.5 text-xs text-amber-100">
                  <div className="font-semibold text-amber-200">
                    已连接本机 Chrome 中的 Colab，请切换为 GPU 运行时
                  </div>
                  <ol className="list-decimal space-y-1 pl-4 text-amber-100/90">
                    <li>切到刚打开的 Chrome Colab 标签页，点击顶部菜单「代码执行程序 → 更改运行时类型」。</li>
                    <li>选择 A100（推荐全量正片）或 L4（性价比超分/调试）并保存。</li>
                    <li>本系统每 3 秒自动检测，显卡就绪后将自动安装 ComfyUI、拉取权重并接入工作台。</li>
                  </ol>
                  <button
                    type="button"
                    disabled={busyAction !== ""}
                    onClick={() => runAction("check", () => studioApi.computeCheckGpu())}
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-amber-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    已切好，立即检测 GPU
                  </button>
                </div>
              )}

              {/* 主控按钮区 */}
              <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950 p-3.5">
                {!isRunning && !isTransitional && (
                  <div>
                    <label className="mb-1 block text-xs text-slate-400">本次拉取模型包</label>
                    <select
                      value={models}
                      onChange={(e) => setModels(e.target.value)}
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100"
                    >
                      {MODEL_PRESETS.map((p) => (
                        <option key={p.id} value={p.id}>
                          {p.label}
                        </option>
                      ))}
                    </select>
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-2">
                  {!isRunning && !isTransitional && (
                    <button
                      type="button"
                      disabled={busyAction !== ""}
                      onClick={() => runAction("start", () => studioApi.computeStart(models))}
                      className="inline-flex min-h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
                    >
                      <Power className="h-4 w-4" />
                      {busyAction === "start" ? "正在启动…" : "一键启动云算力"}
                    </button>
                  )}

                  {(isRunning || isTransitional) && st !== "stopping" && (
                    <button
                      type="button"
                      disabled={busyAction !== ""}
                      onClick={() => runAction("stop", () => studioApi.computeStop())}
                      className="inline-flex min-h-10 flex-1 items-center justify-center gap-1.5 rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-500 disabled:opacity-50"
                    >
                      <Square className="h-3.5 w-3.5" />
                      {busyAction === "stop" ? "正在释放…" : "立即关闭并释放算力"}
                    </button>
                  )}

                  {isRunning && state?.has_control_channel && !(state.models || []).some((m) => m.includes("seedvr2")) && (
                    <button
                      type="button"
                      disabled={busyAction !== ""}
                      onClick={() => runAction("hot-sr", () => studioApi.computeInstallModels("seedvr2_fp16"))}
                      className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg border border-emerald-700/80 bg-emerald-950/60 px-3 py-2 text-xs font-medium text-emerald-200 hover:border-emerald-500 disabled:opacity-50"
                    >
                      <Download className="h-3.5 w-3.5" />
                      {busyAction === "hot-sr" ? "热补装中…" : "热补装 SeedVR2 超分"}
                    </button>
                  )}

                  {isRunning && (state?.auto_shutdown_min || 0) > 0 && (
                    <button
                      type="button"
                      disabled={busyAction !== ""}
                      onClick={() => runAction("extend", () => studioApi.computeExtend(15))}
                      className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-50"
                    >
                      <Clock className="h-3.5 w-3.5" />
                      顺延 15 分钟
                    </button>
                  )}

                  {!isRunning && !isTransitional && (
                    <button
                      type="button"
                      onClick={() => setShowBind((v) => !v)}
                      className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-300 hover:border-blue-500"
                    >
                      <Link2 className="h-3.5 w-3.5" />
                      绑定已有隧道
                    </button>
                  )}
                </div>

                {showBind && !isRunning && (
                  <div className="space-y-2 border-t border-slate-800 pt-2.5">
                    <input
                      value={bindComfyUrl}
                      onChange={(e) => setBindComfyUrl(e.target.value)}
                      placeholder="ComfyUI 地址（如 https://xxxx.trycloudflare.com）"
                      className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100"
                    />
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                      <input
                        value={bindCtrlUrl}
                        onChange={(e) => setBindCtrlUrl(e.target.value)}
                        placeholder="控制隧道 URL（可选，支持远程关机）"
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100"
                      />
                      <input
                        type="password"
                        value={bindCtrlToken}
                        onChange={(e) => setBindCtrlToken(e.target.value)}
                        placeholder="控制 Token（可选）"
                        className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100"
                      />
                    </div>
                    <button
                      type="button"
                      disabled={busyAction !== "" || !bindComfyUrl.trim()}
                      onClick={() =>
                        runAction("bind", () =>
                          studioApi.computeBind(bindComfyUrl, bindCtrlUrl, bindCtrlToken)
                        ).then((ok) => {
                          if (ok) setShowBind(false);
                        })
                      }
                      className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-slate-800 px-3.5 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
                    >
                      确认绑定并接管监控
                    </button>
                  </div>
                )}

                {(errMsg || state?.error) && (
                  <div className="rounded-lg border border-red-800/80 bg-red-950/60 px-3 py-2 text-xs text-red-200">
                    {errMsg || state?.error}
                  </div>
                )}
              </div>

              {/* 实时事件日志 */}
              <div className="rounded-xl border border-slate-800 bg-slate-950">
                <div className="flex items-center justify-between border-b border-slate-800 px-3 py-2">
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-300">
                    <Terminal className="h-3.5 w-3.5 text-slate-400" />
                    调度与部署日志
                  </span>
                  <button
                    type="button"
                    onClick={fetchStatus}
                    className="inline-flex items-center gap-1 text-[11px] text-slate-400 hover:text-slate-200"
                  >
                    <RefreshCw className="h-3 w-3" />
                    刷新
                  </button>
                </div>
                <div className="max-h-48 overflow-y-auto p-3 font-mono text-[11px] leading-relaxed text-slate-300">
                  {state?.logs && state.logs.length > 0 ? (
                    state.logs.map((entry, idx) => (
                      <div
                        key={`${entry.ts}-${idx}`}
                        className={
                          entry.level === "error"
                            ? "text-red-400"
                            : entry.level === "warn"
                            ? "text-amber-300"
                            : "text-slate-300"
                        }
                      >
                        <span className="mr-2 text-slate-500">
                          {new Date(entry.ts * 1000).toLocaleTimeString()}
                        </span>
                        <span className="break-all">{entry.message}</span>
                      </div>
                    ))
                  ) : (
                    <div className="text-slate-500">暂无日志，点击「一键启动云算力」开始部署。</div>
                  )}
                </div>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
