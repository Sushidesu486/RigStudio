"""Assembly collision and containment checks for the shared RigStudio layout.

The renderer, CFD geometry and agent snapshot all consume the same
``GeometryManifest``.  This module validates that manifest before it is
rendered or solved.  It uses NVIDIA SMLib/USD BRep when the optional
``usd_brep`` package is available and falls back to an exact axis-aligned box
kernel for the current parametric solids.  The fallback is deterministic and
has no mesh-resolution tolerance, which makes it suitable for API validation
on the small worker image.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib
import os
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
_MOUNTING_PARTS = {"motherboard_tray", "pcie_riser"}
_PHYSICAL_PARTS = {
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


def _smlib_intersection(module: Any, a: _Box, b: _Box) -> float:
    """Return an exact BRep intersection volume when usd_brep is available.

    The public package has had small API changes between preview wheels, so the
    adapter is deliberately narrow.  Any unsupported binding shape is handled
    by the deterministic box kernel in ``validate_manifest``.
    """
    primitives = getattr(module, "primitives", module)
    booleans = getattr(module, "booleans", module)
    asize = tuple(a.hi[i] - a.lo[i] for i in range(3))
    bsize = tuple(b.hi[i] - b.lo[i] for i in range(3))
    # usd-brep 2.x takes the lower corner for create_box.  SMLib owns the
    # temporary solids and consumes them during boolean_intersection.
    first = primitives.create_box(a.lo, *asize)
    second = primitives.create_box(b.lo, *bsize)
    result = booleans.boolean_intersection(first, second)
    info = result.info() if hasattr(result, "info") else {}
    if info.get("volume") is not None:
        return float(info["volume"])
    compute_volume = getattr(module, "compute_volume", None)
    if compute_volume is None:
        compute_volume = getattr(getattr(module, "measure", None), "compute_volume", None)
    if compute_volume is None:
        raise RuntimeError("usd_brep does not expose a volume operation")
    return float(compute_volume(result))


def validate_manifest(manifest: GeometryManifest, clearance_mm: float = 0.5) -> dict:
    """Validate containment and solid intersections in millimetres.

    ``chassis_shell`` is treated as the design envelope, because the visual
    shell is a perforated assembly rather than a filled solid.  Heat sources
    are intentionally nested in their parent heatsinks.  Every other overlap
    between physical parts is reported with the overlap depth and volume.
    """
    by_name = {part.name: _Box.from_part(part) for part in manifest.parts}
    shell = by_name["chassis_shell"]
    module = _smlib_module()
    issues: list[dict] = []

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
                    "parts": [first_name, second_name],
                    "volume_mm3": round(volume, 4),
                    "aabb_volume_mm3": round(intersection.volume_mm3, 4),
                    "kernel_volume_mm3": None if kernel_volume is None else round(kernel_volume, 4),
                    "depth_mm": [round(value, 4) for value in intersection.depth_mm],
                    "message": f"{first_name} intersects {second_name}",
                })

    return {
        "valid": not issues,
        "kernel": _kernel_name(module),
        "requested_kernel": _requested_kernel(),
        "tolerance_mm": 0.0,
        "clearance_requirement_mm": clearance_mm,
        "checked_parts": sorted(_PHYSICAL_PARTS),
        "issues": issues,
    }

