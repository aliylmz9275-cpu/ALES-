"""
tests/test_bash_env_leak.py — P0-2: bash tool must not leak server secrets.

The bash tool runs subprocesses that inherit the full parent environment
(API keys, JWT_SECRET, DATABASE_URL, ALES_ACCESS_KEY, ...). Child processes
must receive an allow-listed env (PATH, HOME, LANG, TERM) only, so secrets
are never printed to stdout/stderr or reachable via /proc/<pid>/environ.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(__file__))


class TestBashEnvLeak:
    """Verify bash does not leak secrets into child processes."""

    @pytest.fixture(autouse=True)
    def inject_secrets(self, monkeypatch):
        """Plant fake secrets in os.environ before each test."""
        monkeypatch.setenv("ALES_TEST_API_KEY", "sk-test-1234567890abcdef")
        monkeypatch.setenv("ALES_TEST_JWT_SECRET", "super-secret-jwt-key")
        monkeypatch.setenv("ALES_TEST_DATABASE_URL", "postgres://user:pass@db:5432/db")
        monkeypatch.setenv("ALES_TEST_ACCESS_KEY", "access-key-secret-value")

    def _run(self, command, session_id=None):
        from tool_router import bash
        return bash(command, session_id=session_id)

    def test_env_command_redacts_secrets(self):
        """`env` output must not contain planted secret values."""
        result = self._run("env")
        for secret in [
            "sk-test-1234567890abcdef",
            "super-secret-jwt-key",
            "postgres://user:pass@db:5432/db",
            "access-key-secret-value",
        ]:
            assert secret not in result, f"secret leaked via env: {secret}"

    def test_python_env_access_redacted(self):
        """python3 -c reading os.environ must not see planted secrets."""
        result = self._run(
            "python3 -c \"import os; print(os.environ.get('ALES_TEST_API_KEY',''))\""
        )
        stdout = result.split("[STDOUT]\n", 1)[-1] if "[STDOUT]\n" in result else result
        assert "sk-test-1234567890abcdef" not in stdout

    def test_proc_self_environ_blocked(self):
        """cat /proc/self/environ is denied by the dangerous-pattern list."""
        result = self._run("cat /proc/self/environ")
        assert "denied" in result.lower() or "Access denied" in result

    def test_bash_disabled_in_cloud_mode(self, monkeypatch):
        """bash must be disabled in cloud mode so server secrets cannot leak."""
        monkeypatch.setenv("ALES_CLOUD_MODE", "1")
        result = self._run("echo hello")
        assert "denied" in result.lower() or "disabled" in result.lower()

    def test_bash_cannot_read_server_environ_in_cloud_mode(self, monkeypatch):
        """With a secret in the environment and cloud mode on, bash cannot leak
        it — not even via /proc/<pid>/environ — because bash is disabled."""
        monkeypatch.setenv("ALES_CLOUD_MODE", "1")
        monkeypatch.setenv("ALES_SERVER_SECRET_TOKEN", "sk-server-secret-12345")
        result = self._run("cat /proc/self/environ")
        assert "sk-server-secret-12345" not in result
        assert "denied" in result.lower() or "disabled" in result.lower()
