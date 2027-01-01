"""可追溯的分阶段缓存。只有完整写入且输入、输出都匹配的文件才可复用。"""
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import threading
import uuid
from collections import defaultdict, deque
from pathlib import Path

from .shots import qc_report_path, resolve_shot_asset
from .dialogue import _collect_dialogue_lines, voice_reference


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


def file_stamp(path):
    """识别原地改写以及同路径替换。只有普通文件能作为输入。"""
    try:
        info = Path(path).stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
        return None
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class SourceDigests:
    """一次渲染或复核内共享源文件摘要。产物和跨次审核始终重新校验。"""
    def __init__(self):
        self._entries = {}

    def __call__(self, path):
        return self.snapshot(path)[1]

    def snapshot(self, path):
        path = Path(path).absolute()
        stamp = file_stamp(path)
        if stamp is None:
            self._entries.pop(path, None)
            return None, None
        previous = self._entries.get(path)
        if previous and previous[0] == stamp:
            return previous
        signature = file_digest(path)
        if not signature or file_stamp(path) != stamp:
            raise OSError(f"读取期间素材已变化，请重试：{path.name}")
        self._entries[path] = (stamp, signature)
        return stamp, signature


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


def _ai_label_sidecar(p: Path) -> Path:
    from filmkit.video_ai_label import ai_label_sidecar_path

    return ai_label_sidecar_path(p)


def publish_verified(staged: Path, target: Path) -> Path:
    """调用者持有输出目录锁。备份失败时保留原片，读者始终只能读到完整文件。

    成片旁的 AI 标识记录（<名>.ai_label.json）随成片一起改名；新片没有记录时删掉目标旁旧记录。
    """
    if staged == target or not staged.is_file() or not staged.stat().st_size:
        raise ValueError("合成临时文件无效")
    if target.is_file():
        versions = target.parent / ".versions"
        versions.mkdir(exist_ok=True)
        backup = versions / f"{target.stem}-{uuid.uuid4().hex}{target.suffix}"
        try:
            os.link(target, backup)
        except OSError:
            shutil.copy2(target, backup)
    staged_side, target_side = _ai_label_sidecar(staged), _ai_label_sidecar(target)
    out = staged.replace(target)
    if staged_side.is_file():
        staged_side.replace(target_side)
    else:
        target_side.unlink(missing_ok=True)
    return out


def copy_verified(source: Path, target: Path) -> Path:
    """制片工作目录与交付目录可能跨卷，在目标目录落好完整副本再发布。"""
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".stage-") as tmp:
        staged = Path(tmp) / target.name
        shutil.copy2(source, staged)
        src_side = _ai_label_sidecar(Path(source))
        if src_side.is_file():
            shutil.copy2(src_side, _ai_label_sidecar(staged))
        return publish_verified(staged, target)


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


def story_version(cfg, config_path, *, sources=None):
    """与画质、算力地址无关的剧情及本地素材快照。"""
    sources = sources or SourceDigests()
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
                    assets[str(value)] = sources(resolve_shot_asset(str(value), config_path))
    tracked_voices = set()
    for value in (cfg.get("voice_refs") or {}).values():
        if isinstance(value, (str, Path)) and str(value):
            ref = resolve_shot_asset(str(value), config_path)
            tracked_voices.add(ref)
            assets[str(value)] = sources(ref)
    if cfg.get("redrive_dubbed_lips"):
        fields += ("redrive_dubbed_lips", "lip_redrive_mode", "adapt_video_to_speech")
    for ref_item in (cfg.get("reference_images") or []):
        raw_path = ref_item.get("path") if isinstance(ref_item, dict) else ref_item
        if isinstance(raw_path, (str, Path)) and str(raw_path).strip():
            sval = str(raw_path)
            assets[f"reference_image:{sval}"] = sources(resolve_shot_asset(sval, config_path))
    merged_chars = {}
    ext_base = None
    char_file = cfg.get("characters_file")
    if isinstance(char_file, (str, Path)) and str(char_file).strip():
        cf_str = str(char_file)
        cf_path = resolve_shot_asset(cf_str, config_path)
        assets[cf_str] = sources(cf_path)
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
    # CLI 会在加载角色表后合并 voices，剧情版本也要跟踪同一份参考音频。
    voices = {name: spec["voice"] for name, spec in merged_chars.items() if isinstance(spec, dict) and spec.get("voice")}
    voices.update(cfg.get("voices") or {})
    voice_cfg = {**cfg, "voices": voices}
    for speaker in voices:
        ref = voice_reference(voice_cfg, speaker, config_path)
        if ref and ref not in tracked_voices and ref.is_file():
            assets[f"tts_voice:{speaker}"] = sources(ref)
    for cname, cspec in merged_chars.items():
        if not isinstance(cspec, dict):
            continue
        ref_val = cspec.get("reference")
        if isinstance(ref_val, (str, Path)) and str(ref_val).strip():
            ref_path = _resolve_character_ref(ref_val, config_path, ext_base=ext_base)
            assets[f"character_ref:{cname}:{ref_val}"] = sources(ref_path)
    return digest(([cfg.get(k) for k in fields], assets))


def _legacy_rewrote_line(cfg, text, speaker):
    """只淘汰旧普通话清洗规则曾改字的台词和参考转写，不影响其余已录好的句子。"""
    if not cfg.get("mandarin_strict_clone", True):
        return False
    ref_text = (cfg.get("voice_ref_texts") or {}).get(speaker or "") or ""
    pattern = r"[啥咋俺咱]|[哪这那]儿|整明白|老鼻子|唠嗑|稀罕|(?<![女婴孤小男幼育产健])儿(?=[，。！？；、\s]|$)"
    return bool(re.search(pattern, text) or re.search(pattern, str(ref_text)))


def _dialogue_keys(cfg, mode, lines, config_path, sources):
    """顺序和并发度不决定音色。只把本句使用的角色、参考音频和表演参数纳入键。"""
    settings = (mode, cfg.get("tts_model"), cfg.get("tts_base_url"), cfg.get("mandarin_strict_clone", True))
    voices = cfg.get("voices") or {}
    speakers = {}
    keys = []
    for _, text, speaker, extra in lines:
        spk_key = speaker or ""
        if spk_key not in speakers:
            ref = voice_reference(cfg, speaker, config_path)
            speakers[spk_key] = (
                spk_key,
                voices.get(spk_key) or voices.get("_default"),
                sources(ref) if ref else None,
                (cfg.get("voice_ref_texts") or {}).get(spk_key),
                (cfg.get("voice_rates") or {}).get(spk_key),
                (cfg.get("voice_pitches") or {}).get(spk_key),
            )
        params = (settings, speakers[spk_key], text, extra)
        if _legacy_rewrote_line(cfg, text, speaker):
            params += ("verbatim",)
        keys.append(digest(params))
    return keys


def _fill_dialogue(workdir, lines, paths, synth_batch):
    """先在独立目录生成缺失句子。重排时先暂存所有移动项，防止互相覆盖。"""
    missing = [i for i, path in enumerate(paths) if path is None]
    target = workdir / "dialogue"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=workdir, prefix=".tts-") as tmp:
        stage = Path(tmp)
        if missing:
            generated = synth_batch([lines[i] for i in missing], stage)
            for i, path in zip(missing, generated, strict=True):
                if not path.is_file() or not path.stat().st_size:
                    raise ValueError(f"第 {i + 1} 句配音生成失败")
                paths[i] = path
        moves = []
        for i, path in enumerate(paths):
            dest = target / f"d{i:02d}{path.suffix}"
            if path == dest:
                continue
            if not path.is_relative_to(stage):
                copy = stage / dest.name
                shutil.copy2(path, copy)
                path = copy
            moves.append((path, dest))
            paths[i] = dest
        for src, dest in moves:
            src.replace(dest)


def _legacy_dialogue_matches(cfg, mode, lines, config_path, sources, previous):
    """旧整集清单只记录了 voice_refs 的内容摘要，不能沿用未跟踪的 voices 文件。"""
    refs = cfg.get("voice_refs") or {}
    resolved = {k: resolve_shot_asset(v, config_path) for k, v in refs.items() if v}
    for speaker in {line[2] for line in lines}:
        path = voice_reference(cfg, speaker, config_path)
        if path and path != resolved.get(speaker):
            return False
    voices = [(k, sources(path)) for k, path in resolved.items()]
    return previous == digest((mode, lines, voices, cfg.get("voices"), cfg.get("voice_rates"), cfg.get("voice_pitches"),
                               {k: v for k, v in cfg.items() if k.startswith(("tts_", "voice_ref_text", "mandarin_"))}))


def dialogue_tracks(workdir, cfg, config_path, required, synth=None, *, synth_batch=None, sources=None):
    """超分严格复用审看过的对白。剧情版仅合成变更、缺失或损坏的句子。"""
    mode = (cfg.get("tts") or "edge_tts").strip().lower()
    lines = _collect_dialogue_lines(cfg["shots"])
    if not lines or mode in ("none", "native", "native_h3", "off"):
        return [], []
    meta = workdir / f".{cfg['title']}.dialogue.json"
    record = read_record(meta)
    sources = sources or SourceDigests()
    keys = _dialogue_keys(cfg, mode, lines, config_path, sources)
    inputs = digest((lines, keys))
    saved = record.get("files", [])
    if not isinstance(saved, list) or not all(isinstance(item, dict) for item in saved):
        saved = []
    if (len(saved) == len(lines) and all("key" not in item for item in saved)
            and not any(_legacy_rewrote_line(cfg, text, speaker) for _, text, speaker, _ in lines)
            and _legacy_dialogue_matches(cfg, mode, lines, config_path, sources, record.get("input"))):
        for item, key in zip(saved, keys):
            item["key"] = key
        record["input"] = inputs

    by_key = defaultdict(deque)
    for item in saved:
        if isinstance(item.get("key"), str):
            by_key[item["key"]].append(item)
    paths = []
    for key in keys:
        item = by_key[key].popleft() if by_key[key] else {}
        path = workdir / item["path"] if isinstance(item.get("path"), str) else None
        if path and not path.resolve().is_relative_to(workdir.resolve()):
            path = None
        paths.append(path if path and item.get("sha256") and sources(path) == item["sha256"] else None)
    if record.get("input") == inputs and [item.get("key") for item in saved] == keys and all(paths):
        return lines, paths
    if required:
        raise SystemExit("已确认的对白音频已变化，请重新出剧情版并确认")
    if synth_batch is not None:
        _fill_dialogue(workdir, lines, paths, synth_batch)
    else:
        lines, paths = synth()
    write_record(meta, {"input": inputs, "files": [
        {"key": key, "path": os.path.relpath(path, workdir), "sha256": sources(path)}
        for key, path in zip(keys, paths, strict=True)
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
    def __init__(self, cfg, config_path, workdir, ready, force, *, sources=None):
        self.cfg, self.config_path = cfg, config_path
        self.sources = sources or SourceDigests()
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
            inputs = [shared, kind, self.sources(path), shot.get("duration"), shot.get("fx")]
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
            "transition", "speaker_side", "lip_sync", "keyframes", "audio_gain",
        }}
        sources = [self.sources(p) for p, _ in refs]
        for value in [shot.get("first_frame"), shot.get("last_frame"), shot.get("scene_reference"),
                      shot.get("voice_ref") or voice, shot.get("driving_video"), shot.get("inpaint_mask")]:
            for item in value if isinstance(value, list) else [value]:
                if isinstance(item, (str, Path)) and item:
                    sources.append(self.sources(resolve_shot_asset(str(item), self.config_path)))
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
                # 已经产出过质检结论的候选不能因旁路文件缺失而被当作「未启用检查」。
                if record.get("qc") and file_digest(qc_report_path(path)) != record["qc"]:
                    raise SystemExit(f"{path.name} 对应的质检报告缺失或变化，请恢复同版本报告后再复用")
                with self._lock:
                    self.valid[path] = actual
                return True
        if required and selected:
            raise SystemExit(f"{path.name} 与已确认版本不一致，请重新出剧情版并确认")
        if selected:
            with self._lock:
                self.valid.pop(path, None)
                artifacts = [path, meta, qc_report_path(path)]
                if path.suffix.lower() == ".mp4":
                    artifacts.append(path.with_suffix(".latent"))
                for old in artifacts:
                    if old.is_file():
                        self.archive.mkdir(parents=True, exist_ok=True)
                        old.replace(self.archive / old.name)
        return False

    @classmethod
    def verified_latent(cls, path):
        """只使用本次生成时同时落盘、且与视频一同校验过的 latent。"""
        record = read_record(cls.record(path))
        sidecar = path.with_suffix(".latent")
        if (record.get("latent") and sidecar.is_file() and record.get("output")
                and record["output"] == file_digest(path) and record["latent"] == file_digest(sidecar)):
            return sidecar
        return None

    def commit(self, path, *, with_latent=False):
        if self.ready(path):
            signature = file_digest(path)
            record = {"input": self.keys[path], "output": signature}
            if with_latent:
                sidecar = path.with_suffix(".latent")
                if sidecar.is_file() and sidecar.stat().st_size > 1024:
                    record["latent"] = file_digest(sidecar)
            qc = file_digest(qc_report_path(path))
            if qc:
                record["qc"] = qc
            with self._lock:
                write_record(self.record(path), record)
                self.valid[path] = signature
