"""
hooks.py — ALES Hook System

Provides pre/post tool execution hooks for extensibility, logging, validation.
Similar to Claude Code's hook system.
"""
import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class HookContext:
    """Context passed to hooks."""
    tool_name: str
    args: dict[str, Any]
    session_id: str | None = None
    user_id: str | None = None
    turn: int = 0
    timestamp: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class HookResult:
    """Result from a hook."""
    allowed: bool = True
    modified_args: dict[str, Any] | None = None
    modified_result: Any = None
    message: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


class HookRegistry:
    """Registry for hook functions."""

    def __init__(self):
        self._pre_tool: list[Callable] = []
        self._post_tool: list[Callable] = []
        self._pre_turn: list[Callable] = []
        self._post_turn: list[Callable] = []
        self._on_error: list[Callable] = []
        self._on_session_start: list[Callable] = []
        self._on_session_end: list[Callable] = []

    # ─── REGISTRATION ──────────────────────────────────────────────
    def pre_tool(self, func: Callable) -> Callable:
        """Register a pre-tool hook. Can modify args or deny execution."""
        self._pre_tool.append(func)
        return func

    def post_tool(self, func: Callable) -> Callable:
        """Register a post-tool hook. Can modify result."""
        self._post_tool.append(func)
        return func

    def pre_turn(self, func: Callable) -> Callable:
        """Register a pre-turn hook."""
        self._pre_turn.append(func)
        return func

    def post_turn(self, func: Callable) -> Callable:
        """Register a post-turn hook."""
        self._post_turn.append(func)
        return func

    def on_error(self, func: Callable) -> Callable:
        """Register an error hook."""
        self._on_error.append(func)
        return func

    def on_session_start(self, func: Callable) -> Callable:
        """Register a session start hook."""
        self._on_session_start.append(func)
        return func

    def on_session_end(self, func: Callable) -> Callable:
        """Register a session end hook."""
        self._on_session_end.append(func)
        return func

    # ─── EXECUTION ─────────────────────────────────────────────────
    async def run_pre_tool(self, ctx: HookContext) -> HookResult:
        """Run all pre-tool hooks. First denial wins."""
        result = HookResult()
        for hook in self._pre_tool:
            try:
                if asyncio.iscoroutinefunction(hook):
                    hook_result = await hook(ctx)
                else:
                    hook_result = hook(ctx)

                if isinstance(hook_result, HookResult):
                    result = hook_result
                elif isinstance(hook_result, dict):
                    result = HookResult(**hook_result)
                elif hook_result is False:
                    result.allowed = False
                elif hook_result is not None:
                    result.message = str(hook_result)

                if not result.allowed:
                    logger.info("Hook denied tool %s: %s", ctx.tool_name, result.message)
                    break

                if result.modified_args:
                    ctx.args = result.modified_args
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Pre-tool hook error for %s: %s", ctx.tool_name, e)
        return result

    async def run_post_tool(self, ctx: HookContext, result: Any) -> Any:
        """Run all post-tool hooks. Can modify result."""
        modified = result
        for hook in self._post_tool:
            try:
                if asyncio.iscoroutinefunction(hook):
                    hook_result = await hook(ctx, modified)
                else:
                    hook_result = hook(ctx, modified)

                if isinstance(hook_result, HookResult):
                    if hook_result.modified_result is not None:
                        modified = hook_result.modified_result
                elif hook_result is not None:
                    modified = hook_result
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Post-tool hook error for %s: %s", ctx.tool_name, e)
        return modified

    async def run_pre_turn(self, session_id: str, turn: int, messages: list) -> list:
        """Run pre-turn hooks. Can modify messages."""
        ctx = HookContext(tool_name="", args={}, session_id=session_id, turn=turn)
        for hook in self._pre_turn:
            try:
                if asyncio.iscoroutinefunction(hook):
                    result = await hook(ctx, messages)
                else:
                    result = hook(ctx, messages)
                if result is not None:
                    messages = result
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Pre-turn hook error: %s", e)
        return messages

    async def run_post_turn(self, session_id: str, turn: int, messages: list, result: Any):
        """Run post-turn hooks."""
        ctx = HookContext(tool_name="", args={}, session_id=session_id, turn=turn)
        for hook in self._post_turn:
            try:
                if asyncio.iscoroutinefunction(hook):
                    await hook(ctx, messages, result)
                else:
                    hook(ctx, messages, result)
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Post-turn hook error: %s", e)

    async def run_on_error(self, session_id: str, turn: int, error: Exception, context: dict):
        """Run error hooks."""
        ctx = HookContext(tool_name="", args={}, session_id=session_id, turn=turn)
        for hook in self._on_error:
            try:
                if asyncio.iscoroutinefunction(hook):
                    await hook(ctx, error, context)
                else:
                    hook(ctx, error, context)
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Error hook error: %s", e)

    async def run_session_start(self, session_id: str, user_id: str):
        """Run session start hooks."""
        ctx = HookContext(tool_name="", args={}, session_id=session_id, user_id=user_id)
        for hook in self._on_session_start:
            try:
                if asyncio.iscoroutinefunction(hook):
                    await hook(ctx)
                else:
                    hook(ctx)
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Session start hook error: %s", e)

    async def run_session_end(self, session_id: str, user_id: str):
        """Run session end hooks."""
        ctx = HookContext(tool_name="", args={}, session_id=session_id, user_id=user_id)
        for hook in self._on_session_end:
            try:
                if asyncio.iscoroutinefunction(hook):
                    await hook(ctx)
                else:
                    hook(ctx)
            except BaseException as e:  # noqa: BLE001 - catch all hook errors
                logger.error("Session end hook error: %s", e)


# Global hook registry
hooks = HookRegistry()


# ─── BUILT-IN HOOKS ───────────────────────────────────────────────
@hooks.pre_tool
def log_tool_call(ctx: HookContext) -> HookResult:
    """Log all tool calls."""
    logger.info("TOOL: %s | args: %s | session: %s", ctx.tool_name, ctx.args, ctx.session_id)
    return HookResult()


@hooks.pre_tool
def validate_bash_args(ctx: HookContext) -> HookResult:
    """Validate bash command arguments."""
    if ctx.tool_name != "bash":
        return HookResult()

    cmd = ctx.args.get("command", "")
    if not cmd or not cmd.strip():
        return HookResult(allowed=False, message="Empty command")

    # Warn on potentially long-running commands
    long_commands = ["npm install", "pip install", "cargo build", "go build", "make", "docker build"]
    if any(lc in cmd.lower() for lc in long_commands):
        logger.warning("Long-running command detected: %s", cmd[:100])

    return HookResult()


@hooks.post_tool
def log_tool_result(ctx: HookContext, result: Any) -> HookResult:
    """Log tool results (truncated)."""
    result_str = str(result)
    truncated = result_str[:500] + ("..." if len(result_str) > 500 else "")
    logger.info("RESULT: %s | %s", ctx.tool_name, truncated)
    return HookResult()


@hooks.post_tool
def track_token_usage(ctx: HookContext, result: Any) -> HookResult:
    """Track token usage from tool results if present."""
    # Tools can embed token info in result metadata
    if isinstance(result, dict) and "tokens" in result:
        tokens = result.get("tokens", {})
        logger.info("TOKENS: %s | session: %s", tokens, ctx.session_id)
    return HookResult()


# ─── UTILITY FUNCTIONS ────────────────────────────────────────────
def create_hook_context(
    tool_name: str,
    args: dict[str, Any],
    session_id: str | None = None,
    user_id: str | None = None,
    turn: int = 0,
    **metadata
) -> HookContext:
    """Create a hook context."""
    return HookContext(
        tool_name=tool_name,
        args=args,
        session_id=session_id,
        user_id=user_id,
        turn=turn,
        metadata=metadata
    )