from __future__ import annotations

import json
from pathlib import Path
import re
from statistics import pvariance
from types import SimpleNamespace

import pytest

from cfd_engine.case_generator import CaseGenerator, recommended_mpi_ranks
from cfd_engine.post_processor import PostProcessor, _fallback_mesh_lines, _polydata_lines
from cfd_engine.runner import (
    SimulationRunner,
    SimulationStageError,
    build_solve_shell_command,
    required_cell_zones,
    validate_check_mesh_log,
    validate_topo_set_log,
)
from cfd_engine.schemas import SimulationRequest


def _extract_block(text: str, name: str) -> str:
    match = re.search(rf"\b{re.escape(name)}\s*\{{([^}}]*)\}}", text, flags=re.DOTALL)
    assert match is not None, f"Block '{name}' not found"
    return match.group(1)


def _extract_porosity_y(fv_options: str, block_name: str, coeff: str) -> float:
    pattern = (
        rf"{re.escape(block_name)}\s*\{{.*?{coeff}\s+{coeff}\s+\[[^\]]+\]\s+"
        r"\(([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\);"
    )
    match = re.search(pattern, fv_options, flags=re.DOTALL)
    assert match is not None, f"Porosity coeff '{coeff}' not found in '{block_name}'"
    return float(match.group(2))


def test_blockmesh_six_patches_and_open_vent_bcs(tmp_path: Path):
    request = SimulationRequest()
    request.thermal.ambient_c = 24.0
    case, _ = CaseGenerator(request).generate(tmp_path / "open-case")

    block_mesh = (case / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "walls {" not in block_mesh
    for patch in ("front_wall", "rear_wall", "side_panel_mb", "side_panel_gpu", "bottom_vent", "top_vent"):
        assert patch in block_mesh
    assert "type wall;" in _extract_block(block_mesh, "front_wall")
    assert "type wall;" in _extract_block(block_mesh, "rear_wall")
    assert "type patch;" in _extract_block(block_mesh, "side_panel_mb")
    assert "type patch;" in _extract_block(block_mesh, "side_panel_gpu")
    assert "type patch;" in _extract_block(block_mesh, "bottom_vent")
    assert "type patch;" in _extract_block(block_mesh, "top_vent")

    u_text = (case / "0" / "U").read_text(encoding="utf-8")
    t_text = (case / "0" / "T").read_text(encoding="utf-8")
    p_rgh_text = (case / "0" / "p_rgh").read_text(encoding="utf-8")
    k_text = (case / "0" / "k").read_text(encoding="utf-8")
    omega_text = (case / "0" / "omega").read_text(encoding="utf-8")
    nut_text = (case / "0" / "nut").read_text(encoding="utf-8")
    alphat_text = (case / "0" / "alphat").read_text(encoding="utf-8")

    for wall_patch in ("front_wall", "rear_wall"):
        assert "type noSlip;" in _extract_block(u_text, wall_patch)
        assert "type zeroGradient;" in _extract_block(t_text, wall_patch)
        assert "type fixedFluxPressure;" in _extract_block(p_rgh_text, wall_patch)
        assert "kqRWallFunction" in _extract_block(k_text, wall_patch)
        assert "omegaWallFunction" in _extract_block(omega_text, wall_patch)
        assert "nutkWallFunction" in _extract_block(nut_text, wall_patch)
        assert "compressible::alphatWallFunction" in _extract_block(alphat_text, wall_patch)

    assert '".*_model" { type noSlip; }' in u_text
    assert '".*_model" { type zeroGradient; }' in t_text
    assert '".*_model" { type fixedFluxPressure;' in p_rgh_text

    ambient_k = f"{24.0 + 273.15:.3f}"
    for open_patch in ("side_panel_mb", "side_panel_gpu", "bottom_vent", "top_vent"):
        assert "type pressureInletOutletVelocity;" in _extract_block(u_text, open_patch)
        t_block = _extract_block(t_text, open_patch)
        assert "type inletOutlet;" in t_block
        assert f"inletValue uniform {ambient_k};" in t_block
        p_block = _extract_block(p_rgh_text, open_patch)
        assert "type prghTotalPressure;" in p_block
        assert "p0 uniform 1e5;" in p_block
        assert "type inletOutlet;" in _extract_block(k_text, open_patch)
        assert "type inletOutlet;" in _extract_block(omega_text, open_patch)
        assert "type calculated;" in _extract_block(nut_text, open_patch)
        assert "type calculated;" in _extract_block(alphat_text, open_patch)

    assert "internalField uniform 1e5;" in p_rgh_text

    fv_options = (case / "constant" / "fvOptions").read_text(encoding="utf-8")
    # Default bottom_fan_1 is intake at z=0 -> must push upward (+Z)
    bottom_fan_match = re.search(r"bottomFan1\s*\{.*?U\s*\(\(0 0 ([0-9.eE+-]+)\)", fv_options, flags=re.DOTALL)
    assert bottom_fan_match is not None and float(bottom_fan_match.group(1)) > 0.0
    assert "psuSolidObstruction" in fv_options
    assert "motherboardSolidObstruction" in fv_options
    assert "a4MidplaneObstruction" in fv_options

    fv_solution = (case / "system" / "fvSolution").read_text(encoding="utf-8")
    assert "nNonOrthogonalCorrectors 1;" in fv_solution
    assert "pRefValue 1e5;" in fv_solution

    control_dict = (case / "system" / "controlDict").read_text(encoding="utf-8")
    assert "fields              (U h p_rgh);" in control_dict
    assert "type                fieldMinMax;" in control_dict
    assert "massFlux_top_vent" in control_dict
    assert "enthalpyFlux_top_vent" in control_dict
    assert "operation           weightedSum;" in control_dict
    assert "weightField         phi;" in control_dict


def test_side_panel_open_area_changes_boundaries_and_porosity(tmp_path: Path):
    req_closed = SimulationRequest()
    req_closed.chassis.side_panel_open_area = 0.0
    case_closed, _ = CaseGenerator(req_closed).generate(tmp_path / "closed")

    req_mid = SimulationRequest()
    req_mid.chassis.side_panel_open_area = 0.42
    case_mid, _ = CaseGenerator(req_mid).generate(tmp_path / "mid")

    req_wide = SimulationRequest()
    req_wide.chassis.side_panel_open_area = 0.8
    case_wide, _ = CaseGenerator(req_wide).generate(tmp_path / "wide")

    # open_area == 0 treats side panels as solid walls with no porous resistance zones
    bm_closed = (case_closed / "system" / "blockMeshDict").read_text(encoding="utf-8")
    assert "type wall;" in _extract_block(bm_closed, "side_panel_mb")
    assert "type wall;" in _extract_block(bm_closed, "side_panel_gpu")
    u_closed = (case_closed / "0" / "U").read_text(encoding="utf-8")
    t_closed = (case_closed / "0" / "T").read_text(encoding="utf-8")
    p_closed = (case_closed / "0" / "p_rgh").read_text(encoding="utf-8")
    assert "type noSlip;" in _extract_block(u_closed, "side_panel_mb")
    assert "type zeroGradient;" in _extract_block(t_closed, "side_panel_gpu")
    assert "type fixedFluxPressure;" in _extract_block(p_closed, "side_panel_mb")
    fv_closed = (case_closed / "constant" / "fvOptions").read_text(encoding="utf-8")
    assert "sidePanelMbPorosity" not in fv_closed
    assert "side_panel_mb_zone" not in (case_closed / "system" / "topoSetDict").read_text(encoding="utf-8")

    # open_area 0.42 vs 0.8: lower open area => strictly higher Darcy & Forchheimer resistance
    fv_mid = (case_mid / "constant" / "fvOptions").read_text(encoding="utf-8")
    fv_wide = (case_wide / "constant" / "fvOptions").read_text(encoding="utf-8")
    assert "explicitPorositySource" in fv_mid
    assert "DarcyForchheimer" in fv_mid
    assert "side_panel_mb_zone" in (case_mid / "system" / "topoSetDict").read_text(encoding="utf-8")
    assert "side_panel_gpu_zone" in (case_mid / "system" / "topoSetDict").read_text(encoding="utf-8")

    d_mid = _extract_porosity_y(fv_mid, "sidePanelMbPorosity", "d")
    d_wide = _extract_porosity_y(fv_wide, "sidePanelMbPorosity", "d")
    f_mid = _extract_porosity_y(fv_mid, "sidePanelMbPorosity", "f")
    f_wide = _extract_porosity_y(fv_wide, "sidePanelMbPorosity", "f")
    assert d_mid > d_wide > 0
    assert f_mid > f_wide > 0


def test_cpu_duct_and_cpu_fan_rpm_wire_into_case_dictionaries(tmp_path: Path):
    req_low_no_duct = SimulationRequest()
    req_low_no_duct.chassis.cpu_duct = False
    req_low_no_duct.hardware.cpu_fan_rpm = 1000
    case_low, _ = CaseGenerator(req_low_no_duct).generate(tmp_path / "low_no_duct")

    req_high_no_duct = SimulationRequest()
    req_high_no_duct.chassis.cpu_duct = False
    req_high_no_duct.hardware.cpu_fan_rpm = 2600
    case_high, _ = CaseGenerator(req_high_no_duct).generate(tmp_path / "high_no_duct")

    req_high_duct = SimulationRequest()
    req_high_duct.chassis.cpu_duct = True
    req_high_duct.hardware.cpu_fan_rpm = 2600
    case_duct, _ = CaseGenerator(req_high_duct).generate(tmp_path / "high_duct")

    def _cpu_fan_uy(case_dir: Path) -> float:
        text = (case_dir / "constant" / "fvOptions").read_text(encoding="utf-8")
        match = re.search(r"cpuFan\s*\{.*?U\s*\(\(0\s+([0-9.eE+-]+)\s+0\)\s+0\);", text, flags=re.DOTALL)
        assert match is not None
        return float(match.group(1))

    uy_low = _cpu_fan_uy(case_low)
    uy_high = _cpu_fan_uy(case_high)
    uy_duct = _cpu_fan_uy(case_duct)
    assert uy_duct > uy_high > uy_low > 0

    fv_no_duct = (case_high / "constant" / "fvOptions").read_text(encoding="utf-8")
    fv_duct = (case_duct / "constant" / "fvOptions").read_text(encoding="utf-8")
    topo_no_duct = (case_high / "system" / "topoSetDict").read_text(encoding="utf-8")
    topo_duct = (case_duct / "system" / "topoSetDict").read_text(encoding="utf-8")

    assert "cpu_fan_zone" in topo_no_duct
    assert "cpu_duct_zone" not in topo_no_duct
    assert "cpuDuctShroud" not in fv_no_duct
    assert "cpu_duct_zone" in topo_duct
    assert "cpuDuctShroud" in fv_duct


def test_decompose_par_tiered_mpi_ranks_and_parallel_docker_command(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("RIGSTUDIO_OPENFOAM_MPI_RANKS", raising=False)
    monkeypatch.delenv("THERMOITX_OPENFOAM_CPUS", raising=False)

    assert [recommended_mpi_ranks(level) for level in (1, 2, 3, 4)] == [16, 32, 64, 96]

    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_MPI_RANKS", "24")
    assert [recommended_mpi_ranks(level) for level in (1, 2, 3, 4)] == [16, 24, 24, 24]

    monkeypatch.delenv("RIGSTUDIO_OPENFOAM_MPI_RANKS", raising=False)
    monkeypatch.setenv("THERMOITX_OPENFOAM_CPUS", "48")
    assert [recommended_mpi_ranks(level) for level in (1, 2, 3, 4)] == [16, 32, 48, 48]

    req = SimulationRequest(refinement_level=3)
    case, _ = CaseGenerator(req).generate(tmp_path / "mpi-case")
    decomp = (case / "system" / "decomposeParDict").read_text(encoding="utf-8")
    assert "numberOfSubdomains 48;" in decomp
    assert "method          scotch;" in decomp
    run_cfg = json.loads((case / "run_config.json").read_text(encoding="utf-8"))
    assert run_cfg["mpi_ranks"] == 48

    # Parallel Docker command preserves memory cap + cpuset and invokes MPI pipeline
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_PARALLEL", "1")
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_MEMORY", "38g")
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_CPUSET", "0-95")
    runner = SimulationRunner(data_dir=tmp_path)
    cmd = runner._build_docker_solve_command(case, "openeuler/openfoam:2412-oe2403sp1", req)
    assert cmd[cmd.index("--memory") + 1] == "38g"
    assert cmd[cmd.index("--memory-swap") + 1] == "38g"
    assert cmd[cmd.index("--cpuset-cpus") + 1] == "0-95"
    assert cmd[cmd.index("--cpus") + 1] == "48"
    shell_str = cmd[-1]
    assert "decomposePar -force" in shell_str
    assert "mpirun" in shell_str
    assert "-np 48" in shell_str
    assert "buoyantSimpleFoam -parallel" in shell_str
    assert "reconstructPar -latestTime" in shell_str

    # Serial mode when RIGSTUDIO_OPENFOAM_PARALLEL=0
    assert "decomposePar" not in build_solve_shell_command(mpi_ranks=32, parallel=False)


def test_check_mesh_and_toposet_quality_gates():
    validate_check_mesh_log(
        "Checking mesh...\ncells: 63612\nMin volume = 1.25e-07. Max volume = 1.35e-07.\nMesh OK.\n"
    )

    with pytest.raises(SimulationStageError) as neg_exc:
        validate_check_mesh_log(
            "***Zero or negative cell volume detected for 3 cells.\nFailed 1 mesh checks.\n"
        )
    assert neg_exc.value.stage == "mesh"

    with pytest.raises(SimulationStageError) as fail_exc:
        validate_check_mesh_log("Checking topology...\nFailed 2 mesh checks.\n")
    assert fail_exc.value.stage == "mesh"

    req = SimulationRequest()
    zones = required_cell_zones(req)
    assert {"cpu_heat_source", "gpu_heat_source", "psu_heat_source", "cpu_fan_zone", "cpu_duct_zone"}.issubset(zones)

    good_log = "\n".join(f"    cellZoneSet {z} now size 120" for z in zones)
    parsed = validate_topo_set_log(good_log, req)
    assert parsed["cpu_heat_source"] == 120

    bad_log = "\n".join(
        f"    cellZoneSet {z} now size {0 if z == 'gpu_heat_source' else 120}"
        for z in zones
    )
    with pytest.raises(SimulationStageError) as empty_exc:
        validate_topo_set_log(bad_log, req)
    assert empty_exc.value.stage == "mesh"
    assert "gpu_heat_source=0" in str(empty_exc.value)


def test_postprocessor_parses_mpi_ranks_and_balance_errors(tmp_path: Path):
    req = SimulationRequest()
    case = tmp_path / "case"
    case.mkdir()
    (case / "run_config.json").write_text(
        json.dumps({"mesh_mode": "snappy", "mpi_ranks": 32}),
        encoding="utf-8",
    )
    # Total heat input: 85 + 160 + 45 = 290 W; ambient = 25 C = 298.15 K
    # Construct near-exact mass & energy conservation across vents:
    # bottom_vent inflow: phi = -0.0200 kg/s at T = 298.15 K -> h = 1004.4 * 298.15 = 299461.86 J/kg
    # top_vent outflow:   phi = +0.0201 kg/s (0.5% mass imbalance)
    # enthalpy_out - enthalpy_in - Cp*Tamb*net_mass = 295.8 W (2.0% energy error vs 290 W)
    t_amb_k = 298.15
    cp = 1004.4
    h_in = cp * t_amb_k
    phi_in = -0.0200
    phi_out = 0.0201
    net_mass = phi_in + phi_out
    ent_in = phi_in * h_in
    ent_out = (295.8 + cp * t_amb_k * net_mass) - ent_in

    for fn_name, val in (
        ("massFlux_bottom_vent", phi_in),
        ("massFlux_top_vent", phi_out),
        ("enthalpyFlux_bottom_vent", ent_in),
        ("enthalpyFlux_top_vent", ent_out),
    ):
        dat_dir = case / "postProcessing" / fn_name / "0"
        dat_dir.mkdir(parents=True)
        (dat_dir / "surfaceFieldValue.dat").write_text(
            f"# Time value\n10 {val * 0.5:.6f}\n200 {val:.6f}\n",
            encoding="utf-8",
        )
    (case / "checkMesh.log").write_text("cells: 128000\nMesh OK.\n", encoding="utf-8")
    (case / "solver.log").write_text("Time = 200\nSIMPLE solution converged\n", encoding="utf-8")

    result = PostProcessor(req).process(case, "synthetic-demo")
    assert result.summary.mpi_ranks == 32
    assert result.summary.mesh_cells == 128000
    assert result.summary.mass_balance_err is not None
    assert abs(result.summary.mass_balance_err - (0.0001 / 0.0201)) < 1e-4
    assert result.summary.energy_balance_err is not None
    assert abs(result.summary.energy_balance_err - (5.8 / 290.0)) < 1e-3

    # Clean demo case with no postProcessing/logs returns None cleanly
    clean_dir = tmp_path / "clean-demo"
    clean_dir.mkdir()
    clean_result = PostProcessor(req).process(clean_dir, "synthetic-demo")
    assert clean_result.summary.mass_balance_err is None
    assert clean_result.summary.energy_balance_err is None


def test_polydata_and_fallback_streamlines_preserve_per_point_temperature_variation():
    class FakeStream:
        def __init__(self):
            self.points = [
                [0.05, 0.05, 0.02],
                [0.05, 0.05, 0.08],
                [0.05, 0.05, 0.14],
                [0.05, 0.05, 0.19],
            ]
            self.lines = [4, 0, 1, 2, 3]
            self.point_data = {"T": [298.15, 315.15, 338.15, 355.15]}
            self.array_names = ["T"]

        def __getitem__(self, key: str):
            return self.point_data[key]

    lines = _polydata_lines(FakeStream(), values=[25.0, 25.0, 25.0, 25.0])
    assert len(lines) == 1
    temps = [pt[3] for pt in lines[0]]
    assert temps == [25.0, 42.0, 65.0, 82.0]
    assert pvariance(temps) > 0.0

    # Fallback lines must also vary per vertex along the vertical trace using spatial sampling
    fake_mesh = SimpleNamespace(
        bounds=(0.0, 0.31, 0.0, 0.134, 0.0, 0.205),
        points=[
            (0.15, 0.05, 0.01),
            (0.15, 0.05, 0.04),
            (0.15, 0.05, 0.08),
            (0.15, 0.05, 0.12),
            (0.15, 0.05, 0.16),
            (0.15, 0.05, 0.20),
        ],
    )
    mesh_values = [26.0, 35.0, 48.0, 62.0, 71.0, 58.0]
    fb_lines = _fallback_mesh_lines(fake_mesh, mesh_values)
    assert len(fb_lines) >= 1
    first_line_temps = [pt[3] for pt in fb_lines[0]]
    assert pvariance(first_line_temps) > 0.0


def test_postprocessor_parses_balance_errors_from_solver_log(tmp_path: Path):
    req = SimulationRequest()
    case = tmp_path / "log-only"
    case.mkdir()
    t_amb_k = 298.15
    cp = 1004.4
    phi_in = -0.025
    phi_out = 0.025
    ent_in = phi_in * cp * t_amb_k
    ent_out = 290.0 - ent_in
    (case / "solver.log").write_text(
        "\n".join(
            [
                "cells: 63612",
                "Time = 450",
                f"    sum(bottom_vent) of phi = {phi_in:.6f}",
                f"    sum(top_vent) of phi = {phi_out:.6f}",
                f"    weightedSum(bottom_vent) of h = {ent_in:.6f}",
                f"    weightedSum(top_vent) of h = {ent_out:.6f}",
                "SIMPLE solution converged in 450 iterations",
            ]
        ),
        encoding="utf-8",
    )
    result = PostProcessor(req).process(case, "synthetic-demo")
    assert result.summary.mass_balance_err == 0.0
    assert result.summary.energy_balance_err == 0.0


def test_runner_stream_tracks_temperature_and_kills_thermal_blowup(tmp_path: Path):
    req = SimulationRequest()
    runner = SimulationRunner(data_dir=tmp_path)
    seen_messages: list[str] = []

    def on_progress(_pct: int, msg: str, _res):
        seen_messages.append(msg)

    ok_script = (
        "print('Time = 10'); "
        "print('    min(T) = 298.15'); "
        "print('    max(T) = 340.15'); "
        "print('Solving for h, Initial residual = 0.1, Final residual = 1e-4'); "
        "print('Time = 20'); "
        "print('    min(T) = 298.15'); "
        "print('    max(T) = 342.15'); "
        "print('Solving for h, Initial residual = 0.05, Final residual = 5e-5')"
    )
    _, rc, diverged = runner._stream_process(
        ["python3", "-c", ok_script],
        tmp_path,
        {},
        req,
        on_progress,
    )
    assert rc == 0
    assert diverged is False
    assert any("Tmax 69.0°C" in m and "ΔT 2.00°C" in m for m in seen_messages)

    blowup_script = (
        "print('Time = 10'); "
        "print('    max(T) = 4500.0')"
    )
    _, _, diverged_blowup = runner._stream_process(
        ["python3", "-c", blowup_script],
        tmp_path,
        {},
        req,
        None,
    )
    assert diverged_blowup is True

