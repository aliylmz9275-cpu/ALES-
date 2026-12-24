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

  // hamburger ac, settings ac, kapat
  await page.locator('.sd-topbar-left .sd-btn').first().click()
  await page.waitForTimeout(300)
  await page.getByRole('button', { name: 'Ayarlar' }).first().click()
  await page.waitForTimeout(500)
  console.log('after sidebar-settings: modal=', await page.locator('.sd-modal').isVisible(), 'sidebarClosed=', await (await page.locator('.sd-sidebar.collapsed').count()) > 0)
  await page.getByRole('button', { name: 'Kapat' }).click()
  await page.waitForTimeout(500)
  console.log('after Kapat: modal=', await page.locator('.sd-modal').isVisible().catch(() => 'err'))

  // topbar Ayarlar dene
  const ayarlar = page.locator('.sd-topbar-right button').last()
  console.log('ayarlar count:', await ayarlar.count(), 'disabled:', await ayarlar.first().isDisabled(), 'visible:', await ayarlar.first().isVisible())
  const box = await ayarlar.first().boundingBox()
  console.log('ayarlar box:', JSON.stringify(box))
  if (box) {
    const under = await page.evaluate(({x, y}) => {
      const e = document.elementFromPoint(x, y)
      return e ? { tag: e.tagName, cls: e.className, txt: (e.textContent || '').slice(0, 30) } : null
    }, { x: box.x + box.width / 2, y: box.y + box.height / 2 })
    console.log('under Ayarlar center:', JSON.stringify(under))
  }
  try {
    await ayarlar.first().click()
    console.log('Ayarlar click: OK, modal now=', await page.locator('.sd-modal').isVisible())
  } catch (e) {
    console.log('Ayarlar click FAIL:', e.message)
  }

  // hamburger dene
  const ham = page.locator('.sd-topbar-left .sd-btn').first()
  const hbox = await ham.boundingBox()
  if (hbox) {
    const under = await page.evaluate(({x, y}) => {
      const e = document.elementFromPoint(x, y)
      return e ? { tag: e.tagName, cls: e.className, txt: (e.textContent || '').slice(0, 30) } : null
    }, { x: hbox.x + hbox.width / 2, y: hbox.y + hbox.height / 2 })
    console.log('under hamburger center:', JSON.stringify(under))
  }
  try {
    await ham.click()
    console.log('hamburger click: OK')
  } catch (e) {
    console.log('hamburger click FAIL:', e.message)
  }
  await browser.close()
})().catch(e => { console.error('SCRIPT HATA:', e); process.exit(1) })
