"""
providers/router.py — LLM Router with Rate Limiting, Circuit Breaker & Failover

Phase 2: Free-provider engine core
- Circuit breaker pattern for provider health
- Token bucket rate limiting per provider
- Automatic failover with exponential backoff
- Request/response logging for debugging
"""

import asyncio
import time
import logging
from dataclasses import dataclass, field
from typing import Any
from collections import deque
from enum import Enum

import httpx
from openai import AsyncOpenAI


def _make_http_client(timeout: float) -> httpx.AsyncClient:
    """Build an httpx client that openai accepts.

    openai 1.39.0 forwards ``proxies`` to httpx.AsyncClient, but httpx 0.29.0
    only accepts ``proxy`` (singular), so letting openai create its own client
    raises TypeError. Passing a pre-built client bypasses that code path.
    """
    return httpx.AsyncClient(timeout=httpx.Timeout(timeout), follow_redirects=True)

from .registry import (
    ProviderRegistry,
    ProviderConfig,
    ProviderName,
    ModelCapability,
    get_registry,
    DEFAULT_MODELS,
)
from .model_discovery import ModelDiscovery, DiscoveredModel

logger = logging.getLogger(__name__)


class CircuitState(Enum):
    CLOSED = "closed"      # Normal operation
    OPEN = "open"          # Failing, reject requests
    HALF_OPEN = "half_open"  # Testing recovery


@dataclass
class CircuitBreaker:
    """Circuit breaker for provider health monitoring."""
    failure_threshold: int = 5
    success_threshold: int = 2
    timeout_seconds: float = 30.0

    _state: CircuitState = field(default=CircuitState.CLOSED, init=False)
    _failure_count: int = field(default=0, init=False)
    _success_count: int = field(default=0, init=False)
    _last_failure_time: float = field(default=0, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    @property
    def state(self) -> CircuitState:
        return self._state

    def record_success(self) -> None:
        if self._state == CircuitState.HALF_OPEN:
            self._success_count += 1
            if self._success_count >= self.success_threshold:
                self._state = CircuitState.CLOSED
                self._failure_count = 0
                self._success_count = 0
                logger.info("Circuit breaker CLOSED (recovered)")
        elif self._state == CircuitState.CLOSED:
            self._failure_count = max(0, self._failure_count - 1)

    def record_failure(self) -> None:
        self._failure_count += 1
        self._last_failure_time = time.time()
        if self._state == CircuitState.HALF_OPEN:
            self._state = CircuitState.OPEN
            self._success_count = 0
            logger.warning("Circuit breaker OPEN (half-open test failed)")
        elif self._state == CircuitState.CLOSED and self._failure_count >= self.failure_threshold:
            self._state = CircuitState.OPEN
            logger.warning(f"Circuit breaker OPEN (threshold reached: {self._failure_count})")

    async def can_execute(self) -> bool:
        async with self._lock:
            if self._state == CircuitState.CLOSED:
                return True
            if self._state == CircuitState.OPEN:
                # Check if timeout has passed to transition to half-open
                if time.time() - self._last_failure_time >= self.timeout_seconds:
                    self._state = CircuitState.HALF_OPEN
                    self._success_count = 0
                    logger.info("Circuit breaker HALF_OPEN (testing recovery)")
                    return True
                return False
            # HALF_OPEN - allow one request through
            return True


@dataclass
class RateLimiter:
    """Token bucket rate limiter per provider."""
    rpm_limit: int
    tpm_limit: int

    _request_tokens: float = field(default=0, init=False)
    _token_tokens: float = field(default=0, init=False)
    _last_refill: float = field(default_factory=time.time, init=False)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    def __post_init__(self):
        self._request_tokens = float(self.rpm_limit)
        self._token_tokens = float(self.tpm_limit)

    async def acquire(self, estimated_tokens: int = 1000) -> None:
        """Acquire permission to make a request."""
        async with self._lock:
            while True:
                now = time.time()
                elapsed = now - self._last_refill

                # Refill tokens based on time elapsed
                request_refill = elapsed * (self.rpm_limit / 60.0)
                token_refill = elapsed * (self.tpm_limit / 60.0)

                self._request_tokens = min(self.rpm_limit, self._request_tokens + request_refill)
                self._token_tokens = min(self.tpm_limit, self._token_tokens + token_refill)
                self._last_refill = now

                if self._request_tokens >= 1.0 and self._token_tokens >= estimated_tokens:
                    self._request_tokens -= 1.0
                    self._token_tokens -= estimated_tokens
                    return

                # Wait for next refill
                wait_time = min(
                    (1.0 - self._request_tokens) * (60.0 / self.rpm_limit) if self._request_tokens < 1.0 else 0,
                    (estimated_tokens - self._token_tokens) * (60.0 / self.tpm_limit) if self._token_tokens < estimated_tokens else 0,
                )
                wait_time = max(wait_time, 0.1)
                await asyncio.sleep(wait_time)


@dataclass
class RouterConfig:
    """Router configuration."""
    max_retries: int = 3
    base_delay: float = 1.0  # Base delay for exponential backoff
    max_delay: float = 30.0
    circuit_breaker_threshold: int = 5
    circuit_breaker_timeout: float = 30.0
    default_timeout: float = 60.0


class ProviderClient:
    """Wrapper around AsyncOpenAI client with monitoring."""

    def __init__(
        self,
        provider: ProviderName,
        config: ProviderConfig,
        model: str,
        api_key: str,
        rate_limiter: RateLimiter,
        circuit_breaker: CircuitBreaker,
        on_dead=None,
    ):
        self.provider = provider
        self.config = config
        self.model = model
        self.api_key = api_key
        self.rate_limiter = rate_limiter
        self.circuit_breaker = circuit_breaker
        self._on_dead = on_dead
        self._model_dead = False

        # Create AsyncOpenAI client (pass a pre-built httpx client because
        # openai 1.39.0 passes `proxies` to httpx 0.29.0 which only accepts
        # `proxy`; see _make_http_client).
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=config.base_url,
            default_headers=config.extra_headers,
            http_client=_make_http_client(config.timeout_seconds),
            max_retries=0,  # We handle retries ourselves
        )

        self._request_count = 0
        self._total_tokens = 0
        self._errors: deque = deque(maxlen=100)
        self._last_used = time.time()

    @property
    def is_healthy(self) -> bool:
        return (
            self.circuit_breaker.state != CircuitState.OPEN
            and not self._model_dead
        )

    async def chat_completions_create(self, **kwargs) -> Any:
        """Create chat completion with rate limiting and circuit breaker."""
        # Check circuit breaker
        if not await self.circuit_breaker.can_execute():
            raise CircuitOpenError(f"Circuit breaker OPEN for {self.provider.value}")

        # Estimate tokens for rate limiting
        messages = kwargs.get("messages", [])
        estimated_tokens = sum(len(str(m.get("content", ""))) for m in messages) // 3 + 1000

        # Acquire rate limit permission
        await self.rate_limiter.acquire(estimated_tokens)

        # Pop model once so retries keep the same model selection
        effective_model = kwargs.pop("model", self.model)

        # Execute request with retries
        last_error = None
        for attempt in range(self.config.max_retries):
            try:
                self._request_count += 1
                self._last_used = time.time()

                response = await self.client.chat.completions.create(
                    model=effective_model,
                    **kwargs,
                )

                # Track token usage
                if hasattr(response, "usage") and response.usage:
                    self._total_tokens += response.usage.total_tokens

                self.circuit_breaker.record_success()
                return response

            except Exception as e:
                last_error = e
                self.circuit_breaker.record_failure()
                self._errors.append({"time": time.time(), "error": str(e)})
                err_msg = str(e)
                # 401 Unauthorized means the API key is invalid — retrying won't help.
                # Mark the circuit OPEN immediately so the router skips this provider.
                if "401" in err_msg or "unauthorized" in err_msg.lower():
                    self.circuit_breaker._state = CircuitState.OPEN
                    self.circuit_breaker._last_failure_time = time.time()
                    break
                # 404 / decommissioned / not found: this model is gone. Drop it
                # without asking, open the circuit, and notify the router so it
                # can switch to the next model/provider.
                if ("404" in err_msg or "decommissioned" in err_msg.lower()
                        or "not found" in err_msg.lower()):
                    self._model_dead = True
                    self.circuit_breaker._state = CircuitState.OPEN
                    self.circuit_breaker._last_failure_time = time.time()
                    if self._on_dead:
                        self._on_dead(self.provider, self.model)
                    break
                # 422 content safety screening: provider rejects the input,
                # retrying won't help. Open the circuit so the router fails
                # over to the next provider instead of wasting retries.
                if "422" in err_msg and ("content safety" in err_msg.lower()
                        or "safety screening" in err_msg.lower()):
                    self.circuit_breaker._state = CircuitState.OPEN
                    self.circuit_breaker._last_failure_time = time.time()
                    if self._on_dead:
                        self._on_dead(self.provider, self.model)
                    break

                if attempt < self.config.max_retries - 1:
                    delay = min(
                        self.config.base_delay * (2 ** attempt),
                        self.config.max_delay,
                    )
                    await asyncio.sleep(delay)
                    logger.warning(f"Retry {attempt + 1}/{self.config.max_retries} for {self.provider.value}: {e}")

        raise ProviderError(f"All retries exhausted for {self.provider.value}: {last_error}")

    def get_stats(self) -> dict:
        return {
            "provider": self.provider.value,
            "model": self.model,
            "request_count": self._request_count,
            "total_tokens": self._total_tokens,
            "circuit_state": self.circuit_breaker.state.value,
            "recent_errors": len(self._errors),
            "last_used": self._last_used,
        }


class CircuitOpenError(Exception):
    pass


class ProviderError(Exception):
    pass


# ─── EFFORT / MODEL TIER KEYWORDS ────────────────────────────────────────
# Kullanicinin "Güç/Effort" secimi hangi model katamina yonlendirilir.
# Claude Code'nun max/xhigh/ultra/code mantigina gorunur:
#   dusuk/low   -> en hizli, kucuk model (8b, flash, lightning)
#   orta/med    -> dengeleyici model (kimi-k2, 70b)
#   yuksek/high -> kaliteli, buyuk model (120b, pro, ultra)
#   max/xhigh/ultra -> en iyi mevcut model (agir katmanin en buyuyu)
#   kod/code    -> kod odakli (agir katman proxy olarak)
_FAST_KEYWORDS = ("8b", "instant", "flash", "lightning", "nemotron-3.5-lightning")
_HEAVY_KEYWORDS = ("120b", "ultra", "pro", "nemotron-3-ultra", "gpt-oss", "claude")

_EFFORT_TIER = {
    "dusuk": "fast", "düşük": "fast", "low": "fast",
    "orta": "balanced", "medium": "balanced", "med": "balanced",
    "yuksek": "heavy", "yüksek": "heavy", "high": "heavy",
    "max": "heavy", "xhigh": "heavy", "ultra": "heavy",
    "kod": "heavy", "code": "heavy",
}


def _model_tier(model_name: str) -> str:
    lower = (model_name or "").lower()
    if any(k in lower for k in _HEAVY_KEYWORDS):
        return "heavy"
    if any(k in lower for k in _FAST_KEYWORDS):
        return "fast"
    return "balanced"


@dataclass
class LLMRouter:
    """Smart router for multiple LLM providers with failover."""

    config: RouterConfig
    registry: ProviderRegistry
    discovery: ModelDiscovery | None = None
    _clients: dict[ProviderName, list[ProviderClient]] = field(default_factory=dict, init=False)
    _session_clients: dict[str, list[ProviderClient]] = field(default_factory=dict, init=False)

    def __post_init__(self):
        self._lock = asyncio.Lock()

    def _capability_for(self, provider: ProviderName, model_name: str) -> ModelCapability | None:
        """Look up a model's capability, building a minimal one if unknown."""
        capability = self.registry.get_model(provider, model_name)
        if capability:
            return capability
        # Discovered model not in the static registry — use safe defaults
        return ModelCapability(
            name=model_name,
            context_window=4096,
            max_output_tokens=4096,
            supports_streaming=True,
            supports_tools=True,
            rpm_limit=60,
            tpm_limit=100000,
            description=f"Discovered model {model_name}",
        )

    async def _create_clients_for_keys(self, keys: dict[str, str]) -> list[ProviderClient]:
        """Create provider clients from API keys.

        Uses the model discovery cache to pick a verified-working model
        (tested with a tiny request before adoption) for each provider
        instead of the first untested discovered model, which may be a
        404/decommissioned model that can never answer. Falls back to the
        registry default when discovery has no usable data yet.
        """
        clients = []
        for key_name, api_key in keys.items():
            if not api_key:
                continue

            # Map legacy key name to provider
            provider_name = None
            provider_config = None
            for legacy_key, prov in get_registry()._configs.items():
                if legacy_key.value + "_key" == key_name:
                    provider_name = legacy_key
                    provider_config = prov
                    break

            if provider_name is None:
                # Try direct mapping
                for legacy_key, prov in __import__('providers.registry', fromlist=['LEGACY_KEY_MAP']).LEGACY_KEY_MAP.items():
                    if legacy_key == key_name:
                        provider_name = legacy_key
                        provider_config = prov
                        break

            if provider_name is None:
                continue

            config = self.registry.get_config(provider_name)
            if not config:
                continue

            # Pick a model that is verified to actually answer.
            model = config.default_model
            if self.discovery is not None:
                # Fast path: reuse a previously tested model (no network).
                discovered = self.discovery.get_cached_model(provider_name)
                if not discovered:
                    # Slow path: test once in background at startup, cache it.
                    discovered_obj = await self.discovery.get_best_model(provider_name, api_key)
                    discovered = discovered_obj.name if discovered_obj else None
                if discovered:
                    model = discovered

            capability = self._capability_for(provider_name, model)
            if not capability:
                continue

            # Create rate limiter and circuit breaker
            rate_limiter = RateLimiter(
                rpm_limit=capability.rpm_limit,
                tpm_limit=capability.tpm_limit,
            )
            circuit_breaker = CircuitBreaker(
                failure_threshold=self.config.circuit_breaker_threshold,
                timeout_seconds=self.config.circuit_breaker_timeout,
            )

            client = ProviderClient(
                provider=provider_name,
                config=config,
                model=model,
                api_key=api_key,
                rate_limiter=rate_limiter,
                circuit_breaker=circuit_breaker,
                on_dead=self._on_model_dead,
            )
            clients.append(client)

        return clients

    def _on_model_dead(self, provider: ProviderName, model_name: str) -> None:
        """Callback fired by a ProviderClient when its model returns 404/decommissioned."""
        self.invalidate_model(provider, model_name)

    async def get_clients(self, session_id: str | None = None) -> list[ProviderClient]:
        """Get ordered list of healthy clients for session."""
        if session_id and session_id in self._session_clients:
            return [c for c in self._session_clients[session_id] if c.is_healthy]

        # Fall back to global clients
        if not self._clients:
            # This will be populated by main.py's get_clients
            pass
        return [c for c in self._clients.get("global", []) if c.is_healthy]

    async def initialize_global(self, keys: dict[str, str]) -> None:
        """Initialize global client pool."""
        self._clients["global"] = await self._create_clients_for_keys(keys)

    async def initialize_session(self, session_id: str, keys: dict[str, str]) -> None:
        """Initialize session-specific client pool."""
        self._session_clients[session_id] = await self._create_clients_for_keys(keys)

    async def cleanup_session(self, session_id: str) -> None:
        """Clean up session clients."""
        if session_id in self._session_clients:
            del self._session_clients[session_id]

    @property
    def providers(self) -> dict[str, ProviderClient]:
        """Get dict of provider name -> client for status checks."""
        result = {}
        for pool_name, clients in self._clients.items():
            for c in clients:
                result[c.provider.value] = c
        for pool_name, clients in self._session_clients.items():
            for c in clients:
                result[c.provider.value] = c
        return result

    def record_success(self, provider_name: str) -> None:
        """Record a successful request for a provider."""
        for pool_clients in self._clients.values():
            for c in pool_clients:
                if c.provider.value == provider_name:
                    c.circuit_breaker.record_success()
                    return
        for pool_clients in self._session_clients.values():
            for c in pool_clients:
                if c.provider.value == provider_name:
                    c.circuit_breaker.record_success()
                    return

    def record_failure(self, provider_name: str) -> None:
        """Record a failed request for a provider."""
        for pool_clients in self._clients.values():
            for c in pool_clients:
                if c.provider.value == provider_name:
                    c.circuit_breaker.record_failure()
                    return
        for pool_clients in self._session_clients.values():
            for c in pool_clients:
                if c.provider.value == provider_name:
                    c.circuit_breaker.record_failure()
                    return

    async def get_next_available(
        self, effort: str | None = None
    ) -> tuple[str, ProviderClient, str] | tuple[None, None, None]:
        """Get the next available healthy provider client.

        Returns (provider_name, client, model) or (None, None, None) if none available.
        Skips clients whose model has been dropped (404/decommissioned).

        When `effort` is set, prefers a model tier matching the effort:
          dusuk/low   -> fast (kucuk, hizli)
          orta/med    -> balanced (dengeleyici)
          yuksek/high/max/xhigh/ultra/kod/code -> heavy (buyuk, kaliteli)
        Falls back to any healthy client when the preferred tier is empty.
        """
        preferred_tier = _EFFORT_TIER.get((effort or "").strip().lower()) if effort else None

        def _pick(clients):
            """Return best client from a list, preferring preferred_tier."""
            if not clients:
                return None
            if preferred_tier:
                tiered = [c for c in clients if _model_tier(c.model) == preferred_tier]
                pool = tiered if tiered else clients
            else:
                pool = clients
            # Prefer healthy clients with working model; stable order: first match.
            for c in pool:
                if c.is_healthy and not self._is_model_broken(c.provider, c.model):
                    return c
            return None

        # Check session clients first (they have priority)
        for pool_clients in self._session_clients.values():
            chosen = _pick(pool_clients)
            if chosen:
                return chosen.provider.value, chosen, chosen.model

        # Fall back to global clients
        for pool_clients in self._clients.values():
            chosen = _pick(pool_clients)
            if chosen:
                return chosen.provider.value, chosen, chosen.model

        return None, None, None

    def _is_model_broken(self, provider: ProviderName, model: str) -> bool:
        if self.discovery is None:
            return False
        return self.discovery.is_broken(provider, model)

    def invalidate_model(self, provider: ProviderName, model_name: str) -> None:
        """Mark a model as dropped (404/decommissioned) — router skips it."""
        if self.discovery is not None:
            self.discovery.mark_broken(provider, model_name)

    def get_all_stats(self) -> dict:
        """Get stats for all clients."""
        stats = {}
        for pool_name, clients in self._clients.items():
            stats[pool_name] = [c.get_stats() for c in clients]
        for pool_name, clients in self._session_clients.items():
            stats[f"session:{pool_name}"] = [c.get_stats() for c in clients]
        return stats


# ─── CONNECTION TEST HELPER ────────────────────────────────────────────
# Used by the "Bağlantı testi" settings button: calls every configured
# provider with a tiny request (30s timeout each) and reports provider,
# model, OK or HTTP status + error. API keys are NEVER returned or logged.


async def _test_one(
    provider: ProviderName,
    config: ProviderConfig,
    api_key: str,
    model: str,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Send a tiny chat request to one provider. Never exposes the key."""
    result: dict[str, Any] = {
        "provider": provider.value,
        "model": model,
        "ok": False,
        "status": None,
        "error": None,
    }
    try:
        client = AsyncOpenAI(
            api_key=api_key,
            base_url=config.base_url,
            default_headers=config.extra_headers,
            http_client=_make_http_client(timeout),
            max_retries=0,
        )
        await client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "sa"}],
            max_tokens=3,
        )
        result["ok"] = True
        result["status"] = 200
    except Exception as e:
        result["status"] = getattr(e, "status_code", None) or getattr(e, "status", None)
        result["error"] = str(e)[:500]
    return result


async def test_all_connections(
    keys: dict[str, str], registry: ProviderRegistry | None = None
) -> list[dict[str, Any]]:
    """Test every configured provider with a tiny request (30s each, concurrent).

    Returns a list of {provider, model, ok, status, error}. Keys are never
    included in the result.
    """
    registry = registry or get_registry()
    tasks = []
    for key_name, api_key in keys.items():
        if not api_key or not api_key.strip():
            continue
        provider_name = None
        provider_config = None
        for legacy_key, prov in registry._configs.items():
            if legacy_key.value + "_key" == key_name:
                provider_name = legacy_key
                provider_config = prov
                break
        if provider_name is None or provider_config is None:
            continue
        config = registry.get_config(provider_name)
        if not config:
            continue
        model = config.default_model
        tasks.append(
            _test_one(provider_name, config, api_key.strip(), model)
        )
    if not tasks:
        return []
    return await asyncio.gather(*tasks)


# ─── GLOBAL ROUTER INSTANCE ───

_router_instance: LLMRouter | None = None


def get_router(config: RouterConfig | None = None) -> LLMRouter:
    global _router_instance
    if _router_instance is None:
        _router_instance = LLMRouter(
            config=config or RouterConfig(),
            registry=get_registry(),
        )
    return _router_instance


async def initialize_router(
    keys: dict[str, str] | None = None,
    config: RouterConfig | None = None,
    discovery: ModelDiscovery | None = None,
) -> LLMRouter:
    """Initialize the global router instance with API keys."""
    global _router_instance
    router = LLMRouter(
        config=config or RouterConfig(),
        registry=get_registry(),
        discovery=discovery,
    )
    if keys:
        # Initialize global client pool
        router._clients["global"] = await router._create_clients_for_keys(keys)
    _router_instance = router
    return router