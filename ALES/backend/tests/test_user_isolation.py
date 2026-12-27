"""P1-4: memory/projects/schedules/notifications live in the DB per user_id;
user A must never see, edit or delete user B's data."""
import db
from fastapi.testclient import TestClient
import main

CODE_A = "iso-user-a-12345678"
CODE_B = "iso-user-b-12345678"


def _login(client, code):
    r = client.post("/api/auth/register", json={"access_code": code, "name": code, "keys": {}})
    assert r.status_code in (200, 409), r.text
    r = client.post("/api/auth/login", json={"access_code": code})
    assert r.status_code == 200, r.text
    return r.json()


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_memory_is_per_user():
    with TestClient(main.app) as client:
        sa = _login(client, CODE_A)
        sb = _login(client, CODE_B)
        ha, hb = _auth(sa["token"]), _auth(sb["token"])

        ra = client.post("/api/memory", json={"text": "A'nin notu"}, headers=ha)
        assert ra.status_code == 200, ra.text
        item_id = ra.json()["item"]["id"]
        client.post("/api/memory", json={"text": "B'nin notu"}, headers=hb)

        ids_a = [i["id"] for i in client.get("/api/memory", headers=ha).json()["items"]]
        ids_b = [i["id"] for i in client.get("/api/memory", headers=hb).json()["items"]]
        assert item_id in ids_a
        assert item_id not in ids_b, "user B must not see user A's memory item"

        # B cannot edit or delete A's item
        assert client.put(f"/api/memory/{item_id}", json={"text": "bastirildi"}, headers=hb).status_code == 404
        assert client.delete(f"/api/memory/{item_id}", headers=hb).status_code == 404
        assert any(i["id"] == item_id for i in client.get("/api/memory", headers=ha).json()["items"])

        # DB layer: B's store must not contain A's text
        mem_b = db.get_user_memory(sb["user_id"])
        assert all("A'nin notu" != str(i.get("text")) for i in (mem_b.get("short") or []))


def test_projects_are_per_user():
    with TestClient(main.app) as client:
        sa = _login(client, CODE_A)
        sb = _login(client, CODE_B)
        ha, hb = _auth(sa["token"]), _auth(sb["token"])

        ra = client.post("/api/projects", json={"name": "A'nin projesi", "cwd": "/tmp/a"}, headers=ha)
        assert ra.status_code == 200, ra.text
        pid = ra.json()["project"]["id"]
        client.post("/api/projects", json={"name": "B'nin projesi", "cwd": "/tmp/b"}, headers=hb)

        ids_a = [p["id"] for p in client.get("/api/projects", headers=ha).json()["projects"]]
        ids_b = [p["id"] for p in client.get("/api/projects", headers=hb).json()["projects"]]
        assert pid in ids_a
        assert pid not in ids_b, "user B must not see user A's project"

        assert client.delete(f"/api/projects/{pid}", headers=hb).status_code == 404
        assert pid in [p["id"] for p in client.get("/api/projects", headers=ha).json()["projects"]]


def test_schedules_are_per_user():
    with TestClient(main.app) as client:
        sa = _login(client, CODE_A)
        sb = _login(client, CODE_B)
        ha, hb = _auth(sa["token"]), _auth(sb["token"])

        ra = client.post("/api/schedules", headers=ha,
                         json={"time": "03:45", "message": "A'nin zamanlamasi"})
        assert ra.status_code == 200, ra.text
        sid = ra.json()["schedule"]["id"]
        client.post("/api/schedules", headers=hb,
                    json={"time": "04:45", "message": "B'nin zamanlamasi"})

        ids_a = [s["id"] for s in client.get("/api/schedules", headers=ha).json()["schedules"]]
        ids_b = [s["id"] for s in client.get("/api/schedules", headers=hb).json()["schedules"]]
        assert sid in ids_a
        assert sid not in ids_b, "user B must not see user A's schedule"

        assert client.delete(f"/api/schedules/{sid}", headers=hb).status_code == 404
        assert sid in [s["id"] for s in client.get("/api/schedules", headers=ha).json()["schedules"]]


def test_notifications_are_per_user():
    with TestClient(main.app) as client:
        sa = _login(client, CODE_A)
        sb = _login(client, CODE_B)
        ha, hb = _auth(sa["token"]), _auth(sb["token"])

        db.append_user_notification(sa["user_id"], "Hatirlatma", "A'nin bildirimi", schedule_id="s1")
        db.append_user_notification(sb["user_id"], "Hatirlatma", "B'nin bildirimi", schedule_id="s2")

        msgs_a = [n.get("message") for n in client.get("/api/notifications", headers=ha).json()["notifications"]]
        msgs_b = [n.get("message") for n in client.get("/api/notifications", headers=hb).json()["notifications"]]
        assert "A'nin bildirimi" in msgs_a
        assert "A'nin bildirimi" not in msgs_b, "user B must not see user A's notification"
        assert "B'nin bildirimi" in msgs_b

        nid_a = [n["id"] for n in client.get("/api/notifications", headers=ha).json()["notifications"]
                 if n.get("message") == "A'nin bildirimi"][0]
        assert client.delete(f"/api/notifications/{nid_a}", headers=hb).status_code == 404
        assert any(n.get("message") == "A'nin bildirimi" for n in client.get("/api/notifications", headers=ha).json()["notifications"])
