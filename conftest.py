"""Pytest 全局隔离守卫：杜绝离线单测误触宿主真实 ~/.filmkit/colab_cli_session 或活体保活守护进程。"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest


@pytest.fixture(autouse=True, scope="session")
def _isolate_colab_host_state():
    """在所有 pytest 会话中把 colab_session 的会话记录与保活目录重定向到临时目录，严禁测试误停真实 Colab GPU。"""
    with tempfile.TemporaryDirectory(prefix="filmkit_pytest_colab_") as td:
        tmp_dir = Path(td)
        marker = tmp_dir / "colab_cli_session"
        old_env = os.environ.get("FILMKIT_COLAB_SESSION_FILE")
        os.environ["FILMKIT_COLAB_SESSION_FILE"] = str(marker)
        try:
            from filmkit import colab_session as cs

            orig_marker = cs.SESSION_MARKER
            orig_ka_dir = cs.KEEPALIVE_DIR
            cs.SESSION_MARKER = marker
            cs.KEEPALIVE_DIR = tmp_dir
            try:
                yield
            finally:
                cs.SESSION_MARKER = orig_marker
                cs.KEEPALIVE_DIR = orig_ka_dir
        finally:
            if old_env is None:
                os.environ.pop("FILMKIT_COLAB_SESSION_FILE", None)
            else:
                os.environ["FILMKIT_COLAB_SESSION_FILE"] = old_env
