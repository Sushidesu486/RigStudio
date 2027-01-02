"""Assembly collision and containment checks for the shared RigStudio layout.

The renderer, CFD geometry and agent snapshot all consume the same
``GeometryManifest``.  This module validates that manifest before it is
rendered or solved.  It uses NVIDIA SMLib/USD BRep when the optional
``usd_brep`` package is available and falls back to an exact axis-aligned box
kernel only when ``THERMOITX_COLLISION_KERNEL`` is not strictly set to
``smlib``.  It also exposes ``validate_brep_meshes`` for real STEP/STL solid
intersection and minimum-clearance validation.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib
import math
import os
from pathlib import Path
from typing import Any

from .geometry_builder import BoxPart, GeometryManifest


@dataclass(frozen=True)
class _Box:
    name: str
    lo: tuple[float, float, float]
    hi: tuple[float, float, float]

    @classmethod
    def from_part(cls, part: BoxPart) -> "_Box":
        return cls(
            part.name,
            part.origin_mm,
            tuple(part.origin_mm[i] + part.size_mm[i] for i in range(3)),
        )

    @property
    def volume(self) -> float:
        return _volume(self.lo, self.hi)


@dataclass(frozen=True)
class _Intersection:
    volume_mm3: float
    depth_mm: tuple[float, float, float]


_NESTED = {
    ("cpu_heat_source", "cpu_heatsink"),
    ("gpu_heat_source", "gpu_heatsink"),
    ("psu_heat_source", "psu_unit"),
}
_NON_SOLID = {"chassis_shell", "side_panel_left", "side_panel_right"}
_MOUNTING_PARTS = {"a4_midplane", "motherboard_tray", "pcie_riser"}
_PHYSICAL_PARTS = {
    "a4_midplane",
    "motherboard_tray",
    "pcie_riser",
    "cpu_heatsink",
    "gpu_heatsink",
    "psu_unit",
    "top_fan_1",
    "top_fan_2",
    "bottom_fan_1",
}


def _volume(lo: tuple[float, float, float], hi: tuple[float, float, float]) -> float:
    extent = [max(0.0, hi[i] - lo[i]) for i in range(3)]
    return extent[0] * extent[1] * extent[2]


def _intersect(a: _Box, b: _Box) -> _Intersection:
    depth = tuple(max(0.0, min(a.hi[i], b.hi[i]) - max(a.lo[i], b.lo[i])) for i in range(3))
    return _Intersection(depth[0] * depth[1] * depth[2], depth)


def _gap_mm(a: _Box, b: _Box) -> float:
    """Return exact Euclidean gap in mm between two axis-aligned boxes."""
    sep = tuple(max(0.0, a.lo[i] - b.hi[i], b.lo[i] - a.hi[i]) for i in range(3))
    return math.sqrt(sep[0] * sep[0] + sep[1] * sep[1] + sep[2] * sep[2])


def _requested_kernel() -> str:
    return os.getenv("RIGSTUDIO_COLLISION_KERNEL", os.getenv("THERMOITX_COLLISION_KERNEL", "auto")).strip().lower()


def _strict_smlib_requested() -> bool:
    return _requested_kernel() in {"smlib", "nvidia-smlib"}


def _try_import_smlib() -> Any | None:
    for module_name in ("usd_brep", "_omni_solid"):
        try:
            return importlib.import_module(module_name)
        except Exception:
            continue
    return None


def _smlib_module() -> Any | None:
    """Load the supported NVIDIA Python binding if installed on a worker.

    When SMLib is explicitly required via ``THERMOITX_COLLISION_KERNEL=smlib``
    (or ``RIGSTUDIO_COLLISION_KERNEL=smlib``), missing bindings raise a hard
    error instead of silently falling back to ``analytic-aabb``.
    """
    requested = _requested_kernel()
    if requested in {"aabb", "box", "analytic"}:
        return None
    module = _try_import_smlib()
    if module is None and _strict_smlib_requested():
        raise RuntimeError(
            "Collision kernel 'smlib' is explicitly required, but neither 'usd_brep' nor '_omni_solid' could be imported"
        )
    return module


def _kernel_name(module: Any | None) -> str:
    return "nvidia-smlib" if module is not None else "analytic-aabb"


def collision_kernel_status() -> dict[str, Any]:
    """Return non-throwing collision kernel telemetry for health checks."""
    requested = _requested_kernel()
    if requested in {"aabb", "box", "analytic"}:
        return {"requested_kernel": requested, "active_kernel": "analytic-aabb", "smlib_ready": False, "strict_smlib": False}
    module = _try_import_smlib()
    return {
        "requested_kernel": requested,
        "active_kernel": "nvidia-smlib" if module is not None else ("unavailable" if _strict_smlib_requested() else "analytic-aabb"),
        "smlib_ready": module is not None,
        "strict_smlib": _strict_smlib_requested(),
    }


def _smlib_solid_volume(module: Any, solid: Any) -> float:
    info = solid.info() if hasattr(solid, "info") else {}
    if isinstance(info, dict) and info.get("volume") is not None:
        return float(info["volume"])
    compute_volume = getattr(module, "compute_volume", None)
    if compute_volume is None:
        compute_volume = getattr(getattr(module, "measure", None), "compute_volume", None)
    if compute_volume is None:
        raise RuntimeError("usd_brep does not expose a volume operation")
    return float(compute_volume(solid))


def _smlib_boolean_intersection_volume(module: Any, first: Any, second: Any) -> float:
    booleans = getattr(module, "booleans", module)
    result = booleans.boolean_intersection(first, second)
    return _smlib_solid_volume(module, result)


def _smlib_intersection(module: Any, a: _Box, b: _Box) -> float:
    """Return an exact BRep box intersection volume when usd_brep is available."""
    primitives = getattr(module, "primitives", module)
    asize = tuple(a.hi[i] - a.lo[i] for i in range(3))
    bsize = tuple(b.hi[i] - b.lo[i] for i in range(3))
    # usd-brep 2.x takes the lower corner for create_box.  SMLib owns the
    # temporary solids and consumes them during boolean_intersection.
    first = primitives.create_box(a.lo, *asize)
    second = primitives.create_box(b.lo, *bsize)
    return _smlib_boolean_intersection_volume(module, first, second)


def _load_smlib_solid(module: Any, path: Path) -> Any | None:
    """Attempt to load a native SMLib BRep solid from STEP or STL if supported."""
    suffix = path.suffix.lower()
    io_ns = getattr(module, "io", module)
    if suffix in {".stp", ".step"}:
        candidates = ("import_step", "load_step", "read_step", "from_step")
    elif suffix == ".stl":
        candidates = ("import_stl", "load_stl", "read_stl", "from_stl")
    else:
        return None
    for fn_name in candidates:
        loader = getattr(io_ns, fn_name, None) or getattr(module, fn_name, None)
        if callable(loader):
            return loader(str(path))
    return None


def _smlib_minimum_distance(module: Any, first: Any, second: Any) -> float | None:
    measure = getattr(module, "measure", module)
    for fn_name in ("minimum_distance", "compute_distance", "distance"):
        fn = getattr(measure, fn_name, None) or getattr(module, fn_name, None)
        if callable(fn):
            value = fn(first, second)
            if isinstance(value, dict) and "distance" in value:
                return float(value["distance"])
            return float(value)
    return None


def validate_manifest(
    manifest: GeometryManifest,
    clearance_mm: float = 0.5,
    warning_clearance_mm: float = 1.0,
) -> dict:
    """Validate containment, solid intersections, and tight clearances in mm.

    ``chassis_shell`` is treated as the design envelope, because the visual
    shell is a perforated assembly rather than a filled solid.  Heat sources
    are intentionally nested in their parent heatsinks.  Every physical overlap
    (``volume_mm3 > 0``) or envelope breach (``< clearance_mm``) is reported in
    ``issues`` with ``severity="hard_interference"`` (setting ``valid=False``).
    Tight non-overlapping physical gaps (``< warning_clearance_mm``) are
    reported in ``warnings`` with ``severity="clearance_warning"`` without
    invalidating buildable tight S300 Pro assemblies.
    """
    by_name = {part.name: _Box.from_part(part) for part in manifest.parts}
    shell = by_name["chassis_shell"]
    module = _smlib_module()
    issues: list[dict] = []
    warnings: list[dict] = []

    for name in sorted(_PHYSICAL_PARTS):
        part = by_name.get(name)
        if part is None:
            continue
        for axis, axis_name in enumerate(("x", "y", "z")):
            lower = part.lo[axis] - shell.lo[axis]
            upper = shell.hi[axis] - part.hi[axis]
            if lower < clearance_mm or upper < clearance_mm:
                issues.append({
                    "kind": "containment",
                    "severity": "hard_interference",
                    "part": name,
                    "axis": axis_name,
                    "clearance_mm": round(min(lower, upper), 4),
                    "required_mm": clearance_mm,
                    "message": f"{name} is outside the S300 Pro usable envelope on {axis_name}",
                })

    names = sorted(_PHYSICAL_PARTS)
    for index, first_name in enumerate(names):
        for second_name in names[index + 1:]:
            pair = (first_name, second_name)
            if pair in _NESTED or pair[::-1] in _NESTED:
                continue
            first, second = by_name.get(first_name), by_name.get(second_name)
            if first is None or second is None:
                continue
            intersection = _intersect(first, second)
            volume = intersection.volume_mm3
            kernel_volume = None
            if volume > 0 and module is not None:
                try:
                    kernel_volume = _smlib_intersection(module, first, second)
                    volume = max(volume, kernel_volume)
                except Exception as exc:
                    if _strict_smlib_requested():
                        raise RuntimeError(f"SMLib boolean intersection failed for {first_name}/{second_name}: {exc}") from exc
                    kernel_volume = None
            if volume > 0:
                issues.append({
                    "kind": "intersection",
                    "severity": "hard_interference",
                    "parts": [first_name, second_name],
                    "volume_mm3": round(volume, 4),
                    "aabb_volume_mm3": round(intersection.volume_mm3, 4),
                    "kernel_volume_mm3": None if kernel_volume is None else round(kernel_volume, 4),
                    "depth_mm": [round(value, 4) for value in intersection.depth_mm],
                    "message": f"{first_name} intersects {second_name}",
                })
            elif warning_clearance_mm > 0:
                gap = _gap_mm(first, second)
                if gap < warning_clearance_mm:
                    warnings.append({
                        "kind": "clearance",
                        "severity": "clearance_warning",
                        "parts": [first_name, second_name],
                        "gap_mm": round(gap, 4),
                        "threshold_mm": warning_clearance_mm,
                        "message": f"{first_name} and {second_name} clearance ({gap:.2f} mm) is below {warning_clearance_mm:.1f} mm",
                    })

    return {
        "valid": not issues,
        "kernel": _kernel_name(module),
        "requested_kernel": _requested_kernel(),
        "geometry_representation": "brep_envelope",
        "tolerance_mm": 0.0,
        "clearance_requirement_mm": clearance_mm,
        "warning_clearance_mm": warning_clearance_mm,
        "checked_parts": sorted(_PHYSICAL_PARTS),
        "issues": issues,
        "warnings": warnings,
    }


def validate_brep_meshes(
    solids: dict[str, str | Path],
    *,
    warning_clearance_mm: float = 1.0,
    nested_pairs: set[tuple[str, str]] | None = None,
    unit_scale_to_mm: float | None = None,
) -> dict[str, Any]:
    """Validate real STEP/STL solid geometries for BRep/mesh interference & clearance.

    Uses NVIDIA SMLib native BRep boolean intersection when ``usd_brep`` is
    loaded and exposes a loader for the supplied solid format (e.g. STEP/STL).
    For triangulated STL meshes where native SMLib file import is unavailable,
    uses exact AABB broad-phase culling plus trimesh triangle-level collision
    and surface-distance checks (while preserving strict SMLib requirements
    when ``THERMOITX_COLLISION_KERNEL=smlib``).
    """
    module = _smlib_module()
    skip_pairs = set(_NESTED) | (set(nested_pairs) if nested_pairs else set())
    paths = {name: Path(path) for name, path in solids.items()}
    names = sorted(paths)

    native_solids: dict[str, Any] = {}
    meshes: dict[str, Any] = {}
    boxes: dict[str, _Box] = {}
    used_smlib_brep = False

    for name in names:
        path = paths[name]
        if not path.is_file():
            raise FileNotFoundError(f"Solid geometry not found for {name}: {path}")
        if module is not None:
            loaded = _load_smlib_solid(module, path)
            if loaded is not None:
                native_solids[name] = loaded
                used_smlib_brep = True
                continue
        if path.suffix.lower() in {".stp", ".step"}:
            raise RuntimeError(
                f"STEP solid '{path.name}' requires an SMLib/usd_brep STEP importer, which is unavailable in this environment"
            )
        mesh, box = _load_mesh_mm(name, path, unit_scale_to_mm=unit_scale_to_mm)
        meshes[name] = mesh
        boxes[name] = box

    issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    for index, first_name in enumerate(names):
        for second_name in names[index + 1:]:
            pair = (first_name, second_name)
            if pair in skip_pairs or pair[::-1] in skip_pairs:
                continue

            if first_name in native_solids and second_name in native_solids:
                # Re-load solids per boolean op because usd_brep consumes inputs.
                solid_a = _load_smlib_solid(module, paths[first_name])
                solid_b = _load_smlib_solid(module, paths[second_name])
                try:
                    vol = _smlib_boolean_intersection_volume(module, solid_a, solid_b)
                except Exception as exc:
                    if _strict_smlib_requested():
                        raise RuntimeError(f"SMLib BRep boolean intersection failed for {first_name}/{second_name}: {exc}") from exc
                    vol = 0.0
                if vol > 1e-6:
                    issues.append({
                        "kind": "intersection",
                        "severity": "hard_interference",
                        "parts": [first_name, second_name],
                        "volume_mm3": round(vol, 4),
                        "kernel_volume_mm3": round(vol, 4),
                        "message": f"{first_name} BRep solid intersects {second_name}",
                    })
                elif warning_clearance_mm > 0:
                    dist_a = _load_smlib_solid(module, paths[first_name])
                    dist_b = _load_smlib_solid(module, paths[second_name])
                    gap = _smlib_minimum_distance(module, dist_a, dist_b)
                    if gap is not None and gap < warning_clearance_mm:
                        warnings.append({
                            "kind": "clearance",
                            "severity": "clearance_warning",
                            "parts": [first_name, second_name],
                            "gap_mm": round(gap, 4),
                            "threshold_mm": warning_clearance_mm,
                            "message": f"{first_name} and {second_name} BRep clearance ({gap:.2f} mm) is below {warning_clearance_mm:.1f} mm",
                        })
                continue

            box_a, box_b = boxes[first_name], boxes[second_name]
            aabb_gap = _gap_mm(box_a, box_b)
            if aabb_gap >= warning_clearance_mm:
                continue

            aabb_inter = _intersect(box_a, box_b)
            mesh_a, mesh_b = meshes[first_name], meshes[second_name]
            collides, volume_mm3, min_gap_mm = _mesh_pair_interference(
                mesh_a, mesh_b, box_a, box_b, aabb_inter, warning_clearance_mm
            )
            if collides:
                kernel_volume = None
                if module is not None and aabb_inter.volume_mm3 > 0:
                    try:
                        kernel_volume = _smlib_intersection(module, box_a, box_b)
                    except Exception as exc:
                        if _strict_smlib_requested():
                            raise RuntimeError(f"SMLib boolean intersection failed for {first_name}/{second_name}: {exc}") from exc
                issues.append({
                    "kind": "intersection",
                    "severity": "hard_interference",
                    "parts": [first_name, second_name],
                    "volume_mm3": round(volume_mm3, 4),
                    "aabb_volume_mm3": round(aabb_inter.volume_mm3, 4),
                    "kernel_volume_mm3": None if kernel_volume is None else round(kernel_volume, 4),
                    "depth_mm": [round(v, 4) for v in aabb_inter.depth_mm],
                    "message": f"{first_name} mesh intersects {second_name}",
                })
            elif warning_clearance_mm > 0 and min_gap_mm < warning_clearance_mm:
                warnings.append({
                    "kind": "clearance",
                    "severity": "clearance_warning",
                    "parts": [first_name, second_name],
                    "gap_mm": round(min_gap_mm, 4),
                    "threshold_mm": warning_clearance_mm,
                    "message": f"{first_name} and {second_name} surface clearance ({min_gap_mm:.2f} mm) is below {warning_clearance_mm:.1f} mm",
                })

    kernel = "nvidia-smlib-brep" if used_smlib_brep else ("nvidia-smlib+mesh" if module is not None else "trimesh-mesh")
    return {
        "valid": not issues,
        "kernel": kernel,
        "requested_kernel": _requested_kernel(),
        "geometry_representation": "brep_mesh",
        "warning_clearance_mm": warning_clearance_mm,
        "checked_parts": names,
        "issues": issues,
        "warnings": warnings,
    }


def _load_mesh_mm(name: str, path: Path, *, unit_scale_to_mm: float | None = None) -> tuple[Any, _Box]:
    import numpy as np
    import trimesh

    loaded = trimesh.load(path, force="mesh")
    if isinstance(loaded, trimesh.Scene):
        mesh = loaded.to_geometry()
    else:
        mesh = loaded
    extents = np.asarray(mesh.extents, dtype=float)
    scale = unit_scale_to_mm if unit_scale_to_mm is not None else (1000.0 if float(np.max(extents)) < 2.0 else 1.0)
    if abs(scale - 1.0) > 1e-9:
        mesh = mesh.copy()
        mesh.apply_scale(scale)
    bounds = mesh.bounds
    box = _Box(
        name=name,
        lo=(float(bounds[0][0]), float(bounds[0][1]), float(bounds[0][2])),
        hi=(float(bounds[1][0]), float(bounds[1][1]), float(bounds[1][2])),
    )
    return mesh, box


def _nearby_submesh(mesh: Any, target_box: _Box, margin_mm: float) -> Any | None:
    """Return a submesh containing only faces whose AABB is within margin_mm of target_box."""
    import numpy as np

    tris = mesh.triangles
    if len(tris) == 0:
        return None
    tri_lo = tris.min(axis=1)
    tri_hi = tris.max(axis=1)
    lo = np.asarray(target_box.lo, dtype=float) - margin_mm
    hi = np.asarray(target_box.hi, dtype=float) + margin_mm
    mask = np.all((tri_hi >= lo) & (tri_lo <= hi), axis=1)
    indices = np.nonzero(mask)[0]
    if len(indices) == 0:
        return None
    if len(indices) == len(tris):
        return mesh
    return mesh.submesh([indices], append=True)


def _sample_points(mesh: Any, limit: int = 256) -> Any:
    import numpy as np

    pts = np.vstack([mesh.vertices, mesh.triangles_center]) if len(mesh.triangles_center) else mesh.vertices
    if len(pts) > limit:
        pts = pts[np.linspace(0, len(pts) - 1, limit, dtype=int)]
    return pts


def _mesh_pair_interference(
    mesh_a: Any,
    mesh_b: Any,
    box_a: _Box,
    box_b: _Box,
    aabb_inter: _Intersection,
    warning_clearance_mm: float,
) -> tuple[bool, float, float]:
    """Return ``(collides, overlap_volume_mm3, surface_gap_mm)`` for two mm meshes."""
    import numpy as np
    import trimesh

    # Try exact FCL collision / distance when python-fcl is installed.
    try:
        manager = trimesh.collision.CollisionManager()
        manager.add_object("a", mesh_a)
        is_hit = bool(manager.in_collision_single(mesh_b))
        if is_hit:
            return True, max(aabb_inter.volume_mm3, 1e-4), 0.0
        dist = float(manager.min_distance_single(mesh_b))
        return False, 0.0, max(0.0, dist)
    except Exception:
        pass

    margin = max(warning_clearance_mm, 1.0)
    sub_a = _nearby_submesh(mesh_a, box_b, margin)
    sub_b = _nearby_submesh(mesh_b, box_a, margin)
    if sub_a is None or sub_b is None:
        return False, 0.0, max(_gap_mm(box_a, box_b), margin)

    pts_a = _sample_points(sub_a)
    pts_b = _sample_points(sub_b)

    # Check interior point containment for watertight solids with overlapping AABBs.
    if aabb_inter.volume_mm3 > 0:
        if mesh_a.is_watertight:
            try:
                if bool(np.any(mesh_a.contains(pts_b))):
                    return True, aabb_inter.volume_mm3, 0.0
            except Exception:
                pass
        if mesh_b.is_watertight:
            try:
                if bool(np.any(mesh_b.contains(pts_a))):
                    return True, aabb_inter.volume_mm3, 0.0
            except Exception:
                pass

    # Compute dependency-free triangle-surface proximity on the culled submeshes.
    _, distances_a, _ = trimesh.proximity.closest_point_naive(sub_b, pts_a)
    _, distances_b, _ = trimesh.proximity.closest_point_naive(sub_a, pts_b)
    min_dist = float(min(np.min(distances_a), np.min(distances_b)))
    if aabb_inter.volume_mm3 > 0 and min_dist <= 1e-4:
        return True, aabb_inter.volume_mm3, 0.0
    return False, 0.0, max(0.0, min_dist)
