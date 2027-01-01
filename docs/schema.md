# ThermoITX data flow schema

## Submit a solve

`POST /api/simulations`

```json
{
  "chassis": {
    "preset": "Shiny Snake S300 Pro (top dual exhaust)",
    "length_mm": 310,
    "width_mm": 134,
    "height_mm": 205,
    "side_panel_open_area": 0.42,
    "cpu_duct": true
  },
  "thermal": { "cpu_watts": 85, "gpu_watts": 250, "psu_watts": 45, "ambient_c": 25 },
  "hardware": {
    "cpu_name": "AXP90-X53",
    "gpu_name": "RTX 5070 Ti SFF",
    "gpu_length_mm": 304,
    "gpu_width_mm": 126,
    "gpu_height_mm": 50,
    "psu_name": "SFX-L 600W",
    "psu_length_mm": 125,
    "psu_width_mm": 100,
    "psu_height_mm": 63,
    "cpu_position_mm": { "x": 155, "y": 63, "z": 78 },
    "gpu_position_mm": { "x": 3, "y": 120, "z": 35 },
    "psu_position_mm": { "x": 8, "y": 98, "z": 98 },
    "cpu_fan_rpm": 1800,
    "top_fans": [
      { "rpm": 1600, "direction": "exhaust", "enabled": true },
      { "rpm": 1600, "direction": "exhaust", "enabled": true }
    ],
    "bottom_fans": [
      { "rpm": 1200, "direction": "intake", "enabled": true },
      { "rpm": 1200, "direction": "intake", "enabled": true }
    ]
  },
  "max_steps": 800,
  "refinement_level": 2
}
```

The response is `202 Accepted` with `{ "task_id": "uuid", "status": "queued" }`.

## Poll status

`GET /api/tasks/{task_id}` returns the same task id, `status`, integer `progress`, human `message`, residual history and a result when complete. Each residual point has `{ "step", "continuity", "temperature", "velocity" }`. The API stores the request alongside the task so a queued or running task can be requeued after a service restart.

## Result payload

`GET /api/tasks/{task_id}/results` returns:

```json
{
  "summary": {
    "cpu_avg_c": 68.15,
    "cpu_max_c": 76.35,
    "gpu_avg_c": 88.5,
    "gpu_max_c": 100.0,
    "enclosure_avg_c": 33.38,
    "mean_speed_mps": 1.29,
    "solver": "buoyantSimpleFoam",
    "case_dir": "/data/<task_id>",
    "mesh_cells": 393157,
    "iterations": 800,
    "converged": false,
    "temperature_unit": "C",
    "speed_unit": "m/s"
  },
  "streamlines": {
    "lines": [[[0.04, 0.02, 0.01, 27.4], [0.041, 0.02, 0.015, 28.1]]],
    "temperature_range_c": [25, 100],
    "isosurfaces": [{ "level_c": 60, "vertices": [[0.1, 0.05, 0.08], [0.11, 0.05, 0.08]], "units": "m" }],
    "units": "m"
  }
}
```

The last coordinate in every streamline vertex is temperature in Celsius. The first three coordinates are metres and can be passed directly to `@react-three/drei` `Line` after the scalar is removed. Isosurface vertices are already grouped by Celsius level.

## Internal flow

1. FastAPI validates the request with Pydantic and stores a queued task record.
2. Celery dispatches to Redis when `THERMOITX_USE_CELERY=1`. Source checkout development uses a two-thread executor with the same task interface.
3. `GeometryBuilder` writes named ASCII STL files and `CaseGenerator` exports fitted glTF surface copies with a `component_assets.json` trace. It also records the validated request and mesh mode in `simulation_request.json` and `run_config.json`.
4. `CaseGenerator` writes `blockMeshDict`, `snappyHexMeshDict`, `topoSetDict`, `fvOptions`, fields and control functions. Production uses `snappyHexMesh` around the CPU and GPU surfaces, followed by `topoSet` source zones.
5. `SimulationRunner` runs `buoyantSimpleFoam` in the OpenFOAM v2412 container on a700, streams iteration progress and residuals, and keeps the deterministic implementation as a fallback.
6. `PostProcessor` uses `pyvista.OpenFOAMReader` for real fields, extracts region statistics from the shared geometry manifest, and exports the compact summary, streamlines and isosurfaces.
