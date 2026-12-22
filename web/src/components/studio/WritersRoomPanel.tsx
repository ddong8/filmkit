import { useEffect, useState } from "react";
import { BookOpen, ChevronDown, ChevronUp, GitBranch, Plus, Save, Sparkles, Trash2 } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type StoryLedger,
  type StoryLedgerHook,
  type WritersRoomReport,
} from "../../api/studio";

interface Props {
  projectId: string;
  report?: WritersRoomReport | null;
  onUnauthorized: () => void;
}

const SCORE_LABELS: Record<string, string> = {
  hook: "钩子/悬念",
  pacing_density: "节奏反转",
  character_voice: "人物声线",
  subtext: "潜台词",
  causality: "物理因果",
  continuity_payoff: "伏笔连贯",
};

export function WritersRoomPanel({ projectId, report, onUnauthorized }: Props) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"script" | "ledger">("script");
  const [ledger, setLedger] = useState<StoryLedger | null>(null);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [savingLedger, setSavingLedger] = useState(false);
  const [newHookText, setNewHookText] = useState("");
  const [newHookUrgency, setNewHookUrgency] = useState<"high" | "normal" | "low">("high");
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  async function loadLedger() {
    setLoadingLedger(true);
    try {
      const res = await studioApi.getStoryLedger(projectId);
      setLedger(res.story_ledger);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
    } finally {
      setLoadingLedger(false);
    }
  }

  useEffect(() => {
    if (open && !ledger && !loadingLedger) {
      void loadLedger();
    }
  }, [open, projectId]);

  async function handleSaveLedger(next: StoryLedger, msg = "跨集伏笔账本已保存") {
    setSavingLedger(true);
    setNotice(null);
    try {
      const res = await studioApi.putStoryLedger(projectId, { ...next, merge: false });
      setLedger(res.story_ledger);
      setNotice({ text: msg, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    } finally {
      setSavingLedger(false);
    }
  }

  function handleAddHook() {
    const txt = newHookText.trim();
    if (!txt || !ledger) return;
    const nextHook: StoryLedgerHook = {
      id: `H${String(ledger.open_hooks.length + ledger.paid_off_hooks.length + 1).padStart(2, "0")}`,
      setup: txt,
      urgency: newHookUrgency,
      planted_ep: "manual",
    };
    setNewHookText("");
    void handleSaveLedger({ ...ledger, open_hooks: [...ledger.open_hooks, nextHook] }, "已新增未回收伏笔");
  }

  function handleRemoveHook(idx: number) {
    if (!ledger) return;
    const nextHooks = ledger.open_hooks.filter((_, i) => i !== idx);
    void handleSaveLedger({ ...ledger, open_hooks: nextHooks }, "已移除该条伏笔");
  }

  function handleMarkPaidOff(idx: number) {
    if (!ledger) return;
    const target = ledger.open_hooks[idx];
    if (!target) return;
    const nextOpen = ledger.open_hooks.filter((_, i) => i !== idx);
    const nextPaid = [
      ...ledger.paid_off_hooks,
      { ...target, payoff: target.payoff || "已在本集回收", resolved_ep: target.resolved_ep || "manual" },
    ];
    void handleSaveLedger({ ...ledger, open_hooks: nextOpen, paid_off_hooks: nextPaid }, "已标记为已回收伏笔");
  }

  const scenes = report?.literary_script?.scenes || [];
  const pitches = report?.pitch_selection?.pitches || [];

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left"
      >
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <BookOpen className="h-4 w-4 shrink-0 text-blue-400" />
          <span className="text-xs font-semibold text-slate-100">多智能体编剧室档案与跨集伏笔账本</span>
          {report && (
            <span
              className={`rounded-md border px-2 py-0.5 text-[11px] font-medium ${
                report.overall_score >= 85
                  ? "border-emerald-700/70 bg-emerald-950/60 text-emerald-300"
                  : report.overall_score >= 75
                  ? "border-amber-700/70 bg-amber-950/60 text-amber-200"
                  : "border-rose-700/70 bg-rose-950/60 text-rose-200"
              }`}
            >
              终审 {report.overall_score}/100 · {report.rounds?.length || 1} 轮
            </span>
          )}
          {ledger && (
            <span className="rounded-md border border-slate-700 bg-slate-950 px-2 py-0.5 text-[11px] text-slate-300">
              未回收伏笔 {ledger.open_hooks.length} 条
            </span>
          )}
        </div>
        {open ? (
          <ChevronUp className="h-4 w-4 shrink-0 text-slate-400" />
        ) : (
          <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
        )}
      </button>

      {open && (
        <div className="space-y-3 border-t border-slate-800 p-3.5">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setTab("script")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                tab === "script"
                  ? "bg-blue-600 text-white"
                  : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-blue-500"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              双层潜台词剧本与提案择优
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("ledger");
                if (!ledger) void loadLedger();
              }}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium ${
                tab === "ledger"
                  ? "bg-blue-600 text-white"
                  : "border border-slate-700 bg-slate-950 text-slate-300 hover:border-blue-500"
              }`}
            >
              <GitBranch className="h-3.5 w-3.5" />
              跨集因果伏笔账本（Story Ledger）
            </button>
          </div>

          {notice && (
            <div
              className={`rounded-lg border px-3 py-1.5 text-xs ${
                notice.ok
                  ? "border-emerald-800 bg-emerald-950/40 text-emerald-300"
                  : "border-rose-800 bg-rose-950/40 text-rose-300"
              }`}
            >
              {notice.text}
            </div>
          )}

          {tab === "script" ? (
            !report ? (
              <p className="py-4 text-center text-xs text-slate-400">
                本集尚未运行「AI 编剧室精写」；点击上方蓝按钮后，此处将展示 3 路提案择优、6 维裁判迭代轨迹与逐场双层潜台词剧本。
              </p>
            ) : (
              <div className="space-y-3">
                {/* 6 维评分 + 黄金3秒/结尾悬念 */}
                <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-xs">
                  <div className="flex flex-wrap gap-1.5">
                    {Object.entries(report.scores || {}).map(([k, v]) => (
                      <span
                        key={k}
                        className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[11px] text-slate-200"
                      >
                        {SCORE_LABELS[k] || k} {v}
                      </span>
                    ))}
                  </div>
                  {report.hook_3s && (
                    <p className="text-slate-300">
                      <span className="text-slate-400">黄金 3 秒钩子：</span>
                      {report.hook_3s}
                    </p>
                  )}
                  {report.cliffhanger && (
                    <p className="text-slate-300">
                      <span className="text-slate-400">结尾追更悬念：</span>
                      {report.cliffhanger}
                    </p>
                  )}
                  {report.summary && (
                    <p className="text-[11px] text-slate-400">总监终评：{report.summary}</p>
                  )}
                </div>

                {/* 3 路提案头脑风暴择优 */}
                {pitches.length > 0 && (
                  <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-semibold text-slate-200">
                        3 路差异化提案择优（胜出：方案 {report.pitch_selection?.winner_id || ""}）
                      </span>
                      {report.pitch_selection?.selection_reason && (
                        <span className="text-[11px] text-slate-400">{report.pitch_selection.selection_reason}</span>
                      )}
                    </div>
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      {pitches.map((p) => {
                        const isWin = p.id === report.pitch_selection?.winner_id;
                        return (
                          <div
                            key={p.id}
                            className={`rounded-lg border p-2.5 text-[11px] ${
                              isWin
                                ? "border-blue-600/80 bg-blue-950/30 text-slate-100"
                                : "border-slate-800 bg-slate-900/70 text-slate-400"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-1 font-semibold">
                              <span>
                                方案 {p.id} · {p.angle || "路线"}
                              </span>
                              <span>{isWin ? "胜出" : `${p.score ?? "-"}分`}</span>
                            </div>
                            <p className="mt-1 font-medium text-slate-200">{p.episode_title}</p>
                            {p.anti_formula_edge && <p className="mt-1 text-slate-400">{p.anti_formula_edge}</p>}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                )}

                {/* 迭代轨迹 */}
                {(report.rounds || []).length > 0 && (
                  <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-[11px]">
                    <p className="font-semibold text-slate-200">审稿改稿迭代轨迹</p>
                    {report.rounds.map((rd) => (
                      <div key={rd.round} className="flex flex-wrap items-baseline gap-2 text-slate-300">
                        <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-slate-200">
                          R{rd.round}: {rd.overall_score}/100
                        </span>
                        {rd.revision_route && (
                          <span className="text-slate-400">
                            [{rd.revision_route === "structural+dialogue" ? "结构+对白回炉" : "对白精修"}]
                          </span>
                        )}
                        <span className="min-w-0 flex-1 text-slate-400">{rd.summary}</span>
                      </div>
                    ))}
                  </div>
                )}

                {/* 逐场双层潜台词剧本 */}
                {scenes.length > 0 && (
                  <div className="space-y-2">
                    {scenes.map((sc, sIdx) => (
                      <details
                        key={sc.scene_idx || sIdx}
                        open={sIdx === 0}
                        className="rounded-lg border border-slate-800 bg-slate-950/60 p-2.5 text-xs"
                      >
                        <summary className="cursor-pointer select-none font-medium text-slate-200">
                          第 {sc.scene_idx || sIdx + 1} 场 · {sc.location || "场景"}（{sc.emotion || "tension"}）
                        </summary>
                        <div className="mt-2 space-y-2">
                          {sc.twist && <p className="text-[11px] text-blue-300">局势转折：{sc.twist}</p>}
                          {(sc.beats || []).map((b, bIdx) => (
                            <div
                              key={bIdx}
                              className="space-y-1 rounded border border-slate-800/90 bg-slate-900/70 p-2 text-[11px]"
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="font-mono text-slate-400">{b.at ?? 0}s</span>
                                <span className="font-semibold text-slate-100">{b.speaker || "动作/反应拍"}</span>
                                {b.eyeline_hint && (
                                  <span className="rounded border border-slate-700 px-1.5 py-0.5 text-[10px] text-slate-300">
                                    视线: {b.eyeline_hint}
                                  </span>
                                )}
                              </div>
                              {b.line && <p className="text-xs font-medium text-slate-100">「{b.line}」</p>}
                              {(b.objective || b.subtext) && (
                                <p className="text-slate-400">
                                  目标：{b.objective || "-"} ｜ 潜台词：{b.subtext || "-"}
                                </p>
                              )}
                              {b.physical_tell && <p className="text-slate-300">泄密动作：{b.physical_tell}</p>}
                            </div>
                          ))}
                        </div>
                      </details>
                    ))}
                  </div>
                )}
              </div>
            )
          ) : (
            <div className="space-y-3 text-xs">
              {loadingLedger && !ledger ? (
                <p className="py-4 text-center text-slate-400">正在加载项目因果伏笔账本…</p>
              ) : ledger ? (
                <>
                  {/* 未回收伏笔管理 */}
                  <div className="space-y-2 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
                    <p className="font-semibold text-slate-200">
                      未回收伏笔（{ledger.open_hooks.length} 条 · 续写下一集自动强制承接）
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <input
                        value={newHookText}
                        onChange={(e) => setNewHookText(e.target.value)}
                        placeholder="新增未回收伏笔（如：冯破袖中半枚烧焦军印来源未明）…"
                        className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
                      />
                      <select
                        value={newHookUrgency}
                        onChange={(e) => setNewHookUrgency(e.target.value as "high" | "normal" | "low")}
                        className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
                      >
                        <option value="high">高优</option>
                        <option value="normal">常规</option>
                        <option value="low">长线</option>
                      </select>
                      <button
                        type="button"
                        disabled={savingLedger || !newHookText.trim()}
                        onClick={handleAddHook}
                        className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
                      >
                        <Plus className="h-3.5 w-3.5" />
                        新增伏笔
                      </button>
                    </div>
                    <div className="space-y-1.5">
                      {ledger.open_hooks.map((h, idx) => (
                        <div
                          key={`${h.id}-${idx}`}
                          className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-800 bg-slate-900/80 px-2.5 py-1.5"
                        >
                          <div className="min-w-0 flex-1 text-slate-200">
                            <span className="mr-1.5 font-mono text-[11px] text-blue-300">
                              [{h.id}/{h.urgency || "normal"}]
                            </span>
                            <span>{h.setup}</span>
                            {h.planted_ep && <span className="ml-1.5 text-[11px] text-slate-500">({h.planted_ep})</span>}
                          </div>
                          <div className="flex shrink-0 items-center gap-1.5">
                            <button
                              type="button"
                              disabled={savingLedger}
                              onClick={() => handleMarkPaidOff(idx)}
                              className="inline-flex items-center gap-1 rounded border border-emerald-800 bg-emerald-950/40 px-2 py-0.5 text-[11px] text-emerald-300 hover:bg-emerald-900/50"
                            >
                              <Save className="h-3 w-3" />
                              标为已回收
                            </button>
                            <button
                              type="button"
                              disabled={savingLedger}
                              onClick={() => handleRemoveHook(idx)}
                              className="rounded border border-slate-700 p-1 text-slate-400 hover:border-rose-700 hover:text-rose-300"
                              aria-label="删除伏笔"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </div>
                        </div>
                      ))}
                      {ledger.open_hooks.length === 0 && (
                        <p className="text-[11px] text-slate-500">当前暂无未回收伏笔。</p>
                      )}
                    </div>
                  </div>

                  {/* 信息差矩阵 + 关系与道具 */}
                  <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                    <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-[11px]">
                      <p className="font-semibold text-slate-200">角色信息差矩阵（防全知穿帮）</p>
                      {Object.entries(ledger.knowledge_gaps || {}).map(([ch, kv]) => (
                        <div key={ch} className="rounded border border-slate-800 bg-slate-900/70 p-2">
                          <p className="font-semibold text-slate-100">{ch}</p>
                          {kv.knows?.length > 0 && <p className="text-slate-300">已知：{kv.knows.join("；")}</p>}
                          {kv.blind_to?.length > 0 && <p className="text-amber-300">尚不知情：{kv.blind_to.join("；")}</p>}
                        </div>
                      ))}
                      {Object.keys(ledger.knowledge_gaps || {}).length === 0 && (
                        <p className="text-slate-500">运行编剧室精写后自动沉淀各角色信息差。</p>
                      )}
                    </div>
                    <div className="space-y-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-3 text-[11px]">
                      <p className="font-semibold text-slate-200">信任关系与关键证物状态</p>
                      {Object.entries(ledger.relationships || {}).map(([k, v]) => (
                        <p key={k} className="text-slate-300">
                          <span className="text-slate-400">{k}：</span>
                          {v}
                        </p>
                      ))}
                      {Object.entries(ledger.prop_states || {}).map(([k, v]) => (
                        <p key={k} className="text-slate-300">
                          <span className="text-blue-300">[证物] {k}：</span>
                          {v}
                        </p>
                      ))}
                      {ledger.paid_off_hooks.length > 0 && (
                        <div className="pt-1 text-slate-400">
                          已回收伏笔：{ledger.paid_off_hooks.map((h) => `${h.id}(${h.resolved_ep || "已收"})`).join("、")}
                        </div>
                      )}
                    </div>
                  </div>
                </>
              ) : null}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
