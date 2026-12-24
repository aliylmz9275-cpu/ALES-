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
  await page.getByRole('button', { name: 'Kapat' }).click()
  await page.waitForTimeout(500)
  console.log('modal closed:', !(await page.locator('.sd-modal').isVisible()))

  await page.locator('.sd-topbar-right button').last().click()
  await page.waitForTimeout(500)
  console.log('modal open2:', await page.locator('.sd-modal').isVisible())
  await page.getByRole('button', { name: 'Kapat' }).click()
  await page.waitForTimeout(500)
  console.log('modal closed2:', !(await page.locator('.sd-modal').isVisible()))

  const toggle = page.getByRole('button', { name: /görev/ })
  console.log('toggle count:', await toggle.count())
  if (await toggle.count() > 0) {
    await toggle.first().click()
    await page.waitForTimeout(500)
    console.log('toggle clicked')
  }
  const ham = page.locator('.sd-topbar-left .sd-btn').first()
  const box = await ham.boundingBox()
  if (box) {
    const under = await page.evaluate(({x, y}) => {
      const e = document.elementFromPoint(x + box.width / 2, y + box.height / 2)
      return e ? { tag: e.tagName, cls: e.className, txt: (e.textContent || '').slice(0, 30) } : null
    }, { x: box.x, y: box.y })
    console.log('under hamburger:', JSON.stringify(under))
  }
  try {
    await ham.click()
    console.log('hamburger: OK')
  } catch (e) {
    console.log('hamburger FAIL:', e.message)
  }
  await browser.close()
})().catch(e => { console.error('SCRIPT HATA:', e); process.exit(1) })
