# 分镜配置指南

一部片子 = 一个 YAML 配置。改 `style` + `shots` 就能换题材,其余参数一般不用动。
参考模板:[`configs/chibi_redcliff.yaml`](../configs/chibi_redcliff.yaml)(火烧赤壁·猫)、
[`configs/caochuan_panda.yaml`](../configs/caochuan_panda.yaml)(草船借箭·熊猫,节奏版)。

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
