import { useCallback, useEffect, useRef, useState } from "react";
import { getAnonVisitorId } from "../../api/public";
import { createPlayedTracker } from "../../api/played";

type ScreeningSource = { url: string; next_id: string; duration: number };

function stableTrialVisitorId(): string {
  const existing = getAnonVisitorId();
  if (existing && existing.length >= 8) return existing;
  try {
    const cached = sessionStorage.getItem("fk_trial_vid");
    if (cached && cached.length >= 8) return cached;
    const fresh = typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? "trial_" + crypto.randomUUID().replace(/-/g, "").slice(0, 16)
      : "trial_" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
    sessionStorage.setItem("fk_trial_vid", fresh);
    return fresh;
  } catch {
    return "trial_" + Date.now().toString(36) + Math.random().toString(36).slice(2, 10);
  }
}

export default function ScreeningPlayer({ sid }: { sid: string }) {
  const [src, setSrc] = useState<ScreeningSource>();
  const [error, setError] = useState("");
  const [finished, setFinished] = useState(false);
  const [next, setNext] = useState(false);
  const [visitor] = useState(stableTrialVisitorId);
  const base = "/api/public/screenings/" + sid;
  const sent = useRef(new Set<string>());
  const queue = useRef(Promise.resolve());
  const trackerRef = useRef(createPlayedTracker());
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const lastWatchSec = useRef(0);
  const prefetchedNext = useRef(false);

  useEffect(() => {
    trackerRef.current = createPlayedTracker();
  }, [next]);

  useEffect(() => {
    let mounted = true;
    fetch(base + "/join", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ visitor_id: visitor }),
    }).then(async r => {
      if (!r.ok) throw new Error();
      const source = await r.json();
      if (mounted) setSrc(source);
    }).catch(() => { if (mounted) setError("试映暂不可用，可能已结束或片源已更新。"); });
    return () => { mounted = false; };
  }, [base, visitor]);

  const record = useCallback((event: string, seconds: number, key = event) => {
    if (sent.current.has(key)) return;
    sent.current.add(key);
    if (event === "watch" || event === "finish") {
      lastWatchSec.current = Math.max(lastWatchSec.current, seconds);
    }
    queue.current = queue.current.then(async () => {
      const response = await fetch(base + "/progress", {
        method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ visitor_id: visitor, event, seconds }),
      });
      if (!response.ok) throw new Error();
    }).catch(() => { sent.current.delete(key); });
  }, [base, visitor]);

  const flushExactWatch = useCallback(() => {
    if (next || !sent.current.has("start") || !videoRef.current) return;
    const watched = trackerRef.current(videoRef.current);
    if (watched >= 0.5 && watched > lastWatchSec.current + 0.5) {
      lastWatchSec.current = watched;
      queue.current = queue.current.then(async () => {
        await fetch(base + "/progress", {
          method: "POST", keepalive: true, headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ visitor_id: visitor, event: "watch", seconds: watched }),
        });
      }).catch(() => {});
    }
  }, [base, next, visitor]);

  useEffect(() => {
    const onHide = () => {
      if (document.visibilityState === "hidden") flushExactWatch();
    };
    const onPageHide = () => flushExactWatch();
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("pagehide", onPageHide);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("pagehide", onPageHide);
    };
  }, [flushExactWatch]);

  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-4 bg-slate-950 p-4 text-slate-100">
      <h1 className="text-sm font-medium tracking-[0.2em]">原帧影视 · 试映厅</h1>
      {error && <p role="alert" className="text-sm text-amber-200">{error}</p>}
      {src && <video ref={videoRef} key={String(next)} className="max-h-[72dvh] w-full max-w-3xl rounded-xl bg-black object-contain"
        src={next ? "/api/public/episodes/" + encodeURIComponent(src.next_id) + "/play" : src.url}
        controls playsInline autoPlay={next} preload="metadata"
        onPlaying={() => { if (!next) record("start", 0); }}
        onPause={() => flushExactWatch()}
        onTimeUpdate={({ currentTarget: video }) => {
          const watched = trackerRef.current(video);
          if (next) {
            if (watched >= 3) record("next", watched);
          } else if (watched > 0) {
            record("start", 0);
            for (const mark of [3, 10, 20, 30] as const) {
              if (watched >= mark) record("watch", watched, String(mark));
            }
            if (src.next_id && !prefetchedNext.current && src.duration > 0 && watched >= src.duration * 0.65) {
              prefetchedNext.current = true;
              fetch("/api/public/episodes/" + encodeURIComponent(src.next_id) + "/play", { method: "HEAD" }).catch(() => {});
            }
          }
        }}
        onEnded={({ currentTarget: video }) => {
          if (next) return;
          const watched = trackerRef.current(video);
          // 按分配版本自身实测时长与下发时长的较小值判定，避免切剪转码细微误差导致播完不计完播。
          const targetDuration = Number.isFinite(video.duration) && video.duration > 0
            ? Math.min(src.duration, video.duration)
            : src.duration;
          const completed = watched >= targetDuration - 0.25;
          if (completed) record("finish", watched);
          else record("watch", watched, "partial-end");
          setFinished(completed);
        }}
        onError={() => setError("视频加载失败，请刷新或联系试映发起人。")} />}
      {finished && !next && src?.next_id && <button type="button" className="rounded-lg bg-cyan-300 px-6 py-3 text-sm font-semibold text-slate-950" onClick={() => setNext(true)}>看下一集</button>}
      <p className="text-center text-xs leading-5 text-slate-400">本片含 AI 生成内容 · 试映将匿名统计观看时长与续看选择</p>
    </main>
  );
}
