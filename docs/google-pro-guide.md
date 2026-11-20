# Google AI Pro + filmkit AI 漫剧制作指南

本指南结合 Google AI Pro 套餐资源（Gemini API $10/月额度 + Google Flow / Veo 3.1 / Nano Banana + Colab + Google Drive）与 filmkit 的 `engine: external` 混合模式，在不占用本地高显存 GPU 的前提下完成漫剧生产。

## 1. 环境准备（haixingdeMac-mini）

- FFmpeg（需带 libass 才能烧录中文字幕，已支持自动优先选用 `ffmpeg-full`）：
  `brew install ffmpeg-full`
- Python 虚拟环境：
  `python3 -m venv .venv && .venv/bin/pip install pyyaml edge-tts`

## 2. 第一步：用 Gemini API 自动生成分镜 YAML（$10/月额度）

1) 设置 API Key（不要写入仓库文件）：
```bash
export GEMINI_API_KEY="你的_AI_Studio_API_Key"
```
2) 从故事文本或主题生成分镜配置与 Google Flow 提示词清单：
```bash
.venv/bin/python scripts/gen_storyboard.py \
  --topic "筑基修士夜探上古遗迹，发现封印松动" \
  --title ep01_tomb \
  --engine external \
  --aspect vertical \
  --shots 8
```
产物：
- `configs/ep01_tomb.yaml`：可直接交给 `make_film.py` 的分镜配置
- `configs/ep01_tomb_flow_prompts.md`：按镜头拆好的英文 Prompt 清单（区分静态图与动态视频）

## 3. 第二步：在 Google Flow 产出低消耗混合素材

打开 `flow.google`（使用每月 1,000 点 Flow 积分）：
1) 角色定妆：先用 Nano Banana 生成主角正面/侧面设定图，作为后续镜头的参考资产（Ingredients）。
2) 约 70% 常规镜头（标记为 Nano Banana 静态分镜图）：在 Flow 出图后下载 PNG，放到提示词清单指定的 `assets/<title>/<title>_shotNN_panel.png`。filmkit 会自动做平滑 Ken Burns 推拉/摇镜，零视频积分消耗。
3) 约 30% 核心动作/高潮镜头（标记为 Veo 3.1 动态镜头）：在 Flow 用「Ingredients to Video」（喂入最多 3 张角色/场景参考图）+ Veo 3.1 Lite/Fast 生成片段，下载 MP4 放到 `assets/<title>/<title>_shotNN_veo.mp4`。

## 4. 第三步：一键配音、加转场、烧字幕并质检成片

```bash
# 1) 预检素材路径、ffmpeg 与 libass
.venv/bin/python make_film.py configs/ep01_tomb.yaml --check

# 2) 出片（自动 edge-tts 角色配音 + 混音 + 镜间淡化转场 + 中文字幕 + 质量自检）
.venv/bin/python make_film.py configs/ep01_tomb.yaml --aspect vertical
```
成片输出在 `films/ep01_tomb/ep01_tomb_final.mp4`。

## 5. 进阶：接回 Google Colab ComfyUI 跑口型或 SeedVR2 超分

如果某些 720p 外部镜头想用 SeedVR2 超分到 1080p，或在某几镜混用 ComfyUI（H3 / LTX-2.5），只需在对应配置开启 `upscale: true`（或部分镜头写 `prompt` 不写 `clip`/`image`），再传远程 ComfyUI 地址即可：
```bash
.venv/bin/python make_film.py configs/ep01_tomb.yaml --host https://你的_Colab隧道地址
```
