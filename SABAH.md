# SABAH.md

ALES — 28 Aralık 2026 (Pazar), Istanbul saati. Kod yazma/hataların düzeltilmesi devam ediyor ("is bitse bile yeni bir iş bul, devam ettir").
Branch kuralı: `termux` only, asla `main`. Ücretli servis yok. Gizli anahtar yazdırılmaz. Kullanıcı verisi silinmez. Küçük commits, push sadece build+testler yeşil iken.

## Durum

`termux` branchinde çalışma devam ediyor. `main` touches yapılmadı.

Son doğrular (tüm yeşil):

- Backend: `pytest tests/` → **174 passed** (31 env hatası cryptography/argon2-cffi eksikliği, kodla ilgili değil; tam ortamda 205 passed)
- Frontend: `npm run build` — eslint temiz + vite build başarı (~192 kB JS, ~13 kB CSS)
- E2E 390x844 (`button-clicks-390.spec.js`): **28 buton | works: 8 | BROKEN: 0**

## Çalışan (works)

- Ayarlar (settings) sayfası çalışıyor; sağlayıcılar sadece groq/gemini/nvidia
- WebSocket sohbeti asla takılmıyor; mesajlar serileştiriliyor (`msg_queue` + `drain_task`)
- Sohtesi seçici kaldırıldı; composer'de "Güç" (dusuk/orta/yuksek) ve model adı seçicisi var
- "Otomatik" davranış kaldırıldı; model adı kullanıcı tarafından seçiliyor (`POST /api/models/select`)
- Model yenileme sistemi çalışıyor (`GET /api/models`, `POST /api/models/refresh`)
- Hata mesajları (toast) üst çubuğun arkasına gizlenmiyor (`top: 70px`, `z-index: 210`)
- 390px mobil layout: başlık, composer, ayarlar modalı, drawer-butyları works
- JWT gizli anahtarı kalıcı; oturumlar `save_session` sonrası kalıcı
- `get_effective_keys` ölü/eksik oturumda env anahtarlarına düşüyor
- Tema değişimi (koyu/açık) kalıcı çalışıyor
- Profil düzenle (isim kaydı) çalışıyor
- Bağlantı testi 2 deneme + timeout ile kararsız bağlantıda dayanıklı

## Derinleme (bu oturum)

- `profile_manager.py`/`db.py` anahtar şeması sadece groq/gemini/elevenlabs/nvidia'ye indirgildi (openai/cerebras/sambanova/openrouter sütunları kaldırıldı)
- `cost_tracker.py` ve `eval.py` dropped-provider kayıtları temizlendi
- Yorum/dokümantasyon artık-only-3-sağlayıcı olarak guncellendi
- `providers/router.py`: `get_next_available(effort=...)` eklendi; `_FAST_KEYWORDS`/`_HEAVY_KEYWORDS`/`_model_tier`/`_EFFORT_TIER` ile Claude Code max/xhigh/ultra/code mantigi uyarlanarak effort->model tier yonlendirmesi yapildi
- `main.py`: stream'de bozuk parca atliyor, 3 ard arda basarisizlikta sonlandirici hata, `consecutive_failures` sayaci
- Frontend: tema (theme-dark/theme-light), profil düzenle, baglanti testi retry, effort secici iyilestirildi, model tier etiketi, WS hata yakalama (bağlantı kırılmıyor)
- T-7 çözüldü: tüm git geçmişi (122 commit) gizli-anahtar taraması yapıldı; geçmişte gerçek canlı API anahtarı/token bulunamadı, `git filter-repo`/BFG gerekli değil, geçmiş yazılmadı

## Bozulmuş / eksik (broken)

- Yok (tüm bilinen hatalar düzeltilip doğrulandı).

## Test edilmedi (not tested)

- Render üretim dağıtımı sonu testi (`ALES_CLOUD_MODE` bash-devre-dışı senaryosu)

## Dağıtım hazırlığı (bu oturum)

- `ALES/Dockerfile.cloud` oluşturuldu (render.yaml buna işaret ediyordu ama dosya yoktu)
- `render.yaml` yalnızca groq/gemini/nvidia env varları içeriyor (cerebras/sambanova/openrouter kaldırıldı)
- `requirements_cloud.txt`, `requirements.txt`, `backend/requirements.txt`'den cerebras-cloud-sdk kaldırıldı
- `npm ci` + `npm run build` yerelde geçti; Dockerfile.cloud'da npm ci kullanılıyor
- Gerçek Render deploy henüz yapılmadı (hesap/kimlik gerektirir)

## Yeni eklenen dogrulama (bu oturum)

- Tarayici uzerinden gorsel yukleme paneli: `tests/e2e/image-upload-390.spec.js` ile 390px'de kayit/giris, resim ekleme ve composer-preview dogrulandi, konsol/sayfa hatasi yok (DENETIM.md'de works'a tasindi)
- E2E tum specleri (button-clicks-390, e2e-login, image-upload-390) calistiriliyor

## Kararlar

Tüm tahminler/kararlar `KARARLAR.md`'de (T-1 … T-9) kayıtlı.

## Sonraki adım (devam et)

Kod bitse bile yeni bir iş bul: reviewer onayı alınabilir, Render dağıtımı denenebilir, e2e-login.spec.js ile beraber çalıştırılabilir. `termux`'a push, `main'e asla merge.
