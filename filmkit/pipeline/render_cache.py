"""可追溯的分阶段缓存。只有完整写入且输入、输出都匹配的文件才可复用。"""
import hashlib
import json
import os
import threading
import uuid
from pathlib import Path

from .shots import qc_report_path, resolve_shot_asset


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def file_digest(path):
    path = Path(path)
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_record(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def write_record(path, record):
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def lock_output(workdir):
    """进程退出时操作系统自动解锁，防止 CLI 和不同队列同时覆盖同一目录。"""
    handle = (workdir / ".render.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        handle.close()
        raise SystemExit(f"输出目录正在使用或无法加锁：{workdir} ({exc})") from exc
    return handle


def _resolve_character_ref(ref, config_path, ext_base=None):
    p = Path(ref)
    if p.is_absolute():
        return p
    if config_path:
        cand = (Path(config_path).resolve().parent / p).resolve()
        if cand.is_file():
            return cand
    if ext_base is not None:
        cand = (ext_base / p).resolve()
        if cand.is_file():
            return cand
    return resolve_shot_asset(str(ref), config_path)


def story_version(cfg, config_path):
    """与画质、算力地址无关的剧情及本地素材快照。"""
    fields = ("title", "engine", "shots", "width", "height", "fps", "length", "steps",
              "style", "characters", "voice_refs", "voices", "tts", "tts_model", "lip_sync",
              "reference_images", "candidates", "link_frames", "diffusion", "encoder",
              "voice_rates", "voice_pitches", "voice_ref_texts", "tts_base_url", "mandarin_strict_clone",
              "studio_episode", "studio_confirmed_at", "studio_selection")
    assets = {}
    for shot in cfg["shots"]:
        for key in ("clip", "image", "first_frame", "last_frame", "scene_reference",
                    "voice_ref", "product_overlay", "driving_video", "inpaint_mask"):
            values = shot.get(key) or []
            for value in values if isinstance(values, list) else [values]:
                if isinstance(value, (str, Path)) and str(value) and str(value) not in assets:
                    assets[str(value)] = file_digest(resolve_shot_asset(str(value), config_path))
    for value in (cfg.get("voice_refs") or {}).values():
        if isinstance(value, (str, Path)) and str(value):
            assets[str(value)] = file_digest(resolve_shot_asset(str(value), config_path))
    for ref_item in (cfg.get("reference_images") or []):
        raw_path = ref_item.get("path") if isinstance(ref_item, dict) else ref_item
        if isinstance(raw_path, (str, Path)) and str(raw_path).strip():
            sval = str(raw_path)
            assets[f"reference_image:{sval}"] = file_digest(resolve_shot_asset(sval, config_path))
    merged_chars = {}
    ext_base = None
    char_file = cfg.get("characters_file")
    if isinstance(char_file, (str, Path)) and str(char_file).strip():
        cf_str = str(char_file)
        cf_path = resolve_shot_asset(cf_str, config_path)
        assets[cf_str] = file_digest(cf_path)
        if cf_path.is_file():
            try:
                import yaml
                data = yaml.safe_load(cf_path.read_text(encoding="utf-8")) or {}
                if isinstance(data, dict):
                    ext_chars = data.get("characters", data)
                    if isinstance(ext_chars, dict):
                        merged_chars.update(ext_chars)
                        ext_base = cf_path.parent
            except Exception:
                pass
    if isinstance(cfg.get("characters"), dict):
        merged_chars.update(cfg["characters"])
    for cname, cspec in merged_chars.items():
        if not isinstance(cspec, dict):
            continue
        ref_val = cspec.get("reference")
        if isinstance(ref_val, (str, Path)) and str(ref_val).strip():
            ref_path = _resolve_character_ref(ref_val, config_path, ext_base=ext_base)
            assets[f"character_ref:{cname}:{ref_val}"] = file_digest(ref_path)
    return digest(([cfg.get(k) for k in fields], assets))


def dialogue_tracks(workdir, cfg, config_path, required, synth):
    """超分复用审看过的对白，不能因 TTS 随机性而换声或重做口型。"""
    from .dialogue import _collect_dialogue_lines
    mode = (cfg.get("tts") or "edge_tts").strip().lower()
    lines = _collect_dialogue_lines(cfg["shots"])
    if not lines or mode in ("none", "native", "native_h3", "off"):
        return [], []
    meta = workdir / f".{cfg['title']}.dialogue.json"
    record = read_record(meta)
    voices = [(k, file_digest(resolve_shot_asset(v, config_path))) for k, v in (cfg.get("voice_refs") or {}).items() if v]
    inputs = digest((mode, lines, voices, cfg.get("voices"), cfg.get("voice_rates"), cfg.get("voice_pitches"),
                     {k: v for k, v in cfg.items() if k.startswith(("tts_", "voice_ref_text", "mandarin_"))}))
    if record.get("input") == inputs:
        saved = record.get("files", [])
        paths = [workdir / item["path"] for item in saved]
        if len(paths) == len(lines) and all(
            item.get("sha256") and file_digest(path) == item["sha256"] for item, path in zip(saved, paths)
        ):
            return lines, paths
    if required:
        raise SystemExit("已确认的对白音频已变化，请重新出剧情版并确认")
    lines, paths = synth()
    write_record(meta, {"input": inputs, "files": [
        {"path": os.path.relpath(path, workdir), "sha256": file_digest(path)} for path in paths
    ]})
    return lines, paths


def review_cli(cfg, args, workdir, version, upscale):
    draft = workdir / f".{cfg['title']}.draft.json"
    mark = workdir / f".{cfg['title']}.approved.json"
    if args.confirm_story:
        if args.proxy or args.force or args.shots or args.upscale or args.check:
            raise SystemExit("请单独使用 --confirm-story 确认完整剧情版")
        record = read_record(draft)
        if record.get("version") != version or not record.get("film") or (
            file_digest(workdir / f"{cfg['title']}_final.mp4") != record["film"]
        ):
            raise SystemExit("没有与当前输入一致且通过自检的完整剧情版，请先用 --no-upscale 出片")
        write_record(mark, record)
        return
    if not upscale:
        return
    if args.force:
        raise SystemExit("重拍后须重新确认剧情，请先使用 --no-upscale")
    if cfg.get("story_confirmed") is True and cfg.get("studio_review") == version:
        return
    approved = read_record(mark)
    if approved.get("version") != version or approved != read_record(draft):
        raise SystemExit("尚未确认当前剧情，请先生成并审看剧情版，再单独运行 --confirm-story")


class RenderCache:
    def __init__(self, cfg, config_path, workdir, ready, force):
        self.cfg, self.config_path = cfg, config_path
        self.ready, self.force = ready, force
        self.archive = workdir / ".versions" / uuid.uuid4().hex
        self.valid = {}
        self.keys = {}
        self._lock = threading.RLock()

    def generation(self, index, shot, refs, audio, previous, voice):
        cfg = self.cfg
        shared = {k: cfg.get(k) for k in ("width", "height", "fps", "crf", "preset")}
        if shot.get("clip") or shot.get("image"):
            kind = "clip" if shot.get("clip") else "image"
            path = resolve_shot_asset(shot[kind], self.config_path)
            inputs = [shared, kind, file_digest(path), shot.get("duration"), shot.get("fx")]
            if kind == "clip":
                inputs.append(shot.get("start"))
            else:
                inputs.extend([shot.get("motion"), shot.get("length", cfg.get("length")),
                               cfg.get("fit_image_to_dialogue", True), audio])
            return digest(inputs)
        options = {k: v for k, v in cfg.items() if k not in {
            "shots", "upscale", "color_correction", "story_confirmed", "studio_review", "comfy_hosts",
            "studio_episode", "studio_confirmed_at", "studio_selection",
            "characters", "reference_images", "voice_refs", "stage_major", "workdir", "candidates",
            "lip_sync", "redrive_dubbed_lips", "adapt_video_to_speech", "voices", "voice_rates",
            "voice_pitches", "subtitle_preset", "title_banner", "end_card", "bgm_volume",
        } and not k.startswith(("upscale_", "timeout_", "lips_", "lip_", "_", "tts_"))}
        spec = {k: v for k, v in shot.items() if k not in {
            "pick", "subtitle", "trim_start", "trim_end", "product_overlay", "product_overlay_pos",
            "transition", "speaker_side", "lip_sync",
        }}
        sources = [file_digest(p) for p, _ in refs]
        for value in [shot.get("first_frame"), shot.get("last_frame"), shot.get("scene_reference"),
                      shot.get("voice_ref") or voice, shot.get("driving_video"), shot.get("inpaint_mask")]:
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, (str, Path)) and item:
                    sources.append(file_digest(resolve_shot_asset(str(item), self.config_path)))
        return digest((index, spec, options, sources, previous))

    def downstream(self, stage, source, extra=None):
        keys = ("fps", "crf", "preset", "keep_native_audio")
        if stage == "lips":
            keys += ("adapt_video_to_speech", "multi_speaker_isolate", "lip_redrive_mode")
        else:
            keys += ("color_correction",)
        options = {k: v for k, v in self.cfg.items() if k.startswith(stage + "_") or k in keys}
        with self._lock:
            src_sig = self.valid.get(source)
        return digest((stage, src_sig, options, extra))

    @staticmethod
    def record(path):
        return path.with_suffix(".render.json")

    def check(self, path, key, *, selected=True, required=False):
        meta = self.record(path)
        with self._lock:
            record = read_record(meta)
            self.keys[path] = key
        if not (selected and self.force) and record.get("input") == key and self.ready(path):
            actual = file_digest(path)
            if actual == record.get("output"):
                with self._lock:
                    self.valid[path] = actual
                return True
        if required and selected:
            raise SystemExit(f"{path.name} 与已确认版本不一致，请重新出剧情版并确认")
        if selected:
            with self._lock:
                for old in (path, meta, qc_report_path(path)):
                    if old.is_file():
                        self.archive.mkdir(parents=True, exist_ok=True)
                        old.replace(self.archive / old.name)
        return False

    def commit(self, path):
        if self.ready(path):
            signature = file_digest(path)
            with self._lock:
                write_record(self.record(path), {"input": self.keys[path], "output": signature})
                self.valid[path] = signature
