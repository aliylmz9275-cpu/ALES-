"""
parallel_tools.py — Parallel Tool Execution for ALES

Detects independent tool calls in the same turn and executes them concurrently.
Massive speedup for I/O-bound operations (file reads, searches, web fetches).
"""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

from tool_router import execute_tool

logger = logging.getLogger(__name__)


@dataclass
class ToolCall:
    """Represents a single tool call with its metadata."""
    name: str
    args: dict
    id: str
    index: int


# Tools that are READ-ONLY and can safely run in parallel
# These have no side effects on workspace state
READ_ONLY_TOOLS = frozenset({
    "read_file",
    "grep_search",
    "glob_search",
    "git_status",
    "git_diff",
    "git_log",
    "git_branch",
    "web_search",
    "web_fetch",
    "task",  # Sub-agents are isolated
})


# Tools that modify state and must run sequentially
STATEFUL_TOOLS = frozenset({
    "bash",
    "write_file",
    "edit_file",
    "todo_write",
    "git_commit",
    "git_push",
})


def is_read_only(tool_name: str) -> bool:
    """Check if a tool is read-only (safe for parallel execution)."""
    return tool_name in READ_ONLY_TOOLS


def is_stateful(tool_name: str) -> bool:
    """Check if a tool modifies state (must run sequentially)."""
    return tool_name in STATEFUL_TOOLS


def detect_parallel_groups(tool_calls: list[ToolCall]) -> list[list[ToolCall]]:
    """
    Group tool calls into parallelizable batches.

    Strategy:
    - All consecutive read-only tools can run in parallel
    - Stateful tools run sequentially (each in its own group)
    - If a stateful tool appears, it breaks the parallel group
    """
    if not tool_calls:
        return []

    groups = []
    current_group = []

    for tc in tool_calls:
        if is_read_only(tc.name):
            current_group.append(tc)
        else:
            # Flush current parallel group if any
            if current_group:
                groups.append(current_group)
                current_group = []
            # Stateful tool runs alone
            groups.append([tc])

    # Flush remaining
    if current_group:
        groups.append(current_group)

    return groups


async def execute_tool_async(tool_name: str, args: dict, executor: ThreadPoolExecutor) -> tuple[str, Any]:
    """Execute a single tool asynchronously in thread pool."""
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(executor, execute_tool, tool_name, args)
        return tool_name, result
    except BaseException as e:  # noqa: BLE001
        logger.error("Tool %s failed: %s", tool_name, e)
        return tool_name, f"[ERROR] {tool_name}: {e}"


async def execute_parallel_group(
    tool_calls: list[ToolCall],
    executor: ThreadPoolExecutor,
) -> list[tuple[str, str, str]]:
    """
    Execute a group of tool calls in parallel.

    Returns list of (tool_name, tool_id, result) tuples.
    """
    tasks = [
        execute_tool_async(tc.name, tc.args, executor)
        for tc in tool_calls
    ]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    output = []
    for tc, result in zip(tool_calls, results):
        if isinstance(result, Exception):
            output.append((tc.name, tc.id, f"[ERROR] {tc.name}: {result}"))
        else:
            tool_name, tool_result = result
            output.append((tool_name, tc.id, tool_result))
    return output


async def execute_tool_calls_parallel(
    tool_calls: list[dict],
    max_workers: int = 4,
) -> list[tuple[str, str, str]]:
    """
    Main entry point: execute tool calls with optimal parallelization.

    Args:
        tool_calls: List of dicts with keys: name, arguments, id
        max_workers: Max concurrent threads

    Returns:
        List of (tool_name, tool_id, result) in original order
    """
    # Convert to ToolCall objects with index for ordering
    indexed_calls = [
        ToolCall(
            name=tc.get("name", tc.get("function", {}).get("name", "")),
            args=tc.get("arguments", tc.get("function", {}).get("arguments", {})),
            id=tc.get("id", f"call_{i}"),
            index=i,
        )
        for i, tc in enumerate(tool_calls)
    ]

    # Detect parallel groups
    groups = detect_parallel_groups(indexed_calls)

    logger.info("Parallel execution: %d groups for %d tools",
                len(groups), len(indexed_calls))

    # Execute groups sequentially, tools within group in parallel
    all_results = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for group in groups:
            if len(group) == 1 and is_stateful(group[0].name):
                # Single stateful tool - run directly
                tc = group[0]
                result = await execute_tool_async(tc.name, tc.args, executor)
                all_results.append((tc.name, tc.id, result[1]))
            else:
                # Parallel group
                group_results = await execute_parallel_group(group, executor)
                all_results.extend(group_results)

    # Sort by original index to maintain order
    all_results.sort(key=lambda x: next(
        tc.index for tc in indexed_calls if tc.id == x[1]
    ))

    return all_results


# Synchronous wrapper for non-async contexts
def execute_tool_calls_parallel_sync(
    tool_calls: list[dict],
    max_workers: int = 4,
) -> list[tuple[str, str, str]]:
    """Synchronous wrapper for parallel tool execution."""
    return asyncio.run(execute_tool_calls_parallel(tool_calls, max_workers))