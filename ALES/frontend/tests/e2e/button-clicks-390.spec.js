import { test, expect } from '@playwright/test'

// Kullanici arabirisindeki HER bir butonu 390x844 (cep telefonu) gostergesinde
// tiklar ve her birini WORKS / BROKEN olarak raporlar.
// Sadece tiklanabilen butonlar tiklanir; devre-disi butonlar "works (disabled)"
// olarak raporlanır, ekranda yoksa "NOT PRESENT".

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
    await tryClick('Login (fallback): ← Zaten bir kodum var', page.getByRole('button', { name: '← Zaten bir kodum var' }))
    await tryClick('Login (fallback): Giriş yap', page.getByRole('button', { name: 'Giriş yap' }))
    await waitMain()
    onMain = await page.locator('.sd-topbar').isVisible()
  }
  if (!onMain) {
    results.push({ name: 'Sonraki akis (ana ekran)', status: 'BROKEN', note: 'giris/ekan basarilarisiz, ana ekrana ulasilamadi' })
    printResults()
    return
  }

  // ---------------- Main app, 390px (sidebar collapsed) ----------------
  // Hamburger menu
  await tryClick('Topbar: menü (hamburger)', page.locator('.sd-topbar .sd-btn').first())

  // Sidebar items
  await tryClick('Sidebar: Konsol', page.getByRole('button', { name: 'Konsol' }))
  await tryClick('Sidebar: Kayıtlar', page.getByRole('button', { name: 'Kayıtlar' }))
  await tryClick('Sidebar: Arama', page.getByRole('button', { name: 'Arama' }))
  await tryClick('Sidebar: Görevler (ac)', page.getByRole('button', { name: 'Görevler' }))
  await tryClick('Sidebar: Görevler (kapa)', page.getByRole('button', { name: 'Görevler' }))
  await tryClick('Sidebar: Hesap (hesap karti ac)', page.getByRole('button', { name: 'Hesap' }))

  await tryClick('Sidebar: Ayarlar (modal ac)', page.getByRole('button', { name: 'Ayarlar' }))
  if (await page.evaluate(() => !!document.querySelector('.sd-settings-screen'))) {
    await tryClick('Settings: Sekme Sağlayıcılar', page.getByRole('button', { name: 'Sağlayıcılar' }))
    await tryClick('Settings: Sekme Modeller & modlar', page.getByRole('button', { name: /Modeller & modlar/ }))
    await tryClick('Settings: Sekme Gelişmiş', page.getByRole('button', { name: 'Gelişmiş' }))
    await tryClick('Settings: anahtar gizle/goster', page.locator('.sd-settings-provider button').last())
    await tryClick('Settings: mod Hızlı görev', page.getByRole('button', { name: /Hızlı görev/ }))
    await tryClick('Settings: mod Derin', page.getByRole('button', { name: /^Derin$/ }))
    await tryClick('Settings: mod Otomatik', page.getByRole('button', { name: /Otomatik/ }))
    await tryClick('Settings: mod Çoklu model', page.getByRole('button', { name: /Çoklu model/ }))
    await tryClick('Settings: mod Performans', page.getByRole('button', { name: /Performans/ }))
    await tryClick('Settings: mod Ağır modeller', page.getByRole('button', { name: /Ağır modeller/ }))
    await tryClick('Settings: mod Meclis', page.getByRole('button', { name: /Meclis/ }))
    await tryClick('Settings: Kaydet', page.getByRole('button', { name: 'Kaydet' }))
    await tryClick('Settings: Kapat', page.locator('.sd-settings-screen .sd-btn-ghost').first())
  }

  // Topbar Ayarlar is not a separate topbar button; settings is opened via the drawer (verified above).

  // History: every conversation item tap + every delete button
  const historyItems = page.locator('.sd-history-item')
  const itemCount = await historyItems.count()
  for (let i = 0; i < itemCount; i++) {
    await tryClick(`Geçmiş: sohbet basligi [${i}]`, historyItems.nth(i), { tap: true })
  }
  const delButtons = page.locator('.sd-history-del')
  const delCount = await delButtons.count()
  for (let i = 0; i < delCount; i++) {
    await tryClick(`Geçmiş: sil butonu [${i}]`, delButtons.nth(i))
  }

  // Composer: yaz, gonder
  await page.locator('.sd-composer-input').fill('merhaba bu bir dokunma testi')
  await tryClick('Composer: gönder (ok ikonu)', page.locator('.sd-composer-box .sd-btn-primary'))
  await page.waitForTimeout(1000)
  if (await page.locator('text=Durdur', { has: page.locator('.sd-btn-danger') }).count() > 0) {
    await tryClick('Composer: Durdur (akisten)', page.locator('.sd-btn-danger'))
  }
  await page.waitForTimeout(1500)

  // Conditionally visible buttons
  await tryClick('Topbar: gorev listesi toggle', page.getByRole('button', { name: /görev/ }))

  // Account: cikis (best effort; drawer may be closed after sidebar item taps)
  await tryClick('Sidebar: Hesap (hesap karti ac)', page.getByRole('button', { name: 'Hesap' }))
  await tryClick('Hesap: Çıkış', page.getByRole('button', { name: 'Çıkış' }))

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
