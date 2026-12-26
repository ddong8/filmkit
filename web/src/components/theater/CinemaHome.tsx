import { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronLeft,
  ChevronRight,
  Clapperboard,
  Clock,
  Flame,
  Play,
  Search,
  X,
} from "lucide-react";
import {
  formatDuration,
  formatTotalMinutes,
  formatViewCount,
  type PublicCatalog,
  type PublicDrama,
} from "../../api/public";
import {
  clearWatchHistory,
  getDramaProgress,
  type WatchProgressEntry,
} from "./watchHistory";

interface CinemaHomeProps {
  catalog: PublicCatalog | null;
  loading: boolean;
  error: string;
  history: WatchProgressEntry[];
  onHistoryCleared: () => void;
  onWatchDrama: (drama: PublicDrama, episodeId?: string) => void;
  onOpenStudio: () => void;
  onRetry: () => void;
}

type FormatFilter = "all" | "series" | "single";
type SortMode = "featured" | "hot" | "latest" | "episodes";

function BrandApertureMark() {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      aria-hidden="true"
      className="shrink-0"
    >
      <rect x="2" y="3" width="20" height="18" rx="3" stroke="#E12D39" strokeWidth="1.8" />
      <rect x="6" y="7" width="12" height="10" rx="1.2" fill="#E12D39" />
      <polygon points="10.5,9.5 15,12 10.5,14.5" fill="#F6F4EF" />
    </svg>
  );
}

interface PosterCardProps {
  drama: PublicDrama;
  rank?: number;
  resumeEntry?: WatchProgressEntry;
  onClick: () => void;
}

function DramaPosterCard({ drama, rank, resumeEntry, onClick }: PosterCardProps) {
  const statusText =
    drama.episode_count > 1
      ? `更新至 ${drama.episode_count} 集`
      : formatDuration(drama.total_duration_sec);

  const resumePct =
    resumeEntry && resumeEntry.duration > 0
      ? Math.min(100, Math.max(4, Math.round((resumeEntry.currentTime / resumeEntry.duration) * 100)))
      : 0;

  return (
    <button
      type="button"
      onClick={onClick}
      className="group flex w-full min-w-0 flex-col text-left"
    >
      <div className="relative flex items-end gap-1.5">
        {rank !== undefined && (
          <span
            className={`w-7 shrink-0 select-none pb-1 text-right text-3xl font-bold leading-none tracking-[-0.04em] tabular-nums sm:w-8 sm:text-4xl ${
              rank === 1
                ? "text-[#E12D39]"
                : rank <= 3
                ? "text-[#D8A85A]"
                : "text-[#545464]"
            }`}
          >
            {rank}
          </span>
        )}

        <div className="relative min-w-0 flex-1 overflow-hidden rounded-md border border-[#22222D] bg-[#14141C]">
          <img
            src={drama.poster_url}
            alt={drama.name}
            loading="lazy"
            decoding="async"
            className="aspect-[9/16] w-full object-cover transition-transform duration-200 ease-out group-hover:scale-[1.03]"
          />

          {/* 悬停居中播放图标 */}
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-[#0A0A0D]/0 opacity-0 transition-opacity duration-200 group-hover:bg-[#0A0A0D]/30 group-hover:opacity-100">
            <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#E12D39] text-[#F6F4EF] shadow-lg">
              <Play className="ml-0.5 h-5 w-5 fill-current" />
            </span>
          </div>

          {/* 底部集数/时长字幕条（纯实底半透明，零渐变，影视站清晰可读） */}
          <div className="absolute inset-x-0 bottom-0 flex items-center justify-between gap-1.5 bg-[#09090D]/82 px-2.5 py-1.5 text-[12px] text-[#E8E6E0] tabular-nums">
            <span className="truncate">{statusText}</span>
            <span className="shrink-0 text-[#A1A1AF]">
              {(drama.views_count || 0) >= 10 ? formatViewCount(drama.views_count) : drama.category.slice(0, 2)}
            </span>
          </div>

          {resumePct > 0 && (
            <div className="absolute inset-x-0 bottom-0 h-[3px] bg-[#262632]">
              <div className="h-full bg-[#E12D39]" style={{ width: `${resumePct}%` }} />
            </div>
          )}
        </div>
      </div>

      <div className={rank !== undefined ? "mt-2 pl-8 sm:pl-9" : "mt-2.5"}>
        <h3 className="line-clamp-1 text-[15px] font-medium text-[#F6F4EF] transition-colors duration-150 group-hover:text-[#E12D39]">
          {drama.name}
        </h3>
        <p className="mt-0.5 line-clamp-1 text-[13px] text-[#848494]">
          {resumeEntry
            ? resumeEntry.isCompilation || resumeEntry.episodeNum <= 0
              ? `看到完整合集 · ${formatDuration(resumeEntry.currentTime)}`
              : `看到第 ${resumeEntry.episodeNum} 集 · ${formatDuration(resumeEntry.currentTime)}`
            : drama.synopsis}
        </p>
      </div>
    </button>
  );
}

interface HorizontalShelfProps {
  title: string;
  subtitle?: string;
  actionLabel?: string;
  onAction?: () => void;
  dramas: PublicDrama[];
  ranked?: boolean;
  history: WatchProgressEntry[];
  onWatchDrama: (drama: PublicDrama, episodeId?: string) => void;
}

function HorizontalShelf({
  title,
  subtitle,
  actionLabel,
  onAction,
  dramas,
  ranked = false,
  history,
  onWatchDrama,
}: HorizontalShelfProps) {
  const railRef = useRef<HTMLDivElement | null>(null);

  if (dramas.length === 0) return null;

  function scrollRail(dir: -1 | 1) {
    const el = railRef.current;
    if (!el) return;
    const step = Math.max(320, el.clientWidth * 0.78);
    el.scrollBy({ left: dir * step, behavior: "smooth" });
  }

  return (
    <section className="relative">
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="flex min-w-0 items-baseline gap-3">
          <h2 className="truncate text-xl font-semibold tracking-[-0.02em] text-[#F6F4EF]">
            {title}
          </h2>
          {subtitle && (
            <span className="hidden text-[13px] text-[#848494] sm:inline">{subtitle}</span>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-2">
          {actionLabel && onAction && (
            <button
              type="button"
              onClick={onAction}
              className="inline-flex items-center gap-0.5 text-[13px] font-medium text-[#A1A1AF] transition-colors duration-150 hover:text-[#F6F4EF]"
            >
              <span>{actionLabel}</span>
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          )}
          <div className="hidden items-center gap-1 md:flex">
            <button
              type="button"
              aria-label={`向左滚动${title}`}
              onClick={() => scrollRail(-1)}
              className="flex h-8 w-8 items-center justify-center rounded-md border border-[#24242F] bg-[#13131A] text-[#A8A8B6] transition-colors duration-150 hover:border-[#424256] hover:text-[#F6F4EF]"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              aria-label={`向右滚动${title}`}
              onClick={() => scrollRail(1)}
              className="flex h-8 w-8 items-center justify-center rounded-md border border-[#24242F] bg-[#13131A] text-[#A8A8B6] transition-colors duration-150 hover:border-[#424256] hover:text-[#F6F4EF]"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      <div
        ref={railRef}
        className="flex gap-4 overflow-x-auto pb-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
      >
        {dramas.map((drama, idx) => {
          const prog = getDramaProgress(history, drama.id);
          return (
            <div
              key={drama.id}
              className={
                ranked
                  ? "w-[178px] shrink-0 sm:w-[205px] lg:w-[224px]"
                  : "w-[148px] shrink-0 sm:w-[172px] lg:w-[192px]"
              }
            >
              <DramaPosterCard
                drama={drama}
                rank={ranked ? idx + 1 : undefined}
                resumeEntry={prog}
                onClick={() => onWatchDrama(drama, prog?.episodeId ?? drama.featured_episode_id)}
              />
            </div>
          );
        })}
      </div>
    </section>
  );
}

export function CinemaHome({
  catalog,
  loading,
  error,
  history,
  onHistoryCleared,
  onWatchDrama,
  onOpenStudio,
  onRetry,
}: CinemaHomeProps) {
  const [activeCategory, setActiveCategory] = useState("全部");
  const [formatFilter, setFormatFilter] = useState<FormatFilter>("all");
  const [sortMode, setSortMode] = useState<SortMode>("featured");
  const [query, setQuery] = useState("");
  const [searchFocused, setSearchFocused] = useState(false);
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [featuredIndex, setFeaturedIndex] = useState(0);
  const [heroPaused, setHeroPaused] = useState(false);
  const [scrolled, setScrolled] = useState(false);

  const catalogSectionRef = useRef<HTMLElement | null>(null);
  const rankingSectionRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 18);
    onScroll();
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  const dramas = catalog?.dramas ?? [];
  const categories = catalog?.categories?.length ? catalog.categories : ["全部"];

  const featuredList = useMemo(() => {
    if (!dramas.length) return [];
    const idSet = new Set(catalog?.featured_ids ?? []);
    const picked = dramas.filter((d) => idSet.has(d.id));
    return (picked.length ? picked : dramas).slice(0, 7);
  }, [catalog?.featured_ids, dramas]);

  useEffect(() => {
    if (featuredIndex >= featuredList.length) {
      setFeaturedIndex(0);
    }
  }, [featuredIndex, featuredList.length]);

  // 经典影视站巨幕轮播：每 6 秒自动切换，悬停时暂停
  useEffect(() => {
    if (heroPaused || featuredList.length <= 1) return;
    const timer = window.setInterval(() => {
      setFeaturedIndex((idx) => (idx + 1) % featuredList.length);
    }, 6000);
    return () => window.clearInterval(timer);
  }, [heroPaused, featuredList.length]);

  const activeFeatured = featuredList[featuredIndex] ?? dramas[0] ?? null;
  const featuredProgress = activeFeatured ? getDramaProgress(history, activeFeatured.id) : undefined;

  const hotSearchTerms = useMemo(
    () => featuredList.slice(0, 5).map((d) => d.name),
    [featuredList]
  );

  const validHistory = useMemo(() => {
    if (!dramas.length || !history.length) return [];
    const byId = new Map(dramas.map((d) => [d.id, d]));
    return history
      .map((entry) => {
        const drama = byId.get(entry.dramaId);
        if (!drama) return null;
        const ep = drama.episodes.find((e) => e.id === entry.episodeId) ?? drama.episodes[0];
        if (!ep) return null;
        return { entry, drama, ep };
      })
      .filter(
        (x): x is { entry: WatchProgressEntry; drama: PublicDrama; ep: PublicDrama["episodes"][number] } =>
          x !== null
      );
  }, [dramas, history]);

  const rankingDramas = useMemo(() => {
    const hasViews = dramas.some((d) => (d.hot_score || d.views_count || 0) > 0);
    if (!hasViews) return dramas.slice(0, 10);
    return [...dramas]
      .sort(
        (a, b) =>
          (b.hot_score || b.views_count || 0) - (a.hot_score || a.views_count || 0) ||
          b.episode_count - a.episode_count ||
          b.updated_at - a.updated_at
      )
      .slice(0, 10);
  }, [dramas]);
  const serializedDramas = useMemo(
    () => dramas.filter((d) => d.episode_count >= 2),
    [dramas]
  );

  const genreShelves = useMemo(() => {
    const ordered = categories.filter((c) => c !== "全部");
    return ordered
      .map((cat) => ({
        category: cat,
        items: dramas.filter((d) => d.category === cat),
      }))
      .filter((g) => g.items.length > 0);
  }, [categories, dramas]);

  const filteredCatalog = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const list = dramas.filter((d) => {
      if (activeCategory !== "全部" && d.category !== activeCategory) return false;
      if (formatFilter === "series" && d.episode_count < 2) return false;
      if (formatFilter === "single" && d.episode_count > 1) return false;
      if (!needle) return true;
      if (d.name.toLowerCase().includes(needle)) return true;
      if (d.category.toLowerCase().includes(needle)) return true;
      if (d.synopsis.toLowerCase().includes(needle)) return true;
      return d.episodes.some((e) => e.title.toLowerCase().includes(needle));
    });
    if (sortMode === "hot") {
      return [...list].sort(
        (a, b) =>
          (b.hot_score || b.views_count || 0) - (a.hot_score || a.views_count || 0) ||
          (b.views_count || 0) - (a.views_count || 0) ||
          b.updated_at - a.updated_at
      );
    }
    if (sortMode === "latest") {
      return [...list].sort((a, b) => b.updated_at - a.updated_at);
    }
    if (sortMode === "episodes") {
      return [...list].sort((a, b) => b.episode_count - a.episode_count || b.updated_at - a.updated_at);
    }
    return list;
  }, [dramas, activeCategory, formatFilter, sortMode, query]);

  const isPortalHomeView = activeCategory === "全部" && formatFilter === "all" && !query.trim();

  function jumpToChannel(cat: string, format: FormatFilter = "all") {
    setActiveCategory(cat);
    setFormatFilter(format);
    setQuery("");
    window.setTimeout(() => {
      catalogSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }, 40);
  }

  return (
    <div className="min-h-[100dvh] w-full overflow-x-clip bg-[#0A0A0D] pb-[env(safe-area-inset-bottom)] text-[#F6F4EF]">
      {/* 影视站顶部导航：品牌 + 主频道 + 居中热搜框 + 观看历史 + 制作中心 */}
      <header
        className={`sticky top-0 z-40 w-full transition-colors duration-200 ${
          scrolled
            ? "border-b border-[#22222E] bg-[#0B0B10]/96 backdrop-blur-md"
            : "border-b border-[#181822] bg-[#0B0B10]/90 backdrop-blur-md"
        }`}
      >
        <div className="mx-auto flex h-16 max-w-[1520px] items-center justify-between gap-2 px-3 sm:gap-3 sm:px-6 lg:px-8">
          <div className="flex min-w-0 items-center gap-4 sm:gap-6">
            <a
              href="/"
              onClick={(e) => {
                e.preventDefault();
                setActiveCategory("全部");
                setFormatFilter("all");
                setSortMode("featured");
                setQuery("");
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
              className="flex shrink-0 items-center gap-2 text-[#F6F4EF] transition-opacity duration-150 hover:opacity-90 sm:gap-2.5"
            >
              <BrandApertureMark />
              <span className="text-[17px] font-bold tracking-[-0.02em] sm:text-[19px]">原帧影视</span>
            </a>

            <nav aria-label="主导航" className="hidden items-center gap-1 xl:flex">
              <button
                type="button"
                onClick={() => {
                  setActiveCategory("全部");
                  setFormatFilter("all");
                  setQuery("");
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
                className={`relative px-3 py-2 text-[14px] font-medium transition-colors duration-150 ${
                  isPortalHomeView ? "text-[#F6F4EF]" : "text-[#9A9AA8] hover:text-[#F6F4EF]"
                }`}
              >
                首页推荐
                {isPortalHomeView && (
                  <span className="absolute inset-x-3 bottom-0 h-[2px] bg-[#E12D39]" />
                )}
              </button>
              <button
                type="button"
                onClick={() => {
                  setActiveCategory("全部");
                  setFormatFilter("all");
                  setQuery("");
                  rankingSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                }}
                className="px-3 py-2 text-[14px] font-medium text-[#9A9AA8] transition-colors duration-150 hover:text-[#F6F4EF]"
              >
                热播飙升榜
              </button>
              {categories.filter((c) => c !== "全部").slice(0, 4).map((cat) => {
                const active = activeCategory === cat;
                return (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => jumpToChannel(cat)}
                    className={`relative px-3 py-2 text-[14px] font-medium transition-colors duration-150 ${
                      active ? "text-[#F6F4EF]" : "text-[#9A9AA8] hover:text-[#F6F4EF]"
                    }`}
                  >
                    {cat}
                    {active && <span className="absolute inset-x-3 bottom-0 h-[2px] bg-[#E12D39]" />}
                  </button>
                );
              })}
              <button
                type="button"
                onClick={() =>
                  catalogSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                }
                className="px-3 py-2 text-[14px] font-medium text-[#9A9AA8] transition-colors duration-150 hover:text-[#F6F4EF]"
              >
                全部片库
              </button>
            </nav>
          </div>

          {/* 居中影视站搜索栏 + 热搜下拉 */}
          <div className="relative hidden flex-1 max-w-md md:block">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[#808090]" />
            <input
              type="search"
              value={query}
              onFocus={() => setSearchFocused(true)}
              onBlur={() => window.setTimeout(() => setSearchFocused(false), 160)}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="搜短剧、题材、分集，如：悬泉置"
              aria-label="搜索短剧"
              className="h-10 w-full rounded-full border border-[#292936] bg-[#15151E] pl-10 pr-9 text-[14px] text-[#F6F4EF] placeholder-[#7B7B8A] outline-none transition-colors duration-150 focus:border-[#E12D39]"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="清空搜索"
                className="absolute right-3 top-1/2 -translate-y-1/2 text-[#7B7B8A] hover:text-[#F6F4EF]"
              >
                <X className="h-4 w-4" />
              </button>
            )}

            {searchFocused && !query.trim() && hotSearchTerms.length > 0 && (
              <div className="absolute inset-x-0 top-12 z-50 rounded-lg border border-[#262634] bg-[#13131B] p-3 shadow-2xl">
                <div className="mb-2 flex items-center gap-1.5 text-[12px] font-medium text-[#8E8E9E]">
                  <Flame className="h-3.5 w-3.5 text-[#E12D39]" />
                  <span>站内热搜</span>
                </div>
                <div className="space-y-1">
                  {hotSearchTerms.map((term, idx) => (
                    <button
                      key={term}
                      type="button"
                      onMouseDown={() => setQuery(term)}
                      className="flex w-full items-center gap-2.5 rounded px-2 py-1.5 text-left text-[13px] text-[#D8D6D0] transition-colors duration-150 hover:bg-[#1E1E2A] hover:text-[#F6F4EF]"
                    >
                      <span
                        className={`w-4 text-center text-[12px] font-semibold tabular-nums ${
                          idx < 3 ? "text-[#E12D39]" : "text-[#787888]"
                        }`}
                      >
                        {idx + 1}
                      </span>
                      <span className="truncate">{term}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>

          {/* 右侧：观看历史弹窗 + 制作中心 */}
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setMobileSearchOpen((v) => !v)}
              aria-label="搜索短剧"
              className="flex h-9 w-9 items-center justify-center rounded-md border border-[#262632] bg-[#14141D] text-[#B8B8C6] md:hidden"
            >
              {mobileSearchOpen ? <X className="h-4 w-4" /> : <Search className="h-4 w-4" />}
            </button>

            <div className="relative">
              <button
                type="button"
                onClick={() => setHistoryOpen((v) => !v)}
                className="inline-flex h-9 items-center gap-1.5 rounded-md border border-[#262632] bg-[#14141D] px-2.5 text-[13px] text-[#D0CFD9] transition-colors duration-150 hover:border-[#46465A] hover:text-[#F6F4EF] sm:px-3"
              >
                <Clock className="h-3.5 w-3.5 text-[#9A9AA8]" />
                <span className="hidden sm:inline">观看历史</span>
              </button>

              {historyOpen && (
                <>
                  <div
                    aria-hidden="true"
                    className="fixed inset-0 z-40"
                    onClick={() => setHistoryOpen(false)}
                  />
                  <div
                    onKeyDown={(e) => {
                      if (e.key === "Escape") setHistoryOpen(false);
                    }}
                    className="fixed left-3 right-3 top-16 z-50 rounded-lg border border-[#262634] bg-[#13131B] p-3 shadow-2xl sm:absolute sm:left-auto sm:right-0 sm:top-11 sm:w-80"
                  >
                  <div className="mb-2.5 flex items-center justify-between border-b border-[#20202C] pb-2">
                    <span className="text-[13px] font-medium text-[#F6F4EF]">最近观看</span>
                    {validHistory.length > 0 && (
                      <button
                        type="button"
                        onClick={() => {
                          clearWatchHistory();
                          onHistoryCleared();
                        }}
                        className="text-[12px] text-[#8E8E9E] hover:text-[#F6F4EF]"
                      >
                        清空
                      </button>
                    )}
                  </div>

                  {validHistory.length === 0 ? (
                    <p className="py-6 text-center text-[13px] text-[#848494]">暂无观影记录</p>
                  ) : (
                    <div className="max-h-72 space-y-2 overflow-y-auto">
                      {validHistory.slice(0, 6).map(({ entry, drama, ep }) => (
                        <button
                          key={drama.id}
                          type="button"
                          onClick={() => {
                            setHistoryOpen(false);
                            onWatchDrama(drama, ep.id);
                          }}
                          className="flex w-full items-center gap-2.5 rounded p-1.5 text-left transition-colors duration-150 hover:bg-[#1C1C26]"
                        >
                          <img
                            src={ep.poster_url}
                            alt={drama.name}
                            className="aspect-[9/16] w-10 shrink-0 rounded object-cover"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="truncate text-[13px] font-medium text-[#F6F4EF]">
                              {drama.name}
                            </div>
                            <div className="mt-0.5 text-[12px] text-[#8E8E9E] tabular-nums">
                              {ep.is_compilation || ep.episode_num <= 0
                                ? `完整合集 · ${formatDuration(entry.currentTime)}`
                                : `第 ${ep.episode_num} 集 · ${formatDuration(entry.currentTime)}`}
                            </div>
                          </div>
                        </button>
                      ))}
                    </div>
                  )}
                  </div>
                </>
              )}
            </div>

            <a
              href="/studio"
              onClick={(e) => {
                e.preventDefault();
                onOpenStudio();
              }}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-[#2B2B38] bg-[#14141D] px-3 text-[13px] font-medium text-[#E0DFDA] transition-colors duration-150 hover:border-[#4A4A5E] hover:text-[#F6F4EF]"
            >
              <Clapperboard className="h-3.5 w-3.5 text-[#E12D39]" />
              <span>制作中心</span>
            </a>
          </div>
        </div>

        {/* 移动端搜索栏 */}
        {mobileSearchOpen && (
          <div className="border-t border-[#1E1E28] bg-[#0D0D13] px-4 py-2.5 md:hidden">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#7B7B8A]" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜短剧、题材或分集"
                autoFocus
                className="h-10 w-full rounded-full border border-[#2B2B38] bg-[#15151E] pl-9 pr-9 text-base text-[#F6F4EF] placeholder-[#7B7B8A] outline-none focus:border-[#E12D39]"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label="清空搜索"
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[#7B7B8A]"
                >
                  <X className="h-4 w-4" />
                </button>
              )}
            </div>
          </div>
        )}

        {/* 移动与平板频道快捷条 */}
        <div className="flex items-center gap-1 overflow-x-auto border-t border-[#181822] px-4 py-1.5 [scrollbar-width:none] xl:hidden [&::-webkit-scrollbar]:hidden">
          {categories.map((cat) => {
            const active = activeCategory === cat;
            return (
              <button
                key={cat}
                type="button"
                onClick={() => {
                  setActiveCategory(cat);
                  setQuery("");
                }}
                className={`relative shrink-0 px-3 py-1.5 text-[13px] font-medium transition-colors duration-150 ${
                  active ? "text-[#F6F4EF]" : "text-[#8E8E9E]"
                }`}
              >
                {cat}
                {active && <span className="absolute inset-x-3 bottom-0 h-[2px] bg-[#E12D39]" />}
              </button>
            );
          })}
        </div>
      </header>

      {/* 加载与异常态 */}
      {loading && !catalog && (
        <main className="mx-auto max-w-[1520px] px-4 py-6 sm:px-6 lg:px-8">
          <div className="h-[460px] w-full animate-pulse rounded-lg bg-[#13131A]" />
          <div className="mt-8 grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-5 lg:grid-cols-6">
            {Array.from({ length: 12 }).map((_, i) => (
              <div key={i} className="space-y-2">
                <div className="aspect-[9/16] w-full animate-pulse rounded-md bg-[#14141C]" />
                <div className="h-4 w-3/4 animate-pulse rounded bg-[#1A1A24]" />
              </div>
            ))}
          </div>
        </main>
      )}

      {error && !catalog && (
        <main className="mx-auto flex max-w-lg flex-col items-center px-6 py-24 text-center">
          <h1 className="text-2xl font-semibold text-[#F6F4EF]">影视片库暂时不可用</h1>
          <p className="mt-3 text-[15px] text-[#A1A1AF]">{error}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-6 inline-flex h-11 items-center rounded-md bg-[#E12D39] px-6 text-[15px] font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
          >
            重新加载
          </button>
        </main>
      )}

      {catalog && dramas.length === 0 && (
        <main className="mx-auto flex max-w-xl flex-col items-center px-6 py-28 text-center">
          <h1 className="text-3xl font-semibold tracking-tight text-[#F6F4EF]">
            首批原创短剧即将上映
          </h1>
          <p className="mt-4 text-[15px] leading-relaxed text-[#A1A1AF]">
            当前尚无已成片的公开剧集。前往后台制作中心完成拍摄封装后，剧集将自动同步至本影视站首页。
          </p>
          <button
            type="button"
            onClick={onOpenStudio}
            className="mt-8 inline-flex h-11 items-center gap-2 rounded-md bg-[#E12D39] px-6 text-[15px] font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
          >
            <Clapperboard className="h-4 w-4" />
            <span>前往制作中心</span>
          </button>
        </main>
      )}

      {catalog && dramas.length > 0 && (
        <main>
          {/* 1) 全宽影视站巨幕轮播头图 + 右侧悬浮热播推荐列表（爱奇艺/腾讯视频招牌架构） */}
          {isPortalHomeView && activeFeatured && (
            <section
              onMouseEnter={() => setHeroPaused(true)}
              onMouseLeave={() => setHeroPaused(false)}
              className="relative w-full overflow-hidden border-b border-[#20202C] bg-[#0B0B10]"
            >
              <div className="relative mx-auto max-w-[1680px] lg:h-[540px]">
                {/* 全宽 16:9 宽银幕三幕电影背景（移动端完整露出人物画面，绝不被卡片遮脸） */}
                <button
                  type="button"
                  onClick={() =>
                    onWatchDrama(
                      activeFeatured,
                      featuredProgress?.episodeId ?? activeFeatured.featured_episode_id
                    )
                  }
                  aria-label={`立即播放 ${activeFeatured.name}`}
                  className="block h-[220px] w-full sm:h-[320px] lg:h-full"
                >
                  <img
                    key={activeFeatured.id}
                    src={activeFeatured.backdrop_url || activeFeatured.hero_poster_url}
                    alt={activeFeatured.name}
                    fetchPriority="high"
                    decoding="async"
                    className="h-full w-full object-cover"
                  />
                </button>

                {/* 移动端自然承接于剧照下方；桌面端悬浮于宽屏左下方（零遮挡中屏主角） */}
                <div className="border-t border-[#1E1E2A] bg-[#0D0D14] p-4 sm:p-6 lg:pointer-events-auto lg:absolute lg:bottom-8 lg:left-8 lg:max-w-[460px] lg:border-t-0 lg:bg-transparent lg:p-0">
                  <div className="lg:rounded-lg lg:border lg:border-[#2A2A38]/85 lg:bg-[#0B0B11]/88 lg:p-6 lg:backdrop-blur-md">
                    <h1 className="text-2xl font-bold leading-tight tracking-[-0.02em] text-[#F6F4EF] sm:text-3xl lg:text-[40px]">
                      {activeFeatured.name}
                    </h1>
                    <p className="mt-2 line-clamp-2 text-[14px] leading-relaxed text-[#CECDD8] sm:text-[15px]">
                      {activeFeatured.synopsis}
                    </p>
                    <p className="mt-2 text-[13px] text-[#9A9AA8] tabular-nums">
                      {activeFeatured.category} ·{" "}
                      {activeFeatured.episode_count > 1
                        ? `更新至 ${activeFeatured.episode_count} 集`
                        : formatTotalMinutes(activeFeatured.total_duration_sec)}{" "}
                      {(activeFeatured.views_count || 0) >= 10
                        ? `· ${formatViewCount(activeFeatured.views_count)}`
                        : "· 高清原画连播"}
                    </p>
                    <div className="mt-4 flex flex-wrap items-center gap-3">
                      <button
                        type="button"
                        onClick={() =>
                          onWatchDrama(
                            activeFeatured,
                            featuredProgress?.episodeId ?? activeFeatured.featured_episode_id
                          )
                        }
                        className="inline-flex h-11 items-center gap-2 rounded-md bg-[#E12D39] px-6 text-[15px] font-semibold text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
                      >
                        <Play className="h-4 w-4 fill-current" />
                        <span>
                          {featuredProgress
                            ? featuredProgress.isCompilation || featuredProgress.episodeNum <= 0
                              ? "继续观看完整合集"
                              : `继续观看第 ${featuredProgress.episodeNum} 集`
                            : "立即播放"}
                        </span>
                      </button>

                      {activeFeatured.episodes.length > 1 && (
                        <div className="flex items-center gap-1.5">
                          {activeFeatured.episodes.slice(0, 4).map((ep) => (
                            <button
                              key={ep.id}
                              type="button"
                              onClick={() => onWatchDrama(activeFeatured, ep.id)}
                              className="h-9 min-w-9 rounded-md border border-[#303040] bg-[#161621]/90 px-2.5 text-[13px] font-medium text-[#E0DFDA] tabular-nums transition-colors duration-150 hover:border-[#E12D39] hover:text-[#F6F4EF]"
                            >
                              {ep.badge_label || ep.episode_num}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>

                {/* 桌面右侧悬浮今日重磅热播推荐栏（悬停/点击即刻切巨幕） */}
                {featuredList.length > 1 && (
                  <aside
                    aria-label="今日重磅推荐"
                    className="absolute bottom-0 right-0 top-0 hidden w-[320px] flex-col border-l border-[#262634] bg-[#0B0B11]/88 backdrop-blur-md lg:flex xl:w-[356px]"
                  >
                    <div className="flex items-center justify-between border-b border-[#222230] px-5 py-3.5">
                      <span className="text-[14px] font-semibold text-[#F6F4EF]">今日重磅热播</span>
                      <span className="text-[12px] text-[#8E8E9E] tabular-nums">
                        {featuredIndex + 1} / {featuredList.length}
                      </span>
                    </div>
                    <div className="flex flex-1 flex-col divide-y divide-[#1D1D28] overflow-y-auto">
                      {featuredList.map((item, idx) => {
                        const isActive = idx === featuredIndex;
                        return (
                          <button
                            key={item.id}
                            type="button"
                            onMouseEnter={() => setFeaturedIndex(idx)}
                            onClick={() =>
                              onWatchDrama(
                                item,
                                getDramaProgress(history, item.id)?.episodeId ?? item.featured_episode_id
                              )
                            }
                            className={`flex flex-1 flex-col justify-center border-l-2 px-5 py-2.5 text-left transition-colors duration-150 ${
                              isActive
                                ? "border-[#E12D39] bg-[#171722]"
                                : "border-transparent hover:bg-[#13131C]"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span
                                className={`truncate text-[14px] ${
                                  isActive
                                    ? "font-semibold text-[#F6F4EF]"
                                    : "font-medium text-[#BDBCC8]"
                                }`}
                              >
                                {item.name}
                              </span>
                              <span className="shrink-0 text-[12px] text-[#888898] tabular-nums">
                                {item.episode_count > 1 ? `${item.episode_count}集` : "单集"}
                              </span>
                            </div>
                            {isActive && (
                              <p className="mt-1 line-clamp-1 text-[12px] text-[#9E9EAE]">
                                {item.synopsis}
                              </p>
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </aside>
                )}
              </div>

              {/* 移动端和平板端：底部横向剧目快切轨 */}
              {featuredList.length > 1 && (
                <div className="flex gap-2 overflow-x-auto border-t border-[#1D1D28] bg-[#0D0D13] px-4 py-2.5 [scrollbar-width:none] lg:hidden [&::-webkit-scrollbar]:hidden">
                  {featuredList.map((item, idx) => {
                    const isActive = idx === featuredIndex;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setFeaturedIndex(idx)}
                        className={`shrink-0 rounded-md border px-3 py-1.5 text-[13px] transition-colors duration-150 ${
                          isActive
                            ? "border-[#E12D39] bg-[#E12D39]/15 font-medium text-[#F6F4EF]"
                            : "border-[#23232E] bg-[#14141D] text-[#9A9AA8]"
                        }`}
                      >
                        {item.name}
                      </button>
                    );
                  })}
                </div>
              )}
            </section>
          )}

          {/* 2) 影视站主体多楼层内容流 */}
          <div className="mx-auto max-w-[1520px] space-y-12 px-4 py-8 sm:px-6 lg:px-8 lg:py-10">
            {/* 楼层 A：继续观看（存在观影历史时自动显示） */}
            {isPortalHomeView && validHistory.length > 0 && (
              <HorizontalShelf
                title="继续观看"
                subtitle="上次看到这里，点击秒续播"
                dramas={validHistory.map((v) => v.drama)}
                history={history}
                onWatchDrama={onWatchDrama}
              />
            )}

            {/* 楼层 B：热播飙升榜（影视站大号排行数字横滑榜） */}
            {isPortalHomeView && rankingDramas.length > 0 && (
              <div ref={rankingSectionRef} className="scroll-mt-20">
                <HorizontalShelf
                  title="热播飙升榜"
                  subtitle={`全站 ${catalog.total_dramas} 部原创短剧 · ${catalog.total_episodes} 集在线`}
                  actionLabel="查看全部片库"
                  onAction={() =>
                    catalogSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" })
                  }
                  dramas={rankingDramas}
                  ranked
                  history={history}
                  onWatchDrama={onWatchDrama}
                />
              </div>
            )}

            {/* 楼层 C：旗舰连载剧场（多集连续剧专区） */}
            {isPortalHomeView && serializedDramas.length > 1 && (
              <HorizontalShelf
                title="旗舰连载剧场"
                subtitle="多集连续高能反转，支持自动连播"
                actionLabel="全部连载"
                onAction={() => jumpToChannel("全部", "series")}
                dramas={serializedDramas}
                history={history}
                onWatchDrama={onWatchDrama}
              />
            )}

            {/* 楼层 D：分题材频道放映栏（古装权谋 / 都市逆袭 / 温情治愈 / 悬疑奇幻 / 轻松喜剧） */}
            {isPortalHomeView &&
              genreShelves.map(({ category, items }) => (
                <HorizontalShelf
                  key={category}
                  title={`${category}剧场`}
                  subtitle={`${items.length} 部精选`}
                  actionLabel={`更多${category}`}
                  onAction={() => jumpToChannel(category)}
                  dramas={items.slice(0, 10)}
                  history={history}
                  onWatchDrama={onWatchDrama}
                />
              ))}

            {/* 楼层 E：全部短剧片库（多维筛选墙：题材 × 连载形态 × 排序） */}
            <section
              ref={catalogSectionRef}
              aria-label="全部短剧片库"
              className="scroll-mt-20 border-t border-[#1E1E28] pt-8"
            >
              <div className="mb-5 flex flex-wrap items-baseline justify-between gap-3">
                <h2 className="text-xl font-semibold tracking-[-0.02em] text-[#F6F4EF]">
                  {query.trim() ? `搜索「${query.trim()}」` : "短剧片库"}
                </h2>
                <span className="text-[13px] text-[#8E8E9E] tabular-nums">
                  共筛选出 {filteredCatalog.length} 部作品
                </span>
              </div>

              {/* 经典影视站多维筛选行 */}
              <div className="mb-7 space-y-2.5 rounded-lg border border-[#1E1E2A] bg-[#101016] p-3.5 sm:p-4">
                <div className="flex flex-wrap items-center gap-1.5 text-[13px]">
                  <span className="w-12 shrink-0 text-[#7B7B8A]">题材</span>
                  {categories.map((cat) => {
                    const active = activeCategory === cat;
                    return (
                      <button
                        key={cat}
                        type="button"
                        onClick={() => setActiveCategory(cat)}
                        className={`rounded px-2.5 py-1 transition-colors duration-150 ${
                          active
                            ? "bg-[#E12D39] font-medium text-[#F6F4EF]"
                            : "text-[#B4B3C0] hover:bg-[#1A1A25] hover:text-[#F6F4EF]"
                        }`}
                      >
                        {cat}
                      </button>
                    );
                  })}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#1C1C26] pt-2.5 text-[13px]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="w-12 shrink-0 text-[#7B7B8A]">形态</span>
                    {(
                      [
                        ["all", "全部"],
                        ["series", "多集连载"],
                        ["single", "微电影单集"],
                      ] as const
                    ).map(([val, label]) => {
                      const active = formatFilter === val;
                      return (
                        <button
                          key={val}
                          type="button"
                          onClick={() => setFormatFilter(val)}
                          className={`rounded px-2.5 py-1 transition-colors duration-150 ${
                            active
                              ? "bg-[#262634] font-medium text-[#F6F4EF]"
                              : "text-[#B4B3C0] hover:bg-[#1A1A25] hover:text-[#F6F4EF]"
                          }`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[#7B7B8A]">排序</span>
                    {(
                      [
                        ["featured", "编辑推荐"],
                        ["hot", "热播榜"],
                        ["latest", "最近更新"],
                        ["episodes", "集数最多"],
                      ] as const
                    ).map(([val, label]) => {
                      const active = sortMode === val;
                      return (
                        <button
                          key={val}
                          type="button"
                          onClick={() => setSortMode(val)}
                          className={`rounded px-2.5 py-1 transition-colors duration-150 ${
                            active
                              ? "bg-[#262634] font-medium text-[#F6F4EF]"
                              : "text-[#B4B3C0] hover:bg-[#1A1A25] hover:text-[#F6F4EF]"
                          }`}
                        >
                          {label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>

              {filteredCatalog.length === 0 ? (
                <div className="py-16 text-center">
                  <p className="text-[15px] text-[#9A9AA8]">当前筛选条件下暂无短剧</p>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveCategory("全部");
                      setFormatFilter("all");
                      setQuery("");
                    }}
                    className="mt-4 text-[13px] font-medium text-[#E12D39] hover:underline"
                  >
                    重置全部筛选条件
                  </button>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">
                  {filteredCatalog.map((drama) => {
                    const prog = getDramaProgress(history, drama.id);
                    return (
                      <DramaPosterCard
                        key={drama.id}
                        drama={drama}
                        resumeEntry={prog}
                        onClick={() =>
                          onWatchDrama(drama, prog?.episodeId ?? drama.featured_episode_id)
                        }
                      />
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </main>
      )}

      {/* 影视站页脚 */}
      <footer className="mt-6 border-t border-[#1E1E28] bg-[#0B0B0F]">
        <div className="mx-auto flex max-w-[1520px] flex-col items-start justify-between gap-4 px-4 py-8 sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <div className="flex items-center gap-2.5 text-[13px] text-[#8E8E9E]">
            <BrandApertureMark />
            <span className="font-semibold text-[#E2E0DA]">原帧影视</span>
            <span className="tabular-nums">
              {catalog
                ? `共 ${catalog.total_dramas} 部原创短剧 · ${catalog.total_episodes} 集免费高清连播`
                : "原创 AI 影视短剧平台"}
            </span>
          </div>
          <a
            href="/studio"
            onClick={(e) => {
              e.preventDefault();
              onOpenStudio();
            }}
            className="text-[13px] font-medium text-[#9A9AA8] transition-colors duration-150 hover:text-[#F6F4EF]"
          >
            进入后台制作中心
          </a>
        </div>
      </footer>
    </div>
  );
}
