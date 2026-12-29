"""云端商业高精度多语种对口型适配器（v6.2.0）：
当本地 Colab/ComfyUI GPU 未开机或出海译制需要 4K 商业级精准口型时，自动对接云端对口型引擎：
1) Sync Labs (sync-3 / lipsync-2)；
2) Kling LipSync；
3) 通用兼容 HTTP 对口型网关（custom_http）。
所有出站请求均经过 SSRF 校验，支持轮询超时保护与 MP4 产物落盘校验。
"""
from __future__ import annotations

import base64
import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Any

from filmkit.serve.security import validate_outbound_url


def resolve_cloud_lipsync_config(settings: dict[str, Any] | None = None) -> dict[str, str] | None:
    """从系统设置或环境变量解析云端商业对口型配置；未配置 API Key 时返回 None。"""
    st = settings or {}
    provider = str(st.get("lipsync_cloud_provider") or os.environ.get("FILMKIT_LIPSYNC_PROVIDER") or "").strip().lower()
    api_key = str(st.get("lipsync_cloud_api_key") or os.environ.get("FILMKIT_LIPSYNC_API_KEY") or "").strip()
    api_base = str(st.get("lipsync_cloud_api_base") or os.environ.get("FILMKIT_LIPSYNC_API_BASE") or "").strip()
    model = str(st.get("lipsync_cloud_model") or os.environ.get("FILMKIT_LIPSYNC_MODEL") or "").strip()
    if not api_key:
        return None
    if not provider:
        if "sync.so" in api_base.lower():
            provider = "sync_labs"
        elif "kling" in api_base.lower():
            provider = "kling_lipsync"
        else:
            provider = "sync_labs"
    if not api_base:
        if provider == "sync_labs":
            api_base = "https://api.sync.so/v2"
        elif provider == "kling_lipsync":
            api_base = "https://api.klingai.com/v1/videos/lip-sync"
        else:
            return None
    if not model:
        model = "sync-3" if provider == "sync_labs" else ("kling-lipsync-v2" if provider == "kling_lipsync" else "default")
    return {
        "provider": provider,
        "api_key": api_key,
        "api_base": api_base.rstrip("/"),
        "model": model,
    }


def _http_json(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, payload: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
    safe_url = validate_outbound_url(url)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    hdrs = dict(headers or {})
    if data is not None:
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(safe_url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _download_file(url: str, dst: Path, *, timeout: float = 120.0) -> Path:
    safe_url = validate_outbound_url(url)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".tmp")
    with urllib.request.urlopen(safe_url, timeout=timeout) as resp:
        tmp.write_bytes(resp.read())
    if not tmp.is_file() or tmp.stat().st_size < 1024:
        tmp.unlink(missing_ok=True)
        raise RuntimeError("云端对口型返回视频文件异常或为空")
    tmp.replace(dst)
    return dst


def run_cloud_lipsync(
    video_path: Path,
    audio_path: Path,
    out_path: Path,
    *,
    lang: str = "en",
    settings: dict[str, Any] | None = None,
    poll_interval: float = 3.0,
    timeout_sec: float = 300.0,
    http_json_fn=_http_json,
    download_fn=_download_file,
) -> dict[str, Any]:
    """调用云端商业对口型 API 对单个对白片段执行精准口型同步并落盘 MP4。"""
    cfg = resolve_cloud_lipsync_config(settings)
    if not cfg:
        raise RuntimeError("未配置云端对口型 API（请在设置中配置 lipsync_cloud_api_key 或开启本地 GPU 算力）")

    v_src = Path(video_path).resolve()
    a_src = Path(audio_path).resolve()
    if not v_src.is_file() or not a_src.is_file():
        raise FileNotFoundError("云端对口型源视频或目标配音文件不存在")

    v_b64 = base64.b64encode(v_src.read_bytes()).decode("ascii")
    a_b64 = base64.b64encode(a_src.read_bytes()).decode("ascii")
    provider = cfg["provider"]
    api_base = cfg["api_base"]
    model = cfg["model"]

    if provider == "sync_labs":
        hdrs = {"x-api-key": cfg["api_key"]}
        submit_url = f"{api_base}/generate"
        body = {
            "model": model,
            "input": [
                {"type": "video", "url": f"data:video/mp4;base64,{v_b64}"},
                {"type": "audio", "url": f"data:audio/wav;base64,{a_b64}"},
            ],
            "options": {"sync_mode": "cut_off", "language": lang},
        }
        created = http_json_fn(submit_url, method="POST", headers=hdrs, payload=body, timeout=60.0)
        job_id = str(created.get("id") or "")
        out_url = str(created.get("outputUrl") or created.get("output_url") or "")
        deadline = time.monotonic() + timeout_sec
        while not out_url:
            if not job_id:
                raise RuntimeError(f"Sync Labs 提交未返回任务 ID: {created}")
            if time.monotonic() > deadline:
                raise TimeoutError(f"Sync Labs 对口型任务超时: {job_id}")
            time.sleep(poll_interval)
            st_obj = http_json_fn(f"{api_base}/generate/{job_id}", method="GET", headers=hdrs, timeout=30.0)
            st_name = str(st_obj.get("status") or "").upper()
            if st_name in ("COMPLETED", "SUCCEEDED"):
                out_url = str(st_obj.get("outputUrl") or st_obj.get("output_url") or "")
                break
            if st_name in ("FAILED", "REJECTED", "CANCELED"):
                raise RuntimeError(f"Sync Labs 对口型失败: {st_obj.get('error') or st_name}")
    else:
        hdrs = {"Authorization": f"Bearer {cfg['api_key']}"}
        body = {
            "model": model,
            "language": lang,
            "video_base64": v_b64,
            "audio_base64": a_b64,
        }
        created = http_json_fn(api_base, method="POST", headers=hdrs, payload=body, timeout=60.0)
        out_url = str(
            created.get("output_url")
            or created.get("video_url")
            or (created.get("data") or {}).get("video_url")
            or ""
        )
        task_id = str(created.get("task_id") or created.get("id") or (created.get("data") or {}).get("task_id") or "")
        deadline = time.monotonic() + timeout_sec
        while not out_url:
            if not task_id:
                raise RuntimeError(f"云端对口型接口未返回结果或任务 ID: {created}")
            if time.monotonic() > deadline:
                raise TimeoutError(f"云端对口型任务超时: {task_id}")
            time.sleep(poll_interval)
            st_obj = http_json_fn(f"{api_base}/{task_id}", method="GET", headers=hdrs, timeout=30.0)
            data_node = st_obj.get("data") if isinstance(st_obj.get("data"), dict) else st_obj
            st_name = str(data_node.get("status") or data_node.get("task_status") or "").lower()
            if st_name in ("succeeded", "completed", "done"):
                out_url = str(data_node.get("output_url") or data_node.get("video_url") or "")
                break
            if st_name in ("failed", "error", "canceled"):
                raise RuntimeError(f"云端对口型失败: {data_node.get('error') or st_name}")

    saved = download_fn(out_url, Path(out_path))
    return {
        "provider": provider,
        "model": model,
        "output_path": str(saved),
        "size_bytes": saved.stat().st_size,
    }
