import { useState } from "react";
import { Image as ImageIcon, Mic, Plus, Sparkles, Trash2, Upload, UserCircle2, Users, Volume2 } from "lucide-react";
import { UnauthorizedError } from "../api/client";
import { studioApi, type Character, type SceneAsset, type VoiceOption } from "../api/studio";
import { CharacterLoraPanel } from "./studio/CharacterLoraPanel";

const RATE_OPTIONS = ["-25%", "-15%", "-10%", "+0%", "+10%", "+15%", "+25%"];
const PITCH_OPTIONS = ["-15Hz", "-10Hz", "-5Hz", "+0Hz", "+5Hz", "+10Hz", "+15Hz"];

interface Props {
  projectId: string;
  characters: Character[];
  scenes: SceneAsset[];
  voices: VoiceOption[];
  onChanged: () => Promise<void>;
  onUnauthorized: () => void;
}

export function CharacterBible({ projectId, characters, scenes, voices, onChanged, onUnauthorized }: Props) {
  const [subTab, setSubTab] = useState<"characters" | "scenes">("characters");
  const [name, setName] = useState("");
  const [role, setRole] = useState("");
  const [voice, setVoice] = useState(voices[0]?.id || "zh-CN-YunjianNeural");
  const [look, setLook] = useState("");
  const [sceneName, setSceneName] = useState("");
  const [sceneDesc, setSceneDesc] = useState("");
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

  async function handleCreateScene() {
    if (!sceneName.trim()) return;
    setBusyId("create-scene");
    setNotice(null);
    try {
      await studioApi.createScene(projectId, { name: sceneName.trim(), description: sceneDesc.trim() });
      setSceneName("");
      setSceneDesc("");
      await onChanged();
      setNotice({ text: "常驻场景卡已添加", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "创建场景失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleUpdateScene(scid: string, patch: Partial<Pick<SceneAsset, "name" | "description">>) {
    try {
      await studioApi.patchScene(scid, patch);
      await onChanged();
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "保存场景失败", ok: false });
    }
  }

  async function handleUploadSceneRef(scid: string, file?: File) {
    if (!file) return;
    setBusyId(`sc-${scid}`);
    setNotice(null);
    try {
      await studioApi.uploadSceneRef(scid, file);
      await onChanged();
      setNotice({ text: "场景空景图已上传", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleGenSceneRef(scid: string) {
    setBusyId(`sc-${scid}`);
    setNotice(null);
    try {
      await studioApi.generateSceneRef(scid);
      await onChanged();
      setNotice({ text: "AI 无人空景参考板已生成（未混入角色定妆图）", ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "空景生成失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-4">
      {/* 二级切换条：角色定妆库 / 场景空景库 */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-800 bg-slate-900 p-2">
        <button
          type="button"
          onClick={() => {
            setSubTab("characters");
            setNotice(null);
          }}
          className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition sm:flex-initial ${
            subTab === "characters"
              ? "bg-blue-600 text-white"
              : "text-slate-300 hover:bg-slate-800"
          }`}
        >
          <Users className="h-3.5 w-3.5 shrink-0" />
          角色定妆库 ({characters.length})
        </button>
        <button
          type="button"
          onClick={() => {
            setSubTab("scenes");
            setNotice(null);
          }}
          className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition sm:flex-initial ${
            subTab === "scenes"
              ? "bg-blue-600 text-white"
              : "text-slate-300 hover:bg-slate-800"
          }`}
        >
          <ImageIcon className="h-3.5 w-3.5 shrink-0" />
          场景空景库 ({scenes.length})
        </button>
      </div>

      {subTab === "scenes" ? (
        <div className="space-y-4">
          <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
            <div className="mb-1 text-sm font-semibold text-slate-100">新建常驻场景空景卡（Scene Bible）</div>
            <p className="mb-3 text-xs leading-relaxed text-slate-400">
              在故事板分镜里绑定场景后，空景参考板会自动传入 AI 首帧出图与 H3 图生视频（&lt;Picture 1&gt;），锁死跨镜室内布局、材质与色温。AI 空景生成严格不带入任何角色定妆图，避免人物穿帮或鬼影。
            </p>
            <div className="space-y-2.5">
              <input
                value={sceneName}
                onChange={(e) => setSceneName(e.target.value)}
                placeholder="场景名称（如：老街面馆内景 / 雨夜书房 / 公司茶水间）"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
              />
              <textarea
                rows={2}
                value={sceneDesc}
                onChange={(e) => setSceneDesc(e.target.value)}
                placeholder="英文纯空景环境描述（架构、陈设、光线与色调，严禁写人物，例如：authentic Chinese neighborhood noodle shop interior, warm steam, tiled wall, wooden tables, practical fluorescent and warm pendant lights, empty room）"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 outline-none focus:border-blue-500"
              />
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={busyId === "create-scene" || !sceneName.trim()}
                  onClick={handleCreateScene}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
                >
                  <Plus className="h-4 w-4 shrink-0" />
                  添加场景
                </button>
                {notice && (
                  <span className={`text-xs ${notice.ok ? "text-emerald-400" : "text-red-400"}`}>
                    {notice.text}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {scenes.map((sc) => (
              <div
                key={sc.id}
                className="flex min-w-0 flex-col gap-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4"
              >
                <div className="flex items-center justify-between gap-2">
                  <input
                    key={`scn-name-${sc.id}-${sc.name}`}
                    defaultValue={sc.name}
                    onBlur={(e) => {
                      const v = e.target.value.trim();
                      if (v && v !== sc.name) handleUpdateScene(sc.id, { name: v });
                    }}
                    className="min-w-0 flex-1 rounded-md border border-transparent bg-transparent px-1 py-0.5 text-sm font-bold text-slate-100 outline-none focus:border-slate-700 focus:bg-slate-950"
                  />
                  <button
                    type="button"
                    onClick={async () => {
                      await studioApi.deleteScene(sc.id);
                      await onChanged();
                    }}
                    className="shrink-0 rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-red-400"
                    title="删除场景"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>

                <div className="relative flex aspect-video items-center justify-center overflow-hidden rounded-lg border border-slate-800 bg-slate-950">
                  {sc.reference_path ? (
                    <img
                      src={`/api/assets?path=${encodeURIComponent(sc.reference_path)}`}
                      alt={sc.name}
                      className="h-full w-full object-contain"
                    />
                  ) : (
                    <div className="flex flex-col items-center gap-1 text-slate-600">
                      <ImageIcon className="h-7 w-7" />
                      <span className="text-[11px]">尚未配置无人空景参考板</span>
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap gap-2">
                  <label className="inline-flex min-h-9 flex-1 cursor-pointer items-center justify-center gap-1 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 hover:border-blue-500">
                    <Upload className="h-3.5 w-3.5 shrink-0" />
                    上传空景图
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        handleUploadSceneRef(sc.id, f);
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busyId === `sc-${sc.id}`}
                    onClick={() => handleGenSceneRef(sc.id)}
                    className="inline-flex min-h-9 flex-1 items-center justify-center gap-1 rounded-lg border border-blue-800 bg-blue-950/50 px-2.5 py-1.5 text-xs text-blue-300 hover:bg-blue-900/60 disabled:opacity-50"
                  >
                    <Sparkles className="h-3.5 w-3.5 shrink-0" />
                    {busyId === `sc-${sc.id}` ? "生成中…" : "AI 生成纯空景"}
                  </button>
                </div>

                <textarea
                  key={`scn-desc-${sc.id}-${sc.description}`}
                  rows={2}
                  defaultValue={sc.description}
                  onBlur={(e) => {
                    if (e.target.value !== sc.description) {
                      handleUpdateScene(sc.id, { description: e.target.value });
                    }
                  }}
                  placeholder="英文空景环境描述（失焦自动保存，严禁写人物）…"
                  className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
              </div>
            ))}
            {scenes.length === 0 && (
              <p className="col-span-full py-6 text-center text-xs text-slate-400">
                还没有常驻场景；点击上方「添加场景」录入常驻环境，即可在故事板每镜一键锁定同一场景空景板。
              </p>
            )}
          </div>
        </div>
      ) : (
        <>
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
              key={`chr-look-${c.id}-${c.look}`}
              rows={2}
              defaultValue={c.look}
              onBlur={(e) => {
                if (e.target.value !== c.look) handleUpdate(c.id, { look: e.target.value });
              }}
              placeholder="英文外观描述(失焦自动保存)…"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
            />
            <input
              key={`chr-vtxt-${c.id}-${c.voice_ref_text || ""}`}
              defaultValue={c.voice_ref_text || ""}
              onBlur={(e) => {
                if (e.target.value !== (c.voice_ref_text || "")) {
                  handleUpdate(c.id, { voice_ref_text: e.target.value });
                }
              }}
              placeholder="克隆参考音频的纯普通话原文（供 OmniVoice 精准锁音色去口音，失焦自动保存）…"
              className="w-full rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-200 outline-none focus:border-blue-500"
            />
            <details className="rounded-lg border border-slate-800 bg-slate-950/60 px-2.5 py-2 text-xs">
              <summary className="cursor-pointer select-none font-medium text-slate-300">
                编剧机械语态卡（防全员播音腔 · 暗线/句法/示范原句）
              </summary>
              <div className="mt-2 space-y-2">
                <input
                  key={`chr-vc-motive-${c.id}-${c.voice_card?.secret_motive || ""}`}
                  defaultValue={c.voice_card?.secret_motive || ""}
                  onBlur={(e) =>
                    handleUpdate(c.id, { voice_card: { ...(c.voice_card || {}), secret_motive: e.target.value } })
                  }
                  placeholder="暗线与私心（如：表面顺从，暗中手握军印押票）…"
                  className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
                <input
                  key={`chr-vc-syntax-${c.id}-${c.voice_card?.speech_syntax || ""}`}
                  defaultValue={c.voice_card?.speech_syntax || ""}
                  onBlur={(e) =>
                    handleUpdate(c.id, { voice_card: { ...(c.voice_card || {}), speech_syntax: e.target.value } })
                  }
                  placeholder="句法节奏规则（如：6-14字短反问句，零书面连接词，说话直戳物证）…"
                  className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
                <input
                  key={`chr-vc-deflect-${c.id}-${c.voice_card?.deflection_tactic || ""}`}
                  defaultValue={c.voice_card?.deflection_tactic || ""}
                  onBlur={(e) =>
                    handleUpdate(c.id, { voice_card: { ...(c.voice_card || {}), deflection_tactic: e.target.value } })
                  }
                  placeholder="被逼急时的回避策略（如：立刻拿规矩、封签或上峰公文挡回去）…"
                  className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
                <input
                  key={`chr-vc-forbid-${c.id}-${(c.voice_card?.forbidden_words || []).join("，")}`}
                  defaultValue={(c.voice_card?.forbidden_words || []).join("，")}
                  onBlur={(e) =>
                    handleUpdate(c.id, {
                      voice_card: {
                        ...(c.voice_card || {}),
                        forbidden_words: e.target.value.split(/[,，、]+/).map((s) => s.trim()).filter(Boolean),
                      },
                    })
                  }
                  placeholder="角色禁用词（逗号分隔，如：从长计议，令人震惊，怎么会这样）…"
                  className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
                <textarea
                  key={`chr-vc-anchor-${c.id}-${(c.voice_card?.anchor_lines || []).join("|")}`}
                  rows={2}
                  defaultValue={(c.voice_card?.anchor_lines || []).join("\n")}
                  onBlur={(e) =>
                    handleUpdate(c.id, {
                      voice_card: {
                        ...(c.voice_card || {}),
                        anchor_lines: e.target.value.split(/\n+/).map((s) => s.trim()).filter(Boolean),
                      },
                    })
                  }
                  placeholder="2~3 句标杆示范原句（每行一句，AI 模仿此角色真实口吻最有效）…"
                  className="w-full rounded border border-slate-800 bg-slate-900 px-2 py-1 text-xs text-slate-200 outline-none focus:border-blue-500"
                />
              </div>
            </details>
            <CharacterLoraPanel character={c} onUnauthorized={onUnauthorized} onChanged={onChanged} />
          </div>
        ))}
        {characters.length === 0 && (
          <p className="col-span-full py-6 text-center text-xs text-slate-400">
            还没有角色；可手动新建，或在「故事板工作室」运行一次 AI 剧本拆镜自动提取角色。
          </p>
        )}
      </div>
        </>
      )}
    </div>
  );
}
