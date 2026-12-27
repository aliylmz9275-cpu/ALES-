"""Stage 5: schedules + notifications CRUD (auth-protected)."""
import asyncio
import time
from fastapi.testclient import TestClient
import main

ADMIN_CODE = "admin1234"


def _token(client):
    r = client.post("/api/auth/register", json={"access_code": ADMIN_CODE})
    assert r.status_code in (200, 409), r.text
    r = client.post("/api/auth/login", json={"access_code": ADMIN_CODE})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


def _clean(client, headers):
    r = client.get("/api/schedules", headers=headers)
    for s in r.json().get("schedules", []):
        client.delete(f"/api/schedules/{s['id']}", headers=headers)
    r = client.get("/api/notifications", headers=headers)
    for n in r.json().get("notifications", []):
        client.delete(f"/api/notifications/{n['id']}", headers=headers)


def test_schedules_and_notifications_crud():
    with TestClient(main.app) as client:
        token = _token(client)
        headers = _auth_headers(token)
        _clean(client, headers)

        # empty schedules
        r = client.get("/api/schedules", headers=headers)
        assert r.status_code == 200 and r.json()["success"]
        assert r.json()["schedules"] == []

        # add valid schedule
        r = client.post("/api/schedules", headers=headers,
                        json={"time": "09:05", "message": "gunluk hatirlatma"})
        assert r.status_code == 200 and r.json()["success"], r.text
        sid = r.json()["schedule"]["id"]
        assert r.json()["schedule"]["time"] == "09:05"

        # invalid time rejected
        r = client.post("/api/schedules", headers=headers,
                        json={"time": "25:00", "message": "x"})
        assert r.status_code == 400
        r = client.post("/api/schedules", headers=headers,
                        json={"time": "09:60", "message": "x"})
        assert r.status_code == 400

        # list now has one
        r = client.get("/api/schedules", headers=headers)
        assert len(r.json()["schedules"]) == 1

        # notifications empty at start
        r = client.get("/api/notifications", headers=headers)
        assert r.status_code == 200 and r.json()["success"]
        assert r.json()["notifications"] == []

        # delete schedule
        r = client.delete(f"/api/schedules/{sid}", headers=headers)
        assert r.status_code == 200 and r.json()["success"], r.text
        r = client.get("/api/schedules", headers=headers)
        assert r.json()["schedules"] == []

        # delete nonexistent -> 404
        r = client.delete("/api/schedules/nope", headers=headers)
        assert r.status_code == 404

        # unauthenticated rejected
        r = client.get("/api/schedules")
        assert r.status_code == 401

        # notification CRUD via append-like flow: add schedule that matches now? skip;
        # instead test notifications delete on seeded item through schedule at current minute
        now = time.strftime("%H:%M")
        r = client.post("/api/schedules", headers=headers,
                        json={"time": now, "message": "anlik bildirim"})
        assert r.status_code == 200
        # wait for schedule loop (30s) is slow; seed notification directly via endpoint? no endpoint.
        # Verify schedule exists and can be deleted without firing.
        r = client.get("/api/schedules", headers=headers)
        assert len(r.json()["schedules"]) == 1
        rid = r.json()["schedules"][0]["id"]
        r = client.delete(f"/api/schedules/{rid}", headers=headers)
        assert r.status_code == 200


def test_schedule_loop_fires_now():
    """Schedule matching current minute produces a notification within ~90s."""
    with TestClient(main.app) as client:
        token = _token(client)
        headers = _auth_headers(token)
        _clean(client, headers)
        # target: ~1 minute ahead (next HH:MM boundary, reached well within
        # the 90s deadline since the loop wakes every 30s)
        target = time.strftime("%H:%M", time.localtime(time.time() + 60))
        client.post("/api/schedules", headers=headers,
                    json={"time": target, "message": "donga testi"})
        deadline = time.time() + 90
        found = False
        notes = []
        while time.time() < deadline:
            r = client.get("/api/notifications", headers=headers)
            notes = r.json().get("notifications", [])
            if any(n.get("message") == "donga testi" for n in notes):
                found = True
                break
            time.sleep(3)
        assert found, f"schedule loop did not fire; notifications: {notes}"
