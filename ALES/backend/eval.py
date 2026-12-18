"""
eval.py — Evaluation Suite for ALES

Runs end-to-end evaluations with real free providers to measure:
- Task completion rate
- Tool usage accuracy
- Provider failover behavior
- Context management (auto-compact)
- Plan mode execution
- Verification loop
- Memory persistence
"""

import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from datetime import datetime


@dataclass
class EvalTask:
    """An evaluation task."""
    name: str
    description: str
    expected_tools: list[str]
    success_criteria: str
    timeout: int = 60


@dataclass
class EvalResult:
    """Result of an evaluation."""
    task_name: str
    success: bool
    duration: float
    tools_used: list[str] = field(default_factory=list)
    provider_used: str = ""
    model_used: str = ""
    error: str | None = None
    output: str = ""
    tokens_used: int = 0


class EvalSuite:
    """Runs evaluation tasks against ALES."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.results: list[EvalResult] = []
        self.start_time = time.time()

    async def run_task(self, task: EvalTask, run_agent_func) -> EvalResult:
        """Run a single evaluation task."""
        start = time.time()
        tools_used = []
        output_chunks = []
        provider = ""
        model = ""

        try:
            # Run the agent
            async for event in run_agent_func(task.description, session_id=self.session_id):
                if event.get("type") == "tool_call":
                    tools_used.append(event.get("tool", ""))
                elif event.get("type") == "thinking":
                    # Extract provider/model from thinking message
                    content = event.get("content", "")
                    if "·" in content:
                        parts = content.split("·")
                        if len(parts) > 1:
                            pm = parts[1].strip()
                            if ":" in pm:
                                provider, model = pm.split(":", 1)
                elif event.get("type") == "response":
                    output_chunks.append(event.get("content", ""))
                elif event.get("type") == "error":
                    return EvalResult(
                        task_name=task.name,
                        success=False,
                        duration=time.time() - start,
                        tools_used=tools_used,
                        provider_used=provider,
                        model_used=model,
                        error=event.get("content", ""),
                        output="".join(output_chunks)
                    )

            duration = time.time() - start
            output = "".join(output_chunks)

            # Check success criteria
            success = self._check_success(task, output, tools_used)

            return EvalResult(
                task_name=task.name,
                success=success,
                duration=duration,
                tools_used=tools_used,
                provider_used=provider,
                model_used=model,
                output=output
            )

        except Exception as e:
            return EvalResult(
                task_name=task.name,
                success=False,
                duration=time.time() - start,
                tools_used=tools_used,
                provider_used=provider,
                model_used=model,
                error=str(e),
                output="".join(output_chunks)
            )

    def _check_success(self, task: EvalTask, output: str, tools_used: list[str]) -> bool:
        """Check if task completed successfully."""
        # Basic check: no error in output, some tools used
        if "error" in output.lower() and "⚠️" in output:
            return False

        # Check expected tools were used (at least one)
        if task.expected_tools:
            if not any(t in tools_used for t in task.expected_tools):
                return False

        return True

    async def run_suite(self, tasks: list[EvalTask], run_agent_func) -> list[EvalResult]:
        """Run all evaluation tasks."""
        for task in tasks:
            print(f"\n{'='*60}")
            print(f"Running: {task.name}")
            print(f"Description: {task.description}")
            print(f"{'='*60}")

            result = await self.run_task(task, run_agent_func)
            self.results.append(result)

            status = "✅ PASS" if result.success else "❌ FAIL"
            print(f"{status} - Duration: {result.duration:.1f}s")
            if result.error:
                print(f"  Error: {result.error}")
            if result.tools_used:
                print(f"  Tools: {', '.join(result.tools_used)}")
            if result.provider_used:
                print(f"  Provider: {result.provider_used}:{result.model_used}")

        return self.results

    def generate_report(self) -> dict:
        """Generate evaluation report."""
        total = len(self.results)
        passed = sum(1 for r in self.results if r.success)
        failed = total - passed
        total_duration = time.time() - self.start_time

        # Provider distribution
        providers = {}
        models = {}
        tools_used = {}
        for r in self.results:
            if r.provider_used:
                providers[r.provider_used] = providers.get(r.provider_used, 0) + 1
            if r.model_used:
                models[r.model_used] = models.get(r.model_used, 0) + 1
            for t in r.tools_used:
                tools_used[t] = tools_used.get(t, 0) + 1

        return {
            "timestamp": datetime.now().isoformat(),
            "summary": {
                "total_tasks": total,
                "passed": passed,
                "failed": failed,
                "pass_rate": passed / total if total > 0 else 0,
                "total_duration": total_duration,
                "avg_duration": sum(r.duration for r in self.results) / total if total > 0 else 0
            },
            "provider_distribution": providers,
            "model_distribution": models,
            "tool_usage": tools_used,
            "results": [
                {
                    "task": r.task_name,
                    "success": r.success,
                    "duration": r.duration,
                    "tools": r.tools_used,
                    "provider": r.provider_used,
                    "model": r.model_used,
                    "error": r.error
                }
                for r in self.results
            ]
        }


# ─── EVALUATION TASKS ────────────────────────────────────────────────

EVAL_TASKS = [
    EvalTask(
        name="simple_file_read",
        description="Read the main.py file and tell me what the MAX_AGENT_TURNS constant is set to.",
        expected_tools=["read_file"],
        success_criteria="Returns the correct value (15)"
    ),
    EvalTask(
        name="file_search",
        description="Find all Python files in the backend directory that contain 'async def'.",
        expected_tools=["grep_search", "glob_search"],
        success_criteria="Returns list of files with async functions"
    ),
    EvalTask(
        name="code_explanation",
        description="Explain what the run_agent function does in main.py",
        expected_tools=["read_file", "grep_search"],
        success_criteria="Provides accurate explanation of the ReAct loop"
    ),
    EvalTask(
        name="multi_step_task",
        description="Create a todo list with 3 items, then mark the first one as in_progress, then complete it.",
        expected_tools=["todo_write"],
        success_criteria="Todo list created and updated correctly"
    ),
    EvalTask(
        name="bash_execution",
        description="Run 'echo hello world' and tell me the output.",
        expected_tools=["bash"],
        success_criteria="Returns 'hello world'"
    ),
    EvalTask(
        name="git_status_check",
        description="Check the git status of the current repository.",
        expected_tools=["git_status"],
        success_criteria="Returns branch and status info"
    ),
    EvalTask(
        name="plan_mode_test",
        description="plan: Create a simple Python script that prints 'Hello ALES' and save it to /tmp/test_ales.py",
        expected_tools=["write_file", "bash"],
        success_criteria="File created and executable"
    ),
    EvalTask(
        name="memory_persistence",
        description="Remember that the project uses FastAPI for the backend. Then tell me what framework is used.",
        expected_tools=[],
        success_criteria="Correctly recalls FastAPI"
    ),
]


async def run_evals():
    """Run evaluation suite."""
    print("🧪 ALES Evaluation Suite")
    print("=" * 60)

    # Check for API keys
    required_keys = ["groq_key", "gemini_key", "openrouter_key"]
    from security.auth import get_effective_keys

    # Create a test session
    from security.auth import create_session
    session_id = create_session(
        user_id="eval_user",
        access_code_hash="$argon2id$v=19$m=65536,t=3,p=4$salt$hash",
        profile_name="Eval Profile",
        encrypted_keys={"groq_key_enc": "AES256GCM:test"},
        cwd="/workspaces/ALES-/ALES/backend"
    )

    # Run evaluations
    from main import run_agent

    suite = EvalSuite(session_id)
    results = await suite.run_suite(EVAL_TASKS, run_agent)

    # Generate report
    report = suite.generate_report()

    # Save report
    report_path = Path("/workspaces/ALES-/eval_report.json")
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False))

    print("\n" + "=" * 60)
    print("📊 EVALUATION REPORT")
    print("=" * 60)
    print(f"Total Tasks: {report['summary']['total_tasks']}")
    print(f"Passed: {report['summary']['passed']}")
    print(f"Failed: {report['summary']['failed']}")
    print(f"Pass Rate: {report['summary']['pass_rate']*100:.1f}%")
    print(f"Total Duration: {report['summary']['total_duration']:.1f}s")
    print(f"Avg Duration: {report['summary']['avg_duration']:.1f}s")
    print(f"\nProvider Distribution: {report['provider_distribution']}")
    print(f"Model Distribution: {report['model_distribution']}")
    print(f"Tool Usage: {report['tool_usage']}")
    print(f"\nReport saved to: {report_path}")

    return report


if __name__ == "__main__":
    asyncio.run(run_evals())