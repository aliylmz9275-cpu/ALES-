"""
db.py — Veritabani soyutlama: Postgres (pg8000) when DATABASE_URL is set,
SQLite diger durumda.

Hesaplar (profiller) ve oturum verisi DATABASE_URL tanimlidirse Postgres'te,
degilse SQLite'da saklanir, bu sayede sunucu basitligindan kalmadan
veri restartlarda korunur.

Tum SQL %s (pg8000 "format" stili) placeholder kullanarak yazilir;
SQLite icin wrapper %s -> ? cevirir. Satirler her iki icin de dict
dondurulur, bu sadece callers'i degismez calismasini saglar.
"""
import json
import os
import re
import ssl
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    import pg8000

    _PG_AVAILABLE = True
except ImportError:  # pragma: no cover - pg8000 kurulu degilse SQLite'ya dur
    pg8000 = None  # type: ignore[assignment]
    _PG_AVAILABLE = False

from config_manager import get_appdata_dir

_DB_DIR = get_appdata_dir()
_PH = re.compile(r"%s")


def _parse_database_url(database_url: str) -> dict:
    """DATABASE_URL'yi pg8000.connect kwargs'una cevir.

    pg8000.connect() 'dsn' anahtarini kabul etmez; kullanici, sifre, host,
    port ve veritabani ayrı ayrı verilmelidir. Neon (serverless Postgres)
    TLS gerektirir, bu nedenle neon.* hostnamenin icin ssl_context eklenir.
    """
    parsed = urlparse(database_url)
    kwargs = {
        "user": parsed.username,
        "password": parsed.password,
        "host": parsed.hostname,
        "port": parsed.port or 5432,
        "database": parsed.path.lstrip("/") if parsed.path else None,
    }
    kwargs = {k: v for k, v in kwargs.items() if v is not None}
    hostname = (parsed.hostname or "").lower()
    if hostname.endswith(".neon.tech") or "neon" in hostname:
        kwargs["ssl_context"] = ssl.create_default_context()
    return kwargs


def _use_postgres() -> bool:
    """DATABASE_URL set ve pg8000 mevcutsa Postgres kullan."""
    return bool(os.environ.get("DATABASE_URL")) and _PG_AVAILABLE


def _adapt(sql: str) -> str:
    """Postgres'te %s'i aynen birak, SQLite'da ? ye cevir."""
    return sql if _use_postgres() else _PH.sub("?", sql)


@contextmanager
def get_connection():
    """DB-API baglanti dondur (Postgres veya SQLite). Tablolar ilk acis'ta
    olusturulur (CREATE TABLE IF NOT EXISTS)."""
    if _use_postgres():
        kwargs = _parse_database_url(os.environ["DATABASE_URL"])
        conn = pg8000.connect(**kwargs)  # type: ignore[union-attr]
        _create_schema(conn)
        try:
            yield conn
        finally:
            conn.close()
        return

    if os.environ.get("DATABASE_URL") and not _PG_AVAILABLE:
        print("[FATAL] DATABASE_URL is set but pg8000 is not installed. "
              "Install pg8000 (pip install pg8000) or unset DATABASE_URL.")
        raise SystemExit(1)

    path = Path(os.environ.get("ALES_DB_PATH", _DB_DIR / "ales_profiles.db"))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    _create_schema(conn)
    try:
        yield conn
    finally:
        conn.close()


def _create_schema(conn) -> None:
    """profiler, oturumlar ve schema_migrations tablolari olustur (IF NOT EXISTS)."""
    cur = conn.cursor()
    cur.execute(SCHEMA_MIGRATIONS_DDL)
    cur.execute(_profiles_ddl())
    cur.execute(SESSIONS_DDL)
    cur.execute(USER_STORE_DDL)
    if _use_postgres():
        cur.execute("ALTER TABLE sessions ADD COLUMN IF NOT EXISTS saved_at REAL;")
        cur.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS code_digest TEXT DEFAULT '';")
    else:
        sess_cols = {r[1] for r in cur.execute("PRAGMA table_info(sessions)").fetchall()}
        if "saved_at" not in sess_cols:
            cur.execute("ALTER TABLE sessions ADD COLUMN saved_at REAL;")
        prof_cols = {r[1] for r in cur.execute("PRAGMA table_info(profiles)").fetchall()}
        if "code_digest" not in prof_cols:
            cur.execute("ALTER TABLE profiles ADD COLUMN code_digest TEXT DEFAULT '';")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_profiles_access_code_hash ON profiles(access_code_hash);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_profiles_access_code ON profiles(access_code);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_profiles_code_digest ON profiles(code_digest);")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_user_store_user ON user_store(user_id);")
    conn.commit()


def fetchall(conn, sql: str, params=()) -> list[dict[str, Any]]:
    """Sorgu calistir, satirlari dict listesi olarak dondur."""
    cur = conn.cursor()
    cur.execute(_adapt(sql), tuple(params or ()))
    if _use_postgres():
        cols = [d[0] for d in cur.description] if cur.description else []
        return [dict(zip(cols, row)) for row in cur.fetchall()]
    return [dict(row) for row in cur.fetchall()]


def fetchone(conn, sql: str, params=()) -> dict[str, Any] | None:
    """Tek satir dict olarak dondur, yoksa None."""
    cur = conn.cursor()
    cur.execute(_adapt(sql), tuple(params or ()))
    if _use_postgres():
        cols = [d[0] for d in cur.description] if cur.description else []
        row = cur.fetchone()
        return dict(zip(cols, row)) if row else None
    row = cur.fetchone()
    return dict(row) if row else None


def execute(conn, sql: str, params=()):
    """Ifade calistir, imzayi dondur (commit cagrisani cagiran aidedir)."""
    cur = conn.cursor()
    cur.execute(_adapt(sql), tuple(params or ()))
    return cur


def lastrowid(cur) -> int | None:
    """Eklenen satir id'si; Postgres'te INSERT ... RETURNING kullanilir."""
    if _use_postgres():
        return None
    return cur.lastrowid


# ─── SCHEMA DDL ───
SESSIONS_DDL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    user_id TEXT,
    access_code_hash TEXT,
    profile_name TEXT,
    encrypted_keys TEXT DEFAULT '{}',
    cwd TEXT DEFAULT '',
    todos TEXT DEFAULT '[]',
    conversation_history TEXT DEFAULT '[]',
    config TEXT DEFAULT '{}',
    created_at REAL,
    last_access REAL,
    saved_at REAL
);
"""

SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
"""

# Kullanici bazli calisma alani: memory/projects/schedules/notifications
# artik tek bir JSON dosyasinda degil, user_store'da user_id ile ayrilir.
USER_STORE_DDL = """
CREATE TABLE IF NOT EXISTS user_store (
    user_id TEXT NOT NULL,
    store TEXT NOT NULL,
    data TEXT NOT NULL DEFAULT '[]',
    updated_at REAL,
    PRIMARY KEY (user_id, store)
);
"""


def _profiles_ddl() -> str:
    """profiler tablosu DDL'i; Postgres SERIAL, SQLite AUTOINCREMENT."""
    id_col = "id SERIAL PRIMARY KEY" if _use_postgres() else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    return f"""
CREATE TABLE IF NOT EXISTS profiles (
    {id_col},
    name TEXT,
    access_code TEXT NOT NULL,
    access_code_hash TEXT UNIQUE,
    groq_key TEXT DEFAULT '',
    gemini_key TEXT DEFAULT '',
    elevenlabs_key TEXT DEFAULT '',
    nvidia_key TEXT DEFAULT '',
    groq_key_enc TEXT DEFAULT '',
    gemini_key_enc TEXT DEFAULT '',
    elevenlabs_key_enc TEXT DEFAULT '',
    nvidia_key_enc TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    migrated INTEGER DEFAULT 1,
    code_digest TEXT DEFAULT ''
);
"""


def init_db():
    """profiler, oturumlar ve schema_migrations tablolari olustur (ik dialect'de de IF NOT EXISTS)."""
    with get_connection() as conn:
        _create_schema(conn)


# ─── KULLANICI BAZLI KALICI SAKLAYICI (user_store) ─────────────────────
# memory, projects, schedules, notifications her kullanici icin ayrı satirda
# saklanir (user_id, store) anahtarligiyle. Isletme mantigi config_manager'da
# durur; db catami asgari islevler sunar.

_USER_STORES = ("memory", "projects", "schedules", "notifications")


def get_user_store(user_id: str, store: str) -> Any:
    """user_store'dan bir kullaniciya ait kaydi dondur, yoksa None."""
    if store not in _USER_STORES:
        raise ValueError(f"bilinmeyen user_store: {store}")
    with get_connection() as conn:
        row = fetchone(conn, "SELECT data FROM user_store WHERE user_id=%s AND store=%s", (user_id, store))
    if not row:
        return None
    try:
        return json.loads(row["data"])
    except Exception:
        return None


def save_user_store(user_id: str, store: str, data: Any) -> None:
    """user_store kaydini ekler veya gunceller (upsert)."""
    if store not in _USER_STORES:
        raise ValueError(f"bilinmeyen user_store: {store}")
    payload = json.dumps(data, ensure_ascii=False)
    now = time.time()
    with get_connection() as conn:
        execute(conn,
            "INSERT INTO user_store (user_id, store, data, updated_at) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT(user_id, store) DO UPDATE SET data=%s, updated_at=%s",
            (user_id, store, payload, now, payload, now))
        conn.commit()


def get_user_memory(user_id: str) -> dict:
    data = get_user_store(user_id, "memory")
    return data if isinstance(data, dict) else {'short': [], 'fiverr_tasks': [], 'pending_approvals': []}


def save_user_memory(user_id: str, mem: dict) -> None:
    save_user_store(user_id, "memory", mem)


def get_user_projects(user_id: str) -> list:
    data = get_user_store(user_id, "projects")
    return data if isinstance(data, list) else []


def save_user_projects(user_id: str, projects: list) -> None:
    save_user_store(user_id, "projects", projects)


def get_user_schedules(user_id: str) -> list:
    data = get_user_store(user_id, "schedules")
    return data if isinstance(data, list) else []


def save_user_schedules(user_id: str, schedules: list) -> None:
    save_user_store(user_id, "schedules", schedules)


def get_user_notifications(user_id: str) -> list:
    data = get_user_store(user_id, "notifications")
    return data if isinstance(data, list) else []


def save_user_notifications(user_id: str, notifications: list) -> None:
    save_user_store(user_id, "notifications", notifications)


def append_user_notification(user_id: str, title: str, message: str,
                             schedule_id: str | None = None) -> dict:
    """Kullaniciya ozel bildirim ekler (zamanlayici tetiklemesi yollar buraya)."""
    notifs = list(get_user_notifications(user_id))
    item = {"id": str(int(time.time() * 1000)),
            "title": (title or "Hatirlatma").strip(),
            "message": (message or "").strip(),
            "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    if schedule_id:
        item["schedule_id"] = schedule_id
    notifs.insert(0, item)
    save_user_notifications(user_id, notifs[:200])
    return item


def get_all_schedules() -> list[dict]:
    """Butun kullanicilarin tum zamanlamalari; schedule icin user_id eklenmis.
    Zamanlayici dongusu icin (oturumsuz calisan is)."""
    with get_connection() as conn:
        rows = fetchall(conn, "SELECT user_id, data FROM user_store WHERE store=%s", ("schedules",))
    out: list[dict] = []
    for row in rows:
        try:
            items = json.loads(row["data"])
        except Exception:
            continue
        if not isinstance(items, list):
            continue
        for it in items:
            item = dict(it)
            item["user_id"] = row["user_id"]
            out.append(item)
    return out
