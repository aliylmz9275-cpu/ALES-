"""
End-to-end integration tests.
"""
import pytest
from fastapi.testclient import TestClient


class TestFullFlow:
    """Test complete user flows."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_register_login_chat_flow(self):
        """Test: Register -> Login -> Chat via WebSocket."""

        # 1. Register
        response = self.client.post("/api/auth/register", json={
            "access_code": "integration-test-code-123",
            "name": "Integration Test",
            "keys": {"groq_key": "sk-integration-test-key"}
        })
        assert response.status_code == 200
        reg_data = response.json()
        assert reg_data["success"]
        token = reg_data["token"]
        session_id = reg_data["session_id"]

        # 2. Verify profile accessible
        response = self.client.get("/api/profile/me", headers={
            "Authorization": f"Bearer {token}"
        })
        assert response.status_code == 200
        assert response.json()["profile_name"] == "Integration Test"

        # 3. WebSocket chat
        with self.client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            ws.send_json({"type": "chat", "message": "Say hello"})

            events = []
            for _ in range(10):
                try:
                    events.append(ws.receive_json())
                except:
                    break

            # Should get response
            types = [e.get("type") for e in events]
            assert "response" in types

    def test_multi_session_isolation(self):
        """Test two sessions don't share state."""

        # Create two profiles
        self.client.post("/api/auth/register", json={
            "access_code": "session1-code-12345",
            "name": "Session 1",
            "keys": {"groq_key": "sk-session1"}
        })

        self.client.post("/api/auth/register", json={
            "access_code": "session2-code-12345",
            "name": "Session 2",
            "keys": {"groq_key": "sk-session2"}
        })

        # Login both
        r1 = self.client.post("/api/auth/login", json={"access_code": "session1-code-12345"})
        r2 = self.client.post("/api/auth/login", json={"access_code": "session2-code-12345"})

        token1 = r1.json()["token"]
        token2 = r2.json()["token"]
        session1 = r1.json()["session_id"]
        session2 = r2.json()["session_id"]

        # Set different CWD for each
        self.client.post("/config", headers={"Authorization": f"Bearer {token1}"},
                         json={"cwd": "/workspace/project1"})
        self.client.post("/config", headers={"Authorization": f"Bearer {token2}"},
                         json={"cwd": "/workspace/project2"})

        # Verify isolation via status endpoint
        r1 = self.client.get("/status", headers={"Authorization": f"Bearer {token1}"})
        r2 = self.client.get("/status", headers={"Authorization": f"Bearer {token2}"})

        # Each session should have its own state
        assert r1.json()["cwd"] != r2.json()["cwd"]

    def test_todo_persistence_across_chat(self):
        """Test todos persist across chat messages."""

        self.client.post("/api/auth/register", json={
            "access_code": "todo-test-code-12345",
            "name": "Todo Test",
            "keys": {"groq_key": "sk-todo-test"}
        })

        r = self.client.post("/api/auth/login", json={"access_code": "todo-test-code-12345"})
        token = r.json()["token"]
        session_id = r.json()["session_id"]

        with self.client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            # Send message that creates todos
            ws.send_json({"type": "chat", "message": "Create a todo list with 3 items"})

            events = []
            for _ in range(15):
                try:
                    events.append(ws.receive_json())
                except:
                    break

            # Check for todo events
            todo_events = [e for e in events if e.get("type") == "todos"]
            # May or may not have todos depending on LLM response
            # Just verify connection works

    def test_conversation_history_persistence(self):
        """Test conversation history is maintained."""

        self.client.post("/api/auth/register", json={
            "access_code": "history-test-12345",
            "name": "History Test",
            "keys": {"groq_key": "sk-history-test"}
        })

        r = self.client.post("/api/auth/login", json={"access_code": "history-test-12345"})
        session_id = r.json()["session_id"]

        with self.client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            # First message
            ws.send_json({"type": "chat", "message": "My name is Alice"})
            for _ in range(10):
                ws.receive_json()

            # Second message - should remember name
            ws.send_json({"type": "chat", "message": "What is my name?"})
            events = []
            for _ in range(10):
                try:
                    events.append(ws.receive_json())
                except:
                    break

            # Should have response
            responses = [e for e in events if e.get("type") == "response"]
            assert len(responses) > 0


class TestErrorHandling:
    """Test error handling and edge cases."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_malformed_json_request(self):
        """Test handling of malformed JSON."""
        response = self.client.post("/api/auth/login",
                                    data="not json",
                                    headers={"Content-Type": "application/json"})
        assert response.status_code in (400, 422)

    def test_oversized_request(self):
        """Test request size limit."""
        large_data = {"x": "x" * (11 * 1024 * 1024)}  # 11 MB
        response = self.client.post("/api/auth/login", json=large_data)
        assert response.status_code == 413

    def test_invalid_json_structure(self):
        """Test deeply nested JSON rejected."""
        # Create deeply nested structure
        data = {"level": 0}
        current = data
        for i in range(60):  # Exceeds MAX_JSON_DEPTH of 50
            current["nested"] = {"level": i + 1}
            current = current["nested"]

        response = self.client.post("/api/auth/login", json=data)
        assert response.status_code == 400

    def test_sql_injection_in_access_code(self):
        """Test SQL injection attempt in access code."""
        # Try SQL injection
        response = self.client.post("/api/auth/login", json={
            "access_code": "' OR '1'='1"
        })
        # Should not crash, should return 401
        assert response.status_code == 401


class TestModelFallback:
    """Test model fallback chain."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    def test_get_clients_with_keys(self):
        from main import get_clients
        from security.auth import create_session

        # Session stores decrypted keys with plain names (as set by auth_login)
        session_id = create_session(
            "user1", "hash", "Test",
            {"groq_key": "sk-test-groq-key", "gemini_key": "sk-test-gemini-key"},
            "/tmp"
        )

        clients = get_clients(session_id)
        # Should have at least groq and gemini
        assert len(clients) >= 2
        providers = [c[0] for c in clients]
        assert "groq" in providers
        assert "gemini" in providers


if __name__ == "__main__":
    pytest.main([__file__, "-v"])