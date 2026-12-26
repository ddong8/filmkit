"""Antigravity 本机 CLI (`agy`) 零 API 计费编剧与推理后端。

设计原则：
1) 复用本机已登录的 Antigravity CLI（`agy --disable-slash-commands --output-format text -p=...`），
   让编剧室、AI 拆镜、五维审稿、跨集连贯性审校与宣发文案生成彻底脱离 Gemini API 预付额度限制；
2) 支持 `FILMKIT_AGY_BIN` 环境变量或自动探测 PATH / `~/.local/bin/agy` / `/opt/homebrew/bin/agy`；
3) 非本机环境（如集群容器内未安装 `agy`）清晰报错并指引改用本地 Antigravity 或 OpenAI 兼容网关，绝不静默卡死。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def find_agy_binary(explicit: str = "") -> str | None:
    """定位可用的 Antigravity CLI (`agy`) 可执行文件路径。"""
    candidates: list[str] = []
    for raw in (explicit, os.environ.get("FILMKIT_AGY_BIN", "")):
        val = str(raw or "").strip()
        if val:
            candidates.append(val)
    found = shutil.which("agy")
    if found:
        candidates.append(found)
    home = Path.home()
    for p in (
        home / ".local" / "bin" / "agy",
        Path("/opt/homebrew/bin/agy"),
        Path("/usr/local/bin/agy"),
    ):
        candidates.append(str(p))

    seen: set[str] = set()
    for c in candidates:
        if not c or c in seen:
            continue
        seen.add(c)
        cp = Path(c).expanduser()
        if cp.is_file() and os.access(cp, os.X_OK):
            return str(cp)
    return None


def antigravity_available(explicit: str = "") -> bool:
    """当前运行环境是否检测到可用的 Antigravity CLI (`agy`)。"""
    return find_agy_binary(explicit) is not None


def _strip_ansi(text: str) -> str:
    return _ANSI_ESCAPE_RE.sub("", text or "").strip()


def extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """从模型自由文本中稳健提取第一个合法 JSON 对象（自动剥离 ```json 围栏）。"""
    txt = _strip_ansi(raw_text)
    if not txt:
        return None
    if txt.startswith("```"):
        txt = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt).strip()
    try:
        parsed = json.loads(txt)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    m = re.search(r"\{.*\}", txt, re.S)
    if m:
        try:
            parsed = json.loads(m.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def call_antigravity_text(
    prompt: str,
    *,
    system_prompt: str = "",
    model: str = "",
    timeout: int = 180,
    agy_bin: str = "",
) -> tuple[str, str]:
    """调用本机 `agy -p` 执行单次非交互式编剧/推理，返回 `(model_label, text)`。"""
    bin_path = find_agy_binary(agy_bin)
    if not bin_path:
        raise RuntimeError(
            "未检测到本机 Antigravity CLI (`agy`)。请在已安装并登录 agy 的 Mac/本机运行，"
            "或设置环境变量 FILMKIT_AGY_BIN；集群容器内请改用 openai_compat 兼容网关或在本地 Antigravity 编剧后同步。"
        )
    full_prompt = str(prompt or "").strip()
    sys_txt = str(system_prompt or "").strip()
    if sys_txt:
        full_prompt = f"[系统角色与输出纪律]\n{sys_txt}\n\n[任务正文]\n{full_prompt}"

    eff_timeout = max(15, int(timeout or 180))
    cmd = [
        bin_path,
        "--disable-slash-commands",
        "--output-format",
        "text",
        "--print-timeout",
        f"{eff_timeout}s",
    ]
    eff_model = str(model or "").strip()
    if eff_model and eff_model.lower() not in ("auto", "default", "latest"):
        cmd.extend(["--model", eff_model])
    cmd.append(f"-p={full_prompt}")

    env = dict(os.environ)
    env.setdefault("NO_COLOR", "1")
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=eff_timeout + 20,
        env=env,
    )
    stdout = _strip_ansi(proc.stdout or "")
    stderr = _strip_ansi(proc.stderr or "")
    if proc.returncode != 0:
        detail = (stderr or stdout or f"exit={proc.returncode}")[:360]
        raise RuntimeError(f"Antigravity CLI (`agy`) 调用失败 (rc={proc.returncode}): {detail}")
    if not stdout:
        raise RuntimeError("Antigravity CLI (`agy`) 返回空文本")
    label = f"antigravity:{eff_model}" if eff_model else "antigravity:default"
    return label, stdout


def call_antigravity_json(
    prompt: str,
    *,
    system_prompt: str = "",
    model: str = "",
    timeout: int = 180,
    agy_bin: str = "",
) -> tuple[str, dict[str, Any]]:
    """调用本机 `agy -p` 并要求严格返回 JSON 对象。"""
    sys_msg = (
        str(system_prompt or "").strip()
        or "你是顶级华语爆款影视编剧室专家。请严格只输出一个合法紧凑的 JSON 对象，严禁输出任何 markdown 代码围栏或多余解释文字。"
    )
    label, raw = call_antigravity_text(
        prompt,
        system_prompt=sys_msg,
        model=model,
        timeout=timeout,
        agy_bin=agy_bin,
    )
    parsed = extract_json_object(raw)
    if parsed is None:
        raise ValueError(f"Antigravity CLI 未返回合法 JSON 对象: {raw[:260]}")
    return label, parsed
