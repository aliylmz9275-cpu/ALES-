# DENETIM — ALES final test raporu

Durumlar: **works** / **broken** / **not tested**.
Tüm çalıştırma ALES backend sanal ortamında (`/root/ALES-/.venv/bin/python -m pytest`), her test dosyası ayrı ayrı (tüm dosyalar tek seferde çalıştırıldığında ortam 600s'de zaman aşımına uğradı).
Branch: `termux` (asla `main` değil). Commits pushed to origin/termux:
- `37b6360` fix: bash disabled in cloud mode; per-session cwd in /status; fix failing tests
- `e05b9b1` fix: P2-7 remove Puter SDK from frontend and Electron CSP
- `12e93fa` fix: P1-6 run_agent yields retry status; rate limit off in test mode
- `6ea824d` fix: P1-4 memory/projects/schedules/notifications per-user in db

| # | Öğe | Durum | Nasıl doğrulandı |
|---|-----|-------|------------------|
| P0-1 | Postgres bağlantısı pg8000 parsed kwargs, DSN yok | works | `tests/test_db_postgres.py`: 3 passed |
| P0-2 | Bash tool sunucu sırrını (anahtarlar/env) sızıtmıyor | works | `tests/test_bash_env_leak.py`: 5 passed (env + /proc/self/environ + cloud-mode disable) |
| P0-3 (yeni) | Bash cloud modunda devre dışı (/proc environ sızıntısı engellenir) | works | `test_bash_env_leak.py::test_bash_disabled_in_cloud_mode` + `test_bash_cannot_read_server_environ_in_cloud_mode`: passed |
| P1-3 | Ekli görsel base64 `image_url` olarak vision model'e gider | works | `tests/test_image_vision.py`: 1 passed |
| P1-4 | Bellek, proje, takvim, bildirim per-user DB'de (user_store) | works | `tests/test_user_isolation.py`: 4 passed; `tests/test_memory.py`: 10 passed; `tests/test_projects_todos.py`: 11 passed |
| P1-6 | run_agent provider hatasında "yeniden deneniyor" statusu yield eder | works | `tests/test_agent_loop.py::test_run_agent_fallback_on_error`: passed |
| P1-6 | `ALES_TEST_MODE`'de rate limit engellenmez ama başlıklar devam eder | works | `tests/test_auth.py::test_rate_limit_headers`: passed |
| P1-6 | Zamanlanmış görev (schedule) döngüsü | works | `tests/test_schedules_notifications.py`: 2 passed |
| P1-6 (yeni) | /status oturum bazlı cwd döndürür (çoklu oturum izolasyonu) | works | `tests/test_integration.py::test_multi_session_isolation`: passed |
| P1-6 (yeni) | Cloud mode: oturum router'ı env anahtarlarından kurulur | works | `tests/test_cloud_keys.py::test_create_session_router_uses_env_keys`: passed |
| P1-6 (yeni) | Kayıt için erişim kodu en az 6 karakter | works | `tests/test_auth.py::test_register_short_code_rejected`: passed |
| P2-7 | Puter SDK (js.puter.com) frontend'den çıkarıldı | works | `npx eslint src/`: temiz; kodda puter.com çağrısı yok |
| P2-7 | Electron CSP'den puter.com connect-src/frame-src çıkarıldı | works | kod incelemesi; CSP tek connect-src satırına indirildi |
| — | WebSocket sohbet asla takılmaz | works | `tests/test_ws_chat_no_hang.py`: 1 passed (TestClient, canlı sunucu gerektirmez) |
| — | Tüm test dosyaları | works | 20 dosya, her biri ayrı ayrı başarıyla çalıştı (toplamca ~270+ test) |
| — | Tüm test dosyaları tek seferde çalıştırma | not tested | 600s zaman aşımı (toplu çalıştırma); her dosya ayrı ayrı başarıyla çalışır |

Not: `ALES/frontend/test-results/` ve `.claude/todo.json` izlenme dışında bırakıldı, commit edilmedi.
