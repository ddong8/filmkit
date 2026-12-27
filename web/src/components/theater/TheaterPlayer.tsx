import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  Check,
  Clapperboard,
  Maximize2,
  Minimize2,
  Pause,
  Play,
  Share2,
  SkipBack,
  SkipForward,
  Volume2,
  VolumeX,
} from "lucide-react";
import { AdaptiveVideo } from "../studio/AdaptiveVideo";
import {
  formatDuration,
  formatViewCount,
  reportEpisodeProgress,
  reportEpisodeView,
  type PublicDrama,
  type PublicEpisode,
} from "../../api/public";
import {
  getDramaProgress,
  saveWatchProgress,
  type WatchProgressEntry,
} from "./watchHistory";

interface TheaterPlayerProps {
  drama: PublicDrama;
  initialEpisodeId?: string;
  allDramas: PublicDrama[];
  history: WatchProgressEntry[];
  onProgressUpdated: (next: WatchProgressEntry[]) => void;
  onBackHome: () => void;
  onSwitchDrama: (drama: PublicDrama, episodeId?: string) => void;
  onEpisodeUrlChange: (episodeId: string) => void;
  onOpenStudio: () => void;
}

const SPEED_OPTIONS = [0.75, 1, 1.25, 1.5, 2] as const;

export function TheaterPlayer({
  drama,
  initialEpisodeId,
  allDramas,
  history,
  onProgressUpdated,
  onBackHome,
  onSwitchDrama,
  onEpisodeUrlChange,
  onOpenStudio,
}: TheaterPlayerProps) {
  const resolveInitialIndex = useCallback(() => {
    if (initialEpisodeId) {
      const idx = drama.episodes.findIndex((e) => e.id === initialEpisodeId);
      if (idx >= 0) return idx;
    }
    const saved = getDramaProgress(history, drama.id);
    if (saved) {
      const idx = drama.episodes.findIndex((e) => e.id === saved.episodeId);
      if (idx >= 0) return idx;
    }
    return 0;
  }, [drama.episodes, drama.id, history, initialEpisodeId]);

  const [epIndex, setEpIndex] = useState<number>(resolveInitialIndex);
  const [quality, setQuality] = useState<"auto" | "hd">("auto");
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speed, setSpeed] = useState<number>(1);
  const [autoNext, setAutoNext] = useState(true);
  const [currentTime, setCurrentTime] = useState(0);
  const [duration, setDuration] = useState<number>(
    () => drama.episodes[resolveInitialIndex()]?.duration_sec || 0
  );
  const [buffering, setBuffering] = useState(false);
  const [copied, setCopied] = useState(false);
  const [nextCountdown, setNextCountdown] = useState<number | null>(null);
  const [isFullscreen, setIsFullscreen] = useState(false);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const lastSavedRef = useRef<number>(0);
  const pendingSeekRef = useRef<{ time: number; resumePlay: boolean } | null>(null);
  const viewedEpisodeRef = useRef<string>("");
  const prefetchedNextRef = useRef<string>("");
  const touchStartRef = useRef<{ x: number; y: number; t: number } | null>(null);
  const reportedMilestonesRef = useRef<Set<number>>(new Set());
  const latestProgressRef = useRef<{ eid: string; cur: number; dur: number }>({ eid: "", cur: 0, dur: 0 });

  useEffect(() => {
    const idx = resolveInitialIndex();
    setEpIndex(idx);
    setDuration(drama.episodes[idx]?.duration_sec || 0);
    setCurrentTime(0);
    setNextCountdown(null);
  }, [drama.id, initialEpisodeId]); // eslint-disable-line react-hooks/exhaustive-deps

  const episode: PublicEpisode | undefined = drama.episodes[epIndex] ?? drama.episodes[0];
  const hasPrev = epIndex > 0;
  const hasNext = epIndex < drama.episodes.length - 1;
  const nextEpisode = hasNext ? drama.episodes[epIndex + 1] : null;
  const canAutoNext = Boolean(hasNext && nextEpisode && !nextEpisode.is_compilation);
  const regularEpisodeCount = useMemo(
    () => drama.episodes.filter((e) => !e.is_compilation).length || drama.episode_count || drama.episodes.length,
    [drama.episode_count, drama.episodes]
  );
  const hasCompilation = useMemo(() => drama.episodes.some((e) => e.is_compilation), [drama.episodes]);
  const isLandscape = (episode?.aspect || drama.aspect) === "landscape";

  const videoSrc = episode
    ? quality === "hd"
      ? episode.hd_url
      : episode.play_url
    : "";

  const persistProgress = useCallback(
    (cur: number, dur: number, force = false) => {
      if (!episode || dur <= 1) return;
      const now = Date.now();
      if (!force && now - lastSavedRef.current < 2800) return;
      lastSavedRef.current = now;
      const updated = saveWatchProgress({
        dramaId: drama.id,
        dramaSlug: drama.slug,
        dramaName: drama.name,
        episodeId: episode.id,
        episodeNum: episode.episode_num,
        isCompilation: Boolean(episode.is_compilation),
        episodeTitle: episode.title,
        posterUrl: episode.poster_url,
        currentTime: Math.min(cur, dur),
        duration: dur,
        updatedAt: now,
      });
      onProgressUpdated(updated);
    },
    [drama.id, drama.name, drama.slug, episode, onProgressUpdated]
  );

  const goToEpisode = useCallback(
    (idx: number) => {
      if (idx < 0 || idx >= drama.episodes.length) return;
      if (episode && idx === epIndex + 1) {
        const curT = videoRef.current?.currentTime ?? latestProgressRef.current.cur;
        const durT = videoRef.current?.duration || duration || latestProgressRef.current.dur;
        reportEpisodeProgress(
          episode.id,
          { watched_sec: curT, duration_sec: durT, continued_next: true },
          true
        );
      }
      setNextCountdown(null);
      setEpIndex(idx);
      setCurrentTime(0);
      setDuration(drama.episodes[idx].duration_sec || 0);
      onEpisodeUrlChange(drama.episodes[idx].id);
    },
    [drama.episodes, duration, epIndex, episode, onEpisodeUrlChange]
  );

  // 切换剧集时重置单集里程碑上报标记，并在离开当前集时用 sendBeacon 补报一次最终进度
  useEffect(() => {
    reportedMilestonesRef.current = new Set();
    const activeEid = episode?.id || "";
    latestProgressRef.current = { eid: activeEid, cur: 0, dur: episode?.duration_sec || 0 };
    return () => {
      const snap = latestProgressRef.current;
      if (snap.eid && snap.cur >= 2 && snap.dur > 1) {
        reportEpisodeProgress(
          snap.eid,
          { watched_sec: snap.cur, duration_sec: snap.dur },
          true
        );
      }
    };
  }, [episode?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const onFsChange = () => setIsFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onFsChange);
    return () => document.removeEventListener("fullscreenchange", onFsChange);
  }, []);

  // 切集或切换画质时自动尝试平滑起播并恢复上次进度（切画质精准恢复当前秒数）
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !episode) return;
    v.playbackRate = speed;
    v.muted = muted;
    const pending = pendingSeekRef.current;
    pendingSeekRef.current = null;
    const saved = getDramaProgress(history, drama.id);
    const resumeAt = pending
      ? pending.time
      : saved && saved.episodeId === episode.id && saved.currentTime > 3 && saved.currentTime < (saved.duration || 9999) - 3
      ? saved.currentTime
      : 0;
    const shouldPlay = pending ? pending.resumePlay : true;
    const onLoadedMeta = () => {
      setDuration(v.duration || episode.duration_sec || 0);
      if (resumeAt > 0 && Math.abs(v.currentTime - resumeAt) > 0.5) {
        try {
          v.currentTime = resumeAt;
        } catch {
          // ignore
        }
      }
      if (shouldPlay) {
        v.play().catch(() => {
          setPlaying(false);
        });
      }
    };
    v.addEventListener("loadedmetadata", onLoadedMeta, { once: true });
    return () => v.removeEventListener("loadedmetadata", onLoadedMeta);
  }, [episode?.id, quality]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = speed;
    }
  }, [speed]);

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.muted = muted;
    }
  }, [muted]);

  // 自动连播倒计时
  useEffect(() => {
    if (nextCountdown === null) return;
    if (nextCountdown <= 0) {
      if (hasNext) goToEpisode(epIndex + 1);
      setNextCountdown(null);
      return;
    }
    const timer = window.setTimeout(() => {
      setNextCountdown((c) => (c !== null ? c - 1 : null));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [nextCountdown, hasNext, epIndex, goToEpisode]);

  const togglePlay = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    setNextCountdown(null);
    if (v.paused || v.ended) {
      v.play().catch(() => {});
    } else {
      v.pause();
    }
  }, []);

  const toggleFullscreen = useCallback(() => {
    const v = videoRef.current as (HTMLVideoElement & { webkitEnterFullscreen?: () => void }) | null;
    const target = stageRef.current ?? v;
    if (!target) return;
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    } else if (target.requestFullscreen) {
      target.requestFullscreen().catch(() => {
        if (v && typeof v.webkitEnterFullscreen === "function") {
          try {
            v.webkitEnterFullscreen();
          } catch {
            // ignore
          }
        }
      });
    } else if (v && typeof v.webkitEnterFullscreen === "function") {
      try {
        v.webkitEnterFullscreen();
      } catch {
        // ignore
      }
    }
  }, []);

  // 桌面快捷键：Space 播放暂停、左右快进快退 5s、M 静音、F 全屏、Esc 返回
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      const v = videoRef.current;
      if (e.code === "Space") {
        e.preventDefault();
        togglePlay();
      } else if (e.key === "ArrowRight" && v) {
        e.preventDefault();
        v.currentTime = Math.min(v.duration || 0, v.currentTime + 5);
      } else if (e.key === "ArrowLeft" && v) {
        e.preventDefault();
        v.currentTime = Math.max(0, v.currentTime - 5);
      } else if (e.key.toLowerCase() === "m") {
        setMuted((m) => !m);
      } else if (e.key.toLowerCase() === "f") {
        toggleFullscreen();
      } else if (e.key.toLowerCase() === "n" && hasNext) {
        goToEpisode(epIndex + 1);
      } else if (e.key.toLowerCase() === "p" && hasPrev) {
        goToEpisode(epIndex - 1);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [togglePlay, toggleFullscreen, hasNext, hasPrev, epIndex, goToEpisode]);

  async function handleCopyShareLink() {
    if (!episode) return;
    const shareUrl = `${window.location.origin}/watch/${episode.id}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // 忽略剪贴板权限受限
    }
  }

  const recommendations = useMemo(
    () => allDramas.filter((d) => d.id !== drama.id).slice(0, 6),
    [allDramas, drama.id]
  );

  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;

  if (!episode) {
    return null;
  }

  return (
    <div className="min-h-[100dvh] w-full overflow-x-clip bg-[#08080B] pb-[env(safe-area-inset-bottom)] text-[#F6F4EF]">
      {/* 影院播放页顶栏 */}
      <header className="sticky top-0 z-30 border-b border-[#1E1E28] bg-[#0A0A0E]/95 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1600px] items-center justify-between gap-3 px-3 sm:px-5 lg:px-8">
          <div className="flex min-w-0 items-center gap-2.5 sm:gap-3.5">
            <button
              type="button"
              onClick={onBackHome}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md px-2 text-[14px] font-medium text-[#C9C8D0] transition-colors duration-150 hover:bg-[#171720] hover:text-[#F6F4EF]"
            >
              <ArrowLeft className="h-4 w-4" />
              <span className="hidden sm:inline">返回放映主页</span>
            </button>

            <span className="hidden h-4 w-px bg-[#262632] sm:block" />

            <div className="min-w-0">
              <div className="truncate text-[15px] font-semibold text-[#F6F4EF]">
                {drama.name}
                <span className="ml-2 text-[13px] font-normal text-[#9494A4]">
                  {episode.title}
                </span>
              </div>
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-1.5 sm:gap-2">
            {/* 流畅 / 极清画质分段切换（手机端同步开放紧凑切换，零溢出） */}
            <div
              role="group"
              aria-label="播放画质"
              className="inline-flex items-center rounded-md border border-[#262632] bg-[#121218] p-0.5 text-[11px] sm:text-[12px]"
            >
              <button
                type="button"
                onClick={() => {
                  if (quality !== "auto") {
                    const v = videoRef.current;
                    pendingSeekRef.current = { time: v?.currentTime || currentTime, resumePlay: Boolean(v && !v.paused) };
                    setQuality("auto");
                  }
                }}
                className={`rounded px-2 py-1 font-medium transition-colors duration-150 sm:px-2.5 ${
                  quality === "auto"
                    ? "bg-[#262634] text-[#F6F4EF]"
                    : "text-[#8C8C9C] hover:text-[#F6F4EF]"
                }`}
              >
                流畅
              </button>
              <button
                type="button"
                onClick={() => {
                  if (quality !== "hd") {
                    const v = videoRef.current;
                    pendingSeekRef.current = { time: v?.currentTime || currentTime, resumePlay: Boolean(v && !v.paused) };
                    setQuality("hd");
                  }
                }}
                className={`rounded px-2 py-1 font-medium transition-colors duration-150 sm:px-2.5 ${
                  quality === "hd"
                    ? "bg-[#262634] text-[#F6F4EF]"
                    : "text-[#8C8C9C] hover:text-[#F6F4EF]"
                }`}
              >
                <span className="sm:hidden">极清</span>
                <span className="hidden sm:inline">极清母带</span>
              </button>
            </div>

            <button
              type="button"
              onClick={handleCopyShareLink}
              className="inline-flex h-9 items-center gap-1.5 rounded-md border border-[#262632] bg-[#13131A] px-3 text-[13px] text-[#D8D6D0] transition-colors duration-150 hover:border-[#464658] hover:text-[#F6F4EF]"
            >
              {copied ? (
                <>
                  <Check className="h-3.5 w-3.5 text-[#D8A85A]" />
                  <span>已复制</span>
                </>
              ) : (
                <>
                  <Share2 className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">分享</span>
                </>
              )}
            </button>

            <a
              href="/studio"
              onClick={(e) => {
                e.preventDefault();
                onOpenStudio();
              }}
              className="hidden h-9 items-center gap-1.5 rounded-md border border-[#262632] bg-[#13131A] px-3 text-[13px] text-[#B8B8C4] transition-colors duration-150 hover:border-[#464658] hover:text-[#F6F4EF] md:inline-flex"
            >
              <Clapperboard className="h-3.5 w-3.5 text-[#E12D39]" />
              <span>制作中心</span>
            </a>
          </div>
        </div>
      </header>

      {/* 影院主体：左侧放映大厅 + 右侧选集剧单抽屉 */}
      <div className="mx-auto flex max-w-[1600px] flex-col lg:flex-row">
        {/* 主放映舞台 */}
        <div ref={stageRef} className="flex min-w-0 flex-1 flex-col bg-[#050507]">
          <div
            className={`relative flex flex-1 items-center justify-center ${
              isFullscreen ? "h-full w-full p-0" : "px-0 py-0 sm:px-4 sm:py-4 lg:min-h-[calc(100dvh-10.5rem)] lg:py-5"
            }`}
          >
            <div
              onTouchStart={(e) => {
                if (e.touches.length !== 1) return;
                const t = e.touches[0];
                touchStartRef.current = { x: t.clientX, y: t.clientY, t: Date.now() };
              }}
              onTouchEnd={(e) => {
                const st = touchStartRef.current;
                touchStartRef.current = null;
                if (!st || e.changedTouches.length !== 1) return;
                const dt = Date.now() - st.t;
                if (dt > 650) return;
                const endT = e.changedTouches[0];
                const dx = endT.clientX - st.x;
                const dy = endT.clientY - st.y;
                // 抖音/红果式竖滑手势：纵向滑动 >= 64px 且明显大于横向位移时切换上/下一集
                if (Math.abs(dy) >= 64 && Math.abs(dy) > Math.abs(dx) * 1.4) {
                  if (dy < 0 && hasNext) {
                    goToEpisode(epIndex + 1);
                  } else if (dy > 0 && hasPrev) {
                    goToEpisode(epIndex - 1);
                  }
                }
              }}
              className={`relative flex items-center justify-center overflow-hidden bg-black ${
                isFullscreen
                  ? "h-full w-full"
                  : isLandscape
                  ? "w-full max-w-5xl sm:rounded-md"
                  : "w-full max-w-[430px] sm:rounded-md lg:h-[calc(100dvh-12.5rem)] lg:w-auto"
              }`}
            >
              <AdaptiveVideo
                ref={videoRef}
                key={`${episode.id}-${quality}`}
                hlsUrl={quality === "auto" ? episode.hls_url : undefined}
                fallbackSrc={videoSrc}
                poster={episode.hero_poster_url}
                preload="metadata"
                playsInline
                onClick={togglePlay}
                onPlay={() => {
                  setPlaying(true);
                  setBuffering(false);
                  setNextCountdown(null);
                  if (episode && viewedEpisodeRef.current !== episode.id) {
                    viewedEpisodeRef.current = episode.id;
                    reportEpisodeView(episode.id);
                  }
                }}
                onPause={() => {
                  setPlaying(false);
                  if (videoRef.current) {
                    const curT = videoRef.current.currentTime;
                    const durT = videoRef.current.duration || duration;
                    persistProgress(curT, durT, true);
                    if (episode && curT >= 2 && durT > 1) {
                      reportEpisodeProgress(episode.id, { watched_sec: curT, duration_sec: durT });
                    }
                  }
                }}
                onWaiting={() => setBuffering(true)}
                onCanPlay={() => setBuffering(false)}
                onTimeUpdate={(e) => {
                  const v = e.currentTarget;
                  setCurrentTime(v.currentTime);
                  const d = v.duration || episode.duration_sec || 0;
                  if (d > 0) {
                    setDuration(d);
                    persistProgress(v.currentTime, d, false);
                    latestProgressRef.current = { eid: episode.id, cur: v.currentTime, dur: d };
                    const pct = (v.currentTime / d) * 100;
                    // 播到 65% 时静默预取下一集 HLS 清单 + 首片与封面图，实现连播 0ms 瞬切秒播
                    if (
                      pct >= 65 &&
                      nextEpisode &&
                      prefetchedNextRef.current !== nextEpisode.id
                    ) {
                      prefetchedNextRef.current = nextEpisode.id;
                      try {
                        if (nextEpisode.poster_url) {
                          const img = new Image();
                          img.src = nextEpisode.poster_url;
                        }
                        if (nextEpisode.hls_url) {
                          const masterUrl = nextEpisode.hls_url;
                          fetch(masterUrl, { credentials: "same-origin" })
                            .then((r) => (r.ok ? r.text() : ""))
                            .then((m3u) => {
                              const variantLine = m3u
                                .split(/\r?\n/)
                                .map((l) => l.trim())
                                .find((l) => l && !l.startsWith("#") && l.endsWith(".m3u8"));
                              if (!variantLine) return;
                              const variantUrl = new URL(variantLine, new URL(masterUrl, window.location.origin)).toString();
                              return fetch(variantUrl, { credentials: "same-origin" })
                                .then((r) => (r.ok ? r.text() : ""))
                                .then((pl) => {
                                  const segLine = pl
                                    .split(/\r?\n/)
                                    .map((l) => l.trim())
                                    .find((l) => l && !l.startsWith("#"));
                                  if (!segLine) return;
                                  const segUrl = new URL(segLine, variantUrl).toString();
                                  fetch(segUrl, { credentials: "same-origin" }).catch(() => {});
                                });
                            })
                            .catch(() => {});
                        }
                      } catch {
                        // 预加载失败静默忽略，不影响当前播放
                      }
                    }
                    // 3 秒黄金钩子留存与 30 秒剧情留存心跳（用于观众留存漏斗分析）
                    for (const [secKey, secMark] of [
                      [3003, 3],
                      [3030, 30],
                    ] as const) {
                      if (v.currentTime >= secMark && !reportedMilestonesRef.current.has(secKey)) {
                        reportedMilestonesRef.current.add(secKey);
                        reportEpisodeProgress(episode.id, {
                          watched_sec: v.currentTime,
                          duration_sec: d,
                          pct: Math.min(100, pct),
                        });
                      }
                    }
                    for (const mark of [25, 50, 75, 95]) {
                      if (pct >= mark && !reportedMilestonesRef.current.has(mark)) {
                        reportedMilestonesRef.current.add(mark);
                        reportEpisodeProgress(episode.id, {
                          watched_sec: v.currentTime,
                          duration_sec: d,
                          pct: Math.min(100, pct),
                        });
                      }
                    }
                  }
                }}
                onEnded={() => {
                  setPlaying(false);
                  persistProgress(duration, duration, true);
                  if (episode && duration > 0) {
                    reportedMilestonesRef.current.add(100);
                    reportEpisodeProgress(episode.id, {
                      watched_sec: duration,
                      duration_sec: duration,
                      pct: 100,
                    });
                  }
                  if (autoNext && canAutoNext) {
                    setNextCountdown(3);
                  }
                }}
                className={
                  isFullscreen
                    ? "h-full max-h-screen w-full cursor-pointer object-contain"
                    : isLandscape
                    ? "max-h-[76dvh] w-full cursor-pointer object-contain"
                    : "max-h-[72dvh] w-full cursor-pointer object-contain lg:h-full lg:max-h-[calc(100dvh-12.5rem)] lg:w-auto"
                }
              />

              {/* 暂停中心播放按钮 */}
              {!playing && !buffering && nextCountdown === null && (
                <button
                  type="button"
                  onClick={togglePlay}
                  aria-label="播放视频"
                  className="absolute inset-0 flex items-center justify-center bg-black/20 transition-colors duration-150 hover:bg-black/30"
                >
                  <span className="flex h-16 w-16 items-center justify-center rounded-full bg-[#0A0A0D]/80 text-[#F6F4EF]">
                    <Play className="ml-1 h-7 w-7 fill-current" />
                  </span>
                </button>
              )}

              {/* 缓冲指示 */}
              {buffering && (
                <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-black/25">
                  <div className="h-9 w-9 animate-spin rounded-full border-2 border-[#F6F4EF]/25 border-t-[#E12D39]" />
                </div>
              )}

              {/* 自动连播下一集提示条 */}
              {nextCountdown !== null && nextEpisode && (
                <div className="absolute inset-x-4 bottom-6 rounded-md border border-[#2C2C3A] bg-[#0E0E14]/95 p-4 backdrop-blur-md">
                  <div className="text-[13px] text-[#A8A8B6] tabular-nums">
                    {nextCountdown} 秒后自动连播下一集
                  </div>
                  <div className="mt-1 truncate text-[15px] font-medium text-[#F6F4EF]">
                    {nextEpisode.title}
                  </div>
                  <div className="mt-3 flex items-center gap-2.5">
                    <button
                      type="button"
                      onClick={() => goToEpisode(epIndex + 1)}
                      className="rounded-md bg-[#E12D39] px-4 py-1.5 text-[13px] font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
                    >
                      立即播放
                    </button>
                    <button
                      type="button"
                      onClick={() => setNextCountdown(null)}
                      className="rounded-md border border-[#2E2E3C] px-3.5 py-1.5 text-[13px] text-[#B8B8C4] transition-colors duration-150 hover:text-[#F6F4EF]"
                    >
                      留在本集
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* 独立控台（绝不遮挡画面下方烧录字幕） */}
          <div className="border-t border-[#1E1E28] bg-[#101016] px-4 py-3 sm:px-6">
            {/* 可拖动时间轴 */}
            <div className="flex items-center gap-3">
              <span className="w-11 shrink-0 text-[12px] text-[#9A9AA8] tabular-nums">
                {formatDuration(currentTime)}
              </span>
              <input
                type="range"
                min={0}
                max={Math.max(1, duration)}
                step={0.1}
                value={Math.min(currentTime, Math.max(1, duration))}
                aria-label="播放进度"
                onChange={(e) => {
                  const val = Number(e.target.value);
                  setCurrentTime(val);
                  if (videoRef.current) {
                    videoRef.current.currentTime = val;
                  }
                }}
                className="h-1.5 flex-1 cursor-pointer appearance-none rounded-full bg-[#262632] accent-[#E12D39]"
                style={{
                  backgroundColor: "#262632",
                }}
              />
              <span className="w-11 shrink-0 text-right text-[12px] text-[#7F7F8E] tabular-nums">
                {formatDuration(duration)}
              </span>
            </div>

            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-1.5 sm:gap-2">
                <button
                  type="button"
                  onClick={togglePlay}
                  aria-label={playing ? "暂停" : "播放"}
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md bg-[#E12D39] text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
                >
                  {playing ? <Pause className="h-4 w-4 fill-current" /> : <Play className="ml-0.5 h-4 w-4 fill-current" />}
                </button>

                <button
                  type="button"
                  disabled={!hasPrev}
                  onClick={() => goToEpisode(epIndex - 1)}
                  aria-label="上一集"
                  className="inline-flex h-10 items-center gap-1 rounded-md border border-[#252531] bg-[#16161F] px-3 text-[13px] text-[#D8D6D0] transition-colors duration-150 hover:border-[#424254] disabled:opacity-35"
                >
                  <SkipBack className="h-3.5 w-3.5" />
                  <span className="hidden sm:inline">上一集</span>
                </button>

                <button
                  type="button"
                  disabled={!hasNext}
                  onClick={() => goToEpisode(epIndex + 1)}
                  aria-label="下一集"
                  className="inline-flex h-10 items-center gap-1 rounded-md border border-[#252531] bg-[#16161F] px-3 text-[13px] text-[#D8D6D0] transition-colors duration-150 hover:border-[#424254] disabled:opacity-35"
                >
                  <span className="hidden sm:inline">下一集</span>
                  <SkipForward className="h-3.5 w-3.5" />
                </button>

                <button
                  type="button"
                  onClick={() => setMuted((m) => !m)}
                  aria-label={muted ? "取消静音" : "静音"}
                  className="inline-flex h-10 w-10 items-center justify-center rounded-md border border-[#252531] bg-[#16161F] text-[#D8D6D0] transition-colors duration-150 hover:border-[#424254]"
                >
                  {muted ? <VolumeX className="h-4 w-4" /> : <Volume2 className="h-4 w-4" />}
                </button>
              </div>

              <div className="flex items-center gap-2 sm:gap-3">
                <label className="inline-flex items-center gap-1.5 text-[12px] text-[#9A9AA8] sm:text-[13px]">
                  <input
                    type="checkbox"
                    checked={autoNext}
                    onChange={(e) => setAutoNext(e.target.checked)}
                    className="h-3.5 w-3.5 accent-[#E12D39]"
                  />
                  <span>连播</span>
                </label>

                <select
                  aria-label="倍速播放"
                  value={speed}
                  onChange={(e) => setSpeed(Number(e.target.value))}
                  className="h-9 rounded-md border border-[#252531] bg-[#16161F] px-2 text-[13px] text-[#D8D6D0] tabular-nums outline-none"
                >
                  {SPEED_OPTIONS.map((sp) => (
                    <option key={sp} value={sp}>
                      {sp}x
                    </option>
                  ))}
                </select>

                <button
                  type="button"
                  onClick={toggleFullscreen}
                  aria-label={isFullscreen ? "退出全屏" : "全屏观看"}
                  className="inline-flex h-9 w-9 items-center justify-center rounded-md border border-[#252531] bg-[#16161F] text-[#D8D6D0] transition-colors duration-150 hover:border-[#424254]"
                >
                  {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
                </button>
              </div>
            </div>

            {/* 极细已播放比例指示线（移动端视觉锚定） */}
            <div className="mt-2 h-0.5 w-full bg-[#1C1C26] sm:hidden">
              <div className="h-full bg-[#E12D39]" style={{ width: `${progressPct}%` }} />
            </div>
          </div>
        </div>

        {/* 右侧选集与更多推荐侧栏 */}
        <aside className="w-full shrink-0 border-t border-[#1E1E28] bg-[#101016] lg:w-[360px] lg:border-l lg:border-t-0 xl:w-[400px]">
          <div className="p-4 sm:p-5 lg:max-h-[calc(100dvh-3.5rem)] lg:overflow-y-auto">
            <h1 className="text-xl font-semibold leading-snug text-[#F6F4EF]">{drama.name}</h1>
            <p className="mt-1.5 text-[13px] text-[#8E8E9E] tabular-nums">
              {drama.category} · 共 {drama.episode_count} 集 · 正在观看
              {episode.is_compilation ? "完整合集" : `第 ${episode.episode_num} 集`}
              {(drama.views_count || 0) > 0 && ` · ${formatViewCount(drama.views_count)}`}
            </p>
            <p className="mt-3 text-[14px] leading-relaxed text-[#A8A8B6]">{drama.synopsis}</p>

            {/* 选集数字网格（多集剧集快速跳集） */}
            {drama.episodes.length > 4 && (
              <div className="mt-6 border-t border-[#1F1F29] pt-5">
                <div className="mb-3 flex items-center justify-between text-[13px] text-[#9A9AA8]">
                  <span className="font-medium text-[#E4E2DC]">选集</span>
                  <span className="tabular-nums">
                    1 - {regularEpisodeCount} 集{hasCompilation ? " · 含合集" : ""}
                  </span>
                </div>
                <div className="grid grid-cols-5 gap-2 sm:grid-cols-6">
                  {drama.episodes.map((ep, idx) => {
                    const active = idx === epIndex;
                    return (
                      <button
                        key={ep.id}
                        type="button"
                        onClick={() => goToEpisode(idx)}
                        className={`h-10 rounded-md border text-[13px] font-medium tabular-nums transition-colors duration-150 ${
                          active
                            ? "border-[#E12D39] bg-[#E12D39] text-[#F6F4EF]"
                            : "border-[#252532] bg-[#16161F] text-[#D0CFD9] hover:border-[#46465A] hover:text-[#F6F4EF]"
                        }`}
                      >
                        {ep.badge_label || ep.episode_num}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}

            {/* 分集标题清单 */}
            <div className="mt-6 border-t border-[#1F1F29] pt-5">
              <div className="mb-3 text-[13px] font-medium text-[#E4E2DC]">分集目录</div>
              <div className="space-y-1.5">
                {drama.episodes.map((ep, idx) => {
                  const active = idx === epIndex;
                  return (
                    <button
                      key={ep.id}
                      type="button"
                      onClick={() => goToEpisode(idx)}
                      className={`flex w-full items-center justify-between gap-3 rounded-md px-3 py-2.5 text-left transition-colors duration-150 ${
                        active
                          ? "bg-[#1C1C26] text-[#F6F4EF]"
                          : "text-[#A8A8B6] hover:bg-[#171720] hover:text-[#F6F4EF]"
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        {active ? (
                          <span
                            aria-hidden="true"
                            className="inline-flex h-3.5 w-3.5 shrink-0 items-end justify-center gap-0.5"
                          >
                            <span className="h-2.5 w-0.5 bg-[#E12D39]" />
                            <span className="h-3.5 w-0.5 bg-[#E12D39]" />
                            <span className="h-2 w-0.5 bg-[#E12D39]" />
                          </span>
                        ) : (
                          <span className="w-6 shrink-0 text-center text-[12px] text-[#707080] tabular-nums">
                            {ep.badge_label || ep.episode_num}
                          </span>
                        )}
                        <span className="truncate text-[14px]">{ep.title}</span>
                      </div>
                      <span className="shrink-0 text-[12px] text-[#7B7B8A] tabular-nums">
                        {formatDuration(ep.duration_sec)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>

            {/* 更多推荐短剧 */}
            {recommendations.length > 0 && (
              <div className="mt-7 border-t border-[#1F1F29] pt-5">
                <div className="mb-3.5 text-[13px] font-medium text-[#E4E2DC]">继续看更多短剧</div>
                <div className="space-y-3">
                  {recommendations.map((rec) => (
                    <button
                      key={rec.id}
                      type="button"
                      onClick={() => onSwitchDrama(rec)}
                      className="group flex w-full items-center gap-3 text-left"
                    >
                      <img
                        src={rec.poster_url}
                        alt={rec.name}
                        loading="lazy"
                        decoding="async"
                        className="aspect-[9/16] w-14 shrink-0 rounded border border-[#24242F] object-cover"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="line-clamp-2 text-[14px] font-medium text-[#E6E4DE] transition-colors duration-150 group-hover:text-[#E12D39]">
                          {rec.name}
                        </div>
                        <div className="mt-1 text-[12px] text-[#848494] tabular-nums">
                          {rec.category} · {rec.episode_count} 集
                        </div>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
