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
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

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
        fh = open(p, "w" if big else "a", encoding="utf-8", errors="replace", buffering=1)
        ALES_LOG_PATH = p
    except Exception:
        try:
            fh = open(os.devnull, "w")
        except Exception:
            return
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh
    print(f"\n{'='*60}\n[ALES] PID {os.getpid()} · {time.strftime('%Y-%m-%d %H:%M:%S')}\n{'='*60}")


_boot_streams()

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request, Depends, Header
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config_manager import BASE_SYSTEM, load_config, save_config, get_key
import profile_manager
from tool_router import TOOLS, execute_tool, get_cwd, get_todos
import voice

# Security imports
from security.auth import (
    create_session,
    get_session,
    get_user_context,
    create_access_token,
    delete_session,
    cleanup_expired_sessions,
    set_user_cwd,
    get_user_cwd,
    set_user_todos,
    get_user_todos,
    add_conversation_message,
    get_conversation_history,
    get_effective_keys,
    update_session_data,
)
from security.middleware import (
    AuthMiddleware,
    RateLimitMiddleware,
    SecurityHeadersMiddleware,
    RequestValidationMiddleware,
    get_current_session,
    get_current_user_context,
    authenticate_websocket,
)

# ─── APP ───────────────────────────────────────────────────────────
app = FastAPI(title="ALES", version="7.0")

# Security middleware (order matters: outermost first)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestValidationMiddleware)
app.add_middleware(RateLimitMiddleware)
app.add_middleware(AuthMiddleware)

# CORS - restrict in production
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

MAX_AGENT_TURNS = 15
EXECUTOR = ThreadPoolExecutor(max_workers=4)

# ─── PROJECT MEMORY (ALES.md) ──────────────────────────────────────
def load_ales_md(cwd: str = None) -> str:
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
            except Exception:
                pass
    return ""


# ─── PERMISSION SYSTEM (Deny-First) ───────────────────────────────
_PERMISSIONS_FILE = Path(__file__).parent / "permissions.json"
_permissions_cache = None


def _load_permissions() -> dict:
    global _permissions_cache
    if _permissions_cache is not None:
        return _permissions_cache
    try:
        _permissions_cache = json.loads(_PERMISSIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        _permissions_cache = {"destructive_patterns": [], "always_allow": []}
    return _permissions_cache


def is_destructive(command: str) -> bool:
    perms = _load_permissions()
    cmd_lower = command.lower().strip()
    for safe in perms.get("always_allow", []):
        if cmd_lower.startswith(safe.lower()):
            return False
    for pattern in perms.get("destructive_patterns", []):
        if pattern.lower() in cmd_lower:
            return True
    return False


_permission_requests: dict = {}
_permission_results: dict = {}


# ─── AUTO-COMPACT ──────────────────────────────────────────────────
def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 3)


def should_compact(messages: list, max_context: int = 8192) -> bool:
    total = sum(estimate_tokens(json.dumps(m)) for m in messages)
    return total > int(max_context * 0.70)


async def auto_compact(messages: list, client_info: tuple) -> list:
    provider, client, model = client_info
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
        resp = client.chat.completions.create(model=model, messages=summary_prompt, max_tokens=1024)
        summary = resp.choices[0].message.content
    except Exception:
        summary = None
    result = []
    if system_msg:
        result.append(system_msg)
    if summary:
        result.append({"role": "assistant", "content": f"[AUTO-COMPACT SUMMARY]\n{summary}"})
    result.extend(conversation[-4:])
    return result


# ─── LLM CLIENT CHAIN ──────────────────────────────────────────────
def get_clients(session_id: str = None) -> list:
    """Return ordered list of (provider, client, model) tuples for fallback.

    If session_id provided, use session-specific keys.
    Otherwise fall back to global config (for backward compatibility).
    """
    from openai import OpenAI

    # Get effective keys (session + config override)
    if session_id:
        keys = get_effective_keys(session_id)
    else:
        # Fallback to global config
        cfg = load_config()
        keys = {k: v for k, v in cfg.items() if k.endswith("_key")}

    clients = []
    if k := keys.get("groq_key"):
        groq_client = OpenAI(api_key=k, base_url="https://api.groq.com/openai/v1")
        clients.append(("groq", groq_client, "moonshotai/kimi-k2-instruct"))
        clients.append(("groq", groq_client, "openai/gpt-oss-120b"))
    if k := keys.get("gemini_key"):
        clients.append((
            "gemini",
            OpenAI(api_key=k, base_url="https://generativelanguage.googleapis.com/v1beta/openai/"),
            "gemini-2.0-flash",
        ))
    if k := keys.get("openrouter_key"):
        clients.append((
            "openrouter",
            OpenAI(api_key=k, base_url="https://openrouter.ai/api/v1"),
            "qwen/qwen3-72b",
        ))
    if k := keys.get("nvidia_key"):
        clients.append((
            "nvidia",
            OpenAI(api_key=k, base_url="https://integrate.api.nvidia.com/v1"),
            "nvidia/llama-3.1-nemotron-70b-instruct",
        ))
    if k := keys.get("cerebras_key"):
        clients.append((
            "cerebras",
            OpenAI(api_key=k, base_url="https://api.cerebras.ai/v1"),
            "llama3.1-8b",
        ))
    if k := keys.get("sambanova_key"):
        clients.append((
            "sambanova",
            OpenAI(api_key=k, base_url="https://api.sambanova.ai/v1"),
            "Meta-Llama-3.1-70B-Instruct",
        ))
    if k := keys.get("openai_key"):
        clients.append((
            "openai",
            OpenAI(api_key=k),
            "gpt-4o-mini",
        ))
    return clients


def get_client(session_id: str = None):
    clients = get_clients(session_id)
    if clients:
        return clients[0][0], clients[0][1]
    return None, None


# ─── THOUGHT PARSER ────────────────────────────────────────────────
_THOUGHT_RE = re.compile(r"<thought>(.*?)</thought>", re.DOTALL | re.IGNORECASE)


def _extract_thoughts(text: str) -> tuple:
    if not text:
        return [], ""
    thoughts = [t.strip() for t in _THOUGHT_RE.findall(text) if t.strip()]
    cleaned = _THOUGHT_RE.sub("", text).strip()
    return thoughts, cleaned


# ─── THE REACT LOOP (STRICT CLAUDE CODE ENGINE) ────────────────────
async def run_agent(user_message: str, ws: WebSocket = None, conversation_history: list = None, session_id: str = None):
    """
    Strict 15-iteration ReAct loop.

    Flow each turn:
      1. LLM receives messages + 8-tool schemas
      2. If <thought> tags present → stream to UI as 🧠
      3. If tool_calls present → execute tool → append Observation → loop
      4. If no tool_calls → final answer, return
      5. On bash failure (stderr / exit!=0) → feed error back, LLM self-corrects
      6. On LLM error → try next provider in fallback chain

    Session isolation: Each session has its own cwd, todos, conversation history, and API keys.
    """
    clients = get_clients(session_id)
    if not clients:
        yield {"type": "error", "content": "❌ API anahtarı yapılandırılmamış. Ayarlar'dan bir API anahtarı girin."}
        return

    client_idx = 0
    provider, client, default_model = clients[client_idx]
    cfg = load_config()
    model = cfg.get("model") or default_model

    # Get session-specific context
    cwd = get_user_cwd(session_id) if session_id else get_cwd()
    if not cwd:
        cwd = get_cwd()

    system_prompt = (
        BASE_SYSTEM
        + load_ales_md(cwd)
        + f"\n\nCurrent working directory: {cwd}"
        + f"\nDate/time: {time.strftime('%Y-%m-%d %H:%M:%S')}"
    )

    if conversation_history is None:
        conversation_history = []

    messages = [{"role": "system", "content": system_prompt}]
    messages.extend(conversation_history)
    messages.append({"role": "user", "content": user_message})

    # Auto-compact check
    if should_compact(messages):
        yield {"type": "status", "content": "🗜️ Bağlam çok büyük, otomatik sıkıştırma yapılıyor..."}
        messages = await auto_compact(messages, (provider, client, model))
        yield {"type": "status", "content": "✅ Auto-compact tamamlandı."}

    turn = 0
    used_tools = False

    while turn < MAX_AGENT_TURNS:
        turn += 1
        yield {"type": "thinking", "content": f"Turn {turn}/{MAX_AGENT_TURNS} · {provider}:{model}"}

        try:
            response = client.chat.completions.create(
                model=model,
                messages=messages,
                tools=TOOLS,
                tool_choice="auto",
                max_tokens=4096,
                temperature=0.1,
            )
            msg = response.choices[0].message

            # Stream <thought> tags
            thoughts, clean_text = _extract_thoughts(msg.content or "")
            for th in thoughts:
                yield {"type": "thought", "content": th}

            # No tool calls → final answer
            if not msg.tool_calls:
                if used_tools:
                    yield {"type": "status", "content": "✅ Görev tamamlandı."}
                yield {"type": "response", "content": clean_text or "(Tamamlandı)"}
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
                except Exception:
                    fn_args = {}

                # Add session_id to tool args for filesystem tools
                if session_id and fn_name in ("read_file", "write_file", "edit_file", "glob_search", "grep_search", "bash", "run_bash"):
                    fn_args["session_id"] = session_id

                # ── PERMISSION GATE (bash only, deny-first) ──────────
                if fn_name in ("bash", "run_bash") and is_destructive(fn_args.get("command", "")):
                    cmd = fn_args.get("command", "")
                    yield {"type": "permission_request", "command": cmd, "tool_call_id": tool_call.id}
                    req_id = tool_call.id
                    _permission_requests[req_id] = asyncio.Event()
                    _permission_results[req_id] = None
                    try:
                        await asyncio.wait_for(_permission_requests[req_id].wait(), timeout=120)
                    except asyncio.TimeoutError:
                        _permission_results[req_id] = False
                    allowed = _permission_results.pop(req_id, False)
                    _permission_requests.pop(req_id, None)

                    if not allowed:
                        observation = "Observation: Kullanıcı bu komutu reddetti. Farklı bir yaklaşım dene."
                        yield {"type": "tool_denied", "tool": fn_name, "command": cmd}
                    else:
                        yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                        raw_out = await asyncio.get_event_loop().run_in_executor(
                            EXECUTOR, execute_tool, fn_name, fn_args
                        )
                        observation = f"Observation:\n{raw_out}"
                        yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:3000]}

                # ── TODO_WRITE: also broadcast todos to UI ────────────
                elif fn_name == "todo_write":
                    yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                    raw_out = await asyncio.get_event_loop().run_in_executor(
                        EXECUTOR, execute_tool, fn_name, fn_args
                    )
                    observation = f"Observation:\n{raw_out}"
                    yield {"type": "tool_result", "tool": fn_name, "result": raw_out}
                    # Broadcast updated todos to frontend
                    if session_id:
                        yield {"type": "todos", "items": get_user_todos(session_id)}
                    else:
                        yield {"type": "todos", "items": get_todos()}

                # ── ALL OTHER TOOLS ───────────────────────────────────
                else:
                    yield {"type": "tool_call", "tool": fn_name, "args": fn_args}
                    raw_out = await asyncio.get_event_loop().run_in_executor(
                        EXECUTOR, execute_tool, fn_name, fn_args
                    )
                    observation = f"Observation:\n{raw_out}"
                    yield {"type": "tool_result", "tool": fn_name, "result": raw_out[:3000]}

                # Append tool result as observation
                messages.append({
                    "role": "tool",
                    "tool_call_id": tool_call.id,
                    "content": observation[:5000],
                })

        except Exception as e:
            # Try next provider in fallback chain
            if client_idx + 1 < len(clients):
                prev_label = f"{provider}:{model}"
                client_idx += 1
                provider, client, default_model = clients[client_idx]
                model = cfg.get("model") or default_model
                yield {
                    "type": "status",
                    "content": f"⚠️ {prev_label} hata verdi ({str(e)[:80]}), {provider}:{model} deneniyor...",
                }
                turn -= 1
                continue
            yield {"type": "error", "content": f"LLM Hatası: {e}"}
            return

    yield {"type": "response", "content": "⚠️ Maksimum tur sayısına (15) ulaşıldı. Görev tamamlanmamış olabilir."}


# ─── WEBSOCKET ENDPOINT ──────────────────────────────────────────
_conversations: dict = {}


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

    conn_id = id(ws)
    _conversations[conn_id] = []

    # Load conversation history from session
    history = get_conversation_history(authenticated_session_id, limit=30)
    if history:
        _conversations[conn_id] = history

    # Get user context for this session
    context = get_user_context(authenticated_session_id)
    if context:
        set_user_cwd(authenticated_session_id, context.cwd or get_cwd())

    try:
        while True:
            data = await ws.receive_json()
            msg_type = data.get("type", "chat")

            if msg_type == "chat":
                user_msg = data.get("message", "")
                if not user_msg.strip():
                    continue

                # Add to conversation history
                _conversations[conn_id].append({"role": "user", "content": user_msg})
                add_conversation_message(authenticated_session_id, {"role": "user", "content": user_msg})

                async for event in run_agent(user_msg, ws, _conversations[conn_id], authenticated_session_id):
                    await ws.send_json(event)
                    if event["type"] == "response":
                        _conversations[conn_id].append({"role": "assistant", "content": event["content"]})
                        add_conversation_message(authenticated_session_id, {"role": "assistant", "content": event["content"]})
                        # Trim history
                        if len(_conversations[conn_id]) > 60:
                            _conversations[conn_id] = _conversations[conn_id][-40:]

            elif msg_type == "permission_response":
                req_id = data.get("tool_call_id")
                allowed = data.get("allowed", False)
                if req_id in _permission_requests:
                    _permission_results[req_id] = allowed
                    _permission_requests[req_id].set()

            elif msg_type == "clear":
                _conversations[conn_id] = []
                await ws.send_json({"type": "status", "content": "Konuşma temizlendi."})
                await ws.send_json({"type": "todos", "items": []})

    except WebSocketDisconnect:
        _conversations.pop(conn_id, None)
    except Exception as e:
        print(f"[WS ERROR] {e}")
        _conversations.pop(conn_id, None)


# ─── REST ENDPOINTS ──────────────────────────────────────────────
@app.get("/status")
async def status(context = Depends(get_current_user_context)):
    provider, client = get_client(context.session_id)
    return {
        "status": "running",
        "version": "7.0",
        "provider": provider,
        "has_key": client is not None,
        "cwd": context.cwd,
        "tools": len(TOOLS),
        "architecture": "Claude Code 1:1 (8 Primitives: bash, read_file, write_file, edit_file, grep_search, glob_search, task, todo_write)",
    }


@app.get("/config")
async def get_config(context = Depends(get_current_user_context)):
    cfg = load_config()
    # Mask keys in response
    masked = {}
    for k, v in cfg.items():
        if k.endswith("_key") and v:
            masked[k] = v[:8] + "..." if len(v) > 8 else "***"
        else:
            masked[k] = v
    return masked


@app.post("/config")
async def set_config(request: Request, context = Depends(get_current_user_context)):
    data = await request.json()
    # Store config in session instead of global file
    update_data = {"config": data}
    if "cwd" in data:
        update_data["cwd"] = data["cwd"]
    update_session_data(context.session_id, update_data)
    return {"ok": True}


# ─── ACCESS CODE PROFILE AUTH (SQLite) ───────────────────────────
# No more writing keys to os.environ or global config!
# Keys are stored encrypted in SQLite and decrypted per-session only.

# ─── AUTH ENDPOINTS ──────────────────────────────────────────────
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

    # Verify access code and load profile
    profile = profile_manager.load_profile(access_code)
    if not profile.get("ok"):
        return JSONResponse(
            {"success": False, "error": "Invalid access code"},
            status_code=401,
        )

    # Create session
    user_id = f"user_{profile['id']}"
    session_id = create_session(
        user_id=user_id,
        access_code_hash=profile["access_code_hash"],
        profile_name=profile["name"],
        encrypted_keys=profile.get("keys", {}),  # These are already decrypted by load_profile
        cwd=get_cwd(),
    )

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

    if len(access_code) < 8:
        return JSONResponse(
            {"success": False, "error": "Access code must be at least 8 characters"},
            status_code=400,
        )

    # Save profile (encrypts keys, hashes access code)
    result = profile_manager.save_profile(access_code, name, keys)
    if not result.get("ok"):
        return JSONResponse(
            {"success": False, "error": result.get("error", "Failed to create profile")},
            status_code=400,
        )

    # Auto-login after registration
    profile = profile_manager.load_profile(access_code)
    user_id = f"user_{profile['id']}"
    session_id = create_session(
        user_id=user_id,
        access_code_hash=profile["access_code_hash"],
        profile_name=profile["name"],
        encrypted_keys=profile.get("keys", {}),
        cwd=get_cwd(),
    )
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
async def auth_logout(session_id: str = Depends(get_current_session)):
    """Logout and invalidate session."""
    delete_session(session_id)
    return {"success": True, "message": "Logged out"}


@app.get("/api/auth/me")
async def auth_me(context = Depends(get_current_user_context)):
    """Get current user info."""
    return {
        "success": True,
        "user_id": context.user_id,
        "session_id": context.session_id,
        "profile_name": context.profile_name,
        "cwd": context.cwd,
    }


# ─── PROFILE ENDPOINTS (Protected) ───────────────────────────────
@app.post("/api/profile/save")
async def api_profile_save(request: Request, context = Depends(get_current_user_context)):
    """Save/update profile keys (requires authentication)."""
    data = await request.json()
    name = (data.get("name") or "").strip()
    keys = data.get("keys", {})

    # Update profile in database
    result = profile_manager.save_profile(
        access_code="",  # We use session's access_code_hash
        name=name,
        keys=keys,
    )

    if result.get("ok"):
        # Update session with new encrypted keys
        # Note: save_profile returns the plaintext access_code for the response
        # but we need to update session with encrypted keys
        # For now, reload profile to get encrypted keys
        # (In practice, we'd return encrypted keys from save_profile)
        pass

    return result


@app.get("/api/profile/me")
async def api_profile_me(context = Depends(get_current_user_context)):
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
def api_profiles_list(context = Depends(get_current_user_context)):
    """List profiles (admin only in future)."""
    return {"ok": True, "profiles": profile_manager.list_profiles()}


@app.post("/speak")
async def speak(request: Request, context = Depends(get_current_user_context)):
    data = await request.json()
    text = data.get("text", "")
    voice_id = data.get("voice", "nova")
    if not text:
        return {"ok": False, "error": "No text"}
    try:
        return await voice.synthesize(text, voice_id=voice_id)
    except Exception as e:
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


# ─── STARTUP ─────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn

    _port = int(os.environ.get("PORT", 8000))
    print("[ALES] 1:1 Claude Code Engine v7.0")
    print(f"[ALES] Tools: {len(TOOLS)} (bash, read_file, write_file, edit_file, grep_search, glob_search, task, todo_write)")
    print(f"[ALES] CWD: {get_cwd()}")
    print(f"[ALES] Starting on http://0.0.0.0:{_port}")
    uvicorn.run(app, host="0.0.0.0", port=_port, log_level="warning")
