import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Download, Film, Globe, Languages, RefreshCw } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type OverseasDubLanguage,
  type OverseasDubResult,
} from "../../api/studio";

interface Props {
  episodeId: string;
  onUnauthorized: () => void;
}

export function OverseasDubPanel({ episodeId, onUnauthorized }: Props) {
  const [languages, setLanguages] = useState<OverseasDubLanguage[]>([]);
  const [targetLang, setTargetLang] = useState<string>("en");
  const [renderVideo, setRenderVideo] = useState<boolean>(false);
  const [enableLipSync, setEnableLipSync] = useState<boolean>(false);
  const [perShotLipSync, setPerShotLipSync] = useState<boolean>(true);
  const [burnSubtitles, setBurnSubtitles] = useState<boolean>(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>("");
  const [result, setResult] = useState<OverseasDubResult | null>(null);

  useEffect(() => {
    studioApi
      .getOverseasLanguages()
      .then((res) => setLanguages(res.languages || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    setResult(null);
    setError("");
  }, [episodeId]);

  async function handleGenerate() {
    if (!episodeId) return;
    setBusy(true);
    setError("");
    try {
      const res = await studioApi.generateOverseasDub(episodeId, {
        target_lang: targetLang,
        use_llm: true,
        render_video: renderVideo,
        enable_lip_sync: renderVideo && enableLipSync,
        per_shot_lip_sync: perShotLipSync,
        burn_subtitles: burnSubtitles,
      });
      setResult(res);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setError(err instanceof Error ? err.message : "海外译制生成失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Languages className="h-4 w-4 shrink-0 text-cyan-400" />
            多语种一键出海译制（口型语速校验 + 外语配音成片压制）
          </h3>
          <p className="mt-0.5 text-xs text-slate-400">
            自动生成英/西/日/印尼/韩语短剧译制字幕，并可一键合成外语配音、可选唇形重同步与压制出海成片 MP4
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={targetLang}
            onChange={(e) => setTargetLang(e.target.value)}
            className="min-h-9 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
          >
            {(languages.length > 0
              ? languages
              : [
                  { code: "en", label: "English", unit: "words", max_per_sec: 2.9 },
                  { code: "es", label: "Español", unit: "words", max_per_sec: 3.1 },
                  { code: "id", label: "Bahasa Indonesia", unit: "words", max_per_sec: 2.8 },
                  { code: "ja", label: "日本語", unit: "chars", max_per_sec: 5.2 },
                  { code: "ko", label: "한국어", unit: "chars", max_per_sec: 4.8 },
                ]
            ).map((lg) => (
              <option key={lg.code} value={lg.code}>
                {lg.label} ({lg.code.toUpperCase()})
              </option>
            ))}
          </select>
          <button
            type="button"
            disabled={busy || !episodeId}
            onClick={handleGenerate}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-blue-500 disabled:opacity-40"
          >
            {busy ? <RefreshCw className="h-3.5 w-3.5 animate-spin" /> : <Globe className="h-3.5 w-3.5" />}
            {busy ? (renderVideo ? "配音压制中…" : "译制核算中…") : renderVideo ? "生成外语配音成片" : "生成海外译制包"}
          </button>
          {result && (
            <a
              href={result.srt_url}
              download
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-emerald-300 hover:border-emerald-500"
            >
              <Download className="h-3.5 w-3.5" />
              下载 SRT
            </a>
          )}
          {result?.dubbed_video_url && (
            <a
              href={result.dubbed_video_url}
              download
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-cyan-700 bg-cyan-950/40 px-3 py-1.5 text-xs font-medium text-cyan-200 hover:border-cyan-500"
            >
              <Film className="h-3.5 w-3.5" />
              下载外语成片 MP4
            </a>
          )}
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4 rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2 text-xs text-slate-300">
        <label className="inline-flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={renderVideo}
            onChange={(e) => setRenderVideo(e.target.checked)}
            className="h-4 w-4 rounded accent-blue-600"
          />
          同步合成外语配音并压制成片 MP4
        </label>
        {renderVideo && (
          <>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={burnSubtitles}
                onChange={(e) => setBurnSubtitles(e.target.checked)}
                className="h-4 w-4 rounded accent-blue-600"
              />
              烧录外语硬字幕
            </label>
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={enableLipSync}
                onChange={(e) => setEnableLipSync(e.target.checked)}
                className="h-4 w-4 rounded accent-blue-600"
              />
              启用唇形重同步（本地 InfiniteTalk / 云端 Sync Labs 自动回落）
            </label>
            {enableLipSync && (
              <label className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={perShotLipSync}
                  onChange={(e) => setPerShotLipSync(e.target.checked)}
                  className="h-4 w-4 rounded accent-blue-600"
                />
                逐镜切片精准对口型（空镜零损耗）
              </label>
            )}
          </>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-red-800 bg-red-950/40 px-3 py-2 text-xs text-red-300">
          {error}
        </div>
      )}

      {result?.video_note && (
        <div className="rounded-lg border border-amber-800 bg-amber-950/30 px-3 py-2 text-xs text-amber-300">
          {result.video_note}
        </div>
      )}

      {result && (
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-slate-200">
              语种: {result.language_label}
            </span>
            <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-slate-200">
              字幕条目: {result.cue_count} 句
            </span>
            {result.dubbed_video_url && (
              <span className="rounded-full bg-cyan-950 px-2.5 py-0.5 text-cyan-200">
                外语成片已就绪
                {result.lip_synced
                  ? `（已重同步 ${result.lip_synced_segments ?? 1} 段 · ${result.lip_sync_provider || "lip-sync"}）`
                  : "（已混入外语配音）"}
              </span>
            )}
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 ${
                result.over_budget_count === 0
                  ? "bg-emerald-950 text-emerald-300"
                  : "bg-amber-950 text-amber-300"
              }`}
            >
              {result.over_budget_count === 0 ? (
                <CheckCircle2 className="h-3.5 w-3.5" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5" />
              )}
              {result.over_budget_count === 0
                ? "全部语速符合口型时长预算"
                : `${result.over_budget_count} 句语速超标（建议精简译文）`}
            </span>
          </div>

          <div className="max-h-56 space-y-1.5 overflow-y-auto rounded-lg border border-slate-800 bg-slate-950 p-2.5">
            {result.cues.map((c) => (
              <div
                key={c.idx}
                className={`rounded-md border px-2.5 py-1.5 text-xs ${
                  c.over_budget
                    ? "border-amber-800/80 bg-amber-950/20"
                    : "border-slate-800/80 bg-slate-900/60"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                  <span className="font-mono">
                    #{c.idx} · {c.start_sec.toFixed(1)}s–{c.end_sec.toFixed(1)}s {c.speaker ? `· ${c.speaker}` : ""}
                  </span>
                  <span className={c.over_budget ? "font-medium text-amber-300" : "text-emerald-400"}>
                    语速 {c.pace_ratio}/s {c.over_budget ? "（超预算）" : "（适配）"}
                  </span>
                </div>
                <div className="mt-1 text-slate-400">{c.source_text}</div>
                <div className="mt-0.5 font-medium text-slate-100">{c.target_text}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
