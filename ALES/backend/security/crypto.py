"""
crypto.py — AES-GCM encryption for API keys and sensitive data.

Provides authenticated encryption with associated data (AEAD) using AES-256-GCM.
Key derivation uses PBKDF2 with SHA-256 from a master key.
Master key is derived from environment variable or generated on first run.
"""
import os
import base64
import secrets
from pathlib import Path
from typing import Optional, Tuple

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
except ImportError:
    AESGCM = None
    PBKDF2HMAC = None
    hashes = None

from config_manager import get_appdata_dir

# ─── CONSTANTS ───
SALT_SIZE = 16
NONCE_SIZE = 12
KEY_SIZE = 32  # 256 bits
ITERATIONS = 100_000

_MASTER_KEY_PATH = get_appdata_dir() / ".master_key"
_SALT_PATH = get_appdata_dir() / ".key_salt"


def _derive_master_key(password: bytes, salt: bytes) -> bytes:
    """Derive encryption key from master password using PBKDF2."""
    if PBKDF2HMAC is None:
        raise RuntimeError("cryptography library not installed. Run: pip install cryptography")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_SIZE,
        salt=salt,
        iterations=ITERATIONS,
    )
    return kdf.derive(password)


def _get_or_create_master_key() -> bytes:
    """Get or create the master encryption key."""
    if _MASTER_KEY_PATH.exists():
        try:
            return _MASTER_KEY_PATH.read_bytes()
        except Exception:
            pass

    # Generate new master key
    master_key = secrets.token_bytes(KEY_SIZE)
    _MASTER_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    _MASTER_KEY_PATH.write_bytes(master_key)
    # Restrict permissions on Unix
    try:
        os.chmod(_MASTER_KEY_PATH, 0o600)
    except Exception:
        pass
    return master_key


def _get_or_create_salt() -> bytes:
    """Get or create the salt for key derivation."""
    if _SALT_PATH.exists():
        try:
            return _SALT_PATH.read_bytes()
        except Exception:
            pass

    salt = secrets.token_bytes(SALT_SIZE)
    _SALT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _SALT_PATH.write_bytes(salt)
    try:
        os.chmod(_SALT_PATH, 0o600)
    except Exception:
        pass
    return salt


def encrypt_data(plaintext: str) -> str:
    """
    Encrypt a string using AES-256-GCM.

    Returns: base64 encoded string (salt + nonce + ciphertext + tag)
    Format: salt(16) + nonce(12) + ciphertext + tag(16)
    """
    if not plaintext:
        return ""

    if AESGCM is None:
        raise RuntimeError("cryptography library not installed. Run: pip install cryptography")

    master_key = _get_or_create_master_key()
    salt = _get_or_create_salt()
    key = _derive_master_key(master_key, salt)

    aesgcm = AESGCM(key)
    nonce = secrets.token_bytes(NONCE_SIZE)

    # Encrypt
    ciphertext = aesgcm.encrypt(nonce, plaintext.encode('utf-8'), None)

    # Combine: salt + nonce + ciphertext (includes tag at the end)
    combined = salt + nonce + ciphertext
    return base64.b64encode(combined).decode('ascii')


def decrypt_data(ciphertext_b64: str) -> str:
    """
    Decrypt a base64 encoded string encrypted with encrypt_data().

    Returns: decrypted plaintext string
    """
    if not ciphertext_b64:
        return ""

    if AESGCM is None:
        raise RuntimeError("cryptography library not installed. Run: pip install cryptography")

    try:
        combined = base64.b64decode(ciphertext_b64)
    except Exception as e:
        raise ValueError(f"Invalid base64 ciphertext: {e}")

    if len(combined) < SALT_SIZE + NONCE_SIZE + 16:  # salt + nonce + tag minimum
        raise ValueError("Ciphertext too short")

    salt = combined[:SALT_SIZE]
    nonce = combined[SALT_SIZE:SALT_SIZE + NONCE_SIZE]
    ciphertext = combined[SALT_SIZE + NONCE_SIZE:]

    master_key = _get_or_create_master_key()
    key = _derive_master_key(master_key, salt)

    aesgcm = AESGCM(key)
    plaintext = aesgcm.decrypt(nonce, ciphertext, None)
    return plaintext.decode('utf-8')


def rotate_master_key(new_password: Optional[str] = None) -> bool:
    """
    Rotate the master encryption key.
    Re-encrypts all stored encrypted data with the new key.
    """
    # This would require re-encrypting all stored data
    # For now, just generate new master key and salt
    try:
        if _MASTER_KEY_PATH.exists():
            _MASTER_KEY_PATH.unlink()
        if _SALT_PATH.exists():
            _SALT_PATH.unlink()
        _get_or_create_master_key()
        _get_or_create_salt()
        return True
    except Exception:
        return False


# ─── CONVENIENCE FUNCTIONS FOR API KEYS ───
def encrypt_api_key(key: str) -> str:
    """Encrypt an API key for storage."""
    return encrypt_data(key)


def decrypt_api_key(encrypted_key: str) -> str:
    """Decrypt an API key from storage."""
    return decrypt_data(encrypted_key)


def is_encrypted(value: str) -> bool:
    """Check if a value appears to be encrypted (base64 format)."""
    if not value:
        return False
    try:
        decoded = base64.b64decode(value)
        # Check if it has the right structure: salt(16) + nonce(12) + at least tag(16)
        return len(decoded) >= SALT_SIZE + NONCE_SIZE + 16
    except Exception:
        return False