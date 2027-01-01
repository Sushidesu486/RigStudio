# RigStudio glTF assets

The current hardware assets are generated and exported with Blender 4.3.2 by
`tools/build_blender_assets.py`. The builder keeps the shared RigStudio dimensions
and creates the visible frame, panels, mesh strips, handle, I/O, feet, cooler fins,
heatpipes, GPU shroud/fans, and SFX-L PSU details.

- `s300-pro.glb` uses the S300 Pro / KXRORS S300 envelope of 312 × 135 × 193 mm.
- `cpu.glb` is an AXP90-X53-style low-profile cooler sized 94.5 × 95 × 53 mm.
- `gpu.glb` is an SFF dual-fan graphics card sized 304 × 126 × 50 mm.
- `psu.glb` is an SFX-L power supply sized 125 × 100 × 63 mm.

The previous Tim 3D Studio S300 mesh and Mint sample CPU/GPU meshes remain useful
as references, but the files shipped by the application are the Blender-authored
parametric assets above. These are dimensioned engineering visualization assets,
not manufacturer CAD or a scan of a particular serial-numbered unit.
