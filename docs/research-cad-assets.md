# CAD/3D asset research for concrete RigStudio parts

Research date: 2027-01-02

This shortlist favors manufacturer-hosted files and manufacturer dimensions. The
URLs are public and can be used as provenance records in the asset manifest.
The files below should be downloaded on the build host, hashed, and kept under a
versioned asset directory. Do not silently substitute a similarly named model.

## Recommended concrete parts

| RigStudio role | Concrete part | Manufacturer evidence | Geometry / integration notes |
|---|---|---|---|
| Top fan ×2 | **Noctua NF-A12x15 PWM** | [Noctua downloads](https://www.noctua.at/en/products/nf-a12x15-pwm/downloads) exposes a public STEP CAD link. The [specification page](https://www.noctua.at/en/products/nf-a12x15-pwm/specifications) lists 120 × 120 × 15 mm, 105 × 105 mm mounting-hole spacing, 94.2 m³/h maximum airflow, 1.53 mm H₂O maximum static pressure, and 4-pin PWM. Direct CAD archive: [`NF-A12x15_Public-CAD.zip`](https://cdn.noctua.at/media/467a7543/NF-A12x15_Public-CAD.zip?download=true). | Use the 120 mm external envelope and 105 mm hole spacing for the two top fan cut-outs. Keep the 15 mm thickness in the visual and the 1.27 W / 12 V electrical values in the component metadata. |
| Bottom fan ×1 | **Noctua NF-A9x14 PWM** | [Noctua downloads](https://www.noctua.at/en/products/nf-a9x14-pwm/downloads) exposes a public STEP CAD link. The [specification page](https://www.noctua.at/en/products/nf-a9x14-pwm/specifications) lists 92 × 92 × 14 mm, 82.5 × 82.5 mm mounting-hole spacing, 50.5 m³/h maximum airflow, 1.64 mm H₂O maximum static pressure, and 4-pin PWM. Direct CAD archive: [`NF-A9x14_Public-CAD.zip`](https://cdn.noctua.at/media/66b0b5d3/NF-A9x14_Public-CAD.zip?download=true). | This is a real **92 mm** fan. The existing “90 mm” bottom mount must be changed to a 92 mm envelope and 82.5 mm hole spacing, or the part should be rejected as incompatible. Keep 14 mm nominal thickness, 15 mm with anti-vibration pads. |
| GPU | **Palit GeForce RTX 4060 Ti Dual OC 8GB** (product code `NE6406TT19P1-1060D`) | [Palit product page](https://www.palit.com/palit/vgapro.php?id=4848&lang=en&pn=NE6406TT19P1-1060D&tab=sp) gives the exact board size 249.9 × 123.5 × 40.1 mm, 2-slot height, 160 W board power, one 8-pin connector, and two 95 mm fans. Palit also publishes the official Maker CAD files for the RTX 4060 Ti Dual cover and backplate on [Palit Maker](https://eu.palit.com/maker/dual.php). Both archives contain OBJ, STL, and **STP** files. Direct archives are [`Maker_Creator_RTX40SDU_20240117.zip`](https://eu.palit.com/maker/download/Maker_Creator_RTX40SDU_20240117.zip) and [`Maker_Painting_RTX40SDU_20240117.zip`](https://eu.palit.com/maker/download/Maker_Painting_RTX40SDU_20240117.zip). | Use the Palit dimensions as the placement envelope. The Maker files are the manufacturer’s cover/backplate assets, not a complete PCB, heatsink, or motor assembly. Build the remaining PCB, fin stack, bracket, and dual 95 mm rotor as parametric solids constrained to the Palit envelope, and label the result as a Palit-based reconstruction. |
| Motherboard | **ASUS ROG STRIX B760-I GAMING WIFI** | [ASUS ROG tech specs](https://rog.asus.com/motherboards/rog-strix/rog-strix-b760-i-gaming-wifi-model/spec/) identifies the concrete board, LGA1700 socket, Intel B760 chipset, two DDR5 DIMM slots, one PCIe 5.0 x16 slot, two M.2 slots, four SATA ports, and Mini-ITX form factor **6.7 × 6.7 in (17 × 17 cm)**. ASUS’s [quick-start guide](https://dlcdnets.asus.com/pub/ASUS/mb/LGA1700/ROG_STRIX_B760-I_GAMING_WIFI/Q25037_ROG_STRIX_B760-I_GAMING_WIFI_QSG_v2_WEB.pdf?model=ROG+STRIX+B760-I+GAMING+WIFI) includes a top-down layout diagram with the 17.0 cm × 17.0 cm board dimensions, LGA1700 socket, DIMM slots, PCIe slot, I/O, M.2, SATA, CPU/CHA/AIO fan headers, and power connectors. | No public ASUS STEP/solid CAD download was located during this search. The recommended asset is a constrained parametric reconstruction using the ASUS layout diagram and 170 × 170 mm envelope. Preserve the source board name, revision, and “parametric reconstruction” status in the manifest. Do not present it as an ASUS factory CAD file. |

## Why these parts fit the S300 Pro layout

The current S300 Pro manifest uses a 310 × 134 × 205 mm envelope. The Palit GPU
is 249.9 mm long, 123.5 mm high, and 40.1 mm thick, so its manufacturer envelope
fits inside the chassis envelope with a 2-slot profile. The 170 × 170 mm ASUS board
matches the Mini-ITX standard and supplies the actual connector/socket arrangement
needed to place the CPU and PCIe card consistently. The two NF-A12x15 fans preserve
the current 120 mm top fan intent. The NF-A9x14 selection requires a manifest
change from a nominal 90 mm bottom fan to the actual 92 mm model.

## Asset status and fidelity boundary

- **Factory CAD available:** Noctua NF-A12x15 PWM and NF-A9x14 PWM STEP archives.
  Noctua states that the models accurately represent mounting and external
  dimensions while modifying some features to protect its IP. They are suitable
  for envelope, mounting, and visualization work. Record this limitation with
  each imported asset.
- **Manufacturer CAD available for external GPU parts:** Palit RTX 4060 Ti Dual
  Maker archives include OBJ, STL, and STP files for the cover and backplate.
  These files are intended for 3D editing/printing of the external cover. They do
  not document every internal GPU component, so the PCB, heatsink, bracket, and
  fan rotors need a constrained reconstruction.
- **Manufacturer dimensions/layout available:** ASUS ROG STRIX B760-I. ASUS
  publishes the board envelope and a detailed layout diagram. No factory STEP file
  was found in the public support/download pages during this search. Model the
  board as a named parametric reconstruction and retain the ASUS PDF as provenance.

For all imported/reconstructed assets, store a manifest record containing the
source URL, retrieval date, source model/SKU, nominal dimensions in millimetres,
asset format, SHA-256, and fidelity status (`manufacturer_cad`,
`manufacturer_external_3d`, or `parametric_reconstruction`). This keeps the
rendered model, CFD placement envelope, and provenance auditable.

## Suggested RigStudio manifest records

```json
[
  {
    "id": "fan.noctua.nf_a12x15_pwm",
    "source_model": "Noctua NF-A12x15 PWM",
    "asset_url": "https://cdn.noctua.at/media/467a7543/NF-A12x15_Public-CAD.zip?download=true",
    "dimensions_mm": [120, 120, 15],
    "mounting_hole_spacing_mm": [105, 105],
    "fidelity": "manufacturer_cad"
  },
  {
    "id": "fan.noctua.nf_a9x14_pwm",
    "source_model": "Noctua NF-A9x14 PWM",
    "asset_url": "https://cdn.noctua.at/media/66b0b5d3/NF-A9x14_Public-CAD.zip?download=true",
    "dimensions_mm": [92, 92, 14],
    "mounting_hole_spacing_mm": [82.5, 82.5],
    "fidelity": "manufacturer_cad"
  },
  {
    "id": "gpu.palit.rtx4060ti_dual_oc_8gb",
    "source_model": "Palit GeForce RTX 4060 Ti Dual OC 8GB",
    "product_code": "NE6406TT19P1-1060D",
    "dimensions_mm": [249.9, 123.5, 40.1],
    "power_w": 160,
    "fidelity": "manufacturer_external_3d"
  },
  {
    "id": "motherboard.asus.rog_strix_b760_i",
    "source_model": "ASUS ROG STRIX B760-I GAMING WIFI",
    "dimensions_mm": [170, 170],
    "socket": "LGA1700",
    "fidelity": "parametric_reconstruction"
  }
]
```
