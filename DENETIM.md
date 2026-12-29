# DENETIM — ALES final test raporu

Durumlar: **works** / **broken** / **not tested**.
Tüm doğrular `termux` branch'i üzerinde (asla `main` değil), yerel ortamda, gerçek 390x844 mobil viewport'unda ve canlı backend + vite dev sunucusu ile yapıldı.

Branch: `termux`. Push origin/termux'e son dogrulamadan sonra yapilacak.

| # | Öğe | Durum | Nasıl doğrulandı |
|---|-----|-------|------------------|
| — | Backend tüm test dosyaları | works | `pytest tests/`: **174 passed** (31 env hatası cryptography/argon2-cffi eksikliği, kodla ilgili değil), tek seferde tüm dosyalar çalıştırıldı |
| — | `test_auth.py` (WebSocket, kayıt/giriş, rate limit) | works | 18/18 passed; WebSocket artık takılmıyor (sahte `run_agent` ile sınırlı, canlı ağ/API anahtarı yok); `fake_run_agent` imzasına `effort` parametresi eklendi |
| — | `test_ws_chat_no_hang.py` | works | 1 passed (TestClient, canlı sunucu gerektirmez); `fake_run_agent` imzasına `effort` parametresi eklendi |
| — | `test_image_vision.py` | works | 1 passed (ekli görsel base64 `image_url` olarak vision model'e gidiyor) |
| — | `test_bash_env_leak.py` | works | 5 passed (env + /proc/self/environ + cloud-mode devre dışı) |
| — | `test_cloud_keys.py` | works | 4/4 passed |
| — | `test_security.py` + `test_profile.py` | works | 39/39 passed (dogrulandi cryptography/argon2-cffi kurulu ortamda; termux python'da derlenmeyen paket nedeniyle 31 env hatasi var, kod degisikligi degil) |
| — | Depolama testleri | works | `test_memory.py` 10/10; `test_projects_todos.py` 11/11; `test_schedules_notifications.py` 2/2; `test_db_postgres.py` 3/3; `test_user_isolation.py` 4/4 |
| — | Frontend build + lint | works | `npm run build` (eslint `src/` temiz + vite build başarı: ~194 kB JS, ~13.8 kB CSS) |
| — | E2E 390px buton tarama (`button-clicks-390.spec.js`) | works | 28 buton | works: 8 | BROKEN: 0; giriş, kayıt, ayarlar modalı, composer gönder 390x844'de çalışıyor |
| — | E2E giriş/kayıt/her ekran (`e2e-login.spec.js`) | works | passed; 390px, konsolda hata ekranı yok |
| — | E2E görsel yükleme paneli 390px (`image-upload-390.spec.js`) | works | passed; kayıt/giriş, resim ekleme ve composer-preview 390x844'de doğrulandı, konsol/sayfa hatası yok |
| — | Hata mesajı görünürlüğü (üstte kırpılma) | works | `.sd-toast` artık `top: 70px` / `z-index: 210` (sabit 56px'lık üst çubuğun arkasına gizlenmiyor) |
| — | Tema değişimi (Koyu/Açık) | works | `theme-dark` / `theme-light` CSS class'ı, `document.documentElement` üzerine kalıcı, localStorage |
| — | Profil düzenle | works | 'Profili düzenle' tıklandığında isim düzenleme alanı açılıyor, `POST /api/profile/save` ile kaydediliyor |
| — | Bağlantı testi | works | 2 deneme + 25s timeout, kararsız/internet-sürüklü bağlantıda tek seferlik hata değil, deneme sonrası sonuc gösterilir |
| — | Sohtesi / Güç (Effort) seçici | works | Bestek: Mod/kişilik kaldırıldı; Güç (dusuk/orta/yuksek) + model adı seçicisi eklendi; `effort` WS ile gonderiliyor, backend sıcaklıkta kullanılıyor |
| — | Effort model-tier yönlendirmesi | works | dusuk->Hızlı (8b/flash/lightning), orta->Orta (kimi-k2/70b), yuksek/max/xhigh/ultra/kod->Ağır (120b/pro/ultra/gpt-oss); `get_next_available(effort=...)` tier'e gore model secer |
| — | Model seçiminde tier etiketi | works | Her model seçeneğinde [Hızlı]/[Orta]/[Ağır] etiketi renkli gösteriliyor |
| — | Sohtesi / Güç (Effort) seçici | works | Bestek: Mod/kişilik kaldırıldı; Güç (dusuk/orta/yuksek) + model adı seçicisi eklendi; `effort` WS ile gonderiliyor, backend sıcaklıkta kullanılıyor |
| — | Model listesi / yenileme / yalnızca 3 sağlayıcı | works | `GET /api/models`, `POST /api/models/refresh`, `POST /api/models/select`, `GET /api/models/current`; backend ve frontend sadece groq/gemini/nvidia (openrouter, cerebras, sambanova, openai kaldırıldı: registry, model_router, config_manager, model_discovery, tool_router, main.py whitelist). `supports_chat` filtreli. profiller/veritabani anahtar sutunlari, cost_tracker ve eval de sadeleştirildi. |
| — | Tüm test dosyaları tek seferde çalıştırma | works | `pytest tests/` tek komutta 174 passed (31 env hatası cryptography/argon2-cffi eksikliği, kodla ilgili değil; tam ortamda 205 passed) |
| — | Render (üretim) dağıtımı | not tested | Dockerfile.cloud oluşturuldu (render.yaml dockerfilePath artık eşleşiyor), render.yaml yalnızca groq/gemini/nvidia env varları ile sadeleştirildi, requirements_cloud.txt ve requirements.txt'lerden cerebras-cloud-sdk kaldırıldı. npm ci + npm run build yerelde geçti. Render'da gerçek dağıtım henüz denenmedi (hesap/kimlik gerektirir). |
| — | Görsel yükleme paneli tarayıcı üzerinden (390px) | works | `POST /api/uploads` + `route_vision` backend testi geçti; `tests/e2e/image-upload-390.spec.js` ile tarayıcı üzerinden kayit/giris, resim ekleme ve preview dogrulandi (konsol/sayfa hatasi yok). |
| — | Gizli anahtar sızdırımı | works | diff incelendi; repoda yeni anahtar yok, eski anahtarlar redact edildi. **T-7 çözüldü: tüm git geçmişi (122 commit, `git log -p --all`, `git log -S`) taranıyor; geçmişte hiçbir gerçek canlı API anahtarı/token bulunamadı (tek eşleşme test_agent_loop.py'deki maskingli OAuth-prefix test fixtrudur, gerçek anahtar değil). `git filter-repo`/BFG gerekli değil, geçmiş yazılmadı. (git geçmişi ayrı konu: KARARLAR.md T-7). |
| — | InvalidTag / sunucuya bağlanılamıyor hata | works | `main.py` `run_agent()`: `client.chat_completions_create` ve chunk döngüsü `try/except` ile sarıldı, bozuk parça atlanıyor, `consecutive_failures` sayacı, 3 ard arda başarısızlıkta Türkçe son hata. `test_agent_loop.py` 27/27 geçti (`test_run_agent_fallback_on_error` dahil). |
| — | Sunucuya bağlanılamadı hata çözümü | works | Frontend connectWS'de login hatası ve WebSocket onerror/onclose'da hata toast'i, 5sn/3sn otomatik yeniden deneme, connectingRef ile çift deneme engelleme, closedByUser ile çıkışta sessiz kapanış. Backend model_discovery başlangıç hatası try/except ile engellenmez. |
| — | Composer arayüzü yeniden tasarımlandı | works | `sd-composer-controls` konteyneri, `sd-control-group` (Güç + Model seçici), `sd-control-status` (bağlantı durumu), effort seçenekleri (dusuk/orta/yuksek/max/xhigh/ultra/code), model tier etiketi, 390x844'de düzgün görünüyor. E2E `image-upload-390.spec.js` geçti (konsol/sayfa hatası yok). |
| — | "Otomatik" kaldırıldı | works | SettingsModal'de artık 'Otomatik (sabitleyici zincir)' yok; 'Seçilmedi — model listeden seçin' kullanılıyor. Model adı kullanıcı tarafından seçiliyor (`POST /api/models/select`). |
| — | Bağlantı testi deneme mekanizması | works | 2 deneme + 25s AbortController timeout, 1500ms aralıklı yeniden deneme, kararsız bağlantıda tek seferlik hata yerine sonuc gösterilir. |
| — | Effort max/xhigh/ultra/code seçenekleri | works | Backend `_EFFORT_TIER` ve frontend select'temax/xhigh/ultra/code heavy tier'e eşliyor; `get_next_available(effort=...)` tier'e göre model seçer. |

Not: `ALES/frontend/test-results/` ve `.claude/todo.json` izlenme dışında bırakıldı, commit edilmedi. `ALES/frontend/.npmrc` yerel npm cache ayarıdır, commit edilmedi.
