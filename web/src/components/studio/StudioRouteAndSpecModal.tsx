import { useEffect, useState } from "react";
import { Check, Copy, Cpu, Download, FileCode2, RefreshCw, Upload, X } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type EpisodeProductionMetrics,
  type EpisodeRoutePreview,
} from "../../api/studio";

interface Props {
  projectId: string;
  episodeId: string;
  episodeTitle: string;
  onClose: () => void;
  onImported: () => Promise<void>;
  onUnauthorized: () => void;
}

export function StudioRouteAndSpecModal({
  projectId,
  episodeId,
  episodeTitle,
  onClose,
  onImported,
  onUnauthorized,
}: Props) {
  const [tab, setTab] = useState<"route" | "spec">("route");
  const [policy, setPolicy] = useState<string>("balanced");
  const [hybridOn, setHybridOn] = useState<boolean>(true);
  const [routeData, setRouteData] = useState<EpisodeRoutePreview | null>(null);
  const [metrics, setMetrics] = useState<EpisodeProductionMetrics | null>(null);
  const [specYaml, setSpecYaml] = useState<string>("");
  const [importYaml, setImportYaml] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [copied, setCopied] = useState(false);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);

  async function loadRoute(p: string, h: boolean) {
    setBusy(true);
    setMsg(null);
    try {
      const [rp, mt] = await Promise.all([
        studioApi.previewEpisodeRoutes(episodeId, { policy: p, hybrid_enabled: h }),
        studioApi.getEpisodeProductionMetrics(episodeId),
      ]);
      setRouteData(rp);
      setMetrics(mt);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setMsg({ text: err instanceof Error ? err.message : "加载路由预算失败", ok: false });
    } finally {
      setBusy(false);
    }
  }

  async function loadSpec() {
    setBusy(true);
    setMsg(null);
    try {
      const res = await studioApi.exportEpisodeSpec(episodeId);
      setSpecYaml(res.yaml || "");
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setMsg({ text: err instanceof Error ? err.message : "导出规格失败", ok: false });
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    if (tab === "route") {
      loadRoute(policy, hybridOn);
    } else if (!specYaml) {
      loadSpec();
    }
  }, [tab, policy, hybridOn, episodeId]);

  async function handleImportSpec() {
    if (!importYaml.trim()) return;
    setBusy(true);
    setMsg(null);
    try {
      const res = await studioApi.importProjectSpec(projectId, {
        yaml_text: importYaml,
        create_missing_assets: true,
      });
      setMsg({
        text: `规格导入成功：新建/更新分镜 ${res.shots.length} 条（补建角色 ${res.created_characters}、场景 ${res.created_scenes}）`,
        ok: true,
      });
      await onImported();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setMsg({ text: err instanceof Error ? err.message : "导入失败", ok: false });
    } finally {
      setBusy(false);
    }
  }

  async function handleUpgradeDraftToHero() {
    setBusy(true);
    setMsg(null);
    try {
      const res = await studioApi.upgradeDraftToHero(episodeId, {
        apply_spatial_guardrail: true,
        only_draft_or_hero_tier: true,
        launch_batch: false,
      });
      setMsg({
        text: `已规划 ${res.plan.upgrade_count} 镜升级旗舰精拍（注入 180° 空间轴线护栏 ${res.guardrails_applied} 镜，预计 $${res.plan.total_est_cost_usd.toFixed(3)}）`,
        ok: true,
      });
      await loadRoute("quality_first", true);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setMsg({ text: err instanceof Error ? err.message : "草稿升精拍失败", ok: false });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-3 sm:p-5">
      <div className="flex max-h-[90dvh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
          <div className="min-w-0">
            <h3 className="truncate text-sm font-semibold text-slate-100">
              智能混拍路由预算与标准剧集规格 · {episodeTitle}
            </h3>
            <p className="text-[11px] text-slate-400">
              开拍前预览逐镜引擎分流与费用节省，或用纯数据 YAML 规格替代手工脚本跨端流转
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-950 p-1.5 text-slate-400 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex gap-2 border-b border-slate-800 bg-slate-950/60 px-4 py-2">
          <button
            type="button"
            onClick={() => setTab("route")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
              tab === "route" ? "bg-blue-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <Cpu className="h-3.5 w-3.5" />
            混合路由与单集成本
          </button>
          <button
            type="button"
            onClick={() => setTab("spec")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
              tab === "spec" ? "bg-blue-600 text-white" : "text-slate-400 hover:text-slate-200"
            }`}
          >
            <FileCode2 className="h-3.5 w-3.5" />
            剧集 YAML 规格双向导入导出
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
          {msg && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs ${
                msg.ok
                  ? "border-emerald-800 bg-emerald-950/40 text-emerald-300"
                  : "border-red-800 bg-red-950/40 text-red-300"
              }`}
            >
              {msg.text}
            </div>
          )}

          {tab === "route" && (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="flex flex-wrap items-center gap-3">
                  <label className="inline-flex items-center gap-1.5 text-xs text-slate-200">
                    <input
                      type="checkbox"
                      checked={hybridOn}
                      onChange={(e) => setHybridOn(e.target.checked)}
                      className="h-4 w-4 rounded accent-blue-600"
                    />
                    开启按镜智能混拍
                  </label>
                  <select
                    value={policy}
                    onChange={(e) => setPolicy(e.target.value)}
                    disabled={!hybridOn}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-100 disabled:opacity-50"
                  >
                    <option value="balanced">商业平衡</option>
                    <option value="quality_first">画质优先</option>
                    <option value="speed_economy">极速省钱</option>
                    <option value="draft_fast">极速草稿（先定剧情）</option>
                  </select>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={handleUpgradeDraftToHero}
                    className="inline-flex items-center gap-1 rounded-lg border border-amber-700/80 bg-amber-950/40 px-2.5 py-1 text-xs text-amber-200 hover:border-amber-500 disabled:opacity-50"
                  >
                    草稿升旗舰精拍
                  </button>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => loadRoute(policy, hybridOn)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
                    重算预算
                  </button>
                </div>
              </div>

              {routeData && (
                <>
                  <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                    <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                      <div className="text-[11px] text-slate-400">预计整集费用</div>
                      <div className="mt-1 text-base font-semibold text-slate-100">
                        ${routeData.total_est_cost_usd.toFixed(3)}
                      </div>
                      <div className="text-[10px] text-emerald-400">对比单重模省 {routeData.cost_saved_pct}%</div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                      <div className="text-[11px] text-slate-400">预计总耗时</div>
                      <div className="mt-1 text-base font-semibold text-slate-100">
                        {Math.round(routeData.total_est_wall_sec / 60)} 分钟
                      </div>
                      <div className="text-[10px] text-cyan-400">对比单重模省 {routeData.time_saved_pct}%</div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                      <div className="text-[11px] text-slate-400">实测已耗成本</div>
                      <div className="mt-1 text-base font-semibold text-slate-100">
                        ${(metrics?.total_cost_usd ?? 0).toFixed(3)}
                      </div>
                      <div className="text-[10px] text-slate-400">
                        调用 {metrics?.log_calls ?? 0} 次
                      </div>
                    </div>
                    <div className="rounded-lg border border-slate-800 bg-slate-950 p-2.5">
                      <div className="text-[11px] text-slate-400">实测一次通过率</div>
                      <div className="mt-1 text-base font-semibold text-slate-100">
                        {metrics?.first_pass_rate_pct ?? 0}%
                      </div>
                      <div className="text-[10px] text-slate-400">
                        均镜候选 {metrics?.avg_takes_per_shot ?? 0} 条
                      </div>
                    </div>
                  </div>

                  <div className="space-y-1.5">
                    {routeData.shots.map((s) => (
                      <div
                        key={s.shot_id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-800 bg-slate-950/80 px-3 py-2 text-xs"
                      >
                        <div className="min-w-0">
                          <span className="font-mono font-semibold text-slate-200">#{s.sort_order}</span>
                          <span className="ml-2 text-slate-400">
                            {s.duration}s · {s.shot_scale} · {s.has_dialogue ? "有对白" : "无词"}
                          </span>
                          <div className="mt-0.5 text-[11px] text-slate-400">{s.reason}</div>
                        </div>
                        <div className="shrink-0 text-right">
                          <div className="font-mono text-[11px] text-blue-300">{s.engine}</div>
                          <div className="text-[10px] text-slate-400">
                            ${s.est_cost_usd.toFixed(3)} · ~{s.est_wall_sec}s
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              )}
            </div>
          )}

          {tab === "spec" && (
            <div className="space-y-3">
              <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-200">
                    当前剧集标准规格（filmkit.spec/v6 YAML，可直接交给 CLI 与 Studio 复用）
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard?.writeText(specYaml);
                        setCopied(true);
                        setTimeout(() => setCopied(false), 1800);
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200"
                    >
                      {copied ? <Check className="h-3.5 w-3.5 text-emerald-400" /> : <Copy className="h-3.5 w-3.5" />}
                      {copied ? "已复制" : "复制 YAML"}
                    </button>
                    <a
                      href={`/api/studio/episodes/${episodeId}/export-spec?fmt=yaml`}
                      download
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-emerald-300"
                    >
                      <Download className="h-3.5 w-3.5" />
                      下载 YAML
                    </a>
                  </div>
                </div>
                <textarea
                  readOnly
                  value={specYaml}
                  rows={8}
                  className="w-full rounded-lg border border-slate-800 bg-slate-900 p-2.5 font-mono text-[11px] text-slate-300"
                />
              </div>

              <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950 p-3">
                <div className="text-xs font-semibold text-slate-200">
                  从 YAML 规格导入新剧集（自动补建缺失角色与场景）
                </div>
                <textarea
                  value={importYaml}
                  onChange={(e) => setImportYaml(e.target.value)}
                  rows={6}
                  placeholder="粘贴 filmkit.spec/v6 格式 YAML 内容…"
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 p-2.5 font-mono text-[11px] text-slate-100"
                />
                <button
                  type="button"
                  disabled={busy || !importYaml.trim()}
                  onClick={handleImportSpec}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-40"
                >
                  <Upload className="h-3.5 w-3.5" />
                  导入并创建剧集
                </button>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
