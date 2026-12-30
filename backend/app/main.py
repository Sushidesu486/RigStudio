"""FastAPI interface for ThermoITX."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
import uuid

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.schemas import SimulationRequest, SimulationResult, TaskAccepted, TaskStatus

from .task_store import store
from .tasks import execute_simulation, run_simulation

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


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "mode": "celery" if os.getenv("THERMOITX_USE_CELERY", "0") == "1" else "local-thread"}


@app.get("/api/geometry/preview")
def geometry_preview() -> dict:
    request = SimulationRequest()
    manifest = GeometryBuilder(request).manifest()
    return {"components": manifest.as_dict(), "units": "mm"}


@app.post("/api/simulations", response_model=TaskAccepted, status_code=202)
def create_simulation(request: SimulationRequest, background_tasks: BackgroundTasks) -> TaskAccepted:
    task_id = str(uuid.uuid4())
    store.put(task_id, {"task_id": task_id, "status": "queued", "progress": 0, "message": "Queued", "residuals": []})
    if os.getenv("THERMOITX_USE_CELERY", "0") == "1":
        # Celery generates its own UUID. Passing the API id through headers keeps
        # the public task id stable while the worker stores by the public id.
        try:
            run_simulation.apply_async(args=[_request_dict(request)], task_id=task_id)
        except Exception as exc:
            store.update(task_id, status="failed", progress=100, message="Queue unavailable", error=str(exc))
            raise HTTPException(status_code=503, detail="Task queue unavailable") from exc
    else:
        _executor.submit(execute_simulation, task_id, _request_dict(request))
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
