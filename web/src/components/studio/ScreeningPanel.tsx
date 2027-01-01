import { useEffect, useRef, useState, type FormEvent } from "react";
import { Clapperboard, Copy, RefreshCw } from "lucide-react";
import { studioApi, type Episode, type Screening } from "../../api/studio";

const box = "mt-1 block min-h-10 w-full min-w-0 truncate rounded-lg border border-slate-700 bg-slate-950 px-2.5 text-sm text-slate-100 outline-none focus:border-cyan-400";
const button = "inline-flex min-h-9 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 font-medium text-slate-100 hover:border-cyan-500 disabled:opacity-50";
const primary = "min-h-10 rounded-lg bg-cyan-300 px-4 py-2 font-semibold text-slate-950 hover:bg-cyan-200 disabled:opacity-50";
const rate = (count: number, n: number) => n ? (100 * count / n).toFixed(1) + "%" : "—";
const stateNames: Record<Screening["state"], string> = {
  preparing: "后台试剪中",
  draft: "仅预览",
  open: "试映中",
  closed: "已结束",
  failed: "生成失败",
};

export function ScreeningPanel({ pid }: { pid: string }) {
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [items, setItems] = useState<Screening[]>([]);
  const [eid, select] = useState("");
  const [opened, setOpened] = useState(false);
  const [preview, setPreview] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [refresh, reload] = useState(0);
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const player = useRef<HTMLVideoElement>(null);
  const [clock, setClock] = useState(0);

  useEffect(() => {
    if (!opened) return;
    let current = true;
    Promise.all([studioApi.listEpisodes(pid), studioApi.listScreenings(pid)]).then(([list, history]) => {
      if (!current) return;
      setEpisodes(list.episodes);
      setItems(history.items);
      select(prev => list.episodes.some(ep => ep.id === prev) ? prev : list.episodes[0]?.id || "");
    }).catch(() => { if (current) setNotice("读取试映数据失败，请刷新重试。"); });
    return () => { current = false; };
  }, [opened, pid, refresh]);

  const hasPreparing = opened && items.some(it => it.state === "preparing");
  useEffect(() => {
    if (!hasPreparing) return;
    const timer = window.setInterval(() => reload(n => n + 1), 2500);
    return () => window.clearInterval(timer);
  }, [hasPreparing]);

  async function run(action: () => Promise<Screening>) {
    if (busy) return;
    setBusy(true);
    setNotice("");
    try {
      const item = await action();
      setItems(prev => [item, ...prev.filter(row => row.id !== item.id)]);
      if (item.state === "draft") setPreview(item.id + "/B");
      else if (item.state === "closed") setPreview(prev => prev.startsWith(item.id + "/") ? "" : prev);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "操作失败，请刷新重试。");
    } finally {
      setBusy(false);
    }
  }

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    if (Number(end) - Number(start) < 0.6 || Number(end) - Number(start) > 12) {
      setNotice("前置片段长度应在 0.6 到 12 秒之间。");
      return;
    }
    void run(() => studioApi.prepareScreening(pid, {
      episode_id: eid, next_id: String(data.get("next") || ""), minimum: Number(data.get("minimum")),
      start: Number(start), end: Number(end),
    }));
  }

  return (
    <div className="min-w-0 rounded-xl border border-cyan-900/70 bg-slate-950/60 text-xs text-slate-300">
      <button type="button" onClick={() => setOpened(!opened)} aria-expanded={opened}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-3.5 py-3.5 text-left">
        <span className="inline-flex items-center gap-2 font-semibold text-cyan-200">
          <Clapperboard className="h-4 w-4" />双开场试映
        </span>
        <span className="text-slate-400">{opened ? "收起" : "对比同一集的两种开场 ›"}</span>
      </button>
      {opened && <div className="min-w-0 space-y-4 px-3.5 pb-4">
        <p className="leading-5 text-slate-400">A 版保留原剪，B 版把指定片段移至片头。两版使用同一片源，时长不变。生成后先内部预览，原片和公开播放量不受影响。</p>
        <form className="grid min-w-0 gap-4 md:grid-cols-[minmax(140px,220px)_minmax(0,1fr)]" onSubmit={prepare}>
          {eid && <video className="mx-auto h-56 w-full max-w-sm rounded-lg bg-black object-contain md:h-full md:max-h-72"
            src={"/api/public/episodes/" + encodeURIComponent(eid) + "/play?quality=hd"}
            ref={player} controls playsInline preload="metadata" onTimeUpdate={e => setClock(e.currentTarget.currentTime)} />}
          <fieldset disabled={busy} className="grid min-w-0 grid-cols-2 gap-3">
            <label className="col-span-2 min-w-0">试映剧集
              <select value={eid} required className={box} onChange={e => {select(e.target.value); setClock(0); setStart(""); setEnd("");}}>
                {episodes.map(ep => <option key={ep.id} value={ep.id}>{ep.title}</option>)}
              </select>
            </label>
            <label className="min-w-0">片段起点（秒）
              <input type="number" min="0.01" max="30" step="0.01" required className={box} value={start} onChange={e => setStart(e.target.value)} />
            </label>
            <label className="min-w-0">片段终点（秒）
              <input type="number" min="0.61" max="40" step="0.01" required className={box} value={end} onChange={e => setEnd(e.target.value)} />
            </label>
            <div className="col-span-2 flex flex-wrap items-center gap-3 text-cyan-300">
              <span className="tabular-nums text-slate-400">当前 {clock.toFixed(2)} 秒</span>
              <button type="button" onClick={() => setStart((player.current?.currentTime || 0).toFixed(2))}>设为起点</button>
              <button type="button" onClick={() => setEnd((player.current?.currentTime || 0).toFixed(2))}>设为终点</button>
            </div>
            <label className="min-w-0">每版最低样本
              <input name="minimum" required className={box} type="number" min={30} max={50000} defaultValue={100} />
            </label>
            <label className="min-w-0">续集（选填）
              <select key={eid} name="next" className={box}>
                <option value="">仅比较完播</option>
                {episodes.filter(ep => ep.id !== eid).map(ep => <option key={ep.id} value={ep.id}>{ep.title}</option>)}
              </select>
            </label>
            <button className={primary + " col-span-2"} disabled={!eid || busy}>{busy ? "处理中…" : "生成两版预览"}</button>
          </fieldset>
        </form>
        {notice && <p role="status" className="break-words text-amber-300">{notice}</p>}
        <div className="flex items-center justify-between border-t border-slate-800 pt-3">
          <h4 className="font-semibold text-slate-200">本剧试映记录</h4>
          <button type="button" disabled={busy} className={button} onClick={() => reload(n => n + 1)}><RefreshCw size={13} />刷新结果</button>
        </div>
        {!items.length && <p className="text-slate-400">暂无记录。确定人物冲突出现的时刻后，选取 0.6 至 12 秒的完整动作或对白。</p>}
        {items.map(item => {
          const link = location.origin + "/?screening=" + item.id;
          return <article key={item.id} className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <strong className="min-w-0 break-words text-slate-100">{episodes.find(ep => ep.id === item.episode_id)?.title || "原集已移除"}</strong>
              <span className="text-cyan-200">{stateNames[item.state]} · 前置 {item.start}–{item.end} 秒</span>
            </div>
            <div className="grid grid-cols-2 gap-2">
              {item.arms.map(a => {
                const key = item.id + "/" + a.arm;
                return <div key={key} className="min-w-0 rounded-lg bg-slate-950/75 p-2.5">
                  {item.state === "closed" || item.state === "preparing" || item.state === "failed"
                    ? <p className="py-1 font-medium text-slate-300">{a.arm === "A" ? "A · 原剪" : "B · 前置"}</p>
                    : <button className={button + " w-full"} aria-pressed={preview === key} onClick={() => setPreview(preview === key ? "" : key)}>
                        {a.arm === "A" ? "A · 原剪" : "B · 前置"}{preview === key ? " 收起" : " 预览"}
                      </button>}
                  <p className="mt-2 text-sm font-semibold tabular-nums text-white">{a.n} / {item.minimum} 人</p>
                  <div className="mb-2 mt-1 h-1 overflow-hidden rounded bg-slate-800">
                    <div className="h-full bg-cyan-400" style={{width: Math.min(100, 100 * a.n / item.minimum) + "%"}} />
                  </div>
                  {[
                    ["3 秒", rate(a.hook, a.n)],
                    ["30 秒", item.duration < 30 ? "—" : rate(a.stay, a.n)],
                    ["均看", a.n ? (a.avg_watch_sec ?? 0).toFixed(1) + " 秒" : "—"],
                    ["完播", rate(a.finishes, a.n)],
                    ["主动续看", item.next_id ? rate(a.follows, a.n) : "—"],
                  ].map(([name, value]) =>
                    <div key={name} className="flex flex-wrap justify-between gap-1 py-0.5 tabular-nums"><span className="text-slate-400">{name}</span>{value}</div>)}
                </div>;
              })}
            </div>
            {(item.state === "draft" || item.state === "open") && preview.startsWith(item.id + "/") && <video key={preview} controls playsInline preload="metadata" className="max-h-96 w-full rounded-lg bg-black"
              src={"/api/studio/screenings/" + item.id + "/preview/" + preview.split("/")[1]} />}
            {item.state !== "draft" && <p className="leading-5 text-slate-300">{item.note}</p>}
            {item.state === "draft" && <button className={primary} disabled={busy} onClick={() => run(() => studioApi.toggleScreening(item.id, "open"))}>开启试映</button>}
            {item.state === "open" && <div className="flex flex-wrap gap-2">
              <input className={box + " !mt-0 flex-1 basis-44"} value={link} aria-label="试映链接" readOnly onFocus={e => e.target.select()} />
              <button type="button" className={button} onClick={async () => {
                try { await navigator.clipboard.writeText(link); setNotice("试映链接已复制"); }
                catch { setNotice("请点选链接后复制。"); }
              }}><Copy size={13}/>复制链接</button>
              <button className={button} disabled={busy} onClick={() => {
                if (confirm("确定结束本轮试映？链接将失效，现有统计会保留。")) void run(() => studioApi.toggleScreening(item.id, "closed"));
              }}>结束试映</button>
            </div>}
          </article>;
        })}
        <p className="leading-5 text-slate-400">仅使用放映厅已有的可播剧集。链接按匿名访客固定分组，内部预览不计数。各项以本版开播访客为分母。续看须在完播后 24 小时内主动点开指定续集并观看至少 3 秒。达到最低样本后，依据两组完播率的 95% 区间评估差异。</p>
      </div>}
    </div>
  );
}
