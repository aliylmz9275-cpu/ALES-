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

    # Block dangerous commands without explicit permission
    dangerous_patterns = [
        "rm -rf /",
        "rm -rf /*",
        "dd if=",
        "mkfs.",
        "fdisk",
        "format ",
        "shutdown",
        "reboot",
        "init 0",
        "init 6",
        ":(){ :|:& };:",  # fork bomb
        "chmod -R 777 /",
        "chown -R root:root /",
    ]
    for pattern in dangerous_patterns:
        if pattern in cmd:
            return HookResult(allowed=False, message=f"Dangerous command blocked: {pattern}")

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
    if isinstance(result, dict) and "tokens" in result:
        tokens = result.get("tokens", {})
        logger.info("TOKENS: %s | session: %s", tokens, ctx.session_id)
    return HookResult()


# ─── PLAN MODE HOOKS ────────────────────────────────────────────────

@hooks.pre_turn
async def plan_mode_pre_turn(ctx: HookContext, messages: list) -> list:
    """Handle plan mode - present plan for approval before execution."""
    # Check if there's a pending plan awaiting approval
    from plan_mode import plan_manager, PlanStatus
    if plan_manager._current_plan and plan_manager._current_plan.status == PlanStatus.PENDING:
        # Present plan to user
        plan = plan_manager._current_plan
        plan_text = f"\n📋 **Execution Plan: {plan.goal}**\n\n"
        for i, step in enumerate(plan.steps, 1):
            tool_info = f" [{step.tool}]" if step.tool else ""
            plan_text += f"{i}. {step.description}{tool_info}\n"

        # Add plan as system message for this turn
        messages.insert(-1, {  # Before user message
            "role": "system",
            "content": plan_text + "\nPlan awaiting approval. Use 'approve_plan' or 'reject_plan' tool."
        })

    return messages


# ─── VERIFICATION HOOKS ──────────────────────────────────────────────

@hooks.post_tool
async def verification_post_tool(ctx: HookContext, result: Any) -> Any:
    """Run verification checks after tool execution."""
    from verification import verification_loop, create_default_verifications_for_task

    # Auto-verify certain operations
    if ctx.tool_name == "write_file":
        path = ctx.args.get("path") or ctx.args.get("file_path", "")
        if path:
            checks = create_default_verifications_for_task("file_write", path=path)
            if checks:
                # Run async, don't block
                asyncio.create_task(
                    verification_loop.run_verifications(checks, ctx.session_id or "", None)
                )

    elif ctx.tool_name == "bash":
        cmd = ctx.args.get("command", "")
        # Verify test runs, builds, and destructive commands
        if any(x in cmd.lower() for x in ["test", "pytest", "jest", "npm test", "cargo test", "go test"]):
            checks = create_default_verifications_for_task("test_run", test_command=cmd)
            if checks:
                asyncio.create_task(
                    verification_loop.run_verifications(checks, ctx.session_id or "", None)
                )
        elif any(x in cmd.lower() for x in ["build", "compile", "make", "npm run build"]):
            checks = create_default_verifications_for_task("build", build_command=cmd)
            if checks:
                asyncio.create_task(
                    verification_loop.run_verifications(checks, ctx.session_id or "", None)
                )

    return result


@hooks.post_turn
async def verification_post_turn(ctx: HookContext, messages: list, result: Any):
    """Check if task is complete and run final verification."""
    # If agent is about to respond without tool calls, verify completion
    pass


# ─── PROJECT MEMORY HOOKS ────────────────────────────────────────────

@hooks.post_turn
async def memory_post_turn(ctx: HookContext, messages: list, result: Any):
    """Extract and store project memory from conversation."""
    # Look for memory extraction patterns in the last assistant message
    from project_memory import extract_memory_from_response, get_project_memory

    for msg in reversed(messages):
        if msg.get("role") == "assistant" and msg.get("content"):
            entries = extract_memory_from_response(msg["content"], ctx.session_id or "")
            if entries:
                memory = get_project_memory()
                for entry in entries:
                    memory.set(entry.key, entry.value, entry.category, entry.tags)
            break


@hooks.on_session_start
async def memory_session_start(ctx: HookContext):
    """Load project memory on session start."""
    from project_memory import get_project_memory
    # Project memory will be loaded lazily when first accessed
    pass


# ─── CHECKPOINT HOOKS ────────────────────────────────────────────────

@hooks.post_tool
async def checkpoint_post_tool(ctx: HookContext, result: Any) -> Any:
    """Auto-create checkpoints after significant changes."""
    from checkpoints import get_checkpoint_manager

    # Create checkpoint for file modifications and significant commands
    if ctx.tool_name in ("write_file", "edit_file") and ctx.session_id:
        path = ctx.args.get("path") or ctx.args.get("file_path", "")
        manager = get_checkpoint_manager()
        manager.create_checkpoint(
            session_id=ctx.session_id,
            label=f"{ctx.tool_name}: {path}",
            cwd="",  # Would need actual cwd from session
            message_count=ctx.turn
        )

    elif ctx.tool_name == "bash":
        cmd = ctx.args.get("command", "")
        if any(x in cmd.lower() for x in ["commit", "push", "merge", "rebase", "reset --hard"]):
            manager = get_checkpoint_manager()
            manager.create_checkpoint(
                session_id=ctx.session_id,
                label=f"bash: {cmd[:50]}",
                cwd="",
                message_count=ctx.turn
            )

    return result


# ─── GIT AWARENESS HOOKS ────────────────────────────────────────────

@hooks.pre_turn
async def git_awareness_pre_turn(ctx: HookContext, messages: list) -> list:
    """Inject git status into system prompt if in a git repo."""
    from checkpoints import get_git_info
    from tool_router import get_cwd

    cwd = get_cwd()
    if cwd:
        info = get_git_info(cwd)
        if info.is_repo:
            git_context = f"\n[Git Status] Branch: {info.branch} | Commit: {info.commit}"
            if info.staged_files:
                git_context += f" | Staged: {len(info.staged_files)} files"
            if info.unstaged_files:
                git_context += f" | Unstaged: {len(info.unstaged_files)} files"
            if info.untracked_files:
                git_context += f" | Untracked: {len(info.untracked_files)} files"

            # Add to last system message or create new one
            for msg in reversed(messages):
                if msg.get("role") == "system":
                    if "[Git Status]" not in msg.get("content", ""):
                        msg["content"] += git_context
                    break

    return messages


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