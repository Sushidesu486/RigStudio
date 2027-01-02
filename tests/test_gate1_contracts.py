from pathlib import Path
import json

from fastapi.testclient import TestClient
import pytest

from backend.app import agent_snapshot
from backend.app.main import app
from cfd_engine import assembly_validation
from cfd_engine.case_generator import CaseGenerator
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.post_processor import PostProcessor
from cfd_engine.runner import SimulationRunner, SimulationStageError
from cfd_engine.schemas import SimulationRequest


def test_out_of_bounds_position_is_rejected_not_clamped(monkeypatch):
    monkeypatch.setenv("RIGSTUDIO_AUTH_MODE", "disabled")
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    request = SimulationRequest()
    request.hardware.psu_position_mm.x = 260.0  # 260 + 125 = 385 > 310 mm chassis
    manifest = GeometryBuilder(request).manifest()
    psu = next(part for part in manifest.parts if part.name == "psu_unit")
    assert psu.origin_mm[0] == 260.0

    report = assembly_validation.validate_manifest(manifest)
    assert report["valid"] is False
    assert any(issue["kind"] == "containment" and issue["part"] == "psu_unit" for issue in report["issues"])

    client = TestClient(app)
    response = client.post("/api/simulations", json=request.model_dump())
    assert response.status_code == 422


def test_strict_smlib_refuses_silent_fallback_to_aabb(monkeypatch):
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "smlib")
    monkeypatch.setattr(assembly_validation, "_try_import_smlib", lambda: None)
    manifest = GeometryBuilder(SimulationRequest()).manifest()
    with pytest.raises(RuntimeError, match="smlib"):
        assembly_validation.validate_manifest(manifest)

    client = TestClient(app)
    response = client.get("/api/agent/current/assembly")
    assert response.status_code == 503
    assert response.json()["detail"]["stage"] == "assembly_kernel_unavailable"


def test_real_mode_refuses_demo_fallback_when_openfoam_unavailable(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("THERMOITX_DEMO_MODE", "0")
    monkeypatch.setattr(SimulationRunner, "_openfoam_available", staticmethod(lambda: False))
    runner = SimulationRunner(data_dir=tmp_path)
    with pytest.raises(SimulationStageError) as exc_info:
        runner.run("no-openfoam-task", SimulationRequest())
    assert exc_info.value.stage == "solver_unavailable"


def test_postprocessor_refuses_synthetic_fallback_for_real_solver(tmp_path: Path):
    with pytest.raises(RuntimeError, match="controlDict"):
        PostProcessor(SimulationRequest()).process(tmp_path, "buoyantSimpleFoam")


def test_docker_command_enforces_hard_memory_cap_and_cpuset(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_MEMORY", "38g")
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_CPUSET", "0-95")
    monkeypatch.setenv("THERMOITX_OPENFOAM_CPUS", "32")
    runner = SimulationRunner(data_dir=tmp_path)
    cmd = runner._build_docker_command(tmp_path, "openeuler/openfoam:2412-oe2403sp1", "blockMesh")
    assert "--memory" in cmd
    assert cmd[cmd.index("--memory") + 1] == "38g"
    assert "--memory-swap" in cmd
    assert cmd[cmd.index("--memory-swap") + 1] == "38g"
    assert "--cpuset-cpus" in cmd
    assert cmd[cmd.index("--cpuset-cpus") + 1] == "0-95"


def test_case_generator_writes_eps_profiles(tmp_path: Path):
    std_req = SimulationRequest(convergence_profile="standard")
    std_case, _ = CaseGenerator(std_req).generate(tmp_path / "std")
    std_fv = (std_case / "system" / "fvSolution").read_text()
    assert "h 1e-05;" in std_fv
    assert "p_rgh 0.0001;" in std_fv

    high_req = SimulationRequest(convergence_profile="high", max_steps=10000)
    high_case, _ = CaseGenerator(high_req).generate(tmp_path / "high")
    high_fv = (high_case / "system" / "fvSolution").read_text()
    assert "h 1e-06;" in high_fv
    assert "p_rgh 1e-05;" in high_fv
    run_cfg = json.loads((high_case / "run_config.json").read_text())
    assert run_cfg["convergence_profile"] == "high"
    assert run_cfg["residual_eps"]["h"] == 1e-6


def test_defaults_provenance_and_psu_interface_axes(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    req = SimulationRequest()
    assert req.thermal.gpu_watts == 160
    assert req.max_steps == 5000

    client = TestClient(app)
    payload = client.get("/api/agent/current").json()
    assets = {item["name"]: item for item in payload["assets"]}
    assert assets["noctua-nf-a12x15"]["source"] == "manufacturer-step-cad"
    assert assets["noctua-nf-a12x15"]["fidelity"] == "manufacturer_cad"
    assert assets["noctua-nf-a12x15"]["sha256"]
    assert assets["gpu"]["source"] == "manufacturer-external-3d+parametric"
    assert assets["s300-pro"]["fidelity"] == "parametric_reconstruction"

    psu_inlet = payload["constraints"]["interfaces"]["psu_iec_inlet"]
    psu_part = next(part for part in payload["geometry"] if part["name"] == "psu_unit")
    assert psu_inlet["y_mm"] == [psu_part["origin_mm"][1], psu_part["origin_mm"][1] + psu_part["size_mm"][1]]
    assert psu_inlet["z_mm"] == [psu_part["origin_mm"][2], psu_part["origin_mm"][2] + psu_part["size_mm"][2]]


def test_health_reports_rigstudio_and_engine_telemetry(monkeypatch):
    monkeypatch.setenv("THERMOITX_DEMO_MODE", "1")
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    monkeypatch.setenv("RIGSTUDIO_OPENFOAM_MEMORY", "38g")
    monkeypatch.setenv("RIGSTUDIO_AUTH_MODE", "disabled")
    client = TestClient(app)
    data = client.get("/api/health").json()
    assert data["status"] == "ok"
    assert data["service"] == "rigstudio"
    assert data["openfoam_memory_limit"] == "38g"
    assert data["max_concurrent_solves"] == 1
    assert data["auth_mode"] == "disabled"
