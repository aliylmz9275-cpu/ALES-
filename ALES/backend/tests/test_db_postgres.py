"""
test_db_postgres.py — P0-1: Postgres connection via pg8000.

Verifies that DATABASE_URL is parsed into individual pg8000.connect kwargs
(user/password/host/port/database) rather than passed as the unsupported
'dsn' keyword, and that an SSL context is supplied for Neon hosts.
"""
import os
import sys
import types
import unittest
from unittest.mock import patch, MagicMock

# Ensure backend dir is importable
sys.path.insert(0, os.path.dirname(__file__))


class FakePg8000:
    """Stand-in for pg8000 that records connect() kwargs without connecting."""
    def __init__(self):
        self.connect_kwargs = None
        self.connect_call_count = 0

    def connect(self, **kwargs):
        self.connect_kwargs = kwargs
        self.connect_call_count += 1
        conn = MagicMock()
        conn.cursor.return_value = MagicMock()
        conn.cursor.return_value.description = None
        return conn


class TestPostgresDsnFix(unittest.TestCase):
    def setUp(self):
        self.fake_pg = FakePg8000()

    @patch.dict(os.environ, {"DATABASE_URL": "postgres://alice:secret@db.example.com:5432/mydb"}, clear=False)
    @patch("db.pg8000", new_callable=lambda: FakePg8000())
    def test_connect_uses_parsed_kwargs_not_dsn(self, fake_pg):
        """pg8000.connect must receive user/password/host/port/database, not dsn."""
        import db
        db._PG_AVAILABLE = True
        # Reset cached _use_postgres decision by re-importing module state
        with db.get_connection() as conn:
            pass
        self.assertIsNotNone(fake_pg.connect_kwargs)
        self.assertNotIn("dsn", fake_pg.connect_kwargs,
                         "dsn keyword must not be passed to pg8000.connect")
        self.assertEqual(fake_pg.connect_kwargs.get("user"), "alice")
        self.assertEqual(fake_pg.connect_kwargs.get("password"), "secret")
        self.assertEqual(fake_pg.connect_kwargs.get("host"), "db.example.com")
        self.assertEqual(fake_pg.connect_kwargs.get("port"), 5432)
        self.assertEqual(fake_pg.connect_kwargs.get("database"), "mydb")

    @patch.dict(os.environ, {"DATABASE_URL": "postgres://alice:secret@api.neon.tech:5432/mydb"}, clear=False)
    @patch("db.pg8000", new_callable=lambda: FakePg8000())
    def test_ssl_context_for_neon(self, fake_pg):
        """Neon hostnames must get an ssl_context."""
        import db
        db._PG_AVAILABLE = True
        with db.get_connection() as conn:
            pass
        self.assertIsNotNone(fake_pg.connect_kwargs.get("ssl_context"),
                             "Neon connections require ssl_context")

    @patch.dict(os.environ, {"DATABASE_URL": "postgres://alice:secret@localhost:5432/mydb"}, clear=False)
    @patch("db.pg8000", new_callable=lambda: FakePg8000())
    def test_no_ssl_for_localhost(self, fake_pg):
        """Localhost does not require ssl_context."""
        import db
        db._PG_AVAILABLE = True
        with db.get_connection() as conn:
            pass
        self.assertIsNone(fake_pg.connect_kwargs.get("ssl_context"),
                          "Non-Neon localhost connections should not force ssl_context")


if __name__ == "__main__":
    unittest.main()
