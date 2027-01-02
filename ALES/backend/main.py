"""
main.py — ALES: 1:1 Claude Code Engine v7.0

Architecture:
- Strict ReAct loop (max 15 turns): Think → Tool Call → Observation → Repeat
- 8 Core Primitives: bash, read_file, write_file, edit_file, grep_search, glob_search, task, todo_write
- Deny-first Permission System with WebSocket gate
- Auto-Compact at 70% context window
- Project Memory (ALES.md injection)
- Sub-Agent isolation via task() tool
- Access Code SQLite auth (profile_manager.py)
"""
import asyncio
import hmac
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

logger = logging.getLogger(__name__)

# ─── FROZEN EXE BOOT ───────────────────────────────────────────────
ALES_LOG_PATH = None
_FROZEN = False


def _boot_streams():
    global ALES_LOG_PATH, _FROZEN
    if sys.stdout is not None and sys.stderr is not None:
        return
    if not getattr(sys, "frozen", False):
        return
    _FROZEN = True
    try:
        d = os.path.dirname(os.path.abspath(sys.executable))
        p = os.path.join(d, "ALES_log.txt")
        big = os.path.exists(p) and os.path.getsize(p) > 2_000_000
        with open(p, "w" if big else "a", encoding="utf-8", errors="replace", buffering=1) as fh:
            ALES_LOG_PATH = p
            if sys.stdout is None:
                sys.stdout = fh
            if sys.stderr is None:
                sys.stderr = fh
            print(f"\n{'='*60}\n[ALES] PID {os.getpid()} · {time.strftime('%Y-%m-%d %H:%M:%S')}\n{'='*60}")
    except OSError:
        try:
            with open(os.devnull, "w") as fh:
                if sys.stdout is None:
                    sys.stdout = fh
                if sys.stderr is None:
                    sys.stderr = fh
        except OSError:
            return


_boot_streams()

# Standard library
from typing import Annotated

# Third-party
from fastapi import Depends, FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import profile_manager
import voice

# Local
from config_manager import (
    BASE_SYSTEM,
    load_config,
    get_provider_keys,
    get_mode,
    list_modes,
    get_personality,
    set_personality,
    list_personalities,
    get_personality_text,
    get_system_prompt,
    set_system_prompt,
    load_memory,
    save_memory,
    get_projects,
    save_projects,
    load_schedules,
    save_schedules,
    load_notifications,
    append_notification,
    save_notifications,
    APPDATA,
)
from cost_tracker import (
    get_all_sessions_cost,
    get_session_cost,
    record_usage,
)
from hooks import create_hook_context, hooks
import db
from providers import get_router, initialize_router
from providers.router import LLMRouter, RouterConfig, get_registry, test_all_connections
from model_router import route_vision, RouterError
from providers.model_discovery import get_model_discovery
from providers.tokens import ContextManager, LoopGuard, TokenCounter
from security.auth import (
    add_conversation_message,
    create_access_token,
    create_session,
    delete_session,
    get_conversation_history,
    decode_access_token,
    get_effective_keys,
    get_session_data,
    get_user_context,
    get_user_cwd,
    get_user_todos,
    set_user_cwd,
    set_user_todos,
    update_session_data,
)
from security.middleware import (
    AuthMiddleware,
    RateLimitMiddleware,
    RequestValidationMiddleware,
    SecurityHeadersMiddleware,
    authenticate_websocket,
    get_current_session,
    get_current_user_context,
)
from security.permissions import (
    check_command_permission,
    check_file_write_permission,
    check_subagent_permission,
)
from session_store import (
    list_persisted_sessions,
    register_auto_save_hook,
    restore_session,
    save_session,
)
from tool_router import TOOLS, execute_tool, get_cwd, get_todos

# Phase 3 imports
from plan_mode import plan_manager, create_plan_from_goal, PlanStatus
from verification import verification_loop, create_default_verifications_for_task, VerificationResult
from project_memory import get_project_memory, reset_project_memory
from checkpoints import get_checkpoint_manager, get_git_info, git_status_tool, git_diff_tool, git_log_tool, git_commit_tool, git_push_tool, git_branch_tool

# Register auto-save hook
register_auto_save_hook()

# ─── APP ───────────────────────────────────────────────────────────
app = FastAPI(title="ALES", version="8.0")

# Security: Require ALES_ACCESS_KEY for binding to 0.0.0.0
_access_key = os.getenv("ALES_ACCESS_KEY")
if _access_key is None:
    # Check if we're binding to all interfaces
    _host = os.getenv("HOST", "127.0.0.1")
    if _host in ("0.0.0.0", "::"):
        print("[FATAL] ALES_ACCESS_KEY environment variable is required when binding to 0.0.0.0")
        print("[FATAL] Set ALES_ACCESS_KEY to a secure random value, or bind to 127.0.0.1 only")
        sys.exit(1)
    print("[WARN] ALES_ACCESS_KEY not set - only local connections allowed")

# Security middleware (order matters: outermost first)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestValidationMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuthMiddleware)

# CORS - restrict to configured origins
_cors_origins = os.getenv("ALES_CORS_ORIGINS", "http://localhost:5173,http://localhost:8000").split(",")
app.add_middleware(CORSMiddleware, allow_origins=_cors_origins, allow_methods=["*"], allow_headers=["*"], allow_credentials=True)

MAX_AGENT_TURNS = 15
EXECUTOR = ThreadPoolExecutor(max_workers=4)

# ─── PER-CONNECTION STATE ────────────────────────────────────────────
class ConnectionState:
    """Per-connection state to replace module globals."""

    def __init__(self, session_id: str):
        self.session_id = session_id
        self.conversation_history: list = []
        self.permission_requests: dict = {}
        self.permission_results: dict = {}
        # drain_task: the queue processor that answers queued chat messages
        # serially. It stays alive for the whole connection lifetime.
        self.drain_task: asyncio.Task | None = None
        # current_agent_task: the in-flight run_agent_task run by the drain.
        # Cancelled by the user stop button; cancelling it does NOT kill the
        # drain, so queued messages still get answered in order.
        self.current_agent_task: asyncio.Task | None = None
        self.cancel_flag = False
        self.cwd: str = ""
        self.todos: list = []
        # Idle-timeout tracking: last event from the model stream, and whether
        # the idle clock is paused (e.g. while waiting for a permission prompt).
        self.last_activity: float = 0.0
        self.idle_paused: bool = False
        # Incoming chat messages are serialized here so every message gets its
        # own reply instead of cancelling the previous message's agent.
        self.msg_queue: asyncio.Queue | None = None

    def cleanup(self):
        """Clean up resources."""
        if self.current_agent_task and not self.current_agent_task.done():
            self.current_agent_task.cancel()
        if self.drain_task and not self.drain_task.done():
            self.drain_task.cancel()


def _idle_should_fire(state: "ConnectionState", idle_timeout: float = 45.0) -> bool:
    """Return True if the idle watchdog should fire for the given connection state.

    Paused while waiting for a user permission prompt — that is not a hang.
    """
    if state.idle_paused:
        return False
    return time.time() - state.last_activity > idle_timeout


# ─── PROJECT MEMORY (ALES.md) ──────────────────────────────────────
def load_ales_md(cwd: str | None = None) -> str:
    search_dirs = [cwd] if cwd else []
    search_dirs.extend([os.getcwd(), str(Path.home())])
    for d in search_dirs:
        if not d:
            continue
        p = os.path.join(d, "ALES.md")
        if os.path.isfile(p):
            try:
                content = Path(p).read_text(encoding="utf-8", errors="replace")[:4000]
                return f"\n\n[ALES.md Project Memory]\n{content}\n"
            except (OSError, UnicodeError):
                pass
    return ""


# ─── PERMISSION SYSTEM (Deny-First) ───────────────────────────────
# Now using security.permissions module for robust shell parsing
# Legacy is_destructive kept for backward compatibility

from security.permissions import is_destructive

_permission_requests: dict = {}
_permission_results: dict = {}


# ─── LLM ROUTER & CONTEXT MANAGEMENT ────────────────────────────────
# Initialize router at module load with global config (fallback)
# Session-specific router instances will be created per WebSocket connection

_router: LLMRouter | None = None
_discovery = None  # ModelDiscovery, started on app startup
_schedule_task = None  # background schedule loop task


async def _get_router() -> LLMRouter:
    """Get or create the global router instance.

    Cloud deployments set provider keys as Render environment variables, so
    initialize the global router from them. Otherwise the fallback path (no
    session keys) and /status report an empty provider pool and chat answers
    "API anahtari yapilandirilmamis".
    """
    global _router, _discovery
    if _router is None:
        if _discovery is None:
            _discovery = get_model_discovery()
        _router = await initialize_router(
            keys=get_provider_keys(), discovery=_discovery,
        )
    return _router


async def _create_session_router(session_id: str) -> LLMRouter:
    """Create a session-specific router with session keys."""
    keys = get_effective_keys(session_id)
    if not any(keys.values()):
        # No session keys, fall back to global
        return await _get_router()

    # Create a new router with session-specific keys
    router = LLMRouter(
        config=RouterConfig(),
        registry=get_registry(),
        discovery=get_model_discovery(),
    )
    await router.initialize_session(session_id, keys)
    return router


# ─── AUTO-COMPACT (using new ContextManager) ───────────────────────
# The old estimate_tokens/should_compact/auto_compact are replaced by ContextManager
# Keep old functions for backward compatibility if needed elsewhere
def estimate_tokens(text: str) -> int:
    return TokenCounter.estimate_tokens(text)


def should_compact(messages: list, max_context: int = 8192) -> bool:
    total = sum(estimate_tokens(json.dumps(m)) for m in messages)
    return total > int(max_context * 0.70)


async def auto_compact(messages: list, client_info: tuple) -> list:
    """Legacy auto_compact - kept for compatibility."""
    _provider, client, model = client_info
    if len(messages) < 4:
        return messages
    system_msg = messages[0] if messages[0].get("role") == "system" else None
    conversation = messages[1:] if system_msg else messages
    summary_prompt = [
        {
            "role": "system",
            "content": (
                "Summarize this conversation in a dense paragraph. "
                "Keep: 1) Files created/modified with their paths, "
                "2) The current goal, 3) Errors encountered and fixes applied. "
                "Be concise and factual. Output only the summary."
            ),
        },
        {"role": "user", "content": json.dumps(conversation[-20:], ensure_ascii=False)[:6000]},
    ]
    try:
        resp = await client.chat.completions.create(model=model, messages=summary_prompt, max_tokens=1024)
        summary = resp.choices[0].message.content
    except (AttributeError, IndexError, OSError):
        summary = None
    result = []
    if system_msg:
        result.append(system_msg)
    if summary:
        result.append({"role": "assistant", "content": f"[AUTO-COMPACT SUMMARY]\n{summary}"})
    result.extend(conversation[-4:])
    return result


# ─── THOUGHT PARSER ────────────────────────────────────────────────
_THOUGHT_RE = re.compile(r"<thought>(.*?)</thought>", re.DOTALL | re.IGNORECASE)


def _extract_thoughts(text: str) -> tuple:
    if not text:
        return [], ""
    thoughts = [t.strip() for t in _THOUGHT_RE.findall(text) if t.strip()]
    cleaned = _THOUGHT_RE.sub("", text).strip()
    return thoughts, cleaned


# ─── STREAMING RESPONSE PROCESSOR ──────────────────────────────────
async def process_streaming_response(stream, ws: WebSocket, turn: int, provider: str, model: str):
    """
    Process streaming response from LLM.

    Yields thought tokens and tool calls as they arrive.
    Returns the final message object when complete.
    """

    content_buffer = ""
    tool_calls_buffer = []
    current_tool_call = None

    try:
        async for chunk in stream:
            try:
                if not chunk.choices:
                    continue

                delta = chunk.choices[0].delta

                # Stream content tokens. Some providers (e.g. NVIDIA Nemotron)
                # don't declare `content` on the delta — use getattr so a
                # missing field doesn't raise AttributeError and kill the stream.
                # Never forward model reasoning (reasoning_content / think tags)
                # to the UI; only the final answer is shown.
                content = getattr(delta, 'content', None)
                if content:
                    content_buffer += content
                    # Check for thought tags in streaming content
                    if "<thought>" in content_buffer and "</thought>" in content_buffer:
                        thoughts, _ = _extract_thoughts(content_buffer)
                        for th in thoughts:
                            if ws:
                                await ws.send_json({"type": "thought", "content": th})
                # reasoning_content (and any separate `reasoning` field) is
                # deliberately ignored here: it must never reach the UI.

                # Stream tool calls
                if delta.tool_calls:
                    for tc in delta.tool_calls:
                        try:
                            if tc.index is not None:
                                # New tool call started
                                if current_tool_call is not None:
                                    tool_calls_buffer.append(current_tool_call)

                                current_tool_call = {
                                    "id": tc.id or f"call_{tc.index}",
                                    "type": "function",
                                    "function": {
                                        "name": tc.function.name or "",
                                        "arguments": tc.function.arguments or ""
                                    }
                                }
                            else:
                                # Continuation of current tool call
                                if current_tool_call is not None and tc.function.arguments:
                                    current_tool_call["function"]["arguments"] += tc.function.arguments
                        except Exception:
                            # A single malformed tool-call chunk (e.g. InvalidTag
                            # from an unstable connection) must not kill the stream.
                            continue
            except Exception:
                # A single malformed chunk must not kill the whole stream.
                continue

        # Add the last tool call
        if current_tool_call is not None:
            tool_calls_buffer.append(current_tool_call)

        # Extract thoughts from final content
        thoughts, clean_text = _extract_thoughts(content_buffer)
        for th in thoughts:
            if ws:
                await ws.send_json({"type": "thought", "content": th})

        # Create message object compatible with non-streaming response
        class MockChoice:
            def __init__(self, content, tool_calls):
                self.message = MockMessage(content, tool_calls)

        class MockMessage:
            def __init__(self, content, tool_calls):
                self.content = content
                self.tool_calls = tool_calls

        # Convert tool calls to mock objects
        mock_tool_calls = []
        for tc in tool_calls_buffer:
            class MockToolCall:
                def __init__(self, id, name, args):
                    self.id = id
                    self.type = "function"
                    self.function = MockFunction(name, args)

            class MockFunction:
                def __init__(self, name, args):
                    self.name = name
                    self.arguments = args

            mock_tool_calls.append(MockToolCall(tc["id"], tc["function"]["name"], tc["function"]["arguments"]))

        return MockMessage(clean_text, mock_tool_calls if mock_tool_calls else None)

    except (OSError, AttributeError, TypeError, ValueError) as e:
        print(f"[STREAM ERROR] {e}")
        return None


# ─── THE REACT LOOP (STRICT CLAUDE CODE ENGINE) ────────────────────
def memory_context(session_id: str | None = None) -> str:
    """Kullanicinin kalici hafiza listenin (db user_store 'memory') sistem-prompt paragrafi.

    Hafiza user_id'ye gore db'de saklanir (P1-4), bu nedenle oturum
    kimligi gerekir. Bos ise bos string dondurur -> enjeksiyon atlanir.
    Bu kismi sahte degil: listedeki her satir gercekce sistem promptuna girer
    ve modelin cevaplarini yonlendirir."""
    user_id = None
    if session_id:
        _sdata = get_session_data(session_id) or {}
        user_id = _sdata.get("user_id")
    mem = load_memory(user_id) if user_id else {}
    items = mem.get("short") or []
    lines = [f"- {m.get('text')}" for m in items if m.get("text")]
    if not lines:
        return ""
    return "\n\nKULLANICI HAFIZASI (bu hatirlamlari goz bulundur):\n" + "\n".join(lines)


async def run_agent(user_message: str, ws: WebSocket = None, conversation_history: list | None = None, session_id: str | None = None, conn_state: 'ConnectionState | None' = None, image: str | None = None, file: dict | None = None, effort: str | None = None):
    """
    Strict 15-iteration ReAct loop with free-provider engine.

    When `image` (a base64 data URL) is given, the turn is routed to the
    vision layer (route_vision) as a multimodal OpenAI message so the model
    actually receives the image instead of a text upload URL.

    Flow each turn:
      1. LLM receives messages + 10-tool schemas via LLMRouter
      2. If <thought> tags present → stream to UI as 🧠
      3. If tool_calls present → execute tool → append Observation → loop
      4. If no tool_calls → final answer, return
      5. On bash failure (stderr / exit!=0) → feed error back, LLM self-corrects
      6. On LLM error → LLMRouter handles failover with circuit breaker

    Session isolation: Each session has its own cwd, todos, conversation history, and API keys.
    Context management: ContextManager handles auto-compact at 70% window.
    Loop guard: LoopGuard prevents infinite loops and stalls.
    """
    # Create or get session-specific router
    if session_id:
        router = await _create_session_router(session_id)
    else:
        router = await _get_router()

    # Image turn: route to the vision layer as a multimodal OpenAI message.
    # The model receives the base64 image_url instead of a text URL.
    if image:
        base_prompt = get_system_prompt("lubv") or BASE_SYSTEM
        vision_messages = [{"role": "system", "content": base_prompt}]
        for m in (conversation_history or []):
            vision_messages.append({
                "role": m.get("role", "user"),
                "content": m.get("content", ""),
            })
        vision_messages.append({
            "role": "user",
            "content": [
                {"type": "text", "text": user_message},
                {"type": "image_url", "image_url": {"url": image}},
            ],
        })
        try:
            res = await route_vision(vision_messages)
        except RouterError as e:
            yield {"type": "error", "content": f"Gorsel islenemedi: {e}"}
            return
        content = (res or {}).get("content") or ""
        yield {"type": "response", "content": content or "(Gorsel anlasilamadi.)"}
        return

    # Get session-specific context
    cwd = get_user_cwd(session_id) if session_id else get_cwd()
    if not cwd:
        cwd = get_cwd()

    # Initialize Phase 3 components
    project_memory = get_project_memory(cwd)
    checkpoint_manager = get_checkpoint_manager()

    # Personality (dost / is_ortagi / ajan): session config override, else global default
    personality = None
    if session_id:
        _sdata = get_session_data(session_id) or {}
        personality = (_sdata.get("config") or {}).get("personality")

    # Custom system prompt: tek dosya (system_prompts.json), Ayarlar'dan duzenlenebilir.
    # Degilse kodda tutulan BASE_SYSTEM kullanilir.
    custom_prompt = get_system_prompt("lubv")
    base_prompt = custom_prompt if custom_prompt else BASE_SYSTEM

    # Build system prompt with project memory and CLAUDE.md
    system_prompt = (
        base_prompt
        + f"\n\n{get_personality_text(personality)}"
        + load_ales_md(cwd)
        + project_memory.get_context_for_agent()
        + memory_context(session_id)
        + f"\n\nCurrent working directory: {cwd}"
        + f"\nDate/time: {time.strftime('%Y-%m-%d %H:%M:%S')}"
    )

    if conversation_history is None:
        conversation_history = []

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(conversation_history)

    def _sanitize_tool_output(raw_out: str | None) -> str:
        """Sanitize tool output fed back to the model as an observation.

        Raw <error> / [ERROR] tool output must never reach the model as an
        observation, otherwise the model can echo it back as the final reply.
        """
        if not raw_out:
            return "Observation:\n(no output)"
        s = str(raw_out).strip()
        if s.startswith("[ERROR]") or s.startswith("<error>") or "<error>" in s:
            return "Observation: Tool returned an error."
        return f"Observation:\n{raw_out}"

    # Terminal errors are surfaced both as an error event (toast) and as an
    # assistant message in the transcript so the reason persists in chat.
    def _terminal_error(reason: str):
        messages.append({"role": "assistant", "content": f"⚠️ {reason}"})
        return {"type": "error", "content": reason}

    # File attachment (non-image): read its text and prepend it to the user
    # message so the agent can answer about the file. Images are handled
    # above via route_vision and return early.
    if file:
        if isinstance(file, dict):
            file_name = file.get("name") or "eklenen dosya"
            file_path = file.get("path") or file.get("url") or ""
        else:
            file_path = str(file)
            file_name = os.path.basename(file_path) or "eklenen dosya"
        if not file_path:
            yield _terminal_error("Eklenti dosya yolu bulunamadi. Dosyayi tekrar ekleyip gonderin.")
            return
        ext = os.path.splitext(file_name)[1].lower()
        text_exts = {".txt", ".md", ".py", ".js", ".json", ".csv", ".log"}
        if ext not in text_exts:
            yield _terminal_error(f"Desteklenmeyen dosya turu: {ext or '(bilinmey)'}. Lutfen .txt, .md, .py, .js, .json, .csv veya .log uzantilidir bir dosya ekleyin.")
            return
        file_text = execute_tool("read_file", {"path": file_path, "session_id": session_id})
        if file_text.startswith("[ERROR]"):
            yield _terminal_error(f"Dosya okunamadi: {file_text}")
            return
        if "\x00" in file_text:
            yield _terminal_error(f"Binary dosya okunamiyor: {file_name}. Lutfen bir metin dosyasi ekleyin.")
            return
        user_message = f"[Ekli dosya: {file_name}]\n{file_text}\n\n---\nKullanici mesaji: {user_message}"

    messages.append({"role": "user", "content": user_message})

    if not router.providers:
        # No provider keys available — cannot answer. Tell the UI so the
        # user sees an actionable error instead of an infinite loading state.
        yield _terminal_error("Yapılandırılmış AI sağlayıcısı yok. Lütfen Ayarlar'dan en az bir API anahtarı ekleyin.")
        return

    # Get initial model from router for ContextManager and plan creation
    first_provider, first_client, first_model = await router.get_next_available()
    if not first_model:
        first_model = "gpt-4o-mini"  # fallback

    # Check for plan mode trigger
    plan_mode = False
    if user_message.lower().startswith(("plan:", "plan mode:", "/plan")):
        plan_mode = True
        goal = user_message.split(":", 1)[1].strip() if ":" in user_message else user_message
        yield {"type": "status", "content": f"📋 Plan modu: '{goal}' için plan oluşturuluyor..."}
        plan = await create_plan_from_goal(goal, router, first_model, cwd)
        plan_manager.set_current_plan(plan)
        # Present plan for approval
        plan_text = f"\n📋 **Execution Plan: {plan.goal}**\n\n"
        for i, step in enumerate(plan.steps, 1):
            tool_info = f" [{step.tool}]" if step.tool else ""
            plan_text += f"{i}. {step.description}{tool_info}\n"
        plan_text += "\nPlan hazır. Onaylamak için 'approve_plan' veya reddetmek için 'reject_plan' yazın."
        yield {"type": "response", "content": plan_text}
        return

    # Initialize context manager and loop guard
    context_mgr = ContextManager(model=first_model, compact_threshold=0.70, reserve_tokens=1024)
    loop_guard = LoopGuard(max_turns=MAX_AGENT_TURNS, stall_threshold=3)

    # Guc/effort -> sicaklik (dusuk=daha kararlı, yuksek=daha yaratici).
    # Varsayilan "orta". Sohbette secilmezse eski davranis (0.1) korunur.
    if effort:
        temperature = {"dusuk": 0.4, "orta": 0.7, "yuksek": 1.0, "max": 1.0, "xhigh": 1.0, "ultra": 1.0, "kod": 1.0, "code": 1.0}.get(effort.strip().lower(), 0.7)
    else:
        temperature = 0.1

    turn = 0
    used_tools = False
    consecutive_failures = 0  # prevents endless error loop on bad connection

    while turn < MAX_AGENT_TURNS:
        turn += 1

        # Loop guard: check for stalls and repeated tools
        should_continue, reason = loop_guard.should_continue()
        if not should_continue:
            # Never leave the user in an infinite "thinking" state with no
            # reply. Surface the reason as an error so the UI can show it.
            if not used_tools:
                yield _terminal_error(f"Yanıt üretilemedi: {reason or 'maksimum tur sayısına ulaşıldı'}. Lütfen tekrar deneyin.")
                return
            yield {"type": "response", "content": f"⚠️ {reason}. Görev tamamlanmamış olabilir."}
            return

        # HOOK: pre_turn
        messages = await hooks.run_pre_turn(session_id or "", turn, messages)

        # Check if we need to compact before this turn
        if context_mgr.should_compact(messages):
            yield {"type": "status", "content": "🗜️ Bağlam çok büyük, otomatik sıkıştırma yapılıyor..."}
            # Get a client for compacting (use router to get any working provider)
            compact_client = None
            compact_model = None
            compact_provider = None
            # Try to get a working client for summarization
            for prov in router.providers.values():
                if prov.is_healthy:
                    compact_client = prov.client
                    compact_model = prov.model
                    compact_provider = prov.name
                    break
            if compact_client:
                messages = await auto_compact(messages, (compact_provider, compact_client, compact_model))
            else:
                # Fallback: simple truncation
                messages = context_mgr.trim_to_fit(messages)
            yield {"type": "status", "content": "✅ Auto-compact tamamlandı."}

        # Get next available provider from router (handles failover)
        # KULLANICI SECILI MODEL: ayarlandiginda zincir atlanip direkt bu model calistirilir.
        selected_model = None
        if session_id:
            _sdata = get_session_data(session_id) or {}
            selected_model = (_sdata.get("config") or {}).get("selected_model")

        if selected_model and selected_model.get("provider") and selected_model.get("model"):
            prov = router.providers.get(selected_model["provider"])
            if prov and prov.is_healthy and not router._is_model_broken(prov.provider, selected_model["model"]):
                # Use the ProviderClient wrapper (has retry, circuit breaker, 422 handling),
                # not the raw AsyncOpenAI client.
                provider, client, model = selected_model["provider"], prov, selected_model["model"]
            else:
                # Selected model is unhealthy or broken — fail over to next available.
                provider, client, model = await router.get_next_available(effort=effort)
        else:
            provider, client, model = await router.get_next_available(effort=effort)
        if not provider:
            # All providers are temporarily unhealthy — surface an error so
            # the UI doesn't stay in an infinite loading state.
            yield _terminal_error("Tüm sağlayıcılar geçici olarak kullanılamıyor. Lütfen kısa bir süre sonra tekrar deneyin.")
            return

        yield {"type": "thinking", "content": f"Turn {turn}/{MAX_AGENT_TURNS} · {provider}:{model}"}

        try:
            # Streaming LLM response via router's provider client
            try:
                # NVIDIA Nemotron models support disabling native thinking via
                # chat_template_kwargs. Never send this to Groq or Gemini.
                extra_kwargs = {}
                if provider == "nvidia":
                    extra_kwargs["extra_body"] = {
                        "chat_template_kwargs": {"enable_thinking": False}
                    }
                stream = await client.chat_completions_create(
                    model=model,
                    messages=messages,
                    tools=TOOLS,
                    tool_choice="auto",
                    max_tokens=4096,
                    temperature=temperature,
                    stream=True,
                    **extra_kwargs,
                )
            except Exception as e:
                # InvalidTag / malformed response from provider on unstable
                # connection — treat as provider failure and failover.
                logger.error("Provider %s:%s error: %s", provider, model, e, exc_info=True)
                router.record_failure(provider)
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    yield _terminal_error(f"{provider}:{model} sunucusuna baglanilamadi veya model yanit vermiyor. Internet baglantinizi ve API anahtarınızı kontrol edip tekrar deneyin.")
                    return
                yield {"type": "status", "content": f"⚠️ Sağlayıcı hata verdi, yeniden deneniyor ({type(e).__name__})."}
                await asyncio.sleep(1.5)
                turn -= 1
                continue

            # Process streaming response
            try:
                msg = await process_streaming_response(stream, ws, turn, provider, model)
            except Exception as e:
                # InvalidTag / malformed response from provider on unstable
                # connection — treat as provider failure and failover.
                logger.error("Provider %s:%s error: %s", provider, model, e, exc_info=True)
                router.record_failure(provider)
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    yield _terminal_error(f"{provider}:{model} sunucusuna baglanilamadi veya model yanit vermiyor. Internet baglantinizi ve API anahtarınızı kontrol edip tekrar deneyin.")
                    return
                yield {"type": "status", "content": f"⚠️ Sağlayıcı hata verdi, yeniden deneniyor ({type(e).__name__})."}
                await asyncio.sleep(1.5)
                turn -= 1
                continue
            if msg is None:
                # Provider failed — mark unhealthy so failover skips it.
                logger.error("Provider %s:%s returned None (no message)", provider, model)
                router.record_failure(provider)
                consecutive_failures += 1
                if consecutive_failures >= 3:
                    yield _terminal_error(f"{provider}:{model} sunucusuna baglanilamadi veya model yanit vermiyor. Internet baglantinizi ve API anahtarınızı kontrol edip tekrar deneyin.")
                    return
                yield {"type": "status", "content": "⚠️ Sağlayıcı hata verdi, yeniden deneniyor."}
                # Brief backoff so an unstable connection doesn't hammer the
                # provider with instant retries (repeating "api error" on UI).
                await asyncio.sleep(1.5)
                turn -= 1
                continue

            # Mark provider as successful — only count successful turns toward stall guard
            # (provider failures must not consume loop-guard turns, otherwise a transient
            # provider error looks like a stall and blocks legitimate no-tool-call answers).
            loop_guard.start_turn()
            router.record_success(provider)
            consecutive_failures = 0

            # Stream <thought> tags
            thoughts, clean_text = _extract_thoughts(msg.content or "")
            for th in thoughts:
                yield {"type": "thought", "content": th}

            # Cost tracking: estimate tokens for this turn
            if session_id:
                input_text = json.dumps(messages, ensure_ascii=False)
                output_text = msg.content or ""
                record_usage(
                    session_id=session_id,
                    model=model,
                    input_tokens=len(input_text) // 4,
                    output_tokens=len(output_text) // 4,
                    tool="llm",
                    turn=turn
                )

            # No tool calls → final answer
            if not msg.tool_calls:
                if used_tools:
                    yield {"type": "status", "content": "✅ Görev tamamlandı."}
                # Never send raw tool <error> output as the reply.
                final_content = clean_text or "(Tamamlandı)"
                if final_content.strip().startswith("[ERROR]") or "<error>" in final_content:
                    final_content = "Üzgünüm, bir araç hatası oluştu. Lütfen tekrar deneyin."
                yield {"type": "response", "content": final_content}
                return

            # Append assistant message with tool calls
            used_tools = True
            messages.append({
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                    }
                    for tc in msg.tool_calls
                ],
            })

            # Execute each tool call
            for tool_call in msg.tool_calls:
                fn_name = tool_call.function.name
                try:
                    fn_args = json.loads(tool_call.function.arguments)
                except json.JSONDecodeError:
                    fn_args = {}

                # Add session_id to tool args for filesystem tools
                if session_id and fn_name in ("read_file", "write_file", "edit_file", "glob_search", "grep_search", "bash", "run_bash"):
                    fn_args["session_id"] = session_id

                # ── HOOK: pre_tool ────────────────────────────────────
                hook_ctx = create_hook_context(
                    tool_name=fn_name,
                    args=fn_args,
                    session_id=session_id,
                    turn=turn
                )
                hook_result = await hooks.run_pre_tool(hook_ctx)

                if not hook_result.allowed:
                    observation = f"Observation: Hook denied tool: {hook_result.message or 'Not allowed'}"
                    yield {"type": "tool_denied", "tool": fn_name, "reason": hook_result.message}
                    # Append tool result for denied tool
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": observation[:5000],
                    })
                    continue

                # Use modified args if hook provided them
                if hook_result.modified_args:
                    fn_args = hook_result.modified_args

                # Track if tool was executed to ensure observation is set
                tool_executed = False
                observation = ""

                try:
                    # ── PERMISSION GATE (deny-first, all tools) ──────────
                    # Check command permission for bash
                    if fn_name in ("bash", "run_bash"):
                        cmd = fn_args.get("command", "")
                        allowed, reason = check_command_permission(cmd, session_id)
                        if not allowed:
                            # Request user permission for potentially destructive commands
                            yield {"type": "permission_request", "command": cmd, "tool_call_id": tool_call.id, "reason": reason}
                            req_id = tool_call.id
                            # Use per-connection state if available, fall back to globals
                            if conn_state:
                                # Pause the idle watchdog while we wait for the user
                                # to answer the permission prompt — this is not a hang.
                                conn_state.idle_paused = True
                                conn_state.permission_requests[req_id] = asyncio.Event()
                                conn_state.permission_results[req_id] = None
                                try:
                                    await asyncio.wait_for(conn_state.permission_requests[req_id].wait(), timeout=120)
                                except TimeoutError:
                                    conn_state.permission_results[req_id] = False
                                allowed = conn_state.permission_results.pop(req_id, False)
                                conn_state.permission_requests.pop(req_id, None)
                                conn_state.idle_paused = False
                                conn_state.last_activity = time.time()
                            else:
                                _permission_requests[req_id] = asyncio.Event()
                                _permission_results[req_id] = None
                                try:
                                    await asyncio.wait_for(_permission_requests[req_id].wait(), timeout=120)
                                except TimeoutError:
                                    _permission_results[req_id] = False
                                allowed = _permission_results.pop(req_id, False)
                                _permission_requests.pop(req_id, None)

                            if not allowed:
                                observation = "Observation: Kullanıcı bu komutu reddetti. Farklı bir yaklaşım dene."
                                yield {"type": "tool_denied", "tool": fn_name, "command": cmd, "reason": reason}
                            else:
                                yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                                raw_out = await asyncio.get_event_loop().run_in_executor(
                                    EXECUTOR, execute_tool, fn_name, fn_args
                                )
                                # HOOK: post_tool
                                raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                                observation = _sanitize_tool_output(raw_out)
                                yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:6000]}
                                tool_executed = True
                        else:
                            # Command is allowed, execute directly
                            yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                            raw_out = await asyncio.get_event_loop().run_in_executor(
                                EXECUTOR, execute_tool, fn_name, fn_args
                            )
                            # HOOK: post_tool
                            raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                            observation = _sanitize_tool_output(raw_out)
                            yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:6000]}
                            tool_executed = True

                    # Check file write permission for write_file and edit_file
                    elif fn_name in ("write_file", "edit_file"):
                        path = fn_args.get("path") or fn_args.get("file_path", "")
                        allowed, reason = check_file_write_permission(path, session_id)
                        if not allowed:
                            observation = f"Observation: Permission denied: {reason}"
                            yield {"type": "tool_denied", "tool": fn_name, "reason": reason}
                        else:
                            yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                            raw_out = await asyncio.get_event_loop().run_in_executor(
                                EXECUTOR, execute_tool, fn_name, fn_args
                            )
                            # HOOK: post_tool
                            raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                            observation = _sanitize_tool_output(raw_out)
                            yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:6000]}
                            tool_executed = True

                    # Check sub-agent permission for task tool
                    elif fn_name == "task":
                        # Sub-agent will use its own tools, check if they're allowed
                        allowed, reason = check_subagent_permission("task")
                        if not allowed:
                            observation = f"Observation: Permission denied: {reason}"
                            yield {"type": "tool_denied", "tool": fn_name, "reason": reason}
                        else:
                            yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                            raw_out = await asyncio.get_event_loop().run_in_executor(
                                EXECUTOR, execute_tool, fn_name, fn_args
                            )
                            # HOOK: post_tool
                            raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                            observation = _sanitize_tool_output(raw_out)
                            yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:6000]}
                            tool_executed = True

                    # TODO_WRITE: also broadcast todos to UI
                    elif fn_name == "todo_write":
                        yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                        raw_out = await asyncio.get_event_loop().run_in_executor(
                            EXECUTOR, execute_tool, fn_name, fn_args
                        )
                        # HOOK: post_tool
                        raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                        observation = _sanitize_tool_output(raw_out)
                        yield {"type": "tool_result", "tool": fn_name, "result": raw_out}
                        tool_executed = True
                        # Broadcast updated todos to frontend
                        if session_id:
                            yield {"type": "todos", "items": get_user_todos(session_id)}
                        else:
                            yield {"type": "todos", "items": get_todos()}

                    # ALL OTHER TOOLS (read_file, grep_search, glob_search, git_*, web_*)
                    else:
                        yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                        raw_out = await asyncio.get_event_loop().run_in_executor(
                            EXECUTOR, execute_tool, fn_name, fn_args
                        )
                        # HOOK: post_tool
                        raw_out = await hooks.run_post_tool(hook_ctx, raw_out)
                        observation = _sanitize_tool_output(raw_out)
                        yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:6000]}
                        tool_executed = True

                except Exception as e:
                    # If tool execution fails, create error observation
                    observation = f"Observation: Tool execution failed: {e}"
                    yield {"type": "tool_error", "tool": fn_name, "error": str(e)}
                    loop_guard.record_error()
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": observation[:5000],
                    })
                    continue

                # Record tool call for loop guard
                if tool_executed:
                    loop_guard.record_tool_call(fn_name)

                    # Run verification for this tool execution
                    if session_id:
                        checks = create_default_verifications_for_task(
                            "file_write" if fn_name in ("write_file", "edit_file") else "bash_command",
                            path=fn_args.get("path") or fn_args.get("file_path", ""),
                            command=fn_args.get("command", ""),
                        )
                        if checks:
                            # Run verification async (don't block the main loop)
                            asyncio.create_task(
                                verification_loop.run_verifications(checks, session_id, execute_tool)
                            )

                    # Create checkpoint for significant changes
                    if fn_name in ("write_file", "edit_file", "bash") and session_id:
                        cmd = fn_args.get("command", "") if fn_name == "bash" else ""
                        path = fn_args.get("path") or fn_args.get("file_path", "")
                        checkpoint_manager.create_checkpoint(
                            session_id=session_id,
                            label=f"{fn_name}: {path or cmd[:50]}",
                            cwd=cwd,
                            message_count=turn
                        )

                # Always append tool result as observation (even on error)
                if tool_executed or observation:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tool_call.id,
                        "content": observation[:5000] if observation else "Tool execution failed",
                    })

            # HOOK: post_turn
            await hooks.run_post_turn(session_id or "", turn, messages, None)

            # Run end-of-turn verification if we have a plan
            if plan_manager._current_plan and plan_manager._current_plan.status == PlanStatus.EXECUTING:
                current_step = plan_manager._current_plan.steps[plan_manager._current_plan.current_step]
                if current_step.status == "completed":
                    # Move to next step or complete plan
                    plan_manager._current_plan.current_step += 1
                    if plan_manager._current_plan.current_step >= len(plan_manager._current_plan.steps):
                        plan_manager._current_plan.status = PlanStatus.COMPLETED
                        yield {"type": "status", "content": "✅ Plan execution completed"}
                    else:
                        next_step = plan_manager._current_plan.steps[plan_manager._current_plan.current_step]
                        yield {"type": "status", "content": f"▶️ Next step: {next_step.description}"}

        except Exception as e:  # was BaseException — CancelledError must propagate so stop/watchdog work
            # Router handles failover via circuit breaker. Surface the error
            # so the user sees something happened instead of a silent retry,
            # then continue to the next turn/provider.
            if provider:
                router.record_failure(provider)
            yield {"type": "status", "content": f"⚠️ Sağlayıcı hata verdi, yeniden deneniyor ({type(e).__name__})."}
            turn -= 1
            continue

    messages.append({"role": "assistant", "content": "⚠️ Maksimum tur sayısına (15) ulaşıldı. Görev tamamlanmamış olabilir."})
    yield {"type": "response", "content": "⚠️ Maksimum tur sayısına (15) ulaşıldı. Görev tamamlanmamış olabilir."}


# ─── WEBSOCKET ENDPOINT ──────────────────────────────────────────

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()

    # Authenticate WebSocket connection
    # Try to get session from query params or first message
    session_id = ws.query_params.get("session_id")
    access_code = ws.query_params.get("access_code")

    authenticated_session_id = await authenticate_websocket(ws, access_code, session_id)
    if not authenticated_session_id:
        await ws.send_json({"type": "error", "content": "Authentication required. Provide session_id or access_code."})
        await ws.close(code=4001)
        return

    # Create per-connection state
    conn_state = ConnectionState(authenticated_session_id)
    conn_state.msg_queue = asyncio.Queue()

    # Load conversation history from session
    history = get_conversation_history(authenticated_session_id, limit=30)
    if history:
        conn_state.conversation_history = history

    async def _drain_message_queue():
        """Run queued chat messages one at a time; each message gets its own reply.

        A new message never cancels an in-progress agent (only the user stop
        button does), so several messages sent in a row are answered in order.
        """
        while True:
            try:
                user_msg, image_data, file_data, effort = await conn_state.msg_queue.get()
            except asyncio.CancelledError:
                return  # drain task cancelled (shutdown / disconnect)
            try:
                # Persist the user message right before it is answered, so
                # history order matches execution order.
                add_conversation_message(
                    authenticated_session_id,
                    {"role": "user", "content": user_msg, "image": image_data},
                )
                conn_state.current_agent_task = asyncio.create_task(
                    run_agent_task(user_msg, image_data, file_data, effort)
                )
                await conn_state.current_agent_task
            except asyncio.CancelledError:
                # Current message cancelled by user stop: continue with the
                # next queued message so it still gets a reply.
                pass
            except Exception as e:
                # Keep the queue alive even if one message errors.
                # Log the full traceback and never send an empty "Agent error:".
                logger.error("Agent error for session %s", authenticated_session_id, exc_info=True)
                try:
                    await ws.send_json({"type": "error", "content": f"Agent error: {type(e).__name__}: {e}"})
                except Exception:
                    pass
            finally:
                conn_state.current_agent_task = None

    # Get user context for this session
    context = get_user_context(authenticated_session_id)
    if context:
        conn_state.cwd = context.cwd or get_cwd()
        set_user_cwd(authenticated_session_id, conn_state.cwd)

    async def run_agent_task(user_msg: str, image: str | None = None, file: dict | None = None, effort: str | None = None):
        """Run agent and send events to WebSocket.

        Plain chat must never hang: if the model sends nothing for 45 seconds,
        a short Turkish error is shown. Long agent tasks that keep streaming
        events, and waiting permission prompts, are NOT killed.
        """
        IDLE_TIMEOUT = 45.0
        OVERALL_TIMEOUT = 110.0  # Hard deadline for the entire response
        conn_state.cancel_flag = False
        conn_state.last_activity = time.time()
        conn_state.idle_paused = False

        forward_task: asyncio.Task | None = None
        watchdog_task: asyncio.Task | None = None

        async def _run_and_forward():
            async for event in run_agent(user_msg, ws, conn_state.conversation_history, authenticated_session_id, conn_state, image=image, file=file, effort=effort):
                conn_state.last_activity = time.time()
                if conn_state.cancel_flag:
                    await ws.send_json({"type": "status", "content": "⏹️ Agent cancelled by user"})
                    return
                await ws.send_json(event)
                if event["type"] == "response":
                    conn_state.conversation_history.append({"role": "assistant", "content": event["content"]})
                    add_conversation_message(authenticated_session_id, {"role": "assistant", "content": event["content"]})
                    # Trim history
                    if len(conn_state.conversation_history) > 60:
                        conn_state.conversation_history = conn_state.conversation_history[-40:]
                elif event["type"] == "error":
                    # Persist the error reason in the chat transcript so it
                    # outlives the toast.
                    conn_state.conversation_history.append({"role": "assistant", "content": event["content"]})
                    add_conversation_message(authenticated_session_id, {"role": "assistant", "content": event["content"]})
                    if len(conn_state.conversation_history) > 60:
                        conn_state.conversation_history = conn_state.conversation_history[-40:]

        async def _watchdog():
            while True:
                await asyncio.sleep(3)
                if _idle_should_fire(conn_state, IDLE_TIMEOUT):
                    if forward_task and not forward_task.done():
                        forward_task.cancel()
                    try:
                        await ws.send_json({"type": "error", "content": "Cevap alınamadı, lütfen tekrar deneyin."})
                    except Exception:
                        pass
                    return

        forward_task = asyncio.create_task(_run_and_forward())
        watchdog_task = asyncio.create_task(_watchdog())

        async def _race():
            await asyncio.wait([forward_task, watchdog_task], return_when=asyncio.FIRST_COMPLETED)

        try:
            await asyncio.wait_for(_race(), timeout=OVERALL_TIMEOUT)
        except asyncio.TimeoutError:
            # Overall deadline exceeded — cancel everything and surface an error
            # so the user sees something instead of endless dots.
            for t in (forward_task, watchdog_task):
                if t and not t.done():
                    t.cancel()
            try:
                await ws.send_json({"type": "error", "content": "Yanıt üretme süresi aşıldı, lütfen tekrar deneyin."})
            except Exception:
                pass
            return
        except asyncio.CancelledError:
            raise
        finally:
            for t in (forward_task, watchdog_task):
                if t and not t.done():
                    t.cancel()

        # Surface any error raised by the agent run. A closed socket (client
        # gone) is not an agent error: stop quietly so the drain loop stays
        # alive and queued messages still get answered. run_agent_task never
        # raises into the drain loop, so its except block cannot emit a raw
        # "Agent error:" send on a dead socket.
        if forward_task and forward_task.done() and not forward_task.cancelled():
            exc = forward_task.exception()
            if exc is not None:
                if isinstance(exc, WebSocketDisconnect):
                    return
                logger.error("Agent task error for session %s", authenticated_session_id, exc_info=exc)
                try:
                    await ws.send_json({"type": "error", "content": "Ajan hatası oluştu, lütfen tekrar deneyin."})
                except Exception:
                    # Socket already closed — nothing more can be sent.
                    pass

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "chat")

            if msg_type == "chat":
                raw_message = data.get("message", "")
                user_msg = ""
                image_data = None
                file_data = None
                if isinstance(raw_message, dict):
                    user_msg = raw_message.get("text", "") or ""
                    image_data = raw_message.get("image")
                    file_data = raw_message.get("file") or raw_message.get("files")
                    # Normalize: frontend may send a list under "files"; backend
                    # expects a single file dict. Take the first one.
                    if isinstance(file_data, list) and file_data:
                        file_data = file_data[0]
                else:
                    user_msg = str(raw_message)
                if not user_msg.strip() and not image_data and not file_data:
                    continue

                # Queue the message; the drain task answers each one in order.
                # An in-progress agent is NOT cancelled by a new message.
                await conn_state.msg_queue.put((user_msg, image_data, file_data, data.get("effort")))
                if conn_state.drain_task is None or conn_state.drain_task.done():
                    conn_state.drain_task = asyncio.create_task(_drain_message_queue())

            elif msg_type == "permission_response":
                req_id = data.get("tool_call_id")
                allowed = data.get("allowed", False)
                if req_id in conn_state.permission_requests:
                    conn_state.permission_results[req_id] = allowed
                    conn_state.permission_requests[req_id].set()

            elif msg_type == "cancel":
                # Stop button: cancel the in-flight agent only. The queue drain
                # stays alive so queued messages still get answered in order.
                conn_state.cancel_flag = True
                task = conn_state.current_agent_task
                if task and not task.done():
                    task.cancel()
                    try:
                        await task
                    except asyncio.CancelledError:
                        pass
                    # Only clear the field if the drain hasn't already started
                    # the next queued message as a new current_agent_task.
                    if conn_state.current_agent_task is task:
                        conn_state.current_agent_task = None
                    await ws.send_json({"type": "status", "content": "⏹️ Agent stopped by user"})
                else:
                    await ws.send_json({"type": "status", "content": "Çalışan ajan yok, durdurulacak şey yok."})

            elif msg_type == "clear":
                conn_state.conversation_history = []
                await ws.send_json({"type": "status", "content": "Konuşma temizlendi."})
                await ws.send_json({"type": "todos", "items": []})

    except WebSocketDisconnect:
        conn_state.cleanup()
    except (OSError, RuntimeError, ValueError) as e:
        print(f"[WS ERROR] {e}")
        conn_state.cleanup()


from security.auth import UserContext


# ─── REST ENDPOINTS ──────────────────────────────────────────────
@app.get("/status")
async def status(request: Request):
    # Health check — no session required (Render calls this unauthenticated).
    # When a bearer token is provided, report the authenticated session's cwd
    # so per-session state is visible; otherwise fall back to the global cwd.
    router = await _get_router()

    available = [p.provider.value for p in router.providers.values() if p.is_healthy]
    session_id = None
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth and auth.startswith("Bearer "):
        payload = decode_access_token(auth[7:])
        if payload:
            session_id = payload.get("sid")
    cwd = get_user_cwd(session_id) if session_id else get_cwd()
    return {
        "status": "running",
        "version": "8.0",
        "providers": available,
        "has_keys": len(available) > 0,
        "cwd": cwd,
        "tools": len(TOOLS),
        "architecture": "Claude Code 1:1 (10 Primitives: bash, read_file, write_file, edit_file, grep_search, glob_search, task, todo_write, git_status, git_diff, git_log, git_commit, git_push, git_branch, web_search, web_fetch)",
    }


@app.get("/config")
async def get_config(context: Annotated[UserContext, Depends(get_current_user_context)]):
    cfg = load_config()
    # Mask keys in response
    masked = {}
    for k, v in cfg.items():
        if k.endswith("_key") and v:
            masked[k] = v[:8] + "..." if len(v) > 8 else "***"
        else:
            masked[k] = v
    return masked


# ─── CONFIG FIELD WHITELIST ──────────────────────────────────────────
# Only these fields can be set via POST /config to prevent mass-assignment attacks
ALLOWED_CONFIG_FIELDS = {
    # Model configuration
    "model", "models", "timeouts", "max_out",
    # Mode / personality configuration
    "mode", "modes", "personality",
    # Provider API keys (these are stored per-session, not in global config)
    "groq_key", "gemini_key", "nvidia_key", "elevenlabs_key",
    # Council configuration
    "council",
    # Big ALES configuration
    "big_ales",
    # System prompts
    "system_prompts",
    # Working directory
    "cwd",
    # Other safe fields
    "version", "architecture",
}

@app.post("/config")
async def set_config(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    data = await request.json()
    # Validate and filter config fields against whitelist
    filtered_config = {}
    for key, value in data.items():
        if key in ALLOWED_CONFIG_FIELDS:
            filtered_config[key] = value
        else:
            # Log rejected field for debugging
            print(f"[CONFIG] Rejected unauthorized field: {key}")
    # Store config in session instead of global file
    update_data = {"config": filtered_config}
    if "cwd" in filtered_config:
        update_data["cwd"] = filtered_config["cwd"]
    update_session_data(context.session_id, update_data)
    return {"ok": True, "accepted_fields": list(filtered_config.keys())}


# ─── MODES & PERSONALITIES ─────────────────────────────────────────
@app.get("/api/modes")
async def api_modes():
    """List available routing modes (task/cheat/auto/multi/...)."""
    return {"success": True, "modes": list_modes(), "active": get_mode()}


@app.get("/api/personalities")
async def api_personalities():
    """List personalities (Dost / Is ortagi / Ajan) with active flag."""
    return {"success": True, "personalities": list_personalities(), "active": get_personality()}


@app.post("/api/personalities/set")
async def api_personalities_set(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Set active personality (stored per-session via config)."""
    data = await request.json()
    personality = (data.get("personality") or "").strip()
    if not personality:
        return JSONResponse({"success": False, "error": "personality required"}, status_code=400)
    try:
        set_personality(personality)
    except ValueError as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=400)
    # Also mirror into the current session config so the running chat picks it up.
    try:
        data = get_session_data(context.session_id) or {}
        cfg = dict(data.get("config") or {})
        cfg["personality"] = personality
        update_session_data(context.session_id, {"config": cfg})
    except Exception:
        pass
    return {"success": True, "personality": personality}


@app.get("/api/persona")
async def api_persona_get():
    """Get the custom system prompt (tek dosya: system_prompts.json)."""
    text = get_system_prompt("lubv")
    return {"success": True, "enabled": bool(text), "text": text, "chars": len(text)}


@app.post("/api/persona")
async def api_persona_set(request: Request):
    """Save/enable/disable the custom system prompt."""
    data = await request.json()
    text = data.get("text")
    enabled = data.get("enabled")
    if text is None and enabled is None:
        return JSONResponse({"success": False, "error": "text or enabled required"}, status_code=400)
    try:
        result = set_system_prompt("lubv", text=text, enabled=enabled)
    except (OSError, ValueError) as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=400)
    return {"success": True, **result}


# ─── HAFIZA (TASARIM.MD #3 / Hafiza ekrani): bunu unutma / unut, düzenle, hepsini sil
# Kalici: memory 'short' listesi, user_id'ye gore db user_store'da (P1-4).
@app.get("/api/memory")
async def api_memory_get(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Kullanicinin hafiza girdilerini dondurur."""
    return {"success": True, "items": (load_memory(context.user_id) or {}).get("short") or []}


@app.post("/api/memory")
async def api_memory_add(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Yeni hatirlatma ekler ("bunu unutma")."""
    data = await request.json()
    text = (data.get("text") or "").strip()
    if not text:
        return JSONResponse({"success": False, "error": "metin gerekli"}, status_code=400)
    mem = load_memory(context.user_id) or {"short": [], "fiverr_tasks": [], "pending_approvals": []}
    items = list(mem.get("short") or [])
    item = {"id": str(int(time.time() * 1000)), "text": text, "time": time.strftime("%Y-%m-%d %H:%M:%S")}
    items.insert(0, item)
    mem["short"] = items
    save_memory(context.user_id, mem)
    return {"success": True, "item": item}


@app.put("/api/memory/{item_id}")
async def api_memory_edit(item_id: str, request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Mevcut bir hatirlatmayı düzenler."""
    data = await request.json()
    text = (data.get("text") or "").strip()
    if not text:
        return JSONResponse({"success": False, "error": "metin gerekli"}, status_code=400)
    mem = load_memory(context.user_id) or {"short": [], "fiverr_tasks": [], "pending_approvals": []}
    items = list(mem.get("short") or [])
    for m in items:
        if str(m.get("id")) == item_id:
            m["text"] = text
            m["time"] = time.strftime("%Y-%m-%d %H:%M:%S")
            save_memory(context.user_id, mem)
            return {"success": True, "item": m}
    return JSONResponse({"success": False, "error": "bulunamadi"}, status_code=404)


@app.delete("/api/memory/all")
async def api_memory_clear(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Tum hafiza girdilerini siler."""
    mem = load_memory(context.user_id) or {"short": [], "fiverr_tasks": [], "pending_approvals": []}
    mem["short"] = []
    save_memory(context.user_id, mem)
    return {"success": True, "cleared": True}


@app.delete("/api/memory/{item_id}")
async def api_memory_delete(item_id: str, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Tek bir hatirlatmayı siler ("unut")."""
    mem = load_memory(context.user_id) or {"short": [], "fiverr_tasks": [], "pending_approvals": []}
    items = list(mem.get("short") or [])
    kept = [m for m in items if str(m.get("id")) != item_id]
    if len(kept) == len(items):
        return JSONResponse({"success": False, "error": "bulunamadi"}, status_code=404)
    mem["short"] = kept
    save_memory(context.user_id, mem)
    return {"success": True}


# ─── PROJELER (TASARIM.MD #6 / kullanici aşama 4): liste, secim, silme
# Proje = {id, name, cwd}; secilen projenin cwd'i oturum calisma dizini olur,
# bu sayi run_agent o klasordaki CLAUDE.md + .ales/memory'i okur.
@app.get("/api/projects")
async def api_projects_get(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Kayitli proje listesi ve etkin proje (oturum config'inden)."""
    projects = get_projects(context.user_id)
    active = None
    try:
        cfg = get_session_data(context.session_id) or {}
        active = (cfg.get("config") or {}).get("active_project")
    except Exception:
        pass
    return {"success": True, "projects": projects, "active": active}


@app.post("/api/projects")
async def api_projects_add(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Yeni proje ekler."""
    data = await request.json()
    name = (data.get("name") or "").strip()
    cwd = (data.get("cwd") or "").strip()
    if not name:
        return JSONResponse({"success": False, "error": "proje adi gerekli"}, status_code=400)
    projects = list(get_projects(context.user_id))
    project = {"id": str(int(time.time() * 1000)), "name": name, "cwd": cwd,
               "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}
    projects.append(project)
    save_projects(context.user_id, projects)
    return {"success": True, "project": project}


@app.post("/api/projects/active")
async def api_projects_set_active(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Etkin projeyi secer: oturumun calisma dizini o projenin cwd'i olur."""
    data = await request.json()
    pid = (data.get("project_id") or "").strip()
    projects = get_projects(context.user_id)
    project = next((p for p in projects if p.get("id") == pid), None)
    if not project:
        return JSONResponse({"success": False, "error": "proje bulunamadi"}, status_code=404)
    cfg = get_session_data(context.session_id) or {}
    c = dict(cfg.get("config") or {})
    c["active_project"] = pid
    update_session_data(context.session_id, {"config": c})
    set_user_cwd(context.session_id, project.get("cwd") or "")
    return {"success": True, "active": pid, "cwd": project.get("cwd") or ""}


@app.delete("/api/projects/{project_id}")
async def api_projects_delete(project_id: str, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Projeyi listeden kaldirir."""
    projects = list(get_projects(context.user_id))
    kept = [p for p in projects if p.get("id") != project_id]
    if len(kept) == len(projects):
        return JSONResponse({"success": False, "error": "bulunamadi"}, status_code=404)
    save_projects(context.user_id, kept)
    return {"success": True}


# ─── YAPILACAKLAR LISTESI (TASARIM.MD #6 / kullanici aşama 4): oturum bazli
# todo_write aracinin ayni verisini okur; UI ve agent payisir listesi.
@app.get("/api/todos")
async def api_todos_get(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Oturumun yapilacaklar listesi."""
    return {"success": True, "todos": get_user_todos(context.session_id) or []}


@app.post("/api/todos")
async def api_todos_set(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Yapilacaklar listesini kaydeder (tam liste degisim)."""
    data = await request.json()
    todos = data.get("todos")
    if not isinstance(todos, list):
        return JSONResponse({"success": False, "error": "todos listesi gerekli"}, status_code=400)
    ok = set_user_todos(context.session_id, todos)
    return {"success": bool(ok)}


# ─── ZAMANLAMA (SCHEDULES) / BILDIRIMLER (NOTIFICATIONS)
# Basit loop calisma saati kutusunda bekleyen gorevler; her due olan zamanlama
# bir bildirimi notlari dosyasina ekler ve (aktif oturum varsa) websocket'e yollar.
@app.get("/api/schedules")
async def api_schedules_get(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Kayitli zamanlanmis gorev listesi."""
    return {"success": True, "schedules": load_schedules(context.user_id) or []}


@app.post("/api/schedules")
async def api_schedules_add(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Zamanli gorev ekler: HH:MM gunluk calisma saati + mesaj."""
    data = await request.json()
    time_str = (data.get("time") or "").strip()
    message = (data.get("message") or "").strip()
    if not time_str or not message:
        return JSONResponse({"success": False, "error": "time ve message gerekli"}, status_code=400)
    try:
        hours, minutes = time_str.split(":")
        if not (0 <= int(hours) <= 23 and 0 <= int(minutes) <= 59):
            raise ValueError
    except (ValueError, AttributeError):
        return JSONResponse({"success": False, "error": "gecersiz zaman (HH:MM)"}, status_code=400)
    schedules = list(load_schedules(context.user_id) or [])
    item = {
        "id": str(int(time.time() * 1000)),
        "time": f"{int(hours):02d}:{int(minutes):02d}",
        "message": message,
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    schedules.append(item)
    save_schedules(context.user_id, schedules)
    return {"success": True, "schedule": item}


@app.delete("/api/schedules/{schedule_id}")
async def api_schedules_delete(schedule_id: str, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Zamanli gorevi listeden kaldirir."""
    schedules = list(load_schedules(context.user_id) or [])
    kept = [s for s in schedules if s.get("id") != schedule_id]
    if len(kept) == len(schedules):
        return JSONResponse({"success": False, "error": "bulunamadi"}, status_code=404)
    save_schedules(context.user_id, kept)
    return {"success": True}


@app.get("/api/notifications")
async def api_notifications_get(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Oturumun bildirim listesi (eskiden yeniye)."""
    return {"success": True, "notifications": (load_notifications(context.user_id) or [])[::-1]}


@app.delete("/api/notifications/{notification_id}")
async def api_notifications_delete(notification_id: str, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Bildirim siler."""
    notes = list(load_notifications(context.user_id) or [])
    kept = [n for n in notes if n.get("id") != notification_id]
    if len(kept) == len(notes):
        return JSONResponse({"success": False, "error": "bulunamadi"}, status_code=404)
    save_notifications(context.user_id, kept)
    return {"success": True}


@app.post("/api/upload-image")
async def api_upload_image(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Kullanici gorselini kaydeder ve sohbete eklemek icin URL dondurur."""
    try:
        form = await request.form()
    except Exception:
        return JSONResponse({"success": False, "error": "form verisi gerekli"}, status_code=400)
    file = form.get("image")
    if file is None:
        return JSONResponse({"success": False, "error": "image alani gerekli"}, status_code=400)
    content_type = (file.content_type or "").lower()
    allowed = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}
    if content_type not in allowed:
        return JSONResponse({"success": False, "error": "sadece jpg/png/webp/gif"}, status_code=400)
    data = await file.read()
    if len(data) > 2 * 1024 * 1024:
        return JSONResponse({"success": False, "error": "maksimum 2 MB"}, status_code=400)
    name = f"{int(time.time() * 1000)}-{os.urandom(4).hex()}{allowed[content_type]}"
    path = _UPLOAD_DIR / name
    path.write_bytes(data)
    return {"success": True, "url": f"/uploads/{name}", "size": len(data)}


# Zaman dongusu: her 30 saniyede bir HH:MM uyusturan zamanlamalari check eder,
# due olanlara bildirim ekler. Baslik aralikli calisir; websocket`te
# Zamanlayici dongusu tum kullanicilarin due zamanlamalarini tarar ve
# bildirimleri ilgili kullaniciya (user_id) yazar; aktive oturuma bagli degil.
async def _schedule_loop():
    while True:
        try:
            now = time.strftime("%H:%M")
            # Tum kullanicilarin zamanlamalari; bildirimler kendi user_id'sine yazilir.
            for item in db.get_all_schedules():
                if item.get("time") == now:
                    user_id = item.get("user_id")
                    if not user_id:
                        continue
                    notes = load_notifications(user_id)
                    already = any(
                        n.get("schedule_id") == item.get("id")
                        for n in notes
                    )
                    if not already:
                        append_notification(user_id, "Hatırlatma", item.get("message"),
                                            schedule_id=item.get("id"))
        except Exception as e:
            print(f"[SCHEDULE LOOP] hata: {e}")
        await asyncio.sleep(30)


# ─── COST TRACKING ENDPOINTS ───────────────────────────────────────
@app.get("/cost")
async def get_cost(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Get cost summary for current session."""
    summary = get_session_cost(context.session_id)
    if not summary:
        return {"session_id": context.session_id, "total_cost_usd": 0.0, "total_tokens": 0}
    return summary.to_dict()


@app.get("/cost/all")
async def get_all_cost(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Get cost summary for all sessions (admin)."""
    return get_all_sessions_cost()


# ─── SESSION PERSISTENCE ENDPOINTS ─────────────────────────────────
@app.post("/session/save")
async def save_session_endpoint(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Save current session to disk."""
    ok = save_session(context.session_id)
    return {"ok": ok, "session_id": context.session_id}


@app.post("/session/restore")
async def restore_session_endpoint(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Restore session from disk."""
    data = await request.json()
    session_id = data.get("session_id", context.session_id)
    if session_id != context.session_id:
        return {"ok": False, "error": "Oturumu sadece kendiniz geri yükleyebilirsiniz.", "session_id": context.session_id}
    ok = restore_session(session_id)
    return {"ok": ok, "session_id": session_id}


@app.get("/session/list")
async def list_sessions_endpoint(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """List persisted sessions for current user."""
    sessions = list_persisted_sessions(context.user_id)
    return {"sessions": sessions}


# ─── ACCESS CODE PROFILE AUTH (SQLite) ───────────────────────────
# No more writing keys to os.environ or global config!
# Keys are stored encrypted in SQLite and decrypted per-session only.

# ─── AUTH ENDPOINTS ──────────────────────────────────────────────
# --- CLOUD MODE GATE ---
def _cloud_code_allowed(access_code: str) -> bool:
    if os.getenv("ALES_CLOUD_MODE", "").strip().lower() not in ("1", "true", "yes"):
        return True
    master = os.getenv("ALES_ACCESS_KEY") or ""
    if len(master) < 12:
        return False
    return hmac.compare_digest(access_code.encode("utf-8"), master.encode("utf-8"))


@app.get("/healthz")
async def healthz():
    return {"ok": True}


@app.get("/api/features")
async def api_features():
    """ALES'i diğer AI sohbet uygulamalarından ayiran benzersiz ozellikler."""
    return {
        "success": True,
        "features": [
            {
                "id": "access_code_auth",
                "title": "Erişim Kodu Kimlik Doğrulama",
                "desc": "Kullanıcı adı/şifre yok — sadece bir erişim kodu ile giriş. Şifre sıfırlama yok, tek kod her şeye yetiyor.",
                "icon": "key",
            },
            {
                "id": "multi_provider",
                "title": "Çoklu AI Sağlayıcı",
                "desc": "Groq, Gemini ve NVIDIA'dan aynı anda model seçebilirsin. Her sohbette farklı sağlayıcı kullanabilirsin.",
                "icon": "settings",
            },
            {
                "id": "local_memory",
                "title": "Yerel Hafıza",
                "desc": "Sohbetlerin tarayıcıda saklanır, sunucuya gitmez. 'Bunu unutma' ile kalıcı notlar ekleyebilirsin.",
                "icon": "list",
            },
            {
                "id": "projects",
                "title": "Proje Bazlı Sohbet",
                "desc": "Her sohbet için farklı proje ve çalışma dizini seçebilirsin. Projeye özel CLASS dosyası ve hafıza.",
                "icon": "file",
            },
            {
                "id": "todos_schedules",
                "title": "Görev ve Zamanlama",
                "desc": "Yapılacaklar listesi ve günlük zamanlanmış hatırlatıcılar. ALES sana hatırlatır.",
                "icon": "check",
            },
            {
                "id": "image_chat",
                "title": "Görüşlü Sohbet",
                "desc": "Görsel ekleyip hakkında sohbet edebilirsin. 2 MB'ye kadar resim desteklenir.",
                "icon": "file",
            },
            {
                "id": "voice_input",
                "title": "Konuşarak Yazma",
                "desc": "Tarayıcı üzerinden sesli giriş yapabilirsin (webkitSpeechRecognition destekleyen tarayıcılar).",
                "icon": "mic",
            },
            {
                "id": "connection_test",
                "title": "Bağlantı Testi",
                "desc": "Tüm AI sağlayıcılarının bağlantısını tek seferde test edebilir ve sonuçları görebilirsin.",
                "icon": "star",
            },
        ],
    }


@app.post("/api/auth/login")
async def auth_login(request: Request):
    """Authenticate with access code, create session, return JWT."""
    data = await request.json()
    access_code = (data.get("access_code") or "").strip()
    if not access_code:
        return JSONResponse(
            {"success": False, "error": "Access code required"},
            status_code=400,
        )

    if not _cloud_code_allowed(access_code):
        return JSONResponse({"success": False, "error": "Invalid access code"}, status_code=401)

    # Verify access code and load profile (include encrypted keys for session)
    profile = profile_manager.load_profile(access_code, include_encrypted=True)
    if not profile.get("ok"):
        return JSONResponse(
            {"success": False, "error": "Invalid access code"},
            status_code=401,
        )

    # Create session with encrypted keys
    user_id = f"user_{profile['id']}"
    session_id = create_session(
        user_id=user_id,
        access_code_hash=profile["access_code_hash"],
        profile_name=profile["name"],
        encrypted_keys=profile.get("encrypted_keys", {}),
        cwd=get_cwd(),
    )
    # Persist immediately so the login survives a restart/redeploy.
    try:
        save_session(session_id)
    except Exception:
        pass

    # Create JWT token
    token = create_access_token(user_id, session_id)

    return {
        "success": True,
        "token": token,
        "session_id": session_id,
        "user_id": user_id,
        "profile_name": profile["name"],
        "message": "Login successful",
    }


@app.post("/api/auth/register")
async def auth_register(request: Request):
    """Register a new profile with access code and API keys."""
    data = await request.json()
    access_code = (data.get("access_code") or "").strip()
    name = (data.get("name") or "").strip()
    keys = data.get("keys", {})

    if not access_code:
        return JSONResponse(
            {"success": False, "error": "Access code required"},
            status_code=400,
        )

    if len(access_code) < 6:
        return JSONResponse(
            {"success": False, "error": "Access code must be at least 6 characters"},
            status_code=400,
        )

    if not _cloud_code_allowed(access_code):
        return JSONResponse({"success": False, "error": "Registration is closed on this server"}, status_code=403)

    # Save profile (encrypts keys, hashes access code)
    result = profile_manager.save_profile(access_code, name, keys)
    if not result.get("ok"):
        return JSONResponse(
            {"success": False, "error": result.get("error", "Failed to create profile")},
            status_code=400,
        )

    # Auto-login after registration (include encrypted keys for session)
    profile = profile_manager.load_profile(access_code, include_encrypted=True)
    user_id = f"user_{profile['id']}"
    session_id = create_session(
        user_id=user_id,
        access_code_hash=profile["access_code_hash"],
        profile_name=profile["name"],
        encrypted_keys=profile.get("encrypted_keys", {}),
        cwd=get_cwd(),
    )
    # Persist immediately so the login survives a restart/redeploy.
    try:
        save_session(session_id)
    except Exception:
        pass
    token = create_access_token(user_id, session_id)

    return {
        "success": True,
        "token": token,
        "session_id": session_id,
        "user_id": user_id,
        "profile_name": profile["name"],
        "message": "Profile created and logged in",
    }


@app.post("/api/auth/logout")
async def auth_logout(session_id: Annotated[str, Depends(get_current_session)]):
    """Logout and invalidate session."""
    delete_session(session_id)
    return {"success": True, "message": "Logged out"}


@app.get("/api/auth/me")
async def auth_me(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Get current user info."""
    return {
        "success": True,
        "user_id": context.user_id,
        "session_id": context.session_id,
        "profile_name": context.profile_name,
        "cwd": context.cwd,
    }


# ─── MODEL DISCOVERY ENDPOINTS ──────────────────────────────────────
@app.get("/api/models")
async def api_models(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """List all discovered models per provider (for UI settings display)."""
    discovery = get_model_discovery()
    models = discovery.get_all_models()
    return {
        "success": True,
        "models": [
            {
                "name": m.name,
                "provider": m.provider.value,
                "context_window": m.context_window,
                "is_free": m.is_free,
                "supports_chat": m.supports_chat,
                "supports_tools": m.supports_tools,
                "is_working": m.is_working,
                "source": m.source,
            }
            for m in models if m.is_working
        ],
    }


@app.get("/api/models/current")
async def api_models_current(
    context: Annotated[UserContext, Depends(get_current_user_context)],
):
    """Return the model currently in use per provider."""
    discovery = get_model_discovery()
    current = {}
    for provider in discovery.registry.list_providers():
        name = discovery.get_current_model(provider)
        current[provider.value] = name or ""
    return {"success": True, "current": current}


@app.post("/api/models/refresh")
async def api_models_refresh(
    context: Annotated[UserContext, Depends(get_current_user_context)],
):
    """Trigger an immediate /models refresh from all providers."""
    discovery = get_model_discovery()
    await discovery.refresh_all()
    return {"success": True, "message": "Model listesi yenilendi."}


@app.post("/api/models/test-connection")
async def api_models_test_connection(
    context: Annotated[UserContext, Depends(get_current_user_context)],
):
    """Test every configured provider with a tiny request (30s each).

    Returns provider, model, OK or HTTP status + error. API keys are never
    included in the response.
    """
    keys = get_effective_keys(context.session_id)
    results = await test_all_connections(keys)
    return {"success": True, "results": results}


@app.post("/api/models/select")
async def api_models_select(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Kullanici secilen saglayici+modeli oturum bazli kalici hale getirir.
    Sohbet bu modeli direkt kullanir (otomatik zincir degil)."""
    data = await request.json()
    provider = (data.get("provider") or "").strip()
    model = (data.get("model") or "").strip()
    _sdata = get_session_data(context.session_id) or {}
    cfg = dict(_sdata.get("config") or {})
    if provider and model:
        cfg["selected_model"] = {"provider": provider, "model": model}
    else:
        # Reset: clear selected_model so automatic chain is used again
        cfg["selected_model"] = None
    update_session_data(context.session_id, {"config": cfg})
    save_session(context.session_id)
    return {"success": True, "selected_model": cfg["selected_model"]}


# ─── PROFILE ENDPOINTS (Protected) ───────────────────────────────
@app.post("/api/profile/save")
async def api_profile_save(request: Request):
    """Save/update profile keys. Access code in body IS the authenticator."""
    data = await request.json()
    access_code = (data.get("access_code") or "").strip()
    name = (data.get("name") or "").strip()
    keys = data.get("keys", {})

    if not access_code:
        return JSONResponse(
            {"success": False, "error": "Access code required"},
            status_code=400,
        )

    if not _cloud_code_allowed(access_code):
        return JSONResponse({"success": False, "error": "Registration is closed on this server"}, status_code=403)

    # Update profile in database
    result = profile_manager.save_profile(
        access_code=access_code,
        name=name,
        keys=keys,
    )

    if not result.get("ok"):
        return JSONResponse(
            {"success": False, "error": result.get("error", "Failed to save profile")},
            status_code=400,
        )

    return result


@app.post("/api/profile/load")
async def api_profile_load(request: Request):
    """Load a profile by access code. No session required (used for login)."""
    data = await request.json()
    access_code = (data.get("access_code") or "").strip()

    if not access_code:
        return JSONResponse(
            {"success": False, "error": "Access code required"},
            status_code=400,
        )

    if not _cloud_code_allowed(access_code):
        return JSONResponse({"success": False, "error": "Invalid access code"}, status_code=401)

    profile = profile_manager.load_profile(access_code, include_encrypted=True)
    if not profile.get("ok"):
        return JSONResponse(
            {"success": False, "error": "Invalid access code"},
            status_code=401,
        )

    return {
        "success": True,
        "ok": True,
        "id": profile["id"],
        "name": profile["name"],
        "access_code": profile["access_code"],
        "encrypted_keys": profile.get("encrypted_keys", {}),
    }


@app.get("/api/profile/me")
async def api_profile_me(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """Get current user's profile (decrypted keys for UI)."""
    # Return decrypted keys for UI display (masked)
    keys = context.get_decrypted_keys()
    masked_keys = {}
    for k, v in keys.items():
        if v:
            masked_keys[k] = v[:8] + "..." if len(v) > 8 else "***"
        else:
            masked_keys[k] = ""

    return {
        "success": True,
        "profile_name": context.profile_name,
        "keys": masked_keys,
    }


@app.get("/api/profiles")
def api_profiles_list(context: Annotated[UserContext, Depends(get_current_user_context)]):
    """List profiles (admin only in future)."""
    return {"ok": True, "profiles": profile_manager.list_profiles()}


@app.post("/api/profile/delete")
async def api_profile_delete(request: Request):
    """Delete a profile by access code (account management)."""
    data = await request.json()
    access_code = (data.get("access_code") or "").strip()
    if not access_code:
        return JSONResponse(
            {"success": False, "error": "Access code required"},
            status_code=400,
        )
    if not _cloud_code_allowed(access_code):
        return JSONResponse({"success": False, "error": "Invalid access code"}, status_code=401)

    ok = profile_manager.delete_profile(access_code)
    return {"success": bool(ok), "message": "Profil silindi." if ok else "Profil bulunamadı."}


@app.post("/speak")
async def speak(request: Request, context: Annotated[UserContext, Depends(get_current_user_context)]):
    data = await request.json()
    text = data.get("text", "")
    voice = data.get("voice", "nova")
    if not text:
        return {"ok": False, "error": "No text"}
    try:
        keys = context.get_decrypted_keys()
        loop = asyncio.get_running_loop()
        # voice.synthesize is senkron: event loop'u kilitlememek için executor'da çalıştır.
        audio_bytes = await loop.run_in_executor(
            None,
            voice.synthesize,
            text,
            keys.get("elevenlabs_key", ""),
            "",  # elevenlabs_voice
            voice,  # edge_voice
            keys.get("openai_key", ""),
            voice,  # openai_voice
        )
        if not audio_bytes:
            return {"ok": False, "error": "Ses üretilemedi"}
        import base64

        return {
            "ok": True,
            "audio": base64.b64encode(audio_bytes).decode("ascii"),
            "format": "mp3",
        }
    except Exception as e:
        logger.error("/speak error", exc_info=e)
        return {"ok": False, "error": str(e)}


# ─── STATIC FRONTEND (Cloud / Web UI) ───────────────────────────
_DIST_CANDIDATES = [
    Path(__file__).resolve().parent.parent / "dist",
    Path("/app/dist"),
    Path("dist"),
]
_DIST_DIR = next((d for d in _DIST_CANDIDATES if d.exists() and (d / "index.html").exists()), None)

if _DIST_DIR is not None:
    _assets_dir = _DIST_DIR / "assets"
    if _assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(_assets_dir)), name="assets")

@app.get("/")
async def serve_spa_root():
    return FileResponse(str(_DIST_DIR / "index.html"))


# Kullanici gorsel yuklemeleri (asama 6): /uploads/<dosya> olarak sunulur.
_UPLOAD_DIR = APPDATA / "uploads"
_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=str(_UPLOAD_DIR)), name="uploads")


# ─── STARTUP ─────────────────────────────────────────────────────
@app.on_event("startup")
async def _ales_startup():
    """Start model discovery and schedule loop on app startup."""
    # Ensure database tables exist (Postgres when DATABASE_URL set, else SQLite).
    db.init_db()

    global _schedule_task
    if _schedule_task is None or _schedule_task.done():
        _schedule_task = asyncio.create_task(_schedule_loop())

    # Restore persisted sessions so accounts and data survive restarts.
    restored = 0
    for info in list_persisted_sessions():
        if restore_session(info["session_id"]):
            restored += 1
    if restored:
        print(f"[SESSIONS] restored {restored} persisted session(s)")

    global _discovery
    if _discovery is None:
        _discovery = get_model_discovery()
    try:
        await _discovery.start()
        print(f"[MODEL DISCOVERY] started (refresh every {_discovery._refresh_interval / 3600:.0f}h)")
    except Exception as e:
        # Never let model discovery prevent the backend from starting.
        # Chat will still work via per-connection provider selection.
        print(f"[MODEL DISCOVERY] startup skipped (non-fatal): {e}")


@app.on_event("shutdown")
async def _ales_shutdown():
    """Stop model discovery on app shutdown."""
    global _discovery
    if _discovery is not None:
        await _discovery.stop()


if __name__ == "__main__":
    import uvicorn

    _port_str = os.environ.get("PORT")
    _port = int(_port_str) if _port_str is not None else 8000
    print("[ALES] 1:1 Claude Code Engine v7.0")
    print(f"[ALES] Tools: {len(TOOLS)} (bash, read_file, write_file, edit_file, grep_search, glob_search, task, todo_write)")
    print(f"[ALES] CWD: {get_cwd()}")
    print(f"[ALES] Starting on http://0.0.0.0:{_port}")
    uvicorn.run(app, host="0.0.0.0", port=_port, log_level="warning")
