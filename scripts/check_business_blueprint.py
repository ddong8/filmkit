#!/usr/bin/env python3
"""独立离线业务蓝图核对门禁（供 GitHub Actions CI 与本地预检直接运行，零外部工具依赖）。

解析 BUSINESS_BLUEPRINT.md 中每条规则的：
1) 代码位置（`file#symbol`）是否存在；
2) 测试位置（`file#symbol`）是否存在；
3) 要求（`"literal"` @ `file`）是否全部满足；
4) 禁止（`"literal"` @ `file`）是否零违规。
任意违规返回非零退出码，实现真正的 CI 拦截。
"""
from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BLUEPRINT = ROOT / "BUSINESS_BLUEPRINT.md"


def _symbol_exists(file_path: Path, symbol: str) -> bool:
    if not file_path.is_file():
        return False
    text = file_path.read_text(encoding="utf-8", errors="replace")
    if not symbol:
        return True
    if file_path.suffix == ".py":
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    if node.name == symbol:
                        return True
                    if isinstance(node, ast.ClassDef):
                        for item in node.body:
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                                if f"{node.name}.{item.name}" == symbol or item.name == symbol:
                                    return True
                elif isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == symbol:
                            return True
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    if node.target.id == symbol:
                        return True
        except SyntaxError:
            pass
    return symbol in text


def _parse_rules(md: str) -> list[dict]:
    entries: list[dict] = []
    cur: dict | None = None
    in_check = False
    for raw in md.splitlines():
        if "<!-- memento:business-check:start" in raw:
            in_check = True
        if in_check:
            continue
        m_head = re.match(r"^###\s+([A-Z]-[A-Z0-9-]+)\s+(.*)$", raw.strip())
        if m_head:
            cur = {"id": m_head.group(1), "title": m_head.group(2), "code": [], "tests": [], "require": [], "forbid": []}
            entries.append(cur)
            continue
        if not cur:
            continue
        line = raw.strip()
        if line.startswith("- 代码:"):
            for tok in re.findall(r"`([^`]+)`", line):
                cur["code"].append(tok)
        elif line.startswith("- 测试:") or line.startswith("- 测试补充:"):
            for tok in re.findall(r"`([^`]+)`", line):
                cur["tests"].append(tok)
        elif line.startswith("- 要求:"):
            for lit, path in re.findall(r"`([^`]+)`\s*@\s*`([^`]+)`", line):
                cur["require"].append((lit, path))
        elif line.startswith("- 禁止:"):
            for lit, path in re.findall(r"`([^`]+)`\s*@\s*`([^`]+)`", line):
                cur["forbid"].append((lit, path))
    return entries


def main() -> int:
    if not BLUEPRINT.is_file():
        print(f"ERROR: 找不到 {BLUEPRINT}", file=sys.stderr)
        return 1
    entries = _parse_rules(BLUEPRINT.read_text(encoding="utf-8"))
    failures: list[str] = []
    checked = 0
    for ent in entries:
        eid = ent["id"]
        for spec in ent["code"]:
            rel, _, sym = spec.partition("#")
            checked += 1
            if not _symbol_exists(ROOT / rel, sym):
                failures.append(f"[{eid}] 缺失代码位置: {spec}")
        for spec in ent["tests"]:
            rel, _, sym = spec.partition("#")
            checked += 1
            if not _symbol_exists(ROOT / rel, sym):
                failures.append(f"[{eid}] 缺失测试位置: {spec}")
        for lit, rel in ent["require"]:
            checked += 1
            p = ROOT / rel
            if not p.is_file() or lit not in p.read_text(encoding="utf-8", errors="replace"):
                failures.append(f"[{eid}] 未满足要求字面量 `{lit}` @ {rel}")
        for lit, rel in ent["forbid"]:
            checked += 1
            p = ROOT / rel
            if p.is_file() and lit in p.read_text(encoding="utf-8", errors="replace"):
                failures.append(f"[{eid}] 命中禁止字面量 `{lit}` @ {rel}")

    if failures:
        print(f"BUSINESS_BLUEPRINT CHECK FAILED ({len(failures)} violations / {checked} checks):", file=sys.stderr)
        for f in failures:
            print(f"  - {f}", file=sys.stderr)
        return 1
    print(f"[PASS] BUSINESS_BLUEPRINT.md 全部通过（{len(entries)} 条目 / {checked} 项代码、测试与正反规则校验）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
