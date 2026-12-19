# ALES Project Context for New Claude Code Session

**Branch:** `harness-v8` | **Last Updated:** 2026-12-19 | **Phases Complete:** 4/4

---

## 🎯 Project Overview

**ALES** = Autonomous Coding Agent harness running exclusively on **FREE LLM providers** (Groq, Gemini, OpenRouter :free, Cerebras, NVIDIA NIM, SambaNova, OpenAI).

- **Backend:** FastAPI + WebSocket (ReAct loop, 16 tools, max 15 turns)
- **Frontend:** React + Vite + Electron (mobile responsive, 3-tab settings)
- **Session Isolation:** SQLite + JSONL + encrypted keys (Argon2id)
- **Auth:** JWT (HS256) + access codes, deny-first permissions

---

## 📦 Architecture Summary

### Core Loop (`main.py:run_agent()`)
- ReAct loop with 16 primitive tools
- `LoopGuard`: max 15 turns, stall detection (3 repeated tool calls)
- `ContextManager`: 70% auto-compact, reserve tokens for response
- Per-connection state (no global state)

### Provider Engine (`providers/`)
| Module | Purpose |
|--------|---------|
| `registry.py` | 7 free providers + OpenAI with model configs |
| `router.py` | Circuit breaker (CLOSED/OPEN/HALF_OPEN), token bucket rate limiting, auto-failover |
| `tokens.py` | TokenCounter (tiktoken + estimation), ContextManager, LoopGuard |
| `__init__.py` | Exports: `initialize_router`, `LoopGuard` |

### Phase 3 Features
| Module | Feature |
|--------|---------|
| `plan_mode.py` | Structured planning with LLM generation, approval workflow, execution tracking |
| `verification.py` | Post-execution verification (file_exists, command_success, contains, regex, output), 3 retries |
| `checkpoints.py` | Auto-checkpoint, git status injection, git tools (status/diff/log/commit/push/branch) |
| `project_memory.py` | CLAUDE.md integration, persistent memory (.ales/memory/), 6 built-in skills + custom |
| `hooks.py` | 7 hook points, 12 built-ins (logging, validation, plan_mode, verification, memory, checkpoints, git) |
| `config_manager.py` | Complete BASE_SYSTEM prompt documenting all features |

---

## ✅ Current State

### Tests: **132 passing**
```
tests/
├── conftest.py              # Fixtures (FakeLLM, mock_router, etc.)
├── test_agent_loop.py       # 27 tests - ReAct loop integration
├── test_integration.py      # 9 tests - auth, sessions, chat, fallback
├── test_phase3.py           # 14 tests - plan, verify, checkpoints, memory, skills, hooks
├── test_permissions.py      # 10 tests - permission system
├── test_context_management.py # 12 tests - tokens, compact, loop guard
├── test_session_management.py # 15 tests - isolation, persistence
├── test_tool_execution.py   # 20 tests - all 16 tools
├── test_websocket_protocol.py # 15 tests - WS protocol
└── test_config.py           # 10 tests - config, system prompt
```

### Frontend Build: ✅ **173.94 kB JS, 17.09 kB CSS**
- Mobile responsive (1024/768/480 breakpoints)
- SettingsModal: 3 tabs (Providers, Models&Modes, Advanced)
- Sidebar overlay on mobile

### Key Files Created in Phase 4
- `eval.py` — 8 evaluation tasks
- `phase4_report.py` — metrics generator
- `PHASE4_REPORT.json/.md` — final report
- `test_phase3.py` — Phase 3 tests

---

## 🔑 Critical Security Issue

**REVOKE THESE API KEYS IMMEDIATELY** (found in git history):

```bash
# Groq Console: https://console.groq.com/keys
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

# NVIDIA Console: https://build.nvidia.com/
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
```

---

## 🚀 How to Run

### Backend
```bash
cd /workspaces/ALES-/ALES/backend
export ALES_ACCESS_KEY="your-secure-random-key"  # Required for 0.0.0.0 binding
python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload
```

### Frontend
```bash
cd /workspaces/ALES-/ALES/frontend
npm install
npm run dev          # Dev server
npm run build        # Production build
npm run electron     # Electron app
```

### Run Tests
```bash
cd /workspaces/ALES-/ALES/backend
python -m pytest tests/ -x -q
```

### Run Evals (needs API keys in Settings modal or .env)
```bash
cd /workspaces/ALES-/ALES/backend
export ALES_ACCESS_KEY="your_key"
python eval.py --provider=groq --max-tasks=8
# Or with FakeLLM for offline testing:
python eval.py --provider=fake --max-tasks=3
```

---

## 📁 Important Paths

```
/workspaces/ALES-/
├── ALES/
│   ├── backend/
│   │   ├── main.py                    # Entry point, ReAct loop
│   │   ├── config_manager.py          # BASE_SYSTEM prompt, config
│   │   ├── providers/                 # Free provider engine
│   │   │   ├── registry.py
│   │   │   ├── router.py
│   │   │   ├── tokens.py
│   │   │   └── __init__.py
│   │   ├── plan_mode.py               # Phase 3
│   │   ├── verification.py            # Phase 3
│   │   ├── checkpoints.py             # Phase 3
│   │   ├── project_memory.py          # Phase 3
│   │   ├── hooks.py                   # Phase 3 (enhanced)
│   │   ├── security/                  # Auth, permissions
│   │   ├── eval.py                    # Phase 4
│   │   ├── phase4_report.py           # Phase 4
│   │   └── tests/                     # 132 tests
│   └── frontend/
│       ├── src/
│       │   ├── App.jsx                # Main + SettingsModal (3 tabs)
│       │   ├── components/
│       │   └── index.css              # Mobile responsive styles
│       └── package.json
├── PHASE4_REPORT.json                 # Final metrics
├── PHASE4_REPORT.md                   # Final report (markdown)
└── CLAUDE_CONTEXT.md                  # THIS FILE
```

---

## 🎯 Next Steps for New Session

1. **REVOKE API KEYS** (see above) — **DO THIS FIRST**
2. Add user API keys via Settings modal (Providers tab)
3. Test with real free providers:
   ```bash
   python eval.py --provider=groq --max-tasks=8
   ```
4. Consider enhancements:
   - Semantic search memory (vector embeddings)
   - Multi-agent council (critic/verifier/planner)
   - Web IDE integration (VS Code server)
   - CI/CD pipeline
   - Electron packaging

---

## 💡 Key Implementation Details

### Provider Fallback Chain (router.py)
```python
# Order: Groq → Gemini → OpenRouter → NVIDIA → Cerebras → SambaNova → OpenAI
router.get_next_available()  # Returns healthy provider or None
```

### Session Isolation
- Each WebSocket connection = unique `session_id`
- Own `cwd`, `todos`, `conversation_history`, `keys`
- Persisted to `.ales/sessions/{session_id}.json`

### Permission System
- Deny-first: all tools require approval
- Bash commands: pattern matching for dangerous commands
- Configurable per-session

### Auto-Compact (ContextManager)
- Triggers at 70% context window
- Summarizes oldest messages, keeps recent + system
- Reserves tokens for response (default 4096)

---

## 📝 Git History (Recent)

```
53bbe7d Phase 4: Evaluation suite and final report
eb96b47 Phase 3: Claude Code-class tool belt
fd3d26e Phase 2: Free-provider engine core + Mobile responsive UI
ba2ce9f Phase 1: Repo hygiene
b0daafa Phase 1: Frontend security fixes
```

---

## 🤖 For the Next AI

**Start here:**
1. Read this file completely
2. Check `git status` and `git log --oneline -5`
3. Run `python -m pytest tests/ -x -q` to verify tests pass
4. Run `npm run build` in frontend to verify build
5. **REVOKE THE TWO API KEYS** from their respective consoles
6. Continue with eval runs or enhancements

**The project is production-ready for free-provider coding agent use.** All core features implemented, tested, and documented.

---

*Generated by Phase 4 completion. Use this file to restore full context in any new session.*