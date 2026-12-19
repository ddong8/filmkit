#!/usr/bin/env python3
"""向后兼容转发入口：核心实现已下沉至 filmkit/storyboard.py，彻底消除核心库对 scripts/ 的反向依赖。"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from filmkit import storyboard as _storyboard

if __name__ == "__main__":
    _storyboard.main()
else:
    # 绑定同一模块对象，兼容历史 import scripts.gen_storyboard 与 mock.patch("scripts.gen_storyboard.*")
    sys.modules[__name__] = _storyboard
