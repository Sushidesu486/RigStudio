# ThermoITX

ThermoITX is an open source web workspace for parameterized ITX chassis thermal studies. It combines a React/Three.js layout editor with a FastAPI task API and an OpenFOAM-ready case generator. The worker automatically falls back to a deterministic synthetic result when OpenFOAM is unavailable, so the full request, progress, result, and visualization loop can be exercised on a laptop or CI runner.

## Repository layout

```text
frontend/                 React + TypeScript + Vite + R3F dashboard
backend/app/              FastAPI HTTP interface and task orchestration
cfd_engine/               geometry, OpenFOAM case generation, solver and post-processing
cfd_engine/base_case/     checked-in OpenFOAM template contract
tests/                    backend and CFD unit tests
docker-compose.yml        frontend, API, Celery worker and Redis
```

## Run on e3

```bash
cd ~/workspaces/tripletail
docker compose up --build
```

The UI is served on `http://localhost:5173`, the API on `http://localhost:8000`, and API docs on `/docs`. For a dependency-light smoke test:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
uvicorn backend.app.main:app --reload --port 8000
```

The worker uses `OPENFOAM_BASHRC`, `THERMOITX_DEMO_MODE`, and `THERMOITX_MESH_MODE` to select the solver path. Set `THERMOITX_DEMO_MODE=0` inside an image containing `buoyantSimpleFoam` to run the full case pipeline. `THERMOITX_MESH_MODE=snappy` runs `blockMesh`, `snappyHexMesh`, `topoSet`, and `buoyantSimpleFoam`, while `block` keeps the coarse validated path for quick local checks.

## API contract

`POST /api/simulations` accepts a `SimulationRequest` and returns `{ "task_id": "...", "status": "queued" }`. Poll `GET /api/tasks/{task_id}` for status, progress, residuals and the result. `GET /api/tasks/{task_id}/results` returns the compact Three.js payload when complete. `GET /api/geometry/preview` returns the current parametric component boxes without starting a solve.

The generated case contains independent ASCII STL files in `constant/triSurface`, a `blockMeshDict`, `snappyHexMeshDict`, `fvOptions`, buoyantSimpleFoam field files and a control dictionary with residual-based stopping.
