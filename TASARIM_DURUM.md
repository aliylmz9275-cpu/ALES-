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
- Ne yapıldı: `ALES/frontend/src/index.css` TASARIM.MD §3'a uygun yeniden yazıldı. Açık tema (`--canvas #FAF9F5`, `--text #1F1E1D`, `--accent #C96442`) ve koyu tema; serif başlık / sans gövde; 12px köşe (`--radius`); 150-200ms animasyon (`--trans-fast`/`--trans-base`); mobil öncelikli (`@media (max-width: 768px)`, kenar boşluğu, güvenli alan `env(safe-area-inset-*)`); en az 44px dokunma hedefi (`.btn`, `.btn-icon`, `.sd-composer-input`, suggestion kartları); iki tema, gölge, konsol/komut satırı stilleri.
- Düzeltme: koyu tema artık `html.dark` sınıfına bağlı değil; sistem ayarını (`@media (prefers-color-scheme: dark)`) takip eder. `npm run build` başarılı.
- Backend test araştırması: eski 38 hata, Python 3.14'te `PyJWT`/`bcrypt`/`argon2-cffi` için wheel yoktur (ortam sınırı, kod hatası değil). Projeye (commit edilmeyen) `.venv` Python 3.12 ile `uv` kullanılarak tekrar çalıştırıldı: 135 geçti, 1 başarısız. Tek kalan hata `test_multi_session_isolation`, TASARIM.MD §0.11'de zaten bilinen eski hata olarak yazılı.
- Ne test EDİLEMEDİ: Playwright 390px mobil testi — Termux/arm64 ortamında chromium başlatılamıyor (`libnspr4.so` eksik). Ortam sınırı, uygulama hatası değil.
- Sıradaki: Aşama 2 (Giriş, ana ekran, yan menü).
