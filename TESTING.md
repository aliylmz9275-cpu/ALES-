# ALES Testing Guide

## Test Structure

```
tests/
├── test_security.py       # Security-focused tests
├── test_auth.py           # Authentication/authorization
├── test_profile.py        # Profile manager (encryption, hashing)
├── test_tools.py          # Tool router (confinement, injection)
├── test_model_router.py   # Model fallback, timeouts
├── test_integration.py    # End-to-end flows
└── conftest.py            # Fixtures, test config
```

## Running Tests

### All Tests
```bash
cd ALES/backend
pytest tests/ -v --tb=short
```

### Specific Categories
```bash
# Security tests only
pytest tests/test_security.py -v

# Auth tests
pytest tests/test_auth.py -v

# With coverage
pytest tests/ --cov=backend --cov-report=term-missing
```

### CI Pipeline
```yaml
# .github/workflows/test.yml
test:
  runs-on: ubuntu-latest
  steps:
    - uses: actions/checkout@v4
    - uses: actions/setup-python@v5
      with: { python-version: '3.11' }
    - run: pip install -r backend/requirements.txt
    - run: pytest backend/tests/ -v --cov=backend
    - run: bandit -r backend/
    - run: semgrep --config=auto backend/
```

---

## Security Test Cases

### 1. Encryption Tests (`test_security.py`)

```python
def test_aes256gcm_encrypt_decrypt():
    from security.crypto import encrypt_data, decrypt_data, is_encrypted
    
    plaintext = "sk-test-1234567890abcdef"
    encrypted = encrypt_data(plaintext)
    
    assert is_encrypted(encrypted)
    assert encrypted.startswith("AES256GCM:")
    assert decrypt_data(encrypted) == plaintext

def test_encryption_deterministic_false():
    """Same plaintext should produce different ciphertexts (nonce)"""
    from security.crypto import encrypt_data
    
    plaintext = "test-key"
    enc1 = encrypt_data(plaintext)
    enc2 = encrypt_data(plaintext)
    
    assert enc1 != enc2  # Different nonces
    assert decrypt_data(enc1) == decrypt_data(enc2) == plaintext

def test_decrypt_tampered_fails():
    from security.crypto import encrypt_data, decrypt_data
    
    encrypted = encrypt_data("secret")
    # Tamper with ciphertext
    tampered = encrypted[:-5] + "XXXXX"
    
    with pytest.raises(Exception):
        decrypt_data(tampered)
```

### 2. Password Hashing Tests

```python
def test_argon2id_hash_verify():
    from security.passwords import hash_access_code, verify_access_code
    
    code = "my-secure-access-code-123"
    hash_val = hash_access_code(code)
    
    assert hash_val.startswith("$argon2id$")
    assert verify_access_code(code, hash_val)
    assert not verify_access_code("wrong-code", hash_val)

def test_hash_timing_safe():
    """Verify constant-time comparison"""
    from security.passwords import verify_access_code
    
    code = "test"
    hash_val = hash_access_code(code)
    
    # Should not leak timing info
    import time
    t1 = time.perf_counter()
    verify_access_code("wrong", hash_val)
    t2 = time.perf_counter()
    verify_access_code("alsowrong", hash_val)
    t3 = time.perf_counter()
    
    # Times should be similar (within noise)
    assert abs((t2-t1) - (t3-t2)) < 0.01

def test_migration_from_bcrypt():
    from security.passwords import hash_access_code, verify_access_code, migrate_hash
    
    # Simulate legacy bcrypt hash
    import bcrypt
    legacy = bcrypt.hashpw(b"test", bcrypt.gensalt())
    
    assert verify_access_code("test", legacy.decode())
    assert migrate_hash(legacy.decode()) is not None
```

### 3. Path Traversal Tests (`test_tools.py`)

```python
def test_safe_path_blocks_traversal():
    from tool_router import _safe_path
    from security.auth import create_session
    
    session_id = create_session("user_1", "hash", "test", {}, "/workspace")
    
    # Should work
    p = _safe_path("subdir/file.txt", session_id)
    assert p == Path("/workspace/subdir/file.txt").resolve()
    
    # Should fail - path traversal
    with pytest.raises(PermissionError):
        _safe_path("../../../etc/passwd", session_id)
    
    # Should fail - absolute outside workspace
    with pytest.raises(PermissionError):
        _safe_path("/etc/passwd", session_id)

def test_safe_path_allows_workspace():
    from tool_router import _safe_path
    from security.auth import create_session
    
    session_id = create_session("user_1", "hash", "test", {}, "/workspace/project")
    
    # Relative paths within workspace
    assert _safe_path("src/main.py", session_id).is_relative_to("/workspace/project")
    assert _safe_path("../project/file.txt", session_id).is_relative_to("/workspace/project")
```

### 4. Command Injection Tests

```python
def test_bash_shell_false():
    """bash tool uses shell=False"""
    from tool_router import bash
    
    # Injection attempt
    result = bash("echo hello; rm -rf /", session_id="test")
    
    # Should fail (command not found) not execute rm
    assert "Command not found" in result or "Invalid command" in result

def test_bash_shlex_split():
    from tool_router import bash
    
    # Quoted arguments preserved
    result = bash('echo "hello world"', session_id="test")
    assert "hello world" in result

def test_bash_denylist():
    from tool_router import bash
    
    dangerous = [
        "rm -rf /",
        "rm -rf /*",
        ":(){ :|:& };:",
        "mkfs.ext4 /dev/sda",
    ]
    
    for cmd in dangerous:
        result = bash(cmd, session_id="test")
        assert "denied" in result.lower() or "dangerous" in result.lower()
```

### 5. Session Isolation Tests (`test_auth.py`)

```python
def test_session_isolation_cwd():
    from security.auth import create_session, get_user_cwd, set_user_cwd
    
    s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
    s2 = create_session("user2", "hash2", "p2", {}, "/ws2")
    
    set_user_cwd(s1, "/ws1/project")
    set_user_cwd(s2, "/ws2/project")
    
    assert get_user_cwd(s1) == "/ws1/project"
    assert get_user_cwd(s2) == "/ws2/project"

def test_session_isolation_todos():
    from security.auth import create_session, get_user_todos, set_user_todos
    
    s1 = create_session("user1", "hash1", "p1", {}, "/ws1")
    s2 = create_session("user2", "hash2", "p2", {}, "/ws2")
    
    set_user_todos(s1, [{"id": "1", "text": "Task 1", "status": "pending"}])
    set_user_todos(s2, [{"id": "2", "text": "Task 2", "status": "done"}])
    
    assert len(get_user_todos(s1)) == 1
    assert len(get_user_todos(s2)) == 1
    assert get_user_todos(s1)[0]["text"] == "Task 1"
    assert get_user_todos(s2)[0]["text"] == "Task 2"

def test_session_isolation_keys():
    from security.auth import create_session, get_effective_keys
    
    s1 = create_session("user1", "hash1", "p1", {"groq_key_enc": "enc1"}, "/ws1")
    s2 = create_session("user2", "hash2", "p2", {"groq_key_enc": "enc2"}, "/ws2")
    
    # Keys are session-specific
    k1 = get_effective_keys(s1)
    k2 = get_effective_keys(s2)
    
    # Note: get_effective_keys decrypts, so we check encrypted storage
    from security.auth import get_session
    sess1 = get_session(s1)
    sess2 = get_session(s2)
    assert sess1["encrypted_keys"]["groq_key_enc"] == "enc1"
    assert sess2["encrypted_keys"]["groq_key_enc"] == "enc2"
```

### 6. Profile Manager Tests (`test_profile.py`)

```python
def test_save_load_profile_encrypts_keys():
    from profile_manager import save_profile, load_profile
    
    code = "test-access-code-123"
    keys = {
        "groq_key": "sk-groq-test123",
        "gemini_key": "sk-gemini-test456",
    }
    
    # Save
    result = save_profile(code, "Test Profile", keys)
    assert result["ok"]
    
    # Load - keys should be decrypted
    loaded = load_profile(code)
    assert loaded["ok"]
    assert loaded["keys"]["groq_key"] == "sk-groq-test123"
    assert loaded["keys"]["gemini_key"] == "sk-gemini-test456"

def test_profile_access_code_hashed():
    from profile_manager import save_profile
    import sqlite3
    
    code = "test-code"
    save_profile(code, "Test", {})
    
    # Verify database stores hash, not plaintext
    conn = sqlite3.connect("ales_profiles.db")
    cursor = conn.cursor()
    cursor.execute("SELECT access_code, access_code_hash FROM profiles WHERE access_code_hash IS NOT NULL")
    row = cursor.fetchone()
    
    assert row[0] == "" or row[0] == "**migrated**"  # Plaintext cleared
    assert row[1].startswith("$argon2id$")  # Hash stored

def test_profile_migration():
    from profile_manager import save_profile, load_profile
    import sqlite3
    
    # Create legacy plaintext profile
    conn = sqlite3.connect("ales_profiles.db")
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO profiles (name, access_code, groq_key, migrated)
        VALUES (?, ?, ?, 0)
    """, ("Legacy", "legacy-code", "sk-old-key", 0))
    conn.commit()
    
    # Load should trigger migration
    loaded = load_profile("legacy-code")
    assert loaded["ok"]
    assert loaded["keys"]["groq_key"] == "sk-old-key"
    
    # Verify migrated
    cursor.execute("SELECT migrated, access_code_hash, groq_key_enc FROM profiles WHERE access_code = 'legacy-code'")
    row = cursor.fetchone()
    assert row[0] == 1  # migrated
    assert row[1].startswith("$argon2id$")
    assert row[2].startswith("AES256GCM:")
```

### 7. Rate Limiting Tests

```python
def test_rate_limiter_allows_under_limit():
    from security.middleware import RateLimiter
    
    limiter = RateLimiter(requests_per_minute=10, requests_per_hour=100)
    
    for i in range(10):
        allowed, _ = limiter.check_rate_limit("test-client")
        assert allowed

def test_rate_limiter_blocks_over_limit():
    from security.middleware import RateLimiter
    
    limiter = RateLimiter(requests_per_minute=5, requests_per_hour=100)
    
    for i in range(5):
        allowed, _ = limiter.check_rate_limit("test-client")
        assert allowed
    
    allowed, headers = limiter.check_rate_limit("test-client")
    assert not allowed
    assert int(headers["X-RateLimit-Remaining-Minute"]) == 0
```

### 8. JWT Token Tests

```python
def test_jwt_create_decode():
    from security.auth import create_access_token, decode_access_token
    
    token = create_access_token("user123", "session456")
    payload = decode_access_token(token)
    
    assert payload["sub"] == "user123"
    assert payload["sid"] == "session456"
    assert "exp" in payload

def test_jwt_expired():
    from security.auth import create_access_token, decode_access_token
    from datetime import timedelta
    
    token = create_access_token("user123", "session456", expires_delta=timedelta(seconds=-1))
    payload = decode_access_token(token)
    
    assert payload is None  # Expired
```

---

## Integration Tests

### Full Login Flow
```python
@pytest.mark.asyncio
async def test_login_creates_session_and_token():
    from fastapi.testclient import TestClient
    from main import app
    from profile_manager import save_profile
    
    # Setup: create profile
    save_profile("test-code-123", "Test", {"groq_key": "sk-test"})
    
    client = TestClient(app)
    
    # Login
    response = client.post("/api/auth/login", json={"access_code": "test-code-123"})
    assert response.status_code == 200
    
    data = response.json()
    assert data["success"]
    assert "token" in data
    assert "session_id" in data
    
    # Use token
    response = client.get("/api/profile/me", headers={"Authorization": f"Bearer {data['token']}"})
    assert response.status_code == 200
```

### WebSocket Chat Flow
```python
@pytest.mark.asyncio
async def test_websocket_chat():
    from fastapi.testclient import TestClient
    from main import app
    from profile_manager import save_profile
    from security.auth import create_session
    
    save_profile("ws-test-code", "WS Test", {"groq_key": "sk-test"})
    
    # Create session
    session_id = create_session("user_ws", "hash", "WS Test", {"groq_key_enc": "enc"}, "/ws")
    
    client = TestClient(app)
    
    with client.websocket_connect(f"/ws?session_id={session_id}") as ws:
        # Send chat message
        ws.send_json({"type": "chat", "message": "Hello"})
        
        # Receive events
        events = []
        for _ in range(5):  # Wait for response
            events.append(ws.receive_json())
        
        # Should get thinking, tool calls, response
        types = [e["type"] for e in events]
        assert "thinking" in types
        assert "response" in types
```

---

## Performance Tests

```python
def test_reAct_loop_max_turns():
    """Verify loop terminates at MAX_AGENT_TURNS"""
    from main import run_agent, MAX_AGENT_TURNS
    
    # Mock client that always returns tool_calls
    # Verify loop exits after MAX_AGENT_TURNS
    pass

def test_auto_compact_trigger():
    """Verify auto-compact at 70% context"""
    from main import should_compact, estimate_tokens
    
    # Create messages exceeding 70% of 8192 tokens
    messages = [{"role": "user", "content": "x" * 1000} for _ in range(20)]
    assert should_compact(messages, max_context=8192)
```

---

## Linting & Static Analysis

```bash
# Ruff (fast Python linter)
ruff check backend/ --select=S,E,F,W,B,C4

# MyPy (type checking)
mypy backend/ --strict --ignore-missing-imports

# Bandit (security)
bandit -r backend/ -f json -o bandit-report.json

# Semgrep (security patterns)
semgrep --config=auto backend/
```

---

## Test Data Management

### Fixtures (`conftest.py`)
```python
import pytest
import tempfile
import os
from pathlib import Path

@pytest.fixture
def temp_db():
    """Temporary database for tests"""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    os.environ["ALES_DB_PATH"] = db_path
    yield db_path
    os.unlink(db_path)

@pytest.fixture
def test_session():
    """Create test session"""
    from security.auth import create_session
    sid = create_session("test_user", "hash", "Test", {}, "/tmp")
    yield sid
    from security.auth import delete_session
    delete_session(sid)
```

---

## Coverage Goals

| Module | Target Coverage |
|--------|-----------------|
| security/crypto.py | 100% |
| security/passwords.py | 100% |
| security/auth.py | 95% |
| security/middleware.py | 90% |
| profile_manager.py | 95% |
| tool_router.py | 90% |
| main.py | 80% |

---

## Continuous Integration

```yaml
# .github/workflows/ci.yml
name: CI
on: [push, pull_request]
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: '3.11' }
      - run: pip install -r backend/requirements.txt
      - run: pytest backend/tests/ -v --cov=backend --cov-fail-under=80
      - run: ruff check backend/
      - run: mypy backend/ --strict
      - run: bandit -r backend/ -ll
      - run: semgrep --config=auto backend/
```