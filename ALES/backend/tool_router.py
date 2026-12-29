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
from typing import Any

from filesystem import read_file as _fs_read_file
from filesystem import write_file as _fs_write_file

# Import session management
from security.auth import get_user_cwd, get_user_todos, set_user_cwd, set_user_todos

# Permission gate (sub-agent inherits parent session's permissions)
from security.permissions import check_command_permission, check_file_write_permission


# ─── SUBPROCESS ENVIRONMENT ALLOWLIST ────────────────────────────────
# Child processes inherit os.environ by default, which would leak server
# secrets (API keys, JWT_SECRET, DATABASE_URL, ALES_ACCESS_KEY, ...) into
# every bash/git invocation. Only these keys are forwarded.
_ALLOWED_ENV_KEYS = ("PATH", "HOME", "LANG", "TERM")


def _safe_env() -> dict[str, str]:
    """Return an allow-listed environment for subprocesses.

    Forwards only PATH, HOME, LANG and TERM from the parent environment so
    server secrets never reach child processes.
    """
    return {k: os.environ[k] for k in _ALLOWED_ENV_KEYS if k in os.environ}


# ─── WORKSPACE CONFINEMENT ───────────────────────────────────────────
def _get_workspace_root(session_id: str | None = None) -> Path:
    """Get the workspace root for a session."""
    if session_id:
        cwd = get_user_cwd(session_id)
        if cwd:
            return Path(cwd).resolve()
    return Path(os.getcwd()).resolve()


def _safe_path(file_path: str, session_id: str | None = None) -> Path:
    """
    Resolve and validate a file path within the workspace.

    Security: Prevents path traversal by ensuring the resolved path
    is within the workspace root.
    """
    workspace_root = _get_workspace_root(session_id)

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
def get_cwd(session_id: str | None = None) -> str:
    """Get the current working directory for a session."""
    if session_id:
        return get_user_cwd(session_id)
    return os.getcwd()


def set_cwd(path: str, session_id: str | None = None) -> str:
    """Set the current working directory for a session."""
    if session_id:
        return set_user_cwd(session_id, path)
    os.chdir(path)
    return path


# ─── SESSION-AWARE TODOS ─────────────────────────────────────────────
def get_todos(session_id: str | None = None) -> list[dict[str, Any]]:
    """Get the todo list for a session."""
    if session_id:
        return get_user_todos(session_id)
    return []


# ─── TOOL 1: bash (SECURE: shell=False) ──────────────────────────────
def bash(command: str, session_id: str | None = None, timeout: int = 60) -> str:
    """
    Run a shell command securely.

    Security:
    - Uses shell=False with shlex.split() to prevent injection
    - Validates command against deny-list
    - Persists CWD per session
    - Disabled entirely in cloud mode (ALES_CLOUD_MODE): child processes run
      with the same user as the server and can read /proc/<server-pid>/environ,
      which would leak server secrets (API keys, JWT_SECRET, DATABASE_URL, ...)
      that _safe_env() alone cannot prevent.
    """
    if os.getenv("ALES_CLOUD_MODE"):
        return "[EXIT CODE: 1]\n[STDERR]\nCommand denied: bash disabled in cloud mode"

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
            return "[EXIT CODE: 1]\n[STDERR]\nAccess denied: target directory outside workspace"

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

    # Security: Deny dangerous commands and absolute path access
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
        "cat /etc/",
        "cat /root/",
        "cat /home/",
        "cat /var/",
        "cat /usr/",
        "cat /opt/",
        "cat /boot/",
        "cat /sys/",
        "cat /proc/",
        "cat /dev/",
        "cat /run/",
        "cat /tmp/",
        "cat /mnt/",
        "cat /media/",
        "ls /etc/",
        "ls /root/",
        "ls /home/",
        "ls /var/",
        "ls /usr/",
        "cp /etc/",
        "cp /root/",
        "mv /etc/",
        "rm /etc/",
    ]
    cmd_lower = command.lower()
    for pattern in dangerous_patterns:
        if pattern in cmd_lower:
            return "[EXIT CODE: 1]\n[STDERR]\nCommand denied: dangerous pattern detected"

    try:
        result = subprocess.run(
            args,
            check=False,
            shell=False,  # SECURITY: No shell injection
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=cwd,
            env=_safe_env(),  # allow-listed env: no secret leakage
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
        return f"[EXIT CODE: -1]\n[STDERR]\nCommand timed out after {timeout!s}s"
    except FileNotFoundError:
        return f"[EXIT CODE: 127]\n[STDERR]\nCommand not found: {args[0]}"
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return f"[EXIT CODE: -1]\n[STDERR]\n{e}"


# ─── TOOL 2: read_file (WORKSPACE CONFINED) ──────────────────────────
def read_file(path: str, session_id: str | None = None) -> str:
    """Read the contents of a file within the workspace."""
    try:
        p = _safe_path(path, session_id)
    except PermissionError as e:
        return f"[ERROR] {e}"
    return _fs_read_file(str(p), session_id=session_id)


# ─── TOOL 3: write_file (WORKSPACE CONFINED) ─────────────────────────
def write_file(path: str, content: str, session_id: str | None = None) -> str:
    """Create or overwrite a file within the workspace."""
    try:
        p = _safe_path(path, session_id)
    except PermissionError as e:
        return f"[ERROR] {e}"

    # Ensure parent directory exists
    p.parent.mkdir(parents=True, exist_ok=True)

    return _fs_write_file(str(p), content, overwrite=True, session_id=session_id)


# ─── TOOL 4: edit_file (WORKSPACE CONFINED) ──────────────────────────
def edit_file(path: str, old_string: str, new_string: str, session_id: str | None = None) -> str:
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
def grep_search(query: str, include_pattern: str | None = None, session_id: str | None = None) -> str:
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
                    except (OSError, UnicodeError):
                        continue

        if not matches:
            return "No matches found."

        output = "\n".join(matches[:100])
        if len(matches) > 100:
            output += f"\n... ({len(matches) - 100} more matches)"
        return output

    except (OSError, re.error, ValueError) as e:
        return f"Search error: {e}"


# ─── TOOL 6: glob_search (WORKSPACE CONFINED) ────────────────────────
def glob_search(pattern: str, session_id: str | None = None) -> str:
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
            except (OSError, ValueError):
                results.append(f"  {m}")

        header = f"Found {len(matches)} file(s) matching '{pattern}':"
        if len(matches) > 100:
            header += " (showing first 100)"
        return header + "\n" + "\n".join(results)
    except (OSError, ValueError) as e:
        return f"Glob error: {e}"


# ─── TOOL 7: task (Sub-Agent) ────────────────────────────────────────
def task(description: str, prompt: str, session_id: str | None = None) -> str:
    """
    Spawn an isolated sub-agent with a FRESH context window.

    The sub-agent:
    - Uses the same LLM + file tools but NO conversation history
    - Inherits parent session's workspace confinement
    - Returns only a compact summary — context is NOT leaked to the main agent
    - Uses the same permission system (permission requests bubble up)
    """
    import asyncio

    async def _run_sub_agent():
        try:
            import os as _os

            from openai import AsyncOpenAI
            from config_manager import get_key

            # Get API keys from session (if available) or fallback to config/env
            # Use get_key() which checks session, config.json, and environment
            def get_provider_key(provider: str) -> str | None:
                if session_id:
                    from security.auth import get_effective_keys
                    keys = get_effective_keys(session_id)
                    key = keys.get(f"{provider}_key")
                    if key:
                        return key
                # Fallback to config_manager.get_key which checks config.json and env
                return get_key(f"{provider}_key")

            providers = []
            if k := get_provider_key("groq"):
                providers.append(("groq", AsyncOpenAI(api_key=k, base_url="https://api.groq.com/openai/v1"), "moonshotai/kimi-k2-instruct"))
            if k := get_provider_key("gemini"):
                providers.append(("gemini", AsyncOpenAI(api_key=k, base_url="https://generativelanguage.googleapis.com/v1beta/openai/"), "gemini-2.0-flash"))
            if k := get_provider_key("nvidia"):
                providers.append(("nvidia", AsyncOpenAI(api_key=k, base_url="https://integrate.api.nvidia.com/v1"), "nvidia/nemotron-3.5-lightning-30b-a3b"))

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
                resp = await client.chat.completions.create(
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
                    except json.JSONDecodeError:
                        fn_args = {}

                    # Pass session_id to sub-agent tools for workspace confinement
                    fn_args["session_id"] = session_id

                    # Permission gate: sub-agent inherits parent session's permissions
                    if fn_name == "bash":
                        ok, msg = check_command_permission(fn_args.get("command", ""), fn_args.get("session_id"))
                        if not ok:
                            sub_messages.append({"role": "tool", "tool_call_id": tc.id, "content": f"[PERMISSION DENIED] {msg}"})
                            continue
                    elif fn_name in ("write_file", "edit_file"):
                        ok, msg = check_file_write_permission(fn_args.get("path", ""), fn_args.get("session_id"))
                        if not ok:
                            sub_messages.append({"role": "tool", "tool_call_id": tc.id, "content": f"[PERMISSION DENIED] {msg}"})
                            continue

                    result = execute_tool(fn_name, fn_args)
                    sub_messages.append({"role": "tool", "tool_call_id": tc.id, "content": result[:3000]})

            return f"[SUBTASK RESULT: {description}]\n(Sub-agent hit max turns. Last context captured.)"
        except (OSError, ValueError, AttributeError, ImportError, json.JSONDecodeError) as e:
            return f"[TASK ERROR] {e}\n{traceback.format_exc()[:500]}"

    # Run the async sub-agent in a new event loop (for sync context)
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None

    if loop and loop.is_running():
        # If we're already in an event loop, run in a thread pool
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(lambda: asyncio.run(_run_sub_agent()))
            return future.result(timeout=300)
    else:
        return asyncio.run(_run_sub_agent())


# ─── TOOL 8: todo_write (SESSION-AWARE) ──────────────────────────────
def todo_write(items: list, session_id: str | None = None) -> str:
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


# ─── GIT TOOLS ────────────────────────────────────────────────────────
def git_status(session_id: str | None = None) -> str:
    """Show git status in the workspace."""
    cwd = get_cwd(session_id)
    try:
        result = subprocess.run(
            ["git", "status", "--short"],
            check=False,
            capture_output=True, text=True, timeout=30, cwd=cwd,
            env=_safe_env(),  # allow-listed env: no secret leakage
        )
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\nNot a git repository or git error: {result.stderr}"
        if not result.stdout.strip():
            return "[STDOUT]\nWorking tree clean"
        return f"[STDOUT]\n{result.stdout}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_status: {e}"


def git_diff(path: str | None = None, staged: bool = False, session_id: str | None = None) -> str:
    """Show git diff for workspace or specific file."""
    cwd = get_cwd(session_id)
    try:
        cmd = ["git", "diff"]
        if staged:
            cmd.append("--staged")
        if path:
            # Validate path is within workspace
            safe_path = _safe_path(path, session_id)
            rel_path = safe_path.relative_to(Path(cwd))
            cmd.append(str(rel_path))
        result = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=30, cwd=cwd,
                                env=_safe_env())  # allow-listed env: no secret leakage
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\n{result.stderr}"
        if not result.stdout.strip():
            return "[STDOUT]\nNo changes"
        return f"[STDOUT]\n{result.stdout[:10000]}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_diff: {e}"


def git_log(limit: int = 20, session_id: str | None = None) -> str:
    """Show recent git commit history."""
    cwd = get_cwd(session_id)
    try:
        result = subprocess.run(
            ["git", "log", f"-{limit}", "--oneline", "--decorate"],
            check=False,
            capture_output=True, text=True, timeout=30, cwd=cwd,
            env=_safe_env(),  # allow-listed env: no secret leakage
        )
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\n{result.stderr}"
        return f"[STDOUT]\n{result.stdout}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_log: {e}"


def git_commit(message: str, session_id: str | None = None) -> str:
    """Commit all staged changes with a message."""
    cwd = get_cwd(session_id)
    if not message or not message.strip():
        return "[ERROR] Commit message cannot be empty"
    try:
        result = subprocess.run(
            ["git", "commit", "-m", message.strip()],
            check=False,
            capture_output=True, text=True, timeout=30, cwd=cwd,
            env=_safe_env(),  # allow-listed env: no secret leakage
        )
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\n{result.stderr}"
        return f"[STDOUT]\n{result.stdout}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_commit: {e}"


def git_push(remote: str = "origin", branch: str | None = None, session_id: str | None = None) -> str:
    """Push commits to remote."""
    cwd = get_cwd(session_id)
    try:
        cmd = ["git", "push", remote]
        if branch:
            cmd.append(branch)
        result = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=60, cwd=cwd,
                                env=_safe_env())  # allow-listed env: no secret leakage
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\n{result.stderr}"
        return f"[STDOUT]\n{result.stdout}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_push: {e}"


def git_branch(session_id: str | None = None) -> str:
    """Show current branch and all branches."""
    cwd = get_cwd(session_id)
    try:
        result = subprocess.run(
            ["git", "branch", "-a"],
            check=False,
            capture_output=True, text=True, timeout=30, cwd=cwd,
            env=_safe_env(),  # allow-listed env: no secret leakage
        )
        if result.returncode != 0:
            return f"[EXIT CODE: {result.returncode}]\n[STDERR]\n{result.stderr}"
        return f"[STDOUT]\n{result.stdout}"
    except (OSError, subprocess.SubprocessError) as e:
        return f"[ERROR] git_branch: {e}"


# ─── WEB TOOLS ────────────────────────────────────────────────────────
def web_search(query: str, max_results: int = 10, session_id: str | None = None) -> str:
    """Search the web using DuckDuckGo HTML scraping (no API key needed)."""
    if not query or not query.strip():
        return "[ERROR] Search query cannot be empty"
    try:
        import urllib.parse
        import urllib.request
        from html.parser import HTMLParser

        class SearchParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.results = []
                self.in_result = False
                self.current = {}
                self.data_buffer = ""

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "a" and attrs.get("class") == "result__snippet" or tag == "a" and attrs.get("class") == "result__url":
                    self.in_result = True
                    self.current = {"url": attrs.get("href", "")}

            def handle_data(self, data):
                if self.in_result:
                    self.data_buffer += data

            def handle_endtag(self, tag):
                if self.in_result and tag == "a":
                    if "snippet" not in self.current:
                        self.current["snippet"] = self.data_buffer.strip()
                    else:
                        self.current["title"] = self.data_buffer.strip()
                    self.results.append(self.current)
                    self.current = {}
                    self.data_buffer = ""
                    self.in_result = False

        encoded = urllib.parse.quote_plus(query)
        url = f"https://html.duckduckgo.com/html/?q={encoded}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            html = resp.read().decode("utf-8", errors="replace")

        parser = SearchParser()
        parser.feed(html)

        if not parser.results:
            return "No results found."

        output = [f"Search results for: {query}"]
        for i, r in enumerate(parser.results[:max_results], 1):
            title = r.get("title", "").strip()
            snippet = r.get("snippet", "").strip()
            url = r.get("url", "").strip()
            output.append(f"\n{i}. {title or url}")
            if snippet:
                output.append(f"   {snippet[:200]}")
            if url:
                output.append(f"   → {url}")

        return "\n".join(output)
    except (OSError, ValueError, urllib.error.URLError) as e:
        return f"[ERROR] web_search: {e}"


def web_fetch(url: str, max_length: int = 8000, session_id: str | None = None) -> str:
    """Fetch and extract readable content from a URL."""
    if not url or not url.strip():
        return "[ERROR] URL cannot be empty"
    try:
        import urllib.request
        from html.parser import HTMLParser

        class ContentParser(HTMLParser):
            def __init__(self):
                super().__init__()
                self.text = []
                self.ignore = False
                self.tag_stack = []

            def handle_starttag(self, tag, attrs):
                self.tag_stack.append(tag)
                if tag in ("script", "style", "noscript", "nav", "header", "footer", "aside"):
                    self.ignore = True

            def handle_endtag(self, tag):
                if self.tag_stack and self.tag_stack[-1] == tag:
                    self.tag_stack.pop()
                if tag in ("script", "style", "noscript", "nav", "header", "footer", "aside"):
                    self.ignore = False
                elif tag == "p" or tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                    self.text.append("\n")

            def handle_data(self, data):
                if not self.ignore and data.strip():
                    self.text.append(data.strip())

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; ALES/1.0)",
                "Accept": "text/html,application/xhtml+xml"
            }
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            content_type = resp.headers.get("Content-Type", "")
            if "text/html" not in content_type:
                return f"[ERROR] Unsupported content type: {content_type}"
            html = resp.read().decode("utf-8", errors="replace")

        parser = ContentParser()
        parser.feed(html)
        text = " ".join(parser.text)
        text = " ".join(text.split())  # Normalize whitespace

        if len(text) > max_length:
            text = text[:max_length] + "\n\n[TRUNCATED]"

        return f"[FETCHED: {url}]\n\n{text}"
    except (OSError, ValueError, urllib.error.URLError) as e:
        return f"[ERROR] web_fetch: {e}"


# ─── 10-TOOL SCHEMAS (OpenAI Function Calling Format) ────────────────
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
    {
        "type": "function",
        "function": {
            "name": "git_status",
            "description": "Show git status (modified, staged, untracked files) in the workspace.",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_diff",
            "description": "Show git diff for workspace or specific file. Use staged=true for staged changes.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Optional file path to diff"},
                    "staged": {"type": "boolean", "description": "Show staged changes instead of working tree"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_log",
            "description": "Show recent git commit history.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "Number of commits to show", "default": 20},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_commit",
            "description": "Commit all staged changes with a message.",
            "parameters": {
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "Commit message"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["message"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_push",
            "description": "Push commits to remote repository.",
            "parameters": {
                "type": "object",
                "properties": {
                    "remote": {"type": "string", "description": "Remote name", "default": "origin"},
                    "branch": {"type": "string", "description": "Branch name (optional)"},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "git_branch",
            "description": "Show current branch and all local/remote branches.",
            "parameters": {
                "type": "object",
                "properties": {
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the web using DuckDuckGo. Returns top results with titles, snippets, and URLs.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"},
                    "max_results": {"type": "integer", "description": "Maximum results to return", "default": 10},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": "Fetch and extract readable text content from a URL. Strips scripts, styles, navigation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch"},
                    "max_length": {"type": "integer", "description": "Maximum characters to return", "default": 8000},
                    "session_id": {"type": "string", "description": "Session ID for workspace confinement (auto-filled)"},
                },
                "required": ["url"],
            },
        },
    },
]


# ─── DISPATCHER ──────────────────────────────────────────────────────
def execute_tool(name: str, args: dict) -> str:
    """Execute one of the 10 primitives and return its output string."""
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

        # Git tools
        if name == "git_status":
            return git_status(session_id=args.get("session_id"))
        if name == "git_diff":
            return git_diff(args.get("path"), args.get("staged", False), session_id=args.get("session_id"))
        if name == "git_log":
            return git_log(args.get("limit", 20), session_id=args.get("session_id"))
        if name == "git_commit":
            return git_commit(args.get("message", ""), session_id=args.get("session_id"))
        if name == "git_push":
            return git_push(args.get("remote", "origin"), args.get("branch"), session_id=args.get("session_id"))
        if name == "git_branch":
            return git_branch(session_id=args.get("session_id"))

        # Web tools
        if name == "web_search":
            return web_search(args.get("query", ""), args.get("max_results", 10), session_id=args.get("session_id"))
        if name == "web_fetch":
            return web_fetch(args.get("url", ""), args.get("max_length", 8000), session_id=args.get("session_id"))

        return f"[ERROR] Unknown tool: {name}"
    except (OSError, ValueError, json.JSONDecodeError, KeyError, TypeError) as e:
        return f"[ERROR] ({name}): {e}"