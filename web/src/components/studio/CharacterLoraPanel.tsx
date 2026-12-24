import { useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Copy,
  Cpu,
  Download,
  Sparkles,
  Trash2,
  Upload,
} from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type Character, type CharacterLoraInfo } from "../../api/studio";

interface Props {
  character: Character;
  onUnauthorized: () => void;
  onChanged: () => Promise<void>;
}

/**
 * 单角色专属身份 LoRA 训练面板（Soul ID 路线）：
 * 支持多角度训练照管理、自动生成 musubi-tuner (Wan 2.2 / Wan 2.1 / Flux) 训练集与脚本、
 * 一键远端 SSH GPU 实训或下载 bundle.zip、以及校验上传 .safetensors 权重与实时强度微调。
 */
export function CharacterLoraPanel({ character, onUnauthorized, onChanged }: Props) {
  const [open, setOpen] = useState(false);
  const [info, setInfo] = useState<CharacterLoraInfo | null>(null);
  const [loading, setLoading] = useState(false);
  const [training, setTraining] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const [baseModel, setBaseModel] = useState(character.lora_base_model || "wan22");
  const [trigger, setTrigger] = useState(character.lora_trigger || "");
  const [rank, setRank] = useState(32);
  const [epochs, setEpochs] = useState(12);
  const [strength, setStrength] = useState(character.lora_strength ?? 0.85);
  const [scriptText, setScriptText] = useState("");

  const loadInfo = async () => {
    setLoading(true);
    try {
      const r = await studioApi.getCharacterLora(character.id);
      setInfo(r);
      if (!trigger) setTrigger(r.recommended_trigger);
      if (r.jobs?.[0]?.command_script) setScriptText(r.jobs[0].command_script);
    } catch (err) {
      if (err instanceof UnauthorizedError) onUnauthorized();
    } finally {
      setLoading(false);
    }
  };

  const toggleOpen = () => {
    const next = !open;
    setOpen(next);
    if (next && !info) {
      loadInfo();
    }
  };

  const handleUploadPhotos = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setNotice(null);
    try {
      for (const f of Array.from(files)) {
        await studioApi.uploadCharacterLoraPhoto(character.id, f);
      }
      await loadInfo();
      await onChanged();
      setNotice({ text: `已追加 ${files.length} 张多角度训练样本照`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传训练照失败", ok: false });
    } finally {
      setUploading(false);
    }
  };

  const handleTrain = async () => {
    setTraining(true);
    setNotice(null);
    try {
      const r = await studioApi.trainCharacterLora(character.id, {
        base_model: baseModel,
        trigger_word: trigger.trim(),
        rank,
        epochs,
        dispatch_remote: true,
      });
      setScriptText(r.command_script || "");
      await loadInfo();
      await onChanged();
      setNotice({
        text: r.dispatched_remote
          ? `已向常驻 GPU 派发专属 LoRA 实训任务（${r.job.sample_count} 张样本，触发词 ${r.job.trigger_word}）`
          : `已构建规范化训练集（${r.job.sample_count} 张样本）与 musubi-tuner 脚本；可下载 ZIP 到任意 4090 训 5 分钟后上传 .safetensors 权重`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "构建/启动 LoRA 训练失败", ok: false });
    } finally {
      setTraining(false);
    }
  };

  const handleUploadWeight = async (file: File) => {
    setUploading(true);
    setNotice(null);
    try {
      const r = await studioApi.uploadCharacterLoraWeight(character.id, file);
      await loadInfo();
      await onChanged();
      setNotice({
        text: `专属 LoRA 权重校验通过并已启用（${r.meta.tensors} 张量，${(r.meta.bytes / 1024 / 1024).toFixed(1)} MB），Wan 2.2 生成时自动挂载`,
        ok: true,
      });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传 LoRA 权重失败", ok: false });
    } finally {
      setUploading(false);
    }
  };

  const statusLabel =
    character.lora_status === "ready"
      ? "专属 LoRA 已就绪"
      : character.lora_status === "training"
      ? "GPU 训练中…"
      : character.lora_status === "dataset_ready"
      ? "训练集就绪"
      : "未训练 LoRA";

  const statusCls =
    character.lora_status === "ready"
      ? "border-emerald-700/70 bg-emerald-950/60 text-emerald-300"
      : character.lora_status === "training"
      ? "border-amber-700/70 bg-amber-950/60 text-amber-300"
      : "border-slate-700 bg-slate-900 text-slate-400";

  const photos = info?.dataset_photos ?? character.lora_dataset ?? [];

  return (
    <div className="mt-2.5 rounded-lg border border-slate-800 bg-slate-950/70">
      <button
        type="button"
        onClick={toggleOpen}
        className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs"
      >
        <span className="inline-flex items-center gap-1.5 font-medium text-slate-200">
          <Cpu className="h-3.5 w-3.5 text-cyan-400" />
          专属身份 LoRA（Soul ID · 跨 50 集免换脸锁脸）
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className={`rounded-full border px-2 py-0.5 text-[10px] ${statusCls}`}>
            {statusLabel}
          </span>
          {open ? <ChevronUp className="h-3.5 w-3.5 text-slate-400" /> : <ChevronDown className="h-3.5 w-3.5 text-slate-400" />}
        </span>
      </button>

      {open && (
        <div className="space-y-3 border-t border-slate-800 p-3 text-xs">
          {/* 多角度训练集 */}
          <div className="space-y-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-[11px] text-slate-400">
                多角度人像样本（主定妆照 + {photos.length} 张补充照；建议 6~15 张正面/侧脸/微表情）
              </span>
              <label className="inline-flex cursor-pointer items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-cyan-500">
                <Upload className="h-3 w-3" />
                {uploading ? "上传中…" : "批量加多角度照"}
                <input
                  type="file"
                  accept="image/*"
                  multiple
                  className="hidden"
                  onChange={(e) => {
                    handleUploadPhotos(e.target.files);
                    e.target.value = "";
                  }}
                />
              </label>
            </div>
            {photos.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {photos.map((p) => (
                  <div key={p} className="group relative h-12 w-12 overflow-hidden rounded border border-slate-700">
                    <img src={`/api/assets?path=${encodeURIComponent(p)}`} alt="lora sample" className="h-full w-full object-cover" />
                    <button
                      type="button"
                      onClick={async () => {
                        await studioApi.removeCharacterLoraPhoto(character.id, p);
                        await loadInfo();
                        await onChanged();
                      }}
                      className="absolute right-0 top-0 rounded-bl bg-slate-950/85 p-1 text-rose-400 opacity-100 sm:opacity-0 sm:group-hover:opacity-100"
                    >
                      <Trash2 className="h-2.5 w-2.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 训练参数 */}
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            <label className="space-y-1 text-[11px] text-slate-400">
              <span>底模架构</span>
              <select
                value={baseModel}
                onChange={(e) => setBaseModel(e.target.value)}
                className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
              >
                <option value="wan22">Wan 2.2 (推荐)</option>
                <option value="wan21">Wan 2.1 14B</option>
                <option value="flux">Flux 图像锁脸</option>
              </select>
            </label>
            <label className="space-y-1 text-[11px] text-slate-400">
              <span>触发词 Trigger</span>
              <input
                value={trigger}
                onChange={(e) => setTrigger(e.target.value)}
                placeholder="ohwx_actor"
                className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
              />
            </label>
            <label className="space-y-1 text-[11px] text-slate-400">
              <span>Rank 秩</span>
              <select
                value={rank}
                onChange={(e) => setRank(Number(e.target.value))}
                className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
              >
                <option value={16}>16 (轻量)</option>
                <option value={32}>32 (均衡推荐)</option>
                <option value={64}>64 (高保真)</option>
              </select>
            </label>
            <label className="space-y-1 text-[11px] text-slate-400">
              <span>训练轮数 Epochs</span>
              <input
                type="number"
                min={4}
                max={32}
                value={epochs}
                onChange={(e) => setEpochs(Number(e.target.value) || 12)}
                className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
              />
            </label>
          </div>

          {/* 注入强度滑块（就绪后可微调） */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-900/60 px-2.5 py-1.5">
            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <span>LoRA 权重强度：{strength.toFixed(2)}</span>
              <input
                type="range"
                min={0.3}
                max={1.3}
                step={0.05}
                value={strength}
                onChange={(e) => setStrength(Number(e.target.value))}
                onMouseUp={async () => {
                  await studioApi.patchCharacter(character.id, { lora_strength: strength, lora_trigger: trigger });
                  await onChanged();
                }}
                onTouchEnd={async () => {
                  await studioApi.patchCharacter(character.id, { lora_strength: strength, lora_trigger: trigger });
                  await onChanged();
                }}
                className="w-24 accent-cyan-500"
              />
            </label>
            {character.lora_path && (
              <span className="truncate font-mono text-[10px] text-emerald-300">
                权重：{character.lora_path.split("/").pop()}
              </span>
            )}
          </div>

          {/* 操作按钮行 */}
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={training || loading}
              onClick={handleTrain}
              className="inline-flex items-center gap-1 rounded-lg bg-cyan-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {training ? "构建/派发中…" : "一键构建训练集并启动训练"}
            </button>
            <a
              href={`/api/studio/characters/${character.id}/lora/bundle.zip`}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500"
            >
              <Download className="h-3.5 w-3.5" />
              下载训练集 ZIP
            </a>
            <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-emerald-800/80 bg-emerald-950/40 px-2.5 py-1.5 text-xs text-emerald-200 hover:border-emerald-500">
              <Upload className="h-3.5 w-3.5" />
              上传 .safetensors 权重
              <input
                type="file"
                accept=".safetensors"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) handleUploadWeight(f);
                }}
              />
            </label>
            {scriptText && (
              <button
                type="button"
                onClick={() => {
                  navigator.clipboard?.writeText(scriptText).catch(() => {});
                  setNotice({ text: "已复制 musubi-tuner 一键训练脚本到剪贴板", ok: true });
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-300 hover:border-cyan-500"
              >
                <Copy className="h-3.5 w-3.5" />
                复制训练脚本
              </button>
            )}
          </div>

          {notice && (
            <div
              className={`rounded-lg border px-2.5 py-1.5 text-[11px] ${
                notice.ok
                  ? "border-emerald-900/60 bg-emerald-950/30 text-emerald-300"
                  : "border-red-900/60 bg-red-950/40 text-red-300"
              }`}
            >
              {notice.text}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
