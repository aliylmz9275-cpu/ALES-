import pytest
from fastapi.testclient import TestClient

MASTER = "owner-master-code-123456"


@pytest.fixture
def client(monkeypatch):
    import main
    monkeypatch.setenv("ALES_CLOUD_MODE", "1")
    monkeypatch.setenv("ALES_ACCESS_KEY", MASTER)
    return TestClient(main.app)


def test_stranger_cannot_register(client):
    r = client.post("/api/auth/register", json={"access_code": "attacker-code-12345", "name": "x"})
    assert r.status_code == 403


def test_owner_can_register_and_login(client):
    r = client.post("/api/auth/register", json={"access_code": MASTER, "name": "Owner"})
    assert r.status_code == 200 and r.json()["success"]
    r = client.post("/api/auth/login", json={"access_code": MASTER})
    assert r.status_code == 200 and "token" in r.json()


def test_stranger_cannot_login(client):
    r = client.post("/api/auth/login", json={"access_code": "attacker-code-12345"})
    assert r.status_code == 401


def test_healthz_is_public(client):
    assert client.get("/healthz").json() == {"ok": True}
