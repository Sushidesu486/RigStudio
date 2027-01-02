from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import agent_snapshot, auth
from backend.app.main import app


def _setup_sentri(monkeypatch, tmp_path: Path, endpoints: str = "https://primary.test,https://standby.test"):
    monkeypatch.setattr(agent_snapshot, "_DATA_DIR", tmp_path)
    monkeypatch.setattr(agent_snapshot, "_CURRENT_PATH", tmp_path / "agent-current.json")
    monkeypatch.setenv("RIGSTUDIO_AUTH_MODE", "sentri")
    monkeypatch.setenv("RIGSTUDIO_SENTRI_ENDPOINTS", endpoints)
    monkeypatch.setenv("RIGSTUDIO_AUTH_AUDIENCE", "rigstudio")
    monkeypatch.setenv("RIGSTUDIO_TRUSTED_PROXIES", "127.0.0.1,::1")
    monkeypatch.setenv("THERMOITX_COLLISION_KERNEL", "aabb")
    monkeypatch.setenv("THERMOITX_DEMO_MODE", "1")


def test_sentri_blocks_unauthenticated_writes_but_allows_reads(tmp_path: Path, monkeypatch):
    _setup_sentri(monkeypatch, tmp_path)
    client = TestClient(app)

    assert client.get("/api/agent/current").status_code == 200
    assert client.get("/api/agent/current/assembly").status_code == 200

    put_resp = client.put("/api/agent/current", json=agent_snapshot.AgentDesign().model_dump(mode="json"))
    assert put_resp.status_code == 401

    sim_resp = client.post("/api/simulations", json={})
    assert sim_resp.status_code == 401


def test_sentri_scoped_bearer_checks_aud_and_scope(tmp_path: Path, monkeypatch):
    _setup_sentri(monkeypatch, tmp_path)

    def fake_query(endpoint: str, token: str, timeout: float):
        if token == "sat_valid":
            return 200, {
                "sub": "1",
                "username": "shouss",
                "auth_level": "mfa",
                "token_type": "access_token",
                "aud": "rigstudio",
                "scopes": ["rigstudio:write", "rigstudio:simulate"],
            }
        if token == "sat_wrong_aud":
            return 200, {
                "sub": "1",
                "username": "shouss",
                "auth_level": "mfa",
                "token_type": "access_token",
                "aud": "scorpio",
                "scopes": ["rigstudio:write"],
            }
        if token == "sat_readonly":
            return 200, {
                "sub": "1",
                "username": "shouss",
                "auth_level": "mfa",
                "token_type": "access_token",
                "aud": "rigstudio",
                "scopes": ["rigstudio:read"],
            }
        if token == "legacy_cookie_session":
            return 200, {"sub": "1", "username": "shouss", "auth_level": "mfa"}
        return 401, None

    monkeypatch.setattr(auth, "_query_sentri_session", fake_query)
    client = TestClient(app)
    design = agent_snapshot.AgentDesign().model_dump(mode="json")

    assert client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer sat_valid"}).status_code == 200
    assert client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer sat_wrong_aud"}).status_code == 403
    assert client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer sat_readonly"}).status_code == 403
    assert client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer legacy_cookie_session"}).status_code == 403
    assert client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer bad_token"}).status_code == 401


def test_sentri_primary_to_standby_failover_and_fail_closed(tmp_path: Path, monkeypatch):
    _setup_sentri(monkeypatch, tmp_path)
    calls: list[str] = []

    def failover_query(endpoint: str, token: str, timeout: float):
        calls.append(endpoint)
        if "primary" in endpoint:
            return 503, None
        return 200, {
            "sub": "1",
            "username": "shouss",
            "auth_level": "mfa",
            "token_type": "access_token",
            "aud": "rigstudio",
            "scopes": ["rigstudio:write"],
        }

    monkeypatch.setattr(auth, "_query_sentri_session", failover_query)
    client = TestClient(app)
    design = agent_snapshot.AgentDesign().model_dump(mode="json")
    resp = client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer sat_ok"})
    assert resp.status_code == 200
    assert calls == ["https://primary.test", "https://standby.test"]

    # Both down -> fail closed 503
    monkeypatch.setattr(auth, "_query_sentri_session", lambda endpoint, token, timeout: (503, None))
    resp_down = client.put("/api/agent/current", json=design, headers={"Authorization": "Bearer sat_ok"})
    assert resp_down.status_code == 503


def test_sentri_forward_auth_trusted_vs_untrusted_proxy(tmp_path: Path, monkeypatch):
    _setup_sentri(monkeypatch, tmp_path)
    design = agent_snapshot.AgentDesign().model_dump(mode="json")

    # Starlette TestClient defaults client host to "testclient", which is NOT a trusted proxy IP.
    client = TestClient(app)
    spoofed = client.put("/api/agent/current", json=design, headers={"Remote-User": "shouss", "Remote-Sub": "1"})
    assert spoofed.status_code == 401

    # From a trusted loopback proxy (127.0.0.1), ForwardAuth headers are accepted.
    trusted_client = TestClient(app, client=("127.0.0.1", 50000))
    ok = trusted_client.put(
        "/api/agent/current",
        json=design,
        headers={"Remote-User": "shouss", "Remote-Sub": "1", "Remote-Auth-Level": "mfa"},
    )
    assert ok.status_code == 200
