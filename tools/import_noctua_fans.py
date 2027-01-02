"""Convert official Noctua NF-A12x15 and NF-A9x14 STEP-derived STL to GLB.

STEP conversion uses CadQuery on the remote build host. Blender only performs the
final browser-compatible GLB export. The resulting assets retain manufacturer
external dimensions and mounting geometry.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
sys.path.append("/home/shouss/.local/lib/python3.13/site-packages")
import bpy

OUT_DIR = Path(os.environ.get("RIGSTUDIO_ASSET_OUT", "/home/shouss/workspaces/tripletail/frontend/public/models"))
ASSET_DIR = Path(os.environ["NOCTUA_ASSET_DIR"])


def material(name: str, color: tuple[float, float, float]):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*color, 1.0)
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1.0)
    mat.node_tree.nodes["Principled BSDF"].inputs["Metallic"].default_value = 0.25
    mat.node_tree.nodes["Principled BSDF"].inputs["Roughness"].default_value = 0.42
    return mat


def import_stl(path: Path, out_name: str, color: tuple[float, float, float]) -> None:
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.wm.stl_import(filepath=str(path))
    imported = list(bpy.context.selected_objects)
    mat = material(out_name, color)
    for obj in imported:
        if obj.type == "MESH":
            obj.name = out_name
            obj.data.materials.clear()
            obj.data.materials.append(mat)
            obj.select_set(True)
    bpy.ops.object.select_all(action="SELECT")
    bpy.context.view_layer.objects.active = imported[0]
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(OUT_DIR / f"{out_name}.glb"), export_format="GLB", export_apply=True, export_materials="EXPORT", export_cameras=False, export_lights=False)
    print(f"exported {OUT_DIR / f'{out_name}.glb'}")


def main() -> None:
    import_stl(ASSET_DIR / "NF-A12x15_Public-Cad.stl", "noctua-nf-a12x15", (0.20, 0.23, 0.25))
    import_stl(ASSET_DIR / "NF-A9x14_Public-CAD.stl", "noctua-nf-a9x14", (0.20, 0.23, 0.25))


if __name__ == "__main__":
    main()
