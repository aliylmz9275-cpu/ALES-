"""
Tests for memory endpoints (TASARIM.MD #3: Hafiza ekrani).
GET/POST/PUT/DELETE /api/memory over memory.json 'short' listesi.
"""
import pytest
from fastapi.testclient import TestClient


class TestMemoryEndpoints:
    """Test memory REST endpoints (auth required)."""

    @pytest.fixture(autouse=True)
    def setup(self):
        from main import app
        self.client = TestClient(app)
        # Kayit + giris yap, token al (tum hafiza endpointleri kimlik dogrulamali)
        code = "mem-test-code-12345678"
        self.client.post("/api/auth/register", json={"access_code": code, "name": "Mem Test", "keys": {}})
        r = self.client.post("/api/auth/login", json={"access_code": code})
        assert r.status_code == 200, r.text
        self.headers = {"Authorization": f"Bearer {r.json()['token']}"}
        # Paylasik memory.json her testten once ve sonra temiz baslasin
        self.client.delete("/api/memory/all", headers=self.headers)
        yield
        self.client.delete("/api/memory/all", headers=self.headers)

    def test_memory_empty_initially(self):
        r = self.client.get("/api/memory", headers=self.headers)
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True
        assert r.json()["items"] == []

    def test_memory_requires_auth(self):
        r = self.client.get("/api/memory")
        assert r.status_code == 401
        r = self.client.post("/api/memory", json={"text": "x"})
        assert r.status_code == 401
        r = self.client.delete("/api/memory/all")
        assert r.status_code == 401

    def test_memory_add_empty_rejected(self):
        r = self.client.post("/api/memory", json={"text": "   "}, headers=self.headers)
        assert r.status_code == 400
        r = self.client.post("/api/memory", json={}, headers=self.headers)
        assert r.status_code == 400

    def test_memory_add_and_list(self):
        r = self.client.post("/api/memory", json={"text": "ekleme testi hatirlatmasi"}, headers=self.headers)
        assert r.status_code == 200, r.text
        item = r.json()["item"]
        assert item["text"] == "ekleme testi hatirlatmasi"
        assert item.get("id") and item.get("time")

        r = self.client.get("/api/memory", headers=self.headers)
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1
        assert items[0]["id"] == item["id"]

    def test_memory_edit(self):
        r = self.client.post("/api/memory", json={"text": "eski"}, headers=self.headers)
        item = r.json()["item"]
        r = self.client.put(f"/api/memory/{item['id']}", json={"text": "yeni metin"}, headers=self.headers)
        assert r.status_code == 200, r.text
        assert r.json()["item"]["text"] == "yeni metin"

        r = self.client.get("/api/memory", headers=self.headers)
        assert len(r.json()["items"]) == 1
        assert r.json()["items"][0]["text"] == "yeni metin"

    def test_memory_edit_empty_rejected(self):
        r = self.client.post("/api/memory", json={"text": "korunacak"}, headers=self.headers)
        item = r.json()["item"]
        r = self.client.put(f"/api/memory/{item['id']}", json={"text": "   "}, headers=self.headers)
        assert r.status_code == 400
        # Degismez kalmali
        r = self.client.get("/api/memory", headers=self.headers)
        assert r.json()["items"][0]["text"] == "korunacak"

    def test_memory_edit_not_found(self):
        r = self.client.put("/api/memory/nope-id-12345", json={"text": "x"}, headers=self.headers)
        assert r.status_code == 404

    def test_memory_delete(self):
        r = self.client.post("/api/memory", json={"text": "silinecek"}, headers=self.headers)
        item = r.json()["item"]
        r = self.client.delete(f"/api/memory/{item['id']}", headers=self.headers)
        assert r.status_code == 200, r.text

        r = self.client.get("/api/memory", headers=self.headers)
        assert r.json()["items"] == []

    def test_memory_delete_not_found(self):
        r = self.client.delete("/api/memory/nope-id-12345", headers=self.headers)
        assert r.status_code == 404

    def test_memory_clear_all(self):
        self.client.post("/api/memory", json={"text": "bir"}, headers=self.headers)
        self.client.post("/api/memory", json={"text": "iki"}, headers=self.headers)
        r = self.client.delete("/api/memory/all", headers=self.headers)
        assert r.status_code == 200, r.text
        assert r.json()["cleared"] is True

        r = self.client.get("/api/memory", headers=self.headers)
        assert r.json()["items"] == []
