from fastapi.testclient import TestClient

from followup_support import refuse_connections, reload_server

DEFAULT_HOST = "192.168.1.50"
DEFAULT_PORT = 8191
OK_STATUSES = {"ok", "online", "up", "reachable", "success", "connected", "healthy"}


def _settings(client):
    response = client.get("/api/settings")
    assert response.status_code == 200
    return response.json()["flaresolverr"]


def test_flaresolverr_settings_default_disabled_with_charter_defaults(env):
    client = TestClient(env.server.app)
    flaresolverr = _settings(client)
    assert flaresolverr["enabled"] is False
    assert flaresolverr["host"] == DEFAULT_HOST
    assert flaresolverr["port"] == DEFAULT_PORT
    assert "status" in flaresolverr


def test_flaresolverr_settings_post_roundtrip_persists_across_restart(env):
    client = TestClient(env.server.app)
    response = client.post("/api/settings", json={
        "flaresolverr": {"enabled": True, "host": "10.9.8.7", "port": 8282}})
    assert response.status_code == 200
    saved = _settings(client)
    assert saved["enabled"] is True
    assert saved["host"] == "10.9.8.7"
    assert saved["port"] == 8282

    module = reload_server()
    restarted = TestClient(module.app)
    persisted = _settings(restarted)
    assert persisted["enabled"] is True
    assert persisted["host"] == "10.9.8.7"
    assert persisted["port"] == 8282


def test_flaresolverr_settings_rejects_invalid_payload(env):
    client = TestClient(env.server.app)
    before = _settings(client)
    for payload in ({"flaresolverr": {"port": "not-a-number"}},
                    {"flaresolverr": {"port": 70000}},
                    {"flaresolverr": {"port": -1}},
                    {"flaresolverr": {"enabled": "yes"}},
                    {"flaresolverr": {"host": 123}}):
        response = client.post("/api/settings", json=payload)
        assert 400 <= response.status_code < 500
    after = _settings(client)
    assert after["enabled"] == before["enabled"]
    assert after["host"] == before["host"]
    assert after["port"] == before["port"]


def test_flaresolverr_test_connection_bounded_timeout_mocked(env, monkeypatch):
    client = TestClient(env.server.app)
    response = client.post("/api/settings", json={
        "flaresolverr": {"enabled": True, "host": "127.0.0.1", "port": 1}})
    assert response.status_code == 200

    calls = refuse_connections(monkeypatch)
    response = client.post("/api/settings/flaresolverr/test")

    assert response.status_code == 200
    status = str(response.json()["flaresolverr"]["status"]).lower()
    assert status not in OK_STATUSES
    assert len(calls) >= 1
    for call in calls:
        assert tuple(map(str, call["address"])) == ("127.0.0.1", "1")
        assert call["timeout"] is not None
        assert 0 < call["timeout"] <= 10
