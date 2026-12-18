# 单片制片脚本目录

新剧请统一按数据声明方式编写，并交由公共制片引擎 [production.py](../../filmkit/production.py) 驱动（已内置多角色双脸查验、表演自然度均衡选片、跨镜声纹一致性门禁、防篡改剧情确认标记与一键 1080P 防油超分）：

```bash
python -m filmkit.production scripts/productions/render_auction_reveal_h3.py preflight
python -m filmkit.production scripts/productions/render_auction_reveal_h3.py render
python -m filmkit.production scripts/productions/render_auction_reveal_h3.py master
python -m filmkit.production scripts/productions/render_auction_reveal_h3.py confirm
python -m filmkit.production scripts/productions/render_auction_reveal_h3.py upscale
```

## 脚本清单

1) 已接入统一引擎 `filmkit.production`：
   - `render_auction_reveal_h3.py`：《三千万的局，她当场揭穿》（4 角色 9 镜正反打与双人同框）
2) 历史归档脚本（共享凭据与 MinIO 上传已收口至 `filmkit.production`，保留以备复现历史剧集）：
   - `render_benefactor_interview_h3.py`：《保洁简历里的恩人》
   - `render_mom_voice_100_h3.py` / `render_mom_voice_100_ep02_h3.py`：《妈妈的第100条语音》第 1~2 集
   - `render_signing_pen_trap_h3.py`：《签字笔里的录音》
   - `render_summit_table80_omni.py`、`render_rainy_night_15s.py`、`render_su_dongpo_*.py`、`gen_su_dongpo_*.py`
