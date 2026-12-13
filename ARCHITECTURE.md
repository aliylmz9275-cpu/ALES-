# ALES Architecture Documentation

## System Overview

ALES is an AI coding agent with a desktop Electron frontend and FastAPI backend, implementing a strict 1:1 Claude Code engine with 8 primitives.

```
┌─────────────────────────────────────────────────────────────────┐
│                        ALES Architecture                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  ┌──────────────┐     WebSocket      ┌──────────────────────┐  │
│  │   Electron   │ ◄─────────────────► │      FastAPI         │  │
│  │   Frontend   │    (auth + chat)    │      Backend         │  │
│  │              │                     │                      │  │
│  │ - React UI   │                     │ - ReAct Loop (15T)   │  │
│  │ - Preload    │                     │ - 8 Primitives       │  │
│  │ - Secure IPC │                     │ - Profile Manager    │  │
│  └──────────────┘                     │ - Model Router       │  │
│                                       └──────────────────────┘  │
│                                                │                 │
│                                                ▼                 │
│                                       ┌──────────────────────┐  │
│                                       │      SQLite DB       │  │
│                                       │  (Encrypted Profiles)│  │
│                                       └──────────────────────┘  │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Core Components

### 1. ReAct Loop (`backend/main.py`)

**Strict 15-turn loop** matching Claude Code behavior:

```
Turn 1..15:
  1. LLM receives messages + 8 tool schemas
  2. If <thought> → stream to UI as 🧠
  3. If tool_calls → execute → append Observation → loop
  4. If no tool_calls → final answer, return
  5. On error → try next provider in fallback chain
```

**Key Properties:**
- Max 15 turns (configurable via `MAX_AGENT_TURNS`)
- Auto-compact at 70% context window
- Provider fallback chain (Groq → Gemini → OpenRouter → NVIDIA → Cerebras → SambaNova)
- Streaming thoughts via WebSocket

### 2. 8 Primitives (`backend/tool_router.py`)

| Tool | Description | Security |
|------|-------------|----------|
| `bash` | Shell commands (stateful CWD) | shell=False, shlex.split, denylist |
| `read_file` | Read file contents | Workspace confinement |
| `write_file` | Create/overwrite file | Workspace confinement |
| `edit_file` | Exact string replace (1 occurrence) | Workspace confinement |
| `grep_search` | Text search in files | Workspace confinement, pure Python |
| `glob_search` | File pattern matching | Workspace confinement |
| `task` | Spawn isolated sub-agent | Fresh context, inherits permissions |
| `todo_write` | Update UI todo list | Session-isolated |

### 3. Profile Manager (`backend/profile_manager.py`)

**SQLite with encryption:**
```
profiles table:
  - id, name
  - access_code_hash (Argon2id)  ← never plaintext
  - groq_key_enc, gemini_key_enc, ... (AES-256-GCM)
  - created_at, updated_at, migrated
```

**Operations:**
- `save_profile(access_code, name, keys)` → encrypts keys, hashes code
- `load_profile(access_code)` → verifies hash, decrypts keys
- `list_profiles()` → metadata only (no keys)

### 4. Model Router (`backend/model_router.py`)

**Multi-layer fallback:**
```
Priority 1: Explicit model in config
Priority 2: Provider-specific defaults
Priority 3: Global fallback chain
```

**Adaptive timeouts:**
- Fast models (8b): 15s
- Medium (70b): 30s
- Large (400b+): 60s

**Model Registry Integration:**
- Fetches live models from Hugging Face
- Caches for 1 hour
- Validates model availability

### 5. Session Management (`backend/security/auth.py`)

**Per-session isolation:**
```
Session {
  user_id: "user_123"
  session_id: "secure_token_..."
  access_code_hash: "$argon2id$..."
  profile_name: "My Project"
  encrypted_keys: { groq_key_enc: "...", ... }
  cwd: "/workspace/project"
  todos: [...]
  conversation_history: [...]
  config: { model: "gpt-4o", ... }
}
```

**No global state:** CWD, todos, keys, config are all session-scoped.

---

## Data Flow

### Chat Request (WebSocket)
```
1. Frontend → WebSocket: {type: "chat", message: "..."}
2. Backend: Authenticate session
3. Backend: Load conversation history from session
4. Backend: Run ReAct loop with session's API keys
5. Backend → Frontend: Stream events (thought, tool_call, tool_result, response)
6. Backend: Save conversation history to session
```

### Profile Login (REST)
```
1. Frontend → POST /api/auth/login: {access_code: "..."}
2. Backend: profile_manager.load_profile(access_code)
3. Backend: Verify Argon2id hash
4. Backend: Decrypt API keys
5. Backend: Create session + JWT
6. Backend → Frontend: {token, session_id, profile_name}
```

### Tool Execution
```
1. LLM → tool_call: {name: "bash", arguments: {command: "ls", session_id: "..."}}
2. Backend: execute_tool("bash", args)
3. tool_router.bash(command, session_id)
   a. Validate session_id
   b. Get session CWD
   c. shlex.split(command)
   d. subprocess.run(args, shell=False, cwd=session_cwd)
4. Return Observation to LLM
```

---

## Security Architecture

### Defense in Depth

```
┌────────────────────────────────────────────────────────────┐
│                    REQUEST                                    │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  RateLimitMiddleware (60/min, 1000/hour)                    │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  AuthMiddleware (JWT / Session validation)                  │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  RequestValidationMiddleware (size, JSON depth, keys)       │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  Endpoint Handler (session-scoped context)                  │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  Tool Router (shell=False, workspace confinement)           │
└────────────────────────────────────────────────────────────┘
```

### Electron Security Layers

```
┌────────────────────────────────────────────────────────────┐
│  Electron Main Process                                      │
│  - webSecurity: true                                        │
│  - contextIsolation: true                                   │
│  - nodeIntegration: false                                   │
│  - CSP headers                                              │
│  - setWindowOpenHandler (origin validation)                 │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  Preload Script (contextBridge)                             │
│  - Origin validation (localhost:8000/5173 only)             │
│  - Limited API surface (window controls only)               │
│  - No config/key access via IPC                             │
└──────────────────────────┬───────────────────────────────────┘
                           ▼
┌────────────────────────────────────────────────────────────┐
│  Renderer Process (React)                                   │
│  - No Node access                                           │
│  - Backend API via fetch/WebSocket                          │
└────────────────────────────────────────────────────────────┘
```

---

## Configuration

### Config Manager (`backend/config_manager.py`)

**Sources (priority):**
1. Session config (runtime, per-user)
2. `config.json` (persisted)
3. `.env` file
4. Environment variables
5. Defaults

**Structure:**
```json
{
  "model": "moonshotai/kimi-k2-instruct",
  "max_turns": 15,
  "timeout": 60,
  "council": { "enabled": false },
  "big_ales": { "enabled": false },
  "modes": { "current": "default" }
}
```

---

## Deployment Topology

### Development
```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   Vite      │     │  FastAPI    │     │  SQLite     │
│  :5173      │────►│  :8000      │────►│  (AppData)  │
│  (React)    │ WS  │  (Backend)  │     │             │
└─────────────┘     └─────────────┘     └─────────────┘
       ▲                                       
       │                                       
┌──────┴──────┐                               
│  Electron   │                               
│  (Dev)      │                               
└─────────────┘                               
```

### Production (Packaged)
```
┌─────────────────────────────────────────────────┐
│              ALES.exe                            │
│  ┌─────────────┐  ┌─────────────┐               │
│  │  Electron   │  │  Backend    │               │
│  │  (Renderer) │──│  (Python)   │──► SQLite     │
│  └─────────────┘  │  :8000      │   (AppData)   │
│                   └─────────────┘               │
└─────────────────────────────────────────────────┘
```

---

## Extension Points

### Adding New Tools
1. Add function to `tool_router.py` with `session_id` parameter
2. Add schema to `TOOLS` list
3. Add case in `execute_tool()`
4. Add permission gate if needed

### Adding Model Providers
1. Add to `get_clients()` in `main.py` or `model_router.py`
2. Configure API key name in `_ENV_KEY_MAP`
3. Add default model

### Custom Permission Rules
Edit `permissions.json`:
```json
{
  "destructive_patterns": ["rm -rf", "mkfs", "dd if="],
  "always_allow": ["ls", "cat", "grep", "python"]
}
```

---

## Performance Considerations

| Component | Optimization |
|-----------|--------------|
| ReAct Loop | Max 15 turns, auto-compact at 70% |
| Model Calls | Fallback chain, adaptive timeouts |
| File Ops | Pure Python grep (no subprocess) |
| Sessions | In-memory, Redis-ready |
| Database | Indexed on `access_code_hash` |
| WebSocket | Connection pooling, heartbeat |

---

## Monitoring & Observability

### Logs
- Backend: `ALES_log.txt` (frozen) or stdout
- Electron: `ales-electron.log` (userData)
- Structured JSON available

### Health Checks
- `GET /status` → provider, keys, cwd, tools
- `GET /health` → basic liveness

### Metrics (Future)
- Turn count per session
- Tool usage distribution
- Fallback frequency
- Error rates by type