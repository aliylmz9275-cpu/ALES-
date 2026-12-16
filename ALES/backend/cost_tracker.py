"""
cost_tracker.py — Token/Cost Tracking for ALES

Tracks per-session, per-model, per-tool token usage and costs.
Supports multiple providers with different pricing.
"""
import json
import logging
import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)


# ─── PRICING (USD per 1M tokens) ───────────────────────────────────
# Update these as provider pricing changes
MODEL_PRICING = {
    # Groq (free tier)
    "moonshotai/kimi-k2-instruct": {"input": 0.0, "output": 0.0},
    "openai/gpt-oss-120b": {"input": 0.0, "output": 0.0},
    "llama-3.3-70b-versatile": {"input": 0.0, "output": 0.0},

    # Gemini
    "gemini-2.0-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.5-flash": {"input": 0.075, "output": 0.30},
    "gemini-1.5-pro": {"input": 1.25, "output": 5.00},

    # OpenRouter
    "qwen/qwen3-72b": {"input": 0.15, "output": 0.60},
    "anthropic/claude-3.5-sonnet": {"input": 3.00, "output": 15.00},
    "openai/gpt-4o": {"input": 2.50, "output": 10.00},
    "openai/gpt-4o-mini": {"input": 0.15, "output": 0.60},

    # NVIDIA
    "nvidia/llama-3.1-nemotron-70b-instruct": {"input": 0.0, "output": 0.0},

    # Cerebras
    "llama3.1-8b": {"input": 0.0, "output": 0.0},

    # SambaNova
    "Meta-Llama-3.1-70B-Instruct": {"input": 0.0, "output": 0.0},

    # OpenAI
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
    "gpt-4o": {"input": 2.50, "output": 10.00},
    "gpt-3.5-turbo": {"input": 0.50, "output": 1.50},
}


@dataclass
class TokenUsage:
    """Token usage for a single request."""
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: float = 0.0
    timestamp: float = field(default_factory=time.time)
    session_id: str = ""
    tool: str = ""
    turn: int = 0

    def calculate_cost(self) -> float:
        """Calculate estimated cost based on model pricing."""
        pricing = MODEL_PRICING.get(self.model, {"input": 0.0, "output": 0.0})
        input_cost = (self.input_tokens / 1_000_000) * pricing["input"]
        output_cost = (self.output_tokens / 1_000_000) * pricing["output"]
        self.estimated_cost_usd = input_cost + output_cost
        return self.estimated_cost_usd

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "estimated_cost_usd": self.estimated_cost_usd,
            "timestamp": self.timestamp,
            "session_id": self.session_id,
            "tool": self.tool,
            "turn": self.turn,
        }


@dataclass
class SessionCostSummary:
    """Aggregated cost summary for a session."""
    session_id: str
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    request_count: int = 0
    models_used: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    tools_used: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    started_at: float = field(default_factory=time.time)
    last_updated: float = field(default_factory=time.time)

    def add_usage(self, usage: TokenUsage):
        self.total_input_tokens += usage.input_tokens
        self.total_output_tokens += usage.output_tokens
        self.total_tokens += usage.total_tokens
        self.total_cost_usd += usage.estimated_cost_usd
        self.request_count += 1
        self.models_used[usage.model] += 1
        if usage.tool:
            self.tools_used[usage.tool] += 1
        self.last_updated = time.time()

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "request_count": self.request_count,
            "models_used": dict(self.models_used),
            "tools_used": dict(self.tools_used),
            "started_at": self.started_at,
            "last_updated": self.last_updated,
            "duration_seconds": time.time() - self.started_at,
        }


# ─── GLOBAL STATE ──────────────────────────────────────────────────
_session_costs: dict[str, SessionCostSummary] = {}
_usage_history: list[TokenUsage] = []
_lock = threading.Lock()


# ─── PERSISTENCE ───────────────────────────────────────────────────
_COST_DATA_DIR = Path(os.getenv("ALES_COST_DIR", Path.home() / ".ales" / "costs"))
_COST_DATA_DIR.mkdir(parents=True, exist_ok=True)


def _get_session_cost_file(session_id: str) -> Path:
    """Get the cost data file path for a session."""
    return _COST_DATA_DIR / f"{session_id}.json"


def save_session_cost(session_id: str):
    """Persist session cost to disk."""
    with _lock:
        summary = _session_costs.get(session_id)
        if not summary:
            return
        try:
            data = summary.to_dict()
            # Also save usage history
            session_history = [u.to_dict() for u in _usage_history if u.session_id == session_id]
            data["history"] = session_history
            _get_session_cost_file(session_id).write_text(json.dumps(data, indent=2))
        except OSError as e:
            logger.error("Failed to save cost data for %s: %s", session_id, e)


def load_session_cost(session_id: str) -> SessionCostSummary | None:
    """Load session cost from disk."""
    try:
        file = _get_session_cost_file(session_id)
        if not file.exists():
            return None
        data = json.loads(file.read_text())
        summary = SessionCostSummary(session_id=session_id)
        summary.total_input_tokens = data.get("total_input_tokens", 0)
        summary.total_output_tokens = data.get("total_output_tokens", 0)
        summary.total_tokens = data.get("total_tokens", 0)
        summary.total_cost_usd = data.get("total_cost_usd", 0.0)
        summary.request_count = data.get("request_count", 0)
        summary.models_used = defaultdict(int, data.get("models_used", {}))
        summary.tools_used = defaultdict(int, data.get("tools_used", {}))
        summary.started_at = data.get("started_at", time.time())
        summary.last_updated = data.get("last_updated", time.time())
        return summary
    except (OSError, json.JSONDecodeError) as e:
        logger.error("Failed to load cost data for %s: %s", session_id, e)
        return None


# ─── PUBLIC API ────────────────────────────────────────────────────
def record_usage(
    session_id: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    tool: str = "",
    turn: int = 0
) -> TokenUsage:
    """Record token usage for a request."""
    usage = TokenUsage(
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        session_id=session_id,
        tool=tool,
        turn=turn,
    )
    usage.calculate_cost()

    with _lock:
        _usage_history.append(usage)
        if session_id not in _session_costs:
            _session_costs[session_id] = SessionCostSummary(session_id=session_id)
        _session_costs[session_id].add_usage(usage)

    # Async save (don't block)
    save_session_cost(session_id)
    return usage


def get_session_cost(session_id: str) -> SessionCostSummary | None:
    """Get cost summary for a session."""
    with _lock:
        if session_id in _session_costs:
            return _session_costs[session_id]
    # Try loading from disk
    summary = load_session_cost(session_id)
    if summary:
        with _lock:
            _session_costs[session_id] = summary
    return summary


def get_all_sessions_cost() -> dict[str, dict]:
    """Get cost summary for all sessions."""
    with _lock:
        result = {}
        for sid, summary in _session_costs.items():
            result[sid] = summary.to_dict()
        return result


def estimate_tokens(text: str) -> int:
    """Rough token estimation (4 chars ≈ 1 token)."""
    return max(1, len(text) // 4)


def get_model_pricing(model: str) -> dict[str, float]:
    """Get pricing for a model."""
    return MODEL_PRICING.get(model, {"input": 0.0, "output": 0.0})


def format_cost_usd(cost: float) -> str:
    """Format cost for display."""
    if cost < 0.001:
        return f"${cost:.6f}"
    elif cost < 0.01:
        return f"${cost:.4f}"
    else:
        return f"${cost:.2f}"


# ─── CONTEXT MANAGER FOR AUTOMATIC TRACKING ────────────────────────
class CostTracker:
    """Context manager for automatic cost tracking."""

    def __init__(self, session_id: str, model: str, tool: str = "", turn: int = 0):
        self.session_id = session_id
        self.model = model
        self.tool = tool
        self.turn = turn
        self.start_time = time.time()
        self.input_text = ""
        self.output_text = ""

    def set_input(self, text: str):
        self.input_text = text

    def set_output(self, text: str):
        self.output_text = text

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        input_tokens = estimate_tokens(self.input_text)
        output_tokens = estimate_tokens(self.output_text)
        record_usage(self.session_id, self.model, input_tokens, output_tokens, self.tool, self.turn)