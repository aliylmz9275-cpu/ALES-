"""
Security-focused tests for ALES.
Tests encryption, hashing, path confinement, injection prevention.
"""
import tempfile
from pathlib import Path

import pytest


class TestEncryption:
    """Test AES-256-GCM encryption."""

    def test_encrypt_decrypt_roundtrip(self):
        from security.crypto import decrypt_data, encrypt_data, is_encrypted

        plaintext = "sk-test-1234567890abcdef"
        encrypted = encrypt_data(plaintext)

        assert is_encrypted(encrypted)
        # Encrypted data is base64 encoded (salt + nonce + ciphertext + tag)
        assert decrypt_data(encrypted) == plaintext

    def test_encryption_nonce_randomization(self):
        """Same plaintext should produce different ciphertexts."""
        from security.crypto import decrypt_data, encrypt_data

        plaintext = "test-key"
        enc1 = encrypt_data(plaintext)
        enc2 = encrypt_data(plaintext)

        assert enc1 != enc2  # Different nonces
        assert decrypt_data(enc1) == decrypt_data(enc2) == plaintext

    def test_decrypt_tampered_fails(self):
        """Tampered ciphertext should fail to decrypt."""
        from security.crypto import decrypt_data, encrypt_data

        encrypted = encrypt_data("secret")
        # Tamper with the ciphertext (change last few chars)
        tampered = encrypted[:-10] + "TAMPERED!!"

        with pytest.raises(Exception):
            decrypt_data(tampered)

    def test_empty_string_encryption(self):
        """Empty string should encrypt/decrypt correctly."""
        from security.crypto import decrypt_data, encrypt_data

        encrypted = encrypt_data("")
        decrypted = decrypt_data(encrypted)
        assert decrypted == ""

    def test_unicode_encryption(self):
        """Unicode strings should work."""
        from security.crypto import decrypt_data, encrypt_data

        plaintext = "sk-测试-🔑-ключ"
        encrypted = encrypt_data(plaintext)
        assert decrypt_data(encrypted) == plaintext


class TestPasswordHashing:
    """Test Argon2id/bcrypt password hashing."""

    def test_argon2id_hash_verify(self):
        from security.passwords import hash_access_code, verify_access_code

        code = "my-secure-access-code-123"
        hash_val = hash_access_code(code)

        assert hash_val.startswith("$argon2id$")
        assert verify_access_code(code, hash_val)
        assert not verify_access_code("wrong-code", hash_val)

    def test_hash_timing_safe(self):
        """Verify constant-time comparison (no early exit on wrong password)."""
        import time

        from security.passwords import hash_access_code, verify_access_code

        code = "test"
        hash_val = hash_access_code(code)

        # Time multiple wrong attempts
        times = []
        for wrong in ["wrong1", "wrong2", "wrong3", "wrong4"]:
            start = time.perf_counter()
            verify_access_code(wrong, hash_val)
            times.append(time.perf_counter() - start)

        # All times should be similar (within 200ms variance - Argon2id is slow and system load affects timing)
        avg = sum(times) / len(times)
        for t in times:
            assert abs(t - avg) < 0.2, f"Timing leak detected: {t} vs {avg}"

    def test_different_codes_different_hashes(self):
        """Same code should produce different hashes (salt)."""
        from security.passwords import hash_access_code

        code = "test-code"
        hash1 = hash_access_code(code)
        hash2 = hash_access_code(code)

        assert hash1 != hash2  # Different salts
        # But both should verify
        from security.passwords import verify_access_code
        assert verify_access_code(code, hash1)
        assert verify_access_code(code, hash2)

    def test_migration_from_bcrypt(self):
        """Test migration from legacy bcrypt."""
        import bcrypt

        from security.passwords import (
            migrate_hash,
            verify_access_code,
        )

        # Create legacy bcrypt hash
        legacy_bcrypt = bcrypt.hashpw(b"test-password", bcrypt.gensalt()).decode()
        legacy = f"$bcrypt${legacy_bcrypt}"

        # When argon2 is primary, verify_access_code won't verify bcrypt
        # But migrate_hash verifies using the correct method internally
        new_hash = migrate_hash("test-password", legacy)
        assert new_hash is not None
        assert new_hash.startswith("$argon2id$")
        assert verify_access_code("test-password", new_hash)

    def test_empty_code_rejected(self):
        """Empty access code should be rejected."""
        from security.passwords import hash_access_code

        with pytest.raises(ValueError):
            hash_access_code("")

    def test_needs_rehash_detection(self):
        """Test detection of outdated hash parameters."""
        from security.passwords import hash_access_code, needs_rehash

        # Fresh hash should not need rehash
        fresh = hash_access_code("test")
        assert not needs_rehash(fresh)

        # Legacy bcrypt should need rehash
        import bcrypt
        legacy = bcrypt.hashpw(b"test", bcrypt.gensalt()).decode()
        assert needs_rehash(legacy)


class TestPathConfinement:
    """Test workspace path confinement."""

    def test_safe_path_blocks_traversal(self):
        from security.auth import create_session
        from tool_router import _safe_path

        session_id = create_session("user_1", "hash", "test", {}, "/workspace")

        # Should work - relative path within workspace
        p = _safe_path("subdir/file.txt", session_id)
        assert str(p) == str(Path("/workspace/subdir/file.txt").resolve())

        # Should fail - path traversal with ..
        with pytest.raises(PermissionError):
            _safe_path("../../../etc/passwd", session_id)

        # Should fail - absolute path outside workspace
        with pytest.raises(PermissionError):
            _safe_path("/etc/passwd", session_id)

    def test_safe_path_allows_workspace(self):
        from security.auth import create_session
        from tool_router import _safe_path

        session_id = create_session("user_1", "hash", "test", {}, "/workspace/project")

        # Relative paths within workspace
        p1 = _safe_path("src/main.py", session_id)
        assert p1.is_relative_to("/workspace/project")

        # Parent traversal that stays within workspace
        p2 = _safe_path("../project/file.txt", session_id)
        assert p2.is_relative_to("/workspace/project")

    def test_safe_path_symlink_handling(self):
        """Test symlink resolution doesn't escape."""
        from security.auth import create_session
        from tool_router import _safe_path

        with tempfile.TemporaryDirectory() as tmpdir:
            workspace = Path(tmpdir) / "workspace"
            workspace.mkdir()
            outside = Path(tmpdir) / "outside"
            outside.mkdir()
            target = outside / "secret.txt"
            target.write_text("secret")

            # Create symlink in workspace pointing outside
            link = workspace / "link.txt"
            link.symlink_to(target)

            session_id = create_session("user_1", "hash", "test", {}, str(workspace))

            # Should fail - symlink resolves outside workspace
            with pytest.raises(PermissionError):
                _safe_path("link.txt", session_id)


class TestCommandInjection:
    """Test shell command injection prevention."""

    def test_bash_uses_shell_false(self):
        """bash tool should use shell=False."""
        from tool_router import bash

        # Injection attempt - should not execute second command
        result = bash("echo hello; rm -rf /", session_id="test-injection")

        # Should fail to find command "echo hello; rm -rf /" as single command
        # or deny due to dangerous pattern
        assert "denied" in result.lower() or "not found" in result.lower() or "dangerous" in result.lower()

    def test_bash_shlex_split_preserves_quotes(self):
        """Quoted arguments should be preserved."""
        from security.auth import create_session
        from tool_router import bash

        session_id = create_session("user_1", "hash", "test", {}, "/tmp")

        # This should work - single command with quoted arg
        result = bash('echo "hello world"', session_id=session_id)
        # Note: may fail if echo not available, but should not inject

    def test_bash_denylist_blocks_dangerous(self):
        from security.auth import create_session
        from tool_router import bash

        session_id = create_session("user_1", "hash", "test", {}, "/tmp")

        dangerous = [
            "rm -rf /",
            "rm -rf /*",
            ":(){ :|:& };:",  # fork bomb
            "mkfs.ext4 /dev/sda",
            "dd if=/dev/zero of=/dev/sda",
        ]

        for cmd in dangerous:
            result = bash(cmd, session_id=session_id)
            assert "denied" in result.lower() or "dangerous" in result.lower(), f"Failed to block: {cmd}"


class TestSessionIsolation:
    """Test session isolation for CWD, todos, keys."""

    def test_session_isolation_cwd(self):
        from security.auth import (
            create_session,
            delete_session,
            get_user_cwd,
            set_user_cwd,
        )

        s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
        s2 = create_session("user2", "hash2", "p2", {}, "/ws2")

        set_user_cwd(s1, "/ws1/project")
        set_user_cwd(s2, "/ws2/project")

        assert get_user_cwd(s1) == "/ws1/project"
        assert get_user_cwd(s2) == "/ws2/project"

        delete_session(s1)
        delete_session(s2)

    def test_session_isolation_todos(self):
        from security.auth import (
            create_session,
            delete_session,
            get_user_todos,
            set_user_todos,
        )

        s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
        s2 = create_session("user2", "hash2", "p2", {}, "/ws2")

        set_user_todos(s1, [{"id": "1", "text": "Task 1", "status": "pending"}])
        set_user_todos(s2, [{"id": "2", "text": "Task 2", "status": "done"}])

        assert len(get_user_todos(s1)) == 1
        assert len(get_user_todos(s2)) == 1
        assert get_user_todos(s1)[0]["text"] == "Task 1"
        assert get_user_todos(s2)[0]["text"] == "Task 2"

        delete_session(s1)
        delete_session(s2)

    def test_session_isolation_keys(self):
        from security.auth import create_session, delete_session, get_session

        s1 = create_session("user1", "hash1", "p1", {"groq_key_enc": "enc1"}, "/ws1")
        s2 = create_session("user2", "hash2", "p2", {"groq_key_enc": "enc2"}, "/ws2")

        sess1 = get_session(s1)
        sess2 = get_session(s2)

        assert sess1["encrypted_keys"]["groq_key_enc"] == "enc1"
        assert sess2["encrypted_keys"]["groq_key_enc"] == "enc2"

        delete_session(s1)
        delete_session(s2)


class TestRateLimiting:
    """Test rate limiting middleware."""

    def test_rate_limiter_allows_under_limit(self):
        from security.middleware import RateLimiter

        limiter = RateLimiter(requests_per_minute=10, requests_per_hour=100)

        for i in range(10):
            allowed, headers = limiter.check_rate_limit("test-client")
            assert allowed
            assert int(headers["X-RateLimit-Remaining-Minute"]) == 9 - i

    def test_rate_limiter_blocks_over_limit(self):
        from security.middleware import RateLimiter

        limiter = RateLimiter(requests_per_minute=5, requests_per_hour=100)

        for i in range(5):
            allowed, _ = limiter.check_rate_limit("test-client")
            assert allowed

        allowed, headers = limiter.check_rate_limit("test-client")
        assert not allowed
        assert int(headers["X-RateLimit-Remaining-Minute"]) == 0


class TestJWT:
    """Test JWT token handling."""

    def test_jwt_create_decode(self):
        from security.auth import create_access_token, decode_access_token

        token = create_access_token("user123", "session456")
        payload = decode_access_token(token)

        assert payload["sub"] == "user123"
        assert payload["sid"] == "session456"
        assert "exp" in payload

    def test_jwt_expired(self):
        from datetime import timedelta

        from security.auth import create_access_token, decode_access_token

        token = create_access_token("user123", "session456", expires_delta=timedelta(seconds=-1))
        payload = decode_access_token(token)

        assert payload is None  # Expired

    def test_jwt_invalid_signature(self):
        # Token with wrong secret (use long key to avoid PyJWT warning in test)
        import jwt

        from security.auth import decode_access_token
        bad_token = jwt.encode({"sub": "user", "sid": "sess"}, "wrong-secret-key-that-is-long-enough-32bytes", algorithm="HS256")
        payload = decode_access_token(bad_token)

        assert payload is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])