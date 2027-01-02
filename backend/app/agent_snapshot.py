"""Agent-facing design snapshots and deterministic technical renders.

The browser uses Three.js for the interactive view. Agents need a stable seam
that exposes the same plan and coordinates without taking over a browser. This
module builds that seam from the shared geometry manifest and renders a compact
isometric SVG with the exact component metadata embedded in its ``metadata``
element.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import html
import json
import math
import os
from pathlib import Path
import threading
from typing import Literal
import uuid

from pydantic import BaseModel, ConfigDict, Field

from cfd_engine.geometry_builder import BoxPart, GeometryBuilder
from cfd_engine.assembly_validation import validate_manifest
from cfd_engine.schemas import SimulationRequest


class AgentView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["layout", "cfd"] = "layout"
    clip: float = Field(default=0.0, ge=0.0, le=1.0)
    azimuth_deg: float = 38.0
    elevation_deg: float = 40.0
    zoom: float = Field(default=1.0, gt=0.2, le=4.0)
    camera: dict | None = None


class RevisionConflictError(RuntimeError):
    """Raised when a design write does not match the current persisted revision."""

    def __init__(self, current_revision: int, expected_revision: int) -> None:
        self.current_revision = current_revision
        self.expected_revision = expected_revision
        super().__init__(
            f"Revision conflict: expected revision {expected_revision}, "
            f"current revision is {current_revision}"
        )


class AgentDesign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(default=0, ge=0)
    expected_revision: int | None = Field(default=None, ge=0)
    request: SimulationRequest = Field(default_factory=SimulationRequest)
    view: AgentView = Field(default_factory=AgentView)


class AgentSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    snapshot_id: str
    revision: int
    created_at: str
    source: Literal["current", "preview"]
    coordinate_system: dict
    scheme: dict
    geometry: list[dict]
    assembly: dict
    assets: list[dict]
    constraints: dict
    view: dict
    render: dict


_DATA_DIR = Path(os.getenv("THERMOITX_DATA_DIR", ".thermoitx-data"))
_CURRENT_PATH = _DATA_DIR / "agent-current.json"
_STATE_LOCK = threading.Lock()


def default_design() -> AgentDesign:
    return AgentDesign()


def save_current(design: AgentDesign, expected_revision: int | None = None) -> None:
    with _STATE_LOCK:
        previous = load_current()
        if expected_revision is not None and expected_revision != previous.revision:
            raise RevisionConflictError(
                current_revision=previous.revision,
                expected_revision=expected_revision,
            )
        if design.expected_revision is not None and design.expected_revision != previous.revision:
            raise RevisionConflictError(
                current_revision=previous.revision,
                expected_revision=design.expected_revision,
            )
        design.expected_revision = None
        design.revision = previous.revision + 1
        _DATA_DIR.mkdir(parents=True, exist_ok=True)
        temporary = _CURRENT_PATH.with_suffix(f".{uuid.uuid4().hex}.tmp")
        temporary.write_text(design.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(_CURRENT_PATH)


def load_current() -> AgentDesign:
    try:
        return AgentDesign.model_validate_json(_CURRENT_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return default_design()


def build_snapshot(design: AgentDesign, source: Literal["current", "preview"], render_path: str) -> AgentSnapshot:
    request = design.request
    hardware = request.hardware
    manifest = GeometryBuilder(request).manifest()
    parts = manifest.as_dict()
    by_name = {part.name: part for part in manifest.parts}
    l, w, h = request.chassis.length_mm, request.chassis.width_mm, request.chassis.height_mm
    return AgentSnapshot(
        snapshot_id=str(uuid.uuid4()),
        revision=design.revision,
        created_at=datetime.now(timezone.utc).isoformat(),
        source=source,
        coordinate_system={
            "units": "mm",
            "origin": "case lower-front-left corner",
            "axes": {"x": "case length / front to rear", "y": "case depth / motherboard to GPU", "z": "case height / bottom to top"},
            "handedness": "right",
            "unit_scale_to_m": 0.001,
            "envelope_mm": {"length": l, "width": w, "height": h},
        },
        scheme=request.model_dump(mode="json"),
        geometry=parts,
        assembly=validate_manifest(manifest),
        assets=_asset_manifest(by_name),
        constraints={
            "case_model": "Shiny Snake S300 Pro",
            "motherboard_form_factor": "Mini-ITX",
            "gpu_max_mm": {"length": 305, "thickness": 55, "height": 154},
            "cpu_cooler_max_height_mm": 60,
            "power_supply": ["SFX", "SFX-L"],
            "fan_mounts": {"top": "2 × Noctua NF-A12x15 PWM", "bottom": "1 × Noctua NF-A9x14 PWM (92 × 92 × 14 mm)"},
            "layout": "A4 sandwich, motherboard and GPU on opposite sides of a PCIe riser",
            "interfaces": {
                "front_io": {"x_mm": 0, "ports": ["power", "USB-C", "USB-A"]},
                "rear_panel": {"x_mm": l, "side": "rear"},
                "motherboard_io": {"x_mm": l, "y_mm": 9, "z_span_mm": [18, 188], "direction": "toward rear panel"},
                "gpu_bracket": {"x_mm": l, "y_mm": [hardware.gpu_position_mm.y, hardware.gpu_position_mm.y + hardware.gpu_height_mm], "z_mm": [hardware.gpu_position_mm.z, hardware.gpu_position_mm.z + hardware.gpu_width_mm], "slots": 2},
                "psu_iec_inlet": {"x_mm": l, "y_mm": [hardware.psu_position_mm.y, hardware.psu_position_mm.y + hardware.psu_height_mm], "z_mm": [hardware.psu_position_mm.z, hardware.psu_position_mm.z + hardware.psu_width_mm]},
            },
        },
        view={"mode": design.view.mode, "clip": design.view.clip, "camera": _camera_manifest(request, design.view)},
        render={
            "format": "svg",
            "media_type": "image/svg+xml",
            "url": render_path,
            "width": 1200,
            "height": 760,
            "method": "GET" if source == "current" else "POST",
        },
    )


def render_svg(design: AgentDesign) -> str:
    """Render the shared geometry manifest as an isometric technical SVG."""
    request = design.request
    parts = list(GeometryBuilder(request).manifest().parts)
    l, w, h = request.chassis.length_mm, request.chassis.width_mm, request.chassis.height_mm
    width, height = 1200, 760
    camera = _camera_vector(design.view)
    right = _normalize((camera[1], -camera[0], 0.0))
    up = _normalize((-camera[0] * camera[2], -camera[1] * camera[2], camera[0] ** 2 + camera[1] ** 2))
    center = (l / 2, w / 2, h / 2)

    all_points = [corner for part in parts for corner in _corners(part)]
    projected = [_project(point, center, right, up, 1.0, 0, 0) for point in all_points]
    span_x = max(point[0] for point in projected) - min(point[0] for point in projected)
    span_y = max(point[1] for point in projected) - min(point[1] for point in projected)
    scale = min((width - 160) / max(span_x, 1), (height - 170) / max(span_y, 1)) / max(design.view.zoom, 0.2)

    def project(point: tuple[float, float, float]) -> tuple[float, float, float]:
        return _project(point, center, right, up, scale, width / 2, height / 2 + 24)

    colors = {
        "chassis_shell": ("none", "#8eb3c9", 0.9), "side_panel_left": ("#172736", "#58738a", 0.24),
        "side_panel_right": ("#172736", "#58738a", 0.22), "a4_midplane": ("#4e6678", "#9ec0d5", 0.26),
        "motherboard_tray": ("#213d43", "#4ccaa4", 0.45), "pcie_riser": ("#b28cff", "#d2beff", 0.82),
        "cpu_heatsink": ("#2b9fd1", "#92eaff", 0.82), "cpu_heat_source": ("#ff915c", "#ffd2aa", 0.24),
        "gpu_heatsink": ("#7651c8", "#c5a8ff", 0.86), "gpu_heat_source": ("#ff765d", "#ffc0a0", 0.22),
        "psu_unit": ("#303943", "#bdc9d4", 0.82), "psu_heat_source": ("#f39b54", "#ffd2a6", 0.2),
        "top_fan_1": ("#ff9d57", "#ffd1a5", 0.72), "top_fan_2": ("#ff9d57", "#ffd1a5", 0.72),
        "bottom_fan_1": ("#64e7b0", "#b8ffe1", 0.72), "bottom_fan_2": ("#64e7b0", "#b8ffe1", 0.72),
    }
    polygons: list[tuple[float, str]] = []
    faces = ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))
    for part in parts:
        points = [project(corner) for corner in _corners(part)]
        depth = sum(point[2] for point in points) / len(points)
        fill, stroke, opacity = colors.get(part.name, ("#3b4f60", "#87a3b5", 0.6))
        for index, face in enumerate(faces):
            points_string = " ".join(f"{points[i][0]:.1f},{points[i][1]:.1f}" for i in face)
            face_opacity = opacity * (0.5 + index * 0.08) if part.name != "chassis_shell" else opacity
            polygons.append((depth + index * 0.001, f'<polygon points="{points_string}" fill="{fill}" stroke="{stroke}" stroke-width="{1.1 if part.name == "chassis_shell" else 0.8}" opacity="{face_opacity:.3f}" />'))
        if part.name not in {"chassis_shell", "side_panel_left", "side_panel_right"}:
            label_point = project(part.center_mm)
            label = html.escape(part.name.replace("_", " "))
            polygons.append((depth + 0.01, f'<text x="{label_point[0]:.1f}" y="{label_point[1]:.1f}" class="label">{label}</text>'))

    polygons.sort(key=lambda item: item[0])
    clip_x = l * design.view.clip
    clip_a = project((clip_x, 0, 0))
    clip_b = project((clip_x, w, h))
    assembly = validate_manifest(GeometryBuilder(request).manifest())
    geometry_json = html.escape(json.dumps({"geometry": [part.__dict__ for part in parts], "assembly": assembly}, separators=(",", ":")))
    title = html.escape(f"RigStudio {request.chassis.preset} · {design.view.mode.upper()}")
    assembly_label = "ASSEMBLY OK" if assembly["valid"] else f"ASSEMBLY BLOCKED · {len(assembly['issues'])} ISSUE(S)"
    assembly_color = "#72e6a4" if assembly["valid"] else "#ff927b"
    legend = "".join(f'<span><i style="background:{color[0] if color[0] != "none" else color[1]}"></i>{html.escape(name.replace("_", " "))}</span>' for name, color in (("cpu_heatsink", colors["cpu_heatsink"]), ("gpu_heatsink", colors["gpu_heatsink"]), ("psu_unit", colors["psu_unit"]), ("motherboard_tray", colors["motherboard_tray"])))
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
<title>{title}</title><metadata>{geometry_json}</metadata>
<style>text{{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}}.eyebrow{{fill:#7f9ab0;font-size:13px;letter-spacing:2px}}.title{{fill:#e7f5ff;font-size:22px;font-weight:700}}.label{{fill:#d2e8f3;font-size:11px;text-anchor:middle;paint-order:stroke;stroke:#09131d;stroke-width:3px;stroke-linejoin:round}}.meta{{fill:#92a8b8;font-size:12px}}.legend{{fill:#8ca4b7;font-size:11px}}.legend i{{display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:4px}}</style>
<rect width="1200" height="760" fill="#09111a"/><rect x="25" y="25" width="1150" height="710" rx="14" fill="#0d1a26" stroke="#22384a"/>
<text x="60" y="64" class="eyebrow">RIGSTUDIO / AGENT SCENE SNAPSHOT</text><text x="60" y="96" class="title">{title}</text>
<text x="60" y="124" class="meta">Envelope {l:.0f} × {w:.0f} × {h:.0f} mm · origin case lower-front-left · clip X {design.view.clip:.2f}</text><text x="850" y="96" fill="{assembly_color}" class="meta">{assembly_label} · {html.escape(assembly['kernel'])}</text>
<g>{''.join(item[1] for item in polygons)}</g>
<line x1="{clip_a[0]:.1f}" y1="{clip_a[1]:.1f}" x2="{clip_b[0]:.1f}" y2="{clip_b[1]:.1f}" stroke="#ffcf70" stroke-width="2" stroke-dasharray="7 6" opacity="{0.0 if design.view.clip <= 0 else 0.85}"/>
<g class="legend" transform="translate(60 700)">{legend}</g><text x="850" y="700" class="meta">az {design.view.azimuth_deg:.0f}° · el {design.view.elevation_deg:.0f}° · zoom {design.view.zoom:.2f}</text>
</svg>'''


_MODEL_DIR = Path(__file__).resolve().parents[2] / "frontend" / "public" / "models"
_HASH_CACHE: dict[tuple[str, int, int], str] = {}


def _model_sha256(url: str) -> str | None:
    filename = Path(url).name
    path = _MODEL_DIR / filename
    if not path.is_file():
        return None
    stat = path.stat()
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    cached = _HASH_CACHE.get(key)
    if cached is not None:
        return cached
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    value = digest.hexdigest()
    _HASH_CACHE[key] = value
    return value


def _asset_manifest(parts: dict[str, BoxPart]) -> list[dict]:
    mapping = (
        ("s300-pro", "chassis_shell", "Shiny Snake S300 Pro chassis", "/models/s300-pro.glb", "blender-parametric", "parametric_reconstruction", [0.7071068, 0, 0, 0.7071068]),
        ("motherboard", "motherboard_tray", "ASUS ROG STRIX B760-I GAMING WIFI Mini-ITX", "/models/motherboard.glb", "blender-parametric", "parametric_reconstruction", [0, 0, 0, 1]),
        ("cpu", "cpu_heatsink", "Thermalright AXP90-X53 / 92 mm cooler", "/models/cpu.glb", "blender-parametric", "parametric_reconstruction", [0.7071068, 0, 0, 0.7071068]),
        ("gpu", "gpu_heatsink", "Palit GeForce RTX 4060 Ti Dual OC 8GB", "/models/gpu.glb", "manufacturer-external-3d+parametric", "manufacturer_external_3d", [0, 0, 1, 0]),
        ("psu", "psu_unit", "SFX-L PSU", "/models/psu.glb", "blender-parametric", "parametric_reconstruction", [0.7071068, 0, 0, 0.7071068]),
        ("noctua-nf-a12x15", "top_fan_1", "Noctua NF-A12x15 PWM top fan", "/models/noctua-nf-a12x15.glb", "manufacturer-step-cad", "manufacturer_cad", [0.7071068, 0, 0, 0.7071068]),
        ("noctua-nf-a9x14", "bottom_fan_1", "Noctua NF-A9x14 PWM bottom fan", "/models/noctua-nf-a9x14.glb", "manufacturer-step-cad", "manufacturer_cad", [0.7071068, 0, 0, 0.7071068]),
    )
    provenance = {
        "s300-pro": {"source_model": "Shiny Snake S300 Pro", "source_url": "https://www.shinysnake.com/", "dimensions_mm": [310, 134, 205], "fidelity_note": "parametric reconstruction constrained to official dimensions"},
        "motherboard": {"source_model": "ASUS ROG STRIX B760-I GAMING WIFI", "source_url": "https://rog.asus.com/motherboards/rog-strix/rog-strix-b760-i-gaming-wifi-model/spec/", "dimensions_mm": [170, 170, 1.8], "fidelity_note": "parametric reconstruction from ASUS layout PDF"},
        "cpu": {"source_model": "Thermalright AXP90-X53", "source_url": "https://www.thermalright.com/product/axp90-x53/", "dimensions_mm": [94.5, 95, 53], "fidelity_note": "parametric reconstruction with 92 mm fan envelope"},
        "gpu": {"source_model": "Palit GeForce RTX 4060 Ti Dual OC 8GB", "product_code": "NE6406TT19P1-1060D", "source_url": "https://www.palit.com/palit/vgapro.php?id=4848&lang=en&pn=NE6406TT19P1-1060D&tab=sp", "dimensions_mm": [249.9, 123.5, 40.1], "fidelity_note": "Palit Maker cover/backplate CAD plus constrained PCB, heatsink and rotor reconstruction"},
        "psu": {"source_model": "SFX-L 600W", "dimensions_mm": [125, 100, 63], "fidelity_note": "parametric reconstruction to SFX-L envelope"},
        "noctua-nf-a12x15": {"source_model": "Noctua NF-A12x15 PWM", "source_url": "https://www.noctua.at/en/products/nf-a12x15-pwm/downloads", "dimensions_mm": [120, 120, 15], "mounting_hole_spacing_mm": [105, 105], "fidelity_note": "official Noctua STEP external and mounting geometry"},
        "noctua-nf-a9x14": {"source_model": "Noctua NF-A9x14 PWM", "source_url": "https://www.noctua.at/en/products/nf-a9x14-pwm/downloads", "dimensions_mm": [92, 92, 14], "mounting_hole_spacing_mm": [82.5, 82.5], "fidelity_note": "official Noctua STEP external and mounting geometry"},
    }
    result = []
    for name, part_name, role, url, source, fidelity, rotation in mapping:
        part = parts.get(part_name)
        if part:
            result.append({
                "name": name,
                "role": role,
                "url": url,
                "format": "glb",
                "source": source,
                "fidelity": fidelity,
                "sha256": _model_sha256(url),
                **provenance.get(name, {}),
                "unit": "m",
                "origin_mm": list(part.origin_mm),
                "size_mm": list(part.size_mm),
                "rotation_quat_xyzw": rotation,
            })
    return result


def _camera_manifest(request: SimulationRequest, view: AgentView) -> dict:
    l, w, h = request.chassis.length_mm, request.chassis.width_mm, request.chassis.height_mm
    diagonal = math.hypot(l / 1000, w / 1000, h / 1000)
    distance = max(0.48, diagonal * 1.15)
    # Keep this in lockstep with SceneView's default PerspectiveCamera.
    position = [distance * 0.72, distance * 0.56, distance * 0.76]
    return {"projection": "perspective", "position_m": position, "target_m": [0, 0, 0.01], "up": [0, 1, 0], "fov_deg": 42, "near_m": 0.01, "far_m": 3.0, "zoom": view.zoom}


def _camera_vector(view: AgentView) -> tuple[float, float, float]:
    azimuth, elevation = math.radians(view.azimuth_deg), math.radians(view.elevation_deg)
    return _normalize((math.cos(elevation) * math.cos(azimuth), math.cos(elevation) * math.sin(azimuth), math.sin(elevation)))


def _normalize(vector: tuple[float, float, float]) -> tuple[float, float, float]:
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return tuple(value / length for value in vector)


def _corners(part: BoxPart) -> list[tuple[float, float, float]]:
    ox, oy, oz = part.origin_mm
    sx, sy, sz = part.size_mm
    return [(ox + dx * sx, oy + dy * sy, oz + dz * sz) for dx, dy, dz in ((0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1))]


def _project(point: tuple[float, float, float], center: tuple[float, float, float], right: tuple[float, float, float], up: tuple[float, float, float], scale: float, offset_x: float, offset_y: float) -> tuple[float, float, float]:
    delta = tuple(point[index] - center[index] for index in range(3))
    x = sum(delta[index] * right[index] for index in range(3))
    y = sum(delta[index] * up[index] for index in range(3))
    depth = sum(delta[index] * (-right[index] + up[index]) for index in range(3))
    return offset_x + x * scale, offset_y - y * scale, depth
