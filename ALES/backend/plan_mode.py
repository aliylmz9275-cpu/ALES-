"""
plan_mode.py — Plan Mode for ALES

Implements structured planning before execution, similar to Claude Code's plan mode.
Agent creates a plan, presents it to user, gets approval, then executes.
"""

import json
import asyncio
from dataclasses import dataclass, field
from typing import Any
from enum import Enum

from hooks import hooks, HookContext, HookResult


class PlanStatus(Enum):
    """Plan execution status."""
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTING = "executing"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class PlanStep:
    """A single step in the plan."""
    id: str
    description: str
    tool: str | None = None
    args: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    status: str = "pending"
    result: str | None = None
    error: str | None = None


@dataclass
class Plan:
    """Execution plan with multiple steps."""
    id: str
    goal: str
    steps: list[PlanStep] = field(default_factory=list)
    status: PlanStatus = PlanStatus.PENDING
    current_step: int = 0
    created_at: float = 0
    updated_at: float = 0


class PlanManager:
    """Manages plan creation, approval, and execution."""

    def __init__(self):
        self.plans: dict[str, Plan] = {}
        self._current_plan: Plan | None = None

    def create_plan(self, goal: str, steps: list[dict] | None = None) -> Plan:
        """Create a new plan from goal and optional steps."""
        import time
        import uuid

        plan_id = uuid.uuid4().hex[:12]
        plan = Plan(
            id=plan_id,
            goal=goal,
            created_at=time.time(),
            updated_at=time.time()
        )

        if steps:
            for i, step_data in enumerate(steps):
                step = PlanStep(
                    id=f"step_{i+1}",
                    description=step_data.get("description", ""),
                    tool=step_data.get("tool"),
                    args=step_data.get("args", {}),
                    depends_on=step_data.get("depends_on", [])
                )
                plan.steps.append(step)

        self.plans[plan_id] = plan
        return plan

    def get_plan(self, plan_id: str) -> Plan | None:
        """Get plan by ID."""
        return self.plans.get(plan_id)

    def get_current_plan(self) -> Plan | None:
        """Get currently executing plan."""
        return self._current_plan

    def set_current_plan(self, plan: Plan | None):
        """Set current plan."""
        self._current_plan = plan
        if plan:
            plan.status = PlanStatus.EXECUTING

    async def execute_plan(self, plan: Plan, session_id: str, run_agent_func) -> list[dict]:
        """Execute a plan step by step."""
        self._current_plan = plan
        plan.status = PlanStatus.EXECUTING
        results = []

        for i, step in enumerate(plan.steps):
            plan.current_step = i
            plan.updated_at = time.time()

            # Check dependencies
            for dep_id in step.depends_on:
                dep_step = next((s for s in plan.steps if s.id == dep_id), None)
                if dep_step and dep_step.status != "completed":
                    step.status = "failed"
                    step.error = f"Dependency {dep_id} not completed"
                    results.append({
                        "step": step.id,
                        "status": "failed",
                        "error": step.error
                    })
                    continue

            step.status = "executing"

            # Execute the step
            try:
                if step.tool:
                    # Execute tool directly
                    from tool_router import execute_tool
                    from concurrent.futures import ThreadPoolExecutor
                    EXECUTOR = ThreadPoolExecutor(max_workers=4)

                    raw_out = await asyncio.get_event_loop().run_in_executor(
                        EXECUTOR, execute_tool, step.tool, step.args
                    )
                    step.result = raw_out
                    step.status = "completed"
                else:
                    # Just a description step
                    step.status = "completed"
                    step.result = "Description step completed"

                results.append({
                    "step": step.id,
                    "status": "completed",
                    "result": step.result[:500] if step.result else None
                })

            except Exception as e:
                step.status = "failed"
                step.error = str(e)
                results.append({
                    "step": step.id,
                    "status": "failed",
                    "error": str(e)
                })

                # Stop on failure
                plan.status = PlanStatus.FAILED
                break

        if plan.status == PlanStatus.EXECUTING:
            plan.status = PlanStatus.COMPLETED

        self._current_plan = None
        return results


# Global plan manager
plan_manager = PlanManager()


# ─── PLAN MODE HOOKS ──────────────────────────────────────────────────

@hooks.pre_turn
async def plan_mode_pre_turn(ctx: HookContext, messages: list) -> list | None:
    """Check if we're in plan mode and handle plan presentation."""
    # This would be triggered when user requests plan mode
    # For now, just pass through
    return messages


@hooks.post_tool
async def plan_mode_post_tool(ctx: HookContext, result: Any) -> Any:
    """Track plan execution progress."""
    if plan_manager._current_plan and plan_manager._current_plan.status == PlanStatus.EXECUTING:
        current_step = plan_manager._current_plan.steps[plan_manager._current_plan.current_step]
        if current_step.tool == ctx.tool_name:
            current_step.result = str(result)[:500]
    return result


async def create_plan_from_goal(goal: str, router, model: str, cwd: str) -> Plan:
    """Use LLM to create a structured plan from a high-level goal."""
    from main import TOOLS
    import json

    system_prompt = (
        "You are a planning agent. Create a detailed execution plan for the given goal. "
        "Output ONLY a JSON object with this structure:\n"
        "{\n"
        '  "steps": [\n'
        '    {"id": "step_1", "description": "...", "tool": "bash|read_file|write_file|edit_file|grep_search|glob_search|task|todo_write|git_status|git_diff|git_log|git_commit|git_push|git_branch|web_search|web_fetch", "args": {}, "depends_on": []}\n'
        "  ]\n"
        "}\n\n"
        "Available tools: " + ", ".join([t["function"]["name"] for t in TOOLS]) + "\n"
        "Rules:\n"
        "1. Break complex goals into small, atomic steps\n"
        "2. Each step should use ONE tool\n"
        "3. Use depends_on for ordering\n"
        "4. Include file paths, commands, search queries in args\n"
        "5. Prefer reading before writing\n"
        "6. Include verification steps (grep_search, bash with test commands)"
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"Goal: {goal}\nWorking directory: {cwd}"}
    ]

    # Get a client from router
    provider, client, model = await router.get_next_available()
    if not client:
        # Fallback: create a simple default plan
        plan = plan_manager.create_plan(goal, [
            {"description": f"Analyze goal: {goal}", "tool": "glob_search", "args": {"pattern": "**/*"}},
        ])
        return plan

    try:
        stream = await client.chat_completions_create(
            model=model,
            messages=messages,
            tools=[],
            tool_choice="none",
            max_tokens=4096,
            temperature=0.1,
            stream=False,
        )

        content = stream.choices[0].message.content or "{}"

        # Try to parse JSON from response
        import re
        json_match = re.search(r'\{.*\}', content, re.DOTALL)
        if json_match:
            plan_data = json.loads(json_match.group())
            steps = plan_data.get("steps", [])
            plan = plan_manager.create_plan(goal, steps)
            return plan
    except Exception as e:
        print(f"Plan creation failed: {e}")

    # Fallback plan
    plan = plan_manager.create_plan(goal, [
        {"description": f"Explore project structure for: {goal}", "tool": "glob_search", "args": {"pattern": "**/*"}},
    ])
    return plan


import time