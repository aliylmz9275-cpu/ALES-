import { chromium } from 'playwright'

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(8000)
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

  const loc = page.getByRole('button', { name: 'Sağlayıcılar' })
  const el = loc.first()
  console.log('count:', await loc.count())
  console.log('visible:', await el.isVisible(), 'enabled:', await el.isDisabled())
  const box = await el.boundingBox()
  console.log('box:', JSON.stringify(box))
  if (box) {
    const under = await page.evaluate(({x,y}) => {
      const e = document.elementFromPoint(x, y)
      return e ? { tag: e.tagName, cls: e.className, id: e.id, text: (e.textContent||'').slice(0,40) } : null
    }, { x: box.x + box.width/2, y: box.y + box.height/2 })
    console.log('element at center:', JSON.stringify(under))
    // try force click
    try { await el.click({ force: true }); console.log('force click: OK') } catch (e) { console.log('force click FAIL:', e.message) }
  }
  await browser.close()
})().catch(e => { console.error('SCRIPT HATA:', e); process.exit(1) })
