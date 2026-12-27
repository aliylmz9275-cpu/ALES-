import { test, expect } from '@playwright/test'

// Run at a 390px-wide mobile viewport, as required.
test.use({ viewport: { width: 390, height: 844 } })
test.setTimeout(120000)

test('register, login, and open every screen at 390px without error screen or console errors', async ({ page }) => {
  const code = `e2e-${Date.now()}`
  const consoleErrors = []
  page.on('console', msg => {
    if (msg.type() === 'error' || msg.type() === 'critical') {
      const text = msg.text()
      // Ignore benign resource-load failures for external scripts that are not
      // errors in our own application code.
      if (/bad HTTP response code|Failed to load resource|404/.test(text)) return
      consoleErrors.push(text)
    }
  })
  page.on('pageerror', err => consoleErrors.push(err.message))

  const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:8000'
  await page.goto(baseURL)

  // ---- login screen should appear ----
  await expect(page.locator('.sd-login')).toBeVisible({ timeout: 15000 })

  // ---- register a new account ----
  await page.getByRole('button', { name: 'Yeni hesap oluştur' }).click()
  await page.getByPlaceholder('Erişim kodunuz...').fill(code)
  await page.getByPlaceholder('İsminiz...').fill('E2E Kullanıcı')
  await page.getByRole('button', { name: 'Kod oluştur' }).click()

  // ---- should be logged in: login screen gone, chat rendered ----
  await expect(page.locator('.sd-login')).toBeHidden({ timeout: 45000 })
  await expect(page.locator('.sd-composer-wrap')).toBeVisible({ timeout: 45000 })

  // ---- open every drawer screen / settings, verify modal opens, then close ----
  const screens = [
    ['Ayarlar', 'Ayarlar'],
    ['Hafıza', 'Hafıza'],
    ['Projeler', 'Projeler'],
    ['Görevler', 'Görevler'],
    ['Zamanli gorevler', 'Zamanlama'],
    ['Bildirimler', 'Bildirimler'],
  ]

  // Close the drawer if it happens to be open. The drawer panel slides in from
  // the left (~300px at 390px width); the backdrop covers the full viewport, so
  // clicking it on the right side lands on pure backdrop and closes the drawer.
  const closeDrawerIfOpen = async () => {
    if ((await page.locator('.sd-drawer.open').count()) > 0) {
      await page.locator('.sd-drawer-backdrop').click({ position: { x: 360, y: 400 } })
    }
  }

  for (const [label, expectedTitle] of screens) {
    await closeDrawerIfOpen()
    // open drawer (hamburger = first button in topbar)
    await page.locator('.sd-topbar button').first().click()
    await expect(page.locator('.sd-drawer.open')).toBeVisible({ timeout: 5000 })

    // click the drawer entry for this screen (each entry closes the drawer + opens its modal)
    // entries are either `.sd-drawer-item` divs or (for Ayarlar) a header button;
    // section titles (.sd-drawer-section-title) are intentionally excluded.
    await page.locator('.sd-drawer-item, button').filter({ hasText: label, visible: true }).first().click()

    const modal = page.locator('.sd-settings-screen').filter({ visible: true })
    await expect(modal.locator('.sd-settings-title')).toContainText(expectedTitle, { timeout: 5000 })

    // close modal via its close button (first ghost button in the modal header)
    const closeBtn = modal.locator('.sd-btn-ghost').first()
    if ((await closeBtn.count()) > 0) {
      await closeBtn.click()
      await expect(page.locator('.sd-settings-screen').filter({ visible: true })).toHaveCount(0)
    }
  }

  // ---- no error screen should be visible ----
  await expect(page.locator('.sd-badge-error')).toHaveCount(0)

  // ---- fail if any app console or page error appeared ----
  expect(consoleErrors).toEqual([])
})
