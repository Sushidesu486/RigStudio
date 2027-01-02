"""Materialize the visual glTF assets as CFD-side STL artifacts.

The browser and the solver share one authoritative transform table and the same
``GeometryManifest`` dimensions.  All 7 shipped GLB assets (covering 8 hardware
instances in the S300 Pro layout) are exported beside each generated case.
Manufacturer CAD assets (``fidelity == "manufacturer_cad"``) use strictly
uniform scaling so mounting hole pitch and frame geometry are never distorted.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Any, Literal

from .geometry_builder import BoxPart, GeometryManifest


ScaleMode = Literal["fit_box", "uniform_physical_mm"]
Fidelity = Literal["manufacturer_cad", "manufacturer_external_3d", "parametric_reconstruction", "box_envelope"]

_QUAT_ROT_X_POS_90 = (0.7071068, 0.0, 0.0, 0.7071068)
_QUAT_ROT_Z_180 = (0.0, 0.0, 1.0, 0.0)
_QUAT_IDENTITY = (0.0, 0.0, 0.0, 1.0)


@dataclass(frozen=True)
class AssetSpec:
    """Authoritative transform and provenance entry for a shipped GLB asset."""

    name: str
    filename: str
    part_name: str
    source_model: str
    fidelity: Fidelity
    scale_mode: ScaleMode
    rotation_euler_rad: tuple[float, float, float]
    rotation_quat_xyzw: tuple[float, float, float, float]
    mounting_hole_spacing_mm: tuple[float, float] | None = None
    export_volume: bool = False

    def as_transform_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "filename": self.filename,
            "part_name": self.part_name,
            "source_model": self.source_model,
            "fidelity": self.fidelity,
            "scale_mode": self.scale_mode,
            "rotation_euler_rad": [round(v, 7) for v in self.rotation_euler_rad],
            "rotation_quat_xyzw": list(self.rotation_quat_xyzw),
            "mounting_hole_spacing_mm": None if self.mounting_hole_spacing_mm is None else list(self.mounting_hole_spacing_mm),
        }


# Single authoritative transform table shared with SceneView.tsx.
# glTF exports from Blender are Y-up; rotating by +pi/2 around X maps local Y
# to the Z-up case frame.  Palit's GPU bracket sits at local X=0, so rotating
# by pi around Z aligns the dual-slot bracket with the rear wall (X=L).
ASSET_SPECS: tuple[AssetSpec, ...] = (
    AssetSpec(
        name="chassis",
        filename="s300-pro.glb",
        part_name="chassis_shell",
        source_model="Shiny Snake S300 Pro",
        fidelity="parametric_reconstruction",
        scale_mode="fit_box",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
    ),
    AssetSpec(
        name="motherboard",
        filename="motherboard.glb",
        part_name="motherboard_tray",
        source_model="ASUS ROG STRIX B760-I GAMING WIFI",
        fidelity="parametric_reconstruction",
        scale_mode="fit_box",
        rotation_euler_rad=(0.0, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_IDENTITY,
    ),
    AssetSpec(
        name="cpu",
        filename="cpu.glb",
        part_name="cpu_heatsink",
        source_model="Thermalright AXP90-X53",
        fidelity="parametric_reconstruction",
        scale_mode="fit_box",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
        export_volume=True,
    ),
    AssetSpec(
        name="gpu",
        filename="gpu.glb",
        part_name="gpu_heatsink",
        source_model="Palit GeForce RTX 4060 Ti Dual OC 8GB",
        fidelity="manufacturer_external_3d",
        scale_mode="fit_box",
        rotation_euler_rad=(0.0, 0.0, math.pi),
        rotation_quat_xyzw=_QUAT_ROT_Z_180,
        export_volume=True,
    ),
    AssetSpec(
        name="psu",
        filename="psu.glb",
        part_name="psu_unit",
        source_model="SFX-L 600W",
        fidelity="parametric_reconstruction",
        scale_mode="fit_box",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
    ),
    AssetSpec(
        name="top_fan_1",
        filename="noctua-nf-a12x15.glb",
        part_name="top_fan_1",
        source_model="Noctua NF-A12x15 PWM",
        fidelity="manufacturer_cad",
        scale_mode="uniform_physical_mm",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
        mounting_hole_spacing_mm=(105.0, 105.0),
    ),
    AssetSpec(
        name="top_fan_2",
        filename="noctua-nf-a12x15.glb",
        part_name="top_fan_2",
        source_model="Noctua NF-A12x15 PWM",
        fidelity="manufacturer_cad",
        scale_mode="uniform_physical_mm",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
        mounting_hole_spacing_mm=(105.0, 105.0),
    ),
    AssetSpec(
        name="bottom_fan_1",
        filename="noctua-nf-a9x14.glb",
        part_name="bottom_fan_1",
        source_model="Noctua NF-A9x14 PWM",
        fidelity="manufacturer_cad",
        scale_mode="uniform_physical_mm",
        rotation_euler_rad=(math.pi / 2, 0.0, 0.0),
        rotation_quat_xyzw=_QUAT_ROT_X_POS_90,
        mounting_hole_spacing_mm=(82.5, 82.5),
    ),
)


def asset_transform_table() -> dict[str, dict[str, Any]]:
    """Return the authoritative transform & provenance registry keyed by asset name."""
    return {spec.name: spec.as_transform_dict() for spec in ASSET_SPECS}


@dataclass(frozen=True)
class AssetRecord:
    name: str
    source: str
    output: str | None
    origin_mm: tuple[float, float, float]
    size_mm: tuple[float, float, float]
    part_name: str | None = None
    source_model: str | None = None
    fidelity: str | None = None
    scale_mode: str | None = None
    scale_xyz: tuple[float, float, float] | None = None
    exported_extents_mm: tuple[float, float, float] | None = None
    rotation_quat_xyzw: tuple[float, float, float, float] | None = None
    mounting_hole_spacing_mm: tuple[float, float] | None = None
    triangles: int = 0
    watertight: bool = False
    volume_output: str | None = None
    volume_triangles: int = 0
    volume_watertight: bool = False
    volume_method: str | None = None
    sha256: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "part_name": self.part_name,
            "source": self.source,
            "source_model": self.source_model,
            "fidelity": self.fidelity,
            "scale_mode": self.scale_mode,
            "scale_xyz": None if self.scale_xyz is None else list(self.scale_xyz),
            "exported_extents_mm": None if self.exported_extents_mm is None else list(self.exported_extents_mm),
            "rotation_quat_xyzw": None if self.rotation_quat_xyzw is None else list(self.rotation_quat_xyzw),
            "mounting_hole_spacing_mm": None if self.mounting_hole_spacing_mm is None else list(self.mounting_hole_spacing_mm),
            "output": self.output,
            "origin_mm": list(self.origin_mm),
            "size_mm": list(self.size_mm),
            "triangles": self.triangles,
            "watertight": self.watertight,
            "volume_output": self.volume_output,
            "volume_triangles": self.volume_triangles,
            "volume_watertight": self.volume_watertight,
            "volume_method": self.volume_method,
            "sha256": self.sha256,
            "error": self.error,
        }


def export_case_assets(case_dir: str | Path, manifest: GeometryManifest) -> list[AssetRecord]:
    """Export all shipped project glTF assets as aligned binary STL copies."""
    case = Path(case_dir)
    source_root = Path(__file__).resolve().parents[1] / "frontend" / "public" / "models"
    by_name = {part.name: part for part in manifest.parts}
    records: list[AssetRecord] = []
    output_dir = case / "constant" / "triSurface"
    output_dir.mkdir(parents=True, exist_ok=True)
    digest_cache: dict[Path, str] = {}

    for spec in ASSET_SPECS:
        part = by_name.get(spec.part_name)
        if part is None:
            continue
        source = source_root / spec.filename
        output = output_dir / f"{spec.name}_model.stl"
        if not source.exists():
            records.append(AssetRecord(
                name=spec.name,
                part_name=spec.part_name,
                source=str(source),
                source_model=spec.source_model,
                fidelity=spec.fidelity,
                scale_mode=spec.scale_mode,
                rotation_quat_xyzw=spec.rotation_quat_xyzw,
                mounting_hole_spacing_mm=spec.mounting_hole_spacing_mm,
                output=None,
                origin_mm=part.origin_mm,
                size_mm=part.size_mm,
                error="source asset missing",
            ))
            continue
        try:
            mesh, triangles, watertight, scale_xyz, exported_extents_mm = _fit_and_export(source, output, part, spec)
            volume_output = None
            volume_triangles = 0
            volume_watertight = False
            volume_method = None
            if spec.export_volume:
                volume_path = output_dir / f"{spec.name}_volume.stl"
                volume_mesh = mesh if watertight else _closed_bounds_mesh(mesh)
                volume_method = "source" if watertight else "axis-aligned-bounds"
                volume_bytes = volume_mesh.export(file_type="stl")
                volume_path.write_bytes(volume_bytes if isinstance(volume_bytes, bytes) else volume_bytes.encode("ascii"))
                volume_output = str(volume_path.relative_to(case))
                volume_triangles = int(len(volume_mesh.faces))
                volume_watertight = bool(volume_mesh.is_watertight)
            file_hash = digest_cache.get(source)
            if file_hash is None:
                file_hash = _sha256(source)
                digest_cache[source] = file_hash
            records.append(AssetRecord(
                name=spec.name,
                part_name=spec.part_name,
                source=str(source.relative_to(source_root.parent.parent)),
                source_model=spec.source_model,
                fidelity=spec.fidelity,
                scale_mode=spec.scale_mode,
                scale_xyz=scale_xyz,
                exported_extents_mm=exported_extents_mm,
                rotation_quat_xyzw=spec.rotation_quat_xyzw,
                mounting_hole_spacing_mm=spec.mounting_hole_spacing_mm,
                output=str(output.relative_to(case)),
                origin_mm=part.origin_mm,
                size_mm=part.size_mm,
                triangles=triangles,
                watertight=watertight,
                volume_output=volume_output,
                volume_triangles=volume_triangles,
                volume_watertight=volume_watertight,
                volume_method=volume_method,
                sha256=file_hash,
            ))
        except Exception as exc:  # pragma: no cover - asset failures are recorded for inspection
            records.append(AssetRecord(
                name=spec.name,
                part_name=spec.part_name,
                source=str(source),
                source_model=spec.source_model,
                fidelity=spec.fidelity,
                scale_mode=spec.scale_mode,
                rotation_quat_xyzw=spec.rotation_quat_xyzw,
                mounting_hole_spacing_mm=spec.mounting_hole_spacing_mm,
                output=None,
                origin_mm=part.origin_mm,
                size_mm=part.size_mm,
                error=f"{type(exc).__name__}: {exc}",
            ))
    (case / "component_assets.json").write_text(json.dumps([record.as_dict() for record in records], indent=2), encoding="utf-8")
    return records


def _fit_and_export(
    source: Path,
    output: Path,
    part: BoxPart,
    spec: AssetSpec,
) -> tuple[Any, int, bool, tuple[float, float, float], tuple[float, float, float]]:
    import numpy as np
    import trimesh

    mesh = trimesh.load(source, force="scene").to_geometry()
    rx, ry, rz = spec.rotation_euler_rad
    if rx:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(rx, [1, 0, 0]))
    if ry:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(ry, [0, 1, 0]))
    if rz:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(rz, [0, 0, 1]))
    source_size = mesh.extents.astype(float)
    if np.any(source_size <= 1e-9):
        raise ValueError(f"degenerate source bounds {source_size.tolist()}")
    mesh.apply_translation(-mesh.bounding_box.centroid)
    target_size = np.asarray(part.size_mm, dtype=float) / 1000.0

    if spec.scale_mode == "uniform_physical_mm":
        # Preserve manufacturer CAD proportions & mounting hole pitch strictly:
        # convert raw mm meshes to metres with a single uniform isotropic scale
        # and never apply non-uniform axis stretching.
        unit_to_m = 0.001 if float(np.max(source_size)) > 10.0 else 1.0
        physical_m = source_size * unit_to_m
        planar_delta = max(abs(float(physical_m[0] - target_size[0])), abs(float(physical_m[1] - target_size[1])))
        if planar_delta <= 0.002:
            uniform_scale = unit_to_m
        else:
            uniform_scale = unit_to_m * min(float(target_size[0] / physical_m[0]), float(target_size[1] / physical_m[1]))
        scale_vec = np.asarray([uniform_scale, uniform_scale, uniform_scale], dtype=float)
    else:
        scale_vec = target_size / source_size

    mesh.apply_scale(scale_vec)
    target_origin = np.asarray(part.origin_mm, dtype=float) / 1000.0
    mesh.apply_translation(target_origin + target_size / 2.0)
    exported = mesh.export(file_type="stl")
    output.write_bytes(exported if isinstance(exported, bytes) else exported.encode("ascii"))
    scale_tuple = (round(float(scale_vec[0]), 8), round(float(scale_vec[1]), 8), round(float(scale_vec[2]), 8))
    extents_mm = tuple(round(float(val) * 1000.0, 4) for val in mesh.extents)
    return mesh, int(len(mesh.faces)), bool(mesh.is_watertight), scale_tuple, extents_mm


def _closed_bounds_mesh(mesh: Any) -> Any:
    import numpy as np
    import trimesh

    center = np.asarray(mesh.bounding_box.centroid, dtype=float)
    transform = trimesh.transformations.translation_matrix(center)
    return trimesh.creation.box(extents=np.asarray(mesh.extents, dtype=float), transform=transform)


def _sha256(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
