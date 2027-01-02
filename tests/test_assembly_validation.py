from cfd_engine.assembly_validation import validate_manifest
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.schemas import SimulationRequest


def test_default_assembly_is_contained_and_collision_free():
    report = validate_manifest(GeometryBuilder(SimulationRequest()).manifest())
    assert report["valid"], report
    assert report["kernel"] in {"analytic-aabb", "nvidia-smlib"}


def test_collision_report_identifies_gpu_psu_intersection():
    request = SimulationRequest()
    request.hardware.psu_position_mm.x = 8
    request.hardware.psu_position_mm.y = 35
    report = validate_manifest(GeometryBuilder(request).manifest())
    assert not report["valid"]
    assert any(issue.get("parts") == ["gpu_heatsink", "psu_unit"] for issue in report["issues"])

