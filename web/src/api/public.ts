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

export async function fetchPublicCatalog(): Promise<PublicCatalog> {
  const res = await fetch("/api/public/catalog", {
    headers: { Accept: "application/json" },
  });
  if (!res.ok) {
    throw new Error(`加载放映目录失败 (${res.status})`);
  }
  return (await res.json()) as PublicCatalog;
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
