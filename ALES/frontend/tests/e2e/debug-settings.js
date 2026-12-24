import { chromium } from 'playwright'

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(8000)
  page.on('pageerror', e => console.log('PAGEERROR:', e.message))
  await page.goto('http://localhost:5173/', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1000)
  await page.getByRole('button', { name: 'Yeni erişim kodu oluştur' }).click()
  await page.getByPlaceholder('Erişim kodunuz...').fill('pwtest390')
  await page.getByRole('button', { name: 'Kodu oluştur' }).click()
  await page.waitForFunction(() => !!document.querySelector('.sd-topbar'), { timeout: 15000 })

  await page.locator('.sd-topbar-left .sd-btn').first().click()
  await page.waitForTimeout(300)
  await page.getByRole('button', { name: 'Ayarlar' }).first().click()
  await page.waitForTimeout(500)
  console.log('modal open:', await page.locator('.sd-modal').isVisible())

  const tabs = ['Sağlayıcılar', /Modeller & modlar/, 'Gelişmiş']
  for (const t of tabs) {
    for (let round = 0; round < 3; round++) {
      const loc = page.getByRole('button', { name: t })
      const n = await loc.count()
      if (n === 0) { console.log(String(t), 'round', round, 'NOT PRESENT'); continue }
      let ok = false
      try {
        await loc.first().click()
        ok = true
      } catch (e) { ok = false }
      await page.waitForTimeout(600)
      console.log(String(t), 'round', round, 'click', ok ? 'OK' : 'FAIL')
    }
  }
  await browser.close()
})().catch(e => { console.error('SCRIPT HATA:', e); process.exit(1) })
