import { useEffect, useRef, useState } from "react";
import { Eraser, Paintbrush, RotateCcw, Sparkles, Square, Trash2, X } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi } from "../../api/studio";

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface Stroke {
  points: Array<[number, number]>;
  radius: number;
}

interface Props {
  shotId: string;
  shotOrder: number;
  initialPrompt?: string;
  onClose: () => void;
  onUnauthorized: () => void;
  onApplied: () => Promise<void>;
}

/**
 * 局部穿帮框选重绘（Video Inpainting）交互画板：
 * 1) 在分镜高清抽帧底图上支持矩形框选与自由画笔涂抹标红穿帮区域（畸形手、错道具、杂物/水印）
 * 2) 支持「Wan VACE 生成式重绘 (GPU)」与「极速局部擦除 (无卡秒级 delogo)」双模式
 */
export function InpaintModal({
  shotId,
  shotOrder,
  initialPrompt = "",
  onClose,
  onUnauthorized,
  onApplied,
}: Props) {
  const [tool, setTool] = useState<"box" | "brush">("box");
  const [mode, setMode] = useState<"wan_vace" | "delogo_clean">("delogo_clean");
  const [boxes, setBoxes] = useState<Box[]>([]);
  const [strokes, setStrokes] = useState<Stroke[]>([]);
  const [draftBox, setDraftBox] = useState<Box | null>(null);
  const [feather, setFeather] = useState(10);
  const [prompt, setPrompt] = useState(initialPrompt);
  const [denoise, setDenoise] = useState(0.72);
  const [framePos, setFramePos] = useState(0.5);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const dragStartRef = useRef<{ x: number; y: number } | null>(null);
  const activeStrokeRef = useRef<Array<[number, number]> | null>(null);
  const [imgLoaded, setImgLoaded] = useState(false);

  const frameUrl = `/api/studio/shots/${shotId}/frame-preview?pos=${framePos.toFixed(2)}`;

  const redraw = () => {
    const cv = canvasRef.current;
    const img = imgRef.current;
    if (!cv || !img || !img.naturalWidth) return;
    const ctx = cv.getContext("2d");
    if (!ctx) return;
    cv.width = img.naturalWidth;
    cv.height = img.naturalHeight;
    ctx.clearRect(0, 0, cv.width, cv.height);
    ctx.drawImage(img, 0, 0, cv.width, cv.height);

    ctx.fillStyle = "rgba(239, 68, 68, 0.36)";
    ctx.strokeStyle = "#f87171";
    ctx.lineWidth = Math.max(2, Math.round(cv.width / 260));

    const allBoxes = draftBox ? [...boxes, draftBox] : boxes;
    for (const b of allBoxes) {
      const rx = b.x * cv.width;
      const ry = b.y * cv.height;
      const rw = b.w * cv.width;
      const rh = b.h * cv.height;
      ctx.fillRect(rx, ry, rw, rh);
      ctx.strokeRect(rx, ry, rw, rh);
    }

    for (const st of strokes) {
      const rad = st.radius * Math.min(cv.width, cv.height);
      for (const [px, py] of st.points) {
        ctx.beginPath();
        ctx.arc(px * cv.width, py * cv.height, rad, 0, Math.PI * 2);
        ctx.fill();
      }
    }
  };

  useEffect(() => {
    if (imgLoaded) redraw();
  }, [boxes, strokes, draftBox, imgLoaded]);

  const toNorm = (e: React.PointerEvent<HTMLCanvasElement>): [number, number] => {
    const cv = canvasRef.current;
    if (!cv) return [0, 0];
    const rect = cv.getBoundingClientRect();
    const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / Math.max(1, rect.width)));
    const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / Math.max(1, rect.height)));
    return [nx, ny];
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    const [nx, ny] = toNorm(e);
    if (tool === "box") {
      dragStartRef.current = { x: nx, y: ny };
      setDraftBox({ x: nx, y: ny, w: 0.01, h: 0.01 });
    } else {
      activeStrokeRef.current = [[nx, ny]];
      setStrokes((prev) => [...prev, { points: [[nx, ny]], radius: 0.035 }]);
    }
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const [nx, ny] = toNorm(e);
    if (tool === "box" && dragStartRef.current) {
      const sx = dragStartRef.current.x;
      const sy = dragStartRef.current.y;
      setDraftBox({
        x: Math.min(sx, nx),
        y: Math.min(sy, ny),
        w: Math.max(0.01, Math.abs(nx - sx)),
        h: Math.max(0.01, Math.abs(ny - sy)),
      });
    } else if (tool === "brush" && activeStrokeRef.current) {
      activeStrokeRef.current.push([nx, ny]);
      const pts = [...activeStrokeRef.current];
      setStrokes((prev) => {
        if (!prev.length) return prev;
        const next = [...prev];
        next[next.length - 1] = { points: pts, radius: 0.035 };
        return next;
      });
    }
  };

  const handlePointerUp = () => {
    if (tool === "box" && draftBox) {
      if (draftBox.w >= 0.015 && draftBox.h >= 0.015) {
        setBoxes((prev) => [...prev, draftBox]);
      }
      setDraftBox(null);
      dragStartRef.current = null;
    }
    activeStrokeRef.current = null;
  };

  const handleRun = async () => {
    if (boxes.length === 0 && strokes.length === 0) {
      setNotice({ text: "请先在画面上框选或涂抹需要修复的局部穿帮区域", ok: false });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const r = await studioApi.runShotInpaint(shotId, {
        mode,
        boxes,
        strokes,
        feather,
        prompt: prompt.trim(),
        denoise,
        strength: 1.0,
      });
      setNotice({ text: `局部修复完成（${r.source}），已切换为本镜当前激活视频候选`, ok: true });
      await onApplied();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "局部修复失败", ok: false });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-3 backdrop-blur-sm">
      <div className="flex max-h-[92dvh] w-full max-w-3xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Eraser className="h-4 w-4 text-rose-400" />
            镜 #{shotOrder} 局部穿帮框选重绘（Video Inpainting）
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto p-4">
          {/* 工具栏 */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setTool("box")}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 ${
                  tool === "box"
                    ? "border-rose-500 bg-rose-600/20 text-rose-200"
                    : "border-slate-700 bg-slate-950 text-slate-300"
                }`}
              >
                <Square className="h-3.5 w-3.5" />
                矩形框选
              </button>
              <button
                type="button"
                onClick={() => setTool("brush")}
                className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 ${
                  tool === "brush"
                    ? "border-rose-500 bg-rose-600/20 text-rose-200"
                    : "border-slate-700 bg-slate-950 text-slate-300"
                }`}
              >
                <Paintbrush className="h-3.5 w-3.5" />
                画笔涂抹
              </button>
              <button
                type="button"
                onClick={() => {
                  if (tool === "box" && boxes.length) setBoxes((b) => b.slice(0, -1));
                  else if (strokes.length) setStrokes((s) => s.slice(0, -1));
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-300 hover:border-slate-500"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                撤销
              </button>
              <button
                type="button"
                onClick={() => {
                  setBoxes([]);
                  setStrokes([]);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-slate-400 hover:border-red-500 hover:text-red-300"
              >
                <Trash2 className="h-3.5 w-3.5" />
                清空选区
              </button>
            </div>

            <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
              <span>参考帧位置 {Math.round(framePos * 100)}%</span>
              <input
                type="range"
                min={0.05}
                max={0.95}
                step={0.15}
                value={framePos}
                onChange={(e) => {
                  setImgLoaded(false);
                  setFramePos(Number(e.target.value));
                }}
                className="w-24 accent-blue-500"
              />
            </label>
          </div>

          {/* 画板区 */}
          <div className="relative flex justify-center overflow-hidden rounded-xl border border-slate-800 bg-black p-2">
            <img
              ref={imgRef}
              src={frameUrl}
              alt="shot frame"
              crossOrigin="anonymous"
              onLoad={() => {
                setImgLoaded(true);
                setTimeout(redraw, 0);
              }}
              className="hidden"
            />
            <canvas
              ref={canvasRef}
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              onPointerCancel={handlePointerUp}
              className="max-h-[46dvh] max-w-full cursor-crosshair touch-none rounded border border-slate-800"
            />
          </div>

          {/* 修复模式与提示词 */}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <div className="space-y-1">
              <div className="text-[11px] text-slate-400">修复模式</div>
              <select
                value={mode}
                onChange={(e) => setMode(e.target.value as "wan_vace" | "delogo_clean")}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="delogo_clean">极速局部擦除（无卡秒级 · 去水印/Logo/角落杂物）</option>
                <option value="wan_vace">Wan VACE 生成式重绘（GPU · 修手/换道具/修面部穿帮）</option>
              </select>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1 text-[11px] text-slate-400">
                <span>蒙版羽化 {feather}px</span>
                <input
                  type="range"
                  min={0}
                  max={28}
                  value={feather}
                  onChange={(e) => setFeather(Number(e.target.value))}
                  className="w-full accent-rose-500"
                />
              </label>
              <label className="space-y-1 text-[11px] text-slate-400">
                <span>重绘幅度 {denoise.toFixed(2)}</span>
                <input
                  type="range"
                  min={0.35}
                  max={0.95}
                  step={0.05}
                  value={denoise}
                  disabled={mode !== "wan_vace"}
                  onChange={(e) => setDenoise(Number(e.target.value))}
                  className="w-full accent-blue-500 disabled:opacity-40"
                />
              </label>
            </div>
          </div>

          {mode === "wan_vace" && (
            <div className="space-y-1">
              <div className="text-[11px] text-slate-400">重绘描述词（描述红框内应替换为的正确画面）</div>
              <input
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="例如：natural right hand holding ceramic teacup, five anatomically accurate fingers, matching warm lighting"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
            </div>
          )}

          {notice && (
            <div
              className={`rounded-lg border px-3 py-2 text-xs ${
                notice.ok
                  ? "border-emerald-900/60 bg-emerald-950/30 text-emerald-300"
                  : "border-red-900/60 bg-red-950/40 text-red-300"
              }`}
            >
              {notice.text}
            </div>
          )}
        </div>

        <div className="flex items-center justify-between border-t border-slate-800 px-4 py-3 text-xs">
          <span className="text-slate-400">
            已标记：{boxes.length} 个矩形框 · {strokes.length} 笔涂抹
          </span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-300 hover:border-slate-500"
            >
              关闭
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleRun}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {busy ? "修复处理中…" : mode === "wan_vace" ? "开始 Wan VACE 局部重绘" : "立即秒级擦除"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
