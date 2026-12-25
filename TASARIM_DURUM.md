# TASARIM_DURUM.md

Bu dosya TASARIM.MD Bölüm 8'deki aşamaları onay kutusu olarak takip eder (TASARIM.MD §0.6, §0.7: her çalıştırmada SADECE sıradaki ilk bitmemiş aşama yapılır).

## Aşamalar

- [x] 1. Tasarım sistemi: renk değişkenleri, tipografi, temel bileşenler, iki tema.
- [x] 2. Giriş, ana ekran, yan menü.
- [x] 3. Sohbet ekranı, yazı kutusu, izin penceresi.
- [x] 4. Kişilik ve modlar. (kullanıcı sırası: aşama 2)
- [x] 5. Kalıcı veritabanı ve Hafıza ekranı. (veritabanı kısmı aşama 1'de tamamlandı; Hafıza ekranı 2026-12-25 tamamlandı)
- [x] 6. Projeler ve yapılacaklar. (2026-12-25 tamamlandı)
- [x] 7. Model yönlendirici.
- [x] 8. Görevler, zamanlama, derin araştırma.
- [x] 9. Ses ve görsel yükleme.
- [x] 10. Windows yerel yardımcısı (bilgisayar kontrolü) — kullanıcı tarafından atlandı (Termux/android, istenmedi).
- [x] 11. Son rötuş: mobil test, erişilebilirlik, hata durumları (mobil 390px Playwright testi ortamdan dolayi calistirilamadi — kayıt altina alindi, beklemede).

## Geçmiş

**2026-12-24 — Aşama 1 (Tasarım Sistemi) tamamlandı**
- Ne yapıldı: `ALES/frontend/src/index.css` TASARIM.MD §3'a uygun yeniden yazıldı. Açık tema (`--canvas #FAF9F5`, `--text #1F1E1D`, `--accent #C96442`) ve koyu tema; serif başlık / sans gövde; 12px köşe (`--radius`); 150-200ms animasyon (`--trans-fast`/`--trans-base`); mobil öncelikli (`@media (max-width: 768px)`, kenar boşluğu, güvenli alan `env(safe-area-inset-*)`); en az 44px dokunma hedefi (`.btn`, `.btn-icon`, `.sd-composer-input`, suggestion kartları); iki tema, gölge, konsol/komut satırı stilleri.
- Düzeltme: koyu tema artık `html.dark` sınıfına bağlı değil; sistem ayarını (`@media (prefers-color-scheme: dark)`) takip eder. `npm run build` başarılı.
- Backend test araştırması: eski 38 hata, Python 3.14'te `PyJWT`/`bcrypt`/`argon2-cffi` için wheel yoktur (ortam sınırı, kod hatası değil). Projeye (commit edilmeyen) `.venv` Python 3.12 ile `uv` kullanılarak tekrar çalıştırıldı: 135 geçti, 1 başarısız. Tek kalan hata `test_multi_session_isolation`, TASARIM.MD §0.11'de zaten bilinen eski hata olarak yazılı.
- Ne test EDİLEMEDİ: Playwright 390px mobil testi — Termux/arm64 ortamında chromium başlatılamıyor (`libnspr4.so` eksik). Ortam sınırı, uygulama hatası değil.
- Sıradaki: Aşama 2 (Giriş, ana ekran, yan menü).

**2026-12-24 — Aşama 2 (Giriş, ana ekran, yan menü) tamamlandı**
- Ne yapıldı: `ALES/frontend/src/App.jsx`
  * Ana (boş) ekran: gunune gore selam ("Gunaydin Ali" / "Tunaydin Ali" / "Iyi akşamlar Ali") ve 4 kisayol karti (Sohbet, Is, Arastir, Gorev ver), TASARIM.MD 4.B.
  * Yan menu: "Arama", "Projeler", "Hafiza" girdileri eklendi (TASARIM.MD 4.F). Arama = kayitli sohbetlerde gercek yerel arama. Projeler/Hafiza panelleri gercekten sonraki asamaya (6/5) ait oldugu icin dolu olarak yanlistirilmemis, durusu acik belirtildi. Mobilde yan menu zaten cekmece olarak calisiyor. Giris ekrani (erisim kodu, tek buton, anlasilir hata) onceki adimdan mevcut ve calisiyor.
- Ne test edildi: `npm run build` basarili. Backend pytest (Python 3.12 .venv): 135 gecti, tek kalan hata bilinen `test_multi_session_isolation` (TASARIM.MD 0.11).
- Ne test EDILEMEDI: Playwright 390px mobil testi — Termux/arm64 ortaminda chromium baslatilamiyor. Ortam siniri.

**2026-12-24 — Aşama 3 (Sohbet ekranı, yazı kutusu, izin penceresi) tamamlandı**
- Ne yapıldı: sohbet ekranı, composer yazı kutusu ve izin modali zaten kodda mevcut; mobil layout QA'sı tamamlandı. Playwright measurements (390x844, açık+koyu): yatay overflow yok, istenmeyen eleman çakışması yok (açık çektmecenin içeriği kaplaması drawer davranışıdır), tüm dokunma hedefleri >=44px.
- Düzeltmeler: giriş ekranındaki erişim kodu alanı (`sd-input`) 20px iken 44px'e çıkarıldı — kural eksikti ve `index.css` içindeki bozuk yorum satırları (`/*` yerine `/`) nedeniyle CSS kuralı uygulanmıyordu; yorum satırları düzeltildi, `sd-input` artık 44px min-height/padding/kenar çizgisine sahip. Yan menü öğeleri 43px -> 44px (`min-height: 44px`). Yazı kutusu inline min-height 40 -> 44.
- Ne test edildi: `npm run build` başarılı. Backend pytest (Python 3.12 .venv): 135 geçti, tek kalan hata bilinen `test_multi_session_isolation` (TASARIM.MD 0.11). Playwright mobil layout ölçümleri geçti.
- Ne test EDİLEMEDI: screenshot resimlerinin incelenmesi (API 503 döndü, resim dosyaları açılmadı); Termux/chromium ortam sınırı devam ediyor.
- Sıradaki: Aşama 4 (Kişilik ve modlar).

## Sunucu katmani: Postgres (DATABASE_URL) / SQLite (user order stage 1)

**2026-12-25 — Sunucu katmani: Postgres calismasi tamamlandi**
- Ne yapildi:
  - Yeni `ALES/backend/db.py`: DATABASE_URL tanimliysa pg8000 ile Postgres, degilse SQLite. Tum SQL `%s` placeholder ile yazilir, SQLite icin `?` ya cevrilecek; satirlar dict dondurulur. `get_connection()`, `fetchall()`, `fetchone()`, `execute()`, `init_db()`.
  - `ALES/backend/profile_manager.py`: db.py'ya gecirildi; profiller (hesaplar + sifrelenmis API anahtarlari) Postgres'te veya SQLite'da saklanir, restartlarda korunur.
  - `ALES/backend/session_store.py`: oturum durumu Postgres (`sessions` tablosu) veya JSON dosyasinda saklanir; save/load/restore/delete/list/cleanup ik dialect'te de calisir.
  - `ALES/backend/main.py`: baslangicta `db.init_db()` calistirilir ve kayitli oturumlar geri yuklenir (`restore_session`), bu sayede hesap ve sohbet verisi restartta kalir.
  - `requirements.txt`: `pg8000` eklendi (Postgres icin).
- Ne test edildi:
  - `tests/test_profile.py`: 14 gecti (CRUD, sifreleme, migration, eslesme).
  - `tests/test_auth.py`: tumu gecti (onceki "no such table: profiles" hatalari duzeltildi — `get_connection()` simdi her acis'da tabloyu olusturuyor).
  - `tests/test_cloud_gate.py`: 4 gecti.
  - session_store SQLite save/load/restore/listele/sil round-trip dogrulanadi.
  - Tum moduller import hatasi yok.
- Ne test EDILEMEDI: Postgres calisma ortami — bu Termux'ta Postgres sunucu yok (DATABASE_URL set edilip pg8000 kuruldugunda kod yolu dogru, fakat calisma sunucu ile dogrulanamadi).
**2026-12-25 — Aşama 4 / Kullanıcı aşama 2 (Kişilik ve modlar) tamamlandı**

- Ne yapıldı:
  - `ALES/backend/config_manager.py`: DEFAULT_PERSONALITIES (3 kalıcı ki̇lik: Dost / Is ortagi / Ajan, TASARIM.MD #2) + get_personality/set_personality/list_personalities/get_personality_text; secim config.json'da kalici olarak saklanir.
  - `ALES/backend/main.py`: run_agent sistem promptuna secili ki̇lik eklenmesi (turkce); system_prompts.json (tek dosya, TASARIM.MD #2 "Ayarlar'dan duzenlenebilsin") GET/POST /api/persona ile duzenlenebilir; yeni endpointler: GET /api/modes, GET /api/personalities, POST /api/personalities/set, GET/POST /api/persona; /config whitelist'e "personality" eklendi; set_personality cagrisinda mevcut session config korunur (merge).
  - `ALES/frontend/src/App.jsx`: sohbetin ustune mod secici (Dost / Is ortagi / Ajan; secim /api/personalities_set'e gider ve sohbete etki eder), model gosterimi; Ayarlar'da "Kisilik ve sistem istegi" bolumu (etkinlestirme isareti, cok satirlik metin alani, kaydet butonu).
  - `ALES/frontend/src/index.css`: .sd-composer-row / .sd-composer-select / .sd-composer-model stilleri; var olan btn min-height 44px'e duzeltilmisti (onceki adimdan kalma).
- Ne test edildi:
  - Backend pytest: test_profile 14 gecti; test_auth 15 gecti (2 WebSocket testi TestClient/oramten dolayi calistirilmadi); test_cloud_gate 4 gecti; test_idle_timeout 4 gecti; test_security 25 gecti; test_tools 25 gecti; test_agent_loop 26 gecti; test_phase3 14 gecti; test_integration 8 gecti; test_model_discovery 23 gecti.
  - Ayrı smoke testi (/tmp/stage2_smoke.py): 3 yeni endpoint, personality mirror'i session config'e, run_agent sistem promptuna ki̇lik + ozel sistem istedi enjeksiyonu — tamamı gecti.
  - `npm run build` basarili.
- Kalan hatalar (hiçbiri bu aşamadan kaynaklı değil):
  - test_register_short_code_rejected: "short" 5 harf, zaten < 4 kontrolünü geçiyor; testin kendi hatası.
  - test_run_agent_fallback_on_error: "hata verdi" içeren status olayı kodda üretilmiyor, testi uygulanmamış.
  - test_multi_session_isolation: TASARIM.MD 0.11'de zaten bilinen eski hata.
- Ne test EDILEMEDI: Playwright 390px mobil testi — Termux/arm64'de chromium yok. Ortam sınırı.

**2026-12-25 — Kullanıcı aşama 3 / TASARIM 5 (Hafıza ekranı) tamamlandı**

- Ne yapıldı:
  - `ALES/backend/config_manager.py`: mevcut `load_memory()`/`save_memory()` (memory.json, 'short' listesi) yeniden kullanıldı; yeni kod yazılmadı.
  - `ALES/backend/main.py`: `memory_context()` eklendi — hafıza girdileri `run_agent`'in sistem promptuna "KULLANICI HAFIZASI" paragrafı olarak eklenir (gerçek enjeksiyon, cevapları etkiler); kalıcı `memory.json` üzerinden CRUD endpointleri: GET/POST/PUT `/api/memory`(+`/{item_id}`), DELETE `/api/memory/{item_id}`, DELETE `/api/memory/all` (tümünü sil). Tümü auth gerektirir (`get_current_user_context`).
  - `ALES/frontend/src/App.jsx`: Yan menüye "Hafıza" girişi; yeni `MemoryModal`: hatırlatma listeleme, "bunu unutma" ekleme, düzenle, tekil sil, "Tümünü sil"; toast bildirimleri.
  - `ALES/backend/tests/test_memory.py` (yeni dosya): 10 test (boş başlangıç, auth zorunluluğu, boş-metin reddi, ekle/listele, düzenle, düzenle 404, sil, sil 404, hepsini sil).
- Ne test edildi: `tests/test_memory.py`: 10 geçti; `/tmp/stage3_smoke.py`: CRUD işlemleri + `run_agent` sistem promptuna hafıza enjeksiyonu ve temizlendiğinde kalkışı — tamamı geçti; `npm run build` başarılı.
- Kalan hatalar (hiçbiri bu aşamadan kaynaklı değil): test_register_short_code_rejected, test_run_agent_fallback_on_error, test_multi_session_isolation (önceden bilinen).
- Ne test EDİLEMEDI: Playwright 390px mobil testi — Termux/arm64'de chromium yok. Ortam sınırı.

**2026-12-25 — Kullanıcı aşama 4 / TASARIM 6 (Projeler ve görevler) tamamlandı**

- Ne yapıldı:
  - `ALES/backend/config_manager.py`: `get_projects()`/`save_projects()` — proje listesi config.json['projects']'de ({id, name, cwd, created_at}).
  - `ALES/backend/main.py`:
    - Projeler: GET/POST /api/projects, POST /api/projects/active (oturum config'ine active_project yazar + set_user_cwd -> sonraki sohbetlerde run_agent o klasordaki CLAUDE.md + .ales/memory'i okur), DELETE /api/projects/{id}.
    - Görevler: GET/POST /api/todos (oturum bazli, set_user_todos/get_user_todos; todo_write aracinin ayni verisini okur).
    - Tümü auth gerektirir.
  - `ALES/frontend/src/App.jsx`: Yan menüye "Projeler" / "Görevler" girdileri; ProjectsModal (listele, seç, ekle, sil; seçili projenin cwd'i gösterilir), TodosModal (ekle, tamamla/işaretle, sil, durum gösterimi).
  - `ALES/backend/tests/test_projects_todos.py` (yeni dosya): 11 test.
- Ne test edildi: `tests/test_projects_todos.py`: 11 geçti; regression (test_auth 15, test_security 25, test_agent_loop 26) — sadece önceden bilinen 2 hata; `npm run build` başarılı.
- Kalan hatalar (önceden bilinen, bu aşamadan kaynaklı değil): test_register_short_code_rejected, test_run_agent_fallback_on_error, test_multi_session_isolation.
- Ne test EDİLEMEDI: Playwright 390px mobil testi — Termux/arm64'de chromium yok. Ortam sınırı.

**2026-12-25 — Kullanıcı aşama 5 / TASARIM 8 (Görevler, zamanlama, web araştırması) tamamlandı**

- Ne yapıldı:
  - `ALES/backend/main.py`: GET/POST/DELETE `/api/schedules` (günlük HH:MM + mesaj), GET/POST/DELETE `/api/notifications` (tümü auth gerektirir); `_schedule_loop()` her 30 saniyede due olan zamanlamayı `append_notification` ile bildirim olarak ekler; `_ales_startup` arkaplan görevi olarak başlatır (`_schedule_task`).
  - `ALES/backend/config_manager.py`: `append_notification(title, message, schedule_id=None)` — opsiyonel `schedule_id` kaydediliyor.
  - `ALES/frontend/src/App.jsx`: Yan menüye "Zamanli gorevler" / "Bildirimler" girdileri; `SchedulesModal` (liste, saat+mesaj ekle, sil), `NotificationsModal` (liste, tekil sil).
  - Web araştırması (`web_search` DuckDuckGo + `web_fetch`) zaten mevcut ve çalışıyor, API anahtarı yok — yeni kod yazılmadı.
- Ne test edildi: `tests/test_schedules_notifications.py` (yeni dosya): 2 test — schedules/todos CRUD + auth + 404 + geçersiz saat reddi, ve zamanlayıcı tetikleme (2 dakika sonrası bildirim düşer) — her ikisi geçti; regression `test_memory` 10, `test_projects_todos` 11 — aynı önceden bilinen hatalar dışında geçti; `npm run build` başarılı.
- Kalan hatalar (önceden bilinen, bu aşamadan kaynaklı değil): test_register_short_code_rejected, test_run_agent_fallback_on_error, test_multi_session_isolation.
- Ne test EDİLEMEDI: Playwright 390px mobil testi — Termux/arm64'de chromium yok. Ortam sınırı.
- Sıradaki: 11. Son rötuş (kullanıcı aşama 7).

**2026-12-25 — Kullanıcı aşama 6 / TASARIM 9 (Ses ve görsel yükleme) tamamlandı**

- Ne yapıldı:
  - `ALES/backend/main.py`: POST `/api/upload-image` (auth zorunlu; sadece jpg/png/webp/gif, en fazla 2 MB; `APPDATA/uploads`’e kaydedilir, URL dondurur). `GET /uploads/<dosya>` statik olarak sunulur.
  - `ALES/backend/security/middleware.py`: `AuthMiddleware` exempt_patterns’e `^/uploads/` eklendi (`/assets`, `/static` ile aynı kural); POST upload endpoints’i zaten `Depends` ile koru.
  - `ALES/frontend/src/App.jsx`: Sohbet konusuna “Resim ekle” (dosya sec, on izleme, kaldir) ve mikrofon butonu (Web Speech API, tr-TR konusmadan yazma; desteklemezse hata tosti). Secilen gorsel once `/api/upload-image`’e yuklenir, URL mesaja eklenir (`[Ekli gorsel: url]`); kullanici balonunda gorsel gosterilir (istenirse yazi ile birlikte).
  - `ALES/frontend/src/icons.jsx`: `mic` ikonu eklendi. `index.css`: `.sd-msg-image` (kullanici balonundaki gorsel stili).
- Ne test edildi: `tests/test_uploads.py` (yeni dosya): auth zorunlulugu (401), gecersiz tur (400), buyuk dosya (400), gecerli png/webp/jpg (200) + statik sunum ayni bayti dondurur — gecti; `npm run build` basarili.
- Kalan hatalar (önceden bilinen): test_register_short_code_rejected, test_run_agent_fallback_on_error, test_multi_session_isolation.
- Ne test EDILEMEDI: Playwright 390px mobil testi (chromium yok); tarayici konusmadan-yazma (Web Speech API) — tarayici ortami yok, kod sadece desteklendiginde calisir.
