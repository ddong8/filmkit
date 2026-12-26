export interface PublicEpisode {
  id: string;
  slug: string;
  episode_num: number;
  is_compilation?: boolean;
  badge_label?: string;
  title: string;
  aspect: string;
  duration_sec: number;
  width: number;
  height: number;
  updated_at: number;
  poster_url: string;
  hero_poster_url: string;
  backdrop_url: string;
  play_url: string;
  hd_url: string;
  hls_url: string;
  views_count?: number;
  unique_viewers?: number;
  completion_rate?: number;
}

export interface PublicDrama {
  id: string;
  slug: string;
  name: string;
  category: string;
  aspect: string;
  synopsis: string;
  episode_count: number;
  total_duration_sec: number;
  updated_at: number;
  featured_episode_id: string;
  poster_url: string;
  hero_poster_url: string;
  backdrop_url: string;
  preview_posters: string[];
  episodes: PublicEpisode[];
  views_count?: number;
  unique_viewers?: number;
  completion_rate?: number;
  hot_score?: number;
}

export interface PublicCatalog {
  brand: string;
  total_dramas: number;
  total_episodes: number;
  total_views?: number;
  categories: string[];
  featured_ids: string[];
  dramas: PublicDrama[];
}

const CATALOG_CACHE_KEY = "filmkit_public_catalog_cache_v1";

export function readCachedPublicCatalog(): PublicCatalog | null {
  try {
    const raw = window.localStorage.getItem(CATALOG_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PublicCatalog;
    if (parsed && Array.isArray(parsed.dramas)) {
      return parsed;
    }
  } catch {
    // 忽略私密模式或损坏缓存
  }
  return null;
}

function writeCachedPublicCatalog(data: PublicCatalog): void {
  try {
    window.localStorage.setItem(CATALOG_CACHE_KEY, JSON.stringify(data));
  } catch {
    // 忽略配额限制
  }
}

export async function fetchPublicCatalog(): Promise<PublicCatalog> {
  const retryDelays = [600, 1400, 2600];
  let lastErr: Error = new Error("加载放映目录失败");

  for (let attempt = 0; attempt <= retryDelays.length; attempt++) {
    const ctrl = new AbortController();
    const timer = window.setTimeout(() => ctrl.abort(), 14000);
    try {
      const res = await fetch("/api/public/catalog", {
        headers: { Accept: "application/json" },
        signal: ctrl.signal,
      });
      if (res.ok) {
        const data = (await res.json()) as PublicCatalog;
        writeCachedPublicCatalog(data);
        return data;
      }
      const retryable = res.status === 429 || res.status === 502 || res.status === 503 || res.status === 504;
      lastErr = new Error(`加载放映目录失败 (${res.status})`);
      if (!retryable || attempt === retryDelays.length) {
        throw lastErr;
      }
    } catch (err) {
      lastErr = err instanceof Error ? err : new Error("网络波动，加载放映目录失败");
      if (attempt === retryDelays.length) {
        throw lastErr;
      }
    } finally {
      window.clearTimeout(timer);
    }
    await new Promise((r) => window.setTimeout(r, retryDelays[attempt]));
  }
  throw lastErr;
}

export function formatDuration(sec: number): string {
  const s = Math.max(0, Math.floor(Number.isFinite(sec) ? sec : 0));
  const mins = Math.floor(s / 60);
  const rem = s % 60;
  return `${String(mins).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
}

export function formatTotalMinutes(sec: number): string {
  const total = Math.max(0, Math.round(Number.isFinite(sec) ? sec : 0));
  if (total < 60) return `${total} 秒`;
  const mins = Math.floor(total / 60);
  const rem = total % 60;
  return rem >= 20 ? `${mins} 分 ${rem} 秒` : `${mins} 分钟`;
}

export function formatViewCount(count?: number): string {
  const n = Math.max(0, Math.floor(Number(count || 0)));
  if (n >= 10000) {
    return `${(n / 10000).toFixed(n >= 100000 ? 0 : 1)}万次观看`;
  }
  return `${n}次观看`;
}

const ANON_VISITOR_KEY = "filmkit_anon_visitor_v1";

export function getAnonVisitorId(): string {
  try {
    let vid = window.localStorage.getItem(ANON_VISITOR_KEY);
    if (vid && vid.length >= 8) return vid;
    const rand =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? crypto.randomUUID().replace(/-/g, "")
        : `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
    vid = `v_${rand.slice(0, 20)}`;
    window.localStorage.setItem(ANON_VISITOR_KEY, vid);
    return vid;
  } catch {
    return "";
  }
}

export function reportEpisodeView(eid: string): void {
  if (!eid) return;
  const body = JSON.stringify({
    visitor_id: getAnonVisitorId(),
    referrer: typeof document !== "undefined" ? (document.referrer || "").slice(0, 180) : "",
  });
  const url = `/api/public/episodes/${encodeURIComponent(eid)}/view`;
  try {
    void fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    }).catch(() => {});
  } catch {
    // 静默忽略统计网络异常，绝不干扰观影
  }
}

export function reportEpisodeProgress(
  eid: string,
  payload: { watched_sec: number; duration_sec: number; pct?: number; continued_next?: boolean },
  useBeacon = false
): void {
  if (!eid) return;
  const body = JSON.stringify({
    visitor_id: getAnonVisitorId(),
    watched_sec: Math.max(0, Number(payload.watched_sec || 0)),
    duration_sec: Math.max(0, Number(payload.duration_sec || 0)),
    pct: payload.pct !== undefined ? Math.max(0, Math.min(100, Number(payload.pct))) : undefined,
    continued_next: Boolean(payload.continued_next),
  });
  const url = `/api/public/episodes/${encodeURIComponent(eid)}/progress`;
  try {
    if (useBeacon && typeof navigator !== "undefined" && typeof navigator.sendBeacon === "function") {
      const blob = new Blob([body], { type: "application/json" });
      if (navigator.sendBeacon(url, blob)) return;
    }
    void fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    }).catch(() => {});
  } catch {
    // 静默忽略
  }
}
