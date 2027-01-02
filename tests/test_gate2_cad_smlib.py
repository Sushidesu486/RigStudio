"""Gate 2 tests: S300 Pro CAD geometry, full 7-model STL export, and SMLib BRep checks."""
from __future__ import annotations

import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest
import trimesh

from cfd_engine import assembly_validation
from cfd_engine.assembly_validation import validate_brep_meshes, validate_manifest
from cfd_engine.geometry_builder import GeometryBuilder
from cfd_engine.model_assets import ASSET_SPECS, asset_transform_table, export_case_assets
from cfd_engine.schemas import SimulationRequest


def test_side_panels_on_y_faces_and_gpu_bracket_flush_at_rear():
    request = SimulationRequest()
    manifest = GeometryBuilder(request).manifest()
    assert len(manifest.parts) == 15
    by_name = {part.name: part for part in manifest.parts}

    l, w, h = request.chassis.length_mm, request.chassis.width_mm, request.chassis.height_mm
    left = by_name["side_panel_left"]
    right = by_name["side_panel_right"]
    assert left.origin_mm == (0, 0, 0)
    assert left.size_mm == (l, 1.5, h)
    assert right.origin_mm == (0, w - 1.5, 0)
    assert right.size_mm == (l, 1.5, h)

    gpu = by_name["gpu_heatsink"]
    gpu_rear_x = gpu.origin_mm[0] + gpu.size_mm[0]
    assert gpu_rear_x == pytest.approx(308.0, abs=0.1)
    assert l - gpu_rear_x == pytest.approx(2.0, abs=0.1)


def test_default_layout_collision_free_with_a4_midplane_and_riser(monkeypatch):
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    manifest = GeometryBuilder(SimulationRequest()).manifest()
    report = validate_manifest(manifest)

    assert report["valid"] is True, report
    assert report["issues"] == []
    assert len(report["checked_parts"]) == 9
    assert "a4_midplane" in report["checked_parts"]
    assert "pcie_riser" in report["checked_parts"]

    by_name = {part.name: part for part in manifest.parts}
    midplane = by_name["a4_midplane"]
    assert midplane.origin_mm[1] == pytest.approx(134.0 * 0.49, abs=1e-4)
    assert midplane.size_mm[1] == pytest.approx(2.0, abs=1e-4)

    riser = by_name["pcie_riser"]
    shell = by_name["chassis_shell"]
    for axis in range(3):
        assert riser.origin_mm[axis] - shell.origin_mm[axis] >= 0.5
        assert (shell.origin_mm[axis] + shell.size_mm[axis]) - (riser.origin_mm[axis] + riser.size_mm[axis]) >= 0.5


def test_a4_midplane_catches_cpu_and_gpu_crossings(monkeypatch):
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")

    # Push CPU cooler across the A4 midplane (y in [65.66, 67.66]).
    cpu_cross = SimulationRequest()
    cpu_cross.hardware.cpu_position_mm.y = 18.0  # 18 + 53 = 71 > 65.66
    cpu_report = validate_manifest(GeometryBuilder(cpu_cross).manifest())
    assert cpu_report["valid"] is False
    midplane_cpu = [i for i in cpu_report["issues"] if i.get("parts") == ["a4_midplane", "cpu_heatsink"]]
    assert midplane_cpu, cpu_report["issues"]
    assert midplane_cpu[0]["severity"] == "hard_interference"
    assert midplane_cpu[0]["volume_mm3"] > 0

    # Push GPU across the A4 midplane toward the motherboard side.
    gpu_cross = SimulationRequest()
    gpu_cross.hardware.gpu_position_mm.y = 64.0  # overlaps [65.66, 67.66]
    gpu_report = validate_manifest(GeometryBuilder(gpu_cross).manifest())
    assert gpu_report["valid"] is False
    midplane_gpu = [i for i in gpu_report["issues"] if i.get("parts") == ["a4_midplane", "gpu_heatsink"]]
    assert midplane_gpu, gpu_report["issues"]
    assert midplane_gpu[0]["severity"] == "hard_interference"
    assert midplane_gpu[0]["volume_mm3"] > 0


def test_clearance_warning_is_non_blocking_while_containment_blocks(monkeypatch):
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")

    # Tight build: PSU sits 0.66 mm from a4_midplane (< 1.0 mm) with zero overlap.
    default_report = validate_manifest(GeometryBuilder(SimulationRequest()).manifest())
    assert default_report["valid"] is True
    assert default_report["issues"] == []
    psu_midplane_warn = [
        w for w in default_report["warnings"]
        if w.get("parts") == ["a4_midplane", "psu_unit"]
    ]
    assert psu_midplane_warn, default_report["warnings"]
    assert psu_midplane_warn[0]["severity"] == "clearance_warning"
    assert 0.0 < psu_midplane_warn[0]["gap_mm"] < 1.0

    # Move CPU cooler to 0.56 mm from a4_midplane (12.1 + 53 = 65.1 vs 65.66) -> still valid + warning.
    tight_cpu = SimulationRequest()
    tight_cpu.hardware.cpu_position_mm.y = 12.1
    tight_report = validate_manifest(GeometryBuilder(tight_cpu).manifest())
    assert tight_report["valid"] is True
    assert any(
        w.get("parts") == ["a4_midplane", "cpu_heatsink"] and w["severity"] == "clearance_warning"
        for w in tight_report["warnings"]
    )

    # Containment < 0.5 mm remains a hard blocking issue.
    breach = SimulationRequest()
    breach.hardware.psu_position_mm.x = 0.2
    breach_report = validate_manifest(GeometryBuilder(breach).manifest())
    assert breach_report["valid"] is False
    assert any(
        i["kind"] == "containment" and i["severity"] == "hard_interference" and i["part"] == "psu_unit"
        for i in breach_report["issues"]
    )


def test_full_7_model_asset_export_and_uniform_noctua_cad(tmp_path: Path):
    manifest = GeometryBuilder(SimulationRequest()).manifest()
    records = export_case_assets(tmp_path, manifest)

    assert len(ASSET_SPECS) == 8
    unique_glbs = {spec.filename for spec in ASSET_SPECS}
    assert unique_glbs == {
        "s300-pro.glb",
        "motherboard.glb",
        "cpu.glb",
        "gpu.glb",
        "psu.glb",
        "noctua-nf-a12x15.glb",
        "noctua-nf-a9x14.glb",
    }

    table = asset_transform_table()
    assert table["chassis"]["rotation_quat_xyzw"] == [0.7071068, 0.0, 0.0, 0.7071068]
    assert table["cpu"]["rotation_quat_xyzw"] == [0.7071068, 0.0, 0.0, 0.7071068]
    assert table["psu"]["rotation_quat_xyzw"] == [0.7071068, 0.0, 0.0, 0.7071068]
    assert table["gpu"]["rotation_quat_xyzw"] == [0.0, 0.0, 1.0, 0.0]
    assert table["motherboard"]["rotation_quat_xyzw"] == [0.0, 0.0, 0.0, 1.0]

    assets = json.loads((tmp_path / "component_assets.json").read_text(encoding="utf-8"))
    by_name = {item["name"]: item for item in assets}
    assert set(by_name) == {
        "chassis",
        "motherboard",
        "cpu",
        "gpu",
        "psu",
        "top_fan_1",
        "top_fan_2",
        "bottom_fan_1",
    }
    assert len(records) == 8

    for name, item in by_name.items():
        assert item["error"] is None, item
        assert item["sha256"] and len(item["sha256"]) == 64
        assert item["fidelity"] in {"manufacturer_cad", "manufacturer_external_3d", "parametric_reconstruction"}
        assert item["source_model"]
        assert item["rotation_quat_xyzw"] is not None
        assert item["scale_mode"] in {"fit_box", "uniform_physical_mm"}
        stl_path = tmp_path / item["output"]
        assert stl_path.is_file() and stl_path.stat().st_size > 0

    # CPU & GPU watertight volume STLs remain intact.
    assert by_name["cpu"]["volume_watertight"] is True
    assert by_name["gpu"]["volume_watertight"] is True
    assert (tmp_path / by_name["cpu"]["volume_output"]).is_file()
    assert (tmp_path / by_name["gpu"]["volume_output"]).is_file()

    # Manufacturer CAD Noctua fans MUST NOT be non-uniformly stretched.
    for fan_name, expected_xy, expected_z in (
        ("top_fan_1", 120.0, 16.2),
        ("top_fan_2", 120.0, 16.2),
        ("bottom_fan_1", 92.0, 15.25),
    ):
        fan = by_name[fan_name]
        assert fan["fidelity"] == "manufacturer_cad"
        assert fan["scale_mode"] == "uniform_physical_mm"
        sx, sy, sz = fan["scale_xyz"]
        assert sx == pytest.approx(sy, rel=1e-6)
        assert sy == pytest.approx(sz, rel=1e-6)
        ex, ey, ez = fan["exported_extents_mm"]
        assert ex == pytest.approx(expected_xy, abs=0.2)
        assert ey == pytest.approx(expected_xy, abs=0.2)
        assert ez == pytest.approx(expected_z, abs=0.2)


def test_validate_brep_meshes_with_stl_and_mock_smlib_step(tmp_path: Path, monkeypatch):
    # 1) Real STL mesh collision & clearance check without usd_brep
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    box_a = trimesh.creation.box(extents=[0.04, 0.04, 0.04], transform=trimesh.transformations.translation_matrix([0.02, 0.02, 0.02]))
    box_b_near = trimesh.creation.box(extents=[0.04, 0.04, 0.04], transform=trimesh.transformations.translation_matrix([0.0606, 0.02, 0.02]))
    box_c_hit = trimesh.creation.box(extents=[0.04, 0.04, 0.04], transform=trimesh.transformations.translation_matrix([0.05, 0.02, 0.02]))

    path_a = tmp_path / "a.stl"
    path_b = tmp_path / "b.stl"
    path_c = tmp_path / "c.stl"
    path_a.write_bytes(box_a.export(file_type="stl"))
    path_b.write_bytes(box_b_near.export(file_type="stl"))
    path_c.write_bytes(box_c_hit.export(file_type="stl"))

    near_report = validate_brep_meshes({"part_a": path_a, "part_b": path_b})
    assert near_report["valid"] is True
    assert near_report["geometry_representation"] == "brep_mesh"
    assert any(w["severity"] == "clearance_warning" and w["gap_mm"] == pytest.approx(0.6, abs=0.05) for w in near_report["warnings"])

    hit_report = validate_brep_meshes({"part_a": path_a, "part_c": path_c})
    assert hit_report["valid"] is False
    assert any(i["severity"] == "hard_interference" and i["parts"] == ["part_a", "part_c"] for i in hit_report["issues"])

    # 2) Native SMLib STEP BRep path under strict THERMOITX_COLLISION_KERNEL=smlib
    step_a = tmp_path / "fan.step"
    step_b = tmp_path / "gpu.step"
    step_a.write_text("ISO-10303-21;", encoding="ascii")
    step_b.write_text("ISO-10303-21;", encoding="ascii")

    class _FakeSolid:
        def __init__(self, path: str, vol: float = 0.0):
            self.path = path
            self._vol = vol

        def info(self) -> dict[str, float]:
            return {"volume": self._vol}

    fake_smlib = SimpleNamespace(
        io=SimpleNamespace(import_step=lambda p: _FakeSolid(p)),
        booleans=SimpleNamespace(boolean_intersection=lambda a, b: _FakeSolid("inter", vol=12.5)),
        measure=SimpleNamespace(minimum_distance=lambda a, b: 0.0),
    )
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "smlib")
    monkeypatch.setattr(assembly_validation, "_try_import_smlib", lambda: fake_smlib)

    step_report = validate_brep_meshes({"fan": step_a, "gpu": step_b})
    assert step_report["valid"] is False
    assert step_report["kernel"] == "nvidia-smlib-brep"
    assert step_report["issues"][0]["severity"] == "hard_interference"
    assert step_report["issues"][0]["volume_mm3"] == pytest.approx(12.5)

    # Non-intersecting STEP solids with 0.4 mm BRep gap -> valid + clearance_warning
    fake_smlib_clear = SimpleNamespace(
        io=SimpleNamespace(import_step=lambda p: _FakeSolid(p)),
        booleans=SimpleNamespace(boolean_intersection=lambda a, b: _FakeSolid("inter", vol=0.0)),
        measure=SimpleNamespace(minimum_distance=lambda a, b: 0.4),
    )
    monkeypatch.setattr(assembly_validation, "_try_import_smlib", lambda: fake_smlib_clear)
    clear_report = validate_brep_meshes({"fan": step_a, "gpu": step_b})
    assert clear_report["valid"] is True
    assert clear_report["kernel"] == "nvidia-smlib-brep"
    assert clear_report["warnings"][0]["severity"] == "clearance_warning"
    assert clear_report["warnings"][0]["gap_mm"] == pytest.approx(0.4)
