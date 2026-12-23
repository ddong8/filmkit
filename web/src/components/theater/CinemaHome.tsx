import { useEffect, useMemo, useState } from "react";
import { Clapperboard, Play, Search, X } from "lucide-react";
import {
  formatTotalMinutes,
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
  const [query, setQuery] = useState("");
  const [mobileSearchOpen, setMobileSearchOpen] = useState(false);
  const [featuredIndex, setFeaturedIndex] = useState(0);
  const [scrolled, setScrolled] = useState(false);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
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
    return (picked.length ? picked : dramas).slice(0, 4);
  }, [catalog?.featured_ids, dramas]);

  useEffect(() => {
    if (featuredIndex >= featuredList.length) {
      setFeaturedIndex(0);
    }
  }, [featuredIndex, featuredList.length]);

  const activeFeatured = featuredList[featuredIndex] ?? dramas[0] ?? null;

  const filteredDramas = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return dramas.filter((d) => {
      if (activeCategory !== "全部" && d.category !== activeCategory) return false;
      if (!needle) return true;
      if (d.name.toLowerCase().includes(needle)) return true;
      if (d.category.toLowerCase().includes(needle)) return true;
      if (d.synopsis.toLowerCase().includes(needle)) return true;
      return d.episodes.some((e) => e.title.toLowerCase().includes(needle));
    });
  }, [dramas, activeCategory, query]);

  const serializedDramas = useMemo(
    () => dramas.filter((d) => d.episode_count >= 2).slice(0, 8),
    [dramas]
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
      .filter((x): x is { entry: WatchProgressEntry; drama: PublicDrama; ep: PublicDrama["episodes"][number] } => x !== null);
  }, [dramas, history]);

  const featuredProgress = activeFeatured ? getDramaProgress(history, activeFeatured.id) : undefined;
  const showEditorialLanding = activeCategory === "全部" && !query.trim();

  return (
    <div className="min-h-[100dvh] w-full overflow-x-clip bg-[#0A0A0D] pb-[env(safe-area-inset-bottom)] text-[#F6F4EF]">
      {/* 顶部单行商业院线导航 */}
      <header
        className={`sticky top-0 z-30 w-full transition-colors duration-200 ${
          scrolled
            ? "border-b border-[#23232E] bg-[#0A0A0D]/95 backdrop-blur-md"
            : "border-b border-transparent bg-[#0A0A0D]/85 backdrop-blur-sm"
        }`}
      >
        <div className="mx-auto flex h-16 max-w-[1440px] items-center justify-between gap-4 px-4 sm:px-6 lg:px-10">
          <div className="flex min-w-0 items-center gap-7">
            <a
              href="/"
              onClick={(e) => {
                e.preventDefault();
                setActiveCategory("全部");
                setQuery("");
                window.scrollTo({ top: 0, behavior: "smooth" });
              }}
              className="flex shrink-0 items-center gap-2.5 text-[#F6F4EF] transition-opacity duration-150 hover:opacity-90"
            >
              <BrandApertureMark />
              <span className="text-lg font-semibold tracking-[-0.02em] sm:text-[19px]">
                原帧影院
              </span>
            </a>

            <nav aria-label="短剧频道" className="hidden items-center gap-1 lg:flex">
              {categories.map((cat) => {
                const isActive = activeCategory === cat;
                return (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setActiveCategory(cat)}
                    className={`relative px-3.5 py-2 text-[14px] font-medium transition-colors duration-150 ${
                      isActive ? "text-[#F6F4EF]" : "text-[#9A9AA8] hover:text-[#F6F4EF]"
                    }`}
                  >
                    {cat}
                    {isActive && (
                      <span className="absolute inset-x-3.5 bottom-0 h-[2px] bg-[#E12D39]" />
                    )}
                  </button>
                );
              })}
            </nav>
          </div>

          <div className="flex items-center gap-2.5 sm:gap-3">
            <div className="relative hidden w-56 md:block lg:w-64">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#7B7B8A]" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="搜索短剧或分集"
                aria-label="搜索短剧或分集"
                className="h-9 w-full rounded-md border border-[#24242F] bg-[#131319] pl-9 pr-8 text-[13px] text-[#F6F4EF] placeholder-[#7B7B8A] outline-none transition-colors duration-150 focus:border-[#4A4A5E]"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => setQuery("")}
                  aria-label="清空搜索"
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#7B7B8A] hover:text-[#F6F4EF]"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            <button
              type="button"
              onClick={() => setMobileSearchOpen((v) => !v)}
              aria-label="搜索短剧"
              className="flex h-9 w-9 items-center justify-center rounded-md border border-[#24242F] bg-[#131319] text-[#A1A1AF] transition-colors duration-150 hover:text-[#F6F4EF] md:hidden"
            >
              {mobileSearchOpen ? <X className="h-4 w-4" /> : <Search className="h-4 w-4" />}
            </button>

            <a
              href="/studio"
              onClick={(e) => {
                e.preventDefault();
                onOpenStudio();
              }}
              className="inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border border-[#2B2B38] bg-[#131319] px-3 text-[13px] font-medium text-[#D8D6D0] transition-colors duration-150 hover:border-[#4A4A5C] hover:text-[#F6F4EF]"
            >
              <Clapperboard className="h-3.5 w-3.5 text-[#E12D39]" />
              <span>制作中心</span>
            </a>
          </div>
        </div>

        {/* 移动端展开搜索条 */}
        {mobileSearchOpen && (
          <div className="border-t border-[#1E1E28] bg-[#0D0D12] px-4 py-2.5 md:hidden">
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#7B7B8A]" />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="输入剧名、题材或分集关键词"
                autoFocus
                className="h-10 w-full rounded-md border border-[#2B2B38] bg-[#14141B] pl-9 pr-9 text-base text-[#F6F4EF] placeholder-[#7B7B8A] outline-none focus:border-[#4A4A5E]"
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

        {/* 移动端与平板端频道导航条 */}
        <div className="flex items-center gap-1 overflow-x-auto border-t border-[#1A1A22] px-4 py-1.5 lg:hidden">
          {categories.map((cat) => {
            const isActive = activeCategory === cat;
            return (
              <button
                key={cat}
                type="button"
                onClick={() => setActiveCategory(cat)}
                className={`relative shrink-0 px-3 py-1.5 text-[13px] font-medium transition-colors duration-150 ${
                  isActive ? "text-[#F6F4EF]" : "text-[#8E8E9E]"
                }`}
              >
                {cat}
                {isActive && <span className="absolute inset-x-3 bottom-0 h-[2px] bg-[#E12D39]" />}
              </button>
            );
          })}
        </div>
      </header>

      {/* 加载与异常态 */}
      {loading && !catalog && (
        <main className="mx-auto max-w-[1440px] px-4 py-12 sm:px-6 lg:px-10">
          <div className="h-[420px] w-full animate-pulse rounded-lg bg-[#121218]" />
          <div className="mt-10 grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
            {Array.from({ length: 12 }).map((_, i) => (
              <div key={i} className="space-y-2.5">
                <div className="aspect-[9/16] w-full animate-pulse rounded-md bg-[#14141B]" />
                <div className="h-4 w-3/4 animate-pulse rounded bg-[#181822]" />
              </div>
            ))}
          </div>
        </main>
      )}

      {error && !catalog && (
        <main className="mx-auto flex max-w-lg flex-col items-center px-6 py-24 text-center">
          <h1 className="text-2xl font-semibold text-[#F6F4EF]">放映厅目录暂时不可用</h1>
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
            首部原创短剧即将上线
          </h1>
          <p className="mt-4 text-[15px] leading-relaxed text-[#A1A1AF]">
            当前尚无已成片的公开剧集。创作者可前往后台制作中心完成分镜拍摄与成片封装，成片将自动上架至此放映主页。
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
          {/* 旗舰放映舞台（首屏全宽剧场构图，专配 9:16 竖屏连续剧三联胶片展台） */}
          {showEditorialLanding && activeFeatured && (
            <section className="border-b border-[#22222C] bg-[#101015]">
              <div className="mx-auto max-w-[1440px] px-4 pb-10 pt-8 sm:px-6 lg:px-10 lg:pb-14 lg:pt-12">
                <div className="grid grid-cols-1 items-center gap-8 lg:grid-cols-12 lg:gap-12">
                  {/* 左侧宽画幅三联 9:16 竖屏电影展台 */}
                  <div className="lg:col-span-6">
                    <div className="flex items-center justify-center gap-3 sm:gap-4">
                      {activeFeatured.preview_posters[1] && (
                        <button
                          type="button"
                          onClick={() =>
                            onWatchDrama(activeFeatured, activeFeatured.episodes[1]?.id)
                          }
                          aria-label={`观看 ${activeFeatured.name} 第 2 集`}
                          className="hidden w-[25%] shrink-0 overflow-hidden rounded-md border border-[#23232E] bg-[#16161E] opacity-55 transition-opacity duration-200 hover:opacity-90 sm:block"
                        >
                          <img
                            src={activeFeatured.preview_posters[1]}
                            alt={`${activeFeatured.name} 分集剧照`}
                            className="aspect-[9/16] w-full object-cover"
                            decoding="async"
                          />
                        </button>
                      )}

                      <button
                        type="button"
                        onClick={() =>
                          onWatchDrama(
                            activeFeatured,
                            featuredProgress?.episodeId ?? activeFeatured.featured_episode_id
                          )
                        }
                        aria-label={`立即播放 ${activeFeatured.name}`}
                        className="group relative w-[68%] max-w-[300px] shrink-0 overflow-hidden rounded-lg border border-[#2E2E3B] bg-[#15151C] shadow-2xl sm:w-[44%] sm:max-w-[290px]"
                      >
                        <img
                          src={activeFeatured.hero_poster_url}
                          alt={activeFeatured.name}
                          className="aspect-[9/16] w-full object-cover transition-transform duration-300 ease-out group-hover:scale-[1.02]"
                          fetchPriority="high"
                          decoding="async"
                        />
                        <span className="absolute inset-0 flex items-center justify-center bg-[#0A0A0D]/20 transition-colors duration-200 group-hover:bg-[#0A0A0D]/35">
                          <span className="flex h-14 w-14 items-center justify-center rounded-full bg-[#0A0A0D]/80 text-[#F6F4EF] transition-transform duration-200 ease-out group-hover:scale-105">
                            <Play className="ml-0.5 h-6 w-6 fill-current" />
                          </span>
                        </span>
                      </button>

                      {activeFeatured.preview_posters[2] && (
                        <button
                          type="button"
                          onClick={() =>
                            onWatchDrama(activeFeatured, activeFeatured.episodes[2]?.id)
                          }
                          aria-label={`观看 ${activeFeatured.name} 第 3 集`}
                          className="hidden w-[25%] shrink-0 overflow-hidden rounded-md border border-[#23232E] bg-[#16161E] opacity-55 transition-opacity duration-200 hover:opacity-90 sm:block"
                        >
                          <img
                            src={activeFeatured.preview_posters[2]}
                            alt={`${activeFeatured.name} 分集剧照`}
                            className="aspect-[9/16] w-full object-cover"
                            decoding="async"
                          />
                        </button>
                      )}
                    </div>
                  </div>

                  {/* 右侧建筑感剧场排版与唯一主行动入口 */}
                  <div className="flex flex-col items-start lg:col-span-6">
                    <h1 className="max-w-xl text-3xl font-semibold leading-[1.12] tracking-[-0.03em] text-[#F6F4EF] sm:text-5xl lg:text-[52px]">
                      {activeFeatured.name}
                    </h1>

                    <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-[#A8A8B6]">
                      {activeFeatured.synopsis}
                    </p>

                    <p className="mt-3 text-[13px] text-[#848494] tabular-nums">
                      {activeFeatured.category} · 已更新 {activeFeatured.episode_count} 集 · 总片长{" "}
                      {formatTotalMinutes(activeFeatured.total_duration_sec)} ·{" "}
                      {activeFeatured.aspect === "landscape" ? "横屏 16:9" : "竖屏 9:16"}
                    </p>

                    <div className="mt-7 flex flex-wrap items-center gap-4">
                      <button
                        type="button"
                        onClick={() =>
                          onWatchDrama(
                            activeFeatured,
                            featuredProgress?.episodeId ?? activeFeatured.featured_episode_id
                          )
                        }
                        className="inline-flex h-12 items-center gap-2.5 rounded-md bg-[#E12D39] px-7 text-[15px] font-medium text-[#F6F4EF] transition-colors duration-150 hover:bg-[#C81E2B]"
                      >
                        <Play className="h-4 w-4 fill-current" />
                        <span>
                          {featuredProgress
                            ? `继续观看第 ${featuredProgress.episodeNum} 集`
                            : "立即播放第 1 集"}
                        </span>
                      </button>
                    </div>

                    {/* 快捷选集跳播条（多集剧集直接点选前 6 集） */}
                    {activeFeatured.episodes.length > 1 && (
                      <div className="mt-8 w-full max-w-lg border-t border-[#22222C] pt-5">
                        <div className="mb-3 flex items-center justify-between text-[13px] text-[#8E8E9E]">
                          <span>分集直达</span>
                          <span className="tabular-nums">全 {activeFeatured.episode_count} 集连播</span>
                        </div>
                        <div className="grid grid-cols-6 gap-2 sm:grid-cols-8">
                          {activeFeatured.episodes.slice(0, 8).map((ep) => {
                            const isResume = featuredProgress?.episodeId === ep.id;
                            return (
                              <button
                                key={ep.id}
                                type="button"
                                onClick={() => onWatchDrama(activeFeatured, ep.id)}
                                className={`h-10 rounded-md border text-[13px] font-medium tabular-nums transition-colors duration-150 ${
                                  isResume
                                    ? "border-[#E12D39] bg-[#E12D39]/15 text-[#F6F4EF]"
                                    : "border-[#262632] bg-[#16161E] text-[#D0CFD9] hover:border-[#48485C] hover:text-[#F6F4EF]"
                                }`}
                              >
                                {ep.episode_num}
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                </div>

                {/* 精选轮播剧目切换轨 */}
                {featuredList.length > 1 && (
                  <div
                    role="tablist"
                    aria-label="精选推荐剧目"
                    className="mt-10 grid grid-cols-2 gap-3 border-t border-[#20202A] pt-5 sm:grid-cols-4"
                  >
                    {featuredList.map((item, idx) => {
                      const active = idx === featuredIndex;
                      return (
                        <button
                          key={item.id}
                          type="button"
                          role="tab"
                          aria-selected={active}
                          onClick={() => setFeaturedIndex(idx)}
                          className={`group border-t-2 pt-3 text-left transition-colors duration-150 ${
                            active
                              ? "border-[#E12D39] text-[#F6F4EF]"
                              : "border-transparent text-[#858594] hover:border-[#3A3A4A] hover:text-[#D5D4DC]"
                          }`}
                        >
                          <div className="truncate text-[14px] font-medium">{item.name}</div>
                          <div className="mt-1 text-[13px] text-[#777786] tabular-nums">
                            {item.category} · {item.episode_count} 集
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            </section>
          )}

          <div className="mx-auto max-w-[1440px] space-y-14 px-4 py-10 sm:px-6 lg:px-10 lg:py-14">
            {/* 继续观看轨（存在本地观影记录时自动浮现） */}
            {showEditorialLanding && validHistory.length > 0 && (
              <section aria-label="继续观看">
                <div className="mb-5 flex items-baseline justify-between gap-4">
                  <h2 className="text-xl font-semibold tracking-[-0.02em] text-[#F6F4EF]">
                    继续观看
                  </h2>
                  <button
                    type="button"
                    onClick={() => {
                      clearWatchHistory();
                      onHistoryCleared();
                    }}
                    className="text-[13px] text-[#8E8E9E] transition-colors duration-150 hover:text-[#F6F4EF]"
                  >
                    清空记录
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
                  {validHistory.slice(0, 6).map(({ entry, drama, ep }) => {
                    const pct =
                      entry.duration > 0
                        ? Math.min(100, Math.max(4, Math.round((entry.currentTime / entry.duration) * 100)))
                        : 8;
                    return (
                      <button
                        key={drama.id}
                        type="button"
                        onClick={() => onWatchDrama(drama, ep.id)}
                        className="group text-left"
                      >
                        <div className="relative overflow-hidden rounded-md border border-[#23232E] bg-[#14141B]">
                          <img
                            src={ep.poster_url}
                            alt={drama.name}
                            loading="lazy"
                            decoding="async"
                            className="aspect-[9/16] w-full object-cover transition-transform duration-200 ease-out group-hover:scale-[1.03]"
                          />
                          <div className="absolute inset-x-0 bottom-0 h-1 bg-[#252530]">
                            <div
                              className="h-full bg-[#E12D39]"
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        </div>
                        <div className="mt-2.5 line-clamp-1 text-[15px] font-medium text-[#F6F4EF] transition-colors duration-150 group-hover:text-[#E12D39]">
                          {drama.name}
                        </div>
                        <div className="mt-0.5 text-[13px] text-[#8E8E9E] tabular-nums">
                          第 {ep.episode_num} 集 · 已看 {pct}%
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            )}

            {/* 连载精选长剧场（多集连续剧专区） */}
            {showEditorialLanding && serializedDramas.length > 1 && (
              <section aria-label="热门连载剧场">
                <div className="mb-6 flex items-baseline justify-between gap-4 border-b border-[#1E1E28] pb-3.5">
                  <h2 className="text-xl font-semibold tracking-[-0.02em] text-[#F6F4EF]">
                    热门连载剧场
                  </h2>
                  <span className="text-[13px] text-[#848494] tabular-nums">
                    多集自动连播
                  </span>
                </div>

                <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
                  {serializedDramas.slice(0, 4).map((drama) => (
                    <button
                      key={drama.id}
                      type="button"
                      onClick={() =>
                        onWatchDrama(
                          drama,
                          getDramaProgress(history, drama.id)?.episodeId ?? drama.featured_episode_id
                        )
                      }
                      className="group flex gap-4 text-left"
                    >
                      <div className="relative w-24 shrink-0 overflow-hidden rounded-md border border-[#24242F] bg-[#14141B] sm:w-28">
                        <img
                          src={drama.poster_url}
                          alt={drama.name}
                          loading="lazy"
                          decoding="async"
                          className="aspect-[9/16] w-full object-cover transition-transform duration-200 ease-out group-hover:scale-[1.03]"
                        />
                      </div>
                      <div className="flex min-w-0 flex-1 flex-col justify-between py-0.5">
                        <div>
                          <h3 className="line-clamp-2 text-[15px] font-semibold leading-snug text-[#F6F4EF] transition-colors duration-150 group-hover:text-[#E12D39]">
                            {drama.name}
                          </h3>
                          <p className="mt-2 line-clamp-3 text-[13px] leading-relaxed text-[#9292A2]">
                            {drama.synopsis}
                          </p>
                        </div>
                        <p className="mt-3 text-[13px] text-[#D8A85A] tabular-nums">
                          全 {drama.episode_count} 集 · {drama.category}
                        </p>
                      </div>
                    </button>
                  ))}
                </div>
              </section>
            )}

            {/* 全部剧单海报墙 */}
            <section aria-label="全部放映剧单">
              <div className="mb-6 flex flex-wrap items-baseline justify-between gap-3 border-b border-[#1E1E28] pb-3.5">
                <h2 className="text-xl font-semibold tracking-[-0.02em] text-[#F6F4EF]">
                  {query.trim()
                    ? `搜索结果`
                    : activeCategory === "全部"
                    ? "全部正在热映"
                    : activeCategory}
                </h2>
                <span className="text-[13px] text-[#848494] tabular-nums">
                  共 {filteredDramas.length} 部作品
                </span>
              </div>

              {filteredDramas.length === 0 ? (
                <div className="py-16 text-center">
                  <p className="text-[15px] text-[#9A9AA8]">未找到匹配的短剧作品</p>
                  <button
                    type="button"
                    onClick={() => {
                      setActiveCategory("全部");
                      setQuery("");
                    }}
                    className="mt-4 text-[13px] font-medium text-[#E12D39] hover:underline"
                  >
                    查看全部上映作品
                  </button>
                </div>
              ) : (
                <div className="grid grid-cols-2 gap-x-4 gap-y-7 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">
                  {filteredDramas.map((drama) => (
                    <button
                      key={drama.id}
                      type="button"
                      onClick={() =>
                        onWatchDrama(
                          drama,
                          getDramaProgress(history, drama.id)?.episodeId ?? drama.featured_episode_id
                        )
                      }
                      className="group text-left"
                    >
                      <div className="relative overflow-hidden rounded-md border border-[#22222C] bg-[#13131A]">
                        <img
                          src={drama.poster_url}
                          alt={drama.name}
                          loading="lazy"
                          decoding="async"
                          className="aspect-[9/16] w-full object-cover transition-transform duration-200 ease-out group-hover:scale-[1.03]"
                        />
                        <div className="pointer-events-none absolute inset-0 flex items-center justify-center bg-[#0A0A0D]/0 opacity-0 transition-opacity duration-200 group-hover:bg-[#0A0A0D]/35 group-hover:opacity-100">
                          <span className="flex h-11 w-11 items-center justify-center rounded-full bg-[#0A0A0D]/85 text-[#F6F4EF]">
                            <Play className="ml-0.5 h-5 w-5 fill-current" />
                          </span>
                        </div>
                      </div>
                      <h3 className="mt-2.5 line-clamp-2 text-[15px] font-medium leading-snug text-[#F6F4EF] transition-colors duration-150 group-hover:text-[#E12D39]">
                        {drama.name}
                      </h3>
                      <p className="mt-1 text-[13px] text-[#848494] tabular-nums">
                        {drama.episode_count > 1
                          ? `更新至 ${drama.episode_count} 集`
                          : formatTotalMinutes(drama.total_duration_sec)}{" "}
                        · {drama.category}
                      </p>
                    </button>
                  ))}
                </div>
              )}
            </section>
          </div>
        </main>
      )}

      {/* 极简页脚 */}
      <footer className="mt-8 border-t border-[#1E1E28] bg-[#0B0B0F]">
        <div className="mx-auto flex max-w-[1440px] flex-col items-start justify-between gap-4 px-4 py-8 sm:flex-row sm:items-center sm:px-6 lg:px-10">
          <div className="flex items-center gap-2.5 text-[13px] text-[#8E8E9E]">
            <BrandApertureMark />
            <span className="font-medium text-[#D8D6D0]">原帧影院</span>
            <span className="tabular-nums">
              {catalog ? `共 ${catalog.total_dramas} 部原创短剧 · ${catalog.total_episodes} 集在线放映` : "原创 AI 短剧放映平台"}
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
            创作者制作中心
          </a>
        </div>
      </footer>
    </div>
  );
}
