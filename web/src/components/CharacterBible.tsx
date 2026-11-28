import { useState } from "react";
import { Mic, Plus, Sparkles, Trash2, Upload, UserCircle2, Volume2 } from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type Character, type VoiceOption } from "../api/studio";

const RATE_OPTIONS = ["-25%", "-15%", "-10%", "+0%", "+10%", "+15%", "+25%"];
const PITCH_OPTIONS = ["-15Hz", "-10Hz", "-5Hz", "+0Hz", "+5Hz", "+10Hz", "+15Hz"];

interface Props {
  projectId: string;
  characters: Character[];
  voices: VoiceOption[];
  onChanged: () => Promise<void>;
  onUnauthorized: () => void;
}

export function CharacterBible({ projectId, characters, voices, onChanged, onUnauthorized }: Props) {
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [voice, setVoice] = useState(voices[0]?.id || "zh-CN-YunjianNeural");
  const [look, setLook] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  async function handleCreate() {
    if (!name.trim()) return;
    setBusyId("create");
    setNotice(null);
    try {
      await studioApi.createCharacter(projectId, { name: name.trim(), role, look, voice });
      setName("");
      setRole("");
      setLook("");
      await onChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "创建失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleUpdate(cid: string, patch: Partial<Character>) {
    try {
      await studioApi.patchCharacter(cid, patch);
      await onChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存失败", ok: false });
    }
  }

  async function handleUploadRef(cid: string, file?: File) {
    if (!file) return;
    setBusyId(cid);
    setNotice(null);
    try {
      await studioApi.uploadCharacterRef(cid, file);
      await onChanged();
      setNotice({ text: "定妆照已上传", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleGenRef(cid: string) {
    setBusyId(cid);
    setNotice(null);
    try {
      await studioApi.generateCharacterRef(cid);
      await onChanged();
      setNotice({ text: "AI 定妆照已生成", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "生成失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleUploadVoiceRef(cid: string, file?: File) {
    if (!file) return;
    setBusyId(`vref-${cid}`);
    setNotice(null);
    try {
      await studioApi.uploadCharacterVoiceRef(cid, file);
      await onChanged();
      setNotice({ text: "角色克隆参考人声已上传", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleTestVoice(c: Character) {
    setBusyId(`tts-${c.id}`);
    try {
      const res = await studioApi.previewVoice(
        `你好，我是${c.name || "主角"}，准备开始演绎这一集。`,
        c.voice,
        c.rate || "+0%",
        c.pitch || "+0Hz"
      );
      setAudioUrl(res.url);
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "试听失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <h2 className="mb-3 text-sm font-semibold text-slate-100">新建角色定妆卡</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="角色名称（如 林墨）"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
          <input
            value={role}
            onChange={(e) => setRole(e.target.value)}
            placeholder="定位（如 男主 / 剑灵）"
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
          <select
            value={voice}
            onChange={(e) => setVoice(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            {voices.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label}
              </option>
            ))}
          </select>
        </div>
        <textarea
          rows={2}
          value={look}
          onChange={(e) => setLook(e.target.value)}
          placeholder="英文外观锚点描述（例如: handsome 18yo Chinese cultivator, dark blue robes, silver hair ornament, sharp eyes）"
          className="mt-3 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-500"
        />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busyId === "create" || !name.trim()}
            onClick={handleCreate}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
          >
            <Plus className="h-4 w-4" />
            添加角色
          </button>
          {notice && (
            <span className={`text-xs ${notice.ok ? "text-emerald-400" : "text-red-400"}`}>
              {notice.text}
            </span>
          )}
        </div>
      </div>

      {audioUrl && (
        <div className="rounded-xl border border-blue-900/50 bg-blue-950/20 p-3">
          <div className="mb-1 text-xs text-blue-300">音色试听</div>
          <audio key={audioUrl} controls autoPlay src={audioUrl} className="h-9 w-full" />
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {characters.map((c) => (
          <div
            key={c.id}
            className="flex min-w-0 flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4"
          >
            <div className="flex flex-col gap-3 sm:flex-row">
              <div className="flex items-start gap-3 sm:block">
                <div className="relative h-24 w-20 shrink-0 overflow-hidden rounded-lg border border-slate-800 bg-slate-950 sm:h-28 sm:w-22">
                  {c.reference_path ? (
                    <img
                      src={`/api/assets?path=${encodeURIComponent(c.reference_path)}`}
                      alt={c.name}
                      className="h-full w-full object-cover"
                    />
                  ) : (
                    <div className="flex h-full w-full flex-col items-center justify-center text-slate-600">
                      <UserCircle2 className="h-8 w-8" />
                      <span className="mt-1 text-[10px]">无定妆照</span>
                    </div>
                  )}
                </div>

                <div className="flex min-w-0 flex-1 flex-col gap-2 sm:hidden">
                  <div className="flex items-center justify-between gap-2">
                    <div className="truncate text-sm font-bold text-slate-100">
                      {c.name}
                      {c.role && (
                        <span className="ml-2 rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-normal text-slate-300">
                          {c.role}
                        </span>
                      )}
                    </div>
                    <button
                      type="button"
                      onClick={async () => {
                        await studioApi.deleteCharacter(c.id);
                        await onChanged();
                      }}
                      className="shrink-0 rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-red-400"
                      title="删除角色"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    <label className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 hover:border-blue-500">
                      <Upload className="h-3.5 w-3.5 shrink-0" />
                      定妆照
                      <input
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          e.target.value = "";
                          handleUploadRef(c.id, f);
                        }}
                      />
                    </label>
                    <button
                      type="button"
                      disabled={busyId === c.id}
                      onClick={() => handleGenRef(c.id)}
                      className="inline-flex items-center gap-1 rounded-lg border border-blue-800 bg-blue-950/50 px-2 py-1 text-xs text-blue-300 hover:bg-blue-900/60 disabled:opacity-50"
                    >
                      <Sparkles className="h-3.5 w-3.5 shrink-0" />
                      {busyId === c.id ? "生成中…" : "AI 定妆"}
                    </button>
                  </div>
                </div>
              </div>

              <div className="min-w-0 flex-1 space-y-2">
                <div className="hidden items-center justify-between gap-2 sm:flex">
                  <div className="truncate text-sm font-bold text-slate-100">
                    {c.name}
                    {c.role && (
                      <span className="ml-2 rounded-full bg-slate-800 px-2 py-0.5 text-[11px] font-normal text-slate-300">
                        {c.role}
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={async () => {
                      await studioApi.deleteCharacter(c.id);
                      await onChanged();
                    }}
                    className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-red-400"
                    title="删除角色"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="flex min-w-0 gap-1.5">
                  <select
                    value={c.voice}
                    onChange={(e) => handleUpdate(c.id, { voice: e.target.value })}
                    className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1.5 text-xs text-slate-100"
                  >
                    {voices.map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    disabled={busyId === `tts-${c.id}`}
                    onClick={() => handleTestVoice(c)}
                    className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500"
                  >
                    <Volume2 className="h-3.5 w-3.5 shrink-0" />
                    试听
                  </button>
                </div>

                <div className="grid grid-cols-2 gap-1.5 [&>*]:min-w-0">
                  <label className="flex min-w-0 items-center gap-1 text-[11px] text-slate-400">
                    <span className="shrink-0">语速</span>
                    <select
                      value={c.rate || "+0%"}
                      onChange={(e) => handleUpdate(c.id, { rate: e.target.value })}
                      className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-xs text-slate-200"
                    >
                      {RATE_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="flex min-w-0 items-center gap-1 text-[11px] text-slate-400">
                    <span className="shrink-0">音调</span>
                    <select
                      value={c.pitch || "+0Hz"}
                      onChange={(e) => handleUpdate(c.id, { pitch: e.target.value })}
                      className="min-w-0 flex-1 rounded border border-slate-700 bg-slate-950 px-1.5 py-1 text-xs text-slate-200"
                    >
                      {PITCH_OPTIONS.map((opt) => (
                        <option key={opt} value={opt}>
                          {opt}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  <label className="hidden cursor-pointer items-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500 sm:inline-flex">
                    <Upload className="h-3.5 w-3.5" />
                    定妆照
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        handleUploadRef(c.id, f);
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busyId === c.id}
                    onClick={() => handleGenRef(c.id)}
                    className="hidden items-center gap-1 rounded-lg border border-blue-800 bg-blue-950/50 px-2.5 py-1.5 text-xs text-blue-300 hover:bg-blue-900/60 disabled:opacity-50 sm:inline-flex"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    {busyId === c.id ? "生成中…" : "AI 定妆"}
                  </button>
                  <label
                    className={`inline-flex cursor-pointer items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs ${
                      c.voice_ref_path
                        ? "border-emerald-700/70 bg-emerald-950/30 text-emerald-300"
                        : "border-slate-700 bg-slate-950 text-slate-300 hover:border-blue-500"
                    }`}
                    title="上传 3~30 秒干净人声 WAV/MP3 用于 CosyVoice 克隆"
                  >
                    <Mic className="h-3.5 w-3.5 shrink-0" />
                    {busyId === `vref-${c.id}` ? "上传中…" : c.voice_ref_path ? "已配克隆声" : "克隆人声"}
                    <input
                      type="file"
                      accept="audio/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        handleUploadVoiceRef(c.id, f);
                      }}
                    />
                  </label>
                </div>
              </div>
            </div>

            <textarea
              rows={2}
              defaultValue={c.look}
              onBlur={(e) => {
                if (e.target.value !== c.look) handleUpdate(c.id, { look: e.target.value });
              }}
              placeholder="英文外观描述(失焦自动保存)…"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
            />
          </div>
        ))}
        {characters.length === 0 && (
          <p className="col-span-full py-6 text-center text-xs text-slate-400">
            还没有角色；可手动新建，或在「故事板工作室」运行一次 AI 剧本拆镜自动提取角色。
          </p>
        )}
      </div>
    </div>
  );
}
