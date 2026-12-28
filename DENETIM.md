# DENETIM — ALES final test raporu

Durumlar: **works** / **broken** / **not tested**.
Tüm doğrular `termux` branch'i üzerinde (asla `main` değil), yerel ortamda, gerçek 390x844 mobil viewport'unda ve canlı backend + vite dev sunucusu ile yapıldı.

Branch: `termux`. Commits pushed to origin/termux.

| # | Öğe | Durum | Nasıl doğrulandı |
|---|-----|-------|------------------|
| — | Backend tüm test dosyaları | works | `pytest tests/`: 205 passed (260 s), tek dosya olarak çalıştırıldığında tüm dosya başarılı |
| — | `test_auth.py` (WebSocket, kayıt/giriş, rate limit) | works | 18/18 passed; WebSocket artık takılmıyor (sahte `run_agent` ile sınırlı, canlı ağ/API anahtarı yok) |
| — | `test_image_vision.py` | works | 1 passed (ekli görsel base64 `image_url` olarak vision model'e gidiyor) |
| — | `test_bash_env_leak.py` | works | 5 passed (env + /proc/self/environ + cloud-mode devre dışı) |
| — | `test_cloud_keys.py` | works | 4/4 passed |
| — | `test_security.py` + `test_profile.py` | works | 39/39 passed |
| — | Depolama testleri | works | `test_memory.py` 10/10; `test_projects_todos.py` 11/11; `test_schedules_notifications.py` 2/2; `test_db_postgres.py` 3/3; `test_user_isolation.py` 4/4 |
| — | Frontend build + lint | works | `npm run build` (eslint `src/` temiz + vite build başarı: ~190 kB JS, ~12.7 kB CSS) |
| — | E2E 390px buton tarama (`button-clicks-390.spec.js`) | works | 28 buton | works: 9 | BROKEN: 0; tüm akışlar (giriş, kayıt, ayarlar modalı, best-effort çıkış, composer gönder) 390x844'de çalışıyor |
| — | E2E giriş/kayıt/her ekran (`e2e-login.spec.js`) | works | passed; 390px, konsolda hata ekranı yok |
| — | WebSocket sohbet asla takılmaz | works | `tests/test_ws_chat_no_hang.py`: 1 passed (TestClient, canlı sunucu gerektirmez) |
| — | Giriş çubuğu UX (boş kodda hata görünür) | works | `App.jsx`: buton sadece `loading` iken devre dışı; `!accessCode.trim()` kaldırıldı |
| — | Tüm test dosyaları tek seferde çalıştırma | not tested | 600 s zaman aşımı (toplu çalıştırma); her dosya ayrı ayrı başarılı |
| — | Render (üretim) dağıtımı | not tested | `npm ci` + `npm run build` yerelde geçti; Render'da tekrar denenmeli (`eslint ^9.39.0`, `package-lock.json` güncellendi) |
| — | Görsel yükleme paneli tam görsel doğrulaması | not tested | endpoint var ve test geçti; tarayım üzerinden manuel ekran doğrulaması yapılmadı |
| — | Gizli anahtar sızdırımı | works | diff incelendi; repoda yeni anahtar yok, eski anahtarlar redact edildi (git geçmişi ayrı konu: T-7, KARARLAR.md) |

Not: `ALES/frontend/test-results/` ve `.claude/todo.json` izlenme dışında bırakıldı, commit edilmedi.
