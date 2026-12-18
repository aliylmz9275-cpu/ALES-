"""
Tests for Phase 3 features: Plan Mode, Verification, Checkpoints, Project Memory, Skills
"""
import asyncio
import json
import os
import tempfile
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from tests.fake_llm import FakeLLM, create_simple_task_fake


class TestPlanMode:
    """Test plan mode functionality."""

    @pytest.fixture
    def mock_router(self):
        from providers.registry import ProviderName
        with patch("main._create_session_router") as mock:
            fake = create_simple_task_fake()
            mock_client = AsyncMock()
            mock_client.chat_completions_create = fake.chat_completions_create_async
            mock_client.is_healthy = True
            mock_client.model = "test-model"
            mock_client.provider = ProviderName.GROQ

            mock.return_value.providers = {"fake": mock_client}
            mock.return_value.get_next_available = AsyncMock(return_value=("fake", mock_client, "test-model"))
            mock.return_value.record_success = lambda x: None
            mock.return_value.record_failure = lambda x: None
            yield mock

    @pytest.fixture
    def mock_tools(self):
        with patch("main.execute_tool") as mock_execute:
            mock_execute.return_value = "Tool executed successfully"
            yield mock_execute

    def test_create_plan_from_goal(self, mock_router):
        """Test plan creation from high-level goal."""
        from plan_mode import create_plan_from_goal, plan_manager

        # Create a fake that returns a plan
        fake = FakeLLM()
        fake.add_response(FakeResponse(
            content='{"steps": [{"id": "step_1", "description": "Explore project", "tool": "glob_search", "args": {"pattern": "**/*"}, "depends_on": []}, {"id": "step_2", "description": "Read main file", "tool": "read_file", "args": {"path": "main.py"}, "depends_on": ["step_1"]}]}'
        ))

        mock_client = AsyncMock()
        mock_client.chat_completions_create = fake.chat_completions_create_async
        mock_client.is_healthy = True
        mock_client.model = "test-model"

        mock_router.return_value.providers = {"fake": mock_client}
        mock_router.return_value.get_next_available = AsyncMock(return_value=("fake", mock_client, "test-model"))

        # Run plan creation
        async def test():
            plan = await create_plan_from_goal("Build a REST API", mock_router.return_value, "test-model", "/tmp")
            assert plan is not None
            assert plan.goal == "Build a REST API"
            assert len(plan.steps) >= 1

        asyncio.run(test())


class TestVerification:
    """Test verification loop."""

    def test_create_default_verifications(self):
        """Test creating default verification checks."""
        from verification import create_default_verifications_for_task

        # File write verification
        checks = create_default_verifications_for_task("file_write", path="/tmp/test.py", expected_content="hello")
        assert len(checks) == 2
        assert checks[0].check_type == "file_exists"
        assert checks[1].check_type == "contains"

        # Bash command verification
        checks = create_default_verifications_for_task("bash_command", command="python test.py")
        assert len(checks) == 1
        assert checks[0].check_type == "command_success"

        # Test run verification
        checks = create_default_verifications_for_task("test_run", test_command="pytest")
        assert len(checks) == 1
        assert checks[0].max_retries == 2

    @pytest.mark.asyncio
    async def test_verification_loop_pass(self):
        """Test verification loop with passing checks."""
        from verification import VerificationLoop, VerificationCheck, VerificationResult

        loop = VerificationLoop()

        # Mock execute_tool that returns success
        def mock_execute(tool, args):
            if tool == "bash":
                return "exit code: 0\nCommand completed successfully"
            return "success"

        checks = [
            VerificationCheck(
                name="test_pass",
                description="Test passes",
                tool="bash",
                args={"command": "pytest"},
                check_type="command_success",
                max_retries=1
            )
        ]

        report = await loop.run_verifications(checks, "test-session", mock_execute)
        assert report.overall == VerificationResult.PASS
        assert report.passed == 1


class TestCheckpoints:
    """Test checkpoint and git awareness."""

    def test_checkpoint_creation(self, tmp_path):
        """Test creating and retrieving checkpoints."""
        from checkpoints import CheckpointManager

        manager = CheckpointManager(tmp_path / "checkpoints")
        cp = manager.create_checkpoint(
            session_id="test-session",
            label="test checkpoint",
            cwd="/tmp",
            message_count=5
        )

        assert cp.session_id == "test-session"
        assert cp.label == "test checkpoint"
        assert cp.cwd == "/tmp"
        assert cp.message_count == 5

        # Retrieve
        cps = manager.get_checkpoints("test-session")
        assert len(cps) == 1
        assert cps[0].id == cp.id

    def test_git_info(self, tmp_path):
        """Test getting git info."""
        from checkpoints import get_git_info

        # Create a git repo
        os.chdir(tmp_path)
        os.system("git init >/dev/null 2>&1")
        os.system("git config user.email 'test@test.com' >/dev/null 2>&1")
        os.system("git config user.name 'Test' >/dev/null 2>&1")

        # Create a file and commit
        (tmp_path / "test.txt").write_text("hello")
        os.system("git add test.txt >/dev/null 2>&1")
        os.system("git commit -m 'initial' >/dev/null 2>&1")

        info = get_git_info(str(tmp_path))
        assert info.is_repo is True
        assert info.branch is not None
        assert info.commit is not None


class TestProjectMemory:
    """Test project memory and skills."""

    def test_memory_operations(self, tmp_path):
        """Test memory set/get/list."""
        from project_memory import ProjectMemory

        memory = ProjectMemory(str(tmp_path))

        # Set memory
        memory.set("key1", "value1", category="test", tags=["tag1"])
        memory.set("key2", {"nested": "value"}, category="config")

        # Get memory
        assert memory.get("key1") == "value1"
        assert memory.get("key2") == {"nested": "value"}
        assert memory.get("nonexistent", "default") == "default"

        # List memory
        entries = memory.list()
        assert len(entries) >= 2

        entries = memory.list(category="test")
        assert len(entries) == 1
        assert entries[0].key == "key1"

        # Search memory
        results = memory.search("value1")
        assert len(results) == 1

    def test_builtin_skills(self, tmp_path):
        """Test built-in skills are loaded."""
        from project_memory import ProjectMemory

        memory = ProjectMemory(str(tmp_path))
        skills = memory.list_skills()

        skill_names = [s.name for s in skills]
        assert "code_review" in skill_names
        assert "refactor" in skill_names
        assert "test_writer" in skill_names
        assert "debugger" in skill_names
        assert "documenter" in skill_names
        assert "architect" in skill_names

    def test_custom_skill(self, tmp_path):
        """Test adding custom skill."""
        from project_memory import ProjectMemory, Skill

        memory = ProjectMemory(str(tmp_path))
        custom = Skill(
            name="my_skill",
            description="Custom skill",
            prompt="Do something custom",
            tools=["read_file", "write_file"]
        )
        memory.add_skill(custom)

        skills = memory.list_skills()
        names = [s.name for s in skills]
        assert "my_skill" in names

        # Remove custom skill
        assert memory.remove_skill("my_skill") is True
        assert "my_skill" not in [s.name for s in memory.list_skills()]

        # Cannot remove built-in
        assert memory.remove_skill("code_review") is False

    def test_claude_md_integration(self, tmp_path):
        """Test CLAUDE.md loading."""
        from project_memory import ProjectMemory

        # Create CLAUDE.md
        (tmp_path / "CLAUDE.md").write_text("# Project Instructions\n\nUse TypeScript.\n")

        memory = ProjectMemory(str(tmp_path))
        context = memory.get_context_for_agent()

        assert "CLAUDE.md" in context
        assert "TypeScript" in context


class TestHooksIntegration:
    """Test Phase 3 hooks are registered."""

    def test_plan_mode_hooks_registered(self):
        """Test plan mode hooks exist."""
        from hooks import hooks

        # Check that pre_turn hooks include plan mode
        pre_turn_hooks = hooks._pre_turn
        assert len(pre_turn_hooks) > 0

    def test_verification_hooks_registered(self):
        """Test verification hooks exist."""
        from hooks import hooks

        post_tool_hooks = hooks._post_tool
        post_turn_hooks = hooks._post_turn
        assert len(post_tool_hooks) > 0
        assert len(post_turn_hooks) > 0

    def test_memory_hooks_registered(self):
        """Test memory hooks exist."""
        from hooks import hooks

        post_turn_hooks = hooks._post_turn
        session_start_hooks = hooks._on_session_start
        assert len(post_turn_hooks) > 0

    def test_checkpoint_hooks_registered(self):
        """Test checkpoint hooks exist."""
        from hooks import hooks

        post_tool_hooks = hooks._post_tool
        assert len(post_tool_hooks) > 0

    def test_git_awareness_hooks_registered(self):
        """Test git awareness hooks exist."""
        from hooks import hooks

        pre_turn_hooks = hooks._pre_turn
        assert len(pre_turn_hooks) > 0


# Need to import FakeResponse for plan mode test
from tests.fake_llm import FakeResponse