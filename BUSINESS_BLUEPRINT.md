# Business Blueprint: filmkit

<!-- memento:business-index:start (自动生成，勿手改) -->
> 先读这一段定位；要细节时按下表行号只读对应章节。改了「代码位置」里的文件，先看对应条目还成不成立。

- 汇总：规则 18（✅ 18 · ⚠️ 0 · ❌ 0）· 流程 3 · 术语 12 · 状态 9
- 核对：全部通过（详见末尾「自动核对」）

| 章节 | 行号 |
| :--- | :--- |
| 1. 业务对象与术语 | L20-L86 |
| 2. 关键流程 | L88-L121 |
| 3. 业务规则 | L123-L251 |
| 4. 状态归属 | L253-L311 |
| 自动核对 (Auto Check) | L314-L367 |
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
- 说明: 断点续跑按镜头、候选和阶段核对输入与输出 SHA-256。缺少记录或摘要不匹配时，旧版移入 .versions 留档。只缺 up 时复用有效的原片或口型片。CLI 用 --no-upscale 出完整剧情版，审看后单独运行 --confirm-story，再运行 --upscale。

### T-UPSCALE 超分（SeedVR2）
- 定义: 用 ComfyUI 里的 SeedVR2 时序超分（`upscale_model` 以 `flashvsr` 开头时改走 FlashVSR）把生成分辨率放大到短边 `upscale_res`（默认 1080），保留原生音轨；只改画质，不改内容和时长。生成分辨率：H3 竖屏默认 768x1344（CLI 竖屏画幅 `ASPECTS`、Studio 设置 `h3_resolution: 768p`），Studio 可切 576p 速出档（576x1024）；LTX-2.5 竖屏为 576x1024。
- 代码: `filmkit/graphs.py#seedvr2_graph`, `filmkit/graphs.py#flashvsr_graph`, `filmkit/pipeline/shots.py#upscale_shot`, `filmkit/serve/engines.py#upscale_clip_via_seedvr2`, `filmkit/serve/engines.py#resolve_h3_dims`
- 测试: `scripts/test_model_upgrades.py#SeedVR2 7b_fp16 priority & bundles verified`, `scripts/test_v4_ref2va_and_flashvsr.py#test_flashvsr_graph_and_model_resolution`, `scripts/test_v10_natural_realism.py#test_h3_bf16_high_precision_and_768p_native`
- 说明: CLI 的 `upscale_shot` 与 Studio 的 `upscale_clip_via_seedvr2`（经 `filmkit/serve/engine_adapters/upscale.py`）均支持按 `upscale_segment_frames`（默认 121 帧）切段超分防长镜内存墙，且两者都在源片短边已达目标时直接复用不重跑。

### T-PREVIEW-ROUGH-FINAL 预览档、粗剪与正片
- 定义: 预览档 = `make_film.py --proxy`（832x448、步数减半、关超分和口型、产物写到 `<title>_proxy`，只用来看构图运镜）；不超分片 = `--no-upscale` 或配置 `upscale: false`（原分辨率出片，同一 workdir）；粗剪 = Studio 外部引擎用静态分镜图做 Ken Burns 运镜拼片；正片 = 超分后拼出的 `films/<title>/<title>_final.mp4`。
- 代码: `make_film.py#main`, `filmkit/video.py#image_to_clip`, `filmkit/pipeline/assemble.py#assemble`
- 测试: `scripts/test_v3_pipeline_polish.py#rough-cut compile modes`
- 说明: --proxy 强制关闭超分，分辨率和片名独立。--no-upscale 生成完整剧情版，审看后用 --confirm-story 确认，再以 --upscale 复用原片。

### T-ENGINE 出片引擎与图生视频引擎
- 定义: 剧集/配置的 `engine`：h3（MiniMax-H3 原生音画）、ltx25（LTX-2.5）、external（外部素材：clip 动态片段或 image 静态图）。Studio 单镜视频生成另有 `video_i2v_engine`：comfy_h3（走 ComfyUI MiniMax-H3）、gemini_omni（官方 Google Gemini Omni 多图原照锁脸 `reference_to_video`，免抢卡/自带原生中文对白）或 openai_compat（商业视频网关，命中火山方舟 Ark 域名或 Seedance `/api/v3` 时自动走异步任务协议支持无首帧图直出与 4~30s 原生音画同出，其余走 `/v1/videos/generations`）。
- 代码: `filmkit/graphs.py#h3_graph`, `filmkit/graphs.py#ltx25_graph`, `filmkit/pipeline/shots.py#is_external_shot`, `filmkit/serve/engines.py#animate_shot_i2v`, `filmkit/serve/engines.py#_animate_via_gemini_omni`, `filmkit/serve/engines.py#_animate_via_volc_ark`
- 测试: `scripts/test_v13_gemini_omni_r2v.py#test_animate_via_gemini_omni_modes`, `scripts/test_v13_gemini_omni_r2v.py#test_studio_api_and_compile_integration`, `scripts/test_volc_ark_adapter.py#test_volc_ark_studio_api_settings_and_no_first_frame_batch`
- 说明: 配置里一镜写了 clip 或 image 就按外部素材处理，即使剧集 engine 是 h3（Studio 编译时已选 clip 的镜会这样进入流水线）；`gemini_omni` 模式下有角色原照或场景空景板时免静态首帧图即可直接并发转动态；火山方舟 Ark（Seedance 2.0/2.5）模式同样免静态首帧图即可单镜/批量并发直出。

### T-NATIVE-AUDIO 原生音画与外置配音
- 定义: 原生音画 = MiniMax-H3、Google Gemini Omni 或火山方舟 Seedance 生成时直接带对白/音效的音轨（`tts_engine: native_h3` 或候选 source 含 `h3` / `gemini_omni` / `volc_ark_audio`，编译后 `tts: none`，不再外置 TTS 防双重叠音）；外置配音 = edge_tts / gemini_tts / indextts 等先合成对白再混音或驱动口型。
- 代码: `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/pipeline/dialogue.py#synth_dialogue_audio`
- 测试: `scripts/test_v3_pipeline_polish.py#test_studio_store_compile_modes`, `scripts/test_v13_gemini_omni_r2v.py#test_studio_api_and_compile_integration`, `scripts/test_volc_ark_adapter.py#test_volc_ark_no_first_frame_and_audio_compile`

### T-TASK-VS-BATCH 渲染任务与批量作业
- 定义: 渲染任务 = 队列库 tasks 表里的一条，调度器以子进程跑整条 `make_film.py`，有 queued/running/succeeded/failed/canceled 状态机；批量作业 = Studio 的 batch-generate（批量生首帧图）/ batch-animate（批量图生视频）/ batch-upscale（确认剧情后批量超分）与项目级跨集 batch-animate，进度实时持久化到 Studio SQLite `batch_jobs` 表（重启后保留已完成计数/错误并自动把残留 running 回收为 interrupted）；运行中的批量参数同时每 5 秒同步到 `.filmkit_serve/batch_resume.json`，用于云算力就绪时自动续跑。
- 代码: `filmkit/serve/store.py#TaskStore`, `filmkit/serve/scheduler.py#Scheduler`, `filmkit/serve/worker.py#Worker`, `filmkit/serve/studio_store.py#save_batch_job`, `filmkit/serve/routes_batch_ops.py#batch_animate_episode`, `filmkit/serve/routes_batch_ops.py#batch_upscale_episode`, `filmkit/serve/routes_batch_ops.py#batch_animate_project_episodes`, `filmkit/serve/routes_batch_ops.py#get_batch_status`
- 测试: `scripts/test_v9_restart_resilience.py#test_batch_auto_resumes_when_compute_ready`, `scripts/test_v12_studio_full_features.py#test_persistent_batch_jobs_survive_restart`

### T-COMPUTE 云算力会话与 ComfyUI 地址
- 定义: 云算力会话 = Colab GPU 上拉起的 ComfyUI + 控制通道 + 隧道，由 ColabComputeManager 管生命周期（启动、心跳、闲置自动关机）；ComfyUI 地址 = 设置里的 `comfy_host`，所有生成/超分请求实际发往的地址。会话就绪时会把隧道地址回填到 `comfy_host`。
- 代码: `filmkit/serve/compute.py#ColabComputeManager`, `filmkit/comfy.py#ComfyClient`
- 测试: `scripts/test_compute_lifecycle.py#start compute -> auto comfy_host -> rebind queued task`

### T-FIRST-FRAME 首帧、参考图、场景空景与尾帧衔接
- 定义: 首帧 = 本镜 H3 图生视频的起始画面（Studio 选中的静态图编译为 `first_frame`）；参考图 = 角色定妆图，按出场角色喂给 H3 参考生视频；常驻场景空景板（Scene Bible）= `scenes` 表的纯无人环境参考图（严禁混入角色定妆），绑到分镜 `scene_id` 后自动作为 `<Picture 1>` 传入首帧生图与 H3 图生视频；尾帧衔接 = 用上一镜 gen 的最后一帧当下一镜首帧（CLI `link_frames`，Studio `link_prev`）；尾帧锚定 = 镜头级 `last_frame` / `last_frame_path` 图片，H3 普通图生视频接 `MiniMaxH3ImageToVideo.last_frame`，ref2va 用 `MiniMaxH3AddGuide(frame_idx=-1)`，锁住结尾构图，防止后半段人物出画或画风漂移。参考图与衔接同开时参考图优先。
- 代码: `filmkit/characters.py#plan_shot_references`, `filmkit/pipeline/shots.py#refresh_link_frame`, `filmkit/serve/routes_batch_ops.py#use_prev_last_frame`, `filmkit/serve/studio_api.py#upload_shot_last_frame`, `filmkit/serve/studio_api.py#generate_scene_ref`, `filmkit/graphs.py#h3_graph`, `filmkit/graphs.py#h3_reference_graph`, `filmkit/pipeline/shots.py#generate_shot`, `filmkit/serve/engines.py#_animate_via_comfy_h3`
- 测试: `scripts/test_short_drama_edition.py#explicit use-prev-last-frame extraction`, `scripts/test_v11_workflow_optimizations.py#test_h3_dual_frame_teacache_and_shots_hot_reroll`, `scripts/test_v11_workflow_optimizations.py#test_engines_animate_h3_scene_ref_last_frame_and_vlm_qc`, `scripts/test_v12_studio_full_features.py#test_scene_bible_and_propagation`
- 说明: 1) CLI 在分镜 YAML 里写 `last_frame:` 就生效（`make_film.py#main` 上传后传给 `generate_shot`）；2) Studio 已全链路打通 Scene Bible 与尾帧锚定：`compile_episode_config` 输出 `last_frame` 与 `scene_reference`，单镜 `animate_shot`、单集 `batch_animate_episode` 及全项目 `batch_animate_project_episodes` 均自动透传 `scene_ref_path` 与 `last_frame_path`；3) `generate_shot` 里单镜给了首帧、又没有声纹参考时走普通 H3 图生视频，参考图不生效。

### T-FILMKIT-ROOT 数据落盘根目录
- 定义: 环境变量 FILMKIT_ROOT 指定 serve 模式的数据根目录（队列库、Studio 库、assets、films、configs 都在它下面）；未设置时用仓库目录。容器镜像里设为 PVC 挂载路径，保证数据写进持久卷。
- 代码: `make_film.py#main`, `filmkit/serve/server.py#FilmServer`, `deploy/k8s/deployment.yaml`
- 说明: 镜像内默认值写在仓库根 Dockerfile 的 ENV 里。

### T-PUBLISH-CENTER 多平台分发中心与本机代理
- 定义: 多平台分发由两部分组成：1) Studio 侧差异化包装器（`filmkit/publish/packager.py`，抽 3 张封面、LLM 差异化文案、FFmpeg `-c copy` 生成各平台独立 SHA-256 视频、打包可下载 ZIP、落库 `publish_jobs` 防重发）；2) Mac 本机代理（`filmkit/publish/agent.py` + `adapters.py`，用本机 Chrome/Playwright 或 `biliup` / YouTube 官方 API 上传，登录态严格留在本地、遇扫码/验证码主动暂停等待用户亲自处理）。
- 代码: `filmkit/publish/packager.py#dedup_remux_video`, `filmkit/publish/agent.py#create_publisher_app`, `filmkit/serve/routes_publish.py#prepare_episode_publish`, `filmkit/serve/routes_publish.py#dispatch_publish_job`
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
3. 批量生成每镜静态首帧图 — `filmkit/serve/routes_batch_ops.py#batch_generate_episode`
4. 逐镜挑选候选 — `filmkit/serve/studio_api.py#pick_shot_candidate`
5. 批量图生视频先出原分辨率画面，复核后通过独立批量超分入口提质 — `filmkit/serve/routes_batch_ops.py#batch_animate_episode`, `filmkit/serve/engines.py#animate_shot_i2v`
6. 编译分镜 YAML 并提交渲染任务 — `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/serve/studio_api.py#render_episode`
7. 调度器派发子进程跑 make_film（显存感知、同实例串行、失败重试）— `filmkit/serve/scheduler.py#Scheduler`, `filmkit/serve/worker.py#Worker`
8. 取回剧集成片（支持 Range 拖动）— `filmkit/serve/studio_api.py#episode_video`
- 测试: `scripts/test_short_drama_edition.py#batch-animate + automatic last-frame chaining`, `scripts/test_studio_api.py#studio episode compile -> ASS + BGM ducking render -> stream`

### F-STORY-THEN-UPSCALE 先定剧情、确认后再超分（系统硬门槛闭环）
- 说明: 这是 R-STORY-BEFORE-UPSCALE 的标准执行路径：CLI 与 Studio 均默认不超分，必须显式确认剧情后才解锁超分（大显存 G4 自动双路并发 1080P 超分）。
1. CLI 先出不超分剧情版：`python make_film.py <cfg>`（默认 `upscale: False`；也可显式加 `--no-upscale`）— `make_film.py#main`
2. 审看后单独执行 --confirm-story，再用 --upscale 或 upscale: true 补超分，输入或原片变化时重新确认 — `make_film.py#main`, `filmkit/pipeline/shots.py#upscale_shot`
3. Studio 先跑批量转动态出原分辨率原生音画剧情版（`h3_resolution` 默认 768p 即竖屏 768x1344，可切 576p 速出；自动提取角色声纹锚点），未确认剧情时无论是否开启 `upscale_enabled` 都不会超分 — `filmkit/serve/routes_batch_ops.py#batch_animate_episode`
4. 用户在演播台点击「确认剧情」（`POST /api/studio/episodes/{eid}/confirm-story`），解锁「一键 1080P 超分」（`POST /api/studio/episodes/{eid}/batch-upscale`）或超分渲染，复用已有动态片段双路并发超分、不重新生成 — `filmkit/serve/studio_store.py#confirm_episode_story`, `filmkit/serve/routes_batch_ops.py#batch_upscale_episode`, `filmkit/serve/studio_store.py#compile_episode_config`
- 测试: `scripts/test_v5_full_optimization.py#test_story_before_upscale_gate`
- 要求: `"--no-upscale"` @ `make_film.py`; `and not args.no_upscale` @ `make_film.py`; `confirm_episode_story` @ `filmkit/serve/studio_api.py`; `batch_upscale_episode` @ `filmkit/serve/routes_batch_ops.py`

## 3. 业务规则

### R-STORY-BEFORE-UPSCALE 先完成剧情，确认无误后再超分
- 来源: 用户 2026-11-21「视频制作先完成剧情，确认剧情无误后再做超分」
- 代码: `make_film.py#DEFAULTS`, `make_film.py#main`, `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`, `filmkit/serve/studio_store.py#confirm_episode_story`, `filmkit/serve/studio_store.py#replace_episode_shots`, `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/serve/studio_api.py#animate_shot`, `filmkit/serve/routes_batch_ops.py#batch_animate_episode`, `filmkit/serve/routes_batch_ops.py#batch_upscale_episode`, `web/src/components/StoryboardStudio.tsx`
- 测试: `scripts/test_v5_full_optimization.py#test_story_before_upscale_gate`
- 要求: `"upscale": False` @ `make_film.py`; `"upscale_enabled": False` @ `filmkit/serve/studio_store.py`; `story_confirmed` @ `filmkit/serve/routes_batch_ops.py`; `if not ep.get("story_confirmed"):` @ `filmkit/serve/routes_batch_ops.py`; `UPDATE episodes SET story_confirmed=0, story_confirmed_at=0` @ `filmkit/serve/studio_store.py`
- 说明: CLI 和 Studio 均默认关闭超分。单镜、批量和跨集新拍先交付原分辨率。剧情确认和选用画面分开记录，重拍、上传、改选新候选须复核。合成时遵守超分开关与确认版本，独立 batch-upscale 直接复用已确认的动态片段。CLI 审看剧情版后单独执行 --confirm-story。单片制片脚本依次使用 master、confirm、upscale。确认版本绑定剪辑清单，超分合成沿用已审切点、字幕时序及原音轨。旧版缺失清单时须重新生成并确认剧情版。回归见 scripts/test_film_review_integrity.py 与 scripts/test_edit_timeline.py。
- 测试补充: `scripts/test_v15_full_platform_optimizations.py#test_story_confirmed_invalidation`

### R-STORY-DRIVEN-LIGHTING 画面光影按具体剧情与题材决定，不全局写死明亮画风
- 来源: 用户 2026-11-22「明亮的这个前提去掉吧，我想了下可能还是要根据具体的剧情来定，不能全局定死了」（撤回同日早先「以后短剧一律默认明亮高照度」的全局前提）
- 代码: `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`
- 禁止: `bright high-key luminous` @ `filmkit/serve/engines.py`; `[Bright High-Key Visual Lighting Rule` @ `filmkit/serve/engines.py`
- 要求: `[Story-Driven Lighting & Visual Atmosphere]` @ `filmkit/serve/engines.py`
- 说明: 项目预设（`live_action_drama` / `urban_romance`）与 AI 拆镜提示词不再强制锁死白天高照度或明亮画风，而是由每部剧的具体剧情、题材和场景氛围自然决定日景/夜景与明暗基调；无论亮场或暗场，保持人物面部布光清晰可辨、避免浑浊发灰即可。

### R-NATURAL-DEAI-REALISM 制作视频时画面与音画表演保持真实实拍质感，尽量让观众看不出是 AI 生成的（按题材适配清透白皙或胶片写实，不再全局硬锁粗糙哑光）
- 来源: 用户 2026-11-25「我感觉现在的视频AI感太强了，能不能再自然一点，尽量让观众看不出是AI视频」；2026-12-23 用户补充「为什么我这个filmkit里的人物脸做不到seedance，kling里的白皙、通透啊」「可以，还有我们锁定哪些局限的提示词，全面检查一下」
- 代码: `filmkit/cinematography.py#resolve_portrait_look`, `filmkit/cinematography.py#video_skin_look_clause`, `filmkit/pipeline/film_lut.py#build_luminous_porcelain_chains`, `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`, `filmkit/serve/engines.py#build_h3_multimodal_prompt`, `filmkit/video.py#resolve_film_finish_filter`, `filmkit/video.py#trim_clip_dead_air`, `filmkit/video.py#concat_audio`, `filmkit/serve/studio_store.py#compile_episode_config`
- 测试: `scripts/test_v10_natural_realism.py#test_natural_live_action_presets_and_h3_prompt`, `scripts/test_v10_natural_realism.py#test_natural_optical_finish_room_tone_and_dead_air_trim_e2e`, `scripts/test_v51_luminous_look_and_prompt_liberation.py#test_portrait_look_auto_resolution_and_prompt_liberation`, `scripts/test_v51_luminous_look_and_prompt_liberation.py#test_luminous_porcelain_promist_ffmpeg_real_render_and_brightening`
- 禁止: `porcelain-ivory skin` @ `filmkit/serve/engines.py`; `studio butterfly beauty` @ `filmkit/serve/engines.py`; `luminous smooth fair complexion` @ `filmkit/serve/engines.py`
- 要求: `[Natural Live-Action Directing Rules]` @ `filmkit/serve/engines.py`; `def resolve_portrait_look` @ `filmkit/cinematography.py`; `def build_luminous_porcelain_chains` @ `filmkit/pipeline/film_lut.py`; `"film_mastering": "none"` @ `filmkit/serve/studio_store.py`; `def trim_clip_dead_air` @ `filmkit/video.py`
- 说明: 1) 解绑此前全局硬编码的 `dry matte skin + real pores + zero beauty filter + 35mm film grain`，改为可按题材自动切换的 `portrait_look` 三档审美（`luminous_fair` 清透白皙人像 / `natural_balanced` 自然质感 / `gritty_cinema` 边塞粗粝写实），现代都市/情感/爆梗默认保留原生高画质直出（`film_mastering="none"`、`upscale_matte_blend=False`，按需可选 `luminous_porcelain` 或 `natural_2383`）；2) H3 实拍默认关闭逐镜独立 AI 配乐、关闭合成粉红底噪（`room_tone="none"`、`natural_audio_glue=False`）并保留去首尾发呆剪辑（`trim_dead_air=True`）；3) 风格化预设（`guofeng_xuanhuan_epic` / `guofeng_3d_dark` / `suspense_anime`）不注入任何真人肤质约束词。

### R-SHOT-CONTINUITY-QC 每镜生成后自动做人物与画面连续性质检，不达标趁热卡重抽，不让 AI 穿帮镜头进成片
- 来源: 用户规则「制作视频时画面要自然，尽量让观众看不出是 AI 生成的」；2026-11-26 `shenyan_dark_chess` 逐帧质检发现 s04 画风偏移、s07 中后段人物出画露出空椅，用户随后问「我这套AI视频工作流还有优化的空间吗」，由提交 7efb359 落地
- 代码: `filmkit/pipeline/vlm_qc.py#evaluate_shot_clip`, `filmkit/pipeline/vlm_qc.py#_score_dict_to_result`, `filmkit/pipeline/vlm_qc.py#build_reroll_prompt`, `filmkit/pipeline/shots.py#generate_shot`, `filmkit/serve/engines.py#_animate_via_comfy_h3`, `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`, `filmkit/serve/studio_store.py#compile_episode_config`, `web/src/components/SettingsView.tsx`
- 测试: `scripts/test_v11_workflow_optimizations.py#test_vlm_qc_strip_scoring_and_fail_open`, `scripts/test_v11_workflow_optimizations.py#test_h3_dual_frame_teacache_and_shots_hot_reroll`, `scripts/test_v11_workflow_optimizations.py#test_engines_animate_h3_scene_ref_last_frame_and_vlm_qc`, `scripts/test_v11_workflow_optimizations.py#test_studio_settings_schema_and_compile_passthrough`, `scripts/test_v197_full_fixes.py#test_multi_face_eval_and_issue_naming`, `scripts/test_v197_full_fixes.py#test_studio_api_qc_fail_gate`
- 要求: `"vlm_qc_enabled": True` @ `filmkit/serve/studio_store.py`; `"qc_fail_policy": "block_render"` @ `filmkit/serve/studio_store.py`; `sub_min >= max(0.0, float(min_score) - 1.5)` @ `filmkit/pipeline/vlm_qc.py`; `Never cut away to an empty background` @ `filmkit/pipeline/vlm_qc.py`; `performance_score` @ `filmkit/pipeline/vlm_qc.py`
- 说明: 1) 单独拍摄的聚焦段抽取五帧，整场按拍取样，其他路径用参考帧和生成帧组合，交给动态发现的视觉模型按 identity（脸/发型/服装）、style（场景/色温/画风）、framing（主体不出画、不切空镜、严禁镜内跳景别硬切）、artifact（双武器/多手/崩坏/黑帧/道具画错/室内无故冒火）、performance（表演自然度：眨眼、眼神流转、眉眼与头肩随台词变化，同时拦截呆滞蜡像脸与夸张八字眉/O型嘴等 AI 假表情；画面无人脸给 10 分；旧回包缺该字段按 8.0 兼容）五项打 0~10 分，performance 来自用户 2026-12-17「我感觉视频里，女主表情有点呆，不够自然」与 2026-12-20「人物表情很不自然啊，过渡也不连贯」；多人同框镜头通过 `ref_face_paths` 对每个角色逐一做 512 维 ArcFace 最佳脸匹配，任一角色不达标均判定未通过并点名角色；2) 平均分 ≥ `vlm_qc_min_score`（默认 7.0）且任一单项不低于阈值减 1.5 才算通过，防止平均分掩盖单点穿帮；3) 不通过就换 seed（每次 +7919），在提示词后追加锁机位 / 锁背景 / 不出画约束和模型给的 fix_hint 重抽，最多 `vlm_qc_max_retries` 次（0~2，默认 1），优先留合格候选；重抽次数用完仍未通过的候选标记 `!` / `.qc.json`，按 `qc_fail_policy` 处理（默认 `block_render`：演播台卡片标红并在 `/render` 与 `/batch-upscale` 合成前返回 400 拦截；`block`：生成时直接丢弃；`warn`：仅提示）；4) 缺少密钥或主动关闭可跳过，不计实测分。超时、无效回包和限流均标为待复核，旧的异常满分也不得获优。单片制片用 --allow-qc-fail 只能在本地出审片版，带问题确认须用 --note 记录复核理由；5) 默认值不一致：Studio 设置和编译出的 YAML 默认开启，CLI `make_film.py#DEFAULTS` 里没有 `vlm_qc_enabled`，手写 YAML 不写就不质检。

### R-WEIXIN-VIRAL-SKIT-CN 视频号转型 1-2 分钟高完播爆梗短视频，人物建模与场景贴合中国本土审美（不强锁单眼皮黄皮），并去短剧视觉/容器指纹
- 来源: 用户 2026-11-25「我觉得视频号的策略需要调整一下，不做短剧了，做那种1到2分钟的爆梗，太长了都看不完，还有人物建模要中国化」；2026-12-23 用户要求解除单眼皮/黄皮/强哑光局限锁、支持白皙通透商业质感
- 代码: `filmkit/serve/engines.py#CHINESE_LOCALIZATION_PROMPT`, `filmkit/serve/engines.py#PROJECT_PRESETS`, `filmkit/serve/engines.py#run_ai_breakdown`, `filmkit/serve/studio_api.py#generate_character_ref`, `filmkit/serve/studio_store.py#create_project`, `filmkit/serve/studio_store.py#compile_episode_config`, `filmkit/video.py#write_ass`, `filmkit/publish/packager.py#PLATFORMS`, `filmkit/publish/packager.py#dedup_remux_video`
- 测试: `scripts/test_v10_natural_realism.py#test_chinese_viral_skit_and_localization`, `scripts/test_v6_publish_center.py#test_packager_dedup_covers_and_copy`, `scripts/test_v51_luminous_look_and_prompt_liberation.py#test_portrait_look_auto_resolution_and_prompt_liberation`
- 禁止: `studio neutral luxury` @ `filmkit/serve/studio_api.py`; `comment=filmkit:` @ `filmkit/publish/packager.py`
- 要求: `"chinese_viral_skit"` @ `filmkit/serve/engines.py`; `[Chinese Character & Environment Authenticity]` @ `filmkit/serve/engines.py`; `portrait_casting_look_clause` @ `filmkit/serve/studio_api.py`; `preset: str = "chinese_viral_skit"` @ `filmkit/serve/studio_store.py`; `"skit_variety"` @ `filmkit/video_subtitles.py`; `"-map_metadata", "-1"` @ `filmkit/publish/packager.py`
- 说明: 1) 新建项目默认预设为 `chinese_viral_skit`（1-2 分钟、60-110 秒高完播爆梗结构）；2) 角色定妆图与拆镜保持自然协调的中国/东亚人物审美与契合剧情的本土环境，由 `portrait_look` 控制清透白皙或自然写实档位，不再强制单眼皮/黄皮/菜场模板；3) `chinese_viral_skit` 默认启用 `viral_skit` 轻综艺包装与 `-map_metadata -1` 容器净身。

### R-AI-LABEL-ON-PUBLISH 视频号发布自动勾选「内容由AI生成」，不勾「声明原创」
- 来源: 用户反馈视频号「这部剧又被限流了」后由提交 9ac8c39（2026-11-24）落地的发布约定；它和用户规则「尽量让观众看不出是 AI 生成的」并存：那条只管画面和音画质感，不能拿来去掉平台的 AI 内容标注
- 代码: `filmkit/publish/adapters.py#_select_weixin_ai_declaration`, `filmkit/publish/packager.py#sanitize_weixin_copy`
- 测试: `scripts/test_v8_publish_pull_agent.py#test_weixin_login_cookie_and_short_title_fixes`
- 要求: `"内容由AI生成",` @ `filmkit/publish/adapters.py`
- 说明: 1) 视频号填表后自动打开发表页底部「视频标注」下拉，按优先级点选「内容由AI生成」等 AI 声明项（兼容 `<wujie-app>` Shadow DOM），已勾选就跳过；2) 找不到下拉框或选项时返回 False，并在日志里提示用户在草稿箱发表前手动勾选；3) 全程不勾「声明原创」，避免 AI 视频触发原创复核扣分；4) 文案侧 `sanitize_weixin_copy` 把单独的 `#AI` 统一成 `#AI影像`，话题最多 3 个，并拦截「短剧 / 第X集 / 追更」等高敏词。

### R-FINAL-SELF-CHECK 成片必须过自检，黑屏、音轨截断的废片不交付
- 来源: 提交 e2ee135 / 0120bb4（2026-09-01）「成片质量自检 verify gate」「内容级自检:抓「技术指标全对但片子废了」的两类情况」；是用户规则「制作视频时画面要自然，尽量让观众看不出是 AI 生成的」在成片层的最后一道兜底（R-SHOT-CONTINUITY-QC 管单镜，这里管整片）
- 代码: `filmkit/pipeline/verify.py#verify`, `filmkit/pipeline/verify.py#run_check`, `make_film.py#main`
- 测试: `scripts/test_v10_natural_realism.py#Natural realism assemble verify failed`, `scripts/test_v5_full_optimization.py#Clean film verify failed`, `scripts/test_v15_full_platform_optimizations.py#test_verify_negative_cases`
- 要求: `sys.exit("成片自检未通过` @ `make_film.py`; `BLACK_RATIO_FAIL = 0.10` @ `filmkit/pipeline/verify.py`; `FREEZE_MIN_SECONDS = 2.0` @ `filmkit/pipeline/verify.py`
- 说明: 1) `make_film.py#main` 拼完成片后自动调 `verify`，按解码后的实际数据检查五项：可播放性、音轨截断（比视频短 1 秒以上判失败）、片尾 0.25s 残留人声（warning）、全黑画面占比（>10% 判失败，2%~10% warning）、连续定格画面（>=2s warning）；2) Studio 渲染任务就是子进程跑 `make_film.py`，同样经过这道自检；也可 `python make_film.py verify <成片>` 单独查；3) 已在 `test_v15_full_platform_optimizations.py#test_verify_negative_cases` 补齐黑屏超标、音轨截断、定格告警的负向拦截实测。

### R-STUDIO-MOBILE-ADAPT 演播台网页手机端完整适配，窄屏不横向溢出
- 来源: 用户全局规则「所有功能都要做到手机端完美适配，滑动时内容不得跑出屏幕」；提交 a41e7e0（2026-11-29）对 filmkit 演播台落地（320px / 390px 宽度）
- 代码: `web/src/index.css`, `web/src/App.tsx#App`, `web/src/components/StoryboardStudio.tsx`, `web/src/components/SettingsView.tsx`, `web/src/components/CharacterBible.tsx`, `web/src/components/AnalyticsView.tsx`, `web/src/components/PublishCenter.tsx`
- 要求: `overflow-x: clip;` @ `web/src/index.css`; `min-h-[100dvh] w-full overflow-x-clip` @ `web/src/App.tsx`
- 说明: 1) `html` / `body` / `#root` 统一 `width: 100%` + `overflow-x: clip`（`clip` 不像 `hidden` 那样生成滚动容器，顶栏 `md:sticky` 不受影响），表单控件 `max-width: 100%` + `min-width: 0` 防止撑破容器；2) 根节点用 `100dvh` 适配移动浏览器地址栏伸缩，并留 `safe-area-inset-bottom`；3) 顶栏、分镜台（含「确认剧情」「1080P 超分」按钮）、设置页（含 VLM 质检开关）、角色库、数据分析、分发中心在窄屏下改为换行 / 自适应宽度；4) 目前只有构建（`cd web && npm run build`）和人工 320px / 390px 视口检查，没有自动化的视口截图测试。

### R-NATIVE-AUDIO-SUBTITLE-SYNC 原生有声视频必须标准普通话发声且字幕与真实语音起止毫秒对齐
- 来源: 用户 2026-12-07 审片反馈「口音和字幕对不上啊」（复听实测发现原生 5 秒镜头长台词后半句截断/漏句、伪方言提示词导致声调漂移、且字幕未按真实人声起止对齐）
- 代码: `filmkit/pipeline/audio_sync.py#detect_vocal_intervals`, `filmkit/pipeline/audio_sync.py#detect_speech_window`, `filmkit/pipeline/audio_sync.py#asr_audit_clip`, `filmkit/pipeline/audio_sync.py#align_clauses_to_audio`, `filmkit/serve/engines.py#build_gemini_omni_prompt`, `make_film.py#main`
- 测试: `scripts/test_v14_audio_subtitle_sync.py#test_char_coverage_ratio`, `scripts/test_v14_audio_subtitle_sync.py#test_vocal_intervals_and_alignment`, `scripts/test_v14_audio_subtitle_sync.py#test_omni_prompt_mandarin_guard`
- 要求: `standard Mainland Mandarin Chinese` @ `filmkit/serve/engines.py`; `def detect_vocal_intervals` @ `filmkit/pipeline/audio_sync.py`; `detect_speech_window` @ `make_film.py`
- 说明: 1) Gemini Omni 提示词明确要求标准大陆普通话与准确四声（禁止让模型自由脑补“农村口音”导致洋腔或声调漂移），并要求 0.4s 自然开口、全字完整说完；2) 按台词字数、自然停顿和动作留白估算时长，逐字核对多读和漏读。听写文字有误时改用剧本对白配合波形对齐；3) 合成阶段通过 `filmkit/pipeline/audio_sync.py` 对 220–3200Hz 人声频段做 20ms RMS 包络检测（离线即可生效），配合 Gemini Flash 逐字听写覆盖率校验（< 0.85 拦截）与分句波形锚定，确保画面口型、人声和字幕严格一致。

### R-SCRIPT-REVIEW-PRE-SHOOT 开拍前支持 0-GPU 剧本与分镜五维审定、逐镜批注、一键修订及可选开拍硬门禁
- 来源: 用户 2026-12-20「filmkit是不是缺少剧情审定的部分？」「全部落地吧」（与 `R-STORY-BEFORE-UPSCALE` 形成前后双门禁：前期 0-GPU 剧本/分镜定稿审定 + 拍完原分辨率后审片确认再超分）
- 代码: `filmkit/script_review.py#audit_script_deterministic`, `filmkit/script_review.py#audit_script_smart`, `filmkit/script_review.py#revise_script_with_feedback`, `filmkit/serve/studio_store.py#set_script_review_decision`, `filmkit/serve/studio_store.py#is_script_approved_fresh`, `filmkit/serve/routes_script_review.py#register_script_review_routes`, `filmkit/serve/routes_script_review.py#build_zero_gpu_animatic`, `filmkit/serve/routes_batch_ops.py#batch_generate_episode`, `filmkit/serve/routes_batch_ops.py#batch_animate_episode`, `filmkit/production_preflight.py#review_script`, `web/src/components/studio/ScriptReviewPanel.tsx`
- 测试: `scripts/test_v370_script_review.py#test_deterministic_and_llm_script_audit_and_cli`, `scripts/test_v370_script_review.py#test_studio_script_review_lifecycle_gate_and_animatic_e2e`
- 要求: `def audit_script_deterministic` @ `filmkit/script_review.py`; `def build_zero_gpu_animatic` @ `filmkit/serve/routes_script_review.py`; `"require_script_approval_before_shoot": False` @ `filmkit/serve/studio_store.py`; `def _enforce_script_approval_gate` @ `filmkit/serve/routes_batch_ops.py`
- 说明: 1) 开拍前 0-GPU 阶段提供五维审稿（叙事结构与冲突、台词语速与口语自然度、角色/道具/场景/跨集昼夜伤势连戏、动作因果链、电影分镜语言），离线确定性引擎零延迟出分并可选叠加 LLM 深度语义审查（v6.3 起增加第 6 维 `viral` 爆款情绪与题材合规，见 `R-VIRAL-SCRIPT-REVIEW`）；2) 支持逐镜人工批注、AI 一键修订（先 `dry_run` 看逐镜 Diff 再应用，自动留档快照可任意回滚）与纯 CPU FFmpeg 动态有声分镜预演（Animatic）；3) 剧本审定状态机为 `draft -> reviewing -> changes_requested -> approved` 并按内容哈希校验新鲜度：改剧情或改镜台词/画面描述/出场角色自动重置为 `draft`，单纯生图或生成视频候选绝不误撤销已通过的剧本审定；4) `require_script_approval_before_shoot` 可在设置中按需开启，开启后未审定通过的剧集调用 `batch-generate` / `batch-animate` 返回 HTTP 409 拦截，杜绝坏剧本浪费 GPU 算力。

### R-SINGLE-DIALOGUE-SUBTITLE 成片只保留一种对白字幕，默认不压制剧情解说贴片与大结局/完结字幕
- 来源: 用户 2026-12-21「能不要加那些剧情解说的字幕吗，还有那些大结局等」「保持一种字幕就好」
- 代码: `filmkit/production.py#_assemble`, `filmkit/production.py#_build_studio_shots_payload`, `filmkit/pipeline/assemble.py#assemble`, `filmkit/serve/routes_qc_storage.py#register_qc_storage_routes`
- 测试: `scripts/test_v380_google_models_and_acting.py#test_single_dialogue_subtitle_only_default`
- 要求: `FILMKIT_ENABLE_OVERLAY_OUTRO` @ `filmkit/production.py`; `show_extra_overlays = bool(cfg.get("show_overlays", False))` @ `filmkit/pipeline/assemble.py`; `show_extra_overlays = bool(ep.get("show_overlays", False))` @ `filmkit/serve/routes_qc_storage.py`
- 说明: 1) 全片成片只保留底部单一对白字幕样式（`cinema_sub` 白字黑边），不叠加顶部/画面中的剧情解说文字贴片（`overlay` / `overlay_text`）及片尾“全篇完”“第一集完”“大结局”等完结花字（`outro`）；2) `filmkit/production.py` 默认关闭 `overlay` 和 `outro`（仅在显式设置 `FILMKIT_ENABLE_OVERLAY_OUTRO=1` 时启用），且同步到 Studio 的分镜 `overlay_text` 一律置空；3) `filmkit/pipeline/assemble.py` 与 `filmkit/serve/routes_qc_storage.py` 默认关闭 `overlays`（仅在显式 `show_overlays=True` 时启用），`viral_skit` 保留原帧率与字幕样式，仅使用用户明确填写的标题或片尾，不再从项目名推断标题或自动添加结束语。

### R-SCENE-MODE-NO-STIFF 制片默认用整场戏拍法，杜绝表情动作运镜呆板与拼凑感
- 来源: 用户 2026-12-21「人物表情、动作以及运镜都好呆板啊。拼凑感太强了」「根本达不到持械入宋的水准」「后续拍其它剧集也会出现这个情况吗」「全部优化」「全部最优」「全部补全」
- 代码: `filmkit/cinematography.py#build_multishot_scene_prompt`, `filmkit/cinematography.py#generate_character_angle_ref`, `filmkit/graphs.py#h3_reference_graph`, `filmkit/graphs.py#h3_latent_upscale_graph`, `filmkit/graphs.py#acestep15_bgm_graph`, `filmkit/graphs.py#resolve_lora_model`, `filmkit/graphs.py#resolve_h3_spectrum`, `filmkit/graphs.py#resolve_sol_attn`, `filmkit/graphs.py#resolve_sol_vae`, `filmkit/graphs.py#resolve_h3_tara`, `filmkit/graphs.py#resolve_h3_latent_upscaler`, `filmkit/graphs.py#resolve_h3_fun_controlnet`, `filmkit/production.py#normalize_scene_shot`, `filmkit/production.py#_extract_tail_guide_clip`, `filmkit/production.py#judge_scene_candidate`, `filmkit/production.py#score_scene_identity`, `filmkit/production.py#score_scene_voice_timbre`, `filmkit/production.py#_apply_auto_character_loras`, `filmkit/production.py#_dynamics_rank_bonus`, `filmkit/production.py#_is_high_score_draft`, `filmkit/production.py#select_beats_for_face_refine`, `filmkit/production_preflight.py#expand_scene_beats_for_review`, `filmkit/pipeline/face_lock.py#make_face_closeup_ref`, `filmkit/pipeline/motion_qc.py#evaluate_clip_dynamics`, `filmkit/pipeline/gnm_face_qc.py#evaluate_clip_face_gnm`, `filmkit/pipeline/h3_lora_trainer.py#prepare_character_lora_dataset`, `filmkit/pipeline/h3_lora_trainer.py#prepare_cast_lora_datasets`, `filmkit/pipeline/h3_lora_trainer.py#resolve_auto_character_loras`, `filmkit/pipeline/film_lut.py#ensure_kodak_2383_lut`, `filmkit/pipeline/audio_post.py#polish_cinema_dialogue_audio`, `filmkit/pipeline/audio_post.py#generate_neural_foley_clip`, `filmkit/pipeline/audio_post.py#build_act_structured_score_prompt`, `filmkit/pipeline/assemble.py#assemble`, `filmkit/video.py#probe_integrated_lufs`, `filmkit/serve/engines.py#_animate_via_comfy_h3`, `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`
- 测试: `scripts/test_v390_scene_mode.py#test_multishot_prompt_and_normalize`, `scripts/test_v390_scene_mode.py#test_scene_judge_and_reroll`, `scripts/test_v390_scene_mode.py#test_v400_motion_ref_15s_hybrid_turbo_and_selective_refine`, `scripts/test_v390_scene_mode.py#test_v410_tail_guide_latent_upscale_controlnet_context_windows_and_lora_trainer`, `scripts/test_v390_scene_mode.py#test_v420_kodak2383_halation_24fps_audio_adr_multi_angle_and_studio_parity`, `scripts/test_v390_scene_mode.py#test_v430_spectrum_zero_loss_latent_clearvoice_and_mmaudio_foley`, `scripts/test_v390_scene_mode.py#test_v440_motion_qc_luma_grain_shutter_solattn_tara_acestep15_and_novasr`, `scripts/test_v390_scene_mode.py#test_v460_latent_refine_lip_weight_early_stop_cast_lora_and_lufs`, `scripts/test_v390_scene_mode.py#test_v470_studio_full_parity_scene_voice_timbre_color_match_and_auto_lora`, `scripts/test_v45_gnm_face_qc.py#test_gnm_aggregate_distinguishes_vivid_vs_frozen_stare_vs_ots`, `scripts/test_v45_gnm_face_qc.py#test_production_pick_best_penalizes_gnm_defects`
- 要求: `def build_multishot_scene_prompt` @ `filmkit/cinematography.py`; `off-camera scene partner` @ `filmkit/cinematography.py`; `face_closeup_refs: bool = True` @ `filmkit/production.py`; `min_takes: int = 3` @ `filmkit/production.py`; `draft_latent_refine: bool = True` @ `filmkit/production.py`; `scene_color_match: bool = False` @ `filmkit/production.py`; `def score_scene_voice_timbre` @ `filmkit/production.py`; `def _apply_auto_character_loras` @ `filmkit/production.py`; `H3_SCENE_MAX_FRAMES = 17 * H3_SCENE_MAX_K + 5` @ `filmkit/production.py`; `H3_TURBO_PRESET = {` @ `filmkit/graphs.py`; `def h3_latent_upscale_graph` @ `filmkit/graphs.py`; `SpectrumApplyMiniMaxH3` @ `filmkit/graphs.py`; `SolAttentionPatch` @ `filmkit/graphs.py`; `TARAH3TemporalAlignment` @ `filmkit/graphs.py`; `def evaluate_clip_dynamics` @ `filmkit/pipeline/motion_qc.py`; `def evaluate_clip_face_gnm` @ `filmkit/pipeline/gnm_face_qc.py`; `def prepare_cast_lora_datasets` @ `filmkit/pipeline/h3_lora_trainer.py`; `def probe_integrated_lufs` @ `filmkit/video_audio.py`; `output_fps: int = 24` @ `filmkit/production.py`; `def ensure_kodak_2383_lut` @ `filmkit/pipeline/film_lut.py`; `def polish_cinema_dialogue_audio` @ `filmkit/pipeline/audio_post.py`; `polish_cinema_dialogue_audio` @ `filmkit/pipeline/assemble.py`; `resolve_sol_vae` @ `filmkit/serve/engines.py`
- 说明: 1) 制片脚本支持单拍电影首帧（`first_frame`）与多拍整场戏，原生支持 5~15 秒（`124~362` 帧 17k+5 网格，单镜聚焦默认 5.2~7.3 秒黄金短剧节奏），启用 `MiniMaxH3ContextWindows` 滑窗时可扩展至 30 秒（719 帧）；按用户 2026-12-24「一直盯着镜头不奇怪吗？」「全部优化」纠正早期过度正脸盯镜负优化，全面回归自然 180 度影视对话视线（`off_left`/`off_right`/`each_other`/`near_axis`/`ots`/`at_prop`），不再强行把全剧焊死成 0 度盯镜头或用正则篡改侧拍调度，保持高信噪比精简正向提示词；2) 锁脸传角色定妆图并按需附带 1024x1024 大脸特写与 3/4 侧脸参考照（已有宽景/双人/过肩电影首帧 `first_frame` 时自动跳过冲突的大脸裁切追加，防止诱发中段跳切特写），3/4 侧脸与过肩反打 ArcFace 门禁自适应放宽至 0.48，不暗中淘汰自然多视角好镜；3) 支持同场景同角色 5 帧尾段续拍（`MiniMaxH3AddGuide`）、`motion_refs` 参考视频叠加 `TARAH3TemporalAlignment` 时序 RoPE 对齐、`MiniMaxH3FunControlNetApply` 骨架/深度控制与局部视频重绘、`SolAttentionPatch` + `minimax_h3_sol_vae_fp16` Blackwell 高速解码、多层 LoRA 叠加与 `musubi-tuner` H3 专属 LoRA 训练；4) 快速直拍已升级默认自动探测并启用实测零损的 FL2VA Turbo 8 步 v1.2 + Scheduled SolAttention（显式设 `FILMKIT_H3_FULL_STEPS=1` 或远端未安装时自动回落 18 步全精度 + Spectrum 单遍直出），选片层融合 ArcFace + VLM（默认 6.3 门槛，仍硬拦乱码/缺动作）+ ASR + 光流 + Google GNM v4 GLR 729 点面部质检 + 离线内烧字幕与未规划跳切拦截；5) 成片母带统一锁原生 24fps、保留 H3 原生同步物理拟音与真实声场（默认关闭合成假音效 `AUTO_IMPACT_SFX`、突兀 `AUDIO_VACUUM` 与冗余 `aecho` 人工回声，默认平滑渐隐收口并按需可开），竖屏字幕落在底部 14% 安全区配 4px 清晰描边，支持 ClearerVoice + NovaSR 人声精修与无对白镜专属神经拟音；6) 确认剧情后支持 SeedVR2 7B 或 MiniMax-H3 原生潜在空间 3D 超分（`h3_latent`，优先直接 `LoadLatent` 跳过二次编码，0.55 低噪精修严格锁口型并保留确认版原音轨），并在防油融合后仅对 ArcFace 低于 0.72 的非远景镜头段做定向 FaceFusion 精修并校验提升后才合回。

### R-WRITERS-ROOM-MULTI-STAGE 编剧采用 4 阶段多智能体编剧室与机械语态卡/跨集伏笔账本，禁止单次 Prompt 一锅炖与假循环打磨
- 来源: 用户 2026-12-22「我发现现在的编剧能力有点弱，上网搜索一下资料看看有没有办法补上来」「全部落地」「全部补齐」「继续补全」
- 代码: `filmkit/writers_room.py#run_writers_room`, `filmkit/writers_room.py#normalize_voice_card`, `filmkit/writers_room.py#merge_story_ledger`, `filmkit/writers_room.py#audit_writers_room_draft`, `filmkit/writers_room.py#audit_actor_table_read`, `filmkit/writers_room.py#audit_spatial_blocking`, `filmkit/writers_room.py#run_blind_line_attribution`, `filmkit/writers_room.py#discover_openai_compat_model`, `filmkit/writers_room.py#resolve_stage_route`, `filmkit/lorebook.py#query_lorebook_hybrid`, `filmkit/lorebook.py#export_h3_production_script`, `filmkit/production.py#polish_script`, `filmkit/script_review.py#audit_script_deterministic`, `filmkit/serve/routes_script_review.py#register_script_review_routes`, `filmkit/serve/routes_series_workflow.py#register_series_workflow_routes`, `filmkit/serve/studio_store.py#update_story_ledger`, `filmkit/serve/studio_store.py#rebuild_lorebook`, `filmkit/serve/engines.py#run_ai_breakdown`
- 测试: `scripts/test_v48_writers_room.py#test_voice_card_story_ledger_and_deterministic_audit`, `scripts/test_v48_writers_room.py#test_multi_round_writers_room_and_stage_model_routing`, `scripts/test_v48_writers_room.py#test_studio_api_writers_room_voice_card_and_ledger_e2e`, `scripts/test_v49_sota_writers_room.py#test_blind_line_attribution_and_rewrite_trigger`, `scripts/test_v49_sota_writers_room.py#test_spatial_blocking_tracker_catches_teleport`, `scripts/test_v49_sota_writers_room.py#test_40_episode_lorebook_hybrid_rag_and_h3_script_export`, `scripts/test_v49_sota_writers_room.py#test_studio_api_lorebook_and_export_script_e2e`
- 要求: `def run_writers_room` @ `filmkit/writers_room.py`; `def normalize_voice_card` @ `filmkit/writers_room.py`; `def merge_story_ledger` @ `filmkit/writers_room.py`; `def audit_writers_room_draft` @ `filmkit/writers_room_audit.py`; `def audit_actor_table_read` @ `filmkit/writers_room_audit.py`; `def audit_spatial_blocking` @ `filmkit/writers_room_audit.py`; `def run_blind_line_attribution` @ `filmkit/writers_room_audit.py`; `def discover_openai_compat_model` @ `filmkit/writers_room.py`; `def resolve_stage_route` @ `filmkit/writers_room.py`; `def query_lorebook_hybrid` @ `filmkit/lorebook.py`; `def export_h3_production_script` @ `filmkit/lorebook.py`; `writers_room_enabled` @ `filmkit/serve/studio_store.py`; `writers_room_pitch_count` @ `filmkit/serve/studio_store.py`; `voice_card_json` @ `filmkit/serve/studio_store.py`; `lorebook_json` @ `filmkit/serve/studio_store.py`; `/episodes/{eid}/writers-room` @ `filmkit/serve/routes_script_review.py`; `/projects/{pid}/story-ledger` @ `filmkit/serve/routes_script_review.py`; `/projects/{pid}/lorebook` @ `filmkit/serve/routes_script_review.py`; `/episodes/{eid}/writers-room/export-script` @ `filmkit/serve/routes_script_review.py`
- 说明: 1) 把「写好故事」与「填分镜工程 JSON」彻底解耦为全栈 SOTA 闭环：超长剧 Lorebook Hybrid RAG（实体图谱 + 中英双粒度 BM25 + 未回收暗桩保底，支撑 30~60+ 集零失忆）-> 3 路差异化反转提案头脑风暴择优（结合全季弧光与上一集结构指纹防连续两集三板斧复刻）-> 故事结构师（强制输出每场 `spatial_state` 空间位置与跨场物理移动动因）-> 对白医生（内置分题材正反 Few-Shot 标杆库、历史高分集风格锚点与机械人物语态卡 `secret_motive/speech_syntax/deflection_tactic/forbidden_words/anchor_lines`，输出 `objective/subtext/physical_tell/line` 双层潜台词剧本）-> 独立盲测去角色名台词归因（`<80%` 判定声音坍塌自动打回）+ 跨场空间动线防瞬移硬检（无过渡瞬移直接触发结构级回炉）+ 独立演员围读 + 6 维严苛裁判与结构级/对白级智能定向回炉（完整传全剧本防尾场截断，始终保留历史最高分）-> 视听导演转译（支持 `studio_shots` 与 `h3_scenes`）；2) 支持 `export_h3_production_script` 一键导出通过 `compile()` 校验、符合 `filmkit.production.load_spec` 规范的可执行 MiniMax-H3 Python 制片脚本；3) 维护项目级因果伏笔账本 `story_ledger` 与持久化 `lorebook_json`，演播台 `WritersRoomPanel.tsx` 在线展示双层剧本、盲测归因率、空间动线轨迹、伏笔账本、长剧记忆库检索重建与一键导出制片脚本；4) 支持分阶段跨模型接力路由及 OpenAI 兼容网关动态自动发现最新 Claude 模型（`auto:claude`，绝不硬编码死版本号）与 Gemini 深度思考模式。

### R-WATCHABLE-NARRATIVE-NO-ROULETTE 叙事观赏性优先：台词信息完整不拆谜语，打破一人一句轮流报幕，严防跨剧 LoRA 串脸与违和道具
- 来源: 用户 2026-12-24 审看续集第 4 集反馈「那个第四集几乎就是一镜一个台词轮流来，比最开始什么不优化的那版差远了」「根本没啥观赏价值」「全部优化」
- 代码: `filmkit/writers_room.py#audit_narrative_watchability`, `filmkit/writers_room.py#audit_actor_table_read`, `filmkit/cinematography.py#clean_micro_acting_and_gadgets`, `filmkit/cinematography.py#build_multishot_scene_prompt`, `filmkit/lorebook.py#discover_character_loras`, `filmkit/lorebook.py#export_h3_production_script`, `filmkit/pipeline/h3_lora_trainer.py#is_same_project_lora_prefix`, `filmkit/production.py#_apply_auto_character_loras`
- 测试: `scripts/test_v58_watchability_and_anti_turntaking.py#test_cross_project_lora_strict_isolation`, `scripts/test_v58_watchability_and_anti_turntaking.py#test_audit_narrative_watchability_catches_all_four_defects`, `scripts/test_v58_watchability_and_anti_turntaking.py#test_clean_micro_acting_and_two_shot_prompt`, `scripts/test_v58_watchability_and_anti_turntaking.py#test_focused_shots_export_granularity`
- 要求: `def audit_narrative_watchability` @ `filmkit/writers_room_audit.py`; `def clean_micro_acting_and_gadgets` @ `filmkit/cinematography.py`; `"two_shot": (` @ `filmkit/cinematography.py`; `shot_granularity: str = "multishot_scenes"` @ `filmkit/lorebook.py`; `def is_same_project_lora_prefix` @ `filmkit/pipeline/h3_lora_trainer.py`
- 说明: 1) 从容节奏靠减少单场切镜数（15 秒整场只排 2~3 拍，或使用 `shot_granularity="focused_shots"` 导出 按台词时长与气口向上对齐 17k+5 帧的聚焦单镜/双人同框镜，每镜仅传 1~2 位实际入画角色参考照），严禁把完整句子砍成 <9.5 字听不懂前因后果的半截电报谜语，恢复 12~24 字筹码清晰、因果完整的自然人话；2) `audit_narrative_watchability` 检查 100% A->B->C->D 一人一句轮流报幕、电报谜语短词、末场天降零铺垫陌生大佬（如「陈董」）与非警匪剧的执法记录仪/对讲机违和道具，要求高潮安排主角连续 2~3 拍剥皮反杀、双人同框互动（`two_shot`）与无声破防反应。连续独白和缺少行动的反转也纳入复审，确保听者、物证交接、空间和反应有画面承接。用 continuity_id 标明同一场，尾帧只接连续动作，反应剪辑可在原声结束前先切画面；3) `clean_micro_acting_and_gadgets` 自动剥离 `Baseline:` / `Gaze shift:` / `Physiological reaction:` 等临床标签与易诱发保安对讲机幻觉的英文词，并压缩超长 `tone`；4) `is_same_project_lora_prefix` 在导出层与渲染层双保险隔离跨项目同名角色简称（如现代都市剧 `shen` 沈知意绝不误挂古装剧 `xqz_shen` LoRA）。

### R-VIRAL-SCRIPT-REVIEW 剧本审定必须评估钩子、情绪曲线、反转、爽点、毒点与题材合规，向爆款 AI 短剧口径靠拢
- 来源: 用户 2026-12-29 诊断《热搜撤不掉的十五分钟》第 1 集平淡却被旧审定 89 分放行（35 句台词几乎句句感叹号、术语播报、开场 3 秒无人物冲突、无打脸/身份反转/金句），要求剧本向爆款 AI 短剧靠拢，题材转向玄幻/志怪/异能/历史权谋
- 代码: `filmkit/script_review.py#audit_viral_hooks`, `filmkit/script_review.py#classify_payoff`, `filmkit/script_review.py#shot_intensity`, `filmkit/script_review.py#count_jargon_terms`, `filmkit/script_review.py#weighted_overall_score`, `filmkit/script_review.py#audit_script_deterministic`, `filmkit/script_review.py#audit_script_smart`, `filmkit/script_review.py#revise_script_with_feedback`, `filmkit/writers_room.py#format_viral_dialogue_block`, `filmkit/writers_room.py#_build_dialogue_prompt`, `filmkit/writers_room.py#_build_humanizer_prompt`, `filmkit/writers_room.py#_build_architect_prompt`, `filmkit/writers_room.py#_build_critic_prompt`, `web/src/components/studio/ScriptReviewPanel.tsx`
- 测试: `scripts/test_v63_viral_script_review.py#test_hotsearch_ep01_regression_drops_and_warns`, `scripts/test_v63_viral_script_review.py#test_good_xuanhuan_sample_passes_viral`, `scripts/test_v63_viral_script_review.py#test_opening_hook_and_goal_window`, `scripts/test_v63_viral_script_review.py#test_intensity_curve_flat_vs_varied`, `scripts/test_v63_viral_script_review.py#test_first_twist_timing`, `scripts/test_v63_viral_script_review.py#test_end_hook_variants`, `scripts/test_v63_viral_script_review.py#test_payoff_density_types_and_reaction_chain`, `scripts/test_v63_viral_script_review.py#test_poison_grudge_late_vs_early`, `scripts/test_v63_viral_script_review.py#test_exclaim_long_sentence_jargon_dialogue_ratio`, `scripts/test_v63_viral_script_review.py#test_compliance_keywords_and_genre`, `scripts/test_v63_viral_script_review.py#test_llm_rubric_merge_and_weighting`, `scripts/test_v63_viral_script_review.py#test_writers_room_viral_dialogue_block_and_prompts`
- 要求: `def audit_viral_hooks` @ `filmkit/script_review.py`; `scores["viral"] = viral["score"]` @ `filmkit/script_review.py`; `"viral": 0.22` @ `filmkit/script_review.py`; `VIRAL_LLM_RUBRIC` @ `filmkit/script_review.py`; `def format_viral_dialogue_block` @ `filmkit/writers_room.py`; `{ key: "viral", label: "爆款情绪" }` @ `web/src/components/studio/ScriptReviewPanel.tsx`
- 说明: 1) 剧本审定新增第 6 维 `viral`（爆款情绪，占综合分 22%，旧报告无该维度时沿用五维权重），确定性规则逐项计算：开场 3 秒是否有人物冲突或台词、前 3 秒新信息点（标准 ≥3）、钩子四型（冲突前置/悬念提问/强结果预告/反常识）、6 秒内是否亮出主角诉求、每 15 秒切片情绪强度 1-5 分及相邻持平次数（≥3 判节奏不合格）、首个反转是否在 30 秒内、结尾 5 秒钩子、五类爽点（逆袭打脸/身份反转/真相揭露/温情瞬间/视觉奇观，支持分镜 `payoff_type` 显式标注）每分钟密度（标准 3-4）、打脸围观者「嘲讽→震惊→恐惧/懊悔→崇拜」反应链、伪爽点、隔夜仇毒点、感叹号滥用（≥50% 句子带感叹号）、单句 >16 字、一句 ≥3 个术语或数字筹码的播报腔、对白占比（<40% 不合格）；2) 题材合规：主线涉及政治、军事、外交、国家安全、民族、宗教、司法、公安的关键词在 ≥2 镜或梗概出现时报一类审核风险 warn，零星出现给 info；仿冒真实历史/公众人物、魔改四大名著报 warn；同时输出题材判别（玄幻/志怪/异能/历史权谋/都市职场）；3) `audit_script_smart` 的 LLM 审稿加入同口径 rubric，返回的 `viral` 分与规则分 4:6 融合，`viral_detail`（钩子类型、情绪曲线、爽点拍、毒点、金句、合规分类）并入 `metrics.viral.llm`；4) 编剧室在架构、台词、去 AI 味打磨与评审四个阶段注入同口径约束：角色从自身欲望和立场对戏、不替叙述者报信息，「压→反压→爽→钩子」节拍，四层围观反应链，毒点禁止项，单句 ≤16 字、一句最多 1 个术语或数字筹码、感叹号只给爆点句；温情/生活类题材改用「铺垫→小阻碍→暖点/笑点→余韵钩子」且不硬塞打脸；离线一键修订会把一句多个感叹号收成句末一个；5) 回归样例：热搜第 1 集旧口径 89 分 pass，新口径 77 分 needs_revision（viral 33），出现开场钩子弱、感叹号滥用、术语堆叠、爽点密度偏低 4 条 warn。

### R-UNIFIED-V6-OPTIMAL-CORE 三轨内核统一、镜头级混合路由、海外译制与多副本分布式高可用闭环
- 来源: 用户 2026-12-29 问「目前filmkit是最优的吗」并指示「全部做到最优」「全部优化到最优」「全部优化」
- 代码: `filmkit/production_spec.py#export_episode_to_spec`, `filmkit/production_spec.py#normalize_spec_dict`, `filmkit/production_spec.py#spec_to_film_spec`, `filmkit/production.py#resolve_production_shot_engine`, `filmkit/production_routing.py#apply_spatial_guardrail_to_prompt`, `filmkit/publish/overseas_dub.py#synthesize_overseas_dub_video`, `filmkit/serve/engine_adapters/lipsync_cloud.py#run_cloud_lipsync`, `filmkit/serve/engine_adapters/hybrid_router.py#select_shot_engine`, `filmkit/serve/engine_adapters/hybrid_router.py#plan_episode_routes`, `filmkit/serve/engine_adapters/hybrid_router.py#plan_draft_to_hero_upgrade`, `filmkit/serve/engine_adapters/upscale.py#_try_run_h3_latent_upscale`, `filmkit/serve/analytics_feedback.py#compute_episode_production_metrics`, `filmkit/serve/analytics_feedback.py#build_retention_feedback_for_writers_room`, `filmkit/serve/qc_autoheal.py#run_episode_qc_autoheal`, `filmkit/serve/cluster_coord.py#ClusterCoordinator`, `filmkit/serve/cluster_coord.py#ClusterSSEHub`, `filmkit/serve/metrics.py#MetricsRegistry`, `filmkit/serve/storage_backend.py#MediaStorageBackend`, `filmkit/serve/batch_coordinator.py#BatchCoordinator`, `filmkit/serve/store_analytics.py#StudioAnalyticsMixin`, `filmkit/serve/routes_batch_ops.py#register_batch_ops_routes`, `filmkit/production_qc.py#judge_candidate`, `filmkit/production_preflight.py#preflight`, `filmkit/writers_room_audit.py#audit_writers_room_draft`, `filmkit/video_subtitles.py#write_ass`, `filmkit/video_audio.py#concat_audio`, `filmkit/serve/routes_optimization.py#register_optimization_routes`, `filmkit/serve/routes_publish.py#register_publish_routes`, `filmkit/serve/pg_compat.py#open_filmkit_db`, `filmkit/serve/pg_compat.py#translate_sqlite_to_pg`, `filmkit/serve/db_backend.py#tune_sqlite_connection`, `filmkit/serve/db_migrate.py#backup_sqlite_verified`, `filmkit/serve/db_migrate.py#migrate_sqlite_to_postgres`, `filmkit/serve/server.py#FilmServer`
- 测试: `scripts/test_v600_optimal_architecture.py#test_unified_qc_catches_burned_subtitles_and_unplanned_cuts`, `scripts/test_v600_optimal_architecture.py#test_studio_upscale_supports_h3_latent_and_fallback`, `scripts/test_v600_optimal_architecture.py#test_hybrid_router_classification_policies_and_ltx25_dispatch`, `scripts/test_v600_optimal_architecture.py#test_data_driven_spec_roundtrip_and_cli_load`, `scripts/test_v600_optimal_architecture.py#test_overseas_dub_routes_and_srt_download`, `scripts/test_v600_optimal_architecture.py#test_retention_feedback_and_production_metrics_and_presets`, `scripts/test_v600_optimal_architecture.py#test_zero_downtime_readyz_drain_agent_persistence_and_db_migrate`, `scripts/test_v610_final_optimal.py#test_pg_compat_sql_translation_and_row_protocol`, `scripts/test_v610_final_optimal.py#test_production_loads_yaml_spec_and_routes_hybrid_engines`, `scripts/test_v610_final_optimal.py#test_overseas_dub_video_synthesis_with_lipsync_hook_and_api`, `scripts/test_v610_final_optimal.py#test_external_platform_metrics_blend_and_reroll_qc_failed_api`, `scripts/test_v620_distributed_and_frontier.py#test_cluster_coordinator_metrics_and_storage_abstraction`, `scripts/test_v620_distributed_and_frontier.py#test_per_shot_overseas_lipsync_and_cloud_adapter`, `scripts/test_v620_distributed_and_frontier.py#test_unified_routing_draft_to_hero_autoheal_metrics_and_agent_sync`, `scripts/test_v620_distributed_and_frontier.py#test_live_http_autoheal_and_media_storage_hot_paths`
- 要求: `def plan_episode_routes` @ `filmkit/serve/engine_adapters/hybrid_router.py`; `def plan_draft_to_hero_upgrade` @ `filmkit/serve/engine_adapters/hybrid_router.py`; `def _try_run_h3_latent_upscale` @ `filmkit/serve/engine_adapters/upscale.py`; `def build_retention_feedback_for_writers_room` @ `filmkit/serve/analytics_feedback.py`; `burned_sub_failed` @ `filmkit/pipeline/vlm_qc.py`; `"/readyz"` @ `filmkit/serve/server.py`; `"/metrics"` @ `filmkit/serve/server.py`; `def migrate_sqlite_to_postgres` @ `filmkit/serve/db_migrate.py`; `def open_filmkit_db` @ `filmkit/serve/pg_compat.py`; `def synthesize_overseas_dub_video` @ `filmkit/publish/overseas_dub.py`; `def run_cloud_lipsync` @ `filmkit/serve/engine_adapters/lipsync_cloud.py`; `def run_episode_qc_autoheal` @ `filmkit/serve/qc_autoheal.py`; `class ClusterCoordinator` @ `filmkit/serve/cluster_coord.py`; `class MediaStorageBackend` @ `filmkit/serve/storage_backend.py`; `def resolve_production_shot_engine` @ `filmkit/production.py`
- 说明: 1) 三轨统一与两段式前沿制作：`review_candidate` 统一拦截离线内烧 AI 假字幕与未规划中段跳切，Studio 超分打通 MiniMax-H3 3D Latent Upscaler，主力 `production.py` 原生加载 `filmkit.spec/v6` YAML 规格并统一委托 `hybrid_router` 单轨路由（支持 `draft_fast` 低成本草稿到 `quality_first` 旗舰精拍升级及多人 180° 空间轴线护栏）；2) 瑕疵全自动自愈与零人工战报飞轮：`qc_autoheal.py` 实现「受控重试 -> 统一质检复核 -> 仅更优自动上位」，分发代理新增 `/publish/agent/metrics-report` 自动回采外部平台战报并与自有站留存加权反哺编剧室；3) 逐镜精准出海译制与云端兜底：`overseas_dub.py` 仅对有对白区间切片对口型（空镜零损耗），支持本地 InfiniteTalk 与云端 Sync Labs / Kling LipSync 自动回落；4) 真多副本分布式协同、可观测性与灾备：`cluster_coord.py` 提供 PostgreSQL Advisory Lock 单活选主、跨节点 SSE LISTEN/NOTIFY 日志广播与分布式批次锁，`studio_store.py` 与 `compute.py` 消除双副本批量误杀与算力状态割裂，`/metrics` 暴露 Prometheus 指标，`storage_backend.py` 抽象本地热缓存与 S3/R2 镜像存储；5) 核心模块解耦（`store_analytics.py`、`batch_coordinator.py`、`production_routing.py`）与云端 CI 真浏览器 E2E 门禁。

### R-SHORT-DRAMA-FEEDBACK 短剧量产按版本复核剧情、试映和留存，区分创作建议与真实观众表现
- 来源: 用户 2026-12-29 要求优化短剧工作流，持续量产，避免雷同题材并先确认剧情再超分。
- 代码: `filmkit/writers_room_selection.py#select_pitch`, `filmkit/production_preflight.py#ensure_script_reviewed`, `filmkit/cut_review.py#review_final_cut`, `filmkit/serve/screenings.py#render_openings`, `filmkit/serve/screenings.py#creation_context`, `filmkit/serve/audience_signal.py#latest_segments`, `web/src/components/studio/ScreeningPanel.tsx`
- 测试: `scripts/test_creative_selection.py#test_supplied_market_examples_and_history_override_model_vote`, `scripts/test_final_cut_review.py#test_pre_shoot_approval_is_bound_to_reviewed_version`, `scripts/test_screening_trials.py#test_same_master_reorder_and_preview_do_not_create_plays`, `scripts/test_screening_trials.py#test_closed_trial_decision_and_writers_room`, `scripts/test_audience_signal.py#test_no_global_fallback_or_cross_project_records`
- 要求: `def select_pitch` @ `filmkit/writers_room_selection.py`; `def review_final_cut` @ `filmkit/cut_review.py`; `def register_studio_screenings` @ `filmkit/serve/screenings.py`; `def ordered_sequels` @ `filmkit/serve/audience_signal.py`
- 说明: 候选选题与已有剧情、提供的对标样本比对。开拍风险和成片实际时间轴分别审核。试映使用同一母版，预览不计入播放，结束后仅在样本足够、完播差异明确且续看未退步时给出复剪建议。数据仅反馈至对应项目，不能代替人工确认剧情或视作爆款承诺。

### R-NATIVE-H3-PURE-DIRECT 默认采用官方原生 MiniMax-H3 24 步纯净直出，禁止跨模型 LoRA 错配、强改锁机位与合成 TTS 声纹锚点
- 来源: 用户 2027-01-02 实看对比《第14把调音锤》v6.3.0 叠加优化版（f2119cf4fe）与纯净原生 H3 无优化对照版（d08f08cfad）后明确确认「确实比之前好很多」「清理重构 FilmKit」
- 代码: `filmkit/graphs.py#is_h3_lora_compatible`, `filmkit/graphs.py#filter_compatible_h3_loras`, `filmkit/graphs.py#h3_reference_graph`, `filmkit/cinematography.py#resolve_camera_move_key`, `filmkit/cinematography.py#build_native_h3_scene_prompt`, `filmkit/pipeline/audio_sync.py#is_synthetic_tts_voice_anchor`, `filmkit/pipeline/audio_sync.py#extract_native_speaker_voices_from_clip`, `filmkit/production.py#_ensure_bgm`, `filmkit/serve/studio_store.py#DEFAULT_SETTINGS`, `filmkit/serve/engines.py#_animate_via_comfy_h3`, `filmkit/serve/compute_models.py`, `web/src/components/settings/SettingsComputeVideoSection.tsx`
- 测试: `scripts/test_v64_native_h3_clean_refactor.py#test_cross_model_lora_guard_and_pure_native_zero_patches`, `scripts/test_v64_native_h3_clean_refactor.py#test_default_settings_and_native_bundle_clean`, `scripts/test_v64_native_h3_clean_refactor.py#test_camera_lock_respected_and_native_scene_prompt_clean`, `scripts/test_v64_native_h3_clean_refactor.py#test_synthetic_tts_anchor_blocked_and_native_voice_extraction`, `scripts/test_v64_native_h3_clean_refactor.py#test_musicgen_small_disabled_by_default_and_studio_compile_pure`
- 要求: `def is_h3_lora_compatible` @ `filmkit/graphs.py`; `def filter_compatible_h3_loras` @ `filmkit/graphs.py`; `def build_native_h3_scene_prompt` @ `filmkit/cinematography.py`; `def is_synthetic_tts_voice_anchor` @ `filmkit/pipeline/audio_sync.py`; `def extract_native_speaker_voices_from_clip` @ `filmkit/pipeline/audio_sync.py`; `"h3_pure_native": True` @ `filmkit/serve/studio_store.py`; `"h3_steps": 24` @ `filmkit/serve/studio_store.py`; `musicgen_small_disabled_by_default` @ `filmkit/serve/compute_scripts.py`
- 说明: 1) CLI、Studio 与制片脚本全线默认 `h3_pure_native=True` + 官方 24 步 BF16（0 LoRA、0 Sol/SafeSage 注意力补丁、0 LiteCa/Spectrum/TeaCache、0 蒸馏 Sol-VAE），仅用户显式关闭纯净原生开关后才可按需启用各项实验加速项；2) 图构建层 `filter_compatible_h3_loras` 硬拦截跨主干不兼容 LoRA（如 FL2V Turbo 8步严禁挂到 Ref2VA 主干触发 34 处层形状报错）；3) `resolve_camera_move_key`、`build_multishot_scene_prompt` 与 `build_h3_multimodal_prompt` 严格尊重导演显式静态锁机位，默认不再静默删改机位词或强塞抖镜推近，并提供纯净官方整场多镜头构词器 `build_native_h3_scene_prompt`；4) 默认拦截 edge-tts/CosyVoice/IndexTTS 等合成 TTS 音频作为 H3 声纹锚点（防播音腔），改为前场自然发声后由 `extract_native_speaker_voices_from_clip`（支持本机离线 Whisper CLI）切取真人感原生声纹复用；5) 默认禁用低质 `facebook/musicgen-small` 29 秒循环回落配乐，保留 H3 原生现场声场与真实拟音。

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
- 说明: 上传、新拍与超分会自动选中新候选。已审核源片的超分片继承来源标识，用户仍可手选原片。

### S-UPSCALE-SWITCH 是否超分
- 事实源: `make_film.py#DEFAULTS`（默认关闭，确认后 --upscale 开启），`filmkit/serve/studio_store.py#DEFAULT_SETTINGS`（upscale_enabled 控制合成），`filmkit/serve/studio_store.py#confirm_episode_story`（剧情与选用画面）
- 副本: `filmkit/serve/studio_store.py#compile_episode_config`（写入 YAML 的 upscale 和确认摘要），`filmkit/serve/studio_api.py#batch_upscale_episode`（独立批量超分），`web/src/components/SettingsView.tsx`（合成设置）
- 同步: `filmkit/serve/studio_store.py#StudioStore.update_settings`
- 测试: `scripts/test_v3_pipeline_polish.py#test_studio_store_compile_modes`, `scripts/test_v5_full_optimization.py#test_story_before_upscale_gate`
- 说明: 单镜和批量新拍不自动超分。合成开启超分时，Worker 会再检查排队期间的剧情确认时间和选用候选。

### S-STORY-CONFIRMED 剧情已确认标记
- 事实源: `filmkit/serve/studio_store.py#confirm_episode_story`（episodes.story_confirmed / story_confirmed_at）
- 副本: `filmkit/serve/studio_store.py#compile_episode_config`（写入 YAML 的 story_confirmed，并决定 upscale）, `web/src/components/StoryboardStudio.tsx`（顶栏「确认剧情 / 已确认剧情」按钮与「一键 1080P 超分」可用状态）
- 同步: `filmkit/serve/studio_api.py#confirm_episode_story`（POST confirm-story，可撤销）, `filmkit/serve/studio_api.py#patch_episode`（PATCH 也能改）, `filmkit/serve/studio_store.py#replace_episode_shots`（AI 拆镜覆盖分镜时自动清零）
- 测试: `scripts/test_v5_full_optimization.py#test_story_before_upscale_gate`
- 说明: 手动增删改分镜、调整镜头顺序清零剧情确认。仅切换候选或试听保留剧情确认。新增、重拍、手选不同来源的画面需复核，原片与已核验的同源超分片共用审核结果。批量及单镜新拍画面先以原分辨率交付。测试见 scripts/test_v331_render_integrity.py。

### S-RENDER-TASK 渲染任务状态
- 事实源: `filmkit/serve/store.py#TaskStore`（.filmkit_serve/queue.db 的 tasks 表）
- 副本: `filmkit/serve/scheduler.py#Scheduler`（内存中的运行槽位）, `filmkit/serve/studio_api.py#render_episode`（episodes.last_task_id）, `web/src/components/TaskQueuePanel.tsx`
- 同步: `filmkit/serve/store.py#TaskStore.recover`（只回收失效租约及超过交接期的旧版任务，同目录互斥）, `filmkit/serve/server.py#SSEHub`（实时日志推送）, `filmkit/serve/worker.py#Worker`（续约，按领取实例与批次写回状态和成片路径）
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
- 事实源: `filmkit/serve/studio_store.py#save_batch_job`（Studio SQLite `batch_jobs` 表）与 `filmkit/serve/routes_batch_ops.py#register_batch_ops_routes`（进程内存热缓存 `batch_jobs` 与 `project_batch_jobs` 字典）
- 副本: `filmkit/serve/routes_batch_ops.py#get_batch_status`（前端轮询读取）, `filmkit/serve/routes_batch_ops.py#_running_resume_entries`（运行中批量的函数名与请求参数，落盘到 FILMKIT_ROOT 下 .filmkit_serve/batch_resume.json）
- 同步: `filmkit/serve/studio_store.py#_recover_interrupted_batch_jobs_locked`（启动时自动把残留 running 回收为 interrupted 并保留计数与错误）, `filmkit/serve/routes_batch_ops.py#_resume_sync_loop`（每 5 秒把运行中的批量写进 batch_resume.json）, `filmkit/serve/routes_batch_ops.py#_resume_after_restart`（重启后等云算力状态接回再续跑）
- 测试: `scripts/test_v9_restart_resilience.py#test_batch_marked_interrupted_when_compute_offline`, `scripts/test_v9_restart_resilience.py#test_batch_auto_resumes_when_compute_ready`, `scripts/test_v12_studio_full_features.py#test_persistent_batch_jobs_survive_restart`
- 说明: 进度计数与错误日志实时写入 SQLite `batch_jobs` 表，重启不丢失；云算力就绪时自动以 `force=False` 续跑（已完成分镜跳过），未就绪时标 `interrupted` 并提示用户启动算力后继续。已产出的候选已写进 shots 表，不会丢。

### S-SCRIPT-REVIEW 前期剧情审定状态与修订历史
- 事实源: `filmkit/serve/studio_store.py#set_script_review_decision`（`episodes.script_review_status` / `script_review_hash`）及 `script_reviews` / `script_annotations` / `script_revisions` 表
- 副本: `filmkit/serve/routes_script_review.py#register_script_review_routes`（汇总返回审定状态、最新评分报告、批注、修订快照与 Animatic 元数据）, `web/src/components/studio/ScriptReviewPanel.tsx`（分镜台前期审定工作台）
- 同步: `filmkit/serve/studio_store.py#update_episode`, `filmkit/serve/studio_store.py#replace_episode_shots`, `filmkit/serve/studio_store.py#update_shot`（仅修改剧情文本或分镜脚本字段时自动撤销已通过审定；新增图/视频候选不触发撤销）
- 测试: `scripts/test_v370_script_review.py#test_studio_script_review_lifecycle_gate_and_animatic_e2e`
- 说明: 与 `S-STORY-CONFIRMED`（拍完 768P 画面后的超分前确认）正交：前者管“开拍前本子过不过关”，后者管“拍出来的画面过不过关、能不能超分”。

<!-- memento:business-check:start (自动生成，勿手改) -->
## 自动核对 (Auto Check)

> 生成器随每次提交核对：代码位置还在不在、测试还在不在、禁止 / 要求的写法满不满足。✅ 通过 · ⚠️ 缺代码位置、测试或来源 · ❌ 位置失效或违反规则（CI 会拦下）。

- 汇总：规则 18（✅ 18 · ⚠️ 0 · ❌ 0）· 流程 3 · 术语 12 · 状态 9

| 编号 | 名称 | 代码位置 | 测试 | 检查 | 结论 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `T-STORY` | 剧情、剧本与分镜 | 4/4 | 1/1 | — | ✅ |
| `T-SHOT-CANDIDATE` | 分镜、候选素材与当前选用 | 3/3 | 2/2 | — | ✅ |
| `T-SHOT-ARTIFACTS` | 生成片、口型片与超分片（gen / lips / up） | 4/4 | — | — | ✅ |
| `T-UPSCALE` | 超分（SeedVR2） | 5/5 | 3/3 | — | ✅ |
| `T-PREVIEW-ROUGH-FINAL` | 预览档、粗剪与正片 | 3/3 | 1/1 | — | ✅ |
| `T-ENGINE` | 出片引擎与图生视频引擎 | 6/6 | 3/3 | — | ✅ |
| `T-NATIVE-AUDIO` | 原生音画与外置配音 | 2/2 | 3/3 | — | ✅ |
| `T-TASK-VS-BATCH` | 渲染任务与批量作业 | 8/8 | 2/2 | — | ✅ |
| `T-COMPUTE` | 云算力会话与 ComfyUI 地址 | 2/2 | 1/1 | — | ✅ |
| `T-FIRST-FRAME` | 首帧、参考图、场景空景与尾帧衔接 | 9/9 | 4/4 | — | ✅ |
| `T-FILMKIT-ROOT` | 数据落盘根目录 | 3/3 | — | — | ✅ |
| `T-PUBLISH-CENTER` | 多平台分发中心与本机代理 | 4/4 | 1/1 | — | ✅ |
| `F-CLI-RENDER` | 命令行一键出片 | 10/10 | 1/1 | — | ✅ |
| `F-STUDIO-EPISODE` | Studio 剧集从剧情到成片 | 13/13 | 2/2 | — | ✅ |
| `F-STORY-THEN-UPSCALE` | 先定剧情、确认后再超分（系统硬门槛闭环） | 7/7 | 1/1 | 4/4 | ✅ |
| `R-STORY-BEFORE-UPSCALE` | 先完成剧情，确认无误后再超分 | 10/10 | 1/1 | 5/5 | ✅ |
| `R-STORY-DRIVEN-LIGHTING` | 画面光影按具体剧情与题材决定，不全局写死明亮画风 | 2/2 | — | 3/3 | ✅ |
| `R-NATURAL-DEAI-REALISM` | 制作视频时画面与音画表演保持真实实拍质感，尽量让观众看不出是 AI 生成的（按题材适配清透白皙或胶片写实，不再全局硬锁粗糙哑光） | 10/10 | 4/4 | 8/8 | ✅ |
| `R-SHOT-CONTINUITY-QC` | 每镜生成后自动做人物与画面连续性质检，不达标趁热卡重抽，不让 AI 穿帮镜头进成片 | 8/8 | 6/6 | 5/5 | ✅ |
| `R-WEIXIN-VIRAL-SKIT-CN` | 视频号转型 1-2 分钟高完播爆梗短视频，人物建模与场景贴合中国本土审美（不强锁单眼皮黄皮），并去短剧视觉/容器指纹 | 9/9 | 3/3 | 8/8 | ✅ |
| `R-AI-LABEL-ON-PUBLISH` | 视频号发布自动勾选「内容由AI生成」，不勾「声明原创」 | 2/2 | 1/1 | 1/1 | ✅ |
| `R-FINAL-SELF-CHECK` | 成片必须过自检，黑屏、音轨截断的废片不交付 | 3/3 | 3/3 | 3/3 | ✅ |
| `R-STUDIO-MOBILE-ADAPT` | 演播台网页手机端完整适配，窄屏不横向溢出 | 7/7 | — | 2/2 | ✅ |
| `R-NATIVE-AUDIO-SUBTITLE-SYNC` | 原生有声视频必须标准普通话发声且字幕与真实语音起止毫秒对齐 | 6/6 | 3/3 | 3/3 | ✅ |
| `R-SCRIPT-REVIEW-PRE-SHOOT` | 开拍前支持 0-GPU 剧本与分镜五维审定、逐镜批注、一键修订及可选开拍硬门禁 | 11/11 | 2/2 | 4/4 | ✅ |
| `R-SINGLE-DIALOGUE-SUBTITLE` | 成片只保留一种对白字幕，默认不压制剧情解说贴片与大结局/完结字幕 | 4/4 | 1/1 | 3/3 | ✅ |
| `R-SCENE-MODE-NO-STIFF` | 制片默认用整场戏拍法，杜绝表情动作运镜呆板与拼凑感 | 36/36 | 11/11 | 23/23 | ✅ |
| `R-WRITERS-ROOM-MULTI-STAGE` | 编剧采用 4 阶段多智能体编剧室与机械语态卡/跨集伏笔账本，禁止单次 Prompt 一锅炖与假循环打磨 | 18/18 | 7/7 | 19/19 | ✅ |
| `R-WATCHABLE-NARRATIVE-NO-ROULETTE` | 叙事观赏性优先：台词信息完整不拆谜语，打破一人一句轮流报幕，严防跨剧 LoRA 串脸与违和道具 | 8/8 | 4/4 | 5/5 | ✅ |
| `R-VIRAL-SCRIPT-REVIEW` | 剧本审定必须评估钩子、情绪曲线、反转、爽点、毒点与题材合规，向爆款 AI 短剧口径靠拢 | 14/14 | 12/12 | 6/6 | ✅ |
| `R-UNIFIED-V6-OPTIMAL-CORE` | 三轨内核统一、镜头级混合路由、海外译制与多副本分布式高可用闭环 | 34/34 | 15/15 | 15/15 | ✅ |
| `R-SHORT-DRAMA-FEEDBACK` | 短剧量产按版本复核剧情、试映和留存，区分创作建议与真实观众表现 | 7/7 | 5/5 | 4/4 | ✅ |
| `R-NATIVE-H3-PURE-DIRECT` | 默认采用官方原生 MiniMax-H3 24 步纯净直出，禁止跨模型 LoRA 错配、强改锁机位与合成 TTS 声纹锚点 | 12/12 | 5/5 | 8/8 | ✅ |
| `S-STORY-SHOTS` | 剧情文本与分镜 | 5/5 | — | — | ✅ |
| `S-SHOT-ACTIVE` | 分镜当前选用素材 | 5/5 | 1/1 | — | ✅ |
| `S-UPSCALE-SWITCH` | 是否超分 | 7/7 | 2/2 | — | ✅ |
| `S-STORY-CONFIRMED` | 剧情已确认标记 | 6/6 | 1/1 | — | ✅ |
| `S-RENDER-TASK` | 渲染任务状态 | 7/7 | 1/1 | — | ✅ |
| `S-FINAL-FILM` | 成片文件 | 3/3 | — | — | ✅ |
| `S-COMPUTE-HOST` | 云算力会话与 ComfyUI 地址 | 5/5 | 2/2 | — | ✅ |
| `S-BATCH-JOB` | 批量作业进度 | 7/7 | 3/3 | — | ✅ |
| `S-SCRIPT-REVIEW` | 前期剧情审定状态与修订历史 | 6/6 | 1/1 | — | ✅ |

### 需要处理

- 没有。
<!-- memento:business-check:end -->
