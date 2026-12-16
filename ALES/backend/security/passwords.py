"""
passwords.py — Secure password hashing for access codes.

Uses Argon2id (preferred) or bcrypt as fallback for hashing access codes.
Never stores plaintext access codes.
"""
import hashlib
import logging
import secrets

# Try Argon2 first (most secure), fallback to bcrypt, then PBKDF2
try:
    from argon2 import PasswordHasher
    from argon2.exceptions import HashingError, InvalidHashError, VerifyMismatchError
    _HASHER: PasswordHasher | None = PasswordHasher(
        time_cost=3,        # iterations
        memory_cost=65536,  # 64 MB
        parallelism=2,
        hash_len=32,
        salt_len=16
    )
    _HASH_METHOD = "argon2id"
except ImportError:
    try:
        import bcrypt
        _HASHER = None
        _HASH_METHOD = "bcrypt"
    except ImportError:
        _HASHER = None
        _HASH_METHOD = "pbkdf2"
        VerifyMismatchError = None  # type: ignore[assignment,misc]
        InvalidHashError = None  # type: ignore[assignment,misc]
        HashingError = None  # type: ignore[assignment,misc]

logger = logging.getLogger(__name__)


def hash_access_code(code: str) -> str:
    """
    Hash an access code using the best available algorithm.

    Returns: hash string with algorithm prefix
    Format: $argon2id$... or $bcrypt$... or $pbkdf2$...
    """
    if not code:
        raise ValueError("Access code cannot be empty")

    code = code.strip()
    if not code:
        raise ValueError("Access code cannot be empty")

    if _HASH_METHOD == "argon2id":
        assert _HASHER is not None
        return f"$argon2id${_HASHER.hash(code)}"
    elif _HASH_METHOD == "bcrypt":
        salt = bcrypt.gensalt(rounds=12)
        hashed = bcrypt.hashpw(code.encode('utf-8'), salt)
        return f"$bcrypt${hashed.decode('ascii')}"
    else:
        # PBKDF2 fallback
        salt = secrets.token_bytes(16)
        dk = hashlib.pbkdf2_hmac('sha256', code.encode('utf-8'), salt, 100_000)
        return f"$pbkdf2${salt.hex()}${dk.hex()}"


def verify_access_code(code: str, stored_hash: str) -> bool:
    """
    Verify an access code against a stored hash.

    Handles all supported hash formats.
    """
    if not code or not stored_hash:
        return False

    code = code.strip()
    if not code:
        return False

    if stored_hash.startswith("$argon2id$"):
        if _HASH_METHOD != "argon2id":
            return False
        assert _HASHER is not None
        try:
            return _HASHER.verify(stored_hash[10:], code)
        except VerifyMismatchError:
            return False
        except (InvalidHashError, HashingError) as e:
            logger.debug("Argon2id verification error: %s", e)
            return False

    elif stored_hash.startswith("$bcrypt$"):
        if _HASH_METHOD != "bcrypt":
            return False
        try:
            return bcrypt.checkpw(code.encode('utf-8'), stored_hash[8:].encode('ascii'))
        except (ValueError, TypeError, OSError) as e:
            logger.debug("Bcrypt verification failed: %s", e)
            return False

    elif stored_hash.startswith("$pbkdf2$"):
        try:
            parts = stored_hash.split("$")
            if len(parts) != 4:
                return False
            salt = bytes.fromhex(parts[2])
            expected_dk = bytes.fromhex(parts[3])
            dk = hashlib.pbkdf2_hmac('sha256', code.encode('utf-8'), salt, 100_000)
            return secrets.compare_digest(dk, expected_dk)
        except (ValueError, TypeError) as e:
            logger.debug("PBKDF2 verification failed: %s", e)
            return False

    return False


def needs_rehash(stored_hash: str) -> bool:
    """Check if a stored hash needs rehashing (algorithm changed or params updated)."""
    return (
        (_HASH_METHOD == "argon2id" and not stored_hash.startswith("$argon2id$"))
        or (_HASH_METHOD == "bcrypt" and not stored_hash.startswith("$bcrypt$"))
        or (_HASH_METHOD == "pbkdf2" and not stored_hash.startswith("$pbkdf2$"))
    )


def _verify_hash_any(code: str, stored_hash: str) -> bool:
    """Verify code against hash using the hash's algorithm (for migration)."""
    if not code or not stored_hash:
        return False

    code = code.strip()
    if not code:
        return False

    if stored_hash.startswith("$argon2id$"):
        try:
            from argon2 import PasswordHasher
            from argon2.exceptions import HashingError as Argon2HashingError
            from argon2.exceptions import InvalidHashError as Argon2InvalidHashError
            from argon2.exceptions import (
                VerifyMismatchError as Argon2VerifyMismatchError,
            )
            hasher = PasswordHasher(
                time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16
            )
            return hasher.verify(stored_hash[10:], code)
        except Argon2VerifyMismatchError:
            return False
        except (Argon2InvalidHashError, Argon2HashingError) as e:
            logger.debug("Argon2id verification (migration) error: %s", e)
            return False

    elif stored_hash.startswith("$bcrypt$"):
        try:
            import bcrypt
            return bcrypt.checkpw(code.encode('utf-8'), stored_hash[8:].encode('ascii'))
        except (ValueError, TypeError, OSError) as e:
            logger.debug("Bcrypt verification (migration) failed: %s", e)
            return False

    elif stored_hash.startswith("$pbkdf2$"):
        try:
            import hashlib
            import secrets
            parts = stored_hash.split("$")
            if len(parts) != 4:
                return False
            salt = bytes.fromhex(parts[2])
            expected_dk = bytes.fromhex(parts[3])
            dk = hashlib.pbkdf2_hmac('sha256', code.encode('utf-8'), salt, 100_000)
            return secrets.compare_digest(dk, expected_dk)
        except (ValueError, TypeError) as e:
            logger.debug("PBKDF2 verification (migration) failed: %s", e)
            return False

    return False


def migrate_hash(code: str, old_hash: str) -> str:
    """Re-hash an access code with current algorithm."""
    if _verify_hash_any(code, old_hash):
        return hash_access_code(code)
    raise ValueError("Code does not match old hash")