"""
providers/model_discovery.py — Automatic model discovery

Fetches each provider's /models list at startup and every 6 hours,
caches it, filters to chat-capable text models (preferring free ones
where that can be known), tests each with a
tiny request before adoption, and drops models that return 404 or
"decommissioned".

A short fallback list (one config file: fallback_models.json in AppData,
or config.json['fallback_models']) is used when /models is unreachable.

GUVENLIK: API anahtarlari asla loglanmaz/yazdirilmaz. Sadece model adlari
ve var/yok durumu rapor edilir.
"""

import asyncio
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from openai import AsyncOpenAI

from .registry import ProviderName, ProviderConfig, get_registry
from config_manager import DEFAULT_FALLBACK_MODELS as _CFG_FALLBACK_MODELS, get_appdata_dir, get_provider_keys


@dataclass
class DiscoveredModel:
    """A model discovered from a provider's /models endpoint."""

    name: str
    provider: ProviderName
    context_window: int = 4096
    is_free: bool = False
    supports_chat: bool = True
    supports_tools: bool = True
    is_working: bool = True
    last_tested: float | None = None
    source: str = "discovered"  # "discovered" | "fallback"

    def is_broken(self) -> bool:
        return not self.is_working


# ─── SHORT FALLBACK LIST ──────────────────────────────────────────────
# Used when /models is unreachable for all providers. Kept in one place
# (config.json['fallback_models'] via config_manager). These are
# known-working free chat models as of the last verification.
_FALLBACK_MODELS = _CFG_FALLBACK_MODELS

# Non-chat model keywords — excluded from discovery results.
_NON_CHAT_KEYWORDS = (
    "embed", "audio", "image", "safety", "moderation", "whisper",
    "tts", "dall-e", "text-embedding", "babbage", "ada", "classification",
    "clip", "pii", "guard", "detector", "topic-control", "safety-mesh",
)


def _is_chat_model(name: str) -> bool:
    """Exclude embedding / audio / image / safety / moderation models."""
    lower = name.lower()
    return not any(k in lower for k in _NON_CHAT_KEYWORDS)


def _is_free(provider: ProviderName, item: dict[str, Any]) -> bool:
    """Decide whether a model is free, where that can be known.

    ":free" suffix or zero pricing means free.
    Providers in this registry (groq, gemini, nvidia): assume free.
    """
    name = item.get("id", "")
    if ":free" in name.lower():
        return True
    pricing = item.get("pricing") or {}
    if isinstance(pricing, dict):
        try:
            if float(pricing.get("prompt", 1)) == 0 and float(pricing.get("completion", 1)) == 0:
                return True
        except (ValueError, TypeError):
            pass
    if provider in (ProviderName.GROQ, ProviderName.NVIDIA,
                    ProviderName.GEMINI):
        return True
    return False


def _context_window(item: dict[str, Any], provider: ProviderName | None = None) -> int:
    ctx = item.get("context_length")
    if isinstance(ctx, (int, float)):
        return int(ctx)
    limits = item.get("inputTokenLimit")
    if isinstance(limits, (int, float)):
        return int(limits)
    return 4096


class ModelDiscovery:
    """Discovers, caches, tests, and selects models from /models endpoints."""

    def __init__(
        self,
        registry=None,
        fallback_path: str | Path = "fallback_models.json",
        refresh_interval: float = 6 * 3600,
    ):
        self.registry = registry or get_registry()
        self.fallback_path = Path(fallback_path)
        self._refresh_interval = refresh_interval

        # Cache: provider -> [DiscoveredModel] (sorted by preference)
        self._models: dict[ProviderName, list[DiscoveredModel]] = {}
        # Models dropped via 404/decommissioned — never retried until refresh
        self._broken: set[tuple[str, str]] = set()  # (provider.value, model_name)
        # Models confirmed working via tiny test request
        self._tested: set[tuple[str, str]] = set()
        # Persistent cache of tested/broken models (survives restarts)
        self._cache_file = get_appdata_dir() / 'tested_models.json'
        self._load_cache()

        self._lock = asyncio.Lock()
        self._http_client: httpx.AsyncClient | None = None
        self._task: asyncio.Task | None = None
        self._init_task: asyncio.Task | None = None
        self._warmup_task: asyncio.Task | None = None
        self._running = False

    # ── persistent cache ────────────────────────────────────────────────

    def _load_cache(self) -> None:
        """Load previously tested / broken models from disk (best-effort)."""
        try:
            data = json.loads(self._cache_file.read_text())
            self._tested = {tuple(t) for t in data.get("tested", [])}
            self._broken = {tuple(t) for t in data.get("broken", [])}
        except (OSError, ValueError, TypeError):
            self._tested = set()
            self._broken = set()

    def _save_cache(self) -> None:
        """Persist tested / broken models to disk (best-effort)."""
        try:
            data = {
                "tested": [list(t) for t in self._tested],
                "broken": [list(t) for t in self._broken],
            }
            self._cache_file.write_text(json.dumps(data))
        except OSError:
            pass

    def get_cached_model(self, provider: ProviderName) -> str | None:
        """Return a previously tested model for a provider — no network call."""
        # Prefer _models (has metadata, respects _broken).
        for m in self._models.get(provider, []):
            key = (provider.value, m.name)
            if key not in self._broken and key in self._tested:
                return m.name
        # Fallback: cache loaded from disk but _models not yet populated.
        for prov, name in self._tested:
            if prov == provider.value and (provider.value, name) not in self._broken:
                return name
        return None

    # ── lifecycle ────────────────────────────────────────────────────

    async def start(self):
        """Populate fallback models immediately, then discover/refresh in background.

        Never blocks server startup waiting on external /models endpoints.
        """
        await self._ensure_client()
        async with self._lock:
            if not self._models:
                for provider in self.registry.list_providers():
                    fb = self._fallback_models(provider)
                    if fb:
                        self._models[provider] = fb
        self._running = True
        self._init_task = asyncio.create_task(self._initial_refresh())
        self._task = asyncio.create_task(self._refresh_loop())

    async def _initial_refresh(self):
        try:
            await self.refresh_all()
            if self._running:
                self._warmup_task = asyncio.create_task(self._warmup_models())
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"[MODEL DISCOVERY] initial refresh skipped: {e}")

    async def stop(self):
        self._running = False
        for t in (self._init_task, self._task, self._warmup_task):
            if t:
                t.cancel()
                try:
                    await t
                except asyncio.CancelledError:
                    pass
        if self._http_client:
            await self._http_client.aclose()
            self._http_client = None

    async def _warmup_models(self):
        """Test and cache the best model for each provider with a key.

        Runs in the background at startup so the first chat does not pay
        the model-testing cost. Best-effort: failures are ignored and
        per-connection selection handles them.
        """
        keys = get_provider_keys()
        for provider in self.registry.list_providers():
            if not self._running:
                break
            key_name = provider.value + "_key"
            api_key = keys.get(key_name)
            if not api_key:
                continue
            if self.get_cached_model(provider):
                continue
            try:
                await self.get_best_model(provider, api_key)
            except Exception:
                # Warmup is best-effort; per-connection path retries.
                pass

    async def _refresh_loop(self):
        while self._running:
            try:
                await asyncio.sleep(self._refresh_interval)
                if self._running:
                    await self.refresh_all()
            except asyncio.CancelledError:
                break
            except Exception as e:
                # Never crash the app because model discovery hiccuped.
                print(f"[MODEL DISCOVERY] background refresh error: {e}")

    async def _ensure_client(self):
        if self._http_client is None:
            self._http_client = httpx.AsyncClient(timeout=8.0)

    # ── discovery ────────────────────────────────────────────────────

    async def refresh_all(self, keys: dict[str, str] | None = None) -> dict[str, list[dict[str, Any]]]:
        """Fetch /models from every provider concurrently and rebuild the cache.

        Returns a JSON-serializable dict {provider: [model summaries]}.
        """
        await self._ensure_client()
        eff_keys = dict(get_provider_keys())
        if keys:
            for k, v in keys.items():
                if v and str(v).strip():
                    eff_keys[k] = str(v).strip()

        providers = [p for p in self.registry.list_providers() if self.registry.get_config(p)]

        async def _fetch_one(provider: ProviderName):
            config = self.registry.get_config(provider)
            api_key = eff_keys.get(provider.value + "_key", "")
            try:
                models = await self._fetch_provider_models(provider, config, api_key=api_key)
            except Exception:
                models = []
            return provider, models

        fetched = await asyncio.gather(*(_fetch_one(p) for p in providers))
        results: dict[ProviderName, list[DiscoveredModel]] = {}
        for provider, models in fetched:
            if models:
                results[provider] = models
            else:
                # Unreachable — use fallback or keep last-known cache
                fallback = self._fallback_models(provider)
                if fallback:
                    results[provider] = fallback
                elif provider in self._models:
                    results[provider] = self._models[provider]  # stale cache

        async with self._lock:
            self._models = results
        return self._to_dict(results)

    async def _fetch_provider_models(
        self, provider: ProviderName, config: ProviderConfig, api_key: str = ""
    ) -> list[DiscoveredModel]:
        url = self._models_url(provider, config)
        headers = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        resp = await self._http_client.get(url, headers=headers)
        if resp.status_code != 200:
            return []
        data = resp.json()
        return self._parse(provider, data)

    def _models_url(self, provider: ProviderName, config: ProviderConfig) -> str:
        base = config.base_url.rstrip("/")
        return f"{base}/models"

    def _parse(self, provider: ProviderName, data: Any) -> list[DiscoveredModel]:
        raw = data.get("data") if isinstance(data, dict) else None
        if raw is None:
            # Google-style Gemini payload uses a top-level "models" key
            raw = data.get("models") if isinstance(data, dict) else None
        if raw is None:
            raw = data if isinstance(data, list) else []
        models: list[DiscoveredModel] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = item.get("id") or item.get("name", "")
            if isinstance(name, str):
                name = name.replace("models/", "")
            if not name or not _is_chat_model(name):
                continue
            models.append(
                DiscoveredModel(
                    name=name,
                    provider=provider,
                    context_window=_context_window(item),
                    is_free=_is_free(provider, item),
                    source="discovered",
                )
            )
        # Sort: free first, then larger context window, then name (stable)
        models.sort(key=lambda m: (not m.is_free, -m.context_window, m.name))
        return models

    # ── selection / testing / invalidation ───────────────────────────

    async def get_best_model(
        self, provider: ProviderName, api_key: str | None = None
    ) -> DiscoveredModel | None:
        """Return the best available model for a provider.

        Prefers already-tested working models; otherwise tests the top
        candidate with a tiny request before returning it. Returns None
        if no candidate exists.
        """
        async with self._lock:
            candidates = [
                m for m in self._models.get(provider, [])
                if (provider.value, m.name) not in self._broken
            ]

        if not candidates:
            return None

        # Already tested & working first
        for m in candidates:
            if (provider.value, m.name) in self._tested:
                return m

        # Test remaining candidates in preference order
        for m in candidates:
            if api_key and await self._test_model(provider, m.name, api_key):
                async with self._lock:
                    self._tested.add((provider.value, m.name))
                self._save_cache()
                return m

        # Fall back to top candidate untouched — caller will discover it's broken
        return candidates[0]

    async def _test_model(self, provider: ProviderName, model_name: str, api_key: str) -> bool:
        """Send a tiny chat request to verify the model actually works."""
        config = self.registry.get_config(provider)
        if not config:
            return False
        # openai 1.39.0 forwards `proxies` to httpx.AsyncClient which httpx 0.29.0
        # does not accept, so pass a pre-built client (see providers/router.py).
        http_client = httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=True)
        try:
            client = AsyncOpenAI(
                api_key=api_key,
                base_url=config.base_url,
                http_client=http_client,
                max_retries=0,
            )
            await client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": "hi"}],
                max_tokens=3,
            )
            return True
        except Exception as e:
            err = str(e).lower()
            if "404" in err or "decommissioned" in err or "not found" in err:
                self.mark_broken(provider, model_name)
            return False
        finally:
            await http_client.aclose()

    def mark_broken(self, provider: ProviderName, model_name: str) -> None:
        """Called when a model returns 404/decommissioned — drop it."""
        self._broken.add((provider.value, model_name))
        self._tested.discard((provider.value, model_name))
        # Also mark any cached DiscoveredModel as not working
        for m in self._models.get(provider, []):
            if m.name == model_name:
                m.is_working = False

    def is_broken(self, provider: ProviderName, model_name: str) -> bool:
        return (provider.value, model_name) in self._broken

    def get_current_model(self, provider: ProviderName) -> str | None:
        """Name of the model currently preferred for a provider."""
        async_models = self._models.get(provider, [])
        for m in async_models:
            if (provider.value, m.name) not in self._broken:
                return m.name
        return None

    def get_all_models(self) -> list[DiscoveredModel]:
        """All discovered models (for UI display)."""
        result: list[DiscoveredModel] = []
        for provider, models in self._models.items():
            for m in models:
                result.append(m)
        return result

    # ── fallback ─────────────────────────────────────────────────────

    def _fallback_models(self, provider: ProviderName) -> list[DiscoveredModel] | None:
        names = list(_FALLBACK_MODELS.get(provider.value, []))
        seen = set(names)
        out: list[DiscoveredModel] = [
            DiscoveredModel(name=n, provider=provider, source="fallback")
            for n in names
        ]
        for cap in self.registry.list_models(provider):
            if cap.name not in seen:
                seen.add(cap.name)
                out.append(
                    DiscoveredModel(
                        name=cap.name,
                        provider=provider,
                        context_window=cap.context_window,
                        is_free=True,
                        supports_tools=cap.supports_tools,
                        source="fallback",
                    )
                )
        return out or None

    # ── serialization ────────────────────────────────────────────────

    def _to_dict(
        self, results: dict[ProviderName, list[DiscoveredModel]]
    ) -> dict[str, list[dict[str, Any]]]:
        out: dict[str, list[dict[str, Any]]] = {}
        for provider, models in results.items():
            out[provider.value] = [
                {
                    "name": m.name,
                    "provider": m.provider.value,
                    "context_window": m.context_window,
                    "is_free": m.is_free,
                    "supports_chat": m.supports_chat,
                    "supports_tools": m.supports_tools,
                    "is_working": m.is_working,
                    "source": m.source,
                }
                for m in models
            ]
        return out


# ─── SINGLETON ────────────────────────────────────────────────────────

_discovery_instance: ModelDiscovery | None = None


def get_model_discovery() -> ModelDiscovery:
    global _discovery_instance
    if _discovery_instance is None:
        _discovery_instance = ModelDiscovery()
    return _discovery_instance
