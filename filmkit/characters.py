"""角色资产库:把「定妆图 + 音色 + 外观描述」按名字收成一份,供多集复用。

为什么要有这层:原来参考图靠 `<Picture 1>` 的**数字下标**引用,音色靠**名字**引用,
两套索引割裂 —— 插入一个角色,后面所有 prompt 里的下标全要跟着改;换一集又得把
reference_images 和 voices 整套复制一遍。做连续剧时这两件事都会变成持续的负担。

现在:角色定义写一次(可放外部文件多集共享),每镜声明 `cast: [名字]`,
prompt 里写 `{名字}` —— 下标由程序按本镜实际用到的参考图算,不会错位。

向后兼容:不写 characters 就完全是老行为;显式写的 reference_images / voices 仍然
生效且优先级更高。
"""
from pathlib import Path
import re
import sys


def load_characters(cfg, config_path):
    """返回 {名字: {reference: Path|None, voice: str|None, look: str}}。

    characters 可以直接内联,也可以用 characters_file 指向外部 YAML(多集共享)。
    两者都给时,内联的覆盖外部的同名条目。
    """
    base = Path(config_path).resolve().parent
    merged = {}

    ext = cfg.get("characters_file")
    if ext:
        import yaml
        p = Path(ext)
        if not p.is_absolute():
            p = (base / p).resolve()
        if not p.is_file():
            sys.exit(f"characters_file 找不到:{p}")
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        # 外部文件可以直接是角色表,也可以裹一层 characters:
        merged.update(data.get("characters", data) or {})
        ext_base = p.parent
    else:
        ext_base = base

    merged.update(cfg.get("characters") or {})

    out = {}
    for name, spec in merged.items():
        spec = spec or {}
        ref = spec.get("reference")
        ref_path = None
        if ref:
            rp = Path(ref)
            if not rp.is_absolute():
                # 优先按配置文件目录解析;外部角色表里的相对路径按该表所在目录解析
                cand = (base / rp).resolve()
                ref_path = cand if cand.is_file() else (ext_base / rp).resolve()
            else:
                ref_path = rp
            if not ref_path.is_file():
                sys.exit(f"角色「{name}」的 reference 找不到:{ref_path}")
        turnaround = {}
        raw_ta = spec.get("turnaround")
        if isinstance(raw_ta, dict):
            for ang_k, ang_ref in raw_ta.items():
                if not ang_ref:
                    continue
                ap = Path(ang_ref)
                if not ap.is_absolute():
                    cand_a = (base / ap).resolve()
                    ap = cand_a if cand_a.is_file() else (ext_base / ap).resolve()
                if ap.is_file():
                    turnaround[str(ang_k).strip().lower()] = ap
        out[name] = {"reference": ref_path,
                     "turnaround": turnaround,
                     "voice": spec.get("voice"),
                     "look": (spec.get("look") or "").strip()}
    return out


def derive_voices(characters, explicit):
    """角色表里的音色并进 voices。显式写的优先(不覆盖用户的选择)。"""
    voices = {n: c["voice"] for n, c in characters.items() if c.get("voice")}
    voices.update(explicit or {})
    return voices


def shot_cast(shot, characters):
    """本镜出场角色名列表。没写 cast 时,从 prompt 的 {名字} 占位符里推断。"""
    cast = shot.get("cast")
    if cast:
        return [c for c in cast]
    return [n for n in characters if "{" + n + "}" in (shot.get("prompt") or "")]


def expand_prompt(text, cast, characters, ref_index):
    """把 prompt 里的 {名字} 展开成外观描述(+ 该角色定妆图的 <Picture N> 引用)。

    ref_index: {名字: N},N 是该角色的图在**本镜**参考图列表里的位置(从 1 起)。
    没有定妆图的角色只展开外观描述。未知名字原样保留,便于发现拼写错误。
    """
    def sub(m):
        name = m.group(1)
        if name not in characters:
            return m.group(0)
        look = characters[name]["look"] or name
        n = ref_index.get(name)
        return f"{look} from <Picture {n}>" if n else look

    return re.sub(r"\{([^{}]+)\}", sub, text or "")


def build_turnaround_sheet_prompt(name: str, look: str, *, style: str = "") -> str:
    """生成 4 视角角色定妆三视图提示词（正面 / 45°微侧 / 90°正侧 / 背面），适配 MiniMax-H3-Image / Qwen-Image-Edit / FLUX Kontext。"""
    base_look = (look or name or "character").strip()
    st_prefix = f"{style.strip()}, " if (style or "").strip() else ""
    return (
        f"{st_prefix}Professional 4-panel horizontal character turnaround reference sheet of the exact same person "
        f"({base_look}) from the reference portrait, arranged cleanly left-to-right in 4 equal columns on a plain "
        "neutral matte studio grey background: [Panel 1] front view, [Panel 2] three-quarter 45-degree view, "
        "[Panel 3] 90-degree side profile view, [Panel 4] back view. Identical face bone structure, hairstyle, "
        "garment folds, collar trim, and natural matte skin texture across all four angles; strictly zero text, "
        "zero labels, zero watermarks."
    )


def slice_turnaround_sheet(sheet_path: str | Path, out_dir: str | Path) -> dict[str, Path]:
    """将横向 4 联角色三视图等宽裁切为 front / three_quarter / side / back 四张标准角参考图（优先 PIL，无 Pillow 时自动降级 ffmpeg）。"""
    import subprocess

    src = Path(sheet_path)
    if not src.is_file():
        raise FileNotFoundError(f"角色三视图不存在: {src}")
    dst = Path(out_dir)
    dst.mkdir(parents=True, exist_ok=True)
    stem = src.stem
    names = ("front", "three_quarter", "side", "back")
    out: dict[str, Path] = {}
    try:
        from PIL import Image

        with Image.open(src) as im:
            rgb = im.convert("RGB")
            w, h = rgb.size
            col_w = w / 4.0
            # 每列左右各内缩 1.5% 边缘防拼接缝黑线混入
            margin = int(round(col_w * 0.015))
            for i, ang in enumerate(names):
                x0 = max(0, int(round(i * col_w)) + margin)
                x1 = min(w, int(round((i + 1) * col_w)) - margin)
                if x1 <= x0 + 8:
                    x0, x1 = int(round(i * col_w)), int(round((i + 1) * col_w))
                tile = rgb.crop((x0, 0, x1, h))
                p_out = dst / f"{stem}_{ang}.jpg"
                tile.save(p_out, quality=94)
                out[ang] = p_out
        return out
    except ImportError:
        from filmkit import video as vid

        ff = vid.find_ffmpeg(None)
        for i, ang in enumerate(names):
            p_out = dst / f"{stem}_{ang}.jpg"
            crop_expr = f"crop=iw/4*0.97:ih:iw/4*{i}+iw/4*0.015:0"
            subprocess.run(
                [ff, "-y", "-v", "error", "-i", str(src), "-vf", crop_expr, "-q:v", "2", str(p_out)],
                check=True,
            )
            out[ang] = p_out
        return out


def _pick_character_angle_ref(char_spec: dict, shot_angle: str = "") -> Path | None:
    """按镜头角度优先取角色三视图对应角度参考图，无对应角度时平滑回落主定妆照 reference。"""
    ta = char_spec.get("turnaround") if isinstance(char_spec, dict) else None
    ang = str(shot_angle or "").strip().lower()
    if isinstance(ta, dict) and ta and ang:
        if any(k in ang for k in ("back", "rear", "ots", "over_shoulder")):
            for cand_k in ("back", "three_quarter", "side"):
                if ta.get(cand_k):
                    return ta[cand_k]
        elif any(k in ang for k in ("side", "profile")):
            for cand_k in ("side", "three_quarter"):
                if ta.get(cand_k):
                    return ta[cand_k]
        elif any(k in ang for k in ("three_quarter", "3/4", "angle")):
            if ta.get("three_quarter"):
                return ta["three_quarter"]
        elif "front" in ang and ta.get("front"):
            return ta["front"]
    return char_spec.get("reference") if isinstance(char_spec, dict) else None


def plan_shot_references(cast, characters, extra_refs, *, shot_angle: str = ""):
    """算出本镜要用哪些参考图,以及每个角色对应的下标。

    extra_refs 是配置里显式写的 reference_images(老写法),排在角色图前面,
    保证老配置里 <Picture 1> 仍然指向同一张图。
    当提供 shot_angle 且角色配置了 turnaround 多角度表时，自动匹配对应视角参考图。
    返回 (本镜参考图 Path 列表, {名字: 下标})。
    """
    paths = list(extra_refs)
    index = {}
    for name in cast:
        c = characters.get(name)
        if not c:
            continue
        p = _pick_character_angle_ref(c, shot_angle=shot_angle)
        if not p:
            continue
        if p not in paths:
            paths.append(p)
        index[name] = paths.index(p) + 1
    return paths, index
