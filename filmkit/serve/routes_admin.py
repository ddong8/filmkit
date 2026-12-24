"""企业级管理子路由：
1) 多租户用户与角色管理（admin / editor / viewer，仅 admin 可写）
2) 自适应 HLS 2 秒分片视频流与 S3/MinIO CDN 一键同步/探测
3) 常驻独立 GPU 集群池登记、并发探活与一键远端节点部署脚本输出
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field

from filmkit import video as vid
from filmkit.serve import gpu_pool, media_cdn


class UserCreateReq(BaseModel):
    username: str
    password: str
    display_name: str = ""
    role: str = "editor"
    tenant_id: str = "default"


class UserPatchReq(BaseModel):
    display_name: str | None = None
    role: str | None = None
    tenant_id: str | None = None
    active: bool | None = None
    password: str | None = None


class GpuNodeCreateReq(BaseModel):
    name: str
    comfy_url: str
    control_url: str = ""
    control_token: str = ""
    ssh_host: str = ""
    ssh_port: int = 22
    ssh_user: str = "root"
    capabilities: list[str] = Field(default_factory=lambda: ["h3", "seedvr2"])
    gpu_model: str = ""
    vram_gb: float = 0.0
    max_concurrency: int = 1
    priority: int = 100
    enabled: bool = True


class GpuNodePatchReq(BaseModel):
    name: str | None = None
    comfy_url: str | None = None
    control_url: str | None = None
    control_token: str | None = None
    ssh_host: str | None = None
    ssh_port: int | None = None
    ssh_user: str | None = None
    capabilities: list[str] | None = None
    gpu_model: str | None = None
    vram_gb: float | None = None
    max_concurrency: int | None = None
    priority: int | None = None
    enabled: bool | None = None


_SAFE_HLS_NAME = re.compile(r"^(?:master\.m3u8|index\.m3u8|seg_(?:[0-9a-f]{6,16}_)?\d{3,5}\.ts)$")


def _require_admin(request: Request) -> dict[str, Any]:
    user = getattr(request.state, "user", None)
    if not isinstance(user, dict) or str(user.get("role") or "") != "admin":
        raise HTTPException(status_code=403, detail="仅管理员可执行该操作")
    return user


def register_admin_routes(router: APIRouter, srv: Any, studio: Any) -> None:
    """挂载多租户用户管理、HLS/CDN 加速与常驻 GPU 集群池路由。"""

    # ---------- Multi-Tenant Users ----------
    @router.get("/users")
    def list_users(request: Request):
        _require_admin(request)
        return {"users": studio.list_users()}

    @router.post("/users", status_code=201)
    def create_user(request: Request, body: UserCreateReq):
        _require_admin(request)
        try:
            u = studio.create_user(
                body.username, body.password,
                display_name=body.display_name, role=body.role, tenant_id=body.tenant_id,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"user": u}

    @router.patch("/users/{uid}")
    def patch_user(request: Request, uid: str, body: UserPatchReq):
        _require_admin(request)
        try:
            u = studio.update_user(uid, **body.model_dump())
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not u:
            raise HTTPException(status_code=404, detail="用户不存在")
        return {"user": u}

    @router.delete("/users/{uid}")
    def delete_user(request: Request, uid: str):
        _require_admin(request)
        if not studio.delete_user(uid):
            raise HTTPException(status_code=404, detail="用户不存在")
        return {"ok": True}

    # ---------- Adaptive HLS & S3/MinIO CDN ----------
    @router.get("/episodes/{eid}/hls/{asset_name}")
    def serve_episode_hls(eid: str, asset_name: str):
        """输出自适应 2 秒 HLS 分片（master.m3u8 / index.m3u8 / seg_*.ts），首次访问自动按源文件指纹生成并缓存。"""
        from filmkit.publish.packager import resolve_episode_video

        if not _SAFE_HLS_NAME.match(asset_name):
            raise HTTPException(status_code=400, detail="非法 HLS 文件名")
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")

        slug = f"{proj['slug']}_{ep['slug']}"
        film_dir = (srv.root / "films" / slug).resolve()
        # 若已配置公网 CDN 且已完成同步，直接 302 边缘加速分发（彻底绕过单节点 NAS 带宽）
        cdn_manifest_p = film_dir / "_cdn_manifest.json"
        if cdn_manifest_p.is_file():
            try:
                man = json.loads(cdn_manifest_p.read_text(encoding="utf-8"))
                pub = str(man.get("public_base_url") or "").strip().rstrip("/")
                if pub and man.get("prefix"):
                    target_url = f"{pub}/{man['prefix']}/{slug}/hls/{asset_name}"
                    return RedirectResponse(url=target_url, status_code=302)
            except Exception:
                pass

        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        src = resolve_episode_video(srv.root, proj, ep, last_task)
        if not src or not src.is_file():
            raise HTTPException(status_code=404, detail="该剧集尚未生成成片，无法打包 HLS 流")

        hls_dir = film_dir / "_hls"
        ff = vid.find_ffmpeg(None)
        media_cdn.ensure_hls_stream(ff, src, hls_dir)
        target = hls_dir / asset_name
        if not target.is_file():
            raise HTTPException(status_code=404, detail="HLS 分片不存在")
        ctype = "application/vnd.apple.mpegurl" if asset_name.endswith(".m3u8") else "video/mp2t"
        cache_hdr = "public, max-age=31536000, immutable" if asset_name.endswith(".ts") else "public, max-age=15"
        return FileResponse(str(target), media_type=ctype, headers={"Cache-Control": cache_hdr})

    @router.post("/cdn/probe")
    def probe_cdn_storage(request: Request):
        _require_admin(request)
        st = studio.get_settings()
        try:
            cfg = media_cdn.S3Config.from_settings(st)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        if cfg is None:
            raise HTTPException(status_code=400, detail="请先填写 S3/MinIO 端点、Bucket、Access Key 与 Secret Key")
        ok, msg = media_cdn.s3_head_bucket(cfg)
        return {"ok": ok, "detail": msg, "endpoint": cfg.endpoint, "bucket": cfg.bucket, "prefix": cfg.prefix}

    @router.post("/episodes/{eid}/cdn-sync")
    def sync_episode_cdn(eid: str):
        """将剧集成片 + 2 秒 HLS 分片一键推送到 MinIO/S3 CDN，返回边缘加速链接。"""
        from filmkit.publish.packager import resolve_episode_video

        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        last_task = srv.store.get(ep["last_task_id"]) if ep.get("last_task_id") else None
        src = resolve_episode_video(srv.root, proj, ep, last_task)
        if not src or not src.is_file():
            raise HTTPException(status_code=400, detail="该剧集尚未渲染出成片，请先合成或秒级快封")
        try:
            man = media_cdn.sync_episode_to_cdn(srv.root, proj, ep, src, studio.get_settings())
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"ok": True, "manifest": man}

    @router.get("/episodes/{eid}/cdn-status")
    def get_episode_cdn_status(eid: str):
        ep = studio.get_episode(eid)
        if not ep:
            raise HTTPException(status_code=404, detail="剧集不存在")
        proj = studio.get_project(ep["project_id"])
        if not proj:
            raise HTTPException(status_code=404, detail="项目不存在")
        slug = f"{proj['slug']}_{ep['slug']}"
        film_dir = (srv.root / "films" / slug).resolve()
        man_p = film_dir / "_cdn_manifest.json"
        manifest = None
        if man_p.is_file():
            try:
                manifest = json.loads(man_p.read_text(encoding="utf-8"))
            except Exception:
                manifest = None
        return {
            "hls_ready": (film_dir / "_hls" / "master.m3u8").is_file(),
            "hls_url": f"/api/studio/episodes/{eid}/hls/master.m3u8",
            "cdn_synced": manifest is not None,
            "manifest": manifest,
        }

    # ---------- Permanent GPU Cluster Pool ----------
    @router.get("/gpu-nodes")
    def list_gpu_nodes(request: Request):
        _require_admin(request)
        mon = getattr(srv, "gpu_monitor", None)
        return {
            "nodes": studio.list_gpu_nodes(enabled_only=False, mask_token=True),
            "monitor": mon.status() if mon else None,
        }

    @router.post("/gpu-nodes", status_code=201)
    def create_gpu_node(request: Request, body: GpuNodeCreateReq):
        _require_admin(request)
        try:
            node = studio.create_gpu_node(**body.model_dump())
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
        node["control_token"] = ""
        return {"node": node}

    @router.patch("/gpu-nodes/{nid}")
    def patch_gpu_node(request: Request, nid: str, body: GpuNodePatchReq):
        _require_admin(request)
        node = studio.update_gpu_node(nid, **body.model_dump())
        if not node:
            raise HTTPException(status_code=404, detail="GPU 节点不存在")
        node["control_token"] = ""
        return {"node": node}

    @router.delete("/gpu-nodes/{nid}")
    def delete_gpu_node(request: Request, nid: str):
        _require_admin(request)
        if not studio.delete_gpu_node(nid):
            raise HTTPException(status_code=404, detail="GPU 节点不存在")
        return {"ok": True}

    @router.post("/gpu-nodes/probe")
    def probe_gpu_nodes(request: Request):
        _require_admin(request)
        nodes = gpu_pool.probe_all_gpu_nodes(studio)
        online_cnt = sum(1 for n in nodes if n.get("status") == "online")
        return {"nodes": nodes, "online_count": online_cnt, "total_count": len(nodes)}

    @router.get("/gpu-nodes/bootstrap-script")
    def get_gpu_bootstrap_script():
        script_path = Path(__file__).resolve().parent.parent.parent / "scripts" / "setup_permanent_gpu.sh"
        if not script_path.is_file():
            raise HTTPException(status_code=404, detail="未找到常驻 GPU 节点初始化脚本")
        return PlainTextResponse(script_path.read_text(encoding="utf-8"), media_type="text/x-shellscript")
