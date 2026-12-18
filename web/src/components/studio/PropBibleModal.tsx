import { useEffect, useState } from "react";
import { Loader2, Plus, Shield, Sparkles, Trash2, Upload, X } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type Project } from "../../api/studio";

interface PropItem {
  id: string;
  project_id: string;
  name: string;
  category: "weapon" | "gear" | "vehicle" | "artifact";
  description: string;
  reference_path: string;
  reference_url: string;
}

interface Props {
  project: Project;
  open: boolean;
  onClose: () => void;
  onUnauthorized: () => void;
}

const CAT_LABELS: Record<string, string> = {
  weapon: "武器枪械",
  gear: "战术装备/盔甲",
  vehicle: "载具战马",
  artifact: "关键信物/道具",
};

export function PropBibleModal({ project, open, onClose, onUnauthorized }: Props) {
  const [items, setItems] = useState<PropItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [category, setCategory] = useState<"weapon" | "gear" | "vehicle" | "artifact">("weapon");
  const [description, setDescription] = useState("");
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setNotice(null);
    studioApi
      .listProjectProps(project.id)
      .then((res) => {
        if (alive) setItems(res.props || []);
      })
      .catch((err) => {
        if (!alive) return;
        if (err instanceof UnauthorizedError) return onUnauthorized();
        setNotice({ text: err instanceof Error ? err.message : "加载道具装备库失败", ok: false });
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [open, project.id, onUnauthorized]);

  if (!open) return null;

  async function handleCreate() {
    if (!name.trim()) return;
    setBusyId("create");
    setNotice(null);
    try {
      const res = await studioApi.createProjectProp(project.id, {
        name: name.trim(),
        category,
        description: description.trim(),
      });
      setItems((prev) => [...prev, res.prop as PropItem]);
      setName("");
      setDescription("");
      setNotice({ text: `已录入道具「${res.prop.name}」，可点击 AI 生成标准参考图锁死跨镜外形`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "新增道具失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleGenRef(prid: string) {
    setBusyId(`gen:${prid}`);
    setNotice(null);
    try {
      const res = await studioApi.generatePropRef(prid);
      setItems((prev) =>
        prev.map((x) =>
          x.id === prid
            ? { ...x, reference_path: res.prop.reference_path, reference_url: res.prop.reference_url }
            : x
        )
      );
      setNotice({ text: `已生成「${res.prop.name}」标准中性光影参考照`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "生成参考图失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleUploadRef(prid: string, file: File) {
    setBusyId(`up:${prid}`);
    setNotice(null);
    try {
      const res = await studioApi.uploadPropRef(prid, file);
      setItems((prev) =>
        prev.map((x) =>
          x.id === prid
            ? { ...x, reference_path: res.prop.reference_path, reference_url: res.prop.reference_url }
            : x
        )
      );
      setNotice({ text: `已上传「${res.prop.name}」参考图`, ok: true });
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
      setNotice({ text: err instanceof Error ? err.message : "上传失败", ok: false });
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(prid: string) {
    setBusyId(`del:${prid}`);
    try {
      await studioApi.deleteProjectProp(prid);
      setItems((prev) => prev.filter((x) => x.id !== prid));
    } catch (err) {
      if (err instanceof UnauthorizedError) return onUnauthorized();
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/85 p-3 sm:p-5">
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-slate-700/80 bg-slate-900 text-slate-100 shadow-2xl">
        <div className="flex items-center justify-between gap-3 border-b border-slate-800 px-4 py-3.5 sm:px-5">
          <div className="flex min-w-0 items-center gap-2.5">
            <Shield className="h-4 w-4 shrink-0 text-amber-400" />
            <div className="min-w-0">
              <h3 className="truncate text-sm font-semibold">核心武器与装备圣经（Prop Bible）</h3>
              <p className="truncate text-xs text-slate-400">
                锁死枪械、战术装备、宋代盔甲、载具与关键信物外形，彻底杜绝跨镜变形与串款
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-slate-700 bg-slate-950 text-slate-300 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
          {notice && (
            <div
              className={`rounded-xl border px-3.5 py-2.5 text-xs ${
                notice.ok
                  ? "border-emerald-700/70 bg-emerald-950/60 text-emerald-200"
                  : "border-rose-700/70 bg-rose-950/60 text-rose-200"
              }`}
            >
              {notice.text}
            </div>
          )}

          {/* 新增道具表单 */}
          <div className="grid grid-cols-1 gap-2.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3.5 sm:grid-cols-12">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="名称（如：191战术突击步枪 / 宋代铁札步人甲）"
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none sm:col-span-4"
            />
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value as PropItem["category"])}
              className="rounded-lg border border-slate-700 bg-slate-900 px-2.5 py-2 text-xs text-slate-100 sm:col-span-2"
            >
              {Object.entries(CAT_LABELS).map(([k, v]) => (
                <option key={k} value={k}>
                  {v}
                </option>
              ))}
            </select>
            <input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="外观细节描述（材质、配色、配件如全息瞄具/哑光烤蓝钢）"
              className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs text-slate-100 focus:border-amber-500 focus:outline-none sm:col-span-4"
            />
            <button
              type="button"
              disabled={busyId === "create" || !name.trim()}
              onClick={handleCreate}
              className="inline-flex min-h-9 items-center justify-center gap-1 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-45 sm:col-span-2"
            >
              {busyId === "create" ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
              录入道具
            </button>
          </div>

          {loading ? (
            <div className="flex items-center justify-center gap-2 py-10 text-xs text-slate-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              正在加载道具装备圣经…
            </div>
          ) : items.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-800 py-10 text-center text-xs text-slate-500">
              当前项目尚未录入武器或核心道具，在上方添加后可一键生成标准参考图
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {items.map((item) => (
                <div
                  key={item.id}
                  className="flex flex-col justify-between gap-2.5 rounded-xl border border-slate-800 bg-slate-950/70 p-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-100">{item.name}</div>
                        <span className="mt-0.5 inline-block rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-amber-300">
                          {CAT_LABELS[item.category] || item.category}
                        </span>
                      </div>
                      <button
                        type="button"
                        disabled={busyId === `del:${item.id}`}
                        onClick={() => handleDelete(item.id)}
                        className="rounded p-1 text-slate-500 hover:bg-rose-950/50 hover:text-rose-300"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <div className="flex aspect-square items-center justify-center overflow-hidden rounded-lg border border-slate-800 bg-slate-900">
                      {item.reference_url ? (
                        <img
                          src={item.reference_url}
                          alt={item.name}
                          className="h-full w-full object-cover"
                        />
                      ) : (
                        <span className="px-3 text-center text-[11px] text-slate-500">
                          暂无参考图（点击下方 AI 生成或上传）
                        </span>
                      )}
                    </div>
                    {item.description && (
                      <p className="line-clamp-2 text-[11px] text-slate-400">{item.description}</p>
                    )}
                  </div>
                  <div className="grid grid-cols-2 gap-1.5">
                    <button
                      type="button"
                      disabled={busyId !== null}
                      onClick={() => handleGenRef(item.id)}
                      className="inline-flex min-h-8 items-center justify-center gap-1 rounded-lg border border-amber-700/80 bg-amber-950/50 px-2 py-1 text-[11px] font-medium text-amber-200 hover:bg-amber-900/50 disabled:opacity-45"
                    >
                      {busyId === `gen:${item.id}` ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Sparkles className="h-3 w-3" />
                      )}
                      AI出参考图
                    </button>
                    <label className="inline-flex min-h-8 cursor-pointer items-center justify-center gap-1 rounded-lg border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300 hover:border-slate-500">
                      <Upload className="h-3 w-3" />
                      上传参考
                      <input
                        type="file"
                        accept="image/*"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) handleUploadRef(item.id, f);
                          e.target.value = "";
                        }}
                      />
                    </label>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
