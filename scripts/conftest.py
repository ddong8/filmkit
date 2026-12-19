"""pytest 公共 fixtures，让全部脚本式测试与 pytest -n auto 并行模式双向兼容。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from filmkit import video as vid


@pytest.fixture
def tmp(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture(scope="session")
def ff() -> str:
    return vid.find_ffmpeg(None)


@pytest.fixture(scope="session")
def mp4_bytes(tmp_path_factory: pytest.TempPathFactory, ff: str) -> bytes:
    d = tmp_path_factory.mktemp("sample_mp4")
    p = d / "sample.mp4"
    vid.run([
        ff, "-y", "-v", "error",
        "-f", "lavfi", "-i", "color=c=navy:s=360x640:d=1.2:r=24",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=1.2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p),
    ])
    return p.read_bytes()
