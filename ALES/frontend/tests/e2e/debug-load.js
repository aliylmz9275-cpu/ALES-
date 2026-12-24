import { chromium } from 'playwright'

;(async () => {
  const browser = await chromium.launch({ headless: true, args: ['--no-sandbox'] })
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } })
  const errors = []
  page.on('pageerror', e => errors.push('pageerror: ' + e.message))
  page.on('console', m => { if (m.type() === 'error') errors.push('console error: ' + m.text()) })
  await page.goto('http://localhost:5173/', { waitUntil: 'domcontentloaded' })
  await page.waitForTimeout(3000)
  console.log('URL:', page.url())
  console.log('text:', (await page.locator('body').innerText()).slice(0, 600))
  console.log('errors:', errors)
  await browser.close()
})().catch(e => { console.error('SCRIPT HATA:', e); process.exit(1) })
