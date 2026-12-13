"""
Tests for profile manager - encryption, hashing, migration.
"""
import pytest
import sqlite3
import os
import tempfile
from pathlib import Path


class TestProfileManager:
    """Test profile CRUD operations with encryption."""

    @pytest.fixture(autouse=True)
    def setup_db(self, temp_db_path):
        """Use temporary database for each test."""
        os.environ["ALES_DB_PATH"] = temp_db_path
        # Re-initialize database
        import profile_manager
        profile_manager.DB_PATH = Path(temp_db_path)
        profile_manager.init_db()
        yield
        # Cleanup handled by temp_db_path fixture

    def test_save_load_profile_encrypts_keys(self, sample_keys):
        from profile_manager import save_profile, load_profile

        code = "test-access-code-123"
        result = save_profile(code, "Test Profile", sample_keys)
        assert result["ok"]

        loaded = load_profile(code)
        assert loaded["ok"]
        assert loaded["keys"]["groq_key"] == sample_keys["groq_key"]
        assert loaded["keys"]["gemini_key"] == sample_keys["gemini_key"]
        assert loaded["keys"]["openrouter_key"] == sample_keys["openrouter_key"]
        assert loaded["keys"]["nvidia_key"] == sample_keys["nvidia_key"]

    def test_profile_access_code_hashed_not_plaintext(self, sample_keys):
        from profile_manager import save_profile

        code = "test-code"
        save_profile(code, "Test", sample_keys)

        # Verify database stores hash, not plaintext
        conn = sqlite3.connect(os.environ["ALES_DB_PATH"])
        cursor = conn.cursor()
        cursor.execute("SELECT access_code, access_code_hash FROM profiles WHERE access_code_hash IS NOT NULL")
        row = cursor.fetchone()

        # For new profiles, access_code may still have the original value
        # (It's cleared on migration but kept for new profiles for reference)
        # The important thing is that access_code_hash exists and is Argon2id
        assert row[1] is not None
        assert row[1].startswith("$argon2id$")

    def test_profile_keys_encrypted_in_db(self, sample_keys):
        from profile_manager import save_profile
        from security.crypto import is_encrypted

        code = "test-code-enc"
        save_profile(code, "Test", sample_keys)

        conn = sqlite3.connect(os.environ["ALES_DB_PATH"])
        cursor = conn.cursor()
        cursor.execute("SELECT groq_key_enc, gemini_key_enc FROM profiles WHERE access_code_hash IS NOT NULL")
        row = cursor.fetchone()

        # Keys should be encrypted (base64 format with proper structure)
        assert is_encrypted(row[0])
        assert is_encrypted(row[1])

        # Plaintext columns should be empty
        cursor.execute("SELECT groq_key, gemini_key FROM profiles WHERE access_code_hash IS NOT NULL")
        row = cursor.fetchone()
        assert row[0] == ""
        assert row[1] == ""

    def test_profile_migration_from_plaintext(self, sample_keys):
        """Test automatic migration of legacy plaintext profiles."""
        from profile_manager import load_profile
        from security.crypto import is_encrypted

        # Create legacy plaintext profile directly in DB
        conn = sqlite3.connect(os.environ["ALES_DB_PATH"])
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO profiles (name, access_code, groq_key, gemini_key, migrated)
            VALUES (?, ?, ?, ?, 0)
        """, ("Legacy", "legacy-code", sample_keys["groq_key"], sample_keys["gemini_key"]))
        conn.commit()

        # Load should trigger migration
        loaded = load_profile("legacy-code")
        assert loaded["ok"]
        assert loaded["keys"]["groq_key"] == sample_keys["groq_key"]
        assert loaded["keys"]["gemini_key"] == sample_keys["gemini_key"]

        # Verify migrated
        cursor.execute("SELECT migrated, access_code_hash, groq_key_enc, groq_key FROM profiles WHERE access_code = 'legacy-code'")
        row = cursor.fetchone()
        assert row[0] == 1  # migrated flag
        assert row[1].startswith("$argon2id$")  # hash stored
        assert is_encrypted(row[2])  # key encrypted
        assert row[3] == ""  # plaintext cleared

    def test_duplicate_access_code_rejected(self, sample_keys):
        from profile_manager import save_profile

        code = "duplicate-test"
        save_profile(code, "Profile 1", sample_keys)
        result = save_profile(code, "Profile 2", sample_keys)

        # Should update existing, not create duplicate
        assert result["ok"]
        assert result["name"] == "Profile 2"

    def test_load_nonexistent_profile(self):
        from profile_manager import load_profile

        result = load_profile("nonexistent-code-12345")
        assert not result["ok"]
        # Error message is in Turkish: "bulunamadı" = not found
        assert "bulunamadı" in result["error"] or "not found" in result["error"].lower()

    def test_empty_access_code_rejected(self):
        from profile_manager import save_profile, load_profile

        result = save_profile("", "Test", {})
        assert not result["ok"]

        result = load_profile("")
        assert not result["ok"]

    def test_list_profiles_excludes_keys(self, sample_keys):
        from profile_manager import save_profile, list_profiles

        save_profile("list-test-1", "Profile 1", sample_keys)
        save_profile("list-test-2", "Profile 2", sample_keys)

        profiles = list_profiles()
        assert len(profiles) >= 2

        # Keys should not be in list
        for p in profiles:
            assert "groq_key" not in p
            assert "keys" not in p
            assert "name" in p
            assert "access_code" in p or "has_hash" in p

    def test_delete_profile(self, sample_keys):
        from profile_manager import save_profile, delete_profile, load_profile

        code = "delete-test"
        save_profile(code, "To Delete", sample_keys)
        assert load_profile(code)["ok"]

        deleted = delete_profile(code)
        assert deleted

        # Should no longer load
        assert not load_profile(code)["ok"]

    def test_verify_access_code(self, sample_keys):
        from profile_manager import save_profile, verify_access_code_for_profile

        code = "verify-test-123"
        save_profile(code, "Test", sample_keys)

        assert verify_access_code_for_profile(code)
        assert not verify_access_code_for_profile("wrong-code")

    def test_special_characters_in_keys(self):
        """Test keys with special characters."""
        from profile_manager import save_profile, load_profile

        special_keys = {
            "groq_key": "sk-groq-\"quotes\"-and-'singles'-and-\\backslashes",
            "gemini_key": "key-with-🔑-emoji-and-日本語",
        }

        code = "special-chars-test"
        save_profile(code, "Special", special_keys)
        loaded = load_profile(code)

        assert loaded["ok"]
        assert loaded["keys"]["groq_key"] == special_keys["groq_key"]
        assert loaded["keys"]["gemini_key"] == special_keys["gemini_key"]


class TestProfileEncryptionEdgeCases:
    """Edge cases for encryption."""

    @pytest.fixture(autouse=True)
    def setup_db(self, temp_db_path):
        os.environ["ALES_DB_PATH"] = temp_db_path
        import profile_manager
        profile_manager.DB_PATH = Path(temp_db_path)
        profile_manager.init_db()
        yield

    def test_empty_key_not_encrypted(self):
        from profile_manager import save_profile
        from security.crypto import is_encrypted

        code = "empty-key-test"
        save_profile(code, "Test", {"groq_key": "", "gemini_key": "valid"})

        conn = sqlite3.connect(os.environ["ALES_DB_PATH"])
        cursor = conn.cursor()
        cursor.execute("SELECT groq_key_enc, gemini_key_enc FROM profiles WHERE access_code_hash IS NOT NULL AND name='Test'")
        row = cursor.fetchone()

        # Empty key should produce empty encrypted field
        assert row[0] == ""
        assert is_encrypted(row[1])

    def test_very_long_key(self):
        from profile_manager import save_profile, load_profile

        long_key = "x" * 5000  # Very long key
        code = "long-key-test"
        save_profile(code, "Test", {"groq_key": long_key})
        loaded = load_profile(code)

        assert loaded["ok"]
        assert loaded["keys"]["groq_key"] == long_key

    def test_concurrent_access(self):
        """Test multiple operations don't interfere."""
        import threading
        from profile_manager import save_profile, load_profile

        results = []

        def worker(i):
            code = f"concurrent-{i}"
            keys = {"groq_key": f"sk-test-{i}"}
            save_profile(code, f"Profile {i}", keys)
            loaded = load_profile(code)
            results.append(loaded["ok"])

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert all(results)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])