"""Convert OpenFOAM or explicit demo fields into a compact browser payload."""
from __future__ import annotations

from pathlib import Path
import json
import math
import random
import re
from typing import Any

from .geometry_builder import GeometryBuilder
from .schemas import IsoSurfacePayload, SimulationRequest, SimulationResult, SimulationSummary, StreamlinePayload


class PostProcessor:
    def __init__(self, request: SimulationRequest):
        self.request = request

    def process(self, case_dir: str | Path, solver: str = "synthetic-demo") -> SimulationResult:
        case = Path(case_dir)
        if solver == "synthetic-demo":
            result = self._synthetic(case, solver)
        else:
            # Real solver paths must NEVER silently fall back to synthetic data.
            result = self._read_openfoam(case, solver)
        (case / "thermoitx-result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return result

    def _read_openfoam(self, case: Path, solver: str) -> SimulationResult:
        import pyvista as pv  # type: ignore

        control_dict = case / "system" / "controlDict"
        if not control_dict.exists():
            control_dict = case / "controlDict"
        if not control_dict.exists():
            raise RuntimeError(f"OpenFOAM controlDict not found in {case}")
        reader = pv.OpenFOAMReader(str(control_dict))
        if not reader.time_values:
            raise RuntimeError(f"OpenFOAM case in {case} has no written time directories")
        reader.set_active_time_value(reader.time_values[-1])
        mesh = reader.read()["internalMesh"]
        if "T" not in mesh.array_names or "U" not in mesh.array_names:
            raise RuntimeError(f"OpenFOAM mesh in {case} is missing required T or U fields (found: {mesh.array_names})")
        cell_temperatures = mesh["T"] - 273.15
        cell_velocities = mesh["U"]
        field = mesh.cell_data_to_point_data()
        temperatures = field["T"] - 273.15
        summary = SimulationSummary(
            cpu_avg_c=_region_mean(mesh, cell_temperatures, "cpu_heat_source", self.request),
            cpu_max_c=_region_max(mesh, cell_temperatures, "cpu_heat_source", self.request),
            gpu_avg_c=_region_mean(mesh, cell_temperatures, "gpu_heat_source", self.request),
            gpu_max_c=_region_max(mesh, cell_temperatures, "gpu_heat_source", self.request),
            enclosure_avg_c=float(cell_temperatures.mean()),
            mean_speed_mps=float((cell_velocities ** 2).sum(axis=1).mean() ** 0.5),
            solver=solver,
            result_kind="openfoam_real",
            case_dir=str(case),
            **_run_metadata(case),
        )
        return SimulationResult(summary=summary, streamlines=_streamlines_from_mesh(field, temperatures))

    def _synthetic(self, case: Path, solver: str) -> SimulationResult:
        t = self.request.thermal
        ambient = t.ambient_c
        cpu_avg = ambient + 18.5 + t.cpu_watts * 0.29
        gpu_avg = ambient + 21.0 + t.gpu_watts * 0.17
        summary = SimulationSummary(
            cpu_avg_c=round(cpu_avg, 2),
            cpu_max_c=round(cpu_avg + 8.2, 2),
            gpu_avg_c=round(gpu_avg, 2),
            gpu_max_c=round(gpu_avg + 11.5, 2),
            enclosure_avg_c=round(ambient + (t.cpu_watts + t.gpu_watts + t.psu_watts * 0.6) * 0.025, 2),
            mean_speed_mps=round(0.65 + sum(f.rpm for fan_bank in (self.request.hardware.top_fans, self.request.hardware.bottom_fans) for f in fan_bank) / 7000, 3),
            solver=solver,
            result_kind="synthetic_demo",
            case_dir=str(case),
            **_run_metadata(case),
        )
        return SimulationResult(summary=summary, streamlines=_synthetic_streamlines(self.request, summary))


def _synthetic_streamlines(request: SimulationRequest, summary: SimulationSummary) -> StreamlinePayload:
    rng = random.Random(42)
    lines: list[list[list[float]]] = []
    temperature_min = request.thermal.ambient_c
    temperature_max = max(summary.cpu_max_c, summary.gpu_max_c)
    l = request.chassis.length_mm / 1000
    w = request.chassis.width_mm / 1000
    h = request.chassis.height_mm / 1000
    for line_id in range(150):
        x = 0.02 + rng.random() * max(l - 0.04, 0.02)
        y = 0.01 + rng.random() * max(w - 0.02, 0.01)
        z = 0.01
        points: list[list[float]] = []
        for step in range(24):
            rise = min(z + 0.004 + 0.0015 * math.sin(line_id * 0.3 + step), h - 0.01)
            x = min(max(x + 0.0012 * math.sin(step / 3 + line_id), 0.005), l - 0.005)
            y = min(max(y + 0.0007 * math.cos(step / 4 + line_id), 0.005), w - 0.005)
            z = rise
            heat = 0.24 * math.sin(x * 20 + z * 13) + 0.18 * math.cos(y * 31)
            temp = temperature_min + (temperature_max - temperature_min) * (0.25 + 0.55 * (z / h) + heat * 0.2)
            points.append([round(x, 5), round(y, 5), round(z, 5), round(max(temperature_min, min(temp, temperature_max)), 2)])
        lines.append(points)
    return StreamlinePayload(
        lines=lines,
        temperature_range_c=[round(temperature_min, 2), round(temperature_max, 2)],
        isosurfaces=_synthetic_isosurfaces(request, temperature_min, temperature_max),
    )


def _run_metadata(case: Path) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    config_path = case / "run_config.json"
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if config.get("mesh_mode"):
                metadata["mesh_mode"] = str(config["mesh_mode"])
        except (OSError, json.JSONDecodeError):
            pass
    metadata.update(_solver_metadata(case))
    return metadata


def _solver_metadata(case: Path) -> dict[str, Any]:
    """Read lightweight run metadata without making the result depend on log format."""
    log_path = case / "solver.log"
    if not log_path.exists():
        return {}
    text = log_path.read_text(encoding="utf-8", errors="replace")
    cell_match = re.findall(r"\bn?cells:\s*(\d+)", text, flags=re.IGNORECASE)
    iteration_match = re.findall(r"\bTime\s*=\s*(\d+)", text)
    return {
        "mesh_cells": int(cell_match[-1]) if cell_match else None,
        "iterations": int(iteration_match[-1]) if iteration_match else None,
        "converged": "SIMPLE solution converged" in text,
    }


def _synthetic_isosurfaces(request: SimulationRequest, minimum: float, maximum: float) -> list[IsoSurfacePayload]:
    l = request.chassis.length_mm / 1000
    w = request.chassis.width_mm / 1000
    h = request.chassis.height_mm / 1000
    surfaces: list[IsoSurfacePayload] = []
    for fraction in (0.35, 0.58, 0.8):
        level = minimum + (maximum - minimum) * fraction
        z = h * (0.2 + fraction * 0.7)
        vertices = []
        for index in range(33):
            angle = 2 * math.pi * index / 32
            vertices.append([round(l * (0.5 + 0.38 * math.cos(angle)), 5), round(w * (0.5 + 0.38 * math.sin(angle)), 5), round(z, 5)])
        surfaces.append(IsoSurfacePayload(level_c=round(level, 2), vertices=vertices))
    return surfaces


def _streamlines_from_mesh(mesh: Any, temperatures: Any) -> StreamlinePayload:
    values = [float(v) for v in temperatures]
    temperature_range = [round(min(values), 2), round(max(values), 2)]
    try:
        bounds = mesh.bounds
        radius = max(min(bounds[1] - bounds[0], bounds[3] - bounds[2], bounds[5] - bounds[4]) * 0.35, 1e-4)
        stream = mesh.streamlines(vectors="U", source_center=mesh.center, source_radius=radius, n_points=150, max_time=max(bounds[1::2]) * 2, integration_direction="both")
        if stream.n_points:
            lines = _polydata_lines(stream, values)
            if lines:
                return StreamlinePayload(lines=lines, temperature_range_c=temperature_range, isosurfaces=_mesh_isosurfaces(mesh, temperature_range))
    except Exception:
        pass
    return StreamlinePayload(lines=_fallback_mesh_lines(mesh, values), temperature_range_c=temperature_range, isosurfaces=_mesh_isosurfaces(mesh, temperature_range))


def _polydata_lines(stream: Any, values: list[float]) -> list[list[list[float]]]:
    encoded = stream.lines.tolist()
    stream_temps: list[float] | None = None
    try:
        if "T" in stream.array_names:
            stream_temps = [float(v) - 273.15 for v in stream["T"]]
    except Exception:
        stream_temps = None
    lines: list[list[list[float]]] = []
    cursor = 0
    while cursor < len(encoded):
        count = encoded[cursor]
        cursor += 1
        indices = encoded[cursor:cursor + count]
        cursor += count
        if len(indices) < 2:
            continue
        line: list[list[float]] = []
        for index in indices:
            point_temp = stream_temps[index] if stream_temps is not None and index < len(stream_temps) else values[index % len(values)]
            line.append([round(float(stream.points[index][axis]), 5) for axis in range(3)] + [round(point_temp, 2)])
        lines.append(line)
        if len(lines) >= 150:
            break
    return lines


def _fallback_mesh_lines(mesh: Any, values: list[float]) -> list[list[list[float]]]:
    bounds = mesh.bounds
    stride = max(1, len(mesh.points) // 150)
    lines = []
    for seed_idx in range(0, len(mesh.points), stride):
        point = mesh.points[seed_idx]
        point_temp = values[seed_idx] if seed_idx < len(values) else values[0]
        line = []
        for step in range(8):
            line.append([round(float(point[0]), 5), round(float(point[1]), 5), round(float(point[2] + step * (bounds[5] - bounds[4]) / 20), 5), round(point_temp, 2)])
        lines.append(line)
        if len(lines) >= 150:
            break
    return lines


def _mesh_isosurfaces(mesh: Any, temperature_range: list[float]) -> list[IsoSurfacePayload]:
    surfaces = []
    try:
        for level in (temperature_range[0] + (temperature_range[1] - temperature_range[0]) * fraction for fraction in (0.35, 0.58, 0.8)):
            contour = mesh.contour([level + 273.15], scalars="T")
            if contour.n_points:
                surfaces.append(IsoSurfacePayload(level_c=round(level, 2), vertices=[[round(float(value), 5) for value in point] for point in contour.points[:: max(1, contour.n_points // 500)]]))
    except Exception:
        pass
    return surfaces


def _region_values(mesh: Any, values: Any, name: str, request: SimulationRequest) -> Any:
    part = next(part for part in GeometryBuilder(request).manifest().parts if part.name == name)
    centers = mesh.cell_centers().points
    origin = [value / 1000 for value in part.origin_mm]
    upper = [(part.origin_mm[i] + part.size_mm[i]) / 1000 for i in range(3)]
    mask = (
        (centers[:, 0] >= origin[0]) & (centers[:, 0] <= upper[0]) &
        (centers[:, 1] >= origin[1]) & (centers[:, 1] <= upper[1]) &
        (centers[:, 2] >= origin[2]) & (centers[:, 2] <= upper[2])
    )
    selected = values[mask]
    if len(selected) == 0:
        raise RuntimeError(f"OpenFOAM mesh contains no cells inside heat-source region '{name}'")
    return selected


def _region_mean(mesh: Any, values: Any, name: str, request: SimulationRequest) -> float:
    selected = _region_values(mesh, values, name, request)
    return float(selected.mean())


def _region_max(mesh: Any, values: Any, name: str, request: SimulationRequest) -> float:
    selected = _region_values(mesh, values, name, request)
    return float(selected.max())
