"""
permissions.py — Robust shell command permission checking.

Parses shell commands with shlex, splits on shell operators (; && || | &),
classifies EVERY segment with default-deny policy.
"""

import os
import re
import shlex
from pathlib import Path
from typing import Any


def _load_permissions_file() -> dict:
    """Load permissions from JSON file."""
    perms_file = Path(__file__).parent.parent / "permissions.json"
    try:
        import json
        return json.loads(perms_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"destructive_patterns": [], "always_allow": []}


# Cache for permissions
_permissions_cache: dict | None = None


def _get_permissions() -> dict:
    """Get permissions with caching."""
    global _permissions_cache
    if _permissions_cache is None:
        _permissions_cache = _load_permissions_file()
    return _permissions_cache


def reload_permissions():
    """Force reload permissions from file."""
    global _permissions_cache
    _permissions_cache = None
    _get_permissions()


class CommandSegment:
    """Represents a single command segment after shell parsing."""

    def __init__(self, command: str, args: list[str], original: str):
        self.command = command  # The base command (e.g., "ls", "rm")
        self.args = args        # Full argument list including command
        self.original = original  # Original text of this segment

    def is_destructive(self) -> bool:
        """Check if this segment is destructive using deny-first policy."""
        perms = _get_permissions()
        cmd_lower = self.command.lower()

        # Check always_allow list first (exact match on command)
        for safe in perms.get("always_allow", []):
            safe_parts = shlex.split(safe, posix=(os.name != "nt"))
            if safe_parts and safe_parts[0].lower() == cmd_lower:
                # Additional check: if safe command has args, require args match
                if len(safe_parts) == 1 or self.args[1:] == safe_parts[1:]:
                    return False

        # Check destructive_patterns (substring match on full command)
        full_cmd = " ".join(self.args).lower()
        for pattern in perms.get("destructive_patterns", []):
            if pattern.lower() in full_cmd:
                return True

        # Check destructive command list (hardcoded dangerous commands)
        destructive_commands = {
            "rm", "rmdir", "del", "format", "fdisk", "parted", "mkfs",
            "dd", "shutdown", "reboot", "halt", "poweroff", "taskkill",
            "kill", "killall", "pkill", "chmod", "chown", "chgrp",
            "mount", "umount", "dd", "fdisk", "parted", "mkfs",
            "mv", "cp", "cpio", "tar", "gzip", "gunzip", "bzip2",
            "xz", "unxz", "lzma", "unlzma", "zip", "unzip",
            "git", "pip", "npm", "yarn", "pnpm", "cargo", "go",
            "apt", "apt-get", "yum", "dnf", "pacman", "brew",
            "systemctl", "service", "initctl", "update-rc.d",
            "crontab", "at", "batch", "systemd-run",
            "docker", "podman", "kubectl", "helm", "terraform",
            "ansible", "puppet", "chef", "salt",
            "ssh", "scp", "rsync", "sftp", "ftp", "wget", "curl",
            "nc", "netcat", "socat", "nmap", "tcpdump", "wireshark",
            "chroot", "pivot_root", "switch_root", "kexec",
            "insmod", "rmmod", "modprobe", "depmod",
            "iptables", "ip6tables", "nft", "ufw", "firewall-cmd",
            "passwd", "usermod", "useradd", "userdel", "groupadd",
            "visudo", "vipw", "vigr", "newusers", "chpasswd",
        }

        if cmd_lower in destructive_commands:
            return True

        # Default deny: any command not explicitly allowed is suspicious
        return True

    def is_workspace_confined(self, workspace_root: Path) -> bool:
        """Check if this segment stays within workspace."""
        # Check for absolute paths outside workspace
        for arg in self.args[1:]:
            if arg.startswith("/") or (len(arg) > 1 and arg[1] == ":"):  # Unix abs or Windows abs
                try:
                    p = Path(arg).resolve()
                    p.relative_to(workspace_root)
                except (ValueError, OSError):
                    return False
            # Check for path traversal
            if ".." in arg:
                try:
                    p = (workspace_root / arg).resolve()
                    p.relative_to(workspace_root)
                except (ValueError, OSError):
                    return False
        return True


def split_shell_command(command: str) -> list[str]:
    """
    Split a shell command into segments on shell operators.

    Handles: ; && || | & newline ( ) $() ``
    """
    # First, handle command substitution and subshells by masking them
    # We'll replace them with placeholders
    masked = command
    placeholders = []

    # Handle $() and ``
    def replace_subst(match):
        placeholders.append(match.group(0))
        return f"__SUBSHELL_{len(placeholders)-1}__"

    masked = re.sub(r'\$\([^)]*\)', replace_subst, masked)
    masked = re.sub(r'`[^`]*`', replace_subst, masked)

    # Handle parentheses (subshells)
    def replace_paren(match):
        placeholders.append(match.group(0))
        return f"__SUBSHELL_{len(placeholders)-1}__"

    # Simple paren handling (not nested)
    masked = re.sub(r'\([^()]*\)', replace_paren, masked)

    # Split on shell operators: ; && || | & newline
    # Use regex to split while keeping delimiters
    segments = re.split(r'(\s*;\s*|\s*&&\s*|\s*\|\|\s*|\s*\|\s*|\s*&\s*|\n)', masked)

    # Reconstruct: keep operators with preceding command or as separate
    result = []
    current = ""
    for seg in segments:
        if re.match(r'^\s*[;&|]\s*$', seg):
            if current.strip():
                result.append(current.strip())
            current = ""
        else:
            current += seg
    if current.strip():
        result.append(current.strip())

    # Restore placeholders
    final_segments = []
    for seg in result:
        for i, ph in enumerate(placeholders):
            seg = seg.replace(f"__SUBSHELL_{i}__", ph)
        final_segments.append(seg)

    return [s for s in final_segments if s.strip()]


def parse_command_segment(segment: str) -> CommandSegment:
    """Parse a single command segment into command + args using shlex."""
    try:
        args = shlex.split(segment, posix=(os.name != "nt"))
    except ValueError:
        # If shlex fails, treat as single command
        args = [segment.strip()]

    if not args:
        args = [""]

    return CommandSegment(args[0], args, segment)


def check_command_permission(command: str, session_id: str | None = None) -> tuple[bool, str]:
    """
    Check if a command is allowed.

    Returns: (allowed, reason)
    - allowed: True if all segments are allowed
    - reason: explanation if denied
    """
    from security.auth import get_user_cwd

    workspace_root = Path(get_user_cwd(session_id) or os.getcwd()).resolve()

    # Split command into segments
    segments_text = split_shell_command(command)

    if not segments_text:
        return False, "Empty command"

    # Parse and check each segment
    for seg_text in segments_text:
        segment = parse_command_segment(seg_text)

        # Check if destructive
        if segment.is_destructive():
            return False, f"Destructive command segment: {segment.original[:100]}"

        # Check workspace confinement
        if not segment.is_workspace_confined(workspace_root):
            return False, f"Command accesses paths outside workspace: {segment.original[:100]}"

    return True, "Allowed"


def check_file_write_permission(path: str, session_id: str | None = None) -> tuple[bool, str]:
    """Check if writing to a path is allowed (within workspace)."""
    from security.auth import get_user_cwd

    workspace_root = Path(get_user_cwd(session_id) or os.getcwd()).resolve()

    try:
        p = Path(os.path.expandvars(os.path.expanduser(path)))
        if not p.is_absolute():
            p = (workspace_root / p).resolve()
        else:
            p = p.resolve()

        p.relative_to(workspace_root)
        return True, "Allowed"
    except (ValueError, OSError):
        return False, f"Path '{path}' is outside workspace: {workspace_root}"


def check_subagent_permission(tool_name: str) -> tuple[bool, str]:
    """Check if sub-agent tool is allowed."""
    # Sub-agents can only use file/search tools, not task/todo_write/bash
    allowed_subagent_tools = {
        "read_file", "write_file", "edit_file", "grep_search", "glob_search",
        "git_status", "git_diff", "git_log", "git_branch",
        "web_search", "web_fetch",
    }

    if tool_name in allowed_subagent_tools:
        return True, "Allowed"

    return False, f"Sub-agent cannot use tool: {tool_name}"


# For backward compatibility
def is_destructive(command: str) -> bool:
    """Legacy function - checks if any segment is destructive."""
    allowed, _ = check_command_permission(command)
    return not allowed
