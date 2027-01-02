from pathlib import Path
import json

from cfd_engine.case_generator import CaseGenerator
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.post_processor import PostProcessor
from cfd_engine.schemas import SimulationRequest


def test_geometry_manifest_and_ascii_stl(tmp_path: Path):
    request = SimulationRequest()
    manifest = GeometryBuilder(request).write_stl(tmp_path / "constant" / "triSurface")
    assert len(manifest.parts) == 15
    assert {"motherboard_tray", "pcie_riser"}.issubset({part.name for part in manifest.parts})
    stl = (tmp_path / "constant" / "triSurface" / "cpu_heat_source.stl").read_text()
    assert stl.startswith("solid cpu_heat_source")
    assert stl.endswith("endsolid cpu_heat_source\n")


def test_case_contains_dynamic_sources(tmp_path: Path):
    request = SimulationRequest()
    request.thermal.cpu_watts = 100
    case, manifest = CaseGenerator(request).generate(tmp_path / "case")
    assert len(manifest.parts) == 15
    assert {"motherboard_tray", "pcie_riser"}.issubset({part.name for part in manifest.parts})
    assert "buoyantSimpleFoam" in (case / "system" / "controlDict").read_text()
    fv_options = (case / "constant" / "fvOptions").read_text()
    assert "sources { h (100.000 0); }" in fv_options
    assert "vectorSemiImplicitSource" in fv_options
    assert "cpu_heat_source" in (case / "system" / "topoSetDict").read_text()
    assert "blocks\n(" in (case / "system" / "blockMeshDict").read_text()
    assert (case / "0" / "T").exists()
    assert (case / "0" / "p").exists()
    assert (case / "0" / "alphat").exists()
    assets = json.loads((case / "component_assets.json").read_text())
    assert {asset["name"] for asset in assets} == {
        "chassis", "motherboard", "cpu", "gpu", "psu", "top_fan_1", "top_fan_2", "bottom_fan_1",
    }
    by_name = {asset["name"]: asset for asset in assets}
    assert by_name["cpu"]["volume_watertight"] is True
    assert by_name["gpu"]["volume_watertight"] is True


def test_demo_post_processor_payload(tmp_path: Path):
    request = SimulationRequest()
    result = PostProcessor(request).process(tmp_path, "synthetic-demo")
    assert len(result.streamlines.lines) == 150
    assert result.summary.cpu_max_c > result.summary.cpu_avg_c
    assert len(result.streamlines.lines[0][0]) == 4
    assert len(result.streamlines.isosurfaces) == 3


def test_solver_metadata_is_preserved(tmp_path: Path):
    tmp_path.joinpath("solver.log").write_text("cells: 63612\nTime = 800\nSIMPLE solution converged\n")
    result = PostProcessor(SimulationRequest()).process(tmp_path, "synthetic-demo")
    assert result.summary.result_kind == "synthetic_demo"
    assert result.summary.mesh_cells == 63612
    assert result.summary.iterations == 800
    assert result.summary.converged is True
