# ALES → Claude Code Parity Enhancement Plan

## Current State: 8 Primitives + Security + Session Isolation ✅

## Gap Analysis vs Claude Code

| Feature | ALES | Claude Code | Priority |
|---------|------|-------------|----------|
| **Core Tools (8)** | ✅ bash, read, write, edit, grep, glob, task, todo | ✅ 6 tools | DONE |
| **Streaming LLM** | ❌ Buffered | ✅ Token-by-token | 🔴 Critical |
| **Parallel Tool Exec** | ❌ Sequential | ✅ Batched | 🔴 Critical |
| **MCP Support** | ❌ None | ✅ Full | 🔴 Critical |
| **Hooks System** | ❌ None | ✅ Pre/Post | 🔴 Critical |
| **Git Tools** | ❌ None | ✅ Built-in | 🟡 High |
| **Web Search/Fetch** | ❌ None | ✅ Built-in | 🟡 High |
| **File Watching** | ❌ None | ✅ Yes | 🟡 High |
| **Cost/Token Tracking** | ❌ None | ✅ Detailed | 🟡 High |
| **Session Persistence** | ❌ Memory only | ✅ Resumable | 🟡 High |
| **Language Server (LSP)** | ❌ None | ✅ Go-to-def | 🟢 Medium |
| **Docker/Sandbox Exec** | ❌ None | ⚠️ Limited | 🟢 Medium |
| **Image/Video Processing** | ❌ None | ✅ Multimodal | 🟢 Medium |
| **Plugin System** | ❌ None | ⚠️ Skills only | 🟢 Medium |
| **Rich Console Output** | ⚠️ Basic | ✅ Syntax/Progress | 🟢 Medium |
| **Semantic Code Search** | ❌ None | ⚠️ Grep only | 🟢 Medium |
| **Parallel Sub-agents** | ❌ Sequential | ✅ Parallel | 🟢 Medium |
| **Structured Logging** | ⚠️ Print only | ✅ Observability | 🟢 Medium |
| **Permission Granularity** | ⚠️ Bash only | ✅ Per-tool/path | 🟢 Medium |

---

## Phase 1: Core Power Multipliers (Week 1) 🔴 CRITICAL

### 1.1 Streaming LLM Responses
- Stream tokens via WebSocket as they arrive
- Reduces perceived latency dramatically
- Enable `stream=True` in OpenAI client

### 1.2 Parallel Tool Execution
- Detect independent tool calls in same turn
- Execute concurrently via ThreadPoolExecutor
- Return combined observations

### 1.3 MCP (Model Context Protocol) Server
- Expose ALES tools as MCP servers
- Allow external tools (VS Code, Claude Desktop) to call ALES
- Allow ALES to call external MCP servers

### 1.4 Hooks System
- `pre_tool_call(tool, args)` — validate, log, modify
- `post_tool_call(tool, args, result)` — log, transform, side-effects
- `pre_turn()`, `post_turn()`, `on_error()`

---

## Phase 2: Developer Experience (Week 1-2) 🟡 HIGH

### 2.1 Git Tools (builtin)
- `git_status()`, `git_diff()`, `git_log()`, `git_commit()`, `git_push()`, `git_branch()`
- Workspace-confined, session-aware

### 2.2 Web Tools
- `web_search(query)` — search via DuckDuckGo/Brave/Google
- `web_fetch(url)` — fetch and extract content
- `web_screenshot(url)` — visual capture

### 2.3 File Watching + Auto-Reload
- Watch workspace for changes
- Auto-update UI, invalidate caches
- Hot-reload config changes

### 2.4 Cost/Token Tracking Dashboard
- Per-session, per-model, per-tool breakdown
- Real-time WebSocket updates to UI
- Budget alerts

### 2.5 Session Persistence (Disk)
- Save full session state (history, cwd, todos, config)
- Resume from any point
- Export/import session files

---

## Phase 3: Intelligence Amplifiers (Week 2) 🟢 MEDIUM

### 3.1 LSP Integration
- `lsp_hover(path, line)`, `lsp_definition(path, line)`, `lsp_references(path, line)`
- `lsp_diagnostics(path)` — inline errors
- Background language server per project

### 3.2 Semantic Code Search
- Embed code chunks (Tree-sitter + embeddings)
- Vector search via SQLite-vec or Chroma
- Natural language: "find auth logic"

### 3.3 Parallel Sub-Agents
- `task_batch([{desc, prompt}, ...])` — run multiple sub-agents concurrently
- Aggregate results automatically

### 3.4 Docker/Sandbox Execution
- `docker_run(image, command, files)` — isolated execution
- Pre-built images: python, node, go, rust
- Resource limits (CPU, memory, network)

### 3.5 Image/Video Processing
- `image_read(path)` → description, OCR, analysis
- `video_transcribe(path)` → text + timestamps
- `screenshot_analyze()` — UI debugging

---

## Phase 4: Extensibility & Polish (Week 2-3) 🟢 MEDIUM

### 4.1 Plugin System
- Dynamic tool registration via entrypoints
- User scripts in `~/.ales/plugins/`
- Hot-reload plugins

### 4.2 Rich Console Output
- Syntax highlighting for code blocks
- Progress bars for long operations
- Tables, trees, markdown rendering
- ANSI color support

### 4.3 Structured Observability
- OpenTelemetry integration
- Structured JSON logs
- Metrics: latency, tokens, errors, tool usage
- Grafana/Prometheus dashboards

### 4.4 Granular Permissions
- Per-tool allow/deny lists
- Path-based rules (e.g., "allow write to tests/*")
- Time-bounded approvals
- Audit log

---

## Implementation Order (Max Impact First)

```
1. Streaming LLM + Parallel Tools    → 40% speedup perceived
2. MCP Server                        → Ecosystem unlock
3. Hooks System                      → Extensibility foundation
4. Git Tools                         → Daily workflow
5. Web Tools                         → Research capability
6. Cost Tracking                     → Free tier management
7. Session Persistence               → Reliability
8. LSP + Semantic Search             → Code intelligence
8. Parallel Sub-agents               → Complex tasks
9. Docker Sandbox                    → Safe execution
10. Plugin System + Rich Output      → UX polish
```

---

## Quick Wins (Can do today)

- [ ] Streaming LLM responses
- [ ] Parallel tool execution
- [ ] Git tools (5 functions)
- [ ] Web search/fetch
- [ ] Cost tracking
- [ ] Better error messages with suggestions
- [ ] Auto-retry with exponential backoff
- [ ] Session save/load CLI commands