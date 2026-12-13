"""
tool_router.py — ALES: 8-Primitive Claude Code Engine (Secure Version)

Exactly 8 tools:
1.  bash(command, session_id)              — Stateful terminal, persistent CWD per session
2.  read_file(path, session_id)            — Read file contents (workspace confined)
3.  write_file(path, content, session_id)  — Create or overwrite file (workspace confined)
4.  edit_file(path, old, new, session_id)  — Exact-once search-and-replace (workspace confined)
5.  grep_search(query, session_id)         — Search text in project files (workspace confined)
6.  glob_search(pattern, session_id)       — Find files by glob pattern (workspace confined)
7.  task(description, prompt, session_id)  — Spawn isolated sub-agent, returns summary only
8.  todo_write(items, session_id)          — Update the UI task/todo list per session

Security:
- shell=False with arg lists to prevent injection
- Workspace confinement via _safe_path() — no path traversal
- Session isolation for CWD, todos, and context
- Sub-agent inherits parent session's permissions
"""

import glob as glob_mod
import json
import os
import re
import shlex
import subprocess
import traceback
from pathlib import Path
from typing import Optional, Dict, Any, List

from filesystem import read_file as _fs_read_file, write_file as _fs_write_file

# Import session management
from security.auth import get_user_cwd, set_user_cwd, get_user_todos, set_user_todos


# ─── WORKSPACE CONFINEMENT ───────────────────────────────────────────
def _get_workspace_root(session_id: str = None) -> Path:
    """Get the workspace root for a session."""
    if session_id:
        cwd = get_user_cwd(session_id)
        print(f"DEBUG _get_workspace_root: session_id={session_id}, cwd={cwd}")
        if cwd:
            return Path(cwd).resolve()
    return Path(os.getcwd()).resolve()


def _safe_path(file_path: str, session_id: str = None) -> Path:
    """
    Resolve and validate a file path within the workspace.

    Security: Prevents path traversal by ensuring the resolved path
    is within the workspace root.
    """
    print(f"DEBUG _safe_path: file_path={file_path}, session_id={session_id}")
    workspace_root = _get_workspace_root(session_id)
    print(f"DEBUG _safe_path: workspace_root={workspace_root}")

    # Expand user and environment variables
    p = Path(os.path.expandvars(os.path.expanduser(file_path)))

    # If relative, resolve relative to workspace root (not global CWD)
    if not p.is_absolute():
        p = (workspace_root / p).resolve()
    else:
        # For absolute paths, ensure they're within workspace
        p = p.resolve()

    # SECURITY: Ensure path is within workspace root
    try:
        p.relative_to(workspace_root)
    except ValueError:
        raise PermissionError(f"Access denied: Path '{file_path}' is outside workspace: {workspace_root}")

    return p


# ─── SESSION-AWARE CWD ───────────────────────────────────────────────
def get_cwd(session_id: str = None) -> str:
    """Get the current working directory for a session."""
    if session_id:
        return get_user_cwd(session_id)
    return os.getcwd()


def set_cwd(path: str, session_id: str = None) -> str:
    """Set the current working directory for a session."""
    if session_id:
        return set_user_cwd(session_id, path)
    os.chdir(path)
    return path


# ─── SESSION-AWARE TODOS ─────────────────────────────────────────────
def get_todos(session_id: str = None) -> List[Dict[str, Any]]:
    """Get the todo list for a session."""
    if session_id:
        return get_user_todos(session_id)
    return []


# ─── TOOL 1: bash (SECURE: shell=False) ──────────────────────────────
def bash(command: str, timeout: int = 60, session_id: str = None) -> str:
    """
    Run a shell command securely.

    Security:
    - Uses shell=False with shlex.split() to prevent injection
    - Validates command against deny-list
    - Persists CWD per session
    """
    cwd = get_cwd(session_id)

    # Handle cd natively to persist state
    cd_match = re.match(r'^cd\s+(.+)$', command.strip())
    if cd_match:
        target = cd_match.group(1).strip().strip('"').strip("'")
        target = os.path.expandvars(os.path.expanduser(target))
        if not os.path.isabs(target):
            target = os.path.join(cwd, target)
        target = os.path.normpath(target)

        # Validate target is within workspace
        try:
            Path(target).resolve().relative_to(_get_workspace_root(session_id))
        except ValueError:
            return f"[EXIT CODE: 1]\n[STDERR]\nAccess denied: target directory outside workspace"

        if os.path.isdir(target):
            set_cwd(target, session_id)
            return f"[EXIT CODE: 0]\n[STDOUT]\nChanged directory to: {target}"
        return f"[EXIT CODE: 1]\n[STDERR]\nDirectory not found: {target}"

    # Parse command into args list (shell=False)
    try:
        args = shlex.split(command, posix=(os.name != "nt"))
    except ValueError as e:
        return f"[EXIT CODE: -1]\n[STDERR]\nInvalid command syntax: {e}"

    if not args:
        return "[EXIT CODE: 1]\n[STDERR]\nEmpty command"

    # Security: Deny dangerous commands
    dangerous_patterns = [
        "rm -rf /",
        "rm -rf /*",
        ":(){ :|:& };:",  # fork bomb
        "mkfs",
        "dd if=",
        "> /dev/sd",
        "format ",
        "fdisk",
        "parted",
    ]
    cmd_lower = command.lower()
    for pattern in dangerous_patterns:
        if pattern in cmd_lower:
            return f"[EXIT CODE: 1]\n[STDERR]\nCommand denied: dangerous pattern detected"

    try:
        result = subprocess.run(
            args,
            shell=False,  # SECURITY: No shell injection
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            # Windows: don't create console window
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
        )
        parts = [f"[EXIT CODE: {result.returncode}]"]
        if result.stdout:
            parts.append(f"[STDOUT]\n{result.stdout[:8000]}")
        if result.stderr:
            parts.append(f"[STDERR]\n{result.stderr[:4000]}")
        if not result.stdout and not result.stderr:
            parts.append("[STDOUT]\n(no output)")
        return "\n".join(parts)
    except subprocess.TimeoutExpired:
        return f"[EXIT CODE: -1]\n[STDERR]\nCommand timed out after {timeout}s"
    except FileNotFoundError:
        return f"[EXIT CODE: 127]\n[STDERR]\nCommand not found: {args[0]}"
    except Exception as e:
        return f"[EXIT CODE: -1]\n[STDERR]\n{e}"


# ─── TOOL 2: read_file (WORKSPACE CONFINED) ──────────────────────────
def read_file(path: str, session_id: str = None) -> str:
    """Read the contents of a file within the workspace."""
    try:
        p = _safe_path(path, session_id)
    except PermissionError as e:
        return f"[ERROR] {e}"
    return _fs_read_file(str(p), session_id=session_id)


# ─── TOOL 3: write_file (WORKSPACE CONFINED) ─────────────────────────
def write_file(path: str, content: str, session_id: str = None) -> str:
    """Create or overwrite a file within the workspace."""
    try:
        p = _safe_path(path, session_id)
    except PermissionError as e:
        return f"[ERROR] {e}"

    # Ensure parent directory exists
    p.parent.mkdir(parents=True, exist_ok=True)

    return _fs_write_file(str(p), content, overwrite=True, session_id=session_id)


# ─── TOOL 4: edit_file (WORKSPACE CONFINED) ──────────────────────────
def edit_file(path: str, old_string: str, new_string: str, session_id: str = None) -> str:
    """
    Replace an exact string in a file.
    CRITICAL: Raises ValueError if old_string is not found exactly once.
    Uses .replace(old, new, 1) — no full file rewrites.
    """
    try:
        p = _safe_path(path, session_id)
    except PermissionError as e:
        return f"[ERROR] {e}"

    if not p.exists():
        return f"[ERROR] File not found: {p}"

    content = p.read_text(encoding="utf-8", errors="replace")
    count = content.count(old_string)
    if count == 0:
        return (
            f"[ERROR] old_string not found in {p.name}.\n"
            f"Read the file first and copy the EXACT text including whitespace and indentation."
        )
    if count > 1:
        return (
            f"[ERROR] old_string appears {count} times in {p.name}. "
            f"It must appear EXACTLY ONCE. Include more surrounding context lines to make it unique."
        )
    new_content = content.replace(old_string, new_string, 1)
    p.write_text(new_content, encoding="utf-8")
    return f"OK: Replaced 1 occurrence in {p.name}"


# ─── TOOL 5: grep_search (WORKSPACE CONFINED) ────────────────────────
def grep_search(query: str, include_pattern: str = None, session_id: str = None) -> str:
    """Search for text in files within the workspace."""
    work_dir = _get_workspace_root(session_id)

    try:
        # Use Python's built-in for cross-platform, no shell injection
        import fnmatch

        matches = []
        pattern_re = re.compile(re.escape(query), re.IGNORECASE)

        # Determine file patterns
        if include_pattern:
            patterns = [include_pattern]
        else:
            patterns = ["*.py", "*.js", "*.jsx", "*.ts", "*.tsx", "*.json", "*.md", "*.txt", "*.html", "*.css"]

        for root, dirs, files in os.walk(work_dir):
            # Skip hidden dirs and common ignore patterns
            dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__', 'venv', '.git', 'dist', 'build')]

            for file in files:
                if any(fnmatch.fnmatch(file, pat) for pat in patterns):
                    filepath = Path(root) / file
                    try:
                        content = filepath.read_text(encoding="utf-8", errors="replace")
                        for i, line in enumerate(content.splitlines(), 1):
                            if pattern_re.search(line):
                                rel = filepath.relative_to(work_dir)
                                matches.append(f"{rel}:{i}:{line.strip()}")
                    except Exception:
                        continue

        if not matches:
            return "No matches found."

        output = "\n".join(matches[:100])
        if len(matches) > 100:
            output += f"\n... ({len(matches) - 100} more matches)"
        return output

    except Exception as e:
        return f"Search error: {e}"


# ─── TOOL 6: glob_search (WORKSPACE CONFINED) ────────────────────────
def glob_search(pattern: str, session_id: str = None) -> str:
    """Find files matching a glob pattern within the workspace."""
    work_dir = _get_workspace_root(session_id)

    # SECURITY: Prevent absolute paths or path traversal in pattern
    if os.path.isabs(pattern):
        return f"[ERROR] Absolute paths not allowed in glob pattern: {pattern}"

    # Check for path traversal attempts
    try:
        test_path = (work_dir / pattern).resolve()
        test_path.relative_to(work_dir)
    except (ValueError, OSError):
        return f"[ERROR] Glob pattern attempts to escape workspace: {pattern}"

    try:
        matches = glob_mod.glob(os.path.join(work_dir, pattern), recursive=True)
        if not matches:
            return f"No files matching '{pattern}'"

        results = []
        for m in sorted(matches)[:100]:
            try:
                rel = os.path.relpath(m, work_dir)
                size = os.path.getsize(m)
                size_str = f"{size}B" if size < 1024 else f"{size//1024}KB" if size < 1048576 else f"{size//1048576}MB"
                results.append(f"  {rel} ({size_str})")
            except Exception:
                results.append(f"  {m}")

        header = f"Found {len(matches)} file(s) matching '{pattern}':"
        if len(matches) > 100:
            header += " (showing first 100)"
        return header + "\n" + "\n".join(results)
    except Exception as e:
        return f"Glob error: {e}"


# ─── TOOL 7: task (Sub-Agent) ────────────────────────────────────────
def task(description: str, prompt: str, session_id: str = None) -> str:
    """
    Spawn an isolated sub-agent with a FRESH context window.

    The sub-agent:
    - Uses the same LLM + file tools but NO conversation history
    - Inherits parent session's workspace confinement
    - Returns only a compact summary — context is NOT leaked to the main agent
    - Uses the same permission system (permission requests bubble up)
    """
    try:
        from openai import OpenAI
        import os as _os

        # Get API keys from session (if available) or fallback to env
        if session_id:
            from security.auth import get_effective_keys
            keys = get_effective_keys(session_id)
        else:
            keys = {k: v for k, v in _os.environ.items() if k.endswith("_KEY")}

        providers = []
        if k := keys.get("groq_key") or _os.environ.get("GROQ_API_KEY"):
            providers.append(("groq", OpenAI(api_key=k, base_url="https://api.groq.com/openai/v1"), "moonshotai/kimi-k2-instruct"))
        if k := keys.get("gemini_key") or _os.environ.get("GEMINI_API_KEY"):
            providers.append(("gemini", OpenAI(api_key=k, base_url="https://generativelanguage.googleapis.com/v1beta/openai/"), "gemini-2.0-flash"))
        if k := keys.get("openrouter_key") or _os.environ.get("OPENROUTER_API_KEY"):
            providers.append(("openrouter", OpenAI(api_key=k, base_url="https://openrouter.ai/api/v1"), "qwen/qwen3-72b"))

        if not providers:
            return "[TASK ERROR] No API key available for sub-agent."

        _, client, model = providers[0]

        # Sub-agent has only file + search tools, no task/todo
        # Note: We pass session_id to all tools for workspace confinement
        sub_tools = [
            t for t in TOOLS
            if t["function"]["name"] not in ("task", "todo_write")
        ]

        sub_messages = [
            {
                "role": "system",
                "content": (
                    "You are a focused sub-agent. Your job: complete the given task using the tools provided. "
                    "Return a concise summary of ONLY your findings/results. No explanations. Be dense and factual."
                )
            },
            {"role": "user", "content": f"Task: {description}\n\nInstructions: {prompt}"}
        ]

        for _ in range(8):  # sub-agent max 8 turns
            resp = client.chat.completions.create(
                model=model, messages=sub_messages,
                tools=sub_tools, tool_choice="auto", max_tokens=2048, temperature=0.1
            )
            msg = resp.choices[0].message
            if not msg.tool_calls:
                return f"[SUBTASK RESULT: {description}]\n{msg.content or '(no result)'}"

            sub_messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {"id": tc.id, "type": "function",
                     "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                    for tc in msg.tool_calls
                ]
            })
            for tc in msg.tool_calls:
                fn_name = tc.function.name
                try:
                    fn_args = json.loads(tc.function.arguments)
                except Exception:
                    fn_args = {}

                # Pass session_id to sub-agent tools for workspace confinement
                fn_args["session_id"] = session_id

                result = execute_tool(fn_name, fn_args)
                sub_messages.append({"role": "tool", "tool_call_id": tc.id, "content": result[:3000]})

        return f"[SUBTASK RESULT: {description}]\n(Sub-agent hit max turns. Last context captured.)"
    except Exception as e:
        return f"[TASK ERROR] {e}\n{traceback.format_exc()[:500]}"


# ─── TOOL 8: todo_write (SESSION-AWARE) ──────────────────────────────
def todo_write(items: list, session_id: str = None) -> str:
    """
    Update the agent's todo list for a session.
    Each item: {"id": str, "text": str, "status": "pending"|"in_progress"|"done"}.
    The UI sidebar reflects this in real-time.
    """
    if not isinstance(items, list):
        return "[ERROR] todo_write: items must be a list"

    if session_id:
        set_user_todos(session_id, items)
    else:
        global _current_todos
        _current_todos = items

    return f"OK: Todo list updated ({len(items)} items)"


# Legacy global state (for backward compatibility with non-session callers)
_current_todos: list = []


# ─── 8-TOOL SCHEMAS (OpenAI Function Calling Format) ────────────────
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": (
                "Execute a shell/terminal command securely (shell=False). The working directory persists across calls per session. "
                "Returns [EXIT CODE], [STDOUT], and [STDERR]. If the command fails, read the error "
                "and fix your approach — do not give up."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Shell command to execute"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read the full contents of a file at the given path within the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute or relative path to the file"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or completely overwrite a file with the given content within the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file to write"},
                    "content": {"type": "string", "description": "Full content to write"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": (
                "Replace an EXACT substring in a file with new text within the workspace. "
                "CRITICAL RULE: old_string MUST appear EXACTLY ONCE in the file. "
                "If it appears 0 or 2+ times, this tool will FAIL. "
                "Always read_file first to verify the exact text before editing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to the file to edit"},
                    "old_string": {
                        "type": "string",
                        "description": "Exact string to replace (must appear exactly once, with exact whitespace)"
                    },
                    "new_string": {
                        "type": "string",
                        "description": "Replacement string"
                    },
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "grep_search",
            "description": "Search for text patterns in source files within the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Text or pattern to search for"},
                    "include_pattern": {
                        "type": "string",
                        "description": "Optional file filter, e.g. '*.py' or '*.js'"
                    },
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob_search",
            "description": "Find files matching a glob pattern, e.g. '**/*.py' or 'src/**/*.jsx' within the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "Glob pattern to match files"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["pattern"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "task",
            "description": (
                "Spawn an isolated sub-agent with a fresh context window to handle a focused subtask. "
                "The sub-agent does the work and returns ONLY a summary. "
                "Use for heavy research tasks: 'find all usages of X across the repo', 'scan for bugs in module Y'. "
                "Do NOT use for simple file reads or edits."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {
                        "type": "string",
                        "description": "Short label for the subtask (shown in UI)"
                    },
                    "prompt": {
                        "type": "string",
                        "description": "Detailed instructions for the sub-agent"
                    },
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["description", "prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "todo_write",
            "description": (
                "Update the agent's live todo list visible in the UI sidebar for this session. "
                "Call this when you have a multi-step plan to show progress. "
                "Status must be 'pending', 'in_progress', or 'done'."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id":     {"type": "string"},
                                "text":   {"type": "string"},
                                "status": {"type": "string", "enum": ["pending", "in_progress", "done"]},
                            },
                            "required": ["id", "text", "status"],
                        },
                        "description": "List of todo items with their current status"
                    },
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["items"],
            },
        },
    },
]


# ─── DISPATCHER ──────────────────────────────────────────────────────
def execute_tool(name: str, args: dict) -> str:
    """Execute one of the 8 primitives and return its output string."""
    try:
        if name == "bash":
            return bash(args.get("command", ""), session_id=args.get("session_id"))
        # Legacy alias: run_bash → bash
        if name == "run_bash":
            return bash(args.get("command", ""), session_id=args.get("session_id"))
        if name == "read_file":
            return read_file(args.get("path") or args.get("file_path", ""), session_id=args.get("session_id"))
        if name == "write_file":
            return write_file(args.get("path") or args.get("file_path", ""), args.get("content", ""), session_id=args.get("session_id"))
        if name == "edit_file":
            return edit_file(
                args.get("path") or args.get("file_path", ""),
                args.get("old_string", ""),
                args.get("new_string", ""),
                session_id=args.get("session_id"),
            )
        if name == "grep_search":
            return grep_search(args.get("query", ""), args.get("include_pattern"), session_id=args.get("session_id"))
        if name == "glob_search":
            return glob_search(args.get("pattern", ""), session_id=args.get("session_id"))
        if name == "task":
            return task(args.get("description", "subtask"), args.get("prompt", ""), session_id=args.get("session_id"))
        if name == "todo_write":
            return todo_write(args.get("items", []), session_id=args.get("session_id"))
        return f"[ERROR] Unknown tool: {name}"
    except Exception as e:
        return f"[ERROR] ({name}): {e}"