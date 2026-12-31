"""Materialize the visual glTF assets as CFD-side STL artifacts.

The browser and the solver use the same ``GeometryManifest`` dimensions.  The
export here keeps a traceable, fitted surface copy beside each generated case.
The current box-fluid solver still uses the manifest boxes for source zones,
while these surfaces are ready for the validated snappyHexMesh path.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import json
import math
from pathlib import Path
from typing import Any

from .geometry_builder import BoxPart, GeometryManifest


@dataclass(frozen=True)
class AssetRecord:
    name: str
    source: str
    output: str | None
    origin_mm: tuple[float, float, float]
    size_mm: tuple[float, float, float]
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
            "source": self.source,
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
    """Fit project glTF assets to manifest boxes and export binary STL copies."""
    case = Path(case_dir)
    source_root = Path(__file__).resolve().parents[1] / "frontend" / "public" / "models"
    by_name = {part.name: part for part in manifest.parts}
    specs = (
        ("chassis", "s300-pro.glb", by_name.get("chassis_shell"), 0.0),
        ("cpu", "cpu.glb", by_name.get("cpu_heatsink"), -math.pi / 2),
        ("gpu", "gpu.glb", by_name.get("gpu_heatsink"), -math.pi / 2),
    )
    records: list[AssetRecord] = []
    output_dir = case / "constant" / "triSurface"
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, filename, part, rotation_x in specs:
        if part is None:
            continue
        source = source_root / filename
        output = output_dir / f"{name}_model.stl"
        if not source.exists():
            records.append(AssetRecord(name, str(source), None, part.origin_mm, part.size_mm, error="source asset missing"))
            continue
        try:
            mesh, triangles, watertight = _fit_and_export(source, output, part, rotation_x)
            volume_output = None
            volume_triangles = 0
            volume_watertight = False
            volume_method = None
            if name in {"cpu", "gpu"}:
                volume_path = output_dir / f"{name}_volume.stl"
                volume_mesh = mesh if watertight else _closed_bounds_mesh(mesh)
                volume_method = "source" if watertight else "axis-aligned-bounds"
                volume_bytes = volume_mesh.export(file_type="stl")
                volume_path.write_bytes(volume_bytes if isinstance(volume_bytes, bytes) else volume_bytes.encode("ascii"))
                volume_output = str(volume_path.relative_to(case))
                volume_triangles = int(len(volume_mesh.faces))
                volume_watertight = bool(volume_mesh.is_watertight)
            records.append(AssetRecord(
                name=name,
                source=str(source.relative_to(source_root.parent.parent)),
                output=str(output.relative_to(case)),
                origin_mm=part.origin_mm,
                size_mm=part.size_mm,
                triangles=triangles,
                watertight=watertight,
                volume_output=volume_output,
                volume_triangles=volume_triangles,
                volume_watertight=volume_watertight,
                volume_method=volume_method,
                sha256=_sha256(source),
            ))
        except Exception as exc:  # pragma: no cover - asset failures are recorded for inspection
            records.append(AssetRecord(name, str(source), None, part.origin_mm, part.size_mm, error=f"{type(exc).__name__}: {exc}"))
    (case / "component_assets.json").write_text(json.dumps([record.as_dict() for record in records], indent=2), encoding="utf-8")
    return records


def _fit_and_export(source: Path, output: Path, part: BoxPart, rotation_x: float) -> tuple[Any, int, bool]:
    import numpy as np
    import trimesh

    mesh = trimesh.load(source, force="scene").to_geometry()
    if rotation_x:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(rotation_x, [1, 0, 0]))
    source_size = mesh.extents.astype(float)
    if np.any(source_size <= 1e-9):
        raise ValueError(f"degenerate source bounds {source_size.tolist()}")
    mesh.apply_translation(-mesh.bounding_box.centroid)
    target_size = np.asarray(part.size_mm, dtype=float) / 1000.0
    mesh.apply_scale(target_size / source_size)
    target_origin = np.asarray(part.origin_mm, dtype=float) / 1000.0
    mesh.apply_translation(target_origin + target_size / 2.0)
    exported = mesh.export(file_type="stl")
    output.write_bytes(exported if isinstance(exported, bytes) else exported.encode("ascii"))
    return mesh, int(len(mesh.faces)), bool(mesh.is_watertight)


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
