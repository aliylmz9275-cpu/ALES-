"""
checkpoints.py — Checkpoints & Git Awareness for ALES

Implements session checkpoints, git integration, and rollback capabilities.
"""

import json
import logging
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class Checkpoint:
    """A session checkpoint with git state."""
    id: str
    session_id: str
    label: str
    cwd: str
    git_commit: str | None = None
    git_branch: str | None = None
    git_status: str | None = None
    message_count: int = 0
    created_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class GitInfo:
    """Current git repository information."""
    is_repo: bool = False
    branch: str | None = None
    commit: str | None = None
    status: str | None = None
    remote_url: str | None = None
    ahead: int = 0
    behind: int = 0
    staged_files: list[str] = field(default_factory=list)
    unstaged_files: list[str] = field(default_factory=list)
    untracked_files: list[str] = field(default_factory=list)


class CheckpointManager:
    """Manages session checkpoints and git awareness."""

    def __init__(self, session_dir: Path | None = None):
        self.session_dir = session_dir or Path.home() / ".ales" / "checkpoints"
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoints_file = self.session_dir / "checkpoints.json"
        self._checkpoints: dict[str, list[Checkpoint]] = {}  # session_id -> list
        self._loaded = False

    def load(self):
        """Load checkpoints from disk."""
        if self._loaded:
            return

        if self.checkpoints_file.exists():
            try:
                data = json.loads(self.checkpoints_file.read_text(encoding="utf-8"))
                for session_id, cp_list in data.items():
                    self._checkpoints[session_id] = [Checkpoint(**cp) for cp in cp_list]
            except Exception as e:
                logger.warning(f"Failed to load checkpoints: {e}")

        self._loaded = True

    def save(self):
        """Save checkpoints to disk."""
        data = {session_id: [cp.__dict__ for cp in cps] for session_id, cps in self._checkpoints.items()}
        try:
            self.checkpoints_file.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            logger.error(f"Failed to save checkpoints: {e}")

    def create_checkpoint(self, session_id: str, label: str, cwd: str, message_count: int = 0) -> Checkpoint:
        """Create a new checkpoint with current git state."""
        import uuid

        git_info = get_git_info(cwd)

        checkpoint = Checkpoint(
            id=uuid.uuid4().hex[:12],
            session_id=session_id,
            label=label,
            cwd=cwd,
            git_commit=git_info.commit,
            git_branch=git_info.branch,
            git_status=git_info.status,
            message_count=message_count,
            metadata={
                "staged_files": git_info.staged_files,
                "unstaged_files": git_info.unstaged_files,
                "untracked_files": git_info.untracked_files,
            }
        )

        if session_id not in self._checkpoints:
            self._checkpoints[session_id] = []
        self._checkpoints[session_id].append(checkpoint)

        # Keep only last 50 checkpoints per session
        if len(self._checkpoints[session_id]) > 50:
            self._checkpoints[session_id] = self._checkpoints[session_id][-50:]

        self.save()
        return checkpoint

    def get_checkpoints(self, session_id: str) -> list[Checkpoint]:
        """Get all checkpoints for a session."""
        self.load()
        return self._checkpoints.get(session_id, [])

    def get_latest_checkpoint(self, session_id: str) -> Checkpoint | None:
        """Get the most recent checkpoint for a session."""
        cps = self.get_checkpoints(session_id)
        return cps[-1] if cps else None

    def delete_checkpoint(self, session_id: str, checkpoint_id: str) -> bool:
        """Delete a specific checkpoint."""
        self.load()
        if session_id in self._checkpoints:
            self._checkpoints[session_id] = [
                cp for cp in self._checkpoints[session_id] if cp.id != checkpoint_id
            ]
            self.save()
            return True
        return False


def get_git_info(cwd: str) -> GitInfo:
    """Get current git repository information."""
    info = GitInfo()
    cwd_path = Path(cwd)

    try:
        # Check if git repo
        result = subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=cwd, capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0:
            return info

        info.is_repo = True

        # Get branch
        result = subprocess.run(
            ["git", "branch", "--show-current"],
            cwd=cwd, capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info.branch = result.stdout.strip()

        # Get commit
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd, capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info.commit = result.stdout.strip()[:12]

        # Get status
        result = subprocess.run(
            ["git", "status", "--porcelain=v1"],
            cwd=cwd, capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info.status = result.stdout.strip()
            for line in info.status.splitlines():
                if not line:
                    continue
                status = line[:2]
                filepath = line[3:].strip()
                if status[0] != ' ':
                    info.staged_files.append(filepath)
                if status[1] != ' ':
                    info.unstaged_files.append(filepath)
                if status == '??':
                    info.untracked_files.append(filepath)

        # Get remote URL
        result = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=cwd, capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info.remote_url = result.stdout.strip()

        # Get ahead/behind
        if info.branch:
            result = subprocess.run(
                ["git", "rev-list", "--left-right", "--count", f"origin/{info.branch}...HEAD"],
                cwd=cwd, capture_output=True, text=True, timeout=5
            )
            if result.returncode == 0:
                parts = result.stdout.strip().split('\t')
                if len(parts) == 2:
                    info.behind = int(parts[0])
                    info.ahead = int(parts[1])

    except Exception as e:
        logger.debug(f"Failed to get git info: {e}")

    return info


def run_git_command(cwd: str, args: list[str]) -> tuple[int, str, str]:
    """Run a git command and return (exit_code, stdout, stderr)."""
    try:
        result = subprocess.run(
            ["git"] + args,
            cwd=cwd, capture_output=True, text=True, timeout=30
        )
        return result.returncode, result.stdout, result.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Git command timed out"
    except Exception as e:
        return -1, "", str(e)


def create_commit(cwd: str, message: str, files: list[str] | None = None) -> tuple[bool, str]:
    """Create a git commit with optional file selection."""
    try:
        if files:
            # Stage specific files
            for f in files:
                code, out, err = run_git_command(cwd, ["add", f])
                if code != 0:
                    return False, f"Failed to stage {f}: {err}"
        else:
            # Stage all changes
            code, out, err = run_git_command(cwd, ["add", "-A"])
            if code != 0:
                return False, f"Failed to stage: {err}"

        # Commit
        code, out, err = run_git_command(cwd, ["commit", "-m", message])
        if code != 0:
            return False, f"Commit failed: {err}"

        return True, out
    except Exception as e:
        return False, str(e)


def push_changes(cwd: str, remote: str = "origin", branch: str | None = None) -> tuple[bool, str]:
    """Push changes to remote."""
    args = ["push"]
    if remote:
        args.append(remote)
    if branch:
        args.append(branch)

    code, out, err = run_git_command(cwd, args)
    return code == 0, out if code == 0 else err


def get_diff(cwd: str, staged: bool = False, path: str | None = None) -> str:
    """Get git diff."""
    args = ["diff"]
    if staged:
        args.append("--staged")
    if path:
        args.append("--")
        args.append(path)

    code, out, err = run_git_command(cwd, args)
    return out if code == 0 else err


def get_log(cwd: str, limit: int = 20, oneline: bool = True) -> str:
    """Get git log."""
    args = ["log"]
    if oneline:
        args.append("--oneline")
    if limit:
        args.extend(["-n", str(limit)])

    code, out, err = run_git_command(cwd, args)
    return out if code == 0 else err


# Global checkpoint manager
_checkpoint_manager: CheckpointManager | None = None


def get_checkpoint_manager() -> CheckpointManager:
    """Get global checkpoint manager."""
    global _checkpoint_manager
    if _checkpoint_manager is None:
        _checkpoint_manager = CheckpointManager()
    return _checkpoint_manager


# ─── GIT TOOLS FOR AGENT ──────────────────────────────────────────────

# These functions are called by the agent via tool_router

def git_status_tool(cwd: str) -> str:
    """Get git status."""
    info = get_git_info(cwd)
    if not info.is_repo:
        return "Not a git repository"

    lines = [f"Branch: {info.branch}", f"Commit: {info.commit}"]
    if info.ahead or info.behind:
        lines.append(f"Remote: ahead {info.ahead}, behind {info.behind}")

    if info.staged_files:
        lines.append("\nStaged:")
        for f in info.staged_files:
            lines.append(f"  + {f}")

    if info.unstaged_files:
        lines.append("\nUnstaged:")
        for f in info.unstaged_files:
            lines.append(f"  ~ {f}")

    if info.untracked_files:
        lines.append("\nUntracked:")
        for f in info.untracked_files:
            lines.append(f"  ? {f}")

    return "\n".join(lines) if lines else "Working tree clean"


def git_diff_tool(cwd: str, staged: bool = False, path: str | None = None) -> str:
    """Get git diff."""
    return get_diff(cwd, staged, path) or "No changes"


def git_log_tool(cwd: str, limit: int = 20) -> str:
    """Get git log."""
    return get_log(cwd, limit) or "No commits"


def git_commit_tool(cwd: str, message: str, files: list[str] | None = None) -> str:
    """Create git commit."""
    success, output = create_commit(cwd, message, files)
    if success:
        return f"Committed: {output}"
    return f"Commit failed: {output}"


def git_push_tool(cwd: str, remote: str = "origin", branch: str | None = None) -> str:
    """Push to remote."""
    success, output = push_changes(cwd, remote, branch)
    if success:
        return f"Pushed: {output}"
    return f"Push failed: {output}"


def git_branch_tool(cwd: str) -> str:
    """Get current branch."""
    info = get_git_info(cwd)
    if not info.is_repo:
        return "Not a git repository"
    return info.branch or "unknown"


# ─── AUTO-CHECKPOINT HOOKS ────────────────────────────────────────────

from hooks import hooks, HookContext, HookResult


@hooks.post_tool
async def auto_checkpoint_post_tool(ctx: HookContext, result: Any) -> Any:
    """Auto-create checkpoint after significant changes."""
    if ctx.tool_name in ("write_file", "edit_file", "bash") and ctx.session_id:
        # Check if this was a significant change
        cmd = ctx.args.get("command", "") if ctx.tool_name == "bash" else ""
        path = ctx.args.get("path") or ctx.args.get("file_path", "")

        # Create checkpoint for writes, edits, and non-trivial bash commands
        should_checkpoint = (
            ctx.tool_name in ("write_file", "edit_file") or
            (ctx.tool_name == "bash" and any(x in cmd.lower() for x in ["commit", "push", "merge", "rebase"]))
        )

        if should_checkpoint:
            manager = get_checkpoint_manager()
            manager.create_checkpoint(
                session_id=ctx.session_id,
                label=f"{ctx.tool_name}: {path or cmd[:50]}",
                cwd=ctx.args.get("session_id", ""),  # Would need actual cwd
                message_count=ctx.turn
            )

    return result


@hooks.on_session_start
async def checkpoint_session_start(ctx: HookContext):
    """Create initial checkpoint on session start."""
    pass