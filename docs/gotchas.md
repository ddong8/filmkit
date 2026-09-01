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
- **Autogrow(可变数量输入)的 API 键要带父键前缀。** `MiniMaxH3ReferenceToVideo` 的参考图是 `COMFY_AUTOGROW_V3`,模板 `prefix="ref_image_"`、挂在输入 `ref_images` 下。API 里正确的扁平键是 **`ref_images.ref_image_0` / `ref_images.ref_image_1`**(父键 + `.` + 槽位名),不是 `ref_image_0`。执行层 `execution.py` 的 `build_nested_inputs` 按 `dynamic_paths` 把这些点号键回聚成 `ref_images={ref_image_0: ..., ref_image_1: ...}` dict 再喂给 `execute(ref_images=...)`。写成 `ref_image_0` 会绕过聚合、被当独立 kwarg 传进去,报 `unexpected keyword argument 'ref_image_0'`。**坑点:校验器对多余键宽松,假权重法验证时只报权重、不报这个错,必须真跑一次才暴露。** 来源:`comfy_api/latest/_io.py` 的 `_expand_schema_for_dynamic`(`finalize_prefix(curr_prefix, name)` 拼前缀)+ `execution.py:288`。
- **假权重法验结构 ≠ 能执行。** 故意把权重名写成不存在的值提交,`/prompt` 校验器只查「输入类型/接线/枚举值」,不查 autogrow 这种动态键的回聚。验证动态输入(autogrow / DynamicCombo)必须小规格真跑一镜。
- **`amix` + `apad` 会产生无限长音频,ffmpeg 会无限写入。** `make_dialogue_track` 最早写法是「各句 adelay 后 amix=duration=longest,再 apad 补满」——`apad` 把混音补成无穷长,`amix longest` 跟着它无限,结果是 DTS 一路涨到 int64 溢出(`Non-monotonic DTS; current: -9223372026602044048`),`_dialogue.m4a` 写成 40MB 还在涨、进程卡 20 分钟不返回。adelay 后各句本来就是有限长,`amix longest` 自然有限,**根本不需要 apad**;要补静音/对齐片长,用输出端 `-t {total}` 硬切,别用 apad 往流里灌。同理 `finalize` 里凡出现 apad 的混音,输出端必须带 `-t` 兜底。
- **本机 TTS 节点全是云端。** ComfyUI 0.33 内置的 `FishAudioTextToSpeech` / `HeyGenTextToSpeechNode` / `ElevenLabsTextToSpeech` / `ByteDanceSeedAudio` 都在 `comfy_api_nodes/` 下,执行要 Comfy Org 账号/积分(`hidden` 里的 `auth_token_comfy_org` / `api_key_comfy_org`),本机没有本地 TTS 权重。离线中文 TTS 走 `edge-tts`(pip 包,零 key、音色全);口型 `KlingLipSyncAudioToVideoNode` 同样走云端,本机无本地口型权重——所以 filmkit 的对白配音管线把 TTS 放在**编排器侧**(build_dialogue_track),不依赖 ComfyUI。

## 环境

- **千万别对 comfyui env `pip install -U`。** 一次 `-U -r requirements.txt` 把 torch 升到 2.13+cu130,留下 cu12/cu13 混装的 nvidia 包;卸 cu13 时把共享的 `libcudnn.so.9` 删了 → H3 报 `CUDNN_STATUS_NOT_INITIALIZED`。修法:重装 `nvidia-cudnn-cu12==9.1.0.70`。**教训:torch 要 pin,别 -U。**
- **SageAttention 必须用 CUDA 12.8 toolkit 编译**(单独 `cuda128` env),用 12.4 编出来 kernel 起不动。见 `scripts/build_sage.sh`。
- **国内拉包**:torch 官方 wheel 走 HTTP 代理 `192.168.1.131:10808`;pip 依赖走清华源;模型走 ModelScope(`scripts/download_models.py --source modelscope`,默认)。系统自带的 `modelscope` CLI 在 py3.8 下缺 `zoneinfo` 会崩 → 所以下载脚本自己用 urllib 带 Range 续传,不依赖任何 CLI。

### CosyVoice2(独立 venv,零样本克隆配音)

- **numpy 必须 1.26.4**。onnxruntime 1.18 的 wheel 是 numpy 1.x 编译的,装成 2.x 后 import 直接崩。CosyVoice 的 requirements 不带 onnxruntime 这个约束,得自己 pin。
- **scipy 必须 1.13.1**。默认拉到的 1.18.x 在 `scipy/sparse/_sputils.py` 直接引用 `np.long`(numpy 1.24 已移除)→ transformers→sklearn→scipy 链一 import 就崩,报错点离根因很远,容易在错的包里打转。
- **openai-whisper 要 `--no-deps` 装**,否则它会拉自己的 torch 把 CUDA 版覆盖成 CPU 版;装完补 `tiktoken`。它只被 `frontend.py` 顶层 import(只为 `log_mel_spectrogram`),不是真跑推理要用。
- **omegaconf 2.3.1 需要 `antlr4-python3-runtime==4.9.3`**(版本必须对上,装错版本报 `No module named 'antlr4'` 的变体)。
- **`third_party/Matcha-TTS` 是 git submodule**,clone 完仓库默认是空目录 → `No module named 'matcha'`,必须 `git submodule update --init`。
- **matplotlib 用 3.7.5,不能拉 3.11**:matcha 链 import matplotlib 时,3.11 的小依赖(cycler/contourpy/fonttools/kiwisolver/python-dateutil)很容易装残。
- **pip 前台跑会被 SIGTERM 掐死,只留残版**。表现:有 dist-info 没包目录 / 子目录缺顶层 `__init__.py` / `module has no attribute __version__` / `cannot import name X from Y (unknown location)`。修法:后台跑 + 清华源 + `--no-cache-dir`。阿里源这台机器上偶发 13 分钟无进展,清华源稳定。
- **⚠️ 修残版千万别用 `--force-reinstall`——它会卡死在「卸载旧文件」阶段(实测卸一个 scipy 拖 33 分钟不返回)。** 根因:Windows Defender 实时扫描逐文件扫,pip 卸载 100+ 文件的大包极慢,但「写入新文件」很快(下载 45MB 只要 1.3s)。**正确做法**:① 手动 `rm -rf` 残版目录 + 对应 dist-info + `~` 开头垃圾(秒级,不走 pip 卸载钩子)→ ② `pip install`(纯写入,1 分钟)。**绝不在卸载阶段杀 pip**——杀了会把 pip 本体也弄残(`No module named pip.__main__`),用 `python -m ensurepip --upgrade` 离线修复。
- **装完必做「批量 import 体检」一次暴露所有残版,别一个个修。** 一次被 SIGTERM 掐的批量安装可能连伤十几个包(实测 16 个:hyperpyyaml/librosa/onnx/conformer/x-transformers/inflect/pydantic/pyworld/soundfile/fonttools/modelscope/protobuf/rich/certifi/cloudpickle/joblib 全缺)。对照 requirements 用 `importlib.import_module` 遍历一遍,缺失/报错的包拿到列表后一条 `pip install` 装齐。
- **传路径给 CosyVoice venv 的 Python 要用 Windows 风格**(`D:/...`),Git Bash 的 `/d/...` 它读不了(FileNotFoundError)。
- **⚠️ `inference_instruct2` 的 instruct 必须带 `<|endofprompt|>` 结尾分隔符,否则情绪指令会被当成台词念出来。** 代码链路:`frontend_instruct2` 把 instruct 当 prompt_text 传给 `frontend_zero_shot`,`llm.py:178` `text = torch.concat([prompt_text, text])` 把指令和正文拼成一段喂 LLM——没有分隔符 LLM 分不清边界,整段照念(实测 15 字台词被念成 12.3s,正常约 5s)。官方 `example.py` 写法就是 `inference_instruct2(台词, '用四川话说这句话<|endofprompt|>', ref)`。filmkit 的 `cosyvoice_tts.py` 已加 `_norm_instruct()` 自动补标记,**yaml 里写自然语言即可,不用手填**。
- **`instruct` 对象缺 `line`/`speaker` 字段时 CLI 会 KeyError**;yaml 里对白必须写成 `- {speaker: X, line: "...", instruct: "..."}` 三件套。
- 全套 pin 见 `D:/dev/1229/CosyVoice/requirements-win.txt`(头部注释记录了以上每个坑)。

## 生成(H3)

- **显存/帧数上限**:1344×768 单张 48G 生成**最多约 158 帧**,192 帧 OOM(报 `Got an OOM, unloading all loaded models`)。要更长镜头须降分辨率或分段。
- **24G 卡也能跑正片规格**(实测 RTX 4090 D 24G / Windows:1344×768 / 124 帧 / 30 步跑通,约 11 分钟一镜,采样时稳定占 19.7G、余 4.3G)。原先「必须 48G」的判断是错的 —— 量化权重常驻只有 19.5GiB,且**编码器和扩散是先后加载不同时在显存里的**,4G 激活空间对 124 帧够用。前提:`pruned_int8` + `nvfp4`,而且跑之前显存得是干净的。
- **判断「显存被别的进程占了」之前先查是不是 ComfyUI 自己缓着的。** `cudaMallocAsync` 后端下 `/system_stats` 里的 `torch_vram_total` 会低报成几十 MB(torch 的 `memory_reserved()` 不覆盖 async 内存池),看着像外部进程占了 16G,实际调一次 `/free` 就全放出来了。要看真实归属用 `Get-Counter '\GPU Process Memory(*)\Local Usage'`(Windows),`nvidia-smi --query-compute-apps` 在普通权限下会报 Insufficient Permissions。
- **权重选择**:非剪枝 int8 扩散 34G + 124 帧 AV 会 OOM → 用 `pruned_int8`(21G)稳。
- **有效帧数**须落在 `17k+5` 网格(90/124/158…),`snap_len()` 自动就近取整。
- **首尾帧衔接(link_frames)**:尾帧来自 `gen`(超分前)而非 `up`,抽帧上传只花几秒,不影响耗时;衔接只对同场景镜头有意义,换场景硬接只会糊。与 `reference_images` 同开时参考图优先、衔接自动禁用(两套都是「参考图喂 conditioning」,没法混用)。LTX-2.5 节点没有 `first_frame` 输入,对它无效。断点续跑时跳过已有镜头也要抽尾帧,否则下一镜衔接断掉。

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
- **`ffprobe -of csv` 的列序别信。** 指定 `-show_entries stream=duration,sample_rate,channels` 时,ffmpeg 8.1 吐出的 csv 列序和文档对不上(实测 audio 行把 `sample_rate` 放到了 `duration` 该在的位置)——按位置取值会全错位,而且**静默**(不报错,只是数值离谱,比如 `duration` 拿到 32000)。**用 `-of default=noprint_wrappers=1` 按 `key=value` 解析**,或 `-of json` 按字段名取,别按列序。`filmkit/pipeline/verify.py` 的 `_probe` 就是按 key 解析的。
- **x264 多线程在高分辨率下段错误(排查代价最大的一个坑)**:表现是**整个进程消失** —— ComfyUI 后端直接死、客户端只看到 `WinError 10054/10061`;或者最后出片的 ffmpeg 崩掉,只留一个 48 字节的空成片。异常码 `0xc0000005`(access violation),**不是 OOM、和显存无关**。
  独立复现器(几十秒一次,不碰 ComfyUI):1890×1080 多线程**第一帧就崩**、单线程 **5/5 通过**;1344×768 多线程正常 —— 是**线程竞态**,分辨率越高越容易触发,所以生成(1344×768)大多能过、超分(1890×1080 以上)必崩。
  **同一台机器上两个互相独立的 x264 构建都会犯**(ComfyUI venv 里 PyAV 18.0.0 自带的 `av.libs/libx264-165-*.dll`,以及 WinGet 装的 `ffmpeg.exe`)→ 不是坏 DLL,是机器特性。
  **两处都要修**:①ComfyUI 侧放一个 `custom_nodes/x264_singlethread_fix.py`,猴补丁 `av.container.OutputContainer.add_stream` 把 h264 流的 `thread_count` 设成 1(ComfyUI 的 `SaveVideo` 调的是 `add_stream("h264", ...)`);②filmkit 侧 `video.py` 的 libx264 编码加 `-threads`,由 `encode_threads` 配置,默认 1。
  **代价**:1890×1080/124 帧单线程 38 秒(多线程约 10 秒);2520×1440 的 40 秒成片约 3 分钟。机器没这毛病就把 `encode_threads` 调大。
  **误诊警告**:崩溃点前最后一条日志往往是 VAE 加载(`Requested to load ...VAE` / `loaded completely`),极易误判成显存或 VAE 的问题 —— 真正在跑的是紧随其后的 mp4 编码。**认准 Windows 事件日志里的「错误模块」**才是决定性证据。
- **⚠️ 「撒谎容器」截断成片音轨(对白后半句丢失的真凶)。** 口型片 `_mux_video_audio` 早期写法把 3.776s 的 gen 环境音 `-c copy` 进 9.875s 的口型画面,产物是**容器时长按视频走、音频数据只有 3.776s** 的撒谎容器;三个镜头 concat 后 `_cat_audio.m4a` 声称 17.433s、实际解码只有 11.36s。这个脏轨进 `finalize` 的 `amix=duration=longest` 后,整条混音被**卡死在撒谎值 17.44s**(对白轨单独测完全正常 20.78s,d01 读到 20.5s),诸葛亮台词后半句"欺我孤寡,今日休怪我无情"整个被切。**`apad` 输入也救不回来**——撒谎容器的声称时长在 amix 输出端就生效了。诊断法:`ffmpeg -i x.m4a -f s16le -f null -` 看实际解码字节数,和 `ffprobe format=duration` 对比,对不上就是撒谎容器。修法(已落代码):①`_mux_video_audio` 环境音 `apad=whole_dur=视频时长,atrim` 补满再写(注意 ffmpeg 不能原地编辑,要临时文件+replace);②`concat_audio` 每段先解码重写成诚实的 PCM wav(不足补静音)再拼,不直接 concat m4a。
- **拼接/出片步骤偶发同样的 `0xc0000005`,且与分辨率无关、重跑即愈。** 实测:832x480 的成片拼接(字幕 libass 渲染 + x264 + aac)跑到约 6.6s 处 ffmpeg 进程直接 access violation 崩掉(不是参数错、日志无明确报错,只留 `ffmpeg 失败(3221225477)`)。此时**画面/口型全部已就绪**,重跑 `make_film.py` 只会复用所有镜头、只重做最后拼接混音(约 1 分钟),一次就过。所以成片 ffmpeg 崩了**先原样重跑一次**,别急着改编码参数或查 DLL —— 它和上面的高分辨率 x264 段错误是同一种机器特性(多 x264 构建偶发),低分辨率也会踩,只是概率低。

## 口型(InfiniteTalk V2V)

对白镜头的嘴型对齐走 InfiniteTalk(美团,Wan2.1-14B 底座,Apache 2.0),经 Kijai `ComfyUI-WanVideoWrapper` 插件。真人脸和拟人动物脸一条管线通吃,`lip_sync: true` 只对写了 `dialogue` 的镜头生效。踩过的坑:

- **`/object_info/{节点名}` 对不存在的节点也返回 200 + 空 dict。** 不能靠单节点查 200 判断插件加载成功 —— 必须拉全量 `/object_info` 数节点数 / 查 key 存在性。本机重启后节点数 860→1043(装 WanVideoWrapper)→1303(再装 KJNodes),据此确认。
- **Kijai 官方 workflow 的 SetNode/GetNode 是前端 JS 节点,API 模式没有对应 Python 类。** 官方 example workflow(51 节点)直接提交必失败。但它们只是数据中转,而 **API 图里一个输出可以直接喂多个输入**,所以重构时把全部 SetNode/GetNode 砍掉、按 `/object_info` 的权威输入名直连(20 节点版)。`filmkit/graphs.py` 的 `infinitetalk_lips_graph()` 已内置。
- **clip vision 文件格式坑(口型卡在 CLIPVisionLoader 的真因)。** `F:/ComfyUI/models/clip_vision/clip_vision_h.safetensors` 必须是 ComfyUI `comfy/clip_vision.py` 认的格式:HF transformers(`vision_model.encoder.layers.47...`,48 层=ViT-H/14→config_g)或**旧** open-clip(`visual.transformer.resblocks.0.attn.in_proj_weight`)。Kijai 的 `open-clip-...vit-huge-14` 是**新版** open-clip indexed 命名(`visual.transformer.0.attn.proj.*`),两条路都不匹配 → `load()` 返回 None → 报 "clip vision file is invalid"。**正确来源:`Comfy-Org/Wan_2.1_ComfyUI_repackaged` 的 `split_files/clip_vision/clip_vision_h.safetensors`**(HF 格式,521 tensor),modelScope 下,1.26GB。
- **wav2vec2 目录不在 `shared_model_paths.yaml` 映射里** → `Wav2VecModelLoader: model not in []`。解法:把 `wav2vec2-chinese-base_fp16.safetensors` 复制到 ComfyUI **默认** `models/wav2vec2/`(默认目录会热更新,不用重启)。
- **VHS_VideoCombine 偶发写出「有 mdat、缺 moov」的残缺 mp4。** 它用 `subprocess.Popen` 流式喂帧给 ffmpeg,`proc.stdin.close()` 后没有显式 `proc.wait()`,依赖 `with` 块退出的隐式收尾;mp4 的 moov atom 在文件**末尾**写,收尾没完成时文件就残了(本地和 ComfyUI 端**都残**,不是下载截断;文件常正好停在 1.25MB 缓冲边界)。单独跑(无并发)常正常,全流程里(前面刚卸 H3 的 20G)易触发。filmkit 侧兜底:`run_graph` 下载后 `video.mp4_valid()` 完整解码校验,残缺自动重跑。
- **重跑残缺产物必须扰动 seed,否则命中 ComfyUI prompt 缓存秒回同一个坏文件。** ComfyUI 对完全相同的 graph(含 seed)会缓存结果(日志 `Prompt executed in 0.02 seconds`),直接「重跑」拿到的是上次的残片、白等 3 次。`run_graph` 重试时用 `_perturb_seed()` 给所有 `seed` 输入加偏移,让 graph hash 变化强制真采样。
- **口型输出时长由对白音频驱动,不是原镜头帧数。** 输入 90 帧(3.75s)的镜头,对白云 5.6s 就输出 140 帧(5.83s)。所以拼接/对白轨/字幕的时间轴必须用**实际探到的片段时长**(`probe_duration`),不能假设 = `length/fps`,否则人声溢出到下一镜的脸。`make_film.py` 里对白拆成「合成」(口型前跑,拿音频驱动嘴)+「排轨」(拼接前,用实际时长定位)。
- **口型阶段要接回原镜头的环境音。** 口型视频只有画面没声音,而 H3 的 gen 镜带立体声环境音(战鼓/风声)。`lips_shot` 跑完用 `_mux_video_audio` 把 gen 的音轨 copy 回口型视频(`-map 1:a:0?` 可选流),不然说话镜会「哑」。
- **480P 口型输出可接 SeedVR2 超分。** 管线顺序 gen→lip→up,口型片喂超分;24G 卡口型采样峰值 ~17G(lightx2v 4 步蒸馏 steps=4/cfg=1.0/shift=11.0 + block_swap=20 防 OOM)。
- **权重走 modelScope 国内源,比 HF 代理快约 25 倍。** URL 模式 `https://modelscope.cn/models/{owner}/{repo}/resolve/master/{path}`,302 跳 CDN 需跟随。InfiniteTalk 全套 32GB 约 18 分钟(同规格 HF 要 2.5 小时)。注意 HF 上会下到**缺 `_scaled_KJ` 后缀**的错文件,和 Kijai workflow 对不上 —— modelScope 的 Kijai 镜像仓库(`Kijai/WanVideo_comfy_fp8_scaled` 等)文件名才是 workflow 要的 `_scaled_KJ` 版。`scripts/download_infinitetalk_ms.py` 已固化清单。

## GPU(节点 144)

- **两张 4090**:GPU0 = "4090 D"(PCI 02:00.0,**Xid79 反复掉总线**,不稳);GPU1 = "4090"(PCI 84:00.0,稳)。
- **钉稳定卡**:`CUDA_DEVICE_ORDER=PCI_BUS_ID` + `CUDA_VISIBLE_DEVICES=1` → ComfyUI 只用稳定的 GPU1。
- **保护生产节点**:144 是忙碌的化学生产节点,用 `systemd-run --property=MemoryMax=48G` + 64G swap 兜底,别让 ComfyUI 把内存挤爆。
- **停服务血坑**:`systemctl stop` transient 单元后单元会消失,重启要重新 `systemd-run`(见 README)。

## 出片队列(serve)

- **worker 子进程的解释器必须带 pyyaml。** 队列把 `make_film.py` 当子进程跑,它 `import yaml`。默认 `python` 可能是个没装 pyyaml 的解释器(本机:3.13 没装,出片链路实际跑在 anaconda 3.12)——子进程一跑就 `No module named yaml` 失败,而且失败发生在出片开始前,容易被当成"任务出错"。`scheduler.pick_python()` 会优先用当前解释器、缺 pyyaml 时自动找候选(anaconda / 带 yaml 的 python)。起 serve 前确认 `python -c "import yaml"` 在那个解释器下能过。
- **同一个 ComfyUI 实例别并发跑两个出片任务。** 同一张卡的两个任务会同时占 20G 显存,互相踩 OOM。调度器硬规则:**同一 `--host` 最多 1 个任务并行**,不同 host 才能并行。所以"多实例并发"的前提是**真的有多台 ComfyUI(多卡/多机)**——单实例开 `--workers 2` 不会提速,只会让第二个任务排队。
- **cancel 一个 running 任务要走 worker 优雅终止。** 直接 `store.cancel` 只改状态,子进程还在烧。正确路径:`scheduler.cancel` → 让 worker 先 `client.interrupt()` 通知 ComfyUI 中断生成,再 `taskkill /F /T` 杀子进程树(Windows 上 `proc.terminate` 只杀直接进程,make_film 起出的 ffmpeg 会成孤儿)。返回类型必须是 **task dict 或 None**,不能返回 `store.cancel` 的 bool,否则 server 端 `dict(task)` 会 `'bool' object is not iterable` 500。
- **重启回收靠 make_film 的断点续跑兜底。** serve 重启时把 running 任务回收成 queued 重跑,本身不保证幂等——真正幂等的是 make_film 的"产物已存盘就跳过"。所以一个跑了一半的任务重跑,已完成的镜头不会重烧,只补剩下的。这也是为什么**别在队列层做镜头级断点**,留在 make_film 即可。
- **自动重试只兜瞬态故障,别把真 bug 也吞了。** ComfyUI 的 0xC0000005 拼接崩 / 口型缺 moov / 服务抖动都是"原样重跑即愈",队列的 `--max-attempts N`(默认 3)就是为这个兜底:失败且没到上限就 `requeue` 回队列让调度循环重派。关键细节:**requeue 前先从 `_active` 把槽位 pop 掉**,重派走正常排队(受"同实例 1 个"规则约束),否则会占着坑重派、把别的任务卡死;`attempts` 经 `claim()` 累加,到 `max_attempts` 才落 `failed`。真 bug(权重错 / 配置错)重试 N 次后照样 `failed`,不会无限烧——所以调大 `--max-attempts` 别当万能药,先确认失败是瞬态的。
- **日志/队列库放 `.filmkit_serve/`,已 .gitignore。** 别把它提交进库;清空间时整个目录可删(任务记录没了,但 films/ 的成片不受影响)。
- **显存感知调度:探空闲显存,不够不派。** 派发前 `system_stats` 探目标实例空闲显存,`任务峰值(budget 系数: H3 19.5 / 超分 20.3 / 口型 17 / LTX 按分辨率档)+ margin(默认 2G) > 空闲`就暂缓、下一轮再试;实例宕机(探不到)也暂缓,不空烧。两个易错点:①峰值估算**别依赖 make_film.py 的 DEFAULTS**(serve 不该耦合出片入口),缺键用显式兜底,解析不了按保守上限 24G 算(宁可暂缓)。②**给已有调度测试加默认开的门会静默挡掉它们**——`test_sched_rules`/`test_retry` 用假 host(`http://h:1`),`_vram_ok` 真探假 host → 连不上 → free=None → 不 spawn,并发/重试用例全挂且现象是"卡在 queued"。回归脚本里这些测并发/重试的 Scheduler 必须显式 `vram_check=False`,把显存门单独拆一个用例用 fake 显存值测。这次就是回归冒烟抓出来的。
