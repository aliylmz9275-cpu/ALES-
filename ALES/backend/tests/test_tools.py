"""
Tests for tool router - workspace confinement, injection prevention, session isolation.
"""
import pytest
import os
import tempfile
from pathlib import Path


class TestFileTools:
    """Test file operation tools with workspace confinement."""

    @pytest.fixture(autouse=True)
    def setup_workspace(self):
        """Create temporary workspace for each test."""
        with tempfile.TemporaryDirectory() as tmpdir:
            self.workspace = Path(tmpdir)

            # Create test session with this workspace
            from security.auth import create_session, delete_session
            self.session_id = create_session("test_user", "hash", "Test", {}, str(self.workspace))

            yield

            delete_session(self.session_id)

    def test_read_file_within_workspace(self):
        """Reading file within workspace should work."""
        from tool_router import read_file
        from security.auth import get_user_cwd, _active_sessions

        # Debug
        print(f"DEBUG: session_id = {self.session_id}")
        print(f"DEBUG: active sessions = {list(_active_sessions.keys())}")
        print(f"DEBUG: workspace = {self.workspace}")
        cwd = get_user_cwd(self.session_id)
        print(f"DEBUG: CWD = {cwd}")

        # Create test file
        test_file = self.workspace / "test.txt"
        test_file.write_text("Hello World")

        result = read_file("test.txt", session_id=self.session_id)
        print(f"DEBUG: result = {result}")
        assert "Hello World" in result

    def test_read_file_outside_workspace_blocked(self):
        """Reading file outside workspace should be blocked."""
        from tool_router import read_file

        # Create file outside workspace
        outside_file = self.workspace.parent / "outside.txt"
        outside_file.write_text("Secret")

        result = read_file("../outside.txt", session_id=self.session_id)
        assert "Access denied" in result or "ERROR" in result

    def test_write_file_within_workspace(self):
        """Writing file within workspace should work."""
        from tool_router import write_file, read_file

        result = write_file("new_file.txt", "New content", session_id=self.session_id)
        assert "OK" in result or "Yazildi" in result

        # Verify content
        result = read_file("new_file.txt", session_id=self.session_id)
        assert "New content" in result

    def test_write_file_outside_workspace_blocked(self):
        """Writing file outside workspace should be blocked."""
        from tool_router import write_file

        result = write_file("../outside.txt", "Hack attempt", session_id=self.session_id)
        assert "Access denied" in result or "ERROR" in result

    def test_edit_file_within_workspace(self):
        """Editing file within workspace should work."""
        from tool_router import write_file, edit_file, read_file

        # Create file
        write_file("edit_test.txt", "old content", session_id=self.session_id)

        # Edit
        result = edit_file("edit_test.txt", "old content", "new content", session_id=self.session_id)
        assert "OK" in result or "Başarıyla" in result

        # Verify
        result = read_file("edit_test.txt", session_id=self.session_id)
        assert "new content" in result

    def test_edit_file_exact_once_requirement(self):
        """edit_file should require exact single match."""
        from tool_router import write_file, edit_file

        # Create file with duplicate content
        write_file("dup.txt", "foo\nfoo\nfoo", session_id=self.session_id)

        # Should fail - multiple matches
        result = edit_file("dup.txt", "foo", "bar", session_id=self.session_id)
        assert "ERROR" in result or "EXACTLY ONCE" in result or "appears" in result

    def test_edit_file_not_found(self):
        """edit_file should fail if old_string not found."""
        from tool_router import write_file, edit_file

        write_file("notfound.txt", "original", session_id=self.session_id)

        result = edit_file("notfound.txt", "nonexistent", "new", session_id=self.session_id)
        assert "ERROR" in result or "not found" in result.lower() or "bulunamadı" in result.lower()


class TestSearchTools:
    """Test grep_search and glob_search."""

    @pytest.fixture(autouse=True)
    def setup_workspace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.workspace = Path(tmpdir)

            from security.auth import create_session, delete_session
            self.session_id = create_session("test_user", "hash", "Test", {}, str(self.workspace))

            # Create test files
            (self.workspace / "main.py").write_text("def hello():\n    print('hello')\n")
            (self.workspace / "utils.py").write_text("def helper():\n    return 42\n")
            (self.workspace / "README.md").write_text("# Project\n\nDescription here.\n")
            (self.workspace / "config.json").write_text('{"key": "value"}\n')

            yield

            delete_session(self.session_id)

    def test_grep_search_finds_matches(self):
        from tool_router import grep_search

        result = grep_search("def ", session_id=self.session_id)
        assert "hello" in result or "helper" in result
        assert "main.py" in result or "utils.py" in result

    def test_grep_search_case_insensitive(self):
        from tool_router import grep_search

        result = grep_search("HELLO", session_id=self.session_id)
        assert "hello" in result.lower()

    def test_grep_search_no_matches(self):
        from tool_router import grep_search

        result = grep_search("nonexistentpattern123", session_id=self.session_id)
        assert "No matches" in result or "sonuc bulunamadi" in result.lower()

    def test_grep_search_include_pattern(self):
        from tool_router import grep_search

        result = grep_search("print", include_pattern="*.py", session_id=self.session_id)
        assert "main.py" in result

    def test_glob_search_finds_files(self):
        from tool_router import glob_search

        result = glob_search("*.py", session_id=self.session_id)
        assert "main.py" in result
        assert "utils.py" in result

    def test_glob_search_recursive(self):
        from tool_router import glob_search

        # Create subdirectory
        subdir = self.workspace / "subdir"
        subdir.mkdir()
        (subdir / "nested.py").write_text("# nested\n")

        result = glob_search("**/*.py", session_id=self.session_id)
        assert "nested.py" in result


class TestBashTool:
    """Test bash tool security."""

    @pytest.fixture(autouse=True)
    def setup_session(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.workspace = Path(tmpdir)

            from security.auth import create_session, delete_session
            self.session_id = create_session("test_user", "hash", "Test", {}, str(self.workspace))

            yield

            delete_session(self.session_id)

    def test_bash_simple_command(self):
        from tool_router import bash

        result = bash("echo hello", session_id=self.session_id)
        assert "hello" in result
        assert "EXIT CODE: 0" in result

    def test_bash_command_failure(self):
        from tool_router import bash

        result = bash("nonexistentcommand123", session_id=self.session_id)
        assert "EXIT CODE: 127" in result or "not found" in result.lower()

    def test_bash_persists_cwd(self):
        from tool_router import bash, get_cwd

        # Create subdirectory
        subdir = self.workspace / "subdir"
        subdir.mkdir()

        # Change directory
        result = bash(f"cd {subdir}", session_id=self.session_id)
        assert "Changed directory" in result

        # Verify CWD changed
        assert get_cwd(self.session_id) == str(subdir)

        # Run command in new CWD
        result = bash("pwd", session_id=self.session_id)
        assert str(subdir) in result

    def test_bash_denied_dangerous(self):
        from tool_router import bash

        dangerous = [
            "rm -rf /",
            "rm -rf /*",
            ":(){ :|:& };:",
            "mkfs.ext4 /dev/sda",
        ]

        for cmd in dangerous:
            result = bash(cmd, session_id=self.session_id)
            assert "denied" in result.lower() or "dangerous" in result.lower(), f"Failed to block: {cmd}"

    def test_bash_cd_outside_workspace_blocked(self):
        from tool_router import bash

        # Try to cd outside workspace
        result = bash("cd /", session_id=self.session_id)
        assert "Access denied" in result or "ERROR" in result or "outside" in result.lower()


class TestTodoTool:
    """Test todo_write tool."""

    @pytest.fixture(autouse=True)
    def setup_session(self):
        from security.auth import create_session, delete_session, get_user_todos, set_user_todos

        self.session_id = create_session("test_user", "hash", "Test", {}, "/tmp")
        yield
        delete_session(self.session_id)

    def test_todo_write_updates_session(self):
        from tool_router import todo_write, get_todos

        items = [
            {"id": "1", "text": "Task 1", "status": "pending"},
            {"id": "2", "text": "Task 2", "status": "in_progress"},
        ]

        result = todo_write(items, session_id=self.session_id)
        assert "OK" in result

        todos = get_todos(self.session_id)
        assert len(todos) == 2
        assert todos[0]["text"] == "Task 1"

    def test_todo_write_invalid_input(self):
        from tool_router import todo_write

        result = todo_write("not a list", session_id=self.session_id)
        assert "ERROR" in result

    def test_todo_isolation(self):
        from tool_router import todo_write
        from security.auth import create_session, get_user_todos, delete_session

        s2 = create_session("user2", "hash2", "Test2", {}, "/tmp")

        todo_write([{"id": "1", "text": "User1 Task", "status": "pending"}], session_id=self.session_id)
        todo_write([{"id": "2", "text": "User2 Task", "status": "done"}], session_id=s2)

        todos1 = get_user_todos(self.session_id)
        todos2 = get_user_todos(s2)

        assert len(todos1) == 1
        assert len(todos2) == 1
        assert todos1[0]["text"] == "User1 Task"
        assert todos2[0]["text"] == "User2 Task"

        delete_session(s2)


class TestTaskTool:
    """Test task (sub-agent) tool."""

    @pytest.fixture(autouse=True)
    def setup_session(self):
        from security.auth import create_session, delete_session

        self.session_id = create_session("test_user", "hash", "Test", {}, "/tmp")
        yield
        delete_session(self.session_id)

    def test_task_requires_api_key(self):
        from tool_router import task

        # Without API keys, should return error
        result = task("test task", "do something", session_id=self.session_id)
        assert "ERROR" in result or "API key" in result or "available" in result.lower()


class TestWorkspaceConfinement:
    """Test workspace confinement across all tools."""

    @pytest.fixture(autouse=True)
    def setup_workspaces(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)
            self.ws1 = tmpdir / "workspace1"
            self.ws2 = tmpdir / "workspace2"
            self.ws1.mkdir()
            self.ws2.mkdir()

            from security.auth import create_session, delete_session
            self.s1 = create_session("user1", "hash1", "WS1", {}, str(self.ws1))
            self.s2 = create_session("user2", "hash2", "WS2", {}, str(self.ws2))

            # Create files in each workspace
            (self.ws1 / "file1.txt").write_text("workspace1 secret")
            (self.ws2 / "file2.txt").write_text("workspace2 secret")

            yield

            delete_session(self.s1)
            delete_session(self.s2)

    def test_cross_workspace_read_blocked(self):
        from tool_router import read_file

        # User1 tries to read user2's file
        result = read_file(str(self.ws2 / "file2.txt"), session_id=self.s1)
        assert "Access denied" in result or "ERROR" in result

        # User1 reads own file - should work
        result = read_file("file1.txt", session_id=self.s1)
        assert "workspace1 secret" in result

    def test_cross_workspace_write_blocked(self):
        from tool_router import write_file

        # User1 tries to write to user2's workspace
        result = write_file(str(self.ws2 / "hack.txt"), "hacked", session_id=self.s1)
        assert "Access denied" in result or "ERROR" in result

    def test_cross_workspace_glob_blocked(self):
        from tool_router import glob_search

        # User1 searches in user2's workspace
        result = glob_search(str(self.ws2 / "*.txt"), session_id=self.s1)
        assert "Access denied" in result or "ERROR" in result or "0 file" in result


if __name__ == "__main__":
    pytest.main([__file__, "-v"])