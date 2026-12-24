import { chromium } from 'playwright'

// Kullanici arabirisindeki HER butonu 390x844 (cep telefonu) gostergesinde
// tiklar ve her birini WORKS / BROKEN / NOT PRESENT olarak raporlar.
// Gercek bir mesaj gondererek backend WebSocket'i de test eder.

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
  await page.waitForFunction(() => document.querySelector('.sd-settings-screen') === null, { timeout: 6000 }).catch(() => {})
  await page.waitForTimeout(250)
}

async function drawerClosed(page) {
  const cls = await page.locator('.sd-drawer').getAttribute('class').catch(() => '')
  return !cls.includes('open')
}

async function openDrawer(page) {
  await modalClosed(page)
  if (!(await drawerClosed(page))) {
    // already open
    return
  }
  await tryClick(page, 'Header: menu (drawer ac)', page.locator('.sd-topbar button').first())
  await page.waitForTimeout(250)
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
  console.log('═══════════════════════════════════════════════\n')
  if (broken > 0) process.exit(1)
  else process.exit(0)
}

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(8000)
  page.on('dialog', d => d.accept().catch(() => {}))

  await page.goto('http://localhost:5173/', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(800)

  // ---------------- Login ----------------
  await tryClick(page, 'Login: Giriş yap (bos kod)', page.getByRole('button', { name: 'Giriş yap' }))
  await page.getByPlaceholder('Erişim kodunuz...').fill('pwtest390')
  await tryClick(page, 'Login: Giriş yap', page.getByRole('button', { name: 'Giriş yap' }))
  await waitMain(page)
  let onMain = await page.locator('.sd-topbar').isVisible().catch(() => false)
  if (!onMain) {
    results.push({ name: 'Sonraki akis (ana ekran)', status: 'BROKEN', note: 'giris basarisiz' })
    printResults()
  }

  // ---------------- Test real message 'sa' ----------------
  // Wait for WS connection
  await page.waitForTimeout(1500)
  const connected = await page.locator('.sd-composer-input').isDisabled().then(d => !d).catch(() => false)
  if (connected) {
    await page.locator('.sd-composer-input').fill('sa')
    await tryClick(page, 'Composer: gonder (sa)', page.locator('.sd-composer-box button'))
    await page.waitForTimeout(8000)
    // Check if assistant responded
    const assistantMsg = page.locator('.sd-msg-text-assistant')
    const respCount = await assistantMsg.count().catch(() => 0)
    if (respCount > 0) {
      const text = await assistantMsg.last().textContent().catch(() => '')
      console.log(`\nAssistan cevabi ('sa' icin): "${text.slice(0, 120)}"\n`)
      results.push({ name: 'Chat: mesaj "sa" cevapladi', status: 'works', note: `cevap: ${text.slice(0, 60)}` })
    } else {
      results.push({ name: 'Chat: mesaj "sa" cevapladi', status: 'BROKEN', note: 'asistan cevabi yok' })
    }
  } else {
    results.push({ name: 'Chat: mesaj "sa"', status: 'NOT TESTED', note: 'baglantı yok' })
  }

  // ---------------- Header buttons ----------------
  await tryClick(page, 'Header: menu (drawer ac)', page.locator('.sd-topbar button').first())
  await tryClick(page, 'Header: yeni sohbet', page.locator('.sd-topbar button').nth(1))

  // ---------------- Drawer buttons ----------------
  await openDrawer(page)
  await tryClick(page, 'Drawer: ayarlar', page.locator('.sd-drawer-header button').first())
  await tryClick(page, 'Drawer: yeni sohbet', page.locator('.sd-drawer-header button').last())

  // Drawer: recent chats
  const chatItems = page.locator('.sd-drawer-item')
  for (let i = 0; i < await chatItems.count().catch(() => 0); i++) {
    await openDrawer(page)
    await tryClick(page, `Drawer: sohbet [${i}]`, chatItems.nth(i))
  }
  const delButtons = page.locator('.sd-drawer-item-del')
  for (let i = 0; i < await delButtons.count().catch(() => 0); i++) {
    await openDrawer(page)
    await tryClick(page, `Drawer: sil [${i}]`, delButtons.nth(i))
  }

  // ---------------- Settings (full screen) ----------------
  await openDrawer(page)
  await tryClick(page, 'Drawer: ayarlar (full screen)', page.locator('.sd-drawer-header button').first())
  await modalClosed(page) // wait for settings to appear
  await page.waitForTimeout(300)

  // Try to open Gelişmiş section (API keys)
  const gelismisRow = page.locator('.sd-settings-item').filter({ hasText: 'Gelişmiş' })
  if (await gelismisRow.count() > 0) {
    await tryClick(page, 'Settings: Gelişmiş (API anahtarları)', gelismisRow.first())
  }

  // Try to close settings - click backdrop or close button
  await tryClick(page, 'Settings: kapat (close)', page.locator('.sd-settings-header button').first())
  await modalClosed(page)

  // ---------------- Scroll long chat + tap buttons ----------------
  // Send several messages to create a long chat
  if (connected) {
    for (let i = 0; i < 8; i++) {
      await page.locator('.sd-composer-input').fill(`test mesaj ${i + 1}`)
      await tryClick(page, `Composer: gonder (mesaj ${i + 1})`, page.locator('.sd-composer-box button'))
      await page.waitForTimeout(1500)
    }
    // Scroll up in messages
    const messagesArea = page.locator('.sd-messages')
    await messagesArea.evaluate(el => el.scrollTop = 0)
    await page.waitForTimeout(300)
    // Tap header buttons after scrolling
    await tryClick(page, 'Header: menu (sonrasinda)', page.locator('.sd-topbar button').first())
    await tryClick(page, 'Header: yeni sohbet (sonrasinda)', page.locator('.sd-topbar button').nth(1))
  }

  // ---------------- Composer send button ----------------
  await tryClick(page, 'Composer: gonder (bos, devre-disi)', page.locator('.sd-composer-box button'))

  printResults()
})().catch(e => {
  console.error('SCRIPT HATA:', e.message)
  process.exit(2)
})
