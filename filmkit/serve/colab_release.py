"""停 Colab 计费的唯一入口：发 /shutdown 后核实机器真的没了。

渲染脚本（本机）和它们放进 filmkit 容器跑的守护脚本都调这里，不再各写一份只发一次请求、不看结果的版本。
控制通道（compute.py 里的 _FilmkitCtrlHandler）收到 /shutdown 先停 ComfyUI/TTS 再 runtime.unassign()：
- 成功：整台机器释放，控制隧道随之断开（/health 连不上或 cloudflare 返回 5xx）→ 判定已停。
- 失败：隧道还在，/health 里 shutdown_error 有值 → 重发，最后仍失败就大声报错，让人去 Colab 页面手动断开。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Callable


def _post_shutdown(control_url: str, token: str, timeout: float = 20.0) -> str:
    req = urllib.request.Request(
        f"{control_url.rstrip('/')}/shutdown", data=b"{}",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return f"HTTP {r.status}"


def _health(control_url: str, token: str, timeout: float = 10.0) -> dict | None:
    """机器还在就返回 /health 内容；连不上（机器已释放、隧道已断）返回 None。"""
    req = urllib.request.Request(
        f"{control_url.rstrip('/')}/health", headers={"Authorization": f"Bearer {token}"}, method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", errors="replace") or "{}")
    except urllib.error.HTTPError as e:
        # cloudflare 在源站没了时返回 502/530；401/404 说明控制端点还活着
        return None if e.code >= 500 else {"ok": True, "http_status": e.code}
    except Exception:
        return None


def release_colab(
    control_url: str,
    control_token: str,
    *,
    cli_session: str = "",
    cli_endpoint: str = "",
    log: Callable[[str], None] = lambda m: print(m, flush=True),
    attempts: int = 3,
    verify_sec: float = 90.0,
    poll_sec: float = 5.0,
) -> bool:
    """释放 Colab 运行时并核实。返回 True 表示确认已停止计费。

    如果这台机器是用官方 Colab 命令行申请的（显式传入 cli_session/cli_endpoint 或本机记录了会话名），
    先用 `colab stop` 释放并在会话列表里核实，这比控制通道更可靠；核实不了再走控制通道。"""
    from filmkit.colab_session import SESSION_MARKER, release_recorded_cli_session, stop_detached_keepalive
    from filmkit.serve.colab_cli import ColabCli

    _is_local_mock = (
        bool(control_url)
        and (control_url.startswith("http://127.0.0.1") or control_url.startswith("http://localhost"))
        and not cli_session
        and not cli_endpoint
    )

    if not _is_local_mock:
        # 停表释放前仅关闭目标会话对应的独立后台保活守护（优先显式 cli_session，其次 SESSION_MARKER 记录的会话）；
        # 无目标会话且无控制通道地址的空释放调用绝不盲扫清杀全机其他活跃保活守护进程
        target_ka_sess = (cli_session or "").strip()
        if not target_ka_sess and SESSION_MARKER.is_file():
            try:
                target_ka_sess = SESSION_MARKER.read_text(encoding="utf-8").strip()
            except OSError:
                target_ka_sess = ""
        if target_ka_sess:
            stop_detached_keepalive(target_ka_sess, log=log)
        elif control_url:
            stop_detached_keepalive("", log=log)

        if cli_session or cli_endpoint:
            cli = ColabCli(log=log)
            if cli.installed and cli.authorized():
                if cli.stop(cli_session, endpoint=cli_endpoint, verify_sec=verify_sec, poll_sec=poll_sec):
                    try:
                        if SESSION_MARKER.is_file():
                            recorded = SESSION_MARKER.read_text(encoding="utf-8").strip()
                            if not cli_session or recorded == cli_session:
                                SESSION_MARKER.unlink(missing_ok=True)
                    except OSError:
                        pass
                    return True
        cli_ok = release_recorded_cli_session(log=log)
        if cli_ok:
            return True
    if not control_url or not control_token:
        log("[colab] 没有控制通道地址/令牌，无法远程停机：请到 Colab 页面手动「断开连接并删除运行时」")
        return False
    for attempt in range(1, attempts + 1):
        try:
            log(f"[colab] 第 {attempt} 次下发停机：{_post_shutdown(control_url, control_token)}")
        except Exception as e:
            # 异常时不可仅凭 1 次 /health 失败即判释放，必须同样经历连续 2 次防抖核验
            log(f"[colab] 下发停机异常（{e}），进入连续两次健康检查核实")
        deadline = time.time() + verify_sec
        gone = 0
        while time.time() < deadline:
            time.sleep(poll_sec)
            h = _health(control_url, control_token)
            if h is None:
                gone += 1
                if gone >= 2:  # 连续两次连不上才算，避免隧道抖一下就误判
                    log("[colab] 已确认 Colab 运行时释放，停止计费")
                    return True
                continue
            gone = 0
            if h.get("shutdown_error"):
                log(f"[colab] runtime.unassign() 失败：{h['shutdown_error']}，重试")
                break
    log("[colab] !!! 没能确认 Colab 已停机，可能仍在计费：请立即到 Colab 页面手动「断开连接并删除运行时」")
    return False
