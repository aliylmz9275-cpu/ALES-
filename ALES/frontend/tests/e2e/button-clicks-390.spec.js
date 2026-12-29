import { test, expect } from '@playwright/test'

// Kullanici arabirisindeki HER bir butonu 390x844 (cep telefonu) gostergesinde
// tiklar ve her birini WORKS / BROKEN olarak raporlar.
// Mevcut ALES UI'ya guncellenmistir (drawer, settings modallari, composer).

const results = []

test.setTimeout(60000)

test('every button @ 390px: works or broken', async ({ page }) => {
  const jsErrors = []
  page.on('pageerror', e => jsErrors.push(`pageerror: ${e.message}`))
  page.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') jsErrors.push(`console:${m.type()}: ${m.text()}`) })
  page.on('dialog', d => d.accept().catch(() => {}))

  async function tryClick(name, loc, { tap = false } = {}) {
    const count = await loc.filter({ visible: true }).count()
    if (count === 0) { results.push({ name, status: 'NOT PRESENT', note: 'no matching visible element' }); return }
    const el = loc.filter({ visible: true }).first()
    let disabled = false
    try { disabled = await el.isDisabled() } catch {}
    if (disabled) { results.push({ name, status: 'works (disabled)', note: 'not clicked' }); return }
    try {
      await el.click()
      await page.waitForTimeout(250)
      results.push({ name, status: 'works', note: tap ? '' : '' })
    } catch (e) {
      results.push({ name, status: 'BROKEN', note: String(e).slice(0, 180) })
    }
  }

  async function waitMain(timeout = 15000) {
    await page.waitForFunction(() => document.querySelector('.sd-topbar') !== null, { timeout }).catch(() => {})
  }

  await page.goto('/')
  await page.waitForTimeout(1000)

  // ---------------- Login screen ----------------
  await tryClick('Login: Giriş yap (bos kod)', page.getByRole('button', { name: 'Giriş yap' }))
  await expect(page.getByText('Erişim kodunu girin.')).toBeVisible()

  await tryClick('Login: Yeni hesap oluştur', page.getByRole('button', { name: 'Yeni hesap oluştur' }))

  await page.getByPlaceholder('Erişim kodunuz...').fill('pwtest390')
  await page.getByPlaceholder('İsminiz...').fill('E2e Test')
  await tryClick('Register: Kod oluştur', page.getByRole('button', { name: 'Kod oluştur' }))
  await waitMain()
  let onMain = await page.locator('.sd-topbar').isVisible()
  if (!onMain) {
    await tryClick('Login (fallback): Zaten bir kodun var mı? Giriş yapın', page.getByRole('button', { name: 'Zaten bir kodun var mı? Giriş yapın' }))
    await tryClick('Login (fallback): Giriş yap', page.getByRole('button', { name: 'Giriş yap' }))
    await waitMain()
    onMain = await page.locator('.sd-topbar').isVisible()
  }
  if (!onMain) {
    results.push({ name: 'Sonraki akis (ana ekran)', status: 'BROKEN', note: 'giris/ekan basarilarisiz, ana ekrana ulasilamadi' })
    printResults()
    return
  }

  // ---------------- Main app, 390px ----------------
  // Topbar: menu (drawer ac), Yeni sohbet
  await tryClick('Topbar: menü (hamburger)', page.locator('.sd-topbar .sd-btn').first())

  // Drawer items
  await tryClick('Sidebar: Ayarlar (modal ac)', page.getByRole('button', { name: 'Ayarlar' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Settings: Bağlantı testi', page.getByRole('button', { name: 'Bağlantı testi' }))
    await page.waitForTimeout(3000)
    await tryClick('Settings: Yenile (modeller)', page.getByRole('button', { name: 'Yenile' }))
    await tryClick('Settings: Gelişmiş (API anahtarlari ac)', page.getByRole('button', { name: 'Gelişmiş' }))
    if (await page.locator('.sd-settings-advanced').isVisible()) {
      await tryClick('Settings: anahtar gizle/goster (Groq)', page.locator('.sd-settings-provider button').first())
    }
    await tryClick('Settings: Kaydet (API anahtarları)', page.getByRole('button', { name: 'Kaydet' }))
    await tryClick('Settings: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  await tryClick('Sidebar: Yeni sohbet', page.getByRole('button', { name: 'Yeni sohbet' }))

  await tryClick('Sidebar: Hafıza', page.getByRole('button', { name: 'Hafıza' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Memory: Bunu unutma (bos)', page.getByRole('button', { name: 'Bunu unutma' }))
    await tryClick('Memory: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  await tryClick('Sidebar: Projeler', page.getByRole('button', { name: 'Projeler' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Projects: Proje ekle (bos)', page.getByRole('button', { name: 'Proje ekle' }))
    await tryClick('Projects: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  await tryClick('Sidebar: Görevler', page.getByRole('button', { name: 'Görevler' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Todos: Ekle (bos)', page.getByRole('button', { name: 'Ekle' }))
    await tryClick('Todos: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  await tryClick('Sidebar: Zamanli gorevler', page.getByRole('button', { name: 'Zamanli gorevler' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Schedules: Ekle (bos)', page.getByRole('button', { name: 'Ekle' }))
    await tryClick('Schedules: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  await tryClick('Sidebar: Bildirimler', page.getByRole('button', { name: 'Bildirimler' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Notifications: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  // Composer: yaz, gonder
  await page.locator('.sd-composer-input').fill('merhaba bu bir dokunma testi')
  await tryClick('Composer: gönder (ok ikonu)', page.locator('.sd-composer-box .sd-btn-primary'))
  await page.waitForTimeout(1000)

  // Composer: Resim ekle (label), Konusarak yaz (mic)
  await tryClick('Composer: Resim ekle', page.locator('label[htmlFor="ales-image-input"]'))
  await tryClick('Composer: Konusarak yaz (mic)', page.locator('button[title="Konusarak yaz (tarayici destekliyorsa)"]'))

  // Account: cikis
  await tryClick('Sidebar: Hesabı Sil', page.locator('.sd-settings-item').filter({ hasText: 'Hesabı Sil' }).first())
  await tryClick('Sidebar: Çıkış', page.getByRole('button', { name: 'Çıkış' }))

  printResults()

  function printResults() {
    let works = 0, broken = 0
    console.log('\n═══ BUTON TARAMASI @ 390px (cep telefonu) ═══\n')
    for (const r of results) {
      const mark = r.status === 'BROKEN' ? 'BROKEN ' : (r.status.startsWith('works') ? 'works  ' : 'skip   ')
      if (r.status === 'BROKEN') broken++
      else if (r.status.startsWith('works')) works++
      console.log(`${mark} ${r.name}${r.note ? ' — ' + r.note : ''}`)
    }
    console.log(`\nToplam: ${results.length} buton | works: ${works} | BROKEN: ${broken}\n`)
    if (jsErrors.length) {
      console.log('JS hatalari konsolda goruldu:', jsErrors.slice(0, 10))
    }
    console.log('════════════════════════════════════════════════\n')
  }
})
