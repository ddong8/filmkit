# 分镜配置指南

一部片子 = 一个 YAML 配置。改 `style` + `shots` 就能换题材,其余参数一般不用动。
参考模板:[`configs/chibi_redcliff.yaml`](../configs/chibi_redcliff.yaml)(火烧赤壁·猫)、
[`configs/caochuan_panda.yaml`](../configs/caochuan_panda.yaml)(草船借箭·熊猫,节奏版)。

## 对白配音(TTS,本地,零 API key)

给分镜加 `dialogue` 就能让角色「开口说话」——台词用本地 **edge-tts** 合成(微软中文音色,全离线免费、不需 Comfy 账号),按整片时间轴排成一条人声轨,再按 **人声(1.0)> 原生音效(0.6)> BGM** 三层混进成片。

每镜 `dialogue` 写法:

```yaml
shots:
  - seed: 2000
    dialogue: "王朗: 孔明!当年我救你性命,你今日要杀我?"   # 冒号前是说话人
    # 或同镜多句(按顺序接龙):
    dialogue:
      - speaker: 王朗
        line: "孔明!当年我救你性命"
      - speaker: 诸葛亮
        line: "今日休怪我无情!"
```

- **角色音色**在配置 `voices` 里指定(edge-tts 音色名,`python -m edge_tts --list-voices` 可查):
  ```yaml
  voices:
    王朗: zh-CN-YunyangNeural     # 浑厚·新闻/老年感
    诸葛亮: zh-CN-YunjianNeural   # 激昂·青年
  ```
  不写就自动分配:无说话人→旁白男声,有说话人→默认女声。
- **时间轴**:每镜对白从镜头起点 +0.2s 开始,同镜多句逐句累加(句间 0.15s)。台词比镜头长会自然溢出到下一镜。
- **字幕**:某镜没写 `subtitle` 时,自动用它的对白当字幕(说话人:台词),长句按标点自动折行(单行超 16 字才断)。想要更短/改写字幕,显式写 `subtitle` 即优先。
- 想换更强的中文 TTS(CosyVoice / GPT-SoVITS 等本地开源模型)可替换 `build_dialogue_track` 里的合成函数,接口不变。

### 口型对齐(本机限制)

本机 ComfyUI 的口型节点 `KlingLipSyncAudioToVideoNode` 走**云端**(Comfy Org 账号/积分),没有本地权重,所以「嘴型跟着台词动」目前做不了。当前方案是**配音 + 三层混音**,画面里人物不严格对口型——漫剧里用特写/侧面/反应镜回避正面嘴部,观感够用。要真对口型需:装本地口型自定义节点(如 LatentSync),或开通 Comfy Org 用云端 Kling。

## 角色参考图(锁脸,解决「每镜变脸」)

同一角色在多个镜头里长相漂移,是纯文生视频的通病。给 H3 接**角色定妆图**就能锁住形象——参考图在每一步采样都作为 token 参与,角色跨镜头保持一致。

配置里加 `reference_images`(只支持 `engine: h3`):

```yaml
reference_images:
  - path: references/zhuge.png      # 相对配置文件目录
    label: 诸葛亮(可选,仅日志显示)
  - path: references/caocao.png
```

每镜 prompt 里用 **`<Picture N>`** 引用第 N 张参考图(N 从 1 起),明确告诉模型「画面里的这个人/动物要长得像它」:

```yaml
shots:
  - seed: 1000
    prompt: "Medium shot: the white tiger-cat general from <Picture 1>, in red armor, stands at the prow... He must look exactly like the reference."
  - seed: 1001
    prompt: "Close-up: <Picture 2> the black cat Cao Cao turns around, wide-eyed."
```

要点:
- 参考图放**正面全身定妆照**效果最好(脸 + 服饰特征都清楚);多角色就放多张,各用各的 `<Picture N>`。
- 参考图会被缩放到生成画幅面积(`ref_image_size: match`,默认);要最高保真可设 `max`(2048 短边,但每步都带,采样更慢)。
- 参考图会一次性上传到 ComfyUI input 目录,所有镜头复用。
- LTX-2.5 的参考图路线不同(走 `LTXVImgToVideo` 图生视频),暂不支持 `reference_images`。

## 首尾帧衔接(link_frames,解决「镜头之间跳画面」)

同一场景跨镜头时,每镜都是独立文生视频,画面之间会"跳"。开 `link_frames` 后,脚本在每镜**生成完**从该片抽最后一帧、上传 ComfyUI,再喂给**下一镜**当 `first_frame`——下一镜从上一镜的结束画面开始,镜头之间就接上了。

```yaml
link_frames: true          # 全局开关,只支持 engine: h3
```

要点:
- 只对**同场景、同机位连续**的镜头有意义(旅人上桥 → 旅人驻足)。换场景的镜头之间别指望它硬接。
- 下一镜 prompt 最好写明"Continuing seamlessly from the previous shot…"帮模型接住画面。
- 每镜尾帧存到 `films/<title>/video/<title>_shotNN_lastframe.png`,可在 ComfyUI input 里看到。
- 断点续跑也衔接:已有产物被跳过时,脚本照样从它的 gen 抽尾帧传给下一镜。
- 与 `reference_images` 同时开时**参考图优先**,首尾帧衔接自动禁用(脚本会打印提示)。
- LTX-2.5 没有 `first_frame` 输入,`link_frames` 对它无效。

## 全局参数

| 键 | 说明 | 建议 |
|---|---|---|
| `title` | 成片名 → `films/<title>/<title>_final.mp4` | 英文/拼音,无空格 |
| `diffusion` | 扩散权重 | `pruned_int8`(稳/推荐) \| `int8`(更高精但吃显存,易 OOM) |
| `encoder` | 文本编码器 | `nvfp4`(省显存/推荐) \| `int8`(高精,+16G) |
| `width` / `height` | 分辨率 | `1344`×`768`(H3 本地原生上限;24G 卡实测也扛得住) |
| `length` | 全局默认帧数 | 见下方「帧数」;每镜可覆盖 |
| `fps` | 帧率 | `24` |
| `steps` | 采样步数 | `30`(精) / `20`(快,demo,超分补细节) |
| `sampler` / `scheduler` | 采样器 | `res_multistep` / `simple` |
| `upscale` | 是否超分 | `true`;`false` 等价于 `--no-upscale` |
| `upscale_model` | SeedVR2 权重 | `7b_int8`(最优) \| `3b_int8`(省显存) \| `7b_sharp_int8`(更锐) |
| `upscale_res` | 超分目标短边 | `1080` / `1440` / `2160` |
| `color_correction` | 与原片对色 | `lab`(最忠实) \| `wavelet` \| `adain` \| `none` |
| `frames_per_chunk` | 时序分块大小(4n+1) | 不写=auto 按显存估;OOM 就 `21`/`13`/`9` |
| `bgm` | 背景乐文件路径 | 留空则无 BGM |
| `audio_mode` | 音轨 | `mix`(原生音效+BGM) \| `native` \| `bgm` \| `none` |
| `bgm_volume` | 混音时 BGM 音量 | `0.35`(原生音效保持 1.0) |
| `subtitle_style` | ASS force_style | 不写就按平台自动选中文字体 |

> 权重名写「友好名」即可 —— 脚本会问 ComfyUI 实际装了哪些文件再对上,指定的没装就自动退到同族的另一个并打印提示。所以同一份配置在不同机器上都能跑。

## 帧数(重要)

有效帧数必须落在 **`17k+5` 网格**上(脚本 `snap_len()` 会自动就近取整):

| 帧数 | 时长(24fps) | 用途 |
|---|---|---|
| 90 | 3.75s | 动作/快切镜 |
| 124 | 5.17s | 中段镜 |
| 158 | 6.6s | 对话/氛围/收尾长镜 |

> ⚠ **上限:1344×768 生成最多约 158 帧(48G 实测);192 帧会 OOM。**
> 24G 卡实测 124 帧稳(采样时余 ~4.3G),再往上没试过。
> 要更长的镜头,只能降分辨率或分段生成。

## 分镜(shots)

每镜四个字段:

```yaml
shots:
  - seed: 1000                 # 随机种子(固定=可复现;换数字=换一版)
    length: 158                # (可选)单独设帧数覆盖全局 → 做「节奏版」长短错落
    subtitle: "建安十三年 赤壁夜\n曹军战船 铁索连环"   # 中文字幕,\n 换行
    prompt: "Aerial wide shot slowly pushing in: ..."  # 英文提示词(见下)
```

### 英文 prompt 怎么写

- **`style` 前缀**会自动加在每镜最前,锁死画风+题材(角色是什么动物、朝代服饰、镜头质感、色调)。所以每镜 prompt 只写**这一镜的内容**。
- 一句里带上:**镜头运动**(Aerial wide shot pushing in / Low-angle orbiting / handheld shaky…)+ **主体动作** + **环境光雾** + **`Audio:` 音效**(H3 会生成原生立体声,写清声音能显著提升临场感)。
- 例:`"Low-angle medium orbiting shot: atop an altar a white cat Zhuge Liang raises a feather fan into a gale, sleeves whipping, storm clouds churning. Audio: howling wind, ritual bells, low chanting."`

### 节奏版

想要「长镜铺陈 + 短镜爆发」的节奏,就给各镜设不同 `length`:
开场/对话/氛围/收尾用 158,中段用 124,动作/快切用 90。字幕时间轴由脚本按各镜实际时长自动累计。
