"""OpenFOAM case materialization from a validated ThermoITX request."""
from __future__ import annotations

from pathlib import Path
import json
import os

from .geometry_builder import GeometryBuilder, GeometryManifest
from .model_assets import export_case_assets
from .schemas import SimulationRequest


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
        self._write(
            case / "run_config.json",
            json.dumps(
                {
                    "mesh_mode": os.getenv("THERMOITX_MESH_MODE", "block").lower(),
                    "solver": "buoyantSimpleFoam",
                    "openfoam_image": os.getenv("THERMOITX_OPENFOAM_IMAGE"),
                    "convergence_profile": self.request.convergence_profile,
                    "residual_eps": eps,
                },
                indent=2,
            ),
        )
        export_case_assets(case, manifest)
        self._write(case / "system/blockMeshDict", _block_mesh(self.request))
        self._write(case / "system/topoSetDict", _topo_set(manifest))
        self._write(case / "system/snappyHexMeshDict", _snappy(manifest, self.request))
        self._write(case / "constant/fvOptions", _fv_options(self.request, manifest))
        self._write(case / "system/controlDict", _control_dict(self.request))
        self._write(case / "system/fvSchemes", _fv_schemes())
        self._write(case / "system/fvSolution", _fv_solution(self.request))
        self._write(case / "constant/thermophysicalProperties", _thermo())
        self._write(case / "constant/turbulenceProperties", _turbulence())
        self._write(case / "constant/g", _gravity())
        self._write(case / "0/U", _u_field())
        self._write(case / "0/T", _t_field(self.request.thermal.ambient_c))
        self._write(case / "0/p", _p_absolute_field())
        self._write(case / "0/p_rgh", _p_field())
        self._write(case / "0/alphat", _alphat_field())
        self._write(case / "0/k", _k_field())
        self._write(case / "0/omega", _omega_field())
        self._write(case / "0/nut", _nut_field())
        return case, manifest

    @staticmethod
    def _write(path: Path, content: str) -> None:
        path.write_text(content, encoding="utf-8")


def _header(obj: str, cls: str = "dictionary") -> str:
    return f'''FoamFile\n{{\n    version     2.0;\n    format      ascii;\n    class       {cls};\n    object      {obj};\n}}\n\n'''


def _block_mesh(r: SimulationRequest) -> str:
    l, w, h = (r.chassis.length_mm / 1000, r.chassis.width_mm / 1000, r.chassis.height_mm / 1000)
    return _header("blockMeshDict") + f'''scale 1;\nvertices\n(\n    (0 0 0) ({l:.6f} 0 0) ({l:.6f} {w:.6f} 0) (0 {w:.6f} 0)\n    (0 0 {h:.6f}) ({l:.6f} 0 {h:.6f}) ({l:.6f} {w:.6f} {h:.6f}) (0 {w:.6f} {h:.6f})\n);\nblocks\n(\n    hex (0 1 2 3 4 5 6 7) (62 27 38) simpleGrading (1 1 1)\n);\nedges ();\nboundary\n(\n    walls {{ type wall; faces ((0 3 2 1) (4 5 6 7) (0 1 5 4) (1 2 6 5) (2 3 7 6) (3 0 4 7)); }}\n);\nmergePatchPairs ();\n'''


def _snappy(manifest: GeometryManifest, r: SimulationRequest) -> str:
    # Keep the outer chassis as the block-mesh boundary.  Raw glTF surfaces
    # refine the fluid mesh without removing the box-based source cells.
    surfaces = (
        ("cpu_model.stl", "cpu_model"),
        ("gpu_model.stl", "gpu_model"),
    )
    geometry = "\n".join(f'''    {filename} {{ type triSurfaceMesh; name {name}; }}''' for filename, name in surfaces)
    refinement_surfaces = "\n".join(f"        {name} {{ level ({r.refinement_level} {r.refinement_level}); patchInfo {{ type wall; }} }}" for _, name in surfaces)
    return _header("snappyHexMeshDict") + f'''castellatedMesh true;\nsnap true;\naddLayers false;\ngeometry\n{{\n{geometry}\n}}\ncastellatedMeshControls\n{{\n    maxLocalCells 200000; maxGlobalCells 1000000; minRefinementCells 10;\n    nCellsBetweenLevels 3; resolveFeatureAngle 30; features ();\n    refinementSurfaces\n    {{\n{refinement_surfaces}\n    }}\n    refinementRegions {{ }}\n    locationInMesh (0.01 0.01 0.01);\n    allowFreeStandingZoneFaces true;\n}}\nsnapControls {{ nSmoothPatch 3; tolerance 2.0; nSolveIter 30; nRelaxIter 5; }}\naddLayersControls {{ relativeSizes true; layers {{ }} expansionRatio 1.0 finalLayerThickness 0.3 minThickness 0.1 nGrow 0 featureAngle 60 slipFeatureAngle 30 nRelaxIter 3 nSmoothSurfaceNormals 1 nSmoothNormals 3 nSmoothThickness 10 maxFaceThicknessRatio 0.5 maxThicknessToMedialRatio 0.3 minMedialAxisAngleForConcave 90 nBufferCellsNoExtrude 0 nLayerIter 50; }}\nmeshQualityControls\n{{\n    maxNonOrtho 65;\n    maxBoundarySkewness 20;\n    maxInternalSkewness 4;\n    maxConcave 80;\n    minVol 1e-13;\n    minTetQuality 1e-9;\n    minArea -1;\n    minTwist 0.02;\n    minDeterminant 0.001;\n    minFaceWeight 0.02;\n    minVolRatio 0.01;\n    minTriangleTwist -1;\n    nSmoothScale 4;\n    errorReduction 0.75;\n}}\nmergeTolerance 1e-6;\n'''



def _fv_options(r: SimulationRequest, manifest: GeometryManifest) -> str:
    fan_lines = []
    for panel, fans in (("top", r.hardware.top_fans), ("bottom", r.hardware.bottom_fans)):
        for idx, fan in enumerate(fans, start=1):
            sign = 1 if fan.direction == "exhaust" else -1
            acceleration = min(0.55, max(0.05, fan.rpm * 0.00025))
            fan_lines.append(f'''{panel}Fan{idx}\n{{\n    type vectorSemiImplicitSource;\n    active {str(fan.enabled).lower()};\n    selectionMode cellZone;\n    cellZone {panel}_fan_{idx};\n    volumeMode absolute;\n    sources\n    {{\n        U ((0 0 {sign * acceleration:.5f}) 0);\n    }}\n}}''')
    return _header("fvOptions") + f'''cpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone cpu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.cpu_watts:.3f} 0); }}
}}
gpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone gpu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.gpu_watts:.3f} 0); }}
}}
psuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone psu_heat_source;
    volumeMode absolute;
    sources {{ h ({r.thermal.psu_watts:.3f} 0); }}
}}
{chr(10).join(fan_lines)}
'''


def _topo_set(manifest: GeometryManifest) -> str:
    actions: list[str] = []
    names = {"cpu_heat_source", "gpu_heat_source", "psu_heat_source", "top_fan_1", "top_fan_2", "bottom_fan_1", "bottom_fan_2"}
    source_margin = 5.0 if os.getenv("THERMOITX_MESH_MODE", "block").lower() == "snappy" else 0.0
    for part in manifest.parts:
        if part.name not in names:
            continue
        margin = source_margin if "heat_source" in part.name else 0.0
        ox, oy, oz = ((value - margin) / 1000 for value in part.origin_mm)
        sx, sy, sz = ((value + 2 * margin) / 1000 for value in part.size_mm)
        x2, y2, z2 = ox + sx, oy + sy, oz + sz
        actions.append(f'''    {{
        name {part.name};
        type cellSet;
        action new;
        source boxToCell;
        sourceInfo {{ box ({ox:.8f} {oy:.8f} {oz:.8f}) ({x2:.8f} {y2:.8f} {z2:.8f}); }}
    }}
    {{
        name {part.name};
        type cellZoneSet;
        action new;
        source setToCellZone;
        sourceInfo {{ set {part.name}; }}
    }}''')
    return _header("topoSetDict") + "actions\n(\n" + "\n".join(actions) + "\n);\n"


def _control_dict(r: SimulationRequest) -> str:
    return _header("controlDict") + f'''application     buoyantSimpleFoam;\nstartFrom       startTime; startTime 0; stopAt endTime; endTime {r.max_steps}; deltaT 1;\nwriteControl    timeStep; writeInterval 100; purgeWrite 0;\nwriteFormat     ascii; writePrecision 8;\nfunctions\n{{\n    convergence {{ type solverInfo; libs ("libutilityFunctionObjects.so"); fields (U T p_rgh); writeResidualFields false; }}\n}}\n'''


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


def _u_field() -> str:
    return _header("U", "volVectorField") + '''dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0); boundaryField { walls { type noSlip; } ".*" { type noSlip; } }\n'''


def _t_field(ambient: float) -> str:
    return _header("T", "volScalarField") + f'''dimensions [0 0 0 1 0 0 0]; internalField uniform {ambient + 273.15:.3f}; boundaryField {{ walls {{ type zeroGradient; }} ".*" {{ type zeroGradient; }} }}\n'''


def _p_field() -> str:
    return _header("p_rgh", "volScalarField") + '''dimensions [1 -1 -2 0 0 0 0]; internalField uniform 0; boundaryField { walls { type fixedFluxPressure; value uniform 0; } ".*" { type fixedFluxPressure; value uniform 0; } }\n'''


def _p_absolute_field() -> str:
    return _header("p", "volScalarField") + '''dimensions [1 -1 -2 0 0 0 0]; internalField uniform 1e5; boundaryField { walls { type calculated; value uniform 1e5; } ".*" { type calculated; value uniform 1e5; } }\n'''


def _alphat_field() -> str:
    return _header("alphat", "volScalarField") + '''dimensions [1 -1 -1 0 0 0 0]; internalField uniform 0; boundaryField { walls { type compressible::alphatWallFunction; Prt 0.85; value uniform 0; } ".*" { type compressible::alphatWallFunction; Prt 0.85; value uniform 0; } }\n'''


def _k_field() -> str:
    return _header("k", "volScalarField") + '''dimensions [0 2 -2 0 0 0 0]; internalField uniform 0.01; boundaryField { walls { type kqRWallFunction; value uniform 0.01; } ".*" { type kqRWallFunction; value uniform 0.01; } }\n'''


def _omega_field() -> str:
    return _header("omega", "volScalarField") + '''dimensions [0 0 -1 0 0 0 0]; internalField uniform 1; boundaryField { walls { type omegaWallFunction; value uniform 1; } ".*" { type omegaWallFunction; value uniform 1; } }\n'''


def _nut_field() -> str:
    return _header("nut", "volScalarField") + '''dimensions [0 2 -1 0 0 0 0]; internalField uniform 0; boundaryField { walls { type nutkWallFunction; value uniform 0; } ".*" { type nutkWallFunction; value uniform 0; } }\n'''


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
laplacianSchemes { default Gauss linear orthogonal; }
interpolationSchemes { default linear; }
snGradSchemes { default orthogonal; }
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
    nNonOrthogonalCorrectors 0;
    pRefCell 0;
    pRefValue 0;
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
