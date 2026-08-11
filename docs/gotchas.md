# 踩坑记录(血泪版)

按「环境 / 生成 / 超分 / 拼接出片 / GPU」分类,都是实测出来的。

## 环境

- **千万别对 comfyui env `pip install -U`。** 一次 `-U -r requirements.txt` 把 torch 升到 2.13+cu130,留下 cu12/cu13 混装的 nvidia 包;卸 cu13 时把共享的 `libcudnn.so.9` 删了 → H3 报 `CUDNN_STATUS_NOT_INITIALIZED`。修法:重装 `nvidia-cudnn-cu12==9.1.0.70`。**教训:torch 要 pin,别 -U。**
- **SageAttention 必须用 CUDA 12.8 toolkit 编译**(单独 `cuda128` env),用 12.4 编出来 kernel 起不动。见 `scripts/build_sage.sh`。
- **国内拉包**:torch 官方 wheel 走 HTTP 代理 `192.168.1.131:10808`;pip 依赖走清华源;模型走 ModelScope resolve URL 或 hf-mirror。系统自带的 `modelscope` CLI 在 py3.8 下缺 `zoneinfo` 会崩 → 直接 `wget -c` resolve URL。

## 生成(H3)

- **显存/帧数上限**:1344×768 单张 48G 生成**最多约 158 帧**,192 帧 OOM(报 `Got an OOM, unloading all loaded models`)。要更长镜头须降分辨率或分段。
- **权重选择**:非剪枝 int8 扩散 34G + 124 帧 AV 会 OOM → 用 `pruned_int8`(21G)稳。
- **有效帧数**须落在 `17k+5` 网格(90/124/158…),`make_film.py` 的 `snap_len()` 自动就近取整。
- **不走子图工作流**:`make_film.py` 自建扁平 API prompt 打 ComfyUI `/prompt`(ComfyUI 重启会清空 history,不能复用历史 prompt)。

## 超分(SeedVR2)

- **SeedVR2 逐帧不闪**,是视频超分最优(优于逐帧 RealESRGAN 的闪烁)。
- **超分单独进程 + 放空闲 GPU0**:ComfyUI 的缓存分配器占着 GPU1 且 `/free` 不释放 → 超分放另一张卡(`upscale_gpu: 0`)+ `--vae_encode_tiled --vae_decode_tiled --batch_size 8`,避免和生成抢显存。
- **SeedVR2 输出是 mpeg4/mp4v**(浏览器不能播)→ 见下「出片」。

## 拼接 / 出片(ffmpeg)

- **视频「点不开」两大主因**:①SeedVR2 超分输出 mp4v 编码浏览器不认;②成片缺 `moov` 前置(faststart)。
  `make_film.py` 已内置:每镜超分后 **mp4v→h264(libx264 crf18)**、最终拼接两分支都加 **`-movflags +faststart`**(顶层 atom 应为 `ftyp→moov→…→mdat`)。
- **混编码拼接会碎**:`concat -c copy` 要求所有片段同编码;若一部分 mp4v 一部分 h264,拼出来是坏的 → 补跑单镜前先把已有 mp4v 中间片统一转 h264。
- **concat 路径**:list.txt 里必须用**绝对路径**(ffmpeg 会相对 list 所在目录 / /tmp 解析)。
- **字幕**:`force_style` 里的逗号要用单引号包(否则被当滤镜分隔符);中文需 CJK 字体(Noto Sans CJK,`/usr/share/fonts/opentype/noto`)+ `fontsdir`。
- **144 没装 ffprobe**(只有 `ffmpeg`)→ 探编码/时长用 `ffmpeg -i f 2>&1 | grep Video/Duration`。

## GPU(节点 144)

- **两张 4090**:GPU0 = "4090 D"(PCI 02:00.0,**Xid79 反复掉总线**,不稳);GPU1 = "4090"(PCI 84:00.0,稳)。
- **钉稳定卡**:`CUDA_DEVICE_ORDER=PCI_BUS_ID` + `CUDA_VISIBLE_DEVICES=1` → ComfyUI 只用稳定的 GPU1。
- **保护生产节点**:144 是忙碌的化学生产节点,用 `systemd-run --property=MemoryMax=48G` + 64G swap 兜底,别让 ComfyUI 把内存挤爆。
- **停服务血坑**:`systemctl stop` transient 单元后单元会消失,重启要重新 `systemd-run`(见 README)。
