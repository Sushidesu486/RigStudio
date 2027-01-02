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

_AIR_CP_J_PER_KG_K = 1004.4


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
        import numpy as np  # type: ignore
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
        cell_temperatures = np.asarray(mesh["T"], dtype=float) - 273.15
        cell_velocities = np.asarray(mesh["U"], dtype=float)
        if not np.all(np.isfinite(cell_temperatures)) or not np.all(np.isfinite(cell_velocities)):
            raise RuntimeError(f"OpenFOAM solution in {case} contains non-finite T or U values")
        t_min_c = float(cell_temperatures.min())
        if t_min_c < self.request.thermal.ambient_c - 5.0:
            raise RuntimeError(
                f"OpenFOAM temperature field in {case} is non-physical (T_min={t_min_c:.2f} C < ambient {self.request.thermal.ambient_c:.2f} C - 5 C)"
            )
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
            **_run_metadata(case, self.request),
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
            **_run_metadata(case, self.request),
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


def _run_metadata(case: Path, request: SimulationRequest | None = None) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    config_path = case / "run_config.json"
    if config_path.exists():
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
            if config.get("mesh_mode"):
                metadata["mesh_mode"] = str(config["mesh_mode"])
            if config.get("mpi_ranks") is not None:
                metadata["mpi_ranks"] = int(config["mpi_ranks"])
        except (OSError, json.JSONDecodeError, ValueError, TypeError):
            pass
    metadata.update(_solver_metadata(case, request))
    return metadata


def _read_postprocessing_scalar(case: Path, prefix: str) -> dict[str, float]:
    """Read the latest scalar value for each postProcessing/<prefix><patch>/*/surfaceFieldValue.dat."""
    results: dict[str, float] = {}
    post_dir = case / "postProcessing"
    if not post_dir.is_dir():
        return results
    for fn_dir in sorted(post_dir.iterdir()):
        if not fn_dir.is_dir() or not fn_dir.name.startswith(prefix):
            continue
        patch_name = fn_dir.name[len(prefix):]
        candidates: list[tuple[float, Path]] = []
        for time_dir in fn_dir.iterdir():
            dat = time_dir / "surfaceFieldValue.dat"
            if not dat.is_file():
                continue
            try:
                t_val = float(time_dir.name)
            except ValueError:
                t_val = -1.0
            candidates.append((t_val, dat))
        if not candidates:
            continue
        _, latest_dat = max(candidates, key=lambda item: item[0])
        try:
            lines = [
                line.strip()
                for line in latest_dat.read_text(encoding="utf-8", errors="replace").splitlines()
                if line.strip() and not line.strip().startswith("#")
            ]
        except OSError:
            continue
        if not lines:
            continue
        parts = lines[-1].split()
        if len(parts) >= 2:
            try:
                val = float(parts[1])
                if math.isfinite(val):
                    results[patch_name] = val
            except ValueError:
                continue
    return results


def _parse_balance_errors(case: Path, solver_log: str, request: SimulationRequest | None) -> tuple[float | None, float | None]:
    """Compute mass_balance_err and energy_balance_err from postProcessing files or solver.log."""
    mass_fluxes = _read_postprocessing_scalar(case, "massFlux_")
    enthalpy_fluxes = _read_postprocessing_scalar(case, "enthalpyFlux_")

    if not mass_fluxes and solver_log:
        for match in re.finditer(r"sum\(([^)]+)\)\s+of\s+phi\s*=\s*([+-]?[0-9.eE+-]+)", solver_log):
            try:
                val = float(match.group(2))
                if math.isfinite(val):
                    mass_fluxes[match.group(1).strip()] = val
            except ValueError:
                continue

    if not enthalpy_fluxes and solver_log:
        for match in re.finditer(r"weightedSum\(([^)]+)\)\s+of\s+h\s*=\s*([+-]?[0-9.eE+-]+)", solver_log):
            try:
                val = float(match.group(2))
                if math.isfinite(val):
                    enthalpy_fluxes[match.group(1).strip()] = val
            except ValueError:
                continue

    mass_err: float | None = None
    net_mass = 0.0
    if mass_fluxes:
        net_mass = sum(mass_fluxes.values())
        inflow = sum(abs(v) for v in mass_fluxes.values() if v < 0.0)
        outflow = sum(abs(v) for v in mass_fluxes.values() if v > 0.0)
        throughflow = max(inflow, outflow, 0.5 * sum(abs(v) for v in mass_fluxes.values()))
        if throughflow > 1e-12:
            mass_err = round(abs(net_mass) / throughflow, 6)

    energy_err: float | None = None
    if enthalpy_fluxes and request is not None:
        heat_in = request.thermal.cpu_watts + request.thermal.gpu_watts + request.thermal.psu_watts
        if heat_in > 1e-9:
            net_enthalpy = sum(enthalpy_fluxes.values())
            t_amb_k = request.thermal.ambient_c + 273.15
            net_heat_out = net_enthalpy - _AIR_CP_J_PER_KG_K * t_amb_k * net_mass
            energy_err = round(abs(net_heat_out - heat_in) / heat_in, 6)

    return mass_err, energy_err


def _solver_metadata(case: Path, request: SimulationRequest | None = None) -> dict[str, Any]:
    """Read lightweight run metadata without making the result depend on log format."""
    log_path = case / "solver.log"
    text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.exists() else ""
    cell_match = re.findall(r"\bn?cells:\s*(\d+)", text, flags=re.IGNORECASE)
    if not cell_match:
        for fallback_log in ("checkMesh.log", "blockMesh.log"):
            fb_path = case / fallback_log
            if fb_path.exists():
                fb_text = fb_path.read_text(encoding="utf-8", errors="replace")
                cell_match = re.findall(r"\bn?cells:\s*(\d+)", fb_text, flags=re.IGNORECASE)
                if cell_match:
                    break
    iteration_match = re.findall(r"\bTime\s*=\s*(\d+)", text)
    mass_err, energy_err = _parse_balance_errors(case, text, request)
    metadata: dict[str, Any] = {
        "mass_balance_err": mass_err,
        "energy_balance_err": energy_err,
    }
    if text or cell_match:
        metadata["mesh_cells"] = int(cell_match[-1]) if cell_match else None
    if text:
        metadata["iterations"] = int(iteration_match[-1]) if iteration_match else None
        metadata["converged"] = "SIMPLE solution converged" in text
    return metadata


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
        stream = mesh.streamlines(
            vectors="U",
            source_center=mesh.center,
            source_radius=radius,
            n_points=150,
            max_time=max(bounds[1::2]) * 2,
            integration_direction="both",
        )
        if stream.n_points:
            lines = _polydata_lines(stream, values, mesh=mesh)
            if lines:
                return StreamlinePayload(
                    lines=lines,
                    temperature_range_c=temperature_range,
                    isosurfaces=_mesh_isosurfaces(mesh, temperature_range),
                )
    except Exception:
        pass
    return StreamlinePayload(
        lines=_fallback_mesh_lines(mesh, values),
        temperature_range_c=temperature_range,
        isosurfaces=_mesh_isosurfaces(mesh, temperature_range),
    )


def _extract_stream_temperatures_c(stream: Any) -> list[float] | None:
    """Extract per-vertex Celsius temperatures from streamline polydata if present."""
    raw: Any = None
    try:
        point_data = getattr(stream, "point_data", None)
        if point_data is not None and "T" in point_data:
            raw = point_data["T"]
        elif hasattr(stream, "array_names") and "T" in stream.array_names:
            raw = stream["T"]
    except Exception:
        return None
    if raw is None:
        return None
    try:
        return [float(v) - 273.15 for v in raw]
    except Exception:
        return None


def _sample_point_temperature(point: Any, mesh: Any, values: list[float], fallback_idx: int) -> float:
    """Sample local temperature at a 3D point using the closest mesh vertex when available."""
    if mesh is not None and hasattr(mesh, "find_closest_point"):
        try:
            closest = int(mesh.find_closest_point((float(point[0]), float(point[1]), float(point[2]))))
            if 0 <= closest < len(values):
                return float(values[closest])
        except Exception:
            pass
    if mesh is not None and hasattr(mesh, "points") and len(mesh.points) == len(values) and len(values) > 0:
        px, py, pz = float(point[0]), float(point[1]), float(point[2])
        best_idx = 0
        best_d2 = float("inf")
        for idx, mp in enumerate(mesh.points):
            dx = float(mp[0]) - px
            dy = float(mp[1]) - py
            dz = float(mp[2]) - pz
            d2 = dx * dx + dy * dy + dz * dz
            if d2 < best_d2:
                best_d2 = d2
                best_idx = idx
        return float(values[best_idx])
    return float(values[fallback_idx % len(values)])


def _polydata_lines(stream: Any, values: list[float], mesh: Any = None) -> list[list[list[float]]]:
    encoded = stream.lines.tolist() if hasattr(stream.lines, "tolist") else list(stream.lines)
    stream_temps = _extract_stream_temperatures_c(stream)
    lines: list[list[list[float]]] = []
    cursor = 0
    while cursor < len(encoded):
        count = int(encoded[cursor])
        cursor += 1
        indices = encoded[cursor:cursor + count]
        cursor += count
        if len(indices) < 2:
            continue
        line: list[list[float]] = []
        for index in indices:
            idx = int(index)
            pt = stream.points[idx]
            if stream_temps is not None and idx < len(stream_temps):
                point_temp = stream_temps[idx]
            else:
                point_temp = _sample_point_temperature(pt, mesh, values, idx)
            line.append([round(float(pt[axis]), 5) for axis in range(3)] + [round(point_temp, 2)])
        lines.append(line)
        if len(lines) >= 150:
            break
    return lines


def _fallback_mesh_lines(mesh: Any, values: list[float]) -> list[list[list[float]]]:
    bounds = mesh.bounds
    z_min, z_max = float(bounds[4]), float(bounds[5])
    z_span = max(z_max - z_min, 1e-6)
    stride = max(1, len(mesh.points) // 150)
    lines = []
    for seed_idx in range(0, len(mesh.points), stride):
        point = mesh.points[seed_idx]
        line = []
        for step in range(8):
            z_pos = min(z_max, max(z_min, float(point[2]) + step * z_span / 20.0))
            stepped = (float(point[0]), float(point[1]), z_pos)
            point_temp = _sample_point_temperature(stepped, mesh, values, seed_idx + step)
            line.append([round(stepped[0], 5), round(stepped[1], 5), round(stepped[2], 5), round(point_temp, 2)])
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
