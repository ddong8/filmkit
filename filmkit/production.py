"""单片制片公共流水线：把各部片脚本里逐字重复的「拍镜 → 质检选片 → 768P 剧情版 → 确认剧情 → 1080P 防油超分母带」收拢到这里。

每部片的脚本只需要声明数据（分镜、角色参考照、风格、配乐提示词）和一个 h3_prompt(shot, has_voice_anchor) 函数，
然后统一用命令行驱动：

    python -m filmkit.production scripts/productions/render_xxx.py preflight
    python -m filmkit.production scripts/productions/render_xxx.py render      # 拍全部镜头（断点续跑）
    python -m filmkit.production scripts/productions/render_xxx.py master      # 封装 768P 剧情版 + 验片图
    python -m filmkit.production scripts/productions/render_xxx.py confirm     # 用户确认剧情后打标记
    python -m filmkit.production scripts/productions/render_xxx.py upscale     # 一键 1080P 防油超分 + 母带

相比旧的单片脚本，这里额外做了三件事：
1) 多角色镜头逐个角色查脸（每帧取与该角色最像的那张脸），并检查每个角色是否一直在画面里；
2) 重拍次数用完仍没过质检的镜头标记 qc_failed，封装成片前拦截（--allow-qc-fail 才放行）；
3) 1080P 超分只认 confirm 留下的剧情确认标记（R-STORY-BEFORE-UPSCALE），不再手写一次性超分脚本。

脚本模块可声明的字段（带 * 为必填）：
    *FILM_SLUG, *FILM_TITLE, *SHOTS, *REF_FILES, *h3_prompt
    PROJECT_SLUG, PROJECT_NAME, FILM_DIR, SESSION_FILE, ARTIFACT_DIR,
    INITIAL_ANCHORS {说话人: wav}, PERSON_OF {参考照key: 人物}, BGM_FILE, BGM_PROMPT, BGM_VOLUME,
    ROOM_TONE, COLOR_ANCHOR_SHOT（1 起，None 关闭）, MAX_TRIES, COSTAR_MIN_ID, PRESENCE_MIN, MOTION_STRIP_SPEAKER
分镜 dict 字段：idx, seed, speaker, refs, arcface_ref, min_id, line, emotion, [use_anchor, extract_anchor, overlay, outro, action]
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Callable

from filmkit import graphs, sfx as sfx_mod
from filmkit import video as vid
from filmkit.comfy import ComfyClient, ComfyUnreachable
from filmkit.pipeline import direction, vlm_qc
from filmkit.pipeline.render_cache import RenderCache, copy_verified, digest, file_digest, lock_output, read_record, write_record

ROOT = Path(__file__).resolve().parent.parent
KUBECONFIG = Path(os.environ.get("FILMKIT_KUBECONFIG") or (Path.home() / ".kube" / "config-nas.yaml"))
STORY_CONFIRMED_MARK = ".story_confirmed.json"

DEFAULT_H3_CFG = {
    "width": 768, "height": 1344, "fps": 24, "steps": 24, "sampler": "res_multistep", "scheduler": "simple",
    "ref_image_size": "max",
}

# MiniMax-H3 官方原生训练整段时长网格：17k + 5 帧，有声戏 k ∈ [7, 21] 对应 124~362 帧（5.17s ~ 15.08s @ 24fps）
# 无台词微距/道具/黄金3秒钩子/反应短插入镜允许下探至 k=4（73 帧 = 3.04s，k=5 为 90 帧 = 3.75s），消除尾段幻生并省 20% 算力
# 显式标记 fast_cut=True 的短台词商业快切镜允许 k=5/6（90f=3.75s / 107f=4.46s）
# 启用 MiniMaxH3ContextWindows 滑窗时可放宽至 k=42（719 帧 ≈ 30s）
H3_SCENE_MIN_K = 7
H3_SILENT_INSERT_MIN_K = 4
H3_FAST_SPOKEN_MIN_K = 5
H3_SCENE_MAX_K = 21
H3_SCENE_LONG_MAX_K = 42
H3_SCENE_MIN_FRAMES = 17 * H3_SCENE_MIN_K + 5
H3_SILENT_INSERT_MIN_FRAMES = 17 * H3_SILENT_INSERT_MIN_K + 5
H3_SCENE_MAX_FRAMES = 17 * H3_SCENE_MAX_K + 5
H3_SCENE_LONG_MAX_FRAMES = 17 * H3_SCENE_LONG_MAX_K + 5


def log(msg: str) -> None:
    print(msg, flush=True)


# ---------------------------------------------------------------- 凭据与上传
def load_gemini_credentials() -> tuple[str, str, str]:
    """Gemini 凭据：环境变量 → k3s-nas 的 memento-studio secret → ~/.secrets/gemini_api_key。返回 (api_base, proxy_secret, api_key)。"""
    api_base = (os.environ.get("GEMINI_API_BASE") or "").strip()
    proxy_secret = (os.environ.get("GEMINI_PROXY_SECRET") or "").strip()
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if KUBECONFIG.is_file() and (not api_base or not proxy_secret or not api_key):
        try:
            raw = subprocess.check_output(
                ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", "memento", "get", "secret", "memento-studio", "-o", "json"],
                text=True, timeout=15,
            )
            sec = json.loads(raw).get("data") or {}

            def _dec(k: str) -> str:
                v = sec.get(k) or ""
                return base64.b64decode(v).decode("utf-8").strip() if v else ""

            api_base = api_base or _dec("gemini_api_base")
            proxy_secret = proxy_secret or _dec("gemini_proxy_secret")
            api_key = api_key or _dec("gemini_api_key")
        except Exception as exc:
            log(f"[cred] 读取 k3s-nas secret 失败，回退本地: {exc}")
    if not api_key:
        sec_file = Path.home() / ".secrets" / "gemini_api_key"
        if sec_file.is_file():
            api_key = sec_file.read_text(encoding="utf-8").strip()
    api_base = (api_base or "https://generativelanguage.googleapis.com").rstrip("/")
    if api_key:
        os.environ["GEMINI_API_BASE"] = api_base
        os.environ["GEMINI_API_KEY"] = api_key
    if proxy_secret:
        os.environ["GEMINI_PROXY_SECRET"] = proxy_secret
    return api_base, proxy_secret, api_key


def upload_minio(src: Path, *, user_prefix: str = "") -> str:
    """把成片推到 k3s-nas 上 memento 的 MinIO（内容寻址，重复上传同一文件得到同一地址）。"""
    user_prefix = (user_prefix or os.environ.get("FILMKIT_MINIO_USER_PREFIX") or "videos/u/default").strip().strip("/")
    kcfg = str(KUBECONFIG)
    pod = subprocess.check_output(
        ["kubectl", "--kubeconfig", kcfg, "-n", "memento", "get", "pod", "-l", "app=minio", "-o", "jsonpath={.items[0].metadata.name}"],
        text=True,
    ).strip()
    if not pod:
        raise RuntimeError("找不到 memento 命名空间下的 minio pod")
    raw = Path(src).read_bytes()
    key = f"{user_prefix}/{hashlib.sha256(raw).hexdigest()[:24]}.mp4"
    sh = (
        'mc alias set local http://127.0.0.1:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD" >/dev/null && '
        f'mc pipe --attr "Content-Type=video/mp4" "local/memento/{key}" && '
        f'mc stat "local/memento/{key}" | head -n 4'
    )
    subprocess.run(["kubectl", "--kubeconfig", kcfg, "-n", "memento", "exec", "-i", pod, "--", "sh", "-c", sh], input=raw, check=True)
    return f"/api/media/video/{key}"


# ---------------------------------------------------------------- 片子描述
@dataclass
class FilmSpec:
    slug: str
    title: str
    shots: list[dict[str, Any]]
    ref_files: dict[str, Path]
    h3_prompt: Callable[..., str]
    project_slug: str = ""
    project_name: str = ""
    episode_slug: str = "ep01"
    episode_num: int = 1
    aspect: str = "vertical"
    preset: str = ""
    film_dir: Path = Path()
    session_file: Path = Path()
    artifact_dir: Path = Path()
    initial_anchors: dict[str, Path] = field(default_factory=dict)
    person_of: dict[str, str] = field(default_factory=dict)
    bgm_file: Path = Path()
    bgm_prompt: str = ""
    bgm_volume: float = 0.24
    room_tone: str = "none"
    color_anchor_shot: int | None = None
    max_tries: int = 2
    costar_min_id: float = 0.50
    presence_min: float = 0.60
    motion_strip_speaker: str = ""
    h3_cfg: dict[str, Any] = field(default_factory=dict)
    strict_cinematography: bool = False
    wardrobe_plan: dict[str, dict[str, Any]] = field(default_factory=dict)
    prop_bible: dict[str, dict[str, Any]] = field(default_factory=dict)
    scene_bible: dict[str, dict[str, Any]] = field(default_factory=dict)
    chain_scene_keyframes: bool = True
    auto_first_frame: bool = False
    film_finish: str = "none"
    trim_dead_air: bool = False
    scene_transition: str = ""
    foley_volume: float = 0.85
    prev_episode_script: Path | None = None
    characters_meta: list[dict[str, Any]] = field(default_factory=list)
    face_closeup_refs: bool = True
    min_takes: int = 3
    draft_takes: int = 0
    refine_takes: int = 1
    turbo_lora: str = ""
    turbo_direct: bool = False
    selective_face_refine: bool = False
    face_refine_min_sim: float = 0.72
    upscale_matte_blend: bool = False
    chain_scene_tail_frames: int = 0
    extra_loras: list[Any] = field(default_factory=list)
    upscale_engine: str = "seedvr2"
    allow_long_scene_windows: bool = False
    output_fps: int = 24
    cinema_audio_polish: bool = False
    multi_angle_refs: bool = True
    auto_angle_refs: bool = False
    h3_spectrum: str = "auto"
    save_video_latent: bool = True
    neural_foley: bool = False
    draft_latent_refine: bool = True
    draft_refine_denoise: float = 0.52
    draft_early_stop: bool = True
    scene_color_match: bool = False
    scene_color_match_strength: float = 0.38
    auto_character_loras: bool = True
    lora_dir: Path = field(default_factory=lambda: ROOT / "films" / "_loras")
    character_lora_prefix: str = ""
    character_lora_strength: float = 0.72
    scene_voice_timbre_min_sim: float = 0.50
    ending_style: str = "fade"
    auto_impact_sfx: bool = False
    audio_vacuum: bool = False
    acoustic_space_match: bool = False
    audio_jcut_sec: float = 0.0
    audio_lcut_sec: float = 0.0
    hybrid_routing_enabled: bool = False
    hybrid_routing_policy: str = "balanced"
    hybrid_settings: dict[str, Any] = field(default_factory=dict)

    @property
    def raw_dir(self) -> Path:
        return self.film_dir / "clips_raw"

    @property
    def cand_dir(self) -> Path:
        return self.film_dir / "_candidates"

    @property
    def anchor_dir(self) -> Path:
        return self.film_dir / "voice_anchors"

    @property
    def stage_dir(self) -> Path:
        return self.film_dir / "_upload_stage"

    def work_dir(self, height_tag: str) -> Path:
        return self.film_dir / f"_work_{height_tag}_30fps"

    @classmethod
    def from_module(cls, mod: ModuleType) -> "FilmSpec":
        def g(name: str, default: Any = None) -> Any:
            return getattr(mod, name, default)

        for req in ("FILM_SLUG", "FILM_TITLE", "SHOTS", "REF_FILES", "h3_prompt"):
            if g(req) is None:
                raise ValueError(f"制片脚本缺少必填字段 {req}")
        slug = str(g("FILM_SLUG"))
        film_dir = Path(g("FILM_DIR") or (ROOT / "films" / slug))
        anchors = dict(g("INITIAL_ANCHORS") or {})
        lead_anchor = g("LEAD_ANCHOR")
        if lead_anchor and "lead" not in anchors:
            anchors["lead"] = Path(lead_anchor)
        raw_finish = g("FILM_FINISH", "none")
        if raw_finish is False or raw_finish is None:
            film_finish_val = "none"
        elif raw_finish is True:
            film_finish_val = "cinema_35mm"
        else:
            film_finish_val = str(raw_finish).strip() or "none"
        return cls(
            slug=slug,
            title=str(g("FILM_TITLE")),
            shots=[normalize_scene_shot(s) for s in list(g("SHOTS"))],
            ref_files={k: Path(v) for k, v in dict(g("REF_FILES")).items()},
            h3_prompt=g("h3_prompt"),
            project_slug=str(g("PROJECT_SLUG") or slug),
            project_name=str(g("PROJECT_NAME") or g("FILM_TITLE")),
            episode_slug=str(g("EPISODE_SLUG") or "ep01"),
            episode_num=int(g("EPISODE_NUM", 1)),
            aspect=str(g("ASPECT") or "vertical").strip().lower(),
            preset=str(g("PRESET") or "").strip(),
            film_dir=film_dir,
            session_file=Path(g("SESSION_FILE") or f"/tmp/colab_{slug}_session.json"),
            artifact_dir=Path(g("ARTIFACT_DIR") or film_dir),
            initial_anchors={k: Path(v) for k, v in anchors.items()},
            person_of=dict(g("PERSON_OF") or {}),
            bgm_file=Path(g("BGM_FILE") or (film_dir / "score.mp3")),
            bgm_prompt=str(g("BGM_PROMPT") or ""),
            bgm_volume=float(g("BGM_VOLUME", 0.24)),
            room_tone=str(g("ROOM_TONE") or "none"),
            color_anchor_shot=g("COLOR_ANCHOR_SHOT", None),
            max_tries=int(g("MAX_TRIES", 2)),
            costar_min_id=float(g("COSTAR_MIN_ID", 0.50)),
            presence_min=float(g("PRESENCE_MIN", 0.60)),
            motion_strip_speaker=str(g("MOTION_STRIP_SPEAKER") or ""),
            h3_cfg=dict(g("H3_CFG") or {}),
            strict_cinematography=bool(g("STRICT_CINEMATOGRAPHY", False)),
            wardrobe_plan=dict(g("WARDROBE_PLAN") or {}),
            prop_bible=dict(g("PROP_BIBLE") or {}),
            scene_bible=dict(g("SCENE_BIBLE") or {}),
            chain_scene_keyframes=bool(g("CHAIN_SCENE_KEYFRAMES", True)),
            auto_first_frame=bool(g("AUTO_FIRST_FRAME", False)),
            film_finish=film_finish_val,
            trim_dead_air=bool(g("TRIM_DEAD_AIR", False)),
            scene_transition=str(g("SCENE_TRANSITION") or "").strip().lower(),
            foley_volume=float(g("FOLEY_VOLUME", 0.85)),
            prev_episode_script=(Path(g("PREV_EPISODE_SCRIPT")) if g("PREV_EPISODE_SCRIPT") else None),
            characters_meta=list(g("CHARACTERS_META") or []),
            face_closeup_refs=bool(g("FACE_CLOSEUP_REFS", True)),
            min_takes=int(g("MIN_TAKES", 3)),
            draft_takes=int(g("DRAFT_TAKES", int(os.environ.get("FILMKIT_TURBO_DRAFT_TAKES") or 0))),
            refine_takes=max(1, int(g("REFINE_TAKES", 1))),
            turbo_lora=str(g("TURBO_LORA") or os.environ.get("FILMKIT_TURBO_LORA") or "").strip(),
            turbo_direct=bool(g("TURBO_DIRECT", False)),
            selective_face_refine=bool(g("SELECTIVE_FACE_REFINE", os.environ.get("FILMKIT_SELECTIVE_FACE_REFINE", "0") in ("1", "true", "on"))),
            face_refine_min_sim=float(g("FACE_REFINE_MIN_SIM", 0.72)),
            upscale_matte_blend=bool(g("UPSCALE_MATTE_BLEND", os.environ.get("FILMKIT_UPSCALE_MATTE_BLEND", "0") in ("1", "true", "on"))),
            chain_scene_tail_frames=int(g("CHAIN_SCENE_TAIL_FRAMES", int(os.environ.get("FILMKIT_CHAIN_TAIL_FRAMES") or 0))),
            extra_loras=list(g("EXTRA_LORAS") or []),
            upscale_engine=str(g("UPSCALE_ENGINE") or os.environ.get("FILMKIT_UPSCALE_ENGINE") or "seedvr2").strip().lower(),
            allow_long_scene_windows=bool(g("ALLOW_LONG_SCENE_WINDOWS", False)),
            output_fps=max(12, min(60, int(g("OUTPUT_FPS", int(os.environ.get("FILMKIT_OUTPUT_FPS") or 24))))),
            cinema_audio_polish=bool(g("CINEMA_AUDIO_POLISH", os.environ.get("FILMKIT_CINEMA_AUDIO_POLISH", "0") in ("1", "true", "on"))),
            multi_angle_refs=bool(g("MULTI_ANGLE_REFS", True)),
            auto_angle_refs=bool(g("AUTO_ANGLE_REFS", False)),
            h3_spectrum=str(g("H3_SPECTRUM") or os.environ.get("FILMKIT_H3_SPECTRUM") or "auto").strip().lower(),
            save_video_latent=bool(g("SAVE_VIDEO_LATENT", True)),
            neural_foley=bool(g("NEURAL_FOLEY", False)),
            draft_latent_refine=bool(g("DRAFT_LATENT_REFINE", os.environ.get("FILMKIT_DRAFT_LATENT_REFINE", "1") not in ("0", "false", "off"))),
            draft_refine_denoise=max(0.20, min(1.0, float(g("DRAFT_REFINE_DENOISE", float(os.environ.get("FILMKIT_DRAFT_REFINE_DENOISE") or 0.52))))),
            draft_early_stop=bool(g("DRAFT_EARLY_STOP", os.environ.get("FILMKIT_DRAFT_EARLY_STOP", "1") not in ("0", "false", "off"))),
            scene_color_match=bool(g("SCENE_COLOR_MATCH", os.environ.get("FILMKIT_SCENE_COLOR_MATCH", "0") in ("1", "true", "on"))),
            scene_color_match_strength=max(0.0, min(0.85, float(g("SCENE_COLOR_MATCH_STRENGTH", 0.38)))),
            auto_character_loras=bool(g("AUTO_CHARACTER_LORAS", os.environ.get("FILMKIT_AUTO_CHAR_LORAS", "1") not in ("0", "false", "off"))),
            lora_dir=Path(g("LORA_DIR") or os.environ.get("FILMKIT_LORA_DIR") or (ROOT / "films" / "_loras")),
            character_lora_prefix=str(g("CHARACTER_LORA_PREFIX") or "").strip(),
            character_lora_strength=max(0.1, min(1.2, float(g("CHARACTER_LORA_STRENGTH", 0.72)))),
            scene_voice_timbre_min_sim=max(0.35, min(0.85, float(g("SCENE_VOICE_TIMBRE_MIN_SIM", 0.50)))),
            ending_style=str(g("ENDING_STYLE") or os.environ.get("FILMKIT_ENDING_STYLE") or "fade").strip().lower(),
            auto_impact_sfx=bool(g("AUTO_IMPACT_SFX", os.environ.get("FILMKIT_AUTO_IMPACT_SFX", "0") in ("1", "true", "on"))),
            audio_vacuum=bool(g("AUDIO_VACUUM", os.environ.get("FILMKIT_AUDIO_VACUUM", "0") in ("1", "true", "on"))),
            acoustic_space_match=bool(g("ACOUSTIC_SPACE_MATCH", os.environ.get("FILMKIT_ACOUSTIC_SPACE_MATCH", "0") in ("1", "true", "on"))),
            audio_jcut_sec=max(0.0, min(0.55, float(g("AUDIO_JCUT_SEC", float(os.environ.get("FILMKIT_AUDIO_JCUT_SEC") or 0.0))))),
            audio_lcut_sec=max(0.0, min(0.65, float(g("AUDIO_LCUT_SEC", float(os.environ.get("FILMKIT_AUDIO_LCUT_SEC") or 0.0))))),
        )

    def person(self, ref_key: str) -> str:
        return self.person_of.get(ref_key, ref_key)

    def resolution_768p(self) -> tuple[int, int]:
        return {"landscape": (1344, 768), "square": (1024, 1024)}.get(self.aspect, (768, 1344))

    def resolution_1080p(self, src_size: tuple[int, int] | None = None) -> tuple[int, int]:
        """按 768P（或指定源画幅）比例等比映射到短边 1080 偶数画幅，避免 SeedVR2 1080x1890 被二次拉伸到 1080x1920 糊化。"""
        if src_size is not None and len(src_size) == 2 and int(src_size[0]) > 0 and int(src_size[1]) > 0:
            sw, sh = int(src_size[0]), int(src_size[1])
        elif self.h3_cfg.get("width") and self.h3_cfg.get("height"):
            sw, sh = int(self.h3_cfg["width"]), int(self.h3_cfg["height"])
        else:
            sw, sh = self.resolution_768p()
        if sw <= 0 or sh <= 0:
            sw, sh = self.resolution_768p()
        scale = 1080.0 / float(min(sw, sh))
        w = max(2, int(round(sw * scale / 2.0)) * 2)
        h = max(2, int(round(sh * scale / 2.0)) * 2)
        return (w, h)

    def face_refs_for(self, shot: dict[str, Any]) -> list[str]:
        """该镜要查脸的参考照 key：主角色在前，同一个人只取一张；无脸空镜/道具大特写返回空列表（绝不 KeyError）。"""
        if shot.get("no_face"):
            return []
        primary_k = str(shot.get("arcface_ref") or "").strip()
        raw_refs = [str(k).strip() for k in (shot.get("refs") or []) if str(k).strip()]
        keys = ([primary_k] if primary_k else []) + [k for k in raw_refs if k != primary_k]
        fg_skip = {str(k).strip() for k in (shot.get("ots_foreground_refs") or []) if str(k).strip()}
        out: list[str] = []
        seen: set[str] = set()
        for k in keys:
            if k in fg_skip:
                continue
            p = self.person(k)
            if p in seen or k not in self.ref_files:
                continue
            seen.add(p)
            out.append(k)
        return out


def normalize_scene_shot(s: dict[str, Any]) -> dict[str, Any]:
    """整场戏条目（含 beats）补齐通用字段：台词合并、首位说话人、默认不裁剪、时长对齐 H3 官方 17k+5 帧网格（124~362 帧，最高 15.08 秒）。"""
    from filmkit import cinematography as cine

    if not isinstance(s, dict) or not cine.is_scene_shot(s):
        return s
    out = dict(s)
    beats = list(out.get("beats") or [])
    if not str(out.get("line") or "").strip():
        out["line"] = cine.scene_line_text(out)
    first_spk = next((str(b.get("speaker") or "").strip() for b in beats if str(b.get("speaker") or "").strip()), "")
    out.setdefault("speaker", first_spk)
    first_focus = next((str(b.get("focus") or b.get("speaker") or "").strip() for b in beats if str(b.get("focus") or b.get("speaker") or "").strip()), "")
    out.setdefault("arcface_ref", first_focus)
    # 多拍整场戏（>=2 拍）因内含 [Shot 2] At X.XXs 硬切时间锚点默认不裁首尾；单拍聚焦有声镜允许 trim_dead_air 裁去说完话后的空白发呆
    out.setdefault("no_trim", len(beats) >= 2 or not bool(str(out.get("line") or "").strip()))
    out.setdefault("shot_scale", str(beats[0].get("scale") or "medium") if len(beats) == 1 else "medium")
    max_k = H3_SCENE_LONG_MAX_K if bool(out.get("context_windows") or out.get("allow_long_scene")) else H3_SCENE_MAX_K
    is_silent_insert = (
        len(beats) == 1
        and not bool(str(out.get("line") or "").strip())
        and (bool(out.get("reaction_cut")) or bool(out.get("no_face")) or bool(beats[0].get("no_face")))
    )
    is_fast_spoken = len(beats) == 1 and bool(out.get("fast_cut"))
    min_k = H3_SILENT_INSERT_MIN_K if is_silent_insert else (H3_FAST_SPOKEN_MIN_K if is_fast_spoken else H3_SCENE_MIN_K)
    if out.get("length"):
        raw_len = int(out["length"])
        k = max(min_k, min(max_k, int(round((raw_len - 5) / 17.0))))
        out["length"] = 17 * k + 5
    else:
        sec = float(out.get("duration") or (3.75 if is_silent_insert else 10.0))
        k = max(min_k, min(max_k, int(round((sec * 24 - 5) / 17.0))))
        out["length"] = 17 * k + 5
    out["duration"] = round(int(out["length"]) / 24.0, 2)
    return out


def load_spec(script_path: str | Path) -> tuple[FilmSpec, ModuleType]:
    path = Path(script_path).resolve()
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    # v6.1.0：原生支持直接加载标准 filmkit.spec/v6 YAML/JSON 规格，彻底摆脱手工单集 Python 脚本
    if path.suffix.lower() in (".yaml", ".yml", ".json"):
        from filmkit import production_spec

        raw_spec = production_spec.load_spec_file(path)
        fspec = production_spec.spec_to_film_spec(raw_spec, root_dir=ROOT)
        stub_mod = ModuleType(f"filmkit_spec_{path.stem}")
        stub_mod.SPEC = raw_spec
        return fspec, stub_mod
    spec_obj = importlib.util.spec_from_file_location(f"filmkit_prod_{path.stem}", path)
    mod = importlib.util.module_from_spec(spec_obj)
    assert spec_obj and spec_obj.loader
    spec_obj.loader.exec_module(mod)
    return FilmSpec.from_module(mod), mod


def resolve_production_shot_engine(
    spec: FilmSpec,
    shot: dict[str, Any],
    comfy_url: str | None = None,
) -> dict[str, Any]:
    """为 production.py 单镜决定执行引擎：默认 comfy_h3，开启混合路由或单镜指定覆盖时走 hybrid_router 统一分流。"""
    ov = str(shot.get("engine_override") or "").strip().lower()
    if not spec.hybrid_routing_enabled and not ov:
        return {"engine": "comfy_h3", "reason": "production_default_h3"}
    from filmkit.serve.engine_adapters.hybrid_router import select_shot_engine

    st = {
        "comfy_host": (comfy_url or "").strip(),
        "video_i2v_engine": "auto",
        "hybrid_routing_enabled": True,
        "hybrid_routing_policy": str(spec.hybrid_routing_policy or "balanced"),
        **(spec.hybrid_settings or {}),
    }
    return select_shot_engine(shot, st)


# ---------------------------------------------------------------- 质检选片（纯函数，便于测试）
def judge_candidate(
    shot: dict[str, Any],
    identity: dict[str, Any],
    face_keys: list[str],
    *,
    vlm_ok: bool,
    asr_ok: bool,
    events_ok: bool = True,
    missing_events: list[str] | None = None,
    costar_min_id: float = 0.50,
    presence_min: float = 0.60,
    allow_cinematic_push_in: bool | None = None,
) -> dict[str, Any]:
    """判一条候选是否合格：ASR、画面质检都过，主角色像本人，同框配角也像且在画合理。

    景别自适应与双人同框智能区分（v3.2.1）：
    - 无脸道具大特写（extreme_closeup / no_face / face_keys 为空）：跳过人脸相似度校验，避免误杀插入特写；
    - 广角全景/中远景（wide / medium_wide）：小脸自动放宽至 min(min_id, 0.52) 与 presence >= 0.40；
    - 过肩正反打（ots）：忽略 ots_foreground_refs 前景背影，3/4 侧脸主讲人门禁放宽至 min(min_id, 0.62)；
    - 双人顺滑推近：未设置 lock_two_shot=True 时，开场副角色清晰入画且主讲人稳健在画，则视为电影感推近放行。
    """
    from filmkit import cinematography as cine

    scale = cine.infer_shot_scale(shot)
    per_ref = identity.get("per_ref") or []
    by_key = {face_keys[i]: per_ref[i] for i in range(min(len(face_keys), len(per_ref)))}
    reasons: list[str] = []
    primary = by_key.get(face_keys[0]) if face_keys else None
    primary_mean = float((primary or {}).get("mean") or 0.0)
    primary_pres = float((primary or {}).get("presence") or 0.0)
    skip_face_for_scale = (
        bool(shot.get("no_face"))
        or bool(shot.get("offscreen") or shot.get("voice_over"))
        or (scale == "extreme_closeup" and not shot.get("arcface_ref"))
        or (not face_keys)
    )
    id_no_face = bool(identity.get("no_face_detected")) or (
        not bool(identity.get("skipped"))
        and identity.get("detected_frames") is not None
        and int(identity.get("detected_frames") or 0) == 0
    )
    id_skipped = (bool(identity.get("skipped")) and not id_no_face) or skip_face_for_scale
    base_min_id = float(shot.get("min_id", 0.72))
    if scale in ("wide", "medium_wide"):
        min_id = min(base_min_id, 0.52)
        eff_presence_min = min(presence_min, 0.40)
        eff_costar_min = min(costar_min_id, 0.42)
    elif scale == "two_shot":
        min_id = min(base_min_id, 0.55)
        eff_presence_min = min(presence_min, 0.45)
        eff_costar_min = min(costar_min_id, 0.44)
    elif scale == "ots":
        min_id = min(base_min_id, 0.62)
        eff_presence_min = min(presence_min, 0.55)
        eff_costar_min = min(costar_min_id, 0.45)
    else:
        min_id = base_min_id
        eff_presence_min = presence_min
        eff_costar_min = costar_min_id

    lock_two_shot = bool(shot.get("lock_two_shot", False))
    if allow_cinematic_push_in is None:
        allow_cinematic_push_in = (not lock_two_shot) and bool(shot.get("allow_push_in", True))
    cinematic_push_in = False

    if not asr_ok:
        reasons.append("ASR 台词未达标")
    if not events_ok:
        miss_list = [str(x).strip() for x in (missing_events or []) if str(x).strip()]
        reasons.append("未演出必达物理动作：" + "、".join(miss_list) if miss_list else "未演出必达物理动作")
    if not vlm_ok:
        reasons.append("画面质检未通过")
    if not id_skipped and primary is not None:
        if primary_mean < min_id:
            reasons.append(f"主角色[{face_keys[0]}]相似度 {primary_mean:.3f} < {min_id:.2f}")
        for k in face_keys:
            pr = by_key.get(k) or {}
            if pr.get("no_face_detected") or (not pr.get("skipped") and pr.get("detected_frames") == 0):
                reasons.append(f"角色[{k}]0帧检出人脸")
                continue
            if pr.get("skipped"):
                reasons.append(f"角色[{k}]没检测到脸")
                continue
            mean_v = float(pr.get("mean") or 0.0)
            pres_v = float(pr.get("presence") or 0.0)
            if k != face_keys[0]:
                # 检查是否属于「开场双人建立 + 后半段顺滑推近主讲人特写」
                per_frame = [float(x) for x in (pr.get("per_frame") or []) if x is not None]
                opening_peak = max(per_frame[:2]) if per_frame else float(pr.get("max") or 0.0)
                is_push_in = (
                    allow_cinematic_push_in
                    and primary_mean >= min_id
                    and primary_pres >= 0.80
                    and opening_peak >= eff_costar_min
                    and pres_v >= 0.20
                )
                if is_push_in:
                    cinematic_push_in = True
                    continue
                if mean_v < eff_costar_min:
                    reasons.append(f"同框角色[{k}]相似度 {mean_v:.3f} < {eff_costar_min:.2f}")
            if pres_v < eff_presence_min:
                reasons.append(f"角色[{k}]只在 {pres_v * 100:.0f}% 的抽帧里出现（被挤出画面）")
    return {
        "passed": not reasons,
        "reasons": reasons,
        "primary_mean": round(primary_mean, 4),
        "cinematic_push_in": cinematic_push_in,
        "shot_scale": scale,
    }


def _beat_for_pb(shot: dict[str, Any], pb: dict[str, Any]) -> dict[str, Any]:
    beats = list(shot.get("beats") or [])
    bi = int(pb.get("beat") or 0)
    return beats[bi - 1] if 1 <= bi <= len(beats) else {}


def _is_beat_face_exempt(shot: dict[str, Any], pb: dict[str, Any]) -> bool:
    """无脸镜、远景/中远景或画外音/内心独白豁免正脸 ArcFace 硬否决。"""
    beat = _beat_for_pb(shot, pb)
    scale = str(pb.get("scale") or beat.get("scale") or shot.get("shot_scale") or "").strip().lower()
    if scale in ("wide", "medium_wide"):
        return True
    if bool(pb.get("no_face") or beat.get("no_face") or shot.get("no_face")):
        return True
    if bool(
        pb.get("offscreen") or beat.get("offscreen") or shot.get("offscreen")
        or pb.get("voice_over") or beat.get("voice_over") or shot.get("voice_over")
    ):
        return True
    return False


def _pb_is_no_face_detected(pb: dict[str, Any]) -> bool:
    return bool(pb.get("no_face_detected")) or (
        not bool(pb.get("skipped"))
        and pb.get("detected_frames") is not None
        and int(pb.get("detected_frames") or 0) == 0
    )


def judge_scene_candidate(
    shot: dict[str, Any],
    scene_ident: dict[str, Any],
    *,
    vlm_ok: bool,
    asr_ok: bool,
    events_ok: bool = True,
    missing_events: list[str] | None = None,
) -> dict[str, Any]:
    """整场戏判定：按镜头分段查脸（每段只查该镜的主体角色），远景小脸自动放宽；0 帧检出人脸必须拦截；全部镜头达标 + ASR + 画面质检才算合格。"""
    reasons: list[str] = []
    if not asr_ok:
        reasons.append("ASR 台词未达标")
    if not events_ok:
        miss = [str(x).strip() for x in (missing_events or []) if str(x).strip()]
        reasons.append("未演出必达物理动作：" + "、".join(miss) if miss else "未演出必达物理动作")
    if not vlm_ok:
        reasons.append("画面质检未通过")
    base_min = float(shot.get("min_id", 0.65))
    means: list[float] = []
    for pb in scene_ident.get("per_beat") or []:
        pb_no_face_det = _pb_is_no_face_detected(pb)
        if pb.get("skipped") and not pb_no_face_det:
            continue
        scale = str(pb.get("scale") or "").strip().lower()
        eyeline = str(pb.get("eyeline") or "").strip().lower()
        mean_v = float(pb.get("mean") or 0.0)
        pres_v = float(pb.get("presence") or 0.0)
        if mean_v > 0.0:
            means.append(mean_v)
        # 28mm/35mm 远景/中远景、无脸道具镜或画外音镜不做正脸 ArcFace 硬否决
        if _is_beat_face_exempt(shot, pb):
            continue
        if pb_no_face_det:
            means.append(0.0)
            reasons.append(f"镜{pb['beat']}[{pb['key']}]0帧检出人脸（presence=0.0，无人或严重脱画）")
            continue
        min_id = float(pb.get("min_id") or base_min)
        pres_min = 0.5
        if scale == "two_shot":
            min_id = min(min_id, 0.38)
            pres_min = 0.34
        elif scale == "ots" or eyeline in ("off_left", "off_right", "profile_left", "profile_right", "each_other", "near_axis"):
            # 3/4 侧脸与过肩反打比对正面定妆照时 ArcFace 天然低 0.12~0.18，避免偏袒僵硬正脸死盯镜头
            min_id = min(min_id, 0.48)
        elif scale == "medium":
            min_id = min(min_id, 0.54)
        if pres_v < pres_min:
            reasons.append(f"镜{pb['beat']}[{pb['key']}]只在 {pres_v * 100:.0f}% 的抽帧里露脸")
        elif mean_v < min_id:
            reasons.append(f"镜{pb['beat']}[{pb['key']}]相似度 {mean_v:.3f} < {min_id:.2f}")
        cs_id_floor = 0.32 if scale == "two_shot" else 0.40
        for cs in pb.get("costars") or []:
            cs_no_face_det = _pb_is_no_face_detected(cs)
            if cs.get("skipped") and not cs_no_face_det:
                continue
            if cs_no_face_det:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]0帧检出人脸")
                continue
            cs_pres = float(cs.get("presence") or 0.0)
            cs_mean = float(cs.get("mean") or 0.0)
            if cs_pres < 0.34:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]只在 {cs_pres * 100:.0f}% 的抽帧里露脸")
            elif cs_mean < cs_id_floor:
                reasons.append(f"镜{pb['beat']}同框[{cs['key']}]相似度 {cs_mean:.3f} < {cs_id_floor:.2f}")
    return {
        "passed": not reasons,
        "reasons": reasons,
        "primary_mean": round(min(means), 4) if means else 0.0,
        "beat_mean": round(sum(means) / len(means), 4) if means else 0.0,
        "cinematic_push_in": False,
        "shot_scale": "scene",
    }


def score_scene_identity(spec: "FilmSpec", shot: dict[str, Any], clip: Path, ff: str, fp: str) -> dict[str, Any]:
    """整场戏按 beats 时间窗切段，每段用该镜主体角色的定妆照做多帧 ArcFace（two_shot 同步核验同框第二角色）。"""
    from filmkit import cinematography as cine
    from filmkit.pipeline import vlm_qc

    total = float(vid.probe_duration(clip, ff, fp) or (int(shot.get("length") or 243) / 24.0))
    per_beat: list[dict[str, Any]] = []
    shot_refs = [str(rk).strip() for rk in (shot.get("refs") or []) if str(rk).strip() in spec.ref_files]
    with tempfile.TemporaryDirectory(prefix="filmkit_scene_id_") as td:
        for bi, (b, (st, en)) in enumerate(zip(shot.get("beats") or [], cine.scene_beat_windows(shot, total)), start=1):
            key = str(b.get("focus") or b.get("speaker") or "").strip()
            if not key and not b.get("no_face") and shot_refs:
                key = shot_refs[0]
            scale = str(b.get("scale") or "").strip().lower() or cine.infer_shot_scale({"action": str(b.get("camera") or "")})
            is_no_face = bool(b.get("no_face") or shot.get("no_face"))
            is_offscreen = bool(b.get("offscreen") or shot.get("offscreen") or b.get("voice_over") or shot.get("voice_over"))
            if is_no_face or is_offscreen or b.get("id_check") is False or not key or key not in spec.ref_files:
                per_beat.append({"beat": bi, "key": key, "skipped": True, "no_face": is_no_face, "offscreen": is_offscreen})
                continue
            a, z = st + 0.25, en - 0.2
            if z - a < 0.6:
                a, z = st, en
            seg = Path(td) / f"beat_{bi:02d}.mp4"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{a:.3f}", "-to", f"{z:.3f}", "-i", str(clip), "-an", "-c:v", "libx264", "-crf", "16", str(seg)])
            check_keys = [key]
            if scale == "two_shot":
                for crk in (b.get("listener"), b.get("speaker"), *shot_refs):
                    if crk in shot_refs and crk != key and crk not in check_keys:
                        check_keys.append(crk)
                        break
            r = vlm_qc.score_clip_identity_multi([spec.ref_files[k] for k in check_keys], seg, frames=6, ffmpeg=ff, ffprobe=fp)
            detector_skipped = bool(r.get("skipped"))
            prs = list(r.get("per_ref") or [{}])
            pr = prs[0] if prs else {}
            costars_res = []
            for ck, cpr in zip(check_keys[1:], prs[1:]):
                c_nf = bool(cpr.get("no_face_detected")) and not detector_skipped
                c_sk = detector_skipped or (bool(cpr.get("skipped")) and not c_nf and not cpr.get("mean"))
                costars_res.append({
                    "key": ck,
                    "mean": float(cpr.get("mean") or 0.0),
                    "presence": float(cpr.get("presence") or 0.0),
                    "detected_frames": int(cpr.get("detected_frames") or 0),
                    "no_face_detected": c_nf,
                    "skipped": c_sk,
                })
            pr_nf = bool(pr.get("no_face_detected")) and not detector_skipped
            pr_sk = detector_skipped or (bool(pr.get("skipped")) and not pr_nf and not pr.get("mean"))
            per_beat.append({
                "beat": bi, "key": key, "start": st, "end": en,
                "mean": float(pr.get("mean") or 0.0), "presence": float(pr.get("presence") or 0.0),
                "detected_frames": int(pr.get("detected_frames") or 0),
                "no_face_detected": pr_nf,
                "no_face": is_no_face, "offscreen": is_offscreen,
                "scale": scale, "eyeline": str(b.get("eyeline") or "").strip().lower(), "min_id": b.get("min_id"),
                "costars": costars_res,
                "skipped": pr_sk,
            })
    return {"per_beat": per_beat}


def score_scene_voice_timbre(
    ff: str,
    clip: Path,
    shot: dict[str, Any],
    cand_dur: float,
    anchors_local: dict[str, Path],
    *,
    min_sim: float = 0.50,
) -> dict[str, Any]:
    """整场戏逐角色声纹一致性门禁：按 beats 精确时间窗切片，分别比对各说话人与声纹锚点的相似度，防串声/变声。"""
    from filmkit import cinematography as cine
    from filmkit.pipeline import audio_sync

    if not anchors_local or not Path(clip).is_file():
        return {"passed": True, "skipped": True, "per_beat": [], "min_sim": 1.0, "mean_sim": 1.0}
    wins = cine.scene_beat_windows(shot, cand_dur)
    per_beat: list[dict[str, Any]] = []
    sims: list[float] = []
    failed_spks: list[str] = []
    with tempfile.TemporaryDirectory(prefix="filmkit_scene_vt_") as td:
        for bi, (b, (st, en)) in enumerate(zip(shot.get("beats") or [], wins), start=1):
            spk = str(b.get("speaker") or "").strip()
            line = str(b.get("line") or "").strip()
            anc = anchors_local.get(spk) if spk else None
            if not spk or not line or not anc or not Path(anc).is_file() or (en - st) < 0.8:
                continue
            seg_wav = Path(td) / f"beat_{bi:02d}_{spk}.wav"
            tone_low = str(b.get("tone") or "").lower()
            is_hushed = any(k in tone_low for k in ("whisper", "hushed", "耳语", "气声"))
            beat_min = min(float(min_sim), 0.25) if is_hushed else float(min_sim)
            try:
                vid.run([
                    ff, "-y", "-v", "error", "-ss", f"{max(0.0, st):.3f}", "-to", f"{max(st + 0.4, en):.3f}",
                    "-i", str(clip), "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", str(seg_wav),
                ])
                if not seg_wav.is_file() or seg_wav.stat().st_size < 4096:
                    continue
                res = audio_sync.compute_voice_timbre_similarity(ff, anc, seg_wav, min_sim=beat_min)
            except Exception:
                continue
            if res.get("skipped"):
                continue
            sim_v = float(res.get("similarity") or 0.0)
            ok_v = bool(res.get("passed", sim_v >= beat_min))
            sims.append(sim_v)
            per_beat.append({"beat": bi, "speaker": spk, "similarity": round(sim_v, 4), "passed": ok_v})
            if not ok_v:
                failed_spks.append(f"镜{bi}[{spk}]音色={sim_v:.2f}<{beat_min:.2f}")
    if not sims:
        return {"passed": True, "skipped": True, "per_beat": [], "min_sim": 1.0, "mean_sim": 1.0}
    return {
        "passed": len(failed_spks) == 0,
        "skipped": False,
        "per_beat": per_beat,
        "min_sim": round(min(sims), 4),
        "mean_sim": round(sum(sims) / len(sims), 4),
        "issues": failed_spks,
    }


def _apply_auto_character_loras(
    spec: "FilmSpec",
    client: Any,
    refs: list[str],
    shot_cfg: dict[str, Any],
    prompt: str,
) -> tuple[dict[str, Any], str]:
    """自动按出场角色挂载 films/_loras 下已练好且远端 ComfyUI 已同步的角色 H3 LoRA 并注入触发词（零手写配置）。"""
    if not spec.auto_character_loras or os.environ.get("FILMKIT_AUTO_CHAR_LORAS", "1") in ("0", "false", "off"):
        return shot_cfg, prompt
    if not refs or not spec.lora_dir or not spec.lora_dir.is_dir():
        return shot_cfg, prompt
    from filmkit.pipeline import h3_lora_trainer as hlt

    prefixes: list[str] = []
    if spec.character_lora_prefix:
        prefixes.append(spec.character_lora_prefix)
    if spec.project_slug:
        prefixes.append(spec.project_slug)
        # 兼容同项目常见拼音缩写前缀（如 xuanquan_zhi -> xqz），严禁跨项目误挂同名简称（如把 xqz_shen 挂到 day30_deed_reversal）
        parts = [p for p in spec.project_slug.replace("-", "_").split("_") if p]
        if len(parts) >= 2:
            initials = "".join(p[0] for p in parts)
            if initials and initials not in prefixes:
                prefixes.append(initials)
        for p in spec.lora_dir.glob("*_h3*.safetensors"):
            stem_pref = p.name.split("_")[0]
            if (
                stem_pref
                and stem_pref not in prefixes
                and hlt.is_same_project_lora_prefix(stem_pref, spec.project_slug)
                and any(p.name.startswith(f"{stem_pref}_{r}_") for r in refs)
            ):
                prefixes.append(stem_pref)
    if not prefixes:
        prefixes.append("")

    found_loras: list[tuple[str, float]] = []
    found_trigs: list[str] = []
    seen_char_lora: set[str] = set()
    for pref in prefixes:
        ls, ts = hlt.resolve_auto_character_loras(refs, spec.lora_dir, pref, strength=float(spec.character_lora_strength))
        for (ln, st_v), tg in zip(ls, ts):
            if ln not in seen_char_lora:
                seen_char_lora.add(ln)
                found_loras.append((ln, st_v))
                found_trigs.append(tg)
    if not found_loras:
        return shot_cfg, prompt

    remote_loras: set[str] = set()
    try:
        if client is not None and hasattr(client, "object_info"):
            oi = client.object_info("LoraLoaderModelOnly")
            node_oi = (oi.get("LoraLoaderModelOnly") if (isinstance(oi, dict) and "LoraLoaderModelOnly" in oi) else oi) or {}
            req_in = node_oi.get("input", {}).get("required", {}) if isinstance(node_oi, dict) else {}
            ln_spec = req_in.get("lora_name")
            if isinstance(ln_spec, list) and ln_spec and isinstance(ln_spec[0], list):
                remote_loras = {str(x) for x in ln_spec[0]}
    except Exception:
        remote_loras = set()

    cur_loras = list(shot_cfg.get("loras") or [])
    existing_names = {str(x.get("name") if isinstance(x, dict) else (x[0] if isinstance(x, (list, tuple)) else x)) for x in cur_loras}
    add_loras: list[tuple[str, float]] = []
    add_trigs: list[str] = []
    for (ln, st_v), tg in zip(found_loras, found_trigs):
        if remote_loras and ln not in remote_loras:
            continue
        if ln not in existing_names:
            add_loras.append((ln, st_v))
            existing_names.add(ln)
        if tg and tg not in prompt:
            add_trigs.append(tg)
    out_cfg = dict(shot_cfg)
    if add_loras:
        out_cfg["loras"] = _merge_lora_stack(cur_loras + add_loras)
    out_prompt = (", ".join(add_trigs) + ", " + prompt) if add_trigs else prompt
    return out_cfg, out_prompt


def scene_qc_context(shot: dict[str, Any]) -> str:
    """给视觉质检说明这是计划内多镜头整场戏或单拍聚焦镜：计划切点与双人同框倾听角色均属正常，只罚计划外跳切、换景与崩坏。"""
    from filmkit import cinematography as cine

    beats = list(shot.get("beats") or [])
    wins = cine.scene_beat_windows(shot)
    def blocking(beat):
        prop = beat.get("prop_state") or shot.get("prop_state") or ""
        previous = shot.get("previous_prop_state") if beats and beat is beats[0] and not shot.get("break_continuity") else ""
        action = str(beat.get("action") or "")[:140]
        reaction = str(beat.get("reaction") or (beat.get("micro_acting") if shot.get("reaction_cut") else "") or "")
        return (f"Action: {action}. Speaker: {beat.get('speaker', '')}, listener: {beat.get('listener', '')}, "
                f"line: {str(beat.get('line') or '')[:65]}. "
                + (f"Check the reaction: {reaction[:130]}. " if reaction and reaction not in action else "")
                + (f"Prior prop if visible: {str(previous)[:120]}. " if previous else "")
                + (f"Check prop appearance and ownership: {str(prop)[:160]}." if prop else ""))
    if len(wins) <= 1:
        b0 = beats[0] if beats else {}
        sc0 = str(b0.get("scale") or shot.get("shot_scale") or "").strip().lower()
        two_note = (
            " Planned TWO-SHOT. Only the speaker talks. Allow quiet listening but check for a motivated response. Flag a rigid, unchanging grin, mimed speech or a reaction opposite to the action."
            if sc0 == "two_shot"
            else ""
        )
        return (
            f"[SINGLE CONTINUOUS FOCUSED SHOT] Unbroken single camera take ({wins[0][0]:.1f}-{wins[0][1]:.1f}s): {str(b0.get('camera') or '')[:140]}.{two_note} "
            f"{blocking(b0)} Penalize mid-shot jump cuts, extra limbs, garbled props, or face/costume drift. "
            f"Location: {str(shot.get('location_desc') or shot.get('location') or '')[:160]}."
        )[:2400]
    cuts = ", ".join(f"{w[0]:.1f}s" for w in wins[1:]) or "none"
    lines = []
    for i, (b, w) in enumerate(zip(beats, wins), start=1):
        lines.append(f"Shot {i} ({w[0]:.1f}-{w[1]:.1f}s): {str(b.get('camera') or '')[:80]} {blocking(b)}")
    return (
        f"[PLANNED MULTI-SHOT SCENE] This single clip intentionally contains {len(wins)} shots with planned hard cuts at {cuts}. "
        "These planned cuts and motivated camera moves (tracking, push-in, arc, handheld drift) are CORRECT: do NOT lower framing_score for them. "
        "Score framing only within each shot. Penalize: unplanned extra cuts, location or time-of-day jumps between shots (e.g. outdoor dusk suddenly indoors or daytime), "
        "face/costume drift of the same character across shots, crossfade ghosting, artifacts, stiff mannequin faces. "
        f"Location: {str(shot.get('location_desc') or shot.get('location') or '')[:160]}.\n" + "\n".join(lines)
    )[:2400]


_PLANNED_CAM_MOVE_RE = re.compile(
    r"\b(?:dolly(?:[-_ ](?:in|out))?|pan(?:ning)?|track(?:ing)?|pull(?:ing)?[-_ ]?(?:back|out)|orbit(?:ing)?|push[-_ ]?in|crane|steadicam|truck(?:ing)?)\b",
    re.I,
)


def _normalize_fl2va_prompt(prompt: str) -> str:
    """路由到 fl2va（MiniMaxH3ImageToVideo，无 ref_images 端口）时，将 <Picture 1> 首帧与布光引用规范化为 'the opening frame'（零悬空令牌）。"""
    if not prompt or "<Picture" not in prompt:
        return prompt
    out = re.sub(
        r"For the target video,\s*at 0\.00 seconds into the target video,\s*<Picture\s*1>\s*\(from \[Shot 1\]\)\s*is fully referenced\.?",
        "Begin directly from the opening frame and continue naturally from it.",
        prompt,
    )
    out = re.sub(r"<Picture\s*1>\s*\(from \[Shot 1\]\)", "the opening frame", out)
    out = re.sub(r"<Picture\s*1>", "the opening frame", out)
    return out


def build_scene_reroll_prompt(
    original_prompt: str,
    fix_hint: str = "",
    *,
    single_beat: bool = False,
    no_face: bool = False,
    shot: dict[str, Any] | None = None,
) -> str:
    """整场戏重抽：补充同一地点、人脸与定妆一致及质检修正；无脸道具镜不塞人脸提示，有计划运镜的单拍镜不强锁静态机位。"""
    base = (original_prompt or "").rstrip()
    beats = list((shot or {}).get("beats") or [])
    is_no_face = bool(
        no_face
        or (shot and shot.get("no_face"))
        or (beats and all(bool(b.get("no_face")) for b in beats))
    )
    if is_no_face:
        add = " Keep every shot in the same location, lighting, and prop appearance, no crossfades."
    else:
        add = " Keep every shot in the same location and lighting, keep every character's face and costume identical to their reference picture, no crossfades."
    if single_beat:
        cam_sources = [base.split("\noverall_soundscape:", 1)[0]]
        if shot:
            cam_sources.extend(
                str(shot.get(k) or "") for k in ("camera", "camera_move", "motion")
            )
            if beats:
                cam_sources.extend(str(beats[0].get(k) or "") for k in ("camera", "camera_move", "motion"))
        has_planned_move = bool(_PLANNED_CAM_MOVE_RE.search(" ".join(cam_sources)))
        if has_planned_move:
            add += " Hold ONE unbroken continuous camera take following the planned camera movement smoothly without mid-shot jump cuts."
        else:
            add += " Hold ONE unbroken continuous camera take matching the opening frame's shot scale and framing without mid-shot jump cuts or abrupt zoom-ins."
    hint = (fix_hint or "").strip()
    if hint:
        add += f" QC correction: {hint}."
    marker = "\noverall_soundscape:"
    if marker in base:
        head, tail = base.split(marker, 1)
        return head.rstrip() + add + marker + tail
    return base + add


def _dynamics_rank_bonus(dyn: dict[str, Any] | None) -> float:
    """将客观动态自然度与 Google GNM 729 点演艺/真口型同步折算为 0~10 选片分加减分（与 balanced_candidate_score 同量纲），
    杜绝僵硬木偶/腹语/弱口型草稿靠微小 ArcFace 抖动压过真口型生动表演，同时封顶全局光流正向加分防乱推镜反超稳健构图。"""
    if not dyn or dyn.get("skipped"):
        return 0.0
    # 动态分上限封顶 0.75：稳健构图与狂推镜在正向加分上平权，只对真正卡顿/抖动/僵死扣分
    capped_dyn = min(0.75, float(dyn.get("dynamics_score") or 0.75))
    bonus = (capped_dyn - 0.72) * 1.8
    if dyn.get("motion_smoothness") is not None and float(dyn["motion_smoothness"]) < 0.55:
        bonus -= 0.6
    if dyn.get("stiff_flag"):
        bonus -= 1.2
    if dyn.get("unplanned_cut_flag"):
        bonus -= 2.0
    if dyn.get("burned_subtitle_flag"):
        bonus -= 2.2
    gnm = dyn.get("gnm_face") or {}
    if gnm and not gnm.get("skipped"):
        if gnm.get("lip_sync_score") is not None:
            lip_delta = max(-0.55, min(0.55, (float(gnm["lip_sync_score"]) - 0.65) * 1.2))
            bonus += lip_delta
        if gnm.get("lip_frozen_flag"):
            bonus -= 1.1
        if gnm.get("dead_stare_flag"):
            bonus -= 0.9
        if gnm.get("flat_expression_flag"):
            bonus -= 0.7
        if gnm.get("face_distortion_flag"):
            bonus -= 1.0
    return round(bonus, 4)


def _fast_take_acceptable(shot: dict[str, Any], rec: dict[str, Any]) -> bool:
    """快速版（--fast）高质快拍早停判据：
    1) 完整过审或待人工复核直接停；
    2) 默认模式下（除非设置 FILMKIT_FAST_STRICT_PASS=1），只要台词/声纹通过、无表演/机位硬伤（direction.acting_faults）、
       无必达动作缺失/文字乱码/单项崩坏（min_subscore < 5.0）、VLM >= 6.2 且应出镜主配角均检出人脸并过底线，即免跑第二遍。
    """
    if (rec.get("judge") or {}).get("passed") or rec.get("review_pending"):
        return True
    if os.environ.get("FILMKIT_FAST_STRICT_PASS", "0").strip().lower() in ("1", "true", "on"):
        return False
    if not bool(rec.get("asr_ok", True)):
        return False
    vlm = rec.get("vlm") or {}
    if not vlm.get("skipped"):
        if vlm_qc.review_score(vlm) < 6.2:
            return False
        if vlm.get("garbled_prop_text") is True:
            return False
        min_sub = vlm.get("min_subscore")
        if min_sub is None and isinstance(vlm.get("scores"), dict):
            num_scores = [float(v) for v in vlm["scores"].values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if num_scores:
                min_sub = min(num_scores)
        if min_sub is not None and float(min_sub) < 5.0:
            return False
        if vlm_qc.unverified_events(shot, vlm):
            return False
    if direction.acting_faults(shot, rec.get("dynamics") or {}):
        return False
    per_beats = list((rec.get("identity") or {}).get("per_beat") or [])
    for pb in per_beats:
        pb_nf = _pb_is_no_face_detected(pb)
        if pb.get("skipped") and not pb_nf:
            continue
        if _is_beat_face_exempt(shot, pb):
            continue
        if pb_nf:
            return False
        sc = str(pb.get("scale") or "").strip().lower()
        id_floor = 0.38 if sc == "two_shot" else (0.48 if sc == "ots" else 0.54)
        pres_floor = 0.34 if sc == "two_shot" else 0.50
        if float(pb.get("mean") or 0.0) < id_floor or float(pb.get("presence") or 0.0) < pres_floor:
            return False
        cs_floor = 0.32 if sc == "two_shot" else 0.40
        for cs in pb.get("costars") or []:
            cs_nf = _pb_is_no_face_detected(cs)
            if cs.get("skipped") and not cs_nf:
                continue
            if cs_nf or float(cs.get("mean") or 0.0) < cs_floor or float(cs.get("presence") or 0.0) < 0.34:
                return False
    return True


def _is_high_score_draft(rec: dict[str, Any]) -> bool:
    """Turbo 草稿早停门禁：已通过全部硬质检且 VLM>=7.2、ArcFace>=0.72、GNM>=0.88 且无僵硬/口型异常时提前进入精拍。"""
    if not (rec.get("judge", {}).get("passed") and rec.get("asr_ok") and rec.get("vlm_ok")):
        return False
    if float(rec.get("judge", {}).get("primary_mean") or 0.0) < 0.72:
        return False
    if vlm_qc.review_pending(rec.get("asr")) or vlm_qc.review_score(rec.get("vlm")) < 7.2:
        return False
    dyn = rec.get("dynamics") or {}
    if not dyn.get("skipped"):
        if dyn.get("stiff_flag") or dyn.get("unplanned_cut_flag") or dyn.get("burned_subtitle_flag"):
            return False
        gnm = dyn.get("gnm_face") or {}
        if gnm and not gnm.get("skipped"):
            if (
                gnm.get("lip_frozen_flag")
                or gnm.get("dead_stare_flag")
                or gnm.get("flat_expression_flag")
                or gnm.get("face_distortion_flag")
                or float(gnm.get("gnm_face_score") or 0.0) < 0.88
            ):
                return False
    return True


def _format_dynamics_log(dyn_res: dict[str, Any] | None) -> str:
    if not dyn_res or dyn_res.get("skipped"):
        return ""
    txt = (
        f" | DYN={dyn_res.get('dynamics_score', 0):.2f}"
        f"(动={dyn_res.get('dynamic_degree', 0):.2f}/滑={dyn_res.get('motion_smoothness', 0):.2f}/口型={dyn_res.get('av_sync_score', 0):.2f})"
    )
    if dyn_res.get("unplanned_cut_flag"):
        txt += f" [跳切!h3={float(dyn_res.get('min_hist_corr_3', 0)):.2f}]"
    if dyn_res.get("burned_subtitle_flag"):
        txt += f" [内烧字幕!p75={int(dyn_res.get('burned_sub_p75', 0))}]"
    gnm = dyn_res.get("gnm_face") or {}
    if gnm and not gnm.get("skipped"):
        txt += (
            f" GNM(神态={gnm.get('expression_liveliness', 0):.2f}/盯镜={float(gnm.get('gaze_stare_ratio', 0)) * 100:.0f}%"
            f"/完整={gnm.get('face_integrity', 0):.2f})"
        )
    return txt


def _is_turbo_run_cfg(cfg: dict[str, Any]) -> bool:
    """准确识别当前推理配置是否为 8 步 Turbo 草稿模式（兼容 lora 合并进 loras 栈并 pop('lora') 后的形态）。"""
    if int(cfg.get("steps") or 20) <= 10:
        return True
    single = str(cfg.get("lora") or "").lower()
    if "turbo" in single or "lightx2v" in single:
        return True
    for item in list(cfg.get("loras") or []):
        nm = ""
        if isinstance(item, str):
            nm = item
        elif isinstance(item, dict):
            nm = str(item.get("name") or "")
        elif isinstance(item, (tuple, list)) and item:
            nm = str(item[0] or "")
        nml = nm.lower()
        if "turbo" in nml or "lightx2v" in nml:
            return True
    return False


def pick_best(tries: list[dict[str, Any]]) -> dict[str, Any]:
    """合格优先；同档位优先 20 步全精度精修并严守身份底线，综合平衡「像本人 + 表演自然度 + 画面综合分」。"""
    return max(tries, key=_candidate_rank_key)


def _review_raw(shot: dict, record: dict, clip: Path, *, actual: str | None = None) -> dict:
    """新片双重核验。旧片至少需一份可追溯指纹，不能证明是同一原片的报告待人工复核。"""
    checked = direction.review_take(shot, record)
    sidecar = RenderCache.record(clip)
    bindings = [record["raw_digest"]] if "raw_digest" in record else []
    if sidecar.is_file():
        bindings.append(read_record(sidecar).get("output"))
    if bindings and actual is None:
        actual = file_digest(clip)
    if bindings and actual and all(expected == actual for expected in bindings):
        return checked
    reason = "原片与质检记录不匹配" if bindings else "旧质检缺少原片指纹"
    reasons = [*checked["judge"]["reasons"], f"{reason}，需重新检查画面和台词，待复核"]
    return {**checked, "raw_mismatch": True, "qc_failed": True, "review_pending": True,
            "judge": {**checked["judge"], "passed": False, "reasons": reasons}}


def collect_failed(spec: FilmSpec) -> list[dict[str, Any]]:
    out = []
    for s in spec.shots:
        mf = spec.raw_dir / f"shot_{s['idx']:02d}_meta.json"
        clip = spec.raw_dir / f"shot_{s['idx']:02d}_raw.mp4"
        if mf.is_file() or clip.is_file():
            m = _review_raw(s, read_record(mf), clip)
            if m.get("qc_failed"):
                out.append(m)
    return out


# ---------------------------------------------------------------- 拍镜
def _upload(spec: FilmSpec, client: ComfyClient, src: Path, name: str) -> str:
    spec.stage_dir.mkdir(parents=True, exist_ok=True)
    # 每次上传使用独立的快照，既避免同名等长文件误复用，也不让并发请求相互覆盖。
    with tempfile.TemporaryDirectory(dir=spec.stage_dir) as stage:
        dst = Path(stage) / Path(name).name
        shutil.copyfile(src, dst)
        for attempt in range(3):
            try:
                res = client.upload(dst)
                return res["name"] if isinstance(res, dict) else str(res)
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(3)
    raise RuntimeError(name)


def _heal_tunnel(spec: FilmSpec, client: ComfyClient) -> bool:
    """隧道持续断线时尝试通过 Colab 会话原地重建 cloudflared 并切换 client.host（不动 ComfyUI 与显存）。"""
    if not spec.session_file.is_file():
        return False
    try:
        sess_data = json.loads(spec.session_file.read_text(encoding="utf-8"))
    except Exception:
        return False
    cli_session = str(sess_data.get("cli_session") or "").strip()
    if not cli_session:
        return False
    from filmkit.colab_session import restart_tunnels_on_session

    healed = restart_tunnels_on_session(cli_session, session_file=spec.session_file, log=log)
    if healed and healed.get("comfy_url"):
        client.host = str(healed["comfy_url"]).rstrip("/")
        return True
    return False


def _submit_with_retry(spec: FilmSpec, client: ComfyClient, graph: dict[str, Any], label: str) -> str:
    for i in range(4):
        try:
            return client.submit(graph)
        except ComfyUnreachable as exc:
            if i == 2:
                _heal_tunnel(spec, client)
            if i == 3:
                raise
            log(f"{label} 提交遇到网关/隧道瞬断，5 秒后重试 ({i + 1}/4): {exc}")
            time.sleep(5)
    raise RuntimeError("unreachable")


def _wait_with_heal(spec: FilmSpec, client: ComfyClient, pid: str, label: str, timeout: int = 1800) -> dict[str, Any]:
    try:
        return client.wait(pid, timeout=timeout)
    except ComfyUnreachable as exc:
        log(f"{label} 轮询连续失联，尝试原地重建隧道继续等待同一任务: {exc}")
        if _heal_tunnel(spec, client):
            return client.wait(pid, timeout=timeout)
        raise


def comfy_url_for(spec: FilmSpec) -> str:
    env = os.environ.get("FILMKIT_COMFY_URL")
    if env:
        return env.rstrip("/")
    return str(json.loads(spec.session_file.read_text(encoding="utf-8"))["comfy_url"]).rstrip("/")


def comfy_worker_urls_for(spec: FilmSpec, comfy_url: str | None = None) -> list[str]:
    """解析可用 ComfyUI Worker 列表（支持双路并行超分）：
    优先级：显式 comfy_url → 环境变量 FILMKIT_COMFY_WORKER_URLS → session_file.comfy_worker_urls → comfy_url_for(spec)。
    """
    raw: list[str] = []
    if comfy_url:
        raw.extend(x.strip() for x in str(comfy_url).split(",") if x.strip())
    elif os.environ.get("FILMKIT_COMFY_WORKER_URLS"):
        raw.extend(x.strip() for x in os.environ["FILMKIT_COMFY_WORKER_URLS"].split(",") if x.strip())
    else:
        try:
            sess = json.loads(spec.session_file.read_text(encoding="utf-8"))
            wlist = sess.get("comfy_worker_urls") or []
            if isinstance(wlist, list):
                raw.extend(str(x).strip() for x in wlist if str(x or "").strip())
            if not raw and sess.get("comfy_url"):
                raw.append(str(sess["comfy_url"]).strip())
        except Exception:
            pass
    if not raw:
        raw = [comfy_url_for(spec)]
    out: list[str] = []
    for u in raw:
        norm = u.rstrip("/")
        if norm and norm not in out:
            out.append(norm)
    return out


def _resolve_shot_first_frame(spec: FilmSpec, s: dict[str, Any]) -> Path | None:
    """解析单镜实际使用的首帧图路径，不修改 spec.shots 原始字典。

    显式指定 first_frame 路径时始终生效；自动电影首帧对单拍镜（含 focused_shots 的 1-beat 镜）生效，
    仅多拍连续硬切整场戏（len(beats) > 1）默认不锁静态首帧。
    """
    if s.get("first_frame") is False:
        return None
    ff_local = Path(s["first_frame"]) if s.get("first_frame") else None
    if ff_local is not None and ff_local.is_file():
        return ff_local
    beats = s.get("beats") or []
    if len(beats) > 1 and not bool(s.get("auto_first_frame")):
        return None
    if spec.auto_first_frame or bool(s.get("auto_first_frame")):
        auto_ff = spec.film_dir / "keyframes" / f"shot_{int(s['idx']):02d}_ff.jpg"
        if auto_ff.is_file() and auto_ff.stat().st_size > 10_000:
            return auto_ff
    return None


def _resolve_shot_last_frame(spec: FilmSpec, s: dict[str, Any]) -> Path | None:
    """解析单镜可选尾帧锚定图路径（支持绝对路径与相对 spec.film_dir 路径），供 FL2VA / Ref2VA 首尾双锚锁定。"""
    raw = s.get("last_frame") or s.get("last_frame_path")
    if not raw or raw is False:
        return None
    p = Path(str(raw))
    if not p.is_absolute():
        p = spec.film_dir / p
    if p.is_file() and p.stat().st_size > 1024:
        return p
    return None


def _extract_tail_guide_clip(
    ff: str,
    fp: str,
    prev_clip: Path,
    out_mp4: Path,
    *,
    tail_frames: int = 5,
) -> Path | None:
    """从上一场已拍真实成片末尾裁出精确 17k+5 帧（默认 5 帧 ≈ 0.21s，含同步原声），供下一场 MiniMaxH3AddGuide 丝滑续拍。"""
    if not prev_clip.is_file():
        return None
    k = max(0, min(2, int(round((int(tail_frames) - 5) / 17.0))))
    n_frames = 17 * k + 5
    dur_prev = float(vid.probe_duration(prev_clip, ff, fp) or 0.0)
    tail_sec = n_frames / 24.0
    if dur_prev < tail_sec + 0.1:
        return None
    start_s = max(0.0, dur_prev - tail_sec - 0.04)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    vid.run([
        ff, "-y", "-v", "error", "-ss", f"{start_s:.3f}", "-i", str(prev_clip),
        "-vf", "fps=24", "-frames:v", str(n_frames),
        "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ar", "44100", "-ac", "2", "-shortest", str(out_mp4),
    ])
    return out_mp4 if out_mp4.is_file() and vid.mp4_valid(out_mp4, ff, fp) else None


def _normalize_control_video(
    ff: str,
    src_p: Path,
    norm_p: Path,
    *,
    width: int,
    height: int,
    length: int,
    start: float = 0.0,
) -> Path:
    """把骨架/深度/遮罩控制视频规整到精确画幅、24fps 与目标帧数，供 MiniMaxH3FunControlNetApply 逐帧对齐。"""
    a0 = max(0.0, float(start or 0.0))
    if not norm_p.is_file() or norm_p.stat().st_mtime < src_p.stat().st_mtime:
        norm_p.parent.mkdir(parents=True, exist_ok=True)
        vid.run([
            ff, "-y", "-v", "error", "-ss", f"{a0:.3f}", "-i", str(src_p),
            "-vf", f"fps=24,scale={int(width)}:{int(height)}:force_original_aspect_ratio=increase,crop={int(width)}:{int(height)}",
            "-frames:v", str(int(length)),
            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", "-an", str(norm_p),
        ])
    return norm_p


def _merge_lora_stack(base_loras: list[Any], extra_lora: tuple[str, float] | None = None) -> list[dict[str, Any]]:
    """合并多层 LoRA 列表（角色/影调 LoRA + 可选 Turbo LoRA），自动去重并保留顺序。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in list(base_loras or []):
        if isinstance(item, str) and item.strip():
            n, st = item.strip(), 1.0
        elif isinstance(item, dict) and str(item.get("name") or "").strip():
            n, st = str(item["name"]).strip(), float(item.get("strength", 1.0))
        elif isinstance(item, (tuple, list)) and len(item) >= 1 and str(item[0] or "").strip():
            n = str(item[0]).strip()
            st = float(item[1]) if len(item) >= 2 and item[1] is not None else 1.0
        else:
            continue
        if n not in seen:
            seen.add(n)
            out.append({"name": n, "strength": st})
    if extra_lora and extra_lora[0] and extra_lora[0] not in seen:
        out.append({"name": extra_lora[0], "strength": float(extra_lora[1])})
    return out


def _normalize_motion_ref_video(ff: str, src_p: Path, norm_p: Path, *, start: float = 0.0, duration: float = 6.0) -> Path:
    """把动作/运镜参考视频统一规整为 MiniMax-H3 ref_videos 规格：24fps、2~15 秒、短边 ≤768、无音轨。"""
    a0 = max(0.0, float(start or 0.0))
    dur_m = max(2.0, min(15.0, float(duration or 6.0)))
    if not norm_p.is_file() or norm_p.stat().st_mtime < src_p.stat().st_mtime:
        norm_p.parent.mkdir(parents=True, exist_ok=True)
        vid.run([
            ff, "-y", "-v", "error", "-ss", f"{a0:.3f}", "-t", f"{dur_m:.3f}", "-i", str(src_p),
            "-vf", "fps=24,scale='if(gt(iw,ih),-2,min(768,iw))':'if(gt(iw,ih),min(768,ih),-2)'",
            "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-an", str(norm_p),
        ])
    return norm_p


def select_beats_for_face_refine(
    shot: dict[str, Any],
    identity_meta: dict[str, Any] | None,
    *,
    min_sim: float = 0.72,
) -> list[dict[str, Any]]:
    """从整场戏质检结果里筛出需要超分后定向人脸精修的镜头段（仅非全景且 ArcFace 低于阈值者，避免动原本已经很像的镜头）。"""
    per_beat = list((identity_meta or {}).get("per_beat") or [])
    beats = list(shot.get("beats") or [])
    targets: list[dict[str, Any]] = []
    for pb in per_beat:
        if pb.get("skipped"):
            continue
        bi = int(pb.get("beat") or 0)
        b = beats[bi - 1] if 1 <= bi <= len(beats) else {}
        if b.get("no_face") or b.get("face_refine") is False:
            continue
        scale = str(pb.get("scale") or b.get("scale") or "").strip().lower()
        # 排除远景与双人/过肩镜头，严禁 FaceFusion(mode='one' 左起单脸替换) 在男女同框画面中把角色脸换到另一位配角头上
        if scale in ("wide", "medium_wide", "extreme_closeup", "two_shot", "ots"):
            continue
        mean_v = float(pb.get("mean") or 0.0)
        key = str(pb.get("key") or b.get("focus") or b.get("speaker") or "").strip()
        if not key or mean_v >= float(min_sim):
            continue
        targets.append({
            "beat": bi, "key": key, "mean": mean_v, "scale": scale,
            "start": float(pb.get("start") or 0.0), "end": float(pb.get("end") or 0.0),
        })
    return targets


def _candidate_rank_key(t: dict[str, Any]) -> tuple[int, int, int, int, int, float, float]:
    """候选排序键（与 pick_best 同源）：合格优先 -> 剔除灾难级废片 -> 台词达标 -> 身份底线达标 -> VLM 达标 -> 综合得分（含全精度保真加权）。"""
    from filmkit.pipeline.vlm_qc import balanced_candidate_score

    vlm = t.get("vlm") or {}
    scores = vlm.get("scores") or {}
    perf = scores.get("performance")
    framing = scores.get("framing")
    style = scores.get("style")
    artifact = scores.get("artifact")
    p_mean = float(t["judge"].get("beat_mean") or t["judge"]["primary_mean"])
    min_mean = float(t["judge"]["primary_mean"])
    ident_d = t.get("identity") or {}
    per_beats = ident_d.get("per_beat")
    rank_scale = str(t.get("shot_scale") or (t.get("judge") or {}).get("shot_scale") or "").strip().lower()
    if isinstance(per_beats, list):
        non_skipped_scales = [
            str(pb.get("scale") or "").strip().lower()
            for pb in per_beats
            if (not pb.get("skipped") or _pb_is_no_face_detected(pb)) and not pb.get("no_face")
        ]
        if non_skipped_scales and all(sc in ("wide", "medium_wide") for sc in non_skipped_scales):
            rank_scale = non_skipped_scales[0]
    vlm_pending = vlm_qc.review_pending(vlm)
    asr_pending = vlm_qc.review_pending(t.get("asr"))
    pending = vlm_pending or asr_pending
    vlm_measured = (
        isinstance(vlm, dict)
        and "overall_score" in vlm
        and vlm.get("overall_score") is not None
        and not vlm.get("skipped")
        and not vlm_pending
    )
    vlm_val = vlm_qc.review_score(vlm)
    bal = balanced_candidate_score(
        p_mean,
        vlm_val if vlm_measured else 6.0,
        float(perf) if (vlm_measured and perf is not None) else None,
        framing_score=float(framing) if (vlm_measured and framing is not None) else None,
        style_score=float(style) if (vlm_measured and style is not None) else None,
        artifact_score=float(artifact) if (vlm_measured and artifact is not None) else None,
        shot_scale=rank_scale,
    )
    tag_s = str(t.get("tag") or "").strip().lower()
    is_full_prec = (
        tag_s.startswith(("refine", "try"))
        or ("turbo" in t and not bool(t.get("turbo")) and not tag_s.startswith(("draft", "fast")))
    )
    full_prec_bonus = 0.32 if is_full_prec else 0.0
    bal = round(bal + _dynamics_rank_bonus(t.get("dynamics")) + full_prec_bonus, 4)

    def _pb_exempt(pb: dict[str, Any]) -> bool:
        sc = str(pb.get("scale") or "").strip().lower()
        return (
            sc in ("wide", "medium_wide")
            or bool(pb.get("no_face") or pb.get("offscreen") or pb.get("voice_over"))
        )

    no_face_hit = False
    if isinstance(per_beats, list):
        active_pbs = [
            pb for pb in per_beats
            if (not pb.get("skipped") or _pb_is_no_face_detected(pb)) and not _pb_exempt(pb)
        ]
        no_face_hit = any(
            _pb_is_no_face_detected(pb) or (pb.get("presence") is not None and float(pb.get("presence") or 0.0) <= 0.0)
            for pb in active_pbs
        )
        # 只把严重变脸（双人镜 <0.32、其余镜 <0.36）与 0 帧无人废片放进硬阶梯；同演员细微波动交给综合分 bal 平滑择优
        id_severe_ok = 1 if (not active_pbs or (not no_face_hit and all(
            float(pb.get("mean") or 0.0) >= (0.32 if str(pb.get("scale") or "").strip().lower() == "two_shot" else 0.36)
            for pb in active_pbs
        ))) else 0
    else:
        no_face_hit = bool(ident_d.get("no_face_detected")) or (
            not bool(ident_d.get("skipped"))
            and ident_d.get("detected_frames") is not None
            and int(ident_d.get("detected_frames") or 0) == 0
        )
        id_skipped = bool(ident_d.get("skipped")) and not no_face_hit
        id_severe_ok = 0 if no_face_hit else (1 if (id_skipped or min_mean >= 0.36) else 0)

    min_sub = vlm.get("min_subscore")
    if min_sub is None and isinstance(scores, dict):
        num_scores = [float(v) for v in scores.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if num_scores:
            min_sub = min(num_scores)
    art_val = float(artifact) if isinstance(artifact, (int, float)) and not isinstance(artifact, bool) else None
    # 阻止灾难级视觉崩坏废片（如 VLM<=5.0、artifact<=3.5 双曝光重影鬼脸、任一核心分项<=3.5，或严重换脸/无人且 VLM<5.5）
    # 仅靠多对 1 个 ASR 字反超干净候选
    catastrophic = bool(
        (id_severe_ok == 0 and ((vlm_measured and vlm_val < 5.5) or no_face_hit))
        or (vlm_measured and (
            vlm_val <= 5.0
            or (art_val is not None and art_val <= 3.5)
            or (min_sub is not None and float(min_sub) <= 3.5)
        ))
    )
    gnm_face = (t.get("dynamics") or {}).get("gnm_face") or {}
    face_distorted = bool(gnm_face.get("face_distortion_flag"))
    # 已通过全量质检的候选永远占最高档(1)；若双方均未通过，但某候选仅因在线 VLM 偶发超时/熔断待复核
    # 且台词+人脸+本地面部几何完整无失真，不将其硬压到 -1 垫底（避免败给已判面部失真的差片）。
    vlm_only_clean_pending = bool(
        vlm_pending and not asr_pending and t["asr_ok"] and id_severe_ok == 1 and not face_distorted
    )
    top_tier = 1 if (not pending and bool(t["judge"]["passed"])) else (0 if (not pending or vlm_only_clean_pending) else -1)
    vlm_tier = 1 if (bool(t["vlm_ok"]) and not vlm.get("skipped") and not vlm_pending) else 0
    return (
        top_tier,
        0 if catastrophic else 1,
        1 if (t["asr_ok"] and not asr_pending) else 0,
        id_severe_ok,
        vlm_tier,
        round(bal - (0.35 if face_distorted else 0.0), 4),
        p_mean,
    )


def _shot_cache_spec(s: dict[str, Any]) -> dict[str, Any]:
    """生成用于渲染缓存键的规范化分镜字典（首尾帧文件内容由 sources 摘要追踪，避免路径字段抖动）。"""
    return {k: v for k, v in s.items() if k not in ("first_frame", "last_frame", "last_frame_path")}


def _anchor_source_ok(shot, record, clip, *, fast_mode: bool | None = None):
    checked = _review_raw(shot, record, clip)
    if checked.get("raw_mismatch"):
        return False
    audio = checked.get("asr") or {}
    timbre = checked.get("voice_timbre") or {}
    if (checked.get("asr_ok") is False or audio.get("skipped") or audio.get("complete") is False
            or not isinstance(timbre, dict) or timbre.get("passed") is False):
        return False
    is_fast = (
        os.environ.get("FILMKIT_FAST_TURBO", "0").strip().lower() in ("1", "true", "on")
        if fast_mode is None
        else bool(fast_mode)
    )
    if is_fast:
        # --fast 模式下只要 asr_ok=True 且语音完整（无降级/待复核），即使视觉分略低仍允许提取声纹锚点
        if not (checked.get("asr_ok") is True and (not audio or vlm_qc.review_passed(audio))):
            return False
    elif checked["qc_failed"] or checked["review_pending"]:
        return False
    return clip.is_file()


def initial_anchor_ok(anchor_dir: Path, speaker: str, path: Path) -> bool:
    """手工音色可直接指定。本集自动样本仅按镜序恢复，跨集样本需要可追溯至已审源片。"""
    path = path.resolve()
    if path.parent.name == "voices" and path.name.startswith("auto_") and path.suffix == ".wav":
        from filmkit.pipeline.voice_source import studio_voice
        if len(path.parents) < 4 or path.parents[2].name != "assets":
            return False
        root = path.parents[3]
        return studio_voice(root, {"voice_ref_path": path.relative_to(root).as_posix()}) == path
    sidecar = path.with_suffix(".anchor.json")
    if not (path.parent.name == "voice_anchors" and path.name.endswith("_voice_anchor.wav")) and not sidecar.exists():
        return True
    if path.parent == anchor_dir.resolve() or path.name != f"{speaker}_voice_anchor.wav":
        return False
    meta = read_record(sidecar)
    match = re.fullmatch(r"shot_(\d+)_raw\.mp4", str(meta.get("clip") or ""))
    if not match or meta.get("speaker") != speaker or not meta.get("wav") or meta["wav"] != file_digest(path):
        return False
    raw = path.parent.parent / "clips_raw"
    clip = raw / match.group()
    record = read_record(raw / f"shot_{match[1]}_meta.json")
    return (_anchor_source_ok({"idx": int(match[1])}, record, clip)
            and meta.get("source") == digest((file_digest(clip), meta.get("window"))))


def _voice_sample(ff, fp, clip, dest, window=None):
    """自动声纹仅绑定已审原片中的对应发言区间，手工指定的角色声纹由 initial_anchors 管理。"""
    key = digest((file_digest(clip), window))
    meta = dest.with_suffix(".anchor.json")
    source = {"source": key, "clip": clip.name, "window": window, "speaker": dest.stem.removesuffix("_voice_anchor")}
    old = read_record(meta)
    if (old.get("source") == key and old.get("wav") and old["wav"] == file_digest(dest)
            and dest.stat().st_size > 16_000 and old.get("speaker", source["speaker"]) == source["speaker"]):
        if "speaker" not in old:
            write_record(meta, {**source, "wav": old["wav"]})
        return True
    with tempfile.TemporaryDirectory(dir=dest.parent) as wd:
        src = clip
        duration = 4.0
        start_sec: float | None = None
        if window is not None:
            st, en = window
            duration = min(4.0, max(1.5, en - st - 0.3))
            src = Path(wd) / "segment.mp4"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{st:.3f}", "-to", f"{en:.3f}",
                     "-i", str(clip), "-c:v", "libx264", "-crf", "20", "-c:a", "aac", str(src)])
        if ff:
            try:
                from filmkit.pipeline import audio_sync
                v_ints, _ = audio_sync.detect_vocal_intervals(ff, src)
                if v_ints:
                    # 优先定位真实人声起始段（跳过开头静音/翻书/环境拟音），避免盲切前 4 秒抓入空白噪声
                    first_v = next((iv for iv in v_ints if (iv[1] - iv[0]) >= 0.35), v_ints[0])
                    start_sec = max(0.0, float(first_v[0]) - 0.05)
                    vocal_span = float(v_ints[-1][1]) - start_sec + 0.15
                    if vocal_span >= 1.2:
                        duration = min(4.0, max(1.5, vocal_span))
            except Exception:
                pass
        extract_kw: dict[str, Any] = {"duration": duration, "ffprobe": fp}
        if start_sec is not None:
            extract_kw["start"] = start_sec
        wav = Path(wd) / "sample.wav"
        if (not vid.extract_voice_anchor(ff, src, wav, **extract_kw)
                or not wav.is_file() or wav.stat().st_size <= 16_000):
            return False
        wav.replace(dest)
        write_record(meta, {**source, "wav": file_digest(dest)})
        return True


def _resolve_run_models(
    base_models: dict[str, Any],
    run_cfg: dict[str, Any],
    sol_vae: str | None,
) -> dict[str, Any]:
    """仅在草稿/Turbo 快速模式（或显式 FILMKIT_H3_SOL_VAE=all/force）切换蒸馏 Sol-H3-VAE，高精 18/24 步保持原生全精度 video_vae。"""
    if not sol_vae:
        return dict(base_models)
    mode = str(os.environ.get("FILMKIT_H3_SOL_VAE", "1") or "1").strip().lower()
    if mode in ("0", "false", "off", "none"):
        return dict(base_models)
    if mode in ("all", "force") or _is_turbo_run_cfg(run_cfg):
        return {**base_models, "video_vae": sol_vae}
    return dict(base_models)


def render(spec: FilmSpec, comfy_url: str | None = None, *, only: set[int] | None = None) -> list[dict[str, Any]]:
    from filmkit.pipeline import audio_sync, vlm_qc

    for d in (spec.raw_dir, spec.cand_dir, spec.anchor_dir):
        d.mkdir(parents=True, exist_ok=True)
    api_base, proxy_secret, api_key = load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    client = ComfyClient(comfy_url or comfy_url_for(spec), timeout=180)
    client.system_stats()
    wanted_ref2va = str(spec.h3_cfg.get("ref2va_model") or os.environ.get("FILMKIT_H3_REF2VA_MODEL") or "ref2va_bf16").strip()
    ref2va = graphs.resolve_ref2va_model(client, wanted=wanted_ref2va) or graphs.resolve_ref2va_model(client)
    assert ref2va, "ComfyUI 上没有 ref2va 权重"
    models, _ = graphs.resolve_all(client, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va, "encoder": "int8"}, with_upscale=False)
    sol_vae_name: str | None = None
    if os.environ.get("FILMKIT_H3_SOL_VAE", "1").strip().lower() not in ("0", "false", "off", "none"):
        sol_vae_name = graphs.resolve_sol_vae(client)
        if sol_vae_name:
            log(f"[COMFY READY] 已就绪蒸馏 Sol-H3-VAE ({sol_vae_name})：仅草稿/Turbo 快速模式切换，高精 18/24 步保持原生全精度 video_vae ({models.get('video_vae')})")
    fl2va_models: dict[str, Any] | None = None
    try:
        _fl_m, _ = graphs.resolve_all(client, {"engine": "h3", "diffusion": "pruned_bf16", "encoder": "int8"}, with_upscale=False)
        if _fl_m and "fl2va" in str(_fl_m.get("diffusion") or "").lower():
            fl2va_models = dict(_fl_m)
    except Exception:
        fl2va_models = None
    fast_turbo_env = os.environ.get("FILMKIT_FAST_TURBO", "0").strip().lower() in ("1", "true", "on")
    want_turbo = bool(fast_turbo_env or spec.draft_takes > 0 or spec.turbo_lora or any(int(s.get("draft_takes") or 0) > 0 for s in spec.shots))
    turbo_lora_name = graphs.resolve_lora_model(client, wanted=(spec.turbo_lora or "turbo_fusion")) if want_turbo else None
    want_ctrl = any(bool(s.get("control_video") or s.get("inpaint_mask")) for s in spec.shots)
    fun_control_patch = graphs.resolve_h3_fun_controlnet(client) if want_ctrl else None
    log(
        f"[COMFY READY] ref2va={models['diffusion']} enc={models['encoder']}"
        + (f" fl2va={fl2va_models['diffusion']}" if fl2va_models else "")
        + (f" turbo_lora={turbo_lora_name}" if turbo_lora_name else "")
        + (f" fun_ctrl={fun_control_patch}" if fun_control_patch else "")
    )
    if not client.busy():
        client.free()
        time.sleep(2.0)
    if hasattr(client, "ensure_model_clean"):
        client.ensure_model_clean(f"gen:{models['diffusion']}")

    uploaded = {k: _upload(spec, client, p, f"{spec.slug}_{k}{p.suffix}") for k, p in spec.ref_files.items()}
    for pk, pinfo in (spec.prop_bible or {}).items():
        pp = Path(pinfo["path"])
        if pk not in uploaded and pp.is_file():
            uploaded[pk] = _upload(spec, client, pp, f"{spec.slug}_prop_{pk}{pp.suffix}")
    anchors_remote: dict[str, str] = {}
    anchors_local: dict[str, Path] = {}
    for spk, ap in spec.initial_anchors.items():
        if Path(ap).is_file() and initial_anchor_ok(spec.anchor_dir, spk, Path(ap)):
            anchors_remote[spk] = _upload(spec, client, Path(ap), f"{spec.slug}_anchor_{spk}{Path(ap).suffix}")
            anchors_local[spk] = Path(ap)
    # 自动声纹按镜号顺序从已通过的素材恢复，防止首镜引用自己的旧声音。

    w_gen, h_gen = spec.resolution_768p()
    cfg = {**DEFAULT_H3_CFG, "width": w_gen, "height": h_gen, **spec.h3_cfg}
    if os.environ.get("FILMKIT_H3_STEPS"):
        cfg["steps"] = max(4, min(40, int(os.environ["FILMKIT_H3_STEPS"])))
    if spec.extra_loras:
        cfg["loras"] = _merge_lora_stack(list(cfg.get("loras") or []) + list(spec.extra_loras))
    realism_loras, realism_triggers = graphs.resolve_h3_realism_loras(
        client,
        enabled=bool(cfg.get("h3_realism_loras", True)),
        preset=str(getattr(spec, "preset", "") or ""),
    )
    if realism_loras:
        log(
            "[COMFY READY] 已自动挂载写实去油+动作连续性 LoRA: "
            + ", ".join(f"{x['name']}@{float(x['strength']):.2f}" for x in realism_loras)
            + (f" (trigger={','.join(realism_triggers)})" if realism_triggers else "")
        )
    sched_sol_env = str(os.environ.get("FILMKIT_H3_SCHED_SOL_ATTN", "1") or "1").strip().lower()
    has_sched_sol = bool(sched_sol_env not in ("0", "false", "off", "none") and graphs.resolve_h3_sched_sol_attn(client))
    sol_attn_mode = str(os.environ.get("FILMKIT_H3_SOL_ATTN", "draft") or "draft").strip().lower()
    has_sol_attn = graphs.resolve_sol_attn(client)
    sol_attn_on_drafts = bool(has_sol_attn and sol_attn_mode not in ("0", "false", "off", "none"))
    if has_sched_sol:
        cfg["h3_sched_sol_attn"] = dict(graphs.H3_SCHED_SOL_ATTN_DEFAULTS)
        cfg["h3_sol_attn"] = False
        cfg["h3_safe_sage_attention"] = False
        log("[COMFY READY] 已自动启用 v5.13.0 MiniMaxH3ScheduledSolAttentionPatch (SM120 int8_qk + exact_kv 锁脸口型保护)")
    elif has_sol_attn and sol_attn_mode in ("1", "true", "on", "all"):
        cfg["h3_sol_attn"] = {"tau": 1.0, "thresh_type": "diag", "int8_qk": False, "int8_pv": False}
        cfg["h3_safe_sage_attention"] = False
        log("[COMFY READY] 已全局启用 SolAttentionPatch (tau=1.0) Triton 稀疏注意力加速")
    else:
        cfg["h3_safe_sage_attention"] = client.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch")
        if sol_attn_on_drafts:
            log("[COMFY READY] 已启用分级 SolAttentionPatch (tau=1.0)：Turbo 8步草稿自动加速 ~2.46x，20步精修保留稠密精确注意")
    if graphs.resolve_h3_tara(client):
        cfg["h3_tara"] = True
        log("[COMFY READY] 已检测到 TARA-H3（带参考视频镜将自动启用 RoPE 时序对齐动作迁移）")
    liteca_env = str(os.environ.get("FILMKIT_H3_LITECA", "1") or "1").strip().lower()
    want_liteca = liteca_env not in ("0", "false", "off", "none")
    want_spectrum = spec.h3_spectrum not in ("off", "0", "false", "no", "none")
    if want_liteca and graphs.resolve_h3_liteca(client):
        cfg["h3_liteca"] = dict(graphs.H3_LITECA_DEFAULTS)
        cfg["h3_spectrum"] = False
        log("[COMFY READY] 已自动激活 v5.13.0 LiteCaFeatureCache (per_stream video:3/audio:1, end=0.75 无损缓存加速)")
    elif want_spectrum and graphs.resolve_h3_spectrum(client):
        cfg["h3_spectrum"] = True
        log("[COMFY READY] 已自动激活 SpectrumApplyMiniMaxH3 无损加速（仅作用于 >=13 步全精度精拍，音频零漂移模式）")
    fl2va_turbo8_lora = (
        None
        if os.environ.get("FILMKIT_H3_STEPS")
        else graphs.resolve_h3_fl2va_turbo8_lora(client, enabled=bool(cfg.get("h3_fl2va_turbo8", True)))
    )
    if fl2va_turbo8_lora and fl2va_models:
        log(f"[COMFY READY] 已自动激活 v5.14.0 FL2VA Turbo 8步 v1.2 加速 ({fl2va_turbo8_lora} + Scheduled SolAttention，单集 ~22min 且画质口型零损)")
    can_save_latent = bool(spec.save_video_latent and client.has_node("LTXVSeparateAVLatent") and client.has_node("SaveLatent"))
    previous_shot: dict[str, Any] = {}
    previous_raw: Path | None = None
    from filmkit import google_models as _gm
    vlm_m = _gm.pick_best_model("vlm_qc", api_key, explicit=(os.environ.get("FILMKIT_VLM_QC_MODEL") or "").strip(), api_base=api_base, proxy_secret=proxy_secret)
    asr_m = _gm.pick_best_model("asr", api_key, explicit=(os.environ.get("FILMKIT_ASR_MODEL") or "").strip(), api_base=api_base, proxy_secret=proxy_secret)
    qc = {
        "gemini_api_key": api_key, "asr_api_key": api_key, "vlm_qc_enabled": True,
        "vlm_qc_min_score": float(os.environ.get("FILMKIT_VLM_MIN_SCORE") or 6.3),
        "asr_qc_enabled": True, "asr_qc_min_ratio": 0.90, "asr_qc_model": asr_m, "vlm_qc_model": vlm_m,
        # 人脸逐角色检查在本模块里用多帧多角色评分做，这里关掉单帧门禁避免重复
        "face_id_qc_enabled": False,
    }

    def _extract_anchor(s: dict[str, Any], clip: Path, record: dict) -> None:
        ext_k = s.get("extract_anchor")
        if ext_k and ext_k not in anchors_remote and _anchor_source_ok(s, record, clip):
            ap = spec.anchor_dir / f"{ext_k}_voice_anchor.wav"
            if _voice_sample(ff, fp, clip, ap):
                anchors_remote[ext_k] = _upload(spec, client, ap, f"{spec.slug}_anchor_{ext_k}.wav")
                anchors_local[ext_k] = ap
                log(f"[VOICE ANCHOR] 已提取 {ext_k} 声纹锚点 ({ap.stat().st_size // 1024}KB)")

    def _extract_scene_anchors(s: dict[str, Any], clip: Path, record: dict) -> None:
        from filmkit import cinematography as cine

        if not any(b.get("speaker") and b["speaker"] not in anchors_remote for b in s.get("beats") or []):
            return
        if not _anchor_source_ok(s, record, clip):
            return
        total = float(vid.probe_duration(clip, ff, fp) or 10.0)
        for b, (st, en) in zip(s.get("beats") or [], cine.scene_beat_windows(s, total)):
            spk = str(b.get("speaker") or "").strip()
            if not spk or not str(b.get("line") or "").strip() or spk in anchors_remote:
                continue
            if not (b.get("extract_anchor") or s.get("extract_anchors", True)):
                continue
            ap = spec.anchor_dir / f"{spk}_voice_anchor.wav"
            if _voice_sample(ff, fp, clip, ap, (st, en)):
                anchors_remote[spk] = _upload(spec, client, ap, f"{spec.slug}_anchor_{spk}.wav")
                anchors_local[spk] = ap
                log(f"[VOICE ANCHOR] 从整场戏镜头提取 {spk} 声纹锚点 ({ap.stat().st_size // 1024}KB)")

    def _render_scene(s: dict[str, Any], idx: int, out_raw: Path, meta_file: Path) -> dict[str, Any]:
        """整场戏：一次生成 10~15 秒，内含原生多镜头切换、多人同框对戏与多说话人声纹；按镜头分段查脸。"""
        from filmkit import cinematography as cine
        refs = [k for k in (s.get("refs") or []) if k in spec.ref_files]
        ff_local = _resolve_shot_first_frame(spec, s)
        # 与原版《离婚冷静期》对齐：单拍镜已有专属电影首帧 first_frame 时，默认不再同时把正面定妆照塞进 ref_image_names
        # 避免正面证件照与多视角首帧打架诱发 180 度翻轴或中段跳切特写（声纹锁 ref_audio_names 仍完整保留）
        first_frame_only = bool(
            ff_local is not None
            and len(s.get("beats") or []) <= 1
            and not bool(s.get("keep_ref_images_with_first_frame", False))
        )
        ref_names = [] if first_frame_only else [uploaded[k] for k in refs]
        ref_locals: list[Path] = [] if first_frame_only else [spec.ref_files[k] for k in refs]
        first_beat_scale = str(((s.get("beats") or [{}])[0]).get("scale") or s.get("shot_scale") or "").strip().lower()
        allow_face_closeups = (
            False if first_frame_only else (
                bool(s["face_closeups"]) if "face_closeups" in s
                else (bool(spec.face_closeup_refs) and not (ff_local and first_beat_scale in ("wide", "medium_wide", "two_shot", "ots")))
            )
        )
        face_idx: dict[str, int] = {}
        if allow_face_closeups:
            from filmkit.pipeline import face_lock

            for k in refs:
                if len(ref_names) >= 8:
                    break
                fr = face_lock.make_face_closeup_ref(spec.ref_files[k], spec.film_dir / "assets" / f"{k}_faceref.jpg", ffmpeg=ff, ffprobe=fp)
                if not fr:
                    continue
                fkey = f"face:{k}"
                if fkey not in uploaded:
                    uploaded[fkey] = _upload(spec, client, fr, f"{spec.slug}_{k}_faceref{fr.suffix}")
                ref_names.append(uploaded[fkey])
                ref_locals.append(fr)
                face_idx[k] = len(ref_names)
        angle_idx: dict[str, int] = {}
        _scene_needs_side_ref = (not first_frame_only) and (any(
            str(b.get("scale") or b.get("shot_scale") or "").strip().lower() in ("ots", "two_shot", "medium_wide")
            or str(b.get("eyeline") or "").strip().lower() in ("profile_left", "profile_right", "off_left", "off_right", "each_other")
            or "over-the-shoulder" in str(b.get("camera") or "").lower()
            for b in (s.get("beats") or [])
        ) or os.environ.get("FILMKIT_FORCE_ANGLE34", "0").strip().lower() in ("1", "true", "on"))
        if bool(s.get("multi_angle_refs", spec.multi_angle_refs)) and _scene_needs_side_ref:
            for k in refs:
                if len(ref_names) >= 8:
                    break
                ang_p = spec.film_dir / "assets" / f"{k}_angle34.jpg"
                if not ang_p.is_file():
                    ang_p = spec.ref_files[k].parent / f"{spec.ref_files[k].stem}_angle34.jpg"
                if ang_p.is_file() and ang_p.stat().st_size > 10_000:
                    akey = f"angle34:{k}"
                    if akey not in uploaded:
                        uploaded[akey] = _upload(spec, client, ang_p, f"{spec.slug}_{k}_angle34{ang_p.suffix}")
                    ref_names.append(uploaded[akey])
                    ref_locals.append(ang_p)
                    angle_idx[k] = len(ref_names)
        scene_idx = 0
        sk = str(s.get("scene_id") or "").strip()
        sinfo = (spec.scene_bible or {}).get(sk) or {}
        plate = Path(sinfo["path"]) if sinfo.get("path") else None
        # first_frame_only=True 时首帧已融汇场景空景与道具设计，不再额外注入 scene_ref/prop_refs <Picture 1> 防与 <Picture 1> (from [Shot 1]) 撞号
        if not first_frame_only and s.get("scene_ref", False) and plate and plate.is_file() and len(ref_names) < 9:
            ukey = f"scene:{sk}"
            if ukey not in uploaded:
                uploaded[ukey] = _upload(spec, client, plate, f"{spec.slug}_scene_{sk}{plate.suffix}")
            ref_names.append(uploaded[ukey])
            ref_locals.append(plate)
            scene_idx = len(ref_names)
        prop_notes = []
        if not first_frame_only:
            for pk in dict.fromkeys(s.get("prop_refs") or []):
                if pk not in spec.prop_bible or pk not in uploaded or pk in refs:
                    continue
                if len(ref_names) >= 9:
                    raise ValueError(f"镜{idx} 道具参考超过图片上限，请减少该镜参考数量")
                prop = spec.prop_bible[pk]
                ref_names.append(uploaded[pk])
                ref_locals.append(Path(prop["path"]))
                prop_notes.append(f"<Picture {len(ref_names)}> is the exact {prop.get('name') or pk}. Preserve its color, shape and markings.")
        spk_list: list[str] = []
        for b in s.get("beats") or []:
            spk = str(b.get("speaker") or "").strip()
            if spk and str(b.get("line") or "").strip() and spk in anchors_remote and spk not in spk_list:
                spk_list.append(spk)
        spk_list = spk_list[:3]
        aud_names = [anchors_remote[k] for k in spk_list]
        # 动作/运镜参考视频：统一转成 24fps、2~15 秒、短边 ≤768 再上传（H3 ref_videos 输入规格）
        motion_names: list[str] = []
        motion_audio_flags: list[bool] = []
        motion_descs: list[str] = []
        motion_locals: list[Path] = []
        for mi, mref in enumerate(list(s.get("motion_refs") or [])[:3]):
            src_p = Path(str(mref.get("path") or ""))
            if not src_p.is_file():
                log(f"[s{idx:02d}] ⚠ 动作参考视频不存在，跳过: {src_p}")
                continue
            norm_p = _normalize_motion_ref_video(
                ff, src_p, spec.film_dir / "assets" / f"motion_s{idx:02d}_{mi}.mp4",
                start=float(mref.get("start") or 0.0), duration=float(mref.get("duration") or 6.0),
            )
            mkey = f"motion:{idx}:{mi}"
            if mkey not in uploaded:
                uploaded[mkey] = _upload(spec, client, norm_p, f"{spec.slug}_s{idx:02d}_motion{mi}.mp4")
            motion_names.append(uploaded[mkey])
            motion_audio_flags.append(bool(mref.get("with_audio", False)))
            motion_descs.append(str(mref.get("desc") or "follow this body movement and camera move"))
            motion_locals.append(norm_p)
        # 同场景跨场 5 帧（或 22 帧）真实尾段续拍（MiniMaxH3AddGuide 动态视频+原声锚点，消灭场间拼凑感）
        tail_frames = int(s.get("chain_tail_frames") if s.get("chain_tail_frames") is not None else spec.chain_scene_tail_frames)
        guide_vid_local: Path | None = None
        guide_vid_remote: str | None = None
        guide_n = 0
        if (previous_raw and spec.chain_scene_keyframes and s.get("chain_tail", True)
                and direction.continuity_key(s) and direction.same_scene(previous_shot, s)
                and not _resolve_shot_first_frame(spec, s)):
            if "chain_tail_frames" not in s and tail_frames == 0 and "FILMKIT_CHAIN_TAIL_FRAMES" not in os.environ:
                pair = [{**x, "continuity_id": direction.continuity_key(x)} for x in (previous_shot, s)]
                if cine.can_chain_scene_tail(*pair):
                    tail_frames = 5
        else:
            tail_frames = 0
        if tail_frames > 0:
            guide_vid_local = _extract_tail_guide_clip(
                ff, fp, previous_raw, spec.film_dir / "assets" / f"tail_guide_s{idx:02d}.mp4",
                tail_frames=tail_frames,
            )
            if guide_vid_local:
                guide_vid_remote = _upload(spec, client, guide_vid_local, f"{spec.slug}_s{idx:02d}_tailguide.mp4")
                k_guide = max(0, min(2, int(round((int(tail_frames) - 5) / 17.0))))
                guide_n = 17 * k_guide + 5
        # 逐帧骨架/深度控制视频或局部视频重绘（MiniMaxH3FunControlNetApply）
        ctrl_local: Path | None = None
        ctrl_remote: str | None = None
        inp_src_local: Path | None = None
        inp_src_remote: str | None = None
        inp_mask_local: Path | None = None
        inp_mask_remote: str | None = None
        if fun_control_patch:
            if s.get("control_video"):
                cp = Path(str(s["control_video"]))
                if cp.is_file():
                    ctrl_local = _normalize_control_video(
                        ff, cp, spec.film_dir / "assets" / f"ctrl_s{idx:02d}.mp4",
                        width=int(cfg["width"]), height=int(cfg["height"]), length=int(s["length"]),
                        start=float(s.get("control_start_sec") or 0.0),
                    )
                    ctrl_remote = _upload(spec, client, ctrl_local, f"{spec.slug}_s{idx:02d}_ctrl.mp4")
            if s.get("inpaint_source") and s.get("inpaint_mask"):
                sp_in, mp_in = Path(str(s["inpaint_source"])), Path(str(s["inpaint_mask"]))
                if sp_in.is_file() and mp_in.is_file():
                    inp_src_local = _normalize_control_video(
                        ff, sp_in, spec.film_dir / "assets" / f"inpsrc_s{idx:02d}.mp4",
                        width=int(cfg["width"]), height=int(cfg["height"]), length=int(s["length"]),
                    )
                    inp_mask_local = _normalize_control_video(
                        ff, mp_in, spec.film_dir / "assets" / f"inpmask_s{idx:02d}.mp4",
                        width=int(cfg["width"]), height=int(cfg["height"]), length=int(s["length"]),
                    )
                    inp_src_remote = _upload(spec, client, inp_src_local, f"{spec.slug}_s{idx:02d}_inpsrc.mp4")
                    inp_mask_remote = _upload(spec, client, inp_mask_local, f"{spec.slug}_s{idx:02d}_inpmask.mp4")
        s_prompt = {**s, "_audio_speakers": spk_list, "_scene_ref_index": scene_idx, "_face_ref_index": face_idx,
                    "_angle_ref_index": angle_idx, "_motion_ref_descs": motion_descs, "_has_tail_guide": bool(guide_vid_remote),
                    "_first_frame_only": first_frame_only}
        prompt = spec.h3_prompt(s_prompt, has_voice_anchor=bool(spk_list))
        if prop_notes:
            prompt = " ".join(prop_notes) + "\n" + prompt
        if ff_local is not None and ff_local.is_file():
            ff_local = vid.normalize_first_frame_image(
                ff, ff_local,
                spec.film_dir / "assets" / f"ff_aligned_s{idx:02d}_{int(cfg['width'])}x{int(cfg['height'])}.jpg",
                int(cfg["width"]), int(cfg["height"]), ffprobe=fp,
            )
        ff_remote = _upload(spec, client, ff_local, f"{spec.slug}_s{idx:02d}_ff{ff_local.suffix}") if ff_local else None
        lf_local = _resolve_shot_last_frame(spec, s)
        if lf_local is not None and lf_local.is_file():
            lf_local = vid.normalize_first_frame_image(
                ff, lf_local,
                spec.film_dir / "assets" / f"lf_aligned_s{idx:02d}_{int(cfg['width'])}x{int(cfg['height'])}.jpg",
                int(cfg["width"]), int(cfg["height"]), ffprobe=fp,
            )
        lf_remote = _upload(spec, client, lf_local, f"{spec.slug}_s{idx:02d}_lf{lf_local.suffix}") if lf_local else None
        # 原生首帧路由（对齐原版《离婚冷静期》）：
        # 1) 单拍首帧镜无外挂声纹/动作视频/尾帧引导/ControlNet 且云端装有 fl2va 时，走原生 MiniMaxH3ImageToVideo (fl2va)，零跳切零变脸；
        # 2) 若需走 ref2va（带声纹锁或云端无 fl2va），严禁把 ref_images 传空还悬空写 <Picture 1>：
        #    直接把专属电影首帧 ff_remote 实打实绑进 ref_images=[ff_remote]（使 <Picture 1> 精确指向多视角首帧本身，杜绝男变女/换衣跳切）。
        use_fl2va = bool(
            first_frame_only
            and ff_remote
            and fl2va_models
            and not aud_names
            and not motion_names
            and not guide_vid_remote
            and not ctrl_remote
            and not inp_mask_remote
            and not bool(s.get("force_ref2va", False))
        )
        if use_fl2va:
            prompt = _normalize_fl2va_prompt(prompt)
        eff_ref_names = ([ff_remote] if (first_frame_only and ff_remote and not use_fl2va) else list(ref_names))
        active_models = fl2va_models if use_fl2va else models
        shot_cfg = dict(cfg)
        if s.get("loras"):
            shot_cfg["loras"] = _merge_lora_stack(list(cfg.get("loras") or []) + list(s.get("loras") or []))
        if realism_loras and bool(s.get("h3_realism_loras", True)):
            shot_cfg, prompt = graphs.apply_h3_realism_loras(
                shot_cfg, prompt, loras=realism_loras, triggers=realism_triggers,
            )
        shot_cfg, prompt = _apply_auto_character_loras(spec, client, refs, shot_cfg, prompt)
        if use_fl2va and fl2va_turbo8_lora and bool(s.get("h3_fl2va_turbo8", True)):
            shot_cfg = graphs.apply_h3_fl2va_turbo8(shot_cfg, fl2va_turbo8_lora)
        if s.get("context_windows"):
            shot_cfg["context_windows"] = s["context_windows"]
        sources = [*ref_locals, *[anchors_local[k] for k in spk_list], *motion_locals, guide_vid_local, ctrl_local, inp_src_local, inp_mask_local, ff_local, lf_local]
        key = digest((shot_cfg, active_models, "fl2va" if use_fl2va else "ref2va", eff_ref_names, prompt, _shot_cache_spec(s), [file_digest(p) if p else None for p in sources]))
        cache.force = only is not None
        if cache.check(out_raw, key) and meta_file.is_file():
            m = read_record(meta_file)
            if m and not _review_raw(s, m, out_raw, actual=cache.valid[out_raw]).get("raw_mismatch"):
                log(f"[s{idx:02d}] CACHED scene qc_failed={bool(m.get('qc_failed'))}")
                _extract_scene_anchors(s, out_raw, m)
                return direction.review_take(s, m)
        if meta_file.is_file():
            cache.archive.mkdir(parents=True, exist_ok=True)
            meta_file.replace(cache.archive / meta_file.name)
        line_text = str(s.get("line") or "").strip()
        must_events = vlm_qc.shot_events(s)

        def _run_and_score_scene_take(
            run_cfg: dict[str, Any], eff_prompt: str, seed: int, cand: Path, tag: str, attempt_no: int, *,
            save_latent: bool = False,
            init_video_path: Path | None = None,
            init_latent_path: Path | None = None,
            refine_denoise: float = 1.0,
        ) -> dict[str, Any]:
            cand_lat = cand.with_suffix(".latent")
            init_vid_digest = file_digest(init_video_path) if (init_video_path and init_video_path.is_file()) else None
            init_lat_digest = file_digest(init_latent_path) if (init_latent_path and init_latent_path.is_file()) else None
            use_lat_ref = bool((init_video_path or init_latent_path) and float(refine_denoise) < 0.99)
            base_m = active_models if (use_fl2va and not use_lat_ref) else models
            run_models = _resolve_run_models(base_m, run_cfg, sol_vae_name)
            cand_key = digest((key, run_cfg, run_models.get("video_vae"), seed, eff_prompt, round(float(refine_denoise), 3) if use_lat_ref else 1.0, init_vid_digest, init_lat_digest))
            if not cache.check(cand, cand_key):
                # --highvram 下 LoRA 补丁版 UNET 与原生无 LoRA UNET 或 fl2va/ref2va 切换会同时驻留两份 38GB 权重导致 OOM；切换时先自动 /free 卸载旧克隆
                if hasattr(client, "ensure_model_clean"):
                    lora_sig = json.dumps(run_cfg.get("loras") or run_cfg.get("lora") or "", sort_keys=True, ensure_ascii=False)
                    client.ensure_model_clean(f"h3:{run_models['diffusion']}:loras={lora_sig}")
                # 长场（>=328 帧）提交前若后端空闲则做一次轻量显存碎片回收（不卸载已加载权重），消除连续长镜 CUDA OOM 重试
                if int(s.get("length") or 0) >= 328 and hasattr(client, "free_cache_if_idle"):
                    client.free_cache_if_idle()
                init_vid_remote: str | None = None
                init_lat_remote: str | None = None
                if use_lat_ref:
                    if init_video_path and init_video_path.is_file():
                        init_vid_remote = _upload(spec, client, init_video_path, f"{spec.slug}_s{idx:02d}_{tag}_init.mp4")
                    if init_latent_path and init_latent_path.is_file() and init_latent_path.stat().st_size > 1024:
                        init_lat_remote = _upload(spec, client, init_latent_path, f"{spec.slug}_s{idx:02d}_{tag}_init.latent")
                if use_fl2va and not use_lat_ref:
                    g = graphs.h3_graph(
                        run_cfg, run_models, eff_prompt, seed, int(s["length"]), f"{spec.slug}_s{idx:02d}_{tag}",
                        first_frame=ff_remote, last_frame=lf_remote,
                        save_video_latent=bool(save_latent and can_save_latent),
                    )
                else:
                    g = graphs.h3_reference_graph(
                        run_cfg, run_models, eff_prompt, seed, int(s["length"]), eff_ref_names, f"{spec.slug}_s{idx:02d}_{tag}",
                        ref_audio_names=(aud_names or None), first_frame=ff_remote, last_frame=lf_remote,
                        ref_video_names=(motion_names or None),
                        ref_video_audio_names=(motion_audio_flags if any(motion_audio_flags) else None),
                        guide_video_name=guide_vid_remote, guide_frame_idx=0, guide_with_audio=True,
                        control_video_name=ctrl_remote, control_model_patch=(fun_control_patch if (ctrl_remote or inp_mask_remote) else None),
                        control_strength=float(s.get("control_strength", 0.85)),
                        control_start=float(s.get("control_start", 0.0)),
                        control_end=float(s.get("control_end", 0.85)),
                        inpaint_source_video=inp_src_remote, inpaint_mask_video=inp_mask_remote,
                        save_video_latent=bool(save_latent and can_save_latent),
                        init_video_name=init_vid_remote,
                        init_latent_name=init_lat_remote,
                        refine_denoise=(float(refine_denoise) if use_lat_ref else 1.0),
                    )
                t0 = time.time()
                for _oom_try in range(2):
                    try:
                        pid = _submit_with_retry(spec, client, g, f"[s{idx:02d}]")
                        sol_tag = (
                            "+sched_sol" if run_cfg.get("h3_sched_sol_attn")
                            else (f"+solattn({float(run_cfg['h3_sol_attn'].get('tau', 1.0)):.1f})" if isinstance(run_cfg.get("h3_sol_attn"), dict) else ("+solattn" if run_cfg.get("h3_sol_attn") else ""))
                        )
                        cache_tag = (
                            "+liteca" if (run_cfg.get("h3_liteca") and int(run_cfg.get("steps", 24)) >= 13)
                            else ("+spectrum" if (run_cfg.get("h3_spectrum") and int(run_cfg.get("steps", 24)) >= 13) else "")
                        )
                        eng_tag = "+fl2va" if (use_fl2va and not use_lat_ref) else ("+ff_ref" if first_frame_only else "")
                        turbo8_tag = "+turbo8" if (use_fl2va and not use_lat_ref and int(run_cfg.get("steps", 24)) == 8 and any("8step" in str(x.get("name") if isinstance(x, dict) else (x[0] if isinstance(x, (list, tuple)) else x)).lower() for x in (run_cfg.get("loras") or []))) else ""
                        log(f"[s{idx:02d}] SUBMIT scene {tag} beats={len(s.get('beats') or [])} refs={['ff'] if (first_frame_only and not use_fl2va) else ([] if use_fl2va else refs)}{eng_tag}{turbo8_tag}{'+lf' if lf_remote else ''}{'+faces' if face_idx else ''}{'+angle34' if angle_idx else ''}{'+scene' if scene_idx else ''}{'+motion' if motion_names else ''}{'+tail5' if guide_vid_remote else ''}{'+ctrl' if (ctrl_remote or inp_mask_remote) else ''}{sol_tag}{cache_tag}{f'+latref({float(refine_denoise):.2f})' if use_lat_ref else ''} "
                            f"voices={spk_list} len={s['length']}f steps={run_cfg['steps']} seed={seed} pid={pid}")
                        entry = _wait_with_heal(spec, client, pid, f"[s{idx:02d}]", timeout=3600)
                        break
                    except Exception as _exc:
                        _msg = str(_exc).lower()
                        if _oom_try == 0 and ("out of memory" in _msg or "allocation on device" in _msg):
                            log(f"[s{idx:02d}] 捕获云端 CUDA OOM，自动 /free 清空显存缓存并重试 1 次...")
                            try:
                                client.free(unload_models=True, free_memory=True)
                            except Exception:
                                pass
                            time.sleep(3)
                            continue
                        raise
                outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                assert outs, "ComfyUI 没有产出"
                client.download(outs[-1], cand)
                assert vid.mp4_valid(cand, ff, fp), "下载的 mp4 无效"
                got_latent = False
                if save_latent and can_save_latent:
                    lat_outs = client.outputs(entry, kinds=("latents",))
                    if lat_outs:
                        try:
                            client.download(lat_outs[-1], cand_lat)
                            got_latent = True
                        except Exception as exc:
                            log(f"[s{idx:02d}] 保存原始 Latent 侧车失败(不影响成片): {exc}")
                cache.commit(cand, with_latent=got_latent)
                log(f"[s{idx:02d}] DONE scene {tag} {vid.probe_resolution(cand, ff, fp)} in {time.time() - t0:.0f}s")
            cand_dur = float(vid.probe_duration(cand, ff, fp) or (int(s["length"]) / 24.0))
            wins = cine.scene_beat_windows(s, cand_dur)
            # 每个镜头取中段 1 帧（最高 6 镜，覆盖 15 秒长场戏）；镜头不足 3 个时再补开头与结尾
            qc_times = [round((a + b) / 2.0, 3) for a, b in wins]
            if len(qc_times) < 3:
                qc_times = sorted({round(min(0.4, cand_dur * 0.1), 3), *qc_times, round(max(0.3, cand_dur - 0.4), 3)})
            if len(wins) == 1:
                qc_times = [round(cand_dur * t, 3) for t in (0.06, 0.26, 0.5, 0.74, 0.94)]
            from filmkit.pipeline import motion_qc

            # 5 路只读质检（ArcFace / VLM / ASR / 逐角色声纹 / Farneback+GNM-729）并发执行，显著缩短 GPU 轮间空等
            with ThreadPoolExecutor(max_workers=5) as _qc_pool:
                f_ident = _qc_pool.submit(score_scene_identity, spec, s, cand, ff, fp)
                f_vlm = _qc_pool.submit(
                    vlm_qc.evaluate_shot_clip,
                    cand, first_frame_path=(ff_local if len(wins) <= 1 else None), prompt_context=scene_qc_context(s),
                    preset=str(getattr(spec, "preset", "") or "live_action_drama"),
                    must_show_events=(must_events or None), settings=qc, ffmpeg=ff, ffprobe=fp,
                    sample_frames=max(5, len(qc_times)), sample_times=qc_times,
                )
                f_asr = (
                    _qc_pool.submit(audio_sync.evaluate_shot_audio, cand, line_text, settings=qc, ffmpeg=ff, voice_anchor_path=None)
                    if line_text
                    else None
                )
                f_vt = (
                    _qc_pool.submit(
                        score_scene_voice_timbre, ff, cand, s, cand_dur, anchors_local,
                        min_sim=float(spec.scene_voice_timbre_min_sim),
                    )
                    if (line_text and anchors_local)
                    else None
                )
                f_dyn = _qc_pool.submit(
                    motion_qc.evaluate_clip_dynamics,
                    cand,
                    ffmpeg=ff,
                    has_speech=bool(line_text),
                    expected_cuts=max(0, len(wins) - 1),
                )
                ident = f_ident.result()
                vlm_res = f_vlm.result()
                asr_res = f_asr.result() if f_asr is not None else {"passed": True, "skipped": True, "match_ratio": 1.0, "accent_issues": "无"}
                vt_res = f_vt.result() if f_vt is not None else {"passed": True, "skipped": True, "per_beat": [], "min_sim": 1.0, "mean_sim": 1.0}
                dyn_res = f_dyn.result()
            if not vt_res.get("skipped"):
                asr_res = {**asr_res, "scene_voice_timbre": vt_res}
            asr_ok = vlm_qc.review_passed(asr_res) and bool(vt_res.get("passed", True))
            vlm_ok = vlm_qc.review_passed(vlm_res)
            judge = judge_scene_candidate(
                s, ident, vlm_ok=vlm_ok, asr_ok=asr_ok,
                events_ok=bool(vlm_res.get("events_ok", True)), missing_events=list(vlm_res.get("missing_events") or []),
            )
            if not vt_res.get("skipped") and not vt_res.get("passed"):
                judge = {**judge, "reasons": list(judge.get("reasons") or []) + list(vt_res.get("issues") or [])}
            if len(wins) <= 1 and not dyn_res.get("skipped") and bool(dyn_res.get("unplanned_cut_flag")):
                judge = {
                    **judge,
                    "passed": False,
                    "reasons": list(judge.get("reasons") or []) + [
                        f"单镜中途非预期跳切(h3={float(dyn_res.get('min_hist_corr_3', 0)):.2f},g3={float(dyn_res.get('max_gray_diff_3', 0)):.2f})"
                    ],
                }
            if not dyn_res.get("skipped") and bool(dyn_res.get("burned_subtitle_flag")):
                judge = {
                    **judge,
                    "passed": False,
                    "reasons": list(judge.get("reasons") or []) + [
                        f"画面内烧出AI假字幕(p75={int(dyn_res.get('burned_sub_p75', 0))},max={int(dyn_res.get('burned_sub_max', 0))})"
                    ],
                }
            rec = {
                "shot": idx, "speaker": s.get("speaker", ""), "attempt": attempt_no, "tag": tag, "seed": seed,
                "clip": str(cand), "face_keys": refs, "identity": ident, "vlm": vlm_res, "asr": asr_res,
                "voice_timbre": vt_res, "dynamics": dyn_res, "asr_ok": asr_ok, "vlm_ok": vlm_ok, "judge": judge, "scene": True,
                "turbo": _is_turbo_run_cfg(run_cfg),
            }
            if guide_n > 0:
                rec["tail_guide_frames"] = int(guide_n)
            per = " ".join(
                f"镜{pb['beat']}:{pb['key']}={float(pb.get('mean') or 0):.3f}/露脸{float(pb.get('presence') or 0) * 100:.0f}%"
                for pb in ident["per_beat"] if not pb.get("skipped")
            )
            dyn_txt = _format_dynamics_log(dyn_res)
            vt_txt = f" 音色={vt_res.get('mean_sim', 1.0):.2f}(最低{vt_res.get('min_sim', 1.0):.2f})" if not vt_res.get("skipped") else ""
            log(f"[s{idx:02d}] QC scene {tag}: {per} | VLM={vlm_res.get('overall_score')} issues={vlm_res.get('issues')}{dyn_txt} | "
                f"ASR={asr_res.get('match_ratio')} accent={asr_res.get('accent_issues')}{vt_txt} | {'PASS' if judge['passed'] else '未过: ' + '；'.join(judge['reasons'])}")
            return direction.review_take(s, rec)

        tries: list[dict[str, Any]] = []
        fast_turbo = os.environ.get("FILMKIT_FAST_TURBO", "0").strip().lower() in ("1", "true", "on")
        fast_use_turbo_lora = os.environ.get("FILMKIT_FAST_USE_TURBO", "0").strip().lower() in ("1", "true", "on")
        n_drafts = int(s.get("draft_takes") if s.get("draft_takes") is not None else spec.draft_takes)
        if fast_turbo:
            # 快速直拍模式（--fast / FILMKIT_FAST_TURBO=1）：
            # 默认使用 18 步全精度 + Spectrum 无损单遍直出（消除 8 步 Turbo 嘴型漂移，黄金短镜仅 ~3min/镜）；
            # 若显式设 FILMKIT_FAST_USE_TURBO=1 且云端有 Turbo LoRA 才切回 8 步 Turbo。
            if fast_use_turbo_lora and turbo_lora_name:
                fast_cfg = {**shot_cfg, **graphs.H3_TURBO_PRESET}
                fast_cfg.pop("h3_spectrum", None)
                fast_cfg.pop("h3_liteca", None)
                if sol_attn_on_drafts and not fast_cfg.get("h3_sol_attn") and not fast_cfg.get("h3_sched_sol_attn"):
                    fast_cfg["h3_sol_attn"] = {"tau": 1.0, "thresh_type": "diag", "int8_qk": False, "int8_pv": False}
                    fast_cfg["h3_safe_sage_attention"] = False
                fast_cfg["loras"] = _merge_lora_stack(list(shot_cfg.get("loras") or []), (turbo_lora_name, float(graphs.H3_TURBO_PRESET.get("lora_strength", 1.0))))
                fast_cfg.pop("lora", None)
            else:
                fast_cfg = {**shot_cfg, "steps": min(int(shot_cfg.get("steps") or 20), 18)}
            allow_asr_retry = os.environ.get("FILMKIT_FAST_ASR_RETRY", "1").strip().lower() not in ("0", "false", "off")
            max_fast = 2 if allow_asr_retry else 1
            last_fix_hint = ""
            for attempt in range(max_fast):
                seed = int(s["seed"]) + attempt * 7919
                cand = spec.cand_dir / f"shot_{idx:02d}_fast{attempt}.mp4"
                is_single_beat = len(s.get("beats") or []) <= 1
                eff_prompt = build_scene_reroll_prompt(prompt, last_fix_hint, single_beat=is_single_beat, shot=s) if (attempt > 0 and (last_fix_hint or is_single_beat)) else prompt
                rec = _run_and_score_scene_take(fast_cfg, eff_prompt, seed, cand, f"fast{attempt}", attempt, save_latent=True)
                tries.append(rec)
                last_fix_hint = direction.correction(rec)
                fast_vlm_score = vlm_qc.review_score(rec.get("vlm"))
                fast_id_mean = float(rec["judge"]["primary_mean"])
                if _fast_take_acceptable(s, rec):
                    break
                if attempt + 1 < max_fast:
                    log(
                        f"[s{idx:02d}] FAST MODE 首遍存在明显短板 "
                        f"(ASR={rec['asr'].get('match_ratio')}, VLM={fast_vlm_score:.2f}, ID={fast_id_mean:.3f})，自动快补 1 遍择优..."
                    )
        elif n_drafts > 0 and turbo_lora_name:
            # 阶段 1：用 LightX2V Turbo 8 步加速插件 + SolAttentionPatch(tau=1.0) 低成本快抽多版草稿（G4 实测 ~2.46x 叠加提速）
            turbo_cfg = {**shot_cfg, **graphs.H3_TURBO_PRESET}
            turbo_cfg.pop("h3_spectrum", None)
            turbo_cfg.pop("h3_liteca", None)
            if sol_attn_on_drafts and not turbo_cfg.get("h3_sol_attn") and not turbo_cfg.get("h3_sched_sol_attn"):
                turbo_cfg["h3_sol_attn"] = {"tau": 1.0, "thresh_type": "diag", "int8_qk": False, "int8_pv": False}
                turbo_cfg["h3_safe_sage_attention"] = False
            turbo_cfg["loras"] = _merge_lora_stack(list(shot_cfg.get("loras") or []), (turbo_lora_name, float(graphs.H3_TURBO_PRESET.get("lora_strength", 1.0))))
            turbo_cfg.pop("lora", None)
            drafts: list[dict[str, Any]] = []
            d_hint = ""
            want_early_stop = bool(s.get("draft_early_stop", spec.draft_early_stop)) and os.environ.get("FILMKIT_DRAFT_EARLY_STOP", "1") not in ("0", "false", "off")
            for di in range(n_drafts):
                d_seed = int(s["seed"]) + di * 7919
                d_cand = spec.cand_dir / f"shot_{idx:02d}_d{di}.mp4"
                d_prompt = build_scene_reroll_prompt(prompt, d_hint, single_beat=(len(s.get("beats") or []) <= 1), shot=s) if (di > 0 and d_hint) else prompt
                # 草稿同步落盘原始 Latent 侧车（0 额外推理耗时），既支持二阶段低噪精修，也支持草稿直接胜出后无损直超 1080P
                d_rec = _run_and_score_scene_take(turbo_cfg, d_prompt, d_seed, d_cand, f"draft{di}", di, save_latent=True)
                d_rec["_used_prompt"] = d_prompt
                drafts.append(d_rec)
                d_hint = direction.correction(d_rec)
                if d_rec.get("review_pending"):
                    break
                if want_early_stop and di >= 1 and _is_high_score_draft(d_rec):
                    log(f"[s{idx:02d}] EARLY STOP drafts at draft{di}: VLM={d_rec['vlm'].get('overall_score')} id={d_rec['judge']['primary_mean']:.3f}（已达高标，提前进入精拍）")
                    break
            drafts_sorted = sorted(drafts, key=_candidate_rank_key, reverse=True)
            top_draft = drafts_sorted[0]
            log(f"[s{idx:02d}] TURBO DRAFT WINNER: {top_draft['tag']} seed={top_draft['seed']} passed={top_draft['judge']['passed']} id={top_draft['judge']['primary_mean']:.3f}")
            if top_draft.get("review_pending") or (bool(s.get("turbo_direct", spec.turbo_direct)) and top_draft["judge"]["passed"]):
                tries = drafts
            else:
                # 阶段 2：当草稿已过审时用低噪（denoise<=0.38）轻精修皮肤与织物肌理并锁死原声口型；
                # 当草稿未过审（如人脸/画面/台词短板）时不绑定失败草稿 Latent/旧音轨，直接以 20 步全精度原生音画同步重生成！
                n_refine = max(1, int(s.get("refine_takes") or spec.refine_takes or 1))
                use_lat_refine = (
                    bool(s.get("draft_latent_refine", spec.draft_latent_refine))
                    and os.environ.get("FILMKIT_DRAFT_LATENT_REFINE", "1") not in ("0", "false", "off")
                    and client.has_node("LTXVConcatAVLatent")
                )
                cfg_denoise = float(s.get("draft_refine_denoise") or spec.draft_refine_denoise or 0.36)
                refines: list[dict[str, Any]] = []
                for ri, win_d in enumerate(drafts_sorted[:n_refine]):
                    win_passed = bool((win_d.get("judge") or {}).get("passed"))
                    win_hint = direction.correction(win_d)
                    base_r_prompt = str(win_d.get("_used_prompt") or prompt)
                    lock_this_draft = bool(use_lat_refine and win_passed)
                    r_prompt = base_r_prompt if (lock_this_draft or not win_hint) else build_scene_reroll_prompt(prompt, win_hint, single_beat=(len(s.get("beats") or []) <= 1), shot=s)
                    r_denoise = min(0.42, cfg_denoise) if lock_this_draft else 1.0
                    r_cand = spec.cand_dir / f"shot_{idx:02d}_t{ri}.mp4"
                    win_clip = Path(win_d["clip"])
                    win_lat = RenderCache.verified_latent(win_clip) if lock_this_draft else None
                    r_rec = _run_and_score_scene_take(
                        shot_cfg, r_prompt, int(win_d["seed"]), r_cand, f"refine{ri}", ri,
                        save_latent=True,
                        init_video_path=(win_clip if (lock_this_draft and win_clip.is_file()) else None),
                        init_latent_path=win_lat,
                        refine_denoise=r_denoise,
                    )
                    refines.append(r_rec)
                tries = refines + drafts
        else:
            last_fix_hint = ""
            for attempt in range(max(1, int(s.get("max_takes") or spec.max_tries), int(s.get("min_takes") or spec.min_takes or 1))):
                seed = int(s["seed"]) + attempt * 7919
                cand = spec.cand_dir / f"shot_{idx:02d}_t{attempt}.mp4"
                is_single_beat = len(s.get("beats") or []) <= 1
                eff_prompt = build_scene_reroll_prompt(prompt, last_fix_hint, single_beat=is_single_beat, shot=s) if (attempt > 0 and (last_fix_hint or is_single_beat)) else prompt
                rec = _run_and_score_scene_take(shot_cfg, eff_prompt, seed, cand, f"try{attempt}", attempt, save_latent=True)
                tries.append(rec)
                last_fix_hint = direction.correction(rec)
                if rec.get("review_pending"):
                    break
                if rec["judge"]["passed"] and attempt + 1 >= int(s.get("min_takes") or getattr(spec, "min_takes", 1) or 1):
                    break
        best = dict(pick_best(tries))
        if guide_n > 0:
            best["tail_guide_frames"] = int(guide_n)
        shutil.copy2(best["clip"], out_raw)
        best_lat = RenderCache.verified_latent(Path(best["clip"]))
        if best_lat:
            shutil.copy2(best_lat, out_raw.with_suffix(".latent"))
            best["latent"] = str(out_raw.with_suffix(".latent"))
        best["qc_failed"] = not best["judge"]["passed"]
        best["candidates"] = [
            {"attempt": t["attempt"], "tag": t.get("tag", ""), "passed": t["judge"]["passed"], "primary": t["judge"]["primary_mean"], "reasons": t["judge"]["reasons"]}
            for t in tries
        ]
        cache.commit(out_raw, with_latent=bool(best_lat))
        best["raw_digest"] = cache.valid[out_raw]
        write_record(meta_file, best)
        log(f"[s{idx:02d}] PICKED scene {best.get('tag') or ('try' + str(best['attempt']))} {'⚠ 仍未通过质检' if best['qc_failed'] else '合格'} {best['candidates']}")
        _extract_scene_anchors(s, out_raw, best)
        return best

    from filmkit import cinematography as cine

    results: list[dict[str, Any]] = []
    cache = RenderCache(cfg, None, spec.film_dir, lambda p: p.is_file() and vid.mp4_valid(p, ff, fp), False)
    for position, s in enumerate(spec.shots):
        idx = int(s["idx"])
        out_raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        meta_file = spec.raw_dir / f"shot_{idx:02d}_meta.json"
        previous_shot = spec.shots[position - 1] if position else {}
        previous_raw = None
        if previous_shot and results and results[-1].get("shot") == previous_shot["idx"] and not results[-1].get("qc_failed"):
            prev_path = spec.raw_dir / f"shot_{previous_shot['idx']:02d}_raw.mp4"
            if prev_path.is_file():
                previous_raw = prev_path
        if only is not None and idx not in only:
            m = read_record(meta_file)
            if out_raw.is_file() and vid.mp4_valid(out_raw, ff, fp):
                if cine.is_scene_shot(s):
                    _extract_scene_anchors(s, out_raw, m)
                else:
                    _extract_anchor(s, out_raw, m)
            if meta_file.is_file():
                results.append(_review_raw(s, m, out_raw))
            continue

        if cine.is_scene_shot(s):
            results.append(_render_scene(s, idx, out_raw, meta_file))
            continue

        anc_key = s.get("use_anchor")
        line_text = str(s.get("line") or s.get("dialogue") or "").strip()
        anc_name = (anchors_remote.get(anc_key) if (anc_key and line_text) else None)
        # 支持首帧与尾帧双锚定（shot["first_frame"] 或 AUTO_FIRST_FRAME 预生成首帧 -> H3 MiniMaxH3AddGuide 锁死机位与武器构图）
        ff_remote = None
        ff_local = _resolve_shot_first_frame(spec, s)
        if ff_local and ff_local.is_file():
            ff_local = vid.normalize_first_frame_image(
                ff, ff_local,
                spec.film_dir / "assets" / f"ff_aligned_s{idx:02d}_{int(cfg['width'])}x{int(cfg['height'])}.jpg",
                int(cfg["width"]), int(cfg["height"]), ffprobe=fp,
            )
            ff_remote = _upload(spec, client, ff_local, f"{spec.slug}_s{idx:02d}_ff{ff_local.suffix}")
        no_face_insert = cine.is_no_face_shot(s)
        # 只要首帧图（ff_local）已锁入道具构图，H3 视频阶段默认不再重复喂棚拍道具单图（无论有脸文戏镜还是无脸微距镜，
        # 都避免道具近景板抢占人脸权重、诱发中段硬拉镜头或画风割裂；特例可设 include_prop_refs_with_ff=True）
        skip_prop_refs = bool(ff_local and not s.get("include_prop_refs_with_ff"))
        shot_ref_keys = list(s.get("refs") or [])
        if not skip_prop_refs:
            shot_ref_keys += [pk for pk in (s.get("prop_refs") or []) if pk not in shot_ref_keys]
        ref_names = [uploaded[k] for k in shot_ref_keys if k in uploaded]
        lf_local: Path | None = None
        lf_remote = None
        if s.get("last_frame"):
            lf_p = Path(s["last_frame"])
            if lf_p.is_file():
                lf_local = lf_p
                lf_remote = _upload(spec, client, lf_p, f"{spec.slug}_s{idx:02d}_lf{lf_p.suffix}")
        elif ff_local and ff_remote and (
            bool(s.get("lock_first_last"))
            or (no_face_insert and s.get("lock_first_last", True) is not False)
        ):
            lf_local = ff_local
            lf_remote = ff_remote
        face_keys = spec.face_refs_for(s)
        face_paths = [spec.ref_files[k] for k in face_keys]
        prompt = spec.h3_prompt(s, has_voice_anchor=bool(anc_name))
        use_shot_fl2va = bool(ff_remote and fl2va_models and not anc_name and not bool(s.get("keep_ref_images_with_first_frame", False)) and not bool(s.get("force_ref2va", False)))
        shot_cfg_single = dict(cfg)
        if s.get("loras"):
            shot_cfg_single["loras"] = _merge_lora_stack(list(cfg.get("loras") or []) + list(s.get("loras") or []))
        if realism_loras and bool(s.get("h3_realism_loras", True)):
            shot_cfg_single, prompt = graphs.apply_h3_realism_loras(
                shot_cfg_single, prompt, loras=realism_loras, triggers=realism_triggers,
            )
        if use_shot_fl2va and fl2va_turbo8_lora and bool(s.get("h3_fl2va_turbo8", True)):
            shot_cfg_single = graphs.apply_h3_fl2va_turbo8(shot_cfg_single, fl2va_turbo8_lora)
        refs = [spec.ref_files.get(k) or spec.prop_bible[k]["path"] for k in shot_ref_keys if k in uploaded]
        sources = [*refs, ff_local, lf_local, anchors_local.get(anc_key) if anc_name else None]
        key = digest((shot_cfg_single, fl2va_models if use_shot_fl2va else models, prompt, _shot_cache_spec(s), [file_digest(p) if p else None for p in sources]))
        cache.force = only is not None
        if cache.check(out_raw, key) and meta_file.is_file():
            m = read_record(meta_file)
            if m and not _review_raw(s, m, out_raw, actual=cache.valid[out_raw]).get("raw_mismatch"):
                log(f"[s{idx:02d}] CACHED qc_failed={bool(m.get('qc_failed'))}")
                _extract_anchor(s, out_raw, m)
                results.append(direction.review_take(s, m))
                continue
        if meta_file.is_file():
            cache.archive.mkdir(parents=True, exist_ok=True)
            meta_file.replace(cache.archive / meta_file.name)
        tries: list[dict[str, Any]] = []
        last_fix_hint = ""
        must_events = vlm_qc.shot_events(s)
        for attempt in range(max(1, spec.max_tries)):
            seed = int(s["seed"]) + attempt * 7919
            cand = spec.cand_dir / f"shot_{idx:02d}_t{attempt}.mp4"
            eff_prompt = (
                vlm_qc.build_reroll_prompt(prompt, last_fix_hint)
                if (attempt > 0 and last_fix_hint)
                else prompt
            )
            if not cache.check(cand, digest((key, seed, eff_prompt))):
                route_dec = resolve_production_shot_engine(spec, s, comfy_url=getattr(client, "host", ""))
                routed_engine = str(route_dec.get("engine") or "comfy_h3").strip().lower()
                if routed_engine != "comfy_h3":
                    from filmkit.serve import engines as srv_engines

                    t0 = time.time()
                    hyb_st = {
                        "comfy_host": getattr(client, "host", ""),
                        "video_i2v_engine": routed_engine,
                        "hybrid_routing_enabled": False,
                        "vlm_qc_enabled": False,
                        "asr_qc_enabled": False,
                        **(spec.hybrid_settings or {}),
                    }
                    log(f"[s{idx:02d}] HYBRID ROUTE try{attempt} -> {routed_engine} ({route_dec.get('reason', '')})")
                    srv_engines.animate_shot_i2v(
                        (ff_local if (ff_local and ff_local.is_file()) else None),
                        str(s.get("prompt") or s.get("action") or eff_prompt),
                        spec.aspect,
                        round(int(s.get("length", 141)) / 24.0, 2),
                        hyb_st,
                        cand,
                        dialogue=str(s.get("dialogue") or s.get("line") or ""),
                        acting=str(s.get("acting") or ""),
                        sfx=str(s.get("sfx") or ""),
                        preset=str(spec.preset or "live_action_drama"),
                        ref_image_paths=(face_paths or None),
                        last_frame_path=(lf_local if (lf_local and lf_local.is_file()) else None),
                        vlm_qc=False,
                        comfy_host=getattr(client, "host", ""),
                        shot_scale=str(s.get("shot_scale") or ""),
                    )
                    assert vid.mp4_valid(cand, ff, fp), f"混合路由引擎 {routed_engine} 产出的 mp4 无效"
                    cache.commit(cand)
                    log(f"[s{idx:02d}] DONE hybrid({routed_engine}) try{attempt} {vid.probe_resolution(cand, ff, fp)} in {time.time() - t0:.0f}s")
                else:
                    shot_eff_refs = ([ff_remote] if (ff_remote and not ref_names and "<Picture 1>" in eff_prompt) else ref_names)
                    if hasattr(client, "ensure_model_clean"):
                        _m_tag = (fl2va_models["diffusion"] if use_shot_fl2va else models["diffusion"])
                        _l_sig = json.dumps(shot_cfg_single.get("loras") or shot_cfg_single.get("lora") or "", sort_keys=True, ensure_ascii=False)
                        client.ensure_model_clean(f"h3:{_m_tag}:shot:loras={_l_sig}")
                    if use_shot_fl2va:
                        g = graphs.h3_graph(
                            shot_cfg_single, _resolve_run_models(fl2va_models, shot_cfg_single, sol_vae_name), _normalize_fl2va_prompt(eff_prompt), seed, int(s.get("length", 141)), f"{spec.slug}_s{idx:02d}_t{attempt}",
                            first_frame=ff_remote, last_frame=lf_remote,
                        )
                    else:
                        g = graphs.h3_reference_graph(
                            shot_cfg_single, _resolve_run_models(models, shot_cfg_single, sol_vae_name), eff_prompt, seed, int(s.get("length", 141)), shot_eff_refs, f"{spec.slug}_s{idx:02d}_t{attempt}",
                            ref_audio_names=([anc_name] if anc_name else None), first_frame=ff_remote, last_frame=lf_remote,
                        )
                    t0 = time.time()
                    pid = _submit_with_retry(spec, client, g, f"[s{idx:02d}]")
                    log(f"[s{idx:02d}] SUBMIT try{attempt} spk={s.get('speaker','')} eng={'fl2va' if use_shot_fl2va else 'ref2va'} refs={shot_ref_keys} anchor={bool(anc_name)} ff={bool(ff_remote)} lf={bool(lf_remote)} seed={seed} pid={pid}")
                    entry = _wait_with_heal(spec, client, pid, f"[s{idx:02d}]", timeout=1800)
                    outs = client.outputs(entry, kinds=("videos", "gifs", "images"))
                    assert outs, "ComfyUI 没有产出"
                    client.download(outs[-1], cand)
                    assert vid.mp4_valid(cand, ff, fp), "下载的 mp4 无效"
                    cache.commit(cand)
                    log(f"[s{idx:02d}] DONE try{attempt} {vid.probe_resolution(cand, ff, fp)} in {time.time() - t0:.0f}s")

            if face_paths:
                ident = vlm_qc.score_clip_identity_multi(face_paths, cand, frames=5, ffmpeg=ff, ffprobe=fp)
            else:
                ident = {"skipped": True, "per_ref": []}
            vlm_res = vlm_qc.evaluate_shot_clip(
                cand, first_frame_path=(ff_local if (ff_local and ff_local.is_file()) else None),
                prompt_context=str(s.get("action") or s.get("prompt") or ""),
                preset=str(getattr(spec, "preset", "") or "live_action_drama"),
                must_show_events=(must_events or None),
                settings=qc, ffmpeg=ff, ffprobe=fp,
            )
            anc_local = anchors_local.get(anc_key) if (anc_key and line_text) else None
            if line_text:
                asr_res = audio_sync.evaluate_shot_audio(cand, line_text, settings=qc, ffmpeg=ff, voice_anchor_path=anc_local)
            else:
                asr_res = {"passed": True, "skipped": True, "match_ratio": 1.0, "accent_issues": "无"}
            asr_ok = vlm_qc.review_passed(asr_res)
            vlm_ok = vlm_qc.review_passed(vlm_res)
            events_ok = bool(vlm_res.get("events_ok", True))
            missing_events = list(vlm_res.get("missing_events") or [])
            last_fix_hint = str(vlm_res.get("fix_hint") or "").strip()
            from filmkit.pipeline import motion_qc

            dyn_res = motion_qc.evaluate_clip_dynamics(cand, ffmpeg=ff, has_speech=bool(line_text))
            judge = judge_candidate(s, ident, face_keys, vlm_ok=vlm_ok, asr_ok=asr_ok,
                                    events_ok=events_ok, missing_events=missing_events,
                                    costar_min_id=spec.costar_min_id, presence_min=spec.presence_min)
            rec = {
                "shot": idx, "speaker": s.get("speaker", ""), "attempt": attempt, "seed": seed, "clip": str(cand),
                "face_keys": face_keys, "identity": ident, "vlm": vlm_res, "asr": asr_res,
                "dynamics": dyn_res, "asr_ok": asr_ok, "vlm_ok": vlm_ok, "judge": judge,
            }
            rec = direction.review_take(s, rec)
            judge = rec["judge"]
            last_fix_hint = direction.correction(rec)
            tries.append(rec)
            per = " ".join(
                f"{face_keys[i]}={float(p.get('mean') or 0):.3f}/在画{float(p.get('presence') or 0) * 100:.0f}%"
                for i, p in enumerate(ident.get("per_ref") or [])
            )
            dyn_txt = _format_dynamics_log(dyn_res)
            log(f"[s{idx:02d}] QC try{attempt}: {per} | VLM={vlm_res.get('overall_score')} issues={vlm_res.get('issues')}{dyn_txt} | "
                f"ASR={asr_res.get('match_ratio')} accent={asr_res.get('accent_issues')} | {'PASS' if judge['passed'] else '未过: ' + '；'.join(judge['reasons'])}")
            if judge["passed"] or rec.get("review_pending"):
                break

        best = pick_best(tries)
        shutil.copy2(best["clip"], out_raw)
        best = dict(best)
        best["qc_failed"] = not best["judge"]["passed"]
        best["candidates"] = [
            {"attempt": t["attempt"], "passed": t["judge"]["passed"], "primary": t["judge"]["primary_mean"], "reasons": t["judge"]["reasons"]}
            for t in tries
        ]
        cache.commit(out_raw)
        best["raw_digest"] = cache.valid[out_raw]
        write_record(meta_file, best)
        flag = "⚠ 仍未通过质检，已标记 qc_failed" if best["qc_failed"] else "合格"
        log(f"[s{idx:02d}] PICKED try{best['attempt']} {flag} {best['candidates']}")
        results.append(best)
        _extract_anchor(s, out_raw, best)

    (spec.film_dir / "gen_qc_report.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    failed = collect_failed(spec)
    if failed:
        log("⚠ 以下镜头重拍后仍未通过质检（封装成片前会拦截）：" + "、".join(f"镜{m['shot']}" for m in failed))
    return results


# ---------------------------------------------------------------- 封装
def _ensure_bgm(spec: FilmSpec, api_key: str, ff: str, total: float) -> Path | None:
    fp = vid.find_ffprobe(ff)
    meta_p = spec.bgm_file.with_suffix(spec.bgm_file.suffix + ".meta.json")
    want_sig = hashlib.sha1(f"{spec.bgm_prompt}|{int(total // 25)}".encode("utf-8")).hexdigest()[:12]
    existing_valid = False
    existing_source = ""
    if spec.bgm_file.is_file() and spec.bgm_file.stat().st_size > 16_000:
        bgm_dur = float(vid.probe_duration(spec.bgm_file, ff, fp) or 0.0)
        saved_sig = ""
        if meta_p.is_file():
            try:
                meta_d = json.loads(meta_p.read_text(encoding="utf-8"))
                saved_sig = str(meta_d.get("sig") or "")
                existing_source = str(meta_d.get("source") or "")
            except Exception:
                saved_sig = ""
        existing_valid = bgm_dur >= 20.0
        # 跨集共享配乐（spec.bgm_prompt 为空）或存量高质量配乐已有效时，直接安全复用，绝不原地覆写成廉价电子合成嗡鸣
        if existing_valid and not (spec.bgm_prompt or "").strip():
            log(f"[BGM] 复用已有共享高质量配乐 ({spec.bgm_file.name}, {bgm_dur:.1f}s)")
            return spec.bgm_file
        # 若存量配乐时长足以覆盖全片（>=85%），或系同配置刚生成的 Lyria 原声，则安全复用；否则重新生成匹配新片长的配乐防中段硬跳
        if bgm_dur >= max(30.0, total * 0.85) or (saved_sig == want_sig and bgm_dur >= 25.0):
            return spec.bgm_file
        log(f"[BGM] 检测到旧配乐时长 ({bgm_dur:.1f}s) 与当前成片 ({total:.1f}s) 不匹配，尝试重新生成完整配乐...")
    from filmkit import google_models as _gm
    from filmkit.pipeline import audio_post

    act_bgm = audio_post.build_act_structured_score_prompt(spec.shots, spec.bgm_prompt) if spec.bgm_prompt else None
    skip_lyria = _gm.zero_gemini_mode() or (_gm.gemini_fatal_error() is not None)
    if spec.bgm_prompt and api_key and not skip_lyria:
        try:
            res = sfx_mod.generate_lyria_bgm(act_bgm["prompt"], spec.bgm_file, api_key=api_key, model="", timeout=150)
            try:
                meta_p.write_text(json.dumps({"sig": want_sig, "source": "lyria", "total": round(total, 1)}), encoding="utf-8")
            except OSError:
                pass
            log(f"[BGM] Google Lyria 分幕动态配乐 ({res.get('model')}, {act_bgm['bpm']}BPM {act_bgm['keyscale']}) {res.get('bytes', 0) // 1024}KB")
            return spec.bgm_file
        except Exception as exc:
            _gm.check_and_trip_gemini_http_error(exc)
            log(f"[BGM] Lyria 生成失败: {exc}")
    # 零 Gemini API 二级通道：若自有云端 GPU 控制端在线，自动调用开源 ACE-Step / MusicGen (/generate-bgm)
    if spec.bgm_prompt and spec.session_file and spec.session_file.is_file():
        try:
            sess_info = json.loads(spec.session_file.read_text(encoding="utf-8"))
            ctrl_url = str(sess_info.get("control_url") or "").strip()
            ctrl_tok = str(sess_info.get("control_token") or "").strip()
            if ctrl_url and ctrl_tok:
                r_bgm = sfx_mod.generate_remote_gpu_bgm(
                    ctrl_url,
                    ctrl_tok,
                    (act_bgm["prompt"] if act_bgm else spec.bgm_prompt),
                    spec.bgm_file,
                    duration_sec=max(45.0, float(total or 60.0) + 6.0),
                )
                try:
                    meta_p.write_text(
                        json.dumps({"sig": want_sig, "source": str(r_bgm.get("engine") or "remote_gpu"), "total": round(total, 1)}),
                        encoding="utf-8",
                    )
                except OSError:
                    pass
                log(f"[BGM] 自有 GPU 开源配乐 ({r_bgm.get('model', 'acestep')}) {r_bgm.get('bytes', 0) // 1024}KB")
                return spec.bgm_file
        except Exception as exc:
            log(f"[BGM] 云端 GPU 开源配乐跳过: {exc}")
    if existing_valid and existing_source != "cinematic_synth":
        log(f"[BGM] 保留现有高质量配乐 ({spec.bgm_file.name})，跳过内置合成降级")
        return spec.bgm_file
    bp = (spec.bgm_prompt or "").lower()
    fallback_mood = (
        "warm" if any(k in bp for k in ("warm", "family", "heartwarming", "piano", "温馨", "温情", "感动", "治愈"))
        else "comedy" if any(k in bp for k in ("comedy", "playful", "skit", "upbeat", "喜剧", "轻松", "搞笑", "爆梗"))
        else "epic" if any(k in bp for k in ("epic", "battle", "war", "orchestral", "史诗", "热血", "战斗"))
        else "drama"
    )
    sfx_mod.build_cinematic_bgm(ff, spec.bgm_file, mood=fallback_mood, total_sec=total + 6.0)
    try:
        meta_p.write_text(json.dumps({"sig": want_sig, "source": "cinematic_synth", "total": round(total, 1)}), encoding="utf-8")
    except OSError:
        pass
    return spec.bgm_file if spec.bgm_file.is_file() else None


def _validate_edit_plan(spec, plan):
    """只重放对应分镜的已审时间轴。旧剧情版缺少剪辑记录时，先重新出审片版。"""
    if (not plan or plan.get("version") != 1
            or plan.get("fps") != int(spec.output_fps or 24)
            or plan.get("transition") != spec.scene_transition
            or not isinstance(plan.get("edits"), list)
            or [r["idx"] for r in plan.get("clips", [])] != [int(s["idx"]) for s in spec.shots]):
        raise SystemExit("缺少已确认的剪辑记录或帧率、转场、镜号发生变化，先运行 master 审看并重新确认")


def _assemble(
    spec: FilmSpec,
    sources: list[Path],
    *,
    w_out: int,
    h_out: int,
    work: Path,
    out_name: str,
    crf: int,
    sub_outline: int,
    approved_plan: dict | None = None,
) -> tuple[Path, float]:
    """逐镜标准化 → ASR 对齐字幕 → 跨镜光色对齐 → 拼接 → 配乐/底噪/响度母带 → 自检。"""
    from filmkit.pipeline import audio_sync
    from filmkit.pipeline.verify import verify as verify_film

    if approved_plan is not None:
        _validate_edit_plan(spec, approved_plan)
    else:
        api_base, proxy_secret, api_key = load_gemini_credentials()
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    segments: list[str] = []
    durations: list[float] = []
    lip_flags: list[bool] = []
    shot_subs: list[list[tuple[float, float, str]]] = []
    shot_overlays: list[tuple[float, float, str] | None] = []
    shot_outro: tuple[int, float, float, str] | None = None
    shot_foleys: list[list[dict[str, Any]]] = []
    eff_fps = max(12, min(60, int(spec.output_fps or 24)))
    shot_emotions = [str(s.get("emotion") or "") for s in spec.shots]
    vid_fade_out, aud_fade_out, resolved_ending = vid.resolve_ending_fade(
        spec.ending_style, shot_emotions, default_video_fade=0.7, default_audio_fade=1.2,
    )
    guide_fps = float(spec.h3_cfg.get("fps") or DEFAULT_H3_CFG.get("fps") or eff_fps or 24)
    timeline = []
    for si, (s, src) in enumerate(zip(spec.shots, sources)):
        idx = int(s["idx"])
        seg = work / f"seg_{idx:02d}.mp4"
        approved = approved_plan["clips"][si] if approved_plan is not None else None
        guide_n = 0
        guide_cut = 0.0
        if approved is not None:
            guide_n = int(approved.get("tail_guide_frames") or 0)
            guide_cut = float(approved.get("tail_guide_cut") or 0.0)
            if guide_cut <= 0.0 and guide_n > 0:
                guide_cut = round(guide_n / max(1.0, guide_fps), 4)
        else:
            mf_raw = spec.raw_dir / f"shot_{idx:02d}_meta.json"
            raw_meta = read_record(mf_raw) if mf_raw.is_file() else {}
            guide_n = int(raw_meta.get("tail_guide_frames") or s.get("tail_guide_frames") or 0)
            if guide_n > 0:
                cand_cut = round(guide_n / max(1.0, guide_fps), 4)
                raw_dur = float(vid.probe_duration(src, ff, fp) or 0.0)
                if raw_dur <= 0.0 or raw_dur > cand_cut + 0.5:
                    guide_cut = cand_cut
        if guide_cut > 0.0:
            log(f"[TAIL-GUIDE DEDUP s{idx:02d}] 自动裁去片头重叠引导段 {guide_n}f ({guide_cut:.3f}s)，消除跨场画面回弹与尾字结巴")
        vid.normalize_clip(
            ff, src, seg, w_out, h_out, eff_fps,
            start=(guide_cut if guide_cut > 0.0 else None),
            crf=crf, preset="medium", threads=6,
        )
        dur = float(vid.probe_duration(seg, ff, fp) or 5.88)
        line_text = str(s.get("line") or s.get("dialogue") or "").strip()
        beats_list = list(s.get("beats") or [])
        hold = 0.0
        tinfo = {}
        protected = direction.protected_timing(s)
        # 生成窗口受最少帧数约束，实际剪辑按导演标记缩短无词反应与无脸道具微距插镜，保留前段最稳画面、不截断对白和受保护物件交接。
        if approved:
            hold = approved["hold"]
        elif s.get("reaction_cut") and not line_text and len(beats_list) == 1 and not protected:
            default_hold = "2.6" if beats_list[0].get("no_face") else "2.2"
            requested = float(s.get("reaction_duration", os.environ.get("FILMKIT_REACTION_HOLD_SEC", default_hold)))
            if 1.2 <= requested < dur - 0.1:
                hold = requested
        if hold:
            dest = work / f"hold_{idx:02d}.mp4"
            vid.run([ff, "-y", "-v", "error", "-i", str(seg), "-t", f"{hold:.3f}",
                     "-c:v", "libx264", "-crf", str(crf), "-c:a", "copy", str(dest)])
            seg = dest
            dur = float(vid.probe_duration(seg, ff, fp) or hold)
        is_single_spoken_beat = len(beats_list) <= 1 and bool(line_text)
        want_trim = (
            (spec.trim_dead_air and not protected and not bool(s.get("no_trim")) and is_single_spoken_beat)
            or s.get("trim_head") is not None
            or s.get("trim_tail") is not None
        )
        if approved:
            want_trim = bool(approved["head"] or approved["tail"])
        if want_trim:
            sp_st: float | None = None
            sp_en: float | None = None
            if line_text and not approved:
                v_ints, _ = audio_sync.detect_vocal_intervals(ff, seg)
                if v_ints:
                    st0 = round(max(0.04, float(v_ints[0][0]) - 0.06), 3)
                    en0 = round(min(dur - 0.04, float(v_ints[-1][1]) + 0.14), 3)
                    if en0 > st0 + 0.15:
                        sp_st, sp_en = st0, en0
            lead_pad, tail_pad = vid.resolve_trim_breath_pads(str(s.get("emotion") or ""))
            if si == len(spec.shots) - 1:
                # 末镜为 fade 淡出收口时（vid_fade_out=0.70s），强制留白 >=0.78s 覆盖完整淡出窗，彻底杜绝吞掉最后 1~2 个字
                if resolved_ending == "fade" or vid_fade_out >= 0.5:
                    tail_pad = max(tail_pad, max(0.78, float(vid_fade_out) + 0.08))
                else:
                    tail_pad = max(tail_pad, 0.35)
            has_ff_open = _resolve_shot_first_frame(spec, s) is not None
            _, dur, tinfo = vid.trim_shot_dead_air(
                ff, fp, seg, seg,
                is_spoken=bool(line_text),
                speech_start=sp_st, speech_end=sp_en,
                max_head_trim=(0.14 if has_ff_open else 0.25),
                speech_lead_pad=lead_pad,
                speech_tail_pad=tail_pad,
                explicit_head=approved["head"] if approved else s.get("trim_head"),
                explicit_tail=approved["tail"] if approved else s.get("trim_tail"),
                min_duration=float(s.get("min_trim_duration") or (1.5 if not line_text else 1.8)),
                crf=crf, preset="medium", threads=6,
            )
            if tinfo.get("trimmed"):
                log(
                    f"[TRIM s{idx:02d}] {tinfo['orig_dur']:.2f}s -> {tinfo['new_dur']:.2f}s "
                    f"(mode={tinfo.get('mode')} head=-{tinfo['head_cut']:.2f}s tail=-{tinfo['tail_cut']:.2f}s)"
                )

        lip_flags.append(bool(line_text))
        rel_subs: list[tuple[float, float, str]] = []
        if approved:
            if abs(dur - approved["duration"]) > 1.5 / eff_fps:
                raise RuntimeError(f"镜{idx} 超分画面与已确认时长不符，停止封装")
            rel_subs = [tuple(part) for part in approved["subtitles"]]
        elif line_text:
            try:
                asr_res = audio_sync.asr_audit_clip(ff, seg, line_text, api_key=api_key, api_base=api_base, proxy_secret=proxy_secret)
                log(f"[ASR s{idx:02d} ({s.get('speaker','')})] ratio={asr_res.get('match_ratio')} accent={asr_res.get('accent_issues')}")
            except Exception as exc:
                log(f"[WARN] [ASR s{idx:02d}] 在线听写异常已降级离线波形气口对齐: {str(exc)[:140]}")
                asr_res = None
            aligned = audio_sync.align_clauses_to_audio(ff, seg, dur, expected_line=line_text, asr_result=asr_res, offset=0.0)
            if aligned:
                rel_subs = [(a, b, t.strip().rstrip("，,。.")) for a, b, t in aligned]
            else:
                st0, en0, _ = audio_sync.detect_speech_window(ff, seg, dur)
                rel_subs = [(round(st0, 3), round(en0, 3), line_text.rstrip("，,。."))]
        else:
            log(f"[VISUAL s{idx:02d}] 无台词视觉/反应/道具镜 ({dur:.2f}s)，跳过 ASR 字幕")
        shot_subs.append(rel_subs)
        timeline.append({
            "idx": idx, "hold": hold, "duration": dur, "subtitles": rel_subs,
            "head": tinfo.get("head_cut", 0), "tail": tinfo.get("tail_cut", 0),
            "tail_guide_frames": guide_n, "tail_guide_cut": round(guide_cut, 4),
        })
        # 用户铁律：全片只保留一种对白字幕，默认不压制剧情解说贴片（overlay）与大结局/本集完结字幕（outro）
        _allow_extra_captions = os.environ.get("FILMKIT_ENABLE_OVERLAY_OUTRO", "").strip() == "1"
        shot_overlays.append(
            (0.25, max(0.45, dur - 0.2), str(s["overlay"])) if (_allow_extra_captions and s.get("overlay")) else None
        )
        if _allow_extra_captions and s.get("outro"):
            shot_outro = (si, max(0.0, dur - 2.6), dur, str(s["outro"]))
        rel_cues: list[dict[str, Any]] = []
        for fc in (s.get("foley_cues") or []):
            if not isinstance(fc, dict):
                continue
            if fc.get("at_sec") is not None:
                local_t = max(0.0, min(dur - 0.05, float(fc["at_sec"])))
            else:
                ratio = max(0.0, min(0.98, float(fc.get("at", 0.5))))
                local_t = round(dur * ratio, 3)
            rel_cues.append({
                "type": str(fc.get("type") or fc.get("name") or "").strip(),
                "file": str(fc.get("file") or "").strip(),
                "local_t": local_t,
                "gain": float(fc.get("gain", spec.foley_volume)),
            })
        shot_foleys.append(rel_cues)
        segments.append(seg.name)
        durations.append(dur)

    # 按场景物理地点或显式 color_group 分组校色（避免因逐场唯一 scene_id=s01/s02 导致同地点匹配 0 镜）
    scene_keys = [str(s.get("color_group") or s.get("location") or s.get("scene_id") or "").strip().lower() for s in spec.shots]
    distinct_scenes = {k for k in scene_keys if k}
    cm_strength = float(spec.scene_color_match_strength or 0.38)
    if (spec.scene_color_match or spec.color_anchor_shot) and len(distinct_scenes) >= 2:
        groups: dict[str, list[int]] = {}
        for si, sk in enumerate(scene_keys):
            if sk:
                groups.setdefault(sk, []).append(si)
        matched = 0
        for sk, idxs in groups.items():
            if len(idxs) < 2:
                continue
            ref_i = idxs[0]
            if spec.color_anchor_shot and (int(spec.color_anchor_shot) - 1) in idxs:
                ref_i = int(spec.color_anchor_shot) - 1
            ref_clip = work / segments[ref_i]
            for si in idxs:
                if si == ref_i or spec.shots[si].get("no_color_match") or spec.shots[si].get("break_continuity"):
                    continue
                dst = work / f"cm_{segments[si]}"
                try:
                    _, applied = vid.match_scene_color_anchor(ff, ref_clip, work / segments[si], dst, ffprobe=fp, strength=cm_strength, crf=crf, preset="medium", threads=6)
                except Exception as exc:
                    log(f"[WARN] 镜{si + 1} 场景({sk})光色对齐跳过: {exc}")
                    continue
                if applied and dst.is_file():
                    segments[si] = dst.name
                    matched += 1
        log(f"[COLOR ANCHOR] 多场景分组校色完成（{len(groups)} 个独立场景，保留昼夜反差，同场对齐 {matched} 镜，strength={cm_strength:.2f}）")
    elif len(segments) >= 2 and (spec.color_anchor_shot or spec.scene_color_match):
        ref_i = (int(spec.color_anchor_shot) - 1) if (spec.color_anchor_shot and 1 <= int(spec.color_anchor_shot) <= len(segments)) else 0
        ref_clip = work / segments[ref_i]
        matched = 0
        for si in range(len(segments)):
            if si == ref_i or spec.shots[si].get("no_color_match") or spec.shots[si].get("break_continuity"):
                continue
            dst = work / f"cm_{segments[si]}"
            try:
                _, applied = vid.match_scene_color_anchor(ff, ref_clip, work / segments[si], dst, ffprobe=fp, strength=cm_strength, crf=crf, preset="medium", threads=6)
            except Exception as exc:
                log(f"[WARN] 镜{si + 1} 光色对齐跳过: {exc}")
                continue
            if applied and dst.is_file():
                segments[si] = dst.name
                matched += 1
        log(f"[COLOR ANCHOR] 同场景温和匀色完成（以镜 {ref_i + 1} 为基准对齐 {matched} 镜，strength={cm_strength:.2f}）")

    # 拼接视频：支持跨场景边界平滑 xfade 转场（同场景内保持硬切快节奏；保留每镜完整音频时长，以 shot_starts 精确锚定起点杜绝吞尾字与口型滞后）
    cut_overlaps: list[float] = [0.0] * len(segments)
    audio_durations: list[float] = list(durations)
    sound_sources = list(segments)
    edits = []
    if approved_plan is not None or os.environ.get("FILMKIT_TRUE_LCUT", "1").lower() not in ("false", "0", "off"):
        edits = direction.cut_to_reactions(
            ff, fp, work, spec.shots, segments, durations, shot_subs, eff_fps, crf,
            approved_edits=approved_plan["edits"] if approved_plan is not None else None,
        )
    write_record(work / "reaction_edits.json", {"edits": edits})
    if edits:
        log(f"[L-CUT] 提前切到反应画面，保留原声和对白字幕 {edits}")
    if spec.scene_transition and len(distinct_scenes) >= 2 and len(segments) >= 2:
        shot_transitions: list[str] = ["cut"]
        for si in range(1, len(segments)):
            if scene_keys[si - 1] and scene_keys[si] and scene_keys[si - 1] != scene_keys[si]:
                shot_transitions.append(spec.scene_transition)
            else:
                shot_transitions.append("cut")
        if any(t != "cut" for t in shot_transitions):
            _, adjusted_durs, cut_overlaps = vid.concat_video_xfade(
                ff, work, segments, durations, "_cat.mp4",
                shot_transitions=shot_transitions,
                default_transition=spec.scene_transition,
                xfade_dur=0.22, crf=crf, preset="medium", threads=6,
            )
            log(f"[XFADE] 跨场景边界转场完成 ({spec.scene_transition}, overlaps={[round(x, 2) for x in cut_overlaps if x > 0]})")
        else:
            vid.concat_video(ff, work, segments, "_cat.mp4")
    else:
        vid.concat_video(ff, work, segments, "_cat.mp4")

    # 计算每镜在最终时间轴上的精确起始偏移（扣掉每处跨场景叠化重叠量）
    shot_starts: list[float] = []
    cur_end = 0.0
    for si, d in enumerate(durations):
        ov = float(cut_overlaps[si]) if si < len(cut_overlaps) else 0.0
        st_i = max(0.0, cur_end - ov)
        shot_starts.append(st_i)
        cur_end = st_i + float(d)
    total = float(vid.probe_duration(work / "_cat.mp4", ff, fp) or cur_end)
    if approved_plan is not None:
        starts = approved_plan["starts"]
        if (len(starts) != len(shot_starts) or abs(total - approved_plan["total"]) > 1.5 / eff_fps
                or any(abs(x - y) > 1.5 / eff_fps for x, y in zip(shot_starts, starts))):
            raise RuntimeError("超分后镜头时间轴偏离审片版，已停止封装")
        shot_starts = starts

    subs: list[tuple[float, float, str]] = []
    overlays: list[tuple[float, float, str]] = []
    outro = None
    foley_timeline: list[dict[str, Any]] = []
    for si, start_t in enumerate(shot_starts):
        for a, b, txt in shot_subs[si]:
            subs.append((round(start_t + a, 3), round(start_t + b, 3), txt))
        if shot_overlays[si] is not None:
            oa, ob, otxt = shot_overlays[si]
            overlays.append((round(start_t + oa, 3), round(start_t + ob, 3), otxt))
        for fc in shot_foleys[si]:
            foley_timeline.append({
                "type": fc["type"],
                "file": fc["file"],
                "time_sec": round(start_t + fc["local_t"], 3),
                "gain": fc["gain"],
            })
    if shot_outro is not None:
        oi, oa, ob, otxt = shot_outro
        outro = (round(shot_starts[oi] + oa, 3), round(shot_starts[oi] + ob, 3), otxt)

    (work / "subtitle_timeline.json").write_text(
        json.dumps([{"start": a, "end": b, "text": t} for a, b, t in subs], ensure_ascii=False, indent=2), encoding="utf-8",
    )
    ass_name = f"{spec.slug}_{h_out}.ass"
    ass_path = work / ass_name
    vid.write_ass(
        ass_path, subs, width=w_out, height=h_out, preset="cinema_sub", title_banner="",
        split_sentences=False, highlight_keywords=(), strip_speaker=True, karaoke=False,
        overlays=overlays, outro_badge=outro,
    )
    default_outline_px = 5 if h_out >= 1800 else 4
    ass_txt = re.sub(
        r"(^Style:\s*Default,[^,\n]*(?:,[^,\n]*){14},1,)\d+(,)",
        rf"\g<1>{default_outline_px}\2",
        ass_path.read_text(encoding="utf-8"),
        flags=re.M,
    )
    ass_path.write_text(ass_txt, encoding="utf-8")

    if approved_plan is not None:
        # 只替换画面像素，封装时原样复制剧情版音轨，不再次混音、生成拟音或在线听写。
        out_mp4 = vid.finalize(
            ff, work, "_cat.mp4", out_name, subtitle_filter=vid.build_ass_filter(ass_name),
            approved_audio=_story_mp4_path(spec).resolve(), video_fade_out=approved_plan["fade"],
            total=total, crf=crf, preset="medium", threads=6, film_finish=False,
            film_mastering=spec.film_finish or "none", output_fps=eff_fps, strip_metadata=True,
        )
        ok, errs, warns = verify_film(out_mp4, ff, fp)
        log(f"[VERIFY] ok={ok} errors={errs} warnings={warns}")
        if not ok:
            raise RuntimeError(f"成片自检未通过: {errs}")
        return Path(out_mp4), total

    # 全程采用 48kHz 无损 PCM WAV 中间链路（只在最终 vid.finalize 编码一次 AAC，避免多代 AAC 劣化齿音并彻底杜绝双重粉红底噪）
    ac_audio_segments = sound_sources
    if spec.acoustic_space_match:
        from filmkit.pipeline import audio_post

        ac_segs: list[str] = []
        ac_hits = 0
        for si, (s_i, seg_i) in enumerate(zip(spec.shots, sound_sources)):
            sp_name = audio_post.infer_scene_acoustic_space(
                str(s_i.get("location") or s_i.get("location_desc") or ""),
                str(s_i.get("sound") or ""),
                explicit_space=str(s_i.get("acoustic_space") or s_i.get("voice_space") or ""),
            )
            if sp_name and sp_name != "dry":
                ac_out = work / f"_ac_{si:02d}.wav"
                ac_res = audio_post.apply_scene_acoustic_space(ff, work / seg_i, ac_out, sp_name, ffprobe=fp)
                if ac_res.get("applied") and ac_out.is_file():
                    ac_segs.append(ac_out.name)
                    ac_hits += 1
                    continue
            ac_segs.append(seg_i)
        if ac_hits > 0:
            ac_audio_segments = ac_segs
            log(f"[ACOUSTIC SPACE] 已按场景物理空间匹配声学早期反射 ({ac_hits}/{len(segments)} 场)")

    native_audio = vid.concat_audio(
        ff, work, segments, durations, "_cat_audio.wav", fp,
        room_tone=False, jcut_sec=spec.audio_jcut_sec, lcut_sec=spec.audio_lcut_sec, lip_sync_flags=lip_flags,
        shot_audio_bridges=[str(s.get("audio_bridge") or "") for s in spec.shots],
        audio_segments=ac_audio_segments, audio_durations=audio_durations,
        shot_starts=shot_starts, cut_overlaps=cut_overlaps, normalize_shots=True,
    )

    def _resolve_work_audio(aud_ref: str | Path | None) -> Path | None:
        if not aud_ref:
            return None
        p = Path(aud_ref)
        return p if p.is_absolute() else (work / p)

    native_audio_path = _resolve_work_audio(native_audio)
    if spec.cinema_audio_polish and native_audio_path and native_audio_path.is_file():
        from filmkit.pipeline import audio_post

        ctrl_u, ctrl_t = "", ""
        if spec.session_file and spec.session_file.is_file():
            try:
                _smeta = json.loads(spec.session_file.read_text(encoding="utf-8"))
                ctrl_u = str(_smeta.get("control_url") or "").strip()
                ctrl_t = str(_smeta.get("control_token") or "").strip()
            except Exception:
                pass
        polished_aud = work / "_cat_audio_adr.wav"
        ap_res = audio_post.polish_cinema_dialogue_audio(
            ff, native_audio_path, polished_aud, control_url=ctrl_u, control_token=ctrl_t,
        )
        if ap_res.get("applied") and polished_aud.is_file():
            native_audio = polished_aud.name
            native_audio_path = polished_aud
            log(f"[AUDIO ADR] 电影人声分离与对白精修完成 ({ap_res.get('method')})")
    if spec.neural_foley and native_audio_path and native_audio_path.is_file() and os.environ.get("FILMKIT_NEURAL_FOLEY", "1") not in ("0", "false", "off"):
        from filmkit.pipeline import audio_post

        eligible_flags = [audio_post.should_run_neural_foley_for_shot(s_i) for s_i in spec.shots]
        if not any(eligible_flags):
            log(
                f"[NEURAL FOLEY] 自动跳过：本集 {len(spec.shots)} 场均为原生有声对白镜，"
                "已屏蔽 MMAudio 防止人脸口型诱发外语乱语（保留 H3 原生同步物理拟音）"
            )
            _fc, _fb = None, None
        else:
            try:
                _fc = ComfyClient(comfy_url_for(spec), timeout=90)
                _fb = audio_post.resolve_foley_backend(_fc)
            except Exception:
                _fc, _fb = None, None
        if _fc and _fb:
            nf_parts: list[Path | None] = []
            nf_dir = spec.film_dir / "_neural_foley"
            nf_dir.mkdir(parents=True, exist_ok=True)
            generated_cnt = 0
            for s_i, seg_i, dur_i, want_nf in zip(spec.shots, segments, durations, eligible_flags):
                if not want_nf:
                    nf_parts.append(None)
                    continue
                out_f = nf_dir / f"shot_{int(s_i['idx']):02d}_{_fb}.m4a"
                seg_path = _resolve_work_audio(seg_i)
                if not seg_path or not seg_path.is_file():
                    log(f"[NEURAL FOLEY] 跳过：找不到分段视频 {seg_i}（解析路径={seg_path}）")
                    nf_parts.append(None)
                    continue
                fp_txt = str(s_i.get("sound") or s_i.get("location") or "realistic cinema environmental foley, subtle footsteps and cloth rustle").strip()
                try:
                    res_f = audio_post.cached_foley_clip(
                        _fc, _fb, ff, seg_path, fp_txt, out_f,
                        duration=float(dur_i), seed=int(s_i.get("seed") or 42) + 17,
                        prefix=f"{spec.slug}_s{int(s_i['idx']):02d}_foley",
                    )
                except Exception as exc:
                    log(f"[NEURAL FOLEY] 场 {int(s_i['idx']):02d} {_fb} 失败并跳过: {exc}")
                    res_f = None
                generated_cnt += int(bool(res_f))
                nf_parts.append(res_f)
            if generated_cnt > 0 and len(nf_parts) == len(segments):
                nf_cat = audio_post.align_foley_clips(
                    ff, nf_parts, shot_starts, durations, total, work / "_neural_foley_full.wav",
                )
                mixed_nf = work / "_cat_audio_adr_foley.wav"
                audio_post.mix_foley_under_dialogue(ff, native_audio_path, nf_cat, mixed_nf, foley_volume=0.30)
                if mixed_nf.is_file() and mixed_nf.stat().st_size > 4096:
                    native_audio = mixed_nf.name
                    native_audio_path = mixed_nf
                    log(f"[NEURAL FOLEY] 已为 {generated_cnt}/{len(nf_parts)} 场无对白动作镜叠加 {_fb} 帧级神经拟音（对白场纯静音隔离）")
    if spec.auto_impact_sfx:
        auto_cues = sfx_mod.infer_beat_impact_sfx_timeline(
            spec.shots, shot_starts, durations,
            existing_cues=foley_timeline,
            ending_style=resolved_ending,
        )
        if auto_cues:
            foley_timeline.extend(auto_cues)
            foley_timeline.sort(key=lambda c: float(c.get("time_sec", 0.0)))
            log(
                f"[AUTO SFX] 自动推导 {len(auto_cues)} 条动作/反转/砸黑点状音效卡点: "
                + ", ".join(f"{c['type']}@{c['time_sec']}s" for c in auto_cues)
            )
    foley_track: Path | None = None
    if foley_timeline:
        foley_track = sfx_mod.build_foley_track(
            ff, foley_timeline, total, work / "_foley_track.m4a", spec.film_dir / "_sfx",
        )
        if foley_track:
            log(f"[FOLEY] 已精确时间轴合成 {len(foley_timeline)} 条动作音效 -> {foley_track.name}")
    rt_tone = str(spec.room_tone or "none").strip().lower()
    rt_path: Path | None = None
    if rt_tone not in ("", "none", "off", "false", "0"):
        rt_path = work / "_room_tone.m4a"
        sfx_mod.build_continuous_room_tone(ff, rt_path, tone=rt_tone, total_sec=total + 2.0)
    bgm = _ensure_bgm(spec, api_key, ff, total)
    if spec.audio_vacuum:
        vac_pts = vid.infer_bgm_vacuum_points(spec.shots, shot_starts, durations)
        bgm_flt = vid.build_emotion_bgm_filter(
            durations, shot_emotions, auto_arc=False, vacuum_points=vac_pts, auto_vacuum=True,
        )
        if vac_pts:
            log(f"[AUDIO VACUUM] 反转/高潮前 BGM 抽空留白点: {vac_pts}")
    else:
        bgm_flt = None
    eff_mastering = spec.film_finish or "none"
    if eff_mastering != "none":
        log(f"[FILM FINISH] 启用统一电影胶片母带调色与光学收口: {eff_mastering} (output_fps={spec.output_fps}fps)")
    log(f"[ENDING] 尾帧收口模式: {resolved_ending} (video_fade={vid_fade_out:.2f}s, audio_fade={aud_fade_out:.2f}s)")
    out_mp4 = vid.finalize(
        ff, work, "_cat.mp4", out_name,
        subtitle_filter=vid.build_ass_filter(ass_name), native_audio=native_audio,
        sfx_audio=(str(foley_track) if foley_track else None),
        bgm=str(bgm) if bgm else None, bgm_volume=spec.bgm_volume, native_volume=1.0, duck_bgm=True,
        bgm_emotion_filter=bgm_flt, bgm_vocal_pocket=True,
        room_tone_audio=(str(rt_path) if rt_path else None), room_tone_volume=(0.04 if rt_path else 0.0),
        fade_out=aud_fade_out, video_fade_out=vid_fade_out, total=total, crf=crf, preset="medium", threads=6,
        loudnorm=True, target_lufs=-15.0, film_finish=False, film_mastering=eff_mastering,
        output_fps=int(spec.output_fps or 24), strip_metadata=True,
    )
    ok, errs, warns = verify_film(out_mp4, ff, fp)
    log(f"[VERIFY] ok={ok} errors={errs} warnings={warns}")
    if not ok:
        raise RuntimeError(f"成片自检未通过: {errs}")
    write_record(work / "edit_plan.json", {
        "version": 1, "fps": eff_fps, "transition": spec.scene_transition, "fade": vid_fade_out,
        "clips": timeline, "edits": edits, "starts": shot_starts, "total": total,
    })
    return Path(out_mp4), total


def _cast_labels(spec: FilmSpec) -> dict[str, str]:
    """早期制片脚本使用英文名，定妆描述能唯一对应角色库时沿用库里的中文名。"""
    by_look: dict[str, set[str]] = {}
    for role in spec.characters_meta:
        if role.get("look") and role.get("name"):
            by_look.setdefault(str(role["look"]), set()).add(str(role["name"]))
    labels = {}
    for shot in spec.shots:
        for key, look in (shot.get("cast_desc") or {}).items():
            names = by_look.get(str(look))
            if names and len(names) == 1:
                labels[key] = next(iter(names))
    return labels


def _build_studio_shots_payload(spec: FilmSpec, *, prefer_1080p: bool = False) -> list[dict[str, Any]]:
    """为演播台全分镜同步构建真实分镜列表（含单镜视频路径、台词、景别、机位、情绪与时长）。"""
    from filmkit import cinematography as cine

    up_matte = spec.film_dir / "clips_1080p_matte"
    out: list[dict[str, Any]] = []
    labels = _cast_labels(spec)
    for s in spec.shots:
        idx = int(s["idx"])
        clip_1080 = up_matte / f"shot_{idx:02d}_sr1080_matte.mp4"
        clip_raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        chosen_clip = clip_1080 if (prefer_1080p and clip_1080.is_file()) else (clip_raw if clip_raw.is_file() else None)
        source = "h3_1080p_matte" if (chosen_clip == clip_1080 and clip_1080.is_file()) else "h3_768p_raw"
        meta = read_record(spec.raw_dir / f"shot_{idx:02d}_meta.json")
        if meta or chosen_clip is not None:
            checked = _review_raw(s, meta, clip_raw)
            if checked["qc_failed"]:
                source += "+pending!" if checked["review_pending"] else "+failed!"
        beats = s.get("beats") or []
        scene = {**beats[0], **s} if len(beats) == 1 else s
        names = {**(s.get("cast_names") or {}), **labels}

        def display(text: str) -> str:
            return re.sub(r"\{([\w-]+)\}", lambda m: names.get(m[1], m[0]), text)

        roles = {k: names.get(scene[k], scene[k]) for k in ("speaker", "focus", "listener") if scene.get(k)}
        speaker = roles.get("speaker", "")
        line = str(scene.get("line") or scene.get("dialogue") or "").strip()
        if speaker and line.startswith((speaker + "：", speaker + ":")):
            line = line[len(speaker) + 1:].strip()
        dialogue = f"{speaker}：{line}" if speaker and line and len(beats) == 1 else line
        action = str(scene.get("action") or scene.get("prompt") or "").strip()
        if not action and beats:
            action = " ".join(str(b.get("action") or "") for b in beats).strip()
        details = {k: scene[k] for k in ("reaction_cut", "must_show_events", "prop_state", "break_continuity",
                                      "continue_action", "prop_refs", "no_face", "reaction_duration",
                                      "max_face_scale_change", "allow_scale_change", "offscreen", "voice_over",
                                      "location", "continuity_id", "eyeline", "chain_tail", "chain_tail_frames")
                   if scene.get(k) is not None}
        for key in ("reaction", "camera"):
            if scene.get(key):
                details[key] = display(str(scene[key]))
        out.append({
            **details, **roles,
            "idx": idx,
            "speaker": speaker,
            "cast": [names.get(k, k) for k in (s.get("refs") or ([speaker] if speaker else []))],
            "dialogue": dialogue,
            "subtitle": line,
            "prompt": display(action),
            "acting": str(scene.get("tone") or scene.get("acting") or ""),
            "overlay_text": "",
            "shot_scale": cine.infer_shot_scale(s),
            "camera_angle": cine.infer_camera_angle(s),
            "camera_move": str(s.get("camera_move") or s.get("motion") or "static"),
            "audio_bridge": str(s.get("audio_bridge") or ""),
            "scene_id": direction.continuity_key(s),
            "emotion": str(s.get("emotion") or ""),
            "duration": cine.infer_duration_sec(s),
            "lip_sync": bool(str(s.get("line") or s.get("dialogue") or "").strip()),
            "source": source,
            "local_clip": str(chosen_clip) if chosen_clip else "",
        })
    return out


def _publish(spec: FilmSpec, final_local: Path, label: str) -> None:
    from filmkit.studio_sync import push_film_to_studio

    try:
        log(f"MINIO_URL: {upload_minio(final_local)}")
    except Exception as exc:
        log(f"[WARN] MinIO 上传失败: {exc}")
    try:
        prefer_1080p = "1080" in label or "1080p" in final_local.name.lower()
        shots_payload = _build_studio_shots_payload(spec, prefer_1080p=prefer_1080p)
        reg = push_film_to_studio(
            final_local, project_slug=spec.project_slug, episode_slug=spec.episode_slug,
            title=f"第{spec.episode_num}集：{spec.title}（{label}）", project_name=spec.project_name, aspect=spec.aspect,
            shots=shots_payload,
            characters=spec.characters_meta or None,
        )
        log(f"STUDIO_SYNCED: {reg.get('episode', {}).get('id')}")
    except Exception as exc:
        log(f"[WARN] 演播台同步失败: {exc}")


def _story_mp4_path(spec: FilmSpec) -> Path:
    """解析 768P 剧情版文件路径（优先当前 output_fps，兼容历史 30fps 文件名）。"""
    cur = spec.film_dir / f"{spec.slug}_h3_768p_{int(spec.output_fps or 24)}fps_story.mp4"
    if cur.is_file():
        return cur
    legacy = spec.film_dir / f"{spec.slug}_h3_768p_30fps_story.mp4"
    return legacy if legacy.is_file() else cur


def master(spec: FilmSpec, *, allow_qc_fail: bool = False, publish: bool = True) -> Path:
    failed = collect_failed(spec)
    if failed and not allow_qc_fail:
        lines = [f"镜{m['shot']}：{'；'.join((m.get('judge') or {}).get('reasons') or [])}" for m in failed]
        raise SystemExit("以下镜头未过质检，已拦截封装（可用 --allow-qc-fail 仅出本地审片版）：\n  " + "\n  ".join(lines))
    if failed:
        publish = False
        log("[PREVIEW ONLY] 含未通过或待复核素材，不上传、不推送演播台")
    sources = [spec.raw_dir / f"shot_{int(s['idx']):02d}_raw.mp4" for s in spec.shots]
    missing = [str(p) for p in sources if not p.is_file()]
    if missing:
        raise SystemExit(f"还有镜头没拍完: {missing}")
    fps_tag = int(spec.output_fps or 24)
    out_name = f"{spec.slug}_h3_768p_{fps_tag}fps_story.mp4"
    w_768, h_768 = spec.resolution_768p()
    out_mp4, total = _assemble(spec, sources, w_out=w_768, h_out=h_768, work=spec.work_dir("768p"), out_name=out_name, crf=16, sub_outline=10)
    final_local = spec.film_dir / out_name
    copy_verified(out_mp4, final_local)
    spec.artifact_dir.mkdir(parents=True, exist_ok=True)
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        copy_verified(out_mp4, spec.artifact_dir / out_name)
    build_sheets(spec, final_local)
    write_record(spec.film_dir / ".story_edit.json", read_record(spec.work_dir("768p") / "edit_plan.json"))
    write_record(spec.film_dir / ".story_draft.json", _story_snapshot(spec, final_local))
    # 素材变了，之前的剧情确认作废
    (spec.film_dir / STORY_CONFIRMED_MARK).unlink(missing_ok=True)
    if publish:
        _publish(spec, final_local, "768P剧情版")
    log(f"[MASTER DONE] {final_local} ({total:.2f}s, {fps_tag}fps, {final_local.stat().st_size / 1024 / 1024:.2f} MB)")
    return final_local


def _story_snapshot(spec, story):
    return {"story": file_digest(story), "shots": digest(spec.shots),
            "edit": file_digest(spec.film_dir / ".story_edit.json"),
            "raw": {f"shot_{int(s['idx']):02d}": file_digest(spec.raw_dir / f"shot_{int(s['idx']):02d}_raw.mp4")
                    for s in spec.shots}}


def confirm_story(spec: FilmSpec, note: str = "") -> Path:
    story = _story_mp4_path(spec)
    if not story.is_file():
        raise SystemExit("还没有 768P 剧情版，先跑 master")
    snapshot = _story_snapshot(spec, story)
    if not all(snapshot["raw"].values()) or snapshot != read_record(spec.film_dir / ".story_draft.json"):
        raise SystemExit("分镜或原片与剧情版不一致，请重新运行 master 并审看")
    mark = spec.film_dir / STORY_CONFIRMED_MARK
    failures = collect_failed(spec)
    if failures and not note.strip():
        raise SystemExit("含未通过或待复核的镜头，人工复核后请用 --note 记录接受理由")
    write_record(mark, {"confirmed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "note": note,
                        "review_exceptions": _review_exceptions(failures), **snapshot})
    log(f"[CONFIRM] 剧情已确认 -> {mark}")
    return mark


def _review_exceptions(failures):
    return [{"shot": item["shot"], "reasons": item["judge"]["reasons"]} for item in failures]


def _check_story_confirmed(spec: FilmSpec) -> None:
    mark = spec.film_dir / STORY_CONFIRMED_MARK
    if not mark.is_file():
        raise SystemExit("剧情尚未确认（R-STORY-BEFORE-UPSCALE）：用户确认 768P 剧情版后先跑 confirm 再超分")
    data = read_record(mark)
    current = _story_snapshot(spec, _story_mp4_path(spec))
    if any(data.get(k) != value for k, value in current.items()):
        raise SystemExit("原片被重拍过或剧情版本发生变化，需要重新出 768P 剧情版给用户确认")
    issues = _review_exceptions(collect_failed(spec))
    if issues and (not str(data.get("note") or "").strip() or data.get("review_exceptions") != issues):
        raise SystemExit("存在未经人工确认的质检异常，请复核剧情并记录理由")


FACE_REFINE_MIN_GAIN = 0.08


def _refine_upscaled_scene_faces(
    spec: FilmSpec,
    shot: dict[str, Any],
    clip_1080p: Path,
    meta: dict[str, Any] | None,
    ff: str,
    fp: str,
    *,
    min_sim: float = 0.72,
) -> dict[str, Any]:
    """确认剧情并 1080P 超分后，仅对 ArcFace 低于阈值的非远景镜头段做定向 FaceFusion 精修。

    安全机制：
    1) 已经像本人（>= min_sim）的镜头完全不动，保持 100% 原生表演与肌肤纹理；
    2) 仅切出目标镜头时间窗做 HyperSwap 256 + GPEN-BFR-512 + XSeg 精修并保留原始无损音轨；
    3) 精修后立刻复测 ArcFace，只有确实变像（> 原分段得分）才合回，否则自动放弃该段精修，零退化风险。
    """
    from filmkit import cinematography as cine
    from filmkit.pipeline import face_lock, vlm_qc

    if not cine.is_scene_shot(shot) or not clip_1080p.is_file():
        return {"refined": [], "skipped": True}
    targets = select_beats_for_face_refine(shot, (meta or {}).get("identity"), min_sim=min_sim)
    targets = [t for t in targets if t["key"] in spec.ref_files and spec.ref_files[t["key"]].is_file()]
    if not targets:
        return {"refined": [], "skipped": True, "reason": "all_beats_above_threshold"}
    if face_lock.resolve_facefusion_env() is None:
        return {"refined": [], "skipped": True, "reason": "facefusion_missing"}

    total = float(vid.probe_duration(clip_1080p, ff, fp) or 0.0)
    if total <= 0.5:
        return {"refined": [], "skipped": True, "reason": "invalid_duration"}

    wins = cine.scene_beat_windows(shot, total)
    target_by_beat = {t["beat"]: t for t in targets}
    refined_info: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="filmkit_up_facerefine_") as td:
        td_p = Path(td)
        seg_files: list[Path] = []
        any_changed = False
        for bi, (st, en) in enumerate(wins, start=1):
            seg_src = td_p / f"seg_{bi:02d}_src.mp4"
            vid.run([
                ff, "-y", "-v", "error", "-ss", f"{st:.3f}", "-to", f"{en:.3f}", "-i", str(clip_1080p),
                "-c:v", "libx264", "-crf", "14", "-preset", "fast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", str(seg_src),
            ])
            tgt = target_by_beat.get(bi)
            if not tgt:
                seg_files.append(seg_src)
                continue
            ref_p = spec.ref_files[tgt["key"]]
            before_r = vlm_qc.score_clip_identity(ref_p, seg_src, frames=4, ffmpeg=ff, ffprobe=fp)
            before_sim = float(before_r.get("mean") or tgt["mean"] or 0.0)
            seg_out = td_p / f"seg_{bi:02d}_ref.mp4"
            _, fl_meta = face_lock.lock_video_faces(
                seg_src, seg_out,
                targets=[{"source": ref_p, "label": tgt["key"], "mode": "one", "shot_scale": tgt["scale"]}],
                settings={"face_lock_enhancer_blend": 52, "face_lock_angle_adaptive": True},
                fail_open=True, log=log,
            )
            if fl_meta.get("applied") and seg_out.is_file() and vid.mp4_valid(seg_out, ff, fp):
                after_r = vlm_qc.score_clip_identity(ref_p, seg_out, frames=4, ffmpeg=ff, ffprobe=fp)
                after_sim = float(after_r.get("mean") or 0.0)
                if after_sim >= before_sim + FACE_REFINE_MIN_GAIN:
                    log(f"[FACE REFINE s{int(shot['idx']):02d} 镜{bi}({tgt['key']})] ArcFace {before_sim:.3f} -> {after_sim:.3f} (+{after_sim - before_sim:.3f} >= +{FACE_REFINE_MIN_GAIN:.2f}, 采用精修)")
                    seg_files.append(seg_out)
                    refined_info.append({"beat": bi, "key": tgt["key"], "before": round(before_sim, 4), "after": round(after_sim, 4)})
                    any_changed = True
                    continue
                log(f"[FACE REFINE s{int(shot['idx']):02d} 镜{bi}({tgt['key']})] 精修后 {after_sim:.3f} 相对原片 {before_sim:.3f} 提升不足 +{FACE_REFINE_MIN_GAIN:.2f}，自动回退保留原生 1080P")
            seg_files.append(seg_src)

        if not any_changed:
            return {"refined": [], "skipped": False, "reason": "no_improvement"}
        concat_list = td_p / "concat.txt"
        concat_list.write_text("\n".join(f"file '{p.as_posix()}'" for p in seg_files), encoding="utf-8")
        merged_v = td_p / "merged_v.mp4"
        vid.run([
            ff, "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-c:v", "libx264", "-crf", "15", "-preset", "medium", "-pix_fmt", "yuv420p", "-an", str(merged_v),
        ])
        out_tmp = clip_1080p.with_suffix(".refined.mp4")
        # 严格保留超分片原音轨（零重编码失真、绝对不丢声画同步）
        vid.run([
            ff, "-y", "-v", "error", "-i", str(merged_v), "-i", str(clip_1080p),
            "-map", "0:v:0", "-map", "1:a?", "-c:v", "copy", "-c:a", "copy", "-shortest", str(out_tmp),
        ])
        if vid.mp4_valid(out_tmp, ff, fp):
            os.replace(out_tmp, clip_1080p)
            return {"refined": refined_info, "skipped": False}
        out_tmp.unlink(missing_ok=True)
        return {"refined": [], "skipped": False, "reason": "mux_invalid"}


def upscale(
    spec: FilmSpec,
    comfy_url: str | None = None,
    *,
    publish: bool = True,
    worker_urls: list[str] | None = None,
    face_adaptive: bool = True,
    selective_face_refine: bool | None = None,
    upscale_engine: str | None = None,
    upscale_matte_blend: bool | None = None,
) -> Path:
    """确认剧情后一键 1080P：支持 SeedVR2 7B 超分或 MiniMax-H3 原生潜在空间 3D 超分（默认原生直出零人造噪点，按需开启防油融合）→ 定向低分镜人脸精修 → 母带。"""
    import concurrent.futures
    import queue as _queue

    from filmkit.pipeline import face_lock, shots as shots_mod

    _check_story_confirmed(spec)
    approved_plan = read_record(spec.film_dir / ".story_edit.json")
    _validate_edit_plan(spec, approved_plan)
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    req_engine = str(upscale_engine or spec.upscale_engine or "seedvr2").strip().lower()
    up_raw = spec.film_dir / "clips_1080p_sr_raw"
    up_matte = spec.film_dir / "clips_1080p_matte"
    up_raw.mkdir(parents=True, exist_ok=True)
    up_matte.mkdir(parents=True, exist_ok=True)
    skip_h3_latent_matte = (
        req_engine == "h3_latent"
        and os.environ.get("FILMKIT_H3_LATENT_MATTE", "0").strip().lower() not in ("1", "true", "on")
    )
    do_matte = (
        (spec.upscale_matte_blend if upscale_matte_blend is None else bool(upscale_matte_blend))
        and not skip_h3_latent_matte
    )
    up_cfg = {
        "title": f"{spec.slug}_1080p", "fps": 24, "upscale": True, "upscale_model": "7b_fp16", "upscale_res": 1080,
        "upscale_engine": req_engine,
        "upscale_segment_frames": 160, "color_correction": "wavelet", "keep_native_audio": True,
        "upscale_matte_blend": do_matte, "upscale_crf": 14, "timeout_upscale": 1200, "encode_threads": 4,
    }

    pending_sr: list[tuple[int, Path, Path, Path]] = []
    cache = RenderCache(up_cfg, None, spec.film_dir,
                        lambda p: p.is_file() and vid.mp4_valid(p, ff, fp) and min(vid.probe_resolution(p, ff, fp)) >= 1080,
                        False)
    matte_only: list[tuple[int, Path, Path, Path]] = []
    for s in spec.shots:
        idx = int(s["idx"])
        src = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        sr = up_raw / f"shot_{idx:02d}_sr1080_raw.mp4"
        mt = up_matte / f"shot_{idx:02d}_sr1080_matte.mp4"
        latent = RenderCache.verified_latent(src) if req_engine == "h3_latent" else None
        src_key = (file_digest(src), up_cfg)
        if req_engine == "h3_latent":
            src_key += ("verified-latent", file_digest(latent) if latent else None)
        cached = cache.check(sr, digest(src_key))
        if cached:
            log(f"[UP s{idx:02d}] CACHED {sr.name}")
            matte_only.append((idx, src, sr, mt))
        else:
            pending_sr.append((idx, src, sr, mt))

    def _run_matte(src: Path, sr: Path, mt: Path, *, threads: int = 6) -> None:
        if not do_matte:
            tag = "h3_latent_direct" if skip_h3_latent_matte else "direct_upscale"
            if not cache.check(mt, digest((cache.keys[sr], cache.valid[sr], tag))):
                copy_verified(sr, mt)
                cache.commit(mt)
            return
        if not cache.check(mt, digest((cache.keys[sr], cache.valid[sr], face_adaptive))):
            vid.blend_upscale_matte(
                ff, src, sr, mt, ffprobe=fp, detail_strength=0.88, highlight_threshold=155, highlight_floor=0.25,
                chroma_strength=0.72, grain=0.8, face_adaptive=face_adaptive, crf=15, preset="medium", threads=threads,
            )
            cache.commit(mt)
            if mt not in cache.valid:
                raise RuntimeError(f"超分融合片校验失败：{mt.name}")

    if pending_sr:
        urls = [u.rstrip("/") for u in (worker_urls or comfy_worker_urls_for(spec, comfy_url)) if u]
        shot_by_idx = {int(s["idx"]): s for s in spec.shots}
        # 检测是否采用 MiniMax-H3 原生潜在空间 3D 超分 + 低噪精修（零 SeedVR2 油光，原音轨零损透传）
        use_h3_latent = req_engine == "h3_latent"
        if use_h3_latent:
            c0 = ComfyClient(urls[0], timeout=300)
            c0.system_stats()
            lat_up = graphs.resolve_h3_latent_upscaler(c0)
            ref2va_up = graphs.resolve_ref2va_model(c0, wanted="ref2va_bf16") or graphs.resolve_ref2va_model(c0)
            if lat_up and ref2va_up:
                m_h3, _ = graphs.resolve_all(c0, {"engine": "h3", "use_ref2va": True, "diffusion": ref2va_up, "encoder": "int8"}, with_upscale=False)
                m_h3["h3_latent_upscaler"] = lat_up
                turbo_up = graphs.resolve_lora_model(c0, wanted="turbo_fusion")
                if not c0.busy():
                    c0.free()
                    time.sleep(2.0)
                w_tgt, h_tgt = spec.resolution_1080p()
                log(f"[UP H3-LATENT] 已启用 MiniMax-H3 原生潜在空间 3D 超分 ({lat_up}, target={w_tgt}x{h_tgt}, turbo={turbo_up})")
                up_refs_cache: dict[str, str] = {}
                for idx, src, sr, mt in pending_sr:
                    t0 = time.time()
                    s = shot_by_idx[idx]
                    v_remote = _upload(spec, c0, src, f"{spec.slug}_s{idx:02d}_768src.mp4")
                    r_names: list[str] = []
                    valid_up_refs: list[str] = []
                    for rk in (s.get("refs") or []):
                        rp = spec.ref_files.get(rk)
                        if rp and rp.is_file():
                            if rk not in up_refs_cache:
                                up_refs_cache[rk] = _upload(spec, c0, rp, f"{spec.slug}_up_{rk}{rp.suffix}")
                            r_names.append(up_refs_cache[rk])
                            valid_up_refs.append(rk)
                    face_idx_up: dict[str, int] = {}
                    for rk in valid_up_refs:
                        if len(r_names) >= 8:
                            break
                        rp = spec.ref_files.get(rk)
                        if not rp:
                            continue
                        fr = face_lock.make_face_closeup_ref(rp, spec.film_dir / "assets" / f"{rk}_faceref.jpg", ffmpeg=ff, ffprobe=fp)
                        if fr and fr.is_file():
                            fk = f"face:{rk}"
                            if fk not in up_refs_cache:
                                up_refs_cache[fk] = _upload(spec, c0, fr, f"{spec.slug}_up_{rk}_faceref{fr.suffix}")
                            r_names.append(up_refs_cache[fk])
                            face_idx_up[rk] = len(r_names)
                    s_up = {**s, "_face_ref_index": face_idx_up} if face_idx_up else s
                    up_prompt = spec.h3_prompt(s_up, has_voice_anchor=False)
                    up_base_cfg, up_prompt = _apply_auto_character_loras(spec, c0, valid_up_refs, {}, up_prompt)
                    up_loras = _merge_lora_stack(
                        list(up_base_cfg.get("loras") or []),
                        (turbo_up, 1.0) if turbo_up else None,
                    )
                    l_cfg: dict[str, Any] = {
                        "fps": 24, "sampler": "euler", "ref_image_size": "max", "upscale_crf": 14,
                        "shift_video": 12.0, "shift_audio": 3.0,
                        "h3_safe_sage_attention": c0.has_node("LiaowuMiniMaxH3SafeSageAttentionPatch"),
                    }
                    if up_loras:
                        l_cfg["loras"] = up_loras
                    lat_src = RenderCache.verified_latent(src)
                    lat_remote: str | None = None
                    if lat_src and c0.has_node("LoadLatent"):
                        lat_remote = _upload(spec, c0, lat_src, f"{spec.slug}_s{idx:02d}_src.latent")
                        log(f"[UP H3-LATENT s{idx:02d}] 命中零二次编码原始 Latent -> {lat_src.name}")
                    g_up = graphs.h3_latent_upscale_graph(
                        l_cfg, m_h3, up_prompt, int(s.get("seed", 42)),
                        v_remote, f"{spec.slug}_s{idx:02d}_h3lat1080",
                        length=int(s.get("length", 243)), target_w=w_tgt, target_h=h_tgt, ref_image_names=r_names,
                        source_latent_name=lat_remote,
                    )
                    pid = _submit_with_retry(spec, c0, g_up, f"[UP-H3 s{idx:02d}]")
                    entry = _wait_with_heal(spec, c0, pid, f"[UP-H3 s{idx:02d}]", timeout=1800)
                    outs = c0.outputs(entry, kinds=("videos", "gifs", "images"))
                    assert outs, "H3 原生潜在空间超分未产出视频"
                    c0.download(outs[-1], sr)
                    w_sr, h_sr = vid.probe_resolution(sr, ff, fp)
                    if min(w_sr, h_sr) < 1080:
                        raise RuntimeError(f"镜{idx} H3 潜在空间超分后只有 {w_sr}x{h_sr}")
                    cache.commit(sr)
                    log(f"[UP H3-LATENT s{idx:02d}] DONE {w_sr}x{h_sr} in {time.time() - t0:.0f}s")
                    _run_matte(src, sr, mt, threads=6)
                pending_sr = []
            else:
                log(f"[UP H3-LATENT] 未检测到潜在空间超分权重（{lat_up}），自动回退 SeedVR2 7B")

    if pending_sr:
        urls = [u.rstrip("/") for u in (worker_urls or comfy_worker_urls_for(spec, comfy_url)) if u]
        worker_pool: _queue.Queue[tuple[int, ComfyClient, dict[str, Any]]] = _queue.Queue()
        for wi, u in enumerate(urls):
            try:
                c = ComfyClient(u, timeout=300)
                c.system_stats()
                models_up, _ = graphs.resolve_all(
                    c, {"engine": "external", "upscale": True, "upscale_model": "7b_fp16", "color_correction": "wavelet"}, with_upscale=True,
                )
                assert models_up and models_up.get("upscale"), f"SeedVR2 权重缺失: {models_up}"
                if not c.busy():
                    c.free()
                    time.sleep(1.5)
                worker_pool.put((wi + 1, c, models_up))
            except Exception as exc:
                log(f"[UP WORKER {wi + 1}] {u} 不可用，跳过: {exc}")
        active_workers = worker_pool.qsize()
        if active_workers == 0:
            raise RuntimeError(f"没有可用的 SeedVR2 ComfyUI Worker: {urls}")
        if active_workers > 1:
            log(f"[UP PARALLEL] 已启用 {active_workers} 路并行 SeedVR2 7B 超分（预计提速 ~{min(active_workers, 2) * 0.9:.1f}x）")

        def _do_one(item: tuple[int, Path, Path, Path]) -> None:
            idx, src, sr, mt = item
            wid, w_client, w_models = worker_pool.get()
            try:
                t0 = time.time()
                tag = f"W{wid} " if active_workers > 1 else ""
                log(f"[UP {tag}s{idx:02d}] SeedVR2 7B 超分 -> 1080P")
                try:
                    shots_mod.upscale_shot(w_client, up_cfg, w_models, idx, src, sr, ffmpeg=ff)
                except Exception as exc:
                    log(f"[UP {tag}s{idx:02d}] 改 121 帧分段重试: {exc}")
                    time.sleep(3.0)
                    shots_mod.upscale_shot(w_client, dict(up_cfg, upscale_segment_frames=121), w_models, idx, src, sr, ffmpeg=ff)
                w_sr, h_sr = vid.probe_resolution(sr, ff, fp)
                if min(w_sr, h_sr) < 1080:
                    raise RuntimeError(f"镜{idx} 超分后只有 {w_sr}x{h_sr}")
                cache.commit(sr)
                if sr not in cache.valid:
                    raise RuntimeError(f"超分片校验失败：{sr.name}")
                log(f"[UP {tag}s{idx:02d}] DONE {w_sr}x{h_sr} in {time.time() - t0:.0f}s")
            finally:
                worker_pool.put((wid, w_client, w_models))
            _run_matte(src, sr, mt, threads=(4 if active_workers > 1 else 6))

        if active_workers == 1:
            for item in pending_sr:
                _do_one(item)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=active_workers) as ex:
                futs = [ex.submit(_do_one, item) for item in pending_sr]
                for fut in futs:
                    fut.result()

    for _, src, sr, mt in matte_only:
        _run_matte(src, sr, mt)

    do_face_refine = spec.selective_face_refine if selective_face_refine is None else bool(selective_face_refine)
    if do_face_refine:
        for s in spec.shots:
            idx = int(s["idx"])
            mt = up_matte / f"shot_{idx:02d}_sr1080_matte.mp4"
            mf = spec.raw_dir / f"shot_{idx:02d}_meta.json"
            meta = read_record(mf) if mf.is_file() else {}
            _refine_upscaled_scene_faces(spec, s, mt, meta, ff, fp, min_sim=spec.face_refine_min_sim)

    sources = [up_matte / f"shot_{int(s['idx']):02d}_sr1080_matte.mp4" for s in spec.shots]
    fps_tag = int(spec.output_fps or 24)
    out_name = f"{spec.slug}_h3_1080p_{fps_tag}fps_final.mp4"
    work = spec.work_dir("1080p")
    w_1080, h_1080 = spec.resolution_1080p()
    _check_story_confirmed(spec)
    out_mp4, total = _assemble(spec, sources, w_out=w_1080, h_out=h_1080, work=work, out_name=out_name,
                              crf=15, sub_outline=12, approved_plan=approved_plan)
    final_local = spec.film_dir / out_name
    copy_verified(out_mp4, final_local)
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        copy_verified(out_mp4, spec.artifact_dir / out_name)
    _deoil_compare_sheet(spec, up_raw, up_matte, work)
    _final_sheet(spec, final_local, total, f"{spec.slug}_1080p_final_check.jpg", work / "_sheets")
    if publish:
        _publish(spec, final_local, "1080P终极母带")
    fw, fh = vid.probe_resolution(final_local, ff, fp)
    log(f"[1080P MASTER DONE] {final_local} ({fw}x{fh}, {total:.2f}s, {final_local.stat().st_size / 1024 / 1024:.2f} MB)")
    return final_local


# ---------------------------------------------------------------- 验片图
def _grid(ff: str, imgs: list[Path], cols: int, out: Path, tmp: Path) -> Path:
    rows = []
    for r in range(0, len(imgs), cols):
        chunk = imgs[r:r + cols]
        while len(chunk) < cols:
            chunk = chunk + [chunk[-1]]
        row = tmp / f"_row_{out.stem}_{r}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in chunk for x in ("-i", str(p))], "-filter_complex", f"hstack=inputs={cols}", "-q:v", "2", str(row)])
        rows.append(row)
    if len(rows) == 1:
        shutil.copy2(rows[0], out)
    else:
        vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "2", str(out)])
    return out


def _final_sheet(spec: FilmSpec, final_mp4: Path, total: float, name: str, tmp: Path) -> Path:
    ff = vid.find_ffmpeg(None)
    tmp.mkdir(parents=True, exist_ok=True)
    n = len(spec.shots)
    frames = []
    for k in range(n):
        im = tmp / f"fin_{name}_{k}.jpg"
        vid.run([ff, "-y", "-v", "error", "-ss", f"{total * (k + 0.55) / n:.2f}", "-i", str(final_mp4), "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "2", str(im)])
        frames.append(im)
    out = spec.artifact_dir / name
    _grid(ff, frames, 3, out, tmp)
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        shutil.copy2(out, spec.film_dir / name)
    return out


def build_sheets(spec: FilmSpec, final_mp4: Path) -> None:
    """三张验片图：角色定妆照 vs 每镜 3 帧、成片九宫格、指定角色的 5 时刻动态表情连拍。"""
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = spec.work_dir("768p") / "_sheets"
    tmp.mkdir(parents=True, exist_ok=True)
    cell = "scale=260:340:force_original_aspect_ratio=increase,crop=260:340"
    rows = []
    for s in spec.shots:
        idx = int(s["idx"])
        raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        d = float(vid.probe_duration(raw, ff, fp) or 5.8)
        ref_im = tmp / f"ref_{idx}.jpg"
        arc_k = str(s.get("arcface_ref") or "").strip()
        ref_src = spec.ref_files.get(arc_k) if arc_k else None
        if ref_src and ref_src.is_file():
            vid.run([ff, "-y", "-v", "error", "-i", str(ref_src), "-vf", cell, "-q:v", "2", str(ref_im)])
        else:
            # 无脸道具大特写或纯空镜：用镜头首帧作为对照列，绝不因缺 arcface_ref 崩溃
            vid.run([ff, "-y", "-v", "error", "-ss", "0.10", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(ref_im)])
        imgs = [ref_im]
        from filmkit import cinematography as _cine_sh
        if _cine_sh.is_scene_shot(s):
            wins = _cine_sh.scene_beat_windows(s, d)
            sample_ts = [round(max(0.08, min(d - 0.08, (a + b) / 2.0)), 2) for a, b in wins]
            # 统一 3 列展示（4~6 镜长场戏等距抽 3 个代表镜头中点，保证整张表每行同宽对齐）
            if len(sample_ts) > 3:
                picks = [sample_ts[0], sample_ts[len(sample_ts) // 2], sample_ts[-1]]
            elif len(sample_ts) < 3:
                picks = [round(d * fr, 2) for fr in (0.20, 0.52, 0.85)]
            else:
                picks = sample_ts
        else:
            picks = [round(d * fr, 2) for fr in (0.25, 0.55, 0.85)]
        for k, ts in enumerate(picks):
            im = tmp / f"s{idx}_{k}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(im)])
            imgs.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in imgs for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=4", "-q:v", "2", str(row)])
        rows.append(row)
    cast_sheet = spec.artifact_dir / f"{spec.slug}_cast_vs_shots.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for p in rows for x in ("-i", str(p))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "3", str(cast_sheet)])
    total = float(vid.probe_duration(final_mp4, ff, fp) or 50.0)
    fin = _final_sheet(spec, final_mp4, total, f"{spec.slug}_final_check.jpg", tmp)
    sheets = [cast_sheet, fin]
    spk = spec.motion_strip_speaker or next((str(s.get("speaker") or "") for s in spec.shots if str(s.get("speaker") or "")), "")
    m_shots = [s for s in spec.shots if str(s.get("speaker") or "") == spk] if spk else []
    if m_shots:
        m_rows = []
        for s in m_shots:
            idx = int(s["idx"])
            raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
            d = max(0.4, float(vid.probe_duration(raw, ff, fp) or 5.8))
            ims = []
            for k, fr in enumerate((0.10, 0.28, 0.50, 0.72, 0.90)):
                ts = max(0.05, min(d - 0.08, d * fr))
                im = tmp / f"lm_{idx}_{k}.jpg"
                vid.run([ff, "-y", "-v", "error", "-ss", f"{ts:.2f}", "-i", str(raw), "-frames:v", "1", "-vf", cell, "-q:v", "2", str(im)])
                ims.append(im)
            mr = tmp / f"lm_row_{idx}.jpg"
            vid.run([ff, "-y", "-v", "error", *[x for p in ims for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=5", "-q:v", "2", str(mr)])
            m_rows.append(mr)
        motion = spec.artifact_dir / f"{spec.slug}_{spk}_motion_strip.jpg"
        if len(m_rows) == 1:
            shutil.copy2(m_rows[0], motion)
        else:
            vid.run([ff, "-y", "-v", "error", *[x for r in m_rows for x in ("-i", str(r))], "-filter_complex", f"vstack=inputs={len(m_rows)}", "-q:v", "2", str(motion)])
        sheets.append(motion)
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        for sh in sheets:
            shutil.copy2(sh, spec.film_dir / sh.name)
    log("[SHEETS] " + " | ".join(str(x) for x in sheets))


def _deoil_compare_sheet(spec: FilmSpec, up_raw: Path, up_matte: Path, work: Path) -> Path:
    """每镜一行：768P 原片 | SeedVR2 裸超分 | 防油融合，同位置 1:1 裁脸对比。"""
    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    tmp = work / "_cmp"
    tmp.mkdir(parents=True, exist_ok=True)
    rows = []
    for s in spec.shots:
        idx = int(s["idx"])
        src = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        sr = up_raw / f"shot_{idx:02d}_sr1080_raw.mp4"
        mt = up_matte / f"shot_{idx:02d}_sr1080_matte.mp4"
        w1, h1 = vid.probe_resolution(mt, ff, fp)
        d_mt = max(0.4, float(vid.probe_duration(mt, ff, fp) or 4.0))
        seek_s = max(0.08, min(d_mt * 0.5, d_mt - 0.12))
        cw = min(720, w1, h1)
        cx, cy = max(0, (w1 - cw) // 2), max(0, int(h1 * 0.08))
        if cy + cw > h1:
            cy = max(0, (h1 - cw) // 2)
        crop = f"crop={cw}:{cw}:{cx}:{cy},scale=340:340"
        ims = []
        for tag, p, vf in (("768", src, f"scale={w1}:{h1}:flags=lanczos,{crop}"), ("sr", sr, crop), ("mt", mt, crop)):
            im = tmp / f"s{idx}_{tag}.jpg"
            vid.run([ff, "-y", "-v", "error", "-ss", f"{seek_s:.2f}", "-i", str(p), "-frames:v", "1", "-vf", vf, "-q:v", "2", str(im)])
            ims.append(im)
        row = tmp / f"row_{idx}.jpg"
        vid.run([ff, "-y", "-v", "error", *[x for p in ims for x in ("-i", str(p))], "-filter_complex", "hstack=inputs=3", "-q:v", "2", str(row)])
        rows.append(row)
    out = spec.artifact_dir / f"{spec.slug}_1080p_deoil_compare.jpg"
    vid.run([ff, "-y", "-v", "error", *[x for r in rows for x in ("-i", str(r))], "-filter_complex", f"vstack=inputs={len(rows)}", "-q:v", "2", str(out)])
    if spec.artifact_dir.resolve() != spec.film_dir.resolve():
        shutil.copy2(out, spec.film_dir / out.name)
    log(f"[1080P CMP SHEET] {out}")
    return out


# ---------------------------------------------------------------- 预检与重新评分
def preflight(spec: FilmSpec) -> None:
    from filmkit import cinematography as cine
    from filmkit.pipeline import face_lock

    log(f"=== [{spec.slug} PREFLIGHT 0-GPU] ===")
    api_base, proxy_secret, api_key = load_gemini_credentials()
    assert api_key, "缺少 GEMINI_API_KEY"

    # 0) 若声明了核心道具/武器圣经 PROP_BIBLE 且道具参考图尚未生成，先生成干净无杂物的道具标准照
    for pk, pinfo in (spec.prop_bible or {}).items():
        pp = Path(pinfo["path"])
        if not pp.is_file() or pp.stat().st_size <= 10_000:
            log(f"  [PROP BIBLE] 生成武器/道具标准参考照 -> {pp.name}")
            cine.generate_prop_reference_sheet(
                pp,
                prop_name=str(pinfo.get("name") or pk),
                prop_desc=str(pinfo.get("description") or pinfo.get("desc") or pk),
                category=str(pinfo.get("category") or "weapon"),
                aspect=str(pinfo.get("aspect") or "square"),
            )

    # 0.5) 若声明了场景母图圣经 SCENE_BIBLE，先生成纯无人建筑/光影基准空景板（锁死跨镜空间与色温连贯性）
    scene_plate_map: dict[str, list[Path]] = {}
    for sk, sinfo in (spec.scene_bible or {}).items():
        s_key = str(sk).strip().lower()
        plates: list[Path] = []
        views = sinfo.get("views")
        if isinstance(views, dict) and views:
            for vk, vp_raw in views.items():
                vp = Path(vp_raw)
                if not vp.is_file() or vp.stat().st_size <= 10_000:
                    log(f"  [SCENE BIBLE] 生成场景基准空景母图 ({s_key}/{vk}) -> {vp.name}")
                    cine.generate_scene_master_plate(
                        vp,
                        scene_name=str(sinfo.get("name") or s_key),
                        scene_desc=str(sinfo.get("description") or sinfo.get("desc") or s_key),
                        lighting=str(sinfo.get("lighting") or ""),
                        weather=str(sinfo.get("weather") or ""),
                        view=str(vk),
                        aspect=str(sinfo.get("aspect") or spec.aspect),
                    )
                if vp.is_file():
                    plates.append(vp)
        elif sinfo.get("path"):
            vp = Path(sinfo["path"])
            if not vp.is_file() or vp.stat().st_size <= 10_000:
                log(f"  [SCENE BIBLE] 生成场景基准空景母图 ({s_key}) -> {vp.name}")
                cine.generate_scene_master_plate(
                    vp,
                    scene_name=str(sinfo.get("name") or s_key),
                    scene_desc=str(sinfo.get("description") or sinfo.get("desc") or s_key),
                    lighting=str(sinfo.get("lighting") or ""),
                    weather=str(sinfo.get("weather") or ""),
                    view=str(sinfo.get("view") or "wide"),
                    aspect=str(sinfo.get("aspect") or spec.aspect),
                )
            if vp.is_file():
                plates.append(vp)
        if plates:
            scene_plate_map[s_key] = plates

    # 1) 若声明了跨集换装计划 WARDROBE_PLAN 且目标新造型图尚未生成，先用纯面部参考照解耦生成新装定妆照（支持自动肤色对齐）
    for ref_key, plan in (spec.wardrobe_plan or {}).items():
        dst = spec.ref_files.get(ref_key)
        if dst and (not dst.is_file() or dst.stat().st_size <= 10_000):
            face_src = Path(plan["face_crop"]) if plan.get("face_crop") else None
            harm_anc = plan.get("harmonize_anchor")
            if harm_anc and str(harm_anc) in spec.ref_files:
                harm_anc = spec.ref_files[str(harm_anc)]
            if face_src and face_src.is_file():
                log(f"  [WARDROBE] 基于纯面部照 {face_src.name} 生成跨集新造型 ({spec.aspect}) -> {dst.name}")
                cine.generate_wardrobe_identity_ref(
                    face_src, dst,
                    character_desc=str(plan.get("character_desc") or ref_key),
                    outfit_desc=str(plan["outfit_desc"]),
                    scene_lighting=str(plan.get("scene_lighting") or "clean neutral 5200K diffused natural daylight"),
                    aspect=spec.aspect,
                    harmonize_anchor=harm_anc,
                    harmonize_strength=float(plan.get("harmonize_strength", 0.50)),
                )
            else:
                # 全新原创角色（尚无原照）：直接按剧本造型生成 5200K 电影写实定妆照（可联动 PROP_BIBLE 锁盔甲/装备）
                from filmkit.serve import engines as srv_engines
                log(f"  [CAST GEN] 生成全新角色写实定妆照 ({spec.aspect}) -> {dst.name}")
                cast_prop_refs: list[Path] = []
                for pk in (plan.get("prop_refs") or []):
                    pinfo = (spec.prop_bible or {}).get(pk)
                    if pinfo and Path(pinfo["path"]).is_file():
                        cast_prop_refs.append(Path(pinfo["path"]))
                look_clause = cine.portrait_casting_look_clause(
                    str(plan.get("portrait_look") or getattr(spec, "portrait_look", "auto") or "auto"),
                    style_base=str(plan.get("character_desc") or ""),
                )
                c_prompt = (
                    f"Photorealistic high-budget Chinese cinema character portrait of {plan.get('character_desc') or ref_key}, "
                    f"wearing {plan['outfit_desc']}. Lighting: {plan.get('scene_lighting') or 'clean soft diffused 5400K natural frontal daylight'}. "
                    f"{look_clause}, 50mm cinema portrait prime lens, zero text or watermark."
                )
                dst.parent.mkdir(parents=True, exist_ok=True)
                srv_engines._generate_via_gemini_image(c_prompt, cast_prop_refs, {}, dst, aspect=spec.aspect)
                if harm_anc and Path(harm_anc).is_file() and Path(harm_anc).resolve() != dst.resolve():
                    vid.harmonize_portrait_to_anchor(vid.find_ffmpeg(None), harm_anc, dst, dst, strength=float(plan.get("harmonize_strength", 0.50)))

    # 2) 若单镜声明了 first_frame + first_frame_prompt（或启用了 AUTO_FIRST_FRAME），自动预生多机位/全景/OTS/武器动作精准画幅首帧锚定图
    keyframes_dir = spec.film_dir / "keyframes"
    ff_imgs: list[Path] = []
    last_ff_by_scene: dict[str, Path] = {}
    last_cast_by_scene: dict[str, set[str]] = {}
    for s in spec.shots:
        idx = int(s["idx"])
        sc = cine.infer_shot_scale(s)
        sk = str(s.get("scene_id") or "").strip().lower()
        cur_cast = {str(k).strip() for k in (s.get("keyframe_refs") or s.get("refs") or []) if str(k).strip()}
        beats_list = list(s.get("beats") or [])
        b0 = beats_list[0] if len(beats_list) == 1 else {}
        ff_shot = (
            {
                **s,
                "shot_scale": b0.get("scale") or b0.get("shot_scale") or s.get("shot_scale") or sc,
                "camera_angle": b0.get("camera_angle") or s.get("camera_angle") or "",
                "eyeline": b0.get("eyeline") or s.get("eyeline") or "",
                "action": b0.get("action") or s.get("action") or "",
                "camera": b0.get("camera") or s.get("camera") or "",
            }
            if b0 else s
        )
        want_ff = (bool(s.get("first_frame")) and s.get("first_frame") is not False) or (
            (spec.auto_first_frame or bool(s.get("auto_first_frame")))
            and len(beats_list) <= 1
        )
        ff_p = Path(s["first_frame"]) if (s.get("first_frame") and s.get("first_frame") is not False) else (
            (keyframes_dir / f"shot_{idx:02d}_ff.jpg") if want_ff else None
        )
        if ff_p and not s.get("first_frame"):
            keyframes_dir.mkdir(parents=True, exist_ok=True)
        scene_plates = scene_plate_map.get(sk) or []
        prev_cast = last_cast_by_scene.get(sk, set())
        # 防跨角色串脸：不同单人角色切镜时只吃场景母图（SCENE_BIBLE），绝不把角色 A 的近景脸图喂给角色 B
        same_subject_ok = (not cur_cast) or (not prev_cast) or bool(cur_cast & prev_cast)
        prev_scene_ff = (
            last_ff_by_scene.get(sk)
            if (
                sk
                and spec.chain_scene_keyframes
                and s.get("chain_prev") is not False
                and not bool(s.get("break_continuity"))
                and same_subject_ok
            )
            else None
        )
        if ff_p and (not ff_p.is_file() or ff_p.stat().st_size <= 10_000):
            scene_hint = str(s.get("first_frame_prompt") or s.get("location") or ff_shot.get("action") or "").strip()
            ref_ps: list[Path] = []
            for k in (s.get("keyframe_refs") or s.get("refs") or []):
                if k in spec.ref_files and spec.ref_files[k].is_file():
                    ref_ps.append(spec.ref_files[k])
            for pk in (s.get("prop_refs") or []):
                pinfo = (spec.prop_bible or {}).get(pk)
                if pinfo and Path(pinfo["path"]).is_file():
                    ref_ps.append(Path(pinfo["path"]))
            if scene_hint:
                log(
                    f"  [KEYFRAME s{idx:02d}] 生成电影机位首帧 ({sc}, {spec.aspect}, refs={len(ref_ps)}, "
                    f"scene_plates={len(scene_plates)}, chain_prev={bool(prev_scene_ff)}) -> {ff_p.name}"
                )
                if ref_ps or scene_plates or prev_scene_ff:
                    cine.generate_scene_first_frame(
                        ref_ps, ff_p, shot=ff_shot, scene_desc=scene_hint, aspect=spec.aspect,
                        scene_plate_paths=scene_plates, prev_frame_path=prev_scene_ff,
                    )
                else:
                    from filmkit.serve import engines as srv_engines
                    cine_dir = cine.compile_shot_cinematography(ff_shot)
                    srv_engines._generate_via_gemini_image(
                        f"Single crisp high-budget Chinese cinema movie still frame. {cine_dir}. {scene_hint}. {ff_shot.get('action', '')}. Strictly zero text or watermark.",
                        [], {}, ff_p, aspect=spec.aspect,
                    )
        if ff_p and ff_p.is_file() and ff_p.stat().st_size > 10_000:
            ff_imgs.append(ff_p)
            if sk and not cine.is_no_face_shot(s):
                last_ff_by_scene[sk] = ff_p
                last_cast_by_scene[sk] = cur_cast

    # 若生成了 >= 2 张电影首帧图，自动拼出 0-GPU 视觉分镜九宫格预览图供开卡前审片！
    if len(ff_imgs) >= 2:
        ff_bin = vid.find_ffmpeg(None)
        prev_tmp = spec.film_dir / "_storyboard_tmp"
        prev_tmp.mkdir(parents=True, exist_ok=True)
        scaled = []
        w_cell = 360 if spec.aspect != "landscape" else 480
        h_cell = 640 if spec.aspect == "vertical" else (270 if spec.aspect == "landscape" else 360)
        for fi, img in enumerate(ff_imgs):
            out_i = prev_tmp / f"cell_{fi:02d}.jpg"
            vid.run([ff_bin, "-y", "-v", "error", "-i", str(img), "-vf", f"scale={w_cell}:{h_cell}:force_original_aspect_ratio=increase,crop={w_cell}:{h_cell}", "-q:v", "2", str(out_i)])
            scaled.append(out_i)
        preview_out = spec.artifact_dir / f"{spec.slug}_storyboard_preview.jpg"
        preview_out.parent.mkdir(parents=True, exist_ok=True)
        _grid(ff_bin, scaled, 3, preview_out, prev_tmp)
        if spec.artifact_dir.resolve() != spec.film_dir.resolve():
            shutil.copy2(preview_out, spec.film_dir / preview_out.name)
        log(f"  [0-GPU STORYBOARD PREVIEW] 已生成视觉分镜预演九宫格 -> {preview_out}")

    for k, p in spec.ref_files.items():
        assert p.is_file() and p.stat().st_size > 10_000, f"缺少参考照 {k}: {p}"
    if spec.auto_angle_refs and api_key:
        for k, p in spec.ref_files.items():
            ang_p = spec.film_dir / "assets" / f"{k}_angle34.jpg"
            if ang_p.is_file() and ang_p.stat().st_size > 10_000:
                continue
            ch_desc = ""
            for s in spec.shots:
                if k in (s.get("cast_desc") or {}):
                    ch_desc = str(s["cast_desc"][k])
                    break
            res_ang = cine.generate_character_angle_ref(p, ang_p, character_desc=ch_desc)
            if res_ang and res_ang.is_file():
                log(f"  [ANGLE34] {k} 3/4侧脸参考图就绪 -> {ang_p.name}")
    for spk, ap in spec.initial_anchors.items():
        if not initial_anchor_ok(spec.anchor_dir, spk, Path(ap)):
            continue
        assert Path(ap).is_file() and Path(ap).stat().st_size > 16_000, f"缺少声纹锚点 {spk}: {ap}"
    ff = vid.find_ffmpeg(None)
    assert vid.has_subtitles_filter(ff), "ffmpeg 不带 libass 字幕滤镜"
    assert face_lock.resolve_facefusion_env() is not None, "本机没有 FaceFusion 环境，无法做多角色查脸"

    # 2.5) 同剧不同角色 ArcFace 区分度硬门禁（防两位主角/正反派撞脸同模，导致多角色同框 H3 融脸）
    from filmkit.pipeline import vlm_qc as _vlm_qc

    cast_audit = _vlm_qc.audit_cast_distinctiveness(spec.ref_files, person_of=spec.person_of)
    if cast_audit.get("checked"):
        pair_summary = ", ".join(f"{p['a']}/{p['b']}={p['similarity']:.3f}" for p in cast_audit.get("pairs") or [])
        log(f"  [CAST DISTINCT] 同剧角色人脸区分度 max_sim={cast_audit['max_sim']:.4f} | {pair_summary}")
        for w in cast_audit.get("warnings") or []:
            log(f"  [CAST WARN] {w}")
        for c in cast_audit.get("collisions") or []:
            log(f"  [CAST COLLISION] {c}")
        if not cast_audit.get("passed") and os.environ.get("FILMKIT_ALLOW_TWIN_CAST", "0") not in ("1", "true", "on"):
            raise SystemExit(
                "同剧不同角色严重撞脸（ArcFace >= 0.55），已阻断开拍以防多角色融脸：\n  "
                + "\n  ".join(cast_audit.get("collisions") or [])
                + "\n  请先拉大角色年龄/五官/胡须/帽饰与服装色系重绘定妆照（若确定要豁免可设 FILMKIT_ALLOW_TWIN_CAST=1）"
            )

    # 3) 电影分镜多样性、商业多场景快节奏、动作因果拆分与跨集防复刻审计（防 85mm 平视站桩套路）
    div = cine.audit_storyboard_diversity(spec.shots)
    viral = cine.audit_viral_pacing_and_scenes(spec.shots)
    act_audit = cine.audit_action_causality(spec.shots)
    vm = viral.get("metrics") or {}
    log(
        f"  [CINEMA AUDIT] 分镜多样性评分 {div['score']}/100 | 景别={div['metrics'].get('distinct_scales')} | "
        f"角度={div['metrics'].get('distinct_angles')} | 时长极差={div['metrics'].get('duration_spread_sec')}s | "
        f"快切动作拍={act_audit['fast_action_beats']} | 过载镜={len(act_audit['overloaded_shots'])}"
    )
    log(
        f"  [VIRAL PACING] 商业短剧节奏评分 {viral['score']}/100 | 独立场景={vm.get('distinct_scene_spaces', 0)} "
        f"(切场{vm.get('scene_switches', 0)}次) | 镜数={vm.get('shot_count', 0)} | 均镜={vm.get('avg_shot_duration_sec', 0)}s | "
        f"黄金3秒钩子={'OK' if vm.get('opening_hook_ok') else '偏慢'}({vm.get('opening_hook_sec', 0)}s) | "
        f"J/L-Cut桥接={vm.get('jcut_lcut_bridges', 0)} | 尾帧锚定={vm.get('last_frame_pins', 0)}"
    )
    for iss in div["issues"]:
        log(f"  [CINEMA WARN] {iss}")
    for vw in viral.get("warnings") or []:
        log(f"  [VIRAL PACING HINT] {vw}")
    for rec in act_audit["recommendations"]:
        log(f"  [ACTION CAUSALITY HINT] {rec}")
    if spec.strict_cinematography and div["score"] < 70:
        raise SystemExit("严格电影分镜门禁未通过（得分 < 70，疑似站桩报幕模板）：\n  " + "\n  ".join(div["issues"]))
    if spec.prev_episode_script and Path(spec.prev_episode_script).is_file():
        prev_spec, _ = load_spec(spec.prev_episode_script)
        cmp_res = cine.compare_episode_blueprints(prev_spec.shots, spec.shots)
        if not cmp_res["passed"]:
            for iss in cmp_res["issues"]:
                log(f"  [SERIES WARN] {iss}")
            if spec.strict_cinematography:
                raise SystemExit("跨集防套路门禁拦截：\n  " + "\n  ".join(cmp_res["issues"]))

    dummy = {
        "diffusion": "minimax_h3_ref2va_pruned_bf16.safetensors", "encoder": "qwen3vl_32b_minimax_h3_int8_convrot.safetensors",
        "video_vae": "minimax_h3_video_vae_fp16.safetensors", "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
    }
    cfg = dict(DEFAULT_H3_CFG, **spec.h3_cfg)
    for s in spec.shots:
        for k in s.get("refs") or []:
            assert k in spec.ref_files, f"镜{s['idx']} 引用了不存在的参考照 {k}"
        for pk in s.get("prop_refs") or []:
            assert pk in spec.prop_bible, f"镜{s['idx']} 引用了不存在的道具圣经 {pk}"
        all_ref_keys = list(s.get("refs") or []) + [pk for pk in (s.get("prop_refs") or []) if pk not in (s.get("refs") or [])]
        mrefs = list(s.get("motion_refs") or [])
        for mr in mrefs:
            mp = Path(str(mr.get("path") or ""))
            if not mp.is_file():
                log(f"  [WARN] 镜{s['idx']} 动作参考视频不存在: {mp}")
        g = graphs.h3_reference_graph(
            cfg, dummy, spec.h3_prompt(s, has_voice_anchor=bool(s.get("use_anchor"))), s["seed"], int(s.get("length", 141)),
            [f"{k}.jpg" for k in all_ref_keys], f"{spec.slug}_s{s['idx']:02d}",
            ref_audio_names=(["anchor.wav"] if s.get("use_anchor") else None),
            first_frame=("ff.jpg" if (_resolve_shot_first_frame(spec, s) or s.get("first_frame")) else None),
            last_frame=("lf.jpg" if (_resolve_shot_last_frame(spec, s) or s.get("last_frame") or s.get("last_frame_path")) else None),
            ref_video_names=([f"motion_{mi}.mp4" for mi in range(len(mrefs))] if mrefs else None),
        )
        assert "5" in g
    log(f"  [OK] {len(spec.ref_files)} 张参考照、{len(spec.shots)} 镜 H3 图校验通过")
    _ensure_bgm(spec, api_key, ff, 60.0)
    log("=== [PREFLIGHT PASSED] ===")


def rescore(spec: FilmSpec) -> list[dict[str, Any]]:
    """不占 GPU：用新的多角色查脸逻辑给已拍好的镜头重新评分并更新 qc_failed 标记（画面/ASR 结论沿用拍摄时的记录）。"""
    from filmkit.pipeline import vlm_qc

    ff = vid.find_ffmpeg(None)
    fp = vid.find_ffprobe(ff)
    out = []
    for s in spec.shots:
        idx = int(s["idx"])
        raw = spec.raw_dir / f"shot_{idx:02d}_raw.mp4"
        mf = spec.raw_dir / f"shot_{idx:02d}_meta.json"
        if not raw.is_file():
            continue
        m = read_record(mf)
        raw_digest = file_digest(raw)
        checked = _review_raw(s, m, raw, actual=raw_digest)
        if checked.get("raw_mismatch"):
            log(f"[s{idx:02d}] 无法核实原片，不能沿用旧画面和台词质检结果，仅重新查脸无法放行")
            out.append(checked)
            continue
        keys = spec.face_refs_for(s)
        vision = m.get("vlm") or {}
        vlm_ok = vlm_qc.review_passed(vision)
        asr_ok = bool(m.get("asr_ok", not s.get("line"))) and not vlm_qc.review_pending(m.get("asr"))
        checks = dict(vlm_ok=vlm_ok, asr_ok=asr_ok, events_ok=vision.get("events_ok", True),
                      missing_events=vision.get("missing_events"))
        if s.get("beats"):
            ident = score_scene_identity(spec, s, raw, ff, fp)
            judge = judge_scene_candidate(s, ident, **checks)
        else:
            ident = vlm_qc.score_clip_identity_multi([spec.ref_files[k] for k in keys], raw, frames=5, ffmpeg=ff, ffprobe=fp)
            judge = judge_candidate(s, ident, keys, **checks, costar_min_id=spec.costar_min_id, presence_min=spec.presence_min)
        # 仅显式重新评分可替换旧的综合结论，在线检查状态从保留的原始记录重新判定。
        m.pop("qc_failed", None)
        m.pop("review_pending", None)
        m.update({"shot": idx, "raw_digest": raw_digest, "identity": ident, "face_keys": keys,
                  "judge": judge, "vlm_ok": vlm_ok, "asr_ok": asr_ok})
        m = direction.review_take(s, m)
        judge = m["judge"]
        if mf.is_file():
            backup = spec.film_dir / ".versions" / f"rescore-{time.time_ns()}"
            backup.mkdir(parents=True, exist_ok=True)
            shutil.copy2(mf, backup / mf.name)
        write_record(mf, m)
        per = " ".join(f"{keys[i]}={float(p.get('mean') or 0):.3f}/在画{float(p.get('presence') or 0) * 100:.0f}%" for i, p in enumerate(ident.get("per_ref") or []))
        log(f"[s{idx:02d}] {per} | VLM通过={vlm_ok} ASR通过={asr_ok} | {'合格' if judge['passed'] else '未过: ' + '；'.join(judge['reasons'])}")
        out.append(m)
    if out:
        report = spec.film_dir / "gen_qc_report.json"
        if report.exists():
            archive = spec.film_dir / ".versions"
            archive.mkdir(exist_ok=True)
            shutil.copy2(report, archive / f"qc-{time.time_ns()}.json")
        report.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def expand_scene_beats_for_review(shots: list[dict[str, Any]], cn_names: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """审稿时把整场戏按 beats 展开成虚拟分镜（画面描述 = 运镜 + 动作，时长 = 镜头时间窗），让五维审稿按真实镜头节奏打分。"""
    from filmkit import cinematography as cine

    out: list[dict[str, Any]] = []
    n = 0
    for s in shots:
        if not cine.is_scene_shot(s):
            n += 1
            out.append({**s, "idx": n})
            continue
        names = dict(s.get("cast_names") or {})
        cn = dict(cn_names or {})
        for b, (st, en) in zip(s.get("beats") or [], cine.scene_beat_windows(s)):
            n += 1
            raw_cam = str(b.get("camera") or "")
            raw_act = str(b.get("action") or "")
            cam, act = raw_cam, raw_act
            in_beat_keys: list[str] = []
            for k in list(s.get("refs") or []):
                if ("{" + k + "}") in raw_cam or ("{" + k + "}") in raw_act:
                    in_beat_keys.append(k)
            for k, nm in names.items():
                cam = cam.replace("{" + k + "}", nm)
                act = act.replace("{" + k + "}", nm)
            spk = str(b.get("speaker") or "")
            focus = str(b.get("focus") or spk)
            for k in (str(b.get("listener") or ""), focus, spk):
                if k and k not in in_beat_keys and not b.get("no_face"):
                    in_beat_keys.insert(0, k)
            cast_list = [] if b.get("no_face") else [cn.get(k) or names.get(k, k) for k in in_beat_keys]
            out.append({
                "idx": n, "speaker": cn.get(spk) or names.get(spk, spk), "line": str(b.get("line") or ""), "tone": str(b.get("tone") or ""),
                "listener": cn.get(b.get("listener")) or names.get(b.get("listener"), b.get("listener") or ""),
                "reaction": b.get("reaction") or "", "prop_state": b.get("prop_state") or s.get("prop_state") or "",
                "action": f"{cam}. {act}".strip(". "), "duration": round(en - st, 2),
                "shot_scale": str(b.get("scale") or "") or cine.infer_shot_scale({"action": cam}),
                "eyeline": str(b.get("eyeline") or "") or ("at_prop" if b.get("no_face") else ("each_other" if len(cast_list) >= 2 else "off_right")),
                "cast": cast_list, "refs": ([] if b.get("no_face") else in_beat_keys),
                "scene_id": s.get("scene_id"), "location": s.get("location"), "no_face": bool(b.get("no_face")),
                "emotion": s.get("emotion"),
            })
    return out


def review_script(spec: FilmSpec, *, use_llm: bool = False) -> dict[str, Any]:
    """开拍前 0-GPU 剧情与分镜审定：5 维结构化打分、语速/动作因果/设定一致性检查并写出审定报告。"""
    from filmkit import script_review as sr_mod

    ep_meta = {"title": spec.title, "story_text": f"{spec.project_name} 第{spec.episode_num}集《{spec.title}》"}
    props_meta = [
        {"name": str(v.get("name") or k), "category": str(v.get("category") or "weapon"), "description": str(v.get("description") or "")}
        for k, v in (spec.prop_bible or {}).items()
    ]
    scenes_meta = [
        {"name": str(v.get("name") or k), "description": str(v.get("description") or "")}
        for k, v in (spec.scene_bible or {}).items()
    ]
    if use_llm:
        load_gemini_credentials()
    # 整场戏的角色 key → 角色圣经中文名（按定妆描述对齐），避免审稿把英文名误报为未建档角色
    cn_names = _cast_labels(spec)
    report = sr_mod.audit_script_smart(
        ep_meta, expand_scene_beats_for_review(spec.shots, cn_names),
        characters=spec.characters_meta or None,
        scenes=scenes_meta or None,
        props=props_meta or None,
        use_llm=use_llm,
    )
    spec.film_dir.mkdir(parents=True, exist_ok=True)
    out_p = spec.film_dir / "script_review_report.json"
    out_p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"=== [SCRIPT REVIEW ({report['method']})] {spec.slug} 综合评分 {report['overall_score']}/100 | verdict={report['verdict']} ===")
    log(f"  {report['summary']}")
    for f in report.get("findings") or []:
        tag = f"镜#{f['shot_idx']}" if f.get("shot_idx") else "全集"
        log(f"  [{f['severity'].upper()}][{f['category']}][{tag}] {f['title']} -> {f['suggestion']}")
    log(f"  报告已保存 -> {out_p}")
    return report


def polish_script(spec: FilmSpec, *, max_rounds: int = 2, target_score: int = 85) -> dict[str, Any]:
    """开拍前 0-GPU 多智能体编剧室真多轮打磨：审稿 -> 机械语态卡+潜台词定向重写 -> 重审打分闭环（保留历史最高分版本并产出可拍脚本）。"""
    from filmkit import writers_room as wr_mod

    load_gemini_credentials()
    report = review_script(spec, use_llm=bool(os.environ.get("GEMINI_API_KEY")))
    total_sec = round(sum(float(s.get("duration") or (int(s.get("length") or 243) / 24.0)) for s in spec.shots), 1)

    # 把现有分场脚本规整为编剧室 initial_draft，直入 Stage 3 真多轮审稿-改稿闭环
    init_scenes = []
    for s in spec.shots:
        init_scenes.append({
            "scene_idx": int(s.get("idx") or len(init_scenes) + 1),
            "location": str(s.get("location") or ""),
            "cast": [str((s.get("cast_names") or {}).get(k) or k) for k in (s.get("refs") or [])],
            "emotion": str(s.get("emotion") or "tension"),
            "conflict": str(s.get("conflict") or ""),
            "twist": str(s.get("twist") or ""),
            "sound_cue": str(s.get("sound") or ""),
            "beats": [
                {
                    "at": float(b.get("at") or 0.0),
                    "speaker": str((s.get("cast_names") or {}).get(b.get("speaker") or "") or b.get("speaker") or ""),
                    "objective": str(b.get("objective") or ""),
                    "subtext": str(b.get("subtext") or ""),
                    "physical_tell": str(b.get("micro_acting") or b.get("action") or ""),
                    "line": str(b.get("line") or ""),
                    "tone": str(b.get("tone") or ""),
                    "eyeline_hint": str(b.get("eyeline") or "near_axis"),
                }
                for b in (s.get("beats") or [])
            ],
        })
    initial_draft = {
        "episode_title": spec.title,
        "logline": f"{spec.project_name} 第{spec.episode_num}集《{spec.title}》",
        "hook_3s": str((init_scenes[0]["beats"][0].get("physical_tell") or init_scenes[0]["beats"][0].get("line")) if init_scenes and init_scenes[0].get("beats") else ""),
        "cliffhanger": str((init_scenes[-1]["beats"][-1].get("line") or init_scenes[-1]["beats"][-1].get("physical_tell")) if init_scenes and init_scenes[-1].get("beats") else ""),
        "scenes": init_scenes,
    }

    ledger_path = spec.film_dir.parent / f"_{spec.project_slug}_story_ledger.json"
    cur_ledger = {}
    if ledger_path.is_file():
        try:
            cur_ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        except Exception:
            cur_ledger = {}

    wr_result: dict[str, Any] | None = None
    if os.environ.get("GEMINI_API_KEY"):
        try:
            wr_result = wr_mod.run_writers_room(
                initial_draft["logline"],
                title=spec.title,
                episode_num=int(spec.episode_num or 1),
                genre=str(getattr(spec, "preset", "") or "古装历史悬疑精品短剧"),
                num_scenes=max(2, len(init_scenes)),
                characters=list(spec.characters_meta or []),
                story_ledger=cur_ledger,
                output_format="h3_scenes",
                max_rounds=max(1, int(max_rounds)),
                target_score=int(target_score),
                initial_draft=initial_draft,
                log_fn=log,
            )
            ledger_path.write_text(json.dumps(wr_result["updated_story_ledger"], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            log(f"[POLISH] 多智能体编剧室改稿跳过: {exc}")

    out_json = spec.film_dir / "script_polish_report.json"
    out_md = spec.film_dir / "script_polish_report.md"
    result: dict[str, Any] = {
        "slug": spec.slug,
        "title": spec.title,
        "total_duration_sec": total_sec,
        "initial_review": report,
        "rounds": (wr_result.get("rounds") if wr_result else [{"round": 1, "overall_score": report["overall_score"], "verdict": report["verdict"], "findings": report.get("findings") or []}]),
        "writers_room": wr_result,
    }
    spec.film_dir.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if wr_result:
        out_md.write_text(wr_mod.render_writers_room_markdown(wr_result), encoding="utf-8")
        h3_out = spec.film_dir / "polished_h3_scenes.json"
        h3_out.write_text(json.dumps(wr_result.get("director_spec") or {}, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"[POLISH DONE] 多智能体编剧室终审 {wr_result['overall_score']}/100 ({len(wr_result['rounds'])} 轮) -> {out_md} | {h3_out}")
    else:
        out_md.write_text(
            f"# 剧本打磨报告：{spec.title} ({spec.slug})\n- 初审评分：{report['overall_score']}/100 ({report['verdict']})\n- 说明：未配置在线 LLM 凭据，仅输出规则审定报告。\n",
            encoding="utf-8",
        )
        log(f"[POLISH DONE] 剧本打磨报告 -> {out_md} | {out_json}")
    return result


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m filmkit.production", description="单片制片公共流水线")
    ap.add_argument("script", help="制片脚本路径（只声明分镜/参考照/风格）")
    ap.add_argument("cmd", choices=["review", "polish", "preflight", "render", "rescore", "master", "confirm", "upscale", "all"])
    ap.add_argument("--shots", default="", help="只重拍这些镜号，逗号分隔（render 用）")
    ap.add_argument("--allow-qc-fail", action="store_true", help="仅封装本地审片版，含异常时禁止自动发布")
    ap.add_argument("--no-publish", action="store_true", help="不上传 MinIO、不同步演播台")
    ap.add_argument("--no-face-refine", action="store_true", help="upscale 时关闭超分后定向低分镜人脸精修")
    ap.add_argument("--engine", default="", choices=["", "seedvr2", "h3_latent"], help="upscale 超分后端（seedvr2 或 MiniMax-H3 原生 h3_latent）")
    ap.add_argument("--rounds", type=int, default=2, help="polish 多轮打磨轮数")
    ap.add_argument("--llm", action="store_true", help="review 时启用 LLM 深度编剧语义审稿")
    ap.add_argument("--fast", action="store_true", help="启用快速版 8 步 Turbo+SolAttn 单遍直拍（台词错读自动快补 1 遍）")
    ap.add_argument("--note", default="", help="confirm 时记录的备注")
    args = ap.parse_args(argv)
    if args.fast:
        os.environ["FILMKIT_FAST_TURBO"] = "1"
    spec, _ = load_spec(args.script)
    if args.cmd not in ("preflight", "review", "polish"):
        spec.film_dir.mkdir(parents=True, exist_ok=True)
        _output_guard = lock_output(spec.film_dir)
    only = {int(x) for x in args.shots.split(",") if x.strip()} or None
    if args.cmd == "review":
        review_script(spec, use_llm=bool(args.llm))
    elif args.cmd == "polish":
        polish_script(spec, max_rounds=int(args.rounds))
    elif args.cmd == "preflight":
        preflight(spec)
    elif args.cmd == "render":
        render(spec, only=only)
    elif args.cmd == "rescore":
        rescore(spec)
    elif args.cmd == "master":
        master(spec, allow_qc_fail=args.allow_qc_fail, publish=not args.no_publish)
    elif args.cmd == "confirm":
        confirm_story(spec, note=args.note)
    elif args.cmd == "upscale":
        upscale(
            spec,
            publish=not args.no_publish,
            selective_face_refine=(False if args.no_face_refine else None),
            upscale_engine=(args.engine or None),
        )
    elif args.cmd == "all":
        preflight(spec)
        render(spec, only=only)
        master(spec, allow_qc_fail=args.allow_qc_fail, publish=not args.no_publish)


if __name__ == "__main__":
    main()
