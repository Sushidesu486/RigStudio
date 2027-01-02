"""FastAPI interface for RigStudio."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
from typing import Annotated
import uuid

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from cfd_engine.assembly_validation import collision_kernel_status, validate_manifest
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.runner import SimulationRunner, is_demo_mode, openfoam_cpuset, openfoam_memory_limit
from cfd_engine.schemas import SimulationRequest, SimulationResult, TaskAccepted, TaskStatus

from .agent_snapshot import AgentDesign, RevisionConflictError, build_snapshot, load_current, render_svg, save_current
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
    expose_headers=["ETag"],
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


def _git_commit() -> str | None:
    env_commit = os.getenv("RIGSTUDIO_GIT_COMMIT", "").strip()
    if env_commit:
        return env_commit[:12]
    try:
        dot_git = Path(__file__).resolve().parents[2] / ".git"
        if dot_git.is_file():
            marker = dot_git.read_text(encoding="utf-8").strip()
            if not marker.startswith("gitdir:"):
                return None
            git_dir = (dot_git.parent / marker.split(":", 1)[1].strip()).resolve()
        elif dot_git.is_dir():
            git_dir = dot_git
        else:
            return None

        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
        if not head:
            return None
        if head.startswith("ref:"):
            ref_name = head.split(":", 1)[1].strip()
            search_dirs = [git_dir]
            commondir_file = git_dir / "commondir"
            if commondir_file.is_file():
                common_dir = (git_dir / commondir_file.read_text(encoding="utf-8").strip()).resolve()
                search_dirs.append(common_dir)
            for base_dir in search_dirs:
                ref_path = base_dir / ref_name
                if ref_path.is_file():
                    sha = ref_path.read_text(encoding="utf-8").strip()
                    return sha[:7] if sha else None
            for base_dir in search_dirs:
                packed_refs = base_dir / "packed-refs"
                if packed_refs.is_file():
                    for line in packed_refs.read_text(encoding="utf-8").splitlines():
                        line = line.strip()
                        if not line or line.startswith(("#", "^")):
                            continue
                        parts = line.split(" ", 1)
                        if len(parts) == 2 and parts[1].strip() == ref_name:
                            return parts[0][:7]
            return None
        return head[:7]
    except Exception:
        return None


def _parse_if_match(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    raw = if_match.strip()
    if not raw or raw == "*":
        return None
    if raw.startswith(("W/", "w/")):
        raw = raw[2:].strip()
    if len(raw) >= 2 and raw[0] == '"' and raw[-1] == '"':
        raw = raw[1:-1].strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid If-Match revision header: {if_match!r}") from exc
    if value < 0:
        raise HTTPException(status_code=400, detail=f"Invalid If-Match revision header: {if_match!r}")
    return value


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
        "git_commit": _git_commit(),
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
            "health": {"method": "GET", "path": "/api/health"},
            "current_context": {"method": "GET", "path": "/api/agent/current"},
            "sync_current": {"method": "PUT", "path": "/api/agent/current"},
            "current_render": {"method": "GET", "path": "/api/agent/current/render.svg", "media_type": "image/svg+xml"},
            "preview_context": {"method": "POST", "path": "/api/agent/preview"},
            "preview_render": {"method": "POST", "path": "/api/agent/render.svg", "media_type": "image/svg+xml"},
            "assembly_check": {"method": "POST", "path": "/api/agent/assembly", "media_type": "application/json"},
            "current_assembly": {"method": "GET", "path": "/api/agent/current/assembly", "media_type": "application/json"},
            "simulations": {"method": "POST", "path": "/api/simulations"},
            "task_status": {"method": "GET", "path": "/api/tasks/{task_id}"},
            "task_results": {"method": "GET", "path": "/api/tasks/{task_id}/results"},
        },
        "units": {"design_length": "mm", "field_length": "m", "temperature": "C", "power": "W", "speed": "m/s", "angle": "deg"},
    }


@app.get("/api/agent/current")
def agent_current(response: Response) -> dict:
    try:
        snapshot = build_snapshot(load_current(), "current", "/api/agent/current/render.svg")
        response.headers["ETag"] = f'"{snapshot.revision}"'
        return snapshot.model_dump(mode="json")
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail={"message": str(exc), "stage": "assembly_kernel_unavailable"}) from exc


_WRITE_AUTH = Depends(require_write_auth("rigstudio:write"))
_SIMULATE_AUTH = Depends(require_write_auth("rigstudio:simulate"))


@app.put("/api/agent/current")
def agent_update_current(
    design: AgentDesign,
    response: Response,
    _principal: Annotated[Principal, _WRITE_AUTH],
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
):
    expected_from_header = _parse_if_match(if_match)
    try:
        save_current(design, expected_revision=expected_from_header)
    except RevisionConflictError as exc:
        try:
            current_snapshot = build_snapshot(
                load_current(), "current", "/api/agent/current/render.svg"
            ).model_dump(mode="json")
        except RuntimeError:
            current_snapshot = None
        return JSONResponse(
            status_code=409,
            content={
                "message": str(exc),
                "current_revision": exc.current_revision,
                "expected_revision": exc.expected_revision,
                "current": current_snapshot,
            },
            headers={"ETag": f'"{exc.current_revision}"'},
        )
    try:
        snapshot = build_snapshot(design, "current", "/api/agent/current/render.svg")
        response.headers["ETag"] = f'"{snapshot.revision}"'
        return snapshot.model_dump(mode="json")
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
