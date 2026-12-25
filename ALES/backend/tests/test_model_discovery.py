"""
tests/test_model_discovery.py — Automatic model discovery tests

Uses httpx.MockTransport to fake each provider's /models response.
Covers: discovery/parsing, chat-model filtering, free detection,
best-model selection, mark_broken/is_broken, and fallback behaviour.
"""

import asyncio
import json
import pytest
import httpx

from providers.model_discovery import (
    ModelDiscovery,
    DiscoveredModel,
    _is_chat_model,
    _is_free,
    _context_window,
    get_model_discovery,
)
from providers.registry import ProviderName, ProviderConfig
from config_manager import DEFAULT_FALLBACK_MODELS, get_appdata_dir


# ─── FAKE /MODELS PAYLOADS ────────────────────────────────────────────

OPENAI_COMPAT_MODELS = {
    "object": "list",
    "data": [
        {"id": "llama-3.1-8b-instant", "context_length": 131072},
        {"id": "llama-3.1-70b-versatile", "context_length": 131072},
        {"id": "text-embedding-3-small", "context_length": 8192},   # excluded
        {"id": "whisper-1", "context_length": 4096},                # excluded
        {"id": "dall-e-3", "context_length": 4096},                 # excluded
    ],
}

OPENROUTER_MODELS = {
    "data": [
        {
            "id": "meta-llama/llama-3.1-70b-instruct:free",
            "context_length": 131072,
            "pricing": {"prompt": "0", "completion": "0"},
        },
        {
            "id": "anthropic/claude-3.5-sonnet",
            "context_length": 200000,
            "pricing": {"prompt": "0.000003", "completion": "0.000015"},
        },
        {
            "id": "openai/gpt-4o-mini",
            "context_length": 131072,
            "pricing": {"prompt": "0.00000015", "completion": "0.0000006"},
        },
        {"id": "text-embedding-ada-002", "context_length": 8192},  # excluded
    ],
}

GEMINI_MODELS = {
    "models": [
        {"name": "models/gemini-1.5-flash", "inputTokenLimit": 1048576},
        {"name": "models/gemini-1.5-pro", "inputTokenLimit": 2097152},
        {"name": "models/embedding-001", "inputTokenLimit": 2048},  # excluded
    ],
}


def _make_client(payload: dict, status: int = 200) -> httpx.AsyncClient:
    """Create an httpx AsyncClient that returns a fake /models payload."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json=payload)

    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport)


# ─── PURE FUNCTION TESTS ──────────────────────────────────────────────

@pytest.mark.parametrize(
    "name,expected",
    [
        ("llama-3.1-8b-instant", True),
        ("gemini-1.5-flash", True),
        ("text-embedding-3-small", False),
        ("whisper-1", False),
        ("dall-e-3", False),
        ("text-embedding-ada-002", False),
        ("moderation-model", False),
        ("claude-3-5-sonnet", True),
    ],
)
def test_is_chat_model(name, expected):
    assert _is_chat_model(name) is expected


def test_is_free_openrouter():
    item = {"id": "meta-llama/llama-3.1-70b-instruct:free", "pricing": {"prompt": "0", "completion": "0"}}
    assert _is_free(ProviderName.OPENROUTER, item) is True

    item = {"id": "anthropic/claude-3.5-sonnet", "pricing": {"prompt": "0.003", "completion": "0.015"}}
    assert _is_free(ProviderName.OPENROUTER, item) is False


def test_is_free_other_providers():
    # Groq/Cerebras/etc are free-tier providers
    assert _is_free(ProviderName.GROQ, {"id": "llama-3.1-8b"}) is True
    assert _is_free(ProviderName.CEREBRAS, {"id": "llama3.1-8b"}) is True
    assert _is_free(ProviderName.GEMINI, {"id": "gemini-1.5-flash"}) is True
    # OpenAI is paid unless pricing says zero
    assert _is_free(ProviderName.OPENAI, {"id": "gpt-4o-mini", "pricing": {"prompt": "0.00015", "completion": "0.0006"}}) is False


def test_context_window():
    assert _context_window({"context_length": 131072}, ProviderName.GROQ) == 131072
    assert _context_window({"inputTokenLimit": 1048576}, ProviderName.GEMINI) == 1048576
    assert _context_window({}, ProviderName.OPENAI) == 4096


# ─── DISCOVERY TESTS ─────────────────────────────────────────────────

def _run(coro):
    """Run an async test body without pytest-asyncio (not installed here)."""
    return asyncio.run(coro)


def test_fetch_openai_compatible_models():
    """Groq/Cerebras/NVIDIA/SambaNova use OpenAI-compatible /models."""
    async def run():
        client = _make_client(OPENAI_COMPAT_MODELS)
        discovery = ModelDiscovery()
        discovery._http_client = client

        models = await discovery._fetch_provider_models(
            ProviderName.GROQ,
            ProviderConfig(
                name=ProviderName.GROQ,
                base_url="https://api.groq.com/openai/v1",
                api_key_env="GROQ_API_KEY",
                models={},
            ),
        )
        await client.aclose()

        names = [m.name for m in models]
        assert "llama-3.1-8b-instant" in names
        assert "llama-3.1-70b-versatile" in names
        # Non-chat models excluded
        assert "text-embedding-3-small" not in names
        assert "whisper-1" not in names
        assert "dall-e-3" not in names
        # All are free-tier providers
        for m in models:
            assert m.is_free is True
    _run(run())


def test_fetch_openrouter_models():
    async def run():
        client = _make_client(OPENROUTER_MODELS)
        discovery = ModelDiscovery()
        discovery._http_client = client

        models = await discovery._fetch_provider_models(
            ProviderName.OPENROUTER,
            ProviderConfig(
                name=ProviderName.OPENROUTER,
                base_url="https://openrouter.ai/api/v1",
                api_key_env="OPENROUTER_API_KEY",
                models={},
            ),
        )
        await client.aclose()

        names = [m.name for m in models]
        assert "meta-llama/llama-3.1-70b-instruct:free" in names
        assert "anthropic/claude-3.5-sonnet" in names
        assert "text-embedding-ada-002" not in names
        # Free ones sorted first
        assert models[0].is_free is True
    _run(run())


def test_fetch_gemini_models():
    async def run():
        client = _make_client(GEMINI_MODELS)
        discovery = ModelDiscovery()
        discovery._http_client = client

        models = await discovery._fetch_provider_models(
            ProviderName.GEMINI,
            ProviderConfig(
                name=ProviderName.GEMINI,
                base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
                api_key_env="GEMINI_API_KEY",
                models={},
            ),
        )
        await client.aclose()

        names = [m.name for m in models]
        assert "gemini-1.5-flash" in names
        assert "gemini-1.5-pro" in names
        assert "embedding-001" not in names
    _run(run())


def test_unreachable_uses_fallback():
    """When /models returns non-200, fallback models are used."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "down"})

    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)

    async def run():
        discovery = ModelDiscovery()
        discovery._http_client = client

        results = await discovery.refresh_all()
        await client.aclose()

        # Every provider should have at least its fallback model
        for provider in discovery.registry.list_providers():
            models = results.get(provider, [])
            assert len(models) > 0, f"no models for {provider}"
            expected = DEFAULT_FALLBACK_MODELS.get(provider.value, [])
            if expected:
                names = [m["name"] for m in models]
                assert expected[0] in names, f"{provider.value} missing fallback {expected[0]}"
                for m in models:
                    assert m["source"] == "fallback"
    _run(run())


# ─── BEST MODEL SELECTION ─────────────────────────────────────────────

def test_get_best_model_picks_free_first():
    async def run():
        client = _make_client(OPENAI_COMPAT_MODELS)
        discovery = ModelDiscovery()
        discovery._http_client = client

        # Manually populate cache
        models = await discovery._fetch_provider_models(
            ProviderName.GROQ,
            ProviderConfig(
                name=ProviderName.GROQ,
                base_url="https://api.groq.com/openai/v1",
                api_key_env="GROQ_API_KEY",
                models={},
            ),
        )
        discovery._models[ProviderName.GROQ] = models
        await client.aclose()

        best = await discovery.get_best_model(ProviderName.GROQ, api_key="sk-test")
        assert best is not None
        assert best.is_free is True
        assert best.name in [m.name for m in models]
    _run(run())


def test_mark_broken_and_is_broken():
    discovery = ModelDiscovery()
    discovery.mark_broken(ProviderName.GROQ, "llama-3.1-8b-instant")
    assert discovery.is_broken(ProviderName.GROQ, "llama-3.1-8b-instant") is True
    assert discovery.is_broken(ProviderName.GROQ, "other-model") is False
    assert discovery.is_broken(ProviderName.GEMINI, "llama-3.1-8b-instant") is False


def test_get_best_model_skips_broken():
    async def run():
        client = _make_client(OPENAI_COMPAT_MODELS)
        discovery = ModelDiscovery()
        discovery._http_client = client

        models = await discovery._fetch_provider_models(
            ProviderName.GROQ,
            ProviderConfig(
                name=ProviderName.GROQ,
                base_url="https://api.groq.com/openai/v1",
                api_key_env="GROQ_API_KEY",
                models={},
            ),
        )
        discovery._models[ProviderName.GROQ] = models
        await client.aclose()

        # Break both models
        for m in models:
            discovery.mark_broken(ProviderName.GROQ, m.name)

        best = await discovery.get_best_model(ProviderName.GROQ, api_key="sk-test")
        assert best is None
    _run(run())


# ─── SINGLETON ────────────────────────────────────────────────────────

def test_get_model_discovery_singleton():
    d1 = get_model_discovery()
    d2 = get_model_discovery()
    assert d1 is d2


# ─── CACHED MODEL SELECTION ────────────────────────────────────────────

def test_get_cached_model_returns_tested_model():
    """get_cached_model returns a previously tested model — no network."""
    discovery = ModelDiscovery()
    discovery._models[ProviderName.GROQ] = [
        DiscoveredModel(
            name="llama-3.1-8b-instant",
            provider=ProviderName.GROQ,
            context_window=4096,
            is_free=True,
        )
    ]
    discovery._tested.add(("groq", "llama-3.1-8b-instant"))
    assert discovery.get_cached_model(ProviderName.GROQ) == "llama-3.1-8b-instant"


def test_get_cached_model_returns_none_when_untested():
    discovery = ModelDiscovery()
    discovery._models[ProviderName.GROQ] = [
        DiscoveredModel(
            name="llama-3.1-8b-instant",
            provider=ProviderName.GROQ,
            context_window=4096,
            is_free=True,
        )
    ]
    # Not in _tested -> no cache hit
    assert discovery.get_cached_model(ProviderName.GROQ) is None


def test_get_cached_model_returns_none_when_broken():
    discovery = ModelDiscovery()
    discovery._models[ProviderName.GROQ] = [
        DiscoveredModel(
            name="llama-3.1-8b-instant",
            provider=ProviderName.GROQ,
            context_window=4096,
            is_free=True,
        )
    ]
    discovery._tested.add(("groq", "llama-3.1-8b-instant"))
    discovery._broken.add(("groq", "llama-3.1-8b-instant"))
    assert discovery.get_cached_model(ProviderName.GROQ) is None


def test_cache_persists_across_instances(tmp_path):
    """Tested/broken models survive re-initialisation (disk cache)."""
    import json

    cache_file = get_appdata_dir() / 'tested_models.json'
    cache_file.write_text(json.dumps({
        "tested": [["groq", "llama-3.1-8b-instant"]],
        "broken": [["groq", "bad-model"]],
    }))
    try:
        discovery = ModelDiscovery()
        assert discovery.get_cached_model(ProviderName.GROQ) == "llama-3.1-8b-instant"
        assert discovery.is_broken(ProviderName.GROQ, "bad-model") is True
    finally:
        cache_file.unlink(missing_ok=True)

