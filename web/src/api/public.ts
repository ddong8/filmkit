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
}

export interface PublicCatalog {
  brand: string;
  total_dramas: number;
  total_episodes: number;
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
