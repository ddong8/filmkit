type Interval = [start: number, end: number];

// 同一集切换媒体源会重建 video。只累计片中真正播放过的时间区间，回看重叠部分只算一次。
export function createPlayedTracker() {
  let covered: Interval[] = [];
  return (video: HTMLVideoElement): number => {
    const limit = Number.isFinite(video.duration) && video.duration > 0 ? video.duration : Infinity;
    const played = video.played;
    const ranges = covered.slice();
    for (let i = 0; i < played.length; i++) {
      const start = Math.max(0, played.start(i));
      const end = Math.min(limit, played.end(i));
      if (Number.isFinite(start) && Number.isFinite(end) && end > start) ranges.push([start, end]);
    }
    ranges.sort((a, b) => a[0] - b[0]);
    covered = [];
    for (const [start, end] of ranges) {
      const last = covered.at(-1);
      if (last && start <= last[1]) last[1] = Math.max(last[1], end);
      else covered.push([start, end]);
    }
    return covered.reduce((sum, [start, end]) => sum + Math.max(0, Math.min(end, limit) - start), 0);
  };
}

export function playedSeconds(video: HTMLVideoElement): number {
  return createPlayedTracker()(video);
}

type Progress = {
  watched_sec: number;
  duration_sec: number;
  pct: number;
  continued_next: boolean;
};

export function createPlaybackReporter(report: (progress: Progress, beacon: boolean) => void) {
  const sample = createPlayedTracker();
  let seconds = 0;
  let length = 0;
  let sentSeconds = 0;
  let sentPct = 0;
  let continued = false;

  function flush(beacon = false, manualNext = false) {
    if (length <= 0 || seconds <= 0) return;
    const pct = Math.min(100, (seconds / length) * 100);
    if (seconds <= sentSeconds && pct <= sentPct && (!manualNext || continued)) return;
    continued ||= manualNext;
    sentSeconds = seconds;
    sentPct = pct;
    report({ watched_sec: seconds, duration_sec: length, pct, continued_next: continued }, beacon);
  }

  function update(video: HTMLVideoElement) {
    const watched = sample(video);
    if (!Number.isFinite(video.duration) || video.duration <= 0) return;
    length = video.duration;
    seconds = watched;
    const pct = (seconds / length) * 100;
    // 暂停或退场会单独补报。一次穿过多个阈值时只发一条。
    if ([3, 30].some((mark) => sentSeconds < mark && seconds >= mark)
        || [25, 50, 75, 95].some((mark) => sentPct < mark && pct >= mark)) {
      flush();
    }
  }
  return { update, flush };
}
