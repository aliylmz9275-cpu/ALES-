# SORUNLAR.md — ALES Kapsamlı Sorun Listesi ve Çözüm Takibi

Branch: `termux` (kesinlikle `main`'e dokunulmaz).
Oluşturulma: 30 Aralık 2026.

Her sorun önce kodda/testte doğrulandı, sonra tek tek düzeltilip yeni/mevcut testlerle doğrulanarak `[x]` olarak işaretlenir.

---

## P0 — Kritik Çalışma / Güvenlik / Veri Kaybı Sorunları

- [ ] **S-01: `run_agent()` otomatik sıkıştırma çökmesi, `LoopGuard` iptal yutması ve sonsuz yükleme takılması**
  - Dosyalar: `ALES/backend/main.py`, `ALES/backend/providers/tokens.py`
  - Sorunlar:
    1. `main.py:623`: `prov.default_model` çağrısı `AttributeError` fırlatır (`ProviderClient` sınıfında `.model` / `.config.default_model` var, `.default_model` yok).
    2. `main.py:631`: `context_mgr.truncate_to_fit(messages)` çağrısı `AttributeError` fırlatır (`ContextManager` metodunun adı `trim_to_fit`).
    3. `main.py:1004`: `except BaseException as e:` bloğu `asyncio.CancelledError` ve `GeneratorExit`'i yutarak `turn -= 1; continue` döngüsüne girer ve `consecutive_failures` sınırı olmadığı için deterministik hatalarda sonsuz döngüye düşer.
    4. `main.py:604-608`: `loop_guard.should_continue()` `False` döndüğünde `not used_tools` ise fonksiyon sessizce `return` eder (ne `response` ne `error` döner -> UI `thinking` noktaları sonsuza dek döner). Ayrıca `start_turn()` sonrası `_turn >= max_turns` kontrolü 15. turun çalışmasını engeller ve sağlayıcı retry'ları (`turn -= 1`) `loop_guard._turn` sayacını tüketir.

- [ ] **S-02: API anahtarı maskeleme bozulması, profil düzenlemede anahtar silinmesi ve aktif oturum senkronizasyon hatası**
  - Dosyalar: `ALES/frontend/src/App.jsx`, `ALES/backend/profile_manager.py`, `ALES/backend/main.py`
  - Sorunlar:
    1. `App.jsx` `SettingsModal`, `/api/profile/me`'den gelen maskeli anahtarları (`"gsk_1234..."` / `"***"`) input state'ine yükler; kullanıcı başka bir anahtar ekleyip "Kaydet"e bastığında maskeli değer `/api/profile/save`'e gönderilerek veritabanındaki gerçek API anahtarının üzerine `"gsk_1234..."` yazılır!
    2. `profile_manager.py:save_profile()`: `keys` boş veya kısmi gönderildiğinde (`handleSaveProfile` sadece `{ access_code, name }` gönderir) tüm anahtar sütunlarını `""` ile ezer; profil adı düzenlendiğinde kayıtlı tüm API anahtarları silinir!
    3. `main.py:/api/profile/save`: Yalnızca DB'yi günceller; aktif oturumların `_active_sessions[sid]["encrypted_keys"]` değerini güncellemediği için kullanıcı anahtar kaydettikten hemen sonra "Bağlantı testi" veya sohbette anahtarı göremez.
    4. `App.jsx`: Anahtar alanları boşken "Kaydet"e basıldığında sessizce hiçbir şey yapılmaz (kullanıcı geri bildirimi yok).

- [ ] **S-03: Yenileme sonrası 401 oturum atması, erişim kodu uzunluk uyumsuzluğu, kırık çıkış/silme ve WS reconnect yığılması**
  - Dosyalar: `ALES/frontend/src/App.jsx`
  - Sorunlar:
    1. Sayfa yenilendiğinde `App` önce `/api/profile/load` çağırıp `ales_token` doğrulamadan `authUser`'ı set eder; `useEffect([authUser])` süresi dolmuş eski `ales_token` ile `/api/memory` ve `/api/models` çağırır -> `401` -> `ales-unauthorized` olayı tetiklenir ve kullanıcı oturumu silinip giriş ekranına atılır!
    2. `LoginScreen` kayıt doğrulaması `code.length < 4` izin verirken backend `len(access_code) < 6` zorunlu kılar (400 hatası).
    3. `SettingsModal` çıkış ve profil silme işlemlerinde `ales_token` silinmez, `/api/auth/logout` çağrılmaz ve `App.logout` ölü koddur.
    4. `connectWS`: `ws.onclose` / `ws.onerror` eski `reconnectRef.current` zamanlayıcısını temizlemeden yeni zamanlayıcı kurar; `Authentication` WS hatasında `ales_token` temizlenmez.

- [ ] **S-04: Görsel (vision) sohbetinde oturum API anahtarlarının yok sayılması ve gönderilen görsel eklinin temizlenmemesi**
  - Dosyalar: `ALES/backend/main.py`, `ALES/backend/model_router.py`, `ALES/frontend/src/App.jsx`
  - Sorunlar:
    1. `main.py:run_agent` `image` verildiğinde `route_vision(vision_messages)` çağırır ama oturum anahtarlarını (`get_effective_keys(session_id)`) geçirmez; `model_router.py` yalnızca global `config.json`/env anahtarlarına bakar.
    2. `App.jsx:sendMessage()` görsel gönderdikten sonra `removeAttachment()` çağırmaz; sonraki her mesajda aynı görsel tekrar gönderilir.

- [ ] **S-05: `db.py` `sessions` tablosunda `saved_at` sütunu eksik (Postgres `save_session` hatası)**
  - Dosyalar: `ALES/backend/db.py`, `ALES/backend/session_store.py`, `ALES/backend/tests/test_db_postgres.py`
  - Sorunlar:
    `session_store.py` Postgres sorgularında `saved_at` sütununa yazar (`_pg_columns()`), ancak `db.py:SESSIONS_DDL` tablosunda `saved_at` tanımlı değildir ve mevcut tablolar için migration yoktur.

- [ ] **S-06: `POST /speak` endpoint'i tamamen bozuk (`await` senkron fonksiyon, yanlış parametre, ham `bytes` dönüşü)**
  - Dosyalar: `ALES/backend/main.py`, `ALES/backend/voice.py`
  - Sorunlar:
    `main.py:1986` senkron `voice.synthesize(text, voice_id=voice_id)` fonksiyonunu `await` ile ve geçersiz `voice_id=` parametresiyle çağırıp ham `bytes` döndürmeye çalışır (her çağrıda `TypeError` / JSON serialization hatası). Executor üzerinde çalıştırılmalı, oturumun `elevenlabs_key`'ini almalı ve `audio/mpeg` `Response` (veya temiz hata JSON'u) dönmelidir.

---

## P1 — Yüksek Öncelikli Backend / Frontend / Güvenlik Sorunları

- [ ] **S-07: Sunucu açılışında `ModelDiscovery.start()` bloklaması ve `/models` isteklerinde API anahtarı eksikliği**
  - Dosyalar: `ALES/backend/main.py`, `ALES/backend/providers/model_discovery.py`
  - Sorunlar:
    1. `_ales_startup()` içinde `await _discovery.start()` -> `refresh_all()` sıralı dış HTTP istekleriyle sunucu açılışını/healthcheck'i 45 saniyeye kadar bloklar.
    2. `_fetch_provider_models()` Groq/NVIDIA/Gemini `/models` uçlarına API anahtarı başlığı göndermediği için istekler 401/403 alır ve yalnızca 3 yedek modele düşer. Anahtar başlıkları geçirilmeli, başlangıç yenilemesi arka plan görevinde paralel yapılmalı ve `/api/models/refresh` oturum anahtarlarını kullanmalıdır.

- [ ] **S-08: CORS `127.0.0.1` adreslerini engelliyor ve bozuk WebSocket JSON'u bağlantıyı düşürüyor**
  - Dosyalar: `ALES/backend/main.py`
  - Sorunlar:
    1. Varsayılan `ALES_CORS_ORIGINS` yalnızca `localhost` içerip `127.0.0.1:5173` / `127.0.0.1:8000`'i reddeder (`OPTIONS /api/auth/register -> 400`, `e2e-login.spec.js` ve `image-upload-390.spec.js` `127.0.0.1` üzerinde başarısız olur).
    2. WebSocket alım döngüsü bozuk JSON gelince bağlantıyı tamamen kapatır.

- [ ] **S-09: Frontend eksik `permission_request` izin penceresi, araç durumu, model seçimi/sıfırlama ve `effort` sıcaklık eşlemesi**
  - Dosyalar: `ALES/frontend/src/App.jsx`, `ALES/backend/main.py`
  - Sorunlar:
    1. Backend `permission_request` gönderip 120s beklerken `App.jsx` olayı yok sayar (`break`), bu yüzden onay gerektiren bash komutları 120s donup reddedilir. Alttan açılan izin çubuğu/modalı (`Bir kez izin ver` / `Reddet`) eklenmeli.
    2. `thought` / `tool_call` / `tool_result` / `status` olayları UI'da gösterilmiyor.
    3. `selectedModel` bir kez seçilince `"Model seçin"` (`""`) durumuna geri alınamıyor; Settings'teki model listesi `cursor: pointer` olmasına rağmen tıklanamıyor; `/api/models/select` sıfırlamayı desteklemiyor ve sayfa yenilemede seçili model geri yüklenmiyor; `refreshModels` geri bildirim vermiyor.
    4. `main.py` `effort` sıcaklık tablosu `max`, `xhigh`, `ultra`, `code` değerlerini açıkça eşlemiyor.

- [ ] **S-10: Frontend tema kalıcılığı, tanımsız CSS değişkenleri, 390px composer taşması, markdown bozulması ve erişilebilirlik/ikon hataları**
  - Dosyalar: `ALES/frontend/src/App.jsx`, `ALES/frontend/src/index.css`, `ALES/frontend/src/icons.jsx`
  - Sorunlar:
    1. `SettingsModal` tema değişikliğini `localStorage('ales_theme')`'e yazmıyor ve `App` açılışta temayı uygulamıyor.
    2. `index.css` içinde `--text-muted`, `--text-3xl`, `--space-5`, `--space-6` değişkenleri tanımsız!
    3. `.sd-composer-controls` `width: 100%` almıyor ve mobilde yükselen composer `.sd-messages` alt kısmını (`padding-bottom: 90px`) kapatıyor; `sd-control-select` 390px'de daralmalı/uyumlu olmalı.
    4. Çift bağlantı noktası (`sd-status-dot` + `'● Bağlı'`).
    5. `sd-scroll-bottom` arka plan/kenarlık stili yok ve yanlış (`send`) ikonu kullanıyor; `useEffect([messages.length])` `autoScroll=false` iken bile aşağı kaydırıyor.
    6. `icons.jsx`: `send` ikonu polygon koordinatı (`2 2` yerine `22 2`), `signout` ve `mic` SVG path'leri bozuk; `arrowDown` ikonu eksik.
    7. `renderMarkdown`: `<pre><code>` bloklarının ve `snake_case` kelimelerin içindeki `*`, `_`, `#`, `\n` karakterlerini bozuyor.
    8. Çekmece menü öğeleri `<div>` (klavye/rol yok), `.sd-drawer-item-del` dokunmatik ekranda görünmez (`opacity: 0`), persona checkbox `<label>` `htmlFor` eksik, Bağlantı Testi test yapılmadan önce "API anahtarı yok" gösteriyor, `lastError` sohbet değiştirince temizlenmiyor, modal fetch'lerinde `ignored` bayrağı kontrol edilmiyor.

- [ ] **S-11: Phase 3 (`plan_mode.py`, `hooks.py`, `verification.py`, `checkpoints.py`, `tool_router.py`) hataları**
  - Dosyalar: `ALES/backend/plan_mode.py`, `ALES/backend/hooks.py`, `ALES/backend/verification.py`, `ALES/backend/checkpoints.py`, `ALES/backend/main.py`, `ALES/backend/tool_router.py`
  - Sorunlar:
    1. `main.py` plan oluşturunca `PlanStatus.EXECUTING` atıyor ve `approve_plan` / `reject_plan` işleyicisi yok; `plan_mode.py` sınır kontrolü eksik ve Groq/Gemini'de hata veren `tools=[], tool_choice="none"` gönderiyor (`import time` dosya sonunda).
    2. `hooks.py`, `verification.py` ve `checkpoints.py` arasında çift/üçlü `@hooks.post_tool` kaydı var ve `execute_tool_func=None` ile `cwd=""` geçilerek arka plan görevleri çöküyor.
    3. `tool_router.py` `task()` alt ajanı `http_client` bypass'ı olmadan `AsyncOpenAI` kuruyor; `web_search()` DuckDuckGo `result__a` bağlantılarını ayrıştırmıyor.

---

## P2 — Dağıtım, E2E Testleri, Performans ve Temizlik Sorunları

- [ ] **S-12: E2E `button-clicks-390.spec.js` testi sahte geçiş (1 BROKEN + 7 skip), eksik assertion ve güncel olmayan seçiciler**
  - Dosyalar: `ALES/frontend/tests/e2e/button-clicks-390.spec.js`
  - Sorun: `broken > 0` veya `jsErrors.length > 0` durumunda test fail etmiyor, çekmece kapatılıp tekrar açılmadığı için öğeleri atlıyor/timeout alıyor ve `label[for]` yerine `label[htmlFor]` arıyor.

- [ ] **S-13: Dağıtım dosyaları uyumsuzluğu (`render.yaml`, `requirements.txt`, `requirements_cloud.txt`, `Dockerfile`), ölü import gürültüsü, `eval.py` sabit yolu, `profile_manager` O(N) Argon2 taraması ve izlenmeyen artık dosyalar**
  - Dosyalar: `render.yaml`, `requirements.txt`, `ALES/railway/requirements_cloud.txt`, `ALES/Dockerfile`, `ALES/backend/model_router.py`, `ALES/backend/eval.py`, `ALES/backend/profile_manager.py`, `ALES/dist/`
  - Sorunlar:
    1. Kök `render.yaml` hâlâ kaldırılmış `CEREBRAS_API_KEY`, `SAMBANOVA_API_KEY`, `OPENROUTER_API_KEY` içeriyor.
    2. Kök `requirements.txt` hâlâ `cerebras-cloud-sdk>=1.14.0` içeriyor; `requirements_cloud.txt` ve `backend/requirements.txt` hiçbir yerde import edilmeyen `chromadb>=1.5.0` içeriyor.
    3. `ALES/Dockerfile` bulut ortam değişkenlerini (`ALES_CLOUD_MODE=1`, `PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1`) ve `npm install --no-audit --no-fund` ayarını içermiyor.
    4. `model_router.py` kaldırılmış `model_registry`, `adaptive_timeouts`, `self_heal`, `puter_connector` modüllerini import edip başlangıçta hata mesajı basıyor.
    5. `eval.py` sabit `/workspaces/ALES-/...` yolu kullanıyor.
    6. `profile_manager.py` her girişte/kaydetmede tablodaki tüm satırlar üzerinde Argon2id doğrulaması çalıştırıyor (O(N) 64MB hash).
    7. Frontend güncellemelerinden sonra `ALES/dist/` yeniden derlenmeli ve kök `package-lock.json`, `ALES/frontend/.npmrc`, `ALES/frontend/node_modules.bak/`, `ALES/frontend/test-results/` gibi izlenmeyen artık dosyalar temizlenmeli.
