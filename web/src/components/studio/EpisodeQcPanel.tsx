import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Eye,
  Film,
  Mic,
  RefreshCw,
  ShieldCheck,
  UserCheck,
  Waves,
  X,
} from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type EpisodeQcSummary } from "../../api/studio";

interface Props {
  episodeId: string;
  onUnauthorized: () => void;
}

export function EpisodeQcPanel({ episodeId, onUnauthorized }: Props) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<EpisodeQcSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [asrBusy, setAsrBusy] = useState(false);
  const [faceBusy, setFaceBusy] = useState(false);
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [lightbox, setLightbox] = useState(false);
  const [stripModal, setStripModal] = useState<{ title: string; url: string } | null>(null);
  const [errMsg, setErrMsg] = useState("");

  const load = useCallback(
    async (rebuild = false) => {
      setLoading(true);
      setErrMsg("");
      try {
        setData(await studioApi.getEpisodeQcSummary(episodeId, rebuild));
      } catch (err) {
        if (err instanceof UnauthorizedError) return onUnauthorized();
        setErrMsg(err instanceof Error ? err.message : "加载质检数据失败");
      } finally {
        setLoading(false);
      }
    },
    [episodeId, onUnauthorized]
  );

  useEffect(() => {
    setData(null);
    setOpen(false);
  }, [episodeId]);

  useEffect(() => {
    if (open && !data && !loading) {
      load(false);
    }
  }, [open, data, loading, load]);

  async function handleRunAudit(opts: { run_asr?: boolean; run_face?: boolean; run_voice?: boolean }) {
    if (opts.run_asr) setAsrBusy(true);
    if (opts.run_face) setFaceBusy(true);
    if (opts.run_voice) setVoiceBusy(true);
    setErrMsg("");
    try {
      setData(await studioApi.runEpisodeQcAudit(episodeId, { ...opts, rebuild_sheet: false }));
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setErrMsg(err instanceof Error ? err.message : "质检体检失败");
    } finally {
      setAsrBusy(false);
      setFaceBusy(false);
      setVoiceBusy(false);
    }
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="flex min-w-0 items-center gap-2 text-left text-xs font-semibold text-slate-200 hover:text-blue-300"
        >
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" />
          <span className="truncate">本集可视化质检接触表与 ASR 语音体检</span>
          {data && (
            <span className="hidden rounded-full border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] font-normal text-slate-300 sm:inline">
              动态 {data.totals.ready_clips}/{data.totals.shots} · 1080P {data.totals.upscaled} · 锁脸 {data.totals.face_locked}
              {data.totals.asr_checked > 0 ? ` · ASR ${data.totals.asr_passed}/${data.totals.asr_checked}` : ""}
            </span>
          )}
          {open ? <ChevronUp className="h-3.5 w-3.5 shrink-0 text-slate-400" /> : <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />}
        </button>

        {open && (
          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              disabled={loading || asrBusy || faceBusy || voiceBusy}
              onClick={() => load(true)}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              重建接触表
            </button>
            <button
              type="button"
              disabled={loading || asrBusy || faceBusy || voiceBusy}
              onClick={() => handleRunAudit({ run_face: true })}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-emerald-700/80 bg-emerald-950/50 px-2.5 py-1 text-[11px] font-medium text-emerald-200 hover:border-emerald-500 disabled:opacity-50"
            >
              <UserCheck className="h-3 w-3" />
              {faceBusy ? "验脸中…" : "多角色相似度体检"}
            </button>
            <button
              type="button"
              disabled={loading || asrBusy || faceBusy || voiceBusy}
              onClick={() => handleRunAudit({ run_voice: true })}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-amber-700/80 bg-amber-950/50 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:border-amber-500 disabled:opacity-50"
            >
              <Waves className="h-3 w-3" />
              {voiceBusy ? "查声纹中…" : "跨镜声纹一致性"}
            </button>
            <button
              type="button"
              disabled={loading || asrBusy || faceBusy || voiceBusy}
              onClick={() => handleRunAudit({ run_asr: true })}
              className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-blue-700/80 bg-blue-950/60 px-2.5 py-1 text-[11px] font-medium text-blue-200 hover:border-blue-500 disabled:opacity-50"
            >
              <Mic className="h-3 w-3" />
              {asrBusy ? "听写体检中…" : "逐镜 ASR 普通话体检"}
            </button>
          </div>
        )}
      </div>

      {open && (
        <div className="mt-3 space-y-3 border-t border-slate-800 pt-3">
          {errMsg && (
            <div className="rounded-lg border border-red-800/80 bg-red-950/50 px-3 py-2 text-xs text-red-200">
              {errMsg}
            </div>
          )}

          {loading && !data && <div className="text-xs text-slate-400">正在生成本集 3 帧/镜接触表…</div>}

          {data && (
            <>
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] text-slate-400">动态切片</div>
                  <div className="mt-0.5 text-sm font-semibold text-slate-100">
                    {data.totals.ready_clips} / {data.totals.shots}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] text-slate-400">1080P 超分</div>
                  <div className="mt-0.5 text-sm font-semibold text-emerald-300">
                    {data.totals.upscaled} / {data.totals.shots}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] text-slate-400">真人锁脸</div>
                  <div className="mt-0.5 text-sm font-semibold text-blue-300">
                    {data.totals.face_locked} / {data.totals.shots}
                  </div>
                </div>
                <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2">
                  <div className="text-[11px] text-slate-400">ASR 普通话通过</div>
                  <div className="mt-0.5 text-sm font-semibold text-amber-300">
                    {data.totals.asr_checked > 0 ? `${data.totals.asr_passed} / ${data.totals.asr_checked}` : "待体检"}
                  </div>
                </div>
              </div>

              {data.contact_sheet_url ? (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px] text-slate-400">
                    <span>整集逐镜 3 帧接触表（点击查看大图核查连续性）</span>
                    <button
                      type="button"
                      onClick={() => setLightbox(true)}
                      className="inline-flex items-center gap-1 text-blue-400 hover:text-blue-300"
                    >
                      <Eye className="h-3 w-3" />
                      全屏放大
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => setLightbox(true)}
                    className="block w-full overflow-hidden rounded-lg border border-slate-800 bg-slate-950"
                  >
                    <img
                      src={data.contact_sheet_url}
                      alt="整集质检接触表"
                      className="max-h-72 w-full object-contain"
                    />
                  </button>
                </div>
              ) : (
                <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-4 text-center text-xs text-slate-500">
                  暂无可拼接的分镜图片或动态切片。
                </div>
              )}

              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {data.shots.map((sh) => (
                  <div
                    key={sh.shot_id}
                    className="min-w-0 rounded-lg border border-slate-800 bg-slate-950 p-2.5 text-[11px]"
                  >
                    <div className="flex items-center justify-between gap-1.5">
                      <span className="font-semibold text-slate-100">
                        #{String(sh.sort_order).padStart(2, "0")}
                      </span>
                      <div className="flex flex-wrap items-center gap-1">
                        {sh.width > 0 && (
                          <span className="rounded border border-slate-700 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                            {sh.width}x{sh.height}
                          </span>
                        )}
                        {sh.upscaled && (
                          <span className="rounded border border-emerald-700/80 bg-emerald-950/60 px-1.5 py-0.5 text-[10px] text-emerald-300">
                            1080P
                          </span>
                        )}
                        {sh.face_locked && (
                          <span className="rounded border border-blue-700/80 bg-blue-950/60 px-1.5 py-0.5 text-[10px] text-blue-300">
                            锁脸
                          </span>
                        )}
                      </div>
                    </div>
                    {sh.dialogue && (
                      <div className="mt-1 truncate text-slate-400">{sh.dialogue}</div>
                    )}
                    {sh.asr && !sh.asr.skipped && (
                      <div
                        className={`mt-1.5 flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] ${
                          sh.asr.passed
                            ? "bg-emerald-950/60 text-emerald-300"
                            : "bg-red-950/60 text-red-300"
                        }`}
                      >
                        <CheckCircle2 className="h-3 w-3 shrink-0" />
                        <span className="truncate">
                          ASR {Math.round(Number(sh.asr.match_ratio || 0) * 100)}% · 口音:{sh.asr.accent_issues || "无"}
                        </span>
                      </div>
                    )}
                    {sh.faces && sh.faces.length > 0 && (
                      <div className="mt-1.5 flex flex-wrap gap-1">
                        {sh.faces.map((f) => (
                          <span
                            key={f.name}
                            className={`rounded border px-1.5 py-0.5 text-[10px] tabular-nums ${
                              f.passed
                                ? "border-emerald-800 bg-emerald-950/50 text-emerald-300"
                                : "border-red-800 bg-red-950/50 text-red-300"
                            }`}
                          >
                            {f.name} {f.mean.toFixed(2)} · 在画{Math.round(f.presence * 100)}%
                          </span>
                        ))}
                      </div>
                    )}
                    {sh.voice_timbre && !sh.voice_timbre.skipped && (
                      <div
                        className={`mt-1 inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] tabular-nums ${
                          sh.voice_timbre.passed
                            ? "bg-emerald-950/50 text-emerald-300"
                            : "bg-amber-950/60 text-amber-300"
                        }`}
                      >
                        <Waves className="h-3 w-3 shrink-0" />
                        <span>声纹一致 {Number(sh.voice_timbre.similarity || 0).toFixed(2)}</span>
                      </div>
                    )}
                    {sh.gnm_face && !sh.gnm_face.skipped && (
                      <div className="mt-1 flex flex-wrap gap-1 text-[10px] tabular-nums">
                        <span
                          className={`rounded border px-1.5 py-0.5 ${
                            sh.gnm_face.lip_frozen_flag
                              ? "border-red-800 bg-red-950/60 text-red-300"
                              : "border-emerald-800/80 bg-emerald-950/40 text-emerald-300"
                          }`}
                        >
                          GNM 口型 {Number(sh.gnm_face.lip_sync_score || 0).toFixed(2)}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 ${
                            sh.gnm_face.flat_expression_flag
                              ? "border-amber-800 bg-amber-950/60 text-amber-300"
                              : "border-slate-700 bg-slate-900 text-slate-300"
                          }`}
                        >
                          神态 {Number(sh.gnm_face.expression_liveliness || 0).toFixed(2)}
                        </span>
                        <span
                          className={`rounded border px-1.5 py-0.5 ${
                            sh.gnm_face.dead_stare_flag
                              ? "border-red-800 bg-red-950/60 text-red-300"
                              : "border-slate-700 bg-slate-900 text-slate-300"
                          }`}
                        >
                          盯镜 {Math.round(Number(sh.gnm_face.gaze_stare_ratio || 0) * 100)}%
                        </span>
                        {sh.gnm_face.face_distortion_flag && (
                          <span className="rounded border border-red-800 bg-red-950/60 px-1.5 py-0.5 text-red-300">
                            面部畸变预警
                          </span>
                        )}
                      </div>
                    )}
                    {sh.motion_strip_url && (
                      <div className="mt-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            setStripModal({
                              title: `镜 #${String(sh.sort_order).padStart(2, "0")} 5 时刻动态表情连拍`,
                              url: `${sh.motion_strip_url}?t=${Date.now()}`,
                            })
                          }
                          className="inline-flex items-center gap-1 text-[10px] text-blue-400 hover:text-blue-300"
                        >
                          <Film className="h-3 w-3" />
                          查看 5 时刻动态表情连拍
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </>
          )}
        </div>
      )}

      {stripModal && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-3"
          onClick={() => setStripModal(null)}
        >
          <div
            className="relative max-h-[90dvh] w-full max-w-5xl overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-3"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mb-2 flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-100">{stripModal.title}</span>
              <button
                type="button"
                onClick={() => setStripModal(null)}
                className="rounded-lg bg-slate-900 p-1 text-slate-200 hover:bg-slate-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <img src={stripModal.url} alt={stripModal.title} className="h-auto w-full rounded" />
          </div>
        </div>
      )}

      {lightbox && data?.contact_sheet_url && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/85 p-3"
          onClick={() => setLightbox(false)}
        >
          <div
            className="relative max-h-[92dvh] max-w-5xl overflow-auto rounded-xl border border-slate-700 bg-slate-950 p-2"
            onClick={(e) => e.stopPropagation()}
          >
            <button
              type="button"
              onClick={() => setLightbox(false)}
              className="absolute right-3 top-3 rounded-lg bg-slate-900/90 p-1.5 text-slate-200 hover:bg-slate-800"
            >
              <X className="h-4 w-4" />
            </button>
            <img src={data.contact_sheet_url} alt="整集质检接触表大图" className="h-auto w-full rounded" />
          </div>
        </div>
      )}
    </div>
  );
}
