"""P1-3: an attached image must reach the model as base64 image_url,
not as a plain text "[Ekli gorsel: /uploads/...]" URL."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import pytest

import main


@pytest.mark.asyncio
async def test_image_sent_as_base64_image_url(test_session, monkeypatch):
    """run_agent with an image must call route_vision with a multimodal
    user message whose image_url part carries the base64 data URL."""
    captured = {}

    async def fake_route_vision(messages, mode=None, max_tokens=2048):
        captured["messages"] = [dict(m) for m in messages]
        return {"ok": True, "content": "Gorselde bir kedi var."}

    monkeypatch.setattr(main, "route_vision", fake_route_vision)

    image_url = (
        "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ"
        "AAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )

    events = [e
              async for e in main.run_agent(
                  "Bu gorselde ne var?",
                  image=image_url,
                  session_id=test_session,
                  conversation_history=[],
              )]

    responses = [e for e in events if e.get("type") == "response"]
    assert responses, "run_agent should yield a response for an image message"
    assert "kedi" in responses[-1]["content"]

    user_parts = [m for m in captured["messages"] if m.get("role") == "user"]
    assert user_parts, "vision messages should include a user turn"
    content = user_parts[-1].get("content")
    assert isinstance(content, list), "user content should be a multimodal list"
    image_parts = [p for p in content if p.get("type") == "image_url"]
    assert image_parts, "no image_url part in the vision user message"
    assert image_url in image_parts[-1]["image_url"]["url"], \
        "image_url must carry the base64 data URL"
    assert not any("[Ekli gorsel:" in str(p) for p in content), \
        "model must not receive only a text upload URL"
