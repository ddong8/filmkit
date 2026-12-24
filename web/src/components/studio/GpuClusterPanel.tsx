import { useEffect, useState } from "react";
import { Activity, Copy, Cpu, Plus, RefreshCw, Server, Trash2 } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type GpuClusterNode, type GpuPoolMonitorStatus } from "../../api/studio";

interface Props {
  onUnauthorized: () => void;
}

const ALL_CAPS = ["h3", "wan22", "seedvr2", "liveportrait", "omnivoice", "latentsync", "facefusion"];

export function GpuClusterPanel({ onUnauthorized }: Props) {
  const [nodes, setNodes] = useState<GpuClusterNode[]>([]);
  const [monitor, setMonitor] = useState<GpuPoolMonitorStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [probing, setProbing] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const [name, setName] = useState("");
  const [comfyUrl, setComfyUrl] = useState("");
  const [controlUrl, setControlUrl] = useState("");
  const [controlToken, setControlToken] = useState("");
  const [priority, setPriority] = useState(100);
  const [caps, setCaps] = useState<string[]>(["h3", "seedvr2", "facefusion"]);
  const [forbidden, setForbidden] = useState(false);

  const load = async () => {
    setLoading(true);
    try {
      const r = await studioApi.listGpuNodes();
      setForbidden(false);
      setNodes(r.nodes || []);
      setMonitor(r.monitor ?? null);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
      else if (err instanceof Error && /403|管理员|权限/.test(err.message)) setForbidden(true);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  if (forbidden) return null;

  const handleProbe = async () => {
    setProbing(true);
    setNotice(null);
    try {
      const r = await studioApi.probeGpuNodes();
      setNodes(r.nodes || []);
      setNotice({ text: `集群探活完成：${r.online_count}/${r.total_count} 台常驻 GPU 节点在线`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "集群探活失败", ok: false });
    } finally {
      setProbing(false);
    }
  };

  const handleAdd = async () => {
    if (!name.trim() || !comfyUrl.trim()) return;
    setNotice(null);
    try {
      await studioApi.createGpuNode({
        name: name.trim(),
        comfy_url: comfyUrl.trim(),
        control_url: controlUrl.trim(),
        control_token: controlToken.trim(),
        capabilities: caps,
        priority,
        enabled: true,
      });
      setName("");
      setComfyUrl("");
      setControlUrl("");
      setControlToken("");
      setShowAdd(false);
      await load();
      setNotice({ text: "常驻 GPU 节点已加入集群池，点击「全集群探活」立即上线调度", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "添加节点失败", ok: false });
    }
  };

  const bootstrapCmd = `curl -sSL ${window.location.origin}/api/studio/gpu-nodes/bootstrap-script | bash`;

  return (
    <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2 text-sm font-semibold text-slate-100">
          <Server className="h-4 w-4 text-emerald-400" />
          常驻独立 GPU 集群池（AutoDL / RunPod / 内网 4090·A100·H100 零等待并发调度）
          {monitor?.running && (
            <span className="rounded-full border border-emerald-800/70 bg-emerald-950/50 px-2 py-0.5 text-[11px] font-normal text-emerald-300">
              后台自动心跳 {Math.round(monitor.interval_sec)}s · 掉线自动摘除
            </span>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={probing || nodes.length === 0}
            onClick={handleProbe}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500 disabled:opacity-45"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${probing ? "animate-spin" : ""}`} />
            {probing ? "探活中…" : "全集群探活"}
          </button>
          <button
            type="button"
            onClick={() => setShowAdd((v) => !v)}
            className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500"
          >
            <Plus className="h-3.5 w-3.5" />
            添加 GPU 节点
          </button>
        </div>
      </div>

      <p className="text-xs leading-relaxed text-slate-400">
        登记并探活在线后，演播台自动按队列深度与剩余显存把 H3、SeedVR2 超分与锁脸优先分发到常驻集群（支持多机并行，免抢 Colab 卡）；无在线节点时自动无缝回退 Colab 或云端引擎。
      </p>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2 text-[11px] text-slate-300">
        <code className="min-w-0 flex-1 truncate font-mono text-emerald-300">{bootstrapCmd}</code>
        <button
          type="button"
          onClick={() => {
            navigator.clipboard?.writeText(bootstrapCmd).catch(() => {});
            setNotice({ text: "已复制一键 GPU 节点初始化命令（可在任意 Ubuntu NVIDIA 主机执行）", ok: true });
          }}
          className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500"
        >
          <Copy className="h-3 w-3" /> 复制一键部署命令
        </button>
      </div>

      {showAdd && (
        <div className="space-y-3 rounded-lg border border-blue-900/60 bg-slate-950 p-3 text-xs">
          <div className="grid grid-cols-1 gap-2.5 [&>*]:min-w-0 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-slate-400">节点名称</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="如：内网 RTX4090-01 / AutoDL-A100"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-slate-400">ComfyUI 地址</label>
              <input
                value={comfyUrl}
                onChange={(e) => setComfyUrl(e.target.value)}
                placeholder="http://192.168.1.50:8188"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-slate-400">控制通道地址（可选，用于远端 CUDA 锁脸）</label>
              <input
                value={controlUrl}
                onChange={(e) => setControlUrl(e.target.value)}
                placeholder="http://192.168.1.50:8199"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label className="mb-1 block text-slate-400">控制 Token（可选）</label>
                <input
                  type="password"
                  value={controlToken}
                  onChange={(e) => setControlToken(e.target.value)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-slate-400">调度优先级（越小越优先）</label>
                <input
                  type="number"
                  value={priority}
                  onChange={(e) => setPriority(Number(e.target.value) || 100)}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-slate-100"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span className="text-slate-400">能力标签：</span>
            {ALL_CAPS.map((cap) => {
              const on = caps.includes(cap);
              return (
                <button
                  key={cap}
                  type="button"
                  onClick={() => setCaps(on ? caps.filter((x) => x !== cap) : [...caps, cap])}
                  className={`rounded-md border px-2 py-0.5 text-[11px] ${
                    on
                      ? "border-blue-500 bg-blue-600/25 text-blue-200"
                      : "border-slate-700 bg-slate-900 text-slate-400"
                  }`}
                >
                  {cap}
                </button>
              );
            })}
            <button
              type="button"
              onClick={handleAdd}
              className="ml-auto rounded-lg bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
            >
              确认登记
            </button>
          </div>
        </div>
      )}

      {notice && (
        <div className={`text-xs ${notice.ok ? "text-emerald-400" : "text-rose-400"}`}>
          {notice.text}
        </div>
      )}

      {loading ? (
        <div className="text-xs text-slate-500">加载 GPU 节点列表…</div>
      ) : nodes.length === 0 ? (
        <div className="rounded-lg border border-dashed border-slate-800 p-4 text-center text-xs text-slate-500">
          暂未登记常驻 GPU 节点（当前按需走 Colab 或云端视频 API）
        </div>
      ) : (
        <div className="space-y-2">
          {nodes.map((n) => (
            <div
              key={n.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 px-3 py-2.5 text-xs"
            >
              <div className="min-w-0 space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      n.status === "online"
                        ? "bg-emerald-950/80 text-emerald-300"
                        : n.status === "offline"
                        ? "bg-rose-950/80 text-rose-300"
                        : "bg-slate-800 text-slate-300"
                    }`}
                  >
                    <Activity className="h-3 w-3" />
                    {n.status === "online" ? "在线" : n.status === "offline" ? "离线" : "未探活"}
                  </span>
                  <span className="font-semibold text-slate-100">{n.name}</span>
                  <span className="font-mono text-[11px] text-slate-400">{n.comfy_url}</span>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                  <span className="inline-flex items-center gap-1">
                    <Cpu className="h-3 w-3 text-blue-400" />
                    {n.gpu_model || "未识别显卡"} · 显存 {n.vram_free_gb}/{n.vram_gb}GB
                  </span>
                  <span>排队 {n.queue_depth}</span>
                  <span>优先级 {n.priority}</span>
                  {(n.capabilities || []).map((c) => (
                    <span key={c} className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
                      {c}
                    </span>
                  ))}
                </div>
                {n.last_error && <div className="text-[11px] text-rose-400">{n.last_error}</div>}
              </div>

              <div className="flex items-center gap-2">
                <label className="inline-flex cursor-pointer items-center gap-1 text-[11px] text-slate-300">
                  <input
                    type="checkbox"
                    checked={n.enabled}
                    onChange={async (e) => {
                      await studioApi.patchGpuNode(n.id, { enabled: e.target.checked });
                      await load();
                    }}
                    className="h-3.5 w-3.5 accent-blue-500"
                  />
                  启用
                </label>
                <button
                  type="button"
                  onClick={async () => {
                    await studioApi.deleteGpuNode(n.id);
                    await load();
                  }}
                  className="rounded border border-slate-700 bg-slate-900 p-1.5 text-rose-300 hover:border-rose-500"
                  title="移除节点"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
