import { Globe } from "lucide-react";
import { UnauthorizedError } from "../../api/client";
import { studioApi, type StudioSettings } from "../../api/studio";

interface Props {
  form: StudioSettings;
  setForm: (next: StudioSettings) => void;
  onNotice: (notice: { text: string; ok: boolean } | null) => void;
  onUnauthorized: () => void;
}

export function SettingsPublishCdnSection({ form, setForm, onNotice, onUnauthorized }: Props) {
  return (
    <>
      <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
        <h2 className="text-sm font-semibold text-slate-100">5. 多平台自动分发代理（本机 Mac 浏览器 / biliup 桥接）</h2>
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              本机分发代理地址（本机用 http://127.0.0.1:8776；线上演播台留空走拉模式即可）
            </label>
            <input
              value={form.publish_agent_url || ""}
              onChange={(e) => setForm({ ...form, publish_agent_url: e.target.value })}
              placeholder="http://127.0.0.1:8776 或留空启用拉模式"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              代理鉴权 Token {form.publish_agent_token_set ? "（已保存，留空则保持不变）" : "（见 ~/.secrets/filmkit_publish_token）"}
            </label>
            <input
              type="password"
              value={form.publish_agent_token || ""}
              onChange={(e) => setForm({ ...form, publish_agent_token: e.target.value })}
              placeholder={form.publish_agent_token_set ? "••••••••" : "Bearer Token"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">默认分发推送模式</label>
            <select
              value={form.publish_default_mode || "draft"}
              onChange={(e) =>
                setForm({ ...form, publish_default_mode: e.target.value as StudioSettings["publish_default_mode"] })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="draft">自动上传填表保存草稿（推荐最稳，人工复核后发）</option>
              <option value="publish">自动提交/定时发布</option>
            </select>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.publish_dedup_remux ?? true}
              onChange={(e) => setForm({ ...form, publish_dedup_remux: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">为每个目标平台自动执行 FFmpeg 无损重封（独立容器指纹与 SHA-256，防止全网同文件判搬运限流）</span>
          </label>
        </div>
      </div>

      <div className="min-w-0 space-y-4 rounded-xl border border-slate-800 bg-slate-900 p-4 sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-100">
            <Globe className="h-4 w-4 text-cyan-400" />
            对象存储 CDN 边缘加速与自适应 HLS 流（MinIO / S3 / R2 / OSS）
          </div>
          <button
            type="button"
            onClick={async () => {
              onNotice(null);
              try {
                await studioApi.updateSettings(form);
                const r = await studioApi.probeCdn();
                onNotice({
                  text: r.ok
                    ? `对象存储连通正常：${r.endpoint}/${r.bucket}/${r.prefix} (${r.detail})`
                    : `对象存储连通失败：${r.detail}`,
                  ok: r.ok,
                });
              } catch (err) {
                if (err instanceof UnauthorizedError) return onUnauthorized();
                onNotice({ text: err instanceof Error ? err.message : "对象存储测试失败", ok: false });
              }
            }}
            className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-cyan-300 hover:border-cyan-500"
          >
            保存并测试 S3/MinIO 连通
          </button>
        </div>
        <p className="text-xs leading-relaxed text-slate-400">
          成片支持 2 秒分片自适应 HLS 流（外网手机端秒级拖动），配置 MinIO / S3 / R2 后可将 HLS 与 MP4 自动同步到对象存储，公网访问自动 302 边缘加速分发。
        </p>
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-400">S3 / MinIO 端点地址</label>
            <input
              value={form.cdn_s3_endpoint || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_endpoint: e.target.value })}
              placeholder="http://minio.memento.svc.cluster.local:9000"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Bucket / 前缀（默认 memento / filmkit-cdn）</label>
            <div className="grid grid-cols-2 gap-2">
              <input
                value={form.cdn_s3_bucket || "memento"}
                onChange={(e) => setForm({ ...form, cdn_s3_bucket: e.target.value })}
                placeholder="memento"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-slate-100"
              />
              <input
                value={form.cdn_s3_prefix || "filmkit-cdn"}
                onChange={(e) => setForm({ ...form, cdn_s3_prefix: e.target.value })}
                placeholder="filmkit-cdn"
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-slate-100"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Access Key {form.cdn_s3_access_key_set ? "（已保存，留空保持不变）" : ""}
            </label>
            <input
              type="password"
              value={form.cdn_s3_access_key || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_access_key: e.target.value })}
              placeholder={form.cdn_s3_access_key_set ? "••••••••" : "S3 / MinIO Access Key"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              Secret Key {form.cdn_s3_secret_key_set ? "（已保存，留空保持不变）" : ""}
            </label>
            <input
              type="password"
              value={form.cdn_s3_secret_key || ""}
              onChange={(e) => setForm({ ...form, cdn_s3_secret_key: e.target.value })}
              placeholder={form.cdn_s3_secret_key_set ? "••••••••" : "S3 / MinIO Secret Key"}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">公网 CDN 加速域名（可选，配置后 HLS 与在线观看自动 302 边缘直出）</label>
            <input
              value={form.cdn_public_base_url || ""}
              onChange={(e) => setForm({ ...form, cdn_public_base_url: e.target.value })}
              placeholder="https://cdn.example.com/memento"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.cdn_auto_upload)}
              onChange={(e) => setForm({ ...form, cdn_auto_upload: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">秒级快封落地后自动生成 2 秒 HLS 分片并同步上传到对象存储 CDN</span>
          </label>
        </div>
      </div>
    </>
  );
}
