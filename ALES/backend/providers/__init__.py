"""
providers/__init__.py — Free LLM Provider Registry & Router

Phase 2: Free-provider engine core
- Provider registry with model capabilities
- Router with rate limiting, failover, circuit breaker
- Token counting & context management
- Loop guard with progress detection
"""

from .registry import (
    ProviderRegistry,
    ProviderConfig,
    ModelCapability,
    get_registry,
)
from .router import (
    LLMRouter,
    RouterConfig,
    CircuitBreaker,
    RateLimiter,
    get_router,
    initialize_router,
)
from .tokens import (
    TokenCounter,
    ContextManager,
    LoopGuard,
    estimate_tokens,
    should_compact,
    auto_compact,
)

__all__ = [
    # Registry
    "ProviderRegistry",
    "ProviderConfig",
    "ModelCapability",
    "get_registry",
    # Router
    "LLMRouter",
    "RouterConfig",
    "CircuitBreaker",
    "RateLimiter",
    "get_router",
    "initialize_router",
    # Tokens & Context
    "TokenCounter",
    "ContextManager",
    "LoopGuard",
    "estimate_tokens",
    "should_compact",
    "auto_compact",
]