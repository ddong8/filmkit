import { useEffect, useRef, useState } from "react";
import { Camera, Sparkles, Square, Upload, Video, X } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi } from "../../api/studio";

interface Props {
  shotId: string;
  shotOrder: number;
  existingDrivingPath?: string;
  initialPrompt?: string;
  onClose: () => void;
  onUnauthorized: () => void;
  onApplied: () => Promise<void>;
}

/**
 * 真人视频表演驱动弹窗（Act-Two / LivePortrait + 可选 Wan VACE 精修）：
 * 支持直接上传手机自拍表演视频，或调用浏览器摄像头现场录制 3~10 秒微表情驱动视频。
 */
export function PerformanceDriveModal({
  shotId,
  shotOrder,
  existingDrivingPath = "",
  initialPrompt = "",
  onClose,
  onUnauthorized,
  onApplied,
}: Props) {
  const [drivingPath, setDrivingPath] = useState(existingDrivingPath);
  const [uploading, setUploading] = useState(false);
  const [running, setRunning] = useState(false);
  const [recording, setRecording] = useState(false);
  const [multiplier, setMultiplier] = useState(1.0);
  const [eyeRetarget, setEyeRetarget] = useState(true);
  const [lipRetarget, setLipRetarget] = useState(true);
  const [relativeMotion, setRelativeMotion] = useState(true);
  const [stitching, setStitching] = useState(true);
  const [useVaceRefine, setUseVaceRefine] = useState(false);
  const [refinePrompt, setRefinePrompt] = useState(initialPrompt);
  const [denoise, setDenoise] = useState(0.4);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  const liveCamRef = useRef<HTMLVideoElement | null>(null);
  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const unmountedRef = useRef(false);

  useEffect(() => {
    unmountedRef.current = false;
    return () => {
      unmountedRef.current = true;
      if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
        try {
          mediaRecorderRef.current.stop();
        } catch {
          // ignore
        }
      }
      streamRef.current?.getTracks().forEach((t) => t.stop());
    };
  }, []);

  useEffect(() => {
    if (recording && liveCamRef.current && streamRef.current) {
      liveCamRef.current.srcObject = streamRef.current;
      liveCamRef.current.play().catch(() => {});
    }
  }, [recording]);

  const uploadFile = async (file: File) => {
    setUploading(true);
    setNotice(null);
    try {
      const r = await studioApi.uploadShotDrivingVideo(shotId, file);
      setDrivingPath(r.driving_video_path);
      setNotice({ text: `驱动视频已就绪（时长 ${r.duration}s），可点击下方「开始真人表演驱动」`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传驱动视频失败", ok: false });
    } finally {
      setUploading(false);
    }
  };

  const startWebcam = async () => {
    setNotice(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true });
      streamRef.current = stream;
      if (liveCamRef.current) {
        liveCamRef.current.srcObject = stream;
        liveCamRef.current.play().catch(() => {});
      }
      chunksRef.current = [];
      const preferMp4 =
        typeof MediaRecorder !== "undefined" &&
        typeof MediaRecorder.isTypeSupported === "function" &&
        !MediaRecorder.isTypeSupported("video/webm") &&
        MediaRecorder.isTypeSupported("video/mp4");
      const mime = preferMp4 ? "video/mp4" : "video/webm";
      const mr = preferMp4 ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
      mr.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      mr.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        streamRef.current = null;
        if (unmountedRef.current || chunksRef.current.length === 0) return;
        const actualMime = mr.mimeType || mime;
        const ext = actualMime.includes("mp4") ? "mp4" : "webm";
        const blob = new Blob(chunksRef.current, { type: actualMime });
        const file = new File([blob], `selfie_drive_${Date.now()}.${ext}`, { type: actualMime });
        await uploadFile(file);
      };
      mediaRecorderRef.current = mr;
      mr.start();
      setRecording(true);
    } catch (err) {
      setNotice({ text: err instanceof Error ? `无法打开摄像头：${err.message}` : "无法打开摄像头", ok: false });
    }
  };

  const stopWebcam = () => {
    if (mediaRecorderRef.current && recording) {
      mediaRecorderRef.current.stop();
      setRecording(false);
    }
  };

  const handleDrive = async () => {
    if (!drivingPath) {
      setNotice({ text: "请先上传或录制一段真人自拍驱动视频", ok: false });
      return;
    }
    setRunning(true);
    setNotice(null);
    try {
      const r = await studioApi.runShotPerformanceDrive(shotId, {
        driving_multiplier: multiplier,
        eye_retargeting: eyeRetarget,
        lip_retargeting: lipRetarget,
        relative_motion: relativeMotion,
        stitching,
        use_vace_refine: useVaceRefine,
        refine_prompt: refinePrompt.trim(),
        denoise,
      });
      setNotice({ text: `真人表演驱动完成（${r.source}），已写入本镜当前激活视频候选`, ok: true });
      await onApplied();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "真人表演驱动失败", ok: false });
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-3 backdrop-blur-sm">
      <div className="flex max-h-[92dvh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-700 bg-slate-900 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Video className="h-4 w-4 text-violet-400" />
            镜 #{shotOrder} 真人视频表演驱动（LivePortrait + Wan VACE）
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg p-1 text-slate-400 hover:bg-slate-800 hover:text-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-xs">
          <div className="rounded-lg border border-slate-800 bg-slate-950/80 p-3 text-slate-300">
            用手机自拍或现场录一段 3~8 秒面部表演视频（眼神停顿、挑眉、微怒、冷笑、开口节奏），系统将把你的真实微表情 1:1 迁移到角色首帧肖像上，彻底消除 AI 演技呆板。
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-slate-200 hover:border-violet-500">
              <Upload className="h-3.5 w-3.5" />
              {uploading ? "上传中…" : "上传自拍表演视频 (MP4/MOV/WEBM)"}
              <input
                type="file"
                accept="video/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  if (f) uploadFile(f);
                }}
              />
            </label>
            {!recording ? (
              <button
                type="button"
                onClick={startWebcam}
                className="inline-flex items-center gap-1.5 rounded-lg border border-violet-700/70 bg-violet-950/40 px-3 py-2 text-violet-200 hover:border-violet-500"
              >
                <Camera className="h-3.5 w-3.5" />
                摄像头现场录制表演
              </button>
            ) : (
              <button
                type="button"
                onClick={stopWebcam}
                className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-2 font-semibold text-white hover:bg-red-500"
              >
                <Square className="h-3.5 w-3.5" />
                停止录制并上传
              </button>
            )}
          </div>

          {recording && (
            <video ref={liveCamRef} muted playsInline className="mx-auto max-h-56 w-full rounded-lg border border-red-700/60 bg-black object-contain" />
          )}

          {drivingPath && !recording && (
            <div className="space-y-1.5">
              <div className="text-[11px] text-emerald-400">当前驱动视频：{drivingPath.split("/").pop()}</div>
              <video
                src={`/api/assets?path=${encodeURIComponent(drivingPath)}`}
                controls
                playsInline
                preload="metadata"
                className="mx-auto max-h-52 w-full rounded-lg border border-slate-800 bg-black object-contain"
              />
            </div>
          )}

          <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-800 bg-slate-950/60 p-3 sm:grid-cols-2">
            <label className="space-y-1 text-[11px] text-slate-300">
              <span>表情幅度倍率：{multiplier.toFixed(2)}x</span>
              <input
                type="range"
                min={0.5}
                max={1.5}
                step={0.05}
                value={multiplier}
                onChange={(e) => setMultiplier(Number(e.target.value))}
                className="w-full accent-violet-500"
              />
            </label>
            <div className="grid grid-cols-2 gap-2 text-[11px] text-slate-300">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={eyeRetarget} onChange={(e) => setEyeRetarget(e.target.checked)} />
                眼神眨眼迁移
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={lipRetarget} onChange={(e) => setLipRetarget(e.target.checked)} />
                唇形微动迁移
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={relativeMotion} onChange={(e) => setRelativeMotion(e.target.checked)} />
                相对自然运动
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={stitching} onChange={(e) => setStitching(e.target.checked)} />
                边缘无痕缝合
              </label>
            </div>
            <div className="space-y-2 border-t border-slate-800 pt-2 sm:col-span-2">
              <label className="flex items-center gap-2 text-slate-200">
                <input type="checkbox" checked={useVaceRefine} onChange={(e) => setUseVaceRefine(e.target.checked)} />
                <span>叠加二阶段 Wan VACE 皮肤纹理与光影融合精修（消除大转头边缘伪影）</span>
              </label>
              {useVaceRefine && (
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input
                    value={refinePrompt}
                    onChange={(e) => setRefinePrompt(e.target.value)}
                    placeholder="精修画质描述（可选）"
                    className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-100 sm:col-span-2"
                  />
                  <label className="flex items-center gap-2 text-[11px] text-slate-400">
                    <span>精修强度 {denoise.toFixed(2)}</span>
                    <input
                      type="range"
                      min={0.25}
                      max={0.65}
                      step={0.05}
                      value={denoise}
                      onChange={(e) => setDenoise(Number(e.target.value))}
                      className="flex-1 accent-blue-500"
                    />
                  </label>
                </div>
              )}
            </div>
          </div>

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

        <div className="flex items-center justify-end gap-2 border-t border-slate-800 px-4 py-3 text-xs">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-slate-300 hover:border-slate-500"
          >
            关闭
          </button>
          <button
            type="button"
            disabled={running || !drivingPath}
            onClick={handleDrive}
            className="inline-flex items-center gap-1.5 rounded-lg bg-violet-600 px-4 py-1.5 font-semibold text-white hover:bg-violet-500 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5" />
            {running ? "GPU 表演驱动中…" : "开始真人表演驱动"}
          </button>
        </div>
      </div>
    </div>
  );
}
