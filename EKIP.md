# EKIP.md — ALES alt aracı çalışma notları

Bu dosya alt aracılar ve koordinatör arasındaki paylaşılan not defteridir. Her agent burada kendi işini, değişikttiği dosyaları ve engelleri yazar. Bir dosya aynı anda tek agent tarafından düzenlenir.

## Durum (27 Aralık 2026, ~19:55 İstanbul)
- Branch: `termux`. `main` asla touched edilmez.
- Son commit: 3ff9a83 (Dockerfile.cloud sadece package.json kopyalıyor).
- Önceki tur: tester.md, reviewer.md agentları oluşturulup commitlendi; eslint ^9.39.0; gerçek API anahtarları repodan redact edildi.
- Backend testleri arka planda çalışıyor (pytest, sonuç bekleniyor). Frontend build yerelde geçti (eslint + vite).
- Kod durumu: 28 Aralık 06:00 İstanbul'da durur; 06:30'e kadar SABAH.md yazılır.

## Görev sırası (KARARLAR.md ile aynı)
1. Çoklu mesaj: her birine cevap (agent_task iptal kuyğu).
2. Eski girişler + "Bağlantı testi" anahtar yok (JWT_SECRET kalıcılığı, oturum kalıcılığı, env anahtarları).
3. Input bar ve ikonlar (390px).
4. Görsel yükleme ve bellek.
5. Projeler/görevler/zamanlamalar/bildirimler/modlar; 05:30'ta bozuk olanlar UI'dan gizli.

## Alt aracılar
- tester: `npm ci`, `npm run build`, tüm backend testleri, 390px e2e. (Yazı só, kod yazmaz, commit etmez.)
- reviewer: diff'yi adversarial inceleme, secret leak, fake feature kontrolü. (Yazı só.)
- chat-backend: WebSocket/sohbet, auth, profil, anahtarlar, model zinciri.
- UI: App.jsx, input bar, ikonlar, 390px layout, settings panelleri.
- memory: memory, projects, todos, schedules, notifications, upload-image.

## Kural: iki agent aynı dosyaya aynı anda girmez. En fazla 3 agent aynı anda. Push'ten önce reviewer "CLEAR TO PUSH" demeli.

## Notlar / engeller
- pytest'lerde model discovery startup'ında gerçek provider ağ çağrısı yapıyor (refresh_all). Testler ağda yavaşlayabilir / takılabilir. Bu gözlemlendi.
- npm ci sandbox'ta PRoot cache sorunu ya daabilir (önceki tur: yerelde geçti, Render'da doğrulanacak).

Son düzenleyen: Claude (koordinatör).
