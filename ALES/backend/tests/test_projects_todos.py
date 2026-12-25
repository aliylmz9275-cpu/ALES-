"""
Tests for projects and todos endpoints (TASARIM.MD #6 / kullanici aşama 4).
Projeler = paylasik config.json['projects']; yapilacaklar = oturum bazli.
"""
import pytest
from fastapi.testclient import TestClient


class TestProjectsTodosEndpoints:
    """Test project and todo REST endpoints (auth required)."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from main import app
        self.client = TestClient(app)
        code = "pt-test-code-12345678"
        self.client.post("/api/auth/register", json={"access_code": code, "name": "PT Test", "keys": {}})
        r = self.client.post("/api/auth/login", json={"access_code": code})
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['token']}"}
        # Temiz baslangic (proje listesi paylasik config.json'dan)
        for p in (self.client.get("/api/projects", headers=self.headers).json().get("projects") or []):
            self.client.delete(f"/api/projects/{p['id']}", headers=self.headers)
        self.client.post("/api/todos", json={"todos": []}, headers=self.headers)
        yield
        for p in (self.client.get("/api/projects", headers=self.headers).json().get("projects") or []):
            self.client.delete(f"/api/projects/{p['id']}", headers=self.headers)

    def test_projects_empty_initially(self):
        r = self.client.get("/api/projects", headers=self.headers)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["success"] is True
        assert d["projects"] == []
        assert d["active"] is None

    def test_projects_require_auth(self):
        assert self.client.get("/api/projects").status_code == 401
        assert self.client.post("/api/projects", json={"name": "x"}).status_code == 401
        assert self.client.post("/api/projects/active", json={"project_id": "1"}).status_code == 401
        assert self.client.delete("/api/projects/1").status_code == 401

    def test_project_add_empty_name_rejected(self):
        r = self.client.post("/api/projects", json={"name": "   "}, headers=self.headers)
        assert r.status_code == 400
        r = self.client.post("/api/projects", json={}, headers=self.headers)
        assert r.status_code == 400

    def test_project_add_and_list(self):
        r = self.client.post("/api/projects", json={"name": "web sitesi", "cwd": "/tmp/proje1"}, headers=self.headers)
        assert r.status_code == 200, r.text
        p = r.json()["project"]
        assert p["name"] == "web sitesi"
        assert p["cwd"] == "/tmp/proje1"
        assert p.get("id") and p.get("created_at")

        r = self.client.get("/api/projects", headers=self.headers)
        d = r.json()
        assert len(d["projects"]) == 1
        assert d["projects"][0]["id"] == p["id"]
        assert d["active"] is None

    def test_project_set_active(self):
        r = self.client.post("/api/projects", json={"name": "p1", "cwd": "/tmp/p1"}, headers=self.headers)
        pid = r.json()["project"]["id"]
        r = self.client.post("/api/projects/active", json={"project_id": pid}, headers=self.headers)
        assert r.status_code == 200, r.text
        assert r.json()["active"] == pid
        assert r.json()["cwd"] == "/tmp/p1"

        r = self.client.get("/api/projects", headers=self.headers)
        assert r.json()["active"] == pid

    def test_project_set_active_not_found(self):
        r = self.client.post("/api/projects/active", json={"project_id": "nope-id"}, headers=self.headers)
        assert r.status_code == 404

    def test_project_delete(self):
        r = self.client.post("/api/projects", json={"name": "silinecek", "cwd": "/tmp/x"}, headers=self.headers)
        pid = r.json()["project"]["id"]
        r = self.client.delete(f"/api/projects/{pid}", headers=self.headers)
        assert r.status_code == 200, r.text

        r = self.client.get("/api/projects", headers=self.headers)
        assert r.json()["projects"] == []

    def test_project_delete_not_found(self):
        r = self.client.delete("/api/projects/nope-id-12345", headers=self.headers)
        assert r.status_code == 404

    def test_todos_empty_initially(self):
        r = self.client.get("/api/todos", headers=self.headers)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["success"] is True
        assert d["todos"] == []

    def test_todos_add_toggle_delete(self):
        self.client.post("/api/todos", json={"todos": [
            {"id": "t1", "text": "birinci gorev", "status": "pending"},
            {"id": "t2", "text": "ikinci gorev", "status": "in_progress"},
        ]}, headers=self.headers)

        r = self.client.get("/api/todos", headers=self.headers)
        assert r.status_code == 200
        assert len(r.json()["todos"]) == 2

        # t1'i done yap
        items = r.json()["todos"]
        items[0]["status"] = "done"
        self.client.post("/api/todos", json={"todos": items}, headers=self.headers)

        r = self.client.get("/api/todos", headers=self.headers)
        ts = r.json()["todos"]
        assert ts[0]["status"] == "done"
        assert ts[1]["status"] == "in_progress"

        # t2'yi sil
        self.client.post("/api/todos", json={"todos": [ts[0]]}, headers=self.headers)
        r = self.client.get("/api/todos", headers=self.headers)
        assert len(r.json()["todos"]) == 1
        assert r.json()["todos"][0]["id"] == "t1"

    def test_todos_not_list_rejected(self):
        r = self.client.post("/api/todos", json={"todos": "degil"}, headers=self.headers)
        assert r.status_code == 400
