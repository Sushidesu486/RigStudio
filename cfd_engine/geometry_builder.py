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

        # Preserve exact requested coordinates and dimensions without silent
        # clamping so assembly validation rejects out-of-bounds layouts with 422.
        # In the A4 sandwich layout, CPU cooler, GPU and PSU footprints are
        # expressed in case axes as (length, thickness/depth, height).
        cpu = (float(h.cpu_position_mm.x), float(h.cpu_position_mm.y), float(h.cpu_position_mm.z))
        cpu_size = (95.0, 53.0, 95.0)
        gpu = (float(h.gpu_position_mm.x), float(h.gpu_position_mm.y), float(h.gpu_position_mm.z))
        gpu_size = (float(h.gpu_length_mm), float(h.gpu_height_mm), float(h.gpu_width_mm))
        psu = (float(h.psu_position_mm.x), float(h.psu_position_mm.y), float(h.psu_position_mm.z))
        psu_size = (float(h.psu_length_mm), float(h.psu_height_mm), float(h.psu_width_mm))
        cpu_inner = tuple(max(1.0, value - 14.0) for value in cpu_size)
        gpu_inner = tuple(max(1.0, value - offset) for value, offset in zip(gpu_size, (10.0, 26.0, 8.0)))
        psu_inner = tuple(max(1.0, value - 16.0) for value in psu_size)
        top_fan_size = min(120.0, self.w - 10.0, (self.l - 20.0) / 2.0)
        fan_gap = 10.0
        top_fan_x0 = max(5.0, (self.l - 2 * top_fan_size - fan_gap) / 2.0)
        top_fan_x = (top_fan_x0, top_fan_x0 + top_fan_size + fan_gap)
        top_fan_y = max(2.0, (self.w - top_fan_size) / 2.0)
        # S300 Pro's lower mount is populated with the concrete Noctua NF-A9x14
        # PWM geometry. Its nominal square envelope is 92 mm with a 14 mm body.
        bottom_fan_size = min(92.0, self.w - 10.0, self.l - 20.0)
        bottom_fan_x = (self.l - bottom_fan_size) / 2.0
        bottom_fan_y = (self.w - bottom_fan_size) / 2.0
        # The A4 midplane spine separates the motherboard/PSU lane from the GPU
        # lane while stopping clear of the bottom 92x14 mm fan (z <= 16 mm) and
        # top dual 120x15 mm fans (z >= H - 16 mm), leaving 1.5 mm clearance at
        # both ends plus a clean bottom pass-through channel for the PCIe riser.
        midplane_z0 = 17.5
        midplane_height = max(10.0, self.h - 35.0)
        # Physical S300 Pro PCIe x16 riser (~89 mm connector span) routes under
        # the lower edge of the A4 midplane spine behind the bottom 92 mm fan,
        # bridging motherboard_tray (y=10) to gpu_heatsink (y=70) cleanly.
        riser_x = min(bottom_fan_x + bottom_fan_size + 5.0, self.l - 15.0)
        riser_length = min(89.0, max(10.0, self.l - 15.0 - riser_x))
        riser_y = 11.0
        riser_depth = min(61.0, max(4.0, self.w - 16.0))
        parts = [
            BoxPart("chassis_shell", (0, 0, 0), (self.l, self.w, self.h), "wall"),
            # Ventilated S300 Pro side panels sit on the Y=0 (motherboard) and
            # Y=W-1.5 (GPU) faces, spanning the full chassis length and height.
            BoxPart("side_panel_left", (0, 0, 0), (self.l, 1.5, self.h), "porousBafflePressure", c.side_panel_open_area),
            BoxPart("side_panel_right", (0, self.w - 1.5, 0), (self.l, 1.5, self.h), "porousBafflePressure", c.side_panel_open_area),
            # The S300 Pro separates the vertical motherboard and GPU lanes.
            # Keep the divider in the physical middle of the 134 mm depth.
            BoxPart("a4_midplane", (5, self.w * 0.49, midplane_z0), (self.l - 10, 2.0, midplane_height), "partition"),
            BoxPart("motherboard_tray", (132, 8, 18), (170, 2.0, 170), "wall"),
            BoxPart("pcie_riser", (riser_x, riser_y, 8.0), (riser_length, riser_depth, 8.0), "wall"),
            BoxPart("cpu_heatsink", cpu, cpu_size, "darcyForchheimer"),
            BoxPart("cpu_heat_source", (cpu[0] + min(7.0, cpu_size[0] / 3), cpu[1] + min(7.0, cpu_size[1] / 3), cpu[2] + min(4.0, cpu_size[2] / 3)), cpu_inner, "semiImplicitSource"),
            BoxPart("gpu_heatsink", gpu, gpu_size, "darcyForchheimer"),
            BoxPart("gpu_heat_source", (gpu[0] + min(5.0, gpu_size[0] / 3), gpu[1] + min(13.0, gpu_size[1] / 3), gpu[2] + min(4.0, gpu_size[2] / 3)), gpu_inner, "semiImplicitSource"),
            BoxPart("psu_unit", psu, psu_size, "wall"),
            BoxPart("psu_heat_source", (psu[0] + min(8.0, psu_size[0] / 3), psu[1] + min(8.0, psu_size[1] / 3), psu[2] + min(8.0, psu_size[2] / 3)), psu_inner, "semiImplicitSource"),
            BoxPart("top_fan_1", (top_fan_x[0], top_fan_y, self.h - 16), (top_fan_size, top_fan_size, 15), "fanMomentumSource"),
            BoxPart("top_fan_2", (top_fan_x[1], top_fan_y, self.h - 16), (top_fan_size, top_fan_size, 15), "fanMomentumSource"),
            BoxPart("bottom_fan_1", (bottom_fan_x, bottom_fan_y, 2), (bottom_fan_size, bottom_fan_size, 14), "fanMomentumSource"),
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
