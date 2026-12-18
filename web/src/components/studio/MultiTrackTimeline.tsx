import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Film,
  Music,
  Pause,
  Play,
  RefreshCw,
  Save,
  Scissors,
  SkipBack,
  SkipForward,
  Type,
  Volume2,
  Zap,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import {
  studioApi,
  type EpisodeTimelineData,
  type TimelineClip,
} from "../../api/studio";
import { AdaptiveVideo } from "./AdaptiveVideo";

interface Props {
  episodeId: string;
  onUnauthorized: () => void;
  onChanged: () => Promise<void>;
}

function fmtTimecode(sec: number): string {
  const s = Math.max(0, sec);
  const mm = Math.floor(s / 60);
  const ss = Math.floor(s % 60);
  const cs = Math.floor((s - Math.floor(s)) * 100);
  return `${String(mm).padStart(2, "0")}:${String(ss).padStart(2, "0")}.${String(cs).padStart(2, "0")}`;
}

export function MultiTrackTimeline({ episodeId, onUnauthorized, onChanged }: Props) {
  const [data, setData] = useState<EpisodeTimelineData | null>(null);
  const [clips, setClips] = useState<TimelineClip[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [repacking, setRepacking] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const [pxPerSec, setPxPerSec] = useState(72);
  const [playhead, setPlayhead] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [selectedShotId, setSelectedShotId] = useState<string | null>(null);
  const [videoBust, setVideoBust] = useState(() => Date.now());

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const loadTimeline = useCallback(async () => {
    setLoading(true);
    try {
      const res = await studioApi.getEpisodeTimeline(episodeId);
      setData(res);
      setClips(res.clips);
      setDirty(false);
      setSelectedShotId((prev) =>
        prev && res.clips.some((c) => c.shot_id === prev)
          ? prev
          : res.clips[0]?.shot_id || null
      );
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "加载多轨时间轴失败", ok: false });
    } finally {
      setLoading(false);
    }
  }, [episodeId, onUnauthorized]);

  useEffect(() => {
    loadTimeline();
  }, [loadTimeline]);

  // 根据当前 clips 实时重算每镜起点与总时长（拖拽裁切/换序零延迟）
  const layoutClips = useMemo(() => {
    let cursor = 0;
    return clips.map((c, idx) => {
      const dur = Math.max(0.4, c.has_clip ? c.orig_duration - c.trim_start - c.trim_end : c.duration);
      const item = { ...c, sort_order: idx + 1, start: cursor, duration: dur };
      cursor += dur;
      return item;
    });
  }, [clips]);

  const totalDuration = useMemo(
    () => layoutClips.reduce((acc, c) => acc + c.duration, 0),
    [layoutClips]
  );

  const selectedClip = useMemo(
    () => layoutClips.find((c) => c.shot_id === selectedShotId) || layoutClips[0] || null,
    [layoutClips, selectedShotId]
  );

  const trackWidth = Math.max(640, Math.ceil(totalDuration * pxPerSec) + 80);

  const previewSrc = useMemo(() => {
    if (data?.has_video && data.video_url) {
      return `${data.video_url}?t=${videoBust}`;
    }
    if (selectedClip?.has_clip && selectedClip.media_url) {
      return selectedClip.media_url;
    }
    return "";
  }, [data, selectedClip, videoBust]);

  const previewHlsUrl = useMemo(() => {
    if (data?.has_video && data.hls_url) {
      return `${data.hls_url}?t=${videoBust}`;
    }
    return undefined;
  }, [data, videoBust]);

  const seekTo = useCallback(
    (t: number) => {
      const clamped = Math.max(0, Math.min(totalDuration || 0, t));
      setPlayhead(clamped);
      const v = videoRef.current;
      if (v && data?.has_video) {
        try {
          v.currentTime = clamped;
        } catch {
          // ignore unready seek
        }
      }
      const hit = layoutClips.find((c) => clamped >= c.start && clamped < c.start + c.duration);
      if (hit) setSelectedShotId(hit.shot_id);
    },
    [totalDuration, data?.has_video, layoutClips]
  );

  const togglePlay = () => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
      setPlaying(true);
    } else {
      v.pause();
      setPlaying(false);
    }
  };

  const updateClipField = (shotId: string, patch: Partial<TimelineClip>) => {
    setClips((prev) =>
      prev.map((c) => {
        if (c.shot_id !== shotId) return c;
        const next = { ...c, ...patch };
        if (next.has_clip) {
          const maxTrim = Math.max(0, next.orig_duration - 0.5);
          next.trim_start = Math.max(0, Math.min(maxTrim, Number(next.trim_start) || 0));
          next.trim_end = Math.max(
            0,
            Math.min(Math.max(0, maxTrim - next.trim_start), Number(next.trim_end) || 0)
          );
        }
        return next;
      })
    );
    setDirty(true);
  };

  const moveClip = (shotId: string, delta: -1 | 1) => {
    setClips((prev) => {
      const idx = prev.findIndex((c) => c.shot_id === shotId);
      const dst = idx + delta;
      if (idx < 0 || dst < 0 || dst >= prev.length) return prev;
      const copy = [...prev];
      const [moved] = copy.splice(idx, 1);
      copy.splice(dst, 0, moved);
      return copy;
    });
    setDirty(true);
  };

  // 左右手柄拖拽裁切（鼠标 + 触屏 Pointer Events）
  const startTrimDrag = (
    e: React.PointerEvent,
    clip: TimelineClip,
    edge: "left" | "right"
  ) => {
    e.stopPropagation();
    const startX = e.clientX;
    const initTs = clip.trim_start;
    const initTe = clip.trim_end;
    const initDur = clip.duration;

    const onMove = (ev: PointerEvent) => {
      const dt = (ev.clientX - startX) / pxPerSec;
      if (clip.has_clip) {
        if (edge === "left") {
          const nextTs = Math.round(Math.max(0, initTs + dt) * 20) / 20;
          updateClipField(clip.shot_id, { trim_start: nextTs });
        } else {
          const nextTe = Math.round(Math.max(0, initTe - dt) * 20) / 20;
          updateClipField(clip.shot_id, { trim_end: nextTe });
        }
      } else if (edge === "right") {
        const nextDur = Math.round(Math.max(0.8, Math.min(12, initDur + dt)) * 20) / 20;
        updateClipField(clip.shot_id, { duration: nextDur });
      }
    };
    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  const handleSave = async (withRepack: boolean) => {
    setSaving(true);
    if (withRepack) setRepacking(true);
    setNotice(null);
    try {
      await studioApi.applyEpisodeTimeline(episodeId, {
        clips: layoutClips.map((c) => ({
          shot_id: c.shot_id,
          trim_start: Number(c.trim_start.toFixed(2)),
          trim_end: Number(c.trim_end.toFixed(2)),
          duration: Number(c.duration.toFixed(2)),
          subtitle: c.subtitle,
          transition: c.transition,
          sfx: c.sfx,
        })),
        shot_order: layoutClips.map((c) => c.shot_id),
      });
      setDirty(false);
      if (withRepack) {
        const r = await studioApi.fastRepackEpisode(episodeId);
        setVideoBust(Date.now());
        setNotice({
          text: `时间轴已保存并秒级快封完成（${r.elapsed_sec}s，复用 ${r.reused_segments} 镜缓存 / 编码 ${r.encoded_segments} 镜）`,
          ok: true,
        });
      } else {
        setNotice({ text: "多轨时间轴修改已保存", ok: true });
      }
      await loadTimeline();
      await onChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存时间轴失败", ok: false });
    } finally {
      setSaving(false);
      setRepacking(false);
    }
  };

  const allHaveClips = layoutClips.length > 0 && layoutClips.every((c) => c.has_clip);

  // 时间标尺刻度（每 1s 或 2s）
  const rulerStep = pxPerSec >= 65 ? 1 : 2;
  const rulerTicks = useMemo(() => {
    const out: number[] = [];
    const maxT = Math.ceil(totalDuration) + 1;
    for (let t = 0; t <= maxT; t += rulerStep) out.push(t);
    return out;
  }, [totalDuration, rulerStep]);

  if (loading && !data) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-6 text-center text-xs text-slate-400">
        正在提取各镜画轨缩略图与真实音频波形…
      </div>
    );
  }

  return (
    <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900/80 p-3">
      {/* 顶栏：监视器 + 选中镜头精修检查器 */}
      <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 lg:grid-cols-12">
        <div className="flex flex-col justify-between rounded-lg border border-slate-800 bg-slate-950 p-2.5 lg:col-span-5">
          <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded bg-black">
            {previewSrc ? (
              <AdaptiveVideo
                ref={videoRef}
                key={`${previewHlsUrl || ""}|${previewSrc}`}
                hlsUrl={previewHlsUrl}
                fallbackSrc={previewSrc}
                playsInline
                onTimeUpdate={(e) => {
                  if (data?.has_video) setPlayhead(e.currentTarget.currentTime);
                }}
                onEnded={() => setPlaying(false)}
                className="max-h-60 w-full object-contain"
              />
            ) : (
              <div className="text-xs text-slate-500">尚未生成动态视频成片，选中已出视频的镜头可预览单镜</div>
            )}
          </div>

          <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  const prev = [...layoutClips].reverse().find((c) => c.start < playhead - 0.15);
                  seekTo(prev ? prev.start : 0);
                }}
                className="rounded border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:border-blue-500"
                title="上一镜切点"
              >
                <SkipBack className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                disabled={!previewSrc}
                onClick={togglePlay}
                className="inline-flex items-center gap-1 rounded bg-blue-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-blue-500 disabled:opacity-40"
              >
                {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
                {playing ? "暂停" : "播放"}
              </button>
              <button
                type="button"
                onClick={() => {
                  const nxt = layoutClips.find((c) => c.start > playhead + 0.15);
                  seekTo(nxt ? nxt.start : totalDuration);
                }}
                className="rounded border border-slate-700 bg-slate-900 p-1.5 text-slate-300 hover:border-blue-500"
                title="下一镜切点"
              >
                <SkipForward className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="font-mono text-[11px] text-slate-300">
              {fmtTimecode(playhead)} / {fmtTimecode(totalDuration)}
            </div>
          </div>
        </div>

        {/* 右侧：选中镜头精修面板 */}
        <div className="flex flex-col justify-between rounded-lg border border-slate-800 bg-slate-950 p-3 lg:col-span-7">
          {selectedClip ? (
            <div className="space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800 pb-2">
                <div className="flex items-center gap-2 font-medium text-slate-100">
                  <Film className="h-4 w-4 text-blue-400" />
                  <span>镜 #{selectedClip.sort_order}</span>
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[11px] text-slate-300">
                    {selectedClip.start.toFixed(2)}s · {selectedClip.duration.toFixed(2)}s
                  </span>
                  {selectedClip.engine_override && (
                    <span className="rounded bg-blue-950/70 px-1.5 py-0.5 text-[10px] text-blue-300">
                      {selectedClip.engine_override}
                    </span>
                  )}
                </div>
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    disabled={selectedClip.sort_order <= 1}
                    onClick={() => moveClip(selectedClip.shot_id, -1)}
                    className="inline-flex items-center gap-0.5 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-35"
                  >
                    <ArrowLeft className="h-3 w-3" /> 左移
                  </button>
                  <button
                    type="button"
                    disabled={selectedClip.sort_order >= layoutClips.length}
                    onClick={() => moveClip(selectedClip.shot_id, 1)}
                    className="inline-flex items-center gap-0.5 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-200 hover:border-blue-500 disabled:opacity-35"
                  >
                    右移 <ArrowRight className="h-3 w-3" />
                  </button>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 [&>*]:min-w-0 sm:grid-cols-4">
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">裁头(秒)</label>
                  <input
                    type="number"
                    step={0.05}
                    min={0}
                    max={Math.max(0, selectedClip.orig_duration - 0.5)}
                    value={selectedClip.trim_start}
                    onChange={(e) =>
                      updateClipField(selectedClip.shot_id, { trim_start: Number(e.target.value) || 0 })
                    }
                    className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">裁尾(秒)</label>
                  <input
                    type="number"
                    step={0.05}
                    min={0}
                    max={Math.max(0, selectedClip.orig_duration - 0.5)}
                    value={selectedClip.trim_end}
                    onChange={(e) =>
                      updateClipField(selectedClip.shot_id, { trim_end: Number(e.target.value) || 0 })
                    }
                    className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">入镜转场</label>
                  <select
                    value={selectedClip.transition || ""}
                    onChange={(e) => updateClipField(selectedClip.shot_id, { transition: e.target.value })}
                    className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                  >
                    <option value="">跟随全集</option>
                    <option value="cut">硬切 cut</option>
                    <option value="dissolve">叠化 dissolve</option>
                    <option value="fade">淡入淡出 fade</option>
                    <option value="dip_black">黑场过渡 dip_black</option>
                    <option value="flash">闪白 flash</option>
                    <option value="whip_flash">甩镜闪切 whip_flash</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-[11px] text-slate-400">点状 SFX 音效</label>
                  <input
                    value={selectedClip.sfx}
                    onChange={(e) => updateClipField(selectedClip.shot_id, { sfx: e.target.value })}
                    placeholder="whoosh / impact / boom"
                    className="w-full rounded border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-100"
                  />
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11px] text-slate-400">
                  字幕文案（留空则沿用台词：{selectedClip.dialogue || "无对白"}）
                </label>
                <input
                  value={selectedClip.subtitle}
                  onChange={(e) => updateClipField(selectedClip.shot_id, { subtitle: e.target.value })}
                  placeholder="直接输入或修改本镜字幕…"
                  className="w-full rounded border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 outline-none focus:border-blue-500"
                />
              </div>
            </div>
          ) : (
            <div className="text-xs text-slate-500">点击下方任意分镜片段以精修裁切、转场、音效或字幕</div>
          )}

          {/* 工具条：缩放 + 保存 + 秒级快封 */}
          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2.5">
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <button
                type="button"
                onClick={() => setPxPerSec((p) => Math.max(36, p - 16))}
                className="rounded border border-slate-700 bg-slate-900 p-1 text-slate-300 hover:border-blue-500"
                title="缩小时间轴"
              >
                <ZoomOut className="h-3.5 w-3.5" />
              </button>
              <span className="w-14 text-center font-mono text-[11px]">{pxPerSec}px/s</span>
              <button
                type="button"
                onClick={() => setPxPerSec((p) => Math.min(140, p + 16))}
                className="rounded border border-slate-700 bg-slate-900 p-1 text-slate-300 hover:border-blue-500"
                title="放大时间轴"
              >
                <ZoomIn className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={loadTimeline}
                className="ml-1 inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:border-blue-500"
              >
                <RefreshCw className="h-3 w-3" /> 刷新
              </button>
              {data && data.bpm > 0 && (
                <span className="rounded bg-amber-950/60 px-2 py-0.5 text-[11px] text-amber-300">
                  节拍标尺 {data.bpm} BPM
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={saving || !dirty}
                onClick={() => handleSave(false)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-100 hover:border-blue-500 disabled:opacity-45"
              >
                <Save className="h-3.5 w-3.5" />
                {saving && !repacking ? "保存中…" : dirty ? "保存修改*" : "已保存"}
              </button>
              <button
                type="button"
                disabled={saving || repacking || !allHaveClips}
                onClick={() => handleSave(true)}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-45"
                title="保存所有时间轴裁切/换序/字幕改动并立即执行秒级快封刷新监视器"
              >
                <Zap className="h-3.5 w-3.5" />
                {repacking ? "快封中…" : "保存并秒级快封"}
              </button>
            </div>
          </div>
        </div>
      </div>

      {notice && (
        <div
          className={`rounded-lg border px-3 py-2 text-xs ${
            notice.ok
              ? "border-emerald-800/80 bg-emerald-950/50 text-emerald-200"
              : "border-rose-800/80 bg-rose-950/50 text-rose-200"
          }`}
        >
          {notice.text}
        </div>
      )}

      {/* 底部多轨可视化画布（横向滚动隔离，不撑爆移动端） */}
      <div className="flex overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
        {/* 左侧固定轨道头 */}
        <div className="w-20 shrink-0 border-r border-slate-800 bg-slate-900/90 text-[11px] text-slate-400 sm:w-24">
          <div className="flex h-7 items-center border-b border-slate-800 px-2 font-medium text-slate-300">
            标尺/拍点
          </div>
          <div className="flex h-16 items-center gap-1 border-b border-slate-800 px-2">
            <Film className="h-3.5 w-3.5 shrink-0 text-blue-400" />
            <span className="truncate">视频画轨</span>
          </div>
          <div className="flex h-12 items-center gap-1 border-b border-slate-800 px-2">
            <Volume2 className="h-3.5 w-3.5 shrink-0 text-emerald-400" />
            <span className="truncate">人声波形</span>
          </div>
          <div className="flex h-10 items-center gap-1 border-b border-slate-800 px-2">
            <Type className="h-3.5 w-3.5 shrink-0 text-amber-400" />
            <span className="truncate">字幕轨</span>
          </div>
          <div className="flex h-11 items-center gap-1 px-2">
            <Music className="h-3.5 w-3.5 shrink-0 text-cyan-400" />
            <span className="truncate">BGM/SFX</span>
          </div>
        </div>

        {/* 右侧可滚动多轨时间轴 */}
        <div ref={scrollRef} className="min-w-0 flex-1 overflow-x-auto">
          <div className="relative select-none" style={{ width: `${trackWidth}px` }}>
            {/* 全局红色播放头指针 */}
            <div
              className="pointer-events-none absolute bottom-0 top-0 z-30 w-0.5 bg-rose-500"
              style={{ left: `${playhead * pxPerSec}px` }}
            >
              <div className="h-2.5 w-2.5 -translate-x-1 rounded-b bg-rose-500" />
            </div>

            {/* 全局 BPM 拍点金色参考线 */}
            {data && data.bpm > 0 && (
              <div className="pointer-events-none absolute inset-0 z-10">
                {data.beats.map((bt, bi) => (
                  <div
                    key={bi}
                    className={`absolute bottom-0 top-7 w-px ${
                      bi % 4 === 0 ? "bg-amber-500/30" : "bg-amber-500/12"
                    }`}
                    style={{ left: `${bt * pxPerSec}px` }}
                  />
                ))}
              </div>
            )}

            {/* Track 0: 时间标尺（点击任意位置跳转播放头） */}
            <div
              onClick={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                seekTo((e.clientX - rect.left) / pxPerSec);
              }}
              className="relative h-7 cursor-pointer border-b border-slate-800 bg-slate-900/60"
            >
              {rulerTicks.map((t) => (
                <div
                  key={t}
                  className="absolute top-0 flex h-full flex-col justify-between border-l border-slate-700/80 pl-1 font-mono text-[10px] text-slate-400"
                  style={{ left: `${t * pxPerSec}px` }}
                >
                  <span>{t}s</span>
                </div>
              ))}
            </div>

            {/* Track 1: 视频画轨（带真实胶片条缩略图与左右拖拽裁切手柄） */}
            <div className="relative h-16 border-b border-slate-800 bg-slate-950/90">
              {layoutClips.map((c) => {
                const w = Math.max(24, c.duration * pxPerSec);
                const left = c.start * pxPerSec;
                const selected = selectedClip?.shot_id === c.shot_id;
                return (
                  <div
                    key={c.shot_id}
                    onClick={() => {
                      setSelectedShotId(c.shot_id);
                      seekTo(c.start);
                    }}
                    style={{ left: `${left}px`, width: `${w}px` }}
                    className={`group absolute bottom-1 top-1 z-20 cursor-pointer overflow-hidden rounded border transition ${
                      selected
                        ? "border-blue-400 ring-1 ring-blue-400/70"
                        : "border-slate-700 hover:border-slate-500"
                    } bg-slate-900`}
                  >
                    {c.filmstrip_url && (
                      <div
                        className="absolute inset-0 bg-cover bg-center opacity-65"
                        style={{ backgroundImage: `url(${c.filmstrip_url})` }}
                      />
                    )}
                    <div className="relative z-10 flex h-full flex-col justify-between bg-slate-950/35 px-2 py-1">
                      <div className="flex items-center justify-between gap-1 text-[10px]">
                        <span className="rounded bg-slate-950/85 px-1 font-semibold text-white">
                          #{c.sort_order}
                        </span>
                        <span className="truncate rounded bg-slate-950/80 px-1 font-mono text-slate-200">
                          {c.duration.toFixed(1)}s
                        </span>
                      </div>
                      <div className="flex items-center justify-between gap-1 text-[10px] text-slate-200">
                        {(c.trim_start > 0 || c.trim_end > 0) && (
                          <span className="inline-flex items-center gap-0.5 rounded bg-amber-950/90 px-1 text-amber-300">
                            <Scissors className="h-2.5 w-2.5" />
                            -{c.trim_start.toFixed(1)}/-{c.trim_end.toFixed(1)}
                          </span>
                        )}
                        {c.transition && (
                          <span className="ml-auto rounded bg-blue-950/85 px-1 text-blue-200">
                            {c.transition}
                          </span>
                        )}
                      </div>
                    </div>

                    {/* 左裁切手柄 */}
                    <div
                      onPointerDown={(e) => startTrimDrag(e, c, "left")}
                      title="向左/向右拖拽裁剪片头"
                      className="absolute bottom-0 left-0 top-0 z-20 w-2 cursor-ew-resize bg-blue-500/0 hover:bg-blue-400/80"
                    />
                    {/* 右裁切手柄 */}
                    <div
                      onPointerDown={(e) => startTrimDrag(e, c, "right")}
                      title="向左/向右拖拽裁剪片尾"
                      className="absolute bottom-0 right-0 top-0 z-20 w-2 cursor-ew-resize bg-blue-500/0 hover:bg-blue-400/80"
                    />
                  </div>
                );
              })}
            </div>

            {/* Track 2: 真实人声波形轨 */}
            <div className="relative h-12 border-b border-slate-800 bg-slate-950/70">
              {layoutClips.map((c) => {
                const w = Math.max(24, c.duration * pxPerSec);
                const left = c.start * pxPerSec;
                const bars = c.waveform.length > 0 ? c.waveform : [0];
                return (
                  <div
                    key={c.shot_id}
                    onClick={() => {
                      setSelectedShotId(c.shot_id);
                      seekTo(c.start);
                    }}
                    style={{ left: `${left}px`, width: `${w}px` }}
                    className="absolute bottom-1 top-1 z-20 overflow-hidden rounded border border-emerald-900/60 bg-emerald-950/30 px-0.5"
                  >
                    <svg
                      viewBox={`0 0 ${bars.length * 4} 36`}
                      preserveAspectRatio="none"
                      className="h-full w-full"
                    >
                      {bars.map((amp, bi) => {
                        const bh = Math.max(2, amp * 32);
                        const y = (36 - bh) / 2;
                        return (
                          <rect
                            key={bi}
                            x={bi * 4 + 0.5}
                            y={y}
                            width={2.5}
                            height={bh}
                            rx={1}
                            fill={amp > 0.12 ? "#34d399" : "#1e3a34"}
                          />
                        );
                      })}
                    </svg>
                  </div>
                );
              })}
            </div>

            {/* Track 3: 字幕块轨 */}
            <div className="relative h-10 border-b border-slate-800 bg-slate-950/60">
              {(data?.subtitles || []).map((sub, si) => {
                const left = sub.start * pxPerSec;
                const w = Math.max(28, (sub.end - sub.start) * pxPerSec);
                const active = selectedClip?.shot_id === sub.shot_id;
                return (
                  <button
                    key={`${sub.shot_id}-${si}`}
                    type="button"
                    onClick={() => {
                      setSelectedShotId(sub.shot_id);
                      seekTo(sub.start);
                    }}
                    style={{ left: `${left}px`, width: `${w}px` }}
                    title={sub.text}
                    className={`absolute bottom-1 top-1 z-20 truncate rounded border px-1.5 text-left text-[11px] ${
                      active
                        ? "border-amber-400 bg-amber-950/80 text-amber-100"
                        : "border-amber-900/70 bg-amber-950/40 text-amber-200/90 hover:border-amber-500"
                    }`}
                  >
                    {sub.text}
                  </button>
                );
              })}
            </div>

            {/* Track 4: BGM 波形与 SFX 音效针轨 */}
            <div className="relative h-11 bg-slate-950/80">
              {data?.bgm?.path ? (
                <div
                  style={{ left: "0px", width: `${Math.max(80, totalDuration * pxPerSec)}px` }}
                  className="absolute bottom-1 top-1 z-10 overflow-hidden rounded border border-cyan-900/70 bg-cyan-950/35 px-2"
                >
                  {data.bgm.waveform.length > 0 && (
                    <svg
                      viewBox={`0 0 ${data.bgm.waveform.length * 4} 32`}
                      preserveAspectRatio="none"
                      className="absolute inset-0 h-full w-full opacity-55"
                    >
                      {data.bgm.waveform.map((amp, bi) => {
                        const bh = Math.max(2, amp * 28);
                        return (
                          <rect
                            key={bi}
                            x={bi * 4 + 0.5}
                            y={(32 - bh) / 2}
                            width={2.5}
                            height={bh}
                            rx={1}
                            fill="#22d3ee"
                          />
                        );
                      })}
                    </svg>
                  )}
                  <div className="relative z-10 flex h-full items-center gap-2 text-[10px] text-cyan-200">
                    <Music className="h-3 w-3 shrink-0" />
                    <span className="truncate">{data.bgm.name}</span>
                    <span className="rounded bg-slate-950/80 px-1 text-cyan-300">
                      音量 {Math.round(data.bgm.volume * 100)}%
                    </span>
                    {data.bgm.duck_bgm && (
                      <span className="rounded bg-slate-950/80 px-1 text-slate-300">人声闪避</span>
                    )}
                  </div>
                </div>
              ) : (
                <div className="flex h-full items-center px-3 text-[11px] text-slate-500">
                  未绑定背景音乐 BGM
                </div>
              )}

              {/* 点状 SFX 音效标记针 */}
              {(data?.sfx_markers || []).map((m, mi) => (
                <div
                  key={`${m.shot_id}-${mi}`}
                  style={{ left: `${m.time * pxPerSec}px` }}
                  onClick={() => {
                    setSelectedShotId(m.shot_id);
                    seekTo(m.time);
                  }}
                  className="absolute top-1 z-20 cursor-pointer rounded border border-amber-500/80 bg-amber-950/90 px-1.5 py-0.5 text-[10px] font-medium text-amber-200"
                  title={`镜 #${m.sort_order} SFX: ${m.name}`}
                >
                  SFX:{m.name}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
