# ALES Deployment Guide

## Prerequisites

### System Requirements
- **OS**: Windows 10/11, macOS 12+, Linux (Ubuntu 20.04+)
- **Python**: 3.10+ (3.11+ recommended)
- **Node.js**: 18+ (for frontend build)
- **Memory**: 4 GB RAM minimum, 8 GB recommended
- **Disk**: 2 GB free space

### Python Dependencies
```
fastapi>=0.109
uvicorn[standard]>=0.27
openai>=1.10
websockets>=12.0
pydantic>=2.5
pydantic-settings>=2.1
python-dotenv>=1.0
argon2-cffi>=23.1  # or bcrypt>=4.1
cryptography>=42.0
tiktoken>=0.6
ruff>=0.3
mypy>=1.8
pytest>=8.0
pytest-asyncio>=0.23
```

### Node Dependencies (Frontend)
```
react>=18.2
react-dom>=18.2
vite>=5.0
typescript>=5.3
@types/react>=18.2
```

---

## Development Setup

### 1. Clone & Install Backend
```bash
cd ALES/backend
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Install Frontend
```bash
cd ALES
npm install
```

### 3. Configure Environment
```bash
# Copy example config
cp ALES/backend/config.example.json ALES/backend/config.json

# Edit with your API keys (or use UI to save)
# NEVER commit config.json with real keys!
```

### 4. Run Development
```bash
# Terminal 1: Backend
cd ALES/backend
python main.py

# Terminal 2: Frontend (Vite dev server)
cd ALES
npm run dev

# Terminal 3: Electron (connects to Vite)
cd ALES
npm run electron:dev
```

---

## Production Build

### 1. Build Frontend
```bash
cd ALES
npm run build
# Output: ALES/dist/
```

### 2. Package Backend (PyInstaller)
```bash
cd ALES/backend
pyinstaller --onefile --name ales-backend \
  --add-data "config.json:." \
  --add-data "security:security" \
  --add-data "skills:skills" \
  --hidden-import=argon2 \
  --hidden-import=bcrypt \
  --hidden-import=cryptography \
  main.py

# Output: ALES/backend/dist/ales-backend.exe
```

### 3. Package Electron App
```bash
cd ALES
# Ensure backend exe is in resources
mkdir -p dist-electron/resources
cp backend/dist/ales-backend.exe dist-electron/resources/
cp -r backend/skills dist-electron/resources/
cp backend/config.json dist-electron/resources/

# Build Electron
npm run build:electron
# Output: ALES/dist-electron/ALES-win32-x64/ or .dmg/.AppImage
```

### 4. Full Build Script (package.json)
```json
{
  "scripts": {
    "build:all": "npm run build && cd backend && pyinstaller ... && cd .. && npm run build:electron"
  }
}
```

---

## Configuration

### Environment Variables
| Variable | Description | Default |
|----------|-------------|---------|
| `PORT` | Backend port | 8000 |
| `JWT_SECRET_KEY` | JWT signing key | **Required in production** |
| `ALES_NO_BROWSER` | Disable auto-browser-open | 1 (Electron) |
| `PYTHONIOENCODING` | UTF-8 encoding | utf-8 |

### config.json Structure
```json
{
  "model": "moonshotai/kimi-k2-instruct",
  "max_turns": 15,
  "timeout": 60,
  "council": {
    "enabled": false,
    "models": []
  },
  "big_ales": {
    "enabled": false
  },
  "modes": {
    "current": "default"
  }
}
```

### API Keys
Keys are stored encrypted in SQLite via the UI:
1. Open ALES → Settings
2. Enter access code (create new or use existing)
3. Add API keys for desired providers
4. Keys are encrypted with AES-256-GCM before storage

---

## Database

### Location
- **Development**: `ALES/backend/ales_profiles.db`
- **Production (Windows)**: `%APPDATA%\ALES\ales_profiles.db`
- **Production (macOS)**: `~/Library/Application Support/ALES/ales_profiles.db`
- **Production (Linux)**: `~/.local/share/ALES/ales_profiles.db`

### Schema
```sql
CREATE TABLE profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT,
  access_code TEXT UNIQUE NOT NULL,           -- Legacy (cleared after migration)
  access_code_hash TEXT UNIQUE,               -- Argon2id/bcrypt
  groq_key_enc TEXT DEFAULT '',               -- AES-256-GCM
  gemini_key_enc TEXT DEFAULT '',
  openai_key_enc TEXT DEFAULT '',
  elevenlabs_key_enc TEXT DEFAULT '',
  cerebras_key_enc TEXT DEFAULT '',
  sambanova_key_enc TEXT DEFAULT '',
  openrouter_key_enc TEXT DEFAULT '',
  nvidia_key_enc TEXT DEFAULT '',
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  migrated INTEGER DEFAULT 1
);

CREATE INDEX idx_profiles_access_code_hash ON profiles(access_code_hash);
```

### Migration
Run automatically on startup:
```python
from profile_manager import init_db
init_db()  # Runs migrations if needed
```

---

## Running as a Service

### systemd (Linux)
```ini
# /etc/systemd/system/ales-backend.service
[Unit]
Description=ALES Backend
After=network.target

[Service]
Type=simple
User=ales
WorkingDirectory=/opt/ales/backend
ExecStart=/opt/ales/backend/.venv/bin/python main.py
Environment=PORT=8000
Environment=JWT_SECRET_KEY=your-secret-here
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
systemctl enable ales-backend
systemctl start ales-backend
```

### Windows Service (NSSM)
```cmd
nssm install ALESBackend
nssm set ALESBackend Application C:\ALES\backend\.venv\Scripts\python.exe
nssm set ALESBackend AppParameters main.py
nssm set ALESBackend AppDirectory C:\ALES\backend
nssm set ALESBackend Environment PORT=8000;JWT_SECRET_KEY=your-secret-here
nssm start ALESBackend
```

---

## Reverse Proxy (Production)

### Nginx
```nginx
server {
    listen 80;
    server_name ales.example.com;

    # Redirect to HTTPS
    return 301 https://$server_name$request_uri;
}

server {
    listen 443 ssl http2;
    server_name ales.example.com;

    ssl_certificate /etc/letsencrypt/live/ales.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/ales.example.com/privkey.pem;

    # Security headers
    add_header X-Content-Type-Options nosniff;
    add_header X-Frame-Options DENY;
    add_header X-XSS-Protection "1; mode=block";

    # WebSocket support
    location /ws {
        proxy_pass http://localhost:8000;
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_read_timeout 86400;
    }

    # API
    location /api/ {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    # Frontend (served by backend)
    location / {
        proxy_pass http://localhost:8000;
        proxy_set_header Host $host;
    }
}
```

### Caddy (Simpler)
```caddy
ales.example.com {
    reverse_proxy localhost:8000
}
```

---

## Docker Deployment

### Dockerfile (Backend)
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc libffi-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*

# Install Python deps
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy app
COPY . .

# Create non-root user
RUN useradd -m -u 1000 ales && chown -R ales:ales /app
USER ales

# Data directory
VOLUME ["/data"]
ENV ALES_DATA_DIR=/data

EXPOSE 8000
CMD ["python", "main.py"]
```

### docker-compose.yml
```yaml
version: '3.8'

services:
  backend:
    build: ./backend
    ports:
      - "8000:8000"
    volumes:
      - ales_data:/data
    environment:
      - PORT=8000
      - JWT_SECRET_KEY=${JWT_SECRET_KEY}
      - ALES_NO_BROWSER=1
    restart: unless-stopped

  frontend:
    build: .
    ports:
      - "3000:80"
    depends_on:
      - backend
    restart: unless-stopped

volumes:
  ales_data:
```

---

## Security Hardening Checklist

### Pre-Deployment
- [ ] Generate strong `JWT_SECRET_KEY` (32+ chars)
- [ ] Rotate all API keys (use new keys for production)
- [ ] Remove test/invalid keys from config.json
- [ ] Verify `.gitignore` excludes sensitive files
- [ ] Run security scans: `bandit`, `semgrep`, `pip-audit`
- [ ] Enable HTTPS (valid TLS certificate)
- [ ] Restrict CORS to production domain only
- [ ] Set up firewall (only 80/443 inbound)

### Post-Deployment
- [ ] Verify WebSocket works over WSS
- [ ] Test login with access code
- [ ] Verify API keys decrypt correctly
- [ ] Check rate limiting headers
- [ ] Monitor logs for errors
- [ ] Set up log rotation
- [ ] Configure backup for SQLite database

---

## Troubleshooting

### Backend Won't Start
```bash
# Check port
netstat -tlnp | grep 8000

# Check logs
python main.py  # Run directly to see output
```

### Database Issues
```bash
# Check DB location
python -c "from config_manager import get_appdata_dir; print(get_appdata_dir())"

# Verify schema
sqlite3 ales_profiles.db ".schema"
```

### Electron App Won't Launch
```bash
# Check log
cat ~/Library/Application\ Support/ALES/ales-electron.log  # macOS
cat %APPDATA%\ALES\ales-electron.log  # Windows
```

### API Keys Not Working
1. Verify keys are saved in UI (Settings → API Keys)
2. Check backend logs for "API key not configured"
3. Ensure correct provider base URLs
4. Test keys independently with provider's API

---

## Updates & Maintenance

### Rolling Updates
```bash
# Backend only
systemctl reload ales-backend

# Full stack
docker-compose pull
docker-compose up -d
```

### Database Backup
```bash
# SQLite backup (online)
sqlite3 ales_profiles.db ".backup ales_profiles_$(date +%F).db"

# Or copy file (if not in use)
cp ales_profiles.db ales_profiles_$(date +%F).db
```

### Log Rotation
```bash
# /etc/logrotate.d/ales
/var/log/ales/*.log {
    daily
    rotate 30
    compress
    missingok
    notifempty
    create 640 ales ales
}
```

---

## Support

- **Issues**: GitHub Issues
- **Security**: See SECURITY.md for responsible disclosure
- **Logs**: Always include relevant logs when reporting issues