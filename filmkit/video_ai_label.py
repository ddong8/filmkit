"""成片画面 AI 生成提示标识（《微短剧发展管理办法》2026-09-01 施行：AI 生成的微短剧每集须在明显位置加提示标识）。

统一负责四件事，所有成片出口共用：
  1) 配置：默认开启、默认文案「AI生成」，制片脚本 AI_LABEL / AI_LABEL_TEXT、CLI yaml ai_label / ai_label_text、
     演播台设置 ai_label / ai_label_text、环境变量 FILMKIT_AI_LABEL=0 / FILMKIT_AI_LABEL_TEXT 均可改；
  2) 滤镜：返回能直接拼进现有 -vf / -filter_complex 的滤镜图片段，和字幕、调色母带同一次编码完成，不额外多一次有损转码；
  3) 元数据：成片旁写 <成片名>.ai_label.json，记录文案、位置、标识框像素坐标、字体；
  4) 自检：用同参数在灰底上渲染出标识字形掩码，抽帧比较「字形像素」与「标识底板像素」亮度差，缺失即判失败。

位置取右上角安全区（竖屏 9:16）：
  * 顶部 0~10% 是抖音/视频号/快手的状态栏、顶栏 Tab 与搜索按钮，标识上沿放在 11.5% 处，不被顶栏盖住；
  * 右侧互动按钮列（头像/点赞/评论/收藏/分享）大致在 45%~85% 高度，标识只占 11.5%~15% 高度，与按钮列完全错开；
  * 底部 20% 是平台标题文案、进度条与本片对白字幕区，右上角离字幕最远，互不遮挡；
  * 右边距 5% 宽度，避开曲面屏/圆角裁切。横屏改为顶部 6%、右边距 3.5%。
"""
from __future__ import annotations

import glob
import json
import os
import platform
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from typing import Any

AI_LABEL_DEFAULT_TEXT = "AI生成"
AI_LABEL_POSITION = "top_right"
AI_LABEL_SIDECAR_SUFFIX = ".ai_label.json"
AI_LABEL_REGULATION = "《微短剧发展管理办法》（国家广播电视总局，2026-09-01 施行）：AI 生成微短剧每集明显位置添加提示标识"
AI_LABEL_STYLES = ("rounded", "outline")
AI_LABEL_MIN_CONTRAST = 38.0     # 字形像素比标识底板平均亮出的灰阶，低于它视为该帧没有标识
AI_LABEL_MIN_TEXT_HIT = 0.55     # 字形像素中明显亮于底板的比例
_OFF_WORDS = frozenset({"0", "false", "off", "no", "none", "disable", "disabled", "关", "关闭"})
_ON_WORDS = frozenset({"1", "true", "on", "yes", "enable", "enabled", "开", "开启"})
# drawtext / 滤镜图里有特殊含义的半角符号，统一换成全角，文案里写什么画面上就是什么，也不会把滤镜图截断
_TEXT_FULLWIDTH = str.maketrans({
    ":": "：", "'": "’", "\\": "＼", "%": "％", ",": "，", ";": "；",
    "[": "【", "]": "】", "=": "＝", "\n": " ", "\r": " ", "\t": " ",
})


def sanitize_ai_label_text(text: Any) -> str:
    s = str(text or "").translate(_TEXT_FULLWIDTH).strip()
    s = " ".join(s.split())
    return s[:16] or AI_LABEL_DEFAULT_TEXT


def resolve_ai_label_config(value: Any = None, *, text: Any = None, style: Any = None) -> dict[str, Any]:
    """把各入口的开关/文案统一成 {"enabled", "text", "style", "position"}。

    value: None（取环境变量，默认开启）| bool | 字符串（开关词或直接当文案）| dict（enabled/text/style）。
    """
    enabled = True
    label_text: Any = None
    label_style: Any = None
    env = os.environ.get("FILMKIT_AI_LABEL")
    if env is not None and env.strip().lower() in _OFF_WORDS:
        enabled = False
    if isinstance(value, dict):
        if "enabled" in value:
            enabled = _as_bool(value.get("enabled"), True)
        label_text = value.get("text")
        label_style = value.get("style")
    elif isinstance(value, bool):
        enabled = value
    elif isinstance(value, str):
        v = value.strip()
        if v.lower() in _OFF_WORDS:
            enabled = False
        elif v.lower() in _ON_WORDS or not v:
            enabled = True
        else:
            enabled, label_text = True, v
    elif value is not None:
        enabled = bool(value)
    if text not in (None, ""):
        label_text = text
    if style not in (None, ""):
        label_style = style
    label_text = sanitize_ai_label_text(label_text or os.environ.get("FILMKIT_AI_LABEL_TEXT") or AI_LABEL_DEFAULT_TEXT)
    label_style = str(label_style or os.environ.get("FILMKIT_AI_LABEL_STYLE") or "rounded").strip().lower()
    if label_style not in AI_LABEL_STYLES:
        label_style = "rounded"
    return {"enabled": bool(enabled), "text": label_text, "style": label_style, "position": AI_LABEL_POSITION}


def _as_bool(v: Any, default: bool) -> bool:
    if isinstance(v, bool):
        return v
    if v is None:
        return default
    s = str(v).strip().lower()
    if s in _OFF_WORDS:
        return False
    if s in _ON_WORDS:
        return True
    return default


# ---------------------------------------------------------------- 字体

# (字体族名, 候选文件 glob, TTC 里该族名常规体的面索引)。macOS 苹方在 AssetsV2 资源目录里，路径带哈希，只能 glob。
_FONT_CANDIDATES: dict[str, list[tuple[str, tuple[str, ...], int]]] = {
    "Darwin": [
        ("PingFang SC", (
            "/System/Library/AssetsV2/com_apple_MobileAsset_Font*/*.asset/AssetData/PingFang.ttc",
            "/System/Library/Fonts/PingFang.ttc",
            "/Library/Fonts/PingFang.ttc",
            os.path.expanduser("~/Library/Fonts/PingFang*.tt[cf]"),
        ), 3),
        ("Hiragino Sans GB", ("/System/Library/Fonts/Hiragino Sans GB.ttc",), 0),
        ("STHeiti", ("/System/Library/Fonts/STHeiti Medium.ttc", "/System/Library/Fonts/STHeiti Light.ttc"), 0),
        ("Arial Unicode MS", ("/Library/Fonts/Arial Unicode.ttf", "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"), 0),
    ],
    "Linux": [
        ("Noto Sans CJK SC", (
            "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Medium.otf",
            "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
            "/usr/share/fonts/noto-cjk/NotoSansCJKsc-Regular.otf",
            "/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Medium.ttc",
            "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
            "/usr/share/fonts/noto/NotoSansCJK-Regular.ttc",
        ), 2),
        ("WenQuanYi Micro Hei", ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/wqy-microhei/wqy-microhei.ttc"), 0),
        ("WenQuanYi Zen Hei", ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc"), 0),
        ("Droid Sans Fallback", ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",), 0),
    ],
    "Windows": [
        ("Microsoft YaHei", ("C:/Windows/Fonts/msyh.ttc",), 0),
        ("SimHei", ("C:/Windows/Fonts/simhei.ttf",), 0),
    ],
}


def _ttc_face_index(path: str, family: str, fallback: int) -> int:
    """TTC 里按族名找常规体面索引（Pillow 可用时实测，否则用已知索引）。单字体文件恒为 0。"""
    if not path.lower().endswith(".ttc"):
        return 0
    try:
        from PIL import ImageFont

        regular_idx = None
        for idx in range(48):
            try:
                fam, sty = ImageFont.truetype(path, 12, index=idx).getname()
            except OSError:
                break
            if str(fam).strip().lower() == family.lower():
                if str(sty).strip().lower() in ("regular", "w3", "normal", "medium"):
                    return idx
                regular_idx = idx if regular_idx is None else regular_idx
        if regular_idx is not None:
            return regular_idx
    except Exception:
        pass
    return int(fallback)


@lru_cache(maxsize=8)
def _drawtext_has_fontconfig(ffmpeg: str) -> bool:
    try:
        out = subprocess.run([ffmpeg, "-hide_banner", "-h", "filter=drawtext"], capture_output=True,
                             text=True, errors="replace", timeout=10).stdout or ""
    except Exception:
        return False
    return "\n   font " in out or " font              <string>" in out


@lru_cache(maxsize=8)
def _fc_match(family: str) -> tuple[str, int] | None:
    fc = shutil.which("fc-match")
    if not fc:
        return None
    try:
        out = subprocess.run([fc, "-f", "%{file}|%{index}", family], capture_output=True, text=True,
                             errors="replace", timeout=10).stdout.strip()
        fpath, _, idx = out.partition("|")
        return (fpath, int(idx or 0)) if fpath else None
    except Exception:
        return None


@lru_cache(maxsize=16)
def resolve_ai_label_font(ffmpeg: str | None = None, system: str | None = None) -> dict[str, Any]:
    """按系统字体规范探测显式字体文件：macOS 苹方 PingFang SC，Linux 容器 Noto Sans CJK SC，Windows 微软雅黑。

    返回 {"family", "fontfile", "face_index", "drawtext"}。drawtext 字段是直接拼进滤镜的字体参数：
    单字体文件或 TTC 首个面就是目标族时用 fontfile= 显式路径；目标族在 TTC 后面的面（苹方 SC 在第 3 面、
    Noto CJK SC 在第 2 面）而 drawtext 只能读首个面，就在 ffmpeg 带 fontconfig 且 fc-match 指向同一文件时
    改用 font= 族名让 fontconfig 选对面，避免苹方港版/思源日版字形；都不满足时仍用 fontfile（首个面也是中文字体，不会乱码）。
    """
    env_file = os.environ.get("FILMKIT_AI_LABEL_FONTFILE", "").strip()
    if env_file and Path(env_file).is_file():
        return {"family": Path(env_file).stem, "fontfile": env_file, "face_index": 0,
                "drawtext": f"fontfile='{_escape_quoted(env_file)}'", "source": "env"}
    sys_name = system or platform.system()
    for family, patterns, known_idx in _FONT_CANDIDATES.get(sys_name, []) + (
        _FONT_CANDIDATES["Linux"] if sys_name not in _FONT_CANDIDATES else []
    ):
        for pat in patterns:
            hits = sorted(glob.glob(pat)) if any(ch in pat for ch in "*?[") else ([pat] if Path(pat).is_file() else [])
            for fpath in hits:
                if not Path(fpath).is_file():
                    continue
                face = _ttc_face_index(fpath, family, known_idx)
                dt = f"fontfile='{_escape_quoted(fpath)}'"
                if face != 0 and ffmpeg and _drawtext_has_fontconfig(str(ffmpeg)):
                    fcm = _fc_match(family)
                    if fcm and Path(fcm[0]).resolve() == Path(fpath).resolve():
                        dt = f"font='{_escape_quoted(family)}'"
                return {"family": family, "fontfile": fpath, "face_index": face, "drawtext": dt, "source": "probe"}
    # 候选都不在：让 fontconfig 按中文语言挑一个（仍给出显式文件路径），保证不出豆腐块
    fcm = _fc_match(":lang=zh-cn")
    if fcm and Path(fcm[0]).is_file():
        return {"family": Path(fcm[0]).stem, "fontfile": fcm[0], "face_index": fcm[1],
                "drawtext": f"fontfile='{_escape_quoted(fcm[0])}'", "source": "fc-match"}
    fam = {"Darwin": "PingFang SC", "Windows": "Microsoft YaHei"}.get(sys_name, "Noto Sans CJK SC")
    return {"family": fam, "fontfile": "", "face_index": 0, "drawtext": f"font='{fam}'", "source": "fontconfig-name"}


def _escape_quoted(s: str) -> str:
    """滤镜参数单引号内的值：引号内滤镜图层原样保留，选项层还会解析 \\ 与 :，所以只转义这两个，单引号直接去掉。"""
    return str(s).replace("\\", "/").replace("'", "").replace(":", "\\:")


# ---------------------------------------------------------------- 几何与滤镜

def _even(v: float) -> int:
    return max(0, int(round(v / 2.0)) * 2)


def _measure_text_width(text: str, font: dict[str, Any], size: int) -> float:
    fpath = font.get("fontfile") or ""
    if fpath:
        try:
            from PIL import ImageFont

            return float(ImageFont.truetype(fpath, size, index=int(font.get("face_index") or 0)).getlength(text))
        except Exception:
            pass
    return sum(size * (1.0 if ord(ch) > 0x2E7F else 0.62) for ch in text)


def ai_label_geometry(width: int, height: int, text: str = AI_LABEL_DEFAULT_TEXT,
                      font: dict[str, Any] | None = None) -> dict[str, int]:
    """标识框在画面里的像素位置。字号按短边 3.4% 自适应：768x1344 约 26px、1080x1920 约 37px（手机上约 13pt）。"""
    w, h = int(width), int(height)
    portrait = h >= w
    short = min(w, h)
    fs = max(14, int(round(short * 0.034)))
    pad_x = max(6, int(round(fs * 0.62)))
    pad_y = max(4, int(round(fs * 0.38)))
    tw = _measure_text_width(text, font or {}, fs)
    bw = _even(tw + 2 * pad_x)
    bh = _even(fs * 1.06 + 2 * pad_y)
    margin_x = w * (0.05 if portrait else 0.035)
    top = h * (0.115 if portrait else 0.06)
    x = _even(max(0.0, w - margin_x - bw))
    y = _even(top)
    radius = max(3, int(round(bh * 0.30)))
    return {"x": x, "y": y, "w": bw, "h": bh, "font_size": fs, "radius": radius, "width": w, "height": h}


def ai_label_filter(
    width: int,
    height: int,
    *,
    label: Any = None,
    src: str = "[in]",
    dst: str = "[out]",
    pre: str = "",
    ffmpeg: str | None = None,
) -> tuple[str | None, dict[str, Any]]:
    """返回 (滤镜图片段, 元数据)。片段形如 `{src}{pre}[ail_base];…;[ail_base][ail_box]overlay…,drawtext…{dst}`。

    * `-vf` 用默认 src=[in] / dst=[out]，pre 填原来的整条视频滤镜（调色/字幕/淡出），一次编码完成；
    * `-filter_complex` 里传上游输出标签和新的输出标签即可。
    标识关闭时返回 (None, 元数据)。
    """
    cfg = resolve_ai_label_config(label) if not (isinstance(label, dict) and "position" in label) else label
    font = resolve_ai_label_font(str(ffmpeg) if ffmpeg else None)
    geo = ai_label_geometry(width, height, cfg["text"], font)
    meta = build_ai_label_meta(cfg, geo, font)
    if not cfg["enabled"]:
        return None, meta
    x, y, bw, bh, fs, r = geo["x"], geo["y"], geo["w"], geo["h"], geo["font_size"], geo["radius"]
    head = f"{src}{pre or 'null'}"
    shadow_y = max(1, fs // 18)
    text_args = (
        f"drawtext={font['drawtext']}:text='{cfg['text']}':expansion=none:fontsize={fs}"
        f":fontcolor=white@0.96:shadowcolor=black@0.38:shadowx=0:shadowy={shadow_y}"
        f":x={x}+({bw}-text_w)/2:y={y}+({bh}-text_h)/2"
    )
    if cfg["style"] == "outline":
        graph = f"{head},{text_args}:borderw={max(2, fs // 12)}:bordercolor=black@0.78{dst}"
        return graph, meta
    cx, cy, hx, hy = (bw - 1) / 2.0, (bh - 1) / 2.0, bw / 2.0 - r, bh / 2.0 - r
    # 抗锯齿圆角：像素到圆角矩形的距离 d，alpha = A * clip(r + 0.5 - d, 0, 1)
    alpha = (
        f"140*clip({r}+0.5-hypot(max(0\\,abs(X-{cx:.1f})-{hx:.1f})\\,max(0\\,abs(Y-{cy:.1f})-{hy:.1f}))\\,0\\,1)"
    )
    graph = (
        f"{head}[ail_base];"
        f"color=c=black@0:s={bw}x{bh}:r=25,format=yuva420p,geq=lum='26':cb='128':cr='128':a='{alpha}'[ail_box];"
        f"[ail_base][ail_box]overlay=x={x}:y={y}:shortest=1:format=auto,{text_args}{dst}"
    )
    return graph, meta


def build_ai_label_meta(cfg: dict[str, Any], geo: dict[str, int], font: dict[str, Any]) -> dict[str, Any]:
    return {
        "version": 1,
        "enabled": bool(cfg["enabled"]),
        "text": cfg["text"],
        "position": cfg.get("position") or AI_LABEL_POSITION,
        "style": cfg["style"],
        "box": {"x": geo["x"], "y": geo["y"], "w": geo["w"], "h": geo["h"]},
        "font_size": geo["font_size"],
        "resolution": [geo["width"], geo["height"]],
        "font": {"family": font.get("family"), "fontfile": font.get("fontfile"), "face_index": font.get("face_index")},
        "regulation": AI_LABEL_REGULATION,
    }


# ---------------------------------------------------------------- 元数据

def ai_label_sidecar_path(mp4: str | Path) -> Path:
    p = Path(mp4)
    return p.with_name(p.stem + AI_LABEL_SIDECAR_SUFFIX)


def write_ai_label_sidecar(mp4: str | Path, meta: dict[str, Any]) -> Path:
    side = ai_label_sidecar_path(mp4)
    tmp = side.with_name(side.name + ".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(side)
    return side


def read_ai_label_sidecar(mp4: str | Path) -> dict[str, Any] | None:
    side = ai_label_sidecar_path(mp4)
    if not side.is_file():
        return None
    try:
        data = json.loads(side.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def propagate_ai_label_sidecar(src_mp4: str | Path, dst_mp4: str | Path, *, move: bool = False) -> Path | None:
    """成片改名/复制时带上标识元数据；源没有元数据时删掉目标旁的旧元数据，避免新片沿用旧片的记录。"""
    src_side, dst_side = ai_label_sidecar_path(src_mp4), ai_label_sidecar_path(dst_mp4)
    if src_side.resolve() == dst_side.resolve():
        return dst_side if dst_side.is_file() else None
    if not src_side.is_file():
        dst_side.unlink(missing_ok=True)
        return None
    dst_side.parent.mkdir(parents=True, exist_ok=True)
    if move:
        src_side.replace(dst_side)
    else:
        shutil.copy2(src_side, dst_side)
    return dst_side


# ---------------------------------------------------------------- 自检

def _ffmpeg_gray(ffmpeg: str, args: list[str], w: int, h: int, timeout: float = 60.0):
    import numpy as np

    proc = subprocess.run([str(ffmpeg), "-hide_banner", "-v", "error", *args, "-frames:v", "1",
                           "-f", "rawvideo", "-pix_fmt", "gray", "pipe:1"], capture_output=True, timeout=timeout)
    data = proc.stdout or b""
    if proc.returncode != 0 or len(data) < w * h:
        return None
    return np.frombuffer(data[: w * h], dtype=np.uint8).reshape(h, w).astype(np.float32)


def render_ai_label_mask(meta: dict[str, Any], ffmpeg: str):
    """在 50% 灰底上按元数据渲染一帧标识，返回标识框区域的灰度图（字形≈白、底板更暗、圆角外保持灰）。"""
    w, h = (int(v) for v in meta["resolution"])
    cfg = {"enabled": True, "text": meta.get("text") or AI_LABEL_DEFAULT_TEXT,
           "style": meta.get("style") or "rounded", "position": meta.get("position") or AI_LABEL_POSITION}
    graph, _ = ai_label_filter(w, h, label=cfg, ffmpeg=ffmpeg)
    if not graph:
        return None
    full = _ffmpeg_gray(ffmpeg, ["-f", "lavfi", "-i", f"color=c=0x808080:s={w}x{h}:r=1:d=1", "-vf", graph], w, h)
    if full is None:
        return None
    b = meta["box"]
    return full[b["y"]: b["y"] + b["h"], b["x"]: b["x"] + b["w"]]


def _mask_sets(mask):
    import cv2
    import numpy as np

    peak = float(mask.max())
    floor = float(mask.min())
    text = mask >= max(floor + 60.0, peak - 0.12 * (peak - floor))
    halo = cv2.dilate(text.astype(np.uint8), np.ones((3, 3), np.uint8), iterations=2).astype(bool)
    rest = mask[~halo & (mask < (floor + peak) / 2.0)]
    if rest.size == 0:
        return text, np.zeros_like(text)
    # 底板是标识框里占比最大的平坦色块（圆角外的原画面灰、字形阴影都只占少数），取中位数作底板亮度
    level = float(np.median(rest))
    base = (np.abs(mask - level) <= 12.0) & ~halo
    return text, base


def detect_ai_label(
    video: str | Path,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    *,
    meta: dict[str, Any] | None = None,
    samples: int = 3,
) -> dict[str, Any]:
    """抽帧校验右上角是否有 AI 标识。

    不做 OCR：按元数据（缺省按当前分辨率的默认标识）在灰底上渲染出精确字形掩码，再在成片 3 个时间点抽同一区域，
    要求「字形像素均值 − 底板像素均值」≥ 38 灰阶，且 55% 以上字形像素明显亮于底板。自然画面在这组细笔画形状上
    不会恰好形成稳定的亮暗差，纯色/无标识画面差值≈0。
    """
    from filmkit import video as vid

    ff = ffmpeg or vid.find_ffmpeg(None)
    fp = ffprobe or vid.find_ffprobe(ff)
    result: dict[str, Any] = {"present": False, "frames": [], "reason": ""}
    vw, vh = vid.probe_resolution(video, ff, fp)
    if vw <= 0 or vh <= 0:
        result["reason"] = "读不到视频分辨率"
        result["unknown"] = True
        return result
    if meta is None:
        meta = read_ai_label_sidecar(video)
    if meta is None or not meta.get("box") or not meta.get("resolution"):
        cfg = resolve_ai_label_config(True, text=(meta or {}).get("text"))
        font = resolve_ai_label_font(str(ff))
        meta = build_ai_label_meta(cfg, ai_label_geometry(vw, vh, cfg["text"], font), font)
    result["meta"] = meta
    mask = render_ai_label_mask(meta, ff)
    if mask is None:
        result["reason"] = "标识掩码渲染失败（ffmpeg 缺 drawtext/geq？）"
        result["unknown"] = True
        return result
    mw, mh = (int(v) for v in meta["resolution"])
    sx, sy = vw / float(mw), vh / float(mh)
    b = meta["box"]
    cx, cy = _even(b["x"] * sx), _even(b["y"] * sy)
    cw = max(8, min(vw - cx, int(round(b["w"] * sx))))
    ch = max(8, min(vh - cy, int(round(b["h"] * sy))))
    if (cw, ch) != mask.shape[::-1]:
        import cv2

        mask = cv2.resize(mask, (cw, ch), interpolation=cv2.INTER_AREA)
    text, base = _mask_sets(mask)
    if int(text.sum()) < 12 or int(base.sum()) < 12:
        result["reason"] = "标识掩码像素过少"
        return result
    dur = float(vid.probe_duration(video, ff, fp) or 0.0)
    n = max(1, int(samples))
    times = [dur * (i + 1) / (n + 1) for i in range(n)] if dur > 0.3 else [0.0]
    hits = 0
    for t in times:
        frame = _ffmpeg_gray(ff, ["-ss", f"{t:.3f}", "-i", str(video), "-vf", f"crop={cw}:{ch}:{cx}:{cy}"], cw, ch)
        if frame is None:
            result["frames"].append({"t": round(t, 3), "ok": False, "error": "抽帧失败"})
            continue
        t_mean = float(frame[text].mean())
        b_mean = float(frame[base].mean())
        hit_ratio = float((frame[text] > b_mean + 25.0).mean())
        ok = (t_mean - b_mean) >= AI_LABEL_MIN_CONTRAST and hit_ratio >= AI_LABEL_MIN_TEXT_HIT
        hits += int(ok)
        result["frames"].append({"t": round(t, 3), "ok": ok, "contrast": round(t_mean - b_mean, 1),
                                 "text_hit": round(hit_ratio, 3)})
    result["present"] = hits == len(times)
    result["hits"] = hits
    result["checked"] = len(times)
    result["region"] = {"x": cx, "y": cy, "w": cw, "h": ch}
    if not result["present"]:
        result["reason"] = f"{len(times)} 个抽样帧中只有 {hits} 帧检出标识"
    return result


def check_ai_label(
    video: str | Path,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    *,
    require: bool | None = None,
    strict_without_sidecar: bool = False,
) -> tuple[list[str], list[str], dict[str, Any]]:
    """成片自检用：返回 (errors, warnings, 详情)。

    require=True 必须有标识；False 跳过；None 按成片旁元数据决定（记录为开启就必须检出，记录为关闭只给 warning），
    没有元数据时 strict_without_sidecar=True 按必须处理（`make_film.py verify` 单查），否则只给 warning。
    """
    errors: list[str] = []
    warnings: list[str] = []
    side = read_ai_label_sidecar(video)
    if require is False:
        return errors, warnings, {"skipped": True}
    if require is None:
        if side is not None and not side.get("enabled", True):
            warnings.append("本片按配置关闭了画面 AI 生成标识（AI_LABEL=False），发布到国内平台前须确认合规")
            return errors, warnings, {"skipped": True, "meta": side}
        must = side is not None or strict_without_sidecar
    else:
        must = True
    det = detect_ai_label(video, ffmpeg, ffprobe, meta=side if (side and side.get("enabled", True)) else None)
    if det.get("present"):
        return errors, warnings, det
    msg = (f"画面缺少 AI 生成提示标识（右上角「{(det.get('meta') or {}).get('text') or AI_LABEL_DEFAULT_TEXT}」）："
           f"{det.get('reason') or '未检出'}——《微短剧发展管理办法》要求每集明显位置添加，不得交付")
    (errors if must else warnings).append(msg)
    return errors, warnings, det


# ---------------------------------------------------------------- 已编码成片的补标

def ai_label_needed(
    src: str | Path,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    *,
    label: Any = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """已编码成片还需不需要补标识：需要时返回要叠加的标识配置，不需要（已有/按配置关闭/读不出画面无法判断）返回 None。

    meta: 画面来自另一部成片（如出海译制的对口型拼接片）时传原成片的标识记录，按原记录的文案与位置检测。
    """
    cfg = resolve_ai_label_config(label)
    side = meta if meta is not None else read_ai_label_sidecar(src)
    if not cfg["enabled"] or (side is not None and not side.get("enabled", True)):
        return None
    try:
        det = detect_ai_label(src, ffmpeg, ffprobe, meta=side)
    except Exception:
        return None
    # 已有标识不叠第二个；读不出画面（非视频/滤镜缺失）时无法判断，也不擅自加
    if det.get("present") or det.get("unknown"):
        return None
    if side and side.get("text"):
        cfg = dict(cfg, text=sanitize_ai_label_text(side["text"]))
    return cfg


def ai_label_vf_for_reencode(
    src: str | Path,
    out_w: int,
    out_h: int,
    *,
    base_vf: str | None = None,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    label: Any = None,
    meta: dict[str, Any] | None = None,
) -> tuple[str | None, dict[str, Any] | None]:
    """二次转码出口（在线观看版、HLS、合集、出海译制）用：源片已有标识（或按配置明确关闭）原样返回 (base_vf, None)；
    源片缺标识（历史成片）时把标识并进同一次转码，返回 (新 -vf 滤镜图, 元数据)。"""
    cfg = ai_label_needed(src, ffmpeg, ffprobe, label=label, meta=meta)
    if cfg is None:
        return base_vf, None
    graph, meta = ai_label_filter(int(out_w), int(out_h), label=cfg, pre=base_vf or "", ffmpeg=ffmpeg)
    return graph, meta


def apply_ai_label(
    ffmpeg: str,
    src: str | Path,
    dst: str | Path,
    *,
    label: Any = None,
    crf: int = 18,
    preset: str = "medium",
    ffprobe: str | None = None,
) -> Path:
    """给一部已编码的成片补标识（历史成片补救/截图核对用）：画面重编码一次，音轨直拷，写元数据。"""
    from filmkit import video as vid

    src_p, dst_p = Path(src), Path(dst)
    w, h = vid.probe_resolution(src_p, ffmpeg, ffprobe or vid.find_ffprobe(ffmpeg))
    graph, meta = ai_label_filter(w, h, label=label, ffmpeg=ffmpeg)
    dst_p.parent.mkdir(parents=True, exist_ok=True)
    args = [ffmpeg, "-y", "-v", "error", "-i", str(src_p)]
    if graph:
        args += ["-vf", graph]
    args += ["-map", "0:v:0", "-map", "0:a?", "-c:a", "copy", "-map_metadata", "-1"]
    vid.run_h264_encode(ffmpeg, args, ["-movflags", "+faststart", str(dst_p)], crf=crf, preset=preset,
                        threads=4, hw_mode="off")
    write_ai_label_sidecar(dst_p, meta)
    return dst_p


def ai_label_summary(meta: dict[str, Any] | None) -> str:
    if not meta:
        return "无"
    if not meta.get("enabled", True):
        return "已关闭"
    b = meta.get("box") or {}
    return f"「{meta.get('text')}」右上角 ({b.get('x')},{b.get('y')}) {b.get('w')}x{b.get('h')} 字号 {meta.get('font_size')}"


__all__ = [
    "AI_LABEL_DEFAULT_TEXT", "AI_LABEL_POSITION", "AI_LABEL_SIDECAR_SUFFIX",
    "sanitize_ai_label_text", "resolve_ai_label_config", "resolve_ai_label_font", "ai_label_geometry",
    "ai_label_filter", "build_ai_label_meta", "ai_label_sidecar_path", "write_ai_label_sidecar",
    "read_ai_label_sidecar", "propagate_ai_label_sidecar", "render_ai_label_mask", "detect_ai_label",
    "check_ai_label", "ai_label_needed", "ai_label_vf_for_reencode", "apply_ai_label", "ai_label_summary",
]
