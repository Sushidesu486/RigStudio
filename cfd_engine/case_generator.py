"""OpenFOAM case materialization from a validated RigStudio request."""
from __future__ import annotations

from pathlib import Path
import json
import os

from .geometry_builder import BoxPart, GeometryBuilder, GeometryManifest
from .model_assets import export_case_assets
from .schemas import SimulationRequest

_MPI_RANK_TIERS: dict[int, int] = {
    1: 16,
    2: 32,
    3: 64,
    4: 96,
}
_SINGLE_SOCKET_MAX_RANKS = 96


def recommended_mpi_ranks(refinement_level: int) -> int:
    """Return single-socket tiered MPI ranks (L1..L4 -> 16/32/64/96), capped by env."""
    clamped_level = max(1, min(4, int(refinement_level)))
    tier_ranks = _MPI_RANK_TIERS[clamped_level]
    raw_cap = (
        os.getenv("RIGSTUDIO_OPENFOAM_MPI_RANKS", "").strip()
        or os.getenv("THERMOITX_OPENFOAM_CPUS", "").strip()
    )
    cap = _SINGLE_SOCKET_MAX_RANKS
    if raw_cap:
        try:
            cap = max(1, min(_SINGLE_SOCKET_MAX_RANKS, int(raw_cap)))
        except ValueError:
            cap = _SINGLE_SOCKET_MAX_RANKS
    return max(1, min(tier_ranks, cap))


def open_vent_patches(request: SimulationRequest) -> list[str]:
    """Return the boundary patches that allow air exchange with ambient."""
    patches = ["bottom_vent", "top_vent"]
    if request.chassis.side_panel_open_area > 0.0:
        patches.extend(["side_panel_mb", "side_panel_gpu"])
    return patches


class CaseGenerator:
    def __init__(self, request: SimulationRequest):
        self.request = request

    def generate(self, case_dir: str | Path) -> tuple[Path, GeometryManifest]:
        case = Path(case_dir)
        for folder in ("0", "constant", "constant/triSurface", "system"):
            (case / folder).mkdir(parents=True, exist_ok=True)
        manifest = GeometryBuilder(self.request).write_stl(case / "constant/triSurface")
        self._write(case / "geometry.json", json.dumps(manifest.as_dict(), indent=2))
        self._write(
            case / "simulation_request.json",
            self.request.model_dump_json(indent=2),
        )
        eps = _residual_eps(self.request.convergence_profile)
        mpi_ranks = recommended_mpi_ranks(self.request.refinement_level)
        vents = open_vent_patches(self.request)
        self._write(
            case / "run_config.json",
            json.dumps(
                {
                    "mesh_mode": os.getenv("THERMOITX_MESH_MODE", "block").lower(),
                    "solver": "buoyantSimpleFoam",
                    "openfoam_image": os.getenv("THERMOITX_OPENFOAM_IMAGE"),
                    "convergence_profile": self.request.convergence_profile,
                    "residual_eps": eps,
                    "mpi_ranks": mpi_ranks,
                    "open_vent_patches": vents,
                },
                indent=2,
            ),
        )
        export_case_assets(case, manifest)
        self._write(case / "system/blockMeshDict", _block_mesh(self.request))
        self._write(case / "system/topoSetDict", _topo_set(manifest, self.request))
        self._write(case / "system/snappyHexMeshDict", _snappy(manifest, self.request))
        self._write(case / "system/decomposeParDict", _decompose_par_dict(mpi_ranks))
        self._write(case / "constant/fvOptions", _fv_options(self.request, manifest))
        self._write(case / "system/controlDict", _control_dict(self.request))
        self._write(case / "system/fvSchemes", _fv_schemes())
        self._write(case / "system/fvSolution", _fv_solution(self.request))
        self._write(case / "constant/thermophysicalProperties", _thermo())
        self._write(case / "constant/turbulenceProperties", _turbulence())
        self._write(case / "constant/g", _gravity())
        self._write(case / "0/U", _u_field(self.request))
        self._write(case / "0/T", _t_field(self.request))
        self._write(case / "0/p", _p_absolute_field())
        self._write(case / "0/p_rgh", _p_field(self.request))
        self._write(case / "0/alphat", _alphat_field(self.request))
        self._write(case / "0/k", _k_field(self.request))
        self._write(case / "0/omega", _omega_field(self.request))
        self._write(case / "0/nut", _nut_field(self.request))
        return case, manifest

    @staticmethod
    def _write(path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")


def _header(obj: str, cls: str = "dictionary") -> str:
    return (
        "FoamFile\n"
        "{\n"
        "    version     2.0;\n"
        "    format      ascii;\n"
        f"    class       {cls};\n"
        f"    object      {obj};\n"
        "}\n\n"
    )


def _side_panel_thickness_m(width_m: float) -> float:
    """Thin porous layer thickness adjacent to y=0 / y=W guaranteeing >= 1 cell layer."""
    return min(width_m * 0.25, max(0.008, (width_m / 27.0) * 1.2))


def _block_mesh(r: SimulationRequest) -> str:
    l, w, h = (
        r.chassis.length_mm / 1000.0,
        r.chassis.width_mm / 1000.0,
        r.chassis.height_mm / 1000.0,
    )
    side_type = "patch" if r.chassis.side_panel_open_area > 0.0 else "wall"
    return _header("blockMeshDict") + f'''scale 1;
vertices
(
    (0 0 0) ({l:.6f} 0 0) ({l:.6f} {w:.6f} 0) (0 {w:.6f} 0)
    (0 0 {h:.6f}) ({l:.6f} 0 {h:.6f}) ({l:.6f} {w:.6f} {h:.6f}) (0 {w:.6f} {h:.6f})
);
blocks
(
    hex (0 1 2 3 4 5 6 7) (62 27 38) simpleGrading (1 1 1)
);
edges ();
boundary
(
    front_wall
    {{
        type wall;
        faces ((3 0 4 7));
    }}
    rear_wall
    {{
        type wall;
        faces ((1 2 6 5));
    }}
    side_panel_mb
    {{
        type {side_type};
        faces ((0 1 5 4));
    }}
    side_panel_gpu
    {{
        type {side_type};
        faces ((2 3 7 6));
    }}
    bottom_vent
    {{
        type patch;
        faces ((0 3 2 1));
    }}
    top_vent
    {{
        type patch;
        faces ((4 5 6 7));
    }}
);
mergePatchPairs ();
'''


def _decompose_par_dict(mpi_ranks: int) -> str:
    return _header("decomposeParDict") + f'''numberOfSubdomains {mpi_ranks};

method          scotch;
'''


def _snappy(manifest: GeometryManifest, r: SimulationRequest) -> str:
    # Keep the outer chassis as the block-mesh boundary.  Raw glTF surfaces
    # refine the fluid mesh without removing the box-based source cells.
    surfaces = (
        ("cpu_model.stl", "cpu_model"),
        ("gpu_model.stl", "gpu_model"),
    )
    geometry = "\n".join(f'''    {filename} {{ type triSurfaceMesh; name {name}; }}''' for filename, name in surfaces)
    refinement_surfaces = "\n".join(
        f"        {name} {{ level ({r.refinement_level} {r.refinement_level}); patchInfo {{ type wall; }} }}"
        for _, name in surfaces
    )
    return _header("snappyHexMeshDict") + f'''castellatedMesh true;\nsnap true;\naddLayers false;\ngeometry\n{{\n{geometry}\n}}\ncastellatedMeshControls\n{{\n    maxLocalCells 500000; maxGlobalCells 2000000; minRefinementCells 10;\n    nCellsBetweenLevels 3; resolveFeatureAngle 30; features ();\n    refinementSurfaces\n    {{\n{refinement_surfaces}\n    }}\n    refinementRegions {{ }}\n    locationInMesh (0.01 0.01 0.01);\n    allowFreeStandingZoneFaces true;\n}}\nsnapControls {{ nSmoothPatch 5; tolerance 1.5; nSolveIter 50; nRelaxIter 8; }}\naddLayersControls {{ relativeSizes true; layers {{ }} expansionRatio 1.0 finalLayerThickness 0.3 minThickness 0.1 nGrow 0 featureAngle 60 slipFeatureAngle 30 nRelaxIter 3 nSmoothSurfaceNormals 1 nSmoothNormals 3 nSmoothThickness 10 maxFaceThicknessRatio 0.5 maxThicknessToMedialRatio 0.3 minMedialAxisAngleForConcave 90 nBufferCellsNoExtrude 0 nLayerIter 50; }}\nmeshQualityControls\n{{\n    maxNonOrtho 65;\n    maxBoundarySkewness 3.8;\n    maxInternalSkewness 3.5;\n    maxConcave 80;\n    minVol 1e-13;\n    minTetQuality 1e-9;\n    minArea -1;\n    minTwist 0.02;\n    minDeterminant 0.001;\n    minFaceWeight 0.02;\n    minVolRatio 0.01;\n    minTriangleTwist -1;\n    nSmoothScale 4;\n    errorReduction 0.75;\n}}\nmergeTolerance 1e-6;\n'''


def _side_panel_porosity_coeffs(open_area: float, thickness_m: float) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Compute anisotropic Darcy (d) and Forchheimer (f) coeffs scaling inversely with open_area."""
    sigma = max(0.02, min(0.95, float(open_area)))
    # Idelchik screen loss coefficient K = ((1 - sigma) / sigma)^2 spread over thickness_m
    loss_k = ((1.0 - sigma) / sigma) ** 2
    f_normal = max(0.5, loss_k / max(thickness_m, 1e-4))
    d_normal = 2.0e4 / (sigma ** 2)
    d_vec = (d_normal * 0.1, d_normal, d_normal * 0.1)
    f_vec = (f_normal * 0.1, f_normal, f_normal * 0.1)
    return d_vec, f_vec


def _porosity_block(name: str, zone: str, d_vec: tuple[float, float, float], f_vec: tuple[float, float, float]) -> str:
    return f'''{name}
{{
    type            explicitPorositySource;
    active          true;

    explicitPorositySourceCoeffs
    {{
        selectionMode   cellZone;
        cellZone        {zone};
        type            DarcyForchheimer;

        DarcyForchheimerCoeffs
        {{
            d   d [0 -2 0 0 0 0 0] ({d_vec[0]:.4g} {d_vec[1]:.4g} {d_vec[2]:.4g});
            f   f [0 -1 0 0 0 0 0] ({f_vec[0]:.4g} {f_vec[1]:.4g} {f_vec[2]:.4g});

            coordinateSystem
            {{
                type        cartesian;
                origin      (0 0 0);
                coordinateRotation
                {{
                    type    axesRotation;
                    e1      (1 0 0);
                    e2      (0 1 0);
                }}
            }}
        }}
    }}
}}'''


def _fv_options(r: SimulationRequest, manifest: GeometryManifest) -> str:
    option_blocks: list[str] = [
        f'''cpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone cpu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.cpu_watts:.3f} 0); }}
}}''',
        f'''gpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone gpu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.gpu_watts:.3f} 0); }}
}}''',
        f'''psuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone psu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.psu_watts:.3f} 0); }}
}}''',
    ]

    for panel, fans in (("top", r.hardware.top_fans), ("bottom", r.hardware.bottom_fans)):
        for idx, fan in enumerate(fans, start=1):
            if panel == "top":
                sign = 1 if fan.direction == "exhaust" else -1
            else:
                # Bottom panel sits at z=0: intake blows upward (+Z) into the case,
                # while exhaust blows downward (-Z) out through bottom_vent.
                sign = 1 if fan.direction == "intake" else -1
            acceleration = min(0.55, max(0.05, fan.rpm * 0.00025))
            option_blocks.append(
                f'''{panel}Fan{idx}
{{
    type vectorSemiImplicitSource;
    active {str(fan.enabled).lower()};
    selectionMode cellZone;
    cellZone {panel}_fan_{idx};
    volumeMode absolute;
    sources
    {{
        U ((0 0 {sign * acceleration:.5f}) 0);
    }}
}}'''
            )

    # CPU down-draft cooler fan driving air from the motherboard-side intake (+Y)
    # onto the CPU heatsink; enabling cpu_duct improves intake coupling and seals
    # lateral hot-air recirculation.
    base_cpu_accel = min(0.65, max(0.05, r.hardware.cpu_fan_rpm * 0.00022))
    duct_boost = 1.25 if r.chassis.cpu_duct else 1.0
    cpu_accel = base_cpu_accel * duct_boost
    option_blocks.append(
        f'''cpuFan
{{
    type vectorSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone cpu_fan_zone;
    volumeMode absolute;
    sources
    {{
        U ((0 {cpu_accel:.5f} 0) 0);
    }}
}}'''
    )

    if r.chassis.cpu_duct:
        # Anisotropic shroud between side_panel_mb and CPU fan: free flow along Y,
        # high viscous/inertial resistance along X and Z to block lateral leakage.
        option_blocks.append(
            _porosity_block(
                "cpuDuctShroud",
                "cpu_duct_zone",
                d_vec=(2.0e6, 0.0, 2.0e6),
                f_vec=(500.0, 0.0, 500.0),
            )
        )

    if r.chassis.side_panel_open_area > 0.0:
        width_m = r.chassis.width_mm / 1000.0
        thickness_m = _side_panel_thickness_m(width_m)
        d_vec, f_vec = _side_panel_porosity_coeffs(r.chassis.side_panel_open_area, thickness_m)
        option_blocks.append(_porosity_block("sidePanelMbPorosity", "side_panel_mb_zone", d_vec, f_vec))
        option_blocks.append(_porosity_block("sidePanelGpuPorosity", "side_panel_gpu_zone", d_vec, f_vec))

    # Solid flow obstructions for PSU body, motherboard PCB, and A4 midplane
    # so airflow routes around solid structures instead of passing straight through.
    solid_d = (1.0e8, 1.0e8, 1.0e8)
    solid_f = (1.0e4, 1.0e4, 1.0e4)
    option_blocks.append(_porosity_block("psuSolidObstruction", "psu_solid_zone", solid_d, solid_f))
    option_blocks.append(_porosity_block("motherboardSolidObstruction", "motherboard_solid_zone", solid_d, solid_f))
    option_blocks.append(_porosity_block("a4MidplaneObstruction", "a4_midplane_zone", solid_d, solid_f))

    return _header("fvOptions") + "\n".join(option_blocks) + "\n"


def _box_cell_zone_action(name: str, lo: tuple[float, float, float], hi: tuple[float, float, float]) -> str:
    return f'''    {{
        name {name};
        type cellSet;
        action new;
        source boxToCell;
        sourceInfo {{ box ({lo[0]:.8f} {lo[1]:.8f} {lo[2]:.8f}) ({hi[0]:.8f} {hi[1]:.8f} {hi[2]:.8f}); }}
    }}
    {{
        name {name};
        type cellZoneSet;
        action new;
        source setToCellZone;
        sourceInfo {{ set {name}; }}
    }}'''


def _clamp_box(
    lo: tuple[float, float, float],
    hi: tuple[float, float, float],
    bounds: tuple[float, float, float],
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    clamped_lo = tuple(max(0.0, min(bounds[i], lo[i])) for i in range(3))
    clamped_hi = tuple(max(clamped_lo[i], min(bounds[i], hi[i])) for i in range(3))
    return clamped_lo, clamped_hi  # type: ignore[return-value]


def _topo_set(manifest: GeometryManifest, r: SimulationRequest) -> str:
    actions: list[str] = []
    names = {"cpu_heat_source", "gpu_heat_source", "psu_heat_source", "top_fan_1", "top_fan_2", "bottom_fan_1", "bottom_fan_2"}
    source_margin = 5.0 if os.getenv("THERMOITX_MESH_MODE", "block").lower() == "snappy" else 0.0
    l, w, h = (
        r.chassis.length_mm / 1000.0,
        r.chassis.width_mm / 1000.0,
        r.chassis.height_mm / 1000.0,
    )
    bounds = (l, w, h)
    cpu_heatsink: BoxPart | None = None

    for part in manifest.parts:
        if part.name == "cpu_heatsink":
            cpu_heatsink = part
        if part.name not in names:
            continue
        margin = source_margin if "heat_source" in part.name else 0.0
        ox, oy, oz = ((value - margin) / 1000.0 for value in part.origin_mm)
        sx, sy, sz = ((value + 2.0 * margin) / 1000.0 for value in part.size_mm)
        lo, hi = _clamp_box((ox, oy, oz), (ox + sx, oy + sy, oz + sz), bounds)
        actions.append(_box_cell_zone_action(part.name, lo, hi))

    # CPU fan zone on the intake face of the CPU cooler
    if cpu_heatsink is not None:
        cx, cy, cz = (v / 1000.0 for v in cpu_heatsink.origin_mm)
        sx, sy, sz = (v / 1000.0 for v in cpu_heatsink.size_mm)
        fan_thick = min(0.018, max(0.010, sy * 0.35))
        fan_lo, fan_hi = _clamp_box((cx, cy, cz), (cx + sx, cy + fan_thick, cz + sz), bounds)
        actions.append(_box_cell_zone_action("cpu_fan_zone", fan_lo, fan_hi))

        if r.chassis.cpu_duct:
            duct_y2 = max(cy, 0.010)
            duct_lo, duct_hi = _clamp_box((cx, 0.0, cz), (cx + sx, duct_y2, cz + sz), bounds)
            actions.append(_box_cell_zone_action("cpu_duct_zone", duct_lo, duct_hi))

    # Porous side-panel resistance cellZones adjacent to y=0 and y=W
    if r.chassis.side_panel_open_area > 0.0:
        thickness_m = _side_panel_thickness_m(w)
        actions.append(_box_cell_zone_action("side_panel_mb_zone", (0.0, 0.0, 0.0), (l, thickness_m, h)))
        actions.append(_box_cell_zone_action("side_panel_gpu_zone", (0.0, w - thickness_m, 0.0), (l, w, h)))

    # Solid structural obstruction zones (minimum 1 base-mesh cell thick along Y)
    min_cell_y = max(w / 27.0, 0.0055)
    solid_zone_map = {
        "psu_unit": "psu_solid_zone",
        "motherboard_tray": "motherboard_solid_zone",
        "a4_midplane": "a4_midplane_zone",
    }
    for part in manifest.parts:
        zone_name = solid_zone_map.get(part.name)
        if not zone_name:
            continue
        ox, oy, oz = (value / 1000.0 for value in part.origin_mm)
        sx, sy, sz = (value / 1000.0 for value in part.size_mm)
        if sy < min_cell_y:
            cy = oy + sy / 2.0
            oy = cy - min_cell_y / 2.0
            sy = min_cell_y
        lo, hi = _clamp_box((ox, oy, oz), (ox + sx, oy + sy, oz + sz), bounds)
        actions.append(_box_cell_zone_action(zone_name, lo, hi))

    return _header("topoSetDict") + "actions\n(\n" + "\n".join(actions) + "\n);\n"


def _control_dict(r: SimulationRequest) -> str:
    vents = open_vent_patches(r)
    func_blocks = [
        '''    convergence
    {
        type                solverInfo;
        libs                ("libutilityFunctionObjects.so");
        fields              (U h p_rgh);
        writeResidualFields false;
    }''',
        '''    fieldExtremes
    {
        type                fieldMinMax;
        libs                ("libfieldFunctionObjects.so");
        mode                magnitude;
        fields              (T U);
        location            false;
        log                 true;
        executeAtStart      false;
        executeControl      timeStep;
        executeInterval     10;
        writeControl        timeStep;
        writeInterval       10;
    }''',
    ]
    for patch in vents:
        func_blocks.append(
            f'''    massFlux_{patch}
    {{
        type                surfaceFieldValue;
        libs                ("libfieldFunctionObjects.so");
        regionType          patch;
        name                {patch};
        operation           sum;
        fields              (phi);
        writeFields         false;
        log                 true;
        executeAtStart      false;
        executeControl      timeStep;
        executeInterval     10;
        writeControl        timeStep;
        writeInterval       10;
    }}'''
        )
        func_blocks.append(
            f'''    enthalpyFlux_{patch}
    {{
        type                surfaceFieldValue;
        libs                ("libfieldFunctionObjects.so");
        regionType          patch;
        name                {patch};
        operation           weightedSum;
        weightField         phi;
        fields              (h);
        writeFields         false;
        log                 true;
        executeAtStart      false;
        executeControl      timeStep;
        executeInterval     10;
        writeControl        timeStep;
        writeInterval       10;
    }}'''
        )
    functions_body = "\n".join(func_blocks)
    write_interval = min(100, max(1, r.max_steps))
    return _header("controlDict") + f'''application     buoyantSimpleFoam;
startFrom       startTime;
startTime       0;
stopAt          endTime;
endTime         {r.max_steps};
deltaT          1;
writeControl    timeStep;
writeInterval   {write_interval};
purgeWrite      0;
writeFormat     ascii;
writePrecision  8;
functions
{{
{functions_body}
}}
'''


def _thermo() -> str:
    return _header("thermophysicalProperties") + '''thermoType
{
    type heRhoThermo;
    mixture pureMixture;
    transport const;
    thermo hConst;
    equationOfState perfectGas;
    specie specie;
    energy sensibleEnthalpy;
}
mixture
{
    specie { molWeight 28.96; }
    thermodynamics { Cp 1004.4; Hf 0; }
    transport { mu 1.831e-05; Pr 0.705; }
}
'''


def _turbulence() -> str:
    return _header("turbulenceProperties") + '''simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }\n'''


def _gravity() -> str:
    return _header("g", "uniformDimensionedVectorField") + '''dimensions [0 1 -2 0 0 0 0]; value (0 0 -9.81);\n'''


def _format_boundary_field(r: SimulationRequest, wall_bc: str, open_bc: str) -> str:
    side_bc = open_bc if r.chassis.side_panel_open_area > 0.0 else wall_bc
    entries = [
        ("front_wall", wall_bc),
        ("rear_wall", wall_bc),
        ("side_panel_mb", side_bc),
        ("side_panel_gpu", side_bc),
        ("bottom_vent", open_bc),
        ("top_vent", open_bc),
        ('".*_model"', wall_bc),
    ]
    body = "\n".join(f"    {patch} {{ {bc} }}" for patch, bc in entries)
    return f"boundaryField\n{{\n{body}\n}}\n"


def _u_field(r: SimulationRequest) -> str:
    return (
        _header("U", "volVectorField")
        + "dimensions [0 1 -1 0 0 0 0];\n"
        + "internalField uniform (0 0 0);\n"
        + _format_boundary_field(
            r,
            wall_bc="type noSlip;",
            open_bc="type pressureInletOutletVelocity; value uniform (0 0 0);",
        )
    )


def _t_field(r: SimulationRequest) -> str:
    ambient_k = f"{r.thermal.ambient_c + 273.15:.3f}"
    return (
        _header("T", "volScalarField")
        + "dimensions [0 0 0 1 0 0 0];\n"
        + f"internalField uniform {ambient_k};\n"
        + _format_boundary_field(
            r,
            wall_bc="type zeroGradient;",
            open_bc=f"type inletOutlet; inletValue uniform {ambient_k}; value uniform {ambient_k};",
        )
    )


def _p_field(r: SimulationRequest) -> str:
    return (
        _header("p_rgh", "volScalarField")
        + "dimensions [1 -1 -2 0 0 0 0];\n"
        + "internalField uniform 1e5;\n"
        + _format_boundary_field(
            r,
            wall_bc="type fixedFluxPressure; value uniform 1e5;",
            open_bc="type prghTotalPressure; p0 uniform 1e5; value uniform 1e5;",
        )
    )


def _p_absolute_field() -> str:
    return (
        _header("p", "volScalarField")
        + "dimensions [1 -1 -2 0 0 0 0];\n"
        + "internalField uniform 1e5;\n"
        + 'boundaryField\n{\n    ".*" { type calculated; value uniform 1e5; }\n}\n'
    )


def _alphat_field(r: SimulationRequest) -> str:
    return (
        _header("alphat", "volScalarField")
        + "dimensions [1 -1 -1 0 0 0 0];\n"
        + "internalField uniform 0;\n"
        + _format_boundary_field(
            r,
            wall_bc="type compressible::alphatWallFunction; Prt 0.85; value uniform 0;",
            open_bc="type calculated; value uniform 0;",
        )
    )


def _k_field(r: SimulationRequest) -> str:
    return (
        _header("k", "volScalarField")
        + "dimensions [0 2 -2 0 0 0 0];\n"
        + "internalField uniform 0.01;\n"
        + _format_boundary_field(
            r,
            wall_bc="type kqRWallFunction; value uniform 0.01;",
            open_bc="type inletOutlet; inletValue uniform 0.01; value uniform 0.01;",
        )
    )


def _omega_field(r: SimulationRequest) -> str:
    return (
        _header("omega", "volScalarField")
        + "dimensions [0 0 -1 0 0 0 0];\n"
        + "internalField uniform 1;\n"
        + _format_boundary_field(
            r,
            wall_bc="type omegaWallFunction; value uniform 1;",
            open_bc="type inletOutlet; inletValue uniform 1; value uniform 1;",
        )
    )


def _nut_field(r: SimulationRequest) -> str:
    return (
        _header("nut", "volScalarField")
        + "dimensions [0 2 -1 0 0 0 0];\n"
        + "internalField uniform 0;\n"
        + _format_boundary_field(
            r,
            wall_bc="type nutkWallFunction; value uniform 0;",
            open_bc="type calculated; value uniform 0;",
        )
    )


def _fv_schemes() -> str:
    return _header("fvSchemes") + '''ddtSchemes { default steadyState; }
gradSchemes { default cellLimited Gauss linear 1; }
divSchemes
{
    default none;
    div(phi,U) bounded Gauss limitedLinear 0.2;
    energy bounded Gauss limitedLinear 0.2;
    div(phi,K) $energy;
    div(phi,h) $energy;
    turbulence bounded Gauss limitedLinear 0.2;
    div(phi,k) $turbulence;
    div(phi,epsilon) $turbulence;
    div(phi,omega) $turbulence;
    div(((rho*nuEff)*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear limited 0.5; }
interpolationSchemes { default linear; }
snGradSchemes { default limited 0.5; }
wallDist { method meshWave; }
'''


def _residual_eps(profile: str) -> dict[str, float]:
    if profile == "high":
        return {"p_rgh": 1e-5, "U": 1e-5, "h": 1e-6, "T": 1e-6, "k": 1e-5, "omega": 1e-5}
    return {"p_rgh": 1e-4, "U": 1e-4, "h": 1e-5, "T": 1e-5, "k": 1e-4, "omega": 1e-4}


def _fv_solution(request: SimulationRequest) -> str:
    eps = _residual_eps(request.convergence_profile)
    return _header("fvSolution") + f'''solvers
{{
    p_rgh {{ solver GAMG; tolerance 1e-7; relTol 0.01; smoother DICGaussSeidel; }}
    U {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
    h {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
    T {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
    k {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
    omega {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
    nut {{ solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }}
}}
SIMPLE
{{
    nNonOrthogonalCorrectors 1;
    pRefCell 0;
    pRefValue 1e5;
    residualControl
    {{
        p_rgh {eps["p_rgh"]:g};
        U {eps["U"]:g};
        h {eps["h"]:g};
        T {eps["T"]:g};
        k {eps["k"]:g};
        omega {eps["omega"]:g};
    }}
}}
relaxationFactors
{{
    equations {{ U 0.3; h 0.3; T 0.3; k 0.7; omega 0.7; }}
}}
'''
