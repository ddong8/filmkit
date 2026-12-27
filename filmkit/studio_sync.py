"""命令行脚本出片后推到线上演播台并登记成剧集（所有渲染脚本共用这一步，不再各写一份 kubectl 片段）。

    from filmkit.studio_sync import push_film_to_studio
    push_film_to_studio(mp4, project_slug="golden_anniversary_divorce", episode_slug="full_3min",
                        title="完整微电影版（3 分钟）", project_name="离婚协议签在金婚前夜")

或命令行：python make_film.py studio-sync <mp4> --project <slug> --episode <slug> --title <标题>

做的事：kubectl cp 到 filmkit 容器的 films/<项目>_<剧集>/<项目>_<剧集>_final.mp4（内容没变就跳过上传）
→ 调容器内 /api/studio/films/register 登记（没有就建，已有就更新）→ 后台压 720P 在线观看版。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

from filmkit import video as vid

KUBECONFIG = Path(os.environ.get("FILMKIT_KUBECONFIG") or (Path.home() / ".kube" / "config-nas.yaml"))
NAMESPACE = "memento"
POD_ROOT = "/data/filmkit"


def _kubectl(*args: str, capture: bool = True, input_text: str | None = None) -> str:
    out = subprocess.run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", NAMESPACE, *args],
        check=True, capture_output=capture, text=True, input=input_text,
    )
    return (out.stdout or "").strip() if capture else ""


def filmkit_pod() -> str:
    pod = _kubectl("get", "pod", "-l", "app=filmkit", "--field-selector=status.phase=Running",
                   "-o", "jsonpath={.items[0].metadata.name}")
    if not pod:
        raise RuntimeError("集群里没有运行中的 filmkit pod")
    return pod


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _probe_duration(path: Path) -> float:
    try:
        ffprobe = vid.find_ffprobe(vid.find_ffmpeg(None))
        out = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, timeout=60)
        return float((json.loads(out.stdout or "{}").get("format") or {}).get("duration") or 0.0)
    except Exception:
        return 0.0


_REGISTER_PY = r'''
import json, os, sys, urllib.request
body = json.loads(sys.stdin.read())
req = urllib.request.Request(
    "http://127.0.0.1:" + os.environ.get("FILMKIT_SERVICE_PORT", "8765") + "/api/studio/films/register",
    data=json.dumps(body).encode(), method="POST",
    headers={"Content-Type": "application/json", "Authorization": "Bearer " + os.environ.get("FILMKIT_WEB_PASSWORD", "")},
)
print(urllib.request.urlopen(req, timeout=60).read().decode())
'''


def _stream_file_to_pod(pod: str, src: Path, dst: str) -> bool:
    """使用 stdin 原子流式写入到 Pod（内容 sha256 一致时跳过），参数经位置参数传递彻底杜绝 shell 注入。"""
    local_sha = _sha256(src)
    remote_sha = _kubectl(
        "exec", pod, "--",
        "sh", "-c", '[ -f "$1" ] && sha256sum "$1" | cut -d" " -f1 || true', "_", dst,
    )
    if remote_sha == local_sha:
        return False
    with open(src, "rb") as fh:
        subprocess.run(
            [
                "kubectl", "--kubeconfig", str(KUBECONFIG), "-n", NAMESPACE,
                "exec", "-i", pod, "--",
                "sh", "-c", 'cat > "$1.part" && mv -f "$1.part" "$1"', "_", dst,
            ],
            stdin=fh,
            check=True,
        )
    return True


def push_film_to_studio(
    local_mp4: str | Path,
    *,
    project_slug: str,
    episode_slug: str,
    title: str,
    project_name: str = "",
    aspect: str = "vertical",
    note: str = "",
    shots: list[dict] | None = None,
    characters: list[dict] | None = None,
) -> dict:
    src = Path(local_mp4).resolve()
    if not src.is_file() or src.stat().st_size < 20_000:
        raise FileNotFoundError(f"成片不存在或太小: {src}")
    name = f"{project_slug}_{episode_slug}"
    rel = f"films/{name}/{name}_final.mp4"
    dst = f"{POD_ROOT}/{rel}"
    pod = filmkit_pod()
    _kubectl("exec", pod, "--", "mkdir", "-p", f"{POD_ROOT}/films/{name}")
    if _stream_file_to_pod(pod, src, dst):
        print(f"[studio-sync] 上传 {src.name}（{src.stat().st_size // 1024 // 1024} MB）→ {rel}", flush=True)
    else:
        print(f"[studio-sync] 线上已是同一份成片，跳过上传：{rel}", flush=True)

    synced_shots: list[dict] = []
    if shots:
        _kubectl("exec", pod, "--", "mkdir", "-p", f"{POD_ROOT}/films/{name}/shots")
        uploaded_cnt = 0
        for i, sh in enumerate(shots, 1):
            item = {k: v for k, v in sh.items() if k != "local_clip"}
            clip_p = Path(sh["local_clip"]).resolve() if sh.get("local_clip") else None
            if clip_p and clip_p.is_file() and clip_p.stat().st_size > 4_096:
                shot_rel = f"films/{name}/shots/shot_{int(sh.get('idx') or i):02d}.mp4"
                if _stream_file_to_pod(pod, clip_p, f"{POD_ROOT}/{shot_rel}"):
                    uploaded_cnt += 1
                item["clip_rel_path"] = shot_rel
                if not item.get("duration"):
                    item["duration"] = round(_probe_duration(clip_p), 2)
            synced_shots.append(item)
        print(f"[studio-sync] 已同步 {len(synced_shots)} 条独立分镜元数据（本次增量上传 {uploaded_cnt} 条分镜片段）", flush=True)

    payload = {
        "project_slug": project_slug, "episode_slug": episode_slug, "title": title, "rel_path": rel,
        "duration": _probe_duration(src), "aspect": aspect, "project_name": project_name,
        "note": note or src.name,
        "shots": synced_shots,
        "characters": list(characters or []),
    }
    res = json.loads(_kubectl("exec", "-i", pod, "--", "python3", "-c", _REGISTER_PY, input_text=json.dumps(payload)))
    ep = res.get("episode") or {}
    sc_txt = f"，已拆入 {res.get('shot_count')} 镜" if res.get("shot_count") else ""
    cdn_txt = "，公网 R2 CDN 后台同步中" if res.get("cdn_sync_scheduled") else ""
    print(f"[studio-sync] 已登记到演播台：{(res.get('project') or {}).get('name')} / {ep.get('title')}"
          f"（{'新建' if res.get('created') else '更新'}，剧集 {ep.get('id')}{sc_txt}），在线观看版后台生成中{cdn_txt}", flush=True)
    return res
