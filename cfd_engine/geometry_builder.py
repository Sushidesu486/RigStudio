"""Deterministic, dependency-light STL generation for the ThermoITX case."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
import math

from .schemas import SimulationRequest


@dataclass(frozen=True)
class BoxPart:
    name: str
    origin_mm: tuple[float, float, float]
    size_mm: tuple[float, float, float]
    material: str
    open_area: float = 0.0

    @property
    def center_mm(self) -> tuple[float, float, float]:
        return tuple(self.origin_mm[i] + self.size_mm[i] / 2 for i in range(3))


@dataclass(frozen=True)
class GeometryManifest:
    parts: tuple[BoxPart, ...]

    def as_dict(self) -> list[dict]:
        return [
            {
                "name": p.name,
                "origin_mm": list(p.origin_mm),
                "size_mm": list(p.size_mm),
                "material": p.material,
                "open_area": p.open_area,
            }
            for p in self.parts
        ]


class GeometryBuilder:
    """Builds the small set of named solids consumed by snappyHexMesh.

    The interface accepts one validated request and emits a manifest plus one
    ASCII STL per named region. Coordinates are in millimetres at the seam and
    written in metres in STL, matching OpenFOAM's SI convention.
    """

    def __init__(self, request: SimulationRequest):
        self.request = request
        c = request.chassis
        self.l = c.length_mm
        self.w = c.width_mm
        self.h = c.height_mm

    def manifest(self) -> GeometryManifest:
        c = self.request.chassis
        h = self.request.hardware
        cpu_z = 34.0
        gpu_z = 79.0
        gpu_x = max(8.0, self.l - h.gpu_length_mm - 8.0)
        parts = [
            BoxPart("chassis_shell", (0, 0, 0), (self.l, self.w, self.h), "wall"),
            BoxPart("side_panel_left", (0, 0, 0), (1.5, self.w, self.h), "porousBafflePressure", c.side_panel_open_area),
            BoxPart("side_panel_right", (self.l - 1.5, 0, 0), (1.5, self.w, self.h), "porousBafflePressure", c.side_panel_open_area),
            BoxPart("a4_midplane", (self.l * 0.49, 1.5, 14), (2.0, self.w - 3, self.h - 28), "partition"),
            BoxPart("cpu_heatsink", (28, 25, cpu_z), (75, 75, 53), "darcyForchheimer"),
            BoxPart("cpu_heat_source", (35, 32, cpu_z + 4), (61, 61, 40), "semiImplicitSource"),
            BoxPart("gpu_heatsink", (gpu_x, 7, gpu_z), (h.gpu_length_mm, h.gpu_width_mm, h.gpu_height_mm), "darcyForchheimer"),
            BoxPart("gpu_heat_source", (gpu_x + 5, 20, gpu_z + 4), (h.gpu_length_mm - 10, h.gpu_width_mm - 26, h.gpu_height_mm - 8), "semiImplicitSource"),
            BoxPart("top_fan_1", (42, 5, self.h - 16), (120, 120, 15), "fanMomentumSource"),
            BoxPart("top_fan_2", (164, 5, self.h - 16), (120, 120, 15), "fanMomentumSource"),
        ]
        return GeometryManifest(tuple(parts))

    def write_stl(self, output_dir: str | Path) -> GeometryManifest:
        output = Path(output_dir)
        output.mkdir(parents=True, exist_ok=True)
        manifest = self.manifest()
        for part in manifest.parts:
            (output / f"{part.name}.stl").write_text(_box_stl(part), encoding="ascii")
        return manifest


def _box_stl(part: BoxPart) -> str:
    ox, oy, oz = (value / 1000 for value in part.origin_mm)
    sx, sy, sz = (value / 1000 for value in part.size_mm)
    vertices = [
        (ox, oy, oz), (ox + sx, oy, oz), (ox + sx, oy + sy, oz), (ox, oy + sy, oz),
        (ox, oy, oz + sz), (ox + sx, oy, oz + sz), (ox + sx, oy + sy, oz + sz), (ox, oy + sy, oz + sz),
    ]
    faces = (
        (0, 3, 2), (0, 2, 1), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (1, 2, 6), (1, 6, 5),
        (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7),
    )
    lines = [f"solid {part.name}"]
    for ia, ib, ic in faces:
        a, b, c = vertices[ia], vertices[ib], vertices[ic]
        normal = _normal(a, b, c)
        lines.append(f"  facet normal {normal[0]:.8e} {normal[1]:.8e} {normal[2]:.8e}")
        lines.append("    outer loop")
        for x, y, z in (a, b, c):
            lines.append(f"      vertex {x:.8e} {y:.8e} {z:.8e}")
        lines.extend(("    endloop", "  endfacet"))
    lines.append(f"endsolid {part.name}")
    return "\n".join(lines) + "\n"


def _normal(a: tuple[float, float, float], b: tuple[float, float, float], c: tuple[float, float, float]) -> tuple[float, float, float]:
    ux, uy, uz = (b[i] - a[i] for i in range(3))
    vx, vy, vz = (c[i] - a[i] for i in range(3))
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    magnitude = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return nx / magnitude, ny / magnitude, nz / magnitude
