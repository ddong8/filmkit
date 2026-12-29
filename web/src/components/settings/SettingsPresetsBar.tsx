import { useEffect, useState } from "react";
import { Check, ChevronDown, ChevronUp, Cpu, SlidersHorizontal, Sparkles } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type SettingsPresetItem, type StudioSettings } from "../../api/studio";

interface Props {
  form: StudioSettings;
  setForm: (next: StudioSettings) => void;
  showAdvanced: boolean;
  onToggleAdvanced: () => void;
  onApplied?: (settings: StudioSettings, presetName: string) => void;
  onError?: (msg: string) => void;
  onUnauthorized: () => void;
}

export function SettingsPresetsBar({
  form,
  setForm,
  showAdvanced,
  onToggleAdvanced,
  onApplied,
  onError,
  onUnauthorized,
}: Props) {
  const [presets, setPresets] = useState<SettingsPresetItem[]>([]);
  const [applyingId, setApplyingId] = useState<string>("");
  const [appliedId, setAppliedId] = useState<string>("");

  useEffect(() => {
    studioApi
      .getSettingsPresets()
      .then((r) => setPresets(r.presets || []))
      .catch(() => {});
  }, []);

  async function handleApply(p: SettingsPresetItem) {
    setApplyingId(p.id);
    try {
      const res = await studioApi.applySettingsPreset(p.id);
      setForm(res.settings);
      setAppliedId(p.id);
      onApplied?.(res.settings, p.name);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      onError?.(err instanceof Error ? err.message : "应用套餐失败");
    } finally {
      setApplyingId("");
    }
  }

  return (
    <div className="min-w-0 space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Sparkles className="h-4 w-4 shrink-0 text-blue-400" />
            一键场景套餐与智能混合模型路由
          </h2>
          <p className="mt-0.5 text-xs text-slate-400">
            先选一套经过实测的商业套餐，日常制作无需逐项微调底层上百个参数
          </p>
        </div>
        <button
          type="button"
          onClick={onToggleAdvanced}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-blue-500"
        >
          <SlidersHorizontal className="h-3.5 w-3.5 text-slate-400" />
          {showAdvanced ? "收起全部高级微调" : "展开全部高级微调"}
          {showAdvanced ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
        </button>
      </div>

      {presets.length > 0 && (
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {presets.map((p) => {
            const active = appliedId === p.id;
            return (
              <button
                key={p.id}
                type="button"
                disabled={applyingId === p.id}
                onClick={() => handleApply(p)}
                className={`min-w-0 rounded-lg border p-3 text-left transition-colors ${
                  active
                    ? "border-blue-500 bg-blue-950/30"
                    : "border-slate-800 bg-slate-950 hover:border-slate-600"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate text-xs font-semibold text-slate-100">{p.name}</span>
                  <span className="inline-flex shrink-0 items-center gap-1 rounded-full bg-slate-800 px-2 py-0.5 text-[10px] text-slate-300">
                    {active && <Check className="h-3 w-3 text-emerald-400" />}
                    {applyingId === p.id ? "应用中…" : p.badge}
                  </span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-slate-400">{p.summary}</p>
              </button>
            );
          })}
        </div>
      )}

      {/* 镜头级混合模型智能路由配置 */}
      <div className="min-w-0 space-y-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
            <Cpu className="h-3.5 w-3.5 text-cyan-400" />
            镜头级混合模型路由（Hybrid Router）
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={Boolean(form.hybrid_routing_enabled)}
              onChange={(e) => setForm({ ...form, hybrid_routing_enabled: e.target.checked })}
              className="h-4 w-4 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            启用按镜头自动混拍
          </label>
        </div>
        <p className="text-[11px] leading-relaxed text-slate-400">
          主角特写、对白与多人强动作自动走高精主力（H3 / Seedance 2.5 / Kling 3.0），空镜与氛围过渡自动分流 LTX-2.5 或 Wan 2.2 提速省钱。
        </p>
        <div className="grid grid-cols-1 gap-2.5 [&>*]:min-w-0 sm:grid-cols-3">
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">混拍路由策略</label>
            <select
              value={form.hybrid_routing_policy || "balanced"}
              onChange={(e) => setForm({ ...form, hybrid_routing_policy: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              <option value="balanced">商业平衡（特写高精 + 空镜高速）</option>
              <option value="quality_first">画质优先（优先顶级云/H3 主力）</option>
              <option value="speed_economy">极速省钱（最大化高速低成本引擎）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">主角特写/对白首选引擎</label>
            <select
              value={form.preferred_hero_engine || "auto"}
              onChange={(e) => setForm({ ...form, preferred_hero_engine: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              <option value="auto">按策略自动择优</option>
              <option value="comfy_h3">MiniMax-H3 (ComfyUI)</option>
              <option value="volc_ark">Seedance 2.5 (火山方舟)</option>
              <option value="openai_compat">Kling 3.0 / 商业网关</option>
              <option value="gemini_omni">Google Gemini Omni</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-[11px] text-slate-400">空镜/过渡首选引擎</label>
            <select
              value={form.preferred_broll_engine || "auto"}
              onChange={(e) => setForm({ ...form, preferred_broll_engine: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
            >
              <option value="auto">按策略自动择优</option>
              <option value="comfy_ltx25">LTX-2.5 (高速原生多镜)</option>
              <option value="comfy_wan22">Wan 2.2 (商免开源)</option>
              <option value="comfy_h3">MiniMax-H3 (统一画风)</option>
            </select>
          </div>
        </div>
      </div>
    </div>
  );
}
