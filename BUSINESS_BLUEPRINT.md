# Business Blueprint: filmkit

<!-- memento:business-index:start (自动生成，勿手改) -->
> 先读这一段定位；要细节时按下表行号只读对应章节。改了「代码位置」里的文件，先看对应条目还成不成立。

- 汇总：规则 4（✅ 4 · ⚠️ 0 · ❌ 0）· 流程 3 · 术语 12 · 状态 7
- 核对：全部通过（详见末尾「自动核对」）

| 章节 | 行号 |
| :--- | :--- |
| 1. 业务对象与术语 | L20-L83 |
| 2. 关键流程 | L85-L117 |
| 3. 业务规则 | L119-L149 |
| 4. 状态归属 | L151-L193 |
| 自动核对 (Auto Check) | L196-L233 |
<!-- memento:business-index:end -->
> 业务蓝图：filmkit 应该做成什么样，每一条落在哪段代码、由哪个测试或检查保证。用来发现「用户定的规则和代码实现对不上」。
> 代码结构见 [CODE_BLUEPRINT.md](CODE_BLUEPRINT.md)。条目字段格式由 `~/.memento/scripts/project_blueprint.mjs --business` 解析核对。

## 1. 业务对象与术语

### T-STORY 剧情、剧本与分镜
- 定义: 剧情 = 一集要讲的故事本身（谁、在什么场景、说了什么、按什么顺序发生），在 Studio 里落为剧集的 `story_text`（故事梗概/小说章节），经 AI 拆镜变成有序分镜（每镜的 cast / dialogue / subtitle / prompt / 时长）。剧本 = 人写的剧本稿 `docs/scripts/*.md`，不被代码读取。CLI 下剧情直接写在分镜 YAML 的 `shots` 里。
- 代码: `filmkit/serve/studio_store.py#create_episode`, `filmkit/serve/studio_api.py#ai_breakdown`, `filmkit/serve/engines.py#run_ai_breakdown`, `make_film.py#load_config`
- 测试: `scripts/test_short_drama_edition.py#multi-camera short drama breakdown & style lock`
- 说明: 「剧情无误」指分镜顺序、对白、表演、镜头内容都已确认，跟画质（分辨率/锐度）无关；超分只提升画质、不改剧情。

### T-SHOT-CANDIDATE 分镜、候选素材与当前选用
- 定义: 一个分镜（shots 表一行）可以有多个候选素材 `candidates_json`（kind 为 image 静态首帧，或 clip/video 动态片段），`active_candidate_id` 指向当前选用的那个；编译成片配置时只取当前选用。新增候选会自动成为当前选用。
- 代码: `filmkit/serve/studio_store.py#add_shot_candidate`, `filmkit/serve/studio_api.py#pick_shot_candidate`, `filmkit/serve/studio_store.py#compile_episode_config`
- 测试: `scripts/test_studio_api.py#multi-candidate picking & shot reorder`, `scripts/test_v3_pipeline_polish.py#test_studio_store_compile_modes`
- 说明: CLI 的「候选」是另一回事：`candidates: N` 让同一镜按 seed 出 N 个 `_cK.mp4`，`pick: k` 选第 k 个复制为 `_gen.mp4`，不用重跑生成。

### T-SHOT-ARTIFACTS 生成片、口型片与超分片（gen / lips / up）
- 定义: CLI 每镜最多三个产物：`video/<title>_shotNN_gen.mp4`（H3/LTX 生成或外部素材规整）、`video/<title>_shotNN_lips.mp4`（InfiniteTalk 口型）、`up/<title>_shotNN_up.mp4`（SeedVR2 超分）。拼接时取「超分 > 口型 > 生成」中本次开启的最终一级。
- 代码: `make_film.py#main`, `filmkit/pipeline/shots.py#generate_shot`, `filmkit/pipeline/lips.py#lips_shot`, `filmkit/pipeline/shots.py#upscale_shot`
- 说明: 断点续跑按文件判断：最终一级产物已存在（大于 MIN_BYTES）就跳过该镜；只缺 up 时只补超分，不重新生成。

### T-UPSCALE 超分（SeedVR2）
- 定义: 用 ComfyUI 里的 SeedVR2 时序超分把生成分辨率（竖屏 576x1024）放大到短边 `upscale_res`（默认 1080），保留原生音轨；只改画质，不改内容和时长。
- 代码: `filmkit/graphs.py#seedvr2_graph`, `filmkit/pipeline/shots.py#upscale_shot`, `filmkit/serve/engines.py#upscale_clip_via_seedvr2`
- 测试: `scripts/test_model_upgrades.py#SeedVR2 7b_fp16 priority & bundles verified`
- 说明: 有两套实现：CLI 的 `upscale_shot` 按 `upscale_segment_frames` 切段跑（防长镜内存墙）；Studio 的 `upscale_clip_via_seedvr2` 整段一次跑、不切段。两者都在源片短边已达目标时直接复用不重跑。

### T-PREVIEW-ROUGH-FINAL 预览档、粗剪与正片
- 定义: 预览档 = `make_film.py --proxy`（832x448、步数减半、关超分和口型、产物写到 `<title>_proxy`，只用来看构图运镜）；不超分片 = `--no-upscale` 或配置 `upscale: false`（原分辨率出片，同一 workdir）；粗剪 = Studio 外部引擎用静态分镜图做 Ken Burns 运镜拼片；正片 = 超分后拼出的 `films/<title>/<title>_final.mp4`。
- 代码: `make_film.py#main`, `filmkit/video.py#image_to_clip`, `filmkit/pipeline/assemble.py#assemble`
- 测试: `scripts/test_v3_pipeline_polish.py#rough-cut compile modes`
- 说明: `--proxy` 换了分辨率和 title，正片要重新生成，不能复用预览产物；`--no-upscale` 与正片同分辨率同目录，确认后去掉开关重跑只补超分。

### T-ENGINE 出片引擎与图生视频引擎
- 定义: 剧集/配置的 `engine`：h3（MiniMax-H3 原生音画）、ltx25（LTX-2.5）、external（外部素材：clip 动态片段或 image 静态图）。Studio 单镜图生视频另有 `video_i2v_engine`：comfy_h3（走 ComfyUI）或 openai_compat（Kling 等商业网关）。
- 代码: `filmkit/graphs.py#h3_graph`, `filmkit/graphs.py#ltx25_graph`, `filmkit/pipeline/shots.py#is_external_shot`, `filmkit/serve/engines.py#animate_shot_i2v`
- 说明: 配置里一镜写了 clip 或 image 就按外部素材处理，即使剧集 engine 是 h3（Studio 编译时已选 clip 的镜会这样进入流水线）。

### T-NATIVE-AUDIO 原生音画与外置配音
- 定义: 原生音画 = H3 生成时直接带对白/音效的音轨（`tts_engine: native_h3`，编译后 `tts: none`，不再外置 TTS 防双重叠音）；外置配音 = edge_tts / gemini_tts / indextts 等先合成对白再混音或驱动口型。
- 代码: `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/pipeline/dialogue.py#synth_dialogue_audio`
- 测试: `scripts/test_v3_pipeline_polish.py#test_studio_store_compile_modes`

### T-TASK-VS-BATCH 渲染任务与批量作业
- 定义: 渲染任务 = 队列库 tasks 表里的一条，调度器以子进程跑整条 `make_film.py`，有 queued/running/succeeded/failed/canceled 状态机；批量作业 = Studio 剧集级的 batch-generate（批量生首帧图）/ batch-animate（批量图生视频），只存在进程内存，不进队列库。
- 代码: `filmkit/serve/store.py#TaskStore`, `filmkit/serve/scheduler.py#Scheduler`, `filmkit/serve/worker.py#Worker`, `filmkit/serve/studio_api.py#batch_animate_episode`, `filmkit/serve/studio_api.py#get_batch_status`

### T-COMPUTE 云算力会话与 ComfyUI 地址
- 定义: 云算力会话 = Colab GPU 上拉起的 ComfyUI + 控制通道 + 隧道，由 ColabComputeManager 管生命周期（启动、心跳、闲置自动关机）；ComfyUI 地址 = 设置里的 `comfy_host`，所有生成/超分请求实际发往的地址。会话就绪时会把隧道地址回填到 `comfy_host`。
- 代码: `filmkit/serve/compute.py#ColabComputeManager`, `filmkit/comfy.py#ComfyClient`
- 测试: `scripts/test_compute_lifecycle.py#start compute -> auto comfy_host -> rebind queued task`

### T-FIRST-FRAME 首帧、参考图与尾帧衔接
- 定义: 首帧 = 本镜 H3 图生视频的起始画面（Studio 选中的静态图编译为 `first_frame`）；参考图 = 角色定妆图，按出场角色喂给 H3 参考生视频；尾帧衔接 = 用上一镜 gen 的最后一帧当下一镜首帧（CLI `link_frames`，Studio `link_prev`）。参考图与衔接同开时参考图优先。
- 代码: `filmkit/characters.py#plan_shot_references`, `filmkit/pipeline/shots.py#refresh_link_frame`, `filmkit/serve/studio_api.py#use_prev_last_frame`
- 测试: `scripts/test_short_drama_edition.py#explicit use-prev-last-frame extraction`

### T-FILMKIT-ROOT 数据落盘根目录
- 定义: 环境变量 FILMKIT_ROOT 指定 serve 模式的数据根目录（队列库、Studio 库、assets、films、configs 都在它下面）；未设置时用仓库目录。容器镜像里设为 PVC 挂载路径，保证数据写进持久卷。
- 代码: `make_film.py#main`, `filmkit/serve/server.py#FilmServer`, `deploy/k8s/deployment.yaml`
- 说明: 镜像内默认值写在仓库根 Dockerfile 的 ENV 里。

### T-PUBLISH-CENTER 多平台分发中心与本机代理
- 定义: 多平台分发由两部分组成：1) Studio 侧差异化包装器（`filmkit/publish/packager.py`，抽 3 张封面、LLM 差异化文案、FFmpeg `-c copy` 生成各平台独立 SHA-256 视频、打包可下载 ZIP、落库 `publish_jobs` 防重发）；2) Mac 本机代理（`filmkit/publish/agent.py` + `adapters.py`，用本机 Chrome/Playwright 或 `biliup` / YouTube 官方 API 上传，登录态严格留在本地、遇扫码/验证码主动暂停等待用户亲自处理）。
- 代码: `filmkit/publish/packager.py#dedup_remux_video`, `filmkit/publish/agent.py#create_publisher_app`, `filmkit/serve/studio_api.py#prepare_episode_publish`, `filmkit/serve/studio_api.py#dispatch_publish_job`
- 测试: `scripts/test_v6_publish_center.py#test_publish_center_e2e_with_real_agent`

## 2. 关键流程

### F-CLI-RENDER 命令行一键出片
- 说明: `python make_film.py <config.yaml>`，默认 stage_major：所有镜先生成完，再统一口型，最后统一超分，每个大模型只加载一次。
1. 读配置并合并默认值、套画幅 — `make_film.py#load_config`
2. 连 ComfyUI 预检权重、插件与 ffmpeg — `filmkit/pipeline/preflight.py#preflight`
3. 出片前预估耗时与显存峰值 — `filmkit/pipeline/budget.py#report`
4. 先合成对白音频（口型要用、也得到每句时长）— `filmkit/pipeline/dialogue.py#synth_dialogue_audio`
5. 生成趟：逐镜 H3/LTX 生成或规整外部素材 — `filmkit/pipeline/shots.py#generate_shot`, `filmkit/pipeline/shots.py#prepare_external_shot`
6. 口型趟（lip_sync 开启且有对白时）— `filmkit/pipeline/lips.py#lips_shot`
7. 超分趟（upscale 开启时，换阶段前先 /free 卸模型）— `filmkit/pipeline/shots.py#upscale_shot`
8. 拼接、混音、烧字幕，输出 <title>_final.mp4 — `filmkit/pipeline/assemble.py#assemble`
9. 成片自检（音轨完整、结尾截断、黑屏卡帧）— `filmkit/pipeline/verify.py#verify`
- 测试: `scripts/test_external_pipeline.py#test_external_e2e_render`

### F-STUDIO-EPISODE Studio 剧集从剧情到成片
1. 建项目与角色资产（定妆图、音色）— `filmkit/serve/studio_api.py#create_project`, `filmkit/serve/studio_api.py#create_character`
2. 写剧情并 AI 拆镜，整集分镜被覆盖重建 — `filmkit/serve/studio_api.py#ai_breakdown`, `filmkit/serve/studio_store.py#replace_episode_shots`
3. 批量生成每镜静态首帧图 — `filmkit/serve/studio_api.py#batch_generate_episode`
4. 逐镜挑选候选 — `filmkit/serve/studio_api.py#pick_shot_candidate`
5. 批量图生视频：阶段一统一出 H3 原生音画，阶段二（upscale_enabled 时）集中 SeedVR2 超分 — `filmkit/serve/studio_api.py#batch_animate_episode`, `filmkit/serve/engines.py#animate_shot_i2v`
6. 编译分镜 YAML 并提交渲染任务 — `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/serve/studio_api.py#render_episode`
7. 调度器派发子进程跑 make_film（显存感知、同实例串行、失败重试）— `filmkit/serve/scheduler.py#Scheduler`, `filmkit/serve/worker.py#Worker`
8. 取回剧集成片（支持 Range 拖动）— `filmkit/serve/studio_api.py#episode_video`
- 测试: `scripts/test_short_drama_edition.py#batch-animate + automatic last-frame chaining`, `scripts/test_studio_api.py#studio episode compile -> ASS + BGM ducking render -> stream`

### F-STORY-THEN-UPSCALE 先定剧情、确认后再超分（系统硬门槛闭环）
- 说明: 这是 R-STORY-BEFORE-UPSCALE 的标准执行路径：CLI 与 Studio 均默认不超分，必须显式确认剧情后才解锁超分（大显存 G4 自动双路并发 1080P 超分）。
1. CLI 先出不超分剧情版：`python make_film.py <cfg>`（默认 `upscale: False`；也可显式加 `--no-upscale`）— `make_film.py#main`
2. 用户看片确认剧情，CLI 加上 `--upscale`（或配置 `upscale: true`）重跑：已有 gen/lips 跳过，仅补跑超分趟（支持多 Worker 并发）— `make_film.py#main`, `filmkit/pipeline/shots.py#upscale_shot`
3. Studio 先跑批量转动态出 576P 原生音画剧情版（自动提取角色声纹锚点），此时无论是否开启 `upscale_enabled` 都不会超分 — `filmkit/serve/studio_api.py#batch_animate_episode`
4. 用户在演播台点击「确认剧情」（`POST /api/studio/episodes/{eid}/confirm-story`），解锁「一键 1080P 超分」（`POST /api/studio/episodes/{eid}/batch-upscale`）或超分渲染，复用已有动态片段双路并发超分、不重新生成 — `filmkit/serve/studio_store.py#confirm_episode_story`, `filmkit/serve/studio_api.py#batch_upscale_episode`, `filmkit/serve/studio_store.py#compile_episode_config`
- 要求: `"--no-upscale"` @ `make_film.py`; `and not args.no_upscale` @ `make_film.py`; `confirm_episode_story` @ `filmkit/serve/studio_api.py`; `batch_upscale_episode` @ `filmkit/serve/studio_api.py`

## 3. 业务规则

### R-STORY-BEFORE-UPSCALE 先完成剧情，确认无误后再超分
- 来源: 用户 2026-11-21「视频制作先完成剧情，确认剧情无误后再做超分」
- 代码: `make_film.py#DEFAULTS`, `make_film.py#main`, `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`, `filmkit/serve/studio_store.py#confirm_episode_story`, `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/serve/studio_api.py#animate_shot`, `filmkit/serve/studio_api.py#batch_animate_episode`, `filmkit/serve/studio_api.py#batch_upscale_episode`
- 测试: `scripts/test_v5_full_optimization.py#test_story_before_upscale_gate`
- 要求: `"upscale": False` @ `make_film.py`; `"upscale_enabled": False` @ `filmkit/serve/studio_store.py`; `story_confirmed` @ `filmkit/serve/studio_api.py`
- 说明: 已全面落实系统级硬门槛：1) CLI 默认 `upscale: False`（确认后传 `--upscale`），Studio 默认 `upscale_enabled: False`；2) `episodes` 表新增 `story_confirmed` / `story_confirmed_at` 字段，重新拆镜覆盖分镜时自动清零；3) 未确认剧情时，单镜 `animate_shot`、批量 `batch_animate_episode`、渲染编译 `compile_episode_config` 一律不跑超分，`batch-upscale` 直接返回 HTTP 400 拦截；4) 确认剧情后开放独立 `POST /api/studio/episodes/{eid}/batch-upscale` 入口（含 `engine=external` 已选 clip），直接复用已有片段走 G4 双路并行超分。

### R-STORY-DRIVEN-LIGHTING 画面光影按具体剧情与题材决定，不全局写死明亮画风
- 来源: 用户 2026-11-22「明亮的这个前提去掉吧，我想了下可能还是要根据具体的剧情来定，不能全局定死了」（撤回同日早先「以后短剧一律默认明亮高照度」的全局前提）
- 代码: `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`
- 禁止: `bright high-key luminous` @ `filmkit/serve/engines.py`; `[Bright High-Key Visual Lighting Rule` @ `filmkit/serve/engines.py`
- 要求: `[Story-Driven Lighting & Visual Atmosphere]` @ `filmkit/serve/engines.py`
- 说明: 项目预设（`live_action_drama` / `urban_romance`）与 AI 拆镜提示词不再强制锁死白天高照度或明亮画风，而是由每部剧的具体剧情、题材和场景氛围自然决定日景/夜景与明暗基调；无论亮场或暗场，保持人物面部布光清晰可辨、避免浑浊发灰即可。

### R-NATURAL-DEAI-REALISM 制作视频时画面与音画表演保持真实实拍质感，尽量让观众看不出是 AI 生成的
- 来源: 用户 2026-11-25「我感觉现在的视频AI感太强了，能不能再自然一点，尽量让观众看不出是AI视频」
- 代码: `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`, `filmkit/serve/engines.py#build_h3_multimodal_prompt`, `filmkit/video.py#resolve_film_finish_filter`, `filmkit/video.py#trim_clip_dead_air`, `filmkit/video.py#concat_audio`, `filmkit/serve/studio_store.py#compile_episode_config`
- 测试: `scripts/test_v10_natural_realism.py#test_natural_live_action_presets_and_h3_prompt`, `scripts/test_v10_natural_realism.py#test_natural_optical_finish_room_tone_and_dead_air_trim_e2e`
- 禁止: `porcelain-ivory skin` @ `filmkit/serve/engines.py`; `studio butterfly beauty` @ `filmkit/serve/engines.py`; `luminous smooth fair complexion` @ `filmkit/serve/engines.py`
- 要求: `[Natural Live-Action De-AI Directing Rules]` @ `filmkit/serve/engines.py`; `"natural"` @ `filmkit/serve/studio_store.py`; `def trim_clip_dead_air` @ `filmkit/video.py`
- 说明: 全链路去 AI 塑料感标准：1) 真人预设去磨皮/瓷白美颜词，使用 ARRI Alexa / Sony FX6 实拍镜头与自然皮肤微肌理（毛孔、细纹、实景生活道具与前景景深）；2) H3 实拍默认关闭逐镜独立 AI 配乐（改为纯现场人声与环境声）并加入有机手持呼吸运镜，统一配乐留至成片母带；3) 母带阶段真人短剧默认启用无暗角自然 35mm 细颗粒收口（`film_finish="natural"`）、全片连续片场环境底噪缝合（`natural_audio_glue=True`）及原生对白去首尾发呆留白剪辑（`trim_dead_air=True`）。

### R-WEIXIN-VIRAL-SKIT-CN 视频号转型 1-2 分钟高完播爆梗短视频，人物建模与场景严格中国本土化，并去短剧视觉/容器指纹
- 来源: 用户 2026-11-25「我觉得视频号的策略需要调整一下，不做短剧了，做那种1到2分钟的爆梗，太长了都看不完，还有人物建模要中国化」及同日认可去短剧机审指纹改造（30fps 轻综艺包装、全篇完闭环、容器净身与非套话完整文案）
- 代码: `filmkit/serve/engines.py#CHINESE_LOCALIZATION_PROMPT`, `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`, `filmkit/serve/studio_api.py#generate_character_ref`, `filmkit/serve/studio_store.py#create_project`, `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/video.py#write_ass`, `filmkit/publish/packager.py#PLATFORMS`, `filmkit/publish/packager.py#dedup_remux_video`
- 测试: `scripts/test_v10_natural_realism.py#test_chinese_viral_skit_and_localization`, `scripts/test_v6_publish_center.py#test_packager_dedup_covers_and_copy`
- 禁止: `studio neutral luxury` @ `filmkit/serve/studio_api.py`; `comment=filmkit:` @ `filmkit/publish/packager.py`
- 要求: `"chinese_viral_skit"` @ `filmkit/serve/engines.py`; `[Authentic Mainland Chinese Character & Environment Localization]` @ `filmkit/serve/engines.py`; `native Han Chinese facial bone structure` @ `filmkit/serve/studio_api.py`; `preset: str = "chinese_viral_skit"` @ `filmkit/serve/studio_store.py`; `"skit_variety"` @ `filmkit/video.py`; `"-map_metadata", "-1"` @ `filmkit/publish/packager.py`
- 说明: 1) 新建项目默认预设由短剧切为 `chinese_viral_skit`（1-2 分钟、60-110 秒、约 12-16 镜高完播爆梗结构：0-10s 冲突钩子 -> 10-70s 密集笑点铺垫 -> 70-110s 意料之外情理之中大反转，严禁结尾说教）；2) 角色定妆图生成与拆镜全链路强制注入中国本土骨相与日常环境约束（单眼皮/内双、自然鼻梁眉骨、偏暖黄调真实肤质、中国日常小区/茶水间/菜场/小馆环境与本土道具，严禁混血脸、韩系网红尖下巴与欧式豪宅）；3) `chinese_viral_skit` 默认启用 `viral_skit` 轻综艺去短剧包装（30fps 手机感帧率、`skit_variety` 亮色花字、顶部生活段子贴条与片尾「全篇完」完整闭环定格）；4) 视频号分发容器 `-map_metadata -1` 彻底净身（严禁写入 `filmkit:` / `ep01` 工程元数据），短标题按分句边界智能截断且正文明确标注完整生活日常结局。

## 4. 状态归属

### S-STORY-SHOTS 剧情文本与分镜
- 事实源: `filmkit/serve/studio_store.py#update_episode`（episodes.story_text）与 `filmkit/serve/studio_store.py#replace_episode_shots`（shots 表，渲染以分镜为准）
- 副本: `filmkit/serve/studio_store.py#compile_episode_config`（编译出的分镜 YAML，写入 configs/<title>.yaml 和任务 config_text）
- 同步: `filmkit/serve/studio_api.py#ai_breakdown`（单向：剧情 → 整集分镜覆盖重建）, `filmkit/serve/studio_api.py#render_episode`（每次渲染重新编译快照）
- 说明: 手改分镜后 story_text 不会跟着变，两者可能不一致；渲染只认分镜。YAML 是提交那一刻的快照，之后改分镜或改选候选必须重新提交渲染。

### S-SHOT-ACTIVE 分镜当前选用素材
- 事实源: `filmkit/serve/studio_store.py#add_shot_candidate`, `filmkit/serve/studio_store.py#update_shot`（shots.active_candidate_id + candidates_json）
- 副本: `filmkit/serve/studio_store.py#compile_episode_config`（编译为 first_frame / image / clip）, `web/src/components/StoryboardStudio.tsx`（页面展示）
- 同步: `filmkit/serve/studio_api.py#pick_shot_candidate`
- 测试: `scripts/test_studio_api.py#multi-candidate picking & shot reorder`
- 说明: batch-animate 阶段二超分后新增的超分候选会自动变成当前选用，覆盖用户此前选的未超分片段。

### S-UPSCALE-SWITCH 是否超分
- 事实源: `make_film.py#DEFAULTS`（CLI 默认）与分镜 YAML 的 upscale 字段、`make_film.py#main`（--no-upscale / --proxy 覆盖）；Studio 侧为 `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`（settings 表 upscale_enabled）
- 副本: `filmkit/serve/studio_store.py#compile_episode_config`（写入 YAML 的 upscale）, `filmkit/serve/engines.py#_animate_via_comfy_h3`（单镜图生视频读设置）, `filmkit/serve/studio_api.py#batch_animate_episode`（决定是否跑阶段二）, `web/src/components/SettingsView.tsx`（开关表单）
- 同步: `filmkit/serve/studio_store.py#StudioStore.update_settings`
- 测试: `scripts/test_v3_pipeline_polish.py#test_studio_store_compile_modes`
- 说明: 三处读取的兜底值不一致：`compile_episode_config` 兜底 True，`_animate_via_comfy_h3` 与 batch-animate 兜底 False；因为 get_settings 总会合并 DEFAULT_SETTINGS，实际都取到 True。

### S-RENDER-TASK 渲染任务状态
- 事实源: `filmkit/serve/store.py#TaskStore`（.filmkit_serve/queue.db 的 tasks 表）
- 副本: `filmkit/serve/scheduler.py#Scheduler`（内存中的运行槽位）, `filmkit/serve/studio_api.py#render_episode`（episodes.last_task_id）, `web/src/components/TaskQueuePanel.tsx`
- 同步: `filmkit/serve/store.py#TaskStore.recover`（重启时 running 回收为 queued）, `filmkit/serve/server.py#SSEHub`（实时日志推送）, `filmkit/serve/worker.py#Worker`（子进程结束写回状态与成片路径）
- 测试: `scripts/test_serve_web.py#external task dispatch & HTTP 206 video stream`

### S-FINAL-FILM 成片文件
- 事实源: `filmkit/pipeline/assemble.py#assemble`（films/<title>/<title>_final.mp4）
- 副本: `filmkit/serve/worker.py#_extract_final_output`（tasks.final_output，从日志末尾解析）, `filmkit/serve/studio_api.py#episode_video`（按项目+剧集 slug 约定拼路径读取）
- 说明: Studio 取片不查任务记录，按命名约定直接找文件；改 title 规则时两边要一起改。

### S-COMPUTE-HOST 云算力会话与 ComfyUI 地址
- 事实源: `filmkit/serve/compute.py#ColabComputeManager`（会话状态持久化在 .filmkit_serve/compute_state.json）
- 副本: `filmkit/serve/studio_store.py#StudioStore.update_settings`（settings.comfy_host）, `filmkit/serve/store.py#TaskStore.update_host`（排队任务的 host）
- 同步: `filmkit/serve/compute.py#ColabComputeManager._apply_comfy_host`, `filmkit/serve/scheduler.py#Scheduler.rebind_queued_comfy_host`
- 测试: `scripts/test_compute_lifecycle.py#start compute -> auto comfy_host -> rebind queued task`, `scripts/test_compute_lifecycle.py#restart state recovery & live /health heartbeat`

### S-BATCH-JOB 批量作业进度
- 事实源: `filmkit/serve/studio_api.py#create_studio_router`（进程内存 batch_jobs 字典）
- 副本: `filmkit/serve/studio_api.py#get_batch_status`（前端轮询读取）
- 说明: 不落库，服务重启后进度丢失，正在跑的批量线程也随进程结束；已产出的候选已写进 shots 表，不会丢。

<!-- memento:business-check:start (自动生成，勿手改) -->
## 自动核对 (Auto Check)

> 生成器随每次提交核对：代码位置还在不在、测试还在不在、禁止 / 要求的写法满不满足。✅ 通过 · ⚠️ 缺代码位置、测试或来源 · ❌ 位置失效或违反规则（CI 会拦下）。

- 汇总：规则 4（✅ 4 · ⚠️ 0 · ❌ 0）· 流程 3 · 术语 12 · 状态 7

| 编号 | 名称 | 代码位置 | 测试 | 检查 | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `T-STORY` | 剧情、剧本与分镜 | 4/4 | 1/1 | — | ✅ |
| `T-SHOT-CANDIDATE` | 分镜、候选素材与当前选用 | 3/3 | 2/2 | — | ✅ |
| `T-SHOT-ARTIFACTS` | 生成片、口型片与超分片（gen / lips / up） | 4/4 | — | — | ✅ |
| `T-UPSCALE` | 超分（SeedVR2） | 3/3 | 1/1 | — | ✅ |
| `T-PREVIEW-ROUGH-FINAL` | 预览档、粗剪与正片 | 3/3 | 1/1 | — | ✅ |
| `T-ENGINE` | 出片引擎与图生视频引擎 | 4/4 | — | — | ✅ |
| `T-NATIVE-AUDIO` | 原生音画与外置配音 | 2/2 | 1/1 | — | ✅ |
| `T-TASK-VS-BATCH` | 渲染任务与批量作业 | 5/5 | — | — | ✅ |
| `T-COMPUTE` | 云算力会话与 ComfyUI 地址 | 2/2 | 1/1 | — | ✅ |
| `T-FIRST-FRAME` | 首帧、参考图与尾帧衔接 | 3/3 | 1/1 | — | ✅ |
| `T-FILMKIT-ROOT` | 数据落盘根目录 | 3/3 | — | — | ✅ |
| `T-PUBLISH-CENTER` | 多平台分发中心与本机代理 | 4/4 | 1/1 | — | ✅ |
| `F-CLI-RENDER` | 命令行一键出片 | 10/10 | 1/1 | — | ✅ |
| `F-STUDIO-EPISODE` | Studio 剧集从剧情到成片 | 13/13 | 2/2 | — | ✅ |
| `F-STORY-THEN-UPSCALE` | 先定剧情、确认后再超分（系统硬门槛闭环） | 7/7 | — | 4/4 | ✅ |
| `R-STORY-BEFORE-UPSCALE` | 先完成剧情，确认无误后再超分 | 8/8 | 1/1 | 3/3 | ✅ |
| `R-STORY-DRIVEN-LIGHTING` | 画面光影按具体剧情与题材决定，不全局写死明亮画风 | 2/2 | — | 3/3 | ✅ |
| `R-NATURAL-DEAI-REALISM` | 制作视频时画面与音画表演保持真实实拍质感，尽量让观众看不出是 AI 生成的 | 7/7 | 2/2 | 6/6 | ✅ |
| `R-WEIXIN-VIRAL-SKIT-CN` | 视频号转型 1-2 分钟高完播爆梗短视频，人物建模与场景严格中国本土化，并去短剧视觉/容器指纹 | 9/9 | 2/2 | 8/8 | ✅ |
| `S-STORY-SHOTS` | 剧情文本与分镜 | 5/5 | — | — | ✅ |
| `S-SHOT-ACTIVE` | 分镜当前选用素材 | 5/5 | 1/1 | — | ✅ |
| `S-UPSCALE-SWITCH` | 是否超分 | 8/8 | 1/1 | — | ✅ |
| `S-RENDER-TASK` | 渲染任务状态 | 7/7 | 1/1 | — | ✅ |
| `S-FINAL-FILM` | 成片文件 | 3/3 | — | — | ✅ |
| `S-COMPUTE-HOST` | 云算力会话与 ComfyUI 地址 | 5/5 | 2/2 | — | ✅ |
| `S-BATCH-JOB` | 批量作业进度 | 2/2 | — | — | ✅ |

### 需要处理

- 没有。
<!-- memento:business-check:end -->
