import { Check, Columns2, X } from "lucide-react";
import { candidateUrl, type Shot, type ShotCandidate } from "../../api/studio";

interface Props {
  shot: Shot | null;
  onClose: () => void;
  onPick: (shotId: string, candidateId: string) => Promise<void> | void;
}

function parseTag(source?: string): { score: number | null; failed: boolean } {
  if (!source) return { score: null, failed: false };
  const m = source.match(/\+qc(\d+(?:\.\d+)?)/i);
  const failed = /\+(?:qc\d+(?:\.\d+)?(?:r\d+)?|asr\d+(?:\.\d+)?)!/i.test(source);
  return { score: m ? Number(m[1]) : null, failed };
}

export function CandidateCompareModal({ shot, onClose, onPick }: Props) {
  if (!shot) return null;
  const cands: ShotCandidate[] = shot.candidates || [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-3"
      onClick={onClose}
    >
      <div
        className="flex max-h-[92dvh] w-full max-w-4xl flex-col overflow-hidden rounded-xl border border-slate-700 bg-slate-950"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center justify-between gap-2 border-b border-slate-800 px-4 py-3">
          <div className="flex min-w-0 items-center gap-2">
            <Columns2 className="h-4 w-4 shrink-0 text-blue-400" />
            <span className="truncate text-sm font-semibold text-slate-100">
              镜 #{String(shot.sort_order).padStart(2, "0")} 候选并排对比（共 {cands.length} 条）
            </span>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="grid grid-cols-1 gap-3 overflow-y-auto p-4 sm:grid-cols-2">
          {cands.map((cand, idx) => {
            const url = candidateUrl(cand);
            const active = shot.active_candidate?.id === cand.id;
            const tag = parseTag(cand.source);
            return (
              <div
                key={cand.id}
                className={`flex min-w-0 flex-col rounded-xl border p-2.5 ${
                  active
                    ? "border-blue-500 bg-slate-900"
                    : tag.failed
                    ? "border-red-900/70 bg-slate-900/70"
                    : "border-slate-800 bg-slate-900/70"
                }`}
              >
                <div className="mb-2 flex items-center justify-between gap-2 text-xs">
                  <span className="font-medium text-slate-200">
                    候选 #{idx + 1} {cand.kind === "clip" ? "视频" : "图片"}
                  </span>
                  <div className="flex items-center gap-1.5">
                    {tag.score !== null && (
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] tabular-nums ${
                          tag.failed
                            ? "border-red-700 bg-red-950/70 text-red-300"
                            : tag.score >= 8
                            ? "border-emerald-700 bg-emerald-950/60 text-emerald-300"
                            : "border-amber-700 bg-amber-950/50 text-amber-300"
                        }`}
                      >
                        QC {tag.score.toFixed(1)}
                        {tag.failed ? " 未过" : ""}
                      </span>
                    )}
                    {active && (
                      <span className="rounded-full bg-blue-600 px-2 py-0.5 text-[10px] font-medium text-white">
                        当前选用
                      </span>
                    )}
                  </div>
                </div>

                <div className="overflow-hidden rounded-lg border border-slate-800 bg-black">
                  {!url ? (
                    <p className="p-4 text-center text-sm text-amber-300">素材缺失</p>
                  ) : cand.kind === "clip" ? (
                    <video src={url} controls playsInline preload="metadata" className="max-h-72 w-full object-contain" />
                  ) : (
                    <img src={url} alt="" className="max-h-72 w-full object-contain" />
                  )}
                </div>

                <div className="mt-2 flex items-center justify-between gap-2">
                  <span className="min-w-0 truncate font-mono text-[10px] text-slate-400" title={cand.source}>
                    {cand.source || "manual"}
                  </span>
                  {!active && url && (
                    <button
                      type="button"
                      onClick={async () => {
                        await onPick(shot.id, cand.id);
                        onClose();
                      }}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-500"
                    >
                      <Check className="h-3 w-3" />
                      选用此版
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
