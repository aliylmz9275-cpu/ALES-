"""
auth.py — Authentication and authorization for ALES.

Provides:
- JWT token generation and validation
- Session management
- API key encryption/decryption
- Request-scoped configuration
- User isolation
"""
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import jwt as jwt_module
    jwt = jwt_module
else:
    try:
        import jwt as jwt_module
    except ImportError:
        jwt_module = None
    jwt = jwt_module  # type: ignore[assignment]

# ─── CONSTANTS ───
# JWT secret must be at least 32 bytes (256 bits) for HS256 per RFC 7518
# In production, set ALES_JWT_SECRET environment variable with a secure random value

from config_manager import get_appdata_dir, get_provider_keys
from security.crypto import decrypt_data, encrypt_data, is_encrypted
from security.passwords import verify_access_code

# JWT secret: ALES_JWT_SECRET environment variable wins. Otherwise a generated
# secret is persisted once in AppData (ales_jwt_secret) so tokens stay valid
# across restarts. Render free-tier disk resets still invalidate tokens --
# accepted; the user simply logs in again.
_JWT_SECRET_FILE = get_appdata_dir() / 'ales_jwt_secret'


def _load_jwt_secret() -> str:
    env = os.getenv("ALES_JWT_SECRET", "").strip()
    if env:
        return env
    try:
        if _JWT_SECRET_FILE.is_file():
            secret = _JWT_SECRET_FILE.read_text(encoding="utf-8").strip()
            if secret:
                return secret
    except OSError:
        pass
    secret = secrets.token_urlsafe(32)
    try:
        _JWT_SECRET_FILE.write_text(secret, encoding="utf-8")
    except OSError:
        pass
    return secret


JWT_SECRET_KEY = _load_jwt_secret()
JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24
SESSION_CLEANUP_INTERVAL = 3600  # 1 hour

logger = logging.getLogger(__name__)

# ─── IN-MEMORY SESSION STORE ───
# In production, use Redis or database
_active_sessions: dict[str, dict[str, Any]] = {}
_session_data: dict[str, dict[str, Any]] = {}  # session_id -> {user_id, cwd, todos, config, created_at, last_access}


@dataclass
class UserContext:
    """Per-request user context with isolated configuration."""
    user_id: str
    session_id: str
    access_code_hash: str
    profile_name: str
    encrypted_keys: dict[str, str] = field(default_factory=dict)
    cwd: str = ""
    todos: list[dict[str, Any]] = field(default_factory=list)
    conversation_history: list[dict[str, Any]] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    last_access: float = field(default_factory=time.time)

    def get_decrypted_keys(self) -> dict[str, str]:
        """Get decrypted API keys for this session."""
        keys = {}
        for k, v in self.encrypted_keys.items():
            if v and is_encrypted(v):
                try:
                    keys[k] = decrypt_data(v)
                except Exception as e:  # InvalidTag etc. — key can't be decrypted
                    logger.debug("Failed to decrypt key %s: %s", k, e)
                    keys[k] = ""
            else:
                keys[k] = v or ""
        return keys


def generate_session_id() -> str:
    """Generate a cryptographically secure session ID."""
    return secrets.token_urlsafe(32)


def create_session(user_id: str, access_code_hash: str, profile_name: str,
                   encrypted_keys: dict[str, str], cwd: str) -> str:
    """Create a new user session."""
    session_id = generate_session_id()
    _active_sessions[session_id] = {
        "user_id": user_id,
        "access_code_hash": access_code_hash,
        "profile_name": profile_name,
        "encrypted_keys": encrypted_keys,
        "cwd": cwd,
        "created_at": time.time(),
        "last_access": time.time(),
    }
    _session_data[session_id] = {
        "user_id": user_id,
        "cwd": cwd,
        "todos": [],
        "conversation_history": [],
        "config": {},
    }
    return session_id


def get_session(session_id: str) -> dict[str, Any] | None:
    """Get session data by ID."""
    session = _active_sessions.get(session_id)
    if session:
        session["last_access"] = time.time()
    return session


def get_session_data(session_id: str) -> dict[str, Any] | None:
    """Get extended session data (cwd, todos, etc.)."""
    data = _session_data.get(session_id)
    if data:
        data["last_access"] = time.time()
    return data


def update_session_data(session_id: str, updates: dict[str, Any]) -> bool:
    """Update session data."""
    if session_id in _session_data:
        _session_data[session_id].update(updates)
        _session_data[session_id]["last_access"] = time.time()
        return True
    return False


def delete_session(session_id: str) -> bool:
    """Delete a session."""
    deleted = False
    if session_id in _active_sessions:
        del _active_sessions[session_id]
        deleted = True
    if session_id in _session_data:
        del _session_data[session_id]
        deleted = True
    return deleted


def cleanup_expired_sessions(max_age: int = 86400) -> int:
    """Remove sessions older than max_age seconds."""
    now = time.time()
    expired = [
        sid for sid, sess in _active_sessions.items()
        if now - sess.get("last_access", 0) > max_age
    ]
    for sid in expired:
        delete_session(sid)
    return len(expired)


def get_user_sessions(user_id: str) -> list[str]:
    """Get all session IDs for a user."""
    return [
        sid for sid, sess in _active_sessions.items()
        if sess.get("user_id") == user_id
    ]


def update_user_sessions_profile(
    user_id: str,
    profile_name: str | None = None,
    encrypted_keys: dict[str, str] | None = None,
) -> int:
    """Keep active in-memory sessions in sync after profile/key updates."""
    updated = 0
    for sid in get_user_sessions(user_id):
        sess = _active_sessions.get(sid)
        if not sess:
            continue
        if profile_name:
            sess["profile_name"] = profile_name
        if encrypted_keys is not None:
            sess["encrypted_keys"] = dict(encrypted_keys)
        sess["last_access"] = time.time()
        updated += 1
    return updated


# ─── JWT TOKEN HANDLING ───
def create_access_token(user_id: str, session_id: str, expires_delta: timedelta | None = None) -> str:
    """Create a JWT access token."""
    if jwt is None:
        raise RuntimeError("PyJWT not installed. Run: pip install PyJWT")

    expire = datetime.now(UTC) + (expires_delta or timedelta(hours=JWT_EXPIRY_HOURS))
    payload = {
        "sub": user_id,
        "sid": session_id,
        "exp": expire,
        "iat": datetime.now(UTC),
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any] | None:
    """Decode and validate a JWT access token."""
    if jwt is None:
        return None
    try:
        payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError as e:
        logger.debug("Invalid JWT token: %s", e)
        return None


# ─── AUTHORIZATION ───
def check_profile_ownership(session_id: str, access_code: str) -> bool:
    """Verify that the session owns the given access code."""
    session = get_session(session_id)
    if not session:
        return False
    return verify_access_code(access_code, session.get("access_code_hash", ""))


def get_user_context(session_id: str) -> UserContext | None:
    """Get a UserContext for the given session."""
    session = get_session(session_id)
    data = get_session_data(session_id)
    if not session or not data:
        return None

    return UserContext(
        user_id=session["user_id"],
        session_id=session_id,
        access_code_hash=session["access_code_hash"],
        profile_name=session["profile_name"],
        encrypted_keys=session.get("encrypted_keys", {}),
        cwd=data.get("cwd", session.get("cwd", "")),
        todos=data.get("todos", []),
        conversation_history=data.get("conversation_history", []),
        created_at=session.get("created_at", time.time()),
        last_access=session.get("last_access", time.time()),
    )


def set_user_cwd(session_id: str, cwd: str) -> bool:
    """Update user's working directory."""
    session = get_session(session_id)
    if session:
        session["cwd"] = cwd
    return update_session_data(session_id, {"cwd": cwd})


def get_user_cwd(session_id: str) -> str:
    """Get user's working directory."""
    data = get_session_data(session_id)
    if data and data.get("cwd"):
        return data["cwd"]
    session = get_session(session_id)
    return session.get("cwd", "") if session else ""


def set_user_todos(session_id: str, todos: list[dict[str, Any]]) -> bool:
    """Update user's todo list."""
    return update_session_data(session_id, {"todos": todos})


def get_user_todos(session_id: str) -> list[dict[str, Any]]:
    """Get user's todo list."""
    data = get_session_data(session_id)
    return data.get("todos", []) if data else []


def add_conversation_message(session_id: str, message: dict[str, Any]) -> bool:
    """Add a message to user's conversation history."""
    data = get_session_data(session_id)
    if not data:
        return False
    history = data.get("conversation_history", [])
    history.append(message)
    # Keep last 50 messages
    if len(history) > 50:
        history = history[-50:]
    return update_session_data(session_id, {"conversation_history": history})


def get_conversation_history(session_id: str, limit: int = 20) -> list[dict[str, Any]]:
    """Get user's conversation history."""
    data = get_session_data(session_id)
    if not data:
        return []
    history = data.get("conversation_history", [])
    return history[-limit:] if limit else history


# ─── API KEY MANAGEMENT ───
def encrypt_user_keys(keys: dict[str, str]) -> dict[str, str]:
    """Encrypt all API keys for storage."""
    encrypted = {}
    for k, v in keys.items():
        if v and v.strip():
            encrypted[k] = encrypt_data(v.strip())
        else:
            encrypted[k] = ""
    return encrypted


def decrypt_user_keys(encrypted_keys: dict[str, str]) -> dict[str, str]:
    """Decrypt all API keys for use."""
    decrypted = {}
    for k, v in encrypted_keys.items():
        if v and is_encrypted(v):
            try:
                decrypted[k] = decrypt_data(v)
            except Exception as e:  # InvalidTag etc. — key can't be decrypted
                logger.debug("Failed to decrypt key %s: %s", k, e)
                decrypted[k] = ""
        else:
            decrypted[k] = v or ""
    return decrypted


def get_effective_keys(session_id: str) -> dict[str, str]:
    """Get effective API keys for a session (from profile + config override).

    Session keys (encrypted profile) take precedence. Keys that are missing
    from the session are filled from environment variables so cloud/Render
    deployments (provider keys set as Render env vars) work without the user
    saving keys in the UI. Key values are never logged.
    """
    context = get_user_context(session_id)
    # Start with profile keys (empty when the session is dead / missing, e.g.
    # after a redeploy wipes in-memory sessions); env keys are still filled
    # below so cloud provider keys keep working without a stored profile.
    keys = context.get_decrypted_keys() if context else {}

    # Override with config (if any)
    data = get_session_data(session_id)
    if data and data.get("config"):
        config_keys = data["config"]
        for k, v in config_keys.items():
            # Config can hold non-key values (personality, selected_model dict,
            # active_project); only string values can be API keys.
            if isinstance(v, str) and v and v.strip():
                keys[k] = v.strip()

    # Fill missing keys from environment (cloud Render env vars)
    for name, val in get_provider_keys().items():
        if not keys.get(name):
            keys[name] = val

    return keys