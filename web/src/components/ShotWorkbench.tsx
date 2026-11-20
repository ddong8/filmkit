import { useState } from "react";
import { Check, Copy, ExternalLink, RefreshCw, Upload } from "lucide-react";
import { api, type StoryboardParseResult } from "../api/client";

interface Props {
  parsed: StoryboardParseResult | null;
  parseError: string;
  onRefresh: () => Promise<void>;
  onGoSubmit: () => void;
  onUnauthorized: () => void;
}

export function ShotWorkbench({ parsed, parseError, onRefresh, onGoSubmit, onUnauthorized }: Props) {
  const [copiedIdx, setCopiedIdx] = useState<number | null>(null);
  const [uploadingIdx, setUploadingIdx] = useState<number | null>(null);
  const [cacheBust, setCacheBust] = useState(() => Date.now());

  async function handleCopy(idx: number, text: string) {
    await navigator.clipboard.writeText(text);
    setCopiedIdx(idx);
    setTimeout(() => setCopiedIdx((cur) => (cur === idx ? null : cur)), 1500);
  }

  async function handleUpload(idx: number, title: string, filename: string, file?: File) {
    if (!file) return;
    setUploadingIdx(idx);
    try {
      await api.uploadAsset(title, filename, file);
      setCacheBust(Date.now());
      await onRefresh();
    } catch (err) {
      if (err instanceof Error && err.name === "UnauthorizedError") {
        onUnauthorized();
        return;
      }
      alert(`上传失败: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setUploadingIdx(null);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-500"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          刷新状态
        </button>
        <a
          href="https://labs.google/fx/tools/flow"
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:border-blue-500"
        >
          打开 Google Flow
          <ExternalLink className="h-3.5 w-3.5" />
        </a>
        <button
          type="button"
          onClick={onGoSubmit}
          className="ml-auto inline-flex min-h-9 items-center justify-center rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-500"
        >
          去提交出片 →
        </button>
      </div>

      {parseError && (
        <div className="rounded-lg border border-red-900/60 bg-red-950/50 p-3 text-xs text-red-300">
          {parseError}
        </div>
      )}

      {!parsed && !parseError && (
        <p className="py-6 text-center text-xs text-slate-400">
          请先在「1. AI 分镜」生成，或在「3. YAML 出片」载入配置。
        </p>
      )}

      {parsed && (
        <div className="space-y-3 lg:max-h-[58vh] lg:overflow-y-auto lg:pr-1">
          {parsed.shots.map((s) => {
            const title = parsed.title || "ep01";
            const fullPrompt = [parsed.style, s.prompt].filter(Boolean).join(", ");
            const fname =
              s.asset.split("/").pop() ||
              `${title}_shot${String(s.index).padStart(2, "0")}_${s.kind === "clip" ? "veo.mp4" : "panel.png"}`;
            const assetRel = s.asset.replace(/^\.\.\//, "");
            const previewUrl = `/api/assets?path=${encodeURIComponent(assetRel)}&t=${cacheBust}`;
            const kindLabel =
              s.kind === "clip"
                ? "Veo 3.1 动态视频"
                : s.kind === "image"
                  ? "Nano Banana 静态运镜"
                  : "ComfyUI 生成";

            return (
              <div
                key={s.index}
                className="min-w-0 rounded-xl border border-slate-800 bg-slate-950/70 p-3"
              >
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-xs font-bold text-slate-100">
                    Shot {String(s.index).padStart(2, "0")}
                  </span>
                  <span className="rounded-full bg-slate-800 px-2 py-0.5 text-[11px] text-slate-300">
                    {kindLabel}
                  </span>
                  {s.kind !== "comfy" && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                        s.exists
                          ? "bg-emerald-950 text-emerald-400"
                          : "bg-amber-950/70 text-amber-300"
                      }`}
                    >
                      {s.exists ? "已就绪" : "待上传"}
                    </span>
                  )}
                  <span className="w-full break-all text-[11px] text-slate-500 sm:ml-auto sm:w-auto">
                    {s.asset}
                  </span>
                </div>

                {s.dialogue && (
                  <p className="mt-1.5 text-xs text-slate-200">台词：{s.dialogue}</p>
                )}

                {fullPrompt && (
                  <pre className="mt-2 whitespace-pre-wrap break-words rounded-lg border border-slate-800 bg-slate-900 p-2.5 font-sans text-xs text-slate-300">
                    {fullPrompt}
                  </pre>
                )}

                <div className="mt-2.5 flex flex-wrap gap-2">
                  {fullPrompt && (
                    <button
                      type="button"
                      onClick={() => handleCopy(s.index, fullPrompt)}
                      className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500"
                    >
                      {copiedIdx === s.index ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-400" />
                          已复制
                        </>
                      ) : (
                        <>
                          <Copy className="h-3.5 w-3.5" />
                          复制 Prompt
                        </>
                      )}
                    </button>
                  )}

                  {s.kind !== "comfy" && (
                    <label className="inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200 hover:border-blue-500">
                      <Upload className="h-3.5 w-3.5" />
                      {uploadingIdx === s.index ? "上传中…" : `上传 (${fname})`}
                      <input
                        type="file"
                        accept="image/*,video/*"
                        className="hidden"
                        disabled={uploadingIdx === s.index}
                        onChange={(e) => {
                          const file = e.target.files?.[0];
                          e.target.value = "";
                          handleUpload(s.index, title, fname, file);
                        }}
                      />
                    </label>
                  )}
                </div>

                {s.exists && assetRel && (
                  <div className="mt-2.5">
                    {s.kind === "clip" ? (
                      <video
                        controls
                        playsInline
                        src={previewUrl}
                        className="max-h-48 w-full rounded-lg bg-black"
                      />
                    ) : (
                      <img
                        src={previewUrl}
                        alt={`Shot ${s.index}`}
                        className="max-h-48 max-w-full rounded-lg border border-slate-800 object-contain"
                      />
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
