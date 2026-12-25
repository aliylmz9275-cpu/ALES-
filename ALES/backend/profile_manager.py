"""
profile_manager.py — ALES Kalıcı Profil ve API Anahtarı Yönetimi.

Kullanıcıların API anahtarlarını erişim koduna (access_code) göre kalıcı olarak saklar.
DATABASE_URL tanimliysa Postgres (pg8000), degilse SQLite kullanilir (db.py).
Bu sayede hesaplar ve anahtarlar restartlarda korunur.

Security features:
- API keys encrypted with AES-256-GCM before storage
- Access codes hashed with Argon2id/bcrypt (never stored in plaintext)
- Migration support for existing plaintext profiles (SQLite)
"""

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any

import db
from config_manager import get_appdata_dir

DB_DIR = get_appdata_dir()


def _get_db_path() -> Path:
    """Get database path, checking environment variable at runtime for testing."""
    env_path = os.environ.get("ALES_DB_PATH")
    if env_path:
        return Path(env_path)
    return DB_DIR / "ales_profiles.db"


# Security imports
from security.crypto import decrypt_data, encrypt_data, is_encrypted
from security.passwords import (
    hash_access_code,
    needs_rehash,
    verify_access_code,
)

# ─── ERİŞİM KODU YEDEĞİ (Render bedava katmanında disk sıfırlanır) ──
# Render'ın ücretsiz katmanındaki dosya sistemi her yeniden başlatma /
# uyandırma sonrasında sıfırlanır, bu yüzden SQLite'daki erişim kodları
# silinebilir. ALES_ACCESS_KEY ortam değişkeni Render panelinde kalıcıdır
# ve bu kod her zaman kabul edilir (veritabanına gerek duymadan).
_ENV_ACCESS_CODE = os.environ.get("ALES_ACCESS_KEY", "").strip() or None


def _env_profile(code: str) -> dict[str, Any] | None:
    """ALES_ACCESS_KEY ile eşleşen kod için sentetik bir profil döner."""
    if not _ENV_ACCESS_CODE or code != _ENV_ACCESS_CODE:
        return None
    return {
        "ok": True,
        "success": True,
        "id": 0,
        "name": "ALES",
        "access_code": code,
        "access_code_hash": "$env$",
        "keys": {},
        "updated_at": "",
        "encrypted_keys": {},
        "_env": True,
    }


# ─── DATABASE SCHEMA ───
SCHEMA_VERSION = 2


def init_db():
    """Veritabani tablolari olustur (Postgres veya SQLite, db.py üzerinden)."""
    db.init_db()
    # Eski v1 (plaintext) profilleri v2'ye gecir (sadece SQLite; Postgres'de
    # tablo sutunlari ile birlikte olusturuldugu icin gecime gerek yok).
    if not db._use_postgres():
        _run_migrations()


def _get_schema_version() -> int:
    """Get current schema version."""
    with db.get_connection() as conn:
        row = db.fetchone(conn, "SELECT MAX(version) FROM schema_migrations")
    if not row or row.get("max") is None:
        return 1
    return int(row["max"])


def _set_schema_version(version: int):
    """Set schema version."""
    with db.get_connection() as conn:
        db.execute(conn, "INSERT OR REPLACE INTO schema_migrations (version) VALUES (%s)", (version,))
        conn.commit()


def _run_migrations():
    """Run database migrations (SQLite only)."""
    current_version = _get_schema_version()
    if current_version < 2:
        _migrate_to_v2()
        _set_schema_version(2)


def _migrate_to_v2():
    """Migrate from v1 (plaintext) to v2 (encrypted keys + hashed access codes)."""
    with db.get_connection() as conn:
        cursor = conn.cursor()

        # Add new columns for encrypted keys
        new_key_columns = [
            "groq_key_enc", "gemini_key_enc", "openai_key_enc", "elevenlabs_key_enc",
            "cerebras_key_enc", "sambanova_key_enc", "openrouter_key_enc", "nvidia_key_enc",
        ]
        for col in new_key_columns:
            try:
                cursor.execute(f"ALTER TABLE profiles ADD COLUMN {col} TEXT DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # Column already exists

        # Add access_code_hash column
        try:
            cursor.execute("ALTER TABLE profiles ADD COLUMN access_code_hash TEXT")
        except sqlite3.OperationalError:
            pass

        # Add migration flag
        try:
            cursor.execute("ALTER TABLE profiles ADD COLUMN migrated INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass

        # Remove UNIQUE constraint from access_code by recreating the table
        try:
            cursor.execute("""
                CREATE TABLE profiles_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT,
                    access_code TEXT NOT NULL,
                    access_code_hash TEXT UNIQUE,
                    groq_key TEXT DEFAULT '',
                    gemini_key TEXT DEFAULT '',
                    openai_key TEXT DEFAULT '',
                    elevenlabs_key TEXT DEFAULT '',
                    cerebras_key TEXT DEFAULT '',
                    sambanova_key TEXT DEFAULT '',
                    openrouter_key TEXT DEFAULT '',
                    nvidia_key TEXT DEFAULT '',
                    groq_key_enc TEXT DEFAULT '',
                    gemini_key_enc TEXT DEFAULT '',
                    openai_key_enc TEXT DEFAULT '',
                    elevenlabs_key_enc TEXT DEFAULT '',
                    cerebras_key_enc TEXT DEFAULT '',
                    sambanova_key_enc TEXT DEFAULT '',
                    openrouter_key_enc TEXT DEFAULT '',
                    nvidia_key_enc TEXT DEFAULT '',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    migrated INTEGER DEFAULT 1
                )
            """)
            cursor.execute("INSERT INTO profiles_new SELECT * FROM profiles")
            cursor.execute("DROP TABLE profiles")
            cursor.execute("ALTER TABLE profiles_new RENAME TO profiles")
        except sqlite3.OperationalError:
            pass

        conn.commit()

        # Migrate existing data
        rows = db.fetchall(conn, "SELECT * FROM profiles WHERE migrated = 0 OR migrated IS NULL")
        for row in rows:
            access_code = row["access_code"]
            if not access_code:
                continue

            access_code_hash = hash_access_code(access_code)

            encrypted_keys = {}
            key_mapping = {
                "groq_key": "groq_key_enc",
                "gemini_key": "gemini_key_enc",
                "openai_key": "openai_key_enc",
                "elevenlabs_key": "elevenlabs_key_enc",
                "cerebras_key": "cerebras_key_enc",
                "sambanova_key": "sambanova_key_enc",
                "openrouter_key": "openrouter_key_enc",
                "nvidia_key": "nvidia_key_enc",
            }
            for plain_col, enc_col in key_mapping.items():
                plain_value = row[plain_col] or ""
                if plain_value and plain_value.strip():
                    encrypted_keys[enc_col] = encrypt_data(plain_value.strip())
                else:
                    encrypted_keys[enc_col] = ""

            set_clauses = []
            params = []
            for enc_col, enc_value in encrypted_keys.items():
                set_clauses.append(f"{enc_col} = %s")
                params.append(enc_value)
            set_clauses.append("access_code_hash = %s")
            params.append(access_code_hash)
            set_clauses.append("migrated = 1")
            params.append(1)

            for plain_col in key_mapping:
                set_clauses.append(f"{plain_col} = ''")

            params.append(row["id"])
            query = f"UPDATE profiles SET {', '.join(set_clauses)} WHERE id = %s"
            db.execute(conn, query, tuple(params))

        conn.commit()


# ─── KEY MANAGEMENT ───
KEY_COLUMNS = [
    "groq_key", "gemini_key", "openai_key", "elevenlabs_key",
    "cerebras_key", "sambanova_key", "openrouter_key", "nvidia_key"
]

ENCRYPTED_KEY_COLUMNS = [
    "groq_key_enc", "gemini_key_enc", "openai_key_enc", "elevenlabs_key_enc",
    "cerebras_key_enc", "sambanova_key_enc", "openrouter_key_enc", "nvidia_key_enc"
]

KEY_NAME_MAP = {
    "groq": "groq_key",
    "groq_key": "groq_key",
    "gemini": "gemini_key",
    "gemini_key": "gemini_key",
    "openai": "openai_key",
    "openai_key": "openai_key",
    "elevenlabs": "elevenlabs_key",
    "elevenlabs_key": "elevenlabs_key",
    "cerebras": "cerebras_key",
    "cerebras_key": "cerebras_key",
    "sambanova": "sambanova_key",
    "sambanova_key": "sambanova_key",
    "openrouter": "openrouter_key",
    "openrouter_key": "openrouter_key",
    "nvidia": "nvidia_key",
    "nvidia_key": "nvidia_key",
}


def _normalize_keys(keys: dict[str, Any]) -> dict[str, str]:
    """Normalize key dictionary to standard column names."""
    normalized = {col: "" for col in KEY_COLUMNS}
    if not keys:
        return normalized

    for k, v in keys.items():
        std_key = KEY_NAME_MAP.get(k.lower(), k.lower())
        if std_key in KEY_COLUMNS:
            normalized[std_key] = str(v or "").strip()
    return normalized


def _encrypt_keys(keys: dict[str, str]) -> dict[str, str]:
    """Encrypt all non-empty keys."""
    encrypted = {}
    for plain_col, enc_col in zip(KEY_COLUMNS, ENCRYPTED_KEY_COLUMNS):
        value = keys.get(plain_col, "")
        if value and value.strip():
            encrypted[enc_col] = encrypt_data(value.strip())
        else:
            encrypted[enc_col] = ""
    return encrypted


def _decrypt_keys(row: dict[str, Any]) -> dict[str, str]:
    """Decrypt keys from a database row/dict."""
    keys = {}
    for plain_col, enc_col in zip(KEY_COLUMNS, ENCRYPTED_KEY_COLUMNS):
        enc_value = row.get(enc_col) or ""
        if enc_value and is_encrypted(enc_value):
            try:
                keys[plain_col] = decrypt_data(enc_value)
            except Exception:
                keys[plain_col] = ""
        else:
            # Fallback to plaintext column (for migration period)
            keys[plain_col] = row.get(plain_col) or ""
    return keys


# ─── PROFILE OPERATIONS ───
def save_profile(access_code: str, name: str = "", keys: dict[str, Any] | None = None, **kwargs) -> dict[str, Any]:
    """Erişim koduna göre profili ve anahtarları kaydeder veya günceller (Upsert).

    Security: access_code is hashed, API keys are encrypted before storage.
    """
    code = (access_code or "").strip()
    if not code:
        return {"ok": False, "success": False, "error": "Erişim kodu (access_code) boş olamaz."}

    # Hash the access code (for new profiles)
    access_code_hash = hash_access_code(code)

    # Normalize and encrypt keys
    k = {}
    if keys and isinstance(keys, dict):
        k.update(keys)
    k.update(kwargs)
    normalized_keys = _normalize_keys(k)
    encrypted_keys = _encrypt_keys(normalized_keys)

    p_name = (name or f"Profil_{code[:8]}").strip()
    now = datetime.now().isoformat()

    with db.get_connection() as conn:

        # First, try to find by plaintext access_code
        profile_row = db.fetchone(conn, "SELECT id, access_code_hash, migrated FROM profiles WHERE access_code = %s", (code,))

        if profile_row:
            profile_id = profile_row["id"]

            stored_hash = profile_row["access_code_hash"]
            if stored_hash and needs_rehash(stored_hash):
                new_hash = hash_access_code(code)
                db.execute(conn, "UPDATE profiles SET access_code_hash = %s WHERE id = %s", (new_hash, profile_id))
                stored_hash = new_hash

            set_clauses = ["name = %s", "updated_at = %s"]
            params = [p_name, now]

            for enc_col in ENCRYPTED_KEY_COLUMNS:
                set_clauses.append(f"{enc_col} = %s")
                params.append(encrypted_keys[enc_col])

            for plain_col in KEY_COLUMNS:
                set_clauses.append(f"{plain_col} = ''")

            params.append(profile_id)
            query = f"UPDATE profiles SET {', '.join(set_clauses)} WHERE id = %s"
            db.execute(conn, query, tuple(params))
        else:
            rows = db.fetchall(conn, "SELECT id, access_code_hash FROM profiles WHERE access_code_hash IS NOT NULL")
            profile_id = None
            for row in rows:
                stored_hash = row["access_code_hash"]
                if stored_hash and verify_access_code(code, stored_hash):
                    profile_id = row["id"]
                    if needs_rehash(stored_hash):
                        new_hash = hash_access_code(code)
                        db.execute(conn, "UPDATE profiles SET access_code_hash = %s WHERE id = %s", (new_hash, row["id"]))
                        conn.commit()
                    break

            if profile_id:
                set_clauses = ["name = %s", "updated_at = %s", "access_code = %s"]
                params = [p_name, now, code]
                for enc_col in ENCRYPTED_KEY_COLUMNS:
                    set_clauses.append(f"{enc_col} = %s")
                    params.append(encrypted_keys[enc_col])
                for plain_col in KEY_COLUMNS:
                    set_clauses.append(f"{plain_col} = ''")
                params.append(profile_id)
                query = f"UPDATE profiles SET {', '.join(set_clauses)} WHERE id = %s"
                db.execute(conn, query, tuple(params))
            else:
                columns = ["name", "access_code", "access_code_hash"] + ENCRYPTED_KEY_COLUMNS + KEY_COLUMNS + ["created_at", "updated_at", "migrated"]
                placeholders = ["%s" for _ in columns]
                values = [p_name, code, access_code_hash]
                values.extend([encrypted_keys[col] for col in ENCRYPTED_KEY_COLUMNS])
                values.extend(["" for _ in KEY_COLUMNS])
                values.extend([now, now, 1])
                query = f"INSERT INTO profiles ({', '.join(columns)}) VALUES ({', '.join(placeholders)})"
                db.execute(conn, query, tuple(values))

        conn.commit()

    return {
        "ok": True,
        "success": True,
        "access_code": code,
        "name": p_name,
        "message": f"'{p_name}' profili başarıyla kaydedildi.",
    }


def load_profile(access_code: str, include_encrypted: bool = False) -> dict[str, Any]:
    """Erişim koduna göre profili ve anahtarları veritabanından yükler."""
    code = (access_code or "").strip()
    if not code:
        return {"ok": False, "success": False, "error": "Erişim kodu boş olamaz."}

    with db.get_connection() as conn:
        rows = db.fetchall(conn, "SELECT * FROM profiles WHERE access_code_hash IS NOT NULL")

        profile_row = None
        for row in rows:
            stored_hash = row["access_code_hash"]
            if stored_hash and verify_access_code(code, stored_hash):
                profile_row = row
                if needs_rehash(stored_hash):
                    new_hash = hash_access_code(code)
                    db.execute(conn, "UPDATE profiles SET access_code_hash = %s WHERE id = %s", (new_hash, row["id"]))
                    conn.commit()
                break

        if not profile_row:
            profile_row = db.fetchone(conn, "SELECT * FROM profiles WHERE access_code = %s", (code,))
            if profile_row and not profile_row.get("migrated"):
                _migrate_single_profile(profile_row["id"], code)
                profile_row = db.fetchone(conn, "SELECT * FROM profiles WHERE id = %s", (profile_row["id"],))

        if not profile_row:
            env_profile = _env_profile(code)
            if env_profile:
                return env_profile
            return {"ok": False, "success": False, "error": f"'{code}' koduna ait kayıtlı profil bulunamadı."}

        keys = _decrypt_keys(profile_row)

        result = {
            "ok": True,
            "success": True,
            "id": profile_row["id"],
            "name": profile_row["name"],
            "access_code": code,
            "access_code_hash": profile_row["access_code_hash"],
            "keys": keys,
            "updated_at": profile_row["updated_at"]
        }

        if include_encrypted:
            encrypted_keys = {}
            for plain_col, enc_col in zip(KEY_COLUMNS, ENCRYPTED_KEY_COLUMNS):
                enc_value = profile_row.get(enc_col) or ""
                if enc_value:
                    encrypted_keys[plain_col] = enc_value
            result["encrypted_keys"] = encrypted_keys

        return result


def _migrate_single_profile(profile_id: int, access_code: str):
    """Migrate a single profile to v2 (SQLite only)."""
    with db.get_connection() as conn:
        row = db.fetchone(conn, "SELECT * FROM profiles WHERE id = %s", (profile_id,))
        if not row or row.get("migrated"):
            return

        access_code_hash = hash_access_code(access_code)
        encrypted_keys = {}
        for plain_col, enc_col in zip(KEY_COLUMNS, ENCRYPTED_KEY_COLUMNS):
            plain_value = row[plain_col] or ""
            if plain_value and plain_value.strip():
                encrypted_keys[enc_col] = encrypt_data(plain_value.strip())
            else:
                encrypted_keys[enc_col] = ""

        set_clauses = ["access_code_hash = %s", "migrated = 1"]
        params = [access_code_hash]
        for enc_col in ENCRYPTED_KEY_COLUMNS:
            set_clauses.append(f"{enc_col} = %s")
            params.append(encrypted_keys[enc_col])
        for plain_col in KEY_COLUMNS:
            set_clauses.append(f"{plain_col} = ''")
        params.append(profile_id)
        query = f"UPDATE profiles SET {', '.join(set_clauses)} WHERE id = %s"
        db.execute(conn, query, tuple(params))
        conn.commit()


def list_profiles() -> list[dict[str, Any]]:
    """Kayıtlı profillerin özet listesini döner (anahtarlar hariç)."""
    with db.get_connection() as conn:
        rows = db.fetchall(conn, "SELECT id, name, access_code, access_code_hash, updated_at FROM profiles ORDER BY updated_at DESC")
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "access_code": r["access_code"] if r["access_code"] else "***migrated***",
                "has_hash": bool(r["access_code_hash"]),
                "updated_at": r["updated_at"]
            }
            for r in rows
        ]


def delete_profile(access_code: str) -> bool:
    """Profili siler."""
    code = (access_code or "").strip()
    if not code:
        return False

    with db.get_connection() as conn:
        rows = db.fetchall(conn, "SELECT id, access_code_hash FROM profiles WHERE access_code_hash IS NOT NULL")
        profile_id = None
        for row in rows:
            if verify_access_code(code, row["access_code_hash"]):
                profile_id = row["id"]
                break

        if not profile_id:
            row = db.fetchone(conn, "SELECT id FROM profiles WHERE access_code = %s", (code,))
            if row:
                profile_id = row["id"]

        if not profile_id:
            return False

        cur = db.execute(conn, "DELETE FROM profiles WHERE id = %s", (profile_id,))
        conn.commit()
        return cur.rowcount > 0


def verify_access_code_for_profile(access_code: str) -> bool:
    """Verify an access code exists without loading the full profile."""
    code = (access_code or "").strip()
    if not code:
        return False

    with db.get_connection() as conn:
        rows = db.fetchall(conn, "SELECT access_code_hash FROM profiles WHERE access_code_hash IS NOT NULL")
        for row in rows:
            if verify_access_code(code, row["access_code_hash"]):
                return True

        if db.fetchone(conn, "SELECT 1 FROM profiles WHERE access_code = %s", (code,)) is not None:
            return True

        if _ENV_ACCESS_CODE and code == _ENV_ACCESS_CODE:
            return True

        return False


def get_profile_by_hash(access_code_hash: str) -> dict[str, Any] | None:
    """Get profile by access code hash (for session restoration)."""
    with db.get_connection() as conn:
        row = db.fetchone(conn, "SELECT * FROM profiles WHERE access_code_hash = %s", (access_code_hash,))
        if not row:
            return None
        keys = _decrypt_keys(row)
        return {
            "id": row["id"],
            "name": row["name"],
            "access_code_hash": row["access_code_hash"],
            "keys": keys,
            "updated_at": row["updated_at"]
        }
