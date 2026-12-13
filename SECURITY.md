# ALES Security Documentation

## Overview

ALES implements defense-in-depth security across all layers: authentication, authorization, encryption, input validation, and runtime isolation.

## Threat Model

| Threat | Mitigation |
|--------|------------|
| API key theft | AES-256-GCM encryption at rest, never in logs/env |
| Access code brute force | Argon2id hashing (memory-hard), rate limiting |
| Command injection | shell=False, shlex.split(), denylist |
| Path traversal | Workspace confinement via `_safe_path()` |
| XSS → RCE | webSecurity=true, CSP, contextIsolation, no nodeIntegration |
| Session hijacking | JWT with short expiry, HttpOnly cookies (future) |
| Sub-agent leakage | Fresh context, no history, inherits parent permissions |
| Config tampering | Per-session config, no global os.environ writes |

---

## 1. Authentication & Authorization

### Access Code System
- **Storage**: SQLite with `access_code_hash` (Argon2id/bcrypt/PBKDF2)
- **Verification**: Constant-time comparison via `verify_access_code()`
- **Migration**: Automatic upgrade from plaintext on first login

### Session Management
- **Token**: JWT (HS256, 24h expiry)
- **Storage**: In-memory (Redis-ready)
- **Isolation**: Per-session CWD, todos, conversation history, API keys

### Endpoint Protection
```python
# All API endpoints require authentication
@app.get("/api/profile/me")
async def get_profile(context = Depends(get_current_user_context)):
    ...

# WebSocket requires session_id or access_code
ws = await authenticate_websocket(ws, access_code, session_id)
```

---

## 2. Encryption

### API Keys (AES-256-GCM)
```
Key Derivation: PBKDF2-HMAC-SHA256 (100,000 iterations)
Master Key: Stored in OS keyring / AppData (DPAPI on Windows)
Format: nonce(12) + ciphertext + tag(16) | base64
```

```python
from security.crypto import encrypt_data, decrypt_data, is_encrypted

encrypted = encrypt_data("sk-live-...")  # "AES256GCM:base64..."
decrypted = decrypt_data(encrypted)
```

### Access Codes (Argon2id)
```
Algorithm: Argon2id (preferred) → bcrypt → PBKDF2 fallback
Parameters: memory=64MB, iterations=3, parallelism=4
Format: $argon2id$v=19$m=65536,t=3,p=4$salt$hash
```

---

## 3. Input Validation & Sanitization

### Command Execution (bash tool)
```python
# SECURE: shell=False with arg list
args = shlex.split(command, posix=(os.name != "nt"))
result = subprocess.run(args, shell=False, ...)

# DENYLIST for dangerous patterns
dangerous = ["rm -rf /", ":(){ :|:& };:", "mkfs", "dd if="]
```

### File Operations (workspace confinement)
```python
def _safe_path(file_path: str, session_id: str) -> Path:
    workspace_root = _get_workspace_root(session_id)
    p = Path(os.path.expandvars(os.path.expanduser(file_path)))
    if not p.is_absolute():
        p = (workspace_root / p).resolve()
    else:
        p = p.resolve()
    # SECURITY: Prevent path traversal
    p.relative_to(workspace_root)  # Raises ValueError if outside
    return p
```

### Request Validation Middleware
- Max body: 10 MB
- Max JSON depth: 50
- Max JSON keys: 1000

---

## 4. Electron Hardening

### BrowserWindow Security
```javascript
webPreferences: {
  preload: 'preload.js',
  contextIsolation: true,    // Isolate renderer from Node
  nodeIntegration: false,    // No Node in renderer
  webSecurity: true,         // Enforce same-origin policy
  devTools: false,           // Disable in production
}
```

### Content Security Policy
```http
Content-Security-Policy:
  default-src 'self' http://localhost:8000;
  script-src 'self' 'unsafe-inline' http://localhost:8000;
  style-src 'self' 'unsafe-inline' http://localhost:8000;
  img-src 'self' data: http://localhost:8000;
  connect-src 'self' http://localhost:8000 ws://localhost:8000 wss://*.puter.com;
  frame-src 'self' https://*.puter.com;
  frame-ancestors 'none';
  base-uri 'self';
  form-action 'self'
```

### Window Open Handler
```javascript
mainWindow.webContents.setWindowOpenHandler(({ url }) => {
  const u = new URL(url)
  const allowed = u.protocol === 'https:' ||
                  (u.protocol === 'http:' && isLocalhost(u.hostname))
  return allowed ? { action: 'allow', overrideBrowserWindowOptions: {...} }
                 : { action: 'deny' }
})
```

### Preload Bridge (Origin-Gated)
```javascript
const IS_TRUSTED = getTrustedOrigin()  // Only localhost:8000/5173

if (IS_TRUSTED) {
  contextBridge.exposeInMainWorld('ales', {
    close: () => ipcRenderer.send('window-close'),
    // Config access DEPRECATED - use backend API instead
    saveConfig: (data) => ipcRenderer.invoke('save-config', data),
  })
}
```

---

## 5. Rate Limiting

```python
# In-memory (Redis in production)
rate_limiter = RateLimiter(requests_per_minute=60, requests_per_hour=1000)

# Per-IP + User-Agent
identifier = f"{client_ip}:{hash(user_agent)[:8]}"
allowed, headers = rate_limiter.check_rate_limit(identifier)
```

---

## 6. Security Headers

```http
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
X-XSS-Protection: 1; mode=block
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: geolocation=(), microphone=(), camera=()
```

---

## 7. Sub-Agent Isolation

```python
def task(description: str, prompt: str, session_id: str) -> str:
    # Fresh context - no conversation history
    sub_messages = [system_prompt, user_prompt]
    
    # Only file/search tools (no task, no todo_write)
    sub_tools = [t for t in TOOLS if t["function"]["name"] not in ("task", "todo_write")]
    
    # Pass session_id for workspace confinement
    fn_args["session_id"] = session_id
    result = execute_tool(fn_name, fn_args)
```

---

## 8. Secure Deployment Checklist

- [ ] Set `JWT_SECRET_KEY` from environment variable
- [ ] Use Redis for session storage in production
- [ ] Enable HTTPS (reverse proxy with TLS)
- [ ] Configure CORS for production domain only
- [ ] Set up log rotation (no secrets in logs)
- [ ] Enable audit logging for auth events
- [ ] Run security scans (bandit, semgrep)
- [ ] Rotate master encryption key periodically

---

## 9. Incident Response

### If API Keys Are Compromised
1. Revoke keys at provider consoles immediately
2. Rotate master encryption key
3. Force all users to re-authenticate (clear sessions)
4. Audit access logs for suspicious activity

### If Access Code Hashes Are Leaked
1. Argon2id makes brute-force impractical
2. Optionally force password reset on next login
3. Monitor for credential stuffing attempts

---

## 10. Security Testing

```bash
# Run security-focused tests
pytest tests/test_security.py -v

# Static analysis
bandit -r backend/
semgrep --config=auto backend/
ruff check backend/ --select=S

# Dependency scanning
pip-audit
npm audit
```

---

## Appendix: Security-Related Files

```
backend/security/
├── __init__.py
├── crypto.py          # AES-256-GCM encryption
├── passwords.py       # Argon2id/bcrypt hashing
├── auth.py            # JWT, sessions, user context
└── middleware.py      # Auth, rate limit, validation, headers

backend/
├── profile_manager.py  # Encrypted profile storage
├── tool_router.py      # Secure tools (shell=False, confinement)
├── filesystem.py       # Workspace-confined file ops
└── main.py             # Protected endpoints, WebSocket auth

electron-main.js        # Hardened Electron config
preload.js              # Origin-gated bridge
```