"""
session_store.py — Session Persistence for ALES.

Saves and restores full session state (history, cwd, todos, config, etc.)
to disk (JSON files) by default. When DATABASE_URL is set (and pg8000 is
installed), sessions are stored in Postgres so accounts and data survive
restarts even on ephemeral-disk deployments (Render free tier).
"""
import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import db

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
    return _SESSION_DIR / f"{session_id}.json"


def _get_user_sessions_file(user_id: str) -> Path:
    return _SESSION_DIR / f"user_{user_id}_index.json"


# ─── POSTGRES PATH (DATABASE_URL set) ─────────────────────────────
def _pg_columns() -> list[str]:
    return [
        "session_id", "user_id", "access_code_hash", "profile_name",
        "encrypted_keys", "cwd", "todos", "conversation_history",
        "config", "created_at", "last_access", "saved_at",
    ]


def _pg_row_from_session(s: PersistedSession) -> dict[str, Any]:
    return {
        "session_id": s.session_id,
        "user_id": s.user_id,
        "access_code_hash": s.access_code_hash,
        "profile_name": s.profile_name,
        "encrypted_keys": json.dumps(s.encrypted_keys, ensure_ascii=False),
        "cwd": s.cwd,
        "todos": json.dumps(s.todos, ensure_ascii=False),
        "conversation_history": json.dumps(s.conversation_history, ensure_ascii=False),
        "config": json.dumps(s.config, ensure_ascii=False),
        "created_at": s.created_at,
        "last_access": s.last_access,
        "saved_at": s.saved_at,
    }


def _pg_save(s: PersistedSession) -> None:
    with db.get_connection() as conn:
        row = _pg_row_from_session(s)
        cols = _pg_columns()
        placeholders = ", ".join(["%s"] * len(cols))
        update = ", ".join(f"{c} = %s" for c in cols if c != "session_id")
        params = [row[c] for c in cols] + [row[c] for c in cols if c != "session_id"]
        db.execute(
            conn,
            f"INSERT INTO sessions ({', '.join(cols)}) VALUES ({placeholders}) "
            f"ON CONFLICT (session_id) DO UPDATE SET {update}",
            tuple(params),
        )
        conn.commit()


def _pg_load(session_id: str) -> PersistedSession | None:
    with db.get_connection() as conn:
        row = db.fetchone(
            conn,
            "SELECT * FROM sessions WHERE session_id = %s",
            (session_id,),
        )
    if not row:
        return None
    return _row_to_session(row)


def _pg_delete(session_id: str) -> None:
    with db.get_connection() as conn:
        db.execute(conn, "DELETE FROM sessions WHERE session_id = %s", (session_id,))
        conn.commit()


def _pg_list(user_id: str | None = None) -> list[dict]:
    with db.get_connection() as conn:
        if user_id:
            rows = db.fetchall(
                conn,
                "SELECT * FROM sessions WHERE user_id = %s ORDER BY last_access DESC",
                (user_id,),
            )
        else:
            rows = db.fetchall(conn, "SELECT * FROM sessions ORDER BY last_access DESC")
    out = []
    for row in rows:
        out.append({
            "session_id": row["session_id"],
            "user_id": row["user_id"],
            "profile_name": row["profile_name"],
            "cwd": row["cwd"],
            "created_at": row["created_at"],
            "last_access": row["last_access"],
            "saved_at": row["saved_at"],
            "message_count": len(_parse_json(row.get("conversation_history") or "[]")),
        })
    return out


def _pg_cleanup(max_age_days: int = 30) -> int:
    cutoff = time.time() - (max_age_days * 86400)
    with db.get_connection() as conn:
        cur = db.execute(
            conn,
            "DELETE FROM sessions WHERE last_access < %s",
            (cutoff,),
        )
        conn.commit()
    return cur.rowcount or 0


def _row_to_session(row: dict[str, Any]) -> PersistedSession:
    return PersistedSession(
        session_id=row["session_id"],
        user_id=row["user_id"],
        access_code_hash=row["access_code_hash"],
        profile_name=row["profile_name"],
        encrypted_keys=_parse_json(row.get("encrypted_keys") or "{}"),
        cwd=row["cwd"] or "",
        todos=_parse_json(row.get("todos") or "[]"),
        conversation_history=_parse_json(row.get("conversation_history") or "[]"),
        config=_parse_json(row.get("config") or "{}"),
        created_at=row["created_at"] if row.get("created_at") is not None else time.time(),
        last_access=row["last_access"] if row.get("last_access") is not None else time.time(),
        saved_at=row["saved_at"] if row.get("saved_at") is not None else time.time(),
    )


def _parse_json(value: str | None) -> Any:
    if not value:
        return None
    try:
        return json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return None


# ─── PUBLIC API ────────────────────────────────────────────────────
def _using_postgres() -> bool:
    return db._use_postgres()


def save_session(session_id: str) -> bool:
    """Save full session state to disk or Postgres."""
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

        if _using_postgres():
            with _lock:
                _pg_save(persisted)
        else:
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
    """Load session state from disk or Postgres."""
    try:
        if _using_postgres():
            return _pg_load(session_id)
        file = _get_session_file(session_id)
        if not file.exists():
            return None
        data = json.loads(file.read_text())
        return PersistedSession.from_dict(data)
    except (OSError, json.JSONDecodeError, TypeError, ValueError) as e:
        logger.error("Failed to load session %s: %s", session_id, e)
        return None


def restore_session(session_id: str) -> bool:
    """Restore session from disk/Postgres to memory."""
    try:
        persisted = load_session(session_id)
        if not persisted:
            return False

        _active_sessions[session_id] = {
            "user_id": persisted.user_id,
            "access_code_hash": persisted.access_code_hash,
            "profile_name": persisted.profile_name,
            "encrypted_keys": persisted.encrypted_keys,
            "cwd": persisted.cwd,
            "created_at": persisted.created_at,
            "last_access": persisted.last_access,
        }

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
    """Delete persisted session from disk/Postgres."""
    try:
        if _using_postgres():
            _pg_delete(session_id)
            return True

        file = _get_session_file(session_id)
        if file.exists():
            file.unlink()

        # Remove from user index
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
        if _using_postgres():
            return _pg_list(user_id)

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
    """Save all active sessions to disk/Postgres."""
    for session_id in list(_active_sessions.keys()):
        save_session(session_id)


def cleanup_old_sessions(max_age_days: int = 30):
    """Delete persisted sessions older than max_age_days."""
    if _using_postgres():
        return _pg_cleanup(max_age_days)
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
