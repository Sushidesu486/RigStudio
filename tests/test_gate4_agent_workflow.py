from __future__ import annotations

import io
import json
from pathlib import Path
from urllib.error import HTTPError

from fastapi.testclient import TestClient

from backend.app import agent_snapshot, auth, main as main_module
from backend.app.main import app
from backend.app.task_store import store
from tools import rigstudio_agent


def _isolate_env(monkeypatch, tmp_path: Path, auth_mode: str = "disabled") -> None:
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    monkeypatch.setattr(store, "_task_dir", tmp_path / "tasks")
    monkeypatch.setattr(store, "_values", {})
    (tmp_path / "tasks").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("THERMOITX_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    monkeypatch.setenv("THERMOITX_DEMO_MODE", "1")
    monkeypatch.setenv("RIGSTUDIO_AUTH_MODE", auth_mode)


def test_optimistic_concurrency_expected_revision_and_if_match(tmp_path: Path, monkeypatch):
    _isolate_env(monkeypatch, tmp_path)
    client = TestClient(app)

    initial = client.get("/api/agent/current")
    assert initial.status_code == 200
    assert initial.json()["revision"] == 0
    assert initial.headers["etag"] == '"0"'

    # 1) Matching expected_revision in JSON body succeeds and increments revision.
    design_v1 = agent_snapshot.AgentDesign().model_dump(mode="json")
    design_v1["expected_revision"] = 0
    design_v1["request"]["thermal"]["cpu_watts"] = 95
    put_v1 = client.put("/api/agent/current", json=design_v1)
    assert put_v1.status_code == 200
    assert put_v1.json()["revision"] == 1
    assert put_v1.headers["etag"] == '"1"'
    assert put_v1.json()["scheme"]["thermal"]["cpu_watts"] == 95
    # Persisted file must not retain expected_revision.
    persisted = json.loads((tmp_path / "agent-current.json").read_text(encoding="utf-8"))
    assert persisted["revision"] == 1
    assert persisted.get("expected_revision") is None

    # 2) Matching If-Match header formats ("1", W/"2", 3) all succeed.
    design_v2 = agent_snapshot.AgentDesign().model_dump(mode="json")
    design_v2["request"]["thermal"]["cpu_watts"] = 100
    put_v2 = client.put("/api/agent/current", json=design_v2, headers={"If-Match": '"1"'})
    assert put_v2.status_code == 200
    assert put_v2.json()["revision"] == 2
    assert put_v2.headers["etag"] == '"2"'

    design_v3 = agent_snapshot.AgentDesign().model_dump(mode="json")
    design_v3["request"]["thermal"]["cpu_watts"] = 105
    put_v3 = client.put("/api/agent/current", json=design_v3, headers={"If-Match": 'W/"2"'})
    assert put_v3.status_code == 200
    assert put_v3.json()["revision"] == 3
    assert put_v3.headers["etag"] == '"3"'

    design_v4 = agent_snapshot.AgentDesign().model_dump(mode="json")
    design_v4["request"]["thermal"]["cpu_watts"] = 110
    put_v4 = client.put("/api/agent/current", json=design_v4, headers={"If-Match": "3"})
    assert put_v4.status_code == 200
    assert put_v4.json()["revision"] == 4
    assert put_v4.headers["etag"] == '"4"'

    # 3) Stale expected_revision returns 409 with latest snapshot and does NOT overwrite.
    stale_body = agent_snapshot.AgentDesign().model_dump(mode="json")
    stale_body["expected_revision"] = 2
    stale_body["request"]["thermal"]["cpu_watts"] = 55
    conflict_body = client.put("/api/agent/current", json=stale_body)
    assert conflict_body.status_code == 409
    assert conflict_body.headers["etag"] == '"4"'
    conflict_json = conflict_body.json()
    assert conflict_json["current_revision"] == 4
    assert conflict_json["expected_revision"] == 2
    assert conflict_json["current"]["revision"] == 4
    assert conflict_json["current"]["scheme"]["thermal"]["cpu_watts"] == 110
    assert "message" in conflict_json

    # 4) Stale If-Match header also returns 409 without overwriting.
    stale_hdr = agent_snapshot.AgentDesign().model_dump(mode="json")
    stale_hdr["request"]["thermal"]["cpu_watts"] = 60
    conflict_hdr = client.put("/api/agent/current", json=stale_hdr, headers={"If-Match": '"1"'})
    assert conflict_hdr.status_code == 409
    assert conflict_hdr.json()["current_revision"] == 4
    assert conflict_hdr.json()["expected_revision"] == 1

    # Verify stored design is still revision 4 with cpu_watts == 110.
    after = client.get("/api/agent/current")
    assert after.status_code == 200
    assert after.json()["revision"] == 4
    assert after.json()["scheme"]["thermal"]["cpu_watts"] == 110

    # 5) Invalid If-Match header returns 400.
    bad_hdr = client.put("/api/agent/current", json=stale_hdr, headers={"If-Match": '"not-a-number"'})
    assert bad_hdr.status_code == 400

    # 6) Backward-compatible write omitting expected_revision / If-Match still works.
    unconditional = agent_snapshot.AgentDesign().model_dump(mode="json")
    unconditional["request"]["thermal"]["cpu_watts"] = 88
    put_v5 = client.put("/api/agent/current", json=unconditional)
    assert put_v5.status_code == 200
    assert put_v5.json()["revision"] == 5
    assert put_v5.headers["etag"] == '"5"'


def test_health_includes_git_commit(tmp_path: Path, monkeypatch):
    _isolate_env(monkeypatch, tmp_path)
    client = TestClient(app)

    # Real repo/worktree resolution works without env override.
    monkeypatch.delenv("RIGSTUDIO_GIT_COMMIT", raising=False)
    res_auto = client.get("/api/health")
    assert res_auto.status_code == 200
    data_auto = res_auto.json()
    assert "git_commit" in data_auto
    assert isinstance(data_auto["git_commit"], str) and len(data_auto["git_commit"]) >= 7

    # Env override takes precedence.
    monkeypatch.setenv("RIGSTUDIO_GIT_COMMIT", "abc1234deadbeef")
    res_env = client.get("/api/health")
    assert res_env.status_code == 200
    assert res_env.json()["git_commit"] == "abc1234deadb"

    # Missing .git directory never crashes.
    monkeypatch.delenv("RIGSTUDIO_GIT_COMMIT", raising=False)
    monkeypatch.setattr(main_module, "__file__", str(tmp_path / "a" / "b" / "main.py"))
    assert main_module._git_commit() is None
    res_no_git = client.get("/api/health")
    assert res_no_git.status_code == 200
    assert res_no_git.json()["git_commit"] is None


def _mount_cli_to_testclient(monkeypatch, client: TestClient, recorded_calls: list[dict]):
    def fake_fetch(
        base_url: str,
        path: str,
        method: str = "GET",
        payload: object | None = None,
        token: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> tuple[bytes, str]:
        headers: dict[str, str] = {"Accept": "application/json, image/svg+xml"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if extra_headers:
            headers.update(extra_headers)
        recorded_calls.append({
            "method": method,
            "path": path,
            "headers": dict(headers),
            "payload": payload,
        })
        response = client.request(method, path, json=payload, headers=headers)
        if response.status_code >= 400:
            raise HTTPError(
                url=base_url.rstrip("/") + path,
                code=response.status_code,
                msg=response.reason_phrase,
                hdrs=response.headers,
                fp=io.BytesIO(response.content),
            )
        media_type = response.headers.get("content-type", "application/json").split(";", 1)[0].strip()
        return response.content, media_type

    monkeypatch.setattr(rigstudio_agent, "fetch", fake_fetch)


def test_cli_full_closed_loop_with_token_and_revision(tmp_path: Path, monkeypatch, capsys):
    _isolate_env(monkeypatch, tmp_path, auth_mode="sentri")
    monkeypatch.setenv("RIGSTUDIO_SENTRI_ENDPOINTS", "https://sentri.test")
    monkeypatch.setenv("RIGSTUDIO_AUTH_AUDIENCE", "rigstudio")
    monkeypatch.setenv("RIGSTUDIO_TOKEN", "sat_agent_full_loop")

    def fake_sentri(endpoint: str, token: str, timeout: float):
        if token == "sat_agent_full_loop":
            return 200, {
                "sub": "agent-1",
                "username": "rigstudio-bot",
                "auth_level": "mfa",
                "token_type": "access_token",
                "aud": "rigstudio",
                "scopes": ["rigstudio:write", "rigstudio:simulate"],
            }
        return 401, None

    monkeypatch.setattr(auth, "_query_sentri_session", fake_sentri)

    client = TestClient(app)
    recorded_calls: list[dict] = []
    _mount_cli_to_testclient(monkeypatch, client, recorded_calls)

    # 1) health
    assert rigstudio_agent.main(["--base-url", "https://rig.test", "health"]) == 0
    health_out = json.loads(capsys.readouterr().out)
    assert health_out["status"] == "ok"
    assert "git_commit" in health_out

    # 2) assembly (current)
    assert rigstudio_agent.main(["--base-url", "https://rig.test", "assembly"]) == 0
    assembly_out = json.loads(capsys.readouterr().out)
    assert assembly_out["valid"] is True

    # 3) apply with --expected-revision 0 + RIGSTUDIO_TOKEN forwarding
    design = agent_snapshot.AgentDesign().model_dump(mode="json")
    design["request"]["thermal"]["cpu_watts"] = 92
    design_file = tmp_path / "design.json"
    design_file.write_text(json.dumps(design), encoding="utf-8")

    assert rigstudio_agent.main([
        "--base-url", "https://rig.test",
        "apply", "--file", str(design_file), "--expected-revision", "0",
    ]) == 0
    apply_out = json.loads(capsys.readouterr().out)
    assert apply_out["revision"] == 1
    assert apply_out["scheme"]["thermal"]["cpu_watts"] == 92

    apply_call = next(c for c in reversed(recorded_calls) if c["method"] == "PUT" and c["path"] == "/api/agent/current")
    assert apply_call["headers"]["Authorization"] == "Bearer sat_agent_full_loop"
    assert apply_call["headers"]["If-Match"] == '"0"'
    assert apply_call["payload"]["expected_revision"] == 0

    # 4) stale apply with --expected-revision 0 fails non-zero (409) without overwriting
    stale_design = agent_snapshot.AgentDesign().model_dump(mode="json")
    stale_design["request"]["thermal"]["cpu_watts"] = 65
    stale_file = tmp_path / "stale.json"
    stale_file.write_text(json.dumps(stale_design), encoding="utf-8")

    rc_conflict = rigstudio_agent.main([
        "--base-url", "https://rig.test",
        "apply", "--file", str(stale_file), "--expected-revision", "0",
    ])
    assert rc_conflict != 0
    captured = capsys.readouterr()
    assert "409" in captured.err
    assert client.get("/api/agent/current").json()["scheme"]["thermal"]["cpu_watts"] == 92

    # 5) simulate without --file pulls current scheme and waits for completion
    assert rigstudio_agent.main([
        "--base-url", "https://rig.test",
        "simulate", "--wait", "--poll-interval", "0.02",
    ]) == 0
    sim_captured = capsys.readouterr()
    sim_status = json.loads(sim_captured.out)
    assert sim_status["status"] == "succeeded"
    task_id = sim_status["task_id"]
    assert task_id in sim_captured.err

    sim_call = next(c for c in reversed(recorded_calls) if c["method"] == "POST" and c["path"] == "/api/simulations")
    assert sim_call["headers"]["Authorization"] == "Bearer sat_agent_full_loop"
    assert sim_call["payload"]["thermal"]["cpu_watts"] == 92

    # 6) status <task_id>
    assert rigstudio_agent.main(["--base-url", "https://rig.test", "status", task_id]) == 0
    status_out = json.loads(capsys.readouterr().out)
    assert status_out["task_id"] == task_id
    assert status_out["status"] == "succeeded"

    # 7) results <task_id>
    assert rigstudio_agent.main(["--base-url", "https://rig.test", "results", task_id]) == 0
    results_out = json.loads(capsys.readouterr().out)
    assert "summary" in results_out
    assert results_out["summary"]["solver"] == "synthetic-demo"
    assert len(results_out["streamlines"]["lines"]) > 0


def test_cli_simulate_exits_nonzero_on_422_and_failed_task(tmp_path: Path, monkeypatch, capsys):
    _isolate_env(monkeypatch, tmp_path)
    client = TestClient(app)
    recorded_calls: list[dict] = []
    _mount_cli_to_testclient(monkeypatch, client, recorded_calls)

    # Colliding / out-of-bounds request -> 422 -> non-zero exit
    bad_req = agent_snapshot.AgentDesign().request.model_dump(mode="json")
    bad_req["hardware"]["psu_position_mm"]["x"] = 260.0
    bad_file = tmp_path / "bad_req.json"
    bad_file.write_text(json.dumps(bad_req), encoding="utf-8")

    rc_422 = rigstudio_agent.main(["--base-url", "https://rig.test", "simulate", "--file", str(bad_file)])
    assert rc_422 != 0
    assert "422" in capsys.readouterr().err

    # Failed task with --wait -> exits non-zero and prints final failed status
    def fake_enqueue_fail(task_id: str, request_data: dict) -> None:
        store.update(task_id, status="failed", stage="solver", progress=100, message="Solver diverged", error="NaN residual")

    monkeypatch.setattr(main_module, "_enqueue", fake_enqueue_fail)
    rc_fail = rigstudio_agent.main([
        "--base-url", "https://rig.test",
        "simulate", "--wait", "--poll-interval", "0.01",
    ])
    assert rc_fail != 0
    fail_out = json.loads(capsys.readouterr().out)
    assert fail_out["status"] == "failed"
    assert fail_out["error"] == "NaN residual"
