const { chromium } = require('playwright');

const BASE = 'http://localhost:5173';
const OUT = '/tmp/screenshots';

(async () => {
  const fs = require('fs');
  if (!fs.existsSync(OUT)) fs.mkdirSync(OUT, { recursive: true });

  for (const colorScheme of ['light', 'dark']) {
    const context = await chromium.launch({
      headless: true,
      args: ['--no-sandbox', '--disable-setuid-sandbox'],
    });
    const page = await context.newPage({
      viewport: { width: 390, height: 844 },
      colorScheme,
    });

    // ── 1. LOGIN SCREEN ──
    await page.goto(`${BASE}/`, { waitUntil: 'networkidle' });
    await page.waitForTimeout(1000);
    await page.screenshot({
      path: `${OUT}/login-${colorScheme}.png`,
      fullPage: true,
    });

    // ── register + login to reach home ──
    const accessCode = `ales${Date.now()}`;
    await page.request.post(`${BASE.replace('5173', '8000')}/api/auth/register`, {
      data: { access_code: accessCode, name: 'Ali', keys: {} },
    });
    const loginRes = await page.request.post(`${BASE.replace('5173', '8000')}/api/auth/login`, {
      data: { access_code: accessCode },
    });
    const loginBody = await loginRes.json();
    console.log(`${colorScheme}: login success =`, loginBody.success);

    // store access code and reload to auto-authenticate
    await page.evaluate((code) => {
      localStorage.setItem('ales_access_code', code);
    }, accessCode);
    await page.reload();
    await page.waitForTimeout(1500);

    // ── 2. HOME SCREEN ──
    await page.screenshot({
      path: `${OUT}/home-${colorScheme}.png`,
      fullPage: true,
    });

    // ── 3. SIDE MENU OPEN ──
    const menuBtn = page.locator('button[aria-label="Konsol"], .sd-topbar-left button').first();
    // The hamburger button is the first button in topbar-left
    const hamburger = page.locator('.sd-topbar-left button').first();
    await hamburger.click();
    await page.waitForTimeout(800);
    await page.screenshot({
      path: `${OUT}/menu-${colorScheme}.png`,
      fullPage: true,
    });

    await context.close();
    console.log(`${colorScheme}: done`);
  }

  console.log('All screenshots saved to', OUT);
})();
