# h3-filmkit

**配置驱动的一键 AI 短片流水线** —— 用 [MiniMax-H3](https://www.modelscope.cn/models/MiniMax/MiniMax-H3)(全模态视频生成模型)+ [SeedVR2](https://github.com/ByteDance-Seed/SeedVR) 时序超分,把「一份 YAML 分镜」直接跑成带**原生音效 + 背景乐 + 中文字幕**的 1080p 成片。

一条命令:

```bash
python make_film.py configs/chibi_redcliff.yaml
```

## 它做什么

```
一份 YAML(风格前缀 + N 个分镜:英文prompt/中文字幕/seed/时长)
        │
        ▼  逐镜
  ┌─────────────┐   H3 文/图→视频(带立体声)   ┌──────────────┐
  │  ComfyUI     │ ─────────────────────────▶ │ 768p 原始镜   │
  │  /prompt     │        (GPU1)               └──────┬───────┘
  └─────────────┘                                     │
        SeedVR2 时序超分 (GPU0, 独立进程) ◀────────────┘
        │  → 1080p，转 h264
        ▼
  拼接(concat)+ 背景乐(淡出)+ 烧中文字幕 + faststart
        │
        ▼
  films/<title>/<title>_final.mp4   ← 浏览器可直接播
```

- **断点续跑**:产物已存则跳过,单镜失败不影响其它,重跑即补。
- **每镜可变时长**:做「长镜铺陈 + 短镜爆发」的节奏感。
- **成片直接可播**:全程 h264 + `+faststart`(踩过 mp4v/moov 的坑,已内置修复)。

## 成片示例

| 片子 | 配置 | 说明 |
|---|---|---|
| 火烧赤壁·猫 | [`configs/chibi_redcliff.yaml`](configs/chibi_redcliff.yaml) | 8 镜,三国角色全换猫,41s 1080p |
| 草船借箭·熊猫 | [`configs/caochuan_panda.yaml`](configs/caochuan_panda.yaml) | 8 镜节奏版(158/124/90 错落),44s 1080p |

## 前置

- 1× 显存 ≥48G 的 GPU(实测 RTX 4090 48G;生成上限约 1344×768 / 158 帧)。多一张卡可让超分和生成分开跑(见 `upscale_gpu`)。
- ComfyUI ≥ 0.30.0(原生支持 H3),conda env(py3.12)+ torch cu124。
- `ffmpeg`、中文字体 Noto Sans CJK。
- 模型权重(几十 G,用 `scripts/` 里的脚本下,不入库)。

> H3 许可证排除美/欧/英/韩本地部署,国内 OK。

## 仓库结构

```
h3-filmkit/
├── make_film.py                 # 主编排器(核心)
├── configs/                     # 分镜配置(改这里换片)
│   ├── chibi_redcliff.yaml      #   模板 + 示例:火烧赤壁·猫
│   └── caochuan_panda.yaml      #   示例:草船借箭·熊猫(节奏版)
├── scripts/                     # 环境/模型一次性安装
│   ├── install_env.sh           #   conda env + torch + ComfyUI 依赖
│   ├── download_h3_models.sh    #   H3 最小量化集(~60G)
│   ├── download_h3_hiq.sh       #   (可选)高精度权重 + RealESRGAN
│   ├── download_seedvr2.sh      #   SeedVR2 超分模型
│   ├── build_sage.sh            #   SageAttention 编译(提速)
│   └── run_comfyui.sh           #   启动 ComfyUI 服务
├── comfyui/
│   └── extra_model_paths.yaml   # ComfyUI 模型路径映射(放到 ComfyUI 根目录)
└── docs/
    ├── storyboard-guide.md      # 怎么写分镜配置
    └── gotchas.md               # 所有踩过的坑(必读)
```

## 快速开始

```bash
# 1) 装环境(前置:已 clone ComfyUI、建好 conda env `comfyui`)
bash scripts/install_env.sh

# 2) 下模型(几十 G,可后台跑)
bash scripts/download_h3_models.sh
bash scripts/download_seedvr2.sh
bash scripts/build_sage.sh                 # 可选,提速

# 3) 把模型路径映射放到 ComfyUI 根目录
cp comfyui/extra_model_paths.yaml /data2/comfyui/ComfyUI/

# 4) 起 ComfyUI 服务
bash scripts/run_comfyui.sh                # 或用下方 systemd-run 包一层

# 5) 出片
python make_film.py configs/chibi_redcliff.yaml
# → films/chibi_redcliff/chibi_redcliff_final.mp4
```

换片:复制一份 `configs/*.yaml`,改 `title` / `style` / `shots`(写法见 [docs/storyboard-guide.md](docs/storyboard-guide.md))。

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

## 致谢 / 许可

- 视频生成:MiniMax-H3(Hailuo 3.0)。超分:ByteDance SeedVR2。提速:SageAttention。
- 背景乐:*Imperial China Cinematic* — Shane Ivers([silvermansound.com](https://www.silvermansound.com),CC BY 4.0,使用需署名)。
- 各模型/素材遵循各自许可证;本仓库仅含编排代码与配置,不含权重。
