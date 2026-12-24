"""演播室自动提取的声纹必须仍对应同一角色、源视频和声音文件。"""
from pathlib import Path

from filmkit.pipeline.render_cache import file_digest, read_record, write_record


def bind_studio_voice(root: Path, wav: Path, clip: Path, character: dict, shot: dict) -> None:
    write_record(wav.with_suffix(".anchor.json"), {
        "clip": clip.resolve().relative_to(root.resolve()).as_posix(),
        "source": file_digest(clip), "wav": file_digest(wav),
        "character": character["id"], "shot": shot["id"],
    })


def studio_voice(root: Path, character: dict | None, *, shot_id: str = "") -> Path | None:
    raw = str((character or {}).get("voice_ref_path") or "").strip()
    if not raw:
        return None
    root = root.resolve()
    wav = (root / raw.lstrip("/")).resolve()
    if not wav.is_relative_to(root):
        return None
    if not (wav.parent.name == "voices" and wav.name.startswith("auto_") and wav.suffix == ".wav"):
        return wav  # 手工上传由现有消费端检查文件格式和可用性
    meta = read_record(wav.with_suffix(".anchor.json"))
    if (not meta.get("character") or not meta.get("shot") or meta["shot"] == shot_id
            or character.get("id") and meta["character"] != character["id"]
            or not isinstance(meta.get("clip"), str) or not meta.get("source") or not meta.get("wav")):
        return None
    clip = (root / meta["clip"]).resolve()
    if clip.is_relative_to(root) and meta["wav"] == file_digest(wav) and meta["source"] == file_digest(clip):
        return wav
    return None
