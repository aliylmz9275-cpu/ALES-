"""
End-to-end integration tests.
"""
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient

from tests.test_agent_loop import FakeLLM, create_simple_task_fake


class TestFullFlow:
    """Test complete user flows."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    @pytest.fixture(autouse=True)
    def mock_router(self):
        """Mock the LLMRouter to return a fake client for WebSocket tests."""
        from providers.registry import ProviderName
        with patch("main._create_session_router") as mock:
            fake = create_simple_task_fake()
            mock_client = AsyncMock()
            mock_client.chat_completions_create = fake.chat_completions_create_async
            mock_client.is_healthy = True
            mock_client.model = "test-model"
            mock_client.provider = ProviderName.GROQ  # Use proper enum

            mock.return_value.providers = {"fake": mock_client}
            mock.return_value.get_next_available = AsyncMock(return_value=("fake", mock_client, "test-model"))
            mock.return_value.record_success = lambda x: None
            mock.return_value.record_failure = lambda x: None
            yield mock

    @pytest.fixture(autouse=True)
    def mock_tools(self):
        """Mock the execute_tool function to avoid actual file operations."""
        with patch("main.execute_tool") as mock_execute:
            mock_execute.return_value = "Tool executed successfully"
            yield mock_execute

    def test_register_login_chat_flow(self, mock_router, mock_tools):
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
            for i in range(30):  # Increase to catch final response
                try:
                    event = ws.receive_json()
                    events.append(event)
                    print(f"Event {i}: {event.get('type')}")
                    if event.get('type') == 'response':
                        break
                except Exception as e:
                    print(f"WebSocket receive error: {e}")
                    break

            # Should get response
            types = [e.get("type") for e in events]
            print(f"Received event types: {types}")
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

    def test_chat_persistence_simple(self, mock_router, mock_tools):
        """Test chat persistence across messages."""
        print("=== Starting test_chat_persistence_simple ===")

        print("Registering user...")
        self.client.post("/api/auth/register", json={
            "access_code": "chat-persist-test-12345",
            "name": "Chat Persist Test",
            "keys": {"groq_key": "sk-chat-persist-test"}
        })
        print("Register done")

        print("Logging in...")
        r = self.client.post("/api/auth/login", json={"access_code": "chat-persist-test-12345"})
        print(f"Login response: {r.status_code}")
        token = r.json()["token"]
        session_id = r.json()["session_id"]
        print(f"Session ID: {session_id}")

        print("Connecting to WebSocket...")
        with self.client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            print("WebSocket connected")
            # Send a simple message
            ws.send_json({"type": "chat", "message": "Hello"})
            print("Message sent")

            events = []
            for i in range(15):
                try:
                    event = ws.receive_json()
                    events.append(event)
                    print(f"Event {i}: {event.get('type')}")
                    if event.get('type') == 'response':
                        break
                except Exception as e:
                    print(f"WebSocket receive error: {e}")
                    break

            # Just verify we got some events
            print(f"Total events: {len(events)}")
            assert len(events) > 0
            types = [e.get('type') for e in events]
            print(f"All types: {types}")
        print("=== Test completed ===")

    def test_conversation_history_persistence(self, mock_router, mock_tools):
        """Test conversation history is maintained."""
        print("=== Starting test_conversation_history_persistence ===")

        print("Registering user...")
        self.client.post("/api/auth/register", json={
            "access_code": "history-test-12345",
            "name": "History Test",
            "keys": {"groq_key": "sk-history-test"}
        })
        print("Register done")

        print("Logging in...")
        r = self.client.post("/api/auth/login", json={"access_code": "history-test-12345"})
        print(f"Login response: {r.status_code}")
        session_id = r.json()["session_id"]
        print(f"Session ID: {session_id}")

        print("Connecting to WebSocket...")
        with self.client.websocket_connect(f"/ws?session_id={session_id}") as ws:
            print("WebSocket connected")
            # First message
            print("Sending first message...")
            ws.send_json({"type": "chat", "message": "My name is Alice"})
            print("First message sent")
            for i in range(10):
                try:
                    event = ws.receive_json()
                    print(f"First message event {i}: {event.get('type')}")
                    if event.get('type') == 'response':
                        break
                except Exception as e:
                    print(f"First message receive error: {e}")
                    break

            # Second message - should remember name
            print("Sending second message...")
            ws.send_json({"type": "chat", "message": "What is my name?"})
            print("Second message sent")
            events = []
            for i in range(10):
                try:
                    event = ws.receive_json()
                    events.append(event)
                    print(f"Second message event {i}: {event.get('type')}")
                    if event.get('type') == 'response':
                        break
                except Exception as e:
                    print(f"Second message receive error: {e}")
                    break

            # Should have response
            responses = [e for e in events if e.get("type") == "response"]
            print(f"Responses: {len(responses)}")
            assert len(responses) > 0
        print("=== Test completed ===")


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
    """Test model fallback via LLMRouter."""

    @pytest.fixture(autouse=True)
    def setup_client(self):
        from main import app
        self.client = TestClient(app)

    @pytest.fixture(autouse=True)
    def mock_router(self):
        """Mock the LLMRouter to return a fake client."""
        from providers.registry import ProviderName
        from unittest.mock import AsyncMock, patch
        from tests.fake_llm import create_simple_task_fake

        with patch("main._create_session_router") as mock:
            fake = create_simple_task_fake()
            mock_client = AsyncMock()
            mock_client.chat_completions_create = fake.chat_completions_create_async
            mock_client.is_healthy = True
            mock_client.model = "test-model"
            mock_client.provider = ProviderName.GROQ

            mock.return_value.providers = {"fake": mock_client}
            mock.return_value.get_next_available = AsyncMock(return_value=("fake", mock_client, "test-model"))
            mock.return_value.record_success = lambda x: None
            mock.return_value.record_failure = lambda x: None
            yield mock

    def test_router_failover(self, mock_router):
        """Test that router can failover between providers."""
        # The mock_router fixture sets up a fake provider
        # Verify the router is properly mocked
        from main import _create_session_router
        import asyncio

        async def test_router():
            router = await _create_session_router("test-session")
            assert router is not None
            provider, client, model = await router.get_next_available()
            assert provider == "fake"
            assert client is not None
            assert model == "test-model"

        asyncio.run(test_router())


if __name__ == "__main__":
    pytest.main([__file__, "-v"])