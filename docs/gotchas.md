# 踩坑记录(血泪版)

按「架构 / 环境 / 生成 / 超分 / 拼接出片 / GPU」分类,都是实测出来的。

## 架构(为什么编排器只走 HTTP)

- **别 shell 到本地路径。** 第一版把 conda python、SeedVR2 目录、字体目录、ComfyUI 的 output 目录全写死成 Linux 绝对路径,还用 `bash -c` 拼命令 —— 换台机器(尤其 Windows)整个跑不起来。现在生成和超分都提交给 ComfyUI 的 `/prompt`,产物用 `/view` 下载,素材用 `/upload/image` 上传,编排器一行本地路径都不需要知道,顺带还能指到局域网另一台机器。
- **权重名别写死。** 各机器装的量化版本不一样(有的只有 nvfp4,有的只有 int8)。现在向 `/object_info/UNETLoader` 之类问服务端**实际**有哪些文件,再把配置里的友好名匹配上去,缺了就退到同族的另一个并打印提示。
- **不走子图工作流。** ComfyUI 自带模板里 SeedVR2 是个 subgraph(节点 type 是一串 UUID),API 格式不认。`filmkit/graphs.py` 把它展开成扁平的 API prompt。
- **ComfyUI 重启会清空 history**,所以不能靠复用历史 prompt_id 拿产物 —— 每次都是提交、等、立刻下载。
- **调试图结构不用真跑:** 故意把权重名写成不存在的值提交,`/prompt` 的校验器会把**所有**输入问题一次报全。报错只落在 `UNETLoader/VAELoader` 上就说明其余接线是对的,全程不加载模型、不吃显存。

## ComfyUI API 格式的两个坑

- **DynamicCombo 在 API 里是「点号扁平键」**,不是嵌套对象。比如 `ResizeImageMaskNode`:
  ```json
  {"resize_type": "scale shorter dimension", "resize_type.shorter_size": 1080}
  ```
  `SeedVR2TemporalChunk` 的 `chunking_mode` / `chunking_mode.frames_per_chunk`、`SaveVideo` 的 `codec` 同理。
- **列表输出会自动扇出**:`SeedVR2TemporalChunk` 的 latents 是 `is_output_list`,下游 `SeedVR2Conditioning` 和 `KSampler` 会按块各跑一次,再由 `is_input_list` 的 `SeedVR2TemporalMerge` 收回来。API 图里只要**直连**就行,不用自己循环。

## 环境

- **千万别对 comfyui env `pip install -U`。** 一次 `-U -r requirements.txt` 把 torch 升到 2.13+cu130,留下 cu12/cu13 混装的 nvidia 包;卸 cu13 时把共享的 `libcudnn.so.9` 删了 → H3 报 `CUDNN_STATUS_NOT_INITIALIZED`。修法:重装 `nvidia-cudnn-cu12==9.1.0.70`。**教训:torch 要 pin,别 -U。**
- **SageAttention 必须用 CUDA 12.8 toolkit 编译**(单独 `cuda128` env),用 12.4 编出来 kernel 起不动。见 `scripts/build_sage.sh`。
- **国内拉包**:torch 官方 wheel 走 HTTP 代理 `192.168.1.131:10808`;pip 依赖走清华源;模型走 ModelScope(`scripts/download_models.py --source modelscope`,默认)。系统自带的 `modelscope` CLI 在 py3.8 下缺 `zoneinfo` 会崩 → 所以下载脚本自己用 urllib 带 Range 续传,不依赖任何 CLI。

## 生成(H3)

- **显存/帧数上限**:1344×768 单张 48G 生成**最多约 158 帧**,192 帧 OOM(报 `Got an OOM, unloading all loaded models`)。要更长镜头须降分辨率或分段。
- **24G 卡也能跑正片规格**(实测 RTX 4090 D 24G / Windows:1344×768 / 124 帧 / 30 步跑通,约 11 分钟一镜,采样时稳定占 19.7G、余 4.3G)。原先「必须 48G」的判断是错的 —— 量化权重常驻只有 19.5GiB,且**编码器和扩散是先后加载不同时在显存里的**,4G 激活空间对 124 帧够用。前提:`pruned_int8` + `nvfp4`,而且跑之前显存得是干净的。
- **判断「显存被别的进程占了」之前先查是不是 ComfyUI 自己缓着的。** `cudaMallocAsync` 后端下 `/system_stats` 里的 `torch_vram_total` 会低报成几十 MB(torch 的 `memory_reserved()` 不覆盖 async 内存池),看着像外部进程占了 16G,实际调一次 `/free` 就全放出来了。要看真实归属用 `Get-Counter '\GPU Process Memory(*)\Local Usage'`(Windows),`nvidia-smi --query-compute-apps` 在普通权限下会报 Insufficient Permissions。
- **权重选择**:非剪枝 int8 扩散 34G + 124 帧 AV 会 OOM → 用 `pruned_int8`(21G)稳。
- **有效帧数**须落在 `17k+5` 网格(90/124/158…),`snap_len()` 自动就近取整。

## 生成(LTX-2.5)

- **和 H3 是两套网格,别串**:H3 的有效帧数是 `17k+5`(90/124/158),**LTX 是 `8k+1`**(97/121/129);`snap_len(frames, engine)` 按引擎取整。
- **宽高必须能被 64 整除**:VAE 空间压缩 32,而官方管线第一段在**目标分辨率的一半**上采样 → 半分辨率也得是 32 的倍数。1344×768(21×12)和 1792×1024(28×16)都合规且同为 1.75 比例。⚠官方模板 subgraph 里那个 `PrimitiveInt 720` 是**没被使用的默认值**(真实分辨率来自外层 `ResolutionSelector`,按 32 对齐),照抄会得到不合规的尺寸。
- **蒸馏模型:CFG 走 1/1**,不是 `LTXVDualCFGGuider` 节点默认的 3.0/7.0;步数由两张 sigma 表固定(粗采样 8 步 + 精修 3 步,共 11 步),**不吃 `steps`/`scheduler`**。两张表照抄官方模板,别自己编。
- **编码器要挑对**:主编码器是 `gemma4-12b-with-proj-ltx-2.5-*`;模板里还有个 `gemma4_e2b_it_*` 是给 `TextGenerateLTX2Prompt`(提示词扩写)用的,选错就跑偏。filmkit 默认**不启用**扩写 —— 分镜提示词是写好的,再被 LLM 改写会失控。
- **权重是 gated**:全部来自 HF `Lightricks/LTX-2.5`,要先申请访问权限,ModelScope 上没有镜像。给别的机器补权重时,从已有机器走局域网拷比重新下载省事。
- **实测(4090 D)**:1344×768/121 帧生成 **74 秒**、1792×1024/121 帧 **110~116 秒** —— 比 H3 的 30 步(约 11 分钟)快近 9 倍。24G 卡上 1792×1024 生成峰值 **23.5G、只余 692MB**,是极限;48G 卡宽松。
- **长镜头(>5 秒)必须开滑动窗口**:不开的话整段一次性采样,注意力开销随帧数增长,361 帧在 24G 上必爆。设 `ltx_context_length`(官方模板默认 145)即插入 `LTXVContextWindows` 给 model 打补丁,**采样显存由窗口大小决定、与总长度基本解耦**。实测(4090 D 24G / 1344×768):121 帧峰值 ~23.0G、361 帧 23.5G、481 帧 23.7G —— **帧数 4 倍、显存只涨 0.7G**;耗时接近线性(74 秒 / 3分12秒 / 4分13秒,窗口重叠滑动,总窗口数随长度增长)。
- **模型上限 20 秒**:官方文档标称 720p–1080p @24–25fps 最长 **20 秒**(48–50fps 只有 10 秒),节点 `LTXVDurationPredictor` 的 `max_seconds` 默认值也是 20。节点本身不拦(`length` 上限 16384),但超出训练范围后一致性会垮。**要更长就多分镜拼接**,别硬跑单镜。481 帧(20 秒)在 24G 上余量只剩 437MB,官方上限和这张卡的物理极限恰好撞在一起。
- **⚠长镜头的超分还没解决**:生成侧靠窗口解耦了长度,**超分侧没有**。`VAEDecodeTiled` 虽然分块解码,但最后要把整段结果拼成一个连续张量搬到 CPU,大小只由「总帧数 × 目标分辨率」决定,分块救不了。481 帧超到 1080 需要 **11.13 GB 连续内存**(实测报错值),32G 机器过不去。注意这块缓冲的 dtype 由 `vae_output_dtype()` 决定、**不固定**(见过 fp16 也见过 fp32),别按固定字节数外推 —— 要实测。解法是分段超分(切成 ~121 帧一段,峰值降到四分之一),尚未实现。

## 超分(SeedVR2)

- **现在用 ComfyUI 内置的 SeedVR2 节点**(≥0.33),不再需要 `ComfyUI-SeedVR2_VideoUpscaler` 自定义节点和它的 `inference_cli.py`。
- **权重不通用**:内置节点要 Comfy-Org 重打包版(`seedvr2_7b_int8_convrot.safetensors` + `ema_vae_fp16.safetensors`),社区那套 `seedvr2_ema_7b_fp8_..._block35_fp16` 是给旧自定义节点的,别混。
- **SeedVR2 逐帧不闪**,是视频超分最优(优于逐帧 RealESRGAN 的闪烁)—— 所以 RealESRGAN 那条线已经废掉。
- **一步扩散**:`steps=1 / cfg=1 / euler / simple`,别按普通采样去调步数。
- **整段视频靠时序分块吃下**:`SeedVR2TemporalChunk` 的 `auto` 会按空闲显存估块大小;OOM 就改 `frames_per_chunk`(21/13/9),`chunk_overlap` 保留 2 让合并处做 Hann 交叉淡化,不然有接缝。
- **实测(4090 D 24G)**:1344×768 / 124 帧 → 1890×1080 用 7B int8 约 **4.3 分钟**,`auto` 分块估得准没爆。显存分三段:8.9G(装 DiT + VAE 编码)→ 峰值 20.3G(分块采样)→ 7.8G(解码 + 后处理对色)。
- **超分保留原生音轨**:`GetVideoComponents` 取出的 audio 直接喂回 `CreateVideo`,不然 H3 生成的立体声在超分这步就丢了。
- **单卡机换阶段要 `/free`**:H3 的 20G 不卸掉,SeedVR2 根本上不去。`free_vram_between_stages: true`(默认)会在生成↔超分之间自动调。双卡时代那套「超分放另一张卡」的做法已经不需要了。

## 拼接 / 出片(ffmpeg)

- **视频「点不开」两大主因**:①超分输出编码浏览器不认;②成片缺 `moov` 前置(faststart)。现在 `SaveVideo` 直接出 h264,拼接和成片两处都加 `-movflags +faststart`(顶层 atom 应为 `ftyp→moov→…→mdat`)。
- **混编码拼接会碎**:`concat -c copy` 要求所有片段同编码。全流程统一 h264 之后不再有这问题,但手工塞进来的片段仍需先转。
- **路径转义(Windows 重灾区)**:`subtitles=` 滤镜里 `D:\x\y.srt` 的盘符冒号会被当参数分隔符。解法是**所有 ffmpeg 调用都 `cwd=workdir` + 只用相对文件名**,一次性绕开;真要写绝对路径就 `\` 换 `/` 再把 `:` 转义成 `\:`。
- **concat 列表路径**相对于**列表文件所在目录**解析(不是 CWD),所以列表和片段放一起、写相对名最稳。
- **字幕**:`force_style` 里的逗号要用单引号包(否则被当滤镜分隔符);中文字体按平台自动选(Win 微软雅黑 / mac 苹方 / Linux Noto Sans CJK),Linux 上还要 `fontsdir`。
- **BGM 比片子短会截断成片**:老写法 `-shortest` 直接把片尾砍了。现在 BGM 先 `apad` 补静音再 `amix=duration=shortest`,并且 `normalize=0` 保证原生音效不被混音自动压低。
- **有的机器只装了 ffmpeg 没有 ffprobe**(144 就是)→ 探音轨时自动退回解析 `ffmpeg -i` 的 stderr。
- **x264 多线程在高分辨率下段错误(排查代价最大的一个坑)**:表现是**整个进程消失** —— ComfyUI 后端直接死、客户端只看到 `WinError 10054/10061`;或者最后出片的 ffmpeg 崩掉,只留一个 48 字节的空成片。异常码 `0xc0000005`(access violation),**不是 OOM、和显存无关**。
  独立复现器(几十秒一次,不碰 ComfyUI):1890×1080 多线程**第一帧就崩**、单线程 **5/5 通过**;1344×768 多线程正常 —— 是**线程竞态**,分辨率越高越容易触发,所以生成(1344×768)大多能过、超分(1890×1080 以上)必崩。
  **同一台机器上两个互相独立的 x264 构建都会犯**(ComfyUI venv 里 PyAV 18.0.0 自带的 `av.libs/libx264-165-*.dll`,以及 WinGet 装的 `ffmpeg.exe`)→ 不是坏 DLL,是机器特性。
  **两处都要修**:①ComfyUI 侧放一个 `custom_nodes/x264_singlethread_fix.py`,猴补丁 `av.container.OutputContainer.add_stream` 把 h264 流的 `thread_count` 设成 1(ComfyUI 的 `SaveVideo` 调的是 `add_stream("h264", ...)`);②filmkit 侧 `video.py` 的 libx264 编码加 `-threads`,由 `encode_threads` 配置,默认 1。
  **代价**:1890×1080/124 帧单线程 38 秒(多线程约 10 秒);2520×1440 的 40 秒成片约 3 分钟。机器没这毛病就把 `encode_threads` 调大。
  **误诊警告**:崩溃点前最后一条日志往往是 VAE 加载(`Requested to load ...VAE` / `loaded completely`),极易误判成显存或 VAE 的问题 —— 真正在跑的是紧随其后的 mp4 编码。**认准 Windows 事件日志里的「错误模块」**才是决定性证据。

## GPU(节点 144)

- **两张 4090**:GPU0 = "4090 D"(PCI 02:00.0,**Xid79 反复掉总线**,不稳);GPU1 = "4090"(PCI 84:00.0,稳)。
- **钉稳定卡**:`CUDA_DEVICE_ORDER=PCI_BUS_ID` + `CUDA_VISIBLE_DEVICES=1` → ComfyUI 只用稳定的 GPU1。
- **保护生产节点**:144 是忙碌的化学生产节点,用 `systemd-run --property=MemoryMax=48G` + 64G swap 兜底,别让 ComfyUI 把内存挤爆。
- **停服务血坑**:`systemctl stop` transient 单元后单元会消失,重启要重新 `systemd-run`(见 README)。
