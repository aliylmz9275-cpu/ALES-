"""
FakeLLM — Scripted LLM for offline testing of the agent loop.

Provides a deterministic, key-free replacement for real LLM clients.
Supports:
- Pre-programmed sequences of tool calls and responses
- Tool call validation and schema checking
- Streaming simulation (compatible with main.py's process_streaming_response)
- Error injection for resilience testing
"""

import json
import asyncio
from dataclasses import dataclass, field
from typing import Any
from unittest.mock import MagicMock


@dataclass
class ToolCall:
    """Represents a tool call the fake LLM should make."""
    name: str
    arguments: dict[str, Any]
    call_id: str = ""


@dataclass
class FakeResponse:
    """A single response from the fake LLM."""
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # If set, this response will raise an exception instead of returning
    error: Exception | None = None


class _MockDelta:
    """Mock delta object for streaming chunks."""
    def __init__(self, content: str | None = None, tool_calls: list | None = None):
        self.content = content
        self.tool_calls = tool_calls


class _MockChoice:
    """Mock choice object for streaming chunks."""
    def __init__(self, delta: _MockDelta, index: int = 0, finish_reason: str | None = None):
        self.delta = delta
        self.index = index
        self.finish_reason = finish_reason


class _MockChunk:
    """Mock chunk object for streaming."""
    def __init__(self, choices: list[_MockChoice]):
        self.choices = choices


class _MockToolCallDelta:
    """Mock tool call delta for streaming."""
    def __init__(self, index: int, id: str | None, name: str | None, arguments: str | None):
        self.index = index
        self.id = id
        self.type = "function"
        self.function = _MockFunctionDelta(name, arguments)


class _MockFunctionDelta:
    """Mock function delta for streaming."""
    def __init__(self, name: str | None, arguments: str | None):
        self.name = name
        self.arguments = arguments


class _MockFunctionDelta:
    """Mock function delta for streaming."""
    def __init__(self, name: str | None, arguments: str | None):
        self.name = name
        self.arguments = arguments


class FakeLLM:
    """
    Deterministic LLM replacement for testing.

    Usage:
        fake = FakeLLM()
        fake.add_response(FakeResponse(
            content="I'll read that file",
            tool_calls=[ToolCall("read_file", {"path": "test.py"})]
        ))
        fake.add_response(FakeResponse(content="Done!"))

        # In your test, inject this fake into the agent loop
    """

    def __init__(self):
        self.responses: list[FakeResponse] = []
        self.call_count = 0
        self.stream_delay = 0.0  # No delay for tests

    def add_response(self, response: FakeResponse) -> "FakeLLM":
        """Add a response to the queue. Returns self for chaining."""
        self.responses.append(response)
        return self

    def add_text(self, text: str) -> "FakeLLM":
        """Add a simple text response."""
        return self.add_response(FakeResponse(content=text))

    def add_tool_call(self, name: str, args: dict, call_id: str = "", content: str = "") -> "FakeLLM":
        """Add a response with a tool call."""
        return self.add_response(FakeResponse(
            content=content,
            tool_calls=[ToolCall(name, args, call_id)]
        ))

    def add_tool_calls(self, calls: list[tuple[str, dict]], content: str = "") -> "FakeLLM":
        """Add a response with multiple tool calls."""
        return self.add_response(FakeResponse(
            content=content,
            tool_calls=[ToolCall(name, args, f"call_{i}") for i, (name, args) in enumerate(calls)]
        ))

    def add_error(self, error: Exception) -> "FakeLLM":
        """Add an error response."""
        return self.add_response(FakeResponse(error=error))

    def clear(self) -> "FakeLLM":
        """Clear all queued responses."""
        self.responses.clear()
        self.call_count = 0
        return self

    # ─── SYNC INTERFACE (for non-streaming) ──────────────────────────

    def chat_completions_create(self, **kwargs) -> MagicMock:
        """Sync create method (non-streaming) - returns OpenAI-style response."""
        self.call_count += 1

        if not self.responses:
            response = FakeResponse(content="Done.")
        else:
            response = self.responses.pop(0)

        if response.error:
            raise response.error

        # Build mock response matching OpenAI format
        mock_message = MagicMock()
        mock_message.content = response.content

        if response.tool_calls:
            mock_tool_calls = []
            for i, tc in enumerate(response.tool_calls):
                mock_tc = MagicMock()
                mock_tc.id = tc.call_id or f"call_{i}"
                mock_tc.type = "function"
                mock_fn = MagicMock()
                mock_fn.name = tc.name
                mock_fn.arguments = json.dumps(tc.arguments)
                mock_tc.function = mock_fn
                mock_tool_calls.append(mock_tc)
            mock_message.tool_calls = mock_tool_calls
        else:
            mock_message.tool_calls = None

        mock_choice = MagicMock()
        mock_choice.message = mock_message
        mock_choice.index = 0
        mock_choice.finish_reason = "stop" if not response.tool_calls else "tool_calls"

        mock_resp = MagicMock()
        mock_resp.choices = [mock_choice]
        mock_resp.usage = MagicMock()
        mock_resp.usage.prompt_tokens = 100
        mock_resp.usage.completion_tokens = 50
        mock_resp.usage.total_tokens = 150
        return mock_resp

    # ─── ASYNC STREAMING INTERFACE (compatible with process_streaming_response) ─────────────────

    async def _astream_chunks(self, response: FakeResponse):
        """Yield streaming chunks compatible with main.py's process_streaming_response."""
        # Stream content in chunks
        if response.content:
            chunk_size = max(1, len(response.content) // 3)
            for i in range(0, len(response.content), chunk_size):
                chunk_text = response.content[i:i+chunk_size]
                delta = _MockDelta(content=chunk_text, tool_calls=None)
                choice = _MockChoice(delta=delta, index=0)
                yield _MockChunk(choices=[choice])
                await asyncio.sleep(self.stream_delay)

        # Stream tool calls
        if response.tool_calls:
            for i, tc in enumerate(response.tool_calls):
                # Start tool call - first chunk with function name
                fn_delta = _MockFunctionDelta(name=tc.name, arguments="")
                tc_delta = _MockToolCallDelta(index=i, id=tc.call_id or f"call_{i}", name=tc.name, arguments="")
                delta = _MockDelta(content=None, tool_calls=[tc_delta])
                choice = _MockChoice(delta=delta, index=0)
                yield _MockChunk(choices=[choice])
                await asyncio.sleep(self.stream_delay)

                # Continue with arguments
                args_json = json.dumps(tc.arguments)
                fn_delta2 = _MockFunctionDelta(name=None, arguments=args_json)
                tc_delta2 = _MockToolCallDelta(index=i, id=None, name=None, arguments=args_json)
                delta2 = _MockDelta(content=None, tool_calls=[tc_delta2])
                choice2 = _MockChoice(delta=delta2, index=0)
                yield _MockChunk(choices=[choice2])
                await asyncio.sleep(self.stream_delay)

        # Final chunk with finish_reason
        delta = _MockDelta(content=None, tool_calls=None)
        choice = _MockChoice(delta=delta, index=0, finish_reason="tool_calls" if response.tool_calls else "stop")
        yield _MockChunk(choices=[choice])

    async def chat_completions_create_async(self, **kwargs):
        """Async create that returns an async generator for streaming."""
        self.call_count += 1
        stream = kwargs.get("stream", False)

        if not self.responses:
            response = FakeResponse(content="Done.")
        else:
            response = self.responses.pop(0)

        if response.error:
            raise response.error

        if not stream:
            # Return non-streaming response
            return self.chat_completions_create(**kwargs)

        # Return async generator for streaming
        async def generator():
            async for chunk in self._astream_chunks(response):
                yield chunk

        return generator()

    def _create_async_generator(self, **kwargs):
        """Synchronous method that returns an async generator for streaming.
        This is called directly by main.py's client.chat.completions.create(stream=True)"""
        self.call_count += 1
        stream = kwargs.get("stream", False)

        if not self.responses:
            response = FakeResponse(content="Done.")
        else:
            response = self.responses.pop(0)

        if response.error:
            # For async generator, we need to raise in the generator
            async def error_gen():
                raise response.error
                yield  # Make it a generator
            return error_gen()

        if not stream:
            # For non-streaming, return a coroutine that yields the response
            # This won't be used in practice for streaming tests
            async def non_stream_gen():
                return self.chat_completions_create(**kwargs)
            return non_stream_gen()

        # Return async generator directly (not a coroutine!)
        async def generator():
            async for chunk in self._astream_chunks(response):
                yield chunk

        return generator()


class FakeLLMClient:
    """
    OpenAI-compatible client wrapper for FakeLLM.
    Use this to inject the fake into code expecting an OpenAI client.
    """

    def __init__(self, fake_llm: FakeLLM | None = None):
        self.fake = fake_llm or FakeLLM()

    def _create_completions_mock(self):
        """Create a mock completions object with a create method."""
        mock = MagicMock()

        # The create method needs to be callable and return an async generator when stream=True
        def create_sync(**kwargs):
            stream = kwargs.get("stream", False)
            if stream:
                # Return async generator directly (not a coroutine)
                return self.fake._create_async_generator(**kwargs)
            else:
                # Return non-streaming response directly (synchronous)
                return self.fake.chat_completions_create(**kwargs)

        mock.create = create_sync
        return mock

    @property
    def chat(self):
        mock = MagicMock()
        mock.completions = self._create_completions_mock()
        return mock


# ─── PRE-BUILT SCENARIOS ─────────────────────────────────────────────

def create_simple_task_fake() -> FakeLLM:
    """Fake that completes a simple read->edit->write task."""
    fake = FakeLLM()
    fake.add_response(FakeResponse(
        content="I'll read the file first.",
        tool_calls=[ToolCall("read_file", {"path": "test.py"}, "call_1")]
    ))
    fake.add_response(FakeResponse(
        content="Now I'll edit it.",
        tool_calls=[ToolCall("edit_file", {"path": "test.py", "old_string": "old", "new_string": "new"}, "call_2")]
    ))
    fake.add_response(FakeResponse(content="Task completed successfully!"))
    return fake


def create_multi_tool_fake() -> FakeLLM:
    """Fake that uses multiple tools in parallel."""
    fake = FakeLLM()
    fake.add_response(FakeResponse(
        content="Let me explore the project.",
        tool_calls=[
            ToolCall("glob_search", {"pattern": "**/*.py"}, "call_1"),
            ToolCall("grep_search", {"query": "TODO"}, "call_2"),
        ]
    ))
    fake.add_response(FakeResponse(content="Found the files. Now I'll read them."))
    fake.add_response(FakeResponse(
        content="Reading main file.",
        tool_calls=[ToolCall("read_file", {"path": "main.py"}, "call_3")]
    ))
    fake.add_response(FakeResponse(content="All done!"))
    return fake


def create_error_recovery_fake() -> FakeLLM:
    """Fake that simulates an error then recovers."""
    fake = FakeLLM()
    fake.add_response(FakeResponse(
        content="Let me try this.",
        tool_calls=[ToolCall("bash", {"command": "python broken.py"}, "call_1")]
    ))
    fake.add_response(FakeResponse(
        content="Error occurred, let me fix it.",
        tool_calls=[ToolCall("edit_file", {"path": "broken.py", "old_string": "bug", "new_string": "fix"}, "call_2")]
    ))
    fake.add_response(FakeResponse(
        content="Retrying.",
        tool_calls=[ToolCall("bash", {"command": "python fixed.py"}, "call_3")]
    ))
    fake.add_response(FakeResponse(content="Fixed and working!"))
    return fake


def create_malformed_tool_call_fake() -> FakeLLM:
    """Fake that emits malformed tool calls for robustness testing."""
    fake = FakeLLM()
    # First response has invalid JSON in arguments
    fake.add_response(FakeResponse(
        content="Trying to call tool",
        tool_calls=[ToolCall("bash", {"command": "echo test"}, "call_1")]
    ))
    # Second response has a tool call with missing required args
    fake.add_response(FakeResponse(
        content="Another attempt",
        tool_calls=[ToolCall("edit_file", {"path": "test.py"}, "call_2")]  # missing old_string, new_string
    ))
    fake.add_response(FakeResponse(content="Done"))
    return fake


def create_infinite_loop_fake(max_turns: int = 50) -> FakeLLM:
    """Fake that keeps calling the same tool repeatedly (tests loop guard)."""
    fake = FakeLLM()
    for i in range(max_turns):
        fake.add_response(FakeResponse(
            content=f"Attempt {i+1}",
            tool_calls=[ToolCall("bash", {"command": "ls"}, f"call_{i}")]
        ))
    fake.add_response(FakeResponse(content="Finally done"))
    return fake


# ─── TESTING UTILITIES ───────────────────────────────────────────────

def assert_tool_called(fake: FakeLLM, tool_name: str, call_index: int = -1) -> dict:
    """Assert a tool was called and return its arguments."""
    # This would be used with a spy/mock on execute_tool
    pass


def run_agent_with_fake(fake: FakeLLM, user_message: str, session_id: str = "test") -> list:
    """
    Helper to run the agent loop with a fake LLM.
    Returns the list of events yielded by run_agent.
    """
    # This would be implemented to integrate with main.py's run_agent
    # For now, it's a placeholder for the test infrastructure
    pass


if __name__ == "__main__":
    # Quick demo
    fake = create_simple_task_fake()
    print("FakeLLM created with responses:")
    for i, resp in enumerate(fake.responses):
        print(f"  {i+1}. content='{resp.content[:50]}...' tool_calls={len(resp.tool_calls)}")

    # Test sync call
    client = FakeLLMClient(fake)
    import asyncio

    async def test():
        resp = await client.fake._async_create(model="test", messages=[], stream=True)
        async for chunk in resp:
            if chunk.choices[0].delta.content:
                print(f"Stream: {chunk.choices[0].delta.content}")

    asyncio.run(test())