import os
import time

from fastapi.testclient import TestClient

os.environ["THERMOITX_DEMO_MODE"] = "1"
os.environ["THERMOITX_DATA_DIR"] = "/tmp/thermoitx-test-data"

from backend.app.main import app


def test_health_and_geometry_preview():
    client = TestClient(app)
    assert client.get("/api/health").json()["status"] == "ok"
    preview = client.get("/api/geometry/preview").json()
    assert len(preview["components"]) == 15
    names = {component["name"] for component in preview["components"]}
    assert {"motherboard_tray", "pcie_riser"}.issubset(names)


def test_simulation_lifecycle():
    client = TestClient(app)
    response = client.post("/api/simulations", json={})
    assert response.status_code == 202
    task_id = response.json()["task_id"]
    for _ in range(60):
        status = client.get(f"/api/tasks/{task_id}").json()
        if status["status"] in {"succeeded", "failed"}:
            break
        time.sleep(0.03)
    assert status["status"] == "succeeded", status
    result = client.get(f"/api/tasks/{task_id}/results")
    assert result.status_code == 200
    assert len(result.json()["streamlines"]["lines"]) == 150
