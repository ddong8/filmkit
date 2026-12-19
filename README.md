# filmkit

配置驱动的多引擎 AI 影视短片与爆梗视频生产流水线及全栈演播台（FastAPI + React 19 + TypeScript + Tailwind v4）。

编排器保持纯 HTTP 客户端架构：生成、口型、重绘与超分均通过 ComfyUI API 或云端视频 API 执行，支持 Windows / Linux / macOS 与远程 GPU / Colab 集群。

## 核心能力与业务铁律

1) 先剧情后超分（硬门槛闭环）：CLI 与演播台默认关闭超分（`upscale: false`），先出原分辨率剧情版（竖屏默认 768×1344），审看并确认剧情无误（`--confirm-story` / 演播台确认剧情）后再复用原片执行 1080P 时序超分（SeedVR2 7B FP16 / FlashVSR 1.1）。
2) 去 AI 塑料感实拍质感：实拍/爆梗/都市/古装预设自动走无暗角自然收口（`natural_doc` / `film_finish="natural"`）、连续环境底噪（Room Tone）、去首尾发呆剪辑、人脸自适应防油与 VLM 五维热卡质检（含表演自然度与多脸 512 维 ArcFace 门禁）。
3) 纯正普通话语音克隆：CosyVoice 3 / OmniVoice / IndexTTS-2 / Gemini TTS / Edge TTS / H3 原生音画全链路启用标准大陆普通话文本清洗与去地方口音指令，仅克隆参考人音色，并支持 ASR 听写校验与波形停顿字幕对齐。
4) 多引擎统一编排：支持本地/云端 ComfyUI（MiniMax-H3 FL2VA & Ref2VA、Wan 2.2 14B/5B + 单角色专属 LoRA、LTX-2.5、Wan VACE 局部重绘、LivePortrait 表演驱动）以及云端免抢卡直出（Google Gemini Omni `reference_to_video`、火山方舟 Seedance 2.5/2.6、OpenAI 兼容视频网关）。
5) 全栈演播台与多平台分发：内置多租户 RBAC 隔离、多轨可视化时间轴（关键帧/人声波形/BPM 踩点）、自适应 2 秒 HLS 与 S3/MinIO 边缘 CDN、常驻 GPU 集群池心跳调度、按需 Colab 算力双保险停表防漏计费、以及多平台差异化包装与本机分发代理。

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
# 前端构建（Node >= 22）
cd web && npm ci && npm run build
```

### 2. 环境自检与一键出片（CLI）

```bash
# 环境与权重清单自检（自动探测 ComfyUI 模型目录或读取 $COMFY_MODELS_DIR）
python make_film.py setup

# 1) 仅预检连通性/权重/ffmpeg
python make_film.py configs/chibi_redcliff.yaml --check

# 2) 先出剧情版（默认不超分）
python make_film.py configs/chibi_redcliff.yaml --no-upscale

# 3) 审看剧情无误后确认剧情，再复用原片超分至 1080P
python make_film.py configs/chibi_redcliff.yaml --confirm-story
python make_film.py configs/chibi_redcliff.yaml --upscale

# 4) 单独运行成片质量自检
python make_film.py verify films/chibi_redcliff/chibi_redcliff_final.mp4
```

### 3. 启动 Web 演播台（FastAPI + React）

```bash
export FILMKIT_ROOT=/data/filmkit
export FILMKIT_WEB_PASSWORD="<your-strong-password>"
python make_film.py serve --port 8765 --workers 2
```

### 画幅规格

| 画幅 | H3 默认生成分辨率 | 速出档（576p） | 超分成片（短边 1080） | 适用平台 |
| :--- | :--- | :--- | :--- | :--- |
| `vertical` | 768×1344 | 576×1024 | 1080×1920 | 视频号 / 抖音 / 快手 / 小红书 |
| `square` | 768×768 | 768×768 | 1080×1080 | 朋友圈 / 信息流 |
| `landscape` | 1344×768 | 1024×576 | 1920×1080 | B 站 / YouTube |

## 容器与 Kubernetes 部署

1) 本地构建并运行镜像（采用分层缓存、非 root UID 1000、`opencv-python-headless` 与 `google-colab-cli`）：

```bash
docker build -t filmkit:local .
docker run -p 8765:8765 -v filmkit_data:/data/filmkit filmkit:local
```

2) Kubernetes 生产清单见 [deploy/k8s/deployment.yaml](deploy/k8s/deployment.yaml)、[deploy/k8s/service-ingress.yaml](deploy/k8s/service-ingress.yaml) 与 [deploy/k8s/README.md](deploy/k8s/README.md)（RWO PVC + SQLite WAL 强制采用 `Recreate` 策略并配置安全上下文与真健康探活）。

## 测试与质量门禁

```bash
# 业务蓝图规则自动核对（CI 强制拦截）
python scripts/check_business_blueprint.py

# 全量离线测试（支持 pytest-xdist 并发与脚本单跑）
pytest -n auto --ignore=scripts/test_h3_ep01_samples.py --ignore=scripts/test_lips.py --ignore=scripts/experiments scripts

# 前端自动化检查与构建
cd web && npm test && npm run build
```

## 架构文档

- 代码架构蓝图：[CODE_BLUEPRINT.md](CODE_BLUEPRINT.md)
- 业务规则与状态蓝图：[BUSINESS_BLUEPRINT.md](BUSINESS_BLUEPRINT.md)
- 分镜编写与避坑指南：[docs/storyboard-guide.md](docs/storyboard-guide.md)、[docs/gotchas.md](docs/gotchas.md)
