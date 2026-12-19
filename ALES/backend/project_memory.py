from __future__ import annotations
"""
project_memory.py — Project Memory & Skills System for ALES

Implements persistent project memory (CLAUDE.md equivalent), skills system,
and long-term memory across sessions.
"""

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from collections import defaultdict

logger = logging.getLogger(__name__)


@dataclass
class Skill:
    """A reusable skill/agent definition."""
    name: str
    description: str
    prompt: str
    tools: list[str] = field(default_factory=list)  # Tools this skill can use
    model_preference: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)


@dataclass
class MemoryEntry:
    """A single memory entry."""
    key: str
    value: Any
    category: str = "general"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    access_count: int = 0
    tags: list[str] = field(default_factory=list)


class ProjectMemory:
    """
    Manages project-level memory (like CLAUDE.md) and skills.
    Stores in .ales/memory/ directory within project.
    """

    def __init__(self, project_root: str | None = None):
        self.project_root = Path(project_root) if project_root else Path.cwd()
        self.memory_dir = self.project_root / ".ales" / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True)

        self.memory_file = self.memory_dir / "memory.json"
        self.skills_file = self.memory_dir / "skills.json"
        self.md_file = self.project_root / "CLAUDE.md"

        self._memory: dict[str, MemoryEntry] = {}
        self._skills: dict[str, Skill] = {}
        self._loaded = False

    def load(self):
        """Load memory and skills from disk."""
        if self._loaded:
            return

        # Load memory
        if self.memory_file.exists():
            try:
                data = json.loads(self.memory_file.read_text(encoding="utf-8"))
                for key, entry_data in data.items():
                    self._memory[key] = MemoryEntry(**entry_data)
            except Exception as e:
                logger.warning(f"Failed to load memory: {e}")

        # Load skills
        if self.skills_file.exists():
            try:
                data = json.loads(self.skills_file.read_text(encoding="utf-8"))
                for name, skill_data in data.items():
                    self._skills[name] = Skill(**skill_data)
            except Exception as e:
                logger.warning(f"Failed to load skills: {e}")

        # Load built-in skills
        self._load_builtin_skills()

        self._loaded = True

    def _load_builtin_skills(self):
        """Load built-in skills."""
        builtin_skills = {
            "code_review": Skill(
                name="code_review",
                description="Review code for bugs, style, and best practices",
                prompt="You are a code reviewer. Analyze the code for:\n1. Bugs and logic errors\n2. Security vulnerabilities\n3. Performance issues\n4. Code style and readability\n5. Test coverage\nProvide specific, actionable feedback.",
                tools=["read_file", "grep_search", "glob_search"],
                model_preference="heavy"
            ),
            "refactor": Skill(
                name="refactor",
                description="Refactor code for clarity and maintainability",
                prompt="You are a refactoring expert. Improve the code by:\n1. Extracting methods/functions\n2. Removing duplication\n3. Improving naming\n4. Simplifying complex logic\n5. Adding type hints\nPreserve all functionality.",
                tools=["read_file", "write_file", "edit_file", "grep_search"],
                model_preference="auto"
            ),
            "test_writer": Skill(
                name="test_writer",
                description="Write comprehensive tests for code",
                prompt="You are a test engineer. Write tests that:\n1. Cover happy paths and edge cases\n2. Use appropriate test framework (pytest, jest, etc.)\n3. Include setup/teardown\n4. Mock external dependencies\n5. Follow AAA pattern (Arrange, Act, Assert)",
                tools=["read_file", "write_file", "edit_file", "glob_search", "bash"],
                model_preference="auto"
            ),
            "debugger": Skill(
                name="debugger",
                description="Debug failing code and tests",
                prompt="You are a debugging expert. Systematically:\n1. Reproduce the issue\n2. Add logging/prints\n3. Narrow down root cause\n4. Fix the bug\n5. Verify fix with tests\n6. Ensure no regressions",
                tools=["read_file", "write_file", "edit_file", "bash", "grep_search", "task"],
                model_preference="heavy"
            ),
            "documenter": Skill(
                name="documenter",
                description="Write and update documentation",
                prompt="You are a technical writer. Create documentation that:\n1. Explains purpose and usage\n2. Includes examples\n3. Documents API/parameters\n4. Has clear structure\n5. Stays up to date with code",
                tools=["read_file", "write_file", "edit_file", "glob_search"],
                model_preference="auto"
            ),
            "architect": Skill(
                name="architect",
                description="Design system architecture and make high-level decisions",
                prompt="You are a software architect. Analyze and design:\n1. System boundaries and interfaces\n2. Data flow and storage\n3. Scalability and performance\n4. Security considerations\n5. Technology choices\nProvide diagrams (mermaid) and decision records (ADR).",
                tools=["read_file", "write_file", "glob_search", "web_search"],
                model_preference="heavy"
            ),
        }

        for name, skill in builtin_skills.items():
            if name not in self._skills:
                self._skills[name] = skill

    def save(self):
        """Save memory and skills to disk."""
        # Save memory
        memory_data = {key: {
            "key": entry.key,
            "value": entry.value,
            "category": entry.category,
            "created_at": entry.created_at,
            "updated_at": entry.updated_at,
            "access_count": entry.access_count,
            "tags": entry.tags,
        } for key, entry in self._memory.items()}

        try:
            self.memory_file.write_text(json.dumps(memory_data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save memory: {e}")

        # Save skills (user-defined only, not built-in)
        user_skills = {name: {
            "name": skill.name,
            "description": skill.description,
            "prompt": skill.prompt,
            "tools": skill.tools,
            "model_preference": skill.model_preference,
            "parameters": skill.parameters,
        } for name, skill in self._skills.items() if name not in [
            "code_review", "refactor", "test_writer", "debugger", "documenter", "architect"
        ]}

        try:
            self.skills_file.write_text(json.dumps(user_skills, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save skills: {e}")

    # ─── MEMORY OPERATIONS ────────────────────────────────────────────

    def set(self, key: str, value: Any, category: str = "general", tags: list[str] = None):
        """Set a memory value."""
        self.load()
        if key in self._memory:
            entry = self._memory[key]
            entry.value = value
            entry.updated_at = time.time()
            if tags:
                entry.tags = tags
        else:
            entry = MemoryEntry(key=key, value=value, category=category, tags=tags or [])
            self._memory[key] = entry
        self.save()

    def get(self, key: str, default: Any = None) -> Any:
        """Get a memory value."""
        self.load()
        entry = self._memory.get(key)
        if entry:
            entry.access_count += 1
            return entry.value
        return default

    def delete(self, key: str) -> bool:
        """Delete a memory entry."""
        self.load()
        if key in self._memory:
            del self._memory[key]
            self.save()
            return True
        return False

    def list(self, category: str | None = None) -> list[MemoryEntry]:
        """List memory entries."""
        self.load()
        entries = list(self._memory.values())
        if category:
            entries = [e for e in entries if e.category == category]
        return sorted(entries, key=lambda e: e.updated_at, reverse=True)

    def search(self, query: str, limit: int = 10) -> list[MemoryEntry]:
        """Search memory by key, value, or tags."""
        self.load()
        query_lower = query.lower()
        results = []
        for entry in self._memory.values():
            score = 0
            if query_lower in entry.key.lower():
                score += 3
            if query_lower in str(entry.value).lower():
                score += 2
            if any(query_lower in tag.lower() for tag in entry.tags):
                score += 1
            if score > 0:
                results.append((score, entry))
        results.sort(key=lambda x: x[0], reverse=True)
        return [entry for score, entry in results[:limit]]

    # ─── SKILLS OPERATIONS ────────────────────────────────────────────

    def get_skill(self, name: str) -> Skill | None:
        """Get a skill by name."""
        self.load()
        return self._skills.get(name)

    def list_skills(self) -> list[Skill]:
        """List all available skills."""
        self.load()
        return list(self._skills.values())

    def add_skill(self, skill: Skill):
        """Add a custom skill."""
        self.load()
        self._skills[skill.name] = skill
        self.save()

    def remove_skill(self, name: str) -> bool:
        """Remove a custom skill (not built-in)."""
        self.load()
        if name in self._skills and name not in ["code_review", "refactor", "test_writer", "debugger", "documenter", "architect"]:
            del self._skills[name]
            self.save()
            return True
        return False

    # ─── CLAUDE.MD INTEGRATION ────────────────────────────────────────

    def load_claude_md(self) -> str:
        """Load CLAUDE.md content."""
        if self.md_file.exists():
            try:
                return self.md_file.read_text(encoding="utf-8")
            except Exception as e:
                logger.warning(f"Failed to read CLAUDE.md: {e}")
        return ""

    def save_claude_md(self, content: str):
        """Save CLAUDE.md content."""
        try:
            self.md_file.write_text(content, encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save CLAUDE.md: {e}")

    def get_context_for_agent(self) -> str:
        """Get combined context for agent (CLAUDE.md + memory + skills summary)."""
        self.load()

        parts = []

        # CLAUDE.md
        md_content = self.load_claude_md()
        if md_content:
            parts.append("=== PROJECT INSTRUCTIONS (CLAUDE.md) ===")
            parts.append(md_content)
            parts.append("")

        # Relevant memory
        memory_entries = self.list()[:20]  # Top 20 recent
        if memory_entries:
            parts.append("=== PROJECT MEMORY ===")
            for entry in memory_entries:
                parts.append(f"[{entry.category}] {entry.key}: {entry.value}")
            parts.append("")

        # Available skills
        skills = self.list_skills()
        if skills:
            parts.append("=== AVAILABLE SKILLS ===")
            for skill in skills:
                parts.append(f"- {skill.name}: {skill.description}")
            parts.append("")

        return "\n".join(parts)


# Global project memory instance (initialized per session)
_project_memory: ProjectMemory | None = None


def get_project_memory(project_root: str | None = None) -> ProjectMemory:
    """Get or create global project memory instance."""
    global _project_memory
    if _project_memory is None or (project_root and _project_memory.project_root != Path(project_root)):
        _project_memory = ProjectMemory(project_root)
    return _project_memory


def reset_project_memory():
    """Reset global project memory (for testing)."""
    global _project_memory
    _project_memory = None


# ─── HOOKS FOR MEMORY ─────────────────────────────────────────────────

from hooks import hooks, HookContext, HookResult


@hooks.post_turn
async def memory_post_turn(ctx: HookContext, messages: list, result: Any):
    """Auto-extract memory from conversation."""
    # This would analyze the conversation and extract key facts
    # For now, just a placeholder
    pass


@hooks.on_session_start
async def memory_session_start(ctx: HookContext):
    """Load project memory on session start."""
    # The session should have cwd info
    pass


def extract_memory_from_response(response: str, session_id: str) -> list[MemoryEntry]:
    """Extract memory entries from agent response using patterns."""
    # Look for patterns like "REMEMBER: key = value" or similar
    memory_pattern = re.compile(r'REMEMBER:\s*(\w+)\s*=\s*(.+)', re.IGNORECASE)
    entries = []

    for match in memory_pattern.finditer(response):
        key = match.group(1).strip()
        value = match.group(2).strip()
        entry = MemoryEntry(key=key, value=value, category="extracted", tags=["auto"])
        entries.append(entry)

    return entries