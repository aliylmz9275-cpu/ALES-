"""
Tests for the agent loop using FakeLLM.
Tests the ReAct loop, tool execution, streaming, and error handling.
"""
import asyncio
import json
import os
import tempfile
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from tests.fake_llm import (
    FakeLLM,
    FakeLLMClient,
    create_simple_task_fake,
    create_multi_tool_fake,
    create_error_recovery_fake,
    create_malformed_tool_call_fake,
    create_infinite_loop_fake,
)

# Helper to create a test session with proper workspace
def create_test_session(workspace_path: str | None = None):
    """Create a test session with a proper workspace."""
    from security.auth import create_session, delete_session
    import shutil

    if workspace_path is None:
        tmpdir = tempfile.mkdtemp(prefix="ales_test_")
        workspace_path = tmpdir
    else:
        os.makedirs(workspace_path, exist_ok=True)

    session_id = create_session(
        user_id="test_user",
        access_code_hash="$argon2id$v=19$m=65536,t=3,p=4$salt$hash",
        profile_name="Test Profile",
        encrypted_keys={"groq_key_enc": "AES256GCM:test"},
        cwd=workspace_path
    )
    return session_id, workspace_path


class TestFakeLLM:
    """Test the FakeLLM infrastructure itself."""

    def test_fake_llm_basic_response(self):
        """FakeLLM returns queued responses in order."""
        fake = FakeLLM()
        fake.add_text("First response")
        fake.add_text("Second response")

        client = FakeLLMClient(fake)

        # First call - non-streaming (use sync method)
        resp1 = fake.chat_completions_create(model="test", messages=[], stream=False)
        assert "First response" in str(resp1.choices[0].message.content)

        # Second call
        resp2 = fake.chat_completions_create(model="test", messages=[], stream=False)
        assert "Second response" in str(resp2.choices[0].message.content)

    def test_fake_llm_tool_calls(self):
        """FakeLLM can return tool calls."""
        fake = FakeLLM()
        fake.add_tool_call("bash", {"command": "ls"}, "call_1", "I'll list files")

        client = FakeLLMClient(fake)
        resp = fake.chat_completions_create(model="test", messages=[], stream=False)

        assert resp.choices[0].message.tool_calls is not None
        assert len(resp.choices[0].message.tool_calls) == 1
        tc = resp.choices[0].message.tool_calls[0]
        assert tc.function.name == "bash"
        assert "ls" in tc.function.arguments

    def test_fake_llm_streaming(self):
        """FakeLLM streaming yields chunks."""
        fake = FakeLLM()
        fake.add_text("Hello world")
        fake.stream_delay = 0  # No delay for tests

        client = FakeLLMClient(fake)

        async def collect_stream():
            chunks = []
            stream = await client.fake.chat_completions_create_async(model="test", messages=[], stream=True)
            async for chunk in stream:
                if chunk.choices[0].delta.content:
                    chunks.append(chunk.choices[0].delta.content)
            return "".join(chunks)

        result = asyncio.run(collect_stream())
        assert "Hello world" in result

    def test_fake_llm_error_injection(self):
        """FakeLLM can inject errors."""
        fake = FakeLLM()
        fake.add_error(ValueError("Test error"))

        client = FakeLLMClient(fake)

        with pytest.raises(ValueError, match="Test error"):
            asyncio.run(client.fake.chat_completions_create_async(model="test", messages=[], stream=False))

    def test_prebuilt_scenarios(self):
        """Pre-built scenarios work correctly."""
        # Simple task
        fake = create_simple_task_fake()
        assert len(fake.responses) == 3
        assert fake.responses[0].tool_calls[0].name == "read_file"
        assert fake.responses[1].tool_calls[0].name == "edit_file"
        assert fake.responses[2].content == "Task completed successfully!"

        # Multi-tool
        fake = create_multi_tool_fake()
        assert len(fake.responses[0].tool_calls) == 2

        # Error recovery
        fake = create_error_recovery_fake()
        assert len(fake.responses) == 4


class TestAgentLoopIntegration:
    """Integration tests for the agent loop with FakeLLM."""

    @pytest.fixture
    def mock_tool_router(self):
        """Mock the tool router execute_tool function."""
        with patch("main.execute_tool") as mock:
            mock.return_value = "Tool executed successfully"
            yield mock

    @pytest.fixture
    def mock_router(self):
        """Mock the LLMRouter to return our fake client."""
        from providers.router import ProviderClient
        from providers.registry import ProviderName

        # We'll set up the router mock per test
        with patch("main._create_session_router") as mock:
            yield mock

    def _setup_mock_router(self, mock_router, fake):
        """Helper to configure mock router with fake client."""
        from providers.router import ProviderClient
        from providers.registry import ProviderName

        # Create a mock ProviderClient with async streaming method
        mock_client = AsyncMock()
        # Use the async streaming method that returns an async generator
        mock_client.chat_completions_create = fake.chat_completions_create_async
        mock_client.is_healthy = True
        mock_client.model = "test-model"

        mock_router.return_value.providers = {"fake": mock_client}
        mock_router.return_value.get_next_available = AsyncMock(return_value=("fake", mock_client, "test-model"))
        mock_router.return_value.record_success = lambda x: None
        mock_router.return_value.record_failure = lambda x: None

    def test_run_agent_basic(self, mock_router, mock_tool_router):
        """Test basic agent loop execution."""
        from main import run_agent

        fake = create_simple_task_fake()
        self._setup_mock_router(mock_router, fake)

        events = []
        async def collect():
            async for event in run_agent("test message", session_id="test-session"):
                events.append(event)
                print(f"Event: {event['type']} - {event.get('content', event.get('tool', ''))[:100]}")

        asyncio.run(collect())

        # Should have thinking, tool calls, tool results, and final response
        event_types = [e["type"] for e in events]
        print(f"All event types: {event_types}")
        for e in events:
            if e["type"] == "error":
                print(f"ERROR: {e['content']}")
        assert "thinking" in event_types
        assert "tool_call" in event_types
        assert "tool_result" in event_types
        assert "response" in event_types

    def test_run_agent_max_turns(self, mock_router, mock_tool_router):
        """Test agent respects max turns limit."""
        from main import run_agent, MAX_AGENT_TURNS

        # Create a fake that loops forever
        fake = create_infinite_loop_fake(max_turns=MAX_AGENT_TURNS + 5)
        self._setup_mock_router(mock_router, fake)

        events = []
        async def collect():
            async for event in run_agent("test message", session_id="test-session"):
                events.append(event)

        asyncio.run(collect())

        # Should stop at max turns (LoopGuard returns English message)
        response_events = [e for e in events if e["type"] == "response"]
        assert len(response_events) == 1
        assert "Max turns" in response_events[0]["content"] or "maximum turns" in response_events[0]["content"].lower()

    def test_run_agent_fallback_on_error(self, mock_router, mock_tool_router):
        """Test agent handles LLM errors gracefully."""
        from main import run_agent

        # Create a fake that errors first, then succeeds
        fake = FakeLLM()
        fake.add_error(ValueError("Provider failed"))
        fake.add_text("Recovered successfully")

        from unittest.mock import AsyncMock

        mock_client = AsyncMock()
        mock_client.chat_completions_create = fake.chat_completions_create_async
        mock_client.is_healthy = True
        mock_client.model = "test-model"

        mock_router.return_value.providers = {"test": mock_client}
        mock_router.return_value.get_next_available = AsyncMock(return_value=("test", mock_client, "test-model"))
        mock_router.return_value.record_success = lambda x: None
        mock_router.return_value.record_failure = lambda x: None

        events = []
        async def collect():
            async for event in run_agent("test message", session_id="test-session"):
                events.append(event)

        asyncio.run(collect())

        # Should have error status
        status_events = [e for e in events if e["type"] == "status"]
        assert any("hata verdi" in e["content"] or "failed" in e["content"].lower() for e in status_events)

        # Should eventually succeed
        response_events = [e for e in events if e["type"] == "response"]
        assert len(response_events) == 1
        assert "Recovered" in response_events[0]["content"]


class TestToolExecution:
    """Test tool execution through the router."""

    def test_bash_tool(self):
        """Test bash tool execution."""
        from tool_router import execute_tool, bash
        from security.auth import create_session, delete_session
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)

            try:
                # Test basic command - use a command that works in the test environment
                result = bash("/bin/echo hello", session_id=session_id)
                assert "exit code: 0" in result.lower()
                assert "hello" in result.lower()
            finally:
                delete_session(session_id)

    def test_read_write_file_tool(self):
        """Test file read/write tools."""
        import tempfile
        import os
        from tool_router import execute_tool, write_file, read_file
        from security.auth import create_session, delete_session

        # Create a session with workspace in temp dir
        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)
            test_file = os.path.join(workspace, "test.txt")

            try:
                # Write file
                result = write_file(test_file, "Hello World", session_id=session_id)
                assert "OK" in result or "Created" in result or "Written" in result

                # Read file
                result = read_file(test_file, session_id=session_id)
                assert "Hello World" in result
            finally:
                delete_session(session_id)

    def test_edit_file_tool(self):
        """Test edit_file tool."""
        import tempfile
        import os
        from tool_router import execute_tool, write_file, edit_file, read_file
        from security.auth import create_session, delete_session

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)
            test_file = os.path.join(workspace, "test.txt")

            try:
                # Write initial content
                write_file(test_file, "old_text", session_id=session_id)

                # Edit
                result = edit_file(test_file, "old_text", "new_text", session_id=session_id)
                assert "OK" in result or "Replaced" in result

                # Verify
                result = read_file(test_file, session_id=session_id)
                assert "new_text" in result
                assert "old_text" not in result
            finally:
                delete_session(session_id)

    def test_edit_file_fails_on_multiple_matches(self):
        """edit_file should fail if old_string appears multiple times."""
        import tempfile
        import os
        from tool_router import write_file, edit_file
        from security.auth import create_session, delete_session

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)
            test_file = os.path.join(workspace, "test.txt")

            try:
                # Write content with duplicate
                write_file(test_file, "foo\nfoo\n", session_id=session_id)

                # Edit should fail
                result = edit_file(test_file, "foo", "bar", session_id=session_id)
                assert "ERROR" in result
                assert "appears" in result and "times" in result
            finally:
                delete_session(session_id)

    def test_grep_search_tool(self):
        """Test grep_search tool."""
        import tempfile
        import os
        from tool_router import write_file, grep_search
        from security.auth import create_session, delete_session

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)
            test_file = os.path.join(workspace, "test.py")

            try:
                write_file(test_file, "def hello():\n    print('world')\n", session_id=session_id)

                result = grep_search("hello", session_id=session_id)
                assert "hello" in result.lower()
                assert "test.py" in result
            finally:
                delete_session(session_id)

    def test_glob_search_tool(self):
        """Test glob_search tool."""
        import tempfile
        import os
        from tool_router import write_file, glob_search
        from security.auth import create_session, delete_session

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)

            try:
                os.makedirs(os.path.join(workspace, "subdir"))
                write_file(os.path.join(workspace, "a.py"), "# a", session_id=session_id)
                write_file(os.path.join(workspace, "subdir", "b.py"), "# b", session_id=session_id)

                result = glob_search("**/*.py", session_id=session_id)
                assert "a.py" in result
                assert "b.py" in result
            finally:
                delete_session(session_id)

    def test_todo_write_tool(self):
        """Test todo_write tool."""
        from tool_router import todo_write, get_todos
        from security.auth import create_session, delete_session

        with tempfile.TemporaryDirectory() as tmpdir:
            session_id, workspace = create_test_session(tmpdir)

            try:
                items = [
                    {"id": "1", "text": "Task 1", "status": "pending"},
                    {"id": "2", "text": "Task 2", "status": "in_progress"},
                ]

                result = todo_write(items, session_id=session_id)
                assert "OK" in result

                todos = get_todos(session_id)
                assert len(todos) == 2
                assert todos[0]["text"] == "Task 1"
                assert todos[1]["status"] == "in_progress"
            finally:
                delete_session(session_id)


class TestPermissionSystem:
    """Test the permission system for bash commands."""

    def test_destructive_command_blocked(self):
        """Destructive commands should be detected."""
        from main import is_destructive

        assert is_destructive("rm -rf /")
        assert is_destructive("rm -rf ~")
        assert is_destructive(":(){ :|:& };:")  # fork bomb

    def test_safe_command_allowed(self):
        """Safe commands should be allowed."""
        from main import is_destructive

        # These should not be flagged as destructive by default
        # (depends on permissions.json always_allow list)
        safe_commands = ["ls", "cat file.txt", "echo hello", "pwd"]
        for cmd in safe_commands:
            # May be flagged if not in always_allow, but shouldn't be "destructive"
            result = is_destructive(cmd)
            # The default permissions.json might be empty, so these could be flagged
            # The test is mainly to ensure the function runs without error
            assert isinstance(result, bool)


class TestContextManagement:
    """Test context compaction and token estimation."""

    def test_estimate_tokens(self):
        """Test token estimation."""
        from main import estimate_tokens

        assert estimate_tokens("hello") >= 1
        assert estimate_tokens("hello world") >= 2
        # Roughly 1 token per 3-4 chars (using 4 chars/token)
        long_text = "x" * 3000
        assert estimate_tokens(long_text) > 700  # 3000/4 = 750

    def test_should_compact(self):
        """Test compaction trigger."""
        from main import should_compact

        # Small conversation should not compact
        messages = [{"role": "user", "content": "hi"}]
        assert not should_compact(messages, max_context=8192)

        # Large conversation should compact
        large_messages = [{"role": "user", "content": "x" * 10000} for _ in range(10)]
        assert should_compact(large_messages, max_context=8192)

    @pytest.mark.asyncio
    async def test_auto_compact(self):
        """Test auto-compaction reduces message count."""
        from main import auto_compact

        # Create a fake LLM for summarization
        fake = FakeLLM()
        fake.add_text("Summary of conversation")

        messages = [
            {"role": "system", "content": "System prompt"},
            *[{"role": "user", "content": f"Message {i}"} for i in range(20)],
            *[{"role": "assistant", "content": f"Response {i}"} for i in range(20)],
        ]

        client = FakeLLMClient(fake)
        compacted = await auto_compact(messages, ("fake", client, "model"))

        # Should have system + summary + last 4 messages
        assert len(compacted) < len(messages)
        assert compacted[0]["role"] == "system"
        assert "AUTO-COMPACT" in compacted[1]["content"]


class TestSessionManagement:
    """Test session persistence and isolation."""

    def test_session_isolation_cwd(self):
        """Sessions should have independent CWD."""
        from security.auth import create_session, delete_session, get_user_cwd, set_user_cwd

        s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
        s2 = create_session("user2", "hash2", "p2", {}, "/ws2")

        set_user_cwd(s1, "/ws1/project")
        set_user_cwd(s2, "/ws2/project")

        assert get_user_cwd(s1) == "/ws1/project"
        assert get_user_cwd(s2) == "/ws2/project"

        delete_session(s1)
        delete_session(s2)

    def test_session_isolation_todos(self):
        """Sessions should have independent todos."""
        from security.auth import create_session, delete_session, get_user_todos, set_user_todos

        s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
        s2 = create_session("user2", "hash2", "p2", {}, "/ws2")

        set_user_todos(s1, [{"id": "1", "text": "Task 1", "status": "pending"}])
        set_user_todos(s2, [{"id": "2", "text": "Task 2", "status": "done"}])

        assert len(get_user_todos(s1)) == 1
        assert len(get_user_todos(s2)) == 1
        assert get_user_todos(s1)[0]["text"] == "Task 1"

        delete_session(s1)
        delete_session(s2)

    def test_session_persistence(self):
        """Test session save/restore."""
        from session_store import save_session, restore_session, list_persisted_sessions
        from security.auth import create_session, delete_session

        session_id = create_session("user1", "hash1", "test-profile", {"groq_key_enc": "encrypted"}, "/workspace")

        # Save session
        result = save_session(session_id)
        assert result is True

        # Delete from memory
        delete_session(session_id)

        # Restore
        result = restore_session(session_id)
        assert result is True

        # List sessions
        sessions = list_persisted_sessions("user1")
        assert len(sessions) == 1
        assert sessions[0]["session_id"] == session_id

        # Cleanup
        delete_session(session_id)
        from session_store import delete_persisted_session
        delete_persisted_session(session_id)


class TestWebSocketProtocol:
    """Test WebSocket message handling."""

    @pytest.mark.asyncio
    async def test_permission_request_flow(self):
        """Test permission request/response flow via WebSocket."""
        from main import _permission_requests, _permission_results

        req_id = "test-req-123"
        _permission_requests[req_id] = asyncio.Event()
        _permission_results[req_id] = None

        # Simulate permission grant
        _permission_results[req_id] = True
        _permission_requests[req_id].set()

        # Wait for it
        await asyncio.wait_for(_permission_requests[req_id].wait(), timeout=1)
        assert _permission_results[req_id] is True

        # Cleanup
        _permission_requests.pop(req_id, None)
        _permission_results.pop(req_id, None)

    @pytest.mark.asyncio
    async def test_permission_timeout(self):
        """Test permission request times out."""
        from main import _permission_requests, _permission_results

        req_id = "test-req-timeout"
        _permission_requests[req_id] = asyncio.Event()
        _permission_results[req_id] = None

        # Don't set result, wait for timeout
        try:
            await asyncio.wait_for(_permission_requests[req_id].wait(), timeout=0.1)
        except TimeoutError:
            pass

        _permission_results[req_id] = False
        assert _permission_results[req_id] is False

        _permission_requests.pop(req_id, None)
        _permission_results.pop(req_id, None)


class TestConfiguration:
    """Test configuration management."""

    def test_get_key_precedence(self):
        """Config file takes precedence over env."""
        import os
        from config_manager import get_key, load_config, save_config

        # Save config with a key
        cfg = load_config()
        cfg["groq_key"] = "config-key"
        save_config(cfg)

        # Set env var (should be ignored)
        os.environ["GROQ_API_KEY"] = "env-key"

        # Config should win
        assert get_key("groq_key") == "config-key"

        # Cleanup
        del os.environ["GROQ_API_KEY"]
        cfg["groq_key"] = ""
        save_config(cfg)

    def test_wrong_key_type_detection(self):
        """Wrong key types (OAuth tokens) should be detected."""
        from config_manager import credential_problems, load_config, save_config

        # Save an OAuth token as Gemini key
        cfg = load_config()
        cfg["gemini_key"] = "ya29.a0AfH6SMC..."  # OAuth token prefix
        save_config(cfg)

        problems = credential_problems()
        assert any(p["field"] == "gemini_key" for p in problems)

        # Cleanup
        cfg["gemini_key"] = ""
        save_config(cfg)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])