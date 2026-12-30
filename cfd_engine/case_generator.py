"""OpenFOAM case materialization from a validated ThermoITX request."""
from __future__ import annotations

from pathlib import Path
import json

from .geometry_builder import GeometryBuilder, GeometryManifest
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
        self._write(case / "system/blockMeshDict", _block_mesh(self.request))
        self._write(case / "system/snappyHexMeshDict", _snappy(manifest, self.request))
        self._write(case / "constant/fvOptions", _fv_options(self.request, manifest))
        self._write(case / "system/controlDict", _control_dict(self.request))
        self._write(case / "system/fvSchemes", _fv_schemes())
        self._write(case / "system/fvSolution", _fv_solution())
        self._write(case / "constant/thermophysicalProperties", _thermo())
        self._write(case / "constant/turbulenceProperties", _turbulence())
        self._write(case / "0/U", _u_field())
        self._write(case / "0/T", _t_field(self.request.thermal.ambient_c))
        self._write(case / "0/p_rgh", _p_field())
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
    return _header("blockMeshDict") + f'''convertToMeters 1;\nvertices\n(\n    (0 0 0) ({l:.6f} 0 0) ({l:.6f} {w:.6f} 0) (0 {w:.6f} 0)\n    (0 0 {h:.6f}) ({l:.6f} 0 {h:.6f}) ({l:.6f} {w:.6f} {h:.6f}) (0 {w:.6f} {h:.6f})\n);\nblocks ((hex (0 1 2 3 4 5 6 7) (62 27 38) simpleGrading (1 1 1)));\nedges ();\nboundary\n(\n    enclosure {{ type wall; faces ((0 3 2 1) (4 5 6 7) (0 1 5 4) (1 2 6 5) (2 3 7 6) (3 0 4 7)); }}\n);\nmergePatchPairs ();\n'''


def _snappy(manifest: GeometryManifest, r: SimulationRequest) -> str:
    geometry = "\n".join(f'''    {p.name} {{ type triSurfaceMesh; name {p.name}; }}''' for p in manifest.parts)
    refinement = "\n".join(
        f"        {p.name} {{ mode inside; levels ((1E15 {r.refinement_level})); cellZone {p.name}; cellZoneInside inside; }}"
        for p in manifest.parts
        if "heat" in p.name or "fan" in p.name or "heatsink" in p.name
    )
    surfaces = "\n".join(f"        {p.name} {{ level ({r.refinement_level} {r.refinement_level}); patchInfo {{ type wall; }} }}" for p in manifest.parts)
    return _header("snappyHexMeshDict") + f'''castellatedMesh true;\nsnap true;\naddLayers false;\ngeometry\n{{\n{geometry}\n}}\ncastellatedMeshControls\n{{\n    maxLocalCells 200000; maxGlobalCells 1000000; minRefinementCells 10;\n    nCellsBetweenLevels 3; resolveFeatureAngle 30;\n    refinementSurfaces\n    {{\n{surfaces}\n    }}\n    refinementRegions\n    {{\n{refinement}\n    }}\n    locationInMesh (0.01 0.01 0.01);\n    allowFreeStandingZoneFaces true;\n}}\nsnapControls {{ nSmoothPatch 3; tolerance 2.0; nSolveIter 30; nRelaxIter 5; }}\nmergeTolerance 1e-6;\n'''



def _fv_options(r: SimulationRequest, manifest: GeometryManifest) -> str:
    cpu_v = 0.061 * 0.061 * 0.04
    gpu_v = (r.hardware.gpu_length_mm - 10) / 1000 * (r.hardware.gpu_width_mm - 26) / 1000 * (r.hardware.gpu_height_mm - 8) / 1000
    psu_v = (r.hardware.psu_length_mm - 16) / 1000 * (r.hardware.psu_width_mm - 16) / 1000 * (r.hardware.psu_height_mm - 16) / 1000
    fan_lines = []
    for panel, fans in (("top", r.hardware.top_fans), ("bottom", r.hardware.bottom_fans)):
        for idx, fan in enumerate(fans, start=1):
            sign = 1 if fan.direction == "exhaust" else -1
            fan_lines.append(f'''{panel}Fan{idx}\n{{\n    type vectorCodedSource;\n    active {str(fan.enabled).lower()};\n    selectionMode cellZone;\n    cellZone {panel}_fan_{idx};\n    fields (U);\n    codeAddSup\n    #{{\n        const scalar rpm = {fan.rpm};\n        eqn.source() += vector(0, 0, {sign} * rpm * 0.00035);\n    #}}\n}}''')
    return _header("fvOptions") + f'''cpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone cpu_heat_source;
    volumeMode absolute;
    injectionRateSuSp {{ T ({r.thermal.cpu_watts / cpu_v:.3f} 0); }}
}}
gpuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone gpu_heat_source;
    volumeMode absolute;
    injectionRateSuSp {{ T ({r.thermal.gpu_watts / gpu_v:.3f} 0); }}
}}
psuHeat
{{
    type scalarSemiImplicitSource;
    active true;
    selectionMode cellZone;
    cellZone psu_heat_source;
    volumeMode absolute;
    injectionRateSuSp {{ T ({r.thermal.psu_watts / psu_v:.3f} 0); }}
}}
{chr(10).join(fan_lines)}
'''


def _control_dict(r: SimulationRequest) -> str:
    return _header("controlDict") + f'''application     buoyantSimpleFoam;\nstartFrom       startTime; startTime 0; stopAt endTime; endTime {r.max_steps}; deltaT 1;\nwriteControl    timeStep; writeInterval 100; purgeWrite 0;\nwriteFormat     ascii; writePrecision 8;\nfunctions\n{{\n    residuals {{ type residuals; libs ("libutilityFunctionObjects.so"); fields (U T p_rgh); }}\n    convergence {{ type solverInfo; libs ("libutilityFunctionObjects.so"); writeResidualFields false; }}\n}}\n'''


def _thermo() -> str:
    return _header("thermophysicalProperties") + '''thermoType { type hePsiThermo; mixture pureMixture; transport const; thermo hConst; equationOfState perfectGas; specie specie; energy sensibleEnthalpy; }\nmixture { specie { molWeight 28.96; } thermodynamics { Cp 1007; Hf 0; } transport { mu 1.8e-05; Pr 0.71; } }\n'''


def _turbulence() -> str:
    return _header("turbulenceProperties") + '''simulationType RAS;\nRAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }\n'''


def _u_field() -> str:
    return _header("U", "volVectorField") + '''dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0); boundaryField { enclosure { type noSlip; } }\n'''


def _t_field(ambient: float) -> str:
    return _header("T", "volScalarField") + f'''dimensions [0 0 0 1 0 0 0]; internalField uniform {ambient + 273.15:.3f}; boundaryField {{ enclosure {{ type zeroGradient; }} }}\n'''


def _p_field() -> str:
    return _header("p_rgh", "volScalarField") + '''dimensions [1 -1 -2 0 0 0 0]; internalField uniform 0; boundaryField { enclosure { type fixedFluxPressure; value uniform 0; } }\n'''


def _k_field() -> str:
    return _header("k", "volScalarField") + '''dimensions [0 2 -2 0 0 0 0]; internalField uniform 0.01; boundaryField { enclosure { type kqRWallFunction; value uniform 0.01; } }\n'''


def _omega_field() -> str:
    return _header("omega", "volScalarField") + '''dimensions [0 0 -1 0 0 0 0]; internalField uniform 1; boundaryField { enclosure { type omegaWallFunction; value uniform 1; } }\n'''


def _nut_field() -> str:
    return _header("nut", "volScalarField") + '''dimensions [0 2 -1 0 0 0 0]; internalField uniform 0; boundaryField { enclosure { type nutkWallFunction; value uniform 0; } }\n'''


def _fv_schemes() -> str:
    return _header("fvSchemes") + '''ddtSchemes { default steadyState; }
gradSchemes { default cellLimited Gauss linear 1; }
divSchemes
{
    default none;
    div(phi,U) bounded Gauss linearUpwind grad(U);
    div(phi,T) bounded Gauss upwind;
    div(phi,k) bounded Gauss upwind;
    div(phi,omega) bounded Gauss upwind;
    div((muEff*dev2(T(grad(U))))) Gauss linear;
}
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }
'''


def _fv_solution() -> str:
    return _header("fvSolution") + '''solvers
{
    p_rgh { solver GAMG; tolerance 1e-7; relTol 0.1; smoother GaussSeidel; }
    U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
    T { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
    k { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
    omega { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
    nut { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.1; }
}
SIMPLE
{
    nNonOrthogonalCorrectors 0;
    residualControl
    {
        p_rgh 1e-4;
        U 1e-4;
        T 1e-4;
        k 1e-4;
        omega 1e-4;
    }
}
relaxationFactors
{
    equations { U 0.7; T 0.7; k 0.7; omega 0.7; }
}
'''
