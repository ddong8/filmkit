import { useEffect, useState } from "react";
import { BookOpen, ChevronDown, ChevronUp, Save, Sparkles } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type ProjectContinuity } from "../../api/studio";

interface Props {
  projectId: string;
  episodeId: string | null;
  onUnauthorized: () => void;
}

function mapToLines(m: Record<string, string> | undefined): string {
  if (!m) return "";
  return Object.entries(m)
    .filter(([k, v]) => k.trim() && v.trim())
    .map(([k, v]) => `${k}: ${v}`)
    .join("\n");
}

function linesToMap(text: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const idx = line.search(/[:：]/);
    if (idx > 0) {
      const k = line.slice(0, idx).trim();
      const v = line.slice(idx + 1).trim();
      if (k && v) out[k] = v;
    }
  }
  return out;
}

export function ContinuityBiblePanel({ projectId, episodeId, onUnauthorized }: Props) {
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [extracting, setExtracting] = useState(false);
  const [statusMsg, setStatusMsg] = useState<{ text: string; ok: boolean } | null>(null);

  const [timeOfDay, setTimeOfDay] = useState("");
  const [weather, setWeather] = useState("");
  const [wardrobeText, setWardrobeText] = useState("");
  const [propsText, setPropsText] = useState("");
  const [injuriesText, setInjuriesText] = useState("");
  const [threadsText, setThreadsText] = useState("");
  const [notes, setNotes] = useState("");
  const [summaryCount, setSummaryCount] = useState(0);

  const applyData = (c: ProjectContinuity) => {
    setTimeOfDay(c.time_of_day || "");
    setWeather(c.weather || "");
    setWardrobeText(mapToLines(c.wardrobe));
    setPropsText(mapToLines(c.props));
    setInjuriesText(mapToLines(c.injuries));
    setThreadsText((c.plot_threads || []).join("\n"));
    setNotes(c.notes || "");
    const count =
      Object.keys(c.wardrobe || {}).length +
      Object.keys(c.props || {}).length +
      Object.keys(c.injuries || {}).length +
      (c.plot_threads || []).length +
      (c.time_of_day ? 1 : 0) +
      (c.weather ? 1 : 0);
    setSummaryCount(count);
  };

  useEffect(() => {
    let active = true;
    setLoading(true);
    setStatusMsg(null);
    studioApi
      .getProjectContinuity(projectId)
      .then((res) => {
        if (active) applyData(res.continuity);
      })
      .catch((err) => {
        if (err instanceof UnauthorizedError) onUnauthorized();
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [projectId, onUnauthorized]);

  const handleSave = async () => {
    setSaving(true);
    setStatusMsg(null);
    try {
      const payload: ProjectContinuity = {
        time_of_day: timeOfDay.trim(),
        weather: weather.trim(),
        wardrobe: linesToMap(wardrobeText),
        props: linesToMap(propsText),
        injuries: linesToMap(injuriesText),
        plot_threads: threadsText
          .split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean),
        notes: notes.trim(),
      };
      const res = await studioApi.updateProjectContinuity(projectId, payload);
      applyData(res.continuity);
      setStatusMsg({ text: "跨集连续性圣经已保存，下一集 AI 拆镜与生视频会自动继承", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setStatusMsg({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    } finally {
      setSaving(false);
    }
  };

  const handleExtract = async () => {
    if (!episodeId) return;
    setExtracting(true);
    setStatusMsg(null);
    try {
      const res = await studioApi.extractEpisodeContinuity(episodeId, true);
      applyData(res.continuity);
      setOpen(true);
      const modeTag = res.method === "llm+rules" ? "AI 语义 + 规则" : "离线规则";
      setStatusMsg({ text: `已通过${modeTag}从本集分镜提炼并合并到跨集连续性圣经`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setStatusMsg({ text: err instanceof Error ? err.message : "自动提炼失败", ok: false });
    } finally {
      setExtracting(false);
    }
  };

  return (
    <div className="mt-2.5 rounded-xl border border-slate-800 bg-slate-950/70">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2">
        <button
          type="button"
          onClick={() => setOpen((v) => !v)}
          className="inline-flex min-w-0 items-center gap-1.5 text-left text-xs font-medium text-slate-200 hover:text-blue-300"
        >
          <BookOpen className="h-3.5 w-3.5 shrink-0 text-amber-400" />
          <span className="truncate">跨集连续性圣经（服装 / 道具 / 伤情 / 时间天气 / 伏笔）</span>
          <span className="shrink-0 rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-300">
            {loading ? "加载中" : `${summaryCount} 项状态`}
          </span>
          {open ? (
            <ChevronUp className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5 shrink-0 text-slate-400" />
          )}
        </button>

        <button
          type="button"
          disabled={!episodeId || extracting}
          onClick={handleExtract}
          className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-amber-700/70 bg-amber-950/40 px-2.5 py-1 text-[11px] font-medium text-amber-200 hover:border-amber-500 disabled:opacity-45"
        >
          <Sparkles className="h-3 w-3 shrink-0" />
          {extracting ? "提炼中…" : "从本集自动提炼连续性"}
        </button>
      </div>

      {open && (
        <div className="space-y-2.5 border-t border-slate-800 px-3 py-3 text-xs">
          <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">当前时段（如：夜晚 / 黄昏 / 白天）</label>
              <input
                value={timeOfDay}
                onChange={(e) => setTimeOfDay(e.target.value)}
                placeholder="例如：深夜"
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">当前天气（如：暴雨 / 晴 / 雾）</label>
              <input
                value={weather}
                onChange={(e) => setWeather(e.target.value)}
                placeholder="例如：细雨"
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">角色服装（每行「角色: 穿着」）</label>
              <textarea
                rows={3}
                value={wardrobeText}
                onChange={(e) => setWardrobeText(e.target.value)}
                placeholder={"林知夏: 素雅米白色羊绒套装\n周明轩: 炭灰色修身西装"}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">随身道具（每行「角色: 物品」）</label>
              <textarea
                rows={3}
                value={propsText}
                onChange={(e) => setPropsText(e.target.value)}
                placeholder={"林知夏: 黑色加密录音笔、真伪鉴定报告"}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">伤情/物理状态（每行「角色: 状态」）</label>
              <textarea
                rows={3}
                value={injuriesText}
                onChange={(e) => setInjuriesText(e.target.value)}
                placeholder={"周明轩: 额角擦伤、袖口淋湿"}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">未完伏笔 / 悬念（每行一条）</label>
              <textarea
                rows={2}
                value={threadsText}
                onChange={(e) => setThreadsText(e.target.value)}
                placeholder="幕后买家尚未现身，下一集揭晓真正身份"
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">导演备注</label>
              <textarea
                rows={2}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
                placeholder="补充跨集光色、机位或节奏衔接要求"
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
            <div className="text-[11px]">
              {statusMsg && (
                <span className={statusMsg.ok ? "text-emerald-400" : "text-rose-400"}>
                  {statusMsg.text}
                </span>
              )}
            </div>
            <button
              type="button"
              disabled={saving}
              onClick={handleSave}
              className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? "保存中…" : "保存连续性圣经"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
