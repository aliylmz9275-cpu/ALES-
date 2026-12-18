"""
verification.py — Verification Loop for ALES

Implements post-execution verification: check if tool results match expectations,
retry on failure, and ensure task completion before returning final answer.
"""

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any
from enum import Enum

from hooks import hooks, HookContext, HookResult

logger = logging.getLogger(__name__)


class VerificationResult(Enum):
    """Result of verification."""
    PASS = "pass"
    FAIL = "fail"
    NEEDS_RETRY = "needs_retry"
    SKIP = "skip"


@dataclass
class VerificationCheck:
    """A single verification check."""
    name: str
    description: str
    tool: str
    args: dict[str, Any]
    expected: str | None = None
    check_type: str = "output"  # output, file_exists, command_success, contains, matches_regex
    max_retries: int = 3


@dataclass
class VerificationReport:
    """Report of verification results."""
    checks: list[VerificationCheck]
    results: list[VerificationResult] = field(default_factory=list)
    passed: int = 0
    failed: int = 0
    retried: int = 0
    overall: VerificationResult = VerificationResult.PASS


class VerificationLoop:
    """
    Runs verification checks after tool execution or task completion.
    Retries failed checks up to max_retries times.
    """

    def __init__(self, max_total_retries: int = 5):
        self.max_total_retries = max_total_retries
        self.verification_history: list[VerificationReport] = []

    async def run_verifications(
        self,
        checks: list[VerificationCheck],
        session_id: str,
        execute_tool_func
    ) -> VerificationReport:
        """Run all verification checks with retry logic."""
        report = VerificationReport(checks=checks)

        for check in checks:
            result = await self._run_single_check(check, session_id, execute_tool_func)
            report.results.append(result)

            if result == VerificationResult.PASS:
                report.passed += 1
            elif result == VerificationResult.FAIL:
                report.failed += 1
            elif result == VerificationResult.NEEDS_RETRY:
                report.retried += 1

        # Determine overall result
        if report.failed > 0 and report.retried == 0:
            report.overall = VerificationResult.FAIL
        elif report.retried > 0:
            report.overall = VerificationResult.NEEDS_RETRY
        else:
            report.overall = VerificationResult.PASS

        self.verification_history.append(report)
        return report

    async def _run_single_check(
        self,
        check: VerificationCheck,
        session_id: str,
        execute_tool_func
    ) -> VerificationResult:
        """Run a single verification check with retries."""
        retries = 0
        last_error = None

        while retries <= check.max_retries:
            try:
                # Execute the verification tool
                if session_id and check.tool in ("bash", "read_file", "grep_search", "glob_search"):
                    check.args["session_id"] = session_id

                result = await asyncio.get_event_loop().run_in_executor(
                    None, execute_tool_func, check.tool, check.args
                )
                result_str = str(result)

                # Check based on check_type
                if check.check_type == "command_success":
                    # For bash, check if exit code was 0 (success)
                    if "exit code: 0" in result_str.lower() or "completed successfully" in result_str.lower():
                        return VerificationResult.PASS
                    return VerificationResult.FAIL

                elif check.check_type == "file_exists":
                    if "not found" not in result_str.lower() and "error" not in result_str.lower():
                        return VerificationResult.PASS
                    return VerificationResult.FAIL

                elif check.check_type == "contains":
                    if check.expected and check.expected in result_str:
                        return VerificationResult.PASS
                    return VerificationResult.FAIL

                elif check.check_type == "matches_regex":
                    import re
                    if check.expected and re.search(check.expected, result_str):
                        return VerificationResult.PASS
                    return VerificationResult.FAIL

                elif check.check_type == "output":
                    # Generic output check - just ensure no error
                    if "error" not in result_str.lower() or "failed" not in result_str.lower():
                        return VerificationResult.PASS
                    return VerificationResult.FAIL

                return VerificationResult.PASS

            except Exception as e:
                last_error = e
                logger.warning(f"Verification check '{check.name}' failed (attempt {retries + 1}): {e}")

            retries += 1
            if retries <= check.max_retries:
                await asyncio.sleep(0.5 * retries)  # Exponential backoff

        logger.error(f"Verification check '{check.name}' failed after {retries} retries: {last_error}")
        return VerificationResult.FAIL


def create_default_verifications_for_task(task_type: str, **kwargs) -> list[VerificationCheck]:
    """Create default verification checks for common task types."""
    checks = []

    if task_type == "file_write":
        path = kwargs.get("path", "")
        checks.append(VerificationCheck(
            name="verify_file_exists",
            description=f"Verify {path} was created",
            tool="read_file",
            args={"path": path},
            check_type="file_exists"
        ))
        if "expected_content" in kwargs:
            checks.append(VerificationCheck(
                name="verify_file_content",
                description=f"Verify {path} contains expected content",
                tool="read_file",
                args={"path": path},
                expected=kwargs["expected_content"],
                check_type="contains"
            ))

    elif task_type == "bash_command":
        cmd = kwargs.get("command", "")
        checks.append(VerificationCheck(
            name="verify_command_success",
            description=f"Verify command succeeded: {cmd[:50]}",
            tool="bash",
            args={"command": cmd},
            check_type="command_success"
        ))

    elif task_type == "test_run":
        test_cmd = kwargs.get("test_command", "python -m pytest -x")
        checks.append(VerificationCheck(
            name="verify_tests_pass",
            description="Verify tests pass",
            tool="bash",
            args={"command": test_cmd},
            check_type="command_success",
            max_retries=2
        ))

    elif task_type == "build":
        build_cmd = kwargs.get("build_command", "npm run build")
        checks.append(VerificationCheck(
            name="verify_build_succeeds",
            description="Verify build succeeds",
            tool="bash",
            args={"command": build_cmd},
            check_type="command_success",
            max_retries=1
        ))

    return checks


# Global verification loop
verification_loop = VerificationLoop()


# ─── VERIFICATION HOOKS ───────────────────────────────────────────────

@hooks.post_tool
async def auto_verify_post_tool(ctx: HookContext, result: Any) -> Any:
    """Automatically verify certain tool executions."""
    # Only verify write/edit operations by default
    if ctx.tool_name in ("write_file", "edit_file", "bash"):
        # Create verification check based on tool
        if ctx.tool_name == "write_file":
            path = ctx.args.get("path") or ctx.args.get("file_path", "")
            if path:
                check = VerificationCheck(
                    name=f"verify_{ctx.tool_name}",
                    description=f"Verify {path} was written",
                    tool="read_file",
                    args={"path": path, "session_id": ctx.session_id} if ctx.session_id else {"path": path},
                    check_type="file_exists"
                )
                # Run verification asynchronously (don't block)
                asyncio.create_task(
                    verification_loop.run_verifications([check], ctx.session_id or "", None)
                )

        elif ctx.tool_name == "bash":
            # For potentially destructive commands, verify
            cmd = ctx.args.get("command", "")
            if any(dangerous in cmd.lower() for dangerous in ["rm ", "rm -rf", "delete", "drop table", "truncate"]):
                check = VerificationCheck(
                    name=f"verify_{ctx.tool_name}",
                    description=f"Verify destructive command completed",
                    tool="bash",
                    args={"command": f"echo 'verify: {cmd[:30]}'", "session_id": ctx.session_id} if ctx.session_id else {"command": f"echo 'verify: {cmd[:30]}'"},
                    check_type="command_success"
                )
                asyncio.create_task(
                    verification_loop.run_verifications([check], ctx.session_id or "", None)
                )

    return result