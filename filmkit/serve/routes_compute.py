"""按需云算力托管路由（/api/studio/compute/*）。"""
from __future__ import annotations

from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request

from filmkit.serve.studio_schemas import (
    ComputeBindReq,
    ComputeExtendReq,
    ComputeInstallModelsReq,
    ComputeStartReq,
    ComputeStopSessionReq,
)
from filmkit.serve.studio_store import StudioStore


def register_compute_routes(
    router: APIRouter,
    srv: Any,
    studio: StudioStore,
    require_admin_user: Callable[[Request], dict[str, Any]],
) -> None:
    @router.get("/compute/status")
    def get_compute_status():
        return {"compute": srv.compute.get_status()}

    @router.get("/compute/account")
    def get_compute_account(request: Request, refresh: bool = False):
        require_admin_user(request)
        st_cfg = studio.get_settings()
        return {
            "account": srv.compute.get_account_overview(force=bool(refresh)),
            "compute": srv.compute.get_status(),
            "config": {
                "compute_provider": st_cfg.get("compute_provider") or "auto",
                "compute_colab_gpus": st_cfg.get("compute_colab_gpus") or "G4,A100,H100",
                "compute_colab_high_mem": bool(st_cfg.get("compute_colab_high_mem", True)),
                "compute_colab_session": st_cfg.get("compute_colab_session") or "filmkit",
                "compute_models": st_cfg.get("compute_models") or "h3_bf16,h3_ref2va_bf16,seedvr2_fp16",
                "compute_auto_shutdown_min": int(st_cfg.get("compute_auto_shutdown_min") or 0),
                "compute_dual_worker": bool(st_cfg.get("compute_dual_worker", True)),
                "compute_gdrive_cache": bool(st_cfg.get("compute_gdrive_cache", True)),
                "compute_hourly_cu_rate": float(st_cfg.get("compute_hourly_cu_rate") or 12.0),
                "h3_precision": (st_cfg.get("h3_precision") or "bf16").strip().lower(),
                "h3_resolution": (st_cfg.get("h3_resolution") or "768p").strip().lower(),
                "h3_steps": max(12, min(30, int(st_cfg.get("h3_steps") or 24))),
            },
        }

    @router.post("/compute/sessions/stop")
    def stop_compute_session(request: Request, body: ComputeStopSessionReq):
        require_admin_user(request)
        try:
            return srv.compute.stop_cloud_session(name=body.name, endpoint=body.endpoint)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/start")
    def start_compute(request: Request, body: ComputeStartReq | None = None):
        require_admin_user(request)
        try:
            models = body.models if body else None
            gpus = body.gpus if body else None
            return {"compute": srv.compute.start(models=models, gpus=gpus)}
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/install-models")
    def install_compute_models(request: Request, body: ComputeInstallModelsReq):
        """在已启动的热卡上免重启按需补装权重（如剧情确认后补装 SeedVR2 7B FP16）。"""
        require_admin_user(request)
        try:
            return srv.compute.install_models(body.models)
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))

    @router.post("/compute/stop")
    def stop_compute(request: Request):
        require_admin_user(request)
        return {"compute": srv.compute.stop(reason="manual")}

    @router.post("/compute/check-gpu")
    def check_compute_gpu(request: Request):
        require_admin_user(request)
        return {"compute": srv.compute.trigger_gpu_check()}

    @router.post("/compute/extend")
    def extend_compute_idle(request: Request, body: ComputeExtendReq | None = None):
        require_admin_user(request)
        mins = max(1, min(240, int(body.minutes if body else 15)))
        return {"compute": srv.compute.extend_idle(minutes=mins)}

    @router.post("/compute/bind")
    def bind_compute_manual(request: Request, body: ComputeBindReq):
        from filmkit.serve.security import validate_outbound_url

        require_admin_user(request)
        try:
            validate_outbound_url(body.comfy_url)
            if body.control_url:
                validate_outbound_url(body.control_url)
            if body.tts_url:
                validate_outbound_url(body.tts_url)
            return {
                "compute": srv.compute.bind_manual(
                    body.comfy_url, body.control_url, body.control_token,
                    tts_url=body.tts_url, comfy_worker_urls=body.comfy_worker_urls,
                )
            }
        except (ValueError, RuntimeError) as e:
            raise HTTPException(status_code=400, detail=str(e))
