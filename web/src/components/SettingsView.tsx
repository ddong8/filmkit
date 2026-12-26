import { useEffect, useState } from "react";
import { CheckCircle2, Cpu, Globe, PlugZap, RefreshCw, Save, Video } from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { isVolcArkVideoSettings, studioApi, type StudioSettings } from "../api/studio";
import { StorageHealthCard } from "./studio/StorageHealthCard";
import { GpuClusterPanel } from "./studio/GpuClusterPanel";
import { TeamUsersPanel } from "./studio/TeamUsersPanel";

interface Props {
  onUnauthorized: () => void;
  onSaved?: (settings: StudioSettings) => void;
}

export function SettingsView({ onUnauthorized, onSaved }: Props) {
  const [form, setForm] = useState<StudioSettings | null>(null);
  const [saving, setSaving] = useState(false);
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

  const ttsMode = form.tts_engine || "edge_tts";
  const needsHttpTts = ["indextts", "cosyvoice3", "fish_speech", "openai_tts", "omnivoice"].includes(ttsMode);

  return (
    <div className="w-full max-w-3xl min-w-0 space-y-4">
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

      {/* 3. 云算力、超分最高画质与单镜 I2V 视频引擎 */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-blue-400" />
          <h2 className="text-sm font-semibold text-slate-100">3. 云算力（Colab Pro）、超分画质与单镜图生视频（I2V）</h2>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={form.comfy_host}
            onChange={(e) => setForm({ ...form, comfy_host: e.target.value })}
            placeholder="http://comfyui-host:8188 或 Colab 隧道地址（启动云算力后自动回填）"
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          />
          <button
            type="button"
            onClick={handleProbeComfy}
            className="inline-flex min-h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-4 py-2 text-xs font-medium text-slate-200 hover:border-blue-500"
          >
            <PlugZap className="h-4 w-4" />
            测试连通性
          </button>
        </div>
        {comfyProbe && <p className="text-xs text-slate-300">{comfyProbe}</p>}

        <div className="grid grid-cols-1 gap-3 border-t border-slate-800 pt-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-400">SeedVR2 视频超分画质档位</label>
            <select
              value={form.upscale_model || "7b_fp16"}
              onChange={(e) => setForm({ ...form, upscale_model: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="7b_fp16">SeedVR2 7B FP16（最高画质无损，A100 40G 推荐）</option>
              <option value="7b_sharp_fp16">SeedVR2 7B Sharp FP16（极致锐利，风景/建筑特化）</option>
              <option value="7b_int8">SeedVR2 7B INT8（均衡高清，24G L4/4090 适用）</option>
              <option value="3b_int8">SeedVR2 3B INT8（高速轻量）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">云算力默认模型包</label>
            <select
              value={form.compute_models || "h3_bf16,h3_ref2va_bf16,seedvr2_fp16"}
              onChange={(e) => setForm({ ...form, compute_models: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="h3_bf16,h3_ref2va_bf16,seedvr2_fp16">MiniMax-H3 BF16 高精 + ref2va BF16 声纹锁 + Qwen3-VL INT8 + SeedVR2 FP16（80G/96G 旗舰推荐）</option>
              <option value="h3_bf16,h3_ref2va_bf16,latentsync,seedvr2_fp16">MiniMax-H3 BF16 + ref2va + LatentSync 像素口型重驱动 + SeedVR2 FP16（全能电影套装）</option>
              <option value="h3_bf16,h3_ref2va_bf16">仅 MiniMax-H3 BF16 高精 + ref2va BF16（先出 768P 剧情版）</option>
              <option value="h3,h3_ref2va,seedvr2_fp16">MiniMax-H3 INT8 速出 + ref2va 声纹锁 + SeedVR2 7B FP16（省时/双路）</option>
              <option value="h3,seedvr2_fp16">MiniMax-H3 INT8 + SeedVR2 7B FP16 1080P</option>
              <option value="h3,seedvr2">MiniMax-H3 INT8 + SeedVR2 7B INT8（24G L4 均衡版）</option>
              <option value="infinitetalk,seedvr2_fp16">InfiniteTalk 对口型 + Wan 2.1 I2V + SeedVR2 7B FP16</option>
              <option value="infinitetalk">仅 InfiniteTalk 单/多人对口型 + Wan 2.1 I2V</option>
              <option value="seedvr2_fp16">仅 SeedVR2 7B FP16 最高画质超分</option>
              <option value="wan22_i2v,seedvr2_fp16">Wan 2.2 I2V + SeedVR2 7B FP16（A100）</option>
              <option value="seedvr2">仅 SeedVR2 7B INT8 超分</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Colab Google Drive 模型缓存目录</label>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <label className="inline-flex shrink-0 items-center gap-1.5 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={form.compute_gdrive_cache ?? true}
                  onChange={(e) => setForm({ ...form, compute_gdrive_cache: e.target.checked })}
                  className="h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-500"
                />
                启用缓存
              </label>
              <input
                type="text"
                value={form.compute_gdrive_dir || "/content/drive/MyDrive/filmkit_models"}
                onChange={(e) => setForm({ ...form, compute_gdrive_dir: e.target.value })}
                disabled={!(form.compute_gdrive_cache ?? true)}
                placeholder="/content/drive/MyDrive/filmkit_models"
                className="w-full min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">云算力调度方式</label>
            <select
              value={form.compute_provider || "auto"}
              onChange={(e) =>
                setForm({
                  ...form,
                  compute_provider: e.target.value as StudioSettings["compute_provider"],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="auto">自动（优先官方 Colab 命令行，无人值守；未授权时用浏览器 MCP）</option>
              <option value="colab_cli">官方 Colab 命令行（直接申请 GPU，不需要浏览器）</option>
              <option value="colab_mcp">Colab Pro 本机浏览器 MCP（需开着 Chrome、手动切 GPU）</option>
              <option value="ssh_gpu">常驻独立 GPU（AutoDL / RunPod / 内网 SSH 固定隧道，零 503 零掉线）</option>
              <option value="manual">仅手动固定 ComfyUI 地址</option>
            </select>
          </div>
          {form.compute_provider === "ssh_gpu" && (
            <div className="grid grid-cols-1 gap-2 rounded-lg border border-blue-900/60 bg-slate-950/70 p-3 sm:col-span-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 主机地址</label>
                <input
                  value={form.compute_ssh_host ?? ""}
                  onChange={(e) => setForm({ ...form, compute_ssh_host: e.target.value })}
                  placeholder="192.168.1.50 或 connect.autodl.com"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 端口</label>
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={form.compute_ssh_port ?? 22}
                  onChange={(e) => setForm({ ...form, compute_ssh_port: Number(e.target.value) || 22 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 用户名</label>
                <input
                  value={form.compute_ssh_user ?? "root"}
                  onChange={(e) => setForm({ ...form, compute_ssh_user: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">私钥路径（留空走默认密钥）</label>
                <input
                  value={form.compute_ssh_key_path ?? ""}
                  onChange={(e) => setForm({ ...form, compute_ssh_key_path: e.target.value })}
                  placeholder="~/.ssh/id_ed25519"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">远端 ComfyUI 端口</label>
                <input
                  type="number"
                  value={form.compute_ssh_remote_comfy_port ?? 8188}
                  onChange={(e) => setForm({ ...form, compute_ssh_remote_comfy_port: Number(e.target.value) || 8188 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">远端控制端口（0=不转发）</label>
                <input
                  type="number"
                  value={form.compute_ssh_remote_ctrl_port ?? 8199}
                  onChange={(e) => setForm({ ...form, compute_ssh_remote_ctrl_port: Math.max(0, Number(e.target.value) || 0) })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs text-slate-400">申请 GPU 的优先顺序（没容量或额度就换下一个）</label>
            <input
              value={form.compute_colab_gpus ?? "G4,A100,H100"}
              onChange={(e) => setForm({ ...form, compute_colab_gpus: e.target.value })}
              placeholder="G4,A100,H100"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              队列空闲自动关机（分钟，0 表示不自动关机）
            </label>
            <input
              type="number"
              min={0}
              max={240}
              value={form.compute_auto_shutdown_min ?? 15}
              onChange={(e) =>
                setForm({ ...form, compute_auto_shutdown_min: Math.max(0, Number(e.target.value) || 0) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              每小时计算单元估算速率（A100 约 12 / L4 约 4）
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={100}
              value={form.compute_hourly_cu_rate ?? 12}
              onChange={(e) =>
                setForm({ ...form, compute_hourly_cu_rate: Math.max(0, Number(e.target.value) || 0) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              本机 colab-mcp 路径（留空自动查找）
            </label>
            <input
              value={form.compute_colab_mcp_bin || ""}
              onChange={(e) => setForm({ ...form, compute_colab_mcp_bin: e.target.value })}
              placeholder="/Users/haixingdong/.local/bin/colab-mcp"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              多路并发超分 Worker 地址（逗号分隔，大显存 G4 / A100 80G 双路启动时自动回填）
            </label>
            <input
              value={form.comfy_worker_hosts || ""}
              onChange={(e) => setForm({ ...form, comfy_worker_hosts: e.target.value })}
              placeholder="https://w1.trycloudflare.com,https://w2.trycloudflare.com"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.upscale_enabled)}
              onChange={(e) => setForm({ ...form, upscale_enabled: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
                  <span className="min-w-0">合成时为已确认的剧情和画面启用 1080P 超分。新拍或换镜后，请先复核画面。</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.require_script_approval_before_shoot)}
              onChange={(e) => setForm({ ...form, require_script_approval_before_shoot: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">开启开拍前剧本审定硬门禁：未在「前期剧情审定」通过并锁版的剧集，拦截批量生图与批量转动态，避免未审先烧 GPU 算力。</span>
          </label>
          <div>
            <label className="mb-1 block text-xs text-slate-400">超分色彩校正（防面部出油）</label>
            <select
              value={form.upscale_color_correction || "wavelet"}
              onChange={(e) => setForm({ ...form, upscale_color_correction: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="wavelet">wavelet（柔和防油光，真人微电影推荐）</option>
              <option value="lab">lab（高反差经典）</option>
              <option value="adain">adain（自适应统计匹配）</option>
              <option value="none">none（关闭色彩校正）</option>
            </select>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:items-center">
            <input
              type="checkbox"
              checked={form.upscale_matte_blend ?? true}
              onChange={(e) => setForm({ ...form, upscale_matte_blend: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 sm:mt-0"
            />
            <span className="min-w-0">超分高光抑制哑光融合（保留 1080P 细节同时压制额头/鼻梁油光反光）</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.auto_voice_anchor ?? true}
              onChange={(e) => setForm({ ...form, auto_voice_anchor: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">H3 自动角色声纹锚定（首个说话镜头自动截取 3~4.5s 原声写入角色库，后续同角色自动切换 ref2va 锁死声线）</span>
          </label>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 权重精度档位
            </label>
            <select
              value={form.h3_precision || "bf16"}
              onChange={(e) => setForm({ ...form, h3_precision: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="bf16">BF16 高精无量化（40G + Qwen3-VL INT8，80G/96G 旗舰画质）</option>
              <option value="int8">INT8 轻量提速（21G + NVFP4，24G 卡或双路速出）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 原生生成画质
            </label>
            <select
              value={form.h3_resolution || "768p"}
              onChange={(e) => setForm({ ...form, h3_resolution: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="768p">768P 官方原生高清（768x1344 竖屏 / 1344x768 横屏，推荐）</option>
              <option value="576p">576P 剧情速出（576x1024 竖屏，约快 1.8x）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 推理提速档位
            </label>
            <select
              value={form.h3_speed_tier || "custom"}
              onChange={(e) => setForm({ ...form, h3_speed_tier: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="custom">自定义（按下方手动步数与 TeaCache 开关）</option>
              <option value="quality">画质旗舰档（24 步，关闭 TeaCache）</option>
              <option value="balanced">均衡提速档（20 步 + 保守 TeaCache 0.08，提速约 35%）</option>
              <option value="fast">极速出片档（18 步 + TeaCache 0.11，提速约 45%）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 采样步数（BF16 + 768P 推荐 24 步，12~30）
            </label>
            <input
              type="number"
              min={12}
              max={30}
              value={form.h3_steps ?? 24}
              onChange={(e) =>
                setForm({ ...form, h3_steps: Math.max(12, Math.min(30, Number(e.target.value) || 24)) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.compute_dual_worker ?? true}
              onChange={(e) => setForm({ ...form, compute_dual_worker: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">提速档 A：大显存 GPU（&gt;=75GB，如 Colab G4 96GB / A100 80GB）自动启动双路 ComfyUI Worker（8188 + 8189），支持跨集双路并发 H3 与 2x 并行超分</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.compute_h3_safe_sage_attention ?? true}
              onChange={(e) => setForm({ ...form, compute_h3_safe_sage_attention: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">提速档 B：默认启用 H3 SafeSageAttention FP8 CUDA 加速补丁（80~96GB 卡自动走 SmartVRAM 防 OOM，未装节点时自动回退）</span>
          </label>
          <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">成片原生帧率 (FPS)</label>
              <select
                value={form.output_fps ?? 24}
                onChange={(e) => setForm({ ...form, output_fps: Number(e.target.value) || 24 })}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value={24}>24fps 电影原生（推荐，零抽帧抖动）</option>
                <option value={30}>30fps 轻综艺/现代快节奏</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Turbo 8 步草稿快抽轮数</label>
              <input
                type="number"
                min={0}
                max={6}
                value={form.h3_turbo_draft_takes ?? 4}
                onChange={(e) =>
                  setForm({ ...form, h3_turbo_draft_takes: Math.max(0, Math.min(6, Number(e.target.value) || 0)) })
                }
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">确认剧情后 1080P 超分后端</label>
              <select
                value={form.h3_upscale_engine || "h3_latent"}
                onChange={(e) => setForm({ ...form, h3_upscale_engine: e.target.value })}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="h3_latent">MiniMax-H3 原生 3D 潜空间超分（零编码损，推荐）</option>
                <option value="seedvr2">SeedVR2 7B 视频超分</option>
              </select>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-3">
              <input
                type="checkbox"
                checked={form.h3_scene_mode ?? true}
                onChange={(e) => setForm({ ...form, h3_scene_mode: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">默认启用 H3 整场戏原生多镜头模式（10~15s 连续对戏 + 近轴正脸清晰眼神光，杜绝拼凑呆板感）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_sol_vae_enabled ?? true}
                onChange={(e) => setForm({ ...form, h3_sol_vae_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">高速蒸馏 Sol-H3-VAE 解码</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_save_video_latent ?? true}
                onChange={(e) => setForm({ ...form, h3_save_video_latent: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">随片落盘 24ch 原始 Latent</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_auto_character_loras ?? true}
                onChange={(e) => setForm({ ...form, h3_auto_character_loras: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">自动装配已练角色 H3 LoRA</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_face_closeup_refs ?? true}
                onChange={(e) => setForm({ ...form, h3_face_closeup_refs: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">自动附带 1024px 大脸特写锁脸</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_multi_angle_refs ?? true}
                onChange={(e) => setForm({ ...form, h3_multi_angle_refs: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">自动挂载 3/4 侧脸多角度参考照</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(form.h3_sol_attn_enabled)}
                onChange={(e) => setForm({ ...form, h3_sol_attn_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">启用 SolAttentionPatch 稀疏加速</span>
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(form.compute_h3_teacache)}
                onChange={(e) => setForm({ ...form, compute_h3_teacache: e.target.checked })}
                className="h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span>提速档 C（可选）：启用 ComfyUI-TeaCache 跳步缓存</span>
            </label>
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="shrink-0">阈值</span>
              <input
                type="number"
                step="0.01"
                min={0.05}
                max={0.2}
                value={form.compute_h3_teacache_thresh ?? 0.1}
                disabled={!form.compute_h3_teacache}
                onChange={(e) =>
                  setForm({
                    ...form,
                    compute_h3_teacache_thresh: Math.max(0.05, Math.min(0.2, Number(e.target.value) || 0.1)),
                  })
                }
                className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.compute_colab_auto_attach ?? true}
              onChange={(e) => setForm({ ...form, compute_colab_auto_attach: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">Colab 自动接管云端活跃 GPU 实例（CLI 遇 503 时自动扫描并挂接浏览器已开的 G4/A100，免手动绑定）</span>
          </label>
          <div className="min-w-0 space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
            <label className="flex items-start gap-2 text-xs font-medium leading-relaxed text-slate-200">
              <input
                type="checkbox"
                checked={form.vlm_qc_enabled ?? true}
                onChange={(e) => setForm({ ...form, vlm_qc_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">在线画面质检与自动重拍。连接超时只重试评分，仍无结果时标记为待复核。</span>
            </label>
            <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">质检模型（支持 auto 动态优选）</label>
                <input
                  value={form.vlm_qc_model ?? "auto"}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  onChange={(e) => setForm({ ...form, vlm_qc_model: e.target.value })}
                  placeholder="auto"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">最低及格分 (0~10)</label>
                <input
                  type="number"
                  step="0.5"
                  min={4}
                  max={9.5}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_min_score ?? 7.0}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      vlm_qc_min_score: Math.max(4, Math.min(9.5, Number(e.target.value) || 7.0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">单镜重抽上限 (0~2)</label>
                <input
                  type="number"
                  min={0}
                  max={2}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_max_retries ?? 1}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      vlm_qc_max_retries: Math.max(0, Math.min(2, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label htmlFor="vlm-network-retries" className="mb-1 block text-[11px] text-slate-400">画面评分连接重试次数（0～2）</label>
                <input
                  id="vlm-network-retries"
                  type="number"
                  min={0}
                  max={2}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_network_retries ?? 1}
                  onChange={(e) => setForm({ ...form, vlm_qc_network_retries: Math.max(0, Math.min(2, Math.trunc(Number(e.target.value) || 0))) })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[11px] text-slate-400">未通过或待复核的素材</label>
                <select
                  value={form.qc_fail_policy ?? "block_render"}
                  onChange={(e) => setForm({ ...form, qc_fail_policy: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="block_render">保留画面并标红，合成成片与批量超分前拦截（推荐）</option>
                  <option value="warn">只提示，不拦截</option>
                  <option value="block">生成时直接丢弃，不保留画面</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2.5 [&>*]:min-w-0 sm:grid-cols-3">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-200 sm:col-span-2">
                <input
                  type="checkbox"
                  checked={form.asr_qc_enabled ?? true}
                  onChange={(e) => setForm({ ...form, asr_qc_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">热卡原生对白 ASR 普通话听写质检（吞字、漏句或口音漂移时自动趁热卡换 seed 重抽）</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">ASR 逐字覆盖门槛 (0.5~1.0)</label>
                <input
                  type="number"
                  step={0.05}
                  min={0.5}
                  max={1.0}
                  disabled={!(form.asr_qc_enabled ?? true)}
                  value={form.asr_qc_min_ratio ?? 0.85}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      asr_qc_min_ratio: Math.max(0.5, Math.min(1.0, Number(e.target.value) || 0.85)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-200 sm:col-span-2">
                <input
                  type="checkbox"
                  checked={form.voice_qc_enabled ?? true}
                  onChange={(e) => setForm({ ...form, voice_qc_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">跨镜声纹音色一致性门禁（纯声学 MFCC13 + 基频比对，拦截同角色跨镜变声）</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">声纹相似度门槛 (0.45~0.90)</label>
                <input
                  type="number"
                  step={0.02}
                  min={0.45}
                  max={0.9}
                  disabled={!(form.voice_qc_enabled ?? true)}
                  value={form.voice_qc_min_sim ?? 0.62}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      voice_qc_min_sim: Math.max(0.45, Math.min(0.9, Number(e.target.value) || 0.62)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
          </div>
          <div className="min-w-0 space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
            <label className="flex items-start gap-2 text-xs font-medium leading-relaxed text-slate-200">
              <input
                type="checkbox"
                checked={Boolean(form.face_lock_enabled)}
                onChange={(e) => setForm({ ...form, face_lock_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">真人生物特征逐帧锁脸后处理（FaceFusion HyperSwap 256 + GPEN-BFR-512，全引擎统一支持远端 GPU 或本机）</span>
            </label>
            <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">锁脸执行端</label>
                <select
                  value={form.face_lock_backend || "auto"}
                  disabled={!form.face_lock_enabled}
                  onChange={(e) => setForm({ ...form, face_lock_backend: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                >
                  <option value="auto">自动（优先远端 CUDA GPU）</option>
                  <option value="remote_gpu">仅远端 Colab GPU</option>
                  <option value="local">仅本机 FaceFusion</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">H3 参考照精度 (ref2va)</label>
                <select
                  value={form.h3_ref_image_size || "max"}
                  onChange={(e) => setForm({ ...form, h3_ref_image_size: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="max">max · 2048px 最高保真锁脸</option>
                  <option value="match">match · 匹配画幅（较快）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">锁脸模型</label>
                <select
                  value={form.face_lock_model || "hyperswap_1b_256"}
                  disabled={!form.face_lock_enabled}
                  onChange={(e) => setForm({ ...form, face_lock_model: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                >
                  <option value="hyperswap_1b_256">hyperswap_1b_256（皱纹/多角度最佳）</option>
                  <option value="hyperswap_1a_256">hyperswap_1a_256（稳健防畸变）</option>
                  <option value="inswapper_128_fp16">inswapper_128_fp16（轻量快速）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">纹理还原强度 (0~100)</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_enhancer_blend ?? 65}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_enhancer_blend: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
            <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2 [&>*]:min-w-0 sm:grid-cols-4">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  disabled={!form.face_lock_enabled}
                  checked={form.face_lock_color_match ?? true}
                  onChange={(e) => setForm({ ...form, face_lock_color_match: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 disabled:opacity-50"
                />
                <span className="min-w-0">片场光影色温对齐 + 亮部防油</span>
              </label>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  disabled={!form.face_lock_enabled}
                  checked={form.face_lock_angle_adaptive ?? true}
                  onChange={(e) => setForm({ ...form, face_lock_angle_adaptive: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 disabled:opacity-50"
                />
                <span className="min-w-0">侧脸/远近景自适应掩码与权重</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">时序抗闪烁强度 (默认 0 防糊)</label>
                <input
                  type="number"
                  min={0}
                  max={0.5}
                  step={0.05}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_temporal_blend ?? 0}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_temporal_blend: Math.max(0, Math.min(0.5, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">原生达标自动跳过换脸阈值 (0=强制)</label>
                <input
                  type="number"
                  min={0}
                  max={0.95}
                  step={0.05}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_skip_if_sim_ge ?? 0.75}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_skip_if_sim_ge: Math.max(0, Math.min(0.95, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.compute_with_indextts)}
              onChange={(e) => setForm({ ...form, compute_with_indextts: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">Colab 启动时同机部署 IndexTTS-2 配音服务（MiniMax-H3 原生音画模式无需开启，可节省 ~2 分钟冷启时间）</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.compute_auto_start)}
              onChange={(e) => setForm({ ...form, compute_auto_start: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">提交需要 ComfyUI（H3 / 超分 / 口型）的渲染任务且算力离线时，自动拉起 Colab 云算力</span>
          </label>
          <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 [&>*]:min-w-0 sm:col-span-2 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">长镜分段超分帧数 (防 OOM)</label>
              <input
                type="number"
                min={0}
                max={480}
                step={24}
                value={form.upscale_segment_frames ?? 121}
                onChange={(e) =>
                  setForm({
                    ...form,
                    upscale_segment_frames: Math.max(0, Math.min(480, Number(e.target.value) || 0)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">月度费用警戒线 (USD, 0=不限)</label>
              <input
                type="number"
                min={0}
                step={5}
                value={form.monthly_budget_usd ?? 0}
                onChange={(e) =>
                  setForm({ ...form, monthly_budget_usd: Math.max(0, Number(e.target.value) || 0) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">单日算力警戒线 (CU, 0=不限)</label>
              <input
                type="number"
                min={0}
                step={10}
                value={form.daily_cu_limit ?? 0}
                onChange={(e) =>
                  setForm({ ...form, daily_cu_limit: Math.max(0, Number(e.target.value) || 0) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
          </div>
        </div>

        {/* 单镜图生视频 I2V 通道 */}
        <div className="space-y-3 border-t border-slate-800 pt-3">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-200">
            <Video className="h-3.5 w-3.5 text-blue-400" />
            单镜「图转动态视频（I2V）」引擎（故事板逐镜抽动态视频）
          </div>
          <div>
            <select
              value={form.video_i2v_engine || "comfy_h3"}
              onChange={(e) =>
                setForm({
                  ...form,
                  video_i2v_engine: e.target.value as StudioSettings["video_i2v_engine"],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="auto">智能多引擎混排（对白/锁脸特写走 H3，动作/大场面/广告自动路由云引擎或本地 Wan 2.2）</option>
              <option value="comfy_h3">ComfyUI 云端 MiniMax-H3 图生视频（走 Colab/常驻 GPU，含原生立体声）</option>
              <option value="comfy_wan22">本地开源阿里 Wan 2.2 高精 I2V（支持 14B 高低噪双模 / 5B TI2V / 角色专属 LoRA）</option>
              <option value="gemini_omni">Google Gemini Omni 多图原照锁脸（官方 API，免抢卡/自带原生中文对白）</option>
              <option value="openai_compat">商业视频 API 网关（火山方舟 Seedance 2.0 / Kling 3.0 / Veo 3.1）</option>
            </select>
          </div>
          {form.video_i2v_engine === "comfy_wan22" && (
            <div className="grid grid-cols-1 gap-3 rounded-lg border border-cyan-800/60 bg-slate-950/70 p-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Wan 2.2 采样步数（默认 20）</label>
                <input
                  type="number"
                  min={8}
                  max={40}
                  value={form.wan_steps ?? 20}
                  onChange={(e) => setForm({ ...form, wan_steps: Number(e.target.value) || 20 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Wan 2.2 CFG 系数（默认 3.5）</label>
                <input
                  type="number"
                  step={0.1}
                  min={1}
                  max={10}
                  value={form.wan_cfg ?? 3.5}
                  onChange={(e) => setForm({ ...form, wan_cfg: Number(e.target.value) || 3.5 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">SD3 Shift 参数（默认 5.0）</label>
                <input
                  type="number"
                  step={0.5}
                  min={1}
                  max={12}
                  value={form.wan_shift ?? 5.0}
                  onChange={(e) => setForm({ ...form, wan_shift: Number(e.target.value) || 5.0 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
            </div>
          )}
          {form.video_i2v_engine === "gemini_omni" && (
            <div className="space-y-3 rounded-lg border border-blue-800/60 bg-slate-950/70 p-3">
              <div className="text-xs leading-relaxed text-blue-200/90">
                直传角色真实原照 + 纯像素人脸特写裁切 + 空景板（单镜上限 6 图 / 2 角色），跳过 AI 重绘首帧漂移，免开 Colab GPU 并自动保留 48kHz 原生中文对白。复用已配置的 Gemini API Key / 网关（{form.gemini_key_set ? "已就绪" : "请在环境变量或下方填写 Key"}）。
              </div>
              <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Gemini Omni 模型 ID</label>
                  <input
                    value={form.gemini_omni_model || "gemini-omni-1.2-flash"}
                    onChange={(e) => setForm({ ...form, gemini_omni_model: e.target.value })}
                    placeholder="gemini-omni-1.2-flash"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">生成模式</label>
                  <select
                    value={form.gemini_omni_task || "auto"}
                    onChange={(e) => setForm({ ...form, gemini_omni_task: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    <option value="auto">智能多图优先（有角色/场景原照走 reference_to_video，否则走首帧）</option>
                    <option value="reference_to_video">强制多图原照锁脸（reference_to_video，真人微电影推荐）</option>
                    <option value="image_to_video">首帧图生视频（image_to_video，严格锁定分镜首帧）</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">输出分辨率</label>
                  <select
                    value={form.gemini_omni_resolution || "720p"}
                    onChange={(e) => setForm({ ...form, gemini_omni_resolution: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    <option value="720p">720p（推荐：性价比最高，约 $0.36/5秒镜）</option>
                    <option value="1080p">1080p（高清直出）</option>
                    <option value="360p">360p（快速草稿试镜）</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">批量并发路数（1～4）</label>
                  <input
                    type="number"
                    min={1}
                    max={4}
                    value={form.gemini_omni_concurrency ?? 3}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        gemini_omni_concurrency: Math.max(1, Math.min(4, Number(e.target.value) || 3)),
                      })
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
                  <input
                    type="checkbox"
                    checked={form.gemini_omni_face_crop !== false}
                    onChange={(e) => setForm({ ...form, gemini_omni_face_crop: e.target.checked })}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                  />
                  <span className="min-w-0">自动对角色原照做纯像素级人脸特写裁切（零 AI 重绘，将全图 + 五官特写同时喂给模型，大幅提升本人相似度）</span>
                </label>
              </div>
            </div>
          )}
          {form.video_i2v_engine === "openai_compat" && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <label className="mb-1 block text-xs text-slate-400">视频 API 网关 Base URL</label>
                  <input
                    value={form.video_api_base_url || ""}
                    onChange={(e) => setForm({ ...form, video_api_base_url: e.target.value })}
                    placeholder="https://ark.cn-beijing.volces.com/api/v3 或 https://oneapi.example.com/v1"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">
                    视频 API Key {form.video_api_key_set ? "（已保存，留空则保持不变）" : ""}
                  </label>
                  <input
                    type="password"
                    value={form.video_api_key || ""}
                    onChange={(e) => setForm({ ...form, video_api_key: e.target.value })}
                    placeholder={form.video_api_key_set ? "••••••••" : "sk-..."}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">视频模型 ID</label>
                  <input
                    value={form.video_api_model || "kling-3.0"}
                    onChange={(e) => setForm({ ...form, video_api_model: e.target.value })}
                    placeholder="doubao-seedance-2-0-mini-260615 / kling-3.0 / veo-3.1"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
              </div>
              {isVolcArkVideoSettings(form) && (
                <div className="space-y-2.5 rounded-lg border border-blue-800/60 bg-slate-950/70 p-3">
                  <div className="text-xs leading-relaxed text-blue-200/90">
                    已识别为火山方舟 Ark（Seedance 2.0 / 2.5）异步视频协议：演播台支持无静态首帧图直接文本/场景参考出片，有对白或音效时自动开启原生音画同出并跳过外置 TTS 防叠音。
                  </div>
                  <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs text-slate-400">Seedance 输出分辨率</label>
                      <select
                        value={form.volc_seedance_resolution || "720p"}
                        onChange={(e) => setForm({ ...form, volc_seedance_resolution: e.target.value })}
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                      >
                        <option value="720p">720p（推荐：画质与耗时均衡）</option>
                        <option value="1080p">1080p（高清直出）</option>
                        <option value="480p">480p（快速草稿试镜）</option>
                      </select>
                    </div>
                    {(form.video_api_model || "").trim() === "kling-3.0" && (
                      <div className="flex items-end">
                        <button
                          type="button"
                          onClick={() => setForm({ ...form, video_api_model: "doubao-seedance-2-0-mini-260615" })}
                          className="w-full rounded-lg border border-amber-700/70 bg-amber-950/40 px-3 py-2 text-left text-xs text-amber-200 hover:border-amber-500"
                        >
                          当前模型仍是 kling-3.0，点此填入 doubao-seedance-2-0-mini-260615
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* 4. 配音 TTS 与字幕模板 */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h2 className="text-sm font-semibold text-slate-100">4. 中文配音 TTS 引擎与默认字幕花字模板</h2>
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-400">配音引擎</label>
            <select
              value={ttsMode}
              onChange={(e) => {
                const next = e.target.value as StudioSettings["tts_engine"];
                const autoModel =
                  next === "gemini_tts"
                    ? "gemini-3.8-flash-tts"
                    : next === "indextts"
                    ? "indextts-2.5"
                    : next === "cosyvoice3"
                    ? "cosyvoice-3.0"
                    : next === "fish_speech"
                    ? "fish-speech-s1"
                    : form.tts_model || "tts-1";
                setForm({ ...form, tts_engine: next, tts_model: autoModel });
              }}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="native_h3">MiniMax-H3 原生音画（推荐：口型/自然口语/声场一步到位，免额外叠音）</option>
              <option value="omnivoice">OmniVoice 纯普通话音色克隆（零样本还原音色，强制标准普通话去方言口音）</option>
              <option value="gemini_tts">Gemini 3.1 Flash / 2.5 Pro TTS（免部署情感演技配音，适合静态粗剪）</option>
              <option value="indextts">IndexTTS 2 / 2.5（B站开源：拼音防多音字 + 8维情绪 + 音色克隆）</option>
              <option value="cosyvoice3">CosyVoice 3（Fun-CosyVoice 3.0：高自然度 + 18 方言 + 克隆）</option>
              <option value="fish_speech">Fish Speech / OpenAudio S1（真人呼吸停顿感，旁白首选）</option>
              <option value="openai_tts">通用 OpenAI 兼容 TTS 网关</option>
              <option value="edge_tts">Edge-TTS（免部署免费兜底，支持语速/音调）</option>
              <option value="cosyvoice">本地 CosyVoice2 独立 venv</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">新建剧集默认字幕模板</label>
            <select
              value={form.default_subtitle_preset || "cinema_sub"}
              onChange={(e) => setForm({ ...form, default_subtitle_preset: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="skit_variety">爆梗轻综艺亮色花字（ASS，30fps 视频号去短剧指纹推荐）</option>
              <option value="cinema_sub">电影柔和白字（ASS 质感，国产 S+ 真人短剧推荐）</option>
              <option value="manga_gold">国漫金边花字（ASS 动态弹入）</option>
              <option value="cyber_neon">都市霓虹花字（ASS 赛博风）</option>
              <option value="classic_srt">经典 SRT 字幕</option>
            </select>
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">新建剧集默认成片交付规格</label>
            <select
              value={form.default_export_profile || "clean_film"}
              onChange={(e) =>
                setForm({
                  ...form,
                  default_export_profile: e.target.value as StudioSettings["default_export_profile"],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="viral_skit">爆梗轻综艺版（30fps 手机感，默认只显示对白字幕）</option>
              <option value="clean_film">纯净电影版（去说话人前缀、无居中片头花字、无黑底尾卡自然淡出，适合视频号个人号）</option>
              <option value="standard">标准短剧包装版（保留角色高亮前缀、片头标题卡与片尾追更卡）</option>
            </select>
          </div>
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 [&>*]:min-w-0 sm:col-span-2 sm:grid-cols-2">
            <div className="sm:col-span-2 text-xs font-medium text-slate-200">
              电影级剪辑、多镜编组与配音口型重驱动
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">J-Cut 声音前导时长（秒，0=关闭）</label>
              <input
                type="number"
                min={0}
                max={0.55}
                step={0.05}
                value={form.audio_jcut_sec ?? 0.25}
                onChange={(e) =>
                  setForm({ ...form, audio_jcut_sec: Math.max(0, Math.min(0.55, Number(e.target.value) || 0)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">L-Cut 声音延尾时长（秒，0=关闭）</label>
              <input
                type="number"
                min={0}
                max={0.65}
                step={0.05}
                value={form.audio_lcut_sec ?? 0.3}
                onChange={(e) =>
                  setForm({ ...form, audio_lcut_sec: Math.max(0, Math.min(0.65, Number(e.target.value) || 0)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">配音后像素级口型重驱动引擎</label>
              <select
                value={form.lip_redrive_mode || "auto"}
                onChange={(e) => setForm({ ...form, lip_redrive_mode: e.target.value })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="auto">自动探测（优先 LatentSync 嘴部局部 &gt; MuseTalk &gt; InfiniteTalk）</option>
                <option value="latentsync">LatentSync 1.5/1.6（嘴部局部重绘，零头偏/零背景漂移）</option>
                <option value="musetalk">MuseTalk 1.5（实时高速口型对齐）</option>
                <option value="infinitetalk">InfiniteTalk（支持多人同框空间掩码隔离）</option>
                <option value="off">关闭口型重驱动</option>
              </select>
            </div>
            <div className="flex flex-col justify-center gap-2">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  checked={form.bgm_emotion_curve ?? true}
                  onChange={(e) => setForm({ ...form, bgm_emotion_curve: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">BGM 动态情绪包络 + 原生对白自动闪避</span>
              </label>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  checked={form.multi_shot_enabled ?? true}
                  onChange={(e) => setForm({ ...form, multi_shot_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">商业多镜连续生成（Seedance 2.5 / Kling 3.0 同场景自动编组）</span>
              </label>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.mandarin_strict_clone ?? true}
                onChange={(e) => setForm({ ...form, mandarin_strict_clone: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">语音克隆强制纯普通话清洗（仅克隆音色，去方言口音与舞台括号）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.shot_loudness_match ?? true}
                onChange={(e) => setForm({ ...form, shot_loudness_match: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">多镜拼接前逐镜人声响度自动对齐（消除相邻镜一轻一重）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.adapt_video_to_speech ?? true}
                onChange={(e) => setForm({ ...form, adapt_video_to_speech: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">台词长于镜头时无感微缓速延展画面（防止人声发赶或切镜截断）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.subtitle_karaoke ?? true}
                onChange={(e) => setForm({ ...form, subtitle_karaoke: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">词级卡点渐亮字幕（短剧竖屏逐词高亮，纯净电影模式自动克制）</span>
            </label>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">人物肤质与面光审美</label>
                <select
                  value={form.portrait_look ?? "auto"}
                  onChange={(e) => setForm({ ...form, portrait_look: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="auto">按题材自动匹配（现代白皙通透 / 边塞保留写实）</option>
                  <option value="luminous_fair">清透白皙人像（对标 Seedance/Kling 柔光通透感）</option>
                  <option value="natural_balanced">自然质感电影（清澈还原不暗哑）</option>
                  <option value="gritty_cinema">粗粝胶片写实（边塞/战争/硬派悬疑）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">整片胶片母带封装</label>
                <select
                  value={form.film_mastering ?? "auto"}
                  onChange={(e) => setForm({ ...form, film_mastering: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="auto">按题材自动选母带（现代清透白皙 / 广告纯净 / 大片35mm）</option>
                  <option value="luminous_porcelain">清透白皙人像 Pro（1/8 光学柔光通透·对标 Seedance/Kling，零颗粒）</option>
                  <option value="luminous_portrait">高通透商业人像（亮泽白皙+保眼神光+零暗角）</option>
                  <option value="natural_2383">Kodak 2383 胶片 + Halation + 有机银盐颗粒（边塞/古装电影感）</option>
                  <option value="cinema_35mm">35mm 电影胶片（柔高光+微颗粒+轻暗角）</option>
                  <option value="natural_doc">自然纪实去油（无暗角）</option>
                  <option value="clean_digital">纯净高光保护（零颗粒）</option>
                  <option value="none">关闭母带封装</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">同场景连续底噪 (Room Tone)</label>
                <select
                  value={form.room_tone ?? "auto"}
                  onChange={(e) => setForm({ ...form, room_tone: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="auto">智能匹配场景（推荐）</option>
                  <option value="warm_indoor">温馨室内空气感</option>
                  <option value="office_ac">写字楼/医院柔和空调</option>
                  <option value="street_distant">室外街景远噪</option>
                  <option value="hall_air">酒店大堂/走廊空气</option>
                  <option value="rain_window">窗外细雨氛围</option>
                  <option value="night_quiet">深夜静谧空气</option>
                  <option value="none">关闭连续底噪</option>
                </select>
              </div>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.cinema_audio_polish ?? true}
                onChange={(e) => setForm({ ...form, cinema_audio_polish: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">电影对白母带 ADR 精修（远端 GPU ClearerVoice + NovaSR 48K 频带重建，离线自动回落 FFmpeg ADR）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.neural_foley ?? true}
                onChange={(e) => setForm({ ...form, neural_foley: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">帧级画面驱动神经拟音（ComfyUI MMAudio v2 / HunyuanVideo-Foley 30ms 平滑拼接 + 人声频段侧链闪避）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.bgm_vocal_pocket ?? true}
                onChange={(e) => setForm({ ...form, bgm_vocal_pocket: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">BGM 2.2kHz 人声让位雕刻 + 短音乐无缝循环</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.scene_color_match ?? true}
                onChange={(e) => setForm({ ...form, scene_color_match: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">同场景跨镜自动统一曝光与白平衡调色</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.true_lcut_enabled ?? true}
                onChange={(e) => setForm({ ...form, true_lcut_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">说话镜切静默反应镜自动启用电影级真 L-Cut</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.face_id_qc_enabled ?? true}
                onChange={(e) => setForm({ ...form, face_id_qc_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">生物特征人脸余弦相似度质检门禁（ArcFace）</span>
            </label>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">人脸相似度最低阈值 (0.35~0.85)</label>
              <input
                type="number"
                min={0.35}
                max={0.85}
                step={0.05}
                disabled={!(form.face_id_qc_enabled ?? true)}
                value={form.face_id_min_sim ?? 0.55}
                onChange={(e) =>
                  setForm({
                    ...form,
                    face_id_min_sim: Math.max(0.35, Math.min(0.85, Number(e.target.value) || 0.55)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
        </div>

        {ttsMode === "gemini_tts" && (
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Gemini 情感配音模型（自动复用已配置的 Gemini API Key）
            </label>
            <select
              value={form.tts_model || "gemini-3.8-flash-tts"}
              onChange={(e) => setForm({ ...form, tts_model: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="gemini-3.8-flash-tts">gemini-3.8-flash-tts（最新 GA 高精演技版，推荐）</option>
              <option value="gemini-3.8-flash-lite-tts">gemini-3.8-flash-lite-tts（最新高速轻量版）</option>
              <option value="gemini-3.1-flash-tts-preview">gemini-3.1-flash-tts-preview（上代兼容版）</option>
            </select>
          </div>
        )}

        {needsHttpTts && (
          <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs text-slate-400">
                TTS 服务 Base URL（未填写时试听自动回退 Edge-TTS）
              </label>
              <input
                value={form.tts_base_url || ""}
                onChange={(e) => setForm({ ...form, tts_base_url: e.target.value })}
                placeholder="http://127.0.0.1:9880/v1 或 https://tts-gateway.example.com/v1"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">
                TTS API Key {form.tts_api_key_set ? "（已保存，留空则保持不变）" : "（可选）"}
              </label>
              <input
                type="password"
                value={form.tts_api_key || ""}
                onChange={(e) => setForm({ ...form, tts_api_key: e.target.value })}
                placeholder={form.tts_api_key_set ? "••••••••" : "sk-..."}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs text-slate-400">TTS 模型名</label>
              <input
                value={form.tts_model || "indextts-2.5"}
                onChange={(e) => setForm({ ...form, tts_model: e.target.value })}
                placeholder="indextts-2.5 / cosyvoice-3.0 / fish-speech-s1"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
              />
            </div>
          </div>
        )}
      </div>

      {/* 5. 多平台自动分发代理（Mac 本机代理） */}
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h2 className="text-sm font-semibold text-slate-100">5. 多平台自动分发代理（本机 Mac 浏览器 / biliup 桥接）</h2>
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              本机分发代理地址（本机用 http://127.0.0.1:8776；线上演播台填 publish-agent --tunnel 隧道地址）
            </label>
            <input
              value={form.publish_agent_url || ""}
              onChange={(e) => setForm({ ...form, publish_agent_url: e.target.value })}
              placeholder="http://127.0.0.1:8776 或 https://xxxx.trycloudflare.com"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              代理鉴权 Token {form.publish_agent_token_set ? "（已保存，留空则保持不变）" : "（见 ~/.secrets/filmkit_publish_token）"}
            </label>
            <input
              type="password"
              value={form.publish_agent_token || ""}
              onChange={(e) => setForm({ ...form, publish_agent_token: e.target.value })}
              placeholder={form.publish_agent_token_set ? "••••••••" : "Bearer Token"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">默认分发推送模式</label>
            <select
              value={form.publish_default_mode || "draft"}
              onChange={(e) =>
                setForm({ ...form, publish_default_mode: e.target.value as StudioSettings["publish_default_mode"] })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="draft">自动上传填表保存草稿（推荐最稳，人工复核后发）</option>
              <option value="publish">自动提交/定时发布</option>
            </select>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.publish_dedup_remux ?? true}
              onChange={(e) => setForm({ ...form, publish_dedup_remux: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">为每个目标平台自动执行 FFmpeg 无损重封（独立容器指纹与 SHA-256，防止全网同文件判搬运限流）</span>
          </label>
        </div>
      </div>

      {/* 自适应 HLS 与 S3/MinIO 对象存储 CDN 边缘加速 */}
      <div className="space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Globe className="h-4 w-4 text-cyan-400" />
            对象存储 CDN 边缘加速与自适应 HLS 流（MinIO / S3 / R2 / OSS）
          </div>
          <button
            type="button"
            onClick={async () => {
              setNotice(null);
              try {
                await studioApi.updateSettings(form);
                const r = await studioApi.probeCdn();
                setNotice({
                  text: r.ok
                    ? `对象存储连通正常：${r.endpoint}/${r.bucket}/${r.prefix} (${r.detail})`
                    : `对象存储连通失败：${r.detail}`,
                  ok: r.ok,
                });
              } catch (err) {
                if (err instanceof UnauthorizedError) return onUnauthorized();
                setNotice({ text: err instanceof Error ? err.message : "对象存储测试失败", ok: false });
              }
            }}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-cyan-300 hover:border-cyan-500"
          >
            保存并测试 S3/MinIO 连通
          </button>
        </div>
        <p className="text-xs leading-relaxed text-slate-400">
          成片支持 2 秒分片自适应 HLS 流（外网手机端秒级拖动），配置 MinIO / S3 / CDN 后可将 HLS 与 MP4 自动同步到对象存储，公网访问自动 302 边缘加速分发（严禁写入 filmkit-backups/ 备份目录）。
        </p>
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-400">S3 / MinIO 端点地址</label>
            <input
              value={form.cdn_s3_endpoint || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_endpoint: e.target.value })}
              placeholder="http://minio.memento.svc.cluster.local:9000"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Bucket / 前缀（默认 memento / filmkit-cdn）</label>
            <div className="grid grid-cols-2 gap-2">
              <input
                value={form.cdn_s3_bucket || "memento"}
                onChange={(e) => setForm({ ...form, cdn_s3_bucket: e.target.value })}
                placeholder="memento"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-slate-100"
              />
              <input
                value={form.cdn_s3_prefix || "filmkit-cdn"}
                onChange={(e) => setForm({ ...form, cdn_s3_prefix: e.target.value })}
                placeholder="filmkit-cdn"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-slate-100"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Access Key {form.cdn_s3_access_key_set ? "（已保存，留空保持不变）" : ""}
            </label>
            <input
              type="password"
              value={form.cdn_s3_access_key || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_access_key: e.target.value })}
              placeholder={form.cdn_s3_access_key_set ? "••••••••" : "S3 / MinIO Access Key"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Secret Key {form.cdn_s3_secret_key_set ? "（已保存，留空保持不变）" : ""}
            </label>
            <input
              type="password"
              value={form.cdn_s3_secret_key || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_secret_key: e.target.value })}
              placeholder={form.cdn_s3_secret_key_set ? "••••••••" : "S3 / MinIO Secret Key"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">公网 CDN 加速域名（可选，配置后 HLS 与在线观看自动 302 边缘直出）</label>
            <input
              value={form.cdn_public_base_url || ""}
              onChange={(e) => setForm({ ...form, cdn_public_base_url: e.target.value })}
              placeholder="https://cdn.example.com/memento"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.cdn_auto_upload)}
              onChange={(e) => setForm({ ...form, cdn_auto_upload: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">秒级快封落地后自动生成 2 秒 HLS 分片并同步上传到对象存储 CDN</span>
          </label>
        </div>
      </div>

      <GpuClusterPanel onUnauthorized={onUnauthorized} />
      <TeamUsersPanel onUnauthorized={onUnauthorized} />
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
