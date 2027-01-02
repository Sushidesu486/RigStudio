"""FastAPI interface for RigStudio."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
from typing import Annotated
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from cfd_engine.assembly_validation import collision_kernel_status, validate_manifest
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.runner import SimulationRunner, is_demo_mode, openfoam_cpuset, openfoam_memory_limit
from cfd_engine.schemas import SimulationRequest, SimulationResult, TaskAccepted, TaskStatus

from .agent_snapshot import AgentDesign, build_snapshot, load_current, render_svg, save_current
from .auth import Principal, auth_mode, require_write_auth
from .task_store import store
from .tasks import execute_simulation, run_simulation

app = FastAPI(title="RigStudio API", version="0.2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
# Keep at most one local OpenFOAM simulation running concurrently to protect
# 62 GiB / 0-swap hosts from overlapping memory spikes.
_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rigstudio")


def _request_dict(request: SimulationRequest) -> dict:
    return request.model_dump()


def _enqueue(task_id: str, request_data: dict) -> None:
    if os.getenv("THERMOITX_USE_CELERY", "0") == "1":
        run_simulation.apply_async(args=[request_data], task_id=task_id)
    else:
        _executor.submit(execute_simulation, task_id, request_data)


def _safe_validate_assembly(request: SimulationRequest) -> dict:
    try:
        return validate_manifest(GeometryBuilder(request).manifest())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc


@app.on_event("startup")
def recover_incomplete_tasks() -> None:
    for task in store.recoverable():
        task_id = task["task_id"]
        request_data = task["request"]
        data_dir = Path(os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
        shutil.rmtree(data_dir / task_id, ignore_errors=True)
        store.update(task_id, status="queued", stage="recovered", progress=0, message="Recovered after restart", error=None)
        try:
            _enqueue(task_id, request_data)
        except Exception as exc:
            store.update(task_id, status="failed", stage="queue", progress=100, message="Recovery failed", error=str(exc))


@app.get("/api/health")
def health() -> dict:
    kernel = collision_kernel_status()
    demo = is_demo_mode()
    openfoam_ready = SimulationRunner._openfoam_available()
    degraded = (kernel["strict_smlib"] and not kernel["smlib_ready"]) or (not demo and not openfoam_ready)
    return {
        "status": "degraded" if degraded else "ok",
        "service": "rigstudio",
        "mode": "celery" if os.getenv("THERMOITX_USE_CELERY", "0") == "1" else "local-thread",
        "demo_mode": demo,
        "mesh_mode": os.getenv("THERMOITX_MESH_MODE", "block").lower(),
        "collision_kernel": kernel["active_kernel"],
        "requested_collision_kernel": kernel["requested_kernel"],
        "smlib_ready": kernel["smlib_ready"],
        "openfoam_ready": openfoam_ready,
        "openfoam_memory_limit": openfoam_memory_limit() or None,
        "openfoam_cpuset": openfoam_cpuset() or None,
        "max_concurrent_solves": 1,
        "auth_mode": auth_mode(),
    }


@app.get("/api/geometry/preview")
def geometry_preview() -> dict:
    request = SimulationRequest()
    manifest = GeometryBuilder(request).manifest()
    return {"components": manifest.as_dict(), "units": "mm"}


@app.get("/api/agent/capabilities")
def agent_capabilities() -> dict:
    """Return the small, stable interface an agent needs to inspect a scene."""
    return {
        "schema_version": "rigstudio.agent/v1",
        "coordinate_system": {"units": "mm", "origin": "case lower-front-left", "axes": {"x": "length", "y": "depth", "z": "height"}},
        "auth": {"mode": auth_mode(), "issuer": "https://auth.shouss.top", "write_endpoints": ["PUT /api/agent/current", "POST /api/simulations"]},
        "endpoints": {
            "current_context": {"method": "GET", "path": "/api/agent/current"},
            "sync_current": {"method": "PUT", "path": "/api/agent/current"},
            "current_render": {"method": "GET", "path": "/api/agent/current/render.svg", "media_type": "image/svg+xml"},
            "preview_context": {"method": "POST", "path": "/api/agent/preview"},
            "preview_render": {"method": "POST", "path": "/api/agent/render.svg", "media_type": "image/svg+xml"},
            "assembly_check": {"method": "POST", "path": "/api/agent/assembly", "media_type": "application/json"},
            "current_assembly": {"method": "GET", "path": "/api/agent/current/assembly", "media_type": "application/json"},
        },
        "units": {"design_length": "mm", "field_length": "m", "temperature": "C", "power": "W", "speed": "m/s", "angle": "deg"},
    }


@app.get("/api/agent/current")
def agent_current() -> dict:
    try:
        return build_snapshot(load_current(), "current", "/api/agent/current/render.svg").model_dump(mode="json")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc


_WRITE_AUTH = Depends(require_write_auth("rigstudio:write"))
_SIMULATE_AUTH = Depends(require_write_auth("rigstudio:simulate"))


@app.put("/api/agent/current")
def agent_update_current(
    design: AgentDesign,
    _principal: Annotated[Principal, _WRITE_AUTH],
) -> dict:
    save_current(design)
    try:
        return build_snapshot(design, "current", "/api/agent/current/render.svg").model_dump(mode="json")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc


@app.get("/api/agent/current/render.svg")
def agent_current_render() -> Response:
    try:
        svg = render_svg(load_current())
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc
    return Response(content=svg, media_type="image/svg+xml", headers={"cache-control": "no-store"})


@app.post("/api/agent/preview")
def agent_preview(design: AgentDesign) -> dict:
    try:
        return build_snapshot(design, "preview", "/api/agent/render.svg").model_dump(mode="json")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc


@app.post("/api/agent/render.svg")
def agent_render(design: AgentDesign) -> Response:
    try:
        svg = render_svg(design)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc
    return Response(content=svg, media_type="image/svg+xml", headers={"cache-control": "no-store"})


@app.post("/api/agent/assembly")
def agent_assembly(design: AgentDesign) -> dict:
    """Run the collision kernel without opening a browser or starting CFD."""
    return _safe_validate_assembly(design.request)


@app.get("/api/agent/current/assembly")
def agent_current_assembly() -> dict:
    return _safe_validate_assembly(load_current().request)


@app.post("/api/simulations", response_model=TaskAccepted, status_code=202)
def create_simulation(
    request: SimulationRequest,
    background_tasks: BackgroundTasks,
    _principal: Annotated[Principal, _SIMULATE_AUTH],
) -> TaskAccepted:
    assembly = _safe_validate_assembly(request)
    if not assembly["valid"]:
        raise HTTPException(status_code=422, detail={"message": "Assembly has collisions or insufficient clearance", "assembly": assembly})
    task_id = str(uuid.uuid4())
    request_data = _request_dict(request)
    store.put(task_id, {"task_id": task_id, "status": "queued", "stage": "queued", "progress": 0, "message": "Queued", "residuals": [], "request": request_data})
    try:
        _enqueue(task_id, request_data)
    except Exception as exc:
        store.update(task_id, status="failed", stage="queue", progress=100, message="Queue unavailable", error=str(exc))
        raise HTTPException(status_code=503, detail="Task queue unavailable") from exc
    return TaskAccepted(task_id=task_id)


@app.get("/api/tasks/{task_id}", response_model=TaskStatus)
def task_status(task_id: str) -> TaskStatus:
    payload = store.get(task_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskStatus.model_validate(payload)


@app.get("/api/tasks/{task_id}/results", response_model=SimulationResult)
def task_results(task_id: str) -> SimulationResult:
    payload = store.get(task_id)
    if payload is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if payload.get("status") != "succeeded" or not payload.get("result"):
        raise HTTPException(status_code=409, detail="Simulation has not completed")
    return SimulationResult.model_validate(payload["result"])
