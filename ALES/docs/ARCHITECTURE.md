# ALES Architecture Document (v7 Baseline)

## Overview
ALES is a FastAPI-based backend with a React frontend, packaged as an Electron app. It implements a coding agent harness inspired by Claude Code, with a strict ReAct loop using 8 primitive tools.

## System Components

### Backend (FastAPI)
**Entry point:** `ALES/backend/main.py`

#### Core Modules
| Module | Purpose |
|--------|---------|
| `main.py` | FastAPI app, WebSocket endpoint, ReAct loop (`run_agent`), REST endpoints |
| `tool_router.py` | 10 tool implementations + dispatcher (`execute_tool`) |
| `config_manager.py` | Config loading (AppData/config.json), .env loading, model registry, modes |
| `security/auth.py` | JWT auth, session management, key encryption, user isolation |
| `security/middleware.py` | Auth middleware, rate limiting, security headers, request validation |
| `security/crypto.py` | AES-256-GCM encryption for API keys |
| `security/passwords.py` | Argon2id password hashing for access codes |
| `session_store.py` | Session persistence to disk (JSON files) |
| `hooks.py` | Hook system for pre/post tool/turn execution |
| `cost_tracker.py` | Token/cost tracking per session |
| `profile_manager.py` | Profile CRUD (access codes, encrypted keys) |
| `voice.py` | TTS via edge-tts |
| `browser.py` | Playwright browser automation |
| `filesystem.py` | File read/write utilities |
| `model_router.py` | Multi-provider routing, fallbacks, timeouts |
| `parallel_tools.py` | Parallel tool execution |
| `mcp_support.py` | MCP (Model Context Protocol) support |

#### Routers
| Router | Purpose |
|--------|---------|
| `chat.py` | Chat-related endpoints |
| `profiles.py` | Profile management |
| `terminal.py` | Terminal/shell endpoints |
| `tools.py` | Tool execution endpoints |

#### Tools (10 Primitives in `tool_router.py`)
1. `bash` - Secure shell execution (shell=False, shlex.split)
2. `read_file` - Read file contents (workspace confined)
3. `write_file` - Create/overwrite file (workspace confined)
4. `edit_file` - Exact string replacement (workspace confined)
5. `grep_search` - Text search in files (workspace confined)
6. `glob_search` - File pattern matching (workspace confined)
7. `task` - Spawn isolated sub-agent
8. `todo_write` - Update session todo list
9. `git_*` - Git operations (status, diff, log, commit, push, branch)
10. `web_search` / `web_fetch` - Web search and fetch

### Frontend (React + Vite)
**Entry point:** `ALES/frontend/src/App.jsx`

#### Key Components
- `LoginScreen` - Access code authentication
- `PermissionModal` - Bash command approval dialog
- `SettingsModal` - API key management
- `TodoSidebar` - Live todo list from agent
- `ConsoleStepList` - Streaming thought/tool/observation log
- `App` - Main shell with sidebar, chat area, composer

#### WebSocket Protocol
```
Client -> Server: {type: "chat", message: "..."}
Server -> Client: {type: "thinking", content: "Turn 1/15 · groq:model"}
Server -> Client: {type: "thought", content: "..."}
Server -> Client: {type: "tool_call", tool: "bash", args: {...}}
Server -> Client: {type: "permission_request", command: "...", tool_call_id: "..."}
Client -> Server: {type: "permission_response", tool_call_id: "...", allowed: true}
Server -> Client: {type: "tool_result", tool: "bash", result: "..."}
Server -> Client: {type: "response", content: "Final answer"}
```

### Security Model
- **Authentication:** JWT tokens (HS256) with session IDs
- **Authorization:** Per-session API keys (encrypted in SQLite), workspace confinement
- **Permission System:** Deny-first for bash commands (prefix allowlist in `permissions.json`)
- **Rate Limiting:** 60 req/min, 1000 req/hour per client
- **CORS:** Currently `*` (needs restriction)
- **Path Confinement:** `_safe_path()` resolves and validates all file paths against workspace root

### Provider Chain (Free Models Only)
Ordered fallback chain in `get_clients()`:
1. Groq: `moonshotai/kimi-k2-instruct`, `openai/gpt-oss-120b`
2. Gemini: `gemini-2.0-flash`
3. OpenRouter: `qwen/qwen3-72b`
4. NVIDIA: `nvidia/llama-3.1-nemotron-70b-instruct`
4. Cerebras: `llama3.1-8b`
5. SambaNova: `Meta-Llama-3.1-70B-Instruct`
6. OpenAI: `gpt-4o-mini` (paid)

### ReAct Loop (`run_agent`)
- Max 15 turns
- Streaming responses with thought extraction (`<thought>` tags)
- Auto-compact at 70% context (8192 tokens default)
- Provider fallback on error
- Cost tracking per turn
- Hook integration (pre_turn, pre_tool, post_tool, post_turn)

### Session Management
- In-memory: `_active_sessions`, `_session_data` dicts
- Persisted: JSON files in `~/.ales/sessions/`
- Auto-save hook on tool calls (todo_write, bash, write_file, edit_file)
- Per-session: CWD, todos, conversation history, config, encrypted keys

### Known Issues (from audit)
1. **Auth gaps:** `/ws`, `/config`, `/api/profile*`, `/speak` need auth enforcement
2. **Permission bypass:** Prefix allowlist allows `ls; rm -rf ~`
3. **Approval deadlock:** WS loop reads permission_response after run_agent finishes
4. **Blocking calls:** Sync OpenAI client blocks event loop
5. **Global state:** Module-level globals for cwd, todos, conversations
6. **Duplicate messages:** User message added twice to history
7. **Orphan tool_calls:** Missing tool messages on exceptions
8. **Frontend:** Logout doesn't stop reconnect, no cancel button, unsafe HTML rendering
9. **Dead code:** Unmounted routers, unused imports, committed artifacts

## Data Flow

```
User Input (WebSocket)
    ↓
run_agent() - ReAct Loop
    ↓
LLM Client (streaming) → Tool Calls
    ↓
Permission Check (bash only)
    ↓
execute_tool() → Tool Router
    ↓
Tool Implementation (bash, read_file, etc.)
    ↓
Workspace Confinement (_safe_path)
    ↓
Observation → LLM (next turn)
    ↓
Final Response → WebSocket → Frontend
```

## Configuration Files
- `config.json` (AppData) - Models, timeouts, modes, API keys (legacy)
- `system_prompts.json` - System prompts
- `permissions.json` - Bash allowlist
- `memory.json` / `long_memory.json` - Agent memory
- `.env` - Environment variables (loaded but not required)
- SQLite (profiles.db) - Access codes, encrypted keys

## Testing Infrastructure (New)
- `tests/fake_llm.py` - Deterministic LLM for offline testing
- `tests/test_agent_loop.py` - Integration tests for agent loop
- `tests/conftest.py` - Pytest fixtures