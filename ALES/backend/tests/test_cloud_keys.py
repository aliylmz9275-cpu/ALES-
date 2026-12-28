"""
Cloud mode: provider keys are set as Render environment variables, never
written to config.json. When a session has no saved keys, the router must
still be built from env keys so chat works. Key values are never logged.
"""
import asyncio
import types

import pytest


def test_get_effective_keys_falls_back_to_env(monkeypatch):
    """Session with no keys still gets providers from env vars (cloud mode)."""
    from security.auth import create_session, delete_session, get_effective_keys

    monkeypatch.setenv("GROQ_API_KEY", "sk-cloud-test-groq-0000000000")
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    session_id = create_session(
        user_id="test_user_cloud",
        access_code_hash="$argon2id$v=19$m=65536,t=3,p=4$salt$hash",
        profile_name="Cloud Profile",
        encrypted_keys={},
        cwd="/tmp/cloud_test",
    )
    try:
        keys = get_effective_keys(session_id)
        assert keys.get("groq_key") == "sk-cloud-test-groq-0000000000"
        # Missing keys are simply absent from the dict
        assert "cerebras_key" not in keys
        assert "gemini_key" not in keys
    finally:
        delete_session(session_id)


def test_create_session_router_uses_env_keys(monkeypatch):
    """Router is built from env keys, not the empty global fallback (cloud mode)."""
    from security.auth import create_session, delete_session
    from main import _create_session_router
    from providers.router import LLMRouter, ProviderName

    monkeypatch.setenv("GROQ_API_KEY", "sk-cloud-test-groq-0000000000")
    monkeypatch.setenv("CEREBRAS_API_KEY", "sk-cloud-test-cerebras-0000000000")

    # Avoid AsyncOpenAI (openai/httpx version mismatch in this env) — stand in
    # for real provider clients so we can assert which keys reach the router.
    captured = {}

    async def fake_create_clients_for_keys(self, keys):
        captured["keys"] = dict(keys)
        return [
            types.SimpleNamespace(provider=ProviderName.GROQ),
            types.SimpleNamespace(provider=ProviderName.CEREBRAS),
        ]

    monkeypatch.setattr(LLMRouter, "_create_clients_for_keys", fake_create_clients_for_keys)

    session_id = create_session(
        user_id="test_user_cloud_2",
        access_code_hash="$argon2id$v=19$m=65536,t=3,p=4$salt$hash",
        profile_name="Cloud Profile 2",
        encrypted_keys={},
        cwd="/tmp/cloud_test",
    )
    try:
        router = asyncio.run(_create_session_router(session_id))
        # Env keys reached the router builder (not empty -> not global fallback)
        assert captured["keys"].get("groq_key") == "sk-cloud-test-groq-0000000000"
        assert captured["keys"].get("cerebras_key") == "sk-cloud-test-cerebras-0000000000"
        assert "groq" in router.providers
        assert "cerebras" in router.providers
    finally:
        delete_session(session_id)


def test_get_effective_keys_dead_session_falls_back_to_env(monkeypatch):
    """Dead/unknown session (no context after redeploy) still gets env keys."""
    from security.auth import get_effective_keys

    monkeypatch.setenv("GROQ_API_KEY", "sk-cloud-test-groq-dead-0000000000")
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)

    keys = get_effective_keys("definitely-dead-session-id")
    assert keys.get("groq_key") == "sk-cloud-test-groq-dead-0000000000"
    assert "cerebras_key" not in keys


def test_get_provider_keys_only_returns_usable(monkeypatch):
    """config_manager.get_provider_keys skips empty/wrong-typed keys."""
    import config_manager

    monkeypatch.setenv("GROQ_API_KEY", "sk-cloud-test-groq-0000000000")
    monkeypatch.delenv("CEREBRAS_API_KEY", raising=False)

    keys = config_manager.get_provider_keys()
    assert "groq_key" in keys
    assert "cerebras_key" not in keys
    assert keys["groq_key"] == "sk-cloud-test-groq-0000000000"
