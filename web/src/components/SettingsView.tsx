import { useEffect, useState } from "react";
import { CheckCircle2, RefreshCw, Save } from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type StudioSettings } from "../api/studio";
import { StorageHealthCard } from "./studio/StorageHealthCard";
import { GpuClusterPanel } from "./studio/GpuClusterPanel";
import { TeamUsersPanel } from "./studio/TeamUsersPanel";
import { SettingsPresetsBar } from "./settings/SettingsPresetsBar";
import { SettingsComputeVideoSection } from "./settings/SettingsComputeVideoSection";
import { SettingsTtsSubtitleSection } from "./settings/SettingsTtsSubtitleSection";
import { SettingsPublishCdnSection } from "./settings/SettingsPublishCdnSection";

interface Props {
  onUnauthorized: () => void;
  onSaved?: (settings: StudioSettings) => void;
}

export function SettingsView({ onUnauthorized, onSaved }: Props) {
  const [form, setForm] = useState<StudioSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);
  const [comfyProbe, setComfyProbe] = useState<string>("");
  const [llmModels, setLlmModels] = useState<string[]>([]);
  const [loadingModels, setLoadingModels] = useState(false);

  useEffect(() => {
    studioApi
      .getSettings()
      .then((res) => setForm(res.settings))
      .catch((err) => {
        if (err instanceof UnauthorizedError) onUnauthorized();
      });
  }, [onUnauthorized]);

  async function handleSave() {
    if (!form) return;
    setSaving(true);
    setNotice(null);
    try {
      const res = await studioApi.updateSettings(form);
      setForm(res.settings);
      onSaved?.(res.settings);
      setNotice({ text: "引擎配置已保存并生效", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    } finally {
      setSaving(false);
    }
  }

  async function handleProbeComfy() {
    if (!form) return;
    setComfyProbe("探测中…");
    try {
      const res = await studioApi.probeComfy(form.comfy_host);
      setComfyProbe(
        res.ok
          ? `连接成功: ${res.gpu} (空闲显存 ${res.vram_free_gb} GB)`
          : `连接失败: ${res.error}`
      );
    } catch (err) {
      setComfyProbe(err instanceof Error ? err.message : "探测异常");
    }
  }

  async function handleFetchLlmModels() {
    if (!form || !form.llm_base_url) return;
    setLoadingModels(true);
    setNotice(null);
    try {
      const res = await studioApi.listGatewayModels(form.llm_base_url, form.llm_api_key || "", "llm");
      setLlmModels(res.models);
      setNotice({ text: `已从网关拉取 ${res.models.length} 个可用模型`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "拉取模型失败", ok: false });
    } finally {
      setLoadingModels(false);
    }
  }

  if (!form) {
    return <div className="p-6 text-xs text-slate-400">加载系统设置中…</div>;
  }

  return (
    <div className="w-full max-w-3xl min-w-0 space-y-4">
      <SettingsPresetsBar
        form={form}
        setForm={setForm}
        showAdvanced={showAdvanced}
        onToggleAdvanced={() => setShowAdvanced((v) => !v)}
        onApplied={(next, presetName) => {
          onSaved?.(next);
          setNotice({ text: `已一键应用「${presetName}」并保存生效`, ok: true });
        }}
        onError={(msg) => setNotice({ text: msg, ok: false })}
        onUnauthorized={onUnauthorized}
      />

      {/* 1. 剧本与拆镜 LLM */}
      <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-100">1. 剧本与分镜拆解引擎（LLM）</h2>
          <span
            className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs ${
              form.llm_provider === "antigravity"
                ? form.antigravity_cli_available
                  ? "bg-emerald-950 text-emerald-400"
                  : "bg-amber-950 text-amber-300"
                : form.llm_provider === "openai_compat"
                ? form.llm_api_key_set
                  ? "bg-emerald-950 text-emerald-400"
                  : "bg-amber-950 text-amber-300"
                : form.gemini_key_set
                ? "bg-emerald-950 text-emerald-400"
                : "bg-red-950 text-red-300"
            }`}
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            {form.llm_provider === "antigravity"
              ? form.antigravity_cli_available
                ? "本机 Antigravity CLI 已就绪"
                : "当前运行环境未检测到 agy CLI"
              : form.llm_provider === "openai_compat"
              ? form.llm_api_key_set
                ? "兼容网关 Key 已就绪"
                : "待填写网关 Key"
              : form.gemini_key_set
              ? "Gemini Key 已就绪"
              : "未配置 Gemini Key"}
          </span>
        </div>

        <div>
          <label className="mb-1 block text-xs text-slate-400">拆镜提供方</label>
          <select
            value={form.llm_provider || "gemini"}
            onChange={(e) =>
              setForm({
                ...form,
                llm_provider: e.target.value as StudioSettings["llm_provider"],
              })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="gemini">Google Gemini（自动探测最新模型，支持 429 自动顺延）</option>
            <option value="antigravity">Antigravity 本机编剧（复用本机 agy 订阅，零 Gemini API 费用）</option>
            <option value="openai_compat">OpenAI 兼容网关（如 oneapi，切换最新 Claude / DeepSeek / Qwen）</option>
          </select>
        </div>

        {(form.llm_provider || "gemini") === "gemini" ? (
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              指定 Gemini 模型名（留空自动探测最新可用模型）
            </label>
            <input
              value={form.gemini_model}
              onChange={(e) => setForm({ ...form, gemini_model: e.target.value })}
              placeholder="留空自动选型"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
        ) : form.llm_provider === "antigravity" ? (
          <div className="space-y-2">
            <div>
              <label className="mb-1 block text-xs text-slate-400">
                指定 Antigravity 模型（留空使用本机 agy 当前默认模型）
              </label>
              <input
                value={form.antigravity_model || ""}
                onChange={(e) => setForm({ ...form, antigravity_model: e.target.value })}
                placeholder="留空默认（如 pro / flash）"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <p className="text-xs leading-relaxed text-slate-400">
              覆盖圆桌编剧室、AI 拆镜、五维审稿、连贯性审校与宣发文案生成，全程调用本机 agy CLI（零 Gemini API 费用）。集群容器环境若无本机 agy 登录态，可在本地 Antigravity 编剧后同步到演播台，或切回兼容网关。
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs text-slate-400">网关 Base URL</label>
              <input
                value={form.llm_base_url || ""}
                onChange={(e) => setForm({ ...form, llm_base_url: e.target.value })}
                placeholder="https://oneapi.aiphacas.com/v1"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">
                API Key {form.llm_api_key_set ? "（已保存，留空则保持不变）" : ""}
              </label>
              <input
                type="password"
                value={form.llm_api_key || ""}
                onChange={(e) => setForm({ ...form, llm_api_key: e.target.value })}
                placeholder={form.llm_api_key_set ? "••••••••" : "sk-..."}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <div className="mb-1 flex items-center justify-between gap-2">
                <label className="text-xs text-slate-400">模型 ID</label>
                <button
                  type="button"
                  disabled={loadingModels || !form.llm_base_url}
                  onClick={handleFetchLlmModels}
                  className="inline-flex items-center gap-1 text-[11px] text-blue-400 hover:text-blue-300 disabled:opacity-40"
                >
                  <RefreshCw className="h-3 w-3" />
                  {loadingModels ? "拉取中…" : "拉取网关模型"}
                </button>
              </div>
              <input
                list="llm-gateway-models"
                value={form.llm_model || ""}
                onChange={(e) => setForm({ ...form, llm_model: e.target.value })}
                placeholder="如 claude-sonnet-4-6 / deepseek-chat / qwen-max"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
              {llmModels.length > 0 && (
                <datalist id="llm-gateway-models">
                  {llmModels.map((m) => (
                    <option key={m} value={m} />
                  ))}
                </datalist>
              )}
            </div>
          </div>
        )}

        <div className="space-y-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs font-semibold text-slate-200">多智能体编剧室（Writers&apos; Room v3 · SOTA 全闭环）</p>
              <p className="text-[11px] text-slate-400">
                3路提案 -&gt; 结构师 -&gt; IBSEN 隔离角色飙戏 -&gt; DSR 零 JSON 自由起稿 -&gt; 双层对白 -&gt; 活人感去 AI 味 -&gt; 6 维裁判 + StoryGraph 实体图谱
              </p>
            </div>
            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-200">
              <input
                type="checkbox"
                checked={form.writers_room_enabled !== false}
                onChange={(e) => setForm({ ...form, writers_room_enabled: e.target.checked })}
                className="h-4 w-4 rounded border-slate-700 bg-slate-900 accent-blue-600"
              />
              启用编剧室
            </label>
          </div>
          <div className="flex flex-wrap gap-x-5 gap-y-2 rounded-md border border-slate-800/80 bg-slate-900/60 px-3 py-2 text-xs text-slate-300">
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={form.writers_room_ibsen_roleplay !== false}
                onChange={(e) => setForm({ ...form, writers_room_ibsen_roleplay: e.target.checked })}
                className="h-4 w-4 rounded border-slate-700 bg-slate-900 accent-blue-600"
              />
              IBSEN 角色隔离飙戏
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={form.writers_room_dsr_prose !== false}
                onChange={(e) => setForm({ ...form, writers_room_dsr_prose: e.target.checked })}
                className="h-4 w-4 rounded border-slate-700 bg-slate-900 accent-blue-600"
              />
              DSR 零 JSON 自由文学起稿
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={form.writers_room_humanizer !== false}
                onChange={(e) => setForm({ ...form, writers_room_humanizer: e.target.checked })}
                className="h-4 w-4 rounded border-slate-700 bg-slate-900 accent-blue-600"
              />
              huoren-write 活人感去 AI 味精修
            </label>
          </div>
          <div className="grid grid-cols-1 gap-2.5 [&>*]:min-w-0 sm:grid-cols-4">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">差异化提案择优（1~3路）</label>
              <input
                type="number"
                min={1}
                max={3}
                value={form.writers_room_pitch_count ?? 3}
                onChange={(e) =>
                  setForm({ ...form, writers_room_pitch_count: Math.max(1, Math.min(3, Number(e.target.value) || 3)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">审稿改稿最大轮次（1~4）</label>
              <input
                type="number"
                min={1}
                max={4}
                value={form.writers_room_max_rounds ?? 2}
                onChange={(e) =>
                  setForm({ ...form, writers_room_max_rounds: Math.max(1, Math.min(4, Number(e.target.value) || 2)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">终审达标分（低于自动重写）</label>
              <input
                type="number"
                min={65}
                max={95}
                value={form.writers_room_target_score ?? 85}
                onChange={(e) =>
                  setForm({ ...form, writers_room_target_score: Math.max(65, Math.min(95, Number(e.target.value) || 85)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div className="flex items-end pb-1">
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={form.writers_room_thinking !== false}
                  onChange={(e) => setForm({ ...form, writers_room_thinking: e.target.checked })}
                  className="h-4 w-4 rounded border-slate-700 bg-slate-900 accent-blue-600"
                />
                Gemini 深度思考
              </label>
            </div>
          </div>
          <div className="grid grid-cols-1 gap-2.5 [&>*]:min-w-0 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">对白精修独立模型（填 auto:claude 自动探测最新 Claude）</label>
              <input
                value={form.writers_room_dialogue_model || ""}
                onChange={(e) => setForm({ ...form, writers_room_dialogue_model: e.target.value })}
                placeholder="如 auto:claude（配下方网关自动选最新代）"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">结构师 / 裁判模型覆盖（可选）</label>
              <input
                value={form.writers_room_architect_model || ""}
                onChange={(e) => setForm({ ...form, writers_room_architect_model: e.target.value })}
                placeholder="留空自动选 Gemini 4 Carbon"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">对白独立网关 Base URL（可选，跨模型接力用）</label>
              <input
                value={form.writers_room_dialogue_base_url || ""}
                onChange={(e) => setForm({ ...form, writers_room_dialogue_base_url: e.target.value })}
                placeholder="如 https://oneapi.aiphacas.com/v1"
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">
                对白独立网关 Key {form.writers_room_dialogue_api_key_set ? "（已保存，留空不变）" : ""}
              </label>
              <input
                type="password"
                value={form.writers_room_dialogue_api_key || ""}
                onChange={(e) => setForm({ ...form, writers_room_dialogue_api_key: e.target.value })}
                placeholder={form.writers_room_dialogue_api_key_set ? "••••••••" : "sk-..."}
                className="w-full rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
          </div>
        </div>
      </div>

      {/* 2. 在线生图引擎 */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h2 className="text-sm font-semibold text-slate-100">2. 在线生图引擎（故事板出图 / 角色定妆，支持多参考图锁脸）</h2>
        <div>
          <label className="mb-1 block text-xs text-slate-400">生图模式</label>
          <select
            value={form.image_engine}
            onChange={(e) =>
              setForm({ ...form, image_engine: e.target.value as StudioSettings["image_engine"] })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="gemini_image">Google Nano Banana 3（Gemini 最新多参考图原生锁角色）</option>
            <option value="openai_compat">兼容生图网关（Seedream 4.5 / 5.0 / FLUX.2 Pro，自动透传参考图）</option>
            <option value="manual">仅手动上传（搭配 Google Flow 网页版使用）</option>
          </select>
        </div>

        {form.image_engine === "gemini_image" && (
          <div>
            <label className="mb-1 block text-xs text-slate-400">Nano Banana / Gemini 图像模型 ID（留空或 auto 自动选用官方最新代）</label>
            <input
              value={form.gemini_image_model}
              onChange={(e) => setForm({ ...form, gemini_image_model: e.target.value })}
              placeholder="gemini-nano-banana-3"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
        )}

        {form.image_engine === "openai_compat" && (
          <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs text-slate-400">生图网关 Base URL</label>
              <input
                value={form.openai_image_base_url}
                onChange={(e) => setForm({ ...form, openai_image_base_url: e.target.value })}
                placeholder="https://oneapi.aiphacas.com/v1"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">
                API Key {form.openai_image_api_key_set ? "（已保存，留空则保持不变）" : ""}
              </label>
              <input
                type="password"
                value={form.openai_image_api_key}
                onChange={(e) => setForm({ ...form, openai_image_api_key: e.target.value })}
                placeholder={form.openai_image_api_key_set ? "••••••••" : "sk-..."}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">生图模型名（推荐 Seedream / FLUX.2）</label>
              <input
                value={form.openai_image_model}
                onChange={(e) => setForm({ ...form, openai_image_model: e.target.value })}
                placeholder="seedream-4.5 / seedream-5.0 / flux-2-pro"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
          </div>
        )}
      </div>

      <SettingsComputeVideoSection
        form={form}
        setForm={setForm}
        showAdvanced={showAdvanced}
        comfyProbe={comfyProbe}
        onProbeComfy={handleProbeComfy}
      />


      <SettingsTtsSubtitleSection form={form} setForm={setForm} showAdvanced={showAdvanced} />

      {showAdvanced && (
        <SettingsPublishCdnSection
          form={form}
          setForm={setForm}
          onNotice={setNotice}
          onUnauthorized={onUnauthorized}
        />
      )}

      {showAdvanced && <GpuClusterPanel onUnauthorized={onUnauthorized} />}
      {showAdvanced && <TeamUsersPanel onUnauthorized={onUnauthorized} />}
      <StorageHealthCard onUnauthorized={onUnauthorized} />

      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          disabled={saving}
          onClick={handleSave}
          className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-blue-600 px-5 py-2 text-sm font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
        >
          <Save className="h-4 w-4" />
          {saving ? "保存中…" : "保存系统设置"}
        </button>
        {notice && (
          <span className={`text-xs ${notice.ok ? "text-emerald-400" : "text-red-400"}`}>
            {notice.text}
          </span>
        )}
      </div>
    </div>
  );
}
