"""
Test configuration and fixtures for ALES.
"""
import os
import tempfile

import pytest

# Set test environment before importing app modules
os.environ["ALES_TEST_MODE"] = "1"
os.environ["JWT_SECRET_KEY"] = "test-secret-key-for-testing-only-32chars"
os.environ["ALES_JWT_SECRET"] = "test-secret-key-for-testing-only-32chars"
os.environ["ALES_ACCESS_KEY"] = "test-access-key-for-testing-only"

# Use temporary database for tests
@pytest.fixture(scope="session", autouse=True)
def setup_test_env():
    """Setup test environment variables."""
    # Create temp database
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name

    os.environ["ALES_DB_PATH"] = db_path

    yield

    # Cleanup
    try:
        os.unlink(db_path)
    except:
        pass


@pytest.fixture
def temp_db_path():
    """Provide temporary database path."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    yield db_path
    try:
        os.unlink(db_path)
    except:
        pass


@pytest.fixture
def test_session():
    """Create a test session."""
    from security.auth import create_session, delete_session

    session_id = create_session(
        user_id="test_user",
        access_code_hash="$argon2id$v=19$m=65536,t=3,p=4$salt$hash",
        profile_name="Test Profile",
        encrypted_keys={"groq_key_enc": "AES256GCM:test"},
        cwd="/tmp/test_workspace"
    )

    yield session_id

    delete_session(session_id)


@pytest.fixture
def sample_keys():
    """Sample API keys for testing."""
    return {
        "groq_key": "sk-groq-test123456789",
        "gemini_key": "sk-gemini-test123456789",
        "elevenlabs_key": "sk-elevenlabs-test123456789",
        "nvidia_key": "sk-nvidia-test123456789",
    }


@pytest.fixture
def sample_profile_data(sample_keys):
    """Sample profile data."""
    return {
        "access_code": "test-access-code-123",
        "name": "Test Profile",
        "keys": sample_keys,
    }