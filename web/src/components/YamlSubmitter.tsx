import { useState } from "react";
import { Play } from "lucide-react";
import { api, type TaskItem } from "../api/client";

interface Props {
  yamlText: string;
  onYamlChange: (value: string) => void;
  configs: string[];
  onRefreshConfigs: () => void;
  onSubmitted: (task: TaskItem) => void;
  onUnauthorized: () => void;
}

export function YamlSubmitter({
  yamlText,
  onYamlChange,
  configs,
  onRefreshConfigs,
  onSubmitted,
  onUnauthorized,
}: Props) {
  const [host, setHost] = useState("");
  const [priority, setPriority] = useState(0);
  const [selectedCfg, setSelectedCfg] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<{ text: string; ok: boolean } | null>(null);

  async function handleLoad() {
    const file = selectedCfg || configs[0];
    if (!file) return;
    try {
      const res = await api.getConfig(file);
      onYamlChange(res.content);
      setNotice({ text: `已载入 ${file}`, ok: true });
    } catch (err) {
      if (err instanceof Error && err.name === "UnauthorizedError") {
        onUnauthorized();
        return;
      }
      setNotice({ text: err instanceof Error ? err.message : "载入失败", ok: false });
    }
  }

  async function handleSubmit() {
    if (!yamlText.trim()) {
      setNotice({ text: "YAML 配置不能为空", ok: false });
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      await api.saveConfig(yamlText);
      const res = await api.submitTask({
        config_text: yamlText,
        host: host.trim() || "local",
        priority,
      });
      onRefreshConfigs();
      const created = res.task || res.tasks?.[0];
      if (created) {
        setNotice({ text: "已保存配置并入队", ok: true });
        onSubmitted(created);
      } else {
        setNotice({ text: "入队完成", ok: true });
      }
    } catch (err) {
      if (err instanceof Error && err.name === "UnauthorizedError") {
        onUnauthorized();
        return;
      }
      setNotice({ text: `提交失败: ${err instanceof Error ? err.message : String(err)}`, ok: false });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <div className="sm:col-span-3">
          <label className="mb-1 block text-xs text-slate-400">
            执行模式 / ComfyUI 地址 (external 模式留空即可)
          </label>
          <input
            value={host}
            onChange={(e) => setHost(e.target.value)}
            placeholder="local (external 模式无需 ComfyUI)"
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-400">优先级</label>
          <input
            type="number"
            value={priority}
            onChange={(e) => setPriority(Number(e.target.value) || 0)}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 outline-none focus:border-blue-500"
          />
        </div>
      </div>

      <div>
        <label className="mb-1 block text-xs text-slate-400">分镜配置 (YAML)</label>
        <textarea
          rows={10}
          value={yamlText}
          onChange={(e) => onYamlChange(e.target.value)}
          spellCheck={false}
          placeholder={"title: ep01\nengine: external\nshots:\n  - image: ../assets/ep01/ep01_shot01_panel.png\n    duration: 3.5\n    dialogue: '主角: 开始吧'"}
          className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-100 outline-none focus:border-blue-500"
        />
      </div>

      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <button
          type="button"
          disabled={busy}
          onClick={handleSubmit}
          className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-500 disabled:opacity-50"
        >
          <Play className="h-4 w-4" />
          {busy ? "提交中…" : "保存并提交出片"}
        </button>

        <div className="flex flex-1 gap-2">
          <select
            value={selectedCfg || configs[0] || ""}
            onChange={(e) => setSelectedCfg(e.target.value)}
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            {configs.map((f) => (
              <option key={f} value={f}>
                {f}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={handleLoad}
            className="shrink-0 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-xs font-medium text-slate-200 hover:border-blue-500"
          >
            载入
          </button>
        </div>
      </div>

      {notice && (
        <p className={`text-xs ${notice.ok ? "text-emerald-400" : "text-red-400"}`}>
          {notice.text}
        </p>
      )}
    </div>
  );
}
