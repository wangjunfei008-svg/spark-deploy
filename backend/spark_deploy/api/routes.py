"""FastAPI REST & WebSocket routers for SparkDeploy."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from spark_deploy.config import PathPolicyError
from spark_deploy.core.deployer import DeployConflictError
from spark_deploy.core.runtime import get_runtime
from spark_deploy.models.schemas import (
    BackupCreateRequest,
    BenchmarkRequest,
    DeployRequest,
    MockFaultRequest,
    RestoreRequest,
)
from spark_deploy.presets.catalog import get_presets

router = APIRouter(prefix="/api")


class ServiceStartBody(BaseModel):
    stop_conflicting: bool = False
    force_concurrent: bool = False


@router.get("/health")
def health() -> dict[str, Any]:
    rt = get_runtime()
    provider = rt.providers.get_provider()
    return {
        "status": "ok",
        "version": "0.1.0",
        "provider_mode": provider.mode,
        "configured_mode": rt.config.settings.provider_mode,
        "lan_access": True,
        "passwordless": not rt.config.settings.lan_pin_enabled,
    }


@router.get("/hardware")
def get_hardware() -> dict[str, Any]:
    rt = get_runtime()
    profile = rt.profiler.inspect(allocated_services=rt.deployer.get_allocated_map())
    return profile.model_dump()


@router.get("/telemetry/history")
def get_telemetry_history() -> dict[str, Any]:
    rt = get_runtime()
    return rt.telemetry.sample_and_get(allocated_services=rt.deployer.get_allocated_map())


@router.post("/hardware/drop-caches")
def drop_caches() -> dict[str, Any]:
    rt = get_runtime()
    ok, msg = rt.providers.get_provider().drop_page_caches()
    profile = rt.profiler.inspect(allocated_services=rt.deployer.get_allocated_map())
    return {"ok": ok, "message": msg, "memory": profile.memory.model_dump()}


@router.get("/presets")
def list_presets() -> list[dict[str, Any]]:
    rt = get_runtime()
    profile = rt.profiler.inspect(allocated_services=rt.deployer.get_allocated_map())
    return [p.model_dump() for p in get_presets(rt.config, profile)]


@router.post("/deploy/check")
def check_deploy_conflict(req: DeployRequest) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.deployer.check_conflict(req)
        return res.model_dump()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/deploy")
def deploy_stack(req: DeployRequest) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.deployer.deploy(req)
        return {
            "ok": res["ok"],
            "service": res["service"].model_dump(),
            "stopped_services": res["stopped_services"],
            "compose_yaml": res["compose_yaml"],
            "logs": res["logs"],
        }
    except DeployConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={
                "error": "uma_conflict",
                "conflict": exc.conflict.model_dump(),
            },
        ) from exc
    except PathPolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/services")
def list_services() -> list[dict[str, Any]]:
    rt = get_runtime()
    return [s.model_dump() for s in rt.deployer.list_services()]


@router.post("/services/{service_id}/start")
def start_service(service_id: str, body: ServiceStartBody | None = None) -> dict[str, Any]:
    rt = get_runtime()
    opts = body or ServiceStartBody()
    try:
        res = rt.deployer.start_service(
            service_id,
            stop_conflicting=opts.stop_conflicting,
            force_concurrent=opts.force_concurrent,
        )
        return {
            "ok": res["ok"],
            "service": res["service"].model_dump(),
            "stopped_services": res["stopped_services"],
            "logs": res["logs"],
        }
    except DeployConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail={"error": "uma_conflict", "conflict": exc.conflict.model_dump()},
        ) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/services/{service_id}/stop")
def stop_service(service_id: str) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.deployer.stop_service(service_id)
        return {"ok": res["ok"], "service": res["service"].model_dump(), "logs": res["logs"]}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/services/{service_id}/restart")
def restart_service(service_id: str) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.deployer.restart_service(service_id)
        return {"ok": res["ok"], "service": res["service"].model_dump(), "logs": res["logs"]}
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/services/{service_id}/uninstall")
def uninstall_service(service_id: str) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.deployer.uninstall_service(service_id)
        return {"ok": res["ok"], "service": res["service"].model_dump(), "logs": res["logs"]}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/services/{service_id}/logs")
def get_service_logs(service_id: str, tail: int = 100) -> dict[str, Any]:
    rt = get_runtime()
    try:
        lines = rt.deployer.get_logs(service_id, tail=tail)
        return {"service_id": service_id, "lines": lines}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/services/{service_id}/compose")
def get_service_compose(service_id: str) -> dict[str, Any]:
    rt = get_runtime()
    try:
        svc = rt.deployer.get_service(service_id)
        if not svc.compose_path or not Path(svc.compose_path).exists():
            return {"service_id": service_id, "exists": False, "yaml": ""}
        return {
            "service_id": service_id,
            "exists": True,
            "path": svc.compose_path,
            "yaml": Path(svc.compose_path).read_text(encoding="utf-8"),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.websocket("/ws/logs/{service_id}")
async def ws_service_logs(websocket: WebSocket, service_id: str) -> None:
    await websocket.accept()
    rt = get_runtime()
    sent_count = 0
    try:
        while True:
            try:
                lines = rt.deployer.get_logs(service_id, tail=200)
            except KeyError:
                await websocket.send_json({"error": f"Unknown service: {service_id}"})
                break
            if len(lines) > sent_count:
                await websocket.send_json({"lines": lines[sent_count:]})
                sent_count = len(lines)
            elif sent_count == 0:
                await websocket.send_json({"lines": lines})
                sent_count = len(lines)
            await asyncio.sleep(1.0)
    except WebSocketDisconnect:
        return


@router.get("/doctor")
def run_doctor() -> dict[str, Any]:
    rt = get_runtime()
    report = rt.doctor.run_diagnostics(allocated_services=rt.deployer.get_allocated_map())
    return report.model_dump()


@router.post("/benchmark")
def run_benchmark(req: BenchmarkRequest) -> dict[str, Any]:
    rt = get_runtime()
    try:
        svc = rt.deployer.get_service(req.service_id)
        res = rt.benchmark.run_vllm_benchmark(req, svc)
        return res.model_dump()
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"压测请求失败: {exc}") from exc


@router.get("/benchmarks/history")
def list_benchmark_history() -> list[dict[str, Any]]:
    rt = get_runtime()
    return [b.model_dump() for b in rt.benchmark.list_history()]


@router.delete("/benchmarks/{bench_id}")
def delete_benchmark_history(bench_id: str) -> dict[str, Any]:
    rt = get_runtime()
    deleted = rt.benchmark.delete_history(bench_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到压测记录: {bench_id}")
    return {"ok": True, "deleted": bench_id}


@router.get("/models")
def list_local_models() -> dict[str, Any]:
    rt = get_runtime()
    return rt.models.scan_models(allocated_services=rt.deployer.get_allocated_map())


@router.delete("/models/{item_id}")
def delete_local_model(item_id: str) -> dict[str, Any]:
    rt = get_runtime()
    try:
        return rt.models.delete_model(item_id)
    except (KeyError, FileNotFoundError, PathPolicyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/recipes")
def list_community_recipes() -> dict[str, Any]:
    rt = get_runtime()
    return rt.registry.list_recipes()


@router.post("/recipes/sync")
def sync_community_recipes(allow_network: bool = True) -> dict[str, Any]:
    rt = get_runtime()
    return rt.registry.sync(allow_network=allow_network)


@router.api_route("/engine/v1/{subpath:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def openai_gateway_passthrough(subpath: str, request: Request) -> Response:
    """Stable OpenAI-compatible gateway (/api/engine/v1/*) routing to whichever vLLM instance is active."""
    rt = get_runtime()
    svc = rt.deployer.get_service("vllm")
    if svc.status != "running":
        raise HTTPException(
            status_code=503,
            detail="当前没有正在运行的 vLLM 推理服务，请先在 SparkDeploy 中启动 [A] 大模型推理栈。",
        )

    model_id = str(svc.config.get("model_id", "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"))
    provider = rt.providers.get_provider()

    if provider.mode == "mock":
        import json as _json
        import time as _time

        clean = subpath.strip("/")
        if clean == "models":
            body = {
                "object": "list",
                "data": [
                    {
                        "id": model_id,
                        "object": "model",
                        "created": int(_time.time()),
                        "owned_by": "spark-deploy-gateway",
                    }
                ],
            }
            return Response(content=_json.dumps(body), media_type="application/json")
        if clean == "chat/completions":
            body = {
                "id": f"chatcmpl-spark-{int(_time.time())}",
                "object": "chat.completion",
                "created": int(_time.time()),
                "model": model_id,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": f"[SparkDeploy Gateway Mock] Connected to active model `{model_id}` via fixed endpoint `/api/engine/v1`.",
                        },
                        "finish_reason": "stop",
                    }
                ],
            }
            return Response(content=_json.dumps(body), media_type="application/json")
        return Response(
            content=_json.dumps({"status": "ok", "gateway": "/api/engine/v1", "active_model": model_id}),
            media_type="application/json",
        )

    vllm_port = svc.ports.get("vllm", 8000)
    target_url = f"http://127.0.0.1:{vllm_port}/v1/{subpath.lstrip('/')}"
    if request.url.query:
        target_url = f"{target_url}?{request.url.query}"

    req_body = await request.body()
    fwd_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in ("host", "content-length", "connection")
    }
    try:
        async with httpx.AsyncClient(timeout=120.0) as client:
            upstream = await client.request(
                method=request.method,
                url=target_url,
                headers=fwd_headers,
                content=req_body,
            )
        return Response(
            content=upstream.content,
            status_code=upstream.status_code,
            media_type=upstream.headers.get("content-type", "application/json"),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"转发至 vLLM ({target_url}) 失败: {exc}") from exc


@router.get("/backups")
def list_backups() -> list[dict[str, Any]]:
    rt = get_runtime()
    return [b.model_dump() for b in rt.backup.list_backups()]


@router.post("/backups")
def create_backup(req: BackupCreateRequest) -> dict[str, Any]:
    rt = get_runtime()
    try:
        rec = rt.backup.create_backup(req)
        return rec.model_dump()
    except (PathPolicyError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/backups/restore")
def restore_backup(req: RestoreRequest) -> dict[str, Any]:
    rt = get_runtime()
    try:
        res = rt.backup.restore_backup(req)
        return res.model_dump()
    except (KeyError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/backups/{backup_id}")
def delete_backup(backup_id: str) -> dict[str, Any]:
    rt = get_runtime()
    deleted = rt.backup.delete_backup(backup_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"未找到备份: {backup_id}")
    return {"ok": True, "deleted": backup_id}


@router.get("/settings")
def get_settings() -> dict[str, Any]:
    rt = get_runtime()
    return {
        "settings": rt.config.settings.model_dump(),
        "effective_provider_mode": rt.providers.get_provider().mode,
        "allowed_mount_roots": [str(p) for p in rt.config.allowed_mount_roots()],
    }


@router.patch("/settings")
def update_settings(patch: dict[str, Any]) -> dict[str, Any]:
    rt = get_runtime()
    try:
        updated = rt.config.update_settings(patch)
        return {
            "settings": updated.model_dump(),
            "effective_provider_mode": rt.providers.get_provider().mode,
        }
    except (PathPolicyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/mock/faults")
def get_mock_faults() -> dict[str, Any]:
    rt = get_runtime()
    return {
        "effective_provider_mode": rt.providers.get_provider().mode,
        "faults": dict(rt.providers.mock_provider.faults),
    }


@router.post("/mock/faults")
def set_mock_faults(req: MockFaultRequest) -> dict[str, Any]:
    rt = get_runtime()
    faults = rt.providers.mock_provider.set_faults(req)
    return {"ok": True, "faults": faults}
