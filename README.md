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
- **断点续跑**:产物已存则跳过,单镜失败不影响其它,重跑即补。
- **每镜可变时长**:做「长镜铺陈 + 短镜爆发」的节奏感。
- **成片直接可播**:全程 h264 + `+faststart`(踩过 mp4v/moov 的坑,已内置修复)。

## 成片示例

| 片子 | 配置 | 说明 |
|---|---|---|
| 火烧赤壁·猫 | [`configs/chibi_redcliff.yaml`](configs/chibi_redcliff.yaml) | 8 镜,三国角色全换猫,41s 1080p |
| 草船借箭·熊猫 | [`configs/caochuan_panda.yaml`](configs/caochuan_panda.yaml) | 8 镜节奏版(158/124/90 错落),44s 1080p |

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

# 2) 预检:连通性 / 节点 / 权重 / ffmpeg 一次查清,不出片
python make_film.py configs/chibi_redcliff.yaml --check

# 3) 出片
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
python make_film.py <config> --force              # 已有产物也重跑
python make_film.py <config> --workdir D:/films/x # 换产物目录(默认 films/<title>)
```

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
├── make_film.py                 # 主编排器:CLI + 逐镜调度 + 出片
├── filmkit/
│   ├── comfy.py                 #   ComfyUI HTTP 客户端(发现/提交/等待/上传/下载/free)
│   ├── graphs.py                #   API 图构造 + 权重名自动解析
│   └── video.py                 #   ffmpeg:拼接 / 混音 / 烧字幕(跨平台路径处理)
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
