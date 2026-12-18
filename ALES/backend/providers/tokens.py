"""
providers/tokens.py — Token Counting, Context Management & Auto-Compact

Phase 2: Free-provider engine core
- Accurate token counting for different models
- Context window management with 70% auto-compact trigger
- Smart conversation compaction preserving key info
- Loop guard with progress detection
"""

import json
import re
from dataclasses import dataclass
from typing import Any
from providers.registry import get_registry, ProviderName, ModelCapability


# ─── TOKEN COUNTER ───

class TokenCounter:
    """Token counter using tiktoken-compatible estimation."""

    # Approximate tokens per character for different languages
    CHARS_PER_TOKEN_EN = 4
    CHARS_PER_TOKEN_CODE = 3.5
    CHARS_PER_TOKEN_TR = 3.5

    # Model-specific tokenizers (fallback to estimation)
    _encoding_cache: dict[str, Any] = {}

    @classmethod
    def count_tokens(cls, text: str, model: str = "gpt-4o-mini") -> int:
        """Count tokens in text. Uses tiktoken if available, otherwise estimation."""
        if not text:
            return 0

        # Try tiktoken for accurate counting
        try:
            import tiktoken
            encoding_name = cls._get_encoding_name(model)
            if encoding_name not in cls._encoding_cache:
                cls._encoding_cache[encoding_name] = tiktoken.get_encoding(encoding_name)
            encoding = cls._encoding_cache[encoding_name]
            return len(encoding.encode(text))
        except ImportError:
            pass
        except Exception:
            pass

        # Fallback: character-based estimation
        return cls.estimate_tokens(text)

    @classmethod
    def _get_encoding_name(cls, model: str) -> str:
        """Map model to tiktoken encoding."""
        model_lower = model.lower()
        if "gpt-4" in model_lower or "gpt-3.5" in model_lower or "o1" in model_lower:
            return "cl100k_base"
        if "claude" in model_lower:
            return "cl100k_base"  # Approximation
        if "gemini" in model_lower:
            return "cl100k_base"  # Approximation
        if "llama" in model_lower or "mistral" in model_lower or "qwen" in model_lower:
            return "cl100k_base"  # Approximation
        return "cl100k_base"

    @classmethod
    def estimate_tokens(cls, text: str) -> int:
        """Fast character-based token estimation."""
        if not text:
            return 0

        # Detect content type
        code_chars = len(re.findall(r'[{}();\[\]]', text))
        total_chars = len(text)
        code_ratio = code_chars / max(total_chars, 1)

        if code_ratio > 0.1:
            # Code-heavy content
            return int(total_chars / cls.CHARS_PER_TOKEN_CODE)
        # Mixed content
        return int(total_chars / cls.CHARS_PER_TOKEN_EN)

    @classmethod
    def count_message_tokens(cls, message: dict, model: str = "gpt-4o-mini") -> int:
        """Count tokens for a single message (including role overhead)."""
        content = message.get("content", "")
        role = message.get("role", "")

        # Base tokens for message structure
        base_tokens = 4  # Message overhead

        if isinstance(content, str):
            content_tokens = cls.count_tokens(content, model)
        elif isinstance(content, list):
            # Handle multimodal content
            content_tokens = sum(
                cls.count_tokens(item.get("text", ""), model)
                for item in content
                if isinstance(item, dict) and item.get("type") == "text"
            )
        else:
            content_tokens = cls.count_tokens(str(content), model)

        # Tool calls add tokens
        tool_calls = message.get("tool_calls", [])
        tool_tokens = sum(
            cls.count_tokens(tc.get("function", {}).get("name", ""), model) +
            cls.count_tokens(tc.get("function", {}).get("arguments", ""), model)
            for tc in tool_calls
        )

        return base_tokens + content_tokens + tool_tokens

    @classmethod
    def count_messages_tokens(cls, messages: list[dict], model: str = "gpt-4o-mini") -> int:
        """Count total tokens for a message list."""
        return sum(cls.count_message_tokens(m, model) for m in messages)


# ─── CONTEXT MANAGER ───

@dataclass
class ContextManager:
    """Manages conversation context within model limits."""

    model: str
    max_context_tokens: int | None = None
    compact_threshold: float = 0.7  # Trigger at 70%
    reserve_tokens: int = 4096  # Reserve for response

    def __post_init__(self):
        if self.max_context_tokens is None:
            # Look up from registry
            registry = get_registry()
            for provider in registry.list_providers():
                capability = registry.get_model(provider, self.model)
                if capability:
                    self.max_context_tokens = capability.context_window
                    break
            if self.max_context_tokens is None:
                self.max_context_tokens = 128000  # Default fallback

        self.compact_trigger_tokens = int(self.max_context_tokens * self.compact_threshold)
        self.effective_max = self.max_context_tokens - self.reserve_tokens

    def should_compact(self, messages: list[dict]) -> bool:
        """Check if conversation should be compacted."""
        tokens = TokenCounter.count_messages_tokens(messages, self.model)
        return tokens >= self.compact_trigger_tokens

    def get_usage(self, messages: list[dict]) -> dict:
        """Get detailed token usage."""
        tokens = TokenCounter.count_messages_tokens(messages, self.model)
        return {
            "used_tokens": tokens,
            "max_tokens": self.max_context_tokens,
            "effective_max": self.effective_max,
            "compact_trigger": self.compact_trigger_tokens,
            "reserve_tokens": self.reserve_tokens,
            "usage_percent": tokens / self.max_context_tokens * 100,
            "should_compact": tokens >= self.compact_trigger_tokens,
        }

    def trim_to_fit(self, messages: list[dict], system_prompt: str | None = None) -> list[dict]:
        """Trim messages to fit within effective max tokens."""
        if not messages:
            return messages

        # Keep system prompt if present
        system_msg = messages[0] if messages and messages[0].get("role") == "system" else None
        conversation = messages[1:] if system_msg else messages

        # If already fits, return as-is
        current_tokens = TokenCounter.count_messages_tokens(messages, self.model)
        if current_tokens <= self.effective_max:
            return messages

        # Trim from oldest, keeping recent messages
        trimmed = []
        if system_msg:
            trimmed.append(system_msg)

        # Add messages from newest to oldest until we hit limit
        for msg in reversed(conversation):
            test_messages = trimmed + [msg]
            if TokenCounter.count_messages_tokens(test_messages, self.model) <= self.effective_max:
                trimmed.insert(0 if not system_msg else 1, msg)
            else:
                break

        return trimmed


# ─── AUTO COMPACT ───

async def auto_compact(
    messages: list[dict],
    client_info: tuple[str, Any, str],  # (provider, client, model)
    max_summary_tokens: int = 2048,
) -> list[dict]:
    """
    Compact conversation by summarizing older messages.

    Uses the LLM to create a dense summary preserving:
    1. Files created/modified with paths
    2. Current goal
    3. Errors encountered and fixes applied
    4. Key decisions and outcomes
    """
    provider, client, model = client_info

    if len(messages) < 4:
        return messages

    # Separate system message
    system_msg = messages[0] if messages and messages[0].get("role") == "system" else None
    conversation = messages[1:] if system_msg else messages

    if len(conversation) <= 4:
        return messages

    # Keep last 4 messages + system
    recent = conversation[-4:]
    to_summarize = conversation[:-4]

    if not to_summarize:
        return messages

    # Create summary prompt
    summary_prompt = [
        {
            "role": "system",
            "content": (
                "Summarize this conversation in a dense paragraph. "
                "Keep: 1) Files created/modified with their paths, "
                "2) The current goal, 3) Errors encountered and fixes applied. "
                "Be concise and factual. Output only the summary."
            ),
        },
        {"role": "user", "content": json.dumps(to_summarize, ensure_ascii=False)[:6000]},
    ]

    try:
        # Use non-streaming for summary
        resp = await client.chat.completions.create(
            model=model,
            messages=summary_prompt,
            max_tokens=max_summary_tokens,
            temperature=0.1,
            stream=False,
        )
        summary = resp.choices[0].message.content
    except Exception as e:
        print(f"[AUTO-COMPACT] Failed: {e}")
        summary = None

    result = []
    if system_msg:
        result.append(system_msg)
    if summary:
        result.append({
            "role": "assistant",
            "content": f"[AUTO-COMPACT SUMMARY]\n{summary}"
        })
    result.extend(recent)

    return result


# ─── LOOP GUARD ───

@dataclass
class LoopGuard:
    """Prevents infinite loops and detects stalled progress."""

    max_turns: int = 15
    min_progress_turns: int = 3  # Require progress every N turns
    stall_threshold: int = 5  # Turns without progress before warning

    _turn: int = 0
    _last_tool_turn: int = 0
    _tool_calls_count: int = 0
    _errors_count: int = 0
    _repeated_tools: dict[str, int] = None

    def __post_init__(self):
        self._repeated_tools = {}

    def start_turn(self) -> None:
        self._turn += 1

    def record_tool_call(self, tool_name: str) -> None:
        self._tool_calls_count += 1
        self._last_tool_turn = self._turn
        self._repeated_tools[tool_name] = self._repeated_tools.get(tool_name, 0) + 1

    def record_error(self) -> None:
        self._errors_count += 1

    def get_progress_status(self) -> dict:
        turns_since_tool = self._turn - self._last_tool_turn
        return {
            "current_turn": self._turn,
            "max_turns": self.max_turns,
            "turns_remaining": self.max_turns - self._turn,
            "turns_since_tool": turns_since_tool,
            "tool_calls_total": self._tool_calls_count,
            "errors_total": self._errors_count,
            "repeated_tools": dict(self._repeated_tools),
            "is_stalled": turns_since_tool >= self.stall_threshold,
            "is_exhausted": self._turn >= self.max_turns,
        }

    def should_continue(self) -> tuple[bool, str | None]:
        """Check if loop should continue. Returns (continue, reason)."""
        if self._turn >= self.max_turns:
            return False, f"Max turns ({self.max_turns}) reached"

        status = self.get_progress_status()
        if status["is_stalled"] and self._tool_calls_count == 0:
            return False, "No tool calls made - possible stall"

        return True, None

    def get_warning_message(self) -> str | None:
        """Get warning message if progress is concerning."""
        status = self.get_progress_status()
        if status["is_stalled"]:
            return f"⚠️ {status['turns_since_tool']} turns without tool use - may be stuck"
        if self._errors_count > 3:
            return f"⚠️ {self._errors_count} errors encountered - check approach"
        # Check for repeated same tool
        for tool, count in self._repeated_tools.items():
            if count > 5:
                return f"⚠️ Tool '{tool}' called {count} times - possible loop"
        return None


# ─── CONVENIENCE FUNCTIONS ───

def estimate_tokens(text: str) -> int:
    """Convenience function for token estimation."""
    return TokenCounter.estimate_tokens(text)


def should_compact(messages: list[dict], model: str = "gpt-4o-mini") -> bool:
    """Convenience function to check if compaction needed."""
    manager = ContextManager(model=model)
    return manager.should_compact(messages)