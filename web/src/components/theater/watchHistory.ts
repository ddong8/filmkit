export interface WatchProgressEntry {
  dramaId: string;
  dramaSlug: string;
  dramaName: string;
  episodeId: string;
  episodeNum: number;
  isCompilation?: boolean;
  episodeTitle: string;
  posterUrl: string;
  currentTime: number;
  duration: number;
  updatedAt: number;
}

const STORAGE_KEY = "filmkit_theater_history_v1";
const MAX_ITEMS = 12;

export function loadWatchHistory(): WatchProgressEntry[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((item): item is WatchProgressEntry => {
        if (!item || typeof item !== "object") return false;
        const rec = item as Record<string, unknown>;
        return typeof rec.dramaId === "string" && typeof rec.episodeId === "string";
      })
      .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
      .slice(0, MAX_ITEMS);
  } catch {
    return [];
  }
}

export function saveWatchProgress(entry: WatchProgressEntry): WatchProgressEntry[] {
  const list = loadWatchHistory().filter((item) => item.dramaId !== entry.dramaId);
  const next = [entry, ...list].slice(0, MAX_ITEMS);
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
  } catch {
    // 忽略隐私模式下 localStorage 配额错误
  }
  return next;
}

export function clearWatchHistory(): void {
  try {
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    // ignore
  }
}

export function getDramaProgress(
  history: WatchProgressEntry[],
  dramaId: string
): WatchProgressEntry | undefined {
  return history.find((item) => item.dramaId === dramaId);
}
