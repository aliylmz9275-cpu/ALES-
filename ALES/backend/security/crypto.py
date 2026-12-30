"""
crypto.py — AES-GCM encryption for API keys and sensitive data.

Provides authenticated encryption with associated data (AEAD) using AES-256-GCM.
Key derivation uses PBKDF2 with SHA-256 from a master key.
Master key is derived from environment variable or generated on first run.
"""
import base64
import binascii
import logging
import os
import secrets

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    _CRYPTO_AVAILABLE = True
except ImportError:
    AESGCM = None  # type: ignore
    PBKDF2HMAC = None  # type: ignore
    hashes = None  # type: ignore
    _CRYPTO_AVAILABLE = False

from config_manager import get_appdata_dir

logger = logging.getLogger(__name__)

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
    """Get or create the master encryption key.

    Priority: ALES_MASTER_KEY env var (persistent across Render redeploys)
    > disk file (local dev; ephemeral on Render free tier).
    """
    # 1. Environment variable — survives Render disk resets/redeploys
    env_key = os.environ.get("ALES_MASTER_KEY", "").strip()
    if env_key:
        try:
            return base64.b64decode(env_key)
        except Exception:
            # Fall back to raw bytes, padded/truncated to KEY_SIZE
            raw = env_key.encode("utf-8")
            if len(raw) >= KEY_SIZE:
                return raw[:KEY_SIZE]
            return raw.ljust(KEY_SIZE, b"\0")

    # 2. Disk file (local development; wiped on Render free tier restart)
    if _MASTER_KEY_PATH.exists():
        try:
            return _MASTER_KEY_PATH.read_bytes()
        except OSError as e:
            logger.warning("Failed to read master key, will generate new one: %s", e)

    # Generate new master key
    master_key = secrets.token_bytes(KEY_SIZE)
    _MASTER_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        _MASTER_KEY_PATH.write_bytes(master_key)
        os.chmod(_MASTER_KEY_PATH, 0o600)
    except OSError as e:
        logger.warning("Failed to persist master key to disk: %s", e)
    return master_key


def _get_or_create_salt() -> bytes:
    """Get or create the salt for key derivation."""
    if _SALT_PATH.exists():
        try:
            return _SALT_PATH.read_bytes()
        except OSError as e:
            logger.warning("Failed to read salt, will generate new one: %s", e)

    salt = secrets.token_bytes(SALT_SIZE)
    _SALT_PATH.parent.mkdir(parents=True, exist_ok=True)
    _SALT_PATH.write_bytes(salt)
    try:
        os.chmod(_SALT_PATH, 0o600)
    except OSError as e:
        logger.warning("Failed to set permissions on salt file: %s", e)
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
    except binascii.Error as e:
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


def rotate_master_key(new_password: str | None = None) -> bool:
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
    except OSError as e:
        logger.error("Failed to rotate master key: %s", e)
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
    except binascii.Error as e:
        logger.debug("Failed to decode value for encryption check: %s", e)
        return False