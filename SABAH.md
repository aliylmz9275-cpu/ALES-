# SABAH.md

ALES — 28 Aralık 2026 (Pazar), Istanbul saati 06:30 son teslimat.
Kod yazma durdu: 06:00 Istanbul. Bu dosya: çalışan / bozulmuş / test edilmeyen özeti.

## Durum

`termux` branch'i `origin/termux`'a pushlandı. `main` touching yapılmadı.
Son iki commit:

- `78879de` fix: `get_effective_keys` ölü/eksik oturumda (redeploy sonrası) env anahtarlarına düşüyor; `Agent error:` asla boş gönderilmiyor (tip + traceback).
- `ff41fb7` fix: giriş çubuğu 390px'de sarmalıyor (send düğmesi kırpılmıyor); "Hiçbir API anahtarı tanımlanmamış" sözcüğü; `Icon` style prop aktarımı.

## Çalışan (works)

- Frontend build: `npm run build` — eslint temiz + vite build başarı (~190 kB JS, ~12.7 kB CSS).
- `get_effective_keys`: oturum yoksa (ölü/eksik) boş `{}` dönmüyor; profil anahtarları boş başlıyor, env/provider anahtarı dolduruluyor. Bulut (Render) env anahtarları redeploy sonrası da çalışıyor. Yeni test: `test_get_effective_keys_dead_session_falls_back_to_env` — geçti.
- `test_cloud_keys.py`: 4/4 geçti.
- `test_security.py` + `test_profile.py`: 39/39 geçti.
- Depolama testleri (önceki doğrulama): `test_memory.py` 10/10, `test_projects_todos.py` 11/11, `test_schedules_notifications.py` 2/2, `test_db_postgres.py` 3/3, `test_user_isolation.py` 4/4.
- Zamanlayıcı bildirim tekrarı (dedup) düzeltildi: `schedule_id` üzerinden kontrol ediliyor, 30 saniyede bir kopi bildirim çıkmıyor.
- `get_decrypted_keys`: `RuntimeError` (`cryptography` yoksa) yakalanıyor, 500 olmuyor.
- WebSocket iptal hatası (`msg_queue` + `drain_task`) sırayı bozmuyor; ard arda gelen mesaj her biri cevap alıyor.
- JWT gizli anahtarı yeniden başlatılarda değişmiyor (AppData'da kalıcı); oturumlar `save_session` sonrası kalıcı.
- Bağlantı testi ekranı: 401'de kimlik bilgileri temizlenip giriş ekranına yönlendirme var (`authFetch` + `ales-unauthorized`).

## Bozulmuş / eksik (broken)

- Değerlendirici (reviewer) aracısı iki kez API 422/rate-limit nedeniyle tamamlanamadı; dış denyetim alınamadı. Kod değişikliği kendi tarafım tarafından incelendi (minimal, gizli anahtar sızdırımı yok).
- Otomatik testlerin tamamı çalıştırılamadı: `test_auth.py`, `test_image_vision.py`, model keşfi/LLM testleri ağa veya gerçek API anahtarına bağlı → çevrimdışı ortamda donuyor/geçemiyor. Bunlar "atlandı" veya "önceden bozuk" olarak işaretlenmedi, sadece çalıştırılamadı.
- Görsel yükleme (image upload) panelinin tam doğrulanamaması.

## Test edilmedi (not tested)

- Tüm ağa/LLM bağımlı backend testleri (`test_auth.py`, `test_image_vision.py`, `test_model_discovery.py`, vb.).
- E2E 390px mobil tarayıcı testi (Playwright) — önceki çalıştı, bu son değişiklikle yeniden çalıştırılmadı.
- Üretim (Render) dağıtımı sonu اختبارı; `ALES_CLOUD_MODE` ile bash devre dışı kalır, bu senaryo doğrulanmadı.
- `DENETIM.md` yeniden üretilemedi (eski/tavsiye edilmez).

## Kârarlar (KARARLAR.md'ye eklenenler)

Tüm tahminler KARARLAR.md'de (T-1 … T-9) kayıtlı; bu dosya ayrı bir kaynak tutulmamıştır.

## Not

Kod yazma 06:00'da durdu. Bu dosya 06:30'dan önce tamamlandı. Geriye kalan tek şey: eğer ağ erişimi Gelirse ağa/LLM testleri tekrarlanabilir ve reviewer onayı alınabilir.
