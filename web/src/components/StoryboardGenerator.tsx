import { useState } from "react";
import { Sparkles } from "lucide-react";
import { api, type StoryboardGenerateResult } from "../api/client";

interface Props {
  onGenerated: (res: StoryboardGenerateResult) => void;
  onUnauthorized: () => void;
}

export function StoryboardGenerator({ onGenerated, onUnauthorized }: Props) {
  const [title, setTitle] = useState("ep01");
  const [aspect, setAspect] = useState("vertical");
  const [shots, setShots] = useState(6);
  const [storyText, setStoryText] = useState("");
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<{ text: string; ok: boolean } | null>(null);

  async function handleGenerate() {
    if (!storyText.trim()) {
      setStatus({ text: "请输入故事梗概或小说章节文本", ok: false });
      return;
    }
    setBusy(true);
    setStatus({ text: "正在调用 Gemini 拆解分镜与配音字幕…", ok: true });
    try {
      const res = await api.generateStoryboard({
        title: title.trim() || "ep01",
        story_text: storyText,
        aspect,
        shots,
        engine: "external",
      });
      setStatus({
        text: `生成完成 (${res.model})，已保存 configs/${res.config_file}`,
        ok: true,
      });
      onGenerated(res);
    } catch (err) {
      if (err instanceof Error && err.name === "UnauthorizedError") {
        onUnauthorized();
        return;
      }
      setStatus({ text: `生成失败: ${err instanceof Error ? err.message : String(err)}`, ok: false });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div>
          <label className="mb-1 block text-xs text-slate-400">剧集标识 (英文/拼音)</label>
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="ep01"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-400">画幅</label>
          <select
            value={aspect}
            onChange={(e) => setAspect(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          >
            <option value="vertical">9:16 竖屏 (1080×1920)</option>
            <option value="landscape">16:9 横屏 (1920×1080)</option>
            <option value="square">1:1 方屏 (1080×1080)</option>
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-400">分镜数</label>
          <input
            type="number"
            min={2}
            max={24}
            value={shots}
            onChange={(e) => setShots(Math.max(2, Math.min(24, Number(e.target.value) || 6)))}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
        </div>
      </div>

      <div>
        <label className="mb-1 block text-xs text-slate-400">故事梗概或小说章节文本</label>
        <textarea
          rows={6}
          value={storyText}
          onChange={(e) => setStoryText(e.target.value)}
          placeholder="输入漫剧主题或粘贴一章小说，Gemini 会自动拆分为约 70% 静态运镜 + 30% Veo 动态镜头，并生成配音与字幕…"
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-sm text-slate-100 outline-none focus:border-blue-500"
        />
      </div>

      <div className="flex flex-col gap-2 pt-1 sm:flex-row sm:items-center">
        <button
          type="button"
          disabled={busy}
          onClick={handleGenerate}
          className="inline-flex min-h-10 items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-blue-500 disabled:opacity-50"
        >
          <Sparkles className="h-4 w-4" />
          {busy ? "正在拆解分镜…" : "Gemini 生成分镜"}
        </button>
        {status && (
          <span className={`text-xs ${status.ok ? "text-emerald-400" : "text-red-400"}`}>
            {status.text}
          </span>
        )}
      </div>
    </div>
  );
}
