"""
Tests for authentication and authorization.
"""
import pytest
from fastapi.testclient import TestClient


class TestAuthEndpoints:
    """Test authentication REST endpoints."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_login_success(self, sample_profile_data):
        from profile_manager import save_profile

        # Create profile
        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        # Login
        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })

        assert response.status_code == 200
        data = response.json()
        assert data["success"]
        assert "token" in data
        assert "session_id" in data
        assert data["profile_name"] == sample_profile_data["name"]

    def test_login_invalid_code(self):
        response = self.client.post("/api/auth/login", json={
            "access_code": "invalid-code-12345"
        })

        assert response.status_code == 401
        data = response.json()
        assert not data["success"]

    def test_login_empty_code(self):
        response = self.client.post("/api/auth/login", json={
            "access_code": ""
        })

        assert response.status_code == 400

    def test_register_success(self):
        response = self.client.post("/api/auth/register", json={
            "access_code": "new-code-12345678",
            "name": "New Profile",
            "keys": {"groq_key": "sk-test-new"}
        })

        assert response.status_code == 200
        data = response.json()
        assert data["success"]
        assert "token" in data
        assert data["profile_name"] == "New Profile"

    def test_register_short_code_rejected(self):
        response = self.client.post("/api/auth/register", json={
            "access_code": "short",
            "name": "Test"
        })

        assert response.status_code == 400

    def test_logout(self, sample_profile_data):
        from profile_manager import save_profile

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })
        token = response.json()["token"]

        # Logout
        response = self.client.post("/api/auth/logout", headers={
            "Authorization": f"Bearer {token}"
        })
        assert response.status_code == 200

        # Token should be invalid
        response = self.client.get("/api/auth/me", headers={
            "Authorization": f"Bearer {token}"
        })
        assert response.status_code == 401

    def test_me_endpoint(self, sample_profile_data):
        from profile_manager import save_profile

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })
        token = response.json()["token"]

        response = self.client.get("/api/auth/me", headers={
            "Authorization": f"Bearer {token}"
        })

        assert response.status_code == 200
        data = response.json()
        assert data["success"]
        assert data["user_id"].startswith("user_")
        assert data["profile_name"] == sample_profile_data["name"]


class TestProfileEndpoints:
    """Test profile management endpoints (protected)."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_profile_me_requires_auth(self):
        response = self.client.get("/api/profile/me")
        assert response.status_code == 401

    def test_profile_me_with_auth(self, sample_profile_data):
        from profile_manager import save_profile

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })
        token = response.json()["token"]

        response = self.client.get("/api/profile/me", headers={
            "Authorization": f"Bearer {token}"
        })

        assert response.status_code == 200
        data = response.json()
        assert data["success"]
        assert data["profile_name"] == sample_profile_data["name"]
        assert "keys" in data
        # Keys should be masked
        for key_name, key_value in data["keys"].items():
            if key_value:
                assert key_value.endswith("...") or key_value == "***"


class TestProtectedEndpoints:
    """Test that endpoints require authentication."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_status_requires_auth(self):
        response = self.client.get("/status")
        assert response.status_code == 401

    def test_config_get_requires_auth(self):
        response = self.client.get("/config")
        assert response.status_code == 401

    def test_config_post_requires_auth(self):
        response = self.client.post("/config", json={})
        assert response.status_code == 401

    def test_profiles_list_requires_auth(self):
        response = self.client.get("/api/profiles")
        assert response.status_code == 401

    def test_speak_requires_auth(self):
        response = self.client.post("/speak", json={"text": "hello"})
        assert response.status_code == 401


class TestSessionMiddleware:
    """Test session middleware behavior."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_rate_limit_headers(self, sample_profile_data):
        from profile_manager import save_profile

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })
        token = response.json()["token"]

        # Make request and check rate limit headers
        response = self.client.get("/status", headers={
            "Authorization": f"Bearer {token}"
        })

        assert "X-RateLimit-Limit-Minute" in response.headers
        assert "X-RateLimit-Remaining-Minute" in response.headers
        assert "X-RateLimit-Limit-Hour" in response.headers

    def test_security_headers(self, sample_profile_data):
        from profile_manager import save_profile

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        response = self.client.post("/api/auth/login", json={
            "access_code": sample_profile_data["access_code"]
        })
        token = response.json()["token"]

        response = self.client.get("/status", headers={
            "Authorization": f"Bearer {token}"
        })

        assert response.headers.get("X-Content-Type-Options") == "nosniff"
        assert response.headers.get("X-Frame-Options") == "DENY"
        assert response.headers.get("X-XSS-Protection") == "1; mode=block"


class TestWebSocketAuth:
    """Test WebSocket authentication."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_websocket_requires_auth(self):
        from fastapi.testclient import TestClient

        from main import app

        client = TestClient(app)
        with client.websocket_connect("/ws") as ws:
            # Send a message to trigger auth check
            ws.send_json({"type": "chat", "message": "hello"})
            # Should receive error and then connection closes
            msg = ws.receive_json()
            assert msg["type"] == "error"
            assert "Authentication required" in msg["content"]
            # Next receive should raise (connection closed)
            with pytest.raises(Exception):
                ws.receive_json()

    def test_websocket_with_session_id(self, sample_profile_data, monkeypatch):
        from profile_manager import save_profile, load_profile
        from security.auth import create_session

        save_profile(
            sample_profile_data["access_code"],
            sample_profile_data["name"],
            sample_profile_data["keys"]
        )

        # Create session manually
        profile = load_profile(sample_profile_data["access_code"])
        session_id = create_session(
            user_id=f"user_{profile['id']}",
            access_code_hash=profile["access_code_hash"],
            profile_name=profile["name"],
            encrypted_keys=profile.get("encrypted_keys", {}),
            cwd="/tmp"
        )

        import main

        # Replace run_agent with a fast fake: yields one response then ends.
        # Mirrors the pattern in tests/test_ws_chat_no_hang.py so the websocket
        # round-trip is deterministic and can never hang, with no live backend,
        # external network, or API keys required.
        async def fake_run_agent(user_message, ws=None, conversation_history=None,
                                 session_id=None, conn_state=None, image=None, file=None, effort=None):
            yield {"type": "response", "content": "Merhaba! Size nasıl yardımcı olabilirim?"}

        monkeypatch.setattr(main, "run_agent", fake_run_agent)

        from fastapi.testclient import TestClient

        from main import app
        client = TestClient(app)

        with client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            ws.send_json({"type": "chat", "message": "Hello"})

            # Wait for a terminal event (response or error), bounded so it cannot hang.
            terminal = None
            for _ in range(20):
                evt = ws.receive_json()
                if evt.get("type") in ("response", "error"):
                    terminal = evt
                    break

            assert terminal is not None, "websocket chat hung: no terminal event"
            assert terminal["type"] == "response"
            assert isinstance(terminal.get("content", ""), str) and terminal["content"].strip()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])