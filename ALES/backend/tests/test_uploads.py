"""Stage 6: image upload endpoint (auth, validation, static serving)."""
from fastapi.testclient import TestClient
import main

ADMIN = "upload1234"


def _token(client):
    client.post("/api/auth/register", json={"access_code": ADMIN})
    r = client.post("/api/auth/login", json={"access_code": ADMIN})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def test_upload_image():
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100
    with TestClient(main.app) as client:
        h = {"Authorization": f"Bearer {_token(client)}"}

        # no auth -> 401
        r = client.post("/api/upload-image", files={"image": ("x.png", png, "image/png")})
        assert r.status_code == 401

        # wrong type -> 400
        r = client.post("/api/upload-image", headers=h,
                        files={"image": ("x.txt", b"hello", "text/plain")})
        assert r.status_code == 400

        # too big -> 400
        big = b"\x00" * (3 * 1024 * 1024)
        r = client.post("/api/upload-image", headers=h,
                        files={"image": ("big.png", big, "image/png")})
        assert r.status_code == 400

        # valid -> 200 + url + static serve returns same bytes
        r = client.post("/api/upload-image", headers=h,
                        files={"image": ("photo.png", png, "image/png")})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["success"] and d["url"].startswith("/uploads/") and d["url"].endswith(".png"), d
        r2 = client.get(d["url"])
        assert r2.status_code == 200 and r2.content == png, (r2.status_code, r2.text[:200])

        # webp/jpg accepted
        r = client.post("/api/upload-image", headers=h,
                        files={"image": ("photo.webp", b"\x00" * 10, "image/webp")})
        assert r.status_code == 200, r.text
        r = client.post("/api/upload-image", headers=h,
                        files={"image": ("photo.jpg", b"\xff\xd8\xff" + b"\x00" * 10, "image/jpeg")})
        assert r.status_code == 200, r.text
