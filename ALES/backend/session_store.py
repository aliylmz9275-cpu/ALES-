"""
session_store.py — Session Persistence for ALES

Saves and restores full session state (history, cwd, todos, config, etc.) to disk.
Enables session resumption across restarts.
"""
import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from security.auth import (
    _active_sessions,
    _session_data,
    get_session,
    get_session_data,
    get_user_context,
)

logger = logging.getLogger(__name__)


@dataclass
class PersistedSession:
    """Full session state for persistence."""
    session_id: str
    user_id: str
    access_code_hash: str
    profile_name: str
    encrypted_keys: dict[str, str]
    cwd: str
    todos: list[dict[str, Any]]
    conversation_history: list[dict[str, Any]]
    config: dict[str, Any]
    created_at: float
    last_access: float
    saved_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "PersistedSession":
        return cls(**data)


# ─── STORAGE ────────────────────────────────────────────────────────
_SESSION_DIR = Path(os.getenv("ALES_SESSION_DIR", Path.home() / ".ales" / "sessions"))
_SESSION_DIR.mkdir(parents=True, exist_ok=True)
_lock = threading.Lock()


def _get_session_file(session_id: str) -> Path:
    """Get the session file path."""
    return _SESSION_DIR / f"{session_id}.json"


def _get_user_sessions_file(user_id: str) -> Path:
    """Get the user sessions index file."""
    return _SESSION_DIR / f"user_{user_id}_index.json"


# ─── PUBLIC API ────────────────────────────────────────────────────
def save_session(session_id: str) -> bool:
    """Save full session state to disk."""
    try:
        session = get_session(session_id)
        data = get_session_data(session_id)
        get_user_context(session_id)  # Ensure context is loaded

        if not session or not data:
            logger.warning("Cannot save session %s: not found in memory", session_id)
            return False

        persisted = PersistedSession(
            session_id=session_id,
            user_id=session["user_id"],
            access_code_hash=session["access_code_hash"],
            profile_name=session["profile_name"],
            encrypted_keys=session.get("encrypted_keys", {}),
            cwd=data.get("cwd", session.get("cwd", "")),
            todos=data.get("todos", []),
            conversation_history=data.get("conversation_history", []),
            config=data.get("config", {}),
            created_at=session.get("created_at", time.time()),
            last_access=session.get("last_access", time.time()),
        )

        with _lock:
            file = _get_session_file(session_id)
            file.write_text(json.dumps(persisted.to_dict(), indent=2, ensure_ascii=False))

            # Update user index
            user_id = session["user_id"]
            index_file = _get_user_sessions_file(user_id)
            index = {"sessions": []}
            if index_file.exists():
                try:
                    index = json.loads(index_file.read_text())
                except (json.JSONDecodeError, OSError) as e:
                    logger.debug("Failed to read user index %s: %s", index_file, e)
            if session_id not in index["sessions"]:
                index["sessions"].append(session_id)
            index_file.write_text(json.dumps(index, indent=2))

        logger.info("Saved session %s", session_id)
        return True
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        logger.error("Failed to save session %s: %s", session_id, e)
        return False


def load_session(session_id: str) -> PersistedSession | None:
    """Load session state from disk."""
    try:
        file = _get_session_file(session_id)
        if not file.exists():
            return None
        data = json.loads(file.read_text())
        return PersistedSession.from_dict(data)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        logger.error("Failed to load session %s: %s", session_id, e)
        return None


def restore_session(session_id: str) -> bool:
    """Restore session from disk to memory."""
    try:
        persisted = load_session(session_id)
        if not persisted:
            return False

        # Restore to active_sessions
        _active_sessions[session_id] = {
            "user_id": persisted.user_id,
            "access_code_hash": persisted.access_code_hash,
            "profile_name": persisted.profile_name,
            "encrypted_keys": persisted.encrypted_keys,
            "cwd": persisted.cwd,
            "created_at": persisted.created_at,
            "last_access": persisted.last_access,
        }

        # Restore to session_data
        _session_data[session_id] = {
            "user_id": persisted.user_id,
            "cwd": persisted.cwd,
            "todos": persisted.todos,
            "conversation_history": persisted.conversation_history,
            "config": persisted.config,
            "last_access": persisted.last_access,
        }

        logger.info("Restored session %s", session_id)
        return True
    except (KeyError, TypeError, ValueError, OSError) as e:
        logger.error("Failed to restore session %s: %s", session_id, e)
        return False


def delete_persisted_session(session_id: str) -> bool:
    """Delete persisted session from disk."""
    try:
        file = _get_session_file(session_id)
        if file.exists():
            file.unlink()

        # Remove from user index
        # We'd need user_id, so load first or scan
        for index_file in _SESSION_DIR.glob("user_*_index.json"):
            try:
                index = json.loads(index_file.read_text())
                if session_id in index.get("sessions", []):
                    index["sessions"].remove(session_id)
                    index_file.write_text(json.dumps(index, indent=2))
                    break
            except (OSError, json.JSONDecodeError) as e:
                logger.debug("Failed to update index %s: %s", index_file, e)

        return True
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        logger.error("Failed to delete persisted session %s: %s", session_id, e)
        return False


def list_persisted_sessions(user_id: str | None = None) -> list[dict]:
    """List all persisted sessions, optionally filtered by user."""
    sessions = []
    try:
        if user_id:
            index_file = _get_user_sessions_file(user_id)
            if index_file.exists():
                index = json.loads(index_file.read_text())
                session_ids = index.get("sessions", [])
            else:
                session_ids = []
        else:
            session_ids = [f.stem for f in _SESSION_DIR.glob("*.json") if not f.stem.startswith("user_")]

        for sid in session_ids:
            persisted = load_session(sid)
            if persisted:
                sessions.append({
                    "session_id": sid,
                    "user_id": persisted.user_id,
                    "profile_name": persisted.profile_name,
                    "cwd": persisted.cwd,
                    "created_at": persisted.created_at,
                    "last_access": persisted.last_access,
                    "saved_at": persisted.saved_at,
                    "message_count": len(persisted.conversation_history),
                })
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        logger.error("Failed to list persisted sessions: %s", e)
    return sessions


def auto_save_all_sessions():
    """Save all active sessions to disk."""
    for session_id in list(_active_sessions.keys()):
        save_session(session_id)


def cleanup_old_sessions(max_age_days: int = 30):
    """Delete persisted sessions older than max_age_days."""
    cutoff = time.time() - (max_age_days * 86400)
    deleted = 0
    for file in _SESSION_DIR.glob("*.json"):
        if file.stem.startswith("user_"):
            continue
        try:
            data = json.loads(file.read_text())
            if data.get("last_access", 0) < cutoff:
                file.unlink()
                deleted += 1
        except (OSError, json.JSONDecodeError) as e:
            logger.debug("Failed to process session file %s: %s", file, e)
    if deleted:
        logger.info("Cleaned up %d old persisted sessions", deleted)
    return deleted


# ─── AUTO-SAVE HOOK ────────────────────────────────────────────────
from hooks import HookContext, hooks


def register_auto_save_hook():
    """Register hook to auto-save session on tool calls."""

    @hooks.post_tool
    def auto_save_session(ctx: HookContext, result: Any) -> Any:
        if ctx.session_id and ctx.tool_name in ("todo_write", "bash", "write_file", "edit_file"):
            save_session(ctx.session_id)
        return result

    return auto_save_session