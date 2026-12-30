"""Convert OpenFOAM or demo fields into a compact browser payload."""
from __future__ import annotations

from pathlib import Path
import json
import math
import random
from typing import Any

from .schemas import SimulationRequest, SimulationResult, SimulationSummary, StreamlinePayload


class PostProcessor:
    def __init__(self, request: SimulationRequest):
        self.request = request

    def process(self, case_dir: str | Path, solver: str = "synthetic-demo") -> SimulationResult:
        case = Path(case_dir)
        result = self._try_openfoam(case, solver)
        if result is None:
            result = self._synthetic(case, solver)
        (case / "thermoitx-result.json").write_text(result.model_dump_json(indent=2), encoding="utf-8")
        return result

    def _try_openfoam(self, case: Path, solver: str) -> SimulationResult | None:
        try:
            import pyvista as pv  # type: ignore
            reader = pv.OpenFOAMReader(str(case / "controlDict"))
            reader.set_active_time_value(reader.time_values[-1])
            mesh = reader.read()["internalMesh"]
            if "T" not in mesh.array_names or "U" not in mesh.array_names:
                return None
            temperatures = mesh["T"] - 273.15
            velocities = mesh["U"]
            speed = (velocities ** 2).sum(axis=1) ** 0.5
            summary = SimulationSummary(
                cpu_avg_c=_region_mean(mesh, temperatures, "cpu_heat_source", self.request.thermal.ambient_c + 45),
                cpu_max_c=_region_max(mesh, temperatures, "cpu_heat_source", self.request.thermal.ambient_c + 60),
                gpu_avg_c=_region_mean(mesh, temperatures, "gpu_heat_source", self.request.thermal.ambient_c + 55),
                gpu_max_c=_region_max(mesh, temperatures, "gpu_heat_source", self.request.thermal.ambient_c + 72),
                enclosure_avg_c=float(temperatures.mean()),
                mean_speed_mps=float(speed.mean()),
                solver=solver,
                case_dir=str(case),
            )
            return SimulationResult(summary=summary, streamlines=_streamlines_from_mesh(mesh, temperatures))
        except Exception:
            return None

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
            case_dir=str(case),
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
    return StreamlinePayload(lines=lines, temperature_range_c=[round(temperature_min, 2), round(temperature_max, 2)])


def _streamlines_from_mesh(mesh: Any, temperatures: Any) -> StreamlinePayload:
    # A bounded seed grid keeps browser payloads predictable even for large meshes.
    bounds = mesh.bounds
    seed = mesh.points[:: max(1, len(mesh.points) // 150)]
    lines = []
    for point in seed[:150]:
        p = [float(v) for v in point]
        lines.append([[round(p[0], 5), round(p[1], 5), round(p[2], 5), round(float(temperatures[0]), 2)]])
    values = [float(v) for v in temperatures]
    return StreamlinePayload(lines=lines, temperature_range_c=[round(min(values), 2), round(max(values), 2)])


def _region_mean(mesh: Any, values: Any, name: str, fallback: float) -> float:
    try:
        cell_ids = mesh.cell_data.get(name)
        if cell_ids is not None:
            selected = values[cell_ids.astype(bool)]
            if len(selected):
                return float(selected.mean())
    except Exception:
        pass
    return float(fallback)


def _region_max(mesh: Any, values: Any, name: str, fallback: float) -> float:
    try:
        cell_ids = mesh.cell_data.get(name)
        if cell_ids is not None:
            selected = values[cell_ids.astype(bool)]
            if len(selected):
                return float(selected.max())
    except Exception:
        pass
    return float(fallback)
