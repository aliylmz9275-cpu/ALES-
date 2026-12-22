# TASARIM_DURUM.md — ALES

Oluşturulma tarihi: 2026-12-22

## 0. Bu dosyanın amacı
`TASARIM.MD` kural 1'u: her çalıştırmada önce bu dosya okunur. Bölüm 8'deki 11 aşama onay kutusu olarak burada tutulur.

## 8. Aşamalar (onay kutuları)

- [ ] 1. Tasarım sistemi: renk değişkenleri, tipografi, temel bileşenler, iki tema.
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

## Çalışma notları (bu çalıştırma — 2026-12-22)

Yapılan:
- TASARIM_DURUM.md oluşturuldu (Bölüm 8'nin 11 aşaması onay kutusu olarak yazıldı).
- Boş dosyalar silindi: `ALES/backend/security/__init__.py`, `ALES/backend/static/pdfs/.gitkeep`.
- Gereksiz günlük dosyaları silindi: `ALES/backend/@AutomationLog.txt`, `ALES/backend_run_log.txt`, `ALES/finalize_build_log.txt`.
- `test_multi_session_isolation` hatası düzeltildi: `main.py` `/status` endpoint'i, kimlik doğrulaması yapılmış bir oturum için global cwd yerine o oturumun cwd'sini döndürüyor (`decode_access_token` import'u eklendi, `Request` parametresi eklendi). Kimlik doğrulamasız durum davranışı değişmedi.

Test edildi:
- Backend: `python -m pytest tests/` → 136 passed, 0 failed (daha önce `test_multi_session_isolation` fails idi, şimdi geçiyor).
- Frontend: `npm run build` → başarıyla build edildi (`ALES/dist/`).

Test EDİLEMEDİ:
- Frontend runtime'ı (Electron / tarayıcı) ortamda çalıştırılmadığı için UI tarafı manuel olarak test edilmedi.

Sırada ne var:
- TASARIM.MD kural 2 gereği, sıradaki ilk bitmemiş aşama = Aşama 1 (Tasarım sistemi: renk değişkenleri, tipografi, temel bileşenler, iki tema).

