"""
providers/registry.py — Provider Registry with Model Capabilities

Manages free LLM providers (Groq, Gemini, OpenRouter :free, Cerebras, NVIDIA NIM)
with model capabilities, context windows, rate limits, and pricing.
"""

import os
from dataclasses import dataclass, field
from typing import Any
from enum import Enum


class ProviderName(str, Enum):
    """Supported free providers."""
    GROQ = "groq"
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    CEREBRAS = "cerebras"
    NVIDIA = "nvidia"
    SAMBANOVA = "sambanova"
    OPENAI = "openai"


@dataclass(frozen=True)
class ModelCapability:
    """Model capabilities and limits."""
    name: str
    context_window: int
    max_output_tokens: int
    supports_streaming: bool = True
    supports_tools: bool = True
    supports_vision: bool = False
    # Free tier rate limits (requests per minute)
    rpm_limit: int = 60
    # Token limits per minute
    tpm_limit: int = 100000
    # Cost per 1M tokens (input, output) - 0 for free
    cost_per_million_in: float = 0.0
    cost_per_million_out: float = 0.0
    # Description
    description: str = ""


@dataclass(frozen=True)
class ProviderConfig:
    """Provider configuration."""
    name: ProviderName
    base_url: str
    api_key_env: str  # Environment variable name
    models: dict[str, ModelCapability] = field(default_factory=dict)
    default_model: str = ""
    # Whether this provider requires special headers
    extra_headers: dict[str, str] = field(default_factory=dict)
    # Timeout settings
    timeout_seconds: float = 60.0
    # Max retries
    max_retries: int = 3
    # Retry delay settings (for exponential backoff)
    base_delay: float = 1.0
    max_delay: float = 30.0


# ─── FREE PROVIDER MODEL DEFINITIONS ───

GROQ_MODELS = {
    "moonshotai/kimi-k2-instruct": ModelCapability(
        name="moonshotai/kimi-k2-instruct",
        context_window=128000,
        max_output_tokens=16384,
        rpm_limit=30,
        tpm_limit=6000,
        description="Kimi K2 - Strong reasoning, 128k context",
    ),
    "openai/gpt-oss-120b": ModelCapability(
        name="openai/gpt-oss-120b",
        context_window=128000,
        max_output_tokens=16384,
        rpm_limit=30,
        tpm_limit=6000,
        description="GPT-OSS 120B - Open weight model",
    ),
    "llama-3.3-70b-versatile": ModelCapability(
        name="llama-3.3-70b-versatile",
        context_window=128000,
        max_output_tokens=8192,
        rpm_limit=30,
        tpm_limit=6000,
        description="Llama 3.3 70B - General purpose",
    ),
    "llama-3.1-8b-instant": ModelCapability(
        name="llama-3.1-8b-instant",
        context_window=128000,
        max_output_tokens=8192,
        rpm_limit=30,
        tpm_limit=6000,
        description="Llama 3.1 8B - Fast, efficient",
    ),
}

GEMINI_MODELS = {
    "gemini-2.0-flash": ModelCapability(
        name="gemini-2.0-flash",
        context_window=1048576,  # 1M context!
        max_output_tokens=8192,
        rpm_limit=15,
        tpm_limit=1000000,
        supports_vision=True,
        description="Gemini 2.0 Flash - 1M context, vision support",
    ),
    "gemini-1.5-flash": ModelCapability(
        name="gemini-1.5-flash",
        context_window=1048576,
        max_output_tokens=8192,
        rpm_limit=15,
        tpm_limit=1000000,
        supports_vision=True,
        description="Gemini 1.5 Flash - 1M context",
    ),
    "gemini-1.5-pro": ModelCapability(
        name="gemini-1.5-pro",
        context_window=2097152,  # 2M context!
        max_output_tokens=8192,
        rpm_limit=2,
        tpm_limit=32000,
        supports_vision=True,
        description="Gemini 1.5 Pro - 2M context, higher quality",
    ),
}

OPENROUTER_FREE_MODELS = {
    "qwen/qwen3-72b": ModelCapability(
        name="qwen/qwen3-72b",
        context_window=32768,
        max_output_tokens=8192,
        rpm_limit=20,
        tpm_limit=20000,
        description="Qwen 3 72B - Strong reasoning, free tier",
    ),
    "meta-llama/llama-3.1-70b-instruct": ModelCapability(
        name="meta-llama/llama-3.1-70b-instruct",
        context_window=128000,
        max_output_tokens=8192,
        rpm_limit=20,
        tpm_limit=20000,
        description="Llama 3.1 70B via OpenRouter",
    ),
    "mistralai/mistral-7b-instruct": ModelCapability(
        name="mistralai/mistral-7b-instruct",
        context_window=32768,
        max_output_tokens=8192,
        rpm_limit=20,
        tpm_limit=20000,
        description="Mistral 7B - Fast, efficient",
    ),
    "google/gemma-2-9b-it": ModelCapability(
        name="google/gemma-2-9b-it",
        context_window=8192,
        max_output_tokens=8192,
        rpm_limit=20,
        tpm_limit=20000,
        description="Gemma 2 9B - Google's open model",
    ),
}

CEREBRAS_MODELS = {
    "llama3.1-8b": ModelCapability(
        name="llama3.1-8b",
        context_window=8192,
        max_output_tokens=8192,
        rpm_limit=60,
        tpm_limit=100000,
        description="Llama 3.1 8B - Ultra fast inference",
    ),
    "llama3.1-70b": ModelCapability(
        name="llama3.1-70b",
        context_window=8192,
        max_output_tokens=8192,
        rpm_limit=30,
        tpm_limit=50000,
        description="Llama 3.1 70B - Ultra fast inference",
    ),
}

NVIDIA_MODELS = {
    "nvidia/nemotron-3.5-lightning-30b-a3b": ModelCapability(
        name="nvidia/nemotron-3.5-lightning-30b-a3b",
        context_window=128000,
        max_output_tokens=4096,
        rpm_limit=60,
        tpm_limit=100000,
        description="Nemotron 3.5 Lightning 30B - Hizli ve guclu NVIDIA modeli",
    ),
    "nvidia/nemotron-3-ultra-550b-a55b": ModelCapability(
        name="nvidia/nemotron-3-ultra-550b-a55b",
        context_window=128000,
        max_output_tokens=4096,
        rpm_limit=60,
        tpm_limit=100000,
        description="Nemotron 3 Ultra 550B - Yuksek kalite NVIDIA modeli",
    ),
}

SAMBANOVA_MODELS = {
    "Meta-Llama-3.1-70B-Instruct": ModelCapability(
        name="Meta-Llama-3.1-70B-Instruct",
        context_window=8192,
        max_output_tokens=4096,
        rpm_limit=100,
        tpm_limit=100000,
        description="Llama 3.1 70B - SambaNova fast inference",
    ),
    "Meta-Llama-3.1-8B-Instruct": ModelCapability(
        name="Meta-Llama-3.1-8B-Instruct",
        context_window=8192,
        max_output_tokens=4096,
        rpm_limit=100,
        tpm_limit=100000,
        description="Llama 3.1 8B - SambaNova fast inference",
    ),
}

OPENAI_MODELS = {
    "gpt-4o-mini": ModelCapability(
        name="gpt-4o-mini",
        context_window=128000,
        max_output_tokens=16384,
        rpm_limit=500,
        tpm_limit=200000,
        cost_per_million_in=0.15,
        cost_per_million_out=0.60,
        description="GPT-4o Mini - Cost effective",
    ),
    "gpt-4o": ModelCapability(
        name="gpt-4o",
        context_window=128000,
        max_output_tokens=16384,
        rpm_limit=500,
        tpm_limit=200000,
        cost_per_million_in=2.50,
        cost_per_million_out=10.00,
        description="GPT-4o - Flagship model",
    ),
}

# ─── PROVIDER REGISTRY ───

PROVIDER_CONFIGS: dict[ProviderName, ProviderConfig] = {
    ProviderName.GROQ: ProviderConfig(
        name=ProviderName.GROQ,
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        models=GROQ_MODELS,
        default_model="moonshotai/kimi-k2-instruct",
    ),
    ProviderName.GEMINI: ProviderConfig(
        name=ProviderName.GEMINI,
        base_url="https://generativelanguage.googleapis.com/v1beta/openai/",
        api_key_env="GEMINI_API_KEY",
        models=GEMINI_MODELS,
        default_model="gemini-2.0-flash",
    ),
    ProviderName.OPENROUTER: ProviderConfig(
        name=ProviderName.OPENROUTER,
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        models=OPENROUTER_FREE_MODELS,
        default_model="qwen/qwen3-72b",
        extra_headers={
            "HTTP-Referer": "https://github.com/ales-code",
            "X-Title": "ALES Code",
        },
    ),
    ProviderName.CEREBRAS: ProviderConfig(
        name=ProviderName.CEREBRAS,
        base_url="https://api.cerebras.ai/v1",
        api_key_env="CEREBRAS_API_KEY",
        models=CEREBRAS_MODELS,
        default_model="llama3.1-8b",
    ),
    ProviderName.NVIDIA: ProviderConfig(
        name=ProviderName.NVIDIA,
        base_url="https://integrate.api.nvidia.com/v1",
        api_key_env="NVIDIA_NIM_API_KEY",
        models=NVIDIA_MODELS,
        default_model="nvidia/nemotron-3.5-lightning-30b-a3b",
    ),
    ProviderName.SAMBANOVA: ProviderConfig(
        name=ProviderName.SAMBANOVA,
        base_url="https://api.sambanova.ai/v1",
        api_key_env="SAMBANOVA_API_KEY",
        models=SAMBANOVA_MODELS,
        default_model="Meta-Llama-3.1-70B-Instruct",
    ),
    ProviderName.OPENAI: ProviderConfig(
        name=ProviderName.OPENAI,
        base_url="https://api.openai.com/v1",
        api_key_env="OPENAI_API_KEY",
        models=OPENAI_MODELS,
        default_model="gpt-4o-mini",
    ),
}


class ProviderRegistry:
    """Central registry for all providers and their models."""

    def __init__(self):
        self._configs = PROVIDER_CONFIGS.copy()

    def get_config(self, provider: ProviderName) -> ProviderConfig | None:
        return self._configs.get(provider)

    def get_model(self, provider: ProviderName, model_name: str) -> ModelCapability | None:
        config = self.get_config(provider)
        if config:
            return config.models.get(model_name)
        return None

    def get_default_model(self, provider: ProviderName) -> str:
        config = self.get_config(provider)
        return config.default_model if config else ""

    def list_providers(self) -> list[ProviderName]:
        return list(self._configs.keys())

    def list_models(self, provider: ProviderName) -> list[ModelCapability]:
        config = self.get_config(provider)
        return list(config.models.values()) if config else []

    def get_all_models_flat(self) -> list[tuple[ProviderName, ModelCapability]]:
        """Return all models as flat list of (provider, capability)."""
        result = []
        for provider, config in self._configs.items():
            for model in config.models.values():
                result.append((provider, model))
        return result

    def find_models_by_capability(
        self,
        min_context: int = 0,
        supports_tools: bool | None = None,
        supports_vision: bool | None = None,
        max_cost_in: float | None = None,
    ) -> list[tuple[ProviderName, ModelCapability]]:
        """Find models matching capability requirements."""
        results = []
        for provider, model in self.get_all_models_flat():
            if model.context_window < min_context:
                continue
            if supports_tools is not None and model.supports_tools != supports_tools:
                continue
            if supports_vision is not None and model.supports_vision != supports_vision:
                continue
            if max_cost_in is not None and model.cost_per_million_in > max_cost_in:
                continue
            results.append((provider, model))
        return results

    def get_best_free_model(self, min_context: int = 32768) -> tuple[ProviderName, ModelCapability] | None:
        """Get the best free model meeting minimum context."""
        free_models = self.find_models_by_capability(
            min_context=min_context,
            max_cost_in=0.0,
        )
        if not free_models:
            return None
        # Sort by context window descending, then by rpm limit descending
        free_models.sort(key=lambda x: (x[1].context_window, x[1].rpm_limit), reverse=True)
        return free_models[0]


# Singleton instance
_registry_instance: ProviderRegistry | None = None


def get_registry() -> ProviderRegistry:
    global _registry_instance
    if _registry_instance is None:
        _registry_instance = ProviderRegistry()
    return _registry_instance


# ─── BACKWARDS COMPATIBILITY ───

# Map old config keys to provider names
LEGACY_KEY_MAP = {
    "groq_key": ProviderName.GROQ,
    "gemini_key": ProviderName.GEMINI,
    "openrouter_key": ProviderName.OPENROUTER,
    "cerebras_key": ProviderName.CEREBRAS,
    "nvidia_key": ProviderName.NVIDIA,
    "sambanova_key": ProviderName.SAMBANOVA,
    "openai_key": ProviderName.OPENAI,
}

# Default models for backwards compatibility
DEFAULT_MODELS = {
    ProviderName.GROQ: "moonshotai/kimi-k2-instruct",
    ProviderName.GEMINI: "gemini-2.0-flash",
    ProviderName.OPENROUTER: "qwen/qwen3-72b",
    ProviderName.CEREBRAS: "llama3.1-8b",
    ProviderName.NVIDIA: "nvidia/nemotron-3.5-lightning-30b-a3b",
    ProviderName.SAMBANOVA: "Meta-Llama-3.1-70B-Instruct",
    ProviderName.OPENAI: "gpt-4o-mini",
}