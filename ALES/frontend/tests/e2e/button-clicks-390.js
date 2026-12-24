import { chromium } from 'playwright'

// Kullanici arabirisindeki HER butonu 390x844 (cep telefonu) gostergesinde
// tiklar ve her birini WORKS / BROKEN / NOT PRESENT olarak raporlar.
// Devre-disi butonlar tiklanmaz ve "works (disabled)" olarak raporlanir.
// Ekranda yoksa "NOT PRESENT".

const results = []

async function tryClick(page, name, loc) {
  const count = await loc.count().catch(() => 0)
  if (count === 0) { results.push({ name, status: 'NOT PRESENT', note: 'no matching element' }); return }
  const el = loc.first()
  let disabled = false
  try { disabled = await el.isDisabled().catch(() => false) } catch {}
  if (disabled) { results.push({ name, status: 'works (disabled)', note: 'not clicked' }); return }
  for (let attempt = 0; attempt < 2; attempt++) {
    try {
      await el.click({ force: true })
      await page.waitForTimeout(200)
      results.push({ name, status: 'works', note: '' })
      return
    } catch (e) {
      if (attempt === 0) await page.waitForTimeout(500)
    }
  }
  results.push({ name, status: 'BROKEN', note: 'click failed after 2 attempts' })
}

async function waitMain(page) {
  await page.waitForFunction(() => document.querySelector('.sd-topbar') !== null, { timeout: 10000 }).catch(() => {})
}

async function modalClosed(page) {
  await page.waitForFunction(() => document.querySelector('.sd-modal') === null, { timeout: 6000 }).catch(() => {})
  await page.waitForTimeout(250)
}

async function sidebarCollapsed(page) {
  return (await page.locator('.sd-sidebar.collapsed').count()) > 0
}

async function openSidebar(page) {
  await modalClosed(page)
  if (await sidebarCollapsed(page)) {
    await tryClick(page, 'Topbar: menü (ac)', page.locator('.sd-topbar-left .sd-btn').first())
    await page.waitForTimeout(250)
  }
}

function printResults() {
  let works = 0, broken = 0
  console.log('\n═══ BUTON TARAMASI @ 390px (cep telefonu) ═══\n')
  for (const r of results) {
    const mark = r.status === 'BROKEN' ? 'BROKEN ' : r.status.startsWith('works') ? 'works  ' : 'skip   '
    if (r.status === 'BROKEN') broken++
    else if (r.status.startsWith('works')) works++
    console.log(`${mark} ${r.name}${r.note ? ' — ' + r.note : ''}`)
  }
  console.log(`\nToplam: ${results.length} buton | works: ${works} | BROKEN: ${broken}\n`)
  console.log('════════════════════════════════════════════════\n')
}

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(6000)
  page.on('dialog', d => d.accept().catch(() => {}))

  await page.goto('http://localhost:5173/', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(800)

  // ---------------- Login / Register screen ----------------
  await tryClick(page, 'Login: Giriş yap (bos kod)', page.getByRole('button', { name: 'Giriş yap' }))
  await tryClick(page, 'Login: Yeni erişim kodu oluştur', page.getByRole('button', { name: 'Yeni erişim kodu oluştur' }))
  await page.getByPlaceholder('Erişim kodunuz...').fill('pwtest390')
  await tryClick(page, 'Register: Kodu oluştur', page.getByRole('button', { name: 'Kodu oluştur' }))
  await waitMain(page)
  let onMain = await page.locator('.sd-topbar').isVisible().catch(() => false)
  if (!onMain) {
    results.push({ name: 'Sonraki akis (ana ekran)', status: 'BROKEN', note: 'kayit sonrasi ana ekrana ulasilamadi' })
    printResults()
    await browser.close()
    process.exit(1)
  }

  // ---------------- Sidebar nav butonlari ----------------
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Yeni sohbet', page.getByRole('button', { name: '+ Yeni sohbet' }))
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Yeniden baglan', page.locator('.sd-sidebar-actions button').first())
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Konsol', page.getByRole('button', { name: 'Konsol' }))
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Kayitlar', page.getByRole('button', { name: 'Kayıtlar' }))
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Arama', page.getByRole('button', { name: 'Arama' }))
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Gorevler (ac)', page.getByRole('button', { name: 'Görevler' }))
  await tryClick(page, 'Sidebar: Gorevler (kapa)', page.getByRole('button', { name: 'Görevler' }))

  // Ayarlar modal
  await tryClick(page, 'Sidebar: Ayarlar (modal ac)', page.getByRole('button', { name: 'Ayarlar' }))
  if (await page.locator('.sd-modal').isVisible().catch(() => false)) {
    await modalClosed(page)
    await tryClick(page, 'Settings: Sekme Saglayicilar', page.getByRole('button', { name: 'Sağlayıcılar' }))
    await tryClick(page, 'Settings: Sekme Modeller & modlar', page.getByRole('button', { name: /Modeller & modlar/ }))
    await page.waitForTimeout(300)
    await tryClick(page, 'Settings: Sekme Gelismis', page.getByRole('button', { name: 'Gelişmiş' }))
    const eyeBtns = page.locator('.sd-provider-chip button')
    for (let i = 0; i < await eyeBtns.count().catch(() => 0); i++) {
      await tryClick(page, `Settings: provider anahtar toggle [${i}]`, eyeBtns.nth(i))
    }
    await tryClick(page, 'Settings: Sekme Modeller & modlar (geri)', page.getByRole('button', { name: /Modeller & modlar/ }))
    await page.waitForTimeout(300)
    for (const label of ['Hızlı görev', 'Derin', 'Otomatik', 'Çoklu model', 'Performans', 'Ağır modeller', 'Meclis']) {
      await tryClick(page, `Settings: mod ${label}`, page.getByRole('button', { name: new RegExp(label) }))
    }
    await tryClick(page, 'Settings: Kaydet', page.getByRole('button', { name: 'Kaydet' }))
    await tryClick(page, 'Settings: Kapat', page.getByRole('button', { name: 'Kapat' }))
  }
  await modalClosed(page)

  // Topbar sagindaki butonlar
  await tryClick(page, 'Topbar: Ayarlar (modal ac)', page.locator('.sd-topbar-right button').last())
  if (await page.locator('.sd-modal').isVisible().catch(() => false)) {
    await tryClick(page, 'Topbar modal: Kapat', page.getByRole('button', { name: 'Kapat' }))
  }
  await modalClosed(page)

  // Composer
  try {
    await page.locator('.sd-composer-input').fill('merhaba bu bir dokunma testi')
    await tryClick(page, 'Composer: gonder (ok ikonu)', page.locator('.sd-composer-box button'))
    await page.waitForTimeout(800)
  } catch (e) {
    results.push({ name: 'Composer: yaz/gonder', status: 'NOT TESTED', note: 'baglantı yok' })
  }

  await tryClick(page, 'Topbar: gorev listesi toggle', page.locator('.sd-topbar-right button').filter({ hasText: /görev/ }))
  await tryClick(page, 'Topbar: Durdur (akisten)', page.locator('.sd-topbar-right .sd-btn-danger'))

  // Geçmis (drawr acik oldugu icin gorunur)
  await openSidebar(page)
  await page.waitForTimeout(250)
  const historyItems = page.locator('.sd-history-item')
  const historyCount = await historyItems.count().catch(() => 0)
  for (let i = 0; i < historyCount; i++) {
    const item = page.locator('.sd-history-item').nth(i)
    await tryClick(page, `Gecmis: sohbet basligi [${i}]`, item)
    await openSidebar(page)
    await page.waitForTimeout(200)
  }
  const delButtons = page.locator('.sd-history-del')
  const delCount = await delButtons.count().catch(() => 0)
  for (let i = 0; i < delCount; i++) {
    const btn = page.locator('.sd-history-del').nth(i)
    await tryClick(page, `Gecmis: sil butonu [${i}]`, btn)
    await openSidebar(page)
    await page.waitForTimeout(200)
  }

  // Hesap: profil + Cikis (SON islem)
  await openSidebar(page)
  await tryClick(page, 'Sidebar: Hesap (profil adi)', page.locator('.sd-sidebar-footer button').first())
  await tryClick(page, 'Hesap: Cikis', page.locator('.sd-account-card .sd-btn-danger'))
  await page.getByPlaceholder('Erişim kodunuz...').waitFor({ state: 'visible', timeout: 8000 }).catch(() => {})

  printResults()
  await browser.close()
  process.exit(0)
})().catch(e => {
  console.error('SCRIPT HATA:', e.message)
  process.exit(2)
})
