#!/usr/bin/env python3
"""用 Gemini API(Google AI Pro 开发者额度 / AI Studio Auth Key)把小说或大纲自动拆解成 filmkit YAML 分镜。

零额外依赖(只用标准库 urllib + pyyaml)。支持新版 AQ. 密钥与传统 AIza 密钥(统一走 x-goog-api-key 请求头)。
不写死模型名:未指定 --model / $GEMINI_MODEL 时自动向 /v1beta/models 查询可用模型,若高配模型受限(429)自动顺延到可用文本模型。

用法:
  export GEMINI_API_KEY="AQ...."   # 或写入 ~/.secrets/gemini_api_key
  python scripts/gen_storyboard.py --topic "筑基修士夜探古墓" --title tomb_ep01
  python scripts/gen_storyboard.py --input chapter1.txt --characters characters/xxx.yaml --engine external --aspect vertical
"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

def api_root() -> str:
    """动态读取当前环境变量 GEMINI_API_BASE，避免先 import 后加载凭据时拿不到代理地址。"""
    return (os.getenv("GEMINI_API_BASE") or "https://generativelanguage.googleapis.com").strip().rstrip("/") + "/v1beta"


API_ROOT = api_root()
MOTIONS = ("zoom_in", "zoom_out", "pan_left", "pan_right")
SECRET_FILE = Path.home() / ".secrets" / "gemini_api_key"
EXCLUDED_MODEL_TOKENS = (
    "embedding", "vision-only", "tts", "image", "robotics",
    "transcribe", "computer-use", "live", "omni", "decision",
)


class MissingApiKey(RuntimeError):
    """没有 Gemini Key。服务端和库代码按普通异常处理（走规则模板等回退），只有命令行入口才退出进程。"""


def _api_key(explicit=None):
    key = explicit or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key and SECRET_FILE.is_file():
        key = SECRET_FILE.read_text(encoding="utf-8").strip()
    if not key:
        # 原来是 sys.exit：SystemExit 不是 Exception，服务端各处 except Exception 的回退全被跳过
        raise MissingApiKey(
            f"缺少 Gemini API Key: 请设置 GEMINI_API_KEY / GOOGLE_API_KEY, 写入 {SECRET_FILE}, 或传入 --api-key。"
        )
    return key.strip()


def _request_json(url, key, payload=None, timeout=120):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"x-goog-api-key": key, "User-Agent": "filmkit/1.0"}
    proxy_secret = (os.getenv("GEMINI_PROXY_SECRET") or "").strip()
    if proxy_secret:
        headers["X-Proxy-Secret"] = proxy_secret
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        err = RuntimeError(f"Gemini API 请求失败 ({e.code}): {body[:400]}")
        err.status_code = e.code
        raise err from e
    except (urllib.error.URLError, TimeoutError) as e:
        err = RuntimeError(f"Gemini API 网络/超时错误: {e}")
        err.retryable = True
        raise err from e


def rank_gemini_models(key, explicit=None):
    """返回候选模型名列表(不带 models/ 前缀),按稳定可用度排序。"""
    if explicit:
        return [explicit.removeprefix("models/")]
    env_model = os.getenv("GEMINI_MODEL")
    if env_model:
        return [env_model.removeprefix("models/")]

    data = _request_json(f"{api_root()}/models?pageSize=100", key, timeout=30)
    candidates = []
    for m in data.get("models", []):
        methods = m.get("supportedGenerationMethods") or []
        name = (m.get("name") or "").removeprefix("models/")
        low = name.lower()
        if "generateContent" not in methods or "gemini" not in low:
            continue
        if any(bad in low for bad in EXCLUDED_MODEL_TOKENS):
            continue
        ver_nums = [int(x) for x in re.findall(r"\d+", name.split("-")[1])][:2] if "-" in name else [0]
        is_stable = 0 if any(t in low for t in ("exp", "preview", "alpha", "latest")) else 1
        # flash 在免费与付费层级均具备更高可用配额,同代优先于受限的 pro/lite
        tier = 2 if "flash" in low and "lite" not in low else (1 if "pro" in low else 0)
        candidates.append((is_stable, tier, ver_nums, name))
    if not candidates:
        raise RuntimeError("未从 /v1beta/models 查到支持 generateContent 的 Gemini 模型,请用 --model 显式指定。")
    candidates.sort(reverse=True)
    return [c[-1] for c in candidates]


_IMAGE_MODEL_CACHE: dict[str, tuple[float, list[str]]] = {}


def rank_gemini_image_models(key, explicit=None):
    """动态从当前网关 /v1beta/models 发现并排序可用的 Gemini 生图模型（绝不死卡过时或不存在的模型名）。"""
    import time as _t

    out: list[str] = []
    exp = (explicit or os.getenv("GEMINI_IMAGE_MODEL") or "").strip().removeprefix("models/")
    # 过滤历史旧硬编码别名（仅当实测不可用时自动无缝回退到真实在线列表）
    if exp and exp not in ("auto", "default"):
        out.append(exp)

    base = api_root()
    cached = _IMAGE_MODEL_CACHE.get(base)
    discovered: list[str] = []
    if cached and (_t.time() - cached[0] < 600):
        discovered = list(cached[1])
    else:
        try:
            data = _request_json(f"{base}/models?pageSize=100", key, timeout=20)
            scored = []
            for m in data.get("models", []):
                name = (m.get("name") or "").removeprefix("models/")
                low = name.lower()
                if not any(tok in low for tok in ("image", "banana")):
                    continue
                if any(bad in low for bad in ("imagen-", "embedding", "veo", "lyria", "lite")):
                    continue
                # 优先高画质 pro-image / nano-banana-pro，再回退 flash-image
                tier = 3 if ("3-pro-image" in low or "nano-banana-pro" in low or "nano-banana-3" in low) else (
                    2 if ("3.1-flash-image" in low or "nano-banana-2" in low) else 1
                )
                is_stable = 0 if "preview" in low else 1
                scored.append((tier, is_stable, name))
            scored.sort(reverse=True)
            discovered = [x[-1] for x in scored]
            if discovered:
                _IMAGE_MODEL_CACHE[base] = (_t.time(), discovered)
        except Exception:
            discovered = []

    for m in discovered:
        if m not in out:
            out.append(m)
    for fallback in ("gemini-3-pro-image", "nano-banana-pro-preview", "gemini-3.1-flash-image", "gemini-2.5-flash-image"):
        if fallback not in out:
            out.append(fallback)
    return out


def pick_gemini_model(key, explicit=None):
    return rank_gemini_models(key, explicit)[0]


def _load_characters_summary(char_file):
    if not char_file:
        return {}
    import yaml
    data = yaml.safe_load(Path(char_file).read_text(encoding="utf-8")) or {}
    return data.get("characters", data) or {}


def _build_prompt(story_text, num_shots, chars, engine, aspect):
    char_lines = []
    for name, spec in chars.items():
        spec = spec or {}
        char_lines.append(f"- {name}: look={spec.get('look', '')!r}, voice={spec.get('voice', '')!r}")
    char_block = "\n".join(char_lines) if char_lines else "(无预设角色表,请按剧情自行设计角色名和音色)"
    ratio_hint = {"vertical": "9:16 竖屏特写与中景为主", "square": "1:1 方屏构图", "landscape": "16:9 横屏电影构图"}[aspect]
    return f"""你是一位 AI 漫剧分镜导演。请把下面的故事拆解成恰好 {num_shots} 个连续分镜。

要求:
1. 画幅与节奏: {ratio_hint}。当前目标管线为 {engine}。
2. 角色设定:
{char_block}
3. 输出严格 JSON 对象(不要 markdown 代码块),Schema 如下:
{{
  "style": "英文全局画风描述(例如 anime cinematic style, rich lighting, clean linework, ...)",
  "voices": {{"角色名": "zh-CN-YunjianNeural 或 zh-CN-XiaoxiaoNeural 或 zh-CN-YunxiNeural 或 zh-CN-YunyangNeural"}},
  "shots": [
    {{
      "hero": true/false,
      "duration": 4.0,
      "motion": "zoom_in | zoom_out | pan_left | pan_right",
      "cast": ["角色名"],
      "dialogue": "角色名: 中文台词(无对白可省略或留空)",
      "subtitle": "可选更短中文字幕(一般省略,直接用 dialogue)",
      "prompt": "Detailed English visual prompt for this shot (for Google Flow / Nano Banana / Veo 3.1 / H3). If cast has character in table, mention their appearance clearly."
    }}
  ]
}}
4. 节省视频算力原则: 只有约 25%~35% 的高潮/动作/强情绪镜头标为 "hero": true(给 Veo 3.1 生成视频),其余叙事与对话镜头标为 "hero": false(给 Nano Banana 出静态图再运镜)。

故事内容:
{story_text}
"""


def build_storyboard_config(spec, *, title, engine="external", aspect="vertical",
                            characters_file=None, asset_dir="assets"):
    """把 Gemini 返回的结构化分镜 dict 转成合法 filmkit YAML 配置字典。"""
    dims = {
        "external": {"vertical": (1080, 1920), "square": (1080, 1080), "landscape": (1920, 1080)},
        "h3":       {"vertical": (576, 1024),  "square": (768, 768),   "landscape": (1344, 768)},
        "ltx25":    {"vertical": (576, 1024),  "square": (768, 768),   "landscape": (1344, 768)},
    }[engine][aspect]

    cfg = {
        "title": title,
        "engine": engine,
        "width": dims[0],
        "height": dims[1],
        "fps": 24,
        "upscale": False if engine == "external" else True,
        "transition": "fade",
        "transition_duration": 0.35,
        "audio_mode": "mix",
        "style": (spec.get("style") or "").strip(),
    }
    if characters_file:
        cfg["characters_file"] = str(characters_file)
    if spec.get("voices"):
        cfg["voices"] = dict(spec["voices"])

    shots_out = []
    for i, raw in enumerate(spec.get("shots") or [], 1):
        shot = {}
        hero = bool(raw.get("hero"))
        if engine == "external":
            if hero:
                shot["clip"] = f"{asset_dir}/{title}_shot{i:02d}_veo.mp4"
            else:
                shot["image"] = f"{asset_dir}/{title}_shot{i:02d}_panel.png"
                motion = raw.get("motion")
                shot["motion"] = motion if motion in MOTIONS else MOTIONS[(i - 1) % len(MOTIONS)]
                shot["duration"] = round(float(raw.get("duration") or 4.0), 2)
        else:
            shot["seed"] = 1000 + i
            dur = float(raw.get("duration") or 4.0)
            shot["length"] = max(61, int(round(dur * 24)))
        if raw.get("cast"):
            shot["cast"] = list(raw["cast"])
        if raw.get("dialogue"):
            shot["dialogue"] = str(raw["dialogue"]).strip()
        if raw.get("subtitle"):
            shot["subtitle"] = str(raw["subtitle"]).strip()
        if raw.get("prompt"):
            shot["prompt"] = str(raw["prompt"]).strip()
        shots_out.append(shot)
    cfg["shots"] = shots_out
    return cfg


def render_flow_prompt_sheet(cfg):
    """生成给 Google Flow (Veo 3.1 / Nano Banana) 批量出素材的提示词清单文本。"""
    lines = [f"# {cfg['title']} Google Flow 素材生成清单", ""]
    style = cfg.get("style", "")
    if style:
        lines += [f"全局画风前缀: {style}", ""]
    for i, s in enumerate(cfg["shots"], 1):
        if s.get("clip"):
            kind = "Veo 3.1 动态镜头 (Ingredients to Video)"
            target = s["clip"]
        elif s.get("image"):
            kind = f"Nano Banana 静态分镜图 (运镜: {s.get('motion', 'zoom_in')}, 时长: {s.get('duration', 4.0)}s)"
            target = s["image"]
        else:
            kind = "ComfyUI 生成镜头"
            target = f"shot{i:02d}"
        lines.append(f"## Shot {i:02d} — {kind}")
        lines.append(f"- 放置路径: {target}")
        if s.get("cast"):
            lines.append(f"- 出场角色: {', '.join(s['cast'])}")
        if s.get("dialogue"):
            lines.append(f"- 台词: {s['dialogue']}")
        full_prompt = f"{style}, {s.get('prompt', '')}".strip(", ")
        lines.append(f"- Prompt: {full_prompt}")
        lines.append("")
    return "\n".join(lines)


def call_gemini_storyboard(key, models, prompt_text):
    if isinstance(models, str):
        models = [models]
    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7},
    }
    last_err = None
    for model in models[:5]:
        url = f"{API_ROOT}/models/{model}:generateContent"
        try:
            resp = _request_json(url, key, payload=payload, timeout=90)
            text = resp["candidates"][0]["content"]["parts"][0]["text"]
            return model, json.loads(text)
        except RuntimeError as e:
            last_err = e
            if getattr(e, "status_code", None) in (404, 429) or getattr(e, "retryable", False):
                print(f"  模型 {model} 不可用/超时 ({getattr(e, 'status_code', 'timeout')}), 尝试下一候选…", flush=True)
                continue
            raise
    raise last_err


def main():
    try:
        import yaml
    except ImportError:
        sys.exit("需要 pyyaml: pip install pyyaml")

    parser = argparse.ArgumentParser(description="使用 Gemini API 自动生成 filmkit 漫剧分镜 YAML")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--topic", help="一句话漫剧主题或梗概")
    src.add_argument("--input", help="小说章节或剧本 txt/md 文件路径")
    parser.add_argument("--title", required=True, help="剧集标题(英文/拼音标识,用于产物与文件名)")
    parser.add_argument("--characters", help="可选:角色资产表 YAML (如 characters/xxx.yaml)")
    parser.add_argument("--engine", choices=["external", "h3", "ltx25"], default="external",
                        help="external=Google Flow/Veo+静态图混合(默认), h3/ltx25=ComfyUI")
    parser.add_argument("--aspect", choices=["vertical", "square", "landscape"], default="vertical")
    parser.add_argument("--shots", type=int, default=8, help="目标分镜数量(默认 8)")
    parser.add_argument("--model", help="Gemini 模型名(默认从 GEMINI_MODEL 或 /v1beta/models 自动选取)")
    parser.add_argument("--api-key", help="Gemini API Key(默认读 GEMINI_API_KEY / GOOGLE_API_KEY / ~/.secrets/gemini_api_key)")
    parser.add_argument("--out", help="输出 YAML 路径(默认 configs/<title>.yaml)")
    args = parser.parse_args()

    story_text = Path(args.input).read_text(encoding="utf-8") if args.input else args.topic
    try:
        key = _api_key(args.api_key)
    except MissingApiKey as e:
        sys.exit(str(e))
    models = rank_gemini_models(key, args.model)
    print(f"候选模型顺序: {', '.join(models[:4])}", flush=True)

    chars = _load_characters_summary(args.characters)
    prompt = _build_prompt(story_text, args.shots, chars, args.engine, args.aspect)
    used_model, spec = call_gemini_storyboard(key, models, prompt)
    print(f"实际使用模型: {used_model}", flush=True)

    out_path = Path(args.out or f"configs/{args.title}.yaml")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    rel_char = None
    if args.characters:
        try:
            rel_char = os.path.relpath(Path(args.characters).resolve(), out_path.resolve().parent)
        except ValueError:
            rel_char = str(Path(args.characters).resolve())

    cfg = build_storyboard_config(
        spec, title=args.title, engine=args.engine, aspect=args.aspect,
        characters_file=rel_char, asset_dir=f"assets/{args.title}",
    )
    out_path.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    sheet_path = out_path.with_name(f"{args.title}_flow_prompts.md")
    sheet_path.write_text(render_flow_prompt_sheet(cfg), encoding="utf-8")
    print(f"已生成分镜配置: {out_path}")
    print(f"已生成素材提示词清单: {sheet_path}")


if __name__ == "__main__":
    main()
