"""FastAPI interface for ThermoITX."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware

from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.schemas import SimulationRequest, SimulationResult, TaskAccepted, TaskStatus

from .task_store import store
from .tasks import execute_simulation, run_simulation
from .agent_snapshot import AgentDesign, build_snapshot, load_current, render_svg, save_current
from cfd_engine.assembly_validation import validate_manifest

app = FastAPI(title="ThermoITX API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="thermoitx")


def _request_dict(request: SimulationRequest) -> dict:
    return request.model_dump()


def _enqueue(task_id: str, request_data: dict) -> None:
    if os.getenv("THERMOITX_USE_CELERY", "0") == "1":
        run_simulation.apply_async(args=[request_data], task_id=task_id)
    else:
        _executor.submit(execute_simulation, task_id, request_data)


@app.on_event("startup")
def recover_incomplete_tasks() -> None:
    for task in store.recoverable():
        task_id = task["task_id"]
        request_data = task["request"]
        data_dir = Path(os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
        shutil.rmtree(data_dir / task_id, ignore_errors=True)
        store.update(task_id, status="queued", progress=0, message="Recovered after restart", error=None)
        try:
            _enqueue(task_id, request_data)
        except Exception as exc:
            store.update(task_id, status="failed", progress=100, message="Recovery failed", error=str(exc))


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "celery" if os.getenv("THERMOITX_USE_CELERY", "0") == "1" else "local-thread"}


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
    return build_snapshot(load_current(), "current", "/api/agent/current/render.svg").model_dump(mode="json")


@app.put("/api/agent/current")
def agent_update_current(design: AgentDesign) -> dict:
    save_current(design)
    return build_snapshot(design, "current", "/api/agent/current/render.svg").model_dump(mode="json")


@app.get("/api/agent/current/render.svg")
def agent_current_render() -> Response:
    return Response(content=render_svg(load_current()), media_type="image/svg+xml", headers={"cache-control": "no-store"})


@app.post("/api/agent/preview")
def agent_preview(design: AgentDesign) -> dict:
    return build_snapshot(design, "preview", "/api/agent/render.svg").model_dump(mode="json")


@app.post("/api/agent/render.svg")
def agent_render(design: AgentDesign) -> Response:
    return Response(content=render_svg(design), media_type="image/svg+xml", headers={"cache-control": "no-store"})


@app.post("/api/agent/assembly")
def agent_assembly(design: AgentDesign) -> dict:
    """Run the collision kernel without opening a browser or starting CFD."""
    return validate_manifest(GeometryBuilder(design.request).manifest())


@app.get("/api/agent/current/assembly")
def agent_current_assembly() -> dict:
    return validate_manifest(GeometryBuilder(load_current().request).manifest())


@app.post("/api/simulations", response_model=TaskAccepted, status_code=202)
def create_simulation(request: SimulationRequest, background_tasks: BackgroundTasks) -> TaskAccepted:
    assembly = validate_manifest(GeometryBuilder(request).manifest())
    if not assembly["valid"]:
        raise HTTPException(status_code=422, detail={"message": "Assembly has collisions or insufficient clearance", "assembly": assembly})
    task_id = str(uuid.uuid4())
    request_data = _request_dict(request)
    store.put(task_id, {"task_id": task_id, "status": "queued", "progress": 0, "message": "Queued", "residuals": [], "request": request_data})
    try:
        _enqueue(task_id, request_data)
    except Exception as exc:
        store.update(task_id, status="failed", progress=100, message="Queue unavailable", error=str(exc))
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
