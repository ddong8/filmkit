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
        out[name] = {"reference": ref_path,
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


def plan_shot_references(cast, characters, extra_refs):
    """算出本镜要用哪些参考图,以及每个角色对应的下标。

    extra_refs 是配置里显式写的 reference_images(老写法),排在角色图前面,
    保证老配置里 <Picture 1> 仍然指向同一张图。
    返回 (本镜参考图 Path 列表, {名字: 下标})。
    """
    paths = list(extra_refs)
    index = {}
    for name in cast:
        c = characters.get(name)
        if not c or not c.get("reference"):
            continue
        p = c["reference"]
        if p not in paths:
            paths.append(p)
        index[name] = paths.index(p) + 1
    return paths, index
