import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ClipboardCheck,
  Film,
  History,
  MessageSquarePlus,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  Trash2,
  Wand2,
  XCircle,
} from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type ScriptReviewDiff,
  type ScriptReviewState,
  type ScriptReviewViralMetrics,
  type Shot,
} from "../../api/studio";

interface Props {
  episodeId: string | null;
  shots: Shot[];
  onRefreshEpisode: () => Promise<void>;
  onUnauthorized: () => void;
}

const STATUS_META: Record<string, { label: string; cls: string }> = {
  draft: { label: "待审定", cls: "border-slate-700 bg-slate-900 text-slate-300" },
  reviewing: { label: "审定中", cls: "border-blue-700/70 bg-blue-950/60 text-blue-300" },
  changes_requested: { label: "退回修改", cls: "border-amber-700/70 bg-amber-950/60 text-amber-300" },
  approved: { label: "已审定通过", cls: "border-emerald-700/70 bg-emerald-950/60 text-emerald-300" },
};

const DIM_LABELS: Array<{ key: "narrative" | "dialogue" | "continuity" | "causality" | "cinematography" | "viral"; label: string }> = [
  { key: "narrative", label: "叙事钩子" },
  { key: "dialogue", label: "台词语速" },
  { key: "continuity", label: "设定连戏" },
  { key: "causality", label: "动作因果" },
  { key: "cinematography", label: "分镜语言" },
  { key: "viral", label: "爆款情绪" },
];

const CAT_LABELS: Record<string, string> = {
  narrative: "叙事",
  dialogue: "台词",
  continuity: "连戏",
  causality: "因果",
  cinematography: "分镜",
  viral: "爆款",
};

const GENRE_LABELS: Record<string, string> = {
  xuanhuan: "玄幻",
  zhiguai: "志怪",
  yineng: "异能",
  history_intrigue: "历史权谋",
  urban_corporate: "都市职场",
  unknown: "未识别",
};

const INTENSITY_CLS = ["bg-slate-600", "bg-sky-600", "bg-blue-500", "bg-amber-500", "bg-rose-500"];

function ViralInsight({ viral }: { viral: ScriptReviewViralMetrics }) {
  const curve = viral.intensity_curve ?? [];
  const risks = Object.entries(viral.compliance_risks ?? {});
  const excl = Math.round((viral.exclaim_line_ratio ?? 0) * 100);
  const stat = (label: string, value: string, bad: boolean) => (
    <div className="flex items-center justify-between gap-2 rounded bg-slate-900/70 px-2 py-1">
      <span className="text-slate-400">{label}</span>
      <span className={`font-mono ${bad ? "text-amber-300" : "text-emerald-300"}`}>{value}</span>
    </div>
  );
  return (
    <div className="mt-2.5 rounded border border-slate-800 bg-slate-950/80 p-2.5 text-[11px]">
      <div className="mb-2 flex flex-wrap items-center gap-1.5">
        <span className="font-medium text-slate-300">爆款情绪体检</span>
        <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
          题材 {GENRE_LABELS[viral.genre_guess ?? "unknown"] ?? viral.genre_guess}
        </span>
        {(viral.hook_types ?? []).length > 0 ? (
          (viral.hook_types ?? []).map((h) => (
            <span key={h} className="rounded bg-emerald-950/70 px-1.5 py-0.5 text-[10px] text-emerald-300">
              钩子·{h}
            </span>
          ))
        ) : (
          <span className="rounded bg-amber-950/70 px-1.5 py-0.5 text-[10px] text-amber-300">开场未命中钩子四型</span>
        )}
      </div>
      {curve.length > 0 && (
        <div className="mb-2">
          <div className="mb-1 text-[10px] text-slate-500">每 15 秒情绪强度（1-5）· 相邻持平 {viral.flat_pairs ?? 0} 次</div>
          <div className="flex h-10 items-end gap-1">
            {curve.map((v, i) => (
              <div key={i} className="flex min-w-0 flex-1 flex-col items-center gap-0.5">
                <div
                  className={`w-full rounded-sm ${INTENSITY_CLS[Math.max(0, Math.min(4, v - 1))]}`}
                  style={{ height: `${Math.max(12, v * 20)}%` }}
                  title={`${i * 15}-${(i + 1) * 15}s 强度 ${v}`}
                />
                <span className="font-mono text-[9px] text-slate-500">{i * 15}s</span>
              </div>
            ))}
          </div>
        </div>
      )}
      <div className="grid grid-cols-1 gap-1 sm:grid-cols-2">
        {stat("前 3 秒信息点", `${viral.open_info_points ?? 0} / ≥3`, (viral.open_info_points ?? 0) < 3)}
        {stat(
          "首个反转",
          viral.first_twist_sec === null || viral.first_twist_sec === undefined ? "无" : `${viral.first_twist_sec}s / ≤30s`,
          viral.first_twist_sec === null || viral.first_twist_sec === undefined || viral.first_twist_sec > 30,
        )}
        {stat("爽点密度", `${(viral.payoffs_per_min ?? 0).toFixed(1)} 个/分`, (viral.payoffs_per_min ?? 0) < 3)}
        {stat("结尾 5 秒钩子", viral.end_hook ? "有" : "弱", !viral.end_hook)}
        {stat("感叹号句占比", `${excl}%`, excl >= 50)}
        {stat("术语堆叠句", `${viral.jargon_stacked_lines ?? 0}`, (viral.jargon_stacked_lines ?? 0) >= 3)}
      </div>
      {(viral.payoff_beats ?? []).length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1">
          {(viral.payoff_beats ?? []).map((p) => (
            <span key={`${p.shot_idx}-${p.type}`} className="rounded border border-slate-800 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-300">
              <span className="font-mono text-blue-300">#{p.shot_idx}</span> {p.label}
            </span>
          ))}
        </div>
      )}
      {risks.length > 0 && (
        <div className="mt-2 rounded border border-rose-900/60 bg-rose-950/30 px-2 py-1 text-[10px] text-rose-200">
          题材合规风险：{risks.map(([cat, words]) => `${cat}（${words.slice(0, 3).join("、")}）`).join("；")}
        </div>
      )}
    </div>
  );
}

const CHANGE_LABELS: Record<string, string> = {
  added: "新增", removed: "删除", modified: "修改",
  dialogue: "台词", subtitle: "字幕", prompt: "画面", cast: "角色", acting: "表演", emotion: "情绪",
  shot_scale: "景别", camera_angle: "机位", eyeline: "视线", duration: "时长（秒）", sort_order: "镜序",
};

export function ScriptReviewPanel({ episodeId, shots, onRefreshEpisode, onUnauthorized }: Props) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<ScriptReviewState | null>(null);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [sevFilter, setSevFilter] = useState<"all" | "error" | "warn" | "info">("all");

  // 批注输入
  const [annShotIdx, setAnnShotIdx] = useState<string>("");
  const [annSeverity, setAnnSeverity] = useState<"error" | "warn" | "info">("warn");
  const [annText, setAnnText] = useState("");

  // 一键修订与 Diff 预览
  const [revInstruction, setRevInstruction] = useState("");
  const [previewDiff, setPreviewDiff] = useState<{
    summary: string; method: string; diff: ScriptReviewDiff; token: string; story?: string; episode: string;
  } | null>(null);
  const [synthTtsAnimatic, setSynthTtsAnimatic] = useState(true);

  const loadState = useCallback(async () => {
    if (!episodeId) return;
    setLoading(true);
    try {
      const res = await studioApi.getScriptReview(episodeId);
      setState(res);
    } catch (e) {
      if (e instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setMsg({ text: e instanceof Error ? e.message : "加载剧情审定状态失败", ok: false });
    } finally {
      setLoading(false);
    }
  }, [episodeId, onUnauthorized]);

  useEffect(() => {
    setPreviewDiff(null);
    setMsg(null);
    if (episodeId) {
      void loadState();
    } else {
      setState(null);
    }
  }, [episodeId, shots.length, loadState]);

  if (!episodeId) return null;

  const statusKey = state?.script_review_status || "draft";
  const meta = STATUS_META[statusKey] || STATUS_META.draft;
  const review = state?.latest_review || null;
  const findings = (review?.findings || []).filter((f) => sevFilter === "all" || f.severity === sevFilter);

  const runAction = async (key: string, fn: () => Promise<void>) => {
    setBusy(key);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      if (e instanceof UnauthorizedError) {
        onUnauthorized();
        return;
      }
      setMsg({ text: e instanceof Error ? e.message : "操作失败", ok: false });
    } finally {
      setBusy(null);
    }
  };

  const handleAudit = (useLlm: boolean) =>
    runAction(useLlm ? "audit-llm" : "audit-rules", async () => {
      const res = await studioApi.runScriptAudit(episodeId, useLlm);
      setState(res);
      setOpen(true);
      setMsg({
        text: `审定完成（${res.review.method}）：综合 ${res.review.overall_score}/100，共发现 ${res.review.findings.length} 项建议`,
        ok: res.review.verdict !== "fail",
      });
    });

  const handleDecision = (status: "approved" | "changes_requested") =>
    runAction(`decide-${status}`, async () => {
      const res = await studioApi.decideScriptReview(episodeId, {
        status,
        note: status === "changes_requested" && annText.trim() ? annText.trim() : "",
      });
      setState(res);
      if (status === "changes_requested" && annText.trim()) setAnnText("");
      await onRefreshEpisode();
      setMsg({
        text: status === "approved" ? "本集剧本与分镜已审定通过并锁版，可进入开拍阶段" : "已退回修改，请按批注调整后重新审定",
        ok: status === "approved",
      });
    });

  const handleAddAnnotation = () =>
    runAction("add-ann", async () => {
      if (!annText.trim()) return;
      const idxNum = annShotIdx ? Number(annShotIdx) : null;
      const matchedShot = idxNum ? shots.find((s) => s.sort_order === idxNum) : undefined;
      const res = await studioApi.addScriptAnnotation(episodeId, {
        comment: annText.trim(),
        shot_id: matchedShot?.id || "",
        shot_idx: idxNum,
        severity: annSeverity,
      });
      setState(res.state);
      setAnnText("");
      setMsg({ text: "已添加审定批注", ok: true });
    });

  const handleToggleAnnotation = (aid: string, curStatus: string) =>
    runAction(`ann-${aid}`, async () => {
      await studioApi.updateScriptAnnotation(aid, { status: curStatus === "open" ? "resolved" : "open" });
      await loadState();
    });

  const handleDeleteAnnotation = (aid: string) =>
    runAction(`del-${aid}`, async () => {
      await studioApi.deleteScriptAnnotation(aid);
      await loadState();
    });

  const handleRevise = (dryRun: boolean) =>
    runAction(dryRun ? "revise-dry" : "revise-apply", async () => {
      if (!dryRun && (!previewDiff?.token || previewDiff.episode !== episodeId)) return;
      if (dryRun) setPreviewDiff(null);
      const res = await studioApi.reviseScript(episodeId, {
        instruction: revInstruction.trim(),
        use_llm: true,
        dry_run: dryRun,
        preview_token: dryRun ? undefined : previewDiff?.token,
        resolve_annotations: true,
      });
      if (dryRun) {
        if (!res.preview_token) throw new Error("未收到有效预览，请重新生成修订预览");
        setPreviewDiff({ summary: res.summary, method: res.method, diff: res.diff, token: res.preview_token,
          story: res.story_text, episode: episodeId });
        setMsg({ text: `修订预览已生成（改动 ${res.diff.changed_shots} 镜），确认无误可点「应用预览并留快照」`, ok: true });
      } else {
        setPreviewDiff(null);
        setRevInstruction("");
        if (res.state) setState(res.state);
        await onRefreshEpisode();
        setMsg({ text: `已完成修订（${res.summary}），旧版已自动存入修订快照`, ok: true });
      }
    });

  const handleRollback = (revId: string) =>
    runAction(`rb-${revId}`, async () => {
      const res = await studioApi.rollbackScript(episodeId, revId);
      setState(res.state);
      setPreviewDiff(null);
      await onRefreshEpisode();
      setMsg({ text: `已回滚到历史修订版本 ${revId}`, ok: true });
    });

  const handleGenerateAnimatic = () =>
    runAction("animatic", async () => {
      const res = await studioApi.generateAnimatic(episodeId, { synth_tts: synthTtsAnimatic, with_bgm: true });
      setState(res.state);
      const warnings = res.animatic.warnings || [];
      setMsg({
        text: [`分镜预演已生成（${res.animatic.duration_sec || 0}s，共 ${res.animatic.shot_count || shots.length} 镜）`, ...warnings].join("。"),
        ok: !warnings.length,
      });
    });

  return (
    <div className="mt-2.5 rounded-lg border border-slate-800 bg-slate-950/85">
      {/* 折叠头条 */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex min-w-0 items-center gap-2 text-left text-xs font-medium text-slate-200 hover:text-white"
        >
          <ClipboardCheck className="h-3.5 w-3.5 shrink-0 text-blue-400" />
          <span>前期剧情审定（0-GPU）</span>
          <span className={`inline-flex items-center rounded border px-1.5 py-0.5 text-[11px] font-medium ${meta.cls}`}>
            {meta.label}
          </span>
          {review && (
            <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
              {review.overall_score}/100
            </span>
          )}
          {state?.review_stale && (
            <span className="rounded border border-amber-800/70 bg-amber-950/60 px-1.5 py-0.5 text-[11px] text-amber-300">
              稿件已改动待重审
            </span>
          )}
          {(state?.open_annotations || 0) > 0 && (
            <span className="rounded border border-rose-800/60 bg-rose-950/50 px-1.5 py-0.5 text-[11px] text-rose-300">
              待处理批注 {state?.open_annotations}
            </span>
          )}
          {state?.require_gate && (
            <span className="rounded border border-emerald-800/60 bg-emerald-950/40 px-1.5 py-0.5 text-[11px] text-emerald-300">
              开拍门禁已启
            </span>
          )}
          {open ? <ChevronUp className="h-3.5 w-3.5 text-slate-400" /> : <ChevronDown className="h-3.5 w-3.5 text-slate-400" />}
        </button>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            disabled={Boolean(busy) || loading}
            onClick={() => handleAudit(true)}
            className="inline-flex items-center gap-1 rounded border border-blue-700/70 bg-blue-950/60 px-2 py-1 text-[11px] font-medium text-blue-200 hover:border-blue-500 disabled:opacity-45"
          >
            <Sparkles className="h-3 w-3 shrink-0" />
            {busy === "audit-llm" ? "AI 审稿中…" : "AI 深度审稿"}
          </button>
          <button
            type="button"
            disabled={Boolean(busy) || (statusKey === "approved" && Boolean(state?.script_approved_fresh))}
            onClick={() => handleDecision("approved")}
            className="inline-flex items-center gap-1 rounded border border-emerald-700/70 bg-emerald-950/60 px-2 py-1 text-[11px] font-medium text-emerald-200 hover:border-emerald-500 disabled:opacity-45"
          >
            <ShieldCheck className="h-3 w-3 shrink-0" />
            {statusKey === "approved" && state?.script_approved_fresh ? "已审定解锁" : "审定通过"}
          </button>
        </div>
      </div>

      {open && (
        <div className="space-y-3 border-t border-slate-800/90 p-3 text-xs">
          {msg && (
            <div
              className={`rounded border px-2.5 py-1.5 text-xs ${
                msg.ok
                  ? "border-emerald-800/70 bg-emerald-950/50 text-emerald-200"
                  : "border-rose-800/70 bg-rose-950/50 text-rose-200"
              }`}
            >
              {msg.text}
            </div>
          )}

          {/* 5 维评分 + 审定总评 */}
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-3">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 font-medium text-slate-200">
                <span>五维剧本与分镜体检</span>
                {review && (
                  <span className="font-mono text-[11px] text-slate-400">
                    ({review.method})
                  </span>
                )}
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() => handleAudit(false)}
                  className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-300 hover:border-slate-500 disabled:opacity-45"
                >
                  {busy === "audit-rules" ? "检查中…" : "离线规则速检"}
                </button>
                <button
                  type="button"
                  disabled={Boolean(busy)}
                  onClick={() => handleDecision("changes_requested")}
                  className="inline-flex items-center gap-1 rounded border border-amber-700/70 bg-amber-950/50 px-2 py-0.5 text-[11px] text-amber-200 hover:border-amber-500 disabled:opacity-45"
                >
                  <XCircle className="h-3 w-3 shrink-0" />
                  退回修改
                </button>
              </div>
            </div>

            {review ? (
              <>
                <p className="mb-2.5 leading-relaxed text-slate-300">{review.summary}</p>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
                  {DIM_LABELS.filter((d) => d.key !== "viral" || typeof review.scores?.viral === "number").map((d) => {
                    const val = review.scores?.[d.key] ?? 0;
                    const barCls = val >= 85 ? "bg-emerald-500" : val >= 70 ? "bg-blue-500" : "bg-amber-500";
                    return (
                      <div key={d.key} className="rounded border border-slate-800 bg-slate-950/80 p-2">
                        <div className="flex items-center justify-between text-[11px]">
                          <span className="text-slate-400">{d.label}</span>
                          <span className="font-mono font-semibold text-slate-100">{val}</span>
                        </div>
                        <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded bg-slate-800">
                          <div className={`h-full ${barCls}`} style={{ width: `${Math.max(0, Math.min(100, val))}%` }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
                {review.metrics?.viral?.applicable && <ViralInsight viral={review.metrics.viral} />}

                {/* 发现列表 */}
                <div className="mt-3">
                  <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                    <span className="text-[11px] font-medium text-slate-400">
                      审定问题与建议（{findings.length}）
                    </span>
                    <div className="flex items-center gap-1 text-[11px]">
                      {(["all", "error", "warn", "info"] as const).map((k) => (
                        <button
                          key={k}
                          type="button"
                          onClick={() => setSevFilter(k)}
                          className={`rounded px-2 py-0.5 ${
                            sevFilter === k ? "bg-slate-700 text-white" : "bg-slate-900 text-slate-400 hover:text-slate-200"
                          }`}
                        >
                          {k === "all" ? "全部" : k === "error" ? "阻断" : k === "warn" ? "建议" : "提示"}
                        </button>
                      ))}
                    </div>
                  </div>
                  {findings.length === 0 ? (
                    <div className="flex items-center gap-1.5 rounded border border-emerald-900/60 bg-emerald-950/30 px-2.5 py-2 text-[11px] text-emerald-300">
                      <CheckCircle2 className="h-3.5 w-3.5 shrink-0" />
                      当前筛选下无未解决缺陷。
                    </div>
                  ) : (
                    <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                      {findings.map((f) => {
                        const sevCls =
                          f.severity === "error"
                            ? "border-rose-800/70 bg-rose-950/40 text-rose-200"
                            : f.severity === "warn"
                              ? "border-amber-800/60 bg-amber-950/35 text-amber-200"
                              : "border-slate-800 bg-slate-950/70 text-slate-300";
                        return (
                          <div key={f.id} className={`rounded border p-2 ${sevCls}`}>
                            <div className="flex flex-wrap items-center gap-1.5 font-medium">
                              <AlertTriangle className="h-3 w-3 shrink-0" />
                              <span>{f.title}</span>
                              <span className="rounded bg-slate-900/80 px-1.5 py-0.5 text-[10px] text-slate-300">
                                {CAT_LABELS[f.category] || f.category}
                              </span>
                              {f.shot_idx !== null && f.shot_idx !== undefined && (
                                <span className="rounded bg-slate-900/80 px-1.5 py-0.5 font-mono text-[10px] text-blue-300">
                                  镜 #{f.shot_idx}
                                </span>
                              )}
                            </div>
                            <p className="mt-1 text-[11px] opacity-90">{f.detail}</p>
                            <p className="mt-0.5 text-[11px] text-emerald-300">改法：{f.suggestion}</p>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <p className="text-[11px] text-slate-400">
                尚未对本集执行开拍前剧本审定。点击右上角「AI 深度审稿」或「离线规则速检」即可在 0-GPU 条件下排查节奏、台词、物理因果与连戏漏洞。
              </p>
            )}
          </div>

          {/* 人工批注 + 一键修订 + 0-GPU 预演（双栏响应布局） */}
          <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
            {/* 左栏：逐镜批注 + 一键智能修订 */}
            <div className="space-y-2.5 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
              <div className="flex items-center gap-1.5 font-medium text-slate-200">
                <MessageSquarePlus className="h-3.5 w-3.5 text-blue-400" />
                <span>逐镜人工批注与一键修订</span>
              </div>

              <div className="flex flex-wrap gap-1.5">
                <select
                  value={annShotIdx}
                  onChange={(e) => setAnnShotIdx(e.target.value)}
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200"
                >
                  <option value="">全集</option>
                  {shots.map((s) => (
                    <option key={s.id} value={String(s.sort_order)}>
                      镜 #{s.sort_order}
                    </option>
                  ))}
                </select>
                <select
                  value={annSeverity}
                  onChange={(e) => setAnnSeverity(e.target.value as "error" | "warn" | "info")}
                  className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-200"
                >
                  <option value="error">阻断</option>
                  <option value="warn">建议</option>
                  <option value="info">备注</option>
                </select>
                <input
                  value={annText}
                  onChange={(e) => setAnnText(e.target.value)}
                  placeholder="输入审定意见（如：镜5拆出1.8s纯枪口焰特写）"
                  className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                />
                <button
                  type="button"
                  disabled={Boolean(busy) || !annText.trim()}
                  onClick={handleAddAnnotation}
                  className="rounded bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-500 disabled:opacity-45"
                >
                  记批注
                </button>
              </div>

              {(state?.annotations || []).length > 0 && (
                <div className="max-h-36 space-y-1.5 overflow-y-auto pr-1">
                  {(state?.annotations || []).map((a) => (
                    <div
                      key={a.id}
                      className={`flex items-start justify-between gap-2 rounded border px-2 py-1.5 text-[11px] ${
                        a.status === "resolved"
                          ? "border-slate-800 bg-slate-950/50 text-slate-500 line-through"
                          : "border-slate-700 bg-slate-950 text-slate-200"
                      }`}
                    >
                      <div className="min-w-0 flex-1">
                        <span className="mr-1.5 font-mono text-[10px] text-blue-300">
                          {a.shot_idx ? `镜#${a.shot_idx}` : "全集"}
                        </span>
                        <span>{a.comment}</span>
                      </div>
                      <div className="flex shrink-0 items-center gap-1">
                        <button
                          type="button"
                          onClick={() => handleToggleAnnotation(a.id, a.status)}
                          className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300 hover:border-emerald-500"
                        >
                          {a.status === "open" ? "已解决" : "重开"}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDeleteAnnotation(a.id)}
                          className="rounded p-0.5 text-slate-400 hover:text-rose-400"
                          title="删除批注"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              )}

              {/* 一键修订 */}
              <div className="space-y-1.5 border-t border-slate-800 pt-2">
                <input
                  value={revInstruction}
                  disabled={Boolean(busy)}
                  onChange={(e) => { setRevInstruction(e.target.value); setPreviewDiff(null); }}
                  placeholder="可选追加全局改稿指令（留空则按以上审定问题与未解决批注修订）"
                  className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-[11px] text-slate-100"
                />
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    disabled={Boolean(busy) || shots.length === 0}
                    onClick={() => handleRevise(true)}
                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-45"
                  >
                    <Wand2 className="h-3 w-3 shrink-0" />
                    {busy === "revise-dry" ? "生成预览中…" : "预览修订"}
                  </button>
                  <button
                    type="button"
                    disabled={Boolean(busy) || !previewDiff?.token || previewDiff.episode !== episodeId}
                    onClick={() => handleRevise(false)}
                    className="inline-flex items-center gap-1 rounded bg-emerald-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-emerald-500 disabled:opacity-45"
                  >
                    <Sparkles className="h-3 w-3 shrink-0" />
                    {busy === "revise-apply" ? "应用中…" : "应用预览并留快照"}
                  </button>
                </div>

                {previewDiff && previewDiff.episode === episodeId && (
                  <div className="rounded border border-blue-800/60 bg-slate-950 p-2 text-[11px]">
                    <div className="font-medium text-blue-300">
                    {previewDiff.method === "llm" ? "AI 修订预览" : "离线修订预览"} · {previewDiff.summary}（变动 {previewDiff.diff.changed_shots} 镜）
                    </div>
                    <div className="mt-1 max-h-56 space-y-1 overflow-y-auto break-words text-[11px] text-slate-300">
                      {previewDiff.diff.story_changed && <div>新梗概　{previewDiff.story}</div>}
                      {previewDiff.diff.shot_diffs.map((d) => (
                        <div key={`${d.shot_idx}-${d.change}`} className="rounded bg-slate-900 px-1.5 py-1">
                          <span className="font-mono text-amber-300">第 {d.shot_idx} 镜 · {CHANGE_LABELS[d.change] || d.change}</span>{" "}
                          {d.fields
                            ? Object.entries(d.fields)
                                .map(([k, v]) => <div key={k}>{CHANGE_LABELS[k] || k}　{String(v.before) || "空"} → {String(v.after) || "空"}</div>)
                            : [d.after?.dialogue || d.before?.dialogue, d.after?.prompt || d.before?.prompt,
                               `${d.after?.duration ?? d.before?.duration} 秒`].filter(Boolean).join("　")}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              {/* 修订历史与回滚 */}
              {(state?.revisions || []).length > 0 && (
                <div className="border-t border-slate-800 pt-2">
                  <div className="mb-1 flex items-center gap-1 text-[11px] text-slate-400">
                    <History className="h-3 w-3" />
                    <span>修订快照（可随时回滚）</span>
                  </div>
                  <div className="max-h-24 space-y-1 overflow-y-auto">
                    {(state?.revisions || []).slice(0, 5).map((r) => (
                      <div key={r.id} className="flex items-center justify-between gap-2 rounded bg-slate-950 px-2 py-1 text-[10px] text-slate-300">
                        <span className="min-w-0 truncate">
                          [{r.method}] {r.summary || "历史快照"}（{r.shot_count} 镜）
                        </span>
                        <button
                          type="button"
                          disabled={Boolean(busy)}
                          onClick={() => handleRollback(r.id)}
                          className="inline-flex shrink-0 items-center gap-0.5 rounded border border-slate-700 px-1.5 py-0.5 text-slate-200 hover:border-amber-500"
                        >
                          <RotateCcw className="h-2.5 w-2.5" />
                          回滚
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {/* 右栏：0-GPU 有声分镜预演（Animatic） */}
            <div className="space-y-2.5 rounded-lg border border-slate-800 bg-slate-900/60 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5 font-medium text-slate-200">
                  <Film className="h-3.5 w-3.5 text-emerald-400" />
                  <span>0-GPU 有声分镜预演（Animatic）</span>
                </div>
                <div className="flex items-center gap-2">
                  <label className="inline-flex items-center gap-1 text-[11px] text-slate-300">
                    <input
                      type="checkbox"
                      checked={synthTtsAnimatic}
                      onChange={(e) => setSynthTtsAnimatic(e.target.checked)}
                      className="h-3.5 w-3.5 rounded border-slate-600 bg-slate-950 accent-blue-600"
                    />
                    自动合临时配音
                  </label>
                  <button
                    type="button"
                    disabled={Boolean(busy) || shots.length === 0}
                    onClick={handleGenerateAnimatic}
                    className="inline-flex items-center gap-1 rounded bg-blue-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-blue-500 disabled:opacity-45"
                  >
                    <Film className="h-3 w-3 shrink-0" />
                    {busy === "animatic" ? "合成预演中…" : "生成 0-GPU 预演"}
                  </button>
                </div>
              </div>
              <p className="text-[11px] leading-relaxed text-slate-400">
                无需开卡、零 GPU 成本：把当前全集首帧图（无图自动出分镜文字卡）+ 临时配音 + 中文字幕 + 配乐拼成轻量预演片，开拍前先听台词节奏和剧情转折。
              </p>

              {state?.animatic?.url ? (
                <div className="overflow-hidden rounded-lg border border-slate-800 bg-black">
                  <video
                    key={state.animatic.url}
                    src={state.animatic.url}
                    controls
                    playsInline
                    preload="metadata"
                    className="mx-auto max-h-72 w-full object-contain"
                  />
                </div>
              ) : (
                <div className="flex h-40 items-center justify-center rounded-lg border border-dashed border-slate-800 bg-slate-950/60 text-[11px] text-slate-500">
                  点击右上角「生成 0-GPU 预演」即可在此试看全集有声动态故事板
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
