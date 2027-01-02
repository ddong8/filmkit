import { Cpu, PlugZap, Video } from "lucide-react";
import { isVolcArkVideoSettings, type StudioSettings } from "../../api/studio";

interface Props {
  form: StudioSettings;
  setForm: (next: StudioSettings) => void;
  showAdvanced: boolean;
  comfyProbe: string;
  onProbeComfy: () => void;
}

export function SettingsComputeVideoSection({
  form,
  setForm,
  showAdvanced,
  comfyProbe,
  onProbeComfy,
}: Props) {
  return (
      <div className="space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-4">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-blue-400" />
          <h2 className="text-sm font-semibold text-slate-100">3. 云算力（Colab Pro）、超分画质与单镜图生视频（I2V）</h2>
        </div>

        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            value={form.comfy_host}
            onChange={(e) => setForm({ ...form, comfy_host: e.target.value })}
            placeholder="http://comfyui-host:8188 或 Colab 隧道地址（启动云算力后自动回填）"
            className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          />
          <button
            type="button"
            onClick={onProbeComfy}
            className="inline-flex min-h-10 shrink-0 items-center justify-center gap-1.5 rounded-lg border border-slate-700 bg-slate-950 px-4 py-2 text-xs font-medium text-slate-200 hover:border-blue-500"
          >
            <PlugZap className="h-4 w-4" />
            测试连通性
          </button>
        </div>
        {comfyProbe && <p className="text-xs text-slate-300">{comfyProbe}</p>}

        {showAdvanced && (
        <div className="grid grid-cols-1 gap-3 border-t border-slate-800 pt-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs text-slate-400">SeedVR2 视频超分画质档位</label>
            <select
              value={form.upscale_model || "7b_fp16"}
              onChange={(e) => setForm({ ...form, upscale_model: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="7b_fp16">SeedVR2 7B FP16（最高画质无损，A100 40G 推荐）</option>
              <option value="7b_sharp_fp16">SeedVR2 7B Sharp FP16（极致锐利，风景/建筑特化）</option>
              <option value="7b_int8">SeedVR2 7B INT8（均衡高清，24G L4/4090 适用）</option>
              <option value="3b_int8">SeedVR2 3B INT8（高速轻量）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">云算力默认模型包</label>
            <select
              value={form.compute_models || "h3_bf16,h3_ref2va_bf16,seedvr2_fp16"}
              onChange={(e) => setForm({ ...form, compute_models: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="h3_bf16,h3_ref2va_bf16,seedvr2_fp16">MiniMax-H3 BF16 高精 + ref2va BF16 声纹锁 + Qwen3-VL INT8 + SeedVR2 FP16（80G/96G 旗舰推荐）</option>
              <option value="h3_bf16,h3_ref2va_bf16,latentsync,seedvr2_fp16">MiniMax-H3 BF16 + ref2va + LatentSync 像素口型重驱动 + SeedVR2 FP16（全能电影套装）</option>
              <option value="h3_bf16,h3_ref2va_bf16">仅 MiniMax-H3 BF16 高精 + ref2va BF16（先出 768P 剧情版）</option>
              <option value="h3,h3_ref2va,seedvr2_fp16">MiniMax-H3 INT8 速出 + ref2va 声纹锁 + SeedVR2 7B FP16（省时/双路）</option>
              <option value="h3,seedvr2_fp16">MiniMax-H3 INT8 + SeedVR2 7B FP16 1080P</option>
              <option value="h3,seedvr2">MiniMax-H3 INT8 + SeedVR2 7B INT8（24G L4 均衡版）</option>
              <option value="infinitetalk,seedvr2_fp16">InfiniteTalk 对口型 + Wan 2.1 I2V + SeedVR2 7B FP16</option>
              <option value="infinitetalk">仅 InfiniteTalk 单/多人对口型 + Wan 2.1 I2V</option>
              <option value="seedvr2_fp16">仅 SeedVR2 7B FP16 最高画质超分</option>
              <option value="wan22_i2v,seedvr2_fp16">Wan 2.2 I2V + SeedVR2 7B FP16（A100）</option>
              <option value="seedvr2">仅 SeedVR2 7B INT8 超分</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">Colab Google Drive 模型缓存目录</label>
            <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
              <label className="inline-flex shrink-0 items-center gap-1.5 text-xs text-slate-300">
                <input
                  type="checkbox"
                  checked={form.compute_gdrive_cache ?? true}
                  onChange={(e) => setForm({ ...form, compute_gdrive_cache: e.target.checked })}
                  className="h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-500"
                />
                启用缓存
              </label>
              <input
                type="text"
                value={form.compute_gdrive_dir || "/content/drive/MyDrive/filmkit_models"}
                onChange={(e) => setForm({ ...form, compute_gdrive_dir: e.target.value })}
                disabled={!(form.compute_gdrive_cache ?? true)}
                placeholder="/content/drive/MyDrive/filmkit_models"
                className="w-full min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">云算力调度方式</label>
            <select
              value={form.compute_provider || "auto"}
              onChange={(e) =>
                setForm({
                  ...form,
                  compute_provider: e.target.value as StudioSettings["compute_provider"],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="auto">自动（优先官方 Colab 命令行，无人值守；未授权时用浏览器 MCP）</option>
              <option value="colab_cli">官方 Colab 命令行（直接申请 GPU，不需要浏览器）</option>
              <option value="colab_mcp">Colab Pro 本机浏览器 MCP（需开着 Chrome、手动切 GPU）</option>
              <option value="ssh_gpu">常驻独立 GPU（AutoDL / RunPod / 内网 SSH 固定隧道，零 503 零掉线）</option>
              <option value="manual">仅手动固定 ComfyUI 地址</option>
            </select>
          </div>
          {form.compute_provider === "ssh_gpu" && (
            <div className="grid grid-cols-1 gap-2 rounded-lg border border-blue-900/60 bg-slate-950/70 p-3 sm:col-span-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 主机地址</label>
                <input
                  value={form.compute_ssh_host ?? ""}
                  onChange={(e) => setForm({ ...form, compute_ssh_host: e.target.value })}
                  placeholder="192.168.1.50 或 connect.autodl.com"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 端口</label>
                <input
                  type="number"
                  min={1}
                  max={65535}
                  value={form.compute_ssh_port ?? 22}
                  onChange={(e) => setForm({ ...form, compute_ssh_port: Number(e.target.value) || 22 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">SSH 用户名</label>
                <input
                  value={form.compute_ssh_user ?? "root"}
                  onChange={(e) => setForm({ ...form, compute_ssh_user: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">私钥路径（留空走默认密钥）</label>
                <input
                  value={form.compute_ssh_key_path ?? ""}
                  onChange={(e) => setForm({ ...form, compute_ssh_key_path: e.target.value })}
                  placeholder="~/.ssh/id_ed25519"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">远端 ComfyUI 端口</label>
                <input
                  type="number"
                  value={form.compute_ssh_remote_comfy_port ?? 8188}
                  onChange={(e) => setForm({ ...form, compute_ssh_remote_comfy_port: Number(e.target.value) || 8188 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">远端控制端口（0=不转发）</label>
                <input
                  type="number"
                  value={form.compute_ssh_remote_ctrl_port ?? 8199}
                  onChange={(e) => setForm({ ...form, compute_ssh_remote_ctrl_port: Math.max(0, Number(e.target.value) || 0) })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                />
              </div>
            </div>
          )}
          <div>
            <label className="mb-1 block text-xs text-slate-400">申请 GPU 的优先顺序（没容量或额度就换下一个）</label>
            <input
              value={form.compute_colab_gpus ?? "G4,A100,H100"}
              onChange={(e) => setForm({ ...form, compute_colab_gpus: e.target.value })}
              placeholder="G4,A100,H100"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              队列空闲自动关机（分钟，0 表示不自动关机）
            </label>
            <input
              type="number"
              min={0}
              max={240}
              value={form.compute_auto_shutdown_min ?? 15}
              onChange={(e) =>
                setForm({ ...form, compute_auto_shutdown_min: Math.max(0, Number(e.target.value) || 0) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              每小时计算单元估算速率（A100 约 12 / L4 约 4）
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={100}
              value={form.compute_hourly_cu_rate ?? 12}
              onChange={(e) =>
                setForm({ ...form, compute_hourly_cu_rate: Math.max(0, Number(e.target.value) || 0) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              本机 colab-mcp 路径（留空自动查找）
            </label>
            <input
              value={form.compute_colab_mcp_bin || ""}
              onChange={(e) => setForm({ ...form, compute_colab_mcp_bin: e.target.value })}
              placeholder="/Users/haixingdong/.local/bin/colab-mcp"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              多路并发超分 Worker 地址（逗号分隔，大显存 G4 / A100 80G 双路启动时自动回填）
            </label>
            <input
              value={form.comfy_worker_hosts || ""}
              onChange={(e) => setForm({ ...form, comfy_worker_hosts: e.target.value })}
              placeholder="https://w1.trycloudflare.com,https://w2.trycloudflare.com"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.upscale_enabled)}
              onChange={(e) => setForm({ ...form, upscale_enabled: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
                  <span className="min-w-0">合成时为已确认的剧情和画面启用 1080P 超分。新拍或换镜后，请先复核画面。</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.require_script_approval_before_shoot)}
              onChange={(e) => setForm({ ...form, require_script_approval_before_shoot: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">每次开拍前必须人工审定当前剧本，改稿后再次确认。开启时优先于下方的风险复核。</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0 accent-blue-600"
              disabled={Boolean(form.require_script_approval_before_shoot)}
              checked={form.review_story_risks_before_shoot !== false}
              onChange={e => setForm({ ...form, review_story_risks_before_shoot: e.target.checked })} />
            <span>自动检查剧本风险。遇到台词念不完，或开场不清晰且有多处节奏问题时暂停拍摄，先请导演复核。</span>
          </label>
          <div>
            <label className="mb-1 block text-xs text-slate-400">超分色彩校正（防面部出油）</label>
            <select
              value={form.upscale_color_correction || "wavelet"}
              onChange={(e) => setForm({ ...form, upscale_color_correction: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="wavelet">wavelet（柔和防油光，真人微电影推荐）</option>
              <option value="lab">lab（高反差经典）</option>
              <option value="adain">adain（自适应统计匹配）</option>
              <option value="none">none（关闭色彩校正）</option>
            </select>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:items-center">
            <input
              type="checkbox"
              checked={form.upscale_matte_blend ?? true}
              onChange={(e) => setForm({ ...form, upscale_matte_blend: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 sm:mt-0"
            />
            <span className="min-w-0">超分高光抑制哑光融合（保留 1080P 细节同时压制额头/鼻梁油光反光）</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.auto_voice_anchor ?? true}
              onChange={(e) => setForm({ ...form, auto_voice_anchor: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">H3 自动角色声纹锚定（首个说话镜头自动截取 3~4.5s 原声写入角色库，后续同角色自动切换 ref2va 锁死声线）</span>
          </label>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 权重精度档位
            </label>
            <select
              value={form.h3_precision || "bf16"}
              onChange={(e) => setForm({ ...form, h3_precision: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="bf16">BF16 高精无量化（40G + Qwen3-VL INT8，80G/96G 旗舰画质）</option>
              <option value="int8">INT8 轻量提速（21G + NVFP4，24G 卡或双路速出）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 原生生成画质
            </label>
            <select
              value={form.h3_resolution || "768p"}
              onChange={(e) => setForm({ ...form, h3_resolution: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="768p">768P 官方原生高清（768x1344 竖屏 / 1344x768 横屏，推荐）</option>
              <option value="576p">576P 剧情速出（576x1024 竖屏，约快 1.8x）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 推理提速档位
            </label>
            <select
              value={form.h3_speed_tier || "custom"}
              onChange={(e) => setForm({ ...form, h3_speed_tier: e.target.value })}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="custom">自定义（按下方手动步数与 TeaCache 开关）</option>
              <option value="quality">画质旗舰档（24 步，关闭 TeaCache）</option>
              <option value="balanced">均衡提速档（20 步 + 保守 TeaCache 0.08，提速约 35%）</option>
              <option value="fast">极速出片档（18 步 + TeaCache 0.11，提速约 45%）</option>
            </select>
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              MiniMax-H3 采样步数（BF16 + 768P 推荐 24 步，12~30）
            </label>
            <input
              type="number"
              min={12}
              max={30}
              value={form.h3_steps ?? 24}
              onChange={(e) =>
                setForm({ ...form, h3_steps: Math.max(12, Math.min(30, Number(e.target.value) || 24)) })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <label className="flex items-start gap-2.5 rounded-lg border border-emerald-500/35 bg-emerald-950/25 p-3 text-xs leading-relaxed text-emerald-100 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.h3_pure_native ?? true}
              onChange={(e) =>
                setForm({
                  ...form,
                  h3_pure_native: e.target.checked,
                  ...(e.target.checked
                    ? {
                        h3_steps: form.h3_steps && form.h3_steps >= 20 ? form.h3_steps : 24,
                        compute_h3_safe_sage_attention: false,
                        compute_h3_teacache: false,
                        h3_sol_vae_enabled: false,
                        h3_sol_attn_enabled: false,
                        h3_realism_loras: false,
                        h3_fl2va_turbo8_enabled: false,
                        h3_sched_sol_attn_enabled: false,
                        h3_liteca_enabled: false,
                        h3_spectrum_enabled: false,
                      }
                    : {}),
                })
              }
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-emerald-500/60 bg-slate-950 accent-emerald-500"
            />
            <span className="min-w-0">
              <span className="font-medium text-emerald-200">纯净原生 MiniMax-H3 直出模式（推荐默认）</span>
              <span className="mt-0.5 block text-[11px] text-emerald-200/80">
                严格按官方 24 步 BF16 全精度直出，关闭一切 LoRA、稀疏注意力、特征缓存、强制运镜改写与合成 TTS 声纹锚点，最大化保留原生电影质感与真人演技声线；关闭此开关后下方实验提速项才会生效。
              </span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.compute_dual_worker ?? true}
              onChange={(e) => setForm({ ...form, compute_dual_worker: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">大显存 GPU（&gt;=75GB，如 Colab G4 96GB / A100 80GB）自动启动双路 ComfyUI Worker（8188 + 8189），支持 2x 并行 1080P 超分</span>
          </label>
          <label
            className={`flex items-start gap-2 text-xs leading-relaxed sm:col-span-2 ${
              (form.h3_pure_native ?? true) ? "opacity-45 text-slate-400" : "text-slate-300"
            }`}
          >
            <input
              type="checkbox"
              disabled={form.h3_pure_native ?? true}
              checked={form.compute_h3_safe_sage_attention ?? false}
              onChange={(e) => setForm({ ...form, compute_h3_safe_sage_attention: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">实验加速：启用 H3 SafeSageAttention FP8 CUDA 补丁（默认关闭，需先关闭纯净原生直出）</span>
          </label>
          <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">成片原生帧率 (FPS)</label>
              <select
                value={form.output_fps ?? 24}
                onChange={(e) => setForm({ ...form, output_fps: Number(e.target.value) || 24 })}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value={24}>24fps 电影原生（推荐，零抽帧抖动）</option>
                <option value={30}>30fps 轻综艺/现代快节奏</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">Turbo 8 步草稿快抽轮数（0=关闭）</label>
              <input
                type="number"
                min={0}
                max={6}
                disabled={form.h3_pure_native ?? true}
                value={form.h3_turbo_draft_takes ?? 0}
                onChange={(e) =>
                  setForm({ ...form, h3_turbo_draft_takes: Math.max(0, Math.min(6, Number(e.target.value) || 0)) })
                }
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-45"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">确认剧情后 1080P 超分后端</label>
              <select
                value={form.h3_upscale_engine || "seedvr2"}
                onChange={(e) => setForm({ ...form, h3_upscale_engine: e.target.value })}
                className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="seedvr2">SeedVR2 7B 视频超分（默认，高保真细节）</option>
                <option value="h3_latent">MiniMax-H3 原生 3D 潜空间超分</option>
              </select>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-3">
              <input
                type="checkbox"
                checked={form.h3_scene_mode ?? true}
                onChange={(e) => setForm({ ...form, h3_scene_mode: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">默认启用 H3 整场戏原生多镜头模式（11~13s 连续多轮对戏，杜绝单句碎镜拼凑感）</span>
            </label>
            <label className={`flex items-start gap-2 text-xs leading-relaxed ${(form.h3_pure_native ?? true) ? "opacity-45 text-slate-400" : "text-slate-300"}`}>
              <input
                type="checkbox"
                disabled={form.h3_pure_native ?? true}
                checked={form.h3_sol_vae_enabled ?? false}
                onChange={(e) => setForm({ ...form, h3_sol_vae_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">实验：蒸馏 Sol-H3-VAE 解码</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_save_video_latent ?? true}
                onChange={(e) => setForm({ ...form, h3_save_video_latent: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">随片落盘 24ch 原始 Latent</span>
            </label>
            <label className={`flex items-start gap-2 text-xs leading-relaxed ${(form.h3_pure_native ?? true) ? "opacity-45 text-slate-400" : "text-slate-300"}`}>
              <input
                type="checkbox"
                disabled={form.h3_pure_native ?? true}
                checked={form.h3_auto_character_loras ?? false}
                onChange={(e) => setForm({ ...form, h3_auto_character_loras: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">实验：自动装配角色 H3 LoRA</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_face_closeup_refs ?? true}
                onChange={(e) => setForm({ ...form, h3_face_closeup_refs: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">自动附带 1024px 大脸特写锁脸</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.h3_multi_angle_refs ?? true}
                onChange={(e) => setForm({ ...form, h3_multi_angle_refs: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">自动挂载 3/4 侧脸多角度参考照</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(form.h3_sol_attn_enabled)}
                onChange={(e) => setForm({ ...form, h3_sol_attn_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">启用 SolAttentionPatch 稀疏加速</span>
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-3 sm:col-span-2">
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(form.compute_h3_teacache)}
                onChange={(e) => setForm({ ...form, compute_h3_teacache: e.target.checked })}
                className="h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span>提速档 C（可选）：启用 ComfyUI-TeaCache 跳步缓存</span>
            </label>
            <div className="flex items-center gap-1.5 text-xs text-slate-400">
              <span className="shrink-0">阈值</span>
              <input
                type="number"
                step="0.01"
                min={0.05}
                max={0.2}
                value={form.compute_h3_teacache_thresh ?? 0.1}
                disabled={!form.compute_h3_teacache}
                onChange={(e) =>
                  setForm({
                    ...form,
                    compute_h3_teacache_thresh: Math.max(0.05, Math.min(0.2, Number(e.target.value) || 0.1)),
                  })
                }
                className="w-20 rounded-lg border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={form.compute_colab_auto_attach ?? true}
              onChange={(e) => setForm({ ...form, compute_colab_auto_attach: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">Colab 自动接管云端活跃 GPU 实例（CLI 遇 503 时自动扫描并挂接浏览器已开的 G4/A100，免手动绑定）</span>
          </label>
          <div className="min-w-0 space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
            <label className="flex items-start gap-2 text-xs font-medium leading-relaxed text-slate-200">
              <input
                type="checkbox"
                checked={form.vlm_qc_enabled ?? true}
                onChange={(e) => setForm({ ...form, vlm_qc_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">在线画面质检与自动重拍。连接超时只重试评分，仍无结果时标记为待复核。</span>
            </label>
            <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">质检模型（支持 auto 动态优选）</label>
                <input
                  value={form.vlm_qc_model ?? "auto"}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  onChange={(e) => setForm({ ...form, vlm_qc_model: e.target.value })}
                  placeholder="auto"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">最低及格分 (0~10)</label>
                <input
                  type="number"
                  step="0.5"
                  min={4}
                  max={9.5}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_min_score ?? 7.0}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      vlm_qc_min_score: Math.max(4, Math.min(9.5, Number(e.target.value) || 7.0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">单镜重抽上限 (0~2)</label>
                <input
                  type="number"
                  min={0}
                  max={2}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_max_retries ?? 1}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      vlm_qc_max_retries: Math.max(0, Math.min(2, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label htmlFor="vlm-network-retries" className="mb-1 block text-[11px] text-slate-400">画面评分连接重试次数（0～2）</label>
                <input
                  id="vlm-network-retries"
                  type="number"
                  min={0}
                  max={2}
                  disabled={!(form.vlm_qc_enabled ?? true)}
                  value={form.vlm_qc_network_retries ?? 1}
                  onChange={(e) => setForm({ ...form, vlm_qc_network_retries: Math.max(0, Math.min(2, Math.trunc(Number(e.target.value) || 0))) })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-[11px] text-slate-400">未通过或待复核的素材</label>
                <select
                  value={form.qc_fail_policy ?? "block_render"}
                  onChange={(e) => setForm({ ...form, qc_fail_policy: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="block_render">保留画面并标红，合成成片与批量超分前拦截（推荐）</option>
                  <option value="warn">只提示，不拦截</option>
                  <option value="block">生成时直接丢弃，不保留画面</option>
                </select>
              </div>
            </div>
            <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2.5 [&>*]:min-w-0 sm:grid-cols-3">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-200 sm:col-span-2">
                <input
                  type="checkbox"
                  checked={form.asr_qc_enabled ?? true}
                  onChange={(e) => setForm({ ...form, asr_qc_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">热卡原生对白 ASR 普通话听写质检（吞字、漏句或口音漂移时自动趁热卡换 seed 重抽）</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">ASR 逐字覆盖门槛 (0.5~1.0)</label>
                <input
                  type="number"
                  step={0.05}
                  min={0.5}
                  max={1.0}
                  disabled={!(form.asr_qc_enabled ?? true)}
                  value={form.asr_qc_min_ratio ?? 0.85}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      asr_qc_min_ratio: Math.max(0.5, Math.min(1.0, Number(e.target.value) || 0.85)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-200 sm:col-span-2">
                <input
                  type="checkbox"
                  checked={form.voice_qc_enabled ?? true}
                  onChange={(e) => setForm({ ...form, voice_qc_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">跨镜声纹音色一致性门禁（纯声学 MFCC13 + 基频比对，拦截同角色跨镜变声）</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">声纹相似度门槛 (0.45~0.90)</label>
                <input
                  type="number"
                  step={0.02}
                  min={0.45}
                  max={0.9}
                  disabled={!(form.voice_qc_enabled ?? true)}
                  value={form.voice_qc_min_sim ?? 0.62}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      voice_qc_min_sim: Math.max(0.45, Math.min(0.9, Number(e.target.value) || 0.62)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
          </div>
          <div className="min-w-0 space-y-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 sm:col-span-2">
            <label className="flex items-start gap-2 text-xs font-medium leading-relaxed text-slate-200">
              <input
                type="checkbox"
                checked={Boolean(form.face_lock_enabled)}
                onChange={(e) => setForm({ ...form, face_lock_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">真人生物特征逐帧锁脸后处理（FaceFusion HyperSwap 256 + GPEN-BFR-512，全引擎统一支持远端 GPU 或本机）</span>
            </label>
            <div className="grid grid-cols-1 gap-2 [&>*]:min-w-0 sm:grid-cols-4">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">锁脸执行端</label>
                <select
                  value={form.face_lock_backend || "auto"}
                  disabled={!form.face_lock_enabled}
                  onChange={(e) => setForm({ ...form, face_lock_backend: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                >
                  <option value="auto">自动（优先远端 CUDA GPU）</option>
                  <option value="remote_gpu">仅远端 Colab GPU</option>
                  <option value="local">仅本机 FaceFusion</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">H3 参考照精度 (ref2va)</label>
                <select
                  value={form.h3_ref_image_size || "max"}
                  onChange={(e) => setForm({ ...form, h3_ref_image_size: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="max">max · 2048px 最高保真锁脸</option>
                  <option value="match">match · 匹配画幅（较快）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">锁脸模型</label>
                <select
                  value={form.face_lock_model || "hyperswap_1b_256"}
                  disabled={!form.face_lock_enabled}
                  onChange={(e) => setForm({ ...form, face_lock_model: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                >
                  <option value="hyperswap_1b_256">hyperswap_1b_256（皱纹/多角度最佳）</option>
                  <option value="hyperswap_1a_256">hyperswap_1a_256（稳健防畸变）</option>
                  <option value="inswapper_128_fp16">inswapper_128_fp16（轻量快速）</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">纹理还原强度 (0~100)</label>
                <input
                  type="number"
                  min={0}
                  max={100}
                  step={5}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_enhancer_blend ?? 65}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_enhancer_blend: Math.max(0, Math.min(100, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
            <div className="grid grid-cols-1 gap-2 border-t border-slate-800/80 pt-2 [&>*]:min-w-0 sm:grid-cols-4">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  disabled={!form.face_lock_enabled}
                  checked={form.face_lock_color_match ?? true}
                  onChange={(e) => setForm({ ...form, face_lock_color_match: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 disabled:opacity-50"
                />
                <span className="min-w-0">片场光影色温对齐 + 亮部防油</span>
              </label>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  disabled={!form.face_lock_enabled}
                  checked={form.face_lock_angle_adaptive ?? true}
                  onChange={(e) => setForm({ ...form, face_lock_angle_adaptive: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600 disabled:opacity-50"
                />
                <span className="min-w-0">侧脸/远近景自适应掩码与权重</span>
              </label>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">时序抗闪烁强度 (默认 0 防糊)</label>
                <input
                  type="number"
                  min={0}
                  max={0.5}
                  step={0.05}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_temporal_blend ?? 0}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_temporal_blend: Math.max(0, Math.min(0.5, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">原生达标自动跳过换脸阈值 (0=强制)</label>
                <input
                  type="number"
                  min={0}
                  max={0.95}
                  step={0.05}
                  disabled={!form.face_lock_enabled}
                  value={form.face_lock_skip_if_sim_ge ?? 0.75}
                  onChange={(e) =>
                    setForm({
                      ...form,
                      face_lock_skip_if_sim_ge: Math.max(0, Math.min(0.95, Number(e.target.value) || 0)),
                    })
                  }
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
                />
              </div>
            </div>
          </div>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.compute_with_indextts)}
              onChange={(e) => setForm({ ...form, compute_with_indextts: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">Colab 启动时同机部署 IndexTTS-2 配音服务（MiniMax-H3 原生音画模式无需开启，可节省 ~2 分钟冷启时间）</span>
          </label>
          <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
            <input
              type="checkbox"
              checked={Boolean(form.compute_auto_start)}
              onChange={(e) => setForm({ ...form, compute_auto_start: e.target.checked })}
              className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
            />
            <span className="min-w-0">提交需要 ComfyUI（H3 / 超分 / 口型）的渲染任务且算力离线时，自动拉起 Colab 云算力</span>
          </label>
          <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-800 bg-slate-950/60 p-3 [&>*]:min-w-0 sm:col-span-2 sm:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">长镜分段超分帧数 (防 OOM)</label>
              <input
                type="number"
                min={0}
                max={480}
                step={24}
                value={form.upscale_segment_frames ?? 121}
                onChange={(e) =>
                  setForm({
                    ...form,
                    upscale_segment_frames: Math.max(0, Math.min(480, Number(e.target.value) || 0)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">月度费用警戒线 (USD, 0=不限)</label>
              <input
                type="number"
                min={0}
                step={5}
                value={form.monthly_budget_usd ?? 0}
                onChange={(e) =>
                  setForm({ ...form, monthly_budget_usd: Math.max(0, Number(e.target.value) || 0) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">单日算力警戒线 (CU, 0=不限)</label>
              <input
                type="number"
                min={0}
                step={10}
                value={form.daily_cu_limit ?? 0}
                onChange={(e) =>
                  setForm({ ...form, daily_cu_limit: Math.max(0, Number(e.target.value) || 0) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
          </div>
        </div>
        )}


        {/* 单镜图生视频 I2V 通道 */}
        <div className="space-y-3 border-t border-slate-800 pt-3">
          <div className="flex items-center gap-1.5 text-xs font-medium text-slate-200">
            <Video className="h-3.5 w-3.5 text-blue-400" />
            单镜「图转动态视频（I2V）」引擎（故事板逐镜抽动态视频）
          </div>
          <div>
            <select
              value={form.video_i2v_engine || "comfy_h3"}
              onChange={(e) =>
                setForm({
                  ...form,
                  video_i2v_engine: e.target.value as StudioSettings["video_i2v_engine"],
                })
              }
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            >
              <option value="auto">智能多引擎混排（主角/对白走高精主力，空镜/过渡自动路由高速引擎）</option>
              <option value="comfy_h3">ComfyUI 云端 MiniMax-H3 图生视频（走 Colab/常驻 GPU，含原生立体声）</option>
              <option value="comfy_ltx25">ComfyUI 本地开源 Lightricks LTX-2.5（高速原生多镜与原生音画）</option>
              <option value="comfy_wan22">本地开源阿里 Wan 2.2 高精 I2V（支持 14B 高低噪双模 / 5B TI2V / 角色专属 LoRA）</option>
              <option value="gemini_omni">Google Gemini Omni 多图原照锁脸（官方 API，免抢卡/自带原生中文对白）</option>
              <option value="openai_compat">商业视频 API 网关（火山方舟 Seedance 2.0 / Kling 3.0 / Veo 3.1）</option>
            </select>
          </div>
          {form.video_i2v_engine === "comfy_wan22" && (
            <div className="grid grid-cols-1 gap-3 rounded-lg border border-cyan-800/60 bg-slate-950/70 p-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs text-slate-400">Wan 2.2 采样步数（默认 20）</label>
                <input
                  type="number"
                  min={8}
                  max={40}
                  value={form.wan_steps ?? 20}
                  onChange={(e) => setForm({ ...form, wan_steps: Number(e.target.value) || 20 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">Wan 2.2 CFG 系数（默认 3.5）</label>
                <input
                  type="number"
                  step={0.1}
                  min={1}
                  max={10}
                  value={form.wan_cfg ?? 3.5}
                  onChange={(e) => setForm({ ...form, wan_cfg: Number(e.target.value) || 3.5 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs text-slate-400">SD3 Shift 参数（默认 5.0）</label>
                <input
                  type="number"
                  step={0.5}
                  min={1}
                  max={12}
                  value={form.wan_shift ?? 5.0}
                  onChange={(e) => setForm({ ...form, wan_shift: Number(e.target.value) || 5.0 })}
                  className="w-full rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-100"
                />
              </div>
            </div>
          )}
          {form.video_i2v_engine === "gemini_omni" && (
            <div className="space-y-3 rounded-lg border border-blue-800/60 bg-slate-950/70 p-3">
              <div className="text-xs leading-relaxed text-blue-200/90">
                直传角色真实原照 + 纯像素人脸特写裁切 + 空景板（单镜上限 6 图 / 2 角色），跳过 AI 重绘首帧漂移，免开 Colab GPU 并自动保留 48kHz 原生中文对白。复用已配置的 Gemini API Key / 网关（{form.gemini_key_set ? "已就绪" : "请在环境变量或下方填写 Key"}）。
              </div>
              <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs text-slate-400">Gemini Omni 模型 ID</label>
                  <input
                    value={form.gemini_omni_model || "gemini-omni-1.2-flash"}
                    onChange={(e) => setForm({ ...form, gemini_omni_model: e.target.value })}
                    placeholder="gemini-omni-1.2-flash"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">生成模式</label>
                  <select
                    value={form.gemini_omni_task || "auto"}
                    onChange={(e) => setForm({ ...form, gemini_omni_task: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    <option value="auto">智能多图优先（有角色/场景原照走 reference_to_video，否则走首帧）</option>
                    <option value="reference_to_video">强制多图原照锁脸（reference_to_video，真人微电影推荐）</option>
                    <option value="image_to_video">首帧图生视频（image_to_video，严格锁定分镜首帧）</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">输出分辨率</label>
                  <select
                    value={form.gemini_omni_resolution || "720p"}
                    onChange={(e) => setForm({ ...form, gemini_omni_resolution: e.target.value })}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  >
                    <option value="720p">720p（推荐：性价比最高，约 $0.36/5秒镜）</option>
                    <option value="1080p">1080p（高清直出）</option>
                    <option value="360p">360p（快速草稿试镜）</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">批量并发路数（1～4）</label>
                  <input
                    type="number"
                    min={1}
                    max={4}
                    value={form.gemini_omni_concurrency ?? 3}
                    onChange={(e) =>
                      setForm({
                        ...form,
                        gemini_omni_concurrency: Math.max(1, Math.min(4, Number(e.target.value) || 3)),
                      })
                    }
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300 sm:col-span-2">
                  <input
                    type="checkbox"
                    checked={form.gemini_omni_face_crop !== false}
                    onChange={(e) => setForm({ ...form, gemini_omni_face_crop: e.target.checked })}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                  />
                  <span className="min-w-0">自动对角色原照做纯像素级人脸特写裁切（零 AI 重绘，将全图 + 五官特写同时喂给模型，大幅提升本人相似度）</span>
                </label>
              </div>
            </div>
          )}
          {form.video_i2v_engine === "openai_compat" && (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                <div className="sm:col-span-2">
                  <label className="mb-1 block text-xs text-slate-400">视频 API 网关 Base URL</label>
                  <input
                    value={form.video_api_base_url || ""}
                    onChange={(e) => setForm({ ...form, video_api_base_url: e.target.value })}
                    placeholder="https://ark.cn-beijing.volces.com/api/v3 或 https://oneapi.example.com/v1"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">
                    视频 API Key {form.video_api_key_set ? "（已保存，留空则保持不变）" : ""}
                  </label>
                  <input
                    type="password"
                    value={form.video_api_key || ""}
                    onChange={(e) => setForm({ ...form, video_api_key: e.target.value })}
                    placeholder={form.video_api_key_set ? "••••••••" : "sk-..."}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs text-slate-400">视频模型 ID</label>
                  <input
                    value={form.video_api_model || "kling-3.0"}
                    onChange={(e) => setForm({ ...form, video_api_model: e.target.value })}
                    placeholder="doubao-seedance-2-0-mini-260615 / kling-3.0 / veo-3.1"
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                  />
                </div>
              </div>
              {isVolcArkVideoSettings(form) && (
                <div className="space-y-2.5 rounded-lg border border-blue-800/60 bg-slate-950/70 p-3">
                  <div className="text-xs leading-relaxed text-blue-200/90">
                    已识别为火山方舟 Ark（Seedance 2.0 / 2.5）异步视频协议：演播台支持无静态首帧图直接文本/场景参考出片，有对白或音效时自动开启原生音画同出并跳过外置 TTS 防叠音。
                  </div>
                  <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
                    <div>
                      <label className="mb-1 block text-xs text-slate-400">Seedance 输出分辨率</label>
                      <select
                        value={form.volc_seedance_resolution || "720p"}
                        onChange={(e) => setForm({ ...form, volc_seedance_resolution: e.target.value })}
                        className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
                      >
                        <option value="720p">720p（推荐：画质与耗时均衡）</option>
                        <option value="1080p">1080p（高清直出）</option>
                        <option value="480p">480p（快速草稿试镜）</option>
                      </select>
                    </div>
                    {(form.video_api_model || "").trim() === "kling-3.0" && (
                      <div className="flex items-end">
                        <button
                          type="button"
                          onClick={() => setForm({ ...form, video_api_model: "doubao-seedance-2-0-mini-260615" })}
                          className="w-full rounded-lg border border-amber-700/70 bg-amber-950/40 px-3 py-2 text-left text-xs text-amber-200 hover:border-amber-500"
                        >
                          当前模型仍是 kling-3.0，点此填入 doubao-seedance-2-0-mini-260615
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
  );
}
