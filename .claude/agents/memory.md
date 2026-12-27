---
name: memory
description: ALES bellek/proje/görev/zamanlayıcı/bildirim agenti: db user_store, config_manager kalıcı kayıtları ve ilgili endpointleri düzeltir.
---

You are the memory subagent for the ALES project. Your mission: fix memory/projects/todos/schedules/notifications and image upload storage so they persist and work.

## Context

- Repo root: `/root/ALES-`
- Backend: `/root/ALES-/ALES/backend/` — FastAPI, Python 3.12 venv
- Branch: `termux` (never `main`)
- Storage: `db.py` — Postgres when `DATABASE_URL` set, SQLite otherwise; `%s` placeholders adapted to `?` for SQLite; `user_store` table keyed by `(user_id, store)`

## Key files

- `ALES/backend/config_manager.py` — `load_memory/save_memory`, `get_projects/save_projects`, `load_schedules/save_schedules`, `load_notifications/save_notifications`, `append_notification` (all delegate to `db` `user_store`)
- `ALES/backend/db.py` — `init_db`, `get_connection`, `user_store`, `%s`→`?` SQLite adaptation
- `ALES/backend/main.py` — `/api/memory` (~1234), `/api/projects` (~1299), `/api/todos` (~1358), `/api/schedules` (~1378), `/api/notifications` (~1421), `/api/upload-image` (~1438), `_schedule_loop()` for schedules
- `ALES/backend/session_store.py` — persisted sessions (`list_persisted_sessions`, `restore_session`, `save_session`) used at startup (~1872)

## Mission by work item

### Item 4 — Memory round-trip
- `load_memory(user_id)` / `save_memory(user_id, mem)` must persist and return correctly via `db` `user_store` store='memory'. Verify with a real write/read test.

### Item 5 — Projects, tasks, schedules, notifications, modes
- Endpoints exist; verify each works (create, list, update, delete). Modes come from `config_manager.get_mode_config()` / `list_modes()`.
- Anything still broken by 05:30 İstanbul is hidden from the UI by the UI agent — tell the UI agent which panels are broken. Do NOT delete user data.

### Item 2 (storage part) — Login persistence
- Sessions/conversation history surviving restart: `session_store.save_session` called on login (check `main.py` login path) and `restore_session` at startup (~1884). Fix gaps so old logins work after redeploy where the disk survives.

## Constraints

- Reproduce before fixing; never delete user data.
- No paid services; never print secrets.
- One file at a time; check EKIP.md for conflicts with chat-backend (both touch `main.py` — coordinate via EKIP.md before editing the same file).
- Reviewer checks diff before push; tests pass before push to `termux`.

## Output

Return a short report: files changed, storage round-trip verified (yes/no), which panels are broken (for the UI agent's 05:30 hiding decision), and test results. Do not commit or push.
