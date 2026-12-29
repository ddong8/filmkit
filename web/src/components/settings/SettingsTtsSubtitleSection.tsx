import type { StudioSettings } from "../../api/studio";

interface Props {
  form: StudioSettings;
  setForm: (next: StudioSettings) => void;
  showAdvanced: boolean;
}

export function SettingsTtsSubtitleSection({ form, setForm, showAdvanced }: Props) {
  const ttsMode = form.tts_engine || "edge_tts";
  const needsHttpTts = ["indextts", "cosyvoice3", "fish_speech", "openai_tts", "omnivoice"].includes(ttsMode);

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-slate-800 bg-slate-900 p-3.5 sm:p-4">
      <h2 className="text-sm font-semibold text-slate-100">4. 中文配音 TTS 引擎与默认字幕花字模板</h2>
      <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
        <div>
          <label className="mb-1 block text-xs text-slate-400">配音引擎</label>
          <select
            value={ttsMode}
            onChange={(e) => {
              const next = e.target.value as StudioSettings["tts_engine"];
              const autoModel =
                next === "gemini_tts"
                  ? "gemini-3.8-flash-tts"
                  : next === "indextts"
                  ? "indextts-2.5"
                  : next === "cosyvoice3"
                  ? "cosyvoice-3.0"
                  : next === "fish_speech"
                  ? "fish-speech-s1"
                  : form.tts_model || "tts-1";
              setForm({ ...form, tts_engine: next, tts_model: autoModel });
            }}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="native_h3">MiniMax-H3 原生音画（推荐：口型/自然口语/声场一步到位，免额外叠音）</option>
            <option value="omnivoice">OmniVoice 纯普通话音色克隆（零样本还原音色，强制标准普通话去方言口音）</option>
            <option value="gemini_tts">Gemini 3.8 Flash TTS（免部署情感演技配音，适合静态粗剪）</option>
            <option value="indextts">IndexTTS 2 / 2.5（B站开源：拼音防多音字 + 8维情绪 + 音色克隆）</option>
            <option value="cosyvoice3">CosyVoice 3（Fun-CosyVoice 3.0：高自然度 + 18 方言 + 克隆）</option>
            <option value="fish_speech">Fish Speech / OpenAudio S1（真人呼吸停顿感，旁白首选）</option>
            <option value="openai_tts">通用 OpenAI 兼容 TTS 网关</option>
            <option value="edge_tts">Edge-TTS（免部署免费兜底，支持语速/音调）</option>
            <option value="cosyvoice">本地 CosyVoice2 独立 venv</option>
          </select>
        </div>
        <div>
          <label className="mb-1 block text-xs text-slate-400">新建剧集默认字幕模板</label>
          <select
            value={form.default_subtitle_preset || "cinema_sub"}
            onChange={(e) => setForm({ ...form, default_subtitle_preset: e.target.value })}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="skit_variety">爆梗轻综艺亮色花字（ASS，30fps 视频号去短剧指纹推荐）</option>
            <option value="cinema_sub">电影柔和白字（ASS 质感，国产 S+ 真人短剧推荐）</option>
            <option value="manga_gold">国漫金边花字（ASS 动态弹入）</option>
            <option value="cyber_neon">都市霓虹花字（ASS 赛博风）</option>
            <option value="classic_srt">经典 SRT 字幕</option>
          </select>
        </div>
        <div className="sm:col-span-2">
          <label className="mb-1 block text-xs text-slate-400">新建剧集默认成片交付规格</label>
          <select
            value={form.default_export_profile || "clean_film"}
            onChange={(e) =>
              setForm({
                ...form,
                default_export_profile: e.target.value as StudioSettings["default_export_profile"],
              })
            }
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="viral_skit">爆梗轻综艺版（30fps 手机感，默认只显示对白字幕）</option>
            <option value="clean_film">纯净电影版（去说话人前缀、无居中片头花字、无黑底尾卡自然淡出）</option>
            <option value="standard">标准短剧包装版（保留角色高亮前缀、片头标题卡与片尾追更卡）</option>
          </select>
        </div>

        {showAdvanced && (
          <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-950/60 p-3 [&>*]:min-w-0 sm:col-span-2 sm:grid-cols-2">
            <div className="sm:col-span-2 text-xs font-medium text-slate-200">
              电影级剪辑、多镜编组与配音口型重驱动（高级微调）
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">J-Cut 声音前导时长（秒，0=关闭）</label>
              <input
                type="number"
                min={0}
                max={0.55}
                step={0.05}
                value={form.audio_jcut_sec ?? 0}
                onChange={(e) =>
                  setForm({ ...form, audio_jcut_sec: Math.max(0, Math.min(0.55, Number(e.target.value) || 0)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">L-Cut 声音延尾时长（秒，0=关闭）</label>
              <input
                type="number"
                min={0}
                max={0.65}
                step={0.05}
                value={form.audio_lcut_sec ?? 0}
                onChange={(e) =>
                  setForm({ ...form, audio_lcut_sec: Math.max(0, Math.min(0.65, Number(e.target.value) || 0)) })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">配音后像素级口型重驱动引擎</label>
              <select
                value={form.lip_redrive_mode || "auto"}
                onChange={(e) => setForm({ ...form, lip_redrive_mode: e.target.value })}
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
              >
                <option value="auto">自动探测（优先 LatentSync &gt; MuseTalk &gt; InfiniteTalk）</option>
                <option value="latentsync">LatentSync 1.5/1.6（嘴部局部重绘，零头偏）</option>
                <option value="musetalk">MuseTalk 1.5（实时高速口型对齐）</option>
                <option value="infinitetalk">InfiniteTalk（支持多人同框空间掩码隔离）</option>
                <option value="off">关闭口型重驱动</option>
              </select>
            </div>
            <div className="flex flex-col justify-center gap-2">
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  checked={form.bgm_emotion_curve ?? false}
                  onChange={(e) => setForm({ ...form, bgm_emotion_curve: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">BGM 动态情绪包络 + 原生对白自动闪避</span>
              </label>
              <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
                <input
                  type="checkbox"
                  checked={form.multi_shot_enabled ?? true}
                  onChange={(e) => setForm({ ...form, multi_shot_enabled: e.target.checked })}
                  className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
                />
                <span className="min-w-0">商业多镜连续生成（Seedance 2.5 / Kling 3.0 同场景自动编组）</span>
              </label>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.mandarin_strict_clone ?? true}
                onChange={(e) => setForm({ ...form, mandarin_strict_clone: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">语音克隆强制纯普通话清洗（仅克隆音色，去方言口音）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.shot_loudness_match ?? true}
                onChange={(e) => setForm({ ...form, shot_loudness_match: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">多镜拼接前逐镜人声响度自动对齐</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.adapt_video_to_speech ?? true}
                onChange={(e) => setForm({ ...form, adapt_video_to_speech: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">台词长于镜头时无感微缓速延展画面</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.subtitle_karaoke ?? false}
                onChange={(e) => setForm({ ...form, subtitle_karaoke: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">词级卡点渐亮字幕</span>
            </label>
            <div className="grid grid-cols-1 gap-2 sm:col-span-2 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">人物肤质与面光审美</label>
                <select
                  value={form.portrait_look ?? "auto"}
                  onChange={(e) => setForm({ ...form, portrait_look: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="auto">按题材自动匹配</option>
                  <option value="luminous_fair">清透白皙人像</option>
                  <option value="natural_balanced">自然质感电影</option>
                  <option value="gritty_cinema">粗粝胶片写实</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">整片胶片母带封装</label>
                <select
                  value={form.film_mastering ?? "none"}
                  onChange={(e) => setForm({ ...form, film_mastering: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="none">关闭母带封装（原生直出）</option>
                  <option value="auto">按题材自动选母带</option>
                  <option value="luminous_porcelain">清透白皙人像 Pro</option>
                  <option value="luminous_portrait">高通透商业人像</option>
                  <option value="natural_2383">Kodak 2383 胶片</option>
                  <option value="cinema_35mm">35mm 电影胶片</option>
                  <option value="natural_doc">自然纪实去油</option>
                  <option value="clean_digital">纯净高光保护</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-[11px] text-slate-400">同场景连续底噪</label>
                <select
                  value={form.room_tone ?? "none"}
                  onChange={(e) => setForm({ ...form, room_tone: e.target.value })}
                  className="w-full min-w-0 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100"
                >
                  <option value="none">关闭（保留原生声场）</option>
                  <option value="auto">智能匹配场景</option>
                  <option value="warm_indoor">温馨室内空气感</option>
                  <option value="office_ac">写字楼柔和空调</option>
                  <option value="street_distant">室外街景远噪</option>
                  <option value="hall_air">大堂走廊空气</option>
                  <option value="rain_window">窗外细雨氛围</option>
                  <option value="night_quiet">深夜静谧空气</option>
                </select>
              </div>
            </div>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.cinema_audio_polish ?? true}
                onChange={(e) => setForm({ ...form, cinema_audio_polish: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">电影对白母带 ADR 精修（ClearerVoice + NovaSR）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.neural_foley ?? true}
                onChange={(e) => setForm({ ...form, neural_foley: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">帧级画面驱动神经拟音（MMAudio v2）</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.bgm_vocal_pocket ?? true}
                onChange={(e) => setForm({ ...form, bgm_vocal_pocket: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">BGM 2.2kHz 人声让位雕刻 + 无缝循环</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.scene_color_match ?? false}
                onChange={(e) => setForm({ ...form, scene_color_match: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">同场景跨镜自动统一曝光与白平衡调色</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.true_lcut_enabled ?? true}
                onChange={(e) => setForm({ ...form, true_lcut_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">说话镜切静默反应镜自动启用电影级真 L-Cut</span>
            </label>
            <label className="flex items-start gap-2 text-xs leading-relaxed text-slate-300">
              <input
                type="checkbox"
                checked={form.face_id_qc_enabled ?? true}
                onChange={(e) => setForm({ ...form, face_id_qc_enabled: e.target.checked })}
                className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-600 bg-slate-950 accent-blue-600"
              />
              <span className="min-w-0">生物特征人脸余弦相似度质检门禁（ArcFace）</span>
            </label>
            <div>
              <label className="mb-1 block text-[11px] text-slate-400">人脸相似度最低阈值 (0.35~0.85)</label>
              <input
                type="number"
                min={0.35}
                max={0.85}
                step={0.05}
                disabled={!(form.face_id_qc_enabled ?? true)}
                value={form.face_id_min_sim ?? 0.55}
                onChange={(e) =>
                  setForm({
                    ...form,
                    face_id_min_sim: Math.max(0.35, Math.min(0.85, Number(e.target.value) || 0.55)),
                  })
                }
                className="w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-slate-100 disabled:opacity-50"
              />
            </div>
          </div>
        )}
      </div>

      {ttsMode === "gemini_tts" && (
        <div>
          <label className="mb-1 block text-xs text-slate-400">
            Gemini 情感配音模型（自动复用已配置的 Gemini API Key）
          </label>
          <select
            value={form.tts_model || "gemini-3.8-flash-tts"}
            onChange={(e) => setForm({ ...form, tts_model: e.target.value })}
            className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
          >
            <option value="gemini-3.8-flash-tts">gemini-3.8-flash-tts（最新 GA 高精演技版，推荐）</option>
            <option value="gemini-3.8-flash-lite-tts">gemini-3.8-flash-lite-tts（最新高速轻量版）</option>
            <option value="gemini-3.1-flash-tts-preview">gemini-3.1-flash-tts-preview（上代兼容版）</option>
          </select>
        </div>
      )}

      {needsHttpTts && (
        <div className="grid grid-cols-1 gap-3 [&>*]:min-w-0 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <label className="mb-1 block text-xs text-slate-400">
              TTS 服务 Base URL（未填写时试听自动回退 Edge-TTS）
            </label>
            <input
              value={form.tts_base_url || ""}
              onChange={(e) => setForm({ ...form, tts_base_url: e.target.value })}
              placeholder="http://127.0.0.1:9880/v1 或 https://tts-gateway.example.com/v1"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">
              TTS API Key {form.tts_api_key_set ? "（已保存，留空则保持不变）" : "（可选）"}
            </label>
            <input
              type="password"
              value={form.tts_api_key || ""}
              onChange={(e) => setForm({ ...form, tts_api_key: e.target.value })}
              placeholder={form.tts_api_key_set ? "••••••••" : "sk-..."}
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs text-slate-400">TTS 模型名</label>
            <input
              value={form.tts_model || "indextts-2.5"}
              onChange={(e) => setForm({ ...form, tts_model: e.target.value })}
              placeholder="indextts-2.5 / cosyvoice-3.0 / fish-speech-s1"
              className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100"
            />
          </div>
        </div>
      )}
    </div>
  );
}
