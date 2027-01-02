from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app import agent_snapshot


def test_agent_capabilities_and_current_render(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    client = TestClient(app)

    capabilities = client.get("/api/agent/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["schema_version"] == "rigstudio.agent/v1"
    assert capabilities.json()["endpoints"]["current_render"]["media_type"] == "image/svg+xml"

    context = client.get("/api/agent/current")
    assert context.status_code == 200
    payload = context.json()
    assert payload["coordinate_system"]["units"] == "mm"
    assert payload["scheme"]["chassis"]["length_mm"] == 310
    assert payload["assembly"]["valid"] is True
    assert payload["assembly"]["kernel"] in {"analytic-aabb", "nvidia-smlib"}
    assert {"s300-pro", "motherboard", "cpu", "gpu", "psu", "noctua-nf-a12x15", "noctua-nf-a9x14"}.issubset({asset["name"] for asset in payload["assets"]})
    assert payload["render"]["url"] == "/api/agent/current/render.svg"

    render = client.get("/api/agent/current/render.svg")
    assert render.status_code == 200
    assert render.headers["content-type"].startswith("image/svg+xml")
    assert "RIGSTUDIO / AGENT SCENE SNAPSHOT" in render.text
    assert "motherboard tray" in render.text


def test_agent_preview_uses_submitted_coordinates(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    client = TestClient(app)
    request = agent_snapshot.AgentDesign().model_dump(mode="json")
    request["request"]["hardware"]["gpu_position_mm"] = {"x": 4, "y": 71, "z": 36}
    response = client.post("/api/agent/preview", json=request)
    assert response.status_code == 200
    components = {item["name"]: item for item in response.json()["geometry"]}
    assert components["gpu_heatsink"]["origin_mm"] == [4.0, 71.0, 36.0]

    render = client.post("/api/agent/render.svg", json=request)
    assert render.status_code == 200
    assert "gpu heatsink" in render.text


def test_agent_assembly_endpoint_reports_invalid_overlap(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    client = TestClient(app)
    design = agent_snapshot.AgentDesign().model_dump(mode="json")
    design["request"]["hardware"]["psu_position_mm"] = {"x": 8, "y": 35, "z": 98}
    response = client.post("/api/agent/assembly", json=design)
    assert response.status_code == 200
    payload = response.json()
    assert payload["valid"] is False
    assert any(issue["kind"] == "intersection" for issue in payload["issues"])
