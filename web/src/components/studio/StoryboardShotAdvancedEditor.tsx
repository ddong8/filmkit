import { Check, Plus, Upload } from "lucide-react";
import { type Character, type SceneAsset, type Shot } from "../../api/studio";
import {
  AUDIO_BRIDGE_OPTIONS,
  CAMERA_ANGLE_OPTIONS,
  EMOTION_OPTIONS,
  EYELINE_OPTIONS,
  SHOT_SCALE_OPTIONS,
  SPEAKER_SIDE_OPTIONS,
  TRANSITION_OPTIONS,
  VOICE_SPACE_OPTIONS,
} from "./studioConstants";

interface Props {
  shot: Shot;
  scenes: SceneAsset[];
  characters: Character[];
  busyShotId: string | null;
  onPatchShot: (sid: string, patch: Partial<Shot>) => void;
  onUploadLastFrame: (sid: string, file?: File) => void;
}

export function StoryboardShotAdvancedEditor({
  shot,
  scenes,
  characters,
  busyShotId,
  onPatchShot,
  onUploadLastFrame,
}: Props) {
  return (
    <div className="mt-2.5 space-y-3 rounded-lg border border-slate-800 bg-slate-950/70 p-3">
      {/* 1) 常驻场景空景锁 + 尾帧锚定图 */}
      <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">
            绑定常驻场景空景板（Scene Bible &lt;Picture 1&gt;）
          </label>
          <select
            value={shot.scene_id || ""}
            onChange={(e) => onPatchShot(shot.id, { scene_id: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
          >
            <option value="">不绑定常驻场景</option>
            {scenes.map((sc) => (
              <option key={sc.id} value={sc.id}>
                {sc.name}
                {sc.reference_path ? "" : "（未配空景图）"}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label className="mb-1 block text-[11px] text-slate-400">
            尾帧锚定图（首尾双帧锁，防止后半段人物出画）
          </label>
          <div className="flex flex-wrap items-center gap-2">
            {shot.last_frame_path && (
              <img
                src={`/api/assets?path=${encodeURIComponent(shot.last_frame_path)}`}
                alt="尾帧"
                className="h-9 w-12 shrink-0 rounded border border-blue-700 object-cover"
              />
            )}
            <label className="inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1 text-xs text-slate-200 hover:border-blue-500">
              <Upload className="h-3.5 w-3.5 shrink-0" />
              {busyShotId === `lf-${shot.id}`
                ? "上传中…"
                : shot.last_frame_path
                ? "更换尾帧"
                : "上传尾帧图"}
              <input
                type="file"
                accept="image/*"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  e.target.value = "";
                  onUploadLastFrame(shot.id, f);
                }}
              />
            </label>
            {shot.last_frame_path && (
              <button
                type="button"
                onClick={() => onPatchShot(shot.id, { last_frame_path: "" })}
                className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-xs text-slate-400 hover:text-red-300"
              >
                清除
              </button>
            )}
          </div>
        </div>
      </div>

      {/* 2) 出场角色锁脸 */}
      {characters.length > 0 && (
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">
            本镜出场角色（勾选后生图自动传入对应定妆照锁脸）
          </label>
          <div className="flex flex-wrap gap-1.5">
            {characters.map((c) => {
              const selected = (shot.cast || []).includes(c.name);
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => {
                    const next = selected
                      ? (shot.cast || []).filter((n) => n !== c.name)
                      : [...(shot.cast || []), c.name];
                    onPatchShot(shot.id, { cast: next });
                  }}
                  className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium transition ${
                    selected
                      ? "border-blue-500 bg-blue-600/25 text-blue-200"
                      : "border-slate-700 bg-slate-900 text-slate-400 hover:border-slate-500"
                  }`}
                >
                  {selected ? <Check className="h-3 w-3 shrink-0" /> : <Plus className="h-3 w-3 shrink-0" />}
                  {c.name}
                </button>
              );
            })}
          </div>
        </div>
      )}

      {/* 3) 景别 / 机位 / 转场 / 声场 / 情绪弧线 / 声画桥接 */}
      <div className="grid grid-cols-2 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">景别</label>
          <select
            value={shot.shot_scale || ""}
            onChange={(e) => onPatchShot(shot.id, { shot_scale: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {SHOT_SCALE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">机位角度</label>
          <select
            value={shot.camera_angle || ""}
            onChange={(e) => onPatchShot(shot.id, { camera_angle: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {CAMERA_ANGLE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">视线方向</label>
          <select
            value={shot.eyeline || ""}
            onChange={(e) => onPatchShot(shot.id, { eyeline: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {EYELINE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">切镜转场</label>
          <select
            value={shot.transition || ""}
            onChange={(e) => onPatchShot(shot.id, { transition: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {TRANSITION_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">人声声场</label>
          <select
            value={shot.voice_space || ""}
            onChange={(e) => onPatchShot(shot.id, { voice_space: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {VOICE_SPACE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">情绪弧线 (BGM)</label>
          <select
            value={shot.emotion || ""}
            onChange={(e) => onPatchShot(shot.id, { emotion: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {EMOTION_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">声画桥接 (J/L-Cut)</label>
          <select
            value={shot.audio_bridge || ""}
            onChange={(e) => onPatchShot(shot.id, { audio_bridge: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {AUDIO_BRIDGE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">双人同框说话方位</label>
          <select
            value={shot.speaker_side || ""}
            onChange={(e) => onPatchShot(shot.id, { speaker_side: e.target.value })}
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1.5 text-xs text-slate-200"
          >
            {SPEAKER_SIDE_OPTIONS.map(([val, label]) => (
              <option key={val} value={val}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* 4) 表演情绪 / 音效 / 画面花字 */}
      <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">表演情绪与动作指导</label>
          <input
            key={`act-${shot.id}-${shot.acting || ""}`}
            defaultValue={shot.acting || ""}
            onBlur={(e) => {
              if (e.target.value !== (shot.acting || "")) {
                onPatchShot(shot.id, { acting: e.target.value });
              }
            }}
            placeholder="如：压低嗓音冷笑、挑眉停顿"
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">环境音效 SFX</label>
          <input
            key={`sfx-${shot.id}-${shot.sfx || ""}`}
            defaultValue={shot.sfx || ""}
            onBlur={(e) => {
              if (e.target.value !== (shot.sfx || "")) {
                onPatchShot(shot.id, { sfx: e.target.value });
              }
            }}
            placeholder="如：筷子拍桌声、窗外雨声"
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
          />
        </div>
        <div>
          <label className="mb-1 block text-[11px] text-slate-400">画面贴条/花字</label>
          <input
            key={`ov-${shot.id}-${shot.overlay_text || ""}`}
            defaultValue={shot.overlay_text || ""}
            onBlur={(e) => {
              if (e.target.value !== (shot.overlay_text || "")) {
                onPatchShot(shot.id, { overlay_text: e.target.value });
              }
            }}
            placeholder="如：三分钟后…"
            className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-1.5 text-xs text-slate-200"
          />
        </div>
      </div>

      {/* 5) 连续性开关 */}
      <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
        <label className="inline-flex cursor-pointer items-center gap-1.5">
          <input
            type="checkbox"
            checked={Boolean(shot.link_prev)}
            onChange={(e) => onPatchShot(shot.id, { link_prev: e.target.checked })}
            className="h-3.5 w-3.5 shrink-0 rounded accent-blue-600"
          />
          <span>批量转动态自动承接上一镜尾帧 (link_prev)</span>
        </label>
        <label className="inline-flex cursor-pointer items-center gap-1.5">
          <input
            type="checkbox"
            checked={Boolean(shot.lip_sync)}
            onChange={(e) => onPatchShot(shot.id, { lip_sync: e.target.checked })}
            className="h-3.5 w-3.5 shrink-0 rounded accent-blue-600"
          />
          <span>渲染阶段启用对口型 (lip_sync)</span>
        </label>
      </div>
    </div>
  );
}
