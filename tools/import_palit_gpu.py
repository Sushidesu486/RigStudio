"""Build the Palit RTX 4060 Ti visual asset from Palit's published OBJ cover/backplate.

The archive's STEP files remain the provenance source. The OBJ siblings are used for
browser-compatible import, then fitted to Palit's published 249.9 x 123.5 x 40.1 mm
envelope. The PCB, fin stack and fans stay constrained reconstructions around those
manufacturer surfaces.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.append(str(Path(__file__).resolve().parent))
import build_blender_assets as base

CAD_DIR = Path(os.environ["PALIT_CAD_DIR"])
OUT_DIR = Path(os.environ.get("RIGSTUDIO_ASSET_OUT", "/home/shouss/workspaces/tripletail/frontend/public/models"))
L, W, H = 0.2499, 0.1235, 0.0401


def bounds(obj: bpy.types.Object) -> tuple[Vector, Vector]:
    points = [obj.matrix_world @ Vector(corner) for corner in obj.bound_box]
    return Vector((min(point.x for point in points), min(point.y for point in points), min(point.z for point in points))), Vector((max(point.x for point in points), max(point.y for point in points), max(point.z for point in points)))


def fit_imported(path: Path, name: str, target: tuple[float, float, float], material: bpy.types.Material) -> bpy.types.Object:
    bpy.ops.wm.obj_import(filepath=str(path))
    imported = list(bpy.context.selected_objects)
    if not imported:
        raise RuntimeError(f"OBJ import produced no object: {path}")
    obj = imported[0]
    obj.name = name
    lo, hi = bounds(obj)
    size = hi - lo
    obj.scale = Vector((target[0] / size.x, target[1] / size.y, target[2] / size.z))
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    lo, hi = bounds(obj)
    center = (lo + hi) / 2
    obj.location += Vector((L / 2, W / 2, H / 2)) - center
    obj.data.materials.clear()
    obj.data.materials.append(material)
    return obj


def main() -> None:
    base.clear_scene()
    shroud = base.make_mat("Palit CAD shroud", (0.035, 0.045, 0.06), metallic=0.68, roughness=0.28)
    backplate = base.make_mat("Palit CAD backplate", (0.16, 0.20, 0.25), metallic=0.78, roughness=0.24)
    finmat = base.make_mat("Palit reconstructed fin stack", (0.40, 0.46, 0.52), metallic=0.82, roughness=0.25)
    accent = base.make_mat("Palit fan accent", (0.30, 0.08, 0.64), metallic=0.35, roughness=0.30, emission=(0.16, 0.01, 0.48), emission_strength=0.3)
    silver = base.make_mat("Palit bracket", (0.52, 0.57, 0.62), metallic=0.85, roughness=0.22)

    cover = CAD_DIR / "Maker_Creator_RTX40SDU_20240117/Standard/OBJ/Creator_RTX40SDual_Cover.obj"
    plate = CAD_DIR / "Maker_Creator_RTX40SDU_20240117/Standard/OBJ/Creator_RTX40SDual_backplate.obj"
    fit_imported(cover, "Palit manufacturer cover", (L, H, W), shroud)
    fit_imported(plate, "Palit manufacturer backplate", (L, 0.010, W), backplate)

    # Constrained internal reconstruction fills the measured product envelope.
    base.cube("Palit PCB and heatsink envelope", (L / 2, W / 2, H / 2), (L - 0.008, W - 0.012, H - 0.006), finmat, 0.002)
    for index in range(24):
        x = 0.012 + index * ((L - 0.024) / 23)
        base.cube("Palit fin stack", (x, W / 2, H / 2), (0.0012, W - 0.022, H * 0.52), shroud, 0.0002)
    base.fan("Palit dual fan left", (L * 0.29, W / 2, H / 2), 0.041, 0.004, shroud, accent, axis="Y", blades=9)
    base.fan("Palit dual fan right", (L * 0.71, W / 2, H / 2), 0.041, 0.004, shroud, accent, axis="Y", blades=9)
    base.cube("Palit IO bracket", (0.002, W / 2, H / 2), (0.004, W - 0.01, H - 0.004), silver, 0.0006)
    base.text_mesh("PALIT RTX 4060 Ti", (L * 0.52, W / 2, H + 0.002), 0.0045, accent, extrude=0.00012)
    base.finish_and_export("gpu.glb")


if __name__ == "__main__":
    main()
