"""
tests/test_ws_chat_no_hang.py — plain chat must never hang.

Self-contained: uses FastAPI TestClient (in-process app), so no live backend
server, external network, or API keys are required. run_agent is replaced with
a fast fake so the test deterministically verifies the WebSocket round-trip
(auth -> send -> terminal response/error) never hangs.
"""
import pytest
from fastapi.testclient import TestClient

import main


@pytest.mark.asyncio
async def test_plain_chat_never_hangs(monkeypatch):
    """Plain chat over WebSocket must produce a response/error quickly and never hang."""
    client = TestClient(main.app)

    # Register a profile so login succeeds
    client.post("/api/auth/register", json={
        "access_code": "pwtest390",
        "name": "WS Chat Test",
        "keys": {},
    })

    # Replace run_agent with a fast fake: yields one response then ends.
    async def fake_run_agent(user_message, ws=None, conversation_history=None,
                             session_id=None, conn_state=None, image=None, file=None, effort=None):
        yield {"type": "response",
               "content": "Merhaba! Size nasıl yardımcı olabilirim?"}

    monkeypatch.setattr(main, "run_agent", fake_run_agent)

    # Login
    r = client.post("/api/auth/login", json={"access_code": "pwtest390"})
    assert r.status_code == 200
    token = r.json()["token"]
    sid = r.json()["session_id"]

    with client.websocket_connect(f"/ws?session_id={sid}") as ws:
        for message in ["sa", "nabıyon", "merhaba", "naber", "selam"]:
            ws.send_json({"type": "chat", "message": message})
            # Wait for a terminal event (response or error), bounded so it cannot hang.
            terminal = None
            for _ in range(20):
                evt = ws.receive_json()
                if evt.get("type") in ("response", "error"):
                    terminal = evt
                    break
            assert terminal is not None, f"Message {message!r} hung: no terminal event"
            assert terminal["type"] in ("response", "error")
            content = terminal.get("content", "")
            assert isinstance(content, str) and content.strip(), \
                f"empty terminal event for message {message!r}"
