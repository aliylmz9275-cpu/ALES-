import path from 'path'
import { test, expect } from '@playwright/test'

// Gorusel yukleme paneli: 390x844 cep telefonu gostergesinde resim eklenip
// sohuete eklien dogrulanir. (DENETIM.md'de "not tested" idi; bu spec kapatiyor.)
test.use({ viewport: { width: 390, height: 844 } })
test.setTimeout(120000)

test('image upload panel @ 390px: attach image preview appears without error', async ({ page }) => {
  const code = `e2e-img-${Date.now()}`
  const consoleErrors = []
  page.on('console', msg => {
    if (msg.type() === 'error' || msg.type() === 'critical') {
      const text = msg.text()
      if (/bad HTTP response code|Failed to load resource|404/.test(text)) return
      consoleErrors.push(text)
    }
  })
  page.on('pageerror', err => consoleErrors.push(err.message))

  const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:5173'
  await page.goto(baseURL)

  // ---- login screen should appear ----
  await expect(page.locator('.sd-login')).toBeVisible({ timeout: 15000 })

  // ---- register a new account ----
  await page.getByRole('button', { name: 'Yeni hesap oluştur' }).click()
  await page.getByPlaceholder('Erişim kodunuz...').fill(code)
  await page.getByPlaceholder('İsminiz...').fill('E2E Gorsec')
  await page.getByRole('button', { name: 'Kod oluştur' }).click()

  // ---- logged in: chat rendered ----
  await expect(page.locator('.sd-login')).toBeHidden({ timeout: 45000 })
  await expect(page.locator('.sd-composer-wrap')).toBeVisible({ timeout: 45000 })

  // ---- "Resim ekle" upload button present at 390px ----
  const uploadBtn = page.locator('label[title="Resim ekle"], label[htmlFor="ales-image-input"]').first()
  await expect(uploadBtn).toBeVisible()

  // ---- attach an image via the hidden file input ----
  const fileInput = page.locator('input#ales-image-input[type="file"]')
  await expect(fileInput).toBeAttached()
  const imagePath = path.join(process.cwd(), 'tests/e2e/fixtures/test-image.png')
  await fileInput.setInputFiles(imagePath)

  // attachment preview should appear in the composer
  await expect(page.locator('.sd-composer-attachment')).toBeVisible({ timeout: 10000 })

  // ---- best-effort: if WS is open, send message with image ----
  const sendBtn = page.locator('.sd-composer-box button.sd-btn-primary')
  if ((await sendBtn.count()) > 0 && (await sendBtn.isEnabled())) {
    await page.locator('.sd-composer-input').fill('Gorsec ile mesaj')
    await sendBtn.click()
    await expect(page.locator('.sd-msg-image')).toBeVisible({ timeout: 15000 })
  }

  // no app console/page errors
  expect(consoleErrors).toEqual([])
})
