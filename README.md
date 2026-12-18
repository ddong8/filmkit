# filmkit

**配置驱动的一键 AI 短片流水线** —— 用 [MiniMax-H3](https://www.modelscope.cn/models/MiniMax/MiniMax-H3)(全模态视频生成模型)+ [SeedVR2](https://github.com/ByteDance-Seed/SeedVR) 时序超分,把「一份 YAML 分镜」直接跑成带**原生音效 + 背景乐 + 中文字幕**的 1080p 成片。

一条命令:

```bash
python make_film.py configs/chibi_redcliff.yaml
```

**编排器是个纯 HTTP 客户端**:生成和超分全都在 ComfyUI 里跑,脚本只跟它的 API 说话,不碰它的文件系统、不 shell 到任何本地路径。所以 **Windows / Linux / macOS 都能跑**,ComfyUI 在本机还是局域网另一台机器也一样(`--host http://192.168.1.50:8188`)。

## 它做什么

```
一份 YAML(风格前缀 + N 个分镜:英文prompt/中文字幕/seed/时长)
        │
        ▼  逐镜,全程走 ComfyUI /prompt
  ┌──────────────────────────────────────────────┐
  │  ComfyUI                                      │
  │   ① H3 文→视频(带原生立体声) → 768p 原始镜   │
  │   ② 上传回 input,SeedVR2 时序超分 → 1080p     │
  └──────────────────────────────────────────────┘
        │  产物用 /view 下载到本地
        ▼
  拼接(concat)+ 原生音效与 BGM 混音(淡出)+ 烧中文字幕 + faststart
        │
        ▼
  films/<title>/<title>_final.mp4   ← 浏览器可直接播
```

- **自动对接 ComfyUI**:自己找服务(`127.0.0.1:8188/8189/8000` 或 `$COMFY_HOST`),自己问它装了哪些权重再把配置里的友好名对上;指定的没装就退到同族的另一个并打印提示。
- **参考图锁角色**(H3):`reference_images` 给角色定妆图,每镜 prompt 里 `<Picture N>` 引用,同一角色跨镜头不「变脸」(见 [docs/storyboard-guide.md](docs/storyboard-guide.md))。
- **首尾帧衔接**(H3):`link_frames: true` 自动把上一镜尾帧喂给下一镜当 first_frame,同场景镜头之间画面不「跳」。
- **对白配音**:分镜加 `dialogue` 即合成角色台词,按 **人声>原生音效>BGM** 三层混音,零 API key。两个后端可选:默认 **edge-tts**(在线音色,零安装);`tts: cosyvoice` 切 **CosyVoice2 零样本克隆**(喂 3s~1min 参考音频复刻任意角色音色,还能用自然语言下情绪指令,效果最好,需独立 CosyVoice 环境,见下节)。
- **口型同步**:`lip_sync: true` 让有对白的镜头跑 InfiniteTalk V2V 口型,嘴部随台词动且**保留原运镜**,真人/拟人动物脸通吃(见下节)。
- 断点续跑会校验每个阶段的输入与产物摘要。旧版没有摘要的片段和已失效的片段会移入工作目录下的 `.versions/` 留档。首次升级请预留磁盘空间，指定重拍范围可用 `--shots`。
- **每镜可变时长**:做「长镜铺陈 + 短镜爆发」的节奏感。
- **成片直接可播**:全程 h264 + `+faststart`(踩过 mp4v/moov 的坑,已内置修复)。

## 成片示例

| 片子 | 配置 | 说明 |
|---|---|---|
| 火烧赤壁·猫 | [`configs/chibi_redcliff.yaml`](configs/chibi_redcliff.yaml) | 8 镜,三国角色全换猫,41s 1080p |
| 草船借箭·熊猫 | [`configs/caochuan_panda.yaml`](configs/caochuan_panda.yaml) | 8 镜节奏版(158/124/90 错落),44s 1080p |
| 骂王朗(漫剧验证) | [`configs/malang.yaml`](configs/malang.yaml) | 3 镜,参考图锁脸 + 双角色对白配音 + 对白自动字幕,三件套合流 |

## 前置

| 要的东西 | 说明 |
|---|---|
| **ComfyUI ≥ 0.33** | H3 节点 ≥0.30、SeedVR2 节点 ≥0.33,都是**内置**的,不需要任何自定义节点 |
| **GPU** | **24G 就能跑正片规格**(1344×768 / 124 帧实测通过,见下方「显存实测」),只是慢;48G 更从容 |
| **模型权重** | 约 42G(H3)+ 9G(SeedVR2),用 `scripts/download_models.py` 下,不入库 |
| **本机** | python ≥3.9 + `pyyaml`,以及 `ffmpeg`(带 libx264 / libass) |

> 中文字幕的字体自动按平台选(Windows 微软雅黑 / macOS 苹方 / Linux Noto Sans CJK),要换就写 `subtitle_style`。
> H3 许可证排除美/欧/英/韩本地部署,国内 OK。

## 快速开始

```bash
# 0) 起 ComfyUI(桌面版直接开;Linux 见 scripts/run_comfyui.sh)

# 1) 下模型 —— 目标目录会自动问 ComfyUI 要
python scripts/download_models.py --models h3,seedvr2
#    显存紧张: --dit 3b_int8 ;走 HF: --source hf ;别的机器: --dest /path/to/ComfyUI/models
#    口型: python scripts/download_infinitetalk_ms.py

# 2) 环境自检:ffmpeg / ComfyUI 版本 / 插件 / 全部权重清单(models.yaml)一次查清
python make_film.py setup
#    换机器/装完模型先跑这个;缺什么会直接告诉你去哪下

# 3) 预检:连通性 / 节点 / 权重 / ffmpeg 一次查清,不出片
python make_film.py configs/chibi_redcliff.yaml --check

# 4) 出片
python make_film.py configs/chibi_redcliff.yaml
# → films/chibi_redcliff/chibi_redcliff_final.mp4
```

换片:复制一份 `configs/*.yaml`,改 `title` / `style` / `shots`(写法见 [docs/storyboard-guide.md](docs/storyboard-guide.md))。

### 常用参数

```bash
python make_film.py <config> --check              # 只预检
python make_film.py <config> --host http://ip:8188  # ComfyUI 在别的机器上
python make_film.py <config> --shots 1,3-5        # 只跑这几镜(补跑失败镜)
python make_film.py <config> --no-upscale         # 跳过超分,先看生成效果
python make_film.py <config> --confirm-story      # 审看完整剧情版无误后单独确认
python make_film.py <config> --upscale            # 复用确认过的原片进行超分
python make_film.py <config> --force              # 已有产物也重跑
python make_film.py <config> --workdir D:/films/x # 换产物目录(默认 films/<title>)
```

### 画幅 / 发平台

默认是 16:9 左右的横屏(1344×768)。发抖音、快手、视频号、小红书要竖屏:

```bash
python make_film.py <config> --aspect vertical    # 9:16 -> 成片 1080×1920
python make_film.py <config> --aspect square      # 1:1
python make_film.py <config> --aspect landscape   # 默认,16:9 一类
```

| 画幅 | 生成分辨率 | 成片(超分到短边 1080) | 用在哪 |
|---|---|---|---|
| vertical | 576×1024 | **1080×1920** | 抖音 / 快手 / 视频号 / 小红书 |
| square | 768×768 | 1080×1080 | 朋友圈、部分信息流 |
| landscape | 1344×768 | 1890×1080 | B 站横屏、YouTube |

几个不显然的点:

- **生成分辨率不是随便填的**:LTX 要求宽高都能被 64 整除(VAE 空间压缩 32,而第一段
  在目标分辨率的一半上跑)。`576×1024` 是**精确 9:16 且合规**的最小档,只 0.59 MP,
  比横屏正片还小一半 —— 竖屏反而更省显存更快。
- **超分按短边缩放**,所以竖屏时 `upscale_res: 1080` 得到的是**宽** 1080,高自然是
  1920,不需要额外配置。
- **字幕位置会跟着调**:竖屏平台底部有一大片 UI(进度条、作者名、话题),字幕压上去
  会被挡,所以 `MarginV` 从 45 抬到 220、字号从 24 放大到 40。你自己写了
  `subtitle_style` 的话预设不会覆盖它。
- **分镜提示词要重写**:画幅变了但 prompt 里的运镜和构图没变 —— "aerial wide shot"
  在 9:16 里会把主体挤成一条。竖屏适合近景、中景、纵向构图(人物站姿、高耸建筑)。
  这一步预设帮不了你,得改 prompt。

### 对白配音与口型

**对白配音**有两个后端,分镜写 `dialogue` 即可触发,混音固定按 **人声 > 原生音效 > BGM** 三层:

```yaml
# 后端 A:edge-tts(默认,零安装,在线音色)
tts: edge-tts            # 或不写,默认就是它
voices:
  王朗: zh-CN-YunyangNeural
  诸葛亮: zh-CN-YunjianNeural

# 后端 B:CosyVoice2 零样本克隆(效果最好)
tts: cosyvoice
cosyvoice_dir: D:/dev/1229/CosyVoice   # 独立 venv + 模型所在目录
voices:                                 # 值是参考音频路径(3s~1min 干净人声,相对配置文件目录)
  王朗: ../voices/ref_wanglang.wav
  诸葛亮: ../voices/ref_zhugeliang.wav
```

CosyVoice2 后端额外支持**情绪指令**:对白写成对象格式,`instruct` 用自然语言描述语气(走 `inference_instruct2`):

```yaml
dialogue:
  - speaker: 王朗
    line: 孔明!当年我救你性命,你今日,竟要杀我?
    instruct: 用苍老激动、声带颤抖、近乎哀求的语气读
```

> CosyVoice 是独立 venv(依赖和 ComfyUI/filmkit 隔离,torch 版本不同),filmkit 用 subprocess 调它。
> 依赖坑很多(版本 pin、Windows Defender 拖慢 pip 卸载等),全套见 `D:/dev/1229/CosyVoice/requirements-win.txt`
> 和 `docs/gotchas.md` 的 CosyVoice 专章。**参考音频要单声道干净人声**,克隆像不像全看这段音频。
> **`instruct` 只需写自然语言**:CLI 会自动补上 CosyVoice2 要求的 `<|endofprompt|>` 结尾分隔符(缺了它情绪指令会被当成台词念出来,详见 gotchas)。

**口型同步**:`lip_sync: true` 时,每个有 `dialogue` 的镜头会跑 InfiniteTalk V2V(Wan2.1-14B fp8 + lightx2v 4 步蒸馏),
在原镜头画面上**只重画嘴**让嘴部跟台词动,运镜/构图/色调保留,真人脸和拟人动物脸都通吃。

```yaml
lip_sync: true        # 开启口型(需 ComfyUI 装好 InfiniteTalk 权重,跑 scripts/download_infinitetalk_ms.py)
```

口型要点:
- **时长由对白音频驱动**——90 帧(3.75s)镜头配 5.6s 对白会输出 140 帧(5.83s),拼接/对白轨/字幕时间轴全按实测时长算,不再用固定 `length/fps`。
- **对白音频先行合成**:口型阶段先拿该镜的对白音频去驱动嘴型,所以 TTS 在镜头生成前跑。
- 输出会自动把原镜头的**环境音接回**(口型过程只重画嘴,音轨是干净的)。
- 口型一镜约 7 分钟(4090 D);已有完好口型片重跑时自动复用,改了对白要先删旧片。
- 口型出片偶发"缺 moov"残片,脚本内置完整解码校验 + 扰动 seed 自动重跑,不用手动管。

`malang_lips.yaml` 是口型 + CosyVoice 配音的完整范例(骂王朗 3 镜)。

### 出片队列(多任务 / 多实例并发)

命令行一次只能烧一片。要**排队出多片**、或**多台机器同时出**,起一个队列服务 + Web 面板:

```bash
python make_film.py serve --port 8765 --workers 2 --max-attempts 3
# 浏览器开 http://127.0.0.1:8765
```

- **任务 = 一份 config**:面板里贴 yaml(或从 `configs/` 直接选),提交入队。状态机 `queued→running→succeeded/failed/canceled`,存 SQLite(`.filmkit_serve/queue.db`),**重启不丢**——没跑完的自动回收重跑(已存盘的镜头会跳过,不白烧)。
- **失败自动重试**:ComfyUI 瞬态崩(0xC0000005 拼接 / 缺 moov / 服务抖动)重跑即愈,队列会**自动重派**兜底,不用手动点重跑。`--max-attempts N`(默认 3)封顶一个任务最多跑几次,真失败才落 `failed`。幂等靠 make_film 的"产物已存盘就跳过",重试不会白烧已完成的镜头。
- **多实例并发**:核心硬规则是**同一 ComfyUI 实例(同卡)最多 1 个任务并行**(否则会互踩显存 OOM),不同实例(`--host` 不同)可并行。`--workers N` 封顶同时跑的任务数。**双实例即可 2 路并行,天然多 GPU**。
- **显存感知调度**(默认开):派发前探目标实例的**实时空闲显存**,`任务峰值(复用 budget 系数)+ 余量 > 空闲`就暂缓、下一轮再试——比"同实例 1 个"更聪明,实例被别的东西占了显存时不硬派;实例宕机(探不到显存)也自动暂缓不空烧。`--no-vram-check` 关掉,`--vram-margin N` 调余量(默认 2G)。
- **实时日志 / 成片预览**:点任务看 SSE 实时日志、在线播成片 mp4、取消 / 重跑 / 删记录。
- **不改出片逻辑**:队列把整条 `make_film.py` 当子进程跑,命令行能跑的全能跑,断点续跑 / 超分 / 口型 / 配音 / 出片自检全部继承。

面板是纯标准库(`http.server` + SSE),不引任何 web 框架。

### 显存实测(RTX 4090 D 24G,Windows)

| 阶段 | 规格 | 结果 | 单镜耗时 | 显存 |
|---|---|---|---|---|
| 生成 | 832×480 / 39 帧 / 20 步 | ✅ | 73s(含权重首次加载) | — |
| 生成 | **1344×768 / 124 帧 / 30 步** | ✅ | **约 11 分钟** | 稳定 ~19.7G,余 ~4.3G |
| 超分 | 1344×768 → **1890×1080**(124 帧,7B int8) | ✅ | **约 4.3 分钟** | 峰值 ~20.3G,余 ~3.8G |

照这个速度,**8 镜正片约 2 小时**(生成 ~90 分钟 + 超分 ~35 分钟)。

结论:**24G 卡跑正片规格没问题**,不用降分辨率。原因是量化权重常驻只占 19.5GiB(`pruned_int8` 扩散 + `nvfp4` 编码器,两者由 ComfyUI 先后加载、不同时在显存里),留给激活值的 4G 对 124 帧够用。超分阶段 `SeedVR2TemporalChunk` 的 `auto` 会自己按空闲显存估块大小,实测估得准,没爆过。

前提和调法:

1. **跑之前显存要干净**。ComfyUI 会缓着上次跑图的模型(`cudaMallocAsync` 后端下 `/system_stats` 会低报,看着像别的进程占的),先 `/free` 放掉再跑。
2. `encoder: nvfp4`(比 int8 省 16G);扩散用 `pruned_int8`,别用非剪枝 `int8`(34G,这张卡装不下)。
3. 内存(不是显存)紧张时 ComfyUI 每镜都要从盘重读几十 G 权重 —— 关掉占内存的程序能明显提速。
4. 超分显存紧张就换 `upscale_model: 3b_int8`,或把 `frames_per_chunk` 写小(21 / 13 / 9)。
5. 生成和超分之间脚本会自动调 `/free` 卸模型(`free_vram_between_stages: true`),单卡机别关。
6. 换新机器先 `--check`,再 `--shots 1` 试一镜。

## 仓库结构

```
filmkit/
├── make_film.py                 # 主编排器:CLI + 逐镜调度 + 出片 + serve 入口
├── filmkit/
│   ├── comfy.py                 #   ComfyUI HTTP 客户端(发现/提交/等待/上传/下载/free)
│   ├── graphs.py                #   API 图构造 + 权重名自动解析
│   ├── video.py                 #   ffmpeg:拼接 / 混音 / 烧字幕(跨平台路径处理)
│   ├── models.yaml              #   模型清单(setup 自检按它逐项核权重)
│   ├── setup.py                 #   环境/权重/插件自检
│   ├── pipeline/                #   出片各阶段(从 make_film.py 拆出)
│   │   ├── preflight.py shots.py lips.py dialogue.py assemble.py
│   │   ├── verify.py            #     成片质量自检(音轨截断/结尾人声)
│   │   └── budget.py            #     出片前显存/时长预估
│   └── serve/                   #   出片队列(多任务/多实例并发/Web 面板)
│       ├── store.py             #     SQLite 任务库(状态机/重启回收)
│       ├── worker.py            #     子进程执行器(日志/取消)
│       ├── scheduler.py         #     并发调度(同实例互斥 + 全局上限)
│       ├── server.py            #     Web 面板(http.server + SSE)
│       └── ui.html              #     面板前端(原生 JS)
├── configs/                     # 分镜配置(改这里换片)
│   ├── chibi_redcliff.yaml      #   模板 + 示例:火烧赤壁·猫
│   └── caochuan_panda.yaml      #   示例:草船借箭·熊猫(节奏版)
├── scripts/
│   ├── download_models.py       #   ⭐跨平台下模型(断点续传,自动找 ComfyUI 模型目录)
│   ├── download_*.sh            #   节点 144 上的老入口,现在都转调上面那个
│   ├── install_env.sh           #   (Linux)conda env + torch + ComfyUI 依赖
│   ├── build_sage.sh            #   (Linux)SageAttention 编译提速
│   └── run_comfyui.sh           #   (Linux)启动 ComfyUI 服务
├── comfyui/
│   └── extra_model_paths.yaml   # (可选)ComfyUI 模型路径映射
└── docs/
    ├── storyboard-guide.md      # 怎么写分镜配置
    └── gotchas.md               # 所有踩过的坑(必读)
```

## 部署到生产节点(144)

144 是忙碌的化学生产节点,ComfyUI 用 `systemd-run` 包一层:钉稳定 GPU1 + 加内存护栏,别裸跑。

```bash
systemd-run --unit=comfyui-h3 \
  --description="ComfyUI MiniMax-H3 (GPU1 pinned, mem-capped)" \
  --setenv=CUDA_DEVICE_ORDER=PCI_BUS_ID \
  --setenv=CUDA_VISIBLE_DEVICES=1 \
  --setenv=HF_ENDPOINT=https://hf-mirror.com \
  --property=MemoryMax=48G \
  /data2/comfyui/run_comfyui.sh

# 停:systemctl stop comfyui-h3   (transient 单元停掉即消失,重启就重新 systemd-run)
```

出片可以在任意机器上跑,指到它就行:`python make_film.py configs/x.yaml --host http://144:8188`。

## 致谢 / 许可

- 视频生成:MiniMax-H3(Hailuo 3.0)。超分:ByteDance SeedVR2。提速:SageAttention。
- 背景乐:*Imperial China Cinematic* — Shane Ivers([silvermansound.com](https://www.silvermansound.com),CC BY 4.0,使用需署名)。
- 各模型/素材遵循各自许可证;本仓库仅含编排代码与配置,不含权重。
