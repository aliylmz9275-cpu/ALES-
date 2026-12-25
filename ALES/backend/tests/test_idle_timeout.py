"""
tests/test_idle_timeout.py — Unit tests for the WebSocket idle-timeout logic.

Covers:
- _idle_should_fire fires when the model is silent beyond the timeout.
- _idle_should_fire does NOT fire while activity is recent (streaming task alive).
- _idle_should_fire does NOT fire while idle_paused (waiting for permission prompt).
"""

import time

from main import ConnectionState, _idle_should_fire


def _state(last_activity_offset: float, idle_paused: bool = False) -> ConnectionState:
    s = ConnectionState("test_session")
    s.last_activity = time.time() + last_activity_offset
    s.idle_paused = idle_paused
    return s


def test_idle_fires_when_silent_beyond_timeout():
    """Silent for longer than the timeout -> watchdog should fire."""
    s = _state(-50.0)  # last activity 50s ago, beyond 45s timeout
    assert _idle_should_fire(s) is True


def test_idle_does_not_fire_when_recent_activity():
    """Recent activity (streaming task alive) -> watchdog should NOT fire."""
    s = _state(-5.0)  # last activity 5s ago
    assert _idle_should_fire(s) is False


def test_idle_does_not_fire_when_paused_permission():
    """Waiting for a permission prompt (idle_paused=True) -> NOT a hang."""
    s = _state(-50.0, idle_paused=True)  # silent 50s but paused
    assert _idle_should_fire(s) is False


def test_idle_at_exact_timeout_boundary():
    """Just inside the timeout -> not fired; just beyond -> fired."""
    s = _state(-44.0)  # 44s ago, under the 45s timeout
    assert _idle_should_fire(s) is False
    s = _state(-46.0)  # 46s ago, over the 45s timeout
    assert _idle_should_fire(s) is True
