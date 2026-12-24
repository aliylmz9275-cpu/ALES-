import { chromium } from 'playwright'

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  page.setDefaultTimeout(10000)
  await page.goto('http://localhost:5173/', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(1000)

  // login quickly
  await page.getByRole('button', { name: 'Yeni erişim kodu oluştur' }).click()
  await page.getByPlaceholder('Erişim kodunuz...').fill('pwtest390')
  await page.getByRole('button', { name: 'Kodu oluştur' }).click()
  await page.waitForFunction(() => !!document.querySelector('.sd-topbar'), { timeout: 15000 })

  // hamburger
  await page.locator('.sd-topbar-left .sd-btn').first().click()
  await page.waitForTimeout(500)

  const sidebar = page.locator('.sd-sidebar')
  console.log('sidebar classes:', await sidebar.getAttribute('class'))
  console.log('sidebar visible:', await sidebar.isVisible())
  const nav = page.locator('.sd-nav-item')
  console.log('nav items count:', await nav.count())
  for (let i = 0; i < await nav.count(); i++) {
    console.log('nav', i, 'visible:', await nav.nth(i).isVisible(), 'disabled:', await nav.nth(i).isDisabled(), 'boundingBox:', JSON.stringify(await nav.nth(i).boundingBox()))
  }

  // element under point at center of first nav item
  const box = await nav.first().boundingBox()
  if (box) {
    const el = await page.locator('body').evaluate((b) => {
      const el = document.elementFromPoint(b.x + 40, b.y + 10)
      return el && el.outerHTML ? el.outerHTML.slice(0, 200) : null
    }, { x: box.x, y: box.y })
    console.log('element at nav center:', el)
  }

  await page.screenshot({ path: '/tmp/sidebar-debug.png', fullPage: true })
  console.log('screenshot saved /tmp/sidebar-debug.png')
  await browser.close()
})().catch(e => { console.error(e); process.exit(1) })
