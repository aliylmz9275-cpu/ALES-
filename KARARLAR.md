# KARARLAR.md — ALES karar notu (tahminler)

Bu dosya, kullanıcının açıkça istemediği ama benim (Claude) ufak ayrıcalıklarıyla **tahmin ettiğim** her şeyi içerir. Kullanıcı onayladığında veya değiştirdiğinde burası güncellenir. Kaynak: 28 Aralık 2026 06:30 ISTANBUL tarihli uçtalimat bloğu.

## Ürün (tahmin)
- Kullanıcı isteği: "sakin, basit, Claude tarzı bir mobil asistan; Türkçe; arkadaş ve iş ortajı kişiliği".
- Bu zaten kodda var: `config_manager.py` `DEFAULT_PERSONALITIES` (dost / is_ortagi / ajan) ve modlar (task, cheat, auto, multi, performance, heavy, council, big_ales). Yeni kişilik/mod **ekmeme**; mevcut olanları düzelt.
- "Mobil" = 390px genişlikte kullanılabilir olmalı (e2e testinde 390px tıklamaları). Frontend zaten tek sayfa (App.jsx) ve drawer/ayarlar yapısı var; sadece dar ekranda kusurları düzelt.

## Zaman çizelgesi (kesin)
- Kod yazma durur: 28 Aralık 2026, 06:00 İstanbul (03:00 UTC).
- Son teslim: 06:30 İstanbul. O sıraya kadar SABAH.md yazılır (Türkçe: works / broken / not tested).
- Bugün: Pazar 27 Aralık 2026, ~19:50 İstanbul. Kalan süre ~10 saat.

## Çalışma sırası (kesin, sırasıyla)
1. Birden fazla mesaj ardı ardına gönderildiğinde her biri cevap alsın.
2. Yeniden dağıtımdan sonra eski girişler (login) çalışsın; "Bağlantı testi" "API anahtarı yok" demesin.
3. Giriş çubuğu (input bar) ve ikonlar çalışsın.
4. Görsel yükleme ve bellek (memory) çalışsın.
5. Projeler, görevler (tasks), zamanlamalar (schedules), bildirimler (notifications), modlar. 05:30 tarihinden önce hala bozuk olanlar UI'dan gizlensin.

## Ekip yapısı (kesin)
- Alt aracılar (subagents) `.claude/agents/` altında: chat/backend, UI, memory/projects/tasks/schedules, tester, reviewer.
- tester.md ve reviewer.md zaten var ve commitlendi. Eksik olanlar: chat-backend, ui, memory — oluşturuldu (bu dosya: KARARLAR.md ile aynı commit'te).
- Paylaşılan notlar: `EKIP.md`. Ben koordine ederim; iki agent aynı anda aynı dosyaya dokunmaz; aynı anda en fazla 3 agent çalışır.
- Her push'e önce reviewer kontrolü. Commitler küçük. Sadece `termux` branch'i, `main` asla.

## Kurallar (kesin)
- Her hata önce yeniden üretilir (reproduce), sonra düzeltilir.
- Gerçek mesajlarla ve 390px tıklamarla test edilir.
- 429/503 geldiğinde bekle ve tekrar dene.
- Ödenmiş servis yok; asla secret yazdırmak, asla kullanıcı verisini silmek.
- Push evveli: build ve testler geçmeli.

## TAHMINLER (doğrulanmamış — onay/change bekliyor)

### T-1: "Birden fazla mesaj ardı ardına her biri cevap almaz" nedeni
**Tahmin:** Backend WebSocket handler'da (`main.py` ca. satır 1045-1058) yeni bir chat mesajı geldiğinde çalışan `agent_task` iptal ediliyor (`conn_state.agent_task.cancel()`). Kullanıcı cevap gelmeden ikinci mesaj atarsa, ilk mesajın cevabı iptal olur ve kullanıcı "tek seferde tek mesaj" izlenimi alır.
**Karar:** Kuyrukla düzelt: agent çalışıyorsa gelen mesajı sıraya al; mevcut bittikten sonra sıradaki çalışsın; her mesaja kendi cevabı (`response` events) gitsin. İptal sadece kullanıcının "durdur" düğmesiyle veya yeni mesajın *öncekinin yerine geçmesini istediği* durumlarda olsun — bu karar henüz açık değil; varsayılan "hiçbir mesajın cevabı kaybolmasın".

### T-2: "Eski girişler yeniden dağıtımdan sonra çalışmaz" nedeni
**Tahmin 1:** `JWT_SECRET_KEY = os.getenv("ALES_JWT_SECRET", secrets.token_urlsafe(32))` — her restart'ta yeni rastgele secret üretildiği için eski JWT'ler geçersiz olur (401).
**Tahmin 2:** Oturumlar (`_active_sessions`, `_session_data`) bellekte; restart'ta silinir.
**Tahmin 3:** Render bedava katmanında disk her restart'ta sıfırlanıyor; SQLite profil veritabanı kaybolur, sadece `ALES_ACCESS_KEY` ortam değişkeni kalır. Bu kodla gelen "sentetik profil"in anahtarı yoktur (`keys: {}`), dolayısıyla tekrar giriş yapıp "Bağlantı testi" bastığında "Hiçbir API anahtarı tanımlanmamış" çıkar.
**Karar:** 
- `ALES_JWT_SECRET` yoksa üret ama AppData'da kalıcı tut (`ales_jwt_secret`), böylece normal restart'larda eski token'lar geçerli kalır. (Render tam reset'inde sıfırlanır — bu accepted; o durumda kullanıcı yeniden giriş yapar.)
- Oturumları SQLite'a kalıcılaştır (`session_store` zaten `list_persisted_sessions`/`restore_session` ile çalışıyor gibi; `save_session` çağrıldığına emin ol).
- "Bağlantı testi" boş anahtar listesiyle karşılaşınca şu anki görünüm: "Hiçbir API anahtarı tanımlanmamış..." — bu doğrudur ama kullanıcıyı durduruyor. Davranış: test sonucu boşsa mesajı "API anahtarı yok, ayarlardan ekleyin" olarak TUT, ama test butonunu devre dışı bırakma.

### T-3: "Bağlantı testi API anahtarı yok" ikinci boyutu
**Tahmin:** `test_all_connections` sadece *kullanıcının kaydettiği* anahtarları dener (`get_effective_keys`). Environment üzerinden gelen Render anahtarları (`get_provider_keys()`) eksik anahtarları dolduruyor ama kullanıcı giriş yaptıktan sonra oturum anahtarları boşsa ve env yoksa sonuç `[]` olur → "anahtar yok" mesajı.
**Karar:** Davranış zaten doğru (anahtar gerçekten yoksa "yok" demesi doğru). Doğrulanacak şey: env anahtarları (GROQ_API_KEY vb.).Render panelinde girilip girilmediği ve `get_effective_keys` ile test-connection'u_dotarıyor mu._ Senaryo testi ile doğrulanır.

### T-4: "Input bar ve ikonlar" neyi kapsar
**Tahmin:** Frontend `App.jsx` altındaki mesaj giriş çubuğu (`sendMessage`, Enter tuşu, dosya/görsel yükleme düğmesi) ve `Icon` bileşeni. 390px'de input bar'ı kırpılabilir veya gönderme düğmesi erişilmez olabilir; ikonlar (eye, eyeoff, close, send) eksik/bozuk olabilir.
**Karar:** 390px genişlikte input bar + gönderme düğmesi + tüm ikonların görünür ve tıklanabilir olmasını sağla. CSS media query veya mevcut layout'ı dar ekran için sadeleştir. Hangi ikon eksik olduğu net değil → App.jsx ve Icon component'i incelenip eksikler tamamlanır.

### T-5: "Görsel yükleme ve bellek" durumu
**Tahmin:** `/api/upload-image` endpoint'i var (`main.py:1438`); `run_agent` image parametresini alır; `route_vision` çoktanlama (`image_url` kısmı base64 data URL). `test_image_vision` testi bununla ilgili ve şu anda (kullanıcıya göre) 10 bozuk testten biri. Bellek: `config_manager.load_memory/save_memory` → db.user_store 'memory'.
**Karar:** test_image_vision ve ilgili 10 testi düzelt (hiçbirini "pre-existing" diye atla etme). Görsel yükleme akışı: frontend dosya seçimi → `/uploads/<dosya>` → base64 data URL → `route_vision`.

### T-6: "Projeler, görevler, zamanlamalar, bildirimler, modlar"
**Tahmin:** Backend endpoint'leri zaten var (`/api/projects`, `/api/todos`, `/api/schedules`, `/api/notifications`, `/api/modes`). Bozuk olanlar UI'da görünmemeli (05:30'ı geçen her bozukluk gizlensin). Frontend'de mod selector, todo, schedule, notification panelleri App.jsx'te var ama eksik/bozuk kısımlar olabilir.
**Karar:** Her birini test et; çalışmayanı 05:30 itibarıyla UI'dan kaldır (settings/mod seçicisi ve ilgili panellerden). Silme, sadece gizle.

### T-7: Eski API anahtarları git geçmişinde hâlâ var

**Durum: ÇÖZÜLDÜ (bu oturum).** Tüm git geçmişi (122 commit, `git log -p --all`, `git log -S`) ve çalışma ağacı (226 takip edilen metin dosyası) taranıyor; hiçbir gerçek canlı API anahtarı, şifre, token veya özel anahtar bulunamadı. Tek eşleşme `ALES/backend/tests/test_agent_loop.py`'deki test fixtrudur: `cfg["gemini_key"] = "ya29.a0AfH6SMC..."` — maskingli, "OAuth token prefix" yorumlu ve `credential_problems()` doğrulayıcısının OAuth jetonunu Gemini anahtarı olarak reddettiğini test eden amaçlı bir örnek. Gerçek anahtar yok. `git filter-repo`/BFG gerekli değil, geçmiş yeniden yazılmayacak. Repoda yeni anahtar yok.

Önceki tahmin (3d625ba, "[REDACTED — revoked]") geçersiz sayılır: tarama buna işaret etmedi.

### T-8: Bash tool ve /proc environ sızdırması
**Tahmin:** `tool_router.py`'deki `bash()` zaten `ALES_CLOUD_MODE` tarafından engelleniyor (önceki tur). Kullanıcının bildirdiği sızdırma daha önce düzeltildi; doğrulanacak (test_bash_env_leak.py).

### T-9: Frontend build / Render
**Tahmin:** `eslint ^9.39.0` + `package-lock.json` (arm64'den gelen) Render x64 build'ını bozuyordu; `Dockerfile.cloud` sadece `package.json` kopyalıyor (commit 3ff9a83). Yerelde `npm ci` + `npm run build` geçti (eslint temiz, vite build başarılı: 189.89 kB JS, 12.67 kB CSS). Render'da tekrar denenmeli.

## Dosyalarla ilgili notlar
- `DENETIM.md`: Türkçe works/broken/not tested tablosu; son durum yansıtılamadıysa 06:00'da güncellenir.
- `CLAUDE_CONTEXT.md`: redact edildi; gerçek anahtar yok.
- `PHASE4_REPORT.md/.json`, `phase4_report.py`: redact edildi; geçmişteki gerçek anahtarlar git'de hâlâ var (bkz. T-7).

Imza: Claude (Koordinatör), 27 Aralık 2026.
