# TASARIM_DURUM.md

Bu dosya TASARIM.MD Bölüm 8'deki aşamaları onay kutusu olarak takip eder (TASARIM.MD §0.6, §0.7: her çalıştırmada SADECE sıradaki ilk bitmemiş aşama yapılır).

## Aşamalar

- [x] 1. Tasarım sistemi: renk değişkenleri, tipografi, temel bileşenler, iki tema.
- [ ] 2. Giriş, ana ekran, yan menü.
- [ ] 3. Sohbet ekranı, yazı kutusu, izin penceresi.
- [ ] 4. Kişilik ve modlar.
- [ ] 5. Kalıcı veritabanı ve Hafıza ekranı.
- [ ] 6. Projeler ve yapılacaklar.
- [ ] 7. Model yönlendirici.
- [ ] 8. Görevler, zamanlama, derin araştırma.
- [ ] 9. Ses ve görsel yükleme.
- [ ] 10. Windows yerel yardımcısı (bilgisayar kontrolü).
- [ ] 11. Son rötuş: mobil test, erişilebilirlik, hata durumları.

## Geçmiş

**2026-12-24 — Aşama 1 (Tasarım Sistemi) tamamlandı**
- Ne yapıldı: `ALES/frontend/src/index.css` TASARIM.MD §3'a uygun yeniden yazıldı. Açık tema (`--canvas #FAF9F5`, `--text #1F1E1D`, `--accent #C96442`) ve koyu tema (`html.dark`); serif başlık / sans gövde; 12px köşe (`--radius`); 150-200ms animasyon (`--trans-fast`/`--trans-base`); mobil öncelikli (`@media (max-width: 768px)`, kenar boşluğu, güvenli alan `env(safe-area-inset-*)`); en az 44px dokunma hedefi (`.btn`, `.btn-icon`, `.sd-composer-input`, suggestion kartları); iki tema, gölge, konsol/komut satırı stilleri.
- Ne test edildi: `npm run build` başarılı (dist üretiliyor, hata yok).
- Ne test EDİLEMEDİ: Playwright 390px mobil testi — ortam (Termux/arm64 PRoot-Distro) chromium headless shell'i çalıştıramıyor (`libnspr4.so` gibi sistem kütüphanesi eksik). Bu bir ortam sınırıdır, uygulama hatası değil. Mobil CSS kuralları (44px hedef, tek-sütunlu grid, safe-area) kod üzerinden doğrulandı.
- Sıradaki: Aşama 2 (Giriş, ana ekran, yan menü) — `App.jsx`'teki login/ana ekran/yan menü bölümlerinin mobil ve iki-tema uyumuna göz atılacak.
