# RigStudio glTF assets

The current hardware assets are generated and exported with Blender 4.3.2 by
`tools/build_blender_assets.py`. The builder keeps the shared RigStudio dimensions
and creates the visible frame, panels, mesh strips, handle, I/O, feet, cooler fins,
heatpipes, GPU shroud/fans, and SFX-L PSU details.

- `s300-pro.glb` uses the S300 Pro envelope of 310 × 134 × 205 mm for the body, with the handle and feet modeled as external parts.
- `motherboard.glb` is a Mini-ITX board with 170 × 170 mm mounting geometry, an LGA socket, DIMM slots, PCIe x16 slot, M.2 heatsink and rear I/O stack. It is placed vertically on the motherboard side of the A4 sandwich layout.
- `cpu.glb` is an AXP90-X53-style low-profile cooler sized 94.5 × 95 × 53 mm.
- `gpu.glb` is a Palit GeForce RTX 4060 Ti Dual OC 8GB constrained reconstruction sized 249.9 × 123.5 × 40.1 mm. Palit Maker cover and backplate STEP provenance is recorded in `docs/research-cad-assets.md`.
- `psu.glb` is an SFX-L power supply sized 125 × 100 × 63 mm.

The previous Tim 3D Studio S300 mesh and Mint sample CPU/GPU meshes remain useful
as references, but the files shipped by the application are the Blender-authored
parametric assets above. These are dimensioned engineering visualization assets,
not manufacturer CAD or a scan of a particular serial-numbered unit.
