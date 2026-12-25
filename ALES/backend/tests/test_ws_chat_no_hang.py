"""
tests/test_ws_chat_no_hang.py — plain chat must never hang.

Integration test: opens ONE authenticated WebSocket session with the NVIDIA key
and sends 5 short chat messages. Each message must produce a "response" or
"error" event within 60 seconds — plain chat must never hang forever.

Requires a running backend (python ALES/backend/main.py) with NVIDIA_API_KEY set.
Run:  python -m pytest tests/test_ws_chat_no_hang.py -s
"""

import asyncio
import json
import urllib.request

import pytest
import websockets  # noqa: E402 (imported here; test env provides it)

BASE = "http://localhost:8000"
WS_BASE = "ws://localhost:8000/ws"
ACCESS_CODE = "pwtest390"
PER_MESSAGE_TIMEOUT = 60.0  # seconds — plain chat must never hang beyond this


def login():
    req = urllib.request.Request(
        BASE + "/api/auth/login",
        data=json.dumps({"access_code": ACCESS_CODE}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


async def send_and_wait(ws, message):
    """Send one chat message; return (type, content) of the final terminal event.

    Raises AssertionError if no terminal event arrives within PER_MESSAGE_TIMEOUT.
    """

    async def _wait():
        async for raw in ws:
            evt = json.loads(raw)
            t = evt.get("type")
            if t in ("response", "error"):
                return t, evt.get("content", "")
        return None  # websocket closed without a terminal event

    await ws.send(json.dumps({"type": "chat", "message": message}))
    result = await asyncio.wait_for(_wait(), timeout=PER_MESSAGE_TIMEOUT)
    if result is None:
        raise AssertionError(
            f"Message {message!r} hung: websocket closed without reply"
        )
    return result


@pytest.mark.asyncio
async def _run_session():
    data = login()
    token = data["token"]
    sid = data["session_id"]

    async with websockets.connect(
        WS_BASE + "?session_id=" + sid,
        additional_headers={"Authorization": "Bearer " + token},
        open_timeout=30,
    ) as ws:
        for message in ["sa", "nabıyon", "merhaba", "naber", "selam"]:
            t, content = await send_and_wait(ws, message)
            assert t in ("response", "error"), f"unexpected terminal event {t!r}"
            assert isinstance(content, str) and content.strip(), (
                f"empty {t} for message {message!r}"
            )


def test_plain_chat_never_hangs():
    asyncio.run(_run_session())
